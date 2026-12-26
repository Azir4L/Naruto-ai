"""在指定段内做「两拍全字段差分」，找出字段值真的在变的 FighterState。

为什么不用位置差分：位置字段常被静态副本重复广播，判据会被骗。
这里直接比较**每个地址上解出来的整份字段值**（hp/mp/L/B/stun/cd/...），
只要任意字段变了就算活；并且按 base 汇总，输出变过的地址清单。

用法：
    py fs_live2.py --seg 0x7c0c30ab5000 --mb 168 --gap 0.5
    py fs_live2.py --hot --gap 0.5
"""
import sys, os, time, argparse, collections
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import nrtread as NR
import proto_find as PF
import proto_fast as FX
import proto_pair3 as P3

WATCH = ("hp", "mp", "distance_from_left", "distance_from_bottom", "distance_from_top",
         "distance_from_right", "stun_frame", "hit_combo_num", "skill1_cd", "skill2_cd",
         "protection_level", "is_free", "can_be_hit", "can_be_move", "cur_skill",
         "attack_type", "dir", "hold_flag", "skill1_special_time_remain",
         "skill2_special_time_remain", "skill3_special_time_remain", "be_hit_boxes",
         "hit_boxes", "pos", "distance_x")


def _sc(v):
    if isinstance(v, (list, tuple)):
        return P3._scalar(v) if v else None
    return v


def key_of(d):
    """抽出用于比较的稳定标量签名（结构化字段转成可比较的短串）。"""
    out = {}
    for k in WATCH:
        v = d.get(k)
        if isinstance(v, (list, tuple, dict)):
            out[k] = str(v)[:48]
        else:
            out[k] = v
    return out


def objs(buf, lo, sch, lim=9000):
    res = []
    for s in FX.msg_starts(buf, lo, limit=lim):
        d, n = P3._dec_at(buf, lo, s, sch)
        if not P3.good(d):
            continue
        cid = _sc(d.get("char_id"))
        if not isinstance(cid, (int, float)):
            continue
        res.append((P3.base_of(int(cid)), s, d))
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seg", default="", help="段起点，如 0x7c0c30ab5000")
    ap.add_argument("--mb", type=float, default=0.0, help="段长度（MB），省略则按 maps 自动推")
    ap.add_argument("--hot", action="store_true", help="用 FX.HOT_SEG")
    ap.add_argument("--gap", type=float, default=0.5)
    ap.add_argument("--lim", type=int, default=9000)
    a = ap.parse_args()

    sch = PF.load_schema()
    rd = NR.Reader()
    if a.hot:
        lo, hi = FX.HOT_SEG
    else:
        lo = int(a.seg, 16)
        if a.mb > 0:
            hi = lo + int(a.mb * 1024 * 1024)
        else:
            segs = {x[0]: x[1] for x in PF.segs(min_mb=1.0)}
            hi = segs.get(lo)
            if not hi:
                print("[live2] 找不到段 %s" % a.seg, flush=True)
                return 2
    print("[live2] 段 %x - %x (%.1f MB)" % (lo, hi, (hi - lo) / 1048576.0), flush=True)

    t0 = time.time()
    A = objs(P3._read_seg(rd, lo, hi), lo, sch, a.lim)
    print("[live2] 拍 A：对象 %d / %.1fs" % (len(A), time.time() - t0), flush=True)
    time.sleep(max(0.05, a.gap))
    t0 = time.time()
    B = objs(P3._read_seg(rd, lo, hi), lo, sch, a.lim)
    print("[live2] 拍 B：对象 %d / %.1fs" % (len(B), time.time() - t0), flush=True)

    da = {s: (base, key_of(d), d) for base, s, d in A}
    db = {s: (base, key_of(d), d) for base, s, d in B}
    common = set(da) & set(db)
    moved = []
    for s in common:
        ka, kb = da[s][1], db[s][1]
        diff = [k for k in ka if ka[k] != kb[k]]
        if diff:
            moved.append((len(diff), s, da[s][0], diff, ka, kb))
    moved.sort(key=lambda x: -x[0])
    print("[live2] common=%d  字段有变化的=%d" % (len(common), len(moved)), flush=True)

    byb = collections.Counter(m[2] for m in moved)
    print("[live2] 变过的 base 分布: %s" % dict(byb.most_common(12)), flush=True)
    for cnt, s, base, diff, ka, kb in moved[:14]:
        print("   base %-6d %x  变了 %d 个字段: %s" % (base, s, cnt, ",".join(diff[:8])), flush=True)
        for k in diff[:4]:
            print("        %-24s %s -> %s" % (k, str(ka[k])[:40], str(kb[k])[:40]), flush=True)

    if not moved:
        # 退一步：全局看某个 base 的字段值集合是否变过（跨地址聚合）
        print("[live2] 无单地址变化，改看跨地址聚合是否有更新：", flush=True)
        agg = collections.defaultdict(set)
        for src in (da, db):
            for s, (base, k, d) in src.items():
                L = k.get("distance_from_left")
                if isinstance(L, (int, float)):
                    agg[base].add(round(float(L), 2))
        for base in sorted(agg)[:10]:
            print("   base %-6d L 值集合 %s" % (base, sorted(agg[base])[:10]), flush=True)
    rd.close()
    return 0 if moved else 1


if __name__ == "__main__":
    sys.exit(main())
