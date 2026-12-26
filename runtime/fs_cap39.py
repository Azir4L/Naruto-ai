"""官方 FighterState 全量逐帧采集器（按 char_id 归组，不预设配对）。

设计决定（2026-11-07）：
  `proto_pair3` 试图在采集时就把 self/opp 配好，但实测证明这会让「地址漂移」
  直接变成「采不到」——活对象的消息起点每帧平移几字节，一旦按固定地址跟丢就
  整个循环空转。**改成每拍全量重扫、把全部 good 候选原样落盘，配对交给离线。**

每行一条 (addr, 35 个标量 + 嵌套计数)，带 `t` 与 `ep`。
`fs_causal.py` 已用 hp 因果验证过：同一 char_id 的 hp 会在掉血时真的变。

用法：
    py fs_cap39.py --dur 300 --hz 2.5
"""
import sys, os, time, json, argparse
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import nrtread as NR
import proto_find as PF
import proto_fast as FX
import proto_pair3 as P3
import relaunch as R

SCALARS = FX.SCALARS
NESTED = FX.NESTED


def one_tick(rd, sch, segs):
    """返回 [(addr, dict)]，只保留 good() 通过的候选。"""
    out = []
    for a, b, mb in segs:
        try:
            buf = P3._read_seg(rd, a, b)
        except Exception as e:
            print("[cap] 段 0x%x 读失败 %s" % (a, e), flush=True)
            continue
        for s in FX.msg_starts(buf, a, limit=3000):
            d, k = P3._dec_at(buf, a, s, sch)
            if P3.good(d):
                out.append((s, d))
    return out


def flat(addr, d, t, ep):
    rec = {"t": round(t, 4), "ep": ep, "addr": "0x%x" % addr, "nf": len(d)}
    for k in SCALARS:
        v = d.get(k)
        if isinstance(v, (list, tuple)):
            v = P3._scalar(v)
        rec[k] = v if isinstance(v, (int, float)) else None
    for k in NESTED:
        v = d.get(k)
        rec["n_" + k] = len(v) if isinstance(v, list) else (1 if v else 0)
    return rec


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dur", type=float, default=300.0)
    ap.add_argument("--hz", type=float, default=2.5)
    ap.add_argument("--wait", type=float, default=0.0, help="先等这么多秒（等你点出战）")
    ap.add_argument("--ep", type=int, default=0)
    ap.add_argument("--out", default="")
    a = ap.parse_args()

    sch = PF.load_schema()
    segs = FX.segs_hot(rd := NR.Reader(), strict=True)
    print("[cap] 热段 %.0f MB" % sum(s[2] for s in segs), flush=True)

    if a.wait > 0:
        print("[cap] 等 %.0f s 让你点出战" % a.wait, flush=True)
        time.sleep(a.wait)

    out = a.out or os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "..", "models", "nn",
        "fsc_%s.jsonl" % time.strftime("%H%M%S"))
    os.makedirs(os.path.dirname(out), exist_ok=True)
    print("[cap] 输出 %s" % out, flush=True)

    t0 = time.time()
    n_tick = n_rec = 0
    cid_seen = {}
    f = open(out, "w", encoding="utf-8")
    try:
        while time.time() - t0 < a.dur:
            ts = time.time()
            rows = one_tick(rd, sch, segs)
            for addr, d in rows:
                cid = d.get("char_id")
                if isinstance(cid, (list, tuple)):
                    cid = cid[0] if cid else None
                cid_seen[cid] = cid_seen.get(cid, 0) + 1
                f.write(json.dumps(flat(addr, d, ts - t0, a.ep), ensure_ascii=False) + "\n")
                n_rec += 1
            n_tick += 1
            f.flush()
            # 每 10 拍打一行：hp 有几种不同值（判「数据是不是活的」）
            if n_tick % 10 == 0:
                print("[cap] 第 %d 拍  %.0fs  记录 %d  candidate %d"
                      % (n_tick, time.time() - t0, n_rec, len(rows)), flush=True)
            dt = time.time() - ts
            time.sleep(max(0.0, 1.0 / max(0.3, a.hz) - dt))
    finally:
        f.close()
        rd.close()

    print("\n[cap] 完成：%d 拍 / %d 条 / %.0fs" % (n_tick, n_rec, time.time() - t0), flush=True)
    print("[cap] char_id 分布 %s" % json.dumps(
        {str(k): v for k, v in sorted(cid_seen.items(), key=lambda x: -x[1])[:15]},
        ensure_ascii=False), flush=True)
    return 0 if n_rec else 1


if __name__ == "__main__":
    sys.exit(main())
