# -*- coding: utf-8 -*-
"""首页仪表盘。"""

from tool_log import log_warn
import re
import time

from PySide6.QtCore import Qt, QTimer, QSize
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QLabel, QPushButton, QHBoxLayout, QGridLayout, QSizePolicy,
)

from ..core.metrics import CpuSampler
from ..core.probe import DeviceProbe
from ..core.utils import device_name_from_props, human_size
from ..ui.icons import key_icon
from ..ui.theme import TOK_SPACE
from ..ui.widgets import BasePage, Card, RingGauge, add_page_header
from .perf import PerfPage


class HomePage(BasePage):
    """首页仪表盘（v1.17，对标开心电视助手「我的设备」）。

    上：左「屏幕预览 + 四环仪表」、右「设备摘要」；下：「快捷操作」宫格。
    未连接时给出空状态引导，不再让用户对着 18 个「—」发呆。
    """

    # (目标页面, 按钮文字, 图标类型, 图标色)
    QUICK = (
        ("屏幕截取", "截屏", "ok", "#2563EB"),
        ("屏幕录制", "录屏", "playpause", "#DC2626"),
        ("应用管理", "应用", "menu", "#16A34A"),
        ("远程控制", "遥控", "remote", "#7C3AED"),
        ("远程控制", "文件", "recent", "#0EA5E9"),
        ("性能监控", "性能", "eye", "#D97706"),
        ("诊断采集", "诊断", "info", "#64748B"),
        ("局域网扫描", "扫描", "wake", "#DB2777"),
        ("设备信息", "设备", "home", "#0F766E"),
        ("设置", "设置", "settings", "#475569"),
    )

    SUMMARY_KEYS = (
        "设备名称", "设备类型", "Android 版本", "SDK 版本", "CPU 架构",
        "处理器", "序列号", "系统 RAM", "内部存储", "Root 权限",
    )

    def __init__(self, main):
        super().__init__(main)
        self._preview_busy = False
        self._refreshing = False
        root = add_page_header(self, "我的设备", "Device Info & Monitor")
        btn = QPushButton("刷新")
        btn.setObjectName("GhostButton")
        btn.setToolTip("刷新屏幕预览、四环仪表与设备摘要")
        btn.clicked.connect(lambda: self.refresh_all(manual=True))
        self._page_header.add_action(btn)

        top = QHBoxLayout()
        top.setSpacing(TOK_SPACE)

        # ---- 左：屏幕预览 + 四环 ----
        prev_card = Card("屏幕预览")
        self.btn_preview = QPushButton("刷新画面")
        self.btn_preview.setObjectName("GhostButton")
        self.btn_preview.setToolTip("读取设备当前画面（只预览，不保存）")
        self.btn_preview.clicked.connect(self.refresh_preview)
        prev_card.add_title_widget(self.btn_preview)
        self.preview = QLabel("连接设备后显示画面")
        self.preview.setObjectName("PreviewBox")
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setMinimumHeight(120)   # 680 高窗口下四环 + 预览也要排得下
        self.preview.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        prev_card.add(self.preview, 1)
        ring_row = QHBoxLayout()
        ring_row.setSpacing(6)
        self.r_cpu = RingGauge("CPU 占用", "#2563EB")
        self.r_mem = RingGauge("内存占用", "#16A34A")
        self.r_temp = RingGauge("设备温度", "#DC2626")
        self.r_disk = RingGauge("存储占用", "#9333EA")
        for r in (self.r_cpu, self.r_mem, self.r_temp, self.r_disk):
            r.setMinimumSize(92, 94)
            ring_row.addWidget(r, 1)
        prev_card.add_layout(ring_row)
        top.addWidget(prev_card, 5)

        # ---- 右：设备摘要 ----
        info_card = Card("设备信息")
        more = QPushButton("查看全部 ›")
        more.setObjectName("LinkButton")
        more.setCursor(Qt.PointingHandCursor)
        more.clicked.connect(lambda: self.main.goto_page("设备信息"))
        info_card.add_title_widget(more)
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(6)
        self._kv = {}
        for i, key in enumerate(self.SUMMARY_KEYS):
            k = QLabel(key)
            k.setObjectName("KVKey")
            v = QLabel("—")
            v.setObjectName("KVVal")
            v.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            v.setTextInteractionFlags(Qt.TextSelectableByMouse)
            grid.addWidget(k, i, 0)
            grid.addWidget(v, i, 1)
            self._kv[key] = v
        grid.setColumnStretch(1, 1)
        info_card.add_layout(grid)
        info_card.v.addStretch(1)
        top.addWidget(info_card, 4)
        root.addLayout(top, 1)

        # ---- 下：快捷操作宫格 ----
        quick_card = Card("快捷操作")
        qgrid = QGridLayout()
        qgrid.setSpacing(8)
        for i, (page_name, text, kind, color) in enumerate(self.QUICK):
            b = QPushButton(text)
            b.setObjectName("TileButton")
            b.setIcon(key_icon(kind, color))
            b.setIconSize(QSize(20, 20))
            b.setMinimumHeight(46)
            b.setCursor(Qt.PointingHandCursor)
            b.setToolTip(f"前往「{page_name}」")
            b.clicked.connect(lambda _=False, n=page_name: self.main.goto_page(n))
            qgrid.addWidget(b, i // 5, i % 5)
        quick_card.add_layout(qgrid)
        root.addWidget(quick_card)

    # ---------- 刷新 ----------
    def showEvent(self, e):
        super().showEvent(e)
        if getattr(self.main, "connected", False):
            QTimer.singleShot(120, self.refresh_all)

    def refresh_all(self, manual=False):
        if not getattr(self.main, "connected", False):
            self._clear()
            if manual:
                self.main.banner.show_msg("尚未连接设备：先输入 IP 连接，或到「局域网扫描」发现设备。", "info", 4000)
            return
        if self._refreshing:
            return
        self._refreshing = True

        def job():
            adb = self.adb
            info = self.main.page("设备信息")
            props = adb.getprop_all()
            raw_mem = adb.shell("cat /proc/meminfo")
            mem = info._parse_meminfo(raw_mem)
            # 内存占用百分比必须用原始 /proc/meminfo 计算：mem 是给人看的格式化文本，
            # 旧实现拿它喂 _pct 永远解析不到 MemTotal → 首页内存环一直显示「—」
            mem_pct = self._pct(raw_mem, "MemTotal", ("MemAvailable", "MemFree"))
            disk = DeviceProbe(adb).storage()
            batt_t = PerfPage._parse_temp(adb)
            cpu = None
            try:
                sampler = CpuSampler()
                sampler.sample(adb)
                time.sleep(0.25)
                cpu = sampler.sample(adb)
            except Exception as exc:
                log_warn("pages.home", exc)
                cpu = None
            return props, mem, mem_pct, disk, batt_t, cpu

        def done(res):
            self._refreshing = False
            props, mem, mem_pct, disk, temp, cpu = res
            name = device_name_from_props(props, self.main.serial)
            model = props.get("ro.product.model", "") or name
            plat = props.get("ro.soc.model") or props.get("ro.board.platform") or "—"
            total, used, avail, pct = disk
            kv = self._kv
            kv["设备名称"].setText(model or "—")
            info = self.main.page("设备信息")
            for key, src in (("设备类型", "设备类型"), ("Android 版本", "Android 版本"),
                             ("SDK 版本", "SDK 版本"), ("Root 权限", "Root 状态")):
                val = info.fields[src].text() if src in info.fields else "—"
                kv[key].setText(val or "—")
            kv["CPU 架构"].setText(props.get("ro.product.cpu.abi", "") or "—")
            kv["处理器"].setText(plat)
            kv["序列号"].setText(props.get("ro.serialno", "") or self.main.serial or "—")
            kv["系统 RAM"].setText(self._ram_total(mem))
            kv["内部存储"].setText(
                f"{human_size(total)}（已用 {pct:.0f}%）" if total else "—")
            # 四环：CPU / 内存 / 温度 / 存储
            if cpu is not None:
                self.r_cpu.set_value(cpu)
            else:
                self.r_cpu.set_value(0, "—")
            mem_pct = mem_pct if isinstance(mem_pct, (int, float)) else None
            self.r_mem.set_value(mem_pct) if mem_pct is not None else self.r_mem.set_value(0, "—")
            if temp is not None:
                self.r_temp.set_value(min(temp, 100.0), f"{temp:.0f}°C")
            else:
                self.r_temp.set_value(0, "—")
            self.r_disk.set_value(pct) if total else self.r_disk.set_value(0, "—")
            self.preview.setText(f"已连接 {self.main.serial}\n点右上角「刷新画面」读取当前画面")

        self.worker(job, on_done=done,
                    on_fail=lambda e: (setattr(self, "_refreshing", False),
                                       self.main.banner.show_msg(f"首页刷新失败：{e}", "err", 5000)))

    def refresh_preview(self):
        if not getattr(self.main, "connected", False):
            self.main.banner.show_msg("尚未连接设备", "info", 3000)
            return
        if self._preview_busy:
            return
        self._preview_busy = True
        shot = self.main.page("屏幕截取")

        def job():
            return shot._exec_out_screencap()

        def done(data):
            self._preview_busy = False
            if not data or data[:4] != b"\x89PNG":
                self.preview.setText("读取失败：设备息屏或暂不可截屏")
                return
            pm = QPixmap()
            if pm.loadFromData(data):
                self.preview.setPixmap(pm.scaled(
                    max(320, self.preview.width() - 16),
                    max(180, self.preview.height() - 16),
                    Qt.KeepAspectRatio, Qt.SmoothTransformation))

        self.worker(job, on_done=done,
                    on_fail=lambda e: (setattr(self, "_preview_busy", False),
                                       self.preview.setText(f"读取失败：{e}")))

    def _clear(self):
        self.preview.setPixmap(QPixmap())
        self.preview.setText("未连接设备\n在顶部输入 IP 连接，或到「局域网扫描」发现设备")
        for r in (self.r_cpu, self.r_mem, self.r_temp, self.r_disk):
            r.set_value(0, "—")
        for v in self._kv.values():
            v.setText("—")

    @staticmethod
    def _ram_total(text):
        m = re.search(r"总计\s*([\d.]+\s*GB)", text or "")
        return m.group(1) if m else "—"

    @staticmethod
    def _pct(text, total_key, avail_keys):
        vals = {}
        for line in (text or "").splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                parts = v.strip().split()
                if parts and parts[0].isdigit():
                    vals[k.strip()] = int(parts[0])
        total = vals.get(total_key, 0)
        if not total:
            return None
        avail = next((vals[k] for k in avail_keys if k in vals), 0)
        return max(0.0, min(100.0, (total - avail) / total * 100))
