"""在敌人坐标附近找我方坐标。

思路：敌人坐标跨帧稳定（pos_val 已验证），我方与敌人同属战场实体，
大概率在同一匿名段内、距离几个 MB。且我方站立高度 y≈-2.68 是一个
很强的前置过滤（场景物不会落在这条带上又有真实 x/z）。

步骤：
1. 定位敌人地址所在段
2. 扫该段内所有 float32 三元组，y∈GROUND，x/z 在场地盒内
3. 复位移到场地中间（走 W 两三次）
4. 再扫一次，取「位置变了」的候选
5. 走 E / 走 W 复核方向相反
6. 连读稳定 + 二义性检查（多个候选同上则报错）
"""
import os
import struct
import subprocess
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import nrtread  # noqa: E402
import relaunch as R  # noqa: E402
import nrt_state as S  # noqa: E402

_ap = __import__("adb_path")
ADB = os.environ.get("NRT_ADB") or _ap.find_adb()
SERIAL = os.environ.get("NRT_SERIAL") or _ap.find_serial()

POS_OFF = 0x10
GROUND = (-2.60, -1.50)        # 实测站立 y≈-2.0（旧记录 -2.68 是错的），放宽以吸收起跳/落地
BOX_X = (-12.0, 12.0)
BOX_Z = (-8.0, 8.0)
SPAN = 8 * 1024 * 1024         # 敌人地址上下各 8 MB
MAXB = 256 * 1024              # nrtread B 命令单次上限
CHUNK = MAXB
THROTTLE_MS = 2
MODELS = os.path.join(HERE, "..", "models")


def sh(cmd, timeout=40):
    p = subprocess.run([ADB, "-s", SERIAL, "shell", cmd],
                       capture_output=True, timeout=timeout)
    return p.stdout.decode("utf-8", "ignore")


def _addr(v):
    """pos_field.json 里地址以 '0x...' 字符串存，兼容 int。"""
    if v is None:
        return 0
    if isinstance(v, int):
        return v
    s = str(v).strip()
    return int(s, 16) if s.lower().startswith("0x") else int(s)


def pid():
    import relaunch
    p = relaunch.pid()
    try:
        return int(str(p).split()[0])
    except Exception:
        return 0


def _pos_field():
    import json
    path = os.path.join(MODELS, "pos_field.json")
    if not os.path.exists(path):
        return {}
    try:
        return json.load(open(path, encoding="utf-8"))
    except Exception:
        return {}


def segs_with(pid_, addr, span=SPAN):
    """返回覆盖 [addr-span, addr+span] 的匿名 rw 段 [(lo, hi), ...]"""
    out = sh("cat /proc/%d/maps -p" % pid_, timeout=60)
    if not out.strip():
        out = sh("su -c 'cat /proc/%d/maps'" % pid_, timeout=60)
    lo_t = addr - span
    hi_t = addr + span
    res = []
    for line in out.splitlines():
        parts = line.split()
        if len(parts) < 2 or "rw" not in parts[1]:
            continue
        rng = parts[0].split("-")
        if len(rng) != 2:
            continue
        try:
            lo, hi = int(rng[0], 16), int(rng[1], 16)
        except ValueError:
            continue
        name = parts[5] if len(parts) > 5 else ""
        # 只保留匿名段 / dalvik 堆；跳过 .so/.dex/文件映射与栈
        if name and (name.startswith("/") or name in ("[stack]", "[vdso]", "[vvar]")):
            continue
        if hi < lo_t or lo > hi_t:
            continue
        res.append((lo, hi))
    return res


def scan_range(rd, lo, hi):
    """扫 [lo,hi) 内所有满足地面带的三元组，返回 {addr: (x,y,z)}"""
    res = {}
    cur = lo
    while cur < hi:
        n = min(CHUNK, hi - cur)
        try:
            buf = rd.block_bin(cur, n)
        except Exception:
            cur += n
            continue
        if not buf or len(buf) < 16:
            cur += n
            continue
        arr = np.frombuffer(buf, dtype=np.uint8)
        usable = (len(arr) // 4) * 4
        f = np.frombuffer(arr[:usable].tobytes(), dtype="<f4")
        if f.size >= 3:
            x = f[:-2]
            y = f[1:-1]
            z = f[2:]
            m = (y >= GROUND[0]) & (y <= GROUND[1]) & \
                (x >= BOX_X[0]) & (x <= BOX_X[1]) & \
                (z >= BOX_Z[0]) & (z <= BOX_Z[1])
            idx = np.nonzero(m)[0]
            for i in idx:
                res[cur + int(i) * 4] = (float(x[i]), float(y[i]), float(z[i]))
        cur += n
        if THROTTLE_MS:
            time.sleep(THROTTLE_MS / 1000.0)
    return res


def read3(rd, addr, n=3, gap=0.18):
    vals = []
    for _ in range(n):
        try:
            buf = rd.block_bin(addr, 12)
            if buf and len(buf) >= 12:
                vals.append(struct.unpack("<3f", buf[:12]))
        except Exception:
            pass
        time.sleep(gap)
    if len(vals) < n:
        return None
    a = np.array(vals, dtype=np.float32)
    if float(a.max(axis=0).max() - a.min(axis=0).min()) > 0.35:
        return None
    return tuple(float(v) for v in vals[-1])


def mv(act, idx, secs=0.62, settle=0.40):
    act.send("act1 %d" % idx)
    time.sleep(secs)
    act.send("act1 8")
    time.sleep(settle)


def find_self(verbose=True):
    from nrtnet import ActClient

    rd = nrtread.Reader()
    p = pid()
    pf = _pos_field()
    opp = _addr(pf.get("opp_cur"))
    if not opp:
        print("!! pos_field.json 里没有 opp_cur，先跑 pos_val.py --opp")
        return None
    print("[near] pid=%d  opp=%#x" % (p, opp))

    segs = segs_with(p, opp)
    if verbose:
        tot = sum(h - l for l, h in segs)
        print("[near] hostile addr=%#x  segs=%d  %.1f MB" % (opp, len(segs), tot / 1048576.0))

    act = ActClient()
    # 退到场地中间：连走 W 两次（复位不重置我方，我方常在 +x 板边）
    mv(act, 6)
    mv(act, 6)
    time.sleep(0.3)

    A = {}
    for lo, hi in segs:
        A.update(scan_range(rd, lo, hi))
    if verbose:
        print("[near] A 候选 %d" % len(A))

    # 再走一步 E，看哪些跟着动
    mv(act, 2, secs=0.70)
    B = {}
    for lo, hi in segs:
        B.update(scan_range(rd, lo, hi))
    if verbose:
        print("[near] B 候选 %d" % len(B))

    cand = []
    for a in set(A) & set(B):
        pa, pb = A[a], B[a]
        d = max(abs(pb[0] - pa[0]), abs(pb[1] - pa[1]), abs(pb[2] - pa[2]))
        if d < 0.25 or d > 8.0:
            continue
        if abs(pb[1] - pa[1]) > 0.35:
            continue
        cand.append((a, pa, pb, d))
    cand.sort(key=lambda t: -t[3])
    if verbose:
        print("[near] 位移候选 %d" % len(cand))
        for a, pa, pb, d in cand[:10]:
            print("   %#x  (%.2f,%.2f,%.2f) -> (%.2f,%.2f,%.2f)  d=%.2f"
                  % (a, pa[0], pa[1], pa[2], pb[0], pb[1], pb[2], d))

    if not cand:
        print("!! 附近没有找到，我方可能不在这一带")
        return None

    # 反向走 W 复核
    mv(act, 6, secs=0.70)
    C = {}
    for lo, hi in segs:
        C.update(scan_range(rd, lo, hi))

    good = []
    for a, pa, pb, d in cand:
        pc = C.get(a)
        if not pc:
            continue
        dxe = pb[0] - pa[0]
        dxw = pc[0] - pb[0]
        if dxe * dxw < 0 and abs(dxw) > 0.15:
            good.append((a, pa, pc))
    if verbose:
        print("[near] 双向回摆通过 %d" % len(good))

    if not good:
        print("!! 双向回摆全灭")
        return None
    if len(good) > 1:
        print("!! 多个候选同上（%d 个），需人工判定：" % len(good))
        for a, pa, pc in good:
            print("   %#x  (%.2f,%.2f,%.2f) -> (%.2f,%.2f,%.2f)"
                  % (a, pa[0], pa[1], pa[2], pc[0], pc[1], pc[2]))

    a = good[0][0]
    v = read3(rd, a)
    if not v:
        print("!! 连读不稳定")
        return None
    print("[near] self = %#x  pos=(%.2f,%.2f,%.2f)" % (a, v[0], v[1], v[2]))
    save(a, v)
    return a, v


def save(addr, pos):
    import json
    path = os.path.join(MODELS, "pos_field.json")
    d = {}
    if os.path.exists(path):
        try:
            d = json.load(open(path, encoding="utf-8"))
        except Exception:
            d = {}
    d["self_cur"] = int(addr)
    d["self_pos"] = [float(v) for v in pos]
    d["pid"] = pid()
    json.dump(d, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print("[near] 写入 %s  self=%#x" % (path, addr))


def check():
    import json
    path = os.path.join(MODELS, "pos_field.json")
    d = json.load(open(path, encoding="utf-8"))
    rd = nrtread.Reader()
    for k in ("self_cur", "opp_cur"):
        a = d.get(k)
        if not a:
            print(k, "N/A")
            continue
        v = read3(rd, int(a))
        print("%-9s %#x  %s" % (k, int(a), "N/A" if not v else
                                "(%.2f,%.2f,%.2f)" % v))


if __name__ == "__main__":
    if "--check" in sys.argv:
        check()
    elif "--self" in sys.argv or len(sys.argv) == 1:
        find_self()
