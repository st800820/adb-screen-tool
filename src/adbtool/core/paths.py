# -*- coding: utf-8 -*-
"""运行目录、资源定位与 ASCII 暂存路径。"""

import os
import sys
import time
import tempfile

from pathlib import Path


# 源码工程根目录（parents[0]=core、[1]=adbtool、[2]=src、[3]=工程根）
_SRC_ROOT = Path(__file__).resolve().parents[3]


# ---------------------------------------------------------------- 路径与配置

def app_dir() -> Path:
    """程序所在目录（打包后为 exe 目录；源码运行时为项目根目录）。"""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return _SRC_ROOT


def asset_path(name: str) -> Path:
    """定位随包资源（Logo 等）。

    依次查找：PyInstaller 临时解包目录 → exe 同级 assets → 源码工程的 assets。
    """
    candidates = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / "assets" / name)
    candidates.append(app_dir() / "assets" / name)
    candidates.append(_SRC_ROOT / "assets" / name)
    for cand in candidates:
        if cand.exists():
            return cand
    return candidates[-1]


def scrcpy_asset(version=None) -> Path:
    """按生效版本定位内嵌 scrcpy server jar（2.4 / 5.2 双版本共存）。"""
    import scrcpy_protocol
    ver = version or scrcpy_protocol.active_version()
    return asset_path(scrcpy_protocol.get_protocol(ver).asset)


def app_subdir(name: str) -> Path:
    """程序目录下的子目录（打包后 app_dir() 已是 exe 同级，不应再拼 output/）。

    统一走这里，避免出现 output/output/selftest 这类双层嵌套。
    """
    d = app_dir() / name
    try:
        d.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
    return d


def _ascii_stage_path(suffix: str = "", prefix: str = "stage_") -> Path:
    """在纯 ASCII 目录里生成一个暂存文件路径。

    adb 的 Windows 版在路径含非 ASCII 字符时会报
    "cannot create file/directory"，push / pull 必须经由纯 ASCII 目录中转。
    """
    base = None
    for cand in (Path(os.environ.get("LOCALAPPDATA", "")) / "ADBScreenTool" / "tmp",
                 Path(tempfile.gettempdir()) / "adbtool_tmp"):
        try:
            if cand.is_absolute() and str(cand).isascii():
                cand.mkdir(parents=True, exist_ok=True)
                base = cand
                break
        except OSError:
            continue
    if base is None:
        base = Path(tempfile.gettempdir())
    import uuid
    name = f"{prefix}{os.getpid()}_{int(time.time() * 1000)}_{uuid.uuid4().hex[:6]}{suffix}"
    return base / name
