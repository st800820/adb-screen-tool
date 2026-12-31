# -*- coding: utf-8 -*-
"""scrcpy 2.4 / 5.2 双协议适配单测。

锁定三个破坏性差异：
1. Server 首参版本校验与远端 jar 路径按版本分派；
2. 握手视频流头 2.4=12B（含宽高）、5.2=4B（仅 codec id）+ 12B session 头（无载荷）；
3. 帧头标志位 2.4 bit63=config/bit62=key，5.2 bit63=session/bit62=config/bit61=key；
   session 头必须被吞掉，绝不能进入 mux/ffmpeg。
"""
import os
import struct
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import scrcpy_protocol as sp  # noqa: E402
import scrcpy_record as sr  # noqa: E402
import scrcpy_session as ss  # noqa: E402
import scrcpy_touch as st  # noqa: E402


class FakeAdb:
    adb_path = "C:/fake/adb.exe"

    def _startupinfo(self):
        return None


class BytesSock:
    def __init__(self, data=b""):
        self.buf = bytearray(data)
        self.closed = False

    def recv(self, n):
        out = bytes(self.buf[:n])
        del self.buf[:n]
        return out

    def settimeout(self, _t):
        pass

    def close(self):
        self.closed = True


class ProbeRecorder(sr.ScrcpyRecorder):
    """只记录协议事件，不建 mux/起 server，便于逐字节验证解析。"""

    def __init__(self, version=None):
        super().__init__(FakeAdb(), "DEV1", Path("unused.jar"), version=version)
        self.events = []

    def _after_meta(self):
        self.events.append(("after_meta", self.width, self.height))

    def _on_session_meta(self, width, height):
        self.events.append(("session_meta", width, height))

    def _on_video_config(self, payload):
        self.events.append(("config", payload))

    def _on_video_frame(self, pts, payload, key):
        self.events.append(("frame", pts, payload, key))

    def feed(self, data: bytes):
        stream = {"sock": self.sock, "buf": bytearray(data),
                  "want": 12, "kind": "header"}
        self._feed_stream("v", stream, {"v": stream}, None)


def pkt(flags_pts: int, payload: bytes) -> bytes:
    return struct.pack(">QI", flags_pts, len(payload)) + payload


def session_hdr(width: int, height: int, client_resize: bool = False) -> bytes:
    """5.2 session 元数据：12B 头本身即全部（flags|width + height），无 payload。"""
    flags = sp.SESSION_FLAG_BIT | (1 if client_resize else 0)
    return struct.pack(">III", flags, width, height)


class ScrcpyProtocolTests(unittest.TestCase):
    def test_specs_and_active_version(self):
        self.assertEqual(sp.get_protocol("2.4").header_meta_len, 12)
        self.assertEqual(sp.get_protocol("5.2").header_meta_len, 4)
        self.assertEqual(sp.get_protocol("5.2").flag_session, 1 << 63)
        self.assertEqual(sp.get_protocol("5.2").flag_config, 1 << 62)
        self.assertEqual(sp.get_protocol("5.2").flag_key, 1 << 61)
        with self.assertRaises(ValueError):
            sp.get_protocol("9.9")
        with mock.patch.dict(os.environ, {"ADBTOOL_SCRCPY_VERSION": "5.2"}):
            self.assertEqual(sp.active_version(), "5.2")
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(sp.active_version(), sp.DEFAULT_SCRCPY_VERSION)

    def test_server_cmd_version_and_remote_jar(self):
        cmd24 = ss.server_cmd(FakeAdb(), "DEV1", 0x1234ABCD, ["video=true"],
                              version="2.4")
        self.assertIn("2.4", cmd24)
        self.assertIn(f"CLASSPATH={sp.PROTOCOLS['2.4'].remote_jar}", cmd24)
        cmd52 = ss.server_cmd(FakeAdb(), "DEV1", 0x1234ABCD, ["video=true"],
                              version="5.2")
        self.assertIn("5.2", cmd52)
        self.assertIn(f"CLASSPATH={sp.PROTOCOLS['5.2'].remote_jar}", cmd52)
        self.assertNotEqual(sp.PROTOCOLS["2.4"].remote_jar,
                            sp.PROTOCOLS["5.2"].remote_jar)
        t = st.TouchSession(FakeAdb(), "DEV1", Path("x.jar"), 1920, 1080,
                            version="5.2")
        self.assertEqual(t.version, "5.2")
        self.assertEqual(t.spec.remote_jar, sp.PROTOCOLS["5.2"].remote_jar)

    def test_parse_session_header(self):
        hdr = session_hdr(1080, 2400)
        pts = int.from_bytes(hdr[:8], "big")
        size = int.from_bytes(hdr[8:12], "big")
        self.assertEqual(sp.parse_session_header(pts, size),
                         (sp.SESSION_FLAG_BIT, 1080, 2400))
        self.assertIsNone(sp.parse_session_header(0, 2400))
        self.assertIsNone(sp.parse_session_header((sp.SESSION_FLAG_BIT << 32), 2400))

    def test_v24_handshake_and_frames_unchanged(self):
        rec = ProbeRecorder(version="2.4")
        name = b"Demo-Device".ljust(64, b"\x00")
        meta = b"h264" + struct.pack(">II", 1920, 1080)
        rec.sock = BytesSock(name + meta)
        rec._handshake_meta(audio=False)
        self.assertEqual(rec.device_name, "Demo-Device")
        self.assertEqual((rec.width, rec.height), (1920, 1080))
        self.assertEqual(rec.events, [("after_meta", 1920, 1080)])

        rec.feed(pkt(1 << 63, b"SPS24") + pkt((1 << 62) | 1000, b"IDR24")
                 + pkt(2000, b"P24"))
        self.assertEqual(rec.events[1:], [
            ("config", b"SPS24"),
            ("frame", 1000, b"IDR24", True),
            ("frame", 2000, b"P24", False),
        ])
        self.assertEqual(rec._bytes, len(b"SPS24IDR24P24"))

    def test_v52_handshake_4B_plus_session_and_frames(self):
        rec = ProbeRecorder(version="5.2")
        name = b"Demo-Phone".ljust(64, b"\x00")
        rec.sock = BytesSock(name + b"h264" + session_hdr(1080, 2400))
        rec._handshake_meta(audio=False)
        self.assertEqual(rec.device_name, "Demo-Phone")
        self.assertEqual((rec.width, rec.height), (1080, 2400))
        self.assertTrue(rec._meta_ready)
        self.assertEqual(rec.events, [("after_meta", 1080, 2400)])

        config = pkt(1 << 62, b"SPS52")
        key = pkt((1 << 61) | 3000, b"IDR52")
        pframe = pkt(4000, b"P52")
        rec.feed(config + key + pframe)
        self.assertEqual(rec._bytes, len(b"SPS52IDR52P52"))
        self.assertEqual(rec.events[1:], [
            ("config", b"SPS52"),
            ("frame", 3000, b"IDR52", True),
            ("frame", 4000, b"P52", False),
        ])

    def test_v52_rotation_session_header_updates_size(self):
        rec = ProbeRecorder(version="5.2")
        rec.sock = BytesSock(b"D".ljust(64, b"\x00") + b"h264"
                             + session_hdr(1080, 2400))
        rec._handshake_meta(audio=False)
        rec.feed(pkt(1 << 62, b"SPS") + pkt(100, b"IDR"))
        # 旋转/分辨率变化：服务端重发 session 头（无 payload）
        rec.feed(session_hdr(2400, 1080, client_resize=True)
                 + pkt(1 << 62, b"SPS2") + pkt(200, b"P"))
        self.assertEqual((rec.width, rec.height), (2400, 1080))
        self.assertEqual(rec.events[-3:], [
            ("session_meta", 2400, 1080),
            ("config", b"SPS2"),
            ("frame", 200, b"P", False),
        ])
        self.assertEqual(rec._bytes, len(b"SPSIDRSPS2P"))

    def test_v52_rejects_bad_session_header(self):
        rec = ProbeRecorder(version="5.2")
        rec.sock = BytesSock(b"D".ljust(64, b"\x00") + b"h264" + b"\x00" * 12)
        with self.assertRaises(sr.ScrcpyError):
            rec._handshake_meta(audio=False)


if __name__ == "__main__":
    unittest.main()
