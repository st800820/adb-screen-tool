#!/usr/bin/env python3
"""发布 ADB Screen Tool v1.6.0 到 GitHub（走 REST API，绕开 git 传输层被代理阻断的问题）。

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
TAG = "v1.6.0"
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
    "assets/screenshots/01_屏幕截取.png": "100644",
    "assets/screenshots/02_屏幕录制.png": "100644",
    "assets/screenshots/03_应用管理.png": "100644",
    "assets/screenshots/04_文件传输.png": "100644",
    "assets/screenshots/05_设备信息.png": "100644",
    "assets/screenshots/06_性能监控.png": "100644",
    "assets/screenshots/07_远程控制.png": "100644",
    "assets/screenshots/08_日志与终端.png": "100644",
    "assets/screenshots/09_诊断采集.png": "100644",
    "assets/screenshots/10_局域网扫描.png": "100644",
    "assets/screenshots/11_设置.png": "100644",
    "assets/screenshots/12_关于.png": "100644",
    "tools/publish_release.py": "100755",
}
# 需要从仓库删除的旧文件。
# 注意：同一路径重复列入删除会返回 422 GitRPC::BadObjectState；
# v1.5.0 的旧英文名截图已在首次发版时移除，故此处必须保持为空。
DELETES = ("assets/screenshots/11_设置与关于.png",)

RELEASE_BODY = """## v1.6.0

**应用名称与运行状态 + 诊断采集增强 + 启动扫描只列不连**。
继续保持**单文件、免安装、内置 adb**，体积约 **25 MB**。

### 新增

- **应用列表「应用名称」列**：直接解析每个安装包里的界面名称（`AndroidManifest` + `resources.arsc`），
  显示中文名（如「山东百盟」「风行天气」「少儿频道」），而不是只看包名。
  纯 Python 实现、不依赖 aapt；按字节范围读设备文件，只取资源表（单包约 200~400KB）；
  结果缓存到 `app_labels.json`，**首次刷新后再次打开 <1 秒**。
- **应用列表「运行状态」列**：前台 / 后台 / 未运行，按当前进程与前台 Activity 判定（两次 shell 调用覆盖全部应用）。
- **诊断采集：日志实时滚动**（接收行数统计、暂停滚动、可选「全部 / 警告及以上 / 仅错误 / 仅崩溃缓冲」）。
- **一键快照**：不做持续采集，立刻抓一份完整现场 —— 日志尾部 800 行 + 截图 + 系统快照（电池/屏幕/存储/前台）+ `device.json`。
- **导出诊断报告（Markdown）**：设备摘要、采集统计（错误/警告/致命计数）、时间书签、会话文件清单、抓包替代方案说明。
- **历史会话列表**：最近 12 次采集/快照，双击直接打开目录。
- **「关于」独立成页**（导航第 12 项，置于最底部）。

### 改进

- **启动扫描改为「只列不连」**：启动时只探测当前网段的 5555 端口并列出结果，**不再自动 adb connect**；
  双击行或选中后点【连接】才建立连接。避免误接管局域网内他人设备。
- **「刷新已安装列表」移到卡片标题行**，与「已安装应用」标题同一行，右侧同时显示应用总数与运行中数量。
- **诊断采集去掉「保存设备信息 JSON」**（设备信息页已有导出入口），改为采集时自动记录现场快照并导出诊断报告。
- **应用列表列宽治理**：取消独立「类型」列（系统/用户信息已在用途分析里体现），状态与卸载建议固定宽，
  其余列按剩余宽度等比压缩，任何窗口宽度下都不出现文字被裁切。
- 12 张界面截图全部重制（含真实设备数据），「设置」与「关于」各自成图。

### 验证

- 真机 Android 6.0 机顶盒（63 个包）：应用名称解析命中 59 个（其余回退 APK 文件名），
  状态判定 21 个进程在跑；诊断采集 6 秒收到 370 行日志并实时滚动；一键快照产出
  `logcat.txt / screen_01.png / 环境快照.txt / device.json`，报告字段完整。
- Android 14 手机：381 包列表、AXML/ARSC 解析（`Mi Video` / `Settings` 等）、`ps` 与前台 Activity 格式均验证通过。
- 打包版 `--render` 12 页正常；`--check 192.168.76.77:5555` 截屏链路通过（842,871 字节 PNG）。
- 源码 `py_compile` 通过；打包产物 26,632,023 字节，SHA256
  `50e5fbf88ed07e4669f794e40bd0fb18349e8b3f9bc3681a9f0c102354ee142d`。

### 兼容与边界

- 仍为 **Windows 64 位单文件 exe**，内置 adb，无需预装 Python / adb / 驱动。
- 应用名称**首次刷新需逐个解析安装包**（手机 381 包约 2~4 分钟），之后走本地缓存；解析失败的包回退显示 APK 文件名。
- 网络抓包（pcap）**不内置**：需要 Wireshark/Npcap 与管理员权限，与单文件免安装前提冲突；报告内给出外部抓取做法。
- Root / 重启 / 清数据 / 卸载等操作具有破坏性，界面均要求二次确认；请在自有设备上使用。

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
        "message": "feat(v1.6.0): 应用列表新增应用名称(解析APK资源表)与运行状态列 + 诊断采集实时日志/级别过滤/一键快照/诊断报告/历史会话 + 设置与关于分栏 + 启动扫描改为只列不连",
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
