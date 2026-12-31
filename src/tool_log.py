# -*- coding: utf-8 -*-
"""轻量异常日志：把被降级/吞掉的异常写到本地文件，绝不抛错、绝不阻塞调用方。

设计取舍（v1.21.0 异常治理）：
- 不引入 logging 配置文件与多 handler：单文件 exe 场景只要一个可排查的尾部日志。
- 日志路径 `%LOCALAPPDATA%\\ADBScreenTool\\app.log`，不可写时（只读环境/权限受限）
  直接静默放弃，不影响主流程。
- 单文件上限 512 KB，超过后保留后半段，避免长期运行撑爆磁盘。
- 仅记录异常类型与截断后的消息，不记录命令全文、密码或配对码。
"""
import os
import threading
import time
from pathlib import Path

_LOCK = threading.Lock()
_MAX_BYTES = 512 * 1024
_PATH = None


def log_path() -> Path:
    """返回日志文件路径（懒计算，允许测试时改 LOCALAPPDATA）。"""
    global _PATH
    if _PATH is None:
        base = os.environ.get("LOCALAPPDATA") or ""
        _PATH = (Path(base) / "ADBScreenTool" / "app.log") if base else Path(
            os.path.expanduser("~")) / "ADBScreenTool" / "app.log"
    return _PATH


def set_log_path(path):
    """测试/调试用：覆盖日志路径，传 None 恢复默认。"""
    global _PATH
    with _LOCK:
        _PATH = Path(path) if path else None


def _append(line: str):
    """追加一行日志并做 512 KB 截断；任何情况下都不向外抛异常。"""
    try:
        path = log_path()
        with _LOCK:
            path.parent.mkdir(parents=True, exist_ok=True)
            if path.exists() and path.stat().st_size > _MAX_BYTES:
                data = path.read_bytes()[-_MAX_BYTES // 2:]
                with path.open("wb") as f:
                    f.write(data)
            with path.open("a", encoding="utf-8") as f:
                f.write(line)
    except Exception:  # intentional: 日志写入失败绝不向外抛错
        pass


def log_warn(tag: str, exc, msg: str = ""):
    """记录一次被捕获的异常；任何情况下都不向外抛异常。"""
    _append("[%s] %s %s: %s%s\n" % (
        time.strftime("%Y-%m-%d %H:%M:%S"),
        str(tag or "app")[:40],
        type(exc).__name__,
        str(exc).replace("\r", " ").replace("\n", " ")[:200],
        (" | " + str(msg)[:120]) if msg else "",
    ))


def log_action(tag: str, action: str, detail: str = ""):
    """记录一次用户确认的高风险操作（只留标签/动作/截断摘要，不含密码与配对码）。"""
    _append("[%s] [ACTION] %s %s | %s\n" % (
        time.strftime("%Y-%m-%d %H:%M:%S"),
        str(tag or "ui")[:40],
        " ".join(str(action or "").split())[:80],
        " ".join(str(detail or "").split())[:160],
    ))


def read_action_log(limit: int = 100):
    """读取最近若干条操作记录（从新到旧）；文件不存在时返回空列表。"""
    try:
        path = log_path()
        if not path.exists():
            return []
        lines = [ln.strip() for ln in path.read_text(
            encoding="utf-8", errors="replace").splitlines() if "[ACTION]" in ln]
        return list(reversed(lines[-max(1, limit):]))
    except Exception:  # intentional: 日志读取失败不影响 UI
        return []
