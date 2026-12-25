# -*- coding: utf-8 -*-
"""系统工具集输出解析（wm size/density、动画缩放、默认桌面、已停用包）。"""


# ---------------------------------------------------------------- 系统工具集（v1.18.2）

def parse_wm_size(text: str) -> dict:
    """解析 `wm size` 输出 → {"physical": "1920x1080", "override": "1280x720"|""}。"""
    out = {"physical": "", "override": ""}
    for ln in (text or "").splitlines():
        s = ln.strip()
        low = s.lower()
        if low.startswith("physical size:"):
            out["physical"] = s.split(":", 1)[1].strip()
        elif low.startswith("override size:"):
            out["override"] = s.split(":", 1)[1].strip()
    return out


def parse_wm_density(text: str) -> dict:
    """解析 `wm density` 输出 → {"physical": "160", "override": ""}。"""
    out = {"physical": "", "override": ""}
    for ln in (text or "").splitlines():
        s = ln.strip()
        low = s.lower()
        if low.startswith("physical density:"):
            out["physical"] = s.split(":", 1)[1].strip()
        elif low.startswith("override density:"):
            out["override"] = s.split(":", 1)[1].strip()
    return out


def parse_disabled_packages(text: str) -> list:
    """解析 `pm list packages -d` → 已停用包名（排序去重）。"""
    out = set()
    for ln in (text or "").splitlines():
        s = ln.strip()
        if s.startswith("package:"):
            name = s.split(":", 1)[1].strip()
            if name:
                out.add(name)
    return sorted(out)


def parse_home_activities(text: str) -> list:
    """解析 `cmd package query-activities --brief … HOME` → 桌面组件列表。"""
    comps = []
    for ln in (text or "").splitlines():
        s = ln.strip()
        if "/" in s and " " not in s and not s.endswith(":"):
            if s not in comps:
                comps.append(s)
    return comps


def parse_resolve_component(text: str) -> str:
    """从 `cmd package resolve-activity --brief` 输出里取最后一个组件行。"""
    comp = ""
    for ln in (text or "").splitlines():
        s = ln.strip()
        if "/" in s and " " not in s and not s.endswith(":"):
            comp = s
    return comp


def fmt_anim_scale(value: str) -> str:
    """`settings get global *_animation_scale` 回显格式化：null → 1.0（默认）。"""
    s = (value or "").strip()
    if not s or s.lower() == "null":
        return "1.0（默认）"
    return s
