"""
mem_locate.py —— 用「动作时序指纹」在内存里定位自己和对手的世界坐标

为什么必须这样做
----------------
直接 `--diff` 求变页会一次吐出上百个候选：相机矩阵、特效粒子、UI 动画、
骨骼节点全在动。`nrtpos` 的盲扫更是只得到 NaN 和 1e19 的垃圾。所以不能
「找出所有在动的东西」，只能「找出**跟着我的按键动作**的那个」。

指纹
----
对自己：让角色做 静止 1.5s → 移动 1.5s → 静止 1.5s。

    真身 Transform 的曲线是        ——┌──────┐——
    特效/相机/UI 的曲线是          ╱╲╱╲╱╲╱╲╱╲╱

判据三件事同时成立才算：
  1. 前段静：前半段标准差 ≈ 0（画面待机时不能抖）
  2. 中段动：移动窗口里的位移 > 2 世界单位（游戏里一步大概 5~15 单位）
  3. 后段静：松手后回到标准差 ≈ 0 且停在新位置

对对手：自己站定不动，人机在场地里来回走。
    「对手」= 静止窗口里不动、但在 5 秒里出现过 3 单位以上位移、且位置始终
    落在场地范围内的那个。相机不符合（相机跟着自己，自己不动相机就不动），
    特效不符合（位置超出场地，或者 y 在飘）。

场地范围
--------
实测角色世界坐标 x 能到 ±7.9、z 到 ±7.2，y 基本恒定在 -1~2 之间（脚下地面）。
所以 arena 判据取 |x|<16、|z|<16、-6<y<6。特效和粒子很容易跳到 50 以上。

用法
----
    py mem_locate.py --scan          # 全流程：定位自己 + 定位对手 + 写缓存
    py mem_locate.py --self-only
    py mem_locate.py --probe         # 只读缓存并打一行状态

结果写到 `../models/mem_locate.json`：
    {"pid":16309, "self": "0x...", "opp": "0x...", "ts": ...}
pid 变了缓存自动作废（Unity 堆在进程重启后整体重排）。
"""
from __future__ import annotations

import argparse
import json
import os
import socket
import statistics
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import nrt_mem as M

CACHE = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                     "..", "models", "mem_locate.json")
WATCH_PORT = 9706
ARENA = dict(ax=60.0, az=60.0, ylo=-60.0, yhi=60.0)

# nrtunity 输出的 addr 是**四元数起点**（10 个 float = quat4 + pos3 + scale3），
# 而 --watch 是从给定地址起读 12 字节。所以查 pos 必须传 addr+16。
# 这一点踩过坑：直接 watch 输出的 addr 会读到 [0,1,0] 之类的四元数，看起来像
# 「地址失效」，其实是读错了字段。
POS_OFF = 16


def to_pos_addr(addr):
    return "0x%x" % (int(addr, 16) + POS_OFF)



def sh(cmd, timeout=120):
    """跑 su 命令并只取 stdout 文本（nrt_mem.su 返回 (rc, out, err) 三元组）"""
    r = M.su(cmd, timeout=timeout)
    if isinstance(r, tuple):
        return r[1] if len(r) > 1 else ""
    return r or ""

def log(m):
    print(m, flush=True)


# ---------------------------------------------------------------- 设备侧驱动
def start_watch(pid, addrs, port=WATCH_PORT, hz=30, wait_ready=45.0):
    """
    在设备上起 nrtunity --watch 并把结果推到 tcp:port。

    关键：nrtunity 启动前要先扫一遍内存建 Transform 索引，实测 8~15 秒。
    如果不等它真的开始推流就注入动作，动作会落在扫描窗口里 —— 采集到的
    「静止段」其实是移动残留，指纹判定会全军覆没（踩过：jitter_pre=4.8）。
    所以这里轮询 watch.log 里的 streaming 行，确认开始推流再返回。
    """
    M.ensure_forward(port)
    lst = ",".join(to_pos_addr(a) for a in addrs)
    sh("rm -f /data/local/tmp/watch.log; echo ok")
    cmd = ("pkill -x nrtunity; sleep 0.3; "
           "setsid /data/local/tmp/nrtunity --pid %d --watch %s --tcp %d --hz %d "
           "</dev/null >/data/local/tmp/watch.log 2>&1 & echo ok" % (pid, lst, port, hz))
    sh(cmd)

    t0 = time.time()
    while time.time() - t0 < wait_ready:
        txt = sh("grep -c streaming /data/local/tmp/watch.log 2>/dev/null || echo 0", timeout=15) or "0"
        try:
            n = int(txt.strip().split()[-1])
        except Exception:
            n = 0
        if n > 0:
            time.sleep(0.25)          # 让第一批帧落地
            return True
        time.sleep(0.4)
    return False


def stop_watch():
    sh("pkill -x nrtunity; echo ok")


class WatchReader(threading.Thread):
    """连 tcp:port，把 {"t":ms,"v":[[x,y,z],...]} 拆成每条地址的时间序列"""

    def __init__(self, n, port=WATCH_PORT, timeout=1.0):
        super().__init__(daemon=True)
        self.n = n
        self.port = port
        self.stop_flag = False
        self.series = [[] for _ in range(n)]
        self.t0 = None
        self.err = None
        self.sock = None

    def run(self):
        try:
            s = socket.create_connection(("127.0.0.1", self.port), timeout=self.port and 3.0)
            s.settimeout(0.5)
            self.sock = s
            buf = b""
            while not self.stop_flag:
                try:
                    chunk = s.recv(65536)
                except socket.timeout:
                    continue
                if not chunk:
                    break
                buf += chunk
                while b"\n" in buf:
                    line, buf = buf.split(b"\n", 1)
                    line = line.strip()
                    if not line or not line.startswith(b"{"):
                        continue
                    try:
                        obj = json.loads(line.decode("utf-8", "ignore"))
                    except Exception:
                        continue
                    v = obj.get("v") or []
                    t = obj.get("t", 0) / 1000.0
                    if self.t0 is None:
                        self.t0 = t
                    for i in range(min(self.n, len(v))):
                        item = v[i]
                        if not isinstance(item, (list, tuple)):
                            item = [float(item), 0.0, 0.0]
                        elif len(item) < 3:
                            item = list(item) + [0.0] * (3 - len(item))
                        self.series[i].append((t - self.t0,
                                               (float(item[0]), float(item[1]), float(item[2]))))
        except Exception as e:
            self.err = e
        finally:
            if self.sock:
                try:
                    self.sock.close()
                except Exception:
                    pass

    def stop(self):
        self.stop_flag = True


# ---------------------------------------------------------------- 打分

def _vec(p):
    """把任意读回来的值强制成 3 元 float 组（watch 输出偶尔会短 1~2 位）"""
    try:
        v = list(p)
    except TypeError:
        v = [p]
    v = [float(x) for x in v[:3]]
    while len(v) < 3:
        v.append(0.0)
    return tuple(v)


def _pts(series):
    return [_vec(p) for t, p in series]

def _dist(a, b):
    return sum((x - y) ** 2 for x, y in zip(a, b)) ** 0.5


def _std(vals):
    if len(vals) < 2:
        return 0.0
    return statistics.pstdev(vals)


def _speed_profile(series, bins=30, tmax=None):
    """把 [(t,(x,y,z))] 变成每格的平均速度，用来画/判「什么时候在动」"""
    if not series:
        return []
    if tmax is None:
        tmax = series[-1][0] + 1e-6
    out = [[] for _ in range(bins)]
    for i in range(1, len(series)):
        t0, p0 = series[i - 1]
        t1, p1 = series[i]
        if t1 <= t0:
            continue
        v = _dist(p1, p0) / (t1 - t0)
        k = min(bins - 1, max(0, int(t1 / tmax * bins)))
        out[k].append(v)
    return [statistics.mean(x) if x else 0.0 for x in out]


def score_self(series, move_win):
    """
    自己指纹：静(0..a) → 动(a..b) → 静(b..end)

    返回 (score, info)。score 越大越像真身。
    """
    a, b = move_win
    if len(series) < 20:
        return -1e9, {}
    pre = [_vec(p) for t, p in series if t < a]
    mid = [_vec(p) for t, p in series if a <= t <= b]
    post = [_vec(p) for t, p in series if t > b + 0.3]
    if len(pre) < 5 or len(mid) < 5 or len(post) < 5:
        return -1e9, {}

    # 1) 静止段不能抖（各轴标准差）
    jitter_pre = max(_std([p[i] for p in pre]) for i in range(3))
    jitter_post = max(_std([p[i] for p in post]) for i in range(3))
    # 2) 移动段必须有真实位移
    net = _dist(mid[0], mid[-1])
    # 3) 移动段必须是「连着的」而不是跳变：最大单步
    max_step = max((_dist(mid[i], mid[i - 1]) for i in range(1, len(mid))), default=0.0)
    # 4) 松手后要停在新位置，不能弹回去
    drift_back = _dist(mid[-1], post[-1])
    # 5) 必须落在场地里
    in_arena = all(abs(p[0]) < ARENA["ax"] and abs(p[2]) < ARENA["az"]
                   and ARENA["ylo"] < p[1] < ARENA["yhi"]
                   for p in _pts(series)[::max(1, len(series)//20)])

    dbg = dict(net=round(net, 3), jit_pre=round(jitter_pre, 4),
               jit_post=round(jitter_post, 4), max_step=round(max_step, 3),
               drift=round(drift_back, 3), in_arena=in_arena, len=(len(pre), len(mid), len(post)))
    if not in_arena:
        return -1e9, {"why": "arena", **dbg}
    if net < 2.0:
        return -1e9, {"why": "net", **dbg}
    if jitter_pre > 0.35 or jitter_post > 0.35:
        return -1e9, {"why": "jitter", **dbg}
    if max_step > net * 1.2:          # 一步跳过头 = 相机/特效
        return -1e9, {"why": "step", **dbg}

    score = net - 2.0 * (jitter_pre + jitter_post) + 0.5 * drift_back - 0.05 * max_step
    return score, dict(net=round(net, 3), jit_pre=round(jitter_pre, 4),
                       jit_post=round(jitter_post, 4), max_step=round(max_step, 3),
                       drift=round(drift_back, 3), pos=[round(x, 3) for x in post[-1]])


def score_opp(series):
    """
    对手指纹：自己不动，人机在场地里走。

    与 score_self 不同，这里**不能**要求「某段必须动」——人机可能刚好站着。
    所以判据改成：整体有位移 + 全程落在场地内 + 单步不跳 + y 不乱飘。
    """
    if len(series) < 20:
        return -1e9, {}
    ps = _pts(series)
    span = _dist(ps[0], ps[-1])
    path = sum(_dist(ps[i], ps[i - 1]) for i in range(1, len(ps)))
    ys = [p[1] for p in ps]
    ystd = _std(ys)
    max_step = max((_dist(ps[i], ps[i - 1]) for i in range(1, len(ps))), default=0.0)
    in_arena = all(abs(p[0]) < ARENA["ax"] and abs(p[2]) < ARENA["az"]
                   and ARENA["ylo"] < p[1] < ARENA["yhi"] for p in ps)
    if not in_arena:
        return -1e9, {}
    if path < 1.5:
        return -1e9, {}
    if ystd > 1.2:
        return -1e9, {}
    if max_step > 25:                 # 相机/瞬移
        return -1e9, {}
    score = path + 2.0 * span - 3.0 * ystd - 0.02 * max_step
    return score, dict(path=round(path, 3), span=round(span, 3),
                       ystd=round(ystd, 3), max_step=round(max_step, 3),
                       pos=[round(x, 3) for x in ps[-1]])


# ---------------------------------------------------------------- 主流程
def diff_candidates(pid, move_dir=2, gap_ms=2600, min_d=3.0, max_d=60.0, limit=200,
                    settle=1.2, wait_scan=90.0):
    """
    移动一次并求两次快照的位移候选。

    **关键时序**：nrtunity 扫一遍全量 Transform 要 8~15 秒。原来的实现固定
    `sleep(gap_ms*0.35)` 就发移动指令 —— 那时快照 A 还没扫完，移动直接落在
    扫描窗口里，导致 A/B 两个快照都是「移动后」的状态，diff 结果为 0 候选
    （实测踩过：{"moved":[],"hits":0}）。

    正确做法：把 stderr（NRT_LOGI 输出）重定向到日志文件，轮询其中的
    "move now" 标记，看到它才发移动指令。
    """
    LOG = "/data/local/tmp/diff.log"
    OUT = "/data/local/tmp/cand.json"
    sh("rm -f %s %s; echo ok" % (OUT, LOG))

    cmd = ("setsid /data/local/tmp/nrtunity --pid %d --diff --loose --arena "
           "--gap-ms %d --min-d %.2f --max-d %.2f --limit %d "
           "> %s 2>%s </dev/null & echo started"
           % (pid, gap_ms, min_d, max_d, limit, OUT, LOG))
    r = sh(cmd, timeout=20) or ""
    if "started" not in r:
        return []

    # 等快照 A 扫完
    moved = False
    t0 = time.time()
    while time.time() - t0 < wait_scan:
        txt = sh("grep -c 'move now' %s 2>/dev/null || echo 0" % LOG, timeout=15) or "0"
        try:
            n = int(txt.strip().split()[-1])
        except Exception:
            n = 0
        if n > 0:
            moved = True
            break
        time.sleep(0.4)
    if not moved:
        sh("pkill -x nrtunity; echo ok")
        return []

    # 快照 A 已完成 —— 现在移动才有效
    M.send("move %d" % move_dir)
    time.sleep(settle)
    M.send("release")

    # 等 JSON 落地
    txt = ""
    deadline = time.time() + wait_scan
    while time.time() < deadline:
        txt = sh("cat %s 2>/dev/null" % OUT, timeout=20) or ""
        if '{"moved"' in txt:
            break
        time.sleep(0.4)
    i = txt.find('{"moved"')
    if i < 0:
        return []
    try:
        obj = json.loads(txt[i:])
    except Exception:
        return []
    out = []
    for c in obj.get("moved", []):
        a = c.get("addr")
        if a and c.get("d", 0) >= min_d:
            out.append(a)
    return out


def locate_self(pid, limit=120):
    log("[1] 找自己：先移动一次求位移候选…")
    cands = diff_candidates(pid, move_dir=2, limit=limit)
    log("    候选 %d 个" % len(cands))
    if not cands:
        return None, None
    cands = cands[:100]

    log("[2] 对候选做「静止→移动→静止」时序验证（约 7 秒）…")
    start_watch(pid, cands, WATCH_PORT, hz=30)
    rd = WatchReader(len(cands))
    rd.start()
    time.sleep(0.2)
    tick = time.time()

    def since():
        return time.time() - tick

    while since() < 1.5:
        time.sleep(0.05)
    M.send("move 4")                 # S 方向，和上面的 E 不同，减少巧合
    a = since()
    while since() < a + 1.5:
        time.sleep(0.05)
    M.send("release")
    b = since()
    while since() < b + 1.8:
        time.sleep(0.05)
    time.sleep(0.2)
    rd.stop()
    stop_watch()
    rd.join(timeout=2.0)
    if rd.err:
        log("    读流失败: %r" % (rd.err,))

    best, best_i, best_info = -1e9, None, {}
    rows = []
    for i in range(len(cands)):
        sc, info = score_self(rd.series[i], (a, b))
        if sc > -1e8:
            rows.append((sc, i, info))
    rows.sort(reverse=True)
    log("    通过时序验证的候选: %d" % len(rows))
    for sc, i, info in rows[:8]:
        log("      %.2f  %s  %s" % (sc, cands[i], info))
    if rows:
        best, best_i, best_info = rows[0][0], rows[0][1], rows[0][2]
    # 把全部合格候选带回（mem_pick.py 要用它们做二次甄别）
    locate_self.candidates = [cands[i] for _sc, i, _info in rows]
    return (cands[best_i] if best_i is not None else None), best_info


def locate_opp(pid, seconds=8.0, limit=200):
    """
    找对手：自己做参照，全场扫一遍 transform，筛出「在场地里移动的非我物体」。

    这一步不能靠 --diff（那时我正站着，diff 会给我自己之外的一切，包括特效）。
    所以用 --scan 拿全部候选（--loose，因为对手 scale 未必是 1），再逐个 watch
    做时序判断。候选太多时先按「离自己近」排 —— 对手总在同一个场地里。
    """
    log("[3] 找对手：扫描全场 transform…")
    out = sh("/data/local/tmp/nrtunity --pid %d --scan --loose --limit %d"
             % (pid, limit), timeout=90)
    addrs = []
    for line in out.splitlines():
        line = line.strip()
        if line.startswith("{"):
            try:
                obj = json.loads(line)
            except Exception:
                continue
            for c in obj.get("cand", []) or obj.get("list", []):
                a = c.get("addr") if isinstance(c, dict) else None
                if a:
                    addrs.append(a)
    if not addrs:
        # 退路：scan 输出可能是 {"found":N,"top":[...]}
        for line in out.splitlines():
            line = line.strip()
            if line.startswith("{"):
                try:
                    obj = json.loads(line)
                except Exception:
                    continue
                for c in obj.get("top", []):
                    if isinstance(c, dict) and c.get("addr"):
                        addrs.append(c["addr"])
    log("    scan 候选 %d 个" % len(addrs))
    if not addrs:
        return None, None

    # 分批 watch 太多地址会拖慢采样，所以分 30 个一批
    best, best_info, best_sc = None, None, -1e9
    BATCH = 30
    for bi in range(0, min(len(addrs), 240), BATCH):
        batch = addrs[bi:bi + BATCH]
        start_watch(pid, batch, WATCH_PORT, hz=15)
        rd = WatchReader(len(batch))
        rd.start()
        time.sleep(seconds)
        rd.stop()
        stop_watch()
        rd.join(timeout=2.0)
        for i in range(len(batch)):
            sc, info = score_opp(rd.series[i])
            if sc > best_sc:
                best_sc, best, best_info = sc, batch[i], info
        log("    批 %d..%d 最佳 %.2f %s" % (bi, bi + len(batch), best_sc,
                                        best_info.get("pos") if best_info else None))
    if best_sc <= -1e8:
        return None, None
    return best, best_info


def save_cache_obj(obj):
    os.makedirs(os.path.dirname(os.path.abspath(CACHE)), exist_ok=True)
    with open(CACHE, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
    log("已写 %s" % os.path.abspath(CACHE))


def save_cache(pid, self_addr, opp_addr, candidates=None):
    save_cache_obj({"pid": pid, "self": self_addr, "opp": opp_addr,
                    "candidates": candidates or [], "ts": time.time()})


def load_cache():
    try:
        with open(CACHE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--scan", action="store_true")
    ap.add_argument("--self-only", action="store_true")
    ap.add_argument("--opp-only", action="store_true")
    ap.add_argument("--seconds", type=float, default=8.0)
    ap.add_argument("--limit", type=int, default=200)
    ap.add_argument("--probe", action="store_true")
    args = ap.parse_args()

    pid = M.game_pid()
    if not pid:
        log("游戏没在跑（pidof com.tencent.KiHan 空）")
        return 1
    log("游戏 pid = %d" % pid)

    if args.probe:
        c = load_cache()
        log("缓存: %r" % (c,))
        return 0

    self_addr = opp_addr = None
    c = load_cache()
    if c and c.get("pid") == pid and not args.scan:
        self_addr, opp_addr = c.get("self"), c.get("opp")
        log("沿用缓存 self=%s opp=%s" % (self_addr, opp_addr))

    if args.scan or (not self_addr and not args.opp_only):
        self_addr, info = locate_self(pid, args.limit)
        log("自己 = %s  %s" % (self_addr, info))

    if not args.self_only and (args.scan or not opp_addr):
        opp_addr, info = locate_opp(pid, args.seconds, args.limit)
        log("对手 = %s  %s" % (opp_addr, info))

    if self_addr or opp_addr:
        save_cache(pid, self_addr, opp_addr, getattr(locate_self, "candidates", []))
    return 0


if __name__ == "__main__":
    sys.exit(main())
