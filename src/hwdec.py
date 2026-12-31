# -*- coding: utf-8 -*-
"""ffmpeg 硬件解码探测与参数生成（v1.21.0）。

为什么必须「实跑解码」而不是只看 `ffmpeg -hwaccels`：
- `-hwaccels` 只列出编译时支持的 API（例如 qsv/cuda），不代表本机有可用设备/驱动；
  实测本机列表含 qsv，但创建 MFX 会话失败（rc=1）。
- 用一段内置的 2 帧 H.264 Annex-B 样本真实解码并输出 rgb24 原始帧，
  只有返回帧字节数正确才判定该 hwaccel 可用；始终保留 `none`（软解）兜底。
"""
import base64
import os
import subprocess
import tempfile
from pathlib import Path

from tool_log import log_warn

# 64x64 2 帧 H.264（libx264 baseline，778 字节），仅用于解码能力探测
SAMPLE_H264 = base64.b64decode(
    "AAAAAWdkAAqs2UQmwEQAAAMABAAAAwAIPEiWWAAAAAFo6+PLIsAAAAEGBf//qdxF6b3m2Ui3lizYINkj7u94MjY0IC0gY29yZSAxNjQgcjMxMDYgZWFhNjhmYSAtIEguMjY0L01QRUctNCBBVkMgY29kZWMgLSBDb3B5bGVmdCAyMDAzLTIwMjMgLSBodHRwOi8vd3d3LnZpZGVvbGFuLm9yZy94MjY0Lmh0bWwgLSBvcHRpb25zOiBjYWJhYz0xIHJlZj0zIGRlYmxvY2s9MTowOjAgYW5hbHlzZT0weDM6MHgxMTMgbWU9aGV4IHN1Ym1lPTcgcHN5PTEgcHN5X3JkPTEuMDA6MC4wMCBtaXhlZF9yZWY9MSBtZV9yYW5nZT0xNiBjaHJvbWFfbWU9MSB0cmVsbGlzPTEgOHg4ZGN0PTEgY3FtPTAgZGVhZHpvbmU9MjEsMTEgZmFzdF9wc2tpcD0xIGNocm9tYV9xcF9vZmZzZXQ9LTIgdGhyZWFkcz0yIGxvb2thaGVhZF90aHJlYWRzPTEgc2xpY2VkX3RocmVhZHM9MCBucj0wIGRlY2ltYXRlPTEgaW50ZXJsYWNlZD0wIGJsdXJheV9jb21wYXQ9MCBjb25zdHJhaW5lZF9pbnRyYT0wIGJmcmFtZXM9MyBiX3B5cmFtaWQ9MiBiX2FkYXB0PTEgYl9iaWFzPTAgZGlyZWN0PTEgd2VpZ2h0Yj0xIG9wZW5fZ29wPTAgd2VpZ2h0cD0yIGtleWludD0yNTAga2V5aW50X21pbj0xIHNjZW5lY3V0PTQwIGludHJhX3JlZnJlc2g9MCByY19sb29rYWhlYWQ9NDAgcmM9Y3JmIG1idHJlZT0xIGNyZj0yMy4wIHFjb21wPTAuNjAgcXBtaW49MCBxcG1heD02OSBxcHN0ZXA9NCBpcF9yYXRpbz0xLjQwIGFxPTE6MS4wMACAAAABZYiEABb//vfTP8yy7JokteOo96Kci/PTPylRonyBvXtGzQAAAAFBmiFsQV/+1qWbQA==")

PROBE_ORDER = ("d3d11va", "dxva2", "qsv", "cuda", "none")
_CACHE = {}
_SIZE = 128


def _run_one(ff: str, method: str, timeout: float) -> bool:
    """实跑解码：返回 rgb24 且字节数正确才算可用。"""
    fd, tmp = tempfile.mkstemp(prefix="adbtool_hwdec_", suffix=".h264")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(SAMPLE_H264)
        args = [ff, "-hide_banner", "-loglevel", "error"]
        if method != "none":
            args += ["-hwaccel", method]
        args += ["-f", "h264", "-i", tmp,
                 "-vf", f"scale={_SIZE}:{_SIZE},pad={_SIZE}:{_SIZE}",
                 "-frames:v", "2", "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1"]
        p = subprocess.run(args, capture_output=True, timeout=timeout)
        return p.returncode == 0 and len(p.stdout) == _SIZE * _SIZE * 3 * 2
    except Exception as exc:
        log_warn("core.hwdec", exc)
        return False
    finally:
        try:
            Path(tmp).unlink(missing_ok=True)
        except Exception as exc:
            log_warn("core.hwdec", exc)


def probe_hwaccels(ffmpeg_path: str, timeout: float = 8.0, refresh: bool = False):
    """返回 {'methods': 编译支持列表, 'usable': 实跑可用列表, 'preferred': 首选, 'note': 说明}。"""
    ff = str(ffmpeg_path or "")
    key = (ff, os.path.getmtime(ff)) if ff and Path(ff).exists() else (ff, 0)
    if not refresh and key in _CACHE:
        return dict(_CACHE[key])
    result = {"methods": [], "usable": ["none"], "preferred": "none", "note": "软件解码"}
    if not ff or not Path(ff).exists():
        return result
    try:
        p = subprocess.run([ff, "-hide_banner", "-hwaccels"],
                           capture_output=True, text=True, timeout=timeout)
        raw = p.stdout or ""
        if isinstance(raw, bytes):
            raw = raw.decode("utf-8", "replace")
        methods = [line.strip() for line in raw.splitlines()[1:] if line.strip()]
        result["methods"] = methods
    except Exception as exc:
        log_warn("core.hwdec", exc)
        return result
    usable = []
    for m in PROBE_ORDER:
        if m == "none":
            usable.append("none")
        elif m in methods and _run_one(ff, m, timeout):
            usable.append(m)
    result["usable"] = usable
    result["preferred"] = usable[0] if usable else "none"
    result["note"] = ("硬解可用：" + " / ".join(usable[:-1])) if len(usable) > 1 else "仅软件解码"
    _CACHE[key] = dict(result)
    return result


def hwaccel_args(method: str, usable=None):
    """生成 ffmpeg 的 hwaccel 参数；method 不在可用列表或为 none 时返回空列表。"""
    if not method or method == "none":
        return []
    if usable is not None and method not in usable:
        return []
    return ["-hwaccel", method]
