#!/usr/bin/env python
"""pos_live.py —— 我方/敌方实时世界坐标（内存读取，面板唯一数据源）。

坐标系（本版本实测，2026-11-04）
--------------------------------
缓冲区里的三元组**不是** y=const 的平面：
    横向轴 = (1,0,0)            走 E/W 只改 x
    水平行进轴 = (0,1,1)/√2      走 N/S 让 y、z 等量同向变化
    高度轴 = (0,1,-1)/√2         站立时 y ≈ z

所以「地面距离」必须投影，不能直接 √(dx²+dz²)：
    d = sqrt( Δx² + ((Δy+Δz)/√2)² )
站立判据用 `|y - z|` 小，不要拿 y 绝对值去比某个数（每局 y/z 基准会变）。

已知地址（pid 8728，本局）
--------------------------
    self 0x780dc780eac0   (+0x18 处存着敌人出生点 (4.0,-2.0,2.8) 常量)
    opp  0x780dcad9b8c0   经 A/B/C 三项裁决通过（召唤贴身 / 走开不动 / 再召唤回身边）

**长按复位（input swipe 1024 88 1024 88 1600）= 整局重开，Fighter 对象重建，地址全废。**
短按复位 R.tap(1024,88) 只重置敌人，两个地址都还有效。

用法
----
    py pos_live.py --check         读一次双方坐标与地面距离
    py pos_live.py --loop 10       连读 10 次（100 Hz 上限，实测 ~1.1 ms/次）
    py pos_live.py --save          把当前 pid + 地址写回 models/pos_field.json
    py pos_live.py --bench         测读取吞吐
"""
import os
import sys
import math
import json
import time
import struct
import argparse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import nrtread
import relaunch as R

CACHE = os.path.join(HERE, "..", "models", "pos_field.json")
SQ2 = math.sqrt(2.0)

# 默认地址每次重建都会变（游戏崩溃/重开后 Fighter 对象全部重建），
# 所以启动时从 models/pos_field.json 读；下面的常量只是最后的兜底。
SELF_ADDR = 0x780dc966ce20
OPP_ADDR = 0x780dcaae8e20
_AUTO = os.environ.get("NRT_NO_POS_LOAD", "") != "1"


def grd(a, b):
    """地面投影距离（身位）。**不含高度**。

    ★★★ 2026-11-12 修：原式 `((Δy) + (Δz))/√2` = `√2·Δz + Δh`，把离地高度算进了
      水平距离（y = z + √2·h）。实测 `prog/verify_addr.py`：被击飞时 y 从 2.35 涨到
      4.19 而 z 恒 -0.9045，旧式会让 dist 从 1.3 虚增到 5.2。地面时 y==z，两种写法
      逐位相同，所以历史数据里「双方都在地面」的 dist 不受影响。
    """
    dx = a[0] - b[0]
    dh = (a[2] - b[2]) * SQ2
    return math.sqrt(dx * dx + dh * dh)


def height_of(p):
    """相对地面的高度分量（站立≈0）。"""
    return (p[1] - p[2]) / SQ2


def _addr(v):
    return int(v, 16) if isinstance(v, str) else int(v)


def load():
    """读 models/pos_field.json 的 (pid, self_addr, opp_addr)。

    ★ 2026-11-04 修：pos_field.json 的字段名**不是** self_t/self_cur 那套旧约定。
      `pos_rebuild.save()` 实际写的是 `self_t`（transform 地址）与 `opp_cur`，
      而 `self_cur` 有时是血量基址的同名污染项（早期脚本留下的）。
      这里按优先顺序取，取不到就依次退到下一个候选键，绝不再静默用模块常量兜底
      ——那个兜底会让「读到的地址是上一局残留」这件事看起来像正常读取。
    """
    try:
        with open(CACHE, "r", encoding="utf-8") as f:
            d = json.load(f)
    except Exception:
        return None, SELF_ADDR, OPP_ADDR
    st = d.get("self_t") or d.get("self_cur") or hex(SELF_ADDR)
    # ★ 2026-11-06 修：`opp_cur` 显式为 None 表示「本局敌方地址没找到」，
    #   这时必须返回 0（= 无地址），**不能**退回 `opp_t` 或模块常量 `OPP_ADDR`。
    #   原来的 `d.get("opp_cur") or d.get("opp_t") or hex(OPP_ADDR)` 会让
    #   「pos_rebuild 明确清空」变成「悄悄用上一局/硬编码的死地址」，
    #   于是 sane() 只能靠读到 -12345 才发现，面板会先显示一串假坐标。
    if "opp_cur" in d:
        op = d.get("opp_cur")
        if not op:
            return d.get("pid"), _addr(st), 0
    else:
        op = d.get("opp_t") or hex(OPP_ADDR)
    try:
        return d.get("pid"), _addr(st), _addr(op)
    except Exception:
        return None, SELF_ADDR, OPP_ADDR


def save(pid=None, self_t=None, opp=None):
    pid = pid if pid is not None else int(R.pid())
    self_t = self_t or SELF_ADDR
    opp = opp or OPP_ADDR
    old = {}
    try:
        old = json.load(open(CACHE, encoding="utf-8"))
    except Exception:
        pass
    old.update({"pid": int(pid), "self_t": "0x%x" % self_t, "self_cur": "0x%x" % self_t,
                "opp_cur": "0x%x" % opp, "ts": time.time(),
                "basis": {"x": [1, 0, 0], "horiz": [0, 0.70710678, 0.70710678],
                          "up": [0, 0.70710678, -0.70710678]}})
    json.dump(old, open(CACHE, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return old


_PID_CACHE = {'pid': None}

# ★ 2026-11-19：`_read_tf` 的 pid 不匹配告警去重。存的是上次报警时那一对 (缓存 pid, 当前 pid)，
#   只有这对值变化（= 又换进程了）才再打一行；否则每帧都刷会把日志淹掉。
_PID_WARNED = {'pair': None}

# ★ 2026-11-08 新增：出盒坐标清洗（冲刺位移帧）
#   实测 `air_stats --attack`：self x = -10.543（场地 |x| ≤ 7.743）、hself 漂到
#   0.8067，17.8% 的攻击帧都是这样；**空读 4000 次 0 命中**，只有按键后才出现，
#   而且 burst 连读 8 次得到 x=[-10.543]×5 → [-7.543]×3，约 6 ms 就自愈。
#   邻域 dump（±0x60 共 48 个 float）全是乱值 → 不是偏移变了，是游戏在技能位移帧
#   真的往这个槽写入了超场地坐标（-7.543 − 3.0 的整数值像位移累加）。
#   对观测这是纯噪声（会把距离/高度算成 3~4 个身位的假值），所以在这里挡掉：
#   出盒时**保持上一有效值**，并把 stale 计数暴露出去，让上层知道这一拍是补的。
_LAST = {'self': None, 'opp': None, 'hold': 0}

# ★ 单拍位移物理上限（2026-11-08 按动作实测定标）：
#   正常 move p99=0.78 / skill1 max=1.21 / ult_a max=1.77 / c1a max=1.55；
#   脏读样本是 7.03 / 14.04 / 31.44。取 6.0 = 最慢冲刺的 3 倍余量。
#   JUMP_HOLD_MAX：连续 3 拍超限就无条件接受（开局/复位/召唤会真传送）。
JUMP_MAX = 6.0
JUMP_HOLD_MAX = 3
_CLEAN = {'self': 0, 'opp': 0, 'total': 0}
# ★ 2026-11-09：优先走 Q32.32 `KHTransform.m_position`（真坐标）。
#   环境变量 `NRT_POS_SRC=float` 可强制回退旧的 float32 地址路径（排障用）。
_USE_TF = os.environ.get("NRT_POS_SRC", "transform") != "float"


def clean_stats():
    """清洗计数：``{"self": n, "opp": n, "total": n}``（累计）。"""
    return dict(_CLEAN)


def clean_reset():
    _LAST['self'] = None
    _LAST['opp'] = None
    _LAST['hold'] = 0
    for k in _CLEAN:
        _CLEAN[k] = 0


def _in_box(p):
    """我方坐标是否可信（撞到场地盒外就是冲刺位移帧的假写法）。"""
    if p is None:
        return False
    if any(math.isnan(v) or math.isinf(v) for v in p):
        return False
    if abs(p[0]) > (SPAN_X + 0.8) or abs(p[1]) > 6.0 or abs(p[2]) > 6.0:
        return False
    if p == (0.0, 0.0, 0.0):
        return False
    return True


def _addr_ok(p):
    """敌方坐标是否可信 —— ★ 只拦「地址失效」，**不拦出盒**。

    2026-11-08 血的教训：一开始对 opp 也用了 `_in_box`，结果实测把
    `raw=(-8.602,-0.093,-0.818)` 当成脏读、冻在上一有效值 `(-7.599,...)` 长达
    0.8 s 以上。可这个 -8.602 是**木桩被连招打退到墙外**的真实坐标：
    历史数据里「对手站在走不到的地方（|x|>7.74）」占 27% 的步数，`autoplay`
    还专门写了 `OPP_OUT_MARGIN/OPP_OUT_LIMIT` 来处理它。用场地盒去筛等于把
    一个高频合法状态整段抹平，dist 会假性缩到贴身。
    所以这里只挡：NaN/Inf、全零、越界到离谱（|x|>12 或 |y|,|z|>8 = 明显读错地址）、
    以及设备侧未映射地址哨兵 -12345。
    """
    if p is None:
        return False
    if any(math.isnan(v) or math.isinf(v) for v in p):
        return False
    if p == (0.0, 0.0, 0.0):
        return False
    if abs(p[0]) > 12.0 or abs(p[1]) > 8.0 or abs(p[2]) > 8.0:
        return False
    if abs(p[0] + 12345.0) < 1.0:
        return False
    return True


def _bootstrap():
    """模块导入时把缓存里的地址装进全局（--self/--opp 仍可覆盖）。"""
    global SELF_ADDR, OPP_ADDR
    if not _AUTO:
        return
    try:
        pid, st, op = load()
        SELF_ADDR, OPP_ADDR = st, op
    except Exception:
        pass


def reload():
    """重新从缓存文件读地址（fixpanel 写完盘后必须调用，否则还是旧地址）。"""
    _bootstrap()
    return SELF_ADDR, OPP_ADDR


def _read_tf(rd, pid):
    """★ 2026-11-12 改源：走 `tf_dd`（纯 dd/nrtread 通道的 9 槽 Q32 结构）。

    为什么再次换源（`docs/COORD_Q32.md` 八之五）
    -------------------------------------------
    新版 1.80.80.8 下 `nrtclass --class` 被腾讯 TP（libzyte）以 SIGSEGV 必杀，
    `KHTransform` 的 klass 反推路线（`transform.py`）整体失效；`nrtunity --diff`
    （process_vm_readv 连续两次全量）同样招杀。唯一安全通道是 `/proc/<pid>/mem`。
    9 槽结构的轴语义已在 `prog/calib_yz.py` 实测确认：
        (slot0, slot1, slot2) == 旧 float32 路径的 (x, y, z)
        slot1-slot2 的 √2 分之 = 离地高度
    所以下面的 `_conv` 与 `grd()` / `height_of()` **完全不用改**。

    坐标系换算（保持不变）
    ----------------------
    旧约定 `(y, z)` 是旋转基：`v=(y+z)/√2` 水平纵深、`h=(y−z)/√2` 高度。
    `tf_dd.pos()` 直接返回 `(x, y, z)`，这里原样透传即可。

    返回 None 表示「本局地址未标定或不可读」，调用方回退旧路径。
    """
    try:
        import tf_dd as DD
    except Exception:
        return None
    st, ot = DD.addrs()
    if not st or not ot:
        return None
    if pid is not None:
        # 地址属于哪个进程：缓存里有 pid 就比一下（locate2 --write 会写）
        c = DD._cache_c()
        if c.get("pid") and int(c["pid"]) != int(pid):
            # ★ 2026-11-19：这条 return 原来完全静默，是「坐标不可用但日志无痕」的根因：
            #   缓存 pid 属于旧进程 → 这里退出 → read() 落到失效的旧 float 地址 →
            #   opp 被 `_addr_ok` 拒成 None、dist=None，而 pos_ok 仍是 True。
            #   现在显式打一行（带两个 pid），按 (缓存pid, 当前pid) 去重，pid 再变才重打。
            _pair = (c.get("pid"), int(pid))
            if _PID_WARNED['pair'] != _pair:
                _PID_WARNED['pair'] = _pair
                sys.stderr.write(
                    "[pos_live] _read_tf 跳过：models/transform.json 缓存 pid=%s 与当前 pid=%s " % _pair +
                    "不符，Q32.32 地址属于旧进程 → 本拍只能回退旧 float 地址，" +
                    "opp/dist 可能为 None。需重跑 locate2 --write。\n")
            return None                  # 缓存属于上一个进程，必须先 locate2
    try:
        r = DD.read(rd=rd, p=pid)
    except Exception:
        return None
    if not r.get("ok"):
        return None
    s, o = r.get("self"), r.get("opp")
    if not s or not o:
        return None                      # 进场瞬间还没写好，交给旧路径

    def _conv(p):
        # tf_dd 已直接给出 (x, y, z)，与旧约定同构 —— 不做二次旋转
        return (round(float(p[0]), 4), round(float(p[1]), 4), round(float(p[2]), 4))

    s4, o4 = _conv(s), _conv(o)
    _CLEAN['total'] += 1
    # 新源基本不会出盒；仍保留一道，防 transform 读到半写状态
    _ok, _why = True, ""
    if not _in_box(s4):
        _ok, _why = False, "box"
    if not _ok:
        _CLEAN['self'] += 1
    return {
        "pid": pid,
        "self": s4,
        "opp": o4,
        # ★★★ 2026-11-12 修：纵深只能用 z，不能再用 (Δy+Δz)/√2。
        #   模型 y = z + √2·h，实测（prog/verify_addr.py）被击飞时只有 y 变、
        #   z 不动，走 N/S 时 y、z 同向等量变 → (Δy+Δz)/√2 = √2·Δz + Δh，
        #   把高度算进了水平距离，对手一跳 dist 就虚增。地面上 y==z 两者等价。
        "dist": round(math.sqrt((s4[0] - o4[0]) ** 2 + ((s4[2] - o4[2]) * SQ2) ** 2), 4),
        "dx": round(s4[0] - o4[0], 4),
        "dh": round((s4[2] - o4[2]) * SQ2, 4),
        "dep_self": round(s4[2] * SQ2, 4),   # 地面纵深（不含高度），面板画图用
        "dep_opp": round(o4[2] * SQ2, 4),
        "hself": round(height_of(s4), 4),    # ★ (y−z)/√2 = 真离地高度（站立≈0）
        "hopp": round(height_of(o4), 4),
        "dz": round(abs(s4[1] - s4[2]), 4),
        "jump": r.get("dy"),
        "pos_ok": _ok,
        "pos_why": _why,
        # ★ 2026-11-19：走到这里 self/opp 都从 tf_dd 拿到了，敌方坐标必有效
        "opp_ok": True,
        "src": "dd_sig9",
    }


# ---------------------------------------------------------------- 第三源：fast_build
# ★ 2026-12-13 04:1x 新增。为什么必须加这一源：
#   _read_tf 依赖 models/transform.json（locate2 --write 的产物）。游戏换场景/重启后
#   那个 cache 的 pid 就过期 → _read_tf 返回 None → 落到下面的旧 float32 地址
#   （SELF_ADDR/OPP_ADDR 也是过期的）→ 设备侧对未映射地址回空 →
#   "nrtread: F ... -> " 抛 RuntimeError。实测这条链会把 hp_sanity._approach() 整段打死，
#   日志里就是「[hp_sanity] ⚠ 没量到与木桩的距离」。
#   而 fast_build.read_pos() 只用 actor 的 tf+0x20（Q32.32 三槽），是**当前进程**的活地址，
#   1 ms/次，且 fast_build.build() 已经做到 ~1 s。所以把它插在 _read_tf 之后、
#   旧 float 地址之前：缓存死了也能拿到真坐标。
_FB = {'st': None, 'pid': None, 't': 0.0}


def _fb_out(p, pid):
    """fast_build.read_pos 的 dict → pos_live.read 的形状。"""
    s, o = p.get('self'), p.get('opp')
    if not s or not o:
        return None
    s4 = tuple(round(float(v), 4) for v in s[:3])
    o4 = tuple(round(float(v), 4) for v in o[:3])
    _CLEAN['total'] += 1
    _ok = _in_box(s4)
    if not _ok:
        _CLEAN['self'] += 1
    _LAST['self'] = s4
    _LAST['opp'] = o4
    _LAST['hold'] = 0
    return {
        "pid": pid,
        "self": s4,
        "opp": o4,
        "dist": round(grd(s4, o4), 4),
        "dx": round(s4[0] - o4[0], 4),
        "dh": round((s4[2] - o4[2]) * SQ2, 4),
        "dep_self": round(s4[2] * SQ2, 4),
        "dep_opp": round(o4[2] * SQ2, 4),
        "hself": round(height_of(s4), 4),
        "hopp": round(height_of(o4), 4),
        "dz": round(abs(s4[1] - s4[2]), 4),
        "jump": None,
        "pos_ok": _ok,
        "pos_why": "" if _ok else "box",
        "opp_ok": True,
        "src": "fast_build",
    }


def _read_fb(rd, pid, allow_build=True):
    """走 fast_build 的 actor→tf+0x20 解坐标（不依赖 transform.json）。

    allow_build=False 时只复用已有状态（约 20~25 ms，稳态主路径）；
    allow_build=True 且状态缺失时现场 build（暖 ~1 s，冷启 2~3 s）。
    """
    try:
        import fast_build as FB
    except Exception:
        return None
    st = _FB.get('st')
    # 1) 复用：pid 未变且 pos_addr 现在还能读到有效值
    if st and _FB.get('pid') == pid:
        try:
            p = FB.read_pos(rd, st)
            if p.get('ok'):
                return _fb_out(p, pid)
        except Exception:
            pass
        _FB['st'] = None
    if not allow_build:
        return None
    # 2) 重建（暖 off-cache 约 1 s；冷启 2~3 s）
    try:
        st = FB.build(pid=pid, verbose=False)
    except Exception:
        _FB['st'] = None
        return None
    _FB['st'] = st
    _FB['pid'] = pid
    _FB['t'] = time.time()
    try:
        p = FB.read_pos(rd, st)
    except Exception:
        return None
    if not p.get('ok'):
        return None
    return _fb_out(p, pid)


def _rd():
    """读通道：默认走 mem_dd_reader（toybox dd），与 cd_live._rd() 同口径。

    ★ 2026-12-13 04:2x：原来这里写死 `nrtread.open_reader()`，而 nrtread 的 R/F 文本
      命令在当前设备上整体失效（实测 `nrtread: R 0x... -> ` 空应答，重连无效），
      于是 pos_live 的 _read_tf 直接抛、float 回退也抛 —— 上游 hp_sanity._approach()
      整段打死。cd_live 早就在 2026-12-12 切到 dd 通道了，pos_live 漏改。
      回退开关 NRT_CHANNEL=rpc 与原 cd_live 保持一致。
    """
    if os.environ.get('NRT_CHANNEL', 'dd').lower() == 'rpc':
        return nrtread.open_reader()
    import mem_dd_reader
    return mem_dd_reader.open_reader()


def read():
    """返回 dict(pid, self, opp, dist, dx, dh, hself, hopp)。

    **pid 必须缓存**：R.pid() 走 adb pidof，一次 ~180 ms，每次调用会把读取
    从 0.3 ms 拉到 185 ms。游戏重启后调 refresh_pid()。
    """
    pid = _PID_CACHE['pid']
    if pid is None:
        pid = refresh_pid()          # 内部会 reset_reader，必须在取 reader 之前
    rd = _rd()
    # ★ 优先走 Q32.32 transform（真坐标；敌我不需要标定）；失败回退旧 float 地址
    if _USE_TF:
        # ★ 2026-12-13 04:2x：fast_build 复用优先（20~25 ms）。它持的是**当前 actor 的活
        #   tf 地址**，与 transform.json（可能属于上一个进程/上一个场景）无关。
        #   顺序 = fast_build 复用 → transform 缓存 → 现场 build fast_build → 旧 float 地址。
        _fb = _read_fb(rd, pid, allow_build=False)
        if _fb is not None:
            return _fb
        _st = _read_tf(rd, pid)
        if _st is not None:
            return _st
        # transform 缓存失效（pid 过期/换场景）→ 不要直接跳去死掉的旧 float 地址，
        #   先现场建一次 fast_build 拿活地址。
        _fb = _read_fb(rd, pid, allow_build=True)
        if _fb is not None:
            return _fb
    # **必须走 read_f32**：block_bin 是二进制帧读，小长度时被 TCP 往返拖到 43 ms；
    # read_f32 走文本 F 命令，一次 RPC 读全部 6 个地址，实测 0.54 ms（1861 Hz）。
    if not OPP_ADDR:
        # ★ 2026-11-06 修：`pos_rebuild` 明确判定本局敌方地址没找到时会把 `opp_cur`
        #   写成 None，`load()` 把它转成 OPP_ADDR=0。此前仍然拿 0 当地址去读，设备侧
        #   对未映射地址返回哨兵 -12345.0，于是 dist 被算成 21376.5 身位、面板显示
        #   「BAD opp 出盒」——看起来像坐标坏了，实际是「根本没有敌方地址」。
        #   这里必须直接给 None，让上层（面板/环境）走「未定位」分支。
        v = rd.read_f32([SELF_ADDR, SELF_ADDR + 4, SELF_ADDR + 8])
        s = (v[0], v[1], v[2])
        return {
            "pid": pid,
            "self": tuple(round(float(x), 4) for x in s),
            "opp": None,
            "dist": None,
            "dx": None,
            "dh": None,
            "hself": round(height_of(s), 4),
            "hopp": None,
            # 无敌方地址时同样给出位置质量键，避免下游 KeyError
            "dz": round(abs(float(s[1]) - float(s[2])), 4),
            "jump": None,
            "pos_ok": True,
            "pos_why": "",
            # ★ 2026-11-19：无敌方地址 = 敌方坐标不可用。pos_ok 只描述「我方」
            #   （原语义保持 True 不变），敌方质量单独用 opp_ok 表达。
            "opp_ok": False,
            # ★ 2026-11-19：补 src —— autoplay:3765 靠它区分「真坐标」与「旧 float32 副本」，
            #   原来只有 _read_tf 的返回值带 src，float 路径没有，于是那个分支恒假。
            "src": "float",
        }
    v = rd.read_f32([SELF_ADDR, SELF_ADDR + 4, SELF_ADDR + 8,
                     OPP_ADDR, OPP_ADDR + 4, OPP_ADDR + 8])
    s = (round(float(v[0]), 4), round(float(v[1]), 4), round(float(v[2]), 4))
    o = (round(float(v[3]), 4), round(float(v[4]), 4), round(float(v[5]), 4))
    # ★ 出盒清洗：**只针对我方**。实测攻击段 self x=-10.543（场地 |x|≤7.743），
    #   约 6 ms 自愈，是技能位移帧的假写法 → 沿用上一有效值。
    #   敌方**绝不能**这样处理，见 `_addr_ok` 里的教训注释。
    _CLEAN['total'] += 1
    # ★ 2026-11-08：除「出盒」外再加一道「单拍位移上限」。
    #   `_in_box` 拦不住 -7.682 -> +7.749 这种同盒内的大跳，而这类跳在
    #   combo2 里占了 36%（同一地址在长动画期间读到了别的对象）。
    #   物理上单拍最多 1.8 身位（ult_a 冲刺），6.0 已是 3 倍余量。
    _jump = None
    if _LAST['self'] is not None:
        _p0 = _LAST['self']
        # ★ 2026-11-12：这里同样只用 z 算地面位移。旧式 `(Δy+Δz)/√2` 把离地高度
        #   算进了位移，角色被击飞时 `_jump` 会超过 JUMP_MAX 被误判成「脏读」，
        #   随后被 `s = _LAST['self']` 回退成旧坐标 —— 面板上就是「位置卡住不动」。
        _jump = math.sqrt((s[0] - _p0[0]) ** 2 +
                          (((s[2] - _p0[2]) * SQ2)) ** 2)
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
    # ★ 2026-11-19：_opp_from_last 记录「本拍 opp 是不是拿上一有效值顶替的」，
    #   末尾的 src 靠它区分 "float"（本拍真读到）与 "float_last"（沿用旧值）。
    _opp_from_last = False
    if not _addr_ok(o):
        _CLEAN['opp'] += 1
        if _LAST['opp'] is not None:
            o = _LAST['opp']
            _opp_from_last = True
        # 没有历史值时保留脏读原值（与旧行为一致），此时 opp_ok 仍会算成 False
    else:
        _LAST['opp'] = o
    return {
        "pid": pid,
        "self": s,
        "opp": o,
        "dist": round(grd(s, o), 4),
        "dx": round(s[0] - o[0], 4),
        # ★ 2026-11-12：纵深只用 z（见 `grd()` 的修正说明）
        "dh": round((s[2] - o[2]) * SQ2, 4),
        "dep_self": round(s[2] * SQ2, 4),
        "dep_opp": round(o[2] * SQ2, 4),
        "hself": round(height_of(s), 4),
        "hopp": round(height_of(o), 4),
        # ★ 位置质量标记：下游（autoplay/dashboard/训练集）可据此过滤，
        #   而不是像以前那样把 pos_ok 写死 True。
        "dz": round(abs(s[1] - s[2]), 4),
        "jump": None if _jump is None else round(_jump, 4),
        "pos_ok": bool(_why == ""),
        "pos_why": _why,
        # ★ 2026-11-19：旧 float 通道补 opp_ok —— 此前 opp 被 `_addr_ok` 拒（旧地址/脏读）
        #   后也没有任何标志，上层看见 dist 有值就当好坐标用。用回退后的 o 判定。
        "opp_ok": bool(_addr_ok(o)),
        # ★ 2026-11-19：同上，float 通道也标 src（值域 dd_sig9 / float / float_last）；
        #   本拍 opp 来自 `_LAST['opp']` 时标 float_last，让上层分清「真读到」与「沿用旧值」。
        "src": "float_last" if _opp_from_last else "float",
    }


def refresh_pid():
    """游戏重启后调用：重读 pid 并把 nrtread 切到新进程。

    ⚠ **不要 reset_reader()**（2026-11-04 踩过）：reset 会关掉共享连接并新建一条，
    而 nrt_state 里的旧引用会在下一次 _retry 时再建第二条 —— 设备侧 nrtread 是
    串行 accept，第二条连接永远排在后面等到超时，整个面板就卡死在第一帧。
    这里只对同一条共享连接发一次 S <pid>。
    """
    pid = int(R.pid())
    _PID_CACHE['pid'] = pid
    try:
        _rd().set_pid(pid)
    except Exception:
        pass
    _FB['st'] = None          # 换进程 → fast_build 状态作废
    return pid


def read_dash():
    """dashboard.py 兼容层。

    键名按**几何含义**，不是原始分量名：
      dist_x  = 横向 |Δu|（u 轴，即内存里的 x）
      dist_v  = 水平纵深 |Δv|（v = (Δy+Δz)/√2，走 N/S 变的是它）
      gap_h   = 高度差（h = (y−z)/√2；站立=0，浮空为正）
    dist = hypot(dist_x, dist_v)，**不含高度**。旧键名 dist_z/gap_y 是错的：
    它存的是投影后的 v 而不是内存 z，照那个名字反推会把高度混回距离。
    """
    st = read()
    if st["opp"] is None or st["dist"] is None:
        # 敌方未定位：四个派生量都必须是 None，绝不能塞 abs(None) 或算出假距离。
        return {
            "self": st["self"],
            "opp": None,
            "dist": None,
            "dist_x": None,
            "dist_v": None,
            "gap_h": None,
            "ok": False,
        }
    return {
        "self": st["self"],
        "opp": st["opp"],
        "dist": st["dist"],
        "dist_x": abs(st["dx"]),
        "dist_v": abs(st["dh"]),
        "gap_h": st["hself"] - st["hopp"],
        "ok": True,
    }


SPAN_X = 7.743      # field_bounds 实测：角色可达 |x| 上限


def sane(st):
    """坐标合理性：非全零、在场地盒内、没有 NaN。

    敌方为 None 是**合法状态**（本局敌方地址没定位到），返回 (False, 原因)，
    由上层决定「只显示我方」还是「未定位」。
    """
    for key in ("self", "opp"):
        p = st[key]
        if p is None:
            if key == "opp":
                return False, "opp 未定位（本局无地址）"
            return False, "self 未定位（地址失效）"
        if any(math.isnan(v) or math.isinf(v) for v in p):
            return False, "%s 有 NaN/Inf %s" % (key, p)
        # ★ 用实测场地包围盒判定，而不是「差不多就行」的 20/10/10。
        # 2026-11-04 main3 采集里混进了 self.x = 8.5→22.97 的帧（连涨五帧、
        # y 同步升到 7.79），旧阈值 20 全部放行 → dist 被算到 34 身位，
        # 直接污染 BC 的距离维度。实测可达上限 |x| ≤ 7.743。
        if abs(p[0]) > (SPAN_X + 0.8) or abs(p[1]) > 6.0 or abs(p[2]) > 6.0:
            return False, "%s 出盒 %s（场地 x ≤ %.2f）" % (key, p, SPAN_X)
        if p == (0.0, 0.0, 0.0):
            return False, "%s 全零（地址失效）" % key
    return True, "OK"


def bench(n=300):
    t0 = time.time()
    for _ in range(n):
        read()
    dt = time.time() - t0
    print("[pos] %d 次 / %.3f s = %.3f ms/次 = %.0f Hz" % (n, dt, dt * 1000.0 / n, n / dt))


def main():
    global SELF_ADDR, OPP_ADDR
    _bootstrap()
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--loop", type=int, default=0)
    ap.add_argument("--save", action="store_true")
    ap.add_argument("--bench", action="store_true")
    ap.add_argument("--self", dest="self_a", default=hex(SELF_ADDR))
    ap.add_argument("--opp", dest="opp_a", default=hex(OPP_ADDR))
    a = ap.parse_args()

    SELF_ADDR = int(a.self_a, 16)
    OPP_ADDR = int(a.opp_a, 16)

    if a.save:
        print("[pos] 写入", save(None, SELF_ADDR, OPP_ADDR))

    if a.bench:
        bench()
        return

    if a.loop:
        for i in range(a.loop):
            st = read()
            ok, why = sane(st)
            print("%3d %s self=%s opp=%s d=%.3f %s"
                  % (i, "OK " if ok else "BAD", st["self"], st["opp"], st["dist"], "" if ok else why))
            time.sleep(0.1)
        return

    st = read()
    ok, why = sane(st)
    print("[pos] pid=%d" % st["pid"])
    print("[pos] self  %s  高度 %+.3f" % (st["self"], st["hself"]))
    print("[pos] opp   %s  高度 %+.3f" % (st["opp"], st["hopp"]))
    print("[pos] 地面距离 %.3f 身位  (dx=%.3f, 水平=%.3f)" % (st["dist"], st["dx"], st["dh"]))
    print("[pos] 合理性: %s %s" % ("OK" if ok else "BAD", why))


if __name__ == "__main__":
    main()


_bootstrap()
