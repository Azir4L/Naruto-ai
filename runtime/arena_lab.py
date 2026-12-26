# -*- coding: utf-8 -*-
"""arena_lab.py —— 离线决斗场实验台（不连游戏）

把一盘真人录像做成「逐帧动作序列」，喂给官方 tflite 策略，
在同一帧上对比「AI 会按什么」vs「真人按了什么」。

用法:
    py -u runtime/arena_lab.py --file <replay>            # 单场对比报告
    py -u runtime/arena_lab.py --file <replay> --round 0  # 只看某回合

输出: 每回合 AI-真人 一致率 + 逐帧前 30 帧对照表
"""
import os, sys, json, argparse, collections, bisect
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import replay_dec as RD
import rec_vkey as RV

MODEL = os.path.join(ROOT, ".cap", "nn", "pvp_all_casual_kw_40.tflite")
GS = os.path.join(ROOT, ".cap", "nn_dec", "game_settings_allninja_70.json")
CONT = os.path.join(ROOT, ".cap", "nn", "cont_mask.npy")

# 21 个战斗动作槽位（tflite 输出 mask_action_fight 的语义，按官方 InputAction 顺序推）
FIGHT_SLOTS = ["none", "attack", "skill1", "skill2", "skill3", "sub", "summon", "scroll",
               "jump", "dash", "guard", "u", "i", "o", "k", "l",
               "c1a", "c1c2", "c2a", "c3c2", "c3a"]
LR_SLOTS = ["left", "none", "right"]
UD_SLOTS = ["up", "none", "down"]

# 真人按键码 → fight 槽位
CODE2SLOT = {11: 1, 101: 2, 100: 3, 102: 4, 104: 7, 103: 6, 38: 5,
             17: 16, 18: 17, 19: 18, 20: 19, 21: 20, 22: 16, 23: 16, 24: 18, 25: 19, 26: 20}
CODE2LR = {2: 0, 9: 0, 3: 2, 10: 2}          # A=left D=right
CODE2UD = {7: 0, 8: 0}                       # W up


def load_model():
    from ai_edge_litert.interpreter import Interpreter
    it = Interpreter(model_path=MODEL, num_threads=2)
    it.allocate_tensors()
    return it


def fighter_fields():
    gs = json.load(open(GS, encoding="utf-8"))
    fs = gs["FighterState"]
    scal = [k for k, v in fs.items() if isinstance(v, dict) and "min" in v]
    return gs, fs, scal


def build_state_vec(gs, fs, scal, ci, self_kv, oppo_kv):
    v = np.zeros(1008, dtype=np.float32)
    vals = []
    for st in (self_kv, oppo_kv):
        for k in scal:
            lo, hi = fs[k].get("min"), fs[k].get("max")
            x = float(st.get(k, 0))
            vals.append(0.0 if hi == lo else max(0.0, min(1.0, (x - lo) / (hi - lo))))
    n = min(len(vals), len(ci))
    v[ci[:n]] = np.array(vals[:n], dtype=np.float32)
    return v


def infer(it, svec, ep_frac):
    feed = {}
    for d in it.get_input_details():
        nm = d["name"]; sh = tuple(int(x) for x in d["shape"])
        if nm == "state_normalized": a = svec.reshape(sh)
        elif nm == "scene_normalized": a = np.array([[ep_frac, 0.0, 0.0]], np.float32).reshape(sh)
        elif nm.startswith("action_mask"): a = np.ones(sh, np.int32)
        elif nm == "char_ids": a = np.array([[55, 66]], np.int32).reshape(sh)
        else: a = np.zeros(sh, np.float32 if d["dtype"] == np.float32 else np.int32)
        it.set_tensor(d["index"], a)
    it.invoke()
    return {d["name"]: it.get_tensor(d["index"]).reshape(-1).copy()
            for d in it.get_output_details()}


def human_actions(press_events, rnd, nf):
    """把按键事件摊成逐帧 (fight, lr, ud) 人类动作"""
    F = np.zeros(nf, np.int16); L = np.ones(nf, np.int16); U = np.ones(nf, np.int16)
    for (r, fr, sec, code, key, state) in press_events:
        if r != rnd or fr >= nf or state != 0: continue
        if code in CODE2SLOT: F[fr] = CODE2SLOT[code]
        if code in CODE2LR: L[fr] = CODE2LR[code]
        if code in CODE2UD: U[fr] = CODE2UD[code]
    return F, L, U


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", required=True)
    ap.add_argument("--round", type=int, default=-1)
    a = ap.parse_args()
    gs, fs, scal = fighter_fields()
    ci = np.where(np.load(CONT))[0]
    it = load_model()

    raw = open(a.file, "rb").read()
    top = {f[0]: f for f in RD.walk(raw)}
    RFS = [f[2] for f in RD.walk(top[3][2]) if f[0] == 1]
    PE = RV.press_events(a.file)
    print("文件:", os.path.basename(a.file), " 回合:", len(RFS), " 按键:", len(PE))

    for ri, rf in enumerate(RFS):
        if a.round >= 0 and ri != a.round: continue
        d = {f[0]: f for f in RD.walk(rf)}
        nf = int(d[2][2])
        hF, hL, hU = human_actions(PE, ri, nf)
        n_human = int((hF > 0).sum())
        mF = mL = mU = 0; tot = 0
        rows = []
        for f in range(0, nf):
            # 状态：血量/CD 用「按回合线性衰减」placeholder（真值需 nrtread，见文档）
            frac = f / max(1, nf)
            self_kv = dict(pos_x=0.0, pos_y=0.0, pos_z=-1.0, distance_x=3.0, distance_z=0.0,
                           hp=int(3105961 * (1 - 0.35 * frac)), mp=3,
                           skill_n_cd=0.0, psy_skill_cd=0.0, item_skill_cd=0.0,
                           special_time_remain=0.0, stun_frame=0, hit_combo_num=0,
                           protection_level=0)
            oppo_kv = dict(self_kv); oppo_kv["hp"] = int(3105961 * (1 - 0.5 * frac))
            sv = build_state_vec(gs, fs, scal, ci, self_kv, oppo_kv)
            out = infer(it, sv, frac)
            aiF = int(np.argmax(out["mask_action_fight"]))
            aiL = int(np.argmax(out["mask_action_lr"])) - 1 + 0  # 0..2 -> -1..1 不重要
            aiU = int(np.argmax(out["mask_action_ud"]))
            if hF[f] > 0:
                tot += 1
                if aiF == hF[f]: mF += 1
                if aiL == hL[f]: mL += 1
                if aiU == hU[f]: mU += 1
                if len(rows) < 12:
                    rows.append((f, FIGHT_SLOTS[hF[f]], FIGHT_SLOTS[aiF],
                                 LR_SLOTS[hL[f]], LR_SLOTS[aiL]))
        print("\n回合 %d: %d 帧, 真人出招 %d 次" % (ri, nf, n_human))
        if tot:
            print("  一致率  fight %.1f%%  lr %.1f%%  ud %.1f%%  (n=%d)" %
                  (100.0 * mF / tot, 100.0 * mL / tot, 100.0 * mU / tot, tot))
            print("  %-6s %-10s %-10s %-6s %-6s" % ("frame", "真人", "AI", "真人lr", "AIlr"))
            for r in rows: print("  %-6d %-10s %-10s %-6s %-6s" % r)


if __name__ == "__main__":
    main()
