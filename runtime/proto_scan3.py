#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""proto_scan3.py —— 按 `AgentInferState` 的**头部三连**扫，不依赖 hp 常量。

为什么再换一次判据
------------------
前两版都失败：
  * `proto_battle.py` 按 `hp` 单字段扫 → 命中的全是**临时序列化缓冲**，
    序列化完立刻被释放，地址被复用成别的对象（复读全是 0x00）。
  * `proto_agent.py` 按 `0x12 <len> ... 0x60 <hp>` 结构扫 → 6 轮全部
    `moved=0/7`，命中的 37~81 条是**静态模板/描述符**，不是运行时数据。

本脚本改用 `AgentInferState` 的**唯一头部签名**：

    message AgentInferState {
        float        time_left  = 1;   // wire: 0d <4B IEEE754 float>
        FighterState self_state = 2;   // wire: 12 <varint len>
        FighterState oppo_state = 3;   // wire: 1a <varint len>
    }

序列化时三个字段**一定连着写**，所以字节流是：

    0d <4B float，值域 (0, 600)> 12 <len> [self payload] 1a <len> [oppo payload]

这个 `0d ?? ?? ?? ?? 12 <len>` 三连，长度正好 7 字节，且 float 必须落在
合理区间 —— 静态模板里不会有这种东西（模板是空实例，float 字段根本不序列化）。

用法：
    py proto_scan3.py --loop 1800 --watch 10
    py proto_scan3.py --once          # 扫一轮就退出（快速验有没有）
"""
import argparse
import json
import os
import struct
import sys
import time

sys.path.insert(0, ".")

import nrtread
import proto_find as PF
import proto_dump as PD

MODELS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "models")
MAXB = 256 * 1024
TL_LO, TL_HI = 0.01, 900.0     # time_left 合理区间（秒）
LEN_LO, LEN_HI = 16, 2400      # FighterState payload 长度区间


def rd_varint_at(b, i):
    v, shift, n = 0, 0, 0
    while i < len(b) and n < 10:
        c = b[i]
        v |= (c & 0x7F) << shift
        i += 1
        n += 1
        if not (c & 0x80):
            return v, n
        shift += 7
    raise ValueError("bad varint")


def scan(rd, max_segs=10):
    """返回 [(addr, time_left, self_len, oppo_len)]。"""
    segs = PF.segs(4.0)
    segs.sort(key=lambda s: s[1] - s[0], reverse=True)
    if max_segs:
        segs = segs[:max_segs]
    hits = []
    total = 0
    for lo, hi in segs:
        a = lo
        while a < hi:
            nb = min(MAXB, hi - a)
            try:
                buf = rd.block_bin(a, nb)
            except Exception:
                a += nb
                continue
            total += nb
            s = 0
            while True:
                j = buf.find(b"\x0d", s)
                if j < 0:
                    break
                s = j + 1
                if j + 7 > len(buf):
                    break
                if buf[j + 5] != 0x12:
                    continue
                tl = struct.unpack_from("<f", buf, j + 1)[0]
                if not (TL_LO < tl < TL_HI):
                    continue
                try:
                    l1, n1 = rd_varint_at(buf, j + 6)
                except Exception:
                    continue
                if not (LEN_LO <= l1 <= LEN_HI):
                    continue
                # self payload 之后必须紧跟 0x1a
                k = j + 6 + n1 + l1
                if k >= len(buf) or buf[k] != 0x1A:
                    continue
                try:
                    l2, _n2 = rd_varint_at(buf, k + 1)
                except Exception:
                    continue
                if not (LEN_LO <= l2 <= LEN_HI):
                    continue
                hits.append((a + j, tl, l1, l2))
            a += nb
    print("[scan3] 扫 %.1f MB / %d 段" % (total / 1048576.0, len(segs)))
    return hits


def frame(rd, addr):
    """addr 指向 `0x0d`。返回 (time_left, self_dict, oppo_dict)。"""
    head = rd.block_bin(addr, 12)
    tl = struct.unpack_from("<f", head, 1)[0]
    l1, n1 = rd_varint_at(head, 6)
    selfp = rd.block_bin(addr + 6 + n1, l1)
    tail = rd.block_bin(addr + 6 + n1 + l1, 12)
    l2, n2 = rd_varint_at(tail, 1)
    oppp = rd.block_bin(addr + 6 + n1 + l1 + 1 + n2, l2)
    sch = PF.load_schema()
    return tl, PD.decode(selfp, sch, "FighterState"), PD.decode(oppp, sch, "FighterState")


def brief(tag, d):
    if not isinstance(d, dict) or not d:
        return "  %s -" % tag
    return ("  %s hp=%s mp=%s pos=%s cd1=%s cd2=%s sub=%s prot=%s "
            "hit=%s lie=%s cau=%s mv=%s stun=%s boxes=%d avail=%s") % (
        tag, d.get("hp"), d.get("mp"),
        json.dumps(d.get("pos"), ensure_ascii=False, default=str)[:40],
        d.get("skill1_cd"), d.get("skill2_cd"), d.get("substitute_cd"),
        d.get("protection_level"), d.get("can_be_hit"), d.get("is_liedown"),
        d.get("can_be_caught"), d.get("can_be_move"), d.get("stun_frame"),
        len(d.get("be_hit_boxes") or []),
        (d.get("available_frame_input") or [])[:8])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--loop", type=float, default=0.0)
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--watch", type=int, default=10)
    ap.add_argument("--gap", type=float, default=0.08)
    ap.add_argument("--max-segs", type=int, default=10)
    ap.add_argument("--out", default="")
    a = ap.parse_args()

    rd = nrtread.open_reader()
    out = a.out or os.path.join(MODELS, "nn", "agent3_%d.jsonl" % int(time.time()))
    f = open(out, "w", encoding="utf-8")
    deadline = time.time() + (a.loop or 1e9)
    rnd = 0
    got = 0
    while time.time() < deadline:
        rnd += 1
        hits = scan(rd, a.max_segs)
        print("[r%d] 头部三连命中 %d" % (rnd, len(hits)))
        for addr, tl, l1, l2 in hits[:25]:
            oks = 0
            last = None
            raw = []
            for _k in range(min(a.watch, 6)):
                try:
                    tl2, sd, od = frame(rd, addr)
                except Exception:
                    break
                raw.append((tl2, sd, od))
                if sd and len(sd) >= 5:
                    oks += 1
                    last = (tl2, sd, od)
                time.sleep(a.gap)
            print("  %#x tl=%.2f len=%d/%d ok=%d/%d" % (
                addr, tl, l1, l2, oks, len(raw)))
            if last and oks >= max(2, len(raw) // 2):
                print("   ★ SELF", brief("", last[1]).strip())
                print("   ★ OPPO", brief("", last[2]).strip())
                f.write(json.dumps({"_addr": hex(addr), "_tl": last[0], "_t": time.time(),
                                    "self": last[1], "oppo": last[2]},
                                   ensure_ascii=False, default=str) + "\n")
                f.flush()
                got += 1
        if a.once:
            break
        if got:
            break
        time.sleep(0.5)
    f.close()
    print("[out] %s  抓到 %d 帧" % (out, got))
    return 0


if __name__ == "__main__":
    sys.exit(main())
