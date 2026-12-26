# -*- coding: utf-8 -*-
"""在线 A/B 的固定口径 —— 把 §27/§34/§36/§38/§39 五次踩坑固化成代码。

## 为什么要有这个文件

从第二十七章到第三十九章，「79 维 vs 70 维」这个对比被推翻/改写五次，每一次
都是**指标里藏了混淆变量**：

| 章 | 踩的坑 | 固化在这里的规则 |
|---|---|---|
| §27 | 「均值无差」掩盖「方差更大」 | P5 方差栏 |
| §34 | `Δ` 的符号被读反，所有断言都过 | P7 打 arm→ckpt→in_dim + P8 带符号约定 |
| §36 | 出招率方向不明，却当质量指标 | P3 拆 attack/skill + P4 打死率 |
| §38 | `cast` 的分母是局长（79 维活得更久 → cast 更低） | P2 三条口径 + P9 分层 |
| §39 | `x or 1.0` 把「打死木桩」变成「零伤害」 | P10 判死用 `is None` |

## 用法

```python
import ab_protocol as AB
res = AB.analyze(("teach-*-alt*.jsonl",), min_rows=100)
AB.report(res)
```

**不要重写这份逻辑**。历史上有四个脚本各自实现了一遍配对（`h32n_final_ab`、
`h24_load`、`h24_robust`、`h31_metric_sd`），其中两个的实现有 bug：
一个把 se 当常数算样本量（§39.3），一个跨场景混池（§39.4）。

## 口径清单

- **P1** 配对必须同会话：两臂共用 `--bc-ckpt-alt` 的 ABAB 交替，逐文件按 `ep`
  排序取相邻 `A → B`。跨文件配对 = 跨会话配对，`cov(A,B)` 消失。
- **P2** 三条口径同时报：`配对均值`（主报）/ `单元内截断`（无偏对照）/
  `局长分层`（控制分母）。
- **P3** `cast` 必须拆 `attack` 行与 `skill` 行 —— 一个数会把「补键」与「多决策」
  混在一起。
- **P4** 报打死率（`hp_o 末 <= 1e-9`）—— 目前方差最小的在线判据（`+0.194`, `2σ 0.175`）。
- **P5** 报方差栏：`sd` / `2σ` 与均值并列，不单报均值。
- **P6** 报选择偏差：两臂局长中位差、按 `min_rows` 筛后的保留率差（>10 pt 降级）。
- **P7** 打印 `arm → ckpt → in_dim` 三维（从日志里的 `bc_ckpt`/`bc_arm` 抓）。
- **P8** `delta_expr` 必须含「谁的减谁」，且打印时带上。
- **P9** 剔坐标冻结废局（局内 `loc.self[0]` 唯一值 `< 3`）与短局（`< min_rows`）。
- **P10** 判「打死」用 `hp_o is None` 分开判，**绝不写 `x or default`**。
"""
import glob
import io
import json
import math
import os
import re
import statistics as st

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
CAP = os.path.join(ROOT, ".cap")

MOVE = set(range(0, 9))
REACH_ATTACK = 3.00          # 与 runtime/autoplay.py 的 REACH_CAP["attack"] 一致


# ---------------------------------------------------------------- 加载

def episodes(patterns, min_rows=100, drop_frozen=True):
    """读 .cap 下匹配 patterns 的所有日志，切成「局」。

    返回 [{file, ep, arm, ckpt, rows, uniq, n}]
      arm   从行里的 `bc_arm` 读（P1：它是 --bc-ckpt-alt 写的，不靠文件名猜）
      ckpt  从 `bc_ckpt` 读；老日志没有就 None
      uniq  局内 loc.self[0] 的不同取值数；< 3 = 坐标冻结（P9）
    """
    pats = (patterns,) if isinstance(patterns, str) else tuple(patterns)
    files = []
    for p in pats:
        files.extend(glob.glob(os.path.join(CAP, p)))
    out = []
    for fp in sorted(set(files)):
        by_ep = {}
        for ln in io.open(fp, "r", encoding="utf-8"):
            ln = ln.strip()
            if not ln:
                continue
            try:
                r = json.loads(ln)
            except Exception:
                continue
            by_ep.setdefault(int(r.get("ep", 0)), []).append(r)
        for ep in sorted(by_ep):
            rows = by_ep[ep]
            if len(rows) < min_rows:
                continue
            xs = []
            for r in rows:
                loc = r.get("loc")
                if isinstance(loc, dict) and loc.get("self"):
                    xs.append(loc["self"][0])
            uniq = len(set(xs))
            if drop_frozen and uniq < 3:
                continue
            arm = rows[0].get("bc_arm")
            ck = rows[0].get("bc_ckpt")
            out.append({"file": os.path.basename(fp), "ep": ep,
                        "arm": arm, "ckpt": ck, "rows": rows,
                        "uniq": uniq, "n": len(rows)})
    return out


def pairs_of(eps, drop_incomplete=True):
    """P1：逐文件按 ep 排序取相邻 A→B。跨文件不配对。"""
    out = []
    by_file = {}
    for e in eps:
        if e["arm"] not in ("A", "B"):
            continue
        by_file.setdefault(e["file"], []).append(e)
    for fn in sorted(by_file):
        g = sorted(by_file[fn], key=lambda x: x["ep"])
        i = 0
        while i + 1 < len(g):
            if g[i]["arm"] == "A" and g[i + 1]["arm"] == "B":
                out.append((g[i], g[i + 1]))
                i += 2
            else:
                i += 1
    return out


_ARM_RE = re.compile(
    r"\[bc\]\s+\S*已启用\s+ep=(\d+)\s+arm=(\w+)\s+ckpt=(\S+?)\s+in_dim=(\d+)")


def _read_any(fp):
    """读日志：`pwsh ... 2>&1 | Tee-Object` 写出来的 .log 是 **UTF-16LE**
    （每字符夹 \\x00），不是 UTF-8。第一次写这函数就是因为用 utf-8 读出来
    全是 `\\x00` 夹字，正则一条都匹配不上、`arm_map` 空着却不报错。
    """
    raw = io.open(fp, "rb").read()
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16", "replace")
    if len(raw) > 4 and raw[1:2] == b"\x00" and raw[3:4] == b"\x00":
        return raw.decode("utf-16-le", "replace")
    return raw.decode("utf-8", "replace")


def arm_map_from_logs(files=None):
    """P7 的正解：`bc_ckpt`/`in_dim` **只写在 `.cap/*.log` 的启动行**，
    从来不在 `.jsonl` 里（行键只有 `bc_arm`、`bc_act`、`bc_p`、`bc_top`）。

    这是 §34.4 那道防线的缺口：当时靠人肉翻日志才发现「arm A 是 70 维」，
    而 `Δ` 的符号正是从这三维推出来的。现在把它做成函数。

    返回 {(tag, ep): {"arm","ckpt","in_dim"}}，tag 从 .log 文件名反解
    （`altA.log` -> `altA`）。
    """
    out = {}
    if files is None:
        files = sorted(glob.glob(os.path.join(CAP, "*.log")))
    for fp in files:
        tag = os.path.basename(fp)[:-4]
        try:
            txt = _read_any(fp)
        except Exception:
            continue
        for m in _ARM_RE.finditer(txt):
            out[(tag, int(m.group(1)))] = {
                "arm": m.group(2), "ckpt": m.group(3),
                "in_dim": int(m.group(4))}
    return out


_TAG_RE = re.compile(r"^teach-\d{4}-\d{6}-(.+?)\.jsonl$")


def tag_of(fname):
    """`teach-1114-154300-altA.jsonl` -> `altA`（与 .cap/altA.log 同名）。"""
    m = _TAG_RE.match(os.path.basename(fname))
    return m.group(1) if m else os.path.basename(fname)


def attach_ckpt(eps, arm_map=None):
    """把 arm_map 里的 ckpt/in_dim 贴到每一局上（就地修改并返回 eps）。"""
    if arm_map is None:
        arm_map = arm_map_from_logs()
    for e in eps:
        k = (tag_of(e["file"]), e["ep"])
        if k in arm_map:
            e["ckpt"] = arm_map[k]["ckpt"]
            e["in_dim"] = arm_map[k]["in_dim"]
            # 顺便校验 bc_arm 与日志里的 arm 一致（P7 的自检）
            la = arm_map[k]["arm"]
            e["arm_mismatch"] = bool(e["arm"] and la and e["arm"] != la)
    return eps


# ---------------------------------------------------------------- 逐局指标

def cast(rows):
    return 100.0 * sum(1 for r in rows if int(r.get("action", 8)) not in MOVE) \
        / max(1, len(rows))


def parts(rows):
    """P3：cast 拆成三段。

    atk  平 A 行占比（%）
    skl  技能行占比（%）
    sup  每 100 拍补键次数（只数 attack 行的 cn-1；非 attack 行不记 cn）
    """
    n = max(1, len(rows))
    atk = skl = 0
    sup = 0
    for r in rows:
        a = int(r.get("action", 8))
        if a in MOVE:
            continue
        if a == 9:
            atk += 1
        else:
            skl += 1
        if a == 9:
            try:
                cn = int(r.get("cn") or 0)
            except Exception:
                cn = 0
            if cn > 1:
                sup += cn - 1
    return {"atk": 100.0 * atk / n, "skl": 100.0 * skl / n,
            "sup": 100.0 * sup / n}


def hp_end(rows):
    """P10：末拍 hp_o。**不要写 `x or 1.0`** —— 0.0 是「打死」。"""
    v = rows[-1].get("hp_o")
    return 1.0 if v is None else float(v)


def killed(rows):
    return hp_end(rows) <= 1e-9


def dmg_dealt(rows):
    return sum(float(r.get("dmg") or 0.0) for r in rows)


# ---------------------------------------------------------------- 统计

def stat(d):
    d = np.asarray(d, float)
    n = len(d)
    if n < 2:
        return float(d.mean()) if n else 0.0, 0.0, 0.0, n
    se = float(d.std(ddof=1) / np.sqrt(n))
    return float(d.mean()), se, 2.0 * se, n


def delta_expr(a_name, b_name):
    """P8：所有 Δ 只从这一个函数生成，符号约定写死在里面。"""
    return u"Δ = %s − %s（正 = %s 更高）" % (a_name, b_name, a_name)


# ---------------------------------------------------------------- 主分析

def analyze(patterns, min_rows=100, a_name=u"A", b_name=u"B",
            two_side_ok=True):
    """返回一个 dict，包含 P2~P9 的全部口径。"""
    eps = episodes(patterns, min_rows=min_rows)
    attach_ckpt(eps)                      # P7：把 ckpt/in_dim 从 .log 贴上来
    pr = pairs_of(eps)
    res = {"files": sorted({e["file"] for e in eps}),
           "n_eps": len(eps), "n_pairs": len(pr),
           "delta_expr": delta_expr(a_name, b_name),
           "arms": {}, "checks": []}

    # P7 arm -> ckpt -> in_dim
    # ★ 老日志（`--bc-ckpt-alt` 之前）没有 `bc_ckpt` 列 → attach_ckpt 从
    #   `.cap/<tag>.log` 的启动行补上（那是唯一写 in_dim 的地方）。
    m = {}
    mm = 0
    for e in eps:
        k = (e["arm"], e.get("ckpt"), e.get("in_dim"))
        m[k] = m.get(k, 0) + 1
        if e.get("arm_mismatch"):
            mm += 1
    res["arm_map"] = [{"arm": k[0], "ckpt": k[1], "in_dim": k[2], "n_eps": v}
                      for k, v in sorted(m.items(), key=lambda x: str(x[0]))]
    res["arm_mismatch"] = mm

    for arm in ("A", "B"):
        g = [e for e in eps if e["arm"] == arm]
        if not g:
            continue
        res["arms"][arm] = {
            "n": len(g),
            "len_med": float(st.median([e["n"] for e in g])),
            "len_mean": float(np.mean([e["n"] for e in g])),
            "cast": float(np.mean([cast(e["rows"]) for e in g])),
            "kill_pct": 100.0 * sum(1 for e in g if killed(e["rows"])) / len(g),
            "ceiling_pct": 100.0 * sum(1 for e in g if e["n"] >= 300) / len(g),
        }

    if not pr:
        res["checks"].append((u"P1", False, u"没有可配对的有效局"))
        return res

    # ---- 主报：配对均值
    d_cast = [cast(a["rows"]) - cast(b["rows"]) for a, b in pr]
    m0, se0, t0, n0 = stat(d_cast)
    res["paired"] = {"cast": {"delta": m0, "se": se0, "2sigma": t0, "n": n0}}

    # P3 拆三段（同样配对）
    for key in ("atk", "skl", "sup"):
        d = [parts(a["rows"])[key] - parts(b["rows"])[key] for a, b in pr]
        mm, ss, tt, nn = stat(d)
        res["paired"][key] = {"delta": mm, "se": ss, "2sigma": tt, "n": nn}

    # P4 打死率
    d_k = [(1.0 if killed(a["rows"]) else 0.0)
           - (1.0 if killed(b["rows"]) else 0.0) for a, b in pr]
    mk, sek, tk, nk = stat(d_k)
    res["paired"]["kill"] = {"delta": mk, "se": sek, "2sigma": tk, "n": nk}

    # P4' 天花板率（活满整局）—— 打死率恒 0 的场景（对手会还手、木桩打不死）
    # 里它才是可用的生存指标。A − B 为正 = A 活得更久。
    d_c = [(1.0 if a["n"] >= 300 else 0.0) - (1.0 if b["n"] >= 300 else 0.0)
           for a, b in pr]
    mc, sec, tc, nc = stat(d_c)
    res["paired"]["ceiling"] = {"delta": mc, "se": sec, "2sigma": tc, "n": nc}

    # P4'' 局长（拍数）配对差 —— 连续型生存指标。
    # ★ 中位数在有上限的场景会双双撞顶（受击场 A/B 中位都 300），必须报均值配对。
    d_L = [float(a["n"]) - float(b["n"]) for a, b in pr]
    mL, seL, tL, nL = stat(d_L)
    res["paired"]["len"] = {"delta": mL, "se": seL, "2sigma": tL, "n": nL}
    res["paired"]["len_mean_A"] = float(np.mean([a["n"] for a, _ in pr]))
    res["paired"]["len_mean_B"] = float(np.mean([b["n"] for _, b in pr]))

    # P4'' 同击杀状态内的局长配对（把「击杀速度」这个混淆摘掉）。
    d_ls = [float(a["n"]) - float(b["n"]) for a, b in pr
            if killed(a["rows"]) == killed(b["rows"])]
    if d_ls:
        mls, sels, tls, nls = stat(d_ls)
    else:
        mls, sels, tls, nls = 0.0, 0.0, 0.0, 0
    res["paired"]["len_samekill"] = {
        "delta": mls, "se": sels, "2sigma": tls, "n": nls}

    # P4''' 二元配对用 McNemar：只看不一致对（b01 = A 0/B 1，b10 = A 1/B 0）。
    # 配对 t 把一致对也算进方差，n 小的时候几乎没有功效；McNemar 精确检验只看
    # 不一致对。`p = 2 * sum_{k<=min(b01,b10)} C(n,k) * 0.5^n`（双侧精确）。
    def _mcnemar(da):
        b01 = sum(1 for x, y in da if x == 0.0 and y == 1.0)
        b10 = sum(1 for x, y in da if x == 1.0 and y == 0.0)
        nn = b01 + b10
        if nn == 0:
            return {"b01": 0, "b10": 0, "n_disc": 0, "p": 1.0}
        k = min(b01, b10)
        p = 2.0 * sum(math.comb(nn, i) for i in range(k + 1)) / (2.0 ** nn)
        return {"b01": b01, "b10": b10, "n_disc": nn, "p": min(1.0, p)}

    ka = [(1.0 if killed(a["rows"]) else 0.0, 1.0 if killed(b["rows"]) else 0.0)
          for a, b in pr]
    ca = [(1.0 if a["n"] >= 300 else 0.0, 1.0 if b["n"] >= 300 else 0.0)
          for a, b in pr]
    res["mcnemar"] = {"kill": _mcnemar(ka), "ceiling": _mcnemar(ca)}

    # P2 口径②：单元内截断
    d_tr = []
    for a, b in pr:
        k = min(a["n"], b["n"])
        d_tr.append(cast(a["rows"][:k]) - cast(b["rows"][:k]))
    mt, set_, tt, nt = stat(d_tr)
    res["truncated"] = {"cast": {"delta": mt, "se": set_, "2sigma": tt, "n": nt}}

    # P2 口径③ + P9：局长分层（拍加权）
    bands = [(0, 150), (150, 250), (250, 10 ** 9)]
    strat = []
    for lo, hi in bands:
        na = nb = ca = cb = 0
        for a, b in pr:
            if lo <= a["n"] < hi:
                na += a["n"]
                ca += sum(1 for r in a["rows"] if int(r.get("action", 8)) not in MOVE)
            if lo <= b["n"] < hi:
                nb += b["n"]
                cb += sum(1 for r in b["rows"] if int(r.get("action", 8)) not in MOVE)
        if na and nb:
            strat.append({"band": u"%d-%d" % (lo, min(hi, 301)),
                          "nA": na, "nB": nb,
                          "castA": 100.0 * ca / na, "castB": 100.0 * cb / nb,
                          "delta": 100.0 * ca / na - 100.0 * cb / nb})
    if strat:
        wa = sum(s["nA"] for s in strat)
        wb = sum(s["nB"] for s in strat)
        res["stratified"] = {
            "bands": strat,
            "castA": sum(s["castA"] * s["nA"] for s in strat) / wa,
            "castB": sum(s["castB"] * s["nB"] for s in strat) / wb,
        }
        res["stratified"]["delta"] = \
            res["stratified"]["castA"] - res["stratified"]["castB"]

    # P5 方差栏（配对 Δ 的 sd）
    dd = np.asarray(d_cast, float)
    res["variance"] = {"sd_delta": float(dd.std(ddof=1)) if n0 > 1 else 0.0,
                       "var_delta": float(dd.var(ddof=1)) if n0 > 1 else 0.0,
                       "pos_pairs": int((dd > 0).sum()),
                       "neg_pairs": int((dd < 0).sum())}

    # P6 选择偏差
    la = {a["ep"]: a["n"] for a, _ in pr}
    lb = {b["ep"]: b["n"] for _, b in pr}
    res["selection"] = {
        "len_med_A": float(st.median(list(la.values()))),
        "len_med_B": float(st.median(list(lb.values()))),
    }
    res["selection"]["len_med_diff"] = \
        res["selection"]["len_med_A"] - res["selection"]["len_med_B"]

    # 判据
    c = res["checks"]
    c.append((u"P1 有配对", len(pr) >= 8, u"%d 对" % len(pr)))
    c.append((u"P2 三口径在", ("truncated" in res) and ("stratified" in res), u""))
    c.append((u"D1 配对 cast 显著", abs(m0) > t0,
              u"|%.3f| vs %.3f" % (m0, t0)))
    c.append((u"D2 截断与全量同号", (m0 * mt) >= 0,
              u"%.3f / %.3f" % (m0, mt)))
    if "stratified" in res:
        c.append((u"D3 分层与全量同号", (m0 * res["stratified"]["delta"]) >= 0,
                  u"%.3f / %.3f" % (m0, res["stratified"]["delta"])))
    # D4 场景自适应：两臂打死率都是 0（对手会还手的受击场、或木桩打不死）
    # 时「打死率」没有分辨力，应判 N/A 而不是 FAIL —— 这时改看天花板率。
    kA = res["arms"].get("A", {}).get("kill_pct", 0.0)
    kB = res["arms"].get("B", {}).get("kill_pct", 0.0)
    if kA == 0.0 and kB == 0.0:
        c.append((u"D4 打死率（N/A 两臂均 0）", True,
                  u"改看天花板率 Δ %+.3f vs 2σ %.3f" % (mc, tc)))
        c.append((u"D4' 天花板率显著", abs(mc) > tc and tc > 0,
                  u"|%.3f| vs %.3f" % (mc, tc)))
    else:
        c.append((u"D4 打死率显著", abs(mk) > tk,
                  u"|%.3f| vs %.3f" % (mk, tk)))
    c.append((u"D5 无选择偏差风险", abs(res["selection"]["len_med_diff"]) < 20,
              u"中位差 %.0f" % res["selection"]["len_med_diff"]))
    # D6 生存类指标的配对拍数差（连续、不受上限影响）。
    # ★ 2026-11-14 记：木桩场 `Δ −21.9 拍 (2σ 20.2)` 与受击场 `Δ −14.8 拍 (2σ 37.6)`
    #   同号，说明 79 维**两个场景都活得更久**——此前 §37 把它解释成
    #   「受击场才占优」是错的，见 docs §40。
    # ⚠ 但木桩场的局长与击杀状态强混：「打死局中位 232 拍 / 未死局 300 拍」，
    #   于是 D6 和 D4（打死率）量的是同一件事。D7 只在「两臂击杀状态相同」的对
    #   里比局长，才是干净的那个量。
    c.append((u"D6 局长配对（生存）", abs(mL) > tL and tL > 0,
              u"|%+.1f| 拍 vs 2σ %.1f（正 = A 活得更久）" % (mL, tL)))
    lv = res["paired"]["len_samekill"]
    c.append((u"D7 同击杀状态内局长", abs(lv["delta"]) > lv["2sigma"] and lv["2sigma"] > 0,
              u"|%+.1f| 拍 vs 2σ %.1f  n %d" % (lv["delta"], lv["2sigma"], lv["n"])))
    return res


# ---------------------------------------------------------------- 报告

def report(res):
    print(u"\n=== 在线 A/B（ab_protocol）===")
    print(u"  文件 %d：%s" % (len(res["files"]), u", ".join(res["files"])))
    print(u"  有效局 %d / 配对 %d" % (res["n_eps"], res["n_pairs"]))
    print(u"  ★ %s" % res["delta_expr"])

    print(u"\n  [P7] arm -> ckpt -> in_dim")
    for r in res["arm_map"]:
        print(u"    arm %s -> %-22s in_dim %-4s (%d 局)" % (
            r["arm"], r["ckpt"], r["in_dim"], r["n_eps"]))
    if res.get("arm_mismatch"):
        print(u"    ⚠ bc_arm 与 .log 的 arm 不一致 %d 局" % res["arm_mismatch"])
    else:
        print(u"    ✓ bc_arm 与 .log 的 arm 逐局一致")

    print(u"\n  [逐臂]")
    for arm in ("A", "B"):
        if arm not in res["arms"]:
            continue
        d = res["arms"][arm]
        print(u"    %s  n=%3d  局长中位 %5.0f  cast %6.2f%%  打死 %5.1f%%  "
              u"撞 300 上限 %5.1f%%" % (
                  arm, d["n"], d["len_med"], d["cast"],
                  d["kill_pct"], d["ceiling_pct"]))

    if "paired" in res:
        print(u"\n  [P2-① 全量配对（主报）]")
        for key, tag in (("cast", u"cast 整体"), ("atk", u"attack 行"),
                         ("skl", u"技能行"), ("sup", u"多按/100拍"),
                         ("kill", u"打死率"), ("ceiling", u"天花板率")):
            v = res["paired"].get(key)
            if not v:
                continue
            star = u" ★" if abs(v["delta"]) > v["2sigma"] and v["2sigma"] > 0 else u""
            print(u"    %-12s Δ %+8.3f  se %6.3f  2σ %6.3f  n %d%s" % (
                tag, v["delta"], v["se"], v["2sigma"], v["n"], star))

        if "truncated" in res:
            v = res["truncated"]["cast"]
            print(u"  [P2-② 单元内截断]  Δ %+8.3f  2σ %6.3f" % (
                v["delta"], v["2sigma"]))
        if "stratified" in res:
            s = res["stratified"]
            print(u"  [P2-③ 局长分层]  A %.2f%%  B %.2f%%  Δ %+8.3f" % (
                s["castA"], s["castB"], s["delta"]))
            for b in s["bands"]:
                print(u"      %-10s nA %5d  nB %5d  Δ %+7.2f" % (
                    b["band"], b["nA"], b["nB"], b["delta"]))
        v = res["variance"]
        print(u"  [P5 方差栏]  sd(Δ) %.3f  var(Δ) %.2f  正对 %d / 负对 %d" % (
            v["sd_delta"], v["var_delta"], v["pos_pairs"], v["neg_pairs"]))
        s = res["selection"]
        print(u"  [P6 选择偏差] 局长中位 A %.0f / B %.0f  差 %+.0f" % (
            s["len_med_A"], s["len_med_B"], s["len_med_diff"]))
        # P4''/P4''' 生存类指标：中位数会撞上限，必须报均值配对 + McNemar
        lv = res["paired"]["len"]
        print(u"  [P4'' 局长配对] Δ %+.1f 拍  se %.1f  2σ %.1f  (均值 A %.1f / B %.1f)  n %d" % (
            lv["delta"], lv["se"], lv["2sigma"],
            res["paired"]["len_mean_A"], res["paired"]["len_mean_B"], lv["n"]))
        lv = res["paired"]["len_samekill"]
        print(u"  [P4''' 同击杀状态内局长] Δ %+.1f 拍  2σ %.1f  n %d（剔掉击杀速度混淆）" % (
            lv["delta"], lv["2sigma"], lv["n"]))
        for key, tag in (("kill", u"打死"), ("ceiling", u"天花板")):
            m = res["mcnemar"][key]
            if m["n_disc"] == 0:
                print(u"  [McNemar %s] 无不一致对（两臂恒同）" % tag)
            else:
                print(u"  [McNemar %s] A0/B1 %d  A1/B0 %d  不一致 %d  p %.4f%s" % (
                    tag, m["b01"], m["b10"], m["n_disc"], m["p"],
                    u" ★" if m["p"] < 0.05 else u""))

    print(u"\n  [判据]")
    for name, ok, note in res["checks"]:
        print(u"    [%s] %-18s %s" % (u"PASS" if ok else u"FAIL", name, note))


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("patterns", nargs="+")
    ap.add_argument("--min-rows", type=int, default=100)
    ap.add_argument("--a-name", default=u"A")
    ap.add_argument("--b-name", default=u"B")
    ap.add_argument("--json", default=u"")
    a = ap.parse_args()
    res = analyze(a.patterns, min_rows=a.min_rows,
                  a_name=a.a_name, b_name=a.b_name)
    report(res)
    if a.json:
        # ★ `.cap/ab_stump.json` 这种相对路径不能再 join 一次 CAP（原来 join 后
        #   变成 `.cap\.cap/ab_stump.json` → FileNotFoundError）。相对路径按 cwd 解析。
        p = a.json if os.path.isabs(a.json) else os.path.join(
            os.getcwd(), a.json)
        d = os.path.dirname(p)
        if d and not os.path.isdir(d):
            os.makedirs(d)
        io.open(p, "w", encoding="utf-8", newline="\n").write(
            json.dumps(res, ensure_ascii=False, indent=1))
        print(u"\n[ab] -> %s" % p)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
