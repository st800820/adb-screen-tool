# -*- coding: utf-8 -*-
"""scrcpy 双版本协议规格（2.4 与 5.2 共存，便于灰度切换与回退）。

为什么必须按版本分派
--------------------
v2.4 → v5.2 的协议有三处破坏性变化：

1. 首参版本校验：Server/Options.parse() 严格比对 BuildConfig.VERSION_NAME，
   "2.4" 的 jar 必须传 "2.4"，"5.2" 的 jar 必须传 "5.2"。
2. 握手视频流头：2.4 是 12B（4B codec id + 4B width + 4B height）；
   5.2 是 4B（仅 codec id），随后紧跟 12B session 包。
3. 12B 帧头的 u64 ptsAndFlags 标志位左移一位：
   2.4：bit63=config，bit62=key；
   5.2：bit63=session，bit62=config，bit61=key。

session 包（5.2）与媒体包共用 12B 头，但**没有额外载荷**——服务端
Streamer.writeSessionMeta() 直接写 12B：u32 flags(0x80000000) + u32 width +
u32 height。按帧头解读即 ptsAndFlags=(flags<<32)|width、size=height，
因此用 bit63 识别并直接从 12B 头里取出宽高，绝不能继续读 payload，
也绝不能把该头喂给 MP4 muxer 或 ffmpeg 解码器。旋转/分辨率变化时会重发。

未变化的部分：scid 按 16 进制、dummy byte、64B 设备名、4B 音频禁用码
（0=不可用、1=致命错误）、32B INJECT_TOUCH_EVENT 控制消息、raw_stream=true。
"""
import os
from dataclasses import dataclass

# v1.24.0 起默认使用 scrcpy 5.2（2.4 资产保留，ADBTOOL_SCRCPY_VERSION=2.4 可随时回退）
DEFAULT_SCRCPY_VERSION = "5.2"


def active_version() -> str:
    """当前生效版本：支持环境变量 ADBTOOL_SCRCPY_VERSION 灰度切换/回退。"""
    return os.environ.get("ADBTOOL_SCRCPY_VERSION", "").strip() or DEFAULT_SCRCPY_VERSION


@dataclass(frozen=True)
class ProtocolSpec:
    version: str            # 传给 com.genymobile.scrcpy.Server 的首参
    asset: str              # assets/ 下的本地文件名
    remote_jar: str         # 设备端推送路径（分版本避免互相覆盖）
    header_meta_len: int    # 握手视频流头字节数（4 或 12）
    flag_session: int       # 0 表示无 session 包概念
    flag_config: int
    flag_key: int


PROTOCOLS = {
    "2.4": ProtocolSpec(
        version="2.4",
        asset="scrcpy-server.jar",
        remote_jar="/data/local/tmp/scrcpy-server.jar",
        header_meta_len=12,
        flag_session=0,
        flag_config=1 << 63,
        flag_key=1 << 62,
    ),
    "5.2": ProtocolSpec(
        version="5.2",
        asset="scrcpy-server-v5.2",
        remote_jar="/data/local/tmp/scrcpy-server-v5.2.jar",
        header_meta_len=4,
        flag_session=1 << 63,
        flag_config=1 << 62,
        flag_key=1 << 61,
    ),
}

SESSION_FLAG_BIT = 0x80000000


def get_protocol(version: str = None) -> ProtocolSpec:
    """按版本取规格；未知版本直接报错，避免静默落回旧协议。"""
    key = str(version or DEFAULT_SCRCPY_VERSION)
    if key not in PROTOCOLS:
        raise ValueError(f"不支持的 scrcpy 协议版本：{key}，可选 {sorted(PROTOCOLS)}")
    return PROTOCOLS[key]


def parse_session_header(pts_raw: int, size: int):
    """解析 5.2 session 包（12B 头本身即全部内容），返回 (flags, width, height)。

    非法或宽高非正返回 None。
    """
    flags = (pts_raw >> 32) & 0xFFFFFFFF
    width = pts_raw & 0xFFFFFFFF
    height = size & 0xFFFFFFFF
    if not (flags & SESSION_FLAG_BIT) or width <= 0 or height <= 0:
        return None
    return flags, width, height
