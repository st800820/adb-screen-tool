# -*- coding: utf-8 -*-
"""文件管理页与设备文件面板。"""

from tool_log import log_warn
import datetime

from pathlib import Path
from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from adbtool.ui.confirm import danger_confirm
from PySide6.QtWidgets import (
    QApplication, QWidget, QLabel, QPushButton, QLineEdit, QVBoxLayout, QHBoxLayout,
    QListWidget, QListWidgetItem, QTableWidget, QTableWidgetItem, QHeaderView, QFileDialog,
    QMessageBox, QSplitter, QDialog, QInputDialog,
)

from ..core.paths import app_dir
from ..core.utils import explain_adb_error, human_size, _ls_dir_listing, _parse_ls_line
from ..ui.widgets import BasePage, Card, add_page_header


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
                err = next((line for line in out.splitlines()
                            if line.strip() and _parse_ls_line(line) is None
                            and any(k in line.lower() for k in
                                    ("not found", "error", "denied",
                                     "no such", "closed"))), None)
                text = (f"读取失败：{err.strip()[:100]}" if err
                        else "（无子目录，可直接「选定此目录」）")
                hint = QListWidgetItem(text)
                hint.setFlags(Qt.NoItemFlags)
                self.listw.addItem(hint)
        except Exception as e:
            log_warn("pages.files", e)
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
        if danger_confirm(self, "确认删除", f"将从设备删除：\n{self._remote_path().rstrip('/')}/{name}\n"
                "此操作不可恢复，确认继续？",
                           tag="pages.files", action="确认删除") != QMessageBox.Yes:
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
