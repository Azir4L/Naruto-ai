"""回放播放期间探测：状态到底有没有变？

流程（单进程，独占 nrtread 串行连接）：
  1) 点「战报」→「精彩战报」→ 点第 N 条「观看」
  2) 每 1.5 s 采一拍：hp 表 (cur,max) ×2、坐标 ×2、屏幕 motion/std
  3) 打印每字段唯一值数 + 帧数

判据：hp 或 pos 唯一值 > 1 → 回放里能读状态（f1 解不解都值得继续）；
      全部恒定 → 回放不实例化 Fighter，录像路线必须靠离线解 f1。
"""
import argparse
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)


def st(R, np):
    a = R.grab()
    time.sleep(0.25)
    b = R.grab()
    return (round(float(np.abs(a.astype(np.float32) - b.astype(np.float32)).mean()), 2),
            round(float(a[864:1080, 896:1664].std()), 1))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--row", type=int, default=2, help="第几条精彩战报（0..3）")
    ap.add_argument("--n", type=int, default=25)
    ap.add_argument("--gap", type=float, default=1.5)
    ap.add_argument("--nav", action="store_true", help="先导航到精彩战报并点观看")
    a = ap.parse_args()

    import numpy as np
    import relaunch as R
    import nrtread as NR
    import htable as HT
    import pos_live as PM

    if a.nav:
        R.tap(227, 853)
        time.sleep(2.5)
        R.tap(339, 867)          # 精彩战报 tab
        time.sleep(2.5)
        R.tap(2213, 355 + 156 * a.row)
        print("[nav] 已点第 %d 条观看" % a.row)
        time.sleep(10.0)

    # ★ nrtread 是串行 accept：同一时刻只能有一个 Reader。
    #   pos_live.read() 内部会自己开 Reader → 绝对不能在它外面再持有一个。
    #   做法：每拍各自开、各自关，绝不并行。
    NR.reset_reader()
    sid = HT.load_side()
    PM.reload()
    import nrtread as _NR
    _r0 = _NR.Reader()
    _pid = _r0.pid()
    _r0.close()
    print("[probe] pid=%s  血量表 self=0x%x opp=0x%x"
          % (_pid, sid.get("self") or 0, sid.get("opp") or 0))

    rows = []
    for i in range(a.n):
        t0 = time.time()
        r = {"i": i}
        # --- 血量：自开自关 ---
        try:
            _rd = _NR.Reader()
            p = HT.read_pair(_rd)
            _rd.close()
            if p:
                r["hs"], r["ho"] = round(p[0], 6), round(p[1], 6)
                raw = p[2] if len(p) > 2 else None
                if raw:
                    r["raw"] = tuple(raw)
        except Exception as e:
            r["hpE"] = str(e)[:28]
            try:
                _rd.close()
            except Exception:
                pass
        # --- 坐标：pos_live 自己开连接 ---
        try:
            s = PM.read()
            if s:
                r["su"] = round(s[0][0], 3)
                r["sv"] = round((s[0][1] + s[0][2]) / 1.41421, 3)
                r["ou"] = round(s[1][0], 3)
        except Exception as e:
            r["posE"] = str(e)[:28]
        try:
            r["m"], r["s"] = st(R, np)
        except Exception:
            pass
        rows.append(r)
        print("  [%02d] %s" % (i, {k: v for k, v in r.items() if k != "i"}))
        dt = time.time() - t0
        time.sleep(max(0.0, a.gap - dt))

    print("\n[probe] 唯一值统计：")
    alive = False
    for k in ("hs", "ho", "raw", "su", "sv", "ou"):
        vals = [r[k] for r in rows if k in r]
        if not vals:
            print("  %-4s 无数据" % k)
            continue
        u = len(set(map(str, vals)))
        alive = alive or u > 1
        print("  %-4s n=%-3d 唯一=%-3d %s" % (k, len(vals), u, "← 在变" if u > 1 else "恒定"))
    ms = [r["m"] for r in rows if "m" in r]
    if ms:
        print("  motion max=%.2f  mean=%.2f" % (max(ms), sum(ms) / len(ms)))
    print("\n[probe] 结论：%s" % ("★ 回放里有活状态" if alive else "回放里状态恒定（无 Fighter 实例）"))


if __name__ == "__main__":
    main()
