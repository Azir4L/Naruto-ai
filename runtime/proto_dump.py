#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""proto_dump.py —— 把内存里找到的 FighterState protobuf 记录递归解成可读的 dict。

为什么需要它：`proto_find.decode_fighter()` 对嵌套消息只回一个 `{"nested": N}`
（因为它不知道 field → message 类型的映射）。但 schema 里字段名是明确的，
所以可以按「字段名 → 消息名」硬映射递归下去，把 Vector3 / HitBox / SkillInfo
这些真正带数值的结构摊开。

schema 来源：`models/nn/state_schema.json`（从 libLocalAIService.so 的
.rodata 里解析出的 FileDescriptorProto，72 个消息定义）。

用法：
    py proto_dump.py                 # 扫全内存找满血 FighterState 并展开前 3 条
    py proto_dump.py --hp 2745675    # 换一个血量值扫
    py proto_dump.py --limit 10      # 展开更多条
    py proto_dump.py --addr 0x75a95ad74ce2   # 只解指定地址（跳过扫描）
"""
import argparse
import json
import struct
import sys

sys.path.insert(0, ".")

import proto_find as PF

# 字段名 -> 消息名（schema 里 type=11 但没存类型名，只能按名字对上）
FIELD_MSG = {
    "pos": "Vector3",
    "speed": "Vector3",
    "hit_box": "HitBox",
    "be_hit_boxes": "HitBox",
    "hit_boxes": "HitBox",
    "cur_skill": "SkillInfo",
    "buff_infos": "BuffInfo",
    "element_infos": "ElementInfo",
    "hit_infos": "HitInfo",
    "self_state": "FighterState",
    "oppo_state": "FighterState",
    "octant_1st": "Vector3",
    "octant_7th": "Vector3",
}

_FLOAT_TYPES = {2: "<f", 3: "<d", 5: "<i", 1: "<d", 13: "<I", 17: "<i", 18: "<q"}


def _fields(sch, msgname):
    return {int(n): (nm, int(t), int(l)) for n, nm, t, l in sch.get(msgname, [])}


def decode(raw, sch, msgname="FighterState"):
    """递归解析一条 protobuf 记录。未知字段放进 `#N`。"""
    spec = _fields(sch, msgname)
    msg, _ = PF.parse_msg(raw, 0)
    out = {}
    for fno, vals in msg.items():
        meta = spec.get(fno)
        if meta is None:
            out["#%d" % fno] = vals if len(vals) > 1 else vals[0]
            continue
        nm, typ, lab = meta
        conv = [_one(v, typ, sch, nm) for v in vals]
        out[nm] = conv if lab == 3 else (conv[0] if conv else None)
    return out


def _one(v, typ, sch, nm):
    if isinstance(v, bytes):
        if typ == 2 and len(v) == 4:
            return round(struct.unpack("<f", v)[0], 5)
        if typ == 3 and len(v) == 8:
            return round(struct.unpack("<d", v)[0], 5)
        sub = FIELD_MSG.get(nm)
        if sub:
            try:
                return decode(v, sch, sub)
            except Exception:
                pass
        try:
            s = v.decode("utf-8")
            if s.isprintable():
                return s
        except Exception:
            pass
        return v.hex()[:32]
    if typ == 9:                      # int64 -> 避免 2^64-1 这种哨兵刷屏
        return v - (1 << 64) if v >= (1 << 63) else v
    if typ == 8:
        return bool(v)
    return v


HP_FULL = 3105960


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--hp", type=int, default=HP_FULL)
    ap.add_argument("--addr", default="")
    ap.add_argument("--limit", type=int, default=3)
    ap.add_argument("--min-mb", type=float, default=4.0)
    ap.add_argument("--back", type=int, default=96,
                    help="往命中点前面多读多少字节（hp 不一定是第一个字段）")
    ap.add_argument("--len", type=int, default=640)
    a = ap.parse_args()

    import nrtread
    rd = nrtread.open_reader()
    sch = PF.load_schema()
    if not sch:
        print("!! 缺 models/nn/state_schema.json")
        return 1

    if a.addr:
        hits = [(int(a.addr, 16), "manual")]
    else:
        hits = PF.find(rd, [a.hp], a.min_mb)
    print("[dump] 命中 %d 条，展开前 %d 条" % (len(hits), min(a.limit, len(hits))))

    for addr, _tag in hits[: a.limit]:
        buf = rd.block_bin(addr - a.back, a.back + a.len)
        d = decode(buf[a.back:], sch, "FighterState")
        print("=" * 72)
        print("addr %#x   fields %d" % (addr, len(d)))
        print(json.dumps(d, ensure_ascii=False, indent=1, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
