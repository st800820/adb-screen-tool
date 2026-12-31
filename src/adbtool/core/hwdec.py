# -*- coding: utf-8 -*-
"""硬解探测对外导出（实现在 src/hwdec.py，供顶层 scrcpy_mirror 与 GUI 共用）。"""
from hwdec import PROBE_ORDER, SAMPLE_H264, hwaccel_args, probe_hwaccels  # noqa: F401

__all__ = ["PROBE_ORDER", "SAMPLE_H264", "hwaccel_args", "probe_hwaccels"]
