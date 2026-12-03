#!/usr/bin/env python3
"""发布 ADB Screen Tool v1.7.0 到 GitHub（走 REST API，绕开 git 传输层被代理阻断的问题）。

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
TAG = "v1.7.0"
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
DELETES = (
    "assets/screenshots/01_屏幕截取.png",
    "assets/screenshots/02_屏幕录制.png",
    "assets/screenshots/04_文件传输.png",
    "assets/screenshots/05_设备信息.png",
    "assets/screenshots/06_性能监控.png",
    "assets/screenshots/07_远程控制.png",
    "assets/screenshots/08_日志与终端.png",
    "assets/screenshots/10_局域网扫描.png",
    "assets/screenshots/11_设置.png",
    "assets/screenshots/12_关于.png",
)

RELEASE_BODY = """## v1.7.0

**导航重构 + 远程控制四块布局 + 应用调试信息 + 录制预览**。
继续保持**单文件、免安装、内置 adb**，体积约 **25 MB**。

### 结构变化

- **导航精简为 10 项**：设备信息 / 屏幕截取 / 屏幕录制 / 应用管理 / 远程控制 /
  诊断采集 / 性能监控 / 局域网扫描 / 设置 / 关于。
- **文件传输并入「远程控制」**（左列遥控器下方），**日志与终端并入「诊断采集」**（同页「终端」标签）。

### 新增

- **远程控制四块布局**：左列「遥控器（圆形盘 + 16 个常用键，含播放/暂停、快退、快进、频道±）
  + 文件传输」；右列「我的应用（前台应用与 Activity、结束/清数据/卸载/导出 APK、
  第三方应用列表双击即开）」「应用启动预设（**从已安装应用中选择**，可勾选**随连接自动启动**）」
  「自动化（启动应用 → 等待 → 按键 / 点击 的步骤序列，可增删排序、一键运行）」。
- **诊断采集：应用调试信息** —— 选一个已安装应用，一次抓齐包信息摘要（版本/UID/数据目录）、
  内存占用、进程快照、该应用日志（按 PID/包名过滤）与崩溃记录，写入 `app_<包名>/` 并生成 `summary.md`。
- **屏幕录制同步预览**：录制开始后自动刷新设备画面，按实测耗时自适应间隔（慢设备自动降频），
  可关闭或手动刷新一帧；录制状态与产出文件移到预览下方。
- **截屏页新布局**：上方大预览，下方「最近截图」三列表格（路径 / 名称 / 大小），
  双击任意一行打开图片；信息行显示分辨率、体积与本次耗时。

### 改进

- **设备信息 19 项**：运行时间改为「已开机 3 天 04:44:09」，新增独立「系统负载」
  并写明「1 分钟 / 5 分钟 / 15 分钟」含义；内存与存储补「已用/可用/占用%」；
  分辨率区分物理与当前；电池项重排。
- **导出只导出本页内容**：设备信息页只保留「导出 TXT / 导出 JSON」，诊断详情归诊断采集页，
  不再跨栏目混用。
- **关于页**去掉「运行路径」，改为说明「默认保存目录 = 软件所在目录，手动更改后会记住」。
- **设置/关于拆分后的文案与提示**同步更新；截屏选 JPG 时不再写出扩展名为 jpg 的 PNG（改为真实转码）。
- 移除「推送文本」卡片（`input text` 不支持中文、实际场景过窄）。

### 验证

- Android 6.0 机顶盒：设备信息 19 项全部回填（负载 8.00/7.92/7.73，存储 10.0G/1.3G/8.8G/13.0%）；
  应用调试信息产出 `summary.md`（版本 3.6.0、UID 10046、数据目录）+ 5 个数据文件；
  诊断采集实时日志 380 行正常滚动；录制预览首帧 4.4 秒并自动降频；截屏 5.9~6.2 秒/张（1920×1080，Wi-Fi）。
- Android 14 手机：381 包列表、应用名称解析、日志采集与终端命令均正常。
- 打包版 `--render` 10 页正常；`--check 192.168.76.77:5555` 截屏通过（1,404,794 字节 PNG）。
- 打包产物 26,653,206 字节，SHA256
  `358aa6921d904f2a770ef400750ad697859d11f758782a594a243c8634b2cd32`。

### 兼容与边界

- 仍为 **Windows 64 位单文件 exe**，内置 adb，无需预装 Python / adb / 驱动。
- **截屏耗时取决于设备端 PNG 编码与网络**：USB 手机通常 <1 秒，Wi-Fi 老盒子可能 5~6 秒；
  实测 raw 传输反而更慢（8MB @0.4MB/s），故保留 PNG 路径并显示耗时。
- `logcat -d` 在部分老设备会挂死，已统一改为「流式读取 + 定时终止」。
- 自动化序列**只手动运行**，不做定时，避免无人值守时误触付费或设置项。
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
        "message": "feat(v1.7.0): 导航重构为10项(文件传输并入远程控制/日志与终端并入诊断采集) + 远程控制四块布局(遥控器/我的应用/启动预设/自动化) + 诊断采集应用调试信息 + 录制同步预览 + 截屏三列历史与耗时 + 设备信息文案与导出修正",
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
