# -*- coding: utf-8 -*-
"""应用管理纯函数：用途/卸载建议、dumpsys package 解析、权限归类。"""

import re


# ---------------------------------------------------------------- 应用分析规则

# 不可卸载：系统关键组件（命中即判定，关键词需足够精确以免误伤）
APP_FORBID = (
    (("launcher",), "系统桌面 / 应用入口"),
    (("inputmethod", "inputmethodservices", "keyboard", "latinime"), "系统输入法"),
    (("permissioncontroller", "packageinstaller", "certinstaller"), "权限控制 / 安装器"),
    (("systemui",), "系统界面框架"),
    (("dialer", "com.android.mms", "com.android.phone", "incall",
      "com.android.telecom"), "通话 / 短信 / 拨号服务"),
    (("bluetooth",), "系统蓝牙服务"),
    (("com.android.settings",), "系统设置"),
    (("providers.",), "系统内容提供程序"),
    (("autofill", "accessibility"), "系统辅助服务"),
)

# 厂商预装组件：卸载可能影响系统功能
APP_VENDOR = (
    "com.samsung", "com.huawei", "com.honor", "com.xiaomi", "com.miui",
    "com.coloros", "com.oppo", "com.vivo", "com.meizu", "com.realme",
    "com.oneplus", "com.hisense", "com.tcl", "com.zte", "com.lenovo",
    "com.lg", "com.motorola", "com.oplus", "com.smartisan", "com.meizu",
)

# 常见应用归类（具体在前，避免被宽泛前缀覆盖）
APP_KNOWN = (
    (("com.tencent.mm",), "微信（社交通讯）"),
    (("com.tencent.mobileqq",), "QQ（社交通讯）"),
    (("com.tencent",), "腾讯系应用（游戏 / 社交 / 影音）"),
    (("com.alibaba",), "阿里系应用（电商 / 办公）"),
    (("com.baidu",), "百度系应用（搜索 / 地图）"),
    (("com.netease",), "网易系应用（游戏 / 音乐）"),
    (("com.sina",), "新浪系应用（微博 / 体育）"),
    (("com.autonavi", "amap"), "高德地图（导航）"),
    (("com.xunlei",), "迅雷（下载）"),
    (("com.zhihu",), "知乎（内容社区）"),
    (("camera",), "相机应用"),
    (("gallery", "photos", "album"), "相册 / 图库"),
    (("music", "player"), "音乐 / 播放器"),
    (("browser", "chrome", "firefox", "webview"), "浏览器 / WebView"),
    (("com.google.android.gms", "com.google.android.gsf"), "Google 移动服务（GMS）"),
    (("com.google.android",), "Google 应用服务"),
    (("com.android.vending",), "Google Play 商店"),
    (("com.android.email", "com.android.exchange"), "系统邮件客户端"),
)

# 卸载建议档位 → (文案, 前景色, 背景色)
UNINSTALL_STYLE = {
    "forbid": ("不可卸载", "#B91C1C", "#FEE2E2"),
    "caution": ("谨慎卸载", "#B45309", "#FEF3C7"),
    "safe": ("可安全卸载", "#15803D", "#DCFCE7"),
}

# 卸载建议排序权重：数值越小越靠前（点表头升序即可把「可安全卸载」顶到最前）
UNINSTALL_SORT_KEY = {"safe": 0, "caution": 1, "forbid": 2}


def analyze_package(pkg: str, is_system: bool) -> tuple:
    """根据包名推断应用用途与卸载建议。

    返回 (用途说明, 卸载建议文案, 档位)；档位取 forbid / caution / safe。
    规则保守：命中不了的一律按「未知用途」处理，不臆断。
    """
    low = (pkg or "").lower()
    for keys, desc in APP_FORBID:
        if any(k in low for k in keys):
            return desc, *UNINSTALL_STYLE["forbid"][:1], "forbid"
    if low == "android":
        return "Android 核心框架", *UNINSTALL_STYLE["forbid"][:1], "forbid"
    for v in APP_VENDOR:
        if low.startswith(v):
            return "厂商预装组件", *UNINSTALL_STYLE["caution"][:1], "caution"
    for keys, desc in APP_KNOWN:
        if any(k in low for k in keys):
            level = "caution" if is_system else "safe"
            return desc, *UNINSTALL_STYLE[level][:1], level
    if is_system:
        return "系统预装应用（用途未标注）", *UNINSTALL_STYLE["caution"][:1], "caution"
    return "第三方应用（用途未标注）", *UNINSTALL_STYLE["safe"][:1], "safe"


# ---------------------------------------------------------------- 应用详情解析（v1.18.2）

# 常见权限的中文说明（未收录的权限原样显示权限名，不臆断）
PERM_LABELS = {
    "android.permission.INTERNET": "访问网络",
    "android.permission.ACCESS_NETWORK_STATE": "查看网络状态",
    "android.permission.ACCESS_WIFI_STATE": "查看 Wi-Fi 状态",
    "android.permission.CHANGE_WIFI_STATE": "修改 Wi-Fi 状态",
    "android.permission.CHANGE_WIFI_MULTICAST_STATE": "Wi-Fi 组播",
    "android.permission.WAKE_LOCK": "保持唤醒",
    "android.permission.VIBRATE": "振动",
    "android.permission.CAMERA": "使用相机",
    "android.permission.RECORD_AUDIO": "麦克风录音",
    "android.permission.READ_EXTERNAL_STORAGE": "读取外部存储",
    "android.permission.WRITE_EXTERNAL_STORAGE": "写入外部存储",
    "android.permission.MANAGE_EXTERNAL_STORAGE": "管理全部文件",
    "android.permission.READ_MEDIA_IMAGES": "读取图片",
    "android.permission.READ_MEDIA_VIDEO": "读取视频",
    "android.permission.READ_MEDIA_AUDIO": "读取音频",
    "android.permission.ACCESS_FINE_LOCATION": "精确定位",
    "android.permission.ACCESS_COARSE_LOCATION": "粗略定位",
    "android.permission.ACCESS_MEDIA_LOCATION": "读取照片位置信息",
    "android.permission.READ_PHONE_STATE": "读取电话状态",
    "android.permission.CALL_PHONE": "拨打电话",
    "android.permission.READ_CONTACTS": "读取联系人",
    "android.permission.WRITE_CONTACTS": "修改联系人",
    "android.permission.READ_SMS": "读取短信",
    "android.permission.SEND_SMS": "发送短信",
    "android.permission.RECEIVE_SMS": "接收短信",
    "android.permission.READ_CALL_LOG": "读取通话记录",
    "android.permission.RECEIVE_BOOT_COMPLETED": "开机自启",
    "android.permission.RECEIVE_USER_PRESENT": "解锁事件",
    "android.permission.FOREGROUND_SERVICE": "前台服务",
    "android.permission.FOREGROUND_SERVICE_DATA_SYNC": "前台数据同步服务",
    "android.permission.FOREGROUND_SERVICE_MEDIA_PLAYBACK": "前台媒体播放服务",
    "android.permission.POST_NOTIFICATIONS": "发送通知",
    "android.permission.SYSTEM_ALERT_WINDOW": "悬浮窗",
    "android.permission.REQUEST_INSTALL_PACKAGES": "安装应用",
    "android.permission.REQUEST_DELETE_PACKAGES": "卸载应用",
    "android.permission.KILL_BACKGROUND_PROCESSES": "结束后台进程",
    "android.permission.DISABLE_KEYGUARD": "禁用锁屏",
    "android.permission.READ_LOGS": "读取系统日志",
    "android.permission.BLUETOOTH": "蓝牙",
    "android.permission.BLUETOOTH_ADMIN": "蓝牙管理",
    "android.permission.BLUETOOTH_CONNECT": "蓝牙连接",
    "android.permission.BLUETOOTH_SCAN": "蓝牙扫描",
    "android.permission.NFC": "NFC",
    "android.permission.MODIFY_AUDIO_SETTINGS": "修改音频设置",
    "android.permission.SET_WALLPAPER": "设置壁纸",
    "android.permission.REORDER_TASKS": "任务排序",
    "android.permission.GET_TASKS": "读取任务列表",
    "android.permission.FLASHLIGHT": "闪光灯",
    "android.permission.EXPAND_STATUS_BAR": "展开状态栏",
    "android.permission.WRITE_SETTINGS": "修改系统设置",
    "android.permission.CHANGE_CONFIGURATION": "修改系统配置",
    "android.permission.ACCESS_LOCATION_EXTRA_COMMANDS": "附加定位命令",
    "android.permission.STATUS_BAR": "状态栏控制",
    "android.permission.LOCAL_MAC_ADDRESS": "读取本机 MAC",
    "android.permission.FORCE_STOP_PACKAGES": "强制停止其它应用",
}

# 权限授予方式显示名
PERM_KIND_TEXT = {"install": "安装时", "runtime": "运行时", "none": "未授予"}


def _parse_pkg_signatures(line: str) -> tuple:
    """解析 `signatures=PackageSignatures{...}` 行 → (签名列表, 签名方案版本)。

    新格式（Android 9+）：signatures=PackageSignatures{462ae44 version:2, signatures:[56b2e9bd], past signatures:[]}
    旧格式（Android 6~8）：signatures=PackageSignatures{2a3b4c5d [3082…完整证书 hex…]}
    """
    sigs, ver = [], ""
    m = re.search(r"version:(\d+)", line)
    if m:
        ver = m.group(1)
    m = re.search(r"signatures:\[([^\]]*)\]", line)
    if m:
        sigs = [x.strip() for x in m.group(1).split(",") if x.strip()]
    else:
        m = re.search(r"\[([0-9a-fA-F]{16,})\]", line)
        if m:
            sigs = [m.group(1)]
    return sigs, ver


def sig_display(sig: str) -> str:
    """签名显示：8 位摘要哈希原样显示；完整证书 hex 换算成 SHA-256 指纹前 16 位。"""
    import hashlib
    s = (sig or "").strip()
    if len(s) >= 64 and re.fullmatch(r"[0-9a-fA-F]+", s):
        try:
            digest = hashlib.sha256(bytes.fromhex(s)).hexdigest()
            return f"SHA-256 {digest[:16]}…"
        except ValueError:
            pass
    return s


def parse_package_dump(text: str, pkg: str = "") -> dict:
    """解析 `dumpsys package <pkg>` 输出（兼容 Android 6 ~ 14）。

    只读取 `Package [<pkg>]` 块内 4 空格缩进层的字段，不会误取 Shared users
    或其它包的权限；Android 14 把 firstInstallTime 移到了 `User 0:` 子块里，
    这里两处都兼容。解析不到的字段保持空值，调用方按「—」显示。
    """
    info = {
        "pkg": pkg, "found": False, "version_name": "", "version_code": "",
        "min_sdk": "", "target_sdk": "", "first_install": "", "last_update": "",
        "timestamp": "", "installer": "", "code_path": "", "data_dir": "",
        "abi": "", "signing_version": "", "signatures": [], "flags": [],
        "enabled": None, "requested": [], "install_perms": {},
        "runtime_perms": {}, "permissions": [],
    }
    lines = (text or "").splitlines()
    start = -1
    for i, ln in enumerate(lines):
        s = ln.strip()
        if s.startswith("Package ["):
            name = s[len("Package ["):].split("]", 1)[0]
            if not pkg or name == pkg:
                start = i
                break
    if start < 0:
        return info
    info["found"] = True
    section = ""          # requested / install / runtime
    in_user0 = False
    for raw in lines[start + 1:]:
        line = raw.rstrip()
        if not line.strip():
            continue
        if not line.startswith("    "):
            break         # 离开 Package 块（下一个包或顶级段落）
        s = line.strip()
        indent = len(line) - len(line.lstrip(" "))
        if indent == 4:
            section = ""
            in_user0 = False
            if s.startswith("versionCode="):
                m = re.search(r"versionCode=(\S+)", s)
                info["version_code"] = m.group(1) if m else ""
                m = re.search(r"minSdk=(\S+)", s)
                info["min_sdk"] = m.group(1) if m else ""
                m = re.search(r"targetSdk=(\S+)", s)
                info["target_sdk"] = m.group(1) if m else ""
            elif s.startswith("versionName="):
                info["version_name"] = s.split("=", 1)[1].strip()
            elif s.startswith("firstInstallTime="):
                info["first_install"] = s.split("=", 1)[1].strip()
            elif s.startswith("lastUpdateTime="):
                info["last_update"] = s.split("=", 1)[1].strip()
            elif s.startswith("timeStamp="):
                info["timestamp"] = s.split("=", 1)[1].strip()
            elif s.startswith("installerPackageName="):
                info["installer"] = s.split("=", 1)[1].strip()
            elif s.startswith("codePath="):
                info["code_path"] = s.split("=", 1)[1].strip()
            elif s.startswith("dataDir="):
                info["data_dir"] = s.split("=", 1)[1].strip()
            elif s.startswith("primaryCpuAbi="):
                info["abi"] = s.split("=", 1)[1].strip()
            elif s.startswith("apkSigningVersion="):
                info["signing_version"] = s.split("=", 1)[1].strip()
            elif s.startswith("signatures="):
                sigs, ver = _parse_pkg_signatures(s)
                info["signatures"] = sigs
                if not info["signing_version"] and ver:
                    info["signing_version"] = ver
            elif s.startswith("flags=["):
                inner = s[s.find("[") + 1:s.rfind("]")]
                info["flags"] = inner.split()
            elif s.startswith("pkgFlags=[") and not info["flags"]:
                inner = s[s.find("[") + 1:s.rfind("]")]
                info["flags"] = inner.split()
            elif s == "requested permissions:":
                section = "requested"
            elif s == "install permissions:":
                section = "install"
            elif s.startswith("User 0:"):
                in_user0 = True
                m = re.search(r"enabled=(\d+)", s)
                if m:
                    info["enabled"] = int(m.group(1))
        elif indent == 6:
            if section == "requested":
                # "android.permission.WRITE_EXTERNAL_STORAGE: restricted=true"
                name = s.split(":", 1)[0].strip()
                if name:
                    info["requested"].append(name)
            elif section == "install":
                if ":" in s:
                    k, v = s.split(":", 1)
                    info["install_perms"][k.strip()] = "granted=true" in v
            elif in_user0:
                if s.startswith("firstInstallTime=") and not info["first_install"]:
                    info["first_install"] = s.split("=", 1)[1].strip()
                elif s == "runtime permissions:":
                    section = "runtime"
        elif indent >= 8 and section == "runtime":
            if ":" in s:
                k, v = s.split(":", 1)
                info["runtime_perms"][k.strip()] = "granted=true" in v
    # 与系统共享 UID 的应用（如 launcher）自身 User 0 块不列运行时权限，
    # 而是列在 Shared users → SharedUser → User 0 → runtime permissions 下
    for k, v in _shared_user_runtime_perms(lines, pkg or info["pkg"]).items():
        info["runtime_perms"].setdefault(k, v)
    info["permissions"] = summarize_package_permissions(info)
    return info


def _shared_user_runtime_perms(lines, pkg: str) -> dict:
    """从 `Shared users:` 段取共享 UID 应用的 User 0 运行时权限。"""
    out = {}
    if not pkg:
        return out
    in_shared = hit = in_user0 = in_rt = False
    for raw in lines:
        line = raw.rstrip()
        s = line.strip()
        if not s:
            continue
        if not line.startswith(" "):
            in_shared = (s == "Shared users:")
            hit = in_user0 = in_rt = False
            continue
        if not in_shared:
            continue
        if line.startswith("  SharedUser ["):
            hit = in_user0 = in_rt = False
        elif line.startswith("    User "):
            in_user0 = s.startswith("User 0:")
            in_rt = False
        elif "PackageSetting{" in s and f" {pkg}/" in s:
            hit = True
        elif hit and in_user0 and s == "runtime permissions:":
            in_rt = True
        elif in_rt:
            indent = len(line) - len(line.lstrip(" "))
            if indent >= 8 and ":" in s:
                k, v = s.split(":", 1)
                out[k.strip()] = "granted=true" in v
            else:
                in_rt = False
    return out


def summarize_package_permissions(info: dict) -> list:
    """合并 requested / install / runtime 三个来源 → 权限清单行。

    每行 {"name", "label", "kind", "kind_text", "granted"}；
    granted：True 已授予 / False 明确拒绝 / None 仅申请、未出现在授予表中。
    """
    rows, seen = [], set()

    def add(name, kind, granted):
        if not name or name in seen:
            return
        seen.add(name)
        rows.append({
            "name": name,
            "label": PERM_LABELS.get(name, ""),
            "kind": kind,
            "kind_text": PERM_KIND_TEXT[kind],
            "granted": granted,
        })

    for p in info.get("requested", []):
        if p in info.get("install_perms", {}):
            add(p, "install", info["install_perms"][p])
        elif p in info.get("runtime_perms", {}):
            add(p, "runtime", info["runtime_perms"][p])
        else:
            add(p, "none", None)
    for p, g in info.get("install_perms", {}).items():
        add(p, "install", g)
    for p, g in info.get("runtime_perms", {}).items():
        add(p, "runtime", g)
    return rows


def package_summary_rows(info: dict, pkg: str = "") -> list:
    """把 parse_package_dump 结果整理成「项目 / 值」行（详情对话框与导出共用）。"""
    pkg = info.get("pkg") or pkg
    en = info.get("enabled")
    enabled_txt = "—" if en is None else (
        "已停用（disable-user）" if en in (2, 3, 4) else "已启用")
    sigs = info.get("signatures") or []
    sig_txt = "、".join(sig_display(s) for s in sigs) if sigs else "—"
    if sigs and info.get("signing_version"):
        sig_txt += f"（签名方案 v{info['signing_version']}）"
    sdk_txt = f"min {info.get('min_sdk') or '—'} → target {info.get('target_sdk') or '—'}"
    flags = info.get("flags") or []
    is_sys = any(f in ("SYSTEM", "PRIVILEGED", "SYSTEM_EXT") for f in flags)
    installer = info.get("installer") or ""
    if installer in ("null", "None"):
        installer = ""
    abi = info.get("abi") or ""
    if abi in ("null", "None"):
        abi = ""
    return [
        ("包名", pkg),
        ("版本", f"{info.get('version_name') or '—'}"
                f"（versionCode {info.get('version_code') or '—'}）"),
        ("SDK 范围", sdk_txt),
        ("应用类型", "系统应用" if is_sys else "第三方应用"),
        ("启用状态", enabled_txt),
        ("安装时间", info.get("first_install") or "—"),
        ("更新时间", info.get("last_update") or "—"),
        ("安装来源", installer or "—"),
        ("签名", sig_txt),
        ("主 ABI", abi or "—"),
        ("APK 路径", info.get("code_path") or "—"),
        ("数据目录", info.get("data_dir") or "—"),
    ]
