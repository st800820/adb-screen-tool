#!/usr/bin/env python3
"""打包 ADB Screen Tool 为单文件 Windows exe。

前置条件：
  1. 已安装依赖： pip install PySide6-Essentials pyinstaller pillow
  2. platform-tools 已放到 tools/platform-tools/：
       adb.exe, AdbWinApi.dll, AdbWinUsbApi.dll
     下载地址：https://developer.android.com/tools/releases/platform-tools

用法：
  python build.py
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SRC = ROOT / "src" / "adbtool.py"
TOOLS = ROOT / "tools" / "platform-tools"
DIST = ROOT / "dist"
WORK = ROOT / "temp" / "build"
SPEC = ROOT / "temp"

REQUIRED = ("adb.exe", "AdbWinApi.dll", "AdbWinUsbApi.dll")

# 未使用的 Qt 模块，排除后体积从约 70MB 降到约 39MB
EXCLUDES = [
    "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtQuickWidgets",
    "PySide6.Qt3DCore", "PySide6.Qt3DRender", "PySide6.QtMultimedia",
    "PySide6.QtMultimediaWidgets", "PySide6.QtBluetooth", "PySide6.QtNfc",
    "PySide6.QtPositioning", "PySide6.QtDesigner", "PySide6.QtHelp",
    "PySide6.QtUiTools", "PySide6.QtTest", "PySide6.QtCharts",
    "PySide6.QtDataVisualization", "PySide6.QtPdf", "PySide6.QtPdfWidgets",
    "PySide6.QtSensors", "PySide6.QtSerialPort", "PySide6.QtSql",
    "PySide6.QtWebChannel", "PySide6.QtWebSockets", "PySide6.QtSpatialAudio",
    "PySide6.QtTextToSpeech",
]


def fail(msg: str) -> None:
    print(f"[X] {msg}")
    sys.exit(1)


def main() -> None:
    if not SRC.exists():
        fail(f"找不到源码 {SRC}")
    if not TOOLS.is_dir():
        fail(f"找不到 {TOOLS}\n"
             f"   请从 https://developer.android.com/tools/releases/platform-tools "
             f"下载并解压到该目录。")
    missing = [n for n in REQUIRED if not (TOOLS / n).exists()]
    if missing:
        fail(f"{TOOLS} 缺少：{', '.join(missing)}")
    if not (ROOT / "assets" / "app.ico").exists():
        fail("找不到 assets/app.ico")

    DIST.mkdir(parents=True, exist_ok=True)
    WORK.mkdir(parents=True, exist_ok=True)
    SPEC.mkdir(parents=True, exist_ok=True)

    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--onefile", "--windowed", "--noconfirm", "--clean",
        "--name", "ADB_Screen_Tool",
        "--icon", str(ROOT / "assets" / "app.ico"),
    ]
    # 注意：--specpath 会改变相对路径基准，--add-binary 一律用绝对路径
    for n in REQUIRED:
        cmd += ["--add-binary", f"{TOOLS / n};platform-tools"]
    for m in EXCLUDES:
        cmd += ["--exclude-module", m]
    cmd += [
        "--distpath", str(DIST),
        "--workpath", str(WORK),
        "--specpath", str(SPEC),
        str(SRC),
    ]

    print("[>] 打包中…")
    rc = subprocess.run(cmd, cwd=str(ROOT)).returncode
    if rc != 0:
        fail(f"PyInstaller 退出码 {rc}")

    exe = DIST / "ADB_Screen_Tool.exe"
    if not exe.exists():
        fail("打包结束但未找到产物")
    print(f"[OK] 产物：{exe}  {exe.stat().st_size / 1024 / 1024:.1f} MB")
    print("[i] 自检：ADB_Screen_Tool.exe --check <ip[:port]|序列号>")


if __name__ == "__main__":
    main()
