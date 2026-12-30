# -*- coding: utf-8 -*-
"""远程控制页的对话框模块（v1.20.0 从 control.py 拆出，保持原有导入路径兼容）。"""
from .script_step import ScriptStepDialog, _ScriptLog
from .touch_mirror import TouchMirrorDialog
from .screen_mirror import ScreenMirrorDialog
from .package_pick import PackagePickDialog
from .system_tools import SystemToolsDialog

__all__ = ["ScriptStepDialog", "_ScriptLog", "TouchMirrorDialog",
           "ScreenMirrorDialog", "PackagePickDialog", "SystemToolsDialog"]
