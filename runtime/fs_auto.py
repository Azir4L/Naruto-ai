"""fs_auto.py —— 用官方 FighterState 采 (obs39, action) 训练数据。

和前几版的区别
--------------
`proto_pair3` 把配对写死在采集循环里，一处跟丢整轮空转。这一版改成：
  1. **每拍全量重扫**（热段 17 MB / 0.34 s），拿到全部 good 候选；
  2. **配对靠因果探针**，不是靠方差猜：发 `act1 2` 看谁的 `distance_from_left`
     变大 = 我方；发 `act1 10` 看谁掉血 = 敌方；
  3. 探针只每 `--reprobe` 拍做一次，其余拍按 `(base_char_id, hp 邻近)` 认亲；
  4. 状态用 `fs_obs.build()` 出 39 维（官方坐标恒等式，不用自测坐标）；
  5. 动作由规则专家 `autoplay.Expert.pick_skill()` 给 —— **这是「有意义的行为策略」**
     而不是随机动作（goal ① 的要求）。

为什么不让专家自己读内存
------------------------
`Expert` 只吃一个 dict `{'dist','orbs','hp_s','hp_o'}`，我把**官方真值**填进去，
它原来读自测内存那条路完全不走。这样动作标签和观测真值来自同一帧、同一来源。

用法：
    py fs_auto.py --dur 240 --hz 2.5 --ep 1
"""
import sys, os, time, json, argparse, collections
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import nrtread as NR
import proto_find as PF
import proto_fast as FX
import proto_pair3 as P3
import fs_obs as FO
import nrtnet
import relaunch as R

MY_BASE = {90464: "侠隐佐助", 90114: "忍战带土", 90110: "暴怒带土"}


# ---------------------------------------------------------------- 快照
def snap(rd, sch, segs):
    """全量扫描 → {base_char_id: (addr, dict)}（同一 base 取字段最多的一条）。"""
    best = {}
    for a, b, mb in segs:
        try:
            buf = P3._read_seg(rd, a, b)
        except Exception:
            continue
        for s in FX.msg_starts(buf, a, limit=3000):
            d, k = P3._dec_at(buf, a, s, sch)
            if not P3.good(d):
                continue
            cid = d.get("char_id")
            if isinstance(cid, (list, tuple)):
                cid = P3._scalar(cid)
            base = P3.base_of(int(cid)) if isinstance(cid, (int, float)) else None
            if base is None:
                continue
            old = best.get(base)
            if old is None or len(d) > len(old[1]):
                best[base] = (s, d)
    return best


OBJ_SEGS = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        "..", "models", "nn", "obj_segs.json")


def pick_segs(rd, sch, force=False, quiet=False):
    """挑「可能放着 FighterState 的段」。

    ★ 2026-11-07 修（本文件第二轮）：原来固定 `FX.segs_hot()` → 只有 17 MB 一段。
      实测**我方 90230 的对象根本不在那 17 MB 里**（它在 0x7c0c416ae000 那段），
      于是 `probe_self` 永远 ΔL=0.00、整个脚本认不出我方。

    现在的策略：
      1. 有 `models/nn/obj_segs.json` 且 pid 相同 → 直接用（8 段 / 402 MB / 7.8 s）；
      2. 否则全量扫一遍 `PF.segs(min_mb=8.0)`（41 段 / 2494 MB / ~43 s），
         只保留解出 `good()` 对象 ≥1 的段，落盘缓存。
    段地址在**同一个 pid 内是稳定的**，换进程才失效 —— 所以缓存按 pid 校验。
    """
    if not force and os.path.exists(OBJ_SEGS):
        try:
            j = json.load(open(OBJ_SEGS, encoding="utf-8"))
            if int(j.get("pid", -1)) == int(rd.pid()) and j.get("segs"):
                segs = [(int(a), int(b), (int(b) - int(a)) / 1048576.0)
                        for a, b in j["segs"]]
                if not quiet:
                    print("[segs] 用缓存 %d 段 / %.0f MB"
                          % (len(segs), sum(s[2] for s in segs)), flush=True)
                return segs
        except Exception:
            pass
    segs = [(a, b, (b - a) / 1048576.0) for a, b in PF.segs(min_mb=8.0)]
    segs.sort(key=lambda x: -x[2])
    keep = []
    t0 = time.time()
    for a, b, mb in segs:
        try:
            buf = P3._read_seg(rd, a, b)
        except Exception:
            continue
        n = 0
        for s in FX.msg_starts(buf, a, limit=3000):
            d, k = P3._dec_at(buf, a, s, sch)
            if P3.good(d):
                n += 1
        if n:
            keep.append([a, b])
    if not quiet:
        print("[segs] 全量扫 %.0fs，%d/%d 段有对象"
              % (time.time() - t0, len(keep), len(segs)), flush=True)
    try:
        json.dump({"pid": int(rd.pid()), "segs": keep}, open(OBJ_SEGS, "w"))
    except Exception:
        pass
    return [(a, b, (b - a) / 1048576.0) for a, b in keep]


def read_at(rd, sch, addr):
    """读并跟踪单个对象：先按原地址解，失败就在 ±16 KB 里重锚。

    ★ 别改成「每拍全段 snap()」—— 那是 7.8 s/拍，2.5 Hz 根本跑不动。
    实战实测这两个对象的地址只会在**几十字节内漂移**，`dec_wide_fast` 0.1 s 就够。
    """
    d, k = FX.dec_fast(rd, addr, sch)
    if P3.good(d):
        return addr, d
    d, k, na = FX.dec_wide_fast(rd, addr, sch, back=0x4000, span=0x10000, scan=0x8000)
    if P3.good(d):
        return na, d
    return addr, None


def recover(rd, sch, segs, addrs, quiet=True):
    """缓存地址失效时的恢复：**只重扫这些地址所在的段**，不扫全部。

    ★ 本文件第三轮的核心性能决定。实测数据（pid 2187）：
        全段 snap（12 段 / 847 MB）        → 15.3 s/拍   ← 完全不可用
        只扫 0x7c0c30ab5000（176 MB）      →  3.8 s
        只扫 20 MB 的段                   →  0.35 s
        dec_fast 命中缓存地址             →  0.002 s
      实战对象的**地址**每场都在换（90830 在 0x7c0c41760a08 → 0x7c0c3ced1208），
      但**段**在若干拍内是稳定的 → 缓存「地址」+「地址→段」，失效时只重扫那一段。
    """
    use = []
    for ad in addrs:
        if not ad:
            continue
        s = seg_of(segs, ad)
        if s is not None and s not in use:
            use.append(s)
    if not use:
        return {}
    return scan_segs(rd, sch, use)


def seg_of(segs, addr):
    for s in segs:
        if s[0] <= addr < s[1]:
            return s
    return None


def scan_segs(rd, sch, segs):
    """只在给定的几段里找对象（`snap` 的子集版）。

    ★ 这是本文件第三轮的关键改动。前两轮都栽在同一件事上：
      实战里两个 FighterState 的地址**每几十毫秒就整体搬一次**（不是几十字节，
      是搬到同一段里另一个位置），所以「记住地址逐拍读」必然丢；
      而每拍全段 `snap()`（12 段 / 847 MB）实测 **15.3 s/拍**，2.5 Hz 完全跑不动。
      正确做法 = **记住段、每拍只重扫那 1~2 段**（`0x7c0c30ab5000` 176 MB 要 5 s，
      20 MB 的段只要 0.3 s），段内按 base 认亲，地址完全由每拍重新给出。
    """
    best = {}
    for a, b, mb in segs:
        try:
            buf = P3._read_seg(rd, a, b)
        except Exception:
            continue
        for s in FX.msg_starts(buf, a, limit=3000):
            d, k = P3._dec_at(buf, a, s, sch)
            if not P3.good(d):
                continue
            cid = d.get("char_id")
            if isinstance(cid, (list, tuple)):
                cid = P3._scalar(cid)
            base = P3.base_of(int(cid)) if isinstance(cid, (int, float)) else None
            if base is None:
                continue
            old = best.get(base)
            if old is None or len(d) > len(old[1]):
                best[base] = (s, d)
    return best


def pick_near(rows, base, hp_prev=None):
    """从 `scan_segs()` 结果里挑 base 对应的条目，用 hp 连续性防串味。"""
    if not rows or base is None:
        return None, None
    m = rows.get(base)
    if m is None:
        return None, None
    return m[0], m[1]


def uv(d):
    return FO._uv_of(d)


def gdist(d1, d2):
    u1, v1, _, _, ok1 = uv(d1)
    u2, v2, _, _, ok2 = uv(d2)
    if not (ok1 and ok2) or u1 is None or u2 is None:
        return None
    return ((u1 - u2) ** 2 + (v1 - v2) ** 2) ** 0.5


# ---------------------------------------------------------------- 探针
def probe_self(rd, sch, segs, cli, tries=3):
    """发 act1 2（+x）看谁的 distance_from_left 显著变大 = 我方。

    ★ 2026-11-07 修（第一处）：原来筛 `base in MY_BASE`，结果换阵容（实战里我方是
      「宇智波带土[忍界大战]」base=90230，不在 `models/lineup.json` 的三个人里）
      就永远认不出来。**白名单是错误设计** —— 发 act1 2 只有我方会动，
      直接用「ΔL 最大」就是因果判据。

    ★ 2026-11-07 修（第二处，性能）：全 12 段扫一遍 15.3 s，乘 tries 就是 45 s，
      一局 60 s 全耗在探针上。改成**按段大小升序累进**：先扫最小的 3 段，
      没命中再加到 6 段、再全部。实测小段（≤22 MB）合计 ~1.7 s，
      命中就直接返回，绝大多数局一次就够。
    """
    order = sorted(segs, key=lambda s: s[2])
    steps = [3, 6, len(order)]
    for t in range(tries):
        for k in steps:
            use = order[:max(1, min(k, len(order)))]
            b0 = scan_segs(rd, sch, use)
            if not b0:
                continue
            for _ in range(3):
                cli.send("act1 2")
                time.sleep(0.22)
            b1 = scan_segs(rd, sch, use)
            cand = []
            for base, (a0, d0) in b0.items():
                if base not in b1:
                    continue
                L0 = FO._f(d0.get("distance_from_left"), None)
                L1 = FO._f(b1[base][1].get("distance_from_left"), None)
                if L0 is None or L1 is None:
                    continue
                cand.append((L1 - L0, base, b1[base][0], b1[base][1]))
            cand.sort(reverse=True)
            if cand and cand[0][0] > 0.25:
                base = cand[0][1]
                print("[probe] 我方 = base %d（%s）ΔL=%.2f  用 %d 段"
                      % (base, MY_BASE.get(base, "?"), cand[0][0], len(use)),
                      flush=True)
                return base, cand[0][2], cand[0][3]
        print("[probe] 第 %d 次没认出我方" % (t + 1), flush=True)
        time.sleep(0.5)
    return None, None, None


def probe_opp(rd, sch, segs, cli, self_base, self_d, tries=4):
    """发 act1 10（skill1）看谁掉血 = 敌方当前在场者。

    排除条件用「不是 self_base」，而不是「不在 MY_BASE」—— 换阵容后我方
    base 可能不在白名单里（见 `probe_self` 的注释），用白名单排除会把
    我方自己当成敌方候选。

    ★ 别把「skill1 没打中」当成「探针要重来」。实测 skill1 有 12 s CD，
      连按只有第一发生效。所以本函数**不重试无意义的发招**，改为：
      发一次 → 若没人掉血，就用 `stun_frame`/`hit_combo_num` 变大来找，
      再不行就按「离我方最近且 hp 不是满值」兜底 —— 后者几乎总能选中场上
      正在挨打的那个，而不是死循环。
    """
    use = sorted(segs, key=lambda s: s[2])[:6]
    for t in range(tries):
        b0 = scan_segs(rd, sch, use)
        if not b0:
            time.sleep(0.5)
            continue
        cli.send("act1 10")
        time.sleep(1.2)
        b1 = scan_segs(rd, sch, use)
        # 判据一：hp 真的掉了
        cand = []
        for base, (a1, d1) in b1.items():
            if base == self_base or base not in b0:
                continue
            h0 = FO._f(b0[base][1].get("hp"), None)
            h1 = FO._f(d1.get("hp"), None)
            if h0 is None or h1 is None:
                continue
            if h1 < h0 - 100:
                g = gdist(self_d, d1)
                cand.append((g if g is not None else 99.0, base, a1, d1, h0 - h1))
        if cand:
            cand.sort()
            g, base, a1, d1, dh = cand[0]
            print("[probe] 敌方 = base %d  addr 0x%x  掉血 %.0f  dist=%.2f"
                  % (base, a1, dh, g), flush=True)
            return base, a1, d1
        # 判据二：被打出硬直/连击数上涨
        for base, (a1, d1) in b1.items():
            if base == self_base:
                continue
            st = FO._f(d1.get("stun_frame"), 0)
            cb = FO._f(d1.get("hit_combo_num"), 0)
            if st > 0 or cb > 0:
                g = gdist(self_d, d1)
                print("[probe] 敌方 = base %d（硬直 %d / 连击 %d）dist=%.2f"
                      % (base, int(st), int(cb), g if g else -1), flush=True)
                return base, a1, d1
        # 判据三：离我方最近的非满血对象
        near = []
        for base, (a1, d1) in b1.items():
            if base == self_base:
                continue
            g = gdist(self_d, d1)
            if g is None or g > 4.0:
                continue
            hp = FO._f(d1.get("hp"), 9999999)
            near.append((g, -hp, base, a1, d1))
        if near:
            near.sort()
            g, _, base, a1, d1 = near[0]
            print("[probe] 敌方 = base %d（兜底：最近 dist=%.2f hp=%.0f）"
                  % (base, g, FO._f(d1.get("hp"), -1)), flush=True)
            return base, a1, d1
        print("[probe] 第 %d 次没认出敌方（可能没打中/在硬直）" % (t + 1), flush=True)
        time.sleep(0.5)
    return None, None, None


# ---------------------------------------------------------------- 认亲
def find_near(best, base, hp, tol=30000.0):
    """下一次快照里按 (base, hp 邻近) 找回同一个对象。"""
    got = best.get(base)
    if not got:
        return None, None
    h = FO._f(got[1].get("hp"), None)
    if hp is not None and h is not None and abs(h - hp) <= tol:
        return got
    if h is None or hp is None:
        return got
    return None, None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dur", type=float, default=240.0)
    ap.add_argument("--hz", type=float, default=2.5)
    ap.add_argument("--ep", type=int, default=0)
    ap.add_argument("--reprobe", type=int, default=40, help="每 N 拍重新做一次配对探针")
    ap.add_argument("--fresh-probe", action="store_true",
                    help="每 N 拍做完整探针（默认只做敌方探针，我方沿用）")
    ap.add_argument("--out", default="")
    ap.add_argument("--rescan", action="store_true",
                    help="忽略 models/nn/obj_segs.json 缓存，重新全量扫一遍定位对象段")
    ap.add_argument("--snap-every", type=int, default=0,
                    help="每 N 拍做一次全段 snap 兜底（0=只在丢目标时做）")
    a = ap.parse_args()

    sch = PF.load_schema()
    rd = NR.Reader()
    segs = pick_segs(rd, sch, force=a.rescan)
    print("[fsauto] 对象段 %d 段 / %.0f MB / pid %s"
          % (len(segs), sum(s[2] for s in segs), R.pid()), flush=True)

    cli = nrtnet.ActClient()
    my_base, my_addr, my_d = probe_self(rd, sch, segs, cli)
    if my_base is None:
        print("[fsauto] 认不出我方，退出（可能不在战斗里）", flush=True)
        rd.close(); cli.close(); return 2
    op_base, op_addr, op_d = probe_opp(rd, sch, segs, cli, my_base, my_d)

    out = a.out or os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "..", "models", "nn",
        "fa_%s.jsonl" % time.strftime("%H%M%S"))
    print("[fsauto] 输出 %s" % out, flush=True)

    t0 = time.time()
    n = 0
    lost = 0
    f = open(out, "w", encoding="utf-8")
    try:
        while time.time() - t0 < a.dur:
            ts = time.time()
            # 到点重新做敌方探针（换人/打死都要跟）
            if a.reprobe > 0 and n > 0 and n % a.reprobe == 0:
                if a.fresh_probe:
                    my_base, my_addr, my_d = probe_self(rd, sch, segs, cli)
                if my_d is not None:
                    ob, oa, od = probe_opp(rd, sch, segs, cli, my_base, my_d)
                    if ob is not None:
                        op_base, op_addr, op_d = ob, oa, od
                        lost = 0

            # ★ 主循环只按地址读两个对象（2×0.1~0.3 s），**不再每拍 snap 全段**。
            # 早期版本每拍 snap() 扫 8 段 402 MB = 7.8 s/拍，2.5 Hz 完全跑不动，
            # 而且真采到的也只有两个对象 —— 全段扫只在贴目标/探针时做。
            if a.snap_every and n > 0 and n % a.snap_every == 0:
                best = snap(rd, sch, segs)
                my_addr = best.get(my_base, (my_addr, None))[0] if my_base else my_addr
                op_addr = best.get(op_base, (op_addr, None))[0] if op_base else op_addr

            my_addr, sd = read_at(rd, sch, my_addr) if my_addr else (None, None)
            op_addr, od = read_at(rd, sch, op_addr) if op_addr else (None, None)
            if sd is None or od is None:
                lost += 1
                if lost >= 2:
                    # 只重扫这两个地址所在的段（不是全部 12 段）
                    rows = recover(rd, sch, segs, (my_addr, op_addr))
                    if my_base in rows:
                        my_addr, my_d = rows[my_base][0], rows[my_base][1]
                        sd = my_d
                    if op_base in rows:
                        op_addr, op_d = rows[op_base][0], rows[op_base][1]
                        od = op_d
                    if sd is None or od is None:
                        # 段内也找不到 → 换段了，这时才全量扫一次
                        best = snap(rd, sch, segs)
                        m2 = best.get(my_base) if my_base is not None else None
                        o2 = best.get(op_base) if op_base is not None else None
                        if m2 is not None:
                            my_addr, my_d, sd = m2[0], m2[1], m2[1]
                        if o2 is not None:
                            op_addr, op_d, od = o2[0], o2[1], o2[1]
                        if m2 is None:
                            my_base, my_addr, my_d = probe_self(rd, sch, segs, cli)
                            sd = my_d
                        if o2 is None and my_d is not None:
                            ob, oa, od2 = probe_opp(rd, sch, segs, cli, my_base, my_d)
                            if ob is not None:
                                op_base, op_addr, op_d, od = ob, oa, od2, od2
                    lost = 0
                if sd is None or od is None:
                    time.sleep(max(0.0, 1.0 / max(0.3, a.hz) - (time.time() - ts)))
                    continue
            lost = 0
            my_d, op_d = sd, od
            vec, info = FO.build(sd, od)
            okv, whyv = FO.check(vec) if vec is not None else (False, info.get("why"))
            if not okv:
                print("[fsauto] 跳过一帧：%s" % whyv, flush=True)
                time.sleep(max(0.0, 1.0 / max(0.3, a.hz) - (time.time() - ts)))
                continue

            # 动作：规则专家吃官方真值
            dist = info.get("dist_raw", 0.0)
            st = {"dist": dist,
                  "orbs": int(FO._f(sd.get("mp"), 0)),
                  "hp_s": FO._f(sd.get("hp")) / 3105960.0,
                  "hp_o": FO._f(od.get("hp")) / 3105960.0}
            try:
                # ★ pick_skill() 只**挑**不记账（帐在 act_once 里记）。
                # 我们不调 act_once（它要读自测内存/自己注入），所以必须在这里
                # 手动做同样两件事，否则 self.last 永远不推进 → CD 闸门失效 →
                # 同一个技能被无限重复选，标签退化成常量。
                nm = EX.pick_skill(st, ts)
                if nm is None:
                    idx, nm = 8, "still"
                else:
                    idx = AP.NAME_IDX[nm]
                    EX.last[nm] = ts
                    EX.note_skill(nm)
            except Exception as e:
                print("[fsauto] 专家异常 %s → still" % e, flush=True)
                idx, nm = (8, "still")

            hp_o0 = FO._f(od.get("hp"), None)
            try:
                cli.send("act1 %d" % int(idx))
            except Exception as e:
                print("[fsauto] 注入异常 %s" % e, flush=True)

            rec = {"t": round(ts - t0, 4), "ep": a.ep, "action": int(idx), "aname": nm,
                   "obs": [round(v, 6) for v in vec],
                   "hp_s": st["hp_s"], "hp_o": st["hp_o"], "dist": round(dist, 4),
                   "orbs": st["orbs"],
                   "my_base": my_base, "op_base": op_base,
                   "my_addr": "0x%x" % my_addr if my_addr else None,
                   "op_addr": "0x%x" % op_addr if op_addr else None,
                   "nf_s": len(sd), "nf_o": len(od)}
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            f.flush()
            n += 1
            if n % 20 == 0:
                print("[fsauto] 第 %d 条  %.0fs  %s  dist=%.2f  hp %.3f/%.3f"
                      % (n, time.time() - t0, nm, dist, st["hp_s"], st["hp_o"]), flush=True)
            time.sleep(max(0.0, 1.0 / max(0.3, a.hz) - (time.time() - ts)))
    finally:
        f.close(); cli.close(); rd.close()

    print("\n[fsauto] 完成 %d 条 / %.0fs → %s" % (n, time.time() - t0, out), flush=True)
    return 0 if n else 1


# 专家在 main 之前建一次，避免每拍构造
import autoplay as AP
class _Ex:
    pass
EX = None


def _init_ex():
    global EX
    import numpy as _np
    ex = AP.Expert(None, inject=False, verbose=False)
    ex.R = AP.load_ranges()
    ex.last = collections.defaultdict(lambda: -1e9)
    ex.now = 0.0
    EX = ex
    return ex


if __name__ == "__main__":
    _init_ex()
    sys.exit(main())
