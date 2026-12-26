# -*- coding: utf-8 -*-
"""从 models/box_tables/boxes_<resID>.json 重算 models/ninja_feat.json。

口径（2026-12-13 04:4x 用 235 个已知 resID 反解验证，逐字段完全对上）：
  n_clip    = 顶层 list 长度（该忍者的 clip 数）
  n_atk     = 至少有一帧 attack_size 非零的 clip 数
  reach_*   = 先算每个「有攻击框的 clip」的打击距离 = max over 帧(-pos.x + size.x/2)
              （局部前方 = −x；pos 是盒子中心、size 是全长 ⇒ 远端 = pos + size/2）
              再在该 clip 序列上取分位：
                reach_med = v[round((n-1)*0.5)]
                reach_p90 = v[round((n-1)*0.9)]
                reach_max = v[-1]
  grab_n    = clip 名里含 catch / grab 的个数
  dash_n    = clip 名里含 run 的个数（run2 也算）
box=null 是 carve 缺口（该帧没数据），不等于「关框」；attack_size 全零才是关框。
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
BT = os.path.join(ROOT, "models", "box_tables")
OUT = os.path.join(ROOT, "models", "ninja_feat.json")


def _reach(box):
    s = box.get("attack_size") or {}
    sx = float(s.get("x") or 0.0); sy = float(s.get("y") or 0.0); sz = float(s.get("z") or 0.0)
    if max(abs(sx), abs(sy), abs(sz)) < 1e-9:
        return None                      # 存在但关框
    p = box.get("attack_pos") or {}
    px = float(p.get("x") or 0.0)
    return -px + sx / 2.0                # 局部前方 = -x


def _pick(v, p):
    if not v:
        return 0.0
    i = int(round((len(v) - 1) * p))
    return float(v[max(0, min(len(v) - 1, i))])


def feat_of_table(clips):
    clip_max = []
    n_atk = 0
    for c in clips or []:
        mx = None
        for f in (c.get("frames") or []):
            b = f.get("box")
            if not b:
                continue
            r = _reach(b)
            if r is None:
                continue
            mx = r if mx is None else max(mx, r)
        if mx is not None:
            clip_max.append(mx)
            n_atk += 1
    names = [str(c.get("name") or "") for c in (clips or [])]
    v = sorted(clip_max)
    return {
        "n_clip": len(clips or []),
        "n_atk": n_atk,
        "reach_med": round(_pick(v, 0.5), 3),
        "reach_p90": round(_pick(v, 0.9), 3),
        "reach_max": round(v[-1], 3) if v else 0.0,
        "dash_n": sum(1 for n in names if "run" in n.lower()),
        # grab 的取材口径（2026-12-13 04:5x 用 326 个 resID 反解确认）：
        # 除 catch/grab 外还要数中文拼音 zhuaqu —— 90106_p 的 grab_n 在原表里是 4，
        # 而它只有 catch 1 个 + attack4_zhuaqu / zhuaqu 1 / zhuaqu 2 三个 = 4。
        "grab_n": sum(1 for n in names
                      if ("catch" in n.lower() or "grab" in n.lower() or "zhuaqu" in n.lower())),
    }


def main(argv):
    dry = "--dry-run" in argv
    old = {}
    if os.path.exists(OUT):
        try:
            old = json.load(open(OUT, encoding="utf-8"))
        except Exception:
            old = {}
    files = sorted(f for f in os.listdir(BT) if f.startswith("boxes_") and f.endswith(".json"))
    out = {}
    bad = []
    added = 0
    changed = 0
    for fn in files:
        rid = fn[len("boxes_"):-len(".json")]
        try:
            clips = json.load(open(os.path.join(BT, fn), encoding="utf-8"))
        except Exception as e:
            bad.append((rid, str(e)[:60]))
            continue
        if not isinstance(clips, list):
            bad.append((rid, "not a list"))
            continue
        f = feat_of_table(clips)
        out[rid] = f
        if rid not in old:
            added += 1
        elif old.get(rid) != f:
            changed += 1
    # 老表里有、box_tables 里没有的 resID（例如 _p 变体只有表无 box）：保留原值，别丢
    kept = 0
    for rid, f in old.items():
        if rid not in out:
            out[rid] = f
            kept += 1
    with_reach = sum(1 for r in out.values() if (r.get("reach_med") or 0) > 0)
    print("[ninja_feat] box_tables=%d  old=%d  new_total=%d  added=%d  changed=%d  kept_from_old=%d  with_reach=%d  bad=%d"
          % (len(files), len(old), len(out), added, changed, kept, with_reach, len(bad)))
    for rid, why in bad[:8]:
        print("  skip %s: %s" % (rid, why))
    if dry:
        print("[dry-run] 不写文件")
        return 0
    json.dump(out, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, sort_keys=True, indent=0)
    print("[ninja_feat] written ->", OUT)
    for rid in ("90464", "90524", "90106", "90106_p"):
        print("  %-8s %s" % (rid, out.get(rid)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
