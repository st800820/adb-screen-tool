# -*- coding: utf-8 -*-
"""本机 ADB 服务与 5037 端口占用诊断（v1.22）。

仅查询本机进程与 adb server 状态；「重启 ADB 服务」需用户显式点击并二次确认，
不会自动结束第三方进程（如 5037 被占用，只给出 PID 与进程名供用户判断）。
"""
import re
import subprocess
import sys

from tool_log import log_warn

LISTEN_RE = re.compile(
    r"^\s*TCP\s+\S+:5037\s+\S+\s+LISTENING\s+(\d+)\s*$", re.I | re.M)


def _run(cmd, timeout=12):
    try:
        p = subprocess.run(cmd, capture_output=True, timeout=timeout)
        out = (p.stdout or b"").decode("utf-8", "replace")
        err = (p.stderr or b"").decode("utf-8", "replace")
        return p.returncode, out, err
    except Exception as exc:  # noqa: BLE001
        log_warn("adb_service", exc)
        return -1, "", str(exc)


def port_5037_owner():
    """查询 5037 端口监听 PID 与进程名；返回 (pid, name, raw_lines)。"""
    if sys.platform != "win32":
        return "", "", "仅 Windows 平台提供 netstat/tasklist 端口归属查询"
    rc, out, err = _run(["netstat", "-ano", "-p", "tcp"])
    m = LISTEN_RE.search(out or "")
    if not m:
        return "", "", (out or err or "未发现 5037 LISTENING").strip()[:600]
    pid = m.group(1)
    rc2, out2, _ = _run(["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"])
    name = ""
    if out2:
        parts = [x.strip('"') for x in out2.splitlines()[0].split(",")]
        name = parts[0] if parts else ""
    return pid, name, (out2 or "").strip()[:200]


def diagnose_adb_service(adb_path: str):
    """返回 {ok, server_ok, pid, name, devices_out, lines, hint}。"""
    lines = []
    server_ok = False
    devices_out = ""
    if adb_path:
        rc, out, err = _run([adb_path, "devices"], timeout=12)
        devices_out = (out or err or "").strip()
        server_ok = rc == 0 and ("List of devices" in devices_out or "daemon" in devices_out)
        lines.append(f"adb devices (rc={rc}): {devices_out[:400]}")
    else:
        lines.append("未定位到 adb 可执行文件")
    pid, name, raw = port_5037_owner()
    lines.append(f"5037 监听：PID={pid or '无'}  进程={name or '未知'}")
    if raw:
        lines.append(raw[:300])
    if pid and name and "adb.exe" not in name.lower():
        hint = (f"5037 端口被 {name}（PID {pid}）占用，可能是其他 Android 工具；"
                "请先在任务管理器确认后再决定是否结束该进程，本工具不会自动结束它。")
    elif not server_ok:
        hint = "adb server 未就绪，可点「重启 ADB 服务」后再试连接。"
    else:
        hint = "adb server 与 5037 端口正常。"
    return {"ok": server_ok, "server_ok": server_ok, "pid": pid, "name": name,
            "devices_out": devices_out, "lines": lines, "hint": hint}


def restart_adb_service(adb_path: str):
    """重启本机 adb server（kill-server → start-server → devices）。"""
    if not adb_path:
        return False, "未定位到 adb 可执行文件"
    out_lines = []
    for args in (["kill-server"], ["start-server"], ["devices"]):
        rc, out, err = _run([adb_path] + args, timeout=20)
        text = (out or err or "").strip()
        out_lines.append(f"adb {' '.join(args)} (rc={rc}): {text[:300]}")
        if rc != 0 and args != ["kill-server"]:
            return False, "\n".join(out_lines)
    return True, "\n".join(out_lines)
