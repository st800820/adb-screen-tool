# -*- coding: utf-8 -*-
"""AST/文本审计辅助：定位散装 QMessageBox.warning Yes/No 确认（E6 治理）。"""
from pathlib import Path


def split_args(s):
    """按顶层逗号分割实参（忽略字符串与括号内的逗号）。"""
    out, cur, depth, q, esc = [], [], 0, None, False
    for ch in s:
        if esc:
            cur.append(ch)
            esc = False
            continue
        if q:
            cur.append(ch)
            if ch == "\\":
                esc = True
            elif ch == q:
                q = None
            continue
        if ch in "\"'":
            q = ch
            cur.append(ch)
            continue
        if ch in "([{":
            depth += 1
            cur.append(ch)
            continue
        if ch in ")]}":
            depth -= 1
            cur.append(ch)
            continue
        if ch == "," and depth == 0:
            out.append("".join(cur).strip())
            cur = []
            continue
        cur.append(ch)
    if cur:
        out.append("".join(cur).strip())
    return out


def find_calls(src):
    """返回所有 Yes/No 类型 QMessageBox.warning 的 (start, end, args) 列表。"""
    key = "QMessageBox.warning("
    res, i = [], 0
    while True:
        i = src.find(key, i)
        if i < 0:
            break
        start = i + len(key)
        depth, q, esc, j = 1, None, False, start
        while j < len(src) and depth > 0:
            ch = src[j]
            if esc:
                esc = False
            elif q:
                if ch == "\\":
                    esc = True
                elif ch == q:
                    q = None
            elif ch in "\"'":
                q = ch
            elif ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
            j += 1
        args = split_args(src[start:j - 1])
        if len(args) == 5 and "QMessageBox.Yes" in args[3]:
            res.append((i, j, args))
        i = j
    return res


def scan(root: Path):
    """扫描目录，返回 {相对路径: 调用数}。"""
    found = {}
    for p in sorted(root.rglob("*.py")):
        if p.name == "confirm.py":
            continue
        hits = find_calls(p.read_text(encoding="utf-8"))
        if hits:
            found[str(p.relative_to(root))] = len(hits)
    return found


if __name__ == "__main__":
    hits = scan(Path(__file__).resolve().parents[1] / "src")
    print("散装确认弹窗：", hits or "0 处")
    raise SystemExit(1 if hits else 0)
