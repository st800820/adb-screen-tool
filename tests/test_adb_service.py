# -*- coding: utf-8 -*-
"""ADB 服务诊断纯逻辑单测。"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import adb_service  # noqa: E402


class AdbServiceTests(unittest.TestCase):
    def test_listen_re_parses_pid(self):
        text = ("Active Connections\n"
                "  TCP    0.0.0.0:5037    0.0.0.0:0    LISTENING    1234\n"
                "  TCP    127.0.0.1:5555   0.0.0.0:0    LISTENING    5678\n")
        m = adb_service.LISTEN_RE.search(text)
        self.assertIsNotNone(m)
        self.assertEqual(m.group(1), "1234")

    def test_diagnose_without_adb_path_still_reports(self):
        res = adb_service.diagnose_adb_service("")
        self.assertFalse(res["ok"])
        self.assertIn("未定位到 adb", res["lines"][0])

    def test_restart_without_adb_path(self):
        ok, text = adb_service.restart_adb_service("")
        self.assertFalse(ok)
        self.assertIn("未定位到 adb", text)


if __name__ == "__main__":
    unittest.main()
