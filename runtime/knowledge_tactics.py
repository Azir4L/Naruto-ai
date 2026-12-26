"""从对局行序列中提取博弈战术片段（胜方视角），供知识提取摘要使用。"""
import bisect, math
from collections import Counter

AID_NAME = {4: "普攻", 37: "二技能", 38: "一技能", 39: "奥义", 40: "秘卷",
            41: "通灵", 45: "三技能", 46: "替身", 47: "子技能"}
COMBAT = {4, 37, 38, 39, 40, 41, 45, 47}
COMBO = {4, 37, 38, 39, 45, 47}


def _t(r):
    try: return float(r.get("t") or 0.0)
    except Exception: return 0.0


def _aid(r, side):
    a = r.get("aid") or []
    if not isinstance(a, list) or len(a) <= side: return None
    try: return int(a[side])
    except Exception: return None


def _hpr(r):
    h = r.get("hpr")
    if isinstance(h, list) and len(h) >= 2:
        try: return [float(h[0]), float(h[1])]
        except Exception: pass
    hp = r.get("hp") or [0, 0]; hm = r.get("hmax") or [1, 1]
    try: return [float(hp[0]) / max(1.0, float(hm[0])), float(hp[1]) / max(1.0, float(hm[1]))]
    except Exception: return [0.0, 0.0]


def _cd(r, side, slot):
    src = r.get("cds") if side == 0 else r.get("cdo")
    v = (src or {}).get(slot) if isinstance(src, dict) else None
    if not isinstance(v, list) or not v: return 0.0, 0.0, 1
    try:
        left = float(v[0] or 0); total = float(v[1] or 0)
        ready = int(v[2]) if len(v) > 2 else (1 if left <= 0 else 0)
    except Exception:
        left, total, ready = 0.0, 0.0, 1
    return left, total, ready


def _cd_ready(r, side, slot):
    left, total, ready = _cd(r, side, slot)
    return bool(ready) or left <= 0.0


def _pos(r, side):
    ps = r.get("pos")
    if isinstance(ps, list) and len(ps) > side and isinstance(ps[side], list) and len(ps[side]) >= 2:
        try: return float(ps[side][0]), float(ps[side][1])
        except Exception: pass
    return None


def _times(seg):
    return [_t(r) for r in seg]


def _idx_at(times, t):
    i = bisect.bisect_left(times, t)
    if i >= len(times): i = len(times) - 1
    if i < 0: i = 0
    return i


def _dist_at(seg, times, t):
    try:
        v = seg[_idx_at(times, t)].get("dist")
        return float(v) if isinstance(v, (int, float)) else None
    except Exception: return None


def _dmg_events(seg, side):
    ev = []; prev = None
    for i, r in enumerate(seg):
        v = _hpr(r)[side]
        if prev is not None and v < prev - 0.002:
            ev.append({"i": i, "t": _t(r), "dmg": prev - v})
        prev = v
    return ev


def _dmg_sum(ev, t0, t1):
    return sum(e["dmg"] for e in ev if t0 <= e["t"] <= t1)


def _segments(seg, side):
    out = []; cur = None
    for i, r in enumerate(seg):
        a = _aid(r, side); t = _t(r)
        if a in COMBAT or a == 46:
            if cur and cur["aid"] == a:
                cur["t1"] = t; cur["i1"] = i
            else:
                if cur: out.append(cur)
                cur = {"aid": a, "t0": t, "t1": t, "i0": i, "i1": i}
        else:
            if cur: out.append(cur); cur = None
    if cur: out.append(cur)
    return out


def _sub_events(seg, side):
    evs = []; prev_ready = None; prev_a = None
    for r in seg:
        ready = _cd_ready(r, side, "sub"); a = _aid(r, side); t = _t(r)
        fired = False
        if prev_ready is True and not ready: fired = True
        if a == 46 and prev_a != 46: fired = True
        if fired and (not evs or t - evs[-1] > 0.4): evs.append(t)
        prev_ready = ready; prev_a = a
    return evs


def _max_disp(seg, times, t0, t1, side):
    i0 = _idx_at(times, t0); p0 = _pos(seg[i0], side)
    if not p0: return 0.0, 0.0, 0.0
    best = (0.0, 0.0, 0.0)
    i = i0
    while i < len(seg) and times[i] <= t1:
        p = _pos(seg[i], side)
        if p:
            dx = p[0] - p0[0]; dy = p[1] - p0[1]
            d = math.hypot(dx, dy)
            if d > best[0]: best = (d, dx, dy)
        i += 1
    return best


def _snapshot(seg, times, t, w):
    l = 1 - w
    r = seg[_idx_at(times, t)]
    hp = _hpr(r)
    orb = r.get("orb") or [0, 0]
    try: ow = int(orb[w])
    except Exception: ow = 0
    try: d = float(r.get("dist")) if isinstance(r.get("dist"), (int, float)) else 0.0
    except Exception: d = 0.0
    return {
        "hp_w": round(hp[w], 3), "hp_l": round(hp[l], 3), "lead": round(hp[w] - hp[l], 3),
        "sub_w": _cd_ready(r, w, "sub"), "sub_l": _cd_ready(r, l, "sub"),
        "skills_w": sum(1 for k in ("skill1", "skill2", "skill3") if _cd_ready(r, w, k)),
        "skills_l": sum(1 for k in ("skill1", "skill2", "skill3") if _cd_ready(r, l, k)),
        "scroll_w": _cd_ready(r, w, "scroll"), "summon_w": _cd_ready(r, w, "summon"),
        "orb_w": ow, "dist": d,
    }


def _sid_of(seg, meta, field, side):
    c = Counter()
    for r in seg:
        v = r.get(field)
        if isinstance(v, list) and len(v) > side:
            s = str(v[side] or "").strip()
            if s and s != "0": c[s] += 1
    if not c and isinstance(meta.get(field), list) and len(meta.get(field)) > side:
        s = str(meta[field][side] or "").strip()
        if s and s != "0": return s
    return c.most_common(1)[0][0] if c else ""


def analyze(seg, key, meta):
    rd, self_id, opp_id = key
    if not seg: return {"winner_id": self_id, "loser_id": opp_id, "openers": [], "opp_sub_events": [],
                        "winner_sub_events": [], "item_uses": [], "opp_summon_events": [],
                        "evades": [], "opp_attacks": 0, "opp_hits": 0,
                        "winner_scroll_sid": "", "winner_summon_sid": "", "winner_sub_uses": 0, "loser_sub_uses": 0, "has_damage": False}
    times = _times(seg)
    h = _hpr(seg[-1])
    w = 0 if h[0] >= h[1] else 1
    l = 1 - w
    wid = self_id if w == 0 else opp_id
    lid = opp_id if w == 0 else self_id
    segs_w = _segments(seg, w); segs_l = _segments(seg, l)
    combat_w = [s for s in segs_w if s["aid"] in COMBAT]
    combat_l = [s for s in segs_l if s["aid"] in COMBAT]
    dmg_l = _dmg_events(seg, l); dmg_w = _dmg_events(seg, w)
    sub_w = _sub_events(seg, w); sub_l = _sub_events(seg, l)

    def opp_attacking(t):
        return any(s["t0"] - 0.3 <= t <= s["t1"] + 0.3 for s in combat_l)

    def own_action_near(t, span=0.3):
        return any(s["t0"] - span <= t <= s["t1"] + span for s in combat_w)

    openers = []
    for k, s in enumerate(combat_w):
        t0 = s["t0"]
        hits = [e for e in dmg_l if t0 - 0.02 <= e["t"] <= t0 + 1.5]
        if not hits: continue
        if any(t0 - 0.9 <= e["t"] <= t0 - 0.02 for e in dmg_l): continue
        next_sub = None
        for ts in sub_l:
            if ts >= t0 - 0.05:
                next_sub = ts; break
        combo = []
        for s2 in combat_w[k:]:
            if s2 is not s and s2["t0"] - t0 > 6.0: break
            if combo and s2["t0"] > combo[-1]["t1"] + 1.2: break
            if next_sub is not None and s2["t0"] > next_sub + 0.05: break
            combo.append(s2)
        seq = []
        for x in combo:
            if not seq or seq[-1] != x["aid"]: seq.append(x["aid"])
        combo_end = combo[-1]["t1"] if combo else s["t1"]
        sub_during = next_sub is not None and next_sub <= combo_end + 0.4
        window_end = (next_sub + 0.4) if sub_during else (combo_end + 1.2)
        dealt = _dmg_sum(dmg_l, t0 - 0.02, window_end)
        if opp_attacking(t0):
            ctx = "对手出招中（拦截/顶招）"
        elif any(t0 - 2.0 <= ts <= t0 for ts in sub_l):
            ctx = "对手替身刚用完"
        else:
            ctx = "对手待机/走位"
        snap = _snapshot(seg, times, t0, w)
        dur = max(0.1, (min(combo_end, next_sub) if sub_during else combo_end) - t0)
        openers.append({
            "aid": s["aid"], "t": round(t0, 2), "context": ctx, "seq": seq,
            "dmg": round(dealt, 3), "dur": round(dur, 2), "opp_sub_ready": snap["sub_l"],
            "own_sub_ready": snap["sub_w"], "opp_sub_during": sub_during,
            "hp_lead": snap["lead"], "skills_w": snap["skills_w"], "orb_w": snap["orb_w"],
        })
    openers = openers[:120]

    opp_sub_events = []
    for ts in sub_l:
        follow = [s for s in combat_w if ts - 0.05 <= s["t0"] <= ts + 1.4]
        own_sub_soon = any(ts - 0.1 <= sw <= ts + 1.2 for sw in sub_w)
        disp, dx, dy = _max_disp(seg, times, ts, ts + 1.0, w)
        d0 = _dist_at(seg, times, ts); d1 = _dist_at(seg, times, ts + 1.0)
        dd = (d1 - d0) if (d0 is not None and d1 is not None) else 0.0
        dt = _dmg_sum(dmg_w, ts, ts + 1.6); dealt = _dmg_sum(dmg_l, ts, ts + 1.8)
        if own_sub_soon: cat = "立即替身反打"
        elif follow: cat = "继续进攻（%s）" % AID_NAME.get(follow[0]["aid"], "动作")
        elif disp >= 0.7 or dd >= 0.7: cat = "后撤/走位拉开"
        else: cat = "停手走位"
        snap = _snapshot(seg, times, ts, w)
        opp_sub_events.append({"t": round(ts, 2), "cat": cat, "disp": round(disp, 2),
                               "taken": round(dt, 3), "dealt": round(dealt, 3),
                               "own_sub_ready": snap["sub_w"], "hp_lead": snap["lead"]})
    opp_sub_events = opp_sub_events[:120]

    winner_sub_events = []
    for ts in sub_w:
        recent = _dmg_sum(dmg_w, ts - 1.2, ts)
        if recent > 0.008: cat = "受击后替身"
        elif opp_attacking(ts): cat = "对手出招时替身/规避"
        else: cat = "主动替身"
        follow = [s for s in combat_w if ts - 0.05 <= s["t0"] <= ts + 1.5]
        dealt = _dmg_sum(dmg_l, ts, ts + 1.8); taken = _dmg_sum(dmg_w, ts, ts + 1.8)
        winner_sub_events.append({"t": round(ts, 2), "cat": cat,
                                  "follow": AID_NAME.get(follow[0]["aid"], "") if follow else "",
                                  "dealt": round(dealt, 3), "taken": round(taken, 3),
                                  "opp_sub_ready": _cd_ready(seg[_idx_at(times, ts)], l, "sub")})
    winner_sub_events = winner_sub_events[:120]

    scroll_sid = _sid_of(seg, meta, "scroll_sid", w)
    summon_sid = _sid_of(seg, meta, "summon_sid", w)
    item_uses = []
    for s in combat_w:
        if s["aid"] not in (40, 41): continue
        t0 = s["t0"]
        snap = _snapshot(seg, times, t0, w)
        recent_taken = _dmg_sum(dmg_w, t0 - 1.2, t0)
        recent_sub = any(t0 - 2.0 <= ts <= t0 for ts in sub_l)
        opp_att = opp_attacking(t0)
        dealt = _dmg_sum(dmg_l, t0, t0 + 3.0); taken = _dmg_sum(dmg_w, t0, t0 + 3.0)
        sub_after = any(t0 - 0.05 <= ts <= t0 + 3.0 for ts in sub_l)
        disp, dx, dy = _max_disp(seg, times, t0, t0 + 1.2, w)
        if recent_taken > 0.008 or opp_att:
            role = "反手/解围/顶招"
        elif recent_sub and not snap["sub_l"]:
            role = "对手无替身时压制/起手"
        elif snap["dist"] <= 3.0:
            role = "近身起手/压场"
        else:
            role = "远距离铺垫/资源交换"
        outs = []
        if dealt > 0.008: outs.append("造成伤害")
        if sub_after: outs.append("逼出替身")
        if taken < 0.008: outs.append("自身未掉血")
        elif taken > 0.02: outs.append("自身吃到伤害")
        item_uses.append({"aid": s["aid"], "t": round(t0, 2), "role": role, "outs": outs,
                          "sid": (scroll_sid if s["aid"] == 40 else summon_sid),
                          "dealt": round(dealt, 3), "taken": round(taken, 3),
                          "opp_sub_ready": snap["sub_l"], "own_sub_ready": snap["sub_w"],
                          "hp_lead": snap["lead"], "dist": round(snap["dist"], 2),
                          "opp_attacking": opp_att})
    item_uses = item_uses[:120]

    opp_summon_events = []
    for s in combat_l:
        if s["aid"] != 41: continue
        ts = s["t0"]
        resp_sub = any(ts - 0.1 <= sw <= ts + 1.5 for sw in sub_w)
        resp_acts = [x for x in combat_w if ts <= x["t0"] <= ts + 1.8]
        disp, dx, dy = _max_disp(seg, times, ts, ts + 1.2, w)
        d0 = _dist_at(seg, times, ts); d1 = _dist_at(seg, times, ts + 1.2)
        dd = (d1 - d0) if (d0 is not None and d1 is not None) else 0.0
        dt = _dmg_sum(dmg_w, ts, ts + 2.2); dealt = _dmg_sum(dmg_l, ts, ts + 2.2)
        if resp_sub: cat = "替身规避/反打"
        elif disp >= 0.7 or dd >= 0.7: cat = "走位拉开"
        elif resp_acts: cat = "对攻/反打"
        else: cat = "硬吃/其他"
        opp_summon_events.append({"t": round(ts, 2), "cat": cat, "disp": round(disp, 2),
                                  "taken": round(dt, 3), "dealt": round(dealt, 3),
                                  "hp_lead": _snapshot(seg, times, ts, w)["lead"]})
    opp_summon_events = opp_summon_events[:120]

    opp_attacks = 0; opp_hits = 0; evades = []
    for ls in combat_l:
        t0 = ls["t0"]
        d0 = _dist_at(seg, times, t0)
        if d0 is None or d0 > 4.5: continue
        opp_attacks += 1
        dt = _dmg_sum(dmg_w, t0, t0 + 1.2)
        disp, dx, dy = _max_disp(seg, times, t0, t0 + 1.0, w)
        pw = _pos(seg[_idx_at(times, t0)], w); pl = _pos(seg[_idx_at(times, t0)], l)
        kind = "侧移/绕位"
        if pw and pl and disp > 0.05:
            rx = pw[0] - pl[0]; ry = pw[1] - pl[1]
            n = math.hypot(rx, ry) or 1.0
            dot = (dx * rx + dy * ry) / (disp * n)
            if dot > 0.5: kind = "后撤/拉开"
            elif dot < -0.5: kind = "贴近/前压"
        if dt > 0.01: opp_hits += 1
        if disp >= 0.6 and dt < 0.008:
            counter = any(t0 <= x["t0"] <= t0 + 1.0 for x in combat_w)
            evades.append({"t": round(t0, 2), "kind": kind, "disp": round(disp, 2),
                           "counter": counter, "dist": round(d0, 2)})
    evades = evades[:120]

    return {"winner_side": w, "winner_id": wid, "loser_id": lid,
            "winner_scroll_sid": scroll_sid, "winner_summon_sid": summon_sid,
            "openers": openers, "opp_sub_events": opp_sub_events,
            "winner_sub_events": winner_sub_events, "item_uses": item_uses,
            "opp_summon_events": opp_summon_events, "evades": evades,
            "opp_attacks": opp_attacks, "opp_hits": opp_hits, "has_damage": bool(dmg_l or dmg_w),
            "winner_sub_uses": len(sub_w), "loser_sub_uses": len(sub_l)}
