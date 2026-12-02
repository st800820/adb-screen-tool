#!/usr/bin/env python3
"""发布 ADB Screen Tool v1.3.1 到 GitHub（走 REST API，绕开 git 传输层被代理阻断的问题）。

流程：
  1. 从本地 Git 凭据管理器取出 github.com 的 PAT（只在内存中出现，不落盘、不入 argv）
  2. Git Data API：blobs → tree → commit → 更新 main 分支 → 打 tag v1.3.1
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
TAG = "v1.3.1"
API = f"https://api.github.com/repos/{OWNER}/{REPO}"
UPLOAD = f"https://uploads.github.com/repos/{OWNER}/{REPO}/releases"

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO_WORK = os.environ.get("PUBLISH_WORK", r"E:\workboddy工作空间\.cache\adb_repo")
EXE = os.path.join(PROJECT, "output", "ADB_Screen_Tool.exe")

# 相对路径 → 模式（100644 文本 / 100755 脚本）
FILES = {
    "README.md": "100644",
    "build.py": "100755",
    "src/adbtool.py": "100644",
    "docs/03_UI设计说明.md": "100644",
    "docs/development/DECISIONS.md": "100644",
    "docs/development/RISKS.md": "100644",
    "assets/app.ico": "100644",
    "assets/app-logo.png": "100644",
    "assets/app-logo-full.png": "100644",
    "assets/app-wordmark.png": "100644",
    "assets/make_icon.py": "100755",
    "assets/screenshots/01-screen-capture.png": "100644",
    "assets/screenshots/02-screen-record.png": "100644",
    "assets/screenshots/03-app-manager.png": "100644",
    "assets/screenshots/04-file-transfer.png": "100644",
    "assets/screenshots/05-device-info.png": "100644",
    "assets/screenshots/06-performance.png": "100644",
    "assets/screenshots/07-remote-control.png": "100644",
    "assets/screenshots/08-logs.png": "100644",
    "assets/screenshots/09-lan-scan.png": "100644",
    "assets/screenshots/10-settings.png": "100644",
    "tools/publish_release.py": "100755",
}
# 需要从仓库删除的旧文件（截图改名 + 旧名残留）
DELETES = (
    # v1.2 已删除过这批旧命名截图，基线树中已不存在；
    # 再次列入删除会返回 422 GitRPC::BadObjectState
)

RELEASE_BODY = """## v1.3.1

**界面配图说明** + **工程空间整理**。单文件体积仍为 **27MB**，功能与 v1.3.0 完全一致。

### 界面配图说明

README 新增 **「界面图解」** 章节：10 个功能模块的截图**逐张配功能解说**，
不再是一堆无说明的裸图。

- **屏幕截取** —— 一键截屏、实时预览、连续连拍（可设张数与间隔）、保存目录、文件名模板
- **屏幕录制** —— 输出格式 / 分辨率 / 码率 / 保存路径 / 文件名命名 / 五档定时 / 时长倒计时自动停止
- **应用管理** —— APK 安装与批量安装，列表附**用途分析**与**卸载建议**（红=不可卸 / 黄=谨慎 / 绿=可安全卸），点表头可排序
- **文件传输** —— 设备目录浏览 + 本地目录选择，「推送到设备 / 从设备拉取」双向搬运，兼容中文路径
- **设备信息** —— 固定 **18 项**指标，**设备类型置首**，卡片行高随内容自适应
- **性能监控** —— CPU / 内存 / 电池 / 下行速率 / 存储五项实时指标 + 存储占用条 + 三条趋势曲线 + CSV 导出
- **远程控制** —— 遥控器式布局：**十字方向键**（长按连发）+ 中心「确定」+ HOME / 返回 / 菜单等功能键区
- **日志与终端** —— logcat 实时抓取（关键字过滤、导出）+ 自定义 Shell 执行
- **局域网扫描** —— 分段式网段前缀输入，64 线程并发探测 5555 端口，结果含型号与硬件类型，一键连接
- **设置与关于** —— 基础设置、adb 环境自举、版本与开源许可信息

### 工程整理

- **消除双份产物**：`build.py` 的输出目录由 `dist/` 改为 `output/`，打包产物直出唯一交付目录，
  从此不会再出现 `dist/` 与 `output/` 各存一份 exe 的情况（此前两份 MD9 完全相同，易误传旧版）。
- **发布脚本提升为正式资产**：`temp/publish_release.py` → `tools/publish_release.py`，纳入版本管理。
- **清理冗余与过期文件**：移除 `dist/`、`temp/build/`（PyInstaller 中间产物）、`__pycache__`、交付目录里的运行时配置，
  约释放 59MB。

### 验证

- 打包版 `--check --with-record` 全部通过：截屏链路产出 849,677 字节 PNG（PNG 魔数校验通过）；
  录屏链路产出 91,323 字节 MP4，`ftyp`/`moov` 索引完整。
- 打包后确认 `output/ui/` 下 10 张截图未被构建流程覆盖。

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
        "message": "docs(v1.3.1): README 新增界面图解章节（10 张截图逐张配功能说明）/ build.py 产物直出 output 目录，消除 dist 与 output 双份产物 / 发布脚本提升为 tools/publish_release.py 并纳入版本管理 / 清理冗余与过期产物约 59MB",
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

    # 5) 创建 Release
    _, rel = api("POST", f"{API}/releases", {
        "tag_name": TAG,
        "name": TAG,
        "body": RELEASE_BODY,
        "draft": False,
        "prerelease": False,
    })
    rid = rel["id"]
    print(f"[i] Release 已创建 id={rid}")

    # 6) 上传 exe 资产
    with open(EXE, "rb") as f:
        data = f.read()
    local_md5 = hashlib.md5(data).hexdigest()
    _, asset = api("POST", f"{UPLOAD}/{rid}/assets?name=ADB_Screen_Tool.exe",
                   raw=data, content_type="application/octet-stream")
    print(f"[i] 资产上传完成：{asset['browser_download_url']}")

    # 7) 下载回验
    req = urllib.request.Request(asset["browser_download_url"],
                                 headers={"User-Agent": "adb-screen-tool-publisher"})
    with urllib.request.urlopen(req, timeout=300) as resp:
        got = resp.read()
    got_md5 = hashlib.md5(got).hexdigest()
    ok = got_md5 == local_md5 and len(got) == len(data)
    print(f"[i] MD5 本地={local_md5} 远端={got_md5} 大小 {len(data)} / {len(got)}")
    print("[OK] 回验一致" if ok else "[X] 回验不一致！")
    if not ok:
        sys.exit(1)


if __name__ == "__main__":
    main()
