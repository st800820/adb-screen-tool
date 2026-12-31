# -*- coding: utf-8 -*-
"""清除加速（一键清理）原语：范围列明、逐项确认、结果汇总。

设计原则（与对标清单保持一致）：
- 所有清理项在 UI 上逐项列明，默认仅勾选安全项；高影响项须用户主动勾选并二次确认。
- 不触碰用户个人数据（短信/联系人/照片/应用私有数据库）。
- 每项独立 try/except，单项失败不影响其余项，结果逐条回报。
- 不调用会卡死 logd 的 `logcat -c`（除非用户显式勾选，且带 8 秒超时）。
"""
import re

from tool_log import log_warn

PKG_RE = re.compile(r"^[A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+)+$")
FOREGROUND_RE = re.compile(
    r"(?:mResumedActivity|topResumedActivity|ResumedActivity):[^\n]*?"
    r"\b([A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+)+)/[A-Za-z0-9_.$]+")

CLEAN_ITEMS = [
    {"key": "trim_caches", "label": "系统缓存（pm trim-caches）",
     "detail": "清理系统缓存分区，不删除应用私有数据", "safe": True},
    {"key": "tool_tmp", "label": "工具残留临时文件",
     "detail": "仅删除 /sdcard/_adbtool_* 与 /data/local/tmp/_adbtool_* 本工具残留", "safe": True},
    {"key": "sdcard_caches", "label": "应用外部缓存目录",
     "detail": "删除 /sdcard/Android/data/*/cache 下内容（应用启动时会自动重建）", "safe": False},
    {"key": "background_apps", "label": "后台第三方应用",
     "detail": "对第三方应用执行 am force-stop（跳过当前前台应用，最多 40 个）", "safe": False},
    {"key": "logcat_clear", "label": "清空 logcat 缓冲",
     "detail": "logcat -c（部分老 Android 6 盒子可能卡死 logd，谨慎勾选）", "safe": False},
]
ITEM_KEYS = {it["key"] for it in CLEAN_ITEMS}
DEFAULT_KEYS = {it["key"] for it in CLEAN_ITEMS if it["safe"]}


def _freed_kb_from(text: str) -> int:
    """从 `pm trim-caches` 输出解析释放量（如 `Freed 12345K` / `Free 12MB`）。"""
    m = re.search(r"Freed?\s+(\d+(?:\.\d+)?)\s*([KMG]?)B?", text or "", re.I)
    if not m:
        return 0
    val = float(m.group(1))
    unit = m.group(2).upper()
    return int(val * (1024 if unit == "M" else 1024 * 1024 if unit == "G" else 1))


def _foreground_package(adb, serial: str) -> str:
    """取当前前台包名，失败返回空字符串（不臆断）。"""
    try:
        out = adb.shell_on(serial, "dumpsys activity activities", timeout=20)
        m = FOREGROUND_RE.search(out or "")
        return m.group(1) if m else ""
    except Exception as exc:  # noqa: BLE001
        log_warn("clean_boost", exc)
        return ""


def _third_party_packages(adb, serial: str, limit: int = 40):
    try:
        out = adb.shell_on(serial, "pm list packages -3", timeout=30)
    except Exception as exc:  # noqa: BLE001
        log_warn("clean_boost", exc)
        return []
    pkgs = []
    for line in (out or "").splitlines():
        p = line.strip().removeprefix("package:").strip()
        if PKG_RE.match(p) and p not in pkgs:
            pkgs.append(p)
    return pkgs[:limit]


def run_clean_boost(adb, serial: str, keys, on_step=None):
    """执行所选清理项，返回 {ok, items, freed_kb, errors}。

    on_step(label) 可选回调，便于 UI 实时显示当前步骤。
    """
    selected = [k for k in keys if k in ITEM_KEYS]
    results = []
    errors = []
    freed_kb = 0
    if not selected:
        return {"ok": False, "items": [], "freed_kb": 0, "errors": ["未选择任何清理项"]}

    for key in selected:
        item = next(it for it in CLEAN_ITEMS if it["key"] == key)
        detail = ""
        try:
            if on_step:
                on_step(item["label"])
            if key == "trim_caches":
                rc, out, err = adb.run(["-s", serial, "shell", "pm", "trim-caches", "999G"],
                                       timeout=60)
                text = (out or "") + (err or "")
                if rc != 0:
                    raise RuntimeError((err or out or "pm trim-caches 失败").strip()[:160])
                freed_kb += _freed_kb_from(text)
                detail = text.strip()[:160] or "已执行 pm trim-caches"
            elif key == "tool_tmp":
                out = adb.shell_on(
                    serial, "rm -f /sdcard/_adbtool_* /data/local/tmp/_adbtool_*", timeout=30)
                detail = (out or "已清理本工具残留临时文件").strip()[:160]
            elif key == "sdcard_caches":
                out = adb.shell_on(
                    serial, "rm -rf /sdcard/Android/data/*/cache/*", timeout=60)
                detail = (out or "已清理应用外部缓存目录").strip()[:160]
            elif key == "background_apps":
                fg = _foreground_package(adb, serial)
                pkgs = [p for p in _third_party_packages(adb, serial) if p != fg]
                stopped = 0
                for pkg in pkgs:
                    try:
                        rc, _o, e = adb.run(["-s", serial, "shell", "am", "force-stop", pkg],
                                            timeout=15)
                        if rc == 0:
                            stopped += 1
                    except Exception as exc:  # noqa: BLE001
                        log_warn("clean_boost", exc)
                detail = f"已停止 {stopped}/{len(pkgs)} 个后台第三方应用" + (
                    f"（跳过前台 {fg}）" if fg else "")
            elif key == "logcat_clear":
                rc, _o, e = adb.run(["-s", serial, "shell", "logcat", "-c"], timeout=8)
                if rc != 0:
                    raise RuntimeError((e or "logcat -c 失败").strip()[:160])
                detail = "已清空 logcat 缓冲"
            results.append({"key": key, "label": item["label"], "ok": True, "detail": detail})
        except Exception as exc:  # noqa: BLE001
            log_warn("clean_boost", exc)
            msg = str(exc)
            errors.append(f"{item['label']}：{msg}")
            results.append({"key": key, "label": item["label"], "ok": False, "detail": msg})
    return {
        "ok": not errors,
        "items": results,
        "freed_kb": freed_kb,
        "errors": errors,
    }
