# -*- coding: utf-8 -*-
"""存储健康 / 固件备份页。"""

from tool_log import log_warn
import datetime
import json

from pathlib import Path
from PySide6.QtCore import Qt, QUrl, QObject, Signal
from PySide6.QtGui import QDesktopServices, QFont, QTextCursor
from adbtool.ui.confirm import danger_confirm
from PySide6.QtWidgets import (
    QLabel, QPushButton, QLineEdit, QCheckBox, QHBoxLayout, QVBoxLayout, QTableWidget,
    QTableWidgetItem, QHeaderView, QFileDialog, QMessageBox, QSplitter, QPlainTextEdit,
    QProgressBar, QScrollArea, QFrame, QWidget,
)

from ..core.emmc import list_partitions, read_emmc_health, _is_root, _root_sh
from ..core.utils import human_size, sanitize_filename
from ..ui.widgets import BasePage, Card, add_page_header


class _BackupRelay(QObject):
    """固件备份进度中继：Worker 线程 emit → UI 线程槽（自动排队连接）。"""

    line = Signal(str)
    progress = Signal(int, int, str)


SMALL_PART_MB = 64


class StoragePage(BasePage):
    """存储健康与固件备份独立页（v1.18 P0，需 root）。

    复用 read_emmc_health / list_partitions / _is_root / _root_cmd / _root_sh。
    备份：dd 读到设备 /sdcard 中转 → pull → 计算 SHA256 并写 .sha256 旁文件。
    恢复：默认禁用，须显式勾选风险确认 + 弹窗二次确认 + 镜像大小校验，才允许
    dd 写回分区；避免误操作变砖。
    """

    def __init__(self, main):
        super().__init__(main)
        self._parts = []
        self._emmc = None
        self._backup_dir = None
        self._checked_names = set()
        self._checked_init = False
        self._backup_running = False
        self._backup_relay = _BackupRelay(self)
        self._backup_relay.line.connect(self._append_console)
        self._backup_relay.progress.connect(self._on_backup_progress)

        root = add_page_header(self, "存储健康 / 固件备份", "Storage & Firmware")
        hdr = self._page_header
        for text, fn, obj in (
            ("刷新全部", self.refresh_all, "SoftButton"),
            ("导出报告", self.export_report, "GhostButton"),
            ("打开备份目录", self.open_backup_dir, "GhostButton"),
        ):
            b = QPushButton(text)
            b.setObjectName(obj)
            b.clicked.connect(fn)
            hdr.add_action(b)

        # ---- eMMC 健康卡 ----
        emmc = Card("eMMC 存储健康")
        erow = QHBoxLayout()
        self.btn_emmc = QPushButton("检测存储健康")
        self.btn_emmc.setObjectName("PrimaryButton")
        self.btn_emmc.clicked.connect(self.check_emmc)
        self.lbl_emmc = QLabel("—")
        self.lbl_emmc.setObjectName("Hint")
        self.lbl_emmc.setWordWrap(True)
        erow.addWidget(self.btn_emmc)
        erow.addWidget(self.lbl_emmc, 1)
        emmc.add_layout(erow)
        self.health_table = QTableWidget(0, 2)
        self.health_table.setHorizontalHeaderLabels(["项目", "数值"])
        self.health_table.horizontalHeader().setHighlightSections(False)
        self.health_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.health_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.health_table.verticalHeader().setVisible(False)
        self.health_table.verticalHeader().setDefaultSectionSize(26)
        self.health_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.health_table.setMinimumHeight(56)
        self.health_table.setMaximumHeight(72)
        emmc.add(self.health_table)
        root.addWidget(emmc)

        split = QSplitter(Qt.Horizontal)
        split.setChildrenCollapsible(False)

        # ---- 左：分区表 ----
        parts = Card("分区表（/dev/block/by-name）")
        prow = QHBoxLayout()
        self.part_filter = QLineEdit()
        self.part_filter.setObjectName("FieldInput")
        self.part_filter.setPlaceholderText("过滤分区名，如 boot / recovery")
        self.part_filter.textChanged.connect(self._render_parts)
        self.btn_parts = QPushButton("扫描分区")
        self.btn_parts.setObjectName("SoftButton")
        self.btn_parts.clicked.connect(self.scan_parts)
        self.btn_small = QPushButton("全选小分区")
        self.btn_small.setObjectName("GhostButton")
        self.btn_small.clicked.connect(lambda: self._set_all_checks(small=True))
        self.btn_none = QPushButton("全不选")
        self.btn_none.setObjectName("GhostButton")
        self.btn_none.clicked.connect(lambda: self._set_all_checks(small=False))
        prow.addWidget(self.part_filter, 1)
        prow.addWidget(self.btn_parts)
        prow.addWidget(self.btn_small)
        prow.addWidget(self.btn_none)
        parts.add_layout(prow)
        self.part_table = QTableWidget(0, 4)
        self.part_table.setHorizontalHeaderLabels(["选", "分区", "设备节点", "大小(MB)"])
        self.part_table.horizontalHeader().setHighlightSections(False)
        self.part_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Fixed)
        self.part_table.setColumnWidth(0, 36)
        self.part_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.part_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.part_table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeToContents)
        self.part_table.verticalHeader().setVisible(False)
        self.part_table.verticalHeader().setDefaultSectionSize(28)
        self.part_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.part_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.part_table.itemChanged.connect(self._on_part_check_changed)
        self.part_table.setMinimumHeight(120)
        parts.add(self.part_table, 1)
        parts.add(self._hint("勾选要备份的分区（默认勾选 ≤64MB 小分区）；"
                             "system / data 分区很大，耗时且占空间。"))
        split.addWidget(parts)

        # ---- 右：备份与恢复（内部滚动，避免 690 高窗口挤压裁切） ----
        ops = Card("固件备份与恢复")
        ops_scroll = QScrollArea()
        ops_scroll.setWidgetResizable(True)
        ops_scroll.setFrameShape(QFrame.NoFrame)
        ops_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        obody = QWidget()
        ops_scroll.setWidget(obody)
        obody_lay = QVBoxLayout(obody)
        obody_lay.setContentsMargins(0, 0, 0, 0)
        obody_lay.setSpacing(8)
        ops.add(ops_scroll, 1)
        obody_lay.addWidget(self._hint(
            "备份用 dd 只读导出分区，pull 到本地并生成 .sha256 校验；"
            "恢复会**覆盖设备分区**，务必确认镜像与分区匹配，操作前自行备份。"))
        self.lbl_out = QLabel("输出目录：—")
        self.lbl_out.setObjectName("Hint")
        self.lbl_out.setWordWrap(True)
        obody_lay.addWidget(self.lbl_out)
        brow = QHBoxLayout()
        self.btn_backup = QPushButton("备份勾选分区")
        self.btn_backup.setObjectName("PrimaryButton")
        self.btn_backup.clicked.connect(self.backup_selected)
        self.btn_restore = QPushButton("恢复所选分区…")
        self.btn_restore.setObjectName("DangerButton")
        self.btn_restore.setEnabled(False)
        self.btn_restore.clicked.connect(self.restore_selected)
        brow.addWidget(self.btn_backup)
        brow.addWidget(self.btn_restore)
        brow.addStretch(1)
        obody_lay.addLayout(brow)
        self.chk_risk = QCheckBox("我已知晓：恢复分区会覆盖设备固件，可能导致设备无法启动")
        self.chk_risk.stateChanged.connect(self._sync_restore_btn)
        obody_lay.addWidget(self.chk_risk)
        self.progress = QProgressBar()
        self.progress.setRange(0, 1)
        self.progress.setValue(0)
        self.progress.setFormat("准备就绪")
        obody_lay.addWidget(self.progress)
        self.lbl_result = QLabel("等待操作…")
        self.lbl_result.setObjectName("Hint")
        self.lbl_result.setWordWrap(True)
        obody_lay.addWidget(self.lbl_result)
        self.console = QPlainTextEdit()
        self.console.setReadOnly(True)
        self.console.setMaximumBlockCount(400)
        self.console.setFont(QFont("Consolas", 10))
        self.console.setStyleSheet(
            "QPlainTextEdit { background: #0F172A; color: #E2E8F0; border: 1px solid #1E293B;"
            " border-radius: 8px; padding: 6px; }")
        self.console.setMinimumHeight(86)
        self.console.setMaximumHeight(140)
        obody_lay.addWidget(self.console)
        self.backup_table = QTableWidget(0, 2)
        self.backup_table.setHorizontalHeaderLabels(["本地备份文件", "大小"])
        self.backup_table.horizontalHeader().setHighlightSections(False)
        self.backup_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.backup_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.backup_table.verticalHeader().setVisible(False)
        self.backup_table.verticalHeader().setDefaultSectionSize(26)
        self.backup_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.backup_table.setMinimumHeight(60)
        obody_lay.addWidget(self.backup_table, 1)
        split.addWidget(ops)
        split.setStretchFactor(0, 1)
        split.setStretchFactor(1, 1)
        root.addWidget(split, 1)

    @staticmethod
    def _hint(text):
        lab = QLabel(text)
        lab.setObjectName("Hint")
        lab.setWordWrap(True)
        return lab

    def showEvent(self, e):
        super().showEvent(e)
        self.refresh_all()

    def _out_dir(self):
        if not self.main.serial:
            return self.main.save_dir() / "firmware_backup"
        return self.main.save_dir() / "firmware_backup" / \
            sanitize_filename(self.main.serial)

    def refresh_all(self):
        self._backup_dir = self._out_dir()
        self.lbl_out.setText(f"输出目录：{self._backup_dir}")
        self._list_backups()
        if self.main.connected:
            self.check_emmc()
            self.scan_parts()

    def check_emmc(self):
        if not self.require_device():
            return
        self.btn_emmc.setEnabled(False)
        self.lbl_emmc.setText("正在读取 eMMC 健康节点…")
        adb, serial = self.adb, self.main.serial

        def job():
            return read_emmc_health(adb, serial)

        def done(res):
            self.btn_emmc.setEnabled(True)
            info, err = res
            if info is None:
                self._emmc = None
                self.health_table.setRowCount(0)
                self.lbl_emmc.setText(err)
                return
            self._emmc = info
            self.lbl_emmc.setText(info["verdict"])
            rows = [
                ("芯片型号", info.get("name") or "未知"),
                ("容量", f"{info['capacity_gb']:.1f} GB" if info.get("capacity_gb") else "未知"),
                ("CID", info.get("cid") or "—"),
                ("出厂日期(年/月)", f"{info.get('date')}（原始值，部分芯片不可靠）"),
                ("预 EOL 状态", info.get("pre_eol") or "—"),
                ("寿命 A / B", f"{info.get('life_a') or '—'} / {info.get('life_b') or '—'}"),
            ]
            self.health_table.setRowCount(len(rows))
            for i, (k, v) in enumerate(rows):
                self.health_table.setItem(i, 0, QTableWidgetItem(k))
                self.health_table.setItem(i, 1, QTableWidgetItem(str(v)))
            self.health_table.resizeRowsToContents()

        self.worker(job, on_done=done,
                    on_fail=lambda e: (self.btn_emmc.setEnabled(True),
                                       self.lbl_emmc.setText(f"读取失败：{e}")))

    def scan_parts(self):
        if not self.require_device():
            return
        self.btn_parts.setEnabled(False)
        self.lbl_result.setText("正在扫描分区表…")
        adb, serial = self.adb, self.main.serial

        def job():
            return list_partitions(adb, serial)

        def done(rows):
            self.btn_parts.setEnabled(True)
            self._parts = rows
            self._render_parts()
            self.lbl_result.setText(
                f"共 {len(rows)} 个命名分区。建议只备份 boot/recovery/misc 等小分区；"
                "system/data 分区很大，备份耗时且占空间。")

        def fail(e):
            self.btn_parts.setEnabled(True)
            self.lbl_result.setText(f"扫描失败：{e}")

        self.worker(job, on_done=done, on_fail=fail)

    def _render_parts(self, *_args):
        """渲染分区表并保留勾选状态；首次扫描默认勾选 ≤64MB 小分区。"""
        q = (self.part_filter.text() if hasattr(self, "part_filter") else "").strip().lower()
        rows = [r for r in self._parts if not q or q in r[0].lower()]
        self.part_table.blockSignals(True)
        self.part_table.setRowCount(len(rows))
        for i, (name, dev, mb) in enumerate(rows):
            if not self._checked_init:
                if mb <= SMALL_PART_MB:
                    self._checked_names.add(name)
            chk = QTableWidgetItem()
            chk.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled)
            chk.setData(Qt.CheckStateRole,
                        Qt.Checked if name in self._checked_names else Qt.Unchecked)
            self.part_table.setItem(i, 0, chk)
            self.part_table.setItem(i, 1, QTableWidgetItem(name))
            self.part_table.setItem(i, 2, QTableWidgetItem(dev))
            self.part_table.setItem(i, 3, QTableWidgetItem(str(mb)))
        self._checked_init = bool(self._parts)
        self.part_table.blockSignals(False)
        self.part_table.resizeRowsToContents()
        self._sync_backup_btn()

    def _on_part_check_changed(self, item):
        if item.column() != 0:
            return
        row = item.row()
        name_item = self.part_table.item(row, 1)
        if name_item is None:
            return
        name = name_item.text()
        if item.checkState() == Qt.Checked:
            self._checked_names.add(name)
        else:
            self._checked_names.discard(name)
        self._sync_backup_btn()

    def _set_all_checks(self, small=True):
        """全选小分区 / 全不选；不影响筛选条件。"""
        self.part_table.blockSignals(True)
        for row in range(self.part_table.rowCount()):
            name_item = self.part_table.item(row, 1)
            mb_item = self.part_table.item(row, 3)
            if name_item is None:
                continue
            name = name_item.text()
            try:
                mb = float(mb_item.text()) if mb_item else 0
            except ValueError:
                mb = 0
            want = small and mb <= SMALL_PART_MB
            chk = self.part_table.item(row, 0)
            if chk is not None:
                chk.setData(Qt.CheckStateRole, Qt.Checked if want else Qt.Unchecked)
            if want:
                self._checked_names.add(name)
            else:
                self._checked_names.discard(name)
        self._checked_init = True
        self.part_table.blockSignals(False)
        self._sync_backup_btn()

    def _checked_parts(self):
        q = self.part_filter.text().strip().lower()
        return [r for r in self._parts
                if (not q or q in r[0].lower()) and r[0] in self._checked_names]

    def _sync_backup_btn(self):
        if hasattr(self, "btn_backup") and not self._backup_running:
            n = len(self._checked_parts())
            self.btn_backup.setText(f"备份勾选分区（{n}）")
            self.btn_backup.setEnabled(not self._backup_running)
        self._sync_restore_btn()

    def _selected_part(self):
        row = self.part_table.currentRow()
        q = self.part_filter.text().strip().lower()
        rows = [r for r in self._parts if not q or q in r[0].lower()]
        if 0 <= row < len(rows):
            return rows[row]
        return None

    def _append_console(self, line):
        ts = datetime.datetime.now().strftime("%H:%M:%S")
        self.console.appendPlainText(f"[{ts}] {line}")
        self.console.moveCursor(QTextCursor.End)

    def _on_backup_progress(self, done, total, text):
        self.progress.setRange(0, max(1, total))
        self.progress.setValue(done)
        self.progress.setFormat(f"{text}（{done}/{total}）")

    @staticmethod
    def _sha256(path: Path):
        import hashlib
        h = hashlib.sha256()
        with open(path, "rb") as f:
            while True:
                chunk = f.read(1024 * 1024)
                if not chunk:
                    break
                h.update(chunk)
        return h.hexdigest()

    def backup_selected(self):
        """批量备份勾选分区：dd → pull → SHA256 → manifest.json，实时进度/控制台。"""
        if not self.require_device() or self._backup_running:
            return
        parts = self._checked_parts()
        if not parts:
            sel = self._selected_part()
            if sel:
                parts = [sel]
        if not parts:
            self.lbl_result.setText("请先「扫描分区」并勾选至少一个分区。")
            return
        out_dir = self._out_dir()
        out_dir.mkdir(parents=True, exist_ok=True)
        self._backup_running = True
        self.btn_backup.setEnabled(False)
        self.btn_parts.setEnabled(False)
        self.progress.setRange(0, len(parts))
        self.progress.setValue(0)
        self.progress.setFormat(f"准备备份 {len(parts)} 个分区…")
        self.lbl_result.setText(f"正在备份 {len(parts)} 个分区… 请勿断开设备。")
        self._append_console(f"开始备份 {len(parts)} 个分区 -> {out_dir}")
        adb, serial, relay = self.adb, self.main.serial, self._backup_relay

        def job():
            rooted, mode = _is_root(adb, serial)
            if not rooted:
                raise RuntimeError("设备未 root，dd 读取分区被拒绝。")
            results = []
            for idx, (name, dev, mb) in enumerate(parts, 1):
                relay.progress.emit(idx - 1, len(parts), f"备份 {name}")
                relay.line.emit(f"[{idx}/{len(parts)}] {name} ({dev}, ~{mb} MB) dd 开始…")
                local = out_dir / f"{name}.img"
                remote = f"/sdcard/_adbtool_bak_{name}.img"
                entry = {"name": name, "device": dev, "size_mb": mb,
                         "file": str(local), "ok": False, "error": ""}
                try:
                    # 大分区 dd 可能远超 60 秒（实测 1600MB cache 分区 60 秒未写完），
                    # 按分区 MB 估算超时（约 3MB/s 保守值）
                    dd_timeout = max(120, min(1800, mb // 3))
                    out = _root_sh(adb, serial, mode, f"dd if={dev} of={remote} bs=4096",
                                   timeout=dd_timeout)
                    if "error" in out.lower() and "bytes" not in out.lower():
                        raise RuntimeError(f"dd 失败：{out.strip()[:160]}")
                    rc, o, e = adb.pull(remote, str(local), timeout=1800, serial=serial)
                    try:
                        adb.shell_on(serial, f"rm -f {remote}", timeout=20)
                    except Exception as exc:
                        log_warn("pages.storage", exc)
                    if rc != 0 or not local.exists() or local.stat().st_size == 0:
                        raise RuntimeError(f"拉取失败：{(e or o).strip()[:160]}")
                    digest = self._sha256(local)
                    (out_dir / f"{name}.img.sha256").write_text(
                        f"{digest}  {name}.img\n", encoding="utf-8")
                    size = local.stat().st_size
                    entry.update({"ok": True, "size": size, "sha256": digest})
                    relay.line.emit(f"[{idx}/{len(parts)}] {name} 完成："
                                    f"{human_size(size)}  sha256={digest[:16]}…")
                except Exception as exc:
                    log_warn("pages.storage", exc)
                    entry["error"] = str(exc)
                    relay.line.emit(f"[{idx}/{len(parts)}] {name} 失败：{exc}")
                results.append(entry)
                relay.progress.emit(idx, len(parts), f"已处理 {idx}/{len(parts)}")
            ok_n = sum(1 for r in results if r["ok"])
            manifest = out_dir / f"manifest_{datetime.datetime.now():%Y%m%d%H%M%S}.json"
            manifest.write_text(json.dumps({
                "serial": serial,
                "created_at": datetime.datetime.now().isoformat(timespec="seconds"),
                "total": len(results), "ok": ok_n, "items": results,
            }, ensure_ascii=False, indent=2), encoding="utf-8")
            relay.line.emit(f"清单已写入：{manifest.name}（成功 {ok_n}/{len(results)}）")
            return ok_n, len(results), manifest

        def done(res):
            self._backup_running = False
            self.btn_backup.setEnabled(True)
            self.btn_parts.setEnabled(True)
            ok_n, total, manifest = res
            self.lbl_result.setText(
                f"备份结束：成功 {ok_n}/{total}，清单 {manifest.name}；"
                f"输出目录 {out_dir}")
            self._sync_backup_btn()
            self._list_backups()

        def fail(e):
            self._backup_running = False
            self.btn_backup.setEnabled(True)
            self.btn_parts.setEnabled(True)
            self._append_console(f"备份失败：{e}")
            self.lbl_result.setText(f"备份失败：{e}")
            self._sync_backup_btn()

        self.worker(job, on_done=done, on_fail=fail)

    def _list_backups(self):
        d = self._backup_dir or self._out_dir()
        files = sorted(d.glob("*.img")) if d.exists() else []
        self.backup_table.setRowCount(len(files))
        for i, p in enumerate(files):
            self.backup_table.setItem(i, 0, QTableWidgetItem(p.name))
            try:
                self.backup_table.setItem(i, 1, QTableWidgetItem(human_size(p.stat().st_size)))
            except OSError:
                self.backup_table.setItem(i, 1, QTableWidgetItem("—"))
        self.backup_table.resizeRowsToContents()

    def _sync_restore_btn(self, *_args):
        self.btn_restore.setEnabled(bool(self.chk_risk.isChecked() and self._selected_part()))

    def restore_selected(self):
        if not self.require_device():
            return
        sel = self._selected_part()
        if not sel or not self.chk_risk.isChecked():
            return
        name, dev, mb = sel
        img, _ = QFileDialog.getOpenFileName(
            self, f"选择要写回 {name} 分区的镜像", str(self._out_dir()), "镜像文件 (*.img)")
        if not img:
            return
        img_path = Path(img)
        size = img_path.stat().st_size
        if mb > 0 and size > mb * 1024 * 1024 * 1.1:
            self.lbl_result.setText(
                f"已拒绝：镜像 {human_size(size)} 大于分区 {name}（{mb} MB），写入会溢出。")
            return
        if danger_confirm(self, "⚠ 危险操作：写回分区", f"将把\n{img}\n写入设备分区 {name}（{dev}）。\n\n"
                "写错镜像会直接导致设备无法开机，且不可撤销！\n"
                "确认设备已备份且镜像完全匹配？",
                           tag="pages.storage", action="⚠ 危险操作：写回分区") != QMessageBox.Yes:
            return
        remote = "/sdcard/_adbtool_restore.img"
        self.btn_restore.setEnabled(False)
        self.btn_backup.setEnabled(False)
        self.lbl_result.setText(f"正在写回 {name}… 请勿断电或断开设备！")
        adb, serial = self.adb, self.main.serial

        def job():
            rooted, mode = _is_root(adb, serial)
            if not rooted:
                raise RuntimeError("设备未 root，dd 写回分区被拒绝。")
            rc, o, e = adb.push(str(img_path), remote, timeout=1800)
            if rc != 0:
                raise RuntimeError(f"推送镜像失败：{(e or o).strip()[:160]}")
            dd_timeout = max(120, min(1800, mb // 3))
            out = _root_sh(adb, serial, mode,
                           f"dd if={remote} of={dev} bs=4096 conv=notrunc",
                           timeout=dd_timeout)
            try:
                adb.shell_on(serial, f"rm -f {remote}", timeout=20)
            except Exception as exc:
                log_warn("pages.storage", exc)
            if "error" in out.lower() and "bytes" not in out.lower():
                raise RuntimeError(f"写回失败：{out.strip()[:160]}")
            return out.strip()[-160:]

        def done(out):
            self._sync_backup_btn()
            self.lbl_result.setText(f"写回完成（{name}）：{out}。建议重启设备验证。")

        def fail(e):
            self._sync_backup_btn()
            self.lbl_result.setText(f"写回失败：{e}")

        self.worker(job, on_done=done, on_fail=fail)

    def open_backup_dir(self):
        d = self._backup_dir or self._out_dir()
        d.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(d)))

    def export_report(self):
        d = self._backup_dir or self._out_dir()
        d.mkdir(parents=True, exist_ok=True)
        p = d / f"storage_health_{datetime.datetime.now():%Y%m%d%H%M%S}.txt"
        lines = [f"存储健康报告 · {self.main.serial or '未连接'}",
                 f"生成时间：{datetime.datetime.now():%Y-%m-%d %H:%M:%S}", ""]
        if self._emmc:
            lines.append("eMMC 信息：")
            for k, v in self._emmc.items():
                lines.append(f"  {k}: {v}")
        else:
            lines.append("eMMC 信息：未读取")
        lines.append("")
        lines.append(f"分区表（{len(self._parts)} 个）：")
        for name, dev, mb in self._parts:
            lines.append(f"  {name}\t{dev}\t{mb} MB")
        p.write_text("\n".join(lines), encoding="utf-8")
        self.main.banner.show_msg(f"已导出报告：{p}", "ok", 6000)
