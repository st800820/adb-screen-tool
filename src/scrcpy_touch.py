# -*- coding: utf-8 -*-
"""scrcpy 触控直控会话（control-only，无视频流）。

复用内嵌 scrcpy server（默认 5.2，可回退 2.4），以 `video=false audio=false control=true`
启动，只开控制通道：
- 鼠标点击/拖拽映射为 TYPE_INJECT_TOUCH_EVENT（32 字节定长消息）
- 坐标空间 = 设备实际分辨率（调用方用 wm size 取得后传入）

控制消息格式（scrcpy 2.4 control_msg.h）
    type(1)=0x02 + action(1) + pointer_id(8) + x(4) + y(4)
    + width(2) + height(2) + pressure(2) + action_button(4) + buttons(4)
    action: 0=DOWN 1=UP 2=MOVE；pointer_id=-1（通用手指）；
    pressure down/move=0xFFFF、up=0；action_button/buttons 左键=1。

设备可能异步回发剪贴板等 device message，需定期 drain（read 丢弃），
否则发送缓冲堆积可能阻塞。socket 收发均加锁，支持 UI 线程外调用。
"""

from tool_log import log_warn
from scrcpy_protocol import active_version, get_protocol
from scrcpy_session import (pkill_scoped, push_server_locked, server_cmd,
                            session_begin, session_end)
import collections
import random
import socket
import struct
import subprocess
import threading
import time
from pathlib import Path

TOUCH_TYPE = 0x02
ACTION_DOWN, ACTION_UP, ACTION_MOVE = 0, 1, 2
POINTER_ID_GENERIC = 0xFFFFFFFFFFFFFFFF
BTN_PRIMARY = 1
MAX_PRESSURE = 0xFFFF


class TouchError(RuntimeError):
    pass


def touch_msg(action, x, y, width, height, buttons=BTN_PRIMARY):
    """构造一条 TYPE_INJECT_TOUCH_EVENT 控制消息（32 字节定长，scrcpy 2.4）。

    独立成函数：ScrcpyMirror 的「视频流 + 控制通道」会话与 TouchSession 共用同一格式。
    大端字节布局（与 server 端 ControlMessageReader 逐字段对齐，总长 32）：
        type u8(0x02) | action u8 | pointer_id u64 | x i32 | y i32 |
        width u16 | height u16 | pressure u16 | action_button u32 | buttons u32
    DOWN：pressure=0xFFFF、action_button=1、buttons=1；
    MOVE：pressure=0xFFFF、action_button=0、buttons=1；
    UP  ：pressure=0、action_button=0、buttons=0。
    （v1.19 修正：旧格式把 pressure 打成 4 字节导致后续字段全部错位、总长 38 被截成 32，
    设备端实际收到的是 pressure=0 / action_button=0xFFFF0001 的畸形事件。）
    """
    if action == ACTION_UP:
        pressure, action_button, buttons = 0, 0, 0
    elif action == ACTION_DOWN:
        pressure, action_button = MAX_PRESSURE, BTN_PRIMARY
    else:  # ACTION_MOVE
        pressure, action_button = MAX_PRESSURE, 0
    return struct.pack(
        ">BBQIIHHHII",
        TOUCH_TYPE, action, POINTER_ID_GENERIC,
        int(x), int(y), int(width), int(height),
        pressure, action_button, int(buttons) & 0xFFFFFFFF,
    )


class TouchSession:
    """一条 scrcpy 控制通道：tap / swipe 注入。"""

    def __init__(self, adb, serial: str, jar_path: Path, width: int, height: int,
                 version=None):
        self.adb = adb
        self.serial = serial
        self.jar_path = Path(jar_path)
        self.spec = get_protocol(version or active_version())
        self.version = self.spec.version
        self.width = int(width)
        self.height = int(height)
        self.proc = None
        self.sock = None
        self.port = 0
        self.scid = random.randint(1, 0x7FFFFFFF)
        self._lock = threading.Lock()
        self._server_lines = collections.deque(maxlen=100)
        self._server_thread = None

    def _serial_args(self, args):
        """带 -s 的参数前缀：固定 self.serial，不依赖 adb.serial（多设备不串台）。"""
        serial = self.serial or getattr(self.adb, "serial", "")
        return (["-s", serial] if serial else []) + list(args)

    def _drain_server(self, proc):
        stream = getattr(proc, "stdout", None)
        if stream is None:
            return
        try:
            for raw in iter(stream.readline, b""):
                line = raw.decode("utf-8", "replace").rstrip()
                if line:
                    self._server_lines.append(line)
        except Exception as exc:
            log_warn("scrcpy_touch", exc)

    # ---------- 启动 ----------
    def start(self):
        if not self.jar_path.exists():
            raise TouchError(f"缺少 server jar：{self.jar_path}")
        ok, msg = session_begin(self.adb, self.serial, self)
        if not ok:
            raise TouchError(msg)
        try:
            self._start_server()
        except Exception as exc:
            log_warn("scrcpy_touch", exc)
            session_end(self.adb, self.serial, self)
            raise

    def _start_server(self):
        push_server_locked(self.adb, self.serial, self.jar_path, TouchError,
                           self.spec.remote_jar)
        self.port = self._free_port()
        rc, out, err = self.adb.run(
            self._serial_args(["forward", f"tcp:{self.port}",
                               f"localabstract:scrcpy_{self.scid:08x}"]), timeout=20)
        if rc != 0:
            raise TouchError(f"端口转发失败：{(err or out).strip()[:200]}")

        args = [
            "log_level=info",
            "video=false", "audio=false",
            "control=true", "tunnel_forward=true",
            "send_dummy_byte=false",
        ]
        cmd = server_cmd(self.adb, self.serial, self.scid, args,
                         self.spec.remote_jar, version=self.version)
        self.proc = subprocess.Popen(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL, startupinfo=self.adb._startupinfo())
        self._server_thread = threading.Thread(
            target=self._drain_server, args=(self.proc,),
            name="scrcpy-touch-log", daemon=True)
        self._server_thread.start()
        try:
            self.sock = self._connect(8)
            # 立即发一个无副作用事件验证通道（ACTION_MOVE 单点原位，设备不响应动作）
            try:
                self._send_touch(ACTION_MOVE, self.width // 2, self.height // 2)
            except OSError as exc:
                raise TouchError(f"控制通道不可用：{exc}")
        except Exception as exc:
            log_warn("scrcpy_touch", exc)
            try:
                self.stop()
            except Exception as exc:
                log_warn("scrcpy_touch", exc)
            raise

    def _free_port(self) -> int:
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
        s.close()
        return port

    def _connect(self, deadline_s: float):
        """循环连接直到 socket 稳定可读（EOF 则重试，同录制侧经验）。"""
        end = time.time() + deadline_s
        while time.time() < end:
            try:
                sock = socket.create_connection(("127.0.0.1", self.port), timeout=1.5)
            except OSError:
                time.sleep(0.15)
                continue
            sock.settimeout(0.8)
            try:
                first = sock.recv(1)
            except socket.timeout:
                return sock          # 无数据但连接保持 = 已就绪（control 无探活字节）
            if first:
                return sock          # 收到 device message 也算就绪
            sock.close()             # EOF：设备端未就绪
            time.sleep(0.15)
        raise TouchError("连接 scrcpy 控制通道超时")

    # ---------- 注入 ----------
    def _msg(self, action, x, y, buttons):
        return touch_msg(action, x, y, self.width, self.height, buttons)

    def _send_touch(self, action, x, y, buttons=BTN_PRIMARY):
        data = self._msg(action, x, y, buttons)
        with self._lock:
            if not self.sock:
                raise TouchError("会话未启动")
            self.sock.sendall(data)

    def drain(self):
        """读掉设备回发消息（剪贴板等），防止接收缓冲堆积。

        v1.20.0（#8）：与 `_send_touch` 共用 `_lock`，try/finally 保证异常后
        恢复 blocking 与超时；否则后续 sendall 可能报 BlockingIOError。
        """
        with self._lock:
            s = self.sock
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
            except OSError:
                pass
            finally:
                try:
                    s.setblocking(True)
                    s.settimeout(1.0)
                except OSError:
                    pass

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
            self._send_touch(ACTION_MOVE,
                             x1 + (x2 - x1) * t, y1 + (y2 - y1) * t)
            time.sleep(ms / steps / 1000)
        self._send_touch(ACTION_MOVE, x2, y2)
        self._send_touch(ACTION_UP, x2, y2, buttons=0)

    # ---------- 停止 ----------
    def stop(self):
        with self._lock:
            if self.sock:
                try:
                    self.sock.close()
                except Exception as exc:
                    log_warn("scrcpy_touch", exc)
                self.sock = None
        # 关闭控制通道 + 断 adb shell（exec 启动的 server 即退出），再按 scid 精确兜底
        proc = self.proc
        if proc is not None:
            try:
                proc.terminate()
                proc.wait(timeout=3)
            except Exception as exc:
                log_warn("scrcpy_touch", exc)
                try:
                    proc.kill()
                except Exception as exc:
                    log_warn("scrcpy_touch", exc)
            try:
                if getattr(proc, "stdout", None):
                    proc.stdout.close()
            except Exception as exc:
                log_warn("scrcpy_touch", exc)
        self.proc = None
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
            log_warn("scrcpy_touch", exc)

    @property
    def alive(self):
        return self.sock is not None
