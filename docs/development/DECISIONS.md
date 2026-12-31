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

---

## D-042　对标 bbTool：只借鉴思路，不复制代码或素材

**日期**：2026-12-03　**状态**：已采纳（v1.5 已按此边界实施）

**背景**：参考软件 `bbTool v0.0.01` 为 **AGPL-3.0**（`package.json` 明示），本项目为 MIT。
其功能思路（前台进程联动、应用预设、APK 冲突诊断、文件树与书签、聚合诊断采集等）有借鉴价值。

**决策**：
1. 只借鉴**功能形态与交互思路**，不复制任何代码、文案原文、图标、字体或运行时文件；
2. 借鉴得到的功能在本项目内**独立实现**，沿用现有 PySide6 架构与 adb 调用约定；
3. 项目许可保持 MIT，README/NOTICE 不引入 AGPL 素材；
4. 分析用的 asar 解包文本与截图仅存 `temp/bbTool_分析/`，互认后可清理。

## D-043　改版范围分档，互认后才动手

**日期**：2026-12-03　**状态**：用户已确认（按十项需求实施，覆盖 A 档并纳入诊断采集、开发者工具、启动扫描与 UI 重构）

| 档位 | 范围 | 内容 |
|---|---|---|
| A（推荐） | P0 六项 | 前台进程卡片 / 应用启动预设 / APK 冲突诊断 / 文件树浏览器 / 语义化 ADB 错误 / 检查更新+工具日志 |
| B | P0 + P1 | 再加诊断采集聚合、scrcpy 可行性评估、主题背景字体、设备信息 JSON、开发者工具；scrcpy **不承诺内置** |
| C | 暂不改 | 仅保留复盘与对标文档 |

**理由**：P0 全部可复用现有 `AdbClient` 与 GUI 控件，风险可控；P1 涉及新机制与外部依赖评估，
应单列一轮。未经用户明确选择前不改产品代码。

## D-044　网络抓包不内置，保持单文件零依赖

**日期**：2026-12-03　**状态**：已采纳

bbTool 的双网卡网桥 + Wireshark 抓包依赖 Npcap/ChmodBPF、管理员授权与系统网桥改动，
与本项目"免安装、零外部依赖、26MB 单文件"的根本约束冲突。

**决策**：诊断采集借鉴其"日志 + 视频 + 时间书签 + ZIP"思路；抓包（pcap）最多做
"检测本机是否已安装 Wireshark/TShark + 给出手动引导"，**不内置、不自动改系统网络配置**。

---

## D-045　远程控制改为页内「遥控器 Pro」布局

**日期**：2026-12-03　**状态**：已采纳

**背景**：bbTool 的遥控器 Pro 是独立窗口；本项目已有页面导航，不需要再开窗口。

**决策**：在现有「远程控制」页内重构——左侧 `RoundRemote` 自绘圆形遥控盘（四向 + OK，
长按连发），右侧集中功能键、**前台进程卡片**、**应用启动预设**、文本推送与点击/滑动。
前台进程通过 `dumpsys activity activities` 的 `ResumedActivity` 解析（兼容 `mResumedActivity`
与 `topResumedActivity` 两种写法），取不到时显示「未获取」，不臆断。

## D-046　APK 安装冲突：先诊断，再二次确认卸载重试

**日期**：2026-12-03　**状态**：已采纳

`diagnose_install_failure()` 识别签名冲突、Provider/Receiver 冲突、版本降级、空间不足、
APK 无效/未签名/test-only、系统限制安装等；`InstallConflictDialog` 展示原因、建议与原始错误。
**只有用户点击「卸载冲突应用并重试」并再次确认后**才执行 `pm uninstall`，避免自动删除数据。
无法从错误中解析包名时禁用重试按钮，提示手动处理。

## D-047　语义化 ADB 错误层：保留原文，只加解释

**日期**：2026-12-03　**状态**：已采纳

`explain_adb_error()` 将未授权、多设备、离线、未找到设备、连接超时、ADB 版本不兼容、
路径不可写、安装失败、连接中断归类为「标题 / 说明 / 建议」，界面提示用中文语义，
同时保留原始 stderr 片段；不吞错、不把「特征缺失」当作「特征为否」。

## D-048　诊断采集：会话目录 + 日志/书签/截图/JSON/ZIP

**日期**：2026-12-03　**状态**：已采纳

每次采集在 `diagnostics/<设备名>_<时间>/` 下创建独立会话：
`logcat.txt`（可选开始前清空缓冲区，避免历史日志灌入）、`bookmarks.txt`（时间 + 行号 + 备注）、
`screen_NN.png`、`device.json`，最后打包 ZIP。**不内置网络抓包**（见 D-044）。

## D-049　启动自动扫描与设备选择框

**日期**：2026-12-03　**状态**：已采纳

启动后 900ms 弹出 `DevicePickerDialog`：列出 adb 已连接设备、历史设备（`known_devices`）
与当前网段扫描结果；双击行或点「连接」进入。网段前缀由本机 UDP 路由探测推断，
失败回退 `192.168.1`。设置页提供开关 `startup_scan`，可关闭以免干扰。
扫描只探测 5555 端口；命中后 `adb connect` 读取型号，用于展示。

## D-050　UI 主题：白色侧栏 + 线性图标 + 卡片化

**日期**：2026-12-03　**状态**：已采纳

不引入图标库或图片素材，`nav_icon()` 用 QPainter 绘制 11 个线性图标；QSS 统一为
白底、`#F6F8FB` 背景、`#2563EB` 主色、12px 卡片圆角、浅灰边框与更紧凑的间距。
保持浅色主题，不实现暗色/多语言，避免扩大回归范围。

## D-051　开发者工具放在设置页

**日期**：2026-12-03　**状态**：已采纳

端口转发、重启模式（系统/Recovery/Bootloader）、`adb root` / `unroot` 归入设置页
「开发者工具」，不单独占导航项。端口转发走 `adb forward`；重启与 Root 均二次确认，
并提示连接可能中断；Root 是否可用取决于设备 build，不承诺通用。

## D-052　设备信息导出命名与 JSON 结构

**日期**：2026-12-03　**状态**：已采纳

文件名统一为 `<设备型号或名称>_信息_<yyyyMMdd_HHMMSS>.txt/.json`，
`device_name_from_props()` 依次取 `ro.product.model` / `device` / `name` / `brand`，
再做 Windows 非法字符清理。JSON 含 `app/version/exported_at/serial/device_name/fields/raw_props`，
便于归档比对；txt 报告保留原有可读格式。

## D-053　应用显示名称改为「解析 APK 资源表」而非调用设备命令

**日期**：2026-12-03　**状态**：已采纳

实测 `pm list packages`、`dumpsys package`、`dumpsys package --checkin` 均不含应用显示名称（label 存在于
`resources.arsc`），设备端也没有 aapt/unzip 可用。三个候选：

| 方案 | 代价 | 结论 |
|---|---|---|
| 打包 aapt.exe + 拉回整包解析 | aapt 约 1MB；每个 APK 数十 MB，381 包不可行 | 否 |
| app_process + 自建 dex（参考软件做法） | 需 Android 构建工具链，机型兼容性差，增加运行时风险 | 否 |
| **纯 Python 解析 AXML/ARSC + 按字节范围 dd** | 每包约 200~400KB 传输；解析代码约 300 行 | **采纳** |

按 4096 对齐读取、Python 侧切片；`tail -c` 省掉 stat；结果按「包名+路径」缓存到 `app_labels.json`，
只缓存真实解析成功的名称（失败回退 APK 文件名，不写缓存以便下次重试）。`android` 包（framework-res 的
arsc 超 10MB）直接返回「Android 系统」，避免一次 30 秒的传输。

## D-054　应用列表取消独立「类型」列

**日期**：2026-12-03　**状态**：已采纳

新增「应用名称」「状态」后共 7 列，在 1024 宽内容区放不下；Qt 的 Stretch 列会被挤到 30px，出现
「状态列 292px / 路径列 30px」的错乱。取舍：取消「类型」列（系统/用户信息在「用途分析」文案里已体现），
状态与卸载建议设固定宽并缩短文案（前台/后台/未运行、可安全卸载），其余列按剩余宽度等比压缩。
实测 1280 窗口下六列全部完整可读。

## D-055　启动扫描只列不连

**日期**：2026-12-03　**状态**：已采纳

启动自动扫描原先会对接探测到的每台 5555 主机执行 `adb connect` 并读属性。局域网内开放 5555 的设备
可能属于他人，自动连接既越界，也会把用户设备列表搞乱。改为**仅探测端口**、状态标「端口开放」，
用户双击或选中后点【连接】才真正连接；代价是列表中暂时看不到型号（连接后才回填）。

## D-056　导航由 12 项精简为 10 项

**日期**：2026-12-03　**状态**：已采纳（用户确认）

- 「文件传输」并入「远程控制」左列下半部分（`FilePanel`），因为两者都是"连着设备干活"的高频动作，
  来回切页反而低效；
- 「日志与终端」并入「诊断采集」：日志本就是诊断采集的主体，终端作为同页「终端」标签保留，
  避免两个页面各自维护一套 logcat 读取逻辑。

代价：`ControlPage` 变重（遥控 + 文件 + 应用 + 预设 + 自动化），因此左右两列都放进滚动容器，
并给每块卡片独立标题行与操作按钮，避免控件被挤压。

## D-057　远程控制的三处功能取舍

**日期**：2026-12-03　**状态**：已采纳

| 项 | 取舍 | 理由 |
|---|---|---|
| 文本推送 | **移除** | 只支持 ASCII（`input text` 不支持中文），实际场景是输入账号/搜索词，用户几乎不用；保留会增加误操作面 |
| 应用启动预设 | 改为**从已安装应用下拉选择**，并可勾选「随连接启动」 | 手打包名容易错；勾选后每次连上设备自动拉起，贴合电视/盒子"开机进某个 App"的习惯 |
| 自动化 | 支持「启动应用 / 等待 / 按键 / 点击」四种步骤，**只手动运行**，不做定时 | 定时自动点击在无人值守时风险不可控（可能误触付费/设置项）；步骤序列已能覆盖"进应用→切页面"的重复劳动 |

## D-058　截屏性能：瓶颈在设备端 PNG 编码，不做 raw 传输

**日期**：2026-12-03　**状态**：已采纳

实测 Android 6 机顶盒（1920×1080）：
- `screencap -p`（设备端编码 PNG）≈ 3.9 秒，传到电脑约 1.5 秒（Wi-Fi 约 0.25MB/s），合计 5~6 秒；
- `screencap`（raw RGBA 8.3MB）设备端仅 0.6 秒，但拉回需 **21 秒**（0.4MB/s），更慢；
- 同一操作用 USB 连接手机通常 <1 秒。

结论：**保留 PNG 路径**，只去掉"无谓重拍"（先查屏幕状态，只有息屏/锁屏才唤醒重试），
并在界面显示本次耗时，让用户知道慢在哪。后续若要做"低延迟预览"，只能降低取帧频率而不是换格式。

## D-059　「自动化步骤」改为「快捷操作 + 按键宏」

**日期**：2026-12-03　**状态**：已采纳（用户反馈原设计鸡肋）

原设计要用户自己往表格里加「启动应用 / 等待 / 按键 / 点击」四类步骤，问题有两个：
① 录入成本高于收益（配一次宏要手工点十几次）；② 场景不清晰，用户不知道拿它干什么。

GitHub 对标后改为两条更贴近真实使用的路径：

| 参考 | 借鉴点 | 本项目做法 |
|---|---|---|
| ATV Remote（一键宏：app/key/text/delay 串行执行） | 宏的关键是低门槛录入 | **录制式**：在遥控器上按一遍就被记下（含间隔），命名后回放，不需要手写步骤 |
| AppFreeze（关屏即 force-stop 用户应用） | `am force-stop` 才能真正压住后台 | 「清理后台」对第三方应用逐个 force-stop，**跳过当前前台**，并对比可用内存 |
| CleanYourTV / TV Studio（一键优化） | 批量维护是电视盒子刚需 | 「清理缓存」`pm trim-caches`；唤醒/息屏/回桌面/静音/打开设置等按钮化 |
| 菱粉工具箱 / QADB（命令中心） | 高频命令做成按钮 | 快捷操作按钮组直接落到 `input keyevent` / `am start` |

**为什么不做「应用停用 / 默认桌面切换」**：需要 `pm disable-user` 等更敏感的命令，误操作会导致桌面起不来，
与「单文件、可回退」的定位冲突；保留在后续版本评估。

## D-060　诊断采集改为左右分栏

**日期**：2026-12-03　**状态**：已采纳

原布局把「采集操作卡」横跨整页放在顶部，导致日志区被压扁、右侧卡片挤在一起。
新布局：**左列 = 操作卡 + 采集日志（日志 / 终端双标签）**，**右列 = 会话信息 + 应用调试信息 + 历史会话**，
用 `QSplitter` 3:2 且左右都保留滚动，保证 1280×820 下三块卡片完整可见。

## D-061　录制预览默认关闭 + 录制质量诊断

**日期**：2026-12-04　**状态**：已采纳

用户反馈「录出来的视频卡顿」。用 MP4 的 `stts` 时间轴做了量化：

| 样本 | 时长 | 帧数 | 平均帧率 | 最长帧间隔 | 结论 |
|---|---|---|---|---|---|
| 用户提供的 60 秒样本 | 60.0s | 1492 | 24.9 fps | 0.18s | 时间轴均匀，**设备端编码帧率本身就低**（screenrecord 常见 25~30 fps） |
| 本机开预览录 8 秒样本 | 5.9s | 25 | 4.2 fps | **3.19s** | 预览抓帧与 screenrecord 争抢性能，导致明显掉帧 |

结论与动作：
1. **预览默认关闭**（原默认开启），并在勾选项文案里写明「会与录制争抢性能，可能掉帧」；
2. 录完自动做**质量诊断**：显示时长/帧数/平均帧率/最长无画面间隔，按「正常 / 帧率偏低 / 明显掉帧」三档给建议
   （降分辨率到 720p、关预览、避免录制时执行截屏或刷应用列表）；
3. 解析时**必须用视频轨自己的 mdhd timescale**，不能用 mvhd 的——否则 0.18 秒的间隔会被算成 287 秒。

## D-062　两种安装入口合并

**日期**：2026-12-04　**状态**：已采纳

「安装 APK 文件」（`adb install`）与「选择 APK 并推送安装」（push + `pm install`）对用户是同一件事，
差异只是失败时的兜底路径。合并为单一入口：**先 `adb install -r -g`，失败自动 push 到 `/data/local/tmp`
再 `pm install`**；保留「批量安装（选择目录）」。收益：安装区少一行输入框与长说明，日志框 120→80px，
应用列表可视高度增加约 50px。

## D-063　启动检查新版本

**日期**：2026-12-04　**状态**：已采纳

用 `urllib` 请求 `api.github.com/repos/.../releases/latest`（不引入 Qt 网络栈，保持体积与依赖不变），
比较版本号后提示。默认启动 4 秒后静默检查一次；发现新版本弹「打开下载页 / 跳过此版本 / 以后再说」，
「跳过」写入 `skip_version` 不再打扰；设置页可关闭自动检查或手动检查。网络失败静默，只有手动检查才提示。

## D-064　录制卡顿的根因与「VFR→CFR」原地规整

**日期**：2026-12-04　**状态**：已采纳

用户反馈「Win 自带播放器和 PotPlayer 都卡」。查证与实测结论：

- `screenrecord` **只在屏幕有更新时写帧**，因此输出是**可变帧率（VFR）**，stts 里帧间隔忽长忽短；
  多数播放器按固定帧率解码/去抖，VFR 会被判成卡顿（StackOverflow 上关于 `adb screenrecord` 的经典问题）。
- 本地样本：8 秒录制 45 帧（平均 8.7 fps），**最长 3.18 秒无新画面**。

修复：`normalize_mp4_cfr()` 只把 stts 的 E 条记录重写为「每帧等长」，
**不改任何帧数据、不重编码**；采用「保持条数与总帧数不变 → box 尺寸不变 → 可原地替换字节」的方案，
避免移动 mdat 与重算 stco。样本规整后最长帧间隔 3.18s → **0.12s**，时长不变。

边界：若设备本身就只产出 10~25 fps（老盒子编码能力所限），规整只能消除「忽快忽慢」，不能凭空补帧；
此时仍建议降到 720p 或改用 scrcpy 录制。音频方面 screenrecord 不采集，Android 10 及以下系统无法抓内部音频。

## D-065　抓包只做「设备端 tcpdump + 明确引导」

**日期**：2026-12-04　**状态**：已采纳

参考 bbTool 的三卡（抓日志/抓网络包/捕获视频）后评估：**不内置 Npcap/Wireshark**（体积与驱动安装会破坏
「单文件免安装」前提），改为：

1. 设备端有 `tcpdump` 且已 root → 直接 `tcpdump -i any -s 0 -w /sdcard/*.pcap`，停止后拉回会话目录；
2. 无 tcpdump / 未 root → 明确给出三条替代：电脑侧 Wireshark+Npcap、镜像交换机、推静态二进制后再试。

## D-066　构建不再清空 output 目录

**日期**：2026-12-04　**状态**：已采纳（事故复盘）

`build.py` 原先把 `--distpath` 指向 `output/` 且带 `--noconfirm`，PyInstaller 会**清空该目录**，
导致用户放在 output 里的录像被删。现改为先输出到 `temp/dist`，再用 `shutil.copy2` 复制 exe 到 `output/`。

## D-067　遥控器从「圆盘 + 功能键」改为「按键网格」

**日期**：2026-12-04　**状态**：已采纳

原因：圆盘占 140~160px 高度，功能键另占 2 列，导致文件传输被挤出首屏；且符号依赖字体易出现豆腐块。

改法：6 行 × 4 列按键，第一行为方向键（上/下/左/右），第二行确定/返回/主页/菜单，第三行音量与电源，
第四行播放/暂停、快退、快进、信息，第五行最近任务/回桌面/打开设置/看前台，第六行清理后台/缓存/唤醒/息屏。
图标由 `key_icon()` 用 QPainter 自绘 18×18 线性图（常规蓝 `#2563EB`、危险红 `#B91C1C`），
通过 `setLayoutDirection(Qt.RightToLeft)` 把图标放到文字右侧。
「频道 ±」与上下键功能等价，合并为方向键；原「更多」菜单里的动作全部平铺，避免隐藏功能。

## D-068　scrcpy 集成评估（暂不内置）

**日期**：2026-12-04　**状态**：待办

| 方案 | 可行性 | 代价 | 结论 |
|---|---|---|---|
| 内置 scrcpy-server.jar，自研协议 + H.264→MP4 封装 | 高（jar ≈90KB，保持单文件） | 需实现 scrcpy socket 协议、SPS/PPS 解析与 MP4 mux，约 700~900 行；音频仅 Android 11+ | **后续版本优先** |
| 检测本机已安装 scrcpy.exe，调用 `--record` | 高 | 依赖外部程序，但可立即获得 60fps 与音频 | 可作过渡（待做） |
| 继续 screenrecord + VFR→CFR | 已实现 | 无音频 | 当前默认 |

结论：内置在技术上不破坏单文件（体积仅 +0.1MB），但实现成本高；先用 screenrecord+CFR 保证可用，音频问题明确告知用 scrcpy。

## D-069　scrcpy M1 收流验证通过（2026-12-04）

**日期**：2026-12-04　**状态**：M1 完成，M2 待做

**实现**：`src/scrcpy_record.py`（ScrcpyRecorder + inspect_h264）+ `assets/scrcpy-server.jar`
（scrcpy 2.4，69KB）+ `adbtool.py --scrcpy-test <serial> [secs]` 自测入口 + build.py datas 带上 jar。

**配置**：`tunnel_forward=true send_dummy_byte=true raw_stream=true audio=false control=false`，
scid 随机、`localabstract:scrcpy_%08x` 端口转发，单 socket 收 Annex-B 裸流落盘。

**验证**：Android 14 手机（5 秒 542 字节，静屏）与 Amlogic 盒子（5 秒 662,045 字节）均
SPS/PPS/IDR/P 齐全，`[OK] M1 通过`。

**关键发现（排障根因链）**：
1. **scid 按 16 进制解析**（`Integer.parseInt(v,16)`）：传十进制串 >0x7FFFFFFF 时
   NumberFormatException，server 在 Options.parse 直接退出（表面症状是"连上但 0 字节"）。
2. **adb forward host 侧立刻接受 TCP 连接**，设备端 LocalServerSocket 要等 Device 初始化完成；
   过早连接 → adb 设备端连接失败 → 立刻 EOF。必须「连接→读探活字节→EOF 则重试」循环。
3. `send_dummy_byte=true` 时 server 在第一条（唯一）socket accept 后发 1 字节探活；
   `raw_stream=true` 等价于关闭 device/codec/frame meta，码流直出。
4. **MediaCodec csd-0 用 3 字节起始码**（`00 00 01 67`），NAL 扫描必须兼容 3/4 字节，
   否则 SPS 漏检（首次自测误判"缺 SPS"）。
5. server 源码确认：v2.4 服务端**从不读客户端任何字节**，无需发握手数据。

**M2 预估**：H.264 → MP4（复用 mp4merge 的 box 思路自研 mux，写入 SPS/PPS 为 avcC）。

## D-070　scrcpy M2 MP4 封装完成（2026-12-04）

**日期**：2026-12-04　**状态**：M2 完成，M3 待做

**实现**：新增 `src/mp4mux.py`（纯 Python 最小 H.264→MP4 mux，约 220 行）；
`scrcpy_record.py` 增加 `mode="mp4"`（完整协议解析）；`--scrcpy-test <serial> [secs] mp4`
走 M2 路径并用 `analyze_mp4_video` 做质量验收；录制前自动 `wake_screen()`。

**MP4 结构**：`ftyp(isom/iso2/avc1) + mdat + moov`；avc1+avcC（SPS/PPS 从 config 包提取）；
stts 用真实 PTS 差分（timescale=1_000_000 微秒，**原生 VFR**，不再需要 normalize_mp4_cfr）；
stss 标记关键帧；单 chunk（stsc 一条 + stco 一个，偏移预计算 36=ftyp28+mdat头8）。

**关键协议发现（重要，勿再踩）**：
scrcpy（内嵌 server 实测行为）**帧头 u64 的最高两位是标志位**：
`bit63 = config 包`（负载为 SPS/PPS）、`bit62 = 关键帧`、低 56 位 = 微秒 PTS
（uptime 基准，差分即可）。**不是**旧文档所说的「PTS=-1 表示 config」。
测试确认：config 包值 0x8000000000000000（负载 NAL=[7,8]）、关键帧 0x4000000000xxxxxx
（负载 NAL=[5]）、普通帧高位为 0。

**验证**（双设备）：
| 设备 | 结果 |
|---|---|
| 手机 985465d0（Android 14，唤醒+滑动注入） | 115 帧 / 5.90s / fps 19.5 / max_gap 0.12s，[OK] |
| 盒子 192.168.76.73（Amlogic） | 49 帧 / 5.80s / fps 8.4 / max_gap 2.20s（电视桌面静态画面，编码器只在画面变化时出帧），[OK] |
| M1 raw 模式回归 | 75 P 帧 + SPS/PPS/IDR，[OK] |

**结论与注意**：
1. 静态画面 fps 低（8~20）是**编码器重复帧抑制**的固有行为，不是 mux 缺陷；
   方案的「fps≥25」验收需动态画面（自测已内置滑动注入 + 唤醒）。
2. VFR 时间轴真实还原了编码节奏；max_gap 大的段落播放器可能判卡顿——
   M4 UI 集成时可提供「导出 CFR」（对本 mux 直接改写 stts 等间隔，比 screenrecord 路径干净）。
3. MP4 结构自检通过：box 布局连续、stco 偏移正确、analyze_mp4_video 可解析。

## D-071　scrcpy M3+M4 合并完成：音频与录制页 UI 集成（2026-12-04）

**日期**：2026-12-04　**状态**：M1~M4 全部完成，scrcpy 内嵌录制主线闭环

**实现**：
1. `src/mp4mux.py` 增加音频轨：`set_audio_config(asc)` + `add_audio_frame(pts_us, data)`，
   mp4a+esds（AudioSpecificConfig 嵌入）、音频 trak（timescale=采样率、AAC 每帧 1024 tick）、
   双 stco；顺带修复 minf 中误放 hdlr 的规范瑕疵（移回 mdia）。
2. `src/scrcpy_record.py` 集成音频：`audio=True` 时双 socket（video+audio），AAC 编解码器；
   selectors 双 socket 状态机 `_pump_mp4`；音频异常自动 `_drop_audio`（保留纯视频轨道 +
   记警告），视频异常记 `stream_error` 停止收流但保留已完成帧。
3. `adbtool.py` 录制页 UI（M4）：引擎下拉框（screenrecord/scrcpy）+ 音频复选框 +
   `_sync_engine()`（scrcpy 时锁定 MP4 格式与合并选项）+ `_launch_scrcpy()`（worker job
   全程 try/except 保证 stop() 清理，失败自动回退 screenrecord 一次）+ 配置持久化
   `rec_engine`/`rec_audio`；`_finish` 含音频轨时跳过 CFR 规整（避免音画不同步）。
4. `--scrcpy-test <serial> [secs] mp4 audio` 四段式自测入口。

**音频协议关键发现（勿再踩）**：
1. 双 socket accept 顺序固定 video→audio；`send_dummy_byte=true` 时**仅第一条 socket
   （video）有 1 字节探活**，两条 socket 连完 server 才发任何数据——先连满再读，否则死锁。
2. 音频 socket 首 4 字节判别：`00000000`=流被禁用（继续收视频）、`00000001`=致命、
   其余=codec id（AAC 实测 `0x61616380`）。
3. **探活字节可能吃掉 disable code 的首字节**（盒子 Android 6 实测读到 3/4 字节超时）——
   `_connect_ready` 返回已消费字节并拼回缓冲。
4. `writeDisableStream` 是 server 端协议化失败信号，不是错误。

**已知设备限制（文档化，无解）**：MIUI（小米 2107119DC / Android 14）shell uid 音频捕获
返回**静态垃圾数据**——播放捕获与麦克风两种模式皆然，播放真实音频时字节流完全相同。
处理：UI 标注音频为实验特性，运行时垃圾音频无法可靠检测，靠"自动降级 + 警告"兜底；
纯净音频需 scrcpy 桌面版转发（超内嵌范围）。盒子 Android 6 < 11 正确报告"音频不可用"。

**验证**（双设备 + 合成数据）：
| 项 | 结果 |
|---|---|
| 手机 GUI 全链路 scrcpy 录制（含音频） | 部分保留 + mp4a=True + CFR 跳过 + 2 条警告正确展示，[OK]（降级路径符合设计） |
| 手机 scrcpy 纯视频回归 | [OK] |
| 盒子 scrcpy 音频 | 正确识别 Android 6 "音频不可用"，[OK] |
| 合成数据双轨 mux | 90 视频帧 + 140 AAC 帧 → 双 trak、analyze 3.0s/30fps、stco 正确，[OK] |
| 泄漏检查 | 无僵尸 server 进程、无残留 adb forward，[OK] |

**遗留可选项**：「导出 CFR」（对本 mux 直接改写 stts 等间隔即可，比 screenrecord 路径
干净）未实现——含音频轨文件本就跳过 CFR，优先级低，留待有用户反馈再做。

---

## D-072　平滑补帧改为「只重排 PTS，不复制样本」+ 录制时长对齐墙钟（2026-12-23，v1.17.1）

**背景**：Android 6 电视盒子（BAOFENG_TV MST_6A838，1920×1080）真机测试。
`--scrcpy-test` 与 GUI 录制产物被 ffmpeg 判为非法 H.264：4 秒 90+ 条
`illegal short term buffer state detected` / `Missing reference picture`。

**隔离实验**（`temp/v117_tv/_smooth_test.py`，4 组 3.5 s 真机录制）：
| 组 | 平滑 | pad_to | ffmpeg 错误行 |
|---|---|---|---|
| A_raw | 否 | 否 | 0（但成片仅 3.4 s，空洞 0.41 s） |
| B_smooth（旧实现） | 是 | 否 | 96 |
| C_pad | 否 | 是 | 0（尾帧延长） |
| D_both（旧实现） | 是 | 是 | 88 |

**决策**：
1. `smooth_video()` 不再复制压缩样本（同一 P 帧 frame_num 不变被解两次 → 参考状态非法），
   改为按总时长（`pts[-1]-pts[0]+_tail_dur_us`）把 n 帧等间隔铺开：`step = span/n`，
   PTS 重排后 `stts` 单条 = 严格 CFR，样本/体积/码流不变，总时长 = 录制时长。
   （`step = span/(n-1)` 会让总时长放大 n/(n-1)，3 帧 5 秒变 7.5 秒，故用 span/n。）
2. `pad_to()` 只延长尾帧显示时长（`_tail_dur_us`），不追加样本；目标坐标用
   `pts[0] + wall`（盒子 scrcpy PTS 原点 ≈3.9e10 µs，不是 0）；未开平滑时尾帧延长
   也写入最后一个 delta。
3. `add_frame` 以 NAL type 5 判关键帧；`stss` 至少写 1 条（0 条 = 全片无关键帧，
   ffmpeg 跳过全部样本）。
4. 录制时长对齐墙钟：`rec.start()` 返回后重置 `_start_ts`（启动 0.6–1.6 s 不计入），
   scrcpy 由录制线程按 `end` 精确停止（`_tick` 不再为 scrcpy 置 `_stop_flag`）。
5. `--scrcpy-test` 先 `rec.stop()` 再 join 注入线程、`wm size` 查询提前到 `start()` 前。

**验收**：隔离对照 errlines 96→0；真机 5 s 录制 5.1 s/11 帧/ffmpeg stderr 空；
`--scrcpy-test 6 mp4` 6.00 s/69 帧/max_gap 0.09 s；`tests/test_mp4mux_smoothing.py`
按新语义重写 5 项，unittest 8/8 OK；CLI 538/538、GUI 31/31。

**同轮设备兼容决策**：
- `logcat -c` 在 Android 6 盒子会永久卡死 logd → 程序禁用，改本地时间戳过滤；
- root 检测三模式 `shell / su -c / su 0`（toolbox su 只有 `su 0`）；
- 无电池设备（`present:false` 或电压温度全 0）→ 电池/温度显示「—」，InfoPage 明示
  「未检测到电池（电视 / 机顶盒由电源适配器供电）」；
- 自检 `_check_record` 顶层 box 遍历；screenrecord 只出 1 帧空壳时自动 `_check_scrcpy`
  复验（≥5 帧、≥2 s、≥1 关键帧）。

---

## D-073　v1.18.0 P0：三独立页 + 日志服务修复 + 设备侧解析兼容性（2026-12-24）

**背景**：按 `docs/20261223_v1.17.1_电视真机测试报告与改进规划.md` §5 完成 v1.18 P0。
设备 DHCP 由 `192.168.76.71` 变为 `192.168.76.73`（同机 BAOFENG_TV MST_6A838）。

**决策**：
1. **三页独立而非塞进现有 Tab**：新增 `DevicesPage` / `FilesPage` / `StoragePage` 并纳入 NAV（11→14 项），
   侧栏条目 36→30 px 保证 690 高全露。核心逻辑复用 `DeviceCard`、`_ls_dir_listing`、
   `AdbClient.push/pull`、`read_emmc_health`、`list_partitions`、`_is_root/_root_cmd`，
   老 `FilePanel` 与诊断页存储 Tab 保留不动（兼容既有布局与测试）。
2. **文件操作串行任务队列**：`FilesPage._enqueue` 单 worker 顺序执行，避免并发 adb 争抢；
   `_safe_remote` 禁止相对路径与 `..`；设备侧删除/恢复均二次确认。
3. **固件恢复默认禁用**：必须显式勾选风险确认框 + 弹窗确认 + 镜像大小 ≤ 分区大小×1.1，
   才允许 `dd if=<remote> of=<dev>`；备份用 dd 只读 + pull + `.img.sha256`。
4. **日志服务一键修复**：程序不再下发 `logcat -c`，但用户若被其它工具卡死 logd，
   诊断页 12 s 无输出时高亮「重启日志服务」，按 `_is_root` 三模式执行
   `stop logd; sleep 1; start logd` 并自动重采。
5. **设备侧解析按实测格式修正**：
   - `_parse_ls_line` 补 Android 6 toolbox **7 字段**（`perm owner group size date time name`）；
     旧实现误按 6 字段解析，把 `08:05 a.txt` 当文件名（老 FilePanel 同受影响）。
   - `only_new` 模式流式 logcat 加 `-T 50` 尾部跟随（老设备不支持时回退），`_since`
     用设备端 `date +%s`；实测设备 8 Mb 缓冲积压 107,292 行旧日志时，无 `-T` 要几十秒
     才追上实时、界面 0 行，加 `-T 50` 后 3.56 s 收 194 行。
   - `_root_sh` 增 `timeout` 参数，dd 按分区大小动态 `max(120, min(1800, mb // 3))` 秒
     （实测 cache 分区 1600 MB 在固定 60 s 超时并在 /sdcard 留下 838 MB 残留）。
6. **设备型号缓存自愈**：`DevicesPage.set_devices` 若发现新上线设备缺型号，
   后台 `_fetch_models` 补查并刷新卡片，避免与 `MainWindow.refresh_devices` 并发回调互相覆盖。

**验收**：P0 专项 28/28、CLI 538/538、GUI 31/31、单测 8/8、`--render` 14 页亮/暗（源码+exe）、
exe 冒烟 82.7 s 全过；产物 `output/ADB_Screen_Tool_v1.18.0.exe`（55.6 MB，
SHA-256 `214BBE410CE28195DD15E3152635E9950D50AAE3FD2FE79A5F7335AADC5368F5`）。
详见 `docs/20261224_v1.18.0_P0验收报告.md`。

## D-074 · v1.18.1 发版流程修复 + P1 前两项（2026-12-24）

1. **发版凭据管道化**：Windows 下 Python `subprocess.run(["git","credential","fill"])` 挂起，
   `tools/publish_release.py` 增加 `--token-stdin`，由 `git credential fill | python … --token-stdin`
   注入 PAT（不落盘、不入 argv）；v1.18.0 已推送 main（`5fa8d7c8`）、打 tag 并发布 Release
   （id 496077543），资产 SHA-256 回验一致。
2. **R-94 长按连发**：`HoldRepeatButton` 精确 400 ms / 120 ms（Qt 原生 autoRepeat 间隔不可控），
   首次按下走 `key_dir`（含触屏联动与宏录制），连发只发 `input keyevent`。
   `ControlPage` 独立单线程 `QThreadPool` 串行执行 + `_hold_gen` 代次丢弃：慢设备单次
   `adb shell` 可达 1 s，同步发键会阻塞 GUI 并拖垮节奏；`QTimer.stop()` 不撤销已投递
   QTimerEvent，故 `_fire_repeat` 与代次号双重守卫。
3. **录制增强**：`ScrcpyRecorder.live_frames` + `_tick` 连续 2 s 无新帧提示欠载；新增
   `strict_check_mp4()` + `ffmpeg_decode_check()`，`_verify_recordings()` 在 faststart 后
   自动校验并在录制质量行标注。容器长度采用**下限**而非精确值：ffmpeg faststart 会产生
   mvhd=108 与 chunk 聚合，均合法；下限 108 仍能拦截历史「mvhd 少 2 字节」损坏。
   以 ffmpeg 全片解码 0 错为最终判据，避免旧严格校验器的每样本一 chunk 假设误报。

**验收**：P1 专项 9/9、单测 12/12（新增 `tests/test_strict_mp4.py`）、源码/exe 14 页亮/暗渲染、
exe `--ffmpeg-test`/`--selftest-net` [OK]；产物 `output/ADB_Screen_Tool_v1.18.1.exe`
（55.6 MB，SHA-256 `8AA64D10E069445BDDDF2F550D06709850447935F4F0ADCD59E980F542D0C1E42`）。
BAOFENG_TV 恢复后 ping 通但 5555 未监听，TV 上 538/538 + 31/31 全量回归待补跑；详见
`docs/20261224_v1.18.1_P1验收报告.md`。

## D-075 · v1.18.2：应用详情/权限 + 系统工具集（2026-12-25）

1. **应用详情只读解析**：`parse_package_dump()` 只扫 `Package [pkg]` 块内 4 空格缩进的顶层字段
   （遇到非 4 空格行即出块，避免把 `User 0:` / `Shared users:` 子块字段当顶层覆盖）。
   跨版本差异全部在解析层吸收：旧签名 `PackageSignatures{hash [整段证书 hex]}` → SHA-256 前 16 位；
   `flags=`（A11）/ `pkgFlags=`（A14）；A14 `firstInstallTime` 在 `User 0:` 下；`: restricted=true` 去尾；
   `enabled in (2,3,4)` 停用；`null` 归一「—」；**A11+ 共享 UID 应用的运行时权限在
   `Shared users: → SharedUser → Packages → PackageSetting{… pkg/uid} → User 0: → runtime permissions:`**，
   单独 `_shared_user_runtime_perms()` 合并（否则 launcher 这类应用运行时权限恒为 0）。
   权限行由 `summarize_package_permissions()` 按 requested 顺序定位安装时 / 运行时 / 未授予，再补其余。
2. **`open_system_info()` 不能用 `shell_on` 判成败**：`am start` 解析失败时 **rc=0**、错误只进 stderr
   （`Error: Activity not started, unable to resolve Intent …`），`shell_on` rc==0 只返回 stdout →
   `"Error" not in out` 误报成功。改 `adb.run()` 合并 stdout+stderr+rc，命中 `unable to resolve` 等
   给「该设备系统未提供「应用信息」页面…」；`.74` 厂商设置 `com.meexus.settings` 无此 Activity。
3. **系统工具集**：`SystemToolsDialog` 四卡全部走 ADB 原语并**写完回读校验**（`wm size`/`wm density`、
   `settings put global *_animation_scale`、`cmd package set-home-activity`（回退 `pm`）、
   `cmd alarm set-timezone`（旧设备回退 root `setprop`）、`pm disable-user --user 0` / `pm enable --user 0`）。
   分辨率宽高必须偶数（H.264 编码要求）；动画缩放 `null` 回显 1.0（默认）；时区 Olson 正则校验；
   停用应用走 `PackagePickDialog` 搜索选择 + 二次确认。入口放远程控制「显示与系统」Tab（新卡片 + 按钮），
   该 Tab 包进透明 `QScrollArea`（1080×690 下 vmax=127、无横滚）。后台统一 `Worker` + `_busy` 互斥。
4. **测试还原口径**：动画缩放原值为 `null` 的项还原必须 `settings delete global <key>`（写 `1.0`
   数值等价但设备侧由 `null` 变显式值）；端到端脚本 `finally` 兜底恢复并回读与开测前快照逐项比对。

**验收**：端到端 `temp/v1182_tv_test.py` 42/42（P1-3 12 + P1-4 19 + UI/渲染 11，`.74` 单次整跑，
设备状态逐项还原）；单测 23/23（新增 `tests/test_app_detail_parse.py` 5、`tests/test_system_tools_parse.py` 6）；
源码/exe `--render` 14 页亮暗 + 对话框/Tab 亮暗 6 张；exe 冒烟 `--check --with-record` EXIT=0、
`--scrcpy-test` 6.00 s/65 帧/10.8 fps、`--ffmpeg-test`/`--selftest-net` [OK]。
产物 `output/ADB_Screen_Tool_v1.18.2.exe`（58,334,443 字节，SHA-256
`761efcacf15aaf34bf0876bf1a207a64f322d40e3c4b7811319ee5c742cd033f`）。v1.18.1 / v1.18.2 均未推送
（无 GitHub 凭据）；详见 `docs/20261225_v1.18.2_P1后两项验收报告.md`。

## D-076 · v1.18.3：P2 工程拆分 + CI（2026-12-25）

1. **AST + symtable 自动拆分，不手工搬运**：`temp/p2_split/split.py` 按顶层语句切块（上方注释横幅随定义走），
   `symtable` 求每个顶层语句引用的全局名（修正 Python 3.12 PEP 709 推导式内联导致的误报），157 个顶层符号依赖图无环，
   因此每模块只需 `from ..core.x import 用到的名字`，不需要延迟导入或全局注入；生成后再做一遍全局名解析校验。
   结果 `src/adbtool.py` 23 行入口薄壳 + `src/adbtool/` 包（`core/`、`ui/`、`pages/`、`app.py`、`cli.py`），PyInstaller 入口与参数不变。
2. **兼容层**：`adbtool/__init__.py` 通配导出全部公有名并显式导出 `_is_root` / `_bootstrap_fonts` 等私有名；
   测试打桩从 `adbtool.X = f` 改为 `adbtool.patch_attr("X", f)`（同时改写包与所有子模块的全局引用）；
   `core/paths.py` 用 `parents[3]` 定位工程根；`build.py` 版本号改从 `core/constants.py` 读取。
   行为等价性以拆分前/后 28 张离屏渲染逐像素对比验收（26/28 完全一致，2 张仅差动态时间文本与光标闪烁相位）。
3. **CI**：`.github/workflows/ci.yml` 两个 job——`test`（windows-latest：PySide6-Essentials → compileall → unittest → 临时 config.json → 亮/暗 28 张渲染并断言数量 → 上传截图 artifact）、
   `build`（needs test、非 PR：现下 platform-tools 与 gyan.dev ffmpeg → `build.py` → `--ffmpeg-test` → 上传 exe artifact）。
   仓库不收 80 MB 的 `assets/ffmpeg.exe` 与 platform-tools 二进制，CI 构建时现下现用；本地等价脚本 `tools/ci_check.py`（备份/还原 config.json）。

**验收**：单测 23/23、真机 GUI 31/31、v1.18.2 端到端 42/42、`tools/ci_check.py` `[OK]`、exe 冒烟全 EXIT=0；详见
`docs/20261225_v1.18.3_P2工程拆分与CI验收报告.md`。产物 `output/ADB_Screen_Tool_v1.18.3.exe`（58,357,131 字节，未推送）。

## D-077 · v1.19.0：真投屏 + 自动化脚本 + 批量运维（2026-12-25）

1. **真投屏复用录制引擎**：`ScrcpyMirror(ScrcpyRecorder)`，类属性 `CONTROL = True`；`_after_video_connect()` 在视频 socket 就绪后
   立刻连 control socket（server accept 顺序 video → control；设备端只允许一个 scrcpy server 实例，不能再起第二个 control-only server）。
   只覆写「帧去哪」：`_on_video_*` 把 Annex-B 帧写进 `ffmpeg -f h264 -i pipe:0 -vf scale+pad -f rawvideo -pix_fmt rgb24 pipe:1`，
   固定 `box_w×box_h×3` 帧长（`scale=…:force_original_aspect_ratio=decrease,pad=…`），设备旋转/分辨率变化不会帧长错位；
   读 socket / 读 ffmpeg stdout 各一线程，界面线程只轮询 `latest()`（不跨线程碰 Qt）。画质预设 `QUALITY_PRESETS`：流畅 640/3M/24、标准 960/5M/30、清晰 1280/8M/30。
2. **scrcpy 2.4 触控消息必须逐字段对齐 `ControlMessageReader`**：payload 31 字节，`pressure` 是 u16 定点数、`actionButton` i32、`buttons` i32；
   旧 `touch_msg` 用 `>BBQIIHHIHHII` 打包 38 字节后截成 32，pressure 之后的字段全部错位（设备收到 `pressure=0 / actionButton=0xFFFF0001`）。
   现为 `struct.pack(">BBQIIHHHII", ...)`：DOWN `pressure=0xFFFF, actionButton=1, buttons=1`；MOVE `pressure=0xFFFF, actionButton=0, buttons=1`；UP 全 0。
3. **触控坐标是「消息坐标系」不是物理像素**：server 的 `Controller.injectTouch → Device.getPhysicalPoint` 按
   `deviceSize / (screenWidth, screenHeight)` 缩放。真投屏必须发**视频空间坐标**并在消息里填编码尺寸（否则被放大 1920/960=2×）；
   `ScrcpyMirror` 增 `screen_w/screen_h` + `set_screen_size()` + `to_video_xy()`，`ScreenMirrorDialog` 把 `wm size`（按编码方向纠正横竖）传入。
   control-only 的 `TouchSession` 仍以物理尺寸为消息尺寸、物理坐标 1:1，语义不变。验证手段：`settings put system pointer_location 1` + `adb exec-out screencap` 看叠加层读数，结束还原 0。
4. **脚本 = 数据 + 校验 + 执行器（纯 Python）**：`macro_script.py` 定义 8 种 op（key/text/wait/tap/swipe/launch/screenshot/condition），
   `normalize_step/normalize_script` 逐字段钳制（`MAX_STEPS=1000`）；`run_script(adb, script, serial, *, stop_event, log, screenshot_dir, sleep, clock)`
   同步执行、事件回调 `start/step_start/step_done/step_fail/info/done`、`stop_event` 在 50 ms 分片睡眠/条件轮询/按键间隔中随时生效；
   条件三种：`activity_contains`（前台 pkg/act 子串忽略大小写）、`package_running`（`pidof` 回退 `ps`）、`text_visible`（`uiautomator dump` + `cat`），
   超时 `abort|continue`；`launch` 以 `monkey … LAUNCHER 1` 输出含 `injected` 判成功；截屏落 `保存目录/script_shots/{stem}_{YYYYmmdd_HHMMSS}[_n].png`。
   `sleep`/`clock` 可注入便于单测；`loads_scripts` 兼容单对象/数组/`{"scripts":[…]}`；旧 `key_macros` 首次 `refresh_scripts()` 且 `scripts` 为空时自动迁移。
5. **脚本 UI 线程模型**：回放走 `Worker`（`QThreadPool`），进度经 `_ScriptLog(QObject)` 的 `Signal(object)` 从工作线程发射（Qt 队列连接到 UI 线程）；
   录制挂钩集中在 `ControlPage.record_pointer(op, *args)`，`key()/send_text()` 与 `TouchMirrorDialog`/`ScreenMirrorDialog` 的 `_release` 都走它，
   相邻步骤间隔 ≥700 ms 自动补 `wait`；步骤编辑框 `ScriptStepDialog` 用 `QComboBox + QStackedWidget` 8 页，`accept()` 走 `normalize_step` 不合法不关闭；
   远程控制「自动化」Tab 包进透明 `QScrollArea`（1080×690 下新卡片会溢出）。配置键 `Config.DEFAULTS["scripts"] = []`。
6. **批量运维 = 按 serial 的原语 + 每设备一个 Worker**：`batch_ops.py` 只调 `adb.run(["-s", serial, …])` / `adb.shell_on(serial, …)` / `adb.logcat_snapshot(…, serial=serial)`，
   不读写 `adb.serial`，可多线程并行；`safe_serial` 把非 `[A-Za-z0-9._-]` 换 `_`（`192.168.76.74:5555` → `192.168.76.74_5555`），重名 `_n` 递增；
   截屏校验 PNG 魔数；安装要求输出含 `Success`；推送非 ASCII 本地路径先暂存 `%TEMP%/adbtool_bpush_<pid>_<ms><suffix>` 再推、结束删除；
   日志文件带 `serial/model/manufacturer/android/collected_at/logcat_seconds` 头部与 `===== logcat =====` 分隔，logd 无输出时写明原因。
   `BatchOpsDialog`（`pages/batch.py`）设备表默认全选在线设备，操作下拉切换表单（APK 选择 / 本地文件 + 设备端目录 / 日志秒数），
   启动前拦截未选设备、未选文件、空目录；结果表状态着色 + 总耗时。入口在设备列表页头部「批量运维」。

**验收**：单测 59/59（新增 `tests/test_macro_script.py` 17、`tests/test_batch_ops.py` 7、`tests/test_scrcpy_mirror_units.py` 12）；
真机端到端 `temp/v119_tv_test.py` 44/44（真投屏 13 + 脚本 23 + 批量 8）；指针叠加层 tap(522,326) 真投屏与触控镜像均落 `522.9 / 325.9`；
双设备（`985465d0` + `.74`）批量截屏 2/2、日志 2/2；`tools/ci_check.py` `[OK]`；exe 冒烟 `--ffmpeg-test` / `--selftest-net` [OK]、
`--render` 亮暗各 14 张、`--check --with-record` EXIT=0、`--scrcpy-test 6 mp4` 6.10 s / 54 帧 / 8.9 fps。
产物 `output/ADB_Screen_Tool_v1.19.0.exe`（58,425,228 字节，SHA-256
`68190ff1fa2e941f82a9290abeea32e401d2d92be3abab9c3dfe3d45b68b72c5`）；详见 `docs/20261225_v1.19.0_真投屏与自动化批量运维验收报告.md`。
v1.18.1 / v1.18.2 / v1.18.3 / v1.19.0 均未推送（无 GitHub 凭据），`tools/publish_release.py` 已升到 v1.19.0 合并四版一次发布。

## D-078 · v1.19.0 正式发布 + 代码审查与 v1.19.1 修复清单（2026-12-25）

1. **发布完成**：`tools/publish_release.py --token-stdin`（Git Data API）基于 `5fa8d7c8` 生成提交 `141e6dbe`（81 文件），更新 main、建 tag `v1.19.0`、Release id 496982040；exe 资产经 curl 重传成功（HTTP 201，245 KB/s，238 s），API digest `sha256:68190ff1…b68b72c5` 与本地一致。
2. **CI 修复**：`actions/setup-python@v5` 的 `cache: pip` 要求仓库存在 `requirements.txt` 或 `pyproject.toml`，否则 setup 步骤直接失败（首次运行 `141e6dbe` 两次全挂）。新增 `requirements.txt`（`PySide6-Essentials>=6.6` / `pyinstaller>=6.0` / `pillow>=10.0`），两个 job 加 `cache-dependency-path: requirements.txt`，提交 `9906fbe5` 并把 tag 移过去；main/tag 两次运行均 success。**决策**：依赖清单进仓库、CI 只读它；后续把版本锁到实测版本并给 concurrency 加 sha 去重（main+tag 同 sha 当前会跑两套）。
3. **上传超时**：`api()` 统一 `timeout=180` 对 58 MB 不够（实测 238 s），urllib 报 `write operation timed out` 且服务端留下 `starter` 资产。**决策**：发版脚本上传超时放宽到 600 s（本地已改，待随 v1.19.1 提交）；后续改为独立流式/curl 上传，并在提交前比较 tree 相同则跳过建提交（当前重跑会重复建提交）。
4. **代码审查结论**（详见 `docs/20261225_v1.19.0_代码审查与下一步改进计划.md`）：v1.19.1 必修 6 项——① `macro_script` 命令注入（`text` 只转义空格与单引号，`; $() \` 等由设备 shell 解释；`condition(package_running)` 的 value 未按 `PKG_RE` 校验，实测 `pidof com.foo; id`）；② `text_visible` dump 失败读旧 XML 假阳性；③ `Config.save` 非原子写 + `load` 静默回默认；④ `AdbClient.install`/`batch_ops.install_apk` 未走 `_ascii_stage_path`（push/pull 已走），回退远端名保留中文；⑤ `ScrcpyRecorder` 的 push_server/forward/pkill/forward --remove 用 `adb.serial` 而非显式 `self.serial`；⑥ scrcpy server `stdout=PIPE` 从不读取，长录有管道写满阻塞风险。v1.20.0 排期：真投屏握手异步化、`drain_control` 锁与异常恢复、`_feed` 写管道超时/队列解耦、硬解探测、同设备录制+投屏评估、`ControlPage` 拆分与 ruff、离屏 UI 冒烟进 CI。
5. **审查指标**：src 46 文件 / 20,960 行；1,094 函数中 824 无 docstring；216 处 `except Exception`、131 处 `except: pass`；28 个函数 >80 行（最长 `ControlPage.__init__` 457 行）。

## D-079 · v1.19.1 录屏验证结论 + 审查修复 #1~#6 + 工程护栏（2026-12-25）

1. **录屏可用性结论**：scrcpy 引擎在 Z93A（Android 11，未 root）与小米 Android 14 上均可用——严格容器校验、CFR、ffmpeg 全片解码 0 错、faststart 后 `moov` 在 `mdat` 前、音频轨有帧、无残留进程。**口径**：编码器只在画面变化时出帧（静态画面几乎不出帧，靠 `smooth_video` 按墙钟补 PTS），帧率随动作密度变化（间歇 ~10.7 fps，连续滑动 12.5~21.1 fps）；录屏页 `_update_video_hint` 按 fps<12 欠载 / max_gap>0.5 s 空洞 / fps<20 可用 / 否则正常分级提示。验证脚本 `temp/v1191_record_verify.py` 用后台线程连续 `input swipe` 制造运动。
2. **脚本命令注入（#1）**：`macro_script` 的 `text` 与 `condition(package_running)` 直拼设备 shell 是真实注入面（导入他人 JSON 即触发）。**决策**：新增 `shell_quote()` 单引号包裹（内部 `'`→`'\''`，`/system/bin/sh` 单引号内一切元字符按字面）；`normalize_step` 拒绝 `text` 控制字符（`<0x20`/`0x7F`）、`package_running` value 必须匹配 `PKG_RE`；`package_running` 运行时再判一次；`run_script` 入口再 `normalize_script` 一次（纵深防御：外部直接传 dict 也不执行非法步骤）；`input text` 仍先空格→`%s` 再 `shell_quote`。后续新增任何把用户输入拼进 `adb shell` 的步骤都必须走 `shell_quote` 或白名单校验。
3. **`text_visible` 假阳性（#2）**：dump 前 `rm -f /sdcard/adbtool_ui.xml`，dump 输出含 `error` 且不含 `dumped to` 直接 False，`cat` 结果必须含 `<hierarchy`；不依赖设备端 `rm` 是否成功，三重条件兜底。
4. **配置原子写（#3）**：`Config.save()` = tmp(`config.json.tmp{pid}`) + flush + fsync + 旧文件复制 `.bak` + `os.replace`，失败清 tmp 返回 False；`load()` 非 dict 视为损坏，坏文件复制 `config.corrupt.json` 后先试 `.bak` 再回默认。**取舍**：`.bak` 只留一份（上次成功保存），不引入多版本备份；`save()` 返回 bool，调用方不强制检查（保持旧调用兼容）。
5. **非 ASCII 安装（#4）**：Windows adb 对非 ASCII 路径不可靠是项目老坑，`install` 与 `push/pull` 统一走 `_ascii_stage_path`（`%LOCALAPPDATA%\ADBScreenTool\tmp` 或系统 temp），`finally` 清理；`AdbClient.install(apk, extra=(), serial="")` 成为唯一安装入口，`batch_ops.install_apk` 委托它（旧假 adb 无 `install` 时自行暂存回退）；设备端文件名用 `safe_remote_name` 清洗为 ASCII 且保留扩展名（`微信.apk`→`file.apk`）。
6. **scrcpy 会话归属（#5）**：会话级操作（推 jar、forward、pkill、`forward --remove`、录屏/触控全部 adb 调用）一律用 `self.serial`（`_serial_args` 拼 `-s`，`push(..., serial=…)`，`shell_on(serial, …)`），绝不读写 `adb.serial`；`start()` 失败路径先 `stop()` 清理再抛异常。**理由**：多设备或 `adb.serial` 未设置时旧实现会推错设备/建错转发/清理落空。
7. **server stdout drain（#6）**：`stdout=PIPE, stderr=STDOUT, stdin=DEVNULL` + daemon 线程按行读入 `deque(maxlen=100)`，`server_log` 暴露尾部供诊断；`stop()` 关管道并 join ≤0.5 s。**取舍**：保留日志而不是 `DEVNULL`，因为真机排查（设备信息、编码器报错）需要它，且有界队列不会吃内存。
8. **CI 去重 + 依赖锁版本（#10）**：`concurrency: group: ci-${{ github.sha }}, cancel-in-progress: true`——main 与 tag 同 sha 只保留一套 test+build；`requirements.txt` 从 `>=` 改为 `==` 锁到本地实测 8 个包版本，两个 job 都 `pip install -r requirements.txt`，升级依赖必须先本地 `tools/ci_check.py` + `build.py`。**风险**：CI 是 Python 3.12、本地 3.13，锁定组合待首次运行确认。
9. **发版脚本幂等（#11）**：`API_TIMEOUT=600`、`UPLOAD_TIMEOUT=1200`、`UPLOAD_ATTEMPTS=2`；`ApiError.status` 区分 404（创建）与其它错误（不吞）；`git_blob_sha` 本地算 blob sha 复用未变文件；新 tree == base tree 跳过提交；标签/Release 存在则更新、资产 `state=uploaded` 且大小与 digest 一致则跳过；上传 5xx/超时重试前 `_drop_unfinished_assets` 清 `starter`；`--resume-upload` 只补资产。**教训**：58 MB 经代理上传实测 238 s，180 s 超时必炸且服务端留 `starter` 占名。
10. **验收**：单测 91/91（+32，新增 4 个测试文件）；`tools/ci_check.py` `[OK]`；真机 `temp/v119_tv_test.py` 44/44、`temp/v1191_fix_probe.py` 12/12、中文路径安装探针单机 6.0 s / 批量 5.7 s Success；exe `output/ADB_Screen_Tool_v1.19.1.exe` 58,431,100 字节 SHA-256 `3ebcb37b5652576ca5ce92f91fae4b287cf196a616613b95b4cdd0c6ab36cbe8`，6 项冒烟全 EXIT=0。详见 `docs/20261225_v1.19.1_录屏验证与审查修复验收报告.md`。

## D-080 · v1.19.1 发布 + CI 首跑暴露的 CI-only 问题（2026-12-25）

1. **发布**：沿用既有 classic PAT，`publish_release.py --token-stdin` 一次成功——提交 `b61e1b66`（88 文件，复用 66 blob、新上传 22）、main、tag `v1.19.1`、Release id 497015228、资产 id 938978683（58,431,100 B，digest `sha256:3ebcb37b…ab36cbe8` 与本地一致）。后续 CI 修复提交 `abd1cf77` → `9a064bf4` → `50729dbd` 均由同一脚本推送：每次只新上传 1 个 blob、资产一致跳过上传、标签 PATCH 强制移动、Release PATCH 更新——幂等逻辑实战验证。
2. **CI-only 问题 ①：测试硬编码本机绝对路径**。`test_publish_release_units.test_files_manifest_valid` 用 `pub.PROJECT`（`E://…`）找文件，CI runner 上不存在 → 改用测试文件推导的仓库根 `ROOT`；又因 `DECISIONS.md`/`RISKS.md` 本地在根、远端在 `docs/development/`，改为「本地路径或远端路径任一存在」。
3. **CI-only 问题 ②：工具脚本默认路径写死本机**。`publish_release.py` 的 `PROJECT` 默认是本地绝对路径，`_pkg_files()` 在 CI 检出目录 `os.walk` 不存在的路径静默返回空 → `FILES` 缺全部 `src/adbtool/**`。**决策**：`PROJECT` 默认取脚本所在仓库根目录（`tools/` 的上一级），`PUBLISH_PROJECT` 环境变量仍可覆盖；本地与 CI 行为一致。
4. **教训**：进仓库的测试/工具只允许用相对 `__file__` 的路径，禁止出现 `E://…` 之类本机路径；推送前用「只含远端路径的模拟检出目录」跑一遍单测（本次补做后 91/91 通过）。
5. **CI 结果**：提交 `50729dbd` 的 run 51741045844 **success**——test job（锁定依赖安装 → compileall → 91 单测 → 亮暗 28 张渲染）与 build job（platform-tools + ffmpeg → build.py → `--ffmpeg-test` → artifact）全过；`concurrency: ci-${{ github.sha }}` 生效：main+tag 两次 push 事件只保留 1 套运行，另 1 套 cancelled。锁定依赖在 Python 3.12 安装成功，无需调整版本。

## D-081 · v1.20.0 体验与工程化（#7/#8/#9/#12/#13，2026-12-25）

1. **#7 握手异步化**：`ScreenMirrorDialog` / `TouchMirrorDialog` 把 `wm size` + scrcpy 握手从 UI 线程迁到 `Worker`，连接期禁用画质下拉/重连按钮；`_conn_gen` / `_session_gen` 代次 + `_closing` 标志处理切画质与关窗竞态（过期回调立即 `stop()` 会话，不留 server）。鼠标 tap/swipe 走对话框专属单线程池 `_inject_pool` 保证顺序，UI 线程只做坐标换算和 `_record_pointer`。真机构造 0.008 s（原 1.7~2.3 s），`_release` 0.0023 s（原 220 ms+）。
2. **#8 drain 锁与恢复**：`ScrcpyMirror.drain_control` 与 `TouchSession.drain` 均与 touch 发送共用锁，且 `setblocking(False)` 后 `try/finally` 恢复 blocking + timeout，避免 `recv` 抛 `OSError` 后 `sendall` 报 `BlockingIOError`。
3. **#9 `_feed` 解耦**：读 socket 线程只往有界队列（容量 8）入队，`_feed_loop` 独立写 ffmpeg stdin；队列满丢最旧视频帧、保留 SPS/PPS 配置帧，写失败立即标 `stream_error` 并停队列。`stop()` 顺序修正为「先终止 ffmpeg 关闭管道读端 → 再 join 写线程」（旧实现先关 stdin 可能卡在 `write()`）。
4. **#12 拆分 + lint**：`pages/control.py` 3,034 行 → 1,140 行，拆出 `control_dialogs/`（5 模块）与 `control_mixins/script.py`；`control.py` 的 `__all__` 保持 `adbtool.ScreenMirrorDialog` 等旧导入路径兼容，`07_远程控制.png` 亮暗 0 像素差。CI 与 `tools/ci_check.py` 引入 `ruff==0.14.10`（规则 E4/E7/E9/F），修完 26 处既有诊断后 0 错误；规则集刻意保持轻量，避免历史代码大规模风格改写。
5. **#13 UI 冒烟入 CI**：`tests/test_ui_smoke.py` 用 offscreen + stub adb + 临时 `config.json`（patch `Config._pick_path`）跑 5 项检查，随 `unittest discover` 自动进 CI；真机 44 项端到端保留手动/夜间。
6. **验收**：单测 104/104、ruff 0 错、`tools/ci_check.py` `[OK]`、真机端到端 44/44、真机专项探针 7/7、28 张渲染；exe `output/ADB_Screen_Tool_v1.20.0.exe` 58,450,140 B / SHA-256 `0cb903fd5935008efe46288032f3afda4a632a626c431f5bdbc007aef8335966`，`--ffmpeg-test` / `--render` / `--check --with-record` / `--scrcpy-test` 全过；`--selftest-net` 因本机代理对 GitHub API 返回 504（源码 CLI 与 curl 同失败）环境性未过。详见 `docs/20261225_v1.20.0_体验与工程化验收报告.md`。
7. **发布与 CI**：沿用既有 classic PAT 一次发布（提交 `d03565e3`，99 文件：复用 62、新上传 37；Release 504645682 / 资产 974681780，digest `sha256:0cb903fd…8335966` 与本地一致）；CI run 52862044115 success（含 `ruff==0.14.10` 在 Python 3.12 实跑、104 单测、28 渲染、打包与 `--ffmpeg-test`），main+tag 同 sha 只跑 1 套。Windows runner 排队约 22 分钟（GitHub Status 无故障），非代码问题；推送前用 `temp/v120_ci/simrepo` 按远端路径模拟检出跑全量检查。

## D-082　v1.21.0 历史债务、会话互斥与硬解探测（2026-12-31）

1. **`ControlPage.__init__` + except 治理**：457 行构造函数按职责拆为构建方法；新增 `src/tool_log.py` 与 `tools/except_audit.py`，禁止裸 except 与静默吞错，审计进 CI 与单测（231 处宽泛/裸 except 违规 0）。
2. **同设备 scrcpy 并发 = 不可行（真机证据）**：`.72`/`.82` 同时起第二个 scrcpy 2.4 server 均握手超时（端口与 scid 不同仍失败），故采用进程级会话互斥 `session_begin/end` + `exec` 启动断连即死 + `pkill -f '[s]cid=<hex>'` 精确清理（`[s]cid` 括号正则防止 pkill 匹配自身 sh -c 自杀）。录制页对 `SESSION_BUSY_MARK` 直接提示，避免误导性回退 screenrecord。
3. **硬解探测必须实跑**：`-hwaccels` 只列编译支持（本机有 qsv 但 MFX 创建失败）；内置 2 帧 H.264 样本解码并校验 rgb24 字节数，缓存 + 软解兜底 + 初始化失败回退。
4. **真投屏输入侧禁止 `-fflags nobuffer`**：按 NAL 分包实时喂 pipe:0 时 nobuffer 使 h264 `extract_extradata` 吞掉首个 IDR → `0 frames successfully decoded`（本地按相同分包复现）；仅保留 `-flags low_delay -probesize 32 -analyzeduration 0` 即可低延迟稳定出帧。
5. **`adb pair` 流程闭环**：地址/6 位码校验 + CLI 入口；正向配对需设备开启无线调试，本轮仅完成输入校验与真实 adb 错误响应验证，不伪造通过。
6. **验证**：单测 123/123、ruff 0 错、except 审计 0 违规、28 张渲染、真机专项 12/12、exe `--ffmpeg-test / --hwdec-test / --pair / --render / --check --with-record / --scrcpy-test 6 mp4` 全过；产物 `output/ADB_Screen_Tool_v1.21.0.exe` 58,471,200 B / SHA-256 `2795977688F4906D6C16A5BD145954B95E6C34BB22F3723121385E115EDFB658`。
7. **发布与 CI**：沿用既有 classic PAT 一次发布（提交 `da6a4ab5`，109 文件：复用 58、新上传 51；Release 504793277 / 资产 digest `sha256:27959776…EDFB658` 与本地一致）；CI run 52883801172 success（含 except 审计、123 单测、28 渲染、打包与 `--ffmpeg-test`），main+tag 同 sha 只跑 1 套。推送前用 `temp/v121_ci/simrepo` 按远端路径模拟检出跑全量检查。

## D-083　v1.22.0 交付可信度（A）与高频运维补齐（B，2026-12-31）

1. **公开图解必须脱敏且可复现**：`tools/render_demo_shots.py` 重定向 `Config._pick_path` 到 RFC 5737 演示配置（`192.0.2.10`、`D:/Demo/ADB`），绝不读取真实 `config.json`；源码中的真实网络地址占位一并改为文档地址；旧含真实标识截图归档不删。
2. **`adb pair` 正向实测的边界**：113（Z93A / Android 11 定制 TV ROM）`adb_wifi_enabled=0` 且 `settings put` 不生效、无 mDNS 配对服务、无开发者选项入口、未 root——正向配对在该 ROM 不可实测，记录限制而不伪造通过；后续需真实开启无线调试配对的设备复验。
3. **固件备份交互**：分区表加勾选列（默认勾选 ≤64MB，避免误选 system/data）、多选顺序执行 `dd → pull → SHA256 → .img.sha256`，生成 `manifest_<时间戳>.json`；用 `_BackupRelay` 信号把 Worker 线程日志/进度排队到 UI 线程，右侧卡改内部滚动区解决 690 高窗口裁切。
4. **清除加速安全边界**：`src/clean_boost.py` 默认仅 `trim_caches` 与 `tool_tmp`；`sdcard_caches`/`background_apps`/`logcat_clear` 须主动勾选 + 二次确认，跳过前台应用并用 `PKG_RE` 防注入；单项失败不中断其余项；不使用会卡死老设备 logd 的 `logcat -c`（除非显式勾选且 8 s 超时）。
5. **ADB 服务诊断不自动杀第三方进程**：`netstat -ano -p tcp` → `tasklist` 定位 5037 监听 PID 与进程名，仅报告并建议；「重启 ADB 服务」须二次确认。
6. **心跳自动重连一次**：`AdbClient.is_online` 5 s 超时；30 s 心跳，离线自动尝试重连一次后停止（避免后台反复重试），手动断开/渲染模式/关闭 `auto_reconnect` 时不触发，恢复在线后重置计数。
7. **验证**：132/132 单测、ruff 0 错、except 审计 0 违规、28 张渲染；113 真机专项 9/9、端到端 44/44；exe `output/ADB_Screen_Tool_v1.22.0.exe`（55.8 MB）全项冒烟通过。**限制**：113 与 USB 小米未 root，dd 真机备份待 root 设备复验（已于 v1.23.0 在 `.72` 闭环）。
8. **发布与 CI**：沿用既有 classic PAT 通过 stdin 管道注入一次发布（功能提交 `18f08281`，129 文件：复用 92、新上传 37；Release 504889834 / 资产 digest `sha256:5db901f5…48d76` 与本地一致）；CI run 52898820621 success（含 except 审计、132 单测、28 渲染、打包与 `--ffmpeg-test`），main+tag 同 sha 只跑 1 套。推送前用 `temp/v122_ci/simrepo` 按远端路径模拟检出跑全量检查；最终文档同步提交 `b61a7aae`，CI run 52899706419 success。

## D-084　v1.23.0 工程健康第二轮与 root 真机闭环（2026-12-31）

1. **dd 备份必须显式 serial**：`AdbClient.pull` 增加 `serial` 参数（与 `push` 对齐），`StoragePage.backup_selected` 显式传 serial，避免多设备下依赖隐式 `self.serial`。root 探测保留 `su -c` / `su 0` 双语法（Android 6 toolbox 需 `su 0`）。
2. **ASCII 暂存路径要稳定且唯一**：`batch_ops.push_file` 原用 TEMP（本机为 WorkDaddy 易清理临时目录）导致 `adb: error: cannot stat` 偶发；统一走 `_ascii_stage_path`（优先 LOCALAPPDATA 下的 ADBScreenTool/tmp）并加 UUID 后缀防并发撞名。
3. **长 `__init__` 拆分行为等价**：`RecordPage.__init__`（429 行）与 `DiagnosticsPage.__init__`（281 行）逐段原样搬为构建方法，`05_record.png` / `09_diagnostics.png` 拆分前后 0 像素差。
4. **E6 统一危险确认**：13 处 Yes/No 弹窗收敛到 `danger_confirm`（默认否 + 确认写 `[ACTION]` 记录），设置页可查看最近 100 条；`tools/confirm_audit.py` 锁定 0 遗漏。
5. **验证**：136/136 单测、ruff 0 错、except 审计 0 违规、28 张渲染；`.72` root 真机固件备份 17/17（dtb/frc 2/2 dd+pull+sha256+manifest+远端清理）、端到端 41/44（3 项 `com.bestv.ott` 设备差异）；exe 全项冒烟通过。
6. **发布与 CI**：沿用既有 classic PAT 通过 stdin 管道注入一次发布（功能提交 `34308113`，133 文件：复用 98、新上传 35；Release 504953025 / 资产 digest `sha256:3b73f3e6…808f12` 与本地一致）；CI run 52909011797 success（含双审计、136 单测、28 渲染、打包与 `--ffmpeg-test`），main+tag 同 sha 只跑 1 套。推送前用 `temp/v123_ci/simrepo` 按远端路径模拟检出跑全量检查。

## D-085　v1.24.0 scrcpy 2.4 → 5.2 灰度升级（2026-12-31）

1. **升级策略选「双版本共存 + 协议适配 + 真机灰度」，不做直接替换**：上游 v5.2（2026-12-22）与本地 v2.4（2024-03-02）相隔三个大版本，握手与帧标志位破坏性变更；双 jar 随包共存（合计仅增约 0.6 MB）、设备端独立路径，`ADBTOOL_SCRCPY_VERSION=2.4` 一键回退，风险可控。
2. **协议规格单一来源**：新增 `src/scrcpy_protocol.py`，把首参版本、资产名、远端路径、握手头长度、帧标志位集中描述；`server_cmd` 与 jar 推送按同一版本分派，杜绝参数/产物错配。
3. **5.2 session 元数据的正确解读**：`Streamer.writeSessionMeta()` 只写 12B（flags + width + height），**无额外 payload**，按帧头解读为 `ptsAndFlags=(flags<<32)|width`、`size=height`；必须消费 12B 即继续，绝不能进入 payload 状态或喂给 mux/ffmpeg。旋转/分辨率变化重发时同理。初版误当作带载荷帧导致 `视频帧头异常 size=751068463`，真机定位后修正并加单测锁定。
4. **灰度验证结论**：Android 14（两台手机）、Android 11（两台 TV）上 5.2 与 2.4 的 raw/mp4/音频/真投屏/触控/互斥均通过；Android 6 `.72` 5.2 raw/mp4 通过（设备随后离线）；`.120` 连续音频会话偶发 adb forward 超时为设备侧波动（2.4/5.2 均出现）。
5. **合规补齐**：内嵌 scrcpy server 属 Apache-2.0，此前 `NOTICE` 只列了 adb，本版补齐 scrcpy 版权与许可声明，并把 `NOTICE` 纳入发布文件清单。
6. **验证**：143/143 单测、ruff 0 错、except/confirm 双审计 0 违规、亮暗 28 张渲染、本地 CI 全过；exe `output/ADB_Screen_Tool_v1.24.0.exe` 59,290,758 B / SHA-256 `5123375e4d68d6d5c03ae761efe64b3ecff3f6a7741195eb83fa4e58d6263459`，默认 5.2 与 2.4 回退真机录制均通过 `strict_mp4_check`。
