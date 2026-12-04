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
[![Version](https://img.shields.io/badge/version-v1.5.0-2563EB.svg)](releases)

---

## 这是什么

一个**单文件 exe**，双击即用。**不需要装 Python、不需要装 adb、不需要装任何驱动**——adb 已经内置在 exe 里。

原来的需求只是一个 `.bat` 脚本：填 IP → `adb connect` → `screencap` → 拉图落盘。这个工具把它做成了一个完整的图形界面，并接入了 adb 能做的设备运维能力。

<p align="center">
  <img src="assets/screenshots/01_屏幕截取.png" width="860" alt="屏幕截取">
</p>

<p align="center"><sub>▲ 屏幕截取页：左侧【立即截屏】+ 连拍参数 + 保存目录 + 文件名规则，右侧实时预览与最近截图</sub></p>

## 下载

| 方式 | 说明 |
|---|---|
| [Releases v1.14.2](https://github.com/st800820/adb-screen-tool/releases/tag/v1.14.2) | `ADB_Screen_Tool.exe`（约 55 MB），**推荐**：**修复录像无法打开（封装双 bug：mvhd/stsc）+ 内置 ffmpeg 录制后 faststart 优化（moov 前置，秒开）** |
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
| **连接** | Windows 风格**分段式 IP 输入**（`192` `168` 已预填，可改）、一键连接 5555、**Android 11+ 无线调试配对**（`adb pair`）、读取 USB 设备列表；**启动后扫描当前网段并弹出设备选择框**（只列出开放 5555 端口的主机，**不自动连接**，需手动确认）；**连接成功按钮变绿、失败变浅红**；**连接后顶部显示 IP 与 MAC，点击任一即可复制**；**启动时自动检查新版本**（发现新版本可一键打开下载页，可在设置里关闭） |
| **设备信息** | **固定 18 项**（设备类型置首）：设备类型/**型号 / 名称（合并）**/制造商/Android 版本/SDK/安全补丁/构建指纹/序列号/处理器/**芯片参数（厂商 + 型号 + 核心数 + 架构 + 最高主频）**/屏幕分辨率/内存/存储/电池/网络/**运行时间（已开机 x 天 hh:mm:ss）**/**系统负载（1/5/15 分钟并注明含义）**/**Root 状态（只留结论，判定依据在悬浮提示里）**；卡片行高随内容自适应；**只导出本页设备信息**（TXT / JSON） |
| **屏幕截取** | **进入页面自动显示设备当前画面（实时预览，不落盘）**、一键截屏、右侧大预览 + 最近截图三列表格（路径 / 名称 / 大小，双击任意行打开）、连续连拍、保存目录可改、文件名 `yyyyMMddHHmmss.png`（秒级）、PNG/JPG（选 JPG 时真正转码）、复制到剪贴板、显示本次截屏耗时 |
| **屏幕录制** | 设备端 `screenrecord` 录制：格式、分辨率、码率、路径、命名、**定时起止**、时长倒计时自动停止；**设备能力自适应**与**多段无损合并**；**产出文件三列（名称/大小/地址），双击直接打开**；**录制质量诊断**（解析 MP4 帧时间轴，给出平均帧率与最长无新画面间隔，判定是否掉帧并给建议）；**录制预览默认关闭**；**录制后自动把可变帧率规整为恒定帧率（只改时间表、不重编码）**，改善 Windows 播放器/PotPlayer 卡顿；**不采集音频**（screenrecord 不支持，Android 10 及以下系统层面无法抓内部音频） |
| **应用管理** | **安装方式合并为一个入口**（选择 APK → 直接安装，失败自动回退「推送到 /data/local/tmp 再安装」）、批量安装（选目录）、**安装失败自动诊断与卸载重试**；已安装列表含**应用名称**（解析安装包内界面名称，中文名如「轮播」）与**运行状态**（前台/后台/未运行）、**用途分析**与**卸载建议**（红/黄/绿）、点击排序；**刷新按钮与标题同行**；启动/强停/提取 APK/卸载 |
| **远程控制** | 左列：**圆形遥控盘**（四向 + OK，长按连发）+ **16 个常用功能键**（返回/主页/菜单/最近任务/音量±/静音/电源/播放暂停/快退/快进/信息/频道±/上一个/下一个），下方为**文件传输**（设备目录浏览、推送/拉取）；右列为三块：**我的应用**（前台应用与 Activity、结束/清数据/卸载/导出 APK，第三方应用列表双击即开）、**遥控器改为按键网格（6 行）**：方向键第一行、两列功能键合并为通用符号按钮（图标在文字右侧），频道±与上下键合并；清理后台/缓存、唤醒/息屏等维护动作全部平铺显示、**应用启动预设**（从已安装应用中选择、勾选后**每次连接自动拉起**）、**按键宏**（录制遥控器上的按键序列含间隔，命名保存后按原节奏回放） |
| **诊断采集** | **左列上下**：采集操作区（一键快照 / 时间书签 / 截屏归档 / 导出报告 / 打包 ZIP）与**实时日志 / 终端**双标签；**右列**：会话信息（设备/目录/时长/书签）、**应用调试信息**（选应用一次抓齐包信息摘要、内存、进程、该应用日志与崩溃记录）、历史会话（打开/删除）；不内置抓包，保持单文件零依赖 |
| **性能监控** | CPU / 内存 / 电池 / 网络速率实时曲线，存储总量与占用，自绘 Sparkline，采样间隔可调，CSV 导出 |
| **局域网扫描** | 分段式网段前缀、并发探测 5555 端口，结果含型号/硬件类型/Android 版本，一键连接；按钮底色随在线状态变化 |
| **设置** | 基本设置（**默认保存目录留空即软件所在目录，手动更改后会记住**）、启动扫描开关、adb 环境自举（可选加入用户 PATH）、开发者工具（端口转发、重启、Root，二次确认） |
| **关于** | 独立一栏（导航最底部）：品牌图标、作者与邮箱、开源仓库、MIT 协议、版本号、使用说明、免责声明与默认保存位置说明 |

---

## 界面图解

> 以下截图全部取自 **v1.7.0 正式发布版**（真实设备数据渲染），非设计稿。

<table>
<tr>
  <td align="center" width="50%"><img src="assets/screenshots/01_设备信息.png" width="480" alt="设备信息"></td>
  <td align="center" width="50%"><img src="assets/screenshots/02_屏幕截取.png" width="480" alt="屏幕截取"></td>
</tr>
<tr>
  <td align="center"><b>设备信息</b><br><sub>19 项指标：运行时间写成「已开机 3 天 04:44」、负载标注 1/5/15 分钟含义；只导出本页信息</sub></td>
  <td align="center"><b>屏幕截取</b><br><sub>大预览 + 最近截图三列表格（路径/名称/大小），双击任意行打开；显示本次耗时</sub></td>
</tr>
<tr>
  <td align="center" width="50%"><img src="assets/screenshots/03_屏幕录制.png" width="480" alt="屏幕录制"></td>
  <td align="center" width="50%"><img src="assets/screenshots/04_应用管理.png" width="480" alt="应用管理"></td>
</tr>
<tr>
  <td align="center"><b>屏幕录制</b><br><sub>右侧录制预览（录制时刷新，慢设备自动降频），状态/产出文件在预览下方</sub></td>
  <td align="center"><b>应用管理</b><br><sub>应用名称（解析安装包）、运行状态、用途分析与卸载建议；刷新入口与标题同行</sub></td>
</tr>
<tr>
  <td align="center" width="50%"><img src="assets/screenshots/05_远程控制.png" width="480" alt="远程控制"></td>
  <td align="center" width="50%"><img src="assets/screenshots/06_诊断采集.png" width="480" alt="诊断采集"></td>
</tr>
<tr>
  <td align="center"><b>远程控制</b><br><sub>遥控器（16 键）+ 文件传输；我的应用、快捷操作、启动预设（随连接自启）、按键宏录制回放</sub></td>
  <td align="center"><b>诊断采集</b><br><sub>实时日志 + 终端；应用调试信息一键抓齐；历史会话可打开/删除</sub></td>
</tr>
<tr>
  <td align="center" width="50%"><img src="assets/screenshots/07_性能监控.png" width="480" alt="性能监控"></td>
  <td align="center" width="50%"><img src="assets/screenshots/08_局域网扫描.png" width="480" alt="局域网扫描"></td>
</tr>
<tr>
  <td align="center"><b>性能监控</b><br><sub>CPU / 内存 / 电池 / 网络 / 存储五项实时曲线，可导出 CSV</sub></td>
  <td align="center"><b>局域网扫描</b><br><sub>并发探测 5555 端口，结果含型号与硬件类型，一键连接</sub></td>
</tr>
<tr>
  <td align="center" width="50%"><img src="assets/screenshots/09_设置.png" width="480" alt="设置"></td>
  <td align="center" width="50%"><img src="assets/screenshots/10_关于.png" width="480" alt="关于"></td>
</tr>
<tr>
  <td align="center"><b>设置</b><br><sub>默认保存目录（留空=软件目录，改后记住）、启动扫描、adb 环境、开发者工具</sub></td>
  <td align="center"><b>关于</b><br><sub>独立一栏：版本、作者、开源仓库、使用说明、免责声明</sub></td>
</tr>
</table>

## 快速上手

1. 双击 `ADB_Screen_Tool.exe`
2. 顶部输入框已预填 `192` `.` `168`，补齐后两段（端口默认 `5555`），点【连接】——**成功时连接按钮变绿**
3. 左侧选【屏幕截取】→ 点【立即截屏】
4. 截图默认存到 **exe 所在目录**，文件名如 `20261201201346.png`；点【浏览…】可改目录
5. 需要录像就进【屏幕录制】：选格式与时长（时:分:秒）→【开始录制】，倒计时结束自动停止并拉回本地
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
调用设备自带的 `screenrecord`。停止时**不直接杀进程**，而是向设备端 screenrecord 发送中断信号，让它正常收尾并写出完整索引——否则 MP4 会缺少 `moov` 索引而无法播放。WebM 输出依赖设备支持，不支持时自动回退为 MP4。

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

# 离屏渲染 11 张界面截图到 output/ui
.venv/Scripts/python.exe src/adbtool.py --render output/ui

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
├─ src/adbtool.py          主源码（单文件 PySide6，约 7500 行）
├─ src/mp4merge.py         MP4 无损合并器（纯 Python remux，不依赖 ffmpeg）
├─ src/applabel.py         应用名称解析（纯 Python 解析 APK 的 AXML + resources.arsc）
├─ assets/
│  ├─ app.ico              应用图标（多尺寸，≥128px 内嵌作者署名）
│  ├─ app-logo.png         256px 品牌标识（标题栏 / 侧栏 / 关于页）
│  ├─ app-logo-full.png    256px 标识 + 「涛声依旧」署名
│  ├─ app-wordmark.png     横向组合标
│  ├─ make_icon.py         图标生成脚本（需 Pillow）
│  └─ screenshots/         界面截图（10 张）
├─ docs/                   需求梳理 / adb 能力清单 / UI 设计说明
│  └─ development/          DECISIONS.md（技术决策）/ RISKS.md（风险台账）
├─ tools/publish_release.py 发版脚本（Git Data API，绕开 git 传输层被代理阻断）
├─ tools/render_shots.py    用真机数据渲染界面截图（README 配图）
├─ temp/platform-tools/    打包用的 adb 源文件（Apache-2.0，见 .gitignore 说明）
├─ output/                 打包产物 + 界面截图（ui/）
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
