#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
ADB Screen Tool —— 开源的 ADB 截屏与设备运维工具（免安装单文件版）

功能：
    · 分段式 IP 输入（Windows 网络设置风格，前两段默认 192.168）→ 一键 adb 连接
    · 截屏：点击即截、预览、目录可改、文件名 yyyyMMddHHmmss.png（秒级）
    · 应用管理：APK 安装、批量安装、指定目录推送安装、启动/卸载/提取
    · 文件传输：本地 ↔ 设备双向推送拉取、设备目录浏览
    · 设备信息：型号/版本/分辨率/CPU/内存/存储/电池/网络
    · 性能监控：CPU/内存/电池/网络速率实时曲线 + CSV 导出
    · 远程控制：按键、文本输入、点击/滑动/长按、息屏唤醒
    · 日志与终端：logcat 实时抓取过滤 + 自定义 shell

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
from pathlib import Path

from PySide6.QtCore import (
    Qt, QTimer, QRunnable, QObject, Signal, QThreadPool, QSize, QRectF, QPointF,
)
from PySide6.QtGui import (
    QIcon, QPixmap, QPainter, QPen, QColor, QFont, QPainterPath, QBrush, QFontMetrics,
)
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QLabel, QPushButton, QLineEdit, QSpinBox,
    QComboBox, QCheckBox, QVBoxLayout, QHBoxLayout, QGridLayout, QStackedWidget,
    QListWidget, QListWidgetItem, QTableWidget, QTableWidgetItem, QHeaderView,
    QTextEdit, QPlainTextEdit, QGroupBox, QFileDialog,
    QMessageBox, QScrollArea, QFrame, QSizePolicy, QSplitter, QTabWidget,
    QProgressBar, QDialog, QFormLayout, QRadioButton, QButtonGroup,
    QAbstractSpinBox,
)

APP_NAME = "ADB Screen Tool"
APP_VERSION = "1.0.0"
DEFAULT_IP_PREFIX = ("192", "168")
REMOTE_TMP = "/sdcard/_adbtool_tmp.png"

# ---------------------------------------------------------------- 路径与配置

def app_dir() -> Path:
    """程序所在目录（打包后为 exe 目录；源码运行时为项目根目录）。"""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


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
        """按优先级探测 adb：配置 > 同级 platform-tools > 内置(解压到持久目录) > PATH。"""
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
        dst_root = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "ADBScreenTool" / "platform-tools"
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

    def pull(self, remote: str, local: str, timeout: int = 120):
        return self.run(self._s(["pull", remote, local]), timeout=timeout)

    def push(self, local: str, remote: str, timeout: int = 300):
        return self.run(self._s(["push", local, remote]), timeout=timeout)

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


class SegmentIPInput(QWidget):
    """Windows 网络设置风格的分段 IP 输入（前两段默认 192.168，可改）。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)
        self.boxes = []
        for i in range(4):
            if i:
                dot = QLabel(".")
                dot.setObjectName("IPDot")
                lay.addWidget(dot)
            box = QLineEdit()
            box.setObjectName("IPBox")
            box.setFixedWidth(52)
            box.setAlignment(Qt.AlignCenter)
            box.setMaxLength(3)
            box.setPlaceholderText("0" * (i + 1) if i < 2 else "")
            box.textChanged.connect(lambda t, b=box: self._on_text(b))
            box.installEventFilter(self)
            lay.addWidget(box)
            self.boxes.append(box)
        lay.addSpacing(10)
        self.port = QSpinBox()
        self.port.setRange(1, 65535)
        self.port.setValue(5555)
        self.port.setFixedWidth(76)
        self.port.setAlignment(Qt.AlignCenter)
        self.port.setButtonSymbols(QAbstractSpinBox.NoButtons)
        self.port.setObjectName("IPBox")
        lay.addWidget(self.port)
        self.set_prefix(DEFAULT_IP_PREFIX[0], DEFAULT_IP_PREFIX[1])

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
        if len(digits) == 3 and idx < 3:
            self.boxes[idx + 1].setFocus()
            self.boxes[idx + 1].selectAll()

    # --- 值 ---
    def set_prefix(self, a, b):
        self.boxes[0].setText(a)
        self.boxes[1].setText(b)

    def value(self) -> str:
        parts = [b.text().strip() for b in self.boxes]
        if not all(parts):
            return ""
        return ".".join(parts)

    def set_value(self, ip: str):
        parts = ip.replace(":", ".").split(".")
        for i in range(4):
            self.boxes[i].setText(parts[i] if i < len(parts) else "")

    def port_value(self) -> int:
        return self.port.value()

    def is_valid(self) -> bool:
        v = self.value()
        if not v:
            return False
        for p in v.split("."):
            if not p.isdigit() or not (0 <= int(p) <= 255):
                return False
        return True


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
        left = Card("截屏")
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
        if data[:4] == b"\x89PNG":
            target.write_bytes(data)
        else:
            rc, out, err = adb.run(adb._s(["shell", "screencap", "-p", remote]), timeout=40)
            if rc != 0:
                raise AdbError(f"设备截屏失败：{(err or out).strip()[:200]}")
            rc, out, err = adb.pull(remote, str(target), timeout=120)
            adb.shell(f"rm -f {remote}", timeout=20)     # 设备端临时文件清理
            if rc != 0 or not target.exists():
                raise AdbError(f"拉取截图失败：{(err or out).strip()[:200]}")
        if target.exists() and target.stat().st_size == 0:
            target.unlink(missing_ok=True)
            raise AdbError("截图文件为空，已删除")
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


# ---------------------------------------------------------------- 应用管理页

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
        self.pkg_table = QTableWidget(0, 3)
        self.pkg_table.setHorizontalHeaderLabels(["包名", "APK 路径", "类型"])
        self.pkg_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.pkg_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.pkg_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.pkg_table.setEditTriggers(QTableWidget.NoEditTriggers)
        list_card.add(self.pkg_table)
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
                if "=" in body:
                    path, pkg = body.split("=", 1)
                else:
                    path, pkg = "", body
                rows.append((pkg.strip(), path.strip(), "系统" if "system" in path else "用户"))
            return rows

        def done(rows):
            self.pkg_table.setRowCount(len(rows))
            for i, (pkg, path, kind) in enumerate(rows):
                self.pkg_table.setItem(i, 0, QTableWidgetItem(pkg))
                self.pkg_table.setItem(i, 1, QTableWidgetItem(path))
                self.pkg_table.setItem(i, 2, QTableWidgetItem(kind))

        self.worker(job, on_done=done,
                    on_fail=lambda e: self.main.banner.show_msg(f"读取应用列表失败：{e}", "err"))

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
    ("Android 版本", ["ro.build.version.release"]),
    ("SDK 版本", ["ro.build.version.sdk"]),
    ("安全补丁", ["ro.build.version.security_patch"]),
    ("构建指纹", ["ro.build.fingerprint"]),
    ("序列号", ["ro.serialno"]),
    ("处理器", ["ro.product.cpu.abi", "ro.board.platform"]),
]


class InfoPage(BasePage):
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

        self.grid = QGridLayout()
        self.grid.setSpacing(12)
        root.addLayout(self.grid, 1)
        self.fields = {}
        self._build_cards()

    def _build_cards(self):
        for i, (name, _) in enumerate(INFO_FIELDS):
            c = Card(name)
            v = QLabel("—")
            v.setObjectName("InfoValue")
            v.setWordWrap(True)
            c.add(v)
            self.grid.addWidget(c, i // 3, i % 3)
            self.fields[name] = v
        # 动态项
        for name in ("屏幕分辨率", "内存", "存储", "电池", "网络", "运行时间"):
            c = Card(name)
            v = QLabel("—")
            v.setObjectName("InfoValue")
            v.setWordWrap(True)
            c.add(v)
            idx = len(self.fields)
            self.grid.addWidget(c, idx // 3, idx % 3)
            self.fields[name] = v

    def refresh(self):
        if not self.require_device():
            return

        def job():
            adb = self.adb
            data = {}
            for name, props in INFO_FIELDS:
                vals = [adb.getprop(p) for p in props]
                vals = [v for v in vals if v]
                data[name] = " / ".join(vals) if vals else "—"
            data["屏幕分辨率"] = self._parse_wm(adb.shell("wm size"))
            data["内存"] = self._parse_meminfo(adb.shell("cat /proc/meminfo"))
            data["存储"] = self._parse_df(adb.shell("df /data"))
            data["电池"] = self._parse_battery(adb.shell("dumpsys battery"))
            data["网络"] = self._parse_ip(adb.shell("ip -4 addr show"))
            up = adb.shell("cat /proc/uptime").strip()
            load = adb.shell("cat /proc/loadavg").strip()
            data["运行时间"] = f"{up}　负载 {load[:48]}"
            return data

        def done(data):
            for k, v in data.items():
                if k in self.fields:
                    self.fields[k].setText(v)

        self.worker(job, on_done=done,
                    on_fail=lambda e: self.main.banner.show_msg(f"读取设备信息失败：{e}", "err"))

    # ---- 解析器：全部在 Python 侧完成，避免依赖设备端 head/tail/awk ----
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
        for m in (self.m_cpu, self.m_mem, self.m_batt, self.m_net):
            cards.addWidget(m)
        root.addLayout(cards)

        charts = QHBoxLayout()
        self.c_cpu = Sparkline("CPU 占用趋势", "#2563EB", "%")
        self.c_mem = Sparkline("内存占用趋势", "#16A34A", "%")
        charts.addWidget(self.c_cpu)
        charts.addWidget(self.c_mem)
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
            return cpu, mem, batt, net

        def done(res):
            cpu, mem, batt, net = res
            if cpu is not None:
                self.last_cpu = cpu
            self.m_cpu.set_value(f"{self.last_cpu:.1f}", "总占用")
            self.m_mem.set_value(f"{mem:.1f}", "已用比例")
            self.m_batt.set_value(f"{batt:.0f}", "电量")
            self.m_net.set_value(f"{net:.1f}", "KB/s")
            self.c_cpu.set_data(self.c_cpu.data + [self.last_cpu])
            self.c_mem.set_data(self.c_mem.data + [mem])
            self.history.append(
                (datetime.datetime.now(), self.last_cpu, mem, batt, net))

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
            f.write("时间,CPU%,内存%,电池%,下行KBps\n")
            for ts, cpu, mem, batt, net in self.history:
                f.write(f"{ts:%Y-%m-%d %H:%M:%S},{cpu:.2f},{mem:.2f},{batt:.0f},{net:.2f}\n")
        self.main.banner.show_msg(f"CSV 已导出：{path}", "ok", 5000)


# ---------------------------------------------------------------- 远程控制页

class ControlPage(BasePage):
    def __init__(self, main):
        super().__init__(main)
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(14)

        key_card = Card("按键")
        grid = QGridLayout()
        grid.setSpacing(8)
        keys = [
            ("HOME", "HOME"), ("返回", "BACK"), ("最近任务", "APP_SWITCH"),
            ("电源", "POWER"), ("音量+", "VOLUME_UP"), ("音量-", "VOLUME_DOWN"),
            ("菜单", "MENU"), ("上", "DPAD_UP"), ("下", "DPAD_DOWN"),
            ("左", "DPAD_LEFT"), ("右", "DPAD_RIGHT"), ("确定", "ENTER"),
        ]
        for i, (text, code) in enumerate(keys):
            b = QPushButton(text)
            b.setObjectName("GhostButton")
            b.setMinimumHeight(38)
            b.clicked.connect(lambda _=False, c=code: self.key(c))
            grid.addWidget(b, i // 4, i % 4)
        key_card.add_layout(grid)
        root.addWidget(key_card)

        act_card = Card("常用操作")
        arow = QHBoxLayout()
        for text, cmd in (("息屏", "26"), ("唤醒", "26"), ("截屏并拉取", None)):
            b = QPushButton(text)
            b.setObjectName("GhostButton")
            if cmd:
                b.clicked.connect(lambda _=False, c=cmd: self.key(c))
            else:
                b.clicked.connect(lambda: self.main.pages[0].capture())
            arow.addWidget(b)
        arow.addStretch(1)
        act_card.add_layout(arow)
        root.addWidget(act_card)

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
        root.addWidget(inp_card)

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
        root.addWidget(tap_card)
        root.addStretch(1)

    def key(self, code):
        if not self.require_device():
            return
        self.adb.shell(f"input keyevent {code}")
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
        root = QVBoxLayout(self)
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
        row = QHBoxLayout()
        pick = QPushButton("浏览…")
        pick.setObjectName("GhostButton")
        pick.clicked.connect(self.pick_dir)
        row.addWidget(pick)
        row.addStretch(1)
        wrap = QWidget()
        wrap.setLayout(row)
        form.addRow("", wrap)
        card.add_layout(form)

        save_btn = QPushButton("保存设置")
        save_btn.setObjectName("PrimaryButton")
        save_btn.clicked.connect(self.save)
        card.add(save_btn)
        root.addWidget(card)

        about = Card("关于")
        info = QLabel(
            f"<b>{APP_NAME}</b> v{APP_VERSION}<br>"
            "开源的 ADB 截屏与设备运维工具，单文件免安装。<br>"
            "License: MIT　|　平台: Windows / Linux / macOS<br>"
            f"程序目录：{app_dir()}<br>"
            f"配置文件：{self.main.cfg.path}")
        info.setObjectName("Hint")
        info.setWordWrap(True)
        about.add(info)
        root.addWidget(about)
        root.addStretch(1)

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
        self.main.pages[0].dir_edit.setText(str(self.main.save_dir()))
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
        ("截屏", "01"),
        ("应用管理", "02"),
        ("文件传输", "03"),
        ("设备信息", "04"),
        ("性能监控", "05"),
        ("远程控制", "06"),
        ("日志与终端", "07"),
        ("设置", "08"),
    ]

    def __init__(self):
        super().__init__()
        self.cfg = Config()
        self.adb = AdbClient(self.cfg["adb_path"])
        self.connected = False
        self.serial = ""
        self._workers = []
        self._history = []

        self.setWindowTitle(f"{APP_NAME} v{APP_VERSION}")
        self.resize(1180, 760)
        self.setMinimumSize(1000, 640)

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
        bar = QWidget()
        bar.setObjectName("HeaderBar")
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(16, 10, 16, 10)
        title = QLabel(APP_NAME)
        title.setObjectName("AppTitle")
        lay.addWidget(title)
        ver = QLabel(f"v{APP_VERSION}")
        ver.setObjectName("AppVer")
        lay.addWidget(ver)
        lay.addStretch(1)
        self.adb_chip = StatusChip("ADB 检测中…")
        self.dev_chip = StatusChip("未连接设备", "idle")
        lay.addWidget(self.adb_chip)
        lay.addWidget(self.dev_chip)
        return bar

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
        self.btn_connect.clicked.connect(self.connect_device)
        lay.addWidget(self.btn_connect)

        self.btn_disconnect = QPushButton("断开")
        self.btn_disconnect.setObjectName("GhostButton")
        self.btn_disconnect.setFixedWidth(84)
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

        self.btn_scan = QPushButton("扫描局域网")
        self.btn_scan.setObjectName("GhostButton")
        self.btn_scan.setToolTip("扫描当前网段 5555 端口，自动找出可连接的设备")
        self.btn_scan.clicked.connect(self.scan_lan)
        lay.addWidget(self.btn_scan)
        return bar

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
        ver = QLabel("MIT License · 开源")
        ver.setObjectName("SideFoot")
        sl.addWidget(ver)
        lay.addWidget(side)

        self.stack = QStackedWidget()
        self.pages = [
            ScreenshotPage(self), AppPage(self), FilePage(self), InfoPage(self),
            PerfPage(self), ControlPage(self), LogPage(self), SettingsPage(self),
        ]
        for p in self.pages:
            self.stack.addWidget(p)
        lay.addWidget(self.stack, 1)
        self.nav.setCurrentRow(0)
        return body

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
        mapping = {
            "yyyy": ts.strftime("%Y"), "yy": ts.strftime("%y"),
            "MM": ts.strftime("%m"), "dd": ts.strftime("%d"),
            "HH": ts.strftime("%H"), "mm": ts.strftime("%M"), "ss": ts.strftime("%S"),
        }
        out, i = "", 0
        while i < len(tpl):
            matched = False
            for k in sorted(mapping, key=len, reverse=True):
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
                self._update_device_chip()
                self.banner.show_msg(
                    f"已连接 {target}，可进行截屏或其他操作。", "ok", 8000)
                self.refresh_devices()
                self.pages[3].refresh()      # 设备信息
                box = QMessageBox(self)
                box.setWindowTitle("连接成功")
                box.setIcon(QMessageBox.Information)
                box.setText(f"已连接设备：{target}\n\n现在可以截屏，或前往左侧其他功能页。")
                btn_capture = box.addButton("立即截屏", QMessageBox.AcceptRole)
                box.addButton("稍后", QMessageBox.RejectRole)
                box.exec()
                if box.clickedButton() is btn_capture:
                    self.pages[0].capture()
            else:
                self.connected = False
                self.btn_disconnect.setEnabled(False)
                self._update_device_chip()
                self.banner.show_msg(
                    f"连接失败：{msg}　|　请检查 IP / 网络 / 设备端是否开启 ADB 调试与网络调试。",
                    "err", 12000)

        w = Worker(job)
        _keep(self, w)
        w.signals.done.connect(done)
        w.signals.fail.connect(lambda e: (self.set_busy(False),
                                           self.banner.show_msg(f"连接异常：{e}", "err", 8000)))
        QThreadPool.globalInstance().start(w)

    def disconnect_device(self):
        if not self.serial:
            return
        self.adb.disconnect(self.serial)
        self.connected = False
        self.btn_disconnect.setEnabled(False)
        self._update_device_chip()
        self.banner.show_msg("已断开连接", "info", 4000)
        self.refresh_devices()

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

    def scan_lan(self):
        """并发扫描当前网段 5555 端口，自动找出可连接的设备。"""
        ip = self.ip_input.value()
        if not self.ip_input.is_valid():
            QMessageBox.warning(self, "IP 不合法", "请先输入本机所在网段，例如 192.168.1.100")
            return
        prefix = ".".join(ip.split(".")[:3])
        self.set_busy(True, "扫描中…")
        self.banner.show_msg(f"正在扫描 {prefix}.0/24 的 5555 端口…", "busy", 0)

        def job():
            from concurrent.futures import ThreadPoolExecutor
            hosts = [f"{prefix}.{i}" for i in range(1, 255)]

            def probe(host):
                s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                s.settimeout(0.4)
                try:
                    s.connect((host, 5555))
                    return host
                except Exception:
                    return None
                finally:
                    s.close()

            with ThreadPoolExecutor(max_workers=64) as pool:
                hits = [h for h in pool.map(probe, hosts) if h]
            ok_list = []
            for h in hits:
                ok, msg, target = self.adb.connect(h, 5555)
                if ok:
                    ok_list.append(target)
            return hits, ok_list

        def done(res):
            hits, ok_list = res
            self.set_busy(False)
            if ok_list:
                self.banner.show_msg(
                    f"扫描完成：发现 {len(hits)} 个开放端口，连接成功 {len(ok_list)} 个："
                    f"{', '.join(ok_list)}", "ok", 12000)
                self.refresh_devices()
            elif hits:
                self.banner.show_msg(
                    f"扫描到 {len(hits)} 个开放 5555 端口的设备，但连接失败：{', '.join(hits)}",
                    "err", 12000)
            else:
                self.banner.show_msg(f"扫描 {prefix}.0/24 未发现开放的 5555 端口", "err", 8000)

        w = Worker(job)
        _keep(self, w)
        w.signals.done.connect(done)
        w.signals.fail.connect(lambda e: (self.set_busy(False),
                                           self.banner.show_msg(f"扫描失败：{e}", "err", 6000)))
        QThreadPool.globalInstance().start(w)

    # ---------- 历史 ----------
    def add_history(self, path):
        self._history.insert(0, path)
        self._history = self._history[:20]
        lst = self.pages[0].history
        lst.clear()
        for p in self._history:
            lst.addItem(p)

    def closeEvent(self, event):
        try:
            self.pages[6].stop_log()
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
            out_dir = app_dir() / "output" / "selftest"
            out_dir.mkdir(parents=True, exist_ok=True)
            target_png = out_dir / f"{datetime.datetime.now():%Y%m%d%H%M%S}.png"
            data = b""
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
                ok_all = good
            else:
                ok_all = False
                say("!! 自检失败：截图未生成")
    elif ok_all:
        say("[4] 未指定目标，跳过连接与截屏测试")

    say("-" * 60)
    say("自检结论：" + ("全部通过" if ok_all else "存在失败项"))
    report = "\n".join(lines)

    try:
        report_dir = app_dir() / "output" / "selftest"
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


def main():
    render_dir = None
    if "--render" in sys.argv:
        idx = sys.argv.index("--render")
        render_dir = sys.argv[idx + 1] if len(sys.argv) > idx + 1 else str(app_dir() / "output" / "ui")
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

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
        titles = ["主界面", "应用管理", "文件传输", "设备信息",
                  "性能监控", "远程控制", "日志与终端", "设置"]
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
