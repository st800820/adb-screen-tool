# -*- coding: utf-8 -*-
"""设备探测：类型判定（电视/盒子/手机/平板）、属性与特征采集。"""

from tool_log import log_warn



# ---------------------------------------------------------------- 设备探测

# su 二进制常见安装位置（部分设备无 which 命令，故逐路径用 ls 探测）
SU_PATHS = (
    "/system/xbin/su",
    "/system/bin/su",
    "/sbin/su",
    "/su/bin/su",
    "/system/sbin/su",
    "/vendor/bin/su",
    "/data/local/xbin/su",
    "/data/local/bin/su",
    "/system/app/Superuser.apk",
    "/system/app/SuperSU",
    "/system/priv-app/Superuser.apk",
    "/sbin/.magisk",
    "/debug_ramdisk/.magisk",
)

# root 管理器包名（已安装 Magisk/SuperSU 往往是已 root 的强信号）
ROOT_PKGS = (
    "com.topjohnwu.magisk",
    "eu.chainfire.supersu",
    "com.noshufou.android.su",
    "com.koushikdutta.superuser",
    "com.thirdparty.superuser",
    "com.zhpk.superuser",
)

# 硬件类型判定用的 getprop 键
TYPE_PROPS = {
    "characteristics": "ro.build.characteristics",
    "category": "ro.product.category",
    "model": "ro.product.model",
    "device": "ro.product.device",
    "manufacturer": "ro.product.manufacturer",
    "brand": "ro.product.brand",
    "platform": "ro.board.platform",
    "boot_hw": "ro.boot.hardware",
    "hardware": "ro.hardware",
    "product_name": "ro.product.name",
    "build_type": "ro.build.type",
    "sdk": "ro.build.version.sdk",
}

# TV Box 常见 SoC / 平台代号（信号强于 characteristics 的 "tablet"）
BOX_SOCS = (
    "amlogic", "bigfish", "meson", "mstar", "hi3798", "hi3516", "hisilicon",
    "7260", "7265", "sun8i", "sun50", "allwinner", "rockchip", "tegra3",
    "mt5891", "mt5652", "s905", "s905x", "s912", "ms8626", "t962", "v963",
    "rtd1295", "brcm", "cavium",
)

# TV Box 常见型号/品牌字样
BOX_MODEL_HINTS = (
    "mibox", "m1508", "m1518", "h96", "q96", "x96", "tx3", "tx6", "tx9",
    "tx12", "t95", "t96", "tv box", "tvbox", "iptv", "zido", "km100",
    "gm300", "octopus", "vontar", "rk3318", "a95x", "x96 mini",
)


class DeviceProbe:
    """设备属性探测：root 状态、硬件类型、存储占用。

    所有解析都在 Python 侧完成，设备端只执行无管道的简单命令，
    以兼容 Android 4.4 等缺少 head/tail/awk 的旧设备。
    """

    def __init__(self, adb, props=None):
        self.adb = adb
        # 可选的属性快照：传入 getprop_all() 的结果可把多次 getprop 降为 1 次调用
        self._props = props

    def _getprop(self, name: str) -> str:
        if self._props is not None:
            return self._props.get(name, "")
        return self.adb.getprop(name)

    # ---------- root 检测 ----------
    def detect_root(self) -> tuple:
        """返回 (结论, 依据说明)。结论取值：已 root / 疑似 root / 未 root。"""
        adb = self.adb
        evidence = []

        # 1) su 二进制是否存在（一次 ls 探测全部路径，存在的路径原样打印在 stdout）
        out, err = adb.shell_raw("ls " + " ".join(SU_PATHS), timeout=20)
        lines = {ln.strip() for ln in (out + "\n" + err).splitlines()}
        found_su = [p for p in SU_PATHS if p in lines]
        if found_su:
            evidence.append("发现 su/root 组件：" + "、".join(found_su[:4]))

        # 2) 已安装 root 管理器（一次列出全部包，本地匹配）
        pkgs_out = adb.shell("pm list packages", timeout=25) or ""
        for pkg in ROOT_PKGS:
            if f"package:{pkg}" in pkgs_out:
                evidence.append(f"已安装 root 管理器：{pkg}")
                break

        # 3) 系统属性特征
        tags = self._getprop("ro.build.tags")
        if tags and tags not in ("release-keys",):
            evidence.append(f"ro.build.tags = {tags}（非官方签名）")
        debuggable = self._getprop("ro.debuggable")
        if debuggable == "1":
            evidence.append("ro.debuggable = 1（userdebug/eng 版本）")
        build_type = self._getprop("ro.build.type")
        if build_type in ("userdebug", "eng"):
            evidence.append(f"ro.build.type = {build_type}")

        # 4) 当前 shell 是否已是 root
        id_out = adb.shell("id", timeout=10)
        if "uid=0(" in (id_out or ""):
            evidence.append("当前 shell 已是 uid=0（root）")
            return "已 root", "；".join(evidence)

        # 5) su 是否真的能提权（存在 su 文件 ≠ 可用；兼容 su -c / su 0 两种语法）
        if found_su:
            for su_cmd in ("su -c id", "su 0 id"):
                try:
                    su_out = adb.shell(su_cmd, timeout=8) or ""
                except Exception as exc:
                    log_warn("core.probe", exc)
                    su_out = ""
                if "uid=0" in su_out:
                    evidence.append(f"su 可提权（{su_cmd} → uid=0）")
                    return "已 root", "；".join(evidence)

        if found_su or any("root 管理器" in e for e in evidence):
            return "疑似 root", "；".join(evidence) if evidence else "检测到 root 相关组件"
        if evidence:
            return "疑似 root", "；".join(evidence)
        return "未 root", "未发现 su 二进制、root 管理器或非官方签名特征"

    # ---------- 硬件类型推断 ----------
    def detect_type(self) -> tuple:
        """根据系统属性推断硬件类型，返回 (类型, 判定依据)。

        判定优先级（信号强度递减）：
            Android TV 官方特征 → TV Box 芯片平台 → 官方类别 → 电话/触摸屏 → 屏幕尺寸
        注意：不少 TV Box 的 ro.build.characteristics 被写成 "tablet"，
        因此芯片平台信号必须优先于 characteristics，否则会把机顶盒误判成平板。
        """
        adb = self.adb
        p = {k: self._getprop(v) for k, v in TYPE_PROPS.items()}
        chars = (p.get("characteristics") or "").lower()
        category = (p.get("category") or "").lower()
        model = (p.get("model") or "")
        name = (p.get("product_name") or "").lower()
        reason = []

        # 特征位判定（Android 官方定义，最可靠）
        if "tv" in chars.split() or category == "tv" or "television" in category:
            return "电视 / 机顶盒", f"ro.build.characteristics={chars or '空'}，ro.product.category={category or '空'}"
        if "automotive" in chars.split() or category == "automotive":
            return "车载设备", "characteristics 含 automotive"
        if "watch" in chars.split() or category == "watch":
            return "智能手表", "characteristics 含 watch"

        feats = adb.shell("pm list features", timeout=20)
        if not feats or "feature:" not in feats:
            return "未知（设备信息读取失败）", "pm list features 无返回，可能已掉线"
        has_telephony = "android.hardware.telephony" in feats
        has_tv = "android.hardware.television" in feats
        has_touch = "android.hardware.touchscreen" in feats
        if has_tv:
            return "电视 / 机顶盒", "pm list features 含 android.hardware.television"

        # TV Box 芯片平台：机顶盒最典型的信号，且强于 characteristics 的 "tablet"
        platform_txt = " / ".join(x for x in (p.get("platform"), p.get("boot_hw"),
                                              p.get("hardware")) if x)
        if any(k in platform_txt.lower() for k in BOX_SOCS):
            if not has_telephony:
                reason.append(f"芯片平台 {platform_txt} 属 TV Box 常用 SoC")
                reason.append("无电话功能模块")
                if model:
                    reason.append(f"型号 {model}")
                return "机顶盒 / 电视盒子", "；".join(reason)
            reason.append(f"芯片平台 {platform_txt} 属 TV Box 常用 SoC")

        # 官方类别
        if category == "tablet" or "tablet" in chars.split():
            return "平板", f"ro.product.category={category or '空'}，characteristics={chars or '空'}"

        # 型号字样（TV Box / MBOX / H96 等）
        if any(k in (model + " " + name).lower() for k in BOX_MODEL_HINTS):
            reason.append(f"型号 {model or name} 属于常见 TV Box 命名")

        # 屏幕尺寸与密度
        size_text = adb.shell("wm size", timeout=10)
        density_text = adb.shell("wm density", timeout=10)
        w, h = self._parse_size(size_text)
        dpi = self._parse_density(density_text)
        diag = ((w ** 2 + h ** 2) ** 0.5 / dpi) if w and h and dpi else 0
        if diag:
            reason.append(f"屏幕 {w}×{h} @{dpi}dpi（对角约 {diag:.1f} 英寸）")

        if has_telephony:
            if diag >= 7:
                return "平板（带通话）", f"具备电话功能且屏幕对角 {diag:.1f} 英寸"
            return "手机", "具备 android.hardware.telephony 电话功能"
        if has_touch and diag >= 7:
            return "平板", f"触摸屏设备，屏幕对角 {diag:.1f} 英寸"
        if has_touch:
            return "手机", "具备触摸屏，无电话功能模块"
        if reason:
            return "机顶盒 / 电视盒子", "；".join(reason)
        return "手机 / 平板（无法确定）", "；".join(reason) if reason else "属性不足以判定"

    @staticmethod
    def _parse_size(text):
        for line in (text or "").splitlines():
            if "size" in line and "x" in line:
                for part in line.split(":"):
                    part = part.strip()
                    if "x" in part and part.replace("x", "").replace(" ", "").isdigit():
                        dims = part.split()
                        if len(dims) == 2:
                            return int(dims[0]), int(dims[1])
                        if "x" in dims[0]:
                            a, b = dims[0].split("x")
                            if a.isdigit() and b.isdigit():
                                return int(a), int(b)
        return 0, 0

    @staticmethod
    def _parse_density(text):
        for line in (text or "").splitlines():
            if "density" in line and ":" in line:
                val = line.split(":")[1].strip()
                if val.isdigit():
                    return int(val)
        return 0

    # ---------- 存储统计 ----------
    def storage(self) -> tuple:
        """返回 (总量字节, 已用字节, 可用字节, 占比%)，取 /data 分区。

        df 输出在不同 Android 版本上格式差异很大：
            Android 6+： Filesystem 1K-blocks Used Available Use% Mounted on
            Android 4.x： Filesystem Size Used Free Blksize      （人类可读，如 2.0G）
        故两种格式都要支持。
        """
        out = self.adb.shell("df", timeout=20)
        total = used = avail = 0

        for line in (out or "").splitlines():
            parts = line.split()
            if len(parts) < 4:
                continue

            # --- 新格式：数值列 + 末列挂载点 ---
            if parts[-1].startswith("/"):
                nums = [p for p in parts[1:-1] if p.isdigit()]
                if len(nums) >= 3:
                    total, used, avail = (int(nums[0]) * 1024, int(nums[1]) * 1024,
                                          int(nums[2]) * 1024)
                    if parts[-1] in ("/data", "/storage/emulated/0", "/sdcard"):
                        break
                    total = used = avail = 0
                continue

            # --- 旧格式：首列挂载点 + 人类可读容量 ---
            if not parts[0].startswith("/"):
                continue
            sizes = [p for p in parts[1:4]]
            vals = []
            for s in sizes:
                v = self._parse_human_size(s)
                if v is None:
                    break
                vals.append(v)
            if len(vals) == 3 and parts[0] in ("/data", "/storage/emulated/0", "/sdcard"):
                total, used, avail = vals
                break

        if not total:
            out2 = self.adb.shell("df /data", timeout=20)
            for line in (out2 or "").splitlines():
                parts = line.split()
                if len(parts) < 4 or not parts[0].startswith("/"):
                    continue
                nums = [p for p in parts[1:-1] if p.isdigit()]
                if len(nums) >= 3:
                    total, used, avail = (int(nums[0]) * 1024, int(nums[1]) * 1024,
                                          int(nums[2]) * 1024)
                    break
                vals = [self._parse_human_size(p) for p in parts[1:4]]
                if all(v is not None for v in vals):
                    total, used, avail = vals
                    break

        pct = (used / total * 100) if total else 0.0
        return total, used, avail, pct

    @staticmethod
    def _parse_human_size(text):
        """解析 '2.0G' / '281.2M' / '496.2M' 这类容量字符串为字节。"""
        text = (text or "").strip()
        if not text:
            return None
        mult = {"K": 1024, "M": 1024 ** 2, "G": 1024 ** 3, "T": 1024 ** 4}
        unit = text[-1].upper()
        if unit in mult:
            try:
                return int(float(text[:-1]) * mult[unit])
            except ValueError:
                return None
        try:
            return int(text)
        except ValueError:
            return None
