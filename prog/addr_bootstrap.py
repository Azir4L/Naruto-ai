# -*- coding: utf-8 -*-
"""从 models/transform.json 的 sig9 地址反推 addr_live 缓存（**零全量扫描**）。

为什么需要
══════════════════════════════════════════════════════════════════════
`runtime/hb_live.py` / `hit_live.py` / `box_live.py` 全部依赖
`addr_live.ensure()` 给出的 `{self:{actor,tf,...}, opp:{...}, scene, pm}`。

但 `addr_live.ensure()` 在缓存缺失时会落到 `locate()`：
    scan_pass 全量扫 1.3~2.2 GB（走 process_vm_readv 快通道 ≥512 MB）
    → **招腾讯 TP**（2026-11-16 12:08 实测：`am_crash Native crash
      Segmentation fault`，pid 2121 → 29888）。

而 `prog/locate2.py --write` 已经把 self/opp 的 **sig9 命中地址**写进了
`models/transform.json`（走纯 dd 通道，安全）。那个地址指向
`KHTransform.m_displayPosition` 九槽块的起点，即 `tf + TF_SIG_OFF(0x20)`。

所以只要做一步：**在 tf 所在的那几个段里**找「值 == tf」的 u64，
命中处 − `ACTOR_TF(0x50)` 就是 actor。这是 `locate()` 步骤②的
「先扫 tf 所在段」快路径（历史实测 0.9 s / 48 MB），不做全量。

流程
══════════════════════════════════════════════════════════════════════
  1) 读 transform.json → pid / self_t / opp_t
  2) tf = sig9命中 − 0x20（self、opp 各一个）
  3) 只读「包含 tf 的段」（mem_dd dd 通道，累计上限 --cap-mb）
     → u64 == tf 的位置 → actor = hit − 0x50
  4) 结构自证：actor 的 klass 名以 KH 开头、actor+0x50 == tf、
     kname(tf) == "KHTransform"
  5) scene = q64(moveCom+0xb0)、pm = q64(scene+0xc8)
  6) 枚举 PM_LIST / PM_MAIN 交叉验证，写 models/addr_live.json

用法（naruto-ai/prog/ 下）
    py -u addr_bootstrap.py            # 只打印
    py -u addr_bootstrap.py --write    # 写 models/addr_live.json
"""
import json
import os
import struct
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
RT = os.path.join(HERE, "..", "runtime")
MODELS = os.path.join(HERE, "..", "models")
sys.path.insert(0, RT)
sys.path.insert(0, HERE)

import mem_dd as MD          # noqa: E402  纯 dd 通道（安全）
import klass_rebase as KR    # noqa: E402
import addr_live as A        # noqa: E402  小结构读走它（nrtread 快通道）

CH = 8 * 1048576
TF_SIG_OFF = 0x20            # TF_DISPLAY
SC = float(1 << 32)


def arg(name, d=None, cast=str):
    return cast(sys.argv[sys.argv.index(name) + 1]) if name in sys.argv else d


def load_tf():
    p = os.path.join(MODELS, "transform.json")
    d = json.load(open(p, "r", encoding="utf-8"))
    out = {}
    for side, key in (("self", "self_t"), ("opp", "opp_t")):
        v = d.get(key)
        if not v:
            continue
        try:
            hit = int(v, 16) if isinstance(v, str) else int(v)
        except Exception:
            continue
        out[side] = hit - TF_SIG_OFF
    return int(d.get("pid") or 0), out


def seg_hits(pid, tf, rows, cap_mb):
    """在包含 tf 的段里找 u64 == tf；返回 [(hit_addr, mb_read)]。"""
    segs = []
    for lo, hi, perm, nm in rows:
        if perm.startswith("r") and lo <= tf < hi:
            segs.append((lo, hi))
    if not segs:
        return [], 0.0
    pats = np.array([tf], dtype=np.uint64)
    hits, used = [], 0.0
    for lo, hi in segs:
        a = lo
        while a < hi:
            if used > cap_mb:
                print("   [cap] 已达 %.0f MB 上限，停止" % used, flush=True)
                return hits, used
            n = int(min(CH, hi - a))
            b = MD.read(pid, a, n, gap=0.0)
            if not b:
                a += n
                continue
            nb = len(b) - (len(b) % 8)
            if nb >= 8:
                w = np.frombuffer(b[:nb], dtype="<u8")
                for i in np.nonzero(np.isin(w, pats))[0]:
                    hits.append(a + int(i) * 8)
            a += max(nb, 16)
            used += n / 1048576.0
    return hits, used


def probe(pid, actor, tf):
    """结构自证：返回 actor 记录 dict 或 None。"""
    nm = A.kname(pid, actor)
    if not nm or not nm.startswith("KH"):
        return None
    got = A.q64(pid, actor + A.ACTOR_TF)
    if not got or got != tf:
        return None
    if A.kname(pid, tf) != "KHTransform":
        return None
    mo = A.motion_of(pid, actor)
    return {"actor": actor, "tf": tf, "kname": nm,
            "resID": A.il2cpp_str(pid, A.q64(pid, actor + A.ACTOR_RESID) or 0),
            "collider": A.q64(pid, actor + A.ACTOR_COLLIDER) or 0,
            "model": A.q64(pid, actor + A.ACTOR_MODEL) or 0,
            "motion": mo}


def side_of(r):
    return {"actor": r["actor"], "tf": r["tf"], "resID": r["resID"],
            "collider": r["collider"], "model": r["model"],
            "kname": r["kname"]}


def main():
    cap_mb = float(arg("--cap-mb", "256", float))
    do_write = "--write" in sys.argv
    pid, tfs = load_tf()
    if not pid or not tfs:
        raise SystemExit("transform.json 里没有 pid / self_t / opp_t，先跑 prog/locate2.py --write")
    if not MD.alive(pid):
        raise SystemExit("pid %d 不在" % pid)
    print("[tf] pid=%d  %s" % (pid, {k: hex(v) for k, v in tfs.items()}), flush=True)

    rows = KR.maps_rows(pid)
    print("[maps] %d 行" % len(rows), flush=True)

    recs = {}
    for side, tf in tfs.items():
        t0 = time.time()
        hits, used = seg_hits(pid, tf, rows, cap_mb)
        print("[ptr] %-4s tf=%#x  命中 %d 处 / 读 %.1f MB / %.1fs"
              % (side, tf, len(hits), used, time.time() - t0), flush=True)
        for h in hits:
            cand = h - A.ACTOR_TF
            if cand <= 0x1000:
                continue
            r = probe(pid, cand, tf)
            if r:
                recs[side] = r
                print("   ✔ actor=%#x  kname=%s  resID=%r  clip=%r  frame=%s/%s"
                      % (cand, r["kname"], r["resID"],
                         (r["motion"] or {}).get("clip"),
                         (r["motion"] or {}).get("frame"),
                         (r["motion"] or {}).get("total")), flush=True)
                break
        if side not in recs:
            print("   ✘ 未找到合法 actor（%d 个指针命中都不自证）" % len(hits), flush=True)

    if "self" not in recs:
        raise SystemExit("self 侧没定位到 actor，hb_live 无法工作")

    actor = recs["self"]["actor"]
    scene = A.scene_of(pid, actor)
    pm = A.q64(pid, scene + A.SCENE_PM) if scene else 0
    print("[scene] scene=%#x  pm=%#x" % (scene or 0, pm or 0), flush=True)

    # 用 playerList / mainPlayer 交叉验证（有 scene 才能做）
    if pm and pm > 0x1000:
        main_p = A.q64(pid, pm + A.PM_MAIN) or 0
        lst = A.list_of(pid, A.q64(pid, pm + A.PM_LIST), cap=32)
        print("[pm] mainPlayer=%#x  playerList n=%d" % (main_p, len(lst)), flush=True)
        for a in lst:
            nm = A.kname(pid, a)
            print("   0x%-14x %s" % (a, nm), flush=True)
        if main_p and main_p > 0x1000 and main_p != recs["self"]["actor"]:
            print("   ⚠ mainPlayer ≠ 我方 actor（我方可能不是主控位，仍按 tf 归属）", flush=True)
        if "opp" not in recs:
            for a in lst:
                if a == recs["self"]["actor"]:
                    continue
                tf = A.q64(pid, a + A.ACTOR_TF) or 0
                r = probe(pid, a, tf)
                if r:
                    recs["opp"] = r
                    print("   ✔ opp 由 playerList 补出 actor=%#x resID=%r" % (a, r["resID"]), flush=True)
                    break

    st = {"t": time.time(), "pid": pid, "how": "bootstrap(transform.sig9)",
          "n_actors": len(recs), "scene": scene, "pm": pm,
          "self": side_of(recs["self"]),
          "opp": side_of(recs["opp"]) if "opp" in recs else
                 {"actor": 0, "tf": 0, "resID": None, "collider": 0, "model": 0}}
    print("\n[RESULT] " + json.dumps({k: v for k, v in st.items() if k != "t"},
                                     ensure_ascii=False, default=str), flush=True)

    if do_write:
        d = os.path.join(MODELS, "addr_live.json")
        tmp = d + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(st, f, ensure_ascii=False, indent=1)
        os.replace(tmp, d)
        print("[written] models/addr_live.json", flush=True)
        v = A._valid(pid, A._load())
        print("[valid] _valid() = %r" % (v,), flush=True)


if __name__ == "__main__":
    main()
