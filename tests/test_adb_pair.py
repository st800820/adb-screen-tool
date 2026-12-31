# -*- coding: utf-8 -*-
"""adb pair 输入校验与 CLI 入口单测（v1.21.0）。"""
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from adbtool.core.adb import AdbClient  # noqa: E402
from adbtool.cli import main  # noqa: E402


class AdbPairTests(unittest.TestCase):
    def test_rejects_bad_address_and_code_without_calling_adb(self):
        a = AdbClient.__new__(AdbClient)
        a.run = mock.Mock(return_value=(0, "Successfully paired", ""))
        for addr, code, expect in [
            ("", "123456", "未填写配对地址"),
            ("192.168.1.10", "123456", "配对地址格式"),
            ("192.168.1.10:37129", "", "未填写配对码"),
            ("192.168.1.10:37129", "12ab56", "6 位数字"),
            ("192.168.1.10:37129", "12345", "6 位数字"),
        ]:
            ok, text = a.pair(addr, code)
            self.assertFalse(ok)
            self.assertIn(expect, text)
        a.run.assert_not_called()

    def test_success_and_failure_detection(self):
        a = AdbClient.__new__(AdbClient)
        a.run = mock.Mock(return_value=(0, "Successfully paired to 192.168.1.10:37129\n", ""))
        ok, text = a.pair("192.168.1.10:37129", "123456")
        self.assertTrue(ok)
        self.assertEqual(a.run.call_args[0][0], ["pair", "192.168.1.10:37129", "123456"])
        a.run.return_value = (1, "", "failed to authenticate connection")
        ok, text = a.pair("192.168.1.10:37129", "123456")
        self.assertFalse(ok)
        self.assertIn("failed", text)

    def test_cli_pair_entry(self):
        with mock.patch.object(sys, "argv", ["adbtool.py", "--pair",
                                             "192.168.1.10:37129", "123456"]), \
                mock.patch("adbtool.cli.AdbClient") as cls:
            cls.return_value.pair.return_value = (True, "Successfully paired")
            self.assertEqual(main(), 0)
            cls.return_value.pair.assert_called_once_with("192.168.1.10:37129", "123456")
        with mock.patch.object(sys, "argv", ["adbtool.py", "--pair", "bad", "1"]), \
                mock.patch("adbtool.cli.AdbClient") as cls:
            cls.return_value.pair.return_value = (False, "配对地址格式错误")
            self.assertEqual(main(), 1)


if __name__ == "__main__":
    unittest.main()
