#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""proto_agent.py —— 直接按「AgentInferState 的外层 framing」扫内存。

为什么不按 `hp` 单字段扫（`proto_battle.py` 的做法）：
  只认 `60 a8 c9 bd 01`（hp=3105960）会命中一大堆**临时序列化缓冲**——
  实测每轮命中 26~68 条，但两读只偶尔有一条"会变"，再读就整块 0x00
  （分配后立刻释放，地址被复用）。追不上。

本脚本改用**结构签名**，这是 protobuf 里唯一只可能出现在
`AgentInferState` 里的字节序列：

    AgentInferState {
        float        time_left   = 1;   // wire: 0d <4B float>
        FighterState self_state  = 2;   // wire: 12 <varint len> <payload>
        FighterState oppo_state  = 3;   // wire: 1a <varint len> <payload>
    }

`self_state` 的 payload 里第一/靠前的字段就有 `hp`（field 12 = `0x60`）。
所以搜 `12 <len> ... 60 <hp-varint>` 这一串，比单搜 hp 精确得多；
再加上后面紧跟着 `1a <len>`，几乎不可能误命中。

用法：
    py proto_agent.py --watch 60      # 抓 60 帧
    py proto_agent.py --loop 900      # 轮询直到抓到
    py proto_agent.py --gap 0.08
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

MODELS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "models")
HP_FULL = 3105960
MAXB = 256 * 1024


def varint(v):
    return PF.varint(v)


def agent_patterns(hps):
    """构造 `12 <len> ... 60 <hp>` 的宽松模式：只锁「self_state 起头 + 里面 hp」。"""
    pats = []
    for hp in sorted(set(hps)):
        hpv = bytes([0x60]) + varint(hp)
        # 长度未知，所以用两段分别找：先找 1a（oppo_state）附近的 0x12，再验 payload
        pats.append((hp, hpv))
    return pats


def scan_agent(rd, hps, max_segs=8):
    """返回 [(addr_of_agentmsg, hp), ...]。addr 指向 `0x12`（self_state tag）。"""
    hits = []
    segs = PF.segs(4.0)
    segs.sort(key=lambda s: s[1] - s[0], reverse=True)
    if max_segs:
        segs = segs[:max_segs]
    total = 0
    hpvs = [(hp, bytes([0x60]) + varint(hp)) for hp in sorted(set(hps))]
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
            for hp, hpv in hpvs:
                s = 0
                while True:
                    j = buf.find(hpv, s)
                    if j < 0:
                        break
                    s = j + 1
                    # 往前找最近的 0x12（self_state）与 0x1a（oppo_state）
                    lo_i = max(0, j - 900)
                    k = buf.rfind(b"\x12", lo_i, j)
                    if k < 0:
                        continue
                    # 0x12 后紧跟 varint len，应 ≈ j-k-2 左右（self_state 长度）
                    try:
                        ln, p = rd_varint_at(buf, k + 1)
                    except Exception:
                        continue
                    if not (8 <= ln <= 1200):
                        continue
                    if abs((k + 1 + p - k) + ln - (j - k)) > 900:
                        continue
                    hits.append((a + k, hp))
            a += nb
    print("[agent] 扫 %.1f MB / %d 段" % (total / 1048576.0, len(segs)))
    return hits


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


def read_frame(rd, addr, back=8, span=2600):
    """addr 是 self_state 的 `0x12` tag；把整个 AgentInferState 读出来。"""
    lo = addr - back
    return addr, rd.block_bin(lo, back + span)


def decode_agent(raw, sch):
    """raw 从 `0x12` 开始 —— 补一个 dummy 外层 tag 才能按 AgentInferState 解。"""
    # 构造完整 AgentInferState：0x1a<len><oppo> 之后我们不管，先解 self_state
    out = {}
    try:
        ln, n = rd_varint_at(raw, 1)
        selfp = raw[1 + n:1 + n + ln]
        out["self_state"] = PD.decode(selfp, sch, "FighterState")
        tail = raw[1 + n + ln:]
        if tail[:1] == b"\x1a":
            ln2, n2 = rd_varint_at(tail, 1)
            out["oppo_state"] = PD.decode(tail[1 + n2:1 + n2 + ln2], sch, "FighterState")
    except Exception as ex:
        out["_err"] = str(ex)[:80]
    return out


def brief(d):
    if not isinstance(d, dict):
        return "-"
    return "hp=%s mp=%s pos=%s cd1=%s cd2=%s sub=%s prot=%s hit=%s lie=%s cau=%s mv=%s boxes=%s" % (
        d.get("hp"), d.get("mp"),
        json.dumps(d.get("pos"), ensure_ascii=False, default=str)[:44],
        d.get("skill1_cd"), d.get("skill2_cd"), d.get("substitute_cd"),
        d.get("protection_level"), d.get("can_be_hit"), d.get("is_liedown"),
        d.get("can_be_caught"), d.get("can_be_move"),
        len(d.get("be_hit_boxes") or []))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--hp", type=int, default=HP_FULL)
    ap.add_argument("--watch", type=int, default=40, help="抓多少帧")
    ap.add_argument("--loop", type=float, default=0.0, help="秒；轮询直到出现")
    ap.add_argument("--gap", type=float, default=0.08)
    ap.add_argument("--max-segs", type=int, default=8)
    ap.add_argument("--out", default="")
    a = ap.parse_args()

    rd = nrtread.open_reader()
    sch = PF.load_schema()
    out_path = a.out or os.path.join(
        MODELS, "nn", "agent_%d.jsonl" % int(time.time()))
    f = open(out_path, "w", encoding="utf-8")

    deadline = time.time() + (a.loop or 1e9)
    rnd = 0
    while time.time() < deadline:
        rnd += 1
        hps = [a.hp]
        try:
            import htable
            pr = htable.read_pair()
            if pr:
                hps = sorted({int(pr[2][0]), int(pr[2][2])})
        except Exception:
            pass
        hits = scan_agent(rd, hps, a.max_segs)
        print("[r%d] 结构命中 %d  hp 候选 %s" % (rnd, len(hits), hps))
        if not hits:
            if a.loop <= 0:
                break
            time.sleep(2.0)
            continue
        # 逐条立刻连拍，找真的在动的
        for addr, hp in hits[:20]:
            frames = []
            for k in range(min(a.watch, 8)):
                _a, raw = read_frame(rd, addr)
                frames.append(raw)
                time.sleep(a.gap)
            moved = sum(1 for k in range(1, len(frames)) if frames[k] != frames[k - 1])
            d = decode_agent(frames[-1], sch)
            ok = isinstance(d.get("self_state"), dict) and len(d["self_state"]) >= 5
            print("  %#x hp=%d moved=%d/%d ok=%s" % (addr, hp, moved, len(frames) - 1, ok))
            if moved and ok:
                print("   ★ SELF ", brief(d["self_state"]))
                print("   ★ OPPO ", brief(d.get("oppo_state")))
                f.write(json.dumps({"_addr": hex(addr), "_t": time.time(), **d},
                                   ensure_ascii=False, default=str) + "\n")
                f.flush()
        time.sleep(0.5)

    f.close()
    print("[out] %s" % out_path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
