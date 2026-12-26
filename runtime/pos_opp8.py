"""敌方坐标第八版：**复位到出生点 → A → 召唤 → B**，双端都有独立验证。

## 为什么前七版都收敛不了

第七版做对了「全程不走路」（self 一 byte 不动，self-broadcast 缓存自动归零），
但差分结果里有 **615 个候选**，因为「召唤落点」这个值会被广播到几十个对象池槽位，
而且上一次召唤的落点还留在内存里当 A 值。于是没法判断哪个是实时 Transform。

## 本版加的强约束：把 A 端也钉死在已知值上

短按复位会把敌人**送回出生点并回满血**，这两件事都能独立验证：

    A 端验证：hp_opp 回到 1.0000（血量）    → 复位真的生效了
    B 端验证：hp_opp 降到 ~0.86（被 skill1 打中）→ 召唤真的生效了

所以 A 必须≈出生点、B 必须贴在我身边，**两端都是已知量的候选才是真身**。
这比只约束 B 端强得多 —— 落点缓存只有 B 端正确，A 端是上次的落点或垃圾。

## 判据

- A ≈ SPAWN=(4.0,-2.0,2.8)，容差 `SPAWN_TOL=1.0`（出生点各版本略有差异）
- B 在场地内 `|x|<9`、`|y|,|z|<6.5`
- B 距我 `NEAR=2.6` 以内
- 跳变 `> JUMP=2.0`
- 记录结构签名：`A[i-1]==0.0` 且 `A[i+3]==0.0`

用法：
    py pos_opp8.py --dump
    py pos_opp8.py --analyze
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
NPZ = os.path.join(HERE, "..", "models", "opp_pos8_raw.npz")
CACHE = os.path.join(HERE, "..", "models", "pos_field.json")

SEGS = [
    (0x76e670000000, 0x76e67c000000),   # 192 MB 我方所在段
    (0x76e5a0107000, 0x76e5ae03b000),   # 140 MB 历史候选段
    (0x76e5a7de7000, 0x76e5a8577000),   # 敌方 HealthBar 小段
]

SPAWN = (4.0, -2.0, 2.8)
SPAWN_TOL = 1.0
ARENA_X = 9.0
BOX_Y = 6.5
BOX_Z = 6.5
NEAR = 2.6
JUMP = 2.0
SQ2 = 1.41421356


def self_p(rd, s):
    return np.array(rd.read_f32([s, s + 4, s + 8]), dtype=np.float32)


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


def reset_ok(tries=3):
    """短按复位 → 敌人血量必须回满。返回是否成功。"""
    for k in range(tries):
        _, ho0, _ = hp_pair()
        R.tap(1024, 88, wait=1.6)
        time.sleep(1.0)
        _, ho1, _ = hp_pair()
        print("[opp8] 复位 try%d  hp_opp %.4f -> %.4f  %s"
              % (k + 1, ho0, ho1, "OK" if ho1 > 0.995 else "retry"))
        if ho1 > 0.995:
            return True
    return False


def summon_ok(act, tries=4):
    """召唤 → skill1 打中判定是否真的生效。"""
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
        print("[opp8] 召唤 try%d  hp_opp %.4f -> %.4f  %s" % (k + 1, ho0, ho1, "OK" if hit else "miss"))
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

    # 1) 先走到 +x 墙，之后全程不走路
    sp = walk_to_wall(act, rd, s, +1)
    print("[opp8] 到墙 self=%s（此后不再走路）" % (tuple(np.round(sp, 2)),))

    # 2) 复位：敌人回出生点 + 回满血（A 端验证）
    if not reset_ok():
        print("[opp8] 复位三次都没回满血，放弃")
        return 1
    time.sleep(1.2)
    A = [snap(rd, lo, hi) for lo, hi in SEGS]
    print("[opp8] A 快照完成（敌人应在出生点 %s）" % (SPAWN,))

    # 3) 召唤（B 端验证）
    if not summon_ok(act):
        print("[opp8] 四次召唤都没命中，放弃")
        return 1
    time.sleep(0.5)
    sp2 = self_p(rd, s)
    if abs(sp2[0] - sp[0]) > 0.3:
        print("[opp8] 警告：self 被推开 %.2f" % abs(sp2[0] - sp[0]))
    B = [snap(rd, lo, hi) for lo, hi in SEGS]
    print("[opp8] B 快照完成 self=%s（敌人应贴在我身边）" % (tuple(np.round(sp2, 2)),))

    # 4) 就地差分（只留窄候选，落盘很小）
    addr_l, A_l, B_l = [], [], []
    for k, ((lo, hi), a, b) in enumerate(zip(SEGS, A, B)):
        n = min(a.size, b.size)
        i = np.arange(1, n - 3)
        with np.errstate(invalid="ignore", over="ignore"):
            pa = np.stack([a[i], a[i + 1], a[i + 2]], 1)
            pb = np.stack([b[i], b[i + 1], b[i + 2]], 1)
            fin = np.isfinite(pa).all(1) & np.isfinite(pb).all(1)
            struct = (a[i - 1] == 0.0) & (a[i + 3] == 0.0)
            near_spawn = np.abs(pa - np.array(SPAWN, dtype=np.float32)).max(1) < SPAWN_TOL
            jump = np.sqrt(((pa - pb) ** 2).sum(1))
            inbox = ((np.abs(pb[:, 0]) < ARENA_X) & (np.abs(pb[:, 1]) < BOX_Y) & (np.abs(pb[:, 2]) < BOX_Z))
            d = np.sqrt((pb[:, 0] - sp2[0]) ** 2 + ((pb[:, 1] + pb[:, 2] - sp2[1] - sp2[2]) / SQ2) ** 2)
            ok = fin & struct & near_spawn & (jump > JUMP) & inbox & (d < NEAR)
        idx = np.nonzero(ok)[0]
        print("[opp8] 段 %d 候选 %d 个（出生点门 %d / 结构门 %d）"
              % (k, idx.size, int((fin & near_spawn).sum()), int((fin & struct).sum())))
        for j in idx:
            j = int(j)
            addr_l.append(lo + int(i[j]) * 4)
            A_l.append(pa[j])
            B_l.append(pb[j])
        del a, b
        A[k] = None
        B[k] = None
    np.savez_compressed(path,
                        addr=np.array(addr_l, dtype=np.uint64),
                        A=np.array(A_l, dtype=np.float32),
                        B=np.array(B_l, dtype=np.float32),
                        self_=sp2)
    print("[opp8] 落盘 %s（%d 个候选）" % (path, len(addr_l)))
    return 0 if addr_l else 2


def analyze(path, limit=40):
    z = np.load(path)
    addr, A, B, sp = z["addr"], z["A"], z["B"], z["self_"]
    if not addr.size:
        print("[opp8] 没有候选")
        return []
    jump = np.sqrt(((A - B) ** 2).sum(1))
    d = np.sqrt((B[:, 0] - sp[0]) ** 2 + ((B[:, 1] + B[:, 2] - sp[1] - sp[2]) / SQ2) ** 2)
    h = (B[:, 1] - B[:, 2]) / SQ2
    order = np.argsort(-jump)
    print("[opp8] self=%s  候选 %d 个" % (tuple(np.round(sp, 2)), addr.size))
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
        if os.path.exists(NPZ):
            analyze(NPZ, a.limit)
        return rc
    if os.path.exists(NPZ):
        analyze(NPZ, a.limit)
    else:
        print("[opp8] 没有 %s，先 --dump" % NPZ)
    return 0


if __name__ == "__main__":
    sys.exit(main())
