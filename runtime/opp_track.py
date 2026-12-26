# -*- coding: utf-8 -*-
"""opp_track —— 用「召唤锚点 + 我方自身位移」算敌方世界坐标，绕开内存。

## 为什么需要它
敌方实时 Transform 在内存里试了 18 版判据都没找到（`docs/COORD_FINAL.md`）。
而 `models/pos_field.json` 里的 `opp_cur` 是个假地址（读出来是出盒垃圾），
于是采集器里 `st["dist"]` 一直是废数 —— 决策、射程判断、命中归属全建立在它上面。
这正是「命中率怎么调都上不去」的根因之一。

## 办法
训练场的对手是木桩：**「改变敌人位置」把它瞬移到我身上后，它既不移动也不还手**
（前提：面板「敌人攻击」开关必须关闭）。于是：
    锚点时刻：opp_pos := self_pos（召唤落点实测距我 0.14 身位，按 0 处理）
    之后每次：opp_pos 不变；dist := ground_dist(self_pos, opp_pos)
只要中途不召唤、不复位、不开启敌人攻击，这个距离就是**精确**的
（它只依赖我方坐标 —— 而那个地址是可靠的：撞墙法 + 四向复核都过）。

## 失效条件（自动作废）
- 我方坐标读取失败 / 出盒
- pid 变化（进程重启）
- 锚点超过 `TTL`（默认 900 s，防止忘记重锚导致整局数据都错）
- 调用方显式 `anchor()` / `clear()`

用法：
    OT.anchor(self_pos, pid)      # 每次 summon / 复位之-on 后调用
    p = OT.pos(self_pos)          # 返回敌方世界坐标（None = 锚点失效）
    d = OT.dist(self_pos)         # 地面距离
"""
import json
import math
import os
import time

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "..", "models", "opp_anchor.json")
SQ2 = math.sqrt(2.0)
TTL = 900.0

_ST = {"pid": None, "pos": None, "ts": 0.0, "src": "none"}


def _load():
    try:
        d = json.load(open(OUT, encoding="utf-8"))
    except Exception:
        return
    if d.get("pos"):
        _ST.update({"pid": d.get("pid"), "pos": tuple(d["pos"]),
                    "ts": float(d.get("ts") or 0.0), "src": d.get("src", "disk")})


def _save():
    try:
        os.makedirs(os.path.dirname(OUT), exist_ok=True)
        json.dump({"pid": _ST["pid"], "pos": _ST["pos"], "ts": _ST["ts"],
                   "src": _ST["src"]}, open(OUT, "w", encoding="utf-8"))
    except Exception:
        pass


def anchor(self_pos, pid=None, src="summon"):
    """把敌方锚定到我当前位置。每次「改变敌人位置」或复位后必须调一次。"""
    if self_pos is None:
        return False
    try:
        p = (float(self_pos[0]), float(self_pos[1]), float(self_pos[2]))
    except Exception:
        return False
    if not all(map(math.isfinite, p)):
        return False
    # ══════════════════════════════════════════════════════════════════
    # ★ 2026-11-19 P0：范围守卫（毒值链的最后一环）
    # ══════════════════════════════════════════════════════════════════
    #   设备侧 nrtread 对**未映射地址**返回哨兵 -12345.0
    #   （device/nrtread.c:74 `v = 0x7BADBAD` / :93 -12345.0f）。
    #   pos_live 首拍（_LAST['self'] 还是 None）会把毒值原样当 self 交出来，
    #   autoplay:3771 又无条件 anchor() → models/opp_anchor.json 落盘
    #   `{"pos": [-12345.0, -12345.0, -12345.0], "src": "run-reset"}`，
    #   而 describe() 还打 `→ ok`（现场证据 .cap/smoke_mumu_130918.log）。
    #   锚点一旦被毒值污染，整局 dist 都是假的。
    #   判据取两条：场地 |x| ≤ 7.74 / 纵深 |z| ≤ 6（真坐标），毒值 -12345 远超；
    #   再加哨兵直判 abs(x+12345)<1。两者任一命中即拒收。
    # ══════════════════════════════════════════════════════════════════
    if abs(p[0] + 12345.0) < 1.0:
        print("[anchor] ⚠ 拒收毒值 self=(%.3f,%.3f,%.3f) src=%s"
              "（设备侧未映射地址哨兵 -12345）" % (p[0], p[1], p[2], src), flush=True)
        return False
    if max(abs(p[0]), abs(p[1]), abs(p[2])) > 60.0:
        print("[anchor] ⚠ 拒收越界 self=(%.3f,%.3f,%.3f) src=%s（|坐标|>60）"
              % (p[0], p[1], p[2], src), flush=True)
        return False
    _ST.update({"pid": pid, "pos": p, "ts": time.time(), "src": src})
    _save()
    return True


def clear():
    _ST.update({"pid": None, "pos": None, "ts": 0.0, "src": "none"})
    _save()


def valid(pid=None):
    """锚点是否还能用。返回 (ok, why)。"""
    if _ST["pos"] is None:
        return False, "未锚定"
    if pid is not None and _ST["pid"] is not None and str(pid) != str(_ST["pid"]):
        return False, "pid 变了 (%s → %s)" % (_ST["pid"], pid)
    age = time.time() - _ST["ts"]
    if age > TTL:
        return False, "锚点过期 %.0fs > %.0fs" % (age, TTL)
    return True, "ok"


def pos(self_pos, pid=None):
    """敌方世界坐标；锚点失效返回 None。"""
    ok, _ = valid(pid)
    if not ok:
        return None
    return _ST["pos"]


def dist(self_pos, pid=None):
    """地面距离（我方坐标已投影，敌方是锚点，两者同一套 y/z 约定）。"""
    q = pos(self_pos, pid)
    if q is None or self_pos is None:
        return None
    du = float(self_pos[0]) - q[0]
    dv = ((float(self_pos[1]) + float(self_pos[2])) - (q[1] + q[2])) / SQ2
    return math.sqrt(du * du + dv * dv)


def describe():
    ok, why = valid()
    return "opp_anchor pid=%s pos=%s age=%.0fs src=%s → %s" % (
        _ST["pid"], _ST["pos"], time.time() - _ST["ts"], _ST["src"], why if not ok else "ok")


_load()


if __name__ == "__main__":
    import sys
    if "--show" in sys.argv:
        print(describe())
    elif "--clear" in sys.argv:
        clear()
        print("cleared")
    elif "--set" in sys.argv:
        i = sys.argv.index("--set")
        v = [float(x) for x in sys.argv[i + 1].split(",")]
        print("anchored" if anchor(v, src="cli") else "bad value")
        print(describe())
    else:
        print(describe())
