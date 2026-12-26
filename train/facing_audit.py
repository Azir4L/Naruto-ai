#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
facing_audit.py —— 用离线语料证明「自身朝向」是不是缺失的决定性维度

为什么盯住朝向
--------------
`runtime/dash_hit_window.py` 早就实测过一个极端对比（`docs/` 里也有）：

    skill1 面向敌人、距离 6.12（远超标称射程 1.8）→ **100% 命中**
    skill1 背向敌人                        → **0% 命中**

因为 `skill1/skill3/c3c2/c3a/c1a/extra` 全是**冲刺型**：命中判定发生在
冲刺扫掠带上，而冲刺方向 = **角色当前朝向**（由最后一次方向键决定）。

可是 `runtime/obs_contract.py` 的 34 维里：

    I_SELF_U=15  I_SELF_V=16  I_OPP_U=17  I_OPP_V=18  I_DIST=19
    I_REL_COS=20 I_REL_SIN=21        ← 这是「我指向对手」的相对方向

**没有任何一维是我的朝向**。也就是说：对同一个 (位置, 距离, CD) 状态，
朝向对敌人时该放冲刺招、背向时该先转身——模型看不到区别，只能给同一标签。
这正是「同观测不同标签」，和 Bug 14 / Bug 34 同构。

本脚本不碰设备，纯离线：从 `action` 序列重建每一拍的朝向，
再统计「冲刺招命中率 vs 朝向-敌方夹角」。

判据
----
如果命中率在 |夹角| 小（正对）与大（背向）之间差距 > 0.25，
就证明朝向是必需的观测维度，值得去内存里读旋转四元数。

用法
----
    py train/facing_audit.py --glob ".cap/teach-1107-*.jsonl"
    py train/facing_audit.py --glob ".cap/teach-*.jsonl" --min-n 20
"""
import argparse
import glob
import json
import math
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
ROOT = os.path.dirname(HERE)

# 八向编号 → (du, dv)。u=x（横向），v=(y+z)/√2（纵深）
# 依据 runtime/act_guard.py 的 DIRS=(6,0,4,2) 与实测帧差：
#   2 = E(+x)  6 = W(-x)  0 = N(+v)  4 = S(-v)
DIR_UV = {
    0: (0.0, 1.0),           # N
    1: (0.7071, 0.7071),     # NE   ← 首版误写成 (-0.7071,0.7071)，自检 cos=-0.636 抓出
    2: (1.0, 0.0),           # E
    3: (0.7071, -0.7071),    # SE
    4: (0.0, -1.0),          # S
    5: (-0.7071, -0.7071),   # SW
    6: (-1.0, 0.0),          # W
    7: (-0.7071, 0.7071),    # NW   ← 首版误写成 (0.7071,0.7071)，自检 cos=-0.612 抓出
}

MOVE = set(range(0, 8))
DASH = {"skill1", "skill3", "c3c2", "c3a", "c1a", "extra"}     # 冲刺型
NODASH = {"skill2", "attack", "scroll", "summon"}               # 定点型（对照）


def uv(p):
    return (float(p[0]), (float(p[1]) + float(p[2])) / math.sqrt(2.0))


def load_rows(pattern):
    out = []
    for p in sorted(glob.glob(pattern)):
        if p.endswith("-reattr.jsonl"):
            continue
        rows = []
        with open(p, encoding="utf-8") as f:
            for ln in f:
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    rows.append(json.loads(ln))
                except Exception:
                    continue
        if rows:
            out.append((os.path.basename(p), rows))
    return out


def collect(files):
    """返回每个攻击样本的 (aname, |夹角|°, hit, dist)。"""
    recs = []
    # 先验证方向编号与坐标位移是否一致（自检）
    dir_delta = {d: [] for d in range(8)}
    for fname, rows in files:
        facing = None
        for i, r in enumerate(rows):
            act = int(r.get("action", -1))
            loc = r.get("loc") or {}
            me, op = loc.get("self"), loc.get("opp")
            if act in MOVE and i + 1 < len(rows):
                nxt = (rows[i + 1].get("loc") or {}).get("self")
                if me and nxt:
                    try:
                        a, b = uv(me), uv(nxt)
                        dir_delta[act].append((b[0] - a[0], b[1] - a[1]))
                    except Exception:
                        pass
            if act in MOVE:
                facing = DIR_UV[act]
            if 9 <= act <= 21 and act != 15 and me and op:
                aname = r.get("aname") or ""
                if facing is None:
                    continue
                try:
                    a, b = uv(me), uv(op)
                except Exception:
                    continue
                du, dv = b[0] - a[0], b[1] - a[1]
                n = math.hypot(du, dv)
                if n < 1e-6:
                    continue
                cosang = (facing[0] * du + facing[1] * dv) / n
                cosang = max(-1.0, min(1.0, cosang))
                ang = math.degrees(math.acos(cosang))
                recs.append((aname, ang, 1.0 if r.get("hit") else 0.0, n))
    return recs, dir_delta


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--glob", default=".cap/teach-1107-*.jsonl")
    ap.add_argument("--min-n", type=int, default=15)
    a = ap.parse_args()

    files = load_rows(a.glob)
    if not files:
        raise SystemExit("没读到文件：%s" % a.glob)
    recs, dir_delta = collect(files)
    dash_all = [r for r in recs if r[0] in DASH]
    print("[face] %d 文件 / 攻击样本 %d 个" % (len(files), len(recs)))

    # ---------------------------------------------------- 方向自检
    print("\n[face] === 方向编号自检（平均位移 uv）===")
    for d in range(8):
        v = np.asarray(dir_delta[d], dtype=np.float64)
        if len(v) < 30:
            print("  dir%d 样本不足 %d" % (d, len(v)))
            continue
        m = v.mean(0)
        exp = DIR_UV[d]
        cosang = (m[0] * exp[0] + m[1] * exp[1]) / (np.linalg.norm(m) + 1e-12)
        print("  dir%d  期望(%.2f,%.2f)  实测(%+.3f,%+.3f)  n=%-6d 对齐 cos=%.3f"
              % (d, exp[0], exp[1], m[0], m[1], len(v), cosang))

    # ---------------------------------------------------- 分桶（按距离分层，排除混杂）
    bins = [(0, 30), (30, 60), (60, 90), (90, 120), (120, 150), (150, 181)]
    DBINS = [(0.0, 1.2), (1.2, 2.2), (2.2, 3.2), (3.2, 99.0)]
    for label, group in (("冲刺型", DASH), ("定点型（对照）", NODASH)):
        sub = [r for r in recs if r[0] in group]
        if not sub:
            continue
        print("\n[face] === %s：朝向-敌方夹角 vs 命中率（n=%d）===" % (label, len(sub)))
        print("  %-12s %-7s %-8s %s" % ("夹角区间", "n", "命中率", "平均距离"))
        for lo, hi in bins:
            g = [r for r in sub if lo <= r[1] < hi]
            if not g:
                continue
            hr = sum(x[2] for x in g) / len(g)
            md = sum(x[3] for x in g) / len(g)
            print("  %3d°~%3d°    %-7d %-8.3f %.2f" % (lo, hi, len(g), hr, md))
        near = [r for r in sub if r[1] < 60]
        back = [r for r in sub if r[1] >= 120]
        if len(near) >= a.min_n and len(back) >= a.min_n:
            hn = sum(x[2] for x in near) / len(near)
            hb = sum(x[2] for x in back) / len(back)
            print("  ★ 正对(<60°) %.3f (n=%d)  vs  背向(>=120°) %.3f (n=%d)  → 差 %+.3f"
                  % (hn, len(near), hb, len(back), hn - hb))

    # ---------------------------------------------------- 逐招
    print("\n[face] === 逐招：正对 vs 背向命中率 ===")
    print("  %-8s %-6s %-8s %-6s %-8s %s" % ("招式", "正对n", "正对命中", "背向n", "背向命中", "差"))
    names = sorted(set(r[0] for r in recs))
    rows = []
    for nm in names:
        sub = [r for r in recs if r[0] == nm]
        near = [r for r in sub if r[1] < 60]
        back = [r for r in sub if r[1] >= 120]
        if len(near) < 8 or len(back) < 8:
            continue
        hn = sum(x[2] for x in near) / len(near)
        hb = sum(x[2] for x in back) / len(back)
        rows.append((nm, len(near), hn, len(back), hb, hn - hb))
    for nm, n1, h1, n2, h2, d in sorted(rows, key=lambda t: -t[5]):
        print("  %-8s %-6d %-8.3f %-6d %-8.3f %+.3f" % (nm, n1, h1, n2, h2, d))

    # ---------------------------------------------------- 按距离分层（排除混杂）
    print("\n[face] === 按距离分层：冲刺型 正对 vs 背向（排除「背向时距离更远」的混杂）===")
    print("  %-10s %-16s %-18s %s" % ("距离区间", "正对 n/命中", "背向 n/命中", "差"))
    strat = []
    for lo, hi in DBINS:
        sub = [r for r in dash_all if lo <= r[3] < hi]
        near = [r for r in sub if r[1] < 60]
        back = [r for r in sub if r[1] >= 120]
        if len(near) < 8 or len(back) < 8:
            print("  %.1f~%.1f    样本不足 (正对 %d / 背向 %d)" % (lo, hi, len(near), len(back)))
            continue
        hn = sum(x[2] for x in near) / len(near)
        hb = sum(x[2] for x in back) / len(back)
        strat.append((lo, hi, len(near), hn, len(back), hb, hn - hb))
        print("  %.1f~%-6.1f %d / %.3f      %d / %.3f        %+.3f"
              % (lo, hi, len(near), hn, len(back), hb, hn - hb))

    # ---------------------------------------------------- 判定
    # 判据演进（v1 的全局 0.25 太粗）：
    #   朝向只在「需要冲刺才够得着」的距离上有意义；贴身(<1.2)时任何朝向都能中，
    #   所以必须按距离分层看，取「分层后每一层的有效层都 >= 0.15」。
    print("\n[face] 判据 v2：按距离分层，1.2 身位以上的各层「正对 − 背向」>= 0.15 → 朝向是必需维度。")
    dash = [r for r in recs if r[0] in DASH]
    near = [r for r in dash if r[1] < 60]
    back = [r for r in dash if r[1] >= 120]
    if len(near) >= a.min_n and len(back) >= a.min_n:
        hn = sum(x[2] for x in near) / len(near)
        hb = sum(x[2] for x in back) / len(back)
        eff = [t for t in strat if t[0] >= 1.2 and t[6] >= 0.15]
        print("[face] 全局（含贴身混杂）：%.3f → %.3f = %+.3f" % (hn, hb, hn - hb))
        print("[face] 分层有效层（>=1.2 身位 且 Δ>=0.15）：%d / %d"
              % (len(eff), len([t for t in strat if t[0] >= 1.2])))
        for t in strat:
            if t[0] >= 1.2:
                print("        %.1f~%.1f 身位  Δ=%+.3f  (n=%d/%d)"
                      % (t[0], t[1], t[6], t[2], t[4]))
        ok = len(eff) >= 2 and len(eff) == len([t for t in strat if t[0] >= 1.2])
        if ok:
            print("[face] ★ 成立。朝向进 obs：采集时 = 最后一次非 still 方向键，"
                  "部署时同样可从自身动作历史算出（合法本体感知，非未来信息）。")
        else:
            print("[face] ✗ 不成立。朝向不是主要瓶颈，别去读旋转四元数。")
    else:
        print("[face] 样本不足（正对 %d / 背向 %d），无法判定。" % (len(near), len(back)))

    outp = os.path.join(ROOT, "models", "facing_audit.json")
    with open(outp, "w", encoding="utf-8") as f:
        json.dump({"n": len(recs),
                   "per_skill": [{"name": nm, "near_n": int(n1), "near_hr": h1,
                                  "back_n": int(n2), "back_hr": h2, "diff": d}
                                 for nm, n1, h1, n2, h2, d in rows]},
                  f, ensure_ascii=False, indent=1)
    print("[face] 落盘 %s" % outp)


if __name__ == "__main__":
    main()
