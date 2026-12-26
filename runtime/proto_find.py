"""在游戏进程内存里按 **protobuf 序列化字节** 找 `AgentInferState` 的状态缓冲。

为什么这条路比之前所有办法都强
------------------------------
之前我们一直在扫「像 1008 个 float 的窗口」，判据全是启发式（平滑度、自相关、
值域），被白噪声块、已释放权重副本、垃圾值骗过好几次，最后判了死刑。

真正的突破口是 `libLocalAIService.so` 里**内嵌了 protobuf 的 FileDescriptorProto**
（.rodata 偏移 0x43cc00~0x43f200 一带，肉眼可读），把它 parse 出来就拿到了
官方 AI 的完整消息定义 —— 包括 `FighterState` 的 51 个字段（血量/查克拉/两个
技能 CD/替身 CD/受击框/保护等级/stun_frame/can_be_hit …）。

有了 schema 就能反过来用**字节模式**精确定位正在被序列化的那份缓冲：
  - `hp` 是 int64（field 12, varint）→ tag 0x60 + varint(3105960) = `60 a8 c9 bd 01`
  - `time_left` float（field 1, fixed32）→ tag 0x0d + 4 字节小端
  - `char_id` int32（field 1, varint）→ tag 0x08 + varint(id)
这种模式在内存里出现的概率极低（5 字节全中且语义自洽），比 float 窗口扫描
强几个数量级；而且命中之后能**直接 parse 出 51 个字段的值**，不需要再做
「这 1008 维到底是啥」的语义反推。

用法
----
    py proto_find.py --find                 # 按 hp varint 找
    py proto_find.py --find --hp 3105960 2754716
    py proto_find.py --parse 0x1234abcd     # 就地解析命中处（尽量解出字段）
    py proto_find.py --schema                # 打印解析出的 protobuf 字段表
"""

from __future__ import annotations

import argparse
import json
import os
import re
import struct
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
MODELS = os.path.join(ROOT, "models")
SCHEMA_PATH = os.path.join(MODELS, "nn", "state_schema.json")

sys.path.insert(0, HERE)
import nrtread          # noqa: E402
import relaunch as R    # noqa: E402
import pos_quat as PQ   # noqa: E402

MAXB = 256 * 1024
HP_FULL = 3105960


# ---------------------------------------------------------------- protobuf
def varint(v):
    out = bytearray()
    while True:
        b = v & 0x7F
        v >>= 7
        if v:
            out.append(b | 0x80)
        else:
            out.append(b)
            break
    return bytes(out)


def rd_varint(b, i):
    r = 0
    s = 0
    while i < len(b):
        x = b[i]
        r |= (x & 0x7F) << s
        i += 1
        s += 7
        if not x & 0x80:
            return r, i
    raise ValueError("truncated varint")


def parse_msg(b, i):
    """尽力把 b[i:] 当成 protobuf message 解析，返回 {field_no: [values]}。"""
    out = {}
    while i < len(b):
        try:
            k, i2 = rd_varint(b, i)
        except Exception:
            break
        f, w = k >> 3, k & 7
        if f == 0 or f > 200:
            break
        try:
            if w == 0:
                v, i = rd_varint(b, i2)
                out.setdefault(f, []).append(v)
            elif w == 2:
                ln, i3 = rd_varint(b, i2)
                if ln > len(b) - i3:
                    break
                out.setdefault(f, []).append(b[i3:i3 + ln])
                i = i3 + ln
            elif w == 5:
                out.setdefault(f, []).append(b[i2:i2 + 4])
                i = i2 + 4
            elif w == 1:
                out.setdefault(f, []).append(b[i2:i2 + 8])
                i = i2 + 8
            else:
                break
        except Exception:
            break
    return out, i


# ---------------------------------------------------------------- schema
def load_schema():
    try:
        with open(SCHEMA_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def show_schema(name=None):
    sch = load_schema()
    if not sch:
        print("!! 没有 models/nn/state_schema.json；先跑一次 --extract")
        return
    keys = [name] if name else sorted(sch)
    for k in keys:
        if k not in sch:
            print("!! schema 里没有 %s" % k)
            continue
        print("=== %s (%d 字段)" % (k, len(sch[k])))
        for num, fn, typ, lab in sch[k]:
            print("   %-30s #%-3d type=%-2d %s" % (fn, num, typ, "repeated" if lab == 3 else ""))


TYPES_FIXED = {2: 4, 5: 4, 1: 8}   # fixed32 / sfixed32 / double


def decode_fighter(raw, sch):
    """把一段字节按 FighterState 的字段表解析成 dict。字段类型取自 .so 里的 schema。"""
    fields = {int(n): (nm, int(t), int(l)) for n, nm, t, l in sch.get("FighterState", [])}
    msg, _ = parse_msg(raw, 0)
    out = {}
    for fno, vals in msg.items():
        meta = fields.get(fno)
        if not meta:
            out["#%d" % fno] = vals if len(vals) > 1 else vals[0]
            continue
        nm, typ, lab = meta
        conv = []
        for v in vals:
            try:
                if isinstance(v, bytes):
                    if typ == 2 and len(v) == 4:      # float
                        conv.append(round(struct.unpack("<f", v)[0], 6))
                    elif typ == 14:                    # enum
                        out.setdefault(nm + "_raw", []).append(v.hex()[:24])
                    else:                              # string / nested message
                        try:
                            conv.append(v.decode("utf-8"))
                        except Exception:
                            sub, _ = parse_msg(v, 0)
                            conv.append({"nested": len(sub)} if sub else v.hex()[:24])
                elif typ == 9:
                    conv.append(str(v))
                elif typ == 8:
                    conv.append(bool(v))
                else:
                    conv.append(v)
            except Exception:
                conv.append(repr(v)[:32])
        out[nm] = conv[0] if (lab != 3 and len(conv) == 1) else conv
    return out


# ---------------------------------------------------------------- scan
def segs(min_mb=4.0):
    out = []
    for lo, hi in PQ.big_segs(min_bytes=int(min_mb * 1024 * 1024), limit=60):
        out.append((lo, hi))
    return out


def patterns(hps):
    """构造候选字节模式：FighterState 的 hp(field12, int64 varint)。"""
    pats = []
    for hp in hps:
        pats.append(("hp=%d" % hp, bytes([(12 << 3) | 0]) + varint(hp)))
    return pats


def find(rd, hps, min_mb=4.0, max_mb=None):
    pats = patterns(hps)
    print("[proto] 模式：")
    for nm, p in pats:
        print("   %-14s %s" % (nm, p.hex()))
    total = 0
    hits = []
    t0 = time.time()
    for lo, hi in segs(min_mb):
        size = hi - lo
        if max_mb and size > max_mb * 1024 * 1024:
            continue
        total += size
        a = lo
        while a < hi:
            nb = min(MAXB, hi - a)
            try:
                buf = rd.block_bin(a, nb)
            except Exception:
                a += nb
                continue
            for nm, p in pats:
                st = 0
                while True:
                    j = buf.find(p, st)
                    if j < 0:
                        break
                    hits.append((a + j, nm))
                    st = j + 1
            a += nb
    dt = time.time() - t0
    print("[proto] 扫 %.1f MB / %.1fs  命中 %d" % (total / 1048576.0, dt, len(hits)))
    return hits


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--find", action="store_true", help="按 hp varint 模式扫内存")
    ap.add_argument("--hp", nargs="*", type=int, default=[HP_FULL], help="候选血量 int64 值")
    ap.add_argument("--min-mb", type=float, default=4.0)
    ap.add_argument("--max-mb", type=float, default=None, help="只扫不超过这么大（MB）的段")
    ap.add_argument("--limit", type=int, default=30, help="最多打印多少命中")
    ap.add_argument("--parse", default="", help="就地解析某个地址（0x...）")
    ap.add_argument("--schema", nargs="?", const="FighterState", default=None)
    a = ap.parse_args(argv)

    if a.schema:
        show_schema(a.schema)
        return 0

    pid = R.pid()
    if pid is None:
        print("!! 没找到游戏进程")
        return 2
    rd = nrtread.open_reader()
    print("[proto] pid=%s" % pid)

    if a.parse:
        addr = int(a.parse, 16)
        raw = rd.block_bin(addr, 512)
        sch = load_schema()
        d = decode_fighter(raw, sch)
        print(json.dumps(d, ensure_ascii=False, indent=1))
        return 0

    if a.find:
        hits = find(rd, a.hp, a.min_mb, a.max_mb)
        sch = load_schema()
        for i, (addr, nm) in enumerate(hits[:a.limit]):
            raw = rd.block_bin(addr - 64, 320)
            # hp 起点在 raw 的 64 处
            print("\n--- #%d %#x (%s) ---" % (i + 1, addr, nm))
            d = decode_fighter(raw[64:], sch)
            for k in ("char_id", "hp", "mp", "dir", "stun_frame", "can_be_hit",
                      "is_free", "is_liedown", "skill1_cd", "skill2_cd", "substitute_cd"):
                if k in d:
                    print("   %-16s %s" % (k, d[k]))
            extra = [k for k in d if k not in
                     ("char_id", "hp", "mp", "dir", "stun_frame", "can_be_hit", "is_free",
                      "is_liedown", "skill1_cd", "skill2_cd", "substitute_cd")]
            if extra:
                print("   其它字段: %s" % ", ".join(extra[:14]))
        return 0 if hits else 1

    ap.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
