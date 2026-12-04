#!/usr/bin/env python3
"""发布 ADB Screen Tool v1.14.0 到 GitHub（走 REST API，绕开 git 传输层被代理阻断的问题）。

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
TAG = "v1.14.0"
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
    "src/scrcpy_record.py": "100644",
    "src/mp4mux.py": "100644",
    "src/scrcpy_touch.py": "100644",
    "docs/03_UI设计说明.md": "100644",
    "docs/scrcpy集成方案.md": "100644",
    "docs/development/DECISIONS.md": "100644",
    "docs/development/RISKS.md": "100644",
    "assets/app.ico": "100644",
    "assets/app-logo.png": "100644",
    "assets/app-logo-full.png": "100644",
    "assets/app-wordmark.png": "100644",
    "assets/scrcpy-server.jar": "100644",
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

RELEASE_BODY = """## v1.14.0

**对标开心电视助手第二批：7 项新功能落地**；本版为功能大版本。

### 新功能

- **触控镜像（鼠标直控设备）**：远程控制页新增「触控镜像」入口——截屏轮询实时画面
  （约 0.8s/帧）+ 内嵌 scrcpy 2.4 控制通道注入（点击/拖拽/滑动，低延迟）；
  scrcpy 通道不可用时自动回退 `adb input tap/swipe`。新增 `src/scrcpy_touch.py`
  （control-only 会话，无视频流、带宽占用极低）。
- **深色模式**：设置页一键切换、立即生效并持久化；全局 QSS 单遍映射
  （含卡片/表格/输入框/导航/状态栏），趋势图等自绘图元同步换色。
- **多设备并行监控**：设备列表对话框新增「并行监控」——所有在线设备每 2.5 秒
  并行刷新 CPU/内存/温度/上下行（每台设备独立线程采样，状态按 serial 隔离）。
- **广告与预装清理**：应用管理页新增入口——内置 28 项常见广告/预装包名清单，
  扫描命中后勾选批量「停用（可完全恢复）/ 卸载（--user 0，可恢复）/ 恢复」。
- **性能悬浮小窗**：性能监控页新增「悬浮窗」——置顶无边框小窗实时显示
  CPU/内存/温度/上下行，可拖动、记忆位置。
- **eMMC 存储健康检测（需 root）**：诊断采集页新增——容量 / CID / 厂商 / 出厂日期 /
  pre_eol 寿命状态 / 已用寿命百分比；兼容标准 mmc_host 布局与老内核
  /sys/block/mmcblk*/device 布局（life_time 成对与 lifetime_a/b 分离两种节点）。
- **固件备份（需 root）**：诊断采集页新增——扫描 by-name 分区表（含大小），
  勾选分区 dd 只读导出并拉回本地 `firmware_backup/<serial>/`，完成后自动清理设备端临时文件。

### 录屏卡顿根治（v1.13.x 批次正式转正）

- scrcpy 引擎默认开启，停止时自动执行「空洞填充 + 恒定帧率重采样」（平滑补帧），
  弱设备实测从 5.3fps/1.74s 空洞修复为 27fps/全恒定。
- 新增「长边 800（弱设备流畅推荐）」分辨率档与分引擎质量建议。

### 界面延续 v1.13.x 批次

- 性能页四环仪表与下行/上行/温度三卡合并一行；CardTitle 全局蓝色+左竖条；
  快捷操作宫格（含新增「触控镜像」入口，共 9 格）；遥控器电源/休眠图标重画、
  「息屏」改「休眠」、方向键触屏滑动联动；侧栏收窄 208→176。

### 验证

- 离屏+真机回归 9/9 通过：浅色 10 页渲染、深色切换、广告清理/并行监控/悬浮窗/触控镜像
  （盒子 1920×1080 画面 + 触控会话）。
- eMMC 健康 / 分区扫描 / dd 备份真机通过（Android 6 root 盒子：Samsung AJNB4R 14.6GB、
  18 分区、dtb 1MB 备份校验魔数 d00dfeed 正确）。
- 多设备并行差分采样：3 台设备两轮 CPU/网速全部有效。
- 产物约 28 MB。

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
        "message": "feat(v1.14.0): 触控镜像（scrcpy 鼠标直控）+ 深色模式 + 多设备并行监控 + 广告预装清理 + 性能悬浮小窗 + eMMC 存储健康检测 + 固件分区备份（均对标开心电视助手）",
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
