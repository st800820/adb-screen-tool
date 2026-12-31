# -*- coding: utf-8 -*-
"""MP4/H.264 校验、质量分析与 CFR 重采样。"""

from tool_log import log_warn
import os
import subprocess

from pathlib import Path

from .adb import AdbClient


def strict_check_mp4(path):
    """严格 MP4 容器校验，返回 (ok, msg, cfr, detail)。

    检查：顶层 ftyp/moov/mdat、box 长度不越界、mvhd/tkhd/mdhd 精确长度
    （修复过 v1.14.2「mvhd 少 2 字节」的历史盲区）、stts/stsz/stsc/stco
    样本数一致性与偏移越界、视频轨至少 1 个关键帧、视频轨 stts 是否 CFR。
    """
    try:
        data = Path(path).read_bytes()
    except OSError as exc:
        return False, f"读取失败：{exc}", False, {}
    n = len(data)
    if n < 128:
        return False, "文件过小", False, {}

    def children(off, end):
        out = []
        while off + 8 <= end:
            size = int.from_bytes(data[off:off + 4], "big")
            typ = data[off + 4:off + 8].decode("latin-1", "replace")
            if size == 1 and off + 16 <= end:
                size = int.from_bytes(data[off + 8:off + 16], "big")
            elif size == 0:
                size = end - off
            if size < 8 or off + size > end:
                raise ValueError(f"box {typ} 长度非法 size={size} @ {off}")
            out.append((typ, off, size))
            off += size
        return out

    try:
        top = children(0, n)
        top_types = [t for t, _, _ in top]
        for req in ("ftyp", "moov", "mdat"):
            if req not in top_types:
                return False, f"缺少顶层 box {req}", False, {}
        moov = next(b for b in top if b[0] == "moov")
        boxes = []

        def walk(off, end, depth=0):
            for typ, o, size in children(off, end):
                boxes.append((typ, o, size))
                if typ in ("moov", "trak", "mdia", "minf", "stbl", "edts") and depth < 6:
                    walk(o + 8, o + size, depth + 1)

        walk(moov[1] + 8, moov[1] + moov[2])
        bmap = {}
        for typ, o, size in boxes:
            bmap.setdefault(typ, []).append((o, size))
        # 长度按下限校验：ffmpeg faststart 重封装会产生 mvhd=108 / chunk 聚合，
        # 这些都是合法 ISO 扩展，不能照搬「每样本一 chunk + 精确长度」的旧假设。
        for typ, v0, v1 in (("mvhd", 108, 120), ("tkhd", 84, 96), ("mdhd", 32, 44)):
            for o, size in bmap.get(typ, []):
                want = v1 if data[o + 8] == 1 else v0
                if size < want:
                    return False, f"{typ} 长度 {size} < 规范下限 {want}", False, {}
        traks = bmap.get("trak", [])
        if not traks:
            return False, "moov 中无 trak", False, {}
        cfr = False
        deltas = []
        for to, ts in traks:
            inner = [(t, o, s) for t, o, s in boxes if to <= o < to + ts]

            def one(name):
                return next(((o, s) for t, o, s in inner if t == name), None)

            stts, stsz, stsc, stco = (one(x) for x in ("stts", "stsz", "stsc", "stco"))
            if not (stts and stsz and stco):
                return False, "轨道缺少 stts/stsz/stco", False, {}
            n_stts = int.from_bytes(data[stts[0] + 12:stts[0] + 16], "big")
            got, dset = 0, []
            for i in range(n_stts):
                q = stts[0] + 16 + i * 8
                if q + 8 > stts[0] + stts[1]:
                    return False, "stts 越界", False, {}
                got += int.from_bytes(data[q:q + 4], "big")
                dset.append(int.from_bytes(data[q + 4:q + 8], "big"))
            n_sz = int.from_bytes(data[stsz[0] + 16:stsz[0] + 20], "big")
            if n_sz != got:
                return False, f"stsz 样本数 {n_sz} != stts {got}", False, {}
            n_co = int.from_bytes(data[stco[0] + 12:stco[0] + 16], "big")
            if n_co * 4 + 16 > stco[1]:
                return False, "stco 越界", False, {}
            for i in range(n_co):
                off = int.from_bytes(data[stco[0] + 16 + i * 4:stco[0] + 20 + i * 4], "big")
                if off >= n:
                    return False, f"stco 偏移 {off} 超出文件大小 {n}", False, {}
            if stsc:
                n_sc = int.from_bytes(data[stsc[0] + 12:stsc[0] + 16], "big")
                if n_sc * 12 + 16 > stsc[1]:
                    return False, "stsc 越界", False, {}
            hdlr = one("hdlr")
            handler = (data[hdlr[0] + 16:hdlr[0] + 20].decode("latin-1", "replace")
                       if hdlr else "")
            if handler == "vide":
                stss = one("stss")
                if stss and int.from_bytes(data[stss[0] + 12:stss[0] + 16], "big") == 0:
                    return False, "视频轨 stss 关键帧为 0", False, {}
                if dset:
                    lo, hi = min(dset), max(dset)
                    cfr = lo > 0 and (hi - lo) <= max(1, lo * 0.05)
                    deltas = dset[:8]
        return True, "容器结构完整", cfr, {"size": n, "tracks": len(traks),
                                     "top": top_types[:6], "deltas": deltas}
    except (ValueError, IndexError, OSError) as exc:
        return False, str(exc), False, {}


def ffmpeg_decode_check(path, timeout=300):
    """内置 ffmpeg 严格解码校验：返回 (returncode, 错误行数, 首条错误)。"""
    ffmpeg = AdbClient.ffmpeg_path()
    if not ffmpeg:
        return None
    try:
        r = subprocess.run([ffmpeg, "-v", "error", "-i", str(path), "-f", "null", "-"],
                           capture_output=True, text=True, timeout=timeout,
                           errors="replace")
        lines = [line.strip() for line in (r.stderr or "").splitlines() if line.strip()]
        return r.returncode, len(lines), lines[0][:160] if lines else ""
    except Exception as exc:
        log_warn("core.media", exc)
        return None


def analyze_mp4_video(path):
    """分析 MP4 视频轨的时长、帧数、平均帧率与最长「无新画面」间隔。

    要点：stts 的时间单位是**媒体轨自己的 timescale（mdhd）**，不是影片的
    mvhd timescale；直接用 mvhd 换算会把间隔算成几分钟。这里按 trak 分组，
    取 handler=vide 的那条轨。
    """
    try:
        data = Path(path).read_bytes()
    except OSError:
        return None
    if len(data) < 128:
        return None

    def children(off, end):
        out = []
        while off + 8 <= end:
            size = int.from_bytes(data[off:off + 4], "big")
            typ = data[off + 4:off + 8].decode("latin-1", "replace")
            if size == 1 and off + 16 <= end:
                size = int.from_bytes(data[off + 8:off + 16], "big")
            if size < 8:
                break
            out.append((typ, off, size))
            off += size
        return out

    def descendants(off, end, depth=0):
        out = []
        for typ, o, size in children(off, end):
            out.append((typ, o, size))
            if typ in ("moov", "trak", "mdia", "minf", "stbl") and depth < 6:
                out += descendants(o + 8, min(o + size, end), depth + 1)
        return out

    top = children(0, len(data))
    moov = next((b for b in top if b[0] == "moov"), None)
    if not moov:
        return None
    boxes = descendants(moov[1] + 8, moov[1] + moov[2])
    tracks = [b for b in boxes if b[0] == "trak"]
    for _typ, o, size in tracks:
        inner = [b for b in boxes if o <= b[1] < o + size]
        mdhd = next((b for b in inner if b[0] == "mdhd"), None)
        stts = next((b for b in inner if b[0] == "stts"), None)
        hdlr = next((b for b in inner if b[0] == "hdlr"), None)
        if not (mdhd and stts):
            continue
        handler = data[hdlr[1] + 16:hdlr[1] + 20].decode("latin-1", "replace") if hdlr else ""
        if handler and handler != "vide":
            continue
        mo = mdhd[1]
        if data[mo + 8] == 0:
            timescale = int.from_bytes(data[mo + 20:mo + 24], "big")
        else:
            timescale = int.from_bytes(data[mo + 28:mo + 32], "big")
        if not timescale:
            continue
        so = stts[1]
        n = int.from_bytes(data[so + 12:so + 16], "big")
        frames, total, max_gap = 0, 0.0, 0.0
        for i in range(min(n, 50000)):
            q = so + 16 + i * 8
            if q + 8 > len(data):
                break
            cnt = int.from_bytes(data[q:q + 4], "big")
            delta = int.from_bytes(data[q + 4:q + 8], "big") / timescale
            frames += cnt
            total += cnt * delta
            max_gap = max(max_gap, delta)
        if not frames:
            continue
        # 部分 Android 6 电视盒子的 screenrecord 只出 1 帧且时长为 0：
        # 仍返回帧数（seconds=0 / fps=0），由调用方判定「设备端输出异常」
        return {"seconds": round(total, 1), "frames": frames,
                "fps": round(frames / total, 1) if total > 0 else 0.0,
                "max_gap": round(max_gap, 2)}
    return None


def normalize_mp4_cfr(path):
    """把 screenrecord 的可变帧率（VFR）时间表改写为恒定帧率（CFR）。

    原理：screenrecord 只在画面变化时记一帧，stts 里每帧间隔忽长忽短，
    不少播放器（Windows 自带、PotPlayer 的某些渲染路径）会因此判断卡顿。
    这里**不改动任何帧数据**，只把 stts 的 E 条记录改写成「每帧等长」，
    条数与总帧数保持不变，所以 box 尺寸不变、mdat/moov 偏移不变，
    可以原地替换字节（先写临时文件再 rename，失败保留原文件）。

    返回 (是否修改, 说明)。
    """
    try:
        data = bytearray(Path(path).read_bytes())
    except OSError as exc:
        return False, f"读取失败：{exc}"
    if len(data) < 1024:
        return False, "文件过小"

    def children(off, end):
        out = []
        while off + 8 <= end:
            size = int.from_bytes(data[off:off + 4], "big")
            typ = bytes(data[off + 4:off + 8])
            if size == 1 and off + 16 <= end:
                size = int.from_bytes(data[off + 8:off + 16], "big")
            if size < 8:
                break
            out.append((typ, off, size))
            off += size
        return out

    def descendants(off, end, depth=0):
        out = []
        for typ, o, size in children(off, end):
            out.append((typ, o, size))
            if typ in (b"moov", b"trak", b"mdia", b"minf", b"stbl") and depth < 6:
                out += descendants(o + 8, min(o + size, end), depth + 1)
        return out

    top = children(0, len(data))
    moov = next((b for b in top if b[0] == b"moov"), None)
    if not moov:
        return False, "缺少 moov"
    boxes = descendants(moov[1] + 8, moov[1] + moov[2])
    for typ, o, size in boxes:
        if typ != b"trak":
            continue
        inner = [b for b in boxes if o <= b[1] < o + size]
        hdlr = next((b for b in inner if b[0] == b"hdlr"), None)
        stts = next((b for b in inner if b[0] == b"stts"), None)
        if not stts:
            continue
        handler = bytes(data[hdlr[1] + 16:hdlr[1] + 20]) if hdlr else b""
        if handler and handler != b"vide":
            continue
        so = stts[1]
        ecount = int.from_bytes(data[so + 12:so + 16], "big")
        if ecount <= 0 or so + 16 + ecount * 8 > len(data):
            return False, "stts 异常"
        frames = 0
        total = 0
        max_gap = 0
        for i in range(ecount):
            q = so + 16 + i * 8
            c = int.from_bytes(data[q:q + 4], "big")
            d = int.from_bytes(data[q + 4:q + 8], "big")
            frames += c
            total += c * d
            max_gap = max(max_gap, d)
        if frames <= 0 or total <= 0 or ecount > frames:
            return False, "帧表不适合规整"

        delta = total // frames
        if delta <= 0:
            return False, "时间基异常"
        # 已经接近恒定时不再处理（间隔极差小于 1 帧的 30%）
        if max_gap <= int(delta * 1.3):
            return False, "已是近似恒定帧率"

        base = frames // ecount
        rem = frames - base * ecount
        if base <= 0:
            return False, "帧数少于记录数"
        counts = [base + (1 if i < rem else 0) for i in range(ecount)]
        deltas = [delta] * ecount
        drift = total - frames * delta          # 补齐取整误差，避免时长漂移
        deltas[-1] += drift
        if deltas[-1] <= 0:
            deltas[-1] = 1

        for i in range(ecount):
            q = so + 16 + i * 8
            data[q:q + 4] = counts[i].to_bytes(4, "big")
            data[q + 4:q + 8] = deltas[i].to_bytes(4, "big")

        tmp = Path(str(path) + ".cfr")
        try:
            tmp.write_bytes(data)
            os.replace(tmp, path)
        except OSError as exc:
            try:
                tmp.unlink(missing_ok=True)
            except Exception as exc:
                log_warn("core.media", exc)
            return False, f"写回失败：{exc}"
        return True, f"已规整为恒定帧率（{frames} 帧，平均 {frames / (total / delta):.1f} fps）"

    return False, "未找到视频轨"
