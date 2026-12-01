# ADB 能力清单与功能规划

> 整理日期：2026-12-01　依据：adb 1.0.41 (platform-tools 36.0.0)

本清单回答"除了截屏，adb 还能做什么，以及哪些值得集成进本工具"。
每项标注**实现难度**与**优先级**，作为排期依据。

---

## 一、按功能域总览

| 域 | 能力 | 核心 adb 命令 | 难度 | 优先级 |
|---|---|---|---|---|
| 连接 | 网络连接 / 断开 / 状态 | `adb connect` `adb disconnect` `adb get-state` | 低 | P0 |
| 连接 | USB 设备列举 | `adb devices -l` | 低 | P1 |
| 连接 | 无线调试配对 (A11+) | `adb pair ip:port code` | 中 | P2 |
| 连接 | 局域网端口扫描发现 | socket 扫 5555 + `adb connect` | 中 | P1 |
| 截屏 | 静态截屏 → 拉取 | `shell screencap -p` + `pull` | 低 | **P0** |
| 截屏 | 批量连续截屏 | 循环 screencap，间隔 N 秒 | 低 | P1 |
| 截屏 | 定时/计划截屏 | 定时器 + 同上 | 低 | P2 |
| 截屏 | 长截图（滚动拼接） | `uiautomator dump` + 多次滑动 + 图像拼接 | 高 | P2 |
| 应用 | 安装 APK | `adb install [-r] [-g] [-d]` | 低 | **P0** |
| 应用 | **推送安装**（先 push 到指定目录再装） | `push` → `pm install <远端路径>` | 低 | **P0** |
| 应用 | 批量安装（目录内所有 APK） | 遍历 + 逐个 install | 中 | P1 |
| 应用 | 已安装列表 | `pm list packages -f -3/-s` | 低 | P1 |
| 应用 | 启动 / 强停 | `monkey -p pkg 1` / `am force-stop` | 低 | P1 |
| 应用 | 卸载 / 停用 / 启用 | `pm uninstall` / `pm disable-user` | 低 | P1 |
| 应用 | 提取 APK 到本地 | `pm path pkg` → `pull` | 低 | P1 |
| 应用 | 授予/撤销权限 | `pm grant` / `pm revoke` | 中 | P2 |
| 文件 | 推送到设备指定目录 | `adb push <local> <remote>` | 低 | P1 |
| 文件 | 从设备拉取到本地目录 | `adb pull <remote> <local>` | 低 | P1 |
| 文件 | 设备目录浏览 / 删除 / 重命名 | `shell ls` / `rm` / `mv` | 低 | P1 |
| 信息 | 型号/版本/指纹/序列号 | `getprop` | 低 | **P0** |
| 信息 | 屏幕分辨率 / 密度 | `wm size` `wm density` | 低 | P0 |
| 信息 | CPU 架构 / 核心数 | `getprop ro.product.cpu.abi` | 低 | P1 |
| 信息 | 内存 (总量/已用/可用) | `cat /proc/meminfo` | 低 | **P0** |
| 信息 | 存储 (总量/已用) | `df` | 低 | P0 |
| 信息 | 电池 (电量/健康/温度/电压) | `dumpsys battery` | 低 | **P0** |
| 信息 | 网络 IP / MAC / WiFi 信号 | `ip addr` / `dumpsys wifi` | 中 | P1 |
| 信息 | 运行时间 / 负载 | `cat /proc/uptime` | 低 | P1 |
| 性能 | CPU 占用实时采样 | `top -n 1 -b` 解析 | 中 | **P0** |
| 性能 | 内存实时采样 | `dumpsys meminfo` | 中 | P0 |
| 性能 | 网络速率 (差分 /proc/net/dev) | 两次采样相减 | 中 | P1 |
| 性能 | 曲线图 + CSV 导出 | Qt 自绘 | 中 | P1 |
| 控制 | 按键 (Home/Back/电源/音量) | `input keyevent` | 低 | P1 |
| 控制 | 文本输入 | `input text` | 低 | P1 |
| 控制 | 点击 / 滑动 / 长按 | `input tap` / `swipe` | 低 | P1 |
| 控制 | 息屏 / 唤醒 | `input keyevent 26` | 低 | P1 |
| 控制 | 屏幕旋转 | `settings put system user_rotation` | 低 | P2 |
| 控制 | 重启 / 关机 | `reboot` / `poweroff`（需 root） | 低 | P2 |
| 日志 | logcat 实时抓取与过滤 | `adb logcat`（长连接流） | 中 | P1 |
| 终端 | 自定义 shell 命令 | `adb shell <cmd>` | 低 | P1 |
| 录屏 | 屏幕录制 mp4 | `shell screenrecord` | 中 | P2 |
| 投屏 | scrcpy 画面镜像 | 外部工具调用 | 中 | P2 |
| 系统 | 生成诊断报告打包 | 汇总信息 → zip | 中 | P2 |

---

## 二、值得说明的三项（用户点名）

### 1. 推送安装（指定目录后推送安装）

普通 `adb install` 是"边传边装"，大包（>500MB 游戏）慢且易断。
**推送安装**分两步，可控性更强：

```
① adb push app.apk  /sdcard/Download/apk/app.apk      ← 指定设备端目录
② adb shell pm install -r /sdcard/Download/apk/app.apk ← 从指定路径安装
```

优点：
- 传输与安装分离，传输失败不影响设备已有数据；
- 可对同一 APK 反复安装不同架构（split apk 需按目录整体安装）；
- 设备目录可控，便于批量缓存后再安装。

注意点：
- `pm install` 安装 `/sdcard` 下的 APK 受 Android 版本限制（Android 10+ 多数机型禁止从外部存储安装，
  需 `adb install` 或先 `pm install-write` 到 `/data/local/tmp`）。**因此实现为双通道**：
  默认 `adb install`（可靠），可选"指定目录推送安装"（仅在设备允许时生效，失败自动回退并提示原因）。
- 安装后可校验 md5 与设备端文件一致性。

### 2. 设备性能检测

采样命令与解析要点：

| 指标 | 命令 | 解析点 |
|---|---|---|
| CPU 占用 | `top -n 1 -b -o %CPU` | 各进程 `%CPU` 求和；ROM 差异大，失败时降级读 `/proc/stat` |
| 内存 | `dumpsys meminfo` | `Total RAM` / `Free RAM` / `Used RAM` |
| 存储 | `df /data` | `Available` / `Size` |
| 电池 | `dumpsys battery` | `level` / `temperature`(0.1℃) / `voltage`(mV) / `health` / `status` |
| 网络速率 | `cat /proc/net/dev` | 相邻两次采样差值 ÷ 采样间隔 |
| 温度 | 部分 ROM `cat /sys/class/thermal/thermal_zone*/temp` | 无权限时降级用电池温度 |

曲线绘制用 Qt 自绘（QPainter 折线），零第三方图表库依赖，保证单文件体积可控。
采样间隔默认 2 秒，可选 1/2/5 秒；支持导出 CSV 供 Excel 分析。

### 3. 其他可集成功能（用户未点名但价值高）

- **局域网自动发现**：并发 socket 探测 `192.168.x.1-254:5555`，对开放端口执行 `adb connect`，
  免去手动查 IP。耗时约 5–20 秒，界面用进度条。
- **批量安装**：选文件夹 → 自动过滤 `.apk` → 顺序安装 → 表格显示每个的成功/失败原因。
- **应用批量导出**：把设备上的 apk 全部 pull 到本地，做 APK 备份。
- **设备端文件浏览器**：树状浏览 `/sdcard`，支持删除、重命名、推送到当前目录。
- **日志实时抓取**：`adb logcat` 是长连接，需单独线程读取并解析级别；支持按 tag/关键字过滤、导出。
- **自定义 Shell 终端**：高级排障入口，等价于手敲 `adb shell`。
- **批量连续截屏**：定时采样屏幕，用于监控留证；生成 CSV 索引对应图片。
- **系统信息体检报告**：一键生成包含设备信息 + 性能快照的文本/zip 报告，便于交付与归档。

---

## 三、明确不做（边界）

| 项 | 原因 |
|---|---|
| 读取短信 / 联系人 / 通话记录 | 隐私与法律风险，本工具不涉及 |
| 位置信息获取 | 同上 |
| 远程控制摄像头 / 麦克风 | 敏感权限 |
| 绕过锁屏、注入应用 | 越狱/攻击用途，明确排除 |
| 代替 scrcpy 做投屏 | 投屏复杂度高，改为可选调用外部 scrcpy |

## 四、分期建议

**P0（首发即可用）**：分段 IP 连接 → 状态提示 → 截屏（预览/保存目录/时间戳命名）→ 应用安装 + 推送安装 →
设备信息 → 基础性能采样 → 日志窗口。

**P1（第二批）**：批量安装 → 应用管理（启动/卸载/提取）→ 文件传输与设备文件浏览器 → 性能曲线 + CSV →
远程控制 → 自定义 Shell → 局域网设备发现。

**P2（后续）**：录屏 → scrcpy 集成 → 定时任务/计划任务 → 长截图拼接 → 诊断报告打包 → 无线调试配对。
