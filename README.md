# ADB Screen Tool

**免安装单文件 Windows ADB 截屏与设备运维工具** — 输入 IP 即连设备，一键截屏录屏、应用安装与卸载建议、性能监控、远程控制、局域网设备发现。

<p align="center">
  <img src="assets/app-wordmark.png" width="380" alt="ADB Screen Tool">
</p>

[English](#english) | 简体中文

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Platform: Windows](https://img.shields.io/badge/platform-Windows-0078D6.svg)]()
[![Python](https://img.shields.io/badge/Python-3.10%2B-blue.svg)]()
[![Built with PySide6](https://img.shields.io/badge/UI-PySide6%20(Qt6)-41CD52.svg)]()
[![ADB](https://img.shields.io/badge/adb-platform--tools%20bundled-3DDC84.svg)]()
[![Version](https://img.shields.io/badge/version-v1.25.0-2563EB.svg)](releases)

---

## 这是什么

一个**单文件 exe**，双击即用。**不需要装 Python、不需要装 adb、不需要装任何驱动**——adb 已经内置在 exe 里。

原来的需求只是一个 `.bat` 脚本：填 IP → `adb connect` → `screencap` → 拉图落盘。这个工具把它做成了一个完整的图形界面，并接入了 adb 能做的设备运维能力。

## 下载

| 方式 | 说明 |
|---|---|
| [Releases v1.25.0](https://github.com/st800820/adb-screen-tool/releases/tag/v1.25.0) | `ADB_Screen_Tool.exe`（59,310,728 字节），**推荐（最新）**：**六项 P1 增强**——脚本变量/循环重试/文本不存在、批量卸载与批量 Shell、缓存分项与权限授予撤销、连接历史别名收藏、夜间回归自动化、CI 自动发布（免 PAT）；本地副本 `output/ADB_Screen_Tool_v1.25.0.exe` |
| [Releases v1.24.0](https://github.com/st800820/adb-screen-tool/releases/tag/v1.24.0) | `ADB_Screen_Tool.exe`（59,290,758 字节）：**scrcpy server 2.4 → 5.2 灰度升级**——双版本共存、协议适配与 Android 6/11/14 真机灰度验证，`ADBTOOL_SCRCPY_VERSION=2.4` 可回退 |
| [Releases v1.23.0](https://github.com/st800820/adb-screen-tool/releases/tag/v1.23.0) | `ADB_Screen_Tool.exe`（58,555,877 字节），**工程健康第二轮 + root 真机备份闭环**——长 `__init__` 拆分、统一危险操作确认与操作记录、`.72` root dd 备份 17/17 闭环 |
| [Releases v1.22.0](https://github.com/st800820/adb-screen-tool/releases/tag/v1.22.0) | `ADB_Screen_Tool.exe`（58,495,629 字节），**交付可信度 + 高频运维补齐**——14 页脱敏图解、固件备份分区勾选/控制台/进度/manifest、清除加速、扫描增强、ADB 5037 端口诊断、自动重连心跳 |
| [Releases v1.21.0](https://github.com/st800820/adb-screen-tool/releases/tag/v1.21.0) | `ADB_Screen_Tool.exe`（58,471,200 字节），**历史债务清理与稳定性**——except 治理审计进 CI、同设备 scrcpy 会话互斥与精确清理、硬解实跑探测与真投屏硬解/回退、`adb pair` 校验与 CLI、真投屏 0 帧解码与 GBK 自检崩溃修复 |
| [Releases v1.20.0](https://github.com/st800820/adb-screen-tool/releases/tag/v1.20.0) | `ADB_Screen_Tool.exe`（58,450,140 字节），**真投屏握手异步化** + `drain_control` 锁 + `_feed` 队列解耦 + `ControlPage` 拆分 + ruff 与离屏 UI 冒烟进 CI |
| [Releases v1.14.2](https://github.com/st800820/adb-screen-tool/releases/tag/v1.14.2) | `ADB_Screen_Tool.exe`（约 55 MB），**修复录像无法打开（封装双 bug：mvhd/stsc）+ 内置 ffmpeg 录制后 faststart 优化（moov 前置，秒开）** |
| [Releases v1.14.1](https://github.com/st800820/adb-screen-tool/releases/tag/v1.14.1) | `ADB_Screen_Tool.exe`（约 28 MB），**修复老配置录屏引擎未迁移（卡顿修复生效）+ 音频支持按 Android 版本明示（<11 系统限制并提示）+ 电源图标修复** |
| [Releases v1.14.0](https://github.com/st800820/adb-screen-tool/releases/tag/v1.14.0) | `ADB_Screen_Tool.exe`（约 28 MB），**触控镜像（鼠标直控）+ 深色模式 + 多设备并行监控 + 广告清理 + 性能悬浮窗 + eMMC 健康/固件备份（需 root）+ 录屏平滑补帧** |
| [Releases v1.13.0](https://github.com/st800820/adb-screen-tool/releases/tag/v1.13.0) | `ADB_Screen_Tool.exe`（约 28 MB），**scrcpy 内嵌录制（音频 Android 11+）+ 全局搜索框 + 设备列表卡片化 + 性能四环仪表与温度趋势** |
| [Releases v1.12.0](https://github.com/st800820/adb-screen-tool/releases/tag/v1.12.0) | `ADB_Screen_Tool.exe`（约 28 MB），**推荐**：**遥控器图标与配色调整 + 预设/宏等宽同屏** |
| [Releases v1.11.0](https://github.com/st800820/adb-screen-tool/releases/tag/v1.11.0) | 遥控器按键化布局 + 应用/性能自动加载 + 设备信息合并 |
| [Releases v1.10.0](https://github.com/st800820/adb-screen-tool/releases/tag/v1.10.0) | VFR→CFR 录制规整 + 截图实时预览 + 网络抓包 |
| [Releases v1.9.0](https://github.com/st800820/adb-screen-tool/releases/tag/v1.9.0) | 录制质量诊断 + 芯片参数 + MAC 复制 + 版本检查 |
| [Releases v1.8.0](https://github.com/st800820/adb-screen-tool/releases/tag/v1.8.0) | 快捷操作 + 按键宏 + 遥控区紧凑化 + 诊断采集左右分栏 |
| [Releases v1.7.0](https://github.com/st800820/adb-screen-tool/releases/tag/v1.7.0) | 导航重排 + 远程控制整合文件传输/预设/自动化 + 应用调试信息 + 录制预览 |
| [Releases v1.6.0](https://github.com/st800820/adb-screen-tool/releases/tag/v1.6.0) | 应用名称与运行状态 + 诊断采集增强 + 启动扫描只列不连 |
| [Releases v1.5.0](https://github.com/st800820/adb-screen-tool/releases/tag/v1.5.0) | 界面重构 + 遥控器Pro / 诊断采集 / 安装冲突诊断 / 启动自动扫描 |
| [Releases v1.4.0](https://github.com/st800820/adb-screen-tool/releases/tag/v1.4.0) | 长录制不再碎片化（设备能力自适应 + 多段自动无损合并） |
| [Releases v1.3.1](https://github.com/st800820/adb-screen-tool/releases/tag/v1.3.1) | 界面配图说明 + 工程整理 |
| [Releases v1.3.0](https://github.com/st800820/adb-screen-tool/releases/tag/v1.3.0) | 录屏可用性修复 + 定时起止 + 遥控器布局 |
| [Releases v1.2.0](https://github.com/st800820/adb-screen-tool/releases/tag/v1.2.0) | 新增屏幕录制模块 |
| [Releases v1.1.0](https://github.com/st800820/adb-screen-tool/releases/tag/v1.1.0) | 交互优化与瘦身 |
| [Releases v1.0.0](https://github.com/st800820/adb-screen-tool/releases/tag/v1.0.0) | 首个公开版本（约 39 MB） |
| 源码自行打包 | 见下方[从源码构建](#从源码构建) |

> **v1.25.0 已发布**：**六项 P1 Backlog 全部落地**——脚本新增 `${var}` 变量/`setvar`/`loop` 循环重试与「文本不存在」条件；批量运维新增批量卸载与批量 Shell（白名单+高危拦截+二次确认）；应用详情新增缓存分项、仅清缓存与运行时权限授予/撤销；连接历史支持别名与收藏；`tools/nightly_regression.py` + `.github/workflows/nightly.yml` 实现夜间回归；`.github/workflows/release.yml` 用内置 `GITHUB_TOKEN` 实现 CI 自动发布（免 PAT）。单测 161/161（详见 `docs/20261231_v1.25.0_验收报告.md` 与 `docs/夜间回归与自动发布.md`）。
> **v1.24.0 已发布**（Release 505085962，CI run 52929487716 success；`output/ADB_Screen_Tool_v1.24.0.exe`）：**scrcpy 内嵌 server 由 v2.4 灰度升级到 v5.2**——双版本 jar 随包共存（设备端独立路径互不覆盖，设置 `ADBTOOL_SCRCPY_VERSION=2.4` 即回退），新增 `src/scrcpy_protocol.py` 按版本分派握手头（12B/4B）、session 元数据与帧标志位；Android 6/11/14 多设备真机灰度验证，单测 143/143，`NOTICE` 补齐 scrcpy Apache-2.0 声明（详见 `docs/20261231_v1.24.0_验收报告.md`）。
> **v1.23.0 已发布**（Release 504953025，CI run 52910357893 success）：**C 工程健康第二轮**——`RecordPage.__init__`（429 行）与 `DiagnosticsPage.__init__`（281 行）按职责拆分（渲染 0 像素差）、13 处散装危险确认收敛到统一 `danger_confirm` + 操作记录（设置页可查）、`adb.pull` 显式 serial 与批量推送暂存稳定性修复；`.72` root 真机固件备份 dd 全链路 **17/17** 闭环。单测 136/136（历史明细见 `HANDOFF.md`）。
> **v1.22.0 已发布**（`output/ADB_Screen_Tool_v1.22.0.exe`，Release 504889834，CI run 52899706419 success）：**A 交付可信度**——14 页脱敏图解（RFC 5737 虚构演示数据）、滞后文档与风险台账同步；**B 高频运维补齐**——固件备份分区勾选 + 实时控制台与进度 + manifest、清除加速（范围列明/二次确认/结果汇总）、扫描增强（网卡/超时/并发/历史）、ADB 5037 端口诊断、30 s 心跳与断线自动重连一次。单测 132/132、113 真机端到端 44/44（历史明细见 `HANDOFF.md`）。
> **v1.21.0 已发布**（`output/ADB_Screen_Tool_v1.21.0.exe`，Release 504793277，CI run 52884314003 success）：**历史债务清理**（`ControlPage.__init__` 拆分、231 处宽泛/裸 except 全量治理并进 CI 审计）、**同设备 scrcpy 会话互斥与精确清理**（设备端 scrcpy 2.4 不支持并发，明确互斥提示）、**硬解实跑探测 + 真投屏硬解加速与回退**、**`adb pair` 校验与 CLI 入口**、**真投屏 0 帧解码与 GBK 自检崩溃修复**；单测 123/123、真机专项 12/12。
> **v1.20.0 已发布**（Release 504645682，CI run 52865965720 success）：真投屏握手异步化、`drain_control` 锁与异常恢复、`_feed` 有界队列解耦、`ControlPage` 拆分 + ruff 静态检查 + 离屏 UI 冒烟进 CI；单测 104/104、真机端到端 44/44。
> **v1.18.0 ~ v1.19.1 已发布并包含在最新版中**：P0 三独立页（设备列表 / 文件管理 / 存储健康与固件备份）+ logd 一键修复、方向键长按连发、录制增强、应用详情与权限、系统工具集、工程包拆分与 GitHub Actions CI、真投屏 / 自动化脚本 / 批量运维、代码审查 6 项热修（命令注入 / 旧 XML 假阳性 / 配置原子写 / 非 ASCII 安装 / scrcpy serial 归属 / stdout drain）。历史明细见 `HANDOFF.md` 与 `DECISIONS.md`。

> exe 为 Windows 64 位可执行文件，**免安装**：直接丢到任意目录（或 U 盘）双击运行即可。
> 首次运行会把内置 adb 复制到 `%LOCALAPPDATA%\ADBScreenTool\platform-tools\`，之后不再重复复制。

### 首次使用请开启 USB 调试

| 设备 | 路径 |
|---|---|
| USB 连接 | 设置 → 关于手机 → 连点"版本号"7 次 → 开发者选项 → 打开「USB 调试」 |
| 无线（Android 11+） | 开发者选项 → 无线调试 → 打开，用【配对】按钮输入配对码 |
| 无线（旧版本） | 机顶盒/盒子类需自行开启 adb over TCP（端口 5555） |

## 功能

| 模块 | 能力 |
|---|---|
| **首页** | **「我的设备」仪表盘**：屏幕预览（按需刷新，不落盘）+ 四环仪表（CPU / 内存 / 温度 / 存储）+ 设备摘要 10 行 + 5×2 快捷操作宫格（截屏/录屏/应用/遥控/文件/性能/诊断/扫描/设备/设置），未连接时给空状态引导 |
| **连接** | Windows 风格**分段式 IP 输入**（`192` `168` 已预填，可改）、一键连接 5555、**Android 11+ 无线调试配对**（`adb pair`）、读取 USB 设备列表；**启动后扫描当前网段并弹出设备选择框**（只列出开放 5555 端口的主机，**不自动连接**，需手动确认）；**连接成功按钮变绿、失败变浅红**；**连接后顶部显示 IP 与 MAC，点击任一即可复制**；**启动时自动检查新版本**（发现新版本可一键打开下载页，可在设置里关闭） |
| **设备信息** | **固定 18 项**（设备类型置首）：设备类型/**型号 / 名称（合并）**/制造商/Android 版本/SDK/安全补丁/构建指纹/序列号/处理器/**芯片参数（厂商 + 型号 + 核心数 + 架构 + 最高主频）**/屏幕分辨率/内存/存储/电池/网络/**运行时间（已开机 x 天 hh:mm:ss）**/**系统负载（1/5/15 分钟并注明含义）**/**Root 状态（只留结论，判定依据在悬浮提示里）**；卡片行高随内容自适应；**只导出本页设备信息**（TXT / JSON） |
| **屏幕截取** | **进入页面自动显示设备当前画面（实时预览，不落盘）**、一键截屏、右侧大预览 + 最近截图三列表格（路径 / 名称 / 大小，双击任意行打开）、连续连拍、保存目录可改、文件名 `yyyyMMddHHmmss.png`（秒级）、PNG/JPG（选 JPG 时真正转码）、复制到剪贴板、显示本次截屏耗时 |
| **屏幕录制** | 默认使用 scrcpy 内嵌引擎录制 H.264 MP4；内部音频默认关闭，开启前明确确认（Android 11+ 且设备支持）；平滑补帧后按样本引用重建 MP4 数据；录制历史按时间倒序显示；时长控件支持步进箭头和滚轮；仍支持 screenrecord 回退、分段合并、定时录制、预览与质量诊断 |
| **应用管理** | 安装、批量安装与安装失败诊断；已安装列表含应用名、包名、状态、用途和卸载建议；支持名称/包名搜索、逐项勾选、全选当前搜索结果和批量卸载（一次最多 20 个）；系统应用会被跳过，卸载前逐项确认；另含前台 Activity、启动/强停、清除数据与 APK 导出；**应用详情**：解析 `dumpsys package` 展示版本 / SDK 范围 / 安装与更新时间 / 安装来源 / 签名 / 主 ABI / APK 路径 / 数据目录，权限清单带中文说明与「安装时 / 运行时 / 已授予」状态，可复制摘要、导出 TXT、打开系统应用信息页 |
| **远程控制** | 遥控按键（方向键长按连发）、文件传输、显示快捷设置（亮度与方向）、**系统工具集**（分辨率与 DPI 应用 / 重置、动画缩放、默认桌面、时区、预装应用停用 / 启用，改后自动回读校验；**清除加速**范围列明、默认仅安全项、高影响项二次确认并汇总结果）、**真投屏**（scrcpy H.264 视频流 → 内置 ffmpeg 解码 → 实时画面，流畅 / 标准 / 清晰三档，鼠标直控；**硬解实跑探测** d3d11va/dxva2/cuda，失败自动回退软解；另有 screencap 轮询的「触控镜像」；同设备 scrcpy 会话互斥，避免误杀与残留）、**自动化脚本**（按键 / 输入文本 / 等待 / 点击 / 滑动 / 启动应用 / 截屏 / 条件等待，录制回放、插入编辑、JSON 导入导出、旧按键宏自动迁移）、应用启动预设与按键宏；应用列表、启动、停止、提取 APK 和卸载统一放在「应用管理」 |
| **设备列表 / 批量运维** | 在线设备卡片（型号 / 在线态 / 点击切换）、最近连接（重连 / 移除）、手动 IP+端口连接、无线配对 / 扫描入口；头部「批量运维」：勾选多台在线设备并行执行 **批量截屏 / 安装 APK / 推送文件 / 采集日志**，逐台显示状态、结果路径与耗时 |
| **诊断采集** | **左列上下**：采集操作区（一键快照 / 时间书签 / 截屏归档 / 导出报告 / 打包 ZIP）与**实时日志 / 终端**双标签；**右列**：会话信息（设备/目录/时长/书签）、**应用调试信息**（选应用一次抓齐包信息摘要、内存、进程、该应用日志与崩溃记录）、历史会话（打开/删除）；不内置抓包，保持单文件零依赖 |
| **性能监控** | CPU / 内存 / 电池 / 网络速率实时曲线，纵轴从底部 0 到顶部上限；存储总量与占用，自绘曲线，采样间隔可调，CSV 导出 |
| **存储备份** | eMMC 健康表、分区勾选（默认勾选 ≤64MB 小分区）与过滤、多选 dd 备份 + pull + `.img.sha256` + `manifest.json`、黑底实时控制台与进度条、恢复分区（默认禁用，须勾选风险+弹窗确认+大小校验）、导出报告（需 root） |
| **局域网扫描** | 分段式网段前缀、本机网卡下拉自动填前缀、超时/并发可调、并发探测 5555 端口与扫描历史回填，结果含型号/硬件类型/Android 版本，一键连接；按钮底色随在线状态变化 |
| **设置** | 基本设置（**默认保存目录留空即软件所在目录，手动更改后会记住**）、启动扫描与断线自动重连开关、ADB 5037 端口占用诊断与服务重启、adb 环境自举（可选加入用户 PATH）、开发者工具（端口转发、重启、Root，二次确认） |
| **关于** | 独立一栏（导航最底部）：品牌图标、问题反馈入口、开源仓库、MIT 协议、版本号、使用说明、免责声明与默认保存位置说明 |

---

## 界面图解

以下 14 张截图由 `tools/render_demo_shots.py` 用 **RFC 5737 文档保留地址与虚构设备名**离线生成，不含真实 IP、序列号、MAC 或个人目录。

| # | 页面 | 界面 | 主要用途 |
|---|---|---|---|
| 01 | 首页 | <img src="assets/screenshots/01_home.png" width="260" alt="首页"> | 「我的设备」仪表盘：屏幕预览 + CPU/内存/温度/存储四环 + 设备摘要 + 5×2 快捷操作宫格，未连接时给空状态引导 |
| 02 | 设备列表 | <img src="assets/screenshots/02_devices.png" width="260" alt="设备列表"> | 在线设备卡片、最近连接（重连/移除）、手动 IP+端口连接、无线配对与扫描入口，头部「批量运维」 |
| 03 | 设备信息 | <img src="assets/screenshots/03_info.png" width="260" alt="设备信息"> | 设备头卡 + 18 项分组卡片（系统 / 硬件 / 存储与电池 / 网络与运行），支持复制序列号与 TXT/JSON 导出 |
| 04 | 屏幕截取 | <img src="assets/screenshots/04_screenshot.png" width="260" alt="屏幕截取"> | 进入即实时预览、一键截屏与连拍、右侧大预览 + 三列历史表、PNG/JPG 转码与剪贴板 |
| 05 | 屏幕录制 | <img src="assets/screenshots/05_record.png" width="260" alt="屏幕录制"> | 左设置（高级项折叠）+ 右状态/预览/历史分栏；默认 scrcpy 内嵌引擎、平滑补帧、严格 MP4 校验 |
| 06 | 应用管理 | <img src="assets/screenshots/06_apps.png" width="260" alt="应用管理"> | 安装与失败诊断、名称/包名搜索、勾选批量卸载、应用详情/权限、前台 Activity、启停与清数据 |
| 07 | 远程控制 | <img src="assets/screenshots/07_control.png" width="260" alt="远程控制"> | 4 个 Tab：遥控器（方向键长按连发）、文件传输、显示与系统（系统工具集）、自动化与真投屏/触控镜像 |
| 08 | 文件管理 | <img src="assets/screenshots/08_files.png" width="260" alt="文件管理"> | 本地/设备双栏 + 串行任务队列，上传/下载/新建目录/重命名/删除，`_safe_remote` 路径穿越防护 |
| 09 | 诊断采集 | <img src="assets/screenshots/09_diagnostics.png" width="260" alt="诊断采集"> | 快照/书签/导出报告/ZIP + 实时日志与终端双标签，右侧会话信息、应用调试与历史会话，logd 一键修复 |
| 10 | 存储备份 | <img src="assets/screenshots/10_storage.png" width="260" alt="存储备份"> | eMMC 健康表、分区表与过滤、dd 备份 + pull + `.img.sha256`、恢复分区二次确认、导出报告 |
| 11 | 性能监控 | <img src="assets/screenshots/11_perf.png" width="260" alt="性能监控"> | CPU/内存/电池/网络速率实时曲线（纵轴 0→上限）、存储占用、采样间隔可调、CSV 导出与悬浮窗 |
| 12 | 局域网扫描 | <img src="assets/screenshots/12_scan.png" width="260" alt="局域网扫描"> | 分段式网段前缀 + 并发探测 5555 端口，结果含型号/硬件类型/Android 版本，一键连接 |
| 13 | 设置 | <img src="assets/screenshots/13_settings.png" width="260" alt="设置"> | 默认保存目录、启动扫描开关、ADB 环境自举与加入用户 PATH、开发者工具（端口转发/重启/Root） |
| 14 | 关于 | <img src="assets/screenshots/14_about.png" width="260" alt="关于"> | 品牌图标、问题反馈入口、开源仓库、MIT 协议、版本号、使用说明与免责声明 |

## 快速上手

1. 双击 `ADB_Screen_Tool.exe`
2. 顶部输入框已预填 `192` `.` `168`，补齐后两段（端口默认 `5555`），点【连接】——**成功时连接按钮变绿**
3. 左侧选【屏幕截取】→ 点【立即截屏】
4. 截图默认存到 **exe 所在目录**，文件名如 `20261201201346.png`；点【浏览…】可改目录
5. 需要录像就进【屏幕录制】：默认使用 scrcpy 内嵌引擎；选择时长（时:分:秒）→【开始录制】，结束后等待状态提示“录制完成”再打开文件。录制设备内部声音需主动勾选，Android 11+ 且设备/系统支持；未勾选时为静音录像。
   - 需要定时录制：把「定时录制」切到**指定开始与结束日期时间**，点【选择】用日历挑时间，结束时刻到达自动停止
   - 录制失败多半是**设备锁屏或息屏**，程序已自动唤醒屏幕；仍失败请先解锁设备

### Android 11+ 无线调试配对

1. 设备上：开发者选项 → 无线调试 → 「使用配对码配对设备」，记下显示的 **IP 地址和端口** 与 **6 位配对码**
2. 工具上点【配对】，填入上面两个值 → 确定
3. 回到连接栏，用设备主界面显示的 **连接端口**（与配对端口**不是同一个**）连接

### 局域网批量发现

1. 左侧进入【局域网扫描】模块，网段前缀默认取自连接栏（分段输入，可改），端口默认 `5555`
2. 点【开始扫描】，并发探测整段网段（64 线程，通常 2~4 秒出结果）
3. 结果表格显示 IP、型号、**硬件类型**、Android 版本与状态；点【连接】即自动完成 `adb connect` 并切到该设备，后续截屏/录屏/应用/性能等模块立即可用

## 常见问题

**Q：连不上设备？**
按顺序排查：① 设备与本机是否在同一网段、能 ping 通；② 设备是否开启 adb over TCP（`adb tcpip 5555`）；③ Windows 防火墙是否拦截；④ 是否被其他 adb server 占用（`adb kill-server` 后重试）。工具在连接失败时也会给出这四步提示。

**Q：录屏是怎么实现的？会不会录出坏文件？**
默认通过 scrcpy server 把 H.264 视频流直接保存到电脑，避免先录到设备存储再拉取；停止后整理 MP4 索引、快速打开布局并校验文件。Android 11+ 可选录制内部音频，但部分厂商系统会限制采集。旧设备或 scrcpy 启动失败时可切换到设备端 `screenrecord`，由工具按设备上限分段录制，停止时发送中断信号确保 MP4 写完索引。

**Q：录制时长很长会生成一堆碎片吗？（v1.4.0 起）**
v1.4.0 起做了两层改进，长录制不再产生一堆碎片：

1. **按设备能力自适应**。程序先读取设备端 `screenrecord --help` 判断单段上限：
   - **新版 Android**（帮助文本含 `Set to 0 to remove the time limit`）支持不限时长，单段实测可录到 **1800 秒** —— 长录制基本**不分段**，直接产出一个文件；
   - **旧版 Android**（如 4.4，帮助文本含 `Default / maximum is 180.`）单段硬限 180 秒，仍按 180 秒分段续录。
   - 万一帮助文本与实际实现不符，程序会从运行时报错 `Time limit 200s outside acceptable range [1,180]` 中解析出**真实上限**并自动降级适配，不会中断录制。

2. **多段自动合并**。若确实产生了多个分段（如旧系统长录制），录制结束后默认**自动合并为一个完整文件**：采用**无损重新封装（remux）**——H.264 码流原样保留，只重建 MP4 的采样表，**画质无损、速度极快、体积不增**。合并成功后自动删除中间分段，目录里只剩一个完整文件；合并失败时保留全部分段，不丢数据。WebM 属 EBML 容器，暂不支持自动合并，会保留全部分段并给出提示。

合并开关位于【屏幕录制】页的「录制结束后自动把多个分段合并为一个文件」，默认勾选。

**Q：录屏没生成文件是什么原因？（v1.3.0 修复）**
v1.2 有两个会导致「录制结束，未生成文件」的缺陷，v1.3.0 均已修复：
1. **Android 11+ 息屏/锁屏时 `screenrecord` 会立即失败**（报 `INVALID_LAYER_STACK`，只留 0 字节空文件）。程序现在**开始录制前自动唤醒屏幕并解除锁屏**。
2. **adb 的 Windows 版在目标路径含非 ASCII 字符时会报 `cannot create file/directory`**，中文目录下必然拉不回文件。程序现在**先拉到纯 ASCII 临时目录，再搬运到最终位置**，中文目录可正常保存。

此外还修复了：停止录制时进程名必须精确等于 `screenrecord`（此前会误命中 `com.miui.screenrecorder` 导致 `Operation not permitted`）；拉取失败时**保留设备端文件**不再误删；失败时把设备端原始错误回显到界面上。

**Q：exe 约 58MB，体积是怎么构成的？**
打包时排除了未使用的 Qt 模块（QtQuick / 3D / 多媒体 / Charts 等），并在 **spec 文件层**剔除了用不到的二进制：软件 OpenGL 兜底库、重复的 VC 运行库、冷门图片格式等（基础程序约 28MB）。v1.14.2 起内置 ffmpeg 6.0（约 81MB 源文件，压缩进包后约 27MB）用于真投屏解码与录制后 faststart，另含 scrcpy-server.jar（69KB）与 adb（约 3MB）。这是为「免安装单文件 + 真投屏/硬解」接受的体积取舍。

**Q：目标电脑没装 adb 也能用吗？**
能。adb 已内置在 exe 内，首次运行会自动物化到 `%LOCALAPPDATA%\ADBScreenTool\platform-tools\` 并调用，**不依赖目标机是否装过 adb，也不要求 exe 目录可写**。如果希望命令行里也能直接敲 `adb`，可在【设置 → ADB 环境】点【加入用户 PATH】（只改用户级变量，不需管理员权限）。

**Q：为什么把 adb 复制到 `%LOCALAPPDATA%`？**
PyInstaller 单文件 exe 把内置文件解压到临时目录，**退出即删**。而 adb 会派生常驻 server 进程，源文件没了 server 就失效。因此首次运行物化到持久目录后调用。

**Q：Root 检测的结论可靠吗？**
结论来自多路证据交叉验证：su 二进制常见路径逐个探测、已安装的 root 管理器包、`ro.build.tags` / `ro.debuggable` / `ro.build.type` 系统属性、以及当前 shell 的实际 uid。输出为"已 root / 疑似 root / 未 root"并附判定依据，证据不足时不会下断言。

**Q：应用列表里的「卸载建议」准吗？**
依据包名规则库推断（系统桌面/输入法/权限控制器等 → 不可卸载；厂商组件 → 谨慎卸载；第三方应用 → 通常可安全卸载），是**参考建议而非厂商策略**，卸载前请自行确认。

**Q：截图保存在哪？**
默认 exe 所在目录。可在【屏幕截取】页【浏览…】更改，或在【设置】里改默认目录。录屏文件默认同样保存在该目录。

**Q：支持哪些设备？**
已在 **Android 4.4.2 机顶盒**、**Android 6 / 11 电视盒子（Z93A / BAOFENG_TV）** 与 **Android 14 手机** 上多机验证通过。工具对老设备的命令集做了兼容处理（不依赖 `head`/`tail`/`awk`/`ifconfig` 等外部命令，解析全部在本地完成）。内部音频录制与 `adb pair` 无线配对需 Android 11+ 且依设备/系统支持。

**Q：有没有命令行自检？**
有。`ADB_Screen_Tool.exe --check [ip[:port] | 序列号]` 会自检 adb 定位、连接与截屏链路，写出报告并返回退出码，便于批量验证。
加 `--with-record` 会**额外自检录屏链路**（唤醒屏幕 → 录制 6 秒 → 拉回本地 → 校验 MP4 的 `ftyp`/`moov` 索引），录屏有问题时用它最快定位。

还有一条 `--merge-test <分段目录>`：把该目录下 `_partNN` 命名的 MP4 合并成一个并校验容器结构，
用于确认**打包产物内置的合并模块可用**（源码环境跑通不代表打包后能 import 到）。

**Q：截屏提示失败？**
部分系统（如 MIUI）在**锁屏梦镜状态**下 `screencap` 会静默失败并产出 0 字节文件。此时程序会提示「设备处于锁屏状态，请先解锁」。程序已自动尝试唤醒屏幕，但带密码锁的设备仍需手动解锁。

## 从源码构建

```bash
git clone https://github.com/st800820/adb-screen-tool.git
cd adb-screen-tool

python -m venv .venv
.venv/Scripts/python.exe -m pip install PySide6-Essentials pyinstaller pillow
```

### 准备 platform-tools

```bash
# 下载并解压 platform-tools（Apache-2.0）到 temp/platform-tools/
#   https://developer.android.com/tools/releases/platform-tools
# 需要其中的 adb.exe / AdbWinApi.dll / AdbWinUsbApi.dll
```

### 打包单文件 exe

```bash
.venv/Scripts/python.exe build.py
```

`build.py` 会自动生成 `.spec` 文件并调用 PyInstaller 完成打包，**产物直接落在 `output/ADB_Screen_Tool.exe`**（唯一交付目录，不再另建 `dist/` 副本）。

> **为什么用 spec 而不是命令行参数？**
> PyInstaller 只支持 `--exclude-module`（Python 模块级），要剔除**二进制**（`opengl32sw.dll`、`Qt6Network.dll`、OpenSSL 等）必须写 spec，
> 在 `Analysis` 之后过滤 `a.binaries`。这也是体积从 39MB 降到 27MB 的关键。

### 开发命令

```bash
# 启动 GUI
.venv/Scripts/python.exe src/adbtool.py

# 离屏渲染 14 页界面截图到 output/ui（加 --dark 出暗色）
.venv/Scripts/python.exe src/adbtool.py --render output/ui --size 1080x690

# 单元测试（161 项）
.venv/Scripts/python.exe -m unittest discover -s tests -v

# 本地复现 CI（编译检查 + ruff + except 审计 + 单测 + 亮/暗 28 张渲染）
.venv/Scripts/python.exe tools/ci_check.py

# 硬解能力实跑探测 / 无线配对命令行入口
.venv/Scripts/python.exe src/adbtool.py --hwdec-test
.venv/Scripts/python.exe src/adbtool.py --pair 192.168.1.100:37547 123456

# 真机自检（--with-record 连录屏链路一起验：唤醒屏幕 → 录制 6 秒 → 拉回 → 校验 MP4 索引）
.venv/Scripts/python.exe src/adbtool.py --check 192.168.1.100 5555 --with-record

# 合并模块自检（合并该目录下 _partNN 分段，校验容器结构与时长）
.venv/Scripts/python.exe src/adbtool.py --merge-test output/segments

# 重新生成品牌图标（需 Pillow）
.venv/Scripts/python.exe assets/make_icon.py
```

## 项目结构

```
adb-screen-tool/
├─ src/adbtool.py          入口薄壳（PyInstaller 入口，参数不变）
├─ src/adbtool/            PySide6 主程序包（约 17,700 行）
│  ├─ app.py               MainWindow（导航 / 顶栏 / 设备切换 / 主题）
│  ├─ cli.py               命令行：--check / --scrcpy-test / --ffmpeg-test / --render / --merge-test
│  ├─ core/                纯逻辑：constants / paths / config / adb / compat / utils / sysparse /
│  │                       appinfo / probe / media / metrics / emmc
│  ├─ ui/                  theme（设计令牌 + QSS + 暗色映射）/ icons / widgets
│  └─ pages/               一页一模块：home / devices / screenshot / record / app / control /
│                          diagnostics / perf / scan / info / files / storage / settings / about / batch
├─ src/scrcpy_record.py     scrcpy 内嵌录制（H.264 + 可选音频 → mp4mux）
├─ src/scrcpy_mirror.py     真投屏：scrcpy 视频流 → ffmpeg 管道解码 → RGB24 帧 + 同会话触控
├─ src/scrcpy_protocol.py   scrcpy 2.4 / 5.2 双版本协议规格（首参、握手头、session 包、帧标志位）
├─ src/scrcpy_touch.py      scrcpy 控制通道（默认 5.2，可回退 2.4；32 字节触控消息 / 按键注入）
├─ src/scrcpy_session.py    同设备会话互斥、push 锁、server_cmd(exec) 与 `[s]cid` 精确清理
├─ src/hwdec.py             ffmpeg 硬解实跑探测（内置 H.264 样本解码判定，软解兜底）
├─ src/tool_log.py          统一异常诊断日志与操作记录入口（配合 except 治理与 E6）
├─ src/adbtool/ui/confirm.py 统一危险操作二次确认 + 操作记录查看弹窗
├─ src/clean_boost.py       清除加速原语（范围列明 / 安全默认 / 逐项汇总）
├─ src/adb_service.py       本机 ADB 服务与 5037 端口占用诊断
├─ src/mp4mux.py            纯 Python MP4 封装（spool 暂存 / co64 / 平滑补帧 / CFR / 原子替换）
├─ src/mp4merge.py          MP4 无损合并器（纯 Python remux，不依赖 ffmpeg）
├─ src/macro_script.py      自动化脚本：步骤校验 / 描述 / JSON 导入导出 / 后台执行器
├─ src/batch_ops.py         批量运维原语：截屏 / 安装 APK / 推送文件 / 采集日志
├─ src/applabel.py          应用名称解析（纯 Python 解析 APK 的 AXML + resources.arsc）
├─ assets/screenshots/      README 用的 14 页脱敏演示截图（由 tools/render_demo_shots.py 生成）
├─ tests/                   unittest 161 项（含 UI 冒烟、异常治理、会话互斥、硬解、配对校验、清除加速、ADB 服务诊断、确认治理、scrcpy 双协议、v1.25 六项增强）
├─ .github/workflows/ci.yml  GitHub Actions：compileall + ruff + except 审计 + 单测 + 28 张渲染 + 打包 exe
├─ assets/                  图标 / 品牌图 / scrcpy-server.jar（2.4）+ scrcpy-server-v5.2（ffmpeg.exe 与 platform-tools 不入库，构建时现取）
├─ docs/                    需求 / 能力清单 / UI 设计 / 当前版本验收报告 / 质量路线图
│  └─ development/          DECISIONS.md（技术决策）/ RISKS.md（风险台账）
├─ tools/publish_release.py 发版脚本（Git Data API，绕开 git 传输层被代理阻断）
├─ tools/ci_check.py        本地复现 CI 的 test job
├─ tools/except_audit.py    AST 审计：禁止裸 except 与静默吞错
├─ tools/confirm_audit.py   审计：禁止散装 Yes/No 危险确认弹窗
├─ tools/render_demo_shots.py 生成 README 脱敏演示截图（虚构数据，不读真实 config.json）
├─ tools/render_shots.py   用真机数据渲染界面截图
├─ temp/platform-tools/    打包用的 adb 源文件（Apache-2.0，见 .gitignore 说明）
├─ output/                 打包产物
└─ build.py                打包脚本
```

## 路线图

- [x] v1.0 核心：连接 / 截屏 / 应用 / 文件 / 信息 / 性能 / 控制 / 日志
- [x] v1.1 增强：Root 检测、硬件类型推断、存储占用指标、局域网扫描独立模块、品牌图标与关于页、**体积 39MB → 27MB**
- [x] v1.2 增强：**屏幕录制模块**（格式/路径/命名/定时/时长倒计时）、**应用用途分析与卸载建议**、**设备信息扩至 18 项**、标题栏单行化、连接状态色反馈、网段前缀分段输入、**品牌 Logo 重制**
- [x] v1.3 增强：**录屏可用性修复**（唤醒屏幕 / 中文路径拉取 / 精确进程匹配 / 失败保留远端文件）、**定时录制支持开始与结束日期时间**、**录制时长支持时分秒**、**设备信息卡片行高自适应**、**远程控制改为遥控器布局**、**应用列表点击排序**、**录屏链路命令行自检**
- [x] v1.3.1 整理：工程空间清理（产物统一到 `output/`、发布脚本提升为 `tools/`）、**README 界面配图说明**（10 张截图逐张配功能解说）
- [x] v1.4 增强：**录屏设备能力自适应**（新版 Android 单段可录 1800 秒 / 不限时，长录制不产生碎片）、**多段自动无损合并为单文件**（remux，画质无损、体积不增，合并后自动清理分段）、**运行时报错自动降级适配真实单段上限**
- [x] v1.5 增强：**界面重构**（线性图标、卡片化布局、统一配色）、**遥控器 Pro 式远程控制**（圆形遥控盘 + 前台进程 + 应用预设）、**APK 安装冲突诊断与卸载重试**、**语义化 ADB 错误**、**诊断采集页**、**设备信息 JSON 导出**、**启动自动扫描网段**、**端口转发 / 重启 / Root 开发者工具**
- [x] v1.17 界面系统化：**新增首页仪表盘**（屏幕预览 + 四环 + 设备摘要 + 快捷宫格，导航 11 项置首）、
      **统一页头 + 设计令牌**（PageHeader / EmptyState / CollapsibleSection / RingGauge）、
      **四页布局重构**（录制页左设置+右状态/预览/历史分栏，应用管理安装日志折叠 + 空状态，
      远程控制 4 个 Tab：遥控器/文件传输/显示与系统/自动化，诊断采集 6 个 Tab）、
      **设备信息分组头卡**（型号头卡 + 4 组卡片）、**深色模式补齐**（滚动区/标签页/危险按钮/胶囊/提示条/关于页链接）
- [x] v1.11 优化：**遥控器按键网格化**（方向键首行、图标在文字右侧、频道与上下合并、维护动作平铺）、
      **应用管理 / 性能监控进入即自动加载**、**设备型号与名称合并**、**扫描前缀第三段默认留空**、
      **右侧预设与按键宏同屏显示**
- [x] v1.10 打磨：**录制 VFR→CFR 规整**（解决播放器卡顿）、**截屏首屏实时预览**、**诊断采集网络抓包**、
      **遥控器融合布局**（方向键居中 + 两侧功能键 + 频道合并 + 文本推送）、**文件传输可进入下级目录**、
      **修复打包后 HTTPS 不可用（OpenSSL 被误剔）**、构建不再清空 output 目录
- [x] v1.9 打磨：**录制质量诊断**（MP4 帧时间轴分析 + 掉帧建议，预览默认关闭）、**产出文件三列可双击打开**、
      **设备信息芯片参数**（厂商/型号/核心/架构/主频）与 Root 精简、**顶部 MAC 显示且 IP/MAC 点击复制**、
      **我的应用表头排序**、**安装入口合并**、**启动检查新版本**、启动扫描「连接并进入」
- [x] v1.8 打磨：**遥控区紧凑化**（遥控盘 190px，文件传输直接露出）、**自动化改为「快捷操作 + 按键宏」**
      （清理后台/清缓存/唤醒/息屏/回到桌面/静音/打开设置；录制遥控器按键原节奏回放）、
      **诊断采集左右分栏**（左：操作区 + 日志/终端；右：会话信息 + 应用调试 + 历史会话）
- [x] v1.7 重构：**导航重排为 10 项**（设备信息置首，文件传输并入远程控制，日志与终端并入诊断采集）、
      **远程控制四块布局**（遥控器+文件传输 / 我的应用 / 应用启动预设含随连接自启 / 自动化序列）、
      **诊断采集应用调试信息**（一次抓齐包信息/内存/进程/日志/崩溃）、**录制同步预览**（慢设备自动降频）、
      **截屏页大预览 + 三列历史**（含耗时与 JPG 真实转码）、**设备信息只导出本页信息**、运行时间/负载/存储等文案可读化
- [x] v1.6 增强：**应用列表新增「应用名称」与「运行状态」两列**（直接解析安装包内界面名称，带本地缓存）、刷新按钮与卡片标题同行、**诊断采集增强**（日志实时滚动 / 级别切换 / 暂停滚动 / 一键快照 / 导出诊断报告 / 历史会话）、**设置与关于拆分为两栏**、**启动扫描改为只列不连**
- [x] v1.17.1 真机测试修复：**录制平滑改只重排 PTS**（ffmpeg 解码 47–96 错 → 0）、静屏尾帧补齐与时长对齐、长边 800 配置迁移、root `su 0` 三模式、无电池设备显示「—」、不再调用会卡死 logd 的 `logcat -c`、自检在 screenrecord 空壳时自动 scrcpy 复验
- [x] v1.18.0 P0：**设备列表页**（在线/最近/配对/切换）、**文件管理独立页**（双栏+任务队列，上传/下载/重命名/删除/新建目录）、**存储健康与固件备份独立页**（eMMC 寿命/分区表/dd 备份+SHA256/恢复二次确认）、**日志服务一键修复**（重启 logd）；侧栏扩至 14 页
- [x] v1.18.1 P1 前两项：**方向键长按连发**（400 ms / 120 ms，单线程后台队列不卡界面）、**录制增强**（连续 2 s 无新帧欠载提示 + 录制后严格 MP4 容器与 ffmpeg 解码校验自动标注）
- [x] v1.18.2 P1 后两项：**应用详情 / 权限**（`dumpsys package` 解析：概要 12 行 + 权限清单中文说明与授予状态，复制 / 导出 TXT / 打开系统应用信息，兼容 Android 6/11/14 与 Shared UID）、**系统工具集**（分辨率与 DPI、动画缩放、默认桌面、时区、预装应用停用 / 启用，每次修改回读校验）；真机端到端 42/42、单测 23/23
- [x] v1.18.3 P2 工程化：**单文件 15,662 行拆为 `src/adbtool/` 包**（AST + symtable 自动拆分，行为等价 28 张渲染逐像素对比）、**GitHub Actions CI**（compileall + unittest + 28 张渲染 + 打包 exe）、本地 `tools/ci_check.py`
- [x] v1.19.0 真投屏 / 脚本 / 批量运维：**真投屏**（scrcpy H.264 视频流 → 内置 ffmpeg 软解 → 实时画面，三档画质，鼠标直控；修正 scrcpy 触控消息字节布局与视频空间坐标换算）、**自动化脚本**（8 种步骤、录制回放、条件等待、JSON 导入导出、旧按键宏迁移）、**批量运维**（多设备并行截屏 / 安装 APK / 推送文件 / 采集日志）；真机端到端 44/44、单测 59/59
- [x] v1.20.0 体验与工程化：**真投屏握手异步化**（Worker 握手 + 代次防关窗竞态 + 鼠标注入后台串行）、**`drain_control` 锁与阻塞恢复**、**`_feed` 有界队列解耦**（丢旧视频帧保配置帧）、**`ControlPage` 拆分**（3,034 → 1,140 行 + `control_dialogs/` / `control_mixins/`）、**CI 加 ruff 静态检查 + 离屏 UI 冒烟**；单测 104/104、真机端到端 44/44、专项探针 7/7
- [x] v1.21.0 债务与稳定性：**`ControlPage.__init__` 拆分 + except 治理审计进 CI**、**同设备 scrcpy 会话互斥（`exec` + `[s]cid` 精确清理，README 明示设备端不支持并发）**、**硬解实跑探测与真投屏硬解/回退**、**`adb pair` 校验与 CLI**、**真投屏 0 帧解码与 GBK 自检崩溃修复**；单测 123/123、真机专项 12/12
- [x] v1.22.0 交付可信度与高频运维补齐：**A**——README 14 页脱敏图解（RFC 5737 虚构数据）、滞后文档/风险台账同步、`adb pair` 正向实测受 113 TV ROM 限制如实记录；**B**——固件备份分区勾选/实时控制台/进度/manifest、清除加速、扫描增强（网卡/超时/并发/历史）、ADB 5037 端口诊断、30 s 心跳与断线自动重连一次；单测 132/132、113 真机端到端 44/44
- [x] v1.23.0 工程健康第二轮：**`RecordPage.__init__`（429 行）与 `DiagnosticsPage.__init__`（281 行）按职责拆分**（渲染 0 像素差）、**13 处散装危险确认收敛到 `danger_confirm` + 操作记录**（E6，设置页可查）、`adb.pull` 显式 serial 与批量推送暂存稳定性修复；`.72` root 真机固件备份 dd 全链路 17/17 闭环
- [x] v1.24.0 scrcpy 升级：**内嵌 server 2.4 → 5.2 灰度升级**（双版本 jar 共存、设备端独立路径、环境变量回退）、`src/scrcpy_protocol.py` 按版本分派握手头/session 元数据/帧标志位、Android 6/11/14 多设备真机灰度验证、`NOTICE` 补齐 scrcpy Apache-2.0 声明；单测 143/143（详见 `docs/20261231_v1.24.0_验收报告.md`）
- [x] v1.25.0 六项 P1 增强：脚本变量/循环重试/「文本不存在」、批量卸载与批量 Shell、应用缓存分项与权限授予/撤销、连接历史别名/收藏、夜间真机回归自动化、CI 自动发布（免 PAT）；单测 161/161（详见 `docs/20261231_v1.25.0_验收报告.md`）
- [x] GitHub Actions CI 自动构建（`9906fbe5` 起 main/tag 推送自动跑单测 + 28 张渲染 + 打包 exe + `--ffmpeg-test`；v1.19.1 起按 commit sha 去重 + 依赖锁版本；v1.20.0 起加 ruff 与离屏 UI 冒烟；v1.21.0 起加 except 审计；v1.25.0 起 `.github/workflows/release.yml` 用内置 `GITHUB_TOKEN` 自动发布 Release 与资产、`.github/workflows/nightly.yml` 每日夜间回归）
- [x] v1.19.1 代码审查修复：**脚本命令注入**（`text` 单引号安全引用 + 控制字符拒绝、`package_running` 包名校验、`run_script` 入口再校验）、**`text_visible` 旧 XML 假阳性**（dump 前删旧文件 + 校验输出）、**配置原子写**（tmp+fsync+`.bak`+`os.replace`，损坏备份 `config.corrupt.json`）、**非 ASCII 安装暂存**（含批量与远端名清洗）、**scrcpy 会话 serial 归属**、**server stdout drain**；CI 按 sha 去重 + 依赖锁版本；发版脚本超时/重试/幂等/`--resume-upload`；录屏真机复验通过，单测 91/91、真机端到端 44/44

## 许可

本项目代码以 [MIT 协议](LICENSE) 发布。

内置的 Android Platform Tools 来自 Google Android SDK Platform-Tools，依 Apache License 2.0 分发。
商标 Google 与 Android 归 Google LLC 所有，本项目与 Google 无隶属关系。

---

## English

**ADB Screen Tool** is a portable, single-file Windows GUI for Android ADB screenshots and device operations.
Type an IP address, connect, and capture screenshots or screen recordings — with app management,
file transfer, device diagnostics, root detection, hardware-type inference, performance monitoring,
remote control, logcat and LAN device discovery built in.

- **No installation required.** No Python, no separate adb, no drivers — adb ships inside the exe.
- **Screenshots** land next to the exe as `yyyyMMddHHmmss.png`; the directory is configurable.
- **Screen recording** with output format, resolution, bit rate, save path, filename template,
  a start/end date-time schedule and an H:M:S countdown that stops automatically;
  files are pulled back (including into non-ASCII folders) and stay playable.
- **Device insight**: 18 fields including root status with evidence, hardware type
  (phone / tablet / TV / set-top box), CPU cores, storage usage, CPU / memory / battery / network charts.
- **App insight**: every package is annotated with its purpose and a safe-to-remove hint;
  click any column header to sort — sorting by the advice column puts removable apps first;
  install failures are diagnosed (signature / provider / downgrade / storage) with an optional
  uninstall-and-retry flow.
- **Remote control** with a circular D-pad, auto-repeat, function keys, a **foreground app card**
  (package / activity, stop, clear data, uninstall, export APK) and **launch presets**.
- **Diagnostics session**: logcat + timestamp bookmarks + screenshots + device JSON, packaged as ZIP.
- **Startup discovery** scans the local subnet and offers a device picker; a settings switch can disable it.
- **LAN discovery**: scan a subnet concurrently, see each device's model and hardware type, connect with one click.
- **Screenshot gallery**: every module is documented with an annotated screenshot in the README.
- **Works with old devices.** No `head`/`tail`/`awk`/`ifconfig` dependency — all parsing happens locally.
- Verified on an **Android 4.4.2 TV box** and an **Android 14 phone**.
- Single binary, **~25 MB** (unused Qt modules and binaries stripped at spec level).

Download the ready-to-run binary from [Releases](https://github.com/st800820/adb-screen-tool/releases).
Build from source with the instructions above.

MIT licensed. Bundled Android Platform Tools are Apache-2.0.
