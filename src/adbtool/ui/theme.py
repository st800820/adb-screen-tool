# -*- coding: utf-8 -*-
"""配色令牌、样式表（亮/暗）与字体引导。"""

import re

from pathlib import Path
from PySide6.QtWidgets import QApplication


# ---------------------------------------------------------------- 设计令牌（v1.17）

# 统一颜色 / 间距 / 圆角 / 字号：新代码一律引用令牌，避免散落 hex。
TOK_BG = "#F6F8FB"          # 页面底
TOK_CARD = "#FFFFFF"        # 卡片底
TOK_BORDER = "#E6EBF2"      # 边框
TOK_TEXT = "#0F172A"        # 标题 / 主文字
TOK_TEXT2 = "#475569"       # 次要正文
TOK_MUTED = "#94A3B8"       # 辅助 / 占位
TOK_PRIMARY = "#2563EB"     # 主按钮 / 选中 / 链接
TOK_OK = "#16A34A"
TOK_WARN = "#D97706"
TOK_DANGER = "#DC2626"
TOK_SPACE = 12              # 卡片间距
TOK_RADIUS = 12             # 卡片圆角
TOK_RADIUS_CTRL = 8         # 控件圆角


_CHIP_DARK = {
    # 浅色 (字, 底) -> 深色 (字, 底)，用于 StatusChip / CopyChip 内联着色的深色换算
    ("#6B7280", "#EEF1F6"): ("#A3B3C6", "#1B2735"),
    ("#D97706", "#FEF3C7"): ("#FBBF24", "#3A2A12"),
    ("#15803D", "#DCFCE7"): ("#4ADE80", "#12301F"),
    ("#B91C1C", "#FEE2E2"): ("#F87171", "#3A1A1A"),
    ("#475569", "#F1F5F9"): ("#94A3B8", "#1B2735"),
    ("#1D4ED8", "#DBEAFE"): ("#93C5FD", "#1E3A5F"),
}


def _app_is_dark():
    """当前是否深色模式（以 QApplication 的 darkMode 属性为准）。"""
    app = QApplication.instance()
    return bool(app is not None and app.property("darkMode") is True)


# ---------------------------------------------------------------- 样式表

STYLE_SHEET = """
* { font-family: "Microsoft YaHei UI", "Segoe UI", sans-serif; font-size: 13px; color:#1F2937; }
QMainWindow, QWidget#Central { background:#F6F8FB; }
QDialog { background:#FFFFFF; }

#HeaderBar { background:#FFFFFF; border-bottom:1px solid #E6EBF2; }
#AppTitle { color:#0F172A; font-size:16px; font-weight:700; }
#AppVer { color:#2563EB; background:#EFF6FF; border-radius:8px; padding:2px 8px; font-size:11px; font-weight:600; }
#AppMeta { color:#94A3B8; font-size:12px; }

#ConnBar { background:#FFFFFF; border-bottom:1px solid #E6EBF2; }
#Sidebar { background:#FFFFFF; border-right:1px solid #E6EBF2; }
#SideFoot { color:#94A3B8; font-size:11px; padding:0 12px; }
/* 滚动区透出页面底色：浅色不再一圈白边，深色不再露出系统白底 */
QScrollArea { background:transparent; border:none; }
QScrollArea > QWidget > QWidget { background:transparent; }

QListWidget#NavList { background:transparent; border:none; outline:none; padding:4px 6px; }
QListWidget#NavList::item {
    color:#475569; padding:7px 12px; margin:2px 4px; border-radius:8px;
    border-left:3px solid transparent;
}
QListWidget#NavList::item:hover { background:#F8FAFC; color:#0F172A; }
QListWidget#NavList::item:selected {
    background:#EFF6FF; color:#1D4ED8; font-weight:600; border-left:3px solid #2563EB;
}

/* 侧栏全局搜索 */
QLineEdit#SearchPopup, QListWidget#SearchPopup {
    background:#FFFFFF; border:1px solid #DCE3EC; border-radius:8px;
    selection-background-color:#EFF6FF; selection-color:#1D4ED8; padding:4px;
    font-size:13px;
}

/* 连接条设备卡片按钮 */
QPushButton#DeviceCard {
    background:#F8FAFC; border:1px solid #DCE3EC; border-radius:10px;
    padding:6px 14px; text-align:left; font-weight:600; color:#0F172A;
}
QPushButton#DeviceCard:hover { background:#EFF6FF; border-color:#2563EB; }
QPushButton#DeviceCard:pressed { background:#DBEAFE; }

QFrame#Card { background:#FFFFFF; border:1px solid #E6EBF2; border-radius:12px; }
QLabel#CardTitle { font-size:14px; font-weight:700; color:#0F172A; }

/* 页头与空状态（v1.17） */
#PageHeader { background:transparent; }
QLabel#PageTitle { font-size:20px; font-weight:700; color:#0F172A; }
QLabel#PageSubtitle { font-size:12px; color:#94A3B8; }
QFrame#EmptyState { background:#F8FAFC; border:1px dashed #DCE3EC; border-radius:10px; }
QLabel#EmptyTitle { color:#475569; font-size:13px; font-weight:600; }
QLabel#EmptyHint { color:#94A3B8; font-size:12px; }
QPushButton#TileButton {
    background:#FFFFFF; border:1px solid #E6EBF2; border-radius:10px;
    padding:10px 6px; color:#0F172A; font-weight:600;
}
QPushButton#TileButton:hover { background:#F8FAFC; border-color:#BFDBFE; }
QPushButton#TileButton:pressed { background:#EFF6FF; }
QPushButton#LinkButton { background:transparent; border:none; color:#2563EB; padding:2px 4px; font-weight:600; }
QPushButton#LinkButton:hover { color:#1D4ED8; }
QPushButton#CollapseButton { background:transparent; border:none; color:#2563EB; text-align:left; padding:4px 2px; font-weight:600; }
QPushButton#CollapseButton:hover { color:#1D4ED8; }
QLabel#GroupLabel { font-size:12px; font-weight:700; color:#64748B; padding-top:2px; }
QLabel#BigValue { font-size:20px; font-weight:700; color:#0F172A; }
QLabel#KVKey { color:#64748B; font-size:12px; }
QLabel#KVVal { color:#0F172A; font-size:13px; font-weight:600; }
QLabel#FieldLabel { color:#64748B; font-size:12px; }
QLabel#Hint { color:#94A3B8; font-size:12px; }
QLabel#InfoValue { font-size:13px; color:#0F172A; font-weight:700; }
QLabel#DialogTitle { font-size:20px; font-weight:700; color:#0F172A; }
/* 状态着色一律走属性选择器，深色模式在 build_style_sheet 里统一覆盖 */
QLabel#AudioNotice { color:#B45309; background:#FFFBEB; padding:6px 9px; border-radius:7px; }
QLabel#AudioNotice[level="ok"] { color:#166534; background:#F0FDF4; }
QLabel#KVVal[tone="ok"] { color:#15803D; }
QLabel#KVVal[tone="muted"] { color:#94A3B8; }
QLabel#KVVal[tone="warn"] { color:#D97706; }
QLabel#Banner { border-radius:6px; padding:8px 12px; font-size:13px; }
QLabel#Banner[kind="ok"] { color:#15803D; background:#DCFCE7; border:1px solid #86EFAC; }
QLabel#Banner[kind="err"] { color:#B91C1C; background:#FEE2E2; border:1px solid #FCA5A5; }
QLabel#Banner[kind="busy"] { color:#B45309; background:#FEF3C7; border:1px solid #FCD34D; }
QLabel#Banner[kind="info"] { color:#1D4ED8; background:#DBEAFE; border:1px solid #93C5FD; }
QPushButton#QuickTile {
    text-align:left; padding:6px 10px; font-weight:600;
    border:1px solid #E2E8F0; border-radius:8px; background:#F8FAFC;
}
QPushButton#QuickTile:hover { background:#EFF6FF; border-color:#93C5FD; }

QLineEdit, QSpinBox, QComboBox, QTimeEdit {
    background:#FFFFFF; border:1px solid #DCE3EC; border-radius:8px;
    padding:7px 10px; min-height:20px; selection-background-color:#BFDBFE;
}
QLineEdit:hover, QSpinBox:hover, QComboBox:hover, QTimeEdit:hover { border-color:#C7D2E2; }
QLineEdit:focus, QSpinBox:focus, QComboBox:focus, QTimeEdit:focus { border:1px solid #2563EB; }
QLineEdit:read-only { background:#F8FAFC; color:#475569; }
QLineEdit#IPBox { font-size:15px; font-weight:600; text-align:center; padding:7px 0; }
QLabel#IPDot { color:#94A3B8; font-size:16px; font-weight:700; }
QSpinBox::up-button, QSpinBox::down-button, QTimeEdit::up-button, QTimeEdit::down-button {
    subcontrol-origin:border; width:16px; border:none; background:transparent;
}
QSpinBox::up-button, QTimeEdit::up-button { subcontrol-position:top right; }
QSpinBox::down-button, QTimeEdit::down-button { subcontrol-position:bottom right; }
QSpinBox::up-button:hover, QSpinBox::down-button:hover,
QTimeEdit::up-button:hover, QTimeEdit::down-button:hover {
    background:#EFF6FF; border-radius:4px;
}
QComboBox::drop-down { border:none; width:24px; }
QComboBox QAbstractItemView {
    background:#FFFFFF; border:1px solid #DCE3EC; border-radius:8px;
    selection-background-color:#EFF6FF; selection-color:#1D4ED8; padding:4px;
}
QCheckBox { spacing:8px; color:#334155; }
QCheckBox::indicator { width:16px; height:16px; border:1px solid #CBD5E1; border-radius:4px; background:#FFFFFF; }
QCheckBox::indicator:checked { background:#2563EB; border-color:#2563EB; }

QPushButton {
    background:#FFFFFF; border:1px solid #DCE3EC; border-radius:8px;
    padding:7px 14px; color:#334155; font-weight:500;
}
QPushButton:hover { background:#F8FAFC; border-color:#C7D2E2; }
QPushButton:pressed { background:#EEF2F7; }
QPushButton:disabled { color:#B6C0CE; background:#F8FAFC; border-color:#E6EBF2; }
QPushButton#PrimaryButton { background:#2563EB; border:1px solid #2563EB; color:#FFFFFF; font-weight:600; }
QPushButton#PrimaryButton:hover { background:#1D4ED8; border-color:#1D4ED8; }
QPushButton#PrimaryButton:pressed { background:#1E40AF; }
QPushButton#PrimaryButton:disabled { background:#9DBBF7; border-color:#9DBBF7; color:#F5F8FF; }
QPushButton#GhostButton { background:#FFFFFF; }
QPushButton#GhostButton:hover { background:#F8FAFC; }
QPushButton#SoftButton { background:#F1F5F9; border-color:#F1F5F9; color:#334155; }
QPushButton#SoftButton:hover { background:#E8EEF6; border-color:#E8EEF6; }
QPushButton#DangerButton { background:#FEF2F2; border-color:#FECACA; color:#B91C1C; font-weight:600; }
QPushButton#DangerButton:hover { background:#FEE2E2; border-color:#FCA5A5; }
QPushButton#BigButton {
    background:#2563EB; border:none; border-radius:10px; color:#FFFFFF;
    font-size:17px; font-weight:700;
}
QPushButton#BigButton:hover { background:#1D4ED8; }
QPushButton#BigButton:disabled { background:#9DBBF7; }

/* 遥控器中心确定键 */
QPushButton#DpadCenter {
    background:#2563EB; border:none; border-radius:25px; color:#FFFFFF;
    font-size:14px; font-weight:700;
}
QPushButton#DpadCenter:hover { background:#1D4ED8; }

QLabel#PreviewBox {
    background:#F8FAFC; border:1px dashed #CBD5E1; border-radius:10px;
    color:#94A3B8; font-size:14px;
}
QTabWidget#FlatTabs::pane { border:none; background:transparent; }
QTabWidget#FlatTabs QTabBar::tab {
    background:transparent; color:#64748B; padding:6px 16px; margin-right:4px;
    border:none; border-bottom:2px solid transparent; font-weight:600;
}
QTabWidget#FlatTabs QTabBar::tab:selected { color:#2563EB; border-bottom:2px solid #2563EB; }
QTabWidget#FlatTabs QTabBar::tab:hover { color:#2563EB; }

QListWidget#HistoryList { border:1px solid #E6EBF2; border-radius:10px; background:#FFFFFF; }
QListWidget#HistoryList::item { padding:7px 10px; border-radius:6px; margin:2px 4px; }
QListWidget#HistoryList::item:selected { background:#EAF2FF; color:#0F172A; }

QPlainTextEdit#LogBox, QTextEdit#LogBox {
    background:#0B1220; color:#CBD5E1; border:1px solid #1E293B; border-radius:8px;
    font-family:Consolas, "Courier New", monospace; font-size:12px; padding:6px;
}

QTableWidget {
    background:#FFFFFF; border:1px solid #E6EBF2; border-radius:10px;
    gridline-color:#F1F5F9; alternate-background-color:#FBFCFE;
}
QHeaderView::section {
    background:#F8FAFC; color:#64748B; border:none; border-bottom:1px solid #E6EBF2;
    padding:8px 8px; font-weight:600;
}
QTableWidget::item { padding:6px; }
QTableWidget::item:selected { background:#EAF2FF; color:#0F172A; }

QFrame#MetricCard { background:#FFFFFF; border:1px solid #E6EBF2; border-radius:12px; }
QLabel#MetricName { color:#64748B; font-size:12px; }
QLabel#MetricValue { font-size:24px; font-weight:700; color:#0F172A; }
QLabel#MetricSub { color:#94A3B8; font-size:11px; }

QProgressBar {
    border:1px solid #E6EBF2; border-radius:6px; background:#F1F5F9;
    text-align:center; height:16px; color:#475569;
}
QProgressBar::chunk { background:#2563EB; border-radius:5px; }
QLabel#DiskStat { font-size:13px; font-weight:600; }
QLabel#DiskStat[role="total"] { color:#111827; }
QLabel#DiskStat[role="used"] { color:#B91C1C; }
QLabel#DiskStat[role="free"] { color:#15803D; }
QStatusBar { border-top:1px solid #E6EBF2; background:#FFFFFF; color:#94A3B8; }
QScrollBar:vertical { background:transparent; width:10px; margin:2px; }
QScrollBar::handle:vertical { background:#CBD5E1; border-radius:5px; min-height:32px; }
QScrollBar::handle:vertical:hover { background:#94A3B8; }
QScrollBar::add-line, QScrollBar::sub-line { height:0; width:0; }
QScrollBar:horizontal { background:transparent; height:10px; margin:2px; }
QScrollBar::handle:horizontal { background:#CBD5E1; border-radius:5px; min-width:32px; }
QSplitter::handle { background:#EEF2F7; }
QToolTip { background:#0F172A; color:#FFFFFF; border:none; padding:6px 9px; border-radius:6px; }
"""


# 深色模式映射：浅色 → 深色（单遍正则替换，避免链式误替换）
_DARK_MAP = {
    "#F6F8FB": "#0B1220",    # 主窗背景
    "#0F172A": "#F1F5F9",    # 主文字
    "#FFFFFF": "#16202E",    # 卡片/输入框/按钮底
    "#F8FAFC": "#1B2735",    # 悬停底、表头底
    "#E6EBF2": "#2A3A4F",    # 边框
    "#DCE3EC": "#2E3F55",    # 输入框边框
    "#EEF2F7": "#223046",    # pressed
    "#1F2937": "#E2E8F0",    # 全局字体色
    "#334155": "#CBD5E1",    # 次级文字/按钮字
    "#475569": "#94A3B8",    # 提示文字
    "#64748B": "#8FA3BD",    # FieldLabel/表头字
    "#94A3B8": "#7C90A8",    # Hint（略提亮）
    "#FBFCFE": "#121B28",    # 表格交替行
    "#F1F5F9": "#1B2735",    # 进度条底/Splitter
    "#EEF1F6": "#1B2735",    # 徽章底
    "#EAF2FF": "#1E3A5F",    # 选中底
    "#EFF6FF": "#1E3A5F",    # 导航选中底/悬停底
    "#BFDBFE": "#3B5B85",    # 输入选区
    "#CBD5E1": "#3D5270",    # 滚动条
    "#DBEAFE": "#27436B",    # pressed 蓝
    "#E2E8F0": "#2A3A4F",    # QuickTile 边框
    "#C7D2E2": "#3D5270",    # 控件 hover 边框
    "#E8EEF6": "#223046",    # SoftButton hover 底
    "#0B1220": "#0B1220",    # LogBox 背景保持近黑
}
_DARK_RE = re.compile("|".join(re.escape(k) for k in _DARK_MAP))


def build_style_sheet(dark: bool) -> str:
    """生成全局样式表：dark=False 浅色（原版），True 深色。

    深色由浅色版单遍逐色映射而来；终端 LogBox 本身就是深色面板，
    其浅色文字 #CBD5E1 先保护后还原，不受映射影响。
    """
    if not dark:
        return STYLE_SHEET
    qss = STYLE_SHEET.replace("color:#CBD5E1", "color:@@LOGTEXT@@")
    qss = _DARK_RE.sub(lambda m: _DARK_MAP[m.group(0)], qss)
    qss = qss.replace("@@LOGTEXT@@", "#CBD5E1")
    # 深色补充：DiskStat 三色（浅色版近黑不可读）+ 状态栏
    qss += """
QLabel#DiskStat[role="total"] { color:#E2E8F0; }
QLabel#DiskStat[role="used"] { color:#F87171; }
QLabel#DiskStat[role="free"] { color:#4ADE80; }
QStatusBar { border-top:1px solid #2A3A4F; background:#16202E; color:#7C90A8; }
QListWidget#NavList::item:selected { color:#9CC3F5; }
QListWidget#NavList::item:hover { color:#D7E3F2; }
QFrame#EmptyState { background:#16202E; border:1px dashed #2A3A4F; }
/* 属性着色的深色覆盖（浅色版里的暖色底在深色下太刺眼） */
QLabel#AudioNotice { color:#FCD34D; background:#3A2A12; }
QLabel#AudioNotice[level="ok"] { color:#4ADE80; background:#12301F; }
QLabel#KVVal[tone="ok"] { color:#4ADE80; }
QLabel#KVVal[tone="muted"] { color:#7C90A8; }
QLabel#KVVal[tone="warn"] { color:#FBBF24; }
QLabel#Banner[kind="ok"] { color:#86EFAC; background:#12301F; border:1px solid #1F6B3A; }
QLabel#Banner[kind="err"] { color:#FCA5A5; background:#3A1717; border:1px solid #7F1D1D; }
QLabel#Banner[kind="busy"] { color:#FCD34D; background:#3A2A12; border:1px solid #92400E; }
QLabel#Banner[kind="info"] { color:#93C5FD; background:#1E3A5F; border:1px solid #2563EB; }
/* 危险按钮 / 禁用主按钮：浅色版是浅红底、浅蓝底，深色下需压暗 */
QPushButton#DangerButton { background:#3A1717; border-color:#7F1D1D; color:#FCA5A5; }
QPushButton#DangerButton:hover { background:#4A1D1D; border-color:#991B1B; }
QPushButton#PrimaryButton:disabled { background:#2B4A7A; border-color:#2B4A7A; color:#A9C1E8; }
"""
    return qss


# ---------------------------------------------------------------- 入口

def _bootstrap_fonts():
    """离屏渲染（offscreen 平台）下系统字体库为空，手动加载中文字体保证截图正常。"""
    from PySide6.QtGui import QFontDatabase
    if QFontDatabase.families():
        return
    for f in ("C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/msyhbd.ttc",
              "C:/Windows/Fonts/simhei.ttf", "C:/Windows/Fonts/simsun.ttc",
              "C:/Windows/Fonts/segoeui.ttf"):
        if Path(f).exists():
            QFontDatabase.addApplicationFont(f)
