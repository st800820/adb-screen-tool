# DECISIONS —— 技术决策记录

> 项目：ADB Screen Tool　维护：随方案变更追加，不删旧条目

---

## D-001　GUI 框架选型：PySide6（Qt6）

**日期**：2026-12-01　**状态**：已采纳

**背景**：需要单文件、免安装、开源的 Windows 桌面 GUI，同时要有现代观感。

**评估**：

| 方案 | 体积 | 运行依赖 | 许可 | 本机可行性 | 结论 |
|---|---|---|---|---|---|
| PySide6 + PyInstaller | ~70MB | 无 | LGPL | ✅ | **选定** |
| PyQt5 | ~50MB | 无 | GPL+商用 | ✅ | 次选 |
| tkinter | ~15MB | 需 Tcl/Tk | PSF | ❌ 本机 Python 无 tkinter | 排除 |
| Electron | ~120MB | 需 Node | MIT | ⚠️ 体积过大 | 排除 |
| C# WinForms | ~200KB | .NET4.8 | MIT | ❌ csc 编译被安全策略阻断 | 排除 |
| Go + Wails | ~15MB | 需 Go | MIT | ❌ 未安装 Go | 排除 |

**决策**：PySide6 + PyInstaller。理由：真·单文件免安装；QSS 可深度定制观感；LGPL 便于开源分发；
跨平台可移植；图表用 QPainter 自绘，不引入额外依赖。

## D-002　截图落盘方式：设备端 screencap + adb pull

**日期**：2026-12-01　**状态**：已采纳

**理由**：`adb shell screencap -p <远程路径>` + `adb pull` 是二进制安全的方式，
避免 `exec-out` 管道在部分 Windows 环境下出现的换行符污染（0x0A → 0x0D 0x0A）。
失败时回退到 `exec-out` 直写（校验 PNG 魔数 `89 50 4E 47`）。
沿用原 `screenshot.bat` 的"拉取后删除设备端临时文件"逻辑，异常路径也清理。

## D-003　命名规则：`yyyyMMddHHmmss.png`（无分隔符）

**日期**：2026-12-01　**状态**：已采纳（待用户最终确认）

**理由**：用户明确指定示例 `20261201201346.png`。与原脚本的 `screen_20261201_201346.png` 不同，
以用户新规则为准。原脚本已过时，README 中标注取代关系。

模板引擎支持 `yyyy yy MM dd HH mm ss` 占位符，其余字符原样输出，便于自定义前缀。

## D-004　截图保存目录默认 = 程序所在目录

**日期**：2026-12-01　**状态**：已采纳

**理由**：用户要求"默认保存图片到软件所在目录，可以更改"。
配置写入程序同级 `config.json`；若该目录不可写（如放在 Program Files），自动回退到
`%APPDATA%\ADBScreenTool\config.json`，并记录实际路径。

## D-005　推送安装采用双通道 + 自动回退

**日期**：2026-12-01　**状态**：已采纳

**理由**：用户要求"指定目录后推送安装"。但 Android 10+ 多数机型禁止从 `/sdcard` 直接 `pm install`。
因此流程为：`push` 到指定目录 → `pm install <远程路径>`；若失败自动回退 `adb install`，
并在日志中说明回退原因，避免用户误判为工具故障。

## D-006　adb 随包分发方式：exe 同级 `platform-tools/` 目录

**日期**：2026-12-01　**状态**：待用户确认（备选：打包进 exe）

**理由**：
- 同级目录：exe 保持小体积，adb 可独立升级，便于开源仓库分发与用户替换；
- 打包进 exe：真正"单文件"，但 exe 增大约 8MB，且用户无法单独升级 adb。

**探测优先级**：config.json 指定 → 同级 `platform-tools/adb.exe` → 同级 `adb.exe` → 系统 PATH。

## D-007　不引入第三方图表库

**日期**：2026-12-01　**状态**：已采纳

**理由**：性能曲线用 QPainter 自绘（`Sparkline` 类），保证打包体积可控、样式与整体 UI 统一，
避免 pyqtgraph/matplotlib 带来的数十 MB 依赖。

## D-008　开发环境：项目内 venv + E 盘缓存

**日期**：2026-12-01　**状态**：已采纳

**理由**：遵循"产物/依赖/临时文件优先写 E 盘"约定。venv 位于项目 `.venv/`；
`TMPDIR`、`PIP_CACHE_DIR` 指向 `E:\workboddy工作空间\.cache\`；PyInstaller 的
`--workpath/--distpath` 指向项目 `temp/` 与 `output/`。

**补充记录**：PyPI 官方源在国内下载极慢（实测 <20KB/s），已改用阿里云镜像
`https://mirrors.aliyun.com/pypi/simple/`（实测 402KB/s）。

## D-009　网络操作一律在后台线程执行

**日期**：2026-12-01　**状态**：已采纳

**理由**：所有 adb 调用（连接、截屏、安装、扫描、采样）均通过 `QThreadPool` + `Worker(QRunnable)`
后台执行，结果经 Qt 信号回到主线程刷新 UI，避免界面卡死。
`logcat` 为长连接流，采用独立线程逐行读取。

---

## 以下为 2026-12-02 用户确认后的补充决策

## D-010　UI 方案确认：保持左侧深色导航 + 右侧内容区

**日期**：2026-12-02　**状态**：用户确认

**理由**：功能入口一目了然，新增模块不影响主操作区；截屏页左侧操作、右侧预览的分工清晰。
用户明确选择"保持侧栏导航"，未要求改为顶部标签页或精简单页。配色维持蓝白 + 深色侧栏。

## D-011　文件命名确认：固定 `yyyyMMddHHmmss.png`

**日期**：2026-12-02　**状态**：用户确认

**理由**：用户选择"固定 yyyyMMddHHmmss.png"，且明确保留界面上的命名输入框以便临时改动，
默认模板即该格式。冲突时自动追加 `_1`、`_2` 序号，不覆盖旧文件。

## D-012　adb 分发方式确认：打包进 exe（用户从推荐项改选此项）

**日期**：2026-12-02　**状态**：用户确认（**覆盖 D-006**）

**实现要点（关键技术坑）**：PyInstaller `--onefile` 运行时把内置文件解压到临时目录
`sys._MEIPASS`，程序退出即删除。而 `adb.exe` 会派生一个**常驻的 adb server 后台进程**，
若其可执行文件随临时目录被删除，server 将失效。

因此 `AdbClient._materialize_bundled()` 在首次运行时把内置的 platform-tools 复制到
**持久目录 `%LOCALAPPDATA%\ADBScreenTool\platform-tools\`**（按文件大小判断是否需要覆盖），
后续从该持久路径调用 adb。效果：真正单文件分发 + adb server 长期可用。

## D-013　截图取流方式调整：`exec-out` 优先，`screencap + pull` 兜底

**日期**：2026-12-02　**状态**：已采纳（覆盖 D-002 的优先级顺序）

**理由**：
1. `adb exec-out screencap -p` 直接把 PNG 字节流输出到 stdout，由 Python 写文件——
   免去设备端临时文件、免去清理、免去 adb 处理本地路径；
2. 实测输出字节头为 `89 50 4E 47`（PNG 魔数），二进制安全；
3. 少数老设备不支持 `exec-out` 时自动回退到「设备端落盘 + `adb pull` + 删除临时文件」
   （沿用原 bat 逻辑），两条路径均已在 Android 14 与 Android 4.4 真机验证通过。

## D-014　局域网扫描并发化

**日期**：2026-12-02　**状态**：已采纳

**理由**：串行扫描 254 个端口耗时 5–20 秒。改用 `ThreadPoolExecutor(max_workers=64)`
并发探测，超时 0.4s，整体耗时降至 2–4 秒，且不影响 UI（仍在后台线程）。

## D-015　无线调试配对（adb pair）纳入 v1.0

**日期**：2026-12-02　**状态**：用户确认纳入

**理由**：用户勾选。连接条新增「配对」按钮 → 弹出对话框填写"配对地址(ip:port)"与
6 位配对码 → 执行 `adb pair <addr> <code>`。注意配对端口与后续连接端口是两个不同端口，
对话框内已明确提示，避免用户误操作。

## D-016　命令行自检模式 `--check`

**日期**：2026-12-02　**状态**：已采纳

**理由**：打包后无法人工点界面验证，故提供 `--check [ip | 序列号]` 自检入口，
输出 adb 路径、版本、连接结果与截图 PNG 校验结果，退出码 0/1。
用于验证「单文件 exe + 内置 adb」在任意目录下的可用性。

---

## 以下为 2026-12-02 用户新增 7 项需求后的补充决策（v1.1）

## D-017　Root 检测结论：三态输出 + 强制附带依据

**日期**：2026-12-02　**状态**：已采纳

**理由**：用户要求"增加是否已 root 检测结论"。二态（是/否）容易误判，故定为三态：
`已 root` / `疑似 root` / `未 root`，且**每条结论必须附判定依据**，依据来自四路交叉验证：

| 证据源 | 采集方式 | 备注 |
|---|---|---|
| su 二进制 | 13 个常见路径逐个 `ls` | 设备端可能没有 `which`，故逐路径探测 |
| root 管理器包 | `pm list packages <pkg>` | Magisk / SuperSU / 各类 su 管理器 |
| 系统属性 | `ro.build.tags` / `ro.debuggable` / `ro.build.type` | test-keys、userdebug、eng |
| 实际权限 | `id` 的 uid | uid=0 是最强证据 |

**取巧点**：检测失败（如 `pm list features` 因设备掉线无输出）时**不能反推"设备无该特性"**，
否则会把"连不上"误判成"没 telephony"。因此特征缺失一律走保守回退（返回"未知"或按弱信号推断）。

## D-018　硬件类型推断：多信号优先级 + 保守回退

**日期**：2026-12-02　**状态**：已采纳

**理由**：用户要求"根据配置推荐硬件类型，比如手机、平板、电视、机顶盒"。判定按信号强度排序：

1. `ro.build.characteristics` 含 `television` → 电视
2. 芯片平台命中 TV Box 常见 SoC 清单（amlogic / meson / hi3798 / mstar / allwinner…）→ 机顶盒
3. `ro.product.category` 官方类别（tablet / television…）
4. 型号/品牌字样命中盒子特征词（mibox / h96 / tx3 / iptv…）
5. 具备 telephony 能力 → 手机
6. 触摸屏 + 大屏（≥600dp 等效）→ 平板
7. 以上都不成立 → **未知（不下结论）**

**关键约束**：第 2 条优先于 characteristics 里的 "tablet"，因为盒子厂商常误填 tablet；
反之芯片平台判定优先于 telephony 特征，因为部分盒子带 4G 模块。

## D-019　存储口径：统一取 `/data` 分区，兼容多种 df 列序

**日期**：2026-12-02　**状态**：已采纳

**理由**：Android 6+ 的 `df` 输出列为 `Filesystem 1K-blocks Used Available Use% Mounted on`，
老版本为 `Filesystem 1K-blocks Used Available Capacity Mounted on`，
列数与列名都不同。解析策略：**用"从右往左取最后 3 个数字"定位总量/已用/可用**，
不依赖列名、不依赖 `-h`（部分设备不支持）。口径统一为 **/data 分区**（用户数据分区）。

## D-020　局域网扫描升级为独立导航模块

**日期**：2026-12-02　**状态**：已采纳

**理由**：用户要求"局域网扫描在左侧导航栏设为单独模块，扫描结果增加后续使用入口"。
实现：新增第 8 页 `ScanPage`（第 9 页为设置与关于），结果表格列为
`IP / 型号 / 硬件类型 / Android 版本 / 状态 / 操作`；每行【连接】按钮执行 `adb connect`，
成功后**自动回填顶部连接条并把当前设备切到该机**，后续截屏/应用/性能等模块立即可用。

**实现要点**：扫描线程里探测每台设备的型号与硬件类型时，用新增的
`AdbClient.shell_on(serial, cmd)`，**不改 `self.serial`**，避免并发探测污染当前设备上下文。

## D-021　adb 环境自举：内置物化 + 可选写入用户级 PATH

**日期**：2026-12-02　**状态**：已采纳

**理由**：用户要求"集成 adb，即使电脑之前没有 adb 也可使用，并考虑是否需要自动加入环境变量，
保证拷到任何电脑都能用"。三层保障：

1. **内置 adb 物化**（D-012 已定）：首次运行复制到 `%LOCALAPPDATA%\ADBScreenTool\platform-tools\`，
   不依赖目标机装过 adb，也不要求 exe 目录可写；
2. **探测优先级**：config.json 指定 → exe 同级 `platform-tools/adb.exe` → exe 同级 `adb.exe`
   → 内置物化目录 → 系统 PATH；
3. **PATH 写入**：**不静默修改**。设置页提供【加入用户 PATH】按钮，用户点击后才写
   `HKCU\Environment\PATH`（**仅用户级，不需管理员，不污染系统变量，仅追加不删除**），
   并用 `SendMessageTimeoutW(HWND_BROADCAST, WM_SETTINGCHANGE)` 通知资源管理器刷新。

**理由（为何不自动改）**：静默修改用户环境变量属于"用户没要求的系统级副作用"，
且多版本共存时容易与既有 adb 冲突。改为显式按钮 + 文案说明，把决定权交还用户。

## D-022　打包瘦身：从 39MB 压到 27MB —— 改用 spec 文件过滤二进制

**日期**：2026-12-02　**状态**：已采纳

**理由**：用户要求"审查代码，分析最优策略，尽量减少软件包体积"。

**关键约束**：PyInstaller 命令行只有 `--exclude-module`（Python 模块级），
**没有 `--exclude-binary`**。要剔除二进制必须写 `.spec`，在 `Analysis` 之后过滤 `a.binaries`。

**剔除清单与实测收益**：

| 剔除项 | 收益 | 依据 |
|---|---|---|
| `opengl32sw.dll` | **7.31MB** | PE 导入表核对：`Qt6Gui.dll` 只硬导入 d3d11/d3d12，opengl32sw 是运行期动态加载的软件 OpenGL 兜底；本工具用 QPainter 绘制，不建 OpenGL 上下文 |
| `Qt6Network.dll` + `QtNetwork.pyd` | 1.06MB | `Qt6Core/Gui/Widgets` 均不硬导入它；本工具不走 Qt 网络 |
| `libcrypto-3-x64.dll` + `libssl-3-x64.dll` + `plugins/tls/*` | 2.74MB | 仅服务 TLS 插件，随网络栈一并剔除 |
| `plugins/networkinformation/*` | 0.03MB | 依赖 Qt6Network |
| `plugins/platforms/qdirect2d.dll` | 0.42MB | Windows 平台插件已足够 |
| 冷门图片格式（tiff/ga/wbmp/icns/gif） | 0.26MB | 只处理 PNG/JPG/WEBP/ICO/SVG |
| `shiboken6/MSVCP140.dll` | 0.17MB | PySide6 已自带一份 |
| `plugins/generic/qtuiotouchplugin.dll` | 0.05MB | 本工具不做触摸注入 |
| 额外排除 7 个未用 Qt 模块 | — | QtNetwork / QtOpenGL / QtPrintSupport / QtSvgWidgets / QtXml / QtConcurrent 等 |

合计约 **12MB**，成品 39.07MB → **27.0MB（-31%）**。

**验证**：`--check` 空目录便携性自检通过（退出码 0）+ GUI 启动存活测试通过。

**未采用**：UPX 压缩（可再省 ~30%，但触发杀软误报率高，发布分发场景风险大于收益）。

## D-023　品牌图标与关于页：大尺寸内嵌作者署名

**日期**：2026-12-02　**状态**：已采纳

**理由**：用户要求"设计专用图标，标示作者信息：涛声依旧，联系邮箱 st800820@gmail.com，
在适当位置加上简要使用说明、开源说明和免责声明，体现版本，以后迭代要加上版本号"。

- 图标主视觉 = **屏幕 + 涛声波纹**（呼应品牌名），由 `assets/make_icon.py` 用 Pillow 程序化生成，
  大尺寸（≥128px）内嵌"涛声依旧"署名，小尺寸只保留图形以保证 16px 可辨识；
- 版本号统一走常量 `APP_VERSION = "1.1.0"`，标题栏、侧栏页脚、关于页三处同源，后续迭代只改一处；
- 关于页集中承载：作者、邮箱、仓库地址、MIT 协议、版本号、使用步骤、免责声明、目录说明。


## D-024　屏幕录制模块：设备端 screenrecord + SIGINT 停止

**日期**：2026-12-02　**状态**：已采纳

**理由**：用户要求新增「屏幕录制」页，支持输出格式、保存路径、文件名格式、定时录制、
录制时长倒计时结束自动停止。Android 自 4.4 起提供 `screenrecord`，是唯一无需装第三方的方案。

- **停止机制用 SIGINT，不用 kill**：直接杀本地 adb 进程会让设备端 MP4 缺少 `moov` 索引而无法播放。
  实现为 `AdbClient.stop_screenrecord()`：解析设备端 `ps`/`pidof` 取 PID，再 `kill -INT`，
  让 screenrecord 正常收尾。实测 4.4 与 Android 14 产出文件均 `ftyp`+`moov`+`mdat` 齐全。
- **分段录制兜底**：旧系统 `screenrecord` 单段硬上限 180 秒（4.4 的 help 写明
  "Default / maximum is 180"，Android 14 支持 `--time-limit 0` 不限时）。
  程序先探测能力（解析 `screenrecord --help` 文本），超时长时自动按 180 秒分段续录，
  产出 `_part01`、`_part02` 命名的多个文件，UI 明确提示。
- **格式回退**：设备不支持 `--output-format` 时选 WebM 自动回退 MP4 并提示，不静默失败。
- **定时启动**三选一：立即 / 延迟 N 秒 / 每日 HH:MM（软件需保持运行）。

## D-025　应用「用途分析 + 卸载建议」：规则库三档判定

**日期**：2026-12-02　**状态**：已采纳

**理由**：用户要求在已安装应用的「类型」后增加包名用途分析与是否可安全卸载的建议，
方便按用途决定能否卸载。

- 规则库 `APP_FORBID` / `APP_VENDOR` / `APP_KNOWN` 分层匹配，输出三档：
  **forbid（不可卸载，红）/ caution（谨慎卸载，黄）/ safe（通常可安全卸载，绿）**；
- 关键词刻意收窄（如用 `providers.` 而非 `provider`、`inputmethod` 而非 `ime`），
  避免 "timezone" 命中 "ime" 这类误伤；
- 证据不足不臆断：命中不了且是系统包 → 「系统预装应用（用途未标注）」+ 谨慎卸载；
- 界面明示「仅供参考，实际以设备厂商策略为准」；
- 判定纯本地完成，**不增加任何 adb 调用**。

## D-026　资源随包分发：PyInstaller datas + `asset_path()` 统一寻址

**日期**：2026-12-02　**状态**：已采纳（修复缺陷）

**理由**：v1.1 的品牌图标只存在于项目 `assets/` 目录，`build.py` 的 `datas=[]` 没把它打进 exe，
导致**打包后的软件标题栏与关于页都是空白图标**——v1.1 发布版存在此缺陷。

- `build.py` 改为 `datas=[(str(LOGO), "assets")]`，spec 里同时注入 `LOGO` 路径常量；
- 新增 `asset_path(name)`：依次查找 `sys._MEIPASS/assets` → `exe 同级 assets` → 源码工程 assets，
  打包版与源码版共用一套寻址逻辑；
- 标题栏、侧栏、关于页、窗口图标统一走该函数。

## D-027　表格列宽策略：Stretch + Interactive 混合，禁用列内控件被裁

**日期**：2026-12-02　**状态**：已采纳

**理由**：用户反馈局域网扫描与应用列表"有的列没显示全"。根因有两类：

- **列宽算法**：`ResizeToContents` 按**表头文字**算宽，而「操作」列里放的是 76px 按钮 widget，
  列宽只有 ~50px → 按钮被裁。改为 `Interactive` + 固定列宽，富余宽度给真正需要展示内容的列；
- **内容自适应**：`AppPage._fit_columns()` 按实际内容测量列宽并设上下限
  （包名 190~340、用途分析 160~300），避免极端包名把表格撑爆。

同时约定：Qt 表格中**列内放控件**时，该列必须用 `Interactive`/`Fixed`，不可用 `ResizeToContents`。

## D-028　设备属性批量读取：`getprop_all()` 快照 + `DeviceProbe(adb, props)`

**日期**：2026-12-02　**状态**：已采纳

**理由**：用户要求"用最好的编码方式以节省资源和空间"。设备信息页逐条 `getprop` 会产生 18 次
adb 往返，Root 检测更达 22 次，整页刷新常超时。

- `AdbClient.getprop_all()` 一次 `getprop` 读全量属性，本地解析成 dict；
- `DeviceProbe(adb, props)` 接受属性快照，内部 `_getprop()` 优先读快照；
- Root 检测的 13 路 su 探测合并为**一次多路径 `ls`**（存在的路径打到 stdout），
  6 次 `pm list packages <pkg>` 合并为**一次全量列举 + 本地匹配**；
- 实测：信息页回填 26 次 → 9 次（手机 3.7s / 盒子 5.7s）；Root 检测 22 次 → 3 次；
  硬件类型推断 14 次 → 2 次。

## D-029　界面细节纠偏：取消弹窗、状态色、页面索引去硬编码

**日期**：2026-12-02　**状态**：已采纳

- **取消连接成功弹窗**：用户要求"点击连接后无需弹窗"。改为顶部【连接】按钮底色反馈
  （成功=绿 `#16A34A`、失败=浅红 `#FEE2E2`），【断开】按钮恒为浅红警示色；
  扫描页行内按钮按设备在线状态同步绿/浅红；
- **标题栏单行化**：Logo + 名称 + 版本 + 「作者：涛声依旧　意见反馈：st800820@gmail.com」
  + 状态标签挤在一行；侧栏底部改为 Logo 图形 + 版本；
- **页面索引去硬编码**：新增 `MainWindow.page(name)` 按导航名取页面，
  `self.pages[3]` 之类全部消除——插页（本次新增屏幕录制）不会错位。

## D-030　录屏失败三因定位：唤醒屏幕 / ASCII 中转拉取 / 精确进程匹配

**日期**：2026-12-02　**状态**：已采纳

用户反馈"录制两次，文件夹内都没有看到录像文件"。真机复现后确认是**三个独立缺陷叠加**：

1. **Android 11+ 息屏/锁屏时 `screenrecord` 立即失败**
   - 现象：`ERROR: INVALID_LAYER_STACK, please check your display state.`，返回码 218，
     设备端只留 0 字节空文件；
   - 对策：新增 `AdbClient.wake_screen()`（`input keyevent KEYCODE_WAKEUP` +
     `wm dismiss-keyguard`），**开始录制前强制唤醒**；同一根因也影响 `screencap`，
     故截屏失败时自动唤醒并重试一次。
2. **adb 的 Windows 版在目标路径含非 ASCII 字符时拉取失败**
   - 现象：`adb: error: cannot create file/directory 'E:/workboddy工作空间/...'`；
   - 对策：`AdbClient.pull()` / `push()` 改为**先经纯 ASCII 暂存目录中转**
     （`_ascii_stage_path()`，优先 `%LOCALAPPDATA%\ADBScreenTool\tmp`），
     再由 Python `shutil.move` 搬运到最终位置；
   - 附带收益：文件传输页的 push/download 一并修好（此前同样是中文路径必失败）。
3. **停止录屏时进程名匹配过宽**
   - 现象：`ps -A` 命中 `com.miui.screenrecorder`，`kill -INT` 报 `Operation not permitted`，
     真正的 `screenrecord` 收不到中断信号 → 强杀 adb → MP4 缺 `moov`；
   - 对策：进程名**精确等于** `screenrecord` 才取 PID。

同时把"拉取失败即删设备端文件"改为**保留并提示**，避免数据彻底丢失；
失败时把设备端原始错误回显到界面。

## D-031　定时录制扩展为日期时间级 + 时长时:分:秒

**日期**：2026-12-02　**状态**：已采纳

- 新增 `DateTimePicker` 组件：只读输入框 + 「选择」按钮弹出 `DateTimeDialog`
  （`QCalendarWidget` 日历网格 + `QTimeEdit` 时分秒 + `+1分钟/+10分钟/+1小时/+1天` 快捷键）。
  选日历而非直接用 `QDateTimeEdit`，是因为日期与时间分开调节更直观，也便于多处复用。
- 定时方式扩展为五档：立即 / 延迟 N 秒 / 每日 / 指定开始日期时间 / **开始+结束时段**。
  统一用 1 秒心跳 `_tick_schedule()` 判定"到点开始"与"到点停止"，
  `_armed`（待命）与 `_fired`（已触发）分离，避免触发开始后不再判定结束时刻。
- 录制时长由单一秒数改为 `QTimeEdit`（时:分:秒），`00:00:00` = 手动停止。

## D-032　设备信息卡片：行高按内容自适应 + 长内容前置

**日期**：2026-12-02　**状态**：已采纳

`QGridLayout` 对 `wordWrap` 标签的高度计算不可靠，导致长文本被裁。
改为**显式测量**：`QFontMetrics.boundingRect()` 按实际列宽算出文本行数 →
逐卡片计算所需高度 → `setFixedHeight()` → 网格整体放在 `QScrollArea` 内。
排序规则：「设备类型」固定第一项（既有需求），其余按所需高度降序，
于是**长内容落在首行且行高放大，短内容沉到末尾且行高压缩**。

## D-033　远程控制改为遥控器式布局

**日期**：2026-12-02　**状态**：已采纳

- 左侧十字方向键 + 中心「确定」键，右侧 HOME / 返回 / 最近任务 / 电源 / 菜单 / 音量± / 静音；
- 箭头用 **`QPainter` 自绘三角形**（`DpadButton`），不用 `◀ ▶` 字符 ——
  Qt 离屏渲染字体库为空时这些符号显示为豆腐块；
- 方向键 `setAutoRepeat(True)`（延迟 420ms / 间隔 160ms）实现**长按连发**；
- `QPainterPath.arcTo` 在本机绘制出的单侧圆角轮廓不正确，改用
  `addRoundedRect` 的独立圆角方块，稳妥且观感一致。

## D-034　表格自定义排序必须落在单元格上

**日期**：2026-12-02　**状态**：已采纳

`QTableWidget` 的表头排序最终调用 `QTableModel::lessThan` → 单元格 `operator<`，
**覆写 `QTableWidget.lessThan` 完全不生效**（实测排序方向反了）。
因此改为自定义 `SortableItem(QTableWidgetItem)`，覆写 `__lt__`：
带 `sort_key` 的单元格按 key 比较，其余退回文本比较。
「卸载建议」列的 key：可安全卸载 0 / 谨慎卸载 1 / 不可卸载 2，
点表头升序即可把可卸载的应用顶到最前。

## D-035　打包产物统一到 output/，消除 dist 与 output 双份产物

**日期**：2026-12-02　**状态**：已采纳

**问题**：项目根下同时存在 `dist/` 与 `output/`，两者的 `ADB_Screen_Tool.exe`
**MD5 完全相同**（`2771c34108e130b207382036899a7a9c`），是同一份产物的两个副本。
风险有二：① 打包后手工 `cp dist/... output/...` 一旦漏做，线上跑的是旧版；
② 人工挑选"哪个是最新版"时容易误取 `dist/` 里未同步的那份。

**决策**：`build.py` 的 `DIST` 由 `ROOT/"dist"` 改为 `ROOT/"output"`，
**打包产物直出唯一交付目录**，并删除 `dist/` 目录本身。
同时验证：`output/ui/` 下的 10 张界面截图不会被构建流程覆盖
（PyInstaller 只写自己的 exe，不清空 distpath）。

**配套**：`temp/publish_release.py` 提升为 `tools/publish_release.py` 并纳入 Git 版本管理
—— 发版脚本是正式工程资产，不应埋在会被清空的临时目录里。

## D-036　README 用「界面图解」表格承载配图说明

**日期**：2026-12-02　**状态**：已采纳

原先 README 的截图是一堆并排的裸 `<img>` 标签，没有任何文字解释，
读者看到图也不知道每张图在讲什么。改为 **「## 界面图解」** 章节：

- 用 HTML `<table>`，每行两张图 + 一行文字解说；
- 10 张截图**全部覆盖**（此前 04 文件传输 / 07 远程控制 / 08 日志终端 三张未进 README）；
- 每条说明点明该模块的**核心差异点**（如"点表头可排序""行高随内容自适应"），
  而非泛泛描述控件；
- 首屏主图与末屏宽图用 `<p align="center"><sub>` 居中注释。

## D-037　长录制：从「写死 180 秒分段」改为「设备能力自适应 + 多段自动无损合并」

**日期**：2026-12-02　**状态**：已采纳

**问题**：v1.3 说明写「最长单段 180 秒，超过自动分段」。用户据此提问：
长录制会生成很多片段，能否完成后自动合并成一个视频？

**决策**：不做「只加合并」这种半截子方案，而是**两层一起做**——
先按设备真实能力减少分段，再对仍然产生的分段自动合并。

**关键前提：能力必须实测，不能只看文案。** 两台真机实测：

| 设备 | `--help` 文案 | 实测 |
|---|---|---|
| Android 14 | `Default 180. Set to 0 to remove the time limit` | `--time-limit 200` 录到 **200.66 秒**；`--time-limit 1800` 被接受 |
| Android 4.4 | `Default / maximum is 180.` | `--time-limit 200` 报错 `outside acceptable range [1,180]`，RC=2 且无产出 |

故判定规则：**文案含 `maximum is` → 硬限 180；含 `remove the time limit` → 可调，取 1800 作安全上限。**

**技术选型：纯 Python remux，不用 ffmpeg。**
- 约束：本工具是**单文件免安装** exe，引入 ffmpeg 会破坏该前提并增加几十 MB 体积；
- 原理：同设备同参数各段 H.264 码流一致、每段首样本为 IDR → 拼接 mdat + 重建采样表即可，
  **不重新编码**，画质无损、体积不增、纯 I/O 极快；
- 代价：需自己实现 MP4 box 解析（`src/mp4merge.py`）。实测 3 段合并时长误差 0.000s，
  ffmpeg 独立复核完整解码零错误。

**合并后删除分段**：用户选择「合并成单文件并删除分段」，理由是目录整洁；
失败路径保留全部分段，**绝不丢数据**。

**兜底降级**：万一帮助文案与实际实现不符（运行时报 `acceptable range [1,N]`），
从报错解析真实上限并自动降级重试，**不中断录制**。

## D-038　构建剔除规则必须覆盖「文件名随版本变化」的二进制

**日期**：2026-12-02　**状态**：已采纳

换 PySide6 版本重建后，体积从 27.1MB 涨到 30.8MB。排查发现**不是新功能代码导致**，
而是既有剔除规则**只匹配了旧版本的文件名**：

- `libcrypto-3-x64.dll` → 新版本叫 `libcrypto-3.dll`（漏剔 7MB）；
- Qt 翻译语言包（60+ 个 `.qm`，约 6MB 原始体积）此前全量打包。

**决策**：剔除规则同时写两种命名；并新增**按路径+文件名的翻译过滤**，
只保留 `zh_CN` 与 `en`（本工具只出中文界面）。

**通用教训**：体积回退时**先查打包清单，别急着怀疑新代码**——
用 `EXE-00.toc` 列出实际入库的二进制按大小排序，一眼就能看出漏剔了什么。

## D-039　能力探测必须对帮助文案做「压行后匹配」

**日期**：2026-12-02　**状态**：已采纳

打包版自检时发现：真机上探测结果始终是 `unlimited=False / 单段上限=180`，
与手工执行 `--help` 看到的文案矛盾。

**根因**：真机原文是
```
    Set the maximum recording time, in seconds.  Default is 180. Set to 0
    to remove the time limit.
```
`remove the time limit` 被**换行拆到两行**，而原实现用 `in low` 对整段字符串做单行子串匹配，
必然匹配不到 → 判定恒为 False → 所有新设备都被当成旧设备，仍按 180 秒分段。

**决策**：匹配前先 `" ".join(text.split())` 压掉所有换行与多余空白再判断。

**通用教训**：**解析子程序输出（help / usage / error）不能假设它在单行内**——
终端输出天然会按宽度折行。凡是靠关键词判断的探测逻辑，都要先归一化空白。
本例若只靠手工构造的单行测试样例，永远发现不了这个缺陷（单测通过、真机失败）。

## D-040　解析设备端输出必须合并 stdout 与 stderr

**日期**：2026-12-02　**状态**：已采纳

修完 D-039 的压行问题后，打包版自检**仍**显示手机的 `unlimited=False`。

**根因**：设备端 `screenrecord --help` 的**全部输出都走 stderr**，
stdout 为 0 行，而**返回码仍是 0**。原有 `shell_on()` 的逻辑是
`return out if rc == 0 else (err or out)` —— 返回码为 0 就只取 stdout，
于是拿到一个**空字符串**，能力探测恒为「旧设备」。

**决策**：`screenrecord_caps()` 改用 `shell_raw()` 取 `(stdout, stderr)` 再拼接。

**通用教训**：
1. **`rc == 0` 不代表输出在 stdout** —— 很多 Android 命令（含 `--help`）把帮助信息写 stderr，
   这是 Unix 惯例。判定「有没有拿到内容」不能只看返回码。
2. 一个探测逻辑要过**三关**才算数：① 关键字存在 ② **流对**（stdout/stderr）
   ③ **换行不影响**。本例连栽两关（换行、流），且两关都是**手工构造样例测不出来、
   只有真机才暴露**的缺陷 —— 这就是为什么最终判定必须用打包版跑真机。

## D-041　打包后子目录路径必须走统一函数，不能在 app_dir() 后再拼 "output"

**日期**：2026-12-02　**状态**：已采纳

打包版跑 `--check` 后，交付目录下出现了 `output/output/selftest/` 双层嵌套。
根因：源码运行时 `app_dir()` 是**项目根目录**，所以自检产物写在 `output/selftest/`；
而打包后 `app_dir()` 已经指向 **exe 同级目录**（即 output/），再拼一层 `"output"` 就成了嵌套。

**决策**：新增 `app_subdir(name)` 统一处理（负责建目录），所有自检/渲染子目录一律走它；
`--render` 的默认输出目录也改为 `app_subdir("ui")` —— 注意这会让**源码运行时**的默认
渲染目录从 `output/ui` 变成 `<项目根>/ui`，故 README 与构建脚本需显式传 `output/ui`。

**通用教训**：**打包后与源码运行时的 `app_dir()` 语义不同**，
凡是"在程序目录下建子目录"的代码都必须考虑两种情形，不能只按源码运行时的路径拼接。
