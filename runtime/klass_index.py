# -*- coding: utf-8 -*-
"""klass_index.py —— il2cpp 类型表索引（按类名直取 Il2CppClass*），跨 pid 数秒重建。

## 为什么要它
`semantic.klass_of()` 走设备侧 `nrtclass`，它的选择逻辑是「按堆内引用次数排序取 top-1」，
会命中**同名的假类**：本项目实测 `HealthBar` 有两个，真类 `0x78ad20d03740`（`curHP==3105960`）
refs 低、根本没进候选池，`nrtclass` 选了 `0x78ad11920440`（4 个实例、`cur/total` 全是垃圾整数）。
→ 血量读真值这条路被它堵死，必须自己按**结构判据**定位 klass。

## 结构判据（本机 il2cpp 稳定布局，逐条实测）
    klass+0x10  -> const char* name          （是指针，还要再解一次）
    klass+0x18  -> const char* namespace
    klass+0x40  == klass                     ★ self 双指针（唯一可靠判据）
    klass+0x48  == klass                     ★
    klass+0x58  -> parent Il2CppClass*
    klass+0x80  -> FieldInfo[]（32 B/条：+0 name / +8 type / +0x10 parent / +0x18 int32 offset）

## 为什么能只扫一段
所有真实 klass 都在**同一个匿名 rw 段**（类型表堆，实测 208 MB）。
所以先用任意一个能正确解出名字的 klass 当**种子**（`nrtclass` 对 `KHPlayerActor` 是准的），
定位它所在段，只扫这一段即可，不用全进程扫。

## 用法
    import klass_index as KI
    KI.build()                    # 数秒，落盘 models/klass_index.json
    KI.get("HealthBar")           # -> [klass, ...]
    KI.pick("HealthBar", need=["curHP", "totalHP"])   # -> 字段表里含这些名字的那个 klass
    KI.fields("HealthBar", klass=...)                 # -> [(offset, name), ...]
"""
import os
import json
import time
import struct

import numpy as np

import nrtread as NR

HERE = os.path.dirname(os.path.abspath(__file__))
CACHE = os.path.join(HERE, "..", "models", "klass_index.json")

CHUNK = 224 * 1024          # nrtread 的 B 命令单次上限 256 KB
CHUNK_MIN = 16 * 1024
SEG_PAD = 0                 # 扫描段不做扩张

K_NAME = 0x10
K_NS = 0x18
K_SELF_A = 0x40
K_SELF_B = 0x48
K_PARENT = 0x58
K_FIELDS = 0x80

SEEDS = ("KHPlayerActor", "KHActor", "KHStatusComponent", "HealthBar",
         "MonoBehaviour", "Object", "PlayerModel")

_cache = None


# ---------- 基础读 ----------

def reader():
    return NR.open_reader()


def u64(rd, addr):
    return struct.unpack("<Q", rd.block_bin(addr, 8))[0]


def cstr(rd, addr, n=96):
    if not (0x1000 < addr < 0x800000000000):
        return ""
    try:
        b = rd.block_bin(addr, n)
    except Exception:
        return ""
    z = b.find(b"\x00")
    try:
        return b[:len(b) if z < 0 else z].decode("utf-8")
    except Exception:
        return ""


def maps(rd):
    """[(lo, hi, perms, name)] —— 必须走 relaunch.su()（它拼 `su -c '...'` 单层引号）"""
    import relaunch as R
    txt = (R.su("cat /proc/%s/maps" % rd.pid(), timeout=180).stdout or "")
    out = []
    for ln in txt.splitlines():
        p = ln.split(None, 5)
        if len(p) < 5:
            continue
        try:
            lo_s, hi_s = p[0].split("-")
            lo, hi = int(lo_s, 16), int(hi_s, 16)
        except Exception:
            continue
        out.append((lo, hi, p[1], p[5] if len(p) > 5 else ""))
    return out


def seg_of(segs, addr):
    for lo, hi, perms, nm in segs:
        if lo <= addr < hi:
            return (lo, hi, perms, nm)
    return None


def _pull(rd, lo, hi, budget=None):
    """拉一段。未映射空洞用小块重试，仍失败就留 0（判据自然否掉）。"""
    n = hi - lo
    buf = bytearray(n)
    off = 0
    t0 = time.time()
    while off < n:
        if budget and (time.time() - t0) > budget:
            break
        m = min(CHUNK, n - off)
        try:
            b = rd.block_bin(lo + off, m)
            buf[off:off + len(b)] = b
        except Exception:
            m2 = min(CHUNK_MIN, n - off)
            try:
                b = rd.block_bin(lo + off, m2)
                buf[off:off + len(b)] = b
            except Exception:
                pass
        off += m
    return bytes(buf)


# ---------- 扫描 ----------

def _scan(buf, lo):
    """在一段里找全部 self-double-pointer 的 klass -> [(klass, name_ptr, ns_ptr, parent, fields)]"""
    n = len(buf)
    if n < 0x200:
        return []
    arr = np.frombuffer(buf, dtype="<u8")
    m = len(arr)
    L = m - 16                    # A+0x80 -> i+16，故 i 上界 m-17
    if L <= 0:
        return []
    addrs = lo + np.arange(m, dtype=np.uint64) * np.uint64(8)
    base = addrs[:L]
    a1 = arr[8:8 + L]             # A+0x40
    a2 = arr[9:9 + L]             # A+0x48
    mask = (a1 == base) & (a2 == base)
    out = []
    for i in np.nonzero(mask)[0]:
        i = int(i)
        out.append((int(addrs[i]),
                    int(arr[i + K_NAME // 8]),
                    int(arr[i + K_NS // 8]),
                    int(arr[i + K_PARENT // 8]),
                    int(arr[i + K_FIELDS // 8])))
    return out


def _seed(rd, names=SEEDS):
    """用 nrtclass 拿一个「名字能正确解出」的 klass 当种子（它对 KHPlayerActor 是准的）"""
    try:
        import semantic as SEM
    except Exception:
        return None
    for nm in names:
        try:
            kl, _insts = SEM.klass_of(nm, top=1, limit=4, timeout=180)
        except Exception:
            continue
        if not kl:
            continue
        try:
            got = cstr(rd, u64(rd, kl + K_NAME))
        except Exception:
            continue
        if got == nm:
            return kl, nm
    return None


def build(force=False, budget=240.0, verbose=True):
    """建索引：种子 klass -> 所在段 -> 扫该段全部 klass -> 批量解名字 -> 落盘。

    ★ 性能关键：80215 个结构候选逐个 `cstr()` 是 8 万次 TCP 往返（实测 >10 分钟）。
      改成「去重 name_ptr -> 按段分桶 -> 只拉字符串所在的那几个段 -> 本地解名字」，
      总耗时从分钟级降到数秒。
    """
    global _cache
    rd = reader()
    pid = rd.pid()
    segs = maps(rd)
    sd = _seed(rd)
    if not sd:
        if verbose:
            print("[klass_index] 找不到可用种子 klass，放弃")
        rd.close()
        return {"pid": pid, "names": {}}
    seed_klass, seed_name = sd
    seg = seg_of(segs, seed_klass)
    if verbose:
        print("[klass_index] pid=%s  种子 %s klass=%#x  所在段 %#x-%#x (%.0f MB)" % (
            pid, seed_name, seed_klass, seg[0], seg[1], (seg[1] - seg[0]) / 1048576.0))
    lo, hi = seg[0], seg[1]
    t0 = time.time()
    buf = _pull(rd, lo, hi, budget=budget)
    cands = _scan(buf, lo)
    if verbose:
        print("[klass_index] 拉+扫 %.1f s，结构候选 %d 个" % (time.time() - t0, len(cands)))
    del buf

    # ---- 去重名字指针，按段分桶 ----
    name_ptrs = np.array([c[1] for c in cands], dtype=np.uint64)
    uniq = np.unique(name_ptrs)
    if verbose:
        print("[klass_index] 去重后名字指针 %d 个" % len(uniq))
    seg_bufs = {}
    score = {}
    for u in uniq[:200000]:
        a = int(u)
        s = seg_of(segs, a)
        if s is None or "r" not in s[2]:
            continue
        score[s[0]] = score.get(s[0], 0) + 1
    top = sorted(score.items(), key=lambda kv: -kv[1])[:4]
    if verbose:
        print("[klass_index] 名字串分布 top: %s" % [(hex(k), v) for k, v in top])
    for base, _n in top:
        s = seg_of(segs, base)
        if s is None:
            continue
        b = _pull(rd, s[0], min(s[1], s[0] + 64 * 1024 * 1024), budget=budget)
        seg_bufs[s[0]] = (s[0], b)
        if verbose:
            print("   已拉名字段 %#x (%.0f MB)" % (s[0], len(b) / 1048576.0))

    def local_cstr(a, n=96):
        for base, b in seg_bufs.values():
            if base <= a < base + len(b):
                off = a - base
                z = b.find(b"\x00", off, off + n)
                if z < 0:
                    z = off + n
                try:
                    return b[off:z].decode("utf-8")
                except Exception:
                    return ""
        return None          # 不在已拉段里

    # ---- 建表 ----
    table = {}
    bad = 0
    for klass, name_ptr, ns_ptr, parent, fields in cands:
        nm = local_cstr(name_ptr)
        if nm is None:
            bad += 1
            continue
        if not nm or not (nm[0].isalnum() or nm[0] in "_<`"):
            continue
        if not (0x1000 < fields < 0x800000000000):
            continue
        table.setdefault(nm, []).append({
            "klass": klass, "parent": parent, "fields": fields, "seg": lo,
            "ns": local_cstr(ns_ptr, 64) or ""})
    d = {"pid": pid, "ts": time.time(),
         "count": sum(len(v) for v in table.values()),
         "seg": [lo, hi], "seed": seed_name, "names": table}
    with open(CACHE, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False)
    _cache = d
    if verbose:
        dup = [(k, len(v)) for k, v in table.items() if len(v) > 1]
        print("[klass_index] 完成 %.1f s：%d 个类名 / %d 个 klass  (名字不在已拉段 %d)"
              "  重名 %d 个 %s" % (time.time() - t0, len(table), d["count"], bad,
                                  len(dup), dup[:8]))
        for nm in ("HealthBar", "KHPlayerActor", "KHStatusComponent", "KHPositionComponent",
                   "KHPlayerActionComponent", "IdleAction", "DynamicAction", "BeHurtAction"):
            c = get(nm)
            print("   %-24s %d 个  %s" % (nm, len(c), " ".join("%#x" % x for x in c[:4])))
    rd.close()
    return d


# ---------- 查询 ----------

def load():
    global _cache
    if _cache is None:
        if not os.path.exists(CACHE):
            return {"pid": None, "names": {}}
        with open(CACHE, "r", encoding="utf-8") as f:
            _cache = json.load(f)
    return _cache


def alive():
    """缓存是否对应当前进程"""
    import relaunch as R
    d = load()
    p = R.pid()
    return bool(p) and str(d.get("pid")) == str(p)


def recs(name):
    return load().get("names", {}).get(name, [])


def get(name):
    return [r["klass"] for r in recs(name)]


def fields(name, klass=None, clean=True, limit=512):
    """读字段表 -> [(offset, name), ...]；clean=True 过滤方法表混入项"""
    cand = recs(name)
    if not cand:
        return []
    fptr = None
    if klass is None:
        fptr = cand[0]["fields"]
    else:
        for r in cand:
            if r["klass"] == klass:
                fptr = r["fields"]
                break
    if not fptr:
        return []
    rd = reader()
    try:
        blob = rd.block_bin(fptr, 32 * limit)
    except Exception:
        rd.close()
        return []
    out = []
    for i in range(0, len(blob) - 31, 32):
        np_ = struct.unpack_from("<Q", blob, i)[0]
        if np_ == 0:
            break
        off = struct.unpack_from("<i", blob, i + 24)[0]
        s = cstr(rd, np_, 64)
        if not s or not (0 <= off < 0x40000):
            continue
        if clean and (s.startswith("_") or off < 0x10):
            continue
        out.append((off, s))
    rd.close()
    return out


def pick(name, need=(), klass=None):
    """在同名候选里挑「字段表含 need 全部名字」的那个（need 为空则挑字段最多的）。

    返回 (klass, [(offset, name)...])；失败返回 (None, [])。
    """
    cands = recs(name)
    if klass is not None:
        cands = [r for r in cands if r["klass"] == klass] or cands
    if not cands:
        return None, []
    best = (None, [])
    if not need:
        # 取字段最多的（真类字段表通常完整）
        scored = []
        for r in cands:
            fl = fields(name, klass=r["klass"])
            scored.append((len(fl), r["klass"], fl))
        scored.sort(reverse=True, key=lambda x: x[0])
        if scored:
            return scored[0][1], scored[0][2]
        return cands[0]["klass"], []
    for r in cands:
        fl = fields(name, klass=r["klass"])
        names = set(n for _o, n in fl)
        if all(n in names for n in need):
            return r["klass"], fl
        if len(fl) > len(best[1]):
            best = (r["klass"], fl)
    return best


if __name__ == "__main__":
    import sys
    if "--force" in sys.argv or not alive():
        build(force=True)
    else:
        d = load()
        print("[klass_index] 缓存有效 pid=%s  类名 %d" % (d.get("pid"), len(d.get("names", {}))))
    print()
    for nm in ("HealthBar", "KHPositionComponent", "KHStatusComponent"):
        print("=== %s 候选 %d ===" % (nm, len(get(nm))))
        for r in recs(nm):
            fl = fields(nm, klass=r["klass"])
            print("   klass=%#x fields=%d  %s" % (r["klass"], len(fl), " ".join(n for _o, n in fl[:6])))
    k, fl = pick("HealthBar", need=["curHP", "totalHP"])
    print()
    print("★ pick HealthBar(need curHP/totalHP) -> klass=%s  fields=%d" % (
        ("%#x" % k) if k else None, len(fl)))
    for off, fn in fl:
        print("   +%#06x %s" % (off, fn))
