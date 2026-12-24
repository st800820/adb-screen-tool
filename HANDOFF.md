# HANDOFF — ADB Screen Tool

> 当前版本：v1.18.0（已推送 main 并发布 Release；`output/ADB_Screen_Tool_v1.18.0.exe`，55.6 MB，SHA-256 `214BBE41…68F5`）
> 仓库：https://github.com/st800820/adb-screen-tool  
> 产品目标：好看、好用、稳定

## v1.18.0 P0 完成（2026-12-24，详见 `docs/20261224_v1.18.0_P0验收报告.md`）

电视 DHCP 变为 `192.168.76.73:5555`（同机 BAOFENG_TV MST_6A838）。先补跑 v1.17.1 最终 exe 冒烟（65.6 s 全过），再按路线图完成全部 P0：

- **P0-1 设备列表页 `DevicesPage`**：在线设备卡片（型号/在线态/当前高亮，点击切换）、最近连接（`Config.known_devices`，重连/移除）、手动 IP+端口连接、无线配对/扫描入口；与 `MainWindow.refresh_devices` / `_activate_serial` 联动；型号缓存自愈补查。
- **P0-2 文件管理独立页 `FilesPage`**：本地/设备双栏 + 串行任务队列；上传/下载/新建目录/重命名/删除（二次确认）、`_safe_remote` 路径穿越防护；复用 `AdbClient.push/pull` 中文名 ASCII 中转与 `_ls_dir_listing`；老 `FilePanel` 保留。
- **P0-3 存储健康 / 固件备份独立页 `StoragePage`**：eMMC 健康表、分区表与过滤、dd 备份+pull+`.img.sha256`、恢复分区（默认禁用，须勾选风险+弹窗确认+大小校验）、导出报告。
- **P0-4 日志服务一键修复**：`DiagnosticsPage.btn_repair_logd` / `repair_logd()`，12 s 无输出时高亮提示，按 `_root_cmd` 三模式执行 `stop logd; sleep 1; start logd` 并自动重采；修 `_reader` 中 `msg_signal` 未定义 bug。
- 侧栏 11→14 项：条目 36→30 px、底栏 logo 30 px、版本单行，690 高全露（nav 428 / side 564）；`nav_icon` 补 3 图标，`SEARCH_KEYWORDS` 补 3 组。
- 顺手修：`_parse_ls_line` 补 Android 6 toolbox **7 字段**格式（旧实现把 `08:05 a.txt` 当文件名，老 FilePanel 同受影响）；`only_new` 加 `logcat -T 50` 尾部跟随 + `_since` 用设备端 `date +%s`（修 10.7 万行旧缓冲导致 0 行）；`_root_sh` 增 `timeout`，dd 按分区大小动态超时（1600 MB cache 60 s 超时）；`FilesPage` 切目录先清空表格。
- `APP_VERSION` → 1.18.0。验收：P0 专项 28/28、CLI 538/538、GUI 31/31、单测 8/8、`--render` 14 页亮/暗（源码+exe）全过；exe 冒烟 82.7 s 全过（`--check` scrcpy 复验 78 帧/5.4 s，`--scrcpy-test` 6.10 s/72 帧/max_gap 0.08 s）。

## v1.17.1 电视真机测试与修复（2026-12-23 晚，详见 `docs/20261223_v1.17.1_电视真机测试报告与改进规划.md`）

测试设备 `192.168.76.71:5555`（BAOFENG_TV MST_6A838，MStar，Android 6.0/SDK 23，1920×1080，无电池，toolbox su）。修复后 **CLI 538/538、GUI 31/31、exe 冒烟全过**。

- **`src/mp4mux.py`**：`smooth_video()` 重写为**只重排 PTS**（`step = span/n`，总时长=墙钟，不复制压缩样本）——旧实现复制 P 帧样本被 ffmpeg 判 `illegal short term buffer state`（实测 96 行错误→0）；`pad_to()` 只延长尾帧 stts（`_tail_dur_us`，n>1 未开平滑时也生效），PTS 原点换算 `pts[0]+wall`（电视 scrcpy PTS 起点 ≈3.9e10 µs）；`add_frame` 以 NAL type 5 判关键帧；`_video_trak` stss 至少 1 条。
- **`src/scrcpy_record.py`**：`_streams` 跨 `pump()` 保持（修「视频帧头异常 size=…」/0 帧）；`stop()` 记录 `video_frames`/`keyframes`，仅 sps+pps+pts 齐全才封装；`_t0` 在握手后记。
- **`src/adbtool.py`**：
  - 配置：`rec_size` 默认/迁移 `"800x600"`（旧值 `"800"` 永不匹配下拉导致总录 1080p 过载 3 帧），下拉回显 + `rec_size`/`rec_bitrate` 持久化。
  - 录制：`rec.start()` 返回后重置 `_start_ts`，scrcpy 由录制线程 `end` 停止（5 s 任务 4.4→5.1 s）；`_tick` 不再为 scrcpy 置 `_stop_flag`；失败提示（无关键帧/0 帧/流错误）。
  - root：`_is_root` 返回 `(bool, "shell"|"su"|"su0")` + `_root_cmd()`；抓包/停抓包走 root 模式；eMMC 容量回退 `/sys/block/mmcblk0/size`；`DeviceProbe.detect_root` 支持 `su 0 id`。
  - 诊断：**不再调用 `logcat -c`**（Android 6 盒子会永久卡死 logd）→ 本地时间戳过滤 `_logcat_line_ts`；12 s 无日志提示 logcat 卡死。
  - 性能/信息：`HomePage` 内存环用原始 meminfo 计算；`_parse_batt` 无电池返回 `None`→「—」；`_parse_temp`/`_dev_temp` 仅 >0；`InfoPage._parse_battery` 无电池文案。
  - 自检：`_check_record` 顶层 box 遍历 + 帧数/时长判断，screenrecord 空壳时 `_check_scrcpy()` 按默认参数复验（≥5 帧、≥2 s、≥1 关键帧）；`--scrcpy-test` 先停录再 join、`wm size` 提前到 start 前（6 s→6.00 s）；`cli_check` 端口仅纯数字才解析、`serial=None` 初始化、异常兜底写报告；adb 缺失不再崩溃。
- **`tests/test_mp4mux_smoothing.py`**：按新语义重写 5 项（样本不复制+CFR、已 CFR 不动、pad_to 只延长尾帧、非零 PTS 原点、音频轨保持），`unittest` 8/8 OK。
- **验证**：CLI 9 段 538/538（`temp/v117_tv/*.json`）；GUI 9 段 31/31；`--scrcpy-test 6 mp4` 6.00 s/69 帧/max_gap 0.09 s；隔离对照 errlines 0；真机 5 s 录制 5.1 s/11 帧/ffmpeg 0 错误。
- **未闭环**：电视约 18:15 起网络掉线（ping 不通），最后一次 exe 构建（含 `cli_check` 健壮性修复）未能在真机复跑 `--check --with-record`；恢复后补跑即可。未推 GitHub、未发 Release。
- **下一步**：见报告 §5（v1.18：设备列表页/文件管理独立页/存储健康与固件备份页/日志服务一键修复/录制增强/应用详情/系统工具集/工程拆分/CI；v1.19：真投屏 ffmpeg 管道解码/脚本/批量运维）。

## v1.17.0 本轮完成（2026-12-23，界面系统化 + 首页 P0）

- 设计令牌 + 公共组件：`PageHeader` / `add_page_header` / `EmptyState` / `CollapsibleSection` / `RingGauge` / `StatusChip`；`Card` 标题去蓝条改黑体层级；全局 QSS 新增 PageTitle / KVKey / KVVal / BigValue / TileButton / QuickTile / CollapseButton / AudioNotice / Banner[kind] 等。
- 新增「首页」（`HomePage`）：屏幕预览 + 四环（CPU / 内存 / 温度 / 存储）+ 设备摘要 10 行 + 5×2 快捷操作宫格；`NAV` 11 项首页置首，`goto_page()`、`_refresh_home()` 联动。
- 录制页：页头 + 左设置卡（高级项折叠）+ 右 `QSplitter`（状态 / 预览 / 历史）；应用管理：安装日志折叠 + `EmptyState`；远程控制：`FlatTabs` 4 页（遥控器 / 文件传输 / 显示与系统 / 自动化）；诊断采集：`FlatTabs` 6 页（实时日志 / 终端 / 会话与报告 / 应用调试 / 网络抓包 / 存储与固件）。
- 设备信息页：头卡（型号 + 制造商·Android·序列号 + 在线态 + 复制序列号）+ 4 组卡片（系统 / 硬件 / 存储与电池 / 网络与运行），值左对齐；Root 状态改 `tone` 属性着色。
- 截屏 / 扫描 / 性能 / 设置 / 关于统一页头；性能页把采样间隔、导出 CSV、悬浮窗、开始监控并入页头动作区。
- 布局修正：侧栏 11 项在 680 高窗口与底栏重叠 → 条目 42→36px、底栏 logo 44→36px、间距 8→6；首页 690 高下四环压住预览 → 预览 minH 190→120、四环 108→94、快捷按钮 54→46、摘要行距 7→6；折叠箭头 ▸/▾ 在雅黑为豆腐块 → 改用 ►/▼。
- 深色模式补齐：滚动区白底（QScrollArea 透明）、FlatTabs 基线白线（`setDrawBase(False)`）、危险按钮浅粉底、书签列表白底（复用 `HistoryList` 样式）、关于页链接深蓝（`on_theme_changed` 钩子）、状态胶囊 / Banner / 音频提示 / 快捷按钮改走主题 QSS 或深色映射；`_DARK_MAP` 增 #E2E8F0 / #C7D2E2 / #E8EEF6。
- `APP_VERSION` → 1.17.0。产物 `output/ADB_Screen_Tool_v1.17.0.exe`，58,230,889 字节，SHA-256 `7a910782a966b0a0510903c6322b53746c62b0149a848a47e75fc6b8682392a2`。

## v1.17.0 验证

- `python -m unittest tests.test_mp4mux_smoothing tests.test_app_filter -v` → 5/5 OK。
- 源码 `--render`：11 页 × 1080×690（`temp/v117d_690`）、1320×840（`temp/v117d_840`）、暗色 1080×690（`temp/v117d_dark`）；远程控制 4 个 Tab 与诊断采集 6 个 Tab 亮/暗均单独渲染（`temp/v117b_tabs`、`temp/v117b_tabs_dark`、`temp/v117d_tabs_dark`）；折叠展开态 `temp/v117e_expand`。
- exe 冒烟：`ADB_Screen_Tool_v1.17.0.exe --render temp/v117_exe_690 --size 1080x690`（11 页）、`--dark` 变体（11 页）、`--ffmpeg-test` [OK]。
- 未做：真机连接后的首页数据刷新、触控镜像、录屏等需要设备的验证；未推送 GitHub、未发 Release。
- 已知环境怪癖：offscreen 平台在「切换 Tab 后继续跑事件循环」或「展开折叠区后多轮 processEvents」时偶发无 traceback 退出（exit 1），与本次改动无关；渲染脚本用「一个进程一个 Tab / 展开后立即 grab」规避。

## 下一步

1. 真机（`192.168.76.145` 等）启动 exe 复核：首页四环/预览刷新、录制页折叠区、远程控制 4 Tab、诊断采集 6 Tab。
2. 确认无误后推 GitHub 并打 v1.17.0 Release（README 徽章/更新说明已同步）。
3. v1.18 P1 硬功能：设备列表页、文件管理独立页、存储健康/固件备份独立页、应用详情/权限、系统工具集。

## v1.16.0 本轮完成（历史）

- `src/mp4mux.py`：平滑补帧后按样本索引重新写入 `mdat`，重算视频与音频样本偏移；逐样本校验 spool 边界，不再错误要求样本引用长度等于暂存文件长度。
- `src/adbtool.py`：已安装应用增加名称/包名搜索、复选框、全选当前结果和批量卸载确认；每批最多 20 个且排除系统应用。前台 Activity、启动/强停、清除数据和 APK 导出集中到应用管理。
- 远程控制隐藏重复的“我的应用”卡片，增加设备亮度和屏幕方向快捷设置；应用操作统一放到应用管理页。
- 录制页提示当前是否静音；内部音频须主动开启并确认。录制历史从输出目录读取并按时间倒序显示。时长输入显示步进箭头并可用滚轮调整。
- 性能曲线纵轴刻度修正为底部 0、顶部上限；统一沿用简洁白卡片、浅色分隔和蓝色强调样式。
- `build.py` 从源码读取版本并生成带版本号的单文件；若目标名已存在，会递增 `_2` 等后缀，避免覆盖或打断正在使用的文件。本轮产物为 `output/ADB_Screen_Tool_v1.16.0_2.exe`，大小 58,235,324 字节，SHA-256 为 `16fb1651c7ead649f7221adb7d0f8f6ec2bf529baada05082a01f0f04b645bdc`。

## v1.16.0 已验证与未验证

- 新增 `tests/test_mp4mux_smoothing.py`，复现旧版 spool/smoothing 冲突并验证修复后的样本字节序列。
- 新增 `tests/test_app_filter.py`，覆盖包名/显示名大小写不敏感检索与空搜索。
- `python -m unittest tests.test_mp4mux_smoothing tests.test_app_filter -v` 本轮复核 5 项回归测试全部通过；PyInstaller 成功构建单文件；打包版 `--render` 离线启动并生成十个页面截图，退出码 0。当前虚拟环境没有 pytest 模块，故使用项目自带的 unittest 入口运行。
- 没有在手机上启动录像、采集声音或卸载应用；这些功能需由设备使用者在确认权限与操作目标后自行验证。内部音频受 Android 版本和厂商系统限制。
- 音频配置默认关闭。要录内部声音，录制页须选择 `scrcpy 内嵌` 并勾选“录制内部声音”；`screenrecord` 不支持内部音频。勾选后程序会将 `audio=true` 传给 scrcpy，并在握手/收流失败时报告不可用原因。本轮未在设备上验证，因此无法断言用户上次无声录制的具体原因。
- 本轮已确认 GitHub 分支 `codex/v1.16.0` 存在，已包含源码和文档改动；已开 Draft PR [#2](https://github.com/st800820/adb-screen-tool/pull/2)，未合并。尚未创建正式 Release。
- 本轮尝试检查设备时，随包 ADB 服务启动失败（`could not read ok from ADB Server`）；未查询设备系统版本，也未启动设备录制。

## 发布前后续

1. 修复或确认本机 ADB server 可正常启动后，检查测试手机 Android 版本；由用户在测试手机上勾选音频、选择 scrcpy 引擎、播放可公开测试音并录制一段，确认 MP4 中有音频轨且能听见。
2. 音频验证通过后，将当前候选版正式发布到 GitHub Release；若设备/系统不支持，则先明确兼容限制并更新说明，再决定是否合并 Draft PR 和正式发布。

## 接管与下一步（2026-12-23）

- 已对照参考程序「开心电视助手 9.3 极速版」完成差距梳理，详见 `docs/20261223_开心电视助手9.3对标与改进清单.md`。
- 结论：功能面已追平大半，主要差距在 ① 首页仪表盘缺失 ② 卡片标题/页头层级 ③ 录制/远控/诊断三页布局裁切与嵌套滚动 ④ 设备列表页、文件管理、分区挂载、系统装饰、默认桌面、ADB 服务管理等功能缺口。
- 建议 v1.17 先做 P0 界面系统化 + 首页；v1.18 补 P1 硬功能；v1.19 做真投屏/脚本扩展/工程拆分。
- 当前渲染基线截图在 `temp/cur_ui/`（`--render` 生成）。

## 环境

- 构建入口：`.venv/Scripts/python.exe build.py`
- 构建依赖：`temp/platform-tools/adb.exe`、`AdbWinApi.dll`、`AdbWinUsbApi.dll`、PySide6、PyInstaller、Pillow。
- Git 可执行文件（若需要）：`.tooling/mingit/cmd/git.exe`。不要把 GitHub Token 放进命令行、环境变量、源代码或文档。
- 输出目录：`output/`；构建过程在 `temp/`，避免清理含有用户文件的输出目录。
- v1.16.0 本轮产物大小：58,235,324 字节；SHA-256：`16fb1651c7ead649f7221adb7d0f8f6ec2bf529baada05082a01f0f04b645bdc`。
