import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import batch_ops  # noqa: E402


class FakeBatchAdb:
    def __init__(self):
        self.runs = []
        self.shells = []
        self.responses = {}       # 子命令关键字 -> (rc, out, err)
        self.props = {"ro.product.model": "Z93A", "ro.product.manufacturer": "rockchip",
                      "ro.build.version.release": "11", "ro.build.version.sdk": "30"}
        self.logcat_text = "01-01 00:00:00.000 I/foo: hello"
        self.logcat_exc = None

    def run(self, args, timeout=30, binary=False):
        self.runs.append(list(args))
        joined = " ".join(args)
        for key, resp in self.responses.items():
            if key in joined:
                return resp
        return 0, "Success", ""

    def shell_on(self, serial, cmd, timeout=30):
        self.shells.append((serial, cmd))
        if not serial:
            return ""
        if cmd.startswith("getprop "):
            return self.props.get(cmd.split()[1], "")
        return ""

    def logcat_snapshot(self, seconds=2.5, extra=None, serial=""):
        if self.logcat_exc:
            raise self.logcat_exc
        return self.logcat_text


class BatchOpsTests(unittest.TestCase):
    def test_safe_serial(self):
        self.assertEqual(batch_ops.safe_serial("192.168.76.74:5555"), "192.168.76.74_5555")
        self.assertEqual(batch_ops.safe_serial("  "), "device")
        self.assertEqual(batch_ops.safe_serial("usb/1 2"), "usb_1_2")

    def test_screenshot_success_and_failures(self):
        adb = FakeBatchAdb()
        png = b"\x89PNG\r\n\x1a\n" + b"\x01" * 16
        adb.responses["screencap"] = (0, png, b"")
        with tempfile.TemporaryDirectory() as td:
            p1 = batch_ops.screenshot_to(adb, "192.168.76.74:5555", td, stamp="20261225_120000")
            self.assertTrue(p1.endswith("192.168.76.74_5555_20261225_120000.png"))
            self.assertEqual(Path(p1).read_bytes(), png)
            # 同一时间戳不覆盖：追加 _1
            p2 = batch_ops.screenshot_to(adb, "192.168.76.74:5555", td, stamp="20261225_120000")
            self.assertTrue(p2.endswith("_1.png"))
        self.assertEqual(adb.runs[0][:4], ["-s", "192.168.76.74:5555", "exec-out", "screencap"])

        adb.responses["screencap"] = (1, b"", b"error: device offline")
        with tempfile.TemporaryDirectory() as td:
            with self.assertRaises(RuntimeError) as cm:
                batch_ops.screenshot_to(adb, "S", td)
            self.assertIn("device offline", str(cm.exception))
            adb.responses["screencap"] = (0, b"not a png", b"")
            with self.assertRaises(RuntimeError):
                batch_ops.screenshot_to(adb, "S", td)

    def test_install_apk(self):
        adb = FakeBatchAdb()
        with tempfile.TemporaryDirectory() as td:
            apk = Path(td) / "demo.apk"
            apk.write_bytes(b"PK\x03\x04")
            adb.responses["install"] = (0, "Performing Streamed Install\nSuccess", "")
            self.assertEqual(batch_ops.install_apk(adb, "SER", str(apk)), "Success")
            self.assertEqual(adb.runs[0], ["-s", "SER", "install", "-r", str(apk)])

            adb.responses["install"] = (1, "", "Failure [INSTALL_FAILED_OLDER_SDK]")
            with self.assertRaises(RuntimeError) as cm:
                batch_ops.install_apk(adb, "SER", str(apk))
            self.assertIn("INSTALL_FAILED_OLDER_SDK", str(cm.exception))

            with self.assertRaises(RuntimeError):
                batch_ops.install_apk(adb, "SER", str(Path(td) / "missing.apk"))

    def test_install_apk_delegates_to_adb_install(self):
        class FakeInstallAdb(FakeBatchAdb):
            def __init__(self):
                super().__init__()
                self.install_calls = []

            def install(self, apk, extra=(), serial=""):
                self.install_calls.append((apk, tuple(extra), serial))
                return 0, "Success", ""

        adb = FakeInstallAdb()
        with tempfile.TemporaryDirectory() as td:
            apk = Path(td) / "demo.apk"
            apk.write_bytes(b"PK\x03\x04")
            self.assertEqual(batch_ops.install_apk(adb, "SER", str(apk)), "Success")
            self.assertEqual(adb.install_calls, [(str(apk), ("-r",), "SER")])
            self.assertEqual(adb.runs, [])

    def test_install_apk_non_ascii_path_staged_in_fallback(self):
        adb = FakeBatchAdb()
        with tempfile.TemporaryDirectory() as td:
            zh_dir = Path(td) / "中文目录"
            zh_dir.mkdir()
            apk = zh_dir / "应用 安装包.apk"
            apk.write_bytes(b"PK\x03\x04")
            self.assertEqual(batch_ops.install_apk(adb, "SER", str(apk)), "Success")
            args = adb.runs[0]
            self.assertEqual(args[:4], ["-s", "SER", "install", "-r"])
            staged = args[4]
            self.assertTrue(staged.isascii(), staged)
            self.assertNotEqual(staged, str(apk))
            self.assertFalse(Path(staged).exists())

    def test_push_file_ascii_and_non_ascii(self):
        adb = FakeBatchAdb()
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "note.txt"
            f.write_text("hi", encoding="utf-8")
            remote = batch_ops.push_file(adb, "SER", str(f), "/sdcard/Download/")
            self.assertEqual(remote, "/sdcard/Download/note.txt")
            self.assertEqual(adb.runs[0], ["-s", "SER", "push", str(f), "/sdcard/Download/note.txt"])

            zh = Path(td) / "中文 文件.txt"
            zh.write_text("hello", encoding="utf-8")
            remote2 = batch_ops.push_file(adb, "SER", str(zh), "/data/local/tmp")
            self.assertEqual(remote2, "/data/local/tmp/中文 文件.txt")
            staged = adb.runs[1][3]
            self.assertTrue(staged.isascii(), staged)
            self.assertNotEqual(staged, str(zh))
            self.assertFalse(Path(staged).exists())     # 暂存文件已清理

            adb.responses["push"] = (1, "", "adb: error: failed to copy")
            with self.assertRaises(RuntimeError) as cm:
                batch_ops.push_file(adb, "SER", str(f), "/sdcard/Download")
            self.assertIn("failed to copy", str(cm.exception))
            with self.assertRaises(RuntimeError):
                batch_ops.push_file(adb, "SER", str(Path(td) / "nope.bin"), "/sdcard/Download")

    def test_collect_log(self):
        adb = FakeBatchAdb()
        with tempfile.TemporaryDirectory() as td:
            p = batch_ops.collect_log(adb, "192.168.76.74:5555", td, stamp="20261225_120000",
                                      seconds=3)
            self.assertTrue(p.endswith("log_192.168.76.74_5555_20261225_120000.txt"))
            text = Path(p).read_text(encoding="utf-8")
            self.assertIn("model: Z93A", text)
            self.assertIn("android: 11 (SDK 30)", text)
            self.assertIn("logcat_seconds: 3", text)
            self.assertIn("hello", text)

            adb.logcat_text = ""
            p2 = batch_ops.collect_log(adb, "S", td, stamp="e")
            self.assertIn("logcat 无输出", Path(p2).read_text(encoding="utf-8"))

            adb.logcat_exc = RuntimeError("logd down")
            p3 = batch_ops.collect_log(adb, "S", td, stamp="x")
            self.assertIn("采集异常：logd down", Path(p3).read_text(encoding="utf-8"))

    def test_run_one_dispatch(self):
        adb = FakeBatchAdb()
        with tempfile.TemporaryDirectory() as td:
            png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 8
            adb.responses["screencap"] = (0, png, b"")
            p = batch_ops.run_one(adb, "S", "screenshot", {"out_dir": td, "stamp": "t"})
            self.assertTrue(Path(p).exists())
            log = batch_ops.run_one(adb, "S", "logcat", {"out_dir": td, "stamp": "t", "seconds": 1})
            self.assertIn("collected_at", Path(log).read_text(encoding="utf-8"))
            with self.assertRaises(RuntimeError):
                batch_ops.run_one(adb, "S", "unknown", {})
            with self.assertRaises(KeyError):
                batch_ops.run_one(adb, "S", "install", {})

    def test_device_model(self):
        adb = FakeBatchAdb()
        self.assertEqual(batch_ops.device_model(adb, "S"), "Z93A")
        self.assertEqual(batch_ops.device_model(adb, ""), "")


if __name__ == "__main__":
    unittest.main()
