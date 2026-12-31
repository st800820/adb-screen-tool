# -*- coding: utf-8 -*-
"""硬解探测单测：实跑解码判定、缓存与 ffmpeg 参数生成。"""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import hwdec  # noqa: E402
from adbtool.core.adb import AdbClient  # noqa: E402


class Completed:
    def __init__(self, rc=0, stdout=b"", stderr=""):
        self.returncode = rc
        self.stdout = stdout
        self.stderr = stderr


class HwdecTests(unittest.TestCase):
    def setUp(self):
        hwdec._CACHE.clear()

    def test_sample_is_real_h264_annexb(self):
        self.assertIn(b"\x00\x00\x00\x01", hwdec.SAMPLE_H264)
        self.assertGreater(len(hwdec.SAMPLE_H264), 500)

    def test_hwaccel_args(self):
        self.assertEqual(hwdec.hwaccel_args("none"), [])
        self.assertEqual(hwdec.hwaccel_args(""), [])
        self.assertEqual(hwdec.hwaccel_args("d3d11va", ["d3d11va", "none"]),
                         ["-hwaccel", "d3d11va"])
        self.assertEqual(hwdec.hwaccel_args("qsv", ["d3d11va", "none"]), [])

    def test_probe_uses_real_decode_not_just_hwaccels_list(self):
        """qsv 出现在 -hwaccels 列表但实跑失败 → 不得进入 usable。"""
        with tempfile.TemporaryDirectory() as td:
            ff = str(Path(td) / "ffmpeg.exe")
            Path(ff).write_bytes(b"fake")
            self._probe_case(ff)

    def _probe_case(self, ff):
        def fake_run(args, **kw):
            if "-hwaccels" in args:
                return Completed(0, b"Hardware acceleration methods:\ncuda\ndxva2\nqsv\nd3d11va\n")
            method = args[args.index("-hwaccel") + 1]
            if method in ("d3d11va", "dxva2"):
                return Completed(0, b"x" * (hwdec._SIZE * hwdec._SIZE * 3 * 2))
            return Completed(1, b"", "device creation failed")

        with mock.patch.object(hwdec.subprocess, "run", side_effect=fake_run):
            d = hwdec.probe_hwaccels(ff)
        self.assertEqual(d["methods"], ["cuda", "dxva2", "qsv", "d3d11va"])
        self.assertEqual(d["usable"], ["d3d11va", "dxva2", "none"])
        self.assertEqual(d["preferred"], "d3d11va")

    def test_probe_caches_result(self):
        calls = []
        with tempfile.TemporaryDirectory() as td:
            ff = str(Path(td) / "ffmpeg.exe")
            Path(ff).write_bytes(b"fake")

            def fake_run(args, **kw):
                calls.append(args)
                if "-hwaccels" in args:
                    return Completed(0, b"Hardware acceleration methods:\ndxva2\n")
                return Completed(0, b"x" * (hwdec._SIZE * hwdec._SIZE * 3 * 2))

            with mock.patch.object(hwdec.subprocess, "run", side_effect=fake_run):
                hwdec.probe_hwaccels(ff)
                d = hwdec.probe_hwaccels(ff)
        self.assertEqual(d["usable"], ["dxva2", "none"])
        self.assertEqual(len(calls), 2)  # 1 次 -hwaccels + 1 次 dxva2 实跑

    def test_mirror_ffmpeg_args_avoid_nobuffer(self):
        """真投屏输入侧禁止 -fflags nobuffer（会吞掉首个 IDR 导致 0 帧）。"""
        import scrcpy_mirror as sm

        captured = []

        class FakeProc:
            stdin = stdout = stderr = None

            def poll(self):
                return None

            def wait(self, timeout=None):
                raise subprocess.TimeoutExpired("ffmpeg", timeout)

        def fake_popen(args, **kw):
            captured.append(args)
            return FakeProc()

        m = sm.ScrcpyMirror(object(), "S", Path("fake.jar"), "fake_ffmpeg.exe",
                            720, 404, hwaccel="d3d11va")
        with mock.patch.object(sm.subprocess, "Popen", side_effect=fake_popen), \
                mock.patch.object(sm.threading, "Thread"):
            m._start_ffmpeg()
        args = captured[0]
        self.assertNotIn("nobuffer", args)
        self.assertIn("-hwaccel", args)
        self.assertEqual(args[args.index("-hwaccel") + 1], "d3d11va")
        self.assertIn("low_delay", args)

    def test_real_ffmpeg_probe_when_available(self):
        ff = AdbClient.ffmpeg_path()
        if not ff or not Path(ff).exists():
            self.skipTest("内置 ffmpeg 不存在")
        d = hwdec.probe_hwaccels(ff, timeout=10)
        self.assertIn("none", d["usable"])
        self.assertIn(d["preferred"], d["usable"])


if __name__ == "__main__":
    unittest.main()
