#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""本地复现 GitHub Actions 的 `test` job（与 .github/workflows/ci.yml 一一对应）。

步骤：
  1. python -m compileall -q src tests tools      语法编译检查
  2. python -m ruff check --select E4,E7,E9,F     静态检查（与 CI 一致）
  3. python tools/except_audit.py                  异常治理审计（禁止裸 except / 静默吞错）
  4. python -m unittest discover -s tests -v       单元测试
  5. python src/adbtool.py --render ...            离屏渲染 14 页 × 亮/暗（28 张）

与 CI 唯一的差别：CI 是干净检出、直接写 config.json；本地会先备份已有
config.json，临时写入 {startup_scan: false, auto_check_update: false}，结束后还原。

用法： python tools/ci_check.py
"""
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "temp" / "ci"
CFG = ROOT / "config.json"
MIN_PAGES = 28


def step(title: str, cmd) -> None:
    print(f"\n=== {title} ===")
    t0 = time.time()
    rc = subprocess.run(cmd, cwd=str(ROOT)).returncode
    print(f"--- {title}: rc={rc}（{time.time() - t0:.1f}s）")
    if rc != 0:
        sys.exit(rc)


def main() -> int:
    env = dict(os.environ, PYTHONUTF8="1", QT_QPA_PLATFORM="offscreen")
    os.environ.update(env)

    step("语法编译检查", [sys.executable, "-m", "compileall", "-q", "src", "tests", "tools"])
    step("静态检查（ruff）", [sys.executable, "-m", "ruff", "check",
                           "--select", "E4,E7,E9,F", "src", "tests", "tools"])
    step("异常治理审计", [sys.executable, "tools/except_audit.py"])
    step("单元测试", [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-v"])

    # 离屏渲染：临时配置（禁掉启动扫描/更新检查），结束后还原
    backup = CFG.read_bytes() if CFG.exists() else None
    try:
        CFG.write_text(json.dumps({"startup_scan": False, "auto_check_update": False}),
                       encoding="utf-8")
        if OUT.exists():
            shutil.rmtree(OUT)
        step("渲染 14 页（亮）", [sys.executable, "src/adbtool.py", "--render",
                                str(OUT / "light"), "--size", "1080x690"])
        step("渲染 14 页（暗）", [sys.executable, "src/adbtool.py", "--render",
                                str(OUT / "dark"), "--size", "1080x690", "--dark"])
    finally:
        if backup is None:
            CFG.unlink(missing_ok=True)
        else:
            CFG.write_bytes(backup)

    n = len(list((OUT / "light").glob("*.png"))) + len(list((OUT / "dark").glob("*.png")))
    print(f"\n渲染 PNG 数：{n}（期望 >= {MIN_PAGES}）")
    if n < MIN_PAGES:
        print("[X] 渲染页数不足")
        return 1
    print("[OK] 本地 CI 全过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
