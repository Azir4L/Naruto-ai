# -*- coding: utf-8 -*-
"""对手轨迹采样器 —— 30 Hz 记录双方的动作/姿态/血量/CD/坐标到 jsonl。

用途：用户手动把大号与小号拉进切磋房间后，模拟器侧 AI 一边打，
       这个模块一边把「对手（真人）每一次出招」按毫秒记下来，
       供之后做「模仿对手」的行为克隆 / 偏好学习。

设计要点
--------
* 通道用 nrtread 快通道（批量 read_i32），不用 su dd。
* 一帧 = 1 次批量读，实测 ~2 ms，因此 30 Hz 采样 CPU 压力可忽略。
* 复位/新回合会让 actor 地址失效（DEAD_ENDS W1），所以采样循环里
  每 2 s 校验一次 actor 是否还活着，失效就自动 resolve。
* 输出与 .cap/hteach-*.jsonl 同构，多两个字段 opp2/self2 记录对手的
  prevActionID 与 isAttacking，便于后处理识别「起手动作」。

字段
----
    t     : 相对开始的秒数
    fr    : 全局帧号（取自 self clock，30 fps）
    s     : [aid, prev, atk, clip_frame, clip_total]
    o     : [aid, prev, atk, clip_frame, clip_total]   ← 对手
    sp/op : 坐标 (x, y, z) 九槽 Q32.32 解出的三轴
    hs/ho : 血量比 0..1
    cds/cdo : 各自 9 槽剩余帧数（-1 表示该槽无 CD）

用法
----
    py -u runtime/opp_trace.py --sec 120 --tag duel1
    py -u runtime/opp_trace.py --sec 120 --tag duel1 --hz 30 --out .cap/opp-xxx.jsonl

或者当模块用：
    import opp_trace
    tr = opp_trace.Trace(tag='duel1')
    tr.start()
    ... 打的时候 ...
    tr.stop()
"""
from __future__ import annotations

import json
import os
import struct
import sys
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import cd_live as C                      # noqa: E402
import mem_dd as MD                      # noqa: E402

# ── ActorModel 上的动作三字段（实测 pid=3265/4236 均为真值）
AID = 0x5c0
PREV = 0x5c4
ATK = 0x5b8

ROOT = os.path.dirname(_HERE)
CAP = os.path.join(ROOT, ".cap")
SLOTS = C.SLOTS


def _now_pid():
    try:
        return int(MD.sh_text_su("pidof com.tencent.KiHan").strip().split()[0])
    except Exception:
        return None


class Trace(object):
    """一次采样会话。"""

    def __init__(self, tag="trace", hz=30.0, out=None, verbose=True):
        self.tag = tag
        self.hz = max(1.0, float(hz))
        self.period = 1.0 / self.hz
        self.verbose = verbose
        self.cd = None
        self.self_actor = 0
        self.opp_actor = 0
        self.f_self = 0          # self 的 PlayerModel
        self.f_opp = 0
        self.path = out or os.path.join(
            CAP, "opp-%s-%s.jsonl" % (tag, time.strftime("%m%d-%H%M%S")))
        self.fp = None
        self.n = 0
        self.t0 = 0.0
        self._next_check = 0.0
        self._cd_cache = None
        self.lost = 0
        self.stat = {"frames": 0, "resolves": 0, "gaps": 0}

    # ------------------------------------------------------------ 定位
    def _attach(self):
        """（重新）定位 actor 与 PlayerModel。"""
        pid = _now_pid()
        if not pid:
            return False
        self.cd = C.CD(pid=pid)
        if not self.cd.resolve(verbose=self.verbose):
            return False
        try:
            self.self_actor = self.cd.actors["self"]
            self.opp_actor = self.cd.actors["opp"]
        except KeyError:
            return False
        self.f_self = self.cd.q8(self.self_actor + C.A_MODEL)
        self.f_opp = self.cd.q8(self.opp_actor + C.A_MODEL)
        ok = bool(self.f_self) and bool(self.f_opp)
        if ok:
            self.stat["resolves"] += 1
        return ok

    def _alive(self):
        """便宜地判活：klass 指针还得是 KHPlayerActor，pm 还指得回 PlayerModel。"""
        if not (self.self_actor and self.opp_actor):
            return False
        if not self.cd:
            return False
        k = self.cd.q8(self.self_actor)
        if not k:
            return False
        nm = self.cd.klass_name(k)
        if nm != "KHPlayerActor":
            return False
        pm = self.cd.q8(self.self_actor + C.A_MODEL)
        if pm != self.f_self:
            return False
        return True

    # ------------------------------------------------------------ 单帧
    def _rd_motion(self, pm):
        """动作三字段 + motion 帧号。1 次 block 读 16 B，1 次 8 B。"""
        b = self.cd.rd.block(pm + ATK, 16)
        if not b or len(b) < 16:
            return None
        atk = b[0]
        aid = struct.unpack("<i", b[8:12])[0]
        prev = struct.unpack("<i", b[12:16])[0]
        cf = ct = 0
        try:
            actor = self.cd.q8(pm + C.P_ACTOR)
            mo = self.cd.q8(actor + 0x298) if actor else 0
            tl = self.cd.q8(mo + 0x38) if mo else 0
            if tl:
                cf = self.cd.i32(tl + 0x3c) or 0
                ct = self.cd.i32(tl + 0x38) or 0
        except Exception:
            pass
        return [aid, prev, int(atk), cf, ct]

    def _rd_pos(self, actor):
        tf = self.cd.q8(actor + C.A_TF) if actor else 0
        if not tf:
            return [None, None, None]
        out = []
        for i in range(3):
            lo = self.cd.i32(tf + 0x20 + i * 16)
            hi = self.cd.i32(tf + 0x20 + i * 16 + 4)
            if lo is None or hi is None:
                return [None, None, None]
            out.append(round(hi + (lo & 0xFFFFFFFF) / 4294967296.0, 4))
        return out

    def frame(self):
        """采一帧，返回 dict（也写盘）。读失败返回 None。"""
        d = {"t": round(time.time() - self.t0, 4)}
        d["s"] = self._rd_motion(self.f_self)
        d["o"] = self._rd_motion(self.f_opp)
        d["sp"] = self._rd_pos(self.self_actor)
        d["op"] = self._rd_pos(self.opp_actor)
        # CD 与帧号每 3 帧读一次（1.9 ms/次，30 Hz 下占 6% CPU，降采样到 2%）
        if self.n % 3 == 0 or not self._cd_cache:
            try:
                snap = self.cd.read()
                fr = snap.get("frames") or snap.get("frame") or 0
                if isinstance(fr, dict):
                    fr = fr.get("self") or 0
                self._cd_cache = (int(fr),
                                  [int((snap.get("self") or {}).get(k, {}).get("left") or 0)
                                   for k in SLOTS],
                                  [int((snap.get("opp") or {}).get(k, {}).get("left") or 0)
                                   for k in SLOTS])
            except Exception:
                if not self._cd_cache:
                    self._cd_cache = (0, [0] * len(SLOTS), [0] * len(SLOTS))
        d["fr"], d["cds"], d["cdo"] = self._cd_cache
        hp_ok = True
        # 血量：直接读 AttributeInfo 的 tss 解密槽太贵，改成读 maxhp 同源的
        # ratio 缓存（panel_stats 有 5.3 ms 实现，但每帧太贵）——
        # 这里用「每 10 帧一次」降采样。
        if hp_ok and self.n % 10 == 0:
            try:
                import panel_stats as PS
                PS._budget_reset()
                st = {"self": {"actor": self.self_actor},
                      "opp": {"actor": self.opp_actor}}
                hp = PS.read_hp_orbs(rd=self.cd.rd, st=st)
                d["hs"] = round((hp.get("self") or {}).get("ratio") or 0.0, 4)
                d["ho"] = round((hp.get("opp") or {}).get("ratio") or 0.0, 4)
            except Exception:
                pass
        return d

    # ------------------------------------------------------------ 主循环
    def start(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        if not self._attach():
            return False
        self.fp = open(self.path, "a", encoding="utf-8")
        self.t0 = time.time()
        self._next_check = self.t0 + 2.0
        meta = {"_meta": 1, "tag": self.tag, "hz": self.hz,
                "pid": self.cd.pid, "self": self.self_actor,
                "opp": self.opp_actor, "t0": self.t0,
                "slots": list(SLOTS)}
        self.fp.write(json.dumps(meta, ensure_ascii=False) + "\n")
        self.fp.flush()
        if self.verbose:
            print("[trace] %s  pid=%d self=0x%x opp=0x%x  -> %s"
                  % (self.tag, self.cd.pid, self.self_actor, self.opp_actor,
                     self.path))
        return True

    def run(self, sec=120.0):
        """采样 sec 秒。返回写出的路径。"""
        if not self.start():
            return None
        nxt = time.time()
        deadline = time.time() + sec
        while time.time() < deadline:
            nxt += self.period
            slack = nxt - time.time()
            if slack > 0:
                time.sleep(slack)
            now = time.time()
            if now > self._next_check:
                self._next_check = now + 2.0
                if not self._alive():
                    self.lost += 1
                    if self.verbose:
                        print("[trace] actor 失效（第 %d 次），重新定位…" % self.lost)
                    if not self._attach():
                        self.stat["gaps"] += 1
                        time.sleep(0.3)
                        continue
            d = self.frame()
            if d is None:
                continue
            self.fp.write(json.dumps(d, ensure_ascii=False) + "\n")
            self.n += 1
            self.stat["frames"] = self.n
        self.stop()
        return self.path

    def stop(self):
        if self.fp:
            self.fp.flush()
            self.fp.close()
            self.fp = None
        if self.verbose:
            print("[trace] 结束 %d 帧 %s" % (self.n, self.stat))


def main(argv):
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--sec", type=float, default=120.0)
    ap.add_argument("--tag", default="duel")
    ap.add_argument("--hz", type=float, default=30.0)
    ap.add_argument("--out", default=None)
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args(argv)
    tr = Trace(tag=a.tag, hz=a.hz, out=a.out, verbose=not a.quiet)
    p = tr.run(a.sec)
    print(p or "FAILED")
    return 0 if p else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
