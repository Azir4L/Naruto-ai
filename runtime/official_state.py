# -*- coding: utf-8 -*-
"""official_state.py —— 官方 StateBuilderCasual::Build 的 state_normalized[1008] 构造器（v2，2026-12-17 反汇编校准）。

输出形状 (1,1008) float32，可直接喂 models/nn/pata_ai_ying_model.tflite 的 state_normalized 输入。

布局（Build 0x76034；输出拼装在 0x77378 起，逐帧累积后扁平化）：
  504 self = 3 个历史帧 × 168（每帧由 helper 序列拼出，累积到 x19+0x68 等成员再 append）
  504 opp  = 3 个历史帧 × 168（同一个 Build 里对 opp 对称调用 helper0..0x7cc3c）
  每帧 168 维的来源与反汇编确认顺序：
    0..9    helper0 0x77c10 → 10 floats 空间量（精确公式未全量还原；目前用 pos 近似，其余填 0）
    10..61  helper1 0x7897c → 52 floats：18 标量/bool（含末尾 raw 4 floats）+ onehot7(+0x118: hp/orb 槽)
            + onehot4(+0x154) + onehot5(+0x158) + onehot5(+0x15c) + onehot5(+0x160)
            + onehot4(clamp(+0x16c,<=2)+1) + 4 floats [u32(+0x140)/100,0,0,0]
    62..102 ProcessSkill 0x796e8 → 6 标量比例 + onehot30(当前技能槽) + onehot5
    103..   multi-hot 技能掩码（长度 cfg+0x270-cfg+0x268）、0x7ac48、0x7b420(hit/be_hit boxes)、
            0x7a100(buff/element 槽,每槽 19 floats)、0x7c5ac、0x7c970、0x7cc3c 等段的最终顺序
            尚与 STATE §86 的旧维度方程有出入（见下），当前实现把 62 之后按旧表截断到 168。

诚实标注：只有 helper1 的 52 维顺序与 Build 的 self/opp 两段 504 结构来自 2026-12-17 逐条指令核对；
其余字段（墙距/朝向归一化、冷却/技能内部偏移、buff 槽、hitbox、技能掩码顺序）是近似或占位。
所以本模块现在**不是逐位对拍的官方输入**，只能用于离线冒烟/特征分布观察，不能把它的输出当作官方 AI 标签。
要升级为对拍版本：进入修炼宝典·模拟挑战（STATE §86 记录了坐标），在官方 AI 活跃时抓 state_normalized 原 buffer 或输出，
或给采集补 FighterState 原始字段。
"""
from __future__ import annotations
import numpy as np

FRAME = 168
SELF_BLOCK = 504
STATE_DIM = 1008

# 已从 helper 反汇编确认语义的块 / 仍是近似的块
FIELD_STATUS = {
    0: "helper0 空间 10 维：live pos 近似；墙距(distance_from_left/right/top/bottom)未映射，填 0",
    10: "helper1 血量/状态/冷却：用 live hpr/cds 近似，内部偏移 self+0x110..0x164 未逐一实测",
    28: "onehot7 mp：live orb[0] 近似",
    68: "onehot30 current Action：live aid 近似映射 AID2SLOT",
    103: "skill mask D：固定 1",
    104: "buff 20 槽：live 无 buff 列表，填 0",
    144: "hit_boxes/be_hit_boxes：live 无框数据，填 0",
}

def _clamp(x, lo, hi):
    return lo if x < lo else hi if x > hi else x

def _norm(x, lo, hi):
    try: x = float(x)
    except Exception: return 0.0
    if hi == lo: return 0.0
    return float(max(0.0, min(1.0, (x - lo) / (hi - lo))))

def _signed_norm(x, lo, hi):
    try: x = float(x)
    except Exception: return 0.0
    return float(_clamp((x - lo) / (hi - lo), 0.0, 1.0))

def _onehot(n, idx):
    v = np.zeros(n, np.float32)
    try: i = int(idx)
    except Exception: i = -1
    if 0 <= i < n: v[i] = 1.0
    return v

# live row aid -> 官方 InputAction 槽（FIGHT_SLOTS 近似，未对拍）
AID2SLOT = {0:0, 4:1, 37:2, 38:2, 45:3, 46:5, 41:6, 40:7, 47:8}

def _helper0(row, mirror=False):
    """0x77c10 → 10 floats 写入 sret+0..0x24。x0=self, x1=opp, w2=1(self 视角) / 0(opp 视角)。
    读 self+0xe0 帧对象 +0x18 位置，opp 同；w2=1 时 s13=|opp.x| 带符号规则，s14=|self.x|。
    归一化对 (cfg+0x30..0x44) 三对 minmax 做 (clamp(x,min,max)-min)/(max-min)。
    """
    try:
        p = row.get("pos") or [[0,0,0],[0,0,0]]
        s = [float(a) for a in p[0][:3]]; o = [float(a) for a in p[1][:3]]
    except Exception:
        s = [0.0,0.0,0.0]; o = [0.0,0.0,0.0]
    if mirror:
        s, o = o, s
    dx = o[0] - s[0]; dz = o[2] - s[2]
    # 配置三对：pos_x[-10,10], pos_y[-2,10], pos_z[-3,0]；distance_x/distance_z 由 dx,dz 近似
    return np.array([
        _norm(s[0], -10, 10), _norm(s[1], -2, 10), _norm(s[2], -3, 0),
        _norm(dx, -20, 20), _norm(dz, -3, 3),
        0.0, 0.0, 0.0, 0.0, 0.0,
    ], np.float32)

def _helper1(row):
    """0x7897c → 52 floats：前 18 为固定块（14 归一化/布尔 + 4 raw），后接 onehot(7,4,5,5,5,4)+hit_combo。
    首个标量来自 self+0x110/cfg+0x5c，后五个 bool 来自 +0x12d/+0x12e/+0x12c/+0x12f/+0x164。
    用 live 字段近似：hpr[0]→ hp；cds 比例 → 冷却；orb → mp。"""
    v = np.zeros(52, np.float32)
    hpr = row.get("hpr") or [0.0, 0.0]
    try: hp = float(hpr[0])
    except Exception: hp = 0.0
    if hp > 1.0: hp = hp / 100.0
    v[0] = _clamp(hp, 0.0, 1.0)
    # 五个 bool 状态：用 live dead/cm 近似（未对拍）
    dead = row.get("dead") or [0, 0]
    cm = row.get("cm") or [1, 1]
    try:
        d0 = int(dead[0]) & 0xFF
        c0 = int(cm[0])
    except Exception:
        d0, c0 = 0, 1
    v[1] = 1.0 if d0 else 0.0
    v[2] = 1.0 if c0 else 0.0
    v[3] = 1.0 if hp > 0 else 0.0
    v[4] = 0.0
    v[5] = 0.0
    # 冷却比例（live cds: [cur,max,ready]；反汇编是 clamp(remain/max)）
    cds = row.get("cds") or {}
    def _cd(name):
        z = cds.get(name) or [0, 1, 1]
        try:
            left = float(z[0]); total = float(z[1]) or 1.0
            return float(_clamp(left / total, 0.0, 1.0))
        except Exception: return 0.0
    v[6] = _cd("skill1"); v[7] = _cd("skill2"); v[8] = _cd("sub")
    v[9] = _norm(row.get("x_raw", 0.0), -15, 15)
    v[10] = _cd("scroll"); v[11] = _cd("summon"); v[12] = _cd("attack"); v[13] = 0.0
    v[14:18] = 0.0  # raw 4 floats self+0x144..0x150（live 无对应）
    orb = row.get("orb") or [0, 0]
    try: mp = int(orb[0])
    except Exception: mp = 0
    v[18:25] = _onehot(7, mp)     # onehot7
    v[25:29] = _onehot(4, 0)      # onehot4 self+0x154
    v[29:34] = _onehot(5, 0)      # onehot5 self+0x158
    v[34:39] = _onehot(5, 0)      # onehot5 self+0x15c
    v[39:44] = _onehot(5, 0)      # onehot5 self+0x160
    v[44:48] = _onehot(4, 1)      # onehot4 [clamp(+0x16c,<=2)+1]
    v[48] = 0.0                   # hit_combo/100（live 未采）
    return v

def _helper2(row):
    """ProcessSkill 0x796e8 → 6 个浮点比例（self+0x48/(0x48+0x50) 等）+ onehot30 + onehot5。"""
    v = np.zeros(41, np.float32)
    # 6 个比例里前两个来自 (w9+w10) 的占比；live 无对应，置 0.5/0.5 近似
    v[0] = 0.0; v[1] = 0.0; v[2] = 0.0; v[3] = 0.0; v[4] = 0.0; v[5] = 0.0
    aid = row.get("aid") or [0, 0]
    try: a0 = int(aid[0])
    except Exception: a0 = 0
    v[6:36] = _onehot(30, AID2SLOT.get(a0, 0))
    v[36:41] = _onehot(5, 0)
    return v

def build_frame(self_row, opp_row=None):
    v = np.zeros(FRAME, np.float32)
    v[0:10] = _helper0(self_row, mirror=False)
    v[10:62] = _helper1(self_row)       # 52 维 → 10..61
    v[62:67] = 0.0                       # 只取 ProcessSkill 前 6? 见下
    v[62:103] = _helper2(self_row)[:41]  # 41 维 → 62..102
    v[103] = 1.0                         # skill mask D
    # 104..143 buff (20×2) 留 0；144..167 hit_boxes (6×4) 留 0
    return v

def _mirror(r):
    m = dict(r)
    def swap(k):
        z = r.get(k)
        if isinstance(z, (list, tuple)) and len(z) >= 2:
            m[k] = [z[1], z[0]] + list(z[2:])
    swap("pos"); swap("hpr"); swap("orb"); swap("aid"); swap("dead"); swap("cm")
    return m

def build_state(rows, pad=True, mirror_opp=True):
    """rows: 最近若干拍（时间顺序）。返回 (1,1008) float32。"""
    rows = list(rows)
    if not rows: return np.zeros((1, STATE_DIM), np.float32)
    take = rows[-3:]
    if pad and len(take) < 3:
        take = [take[0]] * (3 - len(take)) + take
    fs = [build_frame(r) for r in take]
    os_ = [build_frame(_mirror(r) if mirror_opp else r) for r in take]
    out = np.concatenate(fs + os_).astype(np.float32)
    return out.reshape(1, STATE_DIM)

def main():
    import glob, os, json
    fs = sorted(glob.glob(".cap/live/live-*.jsonl"), key=os.path.getmtime)
    if not fs: print("no live files"); return
    f = fs[-1]; rows = []
    for line in open(f, encoding="utf-8"):
        if line.startswith("{"):
            o = json.loads(line)
            if "aid" in o: rows.append(o)
    print("file", f, "rows", len(rows))
    for i in (0, len(rows)//2, len(rows)-1):
        st = build_state(rows[:i+1])
        print(i, "shape", st.shape, "min/max", float(st.min()), float(st.max()), "nz", int((st != 0).sum()))
    try:
        from ai_edge_litert.interpreter import Interpreter
        it = Interpreter(model_path="models/nn/pata_ai_ying_model.tflite", num_threads=2); it.allocate_tensors()
        st = build_state(rows)
        for d in it.get_input_details():
            nm = d["name"]; sh = tuple(int(x) for x in d["shape"]); dt = d["dtype"]
            if nm == "state_normalized": a = st.reshape(sh)
            elif nm.startswith("action_mask"): a = np.ones(sh, dt)
            elif nm == "char_ids": a = np.array([[55,66]], dtype=dt).reshape(sh)
            else: a = np.zeros(sh, dt)
            it.set_tensor(d["index"], a)
        it.invoke()
        for d in it.get_output_details():
            a = it.get_tensor(d["index"]).reshape(-1)
            print("OUT", d["name"], "argmax", int(np.argmax(a)), "top3", np.argsort(-a)[:3].tolist(), "vals", np.round(a[:5],3).tolist())
    except Exception as e:
        print("infer error", type(e).__name__, e)

if __name__ == "__main__":
    main()
