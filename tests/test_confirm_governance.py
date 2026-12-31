# -*- coding: utf-8 -*-
"""统一危险操作确认（E6）单测：操作记录、取消不记录、无遗漏散装确认。"""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tools"))

from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

_APP = QApplication.instance() or QApplication([])
from adbtool.ui.confirm import ActionLogDialog, danger_confirm  # noqa: E402
from tool_log import read_action_log, set_log_path  # noqa: E402
from confirm_audit import find_calls  # noqa: E402


class ConfirmGovernanceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "app.log"
        set_log_path(self.path)

    def tearDown(self):
        set_log_path(None)
        self.tmp.cleanup()

    def test_confirm_logs_action_and_returns_true(self):
        with patch("PySide6.QtWidgets.QMessageBox.warning",
                   return_value=QMessageBox.Yes) as warn:
            ok = danger_confirm(None, "确认卸载", "将卸载 com.demo.app",
                                tag="pages.app", action="卸载应用")
        self.assertTrue(ok)
        warn.assert_called_once()
        self.assertEqual(warn.call_args.args[4], QMessageBox.No)
        rows = read_action_log()
        self.assertEqual(len(rows), 1)
        self.assertIn("[ACTION]", rows[0])
        self.assertIn("pages.app", rows[0])
        self.assertIn("卸载应用", rows[0])
        self.assertIn("com.demo.app", rows[0])

    def test_cancel_does_not_log(self):
        with patch("PySide6.QtWidgets.QMessageBox.warning",
                   return_value=QMessageBox.No):
            ok = danger_confirm(None, "确认重启", "将重启设备")
        self.assertFalse(ok)
        self.assertEqual(read_action_log(), [])

    def test_action_log_dialog_reads_records(self):
        with patch("PySide6.QtWidgets.QMessageBox.warning",
                   return_value=QMessageBox.Yes):
            danger_confirm(None, "确认删除", "删除 /sdcard/tmp")
        dlg = ActionLogDialog()
        self.assertIn("删除 /sdcard/tmp", dlg.view.toPlainText())
        dlg.close()

    def test_no_scattered_confirm_dialogs(self):
        """除统一实现外，src 中不得再出现散装 Yes/No 确认。"""
        for p in sorted((ROOT / "src").rglob("*.py")):
            if p.name == "confirm.py":
                continue
            self.assertEqual(find_calls(p.read_text(encoding="utf-8")), [], str(p))


if __name__ == "__main__":
    unittest.main()
