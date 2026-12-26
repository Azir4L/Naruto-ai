#!/usr/bin/env python
"""fixpanel.py —— 一键把面板的四个数据源重建到当前进程（2026-11-04 重写）。

为什么要重写
------------
1. **设备侧 `nrtread` 的 accept 是串行的**（`serve(c); close(c);`）。任何模块自己
   `Reader()` 都会多占一条连接，其它连接全在队列里干等到 20 s 超时 —— 表现就是
   「pos timed out / htable None / orb 先慢后对」。现在全部走 `nrtread.open_reader()`。
2. **`nrt_state.find_max_copies()` 走 `nrthunt --exact`（fork + adb），一次 ~40 s**，
   面板每帧都调它就会把整个循环拖死。血量改用 `models/hp_side.json` 的固定地址 +
   `read_i32` 快路径；只有地址失效时才做一次慢定位。
3. 奥义点 `orb_mem.get()` 在缓存 pid 不匹配时会触发 `locate()`（2 分钟），
   所以先验活再决定要不要重定位。

用法
----
    py fixpanel.py --check     只自检，不改任何东西
    py fixpanel.py             全部检查 + 失效的重建
    py fixpanel.py --pos       只修坐标
    py fixpanel.py --hp --orb  只修指定的
"""
import os
import sys
import time
import json
import argparse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

MODELS = os.path.join(HERE, "..", "models")


def _addr(v):
    return int(v, 16) if isinstance(v, str) else int(v)


def _jload(name):
    try:
        return json.load(open(os.path.join(MODELS, name), encoding="utf-8"))
    except Exception:
        return {}


def pid_now():
    import relaunch as R
    return int(R.pid())


# ------------------------------------------------------------------ 坐标

def check_pos(verbose=True):
    import pos_live as PM
    t0 = time.time()
    st = PM.read_dash()
    dt = time.time() - t0
    ok, why = PM.sane({"self": st["self"], "opp": st["opp"]})
    if verbose:
        print("[pos] %.1f ms  self=%s opp=%s d=%.3f  %s"
              % (dt * 1000, st["self"], st["opp"], st["dist"],
                 "OK" if ok else "BAD " + why))
    return ok, st


def fix_pos(verbose=True):
    """重标定坐标源。

    ★ 2026-11-09 重写：默认走 `transform.calibrate()`（~4 s）。
    旧的「撞墙法 + 召唤裁决」要 3 分钟、且**前提是错的**（它在找 float32 副本，
    而真坐标是 `KHTransform.m_position` 的 Q32.32 定点，见 `docs/COORD_Q32.md`）。
    现在只需要按 `AI_Active` 把两个 `KHPlayerActor` 认出来 → 顺 `+0x050` 拿
    `KHTransform` → 写 `models/transform.json`，敌我双方都是真值。
    `NRT_POS_SRC=legacy` 可强制回退旧的撞墙法（只在 transform 链彻底坏掉时用）。
    """
    if os.environ.get("NRT_POS_SRC", "transform") != "legacy":
        import transform as TF
        if verbose:
            print("[pos] transform 标定中（按 AI_Active 认 actor，约 4 s）…")
        d = None
        try:
            d = TF.calibrate()
        except Exception as e:
            if verbose:
                print("[pos] transform 标定异常：%s" % e)
        if d and d.get("self_t") and d.get("opp_t"):
            import nrtread
            import pos_live as PM
            nrtread.reset_reader()
            PM.refresh_pid()
            PM.reload()
            if verbose:
                print("[pos] self_t=%s opp_t=%s" % (d["self_t"], d["opp_t"]))
            return True
        if verbose:
            print("[pos] transform 标定失败，回退撞墙法")

    import pos_rebuild as PR
    if verbose:
        print("[pos] 重建中（撞墙法 + 召唤裁决，约 3 分钟）…")
    self_a = PR.find_self()
    if not self_a:
        print("[pos] 撞墙失败")
        return False
    PR.press_reset()
    PR.open_panel()
    PR.summon()
    hits = PR.scan_shell(self_a)
    opp_a = PR.adjudicate(self_a, hits) if hits else 0
    if not opp_a:
        print("[pos] 敌方裁决失败")
        return False
    PR.save(self_a, opp_a)
    import nrtread
    import pos_live as PM
    nrtread.reset_reader()
    PM.refresh_pid()
    # ★ 2026-11-04 修：save() 写盘了，但 pos_live 的模块级 SELF_ADDR/OPP_ADDR
    # 还是本进程启动时读到的旧值，所以紧接着的 check_pos 会再报 FAIL——
    # 那是**读的自己内存里的旧地址**，不是写盘失败。必须重载。
    PM.reload()
    return True


# ------------------------------------------------------------------ 血量

def check_hp(verbose=True):
    """用 hp_side.json 的地址直接读 cur/max，验证是否仍是当前进程的有效表。"""
    import nrt_state as S
    d = _jload("hp_side.json")
    if not d or "self" not in d:
        if verbose:
            print("[hp] 没有 hp_side.json")
        return False, None
    rd = S.reader()
    try:
        s_base, o_base = int(d["self"]), int(d["opp"])
        v = rd.read_i32([s_base + 0x18, s_base + 0x20, o_base + 0x18, o_base + 0x20])
        s_cur, s_max, o_cur, o_max = v
        # 上界必须卡住：陈旧地址常读出 1.29e8 这类指针值，只比 >1e5 会误判 OK。
        ok = (0 < s_max < 20000000 and 0 < o_max < 20000000
              and 0 <= s_cur <= s_max and 0 <= o_cur <= o_max)
        if verbose:
            print("[hp] self %d/%d (%.4f)  opp %d/%d (%.4f)  %s   (缓存 pid=%s 现在=%s)"
                  % (s_cur, s_max, s_cur / max(s_max, 1), o_cur, o_max,
                     o_cur / max(o_max, 1), "OK" if ok else "BAD",
                     d.get("pid"), S._pid_int()))
        return ok, (s_cur / s_max if ok else None, o_cur / o_max if ok else None)
    except Exception as e:
        if verbose:
            print("[hp] 读失败 %s" % e)
        return False, None


def fix_hp(verbose=True):
    """走 htable.probe()：找所有满血副本 → 指纹筛 → 放技能制造分化 → 定 self/opp。"""
    import htable as HT
    if verbose:
        print("[hp] htable --probe（约 40 s，会放一发技能）…")
    try:
        HT.probe(verbose=verbose)
        return True
    except SystemExit as e:
        print("[hp] %s" % e)
        return False


# ------------------------------------------------------------------ 奥义点

def check_orb(verbose=True):
    import nrt_state as S
    import orb_mem as OM
    d = _jload("orb_field.json")
    addrs = [_addr(a) for a in d.get("addrs", [])]
    if not addrs:
        if verbose:
            print("[orb] 没有 orb_field.json")
        return False
    try:
        v = S.reader().read_i32(addrs[:1])[0]
        ok = OM.OFFSET <= v <= OM.OFFSET + OM.ORB_MAX
        if verbose:
            print("[orb] 0x%x = %d -> orbs %d  %s"
                  % (addrs[0], v, v - OM.OFFSET, "OK" if ok else "BAD"))
        return ok
    except Exception as e:
        if verbose:
            print("[orb] 读失败 %s" % e)
        return False


def fix_orb(verbose=True):
    import orb_mem as OM
    if verbose:
        print("[orb] 重定位（约 2 分钟，会用面板降点）…")
    return bool(OM.locate(verbose=verbose))


# ------------------------------------------------------------------ CD

def check_cd(verbose=True):
    d = _jload("cd_field.json")
    if verbose:
        print("[cd] 缓存 %s" % {k: d.get(k) for k in list(d)[:5]})
    return bool(d)


# ------------------------------------------------------------------ main

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--pos", action="store_true")
    ap.add_argument("--hp", action="store_true")
    ap.add_argument("--orb", action="store_true")
    ap.add_argument("--cd", action="store_true")
    ap.add_argument("--all", action="store_true")
    a = ap.parse_args()
    picked = {k for k in ("pos", "hp", "orb", "cd") if getattr(a, k)}
    want = picked or {"pos", "hp", "orb", "cd"}

    print("[fix] pid=%s  check=%s  want=%s" % (pid_now(), a.check, sorted(want)))
    res = {}

    if "hp" in want:
        ok, _ = check_hp()
        if not ok and not a.check:
            ok = fix_hp() and check_hp()[0]
        res["hp"] = bool(ok)

    if "orb" in want:
        ok = check_orb()
        if not ok and not a.check:
            ok = fix_orb() and check_orb()
        res["orb"] = bool(ok)

    if "pos" in want:
        ok, _ = check_pos()
        if not ok and not a.check:
            ok = fix_pos() and check_pos()[0]
        res["pos"] = bool(ok)

    if "cd" in want:
        res["cd"] = check_cd()

    print("\n[fix] 结果 " + "  ".join("%s=%s" % (k, "OK" if v else "FAIL")
                                      for k, v in res.items()))
    return 0 if all(res.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
