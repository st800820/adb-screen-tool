#!/usr/bin/env python3
"""发布 ADB Screen Tool v1.4.0 到 GitHub（走 REST API，绕开 git 传输层被代理阻断的问题）。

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
TAG = "v1.4.0"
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

RELEASE_BODY = """## v1.4.0

**长录制不再碎片化**。录一段长时间视频，不再得到一堆 `_part01`、`_part02` 碎片。

### 问题

v1.3 的说明写的是「最长单段 180 秒，超过自动分段」。这个 180 秒是**写死的**，
但实测两台真机后发现它并非普遍规律：

| 设备 | `screenrecord --help` 文案 | 实测单段上限 |
|---|---|---|
| Android 14 手机 | `Default 180. **Set to 0 to remove the time limit**` | **1800 秒可用**，且支持不限时长 |
| Android 4.4 盒子 | `Default / **maximum is** 180.` | **硬限 180 秒**，超限直接报错退出 |

也就是说，新版 Android 本来能一口气录很久，却被写死的 180 秒逼着无谓地切段。

### 改进一：按设备能力自适应

程序先读取设备端 `screenrecord --help` 判断单段上限：

- **新版 Android**（文案含 `Set to 0 to remove the time limit`）→ 单段上限取 **1800 秒**，
  长录制**基本不产生分段**，直接产出单个文件。
- **旧版 Android**（文案含 `Default / maximum is 180.`）→ 维持 180 秒分段续录。
- **兜底**：若帮助文案与实际实现不符（运行时报 `Time limit 200s outside acceptable range [1,180]`），
  程序会从报错里解析出**真实上限**并自动降级适配、重试该段，**不中断录制**。

### 改进二：多段自动合并

若确实产生了多个分段（如旧系统长录制），录制结束后默认**自动合并为一个完整文件**：

- **无损重新封装（remux）**——H.264 码流原样保留，只重建 MP4 的采样表，
  **画质无损、速度极快（纯 I/O）、体积不增**；
- 合并成功后**自动删除中间分段**，目录里只剩一个完整文件；
- 合并失败时**保留全部分段**，绝不丢数据；
- WebM 属 EBML 容器，暂不支持自动合并，会保留全部分段并给出提示。

合并开关位于【屏幕录制】页的「录制结束后自动把多个分段合并为一个文件」，默认勾选。

### 验证

- 真机录 3 段（20 秒/段）→ 合并为单文件：源合计 **66.930s** → 合并 **66.930s**（差 0.000s）；
  ffmpeg 独立复核 `Duration=00:01:06.93`、**完整解码 rc=0 无错误**；目录仅剩 1 个文件。
- 能力探测单测：手机 `unlimited=True / max=1800 / hard_cap=False`；
  盒子 `unlimited=False / max=180 / hard_cap=True`。

### 其他

- 修正构建脚本的二进制剔除规则：OpenSSL 库文件名随 PySide6 版本变化
  （`libcrypto-3-x64.dll` → `libcrypto-3.dll`），补齐匹配后体积回落至 **27MB 级别**。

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
        "message": "feat(v1.4.0): 录屏长时段不再碎片化 —— 设备能力自适应（新版 Android 单段可录 1800 秒/不限时长，旧系统自动分段）+ 多段自动无损合并为单文件（remux，画质无损、体积不增，合并后清理分段）+ 运行时报错自动降级适配真实单段上限",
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
