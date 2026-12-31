"""离屏 UI 冒烟（v1.20.0 #13）：stub adb + 不依赖设备，随 CI / tools/ci_check.py 运行。

覆盖：MainWindow 14 页构建、ControlPage 拆分后 Mixin 与对话框导出、
真投屏/触控镜像异步握手不阻塞 UI 线程、关闭竞态。
"""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

import adbtool  # noqa: E402
from adbtool.core.config import Config  # noqa: E402
from adbtool.pages import control as control_mod  # noqa: E402
from adbtool.pages.control_dialogs import (  # noqa: E402
    PackagePickDialog, ScreenMirrorDialog, ScriptStepDialog, SystemToolsDialog,
    TouchMirrorDialog,
)


class StubAdb:
    """不碰设备、不碰 adb.exe 的假客户端。"""

    serial = "STUB_SERIAL"

    def shell(self, cmd, timeout=10):
        if "wm size" in cmd:
            return "Physical size: 1080x1920"
        return ""

    def shell_on(self, serial, cmd, timeout=10):
        return self.shell(cmd, timeout=timeout)

    def run(self, args, timeout=10, binary=False):
        return 1, b"", ""

    def push(self, local, remote, timeout=300, serial=""):
        return 1, "", "stub"

    @staticmethod
    def ffmpeg_path():
        return ""


class StubMain(QWidget):
    def __init__(self, cfg, ctl=None):
        super().__init__()
        self.cfg = cfg
        self.adb = StubAdb()
        self.connected = True
        self.serial = "STUB_SERIAL"
        self.banner = None
        self._workers = []
        self._ctl = ctl

    def page(self, name):
        return self._ctl


class UiSmokeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        adbtool._bootstrap_fonts()
        cls.tmp = tempfile.TemporaryDirectory()
        cfg_path = Path(cls.tmp.name) / "config.json"
        cfg_path.write_text(
            '{"startup_scan": false, "auto_check_update": false}', encoding="utf-8")
        cls.cfg_patch = patch.object(Config, "_pick_path", return_value=cfg_path)
        cls.cfg_patch.start()
        cls.win = adbtool.MainWindow()
        cls.win.show()
        cls.app.processEvents()

    @classmethod
    def tearDownClass(cls):
        cls.win.close()
        cls.cfg_patch.stop()
        cls.tmp.cleanup()

    def test_main_window_all_pages_built(self):
        self.assertEqual(len(self.win.pages), len(self.win.NAV))
        self.assertEqual(len(self.win.pages_map), len(self.win.NAV))
        for name in self.win.pages_map:
            self.assertIsNotNone(self.win.page(name))
        pm = self.win.grab()
        self.assertFalse(pm.isNull())
        self.assertGreater(pm.width(), 100)

    def test_control_page_split_exports_and_mixin(self):
        ctl = self.win.page("远程控制")
        self.assertIsInstance(ctl, control_mod.ControlPage)
        # Mixin 方法仍在 ControlPage 上
        for fn in ("start_script_rec", "stop_script_rec", "play_script",
                   "import_scripts", "export_script", "record_pointer"):
            self.assertTrue(callable(getattr(ctl, fn, None)), fn)
        # 对话框从 control.py 与包顶层均可导入（向后兼容）
        for cls in (ScriptStepDialog, TouchMirrorDialog, ScreenMirrorDialog,
                    PackagePickDialog, SystemToolsDialog):
            self.assertIs(getattr(control_mod, cls.__name__), cls)
            self.assertIs(getattr(adbtool, cls.__name__, None), cls)

    def test_small_dialogs_construct_and_accept(self):
        dlg = ScriptStepDialog(self.win)
        self.assertGreaterEqual(dlg.stack.count(), 8)
        dlg.close()
        pick = PackagePickDialog(StubMain(self.win.cfg), ["com.a.one", "com.b.two"])
        pick._filter("one")
        self.assertEqual(pick.list.count(), 1)
        self.assertEqual(pick.list.item(0).text(), "com.a.one")
        pick.list.setCurrentRow(0)
        pick.accept()
        self.assertEqual(pick.picked, "com.a.one")

    def test_screen_mirror_handshake_does_not_block_ui(self):
        ctl = self.win.page("远程控制")
        main = StubMain(self.win.cfg, ctl)

        def slow_connect(_self, *_args, **_kw):
            time.sleep(0.35)
            return {"error": "no_ffmpeg"}

        # 补丁须覆盖到后台 Worker 完成（否则异步握手会在 with 退出后才执行）
        with patch.object(ScreenMirrorDialog, "_connect_mirror", slow_connect), \
                patch.object(adbtool.AdbClient, "ffmpeg_path", staticmethod(lambda: "")):
            t0 = time.time()
            dlg = ScreenMirrorDialog(main)
            elapsed = time.time() - t0
            self.assertLess(elapsed, 0.25, "真投屏握手不应阻塞 UI 线程")
            self.assertFalse(dlg.cmb_quality.isEnabled())
            self.assertFalse(dlg.btn_reconnect.isEnabled())
            deadline = time.time() + 2
            while time.time() < deadline and dlg._connecting:
                self.app.processEvents()
                time.sleep(0.02)
        self.assertFalse(dlg._connecting)
        self.assertEqual(dlg.status.text(), "未找到内置 ffmpeg，无法解码视频流（真投屏依赖 ffmpeg 软解）。")
        self.assertTrue(dlg.cmb_quality.isEnabled())
        dlg.close()
        self.assertTrue(dlg._closing)

    def test_touch_mirror_session_does_not_block_ui(self):
        ctl = self.win.page("远程控制")
        main = StubMain(self.win.cfg, ctl)

        class SlowSession:
            def __init__(self, *_args, **_kw):
                pass

            def start(self):
                time.sleep(0.35)
                raise RuntimeError("stub 触控不可用")

            def stop(self):
                pass

        with patch("scrcpy_touch.TouchSession", SlowSession):
            t0 = time.time()
            dlg = TouchMirrorDialog(main)
            elapsed = time.time() - t0
            self.assertLess(elapsed, 0.25, "触控镜像握手不应阻塞 UI 线程")
            deadline = time.time() + 2
            while time.time() < deadline and "不可用" not in dlg.status.text():
                self.app.processEvents()
                time.sleep(0.02)
            self.assertIn("已回退 adb input 注入", dlg.status.text())
        dlg.close()
        self.assertTrue(dlg._closing)

    def test_v122_enhanced_controls(self):
        """v1.22 B 五项关键控件构建与纯 UI 逻辑（不碰设备）。"""
        scan = self.win.page("局域网扫描")
        self.assertGreaterEqual(scan.nic_combo.count(), 1)
        self.assertGreaterEqual(scan.timeout_spin.value(), 0.1)
        self.assertGreaterEqual(scan.workers_spin.value(), 8)
        scan._record_history("192.0.2", 5555, 3)
        self.assertGreaterEqual(scan.history_combo.count(), 2)
        scan._on_history_selected(1)
        self.assertEqual(scan.prefix_edit.prefix(), "192.0.2")
        self.assertEqual(scan.port_spin.value(), 5555)

        storage = self.win.page("存储备份")
        self.assertEqual(storage.part_table.columnCount(), 4)
        storage._parts = [("boot", "/dev/block/by-name/boot", 12),
                          ("userdata", "/dev/block/by-name/userdata", 16000)]
        storage._checked_names.clear()
        storage._checked_init = False
        storage._render_parts()
        self.assertEqual([r[0] for r in storage._checked_parts()], ["boot"])
        storage._set_all_checks(small=False)
        self.assertEqual(storage._checked_parts(), [])
        storage._append_console("probe line")
        self.assertIn("probe line", storage.console.toPlainText())
        storage._on_backup_progress(1, 2, "boot")
        self.assertEqual(storage.progress.value(), 1)

        settings = self.win.page("设置")
        self.assertIsNotNone(settings.reconnect_cb)
        self.assertIsNotNone(settings.btn_adb_diag)
        self.assertIsNotNone(settings.adb_diag_view)
        self.assertTrue(self.win.cfg["auto_reconnect"])

        tools = SystemToolsDialog(self.win)
        self.assertEqual(len(tools.clean_checks), 5)
        self.assertEqual(sum(cb.isChecked() for cb in tools.clean_checks.values()), 2)
        tools.close()


if __name__ == "__main__":
    unittest.main()
