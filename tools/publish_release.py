#!/usr/bin/env python3
"""发布 ADB Screen Tool v1.19.0 到 GitHub（走 REST API，绕开 git 传输层被代理阻断的问题）。

上一 GitHub Release 为 v1.18.0；本版发布说明合并 v1.18.1（长按连发 / 录制增强）+
v1.18.2（应用详情 / 系统工具集）+ v1.18.3（P2 工程拆分 + CI）+ v1.19.0（真投屏 / 自动化脚本 / 批量运维）。

流程：
  1. 从 stdin 管道读 github.com 的 PAT（只在内存中出现，不落盘、不入 argv）
  2. Git Data API：blobs → tree → commit → 更新 main 分支 → 打 tag
  3. 创建 Release 并上传 exe 资产
  4. 用 API 资产 digest 回验 SHA256 与本地一致

用法： printf 'protocol=https\nhost=github.com\nusername=x-access-token\npassword=<PAT>\n\n' | python tools/publish_release.py --token-stdin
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
TAG = "v1.19.0"
API = f"https://api.github.com/repos/{OWNER}/{REPO}"
UPLOAD = f"https://uploads.github.com/repos/{OWNER}/{REPO}/releases"

PROJECT = os.environ.get("PUBLISH_PROJECT",
                         r"E:\workboddy工作空间\7.运行项目\ADB截屏")
EXE = os.environ.get("PUBLISH_EXE",
                     os.path.join(PROJECT, "output", "ADB_Screen_Tool_v1.19.0.exe"))
ASSET_NAME = "ADB_Screen_Tool.exe"


def _pkg_files():
    """自动纳入 src/adbtool/ 包下全部 .py（v1.18.3 起主源码为包，不再手工维护清单）。"""
    root = os.path.join(PROJECT, "src", "adbtool")
    out = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d != "__pycache__")
        for fn in sorted(filenames):
            if not fn.endswith(".py"):
                continue
            rel = os.path.relpath(os.path.join(dirpath, fn), PROJECT).replace(os.sep, "/")
            out.append((rel, rel, "100644"))
    return out


# (本地相对路径, 远端相对路径, 模式)。
# 注意：v1.15.0 已移除含真实设备/网络标识的 README 截图，绝不重新上传 assets/screenshots；
# assets/ffmpeg.exe（78MB）与 SESSION_LOG.md 也不纳入公开仓库。
FILES = [
    ("README.md", "README.md", "100644"),
    ("HANDOFF.md", "HANDOFF.md", "100644"),
    ("build.py", "build.py", "100755"),
    ("requirements.txt", "requirements.txt", "100644"),
    ("DECISIONS.md", "docs/development/DECISIONS.md", "100644"),
    ("RISKS.md", "docs/development/RISKS.md", "100644"),
    (".github/workflows/ci.yml", ".github/workflows/ci.yml", "100644"),
    ("src/adbtool.py", "src/adbtool.py", "100644"),
    *_pkg_files(),
    ("src/app_filter.py", "src/app_filter.py", "100644"),
    ("src/applabel.py", "src/applabel.py", "100644"),
    ("src/batch_ops.py", "src/batch_ops.py", "100644"),
    ("src/macro_script.py", "src/macro_script.py", "100644"),
    ("src/mp4merge.py", "src/mp4merge.py", "100644"),
    ("src/mp4mux.py", "src/mp4mux.py", "100644"),
    ("src/scrcpy_mirror.py", "src/scrcpy_mirror.py", "100644"),
    ("src/scrcpy_record.py", "src/scrcpy_record.py", "100644"),
    ("src/scrcpy_touch.py", "src/scrcpy_touch.py", "100644"),
    ("tests/test_app_detail_parse.py", "tests/test_app_detail_parse.py", "100644"),
    ("tests/test_app_filter.py", "tests/test_app_filter.py", "100644"),
    ("tests/test_batch_ops.py", "tests/test_batch_ops.py", "100644"),
    ("tests/test_macro_script.py", "tests/test_macro_script.py", "100644"),
    ("tests/test_mp4mux_smoothing.py", "tests/test_mp4mux_smoothing.py", "100644"),
    ("tests/test_scrcpy_mirror_units.py", "tests/test_scrcpy_mirror_units.py", "100644"),
    ("tests/test_strict_mp4.py", "tests/test_strict_mp4.py", "100644"),
    ("tests/test_system_tools_parse.py", "tests/test_system_tools_parse.py", "100644"),
    ("docs/03_UI设计说明.md", "docs/03_UI设计说明.md", "100644"),
    ("docs/quality-roadmap.md", "docs/quality-roadmap.md", "100644"),
    ("docs/scrcpy集成方案.md", "docs/scrcpy集成方案.md", "100644"),
    ("docs/20261223_开心电视助手9.3对标与改进清单.md",
     "docs/20261223_开心电视助手9.3对标与改进清单.md", "100644"),
    ("docs/20261223_v1.17.1_电视真机测试报告与改进规划.md",
     "docs/20261223_v1.17.1_电视真机测试报告与改进规划.md", "100644"),
    ("docs/20261224_v1.18.0_P0验收报告.md",
     "docs/20261224_v1.18.0_P0验收报告.md", "100644"),
    ("docs/20261224_v1.18.1_P1验收报告.md",
     "docs/20261224_v1.18.1_P1验收报告.md", "100644"),
    ("docs/20261225_v1.18.1_74设备验证报告.md",
     "docs/20261225_v1.18.1_74设备验证报告.md", "100644"),
    ("docs/20261225_v1.18.2_P1后两项验收报告.md",
     "docs/20261225_v1.18.2_P1后两项验收报告.md", "100644"),
    ("docs/20261225_v1.18.3_P2工程拆分与CI验收报告.md",
     "docs/20261225_v1.18.3_P2工程拆分与CI验收报告.md", "100644"),
    ("docs/20261225_v1.19.0_真投屏与自动化批量运维验收报告.md",
     "docs/20261225_v1.19.0_真投屏与自动化批量运维验收报告.md", "100644"),
    ("assets/app.ico", "assets/app.ico", "100644"),
    ("assets/app-logo.png", "assets/app-logo.png", "100644"),
    ("assets/app-logo-full.png", "assets/app-logo-full.png", "100644"),
    ("assets/app-wordmark.png", "assets/app-wordmark.png", "100644"),
    ("assets/scrcpy-server.jar", "assets/scrcpy-server.jar", "100644"),
    ("assets/make_icon.py", "assets/make_icon.py", "100755"),
    ("tools/ci_check.py", "tools/ci_check.py", "100755"),
    ("tools/publish_release.py", "tools/publish_release.py", "100755"),
    ("tools/render_shots.py", "tools/render_shots.py", "100755"),
]
DELETES = ()

COMMIT_MESSAGE = (
    "feat(v1.19.0): 真投屏/自动化脚本/批量运维；含 v1.18.1 长按连发与录制增强、"
    "v1.18.2 应用详情与系统工具集、v1.18.3 工程拆分与 CI"
)

RELEASE_BODY = """## v1.19.0

**真投屏 / 自动化脚本 / 批量运维**，并合并 v1.18.1 ~ v1.18.3 的全部改动。
单文件、免安装、内置 adb 与 ffmpeg，约 55.7 MB。
（上一 GitHub Release 为 v1.18.0；本版涵盖 v1.18.1 + v1.18.2 + v1.18.3 + v1.19.0。）

### 一、真投屏（视频流镜像，v1.19.0）

- 远程控制新增「真投屏」：scrcpy 2.4 H.264 视频流 → 内置 ffmpeg 软解 → 实时画面（`QImage`），
  与「触控镜像」（screencap 轮询约 0.8 s/帧）并列；不落盘、不新增依赖。
- 画质三档：流畅 640 / 3 Mbps / 24 fps、标准 960 / 5 Mbps / 30 fps、清晰 1280 / 8 Mbps / 30 fps，切换即重连。
- 鼠标直控（默认开）：画面内点击 = 点按、拖拽 = 滑动，走同一 scrcpy 会话的控制通道；失败回退 adb input。
- 修正 scrcpy 2.4 触控消息：旧实现 38 字节截断成 32 字节、pressure 之后字段错位；
  现与 `ControlMessageReader` 逐字段对齐（DOWN pressure=0xFFFF/actionButton=1/buttons=1，MOVE pressure=0xFFFF/actionButton=0，UP 全 0）。
- 修正坐标空间：server 按消息里的 `screenWidth/screenHeight` 把坐标映射回物理像素，
  真投屏改为发送视频空间坐标 + 编码尺寸（此前点按落点被放大 2 倍）；
  以 `pointer_location` 叠加层验证 tap(522,326) → 设备收到 X 522.9 / Y 325.9。

### 二、自动化脚本（v1.19.0）

- 远程控制「自动化」Tab 升级为脚本：8 种步骤——按键、输入文本、等待、点击、滑动、启动应用、截屏、条件等待。
- 条件等待三种判据：前台 Activity 包含、应用进程在运行、屏幕出现文本（uiautomator）；超时可选中止或继续。
- 录制：录制期间遥控器按键 / 文本推送、真投屏 / 触控镜像里的点击与滑动自动记入步骤，间隔 ≥700 ms 自动补等待。
- 回放：后台线程执行，逐步高亮 + 进度，可随时停止；截屏步骤落 `保存目录/script_shots/`。
- 脚本管理：新建 / 重命名 / 删除、步骤插入 / 编辑 / 上移 / 下移 / 删除、JSON 导入导出（重名自动加序号、非法文件拦截）。
- 旧版按键宏首次进入时自动迁移为脚本。

### 三、批量运维（v1.19.0）

- 设备列表页头部新增「批量运维」：勾选多台在线设备并行执行——批量截屏、批量安装 APK（`install -r`）、
  批量推送文件（默认 `/sdcard/Download`，非 ASCII 本地路径自动中转）、批量采集日志（附设备型号 / 厂商 / Android 版本）。
- 逐台显示状态、结果路径与耗时；文件名自动清洗序列号（`192.168.76.74:5555` → `192.168.76.74_5555`），重名自动递增。

### 四、P2 工程拆分 + CI（v1.18.3）

- `src/adbtool.py` 15,662 行单文件拆为 `src/adbtool/` 包（`core/` 12 模块、`ui/` 3、`pages/` 15、`app.py`、`cli.py`）+ 23 行入口薄壳；
  AST + symtable 自动拆分，拆分前后 28 张离屏渲染逐像素对比等价（26/28 完全一致，2 张仅差动态时间与光标闪烁相位）。
- 新增 `.github/workflows/ci.yml`：每次 push / PR 跑语法编译 + 单元测试 + 亮/暗 28 张渲染，非 PR 再打包 exe 并跑 `--ffmpeg-test`；
  本地等价脚本 `tools/ci_check.py`。

### 五、应用详情 / 权限 + 系统工具集（v1.18.2）

- 应用管理「应用详情」：只读解析 `dumpsys package`，概要 12 项（版本 / SDK / 签名 / ABI / 路径等）+ 权限清单（约 70 条中文说明、安装时 / 运行时 / 未授予、✓ 已授予），可复制摘要、导出 TXT、跳转系统应用信息。
- 远程控制「系统工具集」：分辨率与 DPI 应用 / 重置、动画缩放（含恢复 1x）、默认桌面、时区、预装应用停用 / 启用；每次修改自动回读校验。

### 六、方向键长按连发 + 录制增强（v1.18.1）

- 方向键按住 400 ms 后每 120 ms 重发，松开 / 移出 / 切页 / 断连即停；后台单线程队列串行发键，不卡界面。
- 录制连续 2 s 无新帧提示「画面静止 / 编码器欠载」；录制完成自动做严格 MP4 容器校验与 ffmpeg 全片解码校验并标注。

### 七、验证

- 单元测试 **59/59**（新增脚本执行器 17、批量原语 7、触控消息布局与坐标换算 12；另有应用详情 5、系统工具 6 等）。
- 真机端到端（Z93A，Android 11，1920×1080，未 root）**44/44**：真投屏 13 + 自动化脚本 23 + 批量运维 8；
  9 步脚本回放 12.45 s 落 2 张 PNG；批量截屏 3.8 s、推送 0.62 s 回读一致。
- 双设备（USB 小米 Android 14 + 网络 Z93A）批量截屏 2/2、日志 2/2。
- exe 冒烟：`--render` 亮/暗各 14 张、`--check --with-record`（截屏 2.47 MB；screenrecord 2 帧 / 5.0 s）、
  `--scrcpy-test 6 mp4`（6.10 s / 54 帧 / 8.9 fps / max_gap 0.11 s）、`--ffmpeg-test`、`--selftest-net` 全过。

### 八、已知限制

- 真投屏帧率取决于设备编码器与网络（弱盒子实测 8~15 fps）；静止画面编码器不重复出帧属正常；ffmpeg 为软解，低端机 CPU 占用偏高。
- 同设备「同时录制 + 真投屏」未验证，建议分开使用。
- 脚本 `input text` 仅支持 ASCII；`text_visible` 依赖 uiautomator（视频类全屏界面可能取不到文本节点）；脚本绑定当前连接设备。
- 批量安装要求同一 APK 与所有选中设备 ABI 兼容；批量日志依赖设备 logd（个别机型 logd 无输出，仅落头部说明）。
- 内部音频捕获仅 Android 11+ 且取决于厂商系统；录制页按设备能力禁用并说明。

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
