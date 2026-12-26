# -*- coding: utf-8 -*-
"""hb_live.py —— 判定框 + 血量 + 奥义点 的**单一**采样进程（供 monitor.py 读文件）

════════════════════════════════════════════════════════════════════════
为什么必须只有一个进程碰设备（2026-11-16 实测定案）
════════════════════════════════════════════════════════════════════════
设备侧 `nrtread` 是**串行 accept**（`serve(c); close(c);`，见 `device/nrtread.c`）。
`hb_live.py` 常驻占住 9703 之后，任何第三方调用 `nrt_state.read()` /
`hp_fast.verify_cache()` / `pos_live.read()` 都会在队列里干等到超时：

```
py -c "import hp_fast as HF; HF.verify_cache()"     ← hb_live 在跑时：永远不返回
py -c "import nrt_state as S; S.read(validate=False)" ← 同上，挂 180 s 后被 kill
```
这**不是**脚本逻辑问题，是通道拓扑问题：串行 accept + 多客户端 = 后面的全部饿死。

所以本进程升级为「唯一设备读者」：
  · 读坐标（tf → actor → motion → 帧号）
  · 按框表合成判定框（atk / hurt）
  · **顺带读血量两张表**（`hp_side.json` 缓存，`verify_cache` 级自证）
  · **顺带读奥义点**（`orb_field.json` 缓存，`orb_mem._pick`）

一个 JSON 同时给面板四种数据：`self/opp` 的框、`hp`、`orbs`。
`monitor.py` 依旧**零设备连接**，只读这个文件。

════════════════════════════════════════════════════════════════════════
输出格式（`models/live_hitbox.json`）
════════════════════════════════════════════════════════════════════════
    {
      "t": 1794551234.5, "pid": 6682, "ok": true, "hz": 15.2, "dist": 2.38,
      "self": {"resID":"90421","clip":"skill_B_1","frame":9,"key":9,
               "dir":-1,"pos":[-1.003,0.0,-2.699],
               "atk":[[cx,ch,cz,sx,sh,sz], ...], "hurt":[[...],[...],[...]]},
      "opp":  {...},
      "hit": {"s2o": true, "o2s": false},
      "gap": {"s2o": -0.12, "o2s": null},
      "vol": {"s2o": 0.83, "o2s": 0.0},
      "hp":  {"ok": true, "self_cur": 3105960, "self_max": 3105960,
              "opp_cur": 2595193, "opp_max": 3105960,
              "self_ratio": 1.0, "opp_ratio": 0.8359,
              "src": "hp_fast(缓存自证)", "err": null},
      "orbs": {"ok": true, "self": 4, "src": "orb_mem", "err": null}
    }

框 6 分量 = (中心x, 中心h, 中心z, 全长x, 全长h, 全长z)，全部**世界坐标**。

════════════════════════════════════════════════════════════════════════
用法
════════════════════════════════════════════════════════════════════════
    py hb_live.py                  # 15 Hz 常驻
    py hb_live.py --hz 20 --once   # 只写一次
    py hb_live.py --print          # 同时往终端打一行摘要
    py hb_live.py --no-hp          # 跳过血量/奥义（调试用）
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import addr_live as A     # noqa: E402
import actor_live as AL   # noqa: E402
import box_live as B      # noqa: E402
import hit_live as H      # noqa: E402

OUT = os.path.join(HERE, "..", "models", "live_hitbox.json")


def _pack(boxes):
    """[(cx,cy,cz,sx,sy,sz)] → 四舍五入后的嵌套列表。"""
    return [[round(v, 4) for v in b] for b in boxes]


# ══════════════════════════════════════════════════════════════════════
# 血量与奥义点：**在本进程内**读，不另起客户端抢 socket
# ══════════════════════════════════════════════════════════════════════
_C = {"hp": None, "orb": None, "pid": None}


def _load_caches(pid):
    """载入血量 / 奥义点地址（pid 变了就重载）。

    ★★★ 2026-12-08 修（本轮真 bug）：原来这里**只看 hp_side.json**。
    实测 models/hp_side.json 还停在 `pid=20094`（11-17 的旧会话），而
    当前游戏是 `pid=11750` —— 读那两条地址全是毒值 → `读数含 None` →
    hb_live 打 `hp 0.000/0.000`，面板上双方血条恒为 0。
    而同一时刻 models/hp_field.json 的 pid 正是 11750，两条地址读出来
    `cur=3105960 max=3105960`（满血、自证通过）—— 真值一直在，只是
    这份代码没去用它。

    现在的优先级（都是「pid 必须对得上」才用）：
      1. hp_field.json（nrt_state.py --locate 写的，权威）
      2. hp_side.json （旧的技能探针写法，仅当 pid 匹配时兜底）
    两份都对不上 → hp=None，面板显示「—」而不是 0.000 这种假数。
    """
    if _C["pid"] == pid and _C["hp"] is not None:
        return
    _C["pid"] = pid
    import hp_fast as _HF

    def _from_field():
        d = json.load(open(os.path.join(HERE, "..", "models", "hp_field.json"),
                           encoding="utf-8"))
        if int(d.get("pid") or 0) != int(pid):
            return None
        sc, oc = int(d["self_cur"]), int(d["opp_cur"])
        if not (sc > 0x1000 and oc > 0x1000):
            return None
        return (sc - _HF.OFF_CUR, oc - _HF.OFF_CUR)

    def _from_side():
        d = json.load(open(os.path.join(HERE, "..", "models", "hp_side.json"),
                           encoding="utf-8"))
        if int(d.get("pid") or 0) != int(pid):
            return None
        return (int(d["self"]), int(d["opp"]))

    _C["hp"] = None
    for _f in (_from_field, _from_side):
        try:
            v = _f()
        except Exception:
            v = None
        if v:
            _C["hp"] = v
            _C["hp_src"] = _f.__name__.strip("_")
            break
    try:
        d = json.load(open(os.path.join(HERE, "..", "models", "orb_field.json"),
                          encoding="utf-8"))
        _C["orb"] = [int(x, 16) for x in d.get("addrs", [])]
    except Exception:
        _C["orb"] = None


def _hp_orbs(pid):
    """**一次**批量读出血量 4 个字段 + 奥义点若干槽。

    ★ 为什么合成一次调用：`addr_live` 的连接 key 是全局状态
      （`hit_live` 的道具线程会 `use_conn("item")` 切到 9704），
      分两次读就可能跨连接、跨线程，白等一轮。合成一次 = 一次往返。

    返回 (hp_dict, orbs_dict)。
    """
    import hp_fast as HF
    import orb_mem as OM
    _load_caches(pid)
    hp_d = {"ok": False, "src": None, "err": "hp_side.json 读不到"}
    ob_d = {"ok": False, "self": None, "src": "orb_mem", "err": "orb_field.json 读不到"}

    addrs, parts = [], []
    a_self = a_opp = None
    if _C["hp"]:
        a_self, a_opp = _C["hp"]
        parts.append(("hps", [a_self + HF.OFF_CUR, a_self + HF.OFF_MAX]))
        parts.append(("hpo", [a_opp + HF.OFF_CUR, a_opp + HF.OFF_MAX]))
        addrs += parts[-2][1] + parts[-1][1]
    orb_i = -1
    if _C["orb"]:
        orb_i = len(addrs)
        addrs += list(_C["orb"])

    if not addrs:
        return hp_d, ob_d

    try:
        v = A._fast_read_i32(pid, addrs)
        if not v or len(v) != len(addrs):
            v = [A.i32(pid, x) for x in addrs]
    except Exception as e:
        _C["hp"] = _C["orb"] = None
        hp_d["err"] = ob_d["err"] = str(e)[:60]
        return hp_d, ob_d

    # ★ 2026-12-10：原来这里是一句 `if any(x is None for x in v)` 把 hp 和 orb **一起**判死。
    #    实测后果：orb_field.json 的地址是按旧 pid 扫的（换了进程号就全部读回 -0x7BADBAD 毒值
    #    → None），于是血量明明读得通也被连坐成 "读数含 None"，面板上血量整块空掉。
    #    hp 与 orb 是两套独立地址，必须分开判。
    hp_none = (_C["hp"] is not None) and any(x is None for x in v[:4])
    if _C["hp"] is not None and hp_none:
        hp_d["err"] = "血量地址读数含 None（orb 段的不算）"
    # 注意：_C["hp"] 为 None 时 addrs 里只有 orb 那几个地址，v[0:4] 不属于血量，
    # 所以这里必须是 "有 hp 且没读坏" 才解析，不能写成 "hp 为空 或 没读坏"。
    if _C["hp"] is not None and not hp_none:
        sc, sm, oc, om = v[0], v[1], v[2], v[3]
        # 结构自证：max 必须等于 HP_FULL，cur 落在 [0,max]
        if sm == HF.HP_FULL and om == HF.HP_FULL and 0 <= sc <= sm and 0 <= oc <= om:
            hp_d = {"ok": True, "src": "hp_fast(批量读)", "err": None,
                    "self_cur": sc, "self_max": sm,
                    "opp_cur": oc, "opp_max": om,
                    "self_ratio": round(sc / sm, 4) if sm else None,
                    "opp_ratio": round(oc / om, 4) if om else None}
        else:
            hp_d = {"ok": False, "src": "hp_fast(批量读)",
                    "err": "自证失败 max=%r/%r cur=%r/%r" % (sm, om, sc, oc),
                    "self_cur": sc, "self_max": sm,
                    "opp_cur": oc, "opp_max": om,
                    "self_ratio": None, "opp_ratio": None}
            _C["hp"] = None         # 地址失效 → 下次重载（不重扫）

    if orb_i >= 0:
        for x in v[orb_i:]:
            # ★ 2026-12-10 修：旧 pid 的 orb 地址读回毒值会被转成 None，
            #   直接比较就抛 "'<=' not supported between 'int' and 'NoneType'"
            #   → 整拍失败 → hb_live 那一路彻底停更（面板位置/血量/判定框全冻结）。
            if x is None:
                continue
            if OM.OFFSET <= x <= OM.OFFSET + OM.ORB_MAX:
                ob_d = {"ok": True, "self": int(x) - OM.OFFSET,
                        "src": "orb_mem", "err": None}
                break
        else:
            ob_d = {"ok": False, "self": None, "src": "orb_mem",
                    "err": "四槽都不在 [%d,%d]"
                           % (OM.OFFSET, OM.OFFSET + OM.ORB_MAX)}
            _C["orb"] = None
    return hp_d, ob_d


def snapshot(st, cc, with_hp=True):
    """算一拍，返回可直接落盘的 dict。"""
    r = H.read(st, clips_cache=cc)
    s, o = r["self"], r["opp"]

    def side(b):
        if not b.get("ok"):
            return {"ok": False, "why": b.get("why"), "resID": b.get("resID"),
                    "clip": b.get("clip"), "frame": b.get("frame"),
                    "atk": [], "hurt": []}
        return {"ok": True, "resID": b.get("resID"),
                "clip": b.get("clip"), "frame": b.get("frame"),
                "key": b.get("key"), "event": b.get("event"),
                "dir": b.get("dir"),
                "pos": [round(v, 4) for v in (b.get("pos") or (0, 0, 0))],
                "atk": _pack(b["atk"]),
                "hurt": _pack(b["hurt"]),
                "hit_frame": bool(b.get("hit_frame"))}

    out = {"t": round(time.time(), 3), "pid": r.get("pid"),
           "ok": bool(r.get("ok")), "dist": r.get("dist"),
           "self": side(s), "opp": side(o),
           "hit": r["hit"], "gap": r["gap"], "vol": r["vol"],
           "gxyz": r.get("gxyz") or {},
           "zsp": r.get("zsp") or {},
           "ghold": r.get("ghold") or {},
           "zst": r.get("zst") or {},
           "items": r.get("items") or [],
           "item_hit": r.get("item_hit") or {},
           "why": r.get("why") or []}

    if with_hp and out["pid"]:
        hp_d, ob_d = _hp_orbs(int(out["pid"]))
        out["hp"] = hp_d
        out["orbs"] = ob_d
    return out


def _conn_port(key):
    """key -> nrtread 端口（与 nrtread.py:46 _KEY_PORT 同一张表）。"""
    try:
        import nrtread as _NR
        return "tcp:%d" % _NR.key_port(key)
    except Exception:
        return {"default": 9703, "item": 9704, "carve": 9705}.get(key, "?")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--hz", type=float, default=15.0)
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--print", dest="pr", action="store_true")
    ap.add_argument("--no-hp", dest="hp", action="store_false", default=True)
    # 2026-11-16: 通道选择。autoplay 采集期间 9703 被它独占，hb_live 若还连 9703
    # 就会跟主循环抢同一条 socket（nrtread 服务端是阻塞式串行 accept），两边都慢。
    # carve=9705 是设备侧第三条 nrtread，只读判定框用的那几个地址，与采集并存。
    # 端口映射见 runtime/nrtread.py:46 _KEY_PORT。
    ap.add_argument("--conn", default="default",
                    choices=("default", "item", "carve"),
                    help="nrtread 通道: default=9703 / item=9704 / carve=9705")
    a = ap.parse_args()

    # 必须在 A.ensure() 之前切：addr_live 的 Reader 与连接 key 都是 thread-local
    # (addr_live.py:1611 _TLS / :1637 _RD)，use_conn 只影响当前线程。ensure 与
    # 每次读都在本线程跑，切一次就够；hit_live 的道具线程在它自己线程里切 item
    # (hit_live.py:446)，不会改本线程 key（已实测验证）。
    if a.conn != "default":
        A.use_conn(a.conn)
        print("[hb] nrtread 通道 = %s (%s)" % (a.conn, _conn_port(a.conn)), flush=True)

    try:
        st = A.ensure(verbose=True)
    except A.NotInBattle as e:
        print("[hb] 未进战斗：%s" % e)
        return 1

    cc = {}
    dt = 1.0 / a.hz
    n = 0
    t_start = time.time()

    while True:
        try:
            snap = snapshot(st, cc, with_hp=a.hp)
        except Exception as e:
            print("[hb] 采样失败：%s" % e)
            time.sleep(0.5)
            continue
        n += 1
        el = max(1e-6, time.time() - t_start)
        snap["hz"] = round(n / el, 1)

        # 2026-11-16: os.replace 在 Windows 上会被**读者持有句柄**顶掉 ——
        # CPython 的 open() 走 msvcrt，共享模式是 DENYNO(读/写)，不含
        # FILE_SHARE_DELETE，所以读者只要还开着文件，MoveFileEx 就抛
        # WinError 5。面板改成 100 ms 轮询后每秒读 ~15 次，撞车概率不高但
        # 一定有（实测 .cap/hb_live_carve.log 里连续两条）。读者只持句柄
        # 亚毫秒级，所以短重试几十次即可，不必放弃这一拍。
        tmp = OUT + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(snap, f, ensure_ascii=False)
            for _k in range(20):
                try:
                    os.replace(tmp, OUT)
                    break
                except PermissionError:
                    time.sleep(0.0015)
            else:
                print("[hb] 写文件被占用，跳过这一拍", flush=True)
        except Exception as e:
            print("[hb] 写文件失败：%s" % e)

        if a.pr:
            s, o = snap["self"], snap["opp"]
            hp = snap.get("hp") or {}
            ob = snap.get("orbs") or {}
            print("[%5.1fHz] 我 %s/%s atk=%d hurt=%d | 敌 %s/%s atk=%d hurt=%d | "
                  "s2o=%s dist=%s | hp %.3f/%.3f orbs=%s"
                  % (snap["hz"], s.get("clip"), s.get("frame"),
                     len(s["atk"]), len(s["hurt"]),
                     o.get("clip"), o.get("frame"),
                     len(o["atk"]), len(o["hurt"]),
                     snap["hit"]["s2o"], snap["dist"],
                     hp.get("self_ratio") or 0.0, hp.get("opp_ratio") or 0.0,
                     ob.get("self")), flush=True)

        if a.once:
            break
        time.sleep(dt)

    print("[hb] 停止（%d 拍 / %.1f s = %.1f Hz）" % (n, time.time() - t_start, n / el))
    return 0


if __name__ == "__main__":
    sys.exit(main() or 0)
