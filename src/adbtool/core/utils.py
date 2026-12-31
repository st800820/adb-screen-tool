# -*- coding: utf-8 -*-
"""通用小工具：文件名清洗、网段探测、错误解释、文件列表解析等。"""

from tool_log import log_warn
import re
import socket
import datetime


# ---------------------------------------------------------------- 通用助手

def sanitize_filename(name: str, limit: int = 64) -> str:
    """清理 Windows 文件名非法字符，空值回退 device。"""
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", (name or "").strip())
    s = re.sub(r"\s+", " ", s).strip(" .")
    return (s[:limit] or "device")


def local_ip_prefix() -> str:
    """推断本机所在网段的前三段；失败回退 192.168.1。"""
    ip = ""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
        finally:
            s.close()
    except Exception as exc:
        log_warn("core.utils", exc)
        try:
            ip = socket.gethostbyname(socket.gethostname())
        except Exception as exc:
            log_warn("core.utils", exc)
            ip = ""
    parts = [p for p in (ip or "").split(".") if p.isdigit()]
    if len(parts) >= 3 and not ip.startswith("127."):
        return ".".join(parts[:3])
    return "192.168.1"


def scan_subnet(prefix: str, port: int = 5555, timeout: float = 0.4,
                workers: int = 64):
    """并发探测网段内开放指定端口的主机，返回 IP 列表。"""
    from concurrent.futures import ThreadPoolExecutor
    hosts = [f"{prefix}.{i}" for i in range(1, 255)]

    def probe(host):
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(timeout)
        try:
            s.connect((host, port))
            return host
        except Exception as exc:
            log_warn("core.utils", exc)
            return None
        finally:
            s.close()

    with ThreadPoolExecutor(max_workers=workers) as pool:
        return [h for h in pool.map(probe, hosts) if h]


def explain_adb_error(text: str) -> dict:
    """把 adb 原始错误翻译成「标题 / 说明 / 建议」。

    只做语义归类，不吞掉原始错误；调用方仍应把原文放进「详情」。
    """
    raw = (text or "").strip()
    low = raw.lower()
    rules = (
        (("unauthorized", "device unauthorized", "authoriz"),
         "设备未授权调试", "设备尚未允许本机的 ADB 调试请求。",
         "请在设备屏幕上点击「允许」，并勾选「一律允许使用这台计算机进行调试」。"),
        (("more than one device", "multiple devices"),
         "检测到多台设备", "当前 adb 同时连接了多台设备，命令无法确定目标。",
         "请在上方「已连接设备」下拉框中选定一台，或断开多余设备。"),
        (("offline",),
         "设备离线", "设备在 adb 列表中，但当前不可操作。",
         "重新插拔 USB 或重新执行 adb connect；仍失败请在设备端关闭再开启 USB 调试。"),
        (("no devices/emulators found", "device not found", "not found"),
         "未找到设备", "adb 没有发现可用设备。",
         "检查 USB 数据线、设备端 USB 调试开关，以及 IP/端口是否填写正确。"),
        (("cannot connect", "connection refused", "failed to connect",
          "no route to host", "timed out", "timeout"),
         "连接失败或超时", "本机无法与设备建立 ADB 连接。",
         "确认设备与本机在同一网段、能 ping 通，且设备已开启网络调试（端口 5555）。"),
        (("install_failed", "failure [install", "failed to install"),
         "APK 安装失败", "设备包管理器拒绝了本次安装。",
         "展开下方原始错误查看具体原因；常见为签名冲突、版本降级或空间不足。"),
        (("adb server version", "client version", "adb server"),
         "ADB 版本不兼容", "本机 adb 客户端与已运行的 adb server 版本不一致。",
         "在设置页确认 adb 路径后重启 adb 服务，或结束占用 adb server 的其他程序。"),
        (("cannot create file/directory", "no such file or directory",
          "permission denied", "read-only file system"),
         "文件路径不可写", "adb 在目标路径创建文件或目录失败。",
         "检查目标目录是否存在、是否有写权限；中文路径请使用本工具内置的文件传输。"),
        (("closed", "connection reset", "broken pipe"),
         "连接已中断", "ADB 连接在操作过程中被关闭。",
         "确认设备仍在线后重试；无线设备掉线时重新连接。"),
    )
    for keys, title, detail, hint in rules:
        if any(k in low for k in keys):
            return {"title": title, "detail": detail, "hint": hint, "raw": raw}
    return {"title": "ADB 操作失败", "detail": "命令返回了错误。",
            "hint": "请检查设备连接状态后重试；下方为原始错误信息。", "raw": raw}


def diagnose_install_failure(text: str):
    """解析 adb install 失败原因，返回诊断字典；无法识别返回 None。"""
    raw = (text or "").strip()
    low = raw.lower()
    pkg = ""
    m = re.search(r"Package\s+([A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z0-9_]+)+)", raw)
    if m:
        pkg = m.group(1)
    if not pkg:
        m = re.search(r"package:([A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z0-9_]+)+)", raw)
        if m:
            pkg = m.group(1)
    if not pkg:
        m = re.search(r"/data/app/(?:~~[^/]+/)?([A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z0-9_]+)+)",
                      raw)
        if m:
            pkg = m.group(1)
    rules = (
        (("update_incompatible", "signatures do not match", "signature"),
         "签名冲突", "设备上已安装同名应用，但签名与当前 APK 不一致，无法覆盖安装。",
         "如确认要替换，可卸载设备上的旧版本后重试；卸载会清除该应用数据。"),
        (("conflicting_provider",),
         "Provider 冲突", "APK 声明的内容提供者与设备上已有应用冲突。",
         "请卸载占用同一 Provider 的旧应用，或改用不同包名重新打包。"),
        (("conflicting_receiver",),
         "Receiver 冲突", "APK 声明的广播接收者与设备上已有应用冲突。",
         "请卸载冲突应用后重试。"),
        (("version_downgrade",),
         "版本降级", "设备上已安装更高版本，当前 APK 版本更低，系统拒绝降级。",
         "请使用不低于设备现有版本的 APK，或先卸载旧版本。"),
        (("insufficient_storage",),
         "存储空间不足", "设备可用空间不足，无法完成安装。",
         "清理设备存储后重试。"),
        (("invalid_apk", "parse_failed", "no_certificates", "test_only"),
         "APK 无效或受限", "APK 解析失败、未签名，或标记为 test-only。",
         "确认 APK 完整、已签名；test-only 包需使用 adb install -t。"),
        (("user_restricted", "verification_failure", "not_allowed"),
         "系统限制安装", "设备安全策略或厂商限制阻止了安装。",
         "请在设备上允许「未知来源应用安装」，或关闭安装校验后重试。"),
    )
    for keys, title, detail, hint in rules:
        if any(k in low for k in keys):
            return {"title": title, "detail": detail, "hint": hint,
                    "pkg": pkg, "raw": raw}
    return None


def device_name_from_props(props: dict, serial: str = "") -> str:
    """从属性快照取一个适合做文件名的设备名。"""
    for key in ("ro.product.model", "ro.product.device", "ro.product.name",
                "ro.product.brand"):
        val = (props or {}).get(key, "").strip()
        if val:
            return sanitize_filename(val)
    return sanitize_filename(serial or "device")


# ---------------------------------------------------------------- 文件传输页

def _parse_ls_line(line):
    """解析一行 `ls -la` 输出 → (name, size, mtime, is_dir)；不匹配返回 None。

    兼容两种格式：
    - toybox（Android 7+，8 字段）：perm links owner group size date time name
    - toolbox（Android 6，6 字段）：perm owner group date time name（无 size/links）
    链接行（perm 首字符 l）取 "->" 前的本地名。
    """
    parts = line.split()
    if len(parts) < 6 or line.lstrip().lower().startswith(("total", "总计", "ls:")):
        return None
    perm = parts[0]
    if len(perm) < 9 or perm[0] not in "dlbcps-":
        return None
    is_dir = perm[0] == "d"
    if "->" in parts:
        idx = parts.index("->")
        name = parts[idx - 1]          # 链接行：取 "->" 前的本地名
        size = parts[4] if len(parts) >= 8 else ""
        mtime = " ".join(parts[5:7]) if len(parts) >= 8 else " ".join(parts[3:5])
    elif len(parts) >= 8:      # toybox 完整格式（perm links owner group size date time name）
        size = parts[4]
        mtime = " ".join(parts[5:7])
        name = " ".join(parts[7:])
    elif len(parts) >= 7 and parts[3].isdigit():
        # toolbox 7 字段（perm owner group size date time name，Android 6 盒子实测）：
        # 旧实现误走 6 字段分支，把 "08:05 a.txt" 当成文件名、把 size 当 mtime
        size = parts[3]
        mtime = " ".join(parts[4:6])
        name = " ".join(parts[6:])
    else:                      # toolbox 6 字段（无 size）
        size = ""
        mtime = " ".join(parts[3:5])
        name = " ".join(parts[5:])
    if not name or name in (".", ".."):
        return None
    return name + ("/" if is_dir else ""), size, mtime, is_dir


def _ls_dir_listing(adb, path, _seen=None):
    """`ls -la` 兼容封装：符号链接目录与老版 Android 皆可正确出内容。

    - `/sdcard` 等符号链接：`ls -la` 只输出「链接本身」一行（含 ->），
      先用 `ls -laL` 解引用直出目标内容；
    - 老版本（Android 6 toolbox）不支持 -L（报 `ls: Unknown option`），
      或输出仍是链接行时，解析 `->` 目标路径后沿链接链递归重试
      （实测盒子 /sdcard 链深可达 4 层；带已访问集合防循环）。
    失败时返回错误/原始文本（由调用方按「无有效行」呈现）。
    """
    path = (path or "").strip() or "/sdcard"
    if _seen is None:
        _seen = set()

    def ok(lines):
        return bool(lines) and not lines[0].startswith("ls:") and not (
            len(lines) == 1 and "->" in lines[0])

    out = adb.shell(f'ls -laL "{path}"')
    lines = [x for x in out.splitlines() if x.strip()]
    if ok(lines):
        return out
    out2 = adb.shell(f'ls -la "{path}"')
    lines2 = [x for x in out2.splitlines() if x.strip()]
    if ok(lines2):
        return out2
    if lines2 and len(lines2) == 1 and "->" in lines2[0]:
        target = lines2[0].rsplit("->", 1)[1].strip()
        if target and target not in _seen:
            _seen.add(target)   # 只记目标：下一层 path 即上一层 target，勿误判为循环
            return _ls_dir_listing(adb, target, _seen)
    return out


def human_size(num: int) -> str:
    """字节数转可读字符串。"""
    if num <= 0:
        return "—"
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if num < 1024 or unit == "TB":
            return f"{num:.1f} {unit}" if unit != "B" else f"{num} B"
        num /= 1024.0
    return f"{num:.1f} TB"



# ---------------------------------------------------------------- 诊断采集页

def _logcat_line_ts(text):
    """解析 `logcat -v time` 行首的 `MM-DD HH:MM:SS.mmm`，返回 epoch 秒；无则 None。"""
    m = re.match(r"^(\d\d)-(\d\d)\s+(\d\d):(\d\d):(\d\d)\.(\d+)", text or "")
    if not m:
        return None
    try:
        now = datetime.datetime.now()
        mo, d, hh, mm, ss = (int(m.group(i)) for i in range(1, 6))
        ms = int((m.group(6) + "000")[:3])
        year = now.year
        try:
            t = datetime.datetime(year, mo, d, hh, mm, ss, ms * 1000)
        except ValueError:
            return None
        if t > now + datetime.timedelta(days=1):
            t = t.replace(year=year - 1)  # 跨年：12-31 的旧日志
        return t.timestamp()
    except Exception as exc:
        log_warn("core.utils", exc)
        return None
