"""从训练对局（.cap/live/live-*.jsonl）自动统计并提取待审批知识。"""
import glob, json, os, statistics, threading, time, urllib.request
from collections import Counter
import knowledge_store as KS
import knowledge_tactics as KT

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIVE_DIR = os.path.join(ROOT, ".cap", "live")
STATE_FILE = os.path.join(KS.KB_DIR, "extract_state.json")
MODEL = KS.MODEL
_LOCK = threading.RLock()
_STATUS = {"running": False, "trigger": "", "phase": "idle", "message": "等待训练或手动提取",
           "current": "", "processed_sessions": 0, "groups_total": 0, "groups_done": 0,
           "added": 0, "duplicates": 0, "started_at": "", "finished_at": "", "last": {}}

AID_CN = {0: "待机", 4: "普攻", 6: "受击", 37: "二技能", 38: "一技能", 39: "奥义",
           40: "秘卷", 41: "通灵", 45: "三技能", 46: "替身", 47: "子技能"}
COMBO_AIDS = {4, 37, 38, 39, 45, 47}

_SCROLL_MAP = None
_SUMMON_MAP = None
_NINJA_NAMES = None

def _strip_quotes(s):
    return str(s or "").strip().strip("'\"").strip()

def _load_maps():
    global _SCROLL_MAP, _SUMMON_MAP, _NINJA_NAMES
    if _SCROLL_MAP is None:
        _SCROLL_MAP = {}
        try:
            for x in json.load(open(os.path.join(ROOT, "models", "scroll_official.json"), encoding="utf-8")):
                sid = str(x.get("skill_id") or "")
                if len(sid) >= 5: _SCROLL_MAP[sid[:5]] = _strip_quotes(x.get("name"))
        except Exception: pass
    if _SUMMON_MAP is None:
        _SUMMON_MAP = {}
        try:
            for x in json.load(open(os.path.join(ROOT, "models", "summon_buffs.json"), encoding="utf-8")):
                sid = str(x.get("skill_id") or ""); nid = str(x.get("id") or ""); nm = _strip_quotes(x.get("name"))
                if len(sid) >= 5: _SUMMON_MAP[sid[:5]] = nm
                if nid: _SUMMON_MAP.setdefault(nid, nm)
        except Exception: pass
    if _NINJA_NAMES is None:
        _NINJA_NAMES = KS.ninja_names()
    return _SCROLL_MAP, _SUMMON_MAP, _NINJA_NAMES

def _norm_id(v):
    s = str(v or "").strip()
    b = KS._base_resid(s)
    return b or s

def _ninja_name(nid):
    _, _, nm = _load_maps()
    nid = str(nid or "")
    if not nid: return "未知忍者"
    if nid in nm: return _strip_quotes(nm[nid])
    b = _norm_id(nid)
    for k, v in nm.items():
        if _norm_id(k) == b: return _strip_quotes(v)
    return nid

def _scroll_name(sid):
    sm, _, _ = _load_maps()
    s = str(sid or "")
    if not s or s == "0": return ""
    if len(s) >= 5 and s[:5] in sm: return sm[s[:5]]
    return "秘卷(%s)" % s[:5]

def _summon_name(sid):
    _, mm, _ = _load_maps()
    s = str(sid or "")
    if not s or s == "0": return ""
    if s in mm: return mm[s]
    if len(s) >= 5 and s[:5] in mm: return mm[s[:5]]
    return "通灵(%s)" % s[:5]

def _aid_cn(a):
    try: a = int(a)
    except Exception: return "动作%s" % str(a)
    return AID_CN.get(a, "动作%d" % a)

def _load_state():
    try:
        o = json.load(open(STATE_FILE, encoding="utf-8"))
        if isinstance(o, dict): return o
    except Exception: pass
    return {"processed_groups": [], "last": {}}

def _save_state(st):
    try: KS._atomic_write(STATE_FILE, st)
    except Exception: pass

def status():
    with _LOCK:
        d = dict(_STATUS)
    if not d.get("running"):
        try:
            st = _load_state(); d["last"] = st.get("last") or {}
        except Exception: pass
    return d

def _parse_session(fn):
    try:
        lines = open(fn, encoding="utf-8").read().splitlines()
    except Exception:
        return {}, []
    meta = {}; rows = []
    for i, ln in enumerate(lines):
        if not ln.strip(): continue
        try: o = json.loads(ln)
        except Exception: continue
        if i == 0 and ("_meta" in o or "start" in o): meta = o; continue
        if "aid" in o and isinstance(o.get("aid"), list): rows.append(o)
    return meta, rows

def _segments(meta, rows):
    out = []
    cur = []; cur_key = None
    for r in rows:
        nja = r.get("ninja") or []
        self_id = _norm_id(nja[0]) if isinstance(nja, list) and nja else ""
        opp_id = _norm_id(nja[1]) if isinstance(nja, list) and len(nja) > 1 else ""
        key = (r.get("rd"), self_id, opp_id)
        if cur and key != cur_key:
            out.append((cur_key, cur)); cur = []
        cur_key = key; cur.append(r)
    if cur: out.append((cur_key, cur))
    return out

def _stats_of(key, seg, meta, fn):
    rd, self_id, opp_id = key
    dur = max(0.0, float(seg[-1].get("t") or 0) - float(seg[0].get("t") or 0))
    acts = Counter(); events = []; prev_a = None
    for r in seg:
        aid = r.get("aid") or []
        a = aid[0] if aid else None
        try: a = int(a)
        except Exception: continue
        if a != prev_a:
            prev_a = a
            if a in AID_CN: acts[a] += 1
            if a in AID_CN: events.append((float(r.get("t") or 0), a))
    combos = Counter(); seq = []
    for t, a in events:
        if a not in COMBO_AIDS: continue
        if seq and (t - seq[-1][0] > 1.4 or len(seq) >= 4):
            if len(seq) >= 2: combos[tuple(x[1] for x in seq)] += 1
            seq = []
        seq.append((t, a))
    if len(seq) >= 2: combos[tuple(x[1] for x in seq)] += 1
    scroll_uses = 0; summon_uses = 0; follow_s = Counter(); follow_m = Counter()
    for i, (t, a) in enumerate(events):
        if a not in (40, 41): continue
        if a == 40: scroll_uses += 1
        else: summon_uses += 1
        for t2, a2 in events[i+1:i+4]:
            if t2 - t > 1.8: break
            if a2 in COMBO_AIDS:
                (follow_s if a == 40 else follow_m)[a2] += 1; break
    scroll_sid = ""; summon_sid = ""
    for r in seg:
        ss = r.get("scroll_sid") or meta.get("scroll_sid")
        if isinstance(ss, list) and ss and int(ss[0] or 0): scroll_sid = str(ss[0]); break
    if not scroll_sid and isinstance(meta.get("scroll_sid"), list) and meta["scroll_sid"]: scroll_sid = str(meta["scroll_sid"][0] or "")
    for r in seg:
        sm = r.get("summon_sid") or meta.get("summon_sid")
        if isinstance(sm, list) and sm and int(sm[0] or 0): summon_sid = str(sm[0]); break
    if not summon_sid and isinstance(meta.get("summon_sid"), list) and meta["summon_sid"]: summon_sid = str(meta["summon_sid"][0] or "")
    dists = [float(r.get("dist")) for r in seg if isinstance(r.get("dist"), (int, float))]
    avg_dist = statistics.mean(dists) if dists else None
    hpr0 = seg[0].get("hpr") or [1, 1]; hpr1 = seg[-1].get("hpr") or [1, 1]
    try: res = "胜" if float(hpr1[1]) <= 0.03 else ("负" if float(hpr1[0]) <= 0.03 else ("血量优" if float(hpr1[0]) >= float(hpr1[1]) else "血量劣"))
    except Exception: res = ""
    tac = KT.analyze(seg, key, meta)
    winner_id = tac.get("winner_id") or self_id
    loser_id = tac.get("loser_id") or opp_id
    return {"file": os.path.basename(fn), "rd": rd, "self_id": self_id, "opp_id": opp_id,
            "self_name": _ninja_name(self_id), "opp_name": _ninja_name(opp_id),
            "winner_id": winner_id, "winner_name": _ninja_name(winner_id),
            "loser_id": loser_id, "loser_name": _ninja_name(loser_id), "tac": tac,
            "dur": dur, "rows": len(seg), "acts": acts, "combos": combos,
            "scroll_uses": scroll_uses, "summon_uses": summon_uses,
            "scroll_sid": scroll_sid, "summon_sid": summon_sid,
            "scroll_name": _scroll_name(scroll_sid), "summon_name": _summon_name(summon_sid),
            "follow_s": follow_s, "follow_m": follow_m, "avg_dist": avg_dist, "result": res,
            "hpr1": hpr1}

def _group_segments(items):
    groups = {}
    for key, seg, meta, fn in items:
        st = _stats_of(key, seg, meta, fn)
        sid = st.get("winner_id") or st["self_id"] or "unknown"
        gk = "%s|w|%s" % (os.path.basename(fn), sid)
        g = groups.setdefault(gk, {"key": gk, "self_id": sid, "self_name": st.get("winner_name") or st["self_name"], "stats": [], "files": []})
        g["stats"].append(st)
        if os.path.basename(fn) not in g["files"]: g["files"].append(os.path.basename(fn))
    return groups

def _fmt_seq(seq):
    return "→".join(KT.AID_NAME.get(a, _aid_cn(a)) for a in seq) or "无"

def _digest(g):
    ss = g["stats"]
    tacs = [s.get("tac") or {} for s in ss]
    openers = []; oppsub = []; wsub = []; items = []; opsum = []; evades = []
    opp_att = 0; opp_hit = 0; wsub_n = 0; lsub_n = 0
    seconds = sum(float(s.get("dur") or 0) for s in ss)
    rows = sum(int(s.get("rows") or 0) for s in ss)
    opps = Counter()
    for s in ss:
        if s.get("opp_name"): opps[s["opp_name"]] += 1
    for t in tacs:
        openers.extend(t.get("openers") or [])
        oppsub.extend(t.get("opp_sub_events") or [])
        wsub.extend(t.get("winner_sub_events") or [])
        items.extend(t.get("item_uses") or [])
        opsum.extend(t.get("opp_summon_events") or [])
        evades.extend(t.get("evades") or [])
        opp_att += int(t.get("opp_attacks") or 0)
        opp_hit += int(t.get("opp_hits") or 0)
        wsub_n += int(t.get("winner_sub_uses") or 0)
        lsub_n += int(t.get("loser_sub_uses") or 0)
    opp_txt = "、".join("%s×%d" % (k, v) for k, v in opps.most_common(3)) or "未知"
    lines = ["自动战术统计（仅来自真实采集记录，分析视角=每回合胜方；统计不等于游戏官方机制）：",
             "- 胜方忍者：%s (%s)；样本 %d 段 / %d 拍 / %.1f 秒；对手：%s" % (
                 g.get("self_name"), g.get("self_id"), len(ss), rows, seconds, opp_txt)]
    # 起手与连招
    if openers:
        byact = {}
        for o in openers: byact.setdefault(o.get("aid"), []).append(o)
        parts = []
        for aid, lst in sorted(byact.items(), key=lambda kv: -len(kv[1]))[:6]:
            ctx = Counter(x.get("context") for x in lst)
            parts.append("%s起手%d次（%s）" % (KT.AID_NAME.get(aid, _aid_cn(aid)), len(lst),
                         "、".join("%s%d" % (k, n) for k, n in ctx.most_common(3))))
        lines.append("- 【起手】" + "；".join(parts))
        byseq = {}
        for o in openers: byseq.setdefault(tuple(o.get("seq") or []), []).append(o)
        cps = []
        for seq, lst in sorted(byseq.items(), key=lambda kv: -len(kv[1]))[:6]:
            n = len(lst)
            avg_d = sum(x.get("dmg", 0) for x in lst) / n
            avg_dur = sum(x.get("dur", 0) for x in lst) / n
            sr = sum(1 for x in lst if x.get("opp_sub_ready"))
            sd = sum(1 for x in lst if x.get("opp_sub_during"))
            cps.append("%s×%d（均伤%.0f%%血条，均%.1fs；起手时对手替身就绪%d/冷却%d；连段中逼出替身%d次）" % (
                _fmt_seq(seq), n, avg_d * 100, avg_dur, sr, n - sr, sd))
        lines.append("- 【拿到起手后的连招】" + "；".join(cps))
    else:
        lines.append("- 【起手/连招】本批素材未识别出带伤害的起手连段")
    # 对手替身后
    if oppsub:
        cats = {}
        for x in oppsub: cats.setdefault(x.get("cat"), []).append(x)
        parts = []
        for k, lst in sorted(cats.items(), key=lambda kv: -len(kv[1]))[:7]:
            n = len(lst)
            parts.append("%s%d次（均值受%.0f%%/打%.0f%%）" % (k, n,
                         100 * sum(v.get("taken", 0) for v in lst) / n,
                         100 * sum(v.get("dealt", 0) for v in lst) / n))
        lines.append("- 【对手替身后的处理】对手替身共%d次；胜方随后：%s" % (lsub_n, "、".join(parts)))
    else:
        lines.append("- 【对手替身后的处理】本批素材未观察到对手替身事件")
    # 替身差
    if openers:
        ready = [o for o in openers if o.get("opp_sub_ready")]
        no = [o for o in openers if not o.get("opp_sub_ready")]
        def _avg_d(lst): return (100 * sum(x.get("dmg", 0) for x in lst) / len(lst)) if lst else 0.0
        lines.append("- 【替身差】对手替身就绪时起手%d次均伤%.0f%%；对手替身冷却时起手%d次均伤%.0f%%；胜方替身使用%d次，对手%d次" % (
            len(ready), _avg_d(ready), len(no), _avg_d(no), wsub_n, lsub_n))
    if wsub:
        cats = {}
        for x in wsub: cats.setdefault(x.get("cat"), []).append(x)
        parts = []
        for k, lst in sorted(cats.items(), key=lambda kv: -len(kv[1]))[:5]:
            n = len(lst)
            parts.append("%s%d次（随后打%.0f%%/受%.0f%%，后续动作:%s）" % (k, n,
                         100 * sum(v.get("dealt", 0) for v in lst) / n,
                         100 * sum(v.get("taken", 0) for v in lst) / n,
                         "、".join("%s%d" % kv for kv in Counter(v.get("follow") or "无" for v in lst).most_common(2))))
        lines.append("- 【胜方替身使用】" + "；".join(parts))
    # 胜方秘卷/通灵作用
    for aid, label in ((41, "通灵"), (40, "秘卷")):
        uses = [x for x in items if x.get("aid") == aid]
        if not uses:
            lines.append("- 【胜方%s使用】本批素材未记录" % label)
            continue
        names = Counter()
        for x in uses:
            sid = str(x.get("sid") or "")
            names[(_summon_name(sid) if aid == 41 else _scroll_name(sid)) if sid else "未记录具体名称"] += 1
        roles = Counter(x.get("role") for x in uses)
        outs = Counter(o for x in uses for o in (x.get("outs") or []))
        lines.append("- 【胜方%s使用】%d次，名称：%s；语境角色：%s；结果：%s" % (
            label, len(uses), "、".join("%s×%d" % kv for kv in names.most_common(4)),
            "、".join("%s%d" % kv for kv in roles.most_common(5)),
            "、".join("%s%d" % kv for kv in outs.most_common(6)) or "无显著结果"))
    # 对手通灵
    if opsum:
        cats = {}
        for x in opsum: cats.setdefault(x.get("cat"), []).append(x)
        parts = []
        for k, lst in sorted(cats.items(), key=lambda kv: -len(kv[1]))[:6]:
            n = len(lst)
            parts.append("%s%d次（均位移%.1f，受%.0f%%/打%.0f%%）" % (k, n,
                         sum(v.get("disp", 0) for v in lst) / n,
                         100 * sum(v.get("taken", 0) for v in lst) / n,
                         100 * sum(v.get("dealt", 0) for v in lst) / n))
        lines.append("- 【对手通灵后的应对】对手通灵%d次；胜方：%s" % (len(opsum), "、".join(parts)))
    else:
        lines.append("- 【对手通灵后的应对】本批素材未观察到对手通灵")
    # 走位规避
    if opp_att:
        kinds = Counter(x.get("kind") for x in evades)
        avgdisp = (sum(x.get("disp", 0) for x in evades) / len(evades)) if evades else 0.0
        counter = sum(1 for x in evades if x.get("counter"))
        lines.append("- 【走位规避】对手近距出招%d次；胜方成功走位规避%d次（%s；均位移%.1f；其中随后反打%d次）；被命中%d次" % (
            opp_att, len(evades), "、".join("%s%d" % kv for kv in kinds.most_common(4)) or "无",
            avgdisp, counter, opp_hit))
    # 资源背景
    if openers:
        lead = sum(1 for x in openers if x.get("hp_lead", 0) > 0.05)
        behind = sum(1 for x in openers if x.get("hp_lead", 0) < -0.05)
        even = len(openers) - lead - behind
        full = sum(1 for x in openers if (x.get("skills_w") or 0) >= 2)
        lines.append("- 【资源背景】胜方起手时血量领先%d/持平%d/落后%d次；胜方至少2个技能就绪%d次；胜方替身就绪见起手/替身统计" % (
            lead, even, behind, full))
        ex = []
        for o in sorted(openers, key=lambda x: -x.get("dmg", 0))[:3]:
            ex.append("%s起手→%s，%.1fs内打%.0f%%血；对手替身%s；血量差%+.0f%%，胜方技能就绪%d/3，胜方替身%s，奥义点%d" % (
                KT.AID_NAME.get(o.get("aid"), _aid_cn(o.get("aid"))), _fmt_seq(o.get("seq") or []),
                o.get("dur", 0), 100 * o.get("dmg", 0),
                "就绪" if o.get("opp_sub_ready") else "冷却",
                100 * o.get("hp_lead", 0), o.get("skills_w", 0),
                "就绪" if o.get("own_sub_ready") else "冷却", o.get("orb_w", 0)))
        if ex: lines.append("- 【典型片段】" + "；".join(ex))
    lines.append("请严格只依据以上统计写观察结论，不得编造未出现的技能效果、秘卷名、通灵名或帧数。")
    return "\n".join(lines)

EXTRACT_PROMPT = ("你是火影忍者手游博弈复盘教练。用户会给你自动统计的战术摘要（每回合胜方视角：起手、连招、对手替身/通灵处理、替身差、资源背景、走位）。"
                  "请提炼最多5条可复用的博弈知识，像高手复盘笔记一样具体，每条120-180字；每条必须写清：局面/资源条件（对手替身是否就绪、自身血量/技能/秘卷/通灵/距离）→ 胜方做了什么操作 → 结果/收益（伤害、逼替身、存活、起手成功）。"
                  "优先覆盖摘要中实际出现的类别：1)拿到起手后的连招与收尾；2)对手替身时/将替身时的处理；3)替身差与无替身压制；4)对手通灵时的提防与应对；5)走位规避攻击；6)有效起手/技能拦截/秘卷起手；7)秘卷/通灵在此刻的作用；8)资源条件下的选择原因（只按摘要中的关联写倾向，不臆测心理）。"
                  "规则：1)只能用摘要中出现的忍者名/动作名/次数/伤害/位移/资源状态，不得编造技能效果、霸体/无敌/帧数；2)没有具体名称的秘卷/通灵就写“秘卷/通灵”，不要编名字；3)统计写成“本批素材中/常见/倾向”，不把统计说成绝对机制；"
                  "4)忍者专属连招与处理用 ninja，秘卷作用用 scroll，通灵作用用 summon，通用走位/资源/替身差用 general；subject 写忍者名或“通用”；5) 每条只讲一个明确主题，不要写空泛统计。"
                  "只输出JSON对象，不要markdown：{\"items\":[{\"category\":\"ninja|scroll|summon|general\",\"subject\":\"主题\",\"text\":\"知识正文\",\"summary\":\"40字内摘要\",\"tags\":[\"标签1\",\"标签2\"],\"confidence\":0.0到1.0}]}")

def _llm_candidates(digest):
    body = {"model": MODEL,
            "messages": [{"role": "system", "content": EXTRACT_PROMPT}, {"role": "user", "content": digest}],
            "temperature": 0.1, "max_tokens": 2000, "stream": False}
    req = urllib.request.Request(KS._gateway_base() + "/chat/completions",
                                 data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        d = json.loads(r.read().decode("utf-8", "replace"))
    content = d.get("choices", [{}])[0].get("message", {}).get("content", "")
    obj = KS._extract_json(content) or {}
    items = obj.get("items") if isinstance(obj, dict) else None
    if not isinstance(items, list): items = obj.get("items") if isinstance(obj, dict) else []
    if not isinstance(items, list): return []
    out = []
    for x in items[:5]:
        if not isinstance(x, dict): continue
        text = str(x.get("text") or "").strip()
        if len(text) < 8: continue
        try: conf = float(x.get("confidence", 0.65))
        except Exception: conf = 0.65
        tags = x.get("tags") or []
        if not isinstance(tags, list): tags = [str(tags)]
        out.append({"category": KS.normalize_category(x.get("category")),
                    "subject": str(x.get("subject") or "").strip()[:80],
                    "text": text[:400], "summary": str(x.get("summary") or text[:60]).strip()[:200],
                    "tags": [str(t).strip()[:24] for t in tags[:6] if str(t).strip()],
                    "confidence": max(0.0, min(1.0, conf)),
                    "reason": "训练对局自动统计提取，待人工审批",
                    "classifier_model": MODEL, "classifier_fallback": False})
    return out

def _fallback_candidates(g, digest):
    items = []
    for ln in (digest or "").splitlines():
        ln = str(ln or "").strip()
        if not ln.startswith("- 【") or "】" not in ln: continue
        body = ln[2:]
        if len(body) < 12: continue
        if "胜方通灵使用" in body: cat = "summon"
        elif "胜方秘卷使用" in body: cat = "scroll"
        elif any(k in body for k in ("替身差", "走位规避", "资源背景", "对手通灵")):
            cat = "general"
        elif "对手替身后的处理" in body or "胜方替身使用" in body:
            cat = "general"
        else: cat = "ninja"
        subj = g.get("self_name") if cat in ("ninja", "scroll", "summon") else "通用"
        items.append({"category": cat, "subject": subj, "text": body[:400],
                      "summary": body[:70], "tags": ["自动提取", "博弈战术", "待核对"],
                      "confidence": 0.5,
                      "reason": "大模型不可用或未返回，按博弈战术统计生成，待人工核对",
                      "classifier_model": "tactics-fallback", "classifier_fallback": True})
        if len(items) >= 5: break
    if items: return items
    txt = "%s 自动战术统计：%s" % (g.get("self_name"), (digest or "")[:350])
    return [{"category": "ninja", "subject": g.get("self_name"), "text": txt[:400],
             "summary": "%s 自动战术统计" % g.get("self_name"), "tags": ["自动提取", "博弈战术"],
             "confidence": 0.4, "reason": "大模型不可用或未返回，按对局统计生成，待人工核对",
             "classifier_model": "tactics-fallback", "classifier_fallback": True}]

def extract_new(max_sessions=8, max_groups=6, trigger="train", status_cb=None):
    st = _load_state()
    processed = set(st.get("processed_groups") or [])
    files = [f for f in glob.glob(os.path.join(LIVE_DIR, "live-*.jsonl"))
             if ".input." not in os.path.basename(f)]
    try:
        live = json.load(open(os.path.join(ROOT, "models", "live_status.json"), encoding="utf-8")) or {}
        active = live.get("session") if live.get("recording") else None
    except Exception: active = None
    files = [f for f in files if os.path.basename(f) != active]
    files.sort(key=lambda f: os.path.getmtime(f), reverse=True)
    files = files[:max_sessions]
    items = []
    for fn in files:
        meta, rows = _parse_session(fn)
        if len(rows) < 10: continue
        for key, seg in _segments(meta, rows):
            if len(seg) < 10: continue
            items.append((key, seg, meta, fn))
    groups = _group_segments(items)
    todo = [g for k, g in groups.items() if k not in processed
            and any((s.get("tac") or {}).get("has_damage") for s in g["stats"])]
    todo.sort(key=lambda g: sum(s["rows"] for s in g["stats"]), reverse=True)
    total = min(len(todo), max_groups)
    if status_cb: status_cb(groups_total=total, processed_sessions=len(files), phase="extracting")
    added = 0; dups = 0; done_groups = 0; errors = []
    for g in todo[:max_groups]:
        digest = _digest(g)
        if status_cb: status_cb(current="%s (%s)" % (g["self_name"], g["key"]), phase="llm")
        cands = []
        try:
            cands = _llm_candidates(digest)
        except Exception as e:
            errors.append(repr(e))
        if not cands:
            cands = _fallback_candidates(g, digest)
        for c in cands:
            if not c.get("subject"): c["subject"] = g["self_name"]
            if not c.get("scope_ninja") and g.get("self_id") and c.get("category") != "general":
                c["scope_ninja"] = [g["self_id"]]
            r = KS.add_pending_entry(c, source="auto_extract", source_files=g["files"], trigger=trigger, model=c.get("classifier_model") or MODEL)
            if r and r.get("duplicate"): dups += 1
            elif r: added += 1
        processed.add(g["key"]); done_groups += 1
        st["processed_groups"] = sorted(processed)[-800:]
        st["last"] = {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "trigger": trigger,
                       "groups_total": total, "groups_done": done_groups, "added": added,
                       "duplicates": dups, "current": g["self_name"],
                       "message": "已从最近对局提取 %d 条待审批知识" % added} 
        _save_state(st)
        if status_cb: status_cb(groups_done=done_groups, added=added, duplicates=dups)
    remaining = max(0, len(todo) - done_groups)
    msg = ("已提取 %d 条待审批知识" % added) if added else "没有新的可提取知识"
    if remaining: msg += "（还有 %d 组待下次提取）" % remaining
    if errors: msg += "；部分大模型调用失败：%s" % errors[0][:80]
    st["last"] = {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "trigger": trigger,
                   "groups_total": total, "groups_done": done_groups, "added": added,
                   "duplicates": dups, "remaining": remaining, "message": msg}
    st["processed_groups"] = sorted(processed)[-800:]
    _save_state(st)
    return {"ok": True, "added": added, "duplicates": dups, "groups_done": done_groups,
            "groups_total": total, "remaining": remaining, "message": msg}

def _worker(trigger, max_sessions, max_groups):
    def cb(**kw):
        with _LOCK: _STATUS.update(kw)
    try:
        res = extract_new(max_sessions=max_sessions, max_groups=max_groups, trigger=trigger, status_cb=cb)
        with _LOCK:
            _STATUS.update(running=False, phase="done", message=res.get("message", "完成"),
                           finished_at=time.strftime("%Y-%m-%d %H:%M:%S"), last=res)
    except Exception as e:
        with _LOCK:
            _STATUS.update(running=False, phase="error", message="提取失败：%r" % (e,),
                           finished_at=time.strftime("%Y-%m-%d %H:%M:%S"))

def start_async(trigger="manual", max_sessions=8, max_groups=6):
    with _LOCK:
        if _STATUS.get("running"):
            return {"ok": True, "already": True, "status": dict(_STATUS)}
        _STATUS.update(running=True, trigger=trigger, phase="scanning", message="正在扫描对局素材…",
                       current="", processed_sessions=0, groups_total=0, groups_done=0,
                       added=0, duplicates=0, started_at=time.strftime("%Y-%m-%d %H:%M:%S"), finished_at="")
    t = threading.Thread(target=_worker, args=(trigger, max_sessions, max_groups), daemon=True)
    t.start()
    return {"ok": True, "started": True, "status": status()}
