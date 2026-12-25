# -*- coding: utf-8 -*-
"""真投屏（视频流镜像）：scrcpy H.264 流 → 内置 ffmpeg 软解 → RGB24 帧。

与「触控镜像」的区别
--------------------
- 触控镜像（TouchMirrorDialog）：exec-out screencap 轮询，约 0.8 s/帧，只适合点按操作；
- 真投屏（本模块）：scrcpy server 推 H.264 视频流（mp4 协议：meta + 12B 帧头），
  管道灌给内置 `ffmpeg -f h264 -i pipe:0 -f rawvideo -pix_fmt rgb24 pipe:1`，
  取回固定尺寸 RGB24 帧交给界面绘制，接近实时（弱盒子实测 8~15 fps）。

设计
----
- 复用 `ScrcpyRecorder` 的握手 / 收流 / 帧头解析（`_handshake_meta` / `_pump_mp4`），
  只覆写「帧去哪」：`_after_meta` 起 ffmpeg、`_on_video_*` 把 Annex-B 帧写进 stdin；
- 读 socket 一个线程（`_read_loop` → `pump`），读 ffmpeg stdout 一个线程（`_decode_loop`），
  界面线程只轮询 `latest()` 取最新一帧（不跨线程碰 Qt 对象）；
- 输出尺寸固定为 `box_w × box_h`：ffmpeg 先等比缩到框内再补黑边（pad），
  因此设备中途旋转、分辨率变化都不会让帧长错位；
- 不落盘、不新增依赖（ffmpeg 为录制 faststart 已有的内置组件）。

用法::

    m = ScrcpyMirror(adb, serial, asset_path("scrcpy-server.jar"), ffmpeg_exe,
                     box_w=960, box_h=540)
    m.start(max_size=960, bit_rate=4_000_000, max_fps=30)
    seq, rgb = m.latest()        # 轮询；seq 变化即新帧
    m.stop()
"""

import socket
import subprocess
import threading
import time

from scrcpy_record import ScrcpyRecorder, ScrcpyError  # noqa: F401（对外再导出）
from scrcpy_touch import (  # noqa: F401
    ACTION_DOWN, ACTION_MOVE, ACTION_UP, BTN_PRIMARY, touch_msg,
)

# 画质档位： (显示名, scrcpy 编码长边上限, 界面框长边上限, 码率 Mbps, 帧率上限)
QUALITY_PRESETS = (
    ("流畅", 640, 640, 3, 24),
    ("标准", 960, 960, 5, 30),
    ("清晰", 1280, 1280, 8, 30),
)


def box_for(screen_wh, long_side: int):
    """按设备分辨率与目标长边算输出框（保持纵横比，偶数宽高）。"""
    w, h = int(screen_wh[0]), int(screen_wh[1])
    if w <= 0 or h <= 0:
        return (long_side, long_side * 9 // 16 // 2 * 2)
    scale = float(long_side) / max(w, h)
    bw = max(2, int(round(w * scale / 2.0)) * 2)
    bh = max(2, int(round(h * scale / 2.0)) * 2)
    return bw, bh


class ScrcpyMirror(ScrcpyRecorder):
    """scrcpy H.264 视频流 → ffmpeg → RGB24 帧（真投屏后端）。

    CONTROL=True：同一条 scrcpy 会话里顺带连上控制 socket，`tap/swipe` 做鼠标直控
    （实测不能再起第二个 control-only server：设备端只允许一个 scrcpy server 实例）。
    """

    CONTROL = True

    def __init__(self, adb, serial: str, jar_path, ffmpeg_path, box_w: int = 960,
                 box_h: int = 540, screen_w: int = 0, screen_h: int = 0):
        super().__init__(adb, serial, jar_path)
        self.ffmpeg_path = str(ffmpeg_path)
        self.box_w = int(box_w)
        self.box_h = int(box_h)
        self.screen_w = int(screen_w or 0)      # 设备物理屏幕尺寸（wm size）
        self.screen_h = int(screen_h or 0)
        self.proc = None
        self.ctrl_sock = None
        self._ctrl_lock = threading.Lock()
        self.decoded = 0
        self.stderr_tail = ""
        self._lock = threading.Lock()
        self._latest = None          # (seq, rgb24 bytes)
        self._seq = 0
        self._stop_evt = threading.Event()
        self._rd_thread = None
        self._dec_thread = None
        self._err_thread = None
        self._t_start = 0.0

    # ---------- 生命周期 ----------
    def start(self, max_size: int = 960, bit_rate: int = 5_000_000,
              max_fps: int = 30):
        """启动 scrcpy 服务端 + ffmpeg 解码。返回后即可轮询 latest()。"""
        self._stop_evt.clear()
        self._latest = None
        self._seq = 0
        self.decoded = 0
        self.stderr_tail = ""
        self._t_start = time.time()
        super().start(None, mode="mp4", audio=False, max_size=max_size,
                      bit_rate=bit_rate, max_fps=max_fps)
        self._rd_thread = threading.Thread(
            target=self._read_loop, name="scrcpy-mirror-read", daemon=True)
        self._rd_thread.start()

    def stop(self):
        self._stop_evt.set()
        for s in (self.ctrl_sock, self.sock):
            try:
                if s:
                    s.close()          # 让阻塞在 recv 的读线程立刻退出
            except Exception:
                pass
        self.ctrl_sock = None
        if self._rd_thread is not None:
            self._rd_thread.join(timeout=1.5)
            self._rd_thread = None
        try:
            super().stop()
        except Exception:
            pass
        p = self.proc
        if p is not None:
            try:
                if p.stdin:
                    p.stdin.close()
            except Exception:
                pass
            try:
                p.wait(timeout=1.0)
            except Exception:
                try:
                    p.terminate()
                except Exception:
                    pass
                try:
                    p.wait(timeout=1.0)
                except Exception:
                    try:
                        p.kill()
                    except Exception:
                        pass
        if self._dec_thread is not None:
            self._dec_thread.join(timeout=1.0)
            self._dec_thread = None
        self.proc = None

    # ---------- 协议钩子（父类 _handshake_meta / _feed_stream 调用） ----------
    def _after_video_connect(self):
        """视频 socket 就绪后立刻连控制 socket（server accept 顺序：video → control）。

        这里不等探活字节：视频 socket 已证明 server 起来了，控制 socket 连接会被
        adb forward 排队，server accept 后即可用；提前读 1 字节反而白等 1.5 秒超时。
        """
        end = time.time() + 8
        last = None
        while time.time() < end:
            try:
                s = socket.create_connection(("127.0.0.1", self.port), timeout=1.5)
                s.settimeout(1.0)
                self.ctrl_sock = s
                return
            except OSError as exc:
                last = exc
                time.sleep(0.1)
        raise ScrcpyError(f"连接 scrcpy 控制通道超时：{last}")

    def _after_meta(self):
        """握手拿到 width/height：不建 mux，起 ffmpeg 并初始化收流状态。"""
        self._t0 = time.time()
        self._streams = {"v": {"sock": self.sock, "buf": bytearray(),
                               "want": 12, "kind": "header"}}
        self._start_ffmpeg()

    def _on_video_config(self, payload):
        self._feed(payload)

    def _on_video_frame(self, pts, payload, key):
        self._feed(payload)

    def _on_audio_config(self, payload):
        pass

    def _on_audio_frame(self, pts, payload):
        pass

    # ---------- ffmpeg 解码 ----------
    def _start_ffmpeg(self):
        w, h = self.box_w, self.box_h
        vf = (f"scale={w}:{h}:force_original_aspect_ratio=decrease,"
              f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2")
        args = [
            self.ffmpeg_path, "-hide_banner", "-loglevel", "error",
            "-fflags", "nobuffer", "-flags", "low_delay",
            "-probesize", "32", "-analyzeduration", "0",
            "-f", "h264", "-i", "pipe:0",
            "-vf", vf, "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1",
        ]
        si = None
        try:
            si = self.adb._startupinfo()
        except Exception:
            pass
        self.proc = subprocess.Popen(
            args, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, startupinfo=si)
        self._err_thread = threading.Thread(
            target=self._drain_err, name="scrcpy-mirror-err", daemon=True)
        self._err_thread.start()
        self._dec_thread = threading.Thread(
            target=self._decode_loop, name="scrcpy-mirror-dec", daemon=True)
        self._dec_thread.start()

    def _drain_err(self):
        p = self.proc
        if p is None or p.stderr is None:
            return
        try:
            for raw in iter(p.stderr.readline, b""):
                line = raw.decode("utf-8", "replace").strip()
                if line:
                    self.stderr_tail = (self.stderr_tail + "\n" + line)[-2000:]
        except Exception:
            pass

    def _decode_loop(self):
        """从 ffmpeg stdout 攒满 box_w*box_h*3 字节即为一帧 RGB24。"""
        p = self.proc
        if p is None or p.stdout is None:
            return
        fb = self.box_w * self.box_h * 3
        buf = bytearray()
        try:
            while True:
                chunk = p.stdout.read(fb - len(buf))
                if not chunk:
                    break
                buf += chunk
                if len(buf) >= fb:
                    with self._lock:
                        self._seq += 1
                        self._latest = (self._seq, bytes(buf[:fb]))
                        self.decoded += 1
                    del buf[:fb]
        except Exception as exc:
            self.stderr_tail = (self.stderr_tail + f"\n decode: {exc}")[-2000:]

    def _feed(self, data: bytes):
        p = self.proc
        if p is None or p.stdin is None:
            return
        try:
            p.stdin.write(data)
            p.stdin.flush()
        except (BrokenPipeError, OSError, ValueError):
            self.stream_error = self.stream_error or "ffmpeg 解码进程已退出"

    def _read_loop(self):
        while not self._stop_evt.is_set() and not self.eof:
            try:
                self.pump(0.25)
            except Exception as exc:
                if not self._stop_evt.is_set():
                    self.stream_error = self.stream_error or f"收流异常：{exc}"
                break
        try:
            if self.proc is not None and self.proc.stdin is not None:
                self.proc.stdin.close()      # 通知 ffmpeg：输入结束
        except Exception:
            pass

    # ---------- 取帧 ----------
    def latest(self):
        """返回 (seq, rgb24_bytes)；尚无帧时返回 None。seq 变化代表新帧。"""
        with self._lock:
            return self._latest

    def fps(self):
        """自启动以来的平均解码帧率（界面状态栏用）。"""
        dt = max(1e-3, time.time() - self._t_start)
        return self.decoded / dt

    @property
    def alive(self):
        return self.proc is not None and self.proc.poll() is None

    @property
    def control_ready(self):
        return self.ctrl_sock is not None

    # ---------- 鼠标直控（同一会话的控制 socket，32 字节 touch 消息） ----------
    def set_screen_size(self, width: int, height: int):
        """设置设备物理屏幕尺寸（wm size，按视频方向校正）；鼠标直控换算用。"""
        self.screen_w = int(width or 0)
        self.screen_h = int(height or 0)

    def to_video_xy(self, x, y):
        """物理坐标 → 视频坐标空间（协议要求 x/y 与 screenWidth/Height 同一空间）。

        scrcpy 服务端用 Device.getPhysicalPoint(position) 把客户端视频空间的坐标
        映射回物理屏幕；若直接发物理坐标而 screen 字段填编码宽高（960×544），
        设备会把坐标再放大 1920/960 ≈ 2 倍（v1.19 用 pointer_location 叠加层实测踩坑）。
        """
        sw, sh = self.screen_w, self.screen_h
        if sw > 0 and sh > 0 and (sw != self.width or sh != self.height):
            vx = int(round(int(x) * self.width / sw))
            vy = int(round(int(y) * self.height / sh))
            return (min(self.width - 1, max(0, vx)), min(self.height - 1, max(0, vy)))
        return int(x), int(y)

    def _send_touch(self, action, x, y, buttons=BTN_PRIMARY):
        vx, vy = self.to_video_xy(x, y)
        data = touch_msg(action, vx, vy, self.width, self.height, buttons)
        with self._ctrl_lock:
            s = self.ctrl_sock
            if s is None:
                raise ScrcpyError("控制通道未建立")
            s.sendall(data)

    def tap(self, x, y):
        self._send_touch(ACTION_DOWN, x, y)
        time.sleep(0.02)
        self._send_touch(ACTION_UP, x, y, buttons=0)

    def swipe(self, x1, y1, x2, y2, ms=300):
        ms = max(80, int(ms))
        steps = max(4, min(40, ms // 16))
        self._send_touch(ACTION_DOWN, x1, y1)
        for i in range(1, steps):
            t = i / steps
            self._send_touch(ACTION_MOVE, x1 + (x2 - x1) * t, y1 + (y2 - y1) * t)
            time.sleep(ms / steps / 1000)
        self._send_touch(ACTION_MOVE, x2, y2)
        self._send_touch(ACTION_UP, x2, y2, buttons=0)

    def drain_control(self):
        """读掉设备回发消息（剪贴板/确认等），防止控制 socket 接收缓冲堆积。"""
        s = self.ctrl_sock
        if s is None:
            return
        try:
            s.setblocking(False)
            while True:
                try:
                    if not s.recv(65536):
                        break
                except BlockingIOError:
                    break
            s.setblocking(True)
            s.settimeout(1.0)
        except OSError:
            pass
