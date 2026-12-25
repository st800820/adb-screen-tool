# -*- coding: utf-8 -*-
"""远程控制页：遥控器、触屏镜像、系统工具集。"""

import re
import threading
import time

from pathlib import Path
from PySide6.QtCore import (
    Qt, QTimer, QRunnable, QThreadPool, QSize, QObject, Signal,
)
from PySide6.QtGui import QPixmap, QColor, QImage
from PySide6.QtWidgets import (
    QApplication, QWidget, QLabel, QPushButton, QLineEdit, QSpinBox, QComboBox, QCheckBox,
    QVBoxLayout, QHBoxLayout, QGridLayout, QListWidget, QTableWidget, QTableWidgetItem,
    QHeaderView, QFileDialog, QMessageBox, QScrollArea, QFrame, QSizePolicy, QTabWidget,
    QDialog, QInputDialog, QAbstractItemView, QStackedWidget,
)

from ..core.adb import AdbClient, Worker, _keep
from ..core.compat import apk_stem
from ..core.emmc import _is_root, _root_sh
from ..core.paths import app_dir, asset_path
from ..core.sysparse import (
    parse_disabled_packages, parse_home_activities, parse_resolve_component, parse_wm_density,
    parse_wm_size,
)
from ..ui.icons import key_icon
from ..ui.widgets import BasePage, Card, HoldRepeatButton, SortableItem, add_page_header
from .files import FilePanel


class ControlPage(BasePage):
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

        root = add_page_header(self, "远程控制", "Remote Control")
        tabs = QTabWidget()
        tabs.setObjectName("FlatTabs")
        tabs.setDocumentMode(True)
        # 文档模式下 QTabBar 会按系统浅色调画一条基线，深色模式下成白线，关掉
        tabs.tabBar().setDrawBase(False)
        root.addWidget(tabs, 1)

        def _tab():
            w = QWidget()
            lay = QVBoxLayout(w)
            lay.setContentsMargins(0, 8, 0, 0)
            lay.setSpacing(12)
            return w, lay

        # ================= Tab 1：遥控器 + 文本推送 =================
        t_remote, remote_lay = _tab()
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
        except Exception:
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

        # ================= Tab 2：文件传输 =================
        t_file, file_lay = _tab()
        self.file = FilePanel(main)
        self.embedded_pages = [self.file]
        file_lay.addWidget(self.file, 1)
        tabs.addTab(t_file, "文件传输")

        # ================= Tab 3：显示与系统 =================
        t_sys, sys_lay = _tab()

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

        # ================= Tab 4：自动化（应用预设 + 按键宏） =================
        t_auto, auto_lay = _tab()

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

        self.refresh_presets()
        self.refresh_macros()
        self.refresh_scripts()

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
                except Exception:
                    pass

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
            except Exception:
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
        if QMessageBox.warning(
                self, "确认清理数据",
                f"将清除 {pkg} 的全部本地数据（不可恢复）。\n\n确定继续？",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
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
            except Exception:
                ps = ""
            alive = {l.split()[-1] for l in ps.splitlines()[1:] if l.split()}
            try:
                fg = self.adb.foreground_activity()[0]
            except Exception:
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
        if QMessageBox.warning(
                self, "确认卸载",
                f"确认卸载 {pkg}？\n该应用的本地数据将一并删除，且不可恢复。",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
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
        except Exception:
            pass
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
            except Exception:
                fg = ""
            out = self.adb.shell("pm list packages -3")
            pkgs = [l.strip()[len("package:"):] for l in out.splitlines()
                    if l.strip().startswith("package:")]
            done = 0
            for pkg in pkgs:
                if pkg == fg:
                    continue
                try:
                    self.adb.shell(f"am force-stop {pkg}", timeout=15)
                    done += 1
                except Exception:
                    pass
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


    # ---------- 自动化脚本（v1.19：步骤编排 / 录制 / 条件等待 / 导入导出） ----------
    def _scripts(self):
        data = self.main.cfg["scripts"] or []
        return [s for s in data if isinstance(s, dict) and isinstance(s.get("steps"), list)]

    def _save_scripts(self, scripts):
        self.main.cfg["scripts"] = scripts

    def _current_script(self):
        scripts = self._scripts()
        idx = self.cmb_script.currentIndex()
        if 0 <= idx < len(scripts):
            return scripts[idx], idx
        return None, -1

    def _selected_script_row(self):
        items = self.script_table.selectedItems()
        return -1 if not items else items[0].row()

    def refresh_scripts(self, select=None):
        """刷新脚本下拉框与步骤表；首次升级时把旧版按键宏迁移为脚本。"""
        from macro_script import scripts_from_legacy_macros
        scripts = self._scripts()
        if not scripts and (self.main.cfg["key_macros"] or []):
            conv = scripts_from_legacy_macros(self.main.cfg["key_macros"])
            if conv:
                self._save_scripts(conv)
                scripts = self._scripts()
        cur = select if select is not None else self.cmb_script.currentText()
        self.cmb_script.blockSignals(True)
        self.cmb_script.clear()
        for s in scripts:
            self.cmb_script.addItem(s.get("name") or "未命名脚本")
        idx = self.cmb_script.findText(cur) if cur else -1
        if idx >= 0:
            self.cmb_script.setCurrentIndex(idx)
        self.cmb_script.blockSignals(False)
        self.refresh_script_steps()

    def _render_script_rows(self, steps):
        from macro_script import describe_step, step_type_label
        table = self.script_table
        table.setRowCount(len(steps))
        for i, st in enumerate(steps):
            try:
                label = step_type_label(st)
                desc = describe_step(st)
            except Exception:
                label, desc = "?", str(st)
            it0 = QTableWidgetItem(str(i + 1))
            it0.setTextAlignment(Qt.AlignCenter)
            table.setItem(i, 0, it0)
            table.setItem(i, 1, QTableWidgetItem(label))
            it2 = QTableWidgetItem(desc)
            it2.setToolTip(desc)
            table.setItem(i, 2, it2)

    def refresh_script_steps(self):
        if getattr(self, "_script_rec", False):
            self._render_script_rows(self._script_buf)
            return
        script, _idx = self._current_script()
        steps = list(script.get("steps") or []) if script else []
        self._render_script_rows(steps)
        if self._script_running:
            return
        if script:
            self.script_status.setText(
                f"当前脚本「{script.get('name')}」共 {len(steps)} 步；双击步骤可编辑，"
                "「回放」在后台线程执行，可随时「停止回放」。")
        else:
            self.script_status.setText(
                "尚无脚本：点「开始录制」后操作遥控器 / 真投屏，或点「新建」再「插入步骤…」。")

    # ----- 录制 -----
    def start_script_rec(self):
        if not self.require_device():
            return
        if self._script_running:
            self.script_status.setText("脚本正在回放中，请先停止回放再录制。")
            return
        self._script_rec = True
        self._script_buf = []
        self._script_last = time.time()
        self.btn_script_rec.setEnabled(False)
        self.btn_script_save.setEnabled(True)
        self._render_script_rows([])
        self.script_status.setText(
            "录制中：在遥控器按键、文本推送，或在「真投屏 / 触控镜像」里点击、滑动，"
            "都会记入脚本（点「停止并保存」结束）…")

    def _record_step(self, step):
        """录制脚本：追加一步；与上一步间隔 ≥ 700 ms 时自动补一条 wait 步骤。"""
        if not getattr(self, "_script_rec", False):
            return
        now = time.time()
        gap = int((now - getattr(self, "_script_last", now)) * 1000)
        self._script_last = now
        buf = self._script_buf
        if buf and gap >= 700 and buf[-1].get("op") != "wait":
            buf.append({"op": "wait", "ms": max(100, min(gap, 30000) // 50 * 50)})
        if step.get("op") == "key":
            step = dict(step)
            step["gap"] = max(120, min(gap, 10000))
        buf.append(step)
        self._render_script_rows(buf)
        self.script_status.setText(
            f"录制中：已记录 {len(buf)} 步（点「停止并保存」结束；真投屏里的点击/滑动也会记入）")

    def record_pointer(self, op, *args):
        """触控镜像 / 真投屏鼠标操作回调：录制脚本时记入 tap / swipe 步骤。"""
        if not getattr(self, "_script_rec", False):
            return
        try:
            if op == "tap":
                self._record_step({"op": "tap", "x": int(args[0]), "y": int(args[1])})
            elif op == "swipe":
                self._record_step({"op": "swipe", "x1": int(args[0]), "y1": int(args[1]),
                                   "x2": int(args[2]), "y2": int(args[3]),
                                   "ms": int(args[4])})
        except Exception:
            pass

    def stop_script_rec(self):
        self._script_rec = False
        self.btn_script_rec.setEnabled(True)
        self.btn_script_save.setEnabled(False)
        buf = list(self._script_buf)
        if not buf:
            self.refresh_script_steps()
            self.script_status.setText("本次没有记录到步骤")
            return
        name, ok = QInputDialog.getText(
            self, "保存自动化脚本", f"已记录 {len(buf)} 步，命名为：",
            text=f"脚本 {len(self._scripts()) + 1}")
        if not ok or not name.strip():
            self.refresh_script_steps()
            self.script_status.setText("已取消保存")
            return
        name = name.strip()
        scripts = self._scripts()
        scripts.append({"name": name, "steps": buf})
        self._save_scripts(scripts)
        self.refresh_scripts(select=name)
        self.script_status.setText(f"已保存脚本「{name}」，共 {len(buf)} 步；点「回放」执行。")
        self.main.banner.show_msg(f"已保存脚本：{name}（{len(buf)} 步）", "ok", 4000)

    # ----- 回放 -----
    def play_script(self):
        from macro_script import ScriptError, normalize_script, run_script
        if self._script_running:
            self.script_status.setText("已有脚本在回放中，请先「停止回放」。")
            return
        script, _idx = self._current_script()
        if not script:
            QMessageBox.information(self, "提示", "请先选择或新建一个脚本。")
            return
        try:
            script = normalize_script(script)
        except ScriptError as exc:
            QMessageBox.warning(self, "脚本不合法", str(exc))
            return
        if not self.require_device():
            return
        adb = self.adb
        serial = self.main.serial
        shot_dir = self.main.save_dir() / "script_shots"
        stop_ev = threading.Event()
        self._script_stop = stop_ev
        self._script_running = True
        relay = _ScriptLog()
        relay.event.connect(self._on_script_event)
        self._script_relay = relay
        self.script_status.setText(f"回放中：{script['name']}（{len(script['steps'])} 步）…")
        self.main.banner.show_msg(f"开始回放脚本：{script['name']}", "info", 3000)

        def job():
            return run_script(adb, script, serial, stop_event=stop_ev,
                              screenshot_dir=shot_dir, log=relay.event.emit)

        self._script_worker = self.worker(
            job, on_done=self._on_script_played,
            on_fail=lambda e: self._finish_script_play(False, str(e)))

    def _on_script_event(self, ev):
        """回放线程的进度事件（经信号排队回到 UI 线程）。"""
        t = ev.get("type")
        if t == "step_start":
            i = ev.get("index", 0)
            self.script_status.setText(
                f"回放中 {i + 1}/{ev.get('total', 0)}：{ev.get('detail', '')}")
            if not self._script_rec and 0 <= i < self.script_table.rowCount():
                self.script_table.selectRow(i)
        elif t == "info":
            self.script_status.setText(f"回放中：{ev.get('detail', '')}")
        elif t == "step_fail":
            self.script_status.setText(
                f"第 {ev.get('index', 0) + 1} 步失败：{ev.get('detail', '')}")

    def _finish_script_play(self, ok, err=""):
        self._script_running = False
        self._script_stop = None
        msg = f"回放失败：{err}"
        self.script_status.setText(msg)
        if not ok:
            self.main.banner.show_msg(msg, "err", 6000)

    def _on_script_played(self, res):
        self._script_running = False
        self._script_stop = None
        if not isinstance(res, dict):
            self._finish_script_play(False, "未知结果")
            return
        script, _idx = self._current_script()
        name = (script or {}).get("name") or ""
        if res.get("ok"):
            shots = res.get("screenshots") or []
            tail = f"，截屏 {len(shots)} 张 → {Path(shots[0]).parent}" if shots else ""
            msg = f"回放完成：{name}，共 {res.get('executed', 0)} 步{tail}"
            self.script_status.setText(msg)
            self.main.banner.show_msg(msg, "ok", 5000)
        elif res.get("stopped"):
            self.script_status.setText(
                f"回放已停止（已执行 {res.get('executed', 0)}/{res.get('total', 0)} 步）")
        else:
            msg = f"回放失败（第 {res.get('executed', 0) + 1} 步）：{res.get('error', '')}"
            self.script_status.setText(msg)
            self.main.banner.show_msg(msg, "err", 6000)
        if not self._script_rec and self.script_table.rowCount():
            self.script_table.clearSelection()

    def stop_script_play(self):
        if self._script_running and self._script_stop is not None:
            self._script_stop.set()
            self.script_status.setText("正在停止回放…")
        else:
            self.script_status.setText("当前没有在回放。")

    # ----- 步骤编辑 -----
    def insert_script_step(self):
        from macro_script import describe_step
        script, idx = self._current_script()
        if not script:
            QMessageBox.information(self, "提示", "请先点「新建」创建一个脚本，再插入步骤。")
            return
        dlg = ScriptStepDialog(self)
        if dlg.exec() != QDialog.Accepted or not dlg.result_step:
            return
        scripts = self._scripts()
        steps = list(scripts[idx].get("steps") or [])
        row = self._selected_script_row()
        pos = len(steps) if row < 0 else min(row + 1, len(steps))
        steps.insert(pos, dlg.result_step)
        name = scripts[idx].get("name") or "未命名脚本"
        scripts[idx] = {"name": name, "steps": steps}
        self._save_scripts(scripts)
        self.refresh_scripts(select=name)
        self.script_table.selectRow(pos)
        self.script_status.setText(
            f"已插入第 {pos + 1} 步：{describe_step(dlg.result_step)}（共 {len(steps)} 步）")

    def edit_script_step(self):
        from macro_script import describe_step
        script, idx = self._current_script()
        row = self._selected_script_row()
        if not script or row < 0:
            QMessageBox.information(self, "提示", "请先在步骤列表里选中一行（双击也可编辑）。")
            return
        steps = list(script.get("steps") or [])
        if row >= len(steps):
            return
        dlg = ScriptStepDialog(self, step=steps[row])
        if dlg.exec() != QDialog.Accepted or not dlg.result_step:
            return
        steps[row] = dlg.result_step
        scripts = self._scripts()
        name = scripts[idx].get("name") or "未命名脚本"
        scripts[idx] = {"name": name, "steps": steps}
        self._save_scripts(scripts)
        self.refresh_scripts(select=name)
        self.script_table.selectRow(row)
        self.script_status.setText(
            f"已更新第 {row + 1} 步：{describe_step(steps[row])}")

    def delete_script_step(self):
        script, idx = self._current_script()
        rows = sorted({it.row() for it in self.script_table.selectedItems()}, reverse=True)
        if not script or not rows:
            QMessageBox.information(self, "提示", "请先选中要删除的步骤。")
            return
        steps = list(script.get("steps") or [])
        for r in rows:
            if 0 <= r < len(steps):
                steps.pop(r)
        scripts = self._scripts()
        name = scripts[idx].get("name") or "未命名脚本"
        scripts[idx] = {"name": name, "steps": steps}
        self._save_scripts(scripts)
        self.refresh_scripts(select=name)
        self.script_status.setText(f"已删除 {len(rows)} 步，剩余 {len(steps)} 步")

    def move_script_step(self, delta):
        script, idx = self._current_script()
        row = self._selected_script_row()
        if not script or row < 0:
            QMessageBox.information(self, "提示", "请先选中要移动的步骤。")
            return
        steps = list(script.get("steps") or [])
        new = row + delta
        if new < 0 or new >= len(steps):
            return
        steps[row], steps[new] = steps[new], steps[row]
        scripts = self._scripts()
        name = scripts[idx].get("name") or "未命名脚本"
        scripts[idx] = {"name": name, "steps": steps}
        self._save_scripts(scripts)
        self.refresh_scripts(select=name)
        self.script_table.selectRow(new)
        self.script_status.setText(f"已移动第 {row + 1} 步 → 第 {new + 1} 步")

    # ----- 脚本管理 / 导入导出 -----
    def new_script(self):
        name, ok = QInputDialog.getText(
            self, "新建脚本", "脚本名称：", text=f"脚本 {len(self._scripts()) + 1}")
        if not ok or not name.strip():
            return
        name = name.strip()
        scripts = self._scripts()
        scripts.append({"name": name, "steps": []})
        self._save_scripts(scripts)
        self.refresh_scripts(select=name)
        self.script_status.setText(f"已新建脚本「{name}」：点「插入步骤…」添加步骤，或「开始录制」。")

    def rename_script(self):
        script, idx = self._current_script()
        if not script:
            return
        old = script.get("name") or ""
        name, ok = QInputDialog.getText(self, "重命名脚本", "新名称：", text=old)
        if not ok or not name.strip() or name.strip() == old:
            return
        name = name.strip()
        scripts = self._scripts()
        scripts[idx] = {"name": name, "steps": list(script.get("steps") or [])}
        self._save_scripts(scripts)
        self.refresh_scripts(select=name)
        self.script_status.setText(f"已重命名为「{name}」")

    def delete_script(self):
        script, idx = self._current_script()
        if not script:
            return
        name = script.get("name") or ""
        n = len(script.get("steps") or [])
        if QMessageBox.question(self, "删除脚本", f"删除脚本「{name}」（{n} 步）？") != QMessageBox.Yes:
            return
        scripts = self._scripts()
        scripts.pop(idx)
        self._save_scripts(scripts)
        self.refresh_scripts()
        self.script_status.setText(f"已删除脚本「{name}」")

    def import_scripts(self):
        from macro_script import ScriptError, loads_scripts
        p, _ = QFileDialog.getOpenFileName(
            self, "导入自动化脚本", str(app_dir()), "脚本 JSON (*.json);;所有文件 (*.*)")
        if not p:
            return
        try:
            incoming = loads_scripts(Path(p).read_text(encoding="utf-8"))
        except ScriptError as exc:
            QMessageBox.warning(self, "导入失败", str(exc))
            return
        except Exception as exc:                      # noqa: BLE001
            QMessageBox.warning(self, "导入失败", f"读取文件失败：{exc}")
            return
        scripts = self._scripts()
        existing = {s.get("name") for s in scripts}
        first = ""
        for s in incoming:
            name = s.get("name") or "导入脚本"
            base, k = name, 2
            while name in existing:
                name = f"{base} ({k})"
                k += 1
            existing.add(name)
            scripts.append({"name": name, "steps": s["steps"]})
            first = first or name
        self._save_scripts(scripts)
        self.refresh_scripts(select=first)
        self.script_status.setText(f"已导入 {len(incoming)} 个脚本：{first}")

    def export_script(self):
        from macro_script import ScriptError, dumps_script
        script, _idx = self._current_script()
        if not script:
            QMessageBox.information(self, "提示", "没有可导出的脚本。")
            return
        try:
            text = dumps_script(script)
        except ScriptError as exc:
            QMessageBox.warning(self, "无法导出", str(exc))
            return
        safe = re.sub(r'[\\/:*?"<>|\s]+', "_", script.get("name") or "script")[:40] or "script"
        p, _ = QFileDialog.getSaveFileName(
            self, "导出自动化脚本", str(app_dir() / f"{safe}.json"), "脚本 JSON (*.json)")
        if not p:
            return
        try:
            Path(p).write_text(text, encoding="utf-8")
        except Exception as exc:                      # noqa: BLE001
            QMessageBox.warning(self, "导出失败", f"写入文件失败：{exc}")
            return
        self.script_status.setText(f"已导出脚本「{script.get('name')}」→ {p}")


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
        return {"op": op}

    def accept(self):
        from macro_script import ScriptError, normalize_step
        try:
            self.result_step = normalize_step(self._raw(), 0)
        except ScriptError as exc:
            QMessageBox.warning(self, "步骤不合法", str(exc))
            return
        super().accept()


class TouchMirrorDialog(QDialog):
    """触控镜像窗：截屏轮询实时画面 + scrcpy 触控注入（对标开心电视助手直控）。

    画面：exec-out screencap 轮询（约 0.8s/帧，带宽占用远低于视频流）；
    注入：scrcpy 控制通道（低延迟），不可用时自动回退 adb input tap/swipe。
    """

    REFRESH_MS = 800

    def __init__(self, main):
        super().__init__(main)
        self.main = main
        self.session = None       # scrcpy TouchSession
        self.session_ok = False
        self._press_pos = None
        self._img_size = (0, 0)
        self._busy = False
        self.setWindowTitle("触控镜像（鼠标直控设备）")
        self.resize(430, 720)
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(8)

        head = QHBoxLayout()
        title = QLabel("触控镜像")
        title.setObjectName("DialogTitle")
        head.addWidget(title)
        head.addStretch(1)
        head.addWidget(QLabel(f"{self.main.serial}"))
        root.addLayout(head)

        self.preview = QLabel("正在建立画面…")
        self.preview.setObjectName("PreviewBox")
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setMinimumSize(380, 500)
        self.preview.setCursor(Qt.PointingHandCursor)
        self.preview.mousePressEvent = self._press
        self.preview.mouseReleaseEvent = self._release
        root.addWidget(self.preview, 1)

        self.status = QLabel("启动中…")
        self.status.setObjectName("Hint")
        self.status.setWordWrap(True)
        root.addWidget(self.status)
        row = QHBoxLayout()
        self.chk_session = QCheckBox("scrcpy 触控注入（推荐，低延迟）")
        self.chk_session.setChecked(True)
        self.chk_session.toggled.connect(self._rebuild_session)
        row.addWidget(self.chk_session)
        row.addStretch(1)
        btn_close = QPushButton("关闭")
        btn_close.clicked.connect(self.close)
        row.addWidget(btn_close)
        root.addLayout(row)

        wh = self._screen_wh()
        self.wh = wh
        self._start_session()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh_preview)
        self.timer.start(self.REFRESH_MS)
        self.drain_timer = QTimer(self)
        self.drain_timer.timeout.connect(self._drain)
        self.drain_timer.start(4000)
        self.refresh_preview()

    # ---------- 会话 ----------
    def _screen_wh(self):
        try:
            out = self.main.adb.shell("wm size")
            seg = out.strip().splitlines()[-1]
            wh = tuple(int(x) for x in seg.split(":")[1].strip().split("x"))
            if len(wh) == 2:
                return wh
        except Exception:
            pass
        return (1080, 1920)

    def _start_session(self):
        self._stop_session()
        if not self.chk_session.isChecked():
            self.session = None
            self.session_ok = False
            return
        try:
            from scrcpy_touch import TouchSession
            self.session = TouchSession(
                self.main.adb, self.main.serial,
                asset_path("scrcpy-server.jar"), self.wh[0], self.wh[1])
            self.session.start()
            self.session_ok = True
        except Exception as exc:
            self.session = None
            self.session_ok = False
            self.status.setText(
                f"scrcpy 触控不可用（{str(exc)[:80]}），已回退 adb input 注入。")

    def _stop_session(self):
        if self.session:
            try:
                self.session.stop()
            except Exception:
                pass
        self.session = None
        self.session_ok = False

    def _rebuild_session(self):
        self._start_session()
        if self.session_ok:
            self.status.setText("scrcpy 触控注入已启用。")

    def _drain(self):
        if self.session_ok and self.session:
            self.session.drain()

    # ---------- 画面 ----------
    def refresh_preview(self):
        if self._busy or not self.main.connected:
            return
        self._busy = True
        adb = self.main.adb
        serial = self.main.serial

        def job():
            rc, out, err = adb.run(
                ["-s", serial, "exec-out", "screencap", "-p"],
                timeout=20, binary=True)
            return out if rc == 0 and out[:4] == b"\x89PNG" else b""

        def done(blob):
            self._busy = False
            if blob:
                pm = QPixmap()
                pm.loadFromData(blob, "PNG")
                self._img_size = (pm.width(), pm.height())
                self.preview.setPixmap(pm.scaled(
                    self.preview.size(), Qt.KeepAspectRatio,
                    Qt.SmoothTransformation))
                if not self.status.text():
                    self.status.setText(
                        "鼠标点击=点按，拖拽=滑动；画面每 0.8 秒刷新。")

        def fail(e):
            self._busy = False
            self.preview.setText("画面获取失败（设备断开？）")

        _keep(self.main, self.main_page_worker(job, on_done=done, on_fail=fail))

    def main_page_worker(self, fn, on_done=None, on_fail=None):
        w = Worker(fn)
        if on_done:
            w.signals.done.connect(on_done)
        if on_fail:
            w.signals.fail.connect(on_fail)
        QThreadPool.globalInstance().start(w)
        return w

    # ---------- 鼠标 → 注入 ----------
    def _to_device(self, pos):
        """预览区坐标 → 设备坐标（保持纵横比映射）。"""
        pm = self.preview.pixmap()
        if pm is not None:
            pw, ph = pm.width(), pm.height()
        else:
            pw, ph = self.preview.width(), self.preview.height()
        iw, ih = self._img_size or self.wh
        if not iw or not ih:
            return 0, 0
        ox, oy = (self.preview.width() - pw) / 2, (self.preview.height() - ph) / 2
        x = (pos.x() - ox) / max(pw, 1) * iw
        y = (pos.y() - oy) / max(ph, 1) * ih
        return int(max(0, min(iw - 1, x))), int(max(0, min(ih - 1, y)))

    def _press(self, e):
        if e.button() == Qt.LeftButton:
            self._press_pos = e.position().toPoint()

    def _release(self, e):
        if self._press_pos is None:
            return
        p1, p2 = self._press_pos, e.position().toPoint()
        self._press_pos = None
        d1 = self._to_device(p1)
        dist = ((p2.x() - p1.x()) ** 2 + (p2.y() - p1.y()) ** 2) ** 0.5
        try:
            if dist < 8:
                if self.session_ok:
                    self.session.tap(*d1)
                else:
                    self.main.adb.shell(f"input tap {d1[0]} {d1[1]}", timeout=15)
                self._record_pointer("tap", d1[0], d1[1])
            else:
                d2 = self._to_device(p2)
                if self.session_ok:
                    self.session.swipe(d1[0], d1[1], d2[0], d2[1], 220)
                else:
                    self.main.adb.shell(
                        f"input swipe {d1[0]} {d1[1]} {d2[0]} {d2[1]} 220", timeout=15)
                self._record_pointer("swipe", d1[0], d1[1], d2[0], d2[1], 220)
        except Exception as exc:
            self.status.setText(f"注入失败：{str(exc)[:80]}")

    def _record_pointer(self, op, *args):
        """录制自动化脚本时把鼠标点击/滑动记入脚本（ControlPage.record_pointer）。"""
        try:
            ctl = self.main.page("远程控制")
            if ctl is not None and hasattr(ctl, "record_pointer"):
                ctl.record_pointer(op, *args)
        except Exception:
            pass

    def closeEvent(self, e):
        self.timer.stop()
        self.drain_timer.stop()
        self._stop_session()
        super().closeEvent(e)


class ScreenMirrorDialog(QDialog):
    """真投屏：scrcpy H.264 视频流 → 内置 ffmpeg 软解 → 实时画面（视频流镜像）。

    与「触控镜像」的区别：触控镜像是 screencap 轮询（约 0.8 s/帧）；本窗走 scrcpy 视频流，
    画面随编码器出帧刷新（弱盒子实测 8~15 fps，静止画面不重复出帧属正常）。
    交互：勾选「鼠标直控」后，画面内点击=点按、拖拽=滑动（scrcpy 触控通道，失败回退 adb input）。
    """

    POLL_MS = 33

    def __init__(self, main):
        super().__init__(main)
        from scrcpy_mirror import QUALITY_PRESETS
        self.main = main
        self.mirror = None
        self.session_ok = False      # 控制通道就绪（同一 scrcpy 会话的 control socket）
        self._touch_on = True
        self._press_pos = None
        self._dev_wh = (1080, 1920)
        self._last_seq = 0
        self._frames = 0
        self._t_first = 0.0
        self._t_stat = 0.0
        self._ended = False
        self._presets = QUALITY_PRESETS
        self.setWindowTitle("真投屏（视频流镜像）")
        self.resize(1020, 680)
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(8)

        head = QHBoxLayout()
        title = QLabel("真投屏")
        title.setObjectName("DialogTitle")
        head.addWidget(title)
        self.lbl_dev = QLabel(f"{self.main.serial}")
        self.lbl_dev.setObjectName("Hint")
        head.addWidget(self.lbl_dev)
        head.addStretch(1)
        lab = QLabel("画质")
        lab.setObjectName("FieldLabel")
        head.addWidget(lab)
        self.cmb_quality = QComboBox()
        for name, *_rest in self._presets:
            self.cmb_quality.addItem(name)
        self.cmb_quality.setCurrentIndex(1)
        self.cmb_quality.setFixedWidth(88)
        self.cmb_quality.currentIndexChanged.connect(lambda *_: self.reconnect())
        head.addWidget(self.cmb_quality)
        self.chk_touch = QCheckBox("鼠标直控")
        self.chk_touch.setChecked(True)
        self.chk_touch.setToolTip("画面上点击=点按、拖拽=滑动（scrcpy 触控通道；不可用时回退 adb input）")
        self.chk_touch.toggled.connect(self._toggle_touch)
        head.addWidget(self.chk_touch)
        self.btn_reconnect = QPushButton("重新连接")
        self.btn_reconnect.setObjectName("SoftButton")
        self.btn_reconnect.clicked.connect(self.reconnect)
        head.addWidget(self.btn_reconnect)
        btn_close = QPushButton("关闭")
        btn_close.clicked.connect(self.close)
        head.addWidget(btn_close)
        root.addLayout(head)

        self.view = QLabel("正在连接视频流…")
        self.view.setObjectName("PreviewBox")
        self.view.setAlignment(Qt.AlignCenter)
        self.view.setMinimumSize(960, 520)
        self.view.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.view.setCursor(Qt.PointingHandCursor)
        self.view.mousePressEvent = self._press
        self.view.mouseReleaseEvent = self._release
        root.addWidget(self.view, 1)

        self.status = QLabel("准备中…")
        self.status.setObjectName("Hint")
        self.status.setWordWrap(True)
        root.addWidget(self.status)

        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(self.POLL_MS)
        self.drain_timer = QTimer(self)
        self.drain_timer.timeout.connect(self._drain)
        self.drain_timer.start(4000)
        self._start_all()

    # ---------- 会话 ----------
    def _screen_wh(self):
        try:
            out = self.main.adb.shell_on(self.main.serial, "wm size", timeout=10)
            seg = out.strip().splitlines()[-1]
            wh = tuple(int(x) for x in seg.split(":")[1].strip().split("x"))
            if len(wh) == 2:
                return wh
        except Exception:
            pass
        return (1920, 1080)

    def _start_all(self):
        self._stop_all()
        if not self.main.connected or not self.main.serial:
            self.status.setText("未连接设备。")
            return
        self._ended = False
        self._dev_wh = self._screen_wh()
        idx = max(0, self.cmb_quality.currentIndex())
        name, max_size, long_side, mbps, fps = self._presets[idx]
        from scrcpy_mirror import ScrcpyMirror, box_for
        ff = AdbClient.ffmpeg_path()
        if not ff or not Path(ff).exists():
            self.status.setText("未找到内置 ffmpeg，无法解码视频流（真投屏依赖 ffmpeg 软解）。")
            self.view.setText("缺少 ffmpeg")
            return
        bw, bh = box_for(self._dev_wh, long_side)
        m = ScrcpyMirror(self.main.adb, self.main.serial,
                         asset_path("scrcpy-server.jar"), ff, bw, bh)
        self.status.setText(f"正在连接视频流（{name}：长边 {max_size} / {fps} fps）…")
        QApplication.processEvents()
        t0 = time.time()
        try:
            m.start(max_size=max_size, bit_rate=mbps * 1_000_000, max_fps=fps)
        except Exception as exc:
            try:
                m.stop()
            except Exception:
                pass
            self.view.setText("视频流启动失败")
            self.status.setText(f"视频流启动失败：{str(exc)[:140]}")
            return
        self.mirror = m
        # 视频方向可能与 wm size（自然方向）相反（手机横屏）：按视频宽高比校正设备坐标空间
        dev_w, dev_h = self._dev_wh
        if (m.width > m.height) != (dev_w > dev_h):
            dev_w, dev_h = dev_h, dev_w
        self._dev_wh = (dev_w, dev_h)
        m.set_screen_size(dev_w, dev_h)
        self._last_seq = 0
        self._frames = 0
        self._t_first = time.time()
        self._t_stat = 0.0
        self.view.setText("已连接，等待首帧…")
        self.session_ok = bool(getattr(m, "control_ready", False))
        self._touch_on = self.chk_touch.isChecked()
        note = "" if self.session_ok else "；控制通道未就绪，鼠标走 adb input 注入"
        self.status.setText(
            f"已连接：编码 {m.width}×{m.height} → 显示 {bw}×{bh}（{name}），"
            f"握手 {time.time() - t0:.1f}s；静止画面编码器不重复出帧{note}。")

    def _stop_all(self):
        self._stop_mirror()

    def _stop_mirror(self):
        if self.mirror is not None:
            try:
                self.mirror.stop()
            except Exception:
                pass
        self.mirror = None
        self.session_ok = False

    def reconnect(self):
        self._start_all()

    def _toggle_touch(self, on):
        self._touch_on = bool(on)

    def _drain(self):
        if self.mirror is not None and self.session_ok:
            try:
                self.mirror.drain_control()
            except Exception:
                pass

    # ---------- 画面 ----------
    def _tick(self):
        m = self.mirror
        if m is None:
            return
        got = m.latest()
        if got and got[0] != self._last_seq:
            self._last_seq = got[0]
            img = QImage(got[1], m.box_w, m.box_h, m.box_w * 3, QImage.Format_RGB888)
            pm = QPixmap.fromImage(img.copy())
            self.view.setPixmap(pm.scaled(self.view.size(), Qt.KeepAspectRatio,
                                          Qt.SmoothTransformation))
            self._frames += 1
        now = time.time()
        if now - self._t_stat < 0.5:
            return
        self._t_stat = now
        fps = m.decoded / max(0.001, now - self._t_first)
        note = ""
        if (m.eof or not m.alive) and not self._ended:
            self._ended = True
            self.view.setText("视频流已结束（设备断开或编码器停止）")
            note = " · 视频流已结束" + (f"（{m.stream_error[:60]}）" if m.stream_error else "")
        elif m.stream_error:
            note = f" · {m.stream_error[:60]}"
        idx = max(0, self.cmb_quality.currentIndex())
        self.status.setText(
            f"编码 {m.width}×{m.height} → 显示 {m.box_w}×{m.box_h} · 平均 {fps:.1f} fps · "
            f"已解码 {m.decoded} 帧 · 画质 {self._presets[idx][0]} · "
            f"鼠标{('直控中' if self.session_ok else '注入（adb input）') if self._touch_on else '直控关闭'}{note}")

    # ---------- 鼠标 → 注入 ----------
    def _to_device(self, pos):
        """画面区坐标 → 设备坐标（按实际显示 pixmap 的居中偏移换算）。"""
        pm = self.view.pixmap()
        if pm is not None and not pm.isNull():
            pw, ph = pm.width(), pm.height()
        else:
            pw, ph = self.view.width(), self.view.height()
        iw, ih = self._dev_wh
        ox, oy = (self.view.width() - pw) / 2, (self.view.height() - ph) / 2
        x = (pos.x() - ox) / max(pw, 1) * iw
        y = (pos.y() - oy) / max(ph, 1) * ih
        return int(max(0, min(iw - 1, x))), int(max(0, min(ih - 1, y)))

    def _press(self, e):
        if e.button() == Qt.LeftButton:
            self._press_pos = e.position().toPoint()

    def _release(self, e):
        if self._press_pos is None:
            return
        p1, p2 = self._press_pos, e.position().toPoint()
        self._press_pos = None
        d1 = self._to_device(p1)
        dist = ((p2.x() - p1.x()) ** 2 + (p2.y() - p1.y()) ** 2) ** 0.5
        serial = self.main.serial
        m = self.mirror
        fast = self.session_ok and self._touch_on and m is not None
        try:
            if dist < 8:
                if fast:
                    m.tap(*d1)
                else:
                    self.main.adb.shell_on(serial, f"input tap {d1[0]} {d1[1]}", timeout=15)
                self._record_pointer("tap", d1[0], d1[1])
            else:
                d2 = self._to_device(p2)
                if fast:
                    m.swipe(d1[0], d1[1], d2[0], d2[1], 220)
                else:
                    self.main.adb.shell_on(
                        serial, f"input swipe {d1[0]} {d1[1]} {d2[0]} {d2[1]} 220", timeout=15)
                self._record_pointer("swipe", d1[0], d1[1], d2[0], d2[1], 220)
        except Exception as exc:
            self.status.setText(f"注入失败：{str(exc)[:80]}")

    def _record_pointer(self, op, *args):
        """录制自动化脚本时把鼠标点击/滑动记入脚本（ControlPage.record_pointer）。"""
        try:
            ctl = self.main.page("远程控制")
            if ctl is not None and hasattr(ctl, "record_pointer"):
                ctl.record_pointer(op, *args)
        except Exception:
            pass

    def closeEvent(self, e):
        self.timer.stop()
        self.drain_timer.stop()
        self._stop_all()
        super().closeEvent(e)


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


class SystemToolsDialog(QDialog):
    """系统工具集：分辨率 / DPI、动画缩放、默认桌面、时区、预装应用停用与启用。

    全部走 ADB 原语（wm size / wm density、settings put global、
    cmd package set-home-activity、cmd alarm set-timezone、pm disable-user / enable），
    每次写入后回读设备状态校验；不依赖 root（时区在旧设备上回退 root setprop）。
    """

    ANIM_OPTS = (("关闭 (0)", "0"), ("0.5x", "0.5"), ("1x（默认）", "1.0"),
                 ("1.5x", "1.5"), ("2x", "2"), ("3x", "3"), ("5x", "5"), ("10x", "10"))
    TZ_OPTS = (
        ("Asia/Shanghai", "中国标准时间 · 北京/上海"),
        ("Asia/Hong_Kong", "中国香港"),
        ("Asia/Taipei", "中国台北"),
        ("Asia/Tokyo", "日本东京"),
        ("Asia/Seoul", "韩国首尔"),
        ("Asia/Singapore", "新加坡"),
        ("UTC", "协调世界时 UTC"),
        ("Europe/London", "英国伦敦"),
        ("Europe/Paris", "法国巴黎"),
        ("America/New_York", "美国纽约"),
        ("America/Los_Angeles", "美国洛杉矶"),
        ("Australia/Sydney", "澳大利亚悉尼"),
    )

    def __init__(self, main):
        super().__init__(main)
        self.main = main
        self._busy = False
        self._note = ""
        self._disabled = []
        self._size = {"physical": "", "override": ""}
        self._density = {"physical": "", "override": ""}
        self.setWindowTitle("系统工具集")
        self.resize(780, 680)

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(8)

        title = QLabel("系统工具集")
        title.setObjectName("DialogTitle")
        root.addWidget(title)
        hint = QLabel(
            "直接读写设备系统设置：分辨率 / DPI（wm size、wm density）、动画缩放（settings global）、"
            "默认桌面、时区、预装应用停用 / 启用（pm disable-user）。每次修改后自动回读校验，可随时重置。")
        hint.setObjectName("Hint")
        hint.setWordWrap(True)
        root.addWidget(hint)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        root.addWidget(scroll, 1)
        host = QWidget()
        scroll.setWidget(host)
        body = QVBoxLayout(host)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(10)

        # ================= 卡片 1：分辨率与 DPI =================
        c_disp = Card("分辨率与 DPI")
        r1 = QHBoxLayout()
        r1.setSpacing(8)
        r1.addWidget(self._field_label("当前分辨率"))
        self.lbl_size = QLabel("—")
        self.lbl_size.setObjectName("InfoValue")
        self.lbl_size.setTextInteractionFlags(Qt.TextSelectableByMouse)
        r1.addWidget(self.lbl_size, 1)
        c_disp.add_layout(r1)
        r2 = QHBoxLayout()
        r2.setSpacing(8)
        r2.addWidget(self._field_label("宽"))
        self.spin_w = QSpinBox()
        self.spin_w.setRange(320, 7680)
        self.spin_w.setSingleStep(16)
        self.spin_w.setSuffix(" px")
        self.spin_w.setFixedWidth(104)
        r2.addWidget(self.spin_w)
        r2.addWidget(self._field_label("高"))
        self.spin_h = QSpinBox()
        self.spin_h.setRange(240, 4320)
        self.spin_h.setSingleStep(16)
        self.spin_h.setSuffix(" px")
        self.spin_h.setFixedWidth(104)
        r2.addWidget(self.spin_h)
        self.btn_apply_size = QPushButton("应用分辨率")
        self.btn_apply_size.setObjectName("SoftButton")
        self.btn_apply_size.clicked.connect(self.apply_size)
        r2.addWidget(self.btn_apply_size)
        self.btn_reset_size = QPushButton("重置")
        self.btn_reset_size.setObjectName("GhostButton")
        self.btn_reset_size.setToolTip("wm size reset：恢复物理分辨率")
        self.btn_reset_size.clicked.connect(self.reset_size)
        r2.addWidget(self.btn_reset_size)
        r2.addStretch(1)
        c_disp.add_layout(r2)
        r3 = QHBoxLayout()
        r3.setSpacing(8)
        r3.addWidget(self._field_label("当前 DPI"))
        self.lbl_dpi = QLabel("—")
        self.lbl_dpi.setObjectName("InfoValue")
        self.lbl_dpi.setTextInteractionFlags(Qt.TextSelectableByMouse)
        r3.addWidget(self.lbl_dpi, 1)
        c_disp.add_layout(r3)
        r4 = QHBoxLayout()
        r4.setSpacing(8)
        r4.addWidget(self._field_label("DPI"))
        self.spin_dpi = QSpinBox()
        self.spin_dpi.setRange(72, 640)
        self.spin_dpi.setSingleStep(10)
        self.spin_dpi.setSuffix(" dpi")
        self.spin_dpi.setFixedWidth(104)
        r4.addWidget(self.spin_dpi)
        self.btn_apply_dpi = QPushButton("应用 DPI")
        self.btn_apply_dpi.setObjectName("SoftButton")
        self.btn_apply_dpi.clicked.connect(self.apply_density)
        r4.addWidget(self.btn_apply_dpi)
        self.btn_reset_dpi = QPushButton("重置 DPI")
        self.btn_reset_dpi.setObjectName("GhostButton")
        self.btn_reset_dpi.setToolTip("wm density reset：恢复物理 DPI")
        self.btn_reset_dpi.clicked.connect(self.reset_density)
        r4.addWidget(self.btn_reset_dpi)
        r4.addStretch(1)
        c_disp.add_layout(r4)
        body.addWidget(c_disp)

        # ================= 卡片 2：动画缩放 =================
        c_anim = Card("动画缩放")
        a1 = QHBoxLayout()
        a1.setSpacing(8)
        a1.addWidget(self._field_label("窗口"))
        self.cmb_anim_win = QComboBox()
        a1.addWidget(self.cmb_anim_win)
        a1.addSpacing(8)
        a1.addWidget(self._field_label("过渡"))
        self.cmb_anim_trans = QComboBox()
        a1.addWidget(self.cmb_anim_trans)
        a1.addSpacing(8)
        a1.addWidget(self._field_label("动画时长"))
        self.cmb_anim_dur = QComboBox()
        a1.addWidget(self.cmb_anim_dur)
        for cmb in (self.cmb_anim_win, self.cmb_anim_trans, self.cmb_anim_dur):
            for label, val in self.ANIM_OPTS:
                cmb.addItem(label, val)
            cmb.setMinimumWidth(92)
        a1.addStretch(1)
        c_anim.add_layout(a1)
        a2 = QHBoxLayout()
        a2.setSpacing(8)
        self.btn_apply_anim = QPushButton("应用动画缩放")
        self.btn_apply_anim.setObjectName("SoftButton")
        self.btn_apply_anim.clicked.connect(self.apply_anim)
        a2.addWidget(self.btn_apply_anim)
        self.btn_reset_anim = QPushButton("恢复 1x")
        self.btn_reset_anim.setObjectName("GhostButton")
        self.btn_reset_anim.clicked.connect(self.reset_anim)
        a2.addWidget(self.btn_reset_anim)
        a2.addStretch(1)
        c_anim.add_layout(a2)
        body.addWidget(c_anim)

        # ================= 卡片 3：默认桌面与时间 =================
        c_env = Card("默认桌面与时区")
        h1 = QHBoxLayout()
        h1.setSpacing(8)
        h1.addWidget(self._field_label("当前桌面"))
        self.lbl_home = QLabel("—")
        self.lbl_home.setObjectName("InfoValue")
        self.lbl_home.setTextInteractionFlags(Qt.TextSelectableByMouse)
        h1.addWidget(self.lbl_home, 1)
        c_env.add_layout(h1)
        h2 = QHBoxLayout()
        h2.setSpacing(8)
        self.cmb_home = QComboBox()
        self.cmb_home.setMinimumWidth(280)
        h2.addWidget(self.cmb_home, 1)
        self.btn_set_home = QPushButton("设为默认桌面")
        self.btn_set_home.setObjectName("SoftButton")
        self.btn_set_home.clicked.connect(self.set_home)
        h2.addWidget(self.btn_set_home)
        c_env.add_layout(h2)
        t1 = QHBoxLayout()
        t1.setSpacing(8)
        t1.addWidget(self._field_label("当前时区"))
        self.lbl_tz = QLabel("—")
        self.lbl_tz.setObjectName("InfoValue")
        self.lbl_tz.setTextInteractionFlags(Qt.TextSelectableByMouse)
        t1.addWidget(self.lbl_tz, 1)
        c_env.add_layout(t1)
        t2 = QHBoxLayout()
        t2.setSpacing(8)
        self.cmb_tz = QComboBox()
        self.cmb_tz.setEditable(True)
        self.cmb_tz.setMinimumWidth(200)
        for tz, desc in self.TZ_OPTS:
            self.cmb_tz.addItem(tz)
            self.cmb_tz.setItemData(self.cmb_tz.count() - 1, desc, Qt.ToolTipRole)
        t2.addWidget(self.cmb_tz, 1)
        self.btn_set_tz = QPushButton("应用时区")
        self.btn_set_tz.setObjectName("SoftButton")
        self.btn_set_tz.clicked.connect(self.apply_tz)
        t2.addWidget(self.btn_set_tz)
        c_env.add_layout(t2)
        c_env.add(self._hint("时区走 `cmd alarm set-timezone`（Android 7+）；旧设备自动回退 root setprop。"))
        body.addWidget(c_env)

        # ================= 卡片 4：预装 / 已停用应用 =================
        c_dis = Card("预装与已停用应用")
        d1 = QHBoxLayout()
        d1.setSpacing(8)
        self.lbl_disabled = QLabel("已停用 0 个应用（pm list packages -d）")
        self.lbl_disabled.setObjectName("Hint")
        d1.addWidget(self.lbl_disabled, 1)
        self.btn_refresh = QPushButton("刷新")
        self.btn_refresh.setObjectName("GhostButton")
        self.btn_refresh.clicked.connect(lambda: self.refresh())
        d1.addWidget(self.btn_refresh)
        c_dis.add_layout(d1)
        self.dis_list = QListWidget()
        self.dis_list.setMinimumHeight(96)
        self.dis_list.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.dis_list.setToolTip("按住 Ctrl / Shift 可多选；选中后点「启用所选」恢复")
        c_dis.add(self.dis_list)
        d2 = QHBoxLayout()
        d2.setSpacing(8)
        self.btn_disable_app = QPushButton("禁用应用…")
        self.btn_disable_app.setObjectName("SoftButton")
        self.btn_disable_app.setToolTip("选择已安装应用并执行 pm disable-user --user 0（可恢复）")
        self.btn_disable_app.clicked.connect(self.disable_app)
        d2.addWidget(self.btn_disable_app)
        self.btn_enable_sel = QPushButton("启用所选")
        self.btn_enable_sel.setObjectName("SoftButton")
        self.btn_enable_sel.clicked.connect(self.enable_selected)
        d2.addWidget(self.btn_enable_sel)
        d2.addStretch(1)
        c_dis.add_layout(d2)
        body.addWidget(c_dis)
        body.addStretch(1)

        self.status = QLabel("正在读取设备系统设置…")
        self.status.setObjectName("Hint")
        self.status.setWordWrap(True)
        root.addWidget(self.status)

        row = QHBoxLayout()
        row.addStretch(1)
        btn_close = QPushButton("关闭")
        btn_close.setObjectName("GhostButton")
        btn_close.clicked.connect(self.reject)
        row.addWidget(btn_close)
        root.addLayout(row)
        self.refresh()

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

    @staticmethod
    def _parse_wh(text):
        m = re.search(r"(\d+)\s*x\s*(\d+)", text or "")
        return (int(m.group(1)), int(m.group(2))) if m else (0, 0)

    def _bg(self, job, on_done):
        """后台跑 job；完成后回 UI 线程执行 on_done(result)。"""
        if self._busy:
            return
        self._busy = True
        w = Worker(job)
        _keep(self.main, w)

        def _done(res):
            self._busy = False
            on_done(res)

        def _fail(err):
            self._busy = False
            self.status.setText(f"操作失败：{err}")

        w.signals.done.connect(_done)
        w.signals.fail.connect(_fail)
        QThreadPool.globalInstance().start(w)

    def _fail_text(self, msg):
        self._busy = False
        self.status.setText(f"操作失败：{msg}")

    # ---------- 读取全部状态 ----------
    def refresh(self, note=""):
        if self._busy:
            return
        if not getattr(self.main, "connected", False):
            self.status.setText("未连接设备。")
            return
        self._note = note
        self._busy = True
        if not note:
            self.status.setText("正在读取设备系统设置…")
        adb, serial = self.main.adb, self.main.serial

        def job():
            def sh(cmd, t=20):
                return adb.shell_on(serial, cmd, timeout=t)
            return {
                "size": sh("wm size"),
                "density": sh("wm density"),
                "anim": [sh("settings get global window_animation_scale"),
                         sh("settings get global transition_animation_scale"),
                         sh("settings get global animator_duration_scale")],
                "tz": sh("getprop persist.sys.timezone"),
                "home": sh("cmd package resolve-activity --brief -c android.intent.category.HOME "
                           "-a android.intent.action.MAIN"),
                "homes": sh("cmd package query-activities --brief -a android.intent.action.MAIN "
                            "-c android.intent.category.HOME"),
                "disabled": sh("pm list packages -d", 30),
            }

        w = Worker(job)
        _keep(self.main, w)

        def _done(st):
            self._busy = False
            try:
                self._apply_state(st)
            except Exception as exc:  # noqa: BLE001
                self.status.setText(f"解析设备状态失败：{exc}")

        def _fail(err):
            self._busy = False
            self.status.setText(f"读取失败：{err}")

        w.signals.done.connect(_done)
        w.signals.fail.connect(_fail)
        QThreadPool.globalInstance().start(w)

    def _apply_state(self, st):
        sz = parse_wm_size(st.get("size", ""))
        dn = parse_wm_density(st.get("density", ""))
        tz = (st.get("tz") or "").strip()
        cur_home = parse_resolve_component(st.get("home", ""))
        homes = parse_home_activities(st.get("homes", ""))
        dis = parse_disabled_packages(st.get("disabled", ""))
        self._size, self._density = sz, dn

        self.lbl_size.setText(
            (sz["override"] or sz["physical"] or "—")
            + (f"（物理 {sz['physical']}，已覆盖）" if sz["override"] else "（物理分辨率）"))
        w, h = self._parse_wh(sz["override"] or sz["physical"])
        if w and h:
            self.spin_w.setValue(w)
            self.spin_h.setValue(h)
        self.lbl_dpi.setText(
            (dn["override"] or dn["physical"] or "—")
            + (f"（物理 {dn['physical']}，已覆盖）" if dn["override"] else "（物理 DPI）"))
        dpi = (dn["override"] or dn["physical"] or "").strip()
        if dpi.isdigit():
            self.spin_dpi.setValue(int(dpi))

        for cmb, raw in zip((self.cmb_anim_win, self.cmb_anim_trans, self.cmb_anim_dur),
                            st.get("anim", [])):
            v = (raw or "").strip()
            if not v or v.lower() == "null":
                v = "1.0"
            idx = cmb.findData(v)
            if idx < 0:
                cmb.addItem(f"{v}x（设备当前）", v)
                idx = cmb.count() - 1
            cmb.setCurrentIndex(idx)

        self.lbl_tz.setText(tz or "—")
        if tz:
            self.cmb_tz.setCurrentText(tz)

        self.lbl_home.setText(cur_home or "—")
        self.cmb_home.clear()
        for c in homes:
            self.cmb_home.addItem(c)
        if cur_home and cur_home not in homes:
            self.cmb_home.addItem(cur_home)
        if cur_home:
            self.cmb_home.setCurrentText(cur_home)
        self.btn_set_home.setEnabled(bool(self.cmb_home.count()))

        self._fill_disabled(dis)
        note = self._note or ""
        self._note = ""
        base = (f"当前：{sz['override'] or sz['physical'] or '—'} / "
                f"{dn['override'] or dn['physical'] or '—'} dpi / 时区 {tz or '—'} / "
                f"默认桌面 {cur_home or '—'} / 已停用 {len(dis)} 个")
        self.status.setText((note + " · " + base) if note else base)

    def _fill_disabled(self, dis):
        self._disabled = list(dis)
        self.dis_list.clear()
        self.dis_list.addItems(dis)
        self.lbl_disabled.setText(
            f"已停用 {len(dis)} 个应用（pm list packages -d）"
            + ("；选中后点「启用所选」可恢复。" if dis else "。"))

    # ---------- 分辨率 / DPI ----------
    def apply_size(self):
        w, h = self.spin_w.value(), self.spin_h.value()
        if w % 2 or h % 2:
            self.status.setText("宽高需为偶数（H.264 编码要求）。")
            return
        adb, serial = self.main.adb, self.main.serial

        def job():
            adb.shell_on(serial, f"wm size {w}x{h}", timeout=20)
            return parse_wm_size(adb.shell_on(serial, "wm size", timeout=20))

        def done(info):
            if (info["override"] or "").lower() == f"{w}x{h}":
                self.refresh(note=f"分辨率已设为 {w}x{h}")
                self.main.banner.show_msg(f"分辨率已设为 {w}x{h}", "ok", 5000)
            else:
                self.status.setText(
                    f"分辨率设置未生效：回读 override={info['override'] or '无'}（设备可能限制修改）")
        self._bg(job, done)

    def reset_size(self):
        adb, serial = self.main.adb, self.main.serial

        def job():
            adb.shell_on(serial, "wm size reset", timeout=20)
            return parse_wm_size(adb.shell_on(serial, "wm size", timeout=20))

        def done(info):
            if not info["override"]:
                self.refresh(note="已重置分辨率为物理分辨率")
            else:
                self.status.setText(f"重置未生效：override 仍为 {info['override']}")
        self._bg(job, done)

    def apply_density(self):
        d = self.spin_dpi.value()
        adb, serial = self.main.adb, self.main.serial

        def job():
            adb.shell_on(serial, f"wm density {d}", timeout=20)
            return parse_wm_density(adb.shell_on(serial, "wm density", timeout=20))

        def done(info):
            if (info["override"] or "").strip() == str(d):
                self.refresh(note=f"DPI 已设为 {d}")
                self.main.banner.show_msg(f"DPI 已设为 {d}", "ok", 5000)
            else:
                self.status.setText(
                    f"DPI 设置未生效：回读 override={info['override'] or '无'}（设备可能限制修改）")
        self._bg(job, done)

    def reset_density(self):
        adb, serial = self.main.adb, self.main.serial

        def job():
            adb.shell_on(serial, "wm density reset", timeout=20)
            return parse_wm_density(adb.shell_on(serial, "wm density", timeout=20))

        def done(info):
            if not info["override"]:
                self.refresh(note="已重置 DPI 为物理 DPI")
            else:
                self.status.setText(f"重置未生效：override 仍为 {info['override']}")
        self._bg(job, done)

    # ---------- 动画缩放 ----------
    def apply_anim(self):
        vals = [self.cmb_anim_win.currentData(), self.cmb_anim_trans.currentData(),
                self.cmb_anim_dur.currentData()]
        keys = ("window_animation_scale", "transition_animation_scale",
                "animator_duration_scale")
        adb, serial = self.main.adb, self.main.serial

        def job():
            for k, v in zip(keys, vals):
                adb.shell_on(serial, f"settings put global {k} {v}", timeout=15)
            return [adb.shell_on(serial, f"settings get global {k}", timeout=15) for k in keys]

        def done(back):
            got = [(x or "").strip() for x in back]
            if got == [str(v) for v in vals]:
                self.refresh(note=f"动画缩放已应用（{' / '.join(str(v) for v in vals)}）")
                self.main.banner.show_msg("动画缩放已应用", "ok", 5000)
            else:
                self.status.setText(f"动画缩放回读不一致：期望 {vals}，实际 {got}")
        self._bg(job, done)

    def reset_anim(self):
        for cmb in (self.cmb_anim_win, self.cmb_anim_trans, self.cmb_anim_dur):
            idx = cmb.findData("1.0")
            if idx >= 0:
                cmb.setCurrentIndex(idx)
        self.apply_anim()

    # ---------- 默认桌面 ----------
    def set_home(self):
        comp = self.cmb_home.currentText().strip()
        if not comp or "/" not in comp:
            self.status.setText("请先选择要设为默认桌面的组件。")
            return
        if QMessageBox.question(
                self, "设为默认桌面",
                f"将把默认桌面设为：\n{comp}\n\n切换桌面后按 Home 键会回到该桌面；"
                "若桌面异常可在本对话框重新选回原桌面。确定继续？",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        adb, serial = self.main.adb, self.main.serial

        def job():
            out = adb.shell_on(serial, f"cmd package set-home-activity {comp}", timeout=20)
            low = (out or "").lower()
            if ("unknown" in low or "not found" in low or "can't find service" in low
                    or "error" in low):
                out2 = adb.shell_on(serial, f"pm set-home-activity {comp}", timeout=20)
                out = (out + " " + out2).strip()
            cur = parse_resolve_component(adb.shell_on(
                serial, "cmd package resolve-activity --brief -c android.intent.category.HOME "
                        "-a android.intent.action.MAIN", timeout=20))
            return cur, (out or "").strip()

        def done(res):
            cur, out = res
            if cur == comp:
                self.refresh(note=f"默认桌面已设为 {comp}")
                self.main.banner.show_msg(f"默认桌面已设为 {comp.split('/')[0]}", "ok", 5000)
            else:
                self.status.setText(
                    f"设置未生效：当前默认桌面仍为 {cur or '未知'}"
                    + (f"；设备返回：{out[:120]}" if out else ""))
        self._bg(job, done)

    # ---------- 时区 ----------
    def apply_tz(self):
        tz = self.cmb_tz.currentText().strip()
        if not re.fullmatch(r"[A-Za-z0-9_+\-/]{2,48}", tz):
            self.status.setText("时区格式不正确：应为 Olson 时区名，如 Asia/Shanghai。")
            return
        adb, serial = self.main.adb, self.main.serial

        def job():
            out = adb.shell_on(serial, f"cmd alarm set-timezone {tz}", timeout=20)
            cur = adb.shell_on(serial, "getprop persist.sys.timezone", timeout=10).strip()
            if cur != tz:
                # 旧设备（Android 6 等）没有 cmd alarm：回退 root setprop
                rooted, mode = _is_root(adb, serial)
                if rooted:
                    _root_sh(adb, serial, mode, f"setprop persist.sys.timezone {tz}")
                    cur = adb.shell_on(serial, "getprop persist.sys.timezone", timeout=10).strip()
            return cur, (out or "").strip(), cur == tz

        def done(res):
            cur, out, ok = res
            if ok:
                self.refresh(note=f"时区已设为 {tz}")
                self.main.banner.show_msg(f"时区已设为 {tz}", "ok", 5000)
            else:
                self.status.setText(
                    f"时区设置未生效：当前仍为 {cur or '未知'}。"
                    "该设备可能不支持 ADB 改时区（旧系统需 root 或手动在设置中修改）。"
                    + (f" 设备返回：{out[:100]}" if out else ""))
        self._bg(job, done)

    # ---------- 预装应用停用 / 启用 ----------
    def disable_app(self):
        adb, serial = self.main.adb, self.main.serial

        def job():
            out = adb.shell_on(serial, "pm list packages", timeout=30)
            return sorted({ln.strip().split(":", 1)[1].strip()
                           for ln in (out or "").splitlines()
                           if ln.strip().startswith("package:")})

        self._bg(job, self._pick_and_disable)

    def _pick_and_disable(self, pkgs):
        dlg = PackagePickDialog(self.main, pkgs, "选择要停用的应用（pm disable-user）",
                                exclude=set(self._disabled))
        if dlg.exec() != QDialog.Accepted or not dlg.picked:
            return
        pkg = dlg.picked
        if QMessageBox.warning(
                self, "确认停用应用",
                f"将停用 {pkg}（pm disable-user --user 0）。\n\n"
                "停用后该应用从桌面消失、不再运行，系统分区文件不会被删除；"
                "可随时在本对话框「启用所选」恢复。\n"
                "停用系统关键组件可能导致设备异常，请确认用途后再继续。\n\n确定继续？",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        adb, serial = self.main.adb, self.main.serial

        def job():
            out = adb.shell_on(serial, f"pm disable-user --user 0 {pkg}", timeout=30)
            dis = parse_disabled_packages(adb.shell_on(serial, "pm list packages -d", timeout=30))
            return pkg, (out or "").strip(), dis

        def done(res):
            pkg2, out, dis = res
            self._fill_disabled(dis)
            if pkg2 in dis:
                self.status.setText(f"已停用 {pkg2}（pm disable-user --user 0）。")
                self.main.banner.show_msg(f"已停用：{pkg2}", "ok", 5000)
            else:
                self.status.setText(f"停用未生效：{out[:160] or '设备无返回'}")
        self._bg(job, done)

    def enable_selected(self):
        items = [it.text().strip() for it in self.dis_list.selectedItems()]
        if not items:
            self.status.setText("请先在列表中选中要启用的应用（按住 Ctrl / Shift 可多选）。")
            return
        adb, serial = self.main.adb, self.main.serial

        def job():
            outs = []
            for p in items:
                out = adb.shell_on(serial, f"pm enable --user 0 {p}", timeout=30)
                outs.append((p, (out or "").strip()))
            dis = parse_disabled_packages(adb.shell_on(serial, "pm list packages -d", timeout=30))
            return outs, dis

        def done(res):
            outs, dis = res
            self._fill_disabled(dis)
            ok = [p for p, _ in outs if p not in dis]
            bad = [(p, o) for p, o in outs if p in dis]
            if ok and not bad:
                self.status.setText(f"已启用 {len(ok)} 个应用：" + "、".join(ok[:5]))
                self.main.banner.show_msg(f"已启用 {len(ok)} 个应用", "ok", 5000)
            elif ok:
                self.status.setText(
                    f"已启用 {len(ok)} 个；未生效 {len(bad)} 个：" + "、".join(p for p, _ in bad[:4]))
            else:
                self.status.setText(
                    "启用未生效：" + (bad[0][1][:140] if bad and bad[0][1] else "设备无返回"))
        self._bg(job, done)
