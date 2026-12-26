#!/usr/bin/env python
"""实时监控面板：血量 / 奥义点（查克拉）/ 双方坐标 / 受击框 / CD / 技能范围。

左右分栏：左边我方，右边对手，中间是距离与相对关系。

用法：
    py dashboard.py                 # 起在 http://127.0.0.1:8770
    py dashboard.py --port 8771
    py dashboard.py --console       # 不开网页，直接在终端刷屏

数据来源（全部内存，不截图）：
    血量    nrt_state.read(validate=False)         ~1.4 ms
    奥义点  orb_mem.get()                          ~0.44 ms
    坐标    pos_mem.read()                          ~1 ms
    CD      cd_mem / 事件自管（内存地址重启会失效）

注意：
    · 受击框目前是「估算值」（`HITBOX_R` 常数 + 实测推导），面板上标了「估算」，
      真实受击框要靠 range_cal2.py --hitbox 实测后才能替换。
    · 技能范围读 models/range_cal.json（训练场实测，单位=身位）。
"""
import os
import re
import sys
import json
import math
import time
import argparse
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import nrtquiet  # noqa: F401  —— 必须最先 import：屏蔽 adb.exe 弹窗（m23836）

import nrt_state as S
import nrtread
import pos_live as PM

MODELS = os.path.join(HERE, "..", "models")

# 受击框（估算）：角色本体半径，单位=身位。真实值待实测。
HITBOX_R = 0.22
# 技能范围兜底（range_cal.json 缺项时用）
RANGE_FALLBACK = {
    "attack": 0.90, "skill1": 2.47, "skill2": 3.84, "skill3": 2.76,
    "c1a": 3.00, "c1c2": 1.04, "c2a": 0.90, "c3c2": 3.85, "c3a": 3.85,
}
SKILL_CN = {
    "attack": "普攻", "skill1": "一技能 炎凰燎云破", "skill2": "二技能 惊蛰破阵曲",
    "skill3": "三技能", "c1a": "踏焰追云纵", "c1c2": "燎原十八拍",
    "c2a": "疾电穿云刺", "c3c2": "飞鸟折白梅", "c3a": "双剑齐鸣",
}
# ★ 2026-11-06 修正：这张表原来写的是「训练场不消耗 CD」时代的猜测值，
#   实测（`cd_measure.py`，血量真值 + 贴脸固定条件）后全部推翻：
#     skill1 真实 CD = **12.0 s**（`docs/NINJA_NUMBERS.md` 官方值也是 12 s），
#     原来写 0.25/4.5，小了 20~40 倍 —— 采集器按旧表判「CD 好了」就狂按，
#     技能动画被吞、血量不掉，命中率被系统性压低（d4 里 skill1 6 次全 miss）。
#   `attack` 3.40 不是游戏 CD，是「16 连按一轮」的墙钟时间（单点只有 0.008 伤害，
#   连按 16 次才 0.1018，见 `attack_combo_test.py`）。
CD_MAX = {"attack": 3.40, "skill1": 12.0, "skill2": 10.0, "skill3": 8.0,
          "c1a": 12.0, "c1c2": 12.0, "c2a": 10.0, "c3c2": 8.0, "c3a": 8.0,
          "scroll": 20.0, "sub": 15.0, "summon": 3.00}

STATE = {}
LOCK = threading.Lock()
T0 = time.time()
# 面板「让位」：超过这么多秒没人查看，就释放设备读连接给标定脚本用。
IDLE_RELEASE = float(os.environ.get("NRT_DASH_IDLE", "75"))
_LAST_HIT = [time.time()]
# 主动让位：GET /api/yield?secs=200 → 面板在这段时间内关掉读连接，
# 让标定脚本独占设备侧的串行 accept（浏览器开着页面时 _LAST_HIT 会一直刷新，
# 光靠 idle 让位不够）。脚本用完再 GET /api/resume 提前收回。
_YIELD_UNTIL = [0.0]


def load_range():
    """技能射程（身位）。返回 (range, stat)。

    `max_hit` 是 2026-11-03 的单次抽样，系统性偏高（skill1 记的 2.47 实际边界
    在 1.86~2.38）。`_stat.reliable` 是后来用 27 发 / 2237 发采集样本统计出来的
    半峰射程，更接近实战边界 —— 所以优先用它，`max_hit` 只当兜底。

    `stat` 里带每档命中率，前端拿它按概率着色（而不是布尔式的高亮）。
    """
    r = dict(RANGE_FALLBACK)
    stat = {}
    try:
        with open(os.path.join(MODELS, "range_cal.json"), "r", encoding="utf-8") as f:
            d = json.load(f).get("skills", {})
        for k, v in d.items():
            st = v.get("_stat") or {}
            rel = st.get("reliable")
            if rel:
                r[k] = float(rel)
                stat[k] = {"src": st.get("src"), "peak": st.get("peak"),
                           "n": st.get("n"), "curve": st.get("curve")}
            elif v.get("max_hit"):
                r[k] = float(v["max_hit"])
    except Exception:
        pass
    return r, stat


RANGE, RANGE_STAT = load_range()

# ★ 2026-11-06 新增：**有效射程**（含冲刺自位移）。
# `range_cal.json` 里的值是「站着不动能打多远」，而 skill1/skill3/extra/c3c2/c3a
# 这五个是冲刺型：判定发生在冲刺途中，实测 skill1 在 6.12 身位仍 100% 命中、
# 背向同距离 0% —— 真实有效距离 ≈ 标称 + 冲刺距离。面板只显示标称值会让人
# 误判「6 身位不可能打到」，所以两列都给。
DASH_REACH = {"skill1": 4.82, "skill3": 3.24, "extra": 4.82,
              "c3c2": 3.48, "c3a": 3.65, "attack": 0.46}


def effective_reach():
    out = {}
    for k, v in RANGE.items():
        if v is None:
            out[k] = None
        else:
            out[k] = round(float(v) + float(DASH_REACH.get(k, 0.0)), 2)
    return out


REACH = effective_reach()
# 面板「在射程内」判定用这个（旧代码写死 3.85，等于忽略了所有冲刺招）
REACH_MAX = max([v for v in REACH.values() if v] or [3.85])


# ---------------------------------------------------------------- 采集旁路
_LIVE_PATH = os.path.join(MODELS, "live_state.json")
LIVE_TTL = 3.0


def _read_live():
    """读采集器写的 live_state.json；太旧或不存在就返回 None（回退去抢连接）。

    TTL 取 3 s：采集器 10 Hz、每 5 拍写一次 = 0.5 s 一次。
    3 s 没更新说明采集器已经退出或卡死，此时必须回退到自己读，
    否则面板会一直显示一份过期数据 —— 那比空白更糟。
    """
    try:
        with open(_LIVE_PATH, "r", encoding="utf-8") as f:
            d = json.load(f)
    except Exception:
        return None
    age = time.time() - float(d.get("t") or 0.0)
    if age > LIVE_TTL:
        return None
    out = {
        "live_age": round(age, 2),
        "pid": d.get("pid"),
        "hp_self": d.get("hp_self"),
        "hp_opp": d.get("hp_opp"),
        "orbs_self": d.get("orbs_self"),
        "self": d.get("self"),
        "opp": d.get("opp"),
        "dist": d.get("dist"),
        "dist_src": d.get("dist_src"),
        "act_now": d.get("aname"),
    }
    if out["hp_self"] is not None and out["hp_opp"] is not None:
        out["hp_diff"] = round(float(out["hp_self"]) - float(out["hp_opp"]), 4)
    return out


# ---------------------------------------------------------------- 采集线程
def collector(hz=20.0):
    period = 1.0 / max(1.0, hz)
    hp_s = hp_o = None
    pos_ok = False
    while True:
        t = time.time()
        rec = {"t": round(t - T0, 2), "ts": time.strftime("%H:%M:%S")}

        # ══════════════════════════════════════════════════════════════
        # ★ 旁路：采集器（autoplay）正在跑时，直接读它写的 live_state.json
        # ══════════════════════════════════════════════════════════════
        # 设备侧 nrtread 串行 accept，一条连接独占。采集器和面板同时要读，
        # 必然有一个 TimeoutError。用户已经三次反馈「面板没数据」——
        # 根因就是采集跑着的时候面板根本抢不到连接。
        # autoplay 每 5 拍会把血量/奥义点/坐标/距离/动作写进这个文件，
        # 面板优先消费它：数据是同一批、延迟 <0.5 s，且完全不碰 nrtread。
        live = _read_live()
        if live is not None:
            rec.update(live)
            rec["mode"] = "live"
            # 采集器给的是锚点距离，直接可用；位置也来自它（我方坐标可靠）
            rec["pos_ok"] = (live.get("dist") is not None
                             and live.get("self") is not None)
            rec["hp_src"] = "autoplay"
            with LOCK:
                STATE.clear()
                STATE.update(rec)
            time.sleep(0.3)
            continue

        # **让位机制（2026-11-04）**：设备侧 nrtread 是串行 accept，只服务一条连接。
        # 面板常驻时，其他标定脚本一律 TimeoutError。所以超过 IDLE_RELEASE 秒没人
        # 打开页面/拉 /api/state，就主动关掉读连接让给别人；有人回来自动重连。
        yielding = time.time() < _YIELD_UNTIL[0]
        if yielding or time.time() - _LAST_HIT[0] > IDLE_RELEASE:
            nrtread.reset_reader()
            rec["idle"] = True
            rec["yield"] = round(max(0.0, _YIELD_UNTIL[0] - time.time()), 1)
            with LOCK:
                STATE.clear()
                STATE.update(rec)
            time.sleep(1.0)
            continue

        # 血量：优先用 fighter table 直接读（训练场/实战都成立，不依赖血条颜色）
        try:
            import htable as HT
            pr = HT.read_pair()
            if pr:
                hp_s, hp_o, raw = pr
                rec["hp_self"] = round(hp_s, 4)
                rec["hp_opp"] = round(hp_o, 4)
                rec["hp_self_raw"] = raw[0]
                rec["hp_opp_raw"] = raw[2]
                rec["hp_max"] = raw[1]
                rec["hp_src"] = "table"
        except Exception as e:
            rec["err_ht"] = str(e)[:60]

        if "hp_self" not in rec:
            try:
                st = S.read(validate=False, with_orbs=False)
                hp_s = st["self"]["ratio"]
                hp_o = st["opp"]["ratio"]
                rec["hp_self"] = round(hp_s, 4)
                rec["hp_opp"] = round(hp_o, 4)
                rec["hp_self_raw"] = st["self"]["hp"]
                rec["hp_opp_raw"] = st["opp"]["hp"]
                rec["hp_max"] = st["self"]["max"]
                rec["hp_src"] = "cache"
            except Exception as e:
                rec["err_hp"] = str(e)[:80]

        try:
            rec["pid"] = S._pid_int()
        except Exception:
            pass

        # 奥义点
        try:
            import orb_mem as OM
            n = OM.get()
            rec["orbs_self"] = int(n) if n is not None else None
        except Exception as e:
            rec["orbs_self"] = None
            rec["err_orb"] = str(e)[:60]

        # 对手奥义点（训练场木桩不变，实战才有意义；定位见 orb_opp.py）
        try:
            import orb_opp as OO
            n = OO.get_opp()
            rec["orbs_opp"] = int(n) if n is not None else None
        except Exception:
            rec["orbs_opp"] = None

        # 坐标
        try:
            pr = PM.read_dash()
            # **必须过 sane()**（2026-11-04 修）：设备侧未映射地址返回 -12345.0，
            # 旧代码只要 try 不抛就把 pos_ok 置 True，面板会把 -12345 显示成
            # 「有效坐标」，守护进程也因此永远发现不了坐标失效。
            #
            # 2026-11-05 追加：self / opp **分别**判。原先 sane() 只要有一侧出盒就整对
            # 否决，但面板仍把两侧原始值照抄上去 —— 敌方地址失效时窗口里照样显示
            # 一组像模像样的坐标 + dist，比留空更容易骗人。现在失效的一侧直接写 None。
            def _ok(p):
                # ★ 2026-11-06 修：敌方未定位时 PM.read_dash() 直接返回 opp=None
                #   （见 pos_live.read 的 OPP_ADDR=0 分支），此前这里 `for v in p`
                #   会抛 TypeError，被外层 except 吞掉 → 整块坐标显示成「读失败」。
                if p is None:
                    return False
                if any(math.isnan(v) or math.isinf(v) for v in p):
                    return False
                if abs(p[0]) > (PM.SPAN_X + 0.8) or abs(p[1]) > 6.0 or abs(p[2]) > 6.0:
                    return False
                return tuple(p) != (0.0, 0.0, 0.0)

            self_ok = _ok(pr["self"])
            opp_ok = _ok(pr["opp"])
            pos_ok = self_ok and opp_ok
            rec["pos_ok"] = pos_ok
            rec["self_ok"] = self_ok
            rec["opp_ok"] = opp_ok
            rec["self"] = [round(v, 3) for v in pr["self"]] if self_ok else None
            rec["opp"] = [round(v, 3) for v in pr["opp"]] if opp_ok else None
            if pos_ok:
                rec["dist"] = round(pr["dist"], 3)
                rec["dist_x"] = round(pr["dist_x"], 3)
                rec["dist_v"] = round(pr["dist_v"], 3)
                rec["gap_h"] = round(pr["gap_h"], 3)
            else:
                rec["dist"] = rec["dist_x"] = rec["dist_v"] = rec["gap_h"] = None
                _pair_ok, _why = PM.sane({"self": pr["self"], "opp": pr["opp"]})
                if _pair_ok:
                    _why = "我方坐标失效" if not self_ok else "敌方坐标失效"
                rec["err_pos"] = str(_why)[:80]
        except Exception as e:
            rec["pos_ok"] = False
            rec["self_ok"] = rec["opp_ok"] = False
            rec["self"] = rec["opp"] = None
            rec["dist"] = rec["dist_x"] = rec["dist_v"] = rec["gap_h"] = None
            rec["err_pos"] = str(e)[:80]
        rec["pos_ok"] = rec.get("pos_ok", False)

        # CD：内存优先，失败用「事件自管」兜底
        rec["cd"] = cd_snapshot()

        rec["range"] = RANGE
        rec["range_stat"] = RANGE_STAT
        rec["hitbox_r"] = HITBOX_R
        with LOCK:
            STATE.clear()
            STATE.update(rec)
        dt = period - (time.time() - t)
        if dt > 0:
            time.sleep(dt)


# ---------------------------------------------------------------- CD
_CD_LAST = {}
_CD_ADDR = {}


def _load_cd_field():
    try:
        with open(os.path.join(MODELS, "cd_field.json"), "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


_CD_FIELD = _load_cd_field()


def _load_cd_usage():
    """读 nrtnet 写下的「技能下发时刻」日志（models/cd_usage.json）。

    训练场实测没有技能 CD：连放两次 skill1 都是满额伤害（35~45 万/发），
    内存里也找不到倒计时（四版定位法全空）。所以面板的 CD 只能是「自管估值」：
    nrtnet.ActClient.send('act1 N') 时记录时刻，这里算 剩余 = max - 已过。
    """
    try:
        with open(os.path.join(MODELS, "cd_usage.json"), "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def cd_snapshot():
    """返回 {技能: {"remain": 秒, "max": 秒, "src": "mem|est"}}。"""
    out = {}
    now = time.time()
    rd = None
    try:
        rd = S.reader()
    except Exception:
        rd = None

    # **pid 守卫（2026-11-04）**：cd_field.json 绑定的是写入时的 pid，游戏重启后
    # 地址落在未映射页，设备侧 B/F 命令会卡到 socket 超时（实测 60 s），
    # 整个采集循环被拖死、/api/state 一直是空 dict。pid 不符就只走估值。
    try:
        cur_pid = S._pid_int()
    except Exception:
        cur_pid = 0
    field_ok = str(_CD_FIELD.get("pid")) == str(cur_pid)
    usage = _load_cd_usage()

    for name, mx in CD_MAX.items():
        val = None
        ent = None
        mp = (_CD_FIELD.get("map") or {}) if field_ok else {}
        ent = mp.get(name)
        if rd is not None and ent and ent.get("addr"):
            try:
                a = int(str(ent["addr"]), 16) if isinstance(ent["addr"], str) else int(ent["addr"])
                r = rd.read_f32([a])[0]
                # 哨兵 100 = 就绪；否则 r 就是剩余秒。
                # **毒值守卫（2026-11-04）**：nrtread 对未映射地址返回 -12345.0，
                # 旧 cd_field.json 里 skill1/2/3 三个地址已全部落空，会把这个
                # 毒值直接画到面板上。负值/非数一律视为「读不到」，退回估值。
                if r is None or r != r or r < -0.01:
                    val = None
                elif r >= 50.0:
                    val = 0.0
                else:
                    val = float(r)
            except Exception:
                val = None
        if val is None:
            # 估值：优先用 nrtnet 落盘的「下发时刻」，其次用本进程内 _CD_LAST
            last = usage.get(name) or _CD_LAST.get(name)
            val = max(0.0, mx - (now - last)) if last else 0.0
            src = "est"
        else:
            src = "mem"
        out[name] = {"remain": round(val, 2), "max": mx, "src": src}
    return out


def mark_used(name):
    _CD_LAST[name] = time.time()


# ---------------------------------------------------------------- HTTP
PAGE = """<!doctype html>
<html lang="zh"><head><meta charset="utf-8">
<title>火影 AI 监控面板</title>
<style>
*{box-sizing:border-box}
body{margin:0;background:#0d1117;color:#e6edf3;
     font-family:"Cascadia Mono","Consolas","Microsoft YaHei",monospace;
     font-size:14px}
.hdr{padding:8px 16px;background:#161b22;border-bottom:1px solid #30363d;
     display:flex;justify-content:space-between;align-items:center}
.hdr b{font-size:16px;letter-spacing:1px}
.wrap{display:grid;grid-template-columns:1fr 260px 1fr;gap:12px;padding:12px}
.col{background:#161b22;border:1px solid #30363d;border-radius:8px;padding:12px}
.col.self{border-left:4px solid #2ea0ff}
.col.opp{border-left:4px solid #ff6b3d}
.name{font-size:16px;font-weight:700;margin-bottom:8px}
.name.self{color:#4fb8ff}
.name.opp{color:#ff8a5c}
.row{display:flex;justify-content:space-between;padding:3px 0;
     border-bottom:1px dashed #21262d}
.row:last-child{border:0}
.k{color:#8b949e}
.v{font-variant-numeric:tabular-nums;font-weight:600}
.bar{height:16px;background:#21262d;border-radius:8px;overflow:hidden;
     margin:6px 0 8px}
.bar>i{display:block;height:100%;transition:width .1s linear}
.self .bar>i{background:linear-gradient(90deg,#1f6feb,#58a6ff)}
.opp .bar>i{background:linear-gradient(90deg,#da3633,#ff7b52)}
.pips{display:flex;gap:6px;margin:4px 0 8px}
.pip{width:22px;height:22px;border-radius:50%;background:#21262d;
     border:1px solid #30363d;display:flex;align-items:center;
     justify-content:center;font-size:11px;color:#484f58}
.pip.on{background:radial-gradient(circle at 35% 30%,#ffcf6b,#e8912a);
        border-color:#ffcf6b;color:#3d2600;font-weight:700}
.pip.self.on{background:radial-gradient(circle at 35% 30%,#8ecbff,#2b7fd4);
             border-color:#8ecbff;color:#001a33}
.mid{display:flex;flex-direction:column;gap:10px;align-items:center}
.mid .card{width:100%;background:#161b22;border:1px solid #30363d;
           border-radius:8px;padding:10px;text-align:center}
.big{font-size:34px;font-weight:800;color:#58a6ff;
     font-variant-numeric:tabular-nums;line-height:1.1}
.big small{font-size:12px;color:#8b949e;font-weight:400}
.tag{display:inline-block;padding:1px 7px;border-radius:10px;font-size:11px;
     border:1px solid #30363d;color:#8b949e}
.tag.ok{background:#12351f;border-color:#2ea043;color:#3fb950}
.tag.no{background:#3a1c1c;border-color:#8b2c2c;color:#f85149}
.cdrow{display:grid;grid-template-columns:78px 1fr 52px;gap:6px;
       align-items:center;padding:2px 0;font-size:12px}
.cdbar{height:9px;background:#21262d;border-radius:5px;overflow:hidden}
.cdbar>i{display:block;height:100%;background:#8b949e}
.cdbar.ready>i{background:#2ea043}
.rng{font-size:11px;color:#8b949e}
.hit{outline:1px solid #f0883e}
.hero{font-size:12px;color:#8b949e;text-align:center;padding-top:4px}
.dot{display:inline-block;width:8px;height:8px;border-radius:50%;
     margin-right:5px;background:#484f58}
.dot.live{background:#2ea043;box-shadow:0 0 6px #2ea043}
</style></head>
<body>
<div class="hdr">
  <b>火影 AI · 实时监控</b>
  <span><span id="live" class="dot"></span><span id="ts">--:--:--</span>
        &nbsp;·&nbsp;pid <span id="pid">-</span>
        &nbsp;·&nbsp;<span id="t">0.0</span>s</span>
</div>
<div id="errline" style="padding:4px 14px;color:#f85149;font-size:12px"></div>

<div class="wrap">
  <!-- 我方 -->
  <div class="col self">
    <div class="name self">我方 · 宇智波佐助[侠隐江湖]</div>
    <div class="row"><span class="k">血量</span>
      <span class="v" id="hp_s">-</span></div>
    <div class="bar"><i id="hpb_s" style="width:0%"></i></div>
    <div class="row"><span class="k">原始血量</span>
      <span class="v" id="hpraw_s">-</span></div>
    <div class="row"><span class="k">奥义点（查克拉）</span>
      <span class="v" id="orb_s">-</span></div>
    <div class="pips" id="pips_s"></div>
    <div class="row"><span class="k">坐标 X</span>
      <span class="v" id="sx">-</span></div>
    <div class="row"><span class="k">坐标 Y（高度）</span>
      <span class="v" id="sy">-</span></div>
    <div class="row"><span class="k">坐标 Z（纵深）</span>
      <span class="v" id="sz">-</span></div>
    <div class="row"><span class="k">受击框半径</span>
      <span class="v" id="hb_s">-</span></div>
    <div class="cds" id="cd_s"></div>
  </div>

  <!-- 中间 -->
  <div class="mid">
    <div class="card">
      <div class="big"><span id="dist">-</span><small> 身位</small></div>
      <div class="rng">地面距离（不含高度）</div>
      <div style="margin-top:6px"><span id="reach" class="tag">-</span></div>
    </div>
    <div class="card">
      <div class="row"><span class="k">横向 Δu</span><span class="v" id="dx">-</span></div>
      <div class="row"><span class="k">纵深 Δv</span><span class="v" id="dz">-</span></div>
      <div class="row"><span class="k">高度差 Δh</span><span class="v" id="dy">-</span></div>
      <div class="row"><span class="k">贴合（≤受击框）</span>
        <span class="v" id="touch">-</span></div>
    </div>
    <div class="card" style="font-size:11px;text-align:left">
      <div style="color:#8b949e;margin-bottom:4px">技能范围（身位）</div>
      <div id="rnglist"></div>
    </div>
  </div>

  <!-- 对手 -->
  <div class="col opp">
    <div class="name opp">对手 · 训练教官</div>
    <div class="row"><span class="k">血量</span>
      <span class="v" id="hp_o">-</span></div>
    <div class="bar"><i id="hpb_o" style="width:0%"></i></div>
    <div class="row"><span class="k">原始血量</span>
      <span class="v" id="hpraw_o">-</span></div>
    <div class="row"><span class="k">奥义点（查克拉）</span>
      <span class="v" id="orb_o">-</span></div>
    <div class="pips" id="pips_o"></div>
    <div class="row"><span class="k">坐标 X</span>
      <span class="v" id="ox">-</span></div>
    <div class="row"><span class="k">坐标 Y（高度）</span>
      <span class="v" id="oy">-</span></div>
    <div class="row"><span class="k">坐标 Z（纵深）</span>
      <span class="v" id="oz">-</span></div>
    <div class="row"><span class="k">受击框半径</span>
      <span class="v" id="hb_o">-</span></div>
    <div class="cds" style="opacity:.45">
      <div class="cdrow"><span>（未知）</span>
        <div class="cdbar"><i style="width:100%"></i></div>
        <span>—</span></div>
    </div>
  </div>
</div>
<div class="hero">受击框为估算值（R=<span id="hbr">-</span>），待实测替换 · 技能范围来自训练场实测</div>

<script>
const $=id=>document.getElementById(id);
function pips(el,n,self){
  el.innerHTML='';
  for(let i=1;i<=4;i++){
    const d=document.createElement('div');
    d.className='pip'+(self?' self':'')+(i<=n?' on':'');
    d.textContent=i<=n?i:'';
    el.appendChild(d);
  }
}
function fmt(v,d=3){return v==null?'—':Number(v).toFixed(d);}
function cdRender(box,cd){
  if(!box.dataset.built){
    box.innerHTML='';
    for(const k in cd){
      const r=document.createElement('div');
      r.className='cdrow';r.dataset.k=k;
      r.innerHTML=`<span>${k}</span>
        <div class="cdbar"><i style="width:100%"></i></div>
        <span class="n">0.0</span>`;
      box.appendChild(r);
    }
    box.dataset.built='1';
  }
  for(const k in cd){
    const r=box.querySelector(`[data-k="${k}"]`);
    if(!r)continue;
    const c=cd[k], bar=r.querySelector('.cdbar'), i=r.querySelector('i');
    const left=Math.max(0,c.remain);
    const pct=c.max>0?Math.min(100,left/c.max*100):0;
    i.style.width=pct+'%';
    bar.classList.toggle('ready',left<=0.01);
    r.querySelector('.n').textContent=left<=0.01?'就绪':left.toFixed(1);
  }
}
async function tick(){
  try{
    const r=await fetch('/api/state',{cache:'no-store'});
    const s=await r.json();
    $('live').classList.add('live');
    $('ts').textContent=s.ts||'';$('pid').textContent=s.pid||'-';
    $('t').textContent=(s.t||0).toFixed(1);

    $('hp_s').textContent=s.hp_self==null?'—':(s.hp_self*100).toFixed(1)+'%';
    $('hp_o').textContent=s.hp_opp==null?'—':(s.hp_opp*100).toFixed(1)+'%';
    $('hpb_s').style.width=((s.hp_self||0)*100)+'%';
    $('hpb_o').style.width=((s.hp_opp||0)*100)+'%';
    $('hpraw_s').textContent=s.hp_self_raw??'—';
    $('hpraw_o').textContent=s.hp_opp_raw??'—';

    const os=s.orbs_self, oo=s.orbs_opp;
    $('orb_s').textContent=os==null?'—':os+' / 4';
    $('orb_o').textContent=oo==null?'—':oo+' / 4';
    pips($('pips_s'),os==null?0:os,true);
    pips($('pips_o'),oo==null?0:oo,false);

    const sp=s.self||[null,null,null], op=s.opp||[null,null,null];
    $('sx').textContent=fmt(sp[0]);$('sy').textContent=fmt(sp[1]);
    $('sz').textContent=fmt(sp[2]);
    $('ox').textContent=fmt(op[0]);$('oy').textContent=fmt(op[1]);
    $('oz').textContent=fmt(op[2]);
    $('hb_s').textContent=fmt(s.hitbox_r,2)+' 身位';
    $('hb_o').textContent=fmt(s.hitbox_r,2)+' 身位';
    $('hbr').textContent=fmt(s.hitbox_r,2);

    $('dist').textContent=s.dist==null?'—':s.dist.toFixed(2);
    $('dx').textContent=fmt(s.dist_x,2);$('dz').textContent=fmt(s.dist_v,2);
    $('dy').textContent=fmt(s.gap_h,2);
    // 坐标失效时不能装作有数：距离/贴合/射程一律显示「未定位」，
    // 并把原因（哪一侧失效）打到页头红条上。
    const noPos=(s.dist==null);
    if(noPos){
      $('touch').innerHTML='<span class="tag no">未定位</span>';
      $('reach').innerHTML='<span class="tag no">未定位</span>';
    }else{
      const touch=(s.dist<=s.hitbox_r*2);
      $('touch').innerHTML=touch?'<span class="tag ok">贴合</span>'
                                :'<span class="tag no">分离</span>';
      const reach=(s.dist<=3.85);
      $('reach').innerHTML= reach?'<span class="tag ok">在射程内</span>'
                                 :'<span class="tag no">超出射程</span>';
    }
    const el0=document.getElementById('errline');
    if(el0) el0.textContent = s.pos_ok ? ''
      : ('坐标未定位：' + (s.err_pos || '（未知原因）')
         + (s.self_ok===false?' · 我方':'') + (s.opp_ok===false?' · 敌方':''));

    // 技能范围列表
    const rl=$('rnglist');
    if(!rl.dataset.built){
      rl.innerHTML='';
      for(const k in s.range){
        const d=document.createElement('div');
        d.className='row';d.dataset.k=k;
        d.innerHTML=`<span class="k">${k}</span><span class="v"></span>`;
        rl.appendChild(d);
      }
      rl.dataset.built='1';
    }
    for(const k in s.range){
      const row=rl.querySelector(`[data-k="${k}"]`);
      if(!row)continue;
      const R=s.range[k];
      if(R==null){                       // 未标定的槽位（JSON 里是 null，不是 NaN）
        row.querySelector('.v').textContent='未标定';
        row.querySelector('.v').style.color='#8b949e';
        row.classList.remove('hit');
        continue;
      }
      const ok=s.dist!=null && s.dist<=R;
      const st=(s.range_stat||{})[k];
      let rate=null;
      if(st&&st.curve&&s.dist!=null){
        // 找最近的距离档，拿那档的实测命中率
        let best=null,bd=1e9;
        for(const c of st.curve){
          const dd=Math.abs(c.d-s.dist);
          if(dd<bd){bd=dd;best=c;}
        }
        if(best&&bd<=0.35) rate=best.rate;
      }
      row.querySelector('.v').textContent=R.toFixed(2)+' 身位'
        +(rate==null?'':` · ${Math.round(rate*100)}%`);
      row.classList.toggle('hit',ok);
      row.querySelector('.v').style.color= ok?'#3fb950':'#8b949e';
      if(rate!=null){
        // 命中率着色：高命中偏绿、低命中偏灰，一眼看出这个距离靠不靠谱
        const g=Math.round(60+130*rate);
        row.querySelector('.v').style.color= ok
          ? `rgb(${Math.round(220-160*rate)},${g},80)` : '#8b949e';
      }
    }
    cdRender($('cd_s'),s.cd||{});
  }catch(e){
    // 不能静默吞：JSON 解析失败 / 网络断了都要让人看见，否则整页空白却查不出原因
    $('live').classList.remove('live');
    $('ts').textContent='ERR';
    const el=document.getElementById('errline');
    if(el) el.textContent='面板取数失败：'+(e&&e.message?e.message:e);
  }
}
setInterval(tick,80);tick();
</script>
</body></html>
"""


class H(BaseHTTPRequestHandler):
    @staticmethod
    def _safe(o):
        """把 NaN / ±Inf 换成 null。

        json.dumps 默认 allow_nan=True，会把裸 `NaN` 写进响应；`NaN` 不是合法
        JSON，浏览器 `JSON.parse` 直接抛异常 -> tick() 的 catch 静默吞掉 ->
        整页一个字段都渲染不出来（用户看到「面板上什么数据都没有」）。
        """
        if isinstance(o, float):
            return o if math.isfinite(o) else None
        if isinstance(o, dict):
            return {k: H._safe(v) for k, v in o.items()}
        if isinstance(o, (list, tuple)):
            return [H._safe(v) for v in o]
        return o

    def do_GET(self):
        _LAST_HIT[0] = time.time()
        if self.path.startswith("/api/yield"):
            secs = 180.0
            m = re.search(r"secs=([0-9.]+)", self.path)
            if m:
                secs = float(m.group(1))
            _YIELD_UNTIL[0] = time.time() + secs
            nrtread.reset_reader()
            body = json.dumps({"yield_secs": secs}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if self.path.startswith("/api/resume"):
            _YIELD_UNTIL[0] = 0.0
            body = b'{"ok":1}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if self.path.startswith("/api/state"):
            with LOCK:
                body = json.dumps(H._safe(STATE), ensure_ascii=False,
                                  allow_nan=False).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        body = PAGE.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


def console(hz=4.0):
    period = 1.0 / hz
    while True:
        with LOCK:
            s = dict(STATE)
        sp = s.get("self") or [None] * 3
        op_ = s.get("opp") or [None] * 3
        cd = s.get("cd") or {}
        line = ("t=%5.1f | 我 %.3f o%s (%.2f,%.2f) | 敌 %.3f (%.2f,%.2f) | d=%s | "
                % (s.get("t", 0),
                   s.get("hp_self") or 0, s.get("orbs_self"), sp[0] or 0, sp[2] or 0,
                   s.get("hp_opp") or 0, op_[0] or 0, op_[2] or 0,
                   ("%.2f" % s["dist"]) if s.get("dist") is not None else "-"))
        line += " ".join("%s:%.1f" % (k[:4], v["remain"]) for k, v in cd.items())
        print(line)
        time.sleep(period)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8770)
    ap.add_argument("--hz", type=float, default=20.0)
    ap.add_argument("--console", action="store_true")
    args = ap.parse_args()

    threading.Thread(target=collector, args=(args.hz,), daemon=True).start()
    time.sleep(0.8)

    if args.console:
        console()
        return

    srv = ThreadingHTTPServer(("127.0.0.1", args.port), H)
    print("[dashboard] http://127.0.0.1:%d  （Ctrl+C 退出）" % args.port)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
