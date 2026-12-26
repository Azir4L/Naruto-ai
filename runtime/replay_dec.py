"""录像（LocalRecord / RecentSave）protobuf 解析器。

录像文件 = UTF-16LE 存 protobuf（GameRecord），需要先转回字节。
本仓库已知 72 个消息定义在 models/nn/state_schema.json（从 libLocalAIService.so
的 .rodata FileDescriptorProto 提取），其中关键的两个：

  FramePresses { repeated buttons=1(int32), repeated arg=2(int32) }
  AgentAction  { repeated input_by_frames=1(FramePresses) }

即官方协议本身就逐帧记录按键 —— 录像 = 逐帧动作真值。

用法：
    py -u replay_dec.py --file ../../.cap/replays/r1b.bin --tree
    py -u replay_dec.py --file xxx --frames
    py -u replay_dec.py --file xxx --json ../models/replay_out.json
"""
import argparse
import json
import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SCHEMA_PATH = os.path.join(HERE, "..", "models", "nn", "state_schema.json")

# protobuf FieldDescriptorProto.type -> 名字
T_DOUBLE, T_FLOAT, T_INT64, T_UINT64, T_INT32 = 1, 2, 3, 4, 5
T_FIXED64, T_FIXED32, T_BOOL, T_STRING, T_GROUP = 6, 7, 8, 9, 10
T_MESSAGE, T_BYTES, T_UINT32, T_ENUM = 11, 12, 13, 14


def load_schema(path=SCHEMA_PATH):
    """{msg: {field_no: (name, type, repeated)}}"""
    j = json.load(open(path, encoding="utf-8"))
    out = {}
    for name, flds in j.items():
        if isinstance(flds, list) and flds and isinstance(flds[0], list):
            out[name] = {f[0]: (f[1], f[2], (f[3] if len(f) > 3 else 1)) for f in flds}
    return out


def read_varint(b, i):
    v = 0
    sh = 0
    n = len(b)
    while i < n:
        c = b[i]
        i += 1
        v |= (c & 0x7F) << sh
        if not (c & 0x80):
            return v, i
        sh += 7
        if sh > 63:
            break
    raise ValueError("varint overflow at %d" % i)


def walk(b):
    """切成 [(field_no, wire_type, value)]；wt=2 的 value 是 bytes。"""
    i = 0
    out = []
    n = len(b)
    while i < n:
        key, i = read_varint(b, i)
        f, wt = key >> 3, key & 7
        if f == 0:
            break
        if wt == 0:
            v, i = read_varint(b, i)
            out.append((f, wt, v))
        elif wt == 1:
            out.append((f, wt, b[i:i + 8]))
            i += 8
        elif wt == 2:
            ln, i = read_varint(b, i)
            if i + ln > n:
                out.append((f, wt, None))       # TRUNC
                break
            out.append((f, wt, b[i:i + ln]))
            i += ln
        elif wt == 5:
            out.append((f, wt, b[i:i + 4]))
            i += 4
        else:
            out.append((f, wt, None))
            break
    return out


def as_num(msg, f, wt, v):
    """把标量按 schema 类型解出来（float/int/bool/enum）。"""
    t = msg.get(f, ("?", 0, 1))[1] if msg else 0
    if wt == 2 and isinstance(v, bytes):
        if t == T_FLOAT and len(v) == 4:
            return "float", struct.unpack("<f", v)[0]
        if t == T_DOUBLE and len(v) == 8:
            return "double", struct.unpack("<d", v)[0]
        if t == T_FIXED32 and len(v) == 4:
            return "fixed32", struct.unpack("<I", v)[0]
        if t == T_FIXED64 and len(v) == 8:
            return "fixed64", struct.unpack("<Q", v)[0]
        try:
            s = v.decode("utf-8")
            if s and all(31 < ord(c) < 0xFFFD for c in s):
                return "str", s
        except Exception:
            pass
        return "bytes", v
    if t == T_FLOAT and len(v) == 4:
        return "float", struct.unpack("<f", v)[0]
    if t == T_BOOL:
        return "bool", bool(v)
    if t in (T_INT32, T_INT64):
        # 负数走 zigzag? proto3 int32 是补码 10 字节，这里近似
        if v >= (1 << 63):
            v -= (1 << 64)
        return "int", v
    return "uint", v


def tree(b, msgname, depth=0, maxdepth=6, limit=40, known=None):
    pad = "  " * depth
    msg = known.get(msgname, {}) if known else {}
    items = walk(b)
    hit = sum(1 for f, wt, v in items if f in msg)
    lines = ["%s%s  (%d 项, schema 命中 %d/%d)" % (pad, msgname, len(items), hit, len(items))]
    for f, wt, v in items[:limit]:
        nm, t, rep = msg.get(f, ("?", 0, 1))
        if wt == 2 and isinstance(v, bytes) and t == T_MESSAGE and depth < maxdepth:
            lines.append("%s  [%d] %s:" % (pad, f, nm))
            sub = nm if nm in (known or {}) else "?"
            lines += tree(v, sub, depth + 2, maxdepth, limit, known)
            continue
        kind, val = as_num(msg, f, wt, v)
        if kind == "bytes":
            lines.append("%s  [%d] %s (%d B): %s" % (pad, f, nm, len(val), val[:32].hex()))
        elif kind == "str":
            lines.append("%s  [%d] %s = %r" % (pad, f, nm, val[:60]))
        else:
            lines.append("%s  [%d] %s = %s" % (pad, f, nm, val))
    if len(items) > limit:
        lines.append("%s  ... 共 %d 项" % (pad, len(items)))
    return lines


def load_record(p):
    """读录像并转回字节。文件 = UTF-16LE(protobuf-as-utf8)，BOM 可有可无。"""
    d = open(p, "rb").read()
    if d[:2] == b"\xff\xfe":
        s = d[2:].decode("utf-16-le")
    elif d[:2] == b"\xfe\xff":
        s = d[2:].decode("utf-16-be")
    else:
        try:
            s = d.decode("utf-16-le")
        except Exception:
            s = None
    if s is None or s.count("\ufffd") > len(s) * 0.5:
        return d, "raw"            # 已经是原始字节
    out = bytearray()
    lost = 0
    for ch in s:
        if ch == "\ufffd":
            lost += 1
            continue
        try:
            out += ch.encode("utf-8")
        except Exception:
            lost += 1
    return bytes(out), "utf16-le lost=%d/%d" % (lost, len(s))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", required=True)
    ap.add_argument("--tree", action="store_true")
    ap.add_argument("--frames", action="store_true", help="尝试解析逐帧按键")
    ap.add_argument("--json", default="")
    ap.add_argument("--maxdepth", type=int, default=6)
    ap.add_argument("--limit", type=int, default=30)
    a = ap.parse_args()

    known = load_schema()
    b, how = load_record(a.file)
    print("[replay] %s  %d B  (%s)" % (os.path.basename(a.file), len(b), how))

    top = walk(b)
    print("[replay] 顶层字段:")
    for f, wt, v in top:
        print("   f%-3d wt%d  %s" % (f, wt, (len(v) if isinstance(v, bytes) else v)))

    if a.tree:
        for f, wt, v in top:
            if isinstance(v, bytes) and len(v) > 200:
                print("\n=== f%d (%d B) ===" % (f, len(v)))
                for line in tree(v, "?", 0, a.maxdepth, a.limit, known):
                    print(line)

    if a.frames:
        # 逐帧：找 length-delimited 里连续 0x08/0x10 小 varint 的块
        print("\n[replay] 逐帧探测（含 08 xx 10 yy 模式的最长块）:")
        best = None
        for f, wt, v in top:
            if not isinstance(v, bytes):
                continue
            items = walk(v)
            runs = 0
            for ff, ww, vv in items:
                if ww == 0 and vv is not None:
                    runs += 1
            print("   f%-3d %d B  标量项 %d" % (f, len(v), runs))
        print("   （逐帧结构需按 schema 继续下钻，用 --tree 看层级）")

    if a.json:
        # 只导出顶层骨架，供后续按需扩展
        skel = []
        for f, wt, v in top:
            skel.append({"field": f, "wt": wt,
                         "len": len(v) if isinstance(v, bytes) else v})
        json.dump({"file": os.path.basename(a.file), "bytes": len(b),
                   "how": how, "top": skel},
                  open(a.json, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        print("[replay] → %s" % a.json)


if __name__ == "__main__":
    main()
