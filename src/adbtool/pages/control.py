# -*- coding: utf-8 -*-
"""远程控制页：遥控器、触屏镜像、系统工具集。

v1.20.0：原 3,034 行按职责拆为 `control_dialogs/`（5 个对话框）与
`control_mixins/`（脚本逻辑），本模块保留 ControlPage 与兼容导出。
"""
from tool_log import log_warn
import time

from pathlib import Path
from PySide6.QtCore import Qt, QTimer, QRunnable, QThreadPool, QSize
from PySide6.QtGui import QColor
from adbtool.ui.confirm import danger_confirm
from PySide6.QtWidgets import (
    QWidget, QLabel, QPushButton, QLineEdit, QSpinBox, QComboBox, QCheckBox,
    QVBoxLayout, QHBoxLayout, QGridLayout, QTableWidget, QTableWidgetItem,
    QHeaderView, QFileDialog, QMessageBox, QScrollArea, QFrame, QSizePolicy, QTabWidget,
    QInputDialog,
)

from ..core.compat import apk_stem
from ..ui.icons import key_icon
from ..ui.widgets import BasePage, Card, HoldRepeatButton, SortableItem, add_page_header
from .files import FilePanel
from .control_dialogs import (
    PackagePickDialog, ScreenMirrorDialog, ScriptStepDialog,
    SystemToolsDialog, TouchMirrorDialog, _ScriptLog,
)
from .control_mixins import ControlScriptMixin

__all__ = ["ControlPage", "PackagePickDialog", "ScreenMirrorDialog",
           "ScriptStepDialog", "SystemToolsDialog", "TouchMirrorDialog", "_ScriptLog"]


class ControlPage(ControlScriptMixin, BasePage):
    """远程控制：遥控器 / 文件传输 / 显示与系统 / 自动化 四个 Tab。

    所有动作都落在 ADB 原语（input keyevent / input tap / monkey / am force-stop）上，
    不引入额外依赖；拆成 Tab 后每个面板在 1080 宽窗口下都能完整显示，无需横向滚动。
    """

    KEYS = (
        ("返回", "BACK"), ("主页", "HOME"), ("菜单", "MENU"), ("最近任务", "APP_SWITCH"),
        ("音量 −", "VOLUME_DOWN"), ("音量 +", "VOLUME_UP"),
        ("静音", "VOLUME_MUTE"), ("电源", "POWER"),
        ("播放/暂停", "MEDIA_PLAY_PAUSE"), ("快退", "MEDIA_REWIND"),
        ("快进", "MEDIA_FAST_FORWARD"), ("信息", "INFO"),
        ("频道 −", "CHANNEL_DOWN"), ("频道 +", "CHANNEL_UP"),
        ("上一个", "MEDIA_PREVIOUS"), ("下一个", "MEDIA_NEXT"),
    )

    def __init__(self, main):
        super().__init__(main)
        self._init_state()
        root = add_page_header(self, "远程控制", "Remote Control")
        tabs = QTabWidget()
        tabs.setObjectName("FlatTabs")
        tabs.setDocumentMode(True)
        # 文档模式下 QTabBar 会按系统浅色调画一条基线，深色模式下成白线，关掉
        tabs.tabBar().setDrawBase(False)
        root.addWidget(tabs, 1)

        self._build_remote_tab(tabs)
        self._build_file_tab(tabs)
        self._build_auto_tab(tabs)
        self._build_system_tab(tabs)

        self.refresh_presets()
        self.refresh_macros()
        self.refresh_scripts()

    @staticmethod
    def _make_tab():
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 8, 0, 0)
        lay.setSpacing(12)
        return w, lay

    def _init_state(self):
        self._apps = []          # [(name, pkg)]
        self._macro_rec = False
        self._macro_buf = []
        # 自动化脚本（v1.19）：录制缓冲 / 回放线程控制
        self._script_rec = False
        self._script_buf = []
        self._script_last = 0.0
        self._script_running = False
        self._script_stop = None
        self._script_relay = None
        # 长按连发独立单线程池：串行发键避免并发 adb 争抢，且不阻塞 GUI 线程
        # （慢设备单次 adb shell 可达 1s，同步调用会把 120ms 连发拖垮并卡住界面）
        self._hold_pool = QThreadPool()
        self._hold_pool.setMaxThreadCount(1)
        self._hold_gen = 0       # 松开/切页/断连时递增，丢弃已排队但过期的按键

    def _build_remote_tab(self, tabs):
        # ================= Tab 1：遥控器 + 文本推送 =================
        t_remote, remote_lay = self._make_tab()
        remote = Card("遥控器")

        def mk_button(text, kind, handler, danger=False, red_icon=False, hold_code=None):
            if hold_code:
                # 方向键长按连发：首次按下走 handler（含触屏联动与横幅），后续只重发 keyevent
                b = HoldRepeatButton(" " + text, handler,
                                     lambda c=hold_code: self._hold_key(c))
            else:
                b = QPushButton(" " + text)   # 文字前留空：图标相对文字左移，窄窗口不被挤裁
                b.clicked.connect(handler)
            b.setObjectName("DangerButton" if danger else "SoftButton")
            b.setMinimumHeight(28)
            b.setIcon(key_icon(kind, "#B91C1C" if (danger or red_icon) else "#2563EB"))
            b.setIconSize(QSize(16, 16))
            b.setStyleSheet("QPushButton { padding:4px 6px; }")  # 收窄内边距，内容更宽松
            b.setCursor(Qt.PointingHandCursor)
            return b

        # 触屏联动：勾选后「上/下」键在注入 DPAD 的同时叠加滑动（触屏设备看内容用）
        self.chk_touch = QCheckBox("触屏联动（上/下键叠加滑动屏幕，触屏设备适用）")
        self.chk_touch.setToolTip(
            "方向键按住 0.4 秒后每 0.12 秒自动连发，松开即停；"
            "勾选本项时首次按下会叠加一次滑动（连发期间不重复滑动）。")
        try:
            self.chk_touch.setChecked(bool(self.main.cfg["rc_touch_swipe"]))
        except Exception as exc:
            log_warn("pages.control", exc)
            self.chk_touch.setChecked(False)
        self.chk_touch.toggled.connect(
            lambda v: self.main.cfg.__setitem__("rc_touch_swipe", bool(v)))
        remote.add(self.chk_touch)

        rows = (
            (("上", "up", lambda: self.key_dir("DPAD_UP", "up"), False, False, "DPAD_UP"),
             ("下", "down", lambda: self.key_dir("DPAD_DOWN", "down"), False, False, "DPAD_DOWN"),
             ("左", "left", lambda: self.key("DPAD_LEFT"), False, False, "DPAD_LEFT"),
             ("右", "right", lambda: self.key("DPAD_RIGHT"), False, False, "DPAD_RIGHT")),
            (("确定", "ok", lambda: self.key("ENTER")),
             ("返回", "back", lambda: self.key("BACK")),
             ("主页", "home", lambda: self.key("HOME")),
             ("菜单", "menu", lambda: self.key("MENU"))),
            (("音量 −", "voldown", lambda: self.key("VOLUME_DOWN")),
             ("音量 +", "volup", lambda: self.key("VOLUME_UP")),
             ("静音", "mute", lambda: self.key("VOLUME_MUTE")),
             ("电源", "power", lambda: self.key("POWER"), True)),
            (("播放/暂停", "playpause", lambda: self.key("MEDIA_PLAY_PAUSE")),
             ("快退", "rew", lambda: self.key("MEDIA_REWIND")),
             ("快进", "ff", lambda: self.key("MEDIA_FAST_FORWARD")),
             ("信息", "info", lambda: self.key("INFO"))),
            (("最近任务", "recent", lambda: self.key("APP_SWITCH")),
             ("回桌面", "home", lambda: self.key("HOME")),
             ("打开设置", "settings", self.quick_open_settings),
             ("看前台", "eye", self.quick_show_activity)),
            (("清理后台", "clean", self.quick_clean_background),
             ("清理缓存", "cache", self.quick_trim_caches),
             ("唤醒", "wake", lambda: self.key("KEYCODE_WAKEUP")),
             ("休眠", "sleep", lambda: self.key("KEYCODE_SLEEP"), True)),
        )
        for row in rows:
            rl = QHBoxLayout()
            rl.setSpacing(6)
            for item in row:
                text, kind, handler = item[:3]
                red = bool(item[3]) if len(item) > 3 else False
                hold_code = item[5] if len(item) > 5 else None
                rl.addWidget(mk_button(text, kind, handler, red_icon=red,
                                       hold_code=hold_code))
            remote.add_layout(rl)

        self.quick_status = QLabel("")
        self.quick_status.setObjectName("Hint")
        self.quick_status.setWordWrap(True)
        self.quick_status.setVisible(False)
        remote.add(self.quick_status)
        remote_lay.addWidget(remote)

        # ---- 文本推送（遥控与文件传输之间）----
        text_card = Card("文本推送")
        trow = QHBoxLayout()
        self.text_input = QLineEdit()
        self.text_input.setObjectName("FieldInput")
        self.text_input.setPlaceholderText("账号 / 密码 / 链接 / MAC（仅英文数字与符号）")
        self.text_input.returnPressed.connect(self.send_text_current)
        send = QPushButton("推送")
        send.setObjectName("PrimaryButton")
        send.setFixedWidth(72)
        send.clicked.connect(self.send_text_current)
        trow.addWidget(self.text_input, 1)
        trow.addWidget(send)
        text_card.add_layout(trow)
        text_card.add(self._hint("通过 ADB 输入到设备当前焦点输入框；不支持中文。"))
        remote_lay.addWidget(text_card)
        remote_lay.addStretch(1)
        tabs.addTab(t_remote, "遥控器")

    def _build_file_tab(self, tabs):
        # ================= Tab 2：文件传输 =================
        t_file, file_lay = self._make_tab()
        self.file = FilePanel(self.main)
        self.embedded_pages = [self.file]
        file_lay.addWidget(self.file, 1)
        tabs.addTab(t_file, "文件传输")

    def _build_auto_tab(self, tabs):
        t_auto, auto_lay = self._make_tab()
        # ================= Tab 4：自动化（应用预设 + 按键宏） =================

        # ---- 应用启动预设 ----
        preset = Card("应用启动预设")
        self.preset_table_tip = "勾选「随连接启动」：每次连上设备自动拉起该应用。"
        self.preset_table = QTableWidget(0, 3)
        self.preset_table.setHorizontalHeaderLabels(["名称", "包名", "随连接启动"])
        ph = self.preset_table.horizontalHeader()
        ph.setHighlightSections(False)
        ph.setSectionResizeMode(0, QHeaderView.Fixed)
        ph.setSectionResizeMode(1, QHeaderView.Stretch)
        ph.setSectionResizeMode(2, QHeaderView.Fixed)
        self.preset_table.setColumnWidth(0, 160)
        self.preset_table.setColumnWidth(2, 110)
        self.preset_table.verticalHeader().setVisible(False)
        self.preset_table.verticalHeader().setDefaultSectionSize(30)
        self.preset_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.preset_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.preset_table.setMinimumHeight(52)
        self.preset_table.setMaximumHeight(96)
        self.preset_table.itemChanged.connect(self._preset_checked)
        self.preset_table.cellDoubleClicked.connect(lambda *_: self.launch_preset())
        preset.add(self.preset_table)
        prow = QHBoxLayout()
        for text, fn, kind in (("添加（从已装应用选择）", self.add_preset, "PrimaryButton"),
                               ("立即启动", self.launch_preset, "SoftButton"),
                               ("删除", self.remove_preset, "GhostButton")):
            b = QPushButton(text)
            b.setObjectName(kind)
            b.setMinimumHeight(24)
            b.clicked.connect(fn)
            prow.addWidget(b)
        prow.addStretch(1)
        preset.add_layout(prow)
        preset_wrap = QWidget()
        preset_wrap.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        pcol = QVBoxLayout(preset_wrap)
        pcol.setContentsMargins(0, 0, 0, 0)
        pcol.addWidget(preset, 0, Qt.AlignTop)

        # ---- 按键宏 ----
        macro = Card("按键宏")
        self.macro_tip = "点「开始录制」，在遥控器上按键，再「停止并保存」；之后可原节奏回放。"
        self.macro_table = QTableWidget(0, 2)
        self.macro_table.setHorizontalHeaderLabels(["名称", "步数"])
        mh = self.macro_table.horizontalHeader()
        mh.setHighlightSections(False)
        mh.setSectionResizeMode(0, QHeaderView.Stretch)
        mh.setSectionResizeMode(1, QHeaderView.Fixed)
        self.macro_table.setColumnWidth(1, 72)
        self.macro_table.verticalHeader().setVisible(False)
        self.macro_table.verticalHeader().setDefaultSectionSize(28)
        self.macro_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.macro_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.macro_table.setMinimumHeight(52)
        self.macro_table.setMaximumHeight(96)
        self.macro_table.cellDoubleClicked.connect(lambda *_: self.play_macro())
        macro.add(self.macro_table)
        mrow = QHBoxLayout()
        self.btn_macro_rec = QPushButton("开始录制")
        self.btn_macro_rec.setObjectName("PrimaryButton")
        self.btn_macro_rec.clicked.connect(self.start_macro)
        self.btn_macro_save = QPushButton("停止并保存")
        self.btn_macro_save.setObjectName("SoftButton")
        self.btn_macro_save.setEnabled(False)
        self.btn_macro_save.clicked.connect(self.stop_macro)
        mrow.addWidget(self.btn_macro_rec)
        mrow.addWidget(self.btn_macro_save)
        for text, fn, kind in (("回放", self.play_macro, "SoftButton"),
                               ("删除", self.delete_macro, "GhostButton")):
            b = QPushButton(text)
            b.setObjectName(kind)
            b.setMinimumHeight(24)
            b.clicked.connect(fn)
            mrow.addWidget(b)
        macro.add_layout(mrow)
        self.macro_status = QLabel("尚未录制")
        self.macro_status.setObjectName("Hint")
        self.macro_status.setWordWrap(True)
        self.macro_status.setMinimumHeight(30)
        macro.add(self.macro_status)
        macro_wrap = QWidget()
        macro_wrap.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        mcol = QVBoxLayout(macro_wrap)
        mcol.setContentsMargins(0, 0, 0, 0)
        mcol.addWidget(macro, 0, Qt.AlignTop)
        self.preset_status = QLabel("共 0 个预设")
        self.preset_status.setObjectName("Hint")
        self.preset_status.setMinimumHeight(30)
        preset.add(self.preset_status)
        twin = QHBoxLayout()
        twin.setSpacing(12)
        twin.addWidget(preset_wrap, 1)
        twin.addWidget(macro_wrap, 1)
        auto_lay.addLayout(twin)

        # ---- 自动化脚本（v1.19：步骤编排 / 录制 / 条件等待 / 导入导出） ----
        script = Card("自动化脚本")
        script.add(self._hint(
            "步骤序列：按键 / 输入文本 / 等待 / 点击 / 滑动 / 启动应用 / 截屏 / 条件等待。"
            "录制时在遥控器按键、文本推送，或在「真投屏 / 触控镜像」里点击、滑动都会记入脚本；"
            "「插入步骤…」可手动添加等待、截屏、启动应用、条件等待等步骤。"))
        self.script_table = QTableWidget(0, 3)
        self.script_table.setHorizontalHeaderLabels(["#", "类型", "步骤说明"])
        sh = self.script_table.horizontalHeader()
        sh.setHighlightSections(False)
        sh.setSectionResizeMode(0, QHeaderView.Fixed)
        sh.setSectionResizeMode(1, QHeaderView.Fixed)
        sh.setSectionResizeMode(2, QHeaderView.Stretch)
        self.script_table.setColumnWidth(0, 44)
        self.script_table.setColumnWidth(1, 84)
        self.script_table.verticalHeader().setVisible(False)
        self.script_table.verticalHeader().setDefaultSectionSize(26)
        self.script_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.script_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.script_table.setMinimumHeight(84)
        self.script_table.setMaximumHeight(122)
        self.script_table.cellDoubleClicked.connect(lambda *_: self.edit_script_step())
        script.add(self.script_table)

        srow = QHBoxLayout()
        srow.setSpacing(6)
        self.btn_script_rec = QPushButton("开始录制")
        self.btn_script_rec.setObjectName("PrimaryButton")
        self.btn_script_rec.clicked.connect(self.start_script_rec)
        self.btn_script_save = QPushButton("停止并保存")
        self.btn_script_save.setObjectName("SoftButton")
        self.btn_script_save.setEnabled(False)
        self.btn_script_save.clicked.connect(self.stop_script_rec)
        srow.addWidget(self.btn_script_rec)
        srow.addWidget(self.btn_script_save)
        for text, fn, kind in (
            ("回放", self.play_script, "SoftButton"),
            ("停止回放", self.stop_script_play, "GhostButton"),
            ("插入步骤…", self.insert_script_step, "SoftButton"),
            ("编辑…", self.edit_script_step, "GhostButton"),
            ("上移", lambda: self.move_script_step(-1), "GhostButton"),
            ("下移", lambda: self.move_script_step(1), "GhostButton"),
            ("删除步骤", self.delete_script_step, "GhostButton"),
        ):
            b = QPushButton(text)
            b.setObjectName(kind)
            b.setMinimumHeight(24)
            b.clicked.connect(fn)
            srow.addWidget(b)
        script.add_layout(srow)

        srow2 = QHBoxLayout()
        srow2.setSpacing(6)
        srow2.addWidget(self._field_label("脚本"))
        self.cmb_script = QComboBox()
        self.cmb_script.setMinimumWidth(180)
        self.cmb_script.currentIndexChanged.connect(lambda *_: self.refresh_script_steps())
        srow2.addWidget(self.cmb_script, 1)
        for text, fn, kind in (
            ("新建", self.new_script, "SoftButton"),
            ("重命名", self.rename_script, "GhostButton"),
            ("删除", self.delete_script, "GhostButton"),
            ("变量…", self.edit_script_vars, "GhostButton"),
            ("导入…", self.import_scripts, "GhostButton"),
            ("导出…", self.export_script, "GhostButton"),
        ):
            b = QPushButton(text)
            b.setObjectName(kind)
            b.setMinimumHeight(24)
            b.clicked.connect(fn)
            srow2.addWidget(b)
        script.add_layout(srow2)
        self.script_status = QLabel("")
        self.script_status.setObjectName("Hint")
        self.script_status.setWordWrap(True)
        self.script_status.setMinimumHeight(30)
        script.add(self.script_status)
        auto_lay.addWidget(script)
        auto_lay.addStretch(1)
        # 卡片变多（v1.19 加自动化脚本）后 690 高窗口放不下：与「显示与系统」一样放进滚动区
        auto_scroll = QScrollArea()
        auto_scroll.setWidgetResizable(True)
        auto_scroll.setFrameShape(QFrame.NoFrame)
        auto_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        auto_scroll.setWidget(t_auto)
        tabs.addTab(auto_scroll, "自动化")

    def _build_system_tab(self, tabs):
        t_sys, sys_lay = self._make_tab()
        # ================= Tab 3：显示与系统 =================

        display_card = Card("显示快捷设置")
        display_card.add(QLabel("调整设备屏幕亮度与方向，设置立即应用到当前连接的设备。"))
        display_row = QHBoxLayout()
        display_row.addWidget(self._field_label("亮度"))
        self.display_brightness = QSpinBox()
        self.display_brightness.setRange(0, 255)
        self.display_brightness.setValue(128)
        self.display_brightness.setSuffix(" / 255")
        self.display_brightness.setFixedWidth(118)
        display_row.addWidget(self.display_brightness)
        display_row.addSpacing(12)
        display_row.addWidget(self._field_label("方向"))
        self.display_rotation = QComboBox()
        for label, value in (("跟随自动旋转", "auto"), ("竖屏", "portrait"),
                             ("横屏", "landscape"), ("反向竖屏", "reverse")):
            self.display_rotation.addItem(label, value)
        display_row.addWidget(self.display_rotation, 1)
        self.btn_apply_display = QPushButton("应用设置")
        self.btn_apply_display.setObjectName("PrimaryButton")
        self.btn_apply_display.clicked.connect(self.apply_display_settings)
        display_row.addWidget(self.btn_apply_display)
        display_card.add_layout(display_row)
        sys_lay.addWidget(display_card)

        # ---- 系统工具集入口（分辨率/DPI、动画缩放、默认桌面、时区、预装停用） ----
        tools_card = Card("系统工具集")
        tools_row = QHBoxLayout()
        tools_row.setSpacing(8)
        tools_row.addWidget(self._hint(
            "分辨率与 DPI 调整 / 重置、动画缩放、默认桌面、时区、预装应用停用与启用；"
            "每次修改自动回读校验。"), 1)
        self.btn_sys_tools = QPushButton("打开系统工具…")
        self.btn_sys_tools.setObjectName("SoftButton")
        self.btn_sys_tools.clicked.connect(self.open_system_tools)
        tools_row.addWidget(self.btn_sys_tools)
        tools_card.add_layout(tools_row)
        sys_lay.addWidget(tools_card)

        # ---- 当前前台应用（原「我的应用」面板精简：只保留前台操作） ----
        fg_card = Card("当前前台应用")
        fg_top = QHBoxLayout()
        fg_top.setSpacing(8)
        self.fg_pkg = QLabel("—")
        self.fg_pkg.setObjectName("InfoValue")
        self.fg_pkg.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.fg_pkg.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.fg_pkg.setMinimumWidth(80)
        fg_top.addWidget(self.fg_pkg, 1)
        self.btn_fg = QPushButton("刷新")
        self.btn_fg.setObjectName("GhostButton")
        self.btn_fg.clicked.connect(self.refresh_foreground)
        fg_top.addWidget(self.btn_fg)
        fg_card.add_layout(fg_top)
        self.fg_act = QLabel("—")
        self.fg_act.setVisible(False)

        fg_btns = QHBoxLayout()
        fg_btns.setSpacing(6)
        for text, fn, danger in (("结束进程", self.stop_foreground, False),
                                 ("清理数据", self.clear_foreground_data, True),
                                 ("卸载", self.uninstall_foreground, True),
                                 ("导出 APK", self.export_foreground_apk, False)):
            b = QPushButton(text)
            b.setObjectName("DangerButton" if danger else "SoftButton")
            b.setMinimumHeight(30)
            b.clicked.connect(fn)
            fg_btns.addWidget(b)
        fg_btns.addStretch(1)
        fg_card.add_layout(fg_btns)
        sys_lay.addWidget(fg_card)

        # 旧「我的应用」列表面板已并入「应用管理」页：保留隐藏表格兼容后台刷新逻辑
        self.app_table = QTableWidget(0, 3, self)
        self.app_table.setVisible(False)
        self._apps_panel_removed = True

        # ================= Tab 3 续：快捷操作宫格（彩色图标入口） =================
        quick = Card("快捷操作")
        quick_grid = QGridLayout()
        quick_grid.setSpacing(8)

        def tile(text, kind, color, fn):
            b = QPushButton(" " + text)
            b.setIcon(key_icon(kind, color))
            b.setIconSize(QSize(18, 18))
            b.setMinimumHeight(38)
            b.setCursor(Qt.PointingHandCursor)
            b.setObjectName("QuickTile")
            b.clicked.connect(fn)
            return b

        def go_capture():
            self.main.page("屏幕截取").capture()

        def go_record():
            self.main.page("屏幕录制")

        def go_touch():
            if not self.require_device():
                return
            TouchMirrorDialog(self.main).exec()

        def go_mirror():
            if not self.require_device():
                return
            ScreenMirrorDialog(self.main).exec()

        tiles = (
            ("快速截屏", "ok", "#2563EB", go_capture),
            ("开始录屏", "playpause", "#DC2626", go_record),
            ("触控镜像", "remote", "#7C3AED", go_touch),
            ("真投屏", "cast", "#0EA5E9", go_mirror),
            ("唤醒屏幕", "wake", "#F59E0B", lambda: self.key("KEYCODE_WAKEUP")),
            ("立即休眠", "sleep", "#64748B", lambda: self.key("KEYCODE_SLEEP")),
            ("回到桌面", "home", "#16A34A", lambda: self.key("HOME")),
            ("清理后台", "clean", "#9333EA", self.quick_clean_background),
            ("音量 +", "volup", "#0EA5E9", lambda: self.key("VOLUME_UP")),
            ("静音切换", "mute", "#DB2777", lambda: self.key("VOLUME_MUTE")),
        )
        for i, (text, kind, color, fn) in enumerate(tiles):
            quick_grid.addWidget(tile(text, kind, color, fn), i // 4, i % 4)
        quick.add_layout(quick_grid)
        sys_lay.addWidget(quick)
        sys_lay.addStretch(1)
        # 卡片变多后 690 高窗口可能放不下：整页放进滚动区（样式表已把 QScrollArea 设为透明）
        sys_scroll = QScrollArea()
        sys_scroll.setWidgetResizable(True)
        sys_scroll.setFrameShape(QFrame.NoFrame)
        sys_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        sys_scroll.setWidget(t_sys)
        tabs.insertTab(2, sys_scroll, "显示与系统")


    # ---------- 小工具 ----------
    @staticmethod
    def _field_label(text):
        lab = QLabel(text)
        lab.setObjectName("FieldLabel")
        return lab

    @staticmethod
    def _hint(text):
        lab = QLabel(text)
        lab.setObjectName("Hint")
        lab.setWordWrap(True)
        return lab

    def showEvent(self, e):
        super().showEvent(e)
        if getattr(self.main, "connected", False):
            QTimer.singleShot(200, self.refresh_foreground)
            QTimer.singleShot(400, self.refresh_apps)

    def hideEvent(self, e):
        self._repeat_stop_all()
        super().hideEvent(e)

    def stop_any(self):
        """MainWindow 关闭窗口时调用，确保不残留长按连发与脚本回放。"""
        self._repeat_stop_all()
        if self._script_stop is not None:
            self._script_stop.set()

    def _repeat_stop_all(self):
        self._hold_gen += 1      # 排队中的过期按键自动丢弃
        for b in self.findChildren(HoldRepeatButton):
            b.stop_repeat()

    def _hold_key(self, code):
        """长按连发：后台单线程串行发 keyevent，不卡 GUI、不弹横幅、不写宏。"""
        if not getattr(self.main, "connected", False):
            self._repeat_stop_all()
            return
        page = self
        gen = self._hold_gen
        adb = self.adb
        cmd = f"input keyevent {code}"

        class _KeyTask(QRunnable):
            def run(self):
                if gen != page._hold_gen:
                    return  # 已松开/切页，丢弃过期按键
                try:
                    adb.shell(cmd, timeout=8)
                except Exception as exc:
                    log_warn("pages.control", exc)

        self._hold_pool.start(_KeyTask())

    # ---------- 按键与输入 ----------
    def key(self, code, quiet=False):
        if not self.require_device():
            return
        self.adb.shell(f"input keyevent {code}")
        if getattr(self, "_script_rec", False):
            self._record_step({"op": "key", "code": code})
        if getattr(self, "_macro_rec", False):
            now = time.time()
            gap = int((now - getattr(self, "_macro_last", now)) * 1000)
            self._macro_buf.append({"code": code, "gap": max(120, min(gap, 10000))})
            self._macro_last = now
            self.macro_status.setText(
                f"录制中：已记录 {len(self._macro_buf)} 步（点「停止并保存」结束）")
        if not quiet:
            self.main.banner.show_msg(f"已发送按键：{code}", "ok", 2000)

    def _screen_wh(self):
        """缓存设备分辨率（触屏联动 swipe 用）。取不到时回退 1080×1920。"""
        wh = getattr(self, "_cached_wh", None)
        if not wh:
            try:
                out = self.adb.shell("wm size")
                seg = out.strip().splitlines()[-1]
                wh = tuple(int(x) for x in seg.split(":")[1].strip().split("x"))
                if len(wh) != 2:
                    raise ValueError(out)
            except Exception as exc:
                log_warn("pages.control", exc)
                wh = (1080, 1920)
            self._cached_wh = wh
        return wh

    def key_dir(self, code, direction):
        """方向键：注入 DPAD；勾选「触屏联动」时叠加对应方向的滑动。

        手指上滑（y 大→小）= 内容上移 = 看下方 ≈ 「下」键；反之亦然。
        """
        if not self.require_device():
            return
        self.key(code, quiet=True)
        if getattr(self, "chk_touch", None) and self.chk_touch.isChecked():
            w, h = self._screen_wh()
            cx, y1, y2 = w // 2, int(h * 0.68), int(h * 0.32)
            if direction == "down":      # 下键 → 手指上滑，看下方内容
                self.adb.shell(f"input swipe {cx} {y1} {cx} {y2} 180")
                self.main.banner.show_msg("上/下键已联动滑动（触屏联动开启）", "ok", 2000)
            else:                         # 上键 → 手指下滑，看上方内容
                self.adb.shell(f"input swipe {cx} {y2} {cx} {y1} 180")
                self.main.banner.show_msg("上/下键已联动滑动（触屏联动开启）", "ok", 2000)
        else:
            self.main.banner.show_msg(f"已发送按键：{code}", "ok", 2000)

    def send_text_current(self):
        if not self.require_device():
            return
        text = self.text_input.text().strip()
        if not text:
            return
        self.send_text(text)
        self.main.banner.show_msg(f"已推送到设备输入框：{text[:24]}", "ok", 3000)

    def send_text(self, text):
        if text:
            safe = text.replace(" ", "%s").replace("'", "\\'")
            self.adb.shell(f"input text {safe}")
            if getattr(self, "_script_rec", False):
                self._record_step({"op": "text", "text": text})

    def tap(self, x, y):
        self.adb.shell(f"input tap {x} {y}")

    # ---------- 前台进程 ----------
    def refresh_foreground(self):
        if not self.require_device():
            return
        self.btn_fg.setEnabled(False)

        def job():
            return self.adb.foreground_activity()

        def done(res):
            self.btn_fg.setEnabled(True)
            pkg, act = res
            self.fg_pkg.setText(pkg or "未获取")
            self.fg_act.setText(act or "—")
            self.fg_pkg.setToolTip(f"Activity：{act}" if act else "")

        self.worker(job, on_done=done,
                    on_fail=lambda e: (self.btn_fg.setEnabled(True),
                                       self.fg_pkg.setText(f"读取失败：{e}")))

    def _current_pkg(self):
        pkg = self.fg_pkg.text().strip()
        if not pkg or pkg.startswith("未") or pkg.startswith("读取失败"):
            QMessageBox.information(self, "提示", "请先点「刷新」读取前台应用。")
            return ""
        return pkg

    def stop_foreground(self):
        pkg = self._current_pkg()
        if not pkg or not self.require_device():
            return
        self.adb.shell(f"am force-stop {pkg}")
        self.main.banner.show_msg(f"已结束进程：{pkg}", "ok", 4000)
        QTimer.singleShot(500, self.refresh_foreground)

    def clear_foreground_data(self):
        pkg = self._current_pkg()
        if not pkg or not self.require_device():
            return
        if danger_confirm(self, "确认清理数据", f"将清除 {pkg} 的全部本地数据（不可恢复）。\n\n确定继续？",
                           tag="pages.control", action="确认清理数据") != QMessageBox.Yes:
            return

        def job():
            return self.adb.shell(f"pm clear {pkg}")

        self.worker(job, on_done=lambda out: (
            self.main.banner.show_msg((out or "已清理").strip()[:100], "ok", 5000),
            QTimer.singleShot(400, self.refresh_foreground)),
            on_fail=lambda e: self.main.banner.show_msg(f"清理失败：{e}", "err", 6000))

    def uninstall_foreground(self):
        pkg = self._current_pkg()
        if pkg:
            self._uninstall(pkg)

    def export_foreground_apk(self):
        pkg = self._current_pkg()
        if pkg:
            self._export_apk(pkg)

    # ---------- 第三方应用 ----------
    def refresh_apps(self):
        # The installed-app tools now live exclusively on AppPage.
        if getattr(self, "_apps_panel_removed", False):
            return
        if not self.require_device():
            return
        page = self.main.page("应用管理")
        labels = getattr(page, "_labels", {}) or {}

        def job():
            out = self.adb.shell("pm list packages -3")
            try:
                ps = self.adb.shell("ps")
            except Exception as exc:
                log_warn("pages.control", exc)
                ps = ""
            alive = {line.split()[-1] for line in ps.splitlines()[1:] if line.split()}
            try:
                fg = self.adb.foreground_activity()[0]
            except Exception as exc:
                log_warn("pages.control", exc)
                fg = ""
            rows = []
            for line in out.splitlines():
                line = line.strip()
                if not line.startswith("package:"):
                    continue
                pkg = line[len("package:"):].strip()
                path = ""
                for key, val in labels.items():
                    if key.startswith(pkg + "|"):
                        path = key.split("|", 1)[1]
                        break
                name = labels.get(f"{pkg}|{path}") or apk_stem(path) or pkg.rsplit(".", 1)[-1]
                if pkg == fg:
                    state = "前台"
                elif pkg in alive or any(a.startswith(pkg + ":") for a in alive):
                    state = "后台"
                else:
                    state = "未运行"
                rows.append((name, pkg, state))
            rows.sort(key=lambda r: r[0].lower())
            return rows

        def done(rows):
            self._apps = [(r[0], r[1]) for r in rows]
            table = self.app_table
            table.setRowCount(len(rows))
            table.setSortingEnabled(False)
            for i, (name, pkg, state) in enumerate(rows):
                it0 = SortableItem(name)
                it0.setToolTip(name)
                it1 = SortableItem(pkg)
                it1.setToolTip(pkg)
                it2 = SortableItem(state, {"前台": 0, "后台": 1, "未运行": 2}.get(state, 3))
                it2.setTextAlignment(Qt.AlignCenter)
                it2.setForeground(QColor({"前台": "#15803D",
                                          "后台": "#1D4ED8"}.get(state, "#94A3B8")))
                table.setItem(i, 0, it0)
                table.setItem(i, 1, it1)
                table.setItem(i, 2, it2)
            table.setSortingEnabled(True)

        self.worker(job, on_done=done,
                    on_fail=lambda e: self.main.banner.show_msg(
                        f"读取应用列表失败：{e}", "err"))

    def _selected_app_pkg(self):
        items = self.app_table.selectedItems()
        if not items:
            return ""
        return self.app_table.item(items[0].row(), 1).text().strip()

    def launch_selected_app(self):
        pkg = self._selected_app_pkg()
        if not pkg or not self.require_device():
            return
        out = self.adb.shell(f"monkey -p {pkg} -c android.intent.category.LAUNCHER 1")
        ok = "injected" in (out or "").lower()
        self.main.banner.show_msg(
            f"已打开 {pkg}" if ok else (out.strip()[:120] or "启动失败"),
            "ok" if ok else "err", 4000)
        if ok:
            QTimer.singleShot(600, self.refresh_foreground)

    def stop_selected_app(self):
        pkg = self._selected_app_pkg()
        if not pkg or not self.require_device():
            return
        self.adb.shell(f"am force-stop {pkg}")
        self.main.banner.show_msg(f"已停止 {pkg}", "ok", 4000)
        QTimer.singleShot(400, self.refresh_apps)

    def uninstall_selected_app(self):
        pkg = self._selected_app_pkg()
        if pkg:
            self._uninstall(pkg)

    def _uninstall(self, pkg):
        if not self.require_device():
            return
        if danger_confirm(self, "确认卸载", f"确认卸载 {pkg}？\n该应用的本地数据将一并删除，且不可恢复。",
                           tag="pages.control", action="确认卸载") != QMessageBox.Yes:
            return

        def job():
            return self.adb.shell(f"pm uninstall {pkg}")

        def done(out):
            self.main.banner.show_msg((out or "卸载完成").strip()[:120], "ok", 6000)
            self.fg_pkg.setText("—")
            self.fg_act.setText("—")
            self.main.page("应用管理").refresh_list()
            self.refresh_apps()

        self.worker(job, on_done=done,
                    on_fail=lambda e: self.main.banner.show_msg(f"卸载失败：{e}", "err", 6000))

    def _export_apk(self, pkg):
        out = self.adb.shell(f"pm path {pkg}")
        paths = [ln.strip()[len("package:"):] for ln in out.splitlines()
                 if ln.strip().startswith("package:")]
        if not paths:
            QMessageBox.warning(self, "导出失败", "未找到该应用的 APK 路径。")
            return
        d = QFileDialog.getExistingDirectory(self, "选择 APK 保存目录")
        if not d:
            return
        self.main.set_busy(True, "导出 APK…")
        okn = 0
        for rp in paths:
            rc, _, _ = self.adb.pull(rp, str(Path(d) / Path(rp).name), timeout=300)
            okn += 1 if rc == 0 else 0
        self.main.set_busy(False)
        self.main.banner.show_msg(f"已导出 {okn}/{len(paths)} 个 APK 到 {d}",
                                  "ok" if okn else "err", 6000)

    # ---------- 应用预设 ----------
    def _presets(self):
        data = self.main.cfg["app_presets"] or []
        return [p for p in data if isinstance(p, dict) and p.get("pkg")]

    def refresh_presets(self):
        presets = self._presets()
        table = self.preset_table
        table.blockSignals(True)
        table.setRowCount(len(presets))
        for i, p in enumerate(presets):
            it0 = QTableWidgetItem(p.get("name") or p["pkg"])
            it1 = QTableWidgetItem(p["pkg"])
            it1.setToolTip(p["pkg"])
            it2 = QTableWidgetItem("")
            it2.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled)
            it2.setCheckState(Qt.Checked if p.get("autostart") else Qt.Unchecked)
            table.setItem(i, 0, it0)
            table.setItem(i, 1, it1)
            table.setItem(i, 2, it2)
        table.blockSignals(False)

    def _preset_checked(self, item):
        if item.column() != 2:
            return
        pkg = self.preset_table.item(item.row(), 1).text().strip()
        presets = self._presets()
        for p in presets:
            if p["pkg"] == pkg:
                p["autostart"] = item.checkState() == Qt.Checked
        self.main.cfg["app_presets"] = presets

    def add_preset(self):
        if not self._apps:
            self.refresh_apps()
            QMessageBox.information(self, "提示", "正在读取应用列表，请稍候再点「添加」。")
            return
        items = [f"{name}　·　{pkg}" for name, pkg in self._apps]
        choice, ok = QInputDialog.getItem(
            self, "选择要预设的应用", "已安装的第三方应用：", items, 0, False)
        if not ok or not choice:
            return
        name, pkg = [x.strip() for x in choice.split("　·　")]
        presets = [p for p in self._presets() if p["pkg"] != pkg]
        presets.append({"name": name, "pkg": pkg, "autostart": False})
        self.main.cfg["app_presets"] = presets
        self.refresh_presets()
        self.main.banner.show_msg(f"已添加预设：{name}", "ok", 4000)

    def remove_preset(self):
        items = self.preset_table.selectedItems()
        if not items:
            return
        pkg = self.preset_table.item(items[0].row(), 1).text().strip()
        if QMessageBox.question(self, "删除预设", f"删除 {pkg} 的预设？") != QMessageBox.Yes:
            return
        self.main.cfg["app_presets"] = [p for p in self._presets() if p["pkg"] != pkg]
        self.refresh_presets()

    def launch_preset(self):
        items = self.preset_table.selectedItems()
        if not items:
            QMessageBox.information(self, "提示", "请先在列表中选中一个预设。")
            return
        pkg = self.preset_table.item(items[0].row(), 1).text().strip()
        if not self.require_device():
            return
        out = self.adb.shell(f"monkey -p {pkg} -c android.intent.category.LAUNCHER 1")
        ok = "injected" in (out or "").lower()
        self.main.banner.show_msg(
            f"已拉起 {pkg}" if ok else (out.strip()[:120] or "启动失败"),
            "ok" if ok else "err", 5000)
        if ok:
            QTimer.singleShot(600, self.refresh_foreground)

    # ---------- 快捷操作 ----------
    def _mem_available(self):
        """可用内存：优先 MemAvailable；旧内核（如 Android 6 的 3.10）没有这一项，
        退回 MemFree + Cached，口径略保守但不会显示 0。"""
        free = cached = total = 0
        avail = 0
        try:
            for line in self.adb.shell("cat /proc/meminfo").splitlines():
                parts = line.split()
                if len(parts) < 2 or not parts[1].isdigit():
                    continue
                key, val = parts[0].rstrip(":"), int(parts[1]) * 1024
                if key == "MemAvailable":
                    avail = val
                elif key == "MemFree":
                    free = val
                elif key in ("Cached", "SReclaimable"):
                    cached += val
                elif key == "MemTotal":
                    total = val
        except Exception as exc:
            log_warn("pages.control", exc)
        if avail:
            return avail
        return min(total, free + cached) if total else free

    def quick_clean_background(self):
        """结束所有第三方应用的进程（跳过当前前台），并对比清理前后的可用内存。"""
        if not self.require_device():
            return
        self.quick_status.setText("正在清理后台应用…")

        def job():
            before = self._mem_available()
            try:
                fg = self.adb.foreground_activity()[0]
            except Exception as exc:
                log_warn("pages.control", exc)
                fg = ""
            out = self.adb.shell("pm list packages -3")
            pkgs = [line.strip()[len("package:"):] for line in out.splitlines()
                    if line.strip().startswith("package:")]
            done = 0
            for pkg in pkgs:
                if pkg == fg:
                    continue
                try:
                    self.adb.shell(f"am force-stop {pkg}", timeout=15)
                    done += 1
                except Exception as exc:
                    log_warn("pages.control", exc)
            return done, len(pkgs), fg, before, self._mem_available()

        def done(res):
            n, total, fg, before, after = res
            saved = max(0, after - before)
            skip = f"（跳过前台 {fg}）" if fg else ""
            self.quick_status.setText(
                f"已结束 {n}/{total} 个第三方应用{skip}；可用内存 "
                f"{before / 1073741824:.2f} → {after / 1073741824:.2f} GB"
                + (f"，释放 {saved / 1048576:.0f} MB" if saved else ""))

        self.worker(job, on_done=done,
                    on_fail=lambda e: self.quick_status.setText(f"清理失败：{e}"))

    def quick_trim_caches(self):
        if not self.require_device():
            return
        self.quick_status.setText("正在清理应用缓存…")

        def job():
            before = self._mem_available()
            out = self.adb.shell("pm trim-caches 999G", timeout=90)
            return out.strip(), before, self._mem_available()

        def done(res):
            out, before, after = res
            self.quick_status.setText(
                f"缓存清理完成（{out[:60] or '无输出'}）；可用内存 "
                f"{before / 1073741824:.2f} → {after / 1073741824:.2f} GB")

        self.worker(job, on_done=done,
                    on_fail=lambda e: self.quick_status.setText(f"清理缓存失败：{e}"))

    def apply_display_settings(self):
        """Apply user-selected brightness and orientation over the active ADB link."""
        if not self.require_device():
            return
        brightness = self.display_brightness.value()
        rotation = self.display_rotation.currentData()
        commands = [f"settings put system screen_brightness {brightness}"]
        if rotation == "auto":
            commands.extend(("settings put system accelerometer_rotation 1",))
        else:
            angle = {"portrait": 0, "landscape": 1, "reverse": 2}.get(rotation, 0)
            commands.extend(("settings put system accelerometer_rotation 0",
                             f"settings put system user_rotation {angle}"))
        try:
            for command in commands:
                self.adb.shell(command)
            self.quick_status.setText("屏幕亮度与方向设置已发送")
            self.main.banner.show_msg("显示设置已应用到设备", "ok", 4000)
        except Exception as exc:
            log_warn("pages.control", exc)
            self.quick_status.setText(f"应用显示设置失败：{exc}")
            self.main.banner.show_msg(f"应用显示设置失败：{exc}", "err", 6000)

    def quick_mute(self):
        if not self.require_device():
            return
        self.adb.shell("input keyevent 164")
        self.quick_status.setText("已发送静音键（VOLUME_MUTE）")

    def quick_open_settings(self):
        if not self.require_device():
            return
        out = self.adb.shell("am start -a android.settings.SETTINGS")
        ok = "Error" not in out and "Exception" not in out
        self.quick_status.setText(
            "已在设备上打开系统设置" if ok else (out.strip()[:100] or "打开设置失败"))

    def open_system_tools(self):
        """打开系统工具集对话框（分辨率/DPI、动画缩放、默认桌面、时区、预装停用）。"""
        if not self.require_device():
            return
        SystemToolsDialog(self.main).exec()

    def quick_show_activity(self):
        if not self.require_device():
            return
        pkg, act = self.adb.foreground_activity()
        self.fg_pkg.setText(pkg or "未获取")
        self.fg_act.setText(act or "—")
        self.quick_status.setText(f"当前前台：{pkg or '未获取'}　{act or ''}".strip())

    # ---------- 按键宏 ----------
    def _macros(self):
        data = self.main.cfg["key_macros"] or []
        return [m for m in data if isinstance(m, dict) and m.get("steps")]

    def refresh_macros(self):
        rows = self._macros()
        table = self.macro_table
        table.setRowCount(len(rows))
        for i, m in enumerate(rows):
            it0 = QTableWidgetItem(m.get("name") or f"宏 {i + 1}")
            it1 = QTableWidgetItem(str(len(m["steps"])))
            it1.setTextAlignment(Qt.AlignCenter)
            table.setItem(i, 0, it0)
            table.setItem(i, 1, it1)
        self.macro_status.setText(
            "尚未录制。点「开始录制」后在遥控器上按键。" if not rows
            else f"已保存 {len(rows)} 个宏；选中后「回放」，双击行也可回放。")

    def start_macro(self):
        if not self.require_device():
            return
        self._macro_buf = []
        self._macro_rec = True
        self._macro_last = time.time()
        self.btn_macro_rec.setEnabled(False)
        self.btn_macro_save.setEnabled(True)
        self.macro_status.setText("录制中：请在遥控器上按键（方向键与功能键都会记录）…")

    def stop_macro(self):
        self._macro_rec = False
        self.btn_macro_rec.setEnabled(True)
        self.btn_macro_save.setEnabled(False)
        buf = getattr(self, "_macro_buf", [])
        if not buf:
            self.macro_status.setText("本次没有记录到按键")
            return
        name, ok = QInputDialog.getText(self, "保存按键宏",
                                        f"已记录 {len(buf)} 步，命名为：",
                                        text=f"宏 {len(self._macros()) + 1}")
        if not ok or not name.strip():
            self.macro_status.setText("已取消保存")
            return
        macros = self._macros()
        macros.append({"name": name.strip(), "steps": buf})
        self.main.cfg["key_macros"] = macros
        self.refresh_macros()

    def _selected_macro(self):
        items = self.macro_table.selectedItems()
        return -1 if not items else items[0].row()

    def play_macro(self):
        idx = self._selected_macro()
        if idx < 0:
            QMessageBox.information(self, "提示", "请先选择一个宏（单击该行）。")
            return
        if not self.require_device():
            return
        macro = self._macros()[idx]
        self._play_steps = list(macro["steps"])
        self._play_index = 0
        self.macro_status.setText(f"回放中：{macro.get('name')}")
        QTimer.singleShot(150, self._play_next)

    def _play_next(self):
        steps = getattr(self, "_play_steps", [])
        i = getattr(self, "_play_index", 0)
        if i >= len(steps):
            self.macro_status.setText(f"回放完成，共 {len(steps)} 步")
            return
        step = steps[i]
        self._play_index = i + 1
        try:
            self.key(step.get("code", "BACK"), quiet=True)
        except Exception as exc:
            log_warn("pages.control", exc)
            self.macro_status.setText(f"回放失败：{exc}")
            return
        if self._play_index >= len(steps):
            self.macro_status.setText(f"回放完成，共 {len(steps)} 步")
            return
        gap = steps[self._play_index].get("gap", 400)
        QTimer.singleShot(max(120, min(int(gap), 10000)), self._play_next)

    def delete_macro(self):
        idx = self._selected_macro()
        if idx < 0:
            return
        macros = self._macros()
        name = macros[idx].get("name", "")
        if QMessageBox.question(self, "删除宏", f"删除「{name}」？") != QMessageBox.Yes:
            return
        macros.pop(idx)
        self.main.cfg["key_macros"] = macros
        self.refresh_macros()


