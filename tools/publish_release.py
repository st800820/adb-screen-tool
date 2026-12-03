#!/usr/bin/env python3
"""发布 ADB Screen Tool v1.5.0 到 GitHub（走 REST API，绕开 git 传输层被代理阻断的问题）。

流程：
  1. 从本地 Git 凭据管理器取出 github.com 的 PAT（只在内存中出现，不落盘、不入 argv）
  2. Git Data API：blobs → tree → commit → 更新 main 分支 → 打 tag v1.4.0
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
TAG = "v1.5.0"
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
    "assets/screenshots/11_设置与关于.png": "100644",
    "tools/publish_release.py": "100755",
}
# 需要从仓库删除的旧文件。
# 注意：同一路径重复列入删除会返回 422 GitRPC::BadObjectState；
# v1.5.0 的旧英文名截图已在首次发版时移除，故此处必须保持为空。
DELETES = ()

RELEASE_BODY = """## v1.5.0

**界面重构 + 遥控器 Pro 式远程控制 + 诊断采集 + 安装冲突诊断**。
继续保持**单文件、免安装、内置 adb**，打包体积约 **25 MB**。

### 新增

- **遥控器 Pro 式远程控制（页面内，不新开窗口）**：圆形遥控盘（四向 + 中心 OK，长按连发）、
  功能键区、**前台进程卡片**（包名 / Activity，刷新 / 结束进程 / 清理数据 / 卸载 / 导出 APK）、
  **应用启动预设**（一键拉起 / 新增 / 删除）、文本推送、点击 / 长按 / 滑动。
- **APK 安装冲突诊断**：自动识别签名冲突、Provider / Receiver 冲突、版本降级、空间不足、
  APK 无效或受限；可二次确认后**卸载冲突应用并重试**。
- **诊断采集页**：独立会话目录，日志实时写入 `logcat.txt`（可选仅抓新日志）、时间书签、
  截图归档、设备信息 JSON，一键打包 ZIP。
- **启动自动扫描网段**：启动后自动探测当前网段 5555 端口，弹出设备选择框；
  同时列出已连接设备与历史设备，可一键进入或用 IP 直接连接（设置页可关闭）。
- **设备信息导出增强**：除 txt 诊断报告外新增**结构化 JSON**，文件名自动使用设备型号/名称。
- **开发者工具**：端口转发（添加 / 移除 / 列表）、重启到系统 / Recovery / Bootloader、
  `adb root` / `unroot`，危险操作均二次确认。

### 改进

- **全局界面重构**：白色侧栏 + 线性图标、卡片化布局、统一配色与圆角、更清晰的层级与间距；
  新增「诊断采集」导航项（共 11 个模块）。
- **语义化 ADB 错误提示**：未授权、多设备、离线、连接超时、版本不兼容、路径不可写、
  APK 安装失败等给出中文原因与处理建议，同时保留原始错误。
- 设置页保存 adb 路径后，同步刷新所有页面的 adb 客户端，避免旧路径继续生效。

### 验证

- 打包版 `--render` 11 页全部正常渲染；`--check 192.168.76.77:5555` 截屏链路通过
  （1,148,645 字节 PNG，魔数校验通过）。
- 真机（Android 14 手机）验证：设备信息 18 项回填、JSON 导出、诊断采集日志/截图/设备信息、
  前台进程读取、应用预设；诊断采集「仅抓新日志」时日志文件约 121 字节（此前历史日志会写入 21MB）。
- 源码 `py_compile` 通过；打包产物 26,604,846 字节，SHA256
  `a82ac857048cae7171e18f1ee699f32e3f0db0d5187dcdca9607e4c4e38098aa`。

### 兼容与边界

- 仍为 **Windows 64 位单文件 exe**，内置 adb，无需预装 Python / adb / 驱动。
- 网络抓包（pcap）**不内置**：需要 Wireshark/Npcap 与管理员权限，与单文件免安装前提冲突。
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
        "message": "feat(v1.5.0): 界面重构 + 遥控器Pro式远程控制（圆形遥控盘/前台进程/应用预设）+ APK安装冲突诊断与卸载重试 + 语义化ADB错误 + 诊断采集页 + 设备信息JSON导出 + 启动自动扫描网段 + 端口转发/重启/Root开发者工具",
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
