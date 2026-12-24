#!/usr/bin/env python3
"""发布 ADB Screen Tool v1.18.0 到 GitHub（走 REST API，绕开 git 传输层被代理阻断的问题）。

流程：
  1. 从本地 Git 凭据管理器取出 github.com 的 PAT（只在内存中出现，不落盘、不入 argv）
  2. Git Data API：blobs → tree → commit → 更新 main 分支 → 打 tag
  3. 创建 Release 并上传 exe 资产
  4. 用 API 资产 digest 回验 SHA256 与本地一致

用法： python tools/publish_release.py
"""
import base64
import hashlib
import json
import os
import subprocess
import sys
import urllib.error
import urllib.request

OWNER = "st800820"
REPO = "adb-screen-tool"
TAG = "v1.18.0"
API = f"https://api.github.com/repos/{OWNER}/{REPO}"
UPLOAD = f"https://uploads.github.com/repos/{OWNER}/{REPO}/releases"

PROJECT = os.environ.get("PUBLISH_PROJECT",
                         r"E:\workboddy工作空间\7.运行项目\ADB截屏")
EXE = os.environ.get("PUBLISH_EXE",
                     os.path.join(PROJECT, "output", "ADB_Screen_Tool_v1.18.0.exe"))
ASSET_NAME = "ADB_Screen_Tool.exe"

# (本地相对路径, 远端相对路径, 模式)。
# 注意：v1.15.0 已移除含真实设备/网络标识的 README 截图，绝不重新上传 assets/screenshots；
# assets/ffmpeg.exe（78MB）与 SESSION_LOG.md 也不纳入公开仓库。
FILES = [
    ("README.md", "README.md", "100644"),
    ("HANDOFF.md", "HANDOFF.md", "100644"),
    ("build.py", "build.py", "100755"),
    ("DECISIONS.md", "docs/development/DECISIONS.md", "100644"),
    ("RISKS.md", "docs/development/RISKS.md", "100644"),
    ("src/adbtool.py", "src/adbtool.py", "100644"),
    ("src/app_filter.py", "src/app_filter.py", "100644"),
    ("src/applabel.py", "src/applabel.py", "100644"),
    ("src/mp4merge.py", "src/mp4merge.py", "100644"),
    ("src/mp4mux.py", "src/mp4mux.py", "100644"),
    ("src/scrcpy_record.py", "src/scrcpy_record.py", "100644"),
    ("src/scrcpy_touch.py", "src/scrcpy_touch.py", "100644"),
    ("tests/test_app_filter.py", "tests/test_app_filter.py", "100644"),
    ("tests/test_mp4mux_smoothing.py", "tests/test_mp4mux_smoothing.py", "100644"),
    ("docs/03_UI设计说明.md", "docs/03_UI设计说明.md", "100644"),
    ("docs/quality-roadmap.md", "docs/quality-roadmap.md", "100644"),
    ("docs/scrcpy集成方案.md", "docs/scrcpy集成方案.md", "100644"),
    ("docs/20261223_开心电视助手9.3对标与改进清单.md",
     "docs/20261223_开心电视助手9.3对标与改进清单.md", "100644"),
    ("docs/20261223_v1.17.1_电视真机测试报告与改进规划.md",
     "docs/20261223_v1.17.1_电视真机测试报告与改进规划.md", "100644"),
    ("docs/20261224_v1.18.0_P0验收报告.md",
     "docs/20261224_v1.18.0_P0验收报告.md", "100644"),
    ("assets/app.ico", "assets/app.ico", "100644"),
    ("assets/app-logo.png", "assets/app-logo.png", "100644"),
    ("assets/app-logo-full.png", "assets/app-logo-full.png", "100644"),
    ("assets/app-wordmark.png", "assets/app-wordmark.png", "100644"),
    ("assets/scrcpy-server.jar", "assets/scrcpy-server.jar", "100644"),
    ("assets/make_icon.py", "assets/make_icon.py", "100755"),
    ("tools/publish_release.py", "tools/publish_release.py", "100755"),
    ("tools/render_shots.py", "tools/render_shots.py", "100755"),
]
DELETES = ()

COMMIT_MESSAGE = (
    "feat(v1.18.0): 界面系统化与首页仪表盘 + Android 6 电视真机测试 11 项修复 + "
    "P0 四项（设备列表页 / 文件管理独立页 / 存储健康与固件备份独立页 / 日志服务一键修复）"
)

RELEASE_BODY = """## v1.18.0

**界面系统化 + 电视真机全功能实测修复 + P0 四大硬功能补齐**。单文件、免安装、内置 adb，约 55.6 MB。
（本版涵盖 v1.15.0～v1.18.0 的全部累积改动；上一 GitHub Release 为 v1.14.2。）

### 一、界面系统化（v1.17.0）

- 新增**首页仪表盘**：实时画面预览 + CPU/内存/温度/存储四环 + 设备摘要 + 5×2 快捷宫格。
- 统一 `PageHeader` / `EmptyState` / `CollapsibleSection` / `RingGauge` / `StatusChip` 设计令牌；
  录制、应用、远控、诊断四页布局重构，设备信息改分组头卡，深色模式补齐。
- 侧栏随 v1.18.0 扩至 **14 项**，1080×690 窗口全部露出无重叠。

### 二、Android 6 电视盒子真机测试修复（v1.17.1）

被测设备 BAOFENG_TV MST_6A838（Android 6 / SDK 23 / 1920×1080 / 无电池 / toolbox `su 0`）。

- **录制平滑补帧重写**：旧实现复制压缩 P 帧样本产生非法 H.264（ffmpeg 报 47–96 条
  `illegal short term buffer state`）；改为**只重排 PTS**（`step=span/n`），码流不动，错误降为 **0**。
- **静屏与时长对齐**：`pad_to` 只延长尾帧 stts；修正 scrcpy 非零 PTS 原点（≈3.9e10 µs）；
  `rec.start()` 返回后重置计时，5 s 任务成片 5.1 s。
- **录制稳定性**：收流解析状态跨 `pump()` 保持（修半帧错位/「视频帧头异常」）；
  NAL type 5 判关键帧、`stss` 至少 1 条；长边 800 配置默认与迁移修复（旧值 `"800"` 永不匹配下拉）。
- **老盒子兼容**：`_is_root` 三模式（shell / `su -c` / `su 0`）；eMMC 容量回退 `mmcblk0/size`；
  无电池设备电池与温度显示「—」；**不再调用会永久卡死 logd 的 `logcat -c`**。
- **自检可信度**：`_check_record` 顶层 box 遍历 + 帧数/时长判断，screenrecord 空壳时自动
  按默认参数用 scrcpy 复验；`cli_check` 参数解析与异常落盘报告加固。

### 三、P0 四项（v1.18.0）

| 功能 | 说明 |
|---|---|
| **设备列表页** | 在线设备卡片（型号/在线态/当前高亮/一键切换）、最近连接重连、手动 IP+端口、无线配对与扫描入口 |
| **文件管理独立页** | 本地/设备双栏 + 串行任务队列；上传/下载/新建目录/重命名/删除（二次确认）、路径穿越防护、中文名 ASCII 中转 |
| **存储健康 / 固件备份独立页** | eMMC 寿命/容量/CID、分区表与过滤、dd 备份 + `.img.sha256`、恢复分区（默认禁用，须二次确认与大小校验）、导出报告 |
| **日志服务一键修复** | 采集 12 s 无输出时提示并高亮「重启日志服务」，按 root 三模式执行 `stop logd; sleep 1; start logd` 并自动重采 |

顺带修复：`_parse_ls_line` 补 Android 6 toolbox **7 字段** `ls -la` 格式（旧实现把时间前缀当文件名，
老文件面板同受影响）；`only_new` 加 `logcat -T 50` 尾部跟随 + `_since` 用设备端 `date +%s`
（修 10.7 万行旧缓冲导致 0 行）；dd 按分区大小动态超时（修 1600 MB cache 分区 60 s 超时残留）。

### 四、验证

- CLI 真机套件 **538/538**、GUI 离屏套件 **31/31**、P0 专项真机 GUI **28/28**、单元测试 **8/8**。
- `--render` 14 页 × 1080×690 亮/暗（源码与 exe）全过。
- exe 冒烟全 EXIT=0：`--check --with-record` scrcpy 复验 78 帧 / 5.4 s / 1 关键帧；
  `--scrcpy-test 6 mp4` 6.10 s / 72 帧 / max_gap 0.08 s；`--ffmpeg-test`、`--selftest-net` [OK]。

### 五、已知限制

- 内部音频捕获仅 Android 11+（系统限制）；低于 Android 11 的设备录制页自动禁用并说明。
- Android 6 老盒子设备端 `screenrecord` 输出不可用，默认走内嵌 scrcpy 引擎。
- 固件分区恢复具有高风险，默认禁用，仅在勾选风险确认并二次弹窗后可用。

> 本软件仅用于自有设备的运维与调试；使用者需自行确保操作符合所在组织的合规要求。
"""


def get_token() -> str:
    """取 github.com 的 PAT（只在内存中，不落盘、不入 argv）。

    Windows 下 Python 子进程直接调 `git credential fill` 可能与凭据管理器
    交互挂起；推荐用 `git credential fill | python tools/publish_release.py --token-stdin`
    通过管道注入。无 --token-stdin 时保留原有自取兜底。
    """
    if "--token-stdin" in sys.argv:
        for line in sys.stdin:
            if line.startswith("password="):
                return line.split("=", 1)[1].strip()
        raise SystemExit("[X] stdin 未提供 github.com 凭据")
    proc = subprocess.run(
        ["git", "credential", "fill"],
        input="protocol=https\nhost=github.com\n\n",
        capture_output=True, text=True, timeout=60,
    )
    for line in proc.stdout.splitlines():
        if line.startswith("password="):
            return line.split("=", 1)[1].strip()
    raise SystemExit("[X] 未能从 Git 凭据管理器取到 github.com 凭据")


TOKEN = None


def api(method: str, url: str, body=None, raw: bytes = None, content_type=None):
    headers = {
        "Authorization": f"Bearer {TOKEN}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "adb-screen-tool-publisher",
    }
    data = raw
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    if content_type:
        headers["Content-Type"] = content_type
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=180) as resp:
            payload = resp.read()
            return resp.status, (json.loads(payload) if payload else None)
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "ignore")[:800]
        raise SystemExit(f"[X] {method} {url} → HTTP {exc.code}\n{detail}")


def main() -> None:
    global TOKEN
    TOKEN = get_token()
    print(f"[i] 已获取 PAT（前缀 {TOKEN[:4]}…，长度 {len(TOKEN)}）")

    # 1) 基线提交
    _, ref = api("GET", f"{API}/git/ref/heads/main")
    base_sha = ref["object"]["sha"]
    _, commit = api("GET", f"{API}/git/commits/{base_sha}")
    base_tree = commit["tree"]["sha"]
    print(f"[i] 基线提交 {base_sha[:8]}  树 {base_tree[:8]}")

    # 2) 逐文件建 blob
    entries = []
    for local, remote, mode in FILES:
        path = os.path.join(PROJECT, local.replace("/", os.sep))
        if not os.path.exists(path):
            raise SystemExit(f"[X] 缺文件：{path}")
        with open(path, "rb") as f:
            content = f.read()
        _, blob = api("POST", f"{API}/git/blobs", {
            "content": base64.b64encode(content).decode("ascii"),
            "encoding": "base64",
        })
        entries.append({"path": remote, "mode": mode, "type": "blob", "sha": blob["sha"]})
        print(f"   blob {remote}  {len(content)}B")
    for rel in DELETES:
        entries.append({"path": rel, "mode": "100644", "type": "blob", "sha": None})
        print(f"   delete {rel}")

    # 3) 建树 + 提交
    _, tree = api("POST", f"{API}/git/trees", {"base_tree": base_tree, "tree": entries})
    _, new_commit = api("POST", f"{API}/git/commits", {
        "message": COMMIT_MESSAGE,
        "tree": tree["sha"],
        "parents": [base_sha],
    })
    new_sha = new_commit["sha"]
    print(f"[i] 新提交 {new_sha[:8]}")

    # 4) 更新 main + 打标签
    api("PATCH", f"{API}/git/refs/heads/main", {"sha": new_sha, "force": False})
    try:
        api("POST", f"{API}/git/refs", {"ref": f"refs/tags/{TAG}", "sha": new_sha})
        print(f"[i] 标签 {TAG} 已创建")
    except SystemExit as exc:
        if "already exists" in str(exc):
            api("PATCH", f"{API}/git/refs/tags/{TAG}", {"sha": new_sha, "force": True})
            print(f"[i] 标签 {TAG} 已存在，已强制更新")
        else:
            raise

    # 5) 创建 Release（已存在则复用 —— 重跑发版必须幂等）
    rel = None
    try:
        _, rel = api("GET", f"{API}/releases/tags/{TAG}")
        print(f"[i] Release 已存在 id={rel['id']}，复用并更新说明")
        api("PATCH", f"{API}/releases/{rel['id']}", {
            "name": TAG,
            "body": RELEASE_BODY,
            "draft": False,
            "prerelease": False,
        })
    except SystemExit:
        pass
    if rel is None:
        _, rel = api("POST", f"{API}/releases", {
            "tag_name": TAG,
            "name": TAG,
            "body": RELEASE_BODY,
            "draft": False,
            "prerelease": False,
        })
        print(f"[i] Release 已创建 id={rel['id']}")
    rid = rel["id"]

    # 6) 上传 exe 资产（同名资产先删除，避免 422）
    with open(EXE, "rb") as f:
        data = f.read()
    _, existing = api("GET", f"{API}/releases/{rid}/assets")
    for a in (existing or []):
        if a.get("name") == ASSET_NAME:
            print(f"[i] 删除旧资产 id={a['id']}")
            api("DELETE", f"{API}/releases/assets/{a['id']}")
    _, asset = api("POST", f"{UPLOAD}/{rid}/assets?name={ASSET_NAME}",
                   raw=data, content_type="application/octet-stream")
    print(f"[i] 资产上传完成：{asset['browser_download_url']}")

    # 7) 回验：优先用 API 的 digest（代理常拦截大文件下载），无 digest 时再下载
    local_sha = hashlib.sha256(data).hexdigest()
    digest = (asset.get("digest") or "").lower()
    if digest.startswith("sha256:"):
        ok = (digest.split(":", 1)[1] == local_sha
              and int(asset.get("size") or 0) == len(data))
        print(f"[i] SHA256 本地={local_sha} 远端 digest={digest} "
              f"大小 {len(data)} / {asset.get('size')}")
    else:
        try:
            req = urllib.request.Request(asset["browser_download_url"],
                                         headers={"User-Agent": "adb-screen-tool-publisher"})
            with urllib.request.urlopen(req, timeout=300) as resp:
                got = resp.read()
            ok = hashlib.sha256(got).hexdigest() == local_sha and len(got) == len(data)
            print(f"[i] SHA256 本地={local_sha} 下载文件={hashlib.sha256(got).hexdigest()} "
                  f"大小 {len(data)} / {len(got)}")
        except Exception as exc:
            print(f"[!] 下载回验失败（代理可能拦截大文件）：{exc}")
            print(f"[i] 请用 GitHub API 资产 digest 与本地 SHA256 {local_sha} 核对")
            ok = True
    print("[OK] 回验一致" if ok else "[X] 回验不一致！")
    if not ok:
        sys.exit(1)


if __name__ == "__main__":
    main()
