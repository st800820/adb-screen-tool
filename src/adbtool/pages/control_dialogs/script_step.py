# -*- coding: utf-8 -*-
"""自动化脚本单步编辑框（v1.20.0 从 control.py 拆出）。"""
from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import (
    QComboBox, QDialog, QHBoxLayout, QLabel, QLineEdit, QMessageBox,
    QPlainTextEdit, QPushButton, QSpinBox, QStackedWidget, QVBoxLayout, QWidget,
)


class _ScriptLog(QObject):
    """脚本回放进度中继：Worker 线程 emit → UI 线程槽（自动排队连接）。"""

    event = Signal(object)


class ScriptStepDialog(QDialog):
    """单步编辑框：选步骤类型并填写参数（「插入步骤…」「编辑…」共用）。"""

    KEY_CODES = (
        "DPAD_UP", "DPAD_DOWN", "DPAD_LEFT", "DPAD_RIGHT", "DPAD_CENTER", "ENTER",
        "BACK", "HOME", "MENU", "APP_SWITCH", "DEL",
        "VOLUME_UP", "VOLUME_DOWN", "VOLUME_MUTE", "POWER",
        "MEDIA_PLAY_PAUSE", "MEDIA_NEXT", "MEDIA_PREVIOUS", "MEDIA_REWIND",
        "MEDIA_FAST_FORWARD", "KEYCODE_WAKEUP", "KEYCODE_SLEEP",
    )

    def __init__(self, parent=None, step=None):
        from macro_script import CONDITION_CHECKS, OP_LABELS
        super().__init__(parent)
        self.result_step = None
        self.setWindowTitle("编辑步骤" if step else "插入步骤")
        self.setMinimumWidth(500)
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)

        op_row = QHBoxLayout()
        lab = QLabel("步骤类型")
        lab.setObjectName("FieldLabel")
        op_row.addWidget(lab)
        self.cmb_op = QComboBox()
        for key, label in OP_LABELS.items():
            self.cmb_op.addItem(label, key)
        op_row.addWidget(self.cmb_op, 1)
        root.addLayout(op_row)

        self.stack = QStackedWidget()
        self._pages = {}

        # key
        w = QWidget()
        f = QHBoxLayout(w)
        f.setContentsMargins(0, 0, 0, 0)
        f.setSpacing(8)
        f.addWidget(QLabel("按键码"))
        self.cmb_key = QComboBox()
        self.cmb_key.setEditable(True)
        self.cmb_key.addItems(self.KEY_CODES)
        f.addWidget(self.cmb_key, 1)
        f.addWidget(QLabel("间隔 ms"))
        self.spin_gap = QSpinBox()
        self.spin_gap.setRange(0, 60000)
        self.spin_gap.setSingleStep(50)
        self.spin_gap.setValue(250)
        f.addWidget(self.spin_gap)
        self._add_page("key", w)

        # text
        w = QWidget()
        f = QHBoxLayout(w)
        f.setContentsMargins(0, 0, 0, 0)
        f.setSpacing(8)
        f.addWidget(QLabel("文本"))
        self.edit_text = QLineEdit()
        self.edit_text.setObjectName("FieldInput")
        self.edit_text.setPlaceholderText("仅英文数字与符号（adb input text 不支持中文）")
        f.addWidget(self.edit_text, 1)
        self._add_page("text", w)

        # wait
        w = QWidget()
        f = QHBoxLayout(w)
        f.setContentsMargins(0, 0, 0, 0)
        f.setSpacing(8)
        f.addWidget(QLabel("等待时长"))
        self.spin_wait = QSpinBox()
        self.spin_wait.setRange(0, 3600000)
        self.spin_wait.setSingleStep(100)
        self.spin_wait.setValue(1000)
        self.spin_wait.setSuffix(" ms")
        f.addWidget(self.spin_wait)
        f.addStretch(1)
        self._add_page("wait", w)

        # tap
        w = QWidget()
        f = QHBoxLayout(w)
        f.setContentsMargins(0, 0, 0, 0)
        f.setSpacing(8)
        f.addWidget(QLabel("X"))
        self.spin_tx = QSpinBox()
        self.spin_tx.setRange(0, 100000)
        f.addWidget(self.spin_tx)
        f.addWidget(QLabel("Y"))
        self.spin_ty = QSpinBox()
        self.spin_ty.setRange(0, 100000)
        f.addWidget(self.spin_ty)
        f.addStretch(1)
        self._add_page("tap", w)

        # swipe
        w = QWidget()
        f = QHBoxLayout(w)
        f.setContentsMargins(0, 0, 0, 0)
        f.setSpacing(6)
        self._sw_spins = []
        for name in ("x1", "y1", "x2", "y2"):
            f.addWidget(QLabel(name.upper()))
            sp = QSpinBox()
            sp.setRange(0, 100000)
            sp.setFixedWidth(76)
            f.addWidget(sp)
            self._sw_spins.append(sp)
        f.addWidget(QLabel("时长 ms"))
        self.spin_sms = QSpinBox()
        self.spin_sms.setRange(10, 60000)
        self.spin_sms.setSingleStep(50)
        self.spin_sms.setValue(300)
        self.spin_sms.setFixedWidth(80)
        f.addWidget(self.spin_sms)
        self._add_page("swipe", w)

        # launch
        w = QWidget()
        f = QHBoxLayout(w)
        f.setContentsMargins(0, 0, 0, 0)
        f.setSpacing(8)
        f.addWidget(QLabel("包名"))
        self.edit_pkg = QLineEdit()
        self.edit_pkg.setObjectName("FieldInput")
        self.edit_pkg.setPlaceholderText("com.example.app")
        f.addWidget(self.edit_pkg, 1)
        self._add_page("launch", w)

        # screenshot
        w = QWidget()
        f = QHBoxLayout(w)
        f.setContentsMargins(0, 0, 0, 0)
        f.setSpacing(8)
        f.addWidget(QLabel("文件名前缀"))
        self.edit_shot = QLineEdit()
        self.edit_shot.setObjectName("FieldInput")
        self.edit_shot.setPlaceholderText("留空自动命名 step01；保存到 <保存目录>/script_shots")
        f.addWidget(self.edit_shot, 1)
        self._add_page("screenshot", w)

        # condition
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(6)
        r1 = QHBoxLayout()
        r1.addWidget(QLabel("检查"))
        self.cmb_check = QComboBox()
        for key, label in CONDITION_CHECKS:
            self.cmb_check.addItem(label, key)
        r1.addWidget(self.cmb_check, 1)
        v.addLayout(r1)
        r2 = QHBoxLayout()
        r2.addWidget(QLabel("期望值"))
        self.edit_value = QLineEdit()
        self.edit_value.setObjectName("FieldInput")
        self.edit_value.setPlaceholderText("Activity 关键字 / 包名 / 屏幕上出现的文本")
        r2.addWidget(self.edit_value, 1)
        v.addLayout(r2)
        r3 = QHBoxLayout()
        r3.addWidget(QLabel("超时 ms"))
        self.spin_timeout = QSpinBox()
        self.spin_timeout.setRange(0, 600000)
        self.spin_timeout.setSingleStep(500)
        self.spin_timeout.setValue(5000)
        r3.addWidget(self.spin_timeout)
        r3.addWidget(QLabel("轮询间隔 ms"))
        self.spin_interval = QSpinBox()
        self.spin_interval.setRange(50, 10000)
        self.spin_interval.setSingleStep(50)
        self.spin_interval.setValue(500)
        r3.addWidget(self.spin_interval)
        r3.addStretch(1)
        v.addLayout(r3)
        r4 = QHBoxLayout()
        r4.addWidget(QLabel("超时处理"))
        self.cmb_on_timeout = QComboBox()
        self.cmb_on_timeout.addItem("中止脚本", "abort")
        self.cmb_on_timeout.addItem("继续下一步", "continue")
        r4.addWidget(self.cmb_on_timeout, 1)
        v.addLayout(r4)
        self._add_page("condition", w)

        # setvar（v1.25）
        w = QWidget()
        f = QHBoxLayout(w)
        f.setContentsMargins(0, 0, 0, 0)
        f.setSpacing(8)
        f.addWidget(QLabel("变量名"))
        self.edit_var_name = QLineEdit()
        self.edit_var_name.setObjectName("FieldInput")
        self.edit_var_name.setPlaceholderText("例如 pkg / idx（字母或下划线开头）")
        f.addWidget(self.edit_var_name, 1)
        f.addWidget(QLabel("变量值"))
        self.edit_var_value = QLineEdit()
        self.edit_var_value.setObjectName("FieldInput")
        self.edit_var_value.setPlaceholderText("可引用 ${其它变量}，最多 200 字符")
        f.addWidget(self.edit_var_value, 1)
        self._add_page("setvar", w)

        # loop（v1.25）：子步骤以 JSON 数组编辑，保存前统一 normalize_step 校验
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(6)
        r1 = QHBoxLayout()
        r1.addWidget(QLabel("循环次数"))
        self.spin_times = QSpinBox()
        self.spin_times.setRange(1, 100)
        self.spin_times.setValue(2)
        r1.addWidget(self.spin_times)
        r1.addWidget(QLabel("每轮失败重试"))
        self.spin_retry = QSpinBox()
        self.spin_retry.setRange(0, 5)
        self.spin_retry.setValue(0)
        r1.addWidget(self.spin_retry)
        r1.addWidget(QLabel("失败处理"))
        self.cmb_loop_fail = QComboBox()
        self.cmb_loop_fail.addItem("中止脚本", "abort")
        self.cmb_loop_fail.addItem("继续下一轮", "continue")
        self.cmb_loop_fail.addItem("跳出循环", "break")
        r1.addWidget(self.cmb_loop_fail, 1)
        v.addLayout(r1)
        v.addWidget(QLabel("子步骤（JSON 数组，例如 [{\"op\": \"tap\", \"x\": 100, \"y\": 200}]）"))
        self.edit_loop_body = QPlainTextEdit()
        self.edit_loop_body.setMaximumHeight(110)
        self.edit_loop_body.setPlaceholderText('[{"op": "wait", "ms": 500}]')
        v.addWidget(self.edit_loop_body)
        self._add_page("loop", w)

        root.addWidget(self.stack)
        btns = QHBoxLayout()
        btns.addStretch(1)
        ok = QPushButton("确定")
        ok.setObjectName("PrimaryButton")
        ok.clicked.connect(self.accept)
        cancel = QPushButton("取消")
        cancel.setObjectName("GhostButton")
        cancel.clicked.connect(self.reject)
        btns.addWidget(ok)
        btns.addWidget(cancel)
        root.addLayout(btns)
        self.cmb_op.currentIndexChanged.connect(self._sync_stack)
        if step:
            self._load(step)
        self._sync_stack()

    def _add_page(self, op, widget):
        self._pages[op] = self.stack.count()
        self.stack.addWidget(widget)

    def _sync_stack(self, *_):
        op = self.cmb_op.currentData()
        self.stack.setCurrentIndex(self._pages.get(op, 0))

    def _load(self, step):
        op = step.get("op")
        idx = self.cmb_op.findData(op)
        if idx < 0:
            return
        self.cmb_op.setCurrentIndex(idx)
        if op == "key":
            self.cmb_key.setCurrentText(str(step.get("code", "")))
            self.spin_gap.setValue(int(step.get("gap", 250)))
        elif op == "text":
            self.edit_text.setText(str(step.get("text", "")))
        elif op == "wait":
            self.spin_wait.setValue(int(step.get("ms", 1000)))
        elif op == "tap":
            self.spin_tx.setValue(int(step.get("x", 0)))
            self.spin_ty.setValue(int(step.get("y", 0)))
        elif op == "swipe":
            for sp, key in zip(self._sw_spins, ("x1", "y1", "x2", "y2")):
                sp.setValue(int(step.get(key, 0)))
            self.spin_sms.setValue(int(step.get("ms", 300)))
        elif op == "launch":
            self.edit_pkg.setText(str(step.get("pkg", "")))
        elif op == "screenshot":
            self.edit_shot.setText(str(step.get("name", "")))
        elif op == "condition":
            ci = self.cmb_check.findData(step.get("check", "activity_contains"))
            if ci >= 0:
                self.cmb_check.setCurrentIndex(ci)
            self.edit_value.setText(str(step.get("value", "")))
            self.spin_timeout.setValue(int(step.get("timeout_ms", 5000)))
            self.spin_interval.setValue(int(step.get("interval_ms", 500)))
            oi = self.cmb_on_timeout.findData(step.get("on_timeout", "abort"))
            if oi >= 0:
                self.cmb_on_timeout.setCurrentIndex(oi)
        elif op == "setvar":
            self.edit_var_name.setText(str(step.get("name", "")))
            self.edit_var_value.setText(str(step.get("value", "")))
        elif op == "loop":
            self.spin_times.setValue(int(step.get("times", 1)))
            self.spin_retry.setValue(int(step.get("retry", 0)))
            fi = self.cmb_loop_fail.findData(step.get("on_fail", "abort"))
            if fi >= 0:
                self.cmb_loop_fail.setCurrentIndex(fi)
            import json
            self.edit_loop_body.setPlainText(
                json.dumps(step.get("steps") or [], ensure_ascii=False, indent=2))

    def _raw(self):
        op = self.cmb_op.currentData()
        if op == "key":
            return {"op": "key", "code": self.cmb_key.currentText().strip(),
                    "gap": self.spin_gap.value()}
        if op == "text":
            return {"op": "text", "text": self.edit_text.text()}
        if op == "wait":
            return {"op": "wait", "ms": self.spin_wait.value()}
        if op == "tap":
            return {"op": "tap", "x": self.spin_tx.value(), "y": self.spin_ty.value()}
        if op == "swipe":
            x1, y1, x2, y2 = (sp.value() for sp in self._sw_spins)
            return {"op": "swipe", "x1": x1, "y1": y1, "x2": x2, "y2": y2,
                    "ms": self.spin_sms.value()}
        if op == "launch":
            return {"op": "launch", "pkg": self.edit_pkg.text().strip()}
        if op == "screenshot":
            return {"op": "screenshot", "name": self.edit_shot.text().strip()}
        if op == "condition":
            return {"op": "condition", "check": self.cmb_check.currentData(),
                    "value": self.edit_value.text().strip(),
                    "timeout_ms": self.spin_timeout.value(),
                    "interval_ms": self.spin_interval.value(),
                    "on_timeout": self.cmb_on_timeout.currentData()}
        if op == "setvar":
            return {"op": "setvar", "name": self.edit_var_name.text().strip(),
                    "value": self.edit_var_value.text()}
        if op == "loop":
            import json
            return {"op": "loop", "times": self.spin_times.value(),
                    "retry": self.spin_retry.value(),
                    "on_fail": self.cmb_loop_fail.currentData(),
                    "steps": json.loads(self.edit_loop_body.toPlainText() or "[]")}
        return {"op": op}

    def accept(self):
        from macro_script import ScriptError, normalize_step
        try:
            self.result_step = normalize_step(self._raw(), 0)
        except ScriptError as exc:
            QMessageBox.warning(self, "步骤不合法", str(exc))
            return
        except ValueError as exc:
            QMessageBox.warning(self, "子步骤 JSON 不合法", str(exc))
            return
        super().accept()

