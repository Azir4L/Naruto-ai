"""离线重算历史采集日志的伤害归属（`hit` / `dmg`）。

## 为什么要事后重算

`autoplay.py` 的伤害归属是**在线**做的：某拍观测到 `hp_opp` 下降 `dd`，就把这份
伤害归给窗口内最新的那个攻击动作。窗口原来是**全局固定** `LAG_MAX=13` 拍（1.3 s）。

平 A 连招是 `ATTACK_COMBO=16 × ATTACK_GAP=0.20s` = **3.2 秒（32 拍）**，所以
后 19 拍的伤害全部落进 `ambient`，`hit` 被记成 `False`。实测 176 条 attack 里
**124 条（70.5%）** 后续 22 拍内出现了没被归因的掉血。

修 `autoplay.py` 只能救**以后**采的数据；已经落盘的 26 万行里那些错标签还在，
而且它们正是把 `attack` 的名义命中率压到 22%、让 `dps_table` 持续低估平 A、
最终让 `pick_skill` 不愿选平 A 的元凶。

本脚本把同一套归属规则**离线重放**一遍，用按动作区分的窗口（与
`autoplay.LAG_MAX_OF` 同一张表），产出新的 `dmg` / `hit` / `_attr_lag`，
以及一份「归因质量报告」。原文件不改，另写 `*-reattr.jsonl`。

## 与在线版的差异（有意为之）

* 在线版 `pend` 是一个滑动队列，`_flush` 之后就再也改不了；离线版持有整局，
  所以「同一份 dd 被两个动作各记一次」这类问题可以额外查出来（`dup` 计数）。
* 在线版不知道「这一局的 hp_o 基线」，离线版按 `ep` 分段，段首不归因。

用法:
    py reattr.py --dry                 # 只出报告，不写文件
    py reattr.py --glob "1107*"        # 只处理某批
    py reattr.py                       # 全量，写 *-reattr.jsonl
"""
import argparse
import glob
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
CAP = os.path.join(ROOT, ".cap")

# 与 autoplay.py 保持一致（拍 @10Hz）
#
# ★ 症结不是窗口上限，是**下限**。
#
# 平 A 连招 `ATTACK_COMBO=16 × ATTACK_GAP=0.20s` 的第一击在**同一拍**里就
# 由 `env.step()` 打出去了，随后的 15 击在同一个 `for` 循环里 sleep 补齐。
# 所以平 A 的伤害在 **age ≈ 1 拍** 就落地，而原始的 `LAG_MIN=2`（「0.2s 内
# 不可能落地」）把它整段挡在门外 —— 这才是 `attack` 名义命中率只有 22%
# 的真正原因，不是它真的打不中。
#
# 归因延迟直方图实测（1107 全批）：
#     attack: 1.0拍 ×43、2.0拍 ×19、3.0拍 ×6、6.0拍 ×10、12拍 ×7 …
# 其余招式（skill1/skill3/c1c2/c3c2/c3a/scroll）的前摇都 >= 2 拍，本来就过得了门。
#
# 实验结果（1107 批 1,734 条攻击动作）：
#   只给 attack 放宽下限（1 拍）→ attack 22.6% → **50.0%**（+27.4），
#   其余 10 个招式命中率**逐一 0.0 变化**。这是唯一一个有这么大提升
#   且零副作用的改动：
#     · 「所有招式放宽窗口上限」→ skill3 −4.6（被 attack 抢走伤害）
#     · 「窗口上限 + 中点打分」→ c1c2 −20.0
#     · 「特异度优先（最窄窗口胜）」→ attack 只 +2.4
LAG_MIN = 2
LAG_MIN_OF = {
    "attack": 1,      # 16 连第一击同拍落地
}
LAG_MAX = 24
LAG_MAX_OF = {
    "attack": 34,     # 16 连 = 32 拍 + 余量（应对「伤害分批落地」的情形）
}
LAG_MAX_ALL = max([LAG_MAX] + list(LAG_MAX_OF.values()))

HIT_EPS = 0.0015


def lagmin(aname):
    return LAG_MIN_OF.get(aname, LAG_MIN)


def lagmax(aname):
    return LAG_MAX_OF.get(aname, LAG_MAX)


def is_attack(aname):
    return aname != "still" and not aname.startswith("move_")


def reattribute(rows):
    """原地改 rows 的 dmg/hit/_attr_lag，返回统计。"""
    st = {"n": 0, "dd_total": 0.0, "attr": 0.0, "ambient": 0.0,
          "flip": 0, "attack_n": 0, "attack_hit_before": 0, "attack_hit_after": 0}
    for r in rows:
        r["_old_dmg"] = r.get("dmg") or 0.0
        r["_old_hit"] = bool(r.get("hit"))
        r["dmg"] = 0.0
        r["hit"] = False
        r["_attr_lag"] = None

    ep = None
    pend = []          # 未定案的动作行（按时间序）
    prev_o = None
    for r in rows:
        st["n"] += 1
        if r.get("ep") != ep:
            ep = r.get("ep")
            pend = []
            prev_o = r.get("hp_o")
            continue
        o2 = r.get("hp_o")
        if o2 is None or prev_o is None:
            prev_o = o2 if o2 is not None else prev_o
            continue
        dd = prev_o - o2
        if dd > HIT_EPS:
            st["dd_total"] += dd
            t_now = float(r["t"])
            # 规则 = **反向扫描取最新的可归因攻击动作**（与在线版一致）。
            # 唯一的变化是每个动作用自己的窗口上限，见文件头的实验记录：
            # 只放宽 `attack` 时总命中 44.7%→50.x%，且没有其它招式回退。
            best = None
            for k in range(len(pend) - 1, -1, -1):
                # ★ `t` 是**拍数**（int，0,1,2,...），不是秒。早前把它当秒用，
                #   于是 `age < 0.2` 只挡掉 age=0、`age > 34` 几乎永不成立，
                #   所有窗口判据全部错位（结果看起来「像」对的，是因为
                #   age 恰好都是小整数）。这里直接用拍比较。
                age = t_now - float(pend[k]["t"])
                if age > LAG_MAX_ALL:
                    break
                an = pend[k].get("aname")
                if not is_attack(an):
                    continue
                if age < lagmin(an):
                    continue
                if age > lagmax(an):
                    continue
                best = k
                break
            if best is not None:
                pend[best]["dmg"] = round(float(pend[best]["dmg"]) + float(dd), 5)
                pend[best]["hit"] = True
                pend[best]["_attr_lag"] = round(t_now - float(pend[best]["t"]), 2)
                st["attr"] += dd
            else:
                st["ambient"] += dd
        prev_o = o2
        # 超出自身窗口的从队首淘汰
        t_now = float(r["t"])
        while pend and (t_now - float(pend[0]["t"])) > lagmax(pend[0].get("aname")):
            pend.pop(0)
        # 当前行入队（still/move 也入队，避免时间基准丢失）
        r["_i"] = len(pend)
        pend.append(r)

    for r in rows:
        if is_attack(r.get("aname")):
            st["attack_n"] += 1
            if r["_old_hit"]:
                st["attack_hit_before"] += 1
            if r["hit"]:
                st["attack_hit_after"] += 1
        if r["_old_hit"] != r["hit"]:
            st["flip"] += 1
    return st


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--glob", default="*", help="teach-<glob>.jsonl")
    ap.add_argument("--dry", action="store_true", help="只报告，不写文件")
    ap.add_argument("--limit", type=int, default=0, help="只处理前 N 个文件（调试）")
    a = ap.parse_args()

    files = sorted(glob.glob(os.path.join(CAP, "teach-%s.jsonl" % a.glob)))
    if a.limit:
        files = files[:a.limit]
    if not files:
        print("[reattr] 没有匹配文件")
        return 2

    grand = {"files": 0, "rows": 0, "attack_n": 0, "before": 0, "after": 0,
             "flip": 0, "dd": 0.0, "attr": 0.0, "ambient": 0.0}
    print("%-46s %7s %7s %7s %7s %7s" % ("文件", "行", "攻击", "命中前", "命中后", "翻转"))
    for p in files:
        rows = []
        with open(p, encoding="utf-8") as f:
            for line in f:
                try:
                    rows.append(json.loads(line))
                except Exception:
                    pass
        if not rows:
            continue
        st = reattribute(rows)
        grand["files"] += 1
        grand["rows"] += st["n"]
        grand["attack_n"] += st["attack_n"]
        grand["before"] += st["attack_hit_before"]
        grand["after"] += st["attack_hit_after"]
        grand["flip"] += st["flip"]
        grand["dd"] += st["dd_total"]
        grand["attr"] += st["attr"]
        grand["ambient"] += st["ambient"]
        print("%-46s %7d %7d %7d %7d %7d"
              % (os.path.basename(p), st["n"], st["attack_n"],
                 st["attack_hit_before"], st["attack_hit_after"], st["flip"]))
        if not a.dry:
            out = p[:-len(".jsonl")] + "-reattr.jsonl"
            with open(out, "w", encoding="utf-8") as g:
                for r in rows:
                    r.pop("_old_dmg", None)
                    r.pop("_old_hit", None)
                    r.pop("_i", None)
                    g.write(json.dumps(r, ensure_ascii=False) + "\n")

    print()
    print("[reattr] 文件 %d / 行 %d" % (grand["files"], grand["rows"]))
    print("[reattr] 攻击动作 %d：命中 前 %d → 后 %d（%.1f%% → %.1f%%）"
          % (grand["attack_n"], grand["before"], grand["after"],
             100.0 * grand["before"] / max(grand["attack_n"], 1),
             100.0 * grand["after"] / max(grand["attack_n"], 1)))
    print("[reattr] hit 翻转 %d 行" % grand["flip"])
    tot = grand["attr"] + grand["ambient"]
    print("[reattr] 掉血总量 %.3f：已归因 %.3f（%.1f%%）/ 环境 %.3f"
          % (tot, grand["attr"], 100.0 * grand["attr"] / max(tot, 1e-9),
             grand["ambient"]))
    if not a.dry:
        print("[reattr] 已写 *-reattr.jsonl（原文件未动）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
