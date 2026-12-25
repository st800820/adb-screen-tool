import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import macro_script as ms  # noqa: E402


class FakeAdb:
    def __init__(self):
        self.cmds = []
        self.foreground = ("com.foo", "com.foo.MainActivity")
        self.running = {"com.foo"}
        self.png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
        self.screen_xml = '<hierarchy><node text="设置"/></hierarchy>'
        self.launch_ok = True
        self.pidof_broken = False
        self.dump_error = False

    def shell_on(self, serial, cmd, timeout=30):
        self.cmds.append((serial, cmd))
        if cmd.startswith("pidof "):
            if self.pidof_broken:
                return "/system/bin/sh: pidof: not found"
            pkg = cmd.split()[1]
            return "1234" if pkg in self.running else ""
        if cmd == "ps":
            lines = ["USER PID NAME", "root 1 init"]
            lines += [f"u0_a1 1234 {p}" for p in sorted(self.running)]
            return "\n".join(lines)
        if cmd.startswith("uiautomator dump"):
            if self.dump_error:
                return "ERROR: could not get idle state."
            return "UI hierchary dumped to: /sdcard/adbtool_ui.xml"
        if cmd.startswith("cat /sdcard/adbtool_ui.xml"):
            return self.screen_xml
        if cmd.startswith("monkey"):
            return "Events injected: 1" if self.launch_ok else "No activities found"
        return ""

    def run(self, args, timeout=30, binary=False):
        self.cmds.append((args[1], " ".join(args[2:])))
        return 0, self.png, b""

    def foreground_activity(self, serial=""):
        return self.foreground


class NormalizeTests(unittest.TestCase):
    def test_key_normalizes_and_defaults(self):
        st = ms.normalize_step({"op": "key", "code": "dpad_down"})
        self.assertEqual(st, {"op": "key", "code": "DPAD_DOWN", "gap": 250})
        self.assertEqual(ms.normalize_step({"op": "key", "code": "26", "gap": 999999})["gap"], 60000)
        with self.assertRaises(ms.ScriptError):
            ms.normalize_step({"op": "key", "code": "DPAD DOWN"})

    def test_invalid_steps_rejected_with_index(self):
        for bad in ({"op": "nope"}, {"op": "text", "text": ""}, {"op": "wait", "ms": 0},
                    {"op": "launch", "pkg": "not a pkg"}, {"op": "condition", "value": ""},
                    {"op": "condition", "check": "weird", "value": "x"}, "not-a-dict"):
            with self.assertRaises(ms.ScriptError) as cm:
                ms.normalize_step(bad, 2)
            self.assertIn("第 3 步", str(cm.exception))

    def test_defaults_and_sanitizing(self):
        self.assertEqual(ms.normalize_step({"op": "wait", "ms": 10 ** 9})["ms"], 3600000)
        sw = ms.normalize_step({"op": "swipe"})
        self.assertEqual(sw["ms"], 300)
        shot = ms.normalize_step({"op": "screenshot", "name": "a/b:c d"})
        self.assertEqual(shot["name"], "a_b_c_d")
        cond = ms.normalize_step({"op": "condition", "value": "MainActivity"})
        self.assertEqual(cond["check"], "activity_contains")
        self.assertEqual(cond["timeout_ms"], 5000)
        self.assertEqual(cond["interval_ms"], 500)
        self.assertEqual(cond["on_timeout"], "abort")
        cond2 = ms.normalize_step({"op": "condition", "check": "package_running",
                                   "value": "com.foo", "on_timeout": "whatever"})
        self.assertEqual(cond2["on_timeout"], "abort")

    def test_text_rejects_control_chars(self):
        for bad in ("a\nb", "a\tb", "x\x00y", "a\rb"):
            with self.assertRaises(ms.ScriptError) as cm:
                ms.normalize_step({"op": "text", "text": bad})
            self.assertIn("控制字符", str(cm.exception))

    def test_package_running_value_must_be_package(self):
        for bad in ("com.foo; id", "com.foo && reboot", "$(reboot)", "com.foo bar", "com"):
            with self.assertRaises(ms.ScriptError) as cm:
                ms.normalize_step({"op": "condition", "check": "package_running",
                                   "value": bad})
            self.assertIn("包名不合法", str(cm.exception))
        ok = ms.normalize_step({"op": "condition", "check": "package_running",
                                "value": "com.foo"})
        self.assertEqual(ok["value"], "com.foo")

    def test_shell_quote(self):
        self.assertEqual(ms.shell_quote("abc"), "'abc'")
        self.assertEqual(ms.shell_quote("a'b"), "'a'\\''b'")
        self.assertEqual(ms.shell_quote("x; $(reboot) `id` | cat > /x"),
                         "'x; $(reboot) `id` | cat > /x'")

    def test_normalize_script(self):
        s = ms.normalize_script({"name": "  ", "steps": [{"op": "key", "code": "HOME"}]})
        self.assertEqual(s["name"], "未命名脚本")
        self.assertEqual(len(s["steps"]), 1)
        self.assertEqual(ms.normalize_script({"steps": [{"op": "wait", "ms": 5}]},
                                             name="指定")["name"], "指定")
        with self.assertRaises(ms.ScriptError):
            ms.normalize_script({"steps": []})
        with self.assertRaises(ms.ScriptError):
            ms.normalize_script([])

    def test_describe_step(self):
        self.assertIn("DPAD_UP", ms.describe_step({"op": "key", "code": "DPAD_UP", "gap": 120}))
        self.assertIn("hello", ms.describe_step({"op": "text", "text": "hello"}))
        self.assertIn("1000 ms", ms.describe_step({"op": "wait", "ms": 1000}))
        self.assertIn("(1, 2)", ms.describe_step({"op": "tap", "x": 1, "y": 2}))
        self.assertIn("→", ms.describe_step({"op": "swipe", "x1": 0, "y1": 0, "x2": 5, "y2": 5, "ms": 300}))
        self.assertIn("com.foo", ms.describe_step({"op": "launch", "pkg": "com.foo"}))
        self.assertIn("自动命名", ms.describe_step({"op": "screenshot", "name": ""}))
        d = ms.describe_step({"op": "condition", "check": "text_visible", "value": "设置",
                              "timeout_ms": 3000, "on_timeout": "continue"})
        self.assertIn("设置", d)
        self.assertIn("超时继续", d)
        self.assertEqual(ms.step_type_label({"op": "key"}), "按键")


class JsonTests(unittest.TestCase):
    def test_dumps_and_loads_roundtrip(self):
        script = {"name": "开机流程", "steps": [{"op": "key", "code": "HOME", "gap": 200},
                                               {"op": "wait", "ms": 500}]}
        text = ms.dumps_script(script)
        out = ms.loads_scripts(text)
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0], script)

    def test_loads_variants_and_errors(self):
        one = {"name": "a", "steps": [{"op": "wait", "ms": 1}]}
        self.assertEqual(len(ms.loads_scripts(__import__("json").dumps([one, one]))), 2)
        self.assertEqual(len(ms.loads_scripts(__import__("json").dumps({"scripts": [one]}))), 1)
        with self.assertRaises(ms.ScriptError):
            ms.loads_scripts("{not json")
        with self.assertRaises(ms.ScriptError):
            ms.loads_scripts("[]")
        with self.assertRaises(ms.ScriptError) as cm:
            ms.loads_scripts(__import__("json").dumps([one, {"steps": [{"op": "bad"}]}]))
        self.assertIn("第 2 个脚本", str(cm.exception))
        with self.assertRaises(ms.ScriptError):
            ms.dumps_script({"name": "空", "steps": []})

    def test_legacy_macro_migration(self):
        macros = [{"name": "换台", "steps": [{"code": "CHANNEL_UP", "gap": 800}, {"code": "ENTER"}]},
                  {"name": "坏的", "steps": []}, "junk"]
        out = ms.scripts_from_legacy_macros(macros)
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["name"], "换台")
        self.assertEqual(out[0]["steps"][0], {"op": "key", "code": "CHANNEL_UP", "gap": 800})
        self.assertEqual(out[0]["steps"][1]["gap"], 250)


class ConditionTests(unittest.TestCase):
    def test_check_condition(self):
        adb = FakeAdb()
        self.assertTrue(ms.check_condition(adb, "S", "activity_contains", "mainactivity"))
        self.assertFalse(ms.check_condition(adb, "S", "activity_contains", "com.bar"))
        self.assertTrue(ms.check_condition(adb, "S", "package_running", "com.foo"))
        self.assertFalse(ms.check_condition(adb, "S", "package_running", "com.bar"))
        self.assertTrue(ms.check_condition(adb, "S", "text_visible", "设置"))
        self.assertFalse(ms.check_condition(adb, "S", "text_visible", "不存在"))

    def test_package_running_falls_back_to_ps_when_pidof_missing(self):
        adb = FakeAdb()
        adb.pidof_broken = True
        self.assertTrue(ms.package_running(adb, "S", "com.foo"))
        self.assertFalse(ms.package_running(adb, "S", "com.bar"))

    def test_package_running_rejects_injection_without_shell(self):
        adb = FakeAdb()
        self.assertFalse(ms.package_running(adb, "S", "com.foo; id"))
        self.assertFalse(ms.package_running(adb, "S", "$(reboot)"))
        self.assertEqual(adb.cmds, [])

    def test_text_visible_dump_failure_does_not_read_stale_xml(self):
        adb = FakeAdb()
        adb.dump_error = True
        self.assertFalse(ms.check_condition(adb, "S", "text_visible", "设置"))
        cmds = [c for _s, c in adb.cmds]
        self.assertEqual(cmds[0], "rm -f /sdcard/adbtool_ui.xml")
        self.assertTrue(cmds[1].startswith("uiautomator dump "))
        self.assertFalse(any(c.startswith("cat ") for c in cmds))

    def test_text_visible_requires_hierarchy_document(self):
        adb = FakeAdb()
        adb.screen_xml = "cat: /sdcard/adbtool_ui.xml: No such file or directory"
        self.assertFalse(ms.check_condition(adb, "S", "text_visible", "设置"))

    def test_screencap_png(self):
        adb = FakeAdb()
        self.assertTrue(ms.screencap_png(adb, "S").startswith(b"\x89PNG"))
        adb.png = b"junk"
        self.assertEqual(ms.screencap_png(adb, "S"), b"")


class RunScriptTests(unittest.TestCase):
    def test_all_ops_success(self):
        adb = FakeAdb()
        script = ms.normalize_script({"name": "全流程", "steps": [
            {"op": "key", "code": "DPAD_DOWN", "gap": 0},
            {"op": "text", "text": "hello world"},
            {"op": "text", "text": "a b'c"},
            {"op": "wait", "ms": 10},
            {"op": "tap", "x": 100, "y": 200},
            {"op": "swipe", "x1": 1, "y1": 2, "x2": 30, "y2": 40, "ms": 300},
            {"op": "launch", "pkg": "com.foo"},
            {"op": "screenshot", "name": "shot"},
            {"op": "condition", "check": "activity_contains", "value": "MainActivity",
             "timeout_ms": 0},
        ]})
        events = []
        with tempfile.TemporaryDirectory() as td:
            res = ms.run_script(adb, script, "SER", log=events.append, screenshot_dir=td)
            self.assertTrue(res["ok"], res)
            self.assertEqual(res["executed"], 9)
            self.assertEqual(res["total"], 9)
            self.assertFalse(res["stopped"])
            self.assertEqual(len(res["screenshots"]), 1)
            shot = Path(res["screenshots"][0])
            self.assertTrue(shot.exists())
            self.assertTrue(shot.name.startswith("shot_"))
            self.assertTrue(shot.read_bytes().startswith(b"\x89PNG"))
        cmds = [c for _s, c in adb.cmds]
        self.assertIn("input keyevent DPAD_DOWN", cmds)
        self.assertIn("input text 'hello%sworld'", cmds)
        self.assertIn("input text 'a%sb'\\''c'", cmds)
        self.assertIn("input tap 100 200", cmds)
        self.assertIn("input swipe 1 2 30 40 300", cmds)
        self.assertTrue(any(c.startswith("monkey -p com.foo") for c in cmds))
        self.assertTrue(all(s == "SER" for s, _c in adb.cmds))
        types = [e["type"] for e in events]
        self.assertEqual(types[0], "start")
        self.assertEqual(types[-1], "done")
        self.assertEqual(types.count("step_done"), 9)
        self.assertTrue(events[-1]["ok"])
        self.assertIn("已保存", " ".join(e["detail"] for e in events if e["type"] == "info"))

    def test_condition_timeout_abort_and_continue(self):
        adb = FakeAdb()
        s = ms.normalize_script({"steps": [
            {"op": "key", "code": "HOME", "gap": 0},
            {"op": "condition", "check": "activity_contains", "value": "nope",
             "timeout_ms": 0, "on_timeout": "abort"},
        ]})
        res = ms.run_script(adb, s, "SER")
        self.assertFalse(res["ok"])
        self.assertEqual(res["executed"], 1)
        self.assertIn("条件等待超时", res["error"])
        self.assertIn("nope", res["error"])

        events = []
        s2 = ms.normalize_script({"steps": [
            {"op": "condition", "check": "activity_contains", "value": "nope",
             "timeout_ms": 0, "on_timeout": "continue"},
        ]})
        res2 = ms.run_script(adb, s2, "SER", log=events.append)
        self.assertTrue(res2["ok"])
        self.assertEqual(res2["executed"], 1)
        self.assertTrue(any(e["type"] == "info" and "条件超时" in e["detail"] for e in events))

    def test_launch_failure_and_screenshot_failure(self):
        adb = FakeAdb()
        adb.launch_ok = False
        s = ms.normalize_script({"steps": [{"op": "launch", "pkg": "com.foo"}]})
        res = ms.run_script(adb, s, "SER")
        self.assertFalse(res["ok"])
        self.assertIn("启动失败", res["error"])

        adb2 = FakeAdb()
        adb2.png = b"garbage"
        s2 = ms.normalize_script({"steps": [{"op": "screenshot", "name": "x"}]})
        with tempfile.TemporaryDirectory() as td:
            res2 = ms.run_script(adb2, s2, "SER", screenshot_dir=td)
            self.assertFalse(res2["ok"])
            self.assertIn("截屏失败", res2["error"])
            self.assertEqual(list(Path(td).glob("*")), [])
            # 没有截屏目录也视为失败
            res3 = ms.run_script(adb, s2, "SER", screenshot_dir=None)
            self.assertFalse(res3["ok"])
            self.assertIn("未指定截屏保存目录", res3["error"])

    def test_stop_event_aborts_during_wait(self):
        adb = FakeAdb()
        s = ms.normalize_script({"steps": [{"op": "wait", "ms": 30000}]})
        stop = threading.Event()

        def log(ev):
            if ev["type"] == "step_start":
                stop.set()

        t0 = time.time()
        res = ms.run_script(adb, s, "SER", stop_event=stop, log=log)
        self.assertLess(time.time() - t0, 2.0)
        self.assertFalse(res["ok"])
        self.assertTrue(res["stopped"])
        self.assertEqual(res["executed"], 0)
        # 已置位的停止信号：一步都不执行
        res2 = ms.run_script(adb, s, "SER", stop_event=stop)
        self.assertTrue(res2["stopped"])
        self.assertEqual(res2["executed"], 0)

    def test_key_gap_is_interruptible(self):
        adb = FakeAdb()
        s = ms.normalize_script({"steps": [{"op": "key", "code": "HOME", "gap": 20000}]})
        stop = threading.Event()

        def log(ev):
            if ev["type"] == "step_start":
                threading.Timer(0.1, stop.set).start()

        t0 = time.time()
        res = ms.run_script(adb, s, "SER", stop_event=stop, log=log)
        self.assertLess(time.time() - t0, 3.0)
        self.assertTrue(res["stopped"])
        self.assertEqual(adb.cmds[0][1], "input keyevent HOME")

    def test_text_metacharacters_are_single_quoted(self):
        adb = FakeAdb()
        payloads = ["abc; echo PWNED > /sdcard/x", "$(reboot)", "`id`", 'a"b&c|d',
                    "x && y || z"]
        steps = [{"op": "text", "text": p} for p in payloads]
        res = ms.run_script(adb, {"name": "inj", "steps": steps}, "SER")
        self.assertTrue(res["ok"], res)
        cmds = [c for _s, c in adb.cmds]
        self.assertEqual(len(cmds), len(payloads))
        for payload, cmd in zip(payloads, cmds):
            self.assertTrue(cmd.startswith("input text '"), cmd)
            self.assertTrue(cmd.endswith("'"), cmd)
            # 单引号包裹后 shell 不再解释元字符：还原转义后内部不含裸单引号
            inner = cmd[len("input text '"):-1].replace("'\\''", "")
            self.assertNotIn("'", inner)
            self.assertEqual(inner.replace("%s", " "), payload)

    def test_run_script_renormalizes_raw_script(self):
        adb = FakeAdb()
        raw = {"steps": [{"op": "condition", "check": "package_running",
                          "value": "com.foo; id"}]}
        res = ms.run_script(adb, raw, "SER")
        self.assertFalse(res["ok"])
        self.assertIn("包名不合法", res["error"])
        self.assertEqual(adb.cmds, [])
        # 未经 normalize 的合法脚本入口自动补默认值并执行
        raw2 = {"name": "raw", "steps": [{"op": "key", "code": "home"}]}
        res2 = ms.run_script(adb, raw2, "SER")
        self.assertTrue(res2["ok"], res2)
        self.assertEqual(adb.cmds[0][1], "input keyevent HOME")

    def test_log_callback_errors_are_ignored(self):
        adb = FakeAdb()

        def bad_log(_ev):
            raise RuntimeError("boom")

        s = ms.normalize_script({"steps": [{"op": "key", "code": "HOME", "gap": 0}]})
        res = ms.run_script(adb, s, "SER", log=bad_log)
        self.assertTrue(res["ok"])


if __name__ == "__main__":
    unittest.main()
