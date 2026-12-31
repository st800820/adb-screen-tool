# -*- coding: utf-8 -*-
"""可选依赖兼容层（applabel 缺失时降级）。"""

from tool_log import log_warn

try:  # 应用名称解析模块（applabel.py 在 src/ 顶层；缺失时降级为文件名推断）
    from applabel import apk_stem, label_from_apk
except Exception as exc:  # pragma: no cover
    log_warn("core.compat", exc)
    def label_from_apk(adb, remote_apk, pkg=""):
        return ""

    def apk_stem(path):
        return ""
