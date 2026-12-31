# -*- coding: utf-8 -*-
"""性能监控页与悬浮小窗。"""

from tool_log import log_warn
import time
import datetime

from PySide6.QtCore import Qt, QTimer, QThreadPool
from PySide6.QtWidgets import (
    QLabel, QPushButton, QSpinBox, QVBoxLayout, QHBoxLayout, QGridLayout, QFileDialog,
    QProgressBar, QDialog,
)

from ..core.adb import Worker, _keep
from ..core.metrics import CpuSampler, sample_device_metrics
from ..core.paths import app_dir
from ..core.probe import DeviceProbe
from ..core.utils import human_size
from ..ui.widgets import BasePage, Card, MetricCard, RingGauge, Sparkline, add_page_header


class PerfPage(BasePage):
    def __init__(self, main):
        super().__init__(main)
        root = add_page_header(self, "性能监控", "Performance")
        hdr = self._page_header
        il = QLabel("采样间隔(秒)")
        il.setObjectName("FieldLabel")
        self.interval = QSpinBox()
        self.interval.setRange(1, 60)
        self.interval.setValue(int(self.main.cfg["perf_interval"]))
        self.interval.valueChanged.connect(
            lambda v: self.main.cfg.__setitem__("perf_interval", v))
        hdr.add_action(il)
        hdr.add_action(self.interval)
        self.btn_csv = QPushButton("导出 CSV")
        self.btn_csv.setObjectName("GhostButton")
        self.btn_csv.clicked.connect(self.export_csv)
        hdr.add_action(self.btn_csv)
        self.btn_float = QPushButton("悬浮窗")
        self.btn_float.setObjectName("SoftButton")
        self.btn_float.setToolTip("打开置顶性能小窗：CPU/内存/温度/上下行，可拖动")
        self.btn_float.clicked.connect(self.toggle_float)
        hdr.add_action(self.btn_float)
        self.btn_start = QPushButton("开始监控")
        self.btn_start.setObjectName("PrimaryButton")
        self.btn_start.clicked.connect(self.toggle)
        hdr.add_action(self.btn_start)

        # 指标行：四环仪表 + 下行/上行/温度三张数字卡同排（用户要求合并一行）
        row = QHBoxLayout()
        row.setSpacing(8)
        self.r_cpu = RingGauge("CPU 占用", "#2563EB")
        self.r_mem = RingGauge("内存占用", "#16A34A")
        self.r_batt = RingGauge("电池电量", "#D97706")
        self.r_disk = RingGauge("存储占用", "#9333EA")
        self.m_net = MetricCard("下行速率", "KB/s", "#0EA5E9")
        self.m_netup = MetricCard("上行速率", "KB/s", "#F59E0B")
        self.m_temp = MetricCard("设备温度", "°C", "#DC2626")
        for w in (self.r_cpu, self.r_mem, self.r_batt, self.r_disk,
                  self.m_net, self.m_netup, self.m_temp):
            row.addWidget(w, 1)
        root.addLayout(row)

        # 存储明细条：总量 / 已用 / 可用（颜色走主题 QSS#DiskStat，兼容深色模式）
        disk_card = Card("存储空间")
        disk_row = QHBoxLayout()
        self.disk_total = QLabel("总量 —")
        self.disk_used = QLabel("已用 —")
        self.disk_free = QLabel("可用 —")
        for lbl, role in ((self.disk_total, "total"), (self.disk_used, "used"),
                          (self.disk_free, "free")):
            lbl.setObjectName("DiskStat")
            lbl.setProperty("role", role)
            disk_row.addWidget(lbl)
        disk_row.addStretch(1)
        disk_card.add_layout(disk_row)
        self.disk_bar = QProgressBar()
        self.disk_bar.setRange(0, 100)
        self.disk_bar.setValue(0)
        self.disk_bar.setFormat("存储占用 %p%")
        self.disk_bar.setTextVisible(True)
        disk_card.add(self.disk_bar)
        root.addWidget(disk_card)

        charts = QHBoxLayout()
        self.c_cpu = Sparkline("CPU 占用趋势", "#2563EB", "%")
        self.c_mem = Sparkline("内存占用趋势", "#16A34A", "%")
        self.c_disk = Sparkline("存储占用趋势", "#9333EA", "%")
        self.c_temp = Sparkline("设备温度趋势", "#DC2626", "°C", ymax=50.0)
        charts.addWidget(self.c_cpu)
        charts.addWidget(self.c_mem)
        charts.addWidget(self.c_disk)
        charts.addWidget(self.c_temp)
        root.addLayout(charts, 1)

        self.history = []
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.sample)
        self.running = False
        self._net_prev = None
        self.cpu_sampler = CpuSampler()
        self.last_cpu = 0.0

    def showEvent(self, e):
        super().showEvent(e)
        if getattr(self.main, "connected", False) and not self.running:
            QTimer.singleShot(120, self.toggle)

    # ---- 悬浮小窗 ----
    def toggle_float(self):
        if self.main.float_perf_win is not None:
            self.main.float_perf_win.close()
            return
        if not self.require_device():
            return
        self.main.float_perf_win = FloatPerfWindow(self.main)
        self.main.float_perf_win.show()
        self.sync_float_btn()

    def sync_float_btn(self):
        on = self.main.float_perf_win is not None
        self.btn_float.setText("关闭悬浮窗" if on else "悬浮窗")

    def toggle(self):
        self.running = not self.running
        if self.running:
            self.timer.start(self.interval.value() * 1000)
            self.btn_start.setText("停止监控")
            self.btn_start.setObjectName("GhostButton")
            self.sample()
        else:
            self.timer.stop()
            self.btn_start.setText("开始监控")
            self.btn_start.setObjectName("PrimaryButton")
        self.btn_start.style().unpolish(self.btn_start)
        self.btn_start.style().polish(self.btn_start)

    def sample(self):
        if not self.main.connected:
            self.timer.stop()
            self.running = False
            return

        def job():
            adb = self.adb
            cpu = self.cpu_sampler.sample(adb)
            mem = self._parse_mem(adb)
            batt = self._parse_batt(adb)
            temp = self._parse_temp(adb)
            net = self._parse_net(adb)
            total, used, avail, pct = DeviceProbe(adb).storage()
            return cpu, mem, batt, temp, net, (total, used, avail, pct)

        def done(res):
            cpu, mem, batt, temp, net, disk = res
            rx, tx = net if isinstance(net, tuple) else (net, 0.0)
            if cpu is not None:
                self.last_cpu = cpu
            total, used, avail, pct = disk
            self.r_cpu.set_value(self.last_cpu)
            self.r_mem.set_value(mem)
            if batt is None:
                self.r_batt.set_value(0, "—")
            else:
                self.r_batt.set_value(batt, f"{batt:.0f}%")
            self.r_disk.set_value(pct)
            self.m_net.set_value(f"{rx:.1f}", "KB/s")
            self.m_netup.set_value(f"{tx:.1f}", "KB/s")
            self.m_temp.set_value(
                f"{temp:.1f}" if temp is not None else "—", "°C")
            self.disk_total.setText(f"总量 {human_size(total)}")
            self.disk_used.setText(f"已用 {human_size(used)}")
            self.disk_free.setText(f"可用 {human_size(avail)}")
            self.disk_bar.setValue(int(pct))
            self.c_cpu.set_data(self.c_cpu.data + [self.last_cpu])
            self.c_mem.set_data(self.c_mem.data + [mem])
            self.c_disk.set_data(self.c_disk.data + [pct])
            if temp is not None:
                self.c_temp.set_data(self.c_temp.data + [temp])
            self.history.append(
                (datetime.datetime.now(), self.last_cpu, mem, batt,
                 rx, tx, pct, temp))

        self.worker(job, on_done=done, on_fail=lambda e: None)

    @staticmethod
    def _parse_mem(adb):
        try:
            out = adb.shell("cat /proc/meminfo")
            vals = {}
            for line in out.splitlines():
                if ":" in line:
                    k = line.split(":")[0].strip()
                    v = line.split(":")[1].strip().split(" ")[0]
                    if v.isdigit():
                        vals[k] = int(v)
            total = vals.get("MemTotal", 0)
            avail = vals.get("MemAvailable", vals.get("MemFree", 0))
            if total:
                return (total - avail) / total * 100
        except Exception as exc:
            log_warn("pages.perf", exc)
        return 0.0

    @staticmethod
    def _parse_batt(adb):
        """电池电量 %；无电池设备（电视 / 机顶盒，dumpsys 报 present: false）返回 None。"""
        try:
            out = adb.shell("dumpsys battery")
            kv = {}
            for line in out.splitlines():
                if ":" in line:
                    k, v = line.split(":", 1)
                    kv[k.strip()] = v.strip()
            if kv.get("present", "true").lower() == "false":
                return None
            if (kv.get("voltage") in ("0", "0.0")
                    and kv.get("temperature") in ("0", "0.0")):
                return None
            if "level" in kv:
                return float(kv["level"])
        except Exception as exc:
            log_warn("pages.perf", exc)
        return 0.0

    @staticmethod
    def _parse_temp(adb):
        """设备温度 °C（dumpsys battery 的 temperature 为 0.1°C 单位）。

        0 表示无温度传感器（电视盒子 / 无电池设备），返回 None 让界面显示「—」。
        """
        try:
            out = adb.shell("dumpsys battery")
            for line in out.splitlines():
                if "temperature:" in line:
                    v = line.split(":")[1].strip()
                    if v.replace(".", "").isdigit():
                        t = float(v) / 10.0
                        return t if t > 0 else None
        except Exception as exc:
            log_warn("pages.perf", exc)
        return None

    def _parse_net(self, adb):
        """返回 (下行 KB/s, 上行 KB/s)。

        /proc/net/dev 每行：接收 8 列在前（cols[0]=rx_bytes），
        发送 8 列在后（cols[8]=tx_bytes）——原实现误把 tx 当下行。
        """
        try:
            out = adb.shell("cat /proc/net/dev")
            now = time.time()
            rx_total = tx_total = 0
            for line in out.splitlines():
                if ":" not in line:
                    continue
                name, data = line.split(":", 1)
                if name.strip() == "lo":
                    continue
                cols = data.split()
                if len(cols) >= 9 and cols[8].isdigit():
                    rx_total += int(cols[0])
                    tx_total += int(cols[8])
            if self._net_prev is not None:
                ptime, prx, ptx = self._net_prev
                dt = max(now - ptime, 0.001)
                rx = max((rx_total - prx) / dt / 1024, 0)
                tx = max((tx_total - ptx) / dt / 1024, 0)
                return rx, tx
            self._net_prev = (now, rx_total, tx_total)
        except Exception as exc:
            log_warn("pages.perf", exc)
        return 0.0, 0.0

    def export_csv(self):
        if not self.history:
            self.main.banner.show_msg("暂无采样数据", "err", 4000)
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "导出 CSV",
            str(app_dir() / f"perf_{datetime.datetime.now():%Y%m%d_%H%M%S}.csv"),
            "CSV 文件 (*.csv)")
        if not path:
            return
        with open(path, "w", encoding="utf-8-sig", newline="") as f:
            f.write("时间,CPU%,内存%,电池%,下行KBps,上行KBps,存储占用%,温度°C\n")
            for row in self.history:
                ts, cpu, mem, batt, net, netup, disk, temp = row
                t_str = f"{temp:.1f}" if temp is not None else ""
                b_str = f"{batt:.0f}" if batt is not None else ""
                f.write(f"{ts:%Y-%m-%d %H:%M:%S},{cpu:.2f},{mem:.2f},"
                        f"{b_str},{net:.2f},{netup:.2f},{disk:.2f},{t_str}\n")
        self.main.banner.show_msg(f"CSV 已导出：{path}", "ok", 5000)


class FloatPerfWindow(QDialog):
    """性能悬浮小窗：置顶无边框，实时显示 CPU/内存/温度/上下行。"""

    def __init__(self, main):
        super().__init__(None)
        self.main = main
        self.serial = main.serial
        self.setWindowTitle("性能悬浮窗")
        self.setWindowFlags(Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self._drag = None
        self._state = {}
        self._closing = False

        root = QVBoxLayout(self)
        root.setContentsMargins(10, 8, 10, 8)
        root.setSpacing(4)
        head = QHBoxLayout()
        head.addWidget(QLabel(self.serial or "未连接"))
        head.addStretch(1)
        pin = QPushButton("✕")
        pin.setFixedWidth(24)
        pin.setStyleSheet("QPushButton{border:none;color:#94A3B8;font-weight:700;}")
        pin.clicked.connect(self.close)
        head.addWidget(pin)
        root.addLayout(head)
        grid = QGridLayout()
        grid.setSpacing(2)
        self.lbl = {}
        items = (("CPU", "— %"), ("内存", "— %"), ("温度", "— °C"),
                 ("↓", "—"), ("↑", "—"))
        for i, (name, _) in enumerate(items):
            cap = QLabel(name)
            cap.setObjectName("FieldLabel")
            val = QLabel("—")
            val.setStyleSheet("font-size:15px;font-weight:700;")
            grid.addWidget(cap, i // 3, (i % 3) * 2)
            grid.addWidget(val, i // 3, (i % 3) * 2 + 1)
            self.lbl[name] = val
        root.addLayout(grid)
        note = QLabel("拖动移动 · 自动跟随采样")
        note.setObjectName("Hint")
        root.addWidget(note)

        # 恢复位置
        geo = self.main.cfg["float_geo"]
        if geo:
            try:
                x, y = (int(v) for v in geo.split(","))
                self.move(x, y)
            except Exception as exc:
                log_warn("pages.perf", exc)

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(2000)
        self.refresh()

    def refresh(self):
        if self._closing:
            return
        if not self.main.connected:
            for v in self.lbl.values():
                v.setText("—")
            return
        adb = self.main.adb
        serial = self.main.serial

        def job():
            return sample_device_metrics(adb, serial, self._state)

        def done(m):
            self.lbl["CPU"].setText(
                f"{m['cpu']:.0f} %" if m["cpu"] is not None else "— %")
            self.lbl["内存"].setText(
                f"{m['mem']:.0f} %" if m["mem"] is not None else "— %")
            self.lbl["温度"].setText(
                f"{m['temp']:.1f} °C" if m["temp"] is not None else "— °C")
            self.lbl["↓"].setText(
                f"{m['rx']:.1f} KB/s" if m["rx"] is not None else "—")
            self.lbl["↑"].setText(
                f"{m['tx']:.1f} KB/s" if m["tx"] is not None else "—")

        _keep(self.main, self.worker(job, on_done=done, on_fail=lambda e: None))

    def worker(self, fn, on_done=None, on_fail=None):
        w = Worker(fn)
        if on_done:
            w.signals.done.connect(on_done)
        if on_fail:
            w.signals.fail.connect(on_fail)
        QThreadPool.globalInstance().start(w)
        return w

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._drag = e.globalPosition().toPoint() - self.frameGeometry().topLeft()
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if self._drag is not None and e.buttons() & Qt.LeftButton:
            self.move(e.globalPosition().toPoint() - self._drag)
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        self._drag = None
        self.main.cfg["float_geo"] = f"{self.x()},{self.y()}"
        super().mouseReleaseEvent(e)

    def closeEvent(self, e):
        self._closing = True
        self.timer.stop()
        if hasattr(self.main, "float_perf_win") and self.main.float_perf_win is self:
            self.main.float_perf_win = None
            self.main.page("性能监控").sync_float_btn()
        super().closeEvent(e)
