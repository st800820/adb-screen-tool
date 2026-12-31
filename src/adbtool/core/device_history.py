# -*- coding: utf-8 -*-
"""设备连接历史：别名、收藏与排序（v1.25）。

纯函数，兼容老配置中只有 serial / name / last 的条目；不读写 Config，
由调用方把结果写回 `cfg["known_devices"]`。
"""

import re
import time

MAX_HISTORY = 20
_ALIAS_BAD = re.compile(r'[\\/:*?"<>|\r\n\t]+')


def normalize_entry(entry):
    """规范化单条历史记录；非法返回 None。"""
    if not isinstance(entry, dict):
        return None
    serial = str(entry.get("serial") or "").strip()
    if not serial:
        return None
    alias = _ALIAS_BAD.sub("_", str(entry.get("alias") or ""))[:40].strip()
    return {
        "serial": serial,
        "name": str(entry.get("name") or serial)[:80],
        "last": str(entry.get("last") or "")[:32],
        "alias": alias,
        "favorite": bool(entry.get("favorite", False)),
    }


def normalize_list(items):
    """去重并规范化列表。"""
    out, seen = [], set()
    for it in items or []:
        e = normalize_entry(it)
        if e and e["serial"] not in seen:
            seen.add(e["serial"])
            out.append(e)
    return out


def sort_items(items):
    """收藏优先，其次最近连接时间倒序。"""
    return sorted(normalize_list(items),
                  key=lambda x: (x["favorite"], x["last"]), reverse=True)


def upsert(items, serial, name="", last=None):
    """新增/更新一条连接记录，保留已有别名与收藏状态。"""
    s = str(serial or "").strip()
    if not s:
        return sort_items(items)
    lst = normalize_list(items)
    old = next((x for x in lst if x["serial"] == s), {})
    entry = {
        "serial": s,
        "name": str(name or old.get("name") or s)[:80],
        "last": last or time.strftime("%Y-%m-%d %H:%M"),
        "alias": old.get("alias", ""),
        "favorite": old.get("favorite", False),
    }
    lst = [x for x in lst if x["serial"] != s]
    lst.insert(0, entry)
    return sort_items(lst)[:MAX_HISTORY]


def set_alias(items, serial, alias):
    """设置指定设备的别名；空串清除别名。"""
    s = str(serial or "").strip()
    lst = normalize_list(items)
    for e in lst:
        if e["serial"] == s:
            e["alias"] = _ALIAS_BAD.sub("_", str(alias or ""))[:40].strip()
            break
    return sort_items(lst)


def toggle_favorite(items, serial):
    """切换收藏状态；返回 (新列表, 是否收藏)。"""
    s = str(serial or "").strip()
    lst = normalize_list(items)
    now = False
    for e in lst:
        if e["serial"] == s:
            e["favorite"] = not e["favorite"]
            now = e["favorite"]
            break
    return sort_items(lst), now


def display_name(entry):
    """界面展示名：别名优先，否则设备名/serial。"""
    if not isinstance(entry, dict):
        return ""
    return str(entry.get("alias") or entry.get("name") or entry.get("serial") or "")


def labeled_name(entry):
    """带收藏星标的展示名。"""
    name = display_name(entry)
    return ("★ " if entry.get("favorite") else "") + name
