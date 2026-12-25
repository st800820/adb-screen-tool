import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from adbtool import (  # noqa: E402
    parse_package_dump, package_summary_rows, sig_display,
    summarize_package_permissions,
)

# Android 11 风格（含 requested / install permissions / User 0 runtime permissions）
DUMP_A11 = """\
Packages:
  Package [com.example.player] (e7e1e88):
    userId=10125
    pkg=Package{482d357 com.example.player}
    codePath=/data/app/~~abc==/com.example.player-xyz==
    dataDir=/data/user/0/com.example.player
    primaryCpuAbi=arm64-v8a
    versionCode=397 minSdk=18 targetSdk=24
    versionName=3.6.7
    flags=[ HAS_CODE ALLOW_CLEAR_USER_DATA ]
    timeStamp=2026-12-25 07:20:06
    firstInstallTime=2026-11-11 14:11:03
    lastUpdateTime=2026-12-25 07:20:06
    installerPackageName=com.android.packageinstaller
    signatures=PackageSignatures{8b542e5 version:3, signatures:[88a912b7], past signatures:[]}
    requested permissions:
      android.permission.INTERNET
      android.permission.CAMERA
      android.permission.WRITE_EXTERNAL_STORAGE: restricted=true
      android.permission.READ_LOGS
    install permissions:
      android.permission.INTERNET: granted=true
      android.permission.RECEIVE_BOOT_COMPLETED: granted=true
    User 0: ceDataInode=9248 installed=true hidden=false stopped=false enabled=0 instant=false
      runtime permissions:
        android.permission.CAMERA: granted=false, flags=[ USER_SENSITIVE_WHEN_GRANTED]
        android.permission.WRITE_EXTERNAL_STORAGE: granted=true, flags=[ USER_SENSITIVE_WHEN_GRANTED]

Shared users:
  SharedUser [android.uid.system] (7f4e4d6):
    userId=1000
    Packages
      PackageSetting{e7e1e88 com.example.player/1000}
    User 0:
      gids=[3003]
      runtime permissions:
        android.permission.READ_EXTERNAL_STORAGE: granted=true, flags=[ USER_SENSITIVE_WHEN_GRANTED]

Dexopt state:
  [com.example.player]
    path: /data/app/base.apk
"""

# Android 6 风格（旧签名格式：完整证书 hex；无 version: 字段）
DUMP_A6 = """\
Packages:
  Package [com.example.tv] (1a2b3c):
    userId=10050
    codePath=/data/app/com.example.tv-1
    dataDir=/data/user/0/com.example.tv
    primaryCpuAbi=null
    versionCode=12 minSdk=15 targetSdk=23
    versionName=2.0
    flags=[ HAS_CODE SYSTEM ]
    firstInstallTime=2026-01-02 03:04:05
    lastUpdateTime=2026-01-02 03:04:05
    signatures=PackageSignatures{2a3b4c5d [30820122300d06092a864886f70d01010105000382010f00deadbeefcafebabe0123456789abcdef]}
    requested permissions:
      android.permission.INTERNET
    install permissions:
      android.permission.INTERNET: granted=true
    User 0: ceDataInode=1 installed=true hidden=false stopped=false enabled=3
"""


class PackageDumpParseTests(unittest.TestCase):
    def test_android11_fields_and_permissions(self):
        info = parse_package_dump(DUMP_A11, "com.example.player")
        self.assertTrue(info["found"])
        self.assertEqual(info["version_name"], "3.6.7")
        self.assertEqual(info["version_code"], "397")
        self.assertEqual(info["min_sdk"], "18")
        self.assertEqual(info["target_sdk"], "24")
        self.assertEqual(info["first_install"], "2026-11-11 14:11:03")
        self.assertEqual(info["last_update"], "2026-12-25 07:20:06")
        self.assertEqual(info["installer"], "com.android.packageinstaller")
        self.assertEqual(info["abi"], "arm64-v8a")
        self.assertEqual(info["signatures"], ["88a912b7"])
        self.assertEqual(info["signing_version"], "3")
        self.assertEqual(info["enabled"], 0)
        # 4 项申请 + 安装表里多出的 RECEIVE_BOOT_COMPLETED + 共享 UID 的 READ_EXTERNAL_STORAGE
        rows = {p["name"]: p for p in info["permissions"]}
        self.assertEqual(len(info["permissions"]), 6)
        self.assertEqual(rows["android.permission.INTERNET"]["kind"], "install")
        self.assertTrue(rows["android.permission.INTERNET"]["granted"])
        self.assertEqual(rows["android.permission.INTERNET"]["label"], "访问网络")
        # requested 里的 ": restricted=true" 后缀必须去掉
        self.assertIn("android.permission.WRITE_EXTERNAL_STORAGE", rows)
        self.assertEqual(rows["android.permission.WRITE_EXTERNAL_STORAGE"]["kind"], "runtime")
        self.assertTrue(rows["android.permission.WRITE_EXTERNAL_STORAGE"]["granted"])
        self.assertFalse(rows["android.permission.CAMERA"]["granted"])
        # 仅申请、未出现在任何授予表里
        self.assertEqual(rows["android.permission.READ_LOGS"]["kind"], "none")
        self.assertIsNone(rows["android.permission.READ_LOGS"]["granted"])
        # 共享 UID（Shared users）里的运行时权限要并进来
        self.assertEqual(rows["android.permission.READ_EXTERNAL_STORAGE"]["kind"], "runtime")
        self.assertTrue(rows["android.permission.READ_EXTERNAL_STORAGE"]["granted"])
        # 不会把 SharedUser 的 install 权限误算到本包
        self.assertNotIn("android.permission.RECEIVE_BOOT_COMPLETED",
                         [p["name"] for p in info["permissions"] if p["kind"] == "runtime"])

    def test_android6_legacy_signature_and_disabled_state(self):
        info = parse_package_dump(DUMP_A6, "com.example.tv")
        self.assertTrue(info["found"])
        self.assertEqual(len(info["signatures"]), 1)
        self.assertTrue(info["signatures"][0].startswith("30820122300d"))
        # 旧格式没有 version: 字段，签名方案版本留空；完整证书换算为 SHA-256 指纹
        self.assertEqual(info["signing_version"], "")
        disp = sig_display(info["signatures"][0])
        self.assertTrue(disp.startswith("SHA-256 "))
        # enabled=3 → disabled-user
        rows = dict(package_summary_rows(info, "com.example.tv"))
        self.assertIn("已停用", rows["启用状态"])
        self.assertEqual(rows["应用类型"], "系统应用")
        self.assertEqual(rows["主 ABI"], "—")   # primaryCpuAbi=null 归一为 —
        self.assertEqual(rows["安装来源"], "—")  # 无 installerPackageName

    def test_android14_user0_first_install_and_pkgflags(self):
        text = """\
Packages:
  Package [com.android.settings] (abc):
    versionCode=34 minSdk=34 targetSdk=34
    versionName=14
    codePath=/system_ext/priv-app/Settings
    pkgFlags=[ SYSTEM HAS_CODE ]
    signatures=PackageSignatures{f74c3fe version:3, signatures:[6c02dd51], past signatures:[]}
    User 0: ceDataInode=1 installed=true enabled=0
      installReason=0
      firstInstallTime=2009-01-01 08:00:00
      lastUpdateTime=2009-01-01 08:00:00
    User 999: ceDataInode=0 installed=false enabled=0
      firstInstallTime=1970-01-01 08:00:00
"""
        info = parse_package_dump(text, "com.android.settings")
        self.assertTrue(info["found"])
        self.assertEqual(info["first_install"], "2009-01-01 08:00:00")
        rows = dict(package_summary_rows(info, "com.android.settings"))
        self.assertEqual(rows["应用类型"], "系统应用")
        self.assertEqual(rows["启用状态"], "已启用")

    def test_wrong_or_missing_package_not_found(self):
        self.assertFalse(parse_package_dump(DUMP_A11, "com.other.pkg")["found"])
        self.assertFalse(parse_package_dump("", "com.example.player")["found"])
        self.assertFalse(parse_package_dump("No packages found", "com.example.player")["found"])

    def test_summarize_empty_and_ordering(self):
        rows = summarize_package_permissions({
            "requested": ["a.b", "a.c"], "install_perms": {"a.c": True, "a.d": False},
            "runtime_perms": {"a.e": True, "a.b": False},
        })
        self.assertEqual([r["name"] for r in rows], ["a.b", "a.c", "a.d", "a.e"])
        self.assertEqual([r["kind"] for r in rows], ["runtime", "install", "install", "runtime"])
        self.assertEqual([r["granted"] for r in rows], [False, True, False, True])


if __name__ == "__main__":
    unittest.main()
