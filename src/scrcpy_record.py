# -*- coding: utf-8 -*-
"""scrcpy 内嵌录制（M1 裸流 / M2 MP4 封装 / M3 可选音频）。

设计要点
--------
- 内嵌设备端 `scrcpy-server.jar`（2.4，69KB）与 `scrcpy-server-v5.2`（5.2，735KB），
  默认 5.2，可用环境变量 `ADBTOOL_SCRCPY_VERSION=2.4` 回退；不引入 SDL，保持单文件。
- 双版本协议差异（首参、握手头、帧标志位、session 包）统一由 `scrcpy_protocol.py` 描述。
- 三种路径：
  - `mode="raw"`（M1）：`raw_stream=true`，server 去掉全部协议头，socket 直出
    H.264 Annex-B 裸流，直接落盘（探活字节后即码流）。
  - `mode="mp4", audio=False`（M2）：完整协议——1 字节探活 → 64B 设备名 → 12B
    codec meta（codec id + 宽高）→ 每帧 12B 帧头；帧头 u64 高两位是标志位
    （bit63=config 包即 SPS/PPS，bit62=关键帧），低 56 位为微秒 PTS。
  - `mode="mp4", audio=True`（M3）：再开一条 audio socket（无探活字节）。
    **必须两条 socket 都连完，server 才开始发任何数据**（DesktopConnection.open
    顺序 accept：视频→音频，只对第一条发探活字节）。音频侧先读 4 字节：
    `00000000`=音频不可用（继续录视频）、`00000001`=致命错误、其余=codec id
    （AAC 实测 0x61616380）。随后与视频相同的 12B 帧头协议，
    config 包 = AudioSpecificConfig。
- scid 必须 16 进制下发（服务端 Integer.parseInt(v,16)）；过早连接会立即 EOF，
  必须循环重试直到读到探活字节（见 `_connect_ready`）。
- 音频兼容性：需 Android 11+；部分 MIUI 机型 shell uid 音频捕获返回静态垃圾
  数据（帧解析必然失配），运行时检测到即丢弃音频、视频继续，不视为失败。

用法（命令行自测，见 adbtool.py --scrcpy-test）
------------------
    python src/adbtool.py --scrcpy-test <serial> [秒数]              # M1：落盘 .h264
    python src/adbtool.py --scrcpy-test <serial> [秒数] mp4          # M2：封装 .mp4
    python src/adbtool.py --scrcpy-test <serial> [秒数] mp4 audio    # M3：带音频
"""

from tool_log import log_warn
import collections
import selectors
import socket
import struct
import subprocess
import threading
import time
import random
from pathlib import Path

from mp4mux import H264Mp4Muxer
from scrcpy_protocol import active_version, get_protocol, parse_session_header
from scrcpy_session import (REMOTE_JAR, pkill_scoped, push_server_locked,
                            server_cmd, session_begin, session_end)

REMOTE_JAR = REMOTE_JAR  # 对外兼容旧导入
# 2.4 帧头标志位（保留供旧逻辑/测试引用）；5.2 由 self.spec 决定，见 scrcpy_protocol.py
_FLAG_CONFIG = 1 << 63
_FLAG_KEY = 1 << 62
_PTS_MASK = ~(_FLAG_CONFIG | _FLAG_KEY)
_AUDIO_DISABLED = b"\x00\x00\x00\x00"
_AUDIO_FATAL = b"\x00\x00\x00\x01"
_MAX_VIDEO_PKT = 20 * 1024 * 1024
_MAX_AUDIO_PKT = 100 * 1024


class ScrcpyError(RuntimeError):
    pass


class ScrcpyRecorder:
    """通过 scrcpy server 录制设备画面为 H.264 裸流或 MP4（可选音频）。"""

    # True = 同时开控制通道（视频 socket 之后 server 会 accept 一条控制 socket）；
    # ScrcpyMirror 用它做鼠标直控，录制器不需要。
    CONTROL = False

    def __init__(self, adb, serial: str, jar_path: Path, version=None):
        self.adb = adb
        self.serial = serial
        self.jar_path = Path(jar_path)
        self.spec = get_protocol(version or active_version())   # 协议规格（2.4 / 5.2）
        self.version = self.spec.version
        self._meta_ready = False            # 5.2 需等首个 session 包才拿到宽高
        self.server_proc = None
        self.sock = None          # 视频 socket
        self.audio_sock = None    # 音频 socket（M3）
        self.port = 0
        self.scid = random.randint(1, 0x7FFFFFFF)
        self.mode = "raw"
        self.audio = False
        self.audio_active = False   # 音频流是否可用（运行时判定）
        self.audio_note = ""        # 音频不可用的原因（UI 提示用）
        self.device_name = ""
        self.width = 0
        self.height = 0
        self._mux = None
        self._out_path = None
        self._file = None
        self._bytes = 0
        self._frames = 0
        self._audio_frames = 0
        self._skipped = 0
        self.stream_error = None  # 收流中途异常（尽力封装已完成部分）
        self._t0 = None           # 握手完成（开始收流）的墙钟时间，用于静止画面补齐时长
        self.video_frames = 0     # 最终写入 mux 的视频帧数（含平滑补帧）
        self.keyframes = 0        # 其中被标记为关键帧（IDR）的数量
        self._streams = None      # mp4 收流解析状态（跨 pump 调用保持，半包不丢）
        self.eof = False          # 视频流已结束/失配（收流循环据此退出）
        self._server_lines = collections.deque(maxlen=100)  # server 日志尾部（诊断用）
        self._server_thread = None

    @property
    def live_frames(self):
        """录制进行中已封装的视频帧数（供界面实时判断画面静止/编码器欠载）。"""
        return len(self._mux._pts) if self._mux is not None else 0

    @property
    def server_log(self):
        """scrcpy server 最近输出（stdout/stderr 尾部，最多 100 行，诊断用）。"""
        return "\n".join(self._server_lines)

    def _serial_args(self, args):
        """带 -s 的参数前缀：固定用构造时的 self.serial，不依赖 adb.serial。

        多设备场景下 adb.serial 可能指向别的设备（或为空）；旧实现混用
        adb._s / adb.shell / adb.push，会把 jar 推到别的设备、转发建错、清理落空。
        """
        serial = self.serial or getattr(self.adb, "serial", "")
        return (["-s", serial] if serial else []) + list(args)

    # ---------- 准备 ----------
    def push_server(self):
        if not self.jar_path.exists():
            raise ScrcpyError(f"缺少 server jar：{self.jar_path}")
        push_server_locked(self.adb, self.serial, self.jar_path, ScrcpyError,
                           self.spec.remote_jar)

    def _free_port(self) -> int:
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
        s.close()
        return port

    # ---------- 启动 ----------
    def start(self, out_path: Path, mode="raw", audio=False,
              max_size=1280, bit_rate=8000000, max_fps=30, smooth=True):
        if mode not in ("raw", "mp4"):
            raise ScrcpyError(f"未知模式：{mode}")
        if audio and mode != "mp4":
            raise ScrcpyError("音频仅在 mp4 模式下可用")
        self.mode = mode
        self.audio = audio
        self.smooth = smooth      # 停止时是否做「空洞填充+CFR」平滑重采样
        self.audio_active = False
        self.audio_note = ""
        # out_path 可为 None（仅子类 ScrcpyMirror 用：不解封装、只喂解码器）
        self._out_path = Path(out_path) if out_path is not None else None
        self._mux = None
        self._streams = None
        self.stream_error = None
        self.eof = False
        self.video_frames = 0
        self.keyframes = 0
        ok, msg = session_begin(self.adb, self.serial, self)
        if not ok:
            raise ScrcpyError(msg)
        try:
            self._start_server(out_path, mode, audio, max_size, bit_rate, max_fps)
        except Exception as exc:
            log_warn("scrcpy_record", exc)
            session_end(self.adb, self.serial, self)
            raise
        return self._out_path

    def _start_server(self, out_path, mode, audio, max_size, bit_rate, max_fps):
        self.push_server()
        self.port = self._free_port()
        rc, out, err = self.adb.run(
            self._serial_args(["forward", f"tcp:{self.port}",
                               f"localabstract:scrcpy_{self.scid:08x}"]),
            timeout=20)
        if rc != 0:
            raise ScrcpyError(f"端口转发失败：{(err or out).strip()[:200]}")

        # scid 服务端按 16 进制解析（Integer.parseInt(v,16)），必须传 hex 字符串，
        # 且 socket 名由解析后的 int 以 %08x 生成——传 hex 串两边天然一致。
        args = [
            "log_level=info",
            f"audio={str(audio).lower()}",
            "audio_codec=aac",
            "video=true",
            f"control={str(self.CONTROL).lower()}",
            "tunnel_forward=true",
            "send_dummy_byte=true",
            f"max_size={max_size}",
            f"video_bit_rate={bit_rate}",
            f"max_fps={max_fps}",
        ]
        if mode == "raw":
            # M1：关闭全部协议头，码流直出（2.4 / 5.2 均支持 raw_stream=true）
            args.append("raw_stream=true")
        cmd = server_cmd(self.adb, self.serial, self.scid, args,
                         self.spec.remote_jar, version=self.version)
        self.server_proc = subprocess.Popen(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL, startupinfo=self.adb._startupinfo())
        # server 日志必须持续读走：管道（Windows 约 4–64 KB）写满后 adb shell 会阻塞，
        # server 随之卡死。daemon 线程 drain 并保留尾部供诊断。
        self._server_lines.clear()
        self._server_thread = threading.Thread(
            target=self._drain_server, args=(self.server_proc,),
            name="scrcpy-server-log", daemon=True)
        self._server_thread.start()

        try:
            self.sock, _dummy = self._connect_ready(8, expect_dummy=True)
            self._bytes = 0
            self._frames = 0
            self._audio_frames = 0
            self._skipped = 1
            self._after_video_connect()
            if mode == "raw":
                self._file = open(self._out_path, "wb")
            else:
                self._handshake_meta(audio)
        except Exception as exc:
            log_warn("scrcpy_record", exc)
            # 握手失败也要清理：杀 server、撤端口转发，否则设备端残留进程
            try:
                self.stop()
            except Exception as exc:
                log_warn("scrcpy_record", exc)
            raise
        return self._out_path

    def _drain_server(self, proc):
        """持续读取 scrcpy server 的 stdout/stderr，避免管道写满阻塞（#6）。"""
        stream = getattr(proc, "stdout", None)
        if stream is None:
            return
        try:
            for raw in iter(stream.readline, b""):
                line = raw.decode("utf-8", "replace").rstrip()
                if line:
                    self._server_lines.append(line)
        except Exception as exc:
            log_warn("scrcpy_record", exc)

    def _connect_ready(self, deadline_s: float, expect_dummy=True):
        """循环连接直到可读。返回 (socket, 已消费的首字节)。

        视频 socket 读 1 字节探活作为就绪标志（该字节不属于码流，返回给调用方备案）；
        音频 socket 无探活字节，但 disable code 可能很快到达——同样不能丢，
        以 EOF 则重试、超时即已连上 判定。"""
        end = time.time() + deadline_s
        while time.time() < end:
            try:
                sock = socket.create_connection(("127.0.0.1", self.port), timeout=1.5)
            except OSError:
                time.sleep(0.15)
                continue
            try:
                sock.settimeout(1.5)
                first = sock.recv(1)
            except socket.timeout:
                # 视频：server 已 accept 但探活未到；音频：无探活字节，超时即正常
                return sock, b""
            if first:
                return sock, first
            sock.close()  # EOF：设备端 socket 未就绪，重试
            time.sleep(0.15)
        raise ScrcpyError("连接 scrcpy server 超时（设备端 socket 未就绪，检查 scid 与 jar 版本）")

    def _handshake_meta(self, audio: bool):
        """mp4 模式握手。注意顺序：audio=true 时必须先把音频 socket 也连上，
        server 在 DesktopConnection.open 里顺序 accept，两条连完才开始发任何数据。

        2.4：视频头 12B（codec id + width + height），握手即可初始化下游；
        5.2：视频头 4B（仅 codec id），紧跟 12B session 头（flags+width+height，无载荷）。
        """
        if audio:
            self.audio_sock, extra = self._connect_ready(8, expect_dummy=False)
        name = self._recv_exact(self.sock, 64, stall=5)
        if name is None:
            raise ScrcpyError("连接被关闭（未收到设备名）")
        self.device_name = name.rstrip(b"\x00").decode("utf-8", "replace")
        meta = self._recv_exact(self.sock, self.spec.header_meta_len, stall=5)
        if meta is None:
            raise ScrcpyError("连接被关闭（未收到 codec meta）")
        codec = meta[:4].decode("latin-1")
        if codec != "h264":
            raise ScrcpyError(f"非 H.264 码流：{codec}")
        self._init_streams()
        if self.spec.header_meta_len >= 12:
            self.width, self.height = struct.unpack(">II", meta[4:12])
        else:
            session = self._recv_exact(self.sock, 12, stall=5)
            if session is None:
                raise ScrcpyError("连接被关闭（未收到 session 元数据）")
            parsed = parse_session_header(
                int.from_bytes(session[:8], "big"),
                int.from_bytes(session[8:12], "big"))
            if parsed is None:
                raise ScrcpyError("scrcpy 5.2 session 元数据非法")
            _, self.width, self.height = parsed
        self._after_meta()
        self._meta_ready = True

        if self.audio_sock is not None:
            head = extra + (self._recv_exact(self.audio_sock, 4 - len(extra), stall=8) or b"")
            if len(head) < 4:
                self._drop_audio(f"音频握手不完整（仅 {len(head)} 字节）")
            elif head == _AUDIO_DISABLED:
                self._drop_audio("设备报告音频不可用（Android 11- 或捕获失败）")
            elif head == _AUDIO_FATAL:
                raise ScrcpyError("scrcpy 音频致命错误（设备拒绝启动）")
            else:
                self.audio_active = True

    def _after_video_connect(self):
        """视频 socket 连通后的钩子（此时 server 正等待 accept 后续 socket）。

        录制器：无后续 socket（audio 在 _handshake_meta 里连）；
        ScrcpyMirror：CONTROL=True，在这里连控制 socket。
        """

    def _init_streams(self):
        """初始化视频/音频收流半包状态（跨 pump 调用保持，不丢半帧）。"""
        self._streams = {"v": {"sock": self.sock, "buf": bytearray(),
                               "want": 12, "kind": "header"}}

    def _after_meta(self):
        """拿到 codec meta（self.width/self.height）后的初始化。

        录制器：建 MP4 muxer；ScrcpyMirror 覆写为「起 ffmpeg 解码」。
        """
        self._mux = H264Mp4Muxer(
            self.width, self.height, spool_dir=self._out_path.parent)
        self._t0 = time.time()

    def _on_session_header(self, pts_raw: int, size: int):
        """处理 5.2 的 session 元数据（12B 头本身即全部，无 payload）。

        更新宽高并通知子类，绝不把该头当作媒体帧喂给 mux/ffmpeg。
        """
        parsed = parse_session_header(pts_raw, size)
        if parsed is None:
            raise ScrcpyError(f"session 元数据异常（pts={pts_raw:#x} size={size}）")
        _flags, width, height = parsed
        self.width, self.height = width, height
        self._on_session_meta(width, height)

    def _on_session_meta(self, width: int, height: int):
        """旋转/分辨率变化触发的 session 包钩子（默认仅更新宽高）。"""

    def _drop_audio(self, note: str):
        """音频不可用：关闭音频 socket，视频继续。"""
        self.audio_active = False
        self.audio_note = note
        try:
            if self.audio_sock:
                self.audio_sock.close()
        except Exception as exc:
            log_warn("scrcpy_record", exc)
        self.audio_sock = None

    def _recv_exact(self, sock, n: int, stall=5.0):
        """精确读 n 字节；EOF 返回 None；空闲超过 stall 秒抛 ScrcpyError。"""
        buf = bytearray()
        deadline = time.time() + stall
        while len(buf) < n:
            remaining = deadline - time.time()
            if remaining <= 0:
                raise ScrcpyError(f"等待数据超时（已收 {len(buf)}/{n} 字节）")
            sock.settimeout(min(0.5, remaining))
            try:
                chunk = sock.recv(n - len(buf))
            except socket.timeout:
                continue
            except OSError:
                return None
            if not chunk:
                return None
            buf += chunk
        return bytes(buf)

    # ---------- 收流 ----------
    def pump(self, seconds: float):
        """持续接收，返回累计写入字节数。"""
        if self.mode == "mp4":
            return self._pump_mp4(seconds)
        end = time.time() + seconds
        while time.time() < end:
            try:
                chunk = self.sock.recv(65536)
            except socket.timeout:
                continue
            except OSError:
                break
            if not chunk:
                break
            self._file.write(chunk)
            self._bytes += len(chunk)
        try:
            self._file.flush()
        except Exception as exc:
            log_warn("scrcpy_record", exc)
        return self._bytes

    def _pump_mp4(self, seconds: float):
        """双 socket（视频 + 可选音频）收流。用 selector 轮询，谁有数据读谁；
        音频流解析失配时自动丢弃音频、视频继续（部分 MIUI 音频捕获异常）。

        解析状态（半包缓冲）保存在 self._streams 上、跨 pump() 调用保持：
        GUI 以 pump(0.4) 循环收流，若每次重建状态，跨窗口边界的半帧会被丢弃，
        后续字节全部错位（实测报「视频帧头异常 size=…」甚至整段 0 帧）。
        """
        if self._streams is None:
            self._streams = {"v": {"sock": self.sock, "buf": bytearray(),
                                   "want": 12, "kind": "header"}}
        streams = self._streams
        if self.audio_active and "a" not in streams and self.audio_sock is not None:
            streams["a"] = {"sock": self.audio_sock, "buf": bytearray(),
                            "want": 12, "kind": "header"}
        end = time.time() + seconds
        sel = selectors.DefaultSelector()
        for key, st in streams.items():
            try:
                sel.register(st["sock"], selectors.EVENT_READ, key)
            except Exception as exc:
                log_warn("scrcpy_record", exc)
        try:
            while time.time() < end:
                try:
                    for sk, _ev in sel.select(timeout=0.3):
                        key = sk.data
                        st = streams.get(key)
                        if st is None:
                            continue  # 已被丢弃/注销的流
                        try:
                            chunk = st["sock"].recv(65536)
                        except (OSError, socket.timeout):
                            continue
                        if not chunk:
                            if key == "a":
                                self._drop_audio("音频流提前结束")
                                try:
                                    sel.unregister(sk.fileobj)
                                except Exception as exc:
                                    log_warn("scrcpy_record", exc)
                                streams.pop("a", None)
                                continue
                            self.eof = True
                            return self._bytes  # 视频结束
                        st["buf"] += chunk
                        self._feed_stream(key, st, streams, sel)
                        if key == "a" and not self.audio_active:
                            continue  # 音频已被丢弃，等下一轮
                except ScrcpyError as exc:
                    # 视频流中途失配：停止收流，保留已完成部分（stop 时尽力封装）
                    self.stream_error = str(exc)
                    self.eof = True
                    return self._bytes
        finally:
            try:
                sel.close()
            except Exception as exc:
                log_warn("scrcpy_record", exc)
            self.sock.settimeout(0.5)
        return self._bytes

    def _feed_stream(self, key, st, streams, sel):
        """从缓冲里尽量解析完整帧。视频：session→宽高 / config→参数集 / 数据→帧；
        音频：config→AudioSpecificConfig / 数据→AAC 帧。

        标志位按 self.spec 分派（2.4 与 5.2 的 config/key 位不同）。
        """
        spec = self.spec
        pts_mask = ~(spec.flag_session | spec.flag_config | spec.flag_key)
        while True:
            if st["kind"] == "header":
                if len(st["buf"]) < 12:
                    return
                pts_raw = int.from_bytes(st["buf"][:8], "big")
                size = int.from_bytes(st["buf"][8:12], "big")
                if key == "v" and spec.flag_session and (pts_raw & spec.flag_session):
                    # 5.2 session 包没有 payload：12B 头即 flags/width/height
                    st["buf"] = st["buf"][12:]
                    self._on_session_header(pts_raw, size)
                    continue
                limit = _MAX_AUDIO_PKT if key == "a" else _MAX_VIDEO_PKT
                if size <= 0 or size > limit:
                    if key == "a":
                        self._drop_audio(f"音频帧头异常（size={size}），已丢弃音频")
                        try:
                            sel.unregister(streams["a"]["sock"])
                        except Exception as exc:
                            log_warn("scrcpy_record", exc)
                        streams.pop("a", None)
                    else:
                        raise ScrcpyError(f"视频帧头异常（size={size}）")
                    return
                st["buf"] = st["buf"][12:]
                st["kind"] = "payload"
                st["want"] = size
                st["pts"] = pts_raw
            else:  # payload
                if len(st["buf"]) < st["want"]:
                    return
                payload = bytes(st["buf"][:st["want"]])
                st["buf"] = st["buf"][st["want"]:]
                st["kind"] = "header"
                st["want"] = 12
                pts_raw = st.get("pts", 0)
                if key == "v" and not self._meta_ready:
                    raise ScrcpyError("尚未收到 session 元数据包即收到视频帧")
                self._bytes += len(payload)
                if key == "v":
                    self._frames += 1
                    if pts_raw & spec.flag_config:
                        self._on_video_config(payload)
                    else:
                        self._on_video_frame(pts_raw & pts_mask, payload,
                                             bool(pts_raw & spec.flag_key))
                else:
                    self._audio_frames += 1
                    if pts_raw & spec.flag_config:
                        self._on_audio_config(payload)
                    else:
                        self._on_audio_frame(pts_raw & pts_mask, payload)

    # ---------- 帧去向钩子（默认写入 muxer；ScrcpyMirror 覆写为喂 ffmpeg） ----------
    def _on_video_config(self, payload):
        self._mux.set_config(payload)

    def _on_video_frame(self, pts, payload, key):
        self._mux.add_frame(pts, payload, key=key)

    def _on_audio_config(self, payload):
        self._mux.set_audio_config(payload)

    def _on_audio_frame(self, pts, payload):
        self._mux.add_audio_frame(pts, payload)

    # ---------- 停止 ----------
    def stop(self):
        for fn in (lambda: self.sock and self.sock.close(),
                   lambda: self.audio_sock and self.audio_sock.close(),
                   lambda: self._file and self._file.close()):
            try:
                fn()
            except Exception as exc:
                log_warn("scrcpy_record", exc)
        self.sock = None
        self.audio_sock = None
        self._file = None
        mux_err = None
        if self._mux is not None:
            # 仅在已收到视频 config 且至少收到 1 帧时封装；握手早期失败或整段 0 帧
            # 不写空壳文件（由调用方按 video_frames == 0 给出明确提示）
            if (getattr(self._mux, "sps", None) and getattr(self._mux, "pps", None)
                    and getattr(self._mux, "_pts", None)):
                try:
                    # 静止画面时编码器只在画面变化时出帧，最后帧 PTS 会远小于实际录制时长
                    # （录 5 秒只得 0.3 秒视频）。按墙钟时长补齐尾帧，保证成片时长=录制时长
                    if getattr(self, "_t0", None) and getattr(self._mux, "_pts", None):
                        self._mux.pad_to(int((time.time() - self._t0) * 1_000_000))
                except Exception as exc:
                    log_warn("scrcpy_record", exc)
                try:
                    # 弱设备空洞填充+恒定帧率（失败不阻断封装，保留原始帧）
                    if getattr(self, "smooth", True):
                        try:
                            self._mux.smooth_video()
                        except Exception as exc:
                            log_warn("scrcpy_record", exc)
                    self.video_frames = len(getattr(self._mux, "_pts", []) or [])
                    self.keyframes = len(getattr(self._mux, "_sync", []) or [])
                    self._mux.finalize(self._out_path)
                except Exception as exc:
                    log_warn("scrcpy_record", exc)
                    mux_err = exc
            try:
                self._mux.close()
            except Exception as exc:
                log_warn("scrcpy_record", exc)
            self._mux = None
        # 先断 adb shell（server 用 exec 启动，client 断开即 SIGHUP），再按 scid 精确兜底；
        # 绝不全局 pkill，避免误杀同设备正在进行的真投屏/触控镜像/另一路录制。
        proc = self.server_proc
        if proc is not None:
            try:
                proc.terminate()
                proc.wait(timeout=3)
            except Exception as exc:
                log_warn("scrcpy_record", exc)
                try:
                    proc.kill()
                except Exception as exc:
                    log_warn("scrcpy_record", exc)
            try:
                if getattr(proc, "stdout", None):
                    proc.stdout.close()
            except Exception as exc:
                log_warn("scrcpy_record", exc)
        self.server_proc = None
        serial = self.serial or getattr(self.adb, "serial", "")
        pkill_scoped(self.adb, serial, self.scid)
        session_end(self.adb, serial, self)
        th = self._server_thread
        self._server_thread = None
        if th is not None and th.is_alive():
            th.join(timeout=0.5)
        try:
            self.adb.run(self._serial_args(["forward", "--remove", f"tcp:{self.port}"]),
                         timeout=10)
        except Exception as exc:
            log_warn("scrcpy_record", exc)
        if mux_err is not None:
            raise mux_err

    # ---------- 结果分析 ----------
    @property
    def written(self):
        return self._bytes

    @property
    def frame_count(self):
        return self._frames

    @property
    def audio_frame_count(self):
        return self._audio_frames


def inspect_h264(path):
    """统计 NAL 类型，判断是不是可用的 H.264 裸流（M1 验收）。

    兼容 3/4 字节起始码：MediaCodec 的 csd-0 常以 00 00 01 开头。
    """
    try:
        data = Path(path).read_bytes()
    except OSError as exc:
        return {"ok": False, "error": str(exc)}
    types = {}
    n = 0
    i = 0
    while True:
        j = data.find(b"\x00\x00\x01", i)
        if j < 0:
            break
        if j + 3 >= len(data):
            break
        # 00 00 00 01 归并为一次匹配（跳过前导多余的 0）
        t = data[j + 3] & 0x1F
        types[t] = types.get(t, 0) + 1
        n += 1
        i = j + 3
    names = {1: "P 帧", 5: "IDR 关键帧", 7: "SPS", 8: "PPS", 6: "SEI", 9: "AUD"}
    detail = "，".join(f"{names.get(k, f'NAL{k}')}×{v}" for k, v in sorted(types.items()))
    return {"ok": n > 0 and 7 in types and 5 in types, "size": len(data),
            "nals": n, "types": types, "detail": detail}
