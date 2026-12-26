# -*- coding: utf-8 -*-
"""proto_wait.py —— 蹲守 + 连续采集（一局接一局，全程不看画面）。

为什么要它
----------
用户点「出战」后，战斗只持续几十秒到两分钟。任何「先截图 → 我识图 → 再决定」
的流程都来不及（m34499 用户原话：「你识图太慢了…还是你先准备好，然后叫我点
出战吧」）。这个脚本反过来：**先跑起来等**，检测到战斗就立刻用 12 Hz 采，
掉线只重试不退出，一局打完继续等下一局。

三处关键设计（都是踩坑改出来的）
--------------------------------
1. **块差分定位**：热段 17 MB / 274 个 64 KB 块，两拍差分 1.5 s，只保留「有字节
   变了」的脏块（实测 23 个）。之前扫全进程 2458 MB 要 40 s，一局都打完了。
2. **消息起点而非 hp 字段**：每条 `FighterState` 以 `08 <varint char_id> 12 <len>`
   开头（field1 char_id / field2 pos）。直接解起点得到 31 字段，
   不需要 `dec_wide` 的 1400 次偏移试解。char_id 是**资源 ID**（90095025），
   所以 `cid_max` 必须放大到 2**32，设成 200000 会把真对象全过滤掉。
3. **64 KB 对齐读**：`block_bin` 小于 64 KB 时被约 40 ms 固定开销吃掉
   （300 B→37.8 ms，64 KB→1.6 ms）。每帧从 44 ms 降到 2.2 ms。

用法
----
    py proto_wait.py --dur 150 --wait 1800           # 等到开打后采 150 秒
    py proto_wait.py --dur 150 --wait 1800 --ep 3   # 最多连采 3 局
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import nrtread as NR
import relaunch as R

import proto_find as PF
import proto_live2 as PL
import proto_fast as FX


def wait_battle(rd, sch, deadline, quiet=False):
    """等到出现活的战斗对象。返回 (msg_addr, 变化字段) 或 (None, set())。

    ★ 每轮 probe 只打印一行进度（不是十几行候选表），否则蹲守 30 分钟会刷出
      几千行，把日志撑爆也把 token 烧光。
    """
    rounds = 0
    t0 = time.time()
    while time.time() < deadline:
        rounds += 1
        msg, mv = FX.probe(rd, sch, ticks=4, gap=0.25, quiet=True)
        if msg:
            d, k = FX.dec_fast(rd, msg, sch, span=2600)
            if d and k >= 20 and len(mv) >= 2:
                if not quiet:
                    print("[wait]   候选 0x%x %d 字段 变 %d"
                          % (msg, k, len(mv)), flush=True)
                return msg, mv
        if rounds % 10 == 0 and not quiet:
            print("[wait]   …等 %.0fs（第 %d 轮）" % (time.time() - t0, rounds), flush=True)
        time.sleep(0.4)
    return None, set()


def capture(rd, sch, addr, dur, hz, refind, f, ep, quiet=False):
    """采一局。返回 (帧数, 是否因为战斗结束而退出)。"""
    dt = 1.0 / max(1.0, hz)
    t0 = time.time()
    nxt = t0 + refind
    n = 0
    miss = 0
    lost = 0
    while time.time() - t0 < dur:
        ts = time.time()
        d, k = FX.dec_fast(rd, addr, sch, span=2600)
        if d and k >= 20:
            miss = 0
            rec = FX.flat(d, ts - t0, addr)
            rec["ep"] = ep
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            n += 1
            if n % 50 == 0:
                f.flush()
        else:
            miss += 1
            lost += 1
        if miss >= 2 or time.time() >= nxt:
            nxt = time.time() + refind
            miss = 0
            try:
                d2, k2, nmsg = FX.dec_wide_fast(rd, addr, sch, back=0x1000, span=0x6000, scan=0x2000)
                if d2 and k2 >= 20:
                    if nmsg != addr and not quiet:
                        print("[wait]   平移 0x%x → 0x%x (%d 字段)" % (addr, nmsg, k2), flush=True)
                    addr = nmsg
                else:
                    # 只在**连续多次**重定位都失败时才判死，避免误杀
                    found = None
                    for _ in range(3):
                        m2, mv2 = FX.probe(rd, sch, ticks=3, gap=0.22, quiet=True)
                        if m2:
                            found = m2
                            break
                    if found:
                        if not quiet:
                            print("[wait]   重定位 0x%x → 0x%x" % (addr, found), flush=True)
                        addr = found
                    else:
                        if not quiet:
                            print("[wait]   已采 %d 拍，战斗结束" % n, flush=True)
                        return n, True
            except Exception as e:
                if not quiet:
                    print("[wait]   重定位异常 %r" % (e,), flush=True)
        sl = dt - (time.time() - ts)
        if sl > 0:
            time.sleep(sl)
    if not quiet:
        print("[wait]   时间到，本局 %d 拍（解不出 %d 次）" % (n, lost), flush=True)
    return n, False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dur", type=float, default=150.0, help="每局采多久（秒）")
    ap.add_argument("--hz", type=float, default=12.0)
    ap.add_argument("--wait", type=float, default=1800.0, help="总共最多等多久")
    ap.add_argument("--refind", type=float, default=4.0)
    ap.add_argument("--ep", type=int, default=2, help="最多连续采几局")
    ap.add_argument("--out", default="")
    a = ap.parse_args()

    sch = PF.load_schema()
    rd = NR.Reader()
    pid = int(R.pid())
    tag = time.strftime("%H%M%S")
    out = a.out or os.path.join(HERE, "..", "models", "nn", "fs_%s.jsonl" % tag)
    print("[wait] pid=%d 蹲守中（最多 %.0fs / %d 局） → %s"
          % (pid, a.wait, a.ep, os.path.abspath(out)), flush=True)

    deadline = time.time() + a.wait
    f = open(out, "w", encoding="utf-8")
    total = 0
    try:
        for ep in range(a.ep):
            if time.time() >= deadline:
                break
            t_w = time.time()
            addr, mv = wait_battle(rd, sch, deadline)
            if not addr:
                print("[wait] 等待结束，没检测到战斗", flush=True)
                break
            print("[wait] ★ 第 %d 局开始（等了 %.0fs）0x%x  变化: %s"
                  % (ep + 1, time.time() - t_w, addr, ",".join(sorted(mv))[:70]), flush=True)
            n, ended = capture(rd, sch, addr, a.dur, a.hz, a.refind, f, ep)
            total += n
            f.flush()
            print("[wait] 第 %d 局 %d 拍（累计 %d）" % (ep + 1, n, total), flush=True)
            if ended:
                time.sleep(4.0)     # 等结算页出来再继续蹲
            else:
                break
    finally:
        f.flush()
        f.close()
        rd.close()
    print("[wait] 完成，共 %d 拍 → %s" % (total, os.path.abspath(out)))
    return 0 if total else 1


if __name__ == "__main__":
    raise SystemExit(main())
