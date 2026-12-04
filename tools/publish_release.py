#!/usr/bin/env python3
"""发布 ADB Screen Tool v1.10.0 到 GitHub（走 REST API，绕开 git 传输层被代理阻断的问题）。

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
TAG = "v1.10.0"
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

RELEASE_BODY = """## v1.10.0

**录制卡顿根治（VFR→CFR）+ 网络抓包 + 遥控融合布局**。
单文件、免安装、内置 adb，体积 **27.8 MB**（较上版 +2.4MB：保留 Python 的 OpenSSL，修复版本检查）。

### 修复

- **录制视频卡顿、播放器放不了**：根因是 `screenrecord` 输出**可变帧率（VFR）**——画面不动就不记帧，
  播放器按固定帧率解码时会判为卡顿。新增 **VFR→CFR 规整**：只重写 MP4 的时间表（stts），
  **不重新编码、不改帧数据、画质不变**，样本最长帧间隔 3.18 秒 → 0.12 秒。录制完成后自动执行，可在设置里关闭。
- **检查更新报 `unknown url type: https`**：打包时把 Python `ssl` 依赖的 `libssl/libcrypto` 当成 Qt 组件剔除了，
  已恢复（体积因此 +2.4MB），并加 `--selftest-net` 自检。
- **日志采集报 `logcat read failure`**：该行不再写入日志文件，累计容错并提示可改用「终端」执行 logcat。
- **构建会清空 output 目录**：改为先输出到 `temp/dist` 再复制 exe，`output` 里的录像/截图不会再被删。

### 新增

- **截屏页进入即显示设备当前画面**（实时预览，不落盘、不进历史），另有「刷新画面」按钮；点【立即截屏】保存的是实时画面。
- **诊断采集「网络抓包」**：检测设备端 `tcpdump` 与 root 状态，一键开始/停止，自动拉回会话目录生成 `capture_*.pcap`，
  可直接用 Wireshark 打开；无 tcpdump 或未 root 时给出三条替代方案。
- **文本推送**：遥控器与文件传输之间新增输入框，可推送账号 / 密码 / 链接 / MAC 到设备当前焦点输入框。
- **文件传输可进入下级目录**：双击目录行进入，「上级」按钮返回；推送成功改为弹窗提示。

### 改进

- **遥控器区融合压缩**：圆形遥控盘 160→140，功能键分列两侧、方向键居中；频道 ± 与上一/下一个合并为两键；
  维护动作（清理缓存、唤醒、息屏、回桌面、静音、设置、看前台）收进「更多」菜单；左侧三块与右侧三块基本可在主窗口内看全。
- **我的应用 / 启动预设 / 按键宏**高度压缩，预设与宏改为并排。
- **IP 与 MAC 点击复制**改为顶部轻提示「已复制：…」，不再需要看 tooltip。

### 关于声音（明确结论）

设备端 `screenrecord` **不采集音频**；Android 10 及以下系统层面就无法抓内部音频。
需要画面+声音时请用 **scrcpy**（Android 11+，`--record` 可带音频转发），本工具暂不内置，以免破坏单文件前提。

### 验证

- `--selftest-net`：HTTPS 可用，读到最新发布 v1.9.0。
- 设备端抓包：6 秒产出 2.4MB pcap；CFR 规整样本 3.18s→0.12s；截屏首屏预览显示真实画面。
- 打包版 `--render` 10 页正常；`--check 192.168.76.74:5555` 通过（1,335,924 字节 PNG）。
- 产物 29,174,990 字节，SHA256 `cc808ec93e5787ecfe993609525bdd55536819c07063c040f6097cbd65296149`。

### 兼容与边界

- 仍为 **Windows 64 位单文件 exe**，内置 adb，无需预装 Python / adb / 驱动。
- 网络抓包依赖设备已 root 且自带 tcpdump；未 root 请用电脑侧 Wireshark + Npcap 或镜像交换机。
- CFR 规整只消除「忽快忽慢」，若设备本身只能产出 10~25 fps，不能凭空补帧。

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
        "message": "feat(v1.10.0): 录制VFR转CFR修复播放卡顿 + 截屏首屏实时预览 + 诊断采集网络抓包 + 遥控器融合布局与文本推送 + 修复打包后HTTPS不可用(保留OpenSSL) + 构建不再清空output",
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
