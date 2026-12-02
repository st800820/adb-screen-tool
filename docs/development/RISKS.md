# RISKS —— 风险与应对

> 项目：ADB Screen Tool　更新日期：2026-12-01

| 编号 | 风险 | 等级 | 影响 | 应对 | 状态 |
|---|---|---|---|---|---|
| R-01 | **本机 Python 无 tkinter**，GUI 框架被迫改用 PySide6 | 已解决 | 中 | 已选定 PySide6；venv 内安装 | ✅ 已闭环 |
| R-02 | **C# 编译（csc.exe）被环境安全策略阻断** | 已排除 | 中 | 已放弃 WinForms 方案 | ✅ 已闭环 |
| R-03 | **PyPI 官方源下载过慢**（实测 <20KB/s，PySide6 近 90MB） | 高 | 高（阻塞） | 改用阿里云镜像（实测 402KB/s）；pip 缓存与临时目录指向 E 盘 | ✅ 已闭环 |
| R-04 | **adb 未随包分发则无法免安装** | 高 | 高 | 随 exe 附带 `platform-tools/`（Apache-2.0 可再分发）；启动时三级探测 + 设置页手动指定 | 待打包时落地 |
| R-05 | Android 10+ 禁止从 `/sdcard` 直接 `pm install` | 中 | 中 | 推送安装失败自动回退 `adb install`，日志明确说明 | ✅ 已实现 |
| R-06 | `screencap -p` 经管道传输可能出现换行符污染 | 中 | 中 | 采用"设备端落盘 + adb pull"；失败回退 `exec-out` 并校验 PNG 魔数 | ✅ 已实现 |
| R-07 | 部分设备 `top` 输出格式差异导致 CPU 采样失败 | 中 | 低 | 多级降级：`top` → `/proc/stat`；失败显示 0 并保留原始输出 | 部分实现 |
| R-08 | 局域网扫描 254 端口耗时 5–20 秒，界面可能 perceived 卡顿 | 低 | 低 | 后台线程执行 + 状态条提示；可后续加并发加速 | ✅ 已实现（串行） |
| R-09 | 打包后 exe 体积 ~70MB，用户可能质疑"单文件" | 中 | 中 | README 明确说明"单文件=免安装，不需要 Python 与驱动"；提供体积说明 | 待打包时落地 |
| R-10 | PyInstaller 首次构建需下载 bootloader 等依赖（可能走 C 盘缓存） | 中 | 中 | 构建时设 `TMPDIR`/`PIP_CACHE_DIR` 指向 E 盘；构建产物落 `output/` | 待打包时落地 |
| R-11 | `config.json` 写在程序目录，若 exe 位于只读目录会写入失败 | 中 | 低 | `_pick_path()` 自动回退 `%APPDATA%\ADBScreenTool\`，并在设置页显示实际路径 | ✅ 已实现 |
| R-12 | 设备未开启"网络调试/ADB 调试"时用户无法自查 | 中 | 中 | 连接失败提示给出 4 步排查建议；设置页显示 adb 路径与版本 | ✅ 已实现 |
| R-13 | **原始 `screenshot.bat` 与新工具并存造成使用混乱** | 低 | 低 | README 标注取代关系；确认后移入 `archived/`（需用户确认后执行） | 待用户决定 |
| R-14 | 未做代码混淆，exe 可被轻易反编译 | 低 | 低 | 开源项目本无此需求；可加 `--strip` 减体积 | 不处理 |
| R-15 | **onefile exe 的内置 adb 随临时目录被删** | 高 | 高（adb server 失效） | 首次运行把 platform-tools 物化到 `%LOCALAPPDATA%\ADBScreenTool\platform-tools\`，从持久路径调用 | ✅ 已实现并验证 |
| R-16 | **Git Bash 下 `/sdcard/...` 参数被 MSYS 改写成 Windows 路径** | 中 | 中（误判为设备故障） | 产品用 Python `subprocess` 传参数列表，不经 shell，无此问题；手工测试时须加 `MSYS_NO_PATHCONV=1` 或走 Python | ✅ 已规避 |
| R-17 | 老设备 `exec-out` 不可用 | 低 | 低 | 已实现自动回退「screencap + pull + 清理临时文件」，两条路径均真机验证 | ✅ 已实现 |
| R-18 | 设备临时离线（真机已发生：192.168.76.78 于 20:45 后掉线） | 中 | 中 | 连接失败给出 4 步排查提示；`--check` 支持用 USB 序列号验证链路 | ✅ 已实现 |
| R-19 | 内置 adb 首次运行需复制 6.8MB 到 `%LOCALAPPDATA%` | 低 | 低 | 仅首次；复制前校验文件大小，避免重复复制。这是便携工具的正常运行时缓存 | ✅ 已实现 |
| R-20 | 自检弹窗在无人值守场景挂起 | 低 | 低 | 已加 5 秒自动关闭 + `--quiet` 开关，退出码仍可用于脚本判定 | ✅ 已修复 |

---

## v1.1 新增风险（2026-12-02）

| 编号 | 风险 | 等级 | 影响 | 应对 | 状态 |
|---|---|---|---|---|---|
| R-21 | **剔除 `opengl32sw.dll` 后，极老显卡/无 OpenGL 的机器可能无法渲染** | 低 | 中（界面不显示） | PE 导入表已核对：`Qt6Gui.dll` 只硬导入 d3d11/d3d12，opengl32sw 属运行期兜底；本工具用 QPainter 绘制不建 GL 上下文。已在目标机完成 GUI 启动存活测试；若个别机器异常，可设 `QT_OPENGL=software` 或改用 v1.0.0 版本 | ⚠️ 已缓解（保留 v1.0.0 Release 可回退） |
| R-22 | **剔除 Qt 网络栈后，PySide6 若在运行时尝试导入 `PySide6.QtNetwork` 会失败** | 低 | 中 | 已实测 `import PySide6.QtWidgets` **不会**加载 QtNetwork；且已把 `PySide6.QtNetwork` 加入 `--exclude-module`，若未来误用会立刻暴露为显式错误而非静默异常 | ✅ 已验证 |
| R-23 | **「加入用户 PATH」修改用户环境变量属于系统副作用** | 中 | 低 | 不自动执行，必须用户点击按钮；只写 `HKCU\Environment\PATH`（用户级、免管理员、仅追加）；写入前判重；已实测"重复点击不重复添加"，并验证可完整还原原值 | ✅ 已实现并验证 |
| R-24 | **Root 结论可能被误用（如当作安全判据）** | 中 | 中 | 输出三态并强制附带依据；关于页免责声明明示"仅供运维参考，不作为安全判定依据" | ✅ 已实现 |
| R-25 | **硬件类型推断依赖厂商属性，可靠性有限** | 中 | 低 | 给出判定依据文本（命中哪条规则）；特征缺失时返回"未知"而非猜测；不做任何自动化动作，仅作展示 | ✅ 已实现 |
| R-26 | 扫描模块并发探测时切换 `self.serial` 会污染当前设备 | 中 | 中 | 新增 `AdbClient.shell_on(serial, cmd)`，探测走独立 serial 参数，不改当前设备上下文 | ✅ 已规避 |
| R-27 | **git 直连 github.com 失败（TLS close_notify / 代理 502）** | 中 | 低 | 改走 `https://gh-proxy.com/https://github.com/...` 镜像克隆与推送；失败时回退 REST API（PAT 直调） | ✅ 已规避 |
| R-28 | 新增 `--render` 输出 9 张截图，旧 8 张命名失效（README 引用断裂） | 低 | 低 | 仓库内截图统一改为 ASCII 命名 `01-main` … `09-settings`，README 引用同步更新 | ✅ 已闭环 |
| R-29 | 归档目录中保留 v1.0.0 的 39MB exe，与 GitHub Release 冗余 | 低 | 低 | 已归档到 `archived/20261202_旧产物/`；确认 GitHub Release v1.0.0 可下载后可永久删除（待用户确认） | ⏳ 待用户确认 |

