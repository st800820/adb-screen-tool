# -*- coding: utf-8 -*-
"""scrcpy 会话共享原语（v1.21.0：同设备录制 + 真投屏/触控镜像共存）。

共存要点
--------
1. 每个会话使用独立随机数 `scid` 与独立本地端口（`localabstract:scrcpy_<scid>`），
   互不抢端口、互不抢 socket。
2. 启动 server 时用 `exec` 替换远程 sh：断开 adb shell 即向 server 发 SIGHUP，
   不再依赖全局 `pkill -f com.genymobile.scrcpy.Server`（那会误杀同设备其它会话）。
3. 停止时按 `scid` 精确清理，绝不触碰其它会话的 server。
4. 推 jar 按设备串行化，并在远端已存在同大小 jar 时跳过重复推送，
   避免并发覆盖正在使用的 dex 文件。
"""
import re
import threading
from collections import defaultdict

from tool_log import log_warn
from scrcpy_protocol import get_protocol

# 兼容旧导入：2.4 的设备端路径；5.2 走独立路径，双版本灰度期互不覆盖
REMOTE_JAR = "/data/local/tmp/scrcpy-server.jar"
SESSION_BUSY_MARK = "已有录制/真投屏/触控镜像会话"
_PUSH_LOCKS = defaultdict(threading.Lock)
_SIZE_RE = re.compile(r"\b(\d{4,})\s+\d{4}-\d{2}-\d{2}\s")


def remote_jar_for(version=None) -> str:
    """按 scrcpy 版本返回设备端 jar 路径。"""
    return get_protocol(version).remote_jar


def server_key(adb, serial: str) -> str:
    return serial or (getattr(adb, "serial", "") if adb is not None else "") or ""


# 单设备 scrcpy server 互斥（真机实测 .72/.82 同时起第二个 server 会连接超时：
# 设备端只允许一个 scrcpy server 实例，2.4/5.2 均如此，旧全局 pkill 会误杀其它会话）。
_ACTIVE = {}
_ACTIVE_LOCK = threading.Lock()


def session_begin(adb, serial: str, owner) -> tuple:
    """登记本设备 scrcpy 会话；若已有会话返回 (False, 提示)。"""
    key = server_key(adb, serial)
    with _ACTIVE_LOCK:
        others = [o for o in _ACTIVE.get(key, ()) if o is not owner]
        if others:
            return False, (f"设备 {key or '默认'} {SESSION_BUSY_MARK}运行中，"
                           "请先停止后再启动")
        _ACTIVE.setdefault(key, set()).add(id(owner))
    return True, ""


def session_end(adb, serial: str, owner):
    """释放会话登记（幂等）。"""
    key = server_key(adb, serial)
    with _ACTIVE_LOCK:
        s = _ACTIVE.get(key)
        if s:
            s.discard(id(owner))
            if not s:
                _ACTIVE.pop(key, None)


def push_server_locked(adb, serial: str, jar_path, error_cls, remote_jar=REMOTE_JAR):
    """按设备串行推送 scrcpy-server.jar；远端同大小时跳过。"""
    key = server_key(adb, serial)
    with _PUSH_LOCKS[key]:
        try:
            local_size = jar_path.stat().st_size
            shell_on = getattr(adb, "shell_on", None)
            out = shell_on(key, f"ls -l {remote_jar}", timeout=10) if key and shell_on else ""
            if out:
                m = _SIZE_RE.search(out)
                if m and int(m.group(1)) == local_size:
                    return
        except Exception as exc:
            log_warn("scrcpy_session", exc)
        rc, out, err = adb.push(str(jar_path), remote_jar, timeout=120,
                                serial=serial or None)
        if rc != 0:
            raise error_cls(f"推送 scrcpy-server 失败：{(err or out).strip()[:200]}")


def server_cmd(adb, serial: str, scid: int, extra_args,
               remote_jar=None, version=None):
    """组成带 `exec` 的 adb shell 命令：client 断开即终止本会话 server。

    version 决定首参版本校验（2.4 / 5.2）；remote_jar 缺省时按同一版本选路径，
    避免 jar 与版本参数错配导致 server 启动即退出。
    """
    spec = get_protocol(version)
    remote_jar = remote_jar or spec.remote_jar
    args = ([f"CLASSPATH={remote_jar}", "exec", "app_process", "/",
             "com.genymobile.scrcpy.Server", spec.version, f"scid={scid:08x}"]
            + list(extra_args))
    prefix = ["-s", serial] if serial else []
    return [adb.adb_path] + prefix + ["shell"] + args


def pkill_scoped(adb, serial: str, scid: int):
    """仅结束本 scid 的 scrcpy server，不误杀同设备其它会话。

    用 `[s]cid=` 正则避免 `pkill -f` 匹配到自身 sh -c 命令行（实测会自杀而漏杀 server）。
    """
    cmd = f"pkill -f '[s]cid={scid:08x}'"
    try:
        if serial:
            shell_on = getattr(adb, "shell_on", None)
            if shell_on:
                shell_on(serial, cmd, timeout=10)
            else:
                adb.shell(cmd, timeout=10)
        else:
            adb.shell(cmd, timeout=10)
    except Exception as exc:
        log_warn("scrcpy_session", exc)
