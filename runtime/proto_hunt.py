# -*- coding: utf-8 -*-
"""proto_hunt.py —— 在实战里反复扫 + 复核，直到找到一个**真的在动**的 FighterState。

和 `proto_live2.py --find` 的区别：那个只跑一轮。实战里比赛只有几十秒，
一轮扫完整进程要 20~40 秒，很可能扫到一半战斗就结束了；而且刚进战斗时
内存布局还在变（对象在陆续创建）。所以这里：
    循环 { 扫一遍 → 对每个命中做短拍复核 → 有活的就打印并继续盯 } 
直到 --dur 秒耗尽。

判活完全靠**自证**：连读 8 拍，任意字段（time_left / *_cd / cur_frame /
available_frame_input / hp …）变过就算活。不依赖血量表真值 —— 那张表是
训练场标定的，实战里返回 None，这就是历史上所有实战 blob 被误判成
「冻结」的真正原因。

用法
----
    py proto_hunt.py --dur 240 --secs 6 --gap 0.30
    py proto_hunt.py --dur 240 --min-mb 4 --limit 300
"""

from __future__ import annotations

import argparse
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import nrtread as NR
import proto_find as PF
import proto_live2 as PL
import relaunch as R


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dur", type=float, default=240.0, help="总共跑多少秒")
    ap.add_argument("--secs", type=float, default=6.0, help="每个候选复核多少秒")
    ap.add_argument("--gap", type=float, default=0.30)
    ap.add_argument("--min-mb", type=float, default=4.0)
    ap.add_argument("--max-mb", type=float, default=None)
    ap.add_argument("--limit", type=int, default=300)
    ap.add_argument("--rounds", type=int, default=8)
    a = ap.parse_args()

    sch = PF.load_schema()
    t_end = time.time() + a.dur
    seen = {}
    alive_all = {}

    for rnd in range(a.rounds):
        if time.time() > t_end:
            break
        try:
            RD = NR.Reader()
        except Exception as e:
            print("[hunt] nrtread 连不上：%s" % e)
            time.sleep(3)
            continue
        pid = int(R.pid())
        foc = R.focus()
        in_battle = ("MainActivity" in foc)
        print("\n[hunt] 第 %d 轮 pid=%d focus=%s" % (rnd + 1, pid, foc[:60]), flush=True)
        try:
            hits = PL.find_jobs(RD, sch, a.min_mb, a.max_mb, a.limit)
            print("[hunt] hp 模式命中 %d 个（已见过 %d）" % (len(hits), len(seen)), flush=True)
            for addr in hits:
                if time.time() > t_end:
                    break
                moved, n, nf = PL.watch(RD, addr, sch, a.secs, a.gap)
                if moved:
                    alive_all[addr] = sorted(moved)
                    print("  ★ 0x%-14x 字段%2d %d拍  变: %s"
                          % (addr, nf, n, ",".join(sorted(moved))[:70]), flush=True)
                seen[addr] = seen.get(addr, 0) + 1
        except Exception as e:
            print("[hunt] 本轮异常：%r" % (e,), flush=True)
        finally:
            try:
                RD.close()
            except Exception:
                pass
        if alive_all:
            print("[hunt] 已拿到活的 %d 个，继续复核后续轮次" % len(alive_all), flush=True)

    print("\n=== 汇总 ===")
    print("扫过的地址 %d 个，活的 %d 个" % (len(seen), len(alive_all)))
    for addr, mv in alive_all.items():
        print("  ★ 0x%x  变化字段: %s" % (addr, ", ".join(mv)))
    return 0 if alive_all else 1


if __name__ == "__main__":
    raise SystemExit(main())
