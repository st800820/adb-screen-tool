# -*- coding: utf-8 -*-
"""真投屏窗：scrcpy H.264 视频流 → 内置 ffmpeg 软解 → 实时画面（v1.20.0 从 control.py 拆出）。"""
from tool_log import log_warn
import time
from pathlib import Path

from PySide6.QtCore import Qt, QThreadPool, QTimer
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QHBoxLayout, QLabel, QPushButton,
    QSizePolicy, QVBoxLayout,
)

from ...core.adb import AdbClient, Worker, _keep
from ...core.paths import asset_path


class ScreenMirrorDialog(QDialog):
    """真投屏：scrcpy H.264 视频流 → 内置 ffmpeg 软解 → 实时画面（视频流镜像）。

    与「触控镜像」的区别：触控镜像是 screencap 轮询（约 0.8 s/帧）；本窗走 scrcpy 视频流，
    画面随编码器出帧刷新（弱盒子实测 8~15 fps，静止画面不重复出帧属正常）。
    交互：勾选「鼠标直控」后，画面内点击=点按、拖拽=滑动（scrcpy 触控通道，失败回退 adb input）。
    """

    POLL_MS = 33

    def __init__(self, main):
        super().__init__(main)
        from scrcpy_mirror import QUALITY_PRESETS
        self.main = main
        self.mirror = None
        self.session_ok = False      # 控制通道就绪（同一 scrcpy 会话的 control socket）
        self._touch_on = True
        self._press_pos = None
        self._dev_wh = (1080, 1920)
        self._last_seq = 0
        self._frames = 0
        self._t_first = 0.0
        self._t_stat = 0.0
        self._ended = False
        # v1.20.0（#7）：握手与鼠标注入都在后台线程，UI 线程不再阻塞 1.7~2.3 s
        self._workers = []
        self._inject_pool = QThreadPool()
        self._inject_pool.setMaxThreadCount(1)   # 串行注入，保证点击/滑动顺序
        self._conn_gen = 0
        self._connecting = False
        self._closing = False
        self._presets = QUALITY_PRESETS
        self.setWindowTitle("真投屏（视频流镜像）")
        self.resize(1020, 680)
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(8)

        head = QHBoxLayout()
        title = QLabel("真投屏")
        title.setObjectName("DialogTitle")
        head.addWidget(title)
        self.lbl_dev = QLabel(f"{self.main.serial}")
        self.lbl_dev.setObjectName("Hint")
        head.addWidget(self.lbl_dev)
        head.addStretch(1)
        lab = QLabel("画质")
        lab.setObjectName("FieldLabel")
        head.addWidget(lab)
        self.cmb_quality = QComboBox()
        for name, *_rest in self._presets:
            self.cmb_quality.addItem(name)
        self.cmb_quality.setCurrentIndex(1)
        self.cmb_quality.setFixedWidth(88)
        self.cmb_quality.currentIndexChanged.connect(lambda *_: self.reconnect())
        head.addWidget(self.cmb_quality)
        self.chk_touch = QCheckBox("鼠标直控")
        self.chk_touch.setChecked(True)
        self.chk_touch.setToolTip("画面上点击=点按、拖拽=滑动（scrcpy 触控通道；不可用时回退 adb input）")
        self.chk_touch.toggled.connect(self._toggle_touch)
        head.addWidget(self.chk_touch)
        self.chk_hwdec = QCheckBox("硬解加速")
        self.chk_hwdec.setChecked(bool(self.main.cfg["mirror_hwaccel"]))
        self.chk_hwdec.setToolTip("实跑探测 D3D11VA / DXVA2 / CUDA 等硬件解码，不可用时自动回退软解")
        self.chk_hwdec.toggled.connect(
            lambda v: self.main.cfg.__setitem__("mirror_hwaccel", bool(v)))
        head.addWidget(self.chk_hwdec)
        self.btn_reconnect = QPushButton("重新连接")
        self.btn_reconnect.setObjectName("SoftButton")
        self.btn_reconnect.clicked.connect(self.reconnect)
        head.addWidget(self.btn_reconnect)
        btn_close = QPushButton("关闭")
        btn_close.clicked.connect(self.close)
        head.addWidget(btn_close)
        root.addLayout(head)

        self.view = QLabel("正在连接视频流…")
        self.view.setObjectName("PreviewBox")
        self.view.setAlignment(Qt.AlignCenter)
        self.view.setMinimumSize(960, 520)
        self.view.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.view.setCursor(Qt.PointingHandCursor)
        self.view.mousePressEvent = self._press
        self.view.mouseReleaseEvent = self._release
        root.addWidget(self.view, 1)

        self.status = QLabel("准备中…")
        self.status.setObjectName("Hint")
        self.status.setWordWrap(True)
        root.addWidget(self.status)

        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(self.POLL_MS)
        self.drain_timer = QTimer(self)
        self.drain_timer.timeout.connect(self._drain)
        self.drain_timer.start(4000)
        self._start_all()

    # ---------- 会话 ----------
    def _screen_wh(self):
        try:
            out = self.main.adb.shell_on(self.main.serial, "wm size", timeout=10)
            seg = out.strip().splitlines()[-1]
            wh = tuple(int(x) for x in seg.split(":")[1].strip().split("x"))
            if len(wh) == 2:
                return wh
        except Exception as exc:
            log_warn("control_dialogs.screen_mirror", exc)
        return (1920, 1080)

    def _set_connecting(self, on):
        self._connecting = bool(on)
        try:
            self.cmb_quality.setEnabled(not on)
            self.btn_reconnect.setEnabled(not on)
        except RuntimeError:
            pass

    def _start_all(self):
        """异步握手：wm size + scrcpy/ffmpeg 连接放 Worker，UI 立即返回（v1.20.0 #7）。"""
        self._stop_all()
        if not self.main.connected or not self.main.serial:
            self.status.setText("未连接设备。")
            return
        self._conn_gen += 1
        gen = self._conn_gen
        self._ended = False
        self._set_connecting(True)
        idx = max(0, self.cmb_quality.currentIndex())
        name, max_size, long_side, mbps, fps = self._presets[idx]
        use_hw = self.chk_hwdec.isChecked()
        self.status.setText(f"正在连接视频流（{name}：长边 {max_size} / {fps} fps）…")
        self.view.setText("正在连接视频流…")

        def job():
            return self._connect_mirror(long_side, max_size, mbps, fps, use_hw)

        def done(res):
            if gen != self._conn_gen or self._closing:
                # 关窗/切画质竞态：过期连接结果直接停掉，不留残留 server
                m = res.get("mirror")
                if m is not None:
                    try:
                        m.stop()
                    except Exception as exc:
                        log_warn("control_dialogs.screen_mirror", exc)
                return
            self._on_connected(res, name)

        def fail(msg):
            if gen != self._conn_gen or self._closing:
                return
            self._set_connecting(False)
            self.view.setText("视频流启动失败")
            self.status.setText(f"视频流启动失败：{str(msg)[:140]}")

        w = Worker(job)
        w.signals.done.connect(done)
        w.signals.fail.connect(fail)
        QThreadPool.globalInstance().start(w)
        _keep(self, w)

    def _connect_mirror(self, long_side, max_size, mbps, fps, use_hw=False):
        """真握手（后台线程执行，绝不碰 Qt 控件）。"""
        dev_wh = self._screen_wh()
        from scrcpy_mirror import ScrcpyMirror, box_for
        from hwdec import probe_hwaccels
        ff = AdbClient.ffmpeg_path()
        if not ff or not Path(ff).exists():
            return {"error": "no_ffmpeg"}
        info = probe_hwaccels(ff) if use_hw else {"usable": ["none"], "preferred": "none"}
        hw = info["preferred"] if use_hw else "none"
        bw, bh = box_for(dev_wh, long_side)
        m = ScrcpyMirror(self.main.adb, self.main.serial,
                         asset_path("scrcpy-server.jar"), ff, bw, bh, hwaccel=hw)
        t0 = time.time()
        try:
            m.start(max_size=max_size, bit_rate=mbps * 1_000_000, max_fps=fps)
        except Exception as exc:
            log_warn("control_dialogs.screen_mirror", exc)
            try:
                m.stop()
            except Exception as exc:
                log_warn("control_dialogs.screen_mirror", exc)
            raise
        return {"mirror": m, "bw": bw, "bh": bh, "dev_wh": dev_wh,
                "elapsed": time.time() - t0,
                "hw_usable": info.get("usable", ["none"]), "hw_used": hw}

    def _on_connected(self, res, name):
        if res.get("error") == "no_ffmpeg":
            self._set_connecting(False)
            self.status.setText("未找到内置 ffmpeg，无法解码视频流（真投屏依赖 ffmpeg 软解）。")
            self.view.setText("缺少 ffmpeg")
            return
        m = res["mirror"]
        bw, bh = res["bw"], res["bh"]
        dev_w, dev_h = res["dev_wh"]
        # 视频方向可能与 wm size（自然方向）相反（手机横屏）：按视频宽高比校正设备坐标空间
        if (m.width > m.height) != (dev_w > dev_h):
            dev_w, dev_h = dev_h, dev_w
        self._dev_wh = (dev_w, dev_h)
        m.set_screen_size(dev_w, dev_h)
        self.mirror = m
        self._last_seq = 0
        self._frames = 0
        self._t_first = time.time()
        self._t_stat = 0.0
        self.view.setText("已连接，等待首帧…")
        self.session_ok = bool(getattr(m, "control_ready", False))
        self._touch_on = self.chk_touch.isChecked()
        self._set_connecting(False)
        usable = res.get("hw_usable") or ["none"]
        self.chk_hwdec.setEnabled(len(usable) > 1)
        hw_used = getattr(m, "hwaccel", "none")
        dec = "软解" if hw_used == "none" else f"硬解 {hw_used}"
        if getattr(m, "hwaccel_fallback", False):
            dec += "（初始化失败已回退软解）"
        note = "" if self.session_ok else "；控制通道未就绪，鼠标走 adb input 注入"
        self.status.setText(
            f"已连接：编码 {m.width}×{m.height} → 显示 {bw}×{bh}（{name}，{dec}），"
            f"握手 {res['elapsed']:.1f}s；静止画面编码器不重复出帧{note}。")

    def _stop_all(self):
        self._conn_gen += 1
        self._set_connecting(False)
        self._stop_mirror()

    def _stop_mirror(self):
        if self.mirror is not None:
            try:
                self.mirror.stop()
            except Exception as exc:
                log_warn("control_dialogs.screen_mirror", exc)
        self.mirror = None
        self.session_ok = False

    def reconnect(self):
        self._start_all()

    def _toggle_touch(self, on):
        self._touch_on = bool(on)

    def _drain(self):
        if self.mirror is not None and self.session_ok:
            try:
                self.mirror.drain_control()
            except Exception as exc:
                log_warn("control_dialogs.screen_mirror", exc)

    # ---------- 画面 ----------
    def _tick(self):
        m = self.mirror
        if m is None:
            return
        got = m.latest()
        if got and got[0] != self._last_seq:
            self._last_seq = got[0]
            img = QImage(got[1], m.box_w, m.box_h, m.box_w * 3, QImage.Format_RGB888)
            pm = QPixmap.fromImage(img.copy())
            self.view.setPixmap(pm.scaled(self.view.size(), Qt.KeepAspectRatio,
                                          Qt.SmoothTransformation))
            self._frames += 1
        now = time.time()
        if now - self._t_stat < 0.5:
            return
        self._t_stat = now
        fps = m.decoded / max(0.001, now - self._t_first)
        note = ""
        if (m.eof or not m.alive) and not self._ended:
            self._ended = True
            self.view.setText("视频流已结束（设备断开或编码器停止）")
            note = " · 视频流已结束" + (f"（{m.stream_error[:60]}）" if m.stream_error else "")
        elif m.stream_error:
            note = f" · {m.stream_error[:60]}"
        idx = max(0, self.cmb_quality.currentIndex())
        self.status.setText(
            f"编码 {m.width}×{m.height} → 显示 {m.box_w}×{m.box_h} · 平均 {fps:.1f} fps · "
            f"已解码 {m.decoded} 帧 · 画质 {self._presets[idx][0]} · "
            f"鼠标{('直控中' if self.session_ok else '注入（adb input）') if self._touch_on else '直控关闭'}{note}")

    # ---------- 鼠标 → 注入 ----------
    def _to_device(self, pos):
        """画面区坐标 → 设备坐标（按实际显示 pixmap 的居中偏移换算）。"""
        pm = self.view.pixmap()
        if pm is not None and not pm.isNull():
            pw, ph = pm.width(), pm.height()
        else:
            pw, ph = self.view.width(), self.view.height()
        iw, ih = self._dev_wh
        ox, oy = (self.view.width() - pw) / 2, (self.view.height() - ph) / 2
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
        serial = self.main.serial
        m = self.mirror
        fast = self.session_ok and self._touch_on and m is not None

        def job():
            if is_tap:
                if fast:
                    m.tap(*d1)
                else:
                    self.main.adb.shell_on(serial, f"input tap {d1[0]} {d1[1]}", timeout=15)
            elif fast:
                m.swipe(d1[0], d1[1], d2[0], d2[1], 220)
            else:
                self.main.adb.shell_on(
                    serial, f"input swipe {d1[0]} {d1[1]} {d2[0]} {d2[1]} 220", timeout=15)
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
            log_warn("control_dialogs.screen_mirror", exc)

    def closeEvent(self, e):
        self._closing = True
        self.timer.stop()
        self.drain_timer.stop()
        self._stop_all()
        super().closeEvent(e)

