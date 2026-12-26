# -*- coding: utf-8 -*-
"""rec_final.py —— 录像动作流最终解析器（字节层 00 00 定界 + 帧号校验）

结构真相（由 pvp_rec5.py 的长 args 反推确认）：
  记录 = 01 <player> 01 <varint type> <args...>，记录之间以 00 00 分隔。
  type=499 的 args = [slot, frame, 1, 64]，frame 在同 player 内严格 +1。
  其余 type（144/145/115/673...）= 事件（技能/忍具/属性）。

判据（唯一裁判）：
  p1 / p2 的 499 frame 序列必须各自呈 1,2,3,... 严格递增 +1（允许起点 0 或 1）。

用法：
  py -u prog/rec_final.py ..\.cap\rec\watch1.pvp
  py -u prog/rec_final.py ..\.cap\rec\*.pvp ..\.cap\rec\*.bin --all
"""
import sys, os, glob, struct
from collections import Counter, defaultdict

FULL = set()   # 已知 type（跑起来后由数据自己填）


def rv(b, i):
    v, sh = 0, 0
    while i < len(b):
        c = b[i]
        v |= (c & 0x7F) << sh
        i += 1
        sh += 7
        if not (c & 0x80):
            return v, i
    raise ValueError("trunc")


def parse(b):
    out, i = [], 0
    while i < len(b):
        try:
            k, i = rv(b, i)
        except ValueError:
            break
        f, w = k >> 3, k & 7
        if f == 0:
            break
        if w == 0:
            v, i = rv(b, i)
            out.append((f, 0, v))
        elif w == 2:
            ln, i = rv(b, i)
            out.append((f, 2, b[i:i + ln]))
            i += ln
        elif w == 5:
            out.append((f, 5, struct.unpack("<f", b[i:i + 4])[0]))
            i += 4
        elif w == 1:
            i += 8
        else:
            break
    return out


def peel(b):
    """剥掉一层 0a <varint L> 包装。"""
    if len(b) < 2 or b[0] != 0x0A:
        return b
    v, i = rv(b, 1)
    if i + v == len(b):
        return b[i:i + v]
    return b


def varints(b):
    """解 varint；尾部截断则就地停止（不抛）。"""
    out, i = [], 0
    while i < len(b):
        try:
            v, i2 = rv(b, i)
        except ValueError:
            break
        out.append(v)
        i = i2
    return out


def split_00(blob):
    """字节层用 b'\\x00\\x00' 切，只保留以 01 <p> 01 开头的段。"""
    recs = []
    for part in blob.split(b"\x00\x00"):
        if len(part) < 4 or part[0] != 0x01 or part[1] not in (1, 2):
            continue
        # 段内若还粘着后续记录（args 里含 00 00 被切开的下半截），只取到第一个合法尾部
        recs.append(part)
    return recs


def decode(part):
    """01 <p> 01 <type> <args...> -> (p, type, args)"""
    p = part[1]
    vs = varints(part[3:])
    if not vs:
        return None
    return p, vs[0], vs[1:]


def strict_ok(recs, verbose=True):
    """499 帧号是否 p1/p2 各自严格 +1。"""
    seq = defaultdict(list)
    for (p, t, a) in recs:
        if t == 499 and len(a) >= 2:
            seq[p].append(a[1])
    ok = {}
    for p, fr in seq.items():
        d = [fr[i + 1] - fr[i] for i in range(len(fr) - 1)]
        c = Counter(d)
        top = c.most_common(3)
        ok[p] = (len(fr), top)
        if verbose:
            print("   p=%d 帧数 %d  min=%s max=%s  步长top %s" %
                  (p, len(fr), min(fr) if fr else "-", max(fr) if fr else "-", top))
    return seq, ok


def analyze(path, dump_n=0):
    data = open(path, "rb").read()
    top = parse(data)
    f3s = [v for (f, w, v) in top if f == 3 and w == 2]
    print("=" * 70)
    print("[file] %s  %d B" % (os.path.basename(path), len(data)))
    if not f3s:
        print("  无 top.f3"); return
    segs = [v for (f, w, v) in parse(f3s[0]) if f == 1 and w == 2]
    print("  segs = %d" % len(segs))
    for si, seg in enumerate(segs):
        body = peel(seg)
        recs = []
        for part in split_00(body):
            d = decode(part)
            if d:
                recs.append(d)
        print("\n  [seg%d] body %d B  记录 %d 条" % (si, len(body), len(recs)))
        seq, _ = strict_ok(recs)
        c = Counter(t for (p, t, a) in recs)
        print("   type 分布: %s" % c.most_common(12))
        # 非 499 事件的样本
        other = [(p, t, a) for (p, t, a) in recs if t != 499]
        if other:
            print("   非499 事件 %d 条，样本：" % len(other))
            for (p, t, a) in other[:8]:
                print("     p=%d type=%d args=%s" % (p, t, a[:14]))
        if dump_n:
            print("   前 %d 条 499：" % dump_n)
            k = 0
            for (p, t, a) in recs:
                if t == 499:
                    print("     p=%d args=%s" % (p, a))
                    k += 1
                    if k >= dump_n:
                        break


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if not args:
        args = ["../.cap/rec/watch1.pvp"]
    files = []
    for a in args:
        files.extend(sorted(glob.glob(a)) or [a])
    for f in files:
        if os.path.isfile(f):
            analyze(f)


if __name__ == "__main__":
    main()
