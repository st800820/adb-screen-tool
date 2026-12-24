# -*- coding: utf-8 -*-
"""最小 H.264(+AAC) → MP4 封装（scrcpy M2/M3，纯 Python，不引第三方库）。

职责
----
把 scrcpy 收到的 Annex-B H.264 帧序列（含 SPS/PPS config、逐帧 PTS，微秒）
与可选的 AAC 帧序列封装成可直接播放的 MP4：

- ftyp + mdat + moov 三段式；moov 写在 mdat 之后，stco 偏移预先推算。
- 视频轨：avc1 采样条目 + avcC（SPS/PPS 从 config 包提取，起始码已剥离）；
  样本数据为 AVCC 格式（每 NAL 前加 4 字节大端长度）。
- 音频轨（可选）：mp4a 采样条目 + esds（AudioSpecificConfig）；
  每个数据包 = 一个裸 AAC 帧（MediaCodec 输出无 ADTS）。
- stts 用真实 PTS 差分 → 天然支持 VFR；视频 timescale=1_000_000（微秒），
  音频 timescale=采样率（Hz，AAC 每样本 1024 tick）；stss 标记视频 IDR。
- 每样本一个 chunk；压缩样本按到达顺序写入临时文件，再输出对应的 stco/co64。
- 文件布局：ftyp + mdat(交错样本) + moov(视频 trak + 可选音频 trak)。

设计参考了项目内 mp4merge.py 的经验教训：
**stts 时间单位是 mdhd 的 timescale，不是 mvhd 的**。
"""

import os
import shutil
import struct
import tempfile
from pathlib import Path

_AAC_FREQ = [96000, 88200, 64000, 48000, 44100, 32000, 24000, 22050,
             16000, 12000, 11025, 8000, 7350]


class MuxError(RuntimeError):
    pass


# ---------- 基础 box 构造 ----------

def _box(btype: bytes, payload: bytes) -> bytes:
    return struct.pack(">I", 8 + len(payload)) + btype + payload


def _full(btype: bytes, version: int, flags: int, payload: bytes) -> bytes:
    return _box(btype, struct.pack(">B3s", version, flags.to_bytes(3, "big")) + payload)


_MATRIX = struct.pack(">9I", 0x00010000, 0, 0, 0, 0x00010000, 0, 0, 0, 0x40000000)


def _split_annexb(data: bytes):
    """切分 Annex-B 裸流为 NAL 列表（剥离起始码，兼容 3/4 字节）。"""
    nals = []
    i, n = 0, len(data)
    while i < n:
        j = data.find(b"\x00\x00\x01", i)
        if j < 0:
            break
        start = j + 3
        k = data.find(b"\x00\x00\x01", start)
        if k < 0:
            end = n
        else:
            # 4 字节起始码 = 多一个 0x00，归属下一个 NAL 的起始码
            end = k - 1 if k > 0 and data[k - 1] == 0 else k
        nal = data[start:end]
        if nal:
            nals.append(nal)
        i = end
    return nals


def _avcc_from_sample(nals) -> bytes:
    """Annex-B NAL 列表 → AVCC 样本（4 字节大端长度前缀）。"""
    return b"".join(struct.pack(">I", len(nal)) + nal for nal in nals)


def _build_avcc(sps: bytes, pps: bytes) -> bytes:
    payload = (b"\x01"
               + sps[1:4]                    # profile/compat/level
               + b"\xff"                     # NALU length size - 1 = 3
               + b"\xe1"                     # reserved | numSPS = 1
               + struct.pack(">H", len(sps)) + sps
               + b"\x01"                     # numPPS
               + struct.pack(">H", len(pps)) + pps)
    return _box(b"avcC", payload)


def _parse_asc(asc: bytes):
    """解析 AudioSpecificConfig → (采样率, 声道数, object_type)。"""
    if len(asc) < 2:
        raise MuxError("AudioSpecificConfig 过短")
    b0, b1 = asc[0], asc[1]
    aot = (b0 >> 3) & 0x1F
    freq_idx = ((b0 & 0x07) << 1) | (b1 >> 7)
    channels = (b1 >> 3) & 0x0F
    if freq_idx == 0x0F:
        raise MuxError("暂不支持显式采样率的 AudioSpecificConfig")
    freq = _AAC_FREQ[freq_idx] if freq_idx < len(_AAC_FREQ) else 44100
    return freq, channels or 2, aot


def _build_esds(asc: bytes, max_bitrate=192000):
    """AudioSpecificConfig → esds box（Descriptor 长度均 <128，单字节编码）。"""
    dsi = b"\x05" + bytes([len(asc)]) + asc                      # DecSpecificInfo
    dcd = (b"\x04" + bytes([13 + len(dsi)])                       # DecoderConfigDescriptor
           + b"\x40"                                              # objectTypeIndication: AAC
           + b"\x15"                                              # streamType=audio(5)<<2|reserved
           + b"\x00\x00\x00"                                      # bufferSizeDB
           + struct.pack(">I", max_bitrate)
           + struct.pack(">I", max_bitrate)
           + dsi)
    esd = (b"\x03" + bytes([3 + len(dcd)])                         # ES_Descriptor
           + struct.pack(">H", 1)                                  # ES_ID
           + b"\x00"                                               # flags
           + dcd
           + b"\x06\x01\x02")                                      # SLConfigDescriptor
    return _full(b"esds", 0, 0, esd)


class H264Mp4Muxer:
    """把 scrcpy 样本暂存到磁盘，再生成 MP4 采样表。"""

    def __init__(self, width=0, height=0, spool_dir=None):
        self.width = int(width)
        self.height = int(height)
        self.sps = None
        self.pps = None
        self._pts = []          # 视频帧 PTS（微秒）
        self._samples = []      # 视频样本 (暂存文件偏移, 字节数)
        self._sync = []         # IDR 帧序号（1 起始）
        self._asc = None        # AudioSpecificConfig
        self._a_pts = []        # 音频帧 PTS（微秒）
        self._a_samples = []    # AAC 样本 (暂存文件偏移, 字节数)
        if spool_dir is not None:
            Path(spool_dir).mkdir(parents=True, exist_ok=True)
        self._spool = tempfile.TemporaryFile(mode="w+b", dir=spool_dir)
        self._finalized = False
        self._tail_dur_us = 0    # 单帧成片时由 pad_to() 延长的尾帧时长（微秒）

    def _store_sample(self, data: bytes):
        """将压缩样本追加到临时文件，仅在内存保存位置与长度。"""
        if self._spool is None or self._finalized:
            raise MuxError("muxer 已关闭")
        offset = self._spool.seek(0, os.SEEK_END)
        try:
            written = self._spool.write(data)
            if written != len(data):
                raise OSError(f"样本暂存不完整：{written}/{len(data)} 字节")
        except OSError as exc:
            self._spool.seek(offset)
            self._spool.truncate()
            raise MuxError(f"录制暂存空间写入失败：{exc}") from exc
        return offset, len(data)

    def close(self):
        """关闭暂存文件；TemporaryFile 在 Windows 上随关闭自动删除。"""
        spool, self._spool = self._spool, None
        if spool is not None:
            try:
                spool.close()
            except OSError:
                pass

    # ---------- 输入 ----------

    def set_config(self, annexb: bytes):
        """从 scrcpy 视频 config 包（Annex-B SPS/PPS）提取参数集。"""
        for nal in _split_annexb(annexb):
            t = nal[0] & 0x1F
            if t == 7:
                self.sps = nal
            elif t == 8:
                self.pps = nal

    def set_audio_config(self, asc: bytes):
        """记录音频 config 包（AudioSpecificConfig，AAC 通常 2 字节）。"""
        self._asc = bytes(asc)

    def add_frame(self, pts_us: int, annexb: bytes, key=None):
        """加入一个视频帧（Annex-B），pts_us 为微秒时间戳。

        key=None 时按 NAL 类型自动判断 IDR；调用方若已从帧头标志位得知关键帧，
        可显式传入 True/False。
        """
        nals = _split_annexb(annexb)
        if not nals:
            return
        self._pts.append(int(pts_us))
        self._samples.append(self._store_sample(_avcc_from_sample(nals)))
        # 以 NAL 类型为准兜底：scrcpy 帧头的关键帧标志偶尔缺失（弱盒子高分辨率
        # 过载时实测首帧无标志），漏标会让 stss 为空 → 播放器跳过全部样本
        if any((nal[0] & 0x1F) == 5 for nal in nals):
            key = True
        elif key is None:
            key = False
        if key:
            self._sync.append(len(self._samples))  # 1 起始序号

    def add_audio_frame(self, pts_us: int, data: bytes):
        """加入一个 AAC 帧（裸帧）。必须先 set_audio_config。"""
        if not data:
            return
        self._a_pts.append(int(pts_us))
        self._a_samples.append(self._store_sample(bytes(data)))

    def pad_to(self, pts_us: int):
        """把尾帧的显示时长延长到墙钟时长（pts_us 为从首帧起算的微秒数）。

        静止画面时编码器只在画面变化时出帧，最后帧 PTS 会远小于实际录制时长
        （实测录 5 秒只得 0.3 秒）。**不复制样本**——复制 P 帧（frame_num 不变）
        会破坏 H.264 参考状态、被解码器判为非法码流；这里只把尾帧的 stts
        时长加长（由 _video_trak 写入），码流保持原样、100% 合法。
        须在 smooth_video / finalize 之前调用。
        """
        if not self._pts or self._finalized:
            return False
        # pts_us 是「从首帧起算的墙钟时长」；scrcpy 的 PTS 原点不一定是 0
        # （实测电视盒子从开机微秒计时，约 3.9e10），必须换算到同一坐标系
        target = self._pts[0] + int(pts_us)
        extra = target - self._pts[-1]
        if extra <= 50_000:
            return False
        self._tail_dur_us = max(self._tail_dur_us, extra)
        return True

    @property
    def audio_ready(self):
        return bool(self._asc and self._a_samples and self._a_pts)

    # ---------- 时间表规整（CFR，不复制样本） ----------

    def smooth_video(self, min_fps=10, max_fps=30):
        """把视频轨时间表规整为恒定帧率（须在 finalize 前调用）。

        v1.17.1 修正（实测电视盒子踩坑）：
        - 旧实现用「复制最近帧的压缩样本」填洞。对 H.264 这是非法码流：同一
          P 帧（frame_num 不变）被送进解码器两次，ffmpeg 报
          `illegal short term buffer state detected` / `Missing reference picture`
          （800x448 录 4 秒 90+ 条错误），硬件解码器可能花屏或拒播；
        - 空洞本来意味着「画面没变化」，复制帧与「上一帧多显示一会儿」视觉等价。
          因此改为**只重排 PTS**：按总时长（含 pad_to 的尾帧延长）把 n 帧等间隔
          铺开，样本一个不动 → 码流合法、体积不膨胀、总时长不变。
        min_fps/max_fps 保留仅为兼容旧调用签名。
        返回是否修改了时间表。
        """
        n = len(self._pts)
        if n < 2:
            return False
        span = (self._pts[-1] - self._pts[0]) + self._tail_dur_us
        if span <= 0:
            return False
        step = max(1, int(round(span / (n - 1))))
        gaps = [self._pts[i] - self._pts[i - 1] for i in range(1, n)]
        if self._tail_dur_us == 0 and all(
                abs(g - step) <= max(1, step * 0.02) for g in gaps):
            return False  # 已是恒定帧率
        # step 取 span/n：n 个样本正好铺满 [base, base+span]，成片时长 == 录制时长
        # （用 span/(n-1) 时总时长 = n·step，帧数少时会放大，3 帧 5 秒会变 7.5 秒）
        step = max(1, int(round(span / n)))
        base = self._pts[0]
        self._pts = [base + i * step for i in range(n)]
        self._tail_dur_us = 0
        return True

    # ---------- 内部：轨构造 ----------

    def _stts_bytes(self, deltas):
        entries = []
        for d in deltas:
            if entries and entries[-1][1] == d:
                entries[-1][0] += 1
            else:
                entries.append([1, d])
        payload = struct.pack(">I", len(entries))
        payload += b"".join(struct.pack(">II", c, d) for c, d in entries)
        return _full(b"stts", 0, 0, payload)

    @staticmethod
    def _chunk_offsets(offsets):
        """选用 stco 或 co64，按 ISO BMFF 表示 32/64 位样本偏移。"""
        if any(o > 0xFFFFFFFF for o in offsets):
            return _full(b"co64", 0, 0, struct.pack(">I", len(offsets))
                         + b"".join(struct.pack(">Q", o) for o in offsets))
        return _full(b"stco", 0, 0, struct.pack(">I", len(offsets))
                     + b"".join(struct.pack(">I", o) for o in offsets))

    def _video_trak(self, offsets):
        n = len(self._samples)
        deltas = [0] * n
        for i in range(1, n):
            deltas[i] = max(self._pts[i] - self._pts[i - 1], 1)
        if n > 1:
            deltas[0] = deltas[1]
            # 未开平滑时 pad_to 的尾帧延长也要落到最后一个样本上（否则录 5 秒只显示 1 秒）
            if self._tail_dur_us > 0:
                deltas[-1] += self._tail_dur_us
        else:
            # 单帧成片（静止画面 / 仅收到 1 帧）：用 pad_to 记录的墙钟时长
            deltas[0] = max(self._tail_dur_us, 33333)
        total_us = sum(deltas)

        stsd_entry = (
            b"\x00" * 6 + struct.pack(">H", 1)
            + struct.pack(">HH", 0, 0)
            + b"\x00" * 12
            + struct.pack(">HH", self.width, self.height)
            + struct.pack(">II", 0x00480000, 0x00480000)
            + struct.pack(">I", 0)
            + struct.pack(">H", 1)
            + b"\x00" * 32
            + struct.pack(">HH", 0x0018, 0xFFFF)
            + _build_avcc(self.sps, self.pps))
        avc1 = struct.pack(">I", 8 + len(stsd_entry)) + b"avc1" + stsd_entry
        stsd = _full(b"stsd", 0, 0, struct.pack(">I", 1) + avc1)

        # stss 至少写 1 个同步样本：entry_count=0 会被 ffmpeg / 播放器理解为
        # 「全片没有关键帧」→ 跳过所有样本（实测弱盒子无 IDR 时录出 0 帧可解码文件）
        sync = self._sync or [1]
        stss = _full(b"stss", 0, 0, struct.pack(">I", len(sync)) + b"".join(
            struct.pack(">I", s) for s in sync))
        # 每样本一个 chunk（stsc 单条 (1,1,1) + stco n 条）：这是各播放器
        # 兼容性最好的标准写法。实测「单 chunk 装 n 样本」的写法会让
        # ffmpeg 报 contradictory STSC and STCO 并拒绝打开（v1.14.2 修复）。
        # 注意 entry_count 必须显式写出——此前漏写 4 字节导致 ffmpeg
        # overread、样本定位全错、0 帧可读（「录像打不开」的第二个根因）。
        stsc = _full(b"stsc", 0, 0, struct.pack(">IIII", 1, 1, 1, 1))
        stsz = _full(b"stsz", 0, 0, struct.pack(">II", 0, n)
                     + b"".join(struct.pack(">I", size) for _off, size in self._samples))
        chunk_offsets = self._chunk_offsets(offsets)
        stbl = _box(b"stbl", stsd + self._stts_bytes(deltas) + stss + stsc + stsz
                    + chunk_offsets)

        vmhd = _full(b"vmhd", 0, 1, struct.pack(">HHH", 0, 0, 0))
        dref = _full(b"dref", 0, 0, struct.pack(">I", 1) + _full(b"url ", 0, 1, b""))
        dinf = _box(b"dinf", dref)
        hdlr = _full(b"hdlr", 0, 0, struct.pack(">I", 0) + b"vide"
                     + b"\x00" * 12 + b"VideoHandler\x00")
        # v1 的 creation/modification/duration 使用 64 位，避免 1 MHz 时间轴
        # 在约 71 分钟处溢出（长时间录屏仍可正常封装）。
        mdhd = _full(b"mdhd", 1, 0, struct.pack(">QQIQ", 0, 0, 1000000, total_us)
                     + struct.pack(">HH", 0x55C4, 0))
        minf = _box(b"minf", vmhd + dinf + stbl)

        ms = total_us // 1000
        tkhd = _full(b"tkhd", 0, 3, struct.pack(">IIIII", 0, 0, 1, 0, ms)
                     + b"\x00" * 8 + struct.pack(">HHHH", 0, 0, 0, 0)
                     + _MATRIX
                     + struct.pack(">II", self.width << 16, self.height << 16))
        return _box(b"trak", tkhd + _box(b"mdia", mdhd + hdlr + minf)), ms

    def _audio_trak(self, offsets):
        freq, channels, _aot = _parse_asc(self._asc)
        n = len(self._a_samples)
        # PTS 微秒 → tick（采样率）；累积换算避免漂移
        base = self._a_pts[0]
        ticks = [round((p - base) * freq / 1_000_000) for p in self._a_pts]
        deltas = [0] * n
        for i in range(1, n):
            deltas[i] = max(ticks[i] - ticks[i - 1], 1)
        deltas[0] = 1024  # AAC 一帧 1024 tick

        stsd_entry = (
            b"\x00" * 6 + struct.pack(">H", 1)
            + b"\x00" * 8                                   # reserved
            + struct.pack(">HH", channels, 16)              # channelcount / samplesize
            + struct.pack(">HH", 0, 0)                      # pre_defined / reserved
            + struct.pack(">I", freq << 16)                 # samplerate (16.16)
            + _build_esds(self._asc))
        mp4a = struct.pack(">I", 8 + len(stsd_entry)) + b"mp4a" + stsd_entry
        stsd = _full(b"stsd", 0, 0, struct.pack(">I", 1) + mp4a)

        stsc = _full(b"stsc", 0, 0, struct.pack(">IIII", 1, 1, 1, 1))
        stsz = _full(b"stsz", 0, 0, struct.pack(">II", 0, n)
                     + b"".join(struct.pack(">I", size) for _off, size in self._a_samples))
        chunk_offsets = self._chunk_offsets(offsets)
        stbl = _box(b"stbl", stsd + self._stts_bytes(deltas) + stsc + stsz
                    + chunk_offsets)

        smhd = _full(b"smhd", 0, 0, struct.pack(">HH", 0, 0))
        dref = _full(b"dref", 0, 0, struct.pack(">I", 1) + _full(b"url ", 0, 1, b""))
        dinf = _box(b"dinf", dref)
        hdlr = _full(b"hdlr", 0, 0, struct.pack(">I", 0) + b"soun"
                     + b"\x00" * 12 + b"SoundHandler\x00")
        media_us = sum(deltas) * 1_000_000 // freq
        mdhd = _full(b"mdhd", 1, 0, struct.pack(">QQIQ", 0, 0, freq, sum(deltas))
                     + struct.pack(">HH", 0x55C4, 0))
        minf = _box(b"minf", smhd + dinf + stbl)

        ms = media_us // 1000
        tkhd = _full(b"tkhd", 0, 3, struct.pack(">IIIII", 0, 0, 2, 0, ms)
                     + b"\x00" * 8 + struct.pack(">HHHH", 0, 0, 0x0100, 0)
                     + _MATRIX
                     + struct.pack(">II", 0, 0))
        return _box(b"trak", tkhd + _box(b"mdia", mdhd + hdlr + minf)), ms

    # ---------- 输出 ----------

    def finalize(self, out_path) -> Path:
        if self._finalized:
            raise MuxError("muxer 已 finalize")
        if not self.sps or not self.pps:
            raise MuxError("缺少 SPS/PPS（未收到 config 包）")
        if not self._samples:
            raise MuxError("没有视频帧")
        with_audio = self.audio_ready

        ftyp = _box(b"ftyp", b"isom" + struct.pack(">I", 512) + b"isom" + b"iso2" + b"avc1")
        spool = self._spool
        if spool is None:
            raise MuxError("暂存文件已关闭")
        video_bytes = sum(size for _off, size in self._samples)
        audio_samples = self._a_samples if with_audio else []
        audio_bytes = sum(size for _off, size in audio_samples)
        mdat_payload = video_bytes + audio_bytes
        spool.seek(0, os.SEEK_END)
        spool_size = spool.tell()
        # Smoothing can reference a source frame multiple times. Validate each
        # range rather than requiring final samples to cover the spool once.
        for label, samples in (("视频", self._samples), ("音频", audio_samples)):
            for index, (offset, size) in enumerate(samples, 1):
                if offset < 0 or size <= 0 or offset + size > spool_size:
                    raise MuxError(
                        f"{label}样本越界：第 {index} 个样本 "
                        f"offset={offset}, size={size}, spool={spool_size}")
        if mdat_payload > 0xFFFFFFFF - 16:
            mdat_header = struct.pack(">I4sQ", 1, b"mdat", 16 + mdat_payload)
        else:
            mdat_header = struct.pack(">I4s", 8 + mdat_payload, b"mdat")
        media_data_off = len(ftyp) + len(mdat_header)

        video_offsets = []
        pos = media_data_off
        for _offset, size in self._samples:
            video_offsets.append(pos)
            pos += size
        audio_offsets = []
        for _offset, size in audio_samples:
            audio_offsets.append(pos)
            pos += size
        video_trak, video_ms = self._video_trak(video_offsets)

        traks = [video_trak]
        total_ms = video_ms
        if with_audio:
            audio_trak, audio_ms = self._audio_trak(audio_offsets)
            traks.append(audio_trak)
            total_ms = max(total_ms, audio_ms)
        next_track = 3 if with_audio else 2

        # ISO 14496-12：rate(4)+volume(2)+reserved(2)+reserved(8)+pre_defined(4)=20 字节。
        # 此前 pack(">IHh")+10 零只有 18 字节——mvhd 短 2 字节导致 matrix 等字段
        # 整体错位，严格解析器（Windows 播放器/ffprobe）直接判定文件损坏；
        # 自研宽松解析器按 size 遍历未发现（v1.14.1「录像打不开」的真实根因）。
        mvhd = _full(b"mvhd", 0, 0, struct.pack(">IIII", 0, 0, 1000, total_ms)
                     + struct.pack(">IH", 0x00010000, 0x0100)   # rate + volume
                     + b"\x00" * 14                             # reserved2+8 + pre_defined4
                     + _MATRIX
                     + b"\x00" * 24 + struct.pack(">I", next_track))
        moov = _box(b"moov", mvhd + b"".join(traks))

        out = Path(out_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = None
        try:
            with tempfile.NamedTemporaryFile(
                    mode="w+b", prefix=out.name + ".", suffix=".partial",
                    dir=str(out.parent), delete=False) as f:
                tmp_path = Path(f.name)
                f.write(ftyp)
                f.write(mdat_header)
                for samples in (self._samples, audio_samples):
                    for offset, size in samples:
                        spool.seek(offset)
                        remaining = size
                        while remaining:
                            chunk = spool.read(min(1024 * 1024, remaining))
                            if not chunk:
                                raise MuxError("样本暂存数据提前结束")
                            f.write(chunk)
                            remaining -= len(chunk)
                f.write(moov)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp_path, out)
            tmp_path = None
            self._finalized = True
            return out
        finally:
            if tmp_path is not None:
                try:
                    tmp_path.unlink(missing_ok=True)
                except OSError:
                    pass
            self.close()
