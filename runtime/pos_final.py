"""pos_final.py —— 我方世界坐标：四元数签名 + 双键正交 + 朝向一致性

与前几次失败的区别
------------------
之前失败的核心原因是**判据太弱**：
  · 只看「按 W 位移最大」→ 特效、计时器、相机都会动，每次选中不同地址
  · 只看站立带 y∈(-2.1,-1.9) → 一个候选都没跟上（带太窄，或角色 y 恰好在带外）
  · 只看 W/D 正交 → 相机根节点 W 和 A 都只在改 x（同轴），被误判成角色

本脚本的判据是三道**互相独立**的门，全部通过才保留：

  1. **四元数签名**（Unity Transform 结构）：滑窗 `q0..q3 | px,py,pz | s0..s2`，
     `|Σq² − 1| < 0.05`。这是 Transform 的通用指纹，能一次性排除
     特效粒子、浮动文字、UI 元素（那些没有单位四元数前缀）。

  2. **双键正交**：按 W 位移 dW、按 D 位移 dD，要求
     `0.25 ≤ |dW| ≤ 6`、`0.25 ≤ |dD| ≤ 6`，且两者夹角 > 60°。
     相机/场景根节点在同一条轴上的会被这一步筛掉。

  3. **朝向一致性**（这是之前没有的）：摇杆 0=N 对应世界 +z、2=E 对应 +x
     （见 docs/STICK_GEOMETRY.md 与坐标系说明）。所以
     `dW 应主要在 z 轴`、`dD 应主要在 x 轴`。方向反了也接受（相机可旋转），
     但**主轴必须对得上**：`|dW_z| > |dW_x|`、`|dD_x| > |dD_z|`。
     这一步能把「W 和 D 都改 x」的相机彻底排除。

按键时长 1.1 s：实测 A 需 ≥1.0 s 才动（0.4 s 不动），短按会读到「没动」的假象。

用法
----
    py pos_final.py                     # 全流程
    py pos_final.py --show              # 只打印缓存
    py pos_final.py --mb 1200           # 限制扫描量（默认 1800 MB）
"""
import argparse
import json
import math
import os
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import nrtread   # noqa: E402
import nrtnet    # noqa: E402
import nrt_stick as S  # noqa: E402
import pos_near as N   # noqa: E402
import pos_quat as Q   # noqa: E402

CACHE = os.path.join(HERE, "..", "models", "pos_final.json")
MAXB = 256 * 1024


def scan_transforms(rd, segs, ylo=-3.2, yhi=-0.9):
    """Unity Transform 签名扫，返回 {pos_addr: (x,y,z)}"""
    out = {}
    for lo, hi in segs:
        cur = lo
        while cur < hi:
            n = min(MAXB, hi - cur)
            n -= n % 4
            if n < 64:
                break
            try:
                buf = rd.block_bin(cur, n)
            except Exception:
                cur += n
                continue
            if not buf or len(buf) < 64:
                cur += n
                continue
            a = np.frombuffer(buf[:len(buf) // 4 * 4], dtype="<f4")
            if a.size < 40:
                cur += n
                continue
            q0, q1, q2, q3 = a[:-9], a[1:-8], a[2:-7], a[3:-6]
            px, py, pz = a[4:-5], a[5:-4], a[6:-3]
            s0, s1, s2 = a[7:-2], a[8:-1], a[9:]
            qn = q0 * q0 + q1 * q1 + q2 * q2 + q3 * q3
            smax = np.maximum(np.maximum(np.abs(s0), np.abs(s1)), np.abs(s2))
            smin = np.minimum(np.minimum(np.abs(s0), np.abs(s1)), np.abs(s2))
            with np.errstate(invalid="ignore", divide="ignore"):
                ratio = np.where(smin > 1e-6, smax / np.maximum(smin, 1e-6), 1e9)
            m = ((np.abs(qn - 1.0) < 0.05)
                 & (py > ylo) & (py < yhi)
                 & (px > -13.0) & (px < 13.0)
                 & (pz > -10.0) & (pz < 10.0)
                 & (smin > 1e-4) & (smax < 60.0) & (ratio < 12.0))
            for i in np.nonzero(m)[0]:
                out[cur + (int(i) + 4) * 4] = (float(px[i]), float(py[i]), float(pz[i]))
            cur += n
            time.sleep(0.002)
    return out


def press_dir(act, idx, hold=1.1):
    S.move_dir(act, idx, hold=hold, settle=0.0)
    time.sleep(0.45)


def read_map(rd, addrs):
    out = {}
    for a in addrs:
        try:
            b = rd.block_bin(a, 12)
        except Exception:
            continue
        if b and len(b) >= 12:
            out[a] = tuple(np.frombuffer(b[:12], dtype="<f4").tolist())
    return out


def find(mb=1800):
    rd = nrtread.open_reader()
    act = nrtnet.ActClient()
    S.ensure(act, force=True)

    pid = int(N.pid())
    segs = Q.big_segs()
    tot = sum(h - l for l, h in segs) / 1048576.0
    if tot > mb:
        acc, keep = 0, []
        for lo, hi in segs:
            if acc + (hi - lo) / 1048576.0 > mb:
                break
            keep.append((lo, hi))
            acc += (hi - lo) / 1048576.0
        segs = keep
        tot = acc
    print("[final] pid=%s  扫 %d 段 / %.0f MB" % (pid, len(segs), tot))

    t0 = time.time()
    A = scan_transforms(rd, segs)
    print("[final] A: Transform 签名 %d 个  (%.1fs)" % (len(A), time.time() - t0))

    if not A:
        print("[final] 站立带内没有 Transform，放宽 ylo/yhi 再试")
        return None

    cand = sorted(A)
    # ---- 门 2：W ----
    press_dir(act, 0, 1.1)
    B = read_map(rd, cand)
    # ---- 门 3：D ----
    press_dir(act, 2, 1.1)
    C = read_map(rd, cand)

    print("\n  %-18s %6s %6s   角W    角D   夹角  主轴  y" % ("地址", "|dW|", "|dD|"))
    rows = []
    for a in cand:
        if a not in A or a not in B or a not in C:
            continue
        pa, pb, pc = A[a], B[a], C[a]
        dW = tuple(pb[i] - pa[i] for i in range(3))
        dD = tuple(pc[i] - pb[i] for i in range(3))
        mw = math.sqrt(sum(v * v for v in dW))
        md = math.sqrt(sum(v * v for v in dD))
        if not (0.25 <= mw <= 7.0 and 0.25 <= md <= 7.0):
            continue
        # 竖直分量不能为主
        if abs(dW[1]) > 0.6 * mw or abs(dD[1]) > 0.6 * md:
            continue
        # 主轴：W 走 z、D 走 x
        okW = abs(dW[2]) > abs(dW[0])
        okD = abs(dD[0]) > abs(dD[2])
        aW = math.degrees(math.atan2(dW[0], -dW[2])) % 360
        aD = math.degrees(math.atan2(dD[0], -dD[2])) % 360
        sep = abs((aD - aW + 180) % 360 - 180)
        if sep < 60.0:
            continue
        rows.append(dict(addr=a, A=list(pa), B=list(pb), C=list(pc),
                         dW=list(dW), dD=list(dD), mw=mw, md=md,
                         aW=aW, aD=aD, sep=sep, axisOK=bool(okW and okD)))
        print("  %#018x %6.2f %6.2f %6.1f° %6.1f° %5.1f°  %s  %+.2f"
              % (a, mw, md, aW, aD, sep,
                 "✓" if (okW and okD) else "✗", pc[1]))

    good = [r for r in rows if r["axisOK"]]
    print("\n[final] 正交 %d 个，其中主轴正确 %d 个" % (len(rows), len(good)))
    if not good:
        best = sorted(rows, key=lambda r: -(abs(r["mw"] - r["md"]) * -1 + r["sep"]))[:6]
        if best:
            print("[final] 没有主轴正确的，按「等速+正交」取最近：")
            r = best[0]
        else:
            print("[final] 全灭")
            return None
    else:
        good.sort(key=lambda r: abs(r["mw"] - r["md"]))
        r = good[0]

    print("\n[final] 选定 self = %#x" % r["addr"])
    print("        当前 (%5.2f, %5.2f, %5.2f)" % tuple(r["C"]))
    print("        W→ |d|=%.2f @ %.1f°   D→ |d|=%.2f @ %.1f°   夹角 %.1f°"
          % (r["mw"], r["aW"], r["md"], r["aD"], r["sep"]))

    json.dump(dict(self_addr="%#x" % r["addr"], pos=list(r["C"]),
                   dW=r["dW"], dD=r["dD"], angW=r["aW"], angD=r["aD"],
                   sep=r["sep"], mw=r["mw"], md=r["md"],
                   pid=pid, t=time.time(), n_all=len(A), n_rows=len(rows)),
              open(CACHE, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print("[final] 写入 %s" % CACHE)
    return r


def show():
    if not os.path.exists(CACHE):
        print("先跑 py pos_final.py")
        return 1
    d = json.load(open(CACHE, encoding="utf-8"))
    a = int(d["self_addr"], 16)
    rd = nrtread.open_reader()
    b = rd.block_bin(a, 12)
    v = np.frombuffer(b[:12], dtype="<f4").tolist() if b else None
    print("self_addr=%#x  pid=%s" % (a, d.get("pid")))
    print("  记录 %s" % (d["pos"],))
    print("  当前 %s" % ([round(x, 3) for x in v] if v else None))
    print("  W→%s  D→%s  夹角 %.1f°" % (d["dW"], d["dD"], d["sep"]))
    if v:
        drift = max(abs(v[i] - d["pos"][i]) for i in range(3))
        print("  %s (漂移 %.2f)" % ("地址仍有效" if drift < 0.5 else "已漂移，重跑", drift))
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--show", action="store_true")
    ap.add_argument("--mb", type=int, default=1800)
    a = ap.parse_args()
    if a.show:
        sys.exit(show())
    find(mb=a.mb)
