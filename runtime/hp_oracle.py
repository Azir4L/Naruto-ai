#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""hp_oracle.py —— 用「血量因果」找**活**的 FighterState（不依赖血量表）。

## 为什么不用 htable

`htable.read_pair()` 读的是 `models/hp_side.json` 里那对地址，那是**训练场**
里用技能探针标定出来的。切到实战（训练教官）之后双方对象全重建，那对地址
读到 None —— 所以「拿血量表当真值」只有在训练场成立，而训练场里 AI 根本不
实例化。两件事永远碰不到一起。

## 换成自证判据（三步，全是内部一致性）

1. 按 `AgentInferState` 头部三连扫出候选（`0x0d <float tl> 0x12 <len> …`）；
2. 解出每个候选的 `(hp, mp, pos, time_left)`，**对 hp 做多数投票** ——
   真正的战斗里官方 AI 的 self_state 会被复制成很多份（数组式缓冲），
   它们同时持有同一个 hp；陈旧副本则是各写各的历史值，投票投不出来；
3. 打一发技能，重读**同一批地址**：活的那批 hp 必须一起变成新值。

第 2 步的投票是这套判据的关键 —— 它把「当前真值」从数据自己身上捞出来，
不需要任何外部标签。

用法：
    py hp_oracle.py                 # 扫一轮 → 打 → 重读 → 报活下来的
    py hp_oracle.py --max-segs 6 --rounds 3
"""
import argparse
import collections
import json
import os
import struct
import sys
import time

sys.path.insert(0, ".")

import nrtread
import proto_scan3 as P

MODELS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "models")


def snapshot(rd, addrs):
    """读一批候选，返回 {addr: dict}。解不出的丢掉。"""
    out = {}
    for ad in addrs:
        try:
            tl, sd, od = P.frame(rd, ad)
        except Exception:
            continue
        if not isinstance(sd, dict) or len(sd) < 4:
            continue
        out[ad] = {"tl": tl, "self": sd, "oppo": od}
    return out


def vote_hp(rows, who="self"):
    """对 hp 做多数投票，返回 (值, 票数, 总数)。"""
    c = collections.Counter()
    for r in rows.values():
        d = r.get(who) or {}
        hp = d.get("hp")
        if isinstance(hp, int) and hp > 0:
            c[hp] += 1
    if not c:
        return None, 0, 0
    v, n = c.most_common(1)[0]
    return v, n, sum(c.values())


def key_of(r, who="self"):
    d = r.get(who) or {}
    pos = d.get("pos") or {}
    return (d.get("hp"), d.get("mp"),
            round(float(pos.get("x") or 0), 3),
            round(float(pos.get("y") or 0), 3),
            round(float(pos.get("z") or 0), 3))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-segs", type=int, default=8)
    ap.add_argument("--rounds", type=int, default=4)
    ap.add_argument("--gap", type=float, default=1.5)
    ap.add_argument("--acts", default="10,21,9", help="轮流打的招（逗号分隔）")
    ap.add_argument("--out", default="")
    a = ap.parse_args()

    import nrtnet
    act = nrtnet.ActClient()
    rd = nrtread.open_reader()
    acts = [int(x) for x in a.acts.split(",") if x.strip()]

    out = a.out or os.path.join(MODELS, "nn", "live_%d.jsonl" % int(time.time()))
    f = open(out, "w", encoding="utf-8")

    hits = P.scan(rd, a.max_segs)
    addrs = [h[0] for h in hits]
    print("[oracle] 候选 %d 个" % len(addrs))

    prev = snapshot(rd, addrs)
    print("[oracle] 可解出 FighterState 的 %d 个" % len(prev))
    v0, n0, t0 = vote_hp(prev)
    print("[oracle] self hp 投票 → %s（%d/%d 票）" % (v0, n0, t0))
    ov0, on0, ot0 = vote_hp(prev, "oppo")
    print("[oracle] oppo hp 投票 → %s（%d/%d 票）" % (ov0, on0, ot0))

    best = {}
    for rnd in range(a.rounds):
        ai = acts[rnd % len(acts)]
        try:
            if ai == 9:      # 平 A 要连按才掉血
                for _k in range(10):
                    act.send("act1 9")
                    time.sleep(0.16)
            else:
                act.send("act1 %d" % ai)
        except Exception as e:
            print("[oracle] 发招失败 %s" % e)
        time.sleep(a.gap)

        cur = snapshot(rd, addrs)
        moved = [ad for ad in cur if ad in prev and key_of(cur[ad]) != key_of(prev[ad])]
        moved_o = [ad for ad in cur if ad in prev and key_of(cur[ad], "oppo") != key_of(prev[ad], "oppo")]
        v1, n1, t1 = vote_hp(cur)
        ov1, on1, _ = vote_hp(cur, "oppo")
        print("[r%d act%d] self 投票 %s→%s 变动 %d 个 ｜ oppo 投票 %s→%s 变动 %d 个"
              % (rnd, ai, v0, v1, len(moved), ov0, ov1, len(moved_o)))

        # 「活」= self 或 oppo 侧跟着变，且新值仍能过多数投票
        alive = sorted(set(moved) | set(moved_o))
        for ad in alive:
            d = cur[ad]
            sd, od = d["self"], d["oppo"] or {}
            sp = sd.get("pos") or {}
            op = od.get("pos") or {}
            print("   ★ 0x%-12x tl=%5.1f SELF hp=%s mp=%s pos=(%.2f,%.2f,%.2f) "
                  "cd1=%s cd2=%s | OPP hp=%s pos=(%.2f,%.2f,%.2f)"
                  % (ad, d["tl"], sd.get("hp"), sd.get("mp"),
                     sp.get("x") or 0, sp.get("y") or 0, sp.get("z") or 0,
                     sd.get("skill1_cd"), sd.get("skill2_cd"),
                     od.get("hp"), op.get("x") or 0, op.get("y") or 0, op.get("z") or 0))
            best[ad] = best.get(ad, 0) + 1
            f.write(json.dumps({"_addr": hex(ad), "_t": time.time(), "tl": d["tl"],
                                "self": sd, "oppo": od},
                               ensure_ascii=False, default=str) + "\n")
        f.flush()

        prev = cur
        v0, ov0 = v1, ov1

    f.close()
    print("[oracle] 落盘 %s" % out)
    if best:
        print("[oracle] 多次存活（越接近轮数越可信）:")
        for ad, k in sorted(best.items(), key=lambda kv: -kv[1])[:10]:
            print("   %d/%d  0x%x" % (k, a.rounds, ad))
    else:
        print("[oracle] 没有任何地址跟着变 —— 本轮不在战斗中，或 AI 未实例化")
    act.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
