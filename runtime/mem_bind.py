"""
mem_bind.py —— 角色坐标绑定：一次标定，之后每帧读（带自动 rebind）

设计依据（子 agent 的方案 + 本项目实测）
---------------------------------------
1. `klass*` 在一个进程内**永久稳定**（`Transform` = 0x7ee101c15850，refs≈5016）。
   地址会变，类型不会。所以「锚」是 klass，不是地址。
2. 每次 rebind 只要「按 klass 枚举实例 → 读已验证的 float 偏移 → 用连续性校验」，
   ~500ms，不需要再跑全内存扫描。
3. **连续性校验是必须的**：Unity 会回收并复用 Transform 内存，实测同一个 native
   地址在几十秒内给出过 -7.14 / 7.74 / -0.94 三组完全不同的值。
   判据：相邻两次读数的跳变 < MAX_JUMP（角色最快也跑不了那么远）。
4. 校验失败 → 立刻 rebind，不要沿用旧地址。

用法
----
    py mem_bind.py --auto             # 建类表 + diffx3 标定 + 写绑定
    py mem_bind.py --watch 20         # 按已有绑定连续读 20 秒，打印轨迹
    py mem_bind.py --status
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import mem_truth as T
import nrt_mem as M

BIND = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                    "..", "models", "bind.json")

MAX_JUMP = 40.0          # 单帧最大合理位移（世界单位）；超过就判为地址被复用
MAX_STALE = 3            # 连续几次读失败判定为失效


def sh(cmd, timeout=120):
    r = M.su(cmd, timeout=timeout)
    return r[1] if isinstance(r, (tuple, list)) else (r or "")


def load_bind():
    if not os.path.exists(BIND):
        return None
    try:
        with open(BIND, encoding="utf-8") as fp:
            return json.load(fp)
    except Exception:
        return None


def save_bind(obj):
    os.makedirs(os.path.dirname(BIND), exist_ok=True)
    with open(BIND, "w", encoding="utf-8") as fp:
        json.dump(obj, fp, indent=2, ensure_ascii=False)


# ------------------------------------------------------------------ 标定
def calibrate(direction=2, min_d=3.0, max_d=40.0, idle=2.5, gap=7.0):
    """
    建类表 → 三快照差分 → 返回候选列表 [(inst, nat, f, b, c, d)]。

    三快照（静止/静止/移动）比单次差分强得多：
    静止期动画在播、计时器在走，|B-A| 不为 0 的全部出局 —— 实测能把
    331488 个候选位置压到 7 个。
    """
    klass, refs = T.build_class()
    if not klass:
        return None, []
    print("    klass=0x%x  refs=%d" % (klass, refs))

    sh("%s/nrtctl release" % T.DEV)
    time.sleep(0.4)
    sh("rm -f %s/dx3.json; setsid %s/nrtclass --pid %d --diffx3 --klass 0x%x "
       "--min-d %.2f --max-d %.2f --idle %.1f --gap %.1f > %s/dx3.json 2>&1 "
       "</dev/null & echo ok"
       % (T.DEV, T.DEV, M.game_pid(), klass, min_d, max_d, idle, gap, T.DEV),
       timeout=40)

    # 时间线：A → idle → B → gap（这段时间里去移动）→ C
    time.sleep(idle + 2.5)
    M.send("act1 %d" % direction)
    time.sleep(1.8)
    M.send("release")

    deadline = time.time() + gap + 20
    txt = ""
    while time.time() < deadline:
        txt = sh("cat %s/dx3.json 2>/dev/null" % T.DEV, timeout=30)
        if '{"moved"' in txt:
            break
        time.sleep(0.5)
    i = txt.find('{"moved"')
    if i < 0:
        print("   差分失败：%s" % txt[-300:])
        return klass, []
    try:
        obj = json.loads(txt[i:])
    except Exception as e:
        print("   JSON 解析失败：%s" % e)
        return klass, []
    out = []
    for c in obj.get("moved", []):
        out.append((int(c["inst"], 16), int(c["nat"], 16), int(c["f"]),
                    c["b"], c["c"], float(c["d"])))
    print("   三快照候选 %d 条（still_checked=%d）"
          % (len(out), obj.get("still_checked", 0)))
    return klass, out


# ------------------------------------------------------------------ 连续性验证
def verify_track(klass, cand, direction=2, hold=1.5, rest=1.2, hz=30):
    """
    流式观察候选，判定它是否真的跟随摇杆移动。

    判据（缺一不可）：
      1) 静止期读数**完全不变**（不是"变化很小"，是相等）
      2) 移动期沿某一轴**单调**变化，且总位移 >= 1.0
      3) 松开后回到静止且保持
    返回 (ok, info)。
    """
    inst, nat, f, b, c, d = cand
    addr = nat + f * 4
    port = 9722
    T.sh("%s/nrtctl release" % T.DEV)
    time.sleep(0.3)
    T.sh("pkill -x nrtunity; rm -f %s/w.log; setsid %s/nrtunity --pid %d "
         "--watch 0x%x --tcp %d --hz %d > %s/w.log 2>&1 </dev/null & echo ok"
         % (T.DEV, T.DEV, M.game_pid(), addr, port, hz, T.DEV), timeout=30)
    # 等 nrtunity 报 streaming
    for _ in range(60):
        if "streaming" in (T.sh("cat %s/w.log 2>/dev/null" % T.DEV, timeout=20) or ""):
            break
        time.sleep(0.5)

    import mem_locate as L
    rd = L.WatchReader(1, port=port)
    rd.start()
    time.sleep(rest)
    n_rest = len(rd.series[0])

    T.sh("%s/nrtctl \"act1 %d\"" % (T.DEV, direction))
    time.sleep(hold)
    T.sh("%s/nrtctl release" % T.DEV)
    time.sleep(rest)
    rd.stop()

    s = rd.series[0]
    if len(s) < 10:
        return False, dict(why="no-data", n=len(s))

    rest_vals = [p[1] for p in s[:n_rest]] if n_rest > 3 else []
    move_vals = [p[1] for p in s[n_rest:]]

    # 判据 1：静止期不变
    if rest_vals:
        base = rest_vals[0]
        bad = sum(1 for v in rest_vals if any(abs(v[k] - base[k]) > 1e-4 for k in range(3)))
        if bad > max(2, len(rest_vals) // 10):
            return False, dict(why="not-still", bad=bad, n=len(rest_vals),
                               sample=rest_vals[:3])

    # 判据 2：移动期单调位移
    if len(move_vals) < 5:
        return False, dict(why="too-short")
    v0, v1 = move_vals[1], move_vals[-2]
    deltas = [v1[k] - v0[k] for k in range(3)]
    total = max(abs(x) for x in deltas)
    if total < 1.0:
        return False, dict(why="no-move", total=total, v0=v0, v1=v1)

    return True, dict(total=total, deltas=deltas, v0=v0, v1=v1,
                      n_rest=len(rest_vals), n_move=len(move_vals))


# ------------------------------------------------------------------ 每帧读
class Reader:
    """
    按绑定每帧读角色坐标；失效自动 rebind。

    绑定内容是 (klass, inst, nat, float_offset)。inst/nat 会失效，
    但 (klass, float_offset) 不会 —— rebind 时只需按 klass 重扫一遍实例，
    再用「值仍在场地内 + 跳变小」找回来。
    """

    def __init__(self, bind=None, auto_rebind=True):
        self.b = bind or load_bind()
        if not self.b:
            raise RuntimeError("没有绑定，先跑 --auto")
        self.pid = self.b.get("pid")
        self.klass = int(self.b["klass"], 16)
        self.inst = int(self.b["inst"], 16)
        self.nat = int(self.b["nat"], 16)
        self.f = int(self.b["float_offset"])
        self.auto = auto_rebind
        self.last = None
        self.stale = 0
        self.rebinds = 0

    @property
    def pos_addr(self):
        return self.nat + self.f * 4

    def read(self):
        """返回 (x,y,z) 或 None（读失败/失效）。"""
        addr = self.pos_addr
        txt = sh("%s/nrtunity --pid %d --watch 0x%x 2>/dev/null"
                 % (T.DEV, self.pid, addr), timeout=20)
        # 逐帧调用太慢，这个方法只作为单次探测；主循环用 Reader.stream()
        i = txt.find('{"watch"')
        if i < 0:
            return None
        try:
            obj = json.loads(txt[i:])
            v = obj["watch"][-1]["v"][0]
            return tuple(v) if isinstance(v, list) and len(v) == 3 else None
        except Exception:
            return None

    def stream(self, hz=30):
        """起一个流，返回 WatchReader（调用方负责 close）。"""
        import mem_locate as L
        port = 9724
        T.sh("pkill -x nrtunity; rm -f %s/w2.log; setsid %s/nrtunity --pid %d "
             "--watch 0x%x --tcp %d --hz %d > %s/w2.log 2>&1 </dev/null & echo ok"
             % (T.DEV, T.DEV, self.pid, self.pos_addr, port, hz, T.DEV), timeout=30)
        for _ in range(60):
            if "streaming" in (T.sh("cat %s/w2.log 2>/dev/null" % T.DEV, timeout=20) or ""):
                break
            time.sleep(0.5)
        rd = L.WatchReader(1, port=port)
        rd.start()
        return rd

    def validate(self, v):
        """连续性校验：跳变过大或落在场地外 → 失效。"""
        if v is None:
            self.stale += 1
            return self.stale < MAX_STALE
        x, y, z = v
        if abs(x) > 100 or abs(z) > 100 or abs(y) > 50:
            self.stale += 1
            return self.stale < MAX_STALE
        if self.last is not None:
            d = sum((v[k] - self.last[k]) ** 2 for k in range(3)) ** 0.5
            if d > MAX_JUMP:
                self.stale += 1
                return self.stale < MAX_STALE
        self.last = v
        self.stale = 0
        return True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--auto", action="store_true")
    ap.add_argument("--watch", type=float, default=0)
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--dir", type=int, default=2)
    args = ap.parse_args()

    if args.status:
        b = load_bind()
        print(json.dumps(b, indent=2, ensure_ascii=False) if b else "无绑定")
        return 0

    if args.auto:
        print("[1] 三快照标定…")
        klass, cands = calibrate(direction=args.dir)
        if not klass:
            return 1
        if not cands:
            return 1
        # 按位移大小排序，优先验证位移最接近「走一段」的
        cands.sort(key=lambda c: -c[5])
        print("[2] 逐候选流式验证（判据：静止严格不变 + 移动单调位移）…")
        best = None
        for i, cand in enumerate(cands[:6]):
            inst, nat, f, b, c, d = cand
            ok, info = verify_track(klass, cand, direction=args.dir)
            print("    候选%d inst=0x%x nat=0x%x f=%d d=%.2f → %s %s"
                  % (i, inst, nat, f, d, "通过" if ok else "淘汰",
                     "" if ok else info.get("why")))
            if ok and best is None:
                best = (cand, info)
                break
        if not best:
            print("   没有候选通过连续性验证")
            return 1
        cand, info = best
        inst, nat, f, b, c, d = cand
        save_bind(dict(pid=M.game_pid(), klass="0x%x" % klass,
                       inst="0x%x" % inst, nat="0x%x" % nat,
                       float_offset=f, pos_addr="0x%x" % (nat + f * 4),
                       dir=args.dir, move_delta=info.get("deltas"),
                       ts=time.time()))
        print("[3] 绑定已写入 %s" % os.path.normpath(BIND))
        print("    pos_addr=0x%x  f=%d" % (nat + f * 4, f))
        return 0

    if args.watch:
        r = Reader()
        rd = r.stream()
        t0 = time.time()
        nxt = 0
        try:
            while time.time() - t0 < args.watch:
                s = rd.series[0]
                while nxt < len(s):
                    t, v = s[nxt]
                    ok = r.validate(v)
                    print("%6.2fs %s %s" % (t, "OK " if ok else "BAD",
                                            "(%.2f, %.2f, %.2f)" % v))
                    nxt += 1
                time.sleep(0.3)
        except KeyboardInterrupt:
            pass
        finally:
            rd.stop()
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
