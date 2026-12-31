# -*- coding: utf-8 -*-
"""应用权限变更与缓存分项纯逻辑（v1.25）。

仅做命令构造、白名单校验与输出解析，不直接操作设备，便于单元测试。
真正的设备操作由 UI 层在 `danger_confirm` 确认后调用，并写 [ACTION] 记录。
"""

import re

from tool_log import log_warn

PKG_RE = re.compile(r"^[A-Za-z0-9_]+(\.[A-Za-z0-9_]+)+$")
PERM_RE = re.compile(r"^[A-Za-z0-9_.:]+$")
_SIZE_RE = re.compile(r"^\s*(\d+)")


class AppPermError(ValueError):
    """包名或权限名不合法。"""


def validate_package(pkg):
    s = str(pkg or "").strip()
    if not PKG_RE.match(s):
        raise AppPermError(f"包名不合法：{s or '（空）'}")
    return s


def validate_permission(perm):
    s = str(perm or "").strip()
    if not s or len(s) > 200 or not PERM_RE.match(s) or "*" in s:
        raise AppPermError(f"权限名不合法：{s or '（空）'}")
    return s


def grant_permission_cmd(pkg, perm):
    """构造 `pm grant <pkg> <perm>`；仅允许 runtime 权限由调用方筛选。"""
    return f"pm grant {validate_package(pkg)} {validate_permission(perm)}"


def revoke_permission_cmd(pkg, perm):
    """构造 `pm revoke <pkg> <perm>`。"""
    return f"pm revoke {validate_package(pkg)} {validate_permission(perm)}"


def clear_cache_cmd(sdk):
    """`pm clear --cache` 需要 Android 11（SDK 30）+；不支持时返回空串。"""
    try:
        return "pm clear --cache" if int(sdk) >= 30 else ""
    except (TypeError, ValueError):
        return ""


def cache_paths(pkg):
    """返回应用私有缓存与外部缓存路径（包名先校验，防路径注入）。"""
    p = validate_package(pkg)
    return (f"/data/data/{p}/cache", f"/sdcard/Android/data/{p}/cache")


def parse_cache_kb(text):
    """解析 `du -sk` 输出首列 KB 数值；解析失败返回 None。"""
    m = _SIZE_RE.match(str(text or ""))
    return int(m.group(1)) if m else None


def format_size(kb):
    """KB → 人类可读字符串；None → '不可读'。"""
    if kb is None:
        return "不可读（需 root 或 debuggable）"
    if kb >= 1024 * 1024:
        return f"{kb / (1024 * 1024):.2f} GB"
    if kb >= 1024:
        return f"{kb / 1024:.1f} MB"
    return f"{kb} KB"


def read_cache_breakdown(adb, serial, pkg):
    """读取两项缓存大小；返回 {"private": kb|None, "external": kb|None}。"""
    paths = cache_paths(pkg)
    out = {}
    for key, path in zip(("private", "external"), paths):
        try:
            text = adb.shell_on(serial, f"du -sk {path}", timeout=15) or ""
        except Exception as exc:                      # noqa: BLE001
            log_warn("app_perms.cache", exc)
            text = ""
        out[key] = parse_cache_kb(text)
    return out


def cache_summary(cache):
    """缓存分项摘要文案（用于应用详情概要表）。"""
    if not cache:
        return "未读取"
    return (f"私有 {format_size(cache.get('private'))} · "
            f"外部 {format_size(cache.get('external'))}")
