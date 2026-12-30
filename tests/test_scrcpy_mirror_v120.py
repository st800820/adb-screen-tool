"""v1.20.0 #8/#9：drain_control 锁与异常恢复、_feed 有界队列解耦。"""
import io
import subprocess
import sys
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import scrcpy_mirror as sm  # noqa: E402
import scrcpy_touch as st  # noqa: E402


class FakeAdb:
    serial = "WRONG_SERIAL"

    def __init__(self):
        self.calls = []

    def shell_on(self, serial, cmd, timeout=10):
        self.calls.append(("shell_on", serial, cmd))
        return ""

    def shell(self, cmd, timeout=10):
        self.calls.append(("shell", cmd))
        return ""

    def run(self, args, timeout=10):
        self.calls.append(("run", args))
        return 0, "", ""


class FakeSock:
    def __init__(self, error=None, recv_data=b""):
        self.error = error
        self.recv_data = recv_data
        self.blocking = True
        self.timeout = None
        self.recvs = 0

    def setblocking(self, flag):
        self.blocking = bool(flag)

    def settimeout(self, t):
        self.timeout = t

    def recv(self, n):
        self.recvs += 1
        if self.error is not None:
            raise self.error
        if self.recv_data:
            data = self.recv_data
            self.recv_data = b""
            return data
        raise BlockingIOError()

    def sendall(self, data):
        if self.blocking:
            return
        raise BlockingIOError("非阻塞模式")

    def close(self):
        pass


class FakeStdin:
    """模拟 ffmpeg 卡住时 write 无限阻塞，直到 terminate 后抛 BrokenPipeError。"""

    def __init__(self, block=False):
        self.block = block
        self.release = threading.Event()
        self.chunks = []
        self.closed = False

    def write(self, data):
        if self.block:
            self.release.wait(5)
            if self.block:
                raise BrokenPipeError("ffmpeg terminated")
        self.chunks.append(data)
        return len(data)

    def flush(self):
        pass

    def close(self):
        self.closed = True
        self.release.set()


class FakeProc:
    def __init__(self, stdin=None):
        self.stdin = stdin
        self.stdout = io.BytesIO()
        self.stderr = io.BytesIO()
        self.terminated = False
        self.killed = False
        self.waited = False

    def wait(self, timeout=None):
        if self.stdin is not None and getattr(self.stdin, "block", False) and not self.terminated:
            raise subprocess.TimeoutExpired([], timeout or 0)
        self.waited = True
        return 0

    def terminate(self):
        self.terminated = True
        if self.stdin is not None:
            self.stdin.block = False
            self.stdin.release.set()

    def kill(self):
        self.killed = True
        self.terminate()

    def poll(self):
        return 0 if self.terminated else None


class DrainControlTests(unittest.TestCase):
    def test_restores_blocking_and_timeout_on_oserror(self):
        m = sm.ScrcpyMirror(FakeAdb(), "SER", "jar", "ffmpeg", 960, 540)
        sock = FakeSock(error=OSError("connection reset"))
        m.ctrl_sock = sock
        m.drain_control()
        self.assertTrue(sock.blocking)
        self.assertEqual(sock.timeout, 1.0)
        self.assertEqual(sock.recvs, 1)

    def test_shares_ctrl_lock_with_send_touch(self):
        m = sm.ScrcpyMirror(FakeAdb(), "SER", "jar", "ffmpeg", 960, 540)
        sock = FakeSock()
        m.ctrl_sock = sock
        m.width, m.height = 960, 540
        entered = threading.Event()

        def worker():
            with m._ctrl_lock:
                entered.set()
                time.sleep(0.15)

        t = threading.Thread(target=worker, daemon=True)
        t.start()
        time.sleep(0.03)
        done = threading.Event()
        t2 = threading.Thread(target=lambda: (m.drain_control(), done.set()), daemon=True)
        t2.start()
        time.sleep(0.05)
        self.assertFalse(done.is_set(), "drain_control 应与 _send_touch 共用 _ctrl_lock")
        t.join(1)
        t2.join(1)
        self.assertTrue(done.is_set())

    def test_touch_session_drain_restores_state(self):
        s = st.TouchSession(FakeAdb(), "SER", Path("jar"), 1920, 1080)
        sock = FakeSock(error=OSError("reset"))
        s.sock = sock
        s.drain()
        self.assertTrue(sock.blocking)
        self.assertEqual(sock.timeout, 1.0)


class FeedQueueTests(unittest.TestCase):
    def _mirror(self, stdin=None):
        m = sm.ScrcpyMirror(FakeAdb(), "SER", "jar", "ffmpeg", 960, 540)
        m.proc = FakeProc(stdin)
        return m

    def test_feed_is_bounded_and_never_blocks_on_stalled_stdin(self):
        stdin = FakeStdin(block=True)
        m = self._mirror(stdin)
        t0 = time.time()
        for i in range(30):
            m._feed(f"frame-{i}".encode())
        self.assertLess(time.time() - t0, 0.3)
        self.assertEqual(len(m._feed_q), m._feed_max)
        self.assertGreater(m.feed_dropped, 0)
        # 队列里应是最新的帧
        self.assertEqual(m._feed_q[-1][1], b"frame-29")

    def test_config_frames_not_dropped_when_queue_full(self):
        m = self._mirror(FakeStdin(block=True))
        for i in range(8):
            m._feed(f"f{i}".encode())
        m._feed(b"SPS-PPS", config=True)
        self.assertEqual(len(m._feed_q), m._feed_max)
        self.assertIn((True, b"SPS-PPS"), list(m._feed_q))

    def test_feed_loop_writes_all_and_closes_stdin(self):
        stdin = FakeStdin()
        m = self._mirror(stdin)
        m._feed(b"a", config=True)
        m._feed(b"b")
        m._feed_closed = True
        m._feed_loop()
        self.assertEqual(b"".join(stdin.chunks), b"ab")
        self.assertTrue(stdin.closed)

    def test_feed_loop_marks_stream_error_on_broken_pipe(self):
        class BrokenStdin:
            closed = False

            def write(self, data):
                raise BrokenPipeError()

            def flush(self):
                pass

            def close(self):
                self.closed = True

        m = self._mirror(BrokenStdin())
        m._feed(b"a")
        m._feed_loop()
        self.assertEqual(m.stream_error, "ffmpeg 解码进程已退出")
        self.assertTrue(m._feed_closed)

    def test_stop_terminates_ffmpeg_and_unblocks_feed_thread(self):
        stdin = FakeStdin(block=True)
        m = self._mirror(stdin)
        m._feed(b"first")
        th = threading.Thread(target=m._feed_loop, name="test-feed", daemon=True)
        th.start()
        time.sleep(0.05)
        proc = m.proc
        t0 = time.time()
        m.stop()
        self.assertLess(time.time() - t0, 3.0)
        self.assertTrue(proc.terminated)
        self.assertIsNone(m.proc)
        self.assertTrue(stdin.closed)
        th.join(1)
        self.assertFalse(th.is_alive())


if __name__ == "__main__":
    unittest.main()
