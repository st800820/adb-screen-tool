#!/usr/bin/env python3
"""MP4 无损合并（remux）：把多段 screenrecord 产出的 MP4 合成一个文件。

背景
----
设备端 screenrecord 的单段时长有上限（Android 4.4 等旧系统硬上限 180 秒），
长录制只能分段录制并生成 _part01、_part02 多个文件。本模块把这些分段
在本地**重新封装**为一个连续可播放的 MP4。

技术要点
--------
1. 同一台设备、同一组参数录制的各段，视频轨编码完全一致（H.264 / avc1），
   且每段第一个样本都是 IDR（关键帧），解码器可以从段边界无缝续接。
2. 合并**不重新编码**：H.264 码流原样保留，只重建 moov 里的采样表
   （stts / stsz / stsc / stco / stss）与时长字段，并按段顺序拼接 mdat。
   因此画质无损、速度极快（纯 I/O），体积不增。
3. 各段的时间轴都从 0 开始，首尾相接即天然连续，无需改写时间戳。
4. 只支持 MP4。WebM 属 EBML 容器，结构不同，不在本模块处理范围。

对外接口
--------
    ok, msg = merge_segments([文件1, 文件2, ...], 输出路径)

失败时返回 (False, 原因)，调用方应保留原始分段文件。
"""

from __future__ import annotations
from tool_log import log_warn

import os
import struct
from pathlib import Path

# 需要递归解析的容器 box
CONTAINERS = {b"moov", b"trak", b"mdia", b"minf", b"stbl"}
# 视频轨的判定依据（hdlr 的 handler_type）
HANDLER_VIDEO = b"vide"
# 单次读写块大小
COPY_BUF = 1 << 20


class MergeError(Exception):
    """合并失败（调用方据此保留原始分段）。"""


# ---------------------------------------------------------------- box 解析

class Box:
    """一个 MP4 box：记录类型、原始字节与子结构。"""

    __slots__ = ("type", "raw", "children", "payload_off")

    def __init__(self, btype, raw, payload_off=8):
        self.type = btype
        self.raw = raw
        self.children = None      # 容器 box 才非 None
        self.payload_off = payload_off

    def find(self, btype):
        """在直接子级中查找指定类型的第一个 box。"""
        if not self.children:
            return None
        for c in self.children:
            if c.type == btype:
                return c
        return None

    def find_all(self, btype):
        if not self.children:
            return []
        return [c for c in self.children if c.type == btype]


def parse_box(data, off, end):
    """解析单个 box，返回 (Box, 下一个 box 的偏移)。data 为 bytes。"""
    if off + 8 > end:
        raise MergeError("文件结构损坏：box 头不完整")
    size = int.from_bytes(data[off:off + 4], "big")
    btype = data[off + 4:off + 8]
    header = 8
    if size == 1:
        if off + 16 > end:
            raise MergeError("文件结构损坏：64 位长度头不完整")
        size = int.from_bytes(data[off + 8:off + 16], "big")
        header = 16
    elif size == 0:
        size = end - off
    if size < header or off + size > end:
        raise MergeError(f"文件结构损坏：box {btype.decode('latin-1')} 长度越界")
    raw = data[off:off + size]
    box = Box(btype, raw, header)
    if btype in CONTAINERS:
        box.children = []
        pos = header
        while pos + 8 <= size:
            child, nxt = parse_box(raw, pos, size)
            box.children.append(child)
            pos = nxt
    return box, off + size


def serialize(node):
    """把 box 树重新序列化为字节。"""
    if node.children is None:
        return node.raw
    body = b"".join(serialize(c) for c in node.children)
    return struct.pack(">I", len(body) + 8) + node.type + body


def _mkbox(btype, payload):
    return struct.pack(">I", len(payload) + 8) + btype + payload


# ---------------------------------------------------------------- 采样表

def _u32(data, off):
    return int.from_bytes(data[off:off + 4], "big")


def _u64(data, off):
    return int.from_bytes(data[off:off + 8], "big")


def _version(payload):
    return payload[0] if payload else 0


def parse_stts(box):
    """时间-样本表 → [(count, delta), ...]"""
    p = box.raw[box.payload_off:]
    n = _u32(p, 4)
    out = []
    for i in range(n):
        off = 8 + i * 8
        out.append((_u32(p, off), _u32(p, off + 4)))
    return out


def parse_stsz(box):
    """样本大小表 → [size, ...]"""
    p = box.raw[box.payload_off:]
    uniform = _u32(p, 4)
    count = _u32(p, 8)
    if uniform:
        return [uniform] * count
    return [_u32(p, 12 + i * 4) for i in range(count)]


def parse_stsc(box):
    """样本-块表 → [(first_chunk, samples_per_chunk, sdi), ...]"""
    p = box.raw[box.payload_off:]
    n = _u32(p, 4)
    out = []
    for i in range(n):
        off = 8 + i * 12
        out.append((_u32(p, off), _u32(p, off + 4), _u32(p, off + 8)))
    return out


def parse_chunk_offsets(box):
    """stco / co64 → [offset, ...]"""
    p = box.raw[box.payload_off:]
    n = _u32(p, 4)
    if box.type == b"co64":
        return [_u64(p, 8 + i * 8) for i in range(n)]
    return [_u32(p, 8 + i * 4) for i in range(n)]


def parse_stss(box):
    """关键帧表 → [sample_number(1-based), ...]"""
    p = box.raw[box.payload_off:]
    n = _u32(p, 4)
    return [_u32(p, 8 + i * 4) for i in range(n)]


def expand_stsc(stsc_entries, chunk_count):
    """把 stsc 展开成「每个 chunk 含多少样本」的列表。"""
    result = []
    for i, (first, spc, _sdi) in enumerate(stsc_entries):
        end = stsc_entries[i + 1][0] if i + 1 < len(stsc_entries) else chunk_count + 1
        if first < 1 or end < first:
            raise MergeError("stsc 表越界")
        result.extend([spc] * (end - first))
    return result


def build_stts(entries):
    payload = struct.pack(">II", 0, len(entries))
    for count, delta in entries:
        payload += struct.pack(">II", count, delta)
    return _mkbox(b"stts", payload)


def build_stsz(sizes):
    payload = struct.pack(">III", 0, 0, len(sizes))
    for s in sizes:
        payload += struct.pack(">I", s)
    return _mkbox(b"stsz", payload)


def build_stsc(entries):
    payload = struct.pack(">II", 0, len(entries))
    for first, spc, sdi in entries:
        payload += struct.pack(">III", first, spc, sdi)
    return _mkbox(b"stsc", payload)


def build_stss(numbers):
    payload = struct.pack(">II", 0, len(numbers))
    for n in numbers:
        payload += struct.pack(">I", n)
    return _mkbox(b"stss", payload)


def build_stco(offsets):
    payload = struct.pack(">II", 0, len(offsets))
    for o in offsets:
        payload += struct.pack(">I", o)
    return _mkbox(b"stco", payload)


def build_co64(offsets):
    payload = struct.pack(">II", 0, len(offsets))
    for o in offsets:
        payload += struct.pack(">Q", o)
    return _mkbox(b"co64", payload)


# ---------------------------------------------------------------- 分段解析

class Segment:
    """一个待合并的 MP4 分段。"""

    def __init__(self, path):
        self.path = Path(path)
        self.ftyp = b""
        self.moov = None            # Box
        self.mdat_payload_off = 0   # mdat 负载在文件中的起始偏移
        self.mdat_payload_len = 0
        self.timescale = 90000
        self.movie_timescale = 1000
        self.stts = []
        self.sizes = []
        self.stsc = []
        self.chunk_offsets = []
        self.sync_samples = []
        self.stsd_raw = b""
        self.avcc = b""
        self.sample_count = 0

    @property
    def duration(self):
        """该段的媒体时长（秒）。"""
        total = sum(c * d for c, d in self.stts)
        return total / self.timescale if self.timescale else 0.0


def _locate_top_boxes(f):
    """扫描顶层 box，返回 (moov, mdat, ftyp)。"""
    f.seek(0, os.SEEK_END)
    total = f.tell()
    moov = mdat = None
    ftyp = b""
    off = 0
    while off + 8 <= total:
        f.seek(off)
        head = f.read(16)
        if len(head) < 8:
            break
        size = int.from_bytes(head[0:4], "big")
        btype = head[4:8]
        header = 8
        if size == 1:
            if len(head) < 16:
                break
            size = int.from_bytes(head[8:16], "big")
            header = 16
        elif size == 0:
            size = total - off
        if size < header:
            break
        if btype == b"moov":
            moov = (off, size)
        elif btype == b"mdat":
            mdat = (off, size, header)
        elif btype == b"ftyp":
            f.seek(off)
            ftyp = f.read(size)
        off += size
    return moov, mdat, ftyp


def _extract_avcc(stsd_box):
    """从 stsd 中取出 avcC 负载（用于比对各段编码参数是否一致）。"""
    if stsd_box is None:
        return b""
    data = stsd_box.raw[stsd_box.payload_off:]
    if len(data) < 8:
        return b""
    count = _u32(data, 4)
    pos = 8
    for _ in range(count):
        if pos + 8 > len(data):
            return b""
        size = _u32(data, pos)
        btype = data[pos + 4:pos + 8]
        if btype in (b"avc1", b"avc3"):
            inner = pos + 8
            if inner + 78 > len(data):
                return b""
            q = inner + 78
            while q + 8 <= pos + size:
                csize = _u32(data, q)
                ctype = data[q + 4:q + 8]
                if ctype == b"avcC":
                    return data[q + 8:q + csize]
                q += 8 + csize
        pos += 8 + size
    return b""


def _is_video_trak(trak):
    mdia = trak.find(b"mdia")
    hdlr = mdia.find(b"hdlr") if mdia else None
    if hdlr is None:
        return False
    hp = hdlr.raw[hdlr.payload_off:]
    return len(hp) >= 12 and hp[8:12] == HANDLER_VIDEO


def load_segment(path):
    """解析一个分段文件，返回 Segment。"""
    p = Path(path)
    if not p.exists() or p.stat().st_size < 1024:
        raise MergeError(f"分段文件不存在或过小：{p.name}")
    seg = Segment(p)
    with open(p, "rb") as f:
        moov, mdat, ftyp = _locate_top_boxes(f)
        if moov is None:
            raise MergeError(f"{p.name}：缺少 moov（不是有效的 MP4）")
        if mdat is None:
            raise MergeError(f"{p.name}：缺少 mdat")
        seg.ftyp = ftyp
        f.seek(moov[0])
        seg.moov = parse_box(f.read(moov[1]), 0, moov[1])[0]
        seg.mdat_payload_off = mdat[0] + mdat[2]
        seg.mdat_payload_len = mdat[1] - mdat[2]

        video_trak = None
        for trak in seg.moov.find_all(b"trak"):
            if _is_video_trak(trak):
                video_trak = trak
                break
        if video_trak is None:
            raise MergeError(f"{p.name}：未找到视频轨")

        mdia = video_trak.find(b"mdia")
        mdhd = mdia.find(b"mdhd")
        if mdhd is not None:
            mp = mdhd.raw[mdhd.payload_off:]
            seg.timescale = _u32(mp, 20) if _version(mp) == 1 else _u32(mp, 12)
        mvhd = seg.moov.find(b"mvhd")
        if mvhd is not None:
            mp = mvhd.raw[mvhd.payload_off:]
            seg.movie_timescale = _u32(mp, 20) if _version(mp) == 1 else _u32(mp, 12)

        stbl = mdia.find(b"minf").find(b"stbl")
        stsd = stbl.find(b"stsd")
        stts = stbl.find(b"stts")
        stsz = stbl.find(b"stsz")
        stsc = stbl.find(b"stsc")
        stco = stbl.find(b"stco")
        co64 = stbl.find(b"co64")
        stss = stbl.find(b"stss")
        if not (stts and stsz and stsc and (stco or co64)):
            raise MergeError(f"{p.name}：采样表不完整，无法合并")

        seg.stts = parse_stts(stts)
        seg.sizes = parse_stsz(stsz)
        seg.stsc = parse_stsc(stsc)
        seg.chunk_offsets = parse_chunk_offsets(stco or co64)
        seg.sync_samples = parse_stss(stss) if stss else []
        seg.stsd_raw = stsd.raw[stsd.payload_off:] if stsd else b""
        seg.avcc = _extract_avcc(stsd)
        seg.sample_count = len(seg.sizes)
    return seg


# ---------------------------------------------------------------- 合并主体

def _check_compatible(segs):
    """校验各段是否可合并。"""
    first = segs[0]
    for s in segs[1:]:
        if s.timescale != first.timescale:
            raise MergeError("各段的时间基（timescale）不一致，无法合并")
        if s.stsd_raw != first.stsd_raw:
            raise MergeError("各段的视频编码参数（分辨率/码率）不一致，无法合并")
        if s.avcc and first.avcc and s.avcc != first.avcc:
            raise MergeError("各段的 H.264 参数集不一致，无法合并")


def _update_durations(moov, movie_duration, media_duration):
    """更新 moov 内 mvhd / tkhd / mdhd 的时长字段（长度不变，原地改写）。"""
    mvhd = moov.find(b"mvhd")
    if mvhd is not None:
        raw = bytearray(mvhd.raw)
        p = mvhd.payload_off
        if raw[p] == 1:
            struct.pack_into(">Q", raw, p + 24, int(movie_duration))
        else:
            struct.pack_into(">I", raw, p + 16, int(movie_duration))
        mvhd.raw = bytes(raw)

    for trak in moov.find_all(b"trak"):
        if not _is_video_trak(trak):
            continue
        tkhd = trak.find(b"tkhd")
        if tkhd is not None:
            raw = bytearray(tkhd.raw)
            p = tkhd.payload_off
            if raw[p] == 1:
                struct.pack_into(">Q", raw, p + 28, int(movie_duration))
            else:
                struct.pack_into(">I", raw, p + 20, int(movie_duration))
            tkhd.raw = bytes(raw)
        mdia = trak.find(b"mdia")
        mdhd = mdia.find(b"mdhd") if mdia else None
        if mdhd is not None:
            raw = bytearray(mdhd.raw)
            p = mdhd.payload_off
            if raw[p] == 1:
                struct.pack_into(">Q", raw, p + 24, int(media_duration))
            else:
                struct.pack_into(">I", raw, p + 16, int(media_duration))
            mdhd.raw = bytes(raw)


def _replace_box(parent, btype, new_box):
    """在容器内替换指定类型的 box（不存在则追加）。

    new_box 可以是已序列化的字节（新建的采样表），此时包装成 Box 节点。
    """
    if isinstance(new_box, (bytes, bytearray)):
        new_box = Box(btype, bytes(new_box), 8)
    for i, c in enumerate(parent.children):
        if c.type == btype:
            parent.children[i] = new_box
            return
    parent.children.append(new_box)


def merge_segments(files, out_path):
    """把多个 MP4 分段无损合并为一个 MP4。

    返回 (是否成功, 说明文字)。
    失败时输出文件会被清理，原始分段保持不变。
    """
    paths = [str(p) for p in files]
    if len(paths) < 2:
        return False, "分段少于 2 个，无需合并"

    segs = []
    for p in paths:
        try:
            segs.append(load_segment(p))
        except MergeError as exc:
            return False, str(exc)
        except Exception as exc:  # 兜底：任何解析异常都不应中断录制流程
            log_warn("mp4merge", exc)
            return False, f"解析 {Path(p).name} 失败：{exc}"

    try:
        _check_compatible(segs)
    except MergeError as exc:
        return False, str(exc)

    out = Path(out_path)
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        return False, f"无法创建输出目录：{exc}"

    # ---- 1. 规划 mdat 布局与合并后的采样表 ----
    total_payload = sum(s.mdat_payload_len for s in segs)
    use64 = total_payload + 16 > 0xFFFFFFFF

    moov = segs[0].moov
    # 先定位视频轨（注意 moov 与 segs[0].moov 是同一对象，必须先取再删）
    video_trak = None
    for trak in moov.find_all(b"trak"):
        if _is_video_trak(trak):
            video_trak = trak
            break
    if video_trak is None:
        return False, "重建 moov 时未找到视频轨"
    # 只保留视频轨：Android 的 meta/mett 轨不参与播放，其数据留在 mdat 中无影响
    moov.children = [c for c in moov.children if c.type != b"trak"]
    moov.children.append(video_trak)
    stbl = video_trak.find(b"mdia").find(b"minf").find(b"stbl")

    merged_stts = []
    merged_sizes = []
    merged_chunk_samples = []
    merged_sync = []
    # (段内相对偏移, 该段在合并 mdat 中的起始位置)
    chunk_plan = []
    sample_base = 0
    payload_cursor = 0
    for s in segs:
        chunk_count = len(s.chunk_offsets)
        chunk_samples = expand_stsc(s.stsc, chunk_count)
        if len(chunk_samples) != chunk_count:
            raise MergeError(f"{s.path.name}：stsc 与 stco 描述的块数不一致")
        for off in s.chunk_offsets:
            rel = off - s.mdat_payload_off
            if rel < 0 or rel > s.mdat_payload_len:
                raise MergeError(f"{s.path.name}：chunk 偏移超出 mdat 范围")
            chunk_plan.append((rel, payload_cursor))
        merged_chunk_samples.extend(chunk_samples)
        merged_stts.extend(s.stts)
        merged_sizes.extend(s.sizes)
        merged_sync.extend([n + sample_base for n in s.sync_samples])
        sample_base += s.sample_count
        payload_cursor += s.mdat_payload_len

    # ---- 2. 组装 moov ----
    def compose_moov(mdat_start):
        stts_box = build_stts(merged_stts)
        stsz_box = build_stsz(merged_sizes)
        sc_entries = []
        for i, cnt in enumerate(merged_chunk_samples):
            if sc_entries and sc_entries[-1][1] == cnt and sc_entries[-1][2] == 1:
                continue
            sc_entries.append([i + 1, cnt, 1])
        stsc_box = build_stsc([tuple(e) for e in sc_entries])

        offsets = [mdat_start + base + rel for rel, base in chunk_plan]
        if use64:
            _replace_box(stbl, b"co64", build_co64(offsets))
            stbl.children = [c for c in stbl.children if c.type != b"stco"]
        else:
            _replace_box(stbl, b"stco", build_stco(offsets))
            stbl.children = [c for c in stbl.children if c.type != b"co64"]

        _replace_box(stbl, b"stts", stts_box)
        _replace_box(stbl, b"stsz", stsz_box)
        _replace_box(stbl, b"stsc", stsc_box)
        if segs[0].sync_samples:
            _replace_box(stbl, b"stss", build_stss(merged_sync))
        return serialize(moov)

    media_duration = sum(c * d for c, d in merged_stts)
    media_timescale = segs[0].timescale or 1
    movie_timescale = segs[0].movie_timescale or 1000
    movie_duration = media_duration / media_timescale * movie_timescale

    ftyp_len = len(segs[0].ftyp)
    mdat_header = 16 if use64 else 8
    # stco / co64 为定长，moov 长度与偏移数值无关，故迭代两次即可收敛
    mdat_start = ftyp_len + len(compose_moov(0)) + mdat_header
    final_moov = compose_moov(mdat_start)
    if ftyp_len + len(final_moov) + mdat_header != mdat_start:
        mdat_start = ftyp_len + len(final_moov) + mdat_header
        final_moov = compose_moov(mdat_start)

    _update_durations(moov, movie_duration, media_duration)
    final_moov = serialize(moov)

    # ---- 3. 写文件 ----
    try:
        with open(out, "wb") as fo:
            if segs[0].ftyp:
                fo.write(segs[0].ftyp)
            fo.write(final_moov)
            if use64:
                fo.write(struct.pack(">I", 1) + b"mdat" +
                         struct.pack(">Q", total_payload + 16))
            else:
                fo.write(struct.pack(">I", total_payload + 8) + b"mdat")
            for s in segs:
                with open(s.path, "rb") as fi:
                    fi.seek(s.mdat_payload_off)
                    remain = s.mdat_payload_len
                    while remain > 0:
                        buf = fi.read(min(COPY_BUF, remain))
                        if not buf:
                            break
                        fo.write(buf)
                        remain -= len(buf)
    except OSError as exc:
        try:
            out.unlink()
        except OSError:
            pass
        return False, f"写入合并文件失败：{exc}"

    if not out.exists() or out.stat().st_size <= 0:
        return False, "合并结果为空"

    mb = out.stat().st_size / 1024 / 1024
    return True, (f"已合并 {len(segs)} 个分段 → {out.name}"
                  f"（{mb:.1f} MB，{media_duration / media_timescale:.1f} 秒）")


def probe_duration(path):
    """读取 MP4 的媒体时长（秒）。用于自检与验证。"""
    try:
        return load_segment(path).duration
    except Exception as exc:
        log_warn("mp4merge", exc)
        return 0.0
