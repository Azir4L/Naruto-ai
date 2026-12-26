# -*- coding: utf-8 -*-
"""连按块：拉杆判据改 dot + 中途重校朝向。"""
import io, ast

P = "../runtime/autoplay.py"
src = io.open(P, "r", encoding="utf-8", newline="").read()
n0 = len(src)

old = (
'                    _hd = -1\n'
'                    try:\n'
'                        _me = st2.get("self") if st2 else None\n'
'                        _op = st2.get("opp") if st2 else None\n'
'                        if _me and _op:\n'
'                            _hd = ex.dir_toward(_me, _op)\n'
'                    except Exception:\n'
'                        _hd = -1\n'
'                    _dd = None\n'
'                    try:\n'
'                        _dd = st2.get("dist") if st2 else None\n'
'                    except Exception:\n'
'                        _dd = None\n'
'                    if (COMBO_HOLD_DIR and isinstance(_hd, int) and 0 <= _hd <= 7\n'
'                            and _dd is not None and _dd >= COMBO_HOLD_MIN):\n'
'                        try:\n'
'                            ex.act.send("act1 %d" % _hd)\n'
'                        except Exception:\n'
'                            pass\n'
'                    for _k in range(COMBO_N - 1):\n'
'                        time.sleep(ATTACK_GAP)\n'
'                        ex.act.send("act1 %d" % idx)\n')
new = (
'                    _hd, _hdot, _dd = -1, 0.0, None\n'
'                    try:\n'
'                        _me = st2.get("self") if st2 else None\n'
'                        _op = st2.get("opp") if st2 else None\n'
'                        _dd = st2.get("dist") if st2 else None\n'
'                        if _me and _op:\n'
'                            _hd, _hdot = ex.dir_facing(_me, _op)\n'
'                    except Exception:\n'
'                        _hd, _hdot = -1, 0.0\n'
'                    # ★ 2026-11-08：判据从「距离」改成「方向可不可信」。\n'
'                    #   `attack_min_range.py` 第二版证明平A 命中与距离无关（0.03~1.20\n'
'                    #   全中），打空的唯一原因是朝向 —— dot<0.92 说明八向里没有\n'
'                    #   一个贴近真实连线，拉那一下会把身体拧到侧后方，反而挥空。\n'
'                    _hold_ok = (COMBO_HOLD_DIR and isinstance(_hd, int) and 0 <= _hd <= 7\n'
'                                and _hdot >= COMBO_DOT_MIN\n'
'                                and (_dd is None or _dd >= COMBO_HOLD_MIN))\n'
'                    if _hold_ok:\n'
'                        try:\n'
'                            ex.act.send("act1 %d" % _hd)\n'
'                        except Exception:\n'
'                            pass\n'
'                    for _k in range(COMBO_N - 1):\n'
'                        time.sleep(ATTACK_GAP)\n'
'                        # ★ 2026-11-08：中途重校朝向。\n'
'                        #   16 连要 3.0 s，前几段会把敌人推开/打飞，出招前那一次\n'
'                        #   转向到后段已经过期。实测（models/attack_min_range2.json）\n'
'                        #   同一个距离下 dot 高的全中、dot 低的时中时不中。\n'
'                        if _k in (3, 8, 12):\n'
'                            try:\n'
'                                _m2 = ex.read() or {}\n'
'                                _me2 = _m2.get("self")\n'
'                                _op2 = _m2.get("opp")\n'
'                                if _me2 and _op2:\n'
'                                    _d2, _dot2 = ex.dir_facing(_me2, _op2)\n'
'                                    if _d2 != 8 and _dot2 >= COMBO_DOT_MIN:\n'
'                                        ex.act.send("act1 %d" % _d2)\n'
'                                        time.sleep(ATTACK_GAP)\n'
'                            except Exception:\n'
'                                pass\n'
'                        ex.act.send("act1 %d" % idx)\n')
if src.count(old) != 1:
    raise SystemExit("count(combo)=%d" % src.count(old))
src = src.replace(old, new, 1)

io.open(P, "w", encoding="utf-8", newline="").write(src)
ast.parse(src)
print("ok part2  %d -> %d" % (n0, len(src)))
