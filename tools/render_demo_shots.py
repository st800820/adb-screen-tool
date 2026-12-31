#!/usr/bin/env python3
"""生成 README 用的脱敏界面图解（14 页，虚构演示数据）。

与 `python src/adbtool.py --render` 的区别：本脚本把配置路径重定向到临时
演示配置，绝不读取本机 config.json 中的真实 IP / 序列号 / MAC / 保存目录。

用法：
    .venv/Scripts/python.exe tools/render_demo_shots.py [输出目录]
"""
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(ROOT / "src"))

from PySide6.QtWidgets import QApplication  # noqa: E402
from adbtool.core.config import Config  # noqa: E402
from adbtool import MainWindow  # noqa: E402

OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "assets" / "screenshots"
OUT.mkdir(parents=True, exist_ok=True)

# RFC 5737 文档保留地址段 + 虚构设备名，不含任何真实设备/网络标识
DEMO_CFG = {
    "save_dir": "D:/Demo/ADB",
    "name_tpl": "yyyyMMddHHmmss",
    "img_format": "png",
    "adb_path": "",
    "timeout": 30,
    "perf_interval": 2,
    "push_dir": "/data/local/tmp",
    "ip_prefix": ["192", "0"],
    "startup_scan": False,
    "auto_check_update": False,
    "dark_mode": False,
    "known_devices": [
        {"serial": "192.0.2.10:5555", "name": "Demo-TV X1", "last": "2026-12-31 09:00"},
        {"serial": "192.0.2.11:5555", "name": "Demo-Box A1", "last": "2026-12-31 08:30"},
    ],
    "app_presets": [
        {"name": "桌面", "package": "com.example.launcher"},
        {"name": "设置", "package": "com.example.settings"},
    ],
    "key_macros": [
        {"name": "演示宏", "steps": [{"code": "DPAD_DOWN", "gap": 300},
                                    {"code": "ENTER", "gap": 300}]},
    ],
    "scripts": [],
}

demo_file = ROOT / "temp" / "demo_render_config.json"
demo_file.parent.mkdir(parents=True, exist_ok=True)
demo_file.write_text(json.dumps(DEMO_CFG, ensure_ascii=False, indent=2), encoding="utf-8")
Config._pick_path = classmethod(lambda cls: demo_file)

app = QApplication([])
app.setApplicationName("ADB Screen Tool")
app.setStyle("Fusion")
import adbtool  # noqa: E402
adbtool._bootstrap_fonts()

win = MainWindow()
win.show_device_picker = lambda: None
win.resize(1080, 690)
win.show()
app.processEvents()
time.sleep(0.4)
app.processEvents()

SLUGS = [
    "home", "devices", "info", "screenshot", "record", "apps", "control",
    "files", "diagnostics", "storage", "perf", "scan", "settings", "about",
]
titles = [n for n, _ in MainWindow.NAV]
for i, slug in enumerate(SLUGS):
    win.nav.setCurrentRow(i)
    app.processEvents()
    time.sleep(0.25)
    app.processEvents()
    path = OUT / f"{i + 1:02d}_{slug}.png"
    win.grab().save(str(path))
    print(f"saved {path.name} ({titles[i]})", flush=True)
print(f"UI demo screenshots saved to: {OUT}")
