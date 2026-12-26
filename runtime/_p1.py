# -*- coding: utf-8 -*-
"""给 pos_live.read() 加「单拍位移物理上限」自检 + 位置质量标记。

背景（2026-11-08 实测，见 ULTRA 日志）：
- 全库 390,656 行里 |y-z|>0.35 的有 17,637 行 = 4.51%，最差文件 66%。
- 但 |y-z| 单独不能当判据：我方被木桩打飞时真的会离地（高度≈0.5），
  `--enemy-atk` 那批 sub/realcd 文件正因此才 55~66%。
- 真正不可能的是「单拍位移」：按动作统计单拍位移（1108 全批），
  正常 move p99=0.78、冲刺 skill1 max=1.21、ult_a max=1.77、
  c1a max=1.55；而脏读的 jump 直接 7.03 / 14.04 / 31.44。
  取 6.0 作硬上限（留 3 倍余量），连续 3 拍超限才接受（覆盖开局/复位传送）。
"""
import io
import ast

P = "pos_live.py"
src = io.open(P, encoding="utf-8").read()
n = 0

# ---- 1. 状态字典加 hold 计数 ----
old = "_LAST = {'self': None, 'opp': None}"
new = ("_LAST = {'self': None, 'opp': None, 'hold': 0}\n"
       "\n"
       "# ★ 单拍位移物理上限（2026-11-08 按动作实测定标）：\n"
       "#   正常 move p99=0.78 / skill1 max=1.21 / ult_a max=1.77 / c1a max=1.55；\n"
       "#   脏读样本是 7.03 / 14.04 / 31.44。取 6.0 = 最慢冲刺的 3 倍余量。\n"
       "#   JUMP_HOLD_MAX：连续 3 拍超限就无条件接受（开局/复位/召唤会真传送）。\n"
       "JUMP_MAX = 6.0\n"
       "JUMP_HOLD_MAX = 3")
assert src.count(old) == 1, "anchor _LAST"
src = src.replace(old, new); n += 1

# ---- 2. clean_reset 也清 hold ----
old = "    _LAST['opp'] = None\n    for k in _CLEAN:"
new = "    _LAST['opp'] = None\n    _LAST['hold'] = 0\n    for k in _CLEAN:"
assert src.count(old) == 1, "anchor clean_reset"
src = src.replace(old, new); n += 1

# ---- 3. 主自检块：替换 read() 里的清洗段 ----
old = """    _CLEAN['total'] += 1
    if not _in_box(s):
        _CLEAN['self'] += 1
        s = _LAST['self'] if _LAST['self'] is not None else s
    else:
        _LAST['self'] = s
"""
new = """    _CLEAN['total'] += 1
    # ★ 2026-11-08：除「出盒」外再加一道「单拍位移上限」。
    #   `_in_box` 拦不住 -7.682 -> +7.749 这种同盒内的大跳，而这类跳在
    #   combo2 里占了 36%（同一地址在长动画期间读到了别的对象）。
    #   物理上单拍最多 1.8 身位（ult_a 冲刺），6.0 已是 3 倍余量。
    _jump = None
    if _LAST['self'] is not None:
        _p0 = _LAST['self']
        _jump = math.sqrt((s[0] - _p0[0]) ** 2 +
                          (((s[1] - _p0[1]) + (s[2] - _p0[2])) / SQ2) ** 2)
    _ok, _why = True, ""
    if not _in_box(s):
        _ok, _why = False, "box"
    elif _jump is not None and _jump > JUMP_MAX and _LAST['hold'] < JUMP_HOLD_MAX:
        _ok, _why = False, "jump"
    if not _ok:
        _CLEAN['self'] += 1
        _LAST['hold'] += 1
        # 连续超限到 JUMP_HOLD_MAX 就认了（真传送），否则沿用上一有效值
        if _LAST['hold'] < JUMP_HOLD_MAX and _LAST['self'] is not None:
            s = _LAST['self']
        else:
            _LAST['self'] = s
            _LAST['hold'] = 0
    else:
        _LAST['hold'] = 0
        _LAST['self'] = s
"""
assert src.count(old) == 1, "anchor clean block"
src = src.replace(old, new); n += 1

# ---- 4. 返回值补 dz / jump / pos_ok / pos_why ----
old = """        "hself": round(height_of(s), 4),
        "hopp": round(height_of(o), 4),
    }"""
new = """        "hself": round(height_of(s), 4),
        "hopp": round(height_of(o), 4),
        # ★ 位置质量标记：下游（autoplay/dashboard/训练集）可据此过滤，
        #   而不是像以前那样把 pos_ok 写死 True。
        "dz": round(abs(s[1] - s[2]), 4),
        "jump": None if _jump is None else round(_jump, 4),
        "pos_ok": bool(_why == ""),
        "pos_why": _why,
    }"""
assert src.count(old) == 1, "anchor return"
src = src.replace(old, new); n += 1

ast.parse(src)
io.open(P, "w", encoding="utf-8", newline="\n").write(src)
print("ok, %d patches applied" % n)
