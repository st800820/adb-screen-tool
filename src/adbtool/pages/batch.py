# -*- coding: utf-8 -*-
"""批量运维对话框（v1.19）：多台在线设备并行截屏 / 安装 APK / 推送文件 / 采集日志。

调度方式与「多设备并行监控」一致：每台设备一个 Worker 线程（QThreadPool），
底层调用 batch_ops.run_one（只用 `adb -s serial ...`，不碰全局 serial）。
"""

import os
import time

from PySide6.QtCore import Qt, QThreadPool
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFileDialog, QHBoxLayout, QHeaderView,
    QLabel, QLineEdit, QMessageBox, QPushButton, QSpinBox, QTableWidget,
    QTableWidgetItem, QVBoxLayout, QWidget,
)

from ..ui.confirm import danger_confirm
from ..core.adb import Worker
from ..core.paths import app_dir
import batch_ops


class BatchOpsDialog(QDialog):
    """批量运维：勾选设备 → 选操作 → 并行执行 → 每台设备一行结果。"""

    COL_CHECK, COL_DEV, COL_MODEL, COL_STATE = 0, 1, 2, 3

    def __init__(self, main, parent=None):
        super().__init__(parent or main)
        self.main = main
        self.adb = main.adb
        self._workers = []
        self._models = {}
        self._results = {}      # serial -> {"state", "detail", "elapsed"}
        self._running = 0
        self._t0 = 0.0
        self._batch_total = 0
        self._ok = 0
        self._fail = 0
        self._rows = {}
        self.setWindowTitle("批量运维（多设备并行）")
        self.resize(920, 640)

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)

        head = QHBoxLayout()
        title = QLabel("批量运维")
        title.setObjectName("DialogTitle")
        head.addWidget(title)
        self.lbl_hint = QLabel("勾选要操作的设备（默认全选在线设备），每台设备独立线程并行执行")
        self.lbl_hint.setObjectName("Hint")
        head.addWidget(self.lbl_hint)
        head.addStretch(1)
        self.btn_all = QPushButton("全选")
        self.btn_all.setObjectName("GhostButton")
        self.btn_all.clicked.connect(lambda: self._check_all(True))
        self.btn_none = QPushButton("全不选")
        self.btn_none.setObjectName("GhostButton")
        self.btn_none.clicked.connect(lambda: self._check_all(False))
        self.btn_reload = QPushButton("刷新设备")
        self.btn_reload.setObjectName("GhostButton")
        self.btn_reload.clicked.connect(self.reload_devices)
        for b in (self.btn_all, self.btn_none, self.btn_reload):
            head.addWidget(b)
        root.addLayout(head)

        # ---- 设备表 ----
        self.dev_table = QTableWidget(0, 4)
        self.dev_table.setHorizontalHeaderLabels(["", "设备（serial）", "型号", "状态"])
        hh = self.dev_table.horizontalHeader()
        hh.setHighlightSections(False)
        hh.setSectionResizeMode(self.COL_CHECK, QHeaderView.Fixed)
        hh.setSectionResizeMode(self.COL_DEV, QHeaderView.Stretch)
        hh.setSectionResizeMode(self.COL_MODEL, QHeaderView.Stretch)
        hh.setSectionResizeMode(self.COL_STATE, QHeaderView.Fixed)
        self.dev_table.setColumnWidth(self.COL_CHECK, 36)
        self.dev_table.setColumnWidth(self.COL_STATE, 92)
        self.dev_table.verticalHeader().setVisible(False)
        self.dev_table.verticalHeader().setDefaultSectionSize(30)
        self.dev_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.dev_table.setSelectionMode(QTableWidget.NoSelection)
        self.dev_table.setMinimumHeight(120)
        self.dev_table.setMaximumHeight(190)
        root.addWidget(self.dev_table)

        # ---- 操作配置 ----
        op_row = QHBoxLayout()
        op_row.setSpacing(8)
        lab = QLabel("操作")
        lab.setObjectName("FieldLabel")
        op_row.addWidget(lab)
        self.cmb_op = QComboBox()
        self.cmb_op.setMinimumWidth(150)
        for key, label, _desc in batch_ops.OPS:
            self.cmb_op.addItem(label, key)
        self.cmb_op.currentIndexChanged.connect(self._on_op_changed)
        op_row.addWidget(self.cmb_op)
        op_row.addSpacing(8)
        self.lbl_desc = QLabel("")
        self.lbl_desc.setObjectName("Hint")
        op_row.addWidget(self.lbl_desc, 1)
        root.addLayout(op_row)

        out_row = QHBoxLayout()
        out_row.setSpacing(8)
        self.lbl_out = QLabel("输出目录")
        self.lbl_out.setObjectName("FieldLabel")
        out_row.addWidget(self.lbl_out)
        self.out_edit = QLineEdit(str(main.save_dir()))
        self.out_edit.setObjectName("FieldInput")
        out_row.addWidget(self.out_edit, 1)
        self.btn_out = QPushButton("浏览…")
        self.btn_out.setObjectName("SoftButton")
        self.btn_out.clicked.connect(self._choose_out_dir)
        out_row.addWidget(self.btn_out)
        root.addLayout(out_row)

        self.file_row_host = QWidget()
        file_row = QHBoxLayout(self.file_row_host)
        file_row.setContentsMargins(0, 0, 0, 0)
        file_row.setSpacing(8)
        self.lbl_file = QLabel("APK 文件")
        self.lbl_file.setObjectName("FieldLabel")
        file_row.addWidget(self.lbl_file)
        self.file_edit = QLineEdit("")
        self.file_edit.setObjectName("FieldInput")
        self.file_edit.setPlaceholderText("选择要安装到所有设备的 APK 文件")
        self.file_edit.setReadOnly(True)
        file_row.addWidget(self.file_edit, 1)
        self.btn_file = QPushButton("选择文件…")
        self.btn_file.setObjectName("SoftButton")
        self.btn_file.clicked.connect(self._choose_file)
        file_row.addWidget(self.btn_file)
        root.addWidget(self.file_row_host)

        self.push_row_host = QWidget()
        push_row = QHBoxLayout(self.push_row_host)
        push_row.setContentsMargins(0, 0, 0, 0)
        push_row.setSpacing(8)
        self.lbl_remote = QLabel("设备端目录")
        self.lbl_remote.setObjectName("FieldLabel")
        push_row.addWidget(self.lbl_remote)
        self.remote_edit = QLineEdit("/sdcard/Download")
        self.remote_edit.setObjectName("FieldInput")
        push_row.addWidget(self.remote_edit, 1)
        root.addWidget(self.push_row_host)

        self.log_row_host = QWidget()
        log_row = QHBoxLayout(self.log_row_host)
        log_row.setContentsMargins(0, 0, 0, 0)
        log_row.setSpacing(8)
        self.lbl_seconds = QLabel("每台抓取")
        self.lbl_seconds.setObjectName("FieldLabel")
        log_row.addWidget(self.lbl_seconds)
        self.spin_seconds = QSpinBox()
        self.spin_seconds.setRange(1, 30)
        self.spin_seconds.setValue(5)
        self.spin_seconds.setSuffix(" 秒")
        self.spin_seconds.setFixedWidth(96)
        log_row.addWidget(self.spin_seconds)
        log_row.addWidget(self._hint("流式读取后自动停止（logcat -d 在老设备上会挂住）"), 1)
        root.addWidget(self.log_row_host)

        self.uninstall_row_host = QWidget()
        urow = QHBoxLayout(self.uninstall_row_host)
        urow.setContentsMargins(0, 0, 0, 0)
        urow.setSpacing(8)
        urow.addWidget(QLabel("包名"))
        self.pkg_edit = QLineEdit()
        self.pkg_edit.setObjectName("FieldInput")
        self.pkg_edit.setPlaceholderText("例如 com.example.app（系统核心组件禁止卸载）")
        urow.addWidget(self.pkg_edit, 1)
        self.chk_keep_data = QCheckBox("保留数据 (-k)")
        urow.addWidget(self.chk_keep_data)
        root.addWidget(self.uninstall_row_host)

        self.shell_row_host = QWidget()
        shrow = QHBoxLayout(self.shell_row_host)
        shrow.setContentsMargins(0, 0, 0, 0)
        shrow.setSpacing(8)
        shrow.addWidget(QLabel("Shell 命令"))
        self.shell_edit = QLineEdit()
        self.shell_edit.setObjectName("FieldInput")
        self.shell_edit.setPlaceholderText("例如 getprop ro.build.version.release（禁止 su / reboot / dd of= 等高危命令）")
        shrow.addWidget(self.shell_edit, 1)
        root.addWidget(self.shell_row_host)

        run_row = QHBoxLayout()
        run_row.setSpacing(8)
        self.btn_run = QPushButton("开始执行")
        self.btn_run.setObjectName("PrimaryButton")
        self.btn_run.setMinimumWidth(120)
        self.btn_run.clicked.connect(self.start_batch)
        run_row.addWidget(self.btn_run)
        self.lbl_status = QLabel("就绪")
        self.lbl_status.setObjectName("Hint")
        self.lbl_status.setWordWrap(True)
        run_row.addWidget(self.lbl_status, 1)
        root.addLayout(run_row)

        # ---- 结果表 ----
        self.result_table = QTableWidget(0, 4)
        self.result_table.setHorizontalHeaderLabels(["设备", "状态", "结果 / 说明", "耗时"])
        rh = self.result_table.horizontalHeader()
        rh.setHighlightSections(False)
        rh.setSectionResizeMode(0, QHeaderView.Fixed)
        rh.setSectionResizeMode(1, QHeaderView.Fixed)
        rh.setSectionResizeMode(2, QHeaderView.Stretch)
        rh.setSectionResizeMode(3, QHeaderView.Fixed)
        self.result_table.setColumnWidth(0, 190)
        self.result_table.setColumnWidth(1, 72)
        self.result_table.setColumnWidth(3, 72)
        self.result_table.verticalHeader().setVisible(False)
        self.result_table.verticalHeader().setDefaultSectionSize(28)
        self.result_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.result_table.setSelectionBehavior(QTableWidget.SelectRows)
        root.addWidget(self.result_table, 1)

        self._on_op_changed()
        self.reload_devices()

    @staticmethod
    def _hint(text):
        lab = QLabel(text)
        lab.setObjectName("Hint")
        lab.setWordWrap(True)
        return lab

    # ---------- 设备列表 ----------
    def reload_devices(self):
        self.lbl_hint.setText("正在读取在线设备…")

        def job():
            devs = self.adb.devices()
            online = [s for s, st in devs if st == "device"]
            models = {s: batch_ops.device_model(self.adb, s) for s in online}
            return devs, models

        def done(res):
            devs, models = res
            self._models.update(models)
            self._fill_devices(devs)

        def fail(err):
            self.lbl_hint.setText(f"读取设备失败：{err}")

        self._start_worker(job, done, fail)

    def _fill_devices(self, devs):
        self.dev_table.setRowCount(len(devs))
        online = 0
        for i, (serial, state) in enumerate(devs):
            it0 = QTableWidgetItem("")
            is_on = state == "device"
            online += 1 if is_on else 0
            if is_on:
                it0.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled)
                it0.setCheckState(Qt.Checked)
            else:
                it0.setFlags(Qt.ItemIsEnabled)
            self.dev_table.setItem(i, self.COL_CHECK, it0)
            self.dev_table.setItem(i, self.COL_DEV, QTableWidgetItem(serial))
            self.dev_table.setItem(i, self.COL_MODEL, QTableWidgetItem(self._models.get(serial, "")))
            self.dev_table.setItem(i, self.COL_STATE, QTableWidgetItem(
                "在线" if is_on else ("离线" if state == "offline" else state)))
        self.lbl_hint.setText(
            f"共 {len(devs)} 台 ADB 设备，其中 {online} 台在线可执行批量操作"
            if devs else "未发现在线设备：请先连接设备（USB 或无线）。")

    def _check_all(self, on):
        for i in range(self.dev_table.rowCount()):
            it = self.dev_table.item(i, self.COL_CHECK)
            if it is not None and (it.flags() & Qt.ItemIsUserCheckable):
                it.setCheckState(Qt.Checked if on else Qt.Unchecked)

    def selected_devices(self):
        out = []
        for i in range(self.dev_table.rowCount()):
            it = self.dev_table.item(i, self.COL_CHECK)
            if it is not None and (it.flags() & Qt.ItemIsUserCheckable) \
                    and it.checkState() == Qt.Checked:
                out.append(self.dev_table.item(i, self.COL_DEV).text().strip())
        return out

    # ---------- 操作参数 ----------
    def _op(self):
        return self.cmb_op.currentData() or "screenshot"

    def _on_op_changed(self, *_):
        op = self._op()
        desc = {k: d for k, _l, d in batch_ops.OPS}.get(op, "")
        self.lbl_desc.setText(desc)
        self.out_edit.setEnabled(op in ("screenshot", "logcat"))
        self.btn_out.setEnabled(op in ("screenshot", "logcat"))
        self.lbl_out.setText("输出目录" if op in ("screenshot", "logcat") else "输出目录（本操作不使用）")
        self.file_row_host.setVisible(op in ("install", "push"))
        self.push_row_host.setVisible(op == "push")
        self.log_row_host.setVisible(op == "logcat")
        self.uninstall_row_host.setVisible(op == "uninstall")
        self.shell_row_host.setVisible(op == "shell")
        if op == "install":
            self.lbl_file.setText("APK 文件")
            self.file_edit.setPlaceholderText("选择要安装到所有设备的 APK 文件")
            self.btn_file.setText("选择 APK…")
        elif op == "push":
            self.lbl_file.setText("本地文件")
            self.file_edit.setPlaceholderText("选择要推送到所有设备的本地文件")
            self.btn_file.setText("选择文件…")

    def _choose_out_dir(self):
        d = QFileDialog.getExistingDirectory(self, "选择批量输出目录", self.out_edit.text() or str(self.main.save_dir()))
        if d:
            self.out_edit.setText(d)

    def _choose_file(self):
        op = self._op()
        if op == "install":
            p, _ = QFileDialog.getOpenFileName(self, "选择 APK 文件", str(app_dir()), "APK 文件 (*.apk)")
        else:
            p, _ = QFileDialog.getOpenFileName(self, "选择本地文件", str(app_dir()), "所有文件 (*.*)")
        if p:
            self.file_edit.setText(p)

    # ---------- 执行 ----------
    def _set_result(self, row, state, detail="", elapsed=None):
        colors = {"等待": "#64748B", "进行中": "#2563EB", "成功": "#15803D", "失败": "#B91C1C"}
        it_state = QTableWidgetItem(state)
        it_state.setTextAlignment(Qt.AlignCenter)
        it_state.setForeground(QColor(colors.get(state, "#0F172A")))
        self.result_table.setItem(row, 1, it_state)
        it_detail = QTableWidgetItem(detail)
        it_detail.setToolTip(detail)
        self.result_table.setItem(row, 2, it_detail)
        it_el = QTableWidgetItem("—" if elapsed is None else f"{elapsed:.1f}s")
        it_el.setTextAlignment(Qt.AlignCenter)
        self.result_table.setItem(row, 3, it_el)

    def start_batch(self):
        if self._running:
            return
        serials = self.selected_devices()
        if not serials:
            QMessageBox.information(self, "提示", "请先勾选至少一台在线设备。")
            return
        op = self._op()
        out_dir = self.out_edit.text().strip()
        params = {"out_dir": out_dir, "stamp": time.strftime("%Y%m%d_%H%M%S")}
        if op in ("install", "push"):
            local = self.file_edit.text().strip()
            if not local or not os.path.isfile(local):
                QMessageBox.information(self, "提示", "请先选择要使用的本地文件。")
                return
            params["apk" if op == "install" else "local"] = local
        if op == "push":
            remote_dir = self.remote_edit.text().strip() or "/sdcard/Download"
            if not remote_dir.startswith("/"):
                QMessageBox.information(self, "提示", "设备端目录必须是绝对路径，例如 /sdcard/Download。")
                return
            params["remote_dir"] = remote_dir
        if op == "logcat":
            params["seconds"] = int(self.spin_seconds.value())
        if op == "uninstall":
            pkg = self.pkg_edit.text().strip()
            if not batch_ops.PKG_RE.match(pkg):
                QMessageBox.information(self, "提示", "请输入合法包名，例如 com.example.app。")
                return
            if batch_ops.is_core_package(pkg):
                QMessageBox.warning(self, "禁止操作", "系统核心组件不允许批量卸载。")
                return
            params["pkg"] = pkg
            params["keep_data"] = self.chk_keep_data.isChecked()
            if not danger_confirm(
                    self, "确认批量卸载",
                    f"即将对已勾选的 {len(serials)} 台设备卸载 {pkg}"
                    + ("（保留数据 -k）" if params["keep_data"] else "（含应用数据）")
                    + "。此操作不可逆，确认继续？",
                    confirm_text="确认批量卸载"):
                return
        if op == "shell":
            try:
                cmd = batch_ops.validate_shell_command(self.shell_edit.text())
            except RuntimeError as exc:
                QMessageBox.warning(self, "命令不合法", str(exc))
                return
            params["command"] = cmd
            if not danger_confirm(
                    self, "确认批量 Shell",
                    f"即将对已勾选的 {len(serials)} 台设备执行：\n{cmd}\n\n确认继续？",
                    confirm_text="确认执行"):
                return
        if op in ("screenshot", "logcat") and not out_dir:
            QMessageBox.information(self, "提示", "请先选择输出目录。")
            return

        self.result_table.setRowCount(len(serials))
        self._rows = {}
        for i, serial in enumerate(serials):
            self.result_table.setItem(i, 0, QTableWidgetItem(serial))
            self._set_result(i, "等待")
            self._rows[serial] = i
        self._running = len(serials)
        self._batch_total = len(serials)
        self._t0 = time.time()
        self._ok = 0
        self._fail = 0
        self.btn_run.setEnabled(False)
        self.lbl_status.setText(f"正在对 {len(serials)} 台设备并行执行「{self.cmb_op.currentText()}」…")

        for serial in serials:
            self._set_result(self._rows[serial], "进行中")
            adb = self.adb

            def job(s=serial):
                return batch_ops.run_one(adb, s, op, params)

            t_start = time.time()

            def done(res, s=serial, t0=t_start):
                self._on_done(s, res, time.time() - t0)

            def fail(err, s=serial, t0=t_start):
                self._on_fail(s, err, time.time() - t0)

            self._start_worker(job, done, fail)

    def _on_done(self, serial, res, elapsed):
        self._ok = getattr(self, "_ok", 0) + 1
        row = self._rows.get(serial)
        if row is not None:
            self._set_result(row, "成功", str(res), elapsed)
        self._tick_running()

    def _on_fail(self, serial, err, elapsed):
        self._fail = getattr(self, "_fail", 0) + 1
        row = self._rows.get(serial)
        if row is not None:
            self._set_result(row, "失败", str(err), elapsed)
        self._tick_running()

    def _tick_running(self):
        self._running -= 1
        if self._running > 0:
            self.lbl_status.setText(
                f"进行中：已完成 {self._ok + self._fail}/{self._batch_total} 台"
                f"（成功 {self._ok} · 失败 {self._fail}）…")
            return
        self._running = 0
        self.btn_run.setEnabled(True)
        dt = time.time() - self._t0
        self.lbl_status.setText(
            f"批量完成：成功 {self._ok} 台 · 失败 {self._fail} 台 · 总耗时 {dt:.1f} 秒"
            + (f" · 输出目录 {self.out_edit.text().strip()}" if self._op() in ("screenshot", "logcat") else ""))

    # ---------- 线程 ----------
    def _start_worker(self, job, on_done=None, on_fail=None):
        w = Worker(job)
        self._workers.append(w)
        if on_done:
            w.signals.done.connect(on_done)
        if on_fail:
            w.signals.fail.connect(on_fail)
        w.signals.done.connect(lambda *_, _w=w: self._drop_worker(_w))
        w.signals.fail.connect(lambda *_, _w=w: self._drop_worker(_w))
        QThreadPool.globalInstance().start(w)

    def _drop_worker(self, w):
        try:
            self._workers.remove(w)
        except ValueError:
            pass
