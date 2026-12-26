# -*- coding: utf-8 -*-
"""decode_rec.py —— 解析火影「本地录像」文件，确认它是不是逐帧输入指令。

用户线索（m14951）：「火影自带的录像回放是让 ai 执行指令来模拟回放对局，
所以保存录像会留下本地的动作集」。

如果成立，`LocalRecord/` 与 `CacheRecord/*.pvp` 就是**天然的、带完整输入的
对局数据集**，而且是真人对真人（`pvp1v1`），比我们自己在训练场打木桩
高一个量级 —— 尤其能一次解决第十九/二十章的三个缺口：
  * 受击样本（真打真，必然大量挨打）
  * 真 CD（不是无尽火力）
  * 对手奥义点（真的会扣）

本脚本只读不改，做三件事：
  1) 通用 protobuf wire-format 递归 dump（可限深度/条数）
  2) 统计「长度为 5 的定长子消息」的出现次数（`AA 01 05 08 DA 12 10 01`
     这种形态在头部密集重复，像逐帧记录）
  3) 把前 N 条消息按字段号归类，报告哪些字段看起来像「帧索引 / 动作 id」

用法：
    py -u prog/decode_rec.py .cap/rec/2026_11_11T16_12_08
    py -u prog/decode_rec.py <file> --depth 4 --max 40
"""
import os
import sys
import struct
import collections


def rv(b, i):
    """读一个 varint，返回 (值, 新下标)。"""
    out = 0
    sh = 0
    while i < len(b):
        c = b[i]
        i += 1
        out |= (c & 0x7F) << sh
        if not (c & 0x80):
            return out, i
        sh += 7
        if sh > 63:
            raise ValueError("varint too long")
    raise ValueError("truncated varint")


def parse(b, depth=0, maxdepth=6, maxitems=64):
    """把一段字节解析成 [(field, wire, value)]。

    value：wire0 → int；wire1 → 8 bytes；wire2 → bytes（可能是子消息）；
           wire5 → 4 bytes。wire2 若是可解析的子消息，返回 ("msg", [...])。
    """
    out = []
    i = 0
    n = len(b)
    while i < n and len(out) < maxitems:
        try:
            tag, i = rv(b, i)
        except Exception:
            break
        f, w = tag >> 3, tag & 7
        if f == 0:
            break
        if w == 0:
            try:
                v, i = rv(b, i)
            except Exception:
                break
            out.append((f, 0, v))
        elif w == 1:
            if i + 8 > n:
                break
            out.append((f, 1, b[i:i + 8]))
            i += 8
        elif w == 2:
            try:
                ln, i = rv(b, i)
            except Exception:
                break
            if i + ln > n:
                out.append((f, 2, b[i:]))   # 截断，原样返回
                i = n
                break
            sub = b[i:i + ln]
            i += ln
            # 尝试当子消息解析（至少要解析出一个合法字段且能吃到结尾附近）
            if depth < maxdepth and ln >= 2:
                try:
                    inner = parse(sub, depth + 1, maxdepth, maxitems)
                    consumed_full = inner and _plausible(sub, inner)
                except Exception:
                    consumed_full = False
                if consumed_full:
                    out.append((f, 2, ("msg", inner)))
                    continue
            out.append((f, 2, sub))
        elif w == 5:
            if i + 4 > n:
                break
            out.append((f, 5, b[i:i + 4]))
            i += 4
        else:
            break
    return out


def _plausible(sub, inner):
    """子消息判据：字段号都 >=1，且（能把整段吃干 或 至少 2 个字段）。"""
    if not inner:
        return False
    if any(f < 1 or f > 512 for f, _w, _v in inner):
        return False
    if len(inner) >= 2:
        return True
    # 单字段：只有长度很短时才信
    return len(sub) <= 8


def dump(items, depth=0, maxdepth=4, out=None, prefix=""):
    out = out if out is not None else []
    for f, w, v in items:
        pad = "  " * depth
        if w == 2 and isinstance(v, tuple) and v and v[0] == "msg":
            out.append("%s%s: msg {" % (pad, f))
            if depth < maxdepth:
                dump(v[1], depth + 1, maxdepth, out)
            else:
                out.append("%s  ... (%d 项)" % (pad, len(v[1])))
            out.append("%s}" % pad)
        elif w == 2:
            b = v
            txt = ""
            try:
                s = b.decode("utf-8")
                if s.isprintable() and len(s) >= 1:
                    txt = " str=%r" % s
            except Exception:
                pass
            out.append("%s%s: bytes[%d]%s %s" % (pad, f, len(b), txt,
                                                 b[:24].hex()))
        elif w == 0:
            out.append("%s%s: varint %d (0x%X)" % (pad, f, v, v))
        else:
            out.append("%s%s: w%d %s" % (pad, f, w, v.hex()))
    return out


def scan_repeats(items, path=""):
    """统计同一字段号的重复次数与子消息长度分布。"""
    cnt = collections.Counter()
    lens = collections.defaultdict(collections.Counter)
    for f, w, v in items:
        key = "%s.%d/w%d" % (path, f, w)
        cnt[key] += 1
        if w == 2:
            ln = len(v[1]) if isinstance(v, tuple) else len(v)
            lens[key][ln] += 1
    return cnt, lens


def main():
    a = [x for x in sys.argv[1:] if not x.startswith("--")]
    opts = dict(x.split("=", 1) for x in sys.argv[1:] if x.startswith("--") and "=" in x)
    if not a:
        print(__doc__)
        return 2
    p = a[0]
    depth = int(opts.get("--depth", 4))
    maxitems = int(opts.get("--max", 64))
    b = open(p, "rb").read()
    print("[file] %s  %d bytes" % (os.path.basename(p), len(b)))

    # 顶层：可能有多条被拼接的消息，也可能整段就是一条
    items = parse(b, 0, 8, maxitems)
    print("[top] 解出 %d 个字段" % len(items))

    print("\n=== 顶层字段（field号: 出现次数）===")
    cnt, lens = scan_repeats(items)
    for k, c in cnt.most_common(30):
        ls = lens.get(k)
        if ls:
            top = ls.most_common(5)
            print("  %-14s x%-5d 子长度分布 %s" % (k, c, top))
        else:
            print("  %-14s x%-5d" % (k, c))

    print("\n=== 结构 dump（前 %d 项，深度 ≤%d）===" % (maxitems, depth))
    for ln in dump(items, 0, depth):
        print("  " + ln)

    # 找「长度固定且大量重复」的 field —— 逐帧记录的典型特征
    print("\n=== 疑似逐帧记录（同长度重复最多的 field）===")
    cand = []
    for k, ls in lens.items():
        total = sum(ls.values())
        if total < 20:
            continue
        ln, c = ls.most_common(1)[0]
        if c / total > 0.55 and 2 <= ln <= 64:
            cand.append((c, k, ln, total))
    for c, k, ln, total in sorted(cand, reverse=True)[:10]:
        print("  %-14s 定长 %d 字节  %d/%d (%.0f%%)" % (k, ln, c, total, 100.0 * c / total))
    if not cand:
        print("  （无）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
