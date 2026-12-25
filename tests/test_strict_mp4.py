import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from adbtool import strict_check_mp4  # noqa: E402
from mp4mux import H264Mp4Muxer  # noqa: E402


class StrictMp4CheckTests(unittest.TestCase):
    """v1.18.1：录制完成自动严格容器校验（含 mvhd/tkhd/mdhd 长度下限、
    stts/stsz/stco 一致性与偏移越界、CFR 判定）。"""

    @staticmethod
    def _make_valid(path):
        with tempfile.TemporaryDirectory() as spool:
            mux = H264Mp4Muxer(width=16, height=16, spool_dir=spool)
            mux.sps = b"\x67\x42\x00\x1e"
            mux.pps = b"\x68\xce\x06\xe2"
            mux._pts = [0, 100_000, 200_000, 300_000]
            mux._samples = [mux._store_sample(x) for x in (b"A", b"BC", b"GH", b"DEF")]
            mux._sync = [1]
            mux.finalize(path)
        return path.read_bytes()

    def test_valid_muxed_mp4_is_cfr(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "ok.mp4"
            self._make_valid(path)
            ok, msg, cfr, detail = strict_check_mp4(path)
            self.assertTrue(ok, msg)
            self.assertTrue(cfr, detail)
            self.assertEqual(detail["tracks"], 1)

    def test_truncated_file_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "broken.mp4"
            data = self._make_valid(path)
            path.write_bytes(data[:len(data) // 2])
            ok, msg, _, _ = strict_check_mp4(path)
            self.assertFalse(ok)
            self.assertIn("非法", msg)

    def test_short_mvhd_rejected(self):
        """历史 bug：mvhd 少 2 字节（108→106）必须被拒绝。"""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "short_mvhd.mp4"
            data = bytearray(self._make_valid(path))
            i = data.index(b"mvhd") - 4
            data[i:i + 4] = (106).to_bytes(4, "big")
            path.write_bytes(bytes(data))
            ok, msg, _, _ = strict_check_mp4(path)
            self.assertFalse(ok)
            self.assertIn("mvhd", msg)

    def test_bad_stco_offset_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bad_stco.mp4"
            data = bytearray(self._make_valid(path))
            i = data.index(b"stco")
            n = int.from_bytes(data[i + 8:i + 12], "big")
            self.assertGreaterEqual(n, 1)
            q = i + 12 + 4 * (n - 1)
            data[q:q + 4] = (0x7FFFFFFF).to_bytes(4, "big")
            path.write_bytes(bytes(data))
            ok, msg, _, _ = strict_check_mp4(path)
            self.assertFalse(ok)
            self.assertIn("stco", msg)


if __name__ == "__main__":
    unittest.main()
