#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""ADB Screen Tool 入口。

v1.18.3 起实现拆分到同目录的 adbtool/ 包（core / ui / pages / app / cli），
本文件只做启动，保持 `python src/adbtool.py ...` 与 PyInstaller 入口不变：
    --render DIR [--size WxH] [--dark]   离屏渲染全部页面
    --check SERIAL [--with-record]       真机自检
    --scrcpy-test SERIAL [秒] [mp4] [audio]
    --ffmpeg-test / --selftest-net / --merge-test
"""
import os
import sys

if not getattr(sys, "frozen", False):
    _here = os.path.dirname(os.path.abspath(__file__))
    if _here not in sys.path:
        sys.path.insert(0, _here)

from adbtool.cli import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
