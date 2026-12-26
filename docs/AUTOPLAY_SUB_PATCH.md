# autoplay.py 替身乐观记账补丁（P0，diff 草案）

> 本文只给 diff 与证据。**runtime/autoplay.py 一个字都没改**（采集在跑，它不在 bugfixer 的写范围）。
> 打补丁的方式、验证脚本、已知缺口都写在下面，落地由 lead/runner 决定。
> 生成器：`.tmp/mk_sub_patch.py`（7 个片段 `.tmp/sp1.py`..`.tmp/sp6.py`），diff 文件 `.tmp/sub_patch.diff`。

## 0. 一句话结论

`runtime/autoplay.py:2678` 那条注释是假的：

```python
self._sub_cd_at = now      # 乐观记账；失败时下面会被 orbs 判定纠正
```

**没有任何代码读 orbs 差分去纠正它。** 全仓 grep `_sub_ok` 只有 `runtime/autoplay.py:1420` 一处初始化
（`self._sub_ok = 0  # 成功替身几次（orbs 掉了 1）`），从未被读写第二次。
后果：替身键按一下，不管游戏侧有没有真的触发，`COOLDOWN["sub"] = 15.0`
（`runtime/autoplay.py:456`）都会生效 —— 于是**一次无效按压 = 白等 15 秒**。

实测依据（lead）：h51e_on 那一局 8 次 sub 里 7 次 orbs 没扣，全是无效按压，每一次都把 CD 推到 15 s 后。
观察侧确认 orbs 是真读不是缓存：`runtime/orb_mem.py:49` `TTL = 0.0`、:218-220 的缓存分支永不命中。

## 1. 证据链（全部为未改动 autoplay.py 的当前行号）

| 事实 | 位置 |
|---|---|
| 假注释本体 | `runtime/autoplay.py:2678` |
| `_sub_ok` 全仓唯一出现处（只初始化） | `runtime/autoplay.py:1420` |
| `_sub_cd_at` 语义注释「上次**成功**替身的墙钟时刻」 | `runtime/autoplay.py:1422` |
| 「替身成功判定：orbs 掉了 1」这条注释许诺的判定不存在 | `runtime/autoplay.py:258-259` |
| 闸门三条件（**没有 dist**） | `runtime/autoplay.py:2670-2672` |
| CD 常量 `"sub": 15.0` | `runtime/autoplay.py:456` |
| `note_skill("sub")` 在**按下那一刻**就记（失败也算采到） | `runtime/autoplay.py:2675` |
| `SUB_RANGE_S = 5.8` / `SUB_RANGE_BY_RANK` | `runtime/autoplay.py:255` / `:258` |
| ★ 这两个名字**全仓零引用**（只有定义处命中） | grep `SUB_RANGE_S`\|`SUB_RANGE_BY_RANK` → 2 行 |
| 后摇分支会覆盖 `self.why` | `runtime/autoplay.py:2663-2667` |
| `act_once` = `_act_once_raw` → `_lock_gate` → `_stick_move` | `runtime/autoplay.py:2459` |
| `_act_once_raw` 定义、`me, them = st["self"], st["opp"]` | `runtime/autoplay.py:2610` / `:2614` |
| action_mask 的替身窗口是 **1.2 s**（与 0.45 不同口径） | `runtime/nrt_env.py:595-597` |
| hp_sanity 调用点 `n=2`，只打 `info["why"]` | `runtime/autoplay.py:3753-3755` |

## 2. 七处改动（名字 ↔ 落点）

| # | 名字 | 落点 |
|---|---|---|
| C-1 | 射程表落地 + 等级来源 | `:258` 之后新增 `SUB_RANK` / `_sub_range()` |
| C-2 | 0.45 s 与 1.2 s 的口径差写进常量旁 | `:218` `SUB_ORB_COST` 之后 |
| C-3 | 构造里加 pending 字段 + 修死计数器注释 | `:1419-1422` |
| C-4 | 新增 `_settle_sub()`：orbs 差分结算 | `def note_skill` 之前 |
| C-5 | 每拍开头先结算上一拍（在 pos_wait 之前） | `:2612` 之后 |
| C-6 | 闸门加射程判据 + 按下只挂 pending | `:2669-2689` |
| C-7 | hp_sanity 调用点 `n=2→4` + 打 verdict/hit_zero | `:3753-3755` |

### 关键设计点

1. **按下只记 pending，不写 CD**（C-6）：`self._sub_pending = now` + `self._sub_orbs_before = st.get("orbs")`。
2. **下一拍结算**（C-4/C-5）：`_settle_sub(st, now)` 挂在 `_act_once_raw` 最前面（pos_wait 之前，坐标没就绪也要结清）：
   - `cur <= before - SUB_ORB_COST` → `_sub_cd_at = pend`（CD 从**按下**起算）+ `_sub_ok += 1` + `note_skill("sub")` → `"ok"`
   - 没扣 → `_sub_cd_at = -1e9`（允许**立刻**重按），`_sub_try` 已计不减 → `"fail"`
   - orbs 读不到（`None`）→ 同样回滚 + `_sub_unknown += 1` → `"unknown"`（**不猜**）
3. **结算结论单独放 `_sub_last_settle`**，不写 `self.why`：同一拍后半段的
   `if self._sub_hold > 0: self.why = "sub_hold"`（`:2663-2667`）会把 why 覆盖掉。
4. **射程判据只挂在「本来该按」的拍上**（`_sub_can`）：否则每一拍都 +1 跳过，统计失去意义。
5. **`range <= 0` 视为闸门关**：A/B/C 级替身原地不换位，位移脱身不是它们的收益，
   那一档的 dist 判据交给策略学。

## 3. 已知缺口：rank 数据源不存在

`SUB_RANGE_BY_RANK = {"S": 5.8, "A": 0.0, "B": 0.0, "C": 0.0}` 这张表在改动前**零引用**，
所以「SABC 距离递减」只在注释里存在。补齐它需要一个数据源，而这**不在本次写范围**：

- `models/lineup.json` 只有 `{slot, ninja, short, id, scroll, summon}`，**没有 rank 字段**；
- `runtime/ninja_profile.py:36-70` 的 `SASUKE` 也没有 rank / 替身距离字段。

补丁的折中（C-1）：`_sub_range()` 优先读模块级 `SUB_RANK`，其次读 env `KH_SUB_RANK`；
都读不到就退回 `SUB_RANGE_S = 5.8` 并**打一次** WARN（`_SUB_RANK_WARNED` 去重）：

```
[sub] 等级 None 不在 SUB_RANGE_BY_RANK 里 -> 退回 S 级名义值 5.80（models/lineup.json 没有 rank 字段，这是已知缺口，见文档）
```

要真正按等级收紧，得先给 `models/lineup.json` 加 `rank`（或给 `ninja_profile` 加 `sub_range`），
然后由 runner 在启动时 `autoplay.SUB_RANK = "S"`。

## 4. 为什么 0.45 s 不改成 1.2 s

`SUB_WINDOW = 0.45`（`:210`）与 `runtime/nrt_env.py:596` 的 1.2 s **故意不同**，C-2 已把理由写进常量旁：

- 0.45 s 是**规则层**的抓时机窗口。用户 m33044 的规则是「挨打那一下立刻替」，晚了按不出来。
  放宽等于让策略学会「挨打 1 秒后还去按替身」——纯浪费奥义点。
- 1.2 s 是**掩码层**的合法动作窗口。掩码要比规则松：训练时必须让网络看见「稍晚按」这些
  反事实帧，否则 mask 会把它们全抹掉，网络无从学到「晚了没用」。

两者不可统一：掩码收到 0.45 会丢反事实样本，规则放到 1.2 会浪费奥义点。

## 5. 附带改动（hp_sanity 联动，C-7）

`runtime/autoplay.py:3748-3757` 的调用点建议跟着改两处：

1. `n=2` → `n=4`：2 下太容易两边都 0（我方打不到人时更明显），
   新版 `hp_sanity.verify()` 在「两边都没动」时会返回 `unknown` 而不是硬判 swapped，多打两下能提高可判率。
2. 打印里带上 `verdict` 与 `hit_zero`：现在只打 `info["why"]`，
   `hit_zero=True`（贴身 N 下对手血条视觉零变化 = 命中问题，不是侧别问题）在日志里根本看不见。

`do_swap=True` **保留**：新版 `verify()` 的 `do_swap` 默认值已改成 `False`（判不出就绝不换），
调用方显式传 `True` 表示「确定反了才换」，这正是 autoplay 想要的语义。

---

## 6. unified diff 全文

```diff
--- a/runtime/autoplay.py
+++ b/runtime/autoplay.py
@@ -216,6 +216,17 @@
                           #   见 docs/BILI_BASIC_SYSTEM.md「替身」一节。
                           #   注：这条只用于记录/统计，不参与决策，所以改动无副作用。
 SUB_ORB_COST = 1          # 消耗奥义点
+# ★ 2026-11-16（bugfixer）：SUB_WINDOW 与 runtime/nrt_env.py:596 的 action_mask
+#   窗口（now - last_hurt_t > 1.2 就把替身位屏蔽）**故意不同**，不是笔误：
+#     - 这里 0.45 s = **规则层**的「抓时机」窗口。用户 m33044 的规则是
+#       「挨打那一下立刻替」，晚了按不出来（实测掉血到能替只有零点几秒，
+#       见上面的注释）；放宽它等于让策略学会「挨打 1 秒后还去按替身」，
+#       那是纯浪费奥义点。
+#     - env 的 1.2 s = **掩码层**的「合法动作」窗口。掩码要比规则松：训练时
+#       必须让网络看见「稍晚按」这些反事实帧，否则 mask 会把它们全抹掉，
+#       网络无从学到「晚了没用」。1.2 s 是掩码的宽松上界，不是规则。
+#   两者不可统一：掩码收到 0.45 会丢反事实样本，规则放到 1.2 会浪费奥义点。
+#   （runtime/nrt_env.py 不在本次改动范围，这里只做说明。）
 # 替身距离按忍者等级递减（S > A > B > C）。当前用角是 S 级侠隐佐助。
 #
 # ★★ 2026-11-06 实测（两批共 29 次替身，`sub2` 992 拍 + `sub3` 3269 拍）：
@@ -256,6 +267,32 @@
 # 替身换位半径按角色评级查表（单位=身位）。S 级最远、A 级基本原地、C 级更短。
 # 依据见上；A/C 的具体数值未实测，先给保守占位并在 misses 里标注。
 SUB_RANGE_BY_RANK = {"S": 5.8, "A": 0.0, "B": 0.0, "C": 0.0}
+# ★★ 2026-11-16（bugfixer，P0 替身补丁）：上面这张表在改动前**全仓零引用**
+#   （grep 只命中定义这一行）⇒ 用户 m33044 的「SABC 距离递减」从来没落地，
+#   替身闸门只看「刚挨打 + CD 好了 + 有奥义点」，站多远都会按。
+#   现在由 _sub_range() 查这张表；评级从模块级 SUB_RANK 或环境变量
+#   KH_SUB_RANK 取，取不到时退回 S 级名义值并 WARN 一次。
+#   ★ 已知缺口：models/lineup.json 的 positions 里**没有 rank 字段**
+#   （只有 slot/ninja/short/id/scroll/summon），所以默认路径永远走 WARN 分支 ——
+#   要让评级真正生效，得先给 lineup.json 补 rank（models/ 不在本次写范围）。
+SUB_RANK = None            # "S"/"A"/"B"/"C"；None = 不知道当前角色评级
+_SUB_RANK_WARNED = [False]
+
+
+def _sub_range():
+    """当前角色的替身射程（身位）。<=0 表示「原地替、不指望位移脱身」。
+
+    返回 (range, rank)。rank 可能为 None（不知道评级）。
+    """
+    rk = SUB_RANK or (os.environ.get("KH_SUB_RANK") or "").strip().upper() or None
+    if rk in SUB_RANGE_BY_RANK:
+        return SUB_RANGE_BY_RANK[rk], rk
+    if not _SUB_RANK_WARNED[0]:
+        _SUB_RANK_WARNED[0] = True
+        print("[sub] 等级 %r 不在 SUB_RANGE_BY_RANK 里 -> 退回 S 级名义值 %.2f"
+              "（models/lineup.json 没有 rank 字段，这是已知缺口，见文档）"
+              % (rk, SUB_RANGE_S))
+    return SUB_RANGE_S, rk
 # 替身成功判定：orbs 掉了 1 且掉血后短时间内发生 —— 用它给 `note_skill("sub")`
 # 记账，让覆盖率机制知道「sub 采到了」。
 
@@ -1416,10 +1453,24 @@
         #   与采集时记的 age 对不上。9999 = 本局还没挨过打。
         self._hs_age = 9999
         self._hit_at = -1e9         # 最近一次检测到掉血的墙钟时刻
-        self._sub_try = 0           # 已按过几次替身（统计用）
-        self._sub_ok = 0            # 成功替身几次（orbs 掉了 1）
+        self._sub_try = 0           # 已按过几次替身（统计用，失败不退）
+        self._sub_ok = 0            # 成功替身几次（orbs 真的掉了 1 才算）
         self._sub_hold = 0          # 替身后摇剩余拍数，期间不发任何键
-        self._sub_cd_at = -1e9      # 上次成功替身的墙钟时刻（15 s CD）
+        self._sub_cd_at = -1e9      # 上次**成功**替身的墙钟时刻（15 s CD）
+        # ★★ 2026-11-16（bugfixer，P0）：按下替身后的「待结算」状态。
+        #   原实现按下就无条件 _sub_cd_at = now，注释写「失败时下面会被 orbs
+        #   判定纠正」——**但那段判定根本不存在**（_sub_ok 全仓只在构造里出现
+        #   一次），于是「按了没触发」也照样锁 15 s。实测 h51e_on 8 次替身里
+        #   7 次 orbs 没扣，全是无效按压，每次都把 CD 推到 15 s 后。
+        self._sub_pending = None    # 按下时刻；None = 无需结算
+        self._sub_orbs_before = None  # 按下那一刻的奥义点（用来比「少 1」）
+        self._sub_unknown = 0       # 结算时 orbs 读不到的次数（统计）
+        self._sub_skip_dist = 0     # 因为够不着射程而跳过的次数（统计）
+        # 上一拍替身的结算结论：None（没待结算）/ "ok" / "fail" / "unknown"。
+        # ★ 为什么不复用 self.why：结算发生的同一拍，后面的
+        #   `if self._sub_hold > 0: self.why = "sub_hold"` 会把 why 覆盖掉，
+        #   外部只能看到 sub_hold —— 那就又变成「谁都不知道结算结果」。
+        self._sub_last_settle = None
 
         # ★ 2026-11-08：still 归因标签。
         #   `act_once()` 里有 **6 个** `return 8, "still"`，日志里 `aname` 全是
@@ -1917,6 +1968,55 @@
             self.plan.discard(nm)       # 采满即出计划，永久不再 boost
             return 1.0
         return COVER_BOOST_URGENT
+
+    def _settle_sub(self, st, now):
+        """结算上一拍按下的替身：orbs 少 1 = 成功，没少 = 失败，读不到 = 未知。
+
+        ★ 2026-11-16（bugfixer，P0）新增。为什么必须在这里结算：
+          orbs 是**唯一**能区分「真替身」与「按了没触发」的观测量
+          （runtime/sub_orb_cost.py 对照组实测：真替身 orbs 4→3，无效按压 4→4）。
+          原代码把 _sub_cd_at 直接写成按下时刻，再用一条假注释假装这里会纠正。
+        三种结局：
+          ok      -> _sub_cd_at = 按下时刻（15 s CD 生效）、_sub_ok += 1
+          fail    -> _sub_cd_at 回滚成 -1e9（允许**立刻**重按，不再白等 15 s）
+          unknown -> 同样回滚，但打 WARN 并把 _sub_unknown += 1
+        ★ 不猜：orbs 读不到（None）时绝不当作成功，否则等于把静默失效换个位置。
+        """
+        if self._sub_pending is None:
+            return None
+        before = self._sub_orbs_before
+        cur = st.get("orbs")
+        pend = self._sub_pending          # 按下时刻（结算前先存下来）
+        self._sub_pending = None
+        self._sub_last_settle = None      # 本拍还没结论（下面三态各写一次）
+        if before is None or cur is None:
+            # orbs 这一维不可用（无尽火力常态 4→4，或读数缺失）：
+            # 不能判成败 -> 回滚，让下一次挨打还能试。
+            self._sub_cd_at = -1e9
+            self._sub_unknown += 1
+            if getattr(self, "verbose", False):
+                print("[expert] 替身结算：orbs 读不到（before=%r now=%r）"
+                      " -> 不判成败、CD 回滚，允许立刻重试（累计 %d 次）"
+                      % (before, cur, self._sub_unknown))
+            self._sub_last_settle = "unknown"
+            return "unknown"
+        if cur <= before - SUB_ORB_COST:
+            self._sub_cd_at = pend        # CD 从**按下**那一刻起算，不是结算时刻
+            self._sub_ok += 1
+            # ★ 覆盖率只记「真的替出去了」。原代码在按下那一刻就 note_skill，
+            #   于是无效按压也被算成「sub 采到了」，训练集覆盖率虚高。
+            self.note_skill("sub")
+            if getattr(self, "verbose", False):
+                print("[expert] 替身成功：orbs %d->%d（第 %d 次成功）"
+                      % (before, cur, self._sub_ok))
+            self._sub_last_settle = "ok"
+            return "ok"
+        self._sub_cd_at = -1e9
+        if getattr(self, "verbose", False):
+            print("[expert] 替身**没触发**：orbs %d->%d 没扣 -> CD 回滚，允许立刻重按"
+                  "（第 %d 次无效按压）" % (before, cur, self._sub_try))
+        self._sub_last_settle = "fail"
+        return "fail"
 
     def note_skill(self, nm):
         """记一次实际出手：`skill_n` 是累计统计，`plan_progress` 用于批次计划。"""
@@ -2611,6 +2711,10 @@
         """返回 (动作索引, 动作名)。"""
         self._tick = getattr(self, "_tick", 0) + 1   # ★ 48.4：拍序，供 HOLD_ATK_GAP 判据
         self._move_bypass = False   # ★ 走位粘性的紧急逃逸口（贴身退开用）
+        # ★★ 2026-11-16（bugfixer，P0）：先把上一拍按的替身结算掉，再做别的。
+        #   放在 pos_wait 之前：坐标没就绪的拍也要把 CD 结清，否则一次
+        #   「按完进场/掉线」会让 _sub_pending 挂到下一拍才处理。
+        self._settle_sub(st, now)
         me, them = st["self"], st["opp"]
         # ★★★ 2026-11-09：坐标未就绪的拍直接返 still。
         #   `transform` 源在进场瞬间 transform 全 0 → `read_fast()` 返回 None
@@ -2666,23 +2770,52 @@
             self.why = "sub_hold"
             return 8, "still"
 
-        # 替身决策：刚挨打 + CD 好了 + 还有奥义点
-        if (now - self._hit_at <= SUB_WINDOW
-                and now - self._sub_cd_at >= COOLDOWN["sub"]
-                and (st.get("orbs") or 0) >= SUB_ORB_COST):
+        # 替身决策：刚挨打 + CD 好了 + 还有奥义点 + 距离够得着
+        # ★★ 2026-11-16（bugfixer，P0）三处改动，逐条对应 docs/AUTOPLAY_SUB_PATCH.md：
+        #   ① 射程闸门：原来只看「刚挨打 + CD + 奥义点」，站多远都按 ——
+        #      木桩场那种「按了没触发」的无效按压照样烧 15 s CD。现在按
+        #      SUB_RANGE_BY_RANK 查射程（这张表在改动前**零引用**，等于不存在）。
+        #      A/B/C 级替身**原地不换位**（用户 m33044 / B 站 BV1W7Hh6mEJh
+        #      17:20-18:10），位移脱身不是它们的收益 ⇒ 那一档 dist 不设闸门，
+        #      交给策略学（range<=0 视为「闸门关」）。
+        #   ② **按下只记 pending，不写 _sub_cd_at**。CD 要等下一拍拿 orbs 差分
+        #      结算（见 _settle_sub）：真的或伤点 -1 才锁 15 s，没扣就回滚成
+        #      -1e9 允许立刻重按。原注释「失败时下面会被 orbs 判定纠正」是假的，
+        #      那段判定根本不存在（_sub_ok 全仓只在构造里出现一次）。
+        #   ③ note_skill("sub") 改到**结算成功之后**再记 —— 覆盖率口径应该是
+        #      「真的替出去了」，不是「手指按了一下」。
+        _sub_rng, _sub_rank_hit = _sub_range()
+        _sub_d = st.get("dist")
+        # ★ 「这一拍本来该不该按」= 原闸门那三个条件，原封不动先算出来。
+        #   射程判据只能挂在 _sub_can 为真的拍上：否则**每一拍**只要 dist 超射程
+        #   就 +1 跳过，统计失去意义（第一版补丁就是这么错的 —— 见
+        #   .cap/v_sub_patch2.log 的 `跳过计数 +1` FAIL skip=2）。
+        _sub_can = (now - self._hit_at <= SUB_WINDOW
+                    and now - self._sub_cd_at >= COOLDOWN["sub"]
+                    and (st.get("orbs") or 0) >= SUB_ORB_COST)
+        if _sub_can and _sub_rng > 0 and (_sub_d is None or _sub_d > _sub_rng):
+            # 够不着：这一拍不按。计数留证，避免「为什么没替」又要靠猜。
+            self._sub_skip_dist = getattr(self, "_sub_skip_dist", 0) + 1
+            _n = self._sub_skip_dist
+            if getattr(self, "verbose", False) and (_n <= 8 or _n % 64 == 0):
+                print("[expert] 挨打但够不着替身：dist=%.2f > 射程 %.2f（等级 %r，"
+                      "累计跳过 %d 次）" % (_sub_d if _sub_d is not None else -1.0,
+                                          _sub_rng, _sub_rank_hit, _n))
+        elif _sub_can:
             self._sub_try += 1
             self.last["sub"] = now
-            self.note_skill("sub")
             # 后摇折算拍数：run() 是 10 Hz，SUB_LOCKOUT 0.90s ≈ 9 拍
             self._sub_hold = SUB_HOLD_TICKS
-            self._sub_cd_at = now      # 乐观记账；失败时下面会被 orbs 判定纠正
+            # ★ 这里**不再**写 _sub_cd_at（原第 2678 行），改成挂 pending：
+            self._sub_pending = now
+            self._sub_orbs_before = st.get("orbs")
             self._atk_hold = 0         # 替身会打断当前招式
             self._recover = 0
             self._starve = 0
             self._pending_dir = -1
             self.last_dir = -1
             if getattr(self, "verbose", False):
-                print("[expert] 挨打 %.3f → 替身（orbs=%s，第 %d 次）"
+                print("[expert] 挨打 %.3f → 替身（orbs=%s，第 %d 次，待结算）"
                       % (self._last_hp_s if self._last_hp_s is not None else -1,
                          st.get("orbs"), self._sub_try))
             self.why = "sub_react"
@@ -3750,9 +3883,24 @@
                             import nrtnet as _NN3
                             if env._act is None:
                                 env._act = _NN3.ActClient()
-                            _hp_ok, _hp_info = _HPS.verify(env._act, do_swap=True, n=2)
-                            print("  [hp] 侧别自检%s: %s"
-                                  % ("" if _hp_ok else " ★失败", _hp_info.get("why")))
+                            # ★★ 2026-11-16（bugfixer，P0 连带）：三处改动。
+                            #   ① n=2 -> 4：实测单次普攻经常 0 伤害（贴脸 8 下
+                            #      0 伤害，见 docs/BUGFIX_1116B.md 的 HIT 小节），
+                            #      2 下里只要有 1 下没判定成功，差分就不可用。
+                            #   ② 只打 why 看不见 verdict/hit_zero —— 侧别自检
+                            #      现在可能是「测了但判不出（unknown）」，与
+                            #      「★失败」是两件事，必须能分开。
+                            #   ③ verify 的 do_swap 默认已改 False（判不出就不换），
+                            #      这里显式 True 表示「确证反了才换」。
+                            _hp_ok, _hp_info = _HPS.verify(env._act, do_swap=True, n=4)
+                            _vd = _hp_info.get("verdict")
+                            _h0 = _hp_info.get("hit_zero")
+                            print("  [hp] 侧别自检%s: verdict=%s hit_zero=%s %s"
+                                  % ("" if _hp_ok else " ★失败", _vd, _h0,
+                                     _hp_info.get("why")))
+                            if _h0:
+                                print("  [hp] ⚠ 本次自检里我方贴身没打出伤害 —— "
+                                      "侧别结论不可信，别把 dmg 列当真")
                         except Exception as _e:
                             print("  [hp] 侧别自检异常: %r" % (_e,))
                         # ★ 2026-11-09：坐标换成 `KHTransform.m_position`（Q32.32 真坐标）之后，
```

> diff 统计：7 个 hunk，+161 / -13 行（.tmp/mk_sub_patch.py 真实输出，见 .cap/mk_sub_patch.log）。
> 生成器对每个 OLD 串做「源文件里必须**恰好出现一次**」校验，所以上面这份 diff 与真能落地的字面量是同一份，不是手抄。

---

## 7. 验证一：判定模型桩测试 .tmp/v_sub_patch.py —— ALL PASS（27 条）

```powershell
cd <ROOT> && py -u .tmp\v_sub_patch.py      # EXIT=0，日志 .cap/v_sub_patch.log
```

| 段 | 断言内容 | 真实输出 |
|---|---|---|
| A | **未打补丁的现状**（用真 AP.Expert）：按一次无效替身 → 1.5 s 后再挨打不再按 | 拍序 [["t0",[2,"move_2"],"turn",-1e9], ["hit1",[13,"sub"],"sub_react",1000.1], ["hit2",[22,"ult_a"],"hold_cast",1000.1]] |
| B | 打补丁 + 按失败：下一拍回滚 _sub_cd_at=-1e9，再挨打能立刻按 | [[2000.1,"press",4],[2000.2,"settle-rollback",[4,4]]] |
| C | 打补丁 + 按成功：CD 记成按下时刻、_sub_ok += 1 | cd_at=3000.100 press=3000.100 |
| D | 射程闸门：dist > 5.80 不按；A 级（0.0）远距离照按；未知等级退回 5.8 且 WARN 一次 | {"A":0.0,"B":0.0,"C":0.0,"S":5.8} |
| E | orbs 读不到（None）→ settle-unknown、回滚、下次还能按（不是死锁） | [5000.2,'settle-unknown',[None,4]] |

A 段的对照很关键：**同一串拍序、同一个真 Expert 类**，现状只按 1 次（第二次被 15 s CD 挡住），
打补丁后能按第 2 次 —— 这就是这条 P0 的全部收益。

## 8. 验证二：把 diff 真打到副本上再跑 .tmp/v_sub_patch2.py —— ALL PASS（26 条）

第 7 节 B~E 段用的是「照 diff 写的判定模型」，那是「我读懂了补丁」。
本节把 .tmp/sub_patch.diff **真的**打到 runtime/autoplay.py 的副本（.tmp/autoplay_patched.py）上，
再 import 那个副本、用真的 Expert 跑：

```powershell
cd <ROOT> && py -u .tmp\v_sub_patch2.py     # EXIT=0，日志 .cap/v_sub_patch2.log
```

```
模块来源 = ...\.tmp\autoplay_patched.py
加载的是副本不是本体                                     PASS
副本有 _settle_sub（补丁 C-4 落地）                     PASS
副本有 _sub_range（补丁 C-1 落地）                      PASS

[1] 按了 orbs 不掉（无效按压）-> CD 回滚，1.5 s 后再挨打还能按
  按下替身                                           PASS nm='sub'
  按下后 _sub_cd_at 还没被写（只挂 pending）                PASS cd_at=-1000000000.0 pending=1000.1
  下一拍结算为 fail（orbs 没扣）                           PASS settle='fail' why='sub_hold'
  CD 回滚成 -1e9                                    PASS cd_at=-1000000000.0
  _sub_ok 没被误加                                   PASS _sub_ok=0
  note_skill 没记（失败不算采到）                          PASS skill_n[sub]=None
  1.5 s 后再挨打能立刻重按（旧版这里锁死）                        PASS nm='sub'
  _sub_try 计到 2                                  PASS try=2

[2] 按了 orbs 掉 1（真替身）-> CD 15 s 生效、_sub_ok += 1、note_skill 记账
  下一拍结算为 ok                                      PASS settle='ok' why='sub_hold'
  CD 记成按下时刻                                      PASS cd_at=2000.100 press=2000.100
  _sub_ok = 1                                    PASS _sub_ok=1
  note_skill('sub') 记账（覆盖率只算真替身）                 PASS skill_n[sub]=1
  成功后 15 s 内不再按                                  PASS nm='c1c2' why='hold_cast'

[3] orbs 读不到（None）-> 不判成败、回滚
  结算为 unknown                                    PASS settle='unknown' why='sub_hold'
  CD 回滚成 -1e9                                    PASS cd_at=-1000000000.0
  _sub_unknown 计 1                               PASS n=1

[4] 射程闸门（SUB_RANK=S -> 5.8 身位）
  dist=20 不按                                     PASS nm='move_2' try=0
  跳过计数 +1（只在本来该按的那一拍）                            PASS skip=1
  不挨打的拍不增跳过计数                                    PASS skip=1
  dist=1.0 照按                                    PASS nm='sub'
  A 级（射程 0.0 = 闸门关）远距离也按                         PASS nm='sub'

SUMMARY: ALL PASS（26 条断言）
```

### 这一轮抓到并修掉的两个 draft bug（记录过程，避免以后重犯）

1. **跳过计数 +1 实测 skip=2（真 bug）**：第一版把射程判据写成独立 if，
   于是**每一拍**只要 dist 超射程就 +1，不管这一拍是不是「刚挨打 + CD 好了 + 有奥义点」。
   修法：先算 _sub_can（原闸门那三个条件，一个字不改），再把射程判据挂在 _sub_can 上。
2. **三处 why == "sub_settle_*" 断言 FAIL（断言错，不是代码错）**：结算确实发生了
   （_sub_cd_at 回滚 / _sub_ok=1 / _sub_unknown=1 / skill_n[sub]=1 全 PASS），
   但同一拍后半段 :2663-2667 的 if self._sub_hold > 0: ... self.why = "sub_hold"
   把 why 覆盖了 —— 这是**正确行为**（那一拍确实在后摇里）。
   于是补丁新增 self._sub_last_settle（None / ok / fail / unknown）专门承载结算结论。

## 9. 怎么落地（给 lead / runner）

```powershell
cd <ROOT>
Copy-Item runtime\autoplay.py runtime\autoplay.py.bak.subpatch -Force   # 先留底
# 方式 A：直接复用生成器（它自带「OLD 唯一匹配」校验 + compile 自检）
py -u .tmp\mk_sub_patch.py          # 只生成 .tmp/autoplay_patched.py 与 diff，不动本体
```

> 注：ROOT 不是 git 仓库（git status → fatal: not a git repository），所以 git apply 不可用；
> 按 diff 手动改，或直接拿 .tmp/autoplay_patched.py 覆盖本体（它已过 compile() 自检，5018 行）。
> 落地后必须重跑本文第 7、8 两节，并且 py -m py_compile runtime\autoplay.py。

## 10. 未验证的部分（明确写出来，别当已验证）

- **真机行为**：orbs 差分在实机上是否稳定。无尽火力模式下 orbs 常 4→4，那时会判 unknown 并回滚 ——
  这是**故意**的选择，但「回滚后立刻重按」在实机会不会造成高频按键，需要 runner 在真机上观察
  _sub_try 与 _sub_skip_dist 的增速。采集替身必须 --real-cd（runtime/autoplay.py:483-489）。
- **rank 数据源**：见第 3 节，models/lineup.json 与 ninja_profile 都没有 rank，
  所以现在恒走 5.8 的 S 级名义值 + 一次性 WARN。
- **A 级「原地不换位」判据**：本补丁只是「不设 dist 闸门」（range <= 0 视为闸门关），
  并没有实现用户 m33044 说的「A 级走另一条判据」。真要实现得先有 rank 数据源 + 实机对照实验。

## 11. 这个补丁顺带修掉的另外两处静默失效

1. **覆盖率虚高**：note_skill("sub") 原来在**按下那一刻**就记（:2675），失败也算采到。
   补丁把它挪到结算成功之后 ⇒ 训练集的 skill_n["sub"] 才是「真的替出去了」的次数。
2. **计数器是死的**：_sub_ok 全仓只有构造里那一处初始化，注释许诺的「orbs 掉了 1 记账」不存在。
   补丁在结算里真的去写它，并在 verbose 下打印：
   [expert] 替身成功：orbs 4->3（第 1 次成功） /
   [expert] 替身**没触发**：orbs 4->4 没扣 -> CD 回滚，允许立刻重按（第 1 次无效按压）。

---

*文件生成：bugfixer，2026-11-16。所有行号为**未改动**的 runtime/autoplay.py 当前行号。*
