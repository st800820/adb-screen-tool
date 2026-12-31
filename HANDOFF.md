# HANDOFF — ADB Screen Tool

> 项目：开源、免安装、单文件 Windows ADB 截屏/录屏与运维工具（MIT）。仓库 https://github.com/st800820/adb-screen-tool
> 产品目标：好看、好用、稳定。当前 **v1.25.0 已发布**，单测 **161/161**、ruff 0 错、except/confirm 双审计 0 违规、亮暗 28 张渲染、GitHub Actions CI 全绿。

## 1. 当前发布态

| 版本 | 关键内容 | 提交 / Release / CI |
|---|---|---|
| **v1.25.0（当前）** | 六项 P1 增强：脚本变量/循环重试/文本不存在、批量卸载与 Shell、缓存分项与权限授予撤销、别名收藏、夜间回归、CI 自动发布 | `4edc03a9` → `0a35d447` / Release `505152765` / CI `52941090323` success、自动发布 `52941090322` success；exe 59,310,728 B / `sha256:1fd6a05e…15d7c`；详见 `docs/20261231_v1.25.0_验收报告.md` |
| v1.24.0 | 内嵌 scrcpy server 2.4 → 5.2 灰度升级、双 jar 共存、协议适配、NOTICE 补 Apache-2.0 | 功能提交 `e179ec30`，Release `505085962`，资产 `ADB_Screen_Tool.exe` 59,290,758 B / `sha256:5123375e…63459`，CI `52929487716` success；文档同步提交 `66f34e3f` / CI `52930546920` success |
| v1.23.0 | 工程健康第二轮、危险确认统一 + 操作记录、`.72` root dd 备份 17/17 | `34308113` / Release `504953025` / CI `52909011797` |
| v1.22.0 | 交付可信度（14 页脱敏图解）+ 高频运维补齐（备份/清除加速/扫描/5037/心跳） | `18f08281` → `b61a7aae` / Release `504889834` / CI `52899706419` |
| v1.21.0 | except 治理审计、scrcpy 会话互斥、硬解实跑探测、`adb pair` 校验与 CLI | `da6a4ab5` → `00456021` / Release `504793277` / CI `52884314003` |

本地当前产物：`output/ADB_Screen_Tool_v1.25.0.exe`（与 Release 资产同 digest）；当前版验收证据见 `docs/20261231_v1.25.0_验收报告.md`，历史各版细节见 `DECISIONS.md`（D-001~D-086）与远端仓库 `docs/`，风险见 `RISKS.md`（R-001~R-117）。

## 2. 架构与关键实现

- **客户端**：PySide6 + `src/adbtool/` 包（14 页按 `page("导航名")` 寻址，禁下标）；入口 `src/adbtool.py`（薄壳）；`src/adbtool/cli.py` 提供 `--check --with-record`、`--scrcpy-test`、`--render`、`--hwdec-test`、`--pair` 等自检。
- **scrcpy 内嵌（v1.24.0）**：只内嵌设备端 server，不含官方桌面客户端；收流/封装/触控均自研 Python。双 jar 共存：`assets/scrcpy-server.jar`（2.4，69,007 B）与 `assets/scrcpy-server-v5.2`（5.2，734,678 B，SHA-256 `24c077cb…e56`）；设备端路径分离，设置 `ADBTOOL_SCRCPY_VERSION=2.4` 一键回退。`src/scrcpy_protocol.py` 单一规格源：2.4 握手 12B、标志位 `bit63=config/bit62=key`；5.2 握手 4B + 12B session 头（**无 payload**，宽高编码在帧头 `ptsAndFlags` 低 32 位与 `size`）、标志位 `bit63=session/bit62=config/bit61=key`；流中旋转重发 session 头须吞掉并更新宽高。
- **录制与投屏**：`src/scrcpy_record.py` + `src/mp4mux.py`（自研 MP4 封装、CFR/平滑补帧、faststart）+ `src/scrcpy_mirror.py`（ffmpeg 管道解码 → QImage，硬解实跑探测）+ `src/scrcpy_touch.py`（32B 控制消息）；`src/scrcpy_session.py` 以 `session_begin/end` + `exec` 启动 + `pkill -f '[s]cid=<hex>'` 做同设备严格互斥与精确清理。
- **运维模块**：`src/batch_ops.py`（v1.25 增批量卸载/Shell）、`src/macro_script.py`（v1.25 增 `${var}` 变量/`setvar`/`loop` 循环重试/`text_not_visible`）、`src/clean_boost.py`、`src/adb_service.py`、`src/hwdec.py`、`src/adbtool/core/app_perms.py`（缓存分项与权限命令白名单）、`src/adbtool/core/device_history.py`（别名/收藏）、`src/adbtool/ui/confirm.py`（`danger_confirm` 默认「否」+ `[ACTION]` 操作记录）。
- **构建与发布**：`build.py` 读 `APP_VERSION` 生成单文件（先落 `temp/dist` 再复制到 `output/`，PyInstaller `--noconfirm` 会清空 distpath）；`temp/platform-tools/` 与 `assets/ffmpeg.exe` 构建时现取。`tools/publish_release.py --token-stdin` 走 Git Data API + Release REST API 绕开 git 传输层代理阻断，凭据仅内存 stdin 注入（严禁落盘/入 argv/入文档）；**v1.25 起 `.github/workflows/release.yml` 用内置 `GITHUB_TOKEN` 在 `v*` tag 推送时自动创建 Release 并上传资产（免 PAT；runner 默认 cp1252 控制台需设 `PYTHONIOENCODING=utf-8`，`gh release upload` 在 MinTTY 读本地大文件报 Incorrect function，故改用 `publish_release.py --resume-upload` 纯 REST 上传）**；`tools/ci_check.py` 本地等价 CI，`tools/nightly_regression.py` 夜间回归（离线全量 + 真机严格 MP4 校验）；`.github/workflows/ci.yml` 按 `ci-${{ github.sha }}` 去重，`.github/workflows/nightly.yml` 每日北京时间 23:00 跑离线回归。详见 `docs/夜间回归与自动发布.md`。

## 3. 不可回退的技术决策与坑

- PySide6 + PyInstaller；adb 打包进 exe 物化到 `%LOCALAPPDATA%`；截图 `exec-out` 优先；停止录屏必须 SIGINT；唯一产物目录 `output/`。
- 对标 bbTool（AGPL-3.0）与开心电视助手只借鉴思路，不复制素材/代码；内嵌 adb（Apache-2.0）与 scrcpy（Apache-2.0）声明见 `NOTICE`。
- `adb shell` 禁管道/GNU 参数；中文路径 push/pull 必走 `_ascii_stage_path`（稳定目录 `%LOCALAPPDATA%\ADBScreenTool\tmp` + UUID）；MSYS 会改写 `/sdcard`。
- PyPI 走阿里云镜像；git 传输层被代理阻断，发版只能走 REST API；`git.exe` 备用在 `.tooling/mingit/cmd/git.exe`。
- Qt 表格排序走 `__lt__`、列内控件必被裁；自定义 Signal 命名 `activated` 会撞 QAbstractItemView 原生信号（须改名）；offscreen 渲染需手动加载 `msyh.ttc`。
- Android 6 盒子禁 `logcat -c`（永久卡死 logd），改用本地时间戳过滤；息屏/梦镜影响 screenrecord 与 screencap；`df`/`ls` 两种格式（toolbox ls 7 字段）须兼容；A6 无 MemAvailable。
- 真投屏按 NAL 分包喂 `pipe:0` 时输入侧 `-fflags nobuffer` 会吞首个 IDR（导致 0 帧），不得恢复；`qsv` 在 `-hwaccels` 列表但实跑失败，须实跑样本判定；scrcpy 5.2 session 头只有 12B、无 payload。
- 改 `mp4mux.py` 必跑 `temp/strict_mp4_check.py`（宽松解析是自检盲区）。

## 4. 环境与真机

- 构建：`.venv/Scripts/python.exe build.py`（venv 已重指向 `E:\workbuddy\versions\5.14.2\resources\vendor\python`）；依赖见 `requirements.txt`。
- USB：`985465d0` 小米 2107119DC / Android 14（MIUI 锁屏，未解锁时 `--check` 截屏 0 字节；无线 TLS `adb-985465d0-25GsCg._adb-tls-connect._tcp`，`adb pair` 正向实测已闭环）。
- 局域网：`192.168.76.113:5555` / `.120:5555` Z93A / RK3568B2 / Android 11（定制 TV ROM，无无线调试配对）；`268a3d5d` 小米 24129PN74C / Android 14；`192.168.76.72:5555` BAOFENG_TV / Android 6 / `su0` root（用户备份验证机，常离线，重连失败为 TCP 10060）；`.145` S905L3_776 root（录屏主力机，常离线）。
- 临时目录 `temp/` 仅保留 `platform-tools/`、空 `dist/`、`build/` 与 6 个当前复验/发布脚本（`strict_mp4_check.py`、`v119_tv_test.py`、`v124_*.py`）；其余探针、截图录像与中间产物已清理。

## 5. 后续改进规划（v1.25.0 之后）

**主线规划与六项 P1 Backlog 已全部完成并发布**（v1.0~v1.25.0、需求 R1~R8 / E1~E11、开心助手对标承诺项、v1.19.0 审查 #1~#13、A 交付可信度 / B 高频运维 / C 工程健康第二轮 / scrcpy 升级 / 六项 P1 增强）。**没有强制待办**，剩余为「待复验项 + 可选 P2/长线 + 明确不做清单」：

### 5.1 待复验（需外部条件，不伪造通过）

| 项 | 条件与现状 |
|---|---|
| Android 6 `.72` scrcpy 5.2 完整 6 项 | 设备离线（TCP 10060）；已完成 raw/mp4，缺真投屏/音频/触控；恢复后跑 `temp/v124_scrcpy_gray_probe.py 192.168.76.72:5555` |
| >71 分钟长录制的微秒时间轴溢出 | 未实测，需长时稳定录制条件 |
| 分区写回 `restore_selected` | 高危操作，仅只读 dd 备份验证过；建议维持不执行 |

### 5.2 可选 Backlog（按优先级，需用户确认取舍）

- **P2 体验与素材**：脚本模板包 + 图标包；插件/素材构思（不复制第三方素材）；「我的应用」口径待产品确认。
- **长线音视频架构**：scrcpy 5.2 单会话多路复用（同时录制 + 真投屏，绕开设备端单 server 限制）；H.265/AV1 支持；打包体积优化（内置 ffmpeg 81 MB 精简构建）。

### 5.3 明确不做

分区挂载、默认桌面强制切换、MAC 修改、固件定制/updateEx/fastboot 刷写、同设备 scrcpy 并发会话（设备端限制，已以显式互斥替代）、触控视频流镜像解码器、蓝牙只读管理、脚本扩展目录、系统装饰补齐、短信/联系人等隐私数据。

## 6. 版本索引（历史细节见 `DECISIONS.md` 与远端仓库 `docs/`）

v1.14.2 录像打不开双根因 + 内置 ffmpeg；v1.15 深色模式/触控镜像/多设备并行；v1.16 录制平滑与布局；v1.17 界面系统化 + 首页 + 电视真机修复；v1.18 P0 三独立页 + P1 应用详情/系统工具 + P2 工程拆分与 CI；v1.19 真投屏/脚本/批量运维 + 审查热修；v1.20 真投屏异步化 + 体验工程化；v1.21 债务清理与稳定性；v1.22 交付可信度 + 高频运维；v1.23 工程健康第二轮 + root 备份闭环；v1.24 scrcpy 2.4 → 5.2 灰度升级；v1.25 六项 P1 增强 + 夜间回归 + CI 自动发布。
