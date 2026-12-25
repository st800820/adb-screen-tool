# -*- coding: utf-8 -*-
"""应用元信息与全局常量。"""


APP_NAME = "ADB Screen Tool"
APP_VERSION = "1.19.0"
APP_AUTHOR = "涛声依旧"
APP_REPO = "https://github.com/st800820/adb-screen-tool"
APP_FEEDBACK = f"{APP_REPO}/issues"
DEFAULT_IP_PREFIX = ("192", "168")
REMOTE_TMP = "/sdcard/_adbtool_tmp.png"
# screenrecord 单段时长上限（旧版 Android 硬限制 180 秒，超过则自动分段）
REC_SEG_MAX = 180
# 新版 Android（支持 --time-limit 0）实测可单段录到 1800 秒，取此值作为安全上限
REC_SEG_MAX_UNLIMITED = 1800
