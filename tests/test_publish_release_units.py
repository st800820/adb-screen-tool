import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def load_pub():
    spec = importlib.util.spec_from_file_location(
        "publish_release", ROOT / "tools" / "publish_release.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class PublishReleaseUnitTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pub = load_pub()

    def test_git_blob_sha_matches_git(self):
        self.assertEqual(self.pub.git_blob_sha(b""),
                         "e69de29bb2d1d6434b8b29ae775ad8c2e48c5391")
        self.assertEqual(self.pub.git_blob_sha(b"hello\n"),
                         "ce013625030ba8dba906f756967f9e9ca394464a")

    def test_asset_matches(self):
        sha = "a" * 64
        ok = {"name": "ADB_Screen_Tool.exe", "state": "uploaded", "size": 10,
              "digest": "sha256:" + sha}
        self.assertTrue(self.pub.asset_matches(ok, sha, 10))
        self.assertFalse(self.pub.asset_matches(ok, "b" * 64, 10))
        self.assertFalse(self.pub.asset_matches(ok, sha, 11))
        self.assertFalse(self.pub.asset_matches(dict(ok, state="starter"), sha, 10))
        self.assertFalse(self.pub.asset_matches(None, sha, 10))
        legacy = {"name": "ADB_Screen_Tool.exe", "state": "uploaded", "size": 10}
        self.assertTrue(self.pub.asset_matches(legacy, sha, 10))
        self.assertFalse(self.pub.asset_matches(legacy, sha, 9))

    def test_files_manifest_valid(self):
        files = self.pub.FILES
        remotes = [f[1] for f in files]
        self.assertEqual(len(remotes), len(set(remotes)))
        # 用仓库根目录（测试文件上一级）解析，不能用 pub.PROJECT：那是本地绝对路径，CI runner 上不存在。
        # 本地路径与远端路径可能不同（如 DECISIONS.md → docs/development/DECISIONS.md），
        # 仓库检出后按远端路径存在，本地工作区按本地路径存在，任一命中即可。
        missing = [f[0] for f in files
                   if not ((ROOT / f[0]).exists() or (ROOT / f[1]).exists())]
        self.assertEqual(missing, [])
        self.assertTrue(any(f[1] == ".github/workflows/ci.yml" for f in files))
        self.assertTrue(any(f[1] == "requirements.txt" for f in files))
        self.assertTrue(any(f[1] == "src/adbtool/pages/batch.py" for f in files))

    def test_timeouts_are_generous(self):
        self.assertGreaterEqual(self.pub.UPLOAD_TIMEOUT, 600)
        self.assertGreaterEqual(self.pub.UPLOAD_ATTEMPTS, 2)
        self.assertGreaterEqual(self.pub.API_TIMEOUT, 120)


if __name__ == "__main__":
    unittest.main()
