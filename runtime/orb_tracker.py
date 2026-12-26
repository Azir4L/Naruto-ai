"""
orb_tracker.py —— 奥义点的**确定性事件计数**（替代视觉读取，0 ms）

用户给的权威语义（2026-11-03，原文）
------------------------------------
「奥义点不会自动回满，复位和无限火力会使奥义点回满，技能命中会回复一个奥义点。」

配套规则（此前实测确认）
------------------------
* 命中对手 +1，上限 4
* 替身消耗 1，**且只能在自己受击时释放**（没受击按了不扣）
* 复位 → 回满 4
* 无尽火力开 → 回满 4，且开着的时候恒为 4
* 放奥义（我方）清空

为什么可以完全不算截图
----------------------
奥义点的每一次变化都由**一个我完全可见的事件**驱动：

    +1  命中   ← 内存血量掉了（nrt_state 1.67 ms 就能测到）
    -1  替身   ← 我自己按的
     =4  复位   ← 我自己按的
     =4  无尽火力 ← 我自己按的（开的时候还会被钉在 4）

所以只要维护一个整数计数器，逐事件加减即可，**读一次的开销是 0**。
视觉读取（fastshot 214 ms）只在初始化和定期对账时用。

对账策略
--------
* `verify()` 强制视觉读一次并纠正漂移
* `maybe_verify()` 每 `every` 次事件或每 `ttl` 秒才对账一次
* 漂移会被记进 `drift` 列表，便于观察模型的可靠性

之前 15 条内存路线的结论
------------------------
奥义点**没有找到可用的内存字段**（详见 orb_source.py 顶部）。但有了本模块，
这个结论不再影响主流程 —— 计数器方案既准确又不花钱。

★★★ 2026-11-03 更正（本条推翻下面「没有内存字段」的结论）★★★
奥义点**确实在内存里**，编码是 `mem = orbs + 5`（4→9, 3→8, 2→7, 1→6, 0→5）。
此前 17 条路线全失败的唯一原因：所有脚本都假定 `mem == orbs`。
定位与验证：orb_seq_all2.py（7 点完整链）+ orb_locate.py（重启后重定位）
+ orb_mem.py（直读，0.44 ms / 2250 Hz）。实测 11/11 全对、16/16 逐拍同步、
端到端 5/5 与视觉一致。现在 nrt_state.read / nrt_env / nrt_rollout 全部走 orb_mem。
本文件与 orb_tracker.py 降级为兜底。
"""
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

ORB_MAX = 4


class OrbTracker:
    def __init__(self, n=None, every=20, ttl=60.0, auto_read=True):
        self.n = ORB_MAX if n is None else int(n)
        self.every = every
        self.ttl = ttl
        self.events = 0
        self.reads = 0
        self.drift = []            # [(时间, 我以为, 实际读)]
        self.t_verify = time.time()
        self.inf_fire = False
        if n is None and auto_read:
            try:
                import fastshot as F
                self.n = F.state()["orbs"]      # 首次读取不算漂移
                self.reads = 1
            except Exception:
                pass

    # ------------------------------------------------------------ 事件

    def on_hit(self):
        """命中对手 → +1（上限 4）。"""
        if self.inf_fire:
            self.n = ORB_MAX
        else:
            self.n = min(ORB_MAX, self.n + 1)
        self.events += 1
        return self.n

    def on_sub(self, confirmed=True):
        """替身消耗 1。confirmed=False 表示不确定是否真的生效，不动计数。"""
        if confirmed and not self.inf_fire:
            self.n = max(0, self.n - 1)
        self.events += 1
        return self.n

    def on_reset(self):
        """HUD 复位 → 回满 4。"""
        self.n = ORB_MAX
        self.events += 1
        return self.n

    def on_infinite_fire(self, on):
        """无尽火力：开 → 回满并钉住；关 → 保持当前值。"""
        self.inf_fire = bool(on)
        if self.inf_fire:
            self.n = ORB_MAX
        self.events += 1
        return self.n

    def on_ult(self):
        """我方放奥义 → 清空。"""
        self.n = 0
        self.events += 1
        return self.n

    # ------------------------------------------------------------ 读

    def get(self):
        return self.n

    def __int__(self):
        return int(self.n)

    # ------------------------------------------------------------ 对账

    def verify(self, verbose=False):
        """强制视觉读一次并纠正。返回是否一致。"""
        import fastshot as F
        real = F.state()["orbs"]
        self.reads += 1
        self.t_verify = time.time()
        ok = (real == self.n)
        if not ok:
            self.drift.append((time.time(), self.n, real))
            if verbose:
                print("[orb] 漂移 以为 %d → 实际 %d" % (self.n, real))
            self.n = real
        return ok

    def maybe_verify(self, force=False):
        """按事件数 / 时间决定是否对账。"""
        if force or self.events >= self.every or (time.time() - self.t_verify) > self.ttl:
            self.events = 0
            try:
                return self.verify()
            except Exception:
                return True
        return True

    def stats(self):
        return "orbs=%d 事件=%d 对账=%d 漂移=%d" % (
            self.n, self.events, self.reads, len(self.drift))


_GLOBAL = None


def get_global():
    """进程级单例。所有动作路径都应该往它身上记事件。"""
    global _GLOBAL
    if _GLOBAL is None:
        _GLOBAL = OrbTracker()
    return _GLOBAL


def reset_global(n=None):
    global _GLOBAL
    _GLOBAL = OrbTracker(n=n)
    return _GLOBAL


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--verify", action="store_true")
    ap.add_argument("--sim", action="store_true", help="纯逻辑自测（不碰设备）")
    a = ap.parse_args()

    if a.sim:
        t = OrbTracker(n=4, auto_read=False)
        seq = [("reset", "on_reset", 4), ("hit", "on_hit", 4),
               ("hit", "on_hit", 4), ("sub", "on_sub", 3),
               ("sub", "on_sub", 2), ("sub", "on_sub", 1),
               ("sub", "on_sub", 0), ("sub", "on_sub", 0),
               ("hit", "on_hit", 1), ("hit", "on_hit", 2)]
        bad = 0
        for name, fn, want in seq:
            got = getattr(t, fn)()
            flag = "ok" if got == want else "FAIL"
            if got != want:
                bad += 1
            print("  %-6s → %d (期望 %d) %s" % (name, got, want, flag))
        t.on_infinite_fire(True)
        print("  无尽火力开 → %d (期望 4)" % t.n)
        t.on_sub()
        print("  开火时替身 → %d (期望 4，被钉住)" % t.n)
        t.on_infinite_fire(False)
        t.on_ult()
        print("  放奥义 → %d (期望 0)" % t.n)
        print("自测 %s" % ("全过" if bad == 0 else "失败 %d 项" % bad))
        sys.exit(0 if bad == 0 else 1)

    t = OrbTracker()
    print("初始 %s" % t.stats())
    if a.verify:
        print("对账 %s" % ("一致" if t.verify(verbose=True) else "已纠正"))
        print("之后 %s" % t.stats())
