# -*- coding: utf-8 -*-
"""零扫描重建 models/transform.json —— 取代 prog/locate2.py 的 2180 MB / 105 s。

═══ 为什么需要这个 ═══
`prog/locate2.py` 靠「sig9 形态指纹全 rw 段扫」找坐标结构：
    2180 MB / 80~106 s，game 有被腾讯 TP 判死的风险（实测同一台机崩过 5 次）。
但 `addr_live.ensure()` 在**缓存路径**上能做到零扫描（`how=PM.m_mainPlayer`）：
    从 PlayerModel.m_mainPlayer 拿 self.actor，从 playerList 拿 opp.actor。
既然 actor 在手，它的 tf 就在 `actor + ACTOR_TF(0x50)`（`diag_actor.py` 已逐槽验证：
扫 actor 的 0x00..0x400，只有 0x50 一个槽 == tf）。

═══ 与历史口径对齐 ═══
- `self_t / opp_t` = `tf + TF_SIG_OFF(0x20)`（sig9 结构从 tf 的 TF_DISPLAY 开始），
  与 `locate2.py` 写出的格式逐位一致，`pos_live._src_tf` 认 `probe="dd_sig9"`。
- `self_pos / opp_pos` = **[x, z]**（两元素，不含高度）。历史口径见 `prog/calib_yz.py`：
  `(slot0, slot1, slot2) = (x, 离地高度, 纵深)`，且地面时 y == z。
- 位置结构是 **Q32.32 + stride 16**：8 字节值 + 8 字节 flag(==1)。
  按 stride 8 读会把 flag 当成下一个坐标（曾把 y 读成 2.3e-10）。

═══ 成本 ═══
0 MB / 5~15 ms（只读 3~6 个指针 + 9 个槽），比 locate2.py 快 7000 倍，崩溃风险为零。
"""
import io
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import addr_live as A

MODELS = os.path.join(os.path.dirname(HERE), "models")
OUT = os.path.join(MODELS, "transform.json")

TF_SIG_OFF = 0x20      # = A.TF_SIG_OFF (TF_DISPLAY)
ACTOR_TF = 0x50        # = A.ACTOR_TF
TF_POS = 0x80          # = A.TF_POS
TF_OWNER = 0x10        # = A.TF_OWNER（tf → actor 反指针）
POS_MAX = 40.0         # = transform.py 的值域守卫
Q = 4294967296.0


def _q32(pid, addr):
    """读 Q32.32。★ 绝不能把 0 当「读失败」—— 站在地面时 y 的原始值就是 0，
    早期版本 `if not v: return None` 把地面帧全判成读不到（flags 明明全 1）。"""
    v = A.q64(pid, addr)
    if v is None:
        return None
    return (v >> 32) + ((v & 0xFFFFFFFF) / Q)


def tf_of(pid, actor):
    """actor → tf，四道自证。返回 (tf, why)。自证失败返回 (None, 原因)。"""
    if not actor:
        return None, "没有 actor"
    tf = A.q64(pid, actor + ACTOR_TF)
    if not tf:
        return None, "actor+0x50 读到 0"
    if A.kname(pid, tf) != "KHTransform":
        return None, "tf 的 klass 不是 KHTransform（%r）" % (A.kname(pid, tf),)
    if A.q64(pid, tf + TF_OWNER) != actor:
        return None, "tf+0x10 反指针不自证"
    if A.q64(pid, actor + ACTOR_TF) != tf:
        return None, "actor+0x50 二次读不一致"
    return tf, ""


def slots(pid, tf):
    """读 (x, h, z) 三个槽（stride 16），返回 (vals, flags_ok)。"""
    vals, ok = [], True
    for i in range(3):
        v = _q32(pid, tf + TF_POS + 16 * i)
        f = A.q64(pid, tf + TF_POS + 16 * i + 8)
        if v is None:
            return None, False
        vals.append(v)
        if f != 1:
            ok = False
    return tuple(vals), ok


def build(pid=None, verbose=True):
    """返回与 transform.json 同构的 dict；失败返回 {"ok": False, "why": ...}。"""
    pid = int(pid or A.pid())
    st = A.ensure(verbose=False)
    how = st.get("how")
    sa = (st.get("self") or {}).get("actor")
    oa = (st.get("opp") or {}).get("actor")
    if verbose:
        print("[ensure] how=%s self=%s opp=%s"
              % (how, (st.get("self") or {}).get("resID"),
                 (st.get("opp") or {}).get("resID")))
    tf_s, w1 = tf_of(pid, sa)
    tf_o, w2 = tf_of(pid, oa)
    if not tf_s or not tf_o:
        return {"ok": False, "why": "自证失败 self=%r opp=%r" % (w1, w2),
                "pid": pid, "ensure_how": how}
    vs, f1 = slots(pid, tf_s)
    vo, f2 = slots(pid, tf_o)
    if not vs or not vo:
        return {"ok": False, "why": "位置读不到", "pid": pid}
    bad = [v for v in list(vs) + list(vo) if abs(v) > POS_MAX]
    if bad:
        return {"ok": False, "why": "位置越界 %r" % (bad,), "pid": pid}
    d = {
        "ok": True,
        "pid": pid,
        "probe": "dd_sig9",
        "self_t": "0x%x" % (tf_s + TF_SIG_OFF),
        "opp_t": "0x%x" % (tf_o + TF_SIG_OFF),
        "self_tf": "0x%x" % tf_s,
        "opp_tf": "0x%x" % tf_o,
        "self_pos": [round(vs[0], 4), round(vs[2], 4)],
        "opp_pos": [round(vo[0], 4), round(vo[2], 4)],
        "self_h": round(vs[1], 4),
        "opp_h": round(vo[1], 4),
        "flags_ok": bool(f1 and f2),
        "ensure_how": how,
        "how": "tf_from_actor(零扫描)",
        "ts": time.time(),
    }
    if verbose:
        print("[tf] self=%#x opp=%#x  pos self=%r opp=%r  dist=%.4f  flags_ok=%s"
              % (tf_s, tf_o, d["self_pos"], d["opp_pos"],
                 ((d["self_pos"][0] - d["opp_pos"][0]) ** 2 +
                  (d["self_pos"][1] - d["opp_pos"][1]) ** 2) ** 0.5,
                 d["flags_ok"]))
    return d


def write(d=None):
    d = d or build()
    if not d.get("ok"):
        print("[tf_quick] 不写盘：%s" % d.get("why"))
        return None
    payload = {k: v for k, v in d.items() if k != "ok"}
    io.open(OUT, "w", encoding="utf-8", newline="\n").write(
        json.dumps(payload, ensure_ascii=False, indent=2))
    print("[tf_quick] written %s" % OUT)
    return payload


def verify(pid=None):
    """缓存自证：pid 相符 + tf 反指针 + 位置值域。0 MB。"""
    pid = int(pid or A.pid())
    try:
        t = json.load(io.open(OUT, encoding="utf-8"))
    except Exception as e:
        return {"ok": False, "why": "读不到缓存（%s）" % (e,)}
    if int(t.get("pid") or 0) != pid:
        return {"ok": False, "why": "缓存 pid=%r ≠ 当前 %d" % (t.get("pid"), pid)}
    for side in ("self", "opp"):
        tf = t.get("%s_tf" % side)
        if not tf:
            return {"ok": False, "why": "缓存缺 %s_tf" % side}
        tf = int(tf, 16)
        if A.kname(pid, tf) != "KHTransform":
            return {"ok": False, "why": "%s_tf 已不是 KHTransform" % side}
        v, fo = slots(pid, tf)
        if not v or not fo:
            return {"ok": False, "why": "%s 槽读取失败/flags 不齐" % side}
        if any(abs(x) > POS_MAX for x in v):
            return {"ok": False, "why": "%s 位置越界 %r" % (side, v)}
    return {"ok": True, "pid": pid, "how": "tf_quick(缓存自证)", "cache": t}


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--verify", action="store_true")
    a = ap.parse_args()
    t0 = time.time()
    if a.verify:
        r = verify()
        print("[verify] %s" % json.dumps(r, ensure_ascii=False, default=str)[:400])
        print("[cost] %.1f ms" % ((time.time() - t0) * 1000.0))
        return 0 if r.get("ok") else 1
    d = build()
    if a.write:
        write(d)
    print("[cost] %.1f ms" % ((time.time() - t0) * 1000.0))
    return 0 if d.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
