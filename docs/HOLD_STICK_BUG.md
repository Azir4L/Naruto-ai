# 长按派生动作必须先把摇杆抬起来（2026-11-08）

## 现象

8 局连采 `teach-1108-143850-obs42a.jsonl`（4617 步）逐招统计：

```
act        n   hit   rate      per
attack    61    51   0.84   0.0639
skill3    19    11   0.58   0.0217
c3La      15     0   0.00   0.0000   ←
c3a       14     6   0.43   0.0110
skill1    13     6   0.46   0.0297
c3c2       8     5   0.62   0.0211
c1La       8     3   0.38   0.0227   ← 只有一半
```

`c3La` 15 次一次都没中。抽每一次的现场：

```
ep0 t=6    dist=1.156 dot=1.000
ep0 t=179  dist=0.900 dot=1.000
ep0 t=367  dist=1.442 dot=1.000
ep0 t=567  dist=1.059 dot=0.960
ep1 t=305  dist=1.089 dot=0.988
ep2 t=419  dist=0.802 dot=0.999
ep3 t=296  dist=0.966 dot=1.000
ep5 t=368  dist=0.583 dot=1.000   ← 这么近也不中
...
```

距离 0.58~1.44、方向点积 0.96~1.00 —— 按 `runtime/lp_cal.py` 的标定（`c3La` 6/8，上限约 1.2）**全部落在命中区间内**，却无一命中。

## 第一个假设：摇杆按住时出招（**部分对**）

采集时 `c3La` 前几拍几乎都是 `move_*`，而 `do_move()`（`device/nrtact.c:219-248`）只在 `dir==8` 才 `finger_up(0)` —— 也就是说摇杆**一直按着**。
`lp_cal.py` 的每一步都会显式 `release(act)`（`act1 8` + 0.32 s 空档），所以它是干净的。

对照实验 `runtime/_hs.py`（各 6 次，落盘 `models/hold_stick.json`）：

| 招式 | 摇杆松开 | 摇杆按住 |
|---|---|---|
| `c3La` | **6/6** 0.7502 | **0/6** 0.0000 |
| `c1La` | **6/6** 0.7285 | 4/6 0.2394（每次只有一半伤害） |

→ 结论成立，落进 `runtime/nrt_hold.py`：

```python
RELEASE_GAP = 0.32     # _pr5.py 实测：抬杆后不留空档直接重按，12 次里丢一半

def press(act, idx, release_after=None):
    a = int(idx)
    if a >= A.FIRST_HOLD:
        try:
            act.send("act1 8")
            time.sleep(RELEASE_GAP)
        except Exception:
            pass
        fire(act, a)
        ...
```

## 第二个假设：连续 move 把角色走到敌人身后（**修正了第一个假设的适用范围**）

修完再跑 `runtime/_hr.py`（模拟「连续 6 拍 move 后出招」），`c3La` 仍然 **0/4**，而且 dist 变成 **3.6~3.8**。
逐阶段位置诊断 `runtime/_hd.py` 揭穿了真正发生的事：

```
release_only #0  dist 0.464 -> 0.464 -> 1.518   Δu(move)=+0.000  Δu(skill)=+3.240  dmg=0.1195
with_moves   #0  dist 0.465 -> 1.798 -> 3.567   Δu(move)=+1.347  Δu(skill)=+1.877  dmg=0.0000
```

**6 拍 move（每拍 0.03 s 重发，合计约 0.18 s 真实推动）把角色往前推了 1.35 身位**，从 0.465 推到 1.798 —— 已经越过 `c3La` 约 1.2 的射程上限。之后 `c3La` 的冲刺只剩 +1.88（被墙挡住了一半），自然打不中。

也就是说：**第一个实验的「0/6」有一部分是实验自己制造的**（6 拍 move 走了 1.35 身位），不是纯粹的摇杆按住效应。

## 第三个实验：按采集的真实节奏重做（**决定性**）

采集里每拍只有一个动作，`c3La` 前面最多 1 个 `move`。`runtime/_h1m.py` 照这个节奏做 A/B（各 5 次，落盘 `models/hold_onemove.json`）：

```
c3La nomove  #0 dist=0.762 Δu(mv)=+0.000 Δu(sk)=+2.873 dmg=0.1272
c3La nomove  #4 dist=0.637 Δu(mv)=+0.000 Δu(sk)=+3.073 dmg=0.1291
c3La onemove #0 dist=1.089 Δu(mv)=+0.264 Δu(sk)=+2.603 dmg=0.1134
c3La onemove #4 dist=1.049 Δu(mv)=+0.238 Δu(sk)=+2.628 dmg=0.1187
c1La nomove  #0 dist=0.800 Δu(mv)=+0.000 Δu(sk)=+2.900 dmg=0.1170
c1La onemove #4 dist=1.037 Δu(mv)=+0.294 Δu(sk)=+2.595 dmg=0.1145
```

```
act    mode        n  hit      dmg
c1La   nomove      5    5   0.5736
c1La   onemove     5    5   0.6300
c3La   nomove      5    5   0.6476
c3La   onemove     5    5   0.6260
```

→ **两种情形 5/5 全中，均伤 0.113~0.146。** `RELEASE_GAP` 抬杆修复在真实节奏下完全有效。

## 结论与落地

| 问题 | 结论 |
|---|---|
| 摇杆按住时出长按派生 | `c3La` 0/6、`c1La` 只有一半伤害 → **必须抬杆** |
| 抬杆后要不要空档 | 要，`RELEASE_GAP = 0.32 s`（`_pr5.py` 12/12 依据） |
| 抬杆够不够 | 够。按采集真实节奏 5/5 全中 |
| `c3La` 的真实射程 | ≈1.2 身位（本次 1.089 中、1.798 空，与 `lp_cal` 的 1.18~1.28 空档一致） |

落点：`runtime/nrt_hold.py` 的 `press()` —— 这是**全项目唯一的下发入口**
（`nrt_env._send()`、`autoplay.bench()`、所有实验脚本都走它），
所以修复对采集 / 推理 / 回放三条链同时生效。

## 复现命令

```
cd naruto-ai/runtime
py -u _hs.py        # 摇杆按住 vs 松开（6 次）→ models/hold_stick.json
py -u _hd.py        # 逐阶段位置诊断（6 拍 move 走了 1.35 身位）
py -u _h1m.py       # 采集真实节奏 A/B（1 拍 move，各 5 次）→ models/hold_onemove.json
py -u autoplay.py --run 600 --episodes 6 --bands 0.6,1.2,2.0,3.0 --real-cd --tag obs42b --seed 233
```

## 教训

1. **实验设计要和被观测系统的真实节奏一致**。第一版用 6 拍 move 模拟「摇杆按住」，
   但它同时改变了距离（+1.35 身位），把两个变量混在一起，结论看似成立其实掺了假。
2. **对照组的每一步都要显式复现实验组的全部条件**（含起手前的移动量）。
3. 位置日志（`Δu(move)` / `Δu(skill)` 分开记）比只看最终 `dmg` 有用得多 ——
   它一眼就显示出「技能冲刺只走了 1.88 而不是 3.24」这种被墙挡住的痕迹。
