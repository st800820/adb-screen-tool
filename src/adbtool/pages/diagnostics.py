# -*- coding: utf-8 -*-
"""诊断采集页：实时日志、终端、快照、报告。"""

from tool_log import log_warn
import os
import json
import re
import time
import shutil
import subprocess
import zipfile
import datetime

from pathlib import Path
from PySide6.QtCore import Qt, QTimer, Signal
from adbtool.ui.confirm import danger_confirm
from PySide6.QtWidgets import (
    QWidget, QLabel, QPushButton, QLineEdit, QComboBox, QCheckBox, QVBoxLayout, QHBoxLayout,
    QListWidget, QListWidgetItem, QPlainTextEdit, QFileDialog, QMessageBox, QTabWidget,
    QInputDialog,
)

from ..core.adb import AdbClient
from ..core.compat import apk_stem
from ..core.constants import APP_NAME, APP_VERSION
from ..core.emmc import list_partitions, read_emmc_health, _is_root, _root_cmd, _root_sh
from ..core.paths import app_dir, app_subdir
from ..core.utils import human_size, sanitize_filename, _logcat_line_ts
from ..ui.widgets import BasePage, Card, add_page_header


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
        self._init_state()
        root = add_page_header(self, "诊断采集", "Diagnostics")
        self._build_header_actions()
        self._build_top_bar(root)
        self._build_tabs(root)
        self._init_timers()

    def _init_state(self):
        """初始化采集进程与会话状态。"""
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
    def _build_header_actions(self):
        """构建页头操作按钮。"""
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
    def _build_top_bar(self, root):
        """构建顶部采集控制条与状态提示。"""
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
    def _build_tabs(self, root):
        """构建 6 个诊断 Tab。"""
        # ---- 主 Tab：实时日志 / 终端 / 会话与报告 / 应用调试 / 网络抓包 / 存储与固件 ----
        self.log_tabs = QTabWidget()
        self.log_tabs.setObjectName("FlatTabs")
        self.log_tabs.setDocumentMode(True)
        self.log_tabs.tabBar().setDrawBase(False)
        root.addWidget(self.log_tabs, 1)
        self._build_log_tab()
        self._build_term_tab()
        self._build_session_tab()
        self._build_debug_tab()
        self._build_capture_tab()
        self._build_emmc_tab()

    @staticmethod
    def _tab():
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 8, 0, 0)
        lay.setSpacing(8)
        return w, lay

    def _build_log_tab(self):
        """构建「实时日志」Tab。"""
        # 1) 实时日志
        t_log, log_lay = self._tab()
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


    def _build_term_tab(self):
        """构建「终端」Tab。"""
        # 2) 终端
        t_term, term_lay = self._tab()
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


    def _build_session_tab(self):
        """构建「会话与报告」Tab。"""
        # 3) 会话与报告（会话信息 + 历史会话 并排）
        t_sess, sess_lay = self._tab()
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


    def _build_debug_tab(self):
        """构建「应用调试」Tab。"""
        # 4) 应用调试
        t_dbg, dbg_lay = self._tab()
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


    def _build_capture_tab(self):
        """构建「网络抓包」Tab。"""
        # 5) 网络抓包
        t_cap, cap_lay = self._tab()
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


    def _build_emmc_tab(self):
        """构建「存储与固件」Tab。"""
        # 6) 存储健康 / 固件备份（对标开心电视助手，需 root）
        t_emmc, emmc_lay = self._tab()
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

    def _init_timers(self):
        """初始化 1 秒刷新定时器并加载历史与应用列表。"""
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
        except Exception as exc:
            log_warn("pages.diagnostics", exc)
        try:
            out = self.adb.shell("getprop ro.product.model", timeout=6).strip()
            if out:
                self._model_cache = out
                return out
        except Exception as exc:
            log_warn("pages.diagnostics", exc)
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
        except Exception as exc:
            log_warn("pages.diagnostics", exc)
            return
        for d in dirs[:20]:
            try:
                files = [f for f in d.iterdir() if f.is_file()]
                n = len(files)
                size = sum(f.stat().st_size for f in files)
            except Exception as exc:
                log_warn("pages.diagnostics", exc)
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
            except Exception as exc:
                log_warn("pages.diagnostics", exc)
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
                    except Exception as exc:
                        log_warn("pages.diagnostics", exc)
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
            except Exception as exc:
                log_warn("pages.diagnostics", exc)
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
            except Exception as exc:
                log_warn("pages.diagnostics", exc)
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
            except Exception as exc:
                log_warn("pages.diagnostics", exc)
                try:
                    self.proc.kill()
                except Exception as exc:
                    log_warn("pages.diagnostics", exc)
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
        except Exception as exc:
            log_warn("pages.diagnostics", exc)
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
        except Exception as exc:
            log_warn("pages.diagnostics", exc)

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
                    log_warn("pages.diagnostics", exc)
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
            except Exception as exc:
                log_warn("pages.diagnostics", exc)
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
                line for line in raw.splitlines()
                if pkg in line or (pid and f"({pid})" in line) or (pid and f" {pid} " in line))
            files["logcat.txt"] = log or "（本次抓取窗口内该应用无日志输出）"
            crash = adb.logcat_snapshot(1.5, extra=["-b", "crash"])
            files["crash.txt"] = "\n".join(
                line for line in crash.splitlines() if pkg in line) or "（该应用无崩溃记录）"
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
        if danger_confirm(self, "确认备份分区", f"将用 dd 读取 {dev}（{name}，约 {mb} MB）并保存到电脑。\n"
                "读取过程只读不写、不会改动设备；大分区可能耗时数分钟。继续？",
                           tag="pages.diagnostics", action="确认备份分区") != QMessageBox.Yes:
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
        except Exception as exc:
            log_warn("pages.diagnostics", exc)
        self.cap_proc = None
        try:
            # tcpdump 以 root 运行时 shell 的 pkill 无权结束，需用同一 root 方式
            serial = self.main.serial or self.adb.serial
            _root_sh(self.adb, serial, self._cap_root_mode, "pkill -f tcpdump")
        except Exception as exc:
            log_warn("pages.diagnostics", exc)
        try:
            self.adb.shell("pkill -f tcpdump", timeout=10)
        except Exception as exc:
            log_warn("pages.diagnostics", exc)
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
        except Exception as exc:
            log_warn("pages.diagnostics", exc)
        return stats

    def _build_report(self):
        path = self.session_dir
        stats = self._log_stats()
        info = {}
        try:
            info = json.loads((path / "device.json").read_text(encoding="utf-8"))
        except Exception as exc:
            log_warn("pages.diagnostics", exc)
        sec = int(time.time() - self._start_ts) if self._start_ts else 0
        files = []
        try:
            for f in sorted(path.rglob("*")):
                if f.is_file():
                    files.append((str(f.relative_to(path)), human_size(f.stat().st_size)))
        except Exception as exc:
            log_warn("pages.diagnostics", exc)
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
