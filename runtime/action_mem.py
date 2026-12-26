# -*- coding: utf-8 -*-
r"""从 il2cpp 类字段直读双方「当前动作」——本项目观测能力的质变。

## 为什么重要

之前判「我在放什么招 / 对手在干什么」只能靠：
  · 归因窗口猜（下发→扣血固定 500 ms，窗口 24 拍）
  · 帧差看特效（`act_guard` 的 `MIN_DIFF=8.0`）
  · 采集器自己记的 `last_action`（只是「我发了什么」，不是「游戏执行了什么」）

现在直接读游戏自己的状态机：

    KHPlayerActor
      +0x368  AI_Active            int32   1 = AI 控制（训练场木桩）  0 = 玩家控制
      +0x390  m_playerActionCom    ptr     KHPlayerActionComponent
      +0x3a8  m_statusCom          ptr     KHStatusComponent

    KHPlayerActionComponent
      +0x38  m_currentAction       ptr     当前动作对象（IdleAction / DynamicAction / BeHurtAction …）
      +0x40  m_prevAction          ptr     上一个动作对象
      +0x50  m_actionList          ptr     Dictionary<...>

    动作基类（所有 Action 类的前 0x9a 字节布局一致）
      +0x18  m_actor               ptr     所属 actor
      +0x30  m_model               ptr
      +0x38  m_currentActionState  int32
      +0x40  m_actionInfo          ptr
      +0x48  <m_latestVKey>k__BackingField   int32   -1 = 无
      +0x4c  m_actionID_checksum_replace     int32   ★ 动作 ID
      +0x50  m_actionType_checksum_replace   int32   ★ 动作类型
      +0x54  m_flag_checksum_replace         int32
      +0x78  m_skillModel          ptr

## 已实测的 (actionID, actionType) 组合

    (0, 0)  IdleAction      待机
    (4, 2)  DynamicAction   普攻（一次普攻就是 4）
    (6, 3)  BeHurtAction    受击
    (38, 2) DynamicAction   技能一（炎凰燎云破）

★ 关键推论：**`actionID` 就是技能表里的 `actionID`**，可以从
  `models/ninja_official.json` / 技能组（`KH.SkillGroup`）反查动作名，
  不需要再靠实测反推。

## 用法

    import action_mem
    st = action_mem.read()          # 一次性读双方
    print(st["self"]["name"], st["self"]["aid"], st["opp"]["name"])

    action_mem.calibrate(act)       # 逐招按下，记录 aid，落盘 models/action_ids.json
"""
import json
import os
import struct
import time

import nrtread as NR
import relaunch as R

HERE = os.path.dirname(os.path.abspath(__file__))
CACHE = os.path.join(HERE, "..", "models", "action_ids.json")

ACTOR_AI_ACTIVE = 0x368
ACTOR_ACTION_COM = 0x390
ACTOR_STATUS_COM = 0x3A8
AC_CURRENT = 0x38
AC_PREV = 0x40
AC_LIST = 0x50
# 动作基类字段
A_ACTOR = 0x18
A_MODEL = 0x30
A_STATE = 0x38
A_INFO = 0x40
A_VKEY = 0x48
A_ACTION_ID = 0x4C
A_ACTION_TYPE = 0x50
A_FLAG = 0x54
A_SKILL_MODEL = 0x78

_NC = {}
_RD = None
_PID = None
_ACTORS = None          # [(addr, ai_active), ...]


# ---------------------------------------------------------------- 底层读取
def reader(retry=3):
    global _RD, _PID
    p = int(R.pid())
    for _ in range(retry):
        try:
            if _RD is None:
                _RD = NR.open_reader()
            if int(_RD.pid()) != p:
                _RD.set_pid(p)
                _ACTORS = None
            _PID = p
            return _RD
        except Exception:
            try:
                NR.reset_reader()
            except Exception:
                pass
            _RD = None
            time.sleep(0.4)
    raise RuntimeError("nrtread 连不上（游戏可能没起）")


def reset():
    global _ACTORS
    _ACTORS = None
    _NC.clear()


def _u64(rd, a):
    if a < 0x1000 or a > 0x7FFFFFFFFFFF:
        return 0
    try:
        b = rd.block_bin(a, 8)
    except Exception:
        return 0
    return struct.unpack_from("<Q", b, 0)[0] if b and len(b) == 8 else 0


def _i32(rd, a):
    try:
        b = rd.block_bin(a, 4)
    except Exception:
        return None
    return struct.unpack_from("<i", b, 0)[0] if b and len(b) == 4 else None


def _cstr(rd, s, maxlen=48):
    """读 C 字符串。★ 注意：klass+0x10 存的是**指向 name 的指针**，不是 name 本身。"""
    if s in _NC:
        return _NC[s]
    v = None
    if 0x1000 < s < 0x7FFFFFFFFFFF:
        try:
            b = rd.block_bin(s, maxlen)
        except Exception:
            b = None
        if b:
            z = b.find(b"\x00")
            if 0 < z < maxlen:
                t = b[:z]
                if all(32 <= ch < 127 for ch in t):
                    v = t.decode("ascii")
    _NC[s] = v
    return v


def klass_name(rd, obj):
    k = _u64(rd, obj)
    if k < 0x1000:
        return None, 0
    return _cstr(rd, _u64(rd, k + 0x10)), k


# ---------------------------------------------------------------- actor 发现
def actors(force=False):
    """返回 [(addr, ai_active)]，按 [对手, 我方] 排序（AI_Active=1 是 AI 侧）。"""
    global _ACTORS
    if _ACTORS and not force:
        return _ACTORS
    rd = reader()
    import semantic as SEM
    # ★ limit 必须够大：KHPlayerActor 实例有 200 个，真正带 KHStatusComponent 的
    # 两个（我方/对手）经常排在 8 名之后。原来 limit=8 只会返回 1 个 actor，
    # 导致 transform.calibrate() 拿不到 self_actor（2026-11-10 修）。
    _, insts = SEM.klass_of("KHPlayerActor", top=1, limit=256)
    out = []
    for a in insts:
        st = _u64(rd, a + ACTOR_STATUS_COM)
        if not st:
            continue
        snm, _ = klass_name(rd, st)
        if snm != "KHStatusComponent":
            continue
        ai = _i32(rd, a + ACTOR_AI_ACTIVE)
        if ai not in (0, 1):
            continue
        out.append((a, ai))
    out.sort(key=lambda x: -x[1])       # AI_Active=1 排前面
    _ACTORS = out
    return out


def _action_of(rd, actor, which="cur"):
    ac = _u64(rd, actor + ACTOR_ACTION_COM)
    if not ac:
        return None
    off = AC_CURRENT if which == "cur" else AC_PREV
    ap = _u64(rd, ac + off)
    if not ap:
        return {"ptr": 0, "name": None, "aid": None, "type": None,
                "flag": None, "vkey": None}
    nm, kl = klass_name(rd, ap)
    b = None
    try:
        b = rd.block_bin(ap + A_VKEY, 16)
    except Exception:
        pass
    vk = aid = at = fl = None
    if b and len(b) == 16:
        vk, aid, at, fl = struct.unpack_from("<4i", b, 0)
    return {"ptr": ap, "klass": kl, "name": nm, "aid": aid, "type": at,
            "flag": fl, "vkey": vk}


def read():
    """返回 {'self': {...}, 'opp': {...}, 'actors': [...]}

    self / opp 里含 cur（当前动作）、prev（上一动作）、ai_active、actor 地址。
    ★ AI_Active=1 判为「对手」（训练场木桩是 AI 驱动）；若两个都是 1 或都是 0，
      用 `actors()` 的顺序兜底（第一个当对手）。
    """
    rd = reader()
    acts = actors()
    out = {"actors": [{"addr": a, "ai": ai} for a, ai in acts], "self": None, "opp": None}
    if not acts:
        return out
    recs = []
    for a, ai in acts:
        recs.append({
            "addr": a, "ai_active": ai,
            "cur": _action_of(rd, a, "cur"),
            "prev": _action_of(rd, a, "prev"),
        })
    out["opp"] = recs[0]
    out["self"] = recs[1] if len(recs) > 1 else recs[0]
    return out


def aid_seq(actor, hz=20.0, secs=1.0):
    """连续采样 aid 序列（去重后仍保留顺序），用于看动作切换。"""
    rd = reader()
    n = max(1, int(hz * secs))
    seq = []
    for _ in range(n):
        a = _action_of(rd, actor, "cur")
        v = (a["name"], a["aid"], a["type"])
        if not seq or seq[-1] != v:
            seq.append(v)
        time.sleep(1.0 / hz)
    return seq


# ---------------------------------------------------------------- 标定
def calibrate(act, idxs=None, hold=1.2, settle=2.0):
    """逐个按下 idx，记录 (actionID, actionType, 类名) 的首次出现。

    `models/action_ids.json` 落盘，pid 变即失效。
    """
    import nrt_hold as H
    from nrt_actions import ACTION_NAMES
    idxs = idxs if idxs is not None else list(range(9, 22))
    rd = reader()
    acts = actors(force=True)
    if len(acts) < 2:
        raise RuntimeError("只找到 %d 个 actor，无法标定" % len(acts))
    me = acts[1][0]          # AI_Active=0 = 玩家
    table = {}
    old = {}
    if os.path.exists(CACHE):
        try:
            with open(CACHE, "r", encoding="utf-8") as f:
                old = json.load(f)
            if old.get("pid") == int(R.pid()):
                table = old.get("aid", {})
        except Exception:
            old, table = {}, {}
    print("[calibrate] pid=%d me=%#x 已知 %d 条" % (int(R.pid()), me, len(table)))
    for idx in idxs:
        nm = ACTION_NAMES[idx] if idx < len(ACTION_NAMES) else "idx%d" % idx
        H.press(act, idx)
        t0 = time.time()
        seen = []
        while time.time() - t0 < hold:
            a = _action_of(rd, me, "cur")
            key = (a["aid"], a["type"], a["name"])
            if a["aid"] is not None and a["aid"] != 0:
                if not seen or seen[-1] != key:
                    seen.append(key)
            time.sleep(0.05)
        for aid, at, cname in seen:
            k = "%d/%d" % (aid, at)
            if k not in table:
                table[k] = {"actions": [], "classes": []}
            if nm not in table[k]["actions"]:
                table[k]["actions"].append(nm)
            if cname and cname not in table[k]["classes"]:
                table[k]["classes"].append(cname)
        print("  [%2d] %-8s → %s" % (idx, nm, seen if seen else "无动作"))
        time.sleep(settle)
    data = {"pid": int(R.pid()), "t": time.time(), "aid": table}
    os.makedirs(os.path.dirname(CACHE), exist_ok=True)
    with open(CACHE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    print("[calibrate] 写入 %s（%d 条）" % (os.path.basename(CACHE), len(table)))
    return table


def name_of(aid, atype=None):
    """按 actionID(+type) 反查动作名，未知返回 None。"""
    if aid is None:
        return None
    if not os.path.exists(CACHE):
        return None
    try:
        with open(CACHE, "r", encoding="utf-8") as f:
            d = json.load(f)
    except Exception:
        return None
    if d.get("pid") != int(R.pid()):
        return None
    tab = d.get("aid", {})
    if atype is not None:
        hit = tab.get("%d/%d" % (aid, atype))
        if hit:
            return hit["actions"][0] if hit.get("actions") else None
    for k, v in tab.items():
        if k.split("/")[0] == str(aid):
            return v["actions"][0] if v.get("actions") else None
    return None


if __name__ == "__main__":
    import sys
    if "--cal" in sys.argv:
        import nrtnet
        c = nrtnet.ActClient()
        try:
            calibrate(c)
        finally:
            try:
                c.close()
            except Exception:
                pass
    else:
        st = read()
        print("pid %d" % int(R.pid()))
        for side in ("self", "opp"):
            r = st[side]
            if not r:
                print("  %s: 无" % side)
                continue
            c, p = r["cur"], r["prev"]
            print("  %-4s actor=%#x AI_Active=%d  cur=[%s] aid=%s type=%s flag=%s  "
                  "prev=[%s] aid=%s"
                  % (side, r["addr"], r["ai_active"], c["name"], c["aid"], c["type"],
                     c["flag"], p["name"], p["aid"]))
