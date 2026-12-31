# -*- coding: utf-8 -*-
"""异常治理单测：轻量日志与 CI 审计规则。"""
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tools"))

from tool_log import log_warn, set_log_path  # noqa: E402
import except_audit  # noqa: E402


class LogWarnTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "app.log"
        set_log_path(self.path)

    def tearDown(self):
        set_log_path(None)
        self.tmp.cleanup()

    def test_writes_tag_and_exception(self):
        log_warn("unit.test", ValueError("bad <value>"), "ctx")
        text = self.path.read_text(encoding="utf-8")
        self.assertIn("unit.test", text)
        self.assertIn("ValueError: bad <value>", text)
        self.assertIn("| ctx", text)

    def test_never_raises_on_unwritable_path(self):
        set_log_path(Path(self.tmp.name) / "missing_dir" / "x" / "app.log")
        # 目录不存在时 log_warn 会创建它；改成指向一个同名目录强制失败
        blocker = Path(self.tmp.name) / "blocker"
        blocker.mkdir(exist_ok=True)
        set_log_path(blocker)
        log_warn("unit.test", RuntimeError("ignored"))  # 不应抛错


class AuditTests(unittest.TestCase):
    def test_repo_src_has_zero_violations(self):
        total, issues = except_audit.check_file(ROOT / "src" / "tool_log.py")
        self.assertEqual(issues, [])
        overall = 0
        for p in sorted((ROOT / "src").rglob("*.py")):
            _, iss = except_audit.check_file(p)
            overall += len(iss)
        self.assertEqual(overall, 0)

    def test_detects_bare_and_silent_except(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "bad.py"
            p.write_text(
                "try:\n    pass\nexcept:\n    pass\n"
                "try:\n    pass\nexcept Exception:\n    pass\n"
                "try:\n    pass\nexcept Exception as exc:\n    log_warn('x', exc)\n",
                encoding="utf-8")
            total, issues = except_audit.check_file(p)
            self.assertEqual(total, 3)
            self.assertEqual(len(issues), 3)
            self.assertTrue(any("裸 except" in m for _, _, m in issues))
            self.assertTrue(any("绑定" in m for _, _, m in issues))
            self.assertTrue(any("静默吞错" in m for _, _, m in issues))

    def test_intentional_marker_allows_silent(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "ok.py"
            p.write_text(
                "try:\n    pass\nexcept Exception:  # intentional: 无副作用\n    pass\n",
                encoding="utf-8")
            total, issues = except_audit.check_file(p)
            self.assertEqual(total, 1)
            self.assertEqual(issues, [])


if __name__ == "__main__":
    unittest.main()
