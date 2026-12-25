import struct
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import scrcpy_mirror as sm  # noqa: E402
import scrcpy_touch as st  # noqa: E402


class BoxForTests(unittest.TestCase):
    def test_landscape_and_portrait(self):
        self.assertEqual(sm.box_for((1920, 1080), 960), (960, 540))
        self.assertEqual(sm.box_for((1080, 1920), 960), (540, 960))
        self.assertEqual(sm.box_for((1920, 1080), 1280), (1280, 720))
        self.assertEqual(sm.box_for((1920, 1080), 640), (640, 360))

    def test_result_is_even_and_bounded(self):
        for wh in ((1920, 1080), (1366, 768), (1280, 720), (2560, 1600), (800, 1280)):
            for side in (641, 960, 1000):
                bw, bh = sm.box_for(wh, side)
                self.assertEqual(bw % 2, 0)
                self.assertEqual(bh % 2, 0)
                self.assertLessEqual(max(bw, bh), side + 1)
                self.assertAlmostEqual(bw / bh, wh[0] / wh[1], delta=0.02)

    def test_invalid_screen_wh_fallback(self):
        bw, bh = sm.box_for((0, 0), 960)
        self.assertEqual(bw, 960)
        self.assertEqual(bh % 2, 0)

    def test_presets_are_ordered(self):
        names = [p[0] for p in sm.QUALITY_PRESETS]
        self.assertEqual(names, ["流畅", "标准", "清晰"])
        for name, max_size, long_side, mbps, fps in sm.QUALITY_PRESETS:
            self.assertEqual(len(name) > 0, True)
            self.assertGreaterEqual(max_size, long_side)
            self.assertGreater(mbps, 0)
            self.assertGreater(fps, 0)


class TouchMsgTests(unittest.TestCase):
    """scrcpy 2.4 INJECT_TOUCH_EVENT：32 字节大端逐字段对齐（v1.19 修正错位）。"""

    def test_layout_size(self):
        self.assertEqual(struct.calcsize(">BBQIIHHHII"), 32)
        msg = st.touch_msg(st.ACTION_DOWN, 100, 200, 1920, 1080)
        self.assertEqual(len(msg), 32)
        self.assertEqual(msg[0], 0x02)
        self.assertEqual(msg[1], 0)

    def test_down_fields(self):
        msg = st.touch_msg(st.ACTION_DOWN, 100, 200, 1920, 1080)
        self.assertEqual(struct.unpack(">BBQIIHHHII", msg),
                         (0x02, 0, 0xFFFFFFFFFFFFFFFF, 100, 200, 1920, 1080,
                          0xFFFF, 1, 1))

    def test_up_fields_are_zeroed(self):
        msg = st.touch_msg(st.ACTION_UP, 100, 200, 1920, 1080)
        self.assertEqual(struct.unpack(">BBQIIHHHII", msg),
                         (0x02, 1, 0xFFFFFFFFFFFFFFFF, 100, 200, 1920, 1080, 0, 0, 0))

    def test_move_fields(self):
        msg = st.touch_msg(st.ACTION_MOVE, 5, 6, 640, 360)
        self.assertEqual(struct.unpack(">BBQIIHHHII", msg),
                         (0x02, 2, 0xFFFFFFFFFFFFFFFF, 5, 6, 640, 360, 0xFFFF, 0, 1))

    def test_down_pressure_lands_at_offset_22(self):
        msg = st.touch_msg(st.ACTION_DOWN, 1, 2, 3, 4)
        self.assertEqual(msg[22:24], b"\xff\xff")      # pressure
        self.assertEqual(msg[24:28], b"\x00\x00\x00\x01")  # action_button
        self.assertEqual(msg[28:32], b"\x00\x00\x00\x01")  # buttons


class VideoCoordTests(unittest.TestCase):
    """v1.19：鼠标直控坐标必须换算到视频坐标空间（否则服务端再放大 ~2 倍）。"""

    def _mirror(self, **kw):
        m = sm.ScrcpyMirror(None, "SER", "jar", "ffmpeg", 960, 540, **kw)
        m.width, m.height = 960, 544        # 握手 meta：1920x1080 编码为 960x544
        return m

    def test_physical_to_video_scaling(self):
        m = self._mirror(screen_w=1920, screen_h=1080)
        self.assertEqual(m.to_video_xy(522, 326), (261, 164))
        self.assertEqual(m.to_video_xy(0, 0), (0, 0))
        self.assertEqual(m.to_video_xy(1920, 1080), (959, 543))   # 夹在视频边界内

    def test_identity_without_screen_size_or_when_equal(self):
        m = self._mirror()
        self.assertEqual(m.to_video_xy(522, 326), (522, 326))
        m.set_screen_size(960, 544)
        self.assertEqual(m.to_video_xy(522, 326), (522, 326))

    def test_set_screen_size(self):
        m = self._mirror()
        m.set_screen_size(1920, 1080)
        self.assertEqual((m.screen_w, m.screen_h), (1920, 1080))


if __name__ == "__main__":
    unittest.main()
