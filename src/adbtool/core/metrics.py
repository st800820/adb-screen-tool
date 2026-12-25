# -*- coding: utf-8 -*-
"""设备实时指标采样（CPU/内存/温度/网络）与 CPU 差分器。"""

import time


# ---------------------------------------------------------------- 性能监控页

class CpuSampler:
    """基于 /proc/stat 差分计算 CPU 占用（兼容性最好，不依赖 top 的输出格式）。

    部分 Android 4.x 设备没有 top 的 -b/-o 选项，或没有 head/tail 管道，
    故以 /proc/stat 为准，top 仅作兜底。
    """

    def __init__(self):
        self.prev = None

    def sample(self, adb):
        out = adb.shell("cat /proc/stat", timeout=15)
        first = out.splitlines()[0].strip() if out else ""
        if first.startswith("cpu "):
            vals = []
            for tok in first.split()[1:]:
                try:
                    vals.append(int(tok))
                except ValueError:
                    break
            if len(vals) >= 4:
                total = sum(vals)
                idle = vals[3] + (vals[4] if len(vals) > 4 else 0)
                cur = (total, idle)
                if self.prev is None:
                    self.prev = cur
                    return None
                ptotal, pidle = self.prev
                self.prev = cur
                dt = total - ptotal
                if dt <= 0:
                    return 0.0
                return max(0.0, min(100.0, (1 - (idle - pidle) / dt) * 100))
        return self._from_top(adb)

    @staticmethod
    def _from_top(adb):
        """兜底：解析 top 输出中的 'User 37%, System 3%' 汇总行。"""
        out = adb.shell("top -n 1", timeout=20)
        for line in out.splitlines():
            line = line.strip()
            if line.startswith("User ") and "%" in line:
                vals = []
                for part in line.split(","):
                    part = part.strip()
                    if part.endswith("%"):
                        try:
                            vals.append(float(part[:-1].strip()))
                        except ValueError:
                            pass
                if vals:
                    return max(0.0, min(100.0, sum(vals)))
        return None


# ---------------------------------------------------------------- 采样助手 + 悬浮窗 + 触控镜像 + 多设备并行

def _stat_total(line):
    parts = line.split()
    return (int(parts[1]) + int(parts[2]) + int(parts[3]) + int(parts[4])
            + int(parts[5]) + int(parts[6]) + int(parts[7]) + int(parts[8]))


def _dev_cpu_percent2(adb, serial, prev):
    """标准 CPU 差分：prev = (total, idle)，返回 (percent, new_prev)。"""
    out = adb.shell_on(serial, "cat /proc/stat", timeout=15)
    total = idle = None
    for ln in out.splitlines():
        if ln.startswith("cpu "):
            p = ln.split()
            vals = [int(x) for x in p[1:9] if x.isdigit()]
            if len(vals) >= 5:
                total = sum(vals)
                idle = vals[3] + (vals[4] if len(vals) > 4 else 0)
            break
    if total is None:
        return None, prev
    if prev and total > prev[0]:
        dt, di = total - prev[0], idle - prev[1]
        if dt > 0:
            return max(0.0, min(100.0, (1 - di / dt) * 100)), (total, idle)
    return None, (total, idle)


def _dev_mem_percent(adb, serial):
    out = adb.shell_on(serial, "cat /proc/meminfo", timeout=15)
    vals = {}
    for line in out.splitlines():
        if ":" in line:
            k = line.split(":")[0].strip()
            v = line.split(":")[1].strip().split(" ")[0]
            if v.isdigit():
                vals[k] = int(v)
    total = vals.get("MemTotal", 0)
    avail = vals.get("MemAvailable", vals.get("MemFree", 0))
    return (total - avail) / total * 100 if total else None


def _dev_temp(adb, serial):
    out = adb.shell_on(serial, "dumpsys battery", timeout=15)
    for line in out.splitlines():
        if "temperature:" in line:
            v = line.split(":")[1].strip()
            if v.replace(".", "").isdigit():
                t = float(v) / 10.0
                return t if t > 0 else None
    return None


def _dev_net_totals(adb, serial):
    """返回 (rx_bytes, tx_bytes) 全网卡合计（lo 除外）。"""
    out = adb.shell_on(serial, "cat /proc/net/dev", timeout=15)
    rx = tx = 0
    for line in out.splitlines():
        if ":" not in line:
            continue
        name, data = line.split(":", 1)
        if name.strip() == "lo":
            continue
        cols = data.split()
        if len(cols) >= 9 and cols[8].isdigit():
            rx += int(cols[0])
            tx += int(cols[8])
    return rx, tx


def sample_device_metrics(adb, serial, state):
    """采样一台设备：返回 dict(cpu, mem, temp, rx, tx)。

    state 为该设备的跨采样状态（CPU prev / net prev），由调用方持有。
    """
    cpu, state["cpu_prev"] = _dev_cpu_percent2(adb, serial, state.get("cpu_prev"))
    mem = _dev_mem_percent(adb, serial)
    temp = _dev_temp(adb, serial)
    rx_t, tx_t = _dev_net_totals(adb, serial)
    rx = tx = None
    prev = state.get("net_prev")
    now = time.time()
    if prev:
        ptime, prx, ptx = prev
        dt = max(now - ptime, 0.001)
        rx = max((rx_t - prx) / dt / 1024, 0)
        tx = max((tx_t - ptx) / dt / 1024, 0)
    state["net_prev"] = (now, rx_t, tx_t)
    return {"cpu": cpu, "mem": mem, "temp": temp, "rx": rx, "tx": tx}
