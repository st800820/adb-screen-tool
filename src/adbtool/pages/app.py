# -*- coding: utf-8 -*-
"""应用管理页：安装/卸载/停用、应用详情与权限、广告清理。"""

from tool_log import log_action, log_warn
import json
import re
import datetime

from pathlib import Path
from PySide6.QtCore import (
    Qt, QTimer, Signal, QThreadPool,
)
from PySide6.QtGui import QColor
from adbtool.ui.confirm import danger_confirm
from PySide6.QtWidgets import (
    QApplication, QLabel, QPushButton, QLineEdit, QCheckBox, QVBoxLayout, QHBoxLayout,
    QTableWidget, QTableWidgetItem, QHeaderView, QTextEdit, QFileDialog, QMessageBox, QDialog,
)

from app_filter import matches_app_query, is_bulk_uninstall_allowed

from ..core.adb import AdbError, Worker, _keep
from ..core.appinfo import (
    UNINSTALL_SORT_KEY, UNINSTALL_STYLE, analyze_package, package_summary_rows,
    parse_package_dump,
)
from ..core import app_perms
from ..core.compat import apk_stem, label_from_apk
from ..core.paths import app_dir
from ..core.utils import diagnose_install_failure, explain_adb_error
from ..ui.widgets import (
    BasePage, Card, CollapsibleSection, EmptyState, SortableItem, add_page_header,
)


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


class AppDetailDialog(QDialog):
    """应用详情 / 权限：解析 `dumpsys package <pkg>` 展示版本、时间、签名与权限清单。

    纯只读：不修改设备状态。复制摘要 / 导出 TXT 的内容与界面表格一致；
    「打开系统应用信息」跳到设备自带的应用信息页（android.settings.APPLICATION_DETAILS_SETTINGS）。
    """

    def __init__(self, main, pkg: str, name: str = ""):
        super().__init__(main)
        self.main = main
        self.pkg = (pkg or "").strip()
        self.app_name = (name or "").strip() or self.pkg
        self.info = None
        self._raw = ""
        self._busy = False
        self._sdk = 0
        self._cache = {}
        self.setWindowTitle(f"应用详情 — {self.app_name}")
        self.resize(800, 640)

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(8)

        title = QLabel(self.app_name)
        title.setObjectName("DialogTitle")
        root.addWidget(title)
        sub = QLabel(self.pkg)
        sub.setObjectName("Hint")
        sub.setTextInteractionFlags(Qt.TextSelectableByMouse)
        root.addWidget(sub)

        # ---- 概要表：项目 / 值 ----
        self.summary = QTableWidget(0, 2)
        self.summary.setHorizontalHeaderLabels(["项目", "值"])
        sh = self.summary.horizontalHeader()
        sh.setHighlightSections(False)
        sh.setSectionResizeMode(0, QHeaderView.Fixed)
        sh.setSectionResizeMode(1, QHeaderView.Stretch)
        self.summary.setColumnWidth(0, 96)
        self.summary.verticalHeader().setVisible(False)
        self.summary.verticalHeader().setDefaultSectionSize(27)
        self.summary.setSelectionBehavior(QTableWidget.SelectRows)
        self.summary.setEditTriggers(QTableWidget.NoEditTriggers)
        self.summary.setShowGrid(False)
        self.summary.setMinimumHeight(150)
        self.summary.setMaximumHeight(240)
        root.addWidget(self.summary)

        # ---- 权限清单 ----
        self.lbl_perms = QLabel("权限清单：读取中…")
        self.lbl_perms.setObjectName("FieldLabel")
        root.addWidget(self.lbl_perms)

        self.perm_table = QTableWidget(0, 4)
        self.perm_table.setHorizontalHeaderLabels(["权限", "说明", "授予方式", "状态"])
        ph = self.perm_table.horizontalHeader()
        ph.setHighlightSections(False)
        ph.setSectionResizeMode(0, QHeaderView.Interactive)
        ph.setSectionResizeMode(1, QHeaderView.Stretch)
        ph.setSectionResizeMode(2, QHeaderView.Fixed)
        ph.setSectionResizeMode(3, QHeaderView.Fixed)
        self.perm_table.setColumnWidth(0, 330)
        self.perm_table.setColumnWidth(2, 72)
        self.perm_table.setColumnWidth(3, 72)
        self.perm_table.verticalHeader().setVisible(False)
        self.perm_table.verticalHeader().setDefaultSectionSize(25)
        self.perm_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.perm_table.setEditTriggers(QTableWidget.NoEditTriggers)
        root.addWidget(self.perm_table, 1)

        perm_row = QHBoxLayout()
        perm_row.setSpacing(6)
        for text, fn, kind in (("授予所选权限", lambda: self._change_permission(True), "SoftButton"),
                               ("撤销所选权限", lambda: self._change_permission(False), "SoftButton"),
                               ("仅清缓存", self._clear_cache, "SoftButton")):
            b = QPushButton(text)
            b.setObjectName(kind)
            b.clicked.connect(fn)
            perm_row.addWidget(b)
        perm_row.addStretch(1)
        root.addLayout(perm_row)

        self.status = QLabel("正在读取 dumpsys package …")
        self.status.setObjectName("Hint")
        self.status.setWordWrap(True)
        root.addWidget(self.status)

        row = QHBoxLayout()
        row.setSpacing(6)
        for text, fn, kind in (("刷新", self.load, "PrimaryButton"),
                               ("复制摘要", self.copy_summary, "SoftButton"),
                               ("导出 TXT", self.export_txt, "SoftButton"),
                               ("打开系统应用信息", self.open_system_info, "GhostButton"),
                               ("关闭", self.reject, "GhostButton")):
            b = QPushButton(text)
            b.setObjectName(kind)
            b.clicked.connect(fn)
            row.addWidget(b)
        row.addStretch(1)
        root.addLayout(row)
        self.load()

    # ---------- 后台读取 ----------
    def load(self):
        if self._busy:
            return
        self._busy = True
        self.status.setText("正在读取 dumpsys package …")
        adb, serial, pkg = self.main.adb, self.main.serial, self.pkg

        def job():
            text = adb.shell_on(serial, f"dumpsys package {pkg}", timeout=60)
            sdk = (adb.shell_on(serial, "getprop ro.build.version.sdk", timeout=10) or "").strip()
            cache = app_perms.read_cache_breakdown(adb, serial, pkg)
            return text, parse_package_dump(text, pkg), sdk, cache

        w = Worker(job)
        _keep(self.main, w)
        w.signals.done.connect(self._show)
        w.signals.fail.connect(self._fail)
        QThreadPool.globalInstance().start(w)

    def _fail(self, msg):
        self._busy = False
        self.status.setText(f"读取失败：{msg}")

    def _show(self, payload):
        self._busy = False
        text, info, sdk, cache = payload
        self._raw = text or ""
        self.info = info
        self._sdk = sdk
        self._cache = cache or {}
        if not info.get("found"):
            self.summary.setRowCount(0)
            self.perm_table.setRowCount(0)
            self.lbl_perms.setText("权限清单：—")
            self.status.setText(
                "未解析到包信息：设备未返回该应用的 dumpsys 数据（可能已卸载或包名不存在）。")
            return
        rows = list(package_summary_rows(info, self.pkg))
        rows.append(("缓存分项", app_perms.cache_summary(self._cache)))
        self.summary.setRowCount(len(rows))
        for i, (k, v) in enumerate(rows):
            self.summary.setItem(i, 0, QTableWidgetItem(k))
            self.summary.setItem(i, 1, QTableWidgetItem(str(v)))
        perms = info.get("permissions", [])
        granted = sum(1 for p in perms if p["granted"] is True)
        runtime = sum(1 for p in perms if p["kind"] == "runtime")
        self.lbl_perms.setText(
            f"权限清单：共 {len(perms)} 项，已授予 {granted} 项"
            + (f"（其中运行时权限 {runtime} 项）" if runtime else ""))
        self.perm_table.setRowCount(len(perms))
        for i, p in enumerate(perms):
            it_name = QTableWidgetItem(p["name"])
            it_name.setToolTip(p["name"])          # 列宽 330 会截断长权限名，悬停看全名
            it_label = QTableWidgetItem(p["label"] or "—")
            if p["label"]:
                it_label.setToolTip(p["label"])
            self.perm_table.setItem(i, 0, it_name)
            self.perm_table.setItem(i, 1, it_label)
            self.perm_table.setItem(i, 2, QTableWidgetItem(p["kind_text"]))
            state = "✓ 已授予" if p["granted"] is True else "未授予"
            it_state = QTableWidgetItem(state)
            it_state.setToolTip("设备已授予该权限" if p["granted"] is True
                                else "设备未授予（或仅在清单中声明）")
            self.perm_table.setItem(i, 3, it_state)
        self.status.setText(
            f"读取完成：dumpsys package 返回 {len(self._raw)} 字符；版本 "
            f"{info.get('version_name') or '—'}（{info.get('version_code') or '—'}）")

    # ---------- 导出 / 跳转 ----------
    def summary_text(self) -> str:
        info = self.info or {}
        lines = [f"# 应用详情 · {self.app_name}（{self.pkg}）",
                 f"生成时间：{datetime.datetime.now():%Y-%m-%d %H:%M:%S}", ""]
        if info.get("found"):
            for k, v in package_summary_rows(info, self.pkg):
                lines.append(f"- {k}：{v}")
            lines.append(f"- 缓存分项：{app_perms.cache_summary(self._cache)}")
            perms = info.get("permissions", [])
            lines.append("")
            lines.append(f"## 权限清单（{len(perms)} 项）")
            for p in perms:
                st = "已授予" if p["granted"] is True else "未授予"
                label = f"　{p['label']}" if p["label"] else ""
                lines.append(f"- [{st}] {p['name']}（{p['kind_text']}）{label}")
        else:
            lines.append("（未读取到包信息）")
        return "\n".join(lines) + "\n"

    def copy_summary(self):
        if not (self.info and self.info.get("found")):
            self.status.setText("尚未读取到包信息，无法复制。")
            return
        QApplication.clipboard().setText(self.summary_text())
        self.status.setText("摘要已复制到剪贴板。")

    def export_txt(self):
        if not (self.info and self.info.get("found")):
            self.status.setText("尚未读取到包信息，无法导出。")
            return
        default = Path(self.main.save_dir()) / (
            f"{self.pkg}_详情_{datetime.datetime.now():%Y%m%d_%H%M%S}.txt")
        path, _ = QFileDialog.getSaveFileName(
            self, "导出应用详情", str(default), "文本文件 (*.txt)")
        if not path:
            return
        try:
            Path(path).write_text(self.summary_text(), encoding="utf-8")
        except OSError as exc:
            self.status.setText(f"导出失败：{exc}")
            return
        self.status.setText(f"已导出：{path}")
        self.main.banner.show_msg(f"应用详情已导出：{Path(path).name}", "ok", 5000)

    def open_system_info(self):
        adb, serial = self.main.adb, self.main.serial
        # am start 失败时 rc 仍为 0、错误只进 stderr（如精简了设置的电视盒子
        # 报 "unable to resolve Intent"），必须合并 stdout+stderr 才能判成败
        rc, out, err = adb.run(
            ["-s", serial, "shell",
             "am start -a android.settings.APPLICATION_DETAILS_SETTINGS "
             f"-d package:{self.pkg}"], timeout=20)
        text = ((out or "") + "\n" + (err or "")).strip()
        low = text.lower()
        if "unable to resolve" in low or "does not exist" in low or "no activities found" in low:
            self.status.setText(
                "该设备系统未提供「应用信息」页面（部分电视盒子精简了系统设置），"
                "无法跳转；可复制摘要或导出 TXT 查看。")
        elif rc != 0 or "error" in low or "exception" in low:
            self.status.setText(f"设备未响应打开应用信息页：{text[:120]}")
        else:
            self.status.setText("已在设备上打开系统应用信息页。")

    # ---------- 权限授予 / 撤销与仅清缓存（v1.25） ----------
    def _selected_runtime_perm(self):
        row = self.perm_table.currentRow()
        perms = (self.info or {}).get("permissions", [])
        if not (0 <= row < len(perms)):
            return ""
        p = perms[row]
        return str(p.get("name", "")) if p.get("kind") == "runtime" else ""

    def _change_permission(self, grant):
        if self._busy:
            return
        perm = self._selected_runtime_perm()
        if not perm:
            self.status.setText("请先在权限表中选中一项「运行时权限」（其它权限由系统签名决定）。")
            return
        try:
            cmd = (app_perms.grant_permission_cmd(self.pkg, perm) if grant
                   else app_perms.revoke_permission_cmd(self.pkg, perm))
        except app_perms.AppPermError as exc:
            self.status.setText(str(exc))
            return
        word = "授予" if grant else "撤销"
        if not danger_confirm(
                self, f"确认{word}权限",
                f"即将对 {self.app_name}（{self.pkg}）{word}权限：\n{perm}\n\n确认继续？",
                confirm_text=f"确认{word}"):
            return
        adb, serial = self.main.adb, self.main.serial
        rc, out, err = adb.run(["-s", serial, "shell", cmd], timeout=20)
        text = ((out or "") + "\n" + (err or "")).strip()
        low = text.lower()
        if rc != 0 or "error" in low or "exception" in low or "not found" in low:
            self.status.setText(f"{word}权限失败：{' '.join(text.split())[:160] or f'返回码 {rc}'}")
            return
        log_action("app_perms", cmd, f"serial={serial}")
        self.status.setText(f"已{word}权限：{perm}")
        self.main.banner.show_msg(f"已{word}权限：{perm}", "ok", 4000)
        self.load()

    def _clear_cache(self):
        cmd = app_perms.clear_cache_cmd(self._sdk)
        if not cmd:
            self.status.setText(
                f"当前设备 SDK={self._sdk or '未知'}，不支持 pm clear --cache（需 Android 11+）；"
                "可在「打开系统应用信息」中手动清缓存。")
            return
        try:
            full = f"{cmd} {app_perms.validate_package(self.pkg)}"
        except app_perms.AppPermError as exc:
            self.status.setText(str(exc))
            return
        if not danger_confirm(
                self, "确认仅清缓存",
                f"即将清理 {self.app_name}（{self.pkg}）的应用缓存（保留登录态与用户数据）：\n"
                f"{full}\n\n确认继续？",
                confirm_text="确认清理"):
            return
        adb, serial = self.main.adb, self.main.serial
        rc, out, err = adb.run(["-s", serial, "shell", full], timeout=60)
        text = ((out or "") + "\n" + (err or "")).strip()
        low = text.lower()
        if rc != 0 or "error" in low or "exception" in low:
            self.status.setText(f"清理缓存失败：{' '.join(text.split())[:160] or f'返回码 {rc}'}")
            return
        log_action("app_perms.clear_cache", full, f"serial={serial}")
        self.status.setText(f"已清理缓存：{' '.join(text.split())[:120] or 'Success'}")
        self.main.banner.show_msg(f"已清理 {self.app_name} 缓存", "ok", 4000)
        self.load()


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
        for text, fn in (("应用详情", self.app_detail),
                         ("启动应用", self.launch_app), ("强制停止", self.stop_app),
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
                        remote = f"/data/local/tmp/{self.adb.safe_remote_name(Path(apk).name)}"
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
                        log_warn("pages.app", exc)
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
        if danger_confirm(self, "确认卸载并重试", f"将卸载 {pkg} 并重新安装：\n{Path(apk).name}\n\n"
                "卸载会删除该应用的本地数据，且不可恢复。确定继续？",
                           tag="pages.app", action="确认卸载并重试") != QMessageBox.Yes:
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
            adb.shell(f"mkdir -p {remote_dir}")
            remote_apk = f"{remote_dir}/{adb.safe_remote_name(Path(apk).name)}"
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
        except Exception as exc:
            log_warn("pages.app", exc)
            return app_dir() / "app_labels.json"

    def _load_label_cache(self):
        try:
            raw = json.loads(self._cache_path().read_text(encoding="utf-8"))
            return raw if isinstance(raw, dict) else {}
        except Exception as exc:
            log_warn("pages.app", exc)
            return {}

    def _save_label_cache(self):
        try:
            self._cache_path().write_text(
                json.dumps(self._labels, ensure_ascii=False), encoding="utf-8")
        except Exception as exc:
            log_warn("pages.app", exc)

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
        except Exception as exc:
            log_warn("pages.app", exc)
        names = set()
        try:
            for line in self.adb.shell("ps").splitlines()[1:]:
                parts = line.split()
                if len(parts) >= 2:
                    names.add(parts[-1])
        except Exception as exc:
            log_warn("pages.app", exc)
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
                except Exception as exc:
                    log_warn("pages.app", exc)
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
        answer = danger_confirm(self, "确认清除应用数据", f"将清除 {pkg} 的全部本地数据，包括登录状态、设置和离线内容。\n\n"
            "此操作无法撤销，确定继续吗？",
                           tag="pages.app", action="确认清除应用数据")
        if not answer:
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
        answer = danger_confirm(self, "确认批量卸载", f"将卸载 {len(eligible)} 个应用：\n\n{preview}{note}\n\n继续吗？",
                           tag="pages.app", action="确认批量卸载")
        if not answer:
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

    def app_detail(self):
        """打开应用详情 / 权限对话框（dumpsys package 解析）。"""
        pkg = self.selected_pkg()
        if not pkg or not self.require_device():
            return
        name = ""
        for r in range(self.pkg_table.rowCount()):
            it = self.pkg_table.item(r, 1)
            if it and it.text().strip() == pkg:
                n_it = self.pkg_table.item(r, 2)
                name = n_it.text().strip() if n_it else ""
                break
        AppDetailDialog(self.main, pkg, name).exec()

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
        paths = [line.strip() for line in out.splitlines() if line.strip().startswith("package:")]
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
        if mode == "uninstall" and danger_confirm(self, "确认卸载", f"将对 {len(pkgs)} 个包执行 pm uninstall --user 0（可通过「恢复」还原）。"
                "确定继续？",
                           tag="pages.app", action="确认卸载") != QMessageBox.Yes:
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
