#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""human_teach.py —— 采「人类自己的操作」并直接写成训练池同构的 obs34 jsonl。

## 为什么要有它（2026-12-08）

现役语料 .cap/*.jsonl 全是 autoplay 脚本打的：still 占 33%~81%，hit 只占 2.9%~5.1%。
训练出来的 BC 只会「站桩按技能」。而用户是决斗场高手 —— 他的手才是唯一「会赢的操作」。

human_rec.py 能采键鼠，但它产的是 npz（32 维 numeric + 图像），进不了
scripts/pipeline.py 那条 obs34 主池；human_record.py 产的 jsonl 没有 obs34/action。

本脚本的做法：**不自己造观测**，每拍直接调 nrt_env.NrtEnv.observe()（与 autoplay
同一个实现）拿 24 维，再按 autoplay 的口径拼 obs34：
    v2  = _patch_pos_block(obs24, st)        # 用内存真值覆盖奥义点/位置块
    v7  = 自己的替身 CD（env 从没按下过替身，必须自己记账）
    v34 = concat(v2, OC.cd_ready(..., cd_of)[24:])   # 10 个真实 CD 就绪位
标签来自人类键鼠（human_rec 的 MouseTracker / KeyTracker / resolve_keymap），
按「动作窗口」对齐到拍，每个动作只取窗口内的第一拍 → 一条动作一条样本，不重复。

**绝不调用 env.step()**：那会真的往游戏里下发动作，与用户手操打架。

## 用法
    py -u runtime/human_teach.py --seconds 120 --tag h1
    py -u runtime/human_teach.py --seconds 20 --dry-run      # 只统计不落盘
输出
    .cap/hteach-<tag>.jsonl      每行一条 = {obs24, obs34, action, ep, hp_s, hp_o, loc, ...}
    bc_src 写 null、why 写 "human"  → build_bc_atk.file_is_takeover() 判 False 保留
"""
import argparse
import bisect
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import numpy as np

import human_rec as HR          # MouseTracker / KeyTracker / resolve_keymap / to_actions
import mumu_win as MW
import nrt_actions as A
import live_valid as LV        # 实战链路「假活」校验（STATE §42.8）
import obs_contract as OC

CAP = os.path.join(HERE, "..", ".cap")
CHR_NL = "\n"
SUB_CD = 15.0


def cd_human(nm):
    """人类口径的招式 CD。

    直接复用 autoplay.COOLDOWN 的真实 CD（skill1/2=12 s、skill3=8 s、scroll=25 s …），
    但 attack 单独处理：COOLDOWN['attack']=3.40、autoplay.cd_of('attack')=2.0 都是
    **脚本自己的连按墙钟**（16 连打的整体时长），不是游戏 CD —— 人类普攻随时能再按。
    照抄 2.0 会让人连打时 obs34[0] 有 2/3 的拍读成「攻击冷却中」，而标签仍是 attack，
    等于给模型灌自相矛盾的样本。主池实测 obs34[0]=1 占 96%，故攻击冷却给 0.10 s
    （只是防同一拍重复计账，不是游戏 CD）。
    """
    import autoplay as _AP
    if nm == "attack":
        return 0.10
    return float(_AP.COOLDOWN.get(nm, 0.60))



def _clip01(x):
    try:
        x = float(x)
    except Exception:
        return 0.0
    if x != x:
        return 0.0
    return 0.0 if x < 0.0 else (1.0 if x > 1.0 else x)


def _ru(v):
    """三元组四舍五入到 4 位；脏值给 None（与 autoplay._ru 同口径）。"""
    if v is None:
        return None
    try:
        out = []
        for x in v:
            x = float(x)
            if x != x or abs(x) > 1e4:
                return None
            out.append(round(x, 4))
        return out
    except Exception:
        return None


def _bad(v):
    try:
        return v is None or v != v or abs(float(v)) > 1e4
    except Exception:
        return True


def preflight(verbose=True):
    """采集前自检。游戏重启过 → pid 变了 → 三个缓存全部失效，必须重定位。

    返回 (ok, msg)。
    """
    import pos_live as PL

    # ★ 2026-12-13 04:3x：原来这里走 nrt_state.read()（hp_side.json / hp_field.json
    #   两个死缓存，pid=20094），读出来是垃圾或 None，于是「血量地址缓存失效」这条
    #   早在血量真值打通（STATE §29）之后就不成立了。现在改成 live_read（fighter
    #   table +0x18 真值），它自带 hp 表定位与 pm 校验，也能顺带验侧别。
    r = None
    try:
        import live_read as _LR
        _d = _LR.read(with_cd=False)
        if _d.get('ok'):
            r = {'self': {'ratio': (_d.get('self') or {}).get('hp_ratio')},
                 'opp': {'ratio': (_d.get('opp') or {}).get('hp_ratio')},
                 'src': (_d.get('self') or {}).get('hp_src')}
    except Exception as e:
        r = None
        if verbose:
            print("[pre] live_read 读血量失败 %r（不影响采集主链，继续）" % (e,))

    try:
        pr = PL.read()
    except Exception as e:
        return False, "坐标读取异常：%r（9703 端口没起？先双击 scripts\\relocate.cmd）" % (e,)
    # 2026-12-13 05:2x 修：_bad() 吃 tuple 会走 except 直接返 True，
    #   原来这句对 tuple 恒为真 → 每次 preflight 都多跑一次 PL.read()（实测 +1.1 s）。只逐分量判。
    if any(_bad(x) for x in (pr.get("self") or ())):
        PL.refresh_pid()
        try:
            pr = PL.read()
        except Exception as e:
            return False, "坐标刷新异常：%r" % (e,)
    s = pr.get("self")
    if not s or any(_bad(x) for x in s):
        return False, ("我方坐标不可用（src=%r pos_why=%r）。是不是不在对局/训练场里？"
                       % (pr.get("src"), pr.get("pos_why")))
    if pr.get("opp") is None:
        return False, "敌方坐标不可用（src=%r）。训练场里得有木桩/人机站在场上。" % (pr.get("src"),)

    orbs = None
    try:
        import orb_mem as OM
        t0 = time.time()
        orbs = OM.get()
        if verbose:
            print("[pre] 奥义点 = %r（%.1f s%s）"
                  % (orbs, time.time() - t0, "" if orbs is not None else "，读不到，按 4 记"))
    except Exception as e:
        if verbose:
            print("[pre] 奥义点读取失败 %r（不影响采集）" % (e,))

    if verbose:
        _rs = ((r or {}).get("self") or {}).get("ratio")
        _ro_ = ((r or {}).get("opp") or {}).get("ratio")
        print("[pre] 血量 self=%s opp=%s (src=%s) | 坐标 self=%r opp=%r dist=%.2f src=%s"
              % ("n/a" if _rs is None else "%.3f" % _rs,
                 "n/a" if _ro_ is None else "%.3f" % _ro_,
                 (r or {}).get("src"), s, pr.get("opp"),
                 pr.get("dist") or -1.0, pr.get("src")))
    return True, "ok"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seconds", type=float, default=120.0)
    ap.add_argument("--tag", default=time.strftime("%m%d-%H%M%S"))
    ap.add_argument("--out", default=None)
    ap.add_argument("--hz", type=float, default=10.0)
    ap.add_argument("--ep", type=int, default=0)
    ap.add_argument("--keymap", default=None)
    ap.add_argument("--no-keys", action="store_true")
    ap.add_argument("--key-gap", type=float, default=0.045)
    ap.add_argument("--every-tick", action="store_true",
                    help="每拍都写（默认每个动作只写窗口内第一拍）")
    ap.add_argument("--dry-run", action="store_true")
    # ★ 2026-12-13 05:2x 实战模式：先守候对局，就绪后**立刻**建观测维度。
    #   用户明确要求「进入对局后马上开始建立观测维度，而不是先截图确认」。
    ap.add_argument("--auto-battle", action="store_true",
                    help="先守候对局（fp1 常驻扫 + 表长 pm 即建链），再开始采集")
    ap.add_argument("--wait-battle", type=float, default=300.0,
                    help="--auto-battle 时最多等多久（秒）")
    ap.add_argument("--recover", type=float, default=15.0,
                    help="采集中链路断掉（换回合/换场景）多少秒后自动重建，0=不重建")
    a = ap.parse_args()

    # ★ 实战一键：进对局的那一刻就把观测维度建起来，全程零截图。
    #   wait_battle_fast 的三件事（见 runtime/duel_ready.py:327）：
    #     ① 后台常驻扫 fp1（1.9 s/轮，与主线程解耦）→ 进局时候选地址已在手上
    #     ② 一旦某张表长出 pm 就 pm→+0xAC8→actor→+0x38→scene，_from_scene 直接成功
    #     ③ build(scene=, cop=) 跳过 locate，off-cache 命中时 hp 段只要 0.07 s
    #   实测 enter→ready 3.33~7.9 s（旧 locate 路线 14~20 s）。
    # ★ 2026-12-13 13:3x：实战（PVP）里 cd_live.resolve 的 scene 快链与 locate 扫描
    #   **都会 scan-miss**（实测 scan-miss(323)），唯一活路是 wait_battle_fast 从
    #   fighter table（tbl+0xC8）拿到两侧 pm，再 pm→P_ACTOR(0xac8)→actor 零扫描建链。
    #   这条 pm 必须留在进程里给后续每次 build 复用（env 在下面才创建）。
    _auto_pms = None
    if a.auto_battle:
        try:
            import duel_ready as DR
            DR.start_scanner(verbose=False)
            print("[auto] 守候对局（最多 %.0f s）；一进对局立刻建观测维度，不截图。"
                  % a.wait_battle)
            _r = DR.wait_battle_fast(max_s=a.wait_battle, poll=0.10,
                                     verbose=True, build=True)
            if not _r.get("ok"):
                print("[auto] ✗ 没等到对局：%r" % (_r,))
                return 2
            _auto_pms = _r.get("pms")
            print("[auto] ★ 观测维度就绪 %.2f s（等待 %.2f s + build %.0f ms, how=%s）"
                  % (float(_r.get("t_ready") or 0), float(_r.get("t_wait") or 0),
                     float((_r.get("st") or {}).get("ms_total") or 0),
                     _r.get("how") or "scene"))
            if _auto_pms:
                print("[auto] ★ 实战链路：self_pm=%#x opp_pm=%#x（来自 fighter table，零扫描）"
                      % (_auto_pms["self"], _auto_pms["opp"]))
        except Exception as e:
            print("[auto] ✗ 自动进局失败 %r（可去掉 --auto-battle 手动进局）" % (e,))
            return 2

    ok, msg = preflight()
    if not ok:
        print("[pre] ✗ " + msg)
        return 2

    hwnd = MW.find_device_window()
    if not hwnd:
        print("[win] ✗ 找不到模拟器窗口。确认雷电模拟器开着。")
        return 2
    MW.focus(hwnd)
    print("[win] hwnd=%s title=%r" % (hwnd, MW.window_title(hwnd) if hasattr(MW, "window_title") else ""))

    keymap, ksrc, kstats = HR.resolve_keymap(a.keymap)
    print("[key] 来源=%s 命中=%d 个键 %s" % (ksrc, len(keymap), keymap))

    mt = HR.MouseTracker(hwnd, hz=250)
    kt = None if a.no_keys else HR.KeyTracker(hwnd, hz=250)
    mt.start()
    if kt is not None:
        kt.start()

    import autoplay as AP
    import nrt_env as E
    import pos_live as PL

    cd_of = cd_human
    env = E.NrtEnv(video=False, use_mem=True, hz=a.hz, max_steps=10 ** 9)
    # ★ 2026-12-13 06:1x：断链时 nrt_env._live_snap 不允许退化到 live_read.read()
    #   （它内部 resolve(budget_s=90) 全量扫 ⇒ 单拍 186 s，实测 hteach-hbtest 只有 1 拍）。
    #   置 True 后 frame() 两轮都失败就返 None，由心跳闸门接管重建。
    env._no_slow_live = True
    # ★ PVP：把 fighter table 给出的两侧 pm 交给 env，之后每次 live_fast.build() 都用它，
    #   再也不走 resolve（PVP 里必 scan-miss）。
    env._pms = _auto_pms
    if _auto_pms:
        # 同时种进 live_read 全局（obs_scroll / obs_ninja / hp_sanity / pos_live 全受益）
        import live_read as _LRg
        _LRg.set_pms(_auto_pms)
    # ★ 2026-12-13：真人对局也要进新维度（obs42/obs52/obs76）。
    #   此前这条链只有 obs24 与 obs34，导致真人数据进不了 obs52/obs76 —— 而
    #   真人数据是 BC 唯一正路（autoplay 只会站桩按技能）。这里补齐：
    #     obs42 = 40 + [opp_height, opp_air_lv]（AirTracker 跨拍记忆，与 autoplay 同源）
    #     obs52 = 42 + 攻击判定框 10 维（obs_hit，无记忆、无后台线程）
    #     obs76 = 52 + 忍者身份/招式特征/秘卷 24 维（obs_ninja，零扫描）
    import obs_ext as _OX
    _air_tk = _OX.AirTracker()
    _OHIT_CC = {}          # 判定框 clips 缓存：box 表最大 696 KB，跨拍复用省 JSON 解析
    _n_needscan = [0]      # 判定框链抛 need-scan 的累计拍数（诊断用，不阻塞主循环）
    _n_nofast = [0]        # 判定框链这一拍没有 live_fast 实例（重建中）的累计拍数
    _n_nobox = [0]         # 判定框链读到空壳 actor（连 hurt 框都没有）的累计拍数
    _hs_age = 9999         # 距上一次「我方掉血」的拍数（obs40 的 self_state 四档要用）
    _hstreak = 0           # 本段连打次数（obs40 的 opp_prot 等级要用）
    _hlast = -10 ** 9
    print("[env] hz=%.1f  period=%.3f s" % (a.hz, env.period))

    t_base = time.time()
    last = {}          # 招式名 -> 上次施放墙钟（人类自己的 CD 记账）
    last_sub = -1e9
    prev_hp_o = None
    prev_hp_s = None
    rows = []
    n_tick = 0
    n_slow = 0
    n_bad_live = 0      # 实战链路「假活」拍数（STATE §42.8，用 runtime/live_valid.py 判）
    t_end = t_base + a.seconds
    kpos = 0
    cpos = 0
    last_print = t_base
    _bad_since = None      # 链路断掉的起点（None = 正常）
    _n_recover = 0         # 自动重建次数（诊断用）
    _ref = {}              # ★ 建链时的 (pm, actor) 指纹，用来判「链路换宿主了」
    # ★ 2026-12-13 05:4x：真正的断链信号是 clock frame 心跳停（实测退局瞬间 frame→0，
    #   而 pm 要 11 s 后才变、坐标永远读到旧值不变）。_hb.t = 最后一次看到变化的时刻。
    # ★ 2026-12-13 06:4x：补 "n"（心跳连续计数）。原来只有 f/t 两个键，
    #   _rebuild() 与心跳闸门都写 _hb["n"] ⇒ 重建一次后下一拍就 KeyError: 'n'
    #   （hb9 实测：auto-battle 3.42 s 建好，采集第 1 拍直接崩）。
    _hb = {"f": None, "t": 0.0, "n": 0}
    _broken = {"on": False, "t": 0.0}   # 上一次重建失败的状态（用来节流，别每拍都重建）

    # ★ 2026-12-13 05:2x：断链判据从「坐标读不到」改成「pm/actor 变了」。
    #   事故（b51 F 节）：换对手后坐标一直读得到（pos_ok=True 全 57 拍），
    #   但 live_fast 的 pm 已经指向新对象，观测其实是旧局的 —— 判据等不到坐标坏，
    #   所以 [rec] 一次都没触发。pm/actor 每拍在快照里本来就有，判它零成本。
    def _sig():
        lv = getattr(env, "_live", None) or {}
        out = {}
        for _nm in ("self", "opp"):
            _d = lv.get(_nm) or {}
            out[_nm] = (int(_d.get("pm") or 0), int(_d.get("actor") or 0))
        return out

    def _sig_reason(_s):
        if not _ref or not _ref.get("self"):
            return None                     # 还没有基准，本拍先当正常
        for _nm in ("self", "opp"):
            _a, _b = _ref.get(_nm) or (0, 0), _s.get(_nm) or (0, 0)
            if _a[0] and _b[0] and _a[0] != _b[0]:
                return "%s pm %#x → %#x" % (_nm, _a[0], _b[0])
            if _a[1] and _b[1] and _a[1] != _b[1]:
                return "%s actor %#x → %#x" % (_nm, _a[1], _b[1])
            if _a[0] and not _b[0]:
                return "%s pm 读不到（对象已销毁）" % (_nm,)
        return None

    def _drop_caches():
        """链路断掉后要把「按地址缓存」的东西全部丢掉，否则重建也读旧地址。"""
        try:
            env._fast = None            # live_fast：pid/scene 变了就废
            env._live = None
        except Exception:
            pass
        # ★ 2026-12-13 12:2x：**必须连 cd_live 的实例缓存一起清**。hb19 实测：
        #   换成我方忍者后，新 self actor 已建好（独立进程读到 clock frame=1439），
        #   但采集进程里 _rebuild 每 2 s 重建一次，读到的 self frame 一直是 0 ——
        #   因为 cd_live._CACHE 里那个 CD 实例还挂着**旧的 self actor**（旧对象已销毁，
        #   clock frame 恒 0），Fast.build() 走 resolve() 命中缓存直接返回旧实例。
        #   同理 live_read._LR['c'] 也缓存了同一个 CD。
        try:
            _cl = sys.modules.get("runtime.cd_live") or sys.modules.get("cd_live")
            if _cl is not None and hasattr(_cl, "_CACHE"):
                _cl._CACHE.clear()
        except Exception:
            pass
        try:
            _lr = sys.modules.get("runtime.live_read") or sys.modules.get("live_read")
            if _lr is not None and isinstance(getattr(_lr, "_LR", None), dict):
                _lr._LR.pop("c", None)
                # ★ 2026-12-13 13:4x：全局 pm 也要作废 —— 换人/换局后旧 pm 全死，
                #   留着会让 reader() 一直 from_pms 失败（why=pms-missing/actor-bad）。
                if hasattr(_lr, "set_pms"):
                    _lr.set_pms(None)
        except Exception:
            pass
        for _m, _attr in ((("pos_live"), "_FB"), (("obs_ninja"), "_RESID"),
                          (("obs_scroll"), "_SID")):
            try:
                _mod = sys.modules.get("runtime." + _m) or sys.modules.get(_m)
                if _mod is not None and hasattr(_mod, _attr):
                    _o = getattr(_mod, _attr)
                    if isinstance(_o, dict):
                        _o.clear()
            except Exception:
                pass

    # ★ 2026-12-13 05:4x：把「重建」抽成函数，供两条路径共用（PM 指纹变 / frame 心跳停）。
    def _rebuild(tag):
        """丢掉所有按地址缓存，然后等新对局并重建观测维度。返回 True 表示重建成功。"""
        nonlocal _bad_since, _n_recover
        _n_recover += 1
        print("[rec] ⚠ %s，第 %d 次自动重建观测维度…" % (tag, _n_recover))
        _drop_caches()
        _ref.clear()
        _hb["f"], _hb["n"], _hb["t"] = None, 0, 0.0
        ok = False
        t_rb = time.time()
        try:
            import duel_ready as _DRr
            _rr = _DRr.wait_battle_fast(max_s=90.0, poll=0.10,
                                        verbose=False, build=True)
            if _rr.get("ok"):
                # ★ 2026-12-13 13:3x：实战里重建也必须拿回两侧 pm（PVP 走不了 resolve）
                if _rr.get("pms"):
                    env._pms = _rr["pms"]
                    try:
                        import live_read as _LRg2
                        _LRg2.set_pms(_rr["pms"], scene=_rr.get("scene") or 0)
                    except Exception:
                        pass
                print("[rec] ★ 重建成功 %.2f s（build %.0f ms, hp_src=%s, how=%s）"
                      % (float(_rr.get("t_ready") or 0),
                         float((_rr.get("st") or {}).get("ms_total") or 0),
                         (_rr.get("st") or {}).get("hp_src"),
                         _rr.get("how") or "scene"))
                ok = True
            else:
                print("[rec] ✗ 90 s 内没重建出来（%r）" % (_rr.get("why"),))
        except Exception as _e:
            print("[rec] ✗ 重建异常 %r" % (_e,))
        # 不管成功与否都要把 live 快照作废，让下一拍真正重建（而不是继续读旧地址）
        try:
            env._fast = None
            env._live = None
        except Exception:
            pass
        if ok:
            # ★ 2026-12-13 06:4x：重建成功后必须**立刻**把 live_fast 快照建起来。
            #   原来这里只把 env._fast 清成 None 就返回，而 noslow 模式下
            #   _live_snap() 有 6 s build 冷却、心跳闸门又在 observe 之前就拦下来
            #   ⇒ 下一拍 _hb_probe 仍返回 (None,None) ⇒ 判「链路断」⇒ 再重建，
            #   实测 hb10 连刷 22 次 rebuild（每次 1.3 s），采集拍数几乎不涨。
            #   这里主动建一次（暖 off-cache 约 0.8~1.2 s），建好就直接进采集。
            #   ★ 2026-12-13 06:5x：不能只靠 wait_battle_fast 的 ok —— 它一看到
            #   fp1 候选带 pm 就报就绪，而那时游戏还在**加载动画**里（过渡 scene），
            #   live_fast.build() 能建、但 frame() 两侧 frame=0，_live_snap 会判
            #   「没就绪」并把实例清掉 ⇒ hb11 连刷 23 次 rebuild（每次 1.3 s）。
            #   正确判据 = clock frame 真的在涨。这里自己轮询，直到 frame>0。
            try:
                import live_fast as _LF
                _p = env._fast.pid if getattr(env, "_fast", None) else None
                if not _p:
                    try:
                        import live_read as _LRp
                        _p = _LRp.pid()
                    except Exception:
                        _p = None
                # ★ 2026-12-13 12:1x：判据必须**双侧**就绪。hb16 实测：换对手时
                #   新 opp 对象要等场景重载完（8~10 s）才建好，旧判据只看 self frame>0
                #   ⇒ 重建「成功」但 opp 仍 frame=0 ⇒ 下一拍立刻再判断链 ⇒ 连刷 11 次重建。
                #   现在等双侧 frame>0；若只等到 self（对局本来就无敌方，或 opp 一直不就绪），
                #   超时后接受 self 侧就绪，避免死循环。
                # ★ 2026-12-13 12:2x：换成 **我方** 忍者时，新 self 对象要等场景重载完
                #   才建好（hb18 实测 >45 s，旧 45 s 上限判失败），这里放宽到 90 s，
                #   并每 5 s 打一行进度，便于事后判断到底等了多久。
                _t0 = time.time()
                _t_last_rb = 0.0
                _t_last_log = 0.0
                _good = False
                _self_ok = False
                _sn = None
                while (time.time() - _t0) < 90.0:
                    if env._fast is None or getattr(env._fast, "pid", None) != _p:
                        env._fast_try = 0.0
                        _f2 = _LF.Fast(pid=_p)
                        try:
                            _f2.build(verbose=False, pms=getattr(env, "_pms", None))
                            env._fast = _f2
                        except Exception as _eb:
                            print("[rec] … build 失败重试：%r" % (_eb,))
                            time.sleep(0.4)
                            continue
                    try:
                        _sn = env._fast.frame(with_cd=False)
                    except Exception:
                        _sn = None
                    _fs = int(((_sn or {}).get("self") or {}).get("frame") or 0)
                    _fo = int(((_sn or {}).get("opp") or {}).get("frame") or 0)
                    if _sn and _sn.get("ok") and _fs > 0:
                        _self_ok = True
                        if _fo > 0:
                            _good = True
                            break
                    else:
                        env._fast = None
                    # ★ 换对手时旧的 opp actor 已是僵尸（frame 恒 0），只重建一次不够：
                    #   新 opp 对象由游戏在场景重载后创建（实测 8~10 s）。这里每 2 s
                    #   作废一次实例强制 rebuild，直到 opp frame 涨起来。
                    if (time.time() - _t0) - _t_last_rb >= 2.0:
                        _t_last_rb = time.time() - _t0
                        env._fast = None
                    if (time.time() - _t0) - _t_last_log >= 5.0:
                        _t_last_log = time.time() - _t0
                        print("[rec] … 等双方 clock frame（%.0f s）self=%s opp=%s"
                              % (time.time() - _t0, _fs, _fo))
                    time.sleep(0.35)
                if _good:
                    print("[rec] ✓ live_fast 就绪，self frame=%s opp frame=%s"
                          % (((_sn.get("self") or {}).get("frame"),
                              (_sn.get("opp") or {}).get("frame"))))
                elif _self_ok:
                    print("[rec] ✓ live_fast 就绪（仅 self 侧），self frame=%s opp frame=%s —— 90 s 内 opp 没建好，先按当前状态采"
                          % (((_sn or {}).get("self") or {}).get("frame"),
                              ((_sn or {}).get("opp") or {}).get("frame")))
                else:
                    ok = False
                    print("[rec] ✗ 90 s 内对局还没真正开始（self clock frame 一直是 0）")
            except Exception as _e2:
                ok = False
                print("[rec] ✗ live_fast 建快照异常 %r" % (_e2,))
        _bad_since = None
        _broken["on"] = not ok
        _broken["t"] = time.time()
        print("[rec] 重建耗时 %.1f s，ok=%s" % (time.time() - t_rb, ok))
        return ok

    def _hb_probe():
        """★ 必须在 env.observe() 之前调用。

        2026-12-13 05:5x 实测：断链时 observe() 内部会走 live_read.resolve，
        budget_s=90 的扫描让**单拍变成 186 s**（hteach-hbtest.jsonl：186.6 s / 1 拍），
        心跳判据写在 observe 之后就永远轮不到执行。这里只花 ~55 ms 读一次 clock frame。
        返回 (frame, why)：frame=None 表示「还没有快照对象，本拍交给 observe() 去建」。
        """
        _f = getattr(env, "_fast", None)
        if _f is None:
            if os.environ.get("NRT_DBG_HB"):
                print("[dbg] _hb_probe: env._fast=None (fast_try=%.1f)"
                      % (float(getattr(env, "_fast_try", 0.0) or 0.0),))
            return None, None
        try:
            _d = _f.frame(with_cd=False)
            _s = _d.get("self") or {}
            _o = _d.get("opp") or {}
            _sf = int(_s.get("frame") or 0)
            _so = int(_o.get("frame") or 0)
        except Exception as _e:
            return 0, "frame() 抛异常：%s" % (str(_e)[:60],)
        # ★ 2026-12-13 12:0x：换对手 / 换回合时 **self 侧完全不变**（frame 照涨、
        #   pos 照旧），只有 opp 侧的 actor+0x390(PlayerModel) 变 0 或 opp frame 停 0。
        #   旧判据「双方 frame 都 0」才断链 ⇒ 换对手永远检测不到，
        #   实测 .cap/hteach-hb15.jsonl 627 拍全用换人前的 opp 坐标
        #   （loc 恒 [-5,-2,-2] / [4.022,-2,-2]、obs76 后 24 维全常数）。
        _stale = []
        for _nm, _fr in (("self", _sf), ("opp", _so)):
            _t = (_f.T or {}).get(_nm) or {}
            _a = int(_t.get("actor") or 0)
            _pm = int(_t.get("pm") or 0)
            _lpm = 0
            if _a > 0x1000:
                try:
                    _lo, _hi = _f.rd.read_i32([_a + 0x390, _a + 0x394])
                    _lpm = ((_hi & 0xFFFFFFFF) << 32) | (_lo & 0xFFFFFFFF)
                except Exception:
                    _lpm = 0
            if _fr <= 0:
                _stale.append("%s frame=0" % _nm)
            elif _pm > 0x1000 and _lpm != _pm:
                _stale.append("%s pm %#x→%#x（对象已换）" % (_nm, _pm, _lpm))
        if _stale:
            return 0, "对象已换：" + "；".join(_stale)
        return _sf, None

    def _drain(now):
        """把这一拍之内新出现的人类按键/点击记进 CD 台账。"""
        nonlocal kpos, cpos, last_sub
        if kt is not None:
            ev = kt.events
            while kpos < len(ev):
                t, kind, vk, name = ev[kpos]
                kpos += 1
                if kind != "down":
                    continue
                ai = keymap.get(name)
                if ai is None or ai < 9:
                    continue
                last[A.name_of(ai)] = t
                if ai == A.SUB:
                    last_sub = t
        cl = mt.clicks
        while cpos < len(cl):
            c = cl[cpos]
            cpos += 1
            if c[1] != "down":
                continue
            kind, val = HR.classify_click(c[3], c[4])
            if kind == "btn":
                ai = HR.BTN_ACTION.get(val)
                if ai is None:
                    continue
                last[A.name_of(ai)] = c[0]
                if ai == A.SUB:
                    last_sub = c[0]

    try:
        while True:
            t_now = time.time()
            if t_now >= t_end:
                break
            tic = time.time()

            # ---- ★ 心跳闸门：必须跑在 env.observe() 之前 ----
            #   实测（.cap/hteach-hbtest.jsonl）：断链时 observe() 内部会去做
            #   budget_s=90 的 resolve，单拍变成 186 s —— 判据写在 observe 之后就
            #   永远轮不到。这里先花 ~55 ms 读一次 clock frame，断了就直接重建。
            if a.recover > 0:
                _hbf, _hbwhy = _hb_probe()
                now0 = time.time()
                if _hbf is None and _hbwhy is None:
                    # ★ 2026-12-13 06:3x：noslow 模式下 env._fast 被清掉后不会自己
                    #   重建（_live_snap 只读不建），此时 _hb_probe 返回 (None,None)。
                    #   以前这里当作「本拍交给 observe 去建」，结果判据永远不成立、
                    #   链路一直空转（.cap/hteach-hb8 重建后 95 拍全是空壳）。
                    _hbwhy = "live_fast 实例不存在（重建中或 build 失败）"
                if _hbwhy is None and _hbf is not None and _hbf > 0:
                    if _hbf != _hb["f"]:
                        _hb["f"], _hb["t"], _hb["n"] = _hbf, now0, 0
                    else:
                        _hb["n"] = _hb["n"] + 1
                elif _hbwhy is not None:
                    _hb["n"] = _hb["n"] + 1
                    if _hb["t"] <= 0.0:
                        _hb["t"] = now0          # 断链起算点（帧停了也要能算满 _hb_wait）
                _hb_wait = max(1.2, min(2.0, float(a.recover)))
                if _hb["t"] > 0.0 and (
                        (_hb["n"] >= 2 and (now0 - _hb["t"]) >= _hb_wait)
                        or (_hbwhy and _hb["n"] >= 2)):
                    _w = _hbwhy or ("frame 心跳停 %.1f s（%d 拍没涨，最后 frame=%s）"
                                    % (now0 - _hb["t"], _hb["n"], _hb["f"]))
                    _cool = 15.0 if _broken["on"] else 0.0
                    if (time.time() - _broken["t"]) >= _cool:
                        _rebuild(_w)
                    else:
                        # 重建刚失败过（大厅里没对局）：别落到 observe() 里
                        # 再吃一次 budget_s=90 的 resolve，直接空转等下一拍。
                        time.sleep(0.5)
                    continue

            v24, st, loc = env.observe()
            pr = PL.read()
            now = time.time()
            _drain(now)

            # ---- ★ 链路自愈：换回合/换场景/换对手 → 立刻重建观测维度 ----
            #   用户要求「进对局后马上建观测」，同一局的下一回合也算「进对局」。
            #   三级判据（2026-12-13 05:4x 实测后定型，见 STATE §35）：
            #     1) clock frame 心跳停 —— 唯一能在 0.3 s 内翻的信号。退局瞬间
            #        self.frame 立刻变 0（或垃圾值），而 pm 要等新局对象建好
            #        （约 11 s）才变、坐标永远读到旧值不变。
            #     2) pm/actor 指纹变 —— 换对手/换回合时兜底。
            #     3) 我方坐标读不到 —— 老判据，保留。
            #   注意不能等 env 自己重试：live_fast.frame() 只会 rebuild 一次，
            #   而换回合时 pm 与 hp 表全都换了，必须走 wait_battle_fast 那条
            #   「等表长 pm → 表自带 scene」的快路（实测 0.5~3 s）。
            if a.recover > 0:
                # （判据 1「心跳」已在 env.observe() 之前处理，这里只剩 2/3）
                # ---- 判据 2/3：指纹与坐标 ----
                # ★ 只逐分量判：_bad() 对 tuple 会走 except 分支直接返 True，
                #   拿它判整个坐标元组恒为坏（preflight 里那句其实是恒真）。
                _sv = pr.get("self")
                _pos_ok = bool(_sv) and all(not _bad(x) for x in _sv)
                _sg = _sig()
                if not _ref.get("self") and _sg.get("self", (0, 0))[0]:
                    _ref.update(_sg)                # 首拍建基准
                    _pos_ok = True
                _why = None if _pos_ok else "坐标读不到"
                if _why is None:
                    _why = _sig_reason(_sg)

                if _why:
                    # 心跳/指纹是硬信号，立刻动手；坐标类按 --recover 观察。
                    _confirm = 0.0 if not _why.startswith("坐标") else float(a.recover)
                    if _bad_since is None:
                        _bad_since = now
                        print("[rec] ⚠ 疑似断链（%s），确认 %.1f s 后重建…"
                              % (_why, _confirm))
                    elif (now - _bad_since) >= _confirm:
                        # 重建失败过就别每拍重试（大厅里没有对局，重试只会空转）
                        _cool = 20.0 if _broken["on"] else 0.0
                        if (time.time() - _broken["t"]) < _cool:
                            pass
                        else:
                            _rebuild(_why)
                            last_print = time.time()
                            continue
                else:
                    if _bad_since is not None and (now - _bad_since) > 0.5:
                        print("[rec] ✓ 链路恢复（中断 %.1f s）" % (now - _bad_since))
                    _bad_since = None
                    _broken["on"] = False
                    _ref.update(_sg)                # 每拍刷新基准

            v2 = np.array(v24, dtype=np.float32)
            # ---- 位置块：用内存真值覆盖（autoplay 同款）----
            st_patch = dict(st)
            st_patch["self"] = pr.get("self")
            st_patch["opp"] = pr.get("opp")
            st_patch["dist"] = pr.get("dist")
            st_patch["orbs"] = st.get("chakra_self")
            st_patch["orbs_o"] = st.get("chakra_opp")
            try:
                v2 = AP._patch_pos_block(v2, st_patch)
            except Exception:
                pass

            # ---- 替身 CD：env 从没按过替身，必须按人类自己的记录算 ----
            sub_cd = _clip01((SUB_CD - (now - last_sub)) / SUB_CD)
            v2[6] = 1.0 if sub_cd <= 0.0 else 0.0
            v2[7] = sub_cd

            # ---- CD 就绪位：决策之后取（env 不下发动作，顺序无关紧要）----
            # ★ 2026-12-12：优先吃内存真值（cd_live 直读），取不到回落自算。
            try:
                import cd_live as _CDL
                # ★ 2026-12-13 06:3x：只读不定位置。断链时 CD.resolve() 会全量
                #   locate 一次 10.7 s（实测 _tick_probe tick48），主循环直接假死；
                #   重建交给心跳闸门，这里失败就本拍空着。
                _snap = _CDL.read(allow_resolve=False)
            except Exception:
                _snap = None
            cd_bits = OC.cd_ready(np.zeros(OC.STATE_DIM, np.float32), last, now,
                                  cd_of, snap=_snap)[OC.I_CD_BASE:]
            v34 = np.concatenate([v2, np.asarray(cd_bits, np.float32)])

            _hp_pre_s = prev_hp_s
            hp_s = st.get("hp_self")
            hp_o = st.get("hp_opp")
            dmg = 0.0
            if prev_hp_o is not None and hp_o is not None and hp_o == hp_o:
                d = float(prev_hp_o) - float(hp_o)
                if d > 0:
                    dmg = d
            prev_hp_o = hp_o if (hp_o is not None and hp_o == hp_o) else prev_hp_o
            prev_hp_s = hp_s if (hp_s is not None and hp_s == hp_s) else prev_hp_s

            # ---- ★ 2026-12-13：obs42 / obs52 / obs76（真人对局也进新维度）----
            # 口径与 autoplay 逐位对齐（同一批 obs_ext.to40/to42、obs_hit、obs_ninja），
            # 否则真人数据与脚本数据拼在一起建集时前半段语义不一致。
            #   · self_state 四档需要「距上次我方掉血几拍」（_hs_age）与「是否后摇占用」
            #     —— 人类没有脚本的 atk_hold，用 cd_live 的 aid/atk 判：aid>=4 视为出手。
            #   · 连段计数（hit_streak）按「对手掉血 → +1，超过 25 拍 → 归零」，与
            #     autoplay 的 _HS_GAP=25 同口径。
            v42 = v52 = v76 = v82 = None
            _vhit = None
            _vnj = None
            _vsc = None
            _dmg_s = 0.0
            if _hp_pre_s is not None and hp_s is not None and hp_s == hp_s:
                _dmg_s = max(0.0, float(_hp_pre_s) - float(hp_s))
                if _dmg_s > 1e-4:
                    _hs_age = 0
                else:
                    _hs_age = (_hs_age + 1) if _hs_age < 9999 else 9999
            elif _hs_age < 9999:
                _hs_age = _hs_age + 1
            _busy = False
            _aid = None
            # aid/atk 只有 live_fast 的帧快照里才有（cd_live.read() 只出 9 槽 CD）。
            # env._live 就是 env.observe() 刚取的那份 live_fast 帧，零额外读取。
            try:
                _lv = getattr(env, "_live", None) or {}
                _aid = ((_lv.get("self") or {}).get("aid"))
            except Exception:
                _aid = None
            if _aid is not None:
                try:
                    _busy = int(_aid) >= 4
                except Exception:
                    _busy = False
            if dmg > 1e-4:
                _hstreak = (_hstreak + 1) if (now - _hlast) <= (25.0 / max(1.0, a.hz)) else 1
                _hlast = now
            elif (now - _hlast) > (25.0 / max(1.0, a.hz)):
                _hstreak = 0
            _me = pr.get("self")
            _them = pr.get("opp")
            try:
                _v40 = _OX.to40(v34, _me, _them, hp_s, _hp_pre_s, None,
                                int(_hstreak), atk_hold=(1 if _busy else 0),
                                hp_dropped=bool(_dmg_s > 1e-4),
                                ult_active=False, self_age=_hs_age,
                                self_busy=_busy, drop_busy=False)
                ok40, _ = _OX.check(_v40)
                if ok40:
                    _alv, _ohn = _air_tk.step(pr.get("hopp"))
                    _v42 = _OX.to42(v34, _me, _them, hp_s, _hp_pre_s, None,
                                    int(_hstreak), atk_hold=(1 if _busy else 0),
                                    hp_dropped=bool(_dmg_s > 1e-4),
                                    ult_active=False,
                                    opp_air_lv=_alv, opp_height=_ohn * _OX.HEIGHT_MAX,
                                    self_age=_hs_age, self_busy=_busy,
                                    drop_busy=False)
                    ok42, _ = _OX.check42(_v42)
                    if ok42:
                        v42 = np.asarray(_v42, np.float32).tolist()
            except Exception:
                v42 = None
            if v42 is not None:
                try:
                    import obs_hit as _OHIT
                    # ★★★ 2026-12-13 06:1x：判定框链改吃 live_fast 的 st。
                    #   原来 `_OHIT.read()` 第一句就是 A.ensure()，而 addr_live 的
                    #   transform 缓存与活 actor 脱钩后（换局/重进对局必然如此）会
                    #   走 NeedScan / 全量 locate(145 s) —— 实测把主循环钉死 3 分钟。
                    #   判定框其实只要每侧 {actor, tf}，live_fast.build() 早解析好了，
                    #   直接合成 st 即可，零扫描（实测 27 ms/拍）。
                    _stf = _OHIT.st_from_fast(getattr(env, "_fast", None))
                    _hr = _OHIT.read(st=_stf, clips_cache=_OHIT_CC,
                                     allow_scan=False)
                    _hwy = str(_hr.get("why") or "")
                    if not _hr.get("ok") and _hwy.startswith("need-scan"):
                        _n_needscan[0] += 1
                        if _n_needscan[0] in (1, 10, 50) or _n_needscan[0] % 200 == 0:
                            print("[ohit] 判定框链需要全量重定位（第 %d 拍跳过 obs52/76）"
                                  % _n_needscan[0])
                    elif not _hr.get("ok") and _hwy == "no-fast":
                        # 重建中 / live_fast 刚被清掉：这一拍本来就没有 st，正常现象
                        _n_nofast[0] += 1
                        if _n_nofast[0] in (1, 20) or _n_nofast[0] % 200 == 0:
                            print("[ohit] 本拍没有 live_fast 快照（重建中），跳过 obs52/76（第 %d 拍）"
                                  % _n_nofast[0])
                    elif not _hr.get("ok") and _hwy == "no-box-both":
                        _n_nobox[0] += 1
                        if _n_nobox[0] in (1, 20) or _n_nobox[0] % 200 == 0:
                            print("[ohit] 本拍双方都没有判定框（actor 空壳/表没加载），跳过 obs52/76（第 %d 拍）"
                                  % _n_nobox[0])
                    if _hr.get("ok") and len(_hr["v"]) == _OHIT.HIT_DIM:
                        _vhit = _hr["v"]
                        v52 = v42 + [float(x) for x in _vhit]
                except Exception:
                    _vhit = None
                    v52 = None
            # ★ 2026-12-13 04:5x：ninja 24 维独立算，不再依赖 v52（obs_hit 会偶发失败，
            #   否则 obs_ninja 跟着整列 null，而 CD/reach 其实完全读得到）。
            if _snap is not None:
                try:
                    import obs_ninja as _ONJm
                    # ★ 2026-12-13 12:3x：原来写 if not _ONJm._RESID —— 换忍者后
                    #   _RESID 里还有旧 actor 的键（非空）⇒ 永不重读 ⇒ _LAST 一直是
                    #   上一局两侧 resID ⇒ obs76 的 reach 段整段冻在上一个人身上。
                    #   warm_cd 内部按 actor 地址缓存，重复调用只在遇到新 actor 时
                    #   才真读一次（~30 ms），所以这里无条件调。
                    _ONJm.warm_cd(verbose=False, pms=getattr(env, "_pms", None))
                    _nr = _ONJm.read(_snap, dist=pr.get("dist"))
                    if _nr.get("ok") and len(_nr["v"]) == _ONJm.NINJA_DIM:
                        _vnj = _nr["v"]
                except Exception:
                    _vnj = None
            if v52 is not None and _vnj is not None:
                v76 = v52 + [float(x) for x in _vnj]
            # ★ 2026-12-13（用户 m01702 第三条加法）：携带秘卷 6 维。
            #   秘卷槽 aid=40，SkillModel +0x1c 是装配的 skillID（实测随「更换→秘卷」
            #   变化 937030111 → 937020113），取前 5 位查 models/scroll_official.json。
            #   obs82 = obs76 ++ 6，与 autoplay 同一口径（runtime/obs_scroll.py）。
            if v76 is not None:
                try:
                    import obs_scroll as _OSCm
                    _sc = _OSCm.read(snap=_snap)
                    if len(_sc.get("v") or []) == _OSCm.SCROLL_DIM:
                        _vsc = [float(x) for x in _sc["v"]]
                        v82 = v76 + _vsc
                except Exception:
                    _vsc = None

            # ---- ★ 2026-12-13 14:2x：实战链路「假活」校验（STATE §42.8）----
            #   退局/掉线后 pm 不一定读 0：实测 pos 变 [31329.77, 31329.77, 0]、self CD 只剩
            #   scroll/summon 两槽、hp 直接 0、frame 冻结 0。这种拍继续写进训练集 =
            #   标签对齐到静止画面，比缺数据更糟。判据全在 runtime/live_valid.py。
            _lv = getattr(env, "_live", None)
            _lok, _lwhy = LV.check(_lv) if _lv else (True, None)
            if not _lok:
                n_bad_live += 1
                if n_bad_live == 1 or (n_bad_live % 50) == 0:
                    print("[live] ⚠ 本拍无效（%s）：%s  [累计 %d]"
                          % (_lwhy, LV.describe(_lv), n_bad_live))

            rows.append({
                "live_ok": _lok, "live_why": _lwhy,
                "t": round(now - t_base, 3),
                "obs42": v42, "obs52": v52, "obs76": v76,
                "obs82": v82, "obs_scroll": _vsc,
                "obs": [None if (x != x) else round(float(x), 5) for x in v2],
                "obs34": [round(float(x), 5) for x in v34],
                "hp_s": None if hp_s is None else round(float(hp_s), 5),
                "hp_o": None if hp_o is None else round(float(hp_o), 5),
                "dmg": round(dmg, 5),
                "hit": bool(dmg > 1e-4),
                "orbs": st.get("chakra_self"),
                "orbs_o": st.get("chakra_opp"),
                "self": _ru(pr.get("self")),
                "opp": _ru(pr.get("opp")),
                "dist": None if pr.get("dist") is None else round(float(pr["dist"]), 4),
                "pos_ok": bool(pr.get("pos_ok", True)),
                "pos_why": pr.get("pos_why") or "",
                "jump": pr.get("jump"),
                "src": pr.get("src"),
                "opp_ok": pr.get("opp_ok"),
            })
            n_tick += 1
            cost = time.time() - tic
            if cost > 2.0:
                n_slow += 1
            if now - last_print >= 10.0:
                print("  %5.1f/%5.1f s  拍=%d  动作事件=%d  慢拍=%d"
                      % (now - t_base, a.seconds, n_tick,
                         (len(kt.events) if kt is not None else 0) + len(mt.clicks), n_slow))
                last_print = now
            sl = env.period - (time.time() - tic)
            if sl > 0:
                time.sleep(sl)
    except KeyboardInterrupt:
        print("\n[loop] Ctrl+C，收尾写入…")
    finally:
        mt.stop()
        if kt is not None:
            kt.stop()

    # ---------------- 动作时间线 → 对齐到拍 ----------------
    keyseq = [] if kt is None else HR.keys_to_actions(kt.events, keymap, a.key_gap)
    seq = HR.to_actions(mt.clicks, mt.moves, keyseq=keyseq)
    # 基准必须与写盘用的 rows[i]["t"] 同一个钟：rows 的 t = now - t_base。
    # 不能像 human_rec.main() 那样取 min(tracker.t0) —— 那两个 t0 是线程启动时刻，
    # 与 t_base 差几十到几百毫秒，会让每个动作窗口整体偏移、标签落到相邻拍上。
    tb = t_base
    wins = []
    for s in seq:
        if len(s) < 2 or s[1] is None:
            continue          # to_actions 会对判不出方向的点击给 action=None
        t0 = float(s[0]) - tb
        ai = int(s[1])
        if not (0 <= ai < A.NUM_ACTIONS):
            continue
        dur = s[3] if len(s) > 3 and isinstance(s[3], (int, float)) and s[3] else HR.ACT_HOLD
        capd = HR.ACT_HOLD_MAX_MOVE if ai < 8 else HR.ACT_HOLD_MAX
        dur = max(HR.ACT_HOLD_MIN_TAP, min(float(dur), capd))
        wins.append((t0, t0 + dur, ai, s[2] if len(s) > 2 else ""))
    wins.sort(key=lambda w: w[0])

    times = [r["t"] for r in rows]
    picked = []
    used = set()
    for (w0, w1, ai, note) in wins:
        i = bisect.bisect_left(times, w0 - 0.02)
        while i < len(rows) and i in used:
            i += 1
        if i >= len(rows) or times[i] > w1:
            continue
        used.add(i)
        picked.append((i, ai, note))

    out_rows = []
    if a.every_tick:
        # 逐拍版本：每拍取覆盖它的最后一个窗口
        for i, r in enumerate(rows):
            ai, note = A.STILL, ""
            for (w0, w1, x, nt) in wins:
                if w0 - 0.02 <= r["t"] <= w1:
                    ai, note = x, nt
            out_rows.append((i, ai, note))
    else:
        out_rows = picked
    out_rows.sort(key=lambda z: z[0])

    # ---------------- 写盘 ----------------
    dist_cnt = {}
    for (i, ai, note) in out_rows:
        dist_cnt[A.name_of(ai)] = dist_cnt.get(A.name_of(ai), 0) + 1
    n_act = sum(v for k, v in dist_cnt.items() if k not in ("still",) and A.ACTION_NAMES.index(k) >= 9)
    print("\n[sum] %d 个动作事件 → %d 个样本（其中按钮类 %d，占 %.0f%%）"
          % (len(wins), len(out_rows), n_act, 100.0 * n_act / max(1, len(out_rows))))
    print("[sum] 分布 %r" % dict(sorted(dist_cnt.items(), key=lambda kv: -kv[1])[:12]))
    if a.dry_run:
        print("[sum] --dry-run，不落盘")
        return 0

    out = a.out or os.path.join(CAP, "hteach-%s.jsonl" % a.tag)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    hk_act, hk_t = None, None
    with open(out, "w", encoding="utf-8", newline="") as f:
        for (i, ai, note) in out_rows:
            r = rows[i]
            rec = {
                "t": int(i), "ep": int(a.ep), "action": int(ai), "aname": A.name_of(ai),
                "obs": r["obs"], "obs34": r["obs34"],
                "obs42": r.get("obs42"), "obs52": r.get("obs52"),
                "obs76": r.get("obs76"),
                # ★ 2026-12-13 05:1x 修：rows 里 :419-420 早就算好了 obs82/obs_scroll，
                #   但这里写盘时漏掉 → 真人数据用 --use-obs82 建集会整列 None。
                "obs82": r.get("obs82"), "obs_scroll": r.get("obs_scroll"),
                "reward": 0.0, "want": None, "starve": 0, "recov": 0,
                "why": "human", "stuck": False,
                "hp_s": r["hp_s"], "hp_o": r["hp_o"], "dmg": r["dmg"], "hit": r["hit"],
                "orbs": r["orbs"], "orbs_o": r["orbs_o"],
                "loc": {"self": r["self"], "opp": r["opp"], "dist": r["dist"]},
                "pos_ok": r["pos_ok"], "pos_why": r["pos_why"], "jump": r["jump"],
                # ★ 2026-12-13 14:2x：链路有效性（STATE §42.8）。False = 这一拍是退局/
                #   掉线后的假活数据，建集时必须过滤（train/build_bc_atk.py 认这个键）。
                "live_ok": bool(r.get("live_ok", True)),
                "live_why": r.get("live_why"),
                "src": r["src"], "opp_ok": r["opp_ok"],
                "cn": 0, "hk": None,
                "bc_act": None, "bc_p": None, "bc_top": None, "bc_arm": None,
                "bc_src": None, "lag": None, "ht_note": note,
            }
            if int(ai) >= 9:
                rec["hk"] = [_hk_int(hk_act), None if hk_t is None else int(i - hk_t)]
                hk_act, hk_t = int(ai), int(i)
            else:
                rec["hk"] = [_hk_int(hk_act), None if hk_t is None else int(i - hk_t)]
            f.write(json.dumps(rec, ensure_ascii=False) + CHR_NL)
    sz = os.path.getsize(out)
    print("[out] %s  %d 行  %.1f KB" % (out, len(out_rows), sz / 1024.0))
    print("[out] 采集耗时 %.1f s，拍 %d，慢拍 %d（>2 s），假活 %d（已标 live_ok=False）"
          % (time.time() - t_base, n_tick, n_slow, n_bad_live))
    return 0


def _hk_int(v):
    return None if v is None else int(v)


if __name__ == "__main__":
    sys.exit(main())
