# -*- coding: utf-8 -*-
"""设备列表页与多设备并行监控。"""

from tool_log import log_warn
from PySide6.QtCore import Qt, QTimer, QThreadPool
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QWidget, QLabel, QPushButton, QLineEdit, QVBoxLayout, QHBoxLayout, QGridLayout,
    QTableWidget, QTableWidgetItem, QHeaderView, QFrame, QDialog, QFormLayout,
    QInputDialog,
)

from ..core import device_history
from ..core.adb import Worker, _keep
from ..core.metrics import sample_device_metrics
from ..core.utils import local_ip_prefix, scan_subnet
from ..ui.widgets import BasePage, Card, DeviceCard, SegmentIPInput, add_page_header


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
        except Exception as exc:
            log_warn("pages.devices", exc)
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

        for item in device_history.sort_items(self.main.cfg["known_devices"] or []):
            self._add_row(device_history.labeled_name(item),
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
        except Exception as exc:
            log_warn("pages.devices", exc)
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
        except Exception as exc:
            log_warn("pages.devices", exc)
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
        except Exception as exc:
            log_warn("pages.devices", exc)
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
        _act("批量运维", self.open_batch_ops, "SoftButton")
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
        self.known_table = QTableWidget(0, 4)
        self.known_table.setHorizontalHeaderLabels(["设备", "别名", "最近连接", "状态"])
        self.known_table.horizontalHeader().setHighlightSections(False)
        self.known_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.known_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.known_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.known_table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeToContents)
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
        self.btn_know_alias = QPushButton("设别名")
        self.btn_know_alias.setObjectName("GhostButton")
        self.btn_know_alias.clicked.connect(self.set_known_alias)
        self.btn_know_fav = QPushButton("收藏")
        self.btn_know_fav.setObjectName("GhostButton")
        self.btn_know_fav.clicked.connect(self.toggle_known_favorite)
        self.btn_know_del = QPushButton("移除记录")
        self.btn_know_del.setObjectName("GhostButton")
        self.btn_know_del.clicked.connect(self.remove_known)
        krow.addWidget(self.btn_know_conn)
        krow.addWidget(self.btn_know_alias)
        krow.addWidget(self.btn_know_fav)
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
        self.ip_edit.setPlaceholderText("192.0.2.10")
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
                except Exception as exc:
                    log_warn("pages.devices", exc)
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

    def open_batch_ops(self):
        """批量运维（v1.19）：多设备并行截屏 / 安装 APK / 推送文件 / 采集日志。"""
        from .batch import BatchOpsDialog
        BatchOpsDialog(self.main, parent=self).exec()

    def refresh_known(self):
        items = device_history.sort_items(self.main.cfg["known_devices"] or [])
        online = {s for s, st in self._devices if st == "device"}
        self.known_table.setRowCount(len(items))
        for i, it in enumerate(items):
            serial = it["serial"]
            self.known_table.setItem(i, 0, QTableWidgetItem(
                ("★ " if it["favorite"] else "") + serial))
            self.known_table.setItem(i, 1, QTableWidgetItem(it["alias"]))
            self.known_table.setItem(i, 2, QTableWidgetItem(it["last"]))
            self.known_table.setItem(i, 3, QTableWidgetItem(
                "在线" if serial in online else "离线"))
        self.known_table.resizeRowsToContents()

    def _selected_known(self):
        row = self.known_table.currentRow()
        items = device_history.sort_items(self.main.cfg["known_devices"] or [])
        if 0 <= row < len(items):
            return items[row]
        return None

    def connect_known(self):
        it = self._selected_known()
        if it:
            self.activate(str(it.get("serial", "")))

    def set_known_alias(self):
        it = self._selected_known()
        if not it:
            return
        alias, ok = QInputDialog.getText(
            self, "设置设备别名", f"为 {it['serial']} 设置别名（留空清除）：",
            text=it.get("alias", ""))
        if not ok:
            return
        items = device_history.set_alias(
            self.main.cfg["known_devices"] or [], it["serial"], alias)
        self.main.cfg["known_devices"] = items
        self.main.cfg.save()
        self.refresh_known()

    def toggle_known_favorite(self):
        it = self._selected_known()
        if not it:
            return
        items, fav = device_history.toggle_favorite(
            self.main.cfg["known_devices"] or [], it["serial"])
        self.main.cfg["known_devices"] = items
        self.main.cfg.save()
        self.refresh_known()
        self.main.banner.show_msg(
            f"已{'收藏' if fav else '取消收藏'} {device_history.display_name(it)}", "ok", 3000)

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
            self.lbl_manual.setText("IP 格式不正确，请输入 4 段数字，例如 192.0.2.10")
            return
        if not port.isdigit() or not (1 <= int(port) <= 65535):
            self.lbl_manual.setText("端口应为 1–65535 的数字")
            return
        self.lbl_manual.setText(f"正在连接 {ip}:{port} …")
        self.main.ip_input.set_value(ip)
        try:
            self.main.ip_input.port.setValue(int(port))
        except Exception as exc:
            log_warn("pages.devices", exc)
        # 复用主窗口连接流程（状态条、记住设备、首页刷新、MAC 等全部联动）
        self.main.connect_device()
        QTimer.singleShot(1500, lambda: self.lbl_manual.setText(
            f"已发起连接 {ip}:{port}，结果见顶部提示。"))
