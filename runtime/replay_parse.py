# -*- coding: utf-8 -*-
"""replay_parse.py —— LocalRecord 录像 -> 结构化对局数据（离线，不玩游戏）

能力边界（2026-12-12 实测，见 docs/DEAD_ENDS.md P/Q 节）:
    能拿到：双方 uid / 主用忍者 id / 回合数 / 每回合帧数与时长 / 完整按键事件
            / 每侧每 6~7 帧一条的状态采样（帧号 + 状态码 + 16 位域）
    拿不到：逐帧 hp / CD / 坐标 —— 录像信息量只有 30 bit/帧，装不下状态

用法:
    py -u runtime/replay_parse.py --file C:\Temp\recs\_rec\2026_10_27T17_36_41
    py -u runtime/replay_parse.py --file <path> --json .tmp\_r.json
"""
import os, sys, json, argparse, collections
import replay_dec as RD
import rec_vkey as RV

FPS = 30.0

# 13 B 状态采样模板: [f%256][01][side][01][F3][03][b6][b7][01][40][00][b11][b12]
def _is13(b, i):
    return (b[i+1] == 1 and b[i+3] == 1 and b[i+4] == 0xF3 and b[i+5] == 3
            and b[i+8] == 1 and b[i+9] == 0x40 and b[i+10] == 0
            and b[i+2] in (1, 2))

def samples(body):
    """不重叠扫描 13 B 采样，返回 [(frame, side, code, seq, field16)]"""
    out = []; i = 0; n = len(body); used = bytearray(n)
    while i <= n - 13:
        if not any(used[i:i+13]) and _is13(body, i):
            for k in range(i, i+13): used[k] = 1
            out.append((body[i], body[i+2], body[i+6], body[i+7],
                        body[i+11] | (body[i+12] << 8)))
            i += 13
        else:
            i += 1
    # unwrap frame
    res = []; base = {1: 0, 2: 0}; prev = {1: -1, 2: -1}
    for (f, s, c, q, a) in out:
        if prev[s] >= 0 and f < prev[s] - 100: base[s] += 256
        prev[s] = f
        res.append({"frame": f + base[s], "side": s, "code": c, "seq": q, "field16": a})
    res.sort(key=lambda r: (r["frame"], r["side"]))
    return res, len(out) * 13

def _w(b):
    try: return RD.walk(b)
    except Exception: return []

def meta(path):
    raw = open(path, "rb").read()
    top = {f[0]: f for f in _w(raw)}
    out = {"file": os.path.basename(path), "bytes": len(raw)}
    if 5 in top and top[5][1] == 0: out["owner_uid"] = top[5][2]
    f2 = top.get(2, (0, 0, b""))[2]
    f1 = _w(f2)
    players = []
    if f1:
        for pb in _w(f1[0][2]):
            if pb[0] != 2: continue
            q = {}
            for f in _w(pb[2]): q.setdefault(f[0], f)
            if 4 not in q: continue
            q4 = {}
            for f in _w(q[4][2]): q4.setdefault(f[0], []).append(f)
            uid = q4[1][0][2] if 1 in q4 else None
            nin = []
            if 7 in q4:
                for nb in _w(q4[7][0][2]):
                    if nb[0] != 1: continue
                    nn = {}
                    for f in _w(nb[2]): nn[f[0]] = f
                    nin.append(nn[12][2] if 12 in nn else None)
            players.append({"uid": uid, "sig": q4[4][0][2] if 4 in q4 else None,
                            "ninjas": nin, "main_ninja": next((x for x in nin if x), None)})
    out["players"] = players
    # 版本串
    ver = []
    for s in raw.split(b"\x00"):
        try: t = s.decode("utf-8")
        except Exception: continue
        if 6 < len(t) < 80 and all(32 <= ord(c) < 127 for c in t): ver.append(t)
    out["strings"] = [v for v in ver if "1." in v or "pvp" in v][:6]
    return out

def parse(path):
    raw = open(path, "rb").read()
    top = {f[0]: f for f in _w(raw)}
    info = meta(path)
    rounds = []
    if 3 in top:
        for ri, rf in enumerate(_w(top[3][2])):
            if rf[0] != 1: continue
            fr = _w(rf[2])
            body = b""; nf = 0; ts = []
            for f in fr:
                if f[0] == 1: body = f[2]
                elif f[0] == 2: nf = f[2]
                elif f[0] == 6:
                    import struct
                    try: ts.append(struct.unpack("<f", f[2])[0])
                    except Exception: pass
            smp, used = samples(body)
            rounds.append({
                "round": len(rounds), "frames": nf,
                "seconds": round(nf / FPS, 1),
                "body_bytes": len(body),
                "samples": len(smp),
                "bytes_decoded_pct": round(100.0 * used / max(1, len(body)), 1),
                "ts_events": len(ts),
                "ts_span_s": round(ts[-1] - ts[0], 2) if len(ts) > 1 else 0,
                "sample_data": smp,
            })
    ev = []
    try:
        for (r, f, s, c, nm, st) in RV.press_events(path):
            ev.append({"round": r, "frame": f, "sec": round(s, 2), "code": c, "key": nm})
    except Exception:
        pass
    info["rounds"] = rounds
    info["press_events"] = ev
    info["totals"] = {
        "rounds": len(rounds),
        "frames": sum(r["frames"] for r in rounds),
        "minutes": round(sum(r["frames"] for r in rounds) / FPS / 60, 1),
        "press_events": len(ev),
        "samples": sum(r["samples"] for r in rounds),
    }
    return info

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", required=True)
    ap.add_argument("--json", default="")
    a = ap.parse_args()
    d = parse(a.file)
    if a.json:
        os.makedirs(os.path.dirname(os.path.abspath(a.json)), exist_ok=True)
        json.dump(d, open(a.json, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        print("写出", a.json)
    t = d["totals"]
    print("\n=== %s  (%d B) ===" % (d["file"], d["bytes"]))
    print("双方: ", [(p["uid"], p["main_ninja"]) for p in d["players"]])
    if d["strings"]: print("版本: ", d["strings"][:3])
    print("回合 %d / 总帧 %d / 时长 %.1f 分钟 / 按键 %d 次 / 状态采样 %d 条"
          % (t["rounds"], t["frames"], t["minutes"], t["press_events"], t["samples"]))
    for r in d["rounds"]:
        print("  r%d: %4d 帧 %5.1f s  采样%3d (解出%4.1f%% 字节)  时间戳事件%3d 跨度%5.1fs"
              % (r["round"], r["frames"], r["seconds"], r["samples"],
                 r["bytes_decoded_pct"], r["ts_events"], r["ts_span_s"]))
    print("\n前 12 条按键:")
    for e in d["press_events"][:12]:
        print("   r%d 帧%5d %6.2fs  %-12s (0x%02x)" % (e["round"], e["frame"], e["sec"], e["key"], e["code"]))
    print("\n前 12 条状态采样:")
    for s in d["rounds"][0]["sample_data"][:12]:
        print("   side%d 帧%5d code=%d field16=%5d" % (s["side"], s["frame"], s["code"], s["field16"]))

if __name__ == "__main__":
    main()
