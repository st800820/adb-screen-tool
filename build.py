#!/usr/bin/env python3
"""打包 ADB Screen Tool 为单文件 Windows exe。

前置条件：
  1. 已安装依赖： pip install PySide6-Essentials pyinstaller pillow
  2. platform-tools 已放到 temp/platform-tools/：
       adb.exe, AdbWinApi.dll, AdbWinUsbApi.dll
     下载地址：https://developer.android.com/tools/releases/platform-tools

用法：
  python build.py

产物： output/ADB_Screen_Tool_v<版本>.exe（已存在时自动使用 _2、_3… 后缀）

体积策略（相对 v1.0 的 39MB）：
  · 排除 26 个未使用的 PySide6 模块（Qml/Quick/3D/多媒体/网络…）
  · 剔除二进制层面的冗余组件：软件 OpenGL 兜底(opengl32sw 7.3MB)、
    Qt 网络栈(Qt6Network + OpenSSL + TLS 插件 约 3.9MB)、重复的 VC 运行库、
    冷门图片格式与 Direct2D 平台插件 —— 合计约省 12MB
  原理：PyInstaller 只支持 --exclude-module（Python 模块），
        要剔除二进制必须走 .spec 文件在 Analysis 之后过滤 binaries。
"""
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
# 入口脚本仍是 src/adbtool.py（薄壳）；实现与版本号在 src/adbtool/ 包内
SRC = ROOT / "src" / "adbtool.py"
VERSION_FILE = ROOT / "src" / "adbtool" / "core" / "constants.py"
VERSION = re.search(r'^APP_VERSION\s*=\s*"([^"]+)"',
                    VERSION_FILE.read_text(encoding="utf-8"), re.M).group(1)
BINARY_NAME = f"ADB_Screen_Tool_v{VERSION}"
TOOLS = ROOT / "temp" / "platform-tools"
# 产物先落到 temp/dist，构建完成后再复制到唯一交付目录 output/
# 原因：PyInstaller 的 --noconfirm 会**清空** distpath，若直接指向 output/，
# 会把用户放在里面的录像/截图一起删掉（真实踩过）。
DIST = ROOT / "temp" / "dist"
WORK = ROOT / "temp" / "build"
SPEC_DIR = ROOT / "temp"
SPEC = SPEC_DIR / "ADB_Screen_Tool.spec"
ICON = ROOT / "assets" / "app.ico"
LOGO = ROOT / "assets" / "app-logo.png"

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
    # 网络栈：本工具只做本地 adb 通信，不走 Qt 网络
    "PySide6.QtNetwork", "PySide6.QtOpenGL", "PySide6.QtOpenGLWidgets",
    "PySide6.QtPrintSupport", "PySide6.QtSvgWidgets", "PySide6.QtXml",
    "PySide6.QtConcurrent",
]

# 需要从打包结果中剔除的二进制（按归一化后的名字后缀/路径匹配）
DROP_BINARIES = (
    # 软件 OpenGL 兜底库：仅在无硬件 OpenGL 时被 Qt 动态加载，本工具用 QPainter 绘制，
    # 不创建 OpenGL 上下文，剔除可省 7.3MB
    "opengl32sw.dll",
    # Qt 网络栈 + OpenSSL + TLS 插件：本工具未使用
    # 注意：OpenSSL 文件名随 PySide6 版本变化（libcrypto-3-x64.dll → libcrypto-3.dll），
    # 两种命名都要匹配，否则会漏剔 7MB
    "Qt6Network.dll", "QtNetwork.pyd",
    # 注意：libssl / libcrypto 是 **Python 的 ssl 模块**依赖（urllib 的 https、
    # 版本检查都要用），不能剔除——剔除后会出现 unknown url type: https。
    # Qt 的网络栈已随 Qt6Network.dll 一起移除，这里保留这两个 DLL（约 5MB）。
    "plugins/tls/", "plugins/networkinformation/",
    # 备用的 Direct2D 平台插件（Windows 平台插件已足够）
    "plugins/platforms/qdirect2d.dll",
    # 冷门图片格式（本工具只处理 PNG/JPG/WEBP/ICO/SVG）
    "plugins/imageformats/qtiff.dll", "plugins/imageformats/qtga.dll",
    "plugins/imageformats/qwbmp.dll", "plugins/imageformats/qicns.dll",
    "plugins/imageformats/qgif.dll",
    # 触摸屏插件（本工具只做 USB/网络 adb，不做触摸注入）
    "plugins/generic/qtuiotouchplugin.dll",
    # 重复的 VC 运行库：PySide6 已自带一份
    "shiboken6/MSVCP140.dll", "shiboken6/msvcp140.dll",
    # Qt 翻译文件（.qm，约 60 个语言包）：本工具只出中文界面，
    # 只保留 zh_CN 与 en，其余全部剔除（约省 6MB 原始体积）
    # 注意：这是目录级匹配，需放在 build_spec 的过滤逻辑里按路径判断
)


def fail(msg: str) -> None:
    print(f"[X] {msg}")
    sys.exit(1)


def build_spec() -> str:
    """生成 .spec 文件：Analysis 之后按 DROP_BINARIES 过滤 binaries。"""
    binaries = [(str(TOOLS / n), "platform-tools") for n in REQUIRED]
    drop = ",\n    ".join(repr(x) for x in DROP_BINARIES)
    text = f'''# -*- mode: python ; coding: utf-8 -*-
"""自动生成于 build.py，请勿手工修改。"""
import os

ROOT = {str(ROOT)!r}
TOOLS = {str(TOOLS)!r}
LOGO = {str(LOGO)!r}

EXCLUDES = {EXCLUDES!r}
DROP_BINARIES = (
    {drop},
)


def _keep(entry):
    """entry = (name, path, typecode)，name 为包内相对路径。"""
    name = entry[0].replace("\\\\", "/")
    low = name.lower()
    for rule in DROP_BINARIES:
        r = rule.lower()
        if low.endswith(r) or ("/" + r) in low or low == r:
            return False
    # Qt 翻译文件：只保留简体中文与英文，其余语言包剔除
    if "/translations/" in ("/" + low):
        base = low.rsplit("/", 1)[-1]
        if base.endswith(".qm") and not ("zh_cn" in base or base.startswith("qtbase_en")
                                         or base.startswith("qt_en")):
            return False
    return True


a = Analysis(
    [os.path.join(ROOT, "src", "adbtool.py")],
    pathex=[os.path.join(ROOT, 'src')],
    binaries={binaries!r},
    datas=[(str(LOGO), "assets"),
           ({str(ROOT / 'assets' / 'scrcpy-server.jar')!r}, "assets"),
           ({str(ROOT / 'assets' / 'scrcpy-server-v5.2')!r}, "assets"),
           ({str(ROOT / 'assets' / 'ffmpeg.exe')!r}, "assets")],
    hiddenimports=["mp4merge", "applabel", "app_filter", "scrcpy_record", "mp4mux",
                   "scrcpy_touch", "scrcpy_mirror", "scrcpy_protocol", "macro_script"],
    hookspath=[],
    hooksconfig={{}},
    runtime_hooks=[],
    excludes=EXCLUDES,
    noarchive=False,
)

_bin = [e for e in a.binaries if _keep(e)]
_dropped = len(a.binaries) - len(_bin)
print(f"[i] 二进制剔除：{{_dropped}} 个（保留 {{len(_bin)}} 个）")

# 翻译语言包在 datas 里，同样要过滤（只留 zh_CN / en）
_data = [e for e in a.datas if _keep(e)]
_ddropped = len(a.datas) - len(_data)
print(f"[i] 数据剔除：{{_ddropped}} 个（保留 {{len(_data)}} 个）")

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    _bin,
    _data,
    [],
    name={BINARY_NAME!r},
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon={str(ICON)!r},
    uac_admin=False,
)
'''
    SPEC.write_text(text, encoding="utf-8")
    return str(SPEC)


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
    if not ICON.exists():
        fail("找不到 assets/app.ico")

    for d in (DIST, WORK, SPEC_DIR):
        d.mkdir(parents=True, exist_ok=True)

    spec = build_spec()
    cmd = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean",
           "--distpath", str(DIST), "--workpath", str(WORK), spec]
    print("[>] 打包中…")
    rc = subprocess.run(cmd, cwd=str(ROOT)).returncode
    if rc != 0:
        fail(f"PyInstaller 退出码 {rc}")

    built = DIST / f"{BINARY_NAME}.exe"
    if not built.exists():
        fail("打包结束但未找到产物")
    exe = ROOT / "output" / f"{BINARY_NAME}.exe"
    suffix = 2
    while exe.exists():
        exe = ROOT / "output" / f"{BINARY_NAME}_{suffix}.exe"
        suffix += 1
    exe.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(built, exe)
    mb = exe.stat().st_size / 1024 / 1024
    print(f"[OK] 产物：{exe}  {mb:.1f} MB")
    if mb > 30:
        print("[!] 体积超过 30MB，检查是否有冗余模块被重新收集")
    print(f"[i] 自检：{exe.name} --check <ip[:port]|序列号>")


if __name__ == "__main__":
    main()
