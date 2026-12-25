import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from adbtool import (  # noqa: E402
    fmt_anim_scale, parse_disabled_packages, parse_home_activities,
    parse_resolve_component, parse_wm_density, parse_wm_size,
)


class SystemToolsParseTests(unittest.TestCase):
    def test_parse_wm_size_physical_only_and_override(self):
        self.assertEqual(parse_wm_size("Physical size: 1920x1080\n"),
                         {"physical": "1920x1080", "override": ""})
        self.assertEqual(
            parse_wm_size("Physical size: 1920x1080\nOverride size: 1280x720\n"),
            {"physical": "1920x1080", "override": "1280x720"})
        self.assertEqual(parse_wm_size(""), {"physical": "", "override": ""})

    def test_parse_wm_density(self):
        self.assertEqual(parse_wm_density("Physical density: 160\n"),
                         {"physical": "160", "override": ""})
        self.assertEqual(
            parse_wm_density("Physical density: 160\nOverride density: 200\n"),
            {"physical": "160", "override": "200"})

    def test_parse_disabled_packages_sorted_unique(self):
        text = "package:com.b\npackage:com.a\npackage:com.b\n\n"
        self.assertEqual(parse_disabled_packages(text), ["com.a", "com.b"])
        self.assertEqual(parse_disabled_packages(""), [])

    def test_parse_home_activities_android11_output(self):
        text = (
            "2 activities found:\n"
            "  Activity #0:\n"
            "    priority=0 preferredOrder=0 match=0x108000 specificIndex=-1 isDefault=true\n"
            "    com.oversea.aslauncher/.ui.main.MainActivity\n"
            "  Activity #1:\n"
            "    priority=-1000 preferredOrder=0 match=0x108000 specificIndex=-1 isDefault=true\n"
            "    com.meexus.settings/.FallbackHome\n")
        self.assertEqual(parse_home_activities(text),
                         ["com.oversea.aslauncher/.ui.main.MainActivity",
                          "com.meexus.settings/.FallbackHome"])

    def test_parse_resolve_component_takes_last_component_line(self):
        text = (
            "priority=0 preferredOrder=0 match=0x108000 specificIndex=-1 isDefault=true\n"
            "com.oversea.aslauncher/.ui.main.MainActivity\n")
        self.assertEqual(parse_resolve_component(text),
                         "com.oversea.aslauncher/.ui.main.MainActivity")
        self.assertEqual(parse_resolve_component("No activity found"), "")
        # 报错文本里带路径斜杠时不能被当成组件
        self.assertEqual(parse_resolve_component("Error: /system/bin/cmd not found"), "")

    def test_fmt_anim_scale(self):
        self.assertEqual(fmt_anim_scale("null"), "1.0（默认）")
        self.assertEqual(fmt_anim_scale(""), "1.0（默认）")
        self.assertEqual(fmt_anim_scale("0.5\n"), "0.5")
        self.assertEqual(fmt_anim_scale("0"), "0")


if __name__ == "__main__":
    unittest.main()
