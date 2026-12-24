import tempfile
import unittest
from pathlib import Path

from src.mp4mux import H264Mp4Muxer


class SmoothTimestampMuxTests(unittest.TestCase):
    """v1.17.1：smooth_video 只重排 PTS（规整为 CFR），不复制压缩样本。

    旧实现复制最近帧的样本填洞 → 同一 P 帧（frame_num 不变）被送进解码器两次，
    ffmpeg 报 `illegal short term buffer state detected` / `Missing reference picture`
    （电视盒子 800x448 录 4 秒实测 90+ 条）。空洞本就表示「画面没变化」，
    重排 PTS 与「上一帧多显示一会儿」视觉等价，且码流 100% 合法。
    """

    @staticmethod
    def _mdat_payload(data):
        mdat_type = data.index(b"mdat")
        mdat_start = mdat_type + 4
        mdat_size = int.from_bytes(data[mdat_type - 4:mdat_type], "big")
        return data[mdat_start:mdat_type - 4 + mdat_size]

    @staticmethod
    def _stts(data):
        """返回视频轨 stts 的 [(样本数, 时长微秒), ...]。"""
        i = data.index(b"stts")
        n = int.from_bytes(data[i + 8:i + 12], "big")
        out, p = [], i + 12
        for _ in range(n):
            cnt = int.from_bytes(data[p:p + 4], "big")
            delta = int.from_bytes(data[p + 4:p + 8], "big")
            out.append((cnt, delta))
            p += 8
        return out

    def _make_muxer(self, tmp, pts=None):
        mux = H264Mp4Muxer(width=16, height=16, spool_dir=tmp)
        mux.sps = b"\x67\x42\x00\x1e"
        mux.pps = b"\x68\xce\x06\xe2"
        mux._pts = list(pts or [0, 100_000, 200_000, 1_200_000])
        mux._samples = [mux._store_sample(x) for x in
                        (b"A", b"BC", b"GH", b"DEF")[:len(mux._pts)]]
        mux._sync = [1]
        return mux

    def test_smoothing_keeps_samples_and_makes_cfr(self):
        with tempfile.TemporaryDirectory() as tmp:
            mux = self._make_muxer(tmp)
            self.assertTrue(mux.smooth_video(min_fps=10, max_fps=10))
            # 样本数不变、压缩数据一个字节都没动
            self.assertEqual(len(mux._samples), 4)
            self.assertEqual(len(mux._pts), 4)
            gaps = [mux._pts[i] - mux._pts[i - 1] for i in range(1, 4)]
            self.assertEqual(len(set(gaps)), 1, gaps)  # 恒定帧率
            self.assertEqual(mux._pts[0], 0)
            self.assertAlmostEqual(sum(gaps) + gaps[0], 1_200_000, delta=4)

            output = Path(tmp) / "smoothed.mp4"
            mux.finalize(output)

            data = output.read_bytes()
            self.assertEqual(self._mdat_payload(data), b"ABCGHDEF")
            stts = self._stts(data)
            self.assertEqual(len(stts), 1)            # 单条 stts = 严格 CFR
            cnt, delta = stts[0]
            self.assertEqual(cnt, 4)
            self.assertAlmostEqual(cnt * delta, 1_200_000, delta=4)

    def test_already_cfr_is_left_untouched(self):
        with tempfile.TemporaryDirectory() as tmp:
            mux = self._make_muxer(tmp, pts=[0, 100_000, 200_000, 300_000])
            self.assertFalse(mux.smooth_video())
            self.assertEqual(mux._pts, [0, 100_000, 200_000, 300_000])

    def test_pad_to_extends_tail_duration_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            mux = self._make_muxer(tmp, pts=[0, 100_000, 200_000])
            self.assertTrue(mux.pad_to(1_000_000))     # 墙钟 1.0 秒
            self.assertFalse(mux.pad_to(150_000))      # 更短的目标不覆盖
            self.assertEqual(len(mux._pts), 3)         # 不追加重复样本
            output = Path(tmp) / "padded.mp4"
            mux.finalize(output)
            stts = self._stts(output.read_bytes())
            total = sum(c * d for c, d in stts)
            self.assertGreaterEqual(total, 1_000_000)
            self.assertLessEqual(total, 1_150_000)

    def test_pad_to_handles_nonzero_pts_origin(self):
        # 电视盒子 scrcpy PTS 原点约 3.9e10（开机微秒计时），不是 0
        base = 39_000_000_000
        with tempfile.TemporaryDirectory() as tmp:
            mux = self._make_muxer(tmp, pts=[base + 0, base + 100_000, base + 200_000])
            self.assertTrue(mux.pad_to(1_000_000))
            self.assertTrue(mux.smooth_video())
            self.assertEqual(mux._pts[0], base)
            gaps = [mux._pts[i] - mux._pts[i - 1] for i in range(1, 3)]
            self.assertEqual(gaps[0], gaps[1])
            self.assertAlmostEqual(3 * gaps[0], 1_000_000, delta=4)

    def test_audio_samples_untouched_alongside_video(self):
        with tempfile.TemporaryDirectory() as tmp:
            mux = self._make_muxer(tmp)
            self.assertTrue(mux.smooth_video())
            mux.set_audio_config(b"\x12\x10")
            mux.add_audio_frame(0, b"AAC1")
            mux.add_audio_frame(23_220, b"AAC2")
            output = Path(tmp) / "smoothed-audio.mp4"
            mux.finalize(output)

            payload = self._mdat_payload(output.read_bytes())
            self.assertEqual(payload, b"ABCGHDEF" + b"AAC1AAC2")


if __name__ == "__main__":
    unittest.main()
