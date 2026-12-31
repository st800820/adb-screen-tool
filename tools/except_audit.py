#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""异常治理审计（v1.21.0）：禁止裸 except 与静默吞掉的宽泛 except Exception。

规则（见 DECISIONS D-082）：
1. 禁止裸 `except:`（ruff E722 同时覆盖）。
2. 每个 `except Exception` / `except (..., Exception, ...)` 必须：
   - 绑定异常变量 `as exc`（或显式 `# intentional:` 标记豁免），且
   - 函数体内调用 `log_warn(...)` / `logging.*` / `logger.*`，或 `raise`，
     或在 except 行带 `# intentional:` 说明为何静默。

用法：python tools/except_audit.py [--root src]
"""
import argparse
import ast
import sys
from pathlib import Path


def is_broad(node):
    t = node.type
    if t is None:
        return "bare"
    names = [t] if isinstance(t, ast.Name) else (
        t.elts if isinstance(t, ast.Tuple) else [])
    if any(isinstance(n, ast.Name) and n.id == "Exception" for n in names):
        return "broad"
    return None


def has_log_or_raise(body):
    for n in body:
        if isinstance(n, ast.Raise):
            return True
        for sub in ast.walk(n):
            if isinstance(sub, ast.Call):
                fn = sub.func
                name = fn.attr if isinstance(fn, ast.Attribute) else (
                    fn.id if isinstance(fn, ast.Name) else "")
                if name in ("log_warn", "warning", "error", "exception", "info", "debug"):
                    return True
    return False


def check_file(path: Path):
    src = path.read_text(encoding="utf-8")
    lines = src.splitlines()
    tree = ast.parse(src, filename=str(path))
    issues = []
    total = 0
    for n in ast.walk(tree):
        if not isinstance(n, ast.ExceptHandler):
            continue
        kind = is_broad(n)
        if not kind:
            continue
        total += 1
        header = lines[n.lineno - 1] if n.lineno <= len(lines) else ""
        intentional = "# intentional:" in header
        if kind == "bare":
            issues.append((path, n.lineno, "裸 except 禁用"))
            continue
        if intentional:
            continue
        if not n.name:
            issues.append((path, n.lineno, "except Exception 必须绑定 as exc 或标 # intentional:"))
        if not has_log_or_raise(n.body):
            issues.append((path, n.lineno, "except Exception 静默吞错：需 log_warn / raise 或标 # intentional:"))
    return total, issues


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default="src")
    args = ap.parse_args()
    root = Path(args.root)
    total = 0
    issues = []
    for path in sorted(root.rglob("*.py")):
        t, iss = check_file(path)
        total += t
        issues.extend(iss)
    print(f"[except-audit] 宽泛/裸 except 总数 {total}，违规 {len(issues)}")
    for path, lineno, msg in issues[:40]:
        print(f"  {path}:{lineno} {msg}")
    if len(issues) > 40:
        print(f"  ... 其余 {len(issues) - 40} 条省略")
    return 1 if issues else 0


if __name__ == "__main__":
    sys.exit(main())
