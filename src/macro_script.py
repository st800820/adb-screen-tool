# -*- coding: utf-8 -*-
"""自动化脚本模型（v1.19，v1.25 增强）：步骤校验、描述、JSON 导入导出、后台执行器。

纯 Python 无 Qt 依赖，便于单元测试与在 exe 中复用。

脚本级变量（v1.25）
-------------------
`{"name": "...", "vars": {"pkg": "com.example.app"}, "steps": [...]}`
步骤中任意字符串字段可用 `${var}` 引用变量；`setvar` 步骤可在运行时改写变量。
变量名须匹配 `[A-Za-z_][A-Za-z0-9_]*`，未定义变量会明确报错，不静默留空。

步骤类型（op）
--------------
key         按键     {"op": "key", "code": "DPAD_DOWN", "gap": 250}
text        输入文本 {"op": "text", "text": "hello"}
wait        等待     {"op": "wait", "ms": 1000}
tap         点击     {"op": "tap", "x": 100, "y": 200}
swipe       滑动     {"op": "swipe", "x1": 0, "y1": 0, "x2": 0, "y2": 0, "ms": 300}
launch      启动应用 {"op": "launch", "pkg": "com.example.app"}
screenshot  截屏     {"op": "screenshot", "name": "step1"}
condition   条件等待 {"op": "condition", "check": "activity_contains", "value": "com.foo",
                      "timeout_ms": 5000, "interval_ms": 500, "on_timeout": "abort"}
setvar      设置变量 {"op": "setvar", "name": "idx", "value": "1"}
loop        循环重试 {"op": "loop", "times": 3, "retry": 1, "on_fail": "abort",
                      "steps": [{"op": "tap", "x": 100, "y": 200}]}

执行器 `run_script` 在调用线程中同步执行（GUI 通过 Worker 线程池调用），
每步通过 `log` 回调上报事件；`stop_event`（threading.Event）可在等待中随时中止。
"""

from tool_log import log_warn
import json
import re
import time

from pathlib import Path

MAX_STEPS = 1000
MAX_LOOP_STEPS = 50
MAX_VARS = 40

KEY_RE = re.compile(r"^[A-Za-z0-9_]+$")
PKG_RE = re.compile(r"^[A-Za-z0-9_]+(\.[A-Za-z0-9_]+)+$")
VAR_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
VAR_REF_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")
# 文件名里不允许出现的字符（Windows 规则 + 空白）
_BAD_NAME_RE = re.compile(r'[\\/:*?"<>|\s]+')

OP_LABELS = {
    "key": "按键",
    "text": "输入文本",
    "wait": "等待",
    "tap": "点击",
    "swipe": "滑动",
    "launch": "启动应用",
    "screenshot": "截屏",
    "condition": "条件等待",
    "setvar": "设置变量",
    "loop": "循环 / 重试",
}

CONDITION_CHECKS = (
    ("activity_contains", "前台 Activity 包含"),
    ("package_running", "应用进程在运行"),
    ("text_visible", "屏幕出现文本（uiautomator）"),
    ("text_not_visible", "屏幕未出现文本（uiautomator）"),
)

CONDITION_LABELS = dict(CONDITION_CHECKS)


class ScriptError(Exception):
    """脚本校验或执行失败。"""


def _clamp_int(val, lo, hi, default=0):
    try:
        n = int(val)
    except (TypeError, ValueError):
        n = default
    return max(lo, min(hi, n))


def _clean_name(text, default="未命名脚本"):
    s = str(text or "").strip()
    return s[:60] or default


def shell_quote(arg):
    """把参数包成设备端 /system/bin/sh 的单个字面量（单引号 + '\\'' 转义）。

    v1.19.1：旧实现只把空格换成 %s、单引号换成 \\'，`; & | $() \\` > <` 全部留给
    设备端 shell 解释（实测 `abc; echo PWNED > /sdcard/x` 会真的执行）。单引号内
    除单引号本身外没有任何元字符，单引号用 '\\'' 拼接即可安全传递任意文本。
    """
    return "'" + str(arg).replace("'", "'\\''") + "'"


def normalize_vars(raw):
    """校验脚本级变量表（v1.25）；非法抛 ScriptError。"""
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise ScriptError("变量表（vars）必须是对象")
    if len(raw) > MAX_VARS:
        raise ScriptError(f"变量过多（{len(raw)} > {MAX_VARS}）")
    out = {}
    for k, v in raw.items():
        name = str(k or "").strip()
        if not VAR_RE.match(name):
            raise ScriptError(f"变量名不合法：{name or '（空）'}（应为字母/下划线开头）")
        s = str(v if v is not None else "")
        if len(s) > 200 or any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in s):
            raise ScriptError(f"变量 {name} 的值不合法（最多 200 字符且不含控制字符）")
        out[name] = s
    return out


def normalize_step(step, index=0, depth=0):
    """校验并规范化单个步骤；非法抛 ScriptError（带步骤序号）。"""
    where = f"第 {index + 1} 步"
    if not isinstance(step, dict):
        raise ScriptError(f"{where}：步骤必须是对象")
    op = str(step.get("op") or "").strip().lower()
    if op not in OP_LABELS:
        raise ScriptError(f"{where}：未知步骤类型 {op or '（空）'}")
    if op == "key":
        code = str(step.get("code") or "").strip()
        # 允许单个 ${var} 占位符；展开后仍会再走一次 normalize_step 校验
        if not code or (not KEY_RE.match(code) and not VAR_REF_RE.fullmatch(code)):
            raise ScriptError(f"{where}：按键码不合法（应为 DPAD_DOWN / ENTER / 26 这类）")
        is_ref = bool(VAR_REF_RE.fullmatch(code))
        norm_code = code if (code.isdigit() or is_ref) else code.upper()
        return {"op": "key", "code": norm_code,
                "gap": _clamp_int(step.get("gap", 250), 0, 60000, 250)}
    if op == "text":
        text = str(step.get("text") or "")
        if not text:
            raise ScriptError(f"{where}：输入文本不能为空")
        if len(text) > 500:
            raise ScriptError(f"{where}：输入文本过长（最多 500 字符）")
        if any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in text):
            raise ScriptError(f"{where}：输入文本不能包含换行/制表符等控制字符")
        return {"op": "text", "text": text}
    if op == "wait":
        ms = _clamp_int(step.get("ms", 0), 0, 3_600_000, 0)
        if ms <= 0:
            raise ScriptError(f"{where}：等待毫秒数必须大于 0")
        return {"op": "wait", "ms": ms}
    if op == "tap":
        return {"op": "tap",
                "x": _clamp_int(step.get("x", 0), 0, 100000, 0),
                "y": _clamp_int(step.get("y", 0), 0, 100000, 0)}
    if op == "swipe":
        ms = _clamp_int(step.get("ms", 300), 10, 60000, 300)
        return {"op": "swipe",
                "x1": _clamp_int(step.get("x1", 0), 0, 100000, 0),
                "y1": _clamp_int(step.get("y1", 0), 0, 100000, 0),
                "x2": _clamp_int(step.get("x2", 0), 0, 100000, 0),
                "y2": _clamp_int(step.get("y2", 0), 0, 100000, 0),
                "ms": ms}
    if op == "launch":
        pkg = str(step.get("pkg") or "").strip()
        if not (PKG_RE.match(pkg) or VAR_REF_RE.fullmatch(pkg)):
            raise ScriptError(f"{where}：包名不合法（例如 com.example.app）")
        return {"op": "launch", "pkg": pkg}
    if op == "screenshot":
        name = _BAD_NAME_RE.sub("_", str(step.get("name") or "").strip())[:40]
        return {"op": "screenshot", "name": name}
    if op == "setvar":
        name = str(step.get("name") or "").strip()
        if not VAR_RE.match(name):
            raise ScriptError(f"{where}：变量名不合法（应为字母/下划线开头）")
        value = str(step.get("value") or "")
        if len(value) > 200 or any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in value):
            raise ScriptError(f"{where}：变量值不合法（最多 200 字符且不含控制字符）")
        return {"op": "setvar", "name": name, "value": value}
    if op == "loop":
        if depth >= 1:
            raise ScriptError(f"{where}：循环不支持嵌套")
        body = step.get("steps")
        if not isinstance(body, list) or not body:
            raise ScriptError(f"{where}：循环体 steps 不能为空")
        if len(body) > MAX_LOOP_STEPS:
            raise ScriptError(f"{where}：循环步骤过多（{len(body)} > {MAX_LOOP_STEPS}）")
        sub = [normalize_step(s, i, depth + 1) for i, s in enumerate(body)]
        on_fail = str(step.get("on_fail") or "abort").strip().lower()
        if on_fail not in ("abort", "continue", "break"):
            raise ScriptError(f"{where}：未知循环失败处理 {on_fail}")
        return {"op": "loop",
                "times": _clamp_int(step.get("times", 1), 1, 100, 1),
                "retry": _clamp_int(step.get("retry", 0), 0, 5, 0),
                "on_fail": on_fail, "steps": sub}
    # condition
    check = str(step.get("check") or "activity_contains").strip().lower()
    if check not in CONDITION_LABELS:
        raise ScriptError(f"{where}：未知条件类型 {check}")
    value = str(step.get("value") or "").strip()
    if not value:
        raise ScriptError(f"{where}：条件值不能为空")
    if check == "package_running" and not (PKG_RE.match(value)
                                           or VAR_REF_RE.fullmatch(value)):
        raise ScriptError(f"{where}：条件包名不合法（例如 com.example.app）")
    on_timeout = str(step.get("on_timeout") or "abort").strip().lower()
    if on_timeout not in ("abort", "continue"):
        on_timeout = "abort"
    return {"op": "condition", "check": check, "value": value[:200],
            "timeout_ms": _clamp_int(step.get("timeout_ms", 5000), 0, 600000, 5000),
            "interval_ms": _clamp_int(step.get("interval_ms", 500), 50, 10000, 500),
            "on_timeout": on_timeout}


def normalize_script(data, name=None):
    """校验整个脚本，返回 {"name", "steps"}；非法抛 ScriptError。"""
    if not isinstance(data, dict):
        raise ScriptError("脚本必须是 JSON 对象")
    raw_steps = data.get("steps")
    if not isinstance(raw_steps, list) or not raw_steps:
        raise ScriptError("脚本没有步骤（steps 为空）")
    if len(raw_steps) > MAX_STEPS:
        raise ScriptError(f"脚本步骤过多（{len(raw_steps)} > {MAX_STEPS}）")
    steps = [normalize_step(s, i) for i, s in enumerate(raw_steps)]
    out = {"name": _clean_name(name if name is not None else data.get("name")),
           "steps": steps}
    variables = normalize_vars(data.get("vars"))
    if variables:
        out["vars"] = variables
    return out


def describe_step(step):
    """单步中文摘要（表格/日志用）。"""
    op = step.get("op")
    if op == "key":
        gap = step.get("gap", 250)
        return f"按键 {step.get('code', '')}" + (f" · 间隔 {gap} ms" if gap else "")
    if op == "text":
        return f"输入文本「{step.get('text', '')}」"
    if op == "wait":
        return f"等待 {step.get('ms', 0)} ms"
    if op == "tap":
        return f"点击 ({step.get('x', 0)}, {step.get('y', 0)})"
    if op == "swipe":
        return (f"滑动 ({step.get('x1', 0)}, {step.get('y1', 0)}) → "
                f"({step.get('x2', 0)}, {step.get('y2', 0)}) · {step.get('ms', 300)} ms")
    if op == "launch":
        return f"启动应用 {step.get('pkg', '')}"
    if op == "screenshot":
        return f"截屏保存 {step.get('name') or '（自动命名）'}"
    if op == "condition":
        label = CONDITION_LABELS.get(step.get("check"), step.get("check", ""))
        tail = "超时中止" if step.get("on_timeout", "abort") == "abort" else "超时继续"
        return (f"条件：{label} = {step.get('value', '')} · "
                f"最长 {step.get('timeout_ms', 0)} ms · {tail}")
    if op == "setvar":
        return f"设置变量 {step.get('name', '')} = {step.get('value', '')}"
    if op == "loop":
        tail = {"abort": "失败中止", "continue": "失败继续", "break": "失败跳出"}.get(
            step.get("on_fail", "abort"), "失败中止")
        return (f"循环 {step.get('times', 1)} 次 · 重试 {step.get('retry', 0)} 次 · "
                f"{tail} · {len(step.get('steps') or [])} 个子步骤")
    return str(op)


def step_type_label(step):
    return OP_LABELS.get(step.get("op"), str(step.get("op", "")))


# ---------------------------------------------------------------- JSON 导入导出

def dumps_script(script):
    """导出单个脚本为 JSON 文本。"""
    s = normalize_script(script)
    return json.dumps(s, ensure_ascii=False, indent=2)


def loads_scripts(text):
    """解析导入文本，返回脚本列表（支持单个脚本 / 脚本数组 / {"scripts": [...]}）。"""
    try:
        obj = json.loads(text)
    except Exception as exc:
        raise ScriptError(f"不是合法 JSON：{exc}")
    if isinstance(obj, dict) and isinstance(obj.get("scripts"), list):
        obj = obj["scripts"]
    if isinstance(obj, dict):
        obj = [obj]
    if not isinstance(obj, list) or not obj:
        raise ScriptError("文件中没有脚本")
    out = []
    for i, item in enumerate(obj):
        try:
            out.append(normalize_script(item))
        except ScriptError as exc:
            raise ScriptError(f"第 {i + 1} 个脚本：{exc}")
    return out


def scripts_from_legacy_macros(macros):
    """把旧版按键宏（key_macros）转成脚本格式，便于首次升级时迁移。"""
    out = []
    for m in macros or []:
        if not isinstance(m, dict) or not m.get("steps"):
            continue
        steps = []
        for st in m["steps"]:
            if not isinstance(st, dict) or not st.get("code"):
                continue
            steps.append({"op": "key", "code": str(st["code"]),
                          "gap": _clamp_int(st.get("gap", 250), 0, 60000, 250)})
        if steps:
            out.append({"name": _clean_name(m.get("name"), f"宏 {len(out) + 1}"),
                        "steps": steps})
    return out


# ---------------------------------------------------------------- 设备侧原语

def screencap_png(adb, serial, timeout=40):
    """exec-out 直出 PNG 字节流；失败返回 b""。"""
    try:
        rc, out, _err = adb.run(["-s", serial, "exec-out", "screencap", "-p"],
                                timeout=timeout, binary=True)
    except Exception as exc:
        log_warn("macro_script", exc)
        return b""
    return out if rc == 0 and out[:4] == b"\x89PNG" else b""


def package_running(adb, serial, pkg):
    """应用进程是否在运行：先 pidof，取不到再退回 ps 扫描（老设备无 pidof）。"""
    if not pkg or not PKG_RE.match(str(pkg)):
        # 纵深防御：包名会拼进设备端 shell 命令，不合法直接按未运行处理
        return False
    out = ""
    try:
        out = adb.shell_on(serial, f"pidof {pkg}", timeout=10) or ""
    except Exception as exc:
        log_warn("macro_script", exc)
        out = ""
    s = out.strip()
    if s and "not found" not in s.lower() and "no such" not in s.lower():
        # pidof 正常输出是空格分隔的 PID 列表
        if any(tok.isdigit() for tok in s.split()):
            return True
    try:
        ps = adb.shell_on(serial, "ps", timeout=10) or ""
    except Exception as exc:
        log_warn("macro_script", exc)
        ps = ""
    lines = ps.splitlines()
    for line in lines[1:] if len(lines) > 1 else lines:
        parts = line.split()
        if not parts:
            continue
        name = parts[-1]
        if name == pkg or name.startswith(pkg + ":"):
            return True
    return False


UI_DUMP_REMOTE = "/sdcard/adbtool_ui.xml"


def text_visible(adb, serial, value):
    """界面层级（uiautomator dump）里是否出现指定文本；任何异常按未出现处理。

    v1.19.1：dump 前先删旧文件，dump 报错立即判 False，且要求读到的是
    <hierarchy> 文档 —— 旧实现 dump 失败时仍 cat 上一次的残留 XML，会把
    旧界面里的文本误判为「已出现」。
    """
    if not value:
        return False
    try:
        adb.shell_on(serial, f"rm -f {UI_DUMP_REMOTE}", timeout=10)
        out = adb.shell_on(serial, f"uiautomator dump {UI_DUMP_REMOTE}", timeout=25) or ""
        low = out.lower()
        if "dumped to" not in low and "error" in low:
            return False
        xml = adb.shell_on(serial, f"cat {UI_DUMP_REMOTE}", timeout=20) or ""
    except Exception as exc:
        log_warn("macro_script", exc)
        return False
    if "<hierarchy" not in xml:
        return False
    return value in xml


def check_condition(adb, serial, check, value):
    """条件检查一次：activity_contains / package_running / text_visible。"""
    if check == "activity_contains":
        try:
            pkg, act = adb.foreground_activity(serial)
        except Exception as exc:
            log_warn("macro_script", exc)
            return False
        hay = f"{pkg}/{act}"
        return bool(value) and value.lower() in hay.lower()
    if check == "package_running":
        return package_running(adb, serial, value)
    if check == "text_visible":
        return text_visible(adb, serial, value)
    if check == "text_not_visible":
        return not text_visible(adb, serial, value)
    return False


# ---------------------------------------------------------------- 执行器

def _sleep_ms(ms, stop_event, sleep):
    """分片睡眠，期间响应停止信号；返回 True 表示正常睡完，False 表示被中止。"""
    remain = max(0, int(ms)) / 1000.0
    while remain > 0:
        if stop_event is not None and stop_event.is_set():
            return False
        chunk = min(remain, 0.05)
        sleep(chunk)
        remain -= chunk
    return not (stop_event is not None and stop_event.is_set())


def _safe_stem(name, fallback):
    s = _BAD_NAME_RE.sub("_", str(name or "").strip())[:40]
    return s or fallback


def resolve_step(step, variables):
    """展开步骤字符串字段中的 `${var}` 引用（v1.25）；未定义变量明确报错。"""
    def _sub(match):
        name = match.group(1)
        if name not in variables:
            raise ScriptError(f"未定义变量：{name}")
        return variables[name]

    out = {}
    for k, v in step.items():
        out[k] = VAR_REF_RE.sub(_sub, v) if isinstance(v, str) else v
    return out


def run_script(adb, script, serial, *, stop_event=None, log=None,
               screenshot_dir=None, sleep=time.sleep, clock=time.monotonic):
    """同步执行脚本；返回 {"ok", "executed", "total", "error", "stopped", "screenshots"}。

    log(event: dict) 事件：type = start / step_start / step_done / step_fail / info / done，
    附带 index、op、detail、total 等字段。
    """
    # 纵深防御：无论调用方是否已校验，入口统一重新 normalize（拒绝非法包名/控制字符等）
    try:
        script = normalize_script(script)
    except ScriptError as exc:
        raw_steps = script.get("steps") if isinstance(script, dict) else None
        return {"ok": False, "executed": 0,
                "total": len(raw_steps) if isinstance(raw_steps, list) else 0,
                "error": str(exc), "stopped": False, "screenshots": []}
    steps = script.get("steps") or []
    total = len(steps)
    shots = []
    executed = 0

    def emit(kind, index=-1, detail="", **extra):
        if log is None:
            return
        ev = {"type": kind, "index": index, "detail": detail, "total": total}
        ev.update(extra)
        try:
            log(ev)
        except Exception as exc:
            log_warn("macro_script", exc)

    def result(ok, error="", stopped=False):
        return {"ok": ok, "executed": executed, "total": total, "error": error,
                "stopped": stopped, "screenshots": shots}

    def stopped_now():
        return stop_event is not None and stop_event.is_set()

    variables = dict(script.get("vars") or {})

    def _run_steps(steps_to_run, offset=0):
        """执行一层步骤；返回 (ok, error, stopped)。"""
        nonlocal executed
        for j, raw_step in enumerate(steps_to_run):
            i = offset + j
            if stopped_now():
                return False, "已手动停止", True
            try:
                # 纵深防御：变量展开后重新校验，防止变量值注入非法按键/包名/控制字符
                step = normalize_step(resolve_step(raw_step, variables), 0)
            except ScriptError as exc:
                emit("step_fail", i, str(exc), op=str(raw_step.get("op", "")))
                return False, str(exc), False
            op = step.get("op", "")
            desc = describe_step(step)
            emit("step_start", i, desc, op=op)
            try:
                if op == "key":
                    adb.shell_on(serial, f"input keyevent {step['code']}", timeout=15)
                    gap = int(step.get("gap", 250) or 0)
                    if gap and not _sleep_ms(gap, stop_event, sleep):
                        return False, "已手动停止", True
                elif op == "text":
                    # input text 把 %s 当空格；单引号包裹交给 shell 时元字符全部字面量传递
                    safe = step["text"].replace(" ", "%s")
                    adb.shell_on(serial, f"input text {shell_quote(safe)}", timeout=20)
                elif op == "wait":
                    if not _sleep_ms(step["ms"], stop_event, sleep):
                        return False, "已手动停止", True
                elif op == "tap":
                    adb.shell_on(serial, f"input tap {step['x']} {step['y']}", timeout=15)
                elif op == "swipe":
                    adb.shell_on(
                        serial,
                        f"input swipe {step['x1']} {step['y1']} {step['x2']} {step['y2']} "
                        f"{step.get('ms', 300)}", timeout=20)
                elif op == "launch":
                    out = adb.shell_on(
                        serial,
                        f"monkey -p {step['pkg']} -c android.intent.category.LAUNCHER 1",
                        timeout=25) or ""
                    if "injected" not in out.lower():
                        raise ScriptError(f"启动失败：{(out.strip() or '无输出')[:100]}")
                elif op == "screenshot":
                    if not screenshot_dir:
                        raise ScriptError("未指定截屏保存目录")
                    data = screencap_png(adb, serial)
                    if data[:4] != b"\x89PNG":
                        raise ScriptError("截屏失败（设备可能息屏或未授权）")
                    folder = Path(screenshot_dir)
                    folder.mkdir(parents=True, exist_ok=True)
                    stem = _safe_stem(step.get("name"), f"step{i + 1:02d}")
                    stamp = time.strftime("%Y%m%d_%H%M%S")
                    target = folder / f"{stem}_{stamp}.png"
                    n = 1
                    while target.exists():
                        target = folder / f"{stem}_{stamp}_{n}.png"
                        n += 1
                    target.write_bytes(data)
                    shots.append(str(target))
                    emit("info", i, f"已保存 {target.name}")
                elif op == "setvar":
                    variables[step["name"]] = step["value"]
                elif op == "loop":
                    body = step["steps"]
                    times = int(step.get("times", 1))
                    retry = int(step.get("retry", 0))
                    on_fail = step.get("on_fail", "abort")
                    for rnd in range(1, times + 1):
                        ok_r, err_r, stopped_r = _run_steps(body, offset=i)
                        if stopped_r:
                            return False, "已手动停止", True
                        attempt = 0
                        while not ok_r and attempt < retry:
                            attempt += 1
                            emit("info", i, f"循环第 {rnd}/{times} 轮失败，重试 {attempt}/{retry}：{err_r}")
                            ok_r, err_r, stopped_r = _run_steps(body, offset=i)
                            if stopped_r:
                                return False, "已手动停止", True
                        if not ok_r:
                            if on_fail == "abort":
                                raise ScriptError(f"循环第 {rnd}/{times} 轮失败：{err_r}")
                            if on_fail == "break":
                                emit("info", i, f"循环第 {rnd}/{times} 轮失败，按设置跳出：{err_r}")
                                break
                            emit("info", i, f"循环第 {rnd}/{times} 轮失败，按设置继续：{err_r}")
                elif op == "condition":
                    check = step.get("check", "")
                    value = step.get("value", "")
                    timeout_s = int(step.get("timeout_ms", 5000)) / 1000.0
                    interval_ms = int(step.get("interval_ms", 500))
                    deadline = clock() + timeout_s
                    while True:
                        if stopped_now():
                            return False, "已手动停止", True
                        if check_condition(adb, serial, check, value):
                            break
                        remain = deadline - clock()
                        if remain <= 0:
                            if step.get("on_timeout", "abort") == "continue":
                                emit("info", i, f"条件超时，按设置继续：{value}")
                                break
                            label = CONDITION_LABELS.get(check, check)
                            raise ScriptError(
                                f"条件等待超时（{step.get('timeout_ms', 0)} ms）：{label} = {value}")
                        if not _sleep_ms(min(interval_ms, max(1, int(remain * 1000))),
                                         stop_event, sleep):
                            return False, "已手动停止", True
                else:
                    raise ScriptError(f"未知步骤类型 {op}")
            except ScriptError as exc:
                emit("step_fail", i, str(exc), op=op)
                return False, str(exc), False
            except Exception as exc:                  # noqa: BLE001
                log_warn("macro_script", exc)
                msg = f"执行失败：{exc}"
                emit("step_fail", i, msg, op=op)
                return False, msg, False
            executed += 1
            emit("step_done", i, desc, op=op)
        return True, "", False

    emit("start", detail=script.get("name", ""))
    ok, err, stopped = _run_steps(steps)
    if stopped:
        emit("done", detail="已停止", ok=False)
        return result(False, "已手动停止", stopped=True)
    if not ok:
        emit("done", detail=err, ok=False)
        return result(False, err)
    emit("done", detail="完成", ok=True)
    return result(True)
