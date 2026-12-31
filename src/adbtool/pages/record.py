# -*- coding: utf-8 -*-
"""录屏页。"""

from tool_log import log_warn
import os
import time
import subprocess
import datetime

from pathlib import Path
from PySide6.QtCore import Qt, QTimer, QTime
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QWidget, QLabel, QPushButton, QLineEdit, QSpinBox, QComboBox, QCheckBox, QVBoxLayout,
    QHBoxLayout, QTableWidget, QTableWidgetItem, QHeaderView, QFileDialog, QMessageBox,
    QScrollArea, QFrame, QSizePolicy, QSplitter, QProgressBar, QFormLayout, QAbstractSpinBox,
    QTimeEdit,
)

from ..core.adb import AdbClient
from ..core.constants import REC_SEG_MAX
from ..core.media import (
    analyze_mp4_video, ffmpeg_decode_check, normalize_mp4_cfr, strict_check_mp4,
)
from ..core.paths import asset_path
from ..core.utils import human_size
from ..ui.widgets import (
    BasePage, Card, CollapsibleSection, DateTimePicker, MetricCard, add_page_header, hline,
)


# ---------------------------------------------------------------- 屏幕录制页

class RecordPage(BasePage):
    """屏幕录制：输出格式、保存路径、文件命名、定时启动、时长倒计时自动停止。

    依赖设备端 screenrecord（Android 4.4 起提供）。旧系统单段上限 180 秒，
    超过时自动分段续录；停止时向设备端进程发 SIGINT，保证 MP4 索引完整可播放。

    定时方式：立即 / 延迟 N 秒 / 每日定时 / 指定开始日期时间 /
    指定开始与结束日期时间（结束时刻到达自动停止）。
    """

    FORMATS = (("MP4（H.264，兼容性最好）", "mp4"),
               ("WebM（VP8，需设备支持）", "webm"))
    SIZES = (("设备原始分辨率", ""),
             ("1280 × 720", "1280x720"),
             ("长边 800（弱设备流畅推荐）", "800x600"),
             ("1920 × 1080", "1920x1080"),
             ("720 × 1280", "720x1280"),
             ("640 × 360", "640x360"))
    SCHEDULES = (("立即开始", "now"),
                 ("延迟若干秒后开始", "delay"),
                 ("每日定时开始", "daily"),
                 ("指定开始日期时间", "at"),
                 ("指定开始与结束日期时间", "range"))

    def __init__(self, main):
        super().__init__(main)
        root = add_page_header(self, "屏幕录制", "Screen Recorder")
        self._page_header.subtitle_label.setToolTip(
            "录制前会唤醒设备，并按 Android 版本探测单段时长；旧设备超限时自动分段。\n"
            "停止后程序会完成封装、检查与列表刷新，再提示文件可打开。\n"
            "声音仅适用于 scrcpy 引擎和 Android 11+；厂商系统可能限制内部音频。\n"
            "定时录制期间请保持本程序运行。")
        body = QHBoxLayout()
        body.setSpacing(14)
        root.addLayout(body, 1)
        self._build_left(body)
        self._build_right(body)
        self._init_timers()

    def _init_state(self):
        """初始化录制会话与定时器状态。"""
        self._proc = None
        self._stop_flag = False
        self._scrcpy_fallback = False
        self._engine = "screenrecord"
        self._timer = None
        self._pending_timer = None
        self._sched_timer = None
        self._daily_last = ""
        self._files = []
        self._caps = {}
        self._start_at = None
        self._end_at = None
        self._armed = False
        self._fired = False
        self._rec = None          # 正在运行的 ScrcpyRecorder（供 _tick 实时读帧数）
        self._last_vframes = 0
        self._stall_sec = 0
        self._stall_lbl = False
    def _form(self):
        f = QFormLayout()
        f.setContentsMargins(0, 0, 0, 0)
        f.setHorizontalSpacing(10)
        f.setVerticalSpacing(8)
        f.setLabelAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        f.setFieldGrowthPolicy(QFormLayout.ExpandingFieldsGrow)
        return f
    def _build_left(self, body):
        """构建左侧滚动设置列与开始/停止按钮。"""
        # ---------------- 左：常用设置（高级项折叠）+ 开始/停止 ----------------
        left_col = QVBoxLayout()
        left_col.setSpacing(10)
        lscroll = QScrollArea()
        lscroll.setWidgetResizable(True)
        lscroll.setFrameShape(QFrame.NoFrame)
        lscroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        lscroll.setFixedWidth(408)
        lscroll.setStyleSheet(
            "QScrollArea{background:transparent;border:none;}"
            "QScrollArea > QWidget > QWidget{background:transparent;}")
        lholder = QWidget()
        _lay = QVBoxLayout(lholder)
        _lay.setContentsMargins(0, 0, 0, 0)
        _lay.setSpacing(0)
        lscroll.setWidget(lholder)
        left_col.addWidget(lscroll, 1)

        left = Card("录制设置")
        _lay.addWidget(left)
        _lay.addStretch(1)
        self._build_basic_settings(left)
        self._build_advanced_settings(left)

        self.btn_start = QPushButton("开始录制")
        self.btn_start.setObjectName("BigButton")
        self.btn_start.setMinimumHeight(50)
        self.btn_start.setCursor(Qt.PointingHandCursor)
        self.btn_start.clicked.connect(self.start_recording)
        left_col.addWidget(self.btn_start)

        self.btn_stop = QPushButton("停止录制")
        self.btn_stop.setObjectName("GhostButton")
        self.btn_stop.setEnabled(False)
        self.btn_stop.clicked.connect(self.stop_recording)
        left_col.addWidget(self.btn_stop)
        body.addLayout(left_col)

    def _build_basic_settings(self, left):
        """构建引擎、分辨率、输出格式、音频与平滑补帧设置。"""
        # 录制引擎
        self.engine_combo = QComboBox()
        self.engine_combo.addItem("scrcpy 内嵌（推荐，可录内部音频）", "scrcpy")
        self.engine_combo.addItem("screenrecord（系统自带，兼容旧设备）", "screenrecord")
        self.engine_combo.setObjectName("FieldInput")
        self.engine_combo.setToolTip(
            "scrcpy：内嵌官方 scrcpy-server，弱设备更流畅，可录内部音频（Android 11+），仅输出 MP4。\n"
            "screenrecord：系统自带命令，兼容旧设备，不支持录音，长录制自动分段。")
        self.engine_combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.engine_combo.setMinimumContentsLength(10)
        self.engine_combo.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        try:
            cur = self.main.cfg["rec_engine"]
            idx = self.engine_combo.findData(cur)
            if idx >= 0:
                self.engine_combo.setCurrentIndex(idx)
        except Exception as exc:
            log_warn("pages.record", exc)
        self.engine_combo.currentIndexChanged.connect(self._sync_engine)

        # 分辨率
        self.size_combo = QComboBox()
        for text, data in self.SIZES:
            self.size_combo.addItem(text, data)
        self.size_combo.setObjectName("FieldInput")
        self.size_combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.size_combo.setMinimumContentsLength(10)
        self.size_combo.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        # 恢复上次选择的分辨率（此前从未从配置回填，每次启动都落回「原始分辨率」，
        # 弱设备 1080p 编码器欠载 → 录出来只有几帧甚至无关键帧）
        saved_size = str(self.main.cfg["rec_size"] or "")
        if saved_size == "800":
            saved_size = "800x600"
        si = self.size_combo.findData(saved_size)
        if si >= 0:
            self.size_combo.setCurrentIndex(si)
        self.size_combo.currentIndexChanged.connect(lambda _: self._persist_rec_cfg())

        # 输出格式
        self.fmt_combo = QComboBox()
        for text, data in self.FORMATS:
            self.fmt_combo.addItem(text, data)
        self.fmt_combo.setObjectName("FieldInput")
        self.fmt_combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.fmt_combo.setMinimumContentsLength(10)
        self.fmt_combo.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.fmt_combo.currentIndexChanged.connect(self.update_name_preview)

        form = self._form()
        form.addRow(self._lbl("录制引擎"), self.engine_combo)
        form.addRow(self._lbl("分辨率"), self.size_combo)
        form.addRow(self._lbl("输出格式"), self.fmt_combo)
        left.add_layout(form)

        self.chk_audio = QCheckBox("录制内部声音（Android 11+，需设备支持）")
        self.chk_audio.setChecked(bool(self.main.cfg["rec_audio"]))
        self.chk_audio.setToolTip(
            "scrcpy 引擎专属：通过内嵌 scrcpy server 采集设备内部音频并封装进 MP4。\n"
            "需要 Android 11+；部分 MIUI 机型系统限制音频捕获，开启后会自动降级为无声录制并提示。\n"
            "screenrecord 引擎本身不支持录音，此选项对其无效。")
        self.chk_audio.toggled.connect(lambda _: self._persist_rec_cfg())
        left.add(self.chk_audio)
        self.audio_notice = QLabel()
        self.audio_notice.setObjectName("AudioNotice")
        self.audio_notice.setWordWrap(True)
        self.chk_audio.toggled.connect(self._update_audio_notice)
        self.engine_combo.currentIndexChanged.connect(
            lambda _index: self._update_audio_notice(self.chk_audio.isChecked()))
        left.add(self.audio_notice)
        self._update_audio_notice(self.chk_audio.isChecked())

        self.chk_smooth = QCheckBox("平滑补帧（填充卡顿空洞并规整为恒定帧率）")
        self.chk_smooth.setChecked(bool(self.main.cfg["rec_smooth"]))
        self.chk_smooth.setToolTip(
            "弱设备编码器偶尔欠载，输出帧率骤降并出现 0.5~2 秒的空洞（播放卡顿）。\n"
            "开启后录制停止时自动补帧：空洞处复制最近帧填充，并把整轨规整为恒定帧率，\n"
            "任何播放器都能平滑播放。对已流畅的录制自动跳过，不增加体积。\n"
            "仅 scrcpy 引擎生效；不影响音画同步（音频轨原样保留）。")
        self.chk_smooth.toggled.connect(lambda _: self._persist_rec_cfg())
        left.add(self.chk_smooth)
        self.audio_hint = QLabel("")
        self.audio_hint.setObjectName("Hint")
        self.audio_hint.setWordWrap(True)
        self.audio_hint.setVisible(False)
        left.add(self.audio_hint)
    def _build_advanced_settings(self, left):
        """构建高级设置折叠区（码率/路径/命名/定时/时长/合并/CFR）。"""
        # ---- 高级设置：码率 / 路径 / 命名 / 定时 / 时长 / 合并 / CFR ----
        self.adv = CollapsibleSection("高级设置（码率 · 保存路径 · 命名 · 定时 · 时长）")
        left.add(self.adv)

        aform = self._form()
        brow = QHBoxLayout()
        brow.setSpacing(6)
        self.bitrate_spin = QSpinBox()
        self.bitrate_spin.setRange(1, 100)
        self.bitrate_spin.setValue(int(self.main.cfg["rec_bitrate"]) or 8)
        self.bitrate_spin.setFixedWidth(76)
        self.bitrate_spin.setAlignment(Qt.AlignCenter)
        self.bitrate_spin.setObjectName("FieldInput")
        self.bitrate_spin.valueChanged.connect(lambda _: self._persist_rec_cfg())
        brow.addWidget(self.bitrate_spin)
        brow.addWidget(QLabel("Mbps"))
        brow.addStretch(1)
        aform.addRow(self._lbl("视频码率"), brow)
        self.adv.add_layout(aform)

        self.adv.add(self._lbl("保存路径"))
        drow = QHBoxLayout()
        drow.setSpacing(6)
        self.dir_edit = QLineEdit(self._rec_dir())
        self.dir_edit.setReadOnly(True)
        self.dir_edit.setCursorPosition(0)
        self.dir_edit.setObjectName("FieldInput")
        self.dir_edit.textChanged.connect(lambda _text: self.refresh_output_history())
        browse = QPushButton("浏览…")
        browse.setObjectName("GhostButton")
        browse.clicked.connect(self.choose_dir)
        opener = QPushButton("打开")
        opener.setObjectName("GhostButton")
        opener.clicked.connect(self.open_dir_folder)
        drow.addWidget(self.dir_edit, 1)
        drow.addWidget(browse)
        drow.addWidget(opener)
        self.adv.add_layout(drow)

        self.adv.add(self._lbl("文件名格式"))
        self.name_edit = QLineEdit(self.main.cfg["rec_name_tpl"])
        self.name_edit.setObjectName("FieldInput")
        self.name_edit.textChanged.connect(self.update_name_preview)
        self.adv.add(self.name_edit)
        self.name_hint = QLabel("")
        self.name_hint.setObjectName("Hint")
        self.adv.add(self.name_hint)

        self._build_schedule_rows()
        self._build_duration_options()

    def _build_schedule_rows(self):
        """构建定时录制方式及延迟/每日/指定时间行。"""
        self.adv.add(hline())

        self.adv.add(self._lbl("定时录制"))
        self.schedule_combo = QComboBox()
        for text, data in self.SCHEDULES:
            self.schedule_combo.addItem(text, data)
        self.schedule_combo.setObjectName("FieldInput")
        self.schedule_combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.schedule_combo.setMinimumContentsLength(8)
        self.schedule_combo.currentIndexChanged.connect(self._sync_schedule)
        self.adv.add(self.schedule_combo)

        # --- 延迟 N 秒 ---
        self.delay_row = QWidget()
        drow1 = QHBoxLayout(self.delay_row)
        drow1.setContentsMargins(0, 0, 0, 0)
        drow1.setSpacing(6)
        self.delay_lbl = QLabel("延迟秒数")
        self.delay_lbl.setObjectName("FieldLabel")
        self.delay_spin = QSpinBox()
        self.delay_spin.setRange(1, 3600)
        self.delay_spin.setValue(int(self.main.cfg["rec_delay"]) or 5)
        self.delay_spin.setFixedWidth(84)
        self.delay_spin.setAlignment(Qt.AlignCenter)
        self.delay_spin.setObjectName("FieldInput")
        drow1.addWidget(self.delay_lbl)
        drow1.addWidget(self.delay_spin)
        drow1.addStretch(1)
        self.adv.add(self.delay_row)

        # --- 每日定时时刻 ---
        self.daily_row = QWidget()
        drow2 = QHBoxLayout(self.daily_row)
        drow2.setContentsMargins(0, 0, 0, 0)
        drow2.setSpacing(6)
        self.daily_lbl = QLabel("每日时刻")
        self.daily_lbl.setObjectName("FieldLabel")
        daily_raw = str(self.main.cfg["rec_daily"] or "09:00:00")
        try:
            hh, mm = daily_raw.split(":")[:2]
            self.daily_edit = QTimeEdit(QTime(int(hh), int(mm)))
        except Exception as exc:
            log_warn("pages.record", exc)
            self.daily_edit = QTimeEdit(QTime(9, 0, 0))
        self.daily_edit.setDisplayFormat("HH:mm:ss")
        self.daily_edit.setObjectName("FieldInput")
        drow2.addWidget(self.daily_lbl)
        drow2.addWidget(self.daily_edit)
        drow2.addStretch(1)
        self.adv.add(self.daily_row)

        # --- 指定开始日期时间 ---
        self.start_row = QWidget()
        srow = QHBoxLayout(self.start_row)
        srow.setContentsMargins(0, 0, 0, 0)
        srow.setSpacing(6)
        self.start_lbl = QLabel("开始时间")
        self.start_lbl.setObjectName("FieldLabel")
        self.start_picker = DateTimePicker(
            datetime.datetime.now().replace(second=0, microsecond=0) +
            datetime.timedelta(minutes=1))
        srow.addWidget(self.start_lbl)
        srow.addWidget(self.start_picker, 1)
        self.adv.add(self.start_row)

        # --- 指定结束日期时间 ---
        self.end_row = QWidget()
        erow = QHBoxLayout(self.end_row)
        erow.setContentsMargins(0, 0, 0, 0)
        erow.setSpacing(6)
        self.end_lbl = QLabel("结束时间")
        self.end_lbl.setObjectName("FieldLabel")
        self.end_picker = DateTimePicker(
            datetime.datetime.now().replace(second=0, microsecond=0) +
            datetime.timedelta(hours=1))
        erow.addWidget(self.end_lbl)
        erow.addWidget(self.end_picker, 1)
        self.adv.add(self.end_row)
    def _build_duration_options(self):
        """构建录制时长、分段合并与 CFR 规整选项。"""
        self.adv.add(self._lbl("录制时长（倒计时结束自动停止）"))
        durrow = QHBoxLayout()
        durrow.setSpacing(6)
        self.duration_edit = QTimeEdit()
        self.duration_edit.setDisplayFormat("HH:mm:ss")
        self.duration_edit.setButtonSymbols(QAbstractSpinBox.UpDownArrows)
        self.duration_edit.setKeyboardTracking(False)
        self.duration_edit.setFocusPolicy(Qt.StrongFocus)
        self.duration_edit.setAccelerated(True)
        self.duration_edit.setToolTip("使用右侧上下箭头或鼠标滚轮调整时分秒。")
        self.duration_edit.setObjectName("FieldInput")
        self.duration_edit.setFixedWidth(112)
        try:
            self.duration_edit.setTime(QTime(0, int(self.main.cfg["rec_duration"] or 60)))
        except Exception as exc:
            log_warn("pages.record", exc)
            self.duration_edit.setTime(QTime(0, 1, 0))
        durrow.addWidget(self.duration_edit)
        durrow.addWidget(QLabel("时:分:秒（00:00:00 = 手动停止）"))
        durrow.addStretch(1)
        self.adv.add_layout(durrow)

        # 分段合并开关
        self.merge_check = QCheckBox("录制结束后自动把多个分段合并为一个文件")
        self.merge_check.setChecked(bool(self.main.cfg["rec_merge"]))
        self.merge_check.setObjectName("FieldLabel")
        self.adv.add(self.merge_check)

        self.chk_cfr = QCheckBox("录制后自动规整为恒定帧率（改善部分播放器卡顿）")
        self.chk_cfr.setChecked(bool(self.main.cfg["rec_cfr"]))
        self.chk_cfr.setToolTip(
            "screenrecord 输出的是可变帧率（画面不动就不记帧），Windows 自带播放器\n"
            "与 PotPlayer 的部分渲染路径会因此判为卡顿；规整只改时间表，不重新编码、画质不变。")
        self.adv.add(self.chk_cfr)

    def _build_right(self, body):
        """构建右侧状态卡 + 可拖拽分隔的预览/历史区。"""
        # ---------------- 右：状态（置顶）+ 预览 + 历史 ----------------
        right_wrap = QWidget()
        rlay = QVBoxLayout(right_wrap)
        rlay.setContentsMargins(0, 0, 0, 0)
        rlay.setSpacing(12)

        right = Card("录制状态")
        right.v.setContentsMargins(14, 10, 14, 10)
        right.v.setSpacing(6)
        self.state_lbl = QLabel("未开始录制")
        self.state_lbl.setObjectName("InfoValue")
        self.state_lbl.setWordWrap(True)
        right.add(self.state_lbl)

        mrow = QHBoxLayout()
        mrow.setSpacing(8)
        self.metric_elapsed = MetricCard("已录制时长", "时:分:秒", "#2563EB")
        self.metric_left = MetricCard("剩余时长", "时:分:秒", "#F59E0B")
        self.metric_size = MetricCard("产出大小", "MB", "#16A34A")
        for m in (self.metric_elapsed, self.metric_left, self.metric_size):
            m.setFixedHeight(68)
            ml = m.layout()
            ml.setContentsMargins(10, 3, 10, 3)
            ml.setSpacing(0)
            mrow.addWidget(m)
        right.add_layout(mrow)

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setVisible(False)
        right.add(self.progress)
        rlay.addWidget(right)
        split = QSplitter(Qt.Vertical)
        split.setChildrenCollapsible(False)
        split.setHandleWidth(6)
        self._build_preview_card(split)
        self._build_history_card(split)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 2)
        rlay.addWidget(split, 1)
        body.addWidget(right_wrap, 1)

    def _build_preview_card(self, split):
        """构建录制预览卡与自动刷新开关。"""
        prev_card = Card("录制预览")
        prev_card.v.setContentsMargins(14, 10, 14, 10)
        prev_card.v.setSpacing(6)
        self.preview = QLabel("录制开始后自动显示设备画面")
        self.preview.setObjectName("PreviewBox")
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setMinimumHeight(72)
        self.preview.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        prev_card.add(self.preview, 1)
        prow = QHBoxLayout()
        prow.setSpacing(8)
        self.lbl_preview = QLabel("未开始")
        self.lbl_preview.setObjectName("Hint")
        self.chk_preview = QCheckBox("自动刷新预览")
        self.chk_preview.setChecked(False)
        self.chk_preview.setToolTip(
            "开：每 2~6 秒抓一帧做预览，设备与网络较慢时会让 screenrecord 掉帧；\n"
            "关（默认）：只录不预览，画面最流畅。需要看画面时可点「刷新一帧」。")
        self.btn_preview = QPushButton("刷新一帧")
        self.btn_preview.setObjectName("GhostButton")
        self.btn_preview.clicked.connect(lambda: self._refresh_preview(manual=True))
        prow.addWidget(self.lbl_preview, 1)
        prow.addWidget(self.chk_preview)
        prow.addWidget(self.btn_preview)
        prev_card.add_layout(prow)
        split.addWidget(prev_card)

    def _build_history_card(self, split):
        """构建录制成果历史表与视频提示。"""
        hist = Card("录制成果历史")
        hist.v.setContentsMargins(14, 10, 14, 10)
        hist.v.setSpacing(6)
        hist.title_label.setToolTip("按时间倒序；双击任意一行打开")
        self.file_table = QTableWidget(0, 3)
        self.file_table.setHorizontalHeaderLabels(["文件名称", "文件大小", "文件地址"])
        fh = self.file_table.horizontalHeader()
        fh.setHighlightSections(False)
        fh.setSectionResizeMode(0, QHeaderView.Fixed)
        fh.setSectionResizeMode(1, QHeaderView.Fixed)
        fh.setSectionResizeMode(2, QHeaderView.Stretch)
        self.file_table.setColumnWidth(0, 170)
        self.file_table.setColumnWidth(1, 86)
        self.file_table.verticalHeader().setVisible(False)
        self.file_table.verticalHeader().setDefaultSectionSize(28)
        self.file_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.file_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.file_table.setMinimumHeight(56)
        self.file_table.setMaximumHeight(170)
        self.file_table.cellDoubleClicked.connect(self.open_output_file)
        hist.add(self.file_table)
        QTimer.singleShot(0, self.refresh_output_history)
        self.video_hint = QLabel("—")
        self.video_hint.setObjectName("Hint")
        self.video_hint.setWordWrap(True)
        self.video_hint.setMaximumHeight(34)
        hist.add(self.video_hint)
        split.addWidget(hist)

    def _init_timers(self):
        """初始化预览定时器并同步定时设置与文件名预览。"""
        self._preview_timer = QTimer(self)
        self._preview_timer.setInterval(2000)
        self._preview_timer.timeout.connect(self._refresh_preview)
        self._preview_busy = False
        self._preview_slow = 0
        self._sync_schedule()
        self.update_name_preview()

    # ---------------- 小工具 ----------------
    def _sync_engine(self):
        """scrcpy 引擎只输出 MP4 且不产生分段，锁定格式与合并选项。"""
        is_scrcpy = (self.engine_combo.currentData() == "scrcpy")
        self.fmt_combo.setEnabled(not is_scrcpy)
        self.merge_check.setEnabled(not is_scrcpy)
        self._persist_rec_cfg()

    @staticmethod
    def _lbl(text):
        lab = QLabel(text)
        lab.setObjectName("FieldLabel")
        return lab

    def _rec_dir(self):
        # 以输入框显示的目录为准（可与配置不一致时优先显示值）
        txt = self.dir_edit.text().strip() if hasattr(self, "dir_edit") else ""
        if txt:
            return txt
        d = self.main.cfg["rec_dir"]
        return d or str(self.main.save_dir())

    def choose_dir(self):
        d = QFileDialog.getExistingDirectory(self, "选择录制文件保存目录", self._rec_dir())
        if d:
            self.main.cfg["rec_dir"] = d
            self.dir_edit.setText(d)
            self.main.banner.show_msg(f"录制保存目录已改为：{d}", "info", 4000)

    def open_dir_folder(self):
        try:
            os.startfile(self._rec_dir())
        except Exception as exc:
            QMessageBox.warning(self, "无法打开目录", str(exc))

    def update_name_preview(self):
        tpl = self.name_edit.text() or "yyyyMMddHHmmss"
        ext = self.fmt_combo.currentData() or "mp4"
        example = self.main.render_name(tpl, datetime.datetime.now())
        self.name_hint.setText(f"示例：{example}.{ext}")

    def _sync_schedule(self):
        """按定时方式显示/隐藏对应的设置行。"""
        mode = self.schedule_combo.currentData()
        self.delay_row.setVisible(mode == "delay")
        self.daily_row.setVisible(mode == "daily")
        self.start_row.setVisible(mode in ("at", "range"))
        self.end_row.setVisible(mode == "range")

    @staticmethod
    def _hms(sec):
        sec = int(max(0, sec))
        return f"{sec // 3600:02d}:{sec % 3600 // 60:02d}:{sec % 60:02d}"

    @staticmethod
    def _fmt_size(total: int):
        """产出大小：小于 1MB 用 KB 显示，避免显示成 0.0。"""
        if total < 1024 * 1024:
            return f"{total / 1024:.1f}", "KB"
        return f"{total / 1024 / 1024:.1f}", "MB"

    def _duration_secs(self) -> int:
        """录制时长（秒）。00:00:00 表示手动停止。"""
        t = self.duration_edit.time()
        return t.hour() * 3600 + t.minute() * 60 + t.second()

    def _persist_rec_cfg(self):
        """把录制相关设置写回配置文件，下次启动沿用。"""
        try:
            self.main.cfg["rec_duration"] = self._duration_secs()
            self.main.cfg["rec_delay"] = self.delay_spin.value()
            self.main.cfg["rec_daily"] = self.daily_edit.time().toString("HH:mm:ss")
            self.main.cfg["rec_start"] = self.start_picker.dateTime().isoformat(timespec="seconds")
            self.main.cfg["rec_end"] = self.end_picker.dateTime().isoformat(timespec="seconds")
            self.main.cfg["rec_merge"] = bool(self.merge_check.isChecked())
            if hasattr(self, "engine_combo"):
                self.main.cfg["rec_engine"] = self.engine_combo.currentData() or "screenrecord"
            if hasattr(self, "chk_audio"):
                self.main.cfg["rec_audio"] = bool(self.chk_audio.isChecked())
            if hasattr(self, "chk_smooth"):
                self.main.cfg["rec_smooth"] = bool(self.chk_smooth.isChecked())
            if hasattr(self, "size_combo"):
                self.main.cfg["rec_size"] = self.size_combo.currentData() or ""
            if hasattr(self, "bitrate_spin"):
                self.main.cfg["rec_bitrate"] = int(self.bitrate_spin.value())
        except Exception as exc:
            log_warn("pages.record", exc)

    # ---------------- 调度 ----------------
    def showEvent(self, e):
        super().showEvent(e)
        if getattr(self.main, "connected", False):
            self.update_audio_support()

    def update_audio_support(self):
        """按设备 Android 版本提示音频录制可用性。

        scrcpy 官方限制：音频捕获 API 仅 Android 11+（API 30+）提供；
        旧设备（Android 6~10 的电视盒子）录不到内部声音是系统级限制，
        非软件缺陷——提前明示，避免「录完发现没声音」的困惑。
        """
        adb = self.adb

        def job():
            out = adb.shell("getprop ro.build.version.sdk", timeout=15)
            line = out.strip().splitlines()[-1] if out.strip() else ""
            digits = "".join(ch for ch in line if ch.isdigit())
            return int(digits) if digits else None

        def done(sdk):
            if sdk is None:
                self.audio_hint.setText("")
                self.audio_hint.setVisible(False)
                return
            if sdk < 30:
                self.chk_audio.setChecked(False)
                self.chk_audio.setEnabled(False)
                self.audio_hint.setText(
                    f"⚠ 当前设备 API {sdk}（低于 Android 11）：系统不提供内部音频"
                    "捕获接口，无法录制内部声音（scrcpy 官方同样受限）。"
                    "引擎仍可用「平滑补帧」保证画面流畅。")
                self.audio_hint.setVisible(True)
            else:
                self.chk_audio.setEnabled(True)
                self.audio_hint.setText(
                    f"当前设备 API {sdk}：支持录制内部音频。")
                self.audio_hint.setVisible(True)

        def fail(_e):
            self.audio_hint.setText("")
            self.audio_hint.setVisible(False)

        self.worker(job, on_done=done, on_fail=fail)

    def start_recording(self):
        if self._proc is not None:
            self.main.banner.show_msg("已有录制任务在进行中", "err", 4000)
            return
        if not self.require_device():
            return
        if self.chk_audio.isChecked() and self.engine_combo.currentData() == "scrcpy":
            answer = QMessageBox.question(
                self, "确认录制设备声音",
                "内部音频会写入录像文件。请确认你有权录制设备播放的声音。\n\n继续吗？",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if answer != QMessageBox.Yes:
                return
        mode = self.schedule_combo.currentData()
        self._stop_flag = False
        self._scrcpy_fallback = False
        self._armed = False
        self._fired = False
        self._end_at = None
        self._start_at = None
        self._persist_rec_cfg()

        if mode == "now":
            self._do_start()
            return

        if mode == "delay":
            self._pending_secs = self.delay_spin.value()
            if self._pending_timer:
                self._pending_timer.stop()
            self._pending_timer = QTimer(self)
            self._pending_timer.timeout.connect(self._tick_pending)
            self._pending_timer.start(1000)
            self.btn_start.setEnabled(False)
            self.state_lbl.setText(f"将在 {self._pending_secs} 秒后开始录制…")
            return

        if mode == "daily":
            self._daily_time = self.daily_edit.time()
            self._armed = True
            self._ensure_sched_timer()
            self.btn_start.setEnabled(False)
            self.state_lbl.setText(
                f"已启用每日定时录制：{self.daily_edit.time().toString('HH:mm:ss')}"
                "（软件需保持运行）")
            self.main.banner.show_msg(
                f"已设定每日 {self.daily_edit.time().toString('HH:mm:ss')} 自动开始录制",
                "ok", 6000)
            return

        # at / range
        self._start_at = self.start_picker.dateTime()
        if mode == "range":
            self._end_at = self.end_picker.dateTime()
            if self._end_at <= self._start_at:
                self._end_at += datetime.timedelta(days=1)
        self._armed = True
        self._ensure_sched_timer()
        self.btn_start.setEnabled(False)
        if mode == "range":
            self.state_lbl.setText(
                f"已设定录制时段：{self._start_at:%Y-%m-%d %H:%M:%S} → "
                f"{self._end_at:%Y-%m-%d %H:%M:%S}（软件需保持运行）")
            self.main.banner.show_msg(
                f"已设定录制时段 {self._start_at:%m-%d %H:%M} → {self._end_at:%m-%d %H:%M}",
                "ok", 8000)
        else:
            self.state_lbl.setText(
                f"已设定开始时间：{self._start_at:%Y-%m-%d %H:%M:%S}（软件需保持运行）")
            self.main.banner.show_msg(
                f"已设定 {self._start_at:%Y-%m-%d %H:%M:%S} 自动开始录制", "ok", 8000)

    def _tick_pending(self):
        self._pending_secs -= 1
        if self._pending_secs <= 0:
            self._pending_timer.stop()
            self.btn_start.setEnabled(True)
            self._do_start()
        else:
            self.state_lbl.setText(f"将在 {self._pending_secs} 秒后开始录制…")

    def _ensure_sched_timer(self):
        if self._sched_timer is None:
            self._sched_timer = QTimer(self)
            self._sched_timer.timeout.connect(self._tick_schedule)
            self._sched_timer.start(1000)

    def _tick_schedule(self):
        """每秒检查一次：到点开始 / 到点停止。"""
        if not self._armed:
            return
        now = datetime.datetime.now()
        if self._proc is not None:
            # 录制中：到达设定的结束时间就自动停
            if self._end_at and now >= self._end_at:
                self._stop_flag = True
                self.state_lbl.setText("已到设定的结束时间，正在停止录制…")
                self.btn_stop.setEnabled(False)
            return
        mode = self.schedule_combo.currentData()
        if mode == "daily":
            t = getattr(self, "_daily_time", None)
            if t is None:
                return
            key = now.strftime("%Y%m%d%H%M")
            if self._daily_last == key:
                return
            if now.hour == t.hour() and now.minute == t.minute():
                self._daily_last = key
                self.btn_start.setEnabled(True)
                self._do_start()
            return
        if (mode in ("at", "range") and self._start_at and not self._fired
                and now >= self._start_at):
            self._fired = True
            self.btn_start.setEnabled(True)
            self._do_start()

    # ---------------- 录制 ----------------
    def _do_start(self):
        serial = self.main.serial
        ext = self.fmt_combo.currentData() or "mp4"
        size = self.size_combo.currentData() or ""
        bitrate = self.bitrate_spin.value()
        duration = self._duration_secs()
        tpl = self.name_edit.text() or "yyyyMMddHHmmss"
        base = self.main.render_name(tpl, datetime.datetime.now())
        target_dir = self._rec_dir()
        self.main.set_busy(True, "准备录制…")

        def prep():
            adb = self.adb
            engine = (self.engine_combo.currentData() or "screenrecord")
            # Android 11+ 息屏 / 锁屏时 screenrecord 会立即以
            # INVALID_LAYER_STACK 退出（只留 0 字节空文件），必须先唤醒屏幕；
            # scrcpy 引擎在息屏时编码器几乎不出帧，同样需要唤醒
            try:
                adb.wake_screen(serial)
            except Exception as exc:
                log_warn("pages.record", exc)
            time.sleep(0.8)
            if engine == "scrcpy":
                return {}, "mp4", ""
            caps = adb.screenrecord_caps(serial)
            note = ""
            use_ext = ext
            if use_ext == "webm" and not caps.get("webm"):
                use_ext = "mp4"
                note = "设备端 screenrecord 不支持 WebM 输出，已自动回退为 MP4"
            return caps, use_ext, note

        def prep_done(res):
            caps, use_ext, note = res
            self.main.set_busy(False)
            engine = self.engine_combo.currentData() or "screenrecord"
            smooth = "开" if (engine == "scrcpy"
                              and self.chk_smooth.isChecked()) else "关"
            audio = ("录内部音频" if (engine == "scrcpy"
                                      and self.chk_audio.isChecked())
                     else "无声")
            self.main.banner.show_msg(
                f"录制中：引擎 {engine} · 平滑补帧 {smooth} · {audio}"
                + ("（选中画面为动态内容时帧率更佳）" if engine == "scrcpy" else ""),
                "busy", 0)
            if note:
                self.main.banner.show_msg(note, "info", 7000)
            self._caps = caps
            self._launch(base, use_ext, size, bitrate, duration, target_dir, caps)

        def prep_fail(e):
            self.main.set_busy(False)
            self.main.banner.show_msg(f"准备录制失败：{e}", "err", 9000)

        self.worker(prep, on_done=prep_done, on_fail=prep_fail)

    def _launch(self, base, ext, size, bitrate, duration, target_dir, caps):
        if (self.engine_combo.currentData() == "scrcpy") and not self._scrcpy_fallback:
            self._launch_scrcpy(base, ext, size, bitrate, duration, target_dir)
            return
        self._engine = "screenrecord"
        self._stop_flag = False
        self._files = []
        self._start_ts = time.time()
        self._duration = duration
        self.btn_start.setEnabled(False)
        self.btn_stop.setEnabled(True)
        self.progress.setVisible(True)
        self.progress.setValue(0)
        self.state_lbl.setText("录制中…")
        self.metric_elapsed.set_value(self._hms(0))
        self.metric_left.set_value(self._hms(duration) if duration > 0 else "手动停止")
        self.metric_size.set_value("0.0", "KB")
        if self._timer:
            self._timer.stop()
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(1000)
        if self.chk_preview.isChecked():
            self.lbl_preview.setText("正在获取首帧…（设备较慢时需数秒）")
            self._preview_timer.start(1500)

        def job():
            files, errors = self._record_job(base, ext, size, bitrate, duration,
                                            target_dir, caps)
            # 分段合并在后台线程内完成，避免阻塞界面
            if files and self.merge_check.isChecked():
                files, note, merge_errors = self._merge_parts(files, base, ext)
                if note:
                    errors = list(errors) + [note]
                if merge_errors:
                    errors = list(errors) + merge_errors
            return files, errors

        def done(result):
            files, errors = result
            self._finish(files, errors)

        def fail(e):
            self._finish([], [str(e)])
            self.main.banner.show_msg(f"录制失败：{e}", "err", 9000)

        self.worker(job, on_done=done, on_fail=fail)

    def _launch_scrcpy(self, base, ext, size, bitrate, duration, target_dir):
        """scrcpy 内嵌引擎：单 MP4 直出本地（数据经 socket 落盘，无设备端临时文件）。"""
        from scrcpy_record import ScrcpyRecorder
        self._engine = "scrcpy"
        self._scrcpy_fallback = False
        self._stop_flag = False
        self._files = []
        self._start_ts = time.time()
        self._duration = duration
        self.btn_start.setEnabled(False)
        self.btn_stop.setEnabled(True)
        self.progress.setVisible(True)
        self.progress.setValue(0)
        self.state_lbl.setText("录制中（scrcpy 引擎）…")
        self.metric_elapsed.set_value(self._hms(0))
        self.metric_left.set_value(self._hms(duration) if duration > 0 else "手动停止")
        self.metric_size.set_value("0.0", "KB")
        if self._timer:
            self._timer.stop()
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(1000)
        # scrcpy 直出无设备端文件，预览的 screencap 不与录制争抢设备编码器，可照常开启
        if self.chk_preview.isChecked():
            self.lbl_preview.setText("正在获取首帧…（设备较慢时需数秒）")
            self._preview_timer.start(1500)

        # scrcpy 的 max_size 限制较长边：1280x720/720x1280 → 1280，以此类推
        max_size = 0
        if size:
            try:
                w, h = (int(x) for x in size.lower().split("x"))
                max_size = max(w, h)
            except ValueError:
                max_size = 0
        want_audio = self.chk_audio.isChecked()
        serial = self.main.serial
        out_path = Path(target_dir) / f"{base}.mp4"
        self._scrcpy_out = out_path
        self._files = [str(out_path)]  # 让时长/大小指标在录制中就能刷新
        self._proc = "scrcpy"  # 哨兵：让定时/停止/关闭窗口逻辑视为录制中

        def job():
            errors = []
            rec = ScrcpyRecorder(self.adb, serial, asset_path("scrcpy-server.jar"))
            self._rec = rec
            self._last_vframes = 0
            self._stall_sec = 0
            self._stall_lbl = False
            try:
                rec.start(out_path, mode="mp4", audio=want_audio,
                          max_size=max_size, bit_rate=bitrate * 1_000_000,
                          smooth=bool(self.chk_smooth.isChecked()))
                # 启动（推 jar / 建转发 / 握手）耗时 0.6~1.6s，不应计入录制时长：
                # 旧实现 _start_ts 记在 rec.start() 之前，_tick 到点就置 _stop_flag，
                # 5 秒任务实际只录 4.4 秒（实测），慢设备上短时长更短。
                self._start_ts = time.time()
                end = time.time() + duration if duration > 0 else None
                while not self._stop_flag:
                    if end and time.time() >= end:
                        break
                    if rec.stream_error:
                        break
                    rec.pump(0.4)
                rec.stop()
            except Exception as exc:
                log_warn("pages.record", exc)
                # 无论哪一步失败都必须清理（杀 server、撤转发），否则设备端残留进程
                try:
                    rec.stop()
                except Exception as exc:
                    log_warn("pages.record", exc)
                raise
            if rec.stream_error:
                errors.append(f"视频流中途异常（已保留此前内容）：{rec.stream_error}")
            if want_audio and not rec.audio_active:
                errors.append(f"本次未录制音频：{rec.audio_note or '设备不支持'}")
            if rec.video_frames > 0 and rec.keyframes == 0:
                errors.append(
                    "未收到关键帧（设备编码器在所选分辨率下过慢），画面可能无法解码；"
                    "请把分辨率改为「长边 800」后重录")
            if rec.video_frames == 0 and not rec.stream_error:
                errors.append(
                    "scrcpy 未收到任何画面帧（设备静止画面时编码器不出帧）："
                    "请确认屏幕点亮、画面有变化后重录，或改用 screenrecord 引擎")
            files = [str(out_path)] if out_path.exists() and out_path.stat().st_size > 0 else []
            return files, errors

        def done(result):
            self._rec = None
            files, errors = result
            self._finish(files, errors)

        def fail(e):
            self._proc = None
            self._rec = None
            from scrcpy_session import SESSION_BUSY_MARK
            if SESSION_BUSY_MARK in str(e):
                # 同设备真投屏/触控镜像占用：回退 screenrecord 无意义，直接给明确提示
                self.main.banner.show_msg(str(e), "err", 9000)
                self._finish([], [str(e)])
                return
            # 自动回退 screenrecord 引擎（每次启动只回退一次，避免循环）
            self._scrcpy_fallback = True
            self.main.banner.show_msg(
                f"scrcpy 引擎录制失败：{e}，已自动回退 screenrecord 引擎重试", "info", 9000)

            def caps_job():
                return self.adb.screenrecord_caps(serial)

            def caps_done(caps):
                self.main.set_busy(False)
                self._launch(base, "mp4", size, bitrate, duration, target_dir, caps)

            def caps_fail(err):
                self.main.set_busy(False)
                self._finish([], [f"回退失败：{err}"])

            self.main.set_busy(True, "回退 screenrecord 引擎…")
            self.worker(caps_job, on_done=caps_done, on_fail=caps_fail)

        self.worker(job, on_done=done, on_fail=fail)

    def _record_job(self, base, ext, size, bitrate, duration, target_dir, caps):
        """后台线程执行实际录制：分段 → 拉回本地 → 清理设备端临时文件。

        返回 (文件列表, 错误信息列表)。拉取失败时**保留设备端文件**，
        以免数据彻底丢失，并把失败原因回传给界面。

        分段策略（按设备能力自适应，实测依据）：
        - 新版 Android：--help 含 "Set to 0 to remove the time limit"，
          单段上限远超 180 秒（实测 1800 可用）→ 长录制基本不产生分段。
        - 旧版 Android（如 4.4）：--help 含 "Default / maximum is 180."，
          单段硬限 180 秒 → 必须分段，并由 _merge_parts 合并成单文件。
        - 万一探测文案与实际不符，运行时报 "outside acceptable range [1,N]"
          时，从报错里解析出真实上限并降级重试。
        """
        adb = self.adb
        serial = self.main.serial
        unlimited = bool(caps.get("unlimited"))
        # 单段上限：新系统取 1800，旧系统取 180
        seg_max = int(caps.get("max_sec") or REC_SEG_MAX)
        files = []
        errors = []
        seg = 0
        remaining = duration
        while True:
            seg += 1
            if remaining > 0:
                limit = min(seg_max, remaining)
            elif unlimited:
                limit = 0
            else:
                limit = seg_max
            # 是否会产生多个分段 → 决定是否加 _partNN 后缀
            part = base
            if duration == 0 or duration > seg_max:
                part = f"{base}_part{seg:02d}"
            remote = f"/sdcard/_adbtool_rec_{seg:02d}.{ext}"
            cmd = ["shell", "screenrecord"]
            if size:
                cmd += ["--size", size]
            cmd += ["--bit-rate", str(bitrate * 1000000)]
            if ext == "webm":
                cmd += ["--output-format", "webm"]
            cmd += ["--time-limit", str(limit)]
            cmd.append(remote)

            proc = adb.spawn(cmd, serial)
            self._proc = proc
            while proc.poll() is None:
                if self._stop_flag:
                    try:
                        adb.stop_screenrecord(serial)
                    except Exception as exc:
                        log_warn("pages.record", exc)
                    try:
                        proc.wait(timeout=20)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                    break
                time.sleep(0.35)
            self._proc = None
            out = ""
            try:
                if proc.stdout:
                    out = proc.stdout.read().decode("utf-8", "replace")
            except Exception as exc:
                log_warn("pages.record", exc)
            out = (out or "").strip()
            if out:
                errors.append(out[:200])

            # 运行时降级：设备实际上限低于探测值（如探测文案与实现不符），
            # 报错里带真实上限，解析后按真实上限重试本段。
            if out and "acceptable range" in out:
                real_max = adb.parse_time_limit_error(out)
                if real_max and real_max < seg_max:
                    seg_max = real_max
                    errors.append(
                        f"设备实际单段上限为 {real_max} 秒，已自动适配并继续录制")
                    if remaining > 0:
                        limit = min(seg_max, remaining)
                    elif unlimited:
                        limit = 0
                    else:
                        limit = seg_max
                    cmd = ["shell", "screenrecord"]
                    if size:
                        cmd += ["--size", size]
                    cmd += ["--bit-rate", str(bitrate * 1000000)]
                    if ext == "webm":
                        cmd += ["--output-format", "webm"]
                    cmd += ["--time-limit", str(limit)]
                    cmd.append(remote)
                    proc = adb.spawn(cmd, serial)
                    self._proc = proc
                    while proc.poll() is None:
                        if self._stop_flag:
                            try:
                                adb.stop_screenrecord(serial)
                            except Exception as exc:
                                log_warn("pages.record", exc)
                            try:
                                proc.wait(timeout=20)
                            except subprocess.TimeoutExpired:
                                proc.kill()
                            break
                        time.sleep(0.35)
                    self._proc = None
                    out2 = ""
                    try:
                        if proc.stdout:
                            out2 = proc.stdout.read().decode("utf-8", "replace")
                    except Exception as exc:
                        log_warn("pages.record", exc)
                    out2 = (out2 or "").strip()
                    if out2:
                        errors.append(out2[:200])

            local = Path(target_dir) / f"{part}.{ext}"
            pulled = False
            pull_err = ""
            try:
                adb.pull(remote, str(local), timeout=900)
                pulled = local.exists() and local.stat().st_size > 0
                if local.exists() and not pulled:
                    pull_err = "设备端文件为 0 字节（screenrecord 未能真正启动）"
            except Exception as exc:
                log_warn("pages.record", exc)
                pull_err = str(exc)
            if pulled:
                files.append(str(local))
                self._files = list(files)
                try:
                    adb.shell_on(serial, f"rm -f {remote}", timeout=20)
                except Exception as exc:
                    log_warn("pages.record", exc)
            else:
                # 拉取失败：保留设备端文件，供用户用 adb 手动取回
                errors.append(f"{remote} 拉取失败：{pull_err or '未知原因'}")

            if self._stop_flag:
                break
            if remaining > 0:
                remaining -= limit
                if remaining <= 0:
                    break
        return files, errors

    def _merge_parts(self, files, base, ext):
        """把一次录制产生的多个分段合并成一个文件。

        仅 MP4 支持（WebM 是 EBML 容器，结构不同，不做处理）。
        合并采用**无损重新封装**（remux）：不重新编码，画质无损、体积不增。

        返回 (最终文件列表, 说明文字, 错误信息列表)。
        """
        if len(files) < 2:
            return files, "", []
        if ext != "mp4":
            return files, "", [
                f"本次录制产生 {len(files)} 个分段；WebM 暂不支持自动合并，已保留全部分段"]

        try:
            import mp4merge
        except Exception as exc:
            log_warn("pages.record", exc)
            return files, "", [f"合并模块加载失败，已保留全部分段：{exc}"]

        out_path = str(Path(files[0]).parent / f"{base}.mp4")
        try:
            ok, msg = mp4merge.merge_segments(files, out_path)
        except Exception as exc:
            log_warn("pages.record", exc)
            return files, "", [f"合并失败，已保留全部分段：{exc}"]
        if not ok:
            return files, "", [f"合并失败，已保留全部分段：{msg}"]

        # 合并成功后删除中间分段，只留完整文件
        removed = 0
        for f in files:
            try:
                os.remove(f)
                removed += 1
            except OSError:
                pass
        note = f"{msg}；已清理 {removed} 个分段文件"
        return [out_path], note, []

    def _refresh_preview(self, manual=False):
        """抓一帧设备画面做预览。

        做法与截屏一致（exec-out screencap -p）。截屏本身就要 1~5 秒，
        所以这里按实测耗时自适应间隔：慢设备自动降频，避免拖慢录制。
        """
        if self._preview_busy or not getattr(self.main, "connected", False):
            return
        self._preview_busy = True
        t0 = time.time()

        def job():
            try:
                rc, out, _err = self.adb.run(
                    self.adb._s(["exec-out", "screencap", "-p"]), timeout=30, binary=True)
            except Exception as exc:
                log_warn("pages.record", exc)
                return b""
            return out if rc == 0 and out.startswith(b"\x89PNG") else b""

        def done(data):
            self._preview_busy = False
            cost = time.time() - t0
            if not data:
                self.lbl_preview.setText("预览获取失败（可点「刷新一帧」重试）")
                return
            pm = QPixmap()
            if pm.loadFromData(data):
                self.preview.setPixmap(pm.scaled(
                    max(320, self.preview.width() - 12),
                    max(200, self.preview.height() - 12),
                    Qt.KeepAspectRatio, Qt.SmoothTransformation))
            if cost > 3.0:
                self._preview_slow += 1
                self._preview_timer.setInterval(int(max(4000, cost * 1500)))
                self.lbl_preview.setText(
                    f"预览 {cost:.1f} 秒/帧 · 设备较慢，已自动降频")
            else:
                self._preview_slow = 0
                self._preview_timer.setInterval(2000)
                self.lbl_preview.setText(f"预览 {cost:.1f} 秒/帧 · 自动刷新中")

        self.worker(job, on_done=done,
                    on_fail=lambda e: (setattr(self, "_preview_busy", False),
                                       self.lbl_preview.setText(f"预览失败：{e}")))

    def open_output_file(self, row, _col=0):
        it = self.file_table.item(row, 0)
        path = it.data(Qt.UserRole) if it else ""
        if path and Path(path).exists():
            try:
                os.startfile(path)
            except Exception as exc:
                QMessageBox.warning(self, "打开失败", str(exc))
        else:
            QMessageBox.information(self, "文件不存在", "该文件已被移动或删除。")

    def cfg_remux_enabled(self):
        return bool(self.main.cfg["rec_remux"]) and self._engine == "scrcpy"

    def _faststart_remux(self, path: Path, on_done=None):
        """录制完成后用内置 ffmpeg 重封装（-c copy 流复制，秒级）。

        作用：moov 移到文件头（faststart），任何播放器/网盘预览即点即开；
        同时由 ffmpeg 严格校验容器，万一封装有瑕疵自动重写兜底。
        失败时保留原文件不动（原文件本身已可播放）。
        """
        if not path.exists() or path.stat().st_size < 1024:
            if on_done:
                on_done(False)
            return
        tmp = path.with_suffix(".fs.mp4")

        def job():
            import subprocess as sp
            ffmpeg = AdbClient.ffmpeg_path()
            if not ffmpeg:
                return -1
            r = sp.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
                        "-i", str(path), "-c", "copy",
                        "-movflags", "+faststart", str(tmp)],
                       capture_output=True, timeout=600)
            return r.returncode

        def done(rc):
            optimized = False
            if rc == 0 and tmp.exists() and tmp.stat().st_size > 1024:
                try:
                    os.replace(tmp, path)
                    optimized = True
                except OSError:
                    pass
            if not optimized:
                try:
                    tmp.unlink(missing_ok=True)
                except Exception as exc:
                    log_warn("pages.record", exc)
            if on_done:
                on_done(optimized)

        def fail(_error):
            try:
                tmp.unlink(missing_ok=True)
            except Exception as exc:
                log_warn("pages.record", exc)
            if on_done:
                on_done(False)

        self.worker(job, on_done=done, on_fail=fail)

    def _normalize_cfr(self, path):
        """后台把 VFR 时间表规整为 CFR，完成后刷新诊断文字。"""
        def job():
            ok, msg = normalize_mp4_cfr(path)
            return ok, msg, analyze_mp4_video(path)

        def done(res):
            ok, msg, info = res
            if ok:
                self.video_hint.setText(
                    f"已自动规整帧率：{msg}\n"
                    f"规整后 {info['seconds']} 秒 / {info['frames']} 帧 / {info['fps']} fps / "
                    f"最长 {info['max_gap']} 秒无新画面")
            else:
                self.video_hint.setText(self.video_hint.text() + f"\n（未规整：{msg}）")

        self.worker(job, on_done=done,
                    on_fail=lambda e: self.video_hint.setText(
                        self.video_hint.text() + f"\n（规整失败：{e}）"))

    def _update_video_hint(self, files):
        """录制完成后给出实测帧率与卡顿判断，并给出可执行的改进建议。"""
        mp4 = [f for f in files if str(f).lower().endswith(".mp4")]
        if not mp4:
            self.video_hint.setText("—")
            self.video_hint.setToolTip("")
            return
        info = analyze_mp4_video(mp4[0])
        if not info:
            self.video_hint.setText("未能解析视频帧信息。")
            self.video_hint.setToolTip("")
            return
        text = (f"实测 {info['seconds']} 秒 / {info['frames']} 帧，"
                f"平均 {info['fps']} fps，最长 {info['max_gap']} 秒无新画面")
        is_scrcpy_file = self._engine == "scrcpy"
        if is_scrcpy_file:
            # scrcpy 引擎：平滑补帧后 max_gap 应≈恒定；帧率低说明编码器持续欠载
            if info["fps"] < 12:
                text += ("\n判定：编码器持续欠载（帧率过低）。建议选「长边 800（弱设备流畅推荐）」"
                         "分辨率，或关闭「录制时自动刷新预览」后重录。")
            elif info["max_gap"] > 0.5:
                text += ("\n判定：仍有明显空洞。建议降低分辨率（长边 ≤800）或降低码率后重录。")
            elif info["fps"] < 20:
                text += ("\n判定：可用。帧率中等，画面变化剧烈时有轻微跳感，"
                         "追求更顺滑可改用「长边 800」分辨率。")
            else:
                text += "\n判定：帧率正常且时间轴恒定，可流畅播放。"
        else:
            if info["max_gap"] > 1.0 or info["fps"] < 15:
                text += ("\n判定：明显掉帧。弱设备建议改用 scrcpy 引擎（本工具默认），"
                         "并把分辨率调到「长边 800（弱设备流畅推荐）」；"
                         "同时避免录制时截屏 / 刷应用列表。")
            elif info["fps"] < 27:
                text += ("\n判定：帧率偏低。画面变化快时会显得不连贯；"
                         "建议改用 scrcpy 引擎获得更稳的帧率。")
            else:
                text += "\n判定：帧率正常。"
        self.video_hint.setText(text)
        self.video_hint.setToolTip(text)

    def _tick(self):
        # 实时欠载提示：scrcpy 静屏时编码器几乎不出帧，连续 2 秒无新帧即提示用户，
        # 避免误以为卡死；一旦恢复出帧自动清除提示。
        rec = getattr(self, "_rec", None)
        if rec is not None and self._engine == "scrcpy":
            n = rec.live_frames
            if n > self._last_vframes:
                self._last_vframes = n
                self._stall_sec = 0
                if self._stall_lbl:
                    self._stall_lbl = False
                    self.state_lbl.setText("录制中（scrcpy 引擎）…")
            elif n > 0:
                self._stall_sec += 1
                if self._stall_sec >= 2 and not self._stall_lbl:
                    self._stall_lbl = True
                    self.state_lbl.setText(
                        "录制中（scrcpy）· 连续 2 秒无新画面：画面静止或编码器欠载，"
                        "可轻滑屏幕；若持续请改「长边 800」")
        elapsed = int(time.time() - self._start_ts)
        self.metric_elapsed.set_value(self._hms(elapsed))
        if self._duration > 0:
            left = max(0, self._duration - elapsed)
            self.metric_left.set_value(self._hms(left))
            self.progress.setValue(min(100, int(elapsed * 100 / self._duration)))
            # scrcpy 引擎由录制线程按启动完成后的 end 精确停止；此处不置 _stop_flag，
            # 否则启动慢时会在 rec.start() 期间就把任务掐掉（见 _launch_scrcpy 注释）
            if left <= 0 and getattr(self, "_engine", "") != "scrcpy":
                self.state_lbl.setText("录制时长已到，正在停止…")
                self._stop_flag = True
                self.btn_stop.setEnabled(False)
        else:
            self.metric_left.set_value("手动停止")
        total = 0
        for p in self._files:
            try:
                total += os.path.getsize(p)
            except OSError:
                pass
        val, unit = self._fmt_size(total)
        self.metric_size.set_value(val, unit)

    def _set_audio_notice(self, text, level):
        """音频提示条：配色走 QSS #AudioNotice[level=...]，深浅色自动切换。"""
        self.audio_notice.setText(text)
        self.audio_notice.setProperty("level", level)
        st = self.audio_notice.style()
        st.unpolish(self.audio_notice)
        st.polish(self.audio_notice)

    def _update_audio_notice(self, enabled):
        if not hasattr(self, "audio_notice"):
            return
        if enabled and self.engine_combo.currentData() != "scrcpy":
            self._set_audio_notice(
                "当前选择 screenrecord；该引擎不支持内部音频，本次仍会是静音录像。", "warn")
            return
        if enabled:
            self._set_audio_notice(
                "已开启内部声音采集。若设备或 ROM 限制捕获，结果会提示并保留无声视频。", "ok")
        else:
            self._set_audio_notice(
                "当前为静音录像。要录到设备播放的声音，请勾选此项并使用 scrcpy 引擎。", "warn")

    def refresh_output_history(self):
        """Show every completed recording in the current output directory."""
        try:
            folder = Path(self._rec_dir())
            files = sorted(
                (p for p in folder.iterdir() if p.is_file()
                 and p.suffix.lower() in {".mp4", ".mkv", ".webm", ".mov"}),
                key=lambda p: p.stat().st_mtime, reverse=True)
        except (OSError, TypeError):
            files = []
        table = self.file_table
        table.setRowCount(len(files))
        for row, path in enumerate(files):
            try:
                size = path.stat().st_size
            except OSError:
                size = 0
            items = (QTableWidgetItem(path.name),
                     QTableWidgetItem(human_size(size)),
                     QTableWidgetItem(str(path.parent)))
            items[0].setToolTip(str(path))
            items[1].setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            items[2].setToolTip(str(path))
            for col, item in enumerate(items):
                item.setData(Qt.UserRole, str(path))
                table.setItem(row, col, item)

    def stop_recording(self):
        if self._proc is None:
            return
        self._stop_flag = True
        self.state_lbl.setText("正在停止录制…")
        self.btn_stop.setEnabled(False)

    def _finish(self, files, errors=None):
        if self._timer:
            self._timer.stop()
        try:
            self._preview_timer.stop()
        except Exception as exc:
            log_warn("pages.record", exc)
        self._proc = None
        # 每日定时需保持待命状态，保证次日仍能自动触发
        if self.schedule_combo.currentData() != "daily":
            self._armed = False
        self.btn_stop.setEnabled(False)
        self.progress.setVisible(False)
        total = 0
        for i, f in enumerate(files):
            try:
                size = os.path.getsize(f)
            except OSError:
                size = 0
            total += size
            it0 = QTableWidgetItem(Path(f).name)
            it0.setToolTip(f)
            it1 = QTableWidgetItem(human_size(size))
            it1.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            it2 = QTableWidgetItem(str(Path(f).parent))
            it2.setToolTip(f)
            for col, it in ((0, it0), (1, it1), (2, it2)):
                it.setData(Qt.UserRole, f)
                self.file_table.setItem(i, col, it)
        self.refresh_output_history()
        self._update_video_hint(files)
        if self.chk_cfr.isChecked() and self._engine != "scrcpy":
            # scrcpy 引擎产物已经过平滑补帧（空洞填充+恒定帧率），
            # 且录制后还会做 ffmpeg faststart 重封装——不再做文件级 CFR 规整
            mp4 = [f for f in files if str(f).lower().endswith(".mp4")]
            if mp4:
                # 含音频轨的文件（scrcpy 引擎）不能规整 CFR——会破坏音画同步
                has_audio = False
                try:
                    fsize = os.path.getsize(mp4[0])
                    with open(mp4[0], "rb") as fh:
                        fh.seek(max(0, fsize - 2 * 1024 * 1024))
                        has_audio = b"mp4a" in fh.read()
                except OSError:
                    pass
                if has_audio:
                    self.main.banner.show_msg(
                        "该文件含音频轨，已跳过 CFR 规整（规整会破坏音画同步）", "info", 8000)
                else:
                    self._normalize_cfr(mp4[0])
        val, unit = self._fmt_size(total)
        self.metric_size.set_value(val, unit)
        errors = [e for e in (errors or []) if e]
        mp4s = [f for f in files if str(f).lower().endswith(".mp4")]
        if self.cfg_remux_enabled() and mp4s:
            self.file_table.setEnabled(False)
            self.state_lbl.setText("录制已停止，正在整理并校验文件…")
            remux_failures = []

            def remux_next(index=0):
                if index >= len(mp4s):
                    self.file_table.setEnabled(True)
                    self._update_file_table_sizes(files)
                    self._update_video_hint(files)
                    final_errors = list(errors)
                    if remux_failures:
                        final_errors.append(
                            f"{len(remux_failures)} 个文件未完成快速打开优化，已保留原始录像")
                    self._report_finished(files, final_errors)
                    return
                self._faststart_remux(
                    Path(mp4s[index]),
                    on_done=lambda ok: (remux_failures.append(mp4s[index]) if not ok else None,
                                        remux_next(index + 1)))

            remux_next()
            return
        self._report_finished(files, errors)

    def _update_file_table_sizes(self, files):
        self.refresh_output_history()
        total = 0
        for path in files:
            try:
                total += os.path.getsize(path)
            except OSError:
                pass
        val, unit = self._fmt_size(total)
        self.metric_size.set_value(val, unit)

    def _report_finished(self, files, errors):
        self.btn_start.setEnabled(True)
        self.file_table.setEnabled(True)
        total = 0
        for path in files:
            try:
                total += os.path.getsize(path)
            except OSError:
                pass
        val, unit = self._fmt_size(total)
        self.metric_size.set_value(val, unit)
        # 合并成功说明不是警告，单独提示
        merge_notes = [e for e in errors if e.startswith("已合并")]
        warns = [e for e in errors if not e.startswith("已合并")]
        if files:
            self.state_lbl.setText(
                f"录制完成：{len(files)} 个文件，共 {val} {unit}，"
                f"已保存到 {self._rec_dir()}")
            self.main.banner.show_msg(
                f"录制完成，{len(files)} 个文件已保存到 {self._rec_dir()}", "ok", 8000)
            for note in merge_notes:
                self.main.banner.show_msg(f"分段已合并：{note}", "ok", 9000)
            if warns:
                self.main.banner.show_msg(
                    f"录制完成，但有 {len(warns)} 条警告：{warns[0][:120]}", "info", 9000)
        else:
            reason = warns[0] if warns else ""
            if "INVALID_LAYER_STACK" in " ".join(warns):
                reason = (reason + "（屏幕显示层不可用，请确认设备已解锁且屏幕点亮）").strip()
            self.state_lbl.setText(
                f"录制结束（未生成文件）{'：' + reason if reason else ''}")
            detail = "；".join(warns[:3])
            self.main.banner.show_msg(
                f"录制结束，未生成文件。{detail}" if detail else "录制结束，未生成文件",
                "err", 10000)
        if files:
            self._verify_recordings(files)

    def _verify_recordings(self, files):
        """录制完成后后台跑严格 MP4 容器校验 + ffmpeg 解码校验，并标注在录制质量行。"""
        mp4s = [f for f in files if str(f).lower().endswith(".mp4")]
        if not mp4s:
            return

        def job():
            out = []
            for f in mp4s:
                ok, msg, cfr, _detail = strict_check_mp4(f)
                dec = ffmpeg_decode_check(f)
                info = analyze_mp4_video(f) or {}
                out.append((Path(f).name, ok, msg, cfr, dec, info))
            return out

        def done(rows):
            parts = []
            all_ok = True
            for _name, ok, msg, cfr, dec, info in rows:
                dec_ok = dec is not None and dec[0] == 0 and dec[1] == 0
                if not (ok and dec_ok):
                    all_ok = False
                tag = "✓" if (ok and dec_ok) else "⚠"
                dec_txt = (f"ffmpeg {dec[1]} 错" if dec is not None else "ffmpeg 不可用")
                parts.append(
                    f"{tag} 校验：{info.get('seconds', 0)} 秒 / {info.get('frames', 0)} 帧 / "
                    f"{info.get('fps', 0)} fps / {'CFR' if cfr else '非恒定间隔'} / "
                    f"{msg} / {dec_txt}")
            text = "\n".join(parts)
            self.video_hint.setText(self.video_hint.text() + "\n" + text)
            self.video_hint.setToolTip(text)
            if all_ok and "严格校验通过" not in self.state_lbl.text():
                self.state_lbl.setText(self.state_lbl.text() + "（严格校验通过）")
            elif not all_ok:
                self.main.banner.show_msg("录制品严格校验发现异常，详见录制质量诊断行",
                                          "info", 9000)

        self.worker(job, on_done=done,
                    on_fail=lambda e: self.video_hint.setText(
                        self.video_hint.text() + f"\n（校验异常：{e}）"))

    def stop_any(self):
        """关闭窗口时中止仍在进行的录制。"""
        if self._proc is not None:
            self._stop_flag = True
            try:
                self.adb.stop_screenrecord(self.main.serial)
            except Exception as exc:
                log_warn("pages.record", exc)
