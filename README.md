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
[![Version](https://img.shields.io/badge/version-v1.2.0-2563EB.svg)](releases)

---

## 这是什么

一个**单文件 exe**，双击即用。**不需要装 Python、不需要装 adb、不需要装任何驱动**——adb 已经内置在 exe 里。

原来的需求只是一个 `.bat` 脚本：填 IP → `adb connect` → `screencap` → 拉图落盘。这个工具把它做成了一个完整的图形界面，并接入了 adb 能做的设备运维能力。

<p align="center">
  <img src="assets/screenshots/01-screen-capture.png" width="820" alt="屏幕截取">
</p>

## 下载

| 方式 | 说明 |
|---|---|
| [Releases v1.2.0](https://github.com/st800820/adb-screen-tool/releases/tag/v1.2.0) | `ADB_Screen_Tool.exe`（约 27 MB），**推荐** |
| [Releases v1.1.0](https://github.com/st800820/adb-screen-tool/releases/tag/v1.1.0) | 新增屏幕录制与交互优化 |
| [Releases v1.0.0](https://github.com/st800820/adb-screen-tool/releases/tag/v1.0.0) | 首个公开版本（约 39 MB） |
| 源码自行打包 | 见下方[从源码构建](#从源码构建) |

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
| **连接** | Windows 风格**分段式 IP 输入**（`192` `168` 已预填，可改）、一键连接 5555、**Android 11+ 无线调试配对**（`adb pair`）、读取 USB 设备列表；**连接成功按钮变绿、失败变浅红**，断开按钮浅红警示 |
| **屏幕截取** | 一键截屏、实时预览、连续连拍、保存目录可改、文件名 `yyyyMMddHHmmss.png`（精确到秒）、PNG/JPG 切换、复制到剪贴板、打开所在目录 |
| **屏幕录制** | 设备端 `screenrecord` 录制：**输出格式**（MP4 / WebM）、**分辨率**、**码率**、**保存路径**、**文件名格式**、**定时启动**（立即 / 延迟 N 秒 / 每日 HH:MM）、**录制时长倒计时结束自动停止**；停止时向设备端进程发中断信号，保证 MP4 索引完整可直接播放；文件自动拉回本地 |
| **应用管理** | APK 安装、批量安装、**指定目录推送后安装**、已安装列表（区分应用/系统包）、**包名用途分析**与**是否可安全卸载的建议**（红=不可卸载 / 黄=谨慎 / 绿=通常可安全）、启动/强停/提取 APK/卸载 |
| **文件传输** | 本地↔设备双向推送拉取、设备端目录浏览 |
| **设备信息** | **固定 18 项**（设备类型置首）：设备类型/型号/名称/制造商/Android 版本/SDK/安全补丁/构建指纹/序列号/处理器/**CPU 核心数**/屏幕分辨率/内存/存储/电池/网络/运行时长/**Root 状态**（已 root / 疑似 root / 未 root + 判定依据）、一键导出诊断报告 |
| **性能监控** | CPU / 内存 / 电池 / 网络速率实时曲线，**存储总量与占用情况**（总量/已用/可用/占用率），自绘 Sparkline，采样间隔可调，CSV 导出 |
| **远程控制** | 按键映射、文本输入、点击 / 长按 / 滑动、息屏唤醒 |
| **日志与终端** | logcat 实时抓取（可过滤、可导出）、自定义 shell 命令执行 |
| **局域网扫描** | 独立模块：**分段式网段前缀输入**、并发探测网段 5555 端口，结果表格化（IP / 型号 / **硬件类型** / Android 版本 / 状态 / 操作），**一键连接**并自动切到该设备；按钮底色随在线状态变**绿/浅红** |
| **设置与关于** | 基本设置、**adb 环境自举**（内置 adb 自动就位，可选一键加入用户 PATH）、**关于**：品牌图标、作者、邮箱、版本号、使用说明、开源说明与免责声明 |

<p align="center">
  <img src="assets/screenshots/02-screen-record.png" width="400" alt="屏幕录制">
  <img src="assets/screenshots/03-app-manager.png" width="400" alt="应用管理">
</p>

<p align="center">
  <img src="assets/screenshots/05-device-info.png" width="400" alt="设备信息">
  <img src="assets/screenshots/09-lan-scan.png" width="400" alt="局域网扫描">
</p>

<p align="center">
  <img src="assets/screenshots/06-performance.png" width="400" alt="性能监控">
  <img src="assets/screenshots/10-settings.png" width="400" alt="设置与关于">
</p>

## 快速上手

1. 双击 `ADB_Screen_Tool.exe`
2. 顶部输入框已预填 `192` `.` `168`，补齐后两段（端口默认 `5555`），点【连接】——**成功时连接按钮变绿**
3. 左侧选【屏幕截取】→ 点【立即截屏】
4. 截图默认存到 **exe 所在目录**，文件名如 `20261201201346.png`；点【浏览…】可改目录
5. 需要录像就进【屏幕录制】：选格式与时长 →【开始录制】，倒计时结束自动停止并拉回本地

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
调用设备自带的 `screenrecord`。停止时**不直接杀进程**，而是向设备端 screenrecord 发送中断信号，让它正常收尾并写出完整索引——否则 MP4 会缺少 `moov` 索引而无法播放。旧版 Android 单段上限 180 秒，超过时自动分段续录并按 `_part01`、`_part02` 命名。WebM 输出依赖设备支持，不支持时自动回退为 MP4。

**Q：exe 只有 27MB，为什么比完整 platform-tools 还小？**
打包时排除了未使用的 Qt 模块（QtQuick / 3D / 多媒体 / Charts 等），并在 **spec 文件层**剔除了用不到的二进制：软件 OpenGL 兜底库（7.3MB）、Qt 网络栈与 OpenSSL（3.9MB）、重复的 VC 运行库、冷门图片格式等。整体从约 70MB 压到 27MB。adb 本体只占 3MB。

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
已在 **Android 4.4.2 机顶盒** 与 **Android 14 手机** 上双机验证通过。工具对老设备的命令集做了兼容处理（不依赖 `head`/`tail`/`awk`/`ifconfig` 等外部命令，解析全部在本地完成）。

**Q：有没有命令行自检？**
有。`ADB_Screen_Tool.exe --check [ip[:port] | 序列号]` 会自检 adb 定位、连接与截屏链路，写出报告并返回退出码，便于批量验证。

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

`build.py` 会自动生成 `.spec` 文件并调用 PyInstaller 完成打包，产物在 `dist/ADB_Screen_Tool.exe`。

> **为什么用 spec 而不是命令行参数？**
> PyInstaller 只支持 `--exclude-module`（Python 模块级），要剔除**二进制**（`opengl32sw.dll`、`Qt6Network.dll`、OpenSSL 等）必须写 spec，
> 在 `Analysis` 之后过滤 `a.binaries`。这也是体积从 39MB 降到 27MB 的关键。

### 开发命令

```bash
# 启动 GUI
.venv/Scripts/python.exe src/adbtool.py

# 离屏渲染 10 张界面截图到 output/ui
.venv/Scripts/python.exe src/adbtool.py --render output/ui

# 真机自检
.venv/Scripts/python.exe src/adbtool.py --check 192.168.1.100 5555

# 重新生成品牌图标（需 Pillow）
.venv/Scripts/python.exe assets/make_icon.py
```

## 项目结构

```
adb-screen-tool/
├─ src/adbtool.py          主源码（单文件 PySide6，约 4400 行）
├─ assets/
│  ├─ app.ico              应用图标（多尺寸，≥128px 内嵌作者署名）
│  ├─ app-logo.png         256px 品牌标识（标题栏 / 侧栏 / 关于页）
│  ├─ app-logo-full.png    256px 标识 + 「涛声依旧」署名
│  ├─ app-wordmark.png     横向组合标
│  ├─ make_icon.py         图标生成脚本（需 Pillow）
│  └─ screenshots/         界面截图（10 张）
├─ docs/                   需求梳理 / adb 能力清单 / UI 设计说明
├─ temp/platform-tools/    打包用的 adb 源文件（Apache-2.0，见 .gitignore 说明）
├─ dist/                   打包产物
└─ build.py                打包脚本
```

## 路线图

- [x] v1.0 核心：连接 / 截屏 / 应用 / 文件 / 信息 / 性能 / 控制 / 日志
- [x] v1.1 增强：Root 检测、硬件类型推断、存储占用指标、局域网扫描独立模块、品牌图标与关于页、**体积 39MB → 27MB**
- [x] v1.2 增强：**屏幕录制模块**（格式/路径/命名/定时/时长倒计时）、**应用用途分析与卸载建议**、**设备信息扩至 18 项**、标题栏单行化、连接状态色反馈、网段前缀分段输入、**品牌 Logo 重制**
- [ ] 应用权限授予与停用
- [ ] 设备文件浏览器（删除 / 重命名）
- [ ] GitHub Actions 自动打包与发版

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
  scheduled start and a countdown that stops automatically; files are pulled back and stay playable.
- **Device insight**: 18 fields including root status with evidence, hardware type
  (phone / tablet / TV / set-top box), CPU cores, storage usage, CPU / memory / battery / network charts.
- **App insight**: every package is annotated with its purpose and a safe-to-remove hint.
- **LAN discovery**: scan a subnet concurrently, see each device's model and hardware type, connect with one click.
- **Works with old devices.** No `head`/`tail`/`awk`/`ifconfig` dependency — all parsing happens locally.
- Verified on an **Android 4.4.2 TV box** and an **Android 14 phone**.
- Single binary, **~27 MB** (unused Qt modules and binaries stripped at spec level).

Download the ready-to-run binary from [Releases](https://github.com/st800820/adb-screen-tool/releases).
Build from source with the instructions above.

MIT licensed. Bundled Android Platform Tools are Apache-2.0.
