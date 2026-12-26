# -*- coding: utf-8 -*-
"""cd_mem.py — 从内存读双方技能 CD（无 OCR、无像素）。

原理（全部 2026-12-10 实测）：
  · 每个 actor 挂 KHActorClock：actor+0x240 → clk，clk+0x18 必须回指 actor（自证），
    clk+0x44 = m_frameIndex（int32，30 fps 持续递增，跨局不回绕）。
  · 技能触发时刻：motion.clip 由 idle/别的 clip 切到 attack_<n>01 的那一帧。
    实测签名（tap 注入）：301=一技 201=二技 401=三技 101=普攻 601=通灵 501=秘卷。
  · 冷却总时长取 models/ninja_<resID>.json 的 actions[slot].cd。
    （用户 m05325 口径：技能固定 / 通灵除蛤蟆文太 15 s 外均 20 s / 秘卷看等级，本号近满级）
  · remain = total − (clock_now − clock_used)/30。

产物 models/live_cd.json：slots(我方) + slots_opp(对手) + clip/frame 便于核对。
"""
import argparse, json, os, sys, time

R = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(R)
sys.path.insert(0, R)
import mem_dd as MD
import addr_live as A
import actor_live as AL
import nrtread as NR

MODELS = os.path.join(ROOT, "models")
OUT = os.path.join(MODELS, "live_cd.json")
FPS = 30.0
ACTOR_CLOCK = 0x240
CLOCK_FRAME_IDX = 0x44
CLOCK_OWNER = 0x18

CLIP_SLOT = {
    "attack_101": "attack",
    "attack_301": "skill1",
    "attack_201": "skill2",
    "attack_401": "skill3",
    "attack_601": "summon",
    "attack_501": "scroll",
}
# 连招/收招帧：同槽用，但不当作「新的一次按下」
CHAIN = {
    "attack_131": "skill1", "attack_132": "skill1",
    "attack_133": "skill1", "attack_134": "skill1",
}
SLOTS = ("skill1", "skill2", "skill3", "sub", "summon", "scroll", "attack")


def _jload(p):
    try:
        with open(p, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


# ninja_*.json 里的 slot 名与本文件的 7 槽口径不同（substitute vs sub），
# 这里做一次归一。别指望两套命名一致 —— 实测 ninja_90464.json 写的是 substitute。
SLOT_ALIAS = {
    "substitute": "sub", "sub1": "sub", "sub2": "sub",
    "attack": "attack", "skill1": "skill1", "skill2": "skill2",
    "skill3": "skill3", "summon": "summon", "scroll": "scroll",
}

# 没有该忍者档案时的兜底（对手 90106_p 就没有 ninja_90106.json）。
# 口径来自用户 m05325 + panel_stats.CD_DEFAULT：
#   技能固定、通灵除蛤蟆文太 15 s 外均 20 s、秘卷看等级（本号近满级 15 s）、替身 15 s。
CD_FALLBACK = {
    "skill1": 12.0, "skill2": 12.0, "skill3": 1.0,
    "sub": 15.0, "summon": 20.0, "scroll": 15.0, "attack": 0.0,
}


# 三层来源，优先级从高到低：
#   1) models/skillgroup_cd.json（游戏自带配置表，3584 个忍者全覆盖，设备槽位口径）
#   2) models/ninja_<resid>.json（手写档案，只有少数忍者有）
#   3) CD_FALLBACK（上面两层都没有时的兜底）
# 2026-12-11 新增第 1 层：以前对手（如 90106_p）没有档案就只能吃兜底值，
# 现在 skillgroup_cd.json 全忍者覆盖，对手 CD 也是真值。
_SG = None


def _sg_table():
    """载入 skillgroup_cd.json（懒加载，只读一次）。"""
    global _SG
    if _SG is not None:
        return _SG
    try:
        import cd_table as CT
        _SG = CT
    except Exception as e:
        print("[cd_mem] skillgroup_cd 不可用（%s），回落到手写档案" % e)
        _SG = False
    return _SG


def cd_table(resid):
    """resid → {slot: CD秒}。三层来源：配置表 > 手写档案 > 兜底。"""
    rid = str(resid or "").split("_")[0]
    out = {}
    # 第 1 层：游戏配置表
    CT = _sg_table()
    found_in_cfg = False
    if CT:
        try:
            if CT.for_ninja(rid):
                found_in_cfg = True
            for slot in SLOTS:
                s = CT.cd_seconds(rid, slot)
                if s is not None:
                    out[slot] = float(s)
        except Exception:
            pass
    # 第 2 层：手写档案（只补第 1 层没有的槽）
    d = _jload(os.path.join(MODELS, "ninja_%s.json" % rid)) or {}
    acts = d.get("actions") or {}
    for _k, v in acts.items():
        if not isinstance(v, dict):
            continue
        slot = SLOT_ALIAS.get(str(v.get("slot") or ""))
        cd = v.get("cd")
        try:
            if slot and cd is not None and slot not in out:
                out[slot] = float(cd)
        except Exception:
            pass
    # 第 3 层：兜底。⚠ 只在「配置表里根本没有这个忍者」时才用 —— 配置表命中时
    # 它缺某个槽（例如 90106 的木遁 f30 为空）应显示 None（未知），
    # 不能拿 CD_FALLBACK 的 skill3=1.0 去顶，那是 90464 天守御劫的值，别的忍者不适用。
    if not found_in_cfg:
        for k, v in CD_FALLBACK.items():
            out.setdefault(k, v)
    # 普攻恒定无 CD（配置表里 0101 本来也不写 f30），显式补 0.0 让面板显示 0 而不是「—」。
    out.setdefault("attack", 0.0)
    return out


class Clock:
    """批量读两侧 KHActorClock 帧号 + 自证。"""

    def __init__(self, pid):
        self.r = NR.open_reader("default")
        self.r.set_pid(pid)

    def both(self, a_self, a_opp):
        # ★ 2026-12-10：设备侧 nrtread 是**串行 accept 单连接** —— 别的进程
        #   （探针、hb_live、panel_stats）占着 9703 时这里会 TimeoutError。
        #   常驻进程不许因为一次读失败就整个退出，读不到就返回 (None, None)，
        #   下一拍再试；面板那边对 None 的语义是「这一拍没数据」，不会误报 0。
        try:
            r = self.r
            lo1, hi1, lo2, hi2 = r.read_u32([a_self + ACTOR_CLOCK, a_self + ACTOR_CLOCK + 4,
                                            a_opp + ACTOR_CLOCK, a_opp + ACTOR_CLOCK + 4])
            c1 = lo1 | (hi1 << 32)
            c2 = lo2 | (hi2 << 32)
            o1l, o1h, f1, o2l, o2h, f2 = r.read_u32([
                c1 + CLOCK_OWNER, c1 + CLOCK_OWNER + 4, c1 + CLOCK_FRAME_IDX,
                c2 + CLOCK_OWNER, c2 + CLOCK_OWNER + 4, c2 + CLOCK_FRAME_IDX])
        except Exception as e:
            self.err = type(e).__name__
            return None, None
        f1 = f1 - (1 << 32) if f1 > (1 << 31) else f1
        f2 = f2 - (1 << 32) if f2 > (1 << 31) else f2
        ok1 = (o1l | (o1h << 32)) == a_self and 0 <= f1 < 200000000
        ok2 = (o2l | (o2h << 32)) == a_opp and 0 <= f2 < 200000000
        return (f1 if ok1 else None), (f2 if ok2 else None)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--hz", type=float, default=10.0)
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--print", dest="pr", action="store_true")
    ap.add_argument("--debug", action="store_true")
    a = ap.parse_args()

    pid = MD.cur_pid()
    A.pid(ttl=0)
    try:
        st = A.ensure(force=False, verbose=True, allow_scan=False)
    except Exception as e:
        print("[cd_mem] 定位 actor 失败：%s" % e)
        print("[cd_mem] 先跑 scripts\\relocate.cmd 重建 models/transform.json")
        return 2
    print("[cd_mem] pid=%s how=%s" % (pid, st.get("how")))
    aS = st["self"]["actor"]
    aO = st["opp"]["actor"]
    tb = {"self": cd_table(st["self"].get("resID")), "opp": cd_table(st["opp"].get("resID"))}
    print("[cd_mem] self resID=%s CD=%s" % (st["self"].get("resID"), tb["self"]))
    print("[cd_mem] opp  resID=%s CD=%s" % (st["opp"].get("resID"), tb["opp"]))

    ck = Clock(pid)
    ck.err = None
    used = {"self": {}, "opp": {}}
    last = {"self": None, "opp": None}
    t_start = time.time()
    n = 0
    c_self = c_opp = None
    while True:
        t0 = time.time()
        try:
            d = AL.read(st=st, p=pid)
        except Exception:
            # 单帧读失败（通道被别的进程占用）就跳过这一拍，绝不退出
            time.sleep(0.2)
            continue
        clipS = ((d.get("self") or {}).get("motion") or {}).get("clip")
        clipO = ((d.get("opp") or {}).get("motion") or {}).get("clip")
        c_self, c_opp = ck.both(aS, aO)
        for side, clip, cf in (("self", clipS, c_self), ("opp", clipO, c_opp)):
            c = clip or ""
            slot = CLIP_SLOT.get(c)
            if slot and c != last[side] and cf is not None:
                prev = used[side].get(slot)
                if prev is None or (cf - prev) > FPS * 0.5:
                    used[side][slot] = cf
            last[side] = c

        def pack(side, cf):
            out = {}
            tot = tb[side]
            for k in SLOTS:
                total = tot.get(k)
                u = used[side].get(k)
                if k == "attack":
                    remain = 0.0
                elif total is None:
                    remain = None
                elif u is None or cf is None:
                    remain = 0.0
                else:
                    dz = cf - u
                    remain = 0.0 if dz < 0 else max(0.0, round(total - dz / FPS, 2))
                out[k] = {"remain": remain, "total": total,
                          "src": "mem" if (u is not None) else "idle"}
            return out

        doc = {
            "t": time.time(), "pid": pid, "ok": True, "src": "mem", "hz": a.hz,
            "slots": pack("self", c_self),
            "slots_opp": pack("opp", c_opp),
            "clip": {"self": clipS, "opp": clipO},
            "frame": {"self": c_self, "opp": c_opp},
            "why": ["remain = total − (clock_now − clock_used)/30",
                    "触发时刻由 motion.clip 签名识别（301/201/401/101/601/501），30 fps 逻辑时钟"],
        }
        tmp = OUT + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(doc, f, ensure_ascii=False)
            os.replace(tmp, OUT)
        except Exception as e:
            print("[cd_mem] 写盘失败 %s" % e)

        n += 1
        if a.pr or a.once or n % 60 == 1:
            def fmt(sl):
                return " ".join("%s=%.1f" % (k, (sl[k]["remain"] if sl[k]["remain"] is not None else -1)) for k in SLOTS)
            print("[%6.1f] S %s | O %s | c %s/%s | f %s/%s" % (
                time.time() - t_start, fmt(doc["slots"]), fmt(doc["slots_opp"]),
                clipS, clipO, c_self, c_opp))
        if a.once:
            return 0
        dt = 1.0 / max(0.5, a.hz) - (time.time() - t0)
        if dt > 0:
            time.sleep(dt)


if __name__ == "__main__":
    sys.exit(main())