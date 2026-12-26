# -*- coding: utf-8 -*-
"""replay_dump.py —— 把 LocalRecord 整个目录离线批量转成结构化数据集（不连游戏）

用法:
    py -u runtime/replay_dump.py                       # 默认 C:\Temp\recs\_rec
    py -u runtime/replay_dump.py --src DIR --out DIR
产出:
    <out>/matches.jsonl    每行一场：元数据 + 回合统计（不含逐帧采样，体积小）
    <out>/actions/<file>.json  每场的完整按键事件 + 状态采样（体积大，按需）
    <out>/index.json       汇总统计
"""
import os, sys, json, argparse, collections, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import replay_parse as RP

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", default=r"C:\Temp\recs\_rec")
    ap.add_argument("--out", default=os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), ".cap", "replay_ds"))
    ap.add_argument("--full", action="store_true", help="也写逐帧采样大文件")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    if a.full: os.makedirs(os.path.join(a.out, "actions"), exist_ok=True)
    t0 = time.time()
    fs = [f for f in sorted(os.listdir(a.src)) if os.path.isfile(os.path.join(a.src, f))]
    ok = 0; bad = []; rows = []
    tot_frames = 0; tot_rounds = 0; tot_press = 0; tot_smp = 0
    for f in fs:
        try:
            d = RP.parse(os.path.join(a.src, f))
        except Exception as e:
            bad.append((f, repr(e)[:80])); continue
        if not d["rounds"]: bad.append((f, "no rounds")); continue
        ok += 1
        t = d["totals"]
        tot_frames += t["frames"]; tot_rounds += t["rounds"]
        tot_press += t["press_events"]; tot_smp += t["samples"]
        rows.append({
            "file": d["file"], "bytes": d["bytes"],
            "owner_uid": d.get("owner_uid"),
            "p1_uid": d["players"][0]["uid"] if d["players"] else None,
            "p2_uid": d["players"][1]["uid"] if len(d["players"]) > 1 else None,
            "p1_ninja": d["players"][0]["main_ninja"] if d["players"] else None,
            "p2_ninja": d["players"][1]["main_ninja"] if len(d["players"]) > 1 else None,
            "rounds": t["rounds"], "frames": t["frames"], "minutes": t["minutes"],
            "press": t["press_events"], "samples": t["samples"],
            "round_frames": [r["frames"] for r in d["rounds"]],
            "decoded_pct": round(sum(r["bytes_decoded_pct"] * r["body_bytes"] for r in d["rounds"])
                                 / max(1, sum(r["body_bytes"] for r in d["rounds"])), 1),
        })
        if a.full:
            json.dump(d, open(os.path.join(a.out, "actions", d["file"] + ".json"), "w",
                              encoding="utf-8"), ensure_ascii=False)
    with open(os.path.join(a.out, "matches.jsonl"), "w", encoding="utf-8") as fp:
        for r in rows: fp.write(json.dumps(r, ensure_ascii=False) + "\n")
    ninja = collections.Counter()
    for r in rows:
        for k in ("p1_ninja", "p2_ninja"):
            if r[k]: ninja[r[k]] += 1
    uid = collections.Counter()
    for r in rows:
        if r["owner_uid"]: uid[r["owner_uid"]] += 1
    idx = {
        "src": a.src, "parsed": ok, "failed": len(bad),
        "total_rounds": tot_rounds, "total_frames": tot_frames,
        "total_minutes": round(tot_frames / 30.0 / 60, 1),
        "total_press_events": tot_press, "total_state_samples": tot_smp,
        "top_ninjas": ninja.most_common(15),
        "top_uids": uid.most_common(6),
        "failed_files": bad[:20],
        "elapsed_s": round(time.time() - t0, 1),
    }
    json.dump(idx, open(os.path.join(a.out, "index.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    print(json.dumps({k: v for k, v in idx.items() if k != "failed_files"},
                     ensure_ascii=False, indent=1))
    if bad: print("失败 %d 个:" % len(bad), bad[:5])

if __name__ == "__main__":
    main()
