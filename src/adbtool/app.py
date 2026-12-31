# -*- coding: utf-8 -*-
"""主窗口 MainWindow（导航、顶栏、设备切换、主题）。"""

from tool_log import log_warn
import sys
import json
import re
import urllib.request
import datetime

from pathlib import Path
from PySide6.QtCore import (
    Qt, QTimer, QThreadPool, QSize, QPoint, QUrl,
)
from PySide6.QtGui import QIcon, QPixmap, QDesktopServices
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QLabel, QPushButton, QLineEdit, QVBoxLayout,
    QHBoxLayout, QStackedWidget, QListWidget, QListWidgetItem, QMessageBox, QDialog,
    QAbstractItemView,
)

from .core.adb import AdbClient, Worker, _keep
from .core.config import Config
from .core.constants import APP_AUTHOR, APP_NAME, APP_REPO, APP_VERSION, DEFAULT_IP_PREFIX
from .core.paths import app_dir, asset_path
from .core.utils import explain_adb_error, sanitize_filename
from .pages.about import AboutPage
from .pages.app import AppPage
from .pages.control import ControlPage
from .pages.devices import DeviceListDialog, DevicePickerDialog, DevicesPage, PairDialog
from .pages.diagnostics import DiagnosticsPage
from .pages.files import FilesPage
from .pages.home import HomePage
from .pages.info import InfoPage
from .pages.perf import PerfPage
from .pages.record import RecordPage
from .pages.scan import ScanPage
from .pages.screenshot import ScreenshotPage
from .pages.settings import SettingsPage
from .pages.storage import StoragePage
from .ui.icons import nav_icon
from .ui.theme import build_style_sheet
from .ui.widgets import (
    Banner, CopyChip, DeviceCardButton, GlobalSearchPopup, SegmentIPInput, StatusChip,
    version_tuple,
)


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
        "应用管理": "应用 apk 安装 卸载 app 包名 启动 停止 详情 权限 签名 dumpsys",
        "远程控制": "遥控 控制 control 鼠标 键盘 按键 文件传输 推送 拉取 系统工具 分辨率 dpi 动画 桌面 时区 禁用 预装 真投屏 投屏 镜像 视频流 mirror 脚本 自动化 macro script 批量 运维",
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
        self._manual_disconnect = False
        self._reconnect_attempts = 0
        self._reconnecting = False
        self._heartbeat = QTimer(self)
        self._heartbeat.setInterval(30000)
        self._heartbeat.timeout.connect(self._heartbeat_check)
        self._heartbeat.start()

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
        def notice(msg):
            self.banner.show_msg(msg, "ok", 2600)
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
                self._manual_disconnect = False
                self._reconnect_attempts = 0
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
        self._manual_disconnect = True
        self._reconnect_attempts = 0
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

    def _heartbeat_check(self):
        """30 秒心跳：设备离线时自动尝试重连一次，不打断手动断开与渲染模式。"""
        if (not self.connected or not self.serial or self._manual_disconnect
                or self._reconnecting or self._reconnect_attempts >= 1
                or not self.cfg["auto_reconnect"]
                or "--render" in sys.argv or "--check" in sys.argv):
            return
        self._reconnecting = True
        serial = self.serial
        adb = self.adb

        def job():
            online = adb.is_online(serial)
            if online:
                return True, "online"
            if ":" in serial:
                host, _, port = serial.partition(":")
                try:
                    ok, msg, target = adb.connect(host, int(port or 5555))
                    return bool(ok and adb.get_state(target) == "device"), msg
                except Exception as exc:  # noqa: BLE001
                    log_warn("adbtool.app", exc)
                    return False, str(exc)
            # USB 序列号：不主动 connect，仅看 adb devices 是否重新出现
            devs = dict(adb.devices())
            return devs.get(serial) == "device", "USB 设备未在线"

        def done(res):
            self._reconnecting = False
            online, msg = res
            if online:
                self._reconnect_attempts = 0
                if self._conn_state != "ok":
                    self._conn_state = "ok"
                    self._apply_conn_style()
                    self.banner.show_msg(f"设备 {serial} 已自动恢复连接", "ok", 5000)
                return
            self._reconnect_attempts += 1
            self._conn_state = "err"
            self._apply_conn_style()
            self.banner.show_msg(
                f"设备 {serial} 离线，自动重连一次未成功（{str(msg)[:80]}）；"
                "请检查设备与网络后手动重连。", "err", 8000)

        w = Worker(job)
        _keep(self, w)
        w.signals.done.connect(done)
        w.signals.fail.connect(lambda e: (
            setattr(self, "_reconnecting", False),
            setattr(self, "_reconnect_attempts", 1),
            self.banner.show_msg(f"心跳检测异常：{e}", "err", 6000)))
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
            except Exception as exc:
                log_warn("adbtool.app", exc)
        self.connected = True
        self.serial = serial
        self.adb.serial = serial
        self._manual_disconnect = False
        self._reconnect_attempts = 0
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
            except Exception as exc:
                log_warn("adbtool.app", exc)
            self.connect_device()
            return
        self.connected = True
        self.serial = serial
        self.adb.serial = serial
        self._manual_disconnect = False
        self._reconnect_attempts = 0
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
                except Exception as exc:
                    log_warn("adbtool.app", exc)
                    mac = ""
                if re.fullmatch(r"([0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}", mac or ""):
                    if mac.upper() != "00:00:00:00:00:00":
                        return mac.upper()
            try:
                out = self.adb.shell("ip addr", timeout=8)
            except Exception as exc:
                log_warn("adbtool.app", exc)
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
                "https://api.github.com/repos/st800820/adb-screen-tool/releases/latest",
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
                except Exception as exc:
                    log_warn("adbtool.app", exc)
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
        except Exception as exc:
            log_warn("adbtool.app", exc)
        self._remember_device(self.serial, name)

    # ---------- 历史 ----------
    def add_history(self, path):
        self._history.insert(0, path)
        self._history = self._history[:50]
        try:
            self.page("屏幕截取").refresh_history()
        except Exception as exc:
            log_warn("adbtool.app", exc)

    def closeEvent(self, event):
        for name in ("诊断采集", "屏幕录制", "远程控制"):
            try:
                page = self.page(name)
                if name == "诊断采集":
                    page.stop_if_running()
                else:
                    page.stop_any()
            except Exception as exc:
                log_warn("adbtool.app", exc)
        try:
            self.page("屏幕录制").stop_any()
        except Exception as exc:
            log_warn("adbtool.app", exc)
        try:
            self.page("诊断采集").stop_if_running()
        except Exception as exc:
            log_warn("adbtool.app", exc)
        self.cfg.save()
        super().closeEvent(event)
