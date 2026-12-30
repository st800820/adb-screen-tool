# -*- coding: utf-8 -*-
"""带搜索的包名选择框（v1.20.0 从 control.py 拆出）。"""
from PySide6.QtWidgets import (
    QDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget, QPushButton, QVBoxLayout,
)


class PackagePickDialog(QDialog):
    """带搜索的包名选择框（系统工具 → 选择要停用的应用）。"""

    def __init__(self, main, packages, title="选择应用", exclude=()):
        super().__init__(main)
        self.main = main
        self._all = sorted(set(packages) - set(exclude))
        self.picked = ""
        self.setWindowTitle(title)
        self.resize(520, 560)

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(8)
        t = QLabel(title)
        t.setObjectName("DialogTitle")
        root.addWidget(t)
        self.lbl_count = QLabel(f"共 {len(self._all)} 个可选包")
        self.lbl_count.setObjectName("Hint")
        root.addWidget(self.lbl_count)
        self.search = QLineEdit()
        self.search.setObjectName("FieldInput")
        self.search.setPlaceholderText("搜索包名…")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._filter)
        root.addWidget(self.search)
        self.list = QListWidget()
        root.addWidget(self.list, 1)
        self.list.itemDoubleClicked.connect(lambda *_: self.accept())
        row = QHBoxLayout()
        row.addStretch(1)
        ok = QPushButton("确定")
        ok.setObjectName("PrimaryButton")
        ok.clicked.connect(self.accept)
        cancel = QPushButton("取消")
        cancel.setObjectName("GhostButton")
        cancel.clicked.connect(self.reject)
        row.addWidget(ok)
        row.addWidget(cancel)
        root.addLayout(row)
        self._fill(self._all)

    def _fill(self, items):
        self.list.clear()
        self.list.addItems(items)
        if items:
            self.list.setCurrentRow(0)
        self.lbl_count.setText(f"共 {len(items)} 个可选包")

    def _filter(self, text):
        q = (text or "").strip().lower()
        self._fill([p for p in self._all if q in p.lower()] if q else self._all)

    def accept(self):
        it = self.list.currentItem()
        if it is None:
            return
        self.picked = it.text().strip()
        super().accept()

