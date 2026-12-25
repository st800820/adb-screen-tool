import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from adbtool.core import config as config_mod  # noqa: E402
from adbtool.core.config import Config  # noqa: E402


def make_cfg(path):
    """绕过 _pick_path（不碰真实程序目录），在指定路径上构造 Config。"""
    cfg = Config.__new__(Config)
    cfg.path = Path(path)
    cfg.data = dict(Config.DEFAULTS)
    cfg.load()
    return cfg


class ConfigStoreTests(unittest.TestCase):
    def test_save_is_atomic_and_keeps_bak(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "config.json"
            cfg = make_cfg(p)
            cfg.data["save_dir"] = "D:/shots"
            cfg.data["scripts"] = [{"name": "s", "steps": [{"op": "key", "code": "HOME"}]}]
            self.assertTrue(cfg.save())
            self.assertEqual(json.loads(p.read_text(encoding="utf-8"))["save_dir"], "D:/shots")
            # 第二次保存把上一版留成 .bak
            cfg.data["save_dir"] = "D:/shots2"
            self.assertTrue(cfg.save())
            bak = Path(str(p) + ".bak")
            self.assertTrue(bak.exists())
            self.assertEqual(json.loads(bak.read_text(encoding="utf-8"))["save_dir"], "D:/shots")
            self.assertEqual(json.loads(p.read_text(encoding="utf-8"))["save_dir"], "D:/shots2")
            # 不残留临时文件
            self.assertEqual([x.name for x in Path(td).iterdir() if ".tmp" in x.name], [])

    def test_failed_replace_keeps_original(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "config.json"
            cfg = make_cfg(p)
            cfg.data["save_dir"] = "first"
            cfg.save()
            before = p.read_text(encoding="utf-8")
            cfg.data["save_dir"] = "second"
            with mock.patch.object(config_mod.os, "replace", side_effect=OSError("disk full")):
                self.assertFalse(cfg.save())
            self.assertEqual(p.read_text(encoding="utf-8"), before)
            self.assertEqual([x.name for x in Path(td).iterdir() if ".tmp" in x.name], [])
            cfg2 = make_cfg(p)
            self.assertEqual(cfg2.data["save_dir"], "first")

    def test_corrupt_file_backed_up_and_defaults_used(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "config.json"
            p.write_text('{"save_dir": "abc", "scripts": [', encoding="utf-8")  # 截断
            cfg = make_cfg(p)
            self.assertEqual(cfg.data["save_dir"], "")
            corrupt = Path(td) / "config.corrupt.json"
            self.assertTrue(corrupt.exists())
            self.assertIn('"save_dir": "abc"', corrupt.read_text(encoding="utf-8"))

    def test_corrupt_file_recovers_from_bak(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "config.json"
            cfg = make_cfg(p)
            cfg.data["save_dir"] = "good"
            cfg.save()
            cfg.data["save_dir"] = "newer"
            cfg.save()  # .bak = good, main = newer
            p.write_text("{broken", encoding="utf-8")
            cfg2 = make_cfg(p)
            self.assertEqual(cfg2.data["save_dir"], "good")
            self.assertTrue((Path(td) / "config.corrupt.json").exists())

    def test_non_object_json_treated_as_corrupt(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "config.json"
            p.write_text("[1, 2, 3]", encoding="utf-8")
            cfg = make_cfg(p)
            self.assertEqual(cfg.data["save_dir"], "")
            self.assertTrue((Path(td) / "config.corrupt.json").exists())

    def test_unknown_keys_ignored_and_migration(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "config.json"
            p.write_text(json.dumps({"rec_engine": "screenrecord", "rec_size": "800",
                                     "unknown_key": 1}), encoding="utf-8")
            cfg = make_cfg(p)
            self.assertEqual(cfg.data["rec_engine"], "scrcpy")
            self.assertEqual(cfg.data["rec_size"], "800x600")
            self.assertNotIn("unknown_key", cfg.data)


if __name__ == "__main__":
    unittest.main()
