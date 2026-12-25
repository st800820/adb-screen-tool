import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from adbtool.core.adb import AdbClient  # noqa: E402


class RecAdb(AdbClient):
    """只记录命令、不真正调 adb 的 AdbClient。"""

    def __init__(self, serial=""):
        super().__init__("C:/fake/adb.exe")
        self.serial = serial
        self.calls = []
        self.exists_at_call = []

    def run(self, args, timeout=30, binary=False):
        self.calls.append(list(args))
        self.exists_at_call.append([
            Path(a).exists() if (("/" in a or "\\" in a) and len(a) < 260) else None
            for a in args
        ])
        return 0, "Success", ""


class SafeRemoteNameTests(unittest.TestCase):
    def test_ascii_kept(self):
        self.assertEqual(AdbClient.safe_remote_name("demo.apk"), "demo.apk")
        self.assertEqual(AdbClient.safe_remote_name("/sdcard/Download/a-b_1.apk"), "a-b_1.apk")
        self.assertEqual(AdbClient.safe_remote_name("a.b.c"), "a.b.c")

    def test_non_ascii_sanitized(self):
        self.assertEqual(AdbClient.safe_remote_name("微信.apk"), "file.apk")
        self.assertEqual(AdbClient.safe_remote_name("中文 文件.txt"), "file.txt")
        self.assertEqual(AdbClient.safe_remote_name("应用 v2 (1).apk"), "v2_1.apk")
        self.assertEqual(AdbClient.safe_remote_name(""), "file")


class InstallTests(unittest.TestCase):
    def test_ascii_apk_with_explicit_serial(self):
        adb = RecAdb(serial="AAA")
        with tempfile.TemporaryDirectory() as td:
            apk = Path(td) / "demo.apk"
            apk.write_bytes(b"PK")
            rc, _out, _err = adb.install(str(apk), extra=["-r", "-g"], serial="BBB")
            self.assertEqual(rc, 0)
        self.assertEqual(adb.calls[0], ["-s", "BBB", "install", "-r", "-g", str(apk)])

    def test_serial_defaults_to_self_serial(self):
        adb = RecAdb(serial="AAA")
        with tempfile.TemporaryDirectory() as td:
            apk = Path(td) / "demo.apk"
            apk.write_bytes(b"PK")
            adb.install(str(apk))
        self.assertEqual(adb.calls[0][:3], ["-s", "AAA", "install"])

    def test_non_ascii_apk_is_staged_and_cleaned(self):
        adb = RecAdb(serial="AAA")
        with tempfile.TemporaryDirectory() as td:
            zh = Path(td) / "中文目录"
            zh.mkdir()
            apk = zh / "应用 安装包.apk"
            apk.write_bytes(b"PK\x03\x04data")
            rc, _out, _err = adb.install(str(apk), extra=["-r"], serial="BBB")
            self.assertEqual(rc, 0)
            args = adb.calls[0]
            self.assertEqual(args[:4], ["-s", "BBB", "install", "-r"])
            staged = args[4]
            self.assertTrue(staged.isascii(), staged)
            self.assertTrue(staged.endswith(".apk"), staged)
            self.assertNotEqual(staged, str(apk))
            self.assertFalse(Path(staged).exists())          # 安装后已清理
            # 运行安装命令时暂存文件确实存在
            self.assertEqual(adb.exists_at_call[0][-1], True)

    def test_missing_non_ascii_apk_returns_error(self):
        adb = RecAdb()
        rc, _out, err = adb.install("C:/不存在/中文.apk")
        self.assertEqual(rc, 1)
        self.assertIn("APK 不存在", err)
        self.assertEqual(adb.calls, [])

    def test_push_with_explicit_serial(self):
        adb = RecAdb(serial="AAA")
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "a.txt"
            f.write_text("x", encoding="utf-8")
            adb.push(str(f), "/sdcard/Download/a.txt", serial="BBB")
        self.assertEqual(adb.calls[0], ["-s", "BBB", "push", str(f), "/sdcard/Download/a.txt"])

    def test_push_non_ascii_with_serial_stages(self):
        adb = RecAdb(serial="AAA")
        with tempfile.TemporaryDirectory() as td:
            zh = Path(td) / "中文"
            zh.mkdir()
            f = zh / "文件.txt"
            f.write_text("x", encoding="utf-8")
            adb.push(str(f), "/sdcard/Download/文件.txt", serial="BBB")
        args = adb.calls[0]
        self.assertEqual(args[:3], ["-s", "BBB", "push"])
        self.assertTrue(args[3].isascii(), args[3])
        self.assertEqual(args[4], "/sdcard/Download/文件.txt")
        self.assertFalse(Path(args[3]).exists())


if __name__ == "__main__":
    unittest.main()
