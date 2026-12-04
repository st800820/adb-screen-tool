# HANDOFF —— ADB Screen Tool 当前维护说明

> 版本：v1.15.0（本地候选版本；发布前需完成构建和设备端录像复核）
> 仓库：https://github.com/st800820/adb-screen-tool
> 质量目标：好看、好用、稳定

## 当前产品结构

Windows 单文件 PySide6 桌面工具，包含设备信息、截屏、录屏、应用管理、远程控制、诊断、性能、局域网扫描、设置和关于十个模块。录屏默认使用 scrcpy 内嵌服务，screenrecord 保留为兼容选择；内部音频要求 Android 11+ 且可能受厂商 ROM 限制。

## v1.15.0 本地改进

- `src/mp4mux.py`：H.264/AAC 样本写入磁盘临时 spool，时间戳与样本偏移留在内存；MP4 先写同目录临时文件再原子替换；超过 4 GiB 时使用扩展 `mdat` 和 `co64`；`mdhd` 时长字段改为 64 位。
- `src/scrcpy_record.py`：muxer spool 放在输出目录旁；停止时明确关闭临时样本文件。
- `src/adbtool.py`：faststart 重封装在后台完成，首次物化 ffmpeg 不阻塞界面；文件整理期间锁定列表，结束后刷新大小并再显示完成状态；优化失败保留原文件并提示。
- 录制页说明缩短，突出完成时序；应用内个人邮箱替换为 GitHub Issues；README 和截图更新为 scrcpy 当前行为和无设备演示状态。

## 后续路线

1. 设备端复核：手动停止、定时停止、Android 11+ 音频、长录制、拔线/进程异常、磁盘写入不足和 ffmpeg 缺失。
2. 界面：优先录制页和远程控制页的分组、空状态、操作风险提示及窄窗口/缩放适配，再统一其余八页。
3. 工程：逐步拆出录制业务与共享 UI 组件；保持一次改动范围可审查，不整体重写。
4. 文档和发布：保持版本、README、UI 规格、截图、构建产物和 GitHub Release 同步。

## 本机环境与限制

- 项目内 MinGit：`.tooling/mingit/cmd/git.exe`。
- 当前工作区 `.git` 元数据只读且 GitHub Git 传输被重置；通过已连接的 GitHub API 写源码分支。不要把 PAT 放进命令行、环境变量、仓库或日志。
- Windows 单文件构建入口：`python build.py`。需要 `temp/platform-tools/adb.exe`、`AdbWinApi.dll`、`AdbWinUsbApi.dll`，以及 Python 依赖 PySide6-Essentials、PyInstaller、Pillow；构建产物在 `output/ADB_Screen_Tool.exe`。
- 公布 exe 前核对 SHA-256、版本、文件大小和 Release 资产；设备实测未完成时不得宣称录制全场景通过。
