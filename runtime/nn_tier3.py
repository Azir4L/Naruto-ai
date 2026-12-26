#!/usr/bin/env python
"""判档 v3：只用「各档独占张量名」做集合比对，并落盘内存里的名字集合。

为什么还要 v3
-------------
v2（`nn_tier2.py`）用「名字召回率」比较，结果 暗部 36/191=18.8% vs 影 31/180=17.2%
—— 差距只有 1.6 个百分点，因为内存里只捞到 37 个名字（flatbuffer 只部分命中），
共享名占绝大多数，**不构成判决**。

真正的判决依据必须是**独占名**：暗部有 40 个名字其他四档都没有，影有 29 个。
只要内存里出现其中若干，就是该档；如果两档的独占名都出现，说明同时加载了多个模型。

用法
----
    py nn_tier3.py                  # 扫并判决，落盘 models/nn/mem_names.json
    py nn_tier3.py --save mem.json  # 指定落盘路径
    py nn_tier3.py --from mem.json  # 离线复算（不再扫内存）
"""
import os
import re
import sys
import json
import argparse

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

NN = os.path.join(ROOT, "models", "nn")
TIERS = ["xiaren_2", "zhongren", "shangren", "anbu", "ying"]
CN = {"xiaren_2": "下忍", "zhongren": "中忍", "shangren": "上忍",
      "anbu": "暗部", "ying": "影"}

NEEDLE = b"actionfight_ppo"
COMMON = b"state_normalized"
MAXB = 256 * 1024


def segs(min_mb=4.0):
    import relaunch as R
    pid = int(R.pid())
    txt = R.su("cat /proc/%d/maps" % pid).stdout
    out = []
    for line in txt.splitlines():
        p = line.split(None, 5)
        if len(p) < 2:
            continue
        m, perm = p[0], p[1]
        path = p[5].strip() if len(p) >= 6 else ""
        if "r" not in perm:
            continue
        lo, hi = [int(x, 16) for x in m.split("-")]
        if hi - lo < min_mb * 1048576:
            continue
        bad = any(k in path for k in (
            "dalvik", "jit", "gralloc", "ashmem", "memfd", "EGL", "vdso", "vvar",
            "[stack]", "kgsl", ".so", ".oat", ".art", "/dev/zero", "/data/app",
            "/system", "/apex"))
        if bad:
            continue
        out.append((lo, hi, path or "anon"))
    out.sort(key=lambda t: -(t[1] - t[0]))
    return pid, out


def scan(limit_mb):
    import nrtread
    rd = nrtread.open_reader()
    pid, ss = segs(4.0)
    names = set()
    common = 0
    total = 0
    lim = limit_mb * 1048576
    for lo, hi, nm in ss:
        if total > lim:
            break
        addr = lo
        tail = b""
        while addr < hi:
            nb = min(MAXB, hi - addr)
            try:
                buf = rd.block_bin(addr, nb)
            except Exception:
                addr += nb
                tail = b""
                continue
            total += nb
            common += buf.count(COMMON)
            blob = tail + buf
            if NEEDLE in blob:
                for m in re.finditer(rb"[ -~]{8,}", blob):
                    s = m.group().decode("ascii", "ignore")
                    if "actionfight_ppo" in s:
                        names.add(s)
            tail = blob[-4096:]
            addr += nb
    print("[tier3] pid=%d 段 %d，扫 %.1f MB，模型串 %d 处，名字 %d 个"
          % (pid, len(ss), total / 1048576.0, common, len(names)))
    return pid, names, common


def judge(names):
    excl_f = os.path.join(NN, "markers_full.json")
    if not os.path.exists(excl_f):
        print("!! 先跑 tools/tier_names.py")
        return None
    excl = {k: set(v) for k, v in json.load(open(excl_f, encoding="utf-8")).items()}
    print("\n=== 各档独占名命中（判决依据）===")
    rows = []
    for t in TIERS:
        hit = sorted(names & excl[t])
        rows.append((t, len(hit), len(excl[t]), hit))
        print("  %-4s 命中 %2d/%-3d  %s" % (CN[t], len(hit), len(excl[t]),
                                            [h.split("/")[-1][:34] for h in hit[:4]]))
    rows.sort(key=lambda r: -r[1])
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mb", type=int, default=2700)
    ap.add_argument("--save", default=os.path.join(NN, "mem_names.json"))
    ap.add_argument("--from", dest="src", default=None)
    a = ap.parse_args()

    if a.src:
        d = json.load(open(a.src, encoding="utf-8"))
        names = set(d["names"])
        print("[tier3] 离线读 %s，名字 %d 个" % (a.src, len(names)))
        common = d.get("common", 1)
    else:
        pid, names, common = scan(a.mb)
        json.dump({"pid": pid, "names": sorted(names), "common": common},
                  open(a.save, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        print("[save] %s" % a.save)

    if common <= 0:
        print("\n[判读] 没有 state_normalized → 模型未加载（训练场就是这样）")
        return 1

    rows = judge(names)
    if not rows:
        return 2
    best = rows[0]
    second = rows[1]
    print()
    if best[1] == 0:
        print("[判读] 所有档独占名都 0 命中 → 内存里的名字不足以判档（被截断/改写）")
        return 3
    if best[1] == second[1]:
        print("[判读] 并列 %s/%s 各 %d → 可能同时加载了多个模型，需要按出现次数或地址分族"
              % (CN[best[0]], CN[second[0]], best[1]))
        return 4
    print("[判读] ★★ 判决：加载的是【%s】—— 独占名命中 %d/%d，第二 %s 只有 %d"
          % (CN[best[0]], best[1], len(best[2 - 1]) if False else best[2],
             CN[second[0]], second[1]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
