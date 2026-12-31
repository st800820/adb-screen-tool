# -*- coding: utf-8 -*-
"""root 探测、eMMC 健康与分区表。"""

from tool_log import log_warn
import re


# ---------------- eMMC 健康 / 分区扫描（需 root） ----------------

_EMMC_BASE = "/sys/class/mmc_host"


def _is_root(adb, serial):
    """root 判定：adb shell 本身 uid=0，或 su 可拿到 uid=0。

    兼容两种 su 语法：
    - 标准 su（SuperSU / Magisk / 多数 ROM）：`su -c id`
    - 旧版 toolbox su（Android 6 电视盒子实测）：`su 0 id`（uid 参数在前，
      `su -c id` 会报 `invalid uid/gid '-c'`）
    返回值第二个元素为执行模式：shell / su / su0。
    """
    try:
        if "uid=0" in adb.shell_on(serial, "id", timeout=10):
            return True, "shell"
        out = adb.shell_on(serial, "su -c id", timeout=15)
        if "uid=0" in out:
            return True, "su"
        out = adb.shell_on(serial, "su 0 id", timeout=15)
        if "uid=0" in out:
            return True, "su0"
    except Exception as exc:
        log_warn("core.emmc", exc)
    return False, ""


def _root_cmd(mode, cmd):
    """把一条 shell 命令包装成 root 执行形式（mode 为 _is_root 的第二个值）。"""
    if mode == "su":
        return f"su -c '{cmd}'"
    if mode == "su0":
        return f"su 0 sh -c '{cmd}'"
    return cmd


def _root_sh(adb, serial, mode, cmd, timeout=60):
    """以 root 身份执行命令（mode 为 _is_root 返回的第二个值）。"""
    return adb.shell_on(serial, _root_cmd(mode, cmd), timeout=timeout)


def read_emmc_health(adb, serial):
    """读取 eMMC 健康信息，返回 (info_dict, 错误说明)。

    兼容三种节点布局：
    - /sys/class/mmc_host/mmcX/mmcX:YYYY/（标准布局）
    - /sys/block/mmcblkN/device/（部分老内核导出的快捷路径，Android 6 实测）
    - 寿命节点 life_time（成对）或 lifetime_a / lifetime_b（分离）
    注意：Android 6 toolbox 的 `ls <符号链接>` 只回显链接本身，必须带尾斜杠。
    """
    rooted, mode = _is_root(adb, serial)
    if not rooted:
        return None, "设备未 root：eMMC 健康节点需要 root 权限读取。"

    def rd(path):
        out = _root_sh(adb, serial, mode, f"cat {path}").strip()
        if "No such file" in out or "Permission denied" in out:
            return ""
        return out.splitlines()[-1].strip() if out else ""

    # ① 找到一个包含 cid 的设备目录
    bases = []
    out = _root_sh(adb, serial, mode, f"ls {_EMMC_BASE}/")
    for host in (x.strip() for x in out.split() if x.strip().startswith("mmc")):
        sub = _root_sh(adb, serial, mode, f"ls {_EMMC_BASE}/{host}/")
        for d in sub.split():
            d = d.strip()
            if re.match(r"^%s:[0-9a-fA-F]{4}$" % re.escape(host), d):
                bases.append(f"{_EMMC_BASE}/{host}/{d}")
    # ② /sys/block/mmcblk*/device 快捷路径兜底
    blkout = _root_sh(adb, serial, mode, "ls /sys/block/")
    for blk in blkout.split():
        blk = blk.strip()
        if re.match(r"^mmcblk[0-9]+$", blk):
            bases.append(f"/sys/block/{blk}/device")

    for base in bases:
        cid = rd(f"{base}/cid")
        if not cid:
            continue
        info = {
            "cid": cid,
            "manid": rd(f"{base}/manfid") or f"0x{cid[0:2]}",
            "oemid": rd(f"{base}/oemid") or cid[2:4],
            "name": rd(f"{base}/name") or cid[4:14].lstrip("0").strip() or "未知",
            "date": rd(f"{base}/date") or "",
            "fwrev": rd(f"{base}/fwrev") or rd(f"{base}/fwrev") or "",
            "pre_eol": rd(f"{base}/pre_eol_info"),
            "life_a": "",
            "life_b": "",
            "size_sectors": "",
        }
        # 寿命：life_time 成对（"0xA 0xB"）或 lifetime_a/b 分离
        pair = rd(f"{base}/life_time")
        if pair:
            info["life_a"] = pair.split()[0] if pair.split() else ""
            info["life_b"] = pair.split()[1] if len(pair.split()) > 1 else ""
        if not info["life_a"]:
            info["life_a"] = rd(f"{base}/lifetime_a")
        if not info["life_b"]:
            info["life_b"] = rd(f"{base}/lifetime_b")
        blk_dir = base.replace("/device", "") if "/device" in base else base
        size = (rd(f"{blk_dir}/size") or rd(f"{blk_dir}/block/mmcblk0/size")
                or rd("/sys/block/mmcblk0/size"))
        if size.isdigit():
            info["size_sectors"] = size
            info["capacity_gb"] = int(size) * 512 / (1024 ** 3)
        # 健康结论
        verdict = []
        try:
            eol = int(info["pre_eol"], 16) if info["pre_eol"] else None
        except ValueError:
            eol = None
        if eol == 1:
            verdict.append("寿命状态：正常")
        elif eol == 2:
            verdict.append("寿命状态：⚠ 预留块即将耗尽，建议备份")
        elif eol == 3:
            verdict.append("寿命状态：‼ 预留块临界，尽快更换存储")
        elif eol is not None:
            verdict.append(f"寿命状态：未知（pre_eol={info['pre_eol']}）")
        else:
            verdict.append("寿命状态：设备未提供磨损节点（旧主控/非 eMMC）")
        try:
            a = int(info["life_a"], 16) if info["life_a"] else None
            b = int(info["life_b"], 16) if info["life_b"] else None
            if a is not None or b is not None:
                pct = max(v for v in (a, b) if v is not None) * 10
                verdict.append(f"已用寿命约 {pct}%")
        except ValueError:
            pass
        info["verdict"] = "；".join(verdict)
        return info, ""
    return None, "未找到可读取的 eMMC 设备节点（设备可能使用 UFS 存储，暂不支持）。"


def list_partitions(adb, serial):
    """扫描 by-name 分区表，返回 [(分区名, 设备路径, 大小MB)]。"""
    rooted, mode = _is_root(adb, serial)
    if not rooted:
        raise RuntimeError("设备未 root：分区表与 dd 备份需要 root 权限。")
    out = _root_sh(adb, serial, mode, "ls -l /dev/block/by-name")
    if "No such file" in out or not out.strip():
        out = _root_sh(adb, serial, mode,
                       "ls -l /dev/block/platform/*/by-name")
    mapping = {}   # name -> device
    for line in out.splitlines():
        m = re.match(r".*?([\w.\-]+)\s*->\s*/dev/block/([\w./]+)\s*$", line)
        if not m:
            m2 = re.match(r"lrwxrwxrwx\s+\S+\s+\S+\s+\S+\s+\S+\s+"
                          r"([\w.\-]+)\s*->\s*/dev/block/([\w./]+)", line)
            m = m2 if m2 else m
        if m:
            mapping[m.group(1)] = f"/dev/block/{m.group(2)}"
    if not mapping:
        # 兜底：逐行宽松解析 "xxx -> /dev/block/yyy"
        for line in out.splitlines():
            m = re.search(r"([\w.\-]+)\s*->\s*(/dev/block/[\w./]+)", line)
            if m:
                mapping[m.group(1)] = m.group(2)
    # 大小：/proc/partitions（blocks 为 KB）
    sizes = {}
    pout = adb.shell_on(serial, "cat /proc/partitions", timeout=15)
    for line in pout.splitlines():
        p = line.split()
        if len(p) == 4 and p[3].startswith("mmcblk"):
            try:
                sizes[p[3]] = int(p[2])
            except ValueError:
                pass
    rows = []
    for name in sorted(mapping):
        dev = mapping[name]
        kb = sizes.get(dev.rsplit("/", 1)[-1], 0)
        rows.append((name, dev, kb // 1024))
    return rows
