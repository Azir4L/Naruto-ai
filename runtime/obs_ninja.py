# -*- coding: utf-8 -*-
"""obs_ninja.py —— 忍者身份 / 招式特征 / 秘卷品种 观测（NINJA_DIM = 24，永不抛异常）

用户要求（m01702）：「对手的上场忍者的各项忍者信息（技能与普攻特点，秘卷功能）是否也在
观测维度内？如果没有我建议加进去。」

口径（2026-12-13 02:4x 定稿）：
  身份**不用 resID one-hot**。1365 个 resID，新忍者全 0，BC 学不到东西；
  用「招式节奏 + 打击范围」这些**连续量**当指纹，才是策略相关的身份。

  每侧 10 维（共 20）：
    cd_total skill1 / skill2 / skill3 / ult / scroll / summon / sub
        ← 招式品种指纹。实测 self skill2 = 30 帧、opp skill2 = 300 帧、秘卷 750 帧、
          替身 450 帧、通灵 600 帧、技能一 360 帧。**同一槽不同忍者 CD 不同**，
          这本身就是「对手这招多久能再用」的决策信息。
    reach_med / 8      ← models/ninja_feat.json（离线从 box_tables 统计）
    reach_p90 / 8
    grab (0/1)         ← 该忍者的招里有没有抓取（抓取第一击无视地板保护）
  跨侧 4 维（共 24）：
    gap_self_atk = clamp((dist - self reach_med)/4, -1, 1)  负=我的普攻此刻能碰到
    gap_opp_atk  = clamp((dist - opp  reach_med)/4, -1, 1)  负=对方的普攻能碰到我
    reach_diff   = clamp((opp reach_med - self reach_med)/8, -1, 1)
    dash_any     = 双方任一有冲刺/突进招

  为什么用 reach_med 不用 reach_max：实测 reach_max 常被只出现 1~2 帧的浮空/特效招
  污染（90464 attack_313 = 12.0 只有 2 帧、90237_p attack_403 = 15.05 只有 1 帧）。
  reach_med 才是「常态打击距离」。三个分位数都给出，让网络自己学信哪个。

对外：
  NINJA_DIM / NINJA_NAMES
  def read(snap, dist=None, resid_self=None, resid_opp=None) -> {'ok','v','why','resid','feat'}
      snap = cd_live.read() 的返回（{'self':{slot:{total,...}},'opp':{...}}），
             或者 live_fast.frame()（两者都含 [side][slot]['total']，本函数只认这个）。
  def warm(rd, actors, verbose=False) -> (resid_self, resid_opp)
      actors = {'self':actor_addr,'opp':actor_addr}；从 actor+0x80 读 il2cpp String。
      一局只调一次（resID 同局不变）。
  def feat_of(resid) -> dict
"""
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
FEAT_PATH = os.path.join(ROOT, "models", "ninja_feat.json")

CD_NORM = 1200.0      # 40 s × 30 fps（最大秘卷 CD）
SUB_NORM = 600.0
REACH_NORM = 8.0
GAP_NORM = 4.0
NINJA_DIM = 24
A_RESID = 0x80        # KHPlayerActor::m_resID（il2cpp String）

SIDE_CD = ("skill1", "skill2", "skill3", "ult", "scroll", "summon", "sub")

# ★ 2026-12-13 04:5x 修：名字顺序必须与 read() 里 v = vs + vo + cross 的**逐侧**排布一致。
#   旧写法是「按特征分组」（s_cd*7, o_cd*7, s/o reach_med, ...），而向量是
#   （s: 7 槽 CD + reach_med + reach_p90 + grab）+（o: 同）⇒ 位 7 起全部错位，
#   打印出来会看到 "o_cd_skill1 0.5000"（其实是 s_reach_med=4.0/8）。
#   网络不在乎顺序，但人读日志会被骗，所以修名字而不是改向量（已有 obs76 日志不变）。
NINJA_NAMES = tuple(
    ["%s_%s" % (s, n) for s in ("s", "o")
     for n in (["cd_%s" % k for k in SIDE_CD]
               + ["reach_med", "reach_p90", "grab"])]
    + ["gap_self_atk", "gap_opp_atk", "reach_diff", "dash_any"]
)
assert len(NINJA_NAMES) == NINJA_DIM

FEAT = {}
try:
    with open(FEAT_PATH, encoding="utf-8") as _f:
        FEAT = json.load(_f)
except Exception:
    FEAT = {}

_EMPTY = {"reach_med": 0.0, "reach_p90": 0.0, "reach_max": 0.0, "dash_n": 0, "grab_n": 0,
          "n_clip": 0, "n_atk": 0}

# actor 地址 -> resID。同局内 actor 不变，跨局换忍者才会变。
_RESID = {}
# ★ 2026-12-13 02:5x 修：warm() 读到的两侧 resID 同时记在模块级，供 read() 兜底。
#   事故：autoplay 只调 warm_cd()（不把返回值传给 read），于是 read() 里
#   resid_self/resid_opp 全是 None → feat_of(None) 返回 _EMPTY → 66..71
#   （reach_med/p90/grab）与 72..75（跨侧派生）在真实日志里全 0，
#   而 s_/o_ 的 7 个 CD 位是好的（它们不依赖 resid）。
#   ⇒ 只保证 14/24 维有值，剩下 10 维静默死掉。
_LAST = (None, None)


def _build_prior():
    """未知忍者用的「典型值」先验：全表逐字段取中位数。

    ★ 2026-12-13 04:4x 加。原来查不到就返回全 0，而 reach_med=0 在 `_side` 里会
      变成「这个忍者打不到任何人」（gap_self_atk=(dist-0)/4 恒 +1），比「不知道」
      更糟：网络会把「未知对手」学成「超远程」。宁可用中位数当先验并打标记。
    """
    rs = [f for f in FEAT.values() if (f.get("reach_med") or 0) > 0]
    if not rs:
        return dict(_EMPTY)
    def med(key):
        v = sorted(float(f.get(key) or 0) for f in rs)
        return v[len(v) // 2]
    return {"reach_med": med("reach_med"), "reach_p90": med("reach_p90"),
            "reach_max": med("reach_max"),
            "dash_n": int(med("dash_n")), "grab_n": int(med("grab_n")),
            "n_clip": int(med("n_clip")), "n_atk": int(med("n_atk")),
            "prior": True}


_PRIOR = _build_prior()


def feat_of(resid, prior=True):
    """resID -> 招式特征。兼容 _p 后缀与数字变式后缀。

    prior=True：查不到时返回全表中位数先验（带 `prior: True` 标记），不是全 0。
    prior=False：查不到返回全 0（老口径，仅用于离线对比）。
    """
    if not resid:
        return _PRIOR if prior else _EMPTY
    r = str(resid)
    if r in FEAT:
        return FEAT[r]
    if r.endswith("_p") and r[:-2] in FEAT:
        return FEAT[r[:-2]]
    base = r.split("_")[0]
    if base in FEAT:
        return FEAT[base]
    # 带数字变式后缀（90056402 → 90056）
    if "_" in r:
        head = r.split("_")[0]
        for L in range(len(head), 3, -1):
            if head[:L] in FEAT:
                return FEAT[head[:L]]
    return _PRIOR if prior else _EMPTY


def _q8(rd, addr):
    if not addr or addr < 0x1000:
        return 0
    lo, hi = rd.read_i32([addr, addr + 4])
    return ((hi & 0xFFFFFFFF) << 32) | (lo & 0xFFFFFFFF)


def _il2cpp_str(rd, sptr):
    """il2cpp String: +0x10 int32 字符数，+0x14 UTF-16LE。读不到返回 None。"""
    if not sptr or sptr < 0x1000:
        return None
    try:
        n = rd.read_i32([sptr + 0x10])[0]
    except Exception:
        return None
    if not (0 < n < 64):
        return None
    try:
        raw = rd.block_bin(sptr + 0x14, n * 2)
    except Exception:
        return None
    try:
        return raw.decode("utf-16-le", "ignore").strip("\x00") or None
    except Exception:
        return None


def warm(rd, actors, verbose=False, force=False):
    """从 actor+0x80 读两侧 resID（一局一次，约 30 ms）。失败返回 (None,None)。

    force=True 时忽略按 actor 地址缓存的值重读：复现里/换回合后 actor 地址会被新角色复用，
    旧缓存会把上一局的 resID 带到新角色上（2026-12-15 精彩战报 rd1 opp 实测 90448_1）。
    """
    got = [None, None]
    for i, nm in enumerate(("self", "opp")):
        a = int((actors or {}).get(nm) or 0)
        if not a:
            continue
        r = None if force else _RESID.get(a)
        if not r:
            try:
                r = _il2cpp_str(rd, _q8(rd, a + A_RESID))
            except Exception:
                r = None
            if r:
                _RESID[a] = r
            elif force:
                _RESID.pop(a, None)
        got[i] = r
    if verbose:
        print("[obs_ninja] resid self=%s opp=%s" % tuple(got))
    global _LAST
    if got[0] or got[1]:
        _LAST = tuple(got)
    return tuple(got)


def warm_cd(verbose=False, pms=None):
    """拿 rd+actors 读两侧 resID（一局一次，零扫描）。

    pms（★ 2026-12-13 13:3x）：实战（PVP）里 LR.reader() 不带 pms 会走 resolve
    → 必 scan-miss。调方已从 fighter table 拿到 pm 时传进来即可。

    ★ 2026-12-13 04:4x 修：原来只遍历 `cd_live._CACHE`，而 `fast_build.build()`
      不往 _CACHE 里塞 CD 实例 ⇒ 走 fast_build 路径时 _CACHE 恒空 ⇒ 这里恒返回
      (None, None) ⇒ feat_of(None)=_EMPTY ⇒ 24 维里 reach_med/p90/grab/跨侧 10 维
      全 0（实测换对手到大蛇丸 90524 时才暴露）。
      现在的顺序：cd_live._CACHE → live_read.reader()（同一份 CD，内含 actors）。
    """
    # 1) 老路径：cd_live 模块级实例缓存
    try:
        import cd_live as CL
        for inst in (CL._CACHE or {}).values():
            got = warm(inst.rd, getattr(inst, "actors", None), verbose=verbose)
            if got[0] or got[1]:
                return got
    except Exception as e:
        if verbose:
            print("[obs_ninja] warm_cd(cd_live) 失败:", e)
    # 2) 新路径：live_read 的共享 CD（fast_build 也走这条链）
    try:
        import live_read as LR
        c = LR.reader(pms=pms) if pms else LR.reader()
        if c is not None and getattr(c, "actors", None):
            got = warm(c.rd, c.actors, verbose=verbose)
            if got[0] or got[1]:
                return got
    except Exception as e:
        if verbose:
            print("[obs_ninja] warm_cd(live_read) 失败:", e)
    return (None, None)


def warm_from(rd, actors, verbose=False, force=False):
    """调用方已有 rd+actors（fast_build / autoplay）时直接喂进来，省一次连接解析。"""
    try:
        return warm(rd, actors, verbose=verbose, force=force)
    except Exception as e:
        if verbose:
            print("[obs_ninja] warm_from 失败:", e)
        return (None, None)


def set_resid(rs, ro, verbose=False):
    """外部已从 fast_build 状态拿到 resID 时直接种进来（不碰内存）。"""
    global _LAST
    if rs or ro:
        _LAST = (rs if rs is not None else _LAST[0], ro if ro is not None else _LAST[1])
        if verbose:
            print("[obs_ninja] set_resid ->", _LAST)
    return _LAST


def _cd_total(side_info, slot):
    """取某槽的 CD 总帧数。两种快照形状都要认（2026-12-13 04:0x 修）：

        · live_fast.frame() / live_read.read()：{'self': {..., 'cd': {'skill1': {'total':360}}}}
        · 老 cd_live.read()：{'self': {'skill1': {'total':360}}}

    ★ 修复前只认第二种，而 autoplay 传的是 live_fast/live_read 的帧 ⇒ 7 个 CD 槽全读 0，
      于是 obs_ninja 的 24 维里只剩 reach/grab/跨侧 10 维有值，前 14 维静默死掉。
    """
    try:
        si = side_info or {}
        blk = si.get("cd")
        if not isinstance(blk, dict):
            blk = si          # 老形状：槽直接在 side 下
        v = (blk.get(slot) or {}).get("total")
        v = float(v) if isinstance(v, (int, float)) else 0.0
        return v if v > 0.0 else 0.0
    except Exception:
        return 0.0


def _clamp(x, lo=-1.0, hi=1.0):
    return lo if x < lo else (hi if x > hi else x)


def _side(resid, info):
    f = feat_of(resid)
    v = [min(1.0, _cd_total(info, k) / (SUB_NORM if k == "sub" else CD_NORM)) for k in SIDE_CD]
    v.append(min(1.0, float(f.get("reach_med") or 0.0) / REACH_NORM))
    v.append(min(1.0, float(f.get("reach_p90") or 0.0) / REACH_NORM))
    v.append(1.0 if int(f.get("grab_n") or 0) > 0 else 0.0)
    return v, f


def read(snap, dist=None, resid_self=None, resid_opp=None):
    """snap = cd_live.read() 或 live_fast.frame()。返回 {'ok','v'(24),'why','resid','feat'}。"""
    try:
        s = (snap or {}).get("self") or {}
        o = (snap or {}).get("opp") or {}
        # ★ 调用方没传 resid 时用 warm() 记下的（同局恒定），否则 reach/grab 全 0。
        if resid_self is None:
            resid_self = _LAST[0]
        if resid_opp is None:
            resid_opp = _LAST[1]
        vs, fs = _side(resid_self, s)
        vo, fo = _side(resid_opp, o)
        d = 0.0 if dist is None else float(dist)
        rms = float(fs.get("reach_med") or 0.0)
        rmo = float(fo.get("reach_med") or 0.0)
        cross = [
            _clamp((d - rms) / GAP_NORM),
            _clamp((d - rmo) / GAP_NORM),
            _clamp((rmo - rms) / REACH_NORM),
            1.0 if (int(fs.get("dash_n") or 0) > 0 or int(fo.get("dash_n") or 0) > 0) else 0.0,
        ]
        v = [float(x) for x in (vs + vo + cross)]
        return {"ok": True, "v": v, "why": [], "resid": (resid_self, resid_opp),
                "feat": (fs, fo)}
    except Exception as e:
        return {"ok": False, "v": [0.0] * NINJA_DIM, "why": ["obs_ninja: %s" % e],
                "resid": (resid_self, resid_opp), "feat": (_EMPTY, _EMPTY)}


def _selftest():
    import sys
    sys.path.insert(0, HERE)
    import cd_live as CL
    import cd_live as _C
    snap = CL.read(verbose=True)
    inst = (CL._CACHE or {}).get(snap.get("pid"))
    rs = ro = None
    if inst is not None:
        rs, ro = warm(inst.rd, inst.actors, verbose=True)
    d = read(snap, dist=None, resid_self=rs, resid_opp=ro)
    print("[obs_ninja] ok=%s dim=%d nonzero=%d why=%s" % (d["ok"], len(d["v"]),
          sum(1 for x in d["v"] if x != 0.0), d["why"]))
    for nm, x in zip(NINJA_NAMES, d["v"]):
        print("  %-16s %+.4f" % (nm, x))
    print("[feat self]", json.dumps(d["feat"][0], ensure_ascii=False))
    print("[feat opp ]", json.dumps(d["feat"][1], ensure_ascii=False))


if __name__ == "__main__":
    _selftest()
