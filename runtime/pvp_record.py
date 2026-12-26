# -*- coding: utf-8 -*-
"""PVP 记录器 v10：带「假活自愈」的连续录制。

与 v9 (_pvp_rec9.py) 的差别（2026-12-13 15:3x）：
  v9 建链一次就一路录，链路塌了（frame 冻结 / pos 变 31329.77 / CD 只剩两槽）
  也照录 —— 实测 861 拍里 830 拍是假活。v10 加三件事：
    1) 每拍过 live_valid.check()，打 live_ok/live_why；
    2) 连续 >= 2 拍无效 → 作废实例、重扫 fighter table、重建（这覆盖「准备阶段 pm
       和真正开打后 pm 不同」的情况，也是昨天塌链后没能恢复的原因）；
    3) 记录 pms/actor 指纹，换局/换人一目了然。

环境变量：PVP_SECS(默认 420)  PVP_OUT(默认 .tmp/_pvp_rec10.jsonl)
"""
import os, sys, time, json
sys.path.insert(0, "runtime")
import adb_path
os.environ["NRT_ADB"] = adb_path.find_adb()
os.environ["NRT_SERIAL"] = "emulator-5554"
import numpy as np
import cd_live as CL, duel_ready as DR, live_read as LR
import obs_contract as OC, obs_opp as OO, obs_ext as OX
import field_norm as FN
import live_valid as LV

SECS = float(os.environ.get("PVP_SECS", "420"))
OUT = os.environ.get("PVP_OUT", ".tmp/_pvp_rec10.jsonl")
HIT_RANGE, DIST_NORM = 1.6, 12.0
BAD_REBUILD = 2          # 连续多少拍无效就重建


def clip01(x):
    try:
        x = float(x)
    except Exception:
        return 0.0
    if x != x:
        return float("nan")
    return max(0.0, min(1.0, x))


# ★ 2026-12-13 17:0x：v[23] no_hit_time 补真值。
#   生产口径见 runtime/nrt_env.py:718-719 / :771（no_hit = now - last_hit_t，
#   last_hit_t 在「对手掉血」时刷新 :668-672，reset 时 = time.time() :935）。
#   探针 v10 之前写死 0.0，导致 627 拍里这一维恒死（DEAD_ENDS AL4）。
_HITST = {"last_hit_t": None}


def _no_hit_norm(S, O, now=None, state=None):
    """返回 v[23] = clip01((now - last_hit_t)/10.0)，与生产口径一致。

    state=None 用模块级 _HITST（旧调用兼容）；离线/在线共用构建器必须传自己的
    状态字典 + 记录里的 t，否则结果会依赖 wall clock 和调用历史（P1-6）。
    """
    st = _HITST if state is None else state
    now = time.time() if now is None else now
    try:
        ho = float(O.get("hp_ratio"))
    except Exception:
        ho = None
    prev = st.get("prev_opp")
    if ho is not None and prev is not None and (prev - ho) > 1e-4:
        st["last_hit_t"] = now
    if ho is not None:
        st["prev_opp"] = ho
    t0 = st.get("last_hit_t")
    if t0 is None:
        return 0.0
    return clip01((now - t0) / 10.0)


def build24(S, O, now=None, state=None):
    hp_s, hp_o = S.get("hp_ratio"), O.get("hp_ratio")
    ch_s, ch_o = S.get("orbs"), O.get("orbs")
    s, o = S.get("pos"), O.get("pos")
    v = np.zeros(OC.STATE_DIM, np.float32)
    v[0] = clip01(hp_s); v[1] = clip01(hp_o)
    v[2] = float(np.clip((hp_s or 0) - (hp_o or 0), -1, 1))
    v[3] = clip01((ch_s if ch_s is not None else 0) / 4.0)
    v[4] = clip01((ch_o if ch_o is not None else 0) / 4.0)
    loc = {}
    if s and o:
        try:
            du, dv = FN.norm_uv(tuple(s)); ou, ov = FN.norm_uv(tuple(o))
            rs, rc = FN.rel_dir(tuple(s), tuple(o))
            dist = float(FN.ground_dist(tuple(s), tuple(o)))
        except Exception:
            return v, {}
        loc = {"dist": dist, "self_xyz": tuple(s), "opp_xyz": tuple(o),
               "rel_sin": rs, "rel_cos": rc}
        v[5] = 1.0 if dist < HIT_RANGE else 0.0
        v[15] = clip01(du); v[16] = clip01(dv); v[17] = clip01(ou); v[18] = clip01(ov)
        v[19] = clip01(dist / DIST_NORM); v[20] = float(rc); v[21] = float(rs)
    else:
        v[5] = v[15] = v[16] = v[17] = v[18] = v[19] = v[20] = v[21] = np.nan
    scd = S.get("cd") or {}
    sub = scd.get("sub") or {}
    if sub.get("total"):
        v[7] = clip01(float(sub.get("left") or 0) / max(1.0, float(sub["total"])))
        v[6] = 1.0 if sub.get("ready") else 0.0
    else:
        v[6] = 0.0; v[7] = 1.0
    for i, sl in ((8, "attack"), (9, "skill1"), (10, "skill2"), (11, "skill3"),
                  (12, "sub"), (13, "summon"), (14, "scroll")):
        v[i] = 1.0 if (scd.get(sl) or {}).get("ready") else 0.0
    v[22] = 0.0                 # opp_protect：生产代码同样写死 0.0（nrt_env.py:770）
    v[23] = _no_hit_norm(S, O, now=now, state=state)   # no_hit_time：真值，不再是 0.0
    return v, loc


def bvec(bits):
    return np.asarray([0.0 if b is None else (1.0 if b else 0.0) for b in bits], np.float32)


def acquire(c_ref):
    """重扫 fighter table 拿 pms。返回 (pms, tabs) 或 (None, tabs)。"""
    p = DR._pid()
    if not p:
        return None, []
    tabs = DR.tables_from_cop(c_ref[0], DR._COPBUF.get("cop") or [])
    pms = DR.pms_from_tabs(c_ref[0], tabs)
    return pms, tabs


def main():
    DR.start_scanner(verbose=False)
    t0 = time.time()
    c_ref = [None]
    pms = None
    p = 0
    tabs = []
    while time.time() - t0 < 300 and pms is None:
        p = DR._pid()
        if not p:
            time.sleep(0.4); continue
        if c_ref[0] is None or c_ref[0].pid != p:
            CL._CACHE.clear(); c_ref[0] = CL.CD(pid=p)
        pms, tabs = acquire(c_ref)
        if not pms:
            time.sleep(0.3)
    if pms is None:
        print("[w] 300 s 内没拿到 pms（不在对局？）", flush=True)
        return 1
    LR.set_pms(pms)
    print("[pms] self=0x%x opp=0x%x  how=%s" % (pms["self"], pms["opp"], pms.get("_how")),
          flush=True)

    import live_fast as LF, obs_hit as OH, obs_ninja as ONJ, obs_scroll as OSC

    def rebuild(why):
        try:
            CL._CACHE.clear()
        except Exception:
            pass
        try:
            LR.set_pms(None)
            LR._LR.pop("c", None)
        except Exception:
            pass
        tb = time.time()
        for _ in range(40):          # 最多等 12 s
            _p = DR._pid()
            if not _p:
                time.sleep(0.3); continue
            if c_ref[0] is None or c_ref[0].pid != _p:
                CL._CACHE.clear(); c_ref[0] = CL.CD(pid=_p)
            _pms, _tabs = acquire(c_ref)
            if _pms:
                LR.set_pms(_pms)
                _f = LF.Fast(_p)
                try:
                    _f.build(verbose=False, pms=_pms)
                except Exception as e:
                    print("[rebuild] build 失败 %r" % (e,), flush=True)
                    time.sleep(0.3); continue
                try:
                    ONJ.warm_cd(verbose=False, pms=_pms)
                except Exception:
                    pass
                print("[rebuild] %s → 新 pms self=0x%x opp=0x%x（%.2f s，tabs=%d）"
                      % (why, _pms["self"], _pms["opp"], time.time() - tb, len(_tabs)),
                      flush=True)
                return _f, _pms
            time.sleep(0.3)
        print("[rebuild] %s → 12 s 内没重建成功" % (why,), flush=True)
        return None, None

    f = LF.Fast(p)
    tb = time.time(); f.build(verbose=False, pms=pms)
    print("[build] %.2f s" % (time.time() - tb), flush=True)
    try:
        ONJ.warm_cd(verbose=False, pms=pms)
    except Exception as e:
        print("[warm_cd] %r" % (e,), flush=True)

    fh = open(OUT, "w", encoding="utf-8")
    prev = None
    n = 0
    n_ok = n_bad = 0
    bad_run = 0
    n_rebuild = 0
    seen = {"pos": False, "cdL_s": False, "hp": False, "aid": False, "atk": False}
    last_live = None
    while time.time() - tb < SECS:
        try:
            fr = f.frame()
        except Exception as e:
            print("[frame EXC] %r" % (e,), flush=True)
            fr = None
        ok_live, why_live = (False, "no-frame") if not fr else LV.check(fr)
        if fr and fr.get("ok") is False:
            ok_live, why_live = False, "frame-not-ok"

        if not ok_live:
            n_bad += 1
            bad_run += 1
            if bad_run == 1 or (bad_run % 40) == 1:
                print("[live] ⚠ %s（连续 %d 拍）%s"
                      % (why_live, bad_run, LV.describe(fr) if fr else "no-frame"), flush=True)
            if bad_run >= BAD_REBUILD:
                n_rebuild += 1
                _f, _pms = rebuild("%s×%d" % (why_live, bad_run))
                if _f is not None:
                    f, pms = _f, _pms
                bad_run = 0
            time.sleep(0.2)
            continue

        bad_run = 0
        n_ok += 1
        S, O = fr["self"], fr["opp"]
        v24, loc = build24(S, O)
        bs, bo = OO.self_cd_bits(fr), OO.opp_cd_bits(fr)
        v34 = np.concatenate([v24, bvec(bs)])
        v35 = np.concatenate([v34, np.asarray(
            [1.0 if ((S.get("cd") or {}).get("sub", {}).get("ready")) else 0.0], np.float32)])
        rows = {"i": n, "t": round(time.time() - tb, 3), "frame": fr.get("frame"),
                "live_ok": True, "live_why": None,
                "pm": [S.get("pm"), O.get("pm")],
                "hp": [S.get("hp"), O.get("hp")],
                "hp_ratio": [S.get("hp_ratio"), O.get("hp_ratio")],
                "pos": [list(S.get("pos") or []), list(O.get("pos") or [])],
                "aid": [S.get("aid"), O.get("aid")], "atk": [S.get("atk"), O.get("atk")],
                "orbs": [S.get("orbs"), O.get("orbs")],
                "cdL_s": {k: v.get("left") for k, v in (S.get("cd") or {}).items()},
                "cdL_o": {k: v.get("left") for k, v in (O.get("cd") or {}).items()},
                "v24": [None if x != x else round(float(x), 4) for x in v24],
                "v34_tail": [round(float(x), 1) for x in v34[24:]],
                "ok24": bool(OC.check(v24)[0]), "ok34": bool(OC.check_ext(v34)[0]),
                "ok35": bool(OC.check_ext(v35)[0])}
        try:
            me, them = loc.get("self_xyz"), loc.get("opp_xyz")
            v42 = OX.to42(v34, me, them, float(v24[0]), float(v24[0]), None, 0,
                          atk_hold=0, hp_dropped=False, ult_active=False,
                          opp_air_lv=OX.air_level(OX.height_of(them) if them else 0.0, 0, None),
                          opp_height=max(0.0, OX.height_of(them) if them else 0.0),
                          self_age=999, self_busy=False, drop_busy=False)
            rows["ok42"] = bool(OX.check42(v42)[0])
            v44 = OO.to44(v34, bo); rows["ok44"] = bool(OO.check44(v44)[0])
            hr = OH.read(st=OH.st_from_fast(f), allow_scan=False)
            rows["hit_ok"] = bool(hr.get("ok"))
            v52 = None
            if hr.get("ok"):
                v52 = np.concatenate([np.asarray(v42, np.float32),
                                      np.asarray(hr["v"], np.float32)])
                rows["ok52"] = True
            nr = ONJ.read(fr, dist=loc.get("dist"))
            rows["ninja_ok"] = bool(nr.get("ok"))
            rows["v76_tail"] = [round(float(x), 4) for x in nr["v"]] if nr.get("ok") else None
            if nr.get("ok") and v52 is not None:
                rows["ok76"] = True
                sr = OSC.read()
                sv = sr.get("v") if isinstance(sr, dict) else sr
                if sv is not None and len(sv) == OSC.SCROLL_DIM:
                    rows["ok82"] = True
                    rows["v_scroll"] = [round(float(x), 4) for x in sv]
        except Exception as e:
            rows["exc"] = "%s: %s" % (type(e).__name__, str(e)[:120])
        fh.write(json.dumps(rows, ensure_ascii=False) + "\n"); fh.flush()

        if prev:
            for k, tag in (("pos", "pos"), ("cdL_s", "CD"), ("hp", "HP"),
                           ("aid", "AID"), ("atk", "ATK")):
                if not seen[k] and rows[k] != prev[k]:
                    seen[k] = True
                    print("[★%s 变了] t=%.2f %s -> %s"
                          % (tag, rows["t"], prev[k], rows[k]), flush=True)
        prev = rows
        n += 1
        if n % 50 == 0:
            print("[t] %.1f s  有效 %d / 无效 %d  重建 %d  %s"
                  % (rows["t"], n_ok, n_bad, n_rebuild, LV.describe(fr)), flush=True)
        time.sleep(0.2)
    fh.close()
    print("\n[done] 有效 %d 拍 / 无效 %d 拍 / 重建 %d 次 -> %s"
          % (n_ok, n_bad, n_rebuild, OUT), flush=True)
    print("[seen] %s" % seen, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
