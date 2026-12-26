#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""训练监控面板（live monitor）—— 只看训练链路，不碰设备连接。

═══════════════════════════════════════════════════════════════════════
为什么单独写一个，而不是改 dashboard.py
═══════════════════════════════════════════════════════════════════════
`runtime/dashboard.py`（2026-11-06）看的是**对局状态**：血量 / 奥义点 /
坐标 / CD / 射程圈，数据源是 `models/live_state.json` 旁路 + 自己抢
`nrtread` 连接。它解决的是「这一拍谁在打谁」。

本文件看的是**训练链路**：采集跑到第几局、出招率 / 命中率、动作分布、
BC 数据集与池化指标、坐标与血表地址的健康度。数据源全是**磁盘上的
文件**（jsonl / npz / json），一条设备连接都不碰 —— 所以它可以在
采集跑着的时候随便开、随便刷，不会和 autoplay 抢串行 accept。

两者并存：`dashboard.py` 看画面内的战斗，`monitor.py` 看画面外的流程。

═══════════════════════════════════════════════════════════════════════
用法
═══════════════════════════════════════════════════════════════════════
    cd naruto-ai/runtime
    py -u monitor.py                    # http://127.0.0.1:8771
    py -u monitor.py --port 8772
    py -u monitor.py --console          # 终端刷屏，不开网页
    py -u monitor.py --glob "*v10a*"    # 只看某个 tag 的采集文件

═══════════════════════════════════════════════════════════════════════
指标口径（和 docs/BC_SCORE_FORENSICS.md 对齐，别自己乱定义）
═══════════════════════════════════════════════════════════════════════
· 出招率 = 出招拍 / 总拍。出招动作集合见 ATK。
· atk_hold 拍不算「空转」——那是后摇，实测 77% 的 hold 拍角色真的不动。
· 命中率严格口径 = 该招**自己那一拍** dmg>0 的比例。
  放宽口径（+12 拍窗口）会跨招重复计数，只作参考。
· 池化 5 折才是有意义的准确率尺子（单折摆动 ≈1/类数 ≈0.06 > 信号）。
"""
import os
import re
import sys
import json
import time
import glob as _glob
import argparse
import threading
from collections import Counter, defaultdict, deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from math import isfinite

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
CAP = os.path.join(ROOT, ".cap")
MODELS = os.path.join(ROOT, "models")
DATA = os.path.join(ROOT, "data")
CKPT = os.path.join(ROOT, "ckpt")
DOCS = os.path.join(ROOT, "docs")

# ── 出招动作集合（build_bc_atk.py 的 MOVE=range(0,9)，其余即出招）───────
ATK = {"skill1", "skill2", "skill3", "c1a", "c1c2", "c2a", "c3c2", "c3a",
       "c1La", "c3La", "attack", "scroll", "summon",
       "ult_a", "ult_b", "ult_c"}
MOVE = {"move_0", "move_1", "move_2", "move_3", "move_4", "move_5",
        "move_6", "move_7"}

# ── action id ↔ 名字（取自 autoplay.NAME_IDX，2026-11-12 实测打印）
#    0..8 = 八向走位 + still（BC 训练集全丢），9..26 = 出招
AID = {9: "attack", 10: "skill1", 11: "skill2", 12: "skill3", 13: "sub",
       14: "extra", 15: "summon", 16: "scroll", 17: "c1a", 18: "c1c2",
       19: "c2a", 20: "c3c2", 21: "c3a", 22: "ult_a", 23: "ult_b",
       24: "ult_c", 25: "c1La", 26: "c3La"}


def aid_name(a):
    """action id → 名字；0..8 是走位/静止，不能当技能看。"""
    try:
        i = int(a)
    except Exception:
        return str(a)
    if i in AID:
        return AID[i]
    if 0 <= i <= 7:
        return "move_%d" % i


# ── 信息流（m25872）：我方动作名 → 中文 ──────────────────────────
# 名字口径 = autocomplete 专家的 aname（attack/skill1/skill2/skill3/连招变式/
# scroll=秘卷 / summon=通灵 / sub=替身 / ult=奥义 / c1La/c3La=长按派生）。
# 宇佐佐助[侠隐江湖] 的技能名取自 ninja_profile 与面板 CD 网格同源口径。
FEED_NM = {
    "attack":  "普攻",
    "skill1":  "一技能·炎凰燎云破",
    "skill2":  "二技能·火遁豪火球",
    "skill3":  "三技能·雷遁麒麟",
    "scroll":  "秘卷",
    "summon":  "通灵兽",
    "sub":     "替身！",
    "ult_a":   "奥义 A",
    "ult_b":   "奥义 B",
    "ult_c":   "奥义 C",
    "c1a":     "连招·一技能起手",
    "c1c2":    "连招·一二接",
    "c2a":     "连招·二技能起手",
    "c3c2":    "连招·三二接",
    "c3a":     "连招·三技能起手",
    "c1La":    "一技能长按",
    "c3La":    "三技能长按",
    "extra":   "额外键位",
}
for _i in range(8):
    FEED_NM["move_%d" % _i] = "走位·" + ["北","东北","东","东南","南","西南","西","西北"][_i]
FEED_NM["still"] = "静止"

# ── 最新 jsonl 的增量解析状态（只读新增字节，不重复扫全文件）──────────
_ST = {
    "path": None,          # 当前在跟的文件
    "size": 0,             # 已消费字节数
    "rows": 0,             # 已消费行数
    "ep": None,            # 当前局号（最大）
    "eps": {},             # ep -> 统计
    "acts": Counter(),     # 动作分布
    "bc_acts": Counter(),  # BC 建议动作分布
    "skills": defaultdict(lambda: [0, 0, 0.0]),  # 招 -> [次数, 命中(严格), 当拍伤害和]
    "hits": 0,
    "dmg": 0.0,
    "unattr": 0.0,
    "why": Counter(),
    "bc_n": 0,
    "bc_atk_n": 0,
    "bc_agree": 0,
    "pos_ok": 0,
    "pos_bad": 0,
    "recent": deque(maxlen=60),   # 最近 N 拍的摘要
    "last_move": None,     # ★ arena_view 用：最近一次 move_N 的方向记忆
    "feed": deque(maxlen=120),  # ★ 信息流（m25872）：我方动作（实测）+ 对手事件（推断）
    "prev_row": None,      # ★ 上一行 hp_s/hp_o/obs42，用于差分出对手事件
    "err": "",
}


def _reset_track(path):
    _ST.update({
        "path": path, "size": 0, "rows": 0, "ep": None, "eps": {},
        "acts": Counter(), "bc_acts": Counter(),
        "skills": defaultdict(lambda: [0, 0, 0.0]),
        "hits": 0, "dmg": 0.0, "unattr": 0.0, "why": Counter(),
        "bc_n": 0, "bc_atk_n": 0, "bc_agree": 0, "pos_ok": 0, "pos_bad": 0,
        "recent": deque(maxlen=60), "last_move": None, "err": "",
        "feed": deque(maxlen=120), "prev_row": None,
    })


def newest_log(pattern="*"):
    """最新的采集 jsonl（按 mtime）。pattern 为空则取全部。

    ★ 2026-12-08：原来只认 `teach-*.jsonl`（autoplay 机器采集），于是用户用
    collect_human.cmd 采的 `hteach-*.jsonl` **在面板上一行都看不到** ——
    顶部永远停在 11-19 那份机器日志，「采集进度 / 动作分布 / 逐招命中」
    三张卡全是旧数据，看起来像面板读错了。人类采集文件的字段与之同构
    （同样有 action/aname/ep/hp_s/hp_o/obs42/pos_ok），只是多一个 ht_note，
    所以并行纳进来即可。"""
    pats = [os.path.join(CAP, "teach-*.jsonl"),
            os.path.join(CAP, "hteach-*.jsonl")]
    files = []
    for p in pats:
        files.extend(_glob.glob(p))
    if pattern and pattern.strip() not in ("", "*"):
        key = pattern.strip().strip("*")
        files = [f for f in files if key in os.path.basename(f)]
    if not files:
        return None
    return max(files, key=lambda f: os.path.getmtime(f))


def _ep_slot(ep):
    """取某局的统计槽。用 max 而不是 KeyError：日志里可能混着旧局的尾巴。"""
    d = _ST["eps"].get(ep)
    if d is None:
        d = _ST["eps"][ep] = {"n": 0, "atk": 0, "hold": 0, "still": 0,
                              "dmg": 0.0, "hit": 0, "first_t": None,
                              "last_t": None}
    return d


def _consume(r):
    """吃一行 jsonl。字段口径与 build_bc_atk.py 一致。"""
    ep = r.get("ep")
    nm = r.get("aname") or ""
    d = _ep_slot(ep)
    d["n"] += 1
    if d["first_t"] is None:
        d["first_t"] = r.get("t")
    d["last_t"] = r.get("t")

    dmg = r.get("dmg") or 0.0
    d["dmg"] += dmg
    _ST["dmg"] += dmg

    if nm in ATK:
        d["atk"] += 1
        s = _ST["skills"][nm]
        s[0] += 1
        s[2] += dmg
        if dmg > 1e-9:
            s[1] += 1
            d["hit"] += 1
            _ST["hits"] += 1
    elif nm == "still":
        d["still"] += 1
    _ST["acts"][nm] += 1

    why = r.get("why") or ""
    if why:
        _ST["why"][why] += 1
    if why == "atk_hold":
        d["hold"] += 1

    # BC 并列记录。★ 口径要点（2026-11-12）：
    #   `bc_act` 是网络建议的 **action id**（数字，同 build_bc_atk 的 0..26）。
    #   BC 只在**出招样本**上训练（build_bc_atk 把 act in 0..8 全丢了），
    #   所以它在走位/静止拍上永远是「错」的 —— 直接算总体一致率会把数
    #   压到 3%，毫无意义。真正该看的是**专家出招那一拍 BC 是否同选**。
    bca = r.get("bc_act")
    if bca is not None:
        act = r.get("action")
        _ST["bc_n"] += 1
        _ST["bc_acts"][str(bca)] += 1
        if act is not None and int(act) >= 9:      # 专家本拍出了招
            _ST["bc_atk_n"] += 1
            if bca == act:
                _ST["bc_agree"] += 1

    if r.get("pos_ok"):
        _ST["pos_ok"] += 1
    else:
        _ST["pos_bad"] += 1

    if _ST["ep"] is None or (ep is not None and ep > _ST["ep"]):
        _ST["ep"] = ep

    _ST["recent"].append({
        "t": r.get("t"), "ep": ep, "act": nm,
        # ★ 2026-11-14「AI 眼中的决斗场」：把每拍原始坐标与双方血量一并带上，
        #   前端画场地俯视图 / 射程圈 / 朝向箭头直接用最新一行的 loc。
        #   loc = {"self":[x,y,z], "opp":[x,y,z], "dist":...}（autoplay._flush 写）。
        "loc": r.get("loc"),
        "dist": (r.get("loc") or {}).get("dist"),
        "hp_o": r.get("hp_o"), "hp_s": r.get("hp_s"), "dmg": round(dmg, 5),
        "why": why,
        "bc": None if bca is None else aid_name(bca),
    })

    # ── 信息流（2026-11-14 m25872）─────────────────────────────────
    # 我方动作 = 实测（aname 直接有）；对手事件 = 推断（口径见下，诚实标注）。
    # 推断依据：hp_o 掉血 = 对手挨打；hp_s 掉血 = 我方挨打（→ 对手出了招）；
    #           obs42 idx40/41（opp_air_lv / opp_height）变化 = 对手浮空/倒地。
    #   对手「具体放了什么技能」当前读不到（FighterState 的 CD 字段训练场无 blob，
    #   §20 结论），所以对手列只报「挨打/我方挨打/浮空/倒地/起身」这类行为事件。
    feed = _ST["feed"]
    nm_feed = nm
    if nm_feed and nm_feed != "still" and (not feed or feed[-1].get("k") != ("me", nm_feed)):
        feed.append({"t": r.get("t"), "ep": ep, "side": "me", "k": ("me", nm_feed),
                     "label": FEED_NM.get(nm_feed, nm_feed), "dmg": round(dmg, 5),
                     "why": why})
    prev = _ST["prev_row"]
    if prev is not None:
        hp_s0, hp_s1 = prev.get("hp_s"), r.get("hp_s")
        hp_o0, hp_o1 = prev.get("hp_o"), r.get("hp_o")
        if hp_o1 is not None and hp_o0 is not None and hp_o1 < hp_o0 - 1e-6:
            feed.append({"t": r.get("t"), "ep": ep, "side": "opp", "k": ("opp", "hit"),
                         "label": "被击中 −%.3f" % (hp_o0 - hp_o1), "dmg": round(hp_o0 - hp_o1, 5)})
        if hp_s1 is not None and hp_s0 is not None and hp_s1 < hp_s0 - 1e-6:
            feed.append({"t": r.get("t"), "ep": ep, "side": "opp", "k": ("opp", "atk_me"),
                         "label": "我方被击 −%.3f（对手出招）" % (hp_s0 - hp_s1),
                         "dmg": round(hp_s0 - hp_s1, 5)})
        o0, o1 = prev.get("obs42"), r.get("obs42")
        if o0 is not None and o1 is not None and len(o1) >= 42 and len(o0) >= 42:
            air0, air1 = o0[41], o1[41]
            if air1 > 0.10 and air0 <= 0.10:
                feed.append({"t": r.get("t"), "ep": ep, "side": "opp", "k": ("opp", "air"),
                             "label": "对手浮空 (h=%.1f)" % (air1 * 5.0)})
            elif air0 > 0.10 and air1 <= 0.10:
                feed.append({"t": r.get("t"), "ep": ep, "side": "opp", "k": ("opp", "land"),
                             "label": "对手落地"})
    _ST["prev_row"] = {"hp_s": r.get("hp_s"), "hp_o": r.get("hp_o"), "obs42": r.get("obs42")}


def track(pattern="*"):
    """增量消费最新 jsonl。每轮只读新增字节 —— 40 局 ≈ 1.8 MB/s，全量重扫会拖死。"""
    try:
        p = newest_log(pattern)
        if p is None:
            _ST["err"] = "没有 teach-*.jsonl"
            return
        if _ST["path"] != p:
            _reset_track(p)
        size = os.path.getsize(p)
        if size < _ST["size"]:      # 被截断/轮换
            _reset_track(p)
            size = os.path.getsize(p)
        if size == _ST["size"]:
            _ST["err"] = ""
            return
        with open(p, "rb") as f:
            f.seek(_ST["size"])
            chunk = f.read(size - _ST["size"])
        # 只消费到最后一个完整换行，半行留到下一轮
        cut = chunk.rfind(b"\n")
        if cut < 0:
            return
        usable = chunk[:cut + 1]
        _ST["size"] += len(usable)
        for line in usable.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                _consume(json.loads(line))
                _ST["rows"] += 1
            except Exception:
                pass
        _ST["err"] = ""
    except Exception as e:
        _ST["err"] = "%s: %s" % (type(e).__name__, str(e)[:120])


# ─────────────────────────────────────────────────────────── 静态文件指标
_BUILD = "1116b"          # /api/live 里回传，用来确认新进程真的接管了端口
_JCACHE = {}              # path -> ((mtime_ns, size), obj)
_JC = {"hit": 0, "miss": 0}


def _jload(path):
    """读一个 json —— 带 (mtime_ns, size) 签名的缓存。

    为什么要有缓存：/api/live 每 100 ms 一拍，一拍里 live_hitbox.json 会被
    live_min() 和 arena_view() 各读一次、live_state.json 同理，实测单次响应
    里 5 次 open() 有 2 次是纯重复的 open+json.load（见 .tmp/lat_inproc.py 的
    builtins.open 计数）。写者落盘是 tmp+rename，rename 后 mtime 必变，
    所以签名一变就重读，不会拿到半截文件。
    调用方一律只读返回对象、不原地改（已 grep 核对 tf/hp/orb/anc/live/hb/j
    均无 __setitem__/append/pop）。
    """
    try:
        st = os.stat(path)
        sig = (st.st_mtime_ns, st.st_size)
    except Exception:
        return None
    hit = _JCACHE.get(path)
    if hit is not None and hit[0] == sig:
        _JC["hit"] += 1
        return hit[1]
    try:
        with open(path, "r", encoding="utf-8") as f:
            obj = json.load(f)
    except Exception:
        return None
    _JC["miss"] += 1
    _JCACHE[path] = (sig, obj)
    return obj


def _age(path):
    try:
        return round(time.time() - os.path.getmtime(path), 1)
    except Exception:
        return None


def health():
    """坐标 / 血表 / 奥义 / 对手锚点 —— 这四张表是采集的先决条件。

    每张都带「几个字段」和「多少秒前写的」：
      · pid 与会话当前 pid 不符 = 已经失效（版本更新/重启后必踩）
      · age 太大 = 缓存陈旧，probe 探针没跑
    """
    out = {}
    tf = _jload(os.path.join(MODELS, "transform.json")) or {}
    out["transform"] = {
        "ok": bool(tf.get("self_t") and tf.get("opp_t")),
        "pid": tf.get("pid"),
        "self_t": tf.get("self_t"),
        "opp_t": tf.get("opp_t"),
        "probe": tf.get("probe"),
        "age": _age(os.path.join(MODELS, "transform.json")),
    }
    hp = _jload(os.path.join(MODELS, "hp_side.json")) or {}
    out["hp_side"] = {
        "ok": bool(hp.get("self") and hp.get("opp")),
        "pid": hp.get("pid"),
        "how": hp.get("how"),
        "age": _age(os.path.join(MODELS, "hp_side.json")),
    }
    orb = _jload(os.path.join(MODELS, "orb_field.json")) or {}
    out["orb_field"] = {
        "ok": bool(orb.get("addrs")),
        "pid": orb.get("pid"),
        "age": _age(os.path.join(MODELS, "orb_field.json")),
    }
    anc = _jload(os.path.join(MODELS, "opp_anchor.json")) or {}
    out["opp_anchor"] = {
        "ok": bool(anc.get("pos")),
        "pid": anc.get("pid"),
        "pos": anc.get("pos"),
        "src": anc.get("src"),
        "age": _age(os.path.join(MODELS, "opp_anchor.json")),
    }
    live = _jload(os.path.join(MODELS, "live_state.json")) or {}
    out["live"] = {
        "ok": bool(live.get("t")),
        "age": _age(os.path.join(MODELS, "live_state.json")),
        "pid": live.get("pid"),
        "aname": live.get("aname"),
        "hp_self": live.get("hp_self"),
        "hp_opp": live.get("hp_opp"),
        "dist": live.get("dist"),
        "orbs": live.get("orbs_self"),
        # ★ 双方实时位置（面板画俯视图用）。`self`/`opp` 是 (x,y,z) 原值，
        #   其中 y 含离地高度（y = z + √2·h），**不能直接当纵深画图**；
        #   纵深用 `dep_self`/`dep_opp`（z·√2）。老日志没有这两个字段时
        #   前端会退回 `z*√2` 现算，绝不再退回 (y+z)/√2。
        "self": live.get("self"),
        "opp": live.get("opp"),
        "dep_self": live.get("dep_self"),
        "dep_opp": live.get("dep_opp"),
        "hself": live.get("hself"),
        "hopp": live.get("hopp"),
        "dist_src": live.get("dist_src"),
        # ★ 奥义点（对手）与各招剩余 CD —— 面板「实时对局」卡片直接渲染
        "orbs_opp": live.get("orbs_opp"),
        "cd": live.get("cd") or {},
    }
    # ★ 判定框旁路：models/live_hitbox.json 由 runtime/hb_live.py 每拍写出
    #   （32 Hz，框表 = models/box_tables/boxes_<resID>.json 的逐帧真值合成，
    #   不是读 KHColliderCom —— 那条路训练场恒空）。面板只读文件，零设备连接。
    hb = _jload(os.path.join(MODELS, "live_hitbox.json")) or {}
    hb_age = _age(os.path.join(MODELS, "live_hitbox.json"))
    out["hb"] = {
        "ok": bool(hb.get("t")) and bool(hb.get("ok")),
        "age": hb_age,
        "pid": hb.get("pid"),
        "hz": hb.get("hz"),
        "dist": hb.get("dist"),
        "self": hb.get("self"),
        "opp": hb.get("opp"),
        "hit": hb.get("hit") or {},
        "gap": hb.get("gap") or {},
        "vol": hb.get("vol") or {},
        "why": hb.get("why") or [],
        # ★ 2026-11-16：hb_live 已是唯一设备读者，血量/奥义点同源透出
        "hp": hb.get("hp") or {},
        "orbs": hb.get("orbs") or {},
    }
    # CD 真值：models/live_cd.json 由 runtime/cd_mem.py 内存直读写出
    # ★ 传 hb 的 pid 进去，好让 _cd2_brief 判「CD 那一路盯的还是不是现在这局」
    #   但 hb_live.py 停着时 live_hitbox.json 里留的是**死进程**的 pid（实测 1878 vs 22168），
    #   拿它比会把正确的 CD 判成「进程不匹配」整片置灰。
    #   → 只有 hb 新鲜（age<=5 s）才把它的 pid 当基准，否则传 None 走「文件新鲜即对齐」。
    _hbpid_for_cd = hb.get("pid") if (hb_age is not None and hb_age <= 5.0) else None
    out["cd2"] = _cd2_brief(_hbpid_for_cd)
    # pid 一致性：**只看新鲜的表**。
    #   opp_anchor.json / live_state.json 是 autoplay 采集期才写的旁路文件，
    #   不采集时就永久停在旧 pid（2026-11-16 实测 117949 s 前 pid 7659 写的）。
    #   把它们也纳入检查 → 红框常亮，真出问题时反而看不见。
    _FRESH = 60.0
    # 静态表（定位一次用一整局）永远比；滚动表（采集期才写）只在新鲜时比。
    _STATIC = ("transform", "hp_side", "orb_field")
    pids = {}
    for _k, _v in out.items():
        if not isinstance(_v, dict):
            continue
        if _k in _STATIC:
            pids[_k] = _v.get("pid")
        elif (_v.get("age") is None) or (_v.get("age") or 0) <= _FRESH:
            pids[_k] = _v.get("pid")
    uniq = {p for p in pids.values() if p is not None}
    out["_pid_uniform"] = (len(uniq) <= 1)
    out["_pid_pids_checked"] = sorted(pids.keys())
    out["_pids"] = pids
    return out


def datasets():
    """data/*.npz + ckpt/*.pt + 最近的分析 json。"""
    out = {"npz": [], "pt": [], "stats": []}
    for f in sorted(_glob.glob(os.path.join(DATA, "*.npz")),
                    key=os.path.getmtime, reverse=True)[:12]:
        out["npz"].append({"name": os.path.basename(f),
                           "mb": round(os.path.getsize(f) / 1e6, 2),
                           "age": _age(f)})
    for f in sorted(_glob.glob(os.path.join(CKPT, "*.pt")),
                    key=os.path.getmtime, reverse=True)[:10]:
        out["pt"].append({"name": os.path.basename(f),
                          "kb": round(os.path.getsize(f) / 1e3, 1),
                          "age": _age(f)})
    def _arms(fp, label, note=""):
        j = _jload(fp)
        if not j:
            return
        arms = {}
        for k, v in j.items():
            if isinstance(v, dict) and "balacc" in v:
                arms[k] = {"balacc": round(float(v["balacc"]), 4),
                           "top1": round(float(v.get("top1") or 0), 4),
                           "m20": (round(float(v["m20"]), 4)
                                   if isinstance(v.get("m20"), (int, float)) else None)}
        if arms:
            out["stats"].append({"name": label, "arms": arms,
                                 "note": note, "age": _age(fp)})

    _arms(os.path.join(CKPT, "_cv_pool.json"), "_cv_pool.json（分组 5 折池化）",
          "分组留出：模型能学会吗")
    _arms(os.path.join(CKPT, "_cv_time.json"), "_cv_time.json（时间留出 20%）",
          "时间留出：学到的是策略还是记忆")
    _arms(os.path.join(CKPT, "_cv_incr.json"), "_cv_incr.json（增量配对 A/B）",
          "同一份 val，只改训练集：新数据净贡献")

    # 跨 seed 抖动：把 _cv_pool_s*.json 的 Δ 汇总成 mean±σ，判断「算不算真信号」
    try:
        import statistics as _st
        ds = {k: [] for k in ("hist", "fold")}
        for sd in ("", "_s1", "_s2", "_s3", "_s4", "_s5"):
            j = _jload(os.path.join(CKPT, "_cv_pool%s.json" % sd))
            if not j or "base" not in j:
                continue
            b = float(j["base"]["balacc"])
            for k in ds:
                if k in j and isinstance(j[k], dict):
                    ds[k].append(float(j[k]["balacc"]) - b)
        seed_d = {}
        for k, v in ds.items():
            if len(v) >= 2:
                seed_d[k] = {"n": len(v), "mean": round(_st.mean(v), 4),
                             "sigma": round(_st.stdev(v), 4),
                             "two_sigma": round(2 * _st.stdev(v), 4)}
        if seed_d:
            out["seeds"] = seed_d
    except Exception:
        pass

    ha = _jload(os.path.join(CKPT, "hit_auc.json"))
    if ha:
        out["stats"].append({"name": "hit_auc.json",
                             "raw": ha, "age": _age(os.path.join(CKPT, "hit_auc.json"))})
    return out


def build_state(pattern="*"):
    track(pattern)
    eps = _ST["eps"]
    n_ep = len(eps)
    tot_n = sum(d["n"] for d in eps.values())
    tot_atk = sum(d["atk"] for d in eps.values())
    tot_hold = sum(d["hold"] for d in eps.values())
    tot_still = sum(d["still"] for d in eps.values())
    per_ep = []
    for e in sorted(eps):
        d = eps[e]
        per_ep.append({
            "ep": e, "n": d["n"], "atk": d["atk"],
            "atk_rate": round(d["atk"] / d["n"], 4) if d["n"] else 0,
            "hold_rate": round(d["hold"] / d["n"], 4) if d["n"] else 0,
            "still_rate": round(d["still"] / d["n"], 4) if d["n"] else 0,
            "dmg": round(d["dmg"], 4),
            "hit": d["hit"],
        })
    skills = []
    for nm, (n, h, s) in sorted(_ST["skills"].items(), key=lambda kv: -kv[1][0]):
        skills.append({"nm": nm, "n": n, "hit": h,
                       "rate": round(h / n, 4) if n else 0,
                       "avg": round(s / n, 5) if n else 0})
    size = 0
    mtime = None
    if _ST["path"]:
        try:
            size = os.path.getsize(_ST["path"])
            mtime = os.path.getmtime(_ST["path"])
        except Exception:
            pass
    return {
        "ts": time.strftime("%H:%M:%S"),
        "t0": round(time.time(), 1),
        "file": os.path.basename(_ST["path"]) if _ST["path"] else None,
        "file_mb": round(size / 1e6, 2),
        "file_age": round(time.time() - mtime, 1) if mtime else None,
        "rows": _ST["rows"],
        "ep_now": _ST["ep"],
        "ep_count": n_ep,
        "err": _ST["err"],
        "tot": {
            "n": tot_n, "atk": tot_atk,
            "atk_rate": round(tot_atk / tot_n, 4) if tot_n else 0,
            "hold_rate": round(tot_hold / tot_n, 4) if tot_n else 0,
            "still_rate": round(tot_still / tot_n, 4) if tot_n else 0,
            "dmg": round(_ST["dmg"], 4),
            "hits": _ST["hits"],
            "dps": round(_ST["dmg"] / (tot_n / 10.0), 4) if tot_n else 0,
        },
        "bc": {"n": _ST["bc_n"],
               "atk_n": _ST["bc_atk_n"],
               "agree": _ST["bc_agree"],
               "agree_rate": round(_ST["bc_agree"] / _ST["bc_atk_n"], 4) if _ST["bc_atk_n"] else 0,
               "top": [[aid_name(k), v] for k, v in _ST["bc_acts"].most_common(8)]},
        "pos": {"ok": _ST["pos_ok"], "bad": _ST["pos_bad"]},
        "acts": _ST["acts"].most_common(14),
        "why": _ST["why"].most_common(8),
        "skills": skills,
        "per_ep": per_ep,
        "recent": list(_ST["recent"])[-30:],
        "feed": list(_ST["feed"])[-40:],
        "health": health(),
        "datasets": datasets(),
        "arena": arena_view(),
    }


# ── AI 眼中的决斗场（2026-11-14，用户 m25744）─────────────────────────
# 数据源与「实时对局」一致：models/live_state.json（autoplay 每 5 拍写一次），
# 加上 jsonl recent 最新一行的 act / bc / why / dist。
# 朝向口径：AI 的移动意图 = 最近一行的动作名 move_N（N = DIR_UV 下标）。
# 出招拍 aname 是技能名，朝向沿用上一拍记忆（_ST["last_move"]）。
# DIR_UV 八向基复制自 autoplay.py:336 —— 不 import autoplay（会建第二个
# __main__ 实例，ninja_profile 踩过同样的坑）。
DIR_UV8 = [(0.00, 1.00), (0.85, 0.45), (1.00, 0.00), (0.88, -0.47),
           (0.00, -1.00), (-0.88, -0.46), (-1.00, 0.00), (-0.88, 0.46)]
SQ2 = 1.4142135623730951

# ── 忍者名（resID → 中文名）──────────────────────────────────────────
# ★ 2026-12-08 用户要求：面板上要看见「我是谁 vs 对面是谁」。
#   models/ninja_official.json 是 540 KB 的**坏 JSON**（实测第 22472 行
#   "图标ID" 那一段缺逗号/引号，json.load 直接抛），不能 json.load。
#   它本身是「忍者名称 -> 资源ID」顺序的键值对，正则抽够用（实测 1727 对 /
#   1363 个唯一 resID，90464=宇智波佐助[侠隐江湖]、90106=宇智波斑[秽土转生]，
#   与游戏画面完全一致）。models/ninja_<resid>.json 有 name_cn，优先用它。
_NINJA_NAME = {"mtime": None, "map": {}}


def _ninja_name_table():
    """resID(str) -> 显示名。带 mtime 失效，文件不变不重解析。"""
    p = os.path.join(MODELS, "ninja_official.json")
    try:
        mt = os.path.getmtime(p)
    except OSError:
        return _NINJA_NAME["map"]
    if _NINJA_NAME["mtime"] == mt:
        return _NINJA_NAME["map"]
    mp = {}
    try:
        raw = open(p, encoding="utf-8-sig", errors="replace").read()
        # 顺序固定是 "忍者名称": "X", "资源ID": "NNNNN"
        for nm, rid in re.findall(
                r'"忍者名称"\s*:\s*"([^"]{1,40}?)"\s*,\s*"资源ID"\s*:\s*"(\d{4,9})"',
                raw):
            mp.setdefault(rid, nm.strip().strip("'"))
    except Exception:
        pass
    _NINJA_NAME["mtime"] = mt
    _NINJA_NAME["map"] = mp
    return mp


def ninja_name(resid):
    """resID（可能是 90464 / "90106_p" / "90106401"）→ 中文名，查不到返 None。"""
    if resid is None:
        return None
    s = str(resid).strip()
    # 道具/分身的 resID 是 8 位（90106401），取前 5 位找本体忍者
    cands = [s]
    if "_" in s:
        cands.insert(0, s.split("_")[0])
    if len(s) > 5:
        cands.append(s[:5])
    for c in cands:
        p = os.path.join(MODELS, "ninja_%s.json" % c)
        if os.path.exists(p):
            try:
                d = _jload(p) or {}
                nm = d.get("name_cn")
                if nm:
                    return str(nm)
            except Exception:
                pass
    tbl = _ninja_name_table()
    for c in cands:
        if c in tbl:
            return tbl[c]
    return None


def arena_view():
    """AI 眼中的决斗场：双方位置 / 距离 / 朝向 / 本拍动作判定。

    位置口径（与 drawMap 相同）：横轴 = 世界 x（±7.7 饱和），
    纵轴 = 地面纵深 z·√2（不含跳跃高度；模型 y = z + √2·h，
    用 y 会把跳跃画成纵深位移 —— 11-12 已修过一次，这里同口径）。
    数据源 live_state.json，过期（>30s）时 stale=True，前端置灰。
    """
    live = _jload(os.path.join(MODELS, "live_state.json")) or {}
    age = _age(os.path.join(MODELS, "live_state.json"))
    rec = _ST["recent"][-1] if _ST["recent"] else None

    def uv_of(p):
        """(x,y,z) → (x, z·√2)；坏值 / 哨兵返 None。"""
        try:
            if not p or len(p) < 3:
                return None
            x, z = float(p[0]), float(p[2])
            if not (isfinite(x) and isfinite(z)):
                return None
            if abs(x) > 30 or abs(z) > 30:   # -12345 哨兵
                return None
            return x, z * SQ2
        except Exception:
            return None

    # ★ hb 新鲜（<2 s）时优先用它：live_hitbox 是 32 Hz 直读内存，
    #   live_state.json 是 autoplay 每 5 拍写一次（10 Hz 采集 → 0.5 s 粒度，
    #   且要等写盘）。两条都坏时 arena 仍会退回 None → 前端灰态。
    _hb = _jload(os.path.join(MODELS, "live_hitbox.json")) or {}
    _hb_age = _age(os.path.join(MODELS, "live_hitbox.json"))
    _hb_ok = bool(_hb.get("ok")) and _hb_age is not None and _hb_age < 2.0

    def _hb_uv(side):
        d = _hb.get(side) or {}
        p = d.get("pos")
        if not p or len(p) < 3:
            return None
        try:
            x, z = float(p[0]), float(p[2])
            if abs(x) > 30 or abs(z) > 30:
                return None
            return x, z * SQ2
        except Exception:
            return None

    self_p = _hb_uv("self") if _hb_ok else None
    opp_p = _hb_uv("opp") if _hb_ok else None
    if self_p is None:
        self_p = uv_of(live.get("self"))
    if opp_p is None:
        opp_p = uv_of(live.get("opp"))

    # 朝向：★ 2026-12-08 改为「实时 hb.dir 优先」。
    #   原实现只认 jsonl 里最近一行的 move_N（_ST["last_move"]），采集一停
    #   就永远不动 —— 实测 face=6（西）而 face_dot=−1.0（与「我→敌」连线
    #   完全反向），右栏标红成「背对敌人」，但游戏里人明明面朝对手。
    #   hb.dir 是内存里的 KHTransform.m_direction（10.9 Hz 直读），
    #   实测语义已定：dir=+1 → 面朝 +x（屏幕右），dir=−1 → 面朝 −x。
    #   DIR_UV8 里下标 2 = (1,0) 东、下标 6 = (−1,0) 西，正好对应。
    #   采集在跑时仍用 move_N 覆盖（那是决策层的移动意图，比朝向更细）。
    face = _ST.get("last_move")
    face_src = "jsonl"
    if _hb_ok:
        _d = (_hb.get("self") or {}).get("dir")
        if _d in (1, -1):
            face = 2 if _d > 0 else 6
            face_src = "hb.dir"
    # jsonl 的 move_N 只在 hb 不新鲜时兜底 —— 采集停着时 recent 里全是
    #   旧行，让它盖掉实时 dir 等于又回到「永远不动」。
    if not _hb_ok and rec and rec.get("act"):
        nm = rec["act"]
        if nm.startswith("move_"):
            try:
                mv = int(nm.split("_")[1])
                if 0 <= mv <= 7:
                    _ST["last_move"] = mv
                    face = mv
                    face_src = "jsonl"
            except Exception:
                pass

    # 面向判定：face 方向基与「我→敌」连线的点积；≥0.92 = 正面对敌
    # （autoplay.dir_facing 的口径）。
    dot = None
    if self_p and opp_p and face is not None:
        dx = opp_p[0] - self_p[0]
        dy = opp_p[1] - self_p[1]
        L = (dx * dx + dy * dy) ** 0.5
        if L > 1e-6:
            bu, bv = DIR_UV8[face]
            dot = round((dx * bu + dy * bv) / L, 3)

    # 距离优先级：hb（32 Hz 直读） → 采集最近一行 → live_state
    dist = None
    if _hb_ok and _hb.get("dist") is not None:
        try:
            dist = round(float(_hb["dist"]), 3)
        except Exception:
            dist = None
    if dist is None and rec and rec.get("dist") is not None:
        dist = rec["dist"]
    if dist is None and live.get("dist") is not None:
        dist = live.get("dist")

    _o2 = _orb2_brief()
    _o2v = _o2 if (_o2 and _o2.get("ok") and _o2.get("fresh")) else None

    return {
        # hb 新鲜（<2 s）时即使采集停着也不算 stale —— hb 是 32 Hz 真值，
        # 比 live_state.json 的「每 5 拍写一次」更贴近当下。
        "stale": (not _hb_ok) and (age is None or age > 30),
        "age": age,
        # pid 也按同一优先级：hb 新鲜＝那是当前进程，live_state 里的可能
        # 是上一次会话残留（实测 7659 vs 29888）。
        "pid": (_hb.get("pid") if _hb_ok else None) or live.get("pid"),
        "hb_age": _hb_age,
        "hb_ok": _hb_ok,
        "self": self_p, "opp": opp_p,
        "hself": live.get("hself"), "hopp": live.get("hopp"),
        # ★ 2026-11-16：血量真值优先来自 hb（hb_live 批量读内存），
    #   live_state.json 只在 hb 不新鲜时兜底 —— 它是采集期旁路文件，采集
    #   一停就永久停在几十小时前的快照上，拿它当血量会让面板显示 7.3%
    #   而游戏里是满血。
    "hp_self": (round(float(((_hb.get("hp") or {}).get("self_ratio"))), 4)
                if _hb_ok and ((_hb.get("hp") or {}).get("self_ratio") is not None)
                else live.get("hp_self")),
    "hp_opp": (round(float(((_hb.get("hp") or {}).get("opp_ratio"))), 4)
               if _hb_ok and ((_hb.get("hp") or {}).get("opp_ratio") is not None)
               else live.get("hp_opp")),
    "hp_src": ("hb" if (_hb_ok and ((_hb.get("hp") or {}).get("self_ratio") is not None))
               else "live_state"),
        "dist": dist,
        "face": face,
        "face_src": face_src,
        "face_dot": dot,
        # ★ 2026-12-08：双方忍者名（hb 的 resID → models/ninja_official.json）。
        "name_self": ninja_name(((_hb.get("self") or {}).get("resID"))
                                if _hb_ok else live.get("resID_self")),
        "name_opp": ninja_name(((_hb.get("opp") or {}).get("resID"))
                               if _hb_ok else live.get("resID_opp")),
        "resid_self": ((_hb.get("self") or {}).get("resID") if _hb_ok else None),
        "resid_opp": ((_hb.get("opp") or {}).get("resID") if _hb_ok else None),
        # ★ 2026-12-10：奥义点改走像素（runtime/orb_live.py → models/live_orb.json）。
        #   内存路线全部证否：AttributeInfo.mp 恒 0、actor/pm/ai 各 0x800 差分
        #   无变化、1088 个二级指针对象扫描无命中、orb_field.json 是旧 pid 残留。
        #   像素判据（蓝通道均值 >150）四态实验可区分，双方都读得到。
        "orbs_self": (_o2v.get("self") if _o2v else None),
        "orbs_opp": (_o2v.get("opp") if _o2v else None),
        "orbs_src": ("pixel" if _o2v else None),
        "orbs_age": (_o2v.get("age") if _o2v else None),
        "orbs_bits": (_o2v.get("self_bits") if _o2v else None),
        "orbs_bits_opp": (_o2v.get("opp_bits") if _o2v else None),
        "act": rec.get("act") if rec else None,
        "bc": rec.get("bc") if rec else None,
        "why": rec.get("why") if rec else None,
        "dmg": rec.get("dmg") if rec else None,
        "ep": rec.get("ep") if rec else None,
    }


# ───────────────────────────────────────────────────────────────── 网页
# ── 快路径（/api/live）：只读两张旁路表 + 算一次 arena ───────────────
# build_state() 里 40 ms 花在 datasets()（glob 数据集目录 + 8 个 json +
# 跨 seed 汇总），那是「几秒才变一次」的东西；54 ms 花在 track()（增量读
# jsonl）。这两项对「决斗场图多久动一次」毫无帮助，却把整包推到 130 ms。
# 快路径把它们全部跳过：只读 live_hitbox.json（14 Hz 直读内存）+
# live_state.json + arena_view()，实测 3~6 ms。
def _live_brief(lv, hb=None):
    """live_state.json 的「面板要用的那一半」，hb 新鲜时用 hb 的坐标顶掉。

    ★ 位置口径必须和 health()["live"] 一致：drawMap 读 self/opp 的
      [0]（世界 x）和 [2]（纵深 z），以及 dep_self/dep_opp（= z·√2）。
      hb 的 pos 也是 `[x, 离地高度h, 纵深z]`，同一套约定，可直接互换。
    """
    out = {
        "age": _age(os.path.join(MODELS, "live_state.json")),
        "pid": lv.get("pid"),
        "hp_self": lv.get("hp_self"),
        "hp_opp": lv.get("hp_opp"),
        "orbs": lv.get("orbs_self"),
        "orbs_opp": lv.get("orbs_opp"),
        "dist": lv.get("dist"),
        "aname": lv.get("aname"),
        "self": lv.get("self"),
        "opp": lv.get("opp"),
        "dep_self": lv.get("dep_self"),
        "dep_opp": lv.get("dep_opp"),
        "hself": lv.get("hself"),
        "hopp": lv.get("hopp"),
        "cd": lv.get("cd") or {},
    }
    if hb:
        for side, key in (("self", "self"), ("opp", "opp")):
            p = (hb.get(side) or {}).get("pos")
            if p and len(p) >= 3:
                out[key] = list(p)
                out["dep_" + key] = float(p[2]) * SQ2
                out["h" + key] = float(p[1])
        out["dist"] = hb.get("dist")
        out["pid"] = hb.get("pid") or out["pid"]
        # ★ 血量/奥义点：hb_live 是唯一设备读者，它读的是活体（13 Hz）；
        #   live_state.json 只在 autoplay 采集期写，面板常常拿到十几小时前的值。
        _hp = hb.get("hp") or {}
        if _hp.get("ok"):
            out["hp_self"] = _hp.get("self_ratio")
            out["hp_opp"] = _hp.get("opp_ratio")
            out["hp_src"] = _hp.get("src")
        # ★ 2026-12-10：hb 的 orbs 一路作废 —— orb_field.json 的地址是按旧 pid
        #   扫的，pid 一变就读回毒值；而且它只覆盖我方。改由 orb_live.py 像素读。
        _orb = hb.get("orbs") or {}
        if _orb.get("ok") and _orb.get("self") is not None:
            out["orbs_hbmem"] = _orb.get("self")   # 仅留档对比，前端不显示
    # 奥义点：像素读数（双方都有），干净的新鲜才用
    _o2 = _orb2_brief()
    if _o2 and _o2.get("ok") and _o2.get("fresh"):
        out["orbs"] = _o2.get("self")
        out["orbs_opp"] = _o2.get("opp")
        out["orbs_src"] = "pixel"
        out["orbs2"] = _o2
    return out


def _cd_num(v):
    """CD 字段可能是 null / NaN / inf —— 一律回 None，让前端显示「—」。"""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    if v != v or v == float("inf") or v == float("-inf"):
        return None
    return float(v)


CD2_SLOTS = ("skill1", "skill2", "skill3", "sub", "summon", "scroll", "attack")


def _orb2_brief():
    """奥义点（像素）—— runtime/orb_live.py 每 0.5 s 写 models/live_orb.json。

    ★ 2026-12-10：奥义点**内存路线全部失败**（AttributeInfo.mp 恒 0；
      actor/PlayerModel/AttributeInfo 各 0x800 差分、1088 个二级指针对象扫描
      都没有随点数变化的 int32；models/orb_field.json 是 pid 11750 那局的残留）。
      改用像素读数：抓 y 120..205 一条横带，4 颗图标各取 23x23 方块，
      **蓝通道均值 > 150 = 点亮**（我方紫三角 / 敌方菱形共用同一阈值）。
      四态实验（2→3→4 点 / 复位）已验证可区分，详见 runtime/orb_px.py 注释。

    返回 None 表示这一路没在跑（orb_live.py 没启动或抓帧失败），
    前端据此显示「—」而不是猜一个数字。
    """
    p = os.path.join(MODELS, "live_orb.json")
    d = _jload(p) or {}
    if not d:
        return None
    a = _age(p)
    ok = bool(d.get("ok"))
    # 2 Hz 写盘 → 3 s 还算新鲜；超时就标 stale，数字仍给（人眼能判断）
    fresh = ok and a is not None and a <= 3.0
    return {"ok": ok, "fresh": fresh, "age": a, "t": d.get("t"),
            "self": d.get("self"), "opp": d.get("opp"),
            "self_bits": d.get("self_bits"), "opp_bits": d.get("opp_bits"),
            "self_b": d.get("self_b"), "opp_b": d.get("opp_b"),
            "src": "pixel", "err": d.get("err")}


def _cd2_brief(hb_pid=None):
    """游戏本体 CD 真值 —— 独立进程写 models/live_cd.json，面板只读文件。

    与 live.cd 的区别：那是 autoplay 决策层自己数的计时器（无尽火力
    COOLDOWN_INF 下根本没有真 CD），这里是识别出来的真实冷却。
    remain / total 都可能为 null，一律照传 None，前端显示「—」，
    绝不拿 0 或默认值兜底（那是被否掉的假真值）。

    ★ 2026-11-16：pid 对齐是真值可用的**必要条件**。
      live_cd.json 是 cd_live.py 在它自己那次会话里挖到的 pid（实测 2165），
      和 hb_live.py 现在读的 pid（实测 2164）不是同一个进程 —— 说明 cd_live
      那一路盯的是上一次进训练场的那个游戏进程，它认出来的冷却与现在屏幕上的
      不是同一局。这时候照常渲染数字 = 拿旧局的数冒充实时，必须显式置过期。
      三个字段分开给：pid / hb_pid / pid_ok，前端才说得清「为什么过期」。
    """
    p = os.path.join(MODELS, "live_cd.json")
    d = _jload(p) or {}

    def _pack(raw):
        out = {}
        for k in CD2_SLOTS:
            s = raw.get(k)
            if not isinstance(s, dict):
                out[k] = None
                continue
            out[k] = {
                "remain": _cd_num(s.get("remain")),
                "total": _cd_num(s.get("total")),
                "src": s.get("src"),
                "digits": s.get("digits"),
            }
        return out

    slots = _pack(d.get("slots") or {})
    # ★ 2026-12-10：cd_mem.py 从内存直读双方 CD，额外给 slots_opp。
    #   老数据（cd_live.py 的视觉估算）没有这个字段 → None，前端显示「无对手数据」。
    slots_opp = _pack(d.get("slots_opp") or {}) if d.get("slots_opp") else None
    _pid = d.get("pid")
    _hbpid = hb_pid
    # 任一侧没 pid 就无法判定 —— 给 None（前端按"不知道"处理，不当作匹配）
    _age_s = _age(p)
    if _pid is None:
        _pid_ok = None
    elif _hbpid is None:
        # ★ 2026-12-10：hb_live.py 没在跑时 live_hitbox.json 里没有 pid，
        #   但 live_cd.json 的写入方（cd_mem.py）是**同一个游戏进程**且 10 Hz 刷新。
        #   只要文件还在 3 s 内写过，就说明那一侧的进程活着 → 视为对齐。
        #   否则面板会因为「没开 hb_live」而把正确的 CD 整片置灰。
        _pid_ok = (True if (_age_s is not None and _age_s <= 3.0) else None)
    else:
        try:
            _pid_ok = int(_pid) == int(_hbpid)
        except Exception:
            _pid_ok = None
    return {
        "ok": bool(d.get("t")) and bool(d.get("ok")),
        "present": bool(d),
        "age": _age_s,
        "pid": _pid,
        "hb_pid": _hbpid,
        "pid_ok": _pid_ok,
        "hz": _cd_num(d.get("hz")),
        "src": d.get("src"),
        "t": d.get("t"),
        "slots": slots,
        "slots_opp": slots_opp,
        "clip": d.get("clip") or {},
        "why": d.get("why") or [],
    }


def live_min():
    _t_start = time.perf_counter()
    hb = _jload(os.path.join(MODELS, "live_hitbox.json")) or {}
    hb_age = _age(os.path.join(MODELS, "live_hitbox.json"))
    lv = _jload(os.path.join(MODELS, "live_state.json")) or {}
    _now = time.time()
    # ★ 2026-11-16：把「数据本身的时间戳」透出给前端。
    #   之前前端只能拿 hb.age（服务端算的 mtime 差，0.1 s 量化）当新鲜度，
    #   量不出「这条数据到浏览器共走了多久」。hb.t 是 hb_live.py 写盘那一刻
    #   的时间，浏览器用 Date.now()/1000 - hb.t 就是端到端数据年龄。
    #   skew = 服务端 now − hb.t，用它可以把两端时钟偏差扣掉。
    return {
        "ts": time.strftime("%H:%M:%S"),
        "t0": round(_now, 3),
        "build": _BUILD,
        "hb": {
            "ok": bool(hb.get("t")) and bool(hb.get("ok")),
            "age": hb_age,
            "t": hb.get("t"),
            "skew": (round(_now - float(hb["t"]), 3)
                     if isinstance(hb.get("t"), (int, float)) else None),
            "pid": hb.get("pid"),
            "hz": hb.get("hz"),
            "dist": hb.get("dist"),
            "self": hb.get("self"),
            "opp": hb.get("opp"),
            "hit": hb.get("hit") or {},
            "gap": hb.get("gap") or {},
            "vol": hb.get("vol") or {},
            "why": hb.get("why") or [],
            # ★ 2026-11-16 缺口二：道具/飞行物的攻击框原来**根本没透传**。
            #   live_hitbox.json 里 items[*].atk 是有的（item_live 按框表合成），
            #   但 live_min() 只挑 self/opp/hit/gap/vol/why，items 被丢掉，
            #   前端连数据都看不到，自然也画不出来。老板报的「有攻击判定的
            #   飞行物/特效没有判定框」一半原因在这里（另一半是 drawArena 不画）。
            #   items_fresh=False 表示这一拍的道具数据是超时退回上一拍的（见
            #   hit_live.py:836），前端据此在提示里注明「道具数据落后一拍」。
            "items": hb.get("items") or [],
            "items_fresh": hb.get("items_fresh"),
            "item_hit": hb.get("item_hit") or {},
            # ★ 2026-12-08：orbs / hp 原来**没透传**，于是 _live_brief() 里
            #   `_orb = hb.get("orbs")` 恒为空字典、那段兜底永不执行，
            #   面板上的「奥义点 / 对手奥义」永远是 live_state.json 里上一局
            #   的旧值（实测 19 天前那局的 4/4）。hb 原件里这两个字段明明有。
            "orbs": hb.get("orbs") or {},
            "hp": hb.get("hp") or {},
        },
        "live": _live_brief(lv, hb if (hb_age is not None and hb_age < 2.0
                                       and hb.get("ok")) else None),
        "arena": arena_view(),
        # ★ 2026-12-10：同上（见 health() 里 _hbpid_for_cd 的说明）——
        #   hb 不新鲜就别拿它那份死进程 pid 当基准，否则 CD 会被误判失配。
        "cd2": _cd2_brief(hb.get("pid") if (hb_age is not None and hb_age <= 5.0) else None),
        # ★ 2026-12-10：奥义点走像素（memory 路线已全线证否），见 _orb2_brief
        "orb2": _orb2_brief(),
        # 服务端自测：这一拍在进程内花了多久（前端可据此判断卡在哪一侧）
        "cost": {"srv_ms": round((time.perf_counter() - _t_start) * 1000.0, 2),
                 "jc": dict(_JC)},
    }


PAGE = r"""<!doctype html><html lang="zh"><head><meta charset="utf-8">
<title>火影 AI 训练监控</title>
<style>
:root{--bg:#0d1117;--pa:#161b22;--bd:#30363d;--fg:#c9d1d9;--dim:#8b949e;
--ok:#3fb950;--warn:#d29922;--bad:#f85149;--acc:#58a6ff;--vio:#bc8cff}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--fg);
 font:13px/1.5 ui-monospace,SFMono-Regular,Consolas,monospace}
header{display:flex;align-items:center;gap:14px;padding:10px 16px;
 background:var(--pa);border-bottom:1px solid var(--bd);position:sticky;top:0;z-index:9}
h1{font-size:15px;margin:0;font-weight:600;letter-spacing:.5px}
#file{color:var(--dim);font-size:12px}
/* ★ 2026-12-08（用户 m04998「延迟数字跳动带动其他字符移动」）：
   病根是三个位置的文本长度每帧变化 —— 标题栏 #ts（"正常"/"刷新中"）、
   战场卡 h2 里的 #arSub（pid/年龄/端到端/服务端延迟）与 #livesub（两种文案差一倍）。
   它们都在 flex 行里，谁变长就把邻居挤走。
   修法两条：① 数字一律等宽（tabular-nums）+ 给每个数字槽固定 ch 宽度，
   这样 0 / 12 / 100 占同样宽；② 副标题块 margin-left:auto 靠右 + 各自 min-width，
   变化只在自己格子里发生。 */
#ts{min-width:160px;text-align:right;white-space:nowrap;
 font-variant-numeric:tabular-nums;font-feature-settings:"tnum" 1}
.hsub{display:flex;gap:10px;margin-left:auto;align-items:baseline;flex:none}
#arSub,#livesub{white-space:nowrap;font-variant-numeric:tabular-nums;
 font-feature-settings:"tnum" 1;text-align:right;overflow:hidden}
#arSub{width:330px}
#livesub{width:215px}
/* 预格式化数字槽：等宽字体 + white-space:pre，让 0 / 12 / 100 占同样宽。
   只靠 tabular-nums 不够 —— 那是「同位数等宽」，位数变了照样挤动邻居。 */
.nvp{white-space:pre;-webkit-text-size-adjust:none}
.tag.w{display:inline-block;min-width:34px;text-align:center}
#dot{width:9px;height:9px;border-radius:50%;background:var(--bad);flex:none}
#dot.on{background:var(--ok);box-shadow:0 0 8px var(--ok)}
main{display:grid;grid-template-columns:repeat(12,1fr);gap:10px;padding:12px}
section{background:var(--pa);border:1px solid var(--bd);border-radius:8px;padding:10px 12px}
section>h2{font-size:12px;margin:0 0 8px;color:var(--dim);font-weight:600;
 text-transform:uppercase;letter-spacing:.8px;display:flex;justify-content:space-between}
.c3{grid-column:span 3}.c4{grid-column:span 4}.c6{grid-column:span 6}
.c8{grid-column:span 8}.c12{grid-column:span 12}
.big{font-size:26px;font-weight:700;line-height:1.1}
.unit{font-size:12px;color:var(--dim);font-weight:400}
.row{display:flex;justify-content:space-between;padding:2px 0}
.k{color:var(--dim)}
.ok{color:var(--ok)}.warn{color:var(--warn)}.bad{color:var(--bad)}
.acc{color:var(--acc)}.vio{color:var(--vio)}
table{width:100%;border-collapse:collapse;font-size:12px}
th{text-align:left;color:var(--dim);font-weight:500;padding:3px 6px;
 border-bottom:1px solid var(--bd);position:sticky;top:0;background:var(--pa)}
td{padding:2px 6px;border-bottom:1px solid #21262d}
tr:last-child td{border-bottom:none}
/* 实时对局：血条 + 双行指标 + CD 网格 */
.lvbar{display:grid;grid-template-columns:38px 1fr 62px;align-items:center;
 gap:8px;margin:4px 0}
.lvbar>span{color:var(--dim);font-size:12px}
/* ★ 2026-12-08：忍者名单独一行 —— 塞进 .lvbar 第一列（38px）会被挤成竖排
   （实测「宇智波佐助[侠隐江湖]」一个字符一行，血条被压成一条）。 */
.lvnm{font-size:12px;color:var(--dim);margin-top:6px;white-space:nowrap;
 overflow:hidden;text-overflow:ellipsis;max-width:100%}
.lvnm b{color:var(--fg);font-size:12.5px}
.lvbar>i{display:block;height:12px;border-radius:3px;background:#21262d;
 overflow:hidden;position:relative}
.lvbar>i::after{content:'';position:absolute;left:0;top:0;bottom:0;width:var(--w,0%);
 background:var(--acc);transition:width .25s linear}
#lvo>i::after{background:var(--bad)}
.lvbar>i.low::after{background:var(--warn)}
.lvbar>b{text-align:right;font-variant-numeric:tabular-nums}
.lvrow{display:grid;grid-template-columns:repeat(4,1fr);gap:6px;
 margin:8px 0 4px;padding:6px 0;border-top:1px solid #21262d;
 border-bottom:1px solid #21262d}
.lvrow>div{display:flex;flex-direction:column;gap:1px}
.lvrow .k{font-size:11px}
.lvrow b{font-size:15px;font-variant-numeric:tabular-nums}
.cdgrid{display:grid;grid-template-columns:repeat(4,1fr);gap:4px 8px;margin-top:4px}
.cdgrid>div{display:flex;justify-content:space-between;font-size:12px;
 padding:1px 4px;border-radius:3px;background:#0f141a}
.cdgrid .cd0{color:var(--ok)}
/* ★ 2026-12-08：右栏 CD 改为优先渲染真值（cd2），格内会多一个来源角标 */
.cdgrid .s{font-size:9px;color:var(--dim);letter-spacing:.2px}
.cdgrid .s.sst{color:var(--acc)}
.cdgrid .s.svi{color:var(--vio)}
.cdgrid .s.snd{color:var(--dim)}
.cdgrid .cdx{color:var(--warn)}
.cdgrid .cdv{color:var(--vio)}
.cd2grid{display:grid;grid-template-columns:repeat(7,1fr);gap:3px;margin-top:2px}
.cd2grid>div{display:flex;flex-direction:column;align-items:center;gap:0;
 padding:2px 1px;border-radius:3px;background:#0f141a}
.cd2grid .k{font-size:10px;color:var(--dim)}
.cd2grid b{font-size:13px;font-variant-numeric:tabular-nums}
.cd2grid .cd0{color:var(--ok)}
.cd2grid .cdx{color:var(--warn)}
.cd2grid .cdn{color:var(--dim)}
.cd2grid .v{display:flex;align-items:baseline;gap:1px}
.cd2grid .t{font-size:9px;color:var(--dim)}
.cd2grid i.cd2b{display:block;width:100%;height:3px;border-radius:2px;background:#21262d;overflow:hidden;margin:1px 0}
.cd2grid i.cd2b>u{display:block;height:100%;background:var(--acc)}
.cd2grid .s{font-size:9px;letter-spacing:.2px}
.cd2grid .s.sst{color:var(--acc)}
.cd2grid .s.svi{color:var(--vio)}
.cd2grid .s.snd{color:var(--dim)}
/* ★ 2026-11-12 深夜（用户反馈「血量和位置又没变化，和实战对不上」）：
   那次不是读错，是**数据源陈旧** —— 最后一次采集在 19:38 就结束了，
   面板还在显示那份 4 分钟前的快照，而界面上只有一个小小的 `4min` 灰标签，
   很容易被当成实时值。这里补三样东西：
     1) 数据源过期（>STALE_SEC）时在卡片顶部插一条红色横幅，写明「不是实时」；
     2) 整块卡片降透明度 + 加虚线边框，视觉上一眼能看出是陈旧数据；
     3) 过期时把血量/距离/CD 数字换成 `—`，避免被当成本局真实值引用。
   STALE_SEC 取 30 秒：autoplay 每 5 拍（0.5 s）写一次，正常间隔 <1 s，
   30 秒足够容一次重连/重启；但比「采集完全停止」短得多。 */
.stale{background:rgba(248,81,73,.14);border:1px solid var(--bad);
  border-radius:5px;padding:6px 9px;margin-bottom:8px;font-size:12px;
  line-height:1.5;color:#ffb4ae}
.stale code{background:rgba(0,0,0,.35);padding:0 3px;border-radius:2px}
#secLive.staleOn{border:1px dashed var(--bad)}
#secLive.staleOn .lvbar,#secLive.staleOn .lvrow,#secLive.staleOn .cdgrid,
#secLive.staleOn .lvnm,#secLive.staleOn .lvpanel{opacity:.42;filter:grayscale(.65)}
#secLive.staleOn h2{color:var(--bad)}
.bar{height:6px;border-radius:3px;background:#21262d;overflow:hidden;margin-top:3px}
.bar>i{display:block;height:100%;background:var(--acc)}
.bar.g>i{background:var(--ok)}.bar.w>i{background:var(--warn)}.bar.r>i{background:var(--bad)}
.scroll{max-height:260px;overflow:auto}
.tag{display:inline-block;padding:1px 6px;border-radius:9px;font-size:11px;
 border:1px solid var(--bd)}
.tag.ok{color:var(--ok);border-color:#238636}
.tag.bad{color:var(--bad);border-color:#8b2c2c}
.tag.warn{color:var(--warn);border-color:#8a6d1f}
.mini{color:var(--dim);font-size:11px}
code{color:var(--vio);font-size:11px}
</style></head><body>
<header>
  <div id="dot"></div>
  <h1>火影 AI 训练监控</h1>
  <div id="file">—</div>
  <div style="margin-left:auto" id="ts" class="mini"></div>
</header>
<main>
  <section class="c3"><h2>采集进度</h2>
    <div class="big" id="ep">—</div>
    <div class="mini" id="epsub">—</div>
  </section>
  <section class="c3"><h2>总步数</h2>
    <div class="big" id="rows">—</div>
    <div class="mini" id="rowsub">—</div>
  </section>
  <section class="c3"><h2>出招率</h2>
    <div class="big" id="atkr">—</div>
    <div class="bar"><i id="atkbar" style="width:0"></i></div>
    <div class="mini" id="atksub">—</div>
  </section>
  <section class="c3"><h2>累计伤害 / 命中</h2>
    <div class="big" id="dmg">—</div>
    <div class="mini" id="dmgsub">—</div>
  </section>

  <section class="c4"><h2>每局</h2><div class="scroll"><table id="eps"></table></div></section>
  <section class="c4"><h2>逐招命中（严格口径）</h2>
    <div class="scroll"><table id="skl"></table></div></section>
  <section class="c4"><h2>动作分布</h2>
    <div class="scroll"><table id="acts"></table></div></section>

  <section class="c6"><h2>缓存表健康度 <span class="mini">必需表：pid 对齐当前进程即可，与写盘时间无关</span></h2>
    <table id="hl"></table></section>

  <!-- ★ 2026-11-16（用户 m31912）：三块合成一块「实时决斗场」─────────
       原来「实时对局」(数字) / 「双方实时位置」(俯视图) / 「AI 眼中的决斗场」
       (俯视图 + 框) 讲的是同一件事，同一份数据画三遍。现在：
         左 = 唯一一张平面战场图（俯视 x–地面纵深），叠判定框 + 轨迹 + 朝向
         右 = 原来「实时对局」的全部数字 + CD 网格
       高度信息平面图表达不了，所以 x–h 侧视判定框图（下一节）保留。      -->
  <section class="c12" id="secArena"><h2><span>实时决斗场 · AI 眼中的战场</span>
      <span class="hsub"><span class="mini" id="arSub"></span><span class="mini" id="livesub"></span></span></h2>
    <div id="arStale" class="stale" style="display:none"></div>
    <div id="staleBanner" class="stale" style="display:none"></div>
    <div style="display:grid;grid-template-columns:minmax(340px,1fr) 320px;gap:12px">
      <div>
        <svg id="arSvg" viewBox="0 0 480 300" preserveAspectRatio="xMidYMid meet"
             style="width:100%;height:300px;display:block;background:#0b0f14;
                    border:1px solid var(--bd);border-radius:6px">
          <defs>
            <marker id="ar" viewBox="0 0 10 10" refX="8" refY="5"
                    markerWidth="5" markerHeight="5" orient="auto">
              <path d="M0,0 L10,5 L0,10 z" fill="var(--dim)"/>
            </marker>
          </defs>
          <!-- 场地：x ∈ [-7.75, 7.75] 全宽，纵深 v ∈ [-4.2, -0.5] -->
          <g id="arGrid"></g>
          <!-- 判定框层（受击框 / 攻击框），网格之上、角色点之下 -->
          <g id="arBox"></g>
          <!-- 轨迹层已删（2026-11-16 用户要求不画运动轨迹） -->
          <!-- 对手 2.2 身位射程参考（★ 必须是 polygon：渲染侧用 setAttribute('points')
               写逐点投影的贴地椭圆，circle 元素不吃 points 会一直停在 (0,0)） -->
          <polygon id="arRing" points="" fill="none" stroke="var(--warn)"
                   stroke-width="1" stroke-dasharray="4 3" opacity=".6"/>
          <!-- 我→敌攻击走廊 -->
          <line id="arLink" x1="0" y1="0" x2="0" y2="0" stroke="var(--dim)"
                stroke-width="1" stroke-dasharray="3 3" marker-end="url(#ar)"/>
          <!-- 朝向箭头：AI 本拍的移动意图（八向） -->
          <g id="arArrow" opacity="0">
            <line x1="0" y1="0" x2="0" y2="0" stroke="var(--ok)" stroke-width="2.5"/>
            <polygon points="0,0 0,0 0,0" fill="var(--ok)"/>
          </g>
          <circle id="arS" r="8" fill="var(--acc)" stroke="#0b0f14" stroke-width="1.5"/>
          <circle id="arO" r="8" fill="var(--bad)" stroke="#0b0f14" stroke-width="1.5"/>
          <text id="arSl" font-size="11" fill="var(--acc)" font-weight="600">我</text>
          <text id="arOl" font-size="11" fill="var(--bad)" font-weight="600">敌</text>
          <!-- ★ 2026-12-08：忍者名（resID → 中文名），画在「我/敌」下面 -->
          <text id="arSnm" font-size="9.5" fill="var(--acc)" opacity=".9"></text>
          <text id="arOnm" font-size="9.5" fill="var(--bad)" opacity=".9"></text>
          <text id="arWarn" x="8" y="16" font-size="11" fill="var(--bad)"></text>
        </svg>
        <div class="mini" style="margin-top:4px">
          <span style="color:#4ea1ff">■</span> 我方受击框　
          <span style="color:#ff9f45">■</span> 对手受击框　
          <span style="color:#ff4d4f">■</span> 攻击框（判定帧）　
          <span style="color:#ff2d55">▨</span> 道具/飞行物攻击框（虚线，标注归属·resID）　
          · 蓝点=我方 · 红点=对手 · 绿箭头=本拍移动意图 · 黄虚圈=对手 2.2 身位 ·
          横轴 = 世界 x（实测饱和 ±7.75）· 纵轴 = <b>地面纵深 z·√2</b>（不含跳跃高度）。
          坐标模型 <code>y = z + √2·h</code>，所以画图绝不能用 y。
          <br>这块就是模型「看到」的世界 —— 同一份数据既驱动决策，也画在这里。
          框来自 <code>box_tables</code> 逐帧真值 + 实时帧号/坐标/朝向合成
          （训练场读不到 <code>KHColliderCom</code>）。高度看下一节侧视图。
        </div>
      </div>
      <div>
        <div class="lvnm" id="lnmS">我方</div>
        <div class="lvbar"><span>血量</span><i id="lhsBar"></i><b id="lhs">—</b></div>
        <div class="lvnm" id="lnmO">对手</div>
        <div class="lvbar"><span>血量</span><i id="lhoBar"></i><b id="lho">—</b></div>
        <div class="lvrow">
          <div><span class="k">奥义点</span><b id="lorb">—</b></div>
          <div><span class="k">对手奥义</span><b id="lorbo">—</b></div>
          <div><span class="k">距离</span><b id="ldist">—</b></div>
          <div><span class="k">本拍动作</span><b id="lact">—</b></div>
        </div>
        <div class="lvrow">
          <div><span class="k">我方 x/纵深</span><b id="arPosS">—</b></div>
          <div><span class="k">对手 x/纵深</span><b id="arPosO">—</b></div>
          <div><span class="k">命中 我→敌</span><b id="arHitS">—</b></div>
          <div><span class="k">命中 敌→我</span><b id="arHitO">—</b></div>
        </div>
        <div class="row"><span class="k">朝向（移动意图）</span><b id="arFace">—</b></div>
        <div class="row"><span class="k">面向对敌（dot）</span><b id="arDot">—</b></div>
        <div class="row"><span class="k">BC 建议</span><b id="arBC">—</b></div>
        <div class="row"><span class="k">决策原因 why</span><b id="arWhy">—</b></div>
        <div class="row"><span class="k">本拍伤害</span><b id="arDmg">—</b></div>
        <div class="mini" style="margin-top:8px" id="lcdCap">技能 CD（秒，0 = 可用）</div>
        <div id="lcd" class="cdgrid"></div>
        <div class="mini" style="margin-top:6px" id="lcdCapO">对手 CD</div>
        <div id="lcdO" class="cdgrid"></div>
        <div class="mini" style="margin-top:6px">
          血量/奥义/判定框来自 <code>models/live_hitbox.json</code>（<code>hb_live.py</code>
          定时直读内存，走 <b>carve 通道 tcp:9705</b>，与 autoplay 采集用的 9703
          <b>并行、互不抢 socket</b>）· 深度字段缺失时才退回
          <code>live_state.json</code>（autoplay 采集期才写）·
          CD 默认取游戏真值（<code>models/live_cd.json</code>）；<code>cd_live.py</code> 没在跑时退回决策层计时器，标题会注明。
        </div>
      </div>
    </div>
  </section>

  <section class="c12" id="secHb"><h2>判定框 · x–h 侧视
      <span class="mini">横=世界 x，竖=离地高度 h；框来自 box_tables 逐帧真值</span></h2>
    <div style="display:grid;grid-template-columns:minmax(320px,1fr) 300px;gap:12px">
      <div>
        <svg id="hbXH" viewBox="0 0 400 220" preserveAspectRatio="xMidYMid meet"
             style="width:100%;height:220px;display:block;background:#0b0f14;
                    border:1px solid var(--bd);border-radius:6px">
          <g id="hbXHg"></g>
          <g id="hbXHbox"></g>
        </svg>
        <div class="mini" style="margin-top:4px">
          <span style="color:#4ea1ff">■</span> 我方受击框　
          <span style="color:#ff9f45">■</span> 对手受击框　
          <span style="color:#ff4d4f">■</span> 攻击框（判定帧）　
          <span style="color:#ff2d55">▨</span> 道具/飞行物攻击框（虚线）　
          虚地面线 = h 0。数据 <code>models/live_hitbox.json</code>（<code>hb_live.py --conn carve</code> 写）
        </div>
      </div>
      <div>
        <div class="row"><span class="k">我方 clip / 帧</span><b id="hbSa">—</b></div>
        <div class="row"><span class="k">对手 clip / 帧</span><b id="hbOa">—</b></div>
        <div class="row"><span class="k">命中预测 我→敌 / 敌→我</span><b id="hbHit">—</b></div>
        <div class="row"><span class="k">间距 我→敌 (x,z)</span><b id="hbGapXZ">—</b></div>
        <div class="row"><span class="k">相交体积 我→敌 / 敌→我</span><b id="hbVol">—</b></div>
        <div class="row"><span class="k">数据源 / 频率</span><b id="hbSrc">—</b></div>
        <div class="mini" style="margin-top:6px">
          框 6 分量 = (中心x, 中心h, 中心z, 全长x, 全长h, 全长z)，世界坐标。
          读不到 <code>KHColliderCom</code>（训练场 <code>m_attackBoxes</code> 恒空）→
          用「静态逐帧框表 + 实时帧号/坐标/朝向」合成。
        </div>
      </div>
    </div>
  </section>

  <section class="c12" id="secCd2"><h2>技能 CD 真值 · 游戏本体
      <span class="mini">独立进程写 <code>models/live_cd.json</code>，面板只读文件，零设备连接</span></h2>
    <div id="cd2Banner" class="stale" style="display:none"></div>
    <div id="cd2grid" class="cd2grid"></div>
    <div class="mini" style="margin-top:6px">
      <b>真值</b>= 从游戏画面识别出的真实冷却；上面「实时决斗场」右栏的 CD 网格是 autoplay
      决策层计时器（无尽火力模式没有真 CD），两套并列只作对照。
      读不到的槽显示 <b>&mdash;</b>，<b>不</b>拿 0 或默认值兜底。
      <br><b>剩余秒数怎么来的</b>：<span class="s sst">static</span> = 总冷却查
      <code>models/ninja_&lt;resID&gt;.json</code> 命中，剩余量按技能图标上<b>灰色遮罩的面积比例</b>估算
      （<code>remain = total × gray</code>，见 <code>runtime/cd_live.py:612</code>）——
      本机没有数字 OCR 模型（<code>models/cd_digit_model.json</code> 不存在），
      所以它是「按罩子面积折算」而不是逐字识别，误差在半秒量级。
      数据源 / 频率 <b id="cd2src">&mdash;</b> · 新鲜度 <b id="cd2age">&mdash;</b>
      <br>格内小字 = 该槽判定来源：<span class="s sst">static</span> 查表命中 · <span class="s svi">vision</span> 视觉直读 · <span class="s snd">none</span> 没有真值 · 细条 = 剩余/总冷却
    </div>
  </section>

  <section class="c12" id="secFeed"><h2>对局信息流
      <span class="mini">我方=实测 · 对手=推断</span></h2>
    <div id="fdStale" class="stale" style="display:none"></div>
    <div style="display:grid;grid-template-columns:1fr 1fr;gap:12px">
      <div>
        <div class="mini" style="margin-bottom:6px"><b style="color:var(--acc)">我方动作（AI 实际做了什么）</b> —— 实测，来自决策日志</div>
        <div class="scroll" style="max-height:240px"><table id="fdMe"></table></div>
      </div>
      <div>
        <div class="mini" style="margin-bottom:6px"><b style="color:var(--bad)">对手事件（推断）</b>
          <span class="mini">· 具体放什么技能读不到（训练场读不到对手 CD blob），
          只能从血量差分和浮空高度推断行为</span></div>
        <div class="scroll" style="max-height:240px"><table id="fdOpp"></table></div>
      </div>
    </div>
    <div class="mini" style="margin-top:6px">
      对手列口径：被击中 = 对手血量下降（我方打中了）；我方被击 = 我方血量下降（对手出招了）；
      浮空/落地 = 对手高度越过 0.5 身位阈值。秘卷/通灵等对手具体招式需要对手 CD 通道（待实现）。
    </div>
  </section>

  <section class="c6"><h2>BC 并行记录</h2>
    <div class="row"><span class="k">网络有建议的拍数</span><b id="bcn">—</b></div>
    <div class="row"><span class="k">专家出招拍</span><b id="bca">—</b></div>
    <div class="row"><span class="k">同选（专家出招里 BC 选中同一招）</span><b id="bcg">—</b></div>
    <div class="row"><span class="k">同选率</span><b id="bcr">—</b></div>
    <div class="mini" style="margin-top:6px">★ 只在专家出招拍上算：BC 训练集不含 <code>action 0..8</code>，
      在走位/静止拍上它必然不一致，算进去毫无意义。</div>
    <div class="mini" style="margin-top:6px">BC 建议动作 top</div>
    <div id="bctop" class="mini"></div>
    <div class="mini" style="margin-top:6px">still 原因</div>
    <div id="why" class="mini"></div>
  </section>

  <section class="c12"><h2>最近 30 拍</h2>
    <div class="scroll"><table id="rec"></table></div></section>

  <section class="c6"><h2>数据集 / 权重</h2><div class="scroll"><table id="ds"></table></div></section>
  <section class="c6"><h2>评估指标</h2><div id="stats"></div></section>
</main>
<script>
const $=id=>document.getElementById(id);
const pct=v=>(v==null||isNaN(v))?'—':(v*100).toFixed(1)+'%';
const f2=v=>(v==null||isNaN(v))?'—':Number(v).toFixed(2);
const esc=s=>String(s==null?'':s).replace(/[<>&]/g,c=>({'<':'&lt;','>':'&gt;','&':'&amp;'}[c]));

function ageTag(a){
  if(a==null) return '<span class="tag bad">无</span>';
  if(a<120) return `<span class="tag ok">${a.toFixed(0)}s</span>`;
  if(a<900) return `<span class="tag warn">${(a/60).toFixed(0)}min</span>`;
  return `<span class="tag bad">${(a/3600).toFixed(1)}h</span>`;
}

// ── 判定框（models/live_hitbox.json 旁路，hb_live.py 写）────────────
// 框 6 分量 = [中心x, 中心h, 中心z, 全长x, 全长h, 全长z]，世界坐标。
// 投影：主画布 arSvg 用 ar2px(x, z·√2)（与「AI 眼中的决斗场」同口径）；
//       侧视图 hbXH 用自己一套 400x220 的固定窗口。
const HB_W=400, HB_H=220, HB_PAD=28;
const HB_XMIN=-9.0, HB_XMAX=9.0;      // 横轴固定 ±9（比场地略宽）
const HB_HMIN=-1.5, HB_HMAX=5.0;      // 竖轴（侧视）：离地高度 h
const HBS2=1.4142135623730951;

function hbPx(x, lo, hi, isX){
  const span = isX ? (HB_XMAX-HB_XMIN) : (hi-lo);
  const v = isX ? (x-HB_XMIN) : (x-lo);
  const px = HB_PAD + (v/span)*(HB_W-2*HB_PAD);
  return isX ? px : (HB_H - HB_PAD - (v/span)*(HB_H-2*HB_PAD));
}
function hbGrid(gid, lo, hi, xTicks, yTicks, yFmt){
  const g=$(gid); if(!g) return;
  let h='';
  for(const k of xTicks){
    const px=hbPx(k,lo,hi,true);
    h+=`<line x1="${px.toFixed(1)}" y1="${HB_PAD}" x2="${px.toFixed(1)}" y2="${HB_H-HB_PAD}" stroke="#1c2430" stroke-width="1"/>`;
    h+=`<text x="${px.toFixed(1)}" y="${HB_H-HB_PAD+12}" font-size="9" fill="#4b5563" text-anchor="middle">${k>0?'+':''}${k}</text>`;
  }
  for(const k of yTicks){
    const py=hbPx(k,lo,hi,false);
    h+=`<line x1="${HB_PAD}" y1="${py.toFixed(1)}" x2="${HB_W-HB_PAD}" y2="${py.toFixed(1)}" stroke="#1c2430" stroke-width="1"/>`;
    h+=`<text x="${HB_PAD-4}" y="${(py+3).toFixed(1)}" font-size="9" fill="#4b5563" text-anchor="end">${yFmt?yFmt(k):k}</text>`;
  }
  if(lo<0 && hi>0){
    const py=hbPx(0,lo,hi,false);
    h+=`<line x1="${HB_PAD}" y1="${py.toFixed(1)}" x2="${HB_W-HB_PAD}" y2="${py.toFixed(1)}" stroke="#374151" stroke-width="1.5" stroke-dasharray="4 3"/>`;
  }
  g.innerHTML=h;
}
// 侧视图矩形（x–h）
function hbRectSide(b, color, fill, dash){
  const cx=b[0], ch=b[1], sx=b[3], sh=b[4];
  const px0=hbPx(cx-sx/2,HB_HMIN,HB_HMAX,true), px1=hbPx(cx+sx/2,HB_HMIN,HB_HMAX,true);
  const py0=hbPx(ch-sh/2,HB_HMIN,HB_HMAX,false), py1=hbPx(ch+sh/2,HB_HMIN,HB_HMAX,false);
  const rx=Math.min(px0,px1), ry=Math.min(py0,py1);
  const rw=Math.abs(px1-px0), rh=Math.abs(py1-py0);
  if(rw<0.5||rh<0.5) return '';
  const da=dash?` stroke-dasharray="${dash}"`:'';
  return `<rect x="${rx.toFixed(1)}" y="${ry.toFixed(1)}" width="${rw.toFixed(1)}" height="${rh.toFixed(1)}" fill="${fill}" stroke="${color}" stroke-width="1.2"${da}/>`;
}
// 主画布矩形：斜视角下画成 3D 线框 —— 底面四边形 + 顶面四边形 + 四根竖边。
// 只画"贴地投影"会把高度信息丢掉（旧版就是平的），而判定框的高度恰恰是
// 判断"这一招能不能打到头/脚"的唯一依��，所以顶面必须画出来。
function hbQuadA(pts, color, fill, w, dash){
  const p=pts.map(q=>q[0].toFixed(1)+','+q[1].toFixed(1)).join(' ');
  const da=dash?` stroke-dasharray="${dash}"`:'';
  return `<polygon points="${p}" fill="${fill}" stroke="${color}" stroke-width="${w||1}"${da}/>`;
}
// escT：只用于把 resID / owner 这类外来字符串塞进 SVG 文本节点
const escT=s=>String(s==null?'':s).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
function hbRectArena(b, color, fill, dash){
  const cx=b[0], ch=b[1], cz=b[2]*HBS2, sx=b[3], sh=b[4], sz=b[5]*HBS2;
  const x0=cx-sx/2, x1=cx+sx/2, v0=cz-sz/2, v1=cz+sz/2;
  const h0=ch-sh/2, h1=ch+sh/2;
  const bot=[ar3(x0,v0,h0),ar3(x1,v0,h0),ar3(x1,v1,h0),ar3(x0,v1,h0)];
  const top=[ar3(x0,v0,h1),ar3(x1,v0,h1),ar3(x1,v1,h1),ar3(x0,v1,h1)];
  const w=(bot[1][0]-bot[0][0]), d=Math.abs(bot[3][1]-bot[0][1]);
  if(w<0.7 && d<0.7) return '';
  const da=dash?` stroke-dasharray="${dash}"`:'';
  let h=hbQuadA(bot,color,fill,1.1,dash);     // 底面（贴地）
  h+=hbQuadA(top,color,'none',0.9,dash);      // 顶面（高度上限）
  for(let i=0;i<4;i++){                       // 四根竖边
    h+=`<line x1="${bot[i][0].toFixed(1)}" y1="${bot[i][1].toFixed(1)}" x2="${top[i][0].toFixed(1)}" y2="${top[i][1].toFixed(1)}" stroke="${color}" stroke-width="0.9" stroke-opacity=".75"${da}/>`;
  }
  return h;
}
// ★ 2026-11-16：age<3 → age<1。hb_live 走 carve 通道常驻后是 14~40 Hz，
//   正常 age 在 0.1 s 量级；3 s 的门把「已经停写 2 秒」的旧帧也当新鲜，
//   框会卡在错误位置。1 s 既容得下偶发单拍抖动，又能立刻反映停写。
function hbFresh(d){ return !!d && !!d.ok && (d.age==null || d.age<1); }
// 判定框降级时的提示语：不新鲜也要让人看见框，同时明确告它有多旧。
function hbLagTxt(d){
  if(!d) return '无判定框数据';
  if(!d.ok) return '判定框读取失败（hb.ok=false）';
  if(d.age==null) return '判定框时间未知';
  return '判定框 '+(d.age<1?Math.round(d.age*1000)+' ms':d.age.toFixed(1)+' s')+' 前';
}
function renderHb(){
  const d=(CUR&&CUR.health&&CUR.health.hb)||null;
  const ok=hbFresh(d);
  const S=(d&&d.self)||{}, O=(d&&d.opp)||{};
  const g=$('hbXHbox');
  if(g){
    // ★ 2026-11-16：原来 !ok 就把整层 innerHTML 清成一行灰字，于是 hb 停写
    //   一秒后画面上的框全部消失 —— 人看到的是「判定框不见了」而不是
    //   「数据旧了」。现在只有**从没有过数据**才显示占位文字；有过就保留
    //   上一帧，靠 opacity 降级 + 一行滞后提示说明它有多旧。
    if(!ok && !g.childElementCount){
      g.innerHTML=`<text x="${HB_W/2}" y="${HB_H/2}" font-size="11" fill="#6b7280" text-anchor="middle">无判定框数据（py hb_live.py --hz 15 --conn carve）</text>`;
    }else if(!ok){
      g.setAttribute('opacity','0.35');
    }else{
      g.setAttribute('opacity','1');
      hbGrid('hbXHg',HB_HMIN,HB_HMAX,[-8,-4,0,4,8],[-1,0,1,2,3,4,5],k=>k===0?'0':k);
      let h='';
      for(const b of (S.hurt||[])) h+=hbRectSide(b,'#4ea1ff','rgba(78,161,255,.18)');
      for(const b of (O.hurt||[])) h+=hbRectSide(b,'#ff9f45','rgba(255,159,69,.18)');
      for(const b of (S.atk||[]))  h+=hbRectSide(b,'#ff4d4f','rgba(255,77,79,.30)');
      for(const b of (O.atk||[]))  h+=hbRectSide(b,'#ff4d4f','rgba(255,77,79,.30)');
      // 道具/飞行物攻击框（与主图同色同虚线，侧视图看的是 x–h 剖面）
      for(const it of (d.items||[]))
        for(const b of (it.atk||[])) h+=hbRectSide(b,'#ff2d55','rgba(255,45,85,.20)','4 2.4');
      const dot=(p,c)=>{ if(!p) return '';
        const px=hbPx(p[0],HB_HMIN,HB_HMAX,true), py=hbPx(p[1],HB_HMIN,HB_HMAX,false);
        return `<circle cx="${px.toFixed(1)}" cy="${py.toFixed(1)}" r="3.5" fill="${c}" stroke="#0b0f14" stroke-width="1"/>`; };
      h+=dot(S.pos,'#4ea1ff'); h+=dot(O.pos,'#ff9f45');
      g.innerHTML=h;
    }
  }
  const set=(id,v)=>{ const e=$(id); if(e) e.textContent=v; };
  if(ok){
    const f=v=>(v==null||isNaN(v))?'—':Number(v).toFixed(2);
    set('hbSa', `${S.clip||'-'}/${S.frame==null?'-':S.frame} · atk ${(S.atk||[]).length} · hurt ${(S.hurt||[]).length}`);
    set('hbOa', `${O.clip||'-'}/${O.frame==null?'-':O.frame} · atk ${(O.atk||[]).length} · hurt ${(O.hurt||[]).length}`);
    const hi=d.hit||{}, gp=d.gap||{}, vo=d.vol||{};
    const e=$('hbHit');
    if(e) e.innerHTML=`<span class="${hi.s2o?'ok':'no'}">${hi.s2o?'命中':'分离'}</span> / `
      +`<span class="${hi.o2s?'ok':'no'}">${hi.o2s?'命中':'分离'}</span>`;
    set('hbGapXZ', `${f(gp.s2o)} / ${f(gp.o2s)}`);
    set('hbVol', `${f(vo.s2o)} / ${f(vo.o2s)}`);
    set('hbSrc', `pid ${d.pid||'—'} · ${d.hz||'—'} Hz · age ${d.age==null?'—':d.age+'s'}`);
  }else{
    set('hbSa','—'); set('hbOa','—'); set('hbHit','—');
    set('hbGapXZ','—'); set('hbVol','—');
    set('hbSrc', d ? `pid ${d.pid||'—'} · 数据过期（${d.age==null?'—':d.age+'s'}）— hb_live.py --conn carve 停了？`
                   : '未启动 hb_live.py --conn carve');
  }
}

// 实时数字（快路径也会调它，所以单独成函数：口径只有一份）
// 原来这段直接写在 render() 里，快循环调不到 → 只能等 1.5 s 的慢循环。
// CD 真值：models/live_cd.json（独立进程写，面板只读）
// remain / total 可能是 null —— 显示「—」，绝不拿 0 或默认值兜底。
// 与「实时对局」的 CD 网格严格区分：那是决策层计时器，这里是游戏真值。
const CD2_ORDER=[['skill1','一技'],['skill2','二技'],['skill3','三技'],
  ['sub','替身'],['summon','通灵'],['scroll','秘卷'],['attack','普攻']];
const CD2_FRESH=5;   // 秒：超过就整片显示「—」+ 横幅，不冒充实时

function cd2Txt(o){
  if(!o || o.remain==null) return '\u2014';
  const v=o.remain;
  if(v<=0.01) return '0.0';
  return v.toFixed(1);
}

function renderCd2(d){
  const box=$('cd2grid'); if(!box) return;
  const ban=$('cd2Banner');
  const age=(d&&d.age!=null)?d.age:null;
  // ★ pid 对齐：cd_live.json 记的 pid 必须等于 hb_live 现在读的 pid，
  //   否则它认的是上一次进训练场的那个游戏进程 —— 数值再"新鲜"也不是这一局。
  //   pid_ok=null 表示两边有一侧没给 pid，无法判定，按"不可用"处理。
  const pidOk=!!d && d.pid_ok===true;
  const fresh=!!d && !!d.ok && age!=null && age<=CD2_FRESH && pidOk;
  const slots=(d&&d.slots)||{};
  box.innerHTML=CD2_ORDER.map(([k,lab])=>{
    const o=slots[k];
    let cls='cdn', txt='\u2014';
    if(fresh && o && o.remain!=null){
      txt=cd2Txt(o);
      cls=(o.remain<=0.01)?'cd0':'cdx';
    }
    const tt=(o&&o.total!=null)?` title="总冷却 ${o.total.toFixed(1)} s"`
      :(o?' title="total 未知"':' title="该槽无数据"');
    // total / 进度条 / src 角标：任一为 null 就显示 —，不拿默认值兜底
    const tw=(fresh&&o&&o.total!=null)?o.total.toFixed(1):'\u2014';
    const fr=(fresh&&o&&o.remain!=null&&o.total!=null&&o.total>0)
      ?Math.max(0,Math.min(1,o.remain/o.total)):null;
    const wh=fr==null?0:(fr*100).toFixed(1);
    const st=(fresh&&o&&o.src)?o.src:'\u2014';
    // static=查表命中(蓝) vision=视觉(紫) none/—=没有真值(灰)
    const scls=(st==='static')?'sst':(st==='vision'?'svi':'snd');
    return `<div><span class="k">${lab}</span>`
      +`<span class="v"><b class="${cls}"${tt}>${txt}</b>`
      +`<span class="t">/${tw}</span></span>`
      +`<i class="cd2b"><u style="width:${wh}%"></u></i>`
      +`<span class="s ${scls}">${st}</span></div>`;
  }).join('');
  if(ban){
    if(!d || !d.present){
      ban.style.display='';
      ban.innerHTML='<b>还没有真值数据</b>：<code>models/live_cd.json</code> 不存在，'
        +'<code>runtime/cd_live.py</code> 没在跑（面板只读文件，不会去连设备）。';
    }else if(!d.ok){
      ban.style.display='';
      ban.innerHTML='<b>真值为空</b>：<code>cd_live.py</code> 最近一拍 <code>ok=false</code>，'
        +'没识别到冷却遮罩或数字，所以只显示「&mdash;」。';
    }else if(!pidOk){
      // pid 优先于 age 报：pid 不符时"多久前写的"没意义（那本来就是另一局）
      ban.style.display='';
      ban.innerHTML=`<b>真值不可用 · 进程不匹配</b>：<code>live_cd.json</code> 记的是 `
        +`pid <b>${d.pid==null?'\u2014':d.pid}</b>，而当前在跑的游戏是 `
        +`pid <b>${d.hb_pid==null?'\u2014':d.hb_pid}</b>。`
        +`<code>cd_live.py</code> 盯的仍是上一次进训练场的那个进程，`
        +`它认出的冷却不属于现在这局 → 下面一律显示「\u2014」。`
        +`（最后写入 ${age==null?'\u2014':age+' s'} 前）`;
    }else if(!fresh){
      ban.style.display='';
      ban.innerHTML=`<b>真值已过期</b>：最后写入 ${age==null?'\u2014':age+' s'} 前`
        +`（${CD2_FRESH} s 内才算实时），下面一律显示「\u2014」。`;
    }else{
      ban.style.display='none';
    }
  }
  const src=$('cd2src');
  if(src){
    if(!(d&&d.present)){
      src.textContent='未启动 cd_live.py';
    }else{
      // 不嵌套模板字面量：外层用普通字符串拼接，避免 ${...${...}...} 语法歧义
      const pidTx=(d.pid==null)?'\u2014':String(d.pid);
      const hbTx=(d.hb_pid==null)?'\u2014':String(d.hb_pid);
      let tx=String(d.src||'\u2014')
        +((d.hz!=null)?(' · '+d.hz.toFixed(1)+' Hz'):'')
        +' · pid '+pidTx;
      if(!pidOk) tx+=' / 当前 '+hbTx+' \u2717';
      src.textContent=tx;
    }
  }
  const ag=$('cd2age');
  if(ag) ag.innerHTML=(d&&d.present)?ageTag(age):'\u2014';
}

const LAT={srv:null};   // 服务端单拍耗时（/api/live 的 cost.srv_ms），画在标题栏

// ★ 2026-12-08（用户 m03787 要求）：右栏那格 CD 原来是**决策层计时器**
// （无尽火力模式下恒 0，不是游戏的冷却）。现在优先渲染 cd2 = 从画面识别出的
// 真值（live_cd.json），决策层退到第二优先并在标题里注明来源。
// 参数 cd2 由 tickLive / render 各自传入 CUR.health.cd2。
function renderLiveNums(lv, stale, cd2){
  const bar=(el,v)=>{ if(!el) return;
    el.style.setProperty('--w',(v==null?0:Math.max(0,Math.min(1,v))*100).toFixed(1)+'%');
    el.className=(v!=null&&v<0.3)?'low':''; };
  bar($('lhsBar'),stale?null:lv.hp_self);
  bar($('lhoBar'),stale?null:lv.hp_opp);
  $('lhs').textContent=(stale||lv.hp_self==null)?'—':(lv.hp_self*100).toFixed(1)+'%';
  $('lho').textContent=(stale||lv.hp_opp==null)?'—':(lv.hp_opp*100).toFixed(1)+'%';
  $('lho').className=(!stale&&lv.hp_opp!=null&&lv.hp_opp<0.3)?'ok':'';
  $('ldist').textContent=stale?'—':f2(lv.dist);
  // ★ 2026-12-10：奥义点改由 runtime/orb_live.py 像素读（models/live_orb.json），
  //   双方都有。以前 orbs_opp 恒 null 是因为走了内存路线且只扫到我方地址。
  //   数据过期（orb_live 没跑 / 抓帧失败）时仍显示「—」，绝不拿旧数字冒充。
  $('lorb').textContent=(stale||lv.orbs==null)?'—':lv.orbs+'/4';
  $('lorbo').textContent=(stale||lv.orbs_opp==null)?'—':lv.orbs_opp+'/4';
  const _o2=lv.orbs2||null;
  const _o2t=_o2? ('\n来源：像素（蓝通道均值 > 150 判点亮）· 2 Hz · 年龄 '
    +(_o2.age==null?'—':_o2.age+'s')
    +'\n我方蓝值 '+JSON.stringify(_o2.self_b)
    +'\n敌方蓝值 '+JSON.stringify(_o2.opp_b)) : ('\n来源进程 orb_live.py 没在跑');
  $('lorb').title=_o2t;
  $('lorbo').title=_o2t;
  $('lact').textContent=stale?'—':(lv.aname||'—');
  $('lact').className=(!stale&&((lv.aname||'').startsWith('skill')||(lv.aname||'').startsWith('ult')))?'vio':'';
  // ── CD 网格 ──────────────────────────────────────────────────────
  // 用户要的是「普攻 / 一二三技能 / 通灵 / 秘卷」的真冷却，所以：
  //   ① cd2 新鲜（live_cd.json 的 pid 与当前游戏进程一致、年龄 < 阈值）
  //      → 渲染真值，格内小字标 static/vision/none，读不到就是「—」；
  //   ② cd2 不可用 → 退回决策层计时器，并在标题注明「决策层」，
  //      免得又有人把无尽火力的 0 当成「技能随时可用」。
  const box=$('lcd');
  if(!box) return;
  const _fresh=!!cd2 && cd2.ok===true && cd2.pid_ok===true
    && cd2.age!=null && cd2.age<=10;
  const _memSrc=(cd2&&cd2.src==='mem');
  if($('lcdCap')){
    $('lcdCap').innerHTML=_fresh
      ? ('技能 CD（秒，0 = 可用）· 游戏真值'
        +'<span style="color:var(--dim)"> · '
        +(_memSrc? '内存直读 · 30 fps 逻辑时钟' : '蓝=查表 紫=视觉直读')+'</span>')
      : ('技能 CD（秒，0 = 可用）· 决策层计时器'
        +'<span style="color:var(--bad)"> · 非游戏冷却</span>');
  }
  // 画一组 7 槽（我方 / 对手各一组）
  const drawCd=(host, slots, who)=>{
    if(!host) return;
    if(!_fresh){ host.innerHTML=''; return; }
    if(!slots){ host.innerHTML='<div style="grid-column:span 4" class="mini">'+who
        +' CD 无数据源（cd_mem.py 未接入对手）</div>'; return; }
    host.innerHTML=CD2_ORDER.map(([k,lab])=>{
      const o=slots[k]||{};
      const st=o.src||'none';
      let cls='cdn', txt='—';
      if(o.remain!=null){
        txt=(o.remain<=0.01)?'0.0':o.remain.toFixed(1);
        cls=(o.remain<=0.01)?'cd0':(st==='vision'?'cdv':'cdx');
      }
      const tt=(o.total!=null)
        ? ('总冷却 '+o.total.toFixed(1)+' s · 剩余来源 '+st
           +(st==='idle'?'（本局还没放过，按 0 处理）':''))
        : ('总冷却未知 · 剩余来源 '+st);
      return `<div title="${tt}"><span class="k">${lab}</span>
        <b class="${cls}">${txt}</b></div>`;
    }).join('');
  };
  if(_fresh){
    // ★ 2026-12-08：这里原本还想在格内加「static/vision/none」文字角标，
    //   实测 4 列网格每列只有 ~80 px，「一技」被挤成竖排两行。改成
    //   **颜色编码**：蓝=static 查表 · 紫=vision 直读 · 灰=无真值；
    //   文字来源放 title，鼠标悬停即可，下面「技能 CD 真值」区仍有完整角标。
    drawCd(box, cd2.slots, '我方');
    if($('lcdCapO')) $('lcdCapO').style.display='';
    drawCd($('lcdO'), cd2.slots_opp, '对手');
  }else{
    if($('lcdCapO')) $('lcdCapO').style.display='none';
    drawCd($('lcdO'), null, '对手');
    $('lcdO').innerHTML='';
    const CD_NM=[['skill1','一技'],['skill2','二技'],['skill3','三技'],
      ['sub','替身'],['scroll','秘卷'],['summon','通灵'],['attack','普攻']];
    const cd=lv.cd||{};
    if(!Object.keys(cd).length){
      box.innerHTML='<div style="grid-column:span 4" class="mini">（无 CD 数据：'
        +'cd_live.py 与 autoplay 都没在跑）</div>';
    }else{
      box.innerHTML=CD_NM.map(([k,lab])=>{
        const v=cd[k]; const cls=v==null?'':(v<=0.01?'cd0':'cdx');
        return `<div title="决策层计时器（不是游戏冷却）"><span class="k">${lab}</span>
          <b class="${cls}">${v==null?'—':v.toFixed(1)}</b></div>`;
      }).join('');
    }
  }
}

function render(s){
  CUR=s;
  $('ts').textContent=s.ts+'  刷新中';
  if(s.file){
    const _human=/^hteach-/.test(s.file);
    $('file').innerHTML=esc(s.file)+`  ${s.file_mb} MB`
      +( _human
        ? '  <span class="ok" title="collect_human.cmd 采的真人操作日志">人类采集</span>'
        : '  <span class="mini" title="autoplay.py 采的机器日志">机器采集</span>' );
  } else { $('file').textContent=''; }

  const live=(s.file_age!=null&&s.file_age<20);
  $('dot').className=live?'on':'';
  if(s.err){ $('file').innerHTML=`<span class="bad">${esc(s.err)}</span>`; }

  $('ep').textContent = s.ep_now==null?'—':('第 '+s.ep_now+' 局');
  $('epsub').textContent = `已完成 ${s.ep_count} 局 · 日志 ${s.rows} 行`;
  $('rows').textContent = s.rows.toLocaleString();
  $('rowsub').textContent = `pos_ok ${s.pos.ok} / 失败 ${s.pos.bad}`;

  const ar=s.tot.atk_rate||0;
  $('atkr').innerHTML=`${pct(ar)}<span class="unit"> (${s.tot.atk}/${s.tot.n})</span>`;
  $('atkbar').style.width=Math.min(100,ar*400)+'%';
  $('atkbar').parentElement.className='bar '+(ar>=0.15?'g':ar>=0.09?'w':'r');
  $('atksub').textContent=`后摇 ${pct(s.tot.hold_rate)} · still ${pct(s.tot.still_rate)}`;

  $('dmg').textContent=f2(s.tot.dmg);
  $('dmgsub').textContent=`命中拍 ${s.tot.hits} · dps ${f2(s.tot.dps)}`;

  $('eps').innerHTML='<tr><th>局</th><th>步数</th><th>出招</th><th>出招率</th><th>伤害</th></tr>'+
    s.per_ep.slice(-14).map(e=>`<tr><td>${e.ep}</td><td>${e.n}</td><td>${e.atk}</td>
      <td class="${e.atk_rate>=0.12?'ok':e.atk_rate>=0.08?'warn':'bad'}">${pct(e.atk_rate)}</td>
      <td>${f2(e.dmg)}</td></tr>`).join('');

  $('skl').innerHTML='<tr><th>招式</th><th>次数</th><th>命中</th><th>命中率</th><th>均伤</th></tr>'+
    s.skills.map(k=>`<tr><td>${esc(k.nm)}</td><td>${k.n}</td><td>${k.hit}</td>
      <td class="${k.rate>=0.6?'ok':k.rate>=0.3?'warn':'bad'}">${pct(k.rate)}</td>
      <td>${k.avg.toFixed(4)}</td></tr>`).join('');

  const mx=Math.max(1,...s.acts.map(a=>a[1]));
  $('acts').innerHTML='<tr><th>动作</th><th>拍数</th><th></th></tr>'+
    s.acts.map(a=>`<tr><td>${esc(a[0])}</td><td>${a[1]}</td>
      <td><div class="bar"><i style="width:${(a[1]/mx*100).toFixed(0)}%"></i></div></td></tr>`).join('');

  const h=s.health;
  // ── 实时对局（live_state.json 旁路）────────────────────────────
  const lv=h.live||{};
  // ★ 2026-11-12 深夜：数据源陈旧时不冒充实时（见 CSS 里 .stale 的说明）
  const STALE_SEC=30;
  // ★ 2026-12-08：同 tickLive —— hb 新鲜即实时，别拿 live_state.json 的
  //   mtime 判死。原来这条横幅实测报「数据停在 27427.5 分钟前」
  //   （= 1645948 s，19 天前那局），而同一秒 hb.age=0.1 s、pid 正确。
  const stale=!(h.hb&&h.hb.ok&&(h.hb.age==null||h.hb.age<1))
              &&((lv.age==null)||(lv.age>STALE_SEC));
  const secL=$('secLive'), ban=$('staleBanner');
  if(secL) secL.classList.toggle('staleOn',stale);
  if(ban){
    if(stale){
      ban.style.display='';
      ban.innerHTML=lv.age==null
        ? '<b>无数据</b>：还没有采集写过 <code>models/live_state.json</code>。'
          +'启动采集后这里才会显示实时血量/位置。<br>'
          +'<code>cd runtime && py -u autoplay.py --run 300 --tag live --episodes 12 --hz 10 --ninja sasuke</code>'
        : `<b>⚠ 这不是实时值</b>：数据停在 <b>${(lv.age/60).toFixed(1)} 分钟</b>前`
          +`（${(STALE_SEC/1).toFixed(0)} 秒内才算实时）。下面灰掉的数字是**那时候**的快照，`
          +`和游戏现在画面对不上是正常的。<br>采集进程大概是停了 —— `
          +`重新起一条 <code>py -u autoplay.py --run 300 --tag live --episodes 12 --hz 10 --ninja sasuke</code> 即可。`;
    } else {
      ban.style.display='none';
    }
  }
  // ★ 2026-12-08：副标题原来恒显示「live_state 457.5h 1908」——那是 19 天前
  //   那局的旁路文件，而这一格里的数字其实来自 hb（直读内存、~11 Hz）。
  //   现在按真正在用的数据源标注，避免用户以为整块是旧数据。
  if($('livesub')){
    const _hb=h.hb||{};
    const _hbLive=!!_hb.ok && (_hb.age==null || _hb.age<1);
    // ★ 2026-12-08（m04998「跳动带动其他字符」）：两套文案长度差一倍，会在
    //   flex 行里把邻居挤走。改成等长：数据源固定 10 字、数值固定 4 字/5 字位。
    $('livesub').innerHTML=_hbLive
      ? `直读内存 <span class="nvp">${(_hb.hz||0).toFixed(1).padStart(4,' ')}</span> Hz · pid <span class="nvp">${String(_hb.pid||'—').padStart(5,' ')}</span>`
      : `live_state <span class="nvp">${String(lv.pid||'—').padStart(7,' ')}</span> · 停 ${ageTag(lv.age)}`;
  }
  // ★ 2026-12-08：CD 网格统一由 renderLiveNums 画（真值 cd2 优先，决策层兜底）。
  //   原来这里还有一段「$('lcd').innerHTML = CD_NM.map(...)」直接覆盖，
  //   会把 renderLiveNums 刚画好的真值 CD 顶掉，已删除。
  renderLiveNums(lv, stale, h.cd2||null);
  // drawMap(lv) 已删 —— 函数体自 2026-11-16 起只做 `if(!$('mgrid')) return;`
  // 的空转（元素已从 HTML 移除），每帧白调一次。
  drawArena(s.arena, s.health&&s.health.hb);
  renderHb();
  renderCd2(h.cd2||null);
  drawFeed(s);

  // ★ 2026-12-08：这张表原来把 6 份缓存一律按「pid 必须一致」判死，于是
  //   只要 hp_side(直读血表旁路) / opp_anchor / live_state 还留着上一局的 pid，
  //   整张表底部就红字报「✗ pid 不一致」，看着像全局故障 —— 实际本局在用的
  //   是 transform + orb_field + live_cd + hb 直读这一路，全对齐当前 pid。
  //   现在分两类：**必需**（缺了就没数据）与**旁路**（本局没用到，仅备份）。
  const rows=[
    ['坐标 transform',h.transform,1],
    ['奥义 orb_field',h.orb_field,1],
    ['CD 真值 live_cd',(h.cd2||{ok:false,pid:null,age:null}),1],
    ['血表 hp_side',h.hp_side,0],
    ['对手锚点 opp_anchor',h.opp_anchor,0],
    ['采集 live_state',h.live,0],
  ];
  const _bad=rows.filter(([,v,req])=>req&&!v.ok).map(([nm])=>nm);
  // ★ 2026-12-08：必需表（transform / orb_field / live_cd）是**定位一次长期有效**
  //   的缓存：只要 pid 与当前游戏进程一致，写盘是 1 小时前还是 1 分钟前都无所谓。
  //   原来一律按 mtime 打红标（1.2h / 1.6h），看着像过期数据，其实一直是准的。
  //   → 必需表按「pid 是否对齐当前进程」判；旁路表才看 mtime。
  const _curPid=(h.hb&&h.hb.ok&&h.hb.pid!=null)?String(h.hb.pid):null;
  const fresh4=(v,req)=>{
    if(!v.ok) return req?'<span class="bad">缺失</span>':'<span class="mini">—</span>';
    if(req && _curPid!=null && v.pid!=null){
      const same=String(v.pid)===_curPid;
      return same?'<span class="ok">✓ pid 对齐</span>'
                 :'<span class="bad">✗ 属于 pid '+esc(String(v.pid))+'</span>';
    }
    return ageTag(v.age);
  };
  $('hl').innerHTML='<tr><th>表</th><th>状态</th><th>pid</th><th>新鲜度</th></tr>'+
    rows.map(([nm,v,req])=>`<tr><td>${esc(nm)}${
        req?'':' <span class="mini" title="autoplay 采集期的旁路文件，本局面板不必依赖">旁路</span>'
      }</td>
      <td class="${v.ok?'ok':(req?'bad':'warn')}">${v.ok?'已定位':(req?'缺失':'上次采集残留')}</td>
      <td class="mini">${esc(v.pid==null?'—':v.pid)}</td>
      <td>${fresh4(v,req)}</td></tr>`).join('')+
    `<tr><td colspan="4" class="mini">${_bad.length
      ? '<span class="bad">✗ 必需表缺失：'+esc(_bad.join(' / '))
        +' —— 重启游戏后跑一次 scripts\\relocate.cmd</span>'
      : '<span class="ok">✓ 必需表齐全（transform / orb_field / live_cd）</span>'
        +'<span class="mini"> · 血量与判定框走 hb 直读内存，不依赖 hp_side</span>'}</td></tr>`;

  $('bcn').textContent=s.bc.n;
  $('bca').textContent=s.bc.atk_n;
  $('bcg').textContent=s.bc.agree;
  $('bcr').textContent=pct(s.bc.agree_rate);
  $('bcr').className=s.bc.agree_rate>=0.5?'ok':s.bc.agree_rate>=0.35?'warn':'bad';
  $('bctop').innerHTML=s.bc.top.map(a=>`<span class="tag">${esc(a[0])}·${a[1]}</span>`).join(' ');
  $('why').innerHTML=s.why.map(a=>`<span class="tag">${esc(a[0])||'(空)'}·${a[1]}</span>`).join(' ');

  $('rec').innerHTML='<tr><th>t</th><th>局</th><th>动作</th><th>dist</th><th>hp_o</th><th>dmg</th><th>why</th><th>BC</th></tr>'+
    s.recent.slice().reverse().map(r=>`<tr><td>${f2(r.t)}</td><td>${r.ep}</td>
      <td class="${r.act&&r.act.startsWith('skill')?'vio':''}">${esc(r.act)}</td>
      <td>${f2(r.dist)}</td><td>${f2(r.hp_o)}</td><td>${r.dmg>0?'<b class="ok">'+r.dmg+'</b>':0}</td>
      <td class="mini">${esc(r.why)}</td><td class="mini">${r.bc==null?'':r.bc}</td></tr>`).join('');

  const d=s.datasets;
  $('ds').innerHTML='<tr><th>文件</th><th>大小</th><th>年龄</th></tr>'+
    d.npz.map(x=>`<tr><td>${esc(x.name)}</td><td>${x.mb} MB</td><td>${ageTag(x.age)}</td></tr>`).join('')+
    d.pt.slice(0,6).map(x=>`<tr><td class="mini">${esc(x.name)}</td><td>${x.kb} KB</td><td>${ageTag(x.age)}</td></tr>`).join('');

  $('stats').innerHTML=d.stats.map(st=>{
    if(st.arms){
      const nss=st.note?`<span class="mini" style="margin-left:6px">${esc(st.note)}</span>`:'';
      return `<div class="mini">${esc(st.name)} ${ageTag(st.age)}${nss}</div><table>`+
        '<tr><th>臂</th><th>平衡acc</th><th>top1</th><th>n≥20</th></tr>'+
        Object.entries(st.arms).map(([k,v])=>`<tr><td>${esc(k)}</td>
          <td class="${v.balacc>=0.52?'ok':v.balacc>=0.45?'warn':'bad'}">${v.balacc.toFixed(4)}</td>
          <td>${v.top1.toFixed(4)}</td>
          <td>${v.m20==null?'-':v.m20.toFixed(4)}</td></tr>`).join('')+'</table>';
    }
    return `<div class="mini">${esc(st.name)} ${ageTag(st.age)}</div>
      <pre style="white-space:pre-wrap;color:var(--dim);font-size:11px;margin:4px 0">${esc(JSON.stringify(st.raw,null,1))}</pre>`;
  }).join('') || '<div class="mini">（还没有评估结果）</div>';

  if(d.seeds){
    const sb=Object.entries(d.seeds).map(([k,v])=>{
      const sig=Math.abs(v.mean)>v.two_sigma;
      return `<tr><td>${esc(k)}</td><td>${v.n}</td>
        <td class="${v.mean>0?'ok':'bad'}">${v.mean>=0?'+':''}${v.mean.toFixed(4)}</td>
        <td>${v.sigma.toFixed(4)}</td><td>${v.two_sigma.toFixed(4)}</td>
        <td class="${sig?(v.mean>0?'ok':'bad'):'warn'}">${sig?(v.mean>0?'显著更好':'显著更差'):'与抖动同量级'}</td></tr>`;
    }).join('');
    $('stats').innerHTML+='<div class="mini" style="margin-top:8px">跨 seed 抖动（判定是否真信号）</div>'+
      '<table><tr><th>臂</th><th>seed</th><th>Δ均值</th><th>σ</th><th>2σ</th><th>判定</th></tr>'+sb+'</table>';
  }
}

// ── 双方实时位置（俯视图）──────────────────────────────────────
// 坐标系：横轴 = 世界 x，纵轴 = **地面纵深 z·√2**。
//
// ★★★ 2026-11-12 修（用户反馈「双方实时位置也不准确」）
//   原来纵轴写的是 (y+z)/√2，而模型是 y = z + √2·h（h = 离地高度），
//   于是 (y+z)/√2 = z + h —— **对手一跳起来，红点就凭空往上窜 h 格**。
//   实测 prog/verify_addr.py：被击飞时 self y 2.353→4.192，z 恒 -0.9045。
//   改成 z·√2 后：地面时与旧值逐位相同（y==z），空中不再漂。
//
// 纵轴范围也是实测的（11xx 全部日志、56 万采样点）：
//   dep_self p1 −3.95 / p99 −0.77 / max −0.75（地面带极窄）；
//   dep_opp  p1 −5.26 / p99 −0.77，−10.7 那种是脏读。
//   所以纵轴画 −4.8~−0.4 —— 旧范围 −4.8~4.0 有八成是永远用不到的空白，
//   两个点被挤在底部一条线上，看起来就像「位置不对」。
// ★ 2026-11-16：整段旧正交图 drawMap()（400x220 的 #mgrid/#mS/#mO/#mtrailS/
//   #mtrailO）已删除。这些元素早在并入「实时决斗场」时就从 HTML 移除，
//   函数体只剩 `if(!$('mgrid')) return;` 的空转，但每帧仍被调两次。
//   连同 m2px()/MAPW/MAPH/PAD/AX/AU0/AU1/TR 一起删 —— 它们只服务这张废图，
//   留着只会让人误以为还有第二张位置图。新图用 ar3()（斜视角投影）与
//   ar2px()，见下方 drawArena。

// ── AI 眼中的决斗场（2026-11-14）────────────────────────────────
// 数据源 = s.arena（后端 arena_view()：live_state.json + jsonl 最新行）。
// 坐标换算与 drawMap 一致：横轴 x ∈ [-7.75, 7.75]（实测饱和带），
// 纵轴 = 地面纵深 z·√2，实测带 [-3.9, -0.75]，画 [-4.2, -0.5]。
const ARW=480, ARH=300;
const ARX=7.75, AV0=-4.2, AV1=-0.5;
// ★ 2026-11-16（用户 m32045）：从正交俯视改成火影决斗场那种斜视角 ——
//   一条针孔相机：机位在近边前方 CAM_D、离地 CAM_H、朝纵深看，F 是焦距。
//   地面因此是梯形（近宽远窄），高度 h 直接乘同一个 s 往屏幕上方抬，
//   所以起跳时角色会真的"长高"，而不是像旧版那样被压成平面。
//   参数是按「近边铺满画布宽、远边收到 300 px」反解的：
//     s_near = CAM_F/CAM_D        = 30.32 px/单位
//     s_far  = CAM_F/(CAM_D+3.7)  = 19.35 px/单位
const CAM_D=6.53, CAM_H=16.87, CAM_F=198.0, CAM_H0=-226.5;
const FACE_NM=['北','东北','东','东南','南','西南','西','西北'];
// 世界 (x, v=z·√2, h) → 屏幕 [px, py, s]；s 是当处的像素/世界单位，
// 画框和画人都要用它（同一个 s 才能让框贴着人长）。
function ar3(x,v,h){
  const d=(v==null?AV0:v)-AV0;
  const fw=CAM_D+(d>-0.4?d:-0.4);
  const sc=CAM_F/fw;
  return [ARW/2 + x*sc, CAM_H0 + CAM_H*sc - (h||0)*sc, sc];
}
function ar2px(x,v){ const p=ar3(x,v,0); return [p[0],p[1]]; }
function drawArena(a, hb){
  if(!a){ return; }
  // ★ 判定框层：与坐标点同一投影（ar2px），所以框和点位天然对齐
  const bx=$('arBox');
  // ★ 2026-11-16：原实现 `if(!hbFresh(hb)) bx.innerHTML=''` —— hb 一停写
  //   （autoplay 抢了 9703、或 hb_live 被杀）整层判定框瞬间消失，用户看到
  //   的就是「框没了」。改成：**有过数据就一直保留**，只降 opacity，并在
  //   arWarn 里写明这批框是多久之前的，这样永远能看到框、也知道它旧不旧。
  if(bx){
    if(!hbFresh(hb)){
      if(bx.childElementCount){ bx.setAttribute('opacity','0.35'); }
    } else {
      const S=hb.self||{}, O=hb.opp||{};
      let h='';
      for(const b of (S.hurt||[])) h+=hbRectArena(b,'#4ea1ff','rgba(78,161,255,.16)');
      for(const b of (O.hurt||[])) h+=hbRectArena(b,'#ff9f45','rgba(255,159,69,.16)');
      for(const b of (S.atk||[]))  h+=hbRectArena(b,'#ff4d4f','rgba(255,77,79,.34)');
      for(const b of (O.atk||[]))  h+=hbRectArena(b,'#ff4d4f','rgba(255,77,79,.34)');
      // ★★★ 2026-11-16 缺口二：道具/飞行物（通灵、木龙、手里剑、起爆符…）的
      //   攻击框。老板原话「有攻击判定的飞行物或者攻击特效并没有标记出判定框」。
      //   数据早就有：live_hitbox.json 的 items[*].atk 由 item_live 按框表合成
      //   （item_live.py:701），但 (a) live_min() 没透传 items，(b) 这段没画。
      //   现在两条都补上：后端透传 + 这里按 items[*].atk 逐框绘制。
      //   与角色 atk 的区分：颜色 #ff2d55（偏品红）+ 虚线描边 + owner 标签，
      //   一眼能分出「这是道具打的，不是本体挥的」。虚实不同也保证色弱可辨。
      let itN=0;
      for(const it of (hb.items||[])){
        const bs=it && it.atk || [];
        if(!bs.length) continue;
        const own=(it.owner==='self')?'我':(it.owner==='opp'?'敌':'?');
        itN++;
        for(const b of bs) h+=hbRectArena(b,'#ff2d55','rgba(255,45,85,.22)','4 2.4');
        // 标签挂在第一个框的底面前角，避免每框都写一遍糊成一片。
        // ★ 道具会飞出相机视锥：实测 opp 道具 pos.x=10.17，而视锥只到 ±ARX=7.75，
        //   框本身被裁到画外。此时把标签夹回画布内并写明「视野外」，
        //   否则用户只看见右边半截虚线，根本不知道东西在画面之外。
        const p0=ar3(bs[0][0], bs[0][2]*HBS2, bs[0][1]-bs[0][4]/2);
        const x0p=ar3(bs[0][0]-bs[0][3]/2, bs[0][2]*HBS2, bs[0][1]-bs[0][4]/2)[0];
        const x1p=ar3(bs[0][0]+bs[0][3]/2, bs[0][2]*HBS2, bs[0][1]-bs[0][4]/2)[0];
        let off='';
        if(x1p<0 || x0p>ARW){ off=' ◀▶视野外'; }
        else if(x0p<0 || x1p>ARW){ off=' ◀▶部分出画'; }
        const lx=Math.min(Math.max(p0[0]+3, 2), ARW-58);
        h+=`<text x="${lx.toFixed(1)}" y="${(p0[1]-2).toFixed(1)}" font-size="8.5" fill="#ff2d55" stroke="#0b0f14" stroke-width="2.2" paint-order="stroke">${own}·${escT(it.resID||'?')}${off}</text>`;
      }
      bx.innerHTML=h;
      bx.setAttribute('opacity', a.stale?'0.35':'1');
    }
  }
  // ★ 2026-11-16：端到端数据年龄 = 浏览器当前时刻 − hb_live 写盘那一刻(hb.t)。
  //   这才是"屏幕上这个点比游戏里落后多久"的真数，a.age 只是服务端算的 mtime 差。
  //   hb.skew = 服务端 now − hb.t，扣掉它可看两端时钟偏差是否被算进年龄里。
  //   ★ 2026-12-08：优先用**服务端**算出的 hb.age（写盘→读文件，同一台机器同一
  //   个时钟），浏览器 Date.now() 只作兜底 —— 浏览器时钟可能和主机差几秒，
  //   无头截图/虚拟时间下更是直接跑飞（实测截图里显示 7112 ms，真实约 80 ms）。
  const e2e=(hb && hb.age!=null) ? hb.age
           : ((hb && hb.t!=null)?Math.max(0,Date.now()/1000-hb.t):null);
  const sub=$('arSub');
  if(sub){
    // ★ 2026-12-08：标题栏原来贴的是 a.age（live_state.json 的 mtime），
    //   实测显示 457.1h，而同一秒 hb.age=0.0 s。hb 新鲜时报 hb.age。
    const _ag=(a.hb_ok&&a.hb_age!=null)?a.hb_age:a.age;
    // ★ 2026-12-08（m04998）：原来直接拼字符串，0 ms / 12 ms / 100 ms 与
    //   1.51 ms / 12.03 ms 每次都在改宽度，h2 是 flex 行，一抖整行重排。
    //   现在每个数值都进固定宽度的 .nvp 槽（等宽字体 + white-space:pre）。
    const _e2e=(e2e!=null)?String(Math.round(e2e*1000)).padStart(4,' '):'  — ';
    const _srv=(LAT.srv!=null)?(+LAT.srv).toFixed(2).padStart(6,' '):'   —  ';
    sub.innerHTML='pid <span class="nvp">'+String(a.pid||'—').padStart(5,' ')+'</span>'
      +' · <span class="tag w '+(a.hb_ok?'ok':'bad')+'">'
      +(_ag==null?'无':(a.hb_ok?'实时':ageTag(_ag).replace(/<[^>]+>/g,'')))
      +'</span>'
      +' · 端到端 <span class="nvp">'+_e2e+'</span> ms'
      +' · 服务端 <span class="nvp">'+_srv+'</span> ms';
  }
  const sec=$('secArena'), ban=$('arStale');
  if(sec) sec.classList.toggle('staleOn', !!a.stale);
  if(ban){
    // ★ 2026-12-08：a.stale 现在是正确判据（arena_view 里 = hb 不新鲜 且
    //   live_state 也过期），hb 新鲜时恒 false。措辞点名是哪一路坏了，
    //   否则只说「停在 X 分钟前」让人不知道去修哪一块。
    if(a.stale){
      ban.style.display='';
      if(!a.hb_ok && a.age!=null){
        ban.innerHTML = '<b>⚠ 这不是实时值</b>：直读内存那一路（hb）没在跑，'
          + '退回 <code>models/live_state.json</code>，它停在 <b>'
          + (a.age/60).toFixed(1) + ' 分钟</b>前（只有 autoplay 采集期才写）。'
          + '灰掉的图形是那时候的快照，和现在的游戏画面对不上是正常的。<br>'
          + '重新起 <code>py -u runtime/hb_live.py --hz 12 --conn carve</code> 即可恢复实时。';
      } else {
        ban.innerHTML = '<b>无数据</b>：还没有任何一路写过位置数据'
          + '（<code>models/live_hitbox.json</code> / <code>models/live_state.json</code>）。'
          + '启动 <code>hb_live.py</code> 后这里才会画出 AI 眼中的战场。';
      }
    } else { ban.style.display='none'; }
  }
  // 网格只画一次（斜视角：地面是梯形，所以网格必须逐点投影，不能只算两端）
  const g=$('arGrid');
  if(!g.childElementCount){
    let h='';
    const NL=ar3(-ARX,AV0,0), NR=ar3(ARX,AV0,0), FL=ar3(-ARX,AV1,0), FR=ar3(ARX,AV1,0);
    h+=`<polygon points="${NL[0].toFixed(1)},${NL[1].toFixed(1)} ${NR[0].toFixed(1)},${NR[1].toFixed(1)} ${FR[0].toFixed(1)},${FR[1].toFixed(1)} ${FL[0].toFixed(1)},${FL[1].toFixed(1)}" fill="#161d26" stroke="#2b3746" stroke-width="1.2"/>`;
    // 纵深线（横线，近粗远细）
    for(let k=0;k<=7;k++){
      const v=AV0+(AV1-AV0)*k/7;
      const a=ar3(-ARX,v,0), b=ar3(ARX,v,0);
      h+=`<line x1="${a[0].toFixed(1)}" y1="${a[1].toFixed(1)}" x2="${b[0].toFixed(1)}" y2="${b[1].toFixed(1)}" stroke="#1c2430" stroke-width="${k%2?0.5:1}" stroke-opacity="${k%2?.55:.9}"/>`;
      if(k%2===0) h+=`<text x="${(a[0]-5).toFixed(1)}" y="${(a[1]+3).toFixed(1)}" font-size="8.5" fill="#42506a" text-anchor="end">${(v/1.4142135623730951).toFixed(1)}</text>`;
    }
    // 横向线（竖线，从近边到远边）
    for(let x=-8;x<=8;x++){
      const a=ar3(x,AV0,0), b=ar3(x,AV1,0);
      h+=`<line x1="${a[0].toFixed(1)}" y1="${a[1].toFixed(1)}" x2="${b[0].toFixed(1)}" y2="${b[1].toFixed(1)}" stroke="#1c2430" stroke-width="${x%4?0.5:1}" stroke-opacity="${x%4?.5:.85}"/>`;
      if(x%4===0) h+=`<text x="${a[0].toFixed(1)}" y="${(a[1]+11).toFixed(1)}" font-size="8.5" fill="#42506a" text-anchor="middle">${x>0?'+':''}${x}</text>`;
    }
    g.innerHTML=h;
  }
  const S=a.self, O=a.opp;
  const okS=!!S, okO=!!O;
  let warn=[];
  if(!okS&&!okO) warn.push('无坐标（三表未定位或采集未跑）');
  if(!hbFresh(hb)) warn.push('⚠ '+hbLagTxt(hb)+'，判定框为上一帧');
  // ★ 道具/飞行物攻击框的可见性提示：有几只带框的、数据是否落后一拍。
  //   不说的话老板看到品红虚线框会以为来源不明；items_fresh=false 也得知情。
  const itAll=(hb&&hb.items)||[], itWithAtk=itAll.filter(x=>x&&x.atk&&x.atk.length).length;
  if(itWithAtk) warn.push('品红虚线=' + itWithAtk + ' 个道具/飞行物的攻击框');
  // 道具会飞出相机视锥（实测 opp 道具 pos.x=10.17 > ARX=7.75），框被 SVG 裁掉时
  //   必须点名，否则「看不到框」会被误判成渲染没做。
  let itOffN=0, itPartN=0;
  for(const it of itAll){
    for(const b of (it.atk||[])){
      const q0=ar3(b[0]-b[3]/2, b[2]*HBS2, b[1]-b[4]/2)[0];
      const q1=ar3(b[0]+b[3]/2, b[2]*HBS2, b[1]-b[4]/2)[0];
      if(q1<0 || q0>ARW) itOffN++; else if(q0<0 || q1>ARW) itPartN++;
    }
  }
  if(itOffN) warn.push('⚠ ' + itOffN + ' 个道具攻击框整块在视野外（|x|>'+ARX+'，画面已裁切）');
  else if(itPartN) warn.push(itPartN + ' 个道具攻击框部分出画');
  if(hb && hbFresh(hb) && hb.items_fresh===false) warn.push('⚠ 道具数据落后一拍（items_fresh=false）');
  $('arWarn').textContent=warn.join(' · ');
  // 灰态：过期时把动态元素淡出，避免被当成实时读数
  const dim=v=>a.stale?'0.35':'1';
  $('arS').setAttribute('opacity',dim()); $('arO').setAttribute('opacity',dim());
  $('arSl').setAttribute('opacity',dim()); $('arOl').setAttribute('opacity',dim());
  $('arRing').setAttribute('opacity',a.stale?'0.15':'0.55');
  // 站在地面上的小人：阴影椭圆 + 身体梯形 + 头。身高 1.85 世界单位，
  // 用当处的 s 换算成像素 —— 所以越靠远边的人越小，跟游戏里看到的透视一致。
  const FIG_H=1.85;
  function fig(gid,px,py,sc,color){
    const gEl=$(gid); if(!gEl) return;
    // ★ 2026-12-08：小人是用 innerHTML 塞进 <circle id="arS/arO"> 里的，
    //   但父 circle 自己还留着 cx=0,cy=0,r=8 → 画布左上角永远多一个
    //   蓝点/红点（截图里那块红色半圆就是它）。把父元素挪到脚下并缩到 0，
    //   位置仍由 data-x/data-y 供箭头读取。
    gEl.setAttribute('cx', px.toFixed(1));
    gEl.setAttribute('cy', py.toFixed(1));
    gEl.setAttribute('r', '0');
    const bh=FIG_H*sc, bw=0.36*sc, hr=Math.max(1.6,0.22*sc);
    const topY=py-bh;
    const body=`${px-bw},${py} ${px+bw},${py} ${px+bw*0.74},${topY} ${px-bw*0.74},${topY}`;
    gEl.innerHTML=
      `<ellipse cx="${px.toFixed(1)}" cy="${py.toFixed(1)}" rx="${(0.55*sc).toFixed(1)}" ry="${(0.20*sc).toFixed(1)}" fill="#000" opacity=".45"/>`
      +`<polygon points="${body.split(' ').map(t=>t.split(',').map(v=>(+v).toFixed(1)).join(',')).join(' ')}" fill="${color}" fill-opacity=".85" stroke="#0b0f14" stroke-width="1"/>`
      +`<circle cx="${px.toFixed(1)}" cy="${(topY-hr*0.9).toFixed(1)}" r="${hr.toFixed(1)}" fill="${color}" stroke="#0b0f14" stroke-width="1"/>`;
  }
  if(okS){
    const [px,py,sc]=ar3(S[0],S[1],0);
    fig('arS',px,py,sc,'#4ea1ff');
    $('arSl').setAttribute('x',px+0.5*sc); $('arSl').setAttribute('y',py-1.95*sc);
    // 忍者名：贴在「我」下面一行，太靠边时反向对齐，别被画布裁掉
    const snm=$('arSnm');
    if(snm){
      snm.textContent=a.name_self||'';
      snm.setAttribute('x',px+0.5*sc);
      snm.setAttribute('y',py-1.95*sc+11);
      snm.setAttribute('text-anchor', px>ARW-90?'end':'start');
    }
    $('arS').setAttribute('data-x',px); $('arS').setAttribute('data-y',py);
  }
  if(okO){
    const [px,py,sc]=ar3(O[0],O[1],0);
    fig('arO',px,py,sc,'#ff9f45');
    $('arOl').setAttribute('x',px+0.5*sc); $('arOl').setAttribute('y',py-1.95*sc);
    const onm=$('arOnm');
    if(onm){
      onm.textContent=a.name_opp||'';
      onm.setAttribute('x',px+0.5*sc);
      onm.setAttribute('y',py-1.95*sc+11);
      onm.setAttribute('text-anchor', px>ARW-90?'end':'start');
    }
    $('arO').setAttribute('data-x',px); $('arO').setAttribute('data-y',py);
    // 对手 2.2 身位射程：斜视角下是贴地椭圆，逐点投影成多边形
    const RING=[];
    for(let k=0;k<=48;k++){
      const t=k/48*Math.PI*2;
      const [qx,qy]=ar2px(O[0]+2.2*Math.cos(t), O[1]+2.2*Math.sin(t));
      RING.push([qx,qy]);
    }
    $('arRing').setAttribute('points',
      RING.map(q=>q[0].toFixed(1)+','+q[1].toFixed(1)).join(' '));
  }
  if(okS&&okO){
    const [sx,sy]=ar2px(S[0],S[1]), [ox,oy]=ar2px(O[0],O[1]);
    const ln=$('arLink');
    ln.setAttribute('x1',sx); ln.setAttribute('y1',sy);
    ln.setAttribute('x2',sx+(ox-sx)*0.9); ln.setAttribute('y2',sy+(oy-sy)*0.9);
  }
  // 朝向箭头：从我方圆心沿 DIR_UV8[face] 画 26px
  const ar=$('arArrow');
  if(okS && a.face!=null && a.face>=0 && a.face<=7){
    const [sx,sy]=[+$('arS').getAttribute('data-x'), +$('arS').getAttribute('data-y')];
    // 屏幕坐标：v 轴向下为负（纵深越大越靠下），所以 dy 取负
    const DIRS=[[0,-1],[0.85,-0.45],[1,0],[0.88,0.45],[0,1],[-0.88,0.45],[-1,0],[-0.88,-0.45]];
    const [ux,uy]=DIRS[a.face];
    const ex=sx+ux*30, ey=sy+uy*30;
    const ln=ar.querySelector('line'), pg=ar.querySelector('polygon');
    ln.setAttribute('x1',sx); ln.setAttribute('y1',sy);
    ln.setAttribute('x2',ex); ln.setAttribute('y2',ey);
    // 箭头头部：沿方向的小三角
    const hx=ex+ux*7, hy=ey+uy*7;
    const pxp=(-uy), pyp=ux;   // 垂直向量
    pg.setAttribute('points',
      `${hx.toFixed(1)},${hy.toFixed(1)} ${(ex+pxp*4).toFixed(1)},${(ey+pyp*4).toFixed(1)} ${(ex-pxp*4).toFixed(1)},${(ey-pyp*4).toFixed(1)}`);
    ar.setAttribute('opacity',a.stale?'0.3':'1');
  } else {
    ar.setAttribute('opacity','0');
  }
  // ── 轨迹已删除（2026-11-16 用户要求：人物运动轨迹不用画出来）──
  //    原 put()/TR Map 那段每帧 push/shift 150 点，是 50 ms 快路径里最大的
  //    前端开销，删掉后每帧只剩属性赋值。x/纵深读数保留（下面 arPosS/arPosO）。
  if($('arPosS')) $('arPosS').textContent=a.stale||!okS?'—':`${S[0].toFixed(2)} / ${S[1].toFixed(2)}`;
  if($('arPosO')) $('arPosO').textContent=a.stale||!okO?'—':`${O[0].toFixed(2)} / ${O[1].toFixed(2)}`;
  // ★ 变量名不能叫 hb —— drawArena(a, hb) 的第二个形参就是 hb，
  //   函数体里再 const hb 会 SyntaxError（整段 <script> 都不执行）。
  const hbD=(CUR&&CUR.health&&CUR.health.hb)||null;
  const hit=(hbD&&hbFresh(hbD)&&hbD.hit)||{};
  const hitTxt=(v)=>a.stale?'—':(v?'<span class="ok">命中</span>':'<span class="no">分离</span>');
  if($('arHitS')) $('arHitS').innerHTML=okS&&okO?hitTxt(hit.s2o):'—';
  if($('arHitO')) $('arHitO').innerHTML=okS&&okO?hitTxt(hit.o2s):'—';
  // 右栏数字
  const dis=(v)=>a.stale?'—':v;
  const bar=(el,v)=>{ if(!el) return;
    el.style.setProperty('--w',(v==null?0:Math.max(0,Math.min(1,v))*100).toFixed(1)+'%');
    el.className=(v!=null&&v<0.3)?'low':''; };
  // 血条与距离只有一份（原来的 arHSBar/arHS/arDist 已并入「实时决斗场」右栏）
  bar($('lhsBar'),a.stale?null:a.hp_self);
  bar($('lhoBar'),a.stale?null:a.hp_opp);
  if($('lhs')) $('lhs').textContent=dis(a.hp_self==null?'—':(a.hp_self*100).toFixed(1)+'%');
  if($('lho')) $('lho').textContent=dis(a.hp_opp==null?'—':(a.hp_opp*100).toFixed(1)+'%');
  // 忍者名独立一行（长名字 ellipsis 截断，hover 有全名）
  if($('lnmS')){
    $('lnmS').innerHTML=a.name_self
      ? ('我方 · <b>'+escT(a.name_self)+'</b>')
      : '我方';
    $('lnmS').title=a.name_self||'';
  }
  if($('lnmO')){
    $('lnmO').innerHTML=a.name_opp
      ? ('对手 · <b>'+escT(a.name_opp)+'</b>')
      : '对手';
    $('lnmO').title=a.name_opp||'';
  }
  if($('ldist')) $('ldist').textContent=dis(a.dist==null?'—':f2(a.dist));
  // 朝向来源标注：hb.dir = 内存里的 m_direction（实时）；jsonl = 决策日志的 move_N（采集停着就不更新）
  $('arFace').textContent=dis(a.face==null?'—'
    :`${FACE_NM[a.face]} (${a.face}) · ${a.face_src==='hb.dir'?'实时':'日志'}`);
  const dEl=$('arDot');
  // ★ 2026-12-08：原来只显示数字，−1.00 一律标红，看着像故障。
  //   其实 −1 是**正确读数**：我面朝西、敌在东 → 背对。改成四档人话 + 保留数值。
  if(a.stale||a.face_dot==null){ dEl.textContent='—'; dEl.className=''; }
  else{
    const d0=a.face_dot;
    const lab=d0>=0.92?'正面':d0>=0.5?'斜前':d0>=-0.5?'侧身':'背对';
    dEl.textContent=lab+' ('+(d0>=0?d0.toFixed(2):'−'+Math.abs(d0).toFixed(2))+')';
    dEl.className=d0>=0.92?'ok':(d0>=0.5?'warn':(d0>=-0.5?'':'bad'));
    dEl.title='face_dot = 朝向单位向量 · (我→敌) 单位向量；'
      +'1=正对敌人，−1=完全背对。真值为 −1 说明此刻角色朝反方向（走位残留），不是读数错误。';
  }
  const act=$('lact');
  if(act){
    if(a.stale||a.act==null){ act.textContent='—'; act.className=''; }
    else{
      act.textContent=a.act;
      act.className=(a.act.startsWith('skill')||a.act.startsWith('ult')||a.act.startsWith('c'))?'vio':'';
    }
  }
  $('arBC').textContent=dis(a.bc==null||a.bc==='—'?'—':a.bc);
  $('arWhy').textContent=dis(a.why||'—');
  const dg=$('arDmg');
  if(a.stale||a.dmg==null){ dg.textContent='—'; dg.className=''; }
  else{ dg.innerHTML=a.dmg>0?`<b class="ok">${a.dmg}</b>`:'0'; }
}

// ── 对局信息流（2026-11-14 m25872）────────────────────────────────
// s.feed = [{t, ep, side:'me'|'opp', label, dmg, why}]
// 我方列只显示出招/替身/秘卷/通灵（走位刷屏没意义，走位信息在决斗场图里有箭头）；
// 对手列显示推断事件。两列都倒序（最新在最上）。
function drawFeed(s){
  const stale = s.arena && s.arena.stale;
  const sec=$('secFeed'), ban=$('fdStale');
  if(sec) sec.classList.toggle('staleOn', !!stale);
  if(ban){
    if(stale){
      ban.style.display='';
      ban.innerHTML='<b>⚠ 非实时</b>：下面是最后一次采集时的事件回放，'
        +'启动新采集后自动变成实时。';
    } else { ban.style.display='none'; }
  }
  const FEED_ME_SKIP = /^move_|^still$/;    // 走位/静止不进我方列（信息密度太低）
  const me = [], opp = [];
  (s.feed||[]).forEach(ev=>{
    const row = `<tr><td style="white-space:nowrap">${(ev.t||0).toFixed(1)}</td>`
      +`<td>${ev.ep==null?'—':ev.ep}</td>`
      +`<td${ev.side==='opp'?' style="color:var(--bad)"':' style="color:var(--acc)"'}>${ev.label}</td>`
      +`<td>${ev.dmg?('−'+ev.dmg):''}</td></tr>`;
    (ev.side==='me'&&!FEED_ME_SKIP.test(ev.label)?me:ev.side==='opp'?opp:null)
      && (ev.side==='me'&&!FEED_ME_SKIP.test(ev.label)?me.push(row):(ev.side==='opp'&&opp.push(row),0));
  });
  const meT=$('fdMe'), opT=$('fdOpp');
  if(meT) meT.innerHTML = me.length
    ? '<tr><th>时间</th><th>局</th><th>动作</th><th>伤害</th></tr>' + me.slice(-40).reverse().join('')
    : '<tr><td colspan="4" style="color:var(--dim)">还没有动作 —— 启动一次采集（autoplay.py）后这里实时滚动</td></tr>';
  if(opT) opT.innerHTML = opp.length
    ? '<tr><th>时间</th><th>局</th><th>事件（推断）</th><th>血量变化</th></tr>' + opp.slice(-40).reverse().join('')
    : '<tr><td colspan="4" style="color:var(--dim)">对手事件来自血量差分 —— 同上，采集跑起来才有</td></tr>';
}

async function tick(){
  try{
    const r=await fetch('/api/state',{cache:'no-store'});
    const s=await r.json();
    render(s);
    $('ts').textContent=s.ts+'  正常';
  }catch(e){
    $('dot').className='';
    $('ts').innerHTML='<span class="bad">连接失败</span>';
  }
}
// ★ 2026-11-16（用户 m29158「优化一下 ai 眼里的实时决斗场延迟」）：
//   1.5 s 的刷新周期意味着「画面上的位置」平均比游戏慢 0.75 s，比数据源本身
//   （hb_live 32 Hz / live_state 每 5 拍）慢一个量级。降到 400 ms：面板开销
//   只有几次 readFileSync 级的 json 解析（build_state 每次 ~3~8 ms，见
//   /api/state 的 cost），完全撑得住。
// ── 快路径（200 ms）：只更新「AI 眼中的决斗场 / 判定框 / 实时数字」──────
// 这三块的数据源是 live_hitbox.json（14 Hz 直读内存）+ live_state.json，
// 服务端 /api/live 只读这两个文件（约 5 ms），不碰 datasets/track。
async function tickLive(){
  try{
    const r=await fetch('/api/live',{cache:'no-store'});
    const L=await r.json();
    if(L.err){ return; }
    LAT.srv=(L.cost&&L.cost.srv_ms!=null)?L.cost.srv_ms:null;
    if(!CUR) return;
    CUR.health=CUR.health||{};
    CUR.health.hb=L.hb;
    CUR.health.cd2=L.cd2||null;
    CUR.health.live=Object.assign({},CUR.health.live||{},L.live);
    // ★ 合并而非替换：位置/距离/血量以快路径为准，把「本拍动作 / BC 建议 /
    //   why / 伤害 / 朝向」这些只有慢路径（track 读 jsonl）才有的字段保留住。
    //   否则每 200 ms 会把右栏四项抹成 '—'。
    const A=Object.assign({}, CUR.arena||{}, L.arena||{});
    ['act','bc','why','dmg','ep','face','face_dot'].forEach(k=>{
      if(A[k]==null && CUR.arena && CUR.arena[k]!=null) A[k]=CUR.arena[k];
    });
    CUR.arena=A;
    const lv=L.live||{};
    // ★ 2026-12-08：stale 原来只看 lv.age（models/live_state.json 的 mtime，
    //   那文件只在 autoplay 采集期写，停采就恒为十几小时）→ 血量/奥义/CD
    //   全被打成「—」，但真正在跑的数据源是 hb（10.9 Hz 直读内存）。
    //   正确判据：hb 新鲜就是实时；hb 不新鲜才退回 live_state 的年龄。
    const stale=!(L.hb&&L.hb.ok&&(L.hb.age==null||L.hb.age<1))
                &&((lv.age==null)||(lv.age>30));
    renderLiveNums(lv, stale, L.cd2||null);
    drawArena(L.arena, L.hb);
    // drawMap(lv) 已删（空转，见 drawMap 注释）
    renderHb();
    renderCd2(L.cd2||null);
  }catch(e){ /* 网络抖动忽略：慢循环还会把状态补齐 */ }
}

const TICK_MS=3000;      // 慢路径：日志统计 / 数据集 / 池化，3 s 一次足够
// ★ 2026-11-16：200 → 100 ms。数据源 hb_live 实测 14.2 Hz（周期 70.4 ms，
//   .tmp/lat_tcp.py 狂拉 6 s 数出 85 次签名变化），200 ms 轮询等于平均多等
//   100 ms 才看见一条早就落盘的数据。100 ms 已密于数据源周期，再快只是空转。
//   服务端单拍成本实测 srv_ms ≈ 0.3 ms（去掉重复 json.load 后），撑得住。
//
// ★ 2026-11-16 二次提帧率（用户要求「实时决斗场的帧率需要提高」）：
//   100 → 50 ms。A/B 实测（.cap/ab_measure.log，合成写者 14.1 Hz）：
//     200 ms 轮询 数据年龄 p50=49.8 ms / 100 ms p50=41.3 / 20 ms p50=41.3
//   → 端到端地板 ≈41 ms 是写者周期(70.4 ms)的相位平均，轮询过 100 ms 后
//     已不改善**年龄**；但 50 ms 让「框跟随」的更新次数翻倍（每 50 ms 重画
//     一帧 vs 100 ms），人眼看到的是更连续的运动，而不是更新的数据。
//   代价：每 50 ms 一次 /api/live，实测单次 3.3 KB + 服务端 ~1.7 ms，
//     本地回环可忽略；轨迹层已删，drawArena 每帧只剩属性赋值。
const LIVE_MS=50;        // 快路径：位置 / 判定框 / 血量，50 ms 一次（20 fps）
tick(); setInterval(tick,TICK_MS);
setInterval(tickLive,LIVE_MS);
</script></body></html>
"""


class H(BaseHTTPRequestHandler):
    # ★ 2026-11-16：改前这里是 HTTP/1.0（实测响应 r.version=10），
    #   意味着浏览器每 200 ms 都要重新三次握手再断开 —— .tmp/lat_tcp.py
    #   量到单次 TCP connect 到 8771 就占 6.14 ms(p50) / 10.68 ms(p95)，
    #   是整个 10.58 ms 响应里最大的一块。HTTP/1.1 + 正确的 Content-Length
    #   让连接复用，握手成本摊销到接近 0。
    #   timeout 必须有：keep-alive 下客户端不主动关连接，线程会一直挂着读
    #   下一个请求；给个上限让空闲连接自己退场，别把线程堆满。
    protocol_version = "HTTP/1.1"
    timeout = 30

    @staticmethod
    def _safe(o):
        """NaN/Inf → null。裸 NaN 不是合法 JSON，前端 JSON.parse 会整页炸掉。"""
        import math as _m
        if isinstance(o, float):
            return o if _m.isfinite(o) else None
        if isinstance(o, dict):
            return {k: H._safe(v) for k, v in o.items()}
        if isinstance(o, (list, tuple)):
            return [H._safe(v) for v in o]
        return o

    def do_GET(self):
        if self.path.startswith("/api/live"):
            # ★ 快路径：200 ms 一次，只读旁路表。失败也要给前端一个结构
            #   （err 字段），否则 tickLive 会静默停在旧数据上。
            try:
                body = json.dumps(H._safe(live_min()),
                                  ensure_ascii=False, allow_nan=False).encode()
            except Exception as e:
                body = json.dumps({"err": "%s: %s" % (type(e).__name__, str(e)[:200]),
                                   "ts": time.strftime("%H:%M:%S")}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if self.path.startswith("/api/state"):
            try:
                body = json.dumps(H._safe(build_state(PATTERN)),
                                  ensure_ascii=False,
                                  allow_nan=False).encode()
            except Exception as e:
                body = json.dumps({"err": "%s: %s" % (type(e).__name__, str(e)[:200]),
                                   "ts": time.strftime("%H:%M:%S")},
                                  ensure_ascii=False).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        body = PAGE.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


PATTERN = "*"


def console(pattern="*", period=1.0):
    while True:
        s = build_state(pattern)
        t = s["tot"]
        print("[%s] 局 %s | %d 局 %d 行 | 出招 %.1f%%(hold %.0f%%) | 伤害 %.2f 命中 %d | BC %d/%d=%.0f%% | %s"
              % (s["ts"], s["ep_now"], s["ep_count"], s["rows"],
                 t["atk_rate"] * 100, t["hold_rate"] * 100,
                 t["dmg"], t["hits"],
                 s["bc"]["agree"], s["bc"]["atk_n"], s["bc"]["agree_rate"] * 100,
                 s["err"] or "ok"))
        time.sleep(period)


def main():
    global PATTERN
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8771)
    ap.add_argument("--glob", default="*", help="只跟文件名含该子串的 jsonl")
    ap.add_argument("--console", action="store_true")
    args = ap.parse_args()
    PATTERN = args.glob

    if args.console:
        console(PATTERN)
        return

    srv = ThreadingHTTPServer(("127.0.0.1", args.port), H)
    print("[monitor] http://127.0.0.1:%d  （Ctrl+C 退出）" % args.port)
    print("[monitor] 只读磁盘文件，不占 nrtread 连接，可与 autoplay 同时跑")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
