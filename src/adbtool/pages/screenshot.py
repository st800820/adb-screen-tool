# -*- coding: utf-8 -*-
"""截屏页。"""

from tool_log import log_warn
import os
import time
import subprocess
import datetime

from pathlib import Path
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QPixmap, QImage
from PySide6.QtWidgets import (
    QApplication, QWidget, QLabel, QPushButton, QLineEdit, QSpinBox, QComboBox, QCheckBox,
    QVBoxLayout, QHBoxLayout, QTableWidget, QTableWidgetItem, QHeaderView, QFileDialog,
    QMessageBox, QSizePolicy,
)

from ..core.adb import AdbClient, AdbError
from ..core.constants import REMOTE_TMP
from ..core.utils import human_size
from ..ui.widgets import BasePage, Card, add_page_header, hline


# ---------------------------------------------------------------- 截屏页

class ScreenshotPage(BasePage):
    def __init__(self, main):
        super().__init__(main)
        root = add_page_header(self, "屏幕截取", "Screenshot")
        body = QHBoxLayout()
        body.setSpacing(14)
        root.addLayout(body, 1)

        # ---- 左：控制区 ----
        left = Card("截屏设置")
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
        body.addWidget(left)

        # ---- 右：预览（上）+ 最近截图列表（下）----
        right = QWidget()
        rlay = QVBoxLayout(right)
        rlay.setContentsMargins(0, 0, 0, 0)
        rlay.setSpacing(14)

        preview_card = Card("截图预览")
        self.btn_live = QPushButton("刷新画面")
        self.btn_live.setObjectName("GhostButton")
        self.btn_live.setToolTip("读取设备当前画面（只预览，不保存文件）")
        self.btn_live.clicked.connect(self.refresh_live_preview)
        preview_card.add_title_widget(self.btn_live)
        self.preview = QLabel("尚未截屏")
        self.preview.setObjectName("PreviewBox")
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setMinimumHeight(150)
        self.preview.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        preview_card.add(self.preview)
        self.file_info = QLabel("—")
        self.file_info.setObjectName("Hint")
        self.file_info.setWordWrap(True)
        preview_card.add(self.file_info)
        rlay.addWidget(preview_card, 2)

        hist_card = Card("最近截图")
        self.hist_count = QLabel("双击任意一行即可打开图片")
        self.hist_count.setObjectName("Hint")
        hist_card.add_title_widget(self.hist_count)
        self.hist_table = QTableWidget(0, 3)
        self.hist_table.setHorizontalHeaderLabels(["图片路径", "图片名称", "大小"])
        hh = self.hist_table.horizontalHeader()
        hh.setHighlightSections(False)
        hh.setSectionResizeMode(0, QHeaderView.Stretch)
        hh.setSectionResizeMode(1, QHeaderView.Fixed)
        hh.setSectionResizeMode(2, QHeaderView.Fixed)
        self.hist_table.setColumnWidth(1, 170)
        self.hist_table.setColumnWidth(2, 90)
        self.hist_table.verticalHeader().setVisible(False)
        self.hist_table.verticalHeader().setDefaultSectionSize(32)
        self.hist_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.hist_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.hist_table.cellDoubleClicked.connect(self.open_history)
        hist_card.add(self.hist_table)
        rlay.addWidget(hist_card, 3)

        body.addWidget(right, 1)
        self.update_name_preview()
        self.refresh_history()
        self._live_busy = False

    def showEvent(self, e):
        super().showEvent(e)
        # 首次进入（或换设备后）自动抓一帧当前画面做预览，避免空白框
        if getattr(self.main, "connected", False) and not self._live_busy:
            QTimer.singleShot(120, self.refresh_live_preview)

    def refresh_live_preview(self):
        """读取设备当前画面用于预览，不落盘、不进入最近截图列表。"""
        if not getattr(self.main, "connected", False) or self._live_busy:
            return
        self._live_busy = True
        self.file_info.setText("正在读取设备当前画面…")

        def job():
            return self._exec_out_screencap()

        def done(data):
            self._live_busy = False
            if not data or data[:4] != b"\x89PNG":
                self.file_info.setText("实时预览失败：设备息屏或暂不可截屏（可先唤醒后重试）")
                return
            pm = QPixmap()
            if pm.loadFromData(data):
                self.preview.setPixmap(pm.scaled(
                    max(320, self.preview.width() - 16),
                    max(200, self.preview.height() - 16),
                    Qt.KeepAspectRatio, Qt.SmoothTransformation))
                self.file_info.setText(
                    f"实时预览（未保存）　{pm.width()}×{pm.height()} px　"
                    "点「立即截屏」保存到本地")

        self.worker(job, on_done=done,
                    on_fail=lambda e: (setattr(self, "_live_busy", False),
                                       self.file_info.setText(f"实时预览失败：{e}")))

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

        self._cap_start = time.time()
        data = self._exec_out_screencap()
        if data[:4] != b"\x89PNG":
            # 只有「确实息屏/锁屏/状态未知」才唤醒重试；否则直接报错，
            # 避免无谓地再截一次（旧设备一次截屏就要 4~5 秒）。
            try:
                st = self.adb.screen_state()
            except Exception as exc:
                log_warn("pages.screenshot", exc)
                st = {}
            if (not st.get("known")) or (not st.get("awake")) or st.get("locked"):
                try:
                    self.adb.wake_screen()
                except Exception as exc:
                    log_warn("pages.screenshot", exc)
                time.sleep(0.6)
                data = self._exec_out_screencap()
        if data[:4] == b"\x89PNG":
            if ext.lower() in ("jpg", "jpeg"):
                # 设备端 screencap 只能出 PNG；选 JPG 时在本地真正转码（此前会写出扩展名为 jpg 的 PNG）
                img = QImage()
                if img.loadFromData(data) and img.save(str(target), "JPG", 92):
                    pass
                else:
                    target.write_bytes(data)
            else:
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
        except Exception as exc:
            log_warn("pages.screenshot", exc)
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
        elapsed = time.time() - getattr(self, "_cap_start", time.time())
        pix = QPixmap(str(p))
        if not pix.isNull():
            self.preview.setPixmap(pix.scaled(
                max(320, self.preview.width() - 16), max(240, self.preview.height() - 16),
                Qt.KeepAspectRatio, Qt.SmoothTransformation))
            self.file_info.setText(
                f"{p.name}　·　{pix.width()}×{pix.height()} px　·　"
                f"{human_size(p.stat().st_size)}　·　耗时 {elapsed:.1f} 秒")
        self.main.cfg["name_tpl"] = self.name_edit.text()
        self.main.cfg["img_format"] = self.fmt_combo.currentText()
        self.main.cfg["open_dir_after"] = self.chk_open.isChecked()
        self.main.cfg["copy_clipboard"] = self.chk_clip.isChecked()
        self.main.cfg.save()
        self.main.add_history(path)
        self.refresh_history()
        if not silent:
            self.main.banner.show_msg(f"已保存：{p}", "ok", 6000)
        if self.chk_clip.isChecked() and not pix.isNull():
            QApplication.clipboard().setImage(pix)
        if self.chk_open.isChecked():
            try:
                os.startfile(str(p.parent))
            except Exception as exc:
                log_warn("pages.screenshot", exc)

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

    def refresh_history(self):
        """最近截图改为三列表格：路径 / 名称 / 大小，双击任意单元格打开。"""
        paths = list(getattr(self.main, "_history", []) or [])
        table = self.hist_table
        table.setRowCount(len(paths))
        for i, path in enumerate(paths):
            fp = Path(path)
            try:
                size = fp.stat().st_size
            except OSError:
                size = 0
            cells = ((0, str(fp)), (1, fp.name), (2, human_size(size)))
            for col, text in cells:
                it = QTableWidgetItem(text)
                it.setToolTip(str(fp))
                it.setData(Qt.UserRole, str(fp))
                if col == 2:
                    it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                table.setItem(i, col, it)
        self.hist_count.setText(
            f"双击任意一行即可打开图片　·　共 {len(paths)} 张")

    def open_history(self, row, _col=0):
        it = self.hist_table.item(row, 0)
        path = it.data(Qt.UserRole) if it else ""
        if path and Path(path).exists():
            try:
                os.startfile(path)
            except Exception as exc:
                QMessageBox.warning(self, "打开失败", str(exc))
