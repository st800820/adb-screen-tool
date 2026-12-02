#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
ADB Screen Tool —— 开源的 ADB 截屏与设备运维工具（免安装单文件版）

功能：
    · 分段式 IP 输入（Windows 网络设置风格，前两段默认 192.168）→ 一键 adb 连接
    · 屏幕截取：点击即截、预览、目录可改、文件名 yyyyMMddHHmmss.png（秒级）
    · 屏幕录制：输出格式 / 保存路径 / 文件命名 / 定时起止（可指定日期时间）/ 时长倒计时自动停止
    · 应用管理：APK 安装、批量安装、指定目录推送安装、启动/卸载/提取、用途与卸载建议（表头可排序）
    · 文件传输：本地 ↔ 设备双向推送拉取、设备目录浏览
    · 设备信息：类型/型号/版本/分辨率/CPU/内存/存储/电池/网络/Root（固定 18 项，行高自适应）
    · 性能监控：CPU/内存/电池/网络速率实时曲线 + CSV 导出
    · 远程控制：遥控器式十字方向键 + 功能键、文本输入、点击/滑动/长按、息屏唤醒
    · 日志与终端：logcat 实时抓取过滤 + 自定义 shell
    · 局域网扫描：分段式网段前缀 + 64 线程并发探测 5555 端口，扫描结果可直接连接

作者：开源项目（MIT License）
运行环境：Python 3.9+ / PySide6，打包后为单文件 exe，免安装
"""

import os
import sys
import json
import time
import shutil
import socket
import platform
import subprocess
import zipfile
import datetime
import tempfile
from pathlib import Path

from PySide6.QtCore import (
    Qt, QTimer, QRunnable, QObject, Signal, QThreadPool, QSize, QRectF, QPointF, QTime,
)
from PySide6.QtGui import (
    QIcon, QPixmap, QPainter, QPen, QColor, QFont, QPainterPath, QBrush, QFontMetrics,
    QPolygonF,
)
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QLabel, QPushButton, QLineEdit, QSpinBox,
    QComboBox, QCheckBox, QVBoxLayout, QHBoxLayout, QGridLayout, QStackedWidget,
    QListWidget, QListWidgetItem, QTableWidget, QTableWidgetItem, QHeaderView,
    QTextEdit, QPlainTextEdit, QTextBrowser, QGroupBox, QFileDialog,
    QMessageBox, QScrollArea, QFrame, QSizePolicy, QSplitter, QTabWidget,
    QProgressBar, QDialog, QFormLayout, QRadioButton, QButtonGroup,
    QAbstractSpinBox, QCalendarWidget, QTimeEdit, QDialogButtonBox,
)

APP_NAME = "ADB Screen Tool"
APP_VERSION = "1.4.0"
APP_AUTHOR = "涛声依旧"
APP_EMAIL = "st800820@gmail.com"
APP_REPO = "https://github.com/st800820/adb-screen-tool"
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
        "rec_size": "0",           # 0 = 设备原始分辨率
        "rec_bitrate": 8,          # Mbps
        "rec_duration": 60,        # 秒，0 = 手动停止
        "rec_delay": 0,            # 延迟启动秒数
        "rec_daily": "",           # 每日定时 HH:MM，空 = 不启用
        "rec_merge": True,         # 录制结束后自动合并多个分段
        "rec_start": "",           # 指定开始日期时间（ISO 格式），空 = 不启用
        "rec_end": "",             # 指定结束日期时间（ISO 格式），空 = 不启用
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
        except Exception:
            pass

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
            self.signals.fail.emit(str(exc))
            return
        self.signals.done.emit(result)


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


class Card(QFrame):
    """白色圆角卡片容器。"""

    def __init__(self, title="", parent=None):
        super().__init__(parent)
        self.setObjectName("Card")
        self.v = QVBoxLayout(self)
        self.v.setContentsMargins(16, 14, 16, 14)
        self.v.setSpacing(10)
        if title:
            t = QLabel(title)
            t.setObjectName("CardTitle")
            self.v.addWidget(t)
            self.title_label = t

    def add(self, w):
        self.v.addWidget(w)
        return w

    def add_layout(self, l):
        self.v.addLayout(l)
        return l


class StatusChip(QLabel):
    """右上角状态标签（可切换颜色）。"""

    def __init__(self, text="", color="#6B7280", bg="#EEF1F6", parent=None):
        super().__init__(text, parent)
        self.setObjectName("StatusChip")
        self.set_color(color, bg)
        self.setAlignment(Qt.AlignCenter)
        self._fit()

    def set_color(self, color, bg):
        self.setStyleSheet(
            f"#StatusChip{{background:{bg};color:{color};border-radius:11px;"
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
        m = {
            "ok": ("#15803D", "#DCFCE7", "#86EFAC"),
            "err": ("#B91C1C", "#FEE2E2", "#FCA5A5"),
            "busy": ("#B45309", "#FEF3C7", "#FCD34D"),
            "info": ("#1D4ED8", "#DBEAFE", "#93C5FD"),
        }
        fg, bg, bd = m.get(kind, m["info"])
        self.setText(text)
        self.setStyleSheet(
            f"#Banner{{background:{bg};color:{fg};border:1px solid {bd};"
            f"border-radius:6px;padding:8px 12px;font-size:13px;}}"
        )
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
        p.fillRect(0, 0, w, h, QColor("#FFFFFF"))
        left, right, top, bottom = 42, w - 12, 34, h - 38
        # 网格
        p.setPen(QPen(QColor("#EDF1F6"), 1))
        for i in range(5):
            y = top + (bottom - top) * i / 4
            p.drawLine(left, int(y), right, int(y))
        # 标题
        p.setPen(QColor("#6B7280"))
        p.setFont(QFont("Microsoft YaHei UI", 9))
        p.drawText(12, 22, self.title)
        # 纵轴刻度
        p.setFont(QFont("Microsoft YaHei UI", 8))
        p.setPen(QColor("#9AA3AF"))
        p.drawText(10, top + 8, "0")
        p.drawText(4, bottom + 4, f"{self.ymax:.0f}")
        if len(self.data) > 1:
            vals = self.data
            ymax = max(self.ymax, max(vals) * 1.15)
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
        root = QHBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(14)

        # ---- 左：控制区 ----
        left = Card("屏幕截取")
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
        root.addWidget(left)

        # ---- 右：预览区 ----
        right = Card("截图预览")
        self.preview = QLabel("尚未截屏")
        self.preview.setObjectName("PreviewBox")
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setMinimumSize(520, 360)
        right.add(self.preview)
        self.file_info = QLabel("—")
        self.file_info.setObjectName("Hint")
        self.file_info.setWordWrap(True)
        right.add(self.file_info)

        hist_lbl = QLabel("最近截图")
        hist_lbl.setObjectName("FieldLabel")
        right.add(hist_lbl)
        self.history = QListWidget()
        self.history.setMaximumHeight(130)
        self.history.itemDoubleClicked.connect(self.open_history)
        right.add(self.history)

        root.addWidget(right, 1)
        self.update_name_preview()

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

        data = self._exec_out_screencap()
        if data[:4] != b"\x89PNG":
            # 息屏 / 锁屏状态下 screencap 会直接失败：唤醒屏幕后重试一次
            try:
                self.adb.wake_screen()
            except Exception:
                pass
            time.sleep(0.6)
            data = self._exec_out_screencap()
        if data[:4] == b"\x89PNG":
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
        pix = QPixmap(str(p))
        if not pix.isNull():
            self.preview.setPixmap(pix.scaled(
                self.preview.width() - 20, self.preview.height() - 20,
                Qt.KeepAspectRatio, Qt.SmoothTransformation))
            self.file_info.setText(
                f"{p}　|　{pix.width()}×{pix.height()} px　|　{p.stat().st_size / 1024:.1f} KB")
        self.main.cfg["name_tpl"] = self.name_edit.text()
        self.main.cfg["img_format"] = self.fmt_combo.currentText()
        self.main.cfg["open_dir_after"] = self.chk_open.isChecked()
        self.main.cfg["copy_clipboard"] = self.chk_clip.isChecked()
        self.main.cfg.save()
        self.main.add_history(path)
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

    def open_history(self, item):
        p = item.text()
        if p and Path(p).exists():
            try:
                os.startfile(p)
            except Exception:
                pass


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
        root = QHBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(14)

        self._proc = None
        self._stop_flag = False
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

        # ---------------- 左：设置区 ----------------
        left = Card("录制设置")
        left.setFixedWidth(448)

        # 设置项放进滚动区：内容变高时底部按钮不会被挤出可视区
        _scroll = QScrollArea()
        _scroll.setWidgetResizable(True)
        _scroll.setFrameShape(QFrame.NoFrame)
        _scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        _holder = QWidget()
        _lay = QVBoxLayout(_holder)
        _lay.setContentsMargins(0, 0, 0, 0)
        _lay.setSpacing(0)
        _scroll.setWidget(_holder)
        left.add(_scroll)

        _lay.addWidget(self._lbl("输出格式"))
        self.fmt_combo = QComboBox()
        for text, data in self.FORMATS:
            self.fmt_combo.addItem(text, data)
        self.fmt_combo.setObjectName("FieldInput")
        self.fmt_combo.currentIndexChanged.connect(self.update_name_preview)
        _lay.addWidget(self.fmt_combo)

        _lay.addWidget(self._lbl("分辨率"))
        self.size_combo = QComboBox()
        for text, data in self.SIZES:
            self.size_combo.addItem(text, data)
        self.size_combo.setObjectName("FieldInput")
        _lay.addWidget(self.size_combo)

        _lay.addWidget(self._lbl("视频码率"))
        brow = QHBoxLayout()
        self.bitrate_spin = QSpinBox()
        self.bitrate_spin.setRange(1, 100)
        self.bitrate_spin.setValue(int(self.main.cfg["rec_bitrate"]) or 8)
        self.bitrate_spin.setFixedWidth(76)
        self.bitrate_spin.setAlignment(Qt.AlignCenter)
        self.bitrate_spin.setObjectName("FieldInput")
        brow.addWidget(self.bitrate_spin)
        brow.addWidget(QLabel("Mbps"))
        brow.addStretch(1)
        _lay.addLayout(brow)

        _lay.addWidget(hline())

        _lay.addWidget(self._lbl("保存路径"))
        drow = QHBoxLayout()
        self.dir_edit = QLineEdit(self._rec_dir())
        self.dir_edit.setReadOnly(True)
        self.dir_edit.setCursorPosition(0)
        self.dir_edit.setObjectName("FieldInput")
        browse = QPushButton("浏览…")
        browse.setObjectName("GhostButton")
        browse.clicked.connect(self.choose_dir)
        opener = QPushButton("打开")
        opener.setObjectName("GhostButton")
        opener.clicked.connect(self.open_dir_folder)
        drow.addWidget(self.dir_edit, 1)
        drow.addWidget(browse)
        drow.addWidget(opener)
        _lay.addLayout(drow)

        _lay.addWidget(self._lbl("文件名格式"))
        self.name_edit = QLineEdit(self.main.cfg["rec_name_tpl"])
        self.name_edit.setObjectName("FieldInput")
        self.name_edit.textChanged.connect(self.update_name_preview)
        _lay.addWidget(self.name_edit)
        self.name_hint = QLabel("")
        self.name_hint.setObjectName("Hint")
        _lay.addWidget(self.name_hint)

        _lay.addWidget(hline())

        _lay.addWidget(self._lbl("定时录制"))
        self.schedule_combo = QComboBox()
        for text, data in self.SCHEDULES:
            self.schedule_combo.addItem(text, data)
        self.schedule_combo.setObjectName("FieldInput")
        self.schedule_combo.currentIndexChanged.connect(self._sync_schedule)
        _lay.addWidget(self.schedule_combo)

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
        _lay.addWidget(self.delay_row)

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
        _lay.addWidget(self.daily_row)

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
        _lay.addWidget(self.start_row)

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
        _lay.addWidget(self.end_row)

        _lay.addWidget(self._lbl("录制时长（倒计时结束自动停止）"))
        durrow = QHBoxLayout()
        durrow.setSpacing(6)
        self.duration_edit = QTimeEdit()
        self.duration_edit.setDisplayFormat("HH:mm:ss")
        self.duration_edit.setObjectName("FieldInput")
        self.duration_edit.setFixedWidth(112)
        try:
            self.duration_edit.setTime(QTime(0, int(self.main.cfg["rec_duration"] or 60)))
        except Exception:
            self.duration_edit.setTime(QTime(0, 1, 0))
        durrow.addWidget(self.duration_edit)
        durrow.addWidget(QLabel("时:分:秒（00:00:00 = 手动停止）"))
        durrow.addStretch(1)
        _lay.addLayout(durrow)

        # 分段合并开关
        self.merge_check = QCheckBox("录制结束后自动把多个分段合并为一个文件")
        self.merge_check.setChecked(bool(self.main.cfg["rec_merge"]))
        self.merge_check.setObjectName("FieldLabel")
        _lay.addWidget(self.merge_check)

        self.btn_start = QPushButton("开始录制")
        self.btn_start.setObjectName("BigButton")
        self.btn_start.setMinimumHeight(52)
        self.btn_start.setCursor(Qt.PointingHandCursor)
        self.btn_start.clicked.connect(self.start_recording)
        left.add(self.btn_start)

        self.btn_stop = QPushButton("停止录制")
        self.btn_stop.setObjectName("GhostButton")
        self.btn_stop.setEnabled(False)
        self.btn_stop.clicked.connect(self.stop_recording)
        left.add(self.btn_stop)

        _lay.addStretch(1)
        root.addWidget(left)

        # ---------------- 右：状态区 ----------------
        right = Card("录制状态")
        self.state_lbl = QLabel("未开始录制")
        self.state_lbl.setObjectName("InfoValue")
        self.state_lbl.setWordWrap(True)
        right.add(self.state_lbl)

        mrow = QHBoxLayout()
        self.metric_elapsed = MetricCard("已录制时长", "时:分:秒", "#2563EB")
        self.metric_left = MetricCard("剩余时长", "时:分:秒", "#F59E0B")
        self.metric_size = MetricCard("产出大小", "MB", "#16A34A")
        for m in (self.metric_elapsed, self.metric_left, self.metric_size):
            mrow.addWidget(m)
        right.add_layout(mrow)

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setVisible(False)
        right.add(self.progress)

        fl = QLabel("本次产出文件（已自动拉回本地）")
        fl.setObjectName("FieldLabel")
        right.add(fl)
        self.file_list = QListWidget()
        self.file_list.setMinimumHeight(150)
        right.add(self.file_list)

        note = QLabel(
            "说明：录制由设备端 screenrecord 完成。程序会先探测设备能力："
            "新版 Android（Android 13 及以上）单段可录到 1800 秒且支持不限时长，"
            "长录制一般不会产生分段；旧版 Android（如 4.4）单段硬限 180 秒，"
            "超过则自动分段续录。\n"
            "若本次录制产生了多个分段，默认会自动合并为一个完整文件"
            "（无损重新封装，不重新编码，画质无损、体积不增），"
            "合并成功后删除中间分段，只保留完整文件；"
            "WebM 格式暂不支持自动合并，会保留全部分段。\n"
            "停止时向设备端进程发送中断信号，保证生成的 MP4 索引完整、可直接播放。"
            "WebM 输出依赖设备支持，不支持时自动回退为 MP4。\n"
            "Android 11+ 在息屏或锁屏状态下会拒绝录制，程序已自动在开始前唤醒屏幕并解除锁屏。"
            "定时方式可选立即、延迟、每日、指定开始时间、开始+结束时段（结束时刻到达自动停止），"
            "定时生效期间请保持软件运行。")
        note.setObjectName("Hint")
        note.setWordWrap(True)
        right.add(note)

        root.addWidget(right, 1)
        self._sync_schedule()
        self.update_name_preview()

    # ---------------- 小工具 ----------------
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
        except Exception:
            pass

    # ---------------- 调度 ----------------
    def start_recording(self):
        if self._proc is not None:
            self.main.banner.show_msg("已有录制任务在进行中", "err", 4000)
            return
        if not self.require_device():
            return
        mode = self.schedule_combo.currentData()
        self._stop_flag = False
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
            caps = adb.screenrecord_caps(serial)
            note = ""
            use_ext = ext
            if use_ext == "webm" and not caps.get("webm"):
                use_ext = "mp4"
                note = "设备端 screenrecord 不支持 WebM 输出，已自动回退为 MP4"
            # Android 11+ 息屏 / 锁屏时 screenrecord 会立即以
            # INVALID_LAYER_STACK 退出（只留 0 字节空文件），必须先唤醒屏幕
            try:
                adb.wake_screen(serial)
            except Exception:
                pass
            time.sleep(0.8)
            return caps, use_ext, note

        def prep_done(res):
            caps, use_ext, note = res
            self.main.set_busy(False)
            if note:
                self.main.banner.show_msg(note, "info", 7000)
            self._caps = caps
            self._launch(base, use_ext, size, bitrate, duration, target_dir, caps)

        def prep_fail(e):
            self.main.set_busy(False)
            self.main.banner.show_msg(f"准备录制失败：{e}", "err", 9000)

        self.worker(prep, on_done=prep_done, on_fail=prep_fail)

    def _launch(self, base, ext, size, bitrate, duration, target_dir, caps):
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

    def _tick(self):
        elapsed = int(time.time() - self._start_ts)
        self.metric_elapsed.set_value(self._hms(elapsed))
        if self._duration > 0:
            left = max(0, self._duration - elapsed)
            self.metric_left.set_value(self._hms(left))
            self.progress.setValue(min(100, int(elapsed * 100 / self._duration)))
            if left <= 0:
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

    def stop_recording(self):
        if self._proc is None:
            return
        self._stop_flag = True
        self.state_lbl.setText("正在停止录制…")
        self.btn_stop.setEnabled(False)

    def _finish(self, files, errors=None):
        if self._timer:
            self._timer.stop()
        self._proc = None
        # 每日定时需保持待命状态，保证次日仍能自动触发
        if self.schedule_combo.currentData() != "daily":
            self._armed = False
        self.btn_start.setEnabled(True)
        self.btn_stop.setEnabled(False)
        self.progress.setVisible(False)
        self.file_list.clear()
        total = 0
        for f in files:
            self.file_list.addItem(f)
            try:
                total += os.path.getsize(f)
            except OSError:
                pass
        val, unit = self._fmt_size(total)
        self.metric_size.set_value(val, unit)
        errors = [e for e in (errors or []) if e]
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
    "safe": ("通常可安全卸载", "#15803D", "#DCFCE7"),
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


class AppPage(BasePage):
    def __init__(self, main):
        super().__init__(main)
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(14)

        # ---- 安装区 ----
        install_card = Card("安装应用")
        row1 = QHBoxLayout()
        b1 = QPushButton("安装 APK 文件")
        b1.setObjectName("PrimaryButton")
        b1.clicked.connect(self.install_single)
        b2 = QPushButton("批量安装（选择目录）")
        b2.setObjectName("GhostButton")
        b2.clicked.connect(self.install_batch)
        b3 = QPushButton("刷新已安装列表")
        b3.setObjectName("GhostButton")
        b3.clicked.connect(self.refresh_list)
        row1.addWidget(b1)
        row1.addWidget(b2)
        row1.addWidget(b3)
        row1.addStretch(1)
        install_card.add_layout(row1)

        # 推送安装
        push_row = QHBoxLayout()
        pl = QLabel("推送安装目标目录")
        pl.setObjectName("FieldLabel")
        self.push_dir = QLineEdit(self.main.cfg["push_dir"])
        self.push_dir.setObjectName("FieldInput")
        pb = QPushButton("选择 APK 并推送安装")
        pb.setObjectName("PrimaryButton")
        pb.clicked.connect(self.push_install)
        push_row.addWidget(pl)
        push_row.addWidget(self.push_dir, 1)
        push_row.addWidget(pb)
        install_card.add_layout(push_row)
        hint = QLabel("流程：① push 到指定目录 → ② 校验文件 → ③ pm install 指定路径安装。"
                      "部分 Android 10+ 机型禁止从 /sdcard 直接安装，失败会自动回退为 adb install。")
        hint.setObjectName("Hint")
        hint.setWordWrap(True)
        install_card.add(hint)

        self.install_log = QTextEdit()
        self.install_log.setReadOnly(True)
        self.install_log.setMaximumHeight(120)
        self.install_log.setObjectName("LogBox")
        install_card.add(self.install_log)
        root.addWidget(install_card)

        # ---- 已安装应用 ----
        list_card = Card("已安装应用")
        self.pkg_table = QTableWidget(0, 5)
        self.pkg_table.setHorizontalHeaderLabels(
            ["包名", "APK 路径", "类型", "用途分析", "卸载建议"])
        hh = self.pkg_table.horizontalHeader()
        hh.setMinimumSectionSize(56)
        hh.setStretchLastSection(False)
        for col in (0, 2, 3, 4):
            hh.setSectionResizeMode(col, QHeaderView.Interactive)
        hh.setSectionResizeMode(1, QHeaderView.Stretch)
        self.pkg_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.pkg_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.pkg_table.verticalHeader().setVisible(False)
        # 点击表头即可排序；「卸载建议」列按档位排（可安全卸载 → 谨慎 → 不可卸载）
        self.pkg_table.setSortingEnabled(True)
        self.pkg_table.horizontalHeader().setSectionsClickable(True)
        list_card.add(self.pkg_table)
        hint2 = QLabel(
            "「用途分析」与「卸载建议」依据包名规则推断，仅供参考："
            "标红为系统关键组件不可卸载，标黄为卸载可能影响系统功能，"
            "标绿为通常可安全卸载；实际以设备厂商策略为准。"
            "点击表头可排序，其中点「卸载建议」表头会把「通常可安全卸载」排到最前。")
        hint2.setObjectName("Hint")
        hint2.setWordWrap(True)
        list_card.add(hint2)
        arow = QHBoxLayout()
        for text, fn in (("启动应用", self.launch_app), ("强制停止", self.stop_app),
                         ("提取 APK", self.extract_apk), ("卸载应用", self.uninstall_app)):
            b = QPushButton(text)
            b.setObjectName("GhostButton")
            b.clicked.connect(fn)
            arow.addWidget(b)
        arow.addStretch(1)
        list_card.add_layout(arow)
        root.addWidget(list_card, 1)

    # --- 工具 ---
    def log(self, text):
        self.install_log.append(f"[{datetime.datetime.now():%H:%M:%S}] {text}")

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
                results.append((apk, rc == 0, text))
            return results

        def done(results):
            self.main.set_busy(False)
            for apk, ok, text in results:
                self.log(f"{'成功' if ok else '失败'}：{Path(apk).name} — {text[:160]}")
                if ok:
                    self.main.banner.show_msg(f"安装成功：{Path(apk).name}", "ok", 5000)
            self.refresh_list()

        self.worker(job, on_done=done, on_fail=lambda e: self.log(f"异常：{e}"))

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

        self.worker(job, on_done=done, on_fail=lambda e: self._pfail(e))

    def _pfail(self, e):
        self.main.set_busy(False)
        self.log(f"失败：{e}")
        self.main.banner.show_msg(f"失败：{e}", "err", 8000)

    # --- 已安装应用 ---
    def refresh_list(self):
        if not self.require_device():
            return

        def job():
            out = self.adb.shell("pm list packages -f")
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
                rows.append((pkg, path, kind, usage, advice, level))
            return rows

        def done(rows):
            table = self.pkg_table
            table.setSortingEnabled(False)
            table.setRowCount(len(rows))
            for i, (pkg, path, kind, usage, advice, level) in enumerate(rows):
                for col, val in ((0, pkg), (1, path), (2, kind), (3, usage)):
                    it = QTableWidgetItem(val)
                    it.setToolTip(val)
                    table.setItem(i, col, it)
                # 卸载建议：带排序键，点表头升序即「可安全卸载 → 谨慎 → 不可卸载」
                fg, bg = UNINSTALL_STYLE[level][1], UNINSTALL_STYLE[level][2]
                it = SortableItem(advice, UNINSTALL_SORT_KEY.get(level, 3))
                it.setToolTip(advice)
                it.setForeground(QColor(fg))
                it.setBackground(QColor(bg))
                it.setTextAlignment(Qt.AlignCenter)
                table.setItem(i, 4, it)
                if level == "forbid":
                    table.item(i, 3).setForeground(QColor("#9CA3AF"))
            self._fit_columns()
            table.setSortingEnabled(True)

        self.worker(job, on_done=done,
                    on_fail=lambda e: self.main.banner.show_msg(f"读取应用列表失败：{e}", "err"))

    def _fit_columns(self):
        """按内容自适应列宽（包名与用途设上下限，避免极端值撑爆表格）。"""
        table = self.pkg_table
        fm = table.fontMetrics()
        natural = []
        for c in range(table.columnCount()):
            head = table.horizontalHeaderItem(c)
            w = fm.horizontalAdvance(head.text() if head else "") + 30
            for r in range(table.rowCount()):
                it = table.item(r, c)
                if it:
                    w = max(w, fm.horizontalAdvance(it.text()) + 30)
            natural.append(w)
        table.setColumnWidth(0, max(190, min(natural[0], 340)))
        table.setColumnWidth(2, max(56, natural[2]))
        table.setColumnWidth(3, max(160, min(natural[3], 300)))
        table.setColumnWidth(4, max(110, natural[4]))

    def selected_pkg(self):
        items = self.pkg_table.selectedItems()
        if not items:
            QMessageBox.information(self, "提示", "请先在列表中选择一个应用。")
            return ""
        return self.pkg_table.item(items[0].row(), 0).text().strip()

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

    def stop_app(self):
        pkg = self.selected_pkg()
        if pkg and self.require_device():
            self.adb.shell(f"am force-stop {pkg}")
            self.main.banner.show_msg(f"已强制停止：{pkg}", "ok", 5000)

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

class FilePage(BasePage):
    def __init__(self, main):
        super().__init__(main)
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(14)

        card = Card("文件传输")
        row = QHBoxLayout()
        self.remote_edit = QLineEdit("/sdcard")
        self.remote_edit.setObjectName("FieldInput")
        refresh = QPushButton("读取目录")
        refresh.setObjectName("GhostButton")
        refresh.clicked.connect(self.list_remote)
        pick = QPushButton("选择本地文件夹")
        pick.setObjectName("GhostButton")
        pick.clicked.connect(self.pick_local)
        row.addWidget(QLabel("设备目录"))
        row.addWidget(self.remote_edit, 1)
        row.addWidget(refresh)
        row.addWidget(pick)
        card.add_layout(row)

        row2 = QHBoxLayout()
        self.local_edit = QLineEdit(str(app_dir()))
        self.local_edit.setObjectName("FieldInput")
        self.local_edit.setCursorPosition(0)
        push_btn = QPushButton("推送到设备")
        push_btn.setObjectName("PrimaryButton")
        push_btn.clicked.connect(self.push_to_device)
        pull_btn = QPushButton("从设备拉取")
        pull_btn.setObjectName("GhostButton")
        pull_btn.clicked.connect(self.pull_from_device)
        row2.addWidget(QLabel("本地目录"))
        row2.addWidget(self.local_edit, 1)
        row2.addWidget(push_btn)
        row2.addWidget(pull_btn)
        card.add_layout(row2)

        self.file_table = QTableWidget(0, 3)
        self.file_table.setHorizontalHeaderLabels(["名称", "大小", "修改时间"])
        self.file_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.file_table.setEditTriggers(QTableWidget.NoEditTriggers)
        card.add(self.file_table)
        root.addWidget(card, 1)

    def pick_local(self):
        d = QFileDialog.getExistingDirectory(self, "选择本地目录", self.local_edit.text())
        if d:
            self.local_edit.setText(d)

    def list_remote(self):
        if not self.require_device():
            return
        path = self.remote_edit.text().strip() or "/sdcard"

        def job():
            out = self.adb.shell(f"ls -la {path}")
            rows = []
            for line in out.splitlines()[1:]:
                parts = line.split()
                if len(parts) < 8:
                    continue
                name = parts[-1]
                size = parts[4]
                mtime = " ".join(parts[5:8])
                rows.append((name, size, mtime))
            return rows

        def done(rows):
            self.file_table.setRowCount(len(rows))
            for i, r in enumerate(rows):
                for j, v in enumerate(r):
                    self.file_table.setItem(i, j, QTableWidgetItem(str(v)))

        self.worker(job, on_done=done,
                    on_fail=lambda e: self.main.banner.show_msg(f"读取目录失败：{e}", "err"))

    def push_to_device(self):
        if not self.require_device():
            return
        src = QFileDialog.getOpenFileName(self, "选择要推送的文件")
        if not src[0]:
            return
        remote = f"{self.remote_edit.text().strip()}/" + Path(src[0]).name
        self.main.set_busy(True, "推送中…")
        rc, out, err = self.adb.push(src[0], remote, timeout=600)
        self.main.set_busy(False)
        self.main.banner.show_msg(
            f"推送完成：{remote}" if rc == 0 else f"推送失败：{(err or out)[:160]}",
            "ok" if rc == 0 else "err", 7000)

    def pull_from_device(self):
        if not self.require_device():
            return
        remote = self.remote_edit.text().strip()
        local = self.local_edit.text().strip()
        self.main.set_busy(True, "拉取中…")
        rc, out, err = self.adb.pull(remote, local, timeout=600)
        self.main.set_busy(False)
        self.main.banner.show_msg(
            f"拉取完成 → {local}" if rc == 0 else f"拉取失败：{(err or out)[:160]}",
            "ok" if rc == 0 else "err", 7000)


# ---------------------------------------------------------------- 设备信息页

INFO_FIELDS = [
    ("设备型号", ["ro.product.model", "ro.product.brand"]),
    ("设备名称", ["ro.product.device"]),
    ("制造商", ["ro.product.manufacturer", "ro.product.brand"]),
    ("Android 版本", ["ro.build.version.release"]),
    ("SDK 版本", ["ro.build.version.sdk"]),
    ("安全补丁", ["ro.build.version.security_patch"]),
    ("构建指纹", ["ro.build.fingerprint"]),
    ("序列号", ["ro.serialno"]),
    ("处理器", ["ro.product.cpu.abi", "ro.board.platform"]),
]

# 设备信息页展示顺序（固定 18 项，设备类型置于首项）
INFO_ORDER = (
    ["设备类型"] + [n for n, _ in INFO_FIELDS] +
    ["CPU 核心数", "屏幕分辨率", "内存", "存储", "电池", "网络", "运行时间", "Root 状态"]
)


class InfoPage(BasePage):
    """设备信息（18 项）：卡片内容与行高自适应。

    每张卡片的高度按其内容实际占用的行数计算，内容多的排在前面、
    行高自动放大，内容少的挤在后面、行高自动压缩，保证信息不被裁切。
    """

    def __init__(self, main):
        super().__init__(main)
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(14)

        bar = QHBoxLayout()
        rb = QPushButton("刷新")
        rb.setObjectName("PrimaryButton")
        rb.clicked.connect(self.refresh)
        cb = QPushButton("复制全部信息")
        cb.setObjectName("GhostButton")
        cb.clicked.connect(self.copy_all)
        eb = QPushButton("导出诊断报告")
        eb.setObjectName("GhostButton")
        eb.clicked.connect(self.export_report)
        bar.addWidget(rb)
        bar.addWidget(cb)
        bar.addWidget(eb)
        bar.addStretch(1)
        root.addLayout(bar)

        # 卡片放在滚动区里：行高放大后总高度可能超出窗口
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        holder = QWidget()
        self._holder = holder
        self.grid = QGridLayout(holder)
        self.grid.setSpacing(12)
        self.grid.setContentsMargins(0, 0, 0, 0)
        scroll.setWidget(holder)
        root.addWidget(scroll, 1)

        self.fields = {}
        self.cards = {}
        self._build_cards()
        self._relayout_timer = QTimer(self)
        self._relayout_timer.setSingleShot(True)
        self._relayout_timer.timeout.connect(self._reflow)

    def _build_cards(self):
        for name in INFO_ORDER:
            c = Card(name)
            v = QLabel("—")
            v.setObjectName("InfoValue")
            v.setWordWrap(True)
            c.add(v)
            self.cards[name] = c
            self.fields[name] = v
        self._place(list(INFO_ORDER))

    # ---------------- 布局自适应 ----------------
    def _col_text_width(self) -> int:
        """单列可用的文字宽度（像素）。"""
        w = self._holder.width() or self.width()
        if w <= 0:
            w = 880
        w = (w - self.grid.spacing() * 2) // 3
        return max(160, w - 40)   # 减去卡片内边距 16×2 与余量

    def _card_height(self, name: str, text_width: int) -> int:
        """按内容实际行数计算卡片所需高度。"""
        card = self.cards[name]
        label = self.fields[name]
        fm = QFontMetrics(label.font())
        text = label.text() or "—"
        rect = fm.boundingRect(0, 0, text_width, 10000,
                               int(Qt.TextWordWrap) | int(Qt.AlignLeft) | int(Qt.AlignTop),
                               text)
        text_h = max(fm.height(), rect.height())
        title_h = QFontMetrics(card.title_label.font()).height()
        # 标题 10 间距 + 上下内边距 14×2
        return title_h + 10 + text_h + 30

    def _place(self, names):
        """按给定顺序把卡片摆进网格（每行 3 个）。"""
        while self.grid.count():
            self.grid.takeAt(0)
        for i, name in enumerate(names):
            self.grid.addWidget(self.cards[name], i // 3, i % 3)
        self.grid.setRowStretch((len(names) + 2) // 3, 1)

    def _reflow(self):
        """重排 + 自适应行高：长内容置前并放大行高，短内容压缩行高。"""
        text_width = self._col_text_width()
        heights = {n: self._card_height(n, text_width) for n in INFO_ORDER}
        for name, h in heights.items():
            self.cards[name].setFixedHeight(h)
        # 「设备类型」固定第一项，其余按内容长度降序（长的在前）
        rest = [n for n in INFO_ORDER if n != "设备类型"]
        rest.sort(key=lambda n: (-heights[n], INFO_ORDER.index(n)))
        self._place(["设备类型"] + rest)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._relayout_timer.start(120)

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
            data["CPU 核心数"] = self._parse_cpu_cores(adb, props)
            data["屏幕分辨率"] = self._parse_wm(adb.shell("wm size"))
            data["内存"] = self._parse_meminfo(adb.shell("cat /proc/meminfo"))
            data["存储"] = self._parse_df(adb.shell("df /data"))
            data["电池"] = self._parse_battery(adb.shell("dumpsys battery"))
            data["网络"] = self._parse_ip(adb.shell("ip -4 addr show"))
            up = adb.shell("cat /proc/uptime").strip()
            load = adb.shell("cat /proc/loadavg").strip()
            data["运行时间"] = f"{up}　负载 {load[:48]}"

            probe = DeviceProbe(adb, props)
            try:
                kind, why = probe.detect_type()
                data["设备类型"] = f"{kind}　（{why}）"
            except Exception as exc:
                data["设备类型"] = f"检测失败：{exc}"
            try:
                verdict, evidence = probe.detect_root()
                data["Root 状态"] = f"{verdict}　（{evidence}）"
            except Exception as exc:
                data["Root 状态"] = f"检测失败：{exc}"
            return data

        def done(data):
            for k, v in data.items():
                if k in self.fields:
                    self.fields[k].setText(v)
            QTimer.singleShot(0, self._reflow)

        self.worker(job, on_done=done,
                    on_fail=lambda e: self.main.banner.show_msg(f"读取设备信息失败：{e}", "err"))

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
    def _parse_wm(text):
        for line in text.splitlines():
            if "size" in line:
                return line.strip()
        return text.strip()[:120] or "—"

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
        used_pct = (total - avail) / total * 100
        return (f"总计 {total / 1048576:.2f} GB　可用 {avail / 1048576:.2f} GB"
                f"　占用 {used_pct:.1f}%")

    @staticmethod
    def _parse_df(text):
        lines = [l.strip() for l in text.splitlines() if l.strip()]
        for line in lines[1:]:
            parts = line.split()
            if len(parts) >= 4 and parts[0].startswith("/"):
                return f"{parts[0]}　总计 {parts[1]}　已用 {parts[2]}　可用 {parts[3]}"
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
        return (f"电量 {level}%　温度 {temp_txt}　电压 {volt_txt}　"
                f"状态 {status_map.get(st, st)}　健康 {health_map.get(hp, hp)}")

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
            return "　".join(addrs)
        return text.strip().replace("\n", "　")[:120] or "—"

    def copy_all(self):
        text = "\n".join(f"{k}：{v.text()}" for k, v in self.fields.items())
        QApplication.clipboard().setText(text)
        self.main.banner.show_msg("设备信息已复制到剪贴板", "ok", 4000)

    def export_report(self):
        if not self.require_device():
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "导出诊断报告", str(app_dir() / f"device_report_{datetime.datetime.now():%Y%m%d_%H%M%S}.txt"),
            "文本文件 (*.txt)")
        if not path:
            return
        text = "\n".join(f"{k}：{v.text()}" for k, v in self.fields.items())
        Path(path).write_text(text, encoding="utf-8")
        self.main.banner.show_msg(f"报告已导出：{path}", "ok", 5000)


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
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(12)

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
        """默认网段前缀：取顶部 IP 的前三段，缺省补 1。"""
        ip = self.main.ip_input.value()
        parts = [p for p in ip.split(".") if p] if ip else []
        parts = (parts + list(DEFAULT_IP_PREFIX))[:3]
        while len(parts) < 3:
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
                self.main.page("设备信息").refresh()
                # 对应行的「连接」按钮转绿，标识已连接状态
                for r, (btn, target) in self._row_buttons.items():
                    self._apply_btn_state(btn, "ok" if target == tgt else "err")
            else:
                self.main._conn_state = "err"
                self.main._apply_conn_style()
                self.main.banner.show_msg(f"连接失败：{msg}", "err", 8000)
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


class PerfPage(BasePage):
    def __init__(self, main):
        super().__init__(main)
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(14)

        bar = QHBoxLayout()
        self.btn_start = QPushButton("开始监控")
        self.btn_start.setObjectName("PrimaryButton")
        self.btn_start.clicked.connect(self.toggle)
        self.btn_csv = QPushButton("导出 CSV")
        self.btn_csv.setObjectName("GhostButton")
        self.btn_csv.clicked.connect(self.export_csv)
        il = QLabel("采样间隔(秒)")
        il.setObjectName("FieldLabel")
        self.interval = QSpinBox()
        self.interval.setRange(1, 60)
        self.interval.setValue(int(self.main.cfg["perf_interval"]))
        self.interval.valueChanged.connect(
            lambda v: self.main.cfg.__setitem__("perf_interval", v))
        bar.addWidget(self.btn_start)
        bar.addWidget(self.btn_csv)
        bar.addWidget(il)
        bar.addWidget(self.interval)
        bar.addStretch(1)
        root.addLayout(bar)

        cards = QHBoxLayout()
        self.m_cpu = MetricCard("CPU 占用", "%", "#2563EB")
        self.m_mem = MetricCard("内存占用", "%", "#16A34A")
        self.m_batt = MetricCard("电池电量", "%", "#D97706")
        self.m_net = MetricCard("下行速率", "KB/s", "#0EA5E9")
        self.m_disk = MetricCard("存储占用", "%", "#9333EA")
        for m in (self.m_cpu, self.m_mem, self.m_batt, self.m_net, self.m_disk):
            cards.addWidget(m)
        root.addLayout(cards)

        # 存储明细条：总量 / 已用 / 可用
        disk_card = Card("存储空间")
        disk_row = QHBoxLayout()
        self.disk_total = QLabel("总量 —")
        self.disk_used = QLabel("已用 —")
        self.disk_free = QLabel("可用 —")
        for lbl, color in ((self.disk_total, "#111827"), (self.disk_used, "#B91C1C"),
                           (self.disk_free, "#15803D")):
            lbl.setObjectName("DiskStat")
            lbl.setStyleSheet(f"color:{color};font-size:13px;font-weight:600;")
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
        charts.addWidget(self.c_cpu)
        charts.addWidget(self.c_mem)
        charts.addWidget(self.c_disk)
        root.addLayout(charts, 1)

        self.history = []
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.sample)
        self.running = False
        self._net_prev = None
        self.cpu_sampler = CpuSampler()
        self.last_cpu = 0.0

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
            net = self._parse_net(adb)
            total, used, avail, pct = DeviceProbe(adb).storage()
            return cpu, mem, batt, net, (total, used, avail, pct)

        def done(res):
            cpu, mem, batt, net, disk = res
            if cpu is not None:
                self.last_cpu = cpu
            total, used, avail, pct = disk
            self.m_cpu.set_value(f"{self.last_cpu:.1f}", "总占用")
            self.m_mem.set_value(f"{mem:.1f}", "已用比例")
            self.m_batt.set_value(f"{batt:.0f}", "电量")
            self.m_net.set_value(f"{net:.1f}", "KB/s")
            self.m_disk.set_value(f"{pct:.1f}", "已用比例")
            self.disk_total.setText(f"总量 {human_size(total)}")
            self.disk_used.setText(f"已用 {human_size(used)}")
            self.disk_free.setText(f"可用 {human_size(avail)}")
            self.disk_bar.setValue(int(pct))
            self.c_cpu.set_data(self.c_cpu.data + [self.last_cpu])
            self.c_mem.set_data(self.c_mem.data + [mem])
            self.c_disk.set_data(self.c_disk.data + [pct])
            self.history.append(
                (datetime.datetime.now(), self.last_cpu, mem, batt, net, pct))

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
        try:
            out = adb.shell("dumpsys battery")
            for line in out.splitlines():
                if "level:" in line:
                    return float(line.split(":")[1].strip())
        except Exception:
            pass
        return 0.0

    def _parse_net(self,adb):
        try:
            out = adb.shell("cat /proc/net/dev")
            now = time.time()
            total = 0
            for line in out.splitlines():
                if ":" not in line:
                    continue
                name, data = line.split(":", 1)
                if name.strip() == "lo":
                    continue
                cols = data.split()
                if len(cols) >= 9 and cols[8].isdigit():
                    total += int(cols[8])
            if self._net_prev is not None:
                ptime, ptotal = self._net_prev
                dt = max(now - ptime, 0.001)
                return max((total - ptotal) / dt / 1024, 0)
            self._net_prev = (now, total)
        except Exception:
            pass
        return 0.0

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
            f.write("时间,CPU%,内存%,电池%,下行KBps,存储占用%\n")
            for row in self.history:
                ts, cpu, mem, batt, net, disk = row
                f.write(f"{ts:%Y-%m-%d %H:%M:%S},{cpu:.2f},{mem:.2f},"
                        f"{batt:.0f},{net:.2f},{disk:.2f}\n")
        self.main.banner.show_msg(f"CSV 已导出：{path}", "ok", 5000)


# ---------------------------------------------------------------- 远程控制页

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
    """远程控制：遥控器式布局。

    左侧是十字方向键（D-pad）+ 中心确定键，右侧是 HOME / 返回 / 最近任务 /
    电源 / 菜单 / 音量等功能键；方向键支持长按连发。
    下方保留常用操作、文本输入、点击与滑动。
    """

    def __init__(self, main):
        super().__init__(main)
        root = QHBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(14)

        # ================= 左：遥控器 =================
        remote = Card("遥控器")
        rlay = QVBoxLayout()
        rlay.setSpacing(16)

        top = QHBoxLayout()
        top.setSpacing(22)

        # --- 十字方向键 ---
        dpad = QGridLayout()
        dpad.setSpacing(3)
        self._arrow(dpad, "up", "DPAD_UP", 0, 1)
        self._arrow(dpad, "left", "DPAD_LEFT", 1, 0)
        self._arrow(dpad, "right", "DPAD_RIGHT", 1, 2)
        self._arrow(dpad, "down", "DPAD_DOWN", 2, 1)
        ok_btn = QPushButton("确定")
        ok_btn.setObjectName("DpadCenter")
        ok_btn.setFixedSize(50, 50)
        ok_btn.setCursor(Qt.PointingHandCursor)
        ok_btn.clicked.connect(lambda: self.key("ENTER"))
        ok_wrap = QWidget()
        ok_lay = QVBoxLayout(ok_wrap)
        ok_lay.setContentsMargins(6, 6, 6, 6)
        ok_lay.addWidget(ok_btn, 0, Qt.AlignCenter)
        dpad.addWidget(ok_wrap, 1, 1)
        top.addLayout(dpad)
        top.addStretch(1)

        # --- 功能键 ---
        fn = QGridLayout()
        fn.setSpacing(8)
        func_keys = [
            ("HOME", "HOME"), ("返回", "BACK"),
            ("最近任务", "APP_SWITCH"), ("电源", "POWER"),
            ("菜单", "MENU"), ("音量 +", "VOLUME_UP"),
            ("音量 −", "VOLUME_DOWN"), ("静音", "VOLUME_MUTE"),
        ]
        for i, (text, code) in enumerate(func_keys):
            b = QPushButton(text)
            b.setObjectName("GhostButton")
            b.setMinimumHeight(40)
            b.setMinimumWidth(108)
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _=False, c=code: self.key(c))
            fn.addWidget(b, i // 2, i % 2)
        top.addLayout(fn)
        top.addStretch(1)
        rlay.addLayout(top)

        hint = QLabel("方向键支持长按连续发送；「确定」相当于遥控器 OK 键。")
        hint.setObjectName("Hint")
        hint.setWordWrap(True)
        rlay.addWidget(hint)
        remote.add_layout(rlay)
        root.addWidget(remote)

        # ================= 右：辅助操作 =================
        side = QWidget()
        slay = QVBoxLayout(side)
        slay.setContentsMargins(0, 0, 0, 0)
        slay.setSpacing(14)

        act_card = Card("常用操作")
        arow = QHBoxLayout()
        for text, code in (("唤醒屏幕", "224"), ("息屏 / 电源", "26")):
            b = QPushButton(text)
            b.setObjectName("GhostButton")
            b.clicked.connect(lambda _=False, c=code: self.key(c))
            arow.addWidget(b)
        shot = QPushButton("截屏并拉取")
        shot.setObjectName("GhostButton")
        shot.clicked.connect(lambda: self.main.page("屏幕截取").capture())
        arow.addWidget(shot)
        arow.addStretch(1)
        act_card.add_layout(arow)
        slay.addWidget(act_card)

        inp_card = Card("文本输入")
        irow = QHBoxLayout()
        self.text_input = QLineEdit()
        self.text_input.setObjectName("FieldInput")
        self.text_input.setPlaceholderText("输入要发送到设备的文字（不支持中文）")
        send = QPushButton("发送")
        send.setObjectName("PrimaryButton")
        send.clicked.connect(self.send_text)
        irow.addWidget(self.text_input, 1)
        irow.addWidget(send)
        inp_card.add_layout(irow)
        slay.addWidget(inp_card)

        tap_card = Card("点击与滑动")
        trow = QHBoxLayout()
        xl = QLabel("X"); xl.setObjectName("FieldLabel")
        self.x_spin = QSpinBox(); self.x_spin.setRange(0, 10000); self.x_spin.setValue(500)
        yl = QLabel("Y"); yl.setObjectName("FieldLabel")
        self.y_spin = QSpinBox(); self.y_spin.setRange(0, 10000); self.y_spin.setValue(500)
        tap = QPushButton("点击")
        tap.setObjectName("GhostButton")
        tap.clicked.connect(self.tap)
        longp = QPushButton("长按")
        longp.setObjectName("GhostButton")
        longp.clicked.connect(self.long_press)
        trow.addWidget(xl); trow.addWidget(self.x_spin)
        trow.addWidget(yl); trow.addWidget(self.y_spin)
        trow.addWidget(tap); trow.addWidget(longp)
        trow.addStretch(1)
        tap_card.add_layout(trow)
        srow = QHBoxLayout()
        sl = QLabel("滑动方向")
        sl.setObjectName("FieldLabel")
        self.dir_combo = QComboBox()
        self.dir_combo.addItems(["上滑", "下滑", "左滑", "右滑"])
        self.dir_combo.setFixedWidth(110)
        sw = QPushButton("执行滑动")
        sw.setObjectName("GhostButton")
        sw.clicked.connect(self.swipe)
        srow.addWidget(sl); srow.addWidget(self.dir_combo)
        srow.addWidget(sw); srow.addStretch(1)
        tap_card.add_layout(srow)
        slay.addWidget(tap_card)
        slay.addStretch(1)
        root.addWidget(side, 1)

    def _arrow(self, grid, direction, code, row, col):
        """方向键：四个按钮拼成十字，长按连发。"""
        b = DpadButton(direction)
        b.clicked.connect(lambda _=False, c=code: self.key(c, quiet=True))
        grid.addWidget(b, row, col)

    def key(self, code, quiet=False):
        if not self.require_device():
            return
        self.adb.shell(f"input keyevent {code}")
        if not quiet:
            self.main.banner.show_msg(f"已发送按键：{code}", "ok", 2500)

    def send_text(self):
        if not self.require_device():
            return
        text = self.text_input.text().strip()
        if not text:
            return
        safe = text.replace(" ", "%s").replace("'", "\\'")
        self.adb.shell(f"input text {safe}")
        self.main.banner.show_msg("文本已发送", "ok", 3000)

    def tap(self):
        if not self.require_device():
            return
        self.adb.shell(f"input tap {self.x_spin.value()} {self.y_spin.value()}")
        self.main.banner.show_msg("点击完成", "ok", 2500)

    def long_press(self):
        if not self.require_device():
            return
        x, y = self.x_spin.value(), self.y_spin.value()
        self.adb.shell(f"input swipe {x} {y} {x} {y} 800")
        self.main.banner.show_msg("长按完成", "ok", 2500)

    def swipe(self):
        if not self.require_device():
            return
        x, y = self.x_spin.value(), self.y_spin.value()
        d = self.dir_combo.currentText()
        dist = 400
        if d == "上滑":
            cmd = f"input swipe {x} {y} {x} {y - dist} 300"
        elif d == "下滑":
            cmd = f"input swipe {x} {y} {x} {y + dist} 300"
        elif d == "左滑":
            cmd = f"input swipe {x} {y} {x - dist} {y} 300"
        else:
            cmd = f"input swipe {x} {y} {x + dist} {y} 300"
        self.adb.shell(cmd)
        self.main.banner.show_msg(f"已{d}", "ok", 2500)


# ---------------------------------------------------------------- 日志与终端页

class LogPage(BasePage):
    # 跨线程投递日志行（后台读取线程 → 主线程刷新）
    line_signal = Signal(str)

    def __init__(self, main):
        super().__init__(main)
        self.line_signal.connect(self.append_line)
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(14)

        card = Card("设备日志 logcat")
        row = QHBoxLayout()
        self.btn_log = QPushButton("开始抓取")
        self.btn_log.setObjectName("PrimaryButton")
        self.btn_log.clicked.connect(self.toggle_log)
        self.btn_clear = QPushButton("清空")
        self.btn_clear.setObjectName("GhostButton")
        self.btn_clear.clicked.connect(lambda: self.log_view.clear())
        self.btn_save = QPushButton("导出日志")
        self.btn_save.setObjectName("GhostButton")
        self.btn_save.clicked.connect(self.export_log)
        fl = QLabel("过滤关键字")
        fl.setObjectName("FieldLabel")
        self.filter_edit = QLineEdit()
        self.filter_edit.setObjectName("FieldInput")
        self.filter_edit.setFixedWidth(220)
        self.filter_edit.textChanged.connect(self.apply_filter)
        row.addWidget(self.btn_log)
        row.addWidget(self.btn_clear)
        row.addWidget(self.btn_save)
        row.addWidget(fl)
        row.addWidget(self.filter_edit)
        row.addStretch(1)
        card.add_layout(row)

        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setObjectName("LogBox")
        card.add(self.log_view)
        root.addWidget(card, 1)

        term = Card("自定义 Shell")
        trow = QHBoxLayout()
        self.cmd_edit = QLineEdit()
        self.cmd_edit.setObjectName("FieldInput")
        self.cmd_edit.setPlaceholderText("输入 shell 命令，例如 ls /sdcard")
        self.cmd_edit.returnPressed.connect(self.run_cmd)
        run = QPushButton("执行")
        run.setObjectName("GhostButton")
        run.clicked.connect(self.run_cmd)
        trow.addWidget(self.cmd_edit, 1)
        trow.addWidget(run)
        term.add_layout(trow)
        self.term_view = QPlainTextEdit()
        self.term_view.setReadOnly(True)
        self.term_view.setMaximumHeight(150)
        self.term_view.setObjectName("LogBox")
        term.add(self.term_view)
        root.addWidget(term)

        self.proc = None
        self._all_lines = []

    def toggle_log(self):
        if self.proc:
            self.stop_log()
            return
        if not self.require_device():
            return
        try:
            si = AdbClient._startupinfo()
            self.proc = subprocess.Popen(
                [self.adb.adb_path] + self.adb._s(["logcat", "-v", "time"]),
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                startupinfo=si, bufsize=1,
            )
        except Exception as exc:
            self.proc = None
            self.main.banner.show_msg(f"启动 logcat 失败：{exc}", "err")
            return
        self.btn_log.setText("停止抓取")
        self.btn_log.setObjectName("GhostButton")
        self.btn_log.style().unpolish(self.btn_log)
        self.btn_log.style().polish(self.btn_log)
        import threading
        threading.Thread(target=self._reader, daemon=True).start()

    def _reader(self):
        proc = self.proc
        while proc and proc.stdout:
            try:
                line = proc.stdout.readline()
            except Exception:
                break
            if not line:
                break
            text = line.decode("utf-8", errors="replace").rstrip()
            self._all_lines.append(text)
            if len(self._all_lines) > 5000:
                del self._all_lines[:1000]
            self.line_signal.emit(text)

    def append_line(self, text):
        self.log_view.appendPlainText(text)
        if self.filter_edit.text().strip():
            return
        # 无过滤时保持最新在底部
        sb = self.log_view.verticalScrollBar()
        sb.setValue(sb.maximum())

    def apply_filter(self, keyword):
        kw = keyword.strip()
        self.log_view.clear()
        if not kw:
            for t in self._all_lines[-2000:]:
                self.log_view.appendPlainText(t)
            return
        for t in self._all_lines[-4000:]:
            if kw in t:
                self.log_view.appendPlainText(t)

    def stop_log(self):
        if self.proc:
            try:
                self.proc.terminate()
                self.proc.wait(timeout=3)
            except Exception:
                pass
            self.proc = None
        self.btn_log.setText("开始抓取")
        self.btn_log.setObjectName("PrimaryButton")
        self.btn_log.style().unpolish(self.btn_log)
        self.btn_log.style().polish(self.btn_log)

    def export_log(self):
        if not self._all_lines:
            self.main.banner.show_msg("暂无日志内容", "err", 3000)
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "导出日志",
            str(app_dir() / f"logcat_{datetime.datetime.now():%Y%m%d_%H%M%S}.txt"),
            "文本文件 (*.txt)")
        if not path:
            return
        Path(path).write_text("\n".join(self._all_lines), encoding="utf-8")
        self.main.banner.show_msg(f"日志已导出：{path}", "ok", 5000)

    def run_cmd(self):
        if not self.require_device():
            return
        cmd = self.cmd_edit.text().strip()
        if not cmd:
            return

        def job():
            return self.adb.shell(cmd, timeout=60)

        def done(out):
            self.term_view.appendPlainText(f"$ {cmd}\n{out}")

        self.worker(job, on_done=done,
                    on_fail=lambda e: self.term_view.appendPlainText(f"错误：{e}"))


# ---------------------------------------------------------------- 设置页

class SettingsPage(BasePage):
    def __init__(self, main):
        super().__init__(main)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        outer.addWidget(scroll)

        host = QWidget()
        scroll.setWidget(host)
        root = QVBoxLayout(host)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(14)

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
        form.addRow("默认截图目录", self.save_dir_edit)
        pick_row = QHBoxLayout()
        pick = QPushButton("浏览…")
        pick.setObjectName("GhostButton")
        pick.clicked.connect(self.pick_dir)
        pick_row.addWidget(pick)
        pick_row.addStretch(1)
        wrap = QWidget()
        wrap.setLayout(pick_row)
        form.addRow("", wrap)
        card.add_layout(form)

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

        # ---- 关于 ----
        about = Card("关于本软件")
        logo_row = QHBoxLayout()
        icon = QLabel()
        icon.setPixmap(self._logo_pixmap())
        icon.setFixedSize(56, 56)
        icon.setAlignment(Qt.AlignTop)
        logo_row.addWidget(icon)

        head = QLabel(
            f"<b style='font-size:16px'>{APP_NAME}</b> "
            f"<span style='color:#6B7280'>v{APP_VERSION}</span><br>"
            f"<span style='color:#6B7280'>开源的 ADB 截屏与设备运维工具 · 单文件免安装</span>")
        head.setWordWrap(True)
        logo_row.addWidget(head, 1)
        about.add_layout(logo_row)

        body = QLabel(f"""
<b>作者</b>：{APP_AUTHOR}　|　<b>联系邮箱</b>：{APP_EMAIL}<br>
<b>开源仓库</b>：<a href="{APP_REPO}">{APP_REPO}</a><br>
<b>开源协议</b>：MIT License（允许自由使用、修改、再分发，需保留版权声明）<br>
<b>当前版本</b>：v{APP_VERSION}　—　后续迭代将在此递增版本号<br><br>
<b>简要使用说明</b><br>
1) 顶部输入设备 IP（前两段默认 192.168，可改）→ 点【连接】，连接成功后按钮变绿；<br>
2) 进入左侧【屏幕截取】页点【立即截屏】，图片默认存到软件所在目录，
文件名形如 20261201201346.png（精确到秒）；<br>
3) 进入【屏幕录制】页，可设置输出格式、保存路径、文件命名、定时启动与录制时长，
倒计时结束自动停止，文件自动拉回本地；<br>
4) 需要找设备时进入【局域网扫描】页，填三段网段前缀点【开始扫描】，
结果表内点【连接】即可切换到该设备；<br>
5) 其余页面可对已连接设备做应用安装（含用途分析与卸载建议）、文件推送、
设备信息查看、性能监控、按键控制与日志抓取；<br>
6) 设备端需开启「开发者选项 → USB 调试」；网络连接还需开启「ADB 调试（网络）」。<br><br>
<b>免责声明</b><br>
本软件按「现状」提供，不含任何明示或默示担保。使用者须自行确保其操作符合所在组织的
设备管理规范与相关法律法规。本软件作者不对因使用本软件造成的设备损坏、数据丢失、
业务中断或任何间接损失承担责任。内置 adb 来自 Android SDK Platform-Tools（Apache-2.0），
其版权归 Google 所有。<br><br>
<b>运行路径</b><br>
程序目录：{app_dir()}<br>
配置文件：{self.main.cfg.path}<br>
内置 adb：{AdbClient.bundled_dir()}
""")
        body.setObjectName("Hint")
        body.setWordWrap(True)
        body.setOpenExternalLinks(True)
        body.setTextInteractionFlags(Qt.TextBrowserInteraction)
        about.add(body)
        root.addWidget(about)
        root.addStretch(1)

    def _logo_pixmap(self):
        """加载内置 Logo；打包后从 exe 解包目录取，源码运行取项目 assets。"""
        cand = asset_path("app-logo.png")
        if cand.exists():
            pm = QPixmap(str(cand))
            if not pm.isNull():
                return pm.scaled(56, 56, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        return QPixmap()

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
        self.main.adb = AdbClient(cfg["adb_path"] or AdbClient.locate())
        self.main.page("屏幕截取").dir_edit.setText(str(self.main.save_dir()))
        self.main.banner.show_msg("设置已保存", "ok", 4000)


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


class MainWindow(QMainWindow):
    NAV = [
        ("屏幕截取", "01"),
        ("屏幕录制", "02"),
        ("应用管理", "03"),
        ("文件传输", "04"),
        ("设备信息", "05"),
        ("性能监控", "06"),
        ("远程控制", "07"),
        ("日志与终端", "08"),
        ("局域网扫描", "09"),
        ("设置与关于", "10"),
    ]

    def __init__(self):
        super().__init__()
        self.cfg = Config()
        self.adb = AdbClient(self.cfg["adb_path"])
        self.connected = False
        self.serial = ""
        self._workers = []
        self._history = []
        self._conn_state = "idle"      # idle / ok / err

        self.setWindowTitle(f"{APP_NAME} v{APP_VERSION}")
        self.resize(1240, 800)
        self.setMinimumSize(1060, 660)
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
        self.status.setStyleSheet("background:#F3F5F9;color:#6B7280;")

        self._apply_style()
        self.refresh_devices()
        QTimer.singleShot(300, self._update_adb_chip)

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

        meta = QLabel(f"作者：{APP_AUTHOR}　意见反馈：{APP_EMAIL}")
        meta.setObjectName("AppMeta")
        lay.addWidget(meta)
        lay.addSpacing(12)
        lay.addStretch(1)

        self.adb_chip = StatusChip("ADB 检测中…")
        self.dev_chip = StatusChip("未连接设备", "idle")
        lay.addWidget(self.adb_chip)
        lay.addWidget(self.dev_chip)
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

        dev_lbl = QLabel("已连接设备")
        dev_lbl.setObjectName("FieldLabel")
        lay.addWidget(dev_lbl)
        self.device_combo = QComboBox()
        self.device_combo.setMinimumWidth(230)
        self.device_combo.setObjectName("FieldInput")
        self.device_combo.activated.connect(self._pick_device)
        lay.addWidget(self.device_combo)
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
        side.setFixedWidth(200)
        sl = QVBoxLayout(side)
        sl.setContentsMargins(0, 12, 0, 12)
        sl.setSpacing(2)
        self.nav = QListWidget()
        self.nav.setObjectName("NavList")
        for name, _ in self.NAV:
            item = QListWidgetItem(name)
            self.nav.addItem(item)
        # 预留足够高度，避免样式表生效后条目被压缩出现滚动条
        self.nav.setMinimumHeight(44 * len(self.NAV) + 8)
        self.nav.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.nav.currentRowChanged.connect(self._switch_page)
        sl.addWidget(self.nav)
        sl.addStretch(1)
        foot_logo = QLabel()
        foot_logo.setPixmap(self._app_icon_pixmap(44))
        foot_logo.setFixedSize(44, 44)
        foot_logo.setAlignment(Qt.AlignCenter)
        sl.addWidget(foot_logo, 0, Qt.AlignHCenter)
        ver = QLabel(f"v{APP_VERSION} · MIT 开源\n{APP_AUTHOR}")
        ver.setObjectName("SideFoot")
        ver.setAlignment(Qt.AlignCenter)
        ver.setWordWrap(True)
        sl.addWidget(ver)
        lay.addWidget(side)

        self.stack = QStackedWidget()
        self.pages = [
            ScreenshotPage(self), RecordPage(self), AppPage(self), FilePage(self),
            InfoPage(self), PerfPage(self), ControlPage(self), LogPage(self),
            ScanPage(self), SettingsPage(self),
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

    def _switch_page(self, row):
        if 0 <= row < len(self.pages):
            self.stack.setCurrentIndex(row)

    # ---------- 样式 ----------
    def _apply_style(self):
        self.setStyleSheet(STYLE_SHEET)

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
            self.dev_chip.set_state(f"● {self.serial} 已连接", "ok")
        else:
            self.dev_chip.set_state("未连接设备", "idle")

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
            else:
                self.connected = False
                self.btn_disconnect.setEnabled(False)
                self._conn_state = "err"
                self._apply_conn_style()
                self._update_device_chip()
                self.banner.show_msg(
                    f"连接失败：{msg}　|　请检查 IP / 网络 / 设备端是否开启 ADB 调试与网络调试。",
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
        self.banner.show_msg(f"连接异常：{exc}", "err", 8000)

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
        self.refresh_devices()
        scan = self.page("局域网扫描")
        if scan:
            scan.refresh_states()

    def refresh_devices(self):
        def job():
            return self.adb.devices()

        def done(devs):
            self.device_combo.clear()
            for serial, state in devs:
                self.device_combo.addItem(f"{serial}  [{state}]", serial)
            if not devs:
                self.device_combo.addItem("（未发现设备）", "")

        w = Worker(job)
        _keep(self, w)
        w.signals.done.connect(done)
        QThreadPool.globalInstance().start(w)

    def _pick_device(self, index):
        serial = self.device_combo.itemData(index)
        if not serial:
            return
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
        self._update_device_chip()
        self.banner.show_msg(f"已选择设备 {serial}", "ok", 4000)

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

    # ---------- 历史 ----------
    def add_history(self, path):
        self._history.insert(0, path)
        self._history = self._history[:20]
        lst = self.page("屏幕截取").history
        lst.clear()
        for p in self._history:
            lst.addItem(p)

    def closeEvent(self, event):
        try:
            self.page("日志与终端").stop_log()
        except Exception:
            pass
        try:
            self.page("屏幕录制").stop_any()
        except Exception:
            pass
        self.cfg.save()
        super().closeEvent(event)


# ---------------------------------------------------------------- 样式表

STYLE_SHEET = """
* { font-family: "Microsoft YaHei UI", "Segoe UI", sans-serif; font-size: 13px; color:#1F2937; }
QMainWindow, QWidget#Central { background:#F3F5F9; }

#HeaderBar { background:#1E2533; }
#AppTitle { color:#FFFFFF; font-size:16px; font-weight:700; }
#AppVer { color:#8A97AB; font-size:12px; }
#AppMeta { color:#7C8AA0; font-size:12px; }

#ConnBar { background:#FFFFFF; border-bottom:1px solid #E3E8EF; }
#Sidebar { background:#1E2533; border-right:1px solid #141A24; }
#SideFoot { color:#6B7A90; font-size:11px; padding:0 16px; }

QListWidget#NavList { background:transparent; border:none; outline:none; }
QListWidget#NavList::item { color:#C3CDDC; padding:11px 18px; border:none; }
QListWidget#NavList::item:hover { background:#29313F; color:#FFFFFF; }
QListWidget#NavList::item:selected { background:#2563EB; color:#FFFFFF; font-weight:600; }

QFrame#Card { background:#FFFFFF; border:1px solid #E3E8EF; border-radius:8px; }
QLabel#CardTitle { font-size:14px; font-weight:700; color:#111827; }
QLabel#FieldLabel { color:#6B7280; font-size:12px; }
QLabel#Hint { color:#9AA3AF; font-size:12px; }
QLabel#InfoValue { font-size:13px; color:#111827; }

QLineEdit, QSpinBox, QComboBox {
    background:#FFFFFF; border:1px solid #D8DEE7; border-radius:6px; padding:6px 10px; min-height:20px;
}
QLineEdit:focus, QSpinBox:focus, QComboBox:focus { border:1px solid #2563EB; }
QLineEdit:read-only { background:#F6F8FB; color:#4B5563; }
QLineEdit#IPBox { font-size:15px; font-weight:600; text-align:center; padding:6px 0; }
QLabel#IPDot { color:#9AA3AF; font-size:16px; font-weight:700; }
QComboBox::drop-down { border:none; width:22px; }
QComboBox QAbstractItemView { background:#FFFFFF; border:1px solid #D8DEE7; selection-background-color:#2563EB; }

QPushButton {
    background:#EEF1F6; border:1px solid #D8DEE7; border-radius:6px; padding:7px 14px; color:#1F2937;
}
QPushButton:hover { background:#E3E8EF; }
QPushButton:pressed { background:#D6DDE7; }
QPushButton:disabled { color:#AEB6C2; background:#F4F6F9; }
QPushButton#PrimaryButton { background:#2563EB; border:1px solid #2563EB; color:#FFFFFF; font-weight:600; }
QPushButton#PrimaryButton:hover { background:#1D4ED8; border-color:#1D4ED8; }
QPushButton#PrimaryButton:disabled { background:#93B4F5; border-color:#93B4F5; color:#EEF3FE; }
QPushButton#GhostButton { background:#FFFFFF; }
QPushButton#GhostButton:hover { background:#EFF3F9; }
QPushButton#BigButton {
    background:#2563EB; border:none; border-radius:8px; color:#FFFFFF; font-size:17px; font-weight:700;
}
QPushButton#BigButton:hover { background:#1D4ED8; }
QPushButton#BigButton:disabled { background:#9BB8F3; }

/* 遥控器十字方向键：按钮自绘，中心确定键为圆形 */
QPushButton#DpadCenter {
    background:#2563EB; border:none; border-radius:25px; color:#FFFFFF;
    font-size:14px; font-weight:700;
}
QPushButton#DpadCenter:hover { background:#1D4ED8; }
QPushButton#DpadCenter:pressed { background:#1A46BC; }

QLabel#PreviewBox {
    background:#F7F9FC; border:1px dashed #C9D3E0; border-radius:8px; color:#9AA3AF; font-size:14px;
}
QPlainTextEdit#LogBox, QTextEdit#LogBox {
    background:#0F1621; color:#C8D3E0; border:1px solid #1E2533; border-radius:6px;
    font-family:Consolas, "Courier New", monospace; font-size:12px;
}

QTableWidget { background:#FFFFFF; border:1px solid #E3E8EF; border-radius:6px; gridline-color:#EFF2F6; }
QHeaderView::section { background:#F7F9FC; color:#6B7280; border:none; border-bottom:1px solid #E3E8EF; padding:7px; }
QTableWidget::item { padding:5px 6px; }
QTableWidget::item:selected { background:#DBEAFE; color:#1F2937; }

QFrame#MetricCard { background:#FFFFFF; border:1px solid #E3E8EF; border-radius:8px; }
QLabel#MetricName { color:#6B7280; font-size:12px; }
QLabel#MetricValue { font-size:24px; font-weight:700; }
QLabel#MetricSub { color:#9AA3AF; font-size:11px; }

QProgressBar { border:1px solid #E3E8EF; border-radius:4px; background:#F3F5F9; text-align:center; height:16px; }
QProgressBar::chunk { background:#2563EB; border-radius:3px; }
QStatusBar { border-top:1px solid #E3E8EF; }
QScrollBar:vertical { background:transparent; width:10px; }
QScrollBar::handle:vertical { background:#C9D3E0; border-radius:5px; min-height:30px; }
QScrollBar::add-line, QScrollBar::sub-line { height:0; width:0; }
QToolTip { background:#1E2533; color:#FFFFFF; border:none; padding:5px 8px; border-radius:4px; }
"""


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


def _check_record(adb, serial, say):
    """录屏链路自检：唤醒屏幕 → 录制 6 秒 → 拉回本地 → 校验 MP4 索引。

    走的是与界面完全相同的 AdbClient 代码路径（含中文路径中转拉取），
    因此可以验证打包版的真实行为。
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
        good = b"ftyp" in blob[:64] and b"moov" in blob[-131072:]
        say(f"    录像 {local.name}  {len(blob)} 字节  "
            f"ftyp/moov={'通过' if good else '失败'}")
        return good
    say(f"    拉取失败：{(o + e).strip()[:160]}")
    return False


def cli_check(argv):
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
            port = int(rest[1]) if len(rest) > 1 else 5555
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

    if "--check" in sys.argv:
        return cli_check(sys.argv)

    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setStyle("Fusion")
    _bootstrap_fonts()

    win = MainWindow()
    win.show()

    if render_dir:
        out = Path(render_dir)
        out.mkdir(parents=True, exist_ok=True)
        app.processEvents()
        time.sleep(0.4)
        app.processEvents()
        titles = ["屏幕截取", "屏幕录制", "应用管理", "文件传输", "设备信息",
                  "性能监控", "远程控制", "日志与终端", "局域网扫描", "设置与关于"]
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
