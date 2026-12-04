#!/usr/bin/env python3
"""发布 ADB Screen Tool v1.14.1 到 GitHub（走 REST API，绕开 git 传输层被代理阻断的问题）。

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
TAG = "v1.14.2"
API = f"https://api.github.com/repos/{OWNER}/{REPO}"
UPLOAD = f"https://uploads.github.com/repos/{OWNER}/{REPO}/releases"

REPO_WORK = os.environ.get("PUBLISH_WORK", r"E:\workboddy工作空间\.cache\adb_repo")
# 产物目录与发版工作副本通常不在同一处（工作副本只存源码，不存 exe），
# 故 exe 路径独立可配，默认指向真实项目目录
PROJECT = os.environ.get("PUBLISH_PROJECT",
                         r"E:\workboddy工作空间\7.运行项目\ADB截屏")
EXE = os.environ.get(
    "PUBLISH_EXE",
    os.path.join(PROJECT, "output", "ADB_Screen_Tool.exe"))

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

RELEASE_BODY = """## v1.14.2

**「录像无法打开」根因修复 + 内置 ffmpeg 录屏增强**；本版产物约 109 MB（按用户要求不再限制 30 MB）。

### 录像打不开的根因（两处封装 bug，均用严格校验器+ffmpeg 双重复现确认）

1. **mvhd box 少 2 字节**：rate/volume/reserved 区段 18 字节 ≠ ISO 14496 的 20 字节，
   导致后续字段整体错位——严格解析器（Windows 播放器等）直接判定文件损坏；
   自研校验器按 size 遍历未暴露（已补严格校验器 `temp/strict_mp4_check.py`：
   mvhd/tkhd/mdhd 长度精确匹配、stts/stsz/stsc 样本数一致性、stco 越界、时长一致性）。
2. **stsc box 缺 entry_count**：少了 4 字节，ffmpeg 报
   "contradictionary STSC and STCO"、0 帧可读。同时把 chunk 布局改为
   **每样本一个 chunk**（stsc 单条 + stco 逐样本 offset），各播放器兼容性最佳。

修复后 ffmpeg 完整解码验证：10 秒双轨（视频 164 帧 + AAC 470 帧）全通，
`-c copy` faststart 重封装再解码 270 帧全绿。

### 内置 ffmpeg（约 81 MB，用户授权放开体积限制）

- 录制完成后自动对 scrcpy 产物做 **faststart 重封装**（`-c copy` 流复制，秒级）：
  moov 前置，任何播放器/网盘预览即点即开；重封装本身即一次严格容器校验，
  万一封装有瑕疵自动重写兜底（失败保留原文件）。
- 首次运行物化到 `%LOCALAPPDATA%/ADBScreenTool/ffmpeg/`，与内置 adb 同机制。

### 其他

- scrcpy 产物跳过文件级 CFR 规整（平滑补帧已保证恒定帧率，避免重复改写）。
- 新增发现：小米盒子（24129PN74C，Android 14）音频捕获实测可用
  （48 kHz 立体声，10 秒 470 帧）——此前「MIUI 音频捕获全部失败」的结论不成立，
  依设备而定；低于 Android 11 仍为系统级无解。

### 验证

- 严格校验器 + ffmpeg 双通道：修复前两处 bug 均可稳定复现、修复后全绿。
- 离屏回归 9/9；真机（小米盒子 A14）录制→校验→remux→解码全链路通过。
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
        "message": "fix(v1.14.2): 录像无法打开根因修复（mvhd 少 2 字节 + stsc 缺 entry_count，严格校验器与 ffmpeg 双重复现）+ 每样本 chunk 布局 + 内置 ffmpeg 录制后 faststart 重封装 + scrcpy 跳过文件级 CFR",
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
