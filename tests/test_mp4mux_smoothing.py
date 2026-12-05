import tempfile
import unittest
from pathlib import Path

from src.mp4mux import H264Mp4Muxer


class SmoothSampleMuxTests(unittest.TestCase):
    def _make_muxer(self, tmp):
        mux = H264Mp4Muxer(width=16, height=16, spool_dir=tmp)
        mux.sps = b"\x67\x42\x00\x1e"
        mux.pps = b"\x68\xce\x06\xe2"
        mux._pts = [0, 100_000, 200_000, 1_200_000]
        mux._samples = [mux._store_sample(x) for x in
                        (b"A", b"BC", b"GH", b"DEF")]
        mux._sync = [1]
        self.assertTrue(mux.smooth_video(min_fps=10, max_fps=10))
        return mux

    @staticmethod
    def _mdat_payload(data):
        mdat_type = data.index(b"mdat")
        mdat_start = mdat_type + 4
        mdat_size = int.from_bytes(data[mdat_type - 4:mdat_type], "big")
        return data[mdat_start:mdat_type - 4 + mdat_size]

    def test_finalize_rewrites_referenced_samples_after_smoothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            mux = self._make_muxer(tmp)
            # The fourth frame is far away in time, so smoothing repeats the
            # third sample without writing another copy to the source spool.
            mux._pts = [0, 100_000, 200_000, 1_200_000]
            mux._samples = [mux._store_sample(x) for x in
                            (b"A", b"BC", b"GH", b"DEF")]
            mux._sync = [1]
            self.assertTrue(mux.smooth_video(min_fps=10, max_fps=10))

            output = Path(tmp) / "smoothed.mp4"
            mux.finalize(output)

            data = output.read_bytes()
            payload = self._mdat_payload(data)
            self.assertEqual(payload, b"A" + b"BC" + b"GH" * 10 + b"DEF")
            self.assertEqual(payload.count(b"GH"), 10)

    def test_audio_samples_follow_rebuilt_video_samples(self):
        with tempfile.TemporaryDirectory() as tmp:
            mux = self._make_muxer(tmp)
            mux.set_audio_config(b"\x12\x10")
            mux.add_audio_frame(0, b"AAC1")
            mux.add_audio_frame(23_220, b"AAC2")
            output = Path(tmp) / "smoothed-audio.mp4"
            mux.finalize(output)

            payload = self._mdat_payload(output.read_bytes())
            self.assertEqual(payload, b"A" + b"BC" + b"GH" * 10 + b"DEF" + b"AAC1AAC2")


if __name__ == "__main__":
    unittest.main()

