# -*- coding: utf-8 -*-
"""obs_scroll.py —— 携带秘卷（秘卷品种）观测（SCROLL_DIM = 6，永不抛异常）

用户要求（m01702）：「对手的上场忍者的各项忍者信息（技能与普攻特点，秘卷功能）
是否也在观测维度内？如果没有我建议加进去。」

## 定位依据（2026-12-13 04:5x 实测，pid=17475，练习场）

SkillModel 字典在 PlayerModel + P_SKILLS(0x338)（runtime/cd_live.py:45），
key = actionID，value = SkillModel 指针。秘卷槽是 aid=40（cd_live.AID_SLOT[40]="scroll"）。

SkillModel 里有两个大整数 id：
    +0x10 = 疑似「招式本体/强化态 skillID」
    +0x1c = ★ 携带秘卷 skillID（本模块用它）

实测证据（同一次换秘卷前后对比，opp，aid=40）：
    +0x1c = 937030111  不变
    +0x1c = 937030111 -> 937020113   点「更换→秘卷 tab→第一张卡→确定」后变

对照 models/scroll_official.json（57 条，顶层 list）：
    937030114 = 解术·散          cd 25.0  dmg 384%
    937020113 = 幻术·此处非之术  cd 25.0  dmg 276%
⇒ 取前 5 位当「秘卷家族键」（93703 / 93702），57 条家族键互不重复（已验证），
   末位 1~4 是等级/形态，不进特征。

通灵槽（aid=41）同一位置是 904640601 这类「忍者 resID + 槽号」的合成 id，
说明 +0x1c 是「该槽实际装配的招式 id」，秘卷槽装的就是秘卷。

## 每侧 3 维（共 6）
    scroll_cd   = min(1, cd / 40.0)      官方表 cd 10~40 s
    scroll_dmg  = min(1, dmg_pct/500.0)  官方表 154~486%
    scroll_ctrl = 1.0 若描述带硬控/防守关键词（浮空/束缚/颠倒/隐身/霸体/减速…）

查不到的秘卷 -> 用全表中位数当先验（prior 标记），不是全 0。

## 对外
    SCROLL_DIM / SCROLL_NAMES
    read(rd=None, pms=None, snap=None, verbose=False) -> {ok,v(6),why,sid,feat,pm}
    warm(rd, pms, verbose=False) -> (sid_self, sid_opp)
    reset()  换局/换 pid 时清缓存
"""
import json
import os
import struct

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
OFF_PATH = os.path.join(ROOT, "models", "scroll_official.json")
CACHE_PATH = os.path.join(ROOT, "models", "scroll_live.json")

SCROLL_DIM = 6
SCROLL_NAMES = ("s_scroll_cd", "s_scroll_dmg", "s_scroll_ctrl",
                "o_scroll_cd", "o_scroll_dmg", "o_scroll_ctrl")

P_SKILLS = 0x338          # PlayerModel.m_skillDict（runtime/cd_live.py:45）
AID_SCROLL = 40           # cd_live.AID_SLOT[40] = "scroll"
SM_ID = 0x1c              # ★ 携带秘卷 skillID
SCROLL_CD_NORM = 40.0
SCROLL_DMG_NORM = 500.0
FAM_LEN = 5               # skill_id 前 5 位 = 秘卷家族

CTRL_WORDS = ("浮空", "击飞", "击退", "束缚", "眩晕", "定身", "颠倒", "抓取",
              "吸附", "位移", "隐身", "霸体", "减速", "封", "禁")

OFF = {}
try:
    with open(OFF_PATH, encoding="utf-8") as _f:
        _L = json.load(_f)
    for _x in _L:
        _sid = str(_x.get("skill_id") or "")
        if len(_sid) < FAM_LEN:
            continue
        _desc = str(_x.get("desc") or "")
        OFF[_sid[:FAM_LEN]] = {
            "name": str(_x.get("name") or "").strip("'"),
            "id": str(_x.get("id") or ""),
            "cd": float(_x.get("cd") or 0.0),
            "dmg": float(_x.get("dmg_pct") or 0.0),
            "ctrl": 1.0 if any(w in _desc for w in CTRL_WORDS) else 0.0,
        }
except Exception:
    OFF = {}


def _prior():
    rows = [v for v in OFF.values() if v["cd"] > 0] or [{"cd": 25.0, "dmg": 300.0, "ctrl": 1.0}]
    def med(k):
        s = sorted(float(v[k]) for v in rows)
        return s[len(s) // 2]
    return {"name": "?", "id": "?", "cd": med("cd"), "dmg": med("dmg"),
            "ctrl": med("ctrl"), "prior": True}


PRIOR = _prior()
_SID = {}
_LAST = (None, None)


def _q8(rd, addr):
    if not addr or addr < 0x1000:
        return 0
    lo, hi = rd.read_i32([addr, addr + 4])
    return ((hi & 0xFFFFFFFF) << 32) | (lo & 0xFFFFFFFF)


def _dict_get(rd, dic, key, cap=64):
    if not dic:
        return 0
    ents = _q8(rd, dic + 0x18)
    if not ents:
        return 0
    raw = rd.block_bin(ents + 0x20, cap * 0x18)
    for i in range(cap):
        o = i * 0x18
        h = struct.unpack("<i", raw[o + 8:o + 12])[0]
        v = struct.unpack("<Q", raw[o + 0x10:o + 0x18])[0]
        if v == 0:
            break
        if h == key:
            return v
    return 0


def read_sid(rd, pm):
    """PlayerModel -> 携带秘卷 skillID（int）。读不到返回 0。"""
    if not pm or pm < 0x1000:
        return 0
    try:
        dic = _q8(rd, pm + P_SKILLS)
        sm = _dict_get(rd, dic, AID_SCROLL)
        if not sm:
            return 0
        return int(rd.read_i32([sm + SM_ID])[0])
    except Exception:
        return 0


def feat_of(sid, prior=True):
    if not sid:
        return PRIOR if prior else {"cd": 0.0, "dmg": 0.0, "ctrl": 0.0,
                                    "name": "", "id": "", "prior": True}
    fam = str(int(sid))[:FAM_LEN]
    v = OFF.get(fam)
    if v:
        return v
    return PRIOR if prior else {"cd": 0.0, "dmg": 0.0, "ctrl": 0.0,
                                "name": "", "id": "", "prior": True}


def _side(sid):
    f = feat_of(sid)
    return [min(1.0, float(f.get("cd") or 0.0) / SCROLL_CD_NORM),
            min(1.0, float(f.get("dmg") or 0.0) / SCROLL_DMG_NORM),
            1.0 if float(f.get("ctrl") or 0.0) > 0 else 0.0], f


def warm(rd, pms, verbose=False, force=False):
    global _LAST
    got = [0, 0]
    for i, nm in enumerate(("self", "opp")):
        pm = int((pms or {}).get(nm) or 0)
        if not pm:
            continue
        sid = _SID.get(pm)
        if force and pm in _SID:
            _SID.pop(pm, None)
            sid = None
        if not sid:
            sid = read_sid(rd, pm)
            if sid:
                _SID[pm] = sid
        got[i] = sid or 0
    if got[0] or got[1]:
        _LAST = tuple(got)
    if verbose:
        print("[obs_scroll] sid self=%s(%s) opp=%s(%s)" % (
            got[0], feat_of(got[0]).get("name"), got[1], feat_of(got[1]).get("name")))
    return tuple(got)


def save_cache(pms, sids, pid=None):
    try:
        d = {}
        if os.path.exists(CACHE_PATH):
            with open(CACHE_PATH, encoding="utf-8") as f:
                d = json.load(f) or {}
        d[str(pid or "?")] = {"pm": {k: int(v or 0) for k, v in (pms or {}).items()},
                              "sid": {k: int(v or 0) for k, v in zip(("self", "opp"), sids)},
                              "name": {k: (feat_of(v).get("name") or "?")
                                       for k, v in zip(("self", "opp"), sids)}}
        with open(CACHE_PATH, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=1)
        return True
    except Exception:
        return False


def read(rd=None, pms=None, snap=None, verbose=False):
    try:
        if rd is None:
            import live_read as LR
            c = LR.reader()
            rd = c.rd
        if not pms:
            pms = {}
            for nm in ("self", "opp"):
                src = (snap or {}).get(nm) or {}
                pms[nm] = src.get("pm") or 0
        # snap 里常没有 'pm'（cd_live.read() 只回槽位），此时从 reader 的 actors 反推
        if not any(pms.values()):
            try:
                import live_read as LR2
                c2 = LR2.reader()
                for nm in ("self", "opp"):
                    a = int((getattr(c2, "actors", None) or {}).get(nm) or 0)
                    if a:
                        pms[nm] = _q8(rd, a + 0x390)
            except Exception:
                pass
        need = any(pms.get(nm) and not _SID.get(int(pms[nm])) for nm in ("self", "opp"))
        if need:
            warm(rd, pms, verbose=verbose)
        vs, fs = _side(_LAST[0])
        vo, fo = _side(_LAST[1])
        v = [float(x) for x in (vs + vo)]
        return {"ok": True, "v": v, "why": [], "sid": _LAST,
                "feat": (fs, fo), "pm": pms}
    except Exception as e:
        return {"ok": False, "v": [0.0] * SCROLL_DIM, "why": ["obs_scroll: %s" % e],
                "sid": _LAST, "feat": (PRIOR, PRIOR), "pm": pms or {}}


def reset():
    global _LAST
    _SID.clear()
    _LAST = (None, None)


def _selftest():
    import sys
    sys.path.insert(0, HERE)
    import live_read as LR
    c = LR.reader()
    st = LR.read(with_cd=False)
    pms = {"self": st["self"]["pm"], "opp": st["opp"]["pm"]}
    sids = warm(c.rd, pms, verbose=True)
    d = read(rd=c.rd, pms=pms)
    print("[obs_scroll] ok=%s dim=%d v=%s" % (d["ok"], len(d["v"]),
          ["%.4f" % x for x in d["v"]]))
    for nm, x in zip(SCROLL_NAMES, d["v"]):
        print("  %-14s %+.4f" % (nm, x))
    for i, nm in enumerate(("self", "opp")):
        print("  [%s] sid=%s %s" % (nm, sids[i], json.dumps(d["feat"][i], ensure_ascii=False)))


if __name__ == "__main__":
    _selftest()
