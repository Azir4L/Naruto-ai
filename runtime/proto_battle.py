#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""proto_battle.py —— 在「实战 / 训练教官」里抓活的 AgentInferState。

背景：
  `libLocalAIService.so` 的 .rodata 里有完整 FileDescriptorProto，
  `AgentInferState { time_left#1(float), self_state#2(FighterState), oppo_state#3(FighterState) }`
  就是官方 AI 的全部输入。schema 已落到 `models/nn/state_schema.json`。
  训练场（自由练习）跑脚本木桩，AI 不实例化 → 抓不到；必须在训练教官/实战里抓。

判据（三层，缺一不可）：
  1. **字节模式**：`FighterState.hp`（field 12, int64 varint）→ `60 <varint>`；
     实战开局双方满血，所以 `60 a8 c9 bd 01` 一定有。
  2. **可解析**：按 schema 解出来必须是 FighterState（有 hp/mp/can_be_hit 等字段）。
  3. **活的**：隔 `--gap` 秒重读，字节**必须变**（每帧重写）。
     训练场那 29 个命中全都过不了这一关（一个字节都不动）。

用法：
    py proto_battle.py --loop 600          # 挂 10 分钟，等进战斗并抓活缓冲
    py proto_battle.py --once              # 只扫一轮
    py proto_battle.py --addr 0x... --watch 20   # 已知地址时直接盯 20 帧

输出：
    `models/nn/live_state_<ts>.jsonl`，每行一个 {t, addr, side, fields...}
"""
import argparse
import json
import os
import sys
import time

sys.path.insert(0, ".")

import nrtread
import proto_find as PF
import proto_dump as PD

HP_FULL = 3105960
MODELS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "models")
BACK = 96          # 命中点前面多读的字节（hp 不是第一条字段）
SPAN = 900         # 一条 FighterState 大致长度上界


def _read(rd, addr, back=BACK, span=SPAN):
    return rd.block_bin(addr - back, back + span)[back:]


def _ok(d):
    """解出来像不像一条 FighterState。"""
    if not isinstance(d, dict) or len(d) < 3:
        return False
    if "hp" not in d and "mp" not in d:
        return False
    hp = d.get("hp")
    if isinstance(hp, int) and not (0 <= hp <= 10 ** 8):
        return False
    return True


def scan(rd, hps=(HP_FULL,), max_segs=0):
    """扫全内存找 hp 模式，返回候选地址列表。

    `max_segs>0` 时只扫**最大**的那些匿名段（AI 的堆对象一定在大段里）。
    实测全量 2.5 GB 要 55 s，而一场战斗只有 ~120 s，扫得慢就等于没扫到。
    """
    if max_segs:
        segs = PF.segs(4.0)
        segs.sort(key=lambda s: s[1] - s[0], reverse=True)
        keep = segs[:max_segs]
        pat = bytes([(12 << 3) | 0]) + PF.varint(hps[0])
        out = []
        total = 0
        for lo, hi in keep:
            a = lo
            while a < hi:
                nb = min(PF.MAXB, hi - a)
                try:
                    buf = rd.block_bin(a, nb)
                except Exception:
                    a += nb
                    continue
                total += nb
                s = 0
                while True:
                    j = buf.find(pat, s)
                    if j < 0:
                        break
                    out.append(a + j)
                    s = j + 1
                a += nb
        print("[proto] 只扫最大 %d 段 / %.1f MB" % (max_segs, total / 1048576.0))
        return out
    return [a for a, _tag in PF.find(rd, list(hps), 4.0)]


def liveness(rd, addrs, gap=0.20, sch=None):
    """三读两比，返回 (live, stale, a0, a1)。

    为什么是三读：两读会把「这块内存刚好被释放、变成全 0/别的对象」也算成
    「会变」。实战里实测到过一个候选两读不同、三读却全是 0x00 —— 那是一次
    分配抖动，不是活缓冲。判据改成「两次比对**都有变化**，且任一拍解出来
    仍然像 FighterState」。
    """
    sch = sch or PF.load_schema()
    a0 = {a: _read(rd, a) for a in addrs}
    time.sleep(gap)
    a1 = {a: _read(rd, a) for a in addrs}
    time.sleep(gap)
    a2 = {a: _read(rd, a) for a in addrs}
    live, stale = [], []
    for a in addrs:
        d0, d1, d2 = a0[a], a1[a], a2[a]
        moved = (d0 != d1) and (d1 != d2)
        # 至少一拍能解出 FighterState 的真字段，才认它是序列化缓冲
        good = any(_ok(PD.decode(x, sch, "FighterState")) for x in (d0, d1, d2))
        (live if (moved and good) else stale).append(a)
    return live, stale, a0, a1


def dump_one(rd, addr, sch):
    raw = _read(rd, addr)
    d = PD.decode(raw, sch, "FighterState")
    d["_addr"] = hex(addr)
    d["_nfields"] = len(d)
    return d


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--loop", type=float, default=0.0, help="秒；>0 时轮询直到抓到活的")
    ap.add_argument("--addr", default="")
    ap.add_argument("--watch", type=int, default=0, help="盯已知地址 N 帧")
    ap.add_argument("--gap", type=float, default=0.20)
    ap.add_argument("--hp", type=int, default=HP_FULL,
                    help="0 = 从 htable 读双方当前血量（实战里敌人掉血后必用这个）")
    ap.add_argument("--max-segs", type=int, default=6,
                    help="只扫最大的 N 个匿名段（0 = 全量 2.5 GB / 55 s）")
    ap.add_argument("--out", default="")
    a = ap.parse_args()

    rd = nrtread.open_reader()
    sch = PF.load_schema()
    if not sch:
        print("!! 缺 models/nn/state_schema.json")
        return 1

    out_path = a.out or os.path.join(
        MODELS, "nn", "live_state_%d.jsonl" % int(time.time()))
    f = open(out_path, "w", encoding="utf-8")

    # ---- 已知地址：纯盯帧
    if a.addr and a.watch:
        addr = int(a.addr, 16)
        prev = None
        for k in range(a.watch):
            d = dump_one(rd, addr, sch)
            f.write(json.dumps(d, ensure_ascii=False, default=str) + "\n")
            ch = [] if prev is None else [
                key for key in set(prev) | set(d) if prev.get(key) != d.get(key)]
            print("[%02d] %#x hp=%s mp=%s cd1=%s changed=%d %s" % (
                k, addr, d.get("hp"), d.get("mp"), d.get("skill1_cd"),
                len(ch), ",".join(sorted(ch)[:8])))
            prev = d
            time.sleep(a.gap)
        f.close()
        print("[out] %s" % out_path)
        return 0

    # ---- 扫描模式
    deadline = time.time() + (a.loop or 1e9)
    rnd = 0
    while time.time() < deadline:
        rnd += 1
        # ★ 实战里敌人掉血后 hp 就不再是满血常数了 —— 必须每轮现读。
        hps = [a.hp]
        if not a.hp:
            try:
                import htable
                hp_s, hp_o, raw = htable.read_pair()
                hps = sorted({int(raw[0]), int(raw[2])})
                print("[r%d] 现读血量 self=%s opp=%s" % (rnd, raw[0], raw[2]))
            except Exception as ex:
                print("[r%d] 读血量失败 %s，退回满血常数" % (rnd, ex))
                hps = [HP_FULL]
        addrs = scan(rd, tuple(hps), a.max_segs)
        if not addrs:
            print("[r%d] 命中 0（不在战斗里？hp=%s）" % (rnd, hps))
            if a.once:
                break
            time.sleep(3.0)
            continue
        live, stale, a0, a1 = liveness(rd, addrs, a.gap, sch)
        print("[r%d] 命中 %d  活 %d  陈旧 %d" % (rnd, len(addrs), len(live), len(stale)))
        if live:
            for addr in live[:6]:
                d = dump_one(rd, addr, sch)
                f.write(json.dumps(d, ensure_ascii=False, default=str) + "\n")
                print("  ★ %#x  hp=%s mp=%s pos=%s cd1=%s cd2=%s prot=%s hit=%s lie=%s move=%s" % (
                    addr, d.get("hp"), d.get("mp"),
                    json.dumps(d.get("pos"), ensure_ascii=False, default=str)[:60],
                    d.get("skill1_cd"), d.get("skill2_cd"),
                    d.get("protection_level"), d.get("can_be_hit"),
                    d.get("is_liedown"), d.get("can_be_move")))
                print("     boxes=%s cur=%s" % (
                    json.dumps(d.get("be_hit_boxes"), ensure_ascii=False, default=str)[:120],
                    json.dumps(d.get("cur_skill"), ensure_ascii=False, default=str)[:120]))
            f.flush()
            print("[out] %s" % out_path)
            f.close()
            return 0
        if a.once:
            break
        time.sleep(3.0)

    f.close()
    print("[out] %s（无活缓冲）" % out_path)
    return 2


if __name__ == "__main__":
    sys.exit(main())
