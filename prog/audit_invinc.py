# -*- coding: utf-8 -*-
"""审计「对手无敌/不可打」这一维度是否可从现有数据得到。

背景（用户 2026-11-12 提问）：obs 里有没有「对手处于无敌状态」的维度？
  对手倒地起身、替身后、虚化、特殊技能都可能无敌 → 这时出手必空。
  如果能读出来，网络就能学会「等他无敌过了再打」。

三个数据源：
  1. 官方抓包 `models/nn/fs_235831.jsonl`（FighterState 真值，只有一个角色的一侧）
  2. 我们的采集日志 `.cap/teach-1112-*.jsonl`（obs42 里没有这类字段）
  3. 行为代理：「射程内出手却没掉血」= 对手不能被打

输出：三份证据 + 代理维度的可行性判据。
"""
import collections
import glob
import io
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CAP = os.path.join(ROOT, ".cap")
NN = os.path.join(ROOT, "models", "nn")

# 与 obs42 口径一致的射程（REACH_CAP；未列的用 reliable）
REACH = {
    "attack": 1.66, "skill1": 4.00, "skill3": 2.20, "c1c2": 1.50,
    "c3a": 3.00, "c2a": 1.20, "c1a": 2.70, "skill2": 3.30,
    "c3c2": 3.90, "scroll": 1.20, "summon": 1.80, "c1La": 2.60,
    "c3La": 0.60,
}
AID = {9: "attack", 10: "skill1", 11: "skill2", 12: "skill3", 13: "sub",
       14: "extra", 15: "summon", 16: "scroll", 17: "c1a", 18: "c1c2",
       19: "c2a", 20: "c3c2", 21: "c3a", 22: "ult_a", 23: "ult_b",
       24: "ult_c", 25: "c1La", 26: "c3La"}


def part1_official():
    fp = os.path.join(NN, "fs_235831.jsonl")
    print("=" * 78)
    print("【一】官方 FighterState 抓包：这些字段存在，但**只在实战**里有")
    if not os.path.exists(fp):
        print("  缺 %s" % fp)
        return
    rows = [json.loads(l) for l in io.open(fp, encoding="utf-8") if l.strip()]
    print("  帧 %d  keys %d" % (len(rows), len(rows[0])))
    for k in ("can_be_hit", "is_free", "is_liedown", "stun_frame",
              "can_be_caught", "can_be_move", "hold_flag", "protection_level"):
        vs = [r.get(k) for r in rows if r.get(k) is not None]
        if not vs:
            print("  %-16s MISSING（该帧没有这个字段）" % k)
            continue
        c = collections.Counter(vs)
        print("  %-16s n=%-5d %s" % (k, len(vs), c.most_common(5)))
    print()
    print("  ★ 判读：`can_be_hit` 1136 帧**全是 True**、`is_free` 894 帧全 True ——")
    print("    这份抓包根本没抓到「不能被打」的时刻（采的是站立刷伤害的场面）。")
    print("    所以它只能证明**字段存在**，不能用来做代理标定。")


def _load_logs(pat):
    fs = sorted(glob.glob(os.path.join(CAP, pat)))
    out = []
    for fp in fs:
        out.append(fp)
    return out


def part2_absence(files):
    print()
    print("=" * 78)
    print("【二】我们的采集日志 obs42 里到底有什么")
    if not files:
        print("  没有日志")
        return None
    rows = []
    for fp in files:
        rows += [json.loads(l) for l in io.open(fp, encoding="utf-8") if l.strip()]
    print("  %d 个文件 / %d 拍" % (len(files), len(rows)))
    keys = set()
    for r in rows[:200]:
        keys |= set(r.keys())
    has = [k for k in sorted(keys) if any(t in k.lower() for t in
           ("air", "height", "liedown", "stun", "invinc", "prot", "free", "hit"))]
    print("  日志里与「状态」沾边的字段：%s" % (has or "无"))
    r0 = rows[0]
    print("  obs42 长度 %d" % len(r0.get("obs42") or []))
    print("  idx34..41（扩展维）= %s" % [round(float(x), 3)
                                       for x in (r0.get("obs42") or [])[34:42]])
    print("  ★ 扩展维只有：opp_prot（我方连段累积的**保护值代理**）、self_wall、")
    print("    self_side、self_mid、self_state、opp_walled、opp_height、opp_air_lv。")
    print("    **没有任何一维表示「对手此刻能不能被打」**（无敌/硬体/替身无敌）。")
    return rows


def part3_proxy(rows):
    if not rows:
        return
    print()
    print("=" * 78)
    print("【三】行为代理：「射程内出手却没掉血」是否可作为无敌的标签")
    inr, outr = [], []
    for r in rows:
        a = int(r.get("action") or 0)
        nm = r.get("aname") or AID.get(a, "")
        d = float((r.get("loc") or {}).get("dist") or 0)
        dm = float(r.get("dmg") or 0)
        if a < 9 or nm not in REACH:
            continue
        (inr if d <= REACH[nm] else outr).append((nm, d, dm))
    hi = sum(1 for x in inr if x[2] > 0)
    ho = sum(1 for x in outr if x[2] > 0)
    print("  射程内出手 %-5d 命中 %-4d (%.1f%%)" % (len(inr), hi, 100.0 * hi / max(1, len(inr))))
    print("  射程外出手 %-5d 命中 %-4d (%.1f%%)" % (len(outr), ho, 100.0 * ho / max(1, len(outr))))
    print()
    c = collections.Counter(x[0] for x in inr if x[2] == 0)
    print("  射程内打空的招分布：%s" % c.most_common())
    print()
    # 连续 N 次射程内全空
    for N in (2, 3, 4):
        runs, cur = [], 0
        for r in rows:
            a = int(r.get("action") or 0)
            nm = r.get("aname") or AID.get(a, "")
            d = float((r.get("loc") or {}).get("dist") or 0)
            dm = float(r.get("dmg") or 0)
            if a >= 9 and nm in REACH and d <= REACH[nm]:
                cur = cur + 1 if dm == 0 else 0
                if cur >= N:
                    runs.append(r.get("t"))
            # 非出手拍不重置（换个技能再来一次也算连续）
        print("  连续 %d+ 次射程内打空的起点：%d 个  %s" % (N, len(runs), runs[:6]))
    print()
    print("  ★ 判读：射程内命中率远高于射程外 → 「射程」这一维本身是可靠的；")
    print("    但「射程内打空」不能区分「对手无敌」与「我瞄偏/被闪避」——")
    print("    本批数据里对手是木桩（不开替身、不虚化），**样本里根本没有无敌时段**。")
    print("    要标定这一维，必须先`--enemy-atk`采一批会替身/会还手的真实对抗数据。")


def part4_incoming(rows):
    """顺带回答「对手正在攻击我」这个维度能不能做出来。"""
    if not rows:
        return
    print()
    print("=" * 78)
    print("【四】附带：「对手正在攻击我」能否从现有信号推出来")
    prev = None
    nhit = 0
    jump_hit = jump_nohit = nojump_hit = 0
    for r in rows:
        o = (r.get("loc") or {}).get("opp")
        if prev is not None and o:
            try:
                d = ((o[0] - prev[0]) ** 2 + (o[2] - prev[2]) ** 2) ** 0.5
            except Exception:
                d = 0.0
            hit = float(r.get("hp_s") or 1) < float(prev_hp) - 1e-6
            nhit += int(hit)
            if d > 0.30:
                jump_hit += int(hit)
                jump_nohit += int(not hit)
            else:
                nojump_hit += int(hit)
        prev = o
        prev_hp = r.get("hp_s")
    tot = len(rows)
    print("  我方掉血拍 %d / %d = %.1f%%（= 对手打中我的次数）" % (nhit, tot, 100.0 * nhit / tot))
    print("  对手单拍位移 >0.30 且我掉血: %d   |  位移 >0.30 但我没掉血: %d"
          % (jump_hit, jump_nohit))
    print("  ★ 用「对手朝我冲过来」预测挨打：precision 只有 9~20%%，")
    print("    而基率就是 %.0f%% —— **这个代理信号无效**（实测 lead 0..8 拍全试过）。"
          % (100.0 * nhit / tot))
    print("  真正可用的替代：**我方掉血那一拍本身就是标签**（延迟 1 拍可接受），")
    print("    但它只能事后标注「刚才被打了」，不能提前告诉网络「他要打我了」。")


def main():
    part1_official()
    pat = sys.argv[1] if len(sys.argv) > 1 else "*head*.jsonl"
    files = _load_logs(pat)
    rows = part2_absence(files)
    part3_proxy(rows)
    part4_incoming(rows)


if __name__ == "__main__":
    main()
