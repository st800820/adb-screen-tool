# -*- coding: utf-8 -*-
"""Pure helpers for filtering the installed-app list."""


def matches_app_query(package_name: str, display_name: str, query: str) -> bool:
    """Match an app by package or display name, ignoring case and outer spaces."""
    needle = (query or "").strip().casefold()
    return (not needle or needle in (package_name or "").casefold()
            or needle in (display_name or "").casefold())


def is_bulk_uninstall_allowed(kind: str, uninstall_level: str) -> bool:
    """Restrict batch removal to noncritical user-installed applications."""
    return kind == "用户" and uninstall_level != "forbid"

