# -*- coding: utf-8 -*-
"""obs_hit.py —— 攻击判定框 → 10 个标量（obs52 的尾段）。

★★★ 2026-12-13 新建（用户 m00365：「观测维度中没有攻击判定框范围吗？这个也要加进观测维度里」）

设计口径
========
判定框本身**不需要新挖**：`runtime/hit_live.py` 早就能逐帧算出双方的世界 AABB
（数据源 `models/box_tables/boxes_<resID>.json`，从内存 carve 的逐帧真值，
全库 235 真判定帧 / 16301 帧 = 1.44%），`box_live_online` 还能不依赖磁盘表直读
当前帧。缺的只是「把结果压成观测维」这一步 —— 就是本模块。

为什么**不直接**调 `hit_live.read()`：
  1. 它会拉起 `_ItemBG`（144 Hz 道具采样线程），autoplay 在 10 Hz 跑，
     这个后台线程纯属抢连接池与 CPU；
  2. 它会走 `hold_gap()` 的**显示层数值保持**（0.35 s 内沿用上次读数），
     那是给面板盯数字用的 —— 训练观测**绝不许**带这种记忆，
     否则模型看到的是「上一拍的框」，因果就错位了。
  所以这里直接复用底层原语 `side_boxes() / any_hit() / any_gap_xyz() /
  overlap_volume()`，一拍一算、无记忆、无后台线程。

10 维定义（HIT_NAMES 顺序，全部落在 [-1, 1]）
--------------------------------------------
  0  hit_self_atk   此刻我方是否有活攻击框（0/1）。框表口径：只认真判定帧。
  1  hit_self_now   我方攻击框 ∩ 敌受击框（0/1）—— 「这一帧打中了吗」
  2  hit_s2o_gap    min_gap 最紧那对框的边距 / 2.0（负=重叠、正=还差多少；无框=1.0）
  3  hit_gap_x      同上逐轴 x
  4  hit_gap_y      同上逐轴 y
  5  hit_gap_z      同上逐轴 z（老板最关心的「z 上还差多少」）
  6  hit_opp_atk    对手此刻是否有活攻击框（0/1）—— 「他正在出手」= 该替身/该躲
  7  hit_opp_now    对手攻击框 ∩ 我受击框（0/1）—— 「我这一帧被判定中」
  8  hit_o2s_gap    反向最紧边距 / 2.0
  9  hit_s2o_vol    相交体积 / 4.0（钳到 [0,1]）—— 命中深度，区别于「刚擦到」

约定（与全项目一致）：拿不到写 0，不写 NaN；维度恒定，绝不因为读失败改变长度。
  · 无攻击框时 gap 写 **1.0**（= 打不到），同时 hit_self_atk=0 让模型能区分
    「真的差 2 米」与「根本没出招」。这两件事必须分开，否则就等于给模型
    喂了一个永远说不清的 1.0。
"""
from __future__ import annotations

import time

import addr_live as A
import actor_live as AL
import hit_live as HL

HIT_DIM = 10
HIT_NAMES = ("hit_self_atk", "hit_self_now", "hit_s2o_gap", "hit_gap_x",
             "hit_gap_y", "hit_gap_z", "hit_opp_atk", "hit_opp_now",
             "hit_o2s_gap", "hit_s2o_vol")

GAP_CLAMP = 2.0      # 边距归一尺度（米）。实测有效交战距离 <= 3 m，2 m 已经肯定打不到
VOL_CLAMP = 4.0      # 相交体积归一尺度（m^3）

_STAT = {"n": 0, "fail": 0, "ms": 0.0}


def st_from_fast(f, rd=None, verbose=False):
    """从 live_fast.Fast 实例**就地合成** addr_live 形状的 st（零扫描、零 ensure）。

    ★ 2026-12-13 06:1x（用户 m01702「进对局后马上开始建立观测维度」的收尾）：
      obs_hit 原来第一条就是 `A.ensure()`，而 addr_live 的 transform 缓存一旦
      与活 actor 脱钩（换局/换忍者/重进对局必然如此），ensure 的三级路径会走到
      `NeedScan` 或全量 locate(145 s) —— 实测 `.cap/hteach-hb2.jsonl` 把主循环
      钉死 3 分钟，`_ax.py` 单次 346 s。

      其实判定框**根本不需要 addr_live**：它只要每侧 {actor, tf} 两个地址，
      tf 上就有 pos(Q32.32×3) / dir / motionCom→timeline→clip+frame。
      live_fast.Fast.build() 早把 actor/tf/pm 解析好了 ⇒ 这里直接搬过来，
      actor_live._side 拿到 st 就不再调 ensure，整条链 27 ms/拍（实测）。

    返回的 st 与 addr_live.ensure() 的输出**同形**（多一个 'how'），
    可以直接喂 obs_hit.read(st=...) / actor_live.read(st=...) /
    hit_live.side_boxes(st=...)。失败返回 None。
    """
    try:
        T = getattr(f, "T", None) or {}
        pid = getattr(f, "pid", None) or (T.get("pid") if isinstance(T, dict) else None)
        rd = rd or getattr(f, "rd", None)
        out = {"pid": pid, "scene": 0, "how": "live_fast", "actor": {}}
        got = 0
        for nm in ("self", "opp"):
            s = T.get(nm) or {}
            a, tf, pm = int(s.get("actor") or 0), int(s.get("tf") or 0), int(s.get("pm") or 0)
            if a <= 0x1000 or tf <= 0x1000:
                return None
            rid = None
            # resID 只在一局里读一次（actor+0x80 il2cpp String），有缓存就用缓存
            try:
                import obs_ninja as ONJ
                rid = (ONJ._RESID or {}).get(a)
                if not rid and rd is not None:
                    rid = ONJ.warm(rd, {nm: a}, verbose=False)[0 if nm == "self" else 1]
            except Exception:
                rid = None
            out[nm] = {"actor": a, "tf": tf, "model": pm, "collider": 0,
                       "resID": rid, "pos": s.get("pos")}
            out["actor"][nm] = a
            got += 1
        if got != 2:
            return None
        return out
    except Exception as e:
        if verbose:
            print("[obs_hit] st_from_fast 失败:", e)
        return None


def _gap(g):
    """边距 → [-1,1]；None（无框）→ 1.0 = 肯定打不到。"""
    if g is None:
        return 1.0
    try:
        v = float(g) / GAP_CLAMP
    except (TypeError, ValueError):
        return 1.0
    if v > 1.0:
        return 1.0
    if v < -1.0:
        return -1.0
    return v


def read(st=None, p=None, clips_cache=None, allow_scan=None):
    """一拍判定框读数。

    返回 dict：`ok` / `why` / `v`（10 维 list）/ `raw`（诊断用：clip/frame/箱数）。
    `ok=False` 时 `v` 仍是 10 个 0（维度恒定），并把原因写进 `why`。

    ★ 2026-12-13 06:0x：新增 `allow_scan`。
      原来这里固定走 `A.ensure(verbose=False)`（allow_scan 默认 True），
      而 addr_live 的 third-tier 是**全量 locate 145 s**（或在采样线程里直接抛
      `NeedScan`）。断链重建后 obs_hit 一调就把主循环钉死 3 分钟（实测
      `.cap/hteach-hb2.jsonl` 那次卡死）。
      实时循环（human_teach / autoplay）一律传 `allow_scan=False`：
      只走 `_valid(4ms) → from_tf → fast_relocate(16ms)`，失败立刻抛 NeedScan
      被这里捕获成 `why='need-scan'`，本拍 obs52/obs76 留空，下一拍再试。
      `None` = 保持老行为（面板/一次性诊断脚本用）。
    """
    t0 = time.time()
    out = {"ok": False, "why": "", "v": [0.0] * HIT_DIM, "raw": {},
           "ts": time.time()}
    try:
        if st is None:
            # ★ 2026-12-13 06:2x：实时循环（allow_scan=False）下 st=None 说明
            #   live_fast 这一拍没有可用实例（刚被 _drop_caches 清掉 / 重建中 /
            #   build 失败）。此时绝不能退到 A.ensure() —— 那条路即使
            #   allow_scan=False 也要跑 _valid + from_tf + fast_relocate 三次
            #   RPC（十几毫秒到几百毫秒），而且失败会抛 NeedScan 被算成
            #   「需要全量重定位」，把日志污染成假故障（hb6 尾部那 11 拍就是这样）。
            #   直接返回 no-fast，本拍 obs52/76/82 留空，下一拍 rebuild 好了自然恢复。
            if allow_scan is False:
                out["why"] = "no-fast"
                return out
            try:
                st = A.ensure(verbose=False, allow_scan=allow_scan)
            except A.NeedScan as _e:
                out["why"] = "need-scan: %s" % (str(_e)[:70],)
                return out
        p = p or st.get("pid") or A.pid(fast=True)
        if not p:
            out["why"] = "no-pid"
            return out
        cc = clips_cache if clips_cache is not None else {}
        s = AL.read(st, p)                      # 两侧 pos/dir/clip/frame
        sb = HL.side_boxes(s, "self", cc, p=p)
        ob = HL.side_boxes(s, "opp", cc, p=p)

        s2o_hit, s2o_gap, s2o_vol = HL.any_hit(sb["atk"], ob["hurt"])
        o2s_hit, o2s_gap, _o2s_vol = HL.any_hit(ob["atk"], sb["hurt"])
        s2o_xyz, _ba, _bh = HL.any_gap_xyz(sb["atk"], ob["hurt"])
        o2s_xyz, _oa, _oh = HL.any_gap_xyz(ob["atk"], sb["hurt"])

        # 逐轴间隙只在「有攻击框」时有意义；无框 → 统一 1.0（见模块头注释）
        gx, gy, gz = (_gap(v) for v in s2o_xyz)

        v = [
            1.0 if sb["atk"] else 0.0,
            1.0 if s2o_hit else 0.0,
            _gap(s2o_gap),
            gx, gy, gz,
            1.0 if ob["atk"] else 0.0,
            1.0 if o2s_hit else 0.0,
            _gap(o2s_gap),
            min(1.0, max(0.0, float(s2o_vol or 0.0) / VOL_CLAMP)),
        ]
        out["v"] = [round(float(x), 5) for x in v]
        out["ok"] = True
        out["raw"] = {
            "self": {"clip": sb.get("clip"), "frame": sb.get("frame"),
                     "n_atk": len(sb["atk"]), "n_hurt": len(sb["hurt"])},
            "opp": {"clip": ob.get("clip"), "frame": ob.get("frame"),
                    "n_atk": len(ob["atk"]), "n_hurt": len(ob["hurt"])},
            "s2o": [None if x is None else round(x, 4) for x in s2o_xyz],
            "o2s": [None if x is None else round(x, 4) for x in o2s_xyz],
            "vol": s2o_vol,
        }
        if not (sb["atk"] or ob["atk"] or sb["hurt"] or ob["hurt"]):
            # ★ 2026-12-13 06:2x：双方连 hurt 框都没有 = 这一拍根本没读到框
            #   （actor/tf 是空壳、clip 读不到、box 表没加载）。这不是「站着不出招」，
            #   后者 hurt 框一定在（idle 每侧 3 个）。老代码只写 why 仍标 ok=True，
            #   会把 10 个 0 当成合法观测灌进训练集 —— 改成 ok=False，本拍留空。
            out["ok"] = False
            out["why"] = "no-box-both"
    except Exception as e:                       # noqa: BLE001
        out["why"] = "%s: %s" % (type(e).__name__, str(e)[:80])
    finally:
        _STAT["n"] += 1
        _STAT["ms"] = (time.time() - t0) * 1000.0
        if not out["ok"]:
            _STAT["fail"] += 1
    return out


def stat():
    return dict(_STAT)


def _main():
    import json
    cc = {}
    for i in range(5):
        r = read(clips_cache=cc)
        print("ok=%s why=%s ms=%.1f v=%s" % (r["ok"], r["why"], _STAT["ms"],
                                             r["v"]))
        print("   raw", json.dumps(r["raw"], ensure_ascii=False))
        time.sleep(0.15)


if __name__ == "__main__":
    _main()
