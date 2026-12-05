# HANDOFF — ADB Screen Tool

> 当前版本：v1.16.0（候选版；源码已推送到 `codex/v1.16.0`，设备端音频复核后再发正式 Release）  
> 仓库：https://github.com/st800820/adb-screen-tool  
> 产品目标：好看、好用、稳定

## 本轮完成

- `src/mp4mux.py`：平滑补帧后按样本索引重新写入 `mdat`，重算视频与音频样本偏移；逐样本校验 spool 边界，不再错误要求样本引用长度等于暂存文件长度。
- `src/adbtool.py`：已安装应用增加名称/包名搜索、复选框、全选当前结果和批量卸载确认；每批最多 20 个且排除系统应用。前台 Activity、启动/强停、清除数据和 APK 导出集中到应用管理。
- 远程控制隐藏重复的“我的应用”卡片，增加设备亮度和屏幕方向快捷设置；应用操作统一放到应用管理页。
- 录制页提示当前是否静音；内部音频须主动开启并确认。录制历史从输出目录读取并按时间倒序显示。时长输入显示步进箭头并可用滚轮调整。
- 性能曲线纵轴刻度修正为底部 0、顶部上限；统一沿用简洁白卡片、浅色分隔和蓝色强调样式。
- `build.py` 从源码读取版本并生成带版本号的单文件；若目标名已存在，会递增 `_2` 等后缀，避免覆盖或打断正在使用的文件。本轮产物为 `output/ADB_Screen_Tool_v1.16.0_2.exe`，大小 58,235,324 字节，SHA-256 为 `16fb1651c7ead649f7221adb7d0f8f6ec2bf529baada05082a01f0f04b645bdc`。

## 已验证与未验证

- 新增 `tests/test_mp4mux_smoothing.py`，复现旧版 spool/smoothing 冲突并验证修复后的样本字节序列。
- 新增 `tests/test_app_filter.py`，覆盖包名/显示名大小写不敏感检索与空搜索。
- `python -m unittest tests.test_mp4mux_smoothing tests.test_app_filter -v` 本轮复核 5 项回归测试全部通过；PyInstaller 成功构建单文件；打包版 `--render` 离线启动并生成十个页面截图，退出码 0。当前虚拟环境没有 pytest 模块，故使用项目自带的 unittest 入口运行。
- 没有在手机上启动录像、采集声音或卸载应用；这些功能需由设备使用者在确认权限与操作目标后自行验证。内部音频受 Android 版本和厂商系统限制。
- 音频配置默认关闭。要录内部声音，录制页须选择 `scrcpy 内嵌` 并勾选“录制内部声音”；`screenrecord` 不支持内部音频。勾选后程序会将 `audio=true` 传给 scrcpy，并在握手/收流失败时报告不可用原因。本轮未在设备上验证，因此无法断言用户上次无声录制的具体原因。
- 本轮已确认 GitHub 分支 `codex/v1.16.0` 存在，含 15 个提交、12 个文件变更；已开 Draft PR [#2](https://github.com/st800820/adb-screen-tool/pull/2)，未合并。尚未创建正式 Release。
- 本轮尝试检查设备时，随包 ADB 服务启动失败（`could not read ok from ADB Server`）；未查询设备系统版本，也未启动设备录制。

## 发布前后续

1. 修复或确认本机 ADB server 可正常启动后，检查测试手机 Android 版本；由用户在测试手机上勾选音频、选择 scrcpy 引擎、播放可公开测试音并录制一段，确认 MP4 中有音频轨且能听见。
2. 音频验证通过后，将当前候选版正式发布到 GitHub Release；若设备/系统不支持，则先明确兼容限制并更新说明，再决定是否合并 Draft PR 和正式发布。

## 环境

- 构建入口：`.venv/Scripts/python.exe build.py`
- 构建依赖：`temp/platform-tools/adb.exe`、`AdbWinApi.dll`、`AdbWinUsbApi.dll`、PySide6、PyInstaller、Pillow。
- Git 可执行文件（若需要）：`.tooling/mingit/cmd/git.exe`。不要把 GitHub Token 放进命令行、环境变量、源代码或文档。
- 输出目录：`output/`；构建过程在 `temp/`，避免清理含有用户文件的输出目录。
- v1.16.0 本轮产物大小：58,235,324 字节；SHA-256：`16fb1651c7ead649f7221adb7d0f8f6ec2bf529baada05082a01f0f04b645bdc`。

