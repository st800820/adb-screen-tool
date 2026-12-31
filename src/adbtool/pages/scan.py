# -*- coding: utf-8 -*-
"""局域网扫描页。"""

from tool_log import log_warn
import datetime
import socket

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QWidget, QLabel, QPushButton, QSpinBox, QDoubleSpinBox, QComboBox, QHBoxLayout,
    QTableWidget, QTableWidgetItem, QHeaderView, QMessageBox, QProgressBar,
)

from ..core.constants import DEFAULT_IP_PREFIX
from ..core.probe import DeviceProbe
from ..core.utils import explain_adb_error
from ..ui.widgets import BasePage, SegmentPrefixInput, add_page_header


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

        # ---- 增强控制条：网卡 / 超时 / 并发 / 扫描历史 ----
        opt = QHBoxLayout()
        opt.setSpacing(8)
        opt.addWidget(self._label("本机网卡"))
        self.nic_combo = QComboBox()
        self.nic_combo.setObjectName("FieldInput")
        self._fill_nics()
        self.nic_combo.currentIndexChanged.connect(self._on_nic_changed)
        opt.addWidget(self.nic_combo, 1)

        opt.addWidget(self._label("超时(s)"))
        self.timeout_spin = QDoubleSpinBox()
        self.timeout_spin.setRange(0.1, 3.0)
        self.timeout_spin.setSingleStep(0.1)
        self.timeout_spin.setDecimals(1)
        self.timeout_spin.setValue(float(self.main.cfg["scan_timeout"]))
        self.timeout_spin.setFixedWidth(70)
        self.timeout_spin.setObjectName("FieldInput")
        opt.addWidget(self.timeout_spin)

        opt.addWidget(self._label("并发"))
        self.workers_spin = QSpinBox()
        self.workers_spin.setRange(8, 256)
        self.workers_spin.setSingleStep(8)
        self.workers_spin.setValue(int(self.main.cfg["scan_workers"]))
        self.workers_spin.setFixedWidth(70)
        self.workers_spin.setObjectName("FieldInput")
        opt.addWidget(self.workers_spin)

        opt.addWidget(self._label("扫描历史"))
        self.history_combo = QComboBox()
        self.history_combo.setObjectName("FieldInput")
        self.history_combo.setMinimumWidth(160)
        self.history_combo.currentIndexChanged.connect(self._on_history_selected)
        opt.addWidget(self.history_combo, 1)
        self._fill_history()
        root.addLayout(opt)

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

    @staticmethod
    def _label(text):
        lab = QLabel(text)
        lab.setObjectName("FieldLabel")
        return lab

    @staticmethod
    def _local_interfaces():
        """枚举本机 IPv4 地址（含默认路由网卡），返回去重后的 (显示名, 三段前缀)。"""
        found = []

        def add(ip):
            parts = ip.split(".")
            if len(parts) != 4 or parts[0] == "127" or parts[0] == "0":
                return
            prefix = ".".join(parts[:3])
            if prefix not in [p for _, p in found]:
                found.append((ip, prefix))

        # 默认出网网卡（UDP connect 不实际发包，仅由系统选路）
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect(("8.8.8.8", 53))
            add(s.getsockname()[0])
        except Exception as exc:  # noqa: BLE001
            log_warn("pages.scan", exc)
        finally:
            try:
                s.close()
            except Exception as exc:  # noqa: BLE001
                log_warn("pages.scan", exc)
        try:
            for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
                add(info[4][0])
        except Exception as exc:  # noqa: BLE001
            log_warn("pages.scan", exc)
        return found

    def _fill_nics(self):
        self.nic_combo.blockSignals(True)
        self.nic_combo.clear()
        self.nic_combo.addItem("不自动切换（按当前输入）", "")
        for ip, prefix in self._local_interfaces():
            self.nic_combo.addItem(f"{ip} → {prefix}.x", prefix)
        self.nic_combo.blockSignals(False)

    def _on_nic_changed(self, idx):
        if idx <= 0:
            return
        prefix = self.nic_combo.itemData(idx)
        if prefix:
            self.prefix_edit.set_value(prefix)
            self.status_lbl.setText(f"已按网卡填入网段前缀 {prefix}.x，可继续修改第三段。")

    def _fill_history(self):
        items = self.main.cfg["scan_history"] or []
        self.history_combo.blockSignals(True)
        self.history_combo.clear()
        self.history_combo.addItem("（无历史）", "")
        for h in items[:8]:
            label = f"{h['prefix']}.x :{h['port']} · {h['hits']} 台 · {h['time']}"
            self.history_combo.addItem(label, f"{h['prefix']}|{h['port']}")
        self.history_combo.blockSignals(False)

    def _on_history_selected(self, idx):
        if idx <= 0:
            return
        val = self.history_combo.itemData(idx) or ""
        prefix, _, port = val.partition("|")
        if prefix:
            self.prefix_edit.set_value(prefix)
        if port.isdigit():
            self.port_spin.setValue(int(port))
        self.status_lbl.setText(f"已回填扫描历史 {prefix}.x :{port}，点「开始扫描」执行。")

    def _record_history(self, prefix, port, hits):
        items = list(self.main.cfg["scan_history"] or [])
        entry = {"prefix": prefix, "port": int(port), "hits": int(hits),
                 "time": datetime.datetime.now().strftime("%m-%d %H:%M")}
        items = [x for x in items
                 if not (x.get("prefix") == prefix and x.get("port") == int(port))]
        items.insert(0, entry)
        self.main.cfg["scan_history"] = items[:8]
        try:
            self.main.cfg.save()
        except Exception as exc:  # noqa: BLE001
            log_warn("pages.scan", exc)
        self._fill_history()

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

        timeout = float(self.timeout_spin.value())
        workers = int(self.workers_spin.value())
        self.main.cfg["scan_timeout"] = timeout
        self.main.cfg["scan_workers"] = workers

        def job():
            from concurrent.futures import ThreadPoolExecutor
            hosts = [f"{prefix}.{i}" for i in range(1, 255)]

            def probe(host):
                if not self._running:
                    return None
                s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                s.settimeout(timeout)
                try:
                    s.connect((host, port))
                    return host
                except Exception as exc:
                    log_warn("pages.scan", exc)
                    return None
                finally:
                    s.close()

            with ThreadPoolExecutor(max_workers=workers) as pool:
                hits = [h for h in pool.map(probe, hosts) if h]
            return hits

        def done(hits):
            self._running = False
            self.btn_scan.setEnabled(True)
            self.btn_stop.setEnabled(False)
            self.progress.setVisible(False)
            if not hits:
                self._record_history(prefix, port, 0)
                self.status_lbl.setText(f"扫描完成：{prefix}.0/24 未发现开放的 {port} 端口。")
                self.main.banner.show_msg(
                    f"扫描 {prefix}.0/24 未发现开放的 {port} 端口", "err", 8000)
                return
            self._record_history(prefix, port, len(hits))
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
                except Exception as exc:
                    log_warn("pages.scan", exc)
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
        except Exception as exc:
            log_warn("pages.scan", exc)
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
        except Exception as exc:
            log_warn("pages.scan", exc)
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
