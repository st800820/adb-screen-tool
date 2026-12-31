# -*- coding: utf-8 -*-
"""v1.25 六项 P1 增强的单元测试：脚本 / 批量 / 权限缓存 / 历史 / 夜间回归。"""

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tools"))

import macro_script as ms                    # noqa: E402
import batch_ops                             # noqa: E402
from adbtool.core import app_perms           # noqa: E402
from adbtool.core import device_history      # noqa: E402
import nightly_regression as nr              # noqa: E402


class FakeAdb:
    def __init__(self, shell_resp=None, run_resp=None):
        self.cmds = []
        self.shell_resp = shell_resp or {}
        self.run_resp = run_resp or {}
        self.screen_xml = '<hierarchy><node text="设置"/></hierarchy>'
        self.foreground = ("com.foo", "com.foo.MainActivity")
        self.launch_ok = True

    def shell_on(self, serial, cmd, timeout=30):
        self.cmds.append((serial, cmd))
        if cmd.startswith("rm -f "):
            return "removed"
        if cmd.startswith("uiautomator dump"):
            return "UI hierchary dumped to: /sdcard/adbtool_ui.xml"
        if cmd.startswith("cat /sdcard/adbtool_ui.xml"):
            return self.screen_xml
        if cmd.startswith("monkey "):
            return "Events injected: 1" if self.launch_ok else "No activities found"
        return self.shell_resp.get(cmd, "")

    def run(self, args, timeout=30, binary=False):
        serial = args[1] if args and args[0] == "-s" else ""
        cmd = " ".join(args[2:]) if args and args[0] == "-s" else " ".join(args)
        if cmd.startswith("shell "):
            cmd = cmd[6:]
        self.cmds.append((serial, cmd))
        return self.run_resp.get(cmd, (0, "Success", ""))

    def foreground_activity(self, serial=""):
        return self.foreground


class ScriptEnhancementTests(unittest.TestCase):
    def test_text_not_visible_condition(self):
        adb = FakeAdb()
        self.assertTrue(ms.check_condition(adb, "S", "text_not_visible", "不存在"))
        self.assertFalse(ms.check_condition(adb, "S", "text_not_visible", "设置"))
        s = ms.normalize_script({"steps": [
            {"op": "condition", "check": "text_not_visible", "value": "不存在",
             "timeout_ms": 0, "on_timeout": "abort"}]})
        self.assertTrue(ms.run_script(adb, s, "S")["ok"])

    def test_vars_and_setvar(self):
        adb = FakeAdb()
        s = ms.normalize_script({
            "name": "变量流程", "vars": {"who": "HOME", "pkg": "com.foo"},
            "steps": [
                {"op": "key", "code": "${who}", "gap": 0},
                {"op": "setvar", "name": "who", "value": "BACK"},
                {"op": "key", "code": "${who}", "gap": 0},
                {"op": "launch", "pkg": "${pkg}"},
                {"op": "text", "text": "v1"},
            ]})
        res = ms.run_script(adb, s, "S")
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["executed"], 5)
        cmds = [c for _s, c in adb.cmds]
        self.assertIn("input keyevent HOME", cmds)
        self.assertIn("input keyevent BACK", cmds)
        self.assertTrue(any(c.startswith("monkey -p com.foo") for c in cmds))

    def test_undefined_var_rejected_without_running(self):
        adb = FakeAdb()
        raw = {"steps": [{"op": "text", "text": "${missing}"}]}
        res = ms.run_script(adb, raw, "S")
        self.assertFalse(res["ok"])
        self.assertIn("未定义变量", res["error"])
        self.assertEqual(adb.cmds, [])

    def test_var_expansion_cannot_inject_commands(self):
        adb = FakeAdb()
        raw = {"vars": {"code": "HOME; reboot"},
               "steps": [{"op": "key", "code": "${code}"}]}
        res = ms.run_script(adb, raw, "S")
        self.assertFalse(res["ok"])
        self.assertIn("按键码不合法", res["error"])
        self.assertEqual(adb.cmds, [])

    def test_vars_validation(self):
        with self.assertRaises(ms.ScriptError):
            ms.normalize_vars({"1bad": "x"})
        with self.assertRaises(ms.ScriptError):
            ms.normalize_vars({"a": "line\nbreak"})
        self.assertEqual(ms.normalize_vars({"a": "1"}), {"a": "1"})

    def test_loop_retry_succeeds_on_third_attempt(self):
        calls = {"n": 0}

        class FlakyAdb(FakeAdb):
            def shell_on(self, serial, cmd, timeout=30):
                self.cmds.append((serial, cmd))
                if cmd.startswith("monkey"):
                    calls["n"] += 1
                    return "Events injected: 1" if calls["n"] >= 3 else "No activities found"
                return ""

        adb = FlakyAdb()
        s = ms.normalize_script({"steps": [
            {"op": "loop", "times": 1, "retry": 2, "on_fail": "abort",
             "steps": [{"op": "launch", "pkg": "com.foo"}]}]})
        res = ms.run_script(adb, s, "S")
        self.assertTrue(res["ok"], res)
        self.assertEqual(calls["n"], 3)
        # 失败子步骤不计入 executed，与既有条件超时语义一致；loop 本身计 1 + 成功子步骤 1
        self.assertEqual(res["executed"], 2)

    def test_loop_on_fail_break_and_abort(self):
        adb = FakeAdb()
        adb.launch_ok = False
        s = ms.normalize_script({"steps": [
            {"op": "loop", "times": 3, "retry": 0, "on_fail": "break",
             "steps": [{"op": "launch", "pkg": "com.foo"}]}]})
        res = ms.run_script(adb, s, "S")
        self.assertTrue(res["ok"], res)
        self.assertEqual(adb.cmds.count(("S", "monkey -p com.foo -c android.intent.category.LAUNCHER 1")), 1)

        bad = ms.normalize_script({"steps": [
            {"op": "loop", "times": 2, "retry": 0, "on_fail": "abort",
             "steps": [{"op": "launch", "pkg": "com.foo"}]}]})
        res2 = ms.run_script(adb, bad, "S")
        self.assertFalse(res2["ok"])
        self.assertIn("循环第 1/2 轮失败", res2["error"])

    def test_loop_rejects_nesting_and_empty_body(self):
        with self.assertRaises(ms.ScriptError):
            ms.normalize_step({"op": "loop", "times": 2,
                               "steps": [{"op": "loop", "times": 1,
                                          "steps": [{"op": "wait", "ms": 1}]}]})
        with self.assertRaises(ms.ScriptError):
            ms.normalize_step({"op": "loop", "times": 2, "steps": []})
        self.assertIn("循环", ms.describe_step(
            {"op": "loop", "times": 3, "retry": 1, "on_fail": "continue",
             "steps": [{"op": "wait", "ms": 1}]}))


class BatchOpsV125Tests(unittest.TestCase):
    def test_validate_shell_command(self):
        self.assertEqual(batch_ops.validate_shell_command("  getprop ro.build.version.release "),
                         "getprop ro.build.version.release")
        for bad in ("", "x" * 501, "a\nb", "su 0 id", "reboot", "rm -rf /",
                    "dd if=/dev/zero of=/dev/block/mmcblk0", "setprop persist.sys.foo 1",
                    "fastboot flash boot x.img", "mkfs.ext4 /dev/block/sda1"):
            with self.assertRaises(RuntimeError, msg=bad):
                batch_ops.validate_shell_command(bad)

    def test_uninstall_validation_and_run(self):
        adb = FakeAdb()
        for bad in ("com.foo; id", "android", "com.android.systemui", "com"):
            with self.assertRaises(RuntimeError, msg=bad):
                batch_ops.uninstall_package(adb, "S", bad)
        self.assertEqual(adb.cmds, [])
        self.assertEqual(batch_ops.run_one(
            adb, "S", "uninstall", {"pkg": "com.foo", "keep_data": True}), "Success")
        self.assertEqual(adb.cmds[-1], ("S", "pm uninstall -k com.foo"))

    def test_uninstall_failure_and_shell_run(self):
        adb = FakeAdb(run_resp={"pm uninstall com.foo": (1, "Failure [DELETE_FAILED]", "")})
        with self.assertRaises(RuntimeError):
            batch_ops.uninstall_package(adb, "S", "com.foo")
        self.assertEqual(batch_ops.run_one(
            adb, "S", "shell", {"command": "getprop ro.build.version.release"}), "Success")
        self.assertEqual(adb.cmds[-1], ("S", "getprop ro.build.version.release"))


class AppPermsTests(unittest.TestCase):
    def test_validation_and_cmds(self):
        for bad in ("com.foo; id", "", "android"):
            with self.assertRaises(app_perms.AppPermError):
                app_perms.validate_package(bad)
        for bad in ("android.permission.*", "", "a; reboot", "a" * 201):
            with self.assertRaises(app_perms.AppPermError):
                app_perms.validate_permission(bad)
        self.assertEqual(app_perms.grant_permission_cmd("com.foo", "android.permission.CAMERA"),
                         "pm grant com.foo android.permission.CAMERA")
        self.assertEqual(app_perms.revoke_permission_cmd("com.foo", "android.permission.CAMERA"),
                         "pm revoke com.foo android.permission.CAMERA")

    def test_cache_helpers(self):
        self.assertEqual(app_perms.clear_cache_cmd(30), "pm clear --cache")
        self.assertEqual(app_perms.clear_cache_cmd(29), "")
        self.assertEqual(app_perms.clear_cache_cmd("bad"), "")
        self.assertEqual(app_perms.cache_paths("com.foo"),
                         ("/data/data/com.foo/cache", "/sdcard/Android/data/com.foo/cache"))
        self.assertEqual(app_perms.parse_cache_kb("2048\t/data/data/com.foo/cache"), 2048)
        self.assertIsNone(app_perms.parse_cache_kb("du: cannot access"))
        self.assertEqual(app_perms.format_size(None), "不可读（需 root 或 debuggable）")
        self.assertEqual(app_perms.format_size(2048), "2.0 MB")
        self.assertEqual(app_perms.format_size(512), "512 KB")
        self.assertIn("私有 2.0 MB", app_perms.cache_summary({"private": 2048, "external": None}))

    def test_read_cache_breakdown(self):
        adb = FakeAdb(shell_resp={
            "du -sk /data/data/com.foo/cache": "1024 /data/data/com.foo/cache",
            "du -sk /sdcard/Android/data/com.foo/cache": "du: permission denied",
        })
        self.assertEqual(app_perms.read_cache_breakdown(adb, "S", "com.foo"),
                         {"private": 1024, "external": None})


class DeviceHistoryTests(unittest.TestCase):
    def test_upsert_preserves_alias_and_favorite(self):
        old = [{"serial": "192.0.2.10:5555", "name": "Box", "last": "2026-12-01 10:00"}]
        items = device_history.upsert(old, "192.0.2.10:5555", name="Box")
        self.assertEqual(items[0]["alias"], "")
        self.assertFalse(items[0]["favorite"])
        items = device_history.set_alias(items, "192.0.2.10:5555", "客厅盒子")
        items, fav = device_history.toggle_favorite(items, "192.0.2.10:5555")
        self.assertTrue(fav)
        items = device_history.upsert(items, "192.0.2.10:5555", name="Box")
        self.assertEqual(items[0]["alias"], "客厅盒子")
        self.assertTrue(items[0]["favorite"])
        self.assertEqual(device_history.labeled_name(items[0]), "★ 客厅盒子")

    def test_sort_favorites_first_and_alias_sanitize(self):
        items = [
            {"serial": "A", "last": "2026-12-31 10:00", "favorite": False},
            {"serial": "B", "last": "2026-12-01 10:00", "favorite": True, "alias": "主用"},
        ]
        ordered = device_history.sort_items(items)
        self.assertEqual([x["serial"] for x in ordered], ["B", "A"])
        self.assertEqual(device_history.display_name(ordered[0]), "主用")
        cleaned = device_history.set_alias(items, "A", "a/b:c\nd")
        a_entry = next(x for x in cleaned if x["serial"] == "A")
        self.assertEqual(a_entry["alias"], "a_b_c_d")

    def test_normalize_dedups_and_ignores_bad(self):
        items = device_history.normalize_list([
            {"serial": "A", "alias": "x"}, {"serial": "A"}, None, "junk", {}])
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["alias"], "x")


class NightlyRegressionTests(unittest.TestCase):
    def test_write_reports(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "report"
            payload = nr.write_reports(
                out,
                [{"name": "unittest", "ok": True, "seconds": 1.2, "detail": "OK"},
                 {"name": "dev:check", "ok": False, "seconds": 3, "detail": "offline"}],
                ["192.0.2.10:5555"], "2026-12-31 23:00:00", 4.2)
            self.assertEqual(payload["passed"], 1)
            self.assertEqual(payload["failed"], 1)
            data = json.loads((out / "report.json").read_text(encoding="utf-8"))
            self.assertEqual(data["devices"], ["192.0.2.10:5555"])
            md = (out / "report.md").read_text(encoding="utf-8")
            self.assertIn("| unittest | PASS |", md)
            self.assertIn("| dev:check | FAIL |", md)


if __name__ == "__main__":
    unittest.main()
