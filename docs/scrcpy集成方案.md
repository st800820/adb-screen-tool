# scrcpy 内嵌录制实现记录（历史方案）

> 目标：在 ADB Screen Tool 内实现「带声音、稳定帧率」的录屏，保持**单文件、免安装**。
> 参考实现：https://github.com/Genymobile/scrcpy （Apache-2.0）
> 状态：**已集成**。当前默认引擎为 scrcpy；实现位于 `src/scrcpy_record.py` 与 `src/mp4mux.py`。下方保留早期设计过程，参数和能力请以源码、README 与当前 UI 为准。

## 1. 为什么选 scrcpy 而不是继续用 screenrecord

| 维度 | screenrecord | scrcpy |
|---|---|---|
| 帧率 | 可变帧率（VFR），播放器易判卡顿 | 恒定/稳定帧率，可限 30/60 |
| 音频 | **不支持**（Android 10 及以下系统层面无法抓内部音频） | Android 11+ 支持音频转发（opus/aac） |
| 画质控制 | 只能调分辨率/码率 | 可调编码器、码率、帧率、裁剪 |
| 依赖 | 系统自带 | 需要 server jar（约 90KB）+ 客户端收流 |

结论：要「带声音且流畅」，只能走 scrcpy。

## 2. 整体架构（录制模式，不做投屏窗口）

```
ADB Screen Tool (Python/Qt)
 ├─ adb push scrcpy-server.jar /data/local/tmp/scrcpy-server.jar
 ├─ adb shell CLASSPATH=/data/local/tmp/scrcpy-server.jar app_process / \
 │      com.genymobile.scrcpy.Server <version> \
 │      tunnel_forward=true audio=true video_codec=h264 max_fps=30 \
 │      max_size=1280 video_bit_rate=8000000 log_level=info
 ├─ adb forward tcp:<port> localabstract:scrcpy_<scid>
 ├─ socket 收流：video socket（先发 64B 设备名 + 12B 头，再 H.264 Annex-B 帧）
 │              audio socket（可选，独立端口，Opus/AAC 帧）
 └─ 封装：H.264 → MP4（解析 SPS/PPS 生成 avcC；按帧写 stts/stsz/stco）
```

要点：

- **不启动 scrcpy 客户端**，自己读 socket，因此不引入 SDL/FFmpeg，体积只增 jar。
- 音频用 **AAC**（`audio_codec=aac`）封装进 MP4 的 mp4a 轨，避免再实现 Opus 封装；
  若设备无 AAC 编码器则退化为无声。
- 录完仍走现有 **VFR→CFR 规整**（对 scrcpy 稳定帧率一般不需要，但作为兜底）。

## 3. 关键协议细节（按 scrcpy 2.x/3.x 实现，需在真机抓包核对）

1. 启动后 server 在 `localabstract:scrcpy_<scid>` 监听（scid 由启动参数给出，8 位十六进制）。
2. 客户端 `adb forward tcp:PORT localabstract:scrcpy_<scid>` 后连 `127.0.0.1:PORT`。
3. **video socket**：先读 64 字节设备名，再读 12 字节头（`codec_id(4) width(4) height(4)`，大端），
   随后是 H.264 码流；每帧带 8 字节 PTS/flags（scrcpy 2.x 起），需按 flags 区分关键帧/配置帧。
4. **audio socket**（独立端口）：`tunnel_forward` 模式下 server 会先发音频头（codec + 采样率 + 声道），
   随后是音频帧；AAC 帧可直接按 ADTS 写入或解包成 MP4 采样。
5. 停止：写控制消息或直接终止 server 进程（`pkill -f scrcpy`），再 flush 封装器。

> 以上字段在 2.x 与 3.x 之间有差异，实现时**以 jar 的实际版本为准**，先做一次「抓原始字节」验证再写封装。

## 4. MP4 封装复用

仓库内已有 `src/mp4merge.py`，具备：`parse_box / serialize / build_stts / build_stsz /
build_stco / _extract_avcc`。封装器需要：

1. 从 SPS/PPS 生成 `avcC`（长度前缀 4 字节）；
2. 按接收顺序记录每帧 `(offset, size, is_keyframe, pts)`；
3. 生成 `stbl`（stsd/avc1/avcC、stts、stss、stsz、stsc、stco）、`mvhd/mdhd/tkhd`；
4. 音频轨按 AAC 采样写 `mp4a/esds`（可先只做视频轨，音频二期）。

## 5. 分期与验收

| 阶段 | 内容 | 验收 |
|---|---|---|
| M1 | jar 内嵌与推送、server 启动、socket 连上并落盘**原始 H.264**（.h264 可用 VLC 播放） | 真机（Android 9/14）各录 10 秒，文件可播 |
| M2 | H.264 → MP4（无音频），帧率稳定、时长准确 | 1080p/720p 各一次，`analyze_mp4_video` 显示 fps≥25、max_gap<0.2 |
| M3 | 音频（Android 11+，AAC） | 手机录 10 秒，音画同步 |
| M4 | UI 集成（录制页新增「scrcpy 录制」模式、码率/分辨率映射、进度与停止） | 与现有 screenrecord 模式可切换 |

预计代码量：协议 250~300 行、MP4 封装 350~450 行、UI 100 行。

## 6. 风险

| 风险 | 影响 | 缓解 |
|---|---|---|
| scrcpy 协议随版本变化 | 收流失败 | 固定 jar 版本（内嵌固定），不随外部升级 |
| 设备无 H.264 硬编码器 / 编码失败 | 无法录制 | 启动参数指定 `video_encoder` 回退；失败回退 screenrecord |
| Android 9 无音频 | 无声 | UI 明确提示「音频需 Android 11+」 |
| Wi-Fi 带宽不足（实测约 0.25MB/s） | 码率受限、丢帧 | 默认 720p/4Mbps，提供码率选项 |
| 内嵌 jar 的许可 | 合规 | scrcpy 为 Apache-2.0，随包附 NOTICE |

## 7. 下一步（建议单独一轮实现）

1. 下载并固定 `scrcpy-server-v2.4.jar`，写入 `assets/`，`build.py` 增加 datas；
2. 写 `src/scrcpy_record.py`：启动、收流、解析、MP4 封装（先 M1/M2）；
3. 录制页增加模式切换与失败回退；
4. 用 Android 9 盒子与 Android 14 手机各验证一次，再补音频（M3）。
