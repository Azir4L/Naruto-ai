"""敌方坐标第七版：**站内差分**（self 完全不动，只有召唤这一个变量）。

## 前六版为什么全灭

前六版都在做**跨站位**比较（S0 vs S1），而两个站位之间我走了路。
走路会把 self 坐标广播进对象池 —— 于是差分结果里塞满了
「A=self_old → B=self_new」的缓存副本，真身在噪音里挑不出来。

第六版修好了「召唤是否真的生效」（用血量判，`hp_opp 1.0 → 0.889`），
但它仍然只做了跨站位比较，所以还是 0 命中。

## 本版的判据

**全程不走路**：走到墙 → 停车 → A 快照 → 召唤 → B 快照。
self 一 byte 都没变，所以所有 self-broadcast 缓存差分后都是 0，自动被剔除。

候选必须满足：
- 跳变 `|B−A| > JUMP=1.0`（召唤是瞬移，不是插值）
- B 在场地内 `|x|<9`、`|y|,|z|<6.5`（杀掉「self ± 偏移」算出来的越界目标点）
- B 距我 `NEAR=2.6` 以内（召唤落点贴着我）
- 记录结构签名：`A[i-1] == 0.0` 且 `A[i+3] == 0.0`（位置三元组在 stride 0x18 记录的 +8 处）

并把「高度 ≈ 1.3」（迪达拉浮空）作为**排序**而非过滤条件。

## 扫描范围

只扫三个段（共约 340 MB），不是全部 1.4 GB：
- `0x76e670000000`（192 MB，我方坐标所在段）
- `0x76e5a0107000`（140 MB，历史候选出现过的段）
- 敌方 HealthBar 小段（7.6 MB，`big_segs` 拿不到）

用法：
    py pos_opp7.py --dump
    py pos_opp7.py --analyze
"""
import argparse
import json
import os
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import nrtread            # noqa: E402
import pos_rebuild as PR  # noqa: E402
import relaunch as R      # noqa: E402

MAXB = 256 * 1024
NPZ = os.path.join(HERE, "..", "models", "opp_pos7_raw.npz")
CACHE = os.path.join(HERE, "..", "models", "pos_field.json")

SEGS = [
    (0x76e670000000, 0x76e67c000000),   # 192 MB 我方所在段
    (0x76e5a0107000, 0x76e5ae03b000),   # 140 MB 历史候选段
    (0x76e5a7de7000, 0x76e5a8577000),   # 敌方 HealthBar 小段
]

ARENA_X = 9.0
BOX_Y = 6.5
BOX_Z = 6.5
NEAR = 2.6
JUMP = 1.0
SQ2 = 1.41421356


def self_p(rd, s):
    return np.array(rd.read_f32([s, s + 4, s + 8]), dtype=np.float32)


def gd(a, b):
    return float(np.sqrt((a[0] - b[0]) ** 2 + ((a[1] + a[2] - b[1] - b[2]) / SQ2) ** 2))


def snap(rd, lo, hi):
    parts = []
    a = lo
    while a < hi:
        n = min(MAXB, hi - a)
        try:
            parts.append(rd.block_bin(a, n))
        except Exception:
            parts.append(b"\x00" * n)
        a += n
    buf = b"".join(parts)
    if len(buf) % 4:
        buf = buf[:-(len(buf) % 4)]
    return np.frombuffer(buf, dtype="<f4").copy()


def hp_pair():
    import htable
    s, o, raw = htable.read_pair()
    return float(s), float(o), raw


def summon_ok(act, tries=4, verbose=True):
    """召唤 → skill1 打中判定是否真的生效（血量掉 = 敌人确实被拉过来了）。"""
    import panel as P
    for k in range(tries):
        R.tap(*P.OPEN, wait=0.9)
        R.tap(*P.BTN_MOVE_ENEMY, wait=1.3)
        R.tap(*P.CLOSE, wait=0.8)
        time.sleep(0.4)
        _, ho0, _ = hp_pair()
        act.send("act1 10")
        time.sleep(1.15)
        _, ho1, _ = hp_pair()
        hit = ho1 < ho0 - 0.002
        if verbose:
            print("[opp7] 召唤 try%d  hp_opp %.4f -> %.4f  %s" % (k + 1, ho0, ho1, "OK" if hit else "miss"))
        if hit:
            return True
    return False


def walk_to_wall(act, rd, s, side):
    d = 2 if side > 0 else 6
    last = None
    for _ in range(8):
        PR.move(act, d, 2.0)
        time.sleep(0.3)
        cur = self_p(rd, s)
        if last is not None and abs(cur[0] - last[0]) < 0.15:
            break
        last = cur
    return self_p(rd, s)


def collect(path):
    cache = json.load(open(CACHE, encoding="utf-8"))
    s = int(cache["self_cur"], 16)
    rd = nrtread.open_reader()
    act = PR.act_client()
    print("[opp7] self=0x%x  当前 %s" % (s, tuple(np.round(self_p(rd, s), 3))))

    # 1) 顶 +x 墙，然后**全程不走路**
    sp = walk_to_wall(act, rd, s, +1)
    print("[opp7] 到墙 self=%s（此后不再走路）" % (tuple(np.round(sp, 2)),))
    time.sleep(0.5)

    # 2) A 快照
    t0 = time.time()
    A = [snap(rd, lo, hi) for lo, hi in SEGS]
    print("[opp7] A 快照完成 %.1fs  %d floats" % (time.time() - t0, sum(a.size for a in A)))

    # 3) 召唤（血量验证）
    if not summon_ok(act):
        print("[opp7] 四次召唤都没命中，放弃（不落脏数据）")
        return 1
    time.sleep(0.5)
    sp_after = self_p(rd, s)
    if abs(sp_after[0] - sp[0]) > 0.05:
        print("[opp7] 警告：self 动了 %.2f（技能击退？）" % abs(sp_after[0] - sp[0]))

    # 4) B 快照
    B = [snap(rd, lo, hi) for lo, hi in SEGS]
    print("[opp7] B 快照完成 self=%s" % (tuple(np.round(sp_after, 2)),))

    # 5) 就地差分，只留候选
    out = {"addr": [], "A": [], "B": [], "self": sp_after}
    for k, ((lo, hi), a, b) in enumerate(zip(SEGS, A, B)):
        n = min(a.size, b.size)
        i = np.arange(1, n - 3)
        with np.errstate(invalid="ignore", over="ignore"):
            pa = np.stack([a[i], a[i + 1], a[i + 2]], 1)
            pb = np.stack([b[i], b[i + 1], b[i + 2]], 1)
            fin = np.isfinite(pa).all(1) & np.isfinite(pb).all(1)
            struct = (a[i - 1] == 0.0) & (a[i + 3] == 0.0)
            jump = np.sqrt(((pa - pb) ** 2).sum(1))
            inbox = ((np.abs(pb[:, 0]) < ARENA_X) & (np.abs(pb[:, 1]) < BOX_Y) & (np.abs(pb[:, 2]) < BOX_Z))
            d = np.sqrt((pb[:, 0] - sp_after[0]) ** 2 + ((pb[:, 1] + pb[:, 2] - sp_after[1] - sp_after[2]) / SQ2) ** 2)
            ok = fin & struct & (jump > JUMP) & inbox & (d < NEAR)
        idx = np.nonzero(ok)[0]
        print("[opp7] 段 %d (0x%x..0x%x) 候选 %d 个" % (k, lo, hi, idx.size))
        for j in idx:
            j = int(j)
            out["addr"].append(lo + int(i[j]) * 4)
            out["A"].append(pa[j])
            out["B"].append(pb[j])
        del a, b
        A[k] = None
        B[k] = None
    np.savez_compressed(path,
                        addr=np.array(out["addr"], dtype=np.uint64),
                        A=np.array(out["A"], dtype=np.float32),
                        B=np.array(out["B"], dtype=np.float32),
                        self_=sp_after)
    print("[opp7] 落盘 %s（%d 个候选）" % (path, len(out["addr"])))
    return 0 if len(out["addr"]) else 2


def analyze(path, limit=40):
    z = np.load(path)
    addr, A, B, sp = z["addr"], z["A"], z["B"], z["self_"]
    if not addr.size:
        print("[opp7] 没有候选")
        return []
    jump = np.sqrt(((A - B) ** 2).sum(1))
    d = np.sqrt((B[:, 0] - sp[0]) ** 2 + ((B[:, 1] + B[:, 2] - sp[1] - sp[2]) / SQ2) ** 2)
    h = (B[:, 1] - B[:, 2]) / SQ2
    order = np.lexsort((-jump, np.abs(h - 1.3)))
    print("[opp7] self=%s  候选 %d 个（按「高度≈1.3」优先、跳变降序）" % (tuple(np.round(sp, 2)), addr.size))
    for o in order[:limit]:
        print("  0x%012x 跳%5.2f 距我 %.2f 高%+.2f  A=%s B=%s"
              % (int(addr[o]), jump[o], d[o], h[o],
                 tuple(np.round(A[o], 2)), tuple(np.round(B[o], 2))))
    return order


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dump", action="store_true")
    ap.add_argument("--analyze", action="store_true")
    ap.add_argument("--limit", type=int, default=40)
    a = ap.parse_args()
    if a.dump:
        rc = collect(NPZ)
        if rc and os.path.exists(NPZ):
            analyze(NPZ, a.limit)
        return rc
    if os.path.exists(NPZ):
        analyze(NPZ, a.limit)
    else:
        print("[opp7] 没有 %s，先 --dump" % NPZ)
    return 0


if __name__ == "__main__":
    sys.exit(main())
