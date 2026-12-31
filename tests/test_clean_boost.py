# -*- coding: utf-8 -*-
"""清除加速原语单测（范围列明、默认安全项、逐项结果汇总）。"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import clean_boost  # noqa: E402


class FakeAdb:
    def __init__(self):
        self.calls = []

    def run(self, args, timeout=30):
        self.calls.append((args, timeout))
        cmd = " ".join(args)
        if "trim-caches" in cmd:
            return 0, "Freed 2048K\n", ""
        if "logcat" in cmd:
            return 0, "", ""
        return 0, "", ""

    def shell_on(self, serial, cmd, timeout=30):
        self.calls.append(([serial, cmd], timeout))
        if "dumpsys activity activities" in cmd:
            return "mResumedActivity: ActivityRecord{... u0 com.example.launcher/.Main t1}"
        if "pm list packages -3" in cmd:
            return "package:com.example.launcher\npackage:com.foo;id\npackage:com.example.app\n"
        return ""


class CleanBoostTests(unittest.TestCase):
    def test_default_keys_only_safe(self):
        self.assertEqual(clean_boost.DEFAULT_KEYS, {"trim_caches", "tool_tmp"})
        self.assertTrue(all(it["safe"] == (it["key"] in clean_boost.DEFAULT_KEYS)
                            for it in clean_boost.CLEAN_ITEMS))

    def test_freed_kb_parse(self):
        self.assertEqual(clean_boost._freed_kb_from("Freed 2048K"), 2048)
        self.assertEqual(clean_boost._freed_kb_from("Free 2MB"), 2048)
        self.assertEqual(clean_boost._freed_kb_from("no number"), 0)

    def test_run_defaults_and_skip_foreground_invalid_pkg(self):
        adb = FakeAdb()
        res = clean_boost.run_clean_boost(adb, "192.0.2.10:5555",
                                          ["trim_caches", "tool_tmp", "background_apps"])
        self.assertTrue(res["ok"])
        self.assertEqual(res["freed_kb"], 2048)
        self.assertEqual(len(res["items"]), 3)
        # 注入风格的包名 com.foo;id 被 PKG_RE 拒绝，前台 launcher 跳过
        forced = [c for c in adb.calls if "force-stop" in " ".join(c[0])]
        self.assertEqual(len(forced), 1)
        self.assertIn("com.example.app", " ".join(forced[0][0]))

    def test_unknown_keys_and_empty_rejected(self):
        adb = FakeAdb()
        self.assertFalse(clean_boost.run_clean_boost(adb, "s", [])["ok"])
        res = clean_boost.run_clean_boost(adb, "s", ["not_exist"])
        self.assertFalse(res["ok"])
        self.assertEqual(res["errors"], ["未选择任何清理项"])

    def test_item_failure_does_not_abort_others(self):
        class BrokenAdb(FakeAdb):
            def run(self, args, timeout=30):
                if "trim-caches" in " ".join(args):
                    return 1, "", "permission denied"
                return super().run(args, timeout)

        res = clean_boost.run_clean_boost(BrokenAdb(), "s", ["trim_caches", "tool_tmp"])
        self.assertFalse(res["ok"])
        self.assertEqual(len(res["items"]), 2)
        self.assertFalse(res["items"][0]["ok"])
        self.assertTrue(res["items"][1]["ok"])


if __name__ == "__main__":
    unittest.main()
