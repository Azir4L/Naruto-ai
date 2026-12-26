#!/usr/bin/env python
"""pos_freeze.py —— 用「静止逐位不变」找角色坐标。

为什么换判据
------------
前面所有方法都在找「移动时会变的 float 三元组」，结果每次都被特效/粒子轨迹污染
（实测 nrtunity --diff 唯一命中点是 7.44,-2.73,-2.73 这类特效常量）。
但角色有一个特效没有的性质：**完全静止时坐标逐位不变**，而特效总在抖。

所以判据倒过来：
    1. 连拍两张（相隔 0.35 s，期间不发任何动作）→ 只留「逐位完全相同」的三元组；
    2. 再走一步 → 只留「x 变了」的那几个；
    3. 回到原位方向再走 → x 必须反向。

在 nrtunity --scan 的 10 万个候选里先做 1，候选会从十万掉到个位数量级，
之后只用 nrtread 直接回读那几条，一次几毫秒，不需要再扫堆。

用法
----
    py pos_freeze.py --find            # 找 self 候选
    py pos_freeze.py --find --opp      # 找 opp 候选（用「改变敌人位置」当事件）
    py pos_freeze.py --check           # 只打印已知地址的当前值
"""
import os
import sys
import json
import time
import argparse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

CACHE = os.path.join(HERE, "..", "models", "pos_freeze.json")
GROUND = (-3.5, -1.6)
X_RANGE = (-10.0, 10.0)
Z_RANGE = (-8.0, 8.0)


def snap(pid):
    """nrtunity --scan → {addr: (x,y,z)}，只留地面带 + 合理范围。"""
    import pos_mem as PM
    out = {}
    for t in PM._scan_transforms(pid, limit=400000):
        p = t.get("pos") or t.get("p")
        if not p or len(p) < 3:
            continue
        x, y, z = float(p[0]), float(p[1]), float(p[2])
        if not (GROUND[0] <= y <= GROUND[1]):
            continue
        if not (X_RANGE[0] <= x <= X_RANGE[1] and Z_RANGE[0] <= z <= Z_RANGE[1]):
            continue
        out[t["addr"]] = (x, y, z)
    return out


def stable(a, b, eps=0.02):
    """静止判据。

    不能用「逐位相等」：实测角色 idle 时坐标仍在做亚像素级平滑（这正是不停朝
    目标插值的结果），逐位相等会把角色本体一起筛掉 —— 853 个幸存者全是静态场景物，
    走一步 x 变化 0 个。改成 |Δ| <= eps（0.02 身位）就够了，
    特效/粒子在 0.35 s 内的抖动远大于这个量级。
    """
    out = []
    for k in set(a) & set(b):
        p0, p1 = a[k], b[k]
        if (abs(p1[0] - p0[0]) <= eps and abs(p1[1] - p0[1]) <= eps
                and abs(p1[2] - p0[2]) <= eps):
            out.append(k)
    return out


def mv(act, idx, s=0.85):
    act.send("move %d" % idx)
    time.sleep(s)
    act.send("release")
    time.sleep(0.45)


def find(pid, opp=False, verbose=True):
    from nrtnet import ActClient
    import relaunch as R
    act = ActClient()

    R.tap(1024, 88)          # 复位：拉回基准站位
    time.sleep(1.6)
    # ⚠ 复位后角色站 x≈+7.7，贴着 +x 板边，朝 E 走会被墙夹住（实测 0 个候选）。
    #    先按 W 退两步到场地中间，再开始做回摆测试。
    mv(act, 6)
    mv(act, 6)

    A = snap(pid)
    time.sleep(0.35)
    B = snap(pid)
    still = stable(A, B)
    if verbose:
        print("[freeze] 快照 %d / %d  静止逐位不变 %d 个" % (len(A), len(B), len(still)))

    if opp:
        import panel as P
        P.summon_enemy()      # 把敌人传送到我身边
        time.sleep(0.9)
        C = snap(pid)
        near = []
        for k in still:
            if k not in C:
                continue
            p0, p1 = A[k], C[k]
            mv_len = ((p1[0] - p0[0]) ** 2 + (p1[2] - p0[2]) ** 2) ** 0.5
            if mv_len > 0.8:                    # 传送 = 大位移
                near.append((k, p0, p1, mv_len))
        near.sort(key=lambda t: -t[3])
        if verbose:
            print("[freeze] opp 候选（静止 + 被传送过）%d 个" % len(near))
            for k, p0, p1, d in near[:10]:
                print("   %s  (%0.2f,%0.2f,%0.2f) -> (%0.2f,%0.2f,%0.2f)  d=%.2f"
                      % (k, p0[0], p0[1], p0[2], p1[0], p1[1], p1[2], d))
        return {"opp": [(k, p0, p1, d) for k, p0, p1, d in near[:6]]}

    # ---- self：走 E 再走 W ----
    mv(act, 2)
    C = snap(pid)
    dxE = {k: (C[k][0] - A[k][0]) for k in still if k in C}
    movers = [k for k, d in dxE.items() if abs(d) > 0.05]
    if verbose:
        print("[freeze] 走 E 后 x 变化的 %d 个" % len(movers))

    mv(act, 6)
    D = snap(pid)
    good = []
    for k in movers:
        if k not in D:
            continue
        dE = C[k][0] - A[k][0]
        dW = D[k][0] - C[k][0]
        if dE * dW >= 0:
            continue
        if abs(D[k][1] - A[k][1]) > 0.6:
            continue
        if abs(D[k][2] - A[k][2]) > 2.0:
            continue
        good.append((k, A[k], C[k], D[k], dE, dW))
    if verbose:
        print("[freeze] 双向回摆通过 %d 个" % len(good))
        for k, a, c, d, e, w in good[:8]:
            print("   %s  A(%0.2f,%0.2f,%0.2f) E(%0.2f) W(%0.2f)"
                  % (k, a[0], a[1], a[2], e, w))
    return {"self": [(k, a, c, d, e, w) for k, a, c, d, e, w in good[:8]]}


def save(res):
    os.makedirs(os.path.dirname(CACHE), exist_ok=True)
    old = {}
    if os.path.exists(CACHE):
        try:
            old = json.load(open(CACHE, encoding="utf-8"))
        except Exception:
            old = {}
    old.update(res)
    json.dump(old, open(CACHE, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("[freeze] 写入 %s" % CACHE)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--find", action="store_true")
    ap.add_argument("--opp", action="store_true")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()

    import nrt_state as S
    pid = S._pid_int()
    if not pid:
        print("!! 游戏不在前台")
        return
    print("[freeze] pid=%d" % pid)

    if a.check:
        if not os.path.exists(CACHE):
            print("!! 还没有缓存")
            return
        d = json.load(open(CACHE, encoding="utf-8"))
        rd = S.reader()
        rd.set_pid(pid)
        for side in ("self", "opp"):
            for row in d.get(side, [])[:4]:
                addr = row[0]
                try:
                    buf, _ = rd.read_block(int(addr, 16), 12)
                    x, y, z = __import__("struct").unpack("<3f", buf)
                    print("  %-4s %s  (%0.2f, %0.2f, %0.2f)" % (side, addr, x, y, z))
                except Exception as e:
                    print("  %-4s %s  读失败 %s" % (side, addr, str(e)[:40]))
        return

    if a.find:
        save(find(pid, opp=a.opp))


if __name__ == "__main__":
    main()
