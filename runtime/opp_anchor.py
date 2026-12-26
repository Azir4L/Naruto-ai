# -*- coding: utf-8 -*-
"""opp_anchor —— 敌方位置的「召唤锚点」真值（训练场专用）。

## 为什么需要它
训练场的对手是**静止木桩**：只有面板上的「改变敌人位置」会移动它，一旦召唤把它
放到我方身边，它就定在那里。敌方实时 Transform 的内存地址找了 18 版都没拿到
（见 docs/COORD_FINAL.md 的证伪清单），但训练场根本不需要那个地址 ——
「召唤瞬间我方所在的位置」就是敌方位置的等价锚点：

    opp_pos ≡ cal          误差 ≈ 0.06 身位（2026-11-04 两次实测 dx=0、dy=±0.135、dz=∓0.05）
    dist(t) = gd(self(t), cal)

## 边界（必须诚实）
- **只在训练场成立**。实战里敌人会自己走，锚点立刻失效。
- 一旦有人点了「改变敌人位置」或短按复位（把敌人送回出生点），锚点必须重设。
  `pos_live` 检测到锚点 pid 不符或超过 `TTL` 就退化回内存地址（并照常报出盒）。
- 锚点的**唯一**用法是让面板和采集拿到 dist；它不能拿去做命中判定之外的定位。

存档：models/opp_anchor.json  {"pid": int, "cal": [x,y,z], "ts": float, "src": "summon"}
"""
import json
import os
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
PATH = os.path.join(_ROOT, "models", "opp_anchor.json")
TTL = 1800.0          # 30 分钟：超过就当过期，避免拿很久以前的锚点骗自己

_STATE = {"loaded": False, "pid": None, "cal": None, "ts": 0.0}


def _load():
    if _STATE["loaded"]:
        return
    _STATE["loaded"] = True
    try:
        with open(PATH, "r", encoding="utf-8") as f:
            d = json.load(f)
        _STATE["pid"] = int(d.get("pid") or 0)
        cal = d.get("cal")
        if isinstance(cal, (list, tuple)) and len(cal) == 3:
            _STATE["cal"] = tuple(float(v) for v in cal)
        _STATE["ts"] = float(d.get("ts") or 0.0)
    except Exception:
        pass


def save():
    _load()
    os.makedirs(os.path.dirname(PATH), exist_ok=True)
    with open(PATH, "w", encoding="utf-8") as f:
        json.dump({"pid": _STATE["pid"], "cal": list(_STATE["cal"] or []),
                   "ts": _STATE["ts"], "src": "summon"}, f, ensure_ascii=False)
    return PATH


def set_cal(cal, pid=None):
    """召唤之后调用：把当前我方坐标记为敌方锚点。"""
    _load()
    _STATE["cal"] = (float(cal[0]), float(cal[1]), float(cal[2]))
    _STATE["pid"] = int(pid) if pid else _STATE["pid"]
    _STATE["ts"] = time.time()
    save()
    return _STATE["cal"]


def get(pid=None):
    """返回有效锚点或 None（pid 不符 / 过期 / 没设过）。"""
    _load()
    if _STATE["cal"] is None:
        return None
    if pid is not None and _STATE["pid"] and int(pid) != int(_STATE["pid"]):
        return None
    if TTL > 0 and (time.time() - _STATE["ts"]) > TTL:
        return None
    return _STATE["cal"]


def clear():
    _load()
    _STATE["cal"] = None
    _STATE["ts"] = 0.0
    try:
        os.remove(PATH)
    except Exception:
        pass


def describe():
    _load()
    if _STATE["cal"] is None:
        return "锚点：未设置"
    age = time.time() - _STATE["ts"]
    return "锚点 pid=%s cal=(%.3f, %.3f, %.3f) 年龄 %.0fs" % (
        _STATE["pid"], _STATE["cal"][0], _STATE["cal"][1], _STATE["cal"][2], age)


if __name__ == "__main__":
    import argparse
    import sys
    sys.path.insert(0, _HERE)
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", action="store_true", help="把当前我方坐标记为锚点")
    ap.add_argument("--clear", action="store_true")
    ap.add_argument("--show", action="store_true")
    a = ap.parse_args()
    if a.clear:
        clear()
        print("已清除")
    if a.set:
        import pos_live as PM
        st = PM.read()
        c = set_cal(st["self"], st["pid"])
        print("锚点 = (%.3f, %.3f, %.3f) pid=%s" % (c[0], c[1], c[2], st["pid"]))
    if a.show or not (a.set or a.clear):
        print(describe())
