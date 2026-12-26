#!/usr/bin/env python
"""判档 v6（双判据交叉验证）：一次扫描，同时给出两个独立判决。

判据 1 —— TFL3 文件头前缀匹配
    内存里找 `TFL3` magic（前 4 字节是 root offset），把该位置视为模型缓冲区起点，
    取锚点后 N 字节与五档文件的前 N 字节求**最长公共前缀**。
    实测：暗部 2240 字节，影只有 44 字节 —— 因为 44 字节后两档的 flatbuffer
    偏移表就分叉了，所以这是「模型结构指纹」，不会因为局部缺失而失效。

判据 2 —— state_normalized 周围窗口匹配
    内存里找 `state_normalized` 字符串，取 ±WIN 字节上下文，到五档文件里
    **在各自该字符串出现的位置**上比对同样窗口，逐字节相同者胜。

两个判据必须指向同一档才算通过（否则报「判据冲突」，不许下结论）。

用法
----
    py nn_tier6.py                  # 交互式：要求在战斗中运行
    py nn_tier6.py --span 2700      # 扫描上限 MB
    py nn_tier6.py --win 8192       # 判据 2 的窗口（每侧字节）
    py nn_tier6.py --tag run1       # 结果落盘后缀
"""
import os
import sys
import json
import time
import argparse

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

NN = os.path.join(ROOT, "models", "nn")
TIERS = ["xiaren_2", "zhongren", "shangren", "anbu", "ying"]
CN = {"xiaren_2": "下忍", "zhongren": "中忍", "shangren": "上忍",
      "anbu": "暗部", "ying": "影"}
MAGIC = b"TFL3"
STATE = b"state_normalized"
NEEDLE = b"actionfight_ppo"
MAXB = 256 * 1024
MIN_HEAD = 256      # 判据 1：最长公共前缀至少要这么长，否则视为「读到的不是模型头」
MIN_GAP = 512       # 判据 1：第一名与第二名至少要差这么多字节，否则视为无判别力
MIN_EXCL = 2        # 判据 2：独占名至少命中这么多个，否则视为无判别力


def segs(min_mb=4.0):
    import relaunch as R
    pid = int(R.pid())
    txt = R.su("cat /proc/%d/maps" % pid).stdout
    out = []
    for line in txt.splitlines():
        p = line.split(None, 5)
        if len(p) < 2:
            continue
        mp, perm = p[0], p[1]
        path = p[5].strip() if len(p) >= 6 else ""
        if "r" not in perm:
            continue
        lo, hi = [int(x, 16) for x in mp.split("-")]
        if hi - lo < min_mb * 1048576:
            continue
        bad = any(k in path for k in (
            "dalvik", "jit-cache", "jit-zygote", "gralloc", "ashmem", "memfd",
            "EGL", "vdso", "vvar", "[stack]", "kgsl", ".oat", ".art",
            "/dev/zero", "/data/app", "/system", "/apex", "/dev/fastpipe"))
        if bad:
            continue
        out.append((lo, hi, path or "anon"))
    out.sort(key=lambda t: -(t[1] - t[0]))
    return pid, out


def scan(limit_mb):
    """一次扫描，收集 TFL3 锚点与 state_normalized 锚点。"""
    import nrtread
    rd = nrtread.open_reader()
    pid, ss = segs(4.0)
    tfl, sts = [], []
    total = 0
    lim = limit_mb * 1048576
    for lo, hi, nm in ss:
        if total > lim:
            break
        addr = lo
        tail = b""
        tail_off = lo
        while addr < hi:
            nb = min(MAXB, hi - addr)
            try:
                buf = rd.block_bin(addr, nb)
            except Exception:
                addr += nb
                tail = b""
                tail_off = addr
                continue
            total += nb
            blob = tail + buf
            base = tail_off
            i = blob.find(MAGIC)
            while i >= 0:
                tfl.append(base + i - 4)
                i = blob.find(MAGIC, i + 1)
            i = blob.find(STATE)
            while i >= 0:
                sts.append(base + i)
                i = blob.find(STATE, i + 1)
            keep = min(4096, len(blob))
            tail = blob[-keep:] if keep else b""
            tail_off = addr + nb - keep
            addr += nb
    print("[tier6] pid=%d 段 %d，扫 %.1f MB，TFL3 %d 处，state_normalized %d 处"
          % (pid, len(ss), total / 1048576.0, len(tfl), len(sts)))
    return pid, tfl, sts, total


def dump(addr, size):
    import nrtread
    rd = nrtread.open_reader()
    out = bytearray()
    a, end = addr, addr + size
    while a < end:
        nb = min(MAXB, end - a)
        try:
            b = rd.block_bin(a, nb)
        except Exception:
            return None
        if not b:
            return None
        out.extend(b)
        a += nb
    return bytes(out)


def common_prefix(a, b):
    n = 0
    m = min(len(a), len(b))
    while n < m and a[n] == b[n]:
        n += 1
    return n


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--span", type=int, default=2700)
    ap.add_argument("--win", type=int, default=8192)
    ap.add_argument("--ctx-mb", type=float, default=4.0,
                    help="判据 2 在 TFL3 锚点周围取多少 MB 找张量名（默认 4）")
    ap.add_argument("--tag", default="")
    a = ap.parse_args()

    files = {}
    for t in TIERS:
        files[t] = open(os.path.join(NN, "pata_ai_%s_model.tflite" % t), "rb").read()

    pid, tfl, sts, total = scan(a.span)
    out = {"pid": pid, "tfl3": len(tfl), "state": len(sts), "tag": a.tag}

    # ---------- 判据 1 ----------
    print("\n=== 判据 1：TFL3 头前缀匹配（取 4096 字节）===")
    v1 = None
    if not tfl:
        print("  没有 TFL3 → 模型未加载")
    else:
        for addr in tfl[:4]:
            head = dump(addr, 4096)
            if head is None:
                print("  0x%x 读失败" % addr)
                continue
            row = [(t, common_prefix(head, files[t][:4096])) for t in TIERS]
            row.sort(key=lambda r: -r[1])
            gap = row[0][1] - row[1][1]
            # ★ 全零 / 差距过小一律判「无效」——之前把 0>0 的最小下标当成「下忍」，是脚本自己的 bug
            ok = row[0][1] >= MIN_HEAD and gap >= MIN_GAP
            print("  0x%x: %s   gap=%d %s" % (
                addr, "  ".join("%s=%d" % (CN[t], n) for t, n in row), gap,
                "" if ok else "← 无效（无判别力）"))
            if ok and v1 is None:
                v1 = row[0][0]
                v1_gap = gap
        out["v1"] = v1
        out["v1_gap"] = v1_gap if v1 else None

    # ---------- 判据 2：各档「独占张量名」集合命中 ----------
    # ★ 曾经的「state_normalized 周围窗口逐字节比对」已废弃：实测只有 2/16384 字节一致，
    #   说明模型在内存里被重序列化（字符串表位置变了），窗口比对没有意义。
    #   改用 markers_full.json 里的独占名（暗部 40 个、影 29 个，互不重叠）。
    print("\n=== 判据 2：各档独占张量名集合命中 ===")
    v2 = None
    excl_f = os.path.join(NN, "markers_full.json")
    if not os.path.exists(excl_f):
        print("  缺 markers_full.json（先跑 tools/tier_names.py）")
    elif not tfl:
        print("  没有 TFL3 → 模型未加载")
    else:
        import re as _re
        # ★ 取样位置改到 TFL3 锚点周围：模型缓冲区 15 MB，锚点就在起点。
        #   之前围绕 state_normalized 取样是错的——实测那个位置附近一个名字都没有
        #   （模型在内存里被重序列化，字符串表搬到了别处）。
        mnames = set()
        span = a.ctx_mb * 1048576
        for anchor in tfl[:3]:
            ctx = dump(max(anchor - 65536, 0), span)
            if not ctx:
                continue
            for m in _re.finditer(rb"[ -~]{8,}", ctx):
                s = m.group().decode("ascii", "ignore")
                if "actionfight_ppo" in s or "embeds" in s:
                    mnames.add(s)
        excl = {k: set(v) for k, v in
                json.load(open(excl_f, encoding="utf-8")).items()}
        row2 = []
        for t in TIERS:
            hit = sorted(mnames & excl[t])
            row2.append((t, len(hit), len(excl[t]), hit))
        row2.sort(key=lambda r: -r[1])
        print("  在 %d 个 TFL3 锚点周围 ±%.1f MB 捞到 %d 个名字"
              % (min(3, len(tfl)), a.ctx_mb, len(mnames)))
        best2, second2 = row2[0][1], (row2[1][1] if len(row2) > 1 else 0)
        ok2 = best2 >= MIN_EXCL and best2 > second2
        for t, n, tot, hit in row2:
            print("    %-4s 独占名命中 %2d/%-3d  %s" % (
                CN[t], n, tot, [h.split("/")[-1][:26] for h in hit[:3]]))
        print("  最高 %d / 次高 %d → %s" % (
            best2, second2, "有效" if ok2 else "无效（无判别力）"))
        v2 = row2[0][0] if ok2 else None
        out["v2"] = v2
        out["v2_hits"] = [(t, n, tot) for t, n, tot, _ in row2]

    # ---------- 联合判决 ----------
    print("\n=== 联合判决 ===")
    print("  判据1（文件头前缀）: %s" % (CN[v1] if v1 else "无"))
    print("  判据2（状态串窗口）: %s" % (CN[v2] if v2 else "无"))
    if v1 and v2 and v1 == v2:
        print("  ★★★ 两判据一致 → 加载的是【%s】" % CN[v1])
        out["verdict"] = v1
        rc = 0
    elif v1 and v2:
        print("  !! 判据冲突（%s vs %s）→ 不下结论" % (CN[v1], CN[v2]))
        out["verdict"] = None
        rc = 4
    else:
        print("  判据不全 → 不下结论")
        out["verdict"] = None
        rc = 1

    p = os.path.join(NN, "tier6_%s%s.json" % (time.strftime("%m%d-%H%M%S"), a.tag))
    json.dump(out, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("  [save] %s" % p)
    return rc


if __name__ == "__main__":
    sys.exit(main())
