"""
orb_source.py —— 奥义点读取的唯一入口（视觉，带缓存 + 事件驱动）

结论（2026-11-03 定稿，勿再重复尝试）
=====================================
奥义点**没有可用的内存字段**。遍历过的路线（全部失败，别再走）：

1. fighter 表 ±0x1000 差分（4→3）                          → 0 命中
2. fighter 表 ±0x2000 / 0x8000 段内差分                    → 只看到血量字段
3. fighter 表前 0x800 的 40+ 指针全部解引用后 diff          → 只有时间戳 float
4. 全 rw 段 Lua TValue 签名 `v==4 && next==0`              → 56543 → 2 → 假
5. 全 rw 段 int32∈{3,4} → 敌方归零静态差分                 → 面板按钮当时无效
6. 全 rw 段值集合 {3,4,7,15} 三趟定值                      → 200 万候选，替身阶段崩
7. fighter 段「小整数三趟」差分                            → 1298 变化，20 个回到 A，全不对应
8. 多轮 4→3→4 单射验证                                     → 无一地址与视觉亮点数一一对应
9. **非对齐多字宽扫描**（int8/int16/int32 × 4 种对齐）      → 4→3→4 剩 2 个，值是巧合
10. **4 布尔位模式** `[1,1,1,1]→[1,1,1,0]`                 → A 趟 75230 命中，B 趟 0
11. **字节级四趟** `A==C & B==D & A!=B`                    → 674 簇，全是渲染缓冲
12. **字节级四趟 + 计数器物理约束**（|Δ|==1、min<=4）      → 130 簇，成片 04>03 渲染数据
13. **阶梯验证 4→3→2→1→0**                                 → 判据 A 0 个；判据 B 1080 个噪声
14. **充能计时器判据**（单调爬升 float32）                  → 2 个，实测恒为 0.0025
15. **回充窗口内的快速两趟 + 回充验证**                     → 1 个，实测恒为 4

为什么不再挖内存（15 条路线全灭的原因，已由用户纠正）
--------------------------------------------------
本模块原先记的「奥义点会自动回充（12.2 s）」是**错的**。
用户 m11629 纠正：**奥义点不会自动回满；是「无尽火力」开着才会一直补满。**
实测复核：
  * 无尽火力关 → 静置 22.7 s，orbs 恒为 3（没有任何自动回充）
  * 无尽火力开 → 2.16 s 内 3 → 4（确定性、可控）

这条纠正说明：以前所有三趟/四趟差分（A=4→B=3→C=4）在「无法力开」的条件下
本该成立，但实际测试时**无尽火力始终开着**，C 趟自然拿不到 3，只有噪声能通过。
不过补做干净的三趟（`orb_inffire.py`，由无尽火力驱动）和「命中 +1」两趟
（`orb_hit.py`，无面板污染）后，int32 3→4 仍然只筛出 1 个假候选
（`0x7da6fb10b2b8`，邻居是随机字节，多轮跟踪不同步）。
→ 结论不变：**没有可用的内存字段**，但根因已从「自动回充」修正为
   「奥义点不在 fighter 段/不在 Lua 数值槽里」，并且**不再有任何理由去查内存**。

真正的解法：`orb_tracker.OrbTracker`
------------------------------------
奥义点的每一次变化都由一个**我完全可见的事件**驱动：
  +1 命中（内存血量掉了，1.67 ms 就能测到）
  -1 替身（我自己按的）
   =4 复位 / 无尽火力（我自己开的）
   =0 放奥义
所以维护一个整数计数器即可，**开销 0 ms**。视觉读取（214 ms）只在初始化和
定期对账时使用。这个方案已在 `nrt_env.py` 里接线，状态读取从 214 ms → 1.25 ms。

本模块（OrbSource）保留作为**对账用**的视觉读数器。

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

import fastshot as F

ORB_Y0, ORB_Y1 = 1322, 1386
CACHE_TTL = 6.0          # 秒；超过这个时间且无事件才重读


class OrbSource:
    """奥义点的统一读取器：带缓存、带脏标记、带事件触发。"""

    def __init__(self, ttl=CACHE_TTL):
        self.ttl = ttl
        self.n = None
        self.detail = None
        self.hp = (1.0, 1.0)
        self.t = 0.0
        self.reads = 0

    # ---------------------------------------------------------------- 读

    def force(self):
        """真的去读一次（214 ms）。同时把血条一起读回来，避免重复截图。"""
        hp_b, orb_b = F.grab_blocks()
        self.n, self.detail = F.orbs_from(orb_b, detail=True)
        self.hp = F.hp_from(hp_b)
        self.reads += 1
        self.t = time.time()
        return self.n

    def get(self, dirty=False):
        """取值。dirty=True 表示「刚发生过可能改变奥义点的事件」，强制重读。"""
        if dirty or self.n is None or (time.time() - self.t) > self.ttl:
            return self.force()
        return self.n

    def state(self, dirty=False):
        """一次拿到 (hp_self, hp_opp, orbs)。"""
        if dirty or self.n is None or (time.time() - self.t) > self.ttl:
            self.force()
        return self.hp[0], self.hp[1], self.n

    def inval(self):
        """标记过期（下次 get 会重读），不立即付 214 ms。"""
        self.t = 0.0

    # ---------------------------------------------------------------- 事件钩子

    def on_self_hp_changed(self):
        """血量变了 = 命中或被命中，奥义点可能 +1/-1。"""
        self.inval()

    def on_sub_pressed(self):
        """按了替身，必然 -1。"""
        self.inval()

    def on_reset(self):
        """复位 = 回满。"""
        self.t = 0.0


_DEFAULT = None


def get(dirty=False):
    global _DEFAULT
    if _DEFAULT is None:
        _DEFAULT = OrbSource()
    return _DEFAULT.get(dirty)


def stats(src=None):
    s = src or _DEFAULT
    if s is None:
        return "未使用"
    return "读取 %d 次 / 缓存 %.1fs" % (s.reads, s.ttl)


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--loop", type=int, default=10)
    a = ap.parse_args()
    src = OrbSource()
    t0 = time.time()
    for i in range(a.loop):
        n = src.get(dirty=(i % 5 == 0))
        print("%2d  orbs=%d  累计读 %d 次  用时 %.1fs" % (i, n, src.reads, time.time() - t0))
        time.sleep(0.5)
    print(stats())
