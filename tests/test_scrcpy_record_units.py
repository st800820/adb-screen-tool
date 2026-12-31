import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import scrcpy_record as sr  # noqa: E402
import scrcpy_touch as st  # noqa: E402


class FakeAdb:
    """adb.serial 故意设成 WRONG，验证 scrcpy 会话只用构造时传入的 serial。"""

    def __init__(self, serial="WRONG"):
        self.adb_path = "C:/fake/adb.exe"
        self.serial = serial
        self.push_calls = []
        self.run_calls = []
        self.shell_on_calls = []
        self.shell_calls = []
        self._s_calls = []

    def _s(self, args):
        self._s_calls.append(list(args))
        return (["-s", self.serial] if self.serial else []) + list(args)

    def _startupinfo(self):
        return None

    def push(self, local, remote, timeout=300, serial=""):
        self.push_calls.append({"local": local, "remote": remote,
                                "serial": serial, "timeout": timeout})
        return 0, "", ""

    def run(self, args, timeout=30):
        self.run_calls.append(list(args))
        return 0, "", ""

    def shell_on(self, serial, cmd, timeout=30):
        self.shell_on_calls.append((serial, cmd))
        return ""

    def shell(self, cmd, timeout=30):
        self.shell_calls.append(cmd)
        return ""


class DummySock:
    def __init__(self):
        self.closed = False
        self.timeout = None

    def settimeout(self, t):
        self.timeout = t

    def close(self):
        self.closed = True


class FakePopen:
    lines = b""
    created = []

    def __init__(self, cmd, **kwargs):
        self.cmd = list(cmd)
        self.kwargs = kwargs
        self.stdout = io.BytesIO(FakePopen.lines)
        self.terminated = False
        self.killed = False
        FakePopen.created.append(self)

    def terminate(self):
        self.terminated = True

    def kill(self):
        self.killed = True

    def wait(self, timeout=None):
        return 0


class _RawRecorder(sr.ScrcpyRecorder):
    def __init__(self, adb, serial, jar):
        super().__init__(adb, serial, jar)
        self.connected = DummySock()

    def _connect_ready(self, deadline_s, expect_dummy=True):
        return self.connected, b"\x00"


class ScrcpyRecordSerialTests(unittest.TestCase):
    def setUp(self):
        FakePopen.created = []
        FakePopen.lines = (b"INFO: scrcpy 2.4 <https://github.com/Genymobile/scrcpy>\n"
                           b"INFO: Device: Z93A\n")

    def _rec(self, td):
        jar = Path(td) / "scrcpy-server.jar"
        jar.write_bytes(b"jar")
        adb = FakeAdb(serial="WRONG")
        rec = _RawRecorder(adb, "RIGHT", jar)
        out = Path(td) / "out.h264"
        return adb, rec, out

    def test_start_and_stop_use_explicit_serial_and_drain_server(self):
        with tempfile.TemporaryDirectory() as td:
            adb, rec, out = self._rec(td)
            with mock.patch.object(sr.subprocess, "Popen", FakePopen):
                rec.start(out, mode="raw")
            # 推 jar：显式 serial
            self.assertEqual(adb.push_calls[0]["serial"], "RIGHT")
            self.assertEqual(adb.push_calls[0]["remote"], rec.spec.remote_jar)
            # forward：-s RIGHT
            self.assertEqual(adb.run_calls[0],
                             ["-s", "RIGHT", "forward", f"tcp:{rec.port}",
                              f"localabstract:scrcpy_{rec.scid:08x}"])
            proc = FakePopen.created[0]
            self.assertEqual(proc.cmd[:4], [adb.adb_path, "-s", "RIGHT", "shell"])
            self.assertEqual(proc.cmd[4:7],
                             ["CLASSPATH=" + rec.spec.remote_jar, "exec", "app_process"])
            self.assertIn(f"scid={rec.scid:08x}", proc.cmd)
            self.assertEqual(proc.kwargs["stdin"], sr.subprocess.DEVNULL)
            self.assertEqual(proc.kwargs["stderr"], sr.subprocess.STDOUT)
            # server 日志被 daemon 线程持续读走（#6）
            rec._server_thread.join(timeout=2)
            self.assertIn("scrcpy 2.4", rec.server_log)
            self.assertIn("Device: Z93A", rec.server_log)
            # stop：pkill 与 forward --remove 也固定 RIGHT
            rec.stop()
            self.assertTrue(proc.terminated)
            self.assertIn(("RIGHT", f"pkill -f '[s]cid={rec.scid:08x}'"),
                          adb.shell_on_calls)
            self.assertFalse(any("pkill -f com.genymobile.scrcpy.Server" in c
                                 for _, c in adb.shell_on_calls))
            self.assertEqual(adb.run_calls[-1],
                             ["-s", "RIGHT", "forward", "--remove", f"tcp:{rec.port}"])
            self.assertEqual(adb.shell_calls, [])
            self.assertEqual(adb._s_calls, [])
            for call in adb.run_calls:
                self.assertNotIn("WRONG", call)
            for serial, _cmd in adb.shell_on_calls:
                self.assertEqual(serial, "RIGHT")
            self.assertTrue(out.exists())

    def test_server_log_is_bounded(self):
        with tempfile.TemporaryDirectory() as td:
            _adb, rec, out = self._rec(td)
            FakePopen.lines = b"".join(b"line-%d\n" % i for i in range(500))
            with mock.patch.object(sr.subprocess, "Popen", FakePopen):
                rec.start(out, mode="raw")
            rec._server_thread.join(timeout=2)
            lines = rec.server_log.splitlines()
            self.assertEqual(len(lines), 100)
            self.assertEqual(lines[-1], "line-499")
            rec.stop()

    def test_start_failure_cleans_up_with_explicit_serial(self):
        class Boom(_RawRecorder):
            def _connect_ready(self, deadline_s, expect_dummy=True):
                raise sr.ScrcpyError("连接超时")

        with tempfile.TemporaryDirectory() as td:
            jar = Path(td) / "scrcpy-server.jar"
            jar.write_bytes(b"jar")
            adb = FakeAdb(serial="WRONG")
            rec = Boom(adb, "RIGHT", jar)
            with mock.patch.object(sr.subprocess, "Popen", FakePopen):
                with self.assertRaises(sr.ScrcpyError):
                    rec.start(Path(td) / "o.h264", mode="raw")
            self.assertTrue(FakePopen.created[0].terminated)
            self.assertIn(("RIGHT", f"pkill -f '[s]cid={rec.scid:08x}'"),
                          adb.shell_on_calls)
            self.assertFalse(any("pkill -f com.genymobile.scrcpy.Server" in c
                                 for _, c in adb.shell_on_calls))
            self.assertEqual(adb.run_calls[-1][:3], ["-s", "RIGHT", "forward"])

    def test_touch_session_stop_uses_explicit_serial(self):
        with tempfile.TemporaryDirectory() as td:
            jar = Path(td) / "scrcpy-server.jar"
            jar.write_bytes(b"jar")
            adb = FakeAdb(serial="WRONG")
            session = st.TouchSession(adb, "RIGHT", jar, 1920, 1080)
            session.sock = DummySock()
            session.port = 23456
            session.stop()
            self.assertIn(("RIGHT", f"pkill -f '[s]cid={session.scid:08x}'"),
                          adb.shell_on_calls)
            self.assertFalse(any("pkill -f com.genymobile.scrcpy.Server" in c
                                 for _, c in adb.shell_on_calls))
            self.assertEqual(adb.run_calls[-1],
                             ["-s", "RIGHT", "forward", "--remove", "tcp:23456"])
            self.assertEqual(adb._s_calls, [])
            self.assertEqual(adb.shell_calls, [])


if __name__ == "__main__":
    unittest.main()
