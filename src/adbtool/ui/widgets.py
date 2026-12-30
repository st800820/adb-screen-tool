# -*- coding: utf-8 -*-
"""通用控件：页面头、卡片、徽标、分段输入、仪表环、图表、可排序表项等。"""

import math
import re
import datetime

from PySide6.QtCore import (
    Qt, QTimer, Signal, QThreadPool, QRectF, QPointF, QTime,
)
from PySide6.QtGui import (
    QPainter, QPen, QColor, QFont, QPainterPath, QBrush, QFontMetrics, QPolygonF,
)
from PySide6.QtWidgets import (
    QApplication, QWidget, QLabel, QPushButton, QLineEdit, QSpinBox, QVBoxLayout, QHBoxLayout,
    QListWidget, QTableWidgetItem, QMessageBox, QFrame, QSizePolicy, QDialog, QAbstractSpinBox,
    QCalendarWidget, QTimeEdit, QDialogButtonBox,
)

from ..core.adb import Worker, _keep
from ..core.constants import DEFAULT_IP_PREFIX
from .theme import TOK_SPACE, _CHIP_DARK, _app_is_dark


# ---------------------------------------------------------------- 通用组件

def hline():
    f = QFrame()
    f.setFrameShape(QFrame.HLine)
    f.setStyleSheet("color:#E3E8EF;")
    return f


class PageHeader(QWidget):
    """统一页头：左侧大标题 + 英文副标题，右侧页面级动作按钮。"""

    def __init__(self, title, subtitle="", parent=None):
        super().__init__(parent)
        self.setObjectName("PageHeader")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(18, 14, 18, 8)
        lay.setSpacing(10)
        col = QVBoxLayout()
        col.setSpacing(1)
        self.title_label = QLabel(title)
        self.title_label.setObjectName("PageTitle")
        col.addWidget(self.title_label)
        self.subtitle_label = QLabel(subtitle)
        self.subtitle_label.setObjectName("PageSubtitle")
        if not subtitle:
            self.subtitle_label.setVisible(False)
        col.addWidget(self.subtitle_label)
        lay.addLayout(col)
        lay.addStretch(1)
        self.actions = QHBoxLayout()
        self.actions.setSpacing(8)
        lay.addLayout(self.actions)

    def add_action(self, w):
        self.actions.addWidget(w)
        return w


class EmptyState(QFrame):
    """空状态占位：一句话引导 + 可选说明与操作按钮。"""

    def __init__(self, text, hint="", action=None, action_text="", parent=None):
        super().__init__(parent)
        self.setObjectName("EmptyState")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 18, 18, 18)
        lay.setSpacing(6)
        self._title = QLabel(text)
        self._title.setObjectName("EmptyTitle")
        self._title.setAlignment(Qt.AlignCenter)
        self._title.setWordWrap(True)
        self._hint = QLabel(hint)
        self._hint.setObjectName("EmptyHint")
        self._hint.setAlignment(Qt.AlignCenter)
        self._hint.setWordWrap(True)
        self._hint.setVisible(bool(hint))
        lay.addStretch(1)
        lay.addWidget(self._title)
        lay.addWidget(self._hint)
        if action is not None and action_text:
            b = QPushButton(action_text)
            b.setObjectName("GhostButton")
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(action)
            lay.addWidget(b, 0, Qt.AlignHCenter)
        lay.addStretch(1)

    def set_text(self, text, hint=""):
        self._title.setText(text)
        self._hint.setText(hint)
        self._hint.setVisible(bool(hint))


class CollapsibleSection(QWidget):
    """可折叠分组：标题按钮 + 内容容器，默认收起，展开时才占高度。"""

    def __init__(self, title, expanded=False, parent=None):
        super().__init__(parent)
        self._title = title
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        self.btn = QPushButton()
        self.btn.setObjectName("CollapseButton")
        self.btn.setCursor(Qt.PointingHandCursor)
        self.btn.setCheckable(True)
        self.btn.setChecked(bool(expanded))
        self.btn.clicked.connect(self._apply)
        lay.addWidget(self.btn)
        self.body = QWidget()
        self.bl = QVBoxLayout(self.body)
        self.bl.setContentsMargins(0, 2, 0, 0)
        self.bl.setSpacing(8)
        lay.addWidget(self.body)
        self._apply(bool(expanded))

    def _apply(self, _checked=None):
        on = self.btn.isChecked()
        # 用 YaHei 真正带字形的 ►/▼：▸/▾/▶ 在雅黑里是豆腐块
        self.btn.setText(("▼  " if on else "►  ") + self._title)
        self.body.setVisible(on)

    def add(self, w, stretch=0):
        self.bl.addWidget(w, stretch)
        return w

    def add_layout(self, layout):
        self.bl.addLayout(layout)
        return layout

    def set_expanded(self, on: bool):
        self.btn.setChecked(bool(on))
        self._apply()


def add_page_header(page, title, subtitle=""):
    """给页面加统一页头（固定顶部），返回内容区 QVBoxLayout。"""
    outer = QVBoxLayout(page)
    outer.setContentsMargins(0, 0, 0, 0)
    outer.setSpacing(0)
    header = PageHeader(title, subtitle)
    outer.addWidget(header)
    body = QWidget()
    bl = QVBoxLayout(body)
    bl.setContentsMargins(16, 8, 16, 16)
    bl.setSpacing(TOK_SPACE)
    outer.addWidget(body, 1)
    page._page_header = header
    return bl


class Card(QFrame):
    """白色圆角卡片容器。标题可挂右侧控件（如「刷新」按钮）。"""

    def __init__(self, title="", parent=None):
        super().__init__(parent)
        self.setObjectName("Card")
        self.v = QVBoxLayout(self)
        self.v.setContentsMargins(16, 14, 16, 14)
        self.v.setSpacing(10)
        self.title_row = None
        if title:
            row = QHBoxLayout()
            row.setSpacing(8)
            t = QLabel(title)
            t.setObjectName("CardTitle")
            row.addWidget(t)
            row.addStretch(1)
            self.v.addLayout(row)
            self.title_label = t
            self.title_row = row

    def add_title_widget(self, w):
        """把控件放到标题行右侧（标题与操作同行，省一行高度）。"""
        if self.title_row is not None:
            self.title_row.addWidget(w)
        return w

    def add(self, w, stretch=0):
        self.v.addWidget(w, stretch)
        return w

    def add_layout(self, layout):
        self.v.addLayout(layout)
        return layout


class CopyChip(QLabel):
    """可点击复制的状态胶囊：点击即把内部值写入剪贴板。"""

    def __init__(self, text="", color="#6B7280", bg="#EEF1F6", parent=None):
        super().__init__(text, parent)
        self.setObjectName("StatusChip")
        self._copy_value = ""
        self._notifier = None
        self._color, self._bg = color, bg
        self.setCursor(Qt.PointingHandCursor)
        self.set_color(color, bg)
        self.setAlignment(Qt.AlignCenter)

    def set_color(self, color, bg):
        self._color, self._bg = color, bg
        self._apply_color()

    def _apply_color(self):
        c, b = self._color, self._bg
        if _app_is_dark():
            c, b = _CHIP_DARK.get((c, b), (c, b))
        self.setStyleSheet(
            f"#StatusChip{{background:{b};color:{c};border-radius:11px;"
            f"padding:3px 12px;font-size:12px;font-weight:600;}}"
        )

    def set_state(self, text, kind="idle"):
        m = {"idle": ("#6B7280", "#EEF1F6"), "busy": ("#D97706", "#FEF3C7"),
             "ok": ("#15803D", "#DCFCE7"), "err": ("#B91C1C", "#FEE2E2")}
        c, b = m.get(kind, m["idle"])
        self.setText(text)
        self.set_color(c, b)

    def set_notifier(self, fn):
        """点击复制后的轻提示（不阻塞操作，不弹窗）。"""
        self._notifier = fn

    def set_copy_value(self, value, tip=""):
        self._copy_value = value or ""
        if self._copy_value:
            self.setToolTip(tip or f"点击复制：{self._copy_value}")
        else:
            self.setToolTip("")

    def mousePressEvent(self, e):
        if self._copy_value:
            QApplication.clipboard().setText(self._copy_value)
            if self._notifier:
                self._notifier(f"已复制：{self._copy_value}")
        super().mousePressEvent(e)


def version_tuple(text):
    """把 v1.8.0 / 1.8 这类版本号转成可比较的元组。"""
    nums = re.findall(r"\d+", text or "")
    return tuple(int(x) for x in nums[:3]) if nums else (0,)


class StatusChip(QLabel):
    """右上角状态标签（可切换颜色）。"""

    def __init__(self, text="", color="#6B7280", bg="#EEF1F6", parent=None):
        super().__init__(text, parent)
        self.setObjectName("StatusChip")
        self.set_color(color, bg)
        self.setAlignment(Qt.AlignCenter)
        self._fit()

    def set_color(self, color, bg):
        self._color, self._bg = color, bg
        self._apply_color()

    def _apply_color(self):
        c, b = self._color, self._bg
        if _app_is_dark():
            c, b = _CHIP_DARK.get((c, b), (c, b))
        self.setStyleSheet(
            f"#StatusChip{{background:{b};color:{c};border-radius:11px;"
            f"padding:3px 12px;font-size:12px;font-weight:600;}}"
        )

    def _fit(self):
        """按文本宽度自适应，避免长文本被裁切。"""
        fm = QFontMetrics(QFont("Microsoft YaHei UI", 9))
        self.setMinimumWidth(fm.horizontalAdvance(self.text()) + 30)
        self.setMaximumWidth(fm.horizontalAdvance(self.text()) + 30)

    def set_state(self, text, kind="idle"):
        m = {
            "idle": ("#6B7280", "#EEF1F6"),
            "busy": ("#D97706", "#FEF3C7"),
            "ok": ("#15803D", "#DCFCE7"),
            "err": ("#B91C1C", "#FEE2E2"),
        }
        c, b = m.get(kind, m["idle"])
        self.setText(text)
        self.set_color(c, b)
        self._fit()


class Banner(QLabel):
    """全局提示条。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Banner")
        self.setWordWrap(True)
        self.setVisible(False)

    def show_msg(self, text, kind="ok", msec=6000):
        """显示提示条；配色由 QSS 的 #Banner[kind=...] 决定，随主题自动切换。"""
        self.setText(text)
        self.setProperty("kind", kind if kind in ("ok", "err", "busy", "info") else "info")
        st = self.style()
        st.unpolish(self)
        st.polish(self)
        self.setVisible(True)
        if msec:
            QTimer.singleShot(msec, self.hide)

    def hide(self):
        self.setVisible(False)


class SegmentBoxes(QWidget):
    """Windows 网络设置风格的分段数字输入（段数可配）。

    每段一个只允许数字的方框，中间以圆点分隔；输满 3 位自动跳到下一段，
    退格时空段回退到上一段。可被顶部的 IP 输入与扫描页的网段前缀复用。
    """

    def __init__(self, count=4, seg_width=52, parent=None):
        super().__init__(parent)
        self.count = count
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)
        self._lay = lay
        self.boxes = []
        for i in range(count):
            if i:
                dot = QLabel(".")
                dot.setObjectName("IPDot")
                lay.addWidget(dot)
            box = QLineEdit()
            box.setObjectName("IPBox")
            box.setFixedWidth(seg_width)
            box.setAlignment(Qt.AlignCenter)
            box.setMaxLength(3)
            box.textChanged.connect(lambda t, b=box: self._on_text(b))
            box.installEventFilter(self)
            lay.addWidget(box)
            self.boxes.append(box)

    # --- 事件 ---
    def eventFilter(self, obj, event):
        from PySide6.QtCore import QEvent
        if event.type() == QEvent.KeyPress:
            if event.key() == Qt.Key_Backspace:
                idx = self.boxes.index(obj) if obj in self.boxes else -1
                if idx >= 0 and not obj.text():
                    if idx > 0:
                        prev = self.boxes[idx - 1]
                        prev.setFocus()
                        prev.selectAll()
                        return True
            if event.key() in (Qt.Key_Up, Qt.Key_Down):
                return True
        return super().eventFilter(obj, event)

    def _on_text(self, box):
        digits = "".join(ch for ch in box.text() if ch.isdigit())
        if digits != box.text():
            box.blockSignals(True)
            box.setText(digits)
            box.blockSignals(False)
        if len(digits) > 3:
            box.blockSignals(True)
            box.setText(digits[:3])
            box.blockSignals(False)
            digits = digits[:3]
        idx = self.boxes.index(box)
        if len(digits) == 3 and idx < self.count - 1:
            self.boxes[idx + 1].setFocus()
            self.boxes[idx + 1].selectAll()

    # --- 值 ---
    def parts(self):
        return [b.text().strip() for b in self.boxes]

    def value(self) -> str:
        parts = self.parts()
        if not all(parts):
            return ""
        return ".".join(parts)

    def set_value(self, ip: str):
        parts = ip.replace(":", ".").split(".")
        for i in range(self.count):
            self.boxes[i].setText(parts[i] if i < len(parts) else "")

    def is_valid(self) -> bool:
        v = self.value()
        if not v:
            return False
        for p in v.split("."):
            if not p.isdigit() or not (0 <= int(p) <= 255):
                return False
        return True


class SegmentIPInput(SegmentBoxes):
    """顶部分段式 IP + 端口输入（前两段默认 192.168）。"""

    def __init__(self, parent=None):
        super().__init__(4, 52, parent)
        self._lay.addSpacing(10)
        self.port = QSpinBox()
        self.port.setRange(1, 65535)
        self.port.setValue(5555)
        self.port.setFixedWidth(76)
        self.port.setAlignment(Qt.AlignCenter)
        self.port.setButtonSymbols(QAbstractSpinBox.NoButtons)
        self.port.setObjectName("IPBox")
        self._lay.addWidget(self.port)
        self.set_prefix(DEFAULT_IP_PREFIX[0], DEFAULT_IP_PREFIX[1])

    def set_prefix(self, a, b):
        self.boxes[0].setText(a)
        self.boxes[1].setText(b)

    def port_value(self) -> int:
        return self.port.value()


class SegmentPrefixInput(SegmentBoxes):
    """网段前缀分段输入（三段，如 192 . 168 . 76）。"""

    def __init__(self, parent=None):
        super().__init__(3, 54, parent)

    def prefix(self) -> str:
        p = self.parts()
        return ".".join(p) if all(p) else ""


class DateTimeDialog(QDialog):
    """日历 + 时间编辑器的组合对话框。

    比直接使用 QDateTimeEdit 更直观：年月日用日历网格点选，
    时分秒用独立的时间编辑器微调。
    """

    def __init__(self, value: datetime.datetime, parent=None):
        super().__init__(parent)
        self.setWindowTitle("选择日期与时间")
        self.setModal(True)
        self.resize(360, 430)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 14, 14, 14)
        lay.setSpacing(10)

        self.cal = QCalendarWidget(self)
        self.cal.setGridVisible(True)
        self.cal.setSelectedDate(value.date())
        lay.addWidget(self.cal, 1)

        trow = QHBoxLayout()
        tl = QLabel("时间")
        tl.setObjectName("FieldLabel")
        self.time_edit = QTimeEdit(QTime(value.hour, value.minute, value.second), self)
        self.time_edit.setDisplayFormat("HH:mm:ss")
        self.time_edit.setObjectName("FieldInput")
        trow.addWidget(tl)
        trow.addWidget(self.time_edit, 1)
        lay.addLayout(trow)

        quick = QHBoxLayout()
        for text, delta in (("+1 分钟", 60), ("+10 分钟", 600),
                            ("+1 小时", 3600), ("+1 天", 86400)):
            b = QPushButton(text)
            b.setObjectName("GhostButton")
            b.clicked.connect(lambda _=False, d=delta: self._shift(d))
            quick.addWidget(b)
        quick.addStretch(1)
        lay.addLayout(quick)

        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.button(QDialogButtonBox.Ok).setText("确定")
        btns.button(QDialogButtonBox.Cancel).setText("取消")
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)

    def _shift(self, seconds):
        cur = self.value() + datetime.timedelta(seconds=seconds)
        self.cal.setSelectedDate(cur.date())
        self.time_edit.setTime(cur.time())

    def value(self) -> datetime.datetime:
        return datetime.datetime.combine(
            self.cal.selectedDate().toPython(), self.time_edit.time().toPython())


class DateTimePicker(QWidget):
    """日期时间选择控件：只读输入框 + 「选择」按钮弹出日历。

    用于录制开始 / 结束时间等场景，一处组件可多处复用，
    也便于统一持久化（直接读写 datetime 对象）。
    """

    def __init__(self, value=None, parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        self.edit = QLineEdit()
        self.edit.setObjectName("FieldInput")
        self.edit.setReadOnly(True)
        self.edit.setAlignment(Qt.AlignCenter)
        lay.addWidget(self.edit, 1)
        self.btn = QPushButton("选择")
        self.btn.setObjectName("GhostButton")
        self.btn.setCursor(Qt.PointingHandCursor)
        self.btn.clicked.connect(self._open)
        lay.addWidget(self.btn)
        self._dt = value or datetime.datetime.now().replace(second=0, microsecond=0)
        self._sync()

    def _sync(self):
        self.edit.setText(self._dt.strftime("%Y-%m-%d %H:%M:%S"))

    def dateTime(self) -> datetime.datetime:
        return self._dt

    def setDateTime(self, dt: datetime.datetime):
        self._dt = dt
        self._sync()

    def _open(self):
        dlg = DateTimeDialog(self._dt, self)
        if dlg.exec() == QDialog.Accepted:
            self.setDateTime(dlg.value())


class Sparkline(QWidget):
    """轻量折线图（自绘，零第三方依赖）。"""

    def __init__(self, title="", color="#2563EB", unit="", ymax=100.0, parent=None):
        super().__init__(parent)
        self.title = title
        self.color = color
        self.unit = unit
        self.ymax = ymax
        self.data = []
        self.setMinimumHeight(150)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def set_data(self, values):
        self.data = list(values)[-120:]
        self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        dark = self.property("darkMode") is True or (
            QApplication.instance() and
            QApplication.instance().property("darkMode") is True)
        p.fillRect(0, 0, w, h,
                   QColor("#16202E" if dark else "#FFFFFF"))
        left, right, top, bottom = 42, w - 12, 34, h - 38
        # 网格
        p.setPen(QPen(QColor("#26364C" if dark else "#EDF1F6"), 1))
        for i in range(5):
            y = top + (bottom - top) * i / 4
            p.drawLine(left, int(y), right, int(y))
        # 标题
        p.setPen(QColor("#8FA3BD" if dark else "#6B7280"))
        p.setFont(QFont("Microsoft YaHei UI", 9))
        p.drawText(12, 22, self.title)
        ymax = (self.ymax if self.unit == "%" else
                max(self.ymax, max(self.data) * 1.15) if self.data else self.ymax)
        # 纵轴刻度
        p.setFont(QFont("Microsoft YaHei UI", 8))
        p.setPen(QColor("#7C90A8" if dark else "#9AA3AF"))
        p.drawText(4, top + 8, f"{ymax:.0f}")
        p.drawText(10, bottom + 4, "0")
        if len(self.data) > 1:
            vals = self.data
            span = right - left
            step = span / max(len(vals) - 1, 1)
            path = QPainterPath()
            for i, v in enumerate(vals):
                x = left + i * step
                y = bottom - (bottom - top) * (min(v / ymax, 1.0))
                if i == 0:
                    path.moveTo(x, y)
                else:
                    path.lineTo(x, y)
            fill = QPainterPath(path)
            fill.lineTo(left + (len(vals) - 1) * step, bottom)
            fill.lineTo(left, bottom)
            fill.closeSubpath()
            p.setPen(Qt.NoPen)
            p.setBrush(QBrush(QColor(self.color + "22")))
            p.drawPath(fill)
            p.setPen(QPen(QColor(self.color), 2))
            p.drawPath(path)


class MetricCard(QFrame):
    """性能指标卡。"""

    def __init__(self, title, unit="", color="#2563EB", parent=None):
        super().__init__(parent)
        self.setObjectName("MetricCard")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(2)
        t = QLabel(title)
        t.setObjectName("MetricName")
        lay.addWidget(t)
        self.value_label = QLabel("--")
        self.value_label.setObjectName("MetricValue")
        self.value_label.setStyleSheet(f"color:{color};")
        lay.addWidget(self.value_label)
        self.sub = QLabel(unit)
        self.sub.setObjectName("MetricSub")
        lay.addWidget(self.sub)

    def set_value(self, text, sub=""):
        self.value_label.setText(text)
        if sub:
            self.sub.setText(sub)


# ---------------------------------------------------------------- 页面基类

class BasePage(QWidget):
    def __init__(self, main):
        super().__init__()
        self.main = main
        self.adb = main.adb

    def require_device(self) -> bool:
        if not self.main.connected:
            QMessageBox.warning(self, "未连接设备", "请先在顶部输入 IP 并点击「连接」。")
            return False
        return True

    def worker(self, fn, on_done=None, on_fail=None):
        w = Worker(fn)
        _keep(self.main, w)
        if on_done:
            w.signals.done.connect(on_done)
        if on_fail:
            w.signals.fail.connect(on_fail)
        QThreadPool.globalInstance().start(w)
        return w


# ---------------------------------------------------------------- 应用管理页

class SortableItem(QTableWidgetItem):
    """带自定义排序键的表格单元格。

    QTableWidget 的表头排序最终调用的是单元格自身的 operator<，
    因此自定义排序必须落在 item 上（覆写 QTableWidget.lessThan 不生效）。
    sort_key 为 None 时退回按文本比较。
    """

    def __init__(self, text: str, sort_key=None):
        super().__init__(text)
        self.sort_key = sort_key

    def __lt__(self, other):
        if (self.sort_key is not None and isinstance(other, SortableItem)
                and other.sort_key is not None):
            return self.sort_key < other.sort_key
        return self.text() < other.text()


class DeviceCard(QFrame):
    """设备列表卡片：序列号 + 连接方式 + 状态徽章（对标开心电视助手设备列表）。

    在线设备可点击选中；当前设备以蓝色边框高亮。
    """

    clicked = Signal(str)

    BADGES = {
        "device": ("在线", "#15803D", "#DCFCE7"),
        "offline": ("离线", "#6B7280", "#EEF1F6"),
        "unauthorized": ("未授权", "#D97706", "#FEF3C7"),
    }

    def __init__(self, serial, state, current=False, parent=None, dark=False,
                 subtitle=""):
        super().__init__(parent)
        self.serial = serial
        self._online = state == "device"
        self.setObjectName("DeviceCardItem")
        c_bg = "#1B2735" if dark else "#FFFFFF"
        c_bg_cur = "#1E3A5F" if dark else "#EFF6FF"
        c_bg_hov = "#223046" if dark else "#F8FAFC"
        c_border = "#2E3F55" if dark else "#DCE3EC"
        c_text = "#F1F5F9" if dark else "#0F172A"
        c_sub = "#7C90A8" if dark else "#94A3B8"
        border = "2px solid #2563EB" if current else f"1px solid {c_border}"
        self.setStyleSheet(
            f"QFrame#DeviceCardItem{{background:{c_bg_cur if current else c_bg};"
            f"border:{border};border-radius:10px;}}"
            + (f"QFrame#DeviceCardItem:hover{{border-color:#2563EB;background:{c_bg_hov};}}"
               if self._online else ""))
        if self._online:
            self.setCursor(Qt.PointingHandCursor)
            self.setToolTip("点击选择该设备")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 10, 14, 10)
        lay.setSpacing(10)
        col = QVBoxLayout()
        col.setSpacing(2)
        name = QLabel(serial)
        name.setStyleSheet(
            f"font-weight:700;font-size:14px;color:{c_text};"
            "background:transparent;border:none;")
        sub = QLabel(subtitle or ("网络设备" if ":" in serial else "USB 设备"))
        sub.setStyleSheet(
            f"font-size:11px;color:{c_sub};background:transparent;border:none;")
        col.addWidget(name)
        col.addWidget(sub)
        lay.addLayout(col, 1)
        text, c, cb = self.BADGES.get(state, (state or "未知", "#6B7280", "#EEF1F6"))
        badge = QLabel(text)
        badge.setStyleSheet(
            f"background:{cb};color:{c};border-radius:10px;padding:3px 10px;"
            "font-size:11px;font-weight:600;border:none;")
        badge.setAlignment(Qt.AlignCenter)
        lay.addWidget(badge)

    def mouseReleaseEvent(self, e):
        if self._online and e.button() == Qt.LeftButton:
            self.clicked.emit(self.serial)
        super().mouseReleaseEvent(e)


class DeviceCardButton(QPushButton):
    """连接条右侧的设备卡片按钮：显示当前设备与状态，点击弹出设备列表。"""

    def __init__(self, parent=None):
        super().__init__("选择设备", parent)
        self.setObjectName("DeviceCard")
        self.setCursor(Qt.PointingHandCursor)
        self.setMinimumWidth(240)
        self.setFixedHeight(38)
        self.setToolTip("点击打开设备列表（卡片式选择）")

    def set_device(self, serial="", state="", count=0):
        if serial:
            tag = {"device": "在线", "offline": "离线",
                   "unauthorized": "未授权"}.get(state, state or "在线")
            self.setText(f"{serial}   ·   {tag}")
        elif count:
            self.setText(f"设备列表（{count} 台在线）")
        else:
            self.setText("选择设备")


class GlobalSearchPopup(QListWidget):
    """全局搜索结果浮层：随输入实时刷新，回车/点击激活第一项。"""

    result_picked = Signal(object)      # 携带 QListWidgetItem

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("SearchPopup")
        self.setWindowFlags(Qt.Popup | Qt.FramelessWindowHint)
        self.itemClicked.connect(self._emit_pick)
        self.itemActivated.connect(self._emit_pick)

    def _emit_pick(self, item):
        self.result_picked.emit(item)

    def popup_at(self, anchor_global_pos, min_width, n_results):
        self.setMinimumWidth(max(min_width, 300))
        self.setMaximumHeight(min(n_results * 34 + 10, 320))
        self.adjustSize()
        self.move(anchor_global_pos)
        if self.currentRow() < 0:
            self.setCurrentRow(0)
        self.show()
        self.raise_()


class RingGauge(QWidget):
    """环形仪表：百分比圆环 + 中央数值 + 底部标签。

    借鉴开心电视助手首页仪表盘（CPU/RAM/TEMP/ROM 四环），
    自绘不依赖字体符号，离屏渲染一致。
    """

    def __init__(self, label, color, parent=None):
        super().__init__(parent)
        self.label = label
        self.color = color
        self._v = 0.0
        self._text = "—"
        self.setMinimumSize(104, 116)

    def set_value(self, v, text=None):
        self._v = max(0.0, min(float(v), 100.0))
        self._text = text if text is not None else f"{self._v:.0f}%"
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        dark = self.property("darkMode") is True or (
            QApplication.instance() is not None and
            QApplication.instance().property("darkMode") is True)
        w, h = self.width(), self.height()
        side = min(w, h - 26)
        r = QRectF((w - side) / 2, 4, side, side)
        ring = r.adjusted(8, 8, -8, -8)
        pen = QPen(QColor("#26364C" if dark else "#E8EEF6"), 6, Qt.SolidLine, Qt.RoundCap)
        p.setPen(pen)
        p.drawArc(ring, 0, 360 * 16)
        if self._v > 0:
            pen.setColor(QColor(self.color))
            p.setPen(pen)
            # 从 12 点钟起顺时针填充（Qt 正角度为逆时针，负 span 即顺时针）
            p.drawArc(ring, 90 * 16, int(-360 * 16 * self._v / 100))
        p.setPen(QColor("#F1F5F9" if dark else "#111827"))
        f = p.font()
        f.setBold(True)
        f.setPixelSize(max(12, int(side * 0.20)))
        p.setFont(f)
        p.drawText(r, Qt.AlignCenter, self._text)
        f2 = p.font()
        f2.setBold(False)
        f2.setPixelSize(12)
        p.setFont(f2)
        p.setPen(QColor("#8FA3BD" if dark else "#64748B"))
        p.drawText(QRectF(0, r.bottom() + 2, w, 22), Qt.AlignCenter, self.label)
        p.end()


# ---------------------------------------------------------------- 远程控制页

class RoundRemote(QWidget):
    """圆形遥控盘：四向 + 中心 OK，支持点击与长按连发。

    以 QPainter 自绘，避免依赖字体符号；视觉上更接近真实遥控器。
    """

    key_pressed = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(190, 190)
        self.setCursor(Qt.PointingHandCursor)
        self._hover = ""
        self._pressed = ""
        self._timer = QTimer(self)
        self._timer.setInterval(150)
        self._timer.timeout.connect(self._repeat)
        self._armed = False

    def _hit(self, pos) -> str:
        k = self.width() / 300.0          # 视口按 300 设计，实际可缩小
        cx, cy = self.width() / 2, self.height() / 2
        dx, dy = pos.x() - cx, pos.y() - cy
        dist = math.hypot(dx, dy)
        if dist <= 48 * k:
            return "OK"
        if dist > 138 * k:
            return ""
        ang = math.degrees(math.atan2(dy, dx))
        if -135 <= ang < -45:
            return "UP"
        if -45 <= ang < 45:
            return "RIGHT"
        if 45 <= ang < 135:
            return "DOWN"
        return "LEFT"

    def mousePressEvent(self, e):
        hit = self._hit(e.position())
        if not hit:
            return
        self._pressed = hit
        self._hover = hit
        self._armed = hit != "OK"
        self.key_pressed.emit({"UP": "DPAD_UP", "DOWN": "DPAD_DOWN",
                               "LEFT": "DPAD_LEFT", "RIGHT": "DPAD_RIGHT",
                               "OK": "ENTER"}[hit])
        if self._armed:
            self._timer.start(420)
        self.update()

    def mouseMoveEvent(self, e):
        hit = self._hit(e.position())
        if hit != self._hover:
            self._hover = hit
            self.update()

    def mouseReleaseEvent(self, _e):
        self._pressed = ""
        self._armed = False
        self._timer.stop()
        self.update()

    def leaveEvent(self, _e):
        self._hover = ""
        self.update()

    def _repeat(self):
        if not self._armed or not self._pressed:
            self._timer.stop()
            return
        self._timer.setInterval(150)
        self.key_pressed.emit({"UP": "DPAD_UP", "DOWN": "DPAD_DOWN",
                               "LEFT": "DPAD_LEFT", "RIGHT": "DPAD_RIGHT"}[self._pressed])

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        # 统一按 300×300 的坐标系绘制，再整体缩放，缩小后线宽/字号等比变小
        p.scale(self.width() / 300.0, self.height() / 300.0)
        w = 300
        cx = cy = w / 2

        # 外圈：浅灰底盘 + 白色内盘
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#E8EDF4"))
        p.drawEllipse(QRectF(2, 2, w - 4, w - 4))
        p.setBrush(QColor("#FFFFFF"))
        p.drawEllipse(QRectF(18, 18, w - 36, w - 36))
        p.setPen(QPen(QColor("#DCE3EC"), 1))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(QRectF(18, 18, w - 36, w - 36))

        dirs = (
            ("UP", -90, "上"), ("RIGHT", 0, "右"),
            ("DOWN", 90, "下"), ("LEFT", 180, "左"),
        )
        for name, ang, _label in dirs:
            rad = math.radians(ang)
            bx = cx + math.cos(rad) * 88
            by = cy + math.sin(rad) * 88
            active = self._pressed == name or (not self._pressed and self._hover == name)
            bg = QColor("#DBEAFE") if active else QColor("#F4F7FB")
            p.setPen(QPen(QColor("#D5E0EF"), 1))
            p.setBrush(bg)
            p.drawEllipse(QPointF(bx, by), 34, 34)

            # 三角形箭头
            s = 10
            if name == "UP":
                tri = [QPointF(bx, by - s), QPointF(bx - s, by + s * .8),
                       QPointF(bx + s, by + s * .8)]
            elif name == "DOWN":
                tri = [QPointF(bx, by + s), QPointF(bx - s, by - s * .8),
                       QPointF(bx + s, by - s * .8)]
            elif name == "LEFT":
                tri = [QPointF(bx - s, by), QPointF(bx + s * .8, by - s),
                       QPointF(bx + s * .8, by + s)]
            else:
                tri = [QPointF(bx + s, by), QPointF(bx - s * .8, by - s),
                       QPointF(bx - s * .8, by + s)]
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#2563EB"))
            p.drawPolygon(QPolygonF(tri))

        # 中心 OK
        ok_active = self._pressed == "OK" or self._hover == "OK"
        p.setBrush(QColor("#1D4ED8") if ok_active else QColor("#2563EB"))
        p.setPen(Qt.NoPen)
        p.drawEllipse(QPointF(cx, cy), 46, 46)
        p.setPen(QColor("#FFFFFF"))
        f = QFont("Microsoft YaHei UI", 12, QFont.Bold)
        p.setFont(f)
        p.drawText(QRectF(cx - 46, cy - 46, 92, 92), Qt.AlignCenter, "OK")


class DpadButton(QPushButton):
    """遥控器方向键：用 QPainter 自绘三角形箭头。

    不依赖字体符号（◀ ▶ 在部分环境会显示为豆腐块）。
    """

    R = 11

    def __init__(self, direction: str, parent=None):
        super().__init__(parent)
        self.direction = direction
        self.setFixedSize(62, 62)
        self.setCursor(Qt.PointingHandCursor)
        self.setAutoRepeat(True)          # 长按连发
        self.setAutoRepeatDelay(420)
        self.setAutoRepeatInterval(160)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        rect = self.rect().adjusted(1, 1, -2, -2)
        if self.isDown():
            bg = QColor("#C3D6F5")
        elif self.underMouse():
            bg = QColor("#D7E3F8")
        else:
            bg = QColor("#E8EEF9")
        path = QPainterPath()
        path.addRoundedRect(rect, self.R, self.R)
        p.setPen(Qt.NoPen)
        p.setBrush(bg)
        p.drawPath(path)

        # 箭头三角形
        cx, cy = rect.center().x(), rect.center().y()
        s = 11
        if self.direction == "up":
            tri = QPolygonF([QPointF(cx, cy - s), QPointF(cx - s, cy + s * 0.8),
                              QPointF(cx + s, cy + s * 0.8)])
        elif self.direction == "down":
            tri = QPolygonF([QPointF(cx, cy + s), QPointF(cx - s, cy - s * 0.8),
                              QPointF(cx + s, cy - s * 0.8)])
        elif self.direction == "left":
            tri = QPolygonF([QPointF(cx - s, cy), QPointF(cx + s * 0.8, cy - s),
                              QPointF(cx + s * 0.8, cy + s)])
        else:
            tri = QPolygonF([QPointF(cx + s, cy), QPointF(cx - s * 0.8, cy - s),
                              QPointF(cx - s * 0.8, cy + s)])
        p.setBrush(QColor("#2563EB"))
        p.drawPolygon(tri)


class HoldRepeatButton(QPushButton):
    """长按连发按键（R-94）：按下立即触发一次，按住 delay_ms 后每 interval_ms 重发。

    Qt 原生 autoRepeat 的延迟/间隔由桌面环境决定且不可控，电视遥控场景需要
    稳定的 400ms / 120ms 节奏，因此用两个 QTimer 精确调度；松开、鼠标移出、
    控件隐藏或设备断连时立即停发，避免「按键卡住一直走」。
    """

    def __init__(self, text, press_cb, repeat_cb,
                 delay_ms=400, interval_ms=120, parent=None):
        super().__init__(text, parent)
        self._press_cb = press_cb
        self._repeat_cb = repeat_cb
        self._delay_ms = delay_ms
        self._interval_ms = interval_ms
        self._held = False
        self._delay = QTimer(self)
        self._delay.setSingleShot(True)
        self._delay.timeout.connect(self._start_repeat)
        self._repeat = QTimer(self)
        self._repeat.timeout.connect(self._fire_repeat)

    def _fire_repeat(self):
        # QTimer.stop() 不撤销已投递到事件队列的 QTimerEvent，
        # 因此回调必须再确认 _held，防止松开/切页后残留事件多打键。
        if self._held:
            self._repeat_cb()

    def _start_repeat(self):
        if not self._held:
            return
        self._repeat_cb()
        self._repeat.start(self._interval_ms)

    def stop_repeat(self):
        """立即停止连发（可重复调用）。"""
        self._held = False
        self._delay.stop()
        self._repeat.stop()

    def _begin(self):
        if self._held:
            return
        self._held = True
        self._press_cb()
        self._delay.start(self._delay_ms)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._begin()
        super().mousePressEvent(e)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.stop_repeat()
        super().mouseReleaseEvent(e)

    def mouseMoveEvent(self, e):
        if self._held and not self.rect().contains(e.position()):
            self.stop_repeat()
        super().mouseMoveEvent(e)

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Space, Qt.Key_Enter, Qt.Key_Return) and not e.isAutoRepeat():
            self._begin()
            return  # 不触发 clicked，避免首次按键发两次
        super().keyPressEvent(e)

    def keyReleaseEvent(self, e):
        if e.key() in (Qt.Key_Space, Qt.Key_Enter, Qt.Key_Return):
            self.stop_repeat()
            return
        super().keyReleaseEvent(e)

    def hideEvent(self, e):
        self.stop_repeat()
        super().hideEvent(e)
