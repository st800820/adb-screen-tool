# -*- coding: utf-8 -*-
"""夜间回归自动化（v1.25）：离线全量检查 + 真机自检/录制严格校验。

用法：
  python tools/nightly_regression.py --out-dir output/nightly
  python tools/nightly_regression.py --device 192.168.76.113:5555 --device 985465d0
  python tools/nightly_regression.py --no-device        # 云端/无真机环境
  python tools/nightly_regression.py --quick            # 每设备只跑 check + 6s scrcpy 录制

结果写入 <out-dir>/report.json 与 <out-dir>/report.md；任一失败返回退出码 1。
不依赖 PySide6，可在普通 Python 环境运行（真机 CLI 调用仍使用本仓库的 Python）。
"""

import argparse
import datetime
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "temp"))


def _run(cmd, cwd=ROOT, timeout=300, env=None):
    """执行命令，返回 (ok, output_text, elapsed_sec)。"""
    t0 = time.monotonic()
    try:
        cp = subprocess.run(cmd, cwd=str(cwd), timeout=timeout, env=env,
                            capture_output=True, text=True, encoding="utf-8",
                            errors="replace")
        text = "\n".join((cp.stdout or "", cp.stderr or "")).strip()
        return cp.returncode == 0, text[-4000:], round(time.monotonic() - t0, 2)
    except subprocess.TimeoutExpired as exc:
        return False, f"超时（{timeout}s）：{exc}", round(time.monotonic() - t0, 2)
    except OSError as exc:
        return False, f"执行失败：{exc}", round(time.monotonic() - t0, 2)


def _adb_path():
    cand = ROOT / "temp" / "platform-tools" / "adb.exe"
    return str(cand) if cand.exists() else "adb"


def online_devices():
    """读取当前在线（state=device）的 serial 列表；失败返回空列表。"""
    ok, out, _ = _run([_adb_path(), "devices"], timeout=30)
    if not ok:
        return []
    devs = []
    for line in out.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[1] == "device":
            devs.append(parts[0])
    return devs


def offline_checks(py=None):
    """不依赖真机的全部工程检查。"""
    py = py or sys.executable
    steps = (
        ("compileall", [py, "-m", "compileall", "-q", "src", "tests", "tools"], 120),
        ("ruff", [py, "-m", "ruff", "check", "--select", "E4,E7,E9,F",
                  "src", "tests", "tools"], 120),
        ("except_audit", [py, "tools/except_audit.py"], 60),
        ("confirm_audit", [py, "tools/confirm_audit.py"], 60),
        ("unittest", [py, "-m", "unittest", "discover", "-s", "tests", "-q"], 300),
    )
    out = []
    for name, cmd, timeout in steps:
        ok, text, sec = _run(cmd, timeout=timeout)
        out.append({"name": name, "ok": ok, "seconds": sec, "detail": text[-600:]})
    return out


def render_checks(out_dir, py=None):
    """离屏渲染 14 页 × 亮/暗；单独列出便于定位渲染回归。"""
    py = py or sys.executable
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", PYTHONUTF8="1")
    light, dark = out_dir / "light", out_dir / "dark"
    ok1, t1, s1 = _run([py, "src/adbtool.py", "--render", str(light),
                        "--size", "1080x690"], timeout=180, env=env)
    ok2, t2, s2 = _run([py, "src/adbtool.py", "--render", str(dark),
                        "--size", "1080x690", "--dark"], timeout=180, env=env)
    n = len(list(light.glob("*.png"))) + len(list(dark.glob("*.png")))
    ok = ok1 and ok2 and n >= 28
    return [{"name": "render", "ok": ok, "seconds": round(s1 + s2, 2),
             "detail": f"png={n}（期望 >=28）\n{(t1 + t2)[-600:]}"}]


def strict_mp4_ok(path):
    """用严格解析器复核录制产物；解析器缺失时返回 False 并标明原因。"""
    checker = ROOT / "temp" / "strict_mp4_check.py"
    if not checker.exists():
        return False, "缺少 temp/strict_mp4_check.py"
    try:
        from strict_mp4_check import check_strict
        errors = check_strict(str(path))
        return (not errors), "strict OK" if not errors else "; ".join(errors[:3])
    except Exception as exc:                          # noqa: BLE001
        return False, f"严格校验异常：{exc}"


def device_checks(serial, py=None, quick=False, timeout=180):
    """单台真机：自检 --check --with-record、scrcpy 录制 + 严格 MP4 校验。"""
    py = py or sys.executable
    cli = str(ROOT / "src" / "adbtool.py")
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", PYTHONUTF8="1")
    out = []
    ok, text, sec = _run([py, cli, "--check", serial, "--with-record", "--quiet"],
                         timeout=timeout, env=env)
    out.append({"name": f"{serial}:check", "ok": ok, "seconds": sec,
                "detail": text[-600:]})
    if not quick:
        ok2, text2, sec2 = _run([py, cli, "--scrcpy-test", serial, "6", "mp4"],
                                timeout=timeout, env=env)
    else:
        ok2, text2, sec2 = _run([py, cli, "--scrcpy-test", serial, "3", "mp4"],
                                timeout=timeout, env=env)
    out.append({"name": f"{serial}:scrcpy_record", "ok": ok2, "seconds": sec2,
                "detail": text2[-600:]})
    if ok2:
        mp4 = ROOT / "temp" / "scrcpy_m2.mp4"
        if mp4.exists():
            sok, smsg = strict_mp4_ok(mp4)
            out.append({"name": f"{serial}:strict_mp4", "ok": sok, "seconds": 0,
                        "detail": smsg})
        else:
            out.append({"name": f"{serial}:strict_mp4", "ok": False, "seconds": 0,
                        "detail": "未找到录制产物 temp/scrcpy_m2.mp4"})
    return out


def write_reports(out_dir, results, devices, started, elapsed):
    """写 JSON 与 Markdown 报告。"""
    out_dir.mkdir(parents=True, exist_ok=True)
    ok_count = sum(1 for r in results if r["ok"])
    payload = {
        "started_at": started,
        "elapsed_seconds": round(elapsed, 2),
        "devices": devices,
        "total": len(results),
        "passed": ok_count,
        "failed": len(results) - ok_count,
        "results": results,
    }
    (out_dir / "report.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    lines = [
        "# 夜间回归报告", "",
        f"- 开始时间：{started}",
        f"- 总耗时：{payload['elapsed_seconds']} s",
        f"- 设备：{', '.join(devices) if devices else '（无真机，仅离线检查）'}",
        f"- 结果：**{ok_count}/{len(results)} 通过**", "",
        "| 检查项 | 结论 | 耗时(s) | 说明 |",
        "|---|---|---|---|",
    ]
    for r in results:
        detail = " ".join(str(r.get("detail", "")).split())[:160].replace("|", "\\|")
        lines.append(f"| {r['name']} | {'PASS' if r['ok'] else 'FAIL'} | "
                     f"{r['seconds']} | {detail} |")
    (out_dir / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return payload


def main(argv=None):
    ap = argparse.ArgumentParser(description="夜间回归（离线检查 + 真机自检与录制）")
    ap.add_argument("--device", action="append", default=[],
                    help="指定设备 serial（可多次；省略则自动读取在线设备）")
    ap.add_argument("--out-dir", default=str(ROOT / "output" / "nightly"))
    ap.add_argument("--no-device", action="store_true", help="只跑离线检查（云端 runner）")
    ap.add_argument("--quick", action="store_true", help="录制时长缩短到 3 秒")
    ap.add_argument("--timeout", type=int, default=180, help="单条真机命令超时秒数")
    ap.add_argument("--python", default=sys.executable, help="执行的 Python 解释器")
    args = ap.parse_args(argv)

    started = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    t0 = time.monotonic()
    out_dir = Path(args.out_dir)
    results = offline_checks(args.python) + render_checks(out_dir, args.python)
    devices = []
    if not args.no_device:
        devices = args.device or online_devices()
        for serial in devices:
            results += device_checks(serial, args.python, quick=args.quick,
                                     timeout=args.timeout)
    payload = write_reports(out_dir, results, devices, started, time.monotonic() - t0)
    print(f"夜间回归：{payload['passed']}/{payload['total']} 通过，"
          f"报告 → {out_dir / 'report.md'}")
    for r in results:
        if not r["ok"]:
            print(f"  [FAIL] {r['name']}: {' '.join(str(r['detail']).split())[:180]}")
    return 0 if payload["failed"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
