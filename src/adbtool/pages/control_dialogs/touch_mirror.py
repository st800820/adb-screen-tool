# -*- coding: utf-8 -*-
"""触控镜像窗：screencap 轮询 + scrcpy 控制通道直控（v1.20.0 从 control.py 拆出）。"""
from tool_log import log_warn
from PySide6.QtCore import Qt, QThreadPool, QTimer
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout,
)

from ...core.adb import Worker, _keep
from ...core.paths import asset_path


class TouchMirrorDialog(QDialog):
    """触控镜像窗：截屏轮询实时画面 + scrcpy 触控注入（对标开心电视助手直控）。

    画面：exec-out screencap 轮询（约 0.8s/帧，带宽占用远低于视频流）；
    注入：scrcpy 控制通道（低延迟），不可用时自动回退 adb input tap/swipe。
    """

    REFRESH_MS = 800

    def __init__(self, main):
        super().__init__(main)
        self.main = main
        self.session = None       # scrcpy TouchSession
        self.session_ok = False
        self._press_pos = None
        self._img_size = (0, 0)
        self._busy = False
        # v1.20.0（#7）：触控会话握手与鼠标注入都放后台线程，不阻塞 UI
        self._workers = []
        self._inject_pool = QThreadPool()
        self._inject_pool.setMaxThreadCount(1)
        self._session_gen = 0
        self._closing = False
        self.setWindowTitle("触控镜像（鼠标直控设备）")
        self.resize(430, 720)
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(8)

        head = QHBoxLayout()
        title = QLabel("触控镜像")
        title.setObjectName("DialogTitle")
        head.addWidget(title)
        head.addStretch(1)
        head.addWidget(QLabel(f"{self.main.serial}"))
        root.addLayout(head)

        self.preview = QLabel("正在建立画面…")
        self.preview.setObjectName("PreviewBox")
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setMinimumSize(380, 500)
        self.preview.setCursor(Qt.PointingHandCursor)
        self.preview.mousePressEvent = self._press
        self.preview.mouseReleaseEvent = self._release
        root.addWidget(self.preview, 1)

        self.status = QLabel("启动中…")
        self.status.setObjectName("Hint")
        self.status.setWordWrap(True)
        root.addWidget(self.status)
        row = QHBoxLayout()
        self.chk_session = QCheckBox("scrcpy 触控注入（推荐，低延迟）")
        self.chk_session.setChecked(True)
        self.chk_session.toggled.connect(self._rebuild_session)
        row.addWidget(self.chk_session)
        row.addStretch(1)
        btn_close = QPushButton("关闭")
        btn_close.clicked.connect(self.close)
        row.addWidget(btn_close)
        root.addLayout(row)

        wh = self._screen_wh()
        self.wh = wh
        self._start_session()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh_preview)
        self.timer.start(self.REFRESH_MS)
        self.drain_timer = QTimer(self)
        self.drain_timer.timeout.connect(self._drain)
        self.drain_timer.start(4000)
        self.refresh_preview()

    # ---------- 会话 ----------
    def _screen_wh(self):
        try:
            out = self.main.adb.shell("wm size")
            seg = out.strip().splitlines()[-1]
            wh = tuple(int(x) for x in seg.split(":")[1].strip().split("x"))
            if len(wh) == 2:
                return wh
        except Exception as exc:
            log_warn("control_dialogs.touch_mirror", exc)
        return (1080, 1920)

    def _start_session(self):
        """异步建立 scrcpy 触控会话（v1.20.0 #7）。"""
        self._stop_session()
        self._session_gen += 1
        gen = self._session_gen
        if not self.chk_session.isChecked():
            return
        self.status.setText("正在建立 scrcpy 触控通道…")

        def job():
            from scrcpy_touch import TouchSession
            s = TouchSession(
                self.main.adb, self.main.serial,
                asset_path("scrcpy-server.jar"), self.wh[0], self.wh[1])
            s.start()
            return s

        def done(s):
            if gen != self._session_gen or self._closing:
                try:
                    s.stop()
                except Exception as exc:
                    log_warn("control_dialogs.touch_mirror", exc)
                return
            self.session = s
            self.session_ok = True
            self.status.setText("scrcpy 触控注入已启用。")

        def fail(msg):
            if gen != self._session_gen or self._closing:
                return
            self.session = None
            self.session_ok = False
            self.status.setText(
                f"scrcpy 触控不可用（{str(msg)[:80]}），已回退 adb input 注入。")

        w = Worker(job)
        w.signals.done.connect(done)
        w.signals.fail.connect(fail)
        QThreadPool.globalInstance().start(w)
        _keep(self, w)

    def _stop_session(self):
        self._session_gen += 1
        if self.session:
            try:
                self.session.stop()
            except Exception as exc:
                log_warn("control_dialogs.touch_mirror", exc)
        self.session = None
        self.session_ok = False

    def _rebuild_session(self):
        self._start_session()

    def _drain(self):
        if self.session_ok and self.session:
            self.session.drain()

    # ---------- 画面 ----------
    def refresh_preview(self):
        if self._busy or not self.main.connected:
            return
        self._busy = True
        adb = self.main.adb
        serial = self.main.serial

        def job():
            rc, out, err = adb.run(
                ["-s", serial, "exec-out", "screencap", "-p"],
                timeout=20, binary=True)
            return out if rc == 0 and out[:4] == b"\x89PNG" else b""

        def done(blob):
            self._busy = False
            if blob:
                pm = QPixmap()
                pm.loadFromData(blob, "PNG")
                self._img_size = (pm.width(), pm.height())
                self.preview.setPixmap(pm.scaled(
                    self.preview.size(), Qt.KeepAspectRatio,
                    Qt.SmoothTransformation))
                if not self.status.text():
                    self.status.setText(
                        "鼠标点击=点按，拖拽=滑动；画面每 0.8 秒刷新。")

        def fail(e):
            self._busy = False
            self.preview.setText("画面获取失败（设备断开？）")

        _keep(self.main, self.main_page_worker(job, on_done=done, on_fail=fail))

    def main_page_worker(self, fn, on_done=None, on_fail=None):
        w = Worker(fn)
        if on_done:
            w.signals.done.connect(on_done)
        if on_fail:
            w.signals.fail.connect(on_fail)
        QThreadPool.globalInstance().start(w)
        return w

    # ---------- 鼠标 → 注入 ----------
    def _to_device(self, pos):
        """预览区坐标 → 设备坐标（保持纵横比映射）。"""
        pm = self.preview.pixmap()
        if pm is not None:
            pw, ph = pm.width(), pm.height()
        else:
            pw, ph = self.preview.width(), self.preview.height()
        iw, ih = self._img_size or self.wh
        if not iw or not ih:
            return 0, 0
        ox, oy = (self.preview.width() - pw) / 2, (self.preview.height() - ph) / 2
        x = (pos.x() - ox) / max(pw, 1) * iw
        y = (pos.y() - oy) / max(ph, 1) * ih
        return int(max(0, min(iw - 1, x))), int(max(0, min(ih - 1, y)))

    def _press(self, e):
        if e.button() == Qt.LeftButton:
            self._press_pos = e.position().toPoint()

    def _release(self, e):
        if self._press_pos is None:
            return
        p1, p2 = self._press_pos, e.position().toPoint()
        self._press_pos = None
        d1 = self._to_device(p1)
        dist = ((p2.x() - p1.x()) ** 2 + (p2.y() - p1.y()) ** 2) ** 0.5
        is_tap = dist < 8
        d2 = None if is_tap else self._to_device(p2)
        session_ok = self.session_ok

        def job():
            if is_tap:
                if session_ok:
                    self.session.tap(*d1)
                else:
                    self.main.adb.shell(f"input tap {d1[0]} {d1[1]}", timeout=15)
            elif session_ok:
                self.session.swipe(d1[0], d1[1], d2[0], d2[1], 220)
            else:
                self.main.adb.shell(
                    f"input swipe {d1[0]} {d1[1]} {d2[0]} {d2[1]} 220", timeout=15)
            return True

        def done(_ok):
            if is_tap:
                self._record_pointer("tap", d1[0], d1[1])
            else:
                self._record_pointer("swipe", d1[0], d1[1], d2[0], d2[1], 220)

        def fail(msg):
            self.status.setText(f"注入失败：{str(msg)[:80]}")

        w = Worker(job)
        w.signals.done.connect(done)
        w.signals.fail.connect(fail)
        self._inject_pool.start(w)
        _keep(self, w)

    def _record_pointer(self, op, *args):
        """录制自动化脚本时把鼠标点击/滑动记入脚本（ControlPage.record_pointer）。"""
        try:
            ctl = self.main.page("远程控制")
            if ctl is not None and hasattr(ctl, "record_pointer"):
                ctl.record_pointer(op, *args)
        except Exception as exc:
            log_warn("control_dialogs.touch_mirror", exc)

    def closeEvent(self, e):
        self._closing = True
        self.timer.stop()
        self.drain_timer.stop()
        self._stop_session()
        super().closeEvent(e)

