#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
ADB Screen Tool —— 开源的 ADB 截屏与设备运维工具（免安装单文件版）

功能：
    · 分段式 IP 输入（Windows 网络设置风格，前两段默认 192.168）→ 一键 adb 连接
    · 屏幕截取：点击即截、预览、目录可改、文件名 yyyyMMddHHmmss.png（秒级）
    · 屏幕录制：输出格式 / 保存路径 / 文件命名 / 定时起止（可指定日期时间）/ 时长倒计时自动停止
    · 设备信息：类型/型号/版本/分辨率/CPU/内存/存储/电池/网络/负载/Root（固定 19 项）
    · 应用管理：APK 安装、批量安装、推送安装、应用名称/运行状态、用途与卸载建议
    · 远程控制：遥控器 + 文件传输 + 我的应用 + 应用预设 + 自动化序列
    · 诊断采集：实时日志 / 终端 / 一键快照 / 应用调试信息 / 诊断报告 / 历史会话
    · 性能监控：CPU/内存/电池/网络速率实时曲线 + CSV 导出
    · 局域网扫描：分段式网段前缀 + 64 线程并发探测 5555 端口

作者：开源项目（MIT License）
运行环境：Python 3.9+ / PySide6，打包后为单文件 exe，免安装
"""

import os
import sys
import json
import math
import re
import time
import shutil
import socket
import platform
import ssl  # noqa: F401  （urllib 的 https 依赖，显式导入确保 PyInstaller 收集）
import subprocess
import urllib.request
import zipfile
import datetime
import tempfile
from pathlib import Path

from PySide6.QtCore import (
    Qt, QTimer, QRunnable, QObject, Signal, QThreadPool, QSize, QRectF, QPointF, QTime,
    QPoint,
)
from PySide6.QtGui import (
    QIcon, QPixmap, QImage, QPainter, QPen, QColor, QFont, QPainterPath, QBrush,
    QFontMetrics, QPolygonF, QDesktopServices,
)
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QLabel, QPushButton, QLineEdit, QSpinBox,
    QComboBox, QCheckBox, QVBoxLayout, QHBoxLayout, QGridLayout, QStackedWidget,
    QListWidget, QListWidgetItem, QTableWidget, QTableWidgetItem, QHeaderView,
    QTextEdit, QPlainTextEdit, QTextBrowser, QGroupBox, QFileDialog,
    QMessageBox, QScrollArea, QFrame, QSizePolicy, QSplitter, QTabWidget,
    QProgressBar, QDialog, QFormLayout, QRadioButton, QButtonGroup,
    QAbstractSpinBox, QCalendarWidget, QTimeEdit, QDialogButtonBox, QInputDialog, QMenu,
    QAbstractItemView,
)
from PySide6.QtCore import QUrl

try:  # 应用名称解析模块（与本文件同目录；缺失时降级为文件名推断）
    from applabel import apk_stem, label_from_apk
except Exception:  # pragma: no cover
    def label_from_apk(adb, remote_apk, pkg=""):
        return ""

    def apk_stem(path):
        return ""

from app_filter import matches_app_query, is_bulk_uninstall_allowed


APP_NAME = "ADB Screen Tool"
APP_VERSION = "1.18.0"
APP_AUTHOR = "涛声依旧"
APP_REPO = "https://github.com/st800820/adb-screen-tool"
APP_FEEDBACK = f"{APP_REPO}/issues"
DEFAULT_IP_PREFIX = ("192", "168")
REMOTE_TMP = "/sdcard/_adbtool_tmp.png"
# screenrecord 单段时长上限（旧版 Android 硬限制 180 秒，超过则自动分段）
REC_SEG_MAX = 180
# 新版 Android（支持 --time-limit 0）实测可单段录到 1800 秒，取此值作为安全上限
REC_SEG_MAX_UNLIMITED = 1800

# ---------------------------------------------------------------- 路径与配置

def app_dir() -> Path:
    """程序所在目录（打包后为 exe 目录；源码运行时为项目根目录）。"""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def asset_path(name: str) -> Path:
    """定位随包资源（Logo 等）。

    依次查找：PyInstaller 临时解包目录 → exe 同级 assets → 源码工程的 assets。
    """
    candidates = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / "assets" / name)
    candidates.append(app_dir() / "assets" / name)
    candidates.append(Path(__file__).resolve().parent.parent / "assets" / name)
    for cand in candidates:
        if cand.exists():
            return cand
    return candidates[-1]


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


def _ascii_stage_path(suffix: str = "") -> Path:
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
    name = f"stage_{os.getpid()}_{int(time.time() * 1000)}{suffix}"
    return base / name


class Config:
    """极简 JSON 配置持久化，保存在程序目录（不可写时回退到用户目录）。"""

    DEFAULTS = {
        "save_dir": "",            # 空 = 程序所在目录
        "name_tpl": "yyyyMMddHHmmss",
        "img_format": "png",
        "open_dir_after": False,
        "copy_clipboard": False,
        "adb_path": "",
        "timeout": 30,
        "perf_interval": 2,
        "push_dir": "/data/local/tmp",
        "ip_prefix": ["192", "168"],
        "window_geo": "",
        # 屏幕录制
        "rec_format": "mp4",
        "rec_dir": "",
        "rec_name_tpl": "yyyyMMddHHmmss",
        "rec_size": "800x600",     # 长边 800：弱设备（盒子）流畅默认；"" = 原始分辨率
        "rec_bitrate": 8,          # Mbps
        "rec_duration": 60,        # 秒，0 = 手动停止
        "rec_delay": 0,            # 延迟启动秒数
        "rec_daily": "",           # 每日定时 HH:MM，空 = 不启用
        "rec_merge": True,         # 录制结束后自动合并多个分段
        "rec_start": "",           # 指定开始日期时间（ISO 格式），空 = 不启用
        "rec_end": "",             # 指定结束日期时间（ISO 格式），空 = 不启用
        # 启动与设备记忆
        "startup_scan": True,      # 启动后自动扫描当前网段并弹出设备选择
        "known_devices": [],       # [{"serial": "...", "name": "...", "last": "..."}]
        # 录制后是否把 VFR 时间表规整为 CFR
        "rec_cfr": True,
        # 录制引擎：scrcpy（默认）/ screenrecord（旧设备兼容回退）
        "rec_engine": "scrcpy",    # scrcpy 实测弱设备帧率远高于 screenrecord
        "rec_audio": False,        # scrcpy 引擎是否录制内部音频
        "rec_smooth": True,        # scrcpy 停止时空洞填充+恒定帧率重采样
        "rec_remux": True,         # 录制完成后 ffmpeg faststart 重封装（流复制，秒级）
        "rc_touch_swipe": False,   # 遥控器上下键是否联动触屏滑动
        # 版本检查
        "auto_check_update": True,
        "skip_version": "",
        # 遥控器应用启动预设
        "app_presets": [],         # [{"name": "...", "pkg": "...", "autostart": false}]
        # 遥控器按键宏（录制遥控器按键序列，可原节奏回放）
        "key_macros": [],          # [{"name": "...", "steps": [{"code": "DPAD_DOWN", "gap": 800}]}]
        # 深色模式（切换立即生效并持久化）
        "dark_mode": False,
        # 悬浮性能小窗位置（屏幕坐标，空 = 默认）
        "float_geo": "",
    }

    def __init__(self):
        self.path = self._pick_path()
        self.data = dict(self.DEFAULTS)
        self.load()

    @staticmethod
    def _pick_path() -> Path:
        cand = app_dir() / "config.json"
        try:
            cand.parent.mkdir(parents=True, exist_ok=True)
            with open(cand, "a", encoding="utf-8"):
                pass
            return cand
        except Exception:
            fallback = Path(os.environ.get("APPDATA", Path.home())) / "ADBScreenTool"
            fallback.mkdir(parents=True, exist_ok=True)
            return fallback / "config.json"

    def load(self):
        try:
            if self.path.exists():
                raw = json.loads(self.path.read_text(encoding="utf-8"))
                for k, v in raw.items():
                    if k in self.DEFAULTS:
                        self.data[k] = v
                self._migrate_legacy()
        except Exception:
            pass

    def _migrate_legacy(self):
        """老配置一次性迁移（v1.14.1）。

        v1.13.x 时期写入的 `rec_engine: "screenrecord"` 会一直保留到新版，
        使「scrcpy + 平滑补帧」的录屏卡顿修复对老用户完全不生效（真实反馈踩坑）。
        screenrecord 在弱设备上帧率骤降+秒级空洞，属不可用引擎，故强制迁移；
        原始分辨率（rec_size=0）在弱盒子上编码器欠载，一并迁到长边 800。
        两项在录制页均可手动改回。
        """
        changed = False
        if self.data.get("rec_engine") == "screenrecord":
            self.data["rec_engine"] = "scrcpy"
            changed = True
        if self.data.get("rec_size") in ("0", "", None, "800"):
            # 旧版写的是 "800"（与分辨率下拉的 item data "800x600" 不一致，
            # 导致下拉永远落回「设备原始分辨率」），统一迁到规范值
            self.data["rec_size"] = "800x600"
            changed = True
        if changed:
            self.save()

    def save(self):
        try:
            self.path.write_text(
                json.dumps(self.data, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        except Exception:
            pass

    def __getitem__(self, k):
        return self.data.get(k, self.DEFAULTS.get(k))

    def __setitem__(self, k, v):
        self.data[k] = v
        self.save()


# ---------------------------------------------------------------- ADB 封装

class AdbError(Exception):
    pass


# ---------------------------------------------------------------- 通用助手

def sanitize_filename(name: str, limit: int = 64) -> str:
    """清理 Windows 文件名非法字符，空值回退 device。"""
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", (name or "").strip())
    s = re.sub(r"\s+", " ", s).strip(" .")
    return (s[:limit] or "device")


def local_ip_prefix() -> str:
    """推断本机所在网段的前三段；失败回退 192.168.1。"""
    ip = ""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
        finally:
            s.close()
    except Exception:
        try:
            ip = socket.gethostbyname(socket.gethostname())
        except Exception:
            ip = ""
    parts = [p for p in (ip or "").split(".") if p.isdigit()]
    if len(parts) >= 3 and not ip.startswith("127."):
        return ".".join(parts[:3])
    return "192.168.1"


def scan_subnet(prefix: str, port: int = 5555, timeout: float = 0.4,
                workers: int = 64):
    """并发探测网段内开放指定端口的主机，返回 IP 列表。"""
    from concurrent.futures import ThreadPoolExecutor
    hosts = [f"{prefix}.{i}" for i in range(1, 255)]

    def probe(host):
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(timeout)
        try:
            s.connect((host, port))
            return host
        except Exception:
            return None
        finally:
            s.close()

    with ThreadPoolExecutor(max_workers=workers) as pool:
        return [h for h in pool.map(probe, hosts) if h]


def explain_adb_error(text: str) -> dict:
    """把 adb 原始错误翻译成「标题 / 说明 / 建议」。

    只做语义归类，不吞掉原始错误；调用方仍应把原文放进「详情」。
    """
    raw = (text or "").strip()
    low = raw.lower()
    rules = (
        (("unauthorized", "device unauthorized", "authoriz"),
         "设备未授权调试", "设备尚未允许本机的 ADB 调试请求。",
         "请在设备屏幕上点击「允许」，并勾选「一律允许使用这台计算机进行调试」。"),
        (("more than one device", "multiple devices"),
         "检测到多台设备", "当前 adb 同时连接了多台设备，命令无法确定目标。",
         "请在上方「已连接设备」下拉框中选定一台，或断开多余设备。"),
        (("offline",),
         "设备离线", "设备在 adb 列表中，但当前不可操作。",
         "重新插拔 USB 或重新执行 adb connect；仍失败请在设备端关闭再开启 USB 调试。"),
        (("no devices/emulators found", "device not found", "not found"),
         "未找到设备", "adb 没有发现可用设备。",
         "检查 USB 数据线、设备端 USB 调试开关，以及 IP/端口是否填写正确。"),
        (("cannot connect", "connection refused", "failed to connect",
          "no route to host", "timed out", "timeout"),
         "连接失败或超时", "本机无法与设备建立 ADB 连接。",
         "确认设备与本机在同一网段、能 ping 通，且设备已开启网络调试（端口 5555）。"),
        (("install_failed", "failure [install", "failed to install"),
         "APK 安装失败", "设备包管理器拒绝了本次安装。",
         "展开下方原始错误查看具体原因；常见为签名冲突、版本降级或空间不足。"),
        (("adb server version", "client version", "adb server"),
         "ADB 版本不兼容", "本机 adb 客户端与已运行的 adb server 版本不一致。",
         "在设置页确认 adb 路径后重启 adb 服务，或结束占用 adb server 的其他程序。"),
        (("cannot create file/directory", "no such file or directory",
          "permission denied", "read-only file system"),
         "文件路径不可写", "adb 在目标路径创建文件或目录失败。",
         "检查目标目录是否存在、是否有写权限；中文路径请使用本工具内置的文件传输。"),
        (("closed", "connection reset", "broken pipe"),
         "连接已中断", "ADB 连接在操作过程中被关闭。",
         "确认设备仍在线后重试；无线设备掉线时重新连接。"),
    )
    for keys, title, detail, hint in rules:
        if any(k in low for k in keys):
            return {"title": title, "detail": detail, "hint": hint, "raw": raw}
    return {"title": "ADB 操作失败", "detail": "命令返回了错误。",
            "hint": "请检查设备连接状态后重试；下方为原始错误信息。", "raw": raw}


def diagnose_install_failure(text: str):
    """解析 adb install 失败原因，返回诊断字典；无法识别返回 None。"""
    raw = (text or "").strip()
    low = raw.lower()
    pkg = ""
    m = re.search(r"Package\s+([A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z0-9_]+)+)", raw)
    if m:
        pkg = m.group(1)
    if not pkg:
        m = re.search(r"package:([A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z0-9_]+)+)", raw)
        if m:
            pkg = m.group(1)
    if not pkg:
        m = re.search(r"/data/app/(?:~~[^/]+/)?([A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z0-9_]+)+)",
                      raw)
        if m:
            pkg = m.group(1)
    rules = (
        (("update_incompatible", "signatures do not match", "signature"),
         "签名冲突", "设备上已安装同名应用，但签名与当前 APK 不一致，无法覆盖安装。",
         "如确认要替换，可卸载设备上的旧版本后重试；卸载会清除该应用数据。"),
        (("conflicting_provider",),
         "Provider 冲突", "APK 声明的内容提供者与设备上已有应用冲突。",
         "请卸载占用同一 Provider 的旧应用，或改用不同包名重新打包。"),
        (("conflicting_receiver",),
         "Receiver 冲突", "APK 声明的广播接收者与设备上已有应用冲突。",
         "请卸载冲突应用后重试。"),
        (("version_downgrade",),
         "版本降级", "设备上已安装更高版本，当前 APK 版本更低，系统拒绝降级。",
         "请使用不低于设备现有版本的 APK，或先卸载旧版本。"),
        (("insufficient_storage",),
         "存储空间不足", "设备可用空间不足，无法完成安装。",
         "清理设备存储后重试。"),
        (("invalid_apk", "parse_failed", "no_certificates", "test_only"),
         "APK 无效或受限", "APK 解析失败、未签名，或标记为 test-only。",
         "确认 APK 完整、已签名；test-only 包需使用 adb install -t。"),
        (("user_restricted", "verification_failure", "not_allowed"),
         "系统限制安装", "设备安全策略或厂商限制阻止了安装。",
         "请在设备上允许「未知来源应用安装」，或关闭安装校验后重试。"),
    )
    for keys, title, detail, hint in rules:
        if any(k in low for k in keys):
            return {"title": title, "detail": detail, "hint": hint,
                    "pkg": pkg, "raw": raw}
    return None


def device_name_from_props(props: dict, serial: str = "") -> str:
    """从属性快照取一个适合做文件名的设备名。"""
    for key in ("ro.product.model", "ro.product.device", "ro.product.name",
                "ro.product.brand"):
        val = (props or {}).get(key, "").strip()
        if val:
            return sanitize_filename(val)
    return sanitize_filename(serial or "device")


class AdbClient:
    """adb 命令封装：定位可执行文件、连接设备、执行命令。"""

    def __init__(self, adb_path: str = ""):
        self.adb_path = adb_path or ""
        self.serial = ""
        if not self.adb_path:
            self.adb_path = self.locate()

    # ---------- 定位 ----------
    @staticmethod
    def locate() -> str:
        """按优先级探测 adb：配置 > 同级 platform-tools > 内置(物化到持久目录) > PATH。

        保证「拷贝到任何电脑都能用」：内置 adb 会物化到 %LOCALAPPDATA% 下，
        不依赖目标机是否安装过 adb，也不依赖 exe 目录是否可写。
        """
        cfg = Config()
        if cfg["adb_path"] and Path(cfg["adb_path"]).exists():
            return cfg["adb_path"]
        base = app_dir()
        for cand in (
            base / "platform-tools" / "adb.exe",
            base / "adb.exe",
            base / "platform-tools" / "adb",
            base / "adb",
        ):
            if cand.exists():
                return str(cand)
        bundled = AdbClient._materialize_bundled()
        if bundled:
            return bundled
        found = shutil.which("adb")
        if found:
            return found
        return ""

    @staticmethod
    def bundled_dir() -> Path:
        """内置 adb 的物化目录（%LOCALAPPDATA%\\ADBScreenTool\\platform-tools）。"""
        return Path(os.environ.get("LOCALAPPDATA", Path.home())) / "ADBScreenTool" / "platform-tools"

    @staticmethod
    def ffmpeg_dir() -> Path:
        """内置 ffmpeg 的物化目录（%LOCALAPPDATA%\\ADBScreenTool\\ffmpeg）。"""
        return Path(os.environ.get("LOCALAPPDATA", Path.home())) / "ADBScreenTool" / "ffmpeg"

    @staticmethod
    def ffmpeg_path() -> str:
        """定位 ffmpeg.exe：同级 assets > 内置(物化到持久目录) > PATH。

        用途：录制完成后 faststart 重封装（-c copy，流复制秒级完成），
        保证 moov 前置、任何播放器/网盘预览都能秒开。
        """
        base = app_dir()
        for cand in (base / "assets" / "ffmpeg.exe", base / "ffmpeg.exe"):
            if cand.exists():
                return str(cand)
        if getattr(sys, "frozen", False):
            meipass = getattr(sys, "_MEIPASS", None)
            if meipass and (Path(meipass) / "assets" / "ffmpeg.exe").exists():
                dst_root = AdbClient.ffmpeg_dir()
                try:
                    dst_root.mkdir(parents=True, exist_ok=True)
                    dst = dst_root / "ffmpeg.exe"
                    src = Path(meipass) / "assets" / "ffmpeg.exe"
                    if not dst.exists() or dst.stat().st_size != src.stat().st_size:
                        shutil.copy2(src, dst)
                    return str(dst)
                except Exception:
                    return str(Path(meipass) / "assets" / "ffmpeg.exe")
        found = shutil.which("ffmpeg")
        return found or ""

    @staticmethod
    def _materialize_bundled() -> str:
        """单文件 exe 内置的 adb 位于临时解压目录，退出即被删除。

        因此首次运行将其复制到持久目录（%LOCALAPPDATA%\\ADBScreenTool\\platform-tools），
        保证 adb server 长驻进程不会因源文件消失而失效。
        """
        if not getattr(sys, "frozen", False):
            return ""
        meipass = getattr(sys, "_MEIPASS", None)
        if not meipass:
            return ""
        src = Path(meipass) / "platform-tools"
        if not (src / "adb.exe").exists():
            return ""
        dst_root = AdbClient.bundled_dir()
        try:
            dst_root.mkdir(parents=True, exist_ok=True)
            for f in src.iterdir():
                if f.is_file():
                    target = dst_root / f.name
                    if not target.exists() or target.stat().st_size != f.stat().st_size:
                        shutil.copy2(f, target)
            return str(dst_root / "adb.exe")
        except Exception:
            return str(src / "adb.exe")

    @staticmethod
    def install_to_path() -> tuple:
        """把内置 adb 所在目录加入当前用户的 PATH 环境变量。

        只修改「用户级」PATH（HKCU\\Environment），不碰系统级变量，无需管理员权限，
        也不影响系统里已有的其他 adb（仅追加，不删除原有条目）。

        返回 (成功?, 说明)。
        """
        if os.name != "nt":
            return False, "仅支持 Windows"
        adb_dir = AdbClient.bundled_dir()
        if not (adb_dir / "adb.exe").exists():
            return False, "内置 adb 尚未就绪，请先启动一次本软件"
        try:
            import winreg
        except ImportError:
            return False, "当前 Python 缺少 winreg 模块"

        target = str(adb_dir)
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment", 0,
                                winreg.KEY_READ | winreg.KEY_WRITE) as key:
                try:
                    current, _ = winreg.QueryValueEx(key, "PATH")
                except FileNotFoundError:
                    current = ""
                current = current or ""
                parts = [p for p in current.split(";") if p.strip()]
                if any(p.rstrip("\\").lower() == target.rstrip("\\").lower() for p in parts):
                    return True, "PATH 中已包含该目录，未重复添加"
                parts.append(target)
                winreg.SetValueEx(key, "PATH", 0, winreg.REG_EXPAND_SZ,
                                  ";".join(parts))
            # 通知资源管理器刷新环境变量
            try:
                import ctypes
                HWND_BROADCAST, WM_SETTINGCHANGE = 0xFFFF, 0x1A
                ctypes.windll.user32.SendMessageTimeoutW(
                    HWND_BROADCAST, WM_SETTINGCHANGE, 0, "Environment", 2, 5000, None)
            except Exception:
                pass
            return True, f"已添加 {target} 到当前用户 PATH（新开终端生效）"
        except Exception as exc:
            return False, f"写入失败：{exc}"

    @staticmethod
    def path_has_adb() -> bool:
        """系统 PATH 中是否已存在 adb。"""
        return bool(shutil.which("adb"))

    def version(self) -> str:
        """返回 adb 版本号，如 '1.0.41'。"""
        if not self.adb_path:
            return ""
        rc, out, _ = self.run(["version"], timeout=10)
        if rc != 0:
            return ""
        for line in out.splitlines():
            line = line.strip()
            if line.lower().startswith("android debug bridge version"):
                return line.split("version", 1)[1].strip()
        return out.splitlines()[0].strip() if out else ""

    # ---------- 执行 ----------
    @staticmethod
    def _startupinfo():
        if os.name == "nt":
            si = subprocess.STARTUPINFO()
            si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            return si
        return None

    def run(self, args, timeout=30, binary=False):
        if not self.adb_path:
            raise AdbError("未找到 adb 可执行文件")
        cmd = [self.adb_path] + list(args)
        try:
            p = subprocess.run(
                cmd, capture_output=True, timeout=timeout,
                startupinfo=self._startupinfo(),
            )
        except subprocess.TimeoutExpired:
            raise AdbError(f"命令超时（{timeout}s）：adb {' '.join(args[:3])}")
        except FileNotFoundError:
            raise AdbError("adb 可执行文件不存在")
        out = p.stdout
        err = p.stderr
        if not binary:
            out = out.decode("utf-8", errors="replace")
            err = err.decode("utf-8", errors="replace")
        return p.returncode, out, err

    def _s(self, args):
        """带 -s serial 的命令片段。"""
        return (["-s", self.serial] if self.serial else []) + list(args)

    def spawn(self, args, serial=""):
        """启动一个长驻 adb 子进程（不等待返回）。

        用于 screenrecord 这类需要运行一段时间、由外部信号终止的命令。
        """
        if not self.adb_path:
            raise AdbError("未找到 adb 可执行文件")
        cmd = [self.adb_path]
        if serial:
            cmd += ["-s", serial]
        cmd += list(args)
        return subprocess.Popen(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL, startupinfo=self._startupinfo(),
        )

    def screenrecord_caps(self, serial="") -> dict:
        """探测设备端 screenrecord 的能力。

        返回字段
        --------
        unlimited : 是否支持 --time-limit 0（不限时长）
        max_sec   : 单段时长上限（秒）。新版 Android 上限远大于 180，
                    旧系统（如 Android 4.4）硬限 180。
        hard_cap  : 是否为旧系统的硬上限（旧系统超限会直接报错退出）
        webm      : 是否支持 --output-format webm
        raw       : --help 原始输出

        识别依据（实测 Android 14 与 Android 4.4 两台真机）：
        - 旧版文案 "Default / maximum is 180."   → 硬上限 180
        - 新版文案 "Default 180. Set to 0 to remove the time limit."
          → 支持不限时，且单段上限远大于 180（实测 1800 可用）
        """
        help_text = ""
        for cmd in ("screenrecord --help", "screenrecord -h"):
            # 注意：设备端 `screenrecord --help` 的输出**全在 stderr**，
            # stdout 为空且返回码仍是 0 —— 必须把两个流合并，
            # 否则永远拿到空字符串，能力探测恒为「旧设备」。
            out, err = self.shell_raw(cmd, serial=serial, timeout=15)
            help_text = (out or "") + "\n" + (err or "")
            if "usage" in help_text.lower() or "time-limit" in help_text.lower():
                break
        low = help_text.lower()
        # 帮助文案会换行：真机原文为 "Set to 0\nto remove the time limit."，
        # 单词被拆到两行 → 必须先压掉换行再匹配，否则探测恒为 False
        flat = " ".join(low.split())
        unlimited = "remove the time limit" in flat
        # 旧系统文案含 "maximum is"（新版只说 "Default"）
        hard_cap = "maximum is" in flat
        max_sec = REC_SEG_MAX
        if unlimited:
            # 新系统：单段时长可远超 180，用 1800 作为安全上限
            max_sec = REC_SEG_MAX_UNLIMITED
        return {
            "unlimited": unlimited,
            "max_sec": max_sec,
            "hard_cap": hard_cap,
            "webm": "--output-format" in low,
            "raw": help_text,
        }

    @staticmethod
    def parse_time_limit_error(text: str) -> int:
        """从 screenrecord 的报错里解析真实的时间上限。

        旧系统超限时输出形如
            "Time limit 200s outside acceptable range [1,180]"
        解析出 180 返回；解析不出返回 0。
        """
        import re
        m = re.search(r"acceptable range\s*\[\s*\d+\s*,\s*(\d+)\s*\]", text or "")
        if m:
            try:
                return int(m.group(1))
            except ValueError:
                return 0
        return 0

    def stop_screenrecord(self, serial="") -> tuple:
        """向设备端 screenrecord 发送 SIGINT，使其正常收尾并写出可播放的文件。

        直接杀本地 adb 进程会导致 MP4 缺少 moov 索引而无法播放，
        因此这里通过设备端 PID 精确发送中断信号。

        进程名必须精确等于 screenrecord：模糊匹配会命中
        com.miui.screenrecorder（小米系统录屏）等无关进程，
        导致 "Operation not permitted" 且真正的录屏进程收不到信号。
        """
        target = serial or self.serial
        pid = ""
        for cmd in ("ps -A", "ps"):
            out = self.shell_on(target, cmd, timeout=15) or ""
            for line in out.splitlines():
                parts = line.split()
                if len(parts) < 2 or not parts[1].isdigit():
                    continue
                if parts[-1] != "screenrecord":
                    continue
                pid = parts[1]
                break
            if pid:
                break
        if not pid:
            out = (self.shell_on(target, "pidof screenrecord", timeout=15) or "").strip()
            if out and out.split()[0].isdigit():
                pid = out.split()[0]
        if not pid:
            return False, "未找到设备端 screenrecord 进程"
        self.shell_on(target, f"kill -INT {pid}", timeout=15)
        return True, f"已向设备端 screenrecord（PID {pid}）发送停止信号"

    def wake_screen(self, serial: str = "") -> tuple:
        """唤醒屏幕并解除锁屏。

        Android 11+ 的 screenrecord 在息屏 / 锁屏状态下会立即报错
        "ERROR: INVALID_LAYER_STACK, please check your display state."
        并以返回码 218 退出，设备端只留下 0 字节空文件。
        因此开始录制前必须先唤醒屏幕。
        """
        target = serial or self.serial
        if not target:
            return False, "无设备"
        self.shell_on(target, "input keyevent KEYCODE_WAKEUP", timeout=10)
        self.shell_on(target, "wm dismiss-keyguard", timeout=10)
        return True, "已唤醒屏幕并解除锁屏"

    def screen_state(self, serial: str = "") -> dict:
        """读取屏幕状态（是否点亮 / 是否处于锁屏），用于失败诊断。

        MIUI 等系统在锁屏梦镜状态下 screencap 会静默失败（返回码 1、
        产出 0 字节），只有拿到这两个标志才能给出准确的提示。
        """
        target = serial or self.serial
        out = self.shell_on(target, "dumpsys window", timeout=15) or ""
        state = {"awake": False, "locked": False, "known": False}
        for line in out.splitlines():
            line = line.strip()
            if line.startswith("mAwake="):
                state["awake"] = "mAwake=true" in line
                state["known"] = True
            elif "mDreamingLockscreen=" in line:
                state["locked"] = "mDreamingLockscreen=true" in line
                state["known"] = True
        return state

    def screen_state_text(self, serial: str = "") -> str:
        """屏幕状态的可读描述。"""
        st = self.screen_state(serial)
        if not st.get("known"):
            return ""
        if not st.get("awake"):
            return "设备屏幕处于息屏状态"
        if st.get("locked"):
            return "设备处于锁屏状态（部分系统锁屏时无法截屏/录屏，请先解锁）"
        return ""

    # ---------- 连接 ----------
    def devices(self):
        """返回 [(serial, state), ...]"""
        rc, out, _ = self.run(["devices"], timeout=15)
        if rc != 0:
            return []
        result = []
        for line in out.splitlines()[1:]:
            line = line.strip()
            if not line or "\t" not in line:
                continue
            serial, state = line.split("\t", 1)
            result.append((serial.strip(), state.strip()))
        return result

    def connect(self, ip: str, port: int = 5555) -> tuple:
        target = ip if ":" in ip else f"{ip}:{port}"
        rc, out, err = self.run(["connect", target], timeout=20)
        text = (out + err).strip()
        low = text.lower()
        if "connected to" in low and "cannot" not in low:
            return True, text, target
        if "already connected" in low:
            return True, text, target
        if rc != 0 and not text:
            return False, "adb connect 执行失败", target
        return False, text or "连接失败", target

    def disconnect(self, serial: str = ""):
        target = serial or self.serial
        if not target:
            return False, "无设备"
        rc, out, err = self.run(["disconnect", target], timeout=15)
        return rc == 0, (out + err).strip()

    def pair(self, address: str, code: str):
        """Android 11+ 无线调试配对。address 形如 192.168.1.10:37129。"""
        address = address.strip()
        code = code.strip()
        if not address:
            return False, "未填写配对地址"
        if not code:
            return False, "未填写配对码"
        try:
            rc, out, err = self.run(["pair", address, code], timeout=30)
        except AdbError as exc:
            return False, str(exc)
        text = (out + err).strip()
        low = text.lower()
        ok = rc == 0 and ("success" in low or "paired" in low) and "failed" not in low
        return ok, text or ("配对成功" if ok else "配对失败")

    def get_state(self, serial: str = ""):
        target = serial or self.serial
        if not target:
            return ""
        rc, out, _ = self.run(["-s", target, "get-state"], timeout=15)
        return out.strip() if rc == 0 else ""

    # ---------- 常用操作 ----------
    def shell(self, cmd: str, timeout: int = 30) -> str:
        rc, out, err = self.run(self._s(["shell", cmd]), timeout=timeout)
        return out if rc == 0 else (err or out)

    def shell_on(self, serial: str, cmd: str, timeout: int = 30) -> str:
        """对指定 serial 执行 shell 命令（不改动 self.serial，避免并发互相污染）。"""
        if not serial:
            return ""
        rc, out, err = self.run(["-s", serial, "shell", cmd], timeout=timeout)
        return out if rc == 0 else (err or out)

    def shell_raw(self, cmd: str, serial: str = "", timeout: int = 15) -> tuple:
        """返回 (stdout, stderr) 原始文本，便于解析混合输出。

        设备端 ls 在「部分路径不存在」时会同时输出正常行与错误行，
        需要分别取 stdout/stderr 才能准确判断哪些路径存在。
        """
        target = serial or self.serial
        if not target:
            return "", ""
        rc, out, err = self.run(["-s", target, "shell", cmd], timeout=timeout)
        return out, err

    def logcat_snapshot(self, seconds: float = 2.5, extra=None, serial: str = "") -> str:
        """短暂抓取一段 logcat 后停止，返回文本。

        为什么不用 `logcat -d`：实测部分老设备（Android 6 电视盒子）`logcat -d`
        会一直挂住不返回（30 秒 0 字节）。流式读取 + 定时终止在两端都可靠。
        """
        if not self.adb_path:
            return ""
        cmd = [self.adb_path]
        if serial:
            cmd += ["-s", serial]
        elif self.serial:
            cmd += ["-s", self.serial]
        cmd += ["logcat", "-v", "time"] + list(extra or [])
        lines = []
        try:
            proc = subprocess.Popen(
                cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                startupinfo=self._startupinfo(), bufsize=0)
        except Exception:
            return ""
        import threading
        stop = time.time() + max(0.5, seconds)

        def reader():
            while time.time() < stop and proc.stdout:
                try:
                    line = proc.stdout.readline()
                except Exception:
                    break
                if not line:
                    break
                lines.append(line.decode("utf-8", errors="replace").rstrip())

        th = threading.Thread(target=reader, daemon=True)
        th.start()
        th.join(timeout=seconds + 3)
        try:
            proc.terminate()
            proc.wait(timeout=3)
        except Exception:
            pass
        return "\n".join(lines)

    def getprop_all(self, serial: str = "", timeout: int = 20) -> dict:
        """一次性读取全部系统属性（getprop 无参数输出全量），返回 {属性: 值}。

        比逐个 getprop 快一个数量级：设备端只跑一次命令，解析在本地完成。
        """
        target = serial or self.serial
        if not target:
            return {}
        rc, out, _ = self.run(["-s", target, "shell", "getprop"], timeout=timeout)
        if rc != 0:
            return {}
        props = {}
        for line in out.splitlines():
            line = line.strip()
            if not line.startswith("[") or "]: [" not in line:
                continue
            key, _, rest = line.partition("]: [")
            key = key.lstrip("[").strip()
            val = rest.rstrip("]").strip()
            if key:
                props[key] = val
        return props

    def pull(self, remote: str, local: str, timeout: int = 120):
        """把设备端文件拉到本地。

        adb 的 Windows 版在**目标路径含非 ASCII 字符**时会报
        "cannot create file/directory" 而直接失败（中文目录必现）。
        因此非 ASCII 路径统一先拉到纯 ASCII 的暂存目录，
        再由 Python 搬运到最终位置。
        """
        local_path = Path(local)
        if str(local_path).isascii():
            return self.run(self._s(["pull", remote, local]), timeout=timeout)
        stage = _ascii_stage_path(local_path.suffix)
        rc, out, err = self.run(self._s(["pull", remote, str(stage)]), timeout=timeout)
        if rc != 0 or not stage.exists():
            try:
                stage.unlink()
            except OSError:
                pass
            return rc, out, err
        try:
            local_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(stage), str(local_path))
        except OSError as exc:
            return rc, out, (err + f"\n搬运到本地失败：{exc}").strip()
        return rc, out, err

    def push(self, local: str, remote: str, timeout: int = 300):
        """把本地文件推到设备端（非 ASCII 本地路径同样需要暂存中转）。"""
        local_path = Path(local)
        if str(local_path).isascii():
            return self.run(self._s(["push", local, remote]), timeout=timeout)
        stage = _ascii_stage_path(local_path.suffix)
        try:
            shutil.copy2(str(local_path), str(stage))
        except OSError as exc:
            return 1, "", f"复制到暂存目录失败：{exc}"
        try:
            return self.run(self._s(["push", str(stage), remote]), timeout=timeout)
        finally:
            try:
                stage.unlink()
            except OSError:
                pass

    def install(self, apk: str, extra=()):
        args = self._s(["install"] + list(extra) + [apk])
        return self.run(args, timeout=600)

    def pm_install(self, remote_apk: str, extra=()):
        args = self._s(["shell", "pm", "install"] + list(extra) + [remote_apk])
        return self.run(args, timeout=600)

    # ---------- 遥控器 / 开发者工具 ----------
    @staticmethod
    def _parse_component(line: str):
        m = re.search(r"([A-Za-z0-9_.]+)/([A-Za-z0-9_.$]+)", line or "")
        if not m:
            return "", ""
        pkg, act = m.group(1), m.group(2)
        if act.startswith("."):
            act = pkg + act
        return pkg, act

    def foreground_activity(self, serial: str = "") -> tuple:
        """读取前台应用包名与 Activity（不依赖设备端 grep）。"""
        target = serial or self.serial
        pkg = act = ""
        try:
            text = self.shell_on(target, "dumpsys activity activities", timeout=20) if target \
                else self.shell("dumpsys activity activities", timeout=20)
        except Exception:
            text = ""
        for line in (text or "").splitlines():
            if ("ResumedActivity" in line or "mResumedActivity" in line
                    or "topResumedActivity" in line):
                pkg, act = self._parse_component(line)
                if pkg:
                    break
        if not pkg:
            try:
                win = self.shell_on(target, "dumpsys window windows", timeout=20) if target \
                    else self.shell("dumpsys window windows", timeout=20)
            except Exception:
                win = ""
            for line in (win or "").splitlines():
                if "mCurrentFocus" in line or "mFocusedApp" in line:
                    pkg, act = self._parse_component(line)
                    if pkg:
                        break
        return pkg, act

    def forward_list(self):
        rc, out, err = self.run(self._s(["forward", "--list"]), timeout=15)
        return rc, out, err

    def forward_add(self, local_port: int, remote_port: int):
        return self.run(self._s(["forward", f"tcp:{local_port}", f"tcp:{remote_port}"]),
                        timeout=15)

    def forward_remove(self, local_port: int):
        return self.run(self._s(["forward", "--remove", f"tcp:{local_port}"]),
                        timeout=15)

    def reboot(self, mode: str = ""):
        args = self._s(["reboot"] + ([mode] if mode else []))
        return self.run(args, timeout=20)

    def root_mode(self, enable: bool = True):
        return self.run(self._s(["root" if enable else "unroot"]), timeout=30)

    def getprop(self, name: str) -> str:
        rc, out, _ = self.run(self._s(["shell", "getprop", name]), timeout=15)
        return out.strip() if rc == 0 else ""


# ---------------------------------------------------------------- 后台任务

class _Signals(QObject):
    done = Signal(object)
    fail = Signal(str)
    progress = Signal(object)


class Worker(QRunnable):
    """在线程池中执行 fn，结果通过信号回到主线程。"""

    def __init__(self, fn):
        super().__init__()
        self.fn = fn
        self.signals = _Signals()

    def run(self):
        try:
            result = self.fn()
        except Exception as exc:                      # noqa: BLE001
            try:
                self.signals.fail.emit(str(exc))
            except RuntimeError:
                # 窗口已关闭、信号对象已销毁：结果无人接收，静默丢弃即可
                pass
            return
        try:
            self.signals.done.emit(result)
        except RuntimeError:
            pass


def _keep(win, worker):
    """保持 worker 引用，避免被垃圾回收。"""
    win._workers.append(worker)
    try:
        worker.signals.done.connect(lambda *_: win._workers.remove(worker))
        worker.signals.fail.connect(lambda *_: win._workers.remove(worker))
    except Exception:
        pass


# ---------------------------------------------------------------- 通用组件

def hline():
    f = QFrame()
    f.setFrameShape(QFrame.HLine)
    f.setStyleSheet("color:#E3E8EF;")
    return f


# ---------------------------------------------------------------- 设计令牌（v1.17）

# 统一颜色 / 间距 / 圆角 / 字号：新代码一律引用令牌，避免散落 hex。
TOK_BG = "#F6F8FB"          # 页面底
TOK_CARD = "#FFFFFF"        # 卡片底
TOK_BORDER = "#E6EBF2"      # 边框
TOK_TEXT = "#0F172A"        # 标题 / 主文字
TOK_TEXT2 = "#475569"       # 次要正文
TOK_MUTED = "#94A3B8"       # 辅助 / 占位
TOK_PRIMARY = "#2563EB"     # 主按钮 / 选中 / 链接
TOK_OK = "#16A34A"
TOK_WARN = "#D97706"
TOK_DANGER = "#DC2626"
TOK_SPACE = 12              # 卡片间距
TOK_RADIUS = 12             # 卡片圆角
TOK_RADIUS_CTRL = 8         # 控件圆角


class PageHeader(QWidget):
    """统一页头：左侧大标题 + 英文副标题，右侧页面级动作按钮。"""

    def __init__(self, title, subtitle="", parent=None):
        super().__init__(parent)
        self.setObjectName("PageHeader")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(18, 14, 18, 8)
        lay.setSpacing(10)
        col = QVBoxLayout()
        col.setSpacing(1)
        self.title_label = QLabel(title)
        self.title_label.setObjectName("PageTitle")
        col.addWidget(self.title_label)
        self.subtitle_label = QLabel(subtitle)
        self.subtitle_label.setObjectName("PageSubtitle")
        if not subtitle:
            self.subtitle_label.setVisible(False)
        col.addWidget(self.subtitle_label)
        lay.addLayout(col)
        lay.addStretch(1)
        self.actions = QHBoxLayout()
        self.actions.setSpacing(8)
        lay.addLayout(self.actions)

    def add_action(self, w):
        self.actions.addWidget(w)
        return w


class EmptyState(QFrame):
    """空状态占位：一句话引导 + 可选说明与操作按钮。"""

    def __init__(self, text, hint="", action=None, action_text="", parent=None):
        super().__init__(parent)
        self.setObjectName("EmptyState")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 18, 18, 18)
        lay.setSpacing(6)
        self._title = QLabel(text)
        self._title.setObjectName("EmptyTitle")
        self._title.setAlignment(Qt.AlignCenter)
        self._title.setWordWrap(True)
        self._hint = QLabel(hint)
        self._hint.setObjectName("EmptyHint")
        self._hint.setAlignment(Qt.AlignCenter)
        self._hint.setWordWrap(True)
        self._hint.setVisible(bool(hint))
        lay.addStretch(1)
        lay.addWidget(self._title)
        lay.addWidget(self._hint)
        if action is not None and action_text:
            b = QPushButton(action_text)
            b.setObjectName("GhostButton")
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(action)
            lay.addWidget(b, 0, Qt.AlignHCenter)
        lay.addStretch(1)

    def set_text(self, text, hint=""):
        self._title.setText(text)
        self._hint.setText(hint)
        self._hint.setVisible(bool(hint))


class CollapsibleSection(QWidget):
    """可折叠分组：标题按钮 + 内容容器，默认收起，展开时才占高度。"""

    def __init__(self, title, expanded=False, parent=None):
        super().__init__(parent)
        self._title = title
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        self.btn = QPushButton()
        self.btn.setObjectName("CollapseButton")
        self.btn.setCursor(Qt.PointingHandCursor)
        self.btn.setCheckable(True)
        self.btn.setChecked(bool(expanded))
        self.btn.clicked.connect(self._apply)
        lay.addWidget(self.btn)
        self.body = QWidget()
        self.bl = QVBoxLayout(self.body)
        self.bl.setContentsMargins(0, 2, 0, 0)
        self.bl.setSpacing(8)
        lay.addWidget(self.body)
        self._apply(bool(expanded))

    def _apply(self, _checked=None):
        on = self.btn.isChecked()
        # 用 YaHei 真正带字形的 ►/▼：▸/▾/▶ 在雅黑里是豆腐块
        self.btn.setText(("▼  " if on else "►  ") + self._title)
        self.body.setVisible(on)

    def add(self, w, stretch=0):
        self.bl.addWidget(w, stretch)
        return w

    def add_layout(self, l):
        self.bl.addLayout(l)
        return l

    def set_expanded(self, on: bool):
        self.btn.setChecked(bool(on))
        self._apply()


def add_page_header(page, title, subtitle=""):
    """给页面加统一页头（固定顶部），返回内容区 QVBoxLayout。"""
    outer = QVBoxLayout(page)
    outer.setContentsMargins(0, 0, 0, 0)
    outer.setSpacing(0)
    header = PageHeader(title, subtitle)
    outer.addWidget(header)
    body = QWidget()
    bl = QVBoxLayout(body)
    bl.setContentsMargins(16, 8, 16, 16)
    bl.setSpacing(TOK_SPACE)
    outer.addWidget(body, 1)
    page._page_header = header
    return bl


class Card(QFrame):
    """白色圆角卡片容器。标题可挂右侧控件（如「刷新」按钮）。"""

    def __init__(self, title="", parent=None):
        super().__init__(parent)
        self.setObjectName("Card")
        self.v = QVBoxLayout(self)
        self.v.setContentsMargins(16, 14, 16, 14)
        self.v.setSpacing(10)
        self.title_row = None
        if title:
            row = QHBoxLayout()
            row.setSpacing(8)
            t = QLabel(title)
            t.setObjectName("CardTitle")
            row.addWidget(t)
            row.addStretch(1)
            self.v.addLayout(row)
            self.title_label = t
            self.title_row = row

    def add_title_widget(self, w):
        """把控件放到标题行右侧（标题与操作同行，省一行高度）。"""
        if self.title_row is not None:
            self.title_row.addWidget(w)
        return w

    def add(self, w, stretch=0):
        self.v.addWidget(w, stretch)
        return w

    def add_layout(self, l):
        self.v.addLayout(l)
        return l


_CHIP_DARK = {
    # 浅色 (字, 底) -> 深色 (字, 底)，用于 StatusChip / CopyChip 内联着色的深色换算
    ("#6B7280", "#EEF1F6"): ("#A3B3C6", "#1B2735"),
    ("#D97706", "#FEF3C7"): ("#FBBF24", "#3A2A12"),
    ("#15803D", "#DCFCE7"): ("#4ADE80", "#12301F"),
    ("#B91C1C", "#FEE2E2"): ("#F87171", "#3A1A1A"),
    ("#475569", "#F1F5F9"): ("#94A3B8", "#1B2735"),
    ("#1D4ED8", "#DBEAFE"): ("#93C5FD", "#1E3A5F"),
}


def _app_is_dark():
    """当前是否深色模式（以 QApplication 的 darkMode 属性为准）。"""
    app = QApplication.instance()
    return bool(app is not None and app.property("darkMode") is True)


class CopyChip(QLabel):
    """可点击复制的状态胶囊：点击即把内部值写入剪贴板。"""

    def __init__(self, text="", color="#6B7280", bg="#EEF1F6", parent=None):
        super().__init__(text, parent)
        self.setObjectName("StatusChip")
        self._copy_value = ""
        self._notifier = None
        self._color, self._bg = color, bg
        self.setCursor(Qt.PointingHandCursor)
        self.set_color(color, bg)
        self.setAlignment(Qt.AlignCenter)

    def set_color(self, color, bg):
        self._color, self._bg = color, bg
        self._apply_color()

    def _apply_color(self):
        c, b = self._color, self._bg
        if _app_is_dark():
            c, b = _CHIP_DARK.get((c, b), (c, b))
        self.setStyleSheet(
            f"#StatusChip{{background:{b};color:{c};border-radius:11px;"
            f"padding:3px 12px;font-size:12px;font-weight:600;}}"
        )

    def set_state(self, text, kind="idle"):
        m = {"idle": ("#6B7280", "#EEF1F6"), "busy": ("#D97706", "#FEF3C7"),
             "ok": ("#15803D", "#DCFCE7"), "err": ("#B91C1C", "#FEE2E2")}
        c, b = m.get(kind, m["idle"])
        self.setText(text)
        self.set_color(c, b)

    def set_notifier(self, fn):
        """点击复制后的轻提示（不阻塞操作，不弹窗）。"""
        self._notifier = fn

    def set_copy_value(self, value, tip=""):
        self._copy_value = value or ""
        if self._copy_value:
            self.setToolTip(tip or f"点击复制：{self._copy_value}")
        else:
            self.setToolTip("")

    def mousePressEvent(self, e):
        if self._copy_value:
            QApplication.clipboard().setText(self._copy_value)
            if self._notifier:
                self._notifier(f"已复制：{self._copy_value}")
        super().mousePressEvent(e)


def version_tuple(text):
    """把 v1.8.0 / 1.8 这类版本号转成可比较的元组。"""
    nums = re.findall(r"\d+", text or "")
    return tuple(int(x) for x in nums[:3]) if nums else (0,)


class StatusChip(QLabel):
    """右上角状态标签（可切换颜色）。"""

    def __init__(self, text="", color="#6B7280", bg="#EEF1F6", parent=None):
        super().__init__(text, parent)
        self.setObjectName("StatusChip")
        self.set_color(color, bg)
        self.setAlignment(Qt.AlignCenter)
        self._fit()

    def set_color(self, color, bg):
        self._color, self._bg = color, bg
        self._apply_color()

    def _apply_color(self):
        c, b = self._color, self._bg
        if _app_is_dark():
            c, b = _CHIP_DARK.get((c, b), (c, b))
        self.setStyleSheet(
            f"#StatusChip{{background:{b};color:{c};border-radius:11px;"
            f"padding:3px 12px;font-size:12px;font-weight:600;}}"
        )

    def _fit(self):
        """按文本宽度自适应，避免长文本被裁切。"""
        fm = QFontMetrics(QFont("Microsoft YaHei UI", 9))
        self.setMinimumWidth(fm.horizontalAdvance(self.text()) + 30)
        self.setMaximumWidth(fm.horizontalAdvance(self.text()) + 30)

    def set_state(self, text, kind="idle"):
        m = {
            "idle": ("#6B7280", "#EEF1F6"),
            "busy": ("#D97706", "#FEF3C7"),
            "ok": ("#15803D", "#DCFCE7"),
            "err": ("#B91C1C", "#FEE2E2"),
        }
        c, b = m.get(kind, m["idle"])
        self.setText(text)
        self.set_color(c, b)
        self._fit()


class Banner(QLabel):
    """全局提示条。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Banner")
        self.setWordWrap(True)
        self.setVisible(False)

    def show_msg(self, text, kind="ok", msec=6000):
        """显示提示条；配色由 QSS 的 #Banner[kind=...] 决定，随主题自动切换。"""
        self.setText(text)
        self.setProperty("kind", kind if kind in ("ok", "err", "busy", "info") else "info")
        st = self.style()
        st.unpolish(self)
        st.polish(self)
        self.setVisible(True)
        if msec:
            QTimer.singleShot(msec, self.hide)

    def hide(self):
        self.setVisible(False)


class SegmentBoxes(QWidget):
    """Windows 网络设置风格的分段数字输入（段数可配）。

    每段一个只允许数字的方框，中间以圆点分隔；输满 3 位自动跳到下一段，
    退格时空段回退到上一段。可被顶部的 IP 输入与扫描页的网段前缀复用。
    """

    def __init__(self, count=4, seg_width=52, parent=None):
        super().__init__(parent)
        self.count = count
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)
        self._lay = lay
        self.boxes = []
        for i in range(count):
            if i:
                dot = QLabel(".")
                dot.setObjectName("IPDot")
                lay.addWidget(dot)
            box = QLineEdit()
            box.setObjectName("IPBox")
            box.setFixedWidth(seg_width)
            box.setAlignment(Qt.AlignCenter)
            box.setMaxLength(3)
            box.textChanged.connect(lambda t, b=box: self._on_text(b))
            box.installEventFilter(self)
            lay.addWidget(box)
            self.boxes.append(box)

    # --- 事件 ---
    def eventFilter(self, obj, event):
        from PySide6.QtCore import QEvent
        if event.type() == QEvent.KeyPress:
            if event.key() == Qt.Key_Backspace:
                idx = self.boxes.index(obj) if obj in self.boxes else -1
                if idx >= 0 and not obj.text():
                    if idx > 0:
                        prev = self.boxes[idx - 1]
                        prev.setFocus()
                        prev.selectAll()
                        return True
            if event.key() in (Qt.Key_Up, Qt.Key_Down):
                return True
        return super().eventFilter(obj, event)

    def _on_text(self, box):
        digits = "".join(ch for ch in box.text() if ch.isdigit())
        if digits != box.text():
            box.blockSignals(True)
            box.setText(digits)
            box.blockSignals(False)
        if len(digits) > 3:
            box.blockSignals(True)
            box.setText(digits[:3])
            box.blockSignals(False)
            digits = digits[:3]
        idx = self.boxes.index(box)
        if len(digits) == 3 and idx < self.count - 1:
            self.boxes[idx + 1].setFocus()
            self.boxes[idx + 1].selectAll()

    # --- 值 ---
    def parts(self):
        return [b.text().strip() for b in self.boxes]

    def value(self) -> str:
        parts = self.parts()
        if not all(parts):
            return ""
        return ".".join(parts)

    def set_value(self, ip: str):
        parts = ip.replace(":", ".").split(".")
        for i in range(self.count):
            self.boxes[i].setText(parts[i] if i < len(parts) else "")

    def is_valid(self) -> bool:
        v = self.value()
        if not v:
            return False
        for p in v.split("."):
            if not p.isdigit() or not (0 <= int(p) <= 255):
                return False
        return True


class SegmentIPInput(SegmentBoxes):
    """顶部分段式 IP + 端口输入（前两段默认 192.168）。"""

    def __init__(self, parent=None):
        super().__init__(4, 52, parent)
        self._lay.addSpacing(10)
        self.port = QSpinBox()
        self.port.setRange(1, 65535)
        self.port.setValue(5555)
        self.port.setFixedWidth(76)
        self.port.setAlignment(Qt.AlignCenter)
        self.port.setButtonSymbols(QAbstractSpinBox.NoButtons)
        self.port.setObjectName("IPBox")
        self._lay.addWidget(self.port)
        self.set_prefix(DEFAULT_IP_PREFIX[0], DEFAULT_IP_PREFIX[1])

    def set_prefix(self, a, b):
        self.boxes[0].setText(a)
        self.boxes[1].setText(b)

    def port_value(self) -> int:
        return self.port.value()


class SegmentPrefixInput(SegmentBoxes):
    """网段前缀分段输入（三段，如 192 . 168 . 76）。"""

    def __init__(self, parent=None):
        super().__init__(3, 54, parent)

    def prefix(self) -> str:
        p = self.parts()
        return ".".join(p) if all(p) else ""


class DateTimeDialog(QDialog):
    """日历 + 时间编辑器的组合对话框。

    比直接使用 QDateTimeEdit 更直观：年月日用日历网格点选，
    时分秒用独立的时间编辑器微调。
    """

    def __init__(self, value: datetime.datetime, parent=None):
        super().__init__(parent)
        self.setWindowTitle("选择日期与时间")
        self.setModal(True)
        self.resize(360, 430)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 14, 14, 14)
        lay.setSpacing(10)

        self.cal = QCalendarWidget(self)
        self.cal.setGridVisible(True)
        self.cal.setSelectedDate(value.date())
        lay.addWidget(self.cal, 1)

        trow = QHBoxLayout()
        tl = QLabel("时间")
        tl.setObjectName("FieldLabel")
        self.time_edit = QTimeEdit(QTime(value.hour, value.minute, value.second), self)
        self.time_edit.setDisplayFormat("HH:mm:ss")
        self.time_edit.setObjectName("FieldInput")
        trow.addWidget(tl)
        trow.addWidget(self.time_edit, 1)
        lay.addLayout(trow)

        quick = QHBoxLayout()
        for text, delta in (("+1 分钟", 60), ("+10 分钟", 600),
                            ("+1 小时", 3600), ("+1 天", 86400)):
            b = QPushButton(text)
            b.setObjectName("GhostButton")
            b.clicked.connect(lambda _=False, d=delta: self._shift(d))
            quick.addWidget(b)
        quick.addStretch(1)
        lay.addLayout(quick)

        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.button(QDialogButtonBox.Ok).setText("确定")
        btns.button(QDialogButtonBox.Cancel).setText("取消")
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)

    def _shift(self, seconds):
        cur = self.value() + datetime.timedelta(seconds=seconds)
        self.cal.setSelectedDate(cur.date())
        self.time_edit.setTime(cur.time())

    def value(self) -> datetime.datetime:
        return datetime.datetime.combine(
            self.cal.selectedDate().toPython(), self.time_edit.time().toPython())


class DateTimePicker(QWidget):
    """日期时间选择控件：只读输入框 + 「选择」按钮弹出日历。

    用于录制开始 / 结束时间等场景，一处组件可多处复用，
    也便于统一持久化（直接读写 datetime 对象）。
    """

    def __init__(self, value=None, parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        self.edit = QLineEdit()
        self.edit.setObjectName("FieldInput")
        self.edit.setReadOnly(True)
        self.edit.setAlignment(Qt.AlignCenter)
        lay.addWidget(self.edit, 1)
        self.btn = QPushButton("选择")
        self.btn.setObjectName("GhostButton")
        self.btn.setCursor(Qt.PointingHandCursor)
        self.btn.clicked.connect(self._open)
        lay.addWidget(self.btn)
        self._dt = value or datetime.datetime.now().replace(second=0, microsecond=0)
        self._sync()

    def _sync(self):
        self.edit.setText(self._dt.strftime("%Y-%m-%d %H:%M:%S"))

    def dateTime(self) -> datetime.datetime:
        return self._dt

    def setDateTime(self, dt: datetime.datetime):
        self._dt = dt
        self._sync()

    def _open(self):
        dlg = DateTimeDialog(self._dt, self)
        if dlg.exec() == QDialog.Accepted:
            self.setDateTime(dlg.value())


class Sparkline(QWidget):
    """轻量折线图（自绘，零第三方依赖）。"""

    def __init__(self, title="", color="#2563EB", unit="", ymax=100.0, parent=None):
        super().__init__(parent)
        self.title = title
        self.color = color
        self.unit = unit
        self.ymax = ymax
        self.data = []
        self.setMinimumHeight(150)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def set_data(self, values):
        self.data = list(values)[-120:]
        self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        dark = self.property("darkMode") is True or (
            QApplication.instance() and
            QApplication.instance().property("darkMode") is True)
        p.fillRect(0, 0, w, h,
                   QColor("#16202E" if dark else "#FFFFFF"))
        left, right, top, bottom = 42, w - 12, 34, h - 38
        # 网格
        p.setPen(QPen(QColor("#26364C" if dark else "#EDF1F6"), 1))
        for i in range(5):
            y = top + (bottom - top) * i / 4
            p.drawLine(left, int(y), right, int(y))
        # 标题
        p.setPen(QColor("#8FA3BD" if dark else "#6B7280"))
        p.setFont(QFont("Microsoft YaHei UI", 9))
        p.drawText(12, 22, self.title)
        ymax = (self.ymax if self.unit == "%" else
                max(self.ymax, max(self.data) * 1.15) if self.data else self.ymax)
        # 纵轴刻度
        p.setFont(QFont("Microsoft YaHei UI", 8))
        p.setPen(QColor("#7C90A8" if dark else "#9AA3AF"))
        p.drawText(4, top + 8, f"{ymax:.0f}")
        p.drawText(10, bottom + 4, "0")
        if len(self.data) > 1:
            vals = self.data
            span = right - left
            step = span / max(len(vals) - 1, 1)
            path = QPainterPath()
            for i, v in enumerate(vals):
                x = left + i * step
                y = bottom - (bottom - top) * (min(v / ymax, 1.0))
                if i == 0:
                    path.moveTo(x, y)
                else:
                    path.lineTo(x, y)
            fill = QPainterPath(path)
            fill.lineTo(left + (len(vals) - 1) * step, bottom)
            fill.lineTo(left, bottom)
            fill.closeSubpath()
            p.setPen(Qt.NoPen)
            p.setBrush(QBrush(QColor(self.color + "22")))
            p.drawPath(fill)
            p.setPen(QPen(QColor(self.color), 2))
            p.drawPath(path)


class MetricCard(QFrame):
    """性能指标卡。"""

    def __init__(self, title, unit="", color="#2563EB", parent=None):
        super().__init__(parent)
        self.setObjectName("MetricCard")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(2)
        t = QLabel(title)
        t.setObjectName("MetricName")
        lay.addWidget(t)
        self.value_label = QLabel("--")
        self.value_label.setObjectName("MetricValue")
        self.value_label.setStyleSheet(f"color:{color};")
        lay.addWidget(self.value_label)
        self.sub = QLabel(unit)
        self.sub.setObjectName("MetricSub")
        lay.addWidget(self.sub)

    def set_value(self, text, sub=""):
        self.value_label.setText(text)
        if sub:
            self.sub.setText(sub)


# ---------------------------------------------------------------- 页面基类

class BasePage(QWidget):
    def __init__(self, main):
        super().__init__()
        self.main = main
        self.adb = main.adb

    def require_device(self) -> bool:
        if not self.main.connected:
            QMessageBox.warning(self, "未连接设备", "请先在顶部输入 IP 并点击「连接」。")
            return False
        return True

    def worker(self, fn, on_done=None, on_fail=None):
        w = Worker(fn)
        _keep(self.main, w)
        if on_done:
            w.signals.done.connect(on_done)
        if on_fail:
            w.signals.fail.connect(on_fail)
        QThreadPool.globalInstance().start(w)
        return w


# ---------------------------------------------------------------- 截屏页

class ScreenshotPage(BasePage):
    def __init__(self, main):
        super().__init__(main)
        root = add_page_header(self, "屏幕截取", "Screenshot")
        body = QHBoxLayout()
        body.setSpacing(14)
        root.addLayout(body, 1)

        # ---- 左：控制区 ----
        left = Card("截屏设置")
        cap_btn = QPushButton("立即截屏")
        cap_btn.setObjectName("BigButton")
        cap_btn.setMinimumHeight(62)
        cap_btn.setCursor(Qt.PointingHandCursor)
        cap_btn.clicked.connect(self.capture)
        left.add(cap_btn)

        # 连续截图
        row = QHBoxLayout()
        lbl = QLabel("连续张数")
        lbl.setObjectName("FieldLabel")
        self.batch_count = QSpinBox()
        self.batch_count.setRange(1, 200)
        self.batch_count.setValue(3)
        self.batch_count.setFixedWidth(58)
        lbl2 = QLabel("间隔(秒)")
        lbl2.setObjectName("FieldLabel")
        self.batch_gap = QSpinBox()
        self.batch_gap.setRange(1, 600)
        self.batch_gap.setValue(3)
        self.batch_gap.setFixedWidth(58)
        batch_btn = QPushButton("开始连拍")
        batch_btn.setObjectName("GhostButton")
        batch_btn.clicked.connect(self.batch_capture)
        row.addWidget(lbl)
        row.addWidget(self.batch_count)
        row.addWidget(lbl2)
        row.addWidget(self.batch_gap)
        row.addWidget(batch_btn)
        row.addStretch(1)
        left.add_layout(row)

        left.add(hline())

        # 保存目录
        dir_lbl = QLabel("保存目录")
        dir_lbl.setObjectName("FieldLabel")
        left.add(dir_lbl)
        drow = QHBoxLayout()
        self.dir_edit = QLineEdit()
        self.dir_edit.setReadOnly(True)
        self.dir_edit.setObjectName("FieldInput")
        self.dir_edit.setText(str(self.main.save_dir()))
        self.dir_edit.setCursorPosition(0)
        browse = QPushButton("浏览…")
        browse.setObjectName("GhostButton")
        browse.clicked.connect(self.choose_dir)
        open_dir = QPushButton("打开")
        open_dir.setObjectName("GhostButton")
        open_dir.clicked.connect(self.open_save_dir)
        drow.addWidget(self.dir_edit, 1)
        drow.addWidget(browse)
        drow.addWidget(open_dir)
        left.add_layout(drow)

        # 命名规则
        name_lbl = QLabel("文件命名")
        name_lbl.setObjectName("FieldLabel")
        left.add(name_lbl)
        nrow = QHBoxLayout()
        self.name_edit = QLineEdit(self.main.cfg["name_tpl"])
        self.name_edit.setObjectName("FieldInput")
        self.name_edit.textChanged.connect(self.update_name_preview)
        nrow.addWidget(self.name_edit, 1)
        self.fmt_combo = QComboBox()
        self.fmt_combo.addItems(["png", "jpg"])
        self.fmt_combo.setCurrentText(self.main.cfg["img_format"])
        self.fmt_combo.setFixedWidth(80)
        nrow.addWidget(self.fmt_combo)
        left.add_layout(nrow)
        self.name_hint = QLabel("")
        self.name_hint.setObjectName("Hint")
        left.add(self.name_hint)

        # 开关
        self.chk_open = QCheckBox("保存后打开所在文件夹")
        self.chk_open.setChecked(self.main.cfg["open_dir_after"])
        self.chk_clip = QCheckBox("同时复制到剪贴板")
        self.chk_clip.setChecked(self.main.cfg["copy_clipboard"])
        left.add(self.chk_open)
        left.add(self.chk_clip)

        left.v.addStretch(1)
        left.setFixedWidth(400)
        body.addWidget(left)

        # ---- 右：预览（上）+ 最近截图列表（下）----
        right = QWidget()
        rlay = QVBoxLayout(right)
        rlay.setContentsMargins(0, 0, 0, 0)
        rlay.setSpacing(14)

        preview_card = Card("截图预览")
        self.btn_live = QPushButton("刷新画面")
        self.btn_live.setObjectName("GhostButton")
        self.btn_live.setToolTip("读取设备当前画面（只预览，不保存文件）")
        self.btn_live.clicked.connect(self.refresh_live_preview)
        preview_card.add_title_widget(self.btn_live)
        self.preview = QLabel("尚未截屏")
        self.preview.setObjectName("PreviewBox")
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setMinimumHeight(150)
        self.preview.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        preview_card.add(self.preview)
        self.file_info = QLabel("—")
        self.file_info.setObjectName("Hint")
        self.file_info.setWordWrap(True)
        preview_card.add(self.file_info)
        rlay.addWidget(preview_card, 2)

        hist_card = Card("最近截图")
        self.hist_count = QLabel("双击任意一行即可打开图片")
        self.hist_count.setObjectName("Hint")
        hist_card.add_title_widget(self.hist_count)
        self.hist_table = QTableWidget(0, 3)
        self.hist_table.setHorizontalHeaderLabels(["图片路径", "图片名称", "大小"])
        hh = self.hist_table.horizontalHeader()
        hh.setHighlightSections(False)
        hh.setSectionResizeMode(0, QHeaderView.Stretch)
        hh.setSectionResizeMode(1, QHeaderView.Fixed)
        hh.setSectionResizeMode(2, QHeaderView.Fixed)
        self.hist_table.setColumnWidth(1, 170)
        self.hist_table.setColumnWidth(2, 90)
        self.hist_table.verticalHeader().setVisible(False)
        self.hist_table.verticalHeader().setDefaultSectionSize(32)
        self.hist_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.hist_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.hist_table.cellDoubleClicked.connect(self.open_history)
        hist_card.add(self.hist_table)
        rlay.addWidget(hist_card, 3)

        body.addWidget(right, 1)
        self.update_name_preview()
        self.refresh_history()
        self._live_busy = False

    def showEvent(self, e):
        super().showEvent(e)
        # 首次进入（或换设备后）自动抓一帧当前画面做预览，避免空白框
        if getattr(self.main, "connected", False) and not self._live_busy:
            QTimer.singleShot(120, self.refresh_live_preview)

    def refresh_live_preview(self):
        """读取设备当前画面用于预览，不落盘、不进入最近截图列表。"""
        if not getattr(self.main, "connected", False) or self._live_busy:
            return
        self._live_busy = True
        self.file_info.setText("正在读取设备当前画面…")

        def job():
            return self._exec_out_screencap()

        def done(data):
            self._live_busy = False
            if not data or data[:4] != b"\x89PNG":
                self.file_info.setText("实时预览失败：设备息屏或暂不可截屏（可先唤醒后重试）")
                return
            pm = QPixmap()
            if pm.loadFromData(data):
                self.preview.setPixmap(pm.scaled(
                    max(320, self.preview.width() - 16),
                    max(200, self.preview.height() - 16),
                    Qt.KeepAspectRatio, Qt.SmoothTransformation))
                self.file_info.setText(
                    f"实时预览（未保存）　{pm.width()}×{pm.height()} px　"
                    "点「立即截屏」保存到本地")

        self.worker(job, on_done=done,
                    on_fail=lambda e: (setattr(self, "_live_busy", False),
                                       self.file_info.setText(f"实时预览失败：{e}")))

    # --- 目录 ---
    def choose_dir(self):
        d = QFileDialog.getExistingDirectory(self, "选择截图保存目录", str(self.main.save_dir()))
        if d:
            self.main.cfg["save_dir"] = d
            self.dir_edit.setText(d)
            self.main.banner.show_msg(f"保存目录已改为：{d}", "info", 4000)

    def open_save_dir(self):
        d = self.main.save_dir()
        try:
            os.startfile(str(d))
        except Exception as exc:
            QMessageBox.warning(self, "无法打开目录", str(exc))

    def update_name_preview(self):
        tpl = self.name_edit.text() or "yyyyMMddHHmmss"
        ts = datetime.datetime.now()
        out = (ts.strftime("%Y%m%d%H%M%S")
               .replace("%Y", ts.strftime("%Y")).replace("%M", ts.strftime("%M"))
               .replace("%S", ts.strftime("%S")))
        # 用模板引擎生成示例
        example = self.main.render_name(tpl, ts)
        self.name_hint.setText(f"示例：{example}.{self.fmt_combo.currentText()}")

    # --- 截屏 ---
    def build_name(self, ts: datetime.datetime) -> str:
        return self.main.render_name(self.name_edit.text() or "yyyyMMddHHmmss", ts)

    def _do_capture(self):
        """后台执行截屏：优先 exec-out 直出（二进制安全、免设备临时文件），
        失败回退「设备端 screencap + adb pull」。"""
        adb = self.adb
        remote = REMOTE_TMP
        ts = datetime.datetime.now()
        name = self.build_name(ts)
        ext = self.fmt_combo.currentText()
        target = self.main.save_dir() / f"{name}.{ext}"
        n = 1
        while target.exists():
            target = self.main.save_dir() / f"{name}_{n}.{ext}"
            n += 1

        self._cap_start = time.time()
        data = self._exec_out_screencap()
        if data[:4] != b"\x89PNG":
            # 只有「确实息屏/锁屏/状态未知」才唤醒重试；否则直接报错，
            # 避免无谓地再截一次（旧设备一次截屏就要 4~5 秒）。
            try:
                st = self.adb.screen_state()
            except Exception:
                st = {}
            if (not st.get("known")) or (not st.get("awake")) or st.get("locked"):
                try:
                    self.adb.wake_screen()
                except Exception:
                    pass
                time.sleep(0.6)
                data = self._exec_out_screencap()
        if data[:4] == b"\x89PNG":
            if ext.lower() in ("jpg", "jpeg"):
                # 设备端 screencap 只能出 PNG；选 JPG 时在本地真正转码（此前会写出扩展名为 jpg 的 PNG）
                img = QImage()
                if img.loadFromData(data) and img.save(str(target), "JPG", 92):
                    pass
                else:
                    target.write_bytes(data)
            else:
                target.write_bytes(data)
        else:
            rc, out, err = adb.run(adb._s(["shell", "screencap", "-p", remote]), timeout=40)
            if rc != 0:
                detail = (err or out).strip()[:200] or f"返回码 {rc}"
                hint = self.adb.screen_state_text() or ""
                raise AdbError(f"设备截屏失败：{detail}"
                               + (f"（{hint}）" if hint else ""))
            rc, out, err = adb.pull(remote, str(target), timeout=120)
            adb.shell(f"rm -f {remote}", timeout=20)     # 设备端临时文件清理
            if rc != 0 or not target.exists():
                raise AdbError(f"拉取截图失败：{(err or out).strip()[:200]}")
        if target.exists() and target.stat().st_size == 0:
            target.unlink(missing_ok=True)
            hint = self.adb.screen_state_text() or ""
            raise AdbError("截图文件为空，已删除" + (f"（{hint}）" if hint else ""))
        return str(target)

    def _exec_out_screencap(self):
        """adb exec-out 直出 PNG 字节流（二进制安全，不经设备临时文件）。"""
        try:
            si = AdbClient._startupinfo()
            p = subprocess.Popen(
                [self.adb.adb_path] + self.adb._s(["exec-out", "screencap", "-p"]),
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, startupinfo=si,
            )
            data, _ = p.communicate(timeout=40)
            return data
        except Exception:
            return b""

    def capture(self, silent=False):
        if not self.require_device():
            return
        self.main.set_busy(True, "截屏中…")
        self.worker(self._do_capture,
                    on_done=lambda p: self._on_captured(p, silent),
                    on_fail=lambda e: self._on_fail(e))

    def _on_fail(self, err):
        self.main.set_busy(False)
        self.main.banner.show_msg(f"截屏失败：{err}", "err", 8000)

    def _on_captured(self, path, silent=False):
        self.main.set_busy(False)
        p = Path(path)
        elapsed = time.time() - getattr(self, "_cap_start", time.time())
        pix = QPixmap(str(p))
        if not pix.isNull():
            self.preview.setPixmap(pix.scaled(
                max(320, self.preview.width() - 16), max(240, self.preview.height() - 16),
                Qt.KeepAspectRatio, Qt.SmoothTransformation))
            self.file_info.setText(
                f"{p.name}　·　{pix.width()}×{pix.height()} px　·　"
                f"{human_size(p.stat().st_size)}　·　耗时 {elapsed:.1f} 秒")
        self.main.cfg["name_tpl"] = self.name_edit.text()
        self.main.cfg["img_format"] = self.fmt_combo.currentText()
        self.main.cfg["open_dir_after"] = self.chk_open.isChecked()
        self.main.cfg["copy_clipboard"] = self.chk_clip.isChecked()
        self.main.cfg.save()
        self.main.add_history(path)
        self.refresh_history()
        if not silent:
            self.main.banner.show_msg(f"已保存：{p}", "ok", 6000)
        if self.chk_clip.isChecked() and not pix.isNull():
            QApplication.clipboard().setImage(pix)
        if self.chk_open.isChecked():
            try:
                os.startfile(str(p.parent))
            except Exception:
                pass

    def batch_capture(self):
        if not self.require_device():
            return
        n = self.batch_count.value()
        gap = self.batch_gap.value()
        self._batch_left = n
        self._batch_gap = gap
        self.main.banner.show_msg(f"开始连拍 {n} 张，间隔 {gap} 秒…", "busy", 4000)
        self._batch_timer = QTimer(self)
        self._batch_timer.timeout.connect(self._batch_tick)
        self._batch_timer.start(gap * 1000)
        self._batch_tick()

    def _batch_tick(self):
        if getattr(self, "_batch_left", 0) <= 0:
            self._batch_timer.stop()
            self.main.banner.show_msg("连拍完成", "ok", 5000)
            return
        self._batch_left -= 1
        self.capture(silent=True)

    def refresh_history(self):
        """最近截图改为三列表格：路径 / 名称 / 大小，双击任意单元格打开。"""
        paths = list(getattr(self.main, "_history", []) or [])
        table = self.hist_table
        table.setRowCount(len(paths))
        for i, path in enumerate(paths):
            fp = Path(path)
            try:
                size = fp.stat().st_size
            except OSError:
                size = 0
            cells = ((0, str(fp)), (1, fp.name), (2, human_size(size)))
            for col, text in cells:
                it = QTableWidgetItem(text)
                it.setToolTip(str(fp))
                it.setData(Qt.UserRole, str(fp))
                if col == 2:
                    it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                table.setItem(i, col, it)
        self.hist_count.setText(
            f"双击任意一行即可打开图片　·　共 {len(paths)} 张")

    def open_history(self, row, _col=0):
        it = self.hist_table.item(row, 0)
        path = it.data(Qt.UserRole) if it else ""
        if path and Path(path).exists():
            try:
                os.startfile(path)
            except Exception as exc:
                QMessageBox.warning(self, "打开失败", str(exc))


# ---------------------------------------------------------------- 屏幕录制页

class RecordPage(BasePage):
    """屏幕录制：输出格式、保存路径、文件命名、定时启动、时长倒计时自动停止。

    依赖设备端 screenrecord（Android 4.4 起提供）。旧系统单段上限 180 秒，
    超过时自动分段续录；停止时向设备端进程发 SIGINT，保证 MP4 索引完整可播放。

    定时方式：立即 / 延迟 N 秒 / 每日定时 / 指定开始日期时间 /
    指定开始与结束日期时间（结束时刻到达自动停止）。
    """

    FORMATS = (("MP4（H.264，兼容性最好）", "mp4"),
               ("WebM（VP8，需设备支持）", "webm"))
    SIZES = (("设备原始分辨率", ""),
             ("1280 × 720", "1280x720"),
             ("长边 800（弱设备流畅推荐）", "800x600"),
             ("1920 × 1080", "1920x1080"),
             ("720 × 1280", "720x1280"),
             ("640 × 360", "640x360"))
    SCHEDULES = (("立即开始", "now"),
                 ("延迟若干秒后开始", "delay"),
                 ("每日定时开始", "daily"),
                 ("指定开始日期时间", "at"),
                 ("指定开始与结束日期时间", "range"))

    def __init__(self, main):
        super().__init__(main)
        self._proc = None
        self._stop_flag = False
        self._scrcpy_fallback = False
        self._engine = "screenrecord"
        self._timer = None
        self._pending_timer = None
        self._sched_timer = None
        self._daily_last = ""
        self._files = []
        self._caps = {}
        self._start_at = None
        self._end_at = None
        self._armed = False
        self._fired = False

        root = add_page_header(self, "屏幕录制", "Screen Recorder")
        self._page_header.subtitle_label.setToolTip(
            "录制前会唤醒设备，并按 Android 版本探测单段时长；旧设备超限时自动分段。\n"
            "停止后程序会完成封装、检查与列表刷新，再提示文件可打开。\n"
            "声音仅适用于 scrcpy 引擎和 Android 11+；厂商系统可能限制内部音频。\n"
            "定时录制期间请保持本程序运行。")
        body = QHBoxLayout()
        body.setSpacing(14)
        root.addLayout(body, 1)

        # ---------------- 左：常用设置（高级项折叠）+ 开始/停止 ----------------
        left_col = QVBoxLayout()
        left_col.setSpacing(10)
        lscroll = QScrollArea()
        lscroll.setWidgetResizable(True)
        lscroll.setFrameShape(QFrame.NoFrame)
        lscroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        lscroll.setFixedWidth(408)
        lscroll.setStyleSheet(
            "QScrollArea{background:transparent;border:none;}"
            "QScrollArea > QWidget > QWidget{background:transparent;}")
        lholder = QWidget()
        _lay = QVBoxLayout(lholder)
        _lay.setContentsMargins(0, 0, 0, 0)
        _lay.setSpacing(0)
        lscroll.setWidget(lholder)
        left_col.addWidget(lscroll, 1)

        left = Card("录制设置")
        _lay.addWidget(left)
        _lay.addStretch(1)

        def _form():
            f = QFormLayout()
            f.setContentsMargins(0, 0, 0, 0)
            f.setHorizontalSpacing(10)
            f.setVerticalSpacing(8)
            f.setLabelAlignment(Qt.AlignLeft | Qt.AlignVCenter)
            f.setFieldGrowthPolicy(QFormLayout.ExpandingFieldsGrow)
            return f

        # 录制引擎
        self.engine_combo = QComboBox()
        self.engine_combo.addItem("scrcpy 内嵌（推荐，可录内部音频）", "scrcpy")
        self.engine_combo.addItem("screenrecord（系统自带，兼容旧设备）", "screenrecord")
        self.engine_combo.setObjectName("FieldInput")
        self.engine_combo.setToolTip(
            "scrcpy：内嵌官方 scrcpy-server，弱设备更流畅，可录内部音频（Android 11+），仅输出 MP4。\n"
            "screenrecord：系统自带命令，兼容旧设备，不支持录音，长录制自动分段。")
        self.engine_combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.engine_combo.setMinimumContentsLength(10)
        self.engine_combo.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        try:
            cur = self.main.cfg["rec_engine"]
            idx = self.engine_combo.findData(cur)
            if idx >= 0:
                self.engine_combo.setCurrentIndex(idx)
        except Exception:
            pass
        self.engine_combo.currentIndexChanged.connect(self._sync_engine)

        # 分辨率
        self.size_combo = QComboBox()
        for text, data in self.SIZES:
            self.size_combo.addItem(text, data)
        self.size_combo.setObjectName("FieldInput")
        self.size_combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.size_combo.setMinimumContentsLength(10)
        self.size_combo.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        # 恢复上次选择的分辨率（此前从未从配置回填，每次启动都落回「原始分辨率」，
        # 弱设备 1080p 编码器欠载 → 录出来只有几帧甚至无关键帧）
        saved_size = str(self.main.cfg["rec_size"] or "")
        if saved_size == "800":
            saved_size = "800x600"
        si = self.size_combo.findData(saved_size)
        if si >= 0:
            self.size_combo.setCurrentIndex(si)
        self.size_combo.currentIndexChanged.connect(lambda _: self._persist_rec_cfg())

        # 输出格式
        self.fmt_combo = QComboBox()
        for text, data in self.FORMATS:
            self.fmt_combo.addItem(text, data)
        self.fmt_combo.setObjectName("FieldInput")
        self.fmt_combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.fmt_combo.setMinimumContentsLength(10)
        self.fmt_combo.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.fmt_combo.currentIndexChanged.connect(self.update_name_preview)

        form = _form()
        form.addRow(self._lbl("录制引擎"), self.engine_combo)
        form.addRow(self._lbl("分辨率"), self.size_combo)
        form.addRow(self._lbl("输出格式"), self.fmt_combo)
        left.add_layout(form)

        self.chk_audio = QCheckBox("录制内部声音（Android 11+，需设备支持）")
        self.chk_audio.setChecked(bool(self.main.cfg["rec_audio"]))
        self.chk_audio.setToolTip(
            "scrcpy 引擎专属：通过内嵌 scrcpy server 采集设备内部音频并封装进 MP4。\n"
            "需要 Android 11+；部分 MIUI 机型系统限制音频捕获，开启后会自动降级为无声录制并提示。\n"
            "screenrecord 引擎本身不支持录音，此选项对其无效。")
        self.chk_audio.toggled.connect(lambda _: self._persist_rec_cfg())
        left.add(self.chk_audio)
        self.audio_notice = QLabel()
        self.audio_notice.setObjectName("AudioNotice")
        self.audio_notice.setWordWrap(True)
        self.chk_audio.toggled.connect(self._update_audio_notice)
        self.engine_combo.currentIndexChanged.connect(
            lambda _index: self._update_audio_notice(self.chk_audio.isChecked()))
        left.add(self.audio_notice)
        self._update_audio_notice(self.chk_audio.isChecked())

        self.chk_smooth = QCheckBox("平滑补帧（填充卡顿空洞并规整为恒定帧率）")
        self.chk_smooth.setChecked(bool(self.main.cfg["rec_smooth"]))
        self.chk_smooth.setToolTip(
            "弱设备编码器偶尔欠载，输出帧率骤降并出现 0.5~2 秒的空洞（播放卡顿）。\n"
            "开启后录制停止时自动补帧：空洞处复制最近帧填充，并把整轨规整为恒定帧率，\n"
            "任何播放器都能平滑播放。对已流畅的录制自动跳过，不增加体积。\n"
            "仅 scrcpy 引擎生效；不影响音画同步（音频轨原样保留）。")
        self.chk_smooth.toggled.connect(lambda _: self._persist_rec_cfg())
        left.add(self.chk_smooth)
        self.audio_hint = QLabel("")
        self.audio_hint.setObjectName("Hint")
        self.audio_hint.setWordWrap(True)
        self.audio_hint.setVisible(False)
        left.add(self.audio_hint)

        # ---- 高级设置：码率 / 路径 / 命名 / 定时 / 时长 / 合并 / CFR ----
        self.adv = CollapsibleSection("高级设置（码率 · 保存路径 · 命名 · 定时 · 时长）")
        left.add(self.adv)

        aform = _form()
        brow = QHBoxLayout()
        brow.setSpacing(6)
        self.bitrate_spin = QSpinBox()
        self.bitrate_spin.setRange(1, 100)
        self.bitrate_spin.setValue(int(self.main.cfg["rec_bitrate"]) or 8)
        self.bitrate_spin.setFixedWidth(76)
        self.bitrate_spin.setAlignment(Qt.AlignCenter)
        self.bitrate_spin.setObjectName("FieldInput")
        self.bitrate_spin.valueChanged.connect(lambda _: self._persist_rec_cfg())
        brow.addWidget(self.bitrate_spin)
        brow.addWidget(QLabel("Mbps"))
        brow.addStretch(1)
        aform.addRow(self._lbl("视频码率"), brow)
        self.adv.add_layout(aform)

        self.adv.add(self._lbl("保存路径"))
        drow = QHBoxLayout()
        drow.setSpacing(6)
        self.dir_edit = QLineEdit(self._rec_dir())
        self.dir_edit.setReadOnly(True)
        self.dir_edit.setCursorPosition(0)
        self.dir_edit.setObjectName("FieldInput")
        self.dir_edit.textChanged.connect(lambda _text: self.refresh_output_history())
        browse = QPushButton("浏览…")
        browse.setObjectName("GhostButton")
        browse.clicked.connect(self.choose_dir)
        opener = QPushButton("打开")
        opener.setObjectName("GhostButton")
        opener.clicked.connect(self.open_dir_folder)
        drow.addWidget(self.dir_edit, 1)
        drow.addWidget(browse)
        drow.addWidget(opener)
        self.adv.add_layout(drow)

        self.adv.add(self._lbl("文件名格式"))
        self.name_edit = QLineEdit(self.main.cfg["rec_name_tpl"])
        self.name_edit.setObjectName("FieldInput")
        self.name_edit.textChanged.connect(self.update_name_preview)
        self.adv.add(self.name_edit)
        self.name_hint = QLabel("")
        self.name_hint.setObjectName("Hint")
        self.adv.add(self.name_hint)

        self.adv.add(hline())

        self.adv.add(self._lbl("定时录制"))
        self.schedule_combo = QComboBox()
        for text, data in self.SCHEDULES:
            self.schedule_combo.addItem(text, data)
        self.schedule_combo.setObjectName("FieldInput")
        self.schedule_combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.schedule_combo.setMinimumContentsLength(8)
        self.schedule_combo.currentIndexChanged.connect(self._sync_schedule)
        self.adv.add(self.schedule_combo)

        # --- 延迟 N 秒 ---
        self.delay_row = QWidget()
        drow1 = QHBoxLayout(self.delay_row)
        drow1.setContentsMargins(0, 0, 0, 0)
        drow1.setSpacing(6)
        self.delay_lbl = QLabel("延迟秒数")
        self.delay_lbl.setObjectName("FieldLabel")
        self.delay_spin = QSpinBox()
        self.delay_spin.setRange(1, 3600)
        self.delay_spin.setValue(int(self.main.cfg["rec_delay"]) or 5)
        self.delay_spin.setFixedWidth(84)
        self.delay_spin.setAlignment(Qt.AlignCenter)
        self.delay_spin.setObjectName("FieldInput")
        drow1.addWidget(self.delay_lbl)
        drow1.addWidget(self.delay_spin)
        drow1.addStretch(1)
        self.adv.add(self.delay_row)

        # --- 每日定时时刻 ---
        self.daily_row = QWidget()
        drow2 = QHBoxLayout(self.daily_row)
        drow2.setContentsMargins(0, 0, 0, 0)
        drow2.setSpacing(6)
        self.daily_lbl = QLabel("每日时刻")
        self.daily_lbl.setObjectName("FieldLabel")
        daily_raw = str(self.main.cfg["rec_daily"] or "09:00:00")
        try:
            hh, mm = daily_raw.split(":")[:2]
            self.daily_edit = QTimeEdit(QTime(int(hh), int(mm)))
        except Exception:
            self.daily_edit = QTimeEdit(QTime(9, 0, 0))
        self.daily_edit.setDisplayFormat("HH:mm:ss")
        self.daily_edit.setObjectName("FieldInput")
        drow2.addWidget(self.daily_lbl)
        drow2.addWidget(self.daily_edit)
        drow2.addStretch(1)
        self.adv.add(self.daily_row)

        # --- 指定开始日期时间 ---
        self.start_row = QWidget()
        srow = QHBoxLayout(self.start_row)
        srow.setContentsMargins(0, 0, 0, 0)
        srow.setSpacing(6)
        self.start_lbl = QLabel("开始时间")
        self.start_lbl.setObjectName("FieldLabel")
        self.start_picker = DateTimePicker(
            datetime.datetime.now().replace(second=0, microsecond=0) +
            datetime.timedelta(minutes=1))
        srow.addWidget(self.start_lbl)
        srow.addWidget(self.start_picker, 1)
        self.adv.add(self.start_row)

        # --- 指定结束日期时间 ---
        self.end_row = QWidget()
        erow = QHBoxLayout(self.end_row)
        erow.setContentsMargins(0, 0, 0, 0)
        erow.setSpacing(6)
        self.end_lbl = QLabel("结束时间")
        self.end_lbl.setObjectName("FieldLabel")
        self.end_picker = DateTimePicker(
            datetime.datetime.now().replace(second=0, microsecond=0) +
            datetime.timedelta(hours=1))
        erow.addWidget(self.end_lbl)
        erow.addWidget(self.end_picker, 1)
        self.adv.add(self.end_row)

        self.adv.add(self._lbl("录制时长（倒计时结束自动停止）"))
        durrow = QHBoxLayout()
        durrow.setSpacing(6)
        self.duration_edit = QTimeEdit()
        self.duration_edit.setDisplayFormat("HH:mm:ss")
        self.duration_edit.setButtonSymbols(QAbstractSpinBox.UpDownArrows)
        self.duration_edit.setKeyboardTracking(False)
        self.duration_edit.setFocusPolicy(Qt.StrongFocus)
        self.duration_edit.setAccelerated(True)
        self.duration_edit.setToolTip("使用右侧上下箭头或鼠标滚轮调整时分秒。")
        self.duration_edit.setObjectName("FieldInput")
        self.duration_edit.setFixedWidth(112)
        try:
            self.duration_edit.setTime(QTime(0, int(self.main.cfg["rec_duration"] or 60)))
        except Exception:
            self.duration_edit.setTime(QTime(0, 1, 0))
        durrow.addWidget(self.duration_edit)
        durrow.addWidget(QLabel("时:分:秒（00:00:00 = 手动停止）"))
        durrow.addStretch(1)
        self.adv.add_layout(durrow)

        # 分段合并开关
        self.merge_check = QCheckBox("录制结束后自动把多个分段合并为一个文件")
        self.merge_check.setChecked(bool(self.main.cfg["rec_merge"]))
        self.merge_check.setObjectName("FieldLabel")
        self.adv.add(self.merge_check)

        self.chk_cfr = QCheckBox("录制后自动规整为恒定帧率（改善部分播放器卡顿）")
        self.chk_cfr.setChecked(bool(self.main.cfg["rec_cfr"]))
        self.chk_cfr.setToolTip(
            "screenrecord 输出的是可变帧率（画面不动就不记帧），Windows 自带播放器\n"
            "与 PotPlayer 的部分渲染路径会因此判为卡顿；规整只改时间表，不重新编码、画质不变。")
        self.adv.add(self.chk_cfr)

        self.btn_start = QPushButton("开始录制")
        self.btn_start.setObjectName("BigButton")
        self.btn_start.setMinimumHeight(50)
        self.btn_start.setCursor(Qt.PointingHandCursor)
        self.btn_start.clicked.connect(self.start_recording)
        left_col.addWidget(self.btn_start)

        self.btn_stop = QPushButton("停止录制")
        self.btn_stop.setObjectName("GhostButton")
        self.btn_stop.setEnabled(False)
        self.btn_stop.clicked.connect(self.stop_recording)
        left_col.addWidget(self.btn_stop)

        body.addLayout(left_col)

        # ---------------- 右：状态（置顶）+ 预览 + 历史 ----------------
        right_wrap = QWidget()
        rlay = QVBoxLayout(right_wrap)
        rlay.setContentsMargins(0, 0, 0, 0)
        rlay.setSpacing(12)

        right = Card("录制状态")
        right.v.setContentsMargins(14, 10, 14, 10)
        right.v.setSpacing(6)
        self.state_lbl = QLabel("未开始录制")
        self.state_lbl.setObjectName("InfoValue")
        self.state_lbl.setWordWrap(True)
        right.add(self.state_lbl)

        mrow = QHBoxLayout()
        mrow.setSpacing(8)
        self.metric_elapsed = MetricCard("已录制时长", "时:分:秒", "#2563EB")
        self.metric_left = MetricCard("剩余时长", "时:分:秒", "#F59E0B")
        self.metric_size = MetricCard("产出大小", "MB", "#16A34A")
        for m in (self.metric_elapsed, self.metric_left, self.metric_size):
            m.setFixedHeight(68)
            ml = m.layout()
            ml.setContentsMargins(10, 3, 10, 3)
            ml.setSpacing(0)
            mrow.addWidget(m)
        right.add_layout(mrow)

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setVisible(False)
        right.add(self.progress)
        rlay.addWidget(right)

        prev_card = Card("录制预览")
        prev_card.v.setContentsMargins(14, 10, 14, 10)
        prev_card.v.setSpacing(6)
        self.preview = QLabel("录制开始后自动显示设备画面")
        self.preview.setObjectName("PreviewBox")
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setMinimumHeight(72)
        self.preview.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        prev_card.add(self.preview, 1)
        prow = QHBoxLayout()
        prow.setSpacing(8)
        self.lbl_preview = QLabel("未开始")
        self.lbl_preview.setObjectName("Hint")
        self.chk_preview = QCheckBox("自动刷新预览")
        self.chk_preview.setChecked(False)
        self.chk_preview.setToolTip(
            "开：每 2~6 秒抓一帧做预览，设备与网络较慢时会让 screenrecord 掉帧；\n"
            "关（默认）：只录不预览，画面最流畅。需要看画面时可点「刷新一帧」。")
        self.btn_preview = QPushButton("刷新一帧")
        self.btn_preview.setObjectName("GhostButton")
        self.btn_preview.clicked.connect(lambda: self._refresh_preview(manual=True))
        prow.addWidget(self.lbl_preview, 1)
        prow.addWidget(self.chk_preview)
        prow.addWidget(self.btn_preview)
        prev_card.add_layout(prow)

        hist = Card("录制成果历史")
        hist.v.setContentsMargins(14, 10, 14, 10)
        hist.v.setSpacing(6)
        hist.title_label.setToolTip("按时间倒序；双击任意一行打开")
        self.file_table = QTableWidget(0, 3)
        self.file_table.setHorizontalHeaderLabels(["文件名称", "文件大小", "文件地址"])
        fh = self.file_table.horizontalHeader()
        fh.setHighlightSections(False)
        fh.setSectionResizeMode(0, QHeaderView.Fixed)
        fh.setSectionResizeMode(1, QHeaderView.Fixed)
        fh.setSectionResizeMode(2, QHeaderView.Stretch)
        self.file_table.setColumnWidth(0, 170)
        self.file_table.setColumnWidth(1, 86)
        self.file_table.verticalHeader().setVisible(False)
        self.file_table.verticalHeader().setDefaultSectionSize(28)
        self.file_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.file_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.file_table.setMinimumHeight(56)
        self.file_table.setMaximumHeight(170)
        self.file_table.cellDoubleClicked.connect(self.open_output_file)
        hist.add(self.file_table)
        QTimer.singleShot(0, self.refresh_output_history)
        self.video_hint = QLabel("—")
        self.video_hint.setObjectName("Hint")
        self.video_hint.setWordWrap(True)
        self.video_hint.setMaximumHeight(34)
        hist.add(self.video_hint)

        # 预览与历史用可拖拽分隔条：小窗口自动压缩表格，大窗口可拉高任意一块
        split = QSplitter(Qt.Vertical)
        split.setChildrenCollapsible(False)
        split.setHandleWidth(6)
        split.addWidget(prev_card)
        split.addWidget(hist)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 2)
        rlay.addWidget(split, 1)
        body.addWidget(right_wrap, 1)

        self._preview_timer = QTimer(self)
        self._preview_timer.setInterval(2000)
        self._preview_timer.timeout.connect(self._refresh_preview)
        self._preview_busy = False
        self._preview_slow = 0
        self._sync_schedule()
        self.update_name_preview()

    # ---------------- 小工具 ----------------
    def _sync_engine(self):
        """scrcpy 引擎只输出 MP4 且不产生分段，锁定格式与合并选项。"""
        is_scrcpy = (self.engine_combo.currentData() == "scrcpy")
        self.fmt_combo.setEnabled(not is_scrcpy)
        self.merge_check.setEnabled(not is_scrcpy)
        self._persist_rec_cfg()

    @staticmethod
    def _lbl(text):
        l = QLabel(text)
        l.setObjectName("FieldLabel")
        return l

    def _rec_dir(self):
        # 以输入框显示的目录为准（可与配置不一致时优先显示值）
        txt = self.dir_edit.text().strip() if hasattr(self, "dir_edit") else ""
        if txt:
            return txt
        d = self.main.cfg["rec_dir"]
        return d or str(self.main.save_dir())

    def choose_dir(self):
        d = QFileDialog.getExistingDirectory(self, "选择录制文件保存目录", self._rec_dir())
        if d:
            self.main.cfg["rec_dir"] = d
            self.dir_edit.setText(d)
            self.main.banner.show_msg(f"录制保存目录已改为：{d}", "info", 4000)

    def open_dir_folder(self):
        try:
            os.startfile(self._rec_dir())
        except Exception as exc:
            QMessageBox.warning(self, "无法打开目录", str(exc))

    def update_name_preview(self):
        tpl = self.name_edit.text() or "yyyyMMddHHmmss"
        ext = self.fmt_combo.currentData() or "mp4"
        example = self.main.render_name(tpl, datetime.datetime.now())
        self.name_hint.setText(f"示例：{example}.{ext}")

    def _sync_schedule(self):
        """按定时方式显示/隐藏对应的设置行。"""
        mode = self.schedule_combo.currentData()
        self.delay_row.setVisible(mode == "delay")
        self.daily_row.setVisible(mode == "daily")
        self.start_row.setVisible(mode in ("at", "range"))
        self.end_row.setVisible(mode == "range")

    @staticmethod
    def _hms(sec):
        sec = int(max(0, sec))
        return f"{sec // 3600:02d}:{sec % 3600 // 60:02d}:{sec % 60:02d}"

    @staticmethod
    def _fmt_size(total: int):
        """产出大小：小于 1MB 用 KB 显示，避免显示成 0.0。"""
        if total < 1024 * 1024:
            return f"{total / 1024:.1f}", "KB"
        return f"{total / 1024 / 1024:.1f}", "MB"

    def _duration_secs(self) -> int:
        """录制时长（秒）。00:00:00 表示手动停止。"""
        t = self.duration_edit.time()
        return t.hour() * 3600 + t.minute() * 60 + t.second()

    def _persist_rec_cfg(self):
        """把录制相关设置写回配置文件，下次启动沿用。"""
        try:
            self.main.cfg["rec_duration"] = self._duration_secs()
            self.main.cfg["rec_delay"] = self.delay_spin.value()
            self.main.cfg["rec_daily"] = self.daily_edit.time().toString("HH:mm:ss")
            self.main.cfg["rec_start"] = self.start_picker.dateTime().isoformat(timespec="seconds")
            self.main.cfg["rec_end"] = self.end_picker.dateTime().isoformat(timespec="seconds")
            self.main.cfg["rec_merge"] = bool(self.merge_check.isChecked())
            if hasattr(self, "engine_combo"):
                self.main.cfg["rec_engine"] = self.engine_combo.currentData() or "screenrecord"
            if hasattr(self, "chk_audio"):
                self.main.cfg["rec_audio"] = bool(self.chk_audio.isChecked())
            if hasattr(self, "chk_smooth"):
                self.main.cfg["rec_smooth"] = bool(self.chk_smooth.isChecked())
            if hasattr(self, "size_combo"):
                self.main.cfg["rec_size"] = self.size_combo.currentData() or ""
            if hasattr(self, "bitrate_spin"):
                self.main.cfg["rec_bitrate"] = int(self.bitrate_spin.value())
        except Exception:
            pass

    # ---------------- 调度 ----------------
    def showEvent(self, e):
        super().showEvent(e)
        if getattr(self.main, "connected", False):
            self.update_audio_support()

    def update_audio_support(self):
        """按设备 Android 版本提示音频录制可用性。

        scrcpy 官方限制：音频捕获 API 仅 Android 11+（API 30+）提供；
        旧设备（Android 6~10 的电视盒子）录不到内部声音是系统级限制，
        非软件缺陷——提前明示，避免「录完发现没声音」的困惑。
        """
        adb = self.adb

        def job():
            out = adb.shell("getprop ro.build.version.sdk", timeout=15)
            line = out.strip().splitlines()[-1] if out.strip() else ""
            digits = "".join(ch for ch in line if ch.isdigit())
            return int(digits) if digits else None

        def done(sdk):
            if sdk is None:
                self.audio_hint.setText("")
                self.audio_hint.setVisible(False)
                return
            if sdk < 30:
                self.chk_audio.setChecked(False)
                self.chk_audio.setEnabled(False)
                self.audio_hint.setText(
                    f"⚠ 当前设备 API {sdk}（低于 Android 11）：系统不提供内部音频"
                    "捕获接口，无法录制内部声音（scrcpy 官方同样受限）。"
                    "引擎仍可用「平滑补帧」保证画面流畅。")
                self.audio_hint.setVisible(True)
            else:
                self.chk_audio.setEnabled(True)
                self.audio_hint.setText(
                    f"当前设备 API {sdk}：支持录制内部音频。")
                self.audio_hint.setVisible(True)

        def fail(_e):
            self.audio_hint.setText("")
            self.audio_hint.setVisible(False)

        self.worker(job, on_done=done, on_fail=fail)

    def start_recording(self):
        if self._proc is not None:
            self.main.banner.show_msg("已有录制任务在进行中", "err", 4000)
            return
        if not self.require_device():
            return
        if self.chk_audio.isChecked() and self.engine_combo.currentData() == "scrcpy":
            answer = QMessageBox.question(
                self, "确认录制设备声音",
                "内部音频会写入录像文件。请确认你有权录制设备播放的声音。\n\n继续吗？",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if answer != QMessageBox.Yes:
                return
        mode = self.schedule_combo.currentData()
        self._stop_flag = False
        self._scrcpy_fallback = False
        self._armed = False
        self._fired = False
        self._end_at = None
        self._start_at = None
        self._persist_rec_cfg()

        if mode == "now":
            self._do_start()
            return

        if mode == "delay":
            self._pending_secs = self.delay_spin.value()
            if self._pending_timer:
                self._pending_timer.stop()
            self._pending_timer = QTimer(self)
            self._pending_timer.timeout.connect(self._tick_pending)
            self._pending_timer.start(1000)
            self.btn_start.setEnabled(False)
            self.state_lbl.setText(f"将在 {self._pending_secs} 秒后开始录制…")
            return

        if mode == "daily":
            self._daily_time = self.daily_edit.time()
            self._armed = True
            self._ensure_sched_timer()
            self.btn_start.setEnabled(False)
            self.state_lbl.setText(
                f"已启用每日定时录制：{self.daily_edit.time().toString('HH:mm:ss')}"
                "（软件需保持运行）")
            self.main.banner.show_msg(
                f"已设定每日 {self.daily_edit.time().toString('HH:mm:ss')} 自动开始录制",
                "ok", 6000)
            return

        # at / range
        self._start_at = self.start_picker.dateTime()
        if mode == "range":
            self._end_at = self.end_picker.dateTime()
            if self._end_at <= self._start_at:
                self._end_at += datetime.timedelta(days=1)
        self._armed = True
        self._ensure_sched_timer()
        self.btn_start.setEnabled(False)
        if mode == "range":
            self.state_lbl.setText(
                f"已设定录制时段：{self._start_at:%Y-%m-%d %H:%M:%S} → "
                f"{self._end_at:%Y-%m-%d %H:%M:%S}（软件需保持运行）")
            self.main.banner.show_msg(
                f"已设定录制时段 {self._start_at:%m-%d %H:%M} → {self._end_at:%m-%d %H:%M}",
                "ok", 8000)
        else:
            self.state_lbl.setText(
                f"已设定开始时间：{self._start_at:%Y-%m-%d %H:%M:%S}（软件需保持运行）")
            self.main.banner.show_msg(
                f"已设定 {self._start_at:%Y-%m-%d %H:%M:%S} 自动开始录制", "ok", 8000)

    def _tick_pending(self):
        self._pending_secs -= 1
        if self._pending_secs <= 0:
            self._pending_timer.stop()
            self.btn_start.setEnabled(True)
            self._do_start()
        else:
            self.state_lbl.setText(f"将在 {self._pending_secs} 秒后开始录制…")

    def _ensure_sched_timer(self):
        if self._sched_timer is None:
            self._sched_timer = QTimer(self)
            self._sched_timer.timeout.connect(self._tick_schedule)
            self._sched_timer.start(1000)

    def _tick_schedule(self):
        """每秒检查一次：到点开始 / 到点停止。"""
        if not self._armed:
            return
        now = datetime.datetime.now()
        if self._proc is not None:
            # 录制中：到达设定的结束时间就自动停
            if self._end_at and now >= self._end_at:
                self._stop_flag = True
                self.state_lbl.setText("已到设定的结束时间，正在停止录制…")
                self.btn_stop.setEnabled(False)
            return
        mode = self.schedule_combo.currentData()
        if mode == "daily":
            t = getattr(self, "_daily_time", None)
            if t is None:
                return
            key = now.strftime("%Y%m%d%H%M")
            if self._daily_last == key:
                return
            if now.hour == t.hour() and now.minute == t.minute():
                self._daily_last = key
                self.btn_start.setEnabled(True)
                self._do_start()
            return
        if (mode in ("at", "range") and self._start_at and not self._fired
                and now >= self._start_at):
            self._fired = True
            self.btn_start.setEnabled(True)
            self._do_start()

    # ---------------- 录制 ----------------
    def _do_start(self):
        serial = self.main.serial
        ext = self.fmt_combo.currentData() or "mp4"
        size = self.size_combo.currentData() or ""
        bitrate = self.bitrate_spin.value()
        duration = self._duration_secs()
        tpl = self.name_edit.text() or "yyyyMMddHHmmss"
        base = self.main.render_name(tpl, datetime.datetime.now())
        target_dir = self._rec_dir()
        self.main.set_busy(True, "准备录制…")

        def prep():
            adb = self.adb
            engine = (self.engine_combo.currentData() or "screenrecord")
            # Android 11+ 息屏 / 锁屏时 screenrecord 会立即以
            # INVALID_LAYER_STACK 退出（只留 0 字节空文件），必须先唤醒屏幕；
            # scrcpy 引擎在息屏时编码器几乎不出帧，同样需要唤醒
            try:
                adb.wake_screen(serial)
            except Exception:
                pass
            time.sleep(0.8)
            if engine == "scrcpy":
                return {}, "mp4", ""
            caps = adb.screenrecord_caps(serial)
            note = ""
            use_ext = ext
            if use_ext == "webm" and not caps.get("webm"):
                use_ext = "mp4"
                note = "设备端 screenrecord 不支持 WebM 输出，已自动回退为 MP4"
            return caps, use_ext, note

        def prep_done(res):
            caps, use_ext, note = res
            self.main.set_busy(False)
            engine = self.engine_combo.currentData() or "screenrecord"
            smooth = "开" if (engine == "scrcpy"
                              and self.chk_smooth.isChecked()) else "关"
            audio = ("录内部音频" if (engine == "scrcpy"
                                      and self.chk_audio.isChecked())
                     else "无声")
            self.main.banner.show_msg(
                f"录制中：引擎 {engine} · 平滑补帧 {smooth} · {audio}"
                + ("（选中画面为动态内容时帧率更佳）" if engine == "scrcpy" else ""),
                "busy", 0)
            if note:
                self.main.banner.show_msg(note, "info", 7000)
            self._caps = caps
            self._launch(base, use_ext, size, bitrate, duration, target_dir, caps)

        def prep_fail(e):
            self.main.set_busy(False)
            self.main.banner.show_msg(f"准备录制失败：{e}", "err", 9000)

        self.worker(prep, on_done=prep_done, on_fail=prep_fail)

    def _launch(self, base, ext, size, bitrate, duration, target_dir, caps):
        if (self.engine_combo.currentData() == "scrcpy") and not self._scrcpy_fallback:
            self._launch_scrcpy(base, ext, size, bitrate, duration, target_dir)
            return
        self._engine = "screenrecord"
        self._stop_flag = False
        self._files = []
        self._start_ts = time.time()
        self._duration = duration
        self.btn_start.setEnabled(False)
        self.btn_stop.setEnabled(True)
        self.progress.setVisible(True)
        self.progress.setValue(0)
        self.state_lbl.setText("录制中…")
        self.metric_elapsed.set_value(self._hms(0))
        self.metric_left.set_value(self._hms(duration) if duration > 0 else "手动停止")
        self.metric_size.set_value("0.0", "KB")
        if self._timer:
            self._timer.stop()
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(1000)
        if self.chk_preview.isChecked():
            self.lbl_preview.setText("正在获取首帧…（设备较慢时需数秒）")
            self._preview_timer.start(1500)

        def job():
            files, errors = self._record_job(base, ext, size, bitrate, duration,
                                            target_dir, caps)
            # 分段合并在后台线程内完成，避免阻塞界面
            if files and self.merge_check.isChecked():
                files, note, merge_errors = self._merge_parts(files, base, ext)
                if note:
                    errors = list(errors) + [note]
                if merge_errors:
                    errors = list(errors) + merge_errors
            return files, errors

        def done(result):
            files, errors = result
            self._finish(files, errors)

        def fail(e):
            self._finish([], [str(e)])
            self.main.banner.show_msg(f"录制失败：{e}", "err", 9000)

        self.worker(job, on_done=done, on_fail=fail)

    def _launch_scrcpy(self, base, ext, size, bitrate, duration, target_dir):
        """scrcpy 内嵌引擎：单 MP4 直出本地（数据经 socket 落盘，无设备端临时文件）。"""
        from scrcpy_record import ScrcpyRecorder
        self._engine = "scrcpy"
        self._scrcpy_fallback = False
        self._stop_flag = False
        self._files = []
        self._start_ts = time.time()
        self._duration = duration
        self.btn_start.setEnabled(False)
        self.btn_stop.setEnabled(True)
        self.progress.setVisible(True)
        self.progress.setValue(0)
        self.state_lbl.setText("录制中（scrcpy 引擎）…")
        self.metric_elapsed.set_value(self._hms(0))
        self.metric_left.set_value(self._hms(duration) if duration > 0 else "手动停止")
        self.metric_size.set_value("0.0", "KB")
        if self._timer:
            self._timer.stop()
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(1000)
        # scrcpy 直出无设备端文件，预览的 screencap 不与录制争抢设备编码器，可照常开启
        if self.chk_preview.isChecked():
            self.lbl_preview.setText("正在获取首帧…（设备较慢时需数秒）")
            self._preview_timer.start(1500)

        # scrcpy 的 max_size 限制较长边：1280x720/720x1280 → 1280，以此类推
        max_size = 0
        if size:
            try:
                w, h = (int(x) for x in size.lower().split("x"))
                max_size = max(w, h)
            except ValueError:
                max_size = 0
        want_audio = self.chk_audio.isChecked()
        serial = self.main.serial
        out_path = Path(target_dir) / f"{base}.mp4"
        self._scrcpy_out = out_path
        self._files = [str(out_path)]  # 让时长/大小指标在录制中就能刷新
        self._proc = "scrcpy"  # 哨兵：让定时/停止/关闭窗口逻辑视为录制中

        def job():
            errors = []
            rec = ScrcpyRecorder(self.adb, serial, asset_path("scrcpy-server.jar"))
            try:
                rec.start(out_path, mode="mp4", audio=want_audio,
                          max_size=max_size, bit_rate=bitrate * 1_000_000,
                          smooth=bool(self.chk_smooth.isChecked()))
                # 启动（推 jar / 建转发 / 握手）耗时 0.6~1.6s，不应计入录制时长：
                # 旧实现 _start_ts 记在 rec.start() 之前，_tick 到点就置 _stop_flag，
                # 5 秒任务实际只录 4.4 秒（实测），慢设备上短时长更短。
                self._start_ts = time.time()
                end = time.time() + duration if duration > 0 else None
                while not self._stop_flag:
                    if end and time.time() >= end:
                        break
                    if rec.stream_error:
                        break
                    rec.pump(0.4)
                rec.stop()
            except Exception as exc:
                # 无论哪一步失败都必须清理（杀 server、撤转发），否则设备端残留进程
                try:
                    rec.stop()
                except Exception:
                    pass
                raise
            if rec.stream_error:
                errors.append(f"视频流中途异常（已保留此前内容）：{rec.stream_error}")
            if want_audio and not rec.audio_active:
                errors.append(f"本次未录制音频：{rec.audio_note or '设备不支持'}")
            if rec.video_frames > 0 and rec.keyframes == 0:
                errors.append(
                    "未收到关键帧（设备编码器在所选分辨率下过慢），画面可能无法解码；"
                    "请把分辨率改为「长边 800」后重录")
            if rec.video_frames == 0 and not rec.stream_error:
                errors.append(
                    "scrcpy 未收到任何画面帧（设备静止画面时编码器不出帧）："
                    "请确认屏幕点亮、画面有变化后重录，或改用 screenrecord 引擎")
            files = [str(out_path)] if out_path.exists() and out_path.stat().st_size > 0 else []
            return files, errors

        def done(result):
            files, errors = result
            self._finish(files, errors)

        def fail(e):
            self._proc = None
            # 自动回退 screenrecord 引擎（每次启动只回退一次，避免循环）
            self._scrcpy_fallback = True
            self.main.banner.show_msg(
                f"scrcpy 引擎录制失败：{e}，已自动回退 screenrecord 引擎重试", "info", 9000)

            def caps_job():
                return self.adb.screenrecord_caps(serial)

            def caps_done(caps):
                self.main.set_busy(False)
                self._launch(base, "mp4", size, bitrate, duration, target_dir, caps)

            def caps_fail(err):
                self.main.set_busy(False)
                self._finish([], [f"回退失败：{err}"])

            self.main.set_busy(True, "回退 screenrecord 引擎…")
            self.worker(caps_job, on_done=caps_done, on_fail=caps_fail)

        self.worker(job, on_done=done, on_fail=fail)

    def _record_job(self, base, ext, size, bitrate, duration, target_dir, caps):
        """后台线程执行实际录制：分段 → 拉回本地 → 清理设备端临时文件。

        返回 (文件列表, 错误信息列表)。拉取失败时**保留设备端文件**，
        以免数据彻底丢失，并把失败原因回传给界面。

        分段策略（按设备能力自适应，实测依据）：
        - 新版 Android：--help 含 "Set to 0 to remove the time limit"，
          单段上限远超 180 秒（实测 1800 可用）→ 长录制基本不产生分段。
        - 旧版 Android（如 4.4）：--help 含 "Default / maximum is 180."，
          单段硬限 180 秒 → 必须分段，并由 _merge_parts 合并成单文件。
        - 万一探测文案与实际不符，运行时报 "outside acceptable range [1,N]"
          时，从报错里解析出真实上限并降级重试。
        """
        adb = self.adb
        serial = self.main.serial
        unlimited = bool(caps.get("unlimited"))
        # 单段上限：新系统取 1800，旧系统取 180
        seg_max = int(caps.get("max_sec") or REC_SEG_MAX)
        files = []
        errors = []
        seg = 0
        remaining = duration
        while True:
            seg += 1
            if remaining > 0:
                limit = min(seg_max, remaining)
            elif unlimited:
                limit = 0
            else:
                limit = seg_max
            # 是否会产生多个分段 → 决定是否加 _partNN 后缀
            part = base
            if duration == 0 or duration > seg_max:
                part = f"{base}_part{seg:02d}"
            remote = f"/sdcard/_adbtool_rec_{seg:02d}.{ext}"
            cmd = ["shell", "screenrecord"]
            if size:
                cmd += ["--size", size]
            cmd += ["--bit-rate", str(bitrate * 1000000)]
            if ext == "webm":
                cmd += ["--output-format", "webm"]
            cmd += ["--time-limit", str(limit)]
            cmd.append(remote)

            proc = adb.spawn(cmd, serial)
            self._proc = proc
            while proc.poll() is None:
                if self._stop_flag:
                    try:
                        adb.stop_screenrecord(serial)
                    except Exception:
                        pass
                    try:
                        proc.wait(timeout=20)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                    break
                time.sleep(0.35)
            self._proc = None
            out = ""
            try:
                if proc.stdout:
                    out = proc.stdout.read().decode("utf-8", "replace")
            except Exception:
                pass
            out = (out or "").strip()
            if out:
                errors.append(out[:200])

            # 运行时降级：设备实际上限低于探测值（如探测文案与实现不符），
            # 报错里带真实上限，解析后按真实上限重试本段。
            if out and "acceptable range" in out:
                real_max = adb.parse_time_limit_error(out)
                if real_max and real_max < seg_max:
                    seg_max = real_max
                    errors.append(
                        f"设备实际单段上限为 {real_max} 秒，已自动适配并继续录制")
                    if remaining > 0:
                        limit = min(seg_max, remaining)
                    elif unlimited:
                        limit = 0
                    else:
                        limit = seg_max
                    cmd = ["shell", "screenrecord"]
                    if size:
                        cmd += ["--size", size]
                    cmd += ["--bit-rate", str(bitrate * 1000000)]
                    if ext == "webm":
                        cmd += ["--output-format", "webm"]
                    cmd += ["--time-limit", str(limit)]
                    cmd.append(remote)
                    proc = adb.spawn(cmd, serial)
                    self._proc = proc
                    while proc.poll() is None:
                        if self._stop_flag:
                            try:
                                adb.stop_screenrecord(serial)
                            except Exception:
                                pass
                            try:
                                proc.wait(timeout=20)
                            except subprocess.TimeoutExpired:
                                proc.kill()
                            break
                        time.sleep(0.35)
                    self._proc = None
                    out2 = ""
                    try:
                        if proc.stdout:
                            out2 = proc.stdout.read().decode("utf-8", "replace")
                    except Exception:
                        pass
                    out2 = (out2 or "").strip()
                    if out2:
                        errors.append(out2[:200])

            local = Path(target_dir) / f"{part}.{ext}"
            pulled = False
            pull_err = ""
            try:
                adb.pull(remote, str(local), timeout=900)
                pulled = local.exists() and local.stat().st_size > 0
                if local.exists() and not pulled:
                    pull_err = "设备端文件为 0 字节（screenrecord 未能真正启动）"
            except Exception as exc:
                pull_err = str(exc)
            if pulled:
                files.append(str(local))
                self._files = list(files)
                try:
                    adb.shell_on(serial, f"rm -f {remote}", timeout=20)
                except Exception:
                    pass
            else:
                # 拉取失败：保留设备端文件，供用户用 adb 手动取回
                errors.append(f"{remote} 拉取失败：{pull_err or '未知原因'}")

            if self._stop_flag:
                break
            if remaining > 0:
                remaining -= limit
                if remaining <= 0:
                    break
        return files, errors

    def _merge_parts(self, files, base, ext):
        """把一次录制产生的多个分段合并成一个文件。

        仅 MP4 支持（WebM 是 EBML 容器，结构不同，不做处理）。
        合并采用**无损重新封装**（remux）：不重新编码，画质无损、体积不增。

        返回 (最终文件列表, 说明文字, 错误信息列表)。
        """
        if len(files) < 2:
            return files, "", []
        if ext != "mp4":
            return files, "", [
                f"本次录制产生 {len(files)} 个分段；WebM 暂不支持自动合并，已保留全部分段"]

        try:
            import mp4merge
        except Exception as exc:
            return files, "", [f"合并模块加载失败，已保留全部分段：{exc}"]

        out_path = str(Path(files[0]).parent / f"{base}.mp4")
        try:
            ok, msg = mp4merge.merge_segments(files, out_path)
        except Exception as exc:
            return files, "", [f"合并失败，已保留全部分段：{exc}"]
        if not ok:
            return files, "", [f"合并失败，已保留全部分段：{msg}"]

        # 合并成功后删除中间分段，只留完整文件
        removed = 0
        for f in files:
            try:
                os.remove(f)
                removed += 1
            except OSError:
                pass
        note = f"{msg}；已清理 {removed} 个分段文件"
        return [out_path], note, []

    def _refresh_preview(self, manual=False):
        """抓一帧设备画面做预览。

        做法与截屏一致（exec-out screencap -p）。截屏本身就要 1~5 秒，
        所以这里按实测耗时自适应间隔：慢设备自动降频，避免拖慢录制。
        """
        if self._preview_busy or not getattr(self.main, "connected", False):
            return
        self._preview_busy = True
        t0 = time.time()

        def job():
            try:
                rc, out, _err = self.adb.run(
                    self.adb._s(["exec-out", "screencap", "-p"]), timeout=30, binary=True)
            except Exception:
                return b""
            return out if rc == 0 and out.startswith(b"\x89PNG") else b""

        def done(data):
            self._preview_busy = False
            cost = time.time() - t0
            if not data:
                self.lbl_preview.setText("预览获取失败（可点「刷新一帧」重试）")
                return
            pm = QPixmap()
            if pm.loadFromData(data):
                self.preview.setPixmap(pm.scaled(
                    max(320, self.preview.width() - 12),
                    max(200, self.preview.height() - 12),
                    Qt.KeepAspectRatio, Qt.SmoothTransformation))
            if cost > 3.0:
                self._preview_slow += 1
                self._preview_timer.setInterval(int(max(4000, cost * 1500)))
                self.lbl_preview.setText(
                    f"预览 {cost:.1f} 秒/帧 · 设备较慢，已自动降频")
            else:
                self._preview_slow = 0
                self._preview_timer.setInterval(2000)
                self.lbl_preview.setText(f"预览 {cost:.1f} 秒/帧 · 自动刷新中")

        self.worker(job, on_done=done,
                    on_fail=lambda e: (setattr(self, "_preview_busy", False),
                                       self.lbl_preview.setText(f"预览失败：{e}")))

    def open_output_file(self, row, _col=0):
        it = self.file_table.item(row, 0)
        path = it.data(Qt.UserRole) if it else ""
        if path and Path(path).exists():
            try:
                os.startfile(path)
            except Exception as exc:
                QMessageBox.warning(self, "打开失败", str(exc))
        else:
            QMessageBox.information(self, "文件不存在", "该文件已被移动或删除。")

    def cfg_remux_enabled(self):
        return bool(self.main.cfg["rec_remux"]) and self._engine == "scrcpy"

    def _faststart_remux(self, path: Path, on_done=None):
        """录制完成后用内置 ffmpeg 重封装（-c copy 流复制，秒级）。

        作用：moov 移到文件头（faststart），任何播放器/网盘预览即点即开；
        同时由 ffmpeg 严格校验容器，万一封装有瑕疵自动重写兜底。
        失败时保留原文件不动（原文件本身已可播放）。
        """
        if not path.exists() or path.stat().st_size < 1024:
            if on_done:
                on_done(False)
            return
        tmp = path.with_suffix(".fs.mp4")

        def job():
            import subprocess as sp
            ffmpeg = AdbClient.ffmpeg_path()
            if not ffmpeg:
                return -1
            r = sp.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
                        "-i", str(path), "-c", "copy",
                        "-movflags", "+faststart", str(tmp)],
                       capture_output=True, timeout=600)
            return r.returncode

        def done(rc):
            optimized = False
            if rc == 0 and tmp.exists() and tmp.stat().st_size > 1024:
                try:
                    os.replace(tmp, path)
                    optimized = True
                except OSError:
                    pass
            if not optimized:
                try:
                    tmp.unlink(missing_ok=True)
                except Exception:
                    pass
            if on_done:
                on_done(optimized)

        def fail(_error):
            try:
                tmp.unlink(missing_ok=True)
            except Exception:
                pass
            if on_done:
                on_done(False)

        self.worker(job, on_done=done, on_fail=fail)

    def _normalize_cfr(self, path):
        """后台把 VFR 时间表规整为 CFR，完成后刷新诊断文字。"""
        def job():
            ok, msg = normalize_mp4_cfr(path)
            return ok, msg, analyze_mp4_video(path)

        def done(res):
            ok, msg, info = res
            if ok:
                self.video_hint.setText(
                    f"已自动规整帧率：{msg}\n"
                    f"规整后 {info['seconds']} 秒 / {info['frames']} 帧 / {info['fps']} fps / "
                    f"最长 {info['max_gap']} 秒无新画面")
            else:
                self.video_hint.setText(self.video_hint.text() + f"\n（未规整：{msg}）")

        self.worker(job, on_done=done,
                    on_fail=lambda e: self.video_hint.setText(
                        self.video_hint.text() + f"\n（规整失败：{e}）"))

    def _update_video_hint(self, files):
        """录制完成后给出实测帧率与卡顿判断，并给出可执行的改进建议。"""
        mp4 = [f for f in files if str(f).lower().endswith(".mp4")]
        if not mp4:
            self.video_hint.setText("—")
            self.video_hint.setToolTip("")
            return
        info = analyze_mp4_video(mp4[0])
        if not info:
            self.video_hint.setText("未能解析视频帧信息。")
            self.video_hint.setToolTip("")
            return
        text = (f"实测 {info['seconds']} 秒 / {info['frames']} 帧，"
                f"平均 {info['fps']} fps，最长 {info['max_gap']} 秒无新画面")
        is_scrcpy_file = self._engine == "scrcpy"
        if is_scrcpy_file:
            # scrcpy 引擎：平滑补帧后 max_gap 应≈恒定；帧率低说明编码器持续欠载
            if info["fps"] < 12:
                text += ("\n判定：编码器持续欠载（帧率过低）。建议选「长边 800（弱设备流畅推荐）」"
                         "分辨率，或关闭「录制时自动刷新预览」后重录。")
            elif info["max_gap"] > 0.5:
                text += ("\n判定：仍有明显空洞。建议降低分辨率（长边 ≤800）或降低码率后重录。")
            elif info["fps"] < 20:
                text += ("\n判定：可用。帧率中等，画面变化剧烈时有轻微跳感，"
                         "追求更顺滑可改用「长边 800」分辨率。")
            else:
                text += "\n判定：帧率正常且时间轴恒定，可流畅播放。"
        else:
            if info["max_gap"] > 1.0 or info["fps"] < 15:
                text += ("\n判定：明显掉帧。弱设备建议改用 scrcpy 引擎（本工具默认），"
                         "并把分辨率调到「长边 800（弱设备流畅推荐）」；"
                         "同时避免录制时截屏 / 刷应用列表。")
            elif info["fps"] < 27:
                text += ("\n判定：帧率偏低。画面变化快时会显得不连贯；"
                         "建议改用 scrcpy 引擎获得更稳的帧率。")
            else:
                text += "\n判定：帧率正常。"
        self.video_hint.setText(text)
        self.video_hint.setToolTip(text)

    def _tick(self):
        elapsed = int(time.time() - self._start_ts)
        self.metric_elapsed.set_value(self._hms(elapsed))
        if self._duration > 0:
            left = max(0, self._duration - elapsed)
            self.metric_left.set_value(self._hms(left))
            self.progress.setValue(min(100, int(elapsed * 100 / self._duration)))
            # scrcpy 引擎由录制线程按启动完成后的 end 精确停止；此处不置 _stop_flag，
            # 否则启动慢时会在 rec.start() 期间就把任务掐掉（见 _launch_scrcpy 注释）
            if left <= 0 and getattr(self, "_engine", "") != "scrcpy":
                self.state_lbl.setText("录制时长已到，正在停止…")
                self._stop_flag = True
                self.btn_stop.setEnabled(False)
        else:
            self.metric_left.set_value("手动停止")
        total = 0
        for p in self._files:
            try:
                total += os.path.getsize(p)
            except OSError:
                pass
        val, unit = self._fmt_size(total)
        self.metric_size.set_value(val, unit)

    def _set_audio_notice(self, text, level):
        """音频提示条：配色走 QSS #AudioNotice[level=...]，深浅色自动切换。"""
        self.audio_notice.setText(text)
        self.audio_notice.setProperty("level", level)
        st = self.audio_notice.style()
        st.unpolish(self.audio_notice)
        st.polish(self.audio_notice)

    def _update_audio_notice(self, enabled):
        if not hasattr(self, "audio_notice"):
            return
        if enabled and self.engine_combo.currentData() != "scrcpy":
            self._set_audio_notice(
                "当前选择 screenrecord；该引擎不支持内部音频，本次仍会是静音录像。", "warn")
            return
        if enabled:
            self._set_audio_notice(
                "已开启内部声音采集。若设备或 ROM 限制捕获，结果会提示并保留无声视频。", "ok")
        else:
            self._set_audio_notice(
                "当前为静音录像。要录到设备播放的声音，请勾选此项并使用 scrcpy 引擎。", "warn")

    def refresh_output_history(self):
        """Show every completed recording in the current output directory."""
        try:
            folder = Path(self._rec_dir())
            files = sorted(
                (p for p in folder.iterdir() if p.is_file()
                 and p.suffix.lower() in {".mp4", ".mkv", ".webm", ".mov"}),
                key=lambda p: p.stat().st_mtime, reverse=True)
        except (OSError, TypeError):
            files = []
        table = self.file_table
        table.setRowCount(len(files))
        for row, path in enumerate(files):
            try:
                size = path.stat().st_size
            except OSError:
                size = 0
            items = (QTableWidgetItem(path.name),
                     QTableWidgetItem(human_size(size)),
                     QTableWidgetItem(str(path.parent)))
            items[0].setToolTip(str(path))
            items[1].setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            items[2].setToolTip(str(path))
            for col, item in enumerate(items):
                item.setData(Qt.UserRole, str(path))
                table.setItem(row, col, item)

    def stop_recording(self):
        if self._proc is None:
            return
        self._stop_flag = True
        self.state_lbl.setText("正在停止录制…")
        self.btn_stop.setEnabled(False)

    def _finish(self, files, errors=None):
        if self._timer:
            self._timer.stop()
        try:
            self._preview_timer.stop()
        except Exception:
            pass
        self._proc = None
        # 每日定时需保持待命状态，保证次日仍能自动触发
        if self.schedule_combo.currentData() != "daily":
            self._armed = False
        self.btn_stop.setEnabled(False)
        self.progress.setVisible(False)
        total = 0
        for i, f in enumerate(files):
            try:
                size = os.path.getsize(f)
            except OSError:
                size = 0
            total += size
            it0 = QTableWidgetItem(Path(f).name)
            it0.setToolTip(f)
            it1 = QTableWidgetItem(human_size(size))
            it1.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            it2 = QTableWidgetItem(str(Path(f).parent))
            it2.setToolTip(f)
            for col, it in ((0, it0), (1, it1), (2, it2)):
                it.setData(Qt.UserRole, f)
                self.file_table.setItem(i, col, it)
        self.refresh_output_history()
        self._update_video_hint(files)
        if self.chk_cfr.isChecked() and self._engine != "scrcpy":
            # scrcpy 引擎产物已经过平滑补帧（空洞填充+恒定帧率），
            # 且录制后还会做 ffmpeg faststart 重封装——不再做文件级 CFR 规整
            mp4 = [f for f in files if str(f).lower().endswith(".mp4")]
            if mp4:
                # 含音频轨的文件（scrcpy 引擎）不能规整 CFR——会破坏音画同步
                has_audio = False
                try:
                    fsize = os.path.getsize(mp4[0])
                    with open(mp4[0], "rb") as fh:
                        fh.seek(max(0, fsize - 2 * 1024 * 1024))
                        has_audio = b"mp4a" in fh.read()
                except OSError:
                    pass
                if has_audio:
                    self.main.banner.show_msg(
                        "该文件含音频轨，已跳过 CFR 规整（规整会破坏音画同步）", "info", 8000)
                else:
                    self._normalize_cfr(mp4[0])
        val, unit = self._fmt_size(total)
        self.metric_size.set_value(val, unit)
        errors = [e for e in (errors or []) if e]
        mp4s = [f for f in files if str(f).lower().endswith(".mp4")]
        if self.cfg_remux_enabled() and mp4s:
            self.file_table.setEnabled(False)
            self.state_lbl.setText("录制已停止，正在整理并校验文件…")
            remux_failures = []

            def remux_next(index=0):
                if index >= len(mp4s):
                    self.file_table.setEnabled(True)
                    self._update_file_table_sizes(files)
                    self._update_video_hint(files)
                    final_errors = list(errors)
                    if remux_failures:
                        final_errors.append(
                            f"{len(remux_failures)} 个文件未完成快速打开优化，已保留原始录像")
                    self._report_finished(files, final_errors)
                    return
                self._faststart_remux(
                    Path(mp4s[index]),
                    on_done=lambda ok: (remux_failures.append(mp4s[index]) if not ok else None,
                                        remux_next(index + 1)))

            remux_next()
            return
        self._report_finished(files, errors)

    def _update_file_table_sizes(self, files):
        self.refresh_output_history()
        total = 0
        for path in files:
            try:
                total += os.path.getsize(path)
            except OSError:
                pass
        val, unit = self._fmt_size(total)
        self.metric_size.set_value(val, unit)

    def _report_finished(self, files, errors):
        self.btn_start.setEnabled(True)
        self.file_table.setEnabled(True)
        total = 0
        for path in files:
            try:
                total += os.path.getsize(path)
            except OSError:
                pass
        val, unit = self._fmt_size(total)
        self.metric_size.set_value(val, unit)
        # 合并成功说明不是警告，单独提示
        merge_notes = [e for e in errors if e.startswith("已合并")]
        warns = [e for e in errors if not e.startswith("已合并")]
        if files:
            self.state_lbl.setText(
                f"录制完成：{len(files)} 个文件，共 {val} {unit}，"
                f"已保存到 {self._rec_dir()}")
            self.main.banner.show_msg(
                f"录制完成，{len(files)} 个文件已保存到 {self._rec_dir()}", "ok", 8000)
            for note in merge_notes:
                self.main.banner.show_msg(f"分段已合并：{note}", "ok", 9000)
            if warns:
                self.main.banner.show_msg(
                    f"录制完成，但有 {len(warns)} 条警告：{warns[0][:120]}", "info", 9000)
        else:
            reason = warns[0] if warns else ""
            if "INVALID_LAYER_STACK" in " ".join(warns):
                reason = (reason + "（屏幕显示层不可用，请确认设备已解锁且屏幕点亮）").strip()
            self.state_lbl.setText(
                f"录制结束（未生成文件）{'：' + reason if reason else ''}")
            detail = "；".join(warns[:3])
            self.main.banner.show_msg(
                f"录制结束，未生成文件。{detail}" if detail else "录制结束，未生成文件",
                "err", 10000)

    def stop_any(self):
        """关闭窗口时中止仍在进行的录制。"""
        if self._proc is not None:
            self._stop_flag = True
            try:
                self.adb.stop_screenrecord(self.main.serial)
            except Exception:
                pass


# ---------------------------------------------------------------- 应用分析规则

# 不可卸载：系统关键组件（命中即判定，关键词需足够精确以免误伤）
APP_FORBID = (
    (("launcher",), "系统桌面 / 应用入口"),
    (("inputmethod", "inputmethodservices", "keyboard", "latinime"), "系统输入法"),
    (("permissioncontroller", "packageinstaller", "certinstaller"), "权限控制 / 安装器"),
    (("systemui",), "系统界面框架"),
    (("dialer", "com.android.mms", "com.android.phone", "incall",
      "com.android.telecom"), "通话 / 短信 / 拨号服务"),
    (("bluetooth",), "系统蓝牙服务"),
    (("com.android.settings",), "系统设置"),
    (("providers.",), "系统内容提供程序"),
    (("autofill", "accessibility"), "系统辅助服务"),
)

# 厂商预装组件：卸载可能影响系统功能
APP_VENDOR = (
    "com.samsung", "com.huawei", "com.honor", "com.xiaomi", "com.miui",
    "com.coloros", "com.oppo", "com.vivo", "com.meizu", "com.realme",
    "com.oneplus", "com.hisense", "com.tcl", "com.zte", "com.lenovo",
    "com.lg", "com.motorola", "com.oplus", "com.smartisan", "com.meizu",
)

# 常见应用归类（具体在前，避免被宽泛前缀覆盖）
APP_KNOWN = (
    (("com.tencent.mm",), "微信（社交通讯）"),
    (("com.tencent.mobileqq",), "QQ（社交通讯）"),
    (("com.tencent",), "腾讯系应用（游戏 / 社交 / 影音）"),
    (("com.alibaba",), "阿里系应用（电商 / 办公）"),
    (("com.baidu",), "百度系应用（搜索 / 地图）"),
    (("com.netease",), "网易系应用（游戏 / 音乐）"),
    (("com.sina",), "新浪系应用（微博 / 体育）"),
    (("com.autonavi", "amap"), "高德地图（导航）"),
    (("com.xunlei",), "迅雷（下载）"),
    (("com.zhihu",), "知乎（内容社区）"),
    (("camera",), "相机应用"),
    (("gallery", "photos", "album"), "相册 / 图库"),
    (("music", "player"), "音乐 / 播放器"),
    (("browser", "chrome", "firefox", "webview"), "浏览器 / WebView"),
    (("com.google.android.gms", "com.google.android.gsf"), "Google 移动服务（GMS）"),
    (("com.google.android",), "Google 应用服务"),
    (("com.android.vending",), "Google Play 商店"),
    (("com.android.email", "com.android.exchange"), "系统邮件客户端"),
)

# 卸载建议档位 → (文案, 前景色, 背景色)
UNINSTALL_STYLE = {
    "forbid": ("不可卸载", "#B91C1C", "#FEE2E2"),
    "caution": ("谨慎卸载", "#B45309", "#FEF3C7"),
    "safe": ("可安全卸载", "#15803D", "#DCFCE7"),
}

# 卸载建议排序权重：数值越小越靠前（点表头升序即可把「可安全卸载」顶到最前）
UNINSTALL_SORT_KEY = {"safe": 0, "caution": 1, "forbid": 2}


def analyze_package(pkg: str, is_system: bool) -> tuple:
    """根据包名推断应用用途与卸载建议。

    返回 (用途说明, 卸载建议文案, 档位)；档位取 forbid / caution / safe。
    规则保守：命中不了的一律按「未知用途」处理，不臆断。
    """
    low = (pkg or "").lower()
    for keys, desc in APP_FORBID:
        if any(k in low for k in keys):
            return desc, *UNINSTALL_STYLE["forbid"][:1], "forbid"
    if low == "android":
        return "Android 核心框架", *UNINSTALL_STYLE["forbid"][:1], "forbid"
    for v in APP_VENDOR:
        if low.startswith(v):
            return "厂商预装组件", *UNINSTALL_STYLE["caution"][:1], "caution"
    for keys, desc in APP_KNOWN:
        if any(k in low for k in keys):
            level = "caution" if is_system else "safe"
            return desc, *UNINSTALL_STYLE[level][:1], level
    if is_system:
        return "系统预装应用（用途未标注）", *UNINSTALL_STYLE["caution"][:1], "caution"
    return "第三方应用（用途未标注）", *UNINSTALL_STYLE["safe"][:1], "safe"


# ---------------------------------------------------------------- 应用管理页

class SortableItem(QTableWidgetItem):
    """带自定义排序键的表格单元格。

    QTableWidget 的表头排序最终调用的是单元格自身的 operator<，
    因此自定义排序必须落在 item 上（覆写 QTableWidget.lessThan 不生效）。
    sort_key 为 None 时退回按文本比较。
    """

    def __init__(self, text: str, sort_key=None):
        super().__init__(text)
        self.sort_key = sort_key

    def __lt__(self, other):
        if (self.sort_key is not None and isinstance(other, SortableItem)
                and other.sort_key is not None):
            return self.sort_key < other.sort_key
        return self.text() < other.text()


class InstallConflictDialog(QDialog):
    """APK 安装冲突诊断：展示原因、建议与原始错误，可选择卸载后重试。"""

    def __init__(self, parent, apk: str, diag: dict):
        super().__init__(parent)
        self.setWindowTitle("安装冲突诊断")
        self.setMinimumWidth(560)
        self.pkg = diag.get("pkg", "")
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 16)
        root.setSpacing(10)

        title = QLabel(f"<b style='font-size:15px'>{diag.get('title', '安装失败')}</b>")
        root.addWidget(title)
        root.addWidget(QLabel(f"安装包：{Path(apk).name}"))
        detail = QLabel(diag.get("detail", ""))
        detail.setWordWrap(True)
        root.addWidget(detail)
        hint = QLabel(f"建议：{diag.get('hint', '')}")
        hint.setWordWrap(True)
        hint.setObjectName("Hint")
        root.addWidget(hint)

        if self.pkg:
            pkg_row = QHBoxLayout()
            pkg_row.addWidget(QLabel("冲突包名："))
            pkg_lbl = QLabel(self.pkg)
            pkg_lbl.setTextInteractionFlags(Qt.TextSelectableByMouse)
            pkg_lbl.setObjectName("InfoValue")
            pkg_row.addWidget(pkg_lbl, 1)
            root.addLayout(pkg_row)
        else:
            warn = QLabel("未能从错误中自动识别冲突包名，请在「应用管理」列表中手动卸载旧版本后重试。")
            warn.setWordWrap(True)
            warn.setObjectName("Hint")
            root.addWidget(warn)

        raw = QTextEdit()
        raw.setReadOnly(True)
        raw.setObjectName("LogBox")
        raw.setMaximumHeight(120)
        raw.setPlainText(diag.get("raw", ""))
        root.addWidget(raw)

        btns = QHBoxLayout()
        btns.addStretch(1)
        cancel = QPushButton("取消")
        cancel.setObjectName("GhostButton")
        cancel.clicked.connect(self.reject)
        btns.addWidget(cancel)
        self.retry_btn = QPushButton("卸载冲突应用并重试")
        self.retry_btn.setObjectName("DangerButton")
        self.retry_btn.setEnabled(bool(self.pkg))
        self.retry_btn.clicked.connect(self.accept)
        btns.addWidget(self.retry_btn)
        root.addLayout(btns)


class AppPage(BasePage):
    # 应用名称解析是逐包读设备的慢操作，放在后台线程，解析完一个回填一个
    label_signal = Signal(str, str)      # 包名, 名称
    label_done = Signal(int, int)        # 已解析, 总数

    def __init__(self, main):
        super().__init__(main)
        self._labels = self._load_label_cache()
        self._name_items = {}            # 包名 -> 名称单元格
        self._state_items = {}           # 包名 -> 状态单元格
        self._label_job_running = False
        self.label_signal.connect(self._apply_label)
        self.label_done.connect(self._labels_finished)
        root = add_page_header(self, "应用管理", "App Manager")
        hdr = self._page_header
        b2 = QPushButton("批量安装（选择目录）")
        b2.setObjectName("GhostButton")
        b2.setToolTip("选择一个目录，批量安装其中全部 .apk 文件")
        b2.clicked.connect(self.install_batch)
        hdr.add_action(b2)
        b1 = QPushButton("选择 APK 并安装")
        b1.setObjectName("PrimaryButton")
        b1.setToolTip(
            "默认直接 adb install；失败时（Android 10+ 禁止从 /sdcard 安装、签名冲突等）\n"
            "自动改为先推送到设备临时目录再 pm install。")
        b1.clicked.connect(self.install_single)
        hdr.add_action(b1)
        self.push_dir = QLineEdit(self.main.cfg["push_dir"], self)
        self.push_dir.setObjectName("FieldInput")
        self.push_dir.setVisible(False)

        # ---- 安装日志：默认折叠成一行，安装时自动展开 ----
        self.log_box = CollapsibleSection("安装日志")
        self.install_log = QTextEdit()
        self.install_log.setReadOnly(True)
        self.install_log.setFixedHeight(92)
        self.install_log.setObjectName("LogBox")
        self.log_box.add(self.install_log)
        root.addWidget(self.log_box)

        # ---- 已安装应用 ----
        list_card = Card("已安装应用")
        # 刷新入口与标题同一行：列表是高频操作区，按钮不必再占一整行
        self.btn_refresh = QPushButton("刷新已安装列表")
        self.btn_refresh.setObjectName("GhostButton")
        self.btn_refresh.clicked.connect(self.refresh_list)
        list_card.add_title_widget(self.btn_refresh)
        self.lbl_summary = QLabel("未加载")
        self.lbl_summary.setObjectName("Hint")
        list_card.add_title_widget(self.lbl_summary)

        tools_row = QHBoxLayout()
        tools_row.setSpacing(8)
        self.app_search = QLineEdit()
        self.app_search.setObjectName("FieldInput")
        self.app_search.setPlaceholderText("搜索应用名称或包名…")
        self.app_search.setClearButtonEnabled(True)
        self.app_search.textChanged.connect(self._filter_apps)
        tools_row.addWidget(self.app_search, 1)
        self.select_all_apps = QCheckBox("全选当前结果")
        self.select_all_apps.setTristate(True)
        self.select_all_apps.toggled.connect(self._toggle_all_apps)
        tools_row.addWidget(self.select_all_apps)
        list_card.add_layout(tools_row)

        fg_row = QHBoxLayout()
        fg_row.setSpacing(8)
        self.lbl_foreground = QLabel("当前前台应用：未读取")
        self.lbl_foreground.setObjectName("Hint")
        self.lbl_foreground.setTextInteractionFlags(Qt.TextSelectableByMouse)
        fg_row.addWidget(self.lbl_foreground, 1)
        btn_fg = QPushButton("刷新前台应用")
        btn_fg.setObjectName("GhostButton")
        btn_fg.clicked.connect(self.refresh_foreground_app)
        fg_row.addWidget(btn_fg)
        list_card.add_layout(fg_row)

        self.pkg_table = QTableWidget(0, 7)
        self.pkg_table.setHorizontalHeaderLabels(
            ["", "包名", "应用名称", "状态", "APK 路径", "用途分析", "卸载建议"])
        self.pkg_table.setToolTip(
            "「应用名称」取自各应用安装包内的界面名称（首次刷新需逐个解析，之后走本地缓存）；\n"
            "「状态」按当前进程与前台 Activity 判定：前台（正在前台显示）/ 后台（进程驻留）/ 未运行。\n"
            "「用途分析」与「卸载建议」依据包名规则推断，仅供参考：\n"
            "标红为系统关键组件不可卸载，标黄为卸载可能影响系统功能，标绿为通常可安全卸载；\n"
            "实际以设备厂商策略为准。")
        hh = self.pkg_table.horizontalHeader()
        hh.setMinimumSectionSize(56)
        hh.setStretchLastSection(False)
        for col in (1, 2, 3, 5, 6):
            hh.setSectionResizeMode(col, QHeaderView.Interactive)
        hh.setSectionResizeMode(4, QHeaderView.Stretch)
        hh.setSectionResizeMode(0, QHeaderView.Fixed)
        self.pkg_table.setColumnWidth(0, 36)
        self.pkg_table.verticalHeader().setDefaultSectionSize(32)
        self.pkg_table.verticalHeader().setVisible(False)
        # 关闭「选中单元格时整列表头高亮」，否则状态列会被误看成选中态
        self.pkg_table.horizontalHeader().setHighlightSections(False)
        self.pkg_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.pkg_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.pkg_table.itemChanged.connect(self._update_select_all_state)
        # 点击表头即可排序；「卸载建议」列按档位排（可安全卸载 → 谨慎 → 不可卸载）
        self.pkg_table.setSortingEnabled(True)
        self.pkg_table.horizontalHeader().setSectionsClickable(True)
        list_card.add(self.pkg_table, 1)

        self.empty = EmptyState(
            "尚未加载应用列表",
            "连接设备后会自动读取已安装应用；也可点右上角「刷新已安装列表」。",
            self.refresh_list, "立即刷新")
        list_card.add(self.empty, 1)

        arow = QHBoxLayout()
        arow.setSpacing(6)
        for text, fn in (("启动应用", self.launch_app), ("强制停止", self.stop_app),
                         ("提取 APK", self.extract_apk), ("清除数据", self.clear_app_data),
                         ("卸载所选", self.uninstall_selected_apps),
                         ("广告清理", self.open_ad_clean)):
            b = QPushButton(text)
            b.setObjectName("GhostButton")
            b.clicked.connect(fn)
            arow.addWidget(b)
        arow.addStretch(1)
        list_card.add_layout(arow)
        root.addWidget(list_card, 1)
        self._update_empty()

    def _update_empty(self):
        """无数据 / 搜索无结果时显示空状态，避免大片空表格。"""
        table = self.pkg_table
        rows = table.rowCount()
        visible = sum(1 for r in range(rows) if not table.isRowHidden(r))
        if rows == 0:
            self.empty.set_text(
                "尚未加载应用列表",
                "连接设备后会自动读取已安装应用；也可点右上角「刷新已安装列表」。")
            self.empty.setVisible(True)
            table.setVisible(False)
        elif visible == 0:
            self.empty.set_text("没有匹配的应用", "换个关键词试试，或清空搜索框查看全部应用。")
            self.empty.setVisible(True)
            table.setVisible(False)
        else:
            self.empty.setVisible(False)
            if not table.isVisible():
                table.setVisible(True)
                QTimer.singleShot(0, self._fit_columns)

    def open_ad_clean(self):
        if not self.require_device():
            return
        AdCleanDialog(self.main).exec()

    def showEvent(self, e):
        super().showEvent(e)
        # 首次显示时才拿得到真实视口宽度，据此再压一次列宽
        if self.pkg_table.rowCount():
            QTimer.singleShot(0, self._fit_columns)
        # 进入页面即自动加载已安装列表（无需再点刷新）
        if getattr(self.main, "connected", False) and not getattr(self, "_loading", False):
            QTimer.singleShot(120, self.refresh_list)

    # --- 工具 ---
    def log(self, text):
        self.install_log.append(f"[{datetime.datetime.now():%H:%M:%S}] {text}")
        if not self.log_box.btn.isChecked():
            self.log_box.set_expanded(True)

    def install_single(self):
        if not self.require_device():
            return
        f, _ = QFileDialog.getOpenFileName(self, "选择 APK", "", "APK 文件 (*.apk)")
        if f:
            self.do_install([f])

    def install_batch(self):
        if not self.require_device():
            return
        d = QFileDialog.getExistingDirectory(self, "选择包含 APK 的目录")
        if not d:
            return
        apks = sorted(str(p) for p in Path(d).rglob("*.apk"))
        if not apks:
            self.log(f"目录内未找到 APK：{d}")
            QMessageBox.information(self, "无文件", "所选目录内没有 .apk 文件。")
            return
        self.do_install(apks)

    def do_install(self, apks):
        self.main.set_busy(True, "安装中…")
        self.log(f"开始安装 {len(apks)} 个 APK …")

        def job():
            results = []
            for apk in apks:
                rc, out, err = self.adb.install(apk, extra=["-r", "-g"])
                text = (out + err).strip().replace("\r\n", " | ")
                if rc != 0:
                    # 回退：push 到设备临时目录再 pm install（规避 Android 10+ 的 /sdcard 限制）
                    try:
                        remote = f"/data/local/tmp/{Path(apk).name}"
                        self.adb.shell("mkdir -p /data/local/tmp")
                        prc, pout, perr = self.adb.push(apk, remote, timeout=600)
                        if prc == 0:
                            rcp, outp, errp = self.adb.pm_install(remote, extra=["-r"])
                            ptext = (outp + errp).strip()
                            if rcp == 0 and "Success" in ptext:
                                results.append((apk, True, "推送安装成功：" + ptext[:160]))
                                continue
                            text = text + " ｜ 回退 pm install：" + ptext[:160]
                        else:
                            text = text + " ｜ 推送失败：" + (perr or pout).strip()[:120]
                    except Exception as exc:
                        text = text + f" ｜ 回退异常：{exc}"
                results.append((apk, rc == 0, text))
            return results

        def done(results):
            self.main.set_busy(False)
            failed = []
            for apk, ok, text in results:
                self.log(f"{'成功' if ok else '失败'}：{Path(apk).name} — {text[:160]}")
                if ok:
                    self.main.banner.show_msg(f"安装成功：{Path(apk).name}", "ok", 5000)
                else:
                    failed.append((apk, text))
                    err = explain_adb_error(text)
                    self.log(f"诊断：{err['title']} — {err['hint']}")
            self.refresh_list()
            # 优先处理第一个可识别的安装冲突
            for apk, text in failed:
                if diagnose_install_failure(text):
                    QTimer.singleShot(0, lambda a=apk, t=text: self._offer_conflict_retry(a, t))
                    break
            if failed and not any(diagnose_install_failure(t) for _, t in failed):
                self.main.banner.show_msg(
                    f"{len(failed)} 个 APK 安装失败，详见安装日志。", "err", 7000)

        self.worker(job, on_done=done, on_fail=lambda e: self.log(f"异常：{e}"))

    def _offer_conflict_retry(self, apk: str, text: str):
        """弹出冲突诊断；用户确认后卸载冲突包并重试安装。"""
        diag = diagnose_install_failure(text)
        if not diag:
            return
        dlg = InstallConflictDialog(self, apk, diag)
        if dlg.exec() != QDialog.Accepted or not dlg.pkg:
            return
        pkg = dlg.pkg
        if QMessageBox.warning(
                self, "确认卸载并重试",
                f"将卸载 {pkg} 并重新安装：\n{Path(apk).name}\n\n"
                "卸载会删除该应用的本地数据，且不可恢复。确定继续？",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        self.main.set_busy(True, "卸载并重试…")
        self.log(f"卸载冲突应用 {pkg} 后重试安装 …")

        def job():
            out = self.adb.shell(f"pm uninstall {pkg}")
            rc, out2, err2 = self.adb.install(apk, extra=["-r", "-g"])
            return (out or "").strip(), rc, (out2 + err2).strip()

        def done(res):
            uninstall_msg, rc, install_msg = res
            self.main.set_busy(False)
            self.log(f"卸载结果：{uninstall_msg[:120]}")
            self.log(f"重试安装：{install_msg[:160]}")
            ok = rc == 0 and "Success" in install_msg
            self.main.banner.show_msg(
                f"重试安装成功：{Path(apk).name}" if ok else f"重试仍失败：{install_msg[:120]}",
                "ok" if ok else "err", 8000)
            self.refresh_list()

        self.worker(job, on_done=done,
                    on_fail=lambda e: (self.main.set_busy(False),
                                       self.log(f"重试异常：{e}")))

    def push_install(self):
        if not self.require_device():
            return
        apk, _ = QFileDialog.getOpenFileName(self, "选择 APK", "", "APK 文件 (*.apk)")
        if not apk:
            return
        remote_dir = self.push_dir.text().strip() or "/data/local/tmp"
        self.main.cfg["push_dir"] = remote_dir
        self.main.set_busy(True, "推送安装中…")
        self.log(f"推送安装：{apk} → {remote_dir}")

        def job():
            adb = self.adb
            mkdir = adb.shell(f"mkdir -p {remote_dir}")
            remote_apk = f"{remote_dir}/{Path(apk).name}"
            rc, out, err = adb.push(apk, remote_apk, timeout=600)
            if rc != 0:
                raise AdbError(f"推送失败：{(err or out).strip()[:200]}")
            rcp, outp, errp = adb.pm_install(remote_apk, extra=["-r"])
            text = (outp + errp).strip()
            ok = rcp == 0 and ("Success" in text or "success" in text)
            if not ok:
                # 回退：标准 adb install
                rc2, out2, err2 = adb.install(apk, extra=["-r", "-g"])
                text2 = (out2 + err2).strip()
                ok2 = rc2 == 0 and "Success" in text2
                return (ok2, f"pm install 失败已回退 adb install：{text2[:200]}")
            return (ok, f"pm install 成功：{text[:200]}")

        def done(res):
            self.main.set_busy(False)
            ok, text = res
            self.log(("成功：" if ok else "失败：") + text)
            self.main.banner.show_msg(
                ("推送安装成功" if ok else "推送安装失败") + f"　{text}",
                "ok" if ok else "err", 8000)
            self.refresh_list()
            if not ok and diagnose_install_failure(text):
                QTimer.singleShot(0, lambda: self._offer_conflict_retry(apk, text))

        self.worker(job, on_done=done, on_fail=lambda e: self._pfail(e))

    def _pfail(self, e):
        self.main.set_busy(False)
        self.log(f"失败：{e}")
        self.main.banner.show_msg(f"失败：{e}", "err", 8000)

    # --- 已安装应用 ---
    def _cache_path(self):
        try:
            return Path(self.main.cfg.path).parent / "app_labels.json"
        except Exception:
            return app_dir() / "app_labels.json"

    def _load_label_cache(self):
        try:
            raw = json.loads(self._cache_path().read_text(encoding="utf-8"))
            return raw if isinstance(raw, dict) else {}
        except Exception:
            return {}

    def _save_label_cache(self):
        try:
            self._cache_path().write_text(
                json.dumps(self._labels, ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass

    def _running_snapshot(self):
        """(前台包名, 进程名集合)：两次 shell 调用覆盖全部应用的状态判定。"""
        fg = ""
        try:
            act = self.adb.shell("dumpsys activity activities")
            for line in act.splitlines():
                if ("ResumedActivity" in line or "mCurrentFocus" in line
                        or "topResumedActivity" in line):
                    m = re.search(r"([A-Za-z][\w.]*)/[\w.$]+", line)
                    if m:
                        fg = m.group(1)
        except Exception:
            pass
        names = set()
        try:
            for line in self.adb.shell("ps").splitlines()[1:]:
                parts = line.split()
                if len(parts) >= 2:
                    names.add(parts[-1])
        except Exception:
            pass
        return fg, names

    @staticmethod
    def _state_of(pkg, fg, names):
        """状态文案与排序键：前台可见 0 / 后台驻留 1 / 未运行 2。

        列宽有限，文案取「前台 / 后台 / 未运行」；完整说明放在 tooltip 里。
        """
        if pkg and pkg == fg:
            return "前台", 0
        if pkg in names or any(n.startswith(pkg + ":") for n in names):
            return "后台", 1
        return "未运行", 2

    @staticmethod
    def _state_tip(state):
        return {
            "前台": "运行中·前台可见（当前获得焦点的界面）",
            "后台": "运行中·后台驻留（进程存在但不在前台）",
            "未运行": "未运行（当前没有该应用的进程）",
        }.get(state, state)

    @staticmethod
    def _paint_state(it, state):
        palette = {
            "前台": ("#15803D", "#DCFCE7"),
            "后台": ("#1D4ED8", "#E0EAFE"),
            "未运行": ("#94A3B8", ""),
        }
        fg, bg = palette.get(state, ("#94A3B8", ""))
        it.setForeground(QColor(fg))
        if bg:
            it.setBackground(QColor(bg))
        it.setTextAlignment(Qt.AlignCenter)

    @staticmethod
    def _fallback_name(pkg, path):
        """拿不到安装包内名称时的兜底：APK 文件名主体，再退到包名末段。"""
        stem = apk_stem(path) if path else ""
        return stem or (pkg.rsplit(".", 1)[-1] if pkg else "")

    def refresh_list(self):
        if not self.require_device():
            return
        self.btn_refresh.setEnabled(False)
        self.lbl_summary.setText("正在读取应用列表…")

        def job():
            out = self.adb.shell("pm list packages -f")
            fg, names = self._running_snapshot()
            rows = []
            for line in out.splitlines():
                line = line.strip()
                if not line.startswith("package:"):
                    continue
                body = line[len("package:"):]
                # 路径中可能含 "="（如 /data/app/xxx==/），包名在最后一个 "=" 之后
                if "=" in body:
                    path, pkg = body.rsplit("=", 1)
                else:
                    path, pkg = "", body
                pkg = pkg.strip()
                path = path.strip()
                is_system = "system" in path
                kind = "系统" if is_system else "用户"
                usage, advice, level = analyze_package(pkg, is_system)
                state, skey = self._state_of(pkg, fg, names)
                rows.append((pkg, path, kind, usage, advice, level, state, skey))
            return rows

        def done(rows):
            self.btn_refresh.setEnabled(True)
            table = self.pkg_table
            table.setSortingEnabled(False)
            table.setRowCount(len(rows))
            self._name_items, self._state_items = {}, {}
            pending = []
            for i, (pkg, path, kind, usage, advice, level, state, skey) in \
                    enumerate(rows):
                check = QTableWidgetItem()
                check.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable | Qt.ItemIsSelectable)
                check.setCheckState(Qt.Unchecked)
                check.setData(Qt.UserRole, (pkg, level, kind))
                table.setItem(i, 0, check)
                it_pkg = SortableItem(pkg)
                it_pkg.setToolTip(pkg)
                table.setItem(i, 1, it_pkg)

                key = f"{pkg}|{path}"
                name = self._labels.get(key) or self._fallback_name(pkg, path)
                it_name = SortableItem(name)
                it_name.setToolTip(name)
                table.setItem(i, 2, it_name)
                self._name_items[pkg] = it_name
                if key not in self._labels:
                    pending.append((pkg, path))

                it_state = SortableItem(state, skey)
                it_state.setToolTip(self._state_tip(state))
                self._paint_state(it_state, state)
                table.setItem(i, 3, it_state)
                self._state_items[pkg] = it_state

                it_path = QTableWidgetItem(path)
                it_path.setToolTip(path)
                table.setItem(i, 4, it_path)

                it_usage = QTableWidgetItem(usage)
                it_usage.setToolTip(usage)
                table.setItem(i, 5, it_usage)
                if level == "forbid":
                    it_usage.setForeground(QColor("#9CA3AF"))

                # 卸载建议：带排序键，点表头升序即「可安全卸载 → 谨慎 → 不可卸载」
                fg, bg = UNINSTALL_STYLE[level][1], UNINSTALL_STYLE[level][2]
                it_adv = SortableItem(advice, UNINSTALL_SORT_KEY.get(level, 3))
                it_adv.setToolTip(f"卸载建议：{advice}（依据包名规则推断，仅供参考）")
                it_adv.setForeground(QColor(fg))
                it_adv.setBackground(QColor(bg))
                it_adv.setTextAlignment(Qt.AlignCenter)
                table.setItem(i, 6, it_adv)
            self._fit_columns()
            table.setSortingEnabled(True)
            self.select_all_apps.setChecked(False)
            self._filter_apps(self.app_search.text())
            running = sum(1 for r in rows if r[6] != "未运行")
            self.lbl_summary.setText(
                f"共 {len(rows)} 个应用 · 运行中 {running} 个"
                + (f" · 名称解析中 0/{len(pending)}" if pending else ""))
            if pending:
                self._start_label_job(pending)
            else:
                self._label_job_running = False

        self.worker(job, on_done=done,
                    on_fail=lambda e: (self.btn_refresh.setEnabled(True),
                                       self.lbl_summary.setText("读取失败"),
                                       self.main.banner.show_msg(
                                           f"读取应用列表失败：{e}", "err")))

    def _start_label_job(self, pending):
        """后台解析应用名称：并发读安装包资源表，解析完一个回填一个。

        只缓存「从安装包真实解析出的名称」：解析失败时界面显示文件名兜底，
        但不写缓存，下次刷新会重试，避免一次网络抖动把名称永久写错。
        """
        if self._label_job_running:
            return
        self._label_job_running = True
        # 用户安装的应用优先解析：数量少、最常被关心
        pending.sort(key=lambda item: "system" in item[1] or "priv-app" in item[1])
        self._pending_path = dict(pending)
        total = len(pending)
        self._label_total = total
        self._label_count = 0

        def work(item):
            pkg, path = item
            label = ""
            if path:
                try:
                    label = label_from_apk(self.adb, path, pkg)
                except Exception:
                    label = ""
            if label:                      # 只有真实解析结果才回填（兜底名在刷新时已填）
                self.label_signal.emit(pkg, label)
            return pkg, path, label

        def job():
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(max_workers=5) as pool:
                return list(pool.map(work, pending))

        def done(results):
            real = 0
            for pkg, path, label in results:
                if label:
                    self._labels[f"{pkg}|{path}"] = label
                    real += 1
            self._save_label_cache()
            self._label_job_running = False
            self.label_done.emit(real, total)

        def fail(exc):
            self._label_job_running = False
            self._save_label_cache()
            self.lbl_summary.setText(f"名称解析中断：{exc}")

        self.worker(job, on_done=done, on_fail=fail)

    def _apply_label(self, pkg, label):
        it = self._name_items.get(pkg)
        if it is None or not label:
            return
        table = self.pkg_table
        guard = table.isSortingEnabled() and \
            table.horizontalHeader().sortIndicatorSection() == 2
        if guard:
            table.setSortingEnabled(False)
        it.setText(label)
        it.setToolTip(label)
        if guard:
            table.setSortingEnabled(True)
        path = getattr(self, "_pending_path", {}).get(pkg, "")
        if path:
            self._labels[f"{pkg}|{path}"] = label
        self._label_count = getattr(self, "_label_count", 0) + 1
        total = getattr(self, "_label_total", 0)
        if total:
            self.lbl_summary.setText(
                f"共 {table.rowCount()} 个应用 · 名称解析中 {self._label_count}/{total}")
        if self.app_search.text().strip():
            self._filter_apps(self.app_search.text())
            # 每 25 个落盘一次：中途关闭软件也不丢已解析结果
            if self._label_count % 25 == 0:
                self._save_label_cache()

    def _labels_finished(self, done_n, total):
        running = sum(1 for it in self._state_items.values() if it.text() != "未运行")
        self.lbl_summary.setText(
            f"共 {self.pkg_table.rowCount()} 个应用 · 运行中 {running} 个 · 名称已缓存")
        if self.app_search.text().strip():
            self._filter_apps(self.app_search.text())

    def refresh_states(self):
        """只刷新运行状态（安装/卸载/启动/停止后调用，两次 shell 调用）。"""
        if not getattr(self.main, "connected", False) or not self._state_items:
            return

        def job():
            return self._running_snapshot()

        def done(res):
            fg, names = res
            for pkg, it in self._state_items.items():
                state, skey = self._state_of(pkg, fg, names)
                it.sort_key = skey
                it.setText(state)
                it.setToolTip(self._state_tip(state))
                self._paint_state(it, state)

        self.worker(job, on_done=done, on_fail=lambda e: None)

    def _fit_columns(self):
        """按内容自适应列宽，并把总宽压进可视区域，保证「APK 路径」列不被挤没。

        Qt 的 Stretch 列在其它列总宽超出视口时会被压到极窄（约 30px），
        所以这里先算自然宽度，再按比例压缩，给路径列留出固定余量。
        """
        table = self.pkg_table
        fm = table.fontMetrics()

        def natural(c):
            head = table.horizontalHeaderItem(c)
            w = fm.horizontalAdvance(head.text() if head else "") + 26
            for r in range(min(table.rowCount(), 200)):
                it = table.item(r, c)
                if it:
                    w = max(w, fm.horizontalAdvance(it.text()) + 26)
            return w

        # 固定列：状态与卸载建议必须完整显示（颜色语义依赖文字）
        fixed = {
            3: max(74, min(natural(3), 96)),
            6: max(88, natural(6)),
        }
        # 弹性列：按剩余宽度等比压缩，不低于可读下限
        flex = {
            1: max(140, min(natural(1), 230)),
            2: max(104, min(natural(2), 170)),
            5: max(130, min(natural(5), 190)),
        }
        avail = table.viewport().width() - 36
        if avail > 300:
            budget = avail - sum(fixed.values()) - 120      # 120px 留给路径列
            total = sum(flex.values())
            if total > budget > 0:
                scale = budget / total
                for k in flex:
                    flex[k] = max(96, int(flex[k] * scale))
        for col, w in {**flex, **fixed}.items():
            table.setColumnWidth(col, w)

    def selected_pkg(self):
        items = self.pkg_table.selectedItems()
        if not items:
            QMessageBox.information(self, "提示", "请先在列表中选择一个应用。")
            return ""
        return self.pkg_table.item(items[0].row(), 1).text().strip()

    def refresh_foreground_app(self):
        if not self.require_device():
            return

        def job():
            return self.adb.foreground_activity(self.main.serial)

        def done(result):
            pkg, activity = result or ("", "")
            self.lbl_foreground.setText(
                f"当前前台应用：{pkg or '未获取'}"
                + (f"  ·  {activity}" if activity else ""))
            self.lbl_foreground.setToolTip(activity or pkg)

        self.worker(job, on_done=done,
                    on_fail=lambda e: self.lbl_foreground.setText(f"读取失败：{e}"))

    def clear_app_data(self):
        pkg = self.selected_pkg()
        if not pkg or not self.require_device():
            return
        answer = QMessageBox.warning(
            self, "确认清除应用数据",
            f"将清除 {pkg} 的全部本地数据，包括登录状态、设置和离线内容。\n\n"
            "此操作无法撤销，确定继续吗？",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if answer != QMessageBox.Yes:
            return

        def job():
            return self.adb.shell(f"pm clear {pkg}")

        def done(output):
            text = (output or "").strip()
            ok = "success" in text.casefold()
            self.main.banner.show_msg(
                f"{'已清除' if ok else '清除失败'}：{pkg} {text[:100]}",
                "ok" if ok else "err", 6000)
            self.refresh_list()

        self.worker(job, on_done=done,
                    on_fail=lambda e: self.main.banner.show_msg(f"清除失败：{e}", "err", 6000))

    def _filter_apps(self, text):
        query = (text or "").strip().casefold()
        visible = 0
        for row in range(self.pkg_table.rowCount()):
            pkg = self.pkg_table.item(row, 1)
            name = self.pkg_table.item(row, 2)
            match = matches_app_query(pkg.text() if pkg else "",
                                      name.text() if name else "", query)
            self.pkg_table.setRowHidden(row, not match)
            visible += bool(match)
        if hasattr(self, "lbl_summary") and self.pkg_table.rowCount():
            checked = len(self._checked_app_packages())
            self.lbl_summary.setText(
                f"显示 {visible}/{self.pkg_table.rowCount()} 个应用 · 已勾选 {checked} 个")
        if hasattr(self, "empty"):
            self._update_empty()

    def _toggle_all_apps(self, checked):
        state = Qt.Checked if checked else Qt.Unchecked
        for row in range(self.pkg_table.rowCount()):
            if not self.pkg_table.isRowHidden(row):
                item = self.pkg_table.item(row, 0)
                if item:
                    item.setCheckState(state)

    def _update_select_all_state(self, item):
        if item.column() != 0:
            return
        visible = [self.pkg_table.item(row, 0)
                   for row in range(self.pkg_table.rowCount())
                   if not self.pkg_table.isRowHidden(row)]
        checked = sum(1 for entry in visible
                      if entry and entry.checkState() == Qt.Checked)
        state = (Qt.Unchecked if not checked else
                 Qt.Checked if checked == len(visible) else Qt.PartiallyChecked)
        self.select_all_apps.blockSignals(True)
        self.select_all_apps.setCheckState(state)
        self.select_all_apps.blockSignals(False)

    def _checked_app_packages(self):
        selected = []
        for row in range(self.pkg_table.rowCount()):
            item = self.pkg_table.item(row, 0)
            if item and item.checkState() == Qt.Checked:
                data = item.data(Qt.UserRole)
                if data:
                    selected.append(data)
        return selected

    def uninstall_selected_apps(self):
        if not self.require_device():
            return
        selected = self._checked_app_packages()
        if not selected:
            QMessageBox.information(self, "没有勾选应用", "请先勾选要卸载的应用。")
            return
        eligible = [pkg for pkg, level, kind in selected
                    if is_bulk_uninstall_allowed(kind, level)]
        blocked = [pkg for pkg, level, kind in selected
                   if not is_bulk_uninstall_allowed(kind, level)]
        if not eligible:
            QMessageBox.warning(self, "无法批量卸载", "批量卸载仅适用于第三方应用；系统应用已被排除。")
            return
        if len(eligible) > 20:
            QMessageBox.information(
                self, "请缩小选择范围",
                f"当前勾选了 {len(eligible)} 个可卸载应用。为避免误操作，"
                "一次最多批量卸载 20 个；请取消多余勾选后重试。")
            return
        preview = "\n".join(eligible)
        note = "\n\n卸载会删除应用本地数据。此操作无法撤销。"
        if blocked:
            note += f"\n已自动跳过 {len(blocked)} 个系统关键组件。"
        answer = QMessageBox.warning(
            self, "确认批量卸载",
            f"将卸载 {len(eligible)} 个应用：\n\n{preview}{note}\n\n继续吗？",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if answer != QMessageBox.Yes:
            return

        self.main.set_busy(True, "批量卸载中…")
        def job():
            results = []
            for pkg in eligible:
                output = self.adb.shell(f"pm uninstall {pkg}")
                results.append((pkg, output.strip()))
            return results

        def done(results):
            self.main.set_busy(False)
            ok = sum("success" in out.casefold() for _, out in results)
            self.main.banner.show_msg(
                f"卸载完成：成功 {ok}/{len(results)} 个；失败项请查看安装日志。",
                "ok" if ok == len(results) else "info", 8000)
            for pkg, output in results:
                self.log(f"卸载 {'成功' if 'success' in output.casefold() else '失败'}：{pkg} — {output[:140]}")
            self.refresh_list()

        self.worker(job, on_done=done,
                    on_fail=lambda e: (self.main.set_busy(False), self._pfail(e)))

    def launch_app(self):
        pkg = self.selected_pkg()
        if not pkg:
            return
        if not self.require_device():
            return
        out = self.adb.shell(f"monkey -p {pkg} -c android.intent.category.LAUNCHER 1")
        self.main.banner.show_msg(
            "已发起启动" if "Events injected" in out or "injected" in out.lower() else out[:120],
            "ok" if "injected" in out.lower() else "err", 6000)
        QTimer.singleShot(1200, self.refresh_states)

    def stop_app(self):
        pkg = self.selected_pkg()
        if pkg and self.require_device():
            self.adb.shell(f"am force-stop {pkg}")
            self.main.banner.show_msg(f"已强制停止：{pkg}", "ok", 5000)
            QTimer.singleShot(600, self.refresh_states)

    def extract_apk(self):
        pkg = self.selected_pkg()
        if not pkg or not self.require_device():
            return
        out = self.adb.shell(f"pm path {pkg}")
        paths = [l.strip() for l in out.splitlines() if l.strip().startswith("package:")]
        if not paths:
            QMessageBox.warning(self, "提取失败", out[:200] or "未找到 APK 路径")
            return
        d = QFileDialog.getExistingDirectory(self, "选择保存目录")
        if not d:
            return
        self.main.set_busy(True, "提取中…")
        for rp in paths:
            self.adb.pull(rp, str(Path(d) / Path(rp).name), timeout=300)
        self.main.set_busy(False)
        self.main.banner.show_msg(f"已提取 {len(paths)} 个 APK 到 {d}", "ok", 6000)

    def uninstall_app(self):
        pkg = self.selected_pkg()
        if not pkg or not self.require_device():
            return
        if QMessageBox.question(self, "确认卸载", f"确认卸载 {pkg} ？") != QMessageBox.Yes:
            return
        out = self.adb.shell(f"pm uninstall {pkg}")
        self.main.banner.show_msg(out.strip()[:120] or "卸载完成", "ok", 6000)
        self.refresh_list()


# ---------------------------------------------------------------- 文件传输页

def _parse_ls_line(line):
    """解析一行 `ls -la` 输出 → (name, size, mtime, is_dir)；不匹配返回 None。

    兼容两种格式：
    - toybox（Android 7+，8 字段）：perm links owner group size date time name
    - toolbox（Android 6，6 字段）：perm owner group date time name（无 size/links）
    链接行（perm 首字符 l）取 "->" 前的本地名。
    """
    parts = line.split()
    if len(parts) < 6 or line.lstrip().lower().startswith(("total", "总计", "ls:")):
        return None
    perm = parts[0]
    if len(perm) < 9 or perm[0] not in "dlbcps-":
        return None
    is_dir = perm[0] == "d"
    if "->" in parts:
        idx = parts.index("->")
        name = parts[idx - 1]          # 链接行：取 "->" 前的本地名
        size = parts[4] if len(parts) >= 8 else ""
        mtime = " ".join(parts[5:7]) if len(parts) >= 8 else " ".join(parts[3:5])
    elif len(parts) >= 8:      # toybox 完整格式（perm links owner group size date time name）
        size = parts[4]
        mtime = " ".join(parts[5:7])
        name = " ".join(parts[7:])
    elif len(parts) >= 7 and parts[3].isdigit():
        # toolbox 7 字段（perm owner group size date time name，Android 6 盒子实测）：
        # 旧实现误走 6 字段分支，把 "08:05 a.txt" 当成文件名、把 size 当 mtime
        size = parts[3]
        mtime = " ".join(parts[4:6])
        name = " ".join(parts[6:])
    else:                      # toolbox 6 字段（无 size）
        size = ""
        mtime = " ".join(parts[3:5])
        name = " ".join(parts[5:])
    if not name or name in (".", ".."):
        return None
    return name + ("/" if is_dir else ""), size, mtime, is_dir


def _ls_dir_listing(adb, path, _seen=None):
    """`ls -la` 兼容封装：符号链接目录与老版 Android 皆可正确出内容。

    - `/sdcard` 等符号链接：`ls -la` 只输出「链接本身」一行（含 ->），
      先用 `ls -laL` 解引用直出目标内容；
    - 老版本（Android 6 toolbox）不支持 -L（报 `ls: Unknown option`），
      或输出仍是链接行时，解析 `->` 目标路径后沿链接链递归重试
      （实测盒子 /sdcard 链深可达 4 层；带已访问集合防循环）。
    失败时返回错误/原始文本（由调用方按「无有效行」呈现）。
    """
    path = (path or "").strip() or "/sdcard"
    if _seen is None:
        _seen = set()

    def ok(lines):
        return bool(lines) and not lines[0].startswith("ls:") and not (
            len(lines) == 1 and "->" in lines[0])

    out = adb.shell(f'ls -laL "{path}"')
    lines = [x for x in out.splitlines() if x.strip()]
    if ok(lines):
        return out
    out2 = adb.shell(f'ls -la "{path}"')
    lines2 = [x for x in out2.splitlines() if x.strip()]
    if ok(lines2):
        return out2
    if lines2 and len(lines2) == 1 and "->" in lines2[0]:
        target = lines2[0].rsplit("->", 1)[1].strip()
        if target and target not in _seen:
            _seen.add(target)   # 只记目标：下一层 path 即上一层 target，勿误判为循环
            return _ls_dir_listing(adb, target, _seen)
    return out


class DeviceCard(QFrame):
    """设备列表卡片：序列号 + 连接方式 + 状态徽章（对标开心电视助手设备列表）。

    在线设备可点击选中；当前设备以蓝色边框高亮。
    """

    clicked = Signal(str)

    BADGES = {
        "device": ("在线", "#15803D", "#DCFCE7"),
        "offline": ("离线", "#6B7280", "#EEF1F6"),
        "unauthorized": ("未授权", "#D97706", "#FEF3C7"),
    }

    def __init__(self, serial, state, current=False, parent=None, dark=False,
                 subtitle=""):
        super().__init__(parent)
        self.serial = serial
        self._online = state == "device"
        self.setObjectName("DeviceCardItem")
        c_bg = "#1B2735" if dark else "#FFFFFF"
        c_bg_cur = "#1E3A5F" if dark else "#EFF6FF"
        c_bg_hov = "#223046" if dark else "#F8FAFC"
        c_border = "#2E3F55" if dark else "#DCE3EC"
        c_text = "#F1F5F9" if dark else "#0F172A"
        c_sub = "#7C90A8" if dark else "#94A3B8"
        border = "2px solid #2563EB" if current else f"1px solid {c_border}"
        self.setStyleSheet(
            f"QFrame#DeviceCardItem{{background:{c_bg_cur if current else c_bg};"
            f"border:{border};border-radius:10px;}}"
            + (f"QFrame#DeviceCardItem:hover{{border-color:#2563EB;background:{c_bg_hov};}}"
               if self._online else ""))
        if self._online:
            self.setCursor(Qt.PointingHandCursor)
            self.setToolTip("点击选择该设备")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 10, 14, 10)
        lay.setSpacing(10)
        col = QVBoxLayout()
        col.setSpacing(2)
        name = QLabel(serial)
        name.setStyleSheet(
            f"font-weight:700;font-size:14px;color:{c_text};"
            "background:transparent;border:none;")
        sub = QLabel(subtitle or ("网络设备" if ":" in serial else "USB 设备"))
        sub.setStyleSheet(
            f"font-size:11px;color:{c_sub};background:transparent;border:none;")
        col.addWidget(name)
        col.addWidget(sub)
        lay.addLayout(col, 1)
        text, c, cb = self.BADGES.get(state, (state or "未知", "#6B7280", "#EEF1F6"))
        badge = QLabel(text)
        badge.setStyleSheet(
            f"background:{cb};color:{c};border-radius:10px;padding:3px 10px;"
            "font-size:11px;font-weight:600;border:none;")
        badge.setAlignment(Qt.AlignCenter)
        lay.addWidget(badge)

    def mouseReleaseEvent(self, e):
        if self._online and e.button() == Qt.LeftButton:
            self.clicked.emit(self.serial)
        super().mouseReleaseEvent(e)


class DeviceListDialog(QDialog):
    """卡片式设备选择：每台设备一张卡，含刷新；回传 `chosen`。"""

    def __init__(self, adb, current="", parent=None, dark=False):
        super().__init__(parent)
        self.adb = adb
        self.current = current
        self.dark = dark
        self.chosen = ""
        self.setWindowTitle("选择设备")
        self.resize(470, 10)
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)

        head = QHBoxLayout()
        title = QLabel("设备列表")
        title.setObjectName("DialogTitle")
        head.addWidget(title)
        head.addStretch(1)
        mon_btn = QPushButton("并行监控")
        mon_btn.setObjectName("SoftButton")
        mon_btn.setToolTip("同时刷新所有在线设备的 CPU/内存/温度/网速（对标开心电视助手多设备）")
        mon_btn.clicked.connect(self.open_monitor)
        head.addWidget(mon_btn)
        refresh = QPushButton("刷新")
        refresh.setObjectName("GhostButton")
        refresh.clicked.connect(self.reload)
        head.addWidget(refresh)
        root.addLayout(head)

        self.cards_lay = QVBoxLayout()
        self.cards_lay.setSpacing(8)
        root.addLayout(self.cards_lay)

        hint = QLabel("状态为「在线」的设备可点击选择；未授权设备需在手机上确认 USB 调试授权。")
        hint.setObjectName("Hint")
        hint.setWordWrap(True)
        root.addWidget(hint)
        self.reload()

    def open_monitor(self):
        dlg = MultiMonitorDialog(self.adb, parent=self, dark=self.dark)
        dlg.exec()

    def reload(self):
        while self.cards_lay.count():
            it = self.cards_lay.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        try:
            devs = self.adb.devices()
        except Exception:
            devs = []
        if not devs:
            empty = QLabel("未发现设备：请检查 USB / 网络 adb 连接后点「刷新」。")
            empty.setObjectName("Hint")
            empty.setWordWrap(True)
            self.cards_lay.addWidget(empty)
            return
        for serial, state in devs:
            card = DeviceCard(serial, state, current=serial == self.current,
                              dark=self.dark)
            card.clicked.connect(self._pick)
            self.cards_lay.addWidget(card)

    def _pick(self, serial):
        self.chosen = serial
        self.accept()


class DeviceCardButton(QPushButton):
    """连接条右侧的设备卡片按钮：显示当前设备与状态，点击弹出设备列表。"""

    def __init__(self, parent=None):
        super().__init__("选择设备", parent)
        self.setObjectName("DeviceCard")
        self.setCursor(Qt.PointingHandCursor)
        self.setMinimumWidth(240)
        self.setFixedHeight(38)
        self.setToolTip("点击打开设备列表（卡片式选择）")

    def set_device(self, serial="", state="", count=0):
        if serial:
            tag = {"device": "在线", "offline": "离线",
                   "unauthorized": "未授权"}.get(state, state or "在线")
            self.setText(f"{serial}   ·   {tag}")
        elif count:
            self.setText(f"设备列表（{count} 台在线）")
        else:
            self.setText("选择设备")


class GlobalSearchPopup(QListWidget):
    """全局搜索结果浮层：随输入实时刷新，回车/点击激活第一项。"""

    result_picked = Signal(object)      # 携带 QListWidgetItem

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("SearchPopup")
        self.setWindowFlags(Qt.Popup | Qt.FramelessWindowHint)
        self.itemClicked.connect(self._emit_pick)
        self.itemActivated.connect(self._emit_pick)

    def _emit_pick(self, item):
        self.result_picked.emit(item)

    def popup_at(self, anchor_global_pos, min_width, n_results):
        self.setMinimumWidth(max(min_width, 300))
        self.setMaximumHeight(min(n_results * 34 + 10, 320))
        self.adjustSize()
        self.move(anchor_global_pos)
        if self.currentRow() < 0:
            self.setCurrentRow(0)
        self.show()
        self.raise_()


class RemoteDirDialog(QDialog):
    """设备目录可视化浏览：双击进入、上级返回、常用路径直达，选定后回填。

    与本地「选择」按钮对等；只列目录（用于选择保存位置）。
    """

    COMMON = ("/sdcard", "/sdcard/Download", "/sdcard/DCIM", "/sdcard/Pictures")

    def __init__(self, adb, start="/sdcard", parent=None):
        super().__init__(parent)
        self.adb = adb
        self.setWindowTitle("选择设备目录")
        self.resize(520, 480)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 14, 14, 14)
        lay.setSpacing(8)

        path_row = QHBoxLayout()
        self.path_edit = QLineEdit(start or "/sdcard")
        self.path_edit.setObjectName("FieldInput")
        self.path_edit.returnPressed.connect(
            lambda: self.load(self.path_edit.text()))
        up = QPushButton("上级")
        up.setObjectName("GhostButton")
        up.clicked.connect(self.go_parent)
        path_row.addWidget(QLabel("当前目录"))
        path_row.addWidget(self.path_edit, 1)
        path_row.addWidget(up)
        lay.addLayout(path_row)

        self.listw = QListWidget()
        self.listw.itemDoubleClicked.connect(self.enter_dir)
        self.listw.setToolTip("双击进入子目录")
        lay.addWidget(self.listw, 1)

        common_row = QHBoxLayout()
        lbl = QLabel("常用位置")
        lbl.setObjectName("FieldLabel")
        common_row.addWidget(lbl)
        for p in self.COMMON:
            b = QPushButton(p)
            b.setObjectName("GhostButton")
            b.clicked.connect(lambda _, pp=p: self.load(pp))
            common_row.addWidget(b)
        common_row.addStretch(1)
        lay.addLayout(common_row)

        btn_row = QHBoxLayout()
        ok = QPushButton("选定此目录")
        ok.setObjectName("PrimaryButton")
        ok.clicked.connect(self.accept)
        cancel = QPushButton("取消")
        cancel.setObjectName("GhostButton")
        cancel.clicked.connect(self.reject)
        btn_row.addStretch(1)
        btn_row.addWidget(ok)
        btn_row.addWidget(cancel)
        lay.addLayout(btn_row)

        self.load(self.path_edit.text())

    def go_parent(self):
        cur = self.path_edit.text().strip().rstrip("/")
        if cur in ("", "/"):
            return
        self.load(cur.rsplit("/", 1)[0] or "/")

    def enter_dir(self, item):
        if item.data(Qt.UserRole) != "dir":
            return
        cur = self.path_edit.text().strip().rstrip("/")
        self.load(f"{cur}/{item.text().rstrip('/')}")

    def load(self, path):
        path = (path or "").strip() or "/sdcard"
        if not path.startswith("/"):
            path = "/" + path
        self.path_edit.setText(path)
        self.listw.clear()
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            out = _ls_dir_listing(self.adb, path)
            dirs = []
            for line in out.splitlines():
                row = _parse_ls_line(line)
                if row and row[3]:
                    dirs.append(row[0])
            dirs.sort(key=str.lower)
            for name in dirs:
                it = QListWidgetItem(name)
                it.setData(Qt.UserRole, "dir")
                it.setToolTip("双击进入该目录")
                self.listw.addItem(it)
            if not dirs:
                # adb 版本不同错误前缀各异（adb.exe:/a:/error:），
                # 按关键词匹配而非前缀
                err = next((l for l in out.splitlines()
                            if l.strip() and _parse_ls_line(l) is None
                            and any(k in l.lower() for k in
                                    ("not found", "error", "denied",
                                     "no such", "closed"))), None)
                text = (f"读取失败：{err.strip()[:100]}" if err
                        else "（无子目录，可直接「选定此目录」）")
                hint = QListWidgetItem(text)
                hint.setFlags(Qt.NoItemFlags)
                self.listw.addItem(hint)
        except Exception as e:
            hint = QListWidgetItem(f"读取失败：{str(e)[:100]}")
            hint.setFlags(Qt.NoItemFlags)
            self.listw.addItem(hint)
        finally:
            QApplication.restoreOverrideCursor()

    def selected(self):
        return self.path_edit.text().strip() or "/sdcard"


class FilePanel(BasePage):
    """文件传输面板：原「文件传输」页，现嵌入「远程控制」左列下半部分。"""

    def __init__(self, main):
        super().__init__(main)
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        card = Card("文件传输")
        row = QHBoxLayout()
        self.remote_edit = QLineEdit("/sdcard")
        self.remote_edit.setObjectName("FieldInput")
        refresh = QPushButton("读取")
        refresh.setObjectName("GhostButton")
        refresh.clicked.connect(self.list_remote)
        up = QPushButton("上级")
        up.setObjectName("GhostButton")
        up.clicked.connect(self.go_parent)
        browse = QPushButton("浏览")
        browse.setObjectName("GhostButton")
        browse.setToolTip("打开设备目录浏览器，双击逐级选择")
        browse.clicked.connect(self.pick_remote)
        row.addWidget(QLabel("设备目录"))
        row.addWidget(self.remote_edit, 1)
        row.addWidget(up)
        row.addWidget(refresh)
        row.addWidget(browse)
        card.add_layout(row)

        row2 = QHBoxLayout()
        self.local_edit = QLineEdit(str(app_dir()))
        self.local_edit.setObjectName("FieldInput")
        self.local_edit.setCursorPosition(0)
        pick = QPushButton("选择")
        pick.setObjectName("GhostButton")
        pick.clicked.connect(self.pick_local)
        row2.addWidget(QLabel("本地目录"))
        row2.addWidget(self.local_edit, 1)
        row2.addWidget(pick)
        card.add_layout(row2)

        row3 = QHBoxLayout()
        push_btn = QPushButton("推送文件")
        push_btn.setObjectName("PrimaryButton")
        push_btn.clicked.connect(self.push_to_device)
        pull_btn = QPushButton("拉取目录")
        pull_btn.setObjectName("GhostButton")
        pull_btn.clicked.connect(self.pull_from_device)
        row3.addWidget(push_btn)
        row3.addWidget(pull_btn)
        row3.addStretch(1)
        card.add_layout(row3)

        self.file_table = QTableWidget(0, 3)
        self.file_table.setHorizontalHeaderLabels(["名称", "大小", "修改时间"])
        self.file_table.horizontalHeader().setHighlightSections(False)
        self.file_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.file_table.verticalHeader().setVisible(False)
        self.file_table.verticalHeader().setDefaultSectionSize(28)
        self.file_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.file_table.setMinimumHeight(96)
        self.file_table.setToolTip("双击目录进入下一级")
        self.file_table.cellDoubleClicked.connect(self.open_entry)
        card.add(self.file_table)
        root.addWidget(card)

    def pick_local(self):
        d = QFileDialog.getExistingDirectory(self, "选择本地目录", self.local_edit.text())
        if d:
            self.local_edit.setText(d)

    def pick_remote(self):
        if not self.require_device():
            return
        dlg = RemoteDirDialog(self.adb,
                              self.remote_edit.text().strip() or "/sdcard", self)
        if dlg.exec() == QDialog.Accepted:
            self.remote_edit.setText(dlg.selected())
            self.list_remote()

    def open_entry(self, row, _col=0):
        it = self.file_table.item(row, 0)
        if not it or it.data(Qt.UserRole) != "dir":
            return
        name = it.text().rstrip("/")
        cur = self.remote_edit.text().strip() or "/sdcard"
        self.remote_edit.setText(f"{cur.rstrip('/')}/{name}")
        self.list_remote()

    def go_parent(self):
        cur = (self.remote_edit.text().strip() or "/sdcard").rstrip("/")
        if cur in ("", "/"):
            return
        self.remote_edit.setText(cur.rsplit("/", 1)[0] or "/")
        self.list_remote()

    def list_remote(self):
        if not self.require_device():
            return
        path = self.remote_edit.text().strip() or "/sdcard"

        def job():
            out = _ls_dir_listing(self.adb, path)
            rows = []
            for line in out.splitlines():
                row = _parse_ls_line(line)
                if row:
                    rows.append(row)
            return rows

        def done(rows):
            self._entries = rows
            self.file_table.setRowCount(len(rows))
            for i, (name, size, mtime, is_dir) in enumerate(rows):
                it0 = QTableWidgetItem(name)
                it0.setData(Qt.UserRole, "dir" if is_dir else "file")
                it0.setToolTip("双击进入该目录" if is_dir else name)
                self.file_table.setItem(i, 0, it0)
                self.file_table.setItem(i, 1, QTableWidgetItem(str(size)))
                self.file_table.setItem(i, 2, QTableWidgetItem(str(mtime)))

        self.worker(job, on_done=done,
                    on_fail=lambda e: self.main.banner.show_msg(
                        f"读取目录失败：{explain_adb_error(str(e))['hint']}", "err"))

    def push_to_device(self):
        if not self.require_device():
            return
        src, _ = QFileDialog.getOpenFileName(self, "选择要推送的文件")
        if not src:
            return
        remote = f"{self.remote_edit.text().strip()}/{Path(src).name}"
        self.main.set_busy(True, "推送中…")
        rc, out, err = self.adb.push(src, remote, timeout=600)
        self.main.set_busy(False)
        if rc == 0:
            self.list_remote()
            QMessageBox.information(self, "推送成功", f"已推送到设备：\n{remote}")
        else:
            info = explain_adb_error(err or out)
            self.main.banner.show_msg(
                f"推送失败：{info['title']} — {info['hint']}（{(err or out)[:80]}）",
                "err", 9000)

    def pull_from_device(self):
        if not self.require_device():
            return
        remote = self.remote_edit.text().strip()
        local = self.local_edit.text().strip()
        self.main.set_busy(True, "拉取中…")
        rc, out, err = self.adb.pull(remote, local, timeout=600)
        self.main.set_busy(False)
        if rc == 0:
            self.main.banner.show_msg(f"拉取完成 → {local}", "ok", 7000)
        else:
            info = explain_adb_error(err or out)
            self.main.banner.show_msg(
                f"拉取失败：{info['title']} — {info['hint']}（{(err or out)[:80]}）",
                "err", 9000)


# ---------------------------------------------------------------- 设备信息页

INFO_FIELDS = [
    ("设备型号 / 名称", ["ro.product.model", "ro.product.device"]),
    ("制造商", ["ro.product.manufacturer", "ro.product.brand"]),
    ("Android 版本", ["ro.build.version.release"]),
    ("SDK 版本", ["ro.build.version.sdk"]),
    ("安全补丁", ["ro.build.version.security_patch"]),
    ("构建指纹", ["ro.build.fingerprint"]),
    ("序列号", ["ro.serialno"]),
    ("处理器", ["ro.product.cpu.abi", "ro.board.platform"]),
]

# 设备信息页展示顺序（固定 19 项，设备类型置于首项）
INFO_ORDER = (
    ["设备类型"] + [n for n, _ in INFO_FIELDS] +
    ["芯片参数", "屏幕分辨率", "内存", "存储", "电池", "网络",
     "运行时间", "系统负载", "Root 状态"]
)


class InfoPage(BasePage):
    """设备信息：顶部设备头卡 + 分组信息（系统 / 硬件 / 存储与电池 / 网络与运行）。"""

    GROUPS = (
        ("系统", ("设备类型", "Android 版本", "SDK 版本", "安全补丁", "构建指纹", "Root 状态")),
        ("硬件", ("设备型号 / 名称", "制造商", "处理器", "芯片参数", "屏幕分辨率", "序列号")),
        ("存储与电池", ("内存", "存储", "电池")),
        ("网络与运行", ("网络", "运行时间", "系统负载")),
    )

    def __init__(self, main):
        super().__init__(main)
        root = add_page_header(self, "设备信息", "Device Info")
        hdr = self._page_header
        rb = QPushButton("刷新")
        rb.setObjectName("PrimaryButton")
        rb.clicked.connect(self.refresh)
        hdr.add_action(rb)
        cb = QPushButton("复制全部信息")
        cb.setObjectName("GhostButton")
        cb.clicked.connect(self.copy_all)
        hdr.add_action(cb)
        jb = QPushButton("导出 JSON")
        jb.setObjectName("SoftButton")
        jb.setToolTip("导出本页检测到的设备信息（结构化 JSON，含原始属性）")
        jb.clicked.connect(self.export_json)
        hdr.add_action(jb)
        eb = QPushButton("导出 TXT")
        eb.setObjectName("GhostButton")
        eb.setToolTip("导出本页检测到的设备信息（纯文本）")
        eb.clicked.connect(self.export_txt)
        hdr.add_action(eb)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        holder = QWidget()
        self._holder = holder
        body = QVBoxLayout(holder)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(12)
        scroll.setWidget(holder)
        root.addWidget(scroll, 1)

        # ---- 设备头卡：型号 + 系统摘要 + 在线态 + 复制序列号 ----
        head = Card()
        hrow = QHBoxLayout()
        hrow.setSpacing(12)
        lcol = QVBoxLayout()
        lcol.setSpacing(2)
        self.head_name = QLabel("未连接设备")
        self.head_name.setObjectName("BigValue")
        self.head_name.setWordWrap(True)
        self.head_sub = QLabel("在顶部输入 IP 连接，或到「局域网扫描」发现设备后点击连接。")
        self.head_sub.setObjectName("Hint")
        self.head_sub.setWordWrap(True)
        lcol.addWidget(self.head_name)
        lcol.addWidget(self.head_sub)
        hrow.addLayout(lcol, 1)
        self.head_state = StatusChip("未连接", "#6B7280", "#EEF1F6")
        hrow.addWidget(self.head_state, 0, Qt.AlignTop)
        self.btn_copy_sn = QPushButton("复制序列号")
        self.btn_copy_sn.setObjectName("GhostButton")
        self.btn_copy_sn.setEnabled(False)
        self.btn_copy_sn.clicked.connect(self._copy_serial)
        hrow.addWidget(self.btn_copy_sn, 0, Qt.AlignTop)
        head.add_layout(hrow)
        body.addWidget(head)

        self.fields = {}
        self.cards = {}
        self._last_props = {}
        self._serial = ""
        self._device_name = sanitize_filename(self.main.serial or "device")
        self._build_cards(body)
        body.addStretch(1)

    def _build_cards(self, parent_layout=None):
        """分组卡片：每组一张卡，键左值右；长内容自动换行，不再手工算行高。"""
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(12)
        for gi, (group, names) in enumerate(self.GROUPS):
            c = Card(group)
            form = QFormLayout()
            form.setHorizontalSpacing(14)
            form.setVerticalSpacing(8)
            form.setLabelAlignment(Qt.AlignLeft | Qt.AlignTop)
            form.setFieldGrowthPolicy(QFormLayout.ExpandingFieldsGrow)
            for name in names:
                k = QLabel(name)
                k.setObjectName("KVKey")
                k.setFixedWidth(92)
                v = QLabel("—")
                v.setObjectName("KVVal")
                v.setWordWrap(True)
                v.setTextInteractionFlags(Qt.TextSelectableByMouse)
                v.setAlignment(Qt.AlignLeft | Qt.AlignTop)
                form.addRow(k, v)
                self.fields[name] = v
            c.add_layout(form)
            self.cards[group] = c
            grid.addWidget(c, gi // 2, gi % 2)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        if parent_layout is not None:
            parent_layout.addLayout(grid)

    def _copy_serial(self):
        val = self._serial
        if not val:
            return
        QApplication.clipboard().setText(val)
        self.main.banner.show_msg(f"已复制序列号：{val}", "ok", 2600)

    def refresh(self):
        if not self.require_device():
            return

        def job():
            adb = self.adb
            # 一次性读取全部系统属性，避免逐个 getprop（18 项信息只需 1 次 adb 调用）
            props = adb.getprop_all()
            data = {}
            for name, keys in INFO_FIELDS:
                vals = [props.get(p, "") for p in keys]
                vals = [v for v in vals if v]
                data[name] = " / ".join(vals) if vals else "—"
            data["芯片参数"] = self._chip_info(adb, props)
            data["屏幕分辨率"] = self._parse_wm(adb.shell("wm size"))
            data["内存"] = self._parse_meminfo(adb.shell("cat /proc/meminfo"))
            data["存储"] = self._parse_df(adb.shell("df /data"))
            data["电池"] = self._parse_battery(adb.shell("dumpsys battery"))
            data["网络"] = self._parse_ip(adb.shell("ip -4 addr show"))
            data["运行时间"] = self._fmt_uptime(adb.shell("cat /proc/uptime"))
            data["系统负载"] = self._fmt_load(adb.shell("cat /proc/loadavg"))

            probe = DeviceProbe(adb, props)
            try:
                kind, why = probe.detect_type()
                data["设备类型"] = f"{kind}　（{why}）"
            except Exception as exc:
                data["设备类型"] = f"检测失败：{exc}"
            try:
                verdict, evidence = probe.detect_root()
                # Root 状态只留结论，判定依据放 tooltip，避免卡片被撑高
                data["Root 状态"] = verdict
                self._root_tip = evidence
            except Exception as exc:
                data["Root 状态"] = "未知"
                self._root_tip = f"检测失败：{exc}"
            return data, props

        def done(res):
            data, props = res
            self._last_props = props
            self._device_name = device_name_from_props(props, self.main.serial)
            self._serial = props.get("ro.serialno") or self.main.serial or ""
            for k, v in data.items():
                if k in self.fields:
                    self.fields[k].setText(v)
            # 头卡：型号 + 制造商 · Android · 序列号 + 在线态
            model = props.get("ro.product.model", "") or self._device_name or self.main.serial
            maker = (props.get("ro.product.manufacturer", "")
                     or props.get("ro.product.brand", ""))
            andr = props.get("ro.build.version.release", "")
            sub = " · ".join(x for x in (
                maker, f"Android {andr}" if andr else "", self._serial) if x)
            self.head_name.setText(model or "未连接设备")
            self.head_sub.setText(sub or "—")
            self.head_state.set_state("已连接", "ok")
            self.btn_copy_sn.setEnabled(bool(self._serial))
            if "Root 状态" in self.fields and getattr(self, "_root_tip", ""):
                self.fields["Root 状态"].setToolTip(f"判定依据：{self._root_tip}")
            # Root 状态着色：未 root 绿色，未知灰色，已 root / 疑似 橙色
            # 用动态属性 tone + QSS 着色，深色模式由 build_style_sheet 统一覆盖
            if "Root 状态" in self.fields:
                verdict = data.get("Root 状态", "")
                if "未" in verdict:
                    tone = "ok"
                elif verdict == "未知":
                    tone = "muted"
                else:
                    tone = "warn"
                self._set_tone(self.fields["Root 状态"], tone)

        self.worker(job, on_done=done,
                    on_fail=lambda e: self.main.banner.show_msg(f"读取设备信息失败：{e}", "err"))

    @staticmethod
    def _set_tone(lbl, tone):
        lbl.setProperty("tone", tone)
        st = lbl.style()
        st.unpolish(lbl)
        st.polish(lbl)

    def _clear(self):
        """断开连接后复位头卡与全部字段，避免残留上一台设备的数据。"""
        self._last_props = {}
        self._serial = ""
        for v in self.fields.values():
            v.setText("—")
            self._set_tone(v, "")
            v.setToolTip("")
        self.head_name.setText("未连接设备")
        self.head_sub.setText("在顶部输入 IP 连接，或到「局域网扫描」发现设备后点击连接。")
        self.head_state.set_state("未连接", "idle")
        self.btn_copy_sn.setEnabled(False)

    def _ordered_fields(self):
        """按 INFO_ORDER 固定顺序输出（复制/导出用），分组只是展示层。"""
        items = [(k, self.fields[k]) for k in INFO_ORDER if k in self.fields]
        items += [(k, v) for k, v in self.fields.items() if k not in INFO_ORDER]
        return items

    @staticmethod
    def _chip_info(adb, props):
        """芯片参数：厂商 + 型号 + 核心数 + 架构 + 最高主频。

        各厂商暴露的字段不统一，按「cpuinfo 的 Hardware 行 → ro.hardware →
        ro.boot.hardware」取厂商，按「ro.soc.model（Android 12+）→
        ro.board.platform → ro.product.board」取型号，再去重拼装，
        避免出现「maxim maxim」这种重复。
        """
        cpuinfo = ""
        try:
            cpuinfo = adb.shell("cat /proc/cpuinfo", timeout=15)
        except Exception:
            cpuinfo = ""
        hw_line = ""
        cores = ""
        if cpuinfo:
            for line in cpuinfo.splitlines():
                low = line.lower()
                if low.startswith("hardware") and ":" in line:
                    hw_line = line.split(":", 1)[-1].strip()
                elif line.strip().startswith("processor") and ":" in line:
                    cores = str(int(cores or 0) + 1)
        if not cores:
            cores = props.get("ro.config.multiprocessor", "")
        vendors = [hw_line, props.get("ro.hardware", ""),
                   props.get("ro.boot.hardware", "")]
        models = [props.get("ro.soc.model", ""), props.get("ro.board.platform", ""),
                  props.get("ro.product.board", ""), props.get("ro.hardware.chipname", "")]
        vendor = next((v for v in vendors if v), "")
        model = ""
        for m in models:
            if m and m.lower() != vendor.lower():
                model = m
                break
        if not vendor and not model:
            return "—"
        name = " ".join(x for x in (vendor, model) if x)
        arch = props.get("ro.product.cpu.abi", "")
        freq = ""
        try:
            khz = adb.shell(
                "cat /sys/devices/system/cpu/cpu0/cpufreq/cpuinfo_max_freq").strip()
            if khz.isdigit() and int(khz) > 0:
                freq = f"{int(khz) / 1000000:.2f}GHz"
        except Exception:
            pass
        parts = [name, (cores + " 核") if cores else "", arch, freq]
        return "　".join(x for x in parts if x) or "—"

    # ---- 解析器：全部在 Python 侧完成，避免依赖设备端 head/tail/awk ----
    @staticmethod
    def _parse_cpu_cores(adb, props=None):
        """核心数：优先取 ro.config.multiprocessor，回退统计 /proc/cpuinfo。"""
        prop = (props or {}).get("ro.config.multiprocessor", "")
        if not prop:
            prop = adb.getprop("ro.config.multiprocessor")
        if prop and prop.isdigit():
            return f"{prop} 核"
        out = adb.shell("cat /proc/cpuinfo")
        n = 0
        for line in out.splitlines():
            s = line.strip()
            if s.startswith("processor") and ":" in s:
                if s.split(":", 1)[0].strip() == "processor":
                    n += 1
        return f"{n} 核" if n else "—"
    @staticmethod
    def _fmt_uptime(text):
        """把 /proc/uptime 的秒数换成「已开机 3 天 04:44:09」这类人话。"""
        try:
            sec = float((text or "").split()[0])
        except Exception:
            return (text or "").strip()[:80] or "—"
        d, rem = divmod(int(sec), 86400)
        h, rem = divmod(rem, 3600)
        m, s = divmod(rem, 60)
        day = f"{d} 天 " if d else ""
        return f"已开机 {day}{h:02d}:{m:02d}:{s:02d}"

    @staticmethod
    def _fmt_load(text):
        """负载要写清三个数字分别是什么，否则只看到一串小数。"""
        parts = (text or "").split()
        if len(parts) >= 3:
            return (f"1 分钟 {parts[0]}　5 分钟 {parts[1]}　15 分钟 {parts[2]}"
                    "　（数值越小越空闲）")
        return (text or "").strip()[:80] or "—"

    @staticmethod
    def _parse_wm(text):
        """分辨率：区分物理分辨率与当前覆盖值，避免只看到一行英文。"""
        physical, override = "", ""
        for line in (text or "").splitlines():
            low = line.lower()
            if "physical size" in low:
                physical = line.split(":", 1)[-1].strip()
            elif "override size" in low:
                override = line.split(":", 1)[-1].strip()
        physical = physical.replace("x", "×")
        override = override.replace("x", "×")
        if physical and override:
            return f"物理 {physical}　当前 {override}"
        if physical:
            return f"物理 {physical}"
        return (text or "").strip()[:80] or "—"

    @staticmethod
    def _parse_meminfo(text):
        vals = {}
        for line in text.splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                parts = v.strip().split()
                if parts and parts[0].isdigit():
                    vals[k.strip()] = int(parts[0])
        total = vals.get("MemTotal", 0)
        avail = vals.get("MemAvailable", vals.get("MemFree", 0))
        if not total:
            return text.strip()[:120] or "—"
        used = max(0, total - avail)
        return (f"总计 {total / 1048576:.2f} GB　已用 {used / 1048576:.2f} GB"
                f"　可用 {avail / 1048576:.2f} GB　占用 {used / total * 100:.1f}%")

    @staticmethod
    def _size_bytes(tok):
        """把 df 的三种写法统一成字节：块数(1K)、10.0G、512M。"""
        tok = (tok or "").strip()
        units = {"K": 1024, "M": 1024 ** 2, "G": 1024 ** 3, "T": 1024 ** 4}
        if tok and tok[-1].upper() in units:
            try:
                return float(tok[:-1]) * units[tok[-1].upper()]
            except ValueError:
                return None
        if tok.isdigit():
            return int(tok) * 1024          # Android 的 df 默认 1K 块
        return None

    @classmethod
    def _parse_df(cls, text):
        """/data 分区用量：块数或 10.0G 这种写法都换算成统一单位，并补占用百分比。"""
        lines = [l.strip() for l in text.splitlines() if l.strip()]
        for line in lines[1:]:
            parts = line.split()
            if len(parts) >= 4 and parts[0].startswith("/"):
                total = cls._size_bytes(parts[1])
                used = cls._size_bytes(parts[2])
                avail = cls._size_bytes(parts[3])
                if total and used is not None and avail is not None:
                    pct = used / total * 100 if total else 0
                    return (f"总计 {human_size(int(total))}　已用 {human_size(int(used))}"
                            f"　可用 {human_size(int(avail))}　占用 {pct:.1f}%")
        return text.strip().replace("\n", "　")[:120] or "—"

    @staticmethod
    def _parse_battery(text):
        kv = {}
        for line in text.splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                kv[k.strip()] = v.strip()
        if not kv:
            return text.strip()[:120] or "—"
        # 电视 / 机顶盒没有电池：dumpsys 仍会报 level: 100，但 present: false、
        # 电压与温度均为 0——继续显示「电量 100% 温度 0.0℃」会误导用户
        if kv.get("present", "true").lower() == "false" or (
                kv.get("voltage") in ("0", "0.0")
                and kv.get("temperature") in ("0", "0.0")):
            return "未检测到电池（电视 / 机顶盒由电源适配器供电）"
        status_map = {"1": "未充电", "2": "充电中", "3": "充满",
                      "4": "无线充电", "5": "满充", "6": "未充电"}
        health_map = {"1": "健康", "2": "过热", "3": "过冷",
                      "4": "过压", "5": "欠压", "6": "未知"}
        level = kv.get("level", "?")
        temp = kv.get("temperature", "?")
        volt = kv.get("voltage", "?")
        temp_txt = f"{int(temp) / 10:.1f}℃" if temp.isdigit() else temp
        volt_txt = f"{int(volt) / 1000:.2f}V" if volt.isdigit() else volt
        st = kv.get("status", "?")
        hp = kv.get("health", "?")
        return (f"电量 {level}%　状态 {status_map.get(st, st)}"
                f"　温度 {temp_txt}　电压 {volt_txt}　健康 {health_map.get(hp, hp)}")

    @staticmethod
    def _parse_ip(text):
        addrs = []
        for line in text.splitlines():
            line = line.strip()
            if line.startswith("inet "):
                ip = line.split()[1]
                if not ip.startswith("127."):
                    addrs.append(ip)
        if addrs:
            return "IP　" + "　".join(addrs)
        return text.strip().replace("\n", "　")[:120] or "—"

    def copy_all(self):
        text = "\n".join(f"{k}：{v.text()}" for k, v in self._ordered_fields())
        QApplication.clipboard().setText(text)
        self.main.banner.show_msg("设备信息已复制到剪贴板", "ok", 4000)

    def _export_stem(self):
        name = self._device_name or sanitize_filename(self.main.serial or "device")
        return f"{name}_信息_{datetime.datetime.now():%Y%m%d_%H%M%S}"

    def export_txt(self):
        """导出本页设备信息（纯文本），与 JSON 只是格式差异。"""
        if not self.require_device():
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "导出设备信息 TXT", str(app_dir() / f"{self._export_stem()}.txt"),
            "文本文件 (*.txt)")
        if not path:
            return
        lines = [
            f"{APP_NAME} v{APP_VERSION} 设备信息",
            f"导出时间：{datetime.datetime.now():%Y-%m-%d %H:%M:%S}",
            f"设备序列号：{self.main.serial}",
            "",
        ]
        lines += [f"{k}：{v.text()}" for k, v in self._ordered_fields()]
        Path(path).write_text("\n".join(lines), encoding="utf-8")
        self.main.banner.show_msg(f"设备信息已导出：{path}", "ok", 5000)

    def export_json(self):
        """结构化 JSON：便于归档、比对与后续脚本处理。"""
        if not self.require_device():
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "导出设备信息 JSON", str(app_dir() / f"{self._export_stem()}.json"),
            "JSON 文件 (*.json)")
        if not path:
            return
        payload = {
            "app": APP_NAME,
            "version": APP_VERSION,
            "exported_at": datetime.datetime.now().isoformat(timespec="seconds"),
            "serial": self.main.serial,
            "device_name": self._device_name,
            "fields": {k: v.text() for k, v in self._ordered_fields()},
            "raw_props": self._last_props or {},
        }
        try:
            Path(path).write_text(
                json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
            self.main.banner.show_msg(f"JSON 已导出：{path}", "ok", 5000)
        except Exception as exc:
            self.main.banner.show_msg(f"JSON 导出失败：{exc}", "err", 6000)


# ---------------------------------------------------------------- 设备探测

# su 二进制常见安装位置（部分设备无 which 命令，故逐路径用 ls 探测）
SU_PATHS = (
    "/system/xbin/su",
    "/system/bin/su",
    "/sbin/su",
    "/su/bin/su",
    "/system/sbin/su",
    "/vendor/bin/su",
    "/data/local/xbin/su",
    "/data/local/bin/su",
    "/system/app/Superuser.apk",
    "/system/app/SuperSU",
    "/system/priv-app/Superuser.apk",
    "/sbin/.magisk",
    "/debug_ramdisk/.magisk",
)

# root 管理器包名（已安装 Magisk/SuperSU 往往是已 root 的强信号）
ROOT_PKGS = (
    "com.topjohnwu.magisk",
    "eu.chainfire.supersu",
    "com.noshufou.android.su",
    "com.koushikdutta.superuser",
    "com.thirdparty.superuser",
    "com.zhpk.superuser",
)

# 硬件类型判定用的 getprop 键
TYPE_PROPS = {
    "characteristics": "ro.build.characteristics",
    "category": "ro.product.category",
    "model": "ro.product.model",
    "device": "ro.product.device",
    "manufacturer": "ro.product.manufacturer",
    "brand": "ro.product.brand",
    "platform": "ro.board.platform",
    "boot_hw": "ro.boot.hardware",
    "hardware": "ro.hardware",
    "product_name": "ro.product.name",
    "build_type": "ro.build.type",
    "sdk": "ro.build.version.sdk",
}

# TV Box 常见 SoC / 平台代号（信号强于 characteristics 的 "tablet"）
BOX_SOCS = (
    "amlogic", "bigfish", "meson", "mstar", "hi3798", "hi3516", "hisilicon",
    "7260", "7265", "sun8i", "sun50", "allwinner", "rockchip", "tegra3",
    "mt5891", "mt5652", "s905", "s905x", "s912", "ms8626", "t962", "v963",
    "rtd1295", "brcm", "cavium",
)

# TV Box 常见型号/品牌字样
BOX_MODEL_HINTS = (
    "mibox", "m1508", "m1518", "h96", "q96", "x96", "tx3", "tx6", "tx9",
    "tx12", "t95", "t96", "tv box", "tvbox", "iptv", "zido", "km100",
    "gm300", "octopus", "vontar", "rk3318", "a95x", "x96 mini",
)


class DeviceProbe:
    """设备属性探测：root 状态、硬件类型、存储占用。

    所有解析都在 Python 侧完成，设备端只执行无管道的简单命令，
    以兼容 Android 4.4 等缺少 head/tail/awk 的旧设备。
    """

    def __init__(self, adb, props=None):
        self.adb = adb
        # 可选的属性快照：传入 getprop_all() 的结果可把多次 getprop 降为 1 次调用
        self._props = props

    def _getprop(self, name: str) -> str:
        if self._props is not None:
            return self._props.get(name, "")
        return self.adb.getprop(name)

    # ---------- root 检测 ----------
    def detect_root(self) -> tuple:
        """返回 (结论, 依据说明)。结论取值：已 root / 疑似 root / 未 root。"""
        adb = self.adb
        evidence = []

        # 1) su 二进制是否存在（一次 ls 探测全部路径，存在的路径原样打印在 stdout）
        out, err = adb.shell_raw("ls " + " ".join(SU_PATHS), timeout=20)
        lines = {ln.strip() for ln in (out + "\n" + err).splitlines()}
        found_su = [p for p in SU_PATHS if p in lines]
        if found_su:
            evidence.append("发现 su/root 组件：" + "、".join(found_su[:4]))

        # 2) 已安装 root 管理器（一次列出全部包，本地匹配）
        pkgs_out = adb.shell("pm list packages", timeout=25) or ""
        for pkg in ROOT_PKGS:
            if f"package:{pkg}" in pkgs_out:
                evidence.append(f"已安装 root 管理器：{pkg}")
                break

        # 3) 系统属性特征
        tags = self._getprop("ro.build.tags")
        if tags and tags not in ("release-keys",):
            evidence.append(f"ro.build.tags = {tags}（非官方签名）")
        debuggable = self._getprop("ro.debuggable")
        if debuggable == "1":
            evidence.append("ro.debuggable = 1（userdebug/eng 版本）")
        build_type = self._getprop("ro.build.type")
        if build_type in ("userdebug", "eng"):
            evidence.append(f"ro.build.type = {build_type}")

        # 4) 当前 shell 是否已是 root
        id_out = adb.shell("id", timeout=10)
        if "uid=0(" in (id_out or ""):
            evidence.append("当前 shell 已是 uid=0（root）")
            return "已 root", "；".join(evidence)

        # 5) su 是否真的能提权（存在 su 文件 ≠ 可用；兼容 su -c / su 0 两种语法）
        if found_su:
            for su_cmd in ("su -c id", "su 0 id"):
                try:
                    su_out = adb.shell(su_cmd, timeout=8) or ""
                except Exception:
                    su_out = ""
                if "uid=0" in su_out:
                    evidence.append(f"su 可提权（{su_cmd} → uid=0）")
                    return "已 root", "；".join(evidence)

        if found_su or any("root 管理器" in e for e in evidence):
            return "疑似 root", "；".join(evidence) if evidence else "检测到 root 相关组件"
        if evidence:
            return "疑似 root", "；".join(evidence)
        return "未 root", "未发现 su 二进制、root 管理器或非官方签名特征"

    # ---------- 硬件类型推断 ----------
    def detect_type(self) -> tuple:
        """根据系统属性推断硬件类型，返回 (类型, 判定依据)。

        判定优先级（信号强度递减）：
            Android TV 官方特征 → TV Box 芯片平台 → 官方类别 → 电话/触摸屏 → 屏幕尺寸
        注意：不少 TV Box 的 ro.build.characteristics 被写成 "tablet"，
        因此芯片平台信号必须优先于 characteristics，否则会把机顶盒误判成平板。
        """
        adb = self.adb
        p = {k: self._getprop(v) for k, v in TYPE_PROPS.items()}
        chars = (p.get("characteristics") or "").lower()
        category = (p.get("category") or "").lower()
        model = (p.get("model") or "")
        board = (p.get("platform") or "").lower()
        boot_hw = (p.get("boot_hw") or "").lower()
        hw = (p.get("hardware") or "").lower()
        name = (p.get("product_name") or "").lower()
        reason = []

        # 特征位判定（Android 官方定义，最可靠）
        if "tv" in chars.split() or category == "tv" or "television" in category:
            return "电视 / 机顶盒", f"ro.build.characteristics={chars or '空'}，ro.product.category={category or '空'}"
        if "automotive" in chars.split() or category == "automotive":
            return "车载设备", "characteristics 含 automotive"
        if "watch" in chars.split() or category == "watch":
            return "智能手表", "characteristics 含 watch"

        feats = adb.shell("pm list features", timeout=20)
        if not feats or "feature:" not in feats:
            return "未知（设备信息读取失败）", "pm list features 无返回，可能已掉线"
        has_telephony = "android.hardware.telephony" in feats
        has_tv = "android.hardware.television" in feats
        has_touch = "android.hardware.touchscreen" in feats
        if has_tv:
            return "电视 / 机顶盒", "pm list features 含 android.hardware.television"

        # TV Box 芯片平台：机顶盒最典型的信号，且强于 characteristics 的 "tablet"
        platform_txt = " / ".join(x for x in (p.get("platform"), p.get("boot_hw"),
                                              p.get("hardware")) if x)
        if any(k in platform_txt.lower() for k in BOX_SOCS):
            if not has_telephony:
                reason.append(f"芯片平台 {platform_txt} 属 TV Box 常用 SoC")
                reason.append("无电话功能模块")
                if model:
                    reason.append(f"型号 {model}")
                return "机顶盒 / 电视盒子", "；".join(reason)
            reason.append(f"芯片平台 {platform_txt} 属 TV Box 常用 SoC")

        # 官方类别
        if category == "tablet" or "tablet" in chars.split():
            return "平板", f"ro.product.category={category or '空'}，characteristics={chars or '空'}"

        # 型号字样（TV Box / MBOX / H96 等）
        if any(k in (model + " " + name).lower() for k in BOX_MODEL_HINTS):
            reason.append(f"型号 {model or name} 属于常见 TV Box 命名")

        # 屏幕尺寸与密度
        size_text = adb.shell("wm size", timeout=10)
        density_text = adb.shell("wm density", timeout=10)
        w, h = self._parse_size(size_text)
        dpi = self._parse_density(density_text)
        diag = ((w ** 2 + h ** 2) ** 0.5 / dpi) if w and h and dpi else 0
        if diag:
            reason.append(f"屏幕 {w}×{h} @{dpi}dpi（对角约 {diag:.1f} 英寸）")

        if has_telephony:
            if diag >= 7:
                return "平板（带通话）", f"具备电话功能且屏幕对角 {diag:.1f} 英寸"
            return "手机", "具备 android.hardware.telephony 电话功能"
        if has_touch and diag >= 7:
            return "平板", f"触摸屏设备，屏幕对角 {diag:.1f} 英寸"
        if has_touch:
            return "手机", "具备触摸屏，无电话功能模块"
        if reason:
            return "机顶盒 / 电视盒子", "；".join(reason)
        return "手机 / 平板（无法确定）", "；".join(reason) if reason else "属性不足以判定"

    @staticmethod
    def _parse_size(text):
        for line in (text or "").splitlines():
            if "size" in line and "x" in line:
                for part in line.split(":"):
                    part = part.strip()
                    if "x" in part and part.replace("x", "").replace(" ", "").isdigit():
                        dims = part.split()
                        if len(dims) == 2:
                            return int(dims[0]), int(dims[1])
                        if "x" in dims[0]:
                            a, b = dims[0].split("x")
                            if a.isdigit() and b.isdigit():
                                return int(a), int(b)
        return 0, 0

    @staticmethod
    def _parse_density(text):
        for line in (text or "").splitlines():
            if "density" in line and ":" in line:
                val = line.split(":")[1].strip()
                if val.isdigit():
                    return int(val)
        return 0

    # ---------- 存储统计 ----------
    def storage(self) -> tuple:
        """返回 (总量字节, 已用字节, 可用字节, 占比%)，取 /data 分区。

        df 输出在不同 Android 版本上格式差异很大：
            Android 6+： Filesystem 1K-blocks Used Available Use% Mounted on
            Android 4.x： Filesystem Size Used Free Blksize      （人类可读，如 2.0G）
        故两种格式都要支持。
        """
        out = self.adb.shell("df", timeout=20)
        total = used = avail = 0

        for line in (out or "").splitlines():
            parts = line.split()
            if len(parts) < 4:
                continue

            # --- 新格式：数值列 + 末列挂载点 ---
            if parts[-1].startswith("/"):
                nums = [p for p in parts[1:-1] if p.isdigit()]
                if len(nums) >= 3:
                    total, used, avail = (int(nums[0]) * 1024, int(nums[1]) * 1024,
                                          int(nums[2]) * 1024)
                    if parts[-1] in ("/data", "/storage/emulated/0", "/sdcard"):
                        break
                    total = used = avail = 0
                continue

            # --- 旧格式：首列挂载点 + 人类可读容量 ---
            if not parts[0].startswith("/"):
                continue
            sizes = [p for p in parts[1:4]]
            vals = []
            for s in sizes:
                v = self._parse_human_size(s)
                if v is None:
                    break
                vals.append(v)
            if len(vals) == 3 and parts[0] in ("/data", "/storage/emulated/0", "/sdcard"):
                total, used, avail = vals
                break

        if not total:
            out2 = self.adb.shell("df /data", timeout=20)
            for line in (out2 or "").splitlines():
                parts = line.split()
                if len(parts) < 4 or not parts[0].startswith("/"):
                    continue
                nums = [p for p in parts[1:-1] if p.isdigit()]
                if len(nums) >= 3:
                    total, used, avail = (int(nums[0]) * 1024, int(nums[1]) * 1024,
                                          int(nums[2]) * 1024)
                    break
                vals = [self._parse_human_size(p) for p in parts[1:4]]
                if all(v is not None for v in vals):
                    total, used, avail = vals
                    break

        pct = (used / total * 100) if total else 0.0
        return total, used, avail, pct

    @staticmethod
    def _parse_human_size(text):
        """解析 '2.0G' / '281.2M' / '496.2M' 这类容量字符串为字节。"""
        text = (text or "").strip()
        if not text:
            return None
        mult = {"K": 1024, "M": 1024 ** 2, "G": 1024 ** 3, "T": 1024 ** 4}
        unit = text[-1].upper()
        if unit in mult:
            try:
                return int(float(text[:-1]) * mult[unit])
            except ValueError:
                return None
        try:
            return int(text)
        except ValueError:
            return None


def analyze_mp4_video(path):
    """分析 MP4 视频轨的时长、帧数、平均帧率与最长「无新画面」间隔。

    要点：stts 的时间单位是**媒体轨自己的 timescale（mdhd）**，不是影片的
    mvhd timescale；直接用 mvhd 换算会把间隔算成几分钟。这里按 trak 分组，
    取 handler=vide 的那条轨。
    """
    try:
        data = Path(path).read_bytes()
    except OSError:
        return None
    if len(data) < 128:
        return None

    def children(off, end):
        out = []
        while off + 8 <= end:
            size = int.from_bytes(data[off:off + 4], "big")
            typ = data[off + 4:off + 8].decode("latin-1", "replace")
            if size == 1 and off + 16 <= end:
                size = int.from_bytes(data[off + 8:off + 16], "big")
            if size < 8:
                break
            out.append((typ, off, size))
            off += size
        return out

    def descendants(off, end, depth=0):
        out = []
        for typ, o, size in children(off, end):
            out.append((typ, o, size))
            if typ in ("moov", "trak", "mdia", "minf", "stbl") and depth < 6:
                out += descendants(o + 8, min(o + size, end), depth + 1)
        return out

    top = children(0, len(data))
    moov = next((b for b in top if b[0] == "moov"), None)
    if not moov:
        return None
    boxes = descendants(moov[1] + 8, moov[1] + moov[2])
    tracks = [b for b in boxes if b[0] == "trak"]
    for _typ, o, size in tracks:
        inner = [b for b in boxes if o <= b[1] < o + size]
        mdhd = next((b for b in inner if b[0] == "mdhd"), None)
        stts = next((b for b in inner if b[0] == "stts"), None)
        hdlr = next((b for b in inner if b[0] == "hdlr"), None)
        if not (mdhd and stts):
            continue
        handler = data[hdlr[1] + 16:hdlr[1] + 20].decode("latin-1", "replace") if hdlr else ""
        if handler and handler != "vide":
            continue
        mo = mdhd[1]
        if data[mo + 8] == 0:
            timescale = int.from_bytes(data[mo + 20:mo + 24], "big")
        else:
            timescale = int.from_bytes(data[mo + 28:mo + 32], "big")
        if not timescale:
            continue
        so = stts[1]
        n = int.from_bytes(data[so + 12:so + 16], "big")
        frames, total, max_gap = 0, 0.0, 0.0
        for i in range(min(n, 50000)):
            q = so + 16 + i * 8
            if q + 8 > len(data):
                break
            cnt = int.from_bytes(data[q:q + 4], "big")
            delta = int.from_bytes(data[q + 4:q + 8], "big") / timescale
            frames += cnt
            total += cnt * delta
            max_gap = max(max_gap, delta)
        if not frames:
            continue
        # 部分 Android 6 电视盒子的 screenrecord 只出 1 帧且时长为 0：
        # 仍返回帧数（seconds=0 / fps=0），由调用方判定「设备端输出异常」
        return {"seconds": round(total, 1), "frames": frames,
                "fps": round(frames / total, 1) if total > 0 else 0.0,
                "max_gap": round(max_gap, 2)}
    return None


def normalize_mp4_cfr(path):
    """把 screenrecord 的可变帧率（VFR）时间表改写为恒定帧率（CFR）。

    原理：screenrecord 只在画面变化时记一帧，stts 里每帧间隔忽长忽短，
    不少播放器（Windows 自带、PotPlayer 的某些渲染路径）会因此判断卡顿。
    这里**不改动任何帧数据**，只把 stts 的 E 条记录改写成「每帧等长」，
    条数与总帧数保持不变，所以 box 尺寸不变、mdat/moov 偏移不变，
    可以原地替换字节（先写临时文件再 rename，失败保留原文件）。

    返回 (是否修改, 说明)。
    """
    try:
        data = bytearray(Path(path).read_bytes())
    except OSError as exc:
        return False, f"读取失败：{exc}"
    if len(data) < 1024:
        return False, "文件过小"

    def children(off, end):
        out = []
        while off + 8 <= end:
            size = int.from_bytes(data[off:off + 4], "big")
            typ = bytes(data[off + 4:off + 8])
            if size == 1 and off + 16 <= end:
                size = int.from_bytes(data[off + 8:off + 16], "big")
            if size < 8:
                break
            out.append((typ, off, size))
            off += size
        return out

    def descendants(off, end, depth=0):
        out = []
        for typ, o, size in children(off, end):
            out.append((typ, o, size))
            if typ in (b"moov", b"trak", b"mdia", b"minf", b"stbl") and depth < 6:
                out += descendants(o + 8, min(o + size, end), depth + 1)
        return out

    top = children(0, len(data))
    moov = next((b for b in top if b[0] == b"moov"), None)
    if not moov:
        return False, "缺少 moov"
    boxes = descendants(moov[1] + 8, moov[1] + moov[2])
    for typ, o, size in boxes:
        if typ != b"trak":
            continue
        inner = [b for b in boxes if o <= b[1] < o + size]
        hdlr = next((b for b in inner if b[0] == b"hdlr"), None)
        stts = next((b for b in inner if b[0] == b"stts"), None)
        if not stts:
            continue
        handler = bytes(data[hdlr[1] + 16:hdlr[1] + 20]) if hdlr else b""
        if handler and handler != b"vide":
            continue
        so = stts[1]
        ecount = int.from_bytes(data[so + 12:so + 16], "big")
        if ecount <= 0 or so + 16 + ecount * 8 > len(data):
            return False, "stts 异常"
        frames = 0
        total = 0
        max_gap = 0
        for i in range(ecount):
            q = so + 16 + i * 8
            c = int.from_bytes(data[q:q + 4], "big")
            d = int.from_bytes(data[q + 4:q + 8], "big")
            frames += c
            total += c * d
            max_gap = max(max_gap, d)
        if frames <= 0 or total <= 0 or ecount > frames:
            return False, "帧表不适合规整"

        delta = total // frames
        if delta <= 0:
            return False, "时间基异常"
        # 已经接近恒定时不再处理（间隔极差小于 1 帧的 30%）
        if max_gap <= int(delta * 1.3):
            return False, "已是近似恒定帧率"

        base = frames // ecount
        rem = frames - base * ecount
        if base <= 0:
            return False, "帧数少于记录数"
        counts = [base + (1 if i < rem else 0) for i in range(ecount)]
        deltas = [delta] * ecount
        drift = total - frames * delta          # 补齐取整误差，避免时长漂移
        deltas[-1] += drift
        if deltas[-1] <= 0:
            deltas[-1] = 1

        for i in range(ecount):
            q = so + 16 + i * 8
            data[q:q + 4] = counts[i].to_bytes(4, "big")
            data[q + 4:q + 8] = deltas[i].to_bytes(4, "big")

        tmp = Path(str(path) + ".cfr")
        try:
            tmp.write_bytes(data)
            os.replace(tmp, path)
        except OSError as exc:
            try:
                tmp.unlink(missing_ok=True)
            except Exception:
                pass
            return False, f"写回失败：{exc}"
        return True, f"已规整为恒定帧率（{frames} 帧，平均 {frames / (total / delta):.1f} fps）"

    return False, "未找到视频轨"


def human_size(num: int) -> str:
    """字节数转可读字符串。"""
    if num <= 0:
        return "—"
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if num < 1024 or unit == "TB":
            return f"{num:.1f} {unit}" if unit != "B" else f"{num} B"
        num /= 1024.0
    return f"{num:.1f} TB"


# ---------------------------------------------------------------- 局域网扫描页

class ScanPage(BasePage):
    """局域网设备扫描：并发探测 5555 端口，结果表格化并可直接连接使用。"""

    COLS = ("IP 地址", "型号", "硬件类型", "Android 版本", "状态", "操作")

    def __init__(self, main):
        super().__init__(main)
        root = add_page_header(self, "局域网扫描", "LAN Scan")

        # ---- 控制条 ----
        bar = QHBoxLayout()
        lbl = QLabel("网段前缀")
        lbl.setObjectName("FieldLabel")
        bar.addWidget(lbl)
        self.prefix_edit = SegmentPrefixInput()
        self.prefix_edit.set_value(self._default_prefix())
        bar.addWidget(self.prefix_edit)

        self.port_spin = QSpinBox()
        self.port_spin.setRange(1, 65535)
        self.port_spin.setValue(5555)
        self.port_spin.setFixedWidth(76)
        self.port_spin.setAlignment(Qt.AlignCenter)
        self.port_spin.setObjectName("FieldInput")
        pl = QLabel("端口")
        pl.setObjectName("FieldLabel")
        bar.addWidget(pl)
        bar.addWidget(self.port_spin)

        self.btn_scan = QPushButton("开始扫描")
        self.btn_scan.setObjectName("PrimaryButton")
        self.btn_scan.clicked.connect(self.start_scan)
        bar.addWidget(self.btn_scan)

        self.btn_stop = QPushButton("停止")
        self.btn_stop.setObjectName("GhostButton")
        self.btn_stop.setEnabled(False)
        self.btn_stop.clicked.connect(self.stop_scan)
        bar.addWidget(self.btn_stop)
        bar.addStretch(1)
        root.addLayout(bar)

        self.status_lbl = QLabel("就绪。扫描将探测所填网段内所有主机的指定 TCP 端口。")
        self.status_lbl.setObjectName("Hint")
        root.addWidget(self.status_lbl)

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setVisible(False)
        root.addWidget(self.progress)

        # ---- 结果表 ----
        self.table = QTableWidget(0, len(self.COLS))
        self.table.setHorizontalHeaderLabels(list(self.COLS))
        self.table.verticalHeader().setVisible(False)
        # 行高放大到能完整容纳操作列的「连接」按钮（此前文字被裁切）
        self.table.verticalHeader().setDefaultSectionSize(44)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        hh = self.table.horizontalHeader()
        hh.setMinimumSectionSize(64)
        hh.setStretchLastSection(False)
        # 型号与硬件类型按内容均分富余宽度，其余列固定宽度，杜绝被裁切
        hh.setSectionResizeMode(1, QHeaderView.Stretch)
        hh.setSectionResizeMode(2, QHeaderView.Stretch)
        for col in (0, 3, 4, 5):
            hh.setSectionResizeMode(col, QHeaderView.Interactive)
        self.table.setColumnWidth(0, 140)   # IP 地址
        self.table.setColumnWidth(3, 112)   # Android 版本
        self.table.setColumnWidth(4, 112)   # 状态
        self.table.setColumnWidth(5, 96)    # 操作
        root.addWidget(self.table, 1)

        tip = QLabel(
            "使用方式：扫描到设备后点击「连接」，本软件会自动完成 adb 连接并切换到该设备；"
            "连接成功后即可在左侧各功能页对这台设备继续操作（截屏、应用、性能监控等）。"
            "若设备未开启网络调试，需先在设备端设置中打开「ADB 调试（网络）」。")
        tip.setObjectName("Hint")
        tip.setWordWrap(True)
        root.addWidget(tip)

        self.results = []
        self._running = False
        self._row_buttons = {}      # 行号 -> (按钮, 目标 serial)

    def _default_prefix(self):
        """默认网段前缀：只预填前两段，第三段留空由用户填写。"""
        ip = self.main.ip_input.value()
        parts = [p for p in ip.split(".") if p] if ip else []
        parts = (parts + list(DEFAULT_IP_PREFIX))[:2]
        while len(parts) < 2:
            parts.append("1")
        return ".".join(parts)

    def start_scan(self):
        if self._running:
            return
        prefix = self.prefix_edit.prefix()
        if not self.prefix_edit.is_valid():
            QMessageBox.warning(self, "网段格式错误",
                                "请填写完整的三段网段前缀，例如 192 . 168 . 1")
            return
        port = self.port_spin.value()
        self._running = True
        self.btn_scan.setEnabled(False)
        self.btn_stop.setEnabled(True)
        self.progress.setVisible(True)
        self.progress.setValue(0)
        self.status_lbl.setText(f"正在扫描 {prefix}.0/24 的 {port} 端口…")
        self.table.setRowCount(0)
        self.results = []

        def job():
            from concurrent.futures import ThreadPoolExecutor
            hosts = [f"{prefix}.{i}" for i in range(1, 255)]

            def probe(host):
                s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                s.settimeout(0.4)
                try:
                    s.connect((host, port))
                    return host
                except Exception:
                    return None
                finally:
                    s.close()

            with ThreadPoolExecutor(max_workers=64) as pool:
                hits = [h for h in pool.map(probe, hosts) if h]
            return hits

        def done(hits):
            self._running = False
            self.btn_scan.setEnabled(True)
            self.btn_stop.setEnabled(False)
            self.progress.setVisible(False)
            if not hits:
                self.status_lbl.setText(f"扫描完成：{prefix}.0/24 未发现开放的 {port} 端口。")
                self.main.banner.show_msg(
                    f"扫描 {prefix}.0/24 未发现开放的 {port} 端口", "err", 8000)
                return
            self.status_lbl.setText(
                f"扫描完成：发现 {len(hits)} 个开放 {port} 端口的主机，正在读取设备信息…")
            self._probe_devices(hits)

        self.worker(job, on_done=done,
                    on_fail=lambda e: (self._running and setattr(self, "_running", False),
                                        self.btn_scan.setEnabled(True),
                                        self.btn_stop.setEnabled(False),
                                        self.progress.setVisible(False),
                                        self.status_lbl.setText(f"扫描失败：{e}")))

    def stop_scan(self):
        self._running = False
        self.btn_scan.setEnabled(True)
        self.btn_stop.setEnabled(False)
        self.status_lbl.setText("扫描已中止。")

    def _probe_devices(self, hits):
        """对每个命中主机执行 adb connect 并读取设备信息。"""
        def job():
            adb = self.adb
            rows = []
            for host in hits:
                ok, msg, target = adb.connect(host, self.port_spin.value())
                if not ok:
                    rows.append((host, "—", "—", "—", f"连接失败：{msg[:40]}", None))
                    continue
                state = adb.get_state(target)
                if state != "device":
                    rows.append((host, "—", "—", "—", f"状态 {state or '未知'}", target))
                    continue
                adb.serial = target
                props = adb.getprop_all(target)
                probe = DeviceProbe(adb, props)
                model = props.get("ro.product.model", "") or "—"
                ver = props.get("ro.build.version.release", "") or "—"
                try:
                    kind, _why = probe.detect_type()
                except Exception:
                    kind = "—"
                rows.append((host, model, kind, ver, "可连接", target))
            return rows

        def done(rows):
            self.results = rows
            self.table.setRowCount(len(rows))
            self._row_buttons = {}
            for r, row in enumerate(rows):
                for c, val in enumerate(row[:5]):
                    it = QTableWidgetItem(str(val))
                    it.setToolTip(str(val))
                    self.table.setItem(r, c, it)
                btn = QPushButton("连接")
                btn.setObjectName("PrimaryButton")
                btn.setFixedSize(76, 30)
                btn.setEnabled(bool(row[5]))
                btn.clicked.connect(lambda _=False, host=row[0], target=row[5]:
                                   self.connect_device(host, target))
                wrap = QWidget()
                lay = QHBoxLayout(wrap)
                lay.setContentsMargins(0, 0, 0, 0)
                lay.setAlignment(Qt.AlignCenter)
                lay.addWidget(btn)
                self.table.setCellWidget(r, 5, wrap)
                if row[5]:
                    self._row_buttons[r] = (btn, row[5])
            connected = sum(1 for r in rows if r[4] == "可连接")
            self.status_lbl.setText(
                f"扫描完成：共 {len(rows)} 个开放端口主机，其中 {connected} 个可正常连接。"
                f"点击「连接」即可切换到该设备继续操作。")
            self.main.banner.show_msg(
                f"扫描完成：{len(rows)} 个开放端口，{connected} 个可连接", "ok", 8000)
            self.refresh_states()

        self.worker(job, on_done=done,
                    on_fail=lambda e: self.status_lbl.setText(f"读取设备信息失败：{e}"))

    # ---- 连接状态着色 ----
    @staticmethod
    def _apply_btn_state(btn, state):
        """连接按钮底色：绿色=已连接，浅红=已断开，其余为默认蓝。"""
        if state == "ok":
            btn.setStyleSheet(
                "QPushButton{background:#16A34A;border:1px solid #16A34A;"
                "color:#FFFFFF;font-weight:600;border-radius:6px;}"
                "QPushButton:hover{background:#15803D;border-color:#15803D;}")
            btn.setToolTip("已连接：点击可重新连接并切换")
        elif state == "err":
            btn.setStyleSheet(
                "QPushButton{background:#FEE2E2;border:1px solid #FCA5A5;"
                "color:#B91C1C;border-radius:6px;}"
                "QPushButton:hover{background:#FECACA;}")
            btn.setToolTip("连接已断开：点击可重新连接")
        else:
            btn.setStyleSheet("")
            btn.setToolTip("连接该设备并切换过去")

    def refresh_states(self):
        """按设备在线状态刷新每行按钮底色。"""
        try:
            devs = dict(self.adb.devices())
        except Exception:
            devs = {}
        for r, (btn, target) in self._row_buttons.items():
            state = devs.get(target, "")
            self._apply_btn_state(btn, "ok" if state == "device" else "err")

    def connect_device(self, host, target):
        """连接扫描到的设备，并回填到顶部连接条。"""
        ip = host.split(".")[0:3]
        try:
            self.main.ip_input.set_value(".".join(ip))
            self.main.ip_input.port.setValue(self.port_spin.value())
        except Exception:
            pass
        self.main.banner.show_msg(f"正在连接 {target} …", "busy", 0)
        self.main.set_busy(True, "连接中…")

        def job():
            adb = self.adb
            ok, msg, tgt = adb.connect(host, self.port_spin.value())
            state = adb.get_state(tgt)
            return ok, msg, tgt, state

        def done(res):
            ok, msg, tgt, state = res
            self.main.set_busy(False)
            if ok and state == "device":
                self.main.connected = True
                self.main.serial = tgt
                self.main.adb.serial = tgt
                self.main.btn_disconnect.setEnabled(True)
                self.main._conn_state = "ok"
                self.main._apply_conn_style()
                self.main._update_device_chip()
                self.main.banner.show_msg(f"已连接 {tgt}，可继续使用左侧各功能页。", "ok", 8000)
                self.main.refresh_devices()
                self.main._remember_device(tgt, tgt)
                self.main.page("设备信息").refresh()
                # 对应行的「连接」按钮转绿，标识已连接状态
                for r, (btn, target) in self._row_buttons.items():
                    self._apply_btn_state(btn, "ok" if target == tgt else "err")
            else:
                self.main._conn_state = "err"
                self.main._apply_conn_style()
                err = explain_adb_error(msg)
                self.main.banner.show_msg(
                    f"连接失败：{err['title']} — {err['hint']}", "err", 8000)
                self.refresh_states()

        self.worker(job, on_done=done,
                    on_fail=lambda e: (self.main.set_busy(False),
                                       self.main.banner.show_msg(f"连接异常：{e}", "err", 8000)))


# ---------------------------------------------------------------- 性能监控页

class CpuSampler:
    """基于 /proc/stat 差分计算 CPU 占用（兼容性最好，不依赖 top 的输出格式）。

    部分 Android 4.x 设备没有 top 的 -b/-o 选项，或没有 head/tail 管道，
    故以 /proc/stat 为准，top 仅作兜底。
    """

    def __init__(self):
        self.prev = None

    def sample(self, adb):
        out = adb.shell("cat /proc/stat", timeout=15)
        first = out.splitlines()[0].strip() if out else ""
        if first.startswith("cpu "):
            vals = []
            for tok in first.split()[1:]:
                try:
                    vals.append(int(tok))
                except ValueError:
                    break
            if len(vals) >= 4:
                total = sum(vals)
                idle = vals[3] + (vals[4] if len(vals) > 4 else 0)
                cur = (total, idle)
                if self.prev is None:
                    self.prev = cur
                    return None
                ptotal, pidle = self.prev
                self.prev = cur
                dt = total - ptotal
                if dt <= 0:
                    return 0.0
                return max(0.0, min(100.0, (1 - (idle - pidle) / dt) * 100))
        return self._from_top(adb)

    @staticmethod
    def _from_top(adb):
        """兜底：解析 top 输出中的 'User 37%, System 3%' 汇总行。"""
        out = adb.shell("top -n 1", timeout=20)
        for line in out.splitlines():
            line = line.strip()
            if line.startswith("User ") and "%" in line:
                vals = []
                for part in line.split(","):
                    part = part.strip()
                    if part.endswith("%"):
                        try:
                            vals.append(float(part[:-1].strip()))
                        except ValueError:
                            pass
                if vals:
                    return max(0.0, min(100.0, sum(vals)))
        return None


class RingGauge(QWidget):
    """环形仪表：百分比圆环 + 中央数值 + 底部标签。

    借鉴开心电视助手首页仪表盘（CPU/RAM/TEMP/ROM 四环），
    自绘不依赖字体符号，离屏渲染一致。
    """

    def __init__(self, label, color, parent=None):
        super().__init__(parent)
        self.label = label
        self.color = color
        self._v = 0.0
        self._text = "—"
        self.setMinimumSize(104, 116)

    def set_value(self, v, text=None):
        self._v = max(0.0, min(float(v), 100.0))
        self._text = text if text is not None else f"{self._v:.0f}%"
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        dark = self.property("darkMode") is True or (
            QApplication.instance() is not None and
            QApplication.instance().property("darkMode") is True)
        w, h = self.width(), self.height()
        side = min(w, h - 26)
        r = QRectF((w - side) / 2, 4, side, side)
        ring = r.adjusted(8, 8, -8, -8)
        pen = QPen(QColor("#26364C" if dark else "#E8EEF6"), 6, Qt.SolidLine, Qt.RoundCap)
        p.setPen(pen)
        p.drawArc(ring, 0, 360 * 16)
        if self._v > 0:
            pen.setColor(QColor(self.color))
            p.setPen(pen)
            # 从 12 点钟起顺时针填充（Qt 正角度为逆时针，负 span 即顺时针）
            p.drawArc(ring, 90 * 16, int(-360 * 16 * self._v / 100))
        p.setPen(QColor("#F1F5F9" if dark else "#111827"))
        f = p.font()
        f.setBold(True)
        f.setPixelSize(max(12, int(side * 0.20)))
        p.setFont(f)
        p.drawText(r, Qt.AlignCenter, self._text)
        f2 = p.font()
        f2.setBold(False)
        f2.setPixelSize(12)
        p.setFont(f2)
        p.setPen(QColor("#8FA3BD" if dark else "#64748B"))
        p.drawText(QRectF(0, r.bottom() + 2, w, 22), Qt.AlignCenter, self.label)
        p.end()


class PerfPage(BasePage):
    def __init__(self, main):
        super().__init__(main)
        root = add_page_header(self, "性能监控", "Performance")
        hdr = self._page_header
        il = QLabel("采样间隔(秒)")
        il.setObjectName("FieldLabel")
        self.interval = QSpinBox()
        self.interval.setRange(1, 60)
        self.interval.setValue(int(self.main.cfg["perf_interval"]))
        self.interval.valueChanged.connect(
            lambda v: self.main.cfg.__setitem__("perf_interval", v))
        hdr.add_action(il)
        hdr.add_action(self.interval)
        self.btn_csv = QPushButton("导出 CSV")
        self.btn_csv.setObjectName("GhostButton")
        self.btn_csv.clicked.connect(self.export_csv)
        hdr.add_action(self.btn_csv)
        self.btn_float = QPushButton("悬浮窗")
        self.btn_float.setObjectName("SoftButton")
        self.btn_float.setToolTip("打开置顶性能小窗：CPU/内存/温度/上下行，可拖动")
        self.btn_float.clicked.connect(self.toggle_float)
        hdr.add_action(self.btn_float)
        self.btn_start = QPushButton("开始监控")
        self.btn_start.setObjectName("PrimaryButton")
        self.btn_start.clicked.connect(self.toggle)
        hdr.add_action(self.btn_start)

        # 指标行：四环仪表 + 下行/上行/温度三张数字卡同排（用户要求合并一行）
        row = QHBoxLayout()
        row.setSpacing(8)
        self.r_cpu = RingGauge("CPU 占用", "#2563EB")
        self.r_mem = RingGauge("内存占用", "#16A34A")
        self.r_batt = RingGauge("电池电量", "#D97706")
        self.r_disk = RingGauge("存储占用", "#9333EA")
        self.m_net = MetricCard("下行速率", "KB/s", "#0EA5E9")
        self.m_netup = MetricCard("上行速率", "KB/s", "#F59E0B")
        self.m_temp = MetricCard("设备温度", "°C", "#DC2626")
        for w in (self.r_cpu, self.r_mem, self.r_batt, self.r_disk,
                  self.m_net, self.m_netup, self.m_temp):
            row.addWidget(w, 1)
        root.addLayout(row)

        # 存储明细条：总量 / 已用 / 可用（颜色走主题 QSS#DiskStat，兼容深色模式）
        disk_card = Card("存储空间")
        disk_row = QHBoxLayout()
        self.disk_total = QLabel("总量 —")
        self.disk_used = QLabel("已用 —")
        self.disk_free = QLabel("可用 —")
        for lbl, role in ((self.disk_total, "total"), (self.disk_used, "used"),
                          (self.disk_free, "free")):
            lbl.setObjectName("DiskStat")
            lbl.setProperty("role", role)
            disk_row.addWidget(lbl)
        disk_row.addStretch(1)
        disk_card.add_layout(disk_row)
        self.disk_bar = QProgressBar()
        self.disk_bar.setRange(0, 100)
        self.disk_bar.setValue(0)
        self.disk_bar.setFormat("存储占用 %p%")
        self.disk_bar.setTextVisible(True)
        disk_card.add(self.disk_bar)
        root.addWidget(disk_card)

        charts = QHBoxLayout()
        self.c_cpu = Sparkline("CPU 占用趋势", "#2563EB", "%")
        self.c_mem = Sparkline("内存占用趋势", "#16A34A", "%")
        self.c_disk = Sparkline("存储占用趋势", "#9333EA", "%")
        self.c_temp = Sparkline("设备温度趋势", "#DC2626", "°C", ymax=50.0)
        charts.addWidget(self.c_cpu)
        charts.addWidget(self.c_mem)
        charts.addWidget(self.c_disk)
        charts.addWidget(self.c_temp)
        root.addLayout(charts, 1)

        self.history = []
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.sample)
        self.running = False
        self._net_prev = None
        self.cpu_sampler = CpuSampler()
        self.last_cpu = 0.0

    def showEvent(self, e):
        super().showEvent(e)
        if getattr(self.main, "connected", False) and not self.running:
            QTimer.singleShot(120, self.toggle)

    # ---- 悬浮小窗 ----
    def toggle_float(self):
        if self.main.float_perf_win is not None:
            self.main.float_perf_win.close()
            return
        if not self.require_device():
            return
        self.main.float_perf_win = FloatPerfWindow(self.main)
        self.main.float_perf_win.show()
        self.sync_float_btn()

    def sync_float_btn(self):
        on = self.main.float_perf_win is not None
        self.btn_float.setText("关闭悬浮窗" if on else "悬浮窗")

    def toggle(self):
        self.running = not self.running
        if self.running:
            self.timer.start(self.interval.value() * 1000)
            self.btn_start.setText("停止监控")
            self.btn_start.setObjectName("GhostButton")
            self.sample()
        else:
            self.timer.stop()
            self.btn_start.setText("开始监控")
            self.btn_start.setObjectName("PrimaryButton")
        self.btn_start.style().unpolish(self.btn_start)
        self.btn_start.style().polish(self.btn_start)

    def sample(self):
        if not self.main.connected:
            self.timer.stop()
            self.running = False
            return

        def job():
            adb = self.adb
            cpu = self.cpu_sampler.sample(adb)
            mem = self._parse_mem(adb)
            batt = self._parse_batt(adb)
            temp = self._parse_temp(adb)
            net = self._parse_net(adb)
            total, used, avail, pct = DeviceProbe(adb).storage()
            return cpu, mem, batt, temp, net, (total, used, avail, pct)

        def done(res):
            cpu, mem, batt, temp, net, disk = res
            rx, tx = net if isinstance(net, tuple) else (net, 0.0)
            if cpu is not None:
                self.last_cpu = cpu
            total, used, avail, pct = disk
            self.r_cpu.set_value(self.last_cpu)
            self.r_mem.set_value(mem)
            if batt is None:
                self.r_batt.set_value(0, "—")
            else:
                self.r_batt.set_value(batt, f"{batt:.0f}%")
            self.r_disk.set_value(pct)
            self.m_net.set_value(f"{rx:.1f}", "KB/s")
            self.m_netup.set_value(f"{tx:.1f}", "KB/s")
            self.m_temp.set_value(
                f"{temp:.1f}" if temp is not None else "—", "°C")
            self.disk_total.setText(f"总量 {human_size(total)}")
            self.disk_used.setText(f"已用 {human_size(used)}")
            self.disk_free.setText(f"可用 {human_size(avail)}")
            self.disk_bar.setValue(int(pct))
            self.c_cpu.set_data(self.c_cpu.data + [self.last_cpu])
            self.c_mem.set_data(self.c_mem.data + [mem])
            self.c_disk.set_data(self.c_disk.data + [pct])
            if temp is not None:
                self.c_temp.set_data(self.c_temp.data + [temp])
            self.history.append(
                (datetime.datetime.now(), self.last_cpu, mem, batt,
                 rx, tx, pct, temp))

        self.worker(job, on_done=done, on_fail=lambda e: None)

    @staticmethod
    def _parse_mem(adb):
        try:
            out = adb.shell("cat /proc/meminfo")
            vals = {}
            for line in out.splitlines():
                if ":" in line:
                    k = line.split(":")[0].strip()
                    v = line.split(":")[1].strip().split(" ")[0]
                    if v.isdigit():
                        vals[k] = int(v)
            total = vals.get("MemTotal", 0)
            avail = vals.get("MemAvailable", vals.get("MemFree", 0))
            if total:
                return (total - avail) / total * 100
        except Exception:
            pass
        return 0.0

    @staticmethod
    def _parse_batt(adb):
        """电池电量 %；无电池设备（电视 / 机顶盒，dumpsys 报 present: false）返回 None。"""
        try:
            out = adb.shell("dumpsys battery")
            kv = {}
            for line in out.splitlines():
                if ":" in line:
                    k, v = line.split(":", 1)
                    kv[k.strip()] = v.strip()
            if kv.get("present", "true").lower() == "false":
                return None
            if (kv.get("voltage") in ("0", "0.0")
                    and kv.get("temperature") in ("0", "0.0")):
                return None
            if "level" in kv:
                return float(kv["level"])
        except Exception:
            pass
        return 0.0

    @staticmethod
    def _parse_temp(adb):
        """设备温度 °C（dumpsys battery 的 temperature 为 0.1°C 单位）。

        0 表示无温度传感器（电视盒子 / 无电池设备），返回 None 让界面显示「—」。
        """
        try:
            out = adb.shell("dumpsys battery")
            for line in out.splitlines():
                if "temperature:" in line:
                    v = line.split(":")[1].strip()
                    if v.replace(".", "").isdigit():
                        t = float(v) / 10.0
                        return t if t > 0 else None
        except Exception:
            pass
        return None

    def _parse_net(self, adb):
        """返回 (下行 KB/s, 上行 KB/s)。

        /proc/net/dev 每行：接收 8 列在前（cols[0]=rx_bytes），
        发送 8 列在后（cols[8]=tx_bytes）——原实现误把 tx 当下行。
        """
        try:
            out = adb.shell("cat /proc/net/dev")
            now = time.time()
            rx_total = tx_total = 0
            for line in out.splitlines():
                if ":" not in line:
                    continue
                name, data = line.split(":", 1)
                if name.strip() == "lo":
                    continue
                cols = data.split()
                if len(cols) >= 9 and cols[8].isdigit():
                    rx_total += int(cols[0])
                    tx_total += int(cols[8])
            if self._net_prev is not None:
                ptime, prx, ptx = self._net_prev
                dt = max(now - ptime, 0.001)
                rx = max((rx_total - prx) / dt / 1024, 0)
                tx = max((tx_total - ptx) / dt / 1024, 0)
                return rx, tx
            self._net_prev = (now, rx_total, tx_total)
        except Exception:
            pass
        return 0.0, 0.0

    def export_csv(self):
        if not self.history:
            self.main.banner.show_msg("暂无采样数据", "err", 4000)
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "导出 CSV",
            str(app_dir() / f"perf_{datetime.datetime.now():%Y%m%d_%H%M%S}.csv"),
            "CSV 文件 (*.csv)")
        if not path:
            return
        with open(path, "w", encoding="utf-8-sig", newline="") as f:
            f.write("时间,CPU%,内存%,电池%,下行KBps,上行KBps,存储占用%,温度°C\n")
            for row in self.history:
                ts, cpu, mem, batt, net, netup, disk, temp = row
                t_str = f"{temp:.1f}" if temp is not None else ""
                b_str = f"{batt:.0f}" if batt is not None else ""
                f.write(f"{ts:%Y-%m-%d %H:%M:%S},{cpu:.2f},{mem:.2f},"
                        f"{b_str},{net:.2f},{netup:.2f},{disk:.2f},{t_str}\n")
        self.main.banner.show_msg(f"CSV 已导出：{path}", "ok", 5000)


# ---------------------------------------------------------------- 远程控制页

class RoundRemote(QWidget):
    """圆形遥控盘：四向 + 中心 OK，支持点击与长按连发。

    以 QPainter 自绘，避免依赖字体符号；视觉上更接近真实遥控器。
    """

    key_pressed = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(190, 190)
        self.setCursor(Qt.PointingHandCursor)
        self._hover = ""
        self._pressed = ""
        self._timer = QTimer(self)
        self._timer.setInterval(150)
        self._timer.timeout.connect(self._repeat)
        self._armed = False

    def _hit(self, pos) -> str:
        k = self.width() / 300.0          # 视口按 300 设计，实际可缩小
        cx, cy = self.width() / 2, self.height() / 2
        dx, dy = pos.x() - cx, pos.y() - cy
        dist = math.hypot(dx, dy)
        if dist <= 48 * k:
            return "OK"
        if dist > 138 * k:
            return ""
        ang = math.degrees(math.atan2(dy, dx))
        if -135 <= ang < -45:
            return "UP"
        if -45 <= ang < 45:
            return "RIGHT"
        if 45 <= ang < 135:
            return "DOWN"
        return "LEFT"

    def mousePressEvent(self, e):
        hit = self._hit(e.position())
        if not hit:
            return
        self._pressed = hit
        self._hover = hit
        self._armed = hit != "OK"
        self.key_pressed.emit({"UP": "DPAD_UP", "DOWN": "DPAD_DOWN",
                               "LEFT": "DPAD_LEFT", "RIGHT": "DPAD_RIGHT",
                               "OK": "ENTER"}[hit])
        if self._armed:
            self._timer.start(420)
        self.update()

    def mouseMoveEvent(self, e):
        hit = self._hit(e.position())
        if hit != self._hover:
            self._hover = hit
            self.update()

    def mouseReleaseEvent(self, _e):
        self._pressed = ""
        self._armed = False
        self._timer.stop()
        self.update()

    def leaveEvent(self, _e):
        self._hover = ""
        self.update()

    def _repeat(self):
        if not self._armed or not self._pressed:
            self._timer.stop()
            return
        self._timer.setInterval(150)
        self.key_pressed.emit({"UP": "DPAD_UP", "DOWN": "DPAD_DOWN",
                               "LEFT": "DPAD_LEFT", "RIGHT": "DPAD_RIGHT"}[self._pressed])

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        # 统一按 300×300 的坐标系绘制，再整体缩放，缩小后线宽/字号等比变小
        p.scale(self.width() / 300.0, self.height() / 300.0)
        w = 300
        cx = cy = w / 2

        # 外圈：浅灰底盘 + 白色内盘
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#E8EDF4"))
        p.drawEllipse(QRectF(2, 2, w - 4, w - 4))
        p.setBrush(QColor("#FFFFFF"))
        p.drawEllipse(QRectF(18, 18, w - 36, w - 36))
        p.setPen(QPen(QColor("#DCE3EC"), 1))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(QRectF(18, 18, w - 36, w - 36))

        dirs = (
            ("UP", -90, "上"), ("RIGHT", 0, "右"),
            ("DOWN", 90, "下"), ("LEFT", 180, "左"),
        )
        for name, ang, _label in dirs:
            rad = math.radians(ang)
            bx = cx + math.cos(rad) * 88
            by = cy + math.sin(rad) * 88
            active = self._pressed == name or (not self._pressed and self._hover == name)
            bg = QColor("#DBEAFE") if active else QColor("#F4F7FB")
            p.setPen(QPen(QColor("#D5E0EF"), 1))
            p.setBrush(bg)
            p.drawEllipse(QPointF(bx, by), 34, 34)

            # 三角形箭头
            s = 10
            if name == "UP":
                tri = [QPointF(bx, by - s), QPointF(bx - s, by + s * .8),
                       QPointF(bx + s, by + s * .8)]
            elif name == "DOWN":
                tri = [QPointF(bx, by + s), QPointF(bx - s, by - s * .8),
                       QPointF(bx + s, by - s * .8)]
            elif name == "LEFT":
                tri = [QPointF(bx - s, by), QPointF(bx + s * .8, by - s),
                       QPointF(bx + s * .8, by + s)]
            else:
                tri = [QPointF(bx + s, by), QPointF(bx - s * .8, by - s),
                       QPointF(bx - s * .8, by + s)]
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#2563EB"))
            p.drawPolygon(QPolygonF(tri))

        # 中心 OK
        ok_active = self._pressed == "OK" or self._hover == "OK"
        p.setBrush(QColor("#1D4ED8") if ok_active else QColor("#2563EB"))
        p.setPen(Qt.NoPen)
        p.drawEllipse(QPointF(cx, cy), 46, 46)
        p.setPen(QColor("#FFFFFF"))
        f = QFont("Microsoft YaHei UI", 12, QFont.Bold)
        p.setFont(f)
        p.drawText(QRectF(cx - 46, cy - 46, 92, 92), Qt.AlignCenter, "OK")


class DpadButton(QPushButton):
    """遥控器方向键：用 QPainter 自绘三角形箭头。

    不依赖字体符号（◀ ▶ 在部分环境会显示为豆腐块）。
    """

    R = 11

    def __init__(self, direction: str, parent=None):
        super().__init__(parent)
        self.direction = direction
        self.setFixedSize(62, 62)
        self.setCursor(Qt.PointingHandCursor)
        self.setAutoRepeat(True)          # 长按连发
        self.setAutoRepeatDelay(420)
        self.setAutoRepeatInterval(160)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        rect = self.rect().adjusted(1, 1, -2, -2)
        if self.isDown():
            bg = QColor("#C3D6F5")
        elif self.underMouse():
            bg = QColor("#D7E3F8")
        else:
            bg = QColor("#E8EEF9")
        path = QPainterPath()
        path.addRoundedRect(rect, self.R, self.R)
        p.setPen(Qt.NoPen)
        p.setBrush(bg)
        p.drawPath(path)

        # 箭头三角形
        cx, cy = rect.center().x(), rect.center().y()
        s = 11
        if self.direction == "up":
            tri = QPolygonF([QPointF(cx, cy - s), QPointF(cx - s, cy + s * 0.8),
                              QPointF(cx + s, cy + s * 0.8)])
        elif self.direction == "down":
            tri = QPolygonF([QPointF(cx, cy + s), QPointF(cx - s, cy - s * 0.8),
                              QPointF(cx + s, cy - s * 0.8)])
        elif self.direction == "left":
            tri = QPolygonF([QPointF(cx - s, cy), QPointF(cx + s * 0.8, cy - s),
                              QPointF(cx + s * 0.8, cy + s)])
        else:
            tri = QPolygonF([QPointF(cx + s, cy), QPointF(cx - s * 0.8, cy - s),
                              QPointF(cx - s * 0.8, cy + s)])
        p.setBrush(QColor("#2563EB"))
        p.drawPolygon(tri)


class ControlPage(BasePage):
    """远程控制：遥控器 / 文件传输 / 显示与系统 / 自动化 四个 Tab。

    所有动作都落在 ADB 原语（input keyevent / input tap / monkey / am force-stop）上，
    不引入额外依赖；拆成 Tab 后每个面板在 1080 宽窗口下都能完整显示，无需横向滚动。
    """

    KEYS = (
        ("返回", "BACK"), ("主页", "HOME"), ("菜单", "MENU"), ("最近任务", "APP_SWITCH"),
        ("音量 −", "VOLUME_DOWN"), ("音量 +", "VOLUME_UP"),
        ("静音", "VOLUME_MUTE"), ("电源", "POWER"),
        ("播放/暂停", "MEDIA_PLAY_PAUSE"), ("快退", "MEDIA_REWIND"),
        ("快进", "MEDIA_FAST_FORWARD"), ("信息", "INFO"),
        ("频道 −", "CHANNEL_DOWN"), ("频道 +", "CHANNEL_UP"),
        ("上一个", "MEDIA_PREVIOUS"), ("下一个", "MEDIA_NEXT"),
    )

    def __init__(self, main):
        super().__init__(main)
        self._apps = []          # [(name, pkg)]
        self._macro_rec = False
        self._macro_buf = []

        root = add_page_header(self, "远程控制", "Remote Control")
        tabs = QTabWidget()
        tabs.setObjectName("FlatTabs")
        tabs.setDocumentMode(True)
        # 文档模式下 QTabBar 会按系统浅色调画一条基线，深色模式下成白线，关掉
        tabs.tabBar().setDrawBase(False)
        root.addWidget(tabs, 1)

        def _tab():
            w = QWidget()
            lay = QVBoxLayout(w)
            lay.setContentsMargins(0, 8, 0, 0)
            lay.setSpacing(12)
            return w, lay

        # ================= Tab 1：遥控器 + 文本推送 =================
        t_remote, remote_lay = _tab()
        remote = Card("遥控器")

        def mk_button(text, kind, handler, danger=False, red_icon=False):
            b = QPushButton(" " + text)   # 文字前留空：图标相对文字左移，窄窗口不被挤裁
            b.setObjectName("DangerButton" if danger else "SoftButton")
            b.setMinimumHeight(28)
            b.setIcon(key_icon(kind, "#B91C1C" if (danger or red_icon) else "#2563EB"))
            b.setIconSize(QSize(16, 16))
            b.setStyleSheet("QPushButton { padding:4px 6px; }")  # 收窄内边距，内容更宽松
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(handler)
            return b

        # 触屏联动：勾选后「上/下」键在注入 DPAD 的同时叠加滑动（触屏设备看内容用）
        self.chk_touch = QCheckBox("触屏联动（上/下键叠加滑动屏幕，触屏设备适用）")
        try:
            self.chk_touch.setChecked(bool(self.main.cfg["rc_touch_swipe"]))
        except Exception:
            self.chk_touch.setChecked(False)
        self.chk_touch.toggled.connect(
            lambda v: self.main.cfg.__setitem__("rc_touch_swipe", bool(v)))
        remote.add(self.chk_touch)

        rows = (
            (("上", "up", lambda: self.key_dir("DPAD_UP", "up")),
             ("下", "down", lambda: self.key_dir("DPAD_DOWN", "down")),
             ("左", "left", lambda: self.key("DPAD_LEFT")),
             ("右", "right", lambda: self.key("DPAD_RIGHT"))),
            (("确定", "ok", lambda: self.key("ENTER")),
             ("返回", "back", lambda: self.key("BACK")),
             ("主页", "home", lambda: self.key("HOME")),
             ("菜单", "menu", lambda: self.key("MENU"))),
            (("音量 −", "voldown", lambda: self.key("VOLUME_DOWN")),
             ("音量 +", "volup", lambda: self.key("VOLUME_UP")),
             ("静音", "mute", lambda: self.key("VOLUME_MUTE")),
             ("电源", "power", lambda: self.key("POWER"), True)),
            (("播放/暂停", "playpause", lambda: self.key("MEDIA_PLAY_PAUSE")),
             ("快退", "rew", lambda: self.key("MEDIA_REWIND")),
             ("快进", "ff", lambda: self.key("MEDIA_FAST_FORWARD")),
             ("信息", "info", lambda: self.key("INFO"))),
            (("最近任务", "recent", lambda: self.key("APP_SWITCH")),
             ("回桌面", "home", lambda: self.key("HOME")),
             ("打开设置", "settings", self.quick_open_settings),
             ("看前台", "eye", self.quick_show_activity)),
            (("清理后台", "clean", self.quick_clean_background),
             ("清理缓存", "cache", self.quick_trim_caches),
             ("唤醒", "wake", lambda: self.key("KEYCODE_WAKEUP")),
             ("休眠", "sleep", lambda: self.key("KEYCODE_SLEEP"), True)),
        )
        for row in rows:
            rl = QHBoxLayout()
            rl.setSpacing(6)
            for item in row:
                text, kind, handler = item[:3]
                red = bool(item[3]) if len(item) > 3 else False
                rl.addWidget(mk_button(text, kind, handler, red_icon=red))
            remote.add_layout(rl)

        self.quick_status = QLabel("")
        self.quick_status.setObjectName("Hint")
        self.quick_status.setWordWrap(True)
        self.quick_status.setVisible(False)
        remote.add(self.quick_status)
        remote_lay.addWidget(remote)

        # ---- 文本推送（遥控与文件传输之间）----
        text_card = Card("文本推送")
        trow = QHBoxLayout()
        self.text_input = QLineEdit()
        self.text_input.setObjectName("FieldInput")
        self.text_input.setPlaceholderText("账号 / 密码 / 链接 / MAC（仅英文数字与符号）")
        self.text_input.returnPressed.connect(self.send_text_current)
        send = QPushButton("推送")
        send.setObjectName("PrimaryButton")
        send.setFixedWidth(72)
        send.clicked.connect(self.send_text_current)
        trow.addWidget(self.text_input, 1)
        trow.addWidget(send)
        text_card.add_layout(trow)
        text_card.add(self._hint("通过 ADB 输入到设备当前焦点输入框；不支持中文。"))
        remote_lay.addWidget(text_card)
        remote_lay.addStretch(1)
        tabs.addTab(t_remote, "遥控器")

        # ================= Tab 2：文件传输 =================
        t_file, file_lay = _tab()
        self.file = FilePanel(main)
        self.embedded_pages = [self.file]
        file_lay.addWidget(self.file, 1)
        tabs.addTab(t_file, "文件传输")

        # ================= Tab 3：显示与系统 =================
        t_sys, sys_lay = _tab()

        display_card = Card("显示快捷设置")
        display_card.add(QLabel("调整设备屏幕亮度与方向，设置立即应用到当前连接的设备。"))
        display_row = QHBoxLayout()
        display_row.addWidget(self._field_label("亮度"))
        self.display_brightness = QSpinBox()
        self.display_brightness.setRange(0, 255)
        self.display_brightness.setValue(128)
        self.display_brightness.setSuffix(" / 255")
        self.display_brightness.setFixedWidth(118)
        display_row.addWidget(self.display_brightness)
        display_row.addSpacing(12)
        display_row.addWidget(self._field_label("方向"))
        self.display_rotation = QComboBox()
        for label, value in (("跟随自动旋转", "auto"), ("竖屏", "portrait"),
                             ("横屏", "landscape"), ("反向竖屏", "reverse")):
            self.display_rotation.addItem(label, value)
        display_row.addWidget(self.display_rotation, 1)
        self.btn_apply_display = QPushButton("应用设置")
        self.btn_apply_display.setObjectName("PrimaryButton")
        self.btn_apply_display.clicked.connect(self.apply_display_settings)
        display_row.addWidget(self.btn_apply_display)
        display_card.add_layout(display_row)
        sys_lay.addWidget(display_card)

        # ---- 当前前台应用（原「我的应用」面板精简：只保留前台操作） ----
        fg_card = Card("当前前台应用")
        fg_top = QHBoxLayout()
        fg_top.setSpacing(8)
        self.fg_pkg = QLabel("—")
        self.fg_pkg.setObjectName("InfoValue")
        self.fg_pkg.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.fg_pkg.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.fg_pkg.setMinimumWidth(80)
        fg_top.addWidget(self.fg_pkg, 1)
        self.btn_fg = QPushButton("刷新")
        self.btn_fg.setObjectName("GhostButton")
        self.btn_fg.clicked.connect(self.refresh_foreground)
        fg_top.addWidget(self.btn_fg)
        fg_card.add_layout(fg_top)
        self.fg_act = QLabel("—")
        self.fg_act.setVisible(False)

        fg_btns = QHBoxLayout()
        fg_btns.setSpacing(6)
        for text, fn, danger in (("结束进程", self.stop_foreground, False),
                                 ("清理数据", self.clear_foreground_data, True),
                                 ("卸载", self.uninstall_foreground, True),
                                 ("导出 APK", self.export_foreground_apk, False)):
            b = QPushButton(text)
            b.setObjectName("DangerButton" if danger else "SoftButton")
            b.setMinimumHeight(30)
            b.clicked.connect(fn)
            fg_btns.addWidget(b)
        fg_btns.addStretch(1)
        fg_card.add_layout(fg_btns)
        sys_lay.addWidget(fg_card)

        # 旧「我的应用」列表面板已并入「应用管理」页：保留隐藏表格兼容后台刷新逻辑
        self.app_table = QTableWidget(0, 3, self)
        self.app_table.setVisible(False)
        self._apps_panel_removed = True

        # ================= Tab 4：自动化（应用预设 + 按键宏） =================
        t_auto, auto_lay = _tab()

        # ---- 应用启动预设 ----
        preset = Card("应用启动预设")
        self.preset_table_tip = "勾选「随连接启动」：每次连上设备自动拉起该应用。"
        self.preset_table = QTableWidget(0, 3)
        self.preset_table.setHorizontalHeaderLabels(["名称", "包名", "随连接启动"])
        ph = self.preset_table.horizontalHeader()
        ph.setHighlightSections(False)
        ph.setSectionResizeMode(0, QHeaderView.Fixed)
        ph.setSectionResizeMode(1, QHeaderView.Stretch)
        ph.setSectionResizeMode(2, QHeaderView.Fixed)
        self.preset_table.setColumnWidth(0, 160)
        self.preset_table.setColumnWidth(2, 110)
        self.preset_table.verticalHeader().setVisible(False)
        self.preset_table.verticalHeader().setDefaultSectionSize(30)
        self.preset_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.preset_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.preset_table.setMinimumHeight(52)
        self.preset_table.setMaximumHeight(96)
        self.preset_table.itemChanged.connect(self._preset_checked)
        self.preset_table.cellDoubleClicked.connect(lambda *_: self.launch_preset())
        preset.add(self.preset_table)
        prow = QHBoxLayout()
        for text, fn, kind in (("添加（从已装应用选择）", self.add_preset, "PrimaryButton"),
                               ("立即启动", self.launch_preset, "SoftButton"),
                               ("删除", self.remove_preset, "GhostButton")):
            b = QPushButton(text)
            b.setObjectName(kind)
            b.setMinimumHeight(24)
            b.clicked.connect(fn)
            prow.addWidget(b)
        prow.addStretch(1)
        preset.add_layout(prow)
        preset_wrap = QWidget()
        preset_wrap.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        pcol = QVBoxLayout(preset_wrap)
        pcol.setContentsMargins(0, 0, 0, 0)
        pcol.addWidget(preset, 0, Qt.AlignTop)

        # ---- 按键宏 ----
        macro = Card("按键宏")
        self.macro_tip = "点「开始录制」，在遥控器上按键，再「停止并保存」；之后可原节奏回放。"
        self.macro_table = QTableWidget(0, 2)
        self.macro_table.setHorizontalHeaderLabels(["名称", "步数"])
        mh = self.macro_table.horizontalHeader()
        mh.setHighlightSections(False)
        mh.setSectionResizeMode(0, QHeaderView.Stretch)
        mh.setSectionResizeMode(1, QHeaderView.Fixed)
        self.macro_table.setColumnWidth(1, 72)
        self.macro_table.verticalHeader().setVisible(False)
        self.macro_table.verticalHeader().setDefaultSectionSize(28)
        self.macro_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.macro_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.macro_table.setMinimumHeight(52)
        self.macro_table.setMaximumHeight(96)
        self.macro_table.cellDoubleClicked.connect(lambda *_: self.play_macro())
        macro.add(self.macro_table)
        mrow = QHBoxLayout()
        self.btn_macro_rec = QPushButton("开始录制")
        self.btn_macro_rec.setObjectName("PrimaryButton")
        self.btn_macro_rec.clicked.connect(self.start_macro)
        self.btn_macro_save = QPushButton("停止并保存")
        self.btn_macro_save.setObjectName("SoftButton")
        self.btn_macro_save.setEnabled(False)
        self.btn_macro_save.clicked.connect(self.stop_macro)
        mrow.addWidget(self.btn_macro_rec)
        mrow.addWidget(self.btn_macro_save)
        for text, fn, kind in (("回放", self.play_macro, "SoftButton"),
                               ("删除", self.delete_macro, "GhostButton")):
            b = QPushButton(text)
            b.setObjectName(kind)
            b.setMinimumHeight(24)
            b.clicked.connect(fn)
            mrow.addWidget(b)
        macro.add_layout(mrow)
        self.macro_status = QLabel("尚未录制")
        self.macro_status.setObjectName("Hint")
        self.macro_status.setWordWrap(True)
        self.macro_status.setMinimumHeight(30)
        macro.add(self.macro_status)
        macro_wrap = QWidget()
        macro_wrap.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        mcol = QVBoxLayout(macro_wrap)
        mcol.setContentsMargins(0, 0, 0, 0)
        mcol.addWidget(macro, 0, Qt.AlignTop)
        self.preset_status = QLabel("共 0 个预设")
        self.preset_status.setObjectName("Hint")
        self.preset_status.setMinimumHeight(30)
        preset.add(self.preset_status)
        twin = QHBoxLayout()
        twin.setSpacing(12)
        twin.addWidget(preset_wrap, 1)
        twin.addWidget(macro_wrap, 1)
        auto_lay.addLayout(twin)
        auto_lay.addStretch(1)
        tabs.addTab(t_auto, "自动化")

        # ================= Tab 3 续：快捷操作宫格（彩色图标入口） =================
        quick = Card("快捷操作")
        quick_grid = QGridLayout()
        quick_grid.setSpacing(8)

        def tile(text, kind, color, fn):
            b = QPushButton(" " + text)
            b.setIcon(key_icon(kind, color))
            b.setIconSize(QSize(18, 18))
            b.setMinimumHeight(38)
            b.setCursor(Qt.PointingHandCursor)
            b.setObjectName("QuickTile")
            b.clicked.connect(fn)
            return b

        def go_capture():
            self.main.page("屏幕截取").capture()

        def go_record():
            self.main.page("屏幕录制")

        def go_touch():
            if not self.require_device():
                return
            TouchMirrorDialog(self.main).exec()

        tiles = (
            ("快速截屏", "ok", "#2563EB", go_capture),
            ("开始录屏", "playpause", "#DC2626", go_record),
            ("触控镜像", "remote", "#7C3AED", go_touch),
            ("唤醒屏幕", "wake", "#F59E0B", lambda: self.key("KEYCODE_WAKEUP")),
            ("立即休眠", "sleep", "#64748B", lambda: self.key("KEYCODE_SLEEP")),
            ("回到桌面", "home", "#16A34A", lambda: self.key("HOME")),
            ("清理后台", "clean", "#9333EA", self.quick_clean_background),
            ("音量 +", "volup", "#0EA5E9", lambda: self.key("VOLUME_UP")),
            ("静音切换", "mute", "#DB2777", lambda: self.key("VOLUME_MUTE")),
        )
        for i, (text, kind, color, fn) in enumerate(tiles):
            quick_grid.addWidget(tile(text, kind, color, fn), i // 4, i % 4)
        quick.add_layout(quick_grid)
        sys_lay.addWidget(quick)
        sys_lay.addStretch(1)
        tabs.insertTab(2, t_sys, "显示与系统")

        self.refresh_presets()
        self.refresh_macros()

    # ---------- 小工具 ----------
    @staticmethod
    def _field_label(text):
        lab = QLabel(text)
        lab.setObjectName("FieldLabel")
        return lab

    @staticmethod
    def _hint(text):
        lab = QLabel(text)
        lab.setObjectName("Hint")
        lab.setWordWrap(True)
        return lab

    def showEvent(self, e):
        super().showEvent(e)
        if getattr(self.main, "connected", False):
            QTimer.singleShot(200, self.refresh_foreground)
            QTimer.singleShot(400, self.refresh_apps)

    # ---------- 按键与输入 ----------
    def key(self, code, quiet=False):
        if not self.require_device():
            return
        self.adb.shell(f"input keyevent {code}")
        if getattr(self, "_macro_rec", False):
            now = time.time()
            gap = int((now - getattr(self, "_macro_last", now)) * 1000)
            self._macro_buf.append({"code": code, "gap": max(120, min(gap, 10000))})
            self._macro_last = now
            self.macro_status.setText(
                f"录制中：已记录 {len(self._macro_buf)} 步（点「停止并保存」结束）")
        if not quiet:
            self.main.banner.show_msg(f"已发送按键：{code}", "ok", 2000)

    def _screen_wh(self):
        """缓存设备分辨率（触屏联动 swipe 用）。取不到时回退 1080×1920。"""
        wh = getattr(self, "_cached_wh", None)
        if not wh:
            try:
                out = self.adb.shell("wm size")
                seg = out.strip().splitlines()[-1]
                wh = tuple(int(x) for x in seg.split(":")[1].strip().split("x"))
                if len(wh) != 2:
                    raise ValueError(out)
            except Exception:
                wh = (1080, 1920)
            self._cached_wh = wh
        return wh

    def key_dir(self, code, direction):
        """方向键：注入 DPAD；勾选「触屏联动」时叠加对应方向的滑动。

        手指上滑（y 大→小）= 内容上移 = 看下方 ≈ 「下」键；反之亦然。
        """
        if not self.require_device():
            return
        self.key(code, quiet=True)
        if getattr(self, "chk_touch", None) and self.chk_touch.isChecked():
            w, h = self._screen_wh()
            cx, y1, y2 = w // 2, int(h * 0.68), int(h * 0.32)
            if direction == "down":      # 下键 → 手指上滑，看下方内容
                self.adb.shell(f"input swipe {cx} {y1} {cx} {y2} 180")
                self.main.banner.show_msg("上/下键已联动滑动（触屏联动开启）", "ok", 2000)
            else:                         # 上键 → 手指下滑，看上方内容
                self.adb.shell(f"input swipe {cx} {y2} {cx} {y1} 180")
                self.main.banner.show_msg("上/下键已联动滑动（触屏联动开启）", "ok", 2000)
        else:
            self.main.banner.show_msg(f"已发送按键：{code}", "ok", 2000)

    def send_text_current(self):
        if not self.require_device():
            return
        text = self.text_input.text().strip()
        if not text:
            return
        self.send_text(text)
        self.main.banner.show_msg(f"已推送到设备输入框：{text[:24]}", "ok", 3000)

    def send_text(self, text):
        if text:
            safe = text.replace(" ", "%s").replace("'", "\\'")
            self.adb.shell(f"input text {safe}")

    def tap(self, x, y):
        self.adb.shell(f"input tap {x} {y}")

    # ---------- 前台进程 ----------
    def refresh_foreground(self):
        if not self.require_device():
            return
        self.btn_fg.setEnabled(False)

        def job():
            return self.adb.foreground_activity()

        def done(res):
            self.btn_fg.setEnabled(True)
            pkg, act = res
            self.fg_pkg.setText(pkg or "未获取")
            self.fg_act.setText(act or "—")
            self.fg_pkg.setToolTip(f"Activity：{act}" if act else "")

        self.worker(job, on_done=done,
                    on_fail=lambda e: (self.btn_fg.setEnabled(True),
                                       self.fg_pkg.setText(f"读取失败：{e}")))

    def _current_pkg(self):
        pkg = self.fg_pkg.text().strip()
        if not pkg or pkg.startswith("未") or pkg.startswith("读取失败"):
            QMessageBox.information(self, "提示", "请先点「刷新」读取前台应用。")
            return ""
        return pkg

    def stop_foreground(self):
        pkg = self._current_pkg()
        if not pkg or not self.require_device():
            return
        self.adb.shell(f"am force-stop {pkg}")
        self.main.banner.show_msg(f"已结束进程：{pkg}", "ok", 4000)
        QTimer.singleShot(500, self.refresh_foreground)

    def clear_foreground_data(self):
        pkg = self._current_pkg()
        if not pkg or not self.require_device():
            return
        if QMessageBox.warning(
                self, "确认清理数据",
                f"将清除 {pkg} 的全部本地数据（不可恢复）。\n\n确定继续？",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return

        def job():
            return self.adb.shell(f"pm clear {pkg}")

        self.worker(job, on_done=lambda out: (
            self.main.banner.show_msg((out or "已清理").strip()[:100], "ok", 5000),
            QTimer.singleShot(400, self.refresh_foreground)),
            on_fail=lambda e: self.main.banner.show_msg(f"清理失败：{e}", "err", 6000))

    def uninstall_foreground(self):
        pkg = self._current_pkg()
        if pkg:
            self._uninstall(pkg)

    def export_foreground_apk(self):
        pkg = self._current_pkg()
        if pkg:
            self._export_apk(pkg)

    # ---------- 第三方应用 ----------
    def refresh_apps(self):
        # The installed-app tools now live exclusively on AppPage.
        if getattr(self, "_apps_panel_removed", False):
            return
        if not self.require_device():
            return
        page = self.main.page("应用管理")
        labels = getattr(page, "_labels", {}) or {}

        def job():
            out = self.adb.shell("pm list packages -3")
            try:
                ps = self.adb.shell("ps")
            except Exception:
                ps = ""
            alive = {l.split()[-1] for l in ps.splitlines()[1:] if l.split()}
            try:
                fg = self.adb.foreground_activity()[0]
            except Exception:
                fg = ""
            rows = []
            for line in out.splitlines():
                line = line.strip()
                if not line.startswith("package:"):
                    continue
                pkg = line[len("package:"):].strip()
                path = ""
                for key, val in labels.items():
                    if key.startswith(pkg + "|"):
                        path = key.split("|", 1)[1]
                        break
                name = labels.get(f"{pkg}|{path}") or apk_stem(path) or pkg.rsplit(".", 1)[-1]
                if pkg == fg:
                    state = "前台"
                elif pkg in alive or any(a.startswith(pkg + ":") for a in alive):
                    state = "后台"
                else:
                    state = "未运行"
                rows.append((name, pkg, state))
            rows.sort(key=lambda r: r[0].lower())
            return rows

        def done(rows):
            self._apps = [(r[0], r[1]) for r in rows]
            table = self.app_table
            table.setRowCount(len(rows))
            table.setSortingEnabled(False)
            for i, (name, pkg, state) in enumerate(rows):
                it0 = SortableItem(name)
                it0.setToolTip(name)
                it1 = SortableItem(pkg)
                it1.setToolTip(pkg)
                it2 = SortableItem(state, {"前台": 0, "后台": 1, "未运行": 2}.get(state, 3))
                it2.setTextAlignment(Qt.AlignCenter)
                it2.setForeground(QColor({"前台": "#15803D",
                                          "后台": "#1D4ED8"}.get(state, "#94A3B8")))
                table.setItem(i, 0, it0)
                table.setItem(i, 1, it1)
                table.setItem(i, 2, it2)
            table.setSortingEnabled(True)

        self.worker(job, on_done=done,
                    on_fail=lambda e: self.main.banner.show_msg(
                        f"读取应用列表失败：{e}", "err"))

    def _selected_app_pkg(self):
        items = self.app_table.selectedItems()
        if not items:
            return ""
        return self.app_table.item(items[0].row(), 1).text().strip()

    def launch_selected_app(self):
        pkg = self._selected_app_pkg()
        if not pkg or not self.require_device():
            return
        out = self.adb.shell(f"monkey -p {pkg} -c android.intent.category.LAUNCHER 1")
        ok = "injected" in (out or "").lower()
        self.main.banner.show_msg(
            f"已打开 {pkg}" if ok else (out.strip()[:120] or "启动失败"),
            "ok" if ok else "err", 4000)
        if ok:
            QTimer.singleShot(600, self.refresh_foreground)

    def stop_selected_app(self):
        pkg = self._selected_app_pkg()
        if not pkg or not self.require_device():
            return
        self.adb.shell(f"am force-stop {pkg}")
        self.main.banner.show_msg(f"已停止 {pkg}", "ok", 4000)
        QTimer.singleShot(400, self.refresh_apps)

    def uninstall_selected_app(self):
        pkg = self._selected_app_pkg()
        if pkg:
            self._uninstall(pkg)

    def _uninstall(self, pkg):
        if not self.require_device():
            return
        if QMessageBox.warning(
                self, "确认卸载",
                f"确认卸载 {pkg}？\n该应用的本地数据将一并删除，且不可恢复。",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return

        def job():
            return self.adb.shell(f"pm uninstall {pkg}")

        def done(out):
            self.main.banner.show_msg((out or "卸载完成").strip()[:120], "ok", 6000)
            self.fg_pkg.setText("—")
            self.fg_act.setText("—")
            self.main.page("应用管理").refresh_list()
            self.refresh_apps()

        self.worker(job, on_done=done,
                    on_fail=lambda e: self.main.banner.show_msg(f"卸载失败：{e}", "err", 6000))

    def _export_apk(self, pkg):
        out = self.adb.shell(f"pm path {pkg}")
        paths = [ln.strip()[len("package:"):] for ln in out.splitlines()
                 if ln.strip().startswith("package:")]
        if not paths:
            QMessageBox.warning(self, "导出失败", "未找到该应用的 APK 路径。")
            return
        d = QFileDialog.getExistingDirectory(self, "选择 APK 保存目录")
        if not d:
            return
        self.main.set_busy(True, "导出 APK…")
        okn = 0
        for rp in paths:
            rc, _, _ = self.adb.pull(rp, str(Path(d) / Path(rp).name), timeout=300)
            okn += 1 if rc == 0 else 0
        self.main.set_busy(False)
        self.main.banner.show_msg(f"已导出 {okn}/{len(paths)} 个 APK 到 {d}",
                                  "ok" if okn else "err", 6000)

    # ---------- 应用预设 ----------
    def _presets(self):
        data = self.main.cfg["app_presets"] or []
        return [p for p in data if isinstance(p, dict) and p.get("pkg")]

    def refresh_presets(self):
        presets = self._presets()
        table = self.preset_table
        table.blockSignals(True)
        table.setRowCount(len(presets))
        for i, p in enumerate(presets):
            it0 = QTableWidgetItem(p.get("name") or p["pkg"])
            it1 = QTableWidgetItem(p["pkg"])
            it1.setToolTip(p["pkg"])
            it2 = QTableWidgetItem("")
            it2.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled)
            it2.setCheckState(Qt.Checked if p.get("autostart") else Qt.Unchecked)
            table.setItem(i, 0, it0)
            table.setItem(i, 1, it1)
            table.setItem(i, 2, it2)
        table.blockSignals(False)

    def _preset_checked(self, item):
        if item.column() != 2:
            return
        pkg = self.preset_table.item(item.row(), 1).text().strip()
        presets = self._presets()
        for p in presets:
            if p["pkg"] == pkg:
                p["autostart"] = item.checkState() == Qt.Checked
        self.main.cfg["app_presets"] = presets

    def add_preset(self):
        if not self._apps:
            self.refresh_apps()
            QMessageBox.information(self, "提示", "正在读取应用列表，请稍候再点「添加」。")
            return
        items = [f"{name}　·　{pkg}" for name, pkg in self._apps]
        choice, ok = QInputDialog.getItem(
            self, "选择要预设的应用", "已安装的第三方应用：", items, 0, False)
        if not ok or not choice:
            return
        name, pkg = [x.strip() for x in choice.split("　·　")]
        presets = [p for p in self._presets() if p["pkg"] != pkg]
        presets.append({"name": name, "pkg": pkg, "autostart": False})
        self.main.cfg["app_presets"] = presets
        self.refresh_presets()
        self.main.banner.show_msg(f"已添加预设：{name}", "ok", 4000)

    def remove_preset(self):
        items = self.preset_table.selectedItems()
        if not items:
            return
        pkg = self.preset_table.item(items[0].row(), 1).text().strip()
        if QMessageBox.question(self, "删除预设", f"删除 {pkg} 的预设？") != QMessageBox.Yes:
            return
        self.main.cfg["app_presets"] = [p for p in self._presets() if p["pkg"] != pkg]
        self.refresh_presets()

    def launch_preset(self):
        items = self.preset_table.selectedItems()
        if not items:
            QMessageBox.information(self, "提示", "请先在列表中选中一个预设。")
            return
        pkg = self.preset_table.item(items[0].row(), 1).text().strip()
        if not self.require_device():
            return
        out = self.adb.shell(f"monkey -p {pkg} -c android.intent.category.LAUNCHER 1")
        ok = "injected" in (out or "").lower()
        self.main.banner.show_msg(
            f"已拉起 {pkg}" if ok else (out.strip()[:120] or "启动失败"),
            "ok" if ok else "err", 5000)
        if ok:
            QTimer.singleShot(600, self.refresh_foreground)

    # ---------- 快捷操作 ----------
    def _mem_available(self):
        """可用内存：优先 MemAvailable；旧内核（如 Android 6 的 3.10）没有这一项，
        退回 MemFree + Cached，口径略保守但不会显示 0。"""
        free = cached = total = 0
        avail = 0
        try:
            for line in self.adb.shell("cat /proc/meminfo").splitlines():
                parts = line.split()
                if len(parts) < 2 or not parts[1].isdigit():
                    continue
                key, val = parts[0].rstrip(":"), int(parts[1]) * 1024
                if key == "MemAvailable":
                    avail = val
                elif key == "MemFree":
                    free = val
                elif key in ("Cached", "SReclaimable"):
                    cached += val
                elif key == "MemTotal":
                    total = val
        except Exception:
            pass
        if avail:
            return avail
        return min(total, free + cached) if total else free

    def quick_clean_background(self):
        """结束所有第三方应用的进程（跳过当前前台），并对比清理前后的可用内存。"""
        if not self.require_device():
            return
        self.quick_status.setText("正在清理后台应用…")

        def job():
            before = self._mem_available()
            try:
                fg = self.adb.foreground_activity()[0]
            except Exception:
                fg = ""
            out = self.adb.shell("pm list packages -3")
            pkgs = [l.strip()[len("package:"):] for l in out.splitlines()
                    if l.strip().startswith("package:")]
            done = 0
            for pkg in pkgs:
                if pkg == fg:
                    continue
                try:
                    self.adb.shell(f"am force-stop {pkg}", timeout=15)
                    done += 1
                except Exception:
                    pass
            return done, len(pkgs), fg, before, self._mem_available()

        def done(res):
            n, total, fg, before, after = res
            saved = max(0, after - before)
            skip = f"（跳过前台 {fg}）" if fg else ""
            self.quick_status.setText(
                f"已结束 {n}/{total} 个第三方应用{skip}；可用内存 "
                f"{before / 1073741824:.2f} → {after / 1073741824:.2f} GB"
                + (f"，释放 {saved / 1048576:.0f} MB" if saved else ""))

        self.worker(job, on_done=done,
                    on_fail=lambda e: self.quick_status.setText(f"清理失败：{e}"))

    def quick_trim_caches(self):
        if not self.require_device():
            return
        self.quick_status.setText("正在清理应用缓存…")

        def job():
            before = self._mem_available()
            out = self.adb.shell("pm trim-caches 999G", timeout=90)
            return out.strip(), before, self._mem_available()

        def done(res):
            out, before, after = res
            self.quick_status.setText(
                f"缓存清理完成（{out[:60] or '无输出'}）；可用内存 "
                f"{before / 1073741824:.2f} → {after / 1073741824:.2f} GB")

        self.worker(job, on_done=done,
                    on_fail=lambda e: self.quick_status.setText(f"清理缓存失败：{e}"))

    def apply_display_settings(self):
        """Apply user-selected brightness and orientation over the active ADB link."""
        if not self.require_device():
            return
        brightness = self.display_brightness.value()
        rotation = self.display_rotation.currentData()
        commands = [f"settings put system screen_brightness {brightness}"]
        if rotation == "auto":
            commands.extend(("settings put system accelerometer_rotation 1",))
        else:
            angle = {"portrait": 0, "landscape": 1, "reverse": 2}.get(rotation, 0)
            commands.extend(("settings put system accelerometer_rotation 0",
                             f"settings put system user_rotation {angle}"))
        try:
            for command in commands:
                self.adb.shell(command)
            self.quick_status.setText("屏幕亮度与方向设置已发送")
            self.main.banner.show_msg("显示设置已应用到设备", "ok", 4000)
        except Exception as exc:
            self.quick_status.setText(f"应用显示设置失败：{exc}")
            self.main.banner.show_msg(f"应用显示设置失败：{exc}", "err", 6000)

    def quick_mute(self):
        if not self.require_device():
            return
        self.adb.shell("input keyevent 164")
        self.quick_status.setText("已发送静音键（VOLUME_MUTE）")

    def quick_open_settings(self):
        if not self.require_device():
            return
        out = self.adb.shell("am start -a android.settings.SETTINGS")
        ok = "Error" not in out and "Exception" not in out
        self.quick_status.setText(
            "已在设备上打开系统设置" if ok else (out.strip()[:100] or "打开设置失败"))

    def quick_show_activity(self):
        if not self.require_device():
            return
        pkg, act = self.adb.foreground_activity()
        self.fg_pkg.setText(pkg or "未获取")
        self.fg_act.setText(act or "—")
        self.quick_status.setText(f"当前前台：{pkg or '未获取'}　{act or ''}".strip())

    # ---------- 按键宏 ----------
    def _macros(self):
        data = self.main.cfg["key_macros"] or []
        return [m for m in data if isinstance(m, dict) and m.get("steps")]

    def refresh_macros(self):
        rows = self._macros()
        table = self.macro_table
        table.setRowCount(len(rows))
        for i, m in enumerate(rows):
            it0 = QTableWidgetItem(m.get("name") or f"宏 {i + 1}")
            it1 = QTableWidgetItem(str(len(m["steps"])))
            it1.setTextAlignment(Qt.AlignCenter)
            table.setItem(i, 0, it0)
            table.setItem(i, 1, it1)
        self.macro_status.setText(
            "尚未录制。点「开始录制」后在遥控器上按键。" if not rows
            else f"已保存 {len(rows)} 个宏；选中后「回放」，双击行也可回放。")

    def start_macro(self):
        if not self.require_device():
            return
        self._macro_buf = []
        self._macro_rec = True
        self._macro_last = time.time()
        self.btn_macro_rec.setEnabled(False)
        self.btn_macro_save.setEnabled(True)
        self.macro_status.setText("录制中：请在遥控器上按键（方向键与功能键都会记录）…")

    def stop_macro(self):
        self._macro_rec = False
        self.btn_macro_rec.setEnabled(True)
        self.btn_macro_save.setEnabled(False)
        buf = getattr(self, "_macro_buf", [])
        if not buf:
            self.macro_status.setText("本次没有记录到按键")
            return
        name, ok = QInputDialog.getText(self, "保存按键宏",
                                        f"已记录 {len(buf)} 步，命名为：",
                                        text=f"宏 {len(self._macros()) + 1}")
        if not ok or not name.strip():
            self.macro_status.setText("已取消保存")
            return
        macros = self._macros()
        macros.append({"name": name.strip(), "steps": buf})
        self.main.cfg["key_macros"] = macros
        self.refresh_macros()

    def _selected_macro(self):
        items = self.macro_table.selectedItems()
        return -1 if not items else items[0].row()

    def play_macro(self):
        idx = self._selected_macro()
        if idx < 0:
            QMessageBox.information(self, "提示", "请先选择一个宏（单击该行）。")
            return
        if not self.require_device():
            return
        macro = self._macros()[idx]
        self._play_steps = list(macro["steps"])
        self._play_index = 0
        self.macro_status.setText(f"回放中：{macro.get('name')}")
        QTimer.singleShot(150, self._play_next)

    def _play_next(self):
        steps = getattr(self, "_play_steps", [])
        i = getattr(self, "_play_index", 0)
        if i >= len(steps):
            self.macro_status.setText(f"回放完成，共 {len(steps)} 步")
            return
        step = steps[i]
        self._play_index = i + 1
        try:
            self.key(step.get("code", "BACK"), quiet=True)
        except Exception as exc:
            self.macro_status.setText(f"回放失败：{exc}")
            return
        if self._play_index >= len(steps):
            self.macro_status.setText(f"回放完成，共 {len(steps)} 步")
            return
        gap = steps[self._play_index].get("gap", 400)
        QTimer.singleShot(max(120, min(int(gap), 10000)), self._play_next)

    def delete_macro(self):
        idx = self._selected_macro()
        if idx < 0:
            return
        macros = self._macros()
        name = macros[idx].get("name", "")
        if QMessageBox.question(self, "删除宏", f"删除「{name}」？") != QMessageBox.Yes:
            return
        macros.pop(idx)
        self.main.cfg["key_macros"] = macros
        self.refresh_macros()



# ---------------------------------------------------------------- 诊断采集页

def _logcat_line_ts(text):
    """解析 `logcat -v time` 行首的 `MM-DD HH:MM:SS.mmm`，返回 epoch 秒；无则 None。"""
    m = re.match(r"^(\d\d)-(\d\d)\s+(\d\d):(\d\d):(\d\d)\.(\d+)", text or "")
    if not m:
        return None
    try:
        now = datetime.datetime.now()
        mo, d, hh, mm, ss = (int(m.group(i)) for i in range(1, 6))
        ms = int((m.group(6) + "000")[:3])
        year = now.year
        try:
            t = datetime.datetime(year, mo, d, hh, mm, ss, ms * 1000)
        except ValueError:
            return None
        if t > now + datetime.timedelta(days=1):
            t = t.replace(year=year - 1)  # 跨年：12-31 的旧日志
        return t.timestamp()
    except Exception:
        return None


class DiagnosticsPage(BasePage):
    """诊断采集：顶部采集控制条 + 6 个 Tab（实时日志 / 终端 / 会话与报告 /
    应用调试 / 网络抓包 / 存储与固件），产物统一落到会话目录。"""

    line_signal = Signal(str)

    LEVELS = [
        ("全部日志", "all"),
        ("警告及以上", "warn"),
        ("仅错误", "error"),
        ("仅崩溃缓冲", "crash"),
    ]

    def __init__(self, main):
        super().__init__(main)
        self.line_signal.connect(self._append_line)
        self.proc = None
        self.cap_proc = None
        self._cap_tcpdump = ""
        self._cap_root_mode = ""
        self._since = None
        self.session_dir = None
        self.log_path = None
        self.bookmarks = []
        self._lines = []
        self._line_count = 0
        self._start_ts = None
        self._log_file = None
        self._model_cache = ""

        root = add_page_header(self, "诊断采集", "Diagnostics")
        hdr = self._page_header
        self.btn_open = QPushButton("打开会话目录")
        self.btn_open.setObjectName("GhostButton")
        self.btn_open.clicked.connect(self.open_dir)
        hdr.add_action(self.btn_open)
        self.btn_zip = QPushButton("打包 ZIP")
        self.btn_zip.setObjectName("SoftButton")
        self.btn_zip.clicked.connect(self.export_zip)
        hdr.add_action(self.btn_zip)
        self.btn_report = QPushButton("导出诊断报告")
        self.btn_report.setObjectName("PrimaryButton")
        self.btn_report.clicked.connect(self.export_report)
        hdr.add_action(self.btn_report)

        # ---- 顶部采集控制条（无标题卡，省一行高度） ----
        top = Card()
        top.v.setContentsMargins(14, 10, 14, 10)
        top.v.setSpacing(8)
        row1 = QHBoxLayout()
        row1.setSpacing(8)
        self.btn_start = QPushButton("开始采集")
        self.btn_start.setObjectName("PrimaryButton")
        self.btn_start.clicked.connect(self.toggle)
        self.btn_snap = QPushButton("一键快照")
        self.btn_snap.setObjectName("SoftButton")
        self.btn_snap.setToolTip("不持续采集，立即抓取一份完整现场：日志尾部 + 截图 + 系统快照 + 设备信息")
        self.btn_snap.clicked.connect(self.quick_snapshot)
        self.btn_bookmark = QPushButton("添加时间书签")
        self.btn_bookmark.setObjectName("GhostButton")
        self.btn_bookmark.clicked.connect(self.add_bookmark)
        self.btn_shot = QPushButton("截屏归档")
        self.btn_shot.setObjectName("GhostButton")
        self.btn_shot.clicked.connect(self.capture_screen)
        self.btn_repair_logd = QPushButton("重启日志服务")
        self.btn_repair_logd.setObjectName("GhostButton")
        self.btn_repair_logd.setToolTip(
            "旧款 Android 6 盒子执行过 logcat -c 后 logd 可能卡死；"
            "需要 root，重启 logd 后自动重新采集")
        self.btn_repair_logd.clicked.connect(self.repair_logd)
        row1.addWidget(self.btn_start)
        row1.addWidget(self.btn_snap)
        row1.addWidget(self.btn_bookmark)
        row1.addWidget(self.btn_shot)
        row1.addWidget(self.btn_repair_logd)
        row1.addStretch(1)
        self.lbl_lines = QLabel("已接收 0 行")
        self.lbl_lines.setObjectName("Hint")
        row1.addWidget(self.lbl_lines)
        top.add_layout(row1)

        row2 = QHBoxLayout()
        row2.setSpacing(8)
        lbl = QLabel("日志范围")
        lbl.setObjectName("FieldLabel")
        row2.addWidget(lbl)
        self.level_combo = QComboBox()
        for text, key in self.LEVELS:
            self.level_combo.addItem(text, key)
        self.level_combo.setFixedWidth(132)
        row2.addWidget(self.level_combo)
        self.only_new = QCheckBox("仅抓取新日志")
        self.only_new.setChecked(True)
        row2.addWidget(self.only_new)
        self.pause_scroll = QCheckBox("暂停滚动")
        row2.addWidget(self.pause_scroll)
        row2.addStretch(1)
        top.add_layout(row2)

        self.status = QLabel("尚未开始。采集会创建独立会话目录，日志实时写入并显示在下方。")
        self.status.setObjectName("Hint")
        self.status.setWordWrap(True)
        top.add(self.status)
        root.addWidget(top)

        # ---- 主 Tab：实时日志 / 终端 / 会话与报告 / 应用调试 / 网络抓包 / 存储与固件 ----
        self.log_tabs = QTabWidget()
        self.log_tabs.setObjectName("FlatTabs")
        self.log_tabs.setDocumentMode(True)
        self.log_tabs.tabBar().setDrawBase(False)
        root.addWidget(self.log_tabs, 1)

        def _tab():
            w = QWidget()
            lay = QVBoxLayout(w)
            lay.setContentsMargins(0, 8, 0, 0)
            lay.setSpacing(8)
            return w, lay

        # 1) 实时日志
        t_log, log_lay = _tab()
        self.lbl_live = QLabel("等待开始…")
        self.lbl_live.setObjectName("Hint")
        log_lay.addWidget(self.lbl_live)
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setObjectName("LogBox")
        self.log_view.setMaximumBlockCount(4000)
        self.log_view.setPlaceholderText(
            "点击【开始采集】后，设备日志会实时显示在这里；也可用【一键快照】抓取当前现场。")
        log_lay.addWidget(self.log_view, 1)
        self.log_tabs.addTab(t_log, "实时日志")

        # 2) 终端
        t_term, term_lay = _tab()
        trow = QHBoxLayout()
        self.cmd_edit = QLineEdit()
        self.cmd_edit.setObjectName("FieldInput")
        self.cmd_edit.setPlaceholderText("输入 shell 命令，例如 pm list packages -3")
        self.cmd_edit.returnPressed.connect(self.run_cmd)
        run = QPushButton("执行")
        run.setObjectName("GhostButton")
        run.clicked.connect(self.run_cmd)
        trow.addWidget(self.cmd_edit, 1)
        trow.addWidget(run)
        term_lay.addLayout(trow)
        self.term_view = QPlainTextEdit()
        self.term_view.setReadOnly(True)
        self.term_view.setObjectName("LogBox")
        term_lay.addWidget(self.term_view, 1)
        self.log_tabs.addTab(t_term, "终端")

        # 3) 会话与报告（会话信息 + 历史会话 并排）
        t_sess, sess_lay = _tab()
        srow = QHBoxLayout()
        srow.setSpacing(12)

        info = Card("会话信息")
        self.lbl_device = QLabel("设备：—")
        self.lbl_device.setObjectName("InfoValue")
        self.lbl_device.setWordWrap(True)
        self.lbl_dir = QLabel("目录：—")
        self.lbl_dir.setObjectName("Hint")
        self.lbl_dir.setWordWrap(True)
        self.lbl_elapsed = QLabel("时长：00:00:00")
        self.lbl_elapsed.setObjectName("Hint")
        info.add(self.lbl_device)
        info.add(self.lbl_dir)
        info.add(self.lbl_elapsed)
        info.add(self._hint("时间书签：在关键操作时点一下，报告与 ZIP 都会附带书签文件。"))
        self.bookmark_list = QListWidget()
        self.bookmark_list.setObjectName("HistoryList")   # 复用列表样式，深色模式才不会白底
        self.bookmark_list.setMinimumHeight(78)
        info.add(self.bookmark_list)
        srow.addWidget(info, 1)

        hist = Card("历史会话")
        hrow = QHBoxLayout()
        self.btn_hist_open = QPushButton("打开")
        self.btn_hist_open.setObjectName("GhostButton")
        self.btn_hist_open.clicked.connect(self.open_selected_history)
        self.btn_hist_del = QPushButton("删除")
        self.btn_hist_del.setObjectName("GhostButton")
        self.btn_hist_del.clicked.connect(self.delete_selected_history)
        hrow.addWidget(self.btn_hist_open)
        hrow.addWidget(self.btn_hist_del)
        hrow.addStretch(1)
        hist.add_layout(hrow)
        self.history = QListWidget()
        self.history.setObjectName("HistoryList")
        self.history.itemDoubleClicked.connect(lambda *_: self.open_selected_history())
        hist.add(self.history, 1)
        srow.addWidget(hist, 1)
        sess_lay.addLayout(srow, 1)
        self.log_tabs.addTab(t_sess, "会话与报告")

        # 4) 应用调试
        t_dbg, dbg_lay = _tab()
        dbg = Card("应用调试信息")
        dbg.add(self._hint("针对某个已安装应用，一次抓齐：包信息摘要、内存占用、进程状态、"
                           "该应用的日志与崩溃堆栈（结果写入当前会话目录）。"))
        self.app_combo = QComboBox()
        self.app_combo.setObjectName("FieldInput")
        self.app_combo.setMinimumHeight(34)
        self.app_combo.addItem("选择要调试的应用…", "")
        dbg.add(self.app_combo)
        drow = QHBoxLayout()
        self.btn_app_collect = QPushButton("抓取该应用调试信息")
        self.btn_app_collect.setObjectName("PrimaryButton")
        self.btn_app_collect.clicked.connect(self.collect_app_debug)
        reload_btn = QPushButton("刷新应用列表")
        reload_btn.setObjectName("GhostButton")
        reload_btn.clicked.connect(self.reload_app_combo)
        drow.addWidget(self.btn_app_collect, 1)
        drow.addWidget(reload_btn)
        dbg.add_layout(drow)
        self.lbl_app_status = QLabel("—")
        self.lbl_app_status.setObjectName("Hint")
        self.lbl_app_status.setWordWrap(True)
        dbg.add(self.lbl_app_status)
        dbg_lay.addWidget(dbg)
        dbg_lay.addStretch(1)
        self.log_tabs.addTab(t_dbg, "应用调试")

        # 5) 网络抓包
        t_cap, cap_lay = _tab()
        cap = Card("网络抓包")
        cap.add(self._hint("用设备端 tcpdump 抓真实流量，保存为 pcap（可用 Wireshark 打开）。"
                           "需要设备已 root 且自带 tcpdump；未 root 时抓包会被系统拒绝。"))
        self.cap_status = QLabel("尚未检测环境")
        self.cap_status.setObjectName("Hint")
        self.cap_status.setWordWrap(True)
        cap.add(self.cap_status)
        crow = QHBoxLayout()
        self.btn_cap_check = QPushButton("检测环境")
        self.btn_cap_check.setObjectName("GhostButton")
        self.btn_cap_check.clicked.connect(self.check_capture_env)
        self.btn_cap = QPushButton("开始抓包")
        self.btn_cap.setObjectName("PrimaryButton")
        self.btn_cap.clicked.connect(self.toggle_capture)
        crow.addWidget(self.btn_cap_check)
        crow.addWidget(self.btn_cap)
        crow.addStretch(1)
        cap.add_layout(crow)
        cap_lay.addWidget(cap)
        cap_lay.addStretch(1)
        self.log_tabs.addTab(t_cap, "网络抓包")

        # 6) 存储健康 / 固件备份（对标开心电视助手，需 root）
        t_emmc, emmc_lay = _tab()
        emmc = Card("存储健康 / 固件备份（需 root）")
        emmc.add(self._hint(
            "存储健康读取 eMMC 寿命/容量/CID（UFS 设备不支持）；固件备份用 dd 导出"
            "所选分区到电脑（过程中请勿断开设备，大分区耗时较长）。"))
        erow = QHBoxLayout()
        self.btn_emmc = QPushButton("检测存储健康")
        self.btn_emmc.setObjectName("PrimaryButton")
        self.btn_emmc.clicked.connect(self.check_emmc_health)
        erow.addWidget(self.btn_emmc)
        erow.addStretch(1)
        emmc.add_layout(erow)
        self.lbl_emmc = QLabel("—")
        self.lbl_emmc.setObjectName("Hint")
        self.lbl_emmc.setWordWrap(True)
        emmc.add(self.lbl_emmc)

        brow = QHBoxLayout()
        self.btn_part_scan = QPushButton("扫描分区")
        self.btn_part_scan.setObjectName("GhostButton")
        self.btn_part_scan.clicked.connect(self.scan_partitions)
        brow.addWidget(self.btn_part_scan)
        self.part_combo = QComboBox()
        self.part_combo.setObjectName("FieldInput")
        self.part_combo.setMinimumHeight(32)
        self.part_combo.setMinimumWidth(200)
        self.part_combo.addItem("（先扫描分区表）", None)
        brow.addWidget(self.part_combo, 1)
        self.btn_backup = QPushButton("备份所选分区")
        self.btn_backup.setObjectName("DangerButton")
        self.btn_backup.clicked.connect(self.backup_partition)
        brow.addWidget(self.btn_backup)
        emmc.add_layout(brow)
        self.lbl_backup = QLabel("备份输出到保存目录下 firmware_backup/ 子目录。")
        self.lbl_backup.setObjectName("Hint")
        self.lbl_backup.setWordWrap(True)
        emmc.add(self.lbl_backup)
        emmc_lay.addWidget(emmc)
        emmc_lay.addStretch(1)
        self.log_tabs.addTab(t_emmc, "存储与固件")

        self.timer = QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self._tick)
        self._reload_history()
        self.reload_app_combo()

    @staticmethod
    def _hint(text):
        lab = QLabel(text)
        lab.setObjectName("Hint")
        lab.setWordWrap(True)
        return lab

    # ---------- 基本信息 ----------
    def _device_label(self):
        if getattr(self, "_model_cache", ""):
            return self._model_cache
        try:
            page = self.main.page("设备信息")
            model = page.fields.get("设备型号 / 名称")
            if model and model.text() not in ("", "—"):
                self._model_cache = model.text()
                return self._model_cache
        except Exception:
            pass
        try:
            out = self.adb.shell("getprop ro.product.model", timeout=6).strip()
            if out:
                self._model_cache = out
                return out
        except Exception:
            pass
        return self.main.serial or "device"

    def _level_key(self):
        return self.level_combo.currentData() or "all"

    def _level_text(self):
        return self.level_combo.currentText()

    def showEvent(self, e):
        super().showEvent(e)
        if getattr(self.main, "connected", False) and self.app_combo.count() <= 1:
            QTimer.singleShot(300, self.reload_app_combo)

    # ---------- 会话目录 ----------
    def _new_session(self):
        name = sanitize_filename(self._device_label(), 40)
        stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        path = app_subdir("diagnostics") / f"{name}_{stamp}"
        try:
            path.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            QMessageBox.warning(self, "创建目录失败", str(exc))
            return None
        self.session_dir = path
        self.bookmarks = []
        self.bookmark_list.clear()
        self._lines = []
        self._line_count = 0
        self.lbl_lines.setText("已接收 0 行")
        self.lbl_device.setText(f"设备：{self._device_label()}（{self.main.serial}）")
        self.lbl_dir.setText(f"目录：{path}")
        return path

    def _reload_history(self):
        self.history.clear()
        try:
            base = app_subdir("diagnostics")
            dirs = [d for d in base.iterdir() if d.is_dir()]
            dirs.sort(key=lambda d: d.stat().st_mtime, reverse=True)
        except Exception:
            return
        for d in dirs[:20]:
            try:
                files = [f for f in d.iterdir() if f.is_file()]
                n = len(files)
                size = sum(f.stat().st_size for f in files)
            except Exception:
                n, size = 0, 0
            it = QListWidgetItem(f"{d.name}　·　{n} 个文件 · {human_size(size)}")
            it.setData(Qt.UserRole, str(d))
            it.setToolTip(str(d))
            self.history.addItem(it)

    def _selected_history(self):
        it = self.history.currentItem()
        return it.data(Qt.UserRole) if it else ""

    def open_selected_history(self):
        path = self._selected_history()
        if path and Path(path).exists():
            try:
                os.startfile(path)
            except Exception as exc:
                QMessageBox.warning(self, "打开失败", str(exc))

    def delete_selected_history(self):
        path = self._selected_history()
        if not path:
            return
        if QMessageBox.question(
                self, "删除会话", f"删除该会话目录及其全部文件？\n{path}") != QMessageBox.Yes:
            return
        try:
            shutil.rmtree(path, ignore_errors=True)
        except Exception as exc:
            QMessageBox.warning(self, "删除失败", str(exc))
        if self.session_dir and str(self.session_dir) == path:
            self.session_dir = None
            self.lbl_dir.setText("目录：—")
        self._reload_history()

    # ---------- 采集 ----------
    def toggle(self):
        if self.proc:
            self.stop()
        else:
            self.start()

    def _logcat_args(self, tail=False):
        key = self._level_key()
        if key == "crash":
            return ["logcat", "-b", "crash", "-v", "time"]
        args = ["logcat", "-v", "time"]
        if tail:
            # 缓冲积压严重时（实测电视 8Mb/107292 行旧日志），无 -T 的流式
            # logcat 从缓冲头开始吐，几十秒都追不上实时；-T 50 从末尾 50 行
            # 开始并持续跟随，配合 _since 本地时间过滤即可只看新日志。
            args += ["-T", "50"]
        if key == "warn":
            args.append("*:W")
        elif key == "error":
            args.append("*:E")
        return args

    def start(self):
        if not self.require_device():
            return
        if not self._new_session():
            return
        self.log_path = self.session_dir / "logcat.txt"
        try:
            self._log_file = open(self.log_path, "w", encoding="utf-8")
        except OSError as exc:
            QMessageBox.warning(self, "创建日志失败", str(exc))
            return
        self._start_ts = time.time()
        self.log_view.clear()
        self.log_tabs.setCurrentIndex(0)
        self._append_line(
            f"===== 采集开始 {datetime.datetime.now():%Y-%m-%d %H:%M:%S}　"
            f"设备 {self._device_label()}（{self.main.serial}）　"
            f"范围：{self._level_text()} =====")
        # 「仅显示新日志」改为本地按时间戳过滤，不再下发 `logcat -c`：
        # 实测 Android 6 电视盒子执行 `logcat -c` 会一直不返回，并把设备端
        # logd 卡死（之后任何 logcat 读取都挂起，直到重启 logd 或设备）。
        self._since = None
        if self.only_new.isChecked() and self._level_key() != "crash":
            # 必须用设备端时间做基准：电视/盒子重启后 RTC 可能与电脑差几十分钟，
            # 用电脑 time.time() 会把所有设备日志误判为「旧日志」全部过滤掉
            # （实测电视 07:00、电脑 07:55 → 实时采集 0 行）。
            dev_ts = None
            try:
                out = self.adb.shell("date +%s", timeout=6).strip()
                if out.isdigit():
                    dev_ts = int(out)
            except Exception:
                pass
            self._since = (dev_ts if dev_ts is not None else time.time()) - 1.0
        tail = self._since is not None
        try:
            si = AdbClient._startupinfo()
            cmd_args = self._logcat_args(tail=tail)
            self.proc = subprocess.Popen(
                [self.adb.adb_path] + self.adb._s(cmd_args),
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                startupinfo=si, bufsize=0,
            )
            if tail:
                # 极老设备（Android 4.x）不支持 -T：立刻退出时回退到无 -T 参数
                time.sleep(0.35)
                if self.proc.poll() is not None:
                    err = ""
                    try:
                        err = self.proc.stdout.read().decode("utf-8", "replace")
                    except Exception:
                        pass
                    if "unknown option" in err.lower() or "unrecognized" in err.lower():
                        self.proc = subprocess.Popen(
                            [self.adb.adb_path] + self.adb._s(self._logcat_args()),
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            startupinfo=si, bufsize=0,
                        )
        except Exception as exc:
            self.proc = None
            self._close_log()
            QMessageBox.warning(self, "启动失败", f"logcat 启动失败：{exc}")
            return
        import threading
        threading.Thread(target=self._reader, daemon=True).start()
        self.btn_start.setText("停止采集")
        self.btn_start.setObjectName("GhostButton")
        self.btn_start.style().unpolish(self.btn_start)
        self.btn_start.style().polish(self.btn_start)
        self.timer.start()
        self.lbl_elapsed.setText("时长：00:00:00")
        self.status.setText(
            f"采集中：{self._level_text()} → logcat.txt。"
            "日志在下方实时滚动；设备空闲时可能暂时没有新日志。"
            "若出现「logcat read failure」，多为设备端日志守护进程限制，可改用「终端」运行 logcat。")
        self.main.banner.show_msg(f"诊断采集已开始：{self.session_dir}", "ok", 5000)
        self._collect_env(self.session_dir, quiet=True)
        self._reload_history()

    def _reader(self):
        proc = self.proc
        failures = 0
        while proc and proc.stdout:
            try:
                line = proc.stdout.readline()
            except Exception:
                break
            if not line:
                break
            text = line.decode("utf-8", errors="replace").rstrip()
            # 部分设备（实测 Android 9 盒子）清空缓冲区后会出现 "logcat read failure"，
            # 该行没有诊断价值，也不应终止采集：记一次容错，连续多次再提示。
            if "logcat read failure" in text.lower():
                failures += 1
                if failures == 1:
                    self.line_signal.emit("logcat read failure：设备日志读取被拒绝，已自动重试")
                continue
            if self._since is not None:
                ts = _logcat_line_ts(text)
                if ts is not None and ts < self._since:
                    continue  # 开始采集前的历史缓冲，按「只看新日志」跳过
            self._lines.append(text)
            if len(self._lines) > 20000:
                del self._lines[:5000]
            try:
                if self._log_file:
                    self._log_file.write(text + "\n")
                    self._log_file.flush()
            except Exception:
                pass
            self.line_signal.emit(text)

    def _append_line(self, text):
        self.log_view.appendPlainText(text)
        self._line_count += 1
        if not self.pause_scroll.isChecked():
            sb = self.log_view.verticalScrollBar()
            sb.setValue(sb.maximum())
        if self._line_count % 10 == 0 or self._line_count < 3:
            self.lbl_lines.setText(f"已接收 {self._line_count} 行")
            self.lbl_live.setText(f"实时接收中 · {self._line_count} 行")

    def _tick(self):
        if not self._start_ts:
            return
        sec = int(time.time() - self._start_ts)
        self.lbl_elapsed.setText(
            f"时长：{sec // 3600:02d}:{sec % 3600 // 60:02d}:{sec % 60:02d}")
        if self.proc and self._line_count <= 1 and sec >= 5:
            if sec >= 12:
                self.lbl_live.setText(
                    "设备日志服务无响应：旧款 Android 6 盒子 logcat 可能卡死，"
                    "可点上方【重启日志服务】一键修复（需 root），或重启设备")
                self.btn_repair_logd.setObjectName("SoftButton")
                self.btn_repair_logd.style().unpolish(self.btn_repair_logd)
                self.btn_repair_logd.style().polish(self.btn_repair_logd)
                if sec == 12:
                    self.main.banner.show_msg(
                        "设备日志无输出，可点【重启日志服务】修复卡死的 logd", "warn", 9000)
            else:
                self.lbl_live.setText("实时接收中 · 设备暂无新日志（可操作设备触发）")

    def repair_logd(self):
        """一键重启设备端 logd（Android 6 盒子 logcat -c 卡死后的兜底修复）。

        用 v1.17.1 的 _is_root/_root_cmd 三模式（shell / su / su0），
        重启成功后若原本正在采集则自动重新开始。
        """
        if not self.require_device():
            return
        was_running = bool(self.proc)
        if was_running:
            self.stop()
        self.btn_repair_logd.setEnabled(False)
        adb, serial = self.adb, self.main.serial
        self.status.setText("正在重启设备日志服务（stop logd; sleep 1; start logd）…")

        def job():
            rooted, mode = _is_root(adb, serial)
            if not rooted:
                raise RuntimeError("设备未 root，无法重启 logd；请重启设备恢复日志服务。")
            return _root_sh(adb, serial, mode, "stop logd; sleep 1; start logd")[:200]

        def _reset_btn():
            self.btn_repair_logd.setEnabled(True)
            self.btn_repair_logd.setObjectName("GhostButton")
            self.btn_repair_logd.style().unpolish(self.btn_repair_logd)
            self.btn_repair_logd.style().polish(self.btn_repair_logd)

        def done(_out):
            _reset_btn()
            self.lbl_live.setText("设备日志服务已重启")
            self.status.setText("logd 已重启；" + (
                "正在自动重新采集…" if was_running else "现在可重新开始采集。"))
            self.main.banner.show_msg("设备日志服务已重启", "ok", 6000)
            if was_running:
                QTimer.singleShot(1500, self.start)

        def fail(e):
            _reset_btn()
            self.status.setText(f"重启日志服务失败：{e}")
            self.main.banner.show_msg(f"重启日志服务失败：{e}", "err", 9000)

        self.worker(job, on_done=done, on_fail=fail)

    def stop(self):
        if self.proc:
            try:
                self.proc.terminate()
                self.proc.wait(timeout=3)
            except Exception:
                try:
                    self.proc.kill()
                except Exception:
                    pass
            self.proc = None
        self.timer.stop()
        self._close_log()
        self.btn_start.setText("开始采集")
        self.btn_start.setObjectName("PrimaryButton")
        self.btn_start.style().unpolish(self.btn_start)
        self.btn_start.style().polish(self.btn_start)
        self.lbl_live.setText(f"已停止 · 共 {self._line_count} 行")
        self.status.setText(
            f"采集已停止，共 {self._line_count} 行。"
            "可导出诊断报告、打包 ZIP，或继续截屏归档。")

    def _close_log(self):
        try:
            if self._log_file:
                self._log_file.close()
        except Exception:
            pass
        self._log_file = None

    def run_cmd(self):
        if not self.require_device():
            return
        cmd = self.cmd_edit.text().strip()
        if not cmd:
            return
        self.term_view.appendPlainText(f"$ {cmd}")

        def job():
            return self.adb.shell(cmd, timeout=60)

        self.worker(job, on_done=lambda out: self.term_view.appendPlainText(out or "（无输出）"),
                    on_fail=lambda e: self.term_view.appendPlainText(f"错误：{e}"))

    # ---------- 采集内容 ----------
    def add_bookmark(self):
        if not self.session_dir or not self._start_ts:
            QMessageBox.information(self, "提示", "请先开始采集。")
            return
        note, ok = QInputDialog.getText(self, "添加时间书签", "备注（可留空）：")
        if not ok:
            return
        sec = int(time.time() - self._start_ts)
        text = (f"[{sec // 3600:02d}:{sec % 3600 // 60:02d}:{sec % 60:02d}] "
                f"行 {len(self._lines)}  {note.strip()}")
        self.bookmarks.append(text)
        self.bookmark_list.addItem(text)
        try:
            with open(self.session_dir / "bookmarks.txt", "a", encoding="utf-8") as f:
                f.write(text + "\n")
        except Exception:
            pass

    def _grab_screenshot(self, dst):
        rc, out, err = self.adb.run(
            self.adb._s(["exec-out", "screencap", "-p"]), timeout=40, binary=True)
        if rc == 0 and out.startswith(b"\x89PNG"):
            Path(dst).write_bytes(out)
            return True, ""
        remote = "/sdcard/_adbtool_diag.png"
        self.adb.shell(f"screencap -p {remote}")
        rc2, _, err2 = self.adb.pull(remote, str(dst), timeout=60)
        self.adb.shell(f"rm -f {remote}")
        if rc2 == 0 and Path(dst).exists() and Path(dst).stat().st_size > 0:
            return True, ""
        return False, (err or err2 or "截屏失败").strip()[:160]

    def capture_screen(self):
        if not self.require_device():
            return
        if not self.session_dir:
            if QMessageBox.question(
                    self, "尚未开始采集", "当前没有采集会话，是否先创建会话？") != QMessageBox.Yes:
                return
            if not self._new_session():
                return
        shots = list(self.session_dir.glob("screen_*.png"))
        dst = self.session_dir / f"screen_{len(shots) + 1:02d}.png"
        self.status.setText("正在截屏…")

        def job():
            return self._grab_screenshot(dst)

        def done(res):
            ok, msg = res
            self.status.setText(f"已归档截图：{dst.name}" if ok else f"截屏失败：{msg}")
            self.main.banner.show_msg(
                f"截图已归档：{dst.name}" if ok else f"截屏失败：{msg}",
                "ok" if ok else "err", 5000)

        self.worker(job, on_done=done,
                    on_fail=lambda e: self.status.setText(f"截屏失败：{e}"))

    def _collect_env(self, path, quiet=False):
        def job():
            props = self.adb.getprop_all()
            chunks = []
            for title, cmd in (("电池状态", "dumpsys battery"),
                               ("屏幕与锁屏", "dumpsys window"),
                               ("存储用量", "df"),
                               ("运行中的前台", "dumpsys activity activities")):
                try:
                    out = self.adb.shell(cmd, timeout=40)
                except Exception as exc:
                    out = f"（读取失败：{exc}）"
                chunks.append(f"===== {title} =====\n{out.strip()}\n")
            info = {
                "captured_at": datetime.datetime.now().isoformat(timespec="seconds"),
                "serial": self.main.serial,
                "model": props.get("ro.product.model", ""),
                "brand": props.get("ro.product.brand", ""),
                "android": props.get("ro.build.version.release", ""),
                "sdk": props.get("ro.build.version.sdk", ""),
                "build": props.get("ro.build.display.id", ""),
                "abi": props.get("ro.product.cpu.abi", ""),
                "props": props,
            }
            return info, "\n".join(chunks)

        def done(res):
            info, chunks = res
            try:
                (path / "device.json").write_text(
                    json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")
                (path / "环境快照.txt").write_text(chunks, encoding="utf-8")
            except Exception:
                pass
            if not quiet:
                self.status.setText(f"已采集设备现场快照：{path.name}")

        self.worker(job, on_done=done,
                    on_fail=lambda e: self.status.setText(f"采集设备快照失败：{e}"))

    def quick_snapshot(self):
        if not self.require_device():
            return
        if self.proc:
            self.stop()
        if not self._new_session():
            return
        path = self.session_dir
        self.status.setText("正在抓取现场快照…")
        self.lbl_live.setText("快照采集中…")

        def job():
            tail = self.adb.logcat_snapshot(3.0)
            (path / "logcat.txt").write_text(tail, encoding="utf-8")
            ok, err = self._grab_screenshot(path / "screen_01.png")
            return len(tail.splitlines()), ok, err

        def done(res):
            lines, shot_ok, err = res
            self._collect_env(path, quiet=True)
            self.lbl_live.setText(f"快照完成 · 日志 {lines} 行")
            self.status.setText(
                f"快照已生成：{path}（日志尾部 {lines} 行"
                + ("、截图 1 张" if shot_ok else f"、截图失败：{err}") + "、设备快照、device.json）")
            self.main.banner.show_msg(f"现场快照已保存：{path.name}", "ok", 6000)
            self._reload_history()

        self.worker(job, on_done=done,
                    on_fail=lambda e: self.status.setText(f"快照失败：{e}"))

    # ---------- 应用调试信息 ----------
    def reload_app_combo(self):
        if not getattr(self.main, "connected", False):
            return
        page = self.main.page("应用管理")
        labels = getattr(page, "_labels", {}) or {}

        def job():
            out = self.adb.shell("pm list packages -3")
            rows = []
            for line in out.splitlines():
                line = line.strip()
                if not line.startswith("package:"):
                    continue
                pkg = line[len("package:"):].strip()
                path = ""
                for key in labels:
                    if key.startswith(pkg + "|"):
                        path = key.split("|", 1)[1]
                        break
                name = labels.get(f"{pkg}|{path}") or apk_stem(path) or pkg.rsplit(".", 1)[-1]
                rows.append((name, pkg))
            rows.sort(key=lambda r: r[0].lower())
            return rows

        def done(rows):
            self.app_combo.clear()
            for name, pkg in rows:
                self.app_combo.addItem(f"{name}　·　{pkg}", pkg)
            if not rows:
                self.app_combo.addItem("（未读取到第三方应用）", "")

        self.worker(job, on_done=done,
                    on_fail=lambda e: self.lbl_app_status.setText(f"读取应用列表失败：{e}"))

    def collect_app_debug(self):
        if not self.require_device():
            return
        pkg = self.app_combo.currentData()
        if not pkg:
            QMessageBox.information(self, "提示", "请先选择一个应用。")
            return
        if not self.session_dir:
            if not self._new_session():
                return
        base = self.session_dir / f"app_{pkg}"
        try:
            base.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            QMessageBox.warning(self, "创建目录失败", str(exc))
            return
        self.lbl_app_status.setText(f"正在抓取 {pkg} 的调试信息…")
        self.btn_app_collect.setEnabled(False)

        def job():
            adb = self.adb
            files = {}
            files["dumpsys_package.txt"] = adb.shell(f"dumpsys package {pkg}", timeout=60)
            files["meminfo.txt"] = adb.shell(f"dumpsys meminfo {pkg}", timeout=60)
            files["process.txt"] = adb.shell("ps", timeout=20)
            pid = ""
            for line in files["process.txt"].splitlines()[1:]:
                parts = line.split()
                if len(parts) >= 2 and parts[-1] == pkg:
                    pid = parts[1]
                    break
            raw = adb.logcat_snapshot(3.0)
            log = "\n".join(
                l for l in raw.splitlines()
                if pkg in l or (pid and f"({pid})" in l) or (pid and f" {pid} " in l))
            files["logcat.txt"] = log or "（本次抓取窗口内该应用无日志输出）"
            crash = adb.logcat_snapshot(1.5, extra=["-b", "crash"])
            files["crash.txt"] = "\n".join(
                l for l in crash.splitlines() if pkg in l) or "（该应用无崩溃记录）"
            for name, text in files.items():
                (base / name).write_text(text, encoding="utf-8")

            summary = self._app_summary(pkg, files["dumpsys_package.txt"], pid)
            (base / "summary.md").write_text(summary, encoding="utf-8")
            return pkg, pid, len(log.splitlines()), summary

        def done(res):
            pkg, pid, n, summary = res
            self.btn_app_collect.setEnabled(True)
            self.lbl_app_status.setText(
                f"已保存 app_{pkg}："
                + (f"进程 {pid}，" if pid else "未在运行，")
                + f"日志 {n} 行，含包信息 / 内存 / 进程 / 崩溃记录。")
            self.main.banner.show_msg(f"应用调试信息已保存：app_{pkg}", "ok", 6000)
            self._reload_history()

        self.worker(job, on_done=done,
                    on_fail=lambda e: (self.btn_app_collect.setEnabled(True),
                                       self.lbl_app_status.setText(f"抓取失败：{e}")))

    @staticmethod
    def _app_summary(pkg, dump, pid):
        def find(pattern, default="—"):
            m = re.search(pattern, dump or "")
            return m.group(1).strip() if m else default

        version = find(r"versionName=(\S+)")
        code = find(r"versionCode=(\d+)")
        uid = find(r"userId=(\d+)")
        data_dir = find(r"dataDir=(\S+)")
        return "\n".join([
            f"# 应用调试摘要 · {pkg}",
            "",
            f"- 抓取时间：{datetime.datetime.now():%Y-%m-%d %H:%M:%S}",
            f"- 版本：{version}（versionCode {code}）",
            f"- UID：{uid}",
            f"- 数据目录：{data_dir}",
            f"- 进程号：{pid or '未运行'}",
            "",
            "## 文件说明",
            "",
            "| 文件 | 内容 |",
            "|---|---|",
            "| dumpsys_package.txt | 包信息（权限、组件、签名、安装路径） |",
            "| meminfo.txt | 内存占用明细 |",
            "| process.txt | 全设备进程快照 |",
            "| logcat.txt | 该应用相关日志（按 PID 过滤） |",
            "| crash.txt | 该应用的崩溃记录 |",
            "",
        ])

    # ---------- 网络抓包 ----------
    def check_capture_env(self):
        if not self.require_device():
            return
        self.cap_status.setText("正在检测设备端 tcpdump…")

        def job():
            adb = self.adb
            path = ""
            for p in ("/system/xbin/tcpdump", "/system/bin/tcpdump",
                      "/data/local/tmp/tcpdump"):
                out = adb.shell(f"ls {p} 2>/dev/null", timeout=10).strip()
                if out.endswith("tcpdump"):
                    path = p
                    break
            rooted, mode = _is_root(adb, self.main.serial or adb.serial)
            return path, rooted, mode

        def done(res):
            path, root, mode = res
            self._cap_tcpdump = path
            self._cap_root_mode = mode if root else ""
            if not path:
                self.cap_status.setText(
                    "设备上未找到 tcpdump。可选方案：① 在电脑侧用 Wireshark + Npcap 抓本机与设备同网段流量；"
                    "② 使用可镜像端口的交换机；③ 将静态编译的 tcpdump 推到 /data/local/tmp 后再试（需 root）。")
            elif not root:
                self.cap_status.setText(
                    f"已找到 {path}，但当前是 shell 权限（未 root），抓包通常会被拒绝；"
                    "请先 adb root 或在电脑侧用 Wireshark 抓包。")
            else:
                how = {"shell": "shell 即 root", "su": "su -c", "su0": "su 0"}.get(mode, "root")
                self.cap_status.setText(
                    f"环境就绪：{path}（root，{how}），可直接开始抓包。")

        self.worker(job, on_done=done,
                    on_fail=lambda e: self.cap_status.setText(f"检测失败：{e}"))

    # ---- 存储健康 / 固件备份（需 root） ----
    def check_emmc_health(self):
        if not self.require_device():
            return
        self.lbl_emmc.setText("正在读取 eMMC 健康节点…")
        self.btn_emmc.setEnabled(False)
        adb = self.adb
        serial = self.main.serial

        def job():
            return read_emmc_health(adb, serial)

        def done(res):
            self.btn_emmc.setEnabled(True)
            info, err = res
            if info is None:
                self.lbl_emmc.setText(err)
                return
            cap = (f"{info['capacity_gb']:.1f} GB"
                   if info.get("capacity_gb") else "容量未知")
            self.lbl_emmc.setText(
                f"芯片：{info['name'] or '未知'}　容量：{cap}\n"
                f"CID：{info['cid']}　出厂日期(年/月)：{info['date']}\n"
                f"{info['verdict']}")

        def fail(e):
            self.btn_emmc.setEnabled(True)
            self.lbl_emmc.setText(f"读取失败：{e}")

        self.worker(job, on_done=done, on_fail=fail)

    def scan_partitions(self):
        if not self.require_device():
            return
        self.lbl_backup.setText("正在扫描分区表…")
        self.btn_part_scan.setEnabled(False)
        adb = self.adb
        serial = self.main.serial

        def job():
            return list_partitions(adb, serial)

        def done(rows):
            self.btn_part_scan.setEnabled(True)
            self.part_combo.clear()
            self.part_combo.addItem("（选择要备份的分区）", None)
            for name, dev, mb in rows:
                self.part_combo.addItem(f"{name}（{dev.rsplit('/', 1)[-1]}，{mb} MB）",
                                        (name, dev, mb))
            self.lbl_backup.setText(
                f"共 {len(rows)} 个命名分区。建议只备份 boot/recovery/misc 等小分区；"
                "system/data 分区很大，备份耗时且占用空间。")

        def fail(e):
            self.btn_part_scan.setEnabled(True)
            self.lbl_backup.setText(str(e))

        self.worker(job, on_done=done, on_fail=fail)

    def backup_partition(self):
        if not self.require_device():
            return
        data = self.part_combo.currentData()
        if not data:
            self.lbl_backup.setText("请先「扫描分区」并选择要备份的分区。")
            return
        name, dev, mb = data
        if QMessageBox.warning(
                self, "确认备份分区",
                f"将用 dd 读取 {dev}（{name}，约 {mb} MB）并保存到电脑。\n"
                "读取过程只读不写、不会改动设备；大分区可能耗时数分钟。继续？",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        out_dir = self.main.save_dir() / "firmware_backup" / \
            sanitize_filename(self.main.serial or "device")
        out_dir.mkdir(parents=True, exist_ok=True)
        local = out_dir / f"{name}.img"
        self.btn_backup.setEnabled(False)
        self.btn_part_scan.setEnabled(False)
        self.lbl_backup.setText(f"正在读取 {name}（约 {mb} MB）… 请勿断开设备。")
        adb = self.adb
        serial = self.main.serial
        remote = f"/sdcard/_adbtool_bak_{name}.img"

        def job():
            rooted, mode = _is_root(adb, serial)
            if not rooted:
                raise RuntimeError("设备未 root，dd 读取分区被拒绝。")
            dd_timeout = max(120, min(1800, mb // 3))
            out = _root_sh(adb, serial, mode,
                           f"dd if={dev} of={remote} bs=4096", timeout=dd_timeout)
            if "error" in out.lower() and "bytes" not in out.lower():
                raise RuntimeError(f"dd 失败：{out.strip()[:120]}")
            rc, o, e = adb.pull(remote, str(local), timeout=1800)
            adb.shell_on(serial, f"rm -f {remote}", timeout=20)
            if rc != 0 or not local.exists() or local.stat().st_size == 0:
                raise RuntimeError(f"拉取失败：{(e or o).strip()[:120]}")
            return local.stat().st_size

        def done(size):
            self.btn_backup.setEnabled(True)
            self.btn_part_scan.setEnabled(True)
            self.lbl_backup.setText(
                f"备份完成：{local}（{human_size(size)}）")

        def fail(e):
            self.btn_backup.setEnabled(True)
            self.btn_part_scan.setEnabled(True)
            self.lbl_backup.setText(f"备份失败：{e}")

        self.worker(job, on_done=done, on_fail=fail)

    def toggle_capture(self):
        if self.cap_proc:
            self.stop_capture()
            return
        if not self.require_device():
            return
        if not self._cap_tcpdump:
            self.check_capture_env()
            QMessageBox.information(self, "提示", "请先点「检测环境」，确认设备端 tcpdump 与 root 状态。")
            return
        if not self.session_dir and not self._new_session():
            return
        remote = "/sdcard/_adbtool_capture.pcap"
        try:
            self.adb.shell(f"rm -f {remote}", timeout=10)
            # 有 root 时用 root 身份跑 tcpdump（旧盒子 shell 用户无抓包权限）
            cmd = _root_cmd(self._cap_root_mode, f"tcpdump -i any -s 0 -w {remote}")
            self.cap_proc = subprocess.Popen(
                [self.adb.adb_path, "-s", self.main.serial, "shell", cmd],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                startupinfo=AdbClient._startupinfo())
        except Exception as exc:
            self.cap_proc = None
            QMessageBox.warning(self, "启动失败", f"tcpdump 启动失败：{exc}")
            return
        self.btn_cap.setText("停止抓包")
        mode_txt = "（root）" if self._cap_root_mode else "（shell）"
        self.cap_status.setText(f"抓包中{mode_txt} → {remote}（点「停止抓包」后自动拉回会话目录）")

    def stop_capture(self):
        remote = "/sdcard/_adbtool_capture.pcap"
        try:
            if self.cap_proc:
                self.cap_proc.terminate()
                self.cap_proc.wait(timeout=3)
        except Exception:
            pass
        self.cap_proc = None
        try:
            # tcpdump 以 root 运行时 shell 的 pkill 无权结束，需用同一 root 方式
            serial = self.main.serial or self.adb.serial
            _root_sh(self.adb, serial, self._cap_root_mode, "pkill -f tcpdump")
        except Exception:
            pass
        try:
            self.adb.shell("pkill -f tcpdump", timeout=10)
        except Exception:
            pass
        self.btn_cap.setText("开始抓包")
        if not self.session_dir:
            self.cap_status.setText("已停止，但当前没有会话目录，文件仍在设备 /sdcard 下。")
            return
        dst = self.session_dir / f"capture_{datetime.datetime.now():%H%M%S}.pcap"
        rc, out, err = self.adb.pull(remote, str(dst), timeout=180)
        if rc == 0 and dst.exists() and dst.stat().st_size > 0:
            self.cap_status.setText(
                f"抓包已保存：{dst.name}（{human_size(dst.stat().st_size)}），可用 Wireshark 打开。")
            self._reload_history()
        else:
            self.cap_status.setText(f"抓包文件拉取失败：{(err or out).strip()[:120]}")

    # ---------- 导出 ----------
    def _log_stats(self):
        path = self.session_dir / "logcat.txt" if self.session_dir else None
        stats = {"lines": 0, "error": 0, "warn": 0, "fatal": 0}
        if not path or not path.exists():
            return stats
        try:
            for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
                stats["lines"] += 1
                if " E " in line or "\tE " in line:
                    stats["error"] += 1
                if " W " in line or "\tW " in line:
                    stats["warn"] += 1
                if " F " in line or "\tF " in line or "FATAL EXCEPTION" in line:
                    stats["fatal"] += 1
        except Exception:
            pass
        return stats

    def _build_report(self):
        path = self.session_dir
        stats = self._log_stats()
        info = {}
        try:
            info = json.loads((path / "device.json").read_text(encoding="utf-8"))
        except Exception:
            pass
        sec = int(time.time() - self._start_ts) if self._start_ts else 0
        files = []
        try:
            for f in sorted(path.rglob("*")):
                if f.is_file():
                    files.append((str(f.relative_to(path)), human_size(f.stat().st_size)))
        except Exception:
            pass
        lines = [
            f"# 诊断报告 · {self._device_label()}",
            "",
            f"- 生成时间：{datetime.datetime.now():%Y-%m-%d %H:%M:%S}",
            f"- 工具版本：{APP_NAME} v{APP_VERSION}",
            f"- 会话目录：{path}",
            "",
            "## 设备摘要",
            "",
            "| 项 | 值 |",
            "|---|---|",
            f"| 序列号 | {info.get('serial') or self.main.serial or '—'} |",
            f"| 品牌 | {info.get('brand') or '—'} |",
            f"| 型号 | {info.get('model') or '—'} |",
            f"| Android | {info.get('android') or '—'}（API {info.get('sdk') or '—'}） |",
            f"| 版本号 | {info.get('build') or '—'} |",
            f"| ABI | {info.get('abi') or '—'} |",
            "",
            "## 采集统计",
            "",
            f"- 日志范围：{self._level_text()}",
            f"- 采集时长：{sec // 3600:02d}:{sec % 3600 // 60:02d}:{sec % 60:02d}",
            f"- 日志行数：{stats['lines']}（错误 {stats['error']} / 警告 {stats['warn']} / 致命 {stats['fatal']}）",
            "",
            "## 时间书签",
            "",
        ]
        lines += [f"- {b}" for b in self.bookmarks] or ["- （无）"]
        lines += ["", "## 会话文件", "", "| 文件 | 大小 |", "|---|---|"]
        lines += [f"| {n} | {s} |" for n, s in files] or ["| （空） | — |"]
        lines += [
            "",
            "## 网络抓包说明",
            "",
            "本工具不内置抓包（需 Npcap 驱动与管理员权限）。如需分析网络，"
            "可在电脑侧用 Wireshark 抓本机与设备同网段的流量；"
            "或 `adb shell tcpdump -w /sdcard/x.pcap`（设备需自带 tcpdump 且已 root），"
            "再拉回本地用 Wireshark 打开。",
            "",
        ]
        return "\n".join(lines)

    def export_report(self):
        if not self.session_dir or not self.session_dir.exists():
            QMessageBox.information(self, "提示", "请先开始采集或抓取一次快照。")
            return
        if not (self.session_dir / "device.json").exists():
            self._collect_env(self.session_dir, quiet=True)
            QTimer.singleShot(1500, self.export_report)
            return
        name = sanitize_filename(self._device_label(), 40)
        default = app_dir() / f"{name}_诊断报告_{datetime.datetime.now():%Y%m%d_%H%M%S}.md"
        path, _ = QFileDialog.getSaveFileName(
            self, "导出诊断报告", str(default), "Markdown (*.md);;文本 (*.txt)")
        if not path:
            return
        try:
            Path(path).write_text(self._build_report(), encoding="utf-8")
            self.status.setText(f"诊断报告已导出：{path}")
            self.main.banner.show_msg(f"诊断报告已导出：{Path(path).name}", "ok", 6000)
        except Exception as exc:
            QMessageBox.warning(self, "导出失败", str(exc))

    def export_zip(self):
        if not self.session_dir or not self.session_dir.exists():
            QMessageBox.information(self, "提示", "请先开始采集或抓取一次快照。")
            return
        if self.proc:
            self.stop()
        name = sanitize_filename(self._device_label(), 40)
        default = app_dir() / f"{name}_诊断_{datetime.datetime.now():%Y%m%d_%H%M%S}.zip"
        path, _ = QFileDialog.getSaveFileName(self, "打包诊断采集", str(default),
                                              "ZIP 压缩包 (*.zip)")
        if not path:
            return
        try:
            with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
                for f in sorted(self.session_dir.rglob("*")):
                    if f.is_file():
                        zf.write(f, f.relative_to(self.session_dir))
            self.main.banner.show_msg(f"已打包：{path}", "ok", 6000)
            self.status.setText(f"已打包：{path}")
        except Exception as exc:
            QMessageBox.warning(self, "打包失败", str(exc))

    def open_dir(self):
        if not self.session_dir or not self.session_dir.exists():
            QMessageBox.information(self, "提示", "请先开始采集或抓取一次快照。")
            return
        try:
            os.startfile(str(self.session_dir))
        except Exception as exc:
            QMessageBox.warning(self, "打开失败", str(exc))

    def stop_if_running(self):
        if self.proc:
            self.stop()


# ---------------------------------------------------------------- 设置页

class SettingsPage(BasePage):
    def __init__(self, main):
        super().__init__(main)
        outer = add_page_header(self, "设置", "Settings")

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        outer.addWidget(scroll, 1)

        host = QWidget()
        scroll.setWidget(host)
        root = QVBoxLayout(host)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(12)

        card = Card("基础设置")
        form = QFormLayout()
        form.setSpacing(10)
        self.adb_edit = QLineEdit(self.main.cfg["adb_path"] or AdbClient.locate())
        self.adb_edit.setObjectName("FieldInput")
        form.addRow("adb 路径", self.adb_edit)
        self.timeout_spin = QSpinBox()
        self.timeout_spin.setRange(5, 300)
        self.timeout_spin.setValue(int(self.main.cfg["timeout"]))
        form.addRow("命令超时(秒)", self.timeout_spin)
        self.save_dir_edit = QLineEdit(str(self.main.save_dir()))
        self.save_dir_edit.setObjectName("FieldInput")
        form.addRow("默认保存目录", self.save_dir_edit)
        pick_row = QHBoxLayout()
        pick = QPushButton("浏览…")
        pick.setObjectName("GhostButton")
        pick.clicked.connect(self.pick_dir)
        pick_row.addWidget(pick)
        pick_row.addStretch(1)
        wrap = QWidget()
        wrap.setLayout(pick_row)
        form.addRow("", wrap)
        dir_note = QLabel("留空即使用软件所在目录；手动更改后会记住该目录。截图与录像共用这一默认位置。")
        dir_note.setObjectName("Hint")
        dir_note.setWordWrap(True)
        form.addRow("", dir_note)
        self.startup_cb = QCheckBox("启动时扫描当前网段并弹出设备选择框（只列出，不自动连接）")
        self.startup_cb.setChecked(bool(self.main.cfg["startup_scan"]))
        form.addRow("启动行为", self.startup_cb)
        self.update_cb = QCheckBox("启动时自动检查新版本")
        self.update_cb.setChecked(bool(self.main.cfg["auto_check_update"]))
        form.addRow("更新检查", self.update_cb)
        self.dark_cb = QCheckBox("深色模式（立即生效）")
        self.dark_cb.setChecked(bool(self.main.cfg["dark_mode"]))
        self.dark_cb.toggled.connect(self.toggle_dark)
        form.addRow("外观主题", self.dark_cb)
        card.add_layout(form)

        urow = QHBoxLayout()
        check_btn = QPushButton("立即检查更新")
        check_btn.setObjectName("GhostButton")
        check_btn.clicked.connect(lambda: self.main.check_update(manual=True))
        urow.addWidget(check_btn)
        urow.addWidget(QLabel(f"当前版本 v{APP_VERSION}"))
        urow.addStretch(1)
        card.add_layout(urow)

        save_btn = QPushButton("保存设置")
        save_btn.setObjectName("PrimaryButton")
        save_btn.clicked.connect(self.save)
        card.add(save_btn)
        root.addWidget(card)

        # ---- adb 环境 ----
        env_card = Card("ADB 运行环境")
        env_row = QHBoxLayout()
        self.env_label = QLabel()
        self.env_label.setObjectName("Hint")
        self.env_label.setWordWrap(True)
        env_row.addWidget(self.env_label, 1)
        path_btn = QPushButton("加入用户 PATH")
        path_btn.setObjectName("GhostButton")
        path_btn.setToolTip("把内置 adb 目录追加到当前用户 PATH 环境变量（仅用户级，无需管理员）")
        path_btn.clicked.connect(self.add_to_path)
        env_row.addWidget(path_btn)
        env_card.add_layout(env_row)
        env_note = QLabel(
            "本软件自带 adb（platform-tools），无需目标电脑预装即可使用。"
            "「加入用户 PATH」是可选操作：让命令行里也能直接敲 adb 命令；"
            "只修改当前用户的 PATH，不影响系统级变量与已有 adb。")
        env_note.setObjectName("Hint")
        env_note.setWordWrap(True)
        env_card.add(env_note)
        root.addWidget(env_card)
        self.refresh_env_label()
        QTimer.singleShot(600, self.refresh_root_state)

        # ---- 开发者工具 ----
        dev = Card("开发者工具")
        dev.add(self._hint(
            "以下操作直接作用于当前设备，请确认已连接正确设备。"
            "端口转发用于把电脑端口映射到设备端口；重启与 Root 操作可能中断连接。"))

        fwd_row = QHBoxLayout()
        fwd_row.addWidget(QLabel("本机端口"))
        self.fwd_local = QSpinBox()
        self.fwd_local.setRange(1, 65535)
        self.fwd_local.setValue(8080)
        self.fwd_local.setFixedWidth(90)
        fwd_row.addWidget(self.fwd_local)
        fwd_row.addWidget(QLabel("设备端口"))
        self.fwd_remote = QSpinBox()
        self.fwd_remote.setRange(1, 65535)
        self.fwd_remote.setValue(8080)
        self.fwd_remote.setFixedWidth(90)
        fwd_row.addWidget(self.fwd_remote)
        add_fwd = QPushButton("添加转发")
        add_fwd.setObjectName("SoftButton")
        add_fwd.clicked.connect(self.forward_add)
        del_fwd = QPushButton("移除转发")
        del_fwd.setObjectName("GhostButton")
        del_fwd.clicked.connect(self.forward_remove)
        list_fwd = QPushButton("查看列表")
        list_fwd.setObjectName("GhostButton")
        list_fwd.clicked.connect(self.forward_list)
        fwd_row.addWidget(add_fwd)
        fwd_row.addWidget(del_fwd)
        fwd_row.addWidget(list_fwd)
        fwd_row.addStretch(1)
        dev.add_layout(fwd_row)

        self.fwd_view = QPlainTextEdit()
        self.fwd_view.setReadOnly(True)
        self.fwd_view.setMaximumHeight(90)
        self.fwd_view.setObjectName("LogBox")
        dev.add(self.fwd_view)

        reboot_row = QHBoxLayout()
        reboot_row.addWidget(QLabel("重启模式"))
        self.reboot_combo = QComboBox()
        self.reboot_combo.addItems(["系统", "Recovery", "Bootloader"])
        self.reboot_combo.setFixedWidth(140)
        reboot_row.addWidget(self.reboot_combo)
        rb = QPushButton("重启设备")
        rb.setObjectName("DangerButton")
        rb.clicked.connect(self.reboot_device)
        reboot_row.addWidget(rb)
        reboot_row.addSpacing(18)
        reboot_row.addWidget(QLabel("Root 模式"))
        self.root_state = QLabel("未检测")
        self.root_state.setObjectName("Hint")
        reboot_row.addWidget(self.root_state)
        root_on = QPushButton("adb root")
        root_on.setObjectName("GhostButton")
        root_on.clicked.connect(lambda: self.root_mode(True))
        root_off = QPushButton("adb unroot")
        root_off.setObjectName("GhostButton")
        root_off.clicked.connect(lambda: self.root_mode(False))
        reboot_row.addWidget(root_on)
        reboot_row.addWidget(root_off)
        reboot_row.addStretch(1)
        dev.add_layout(reboot_row)
        dev.add(self._hint(
            "Root 开关依赖设备本身：仅 userdebug/eng 或已 root 的设备可用；"
            "操作后 adb 可能短暂断开，属于正常现象。"))
        root.addWidget(dev)
        root.addStretch(1)

    @staticmethod
    def _hint(text):
        lab = QLabel(text)
        lab.setObjectName("Hint")
        lab.setWordWrap(True)
        return lab

    def toggle_dark(self, on: bool):
        """深色模式即时切换（写配置 + 全局重刷样式）。"""
        self.main.cfg["dark_mode"] = bool(on)
        self.main.apply_theme()

    def showEvent(self, e):
        super().showEvent(e)
        QTimer.singleShot(300, self.refresh_root_state)

    # ---- 开发者工具 ----
    def forward_add(self):
        if not self.require_device():
            return
        lp, rp = self.fwd_local.value(), self.fwd_remote.value()

        def job():
            return self.adb.forward_add(lp, rp)

        def done(res):
            rc, out, err = res
            self.main.banner.show_msg(
                f"已添加 tcp:{lp} → tcp:{rp}" if rc == 0 else (err or out)[:120],
                "ok" if rc == 0 else "err", 5000)
            self.forward_list()

        self.worker(job, on_done=done,
                    on_fail=lambda e: self.main.banner.show_msg(f"添加失败：{e}", "err", 6000))

    def forward_remove(self):
        if not self.require_device():
            return
        lp = self.fwd_local.value()

        def job():
            return self.adb.forward_remove(lp)

        def done(res):
            rc, out, err = res
            self.main.banner.show_msg(
                f"已移除 tcp:{lp}" if rc == 0 else (err or out)[:120],
                "ok" if rc == 0 else "err", 5000)
            self.forward_list()

        self.worker(job, on_done=done,
                    on_fail=lambda e: self.main.banner.show_msg(f"移除失败：{e}", "err", 6000))

    def forward_list(self):
        if not self.require_device():
            return

        def job():
            return self.adb.forward_list()

        def done(res):
            rc, out, err = res
            self.fwd_view.setPlainText((out or err or "（无转发规则）").strip())

        self.worker(job, on_done=done,
                    on_fail=lambda e: self.fwd_view.setPlainText(f"读取失败：{e}"))

    def reboot_device(self):
        if not self.require_device():
            return
        mode = {"系统": "", "Recovery": "recovery", "Bootloader": "bootloader"}[
            self.reboot_combo.currentText()]
        if QMessageBox.warning(
                self, "确认重启",
                f"将把设备重启到「{self.reboot_combo.currentText()}」模式，"
                "连接会中断。确定继续？",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return

        def job():
            return self.adb.reboot(mode)

        self.worker(job, on_done=lambda res: self.main.banner.show_msg(
            "重启命令已发送，设备将断开连接。" if res[0] == 0 else (res[2] or res[1])[:120],
            "ok" if res[0] == 0 else "err", 6000),
            on_fail=lambda e: self.main.banner.show_msg(f"重启失败：{e}", "err", 6000))

    def root_mode(self, enable: bool):
        if not self.require_device():
            return
        if QMessageBox.warning(
                self, "确认切换 Root 模式",
                f"将执行 adb {'root' if enable else 'unroot'}，"
                "adb 可能短暂断开，且仅部分设备支持。确定继续？",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return

        def job():
            return self.adb.root_mode(enable)

        def done(res):
            rc, out, err = res
            self.main.banner.show_msg(
                (out or err or "命令已执行").strip()[:140],
                "ok" if rc == 0 else "err", 7000)
            QTimer.singleShot(800, self.refresh_root_state)

        self.worker(job, on_done=done,
                    on_fail=lambda e: self.main.banner.show_msg(f"切换失败：{e}", "err", 6000))

    def refresh_root_state(self):
        if not getattr(self.main, "connected", False):
            self.root_state.setText("未连接设备")
            return

        def job():
            return self.adb.shell("id")

        def done(out):
            text = (out or "").strip()
            self.root_state.setText("uid=0（root）" if "uid=0" in text else "普通用户")

        self.worker(job, on_done=done,
                    on_fail=lambda e: self.root_state.setText("读取失败"))

    def refresh_env_label(self):
        bundled = AdbClient.bundled_dir() / "adb.exe"
        if bundled.exists():
            state = "内置 adb 已就绪"
        else:
            state = "内置 adb 未物化（首次运行后自动生成）"
        sys_adb = "系统 PATH 中已存在 adb" if AdbClient.path_has_adb() else "系统 PATH 中无 adb"
        self.env_label.setText(f"{state}；{sys_adb}。本软件使用内置 adb，不受系统环境影响。")

    def add_to_path(self):
        ok, msg = AdbClient.install_to_path()
        self.main.banner.show_msg(msg, "ok" if ok else "err", 9000)
        self.refresh_env_label()

    def pick_dir(self):
        d = QFileDialog.getExistingDirectory(self, "选择默认截图目录", self.save_dir_edit.text())
        if d:
            self.save_dir_edit.setText(d)

    def save(self):
        cfg = self.main.cfg
        cfg["adb_path"] = self.adb_edit.text().strip()
        cfg["timeout"] = self.timeout_spin.value()
        cfg["save_dir"] = self.save_dir_edit.text().strip()
        cfg["startup_scan"] = self.startup_cb.isChecked()
        cfg["auto_check_update"] = self.update_cb.isChecked()
        self.main.adb = AdbClient(cfg["adb_path"] or AdbClient.locate())
        if self.main.serial:
            self.main.adb.serial = self.main.serial
        for page in self.main.pages:
            page.adb = self.main.adb
            for extra in getattr(page, "embedded_pages", []):
                extra.adb = self.main.adb
        self.main.page("屏幕截取").dir_edit.setText(str(self.main.save_dir()))
        self.main.banner.show_msg("设置已保存", "ok", 4000)


# ---------------------------------------------------------------- 关于页

class AboutPage(BasePage):
    """关于本软件：版本、作者、开源协议、使用说明与免责声明。

    与「设置」分列：设置是操作动作，关于是静态信息，混在一起每次都要滚到底。
    """

    def __init__(self, main):
        super().__init__(main)
        outer = add_page_header(self, "关于", "About")
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        outer.addWidget(scroll, 1)
        host = QWidget()
        scroll.setWidget(host)
        root = QVBoxLayout(host)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(12)

        about = Card("关于本软件")
        logo_row = QHBoxLayout()
        icon = QLabel()
        icon.setPixmap(self._logo_pixmap())
        icon.setFixedSize(56, 56)
        icon.setAlignment(Qt.AlignTop)
        logo_row.addWidget(icon)
        self._head_tpl = (
            f"<b style='font-size:16px'>{APP_NAME}</b> "
            f"<span style='color:{{muted}}'>v{APP_VERSION}</span><br>"
            f"<span style='color:{{muted}}'>开源的 ADB 截屏与设备运维工具 · 单文件免安装</span>")
        self._head_lbl = QLabel()
        self._head_lbl.setWordWrap(True)
        logo_row.addWidget(self._head_lbl, 1)
        about.add_layout(logo_row)

        self._body_tpl = f"""
<b>作者</b>：{APP_AUTHOR}<br>
<b>问题反馈</b>：<a href="{APP_FEEDBACK}" style="color:{{link}};text-decoration:none;">GitHub Issues</a><br>
<b>开源仓库</b>：<a href="{APP_REPO}" style="color:{{link}};text-decoration:none;">{APP_REPO}</a><br>
<b>开源协议</b>：MIT License（允许自由使用、修改、再分发，需保留版权声明）<br>
<b>当前版本</b>：v{APP_VERSION}<br><br>
<b>简要使用说明</b><br>
1) 顶部输入设备 IP（前两段默认 192.168，可改）→ 点【连接】，连接成功后按钮变绿；<br>
2) 进入左侧【屏幕截取】页点【立即截屏】，图片默认存到软件所在目录，
文件名形如 20261201201346.png（精确到秒）；<br>
3) 【屏幕录制】页可设置输出格式、保存路径、文件命名、定时启动与录制时长，
倒计时结束自动停止，文件自动拉回本地；<br>
4) 【应用管理】页的列表显示包名、应用名称、运行状态、用途分析与卸载建议，
点表头可排序；<br>
5) 需要找设备时进入【局域网扫描】页，填三段网段前缀点【开始扫描】；<br>
6) 【诊断采集】页可实时抓日志、加时间书签、截屏归档、一键快照与导出诊断报告；<br>
7) 设备端需开启「开发者选项 → USB 调试」；网络连接还需开启「ADB 调试（网络）」。<br><br>
<b>免责声明</b><br>
本软件按「现状」提供，不含任何明示或默示担保。使用者须自行确保其操作符合所在组织的
设备管理规范与相关法律法规。本软件作者不对因使用本软件造成的设备损坏、数据丢失、
业务中断或任何间接损失承担责任。内置 adb 来自 Android SDK Platform-Tools（Apache-2.0），
其版权归 Google 所有。<br><br>
<b>默认保存位置</b><br>
首次运行时，截图与录像的保存目录自动设为软件所在目录（程序放哪，文件就存哪，便于随 U 盘携带）；<br>
之后如手动更改保存目录，软件会记住该目录，下次启动继续使用。
"""
        self._body_lbl = QLabel()
        self._body_lbl.setObjectName("Hint")
        self._body_lbl.setWordWrap(True)
        self._body_lbl.setOpenExternalLinks(True)
        self._body_lbl.setTextInteractionFlags(Qt.TextBrowserInteraction)
        about.add(self._body_lbl)
        root.addWidget(about)
        root.addStretch(1)
        self.on_theme_changed()

    def on_theme_changed(self):
        """富文本内联色不走 QSS：链接/次要文字配色随深浅色切换。"""
        dark = _app_is_dark()
        link = "#60A5FA" if dark else "#2563EB"
        muted = "#94A3B8" if dark else "#6B7280"
        self._head_lbl.setText(self._head_tpl.format(muted=muted))
        self._body_lbl.setText(self._body_tpl.format(link=link))

    def _logo_pixmap(self):
        """加载内置 Logo；打包后从 exe 解包目录取，源码运行取项目 assets。"""
        cand = asset_path("app-logo.png")
        if cand.exists():
            pm = QPixmap(str(cand))
            if not pm.isNull():
                return pm.scaled(56, 56, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        return QPixmap()


# ---------------------------------------------------------------- 主窗口

class PairDialog(QDialog):
    """Android 11+ 无线调试配对对话框。"""

    def __init__(self, parent=None, default_host=""):
        super().__init__(parent)
        self.setWindowTitle("无线调试配对")
        self.setMinimumWidth(440)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(10)

        tip = QLabel(
            "适用于 Android 11 及以上的「无线调试」。\n"
            "设备端路径：设置 → 开发者选项 → 无线调试 → 使用配对码配对设备，\n"
            "屏幕会显示「IP 地址和端口」与 6 位配对码，分别填入下方两项。\n\n"
            "注意：配对地址的端口与后续「连接」用的端口是两个不同的端口，"
            "配对成功后需按设备主界面显示的端口连接。")
        tip.setObjectName("Hint")
        tip.setWordWrap(True)
        lay.addWidget(tip)

        form = QFormLayout()
        form.setSpacing(10)
        self.addr_edit = QLineEdit(default_host)
        self.addr_edit.setObjectName("FieldInput")
        self.addr_edit.setPlaceholderText("例如 192.168.1.10:37129")
        form.addRow("配对地址", self.addr_edit)
        self.code_edit = QLineEdit()
        self.code_edit.setObjectName("FieldInput")
        self.code_edit.setPlaceholderText("6 位数字配对码")
        self.code_edit.setMaxLength(6)
        form.addRow("配对码", self.code_edit)
        lay.addLayout(form)

        row = QHBoxLayout()
        row.addStretch(1)
        cancel = QPushButton("取消")
        cancel.setObjectName("GhostButton")
        cancel.clicked.connect(self.reject)
        ok = QPushButton("开始配对")
        ok.setObjectName("PrimaryButton")
        ok.setDefault(True)
        ok.clicked.connect(self.accept)
        row.addWidget(cancel)
        row.addWidget(ok)
        lay.addLayout(row)

    def values(self):
        return self.addr_edit.text().strip(), self.code_edit.text().strip()


class DevicePickerDialog(QDialog):
    """启动设备选择：自动扫描当前网段，同时列出已连接与历史设备。"""

    def __init__(self, parent):
        super().__init__(parent)
        self.main = parent
        self.setWindowTitle("选择设备")
        self.setMinimumSize(680, 560)
        self.rows = []
        self._scanning = False

        root = QVBoxLayout(self)
        root.setContentsMargins(22, 20, 22, 18)
        root.setSpacing(12)

        title = QLabel("选择设备")
        title.setObjectName("DialogTitle")
        root.addWidget(title)
        sub = QLabel("正在扫描当前网段的 5555 端口。扫描只列出结果、不会自动连接任何设备；"
                     "选中后点【连接】或双击行，才会真正建立 adb 连接。")
        sub.setObjectName("Hint")
        sub.setWordWrap(True)
        root.addWidget(sub)

        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["设备", "地址", "状态"])
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(46)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.Stretch)
        hh.setSectionResizeMode(1, QHeaderView.Stretch)
        hh.setSectionResizeMode(2, QHeaderView.Fixed)
        self.table.setColumnWidth(2, 96)
        self.table.itemDoubleClicked.connect(lambda _: self.connect_selected())
        root.addWidget(self.table, 1)

        self.status = QLabel("准备扫描…")
        self.status.setObjectName("Hint")
        root.addWidget(self.status)

        ip_row = QHBoxLayout()
        ip_row.addWidget(QLabel("IP 地址"))
        self.ip_input = SegmentIPInput()
        prefix = local_ip_prefix()
        self.ip_input.set_value(prefix + ".1")
        ip_row.addWidget(self.ip_input)
        self.btn_connect = QPushButton("连接")
        self.btn_connect.setObjectName("PrimaryButton")
        self.btn_connect.setFixedWidth(88)
        self.btn_connect.clicked.connect(self.connect_input)
        ip_row.addWidget(self.btn_connect)
        ip_row.addStretch(1)
        root.addLayout(ip_row)

        btns = QHBoxLayout()
        self.btn_scan = QPushButton("重新扫描")
        self.btn_scan.setObjectName("GhostButton")
        self.btn_scan.clicked.connect(self.start_scan)
        btns.addWidget(self.btn_scan)
        btns.addStretch(1)
        skip = QPushButton("暂不连接")
        skip.setObjectName("GhostButton")
        skip.clicked.connect(self.reject)
        btns.addWidget(skip)
        enter = QPushButton("连接并进入")
        enter.setObjectName("PrimaryButton")
        enter.clicked.connect(self.connect_selected)
        btns.addWidget(enter)
        root.addLayout(btns)

        known = self.main.cfg["known_devices"] or []
        for item in known:
            if isinstance(item, dict) and item.get("serial"):
                self._add_row(item.get("name") or item["serial"],
                              item["serial"], "已断开", item["serial"])
        self.start_scan()

    def _add_row(self, name, address, state, serial):
        if not serial:
            return
        for r in range(self.table.rowCount()):
            it = self.table.item(r, 1)
            if it and it.data(Qt.UserRole) == serial:
                self.table.item(r, 2).setText(state)
                return
        r = self.table.rowCount()
        self.table.insertRow(r)
        a = QTableWidgetItem(name or serial)
        a.setToolTip(name or serial)
        b = QTableWidgetItem(address or serial)
        b.setData(Qt.UserRole, serial)
        c = QTableWidgetItem(state)
        c.setTextAlignment(Qt.AlignCenter)
        self.table.setItem(r, 0, a)
        self.table.setItem(r, 1, b)
        self.table.setItem(r, 2, c)
        if state == "已连接":
            c.setForeground(QColor("#15803D"))
        elif state == "端口开放":
            c.setForeground(QColor("#2563EB"))
        else:
            c.setForeground(QColor("#94A3B8"))

    def start_scan(self):
        if self._scanning:
            return
        self._scanning = True
        self.btn_scan.setEnabled(False)
        prefix = local_ip_prefix()
        if self.main.ip_input.is_valid():
            parts = self.main.ip_input.value().split(".")
            if len(parts) >= 3:
                prefix = ".".join(parts[:3])
        self.status.setText(f"正在扫描 {prefix}.0/24 的 5555 端口…")
        try:
            devs = dict(self.main.adb.devices())
        except Exception:
            devs = {}
        for serial, state in devs.items():
            self._add_row(serial, serial, "已连接" if state == "device" else state, serial)

        def job():
            hits = scan_subnet(prefix, 5555)
            out = []
            for host in hits:
                target = f"{host}:5555"
                state = devs.get(target, "")
                if state == "device":
                    out.append((target, target, "已连接"))
                    continue
                if state in ("offline", "unauthorized"):
                    out.append((host, target, state))
                    continue
                # 只探测端口，不发起 adb connect：启动扫描不应接管局域网里的其它设备
                out.append((f"未知设备 {host}", target, "端口开放"))
            return out

        def done(rows):
            self._scanning = False
            self.btn_scan.setEnabled(True)
            for name, address, state in rows:
                self._add_row(name, address, state, address)
            n = sum(1 for _, _, s in rows if s in ("端口开放", "已连接"))
            self.status.setText(
                f"扫描完成：发现 {n} 个开放 5555 端口的主机（仅列出，未自动连接）。"
                f"双击某行或选中后点【连接】才会发起 adb 连接。")

        w = Worker(job)
        _keep(self.main, w)
        w.signals.done.connect(done)
        w.signals.fail.connect(lambda e: (setattr(self, "_scanning", False),
                                          self.btn_scan.setEnabled(True),
                                          self.status.setText(f"扫描失败：{e}")))
        QThreadPool.globalInstance().start(w)

    def _selected_serial(self):
        items = self.table.selectedItems()
        if not items:
            return ""
        it = self.table.item(items[0].row(), 1)
        return it.data(Qt.UserRole) if it else ""

    def connect_selected(self):
        serial = self._selected_serial()
        if not serial:
            self.status.setText("请先选择一台设备，或直接输入 IP。")
            return
        self.main.connect_serial(serial)
        self.accept()

    def connect_input(self):
        if not self.ip_input.is_valid():
            self.status.setText("请输入完整的 4 段 IP。")
            return
        self.main.ip_input.set_value(self.ip_input.value())
        self.main.ip_input.port.setValue(self.ip_input.port_value())
        self.main.connect_device()
        self.accept()


def key_icon(kind: str, color: str = "#2563EB") -> QIcon:
    """为遥控器按键绘制 18×18 的线性小图标。

    不用 Unicode 符号：离屏渲染与部分系统字体缺字会导致「豆腐块」，
    自绘可以保证任何环境下都一致。
    """
    pm = QPixmap(36, 36)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.scale(2, 2)                      # 按 18×18 设计，输出 36×36 高清
    pen = QPen(QColor(color), 1.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    if kind in ("up", "down", "left", "right"):
        p.setBrush(QColor(color))
        p.setPen(Qt.NoPen)
        c = QPointF(9, 9)
        if kind == "up":
            tri = [QPointF(9, 3), QPointF(4, 12), QPointF(14, 12)]
        elif kind == "down":
            tri = [QPointF(9, 15), QPointF(4, 6), QPointF(14, 6)]
        elif kind == "left":
            tri = [QPointF(3, 9), QPointF(12, 4), QPointF(12, 14)]
        else:
            tri = [QPointF(15, 9), QPointF(6, 4), QPointF(6, 14)]
        p.drawPolygon(QPolygonF(tri))
    elif kind == "ok":
        p.drawEllipse(QPointF(9, 9), 6, 6)
        p.drawLine(QPointF(6.5, 9), QPointF(8.4, 11))
        p.drawLine(QPointF(8.4, 11), QPointF(11.6, 7))
    elif kind == "back":
        p.drawLine(QPointF(4, 9), QPointF(13, 9))
        p.drawLine(QPointF(4, 9), QPointF(7.5, 5.5))
        p.drawLine(QPointF(4, 9), QPointF(7.5, 12.5))
    elif kind == "home":
        p.drawLine(QPointF(3, 9), QPointF(9, 3.5))
        p.drawLine(QPointF(9, 3.5), QPointF(15, 9))
        p.drawRect(QRectF(5, 9, 8, 6))
    elif kind == "menu":
        for y in (5, 9, 13):
            p.drawLine(QPointF(4, y), QPointF(14, y))
    elif kind == "recent":
        p.drawRect(QRectF(4, 4, 8, 8))
        p.drawRect(QRectF(6.5, 6.5, 8, 8))
    elif kind == "info":
        p.drawEllipse(QPointF(9, 9), 6, 6)
        p.drawLine(QPointF(9, 8), QPointF(9, 12.5))
        p.setBrush(QColor(color))
        p.drawEllipse(QPointF(9, 5.8), 0.9, 0.9)
    elif kind == "playpause":
        p.setBrush(QColor(color))
        p.setPen(Qt.NoPen)
        p.drawPolygon(QPolygonF([QPointF(4, 4), QPointF(9, 9), QPointF(4, 14)]))
        p.setBrush(Qt.NoBrush)
        p.setPen(pen)
        p.drawLine(QPointF(11.5, 4), QPointF(11.5, 14))
        p.drawLine(QPointF(14, 4), QPointF(14, 14))
    elif kind in ("rew", "ff"):
        s = -1 if kind == "rew" else 1
        p.setBrush(QColor(color))
        p.setPen(Qt.NoPen)
        for x0 in ((5.5, 10.5) if s < 0 else (7.5, 12.5)):
            # 三角尖端朝运动方向，全程保持在 18×18 设计区内
            p.drawPolygon(QPolygonF([QPointF(x0, 4.5),
                                     QPointF(x0 + s * 4.5, 9),
                                     QPointF(x0, 13.5)]))
    elif kind == "volup" or kind == "voldown" or kind == "mute":
        p.setBrush(QColor(color))
        p.setPen(Qt.NoPen)
        p.drawPolygon(QPolygonF([QPointF(3, 7), QPointF(6, 7), QPointF(9.5, 4),
                                 QPointF(9.5, 14), QPointF(6, 11), QPointF(3, 11)]))
        p.setBrush(Qt.NoBrush)
        p.setPen(pen)
        if kind == "voldown":
            p.drawLine(QPointF(11.5, 9), QPointF(15, 9))
        elif kind == "mute":
            p.drawLine(QPointF(11.5, 6.5), QPointF(15, 12.5))
            p.drawLine(QPointF(15, 6.5), QPointF(11.5, 12.5))
        else:
            p.drawArc(QRectF(9.5, 5.5, 6, 7), -60 * 16, 120 * 16)
            p.drawArc(QRectF(11, 7, 4, 4), -60 * 16, 120 * 16)
    elif kind == "power":
        # 标准 ⏻：顶部缺口圆环 + 竖线矩形填充（细线在 16px 缩放下会消失，
        # 必须用 2.4 宽弧线 + fillRect 竖线，实测图标才完整可辨）
        c = QColor(color)
        p.setPen(QPen(c, 2.4))
        p.drawArc(QRectF(4, 5.5, 10, 10), 115 * 16, 310 * 16)
        p.setPen(Qt.NoPen)
        p.fillRect(QRectF(7.9, 1.5, 2.2, 7), c)
    elif kind == "settings":
        p.drawEllipse(QPointF(9, 9), 3, 3)
        for ang in range(0, 360, 60):
            rad = math.radians(ang)
            p.drawLine(QPointF(9 + math.cos(rad) * 5, 9 + math.sin(rad) * 5),
                       QPointF(9 + math.cos(rad) * 7, 9 + math.sin(rad) * 7))
    elif kind == "eye":
        p.drawArc(QRectF(3, 5, 12, 8), 0, 180 * 16)
        p.drawArc(QRectF(3, 5, 12, 8), 180 * 16, 180 * 16)
        p.drawEllipse(QPointF(9, 9), 1.8, 1.8)
    elif kind == "clean":
        p.drawLine(QPointF(4, 5), QPointF(14, 5))
        p.drawRect(QRectF(5, 5, 8, 10))
        p.drawLine(QPointF(7, 3), QPointF(11, 3))
    elif kind == "cache":
        for y in (5, 9, 13):
            p.drawLine(QPointF(3.5, y), QPointF(14.5, y))
    elif kind == "wake":
        p.drawEllipse(QPointF(9, 9), 3, 3)
        for ang in range(0, 360, 45):
            rad = math.radians(ang)
            p.drawLine(QPointF(9 + math.cos(rad) * 5, 9 + math.sin(rad) * 5),
                       QPointF(9 + math.cos(rad) * 7, 9 + math.sin(rad) * 7))
    elif kind == "sleep":
        # zZ 睡眠符号：小 z + 大 z（16px 下清晰可辨，与电源 ⏻ 明显区分）
        def _z(x0, y0, s):
            p.drawLine(QPointF(x0, y0), QPointF(x0 + s, y0))
            p.drawLine(QPointF(x0 + s, y0), QPointF(x0, y0 + s))
            p.drawLine(QPointF(x0, y0 + s), QPointF(x0 + s, y0 + s))
        _z(3.5, 3.5, 5)
        _z(8.5, 8.5, 6.5)
    elif kind == "remote":
        # 触控：手指点按 + 底部弧线（触控板）
        p.drawLine(QPointF(9, 3), QPointF(9, 10))
        p.drawEllipse(QPointF(9, 11), 2.2, 2.2)
        p.drawArc(QRectF(3.5, 8, 11, 8), 200 * 16, 140 * 16)
    p.end()
    return QIcon(pm)


def nav_icon(name: str, color: str = "#64748B") -> QIcon:
    """为左侧导航绘制简洁线性图标（不依赖字体或外部图片）。"""
    pm = QPixmap(36, 36)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    pen = QPen(QColor(color), 2.2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    if name == "屏幕截取":
        p.drawRoundedRect(QRectF(7, 10, 22, 16), 2, 2)
        p.drawEllipse(QPointF(18, 18), 4, 4)
        p.drawLine(QPointF(12, 10), QPointF(14, 7))
        p.drawLine(QPointF(24, 10), QPointF(22, 7))
        p.drawLine(QPointF(14, 7), QPointF(22, 7))
    elif name == "屏幕录制":
        p.drawEllipse(QPointF(18, 18), 10, 10)
        p.setBrush(QColor(color))
        p.drawEllipse(QPointF(18, 18), 4, 4)
    elif name == "应用管理":
        for x, y in ((8, 8), (19, 8), (8, 19), (19, 19)):
            p.drawRoundedRect(QRectF(x, y, 9, 9), 2, 2)
    elif name == "设备列表":
        p.drawRoundedRect(QRectF(5, 7, 17, 11), 2, 2)
        p.drawRoundedRect(QRectF(14, 18, 17, 11), 2, 2)
        p.drawEllipse(QPointF(13.5, 12.5), 1.4, 1.4)
        p.drawEllipse(QPointF(22.5, 23.5), 1.4, 1.4)
    elif name in ("文件传输", "文件管理"):
        p.drawRoundedRect(QRectF(6, 12, 24, 16), 2, 2)
        p.drawLine(QPointF(6, 12), QPointF(12, 8))
        p.drawLine(QPointF(12, 8), QPointF(17, 8))
        p.drawLine(QPointF(17, 8), QPointF(19, 12))
        p.drawLine(QPointF(12, 24), QPointF(24, 24))
        p.drawLine(QPointF(21, 21), QPointF(24, 24))
        p.drawLine(QPointF(21, 27), QPointF(24, 24))
    elif name == "设备信息":
        p.drawRoundedRect(QRectF(10, 6, 16, 24), 3, 3)
        p.drawLine(QPointF(15, 10), QPointF(21, 10))
        p.drawEllipse(QPointF(18, 25), 1.2, 1.2)
    elif name == "性能监控":
        p.drawLine(QPointF(6, 26), QPointF(12, 18))
        p.drawLine(QPointF(12, 18), QPointF(17, 22))
        p.drawLine(QPointF(17, 22), QPointF(24, 10))
        p.drawLine(QPointF(24, 10), QPointF(29, 14))
    elif name == "远程控制":
        p.drawRoundedRect(QRectF(8, 12, 20, 14), 4, 4)
        p.drawEllipse(QPointF(18, 19), 3, 3)
        p.drawLine(QPointF(11, 19), QPointF(13, 19))
        p.drawLine(QPointF(23, 19), QPointF(25, 19))
    elif name == "诊断采集":
        p.drawLine(QPointF(6, 20), QPointF(11, 20))
        p.drawLine(QPointF(11, 20), QPointF(14, 12))
        p.drawLine(QPointF(14, 12), QPointF(17, 26))
        p.drawLine(QPointF(17, 26), QPointF(21, 17))
        p.drawLine(QPointF(21, 17), QPointF(25, 20))
        p.drawLine(QPointF(25, 20), QPointF(30, 20))
    elif name == "局域网扫描":
        p.drawArc(QRectF(8, 10, 20, 20), 45 * 16, 90 * 16)
        p.drawArc(QRectF(12, 14, 12, 12), 45 * 16, 90 * 16)
        p.setBrush(QColor(color))
        p.drawEllipse(QPointF(18, 25), 1.8, 1.8)
    elif name == "存储备份":
        p.drawRoundedRect(QRectF(5, 10, 26, 16), 3, 3)
        p.drawLine(QPointF(9, 20), QPointF(13, 20))
        p.drawEllipse(QPointF(26, 20), 1.6, 1.6)
        p.drawLine(QPointF(18, 10), QPointF(18, 6))
    elif name == "设置":
        p.drawEllipse(QPointF(18, 18), 5, 5)
        for ang in range(0, 360, 45):
            rad = math.radians(ang)
            p.drawLine(QPointF(18 + math.cos(rad) * 8, 18 + math.sin(rad) * 8),
                       QPointF(18 + math.cos(rad) * 11, 18 + math.sin(rad) * 11))
        p.drawEllipse(QPointF(18, 18), 11, 11)
    else:  # 关于
        p.drawEllipse(QPointF(18, 18), 11, 11)
        p.setBrush(QColor(color))
        p.drawEllipse(QPointF(18, 14.5), 1.4, 1.4)
        p.drawLine(QPointF(18, 18), QPointF(18, 24))
    p.end()
    return QIcon(pm)


# ---------------------------------------------------------------- 采样助手 + 悬浮窗 + 触控镜像 + 多设备并行

def _stat_total(line):
    parts = line.split()
    return (int(parts[1]) + int(parts[2]) + int(parts[3]) + int(parts[4])
            + int(parts[5]) + int(parts[6]) + int(parts[7]) + int(parts[8]))


def _dev_cpu_percent2(adb, serial, prev):
    """标准 CPU 差分：prev = (total, idle)，返回 (percent, new_prev)。"""
    out = adb.shell_on(serial, "cat /proc/stat", timeout=15)
    total = idle = None
    for ln in out.splitlines():
        if ln.startswith("cpu "):
            p = ln.split()
            vals = [int(x) for x in p[1:9] if x.isdigit()]
            if len(vals) >= 5:
                total = sum(vals)
                idle = vals[3] + (vals[4] if len(vals) > 4 else 0)
            break
    if total is None:
        return None, prev
    if prev and total > prev[0]:
        dt, di = total - prev[0], idle - prev[1]
        if dt > 0:
            return max(0.0, min(100.0, (1 - di / dt) * 100)), (total, idle)
    return None, (total, idle)


def _dev_mem_percent(adb, serial):
    out = adb.shell_on(serial, "cat /proc/meminfo", timeout=15)
    vals = {}
    for line in out.splitlines():
        if ":" in line:
            k = line.split(":")[0].strip()
            v = line.split(":")[1].strip().split(" ")[0]
            if v.isdigit():
                vals[k] = int(v)
    total = vals.get("MemTotal", 0)
    avail = vals.get("MemAvailable", vals.get("MemFree", 0))
    return (total - avail) / total * 100 if total else None


def _dev_temp(adb, serial):
    out = adb.shell_on(serial, "dumpsys battery", timeout=15)
    for line in out.splitlines():
        if "temperature:" in line:
            v = line.split(":")[1].strip()
            if v.replace(".", "").isdigit():
                t = float(v) / 10.0
                return t if t > 0 else None
    return None


def _dev_net_totals(adb, serial):
    """返回 (rx_bytes, tx_bytes) 全网卡合计（lo 除外）。"""
    out = adb.shell_on(serial, "cat /proc/net/dev", timeout=15)
    rx = tx = 0
    for line in out.splitlines():
        if ":" not in line:
            continue
        name, data = line.split(":", 1)
        if name.strip() == "lo":
            continue
        cols = data.split()
        if len(cols) >= 9 and cols[8].isdigit():
            rx += int(cols[0])
            tx += int(cols[8])
    return rx, tx


def sample_device_metrics(adb, serial, state):
    """采样一台设备：返回 dict(cpu, mem, temp, rx, tx)。

    state 为该设备的跨采样状态（CPU prev / net prev），由调用方持有。
    """
    cpu, state["cpu_prev"] = _dev_cpu_percent2(adb, serial, state.get("cpu_prev"))
    mem = _dev_mem_percent(adb, serial)
    temp = _dev_temp(adb, serial)
    rx_t, tx_t = _dev_net_totals(adb, serial)
    rx = tx = None
    prev = state.get("net_prev")
    now = time.time()
    if prev:
        ptime, prx, ptx = prev
        dt = max(now - ptime, 0.001)
        rx = max((rx_t - prx) / dt / 1024, 0)
        tx = max((tx_t - ptx) / dt / 1024, 0)
    state["net_prev"] = (now, rx_t, tx_t)
    return {"cpu": cpu, "mem": mem, "temp": temp, "rx": rx, "tx": tx}


# ---------------- eMMC 健康 / 分区扫描（需 root） ----------------

_EMMC_BASE = "/sys/class/mmc_host"


def _is_root(adb, serial):
    """root 判定：adb shell 本身 uid=0，或 su 可拿到 uid=0。

    兼容两种 su 语法：
    - 标准 su（SuperSU / Magisk / 多数 ROM）：`su -c id`
    - 旧版 toolbox su（Android 6 电视盒子实测）：`su 0 id`（uid 参数在前，
      `su -c id` 会报 `invalid uid/gid '-c'`）
    返回值第二个元素为执行模式：shell / su / su0。
    """
    try:
        if "uid=0" in adb.shell_on(serial, "id", timeout=10):
            return True, "shell"
        out = adb.shell_on(serial, "su -c id", timeout=15)
        if "uid=0" in out:
            return True, "su"
        out = adb.shell_on(serial, "su 0 id", timeout=15)
        if "uid=0" in out:
            return True, "su0"
    except Exception:
        pass
    return False, ""


def _root_cmd(mode, cmd):
    """把一条 shell 命令包装成 root 执行形式（mode 为 _is_root 的第二个值）。"""
    if mode == "su":
        return f"su -c '{cmd}'"
    if mode == "su0":
        return f"su 0 sh -c '{cmd}'"
    return cmd


def _root_sh(adb, serial, mode, cmd, timeout=60):
    """以 root 身份执行命令（mode 为 _is_root 返回的第二个值）。"""
    return adb.shell_on(serial, _root_cmd(mode, cmd), timeout=timeout)


def read_emmc_health(adb, serial):
    """读取 eMMC 健康信息，返回 (info_dict, 错误说明)。

    兼容三种节点布局：
    - /sys/class/mmc_host/mmcX/mmcX:YYYY/（标准布局）
    - /sys/block/mmcblkN/device/（部分老内核导出的快捷路径，Android 6 实测）
    - 寿命节点 life_time（成对）或 lifetime_a / lifetime_b（分离）
    注意：Android 6 toolbox 的 `ls <符号链接>` 只回显链接本身，必须带尾斜杠。
    """
    rooted, mode = _is_root(adb, serial)
    if not rooted:
        return None, "设备未 root：eMMC 健康节点需要 root 权限读取。"

    def rd(path):
        out = _root_sh(adb, serial, mode, f"cat {path}").strip()
        if "No such file" in out or "Permission denied" in out:
            return ""
        return out.splitlines()[-1].strip() if out else ""

    # ① 找到一个包含 cid 的设备目录
    bases = []
    out = _root_sh(adb, serial, mode, f"ls {_EMMC_BASE}/")
    for host in (x.strip() for x in out.split() if x.strip().startswith("mmc")):
        sub = _root_sh(adb, serial, mode, f"ls {_EMMC_BASE}/{host}/")
        for d in sub.split():
            d = d.strip()
            if re.match(r"^%s:[0-9a-fA-F]{4}$" % re.escape(host), d):
                bases.append(f"{_EMMC_BASE}/{host}/{d}")
    # ② /sys/block/mmcblk*/device 快捷路径兜底
    blkout = _root_sh(adb, serial, mode, "ls /sys/block/")
    for blk in blkout.split():
        blk = blk.strip()
        if re.match(r"^mmcblk[0-9]+$", blk):
            bases.append(f"/sys/block/{blk}/device")

    for base in bases:
        cid = rd(f"{base}/cid")
        if not cid:
            continue
        info = {
            "cid": cid,
            "manid": rd(f"{base}/manfid") or f"0x{cid[0:2]}",
            "oemid": rd(f"{base}/oemid") or cid[2:4],
            "name": rd(f"{base}/name") or cid[4:14].lstrip("0").strip() or "未知",
            "date": rd(f"{base}/date") or "",
            "fwrev": rd(f"{base}/fwrev") or rd(f"{base}/fwrev") or "",
            "pre_eol": rd(f"{base}/pre_eol_info"),
            "life_a": "",
            "life_b": "",
            "size_sectors": "",
        }
        # 寿命：life_time 成对（"0xA 0xB"）或 lifetime_a/b 分离
        pair = rd(f"{base}/life_time")
        if pair:
            info["life_a"] = pair.split()[0] if pair.split() else ""
            info["life_b"] = pair.split()[1] if len(pair.split()) > 1 else ""
        if not info["life_a"]:
            info["life_a"] = rd(f"{base}/lifetime_a")
        if not info["life_b"]:
            info["life_b"] = rd(f"{base}/lifetime_b")
        blk_dir = base.replace("/device", "") if "/device" in base else base
        size = (rd(f"{blk_dir}/size") or rd(f"{blk_dir}/block/mmcblk0/size")
                or rd("/sys/block/mmcblk0/size"))
        if size.isdigit():
            info["size_sectors"] = size
            info["capacity_gb"] = int(size) * 512 / (1024 ** 3)
        # 健康结论
        verdict = []
        try:
            eol = int(info["pre_eol"], 16) if info["pre_eol"] else None
        except ValueError:
            eol = None
        if eol == 1:
            verdict.append("寿命状态：正常")
        elif eol == 2:
            verdict.append("寿命状态：⚠ 预留块即将耗尽，建议备份")
        elif eol == 3:
            verdict.append("寿命状态：‼ 预留块临界，尽快更换存储")
        elif eol is not None:
            verdict.append(f"寿命状态：未知（pre_eol={info['pre_eol']}）")
        else:
            verdict.append("寿命状态：设备未提供磨损节点（旧主控/非 eMMC）")
        try:
            a = int(info["life_a"], 16) if info["life_a"] else None
            b = int(info["life_b"], 16) if info["life_b"] else None
            if a is not None or b is not None:
                pct = max(v for v in (a, b) if v is not None) * 10
                verdict.append(f"已用寿命约 {pct}%")
        except ValueError:
            pass
        info["verdict"] = "；".join(verdict)
        return info, ""
    return None, "未找到可读取的 eMMC 设备节点（设备可能使用 UFS 存储，暂不支持）。"


def list_partitions(adb, serial):
    """扫描 by-name 分区表，返回 [(分区名, 设备路径, 大小MB)]。"""
    rooted, mode = _is_root(adb, serial)
    if not rooted:
        raise RuntimeError("设备未 root：分区表与 dd 备份需要 root 权限。")
    out = _root_sh(adb, serial, mode, "ls -l /dev/block/by-name")
    if "No such file" in out or not out.strip():
        out = _root_sh(adb, serial, mode,
                       "ls -l /dev/block/platform/*/by-name")
    mapping = {}   # name -> device
    for line in out.splitlines():
        m = re.match(r".*?([\w.\-]+)\s*->\s*/dev/block/([\w./]+)\s*$", line)
        if not m:
            m2 = re.match(r"lrwxrwxrwx\s+\S+\s+\S+\s+\S+\s+\S+\s+"
                          r"([\w.\-]+)\s*->\s*/dev/block/([\w./]+)", line)
            m = m2 if m2 else m
        if m:
            mapping[m.group(1)] = f"/dev/block/{m.group(2)}"
    if not mapping:
        # 兜底：逐行宽松解析 "xxx -> /dev/block/yyy"
        for line in out.splitlines():
            m = re.search(r"([\w.\-]+)\s*->\s*(/dev/block/[\w./]+)", line)
            if m:
                mapping[m.group(1)] = m.group(2)
    # 大小：/proc/partitions（blocks 为 KB）
    sizes = {}
    pout = adb.shell_on(serial, "cat /proc/partitions", timeout=15)
    for line in pout.splitlines():
        p = line.split()
        if len(p) == 4 and p[3].startswith("mmcblk"):
            try:
                sizes[p[3]] = int(p[2])
            except ValueError:
                pass
    rows = []
    for name in sorted(mapping):
        dev = mapping[name]
        kb = sizes.get(dev.rsplit("/", 1)[-1], 0)
        rows.append((name, dev, kb // 1024))
    return rows


class FloatPerfWindow(QDialog):
    """性能悬浮小窗：置顶无边框，实时显示 CPU/内存/温度/上下行。"""

    def __init__(self, main):
        super().__init__(None)
        self.main = main
        self.serial = main.serial
        self.setWindowTitle("性能悬浮窗")
        self.setWindowFlags(Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self._drag = None
        self._state = {}
        self._closing = False

        root = QVBoxLayout(self)
        root.setContentsMargins(10, 8, 10, 8)
        root.setSpacing(4)
        head = QHBoxLayout()
        head.addWidget(QLabel(self.serial or "未连接"))
        head.addStretch(1)
        pin = QPushButton("✕")
        pin.setFixedWidth(24)
        pin.setStyleSheet("QPushButton{border:none;color:#94A3B8;font-weight:700;}")
        pin.clicked.connect(self.close)
        head.addWidget(pin)
        root.addLayout(head)
        grid = QGridLayout()
        grid.setSpacing(2)
        self.lbl = {}
        items = (("CPU", "— %"), ("内存", "— %"), ("温度", "— °C"),
                 ("↓", "—"), ("↑", "—"))
        for i, (name, _) in enumerate(items):
            cap = QLabel(name)
            cap.setObjectName("FieldLabel")
            val = QLabel("—")
            val.setStyleSheet("font-size:15px;font-weight:700;")
            grid.addWidget(cap, i // 3, (i % 3) * 2)
            grid.addWidget(val, i // 3, (i % 3) * 2 + 1)
            self.lbl[name] = val
        root.addLayout(grid)
        note = QLabel("拖动移动 · 自动跟随采样")
        note.setObjectName("Hint")
        root.addWidget(note)

        # 恢复位置
        geo = self.main.cfg["float_geo"]
        if geo:
            try:
                x, y = (int(v) for v in geo.split(","))
                self.move(x, y)
            except Exception:
                pass

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(2000)
        self.refresh()

    def refresh(self):
        if self._closing:
            return
        if not self.main.connected:
            for v in self.lbl.values():
                v.setText("—")
            return
        adb = self.main.adb
        serial = self.main.serial

        def job():
            return sample_device_metrics(adb, serial, self._state)

        def done(m):
            self.lbl["CPU"].setText(
                f"{m['cpu']:.0f} %" if m["cpu"] is not None else "— %")
            self.lbl["内存"].setText(
                f"{m['mem']:.0f} %" if m["mem"] is not None else "— %")
            self.lbl["温度"].setText(
                f"{m['temp']:.1f} °C" if m["temp"] is not None else "— °C")
            self.lbl["↓"].setText(
                f"{m['rx']:.1f} KB/s" if m["rx"] is not None else "—")
            self.lbl["↑"].setText(
                f"{m['tx']:.1f} KB/s" if m["tx"] is not None else "—")

        _keep(self.main, self.worker(job, on_done=done, on_fail=lambda e: None))

    def worker(self, fn, on_done=None, on_fail=None):
        w = Worker(fn)
        if on_done:
            w.signals.done.connect(on_done)
        if on_fail:
            w.signals.fail.connect(on_fail)
        QThreadPool.globalInstance().start(w)
        return w

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._drag = e.globalPosition().toPoint() - self.frameGeometry().topLeft()
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if self._drag is not None and e.buttons() & Qt.LeftButton:
            self.move(e.globalPosition().toPoint() - self._drag)
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        self._drag = None
        self.main.cfg["float_geo"] = f"{self.x()},{self.y()}"
        super().mouseReleaseEvent(e)

    def closeEvent(self, e):
        self._closing = True
        self.timer.stop()
        if hasattr(self.main, "float_perf_win") and self.main.float_perf_win is self:
            self.main.float_perf_win = None
            self.main.page("性能监控").sync_float_btn()
        super().closeEvent(e)


class TouchMirrorDialog(QDialog):
    """触控镜像窗：截屏轮询实时画面 + scrcpy 触控注入（对标开心电视助手直控）。

    画面：exec-out screencap 轮询（约 0.8s/帧，带宽占用远低于视频流）；
    注入：scrcpy 控制通道（低延迟），不可用时自动回退 adb input tap/swipe。
    """

    REFRESH_MS = 800

    def __init__(self, main):
        super().__init__(main)
        self.main = main
        self.session = None       # scrcpy TouchSession
        self.session_ok = False
        self._press_pos = None
        self._img_size = (0, 0)
        self._busy = False
        self.setWindowTitle("触控镜像（鼠标直控设备）")
        self.resize(430, 720)
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(8)

        head = QHBoxLayout()
        title = QLabel("触控镜像")
        title.setObjectName("DialogTitle")
        head.addWidget(title)
        head.addStretch(1)
        head.addWidget(QLabel(f"{self.main.serial}"))
        root.addLayout(head)

        self.preview = QLabel("正在建立画面…")
        self.preview.setObjectName("PreviewBox")
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setMinimumSize(380, 500)
        self.preview.setCursor(Qt.PointingHandCursor)
        self.preview.mousePressEvent = self._press
        self.preview.mouseReleaseEvent = self._release
        root.addWidget(self.preview, 1)

        self.status = QLabel("启动中…")
        self.status.setObjectName("Hint")
        self.status.setWordWrap(True)
        root.addWidget(self.status)
        row = QHBoxLayout()
        self.chk_session = QCheckBox("scrcpy 触控注入（推荐，低延迟）")
        self.chk_session.setChecked(True)
        self.chk_session.toggled.connect(self._rebuild_session)
        row.addWidget(self.chk_session)
        row.addStretch(1)
        btn_close = QPushButton("关闭")
        btn_close.clicked.connect(self.close)
        row.addWidget(btn_close)
        root.addLayout(row)

        wh = self._screen_wh()
        self.wh = wh
        self._start_session()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh_preview)
        self.timer.start(self.REFRESH_MS)
        self.drain_timer = QTimer(self)
        self.drain_timer.timeout.connect(self._drain)
        self.drain_timer.start(4000)
        self.refresh_preview()

    # ---------- 会话 ----------
    def _screen_wh(self):
        try:
            out = self.main.adb.shell("wm size")
            seg = out.strip().splitlines()[-1]
            wh = tuple(int(x) for x in seg.split(":")[1].strip().split("x"))
            if len(wh) == 2:
                return wh
        except Exception:
            pass
        return (1080, 1920)

    def _start_session(self):
        self._stop_session()
        if not self.chk_session.isChecked():
            self.session = None
            self.session_ok = False
            return
        try:
            from scrcpy_touch import TouchSession
            self.session = TouchSession(
                self.main.adb, self.main.serial,
                asset_path("scrcpy-server.jar"), self.wh[0], self.wh[1])
            self.session.start()
            self.session_ok = True
        except Exception as exc:
            self.session = None
            self.session_ok = False
            self.status.setText(
                f"scrcpy 触控不可用（{str(exc)[:80]}），已回退 adb input 注入。")

    def _stop_session(self):
        if self.session:
            try:
                self.session.stop()
            except Exception:
                pass
        self.session = None
        self.session_ok = False

    def _rebuild_session(self):
        self._start_session()
        if self.session_ok:
            self.status.setText("scrcpy 触控注入已启用。")

    def _drain(self):
        if self.session_ok and self.session:
            self.session.drain()

    # ---------- 画面 ----------
    def refresh_preview(self):
        if self._busy or not self.main.connected:
            return
        self._busy = True
        adb = self.main.adb
        serial = self.main.serial

        def job():
            rc, out, err = adb.run(
                ["-s", serial, "exec-out", "screencap", "-p"],
                timeout=20, binary=True)
            return out if rc == 0 and out[:4] == b"\x89PNG" else b""

        def done(blob):
            self._busy = False
            if blob:
                pm = QPixmap()
                pm.loadFromData(blob, "PNG")
                self._img_size = (pm.width(), pm.height())
                self.preview.setPixmap(pm.scaled(
                    self.preview.size(), Qt.KeepAspectRatio,
                    Qt.SmoothTransformation))
                if not self.status.text():
                    self.status.setText(
                        "鼠标点击=点按，拖拽=滑动；画面每 0.8 秒刷新。")

        def fail(e):
            self._busy = False
            self.preview.setText("画面获取失败（设备断开？）")

        _keep(self.main, self.main_page_worker(job, on_done=done, on_fail=fail))

    def main_page_worker(self, fn, on_done=None, on_fail=None):
        w = Worker(fn)
        if on_done:
            w.signals.done.connect(on_done)
        if on_fail:
            w.signals.fail.connect(on_fail)
        QThreadPool.globalInstance().start(w)
        return w

    # ---------- 鼠标 → 注入 ----------
    def _to_device(self, pos):
        """预览区坐标 → 设备坐标（保持纵横比映射）。"""
        pm = self.preview.pixmap()
        if pm is not None:
            pw, ph = pm.width(), pm.height()
        else:
            pw, ph = self.preview.width(), self.preview.height()
        iw, ih = self._img_size or self.wh
        if not iw or not ih:
            return 0, 0
        ox, oy = (self.preview.width() - pw) / 2, (self.preview.height() - ph) / 2
        x = (pos.x() - ox) / max(pw, 1) * iw
        y = (pos.y() - oy) / max(ph, 1) * ih
        return int(max(0, min(iw - 1, x))), int(max(0, min(ih - 1, y)))

    def _press(self, e):
        if e.button() == Qt.LeftButton:
            self._press_pos = e.position().toPoint()

    def _release(self, e):
        if self._press_pos is None:
            return
        p1, p2 = self._press_pos, e.position().toPoint()
        self._press_pos = None
        d1 = self._to_device(p1)
        dist = ((p2.x() - p1.x()) ** 2 + (p2.y() - p1.y()) ** 2) ** 0.5
        try:
            if dist < 8:
                if self.session_ok:
                    self.session.tap(*d1)
                else:
                    self.main.adb.shell(f"input tap {d1[0]} {d1[1]}", timeout=15)
            else:
                d2 = self._to_device(p2)
                if self.session_ok:
                    self.session.swipe(d1[0], d1[1], d2[0], d2[1], 220)
                else:
                    self.main.adb.shell(
                        f"input swipe {d1[0]} {d1[1]} {d2[0]} {d2[1]} 220", timeout=15)
        except Exception as exc:
            self.status.setText(f"注入失败：{str(exc)[:80]}")

    def closeEvent(self, e):
        self.timer.stop()
        self.drain_timer.stop()
        self._stop_session()
        super().closeEvent(e)


class MultiMonitorDialog(QDialog):
    """多设备并行监控：所有在线设备同时刷新 CPU/内存/温度/网速。

    每台设备独立 Worker 线程采样（adb shell_on 不污染全局 serial），
    刷新周期 2.5 秒；状态（CPU/net prev）按 serial 隔离。
    """

    REFRESH_MS = 2500

    def __init__(self, adb, parent=None, dark=False):
        super().__init__(parent)
        self.adb = adb
        self._state = {}      # serial -> {cpu_prev, net_prev}
        self._busy = set()
        self.setWindowTitle("多设备并行监控")
        self.resize(760, 10)
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)

        head = QHBoxLayout()
        title = QLabel("多设备并行监控")
        title.setObjectName("DialogTitle")
        head.addWidget(title)
        head.addStretch(1)
        self.lbl_hint = QLabel("每 2.5 秒并行刷新一轮")
        self.lbl_hint.setObjectName("Hint")
        head.addWidget(self.lbl_hint)
        root.addLayout(head)

        self.cards = {}
        self.grid_host = QWidget()
        self.grid = QGridLayout(self.grid_host)
        self.grid.setSpacing(10)
        root.addWidget(self.grid_host)
        self.empty = QLabel("未发现在线设备。")
        self.empty.setObjectName("Hint")
        root.addWidget(self.empty)

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh_all)
        self.reload_devices()
        self.timer.start(self.REFRESH_MS)

    def reload_devices(self):
        try:
            devs = [s for s, st in self.adb.devices() if st == "device"]
        except Exception:
            devs = []
        for serial in list(self.cards):
            if serial not in devs:
                w = self.cards.pop(serial)
                self.grid.removeWidget(w)
                w.deleteLater()
                self._state.pop(serial, None)
        cols = 3
        for i, serial in enumerate(sorted(set(devs) - set(self.cards))):
            self.cards[serial] = self._make_card(serial)
        for i, serial in enumerate(sorted(self.cards)):
            self.grid.addWidget(self.cards[serial], i // cols, i % cols)
        self.empty.setVisible(not self.cards)

    def _make_card(self, serial):
        card = QFrame()
        card.setObjectName("Card")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(4)
        name = QLabel(serial)
        name.setStyleSheet("font-weight:700;")
        lay.addWidget(name)
        vals = {}
        for label in ("CPU", "内存", "温度", "↓", "↑"):
            v = QLabel("—")
            v.setStyleSheet("font-size:14px;font-weight:700;")
            vals[label] = v
        row1 = QHBoxLayout()
        row1.addWidget(QLabel("CPU"))
        row1.addWidget(vals["CPU"])
        row1.addStretch(1)
        row1.addWidget(QLabel("内存"))
        row1.addWidget(vals["内存"])
        row2 = QHBoxLayout()
        row2.addWidget(QLabel("温度"))
        row2.addWidget(vals["温度"])
        row2.addStretch(1)
        row2.addWidget(QLabel("↓"))
        row2.addWidget(vals["↓"])
        row2.addWidget(QLabel("↑"))
        row2.addWidget(vals["↑"])
        lay.addLayout(row1)
        lay.addLayout(row2)
        card._vals = vals
        return card

    def refresh_all(self):
        try:
            devs = [s for s, st in self.adb.devices() if st == "device"]
        except Exception:
            devs = []
        known = set(self.cards)
        if set(devs) != known:
            self.reload_devices()
        for serial in self.cards:
            if serial in self._busy:
                continue
            self._busy.add(serial)
            adb = self.adb
            state = self._state.setdefault(serial, {})

            def job(s=serial):
                return sample_device_metrics(adb, s, state)

            def done(m, s=serial):
                self._busy.discard(s)
                vals = self.cards[s]._vals
                vals["CPU"].setText(f"{m['cpu']:.0f} %" if m["cpu"] is not None else "—")
                vals["内存"].setText(f"{m['mem']:.0f} %" if m["mem"] is not None else "—")
                vals["温度"].setText(
                    f"{m['temp']:.1f}°C" if m["temp"] is not None else "—")
                vals["↓"].setText(f"{m['rx']:.1f}" if m["rx"] is not None else "—")
                vals["↑"].setText(f"{m['tx']:.1f}" if m["tx"] is not None else "—")

            def fail(_e, s=serial):
                self._busy.discard(s)

            w = Worker(job)
            w.signals.done.connect(done)
            w.signals.fail.connect(fail)
            QThreadPool.globalInstance().start(w)

    def closeEvent(self, e):
        self.timer.stop()
        super().closeEvent(e)


# ---------------- 广告与预装清理 ----------------

AD_PKG_LIST = [
    # (包名, 说明, 分类)  分类: ad=广告/推送 bloat=预装精简
    ("com.miui.msa", "小米系统广告组件（开屏/插屏广告源头）", "ad"),
    ("com.miui.systemAdSolution", "小米广告解决方案服务", "ad"),
    ("com.miui.analytics", "小米分析/埋点上报", "ad"),
    ("com.xiaomi.analytics", "小米统计上报（新机型）", "ad"),
    ("com.miui.hybrid", "快应用服务（信息流推广入口）", "ad"),
    ("com.miui.hybrid.accessory", "快应用周边服务", "ad"),
    ("com.miui.news", "小米资讯（信息流广告）", "ad"),
    ("com.miui.browser.common", "浏览器推广组件", "ad"),
    ("com.adups.fota", "FOTA 升级服务（部分固件夹带信息收集）", "ad"),
    ("com.adups.fota.sysoper", "FOTA 系统辅助进程", "ad"),
    ("com.tianci.app", "汇聚安装/推广服务（电视盒常见）", "ad"),
    ("com.coocaa.upservice", "电视推广升级服务", "ad"),
    ("com.xiaomi.gamecenter", "小米游戏中心", "bloat"),
    ("com.xiaomi.gamecenter.sdk.service", "游戏中心 SDK 服务", "bloat"),
    ("com.xiaomi.mipicks", "小米应用商店", "bloat"),
    ("com.xiaomi.jr", "小米金融", "bloat"),
    ("com.mipay.wallet", "小米钱包", "bloat"),
    ("com.xiaomi.payment", "小米支付", "bloat"),
    ("com.miui.player", "小米音乐", "bloat"),
    ("com.miui.videoplayer", "小米视频", "bloat"),
    ("com.miui.reader", "小米阅读", "bloat"),
    ("com.xiaomi.midrop", "小米互传（Mi Drop）", "bloat"),
    ("com.miui.feedback", "用户反馈", "bloat"),
    ("com.miui.bugreport", "Bug 反馈上报", "bloat"),
    ("com.miui.touchassistant", "悬浮球", "bloat"),
    ("com.xiaomi.scanner", "小米扫一扫", "bloat"),
    ("com.xiaomi.simactivate.service", "运营商激活服务", "bloat"),
    ("com.miui.weather2", "小米天气（桌面插件依赖，慎停用）", "bloat"),
]


class AdCleanDialog(QDialog):
    """广告/预装清理：扫描已装包 → 勾选 → 停用/卸载/恢复（--user 0 可恢复）。"""

    def __init__(self, main):
        super().__init__(main)
        self.main = main
        self.setWindowTitle("广告与预装清理")
        self.resize(680, 560)
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)

        title = QLabel("广告与预装清理")
        title.setObjectName("DialogTitle")
        root.addWidget(title)
        hint = QLabel(
            "「停用」= pm disable-user --user 0（可完全恢复）；"
            "「卸载」= pm uninstall --user 0（仅移除用户 0，恢复用「恢复」按钮）；"
            "系统分区文件不会被删除，恢复出厂即可彻底还原。停用系统组件前请确认用途，"
            "电视盒子优先停用「广告/推送」类。")
        hint.setObjectName("Hint")
        hint.setWordWrap(True)
        root.addWidget(hint)

        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["", "包名", "说明", "分类"])
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(2, QHeaderView.Stretch)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        root.addWidget(self.table, 1)

        self.status = QLabel("点击「扫描」检测设备上已安装的可清理项。")
        self.status.setObjectName("Hint")
        self.status.setWordWrap(True)
        root.addWidget(self.status)

        row = QHBoxLayout()
        btn_scan = QPushButton("扫描")
        btn_scan.setObjectName("PrimaryButton")
        btn_scan.clicked.connect(self.scan)
        b_dis = QPushButton("停用所选")
        b_dis.setObjectName("SoftButton")
        b_dis.clicked.connect(lambda: self.act("disable"))
        b_un = QPushButton("卸载所选")
        b_un.setObjectName("DangerButton")
        b_un.clicked.connect(lambda: self.act("uninstall"))
        b_re = QPushButton("恢复所选")
        b_re.setObjectName("GhostButton")
        b_re.setToolTip("pm enable / install-existing：把停用或卸载的应用恢复回来")
        b_re.clicked.connect(lambda: self.act("restore"))
        btn_close = QPushButton("关闭")
        btn_close.clicked.connect(self.close)
        for b in (btn_scan, b_dis, b_un, b_re, btn_close):
            row.addWidget(b)
        row.addStretch(1)
        root.addLayout(row)
        self.scan()

    def scan(self):
        adb = self.main.adb
        serial = self.main.serial

        def job():
            return adb.shell_on(serial, "pm list packages", timeout=30)

        def done(out):
            installed = set()
            for ln in out.splitlines():
                ln = ln.strip()
                if ln.startswith("package:"):
                    installed.add(ln.split(":", 1)[1].split(":")[0])
            rows = [it for it in AD_PKG_LIST if it[0] in installed]
            self.table.setRowCount(len(rows))
            for i, (pkg, desc, cat) in enumerate(rows):
                cb = QTableWidgetItem()
                cb.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled)
                cb.setCheckState(
                    Qt.Checked if cat == "ad" else Qt.Unchecked)
                self.table.setItem(i, 0, cb)
                self.table.setItem(i, 1, QTableWidgetItem(pkg))
                self.table.setItem(i, 2, QTableWidgetItem(desc))
                self.table.setItem(i, 3, QTableWidgetItem(
                    "广告/推送" if cat == "ad" else "预装精简"))
            self.status.setText(
                f"扫描完成：设备上共匹配到 {len(rows)} 个可清理项"
                + ("。" if rows else "（该设备很干净）。"))

        self._ad_worker(job, done)

    def _ad_worker(self, fn, on_done, on_fail=None):
        """跑后台任务的便捷入口（走主窗线程池，结果回 UI 线程）。"""
        w = Worker(fn)
        if on_done:
            w.signals.done.connect(on_done)
        if on_fail:
            w.signals.fail.connect(on_fail)
        QThreadPool.globalInstance().start(w)
        return w

    def _selected(self):
        pkgs = []
        for i in range(self.table.rowCount()):
            if self.table.item(i, 0).checkState() == Qt.Checked:
                pkgs.append(self.table.item(i, 1).text())
        return pkgs

    def act(self, mode):
        pkgs = self._selected()
        if not pkgs:
            self.status.setText("请先勾选要处理的项目。")
            return
        if mode == "uninstall" and QMessageBox.warning(
                self, "确认卸载",
                f"将对 {len(pkgs)} 个包执行 pm uninstall --user 0（可通过「恢复」还原）。"
                "确定继续？",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        adb = self.main.adb
        serial = self.main.serial

        def job():
            results = []
            for pkg in pkgs:
                if mode == "disable":
                    cmd = f"pm disable-user --user 0 {pkg}"
                elif mode == "uninstall":
                    cmd = f"pm uninstall --user 0 {pkg}"
                else:
                    cmd = f"pm enable {pkg}; cmd package install-existing {pkg}"
                out = adb.shell_on(serial, cmd, timeout=30)
                ok = ("Success" in out or "Enabled" in out
                      or "已" in out or mode == "restore" and "not installed" not in out)
                results.append((pkg, ok, out.strip()[:60]))
            return results

        def done(results):
            ok_n = sum(1 for _, ok, _ in results if ok)
            log = "\n".join(
                f"{'✓' if ok else '✗'} {pkg}：{msg}" for pkg, ok, msg in results)
            self.status.setText(
                f"{mode}:成功 {ok_n}/{len(results)}\n{log}")
            self.scan()

        self.main.page("应用管理")._ad_scan_worker(job, done)


class DevicesPage(BasePage):
    """设备列表（v1.18 P0）：在线设备卡片 + 最近连接 + 手动连接/配对/扫描入口。

    复用 DeviceCard / Main.ip_input / Main.connect_device 与 Config.known_devices，
    切换设备统一走 MainWindow._activate_serial / connect_serial，避免多处维护状态。
    """

    def __init__(self, main):
        super().__init__(main)
        self._devices = []
        self._model_cache = {}     # serial -> 型号描述（避免每次刷新都读 getprop）
        self._cards = []

        root = add_page_header(self, "设备列表", "Devices")
        hdr = self._page_header

        def _act(text, fn, obj="GhostButton"):
            b = QPushButton(text)
            b.setObjectName(obj)
            b.clicked.connect(fn)
            hdr.add_action(b)
            return b

        _act("刷新设备", self.refresh, "SoftButton")
        _act("无线配对", lambda: self.main.pair_device())
        _act("扫描网段", lambda: (self.main.goto_page("局域网扫描"),
                                 self.main.page("局域网扫描").start_scan()))

        # ---- 在线设备卡片 ----
        online = Card("在线设备")
        self.lbl_online = QLabel("正在获取设备列表…")
        self.lbl_online.setObjectName("Hint")
        online.add(self.lbl_online)
        self.card_grid = QGridLayout()
        self.card_grid.setContentsMargins(0, 0, 0, 0)
        self.card_grid.setSpacing(10)
        online.add_layout(self.card_grid)
        root.addWidget(online)

        # ---- 最近连接 + 手动连接 ----
        row = QHBoxLayout()
        row.setSpacing(12)

        known = Card("最近连接")
        self.known_table = QTableWidget(0, 3)
        self.known_table.setHorizontalHeaderLabels(["设备", "最近连接", "状态"])
        self.known_table.horizontalHeader().setHighlightSections(False)
        self.known_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.known_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.known_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.known_table.verticalHeader().setVisible(False)
        self.known_table.verticalHeader().setDefaultSectionSize(30)
        self.known_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.known_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.known_table.setMinimumHeight(150)
        self.known_table.itemDoubleClicked.connect(lambda *_: self.connect_known())
        known.add(self.known_table)
        krow = QHBoxLayout()
        self.btn_know_conn = QPushButton("连接所选")
        self.btn_know_conn.setObjectName("PrimaryButton")
        self.btn_know_conn.clicked.connect(self.connect_known)
        self.btn_know_del = QPushButton("移除记录")
        self.btn_know_del.setObjectName("GhostButton")
        self.btn_know_del.clicked.connect(self.remove_known)
        krow.addWidget(self.btn_know_conn)
        krow.addWidget(self.btn_know_del)
        krow.addStretch(1)
        known.add_layout(krow)
        row.addWidget(known, 1)

        manual = Card("手动连接")
        manual.add(self._hint("输入设备 IP 与 ADB 端口（电视 / 盒子通常为 5555）；"
                              "Android 11+ 无线调试请先「无线配对」。"))
        ip_row = QHBoxLayout()
        ip_row.addWidget(QLabel("IP 地址"))
        self.ip_edit = QLineEdit()
        self.ip_edit.setObjectName("FieldInput")
        self.ip_edit.setPlaceholderText("192.168.76.73")
        ip_row.addWidget(self.ip_edit, 1)
        ip_row.addWidget(QLabel("端口"))
        self.port_edit = QLineEdit("5555")
        self.port_edit.setObjectName("FieldInput")
        self.port_edit.setFixedWidth(72)
        ip_row.addWidget(self.port_edit)
        manual.add_layout(ip_row)
        mrow = QHBoxLayout()
        self.btn_manual = QPushButton("连接设备")
        self.btn_manual.setObjectName("PrimaryButton")
        self.btn_manual.clicked.connect(self.connect_manual)
        self.btn_manual_pair = QPushButton("无线配对")
        self.btn_manual_pair.setObjectName("GhostButton")
        self.btn_manual_pair.clicked.connect(lambda: self.main.pair_device())
        mrow.addWidget(self.btn_manual)
        mrow.addWidget(self.btn_manual_pair)
        mrow.addStretch(1)
        manual.add_layout(mrow)
        self.lbl_manual = QLabel("")
        self.lbl_manual.setObjectName("Hint")
        self.lbl_manual.setWordWrap(True)
        manual.add(self.lbl_manual)
        row.addWidget(manual, 1)
        root.addLayout(row, 1)
        self.refresh_known()

    @staticmethod
    def _hint(text):
        lab = QLabel(text)
        lab.setObjectName("Hint")
        lab.setWordWrap(True)
        return lab

    def showEvent(self, e):
        super().showEvent(e)
        self.refresh()

    def refresh(self):
        """后台读取 adb devices，渲染卡片并按需补查型号。"""
        def job():
            return self.adb.devices()

        self.worker(job, on_done=self.set_devices,
                    on_fail=lambda e: self.lbl_online.setText(f"读取设备失败：{e}"))

    def _fetch_models(self, serials):
        """后台补查在线设备型号；与 refresh_devices 并发回调互不覆盖。"""
        def job():
            out = {}
            for serial in serials:
                try:
                    out[serial] = self.adb.shell_on(
                        serial, "getprop ro.product.model", timeout=6).strip()
                except Exception:
                    out[serial] = ""
            return out

        def done(models):
            self._model_cache.update({k: v for k, v in models.items() if v})
            self._render_cards()

        self.worker(job, on_done=done)

    def set_devices(self, devs):
        """MainWindow.refresh_devices 回调：立即刷新在线卡片并自愈型号缓存。"""
        self._devices = list(devs or [])
        self._render_cards()
        self.refresh_known()
        missing = [s for s, st in self._devices
                   if st == "device" and not self._model_cache.get(s)]
        if missing:
            self._fetch_models(missing)

    def _render_cards(self):
        for i in reversed(range(self.card_grid.count())):
            w = self.card_grid.itemAt(i).widget()
            if w:
                w.setParent(None)
        self._cards = []
        online = [(s, st) for s, st in self._devices if st == "device"]
        self.lbl_online.setText(
            f"共 {len(self._devices)} 台 ADB 设备，其中 {len(online)} 台在线"
            + ("　·　点击卡片即可切换当前设备" if online else ""))
        if not self._devices:
            self.lbl_online.setText("暂无 ADB 设备。请先连接设备，或在下方输入 IP 手动连接。")
            return
        cols = 3 if len(self._devices) >= 3 else max(1, len(self._devices))
        cur = self.main.serial if self.main.connected else ""
        for idx, (serial, state) in enumerate(self._devices):
            model = self._model_cache.get(serial, "")
            sub = (f"{model}　·　" if model else "") + (
                "网络设备" if ":" in serial else "USB 设备")
            card = DeviceCard(serial, state, current=(serial == cur),
                              dark=self.main.is_dark(), subtitle=sub)
            card.clicked.connect(self.activate)
            self.card_grid.addWidget(card, idx // cols, idx % cols)
            self._cards.append(card)

    def activate(self, serial: str):
        """切换当前设备（在线卡片 / 最近连接统一入口）。"""
        if not serial:
            return
        online = dict(self._devices).get(serial) == "device" or ":" not in serial
        if online:
            self.main._activate_serial(serial)
            self.main._conn_state = "ok"
            self.main._apply_conn_style()
            self.main.refresh_devices()
            info = self.main.page("设备信息")
            if info is not None:
                info.refresh()
        else:
            self.main.connect_serial(serial)
        self.main.banner.show_msg(f"已切换到设备 {serial}", "ok", 5000)

    def refresh_known(self):
        items = self.main.cfg["known_devices"] or []
        online = {s for s, st in self._devices if st == "device"}
        self.known_table.setRowCount(len(items))
        for i, it in enumerate(items):
            serial = str(it.get("serial", ""))
            self.known_table.setItem(i, 0, QTableWidgetItem(serial))
            self.known_table.setItem(i, 1, QTableWidgetItem(str(it.get("last", ""))))
            self.known_table.setItem(i, 2, QTableWidgetItem(
                "在线" if serial in online else "离线"))
        self.known_table.resizeRowsToContents()

    def _selected_known(self):
        row = self.known_table.currentRow()
        items = self.main.cfg["known_devices"] or []
        if 0 <= row < len(items):
            return items[row]
        return None

    def connect_known(self):
        it = self._selected_known()
        if it:
            self.activate(str(it.get("serial", "")))

    def remove_known(self):
        it = self._selected_known()
        if not it:
            return
        items = [x for x in (self.main.cfg["known_devices"] or [])
                 if x.get("serial") != it.get("serial")]
        self.main.cfg["known_devices"] = items
        self.main.cfg.save()
        self.refresh_known()

    def connect_manual(self):
        ip = self.ip_edit.text().strip()
        port = self.port_edit.text().strip() or "5555"
        parts = ip.split(".")
        if len(parts) != 4 or not all(p.isdigit() and 0 <= int(p) <= 255 for p in parts):
            self.lbl_manual.setText("IP 格式不正确，请输入 4 段数字，例如 192.168.76.73")
            return
        if not port.isdigit() or not (1 <= int(port) <= 65535):
            self.lbl_manual.setText("端口应为 1–65535 的数字")
            return
        self.lbl_manual.setText(f"正在连接 {ip}:{port} …")
        self.main.ip_input.set_value(ip)
        try:
            self.main.ip_input.port.setValue(int(port))
        except Exception:
            pass
        # 复用主窗口连接流程（状态条、记住设备、首页刷新、MAC 等全部联动）
        self.main.connect_device()
        QTimer.singleShot(1500, lambda: self.lbl_manual.setText(
            f"已发起连接 {ip}:{port}，结果见顶部提示。"))


class FilesPage(BasePage):
    """文件管理独立页（v1.18 P0）：本地 / 设备双栏 + 任务队列 + 设备侧文件操作。

    复用 `_ls_dir_listing` / `_parse_ls_line` / `RemoteDirDialog` / `AdbClient.push/pull`
    （含中文路径 ASCII 中转），不改动远控页内嵌的老 `FilePanel`。
    """

    def __init__(self, main):
        super().__init__(main)
        self._queue = []
        self._busy = False
        self._remote_entries = []

        root = add_page_header(self, "文件管理", "Files")
        hdr = self._page_header
        for text, fn, obj in (
            ("刷新", self.refresh_all, "SoftButton"),
            ("新建设备目录", self.remote_mkdir, "GhostButton"),
            ("打开本地目录", self.open_local_dir, "GhostButton"),
        ):
            b = QPushButton(text)
            b.setObjectName(obj)
            b.clicked.connect(fn)
            hdr.add_action(b)

        split = QSplitter(Qt.Horizontal)
        split.setChildrenCollapsible(False)

        # ---- 左：本地文件 ----
        local = Card("本地文件")
        lr = QHBoxLayout()
        self.local_edit = QLineEdit(str(app_dir()))
        self.local_edit.setObjectName("FieldInput")
        self.local_edit.setCursorPosition(0)
        self.local_edit.returnPressed.connect(self.list_local)
        b_up = QPushButton("上级")
        b_up.setObjectName("GhostButton")
        b_up.clicked.connect(self.local_parent)
        b_pick = QPushButton("浏览")
        b_pick.setObjectName("GhostButton")
        b_pick.clicked.connect(self.pick_local_dir)
        lr.addWidget(QLabel("目录"))
        lr.addWidget(self.local_edit, 1)
        lr.addWidget(b_up)
        lr.addWidget(b_pick)
        local.add_layout(lr)
        self.local_table = self._make_table()
        self.local_table.cellDoubleClicked.connect(self.local_open_entry)
        local.add(self.local_table, 1)
        split.addWidget(local)

        # ---- 中：操作按钮 ----
        mid = QWidget()
        ml = QVBoxLayout(mid)
        ml.setContentsMargins(6, 40, 6, 0)
        ml.setSpacing(8)
        self.btn_upload = QPushButton("上传 →")
        self.btn_upload.setObjectName("PrimaryButton")
        self.btn_upload.setToolTip("把本地选中的文件上传到设备当前目录")
        self.btn_upload.clicked.connect(self.upload_files)
        self.btn_download = QPushButton("← 下载")
        self.btn_download.setObjectName("SoftButton")
        self.btn_download.setToolTip("把设备选中的文件/目录下载到本地当前目录")
        self.btn_download.clicked.connect(self.download_selected)
        self.btn_rename = QPushButton("重命名")
        self.btn_rename.setObjectName("GhostButton")
        self.btn_rename.setToolTip("重命名设备当前目录中选中的文件或目录")
        self.btn_rename.clicked.connect(self.remote_rename)
        self.btn_delete = QPushButton("删除")
        self.btn_delete.setObjectName("DangerButton")
        self.btn_delete.setToolTip("删除设备当前目录中选中的文件或目录（需确认）")
        self.btn_delete.clicked.connect(self.remote_delete)
        for b in (self.btn_upload, self.btn_download, self.btn_rename, self.btn_delete):
            b.setFixedWidth(96)
            ml.addWidget(b)
        ml.addStretch(1)
        split.addWidget(mid)

        # ---- 右：设备文件 ----
        remote = Card("设备文件")
        rr = QHBoxLayout()
        self.remote_edit = QLineEdit("/sdcard")
        self.remote_edit.setObjectName("FieldInput")
        self.remote_edit.returnPressed.connect(self.list_remote)
        b_rup = QPushButton("上级")
        b_rup.setObjectName("GhostButton")
        b_rup.clicked.connect(self.remote_parent)
        b_rread = QPushButton("读取")
        b_rread.setObjectName("SoftButton")
        b_rread.clicked.connect(self.list_remote)
        b_rbrowse = QPushButton("浏览")
        b_rbrowse.setObjectName("GhostButton")
        b_rbrowse.clicked.connect(self.pick_remote_dir)
        rr.addWidget(QLabel("目录"))
        rr.addWidget(self.remote_edit, 1)
        rr.addWidget(b_rup)
        rr.addWidget(b_rread)
        rr.addWidget(b_rbrowse)
        remote.add_layout(rr)
        self.remote_table = self._make_table()
        self.remote_table.cellDoubleClicked.connect(self.remote_open_entry)
        remote.add(self.remote_table, 1)
        split.addWidget(remote)
        split.setStretchFactor(0, 1)
        split.setStretchFactor(1, 0)
        split.setStretchFactor(2, 1)
        root.addWidget(split, 1)

        # ---- 底部：任务队列 ----
        tasks = Card("传输队列")
        self.queue_table = QTableWidget(0, 4)
        self.queue_table.setHorizontalHeaderLabels(["任务", "方向", "状态", "说明"])
        self.queue_table.horizontalHeader().setHighlightSections(False)
        self.queue_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.queue_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.queue_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.queue_table.horizontalHeader().setSectionResizeMode(3, QHeaderView.Stretch)
        self.queue_table.verticalHeader().setVisible(False)
        self.queue_table.verticalHeader().setDefaultSectionSize(26)
        self.queue_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.queue_table.setMinimumHeight(90)
        self.queue_table.setMaximumHeight(130)
        tasks.add(self.queue_table)
        root.addWidget(tasks)

    @staticmethod
    def _make_table():
        t = QTableWidget(0, 3)
        t.setHorizontalHeaderLabels(["名称", "大小", "修改时间"])
        t.horizontalHeader().setHighlightSections(False)
        t.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        t.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        t.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeToContents)
        t.verticalHeader().setVisible(False)
        t.verticalHeader().setDefaultSectionSize(28)
        t.setEditTriggers(QTableWidget.NoEditTriggers)
        t.setSelectionBehavior(QTableWidget.SelectRows)
        t.setMinimumHeight(140)
        return t

    @staticmethod
    def _fill_table(table, rows):
        table.setRowCount(len(rows))
        for i, (name, size, mtime, is_dir) in enumerate(rows):
            it = QTableWidgetItem(name)
            it.setData(Qt.UserRole, "dir" if is_dir else "file")
            it.setToolTip("双击进入目录" if is_dir else name)
            table.setItem(i, 0, it)
            table.setItem(i, 1, QTableWidgetItem("—" if is_dir else str(size)))
            table.setItem(i, 2, QTableWidgetItem(str(mtime)))
        table.resizeRowsToContents()

    def showEvent(self, e):
        super().showEvent(e)
        self.refresh_all()

    def refresh_all(self):
        self.list_local()
        # 未连接设备时只刷新本地栏，避免 require_device() 弹模态框
        if self.main.connected:
            self.list_remote()

    def _local_path(self):
        return self.local_edit.text().strip() or str(app_dir())

    def _remote_path(self):
        return self.remote_edit.text().strip() or "/sdcard"

    @staticmethod
    def _safe_remote(path):
        """阻止路径穿越与空路径，设备侧命令只允许在绝对路径下操作。"""
        p = (path or "").strip()
        if not p.startswith("/") or ".." in p.split("/"):
            raise ValueError("设备路径须为绝对路径且不能包含 '..'")
        return p

    def list_local(self):
        self.local_table.setRowCount(0)   # 切换目录立即清空，避免误选上一目录的行
        p = Path(self._local_path())
        try:
            rows = []
            if p.is_dir():
                for e in sorted(p.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower())):
                    try:
                        st = e.stat()
                        size = human_size(st.st_size) if e.is_file() else "—"
                        mt = datetime.datetime.fromtimestamp(st.st_mtime).strftime("%m-%d %H:%M")
                    except OSError:
                        size, mt = "—", ""
                    rows.append((e.name + ("/" if e.is_dir() else ""), size, mt,
                                 e.is_dir()))
            self._fill_table(self.local_table, rows)
        except OSError as exc:
            self.main.banner.show_msg(f"读取本地目录失败：{exc}", "err")

    def local_open_entry(self, row, _col=0):
        it = self.local_table.item(row, 0)
        if not it or it.data(Qt.UserRole) != "dir":
            return
        self.local_edit.setText(str(Path(self._local_path()) / it.text().rstrip("/")))
        self.list_local()

    def local_parent(self):
        p = Path(self._local_path())
        self.local_edit.setText(str(p.parent) if str(p.parent) != str(p) else str(p))
        self.list_local()

    def pick_local_dir(self):
        d = QFileDialog.getExistingDirectory(self, "选择本地目录", self._local_path())
        if d:
            self.local_edit.setText(d)
            self.list_local()

    def open_local_dir(self):
        p = self._local_path()
        if Path(p).is_dir():
            QDesktopServices.openUrl(QUrl.fromLocalFile(p))

    def list_remote(self):
        if not self.require_device():
            return
        path = self._remote_path()
        self.remote_table.setRowCount(0)   # 切换目录立即清空，避免误选上一目录的行

        def job():
            out = _ls_dir_listing(self.adb, path)
            return [r for line in out.splitlines() if (r := _parse_ls_line(line))]

        def done(rows):
            self._remote_entries = rows
            self._fill_table(self.remote_table, rows)

        self.worker(job, on_done=done,
                    on_fail=lambda e: self.main.banner.show_msg(
                        f"读取设备目录失败：{explain_adb_error(str(e))['hint']}", "err"))

    def remote_open_entry(self, row, _col=0):
        it = self.remote_table.item(row, 0)
        if not it or it.data(Qt.UserRole) != "dir":
            return
        self.remote_edit.setText(f"{self._remote_path().rstrip('/')}/{it.text().rstrip('/')}")
        self.list_remote()

    def remote_parent(self):
        cur = self._remote_path().rstrip("/")
        if cur in ("", "/"):
            return
        self.remote_edit.setText(cur.rsplit("/", 1)[0] or "/")
        self.list_remote()

    def pick_remote_dir(self):
        if not self.require_device():
            return
        dlg = RemoteDirDialog(self.adb, self._remote_path(), self)
        if dlg.exec() == QDialog.Accepted:
            self.remote_edit.setText(dlg.selected())
            self.list_remote()

    # ---- 任务队列：串行执行，避免并发 adb 争抢 ----
    def _enqueue(self, desc, direction, fn, on_done=None):
        row = self.queue_table.rowCount()
        self.queue_table.insertRow(row)
        self.queue_table.setItem(row, 0, QTableWidgetItem(desc))
        self.queue_table.setItem(row, 1, QTableWidgetItem(direction))
        self.queue_table.setItem(row, 2, QTableWidgetItem("排队中"))
        self.queue_table.setItem(row, 3, QTableWidgetItem(""))
        self._queue.append((row, desc, fn, on_done))
        self._pump_queue()

    def _pump_queue(self):
        if self._busy or not self._queue:
            return
        self._busy = True
        row, desc, fn, on_done = self._queue.pop(0)
        self.queue_table.setItem(row, 2, QTableWidgetItem("进行中…"))

        def done(result):
            self._busy = False
            self.queue_table.setItem(row, 2, QTableWidgetItem("完成"))
            self.queue_table.setItem(row, 3, QTableWidgetItem(str(result or "")))
            if on_done:
                on_done()
            self._pump_queue()

        def fail(exc):
            self._busy = False
            self.queue_table.setItem(row, 2, QTableWidgetItem("失败"))
            self.queue_table.setItem(row, 3, QTableWidgetItem(str(exc)[:120]))
            self.main.banner.show_msg(f"文件任务失败：{exc}", "err", 8000)
            self._pump_queue()

        self.worker(fn, on_done=done, on_fail=fail)

    def upload_files(self):
        if not self.require_device():
            return
        files, _ = QFileDialog.getOpenFileNames(self, "选择要上传的本地文件", self._local_path())
        if not files:
            return
        try:
            remote_dir = self._safe_remote(self._remote_path())
        except ValueError as exc:
            self.main.banner.show_msg(str(exc), "err")
            return
        for src in files:
            name = Path(src).name
            dst = f"{remote_dir.rstrip('/')}/{name}"

            def job(s=src, d=dst):
                rc, o, e = self.adb.push(s, d, timeout=600)
                if rc != 0:
                    raise RuntimeError((e or o or "推送失败").strip()[:160])
                return f"→ {name}"

            self._enqueue(f"上传 {name}", "→", job, on_done=self.list_remote)

    def _selected_remote(self):
        row = self.remote_table.currentRow()
        if 0 <= row < len(self._remote_entries):
            return self._remote_entries[row]
        return None

    def download_selected(self):
        if not self.require_device():
            return
        sel = self._selected_remote()
        if not sel:
            self.main.banner.show_msg("请先在右侧设备文件列表选中一项", "info")
            return
        name, _size, _mtime, is_dir = sel
        name = name.rstrip("/")
        try:
            remote = self._safe_remote(f"{self._remote_path().rstrip('/')}/{name}")
        except ValueError as exc:
            self.main.banner.show_msg(str(exc), "err")
            return
        local_dir = Path(self._local_path())

        def job():
            rc, o, e = self.adb.pull(remote, str(local_dir), timeout=600)
            if rc != 0:
                raise RuntimeError((e or o or "拉取失败").strip()[:160])
            return f"← {name}"

        self._enqueue(f"下载 {name}{'/' if is_dir else ''}", "←", job,
                      on_done=self.list_local)

    def remote_mkdir(self):
        if not self.require_device():
            return
        name, ok = QInputDialog.getText(self, "新建设备目录", "目录名：")
        if not ok or not name.strip():
            return
        name = name.strip().strip("/")
        if not name or "/" in name or name in (".", ".."):
            self.main.banner.show_msg("目录名不能包含 '/' 或为 '.'/'..'", "err")
            return
        try:
            target = self._safe_remote(f"{self._remote_path().rstrip('/')}/{name}")
        except ValueError as exc:
            self.main.banner.show_msg(str(exc), "err")
            return

        def job():
            out = self.adb.shell(f'mkdir -p "{target}"', timeout=20)
            if out.strip().lower().startswith("mkdir:"):
                raise RuntimeError(out.strip()[:160])
            return target

        self._enqueue(f"新建目录 {name}", "目录", job, on_done=self.list_remote)

    def remote_rename(self):
        if not self.require_device():
            return
        sel = self._selected_remote()
        if not sel:
            self.main.banner.show_msg("请先选中要重命名的设备文件 / 目录", "info")
            return
        old_name = sel[0].rstrip("/")
        new_name, ok = QInputDialog.getText(
            self, "重命名", "新名称：", text=old_name)
        if not ok or not new_name.strip() or new_name.strip() == old_name:
            return
        new_name = new_name.strip().strip("/")
        if "/" in new_name or new_name in (".", ".."):
            self.main.banner.show_msg("新名称不能包含 '/' 或为 '.'/'..'", "err")
            return
        try:
            base = self._remote_path().rstrip("/")
            old = self._safe_remote(f"{base}/{old_name}")
            new = self._safe_remote(f"{base}/{new_name}")
        except ValueError as exc:
            self.main.banner.show_msg(str(exc), "err")
            return

        def job():
            out = self.adb.shell(f'mv "{old}" "{new}"', timeout=30)
            if out.strip().lower().startswith("mv:"):
                raise RuntimeError(out.strip()[:160])
            return f"{old_name} → {new_name}"

        self._enqueue(f"重命名 {old_name}", "重命名", job, on_done=self.list_remote)

    def remote_delete(self):
        if not self.require_device():
            return
        sel = self._selected_remote()
        if not sel:
            self.main.banner.show_msg("请先选中要删除的设备文件 / 目录", "info")
            return
        name = sel[0].rstrip("/")
        if QMessageBox.warning(
                self, "确认删除",
                f"将从设备删除：\n{self._remote_path().rstrip('/')}/{name}\n"
                "此操作不可恢复，确认继续？",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        try:
            target = self._safe_remote(f"{self._remote_path().rstrip('/')}/{name}")
        except ValueError as exc:
            self.main.banner.show_msg(str(exc), "err")
            return

        def job():
            out = self.adb.shell(f'rm -rf "{target}"', timeout=60)
            if out.strip().lower().startswith("rm:"):
                raise RuntimeError(out.strip()[:160])
            return target

        self._enqueue(f"删除 {name}", "删除", job, on_done=self.list_remote)


class StoragePage(BasePage):
    """存储健康与固件备份独立页（v1.18 P0，需 root）。

    复用 read_emmc_health / list_partitions / _is_root / _root_cmd / _root_sh。
    备份：dd 读到设备 /sdcard 中转 → pull → 计算 SHA256 并写 .sha256 旁文件。
    恢复：默认禁用，须显式勾选风险确认 + 弹窗二次确认 + 镜像大小校验，才允许
    dd 写回分区；避免误操作变砖。
    """

    def __init__(self, main):
        super().__init__(main)
        self._parts = []
        self._emmc = None
        self._backup_dir = None

        root = add_page_header(self, "存储健康 / 固件备份", "Storage & Firmware")
        hdr = self._page_header
        for text, fn, obj in (
            ("刷新全部", self.refresh_all, "SoftButton"),
            ("导出报告", self.export_report, "GhostButton"),
            ("打开备份目录", self.open_backup_dir, "GhostButton"),
        ):
            b = QPushButton(text)
            b.setObjectName(obj)
            b.clicked.connect(fn)
            hdr.add_action(b)

        # ---- eMMC 健康卡 ----
        emmc = Card("eMMC 存储健康")
        erow = QHBoxLayout()
        self.btn_emmc = QPushButton("检测存储健康")
        self.btn_emmc.setObjectName("PrimaryButton")
        self.btn_emmc.clicked.connect(self.check_emmc)
        self.lbl_emmc = QLabel("—")
        self.lbl_emmc.setObjectName("Hint")
        self.lbl_emmc.setWordWrap(True)
        erow.addWidget(self.btn_emmc)
        erow.addWidget(self.lbl_emmc, 1)
        emmc.add_layout(erow)
        self.health_table = QTableWidget(0, 2)
        self.health_table.setHorizontalHeaderLabels(["项目", "数值"])
        self.health_table.horizontalHeader().setHighlightSections(False)
        self.health_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.health_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.health_table.verticalHeader().setVisible(False)
        self.health_table.verticalHeader().setDefaultSectionSize(26)
        self.health_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.health_table.setMinimumHeight(64)
        self.health_table.setMaximumHeight(96)
        emmc.add(self.health_table)
        root.addWidget(emmc)

        split = QSplitter(Qt.Horizontal)
        split.setChildrenCollapsible(False)

        # ---- 左：分区表 ----
        parts = Card("分区表（/dev/block/by-name）")
        prow = QHBoxLayout()
        self.part_filter = QLineEdit()
        self.part_filter.setObjectName("FieldInput")
        self.part_filter.setPlaceholderText("过滤分区名，如 boot / recovery")
        self.part_filter.textChanged.connect(self._render_parts)
        self.btn_parts = QPushButton("扫描分区")
        self.btn_parts.setObjectName("SoftButton")
        self.btn_parts.clicked.connect(self.scan_parts)
        prow.addWidget(self.part_filter, 1)
        prow.addWidget(self.btn_parts)
        parts.add_layout(prow)
        self.part_table = QTableWidget(0, 3)
        self.part_table.setHorizontalHeaderLabels(["分区", "设备节点", "大小(MB)"])
        self.part_table.horizontalHeader().setHighlightSections(False)
        self.part_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.part_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.part_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.part_table.verticalHeader().setVisible(False)
        self.part_table.verticalHeader().setDefaultSectionSize(28)
        self.part_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.part_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.part_table.setMinimumHeight(120)
        parts.add(self.part_table, 1)
        parts.add(self._hint("建议只备份 boot / recovery / misc 等小分区；"
                             "system / data 分区很大，耗时且占空间。"))
        split.addWidget(parts)

        # ---- 右：备份与恢复 ----
        ops = Card("固件备份与恢复")
        ops.add(self._hint(
            "备份用 dd 只读导出分区，pull 到本地并生成 .sha256 校验；"
            "恢复会**覆盖设备分区**，务必确认镜像与分区匹配，操作前自行备份。"))
        self.lbl_out = QLabel("输出目录：—")
        self.lbl_out.setObjectName("Hint")
        self.lbl_out.setWordWrap(True)
        ops.add(self.lbl_out)
        brow = QHBoxLayout()
        self.btn_backup = QPushButton("备份所选分区")
        self.btn_backup.setObjectName("PrimaryButton")
        self.btn_backup.clicked.connect(self.backup_selected)
        self.btn_restore = QPushButton("恢复所选分区…")
        self.btn_restore.setObjectName("DangerButton")
        self.btn_restore.setEnabled(False)
        self.btn_restore.clicked.connect(self.restore_selected)
        brow.addWidget(self.btn_backup)
        brow.addWidget(self.btn_restore)
        brow.addStretch(1)
        ops.add_layout(brow)
        self.chk_risk = QCheckBox("我已知晓：恢复分区会覆盖设备固件，可能导致设备无法启动")
        self.chk_risk.stateChanged.connect(self._sync_restore_btn)
        ops.add(self.chk_risk)
        self.lbl_result = QLabel("等待操作…")
        self.lbl_result.setObjectName("Hint")
        self.lbl_result.setWordWrap(True)
        ops.add(self.lbl_result)
        self.backup_table = QTableWidget(0, 2)
        self.backup_table.setHorizontalHeaderLabels(["本地备份文件", "大小"])
        self.backup_table.horizontalHeader().setHighlightSections(False)
        self.backup_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.backup_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.backup_table.verticalHeader().setVisible(False)
        self.backup_table.verticalHeader().setDefaultSectionSize(26)
        self.backup_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.backup_table.setMinimumHeight(60)
        ops.add(self.backup_table, 1)
        split.addWidget(ops)
        split.setStretchFactor(0, 1)
        split.setStretchFactor(1, 1)
        root.addWidget(split, 1)

    @staticmethod
    def _hint(text):
        lab = QLabel(text)
        lab.setObjectName("Hint")
        lab.setWordWrap(True)
        return lab

    def showEvent(self, e):
        super().showEvent(e)
        self.refresh_all()

    def _out_dir(self):
        if not self.main.serial:
            return self.main.save_dir() / "firmware_backup"
        return self.main.save_dir() / "firmware_backup" / \
            sanitize_filename(self.main.serial)

    def refresh_all(self):
        self._backup_dir = self._out_dir()
        self.lbl_out.setText(f"输出目录：{self._backup_dir}")
        self._list_backups()
        if self.main.connected:
            self.check_emmc()
            self.scan_parts()

    def check_emmc(self):
        if not self.require_device():
            return
        self.btn_emmc.setEnabled(False)
        self.lbl_emmc.setText("正在读取 eMMC 健康节点…")
        adb, serial = self.adb, self.main.serial

        def job():
            return read_emmc_health(adb, serial)

        def done(res):
            self.btn_emmc.setEnabled(True)
            info, err = res
            if info is None:
                self._emmc = None
                self.health_table.setRowCount(0)
                self.lbl_emmc.setText(err)
                return
            self._emmc = info
            self.lbl_emmc.setText(info["verdict"])
            rows = [
                ("芯片型号", info.get("name") or "未知"),
                ("容量", f"{info['capacity_gb']:.1f} GB" if info.get("capacity_gb") else "未知"),
                ("CID", info.get("cid") or "—"),
                ("出厂日期(年/月)", f"{info.get('date')}（原始值，部分芯片不可靠）"),
                ("预 EOL 状态", info.get("pre_eol") or "—"),
                ("寿命 A / B", f"{info.get('life_a') or '—'} / {info.get('life_b') or '—'}"),
            ]
            self.health_table.setRowCount(len(rows))
            for i, (k, v) in enumerate(rows):
                self.health_table.setItem(i, 0, QTableWidgetItem(k))
                self.health_table.setItem(i, 1, QTableWidgetItem(str(v)))
            self.health_table.resizeRowsToContents()

        self.worker(job, on_done=done,
                    on_fail=lambda e: (self.btn_emmc.setEnabled(True),
                                       self.lbl_emmc.setText(f"读取失败：{e}")))

    def scan_parts(self):
        if not self.require_device():
            return
        self.btn_parts.setEnabled(False)
        self.lbl_result.setText("正在扫描分区表…")
        adb, serial = self.adb, self.main.serial

        def job():
            return list_partitions(adb, serial)

        def done(rows):
            self.btn_parts.setEnabled(True)
            self._parts = rows
            self._render_parts()
            self.lbl_result.setText(
                f"共 {len(rows)} 个命名分区。建议只备份 boot/recovery/misc 等小分区；"
                "system/data 分区很大，备份耗时且占空间。")

        def fail(e):
            self.btn_parts.setEnabled(True)
            self.lbl_result.setText(f"扫描失败：{e}")

        self.worker(job, on_done=done, on_fail=fail)

    def _render_parts(self, *_args):
        q = (self.part_filter.text() if hasattr(self, "part_filter") else "").strip().lower()
        rows = [r for r in self._parts if not q or q in r[0].lower()]
        self.part_table.setRowCount(len(rows))
        for i, (name, dev, mb) in enumerate(rows):
            self.part_table.setItem(i, 0, QTableWidgetItem(name))
            self.part_table.setItem(i, 1, QTableWidgetItem(dev))
            self.part_table.setItem(i, 2, QTableWidgetItem(str(mb)))
        self.part_table.resizeRowsToContents()

    def _selected_part(self):
        row = self.part_table.currentRow()
        q = self.part_filter.text().strip().lower()
        rows = [r for r in self._parts if not q or q in r[0].lower()]
        if 0 <= row < len(rows):
            return rows[row]
        return None

    @staticmethod
    def _sha256(path: Path):
        import hashlib
        h = hashlib.sha256()
        with open(path, "rb") as f:
            while True:
                chunk = f.read(1024 * 1024)
                if not chunk:
                    break
                h.update(chunk)
        return h.hexdigest()

    def backup_selected(self):
        if not self.require_device():
            return
        sel = self._selected_part()
        if not sel:
            self.lbl_result.setText("请先「扫描分区」并选中一个分区。")
            return
        name, dev, mb = sel
        out_dir = self._out_dir()
        out_dir.mkdir(parents=True, exist_ok=True)
        local = out_dir / f"{name}.img"
        remote = f"/sdcard/_adbtool_bak_{name}.img"
        self.btn_backup.setEnabled(False)
        self.btn_parts.setEnabled(False)
        self.lbl_result.setText(f"正在备份 {name}（约 {mb} MB）… 请勿断开设备。")
        adb, serial = self.adb, self.main.serial

        def job():
            rooted, mode = _is_root(adb, serial)
            if not rooted:
                raise RuntimeError("设备未 root，dd 读取分区被拒绝。")
            # 大分区 dd 可能远超 60 秒（实测 1600MB cache 分区 60 秒未写完），
            # 按分区 MB 估算超时（约 3MB/s 保守值）
            dd_timeout = max(120, min(1800, mb // 3))
            out = _root_sh(adb, serial, mode, f"dd if={dev} of={remote} bs=4096",
                           timeout=dd_timeout)
            if "error" in out.lower() and "bytes" not in out.lower():
                raise RuntimeError(f"dd 失败：{out.strip()[:160]}")
            rc, o, e = adb.pull(remote, str(local), timeout=1800)
            try:
                adb.shell_on(serial, f"rm -f {remote}", timeout=20)
            except Exception:
                pass
            if rc != 0 or not local.exists() or local.stat().st_size == 0:
                raise RuntimeError(f"拉取失败：{(e or o).strip()[:160]}")
            digest = self._sha256(local)
            (out_dir / f"{name}.img.sha256").write_text(
                f"{digest}  {name}.img\n", encoding="utf-8")
            return local.stat().st_size, digest

        def done(res):
            self.btn_backup.setEnabled(True)
            self.btn_parts.setEnabled(True)
            size, digest = res
            self.lbl_result.setText(
                f"备份完成：{local}（{human_size(size)}）\nSHA256：{digest}")
            self._list_backups()

        def fail(e):
            self.btn_backup.setEnabled(True)
            self.btn_parts.setEnabled(True)
            self.lbl_result.setText(f"备份失败：{e}")

        self.worker(job, on_done=done, on_fail=fail)

    def _list_backups(self):
        d = self._backup_dir or self._out_dir()
        files = sorted(d.glob("*.img")) if d.exists() else []
        self.backup_table.setRowCount(len(files))
        for i, p in enumerate(files):
            self.backup_table.setItem(i, 0, QTableWidgetItem(p.name))
            try:
                self.backup_table.setItem(i, 1, QTableWidgetItem(human_size(p.stat().st_size)))
            except OSError:
                self.backup_table.setItem(i, 1, QTableWidgetItem("—"))
        self.backup_table.resizeRowsToContents()

    def _sync_restore_btn(self, *_args):
        self.btn_restore.setEnabled(bool(self.chk_risk.isChecked() and self._selected_part()))

    def restore_selected(self):
        if not self.require_device():
            return
        sel = self._selected_part()
        if not sel or not self.chk_risk.isChecked():
            return
        name, dev, mb = sel
        img, _ = QFileDialog.getOpenFileName(
            self, f"选择要写回 {name} 分区的镜像", str(self._out_dir()), "镜像文件 (*.img)")
        if not img:
            return
        img_path = Path(img)
        size = img_path.stat().st_size
        if mb > 0 and size > mb * 1024 * 1024 * 1.1:
            self.lbl_result.setText(
                f"已拒绝：镜像 {human_size(size)} 大于分区 {name}（{mb} MB），写入会溢出。")
            return
        if QMessageBox.warning(
                self, "⚠ 危险操作：写回分区",
                f"将把\n{img}\n写入设备分区 {name}（{dev}）。\n\n"
                "写错镜像会直接导致设备无法开机，且不可撤销！\n"
                "确认设备已备份且镜像完全匹配？",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        remote = "/sdcard/_adbtool_restore.img"
        self.btn_restore.setEnabled(False)
        self.btn_backup.setEnabled(False)
        self.lbl_result.setText(f"正在写回 {name}… 请勿断电或断开设备！")
        adb, serial = self.adb, self.main.serial

        def job():
            rooted, mode = _is_root(adb, serial)
            if not rooted:
                raise RuntimeError("设备未 root，dd 写回分区被拒绝。")
            rc, o, e = adb.push(str(img_path), remote, timeout=1800)
            if rc != 0:
                raise RuntimeError(f"推送镜像失败：{(e or o).strip()[:160]}")
            dd_timeout = max(120, min(1800, mb // 3))
            out = _root_sh(adb, serial, mode,
                           f"dd if={remote} of={dev} bs=4096 conv=notrunc",
                           timeout=dd_timeout)
            try:
                adb.shell_on(serial, f"rm -f {remote}", timeout=20)
            except Exception:
                pass
            if "error" in out.lower() and "bytes" not in out.lower():
                raise RuntimeError(f"写回失败：{out.strip()[:160]}")
            return out.strip()[-160:]

        def done(out):
            self.btn_restore.setEnabled(True)
            self.btn_backup.setEnabled(True)
            self.lbl_result.setText(f"写回完成（{name}）：{out}。建议重启设备验证。")

        def fail(e):
            self.btn_restore.setEnabled(True)
            self.btn_backup.setEnabled(True)
            self.lbl_result.setText(f"写回失败：{e}")

        self.worker(job, on_done=done, on_fail=fail)

    def open_backup_dir(self):
        d = self._backup_dir or self._out_dir()
        d.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(d)))

    def export_report(self):
        d = self._backup_dir or self._out_dir()
        d.mkdir(parents=True, exist_ok=True)
        p = d / f"storage_health_{datetime.datetime.now():%Y%m%d%H%M%S}.txt"
        lines = [f"存储健康报告 · {self.main.serial or '未连接'}",
                 f"生成时间：{datetime.datetime.now():%Y-%m-%d %H:%M:%S}", ""]
        if self._emmc:
            lines.append("eMMC 信息：")
            for k, v in self._emmc.items():
                lines.append(f"  {k}: {v}")
        else:
            lines.append("eMMC 信息：未读取")
        lines.append("")
        lines.append(f"分区表（{len(self._parts)} 个）：")
        for name, dev, mb in self._parts:
            lines.append(f"  {name}\t{dev}\t{mb} MB")
        p.write_text("\n".join(lines), encoding="utf-8")
        self.main.banner.show_msg(f"已导出报告：{p}", "ok", 6000)


class HomePage(BasePage):
    """首页仪表盘（v1.17，对标开心电视助手「我的设备」）。

    上：左「屏幕预览 + 四环仪表」、右「设备摘要」；下：「快捷操作」宫格。
    未连接时给出空状态引导，不再让用户对着 18 个「—」发呆。
    """

    # (目标页面, 按钮文字, 图标类型, 图标色)
    QUICK = (
        ("屏幕截取", "截屏", "ok", "#2563EB"),
        ("屏幕录制", "录屏", "playpause", "#DC2626"),
        ("应用管理", "应用", "menu", "#16A34A"),
        ("远程控制", "遥控", "remote", "#7C3AED"),
        ("远程控制", "文件", "recent", "#0EA5E9"),
        ("性能监控", "性能", "eye", "#D97706"),
        ("诊断采集", "诊断", "info", "#64748B"),
        ("局域网扫描", "扫描", "wake", "#DB2777"),
        ("设备信息", "设备", "home", "#0F766E"),
        ("设置", "设置", "settings", "#475569"),
    )

    SUMMARY_KEYS = (
        "设备名称", "设备类型", "Android 版本", "SDK 版本", "CPU 架构",
        "处理器", "序列号", "系统 RAM", "内部存储", "Root 权限",
    )

    def __init__(self, main):
        super().__init__(main)
        self._preview_busy = False
        self._refreshing = False
        root = add_page_header(self, "我的设备", "Device Info & Monitor")
        btn = QPushButton("刷新")
        btn.setObjectName("GhostButton")
        btn.setToolTip("刷新屏幕预览、四环仪表与设备摘要")
        btn.clicked.connect(lambda: self.refresh_all(manual=True))
        self._page_header.add_action(btn)

        top = QHBoxLayout()
        top.setSpacing(TOK_SPACE)

        # ---- 左：屏幕预览 + 四环 ----
        prev_card = Card("屏幕预览")
        self.btn_preview = QPushButton("刷新画面")
        self.btn_preview.setObjectName("GhostButton")
        self.btn_preview.setToolTip("读取设备当前画面（只预览，不保存）")
        self.btn_preview.clicked.connect(self.refresh_preview)
        prev_card.add_title_widget(self.btn_preview)
        self.preview = QLabel("连接设备后显示画面")
        self.preview.setObjectName("PreviewBox")
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setMinimumHeight(120)   # 680 高窗口下四环 + 预览也要排得下
        self.preview.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        prev_card.add(self.preview, 1)
        ring_row = QHBoxLayout()
        ring_row.setSpacing(6)
        self.r_cpu = RingGauge("CPU 占用", "#2563EB")
        self.r_mem = RingGauge("内存占用", "#16A34A")
        self.r_temp = RingGauge("设备温度", "#DC2626")
        self.r_disk = RingGauge("存储占用", "#9333EA")
        for r in (self.r_cpu, self.r_mem, self.r_temp, self.r_disk):
            r.setMinimumSize(92, 94)
            ring_row.addWidget(r, 1)
        prev_card.add_layout(ring_row)
        top.addWidget(prev_card, 5)

        # ---- 右：设备摘要 ----
        info_card = Card("设备信息")
        more = QPushButton("查看全部 ›")
        more.setObjectName("LinkButton")
        more.setCursor(Qt.PointingHandCursor)
        more.clicked.connect(lambda: self.main.goto_page("设备信息"))
        info_card.add_title_widget(more)
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(6)
        self._kv = {}
        for i, key in enumerate(self.SUMMARY_KEYS):
            k = QLabel(key)
            k.setObjectName("KVKey")
            v = QLabel("—")
            v.setObjectName("KVVal")
            v.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            v.setTextInteractionFlags(Qt.TextSelectableByMouse)
            grid.addWidget(k, i, 0)
            grid.addWidget(v, i, 1)
            self._kv[key] = v
        grid.setColumnStretch(1, 1)
        info_card.add_layout(grid)
        info_card.v.addStretch(1)
        top.addWidget(info_card, 4)
        root.addLayout(top, 1)

        # ---- 下：快捷操作宫格 ----
        quick_card = Card("快捷操作")
        qgrid = QGridLayout()
        qgrid.setSpacing(8)
        for i, (page_name, text, kind, color) in enumerate(self.QUICK):
            b = QPushButton(text)
            b.setObjectName("TileButton")
            b.setIcon(key_icon(kind, color))
            b.setIconSize(QSize(20, 20))
            b.setMinimumHeight(46)
            b.setCursor(Qt.PointingHandCursor)
            b.setToolTip(f"前往「{page_name}」")
            b.clicked.connect(lambda _=False, n=page_name: self.main.goto_page(n))
            qgrid.addWidget(b, i // 5, i % 5)
        quick_card.add_layout(qgrid)
        root.addWidget(quick_card)

    # ---------- 刷新 ----------
    def showEvent(self, e):
        super().showEvent(e)
        if getattr(self.main, "connected", False):
            QTimer.singleShot(120, self.refresh_all)

    def refresh_all(self, manual=False):
        if not getattr(self.main, "connected", False):
            self._clear()
            if manual:
                self.main.banner.show_msg("尚未连接设备：先输入 IP 连接，或到「局域网扫描」发现设备。", "info", 4000)
            return
        if self._refreshing:
            return
        self._refreshing = True

        def job():
            adb = self.adb
            info = self.main.page("设备信息")
            props = adb.getprop_all()
            raw_mem = adb.shell("cat /proc/meminfo")
            mem = info._parse_meminfo(raw_mem)
            # 内存占用百分比必须用原始 /proc/meminfo 计算：mem 是给人看的格式化文本，
            # 旧实现拿它喂 _pct 永远解析不到 MemTotal → 首页内存环一直显示「—」
            mem_pct = self._pct(raw_mem, "MemTotal", ("MemAvailable", "MemFree"))
            disk = DeviceProbe(adb).storage()
            batt_t = PerfPage._parse_temp(adb)
            cpu = None
            try:
                sampler = CpuSampler()
                sampler.sample(adb)
                time.sleep(0.25)
                cpu = sampler.sample(adb)
            except Exception:
                cpu = None
            return props, mem, mem_pct, disk, batt_t, cpu

        def done(res):
            self._refreshing = False
            props, mem, mem_pct, disk, temp, cpu = res
            name = device_name_from_props(props, self.main.serial)
            model = props.get("ro.product.model", "") or name
            plat = props.get("ro.soc.model") or props.get("ro.board.platform") or "—"
            total, used, avail, pct = disk
            kv = self._kv
            kv["设备名称"].setText(model or "—")
            info = self.main.page("设备信息")
            for key, src in (("设备类型", "设备类型"), ("Android 版本", "Android 版本"),
                             ("SDK 版本", "SDK 版本"), ("Root 权限", "Root 状态")):
                val = info.fields[src].text() if src in info.fields else "—"
                kv[key].setText(val or "—")
            kv["CPU 架构"].setText(props.get("ro.product.cpu.abi", "") or "—")
            kv["处理器"].setText(plat)
            kv["序列号"].setText(props.get("ro.serialno", "") or self.main.serial or "—")
            kv["系统 RAM"].setText(self._ram_total(mem))
            kv["内部存储"].setText(
                f"{human_size(total)}（已用 {pct:.0f}%）" if total else "—")
            # 四环：CPU / 内存 / 温度 / 存储
            if cpu is not None:
                self.r_cpu.set_value(cpu)
            else:
                self.r_cpu.set_value(0, "—")
            mem_pct = mem_pct if isinstance(mem_pct, (int, float)) else None
            self.r_mem.set_value(mem_pct) if mem_pct is not None else self.r_mem.set_value(0, "—")
            if temp is not None:
                self.r_temp.set_value(min(temp, 100.0), f"{temp:.0f}°C")
            else:
                self.r_temp.set_value(0, "—")
            self.r_disk.set_value(pct) if total else self.r_disk.set_value(0, "—")
            self.preview.setText(f"已连接 {self.main.serial}\n点右上角「刷新画面」读取当前画面")

        self.worker(job, on_done=done,
                    on_fail=lambda e: (setattr(self, "_refreshing", False),
                                       self.main.banner.show_msg(f"首页刷新失败：{e}", "err", 5000)))

    def refresh_preview(self):
        if not getattr(self.main, "connected", False):
            self.main.banner.show_msg("尚未连接设备", "info", 3000)
            return
        if self._preview_busy:
            return
        self._preview_busy = True
        shot = self.main.page("屏幕截取")

        def job():
            return shot._exec_out_screencap()

        def done(data):
            self._preview_busy = False
            if not data or data[:4] != b"\x89PNG":
                self.preview.setText("读取失败：设备息屏或暂不可截屏")
                return
            pm = QPixmap()
            if pm.loadFromData(data):
                self.preview.setPixmap(pm.scaled(
                    max(320, self.preview.width() - 16),
                    max(180, self.preview.height() - 16),
                    Qt.KeepAspectRatio, Qt.SmoothTransformation))

        self.worker(job, on_done=done,
                    on_fail=lambda e: (setattr(self, "_preview_busy", False),
                                       self.preview.setText(f"读取失败：{e}")))

    def _clear(self):
        self.preview.setPixmap(QPixmap())
        self.preview.setText("未连接设备\n在顶部输入 IP 连接，或到「局域网扫描」发现设备")
        for r in (self.r_cpu, self.r_mem, self.r_temp, self.r_disk):
            r.set_value(0, "—")
        for v in self._kv.values():
            v.setText("—")

    @staticmethod
    def _ram_total(text):
        m = re.search(r"总计\s*([\d.]+\s*GB)", text or "")
        return m.group(1) if m else "—"

    @staticmethod
    def _pct(text, total_key, avail_keys):
        vals = {}
        for line in (text or "").splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                parts = v.strip().split()
                if parts and parts[0].isdigit():
                    vals[k.strip()] = int(parts[0])
        total = vals.get(total_key, 0)
        if not total:
            return None
        avail = next((vals[k] for k in avail_keys if k in vals), 0)
        return max(0.0, min(100.0, (total - avail) / total * 100))


class MainWindow(QMainWindow):
    NAV = [
        ("首页", "00"),
        ("设备列表", "01"),
        ("设备信息", "02"),
        ("屏幕截取", "03"),
        ("屏幕录制", "04"),
        ("应用管理", "05"),
        ("远程控制", "06"),
        ("文件管理", "07"),
        ("诊断采集", "08"),
        ("存储备份", "09"),
        ("性能监控", "10"),
        ("局域网扫描", "11"),
        ("设置", "12"),
        ("关于", "13"),
    ]

    # 全局搜索：各功能页的别名/关键词（小写匹配）
    SEARCH_KEYWORDS = {
        "首页": "home 总览 仪表盘 概览 快捷 我的设备",
        "设备列表": "devices 设备 在线 连接 切换 配对 known_devices 记住",
        "设备信息": "info 属性 型号 品牌 android 版本 参数",
        "屏幕截取": "截图 截屏 screenshot capture 保存",
        "屏幕录制": "录屏 录制 record video 视频",
        "应用管理": "应用 apk 安装 卸载 app 包名 启动 停止",
        "远程控制": "遥控 控制 control 鼠标 键盘 按键 文件传输 推送 拉取",
        "文件管理": "files 文件 双栏 上传 下载 重命名 删除 目录",
        "诊断采集": "诊断 日志 logcat log 快照 排障 采集 logd 重启",
        "存储备份": "storage emmc 固件 备份 恢复 分区 dd 寿命 sha256",
        "性能监控": "性能 cpu 内存 温度 网络 上下行 监控 monitor",
        "局域网扫描": "扫描 scan ip 网络 无线 连接 discover",
        "设置": "设置 配置 config 保存目录 保存路径",
        "关于": "关于 版本 更新 update 检查更新",
    }

    def __init__(self):
        super().__init__()
        self.cfg = Config()
        self.adb = AdbClient(self.cfg["adb_path"])
        self.connected = False
        self.serial = ""
        self._workers = []
        self._history = []
        self._conn_state = "idle"      # idle / ok / err
        self.float_perf_win = None     # 性能悬浮小窗（FloatPerfWindow）

        self.setWindowTitle(f"{APP_NAME} v{APP_VERSION}")
        self.resize(1320, 840)
        self.setMinimumSize(1100, 680)
        icon = self._app_icon_pixmap(64)
        if not icon.isNull():
            self.setWindowIcon(QIcon(icon))

        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        root.addWidget(self._build_header())
        root.addWidget(self._build_connbar())
        self.banner = Banner()
        self.banner.setContentsMargins(16, 8, 16, 0)
        root.addWidget(self.banner)
        root.addWidget(self._build_body(), 1)

        self.status = self.statusBar()
        self.status.setStyleSheet("QStatusBar{background:#FFFFFF;color:#94A3B8;}")

        self._apply_style()
        self.refresh_devices()
        QTimer.singleShot(300, self._update_adb_chip)
        self._picker_open = False
        QTimer.singleShot(900, self._maybe_startup_picker)
        QTimer.singleShot(4000, self._auto_check_update)

    # ---------- 顶部 ----------
    def _build_header(self):
        """标题栏：单行承载 名称 + 版本 + 作者 + 反馈邮箱 + 状态标签。"""
        bar = QWidget()
        bar.setObjectName("HeaderBar")
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(16, 8, 16, 8)
        lay.setSpacing(8)

        logo = QLabel()
        logo.setPixmap(self._app_icon_pixmap(26))
        logo.setFixedSize(26, 26)
        lay.addWidget(logo)

        title = QLabel(APP_NAME)
        title.setObjectName("AppTitle")
        lay.addWidget(title)
        ver = QLabel(f"v{APP_VERSION}")
        ver.setObjectName("AppVer")
        lay.addWidget(ver)

        meta = QLabel(f"作者：{APP_AUTHOR}　意见反馈：GitHub Issues")
        meta.setObjectName("AppMeta")
        lay.addWidget(meta)
        lay.addSpacing(12)
        lay.addStretch(1)

        self.adb_chip = StatusChip("ADB 检测中…")
        self.dev_chip = CopyChip("未连接设备", "#6B7280", "#EEF1F6")
        self.mac_chip = CopyChip("", "#475569", "#F1F5F9")
        self.mac_chip.setVisible(False)
        notice = lambda msg: self.banner.show_msg(msg, "ok", 2600)
        self.dev_chip.set_notifier(notice)
        self.mac_chip.set_notifier(notice)
        lay.addWidget(self.adb_chip)
        lay.addWidget(self.dev_chip)
        lay.addWidget(self.mac_chip)
        return bar

    @staticmethod
    def _app_icon_pixmap(size):
        """加载内置 Logo；找不到时返回空图（不报错）。"""
        cand = asset_path("app-logo.png")
        if cand.exists():
            pm = QPixmap(str(cand))
            if not pm.isNull():
                return pm.scaled(size, size, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        return QPixmap()

    # ---------- 连接条 ----------
    def _build_connbar(self):
        bar = QWidget()
        bar.setObjectName("ConnBar")
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(16, 12, 16, 12)
        lay.setSpacing(10)

        lbl = QLabel("设备 IP")
        lbl.setObjectName("FieldLabel")
        lay.addWidget(lbl)
        self.ip_input = SegmentIPInput()
        lay.addWidget(self.ip_input)

        self.btn_connect = QPushButton("连接")
        self.btn_connect.setObjectName("PrimaryButton")
        self.btn_connect.setFixedWidth(96)
        self.btn_connect.setCursor(Qt.PointingHandCursor)
        self.btn_connect.setToolTip("连接设备：成功时按钮变绿，失败时变浅红")
        self.btn_connect.clicked.connect(self.connect_device)
        lay.addWidget(self.btn_connect)

        self.btn_disconnect = QPushButton("断开")
        self.btn_disconnect.setObjectName("GhostButton")
        self.btn_disconnect.setFixedWidth(84)
        self.btn_disconnect.setToolTip("断开当前设备连接")
        self.btn_disconnect.clicked.connect(self.disconnect_device)
        self.btn_disconnect.setEnabled(False)
        lay.addWidget(self.btn_disconnect)

        self.btn_pair = QPushButton("配对")
        self.btn_pair.setObjectName("GhostButton")
        self.btn_pair.setFixedWidth(74)
        self.btn_pair.setToolTip("Android 11+ 无线调试：先配对再连接")
        self.btn_pair.clicked.connect(self.pair_device)
        lay.addWidget(self.btn_pair)

        lay.addStretch(1)

        dev_lbl = QLabel("ADB 设备")
        dev_lbl.setObjectName("FieldLabel")
        lay.addWidget(dev_lbl)
        self.device_card = DeviceCardButton()
        self.device_card.clicked.connect(self.open_device_picker)
        lay.addWidget(self.device_card)
        return bar

    def goto_scan(self):
        """跳转到局域网扫描页，并把当前 IP 前缀带入。"""
        for i, (name, _) in enumerate(self.NAV):
            if name == "局域网扫描":
                self.pages[i].prefix_edit.set_value(self._current_prefix())
                self.nav.setCurrentRow(i)
                return

    # ---------- 主体 ----------
    def _build_body(self):
        body = QWidget()
        lay = QHBoxLayout(body)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        side = QWidget()
        side.setObjectName("Sidebar")
        side.setFixedWidth(176)
        sl = QVBoxLayout(side)
        sl.setContentsMargins(12, 12, 12, 12)
        sl.setSpacing(6)
        # ---- 全局搜索：功能导航 + 已加载应用，回车直达 ----
        self.search_box = QLineEdit()
        self.search_box.setPlaceholderText("搜索功能 / 应用")
        self.search_box.setClearButtonEnabled(True)
        self.search_box.textEdited.connect(self._search_changed)
        self.search_box.returnPressed.connect(self._search_activate_first)
        sl.addWidget(self.search_box)
        self._search_popup = GlobalSearchPopup()
        self._search_popup.result_picked.connect(self._search_activated)
        self.nav = QListWidget()
        self.nav.setObjectName("NavList")
        self.nav.setIconSize(QSize(18, 18))
        for name, _ in self.NAV:
            item = QListWidgetItem(nav_icon(name), name)
            item.setSizeHint(QSize(0, 30))   # 14 项在 680 高窗口也要全部露出
            self.nav.addItem(item)
        # 预留足够高度，避免样式表生效后条目被压缩出现滚动条
        self.nav.setMinimumHeight(30 * len(self.NAV) + 8)
        self.nav.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.nav.currentRowChanged.connect(self._switch_page)
        sl.addWidget(self.nav)
        sl.addStretch(1)
        foot_logo = QLabel()
        foot_logo.setPixmap(self._app_icon_pixmap(30))
        foot_logo.setFixedSize(30, 30)
        foot_logo.setAlignment(Qt.AlignCenter)
        sl.addWidget(foot_logo, 0, Qt.AlignHCenter)
        ver = QLabel(f"v{APP_VERSION} · {APP_AUTHOR}")
        ver.setObjectName("SideFoot")
        ver.setAlignment(Qt.AlignCenter)
        sl.addWidget(ver)
        lay.addWidget(side)

        self.stack = QStackedWidget()
        self.pages = [
            HomePage(self), DevicesPage(self), InfoPage(self), ScreenshotPage(self),
            RecordPage(self), AppPage(self), ControlPage(self), FilesPage(self),
            DiagnosticsPage(self), StoragePage(self), PerfPage(self),
            ScanPage(self), SettingsPage(self), AboutPage(self),
        ]
        self.pages_map = dict(zip([n for n, _ in self.NAV], self.pages))
        for p in self.pages:
            self.stack.addWidget(p)
        lay.addWidget(self.stack, 1)
        self.nav.setCurrentRow(0)
        return body

    def page(self, name: str):
        """按导航名取页面实例（避免硬编码页号，插页不会错位）。"""
        return self.pages_map.get(name)

    def goto_page(self, name: str) -> bool:
        """按导航名切换页面（首页快捷入口、搜索、跨页跳转统一走这里）。"""
        for i, (n, _) in enumerate(self.NAV):
            if n == name:
                self.nav.setCurrentRow(i)
                return True
        return False

    def _switch_page(self, row):
        if 0 <= row < len(self.pages):
            self.stack.setCurrentIndex(row)

    # ---------- 样式 ----------
    def is_dark(self) -> bool:
        return bool(self.cfg["dark_mode"])

    def apply_theme(self):
        """按配置应用浅色/深色样式（切换后立即重刷全局）。"""
        self.setStyleSheet(build_style_sheet(self.is_dark()))
        self.status.setStyleSheet(
            f"QStatusBar{{background:{'#16202E' if self.is_dark() else '#FFFFFF'};"
            f"color:{'#7C90A8' if self.is_dark() else '#94A3B8'};}}")
        app = QApplication.instance()
        if app is not None:
            # 自绘图元（Sparkline 等）读取该属性同步换色
            app.setProperty("darkMode", self.is_dark())
            # 内联着色的胶囊（StatusChip/CopyChip）按深色表重刷
            for chip in self.findChildren(StatusChip) + self.findChildren(CopyChip):
                chip._apply_color()
            for pg in self.pages:
                hook = getattr(pg, "on_theme_changed", None)
                if callable(hook):
                    hook()
                pg.update()

    def _apply_style(self):
        self.apply_theme()

    def _update_adb_chip(self):
        if not self.adb.adb_path:
            self.adb_chip.set_state("ADB 未找到", "err")
            self.adb_chip.setToolTip("请在「设置」中指定 platform-tools 目录下的 adb.exe")
        else:
            ver = self.adb.version()
            short = ver.replace("Android Debug Bridge version ", "") if ver else "就绪"
            self.adb_chip.set_state(f"ADB {short}", "ok")
            self.adb_chip.setToolTip(self.adb.adb_path)

    # ---------- 连接逻辑 ----------
    def save_dir(self) -> Path:
        d = self.cfg["save_dir"]
        return Path(d) if d else app_dir()

    def render_name(self, tpl: str, ts: datetime.datetime) -> str:
        """按模板生成文件名。

        同时兼容「yyyyMMddHHmmss」与「YYYYMMDDHHmmss」两种写法：
        大写 MM=月、小写 mm=分，DD/dd=日，HH/hh=时，SS/ss=秒。
        """
        mapping = {
            "yyyy": ts.strftime("%Y"), "YYYY": ts.strftime("%Y"),
            "yy": ts.strftime("%y"), "YY": ts.strftime("%y"),
            "MM": ts.strftime("%m"),
            "dd": ts.strftime("%d"), "DD": ts.strftime("%d"),
            "HH": ts.strftime("%H"), "hh": ts.strftime("%H"),
            "mm": ts.strftime("%M"),
            "ss": ts.strftime("%S"), "SS": ts.strftime("%S"),
        }
        # 长键优先匹配，避免 "yyyy" 被 "yy" 抢先
        order = sorted(mapping, key=len, reverse=True)
        out, i = "", 0
        while i < len(tpl):
            matched = False
            for k in order:
                if tpl.startswith(k, i):
                    out += mapping[k]
                    i += len(k)
                    matched = True
                    break
            if not matched:
                out += tpl[i]
                i += 1
        return out

    def set_busy(self, busy: bool, text: str = ""):
        self.btn_connect.setEnabled(not busy)
        if busy:
            self.dev_chip.set_state(text or "处理中…", "busy")
        else:
            self._update_device_chip()

    def _update_device_chip(self):
        if self.connected:
            self.dev_chip.setText(f"● {self.serial} 已连接")
            self.dev_chip.set_color("#15803D", "#DCFCE7")
            self.dev_chip.set_copy_value(self.serial, f"点击复制设备地址：{self.serial}")
            if getattr(self, "_mac", ""):
                self.mac_chip.setText(f"MAC {self._mac}")
                self.mac_chip.set_copy_value(self._mac, f"点击复制 MAC：{self._mac}")
                self.mac_chip.setVisible(True)
            else:
                self.mac_chip.setVisible(False)
        else:
            self.dev_chip.setText("未连接设备")
            self.dev_chip.set_color("#6B7280", "#EEF1F6")
            self.dev_chip.set_copy_value("", "")
            self.mac_chip.setVisible(False)

    def _apply_conn_style(self):
        """连接按钮底色：绿=已连接，浅红=连接失败/已断开；断开按钮恒为浅红警示色。"""
        if self._conn_state == "ok":
            self.btn_connect.setStyleSheet(
                "QPushButton{background:#16A34A;border:1px solid #16A34A;color:#FFFFFF;}"
                "QPushButton:hover{background:#15803D;border-color:#15803D;}"
                "QPushButton:disabled{background:#86EFAC;border-color:#86EFAC;color:#F0FDF4;}")
        elif self._conn_state == "err":
            self.btn_connect.setStyleSheet(
                "QPushButton{background:#FEE2E2;border:1px solid #FCA5A5;color:#B91C1C;}"
                "QPushButton:hover{background:#FECACA;}")
        else:
            self.btn_connect.setStyleSheet("")
        if self.connected:
            self.btn_disconnect.setStyleSheet(
                "QPushButton{background:#FEE2E2;border:1px solid #FCA5A5;color:#B91C1C;}"
                "QPushButton:hover{background:#FECACA;}")
        else:
            self.btn_disconnect.setStyleSheet("")

    def connect_device(self):
        ip = self.ip_input.value()
        if not self.ip_input.is_valid():
            QMessageBox.warning(self, "IP 不合法", "请输入完整的 4 段 IP，例如 192.168.1.100")
            return
        port = self.ip_input.port_value()
        self.set_busy(True, "连接中…")
        self.banner.show_msg(f"正在连接 {ip}:{port} …", "busy", 0)

        def job():
            ok, msg, target = self.adb.connect(ip, port)
            state = self.adb.get_state(target)
            return ok, msg, target, state

        def done(res):
            ok, msg, target, state = res
            self.set_busy(False)
            if ok and state == "device":
                self.connected = True
                self.serial = target
                self.adb.serial = target
                self.btn_disconnect.setEnabled(True)
                self._conn_state = "ok"
                self._apply_conn_style()
                self._update_device_chip()
                self.banner.show_msg(
                    f"已连接 {target}，可进行截屏或其他操作。", "ok", 8000)
                self.refresh_devices()
                self.page("设备信息").refresh()
                QTimer.singleShot(1500, self._refresh_home)
                QTimer.singleShot(1800, self._remember_current_device)
                QTimer.singleShot(2200, self.run_autostart)
                self._mac = ""
                QTimer.singleShot(600, self._fetch_mac)
            else:
                self.connected = False
                self.btn_disconnect.setEnabled(False)
                self._conn_state = "err"
                self._apply_conn_style()
                self._update_device_chip()
                err = explain_adb_error(msg)
                self.banner.show_msg(
                    f"连接失败：{err['title']} — {err['hint']}"
                    + (f"（原始错误：{msg[:80]}）" if msg else ""),
                    "err", 12000)

        w = Worker(job)
        _keep(self, w)
        w.signals.done.connect(done)
        w.signals.fail.connect(self._connect_failed)
        QThreadPool.globalInstance().start(w)

    def _connect_failed(self, exc):
        self.set_busy(False)
        self._conn_state = "err"
        self._apply_conn_style()
        err = explain_adb_error(str(exc))
        self.banner.show_msg(f"连接异常：{err['title']} — {err['hint']}", "err", 8000)

    def disconnect_device(self):
        if not self.serial:
            return
        self.adb.disconnect(self.serial)
        self.connected = False
        self.btn_disconnect.setEnabled(False)
        self._conn_state = "idle"
        self._apply_conn_style()
        self._update_device_chip()
        self.banner.show_msg("已断开连接", "info", 4000)
        home = self.page("首页")
        if home is not None:
            home._clear()
        info = self.page("设备信息")
        if info is not None:
            info._clear()
        self.refresh_devices()
        scan = self.page("局域网扫描")
        if scan:
            scan.refresh_states()

    def refresh_devices(self):
        def job():
            return self.adb.devices()

        def done(devs):
            self._devices = devs
            cur = self.serial if self.connected else ""
            state = ""
            for s, st in devs:
                if s == cur:
                    state = st
                    break
            if cur:
                self.device_card.set_device(cur, state)
            else:
                online = sum(1 for _, st in devs if st == "device")
                self.device_card.set_device(count=online)
            devpage = self.page("设备列表")
            if devpage is not None:
                devpage.set_devices(devs)

        w = Worker(job)
        _keep(self, w)
        w.signals.done.connect(done)
        QThreadPool.globalInstance().start(w)

    def open_device_picker(self):
        """卡片式设备列表弹窗，选定后走统一激活流程。"""
        dlg = DeviceListDialog(self.adb, self.serial if self.connected else "", self,
                               dark=self.is_dark())
        if dlg.exec() == QDialog.Accepted and dlg.chosen:
            self._activate_serial(dlg.chosen)

    def _activate_serial(self, serial):
        """选中一台设备后的统一处理（回填 IP、标记连接、拉 MAC）。"""
        if ":" in serial:
            host, _, port = serial.partition(":")
            self.ip_input.set_value(host)
            try:
                self.ip_input.port.setValue(int(port))
            except Exception:
                pass
        self.connected = True
        self.serial = serial
        self.adb.serial = serial
        self.btn_disconnect.setEnabled(True)
        self._conn_state = "ok"
        self._apply_conn_style()
        self._update_device_chip()
        self._remember_device(serial, serial)
        self.banner.show_msg(f"已选择设备 {serial}", "ok", 4000)
        self.refresh_devices()
        QTimer.singleShot(1500, self._refresh_home)
        QTimer.singleShot(2000, self.run_autostart)
        self._mac = ""
        QTimer.singleShot(600, self._fetch_mac)
        for s, st in getattr(self, "_devices", []):
            if s == serial:
                self.device_card.set_device(serial, st)
                break
        else:
            self.device_card.set_device(serial, "device")

    # ---------- 全局搜索 ----------
    def _search_results(self, text):
        """匹配功能导航与已加载的应用列表，返回 (kind, 展示文本, payload) 列表。"""
        q = (text or "").strip().lower()
        if not q:
            return []
        out = []
        for i, (name, _) in enumerate(self.NAV):
            hay = name.lower() + " " + self.SEARCH_KEYWORDS.get(name, "")
            if q in hay:
                out.append(("nav", name, i))
        table = getattr(self.page("应用管理"), "pkg_table", None)
        if table is not None:
            found = 0
            for r in range(table.rowCount()):
                it0, it1 = table.item(r, 0), table.item(r, 1)
                pkg = it0.text() if it0 else ""
                name_t = it1.text() if it1 else ""
                if q in pkg.lower() or q in name_t.lower():
                    out.append(("app", f"{name_t or pkg}（{pkg}）", r))
                    found += 1
                    if found >= 8:
                        break
        return out

    def _search_changed(self, text):
        res = self._search_results(text)
        if not res:
            self._search_popup.hide()
            return
        self._search_popup.clear()
        for kind, label, payload in res:
            it = QListWidgetItem(f"功能 · {label}" if kind == "nav" else f"应用 · {label}")
            it.setData(Qt.UserRole, (kind, payload))
            self._search_popup.addItem(it)
        self._search_popup.setCurrentRow(0)
        pos = self.search_box.mapToGlobal(QPoint(0, self.search_box.height() + 4))
        self._search_popup.popup_at(pos, self.search_box.width(), len(res))

    def _search_activate_first(self):
        if self._search_popup.isVisible() and self._search_popup.count():
            self._search_activated(self._search_popup.item(0))
        else:
            self._search_popup.hide()

    def _search_activated(self, item):
        kind, payload = item.data(Qt.UserRole)
        self._search_popup.hide()
        self.search_box.clear()
        self.search_box.clearFocus()
        if kind == "nav":
            self.nav.setCurrentRow(payload)
            return
        for i, (name, _) in enumerate(self.NAV):
            if name == "应用管理":
                self.nav.setCurrentRow(i)
                break
        table = self.page("应用管理").pkg_table
        table.selectRow(payload)
        it = table.item(payload, 0)
        if it is not None:
            table.scrollToItem(it, QAbstractItemView.PositionAtTop)

    def pair_device(self):
        """Android 11+ 无线调试配对。"""
        if not self.adb.adb_path:
            QMessageBox.warning(self, "未找到 adb", "请先在「设置」中指定 adb 路径。")
            return
        host = self.ip_input.value() if self.ip_input.is_valid() else ""
        default = f"{host}:" if host else ""
        dlg = PairDialog(self, default)
        if dlg.exec() != QDialog.Accepted:
            return
        address, code = dlg.values()
        self.set_busy(True, "配对中…")
        self.banner.show_msg(f"正在配对 {address} …", "busy", 0)

        def job():
            return self.adb.pair(address, code)

        def done(res):
            ok, text = res
            self.set_busy(False)
            self.banner.show_msg(
                f"配对成功：{address}" if ok else f"配对失败：{text}",
                "ok" if ok else "err", 9000)
            if ok and address:
                ip = address.split(":")[0]
                self.ip_input.set_value(ip)

        w = Worker(job)
        _keep(self, w)
        w.signals.done.connect(done)
        w.signals.fail.connect(lambda e: (self.set_busy(False),
                                           self.banner.show_msg(f"配对异常：{e}", "err", 8000)))
        QThreadPool.globalInstance().start(w)

    def _current_prefix(self):
        """当前连接条 IP 的前三段（用于扫描页默认值，缺省补 1）。"""
        ip = self.ip_input.value()
        parts = [p for p in ip.split(".") if p] if ip else []
        parts = (parts + list(DEFAULT_IP_PREFIX))[:3]
        while len(parts) < 3:
            parts.append("1")
        return ".".join(parts)

    def scan_lan(self):
        """兼容入口：跳转到局域网扫描模块并立即开始扫描。"""
        self.goto_scan()
        self.page("局域网扫描").start_scan()

    # ---------- 启动设备选择 ----------
    def _auto_check_update(self):
        if self.cfg["auto_check_update"]:
            self.check_update(manual=False)

    def _maybe_startup_picker(self):
        if "--render" in sys.argv or "--check" in sys.argv:
            return
        if not self.cfg["startup_scan"] or self._picker_open:
            return
        self.show_device_picker()

    def show_device_picker(self):
        if self._picker_open:
            return
        self._picker_open = True
        try:
            dlg = DevicePickerDialog(self)
            dlg.exec()
        finally:
            self._picker_open = False

    def connect_serial(self, serial: str):
        """按 serial 连接/切换设备；USB 序列号直接选中，网络地址走 adb connect。"""
        if not serial:
            return
        if ":" in serial:
            host, _, port = serial.partition(":")
            self.ip_input.set_value(host)
            try:
                self.ip_input.port.setValue(int(port or 5555))
            except Exception:
                pass
            self.connect_device()
            return
        self.connected = True
        self.serial = serial
        self.adb.serial = serial
        self.btn_disconnect.setEnabled(True)
        self._conn_state = "ok"
        self._apply_conn_style()
        self._update_device_chip()
        self.banner.show_msg(f"已选择 USB 设备 {serial}", "ok", 5000)
        self.refresh_devices()
        self.page("设备信息").refresh()
        self._remember_device(serial, serial)
        QTimer.singleShot(1500, self._refresh_home)

    def _refresh_home(self):
        """连接后刷新首页仪表盘（设备信息页异步结果稍晚到达，故延后调用）。"""
        home = self.page("首页")
        if home is not None and self.connected:
            home.refresh_all()

    def _remember_device(self, serial: str, name: str = ""):
        """记录最近连接设备，供启动选择框展示。"""
        if not serial:
            return
        items = [x for x in (self.cfg["known_devices"] or [])
                 if isinstance(x, dict) and x.get("serial") != serial]
        items.insert(0, {
            "serial": serial,
            "name": sanitize_filename(name or serial),
            "last": datetime.datetime.now().strftime("%Y-%m-%d %H:%M"),
        })
        self.cfg["known_devices"] = items[:10]

    def _fetch_mac(self):
        """连接后读取网卡 MAC：先试常见接口，再退回 ip addr 的 link/ether。"""
        def job():
            for iface in ("wlan0", "eth0", "wlan1", "p2p0"):
                try:
                    mac = self.adb.shell(
                        f"cat /sys/class/net/{iface}/address", timeout=6).strip()
                except Exception:
                    mac = ""
                if re.fullmatch(r"([0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}", mac or ""):
                    if mac.upper() != "00:00:00:00:00:00":
                        return mac.upper()
            try:
                out = self.adb.shell("ip addr", timeout=8)
            except Exception:
                out = ""
            m = re.search(r"link/ether ([0-9a-fA-F:]{17})", out or "")
            return m.group(1).upper() if m else ""

        def done(mac):
            self._mac = mac or ""
            self._update_device_chip()

        w = Worker(job)
        _keep(self, w)
        w.signals.done.connect(done)
        QThreadPool.globalInstance().start(w)

    def check_update(self, manual=False):
        """检查 GitHub 最新 Release；发现新版本时提示下载。"""
        def job():
            req = urllib.request.Request(
                f"https://api.github.com/repos/st800820/adb-screen-tool/releases/latest",
                headers={"User-Agent": f"ADB-Screen-Tool/{APP_VERSION}",
                         "Accept": "application/vnd.github+json"})
            with urllib.request.urlopen(req, timeout=8) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            return data.get("tag_name", ""), data.get("html_url", "")

        def done(res):
            tag, url = res
            if not tag:
                if manual:
                    self.banner.show_msg("未获取到版本信息，请检查网络", "err", 6000)
                return
            if version_tuple(tag) <= version_tuple(APP_VERSION):
                if manual:
                    self.banner.show_msg(f"已是最新版本 v{APP_VERSION}", "ok", 6000)
                return
            if not manual and (self.cfg["skip_version"] or "") == tag:
                return
            box = QMessageBox(self)
            box.setWindowTitle("发现新版本")
            box.setText(f"发现新版本 <b>{tag}</b>（当前 v{APP_VERSION}）\n\n是否打开下载页？")
            dl = box.addButton("打开下载页", QMessageBox.AcceptRole)
            skip = box.addButton("跳过此版本", QMessageBox.DestructiveRole)
            box.addButton("以后再说", QMessageBox.RejectRole)
            box.exec()
            if box.clickedButton() is dl:
                QDesktopServices.openUrl(QUrl(url or (APP_REPO + "/releases")))
            elif box.clickedButton() is skip:
                self.cfg["skip_version"] = tag

        def fail(exc):
            if manual:
                self.banner.show_msg(f"检查更新失败：{exc}", "err", 7000)

        w = Worker(job)
        _keep(self, w)
        w.signals.done.connect(done)
        w.signals.fail.connect(fail)
        QThreadPool.globalInstance().start(w)

    def run_autostart(self):
        """连接成功后，按「应用启动预设」里勾选「随连接启动」的项自动拉起应用。"""
        presets = [p for p in (self.cfg["app_presets"] or [])
                   if isinstance(p, dict) and p.get("pkg") and p.get("autostart")]
        if not presets or not self.connected:
            return

        def job():
            launched = []
            for item in presets:
                try:
                    out = self.adb.shell(
                        f"monkey -p {item['pkg']} -c android.intent.category.LAUNCHER 1",
                        timeout=20)
                except Exception:
                    continue
                if "injected" in (out or "").lower():
                    launched.append(item.get("name") or item["pkg"])
            return launched

        def done(names):
            if names:
                self.banner.show_msg("已按预设自动启动：" + "、".join(names), "ok", 6000)

        w = Worker(job)
        _keep(self, w)
        w.signals.done.connect(done)
        QThreadPool.globalInstance().start(w)

    def _remember_current_device(self):
        if not self.serial:
            return
        name = self.serial
        try:
            val = self.page("设备信息").fields["设备型号 / 名称"].text()
            if val and val not in ("—", "读取中…"):
                name = val
        except Exception:
            pass
        self._remember_device(self.serial, name)

    # ---------- 历史 ----------
    def add_history(self, path):
        self._history.insert(0, path)
        self._history = self._history[:50]
        try:
            self.page("屏幕截取").refresh_history()
        except Exception:
            pass

    def closeEvent(self, event):
        for name in ("诊断采集", "屏幕录制"):
            try:
                page = self.page(name)
                if name == "诊断采集":
                    page.stop_if_running()
                else:
                    page.stop_any()
            except Exception:
                pass
        try:
            self.page("屏幕录制").stop_any()
        except Exception:
            pass
        try:
            self.page("诊断采集").stop_if_running()
        except Exception:
            pass
        self.cfg.save()
        super().closeEvent(event)


# ---------------------------------------------------------------- 样式表

STYLE_SHEET = """
* { font-family: "Microsoft YaHei UI", "Segoe UI", sans-serif; font-size: 13px; color:#1F2937; }
QMainWindow, QWidget#Central { background:#F6F8FB; }
QDialog { background:#FFFFFF; }

#HeaderBar { background:#FFFFFF; border-bottom:1px solid #E6EBF2; }
#AppTitle { color:#0F172A; font-size:16px; font-weight:700; }
#AppVer { color:#2563EB; background:#EFF6FF; border-radius:8px; padding:2px 8px; font-size:11px; font-weight:600; }
#AppMeta { color:#94A3B8; font-size:12px; }

#ConnBar { background:#FFFFFF; border-bottom:1px solid #E6EBF2; }
#Sidebar { background:#FFFFFF; border-right:1px solid #E6EBF2; }
#SideFoot { color:#94A3B8; font-size:11px; padding:0 12px; }
/* 滚动区透出页面底色：浅色不再一圈白边，深色不再露出系统白底 */
QScrollArea { background:transparent; border:none; }
QScrollArea > QWidget > QWidget { background:transparent; }

QListWidget#NavList { background:transparent; border:none; outline:none; padding:4px 6px; }
QListWidget#NavList::item {
    color:#475569; padding:7px 12px; margin:2px 4px; border-radius:8px;
    border-left:3px solid transparent;
}
QListWidget#NavList::item:hover { background:#F8FAFC; color:#0F172A; }
QListWidget#NavList::item:selected {
    background:#EFF6FF; color:#1D4ED8; font-weight:600; border-left:3px solid #2563EB;
}

/* 侧栏全局搜索 */
QLineEdit#SearchPopup, QListWidget#SearchPopup {
    background:#FFFFFF; border:1px solid #DCE3EC; border-radius:8px;
    selection-background-color:#EFF6FF; selection-color:#1D4ED8; padding:4px;
    font-size:13px;
}

/* 连接条设备卡片按钮 */
QPushButton#DeviceCard {
    background:#F8FAFC; border:1px solid #DCE3EC; border-radius:10px;
    padding:6px 14px; text-align:left; font-weight:600; color:#0F172A;
}
QPushButton#DeviceCard:hover { background:#EFF6FF; border-color:#2563EB; }
QPushButton#DeviceCard:pressed { background:#DBEAFE; }

QFrame#Card { background:#FFFFFF; border:1px solid #E6EBF2; border-radius:12px; }
QLabel#CardTitle { font-size:14px; font-weight:700; color:#0F172A; }

/* 页头与空状态（v1.17） */
#PageHeader { background:transparent; }
QLabel#PageTitle { font-size:20px; font-weight:700; color:#0F172A; }
QLabel#PageSubtitle { font-size:12px; color:#94A3B8; }
QFrame#EmptyState { background:#F8FAFC; border:1px dashed #DCE3EC; border-radius:10px; }
QLabel#EmptyTitle { color:#475569; font-size:13px; font-weight:600; }
QLabel#EmptyHint { color:#94A3B8; font-size:12px; }
QPushButton#TileButton {
    background:#FFFFFF; border:1px solid #E6EBF2; border-radius:10px;
    padding:10px 6px; color:#0F172A; font-weight:600;
}
QPushButton#TileButton:hover { background:#F8FAFC; border-color:#BFDBFE; }
QPushButton#TileButton:pressed { background:#EFF6FF; }
QPushButton#LinkButton { background:transparent; border:none; color:#2563EB; padding:2px 4px; font-weight:600; }
QPushButton#LinkButton:hover { color:#1D4ED8; }
QPushButton#CollapseButton { background:transparent; border:none; color:#2563EB; text-align:left; padding:4px 2px; font-weight:600; }
QPushButton#CollapseButton:hover { color:#1D4ED8; }
QLabel#GroupLabel { font-size:12px; font-weight:700; color:#64748B; padding-top:2px; }
QLabel#BigValue { font-size:20px; font-weight:700; color:#0F172A; }
QLabel#KVKey { color:#64748B; font-size:12px; }
QLabel#KVVal { color:#0F172A; font-size:13px; font-weight:600; }
QLabel#FieldLabel { color:#64748B; font-size:12px; }
QLabel#Hint { color:#94A3B8; font-size:12px; }
QLabel#InfoValue { font-size:13px; color:#0F172A; font-weight:700; }
QLabel#DialogTitle { font-size:20px; font-weight:700; color:#0F172A; }
/* 状态着色一律走属性选择器，深色模式在 build_style_sheet 里统一覆盖 */
QLabel#AudioNotice { color:#B45309; background:#FFFBEB; padding:6px 9px; border-radius:7px; }
QLabel#AudioNotice[level="ok"] { color:#166534; background:#F0FDF4; }
QLabel#KVVal[tone="ok"] { color:#15803D; }
QLabel#KVVal[tone="muted"] { color:#94A3B8; }
QLabel#KVVal[tone="warn"] { color:#D97706; }
QLabel#Banner { border-radius:6px; padding:8px 12px; font-size:13px; }
QLabel#Banner[kind="ok"] { color:#15803D; background:#DCFCE7; border:1px solid #86EFAC; }
QLabel#Banner[kind="err"] { color:#B91C1C; background:#FEE2E2; border:1px solid #FCA5A5; }
QLabel#Banner[kind="busy"] { color:#B45309; background:#FEF3C7; border:1px solid #FCD34D; }
QLabel#Banner[kind="info"] { color:#1D4ED8; background:#DBEAFE; border:1px solid #93C5FD; }
QPushButton#QuickTile {
    text-align:left; padding:6px 10px; font-weight:600;
    border:1px solid #E2E8F0; border-radius:8px; background:#F8FAFC;
}
QPushButton#QuickTile:hover { background:#EFF6FF; border-color:#93C5FD; }

QLineEdit, QSpinBox, QComboBox, QTimeEdit {
    background:#FFFFFF; border:1px solid #DCE3EC; border-radius:8px;
    padding:7px 10px; min-height:20px; selection-background-color:#BFDBFE;
}
QLineEdit:hover, QSpinBox:hover, QComboBox:hover, QTimeEdit:hover { border-color:#C7D2E2; }
QLineEdit:focus, QSpinBox:focus, QComboBox:focus, QTimeEdit:focus { border:1px solid #2563EB; }
QLineEdit:read-only { background:#F8FAFC; color:#475569; }
QLineEdit#IPBox { font-size:15px; font-weight:600; text-align:center; padding:7px 0; }
QLabel#IPDot { color:#94A3B8; font-size:16px; font-weight:700; }
QSpinBox::up-button, QSpinBox::down-button, QTimeEdit::up-button, QTimeEdit::down-button {
    subcontrol-origin:border; width:16px; border:none; background:transparent;
}
QSpinBox::up-button, QTimeEdit::up-button { subcontrol-position:top right; }
QSpinBox::down-button, QTimeEdit::down-button { subcontrol-position:bottom right; }
QSpinBox::up-button:hover, QSpinBox::down-button:hover,
QTimeEdit::up-button:hover, QTimeEdit::down-button:hover {
    background:#EFF6FF; border-radius:4px;
}
QComboBox::drop-down { border:none; width:24px; }
QComboBox QAbstractItemView {
    background:#FFFFFF; border:1px solid #DCE3EC; border-radius:8px;
    selection-background-color:#EFF6FF; selection-color:#1D4ED8; padding:4px;
}
QCheckBox { spacing:8px; color:#334155; }
QCheckBox::indicator { width:16px; height:16px; border:1px solid #CBD5E1; border-radius:4px; background:#FFFFFF; }
QCheckBox::indicator:checked { background:#2563EB; border-color:#2563EB; }

QPushButton {
    background:#FFFFFF; border:1px solid #DCE3EC; border-radius:8px;
    padding:7px 14px; color:#334155; font-weight:500;
}
QPushButton:hover { background:#F8FAFC; border-color:#C7D2E2; }
QPushButton:pressed { background:#EEF2F7; }
QPushButton:disabled { color:#B6C0CE; background:#F8FAFC; border-color:#E6EBF2; }
QPushButton#PrimaryButton { background:#2563EB; border:1px solid #2563EB; color:#FFFFFF; font-weight:600; }
QPushButton#PrimaryButton:hover { background:#1D4ED8; border-color:#1D4ED8; }
QPushButton#PrimaryButton:pressed { background:#1E40AF; }
QPushButton#PrimaryButton:disabled { background:#9DBBF7; border-color:#9DBBF7; color:#F5F8FF; }
QPushButton#GhostButton { background:#FFFFFF; }
QPushButton#GhostButton:hover { background:#F8FAFC; }
QPushButton#SoftButton { background:#F1F5F9; border-color:#F1F5F9; color:#334155; }
QPushButton#SoftButton:hover { background:#E8EEF6; border-color:#E8EEF6; }
QPushButton#DangerButton { background:#FEF2F2; border-color:#FECACA; color:#B91C1C; font-weight:600; }
QPushButton#DangerButton:hover { background:#FEE2E2; border-color:#FCA5A5; }
QPushButton#BigButton {
    background:#2563EB; border:none; border-radius:10px; color:#FFFFFF;
    font-size:17px; font-weight:700;
}
QPushButton#BigButton:hover { background:#1D4ED8; }
QPushButton#BigButton:disabled { background:#9DBBF7; }

/* 遥控器中心确定键 */
QPushButton#DpadCenter {
    background:#2563EB; border:none; border-radius:25px; color:#FFFFFF;
    font-size:14px; font-weight:700;
}
QPushButton#DpadCenter:hover { background:#1D4ED8; }

QLabel#PreviewBox {
    background:#F8FAFC; border:1px dashed #CBD5E1; border-radius:10px;
    color:#94A3B8; font-size:14px;
}
QTabWidget#FlatTabs::pane { border:none; background:transparent; }
QTabWidget#FlatTabs QTabBar::tab {
    background:transparent; color:#64748B; padding:6px 16px; margin-right:4px;
    border:none; border-bottom:2px solid transparent; font-weight:600;
}
QTabWidget#FlatTabs QTabBar::tab:selected { color:#2563EB; border-bottom:2px solid #2563EB; }
QTabWidget#FlatTabs QTabBar::tab:hover { color:#2563EB; }

QListWidget#HistoryList { border:1px solid #E6EBF2; border-radius:10px; background:#FFFFFF; }
QListWidget#HistoryList::item { padding:7px 10px; border-radius:6px; margin:2px 4px; }
QListWidget#HistoryList::item:selected { background:#EAF2FF; color:#0F172A; }

QPlainTextEdit#LogBox, QTextEdit#LogBox {
    background:#0B1220; color:#CBD5E1; border:1px solid #1E293B; border-radius:8px;
    font-family:Consolas, "Courier New", monospace; font-size:12px; padding:6px;
}

QTableWidget {
    background:#FFFFFF; border:1px solid #E6EBF2; border-radius:10px;
    gridline-color:#F1F5F9; alternate-background-color:#FBFCFE;
}
QHeaderView::section {
    background:#F8FAFC; color:#64748B; border:none; border-bottom:1px solid #E6EBF2;
    padding:8px 8px; font-weight:600;
}
QTableWidget::item { padding:6px; }
QTableWidget::item:selected { background:#EAF2FF; color:#0F172A; }

QFrame#MetricCard { background:#FFFFFF; border:1px solid #E6EBF2; border-radius:12px; }
QLabel#MetricName { color:#64748B; font-size:12px; }
QLabel#MetricValue { font-size:24px; font-weight:700; color:#0F172A; }
QLabel#MetricSub { color:#94A3B8; font-size:11px; }

QProgressBar {
    border:1px solid #E6EBF2; border-radius:6px; background:#F1F5F9;
    text-align:center; height:16px; color:#475569;
}
QProgressBar::chunk { background:#2563EB; border-radius:5px; }
QLabel#DiskStat { font-size:13px; font-weight:600; }
QLabel#DiskStat[role="total"] { color:#111827; }
QLabel#DiskStat[role="used"] { color:#B91C1C; }
QLabel#DiskStat[role="free"] { color:#15803D; }
QStatusBar { border-top:1px solid #E6EBF2; background:#FFFFFF; color:#94A3B8; }
QScrollBar:vertical { background:transparent; width:10px; margin:2px; }
QScrollBar::handle:vertical { background:#CBD5E1; border-radius:5px; min-height:32px; }
QScrollBar::handle:vertical:hover { background:#94A3B8; }
QScrollBar::add-line, QScrollBar::sub-line { height:0; width:0; }
QScrollBar:horizontal { background:transparent; height:10px; margin:2px; }
QScrollBar::handle:horizontal { background:#CBD5E1; border-radius:5px; min-width:32px; }
QSplitter::handle { background:#EEF2F7; }
QToolTip { background:#0F172A; color:#FFFFFF; border:none; padding:6px 9px; border-radius:6px; }
"""


# 深色模式映射：浅色 → 深色（单遍正则替换，避免链式误替换）
_DARK_MAP = {
    "#F6F8FB": "#0B1220",    # 主窗背景
    "#0F172A": "#F1F5F9",    # 主文字
    "#FFFFFF": "#16202E",    # 卡片/输入框/按钮底
    "#F8FAFC": "#1B2735",    # 悬停底、表头底
    "#E6EBF2": "#2A3A4F",    # 边框
    "#DCE3EC": "#2E3F55",    # 输入框边框
    "#EEF2F7": "#223046",    # pressed
    "#1F2937": "#E2E8F0",    # 全局字体色
    "#334155": "#CBD5E1",    # 次级文字/按钮字
    "#475569": "#94A3B8",    # 提示文字
    "#64748B": "#8FA3BD",    # FieldLabel/表头字
    "#94A3B8": "#7C90A8",    # Hint（略提亮）
    "#FBFCFE": "#121B28",    # 表格交替行
    "#F1F5F9": "#1B2735",    # 进度条底/Splitter
    "#EEF1F6": "#1B2735",    # 徽章底
    "#EAF2FF": "#1E3A5F",    # 选中底
    "#EFF6FF": "#1E3A5F",    # 导航选中底/悬停底
    "#BFDBFE": "#3B5B85",    # 输入选区
    "#CBD5E1": "#3D5270",    # 滚动条
    "#DBEAFE": "#27436B",    # pressed 蓝
    "#E2E8F0": "#2A3A4F",    # QuickTile 边框
    "#C7D2E2": "#3D5270",    # 控件 hover 边框
    "#E8EEF6": "#223046",    # SoftButton hover 底
    "#0B1220": "#0B1220",    # LogBox 背景保持近黑
}
_DARK_RE = re.compile("|".join(re.escape(k) for k in _DARK_MAP))


def build_style_sheet(dark: bool) -> str:
    """生成全局样式表：dark=False 浅色（原版），True 深色。

    深色由浅色版单遍逐色映射而来；终端 LogBox 本身就是深色面板，
    其浅色文字 #CBD5E1 先保护后还原，不受映射影响。
    """
    if not dark:
        return STYLE_SHEET
    qss = STYLE_SHEET.replace("color:#CBD5E1", "color:@@LOGTEXT@@")
    qss = _DARK_RE.sub(lambda m: _DARK_MAP[m.group(0)], qss)
    qss = qss.replace("@@LOGTEXT@@", "#CBD5E1")
    # 深色补充：DiskStat 三色（浅色版近黑不可读）+ 状态栏
    qss += """
QLabel#DiskStat[role="total"] { color:#E2E8F0; }
QLabel#DiskStat[role="used"] { color:#F87171; }
QLabel#DiskStat[role="free"] { color:#4ADE80; }
QStatusBar { border-top:1px solid #2A3A4F; background:#16202E; color:#7C90A8; }
QListWidget#NavList::item:selected { color:#9CC3F5; }
QListWidget#NavList::item:hover { color:#D7E3F2; }
QFrame#EmptyState { background:#16202E; border:1px dashed #2A3A4F; }
/* 属性着色的深色覆盖（浅色版里的暖色底在深色下太刺眼） */
QLabel#AudioNotice { color:#FCD34D; background:#3A2A12; }
QLabel#AudioNotice[level="ok"] { color:#4ADE80; background:#12301F; }
QLabel#KVVal[tone="ok"] { color:#4ADE80; }
QLabel#KVVal[tone="muted"] { color:#7C90A8; }
QLabel#KVVal[tone="warn"] { color:#FBBF24; }
QLabel#Banner[kind="ok"] { color:#86EFAC; background:#12301F; border:1px solid #1F6B3A; }
QLabel#Banner[kind="err"] { color:#FCA5A5; background:#3A1717; border:1px solid #7F1D1D; }
QLabel#Banner[kind="busy"] { color:#FCD34D; background:#3A2A12; border:1px solid #92400E; }
QLabel#Banner[kind="info"] { color:#93C5FD; background:#1E3A5F; border:1px solid #2563EB; }
/* 危险按钮 / 禁用主按钮：浅色版是浅红底、浅蓝底，深色下需压暗 */
QPushButton#DangerButton { background:#3A1717; border-color:#7F1D1D; color:#FCA5A5; }
QPushButton#DangerButton:hover { background:#4A1D1D; border-color:#991B1B; }
QPushButton#PrimaryButton:disabled { background:#2B4A7A; border-color:#2B4A7A; color:#A9C1E8; }
"""
    return qss


# ---------------------------------------------------------------- 入口

def _bootstrap_fonts():
    """离屏渲染（offscreen 平台）下系统字体库为空，手动加载中文字体保证截图正常。"""
    from PySide6.QtGui import QFontDatabase
    if QFontDatabase.families():
        return
    for f in ("C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/msyhbd.ttc",
              "C:/Windows/Fonts/simhei.ttf", "C:/Windows/Fonts/simsun.ttc",
              "C:/Windows/Fonts/segoeui.ttf"):
        if Path(f).exists():
            QFontDatabase.addApplicationFont(f)


def _check_scrcpy(adb, serial, say, out_dir):
    """screenrecord 输出异常时的兜底复验：用默认 scrcpy 引擎录 5 秒并校验产物。

    电视盒子等弱设备上设备端 screenrecord 可能只写出 1 帧 / 0.0 秒的空壳文件
    （容器合法但无法播放）。旧自检只校验 box 齐全就判「通过」，结论误导。
    这里按界面默认参数（长边 800、平滑补帧、MP4 直出）复验，录制期间注入滑动
    制造画面变化，验收标准：≥5 帧、≥2 秒、≥1 个关键帧。
    """
    import threading
    from scrcpy_record import ScrcpyRecorder
    local = out_dir / f"record_scrcpy_{datetime.datetime.now():%Y%m%d%H%M%S}.mp4"
    secs = 5.0
    say("    设备端 screenrecord 输出不可用，改用默认 scrcpy 引擎复验…")
    rec = ScrcpyRecorder(adb, serial, asset_path("scrcpy-server.jar"))
    sw, sh = 1080, 1920
    try:
        m = re.search(r"(\d+)x(\d+)", adb.shell("wm size", timeout=10))
        if m:
            sw, sh = int(m.group(1)), int(m.group(2))
    except Exception:
        pass

    def _motion():
        for i in range(int(secs) - 1):
            try:
                if i % 2 == 0:
                    cmd = (f"input swipe {sw // 2} {sh * 3 // 4} "
                           f"{sw // 4} {sh // 4} 300")
                else:
                    cmd = (f"input swipe {sw // 4} {sh // 4} "
                           f"{sw // 2} {sh * 3 // 4} 300")
                adb.shell(cmd, timeout=15)
            except Exception:
                pass
            time.sleep(1.0)

    try:
        rec.start(local, mode="mp4", audio=False, max_size=800,
                  bit_rate=4_000_000, smooth=True)
        th = threading.Thread(target=_motion, daemon=True)
        th.start()
        end = time.time() + secs
        while time.time() < end and not rec.stream_error:
            rec.pump(0.4)
        rec.stop()
    except Exception as exc:
        try:
            rec.stop()
        except Exception:
            pass
        say(f"    scrcpy 复验失败：{exc}")
        return False
    if not local.exists() or local.stat().st_size == 0:
        say(f"    scrcpy 复验失败：未生成文件（{rec.stream_error or '未收到画面帧'}）")
        return False
    info = analyze_mp4_video(local)
    detail = (f"视频轨 {info['frames']} 帧 / {info['seconds']:.1f} 秒，关键帧 {rec.keyframes}"
              if info else "MP4 无法解析")
    ok = bool(info and info["frames"] >= 5 and info["seconds"] >= 2.0
              and rec.keyframes >= 1 and not rec.stream_error)
    say(f"    scrcpy 录像 {local.name}  {local.stat().st_size} 字节  {detail}  "
        f"{'通过' if ok else '失败'}")
    if rec.stream_error:
        say(f"    视频流异常：{rec.stream_error}")
    return ok


def _check_record(adb, serial, say):
    """录屏链路自检：唤醒屏幕 → 录制 6 秒 → 拉回本地 → 校验 MP4 索引。

    走的是与界面完全相同的 AdbClient 代码路径（含中文路径中转拉取），
    因此可以验证打包版的真实行为。设备端 screenrecord 输出异常（只出 1 帧
    空壳文件）时，自动改用默认 scrcpy 引擎复验（_check_scrcpy）。
    """
    remote = "/sdcard/_adbtool_selftest.mp4"
    out_dir = app_subdir("selftest")
    out_dir.mkdir(parents=True, exist_ok=True)
    local = out_dir / f"record_{datetime.datetime.now():%Y%m%d%H%M%S}.mp4"
    say("    唤醒屏幕（Android 11+ 息屏时 screenrecord 会直接失败）")
    adb.wake_screen(serial)
    time.sleep(0.8)
    caps = adb.screenrecord_caps(serial)
    say(f"    能力探测：不限时={caps.get('unlimited')} "
        f"单段上限={caps.get('max_sec')}秒 硬上限={caps.get('hard_cap')} "
        f"webm={caps.get('webm')}")
    cmd = ["shell", "screenrecord", "--bit-rate", "4000000",
           "--time-limit", "6", remote]
    proc = adb.spawn(cmd, serial)
    t0 = time.time()
    while proc.poll() is None and time.time() - t0 < 45:
        time.sleep(0.3)
    try:
        out = proc.stdout.read().decode("utf-8", "replace")
    except Exception:
        out = ""
    if out.strip():
        say(f"    设备端输出：{out.strip()[:160]}")
    rc, o, e = adb.pull(remote, str(local), timeout=180)
    try:
        adb.shell_on(serial, f"rm -f {remote}", timeout=20)
    except Exception:
        pass
    if local.exists() and local.stat().st_size > 0:
        blob = local.read_bytes()
        # 容器结构校验：ftyp/moov/mdat 三个顶层 box 必须齐全且顺序合法。
        # 旧实现只看「moov 是否在文件尾部」——Android 6 盒子 screenrecord
        # 把 moov 写在文件头，被误判为失败。
        boxes = []
        off = 0
        while off + 8 <= len(blob):
            size = int.from_bytes(blob[off:off + 4], "big")
            typ = blob[off + 4:off + 8]
            if size == 1 and off + 16 <= len(blob):
                size = int.from_bytes(blob[off + 8:off + 16], "big")
            if size < 8:
                break
            boxes.append(typ.decode("latin-1", "replace"))
            off += size
        good = ("ftyp" in boxes and "moov" in boxes and "mdat" in boxes)
        info = analyze_mp4_video(local) if good else None
        detail = ""
        if info:
            detail = f"　视频轨 {info['frames']} 帧 / {info['seconds']:.1f} 秒"
        say(f"    录像 {local.name}  {len(blob)} 字节  顶层 box={boxes[:6]}  "
            f"ftyp/moov/mdat={'通过' if good else '失败'}{detail}")
        if good and info and (info["frames"] < 2 or info["seconds"] < 1.0):
            say("    ⚠ 设备端 screenrecord 输出异常（帧数/时长为 0，编码器过慢或不可用）")
            return _check_scrcpy(adb, serial, say, out_dir)
        return good
    say(f"    拉取失败：{(o + e).strip()[:160]}")
    return False


def cli_check(argv):
    """--check 入口：任何未预期异常都要落盘成报告（窗口版 exe 看不到 traceback）。"""
    try:
        return _cli_check(argv)
    except Exception as exc:
        import traceback
        report = ("=" * 60 + "\nADB Screen Tool 自检\n" + "=" * 60 + "\n"
                  f"!! 自检过程异常：{type(exc).__name__}: {exc}\n\n"
                  + traceback.format_exc())
        try:
            report_dir = app_subdir("selftest")
            report_dir.mkdir(parents=True, exist_ok=True)
            (report_dir / "check_report.txt").write_text(report, encoding="utf-8")
        except Exception:
            pass
        print(report)
        if "--quiet" not in argv:
            try:
                app = QApplication.instance() or QApplication(sys.argv)
                QMessageBox.warning(None, "ADB Screen Tool 自检",
                                    "自检过程异常：\n" + report[-1200:])
            except Exception:
                pass
        return 1


def _cli_check(argv):
    """命令行自检模式：验证 adb 定位、版本、连接与截屏链路是否可用。

    用法：ADB_Screen_Tool.exe --check [ip[:port] | 设备序列号]

    窗口版 exe 无控制台，故结果同时写入 <程序目录>/output/selftest/check_report.txt，
    并弹出对话框提示；退出码 0 = 通过，1 = 失败。
    """
    idx = argv.index("--check")
    rest = argv[idx + 1:]
    target_arg = rest[0] if rest else ""
    lines = []
    ok_all = True
    serial = None  # adb 未找到时下面的分支不会赋值，避免 --with-record 处 UnboundLocalError

    def say(text=""):
        lines.append(text)
        print(text)

    say("=" * 60)
    say("ADB Screen Tool 自检")
    say("=" * 60)
    say(f"[1] 程序目录 : {app_dir()}")
    adb = AdbClient()
    say(f"[2] adb 路径 : {adb.adb_path or '未找到（请检查内置 platform-tools）'}")
    if not adb.adb_path:
        ok_all = False
        say("!! 自检失败：未找到 adb")
    else:
        say(f"[3] adb 版本 : {adb.version()}")

    if ok_all and target_arg:
        devs = {s: st for s, st in adb.devices()}
        if target_arg in devs and devs[target_arg] == "device":
            serial = target_arg
            say(f"[4] 使用已连接设备 {serial}（{devs.get(serial)}）")
        else:
            # 仅当第二个参数是纯数字才当端口（如 --check 192.168.1.5 5555 --with-record）；
            # 旧写法 int(rest[1]) 遇到 --with-record 会 ValueError 崩溃且不写报告
            port = 5555
            if len(rest) > 1 and rest[1].isdigit():
                port = int(rest[1])
            say(f"[4] 连接 {target_arg}:{port}")
            ok, msg, target = adb.connect(target_arg, port)
            state = adb.get_state(target)
            say(f"    connect -> {ok} | {msg} | state={state!r}")
            if not (ok and state == "device"):
                ok_all = False
                say("!! 自检失败：无法连接设备")
                serial = None
            else:
                serial = target

        if ok_all and serial:
            adb.serial = serial
            say("[5] 截屏链路")
            out_dir = app_subdir("selftest")
            out_dir.mkdir(parents=True, exist_ok=True)
            target_png = out_dir / f"{datetime.datetime.now():%Y%m%d%H%M%S}.png"
            data = b""
            # 息屏 / 锁屏时 screencap 会失败，先唤醒再截
            try:
                adb.wake_screen(serial)
            except Exception:
                pass
            time.sleep(0.6)
            try:
                si = AdbClient._startupinfo()
                proc = subprocess.Popen(
                    [adb.adb_path] + adb._s(["exec-out", "screencap", "-p"]),
                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, startupinfo=si)
                data, _ = proc.communicate(timeout=40)
            except Exception:
                data = b""
            if data[:4] == b"\x89PNG":
                target_png.write_bytes(data)
                say("    exec-out 直出成功")
            else:
                rc, o, e = adb.run(adb._s(["shell", "screencap", "-p", REMOTE_TMP]), timeout=40)
                rc2, o2, e2 = adb.pull(REMOTE_TMP, str(target_png), timeout=120)
                adb.shell(f"rm -f {REMOTE_TMP}", timeout=20)
                say(f"    回退到 screencap+pull：{rc}/{rc2}")
            if target_png.exists():
                blob = target_png.read_bytes()
                good = blob[:4] == b"\x89PNG" and len(blob) > 0
                say(f"    截图 {target_png.name}  {len(blob)} 字节  PNG={blob[:4].hex()}  "
                    f"{'通过' if good else '失败'}")
                if not good:
                    hint = adb.screen_state_text(serial)
                    if hint:
                        say(f"    屏幕状态：{hint}")
                ok_all = good
            else:
                ok_all = False
                say("!! 自检失败：截图未生成")
                hint = adb.screen_state_text(serial)
                if hint:
                    say(f"    屏幕状态：{hint}")
    elif ok_all:
        say("[4] 未指定目标，跳过连接与截屏测试")

    if serial and "--with-record" in argv:
        # 录屏自检独立于截屏结果：锁屏状态下截屏可能失败，但录屏可正常工作
        say("[6] 录屏链路")
        ok_all = _check_record(adb, serial, say) and ok_all

    say("-" * 60)
    say("自检结论：" + ("全部通过" if ok_all else "存在失败项"))
    report = "\n".join(lines)

    try:
        report_dir = app_subdir("selftest")
        report_dir.mkdir(parents=True, exist_ok=True)
        (report_dir / "check_report.txt").write_text(report, encoding="utf-8")
    except Exception:
        pass
    if "--quiet" not in argv:
        try:
            app = QApplication.instance() or QApplication(sys.argv)
            box = QMessageBox()
            box.setWindowTitle("ADB Screen Tool 自检")
            box.setIcon(QMessageBox.Information if ok_all else QMessageBox.Warning)
            box.setText(report)
            box.setStandardButtons(QMessageBox.Ok)
            # 自动关闭，避免无人值守场景挂起
            QTimer.singleShot(5000, box.accept)
            box.exec()
        except Exception:
            pass
    return 0 if ok_all else 1


def cli_merge_test(argv) -> int:
    """命令行自检：验证打包产物内置的 MP4 合并模块可用。

    用法： ADB_Screen_Tool.exe --merge-test <分段目录>
    在该目录下找 _partNN 命名的 MP4，合并成一个并校验容器结构。
    """
    idx = argv.index("--merge-test")
    src_dir = Path(argv[idx + 1]) if len(argv) > idx + 1 else app_dir()
    print("=" * 60)
    print("ADB Screen Tool 合并模块自检")
    print("=" * 60)
    print(f"[1] 分段目录 : {src_dir}")
    try:
        import mp4merge
    except Exception as exc:
        print(f"[2] 导入 mp4merge 失败：{exc}")
        print("自检结论：失败")
        return 1
    print("[2] 导入 mp4merge 成功")

    segs = sorted(str(p) for p in src_dir.glob("*_part*.mp4"))
    if len(segs) < 2:
        print(f"[3] 目录下不足 2 个分段（找到 {len(segs)} 个）")
        print("自检结论：失败")
        return 1
    print(f"[3] 待合并分段 {len(segs)} 个")
    total = 0.0
    for s in segs:
        d = mp4merge.probe_duration(s)
        total += d
        print(f"    {Path(s).name}  {Path(s).stat().st_size} 字节  {d:.3f}s")

    out = src_dir / "_mergetest_merged.mp4"
    ok, msg = mp4merge.merge_segments(segs, out)
    print(f"[4] 合并：{'成功' if ok else '失败'} - {msg}")
    if not ok or not out.exists():
        print("自检结论：失败")
        return 1
    dst = mp4merge.probe_duration(out)
    blob = out.read_bytes()
    good = b"ftyp" in blob[:64] and b"moov" in blob[-262144:]
    print(f"[5] 合并后时长 {dst:.3f}s（源合计 {total:.3f}s，差 {abs(total - dst):.3f}s）")
    print(f"[6] 容器结构 ftyp/moov：{'完整' if good else '缺失'}")
    try:
        out.unlink()
    except OSError:
        pass
    good = good and abs(total - dst) < 0.5
    print("-" * 60)
    print(f"自检结论：{'全部通过' if good else '存在失败项'}")
    return 0 if good else 1


def main():
    render_dir = None
    if "--render" in sys.argv:
        idx = sys.argv.index("--render")
        render_dir = sys.argv[idx + 1] if len(sys.argv) > idx + 1 else str(app_subdir("ui"))
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

    if "--merge-test" in sys.argv:
        return cli_merge_test(sys.argv)

    if "--scrcpy-test" in sys.argv:
        # scrcpy 自测：M1 落盘 .h264 检查 NAL 结构；加 mp4 参数则走 M2 封装并做质量分析
        import threading
        from scrcpy_record import ScrcpyRecorder, inspect_h264
        idx = sys.argv.index("--scrcpy-test")
        serial = sys.argv[idx + 1] if len(sys.argv) > idx + 1 else ""
        secs = float(sys.argv[idx + 2]) if len(sys.argv) > idx + 2 else 5
        rest = sys.argv[idx + 3:]
        mode = "mp4" if "mp4" in rest else "raw"
        want_audio = "audio" in rest
        adb = AdbClient(AdbClient.locate())
        adb.serial = serial
        name = "scrcpy_m2.mp4" if mode == "mp4" else "scrcpy_m1.h264"
        out = app_dir() / "temp" / name
        out.parent.mkdir(parents=True, exist_ok=True)
        rec = ScrcpyRecorder(adb, serial, asset_path("scrcpy-server.jar"))
        try:
            # 息屏/梦镜时编码器几乎不出帧，先唤醒（v1.3 同款处理）
            try:
                adb.wake_screen(serial)
            except Exception:
                pass
            time.sleep(0.8)
            # 坐标按设备实际分辨率换算——旧实现写死手机坐标（600 1400），在 1920x1080
            # 电视上落在屏幕外，滑不动 → 静屏 → 帧数/时长判失败。
            # 必须在 rec.start() 之前查：录制中电视响应 wm size 可能慢到 1.7 秒，
            # 这段时间编码器已在出帧、被 pad_to 计入，成片会比请求时长多 1~2 秒。
            sw, sh = 1080, 1920
            try:
                m = re.search(r"(\d+)x(\d+)", adb.shell("wm size", timeout=10))
                if m:
                    sw, sh = int(m.group(1)), int(m.group(2))
            except Exception:
                pass
            rec.start(out, mode=mode, audio=want_audio)
            print(f"[i] 已连接（{mode} 模式{'，请求音频' if want_audio else ''}），"
                  f"开始收流 {secs} 秒…")
            # 录制期间注入滑动，产生动态画面（否则静屏时编码器几乎不出帧，验收指标失真）
            def _motion():
                for i in range(max(0, int(secs) - 1)):
                    try:
                        if i % 2 == 0:
                            cmd = (f"input swipe {sw // 2} {sh * 3 // 4} "
                                   f"{sw // 4} {sh // 4} 300")
                        else:
                            cmd = (f"input swipe {sw // 4} {sh // 4} "
                                   f"{sw // 2} {sh * 3 // 4} 300")
                        adb.shell(cmd, timeout=15)
                    except Exception:
                        pass
                    time.sleep(1.0)
            th = threading.Thread(target=_motion, daemon=True)
            th.start()
            n = rec.pump(secs)
            # 先停录再等注入线程：pad_to 按 stop() 时刻的墙钟补尾帧，
            # 若先 th.join(2) 会把等待时间也算进成片时长（6 秒任务报 9.6 秒）
            rec.stop()
            th.join(timeout=2)
            audio_info = ""
            if want_audio and mode == "mp4":
                audio_info = (f"，音频帧 {rec.audio_frame_count}"
                              if rec.audio_active
                              else f"，音频不可用（{rec.audio_note}）")
            print(f"[i] 收到 {n} 字节，{rec.frame_count} 帧"
                  + (f"，分辨率 {rec.width}x{rec.height}" if mode == "mp4" else "")
                  + audio_info)
        except Exception as exc:
            print(f"[X] 失败：{exc}")
            rec.stop()
            return 1
        rec.stop()
        if mode == "mp4":
            print(f"[i] 文件：{out}（{out.stat().st_size if out.exists() else 0} 字节）")
            info = analyze_mp4_video(out)
            if not info:
                print("[X] M2 未通过：MP4 结构无法解析")
                return 1
            print(f"[i] 时长 {info['seconds']:.2f}s，帧数 {info['frames']}，"
                  f"平均 fps {info['fps']:.1f}，最长间隔 {info['max_gap']:.2f}s")
            ok = info["frames"] >= 10 and info["seconds"] > secs * 0.5
            print("[OK] M2 通过：MP4 可解析" if ok
                  else "[X] M2 未通过：帧数或时长异常")
            return 0 if ok else 1
        info = inspect_h264(out)
        print(f"[i] 文件：{out}（{info.get('size', 0)} 字节）")
        print(f"[i] NAL 统计：{info.get('detail') or info.get('error')}")
        print("[OK] M1 通过：H.264 码流可解析" if info.get("ok")
              else "[X] M1 未通过：缺少 SPS/PPS/IDR，码流可能不是 raw H.264")
        return 0 if info.get("ok") else 1

    if "--ffmpeg-test" in sys.argv:
        # 打包后验证内置 ffmpeg 物化与可用性（faststart 重封装依赖）
        p = AdbClient.ffmpeg_path()
        if p and Path(p).exists():
            try:
                r = subprocess.run([p, "-version"], capture_output=True, timeout=60)
                line = r.stdout.decode("utf-8", "replace").splitlines()[0]
                print(f"[OK] ffmpeg 就绪：{p}")
                print(f"     {line}")
                return 0
            except Exception as exc:
                print(f"[X] ffmpeg 执行失败：{exc}")
                return 1
        print(f"[X] ffmpeg 未找到（path={p or '空'}）")
        return 1

    if "--selftest-net" in sys.argv:
        # 打包后验证 HTTPS 是否可用（ssl/OpenSSL 是否被正确收集）
        try:
            import urllib.request as _u
            req = _u.Request("https://api.github.com/repos/st800820/adb-screen-tool/releases/latest",
                             headers={"User-Agent": f"ADB-Screen-Tool/{APP_VERSION}"})
            with _u.urlopen(req, timeout=10) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            print(f"[OK] HTTPS 可用，最新发布：{data.get('tag_name')}")
            return 0
        except Exception as exc:
            print(f"[X] HTTPS 不可用：{exc}")
            return 1

    if "--check" in sys.argv:
        return cli_check(sys.argv)

    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setStyle("Fusion")
    _bootstrap_fonts()

    win = MainWindow()
    if "--size" in sys.argv:
        try:
            i = sys.argv.index("--size")
            w, h = sys.argv[i + 1].lower().split("x")
            win.resize(int(w), int(h))
        except Exception:
            pass
    if "--dark" in sys.argv and not win.cfg["dark_mode"]:
        # 仅内存覆盖，不写回 config.json（渲染验证用）
        win.cfg.data["dark_mode"] = True
        win.apply_theme()
    win.show()

    if render_dir:
        out = Path(render_dir)
        out.mkdir(parents=True, exist_ok=True)
        app.processEvents()
        time.sleep(0.4)
        app.processEvents()
        titles = [n for n, _ in MainWindow.NAV]
        for i in range(len(win.pages)):
            win.nav.setCurrentRow(i)
            app.processEvents()
            time.sleep(0.25)
            app.processEvents()
            win.grab().save(str(out / f"{i + 1:02d}_{titles[i]}.png"))
        print(f"UI screenshots saved to: {out}")
        return 0

    app.exec()
    return 0


if __name__ == "__main__":
    sys.exit(main())
