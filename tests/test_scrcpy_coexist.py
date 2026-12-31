# -*- coding: utf-8 -*-
"""同设备录制 + 真投屏/触控镜像共存单测（v1.21.0）。"""
import sys
import tempfile
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import scrcpy_record as sr  # noqa: E402
import scrcpy_touch as st  # noqa: E402
import scrcpy_session as ss  # noqa: E402
import scrcpy_protocol as sp  # noqa: E402


class FakeAdb:
    adb_path = "adb.exe"

    def __init__(self, serial="DEV", remote_size=0):
        self.serial = serial
        self.remote_size = remote_size
        self.shell_on_calls = []
        self.push_calls = []
        self.run_calls = []
        self._push_lock = threading.Lock()
        self.concurrent_pushes = 0
        self.max_concurrent_pushes = 0

    def _s(self, args):
        return ["-s", self.serial] + list(args)

    def shell_on(self, serial, cmd, timeout=30):
        self.shell_on_calls.append((serial, cmd))
        if cmd.startswith("ls -l ") and self.remote_size:
            return f"-rw-rw-rw- 1 shell shell {self.remote_size} 2026-12-31 08:00 scrcpy-server.jar"
        return ""

    def shell(self, cmd, timeout=30):
        return ""

    def push(self, local, remote, timeout=300, serial=""):
        with self._push_lock:
            self.concurrent_pushes += 1
            self.max_concurrent_pushes = max(self.max_concurrent_pushes,
                                            self.concurrent_pushes)
        try:
            self.push_calls.append((local, remote, serial))
            return 0, "", ""
        finally:
            with self._push_lock:
                self.concurrent_pushes -= 1

    def run(self, args, timeout=30):
        self.run_calls.append(list(args))
        return 0, "", ""

    def _startupinfo(self):
        return None


class CoexistTests(unittest.TestCase):
    def test_server_cmd_uses_exec_and_scoped_serial(self):
        adb = FakeAdb("DEV1")
        cmd = ss.server_cmd(adb, "DEV1", 0x1234ABCD,
                            ["log_level=info", "video=true"])
        self.assertEqual(cmd[:4], ["adb.exe", "-s", "DEV1", "shell"])
        self.assertEqual(cmd[4:7],
                         ["CLASSPATH=" + ss.remote_jar_for(), "exec", "app_process"])
        self.assertIn("scid=1234abcd", cmd)
        self.assertIn("video=true", cmd)
        self.assertIn(sp.get_protocol().version, cmd)

    def test_scoped_pkill_never_kills_global_server(self):
        adb = FakeAdb("DEV1")
        ss.pkill_scoped(adb, "DEV1", 0x0000002A)
        self.assertEqual(adb.shell_on_calls, [("DEV1", "pkill -f '[s]cid=0000002a'")])

    def test_push_locked_skips_same_size_and_serializes(self):
        with tempfile.TemporaryDirectory() as td:
            jar = Path(td) / "scrcpy-server.jar"
            jar.write_bytes(b"x" * 69007)
            adb = FakeAdb("DEV1", remote_size=69007)
            ss.push_server_locked(adb, "DEV1", jar, sr.ScrcpyError)
            self.assertEqual(adb.push_calls, [])
            # 远端大小不同则推送
            adb.remote_size = 123
            ss.push_server_locked(adb, "DEV1", jar, sr.ScrcpyError)
            self.assertEqual(len(adb.push_calls), 1)
            self.assertEqual(adb.push_calls[0][2], "DEV1")

    def test_same_device_session_is_mutually_exclusive(self):
        """真机实测同设备无法同时跑 2 个 scrcpy 2.4 server → 显式互斥并提示。"""
        with tempfile.TemporaryDirectory() as td:
            jar = Path(td) / "scrcpy-server.jar"
            jar.write_bytes(b"jar")
            adb = FakeAdb("TV")
            r = sr.ScrcpyRecorder(adb, "TV", jar)
            t = st.TouchSession(adb, "TV", jar, 1920, 1080)
            ok, msg = ss.session_begin(adb, "TV", r)
            self.assertTrue(ok)
            ok2, msg2 = ss.session_begin(adb, "TV", t)
            self.assertFalse(ok2)
            self.assertIn("已有录制/真投屏/触控镜像会话", msg2)
            # 不同设备不受影响
            ok3, _ = ss.session_begin(adb, "OTHER", t)
            self.assertTrue(ok3)
            ss.session_end(adb, "TV", r)
            ss.session_end(adb, "OTHER", t)
            ok4, _ = ss.session_begin(adb, "TV", t)
            self.assertTrue(ok4)
            ss.session_end(adb, "TV", t)

    def test_two_sessions_stop_only_their_own_scid(self):
        with tempfile.TemporaryDirectory() as td:
            jar = Path(td) / "scrcpy-server.jar"
            jar.write_bytes(b"jar")
            adb = FakeAdb("TV")
            rec = sr.ScrcpyRecorder(adb, "TV", jar)
            touch = st.TouchSession(adb, "TV", jar, 1920, 1080)
            rec.scid = 0x11111111
            touch.scid = 0x22222222
            touch.port = 45678
            rec.stop()
            touch.stop()
            cmds = [c for _, c in adb.shell_on_calls]
            self.assertIn("pkill -f '[s]cid=11111111'", cmds)
            self.assertIn("pkill -f '[s]cid=22222222'", cmds)
            self.assertFalse(any("pkill -f com.genymobile.scrcpy.Server" in c for c in cmds))
            self.assertEqual(adb.run_calls[-1],
                             ["-s", "TV", "forward", "--remove", "tcp:45678"])


if __name__ == "__main__":
    unittest.main()
