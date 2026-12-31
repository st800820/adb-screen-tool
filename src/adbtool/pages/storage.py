# -*- coding: utf-8 -*-
"""存储健康 / 固件备份页。"""

from tool_log import log_warn
import datetime

from pathlib import Path
from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QLabel, QPushButton, QLineEdit, QCheckBox, QHBoxLayout, QTableWidget, QTableWidgetItem,
    QHeaderView, QFileDialog, QMessageBox, QSplitter,
)

from ..core.emmc import list_partitions, read_emmc_health, _is_root, _root_sh
from ..core.utils import human_size, sanitize_filename
from ..ui.widgets import BasePage, Card, add_page_header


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
        self.health_table.setMinimumHeight(64)
        self.health_table.setMaximumHeight(96)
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
        prow.addWidget(self.part_filter, 1)
        prow.addWidget(self.btn_parts)
        parts.add_layout(prow)
        self.part_table = QTableWidget(0, 3)
        self.part_table.setHorizontalHeaderLabels(["分区", "设备节点", "大小(MB)"])
        self.part_table.horizontalHeader().setHighlightSections(False)
        self.part_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.part_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.part_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.part_table.verticalHeader().setVisible(False)
        self.part_table.verticalHeader().setDefaultSectionSize(28)
        self.part_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.part_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.part_table.setMinimumHeight(120)
        parts.add(self.part_table, 1)
        parts.add(self._hint("建议只备份 boot / recovery / misc 等小分区；"
                             "system / data 分区很大，耗时且占空间。"))
        split.addWidget(parts)

        # ---- 右：备份与恢复 ----
        ops = Card("固件备份与恢复")
        ops.add(self._hint(
            "备份用 dd 只读导出分区，pull 到本地并生成 .sha256 校验；"
            "恢复会**覆盖设备分区**，务必确认镜像与分区匹配，操作前自行备份。"))
        self.lbl_out = QLabel("输出目录：—")
        self.lbl_out.setObjectName("Hint")
        self.lbl_out.setWordWrap(True)
        ops.add(self.lbl_out)
        brow = QHBoxLayout()
        self.btn_backup = QPushButton("备份所选分区")
        self.btn_backup.setObjectName("PrimaryButton")
        self.btn_backup.clicked.connect(self.backup_selected)
        self.btn_restore = QPushButton("恢复所选分区…")
        self.btn_restore.setObjectName("DangerButton")
        self.btn_restore.setEnabled(False)
        self.btn_restore.clicked.connect(self.restore_selected)
        brow.addWidget(self.btn_backup)
        brow.addWidget(self.btn_restore)
        brow.addStretch(1)
        ops.add_layout(brow)
        self.chk_risk = QCheckBox("我已知晓：恢复分区会覆盖设备固件，可能导致设备无法启动")
        self.chk_risk.stateChanged.connect(self._sync_restore_btn)
        ops.add(self.chk_risk)
        self.lbl_result = QLabel("等待操作…")
        self.lbl_result.setObjectName("Hint")
        self.lbl_result.setWordWrap(True)
        ops.add(self.lbl_result)
        self.backup_table = QTableWidget(0, 2)
        self.backup_table.setHorizontalHeaderLabels(["本地备份文件", "大小"])
        self.backup_table.horizontalHeader().setHighlightSections(False)
        self.backup_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.backup_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.backup_table.verticalHeader().setVisible(False)
        self.backup_table.verticalHeader().setDefaultSectionSize(26)
        self.backup_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.backup_table.setMinimumHeight(60)
        ops.add(self.backup_table, 1)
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
        q = (self.part_filter.text() if hasattr(self, "part_filter") else "").strip().lower()
        rows = [r for r in self._parts if not q or q in r[0].lower()]
        self.part_table.setRowCount(len(rows))
        for i, (name, dev, mb) in enumerate(rows):
            self.part_table.setItem(i, 0, QTableWidgetItem(name))
            self.part_table.setItem(i, 1, QTableWidgetItem(dev))
            self.part_table.setItem(i, 2, QTableWidgetItem(str(mb)))
        self.part_table.resizeRowsToContents()

    def _selected_part(self):
        row = self.part_table.currentRow()
        q = self.part_filter.text().strip().lower()
        rows = [r for r in self._parts if not q or q in r[0].lower()]
        if 0 <= row < len(rows):
            return rows[row]
        return None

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
        if not self.require_device():
            return
        sel = self._selected_part()
        if not sel:
            self.lbl_result.setText("请先「扫描分区」并选中一个分区。")
            return
        name, dev, mb = sel
        out_dir = self._out_dir()
        out_dir.mkdir(parents=True, exist_ok=True)
        local = out_dir / f"{name}.img"
        remote = f"/sdcard/_adbtool_bak_{name}.img"
        self.btn_backup.setEnabled(False)
        self.btn_parts.setEnabled(False)
        self.lbl_result.setText(f"正在备份 {name}（约 {mb} MB）… 请勿断开设备。")
        adb, serial = self.adb, self.main.serial

        def job():
            rooted, mode = _is_root(adb, serial)
            if not rooted:
                raise RuntimeError("设备未 root，dd 读取分区被拒绝。")
            # 大分区 dd 可能远超 60 秒（实测 1600MB cache 分区 60 秒未写完），
            # 按分区 MB 估算超时（约 3MB/s 保守值）
            dd_timeout = max(120, min(1800, mb // 3))
            out = _root_sh(adb, serial, mode, f"dd if={dev} of={remote} bs=4096",
                           timeout=dd_timeout)
            if "error" in out.lower() and "bytes" not in out.lower():
                raise RuntimeError(f"dd 失败：{out.strip()[:160]}")
            rc, o, e = adb.pull(remote, str(local), timeout=1800)
            try:
                adb.shell_on(serial, f"rm -f {remote}", timeout=20)
            except Exception as exc:
                log_warn("pages.storage", exc)
            if rc != 0 or not local.exists() or local.stat().st_size == 0:
                raise RuntimeError(f"拉取失败：{(e or o).strip()[:160]}")
            digest = self._sha256(local)
            (out_dir / f"{name}.img.sha256").write_text(
                f"{digest}  {name}.img\n", encoding="utf-8")
            return local.stat().st_size, digest

        def done(res):
            self.btn_backup.setEnabled(True)
            self.btn_parts.setEnabled(True)
            size, digest = res
            self.lbl_result.setText(
                f"备份完成：{local}（{human_size(size)}）\nSHA256：{digest}")
            self._list_backups()

        def fail(e):
            self.btn_backup.setEnabled(True)
            self.btn_parts.setEnabled(True)
            self.lbl_result.setText(f"备份失败：{e}")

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
        if QMessageBox.warning(
                self, "⚠ 危险操作：写回分区",
                f"将把\n{img}\n写入设备分区 {name}（{dev}）。\n\n"
                "写错镜像会直接导致设备无法开机，且不可撤销！\n"
                "确认设备已备份且镜像完全匹配？",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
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
            self.btn_restore.setEnabled(True)
            self.btn_backup.setEnabled(True)
            self.lbl_result.setText(f"写回完成（{name}）：{out}。建议重启设备验证。")

        def fail(e):
            self.btn_restore.setEnabled(True)
            self.btn_backup.setEnabled(True)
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
