# -*- coding: utf-8 -*-
"""设置页。"""

from PySide6.QtCore import Qt, QTimer
from adbtool.ui.confirm import ActionLogDialog, danger_confirm
from PySide6.QtWidgets import (
    QWidget, QLabel, QPushButton, QLineEdit, QSpinBox, QComboBox, QCheckBox, QVBoxLayout,
    QHBoxLayout, QPlainTextEdit, QFileDialog, QMessageBox, QScrollArea, QFrame, QFormLayout,
)

from ..core.adb import AdbClient
from ..core.constants import APP_VERSION
from adb_service import diagnose_adb_service, restart_adb_service
from ..ui.widgets import BasePage, Card, add_page_header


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
        self.reconnect_cb = QCheckBox("设备离线时每 30 秒心跳检测，并自动尝试重连一次")
        self.reconnect_cb.setChecked(bool(self.main.cfg["auto_reconnect"]))
        form.addRow("断线恢复", self.reconnect_cb)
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

        svc_row = QHBoxLayout()
        svc_row.setSpacing(8)
        self.btn_adb_diag = QPushButton("诊断 5037 端口")
        self.btn_adb_diag.setObjectName("SoftButton")
        self.btn_adb_diag.clicked.connect(self.diagnose_adb)
        svc_row.addWidget(self.btn_adb_diag)
        self.btn_adb_restart = QPushButton("重启 ADB 服务")
        self.btn_adb_restart.setObjectName("GhostButton")
        self.btn_adb_restart.setToolTip("执行 adb kill-server → start-server → devices")
        self.btn_adb_restart.clicked.connect(self.restart_adb)
        svc_row.addWidget(self.btn_adb_restart)
        svc_row.addStretch(1)
        env_card.add_layout(svc_row)
        self.adb_diag_view = QPlainTextEdit()
        self.adb_diag_view.setReadOnly(True)
        self.adb_diag_view.setMaximumHeight(96)
        self.adb_diag_view.setObjectName("LogBox")
        env_card.add(self.adb_diag_view)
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
        log_btn = QPushButton("操作记录")
        log_btn.setObjectName("GhostButton")
        log_btn.clicked.connect(self.show_action_log)
        reboot_row.addWidget(root_on)
        reboot_row.addWidget(root_off)
        reboot_row.addWidget(log_btn)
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
    def show_action_log(self):
        """查看已确认的高风险操作记录。"""
        ActionLogDialog(self).exec()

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
        if danger_confirm(self, "确认重启", f"将把设备重启到「{self.reboot_combo.currentText()}」模式，"
                "连接会中断。确定继续？",
                           tag="pages.settings", action="确认重启") != QMessageBox.Yes:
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
        if danger_confirm(self, "确认切换 Root 模式", f"将执行 adb {'root' if enable else 'unroot'}，"
                "adb 可能短暂断开，且仅部分设备支持。确定继续？",
                           tag="pages.settings", action="确认切换 Root 模式") != QMessageBox.Yes:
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
        cfg["auto_reconnect"] = self.reconnect_cb.isChecked()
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

    def diagnose_adb(self):
        """诊断本机 adb server 与 5037 端口占用（不结束任何第三方进程）。"""
        self.btn_adb_diag.setEnabled(False)
        self.adb_diag_view.setPlainText("正在诊断…")
        adb_path = self.adb_edit.text().strip() or AdbClient.locate()

        def job():
            return diagnose_adb_service(adb_path)

        def done(res):
            self.btn_adb_diag.setEnabled(True)
            self.adb_diag_view.setPlainText("\n".join(res["lines"]) + "\n\n" + res["hint"])
            self.main.banner.show_msg(res["hint"], "ok" if res["ok"] else "err", 6000)

        self.worker(job, on_done=done,
                    on_fail=lambda e: (self.btn_adb_diag.setEnabled(True),
                                       self.adb_diag_view.setPlainText(f"诊断失败：{e}")))

    def restart_adb(self):
        """二次确认后重启本机 adb server。"""
        if QMessageBox.question(
                self, "重启 ADB 服务",
                "将执行 adb kill-server → start-server，可能短暂中断当前连接。\n确认继续？",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        self.btn_adb_restart.setEnabled(False)
        self.adb_diag_view.setPlainText("正在重启 adb server…")
        adb_path = self.adb_edit.text().strip() or AdbClient.locate()

        def job():
            return restart_adb_service(adb_path)

        def done(res):
            self.btn_adb_restart.setEnabled(True)
            ok, text = res
            self.adb_diag_view.setPlainText(text)
            self.main.banner.show_msg("ADB 服务已重启" if ok else "ADB 服务重启失败",
                                      "ok" if ok else "err", 6000)
            self.diagnose_adb()

        self.worker(job, on_done=done,
                    on_fail=lambda e: (self.btn_adb_restart.setEnabled(True),
                                       self.adb_diag_view.setPlainText(f"重启失败：{e}")))
