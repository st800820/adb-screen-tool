import unittest

from src.app_filter import matches_app_query, is_bulk_uninstall_allowed


class AppSearchTests(unittest.TestCase):
    def test_search_matches_package_or_display_name_case_insensitively(self):
        self.assertTrue(matches_app_query("com.example.player", "视频播放器", "PLAYER"))
        self.assertTrue(matches_app_query("com.example.player", "视频播放器", "视频"))
        self.assertFalse(matches_app_query("com.example.player", "视频播放器", "camera"))

    def test_empty_search_matches_all_and_trims_spaces(self):
        self.assertTrue(matches_app_query("com.example.app", "应用", "   "))

    def test_bulk_uninstall_only_allows_noncritical_user_apps(self):
        self.assertTrue(is_bulk_uninstall_allowed("用户", "safe"))
        self.assertFalse(is_bulk_uninstall_allowed("系统", "safe"))
        self.assertFalse(is_bulk_uninstall_allowed("用户", "forbid"))


if __name__ == "__main__":
    unittest.main()

