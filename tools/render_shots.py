#!/usr/bin/env python3
"""用真实设备数据渲染界面截图（README / 文档配图用）。

与 `adbtool.py --render` 的区别：后者不连设备，应用列表、设备信息等页面是空表格；
本脚本会先连接指定设备、读取应用列表与设备信息，再逐页截图。

用法：
  .venv/Scripts/python.exe tools/render_shots.py <serial> [输出目录] [页码,逗号分隔]

注意：必须在离屏渲染前 `win.show()`，否则 `viewport().width()` 只有几百像素，
列宽会算得过窄（踩过一次）。
"""
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(ROOT / "src"))

import adbtool  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402
from PySide6.QtCore import QTimer  # noqa: E402

TITLES = ["设备信息", "屏幕截取", "屏幕录制", "应用管理", "远程控制", "诊断采集",
          "性能监控", "局域网扫描", "设置", "关于"]

SERIAL = sys.argv[1] if len(sys.argv) > 1 else ""
OUT = Path(sys.argv[2]) if len(sys.argv) > 2 else ROOT / "assets" / "screenshots"
WANT = sys.argv[3] if len(sys.argv) > 3 else ""
PAGES = ({int(x) for x in WANT.split(",")} if WANT else set(range(len(TITLES))))
OUT.mkdir(parents=True, exist_ok=True)

app = QApplication([])
adbtool._bootstrap_fonts()
win = adbtool.MainWindow()
win.show_device_picker = lambda: None
win.show()
app.processEvents()

app_page = win.page("应用管理")
diag_page = win.page("诊断采集")


def shot(i):
    if i not in PAGES:
        return
    win.nav.setCurrentRow(i)
    app.processEvents()
    time.sleep(0.6)
    app.processEvents()
    win.grab().save(str(OUT / f"{i + 1:02d}_{TITLES[i]}.png"))
    print("saved", TITLES[i], flush=True)


DEMO = ROOT / "temp" / "shot_demo"


def stage_first():
    shot(0)
    if 1 in PAGES and SERIAL:
        page = win.page("屏幕截取")
        page.fmt_combo.setCurrentText("png")
        page.dir_edit.setText(str(win.save_dir()))
        page.capture()
        QTimer.singleShot(16000, after_demo)
    else:
        shot(1)
        shot(2)
        QTimer.singleShot(600, stage_apps)


def after_demo():
    win.page("屏幕截取").capture()
    QTimer.singleShot(16000, lambda: (shot(1), shot(2), QTimer.singleShot(600, stage_apps)))


def stage_apps():
    shot(3)
    QTimer.singleShot(500, stage_diag)


def stage_diag():
    if 5 not in PAGES:
        stage_rest()
        return
    diag_page.reload_app_combo()
    win.page("远程控制").refresh_foreground()
    diag_page.start()
    QTimer.singleShot(1500, lambda: win.adb.shell("input keyevent HOME"))
    QTimer.singleShot(3000, lambda: win.adb.shell("input keyevent MENU"))
    QTimer.singleShot(12000, stage_diag_done)


def stage_diag_done():
    shot(5)
    diag_page.stop()
    QTimer.singleShot(500, stage_rest)


def stage_rest():
    for i in (4, 6, 7, 8, 9):
        shot(i)
    app.quit()


def start():
    if SERIAL:
        win.adb.serial = SERIAL
        win.serial = SERIAL
        win.connected = True
        win._conn_state = "ok"
        win.btn_disconnect.setEnabled(True)
        win._apply_conn_style()
        win._update_device_chip()
        win._fetch_mac()
        app_page.refresh_list()
        win.page("设备信息").refresh()
        win.page("远程控制").refresh_apps()
        win.page("远程控制").refresh_foreground()
    QTimer.singleShot(9000, stage_first)


QTimer.singleShot(1200, start)
app.exec()
