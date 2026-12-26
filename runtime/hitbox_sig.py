"""按「血量签名」找 `state_normalized[1008]` —— 不依赖 AI 是否在跑。

## 为什么换判据
`hitbox_mem.py` 用「每帧变化」当判据，在训练场全段只有 0.09% 变化 → 木桩不跑
游戏内置 AI，那块 buffer 根本没被写。改成**内容签名**判据：

`docs/NN_YING_ANALYSIS.md` 已确认 `state_normalized` = 6 块 × 168 维，
前 3 块我方、后 3 块对手；块内偏移 21 / 23 是高敏感「血量类」字段（与
`HealthBar +0x18 cur / +0x20 max` 的 8 字节间隔同构）。

所以把对手打掉一半血之后，buffer 里必然出现：
```
start +  j      ≈ r_self      ← 我方块0 血量字段
start +  j+168  ≈ r_self      ← 我方块1
start +  j+336  ≈ r_self      ← 我方块2
start +  j+504  ≈ r_opp       ← 对手块3
start +  j+672  ≈ r_opp       ← 对手块4
start +  j+840  ≈ r_opp       ← 对手块5
（j ∈ [0,168)，实际命中值应该就是 21 或 23）
```
这是**六个值的定点签名**，r_self=1.0、r_opp≈0.5 时几乎不可能误命中。

## 用法
    py hitbox_sig.py --damage 5        # 先打 5 发把对手打到 ~50%，再全扫
    py hitbox_sig.py --no-damage       # 用当前血量直接扫
    py hitbox_sig.py --show
"""
import argparse
import json
import os
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import htable
import nrtread
import nrt_state as S
import panel as P
import pos_quat as PQ
import relaunch as R
from nrtnet import ActClient

MODELS = os.path.join(HERE, "..", "models")
OUT = os.path.join(MODELS, "hitbox_sig.json")

CHUNK = 256 * 1024
BLOCKS, BLOCK_N = 6, 168
TOL = 3e-4


def read_seg(rd, lo, hi):
    n = (hi - lo) // 4
    buf = np.empty(n, dtype=np.float32)
    i = 0
    while i < n:
        a = lo + i * 4
        ln = min(CHUNK, (n - i) * 4)
        try:
            b = rd.block_bin(a, ln)
        except Exception:
            b = b""
        m = len(b) // 4
        if m:
            buf[i:i + m] = np.frombuffer(b[:m * 4], dtype=np.float32)
        if m < ln // 4:
            buf[i + m:i + ln // 4] = np.nan
        i += ln // 4
    return buf


def hp_state():
    """返回 (self_ratio, opp_ratio, raw)。"""
    pr = htable.read_pair()
    if not pr:
        raise RuntimeError("read_pair 失败")
    hs, ho, raw = pr
    return float(hs), float(ho), raw


def damage(act, n):
    """召唤贴身 + 打 n 发 skill1（每发 ≈ -0.118），把对手血量打下 1.0。"""
    R.tap(*P.HUD_RESET)
    time.sleep(1.7)
    R.tap(*P.OPEN, wait=0.85)
    R.tap(*P.BTN_MOVE_ENEMY, wait=1.55)
    R.tap(*P.CLOSE, wait=0.6)
    time.sleep(0.9)
    for i in range(n):
        act.send("act1 10")
        time.sleep(2.0)
        print("    第 %d 发后 hp=%s" % (i + 1, hp_state()[:2]), flush=True)


def search(arr, lo, rs, ro):
    """在一段里找六值签名，返回命中列表。"""
    n = arr.size
    if n < BLOCKS * BLOCK_N:
        return []
    # 先按对手血量值做粗筛（单次向量比较，便宜）
    with np.errstate(invalid="ignore"):
        m = np.abs(arr - ro) <= TOL
    pos = np.nonzero(m)[0]
    if pos.size == 0:
        return []
    if pos.size > 400000:
        pos = pos[:400000]
    hits = []
    seen = set()
    for p in pos:
        for j in range(BLOCK_N):
            st = int(p) - 4 * BLOCK_N - j     # p 是块3的 j 偏移 → start = p - 504 - j
            if st < 0:
                continue
            base = arr[st + j:st + j + 3 * BLOCK_N:BLOCK_N]
            opp = arr[st + j + 3 * BLOCK_N:st + j + BLOCKS * BLOCK_N:BLOCK_N]
            if base.size != 3 or opp.size != 3:
                continue
            if np.all(np.abs(base - rs) <= TOL) and np.all(np.abs(opp - ro) <= TOL):
                if st in seen:
                    continue
                seen.add(st)
                hits.append({"addr": lo + st * 4, "off": j,
                             "self": [round(float(x), 5) for x in base],
                             "opp": [round(float(x), 5) for x in opp]})
        if len(hits) >= 60:
            break
    return hits


def show():
    with open(OUT, "r", encoding="utf-8") as f:
        d = json.load(f)
    print("pid %s  ts %s  签名 %s  候选 %d"
          % (d.get("pid"), time.strftime("%H:%M:%S", time.localtime(d.get("ts", 0))),
             d.get("sig"), len(d.get("cands", []))))
    for c in d.get("cands", []):
        print("  0x%-14x off=%-3d self=%s opp=%s"
              % (c["addr"], c["off"], c["self"], c["opp"]))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--damage", type=int, default=0, help="先打几发 skill1")
    ap.add_argument("--no-damage", action="store_true")
    ap.add_argument("--show", action="store_true")
    ap.add_argument("--min-mb", type=int, default=8)
    args = ap.parse_args()

    if args.show:
        show()
        return

    rd = nrtread.open_reader()
    pid = rd.pid()
    if args.damage and not args.no_damage:
        act = ActClient()
        damage(act, args.damage)

    rs, ro, raw = hp_state()
    print("[sig] pid=%s  self_ratio=%.5f  opp_ratio=%.5f  raw=%s" % (pid, rs, ro, raw))
    if abs(rs - ro) < 0.02:
        print("[sig] 双方血量太接近，签名不唯一 —— 先 --damage 打掉一些对手血量")
        return

    todo = PQ.big_segs(min_bytes=args.min_mb * 1024 * 1024)
    print("[sig] 段 %d 个，共 %.1f MB"
          % (len(todo), sum((h - l) / 1048576.0 for l, h in todo)), flush=True)

    cands = []
    t0 = time.time()
    for i, (lo, hi) in enumerate(todo, 1):
        try:
            arr = read_seg(rd, lo, hi)
        except Exception as e:
            print("  [%d/%d] %x 跳过 %s" % (i, len(todo), lo, str(e)[:60]), flush=True)
            continue
        got = search(arr, lo, rs, ro)
        if got:
            print("  [%d/%d] %x-%x (%.1f MB) 命中 %d"
                  % (i, len(todo), lo, hi, (hi - lo) / 1048576.0, len(got)), flush=True)
            for g in got[:6]:
                print("        0x%x off=%d self=%s opp=%s"
                      % (g["addr"], g["off"], g["self"], g["opp"]), flush=True)
            cands += got
        else:
            print("  [%d/%d] %x-%x (%.1f MB) -"
                  % (i, len(todo), lo, hi, (hi - lo) / 1048576.0), flush=True)
        if len(cands) >= 200:
            break

    cands = cands[:200]
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump({"pid": pid, "ts": time.time(), "sig": [round(rs, 5), round(ro, 5)],
                   "raw": raw, "cands": cands}, f, ensure_ascii=False, indent=1)
    print("\n[done] %.1f s  候选 %d" % (time.time() - t0, len(cands)))
    show()
    print("-> %s" % OUT)


if __name__ == "__main__":
    main()
