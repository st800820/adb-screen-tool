# -*- coding: utf-8 -*-
"""设备信息页。"""

from tool_log import log_warn
import json
import datetime

from pathlib import Path
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication, QWidget, QLabel, QPushButton, QVBoxLayout, QHBoxLayout, QGridLayout,
    QFileDialog, QScrollArea, QFrame, QFormLayout,
)

from ..core.constants import APP_NAME, APP_VERSION
from ..core.paths import app_dir
from ..core.probe import DeviceProbe
from ..core.utils import device_name_from_props, human_size, sanitize_filename
from ..ui.widgets import BasePage, Card, StatusChip, add_page_header


# ---------------------------------------------------------------- 设备信息页

INFO_FIELDS = [
    ("设备型号 / 名称", ["ro.product.model", "ro.product.device"]),
    ("制造商", ["ro.product.manufacturer", "ro.product.brand"]),
    ("Android 版本", ["ro.build.version.release"]),
    ("SDK 版本", ["ro.build.version.sdk"]),
    ("安全补丁", ["ro.build.version.security_patch"]),
    ("构建指纹", ["ro.build.fingerprint"]),
    ("序列号", ["ro.serialno"]),
    ("处理器", ["ro.product.cpu.abi", "ro.board.platform"]),
]

# 设备信息页展示顺序（固定 19 项，设备类型置于首项）
INFO_ORDER = (
    ["设备类型"] + [n for n, _ in INFO_FIELDS] +
    ["芯片参数", "屏幕分辨率", "内存", "存储", "电池", "网络",
     "运行时间", "系统负载", "Root 状态"]
)


class InfoPage(BasePage):
    """设备信息：顶部设备头卡 + 分组信息（系统 / 硬件 / 存储与电池 / 网络与运行）。"""

    GROUPS = (
        ("系统", ("设备类型", "Android 版本", "SDK 版本", "安全补丁", "构建指纹", "Root 状态")),
        ("硬件", ("设备型号 / 名称", "制造商", "处理器", "芯片参数", "屏幕分辨率", "序列号")),
        ("存储与电池", ("内存", "存储", "电池")),
        ("网络与运行", ("网络", "运行时间", "系统负载")),
    )

    def __init__(self, main):
        super().__init__(main)
        root = add_page_header(self, "设备信息", "Device Info")
        hdr = self._page_header
        rb = QPushButton("刷新")
        rb.setObjectName("PrimaryButton")
        rb.clicked.connect(self.refresh)
        hdr.add_action(rb)
        cb = QPushButton("复制全部信息")
        cb.setObjectName("GhostButton")
        cb.clicked.connect(self.copy_all)
        hdr.add_action(cb)
        jb = QPushButton("导出 JSON")
        jb.setObjectName("SoftButton")
        jb.setToolTip("导出本页检测到的设备信息（结构化 JSON，含原始属性）")
        jb.clicked.connect(self.export_json)
        hdr.add_action(jb)
        eb = QPushButton("导出 TXT")
        eb.setObjectName("GhostButton")
        eb.setToolTip("导出本页检测到的设备信息（纯文本）")
        eb.clicked.connect(self.export_txt)
        hdr.add_action(eb)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        holder = QWidget()
        self._holder = holder
        body = QVBoxLayout(holder)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(12)
        scroll.setWidget(holder)
        root.addWidget(scroll, 1)

        # ---- 设备头卡：型号 + 系统摘要 + 在线态 + 复制序列号 ----
        head = Card()
        hrow = QHBoxLayout()
        hrow.setSpacing(12)
        lcol = QVBoxLayout()
        lcol.setSpacing(2)
        self.head_name = QLabel("未连接设备")
        self.head_name.setObjectName("BigValue")
        self.head_name.setWordWrap(True)
        self.head_sub = QLabel("在顶部输入 IP 连接，或到「局域网扫描」发现设备后点击连接。")
        self.head_sub.setObjectName("Hint")
        self.head_sub.setWordWrap(True)
        lcol.addWidget(self.head_name)
        lcol.addWidget(self.head_sub)
        hrow.addLayout(lcol, 1)
        self.head_state = StatusChip("未连接", "#6B7280", "#EEF1F6")
        hrow.addWidget(self.head_state, 0, Qt.AlignTop)
        self.btn_copy_sn = QPushButton("复制序列号")
        self.btn_copy_sn.setObjectName("GhostButton")
        self.btn_copy_sn.setEnabled(False)
        self.btn_copy_sn.clicked.connect(self._copy_serial)
        hrow.addWidget(self.btn_copy_sn, 0, Qt.AlignTop)
        head.add_layout(hrow)
        body.addWidget(head)

        self.fields = {}
        self.cards = {}
        self._last_props = {}
        self._serial = ""
        self._device_name = sanitize_filename(self.main.serial or "device")
        self._build_cards(body)
        body.addStretch(1)

    def _build_cards(self, parent_layout=None):
        """分组卡片：每组一张卡，键左值右；长内容自动换行，不再手工算行高。"""
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(12)
        for gi, (group, names) in enumerate(self.GROUPS):
            c = Card(group)
            form = QFormLayout()
            form.setHorizontalSpacing(14)
            form.setVerticalSpacing(8)
            form.setLabelAlignment(Qt.AlignLeft | Qt.AlignTop)
            form.setFieldGrowthPolicy(QFormLayout.ExpandingFieldsGrow)
            for name in names:
                k = QLabel(name)
                k.setObjectName("KVKey")
                k.setFixedWidth(92)
                v = QLabel("—")
                v.setObjectName("KVVal")
                v.setWordWrap(True)
                v.setTextInteractionFlags(Qt.TextSelectableByMouse)
                v.setAlignment(Qt.AlignLeft | Qt.AlignTop)
                form.addRow(k, v)
                self.fields[name] = v
            c.add_layout(form)
            self.cards[group] = c
            grid.addWidget(c, gi // 2, gi % 2)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        if parent_layout is not None:
            parent_layout.addLayout(grid)

    def _copy_serial(self):
        val = self._serial
        if not val:
            return
        QApplication.clipboard().setText(val)
        self.main.banner.show_msg(f"已复制序列号：{val}", "ok", 2600)

    def refresh(self):
        if not self.require_device():
            return

        def job():
            adb = self.adb
            # 一次性读取全部系统属性，避免逐个 getprop（18 项信息只需 1 次 adb 调用）
            props = adb.getprop_all()
            data = {}
            for name, keys in INFO_FIELDS:
                vals = [props.get(p, "") for p in keys]
                vals = [v for v in vals if v]
                data[name] = " / ".join(vals) if vals else "—"
            data["芯片参数"] = self._chip_info(adb, props)
            data["屏幕分辨率"] = self._parse_wm(adb.shell("wm size"))
            data["内存"] = self._parse_meminfo(adb.shell("cat /proc/meminfo"))
            data["存储"] = self._parse_df(adb.shell("df /data"))
            data["电池"] = self._parse_battery(adb.shell("dumpsys battery"))
            data["网络"] = self._parse_ip(adb.shell("ip -4 addr show"))
            data["运行时间"] = self._fmt_uptime(adb.shell("cat /proc/uptime"))
            data["系统负载"] = self._fmt_load(adb.shell("cat /proc/loadavg"))

            probe = DeviceProbe(adb, props)
            try:
                kind, why = probe.detect_type()
                data["设备类型"] = f"{kind}　（{why}）"
            except Exception as exc:
                log_warn("pages.info", exc)
                data["设备类型"] = f"检测失败：{exc}"
            try:
                verdict, evidence = probe.detect_root()
                # Root 状态只留结论，判定依据放 tooltip，避免卡片被撑高
                data["Root 状态"] = verdict
                self._root_tip = evidence
            except Exception as exc:
                log_warn("pages.info", exc)
                data["Root 状态"] = "未知"
                self._root_tip = f"检测失败：{exc}"
            return data, props

        def done(res):
            data, props = res
            self._last_props = props
            self._device_name = device_name_from_props(props, self.main.serial)
            self._serial = props.get("ro.serialno") or self.main.serial or ""
            for k, v in data.items():
                if k in self.fields:
                    self.fields[k].setText(v)
            # 头卡：型号 + 制造商 · Android · 序列号 + 在线态
            model = props.get("ro.product.model", "") or self._device_name or self.main.serial
            maker = (props.get("ro.product.manufacturer", "")
                     or props.get("ro.product.brand", ""))
            andr = props.get("ro.build.version.release", "")
            sub = " · ".join(x for x in (
                maker, f"Android {andr}" if andr else "", self._serial) if x)
            self.head_name.setText(model or "未连接设备")
            self.head_sub.setText(sub or "—")
            self.head_state.set_state("已连接", "ok")
            self.btn_copy_sn.setEnabled(bool(self._serial))
            if "Root 状态" in self.fields and getattr(self, "_root_tip", ""):
                self.fields["Root 状态"].setToolTip(f"判定依据：{self._root_tip}")
            # Root 状态着色：未 root 绿色，未知灰色，已 root / 疑似 橙色
            # 用动态属性 tone + QSS 着色，深色模式由 build_style_sheet 统一覆盖
            if "Root 状态" in self.fields:
                verdict = data.get("Root 状态", "")
                if "未" in verdict:
                    tone = "ok"
                elif verdict == "未知":
                    tone = "muted"
                else:
                    tone = "warn"
                self._set_tone(self.fields["Root 状态"], tone)

        self.worker(job, on_done=done,
                    on_fail=lambda e: self.main.banner.show_msg(f"读取设备信息失败：{e}", "err"))

    @staticmethod
    def _set_tone(lbl, tone):
        lbl.setProperty("tone", tone)
        st = lbl.style()
        st.unpolish(lbl)
        st.polish(lbl)

    def _clear(self):
        """断开连接后复位头卡与全部字段，避免残留上一台设备的数据。"""
        self._last_props = {}
        self._serial = ""
        for v in self.fields.values():
            v.setText("—")
            self._set_tone(v, "")
            v.setToolTip("")
        self.head_name.setText("未连接设备")
        self.head_sub.setText("在顶部输入 IP 连接，或到「局域网扫描」发现设备后点击连接。")
        self.head_state.set_state("未连接", "idle")
        self.btn_copy_sn.setEnabled(False)

    def _ordered_fields(self):
        """按 INFO_ORDER 固定顺序输出（复制/导出用），分组只是展示层。"""
        items = [(k, self.fields[k]) for k in INFO_ORDER if k in self.fields]
        items += [(k, v) for k, v in self.fields.items() if k not in INFO_ORDER]
        return items

    @staticmethod
    def _chip_info(adb, props):
        """芯片参数：厂商 + 型号 + 核心数 + 架构 + 最高主频。

        各厂商暴露的字段不统一，按「cpuinfo 的 Hardware 行 → ro.hardware →
        ro.boot.hardware」取厂商，按「ro.soc.model（Android 12+）→
        ro.board.platform → ro.product.board」取型号，再去重拼装，
        避免出现「maxim maxim」这种重复。
        """
        cpuinfo = ""
        try:
            cpuinfo = adb.shell("cat /proc/cpuinfo", timeout=15)
        except Exception as exc:
            log_warn("pages.info", exc)
            cpuinfo = ""
        hw_line = ""
        cores = ""
        if cpuinfo:
            for line in cpuinfo.splitlines():
                low = line.lower()
                if low.startswith("hardware") and ":" in line:
                    hw_line = line.split(":", 1)[-1].strip()
                elif line.strip().startswith("processor") and ":" in line:
                    cores = str(int(cores or 0) + 1)
        if not cores:
            cores = props.get("ro.config.multiprocessor", "")
        vendors = [hw_line, props.get("ro.hardware", ""),
                   props.get("ro.boot.hardware", "")]
        models = [props.get("ro.soc.model", ""), props.get("ro.board.platform", ""),
                  props.get("ro.product.board", ""), props.get("ro.hardware.chipname", "")]
        vendor = next((v for v in vendors if v), "")
        model = ""
        for m in models:
            if m and m.lower() != vendor.lower():
                model = m
                break
        if not vendor and not model:
            return "—"
        name = " ".join(x for x in (vendor, model) if x)
        arch = props.get("ro.product.cpu.abi", "")
        freq = ""
        try:
            khz = adb.shell(
                "cat /sys/devices/system/cpu/cpu0/cpufreq/cpuinfo_max_freq").strip()
            if khz.isdigit() and int(khz) > 0:
                freq = f"{int(khz) / 1000000:.2f}GHz"
        except Exception as exc:
            log_warn("pages.info", exc)
        parts = [name, (cores + " 核") if cores else "", arch, freq]
        return "　".join(x for x in parts if x) or "—"

    # ---- 解析器：全部在 Python 侧完成，避免依赖设备端 head/tail/awk ----
    @staticmethod
    def _parse_cpu_cores(adb, props=None):
        """核心数：优先取 ro.config.multiprocessor，回退统计 /proc/cpuinfo。"""
        prop = (props or {}).get("ro.config.multiprocessor", "")
        if not prop:
            prop = adb.getprop("ro.config.multiprocessor")
        if prop and prop.isdigit():
            return f"{prop} 核"
        out = adb.shell("cat /proc/cpuinfo")
        n = 0
        for line in out.splitlines():
            s = line.strip()
            if s.startswith("processor") and ":" in s:
                if s.split(":", 1)[0].strip() == "processor":
                    n += 1
        return f"{n} 核" if n else "—"
    @staticmethod
    def _fmt_uptime(text):
        """把 /proc/uptime 的秒数换成「已开机 3 天 04:44:09」这类人话。"""
        try:
            sec = float((text or "").split()[0])
        except Exception as exc:
            log_warn("pages.info", exc)
            return (text or "").strip()[:80] or "—"
        d, rem = divmod(int(sec), 86400)
        h, rem = divmod(rem, 3600)
        m, s = divmod(rem, 60)
        day = f"{d} 天 " if d else ""
        return f"已开机 {day}{h:02d}:{m:02d}:{s:02d}"

    @staticmethod
    def _fmt_load(text):
        """负载要写清三个数字分别是什么，否则只看到一串小数。"""
        parts = (text or "").split()
        if len(parts) >= 3:
            return (f"1 分钟 {parts[0]}　5 分钟 {parts[1]}　15 分钟 {parts[2]}"
                    "　（数值越小越空闲）")
        return (text or "").strip()[:80] or "—"

    @staticmethod
    def _parse_wm(text):
        """分辨率：区分物理分辨率与当前覆盖值，避免只看到一行英文。"""
        physical, override = "", ""
        for line in (text or "").splitlines():
            low = line.lower()
            if "physical size" in low:
                physical = line.split(":", 1)[-1].strip()
            elif "override size" in low:
                override = line.split(":", 1)[-1].strip()
        physical = physical.replace("x", "×")
        override = override.replace("x", "×")
        if physical and override:
            return f"物理 {physical}　当前 {override}"
        if physical:
            return f"物理 {physical}"
        return (text or "").strip()[:80] or "—"

    @staticmethod
    def _parse_meminfo(text):
        vals = {}
        for line in text.splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                parts = v.strip().split()
                if parts and parts[0].isdigit():
                    vals[k.strip()] = int(parts[0])
        total = vals.get("MemTotal", 0)
        avail = vals.get("MemAvailable", vals.get("MemFree", 0))
        if not total:
            return text.strip()[:120] or "—"
        used = max(0, total - avail)
        return (f"总计 {total / 1048576:.2f} GB　已用 {used / 1048576:.2f} GB"
                f"　可用 {avail / 1048576:.2f} GB　占用 {used / total * 100:.1f}%")

    @staticmethod
    def _size_bytes(tok):
        """把 df 的三种写法统一成字节：块数(1K)、10.0G、512M。"""
        tok = (tok or "").strip()
        units = {"K": 1024, "M": 1024 ** 2, "G": 1024 ** 3, "T": 1024 ** 4}
        if tok and tok[-1].upper() in units:
            try:
                return float(tok[:-1]) * units[tok[-1].upper()]
            except ValueError:
                return None
        if tok.isdigit():
            return int(tok) * 1024          # Android 的 df 默认 1K 块
        return None

    @classmethod
    def _parse_df(cls, text):
        """/data 分区用量：块数或 10.0G 这种写法都换算成统一单位，并补占用百分比。"""
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        for line in lines[1:]:
            parts = line.split()
            if len(parts) >= 4 and parts[0].startswith("/"):
                total = cls._size_bytes(parts[1])
                used = cls._size_bytes(parts[2])
                avail = cls._size_bytes(parts[3])
                if total and used is not None and avail is not None:
                    pct = used / total * 100 if total else 0
                    return (f"总计 {human_size(int(total))}　已用 {human_size(int(used))}"
                            f"　可用 {human_size(int(avail))}　占用 {pct:.1f}%")
        return text.strip().replace("\n", "　")[:120] or "—"

    @staticmethod
    def _parse_battery(text):
        kv = {}
        for line in text.splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                kv[k.strip()] = v.strip()
        if not kv:
            return text.strip()[:120] or "—"
        # 电视 / 机顶盒没有电池：dumpsys 仍会报 level: 100，但 present: false、
        # 电压与温度均为 0——继续显示「电量 100% 温度 0.0℃」会误导用户
        if kv.get("present", "true").lower() == "false" or (
                kv.get("voltage") in ("0", "0.0")
                and kv.get("temperature") in ("0", "0.0")):
            return "未检测到电池（电视 / 机顶盒由电源适配器供电）"
        status_map = {"1": "未充电", "2": "充电中", "3": "充满",
                      "4": "无线充电", "5": "满充", "6": "未充电"}
        health_map = {"1": "健康", "2": "过热", "3": "过冷",
                      "4": "过压", "5": "欠压", "6": "未知"}
        level = kv.get("level", "?")
        temp = kv.get("temperature", "?")
        volt = kv.get("voltage", "?")
        temp_txt = f"{int(temp) / 10:.1f}℃" if temp.isdigit() else temp
        volt_txt = f"{int(volt) / 1000:.2f}V" if volt.isdigit() else volt
        st = kv.get("status", "?")
        hp = kv.get("health", "?")
        return (f"电量 {level}%　状态 {status_map.get(st, st)}"
                f"　温度 {temp_txt}　电压 {volt_txt}　健康 {health_map.get(hp, hp)}")

    @staticmethod
    def _parse_ip(text):
        addrs = []
        for line in text.splitlines():
            line = line.strip()
            if line.startswith("inet "):
                ip = line.split()[1]
                if not ip.startswith("127."):
                    addrs.append(ip)
        if addrs:
            return "IP　" + "　".join(addrs)
        return text.strip().replace("\n", "　")[:120] or "—"

    def copy_all(self):
        text = "\n".join(f"{k}：{v.text()}" for k, v in self._ordered_fields())
        QApplication.clipboard().setText(text)
        self.main.banner.show_msg("设备信息已复制到剪贴板", "ok", 4000)

    def _export_stem(self):
        name = self._device_name or sanitize_filename(self.main.serial or "device")
        return f"{name}_信息_{datetime.datetime.now():%Y%m%d_%H%M%S}"

    def export_txt(self):
        """导出本页设备信息（纯文本），与 JSON 只是格式差异。"""
        if not self.require_device():
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "导出设备信息 TXT", str(app_dir() / f"{self._export_stem()}.txt"),
            "文本文件 (*.txt)")
        if not path:
            return
        lines = [
            f"{APP_NAME} v{APP_VERSION} 设备信息",
            f"导出时间：{datetime.datetime.now():%Y-%m-%d %H:%M:%S}",
            f"设备序列号：{self.main.serial}",
            "",
        ]
        lines += [f"{k}：{v.text()}" for k, v in self._ordered_fields()]
        Path(path).write_text("\n".join(lines), encoding="utf-8")
        self.main.banner.show_msg(f"设备信息已导出：{path}", "ok", 5000)

    def export_json(self):
        """结构化 JSON：便于归档、比对与后续脚本处理。"""
        if not self.require_device():
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "导出设备信息 JSON", str(app_dir() / f"{self._export_stem()}.json"),
            "JSON 文件 (*.json)")
        if not path:
            return
        payload = {
            "app": APP_NAME,
            "version": APP_VERSION,
            "exported_at": datetime.datetime.now().isoformat(timespec="seconds"),
            "serial": self.main.serial,
            "device_name": self._device_name,
            "fields": {k: v.text() for k, v in self._ordered_fields()},
            "raw_props": self._last_props or {},
        }
        try:
            Path(path).write_text(
                json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
            self.main.banner.show_msg(f"JSON 已导出：{path}", "ok", 5000)
        except Exception as exc:
            log_warn("pages.info", exc)
            self.main.banner.show_msg(f"JSON 导出失败：{exc}", "err", 6000)
