# -*- coding: utf-8 -*-
"""用户配置（config.json）读写与迁移。"""

from tool_log import log_warn
import os
import json
import shutil

from pathlib import Path

from .paths import app_dir


class Config:
    """极简 JSON 配置持久化，保存在程序目录（不可写时回退到用户目录）。"""

    DEFAULTS = {
        "save_dir": "",            # 空 = 程序所在目录
        "name_tpl": "yyyyMMddHHmmss",
        "img_format": "png",
        "open_dir_after": False,
        "copy_clipboard": False,
        "adb_path": "",
        "timeout": 30,
        "perf_interval": 2,
        "push_dir": "/data/local/tmp",
        "ip_prefix": ["192", "168"],
        "window_geo": "",
        # 屏幕录制
        "rec_format": "mp4",
        "rec_dir": "",
        "rec_name_tpl": "yyyyMMddHHmmss",
        "rec_size": "800x600",     # 长边 800：弱设备（盒子）流畅默认；"" = 原始分辨率
        "rec_bitrate": 8,          # Mbps
        "rec_duration": 60,        # 秒，0 = 手动停止
        "rec_delay": 0,            # 延迟启动秒数
        "rec_daily": "",           # 每日定时 HH:MM，空 = 不启用
        "rec_merge": True,         # 录制结束后自动合并多个分段
        "rec_start": "",           # 指定开始日期时间（ISO 格式），空 = 不启用
        "rec_end": "",             # 指定结束日期时间（ISO 格式），空 = 不启用
        # 启动与设备记忆
        "startup_scan": True,      # 启动后自动扫描当前网段并弹出设备选择
        "auto_reconnect": True,    # 心跳检测断线后自动尝试重连一次（v1.22）
        "known_devices": [],       # [{"serial": "...", "name": "...", "last": "..."}]
        # 录制后是否把 VFR 时间表规整为 CFR
        "rec_cfr": True,
        # 录制引擎：scrcpy（默认）/ screenrecord（旧设备兼容回退）
        "rec_engine": "scrcpy",    # scrcpy 实测弱设备帧率远高于 screenrecord
        "rec_audio": False,        # scrcpy 引擎是否录制内部音频
        "rec_smooth": True,        # scrcpy 停止时空洞填充+恒定帧率重采样
        "rec_remux": True,         # 录制完成后 ffmpeg faststart 重封装（流复制，秒级）
        "rc_touch_swipe": False,   # 遥控器上下键是否联动触屏滑动
        "mirror_hwaccel": True,    # 真投屏是否启用实跑探测通过的硬件解码
        # 局域网扫描参数与历史（v1.22）
        "scan_timeout": 0.4,       # 单主机 TCP 探测超时（秒）
        "scan_workers": 64,        # 扫描并发线程数
        "scan_history": [],        # [{"prefix": "...", "port": 5555, "hits": N, "time": "..."}]
        # 版本检查
        "auto_check_update": True,
        "skip_version": "",
        # 遥控器应用启动预设
        "app_presets": [],         # [{"name": "...", "pkg": "...", "autostart": false}]
        # 遥控器按键宏（录制遥控器按键序列，可原节奏回放）
        "key_macros": [],          # [{"name": "...", "steps": [{"code": "DPAD_DOWN", "gap": 800}]}]
        # 自动化脚本（v1.19：步骤序列，见 src/macro_script.py）
        "scripts": [],             # [{"name": "...", "steps": [{"op": "key", "code": "HOME", "gap": 250}]}]
        # 深色模式（切换立即生效并持久化）
        "dark_mode": False,
        # 悬浮性能小窗位置（屏幕坐标，空 = 默认）
        "float_geo": "",
    }

    def __init__(self):
        self.path = self._pick_path()
        self.data = dict(self.DEFAULTS)
        self.load()

    @staticmethod
    def _pick_path() -> Path:
        cand = app_dir() / "config.json"
        try:
            cand.parent.mkdir(parents=True, exist_ok=True)
            with open(cand, "a", encoding="utf-8"):
                pass
            return cand
        except Exception as exc:
            log_warn("core.config", exc)
            fallback = Path(os.environ.get("APPDATA", Path.home())) / "ADBScreenTool"
            fallback.mkdir(parents=True, exist_ok=True)
            return fallback / "config.json"

    def _bak_path(self) -> Path:
        return self.path.with_name(self.path.name + ".bak")

    def _corrupt_path(self) -> Path:
        return self.path.with_name("config.corrupt.json")

    def load(self):
        """读取配置。解析失败先把坏文件备份为 config.corrupt.json，再尝试 .bak，最后回退默认值。"""
        if not self.path.exists():
            return
        raw = None
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                raise ValueError("配置根节点不是 JSON 对象")
        except Exception as exc:
            log_warn("core.config", exc)
            raw = None
            try:
                shutil.copy2(self.path, self._corrupt_path())
            except OSError:
                pass
            bak = self._bak_path()
            if bak.exists():
                try:
                    cand = json.loads(bak.read_text(encoding="utf-8"))
                    if isinstance(cand, dict):
                        raw = cand
                except Exception as exc:
                    log_warn("core.config", exc)
                    raw = None
        if raw is None:
            return
        for k, v in raw.items():
            if k in self.DEFAULTS:
                self.data[k] = v
        self._migrate_legacy()

    def _migrate_legacy(self):
        """老配置一次性迁移（v1.14.1）。

        v1.13.x 时期写入的 `rec_engine: "screenrecord"` 会一直保留到新版，
        使「scrcpy + 平滑补帧」的录屏卡顿修复对老用户完全不生效（真实反馈踩坑）。
        screenrecord 在弱设备上帧率骤降+秒级空洞，属不可用引擎，故强制迁移；
        原始分辨率（rec_size=0）在弱盒子上编码器欠载，一并迁到长边 800。
        两项在录制页均可手动改回。
        """
        changed = False
        if self.data.get("rec_engine") == "screenrecord":
            self.data["rec_engine"] = "scrcpy"
            changed = True
        if self.data.get("rec_size") in ("0", "", None, "800"):
            # 旧版写的是 "800"（与分辨率下拉的 item data "800x600" 不一致，
            # 导致下拉永远落回「设备原始分辨率」），统一迁到规范值
            self.data["rec_size"] = "800x600"
            changed = True
        if changed:
            self.save()

    def save(self):
        """原子写配置：临时文件写完 fsync 后 os.replace 替换，旧文件留一份 .bak。

        旧实现直接 write_text 覆盖：写到一半崩溃/断电会把 config.json 截断，
        下次启动 load() 静默回退默认值，脚本、预设、已知设备全部丢失。
        """
        tmp = self.path.with_name(f"{self.path.name}.tmp{os.getpid()}")
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with open(tmp, "w", encoding="utf-8") as fh:
                fh.write(json.dumps(self.data, ensure_ascii=False, indent=2))
                fh.flush()
                os.fsync(fh.fileno())
            if self.path.exists():
                try:
                    shutil.copy2(self.path, self._bak_path())
                except OSError:
                    pass
            os.replace(tmp, self.path)
            return True
        except Exception as exc:
            log_warn("core.config", exc)
            try:
                tmp.unlink()
            except OSError:
                pass
            return False

    def __getitem__(self, k):
        return self.data.get(k, self.DEFAULTS.get(k))

    def __setitem__(self, k, v):
        self.data[k] = v
        self.save()
