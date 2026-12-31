# -*- coding: utf-8 -*-
"""命令行入口：自检 --check、scrcpy 自测、ffmpeg 自测与 GUI 启动。"""

from tool_log import log_warn
import os
import sys
import json
import re
import time
import subprocess
import datetime

from pathlib import Path
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QMessageBox

from .app import MainWindow
from .core.adb import AdbClient
from .core.constants import APP_NAME, APP_VERSION, REMOTE_TMP
from .core.media import analyze_mp4_video
from .core.paths import app_dir, app_subdir, asset_path
from .ui.theme import _bootstrap_fonts


def _check_scrcpy(adb, serial, say, out_dir):
    """screenrecord 输出异常时的兜底复验：用默认 scrcpy 引擎录 5 秒并校验产物。

    电视盒子等弱设备上设备端 screenrecord 可能只写出 1 帧 / 0.0 秒的空壳文件
    （容器合法但无法播放）。旧自检只校验 box 齐全就判「通过」，结论误导。
    这里按界面默认参数（长边 800、平滑补帧、MP4 直出）复验，录制期间注入滑动
    制造画面变化，验收标准：≥5 帧、≥2 秒、≥1 个关键帧。
    """
    import threading
    from scrcpy_record import ScrcpyRecorder
    local = out_dir / f"record_scrcpy_{datetime.datetime.now():%Y%m%d%H%M%S}.mp4"
    secs = 5.0
    say("    设备端 screenrecord 输出不可用，改用默认 scrcpy 引擎复验…")
    rec = ScrcpyRecorder(adb, serial, asset_path("scrcpy-server.jar"))
    sw, sh = 1080, 1920
    try:
        m = re.search(r"(\d+)x(\d+)", adb.shell("wm size", timeout=10))
        if m:
            sw, sh = int(m.group(1)), int(m.group(2))
    except Exception as exc:
        log_warn("adbtool.cli", exc)

    def _motion():
        for i in range(int(secs) - 1):
            try:
                if i % 2 == 0:
                    cmd = (f"input swipe {sw // 2} {sh * 3 // 4} "
                           f"{sw // 4} {sh // 4} 300")
                else:
                    cmd = (f"input swipe {sw // 4} {sh // 4} "
                           f"{sw // 2} {sh * 3 // 4} 300")
                adb.shell(cmd, timeout=15)
            except Exception as exc:
                log_warn("adbtool.cli", exc)
            time.sleep(1.0)

    try:
        rec.start(local, mode="mp4", audio=False, max_size=800,
                  bit_rate=4_000_000, smooth=True)
        th = threading.Thread(target=_motion, daemon=True)
        th.start()
        end = time.time() + secs
        while time.time() < end and not rec.stream_error:
            rec.pump(0.4)
        rec.stop()
    except Exception as exc:
        log_warn("adbtool.cli", exc)
        try:
            rec.stop()
        except Exception as exc:
            log_warn("adbtool.cli", exc)
        say(f"    scrcpy 复验失败：{exc}")
        return False
    if not local.exists() or local.stat().st_size == 0:
        say(f"    scrcpy 复验失败：未生成文件（{rec.stream_error or '未收到画面帧'}）")
        return False
    info = analyze_mp4_video(local)
    detail = (f"视频轨 {info['frames']} 帧 / {info['seconds']:.1f} 秒，关键帧 {rec.keyframes}"
              if info else "MP4 无法解析")
    ok = bool(info and info["frames"] >= 5 and info["seconds"] >= 2.0
              and rec.keyframes >= 1 and not rec.stream_error)
    say(f"    scrcpy 录像 {local.name}  {local.stat().st_size} 字节  {detail}  "
        f"{'通过' if ok else '失败'}")
    if rec.stream_error:
        say(f"    视频流异常：{rec.stream_error}")
    return ok


def _check_record(adb, serial, say):
    """录屏链路自检：唤醒屏幕 → 录制 6 秒 → 拉回本地 → 校验 MP4 索引。

    走的是与界面完全相同的 AdbClient 代码路径（含中文路径中转拉取），
    因此可以验证打包版的真实行为。设备端 screenrecord 输出异常（只出 1 帧
    空壳文件）时，自动改用默认 scrcpy 引擎复验（_check_scrcpy）。
    """
    remote = "/sdcard/_adbtool_selftest.mp4"
    out_dir = app_subdir("selftest")
    out_dir.mkdir(parents=True, exist_ok=True)
    local = out_dir / f"record_{datetime.datetime.now():%Y%m%d%H%M%S}.mp4"
    say("    唤醒屏幕（Android 11+ 息屏时 screenrecord 会直接失败）")
    adb.wake_screen(serial)
    time.sleep(0.8)
    caps = adb.screenrecord_caps(serial)
    say(f"    能力探测：不限时={caps.get('unlimited')} "
        f"单段上限={caps.get('max_sec')}秒 硬上限={caps.get('hard_cap')} "
        f"webm={caps.get('webm')}")
    cmd = ["shell", "screenrecord", "--bit-rate", "4000000",
           "--time-limit", "6", remote]
    proc = adb.spawn(cmd, serial)
    t0 = time.time()
    while proc.poll() is None and time.time() - t0 < 45:
        time.sleep(0.3)
    try:
        out = proc.stdout.read().decode("utf-8", "replace")
    except Exception as exc:
        log_warn("adbtool.cli", exc)
        out = ""
    if out.strip():
        say(f"    设备端输出：{out.strip()[:160]}")
    rc, o, e = adb.pull(remote, str(local), timeout=180)
    try:
        adb.shell_on(serial, f"rm -f {remote}", timeout=20)
    except Exception as exc:
        log_warn("adbtool.cli", exc)
    if local.exists() and local.stat().st_size > 0:
        blob = local.read_bytes()
        # 容器结构校验：ftyp/moov/mdat 三个顶层 box 必须齐全且顺序合法。
        # 旧实现只看「moov 是否在文件尾部」——Android 6 盒子 screenrecord
        # 把 moov 写在文件头，被误判为失败。
        boxes = []
        off = 0
        while off + 8 <= len(blob):
            size = int.from_bytes(blob[off:off + 4], "big")
            typ = blob[off + 4:off + 8]
            if size == 1 and off + 16 <= len(blob):
                size = int.from_bytes(blob[off + 8:off + 16], "big")
            if size < 8:
                break
            boxes.append(typ.decode("latin-1", "replace"))
            off += size
        good = ("ftyp" in boxes and "moov" in boxes and "mdat" in boxes)
        info = analyze_mp4_video(local) if good else None
        detail = ""
        if info:
            detail = f"　视频轨 {info['frames']} 帧 / {info['seconds']:.1f} 秒"
        say(f"    录像 {local.name}  {len(blob)} 字节  顶层 box={boxes[:6]}  "
            f"ftyp/moov/mdat={'通过' if good else '失败'}{detail}")
        if good and info and (info["frames"] < 2 or info["seconds"] < 1.0):
            say("    [!] 设备端 screenrecord 输出异常（帧数/时长为 0，编码器过慢或不可用）")
            return _check_scrcpy(adb, serial, say, out_dir)
        return good
    say(f"    拉取失败：{(o + e).strip()[:160]}")
    return False


def cli_check(argv):
    """--check 入口：任何未预期异常都要落盘成报告（窗口版 exe 看不到 traceback）。"""
    try:
        return _cli_check(argv)
    except Exception as exc:
        import traceback
        report = ("=" * 60 + "\nADB Screen Tool 自检\n" + "=" * 60 + "\n"
                  f"!! 自检过程异常：{type(exc).__name__}: {exc}\n\n"
                  + traceback.format_exc())
        try:
            report_dir = app_subdir("selftest")
            report_dir.mkdir(parents=True, exist_ok=True)
            (report_dir / "check_report.txt").write_text(report, encoding="utf-8")
        except Exception as exc:
            log_warn("adbtool.cli", exc)
        print(report)
        if "--quiet" not in argv:
            try:
                QApplication.instance() or QApplication(sys.argv)
                QMessageBox.warning(None, "ADB Screen Tool 自检",
                                    "自检过程异常：\n" + report[-1200:])
            except Exception as exc:
                log_warn("adbtool.cli", exc)
        return 1


def _cli_check(argv):
    """命令行自检模式：验证 adb 定位、版本、连接与截屏链路是否可用。

    用法：ADB_Screen_Tool.exe --check [ip[:port] | 设备序列号]

    窗口版 exe 无控制台，故结果同时写入 <程序目录>/output/selftest/check_report.txt，
    并弹出对话框提示；退出码 0 = 通过，1 = 失败。
    """
    idx = argv.index("--check")
    rest = argv[idx + 1:]
    target_arg = rest[0] if rest else ""
    lines = []
    ok_all = True
    serial = None  # adb 未找到时下面的分支不会赋值，避免 --with-record 处 UnboundLocalError

    def say(text=""):
        lines.append(text)
        try:
            print(text)
        except UnicodeEncodeError:
            # 窗口版 exe 在 GBK 控制台下遇到特殊符号不能崩掉自检
            enc = getattr(sys.stdout, "encoding", None) or "gbk"
            print(text.encode(enc, "replace").decode(enc, "replace"))

    say("=" * 60)
    say("ADB Screen Tool 自检")
    say("=" * 60)
    say(f"[1] 程序目录 : {app_dir()}")
    adb = AdbClient()
    say(f"[2] adb 路径 : {adb.adb_path or '未找到（请检查内置 platform-tools）'}")
    if not adb.adb_path:
        ok_all = False
        say("!! 自检失败：未找到 adb")
    else:
        say(f"[3] adb 版本 : {adb.version()}")

    if ok_all and target_arg:
        devs = {s: st for s, st in adb.devices()}
        if target_arg in devs and devs[target_arg] == "device":
            serial = target_arg
            say(f"[4] 使用已连接设备 {serial}（{devs.get(serial)}）")
        else:
            # 仅当第二个参数是纯数字才当端口（如 --check 192.168.1.5 5555 --with-record）；
            # 旧写法 int(rest[1]) 遇到 --with-record 会 ValueError 崩溃且不写报告
            port = 5555
            if len(rest) > 1 and rest[1].isdigit():
                port = int(rest[1])
            say(f"[4] 连接 {target_arg}:{port}")
            ok, msg, target = adb.connect(target_arg, port)
            state = adb.get_state(target)
            say(f"    connect -> {ok} | {msg} | state={state!r}")
            if not (ok and state == "device"):
                ok_all = False
                say("!! 自检失败：无法连接设备")
                serial = None
            else:
                serial = target

        if ok_all and serial:
            adb.serial = serial
            say("[5] 截屏链路")
            out_dir = app_subdir("selftest")
            out_dir.mkdir(parents=True, exist_ok=True)
            target_png = out_dir / f"{datetime.datetime.now():%Y%m%d%H%M%S}.png"
            data = b""
            # 息屏 / 锁屏时 screencap 会失败，先唤醒再截
            try:
                adb.wake_screen(serial)
            except Exception as exc:
                log_warn("adbtool.cli", exc)
            time.sleep(0.6)
            try:
                si = AdbClient._startupinfo()
                proc = subprocess.Popen(
                    [adb.adb_path] + adb._s(["exec-out", "screencap", "-p"]),
                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, startupinfo=si)
                data, _ = proc.communicate(timeout=40)
            except Exception as exc:
                log_warn("adbtool.cli", exc)
                data = b""
            if data[:4] == b"\x89PNG":
                target_png.write_bytes(data)
                say("    exec-out 直出成功")
            else:
                rc, o, e = adb.run(adb._s(["shell", "screencap", "-p", REMOTE_TMP]), timeout=40)
                rc2, o2, e2 = adb.pull(REMOTE_TMP, str(target_png), timeout=120)
                adb.shell(f"rm -f {REMOTE_TMP}", timeout=20)
                say(f"    回退到 screencap+pull：{rc}/{rc2}")
            if target_png.exists():
                blob = target_png.read_bytes()
                good = blob[:4] == b"\x89PNG" and len(blob) > 0
                say(f"    截图 {target_png.name}  {len(blob)} 字节  PNG={blob[:4].hex()}  "
                    f"{'通过' if good else '失败'}")
                if not good:
                    hint = adb.screen_state_text(serial)
                    if hint:
                        say(f"    屏幕状态：{hint}")
                ok_all = good
            else:
                ok_all = False
                say("!! 自检失败：截图未生成")
                hint = adb.screen_state_text(serial)
                if hint:
                    say(f"    屏幕状态：{hint}")
    elif ok_all:
        say("[4] 未指定目标，跳过连接与截屏测试")

    if serial and "--with-record" in argv:
        # 录屏自检独立于截屏结果：锁屏状态下截屏可能失败，但录屏可正常工作
        say("[6] 录屏链路")
        ok_all = _check_record(adb, serial, say) and ok_all

    say("-" * 60)
    say("自检结论：" + ("全部通过" if ok_all else "存在失败项"))
    report = "\n".join(lines)

    try:
        report_dir = app_subdir("selftest")
        report_dir.mkdir(parents=True, exist_ok=True)
        (report_dir / "check_report.txt").write_text(report, encoding="utf-8")
    except Exception as exc:
        log_warn("adbtool.cli", exc)
    if "--quiet" not in argv:
        try:
            QApplication.instance() or QApplication(sys.argv)
            box = QMessageBox()
            box.setWindowTitle("ADB Screen Tool 自检")
            box.setIcon(QMessageBox.Information if ok_all else QMessageBox.Warning)
            box.setText(report)
            box.setStandardButtons(QMessageBox.Ok)
            # 自动关闭，避免无人值守场景挂起
            QTimer.singleShot(5000, box.accept)
            box.exec()
        except Exception as exc:
            log_warn("adbtool.cli", exc)
    return 0 if ok_all else 1


def cli_merge_test(argv) -> int:
    """命令行自检：验证打包产物内置的 MP4 合并模块可用。

    用法： ADB_Screen_Tool.exe --merge-test <分段目录>
    在该目录下找 _partNN 命名的 MP4，合并成一个并校验容器结构。
    """
    idx = argv.index("--merge-test")
    src_dir = Path(argv[idx + 1]) if len(argv) > idx + 1 else app_dir()
    print("=" * 60)
    print("ADB Screen Tool 合并模块自检")
    print("=" * 60)
    print(f"[1] 分段目录 : {src_dir}")
    try:
        import mp4merge
    except Exception as exc:
        log_warn("adbtool.cli", exc)
        print(f"[2] 导入 mp4merge 失败：{exc}")
        print("自检结论：失败")
        return 1
    print("[2] 导入 mp4merge 成功")

    segs = sorted(str(p) for p in src_dir.glob("*_part*.mp4"))
    if len(segs) < 2:
        print(f"[3] 目录下不足 2 个分段（找到 {len(segs)} 个）")
        print("自检结论：失败")
        return 1
    print(f"[3] 待合并分段 {len(segs)} 个")
    total = 0.0
    for s in segs:
        d = mp4merge.probe_duration(s)
        total += d
        print(f"    {Path(s).name}  {Path(s).stat().st_size} 字节  {d:.3f}s")

    out = src_dir / "_mergetest_merged.mp4"
    ok, msg = mp4merge.merge_segments(segs, out)
    print(f"[4] 合并：{'成功' if ok else '失败'} - {msg}")
    if not ok or not out.exists():
        print("自检结论：失败")
        return 1
    dst = mp4merge.probe_duration(out)
    blob = out.read_bytes()
    good = b"ftyp" in blob[:64] and b"moov" in blob[-262144:]
    print(f"[5] 合并后时长 {dst:.3f}s（源合计 {total:.3f}s，差 {abs(total - dst):.3f}s）")
    print(f"[6] 容器结构 ftyp/moov：{'完整' if good else '缺失'}")
    try:
        out.unlink()
    except OSError:
        pass
    good = good and abs(total - dst) < 0.5
    print("-" * 60)
    print(f"自检结论：{'全部通过' if good else '存在失败项'}")
    return 0 if good else 1


def main():
    render_dir = None
    if "--render" in sys.argv:
        idx = sys.argv.index("--render")
        render_dir = sys.argv[idx + 1] if len(sys.argv) > idx + 1 else str(app_subdir("ui"))
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

    if "--merge-test" in sys.argv:
        return cli_merge_test(sys.argv)

    if "--scrcpy-test" in sys.argv:
        # scrcpy 自测：M1 落盘 .h264 检查 NAL 结构；加 mp4 参数则走 M2 封装并做质量分析
        import threading
        from scrcpy_record import ScrcpyRecorder, inspect_h264
        idx = sys.argv.index("--scrcpy-test")
        serial = sys.argv[idx + 1] if len(sys.argv) > idx + 1 else ""
        secs = float(sys.argv[idx + 2]) if len(sys.argv) > idx + 2 else 5
        rest = sys.argv[idx + 3:]
        mode = "mp4" if "mp4" in rest else "raw"
        want_audio = "audio" in rest
        adb = AdbClient(AdbClient.locate())
        adb.serial = serial
        name = "scrcpy_m2.mp4" if mode == "mp4" else "scrcpy_m1.h264"
        out = app_dir() / "temp" / name
        out.parent.mkdir(parents=True, exist_ok=True)
        rec = ScrcpyRecorder(adb, serial, asset_path("scrcpy-server.jar"))
        try:
            # 息屏/梦镜时编码器几乎不出帧，先唤醒（v1.3 同款处理）
            try:
                adb.wake_screen(serial)
            except Exception as exc:
                log_warn("adbtool.cli", exc)
            time.sleep(0.8)
            # 坐标按设备实际分辨率换算——旧实现写死手机坐标（600 1400），在 1920x1080
            # 电视上落在屏幕外，滑不动 → 静屏 → 帧数/时长判失败。
            # 必须在 rec.start() 之前查：录制中电视响应 wm size 可能慢到 1.7 秒，
            # 这段时间编码器已在出帧、被 pad_to 计入，成片会比请求时长多 1~2 秒。
            sw, sh = 1080, 1920
            try:
                m = re.search(r"(\d+)x(\d+)", adb.shell("wm size", timeout=10))
                if m:
                    sw, sh = int(m.group(1)), int(m.group(2))
            except Exception as exc:
                log_warn("adbtool.cli", exc)
            rec.start(out, mode=mode, audio=want_audio)
            print(f"[i] 已连接（{mode} 模式{'，请求音频' if want_audio else ''}），"
                  f"开始收流 {secs} 秒…")
            # 录制期间注入滑动，产生动态画面（否则静屏时编码器几乎不出帧，验收指标失真）
            def _motion():
                for i in range(max(0, int(secs) - 1)):
                    try:
                        if i % 2 == 0:
                            cmd = (f"input swipe {sw // 2} {sh * 3 // 4} "
                                   f"{sw // 4} {sh // 4} 300")
                        else:
                            cmd = (f"input swipe {sw // 4} {sh // 4} "
                                   f"{sw // 2} {sh * 3 // 4} 300")
                        adb.shell(cmd, timeout=15)
                    except Exception as exc:
                        log_warn("adbtool.cli", exc)
                    time.sleep(1.0)
            th = threading.Thread(target=_motion, daemon=True)
            th.start()
            n = rec.pump(secs)
            # 先停录再等注入线程：pad_to 按 stop() 时刻的墙钟补尾帧，
            # 若先 th.join(2) 会把等待时间也算进成片时长（6 秒任务报 9.6 秒）
            rec.stop()
            th.join(timeout=2)
            audio_info = ""
            if want_audio and mode == "mp4":
                audio_info = (f"，音频帧 {rec.audio_frame_count}"
                              if rec.audio_active
                              else f"，音频不可用（{rec.audio_note}）")
            print(f"[i] 收到 {n} 字节，{rec.frame_count} 帧"
                  + (f"，分辨率 {rec.width}x{rec.height}" if mode == "mp4" else "")
                  + audio_info)
        except Exception as exc:
            log_warn("adbtool.cli", exc)
            print(f"[X] 失败：{exc}")
            rec.stop()
            return 1
        rec.stop()
        if mode == "mp4":
            print(f"[i] 文件：{out}（{out.stat().st_size if out.exists() else 0} 字节）")
            info = analyze_mp4_video(out)
            if not info:
                print("[X] M2 未通过：MP4 结构无法解析")
                return 1
            print(f"[i] 时长 {info['seconds']:.2f}s，帧数 {info['frames']}，"
                  f"平均 fps {info['fps']:.1f}，最长间隔 {info['max_gap']:.2f}s")
            ok = info["frames"] >= 10 and info["seconds"] > secs * 0.5
            print("[OK] M2 通过：MP4 可解析" if ok
                  else "[X] M2 未通过：帧数或时长异常")
            return 0 if ok else 1
        info = inspect_h264(out)
        print(f"[i] 文件：{out}（{info.get('size', 0)} 字节）")
        print(f"[i] NAL 统计：{info.get('detail') or info.get('error')}")
        print("[OK] M1 通过：H.264 码流可解析" if info.get("ok")
              else "[X] M1 未通过：缺少 SPS/PPS/IDR，码流可能不是 raw H.264")
        return 0 if info.get("ok") else 1

    if "--ffmpeg-test" in sys.argv:
        # 打包后验证内置 ffmpeg 物化与可用性（faststart 重封装依赖）
        p = AdbClient.ffmpeg_path()
        if p and Path(p).exists():
            try:
                r = subprocess.run([p, "-version"], capture_output=True, timeout=60)
                line = r.stdout.decode("utf-8", "replace").splitlines()[0]
                print(f"[OK] ffmpeg 就绪：{p}")
                print(f"     {line}")
                return 0
            except Exception as exc:
                log_warn("adbtool.cli", exc)
                print(f"[X] ffmpeg 执行失败：{exc}")
                return 1
        print(f"[X] ffmpeg 未找到（path={p or '空'}）")
        return 1

    if "--hwdec-test" in sys.argv:
        # 打包后验证内置 ffmpeg 真实硬件解码探测（实跑 H.264 样本，非只看 -hwaccels）
        from hwdec import probe_hwaccels
        p = AdbClient.ffmpeg_path()
        info = probe_hwaccels(p, refresh=True)
        ok = "none" in info["usable"]
        print(("[OK] " if ok else "[X] ") +
              f"硬件解码探测：编译支持={info['methods']} 实跑可用={info['usable']} "
              f"首选={info['preferred']}（{info['note']}）")
        return 0 if ok else 1

    if "--selftest-net" in sys.argv:
        # 打包后验证 HTTPS 是否可用（ssl/OpenSSL 是否被正确收集）
        try:
            import urllib.request as _u
            req = _u.Request("https://api.github.com/repos/st800820/adb-screen-tool/releases/latest",
                             headers={"User-Agent": f"ADB-Screen-Tool/{APP_VERSION}"})
            with _u.urlopen(req, timeout=10) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            print(f"[OK] HTTPS 可用，最新发布：{data.get('tag_name')}")
            return 0
        except Exception as exc:
            log_warn("adbtool.cli", exc)
            print(f"[X] HTTPS 不可用：{exc}")
            return 1

    if "--pair" in sys.argv:
        # 无 GUI 的命令行配对入口：python src/adbtool.py --pair <ip:port> <6位配对码>
        idx = sys.argv.index("--pair")
        rest = sys.argv[idx + 1:]
        address = rest[0] if len(rest) > 0 else ""
        code = rest[1] if len(rest) > 1 else ""
        ok, text = AdbClient().pair(address, code)
        print(("[OK] 配对成功：" if ok else "[X] 配对失败：") + text)
        return 0 if ok else 1

    if "--check" in sys.argv:
        return cli_check(sys.argv)

    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setStyle("Fusion")
    _bootstrap_fonts()

    win = MainWindow()
    if "--size" in sys.argv:
        try:
            i = sys.argv.index("--size")
            w, h = sys.argv[i + 1].lower().split("x")
            win.resize(int(w), int(h))
        except Exception as exc:
            log_warn("adbtool.cli", exc)
    if "--dark" in sys.argv and not win.cfg["dark_mode"]:
        # 仅内存覆盖，不写回 config.json（渲染验证用）
        win.cfg.data["dark_mode"] = True
        win.apply_theme()
    win.show()

    if render_dir:
        out = Path(render_dir)
        out.mkdir(parents=True, exist_ok=True)
        app.processEvents()
        time.sleep(0.4)
        app.processEvents()
        titles = [n for n, _ in MainWindow.NAV]
        for i in range(len(win.pages)):
            win.nav.setCurrentRow(i)
            app.processEvents()
            time.sleep(0.25)
            app.processEvents()
            win.grab().save(str(out / f"{i + 1:02d}_{titles[i]}.png"))
        print(f"UI screenshots saved to: {out}")
        return 0

    app.exec()
    return 0
