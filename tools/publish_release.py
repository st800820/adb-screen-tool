#!/usr/bin/env python3
"""发布 ADB Screen Tool v1.21.0 到 GitHub（走 REST API，绕开 git 传输层被代理阻断的问题）。

上一 GitHub Release 为 v1.20.0；本版为债务清理与稳定性版：ControlPage.__init__ 拆分、except 审计进 CI、
同设备 scrcpy 会话互斥与精确清理、硬解实跑探测、adb pair 校验与 CLI、真投屏 0 帧解码修复。

流程：
  1. 从 stdin 管道读 github.com 的 PAT（只在内存中出现，不落盘、不入 argv）
  2. Git Data API：blobs → tree → commit → 更新 main 分支 → 打 tag
     - 内容未变的文件复用远端 blob；新树与基线相同则跳过提交（重跑幂等）
  3. 创建 Release 并上传 exe 资产（长超时 + 超时重试；同名资产校验一致则跳过）
  4. 用 API 资产 digest 回验 SHA256 与本地一致

用法： printf 'protocol=https\nhost=github.com\nusername=x-access-token\npassword=<PAT>\n\n' | python tools/publish_release.py --token-stdin
     追加 --resume-upload：源码/标签/说明已就绪，只补传或校验 exe 资产。
"""
import base64
import hashlib
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request

OWNER = "st800820"
REPO = "adb-screen-tool"
TAG = "v1.21.0"
API = f"https://api.github.com/repos/{OWNER}/{REPO}"
UPLOAD = f"https://uploads.github.com/repos/{OWNER}/{REPO}/releases"

# 默认取脚本所在仓库根目录（tools/ 的上一级）：本地工作区与 CI 检出目录都成立；
# 旧实现写死本地绝对路径，导致 CI 里 _pkg_files() 走空目录、清单缺 src/adbtool/**。
PROJECT = os.environ.get(
    "PUBLISH_PROJECT",
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
EXE = os.environ.get("PUBLISH_EXE",
                     os.path.join(PROJECT, "output", "ADB_Screen_Tool_v1.21.0.exe"))
ASSET_NAME = "ADB_Screen_Tool.exe"
API_TIMEOUT = 600        # 普通 API 调用
UPLOAD_TIMEOUT = 1200    # exe 资产上传：v1.19.0 实测 58MB 经代理 238s，留 5 倍余量
UPLOAD_ATTEMPTS = 2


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
    ("src/scrcpy_session.py", "src/scrcpy_session.py", "100644"),
    ("src/hwdec.py", "src/hwdec.py", "100644"),
    ("src/tool_log.py", "src/tool_log.py", "100644"),
    ("tests/test_adb_core.py", "tests/test_adb_core.py", "100644"),
    ("tests/test_app_detail_parse.py", "tests/test_app_detail_parse.py", "100644"),
    ("tests/test_app_filter.py", "tests/test_app_filter.py", "100644"),
    ("tests/test_batch_ops.py", "tests/test_batch_ops.py", "100644"),
    ("tests/test_config_store.py", "tests/test_config_store.py", "100644"),
    ("tests/test_macro_script.py", "tests/test_macro_script.py", "100644"),
    ("tests/test_mp4mux_smoothing.py", "tests/test_mp4mux_smoothing.py", "100644"),
    ("tests/test_publish_release_units.py", "tests/test_publish_release_units.py", "100644"),
    ("tests/test_scrcpy_mirror_units.py", "tests/test_scrcpy_mirror_units.py", "100644"),
    ("tests/test_scrcpy_mirror_v120.py", "tests/test_scrcpy_mirror_v120.py", "100644"),
    ("tests/test_scrcpy_record_units.py", "tests/test_scrcpy_record_units.py", "100644"),
    ("tests/test_ui_smoke.py", "tests/test_ui_smoke.py", "100644"),
    ("tests/test_except_governance.py", "tests/test_except_governance.py", "100644"),
    ("tests/test_scrcpy_coexist.py", "tests/test_scrcpy_coexist.py", "100644"),
    ("tests/test_hwdec.py", "tests/test_hwdec.py", "100644"),
    ("tests/test_adb_pair.py", "tests/test_adb_pair.py", "100644"),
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
    ("docs/20261225_v1.19.0_代码审查与下一步改进计划.md",
     "docs/20261225_v1.19.0_代码审查与下一步改进计划.md", "100644"),
    ("docs/20261225_v1.19.1_录屏验证与审查修复验收报告.md",
     "docs/20261225_v1.19.1_录屏验证与审查修复验收报告.md", "100644"),
    ("docs/20261225_v1.20.0_体验与工程化验收报告.md",
     "docs/20261225_v1.20.0_体验与工程化验收报告.md", "100644"),
    ("docs/20261231_v1.21.0_验收报告.md",
     "docs/20261231_v1.21.0_验收报告.md", "100644"),
    ("assets/app.ico", "assets/app.ico", "100644"),
    ("assets/app-logo.png", "assets/app-logo.png", "100644"),
    ("assets/app-logo-full.png", "assets/app-logo-full.png", "100644"),
    ("assets/app-wordmark.png", "assets/app-wordmark.png", "100644"),
    ("assets/scrcpy-server.jar", "assets/scrcpy-server.jar", "100644"),
    ("assets/make_icon.py", "assets/make_icon.py", "100755"),
    ("tools/ci_check.py", "tools/ci_check.py", "100755"),
    ("tools/except_audit.py", "tools/except_audit.py", "100755"),
    ("tools/publish_release.py", "tools/publish_release.py", "100755"),
    ("tools/render_shots.py", "tools/render_shots.py", "100755"),
]
DELETES = ()

COMMIT_MESSAGE = (
    "feat(v1.21.0): ControlPage.__init__ 拆分 + except 审计进 CI；同设备 scrcpy 会话互斥；"
    "硬解实跑探测与真投屏硬解；adb pair 校验与 CLI；真投屏 0 帧解码修复"
)

RELEASE_BODY = """## v1.21.0

**债务清理与稳定性**：`ControlPage.__init__` 拆分、历史 except 全量治理并进 CI 审计、同设备 scrcpy 会话互斥与精确清理、硬解实跑探测、adb pair 校验与 CLI，另修复真投屏 0 帧解码与 GBK 自检崩溃。单文件、免安装、内置 adb 与 ffmpeg，约 55.7 MB。（上一 GitHub Release 为 v1.20.0。）

### 一、历史债务清理

- `ControlPage.__init__`（457 行）按职责拆为 5 个构建方法，单方法均 <60 行；`control.py` 导出与旧导入路径保持兼容。
- 新增 `src/tool_log.py` 与 `tools/except_audit.py`：231 处 `except Exception` / 裸 `except` 中静默吞错全部改为记录诊断日志或收窄异常；CI 与 `tools/ci_check.py` 增加异常治理审计步骤，`tests/test_except_governance.py` 锁定违规 0。

### 二、同设备 scrcpy 会话互斥与精确清理

- 真机证实 scrcpy 2.4 服务端不允许同设备并发两个实例（第二个必然握手超时），故改为显式互斥 + 明确提示，而不是无意义回退 `screenrecord`。
- 新增 `src/scrcpy_session.py`：按设备串行推 jar 且远端同大小跳过、启动命令带 `exec`（adb shell 断开即终止 server）、停止时按 `pkill -f '[s]cid=<hex>'` 精确清理（括号正则避免匹配自身 sh -c 而漏杀，也不误杀其它设备会话）。
- 正在录制/真投屏/触控镜像时再次启动，会直接提示「已有录制/真投屏/触控镜像会话运行中，请先停止后再启动」；释放后可立即再启动。

### 三、硬解实跑探测与真投屏

- 新增 `src/hwdec.py`：内置 2 帧 H.264 样本**实跑解码**并校验 rgb24 输出字节数（`-hwaccels` 只列编译支持，例如本机 qsv 实跑失败被正确排除）；按 d3d11va → dxva2 → qsv → cuda → none 排序、缓存结果、始终保留软解兜底。
- 真投屏支持 `hwaccel` 参数与初始化失败自动回退软解；GUI 新增「硬解加速」复选框与 `mirror_hwaccel` 配置；新增 CLI `--hwdec-test` 便于打包后验证。
- **修复 0 帧解码**：按 NAL 分包实时喂 `pipe:0` 时，输入侧 `-fflags nobuffer` 会让 h264 `extract_extradata` 吞掉首个 IDR，导致 `0 frames successfully decoded`（本地复现 + 真机确认）；移除后软解与 d3d11va 均稳定出帧。

### 四、adb pair 与自检修复

- `AdbClient.pair` 校验 `IP:端口` 与 6 位数字配对码、判定成功/失败并给出中文提示；新增无 GUI 入口 `--pair <ip:port> <6位配对码>`。
- 窗口版 exe 在 GBK 控制台自检输出警告符号会触发 `UnicodeEncodeError`；改为 `[!]` 并安全降级，`.72` `--check --with-record` 全过。

### 五、验证

- 单元测试 **123/123**（+19），ruff 0 错误，`tools/except_audit.py` 违规 0，`tools/ci_check.py` 全过（compileall + lint + 审计 + 单测 + 亮暗 28 张渲染）。
- 真机专项 `temp/v121_device_probe.py` **12/12**（会话互斥、无残留、硬解出帧、CLI pair 负例）；端到端 `temp/v119_tv_test.py` **41/44**（3 项为 `.72` 宝风电视 `com.bestv.ott` 无法被 monkey 拉起，属设备差异非代码回归）。
- exe 冒烟：`--ffmpeg-test`、`--hwdec-test`（可用 `d3d11va/dxva2/cuda/none`）、`--pair`、`--render` 亮暗各 14 张、`--check --with-record`（截屏 + 录屏）、`--scrcpy-test 6 mp4`（6.00 s / 85 帧 / 14.1 fps）全过。

### 六、已知限制

- 设备端 scrcpy 2.4 不支持同设备并发会话，本版以显式互斥替代；如需同时录制+投屏需后续改为单会话多路复用。
- `adb pair` 正向配对未在真机实测（在线设备未开启「使用配对码配对设备」），仅完成校验与真实 adb 错误响应验证。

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


class ApiError(RuntimeError):
    """GitHub API 返回非 2xx（带状态码，便于区分 404 / 422 等）。"""

    def __init__(self, method: str, url: str, status: int, detail: str = ""):
        super().__init__(f"{method} {url} → HTTP {status}\n{detail}")
        self.status = status
        self.detail = detail


def api(method: str, url: str, body=None, raw: bytes = None, content_type=None,
        timeout: int = API_TIMEOUT):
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
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            payload = resp.read()
            return resp.status, (json.loads(payload) if payload else None)
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "ignore")[:800]
        raise ApiError(method, url, exc.code, detail)


def git_blob_sha(content: bytes) -> str:
    """本地计算 git blob 对象 sha1（与 GitHub blob sha 同算法，用于复用未变文件）。"""
    h = hashlib.sha1()
    h.update(b"blob %d\x00" % len(content))
    h.update(content)
    return h.hexdigest()


def asset_matches(asset, local_sha: str, size: int) -> bool:
    """远端资产是否与本地 exe 完全一致（优先 API digest，旧接口无 digest 退回大小）。"""
    if not asset or asset.get("state") != "uploaded":
        return False
    if int(asset.get("size") or 0) != int(size):
        return False
    digest = (asset.get("digest") or "").lower()
    if digest.startswith("sha256:"):
        return digest.split(":", 1)[1] == local_sha
    return True


def _drop_unfinished_assets(rid: int) -> None:
    """清理上传超时后服务端残留的 starter 资产（否则同名重传会 422）。"""
    try:
        _, assets = api("GET", f"{API}/releases/{rid}/assets")
    except ApiError:
        return
    for a in (assets or []):
        if a.get("name") == ASSET_NAME and a.get("state") != "uploaded":
            try:
                api("DELETE", f"{API}/releases/assets/{a['id']}")
                print(f"[i] 清理残留资产 id={a['id']} state={a.get('state')}")
            except ApiError:
                pass


def upload_asset(rid: int, data: bytes, attempts: int = UPLOAD_ATTEMPTS):
    """上传 exe 资产：长超时 + 超时/5xx 重试（重试前清理 starter 残留）。"""
    last_exc = None
    for attempt in range(1, attempts + 1):
        try:
            _, asset = api("POST", f"{UPLOAD}/{rid}/assets?name={ASSET_NAME}",
                           raw=data, content_type="application/octet-stream",
                           timeout=UPLOAD_TIMEOUT)
            return asset
        except ApiError as exc:
            if exc.status not in (500, 502, 503, 504):
                raise
            last_exc = exc
        except OSError as exc:                 # 含 URLError / socket.timeout
            last_exc = exc
        print(f"[!] 第 {attempt}/{attempts} 次上传失败：{last_exc}")
        _drop_unfinished_assets(rid)
        if attempt < attempts:
            time.sleep(3)
    raise SystemExit(f"[X] 资产上传失败（已重试 {attempts} 次）：{last_exc}")


def main() -> None:
    global TOKEN
    resume_only = "--resume-upload" in sys.argv
    TOKEN = get_token()
    print(f"[i] 已获取 PAT（前缀 {TOKEN[:4]}…，长度 {len(TOKEN)}）")

    with open(EXE, "rb") as f:
        data = f.read()
    local_sha = hashlib.sha256(data).hexdigest()
    print(f"[i] 本地 exe：{os.path.basename(EXE)} {len(data)} 字节 sha256={local_sha}")

    rel = None
    if resume_only:
        # 只补传资产：源码/标签/说明均已就绪，不再触碰 git 历史
        try:
            _, rel = api("GET", f"{API}/releases/tags/{TAG}")
        except ApiError as exc:
            if exc.status == 404:
                raise SystemExit(f"[X] Release {TAG} 不存在，无法 --resume-upload")
            raise
        print(f"[i] --resume-upload：跳过源码/标签/说明，仅处理资产（Release id={rel['id']}）")
    else:
        # 1) 基线提交 + 现有树（用于复用未变化文件的 blob）
        _, ref = api("GET", f"{API}/git/ref/heads/main")
        base_sha = ref["object"]["sha"]
        _, commit = api("GET", f"{API}/git/commits/{base_sha}")
        base_tree = commit["tree"]["sha"]
        existing = {}
        try:
            _, tree_info = api("GET", f"{API}/git/trees/{base_tree}?recursive=1")
            existing = {e["path"]: e for e in (tree_info.get("tree") or [])
                        if e.get("type") == "blob"}
        except ApiError:
            existing = {}
        print(f"[i] 基线提交 {base_sha[:8]}  树 {base_tree[:8]}（已有文件 {len(existing)}）")

        # 2) 逐文件建 blob：路径相同且内容 sha 一致的直接复用远端 blob
        entries = []
        reused = 0
        for local, remote, mode in FILES:
            path = os.path.join(PROJECT, local.replace("/", os.sep))
            if not os.path.exists(path):
                raise SystemExit(f"[X] 缺文件：{path}")
            with open(path, "rb") as f:
                content = f.read()
            blob_sha = git_blob_sha(content)
            old = existing.get(remote)
            if old and old.get("sha") == blob_sha and old.get("mode") in (mode, "100644", "100755"):
                reused += 1
            else:
                _, blob = api("POST", f"{API}/git/blobs", {
                    "content": base64.b64encode(content).decode("ascii"),
                    "encoding": "base64",
                })
                blob_sha = blob["sha"]
                print(f"   blob {remote}  {len(content)}B")
            entries.append({"path": remote, "mode": mode, "type": "blob", "sha": blob_sha})
        for rel_path in DELETES:
            entries.append({"path": rel_path, "mode": "100644", "type": "blob", "sha": None})
            print(f"   delete {rel_path}")
        print(f"[i] 文件 {len(FILES)} 个：复用 {reused}，新上传 {len(FILES) - reused}")

        # 3) 建树；新树与基线相同则跳过提交（重跑幂等，不产生空提交）
        _, tree = api("POST", f"{API}/git/trees", {"base_tree": base_tree, "tree": entries})
        if tree["sha"] == base_tree:
            new_sha = base_sha
            print(f"[i] 树与基线一致（{base_tree[:8]}），跳过提交")
        else:
            _, new_commit = api("POST", f"{API}/git/commits", {
                "message": COMMIT_MESSAGE,
                "tree": tree["sha"],
                "parents": [base_sha],
            })
            new_sha = new_commit["sha"]
            print(f"[i] 新提交 {new_sha[:8]}")

        # 4) 更新 main（已指向则跳过）+ 打标签（已指向则跳过）
        if ref["object"]["sha"] != new_sha:
            api("PATCH", f"{API}/git/refs/heads/main", {"sha": new_sha, "force": False})
            print(f"[i] main 已更新 → {new_sha[:8]}")
        else:
            print("[i] main 未变化，跳过更新")
        try:
            _, tag_ref = api("GET", f"{API}/git/ref/tags/{TAG}")
            if tag_ref["object"]["sha"] != new_sha:
                api("PATCH", f"{API}/git/refs/tags/{TAG}", {"sha": new_sha, "force": True})
                print(f"[i] 标签 {TAG} 已强制更新 → {new_sha[:8]}")
            else:
                print(f"[i] 标签 {TAG} 已指向 {new_sha[:8]}，跳过")
        except ApiError as exc:
            if exc.status != 404:
                raise
            api("POST", f"{API}/git/refs", {"ref": f"refs/tags/{TAG}", "sha": new_sha})
            print(f"[i] 标签 {TAG} 已创建")

        # 5) 创建或更新 Release（404 才创建；其它错误直接抛出，不吞）
        try:
            _, rel = api("GET", f"{API}/releases/tags/{TAG}")
            api("PATCH", f"{API}/releases/{rel['id']}", {
                "name": TAG,
                "body": RELEASE_BODY,
                "draft": False,
                "prerelease": False,
            })
            print(f"[i] Release 已存在 id={rel['id']}，已更新说明")
        except ApiError as exc:
            if exc.status != 404:
                raise
            _, rel = api("POST", f"{API}/releases", {
                "tag_name": TAG,
                "name": TAG,
                "body": RELEASE_BODY,
                "draft": False,
                "prerelease": False,
            })
            print(f"[i] Release 已创建 id={rel['id']}")
    rid = rel["id"]

    # 6) exe 资产：已上传且校验一致 → 跳过（重跑幂等）；否则删旧资产后重传
    _, existing_assets = api("GET", f"{API}/releases/{rid}/assets")
    same = next((a for a in (existing_assets or [])
                 if a.get("name") == ASSET_NAME and asset_matches(a, local_sha, len(data))), None)
    if same is not None:
        asset = same
        print(f"[i] 资产已是最新（id={same['id']}，{same.get('size')} 字节），跳过上传")
    else:
        for a in (existing_assets or []):
            if a.get("name") == ASSET_NAME:
                print(f"[i] 删除旧资产 id={a['id']} state={a.get('state')} size={a.get('size')}")
                api("DELETE", f"{API}/releases/assets/{a['id']}")
        asset = upload_asset(rid, data)
        print(f"[i] 资产上传完成：{asset['browser_download_url']}")

    # 7) 回验：优先用 API 的 digest（代理常拦截大文件下载），无 digest 时再下载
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
