# -*- coding: utf-8 -*-
"""ADB 客户端、后台任务 Worker 与线程池保活。"""

from tool_log import log_warn
import os
import sys
import re
import time
import shutil
import subprocess

from pathlib import Path
from PySide6.QtCore import QRunnable, QObject, Signal

from .config import Config
from .constants import REC_SEG_MAX, REC_SEG_MAX_UNLIMITED
from .paths import app_dir, _ascii_stage_path


# ---------------------------------------------------------------- ADB 封装

class AdbError(Exception):
    pass


class AdbClient:
    """adb 命令封装：定位可执行文件、连接设备、执行命令。"""

    def __init__(self, adb_path: str = ""):
        self.adb_path = adb_path or ""
        self.serial = ""
        if not self.adb_path:
            self.adb_path = self.locate()

    # ---------- 定位 ----------
    @staticmethod
    def locate() -> str:
        """按优先级探测 adb：配置 > 同级 platform-tools > 内置(物化到持久目录) > PATH。

        保证「拷贝到任何电脑都能用」：内置 adb 会物化到 %LOCALAPPDATA% 下，
        不依赖目标机是否安装过 adb，也不依赖 exe 目录是否可写。
        """
        cfg = Config()
        if cfg["adb_path"] and Path(cfg["adb_path"]).exists():
            return cfg["adb_path"]
        base = app_dir()
        for cand in (
            base / "platform-tools" / "adb.exe",
            base / "adb.exe",
            base / "platform-tools" / "adb",
            base / "adb",
            # 源码检出时 platform-tools 放在 temp/platform-tools（与 build.py 的 TOOLS 一致）
            base / "temp" / "platform-tools" / "adb.exe",
            base / "temp" / "platform-tools" / "adb",
        ):
            if cand.exists():
                return str(cand)
        bundled = AdbClient._materialize_bundled()
        if bundled:
            return bundled
        found = shutil.which("adb")
        if found:
            return found
        return ""

    @staticmethod
    def bundled_dir() -> Path:
        """内置 adb 的物化目录（%LOCALAPPDATA%\\ADBScreenTool\\platform-tools）。"""
        return Path(os.environ.get("LOCALAPPDATA", Path.home())) / "ADBScreenTool" / "platform-tools"

    @staticmethod
    def ffmpeg_dir() -> Path:
        """内置 ffmpeg 的物化目录（%LOCALAPPDATA%\\ADBScreenTool\\ffmpeg）。"""
        return Path(os.environ.get("LOCALAPPDATA", Path.home())) / "ADBScreenTool" / "ffmpeg"

    @staticmethod
    def ffmpeg_path() -> str:
        """定位 ffmpeg.exe：同级 assets > 内置(物化到持久目录) > PATH。

        用途：录制完成后 faststart 重封装（-c copy，流复制秒级完成），
        保证 moov 前置、任何播放器/网盘预览都能秒开。
        """
        base = app_dir()
        for cand in (base / "assets" / "ffmpeg.exe", base / "ffmpeg.exe"):
            if cand.exists():
                return str(cand)
        if getattr(sys, "frozen", False):
            meipass = getattr(sys, "_MEIPASS", None)
            if meipass and (Path(meipass) / "assets" / "ffmpeg.exe").exists():
                dst_root = AdbClient.ffmpeg_dir()
                try:
                    dst_root.mkdir(parents=True, exist_ok=True)
                    dst = dst_root / "ffmpeg.exe"
                    src = Path(meipass) / "assets" / "ffmpeg.exe"
                    if not dst.exists() or dst.stat().st_size != src.stat().st_size:
                        shutil.copy2(src, dst)
                    return str(dst)
                except Exception as exc:
                    log_warn("core.adb", exc)
                    return str(Path(meipass) / "assets" / "ffmpeg.exe")
        found = shutil.which("ffmpeg")
        return found or ""

    @staticmethod
    def _materialize_bundled() -> str:
        """单文件 exe 内置的 adb 位于临时解压目录，退出即被删除。

        因此首次运行将其复制到持久目录（%LOCALAPPDATA%\\ADBScreenTool\\platform-tools），
        保证 adb server 长驻进程不会因源文件消失而失效。
        """
        if not getattr(sys, "frozen", False):
            return ""
        meipass = getattr(sys, "_MEIPASS", None)
        if not meipass:
            return ""
        src = Path(meipass) / "platform-tools"
        if not (src / "adb.exe").exists():
            return ""
        dst_root = AdbClient.bundled_dir()
        try:
            dst_root.mkdir(parents=True, exist_ok=True)
            for f in src.iterdir():
                if f.is_file():
                    target = dst_root / f.name
                    if not target.exists() or target.stat().st_size != f.stat().st_size:
                        shutil.copy2(f, target)
            return str(dst_root / "adb.exe")
        except Exception as exc:
            log_warn("core.adb", exc)
            return str(src / "adb.exe")

    @staticmethod
    def install_to_path() -> tuple:
        """把内置 adb 所在目录加入当前用户的 PATH 环境变量。

        只修改「用户级」PATH（HKCU\\Environment），不碰系统级变量，无需管理员权限，
        也不影响系统里已有的其他 adb（仅追加，不删除原有条目）。

        返回 (成功?, 说明)。
        """
        if os.name != "nt":
            return False, "仅支持 Windows"
        adb_dir = AdbClient.bundled_dir()
        if not (adb_dir / "adb.exe").exists():
            return False, "内置 adb 尚未就绪，请先启动一次本软件"
        try:
            import winreg
        except ImportError:
            return False, "当前 Python 缺少 winreg 模块"

        target = str(adb_dir)
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment", 0,
                                winreg.KEY_READ | winreg.KEY_WRITE) as key:
                try:
                    current, _ = winreg.QueryValueEx(key, "PATH")
                except FileNotFoundError:
                    current = ""
                current = current or ""
                parts = [p for p in current.split(";") if p.strip()]
                if any(p.rstrip("\\").lower() == target.rstrip("\\").lower() for p in parts):
                    return True, "PATH 中已包含该目录，未重复添加"
                parts.append(target)
                winreg.SetValueEx(key, "PATH", 0, winreg.REG_EXPAND_SZ,
                                  ";".join(parts))
            # 通知资源管理器刷新环境变量
            try:
                import ctypes
                HWND_BROADCAST, WM_SETTINGCHANGE = 0xFFFF, 0x1A
                ctypes.windll.user32.SendMessageTimeoutW(
                    HWND_BROADCAST, WM_SETTINGCHANGE, 0, "Environment", 2, 5000, None)
            except Exception as exc:
                log_warn("core.adb", exc)
            return True, f"已添加 {target} 到当前用户 PATH（新开终端生效）"
        except Exception as exc:
            log_warn("core.adb", exc)
            return False, f"写入失败：{exc}"

    @staticmethod
    def path_has_adb() -> bool:
        """系统 PATH 中是否已存在 adb。"""
        return bool(shutil.which("adb"))

    def version(self) -> str:
        """返回 adb 版本号，如 '1.0.41'。"""
        if not self.adb_path:
            return ""
        rc, out, _ = self.run(["version"], timeout=10)
        if rc != 0:
            return ""
        for line in out.splitlines():
            line = line.strip()
            if line.lower().startswith("android debug bridge version"):
                return line.split("version", 1)[1].strip()
        return out.splitlines()[0].strip() if out else ""

    # ---------- 执行 ----------
    @staticmethod
    def _startupinfo():
        if os.name == "nt":
            si = subprocess.STARTUPINFO()
            si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            return si
        return None

    def run(self, args, timeout=30, binary=False):
        if not self.adb_path:
            raise AdbError("未找到 adb 可执行文件")
        cmd = [self.adb_path] + list(args)
        try:
            p = subprocess.run(
                cmd, capture_output=True, timeout=timeout,
                startupinfo=self._startupinfo(),
            )
        except subprocess.TimeoutExpired:
            raise AdbError(f"命令超时（{timeout}s）：adb {' '.join(args[:3])}")
        except FileNotFoundError:
            raise AdbError("adb 可执行文件不存在")
        out = p.stdout
        err = p.stderr
        if not binary:
            out = out.decode("utf-8", errors="replace")
            err = err.decode("utf-8", errors="replace")
        return p.returncode, out, err

    def _s(self, args):
        """带 -s serial 的命令片段。"""
        return (["-s", self.serial] if self.serial else []) + list(args)

    def spawn(self, args, serial=""):
        """启动一个长驻 adb 子进程（不等待返回）。

        用于 screenrecord 这类需要运行一段时间、由外部信号终止的命令。
        """
        if not self.adb_path:
            raise AdbError("未找到 adb 可执行文件")
        cmd = [self.adb_path]
        if serial:
            cmd += ["-s", serial]
        cmd += list(args)
        return subprocess.Popen(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL, startupinfo=self._startupinfo(),
        )

    def screenrecord_caps(self, serial="") -> dict:
        """探测设备端 screenrecord 的能力。

        返回字段
        --------
        unlimited : 是否支持 --time-limit 0（不限时长）
        max_sec   : 单段时长上限（秒）。新版 Android 上限远大于 180，
                    旧系统（如 Android 4.4）硬限 180。
        hard_cap  : 是否为旧系统的硬上限（旧系统超限会直接报错退出）
        webm      : 是否支持 --output-format webm
        raw       : --help 原始输出

        识别依据（实测 Android 14 与 Android 4.4 两台真机）：
        - 旧版文案 "Default / maximum is 180."   → 硬上限 180
        - 新版文案 "Default 180. Set to 0 to remove the time limit."
          → 支持不限时，且单段上限远大于 180（实测 1800 可用）
        """
        help_text = ""
        for cmd in ("screenrecord --help", "screenrecord -h"):
            # 注意：设备端 `screenrecord --help` 的输出**全在 stderr**，
            # stdout 为空且返回码仍是 0 —— 必须把两个流合并，
            # 否则永远拿到空字符串，能力探测恒为「旧设备」。
            out, err = self.shell_raw(cmd, serial=serial, timeout=15)
            help_text = (out or "") + "\n" + (err or "")
            if "usage" in help_text.lower() or "time-limit" in help_text.lower():
                break
        low = help_text.lower()
        # 帮助文案会换行：真机原文为 "Set to 0\nto remove the time limit."，
        # 单词被拆到两行 → 必须先压掉换行再匹配，否则探测恒为 False
        flat = " ".join(low.split())
        unlimited = "remove the time limit" in flat
        # 旧系统文案含 "maximum is"（新版只说 "Default"）
        hard_cap = "maximum is" in flat
        max_sec = REC_SEG_MAX
        if unlimited:
            # 新系统：单段时长可远超 180，用 1800 作为安全上限
            max_sec = REC_SEG_MAX_UNLIMITED
        return {
            "unlimited": unlimited,
            "max_sec": max_sec,
            "hard_cap": hard_cap,
            "webm": "--output-format" in low,
            "raw": help_text,
        }

    @staticmethod
    def parse_time_limit_error(text: str) -> int:
        """从 screenrecord 的报错里解析真实的时间上限。

        旧系统超限时输出形如
            "Time limit 200s outside acceptable range [1,180]"
        解析出 180 返回；解析不出返回 0。
        """
        import re
        m = re.search(r"acceptable range\s*\[\s*\d+\s*,\s*(\d+)\s*\]", text or "")
        if m:
            try:
                return int(m.group(1))
            except ValueError:
                return 0
        return 0

    def stop_screenrecord(self, serial="") -> tuple:
        """向设备端 screenrecord 发送 SIGINT，使其正常收尾并写出可播放的文件。

        直接杀本地 adb 进程会导致 MP4 缺少 moov 索引而无法播放，
        因此这里通过设备端 PID 精确发送中断信号。

        进程名必须精确等于 screenrecord：模糊匹配会命中
        com.miui.screenrecorder（小米系统录屏）等无关进程，
        导致 "Operation not permitted" 且真正的录屏进程收不到信号。
        """
        target = serial or self.serial
        pid = ""
        for cmd in ("ps -A", "ps"):
            out = self.shell_on(target, cmd, timeout=15) or ""
            for line in out.splitlines():
                parts = line.split()
                if len(parts) < 2 or not parts[1].isdigit():
                    continue
                if parts[-1] != "screenrecord":
                    continue
                pid = parts[1]
                break
            if pid:
                break
        if not pid:
            out = (self.shell_on(target, "pidof screenrecord", timeout=15) or "").strip()
            if out and out.split()[0].isdigit():
                pid = out.split()[0]
        if not pid:
            return False, "未找到设备端 screenrecord 进程"
        self.shell_on(target, f"kill -INT {pid}", timeout=15)
        return True, f"已向设备端 screenrecord（PID {pid}）发送停止信号"

    def wake_screen(self, serial: str = "") -> tuple:
        """唤醒屏幕并解除锁屏。

        Android 11+ 的 screenrecord 在息屏 / 锁屏状态下会立即报错
        "ERROR: INVALID_LAYER_STACK, please check your display state."
        并以返回码 218 退出，设备端只留下 0 字节空文件。
        因此开始录制前必须先唤醒屏幕。
        """
        target = serial or self.serial
        if not target:
            return False, "无设备"
        self.shell_on(target, "input keyevent KEYCODE_WAKEUP", timeout=10)
        self.shell_on(target, "wm dismiss-keyguard", timeout=10)
        return True, "已唤醒屏幕并解除锁屏"

    def screen_state(self, serial: str = "") -> dict:
        """读取屏幕状态（是否点亮 / 是否处于锁屏），用于失败诊断。

        MIUI 等系统在锁屏梦镜状态下 screencap 会静默失败（返回码 1、
        产出 0 字节），只有拿到这两个标志才能给出准确的提示。
        """
        target = serial or self.serial
        out = self.shell_on(target, "dumpsys window", timeout=15) or ""
        state = {"awake": False, "locked": False, "known": False}
        for line in out.splitlines():
            line = line.strip()
            if line.startswith("mAwake="):
                state["awake"] = "mAwake=true" in line
                state["known"] = True
            elif "mDreamingLockscreen=" in line:
                state["locked"] = "mDreamingLockscreen=true" in line
                state["known"] = True
        return state

    def screen_state_text(self, serial: str = "") -> str:
        """屏幕状态的可读描述。"""
        st = self.screen_state(serial)
        if not st.get("known"):
            return ""
        if not st.get("awake"):
            return "设备屏幕处于息屏状态"
        if st.get("locked"):
            return "设备处于锁屏状态（部分系统锁屏时无法截屏/录屏，请先解锁）"
        return ""

    # ---------- 连接 ----------
    def devices(self):
        """返回 [(serial, state), ...]"""
        rc, out, _ = self.run(["devices"], timeout=15)
        if rc != 0:
            return []
        result = []
        for line in out.splitlines()[1:]:
            line = line.strip()
            if not line or "\t" not in line:
                continue
            serial, state = line.split("\t", 1)
            result.append((serial.strip(), state.strip()))
        return result

    def connect(self, ip: str, port: int = 5555) -> tuple:
        target = ip if ":" in ip else f"{ip}:{port}"
        rc, out, err = self.run(["connect", target], timeout=20)
        text = (out + err).strip()
        low = text.lower()
        if "connected to" in low and "cannot" not in low:
            return True, text, target
        if "already connected" in low:
            return True, text, target
        if rc != 0 and not text:
            return False, "adb connect 执行失败", target
        return False, text or "连接失败", target

    def disconnect(self, serial: str = ""):
        target = serial or self.serial
        if not target:
            return False, "无设备"
        rc, out, err = self.run(["disconnect", target], timeout=15)
        return rc == 0, (out + err).strip()

    def pair(self, address: str, code: str):
        """Android 11+ 无线调试配对。address 形如 192.168.1.10:37129，code 为 6 位数字。"""
        address = str(address or "").strip()
        code = str(code or "").strip()
        if not address:
            return False, "未填写配对地址"
        if not re.match(r"^(?:\d{1,3}\.){3}\d{1,3}:\d{2,5}$", address):
            return False, "配对地址格式应为 IP:端口（例如 192.168.1.10:37129）"
        if not code:
            return False, "未填写配对码"
        if not re.match(r"^\d{6}$", code):
            return False, "配对码应为 6 位数字（设备端「使用配对码配对设备」显示）"
        try:
            rc, out, err = self.run(["pair", address, code], timeout=30)
        except AdbError as exc:
            return False, str(exc)
        text = (out + err).strip()
        low = text.lower()
        ok = rc == 0 and ("success" in low or "paired" in low) and "failed" not in low
        return ok, text or ("配对成功" if ok else "配对失败")

    def get_state(self, serial: str = ""):
        target = serial or self.serial
        if not target:
            return ""
        rc, out, _ = self.run(["-s", target, "get-state"], timeout=15)
        return out.strip() if rc == 0 else ""

    def is_online(self, serial: str = "") -> bool:
        """快速判定指定设备是否在线（心跳用，5 秒超时，不改 self.serial）。"""
        target = serial or self.serial
        if not target:
            return False
        try:
            rc, out, _ = self.run(["-s", target, "get-state"], timeout=5)
            return rc == 0 and out.strip() == "device"
        except Exception as exc:  # noqa: BLE001
            log_warn("core.adb", exc)
            return False

    # ---------- 常用操作 ----------
    def shell(self, cmd: str, timeout: int = 30) -> str:
        rc, out, err = self.run(self._s(["shell", cmd]), timeout=timeout)
        return out if rc == 0 else (err or out)

    def shell_on(self, serial: str, cmd: str, timeout: int = 30) -> str:
        """对指定 serial 执行 shell 命令（不改动 self.serial，避免并发互相污染）。"""
        if not serial:
            return ""
        rc, out, err = self.run(["-s", serial, "shell", cmd], timeout=timeout)
        return out if rc == 0 else (err or out)

    def shell_raw(self, cmd: str, serial: str = "", timeout: int = 15) -> tuple:
        """返回 (stdout, stderr) 原始文本，便于解析混合输出。

        设备端 ls 在「部分路径不存在」时会同时输出正常行与错误行，
        需要分别取 stdout/stderr 才能准确判断哪些路径存在。
        """
        target = serial or self.serial
        if not target:
            return "", ""
        rc, out, err = self.run(["-s", target, "shell", cmd], timeout=timeout)
        return out, err

    def logcat_snapshot(self, seconds: float = 2.5, extra=None, serial: str = "") -> str:
        """短暂抓取一段 logcat 后停止，返回文本。

        为什么不用 `logcat -d`：实测部分老设备（Android 6 电视盒子）`logcat -d`
        会一直挂住不返回（30 秒 0 字节）。流式读取 + 定时终止在两端都可靠。
        """
        if not self.adb_path:
            return ""
        cmd = [self.adb_path]
        if serial:
            cmd += ["-s", serial]
        elif self.serial:
            cmd += ["-s", self.serial]
        cmd += ["logcat", "-v", "time"] + list(extra or [])
        lines = []
        try:
            proc = subprocess.Popen(
                cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                startupinfo=self._startupinfo(), bufsize=0)
        except Exception as exc:
            log_warn("core.adb", exc)
            return ""
        import threading
        stop = time.time() + max(0.5, seconds)

        def reader():
            while time.time() < stop and proc.stdout:
                try:
                    line = proc.stdout.readline()
                except Exception as exc:
                    log_warn("core.adb", exc)
                    break
                if not line:
                    break
                lines.append(line.decode("utf-8", errors="replace").rstrip())

        th = threading.Thread(target=reader, daemon=True)
        th.start()
        th.join(timeout=seconds + 3)
        try:
            proc.terminate()
            proc.wait(timeout=3)
        except Exception as exc:
            log_warn("core.adb", exc)
        return "\n".join(lines)

    def getprop_all(self, serial: str = "", timeout: int = 20) -> dict:
        """一次性读取全部系统属性（getprop 无参数输出全量），返回 {属性: 值}。

        比逐个 getprop 快一个数量级：设备端只跑一次命令，解析在本地完成。
        """
        target = serial or self.serial
        if not target:
            return {}
        rc, out, _ = self.run(["-s", target, "shell", "getprop"], timeout=timeout)
        if rc != 0:
            return {}
        props = {}
        for line in out.splitlines():
            line = line.strip()
            if not line.startswith("[") or "]: [" not in line:
                continue
            key, _, rest = line.partition("]: [")
            key = key.lstrip("[").strip()
            val = rest.rstrip("]").strip()
            if key:
                props[key] = val
        return props

    def pull(self, remote: str, local: str, timeout: int = 120, serial: str = ""):
        """把设备端文件拉到本地。

        adb 的 Windows 版在**目标路径含非 ASCII 字符**时会报
        "cannot create file/directory" 而直接失败（中文目录必现）。
        因此非 ASCII 路径统一先拉到纯 ASCII 的暂存目录，
        再由 Python 搬运到最终位置。
        serial 为空时沿用 self.serial；显式传入则固定操作该设备（多设备互不干扰）。
        """
        prefix = ["-s", serial] if serial else self._s([])
        local_path = Path(local)
        if str(local_path).isascii():
            return self.run(prefix + ["pull", remote, local], timeout=timeout)
        stage = _ascii_stage_path(local_path.suffix)
        rc, out, err = self.run(prefix + ["pull", remote, str(stage)], timeout=timeout)
        if rc != 0 or not stage.exists():
            try:
                stage.unlink()
            except OSError:
                pass
            return rc, out, err
        try:
            local_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(stage), str(local_path))
        except OSError as exc:
            return rc, out, (err + f"\n搬运到本地失败：{exc}").strip()
        return rc, out, err

    @staticmethod
    def safe_remote_name(name: str) -> str:
        """设备端文件名清洗：只保留 ASCII 安全字符（中文/空格等替换为 _）。

        中文 APK 名（如「微信.apk」）推到 /data/local/tmp 或 pm install 时容易失败，
        统一清洗为 ASCII；清洗后为空则回退 file.<原扩展名>。
        """
        base = Path(str(name or "")).name
        stem, dot, ext = base.rpartition(".")
        if not dot:
            stem, ext = base, ""
        safe_stem = re.sub(r"[^A-Za-z0-9._-]+", "_", stem).strip("_")
        safe_ext = re.sub(r"[^A-Za-z0-9]+", "", ext)
        if not safe_stem:
            safe_stem = "file"
        return f"{safe_stem}.{safe_ext}" if safe_ext else safe_stem

    def push(self, local: str, remote: str, timeout: int = 300, serial: str = ""):
        """把本地文件推到设备端（非 ASCII 本地路径同样需要暂存中转）。

        serial 为空时沿用 self.serial；显式传入则固定操作该设备（多设备互不干扰）。
        """
        prefix = ["-s", serial] if serial else self._s([])
        local_path = Path(local)
        if str(local_path).isascii():
            return self.run(prefix + ["push", local, remote], timeout=timeout)
        stage = _ascii_stage_path(local_path.suffix)
        try:
            shutil.copy2(str(local_path), str(stage))
        except OSError as exc:
            return 1, "", f"复制到暂存目录失败：{exc}"
        try:
            return self.run(prefix + ["push", str(stage), remote], timeout=timeout)
        finally:
            try:
                stage.unlink()
            except OSError:
                pass

    def install(self, apk: str, extra=(), serial: str = ""):
        """安装 APK。非 ASCII 本地路径统一经纯 ASCII 暂存中转（Windows adb 限制）。"""
        local = str(apk)
        stage = None
        if not local.isascii():
            src = Path(local)
            if not src.is_file():
                return 1, "", f"APK 不存在：{local}"
            stage = _ascii_stage_path(src.suffix or ".apk")
            try:
                shutil.copy2(local, str(stage))
            except OSError as exc:
                return 1, "", f"复制到暂存目录失败：{exc}"
            local = str(stage)
        prefix = ["-s", serial] if serial else self._s([])
        args = prefix + ["install"] + list(extra) + [local]
        try:
            return self.run(args, timeout=600)
        finally:
            if stage is not None:
                try:
                    stage.unlink()
                except OSError:
                    pass

    def pm_install(self, remote_apk: str, extra=()):
        args = self._s(["shell", "pm", "install"] + list(extra) + [remote_apk])
        return self.run(args, timeout=600)

    # ---------- 遥控器 / 开发者工具 ----------
    @staticmethod
    def _parse_component(line: str):
        m = re.search(r"([A-Za-z0-9_.]+)/([A-Za-z0-9_.$]+)", line or "")
        if not m:
            return "", ""
        pkg, act = m.group(1), m.group(2)
        if act.startswith("."):
            act = pkg + act
        return pkg, act

    def foreground_activity(self, serial: str = "") -> tuple:
        """读取前台应用包名与 Activity（不依赖设备端 grep）。"""
        target = serial or self.serial
        pkg = act = ""
        try:
            text = self.shell_on(target, "dumpsys activity activities", timeout=20) if target \
                else self.shell("dumpsys activity activities", timeout=20)
        except Exception as exc:
            log_warn("core.adb", exc)
            text = ""
        for line in (text or "").splitlines():
            if ("ResumedActivity" in line or "mResumedActivity" in line
                    or "topResumedActivity" in line):
                pkg, act = self._parse_component(line)
                if pkg:
                    break
        if not pkg:
            try:
                win = self.shell_on(target, "dumpsys window windows", timeout=20) if target \
                    else self.shell("dumpsys window windows", timeout=20)
            except Exception as exc:
                log_warn("core.adb", exc)
                win = ""
            for line in (win or "").splitlines():
                if "mCurrentFocus" in line or "mFocusedApp" in line:
                    pkg, act = self._parse_component(line)
                    if pkg:
                        break
        return pkg, act

    def forward_list(self):
        rc, out, err = self.run(self._s(["forward", "--list"]), timeout=15)
        return rc, out, err

    def forward_add(self, local_port: int, remote_port: int):
        return self.run(self._s(["forward", f"tcp:{local_port}", f"tcp:{remote_port}"]),
                        timeout=15)

    def forward_remove(self, local_port: int):
        return self.run(self._s(["forward", "--remove", f"tcp:{local_port}"]),
                        timeout=15)

    def reboot(self, mode: str = ""):
        args = self._s(["reboot"] + ([mode] if mode else []))
        return self.run(args, timeout=20)

    def root_mode(self, enable: bool = True):
        return self.run(self._s(["root" if enable else "unroot"]), timeout=30)

    def getprop(self, name: str) -> str:
        rc, out, _ = self.run(self._s(["shell", "getprop", name]), timeout=15)
        return out.strip() if rc == 0 else ""


# ---------------------------------------------------------------- 后台任务

class _Signals(QObject):
    done = Signal(object)
    fail = Signal(str)
    progress = Signal(object)


class Worker(QRunnable):
    """在线程池中执行 fn，结果通过信号回到主线程。"""

    def __init__(self, fn):
        super().__init__()
        self.fn = fn
        self.signals = _Signals()

    def run(self):
        try:
            result = self.fn()
        except Exception as exc:                      # noqa: BLE001
            log_warn("core.adb", exc)
            try:
                self.signals.fail.emit(str(exc))
            except RuntimeError:
                # 窗口已关闭、信号对象已销毁：结果无人接收，静默丢弃即可
                pass
            return
        try:
            self.signals.done.emit(result)
        except RuntimeError:
            pass


def _keep(win, worker):
    """保持 worker 引用，避免被垃圾回收。"""
    win._workers.append(worker)
    try:
        worker.signals.done.connect(lambda *_: win._workers.remove(worker))
        worker.signals.fail.connect(lambda *_: win._workers.remove(worker))
    except Exception as exc:
        log_warn("core.adb", exc)
