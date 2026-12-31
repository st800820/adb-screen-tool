# -*- coding: utf-8 -*-
"""系统工具集对话框（v1.20.0 从 control.py 拆出）。"""
from tool_log import log_warn
import re

from PySide6.QtCore import Qt, QThreadPool
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QFrame, QHBoxLayout, QLabel,
    QListWidget, QMessageBox, QPushButton, QScrollArea, QSpinBox,
    QVBoxLayout, QWidget,
)

from ...core.adb import Worker, _keep
from ...core.emmc import _is_root, _root_sh
from clean_boost import CLEAN_ITEMS, DEFAULT_KEYS, run_clean_boost
from ...core.sysparse import (
    parse_disabled_packages, parse_home_activities, parse_resolve_component,
    parse_wm_density, parse_wm_size,
)
from ...ui.widgets import Card
from .package_pick import PackagePickDialog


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

        # ================= 卡片 5：清除加速（一键清理） =================
        c_clean = Card("清除加速（一键清理）")
        c_clean.add(self._hint(
            "逐项列明清理范围，默认仅勾选安全项；高影响项须主动勾选并二次确认。"
            "不会删除照片 / 短信 / 联系人 / 应用私有数据。"))
        self.clean_checks = {}
        for it in CLEAN_ITEMS:
            cb = QCheckBox(f"{it['label']} — {it['detail']}")
            cb.setObjectName("Hint")
            cb.setChecked(it["key"] in DEFAULT_KEYS)
            cb.setToolTip(it["detail"])
            self.clean_checks[it["key"]] = cb
            c_clean.add(cb)
        c_row = QHBoxLayout()
        self.btn_clean = QPushButton("开始清除加速")
        self.btn_clean.setObjectName("SoftButton")
        self.btn_clean.clicked.connect(self.clean_boost)
        c_row.addWidget(self.btn_clean)
        c_row.addStretch(1)
        c_clean.add_layout(c_row)
        self.lbl_clean = QLabel("—")
        self.lbl_clean.setObjectName("Hint")
        self.lbl_clean.setWordWrap(True)
        c_clean.add(self.lbl_clean)
        body.addWidget(c_clean)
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
                log_warn("control_dialogs.system_tools", exc)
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

    def clean_boost(self):
        """执行清除加速：逐项列明范围 + 二次确认 + 后台执行 + 结果汇总。"""
        if not getattr(self.main, "connected", False):
            self.status.setText("未连接设备，无法执行清除加速。")
            return
        if self._busy:
            return
        keys = [k for k, cb in self.clean_checks.items() if cb.isChecked()]
        if not keys:
            self.lbl_clean.setText("请至少勾选一个清理项。")
            return
        labels = [next(it["label"] for it in CLEAN_ITEMS if it["key"] == k) for k in keys]
        risky = [k for k in keys if k not in DEFAULT_KEYS]
        msg = "本次将执行以下清理：\n  • " + "\n  • ".join(labels) + "\n\n"
        if risky:
            msg += ("其中包含高影响项（会停止后台应用 / 删除应用外部缓存 / 清空 logcat），"
                    "可能导致正在运行的任务中断或老设备 logd 卡死。\n\n")
        msg += "确认继续？"
        if QMessageBox.warning(self, "确认清除加速", msg,
                               QMessageBox.Yes | QMessageBox.No,
                               QMessageBox.No) != QMessageBox.Yes:
            return
        adb, serial = self.main.adb, self.main.serial
        self._busy = True
        self.btn_clean.setEnabled(False)
        self.lbl_clean.setText("正在清理…")

        def job():
            return run_clean_boost(adb, serial, keys)

        def done(res):
            self._busy = False
            self.btn_clean.setEnabled(True)
            ok_n = sum(1 for it in res["items"] if it["ok"])
            freed = res["freed_kb"]
            freed_text = f"约 {freed / 1024:.1f} MB" if freed >= 1024 else f"{freed} KB"
            summary = (f"完成 {ok_n}/{len(res['items'])} 项；"
                       f"pm trim-caches 报告释放 {freed_text}（其余项不统计字节）")
            self.lbl_clean.setText(summary)
            self.status.setText(summary)
            self.main.banner.show_msg(f"清除加速：{summary}", "ok", 6000)

        def fail(e):
            self._busy = False
            self.btn_clean.setEnabled(True)
            self.lbl_clean.setText(f"清除加速失败：{e}")
            self.status.setText(f"清除加速失败：{e}")

        w = Worker(job)
        _keep(self.main, w)
        w.signals.done.connect(done)
        w.signals.fail.connect(fail)
        QThreadPool.globalInstance().start(w)
