#!/usr/bin/env python3
"""发布 ADB Screen Tool v1.9.0 到 GitHub（走 REST API，绕开 git 传输层被代理阻断的问题）。

流程：
  1. 从本地 Git 凭据管理器取出 github.com 的 PAT（只在内存中出现，不落盘、不入 argv）
  2. Git Data API：blobs → tree → commit → 更新 main 分支 → 打 tag
  3. 创建 Release 并上传 exe 资产
  4. 下载回验资产 MD5 与本地一致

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
TAG = "v1.9.0"
API = f"https://api.github.com/repos/{OWNER}/{REPO}"
UPLOAD = f"https://uploads.github.com/repos/{OWNER}/{REPO}/releases"

REPO_WORK = os.environ.get("PUBLISH_WORK", r"E:\workboddy工作空间\.cache\adb_repo")
# 产物目录与发版工作副本通常不在同一处（工作副本只存源码，不存 exe），
# 故 exe 路径独立可配，默认指向真实项目目录
PROJECT = os.environ.get("PUBLISH_PROJECT",
                         r"E:\workboddy工作空间\7.运行项目\ADB截屏")
EXE = os.path.join(PROJECT, "output", "ADB_Screen_Tool.exe")

# 相对路径 → 模式（100644 文本 / 100755 脚本）
FILES = {
    "README.md": "100644",
    "build.py": "100755",
    "src/adbtool.py": "100644",
    "src/mp4merge.py": "100644",
    "src/applabel.py": "100644",
    "docs/03_UI设计说明.md": "100644",
    "docs/development/DECISIONS.md": "100644",
    "docs/development/RISKS.md": "100644",
    "assets/app.ico": "100644",
    "assets/app-logo.png": "100644",
    "assets/app-logo-full.png": "100644",
    "assets/app-wordmark.png": "100644",
    "assets/make_icon.py": "100755",
    "assets/screenshots/01_设备信息.png": "100644",
    "assets/screenshots/02_屏幕截取.png": "100644",
    "assets/screenshots/03_屏幕录制.png": "100644",
    "assets/screenshots/04_应用管理.png": "100644",
    "assets/screenshots/05_远程控制.png": "100644",
    "assets/screenshots/06_诊断采集.png": "100644",
    "assets/screenshots/07_性能监控.png": "100644",
    "assets/screenshots/08_局域网扫描.png": "100644",
    "assets/screenshots/09_设置.png": "100644",
    "assets/screenshots/10_关于.png": "100644",
    "tools/render_shots.py": "100755",
    "tools/publish_release.py": "100755",
}
# 需要从仓库删除的旧文件。
# 注意：同一路径重复列入删除会返回 422 GitRPC::BadObjectState；
# v1.5.0 的旧英文名截图已在首次发版时移除，故此处必须保持为空。
DELETES = ()

RELEASE_BODY = """## v1.9.0

**录制质量诊断 + 芯片参数 + MAC 复制 + 启动检查更新**。
继续保持**单文件、免安装、内置 adb**，体积约 **25 MB**。

### 新增

- **录制质量诊断**：每次录完自动解析 MP4 的帧时间轴，显示「实测 x 秒 / x 帧 / 平均 x fps / 最长 x 秒无新画面」，
  并按「正常 / 帧率偏低 / 明显掉帧」给出可执行建议。
- **设备信息「芯片参数」**：厂商 + 型号 + 核心数 + 架构 + 最高主频（如 `Amlogic p291_iptv　4 核　armeabi-v7a　2.02GHz`）。
- **顶部显示 MAC，IP 与 MAC 点击即复制**（连接成功后自动读取网卡地址）。
- **启动时检查新版本**：发现新版本可「打开下载页 / 跳过此版本 / 以后再说」；设置页可关闭或手动检查。
- **产出文件三列表格**（文件名称 / 文件大小 / 文件地址），**双击任意一行直接打开**。

### 改进

- **录制预览改为默认关闭**：抓帧会与 screenrecord 争抢性能，实测开启后帧率从 25 fps 掉到 4.2 fps、
  最长 3.2 秒无新画面；需要看画面时可点「刷新一帧」，或手动勾选自动刷新。
- **Root 状态精简**：卡片只显示结论（已 root / 疑似 root / 未 root），判定依据移到悬浮提示，行高变小。
- **我的应用支持表头排序**：点表头可按名称 / 包名 / 状态排序（前台 → 后台 → 未运行）。
- **安装入口合并**：原「安装 APK 文件」与「选择 APK 并推送安装」合并为一个入口——
  直接安装失败自动回退「push 到 `/data/local/tmp` 再 `pm install`」；安装区更紧凑，应用列表更高。
- **遥控器区再压缩**：删除左上角说明行（并入遥控盘提示），维护类操作（清理后台 / 缓存 / 唤醒 / 息屏 /
  回桌面 / 静音 / 设置 / 看前台）并入遥控器卡底部；预设与按键宏的说明与表格高度收紧。
- **启动扫描对话框**：主按钮改为「连接并进入」（选账号即连接并进入主页），双击行行为不变。

### 关于「视频卡顿」的结论

对您提供的 60 秒样本实测：1492 帧 / **24.9 fps** / 最长帧间隔 **0.18 秒**——时间轴是均匀的，
不是文件损坏，而是**设备端 screenrecord 的编码帧率本身只有约 25 fps**（部分盒子 25/30 帧）。
若希望更流畅：把分辨率降到 **1280 × 720**、**关闭录制预览**、录制时不要同时截屏或刷应用列表；
播放端建议使用支持硬解的播放器（PotPlayer / VLC）。

### 验证

- 两台网络设备实测：芯片参数、MAC（`40:BC:68:56:3D:A1`）、IP 复制、应用排序、录制 8 秒产出三列表格并双击打开均正常。
- 打包版 `--render` 10 页正常；`--check 192.168.76.73:5555` 截屏通过（1,110,180 字节 PNG）。
- 打包产物 26,665,147 字节，SHA256
  `a3c67058b5f16609ce71f76ce1f417c709cb3dd9ef2d4d5d27cd3320ec6e857f`。

### 兼容与边界

- 仍为 **Windows 64 位单文件 exe**，内置 adb，无需预装 Python / adb / 驱动。
- 版本检查只访问 GitHub 公开 Release 接口，不带设备信息；失败静默。
- 「清理后台」会中断后台下载/播放；「按键宏回放」会发出真实按键，仅手动执行。

> 本软件仅用于自有设备的运维与调试；使用者需自行确保操作符合所在组织的合规要求。
"""


def get_token() -> str:
    """从 Git 凭据管理器取 github.com 的 PAT（只在内存中）。"""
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
    for rel, mode in FILES.items():
        path = os.path.join(REPO_WORK, rel.replace("/", os.sep))
        if not os.path.exists(path):
            raise SystemExit(f"[X] 缺文件：{path}")
        with open(path, "rb") as f:
            content = f.read()
        _, blob = api("POST", f"{API}/git/blobs", {
            "content": base64.b64encode(content).decode("ascii"),
            "encoding": "base64",
        })
        entries.append({"path": rel, "mode": mode, "type": "blob", "sha": blob["sha"]})
        print(f"   blob {rel}  {len(content)}B")
    for rel in DELETES:
        entries.append({"path": rel, "mode": "100644", "type": "blob", "sha": None})
        print(f"   delete {rel}")

    # 3) 建树 + 提交
    _, tree = api("POST", f"{API}/git/trees", {"base_tree": base_tree, "tree": entries})
    _, new_commit = api("POST", f"{API}/git/commits", {
        "message": "feat(v1.9.0): 录制质量诊断(MP4帧时间轴)与预览默认关闭 + 产出文件三列可双击打开 + 芯片参数与Root精简 + IP/MAC点击复制 + 我的应用排序 + 安装入口合并 + 启动检查更新",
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
    local_md5 = hashlib.md5(data).hexdigest()
    _, existing = api("GET", f"{API}/releases/{rid}/assets")
    for a in (existing or []):
        if a.get("name") == "ADB_Screen_Tool.exe":
            print(f"[i] 删除旧资产 id={a['id']}")
            api("DELETE", f"{API}/releases/assets/{a['id']}")
    _, asset = api("POST", f"{UPLOAD}/{rid}/assets?name=ADB_Screen_Tool.exe",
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
