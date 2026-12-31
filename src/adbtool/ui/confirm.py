# -*- coding: utf-8 -*-
"""统一高风险操作二次确认 + 操作记录（E6）。

所有会修改/删除设备数据的入口统一走 danger_confirm：
- 弹窗默认选「否」，按钮文案一致，取消不产生任何副作用；
- 用户确认后写一条 [ACTION] 记录到 %LOCALAPPDATA%\\ADBScreenTool\\app.log，
  可在「设置 → 操作记录」查看最近 100 条，便于事后追溯。
"""
from PySide6.QtWidgets import (
    QDialog, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton, QVBoxLayout,
)

from tool_log import read_action_log, log_action  # noqa: F401


def danger_confirm(parent, title: str, message: str, tag: str = "ui",
                   action: str = "") -> bool:
    """统一危险操作确认；确认时写入操作记录并返回 True，否则返回 False。"""
    from PySide6.QtWidgets import QMessageBox
    from tool_log import log_action as _log
    ans = QMessageBox.warning(
        parent, title, message,
        QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
    ok = ans == QMessageBox.Yes
    if ok:
        _log(tag, action or title, message)
    return ok


class ActionLogDialog(QDialog):
    """操作记录查看弹窗（只读，支持复制）。"""

    def __init__(self, parent=None, limit: int = 100):
        super().__init__(parent)
        self.setWindowTitle("操作记录")
        self.resize(780, 460)
        v = QVBoxLayout(self)
        v.addWidget(QLabel(
            "以下为已确认的高风险操作记录（本机日志，默认最多显示最近 100 条）："))
        self.view = QPlainTextEdit()
        self.view.setReadOnly(True)
        lines = read_action_log(limit)
        self.view.setPlainText("\n".join(lines) if lines else "（暂无操作记录）")
        v.addWidget(self.view, 1)
        row = QHBoxLayout()
        row.addStretch(1)
        copy = QPushButton("复制全部")
        copy.clicked.connect(self.view.selectAll)
        copy.clicked.connect(self.view.copy)
        close = QPushButton("关闭")
        close.clicked.connect(self.accept)
        row.addWidget(copy)
        row.addWidget(close)
        v.addLayout(row)
