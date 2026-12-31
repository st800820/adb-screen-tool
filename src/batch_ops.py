# -*- coding: utf-8 -*-
"""批量运维原语（v1.19，v1.25 增强）：截屏 / 安装 / 推送 / 日志 / 卸载 / Shell。

只依赖 adb 的 run / shell_on / logcat_snapshot 接口（不读写 self.serial），
UI 层「批量运维」对话框为每台在线设备起一个 Worker 并行调用，互不干扰。
"""

from tool_log import log_action, log_warn
import os
import re
import shutil
import time

from pathlib import Path

from adbtool.core.paths import _ascii_stage_path

_SAFE_RE = re.compile(r"[^A-Za-z0-9._-]+")
PKG_RE = re.compile(r"^[A-Za-z0-9_]+(\.[A-Za-z0-9_]+)+$")
# 批量 shell 禁止的高危片段（设备端破坏性命令），UI 层另有 danger_confirm 二次确认
_SHELL_FORBID = (
    re.compile(r"(?:^|[;&|])\s*\bsu\b", re.I),
    re.compile(r"\breboot\b", re.I),
    re.compile(r"\bmkfs\b", re.I),
    re.compile(r"\bdd\b[^\n]*\bof\s*=", re.I),
    re.compile(r"\bwipe\b", re.I),
    re.compile(r"\bfastboot\b", re.I),
    re.compile(r"\bformat\b", re.I),
    re.compile(r"\bshutdown\b", re.I),
    re.compile(r"rm\s+-[a-z]*[rf][a-z]*\s+/\s*(?:;?\s*$)", re.I),
    re.compile(r"chmod\s+[0-7]{3,4}\s+/", re.I),
    re.compile(r"setprop\s+persist\.", re.I),
)
_CORE_PKGS = frozenset({
    "android", "com.android.systemui", "com.android.settings",
    "com.android.packageinstaller", "com.android.permissioncontroller",
    "com.android.providers.settings",
})

OPS = (
    ("screenshot", "批量截屏", "每台设备截一张 PNG 存到输出目录"),
    ("install", "批量安装 APK", "对每台设备执行 adb install -r（同架构通用 APK）"),
    ("push", "批量推送文件", "把同一个本地文件推到每台设备的指定目录"),
    ("logcat", "批量采集日志", "每台设备抓取一段 logcat 快照并附设备型号信息"),
    ("uninstall", "批量卸载应用", "对每台设备执行 pm uninstall；系统核心组件禁止卸载，需二次确认"),
    ("shell", "批量 Shell", "对每台设备执行同一条只读/运维命令；高危片段禁止，需二次确认"),
)


def safe_serial(serial):
    """serial → 可用作文件名的片段（192.0.2.10:5555 → 192.0.2.10_5555）。"""
    s = _SAFE_RE.sub("_", str(serial or "").strip()).strip("_")
    return s or "device"


def _stamp(stamp=None):
    return stamp or time.strftime("%Y%m%d_%H%M%S")


def _text(b):
    if isinstance(b, bytes):
        return b.decode("utf-8", errors="replace")
    return str(b or "")


def screenshot_to(adb, serial, out_dir, stamp=None, timeout=40):
    """exec-out screencap -p → out_dir/<serial>_<stamp>.png；返回本地路径。"""
    stamp = _stamp(stamp)
    folder = Path(out_dir)
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"{safe_serial(serial)}_{stamp}.png"
    n = 1
    while target.exists():
        target = folder / f"{safe_serial(serial)}_{stamp}_{n}.png"
        n += 1
    rc, out, err = adb.run(["-s", serial, "exec-out", "screencap", "-p"],
                           timeout=timeout, binary=True)
    if rc != 0 or not isinstance(out, (bytes, bytearray)) or out[:4] != b"\x89PNG":
        detail = _text(err).strip()[:160] or "设备无返回或已息屏"
        raise RuntimeError(f"截屏失败：{detail}")
    target.write_bytes(bytes(out))
    return str(target)


def install_apk(adb, serial, apk, timeout=600):
    """adb -s serial install -r apk；成功返回 Success 行，失败抛 RuntimeError。

    优先复用 AdbClient.install（内部统一做非 ASCII 路径暂存与显式 serial）；
    只实现 run 的最小 adb 替身则在本函数内自行暂存。
    """
    if not Path(apk).is_file():
        raise RuntimeError(f"APK 不存在：{apk}")
    install_fn = getattr(adb, "install", None)
    if callable(install_fn):
        try:
            rc, out, err = install_fn(apk, extra=["-r"], serial=serial)
        except TypeError:
            rc, out, err = install_fn(apk, extra=["-r"])
    else:
        src = str(apk)
        tmp = None
        if not src.isascii():
            base = os.environ.get("TEMP") or os.environ.get("TMP") or "."
            tmp = Path(base) / (f"adbtool_binstall_{os.getpid()}_"
                                f"{int(time.time() * 1000)}{Path(src).suffix}")
            try:
                shutil.copy2(src, tmp)
                src = str(tmp)
            except OSError as exc:
                raise RuntimeError(f"暂存失败：{exc}")
        try:
            rc, out, err = adb.run(["-s", serial, "install", "-r", src], timeout=timeout)
        finally:
            if tmp is not None:
                try:
                    tmp.unlink()
                except OSError:
                    pass
    text = (_text(out) + "\n" + _text(err)).strip()
    if rc != 0 or "Success" not in text:
        detail = " ".join(text.split())[:200] or f"返回码 {rc}"
        raise RuntimeError(detail)
    return "Success"


def push_file(adb, serial, local, remote_dir, timeout=300):
    """把本地文件推到设备 remote_dir 下同名文件；返回设备端路径。"""
    src_path = Path(local)
    if not src_path.is_file():
        raise RuntimeError(f"文件不存在：{local}")
    remote = str(remote_dir or "/sdcard/Download").rstrip("/") + "/" + src_path.name
    src = str(src_path)
    tmp = None
    if not src.isascii():
        # Windows adb 对非 ASCII 源路径会失败：先复制到纯 ASCII 临时文件再推
        # 统一走稳定 ASCII 暂存路径（避免 WorkDaddy 等易清理的客户端临时目录），
        # 文件名带唯一后缀，多台设备并发推送不会互相覆盖。
        tmp = _ascii_stage_path(src_path.suffix, prefix="adbtool_bpush_")
        try:
            shutil.copy2(src, tmp)
            src = str(tmp)
        except OSError as exc:
            raise RuntimeError(f"暂存失败：{exc}")
    try:
        rc, out, err = adb.run(["-s", serial, "push", src, remote], timeout=timeout)
    finally:
        if tmp is not None:
            try:
                tmp.unlink()
            except OSError:
                pass
    if rc != 0:
        detail = (_text(err) or _text(out)).strip()[:200] or f"返回码 {rc}"
        raise RuntimeError(detail)
    return remote


def collect_log(adb, serial, out_dir, stamp=None, seconds=5.0):
    """抓取设备信息 + logcat 快照写入 out_dir/log_<serial>_<stamp>.txt；返回路径。"""
    stamp = _stamp(stamp)
    folder = Path(out_dir)
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"log_{safe_serial(serial)}_{stamp}.txt"
    n = 1
    while target.exists():
        target = folder / f"log_{safe_serial(serial)}_{stamp}_{n}.txt"
        n += 1
    info = {}
    for prop in ("ro.product.model", "ro.product.manufacturer", "ro.build.version.release",
                 "ro.build.version.sdk"):
        try:
            info[prop] = (adb.shell_on(serial, f"getprop {prop}", timeout=8) or "").strip()
        except Exception as exc:
            log_warn("batch_ops", exc)
            info[prop] = ""
    body = ""
    try:
        body = adb.logcat_snapshot(seconds, serial=serial) or ""
    except Exception as exc:                        # noqa: BLE001
        log_warn("batch_ops", exc)
        body = f"（logcat 采集异常：{exc}）"
    lines = [
        f"serial: {serial}",
        f"model: {info.get('ro.product.model', '')}",
        f"manufacturer: {info.get('ro.product.manufacturer', '')}",
        f"android: {info.get('ro.build.version.release', '')} (SDK {info.get('ro.build.version.sdk', '')})",
        f"collected_at: {time.strftime('%Y-%m-%d %H:%M:%S')}",
        f"logcat_seconds: {seconds}",
        "",
        "===== logcat =====",
        body if body.strip() else "（logcat 无输出：设备 logd 可能不可用）",
        "",
    ]
    target.write_text("\n".join(lines), encoding="utf-8")
    return str(target)


def device_model(adb, serial, timeout=8):
    """读取设备型号（批量运维列表显示用），失败返回空串。"""
    try:
        return (adb.shell_on(serial, "getprop ro.product.model", timeout=timeout) or "").strip()
    except Exception as exc:
        log_warn("batch_ops", exc)
        return ""


def is_core_package(pkg):
    """是否为禁止批量卸载的系统核心组件。"""
    return str(pkg or "").strip() in _CORE_PKGS


def validate_shell_command(command):
    """校验批量 Shell 命令；拒绝空/超长/控制字符/高危片段。"""
    s = str(command or "").strip()
    if not s or len(s) > 500:
        raise RuntimeError("Shell 命令不能为空且不超过 500 字符")
    if any(ord(ch) < 0x20 and ch != "\t" for ch in s):
        raise RuntimeError("Shell 命令包含非法控制字符")
    for pat in _SHELL_FORBID:
        if pat.search(s):
            raise RuntimeError(f"Shell 命令包含禁止的高危片段：{pat.pattern}")
    return s


def uninstall_package(adb, serial, pkg, keep_data=False, timeout=180):
    """对单台设备执行 pm uninstall；包名严格校验，核心系统组件拒绝卸载。"""
    pkg = str(pkg or "").strip()
    if not PKG_RE.match(pkg):
        raise RuntimeError("包名不合法（例如 com.example.app）")
    if is_core_package(pkg):
        raise RuntimeError(f"系统核心组件不允许批量卸载：{pkg}")
    cmd = f"pm uninstall {'-k ' if keep_data else ''}{pkg}"
    rc, out, err = adb.run(["-s", serial, "shell", cmd], timeout=timeout)
    text = (_text(out) + "\n" + _text(err)).strip()
    low = text.lower()
    if rc != 0 or "failure" in low or "error" in low or "not found" in low:
        raise RuntimeError(" ".join(text.split())[:200] or f"返回码 {rc}")
    log_action("batch_ops.uninstall", cmd, f"serial={serial}")
    return " ".join(text.split())[:120] or "Success"


def shell_command(adb, serial, command, timeout=60):
    """对单台设备执行一条 Shell 命令；返回截断输出，失败抛 RuntimeError。"""
    cmd = validate_shell_command(command)
    rc, out, err = adb.run(["-s", serial, "shell", cmd], timeout=timeout)
    text = (_text(out) + "\n" + _text(err)).strip()
    if rc != 0:
        raise RuntimeError(" ".join(text.split())[:200] or f"返回码 {rc}")
    log_action("batch_ops.shell", cmd, f"serial={serial}")
    return " ".join(text.split())[:500] or "（无输出）"


def run_one(adb, serial, op, params):
    """按操作类型分派到具体原语（UI 每台设备一个 Worker 调用）；失败抛异常。"""
    params = params or {}
    if op == "screenshot":
        return screenshot_to(adb, serial, params["out_dir"], stamp=params.get("stamp"))
    if op == "install":
        return install_apk(adb, serial, params["apk"])
    if op == "push":
        return push_file(adb, serial, params["local"],
                         params.get("remote_dir") or "/sdcard/Download")
    if op == "logcat":
        return collect_log(adb, serial, params["out_dir"], stamp=params.get("stamp"),
                           seconds=float(params.get("seconds", 5)))
    if op == "uninstall":
        return uninstall_package(adb, serial, params["pkg"],
                                 keep_data=bool(params.get("keep_data")))
    if op == "shell":
        return shell_command(adb, serial, params["command"],
                             timeout=float(params.get("timeout", 60)))
    raise RuntimeError(f"未知批量操作：{op}")
