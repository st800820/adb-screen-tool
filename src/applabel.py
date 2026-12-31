"""应用显示名称解析：从设备端 APK 中读取 android:label（纯 Python，无第三方依赖）。

为什么不能直接问设备
--------------------
`pm list packages`、`dumpsys package`、`dumpsys package --checkin` 都只返回包名、
版本号等元数据，**不含界面上的应用名**（label 是资源表里的字符串，需要解析
resources.arsc 才能拿到）。设备端也没有 aapt/unzip 可用。

实现思路（按字节范围读取，不整包传输）
------------------------------------
1. `dd` 只取 APK 末尾 4KB，解析 ZIP 的 EOCD，得到中央目录偏移与大小；
2. 读中央目录，找到 `resources.arsc` 条目与 `AndroidManifest.xml` 条目；
3. 读这两个条目的数据（deflate 用 zlib 解压），纯 Python 解析：
   - 二进制 XML（AXML）→ `<application android:label>` 的资源 ID；
   - 资源表（ARSC）→ 该资源 ID 在中文/默认配置下的字符串。
单次调用只传输约 200~400KB，且结果按「包名+路径」缓存，刷新列表时零开销。

失败即降级：任何异常都返回空串，由调用方回退到 APK 文件名或包名推断。
"""

from tool_log import log_warn
import struct
import zlib

CHUNK_XML = 0x0003
CHUNK_STRING_POOL = 0x0001
CHUNK_RESOURCE_MAP = 0x0180
CHUNK_START_ELEMENT = 0x0102
CHUNK_TABLE = 0x0002
CHUNK_TABLE_PACKAGE = 0x0200
CHUNK_TABLE_TYPE = 0x0201

ATTR_LABEL = 0x01010001          # android:label
TYPE_STRING = 0x03
TYPE_REFERENCE = 0x01
NO_ENTRY = 0xFFFFFFFF

_PAGE = 4096
MAX_CD = 6 * 1024 * 1024         # 中央目录上限，超出视为异常包
MAX_ARSC = 8 * 1024 * 1024       # 单个条目上限（framework-res.arsc 十几 MB，直接跳过）


def _u16(b, o):
    return struct.unpack_from("<H", b, o)[0]


def _u32(b, o):
    return struct.unpack_from("<I", b, o)[0]


# ------------------------------------------------------------------ 设备端读字节

def _read_range(adb, remote, offset, length):
    """读取设备文件的一段字节（经 exec-out，避免 CRLF 转换）。"""
    if length <= 0:
        return b""
    start = (offset // _PAGE) * _PAGE
    skip = start // _PAGE
    lead = offset - start
    count = (lead + length + _PAGE - 1) // _PAGE
    cmd = (f"dd if='{remote}' bs={_PAGE} skip={skip} count={count} 2>/dev/null")
    rc, out, _err = adb.run(adb._s(["exec-out", cmd]), timeout=60, binary=True)
    if rc != 0 or not out:
        return b""
    return out[lead:lead + length]


def _read_tail(adb, remote, n):
    """取文件末尾 n 字节。优先 `tail -c`（一次调用，省掉 stat）。

    Android 4.4 的 toolbox 没有 tail 时回退为「stat 取长度 + dd 定位读取」。
    """
    rc, out, _err = adb.run(
        adb._s(["exec-out", f"tail -c {n} '{remote}' 2>/dev/null"]),
        timeout=30, binary=True)
    if rc == 0 and out:
        return out
    size = _file_size(adb, remote)
    if size <= 0:
        return b""
    return _read_range(adb, remote, max(0, size - n), min(n, size))


def _file_size(adb, remote):
    """取文件字节数。

    注意不能用「第一个数字字段」：`ls -l` 的硬链接数也是数字（通常为 1），
    会得到 1 字节这种错误结果。优先 stat，失败再按日期字段前的那个数字取。
    """
    out = adb.shell(f"stat -c %s '{remote}' 2>/dev/null", timeout=15).strip()
    if out.isdigit() and int(out) > 0:
        return int(out)
    out = adb.shell(f"ls -l '{remote}'", timeout=15)
    parts = out.split()
    for i, tok in enumerate(parts):
        if tok.isdigit() and i + 1 < len(parts) and parts[i + 1][:2].isdigit() \
                and "-" in parts[i + 1]:
            return int(tok)
    return 0


# ------------------------------------------------------------------ ZIP 结构

class _Zip:
    """最小 ZIP 读取器：只走中央目录，避免整包下载。"""

    def __init__(self, adb, remote):
        self.adb = adb
        self.remote = remote
        self.entries = {}
        self.tail = _read_tail(adb, remote, 8192)
        if not self.tail:
            raise ValueError("无法读取 APK 尾部")
        cd_off, cd_size = self._eocd()
        self._load_central(cd_off, cd_size)

    def _eocd(self):
        data = self.tail
        pos = data.rfind(b"PK\x05\x06")
        if pos < 0:
            size = _file_size(self.adb, self.remote)
            if size <= 0:
                raise ValueError("未找到 ZIP 目录")
            data = _read_range(self.adb, self.remote, max(0, size - 65536),
                               min(65536, size))
            pos = data.rfind(b"PK\x05\x06")
            if pos < 0:
                raise ValueError("未找到 ZIP 目录")
        cd_size = _u32(data, pos + 12)
        cd_off = _u32(data, pos + 16)
        if cd_off == 0xFFFFFFFF or cd_size == 0xFFFFFFFF:
            raise ValueError("ZIP64 不支持")
        return cd_off, cd_size

    def _load_central(self, cd_off, cd_size):
        if cd_size > MAX_CD:
            raise ValueError("中央目录过大")
        data = _read_range(self.adb, self.remote, cd_off, cd_size)
        if len(data) < cd_size:
            raise ValueError("中央目录读取不完整")
        pos = 0
        while pos + 46 <= len(data) and data[pos:pos + 4] == b"PK\x01\x02":
            method = _u16(data, pos + 10)
            comp = _u32(data, pos + 20)
            name_len = _u16(data, pos + 28)
            extra_len = _u16(data, pos + 30)
            cmt_len = _u16(data, pos + 32)
            local = _u32(data, pos + 42)
            name = data[pos + 46:pos + 46 + name_len].decode("utf-8", "replace")
            self.entries[name] = (method, comp, local, name_len)
            pos += 46 + name_len + extra_len + cmt_len

    def read(self, name):
        if name not in self.entries:
            raise KeyError(name)
        method, comp, local, _name_len = self.entries[name]
        if comp > MAX_ARSC:
            raise ValueError("条目过大，放弃解析")
        # 必须读本地头：APK 为对齐常用扩展字段填充，数据起点不能只按中央目录推算
        head = _read_range(self.adb, self.remote, local, 30)
        if len(head) < 30 or head[:4] != b"PK\x03\x04":
            raise ValueError("本地头异常")
        data_off = local + 30 + _u16(head, 26) + _u16(head, 28)
        raw = _read_range(self.adb, self.remote, data_off, comp)
        out = self._maybe_inflate(method, raw)
        if out is None:
            raise ValueError("条目解压失败")
        return out

    @staticmethod
    def _maybe_inflate(method, raw):
        if len(raw) == 0:
            return None
        if method == 0:
            return raw
        if method == 8:
            try:
                return zlib.decompress(raw, -15)
            except zlib.error:
                return None
        return None


# ------------------------------------------------------------------ 字符串池

def _string_pool(data, pos):
    hsize = _u16(data, pos + 2)
    size = _u32(data, pos + 4)
    count = _u32(data, pos + 8)
    flags = _u32(data, pos + 16)
    strings_start = _u32(data, pos + 20)
    utf8 = bool(flags & 0x100)
    index_at = pos + hsize
    base = pos + strings_start
    end = min(pos + size, len(data))
    out = []
    for i in range(count):
        off = _u32(data, index_at + i * 4)
        p = base + off
        if p >= end:
            out.append("")
            continue
        try:
            if utf8:
                n = data[p]
                p += 1
                if n & 0x80:
                    p += 1
                n = data[p]
                p += 1
                if n & 0x80:
                    n = ((n & 0x7F) << 8) | data[p]
                    p += 1
                out.append(data[p:p + n].decode("utf-8", "replace"))
            else:
                n = _u16(data, p)
                p += 2
                if n & 0x8000:
                    n = ((n & 0x7FFF) << 16) | _u16(data, p)
                    p += 2
                out.append(data[p:p + n * 2].decode("utf-16-le", "replace"))
        except Exception as exc:
            log_warn("applabel", exc)
            out.append("")
    return out, size


# ------------------------------------------------------------------ 二进制 XML

def axml_label_ref(data):
    """返回 AndroidManifest 里 application 的 label：字符串或资源 ID。

    返回 (kind, value)，kind 取 'str' / 'ref' / None。
    """
    if len(data) < 8 or _u16(data, 0) != CHUNK_XML:
        return None, None
    pos = _u16(data, 2)
    strings, resmap = [], []
    label_attr = None
    activity_label = None
    while pos + 8 <= len(data):
        typ = _u16(data, pos)
        hsize = _u16(data, pos + 2)
        size = _u32(data, pos + 4)
        if size <= 0 or pos + size > len(data) + 8:
            break
        if typ == CHUNK_STRING_POOL:
            strings, _ = _string_pool(data, pos)
        elif typ == CHUNK_RESOURCE_MAP:
            n = max(0, (size - hsize) // 4)
            resmap = [_u32(data, pos + hsize + i * 4) for i in range(n)]
        elif typ == CHUNK_START_ELEMENT and strings:
            name_idx = _u32(data, pos + 20)
            tag = strings[name_idx] if name_idx < len(strings) else ""
            a_start = _u16(data, pos + 24)
            a_size = _u16(data, pos + 26)
            a_count = _u16(data, pos + 28)
            base = pos + hsize + a_start
            for i in range(a_count):
                a = base + i * a_size
                if a + 20 > len(data):
                    break
                nm = _u32(data, a + 4)
                raw = _u32(data, a + 8)
                dtype = data[a + 15]
                dval = _u32(data, a + 16)
                rid = resmap[nm] if nm < len(resmap) else 0
                aname = strings[nm] if nm < len(strings) else ""
                if not (rid == ATTR_LABEL or aname == "label"):
                    continue
                val = ("str", dval) if dtype == TYPE_STRING else (
                    ("ref", dval) if dtype == TYPE_REFERENCE else (None, None))
                if val[0] is None and raw and raw < len(strings):
                    val = ("str", raw)
                if val[0] is None:
                    continue
                if tag == "application" and label_attr is None:
                    label_attr = (val[0], val[1], strings)
                elif tag == "activity" and activity_label is None:
                    activity_label = (val[0], val[1], strings)
        pos += size
    return (label_attr or activity_label or (None, None, None))


# ------------------------------------------------------------------ 资源表

class Arsc:
    def __init__(self, data):
        self.data = data
        self.strings = []
        self.packages = {}      # id -> dict(type_strings, key_strings, chunks=[(pos, size)])
        self._load()

    def _load(self):
        d = self.data
        if len(d) < 12 or _u16(d, 0) != CHUNK_TABLE:
            raise ValueError("资源表头异常")
        pos = _u16(d, 2)
        while pos + 8 <= len(d):
            typ = _u16(d, pos)
            hsize = _u16(d, pos + 2)
            size = _u32(d, pos + 4)
            if size <= 0:
                break
            if typ == CHUNK_STRING_POOL:
                self.strings, _ = _string_pool(d, pos)
            elif typ == CHUNK_TABLE_PACKAGE:
                pid = _u32(d, pos + 8)
                type_off = _u32(d, pos + 268)
                key_off = _u32(d, pos + 276)
                tstr = self._pool_at(pos + type_off)
                kstr = self._pool_at(pos + key_off)
                chunks = []
                p = pos + hsize
                while p + 8 <= pos + size:
                    ct = _u16(d, p)
                    cs = _u32(d, p + 4)
                    if cs <= 0:
                        break
                    if ct == CHUNK_TABLE_TYPE:
                        chunks.append(p)
                    p += cs
                self.packages[pid] = {"type": tstr, "key": kstr, "chunks": chunks}
            pos += size

    def _pool_at(self, pos):
        try:
            if _u16(self.data, pos) == CHUNK_STRING_POOL:
                return _string_pool(self.data, pos)[0]
        except Exception as exc:
            log_warn("applabel", exc)
        return []

    def resolve(self, res_id):
        pid, tid, eid = res_id >> 24, (res_id >> 16) & 0xFF, res_id & 0xFFFF
        pkg = self.packages.get(pid)
        if not pkg:
            return ""
        best, best_score = "", -1
        d = self.data
        for pos in pkg["chunks"]:
            if d[pos + 8] != tid:
                continue
            flags = d[pos + 9]
            entry_count = _u32(d, pos + 12)
            entries_start = _u32(d, pos + 16)
            hsize = _u16(d, pos + 2)
            lang = d[pos + 20 + 4:pos + 20 + 6].decode("latin-1", "replace").strip("\x00")
            off = self._entry_offset(pos + hsize, flags, entry_count, eid)
            if off is None:
                continue
            e = pos + entries_start + off
            if e + 8 > len(d):
                continue
            esize = _u16(d, e)
            eflags = _u16(d, e + 2)
            key = _u32(d, e + 4)
            if eflags & 0x0008:                 # 紧凑条目（Android 12+）
                dtype = (esize >> 8) & 0xFF
                dval = key
            elif eflags & 0x0001:               # 复杂条目（bag）无字符串值
                continue
            else:
                if e + 16 > len(d):
                    continue
                dtype = d[e + 11]
                dval = _u32(d, e + 12)
            if dtype != TYPE_STRING or dval >= len(self.strings):
                continue
            score = 3 if lang == "zh" else (1 if not lang else 0)
            if score > best_score:
                best, best_score = self.strings[dval], score
        return best

    def _entry_offset(self, base, flags, count, idx):
        if idx >= count:
            return None
        d = self.data
        if flags & 0x01:                        # 稀疏表
            # 每项 4 字节：u16 索引 + u16 偏移(单位 4 字节)
            p = base
            for _ in range(count):
                if p + 4 > len(d):
                    return None
                i = _u16(d, p)
                if i == idx:
                    return _u16(d, p + 2) * 4
                p += 4
            return None
        if flags & 0x02:                        # 16 位偏移
            p = base + idx * 2
            if p + 2 > len(d):
                return None
            v = _u16(d, p)
            return None if v == 0xFFFF else v * 4
        p = base + idx * 4
        if p + 4 > len(d):
            return None
        v = _u32(d, p)
        return None if v == NO_ENTRY else v


# ------------------------------------------------------------------ 对外接口

KNOWN_LABELS = {
    # framework-res.apk 的资源表超过 10MB，逐字节拉取代价过高，直接给出固定名称
    "android": "Android 系统",
}


def label_from_apk(adb, remote_apk, pkg=""):
    """解析设备端 APK 的应用名称；失败返回空串。"""
    if pkg in KNOWN_LABELS:
        return KNOWN_LABELS[pkg]
    try:
        z = _Zip(adb, remote_apk)
        kind, value, strings = (None, None, [])
        try:
            kind, value, strings = axml_label_ref(z.read("AndroidManifest.xml"))
        except Exception as exc:
            log_warn("applabel", exc)
            kind, value, strings = (None, None, [])
        if kind == "str" and strings and value < len(strings) and strings[value]:
            return _clean(strings[value])
        if kind == "ref":
            try:
                return _clean(Arsc(z.read("resources.arsc")).resolve(value))
            except Exception as exc:
                log_warn("applabel", exc)
                return ""
    except Exception as exc:
        log_warn("applabel", exc)
        return ""
    return ""


def _clean(text):
    text = (text or "").strip()
    if len(text) > 40:
        text = text[:40]
    return text


def apk_stem(path):
    """从 APK 路径取文件名主体，作为兜底名称（系统应用通常与功能同名）。"""
    name = path.rsplit("/", 1)[-1]
    if name.lower().endswith(".apk"):
        name = name[:-4]
    if "==/base" in path or name == "base":
        return ""
    return name if len(name) > 1 else ""
