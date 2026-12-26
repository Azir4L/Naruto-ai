# 监控面板「血/位置/CD 不准」的三条真因（2026-11-12）

用户连着提了三次：

> m11679「血量和CD读取好像不太准确，还有技能的变式CD没必要单独列出来，只用列一二三技能的CD就好了。」
> m11700「你说得对，通灵密卷的CD当然也要列出来」
> m11724「对了，双方实时位置也不准确」

三个症状，三个完全不同的原因。第 1 个是我自己造的，第 2 个是设计问题，
**第 3 个是真 bug，而且它污染的不只是面板，还有历史采集数据的 `dist`。**

---

## 一、血量：表本身一直是对的，坏的是我给渲染测试写的假文件

`prog/verify_hp.py`（复位回满血 → 记 → 召唤 → 打 skill1/skill3/普攻 → 再记）：

```
T0 满血        self=1.0000 (3105960/3105960)   opp=1.0000 (3105960/3105960)
发 skill1 后   self=1.0000   opp=0.8836 (2744323/3105960)
发 skill3 后   self=1.0000   opp=0.8371 (2600140/3105960)
发 attack 后   self=1.0000   opp=0.8355 (2595160/3105960)
[结论] self 掉 0.0000   opp 掉 0.1645   ✅ 表正确（只有对手掉血）
```

那用户看到的 86% / 31% 是哪来的？是我为了让前端能渲染出画面，手写的一份
`models/live_state.json`（`"src":"selftest"`、hp 0.86/0.31、坐标是编的）。

**教训**：给 UI 造测试数据时不能直接写到生产路径。应该写到
`models/live_state.selftest.json`，或者造完立刻删。这次它被当成了真实读数。

`htable.py:172 read_pair()` 读 `+0x18 cur / +0x20 max` 四个 int32，走
`rd.read_i32`，实测 **0.5 ms**；`load_side()` 会校验 pid，pid 不符返回 None
（这时面板显示「—」而不是编一个数）。

---

## 二、CD：面板列的是决策层计时器，不是内存真值

`models/cd_field2.json` 是 **pid 2187** 时代的（`"common": []`，没找到 CD 字段），
所以 `I_SUB_CD` / 各技能真 CD **仍然读不到内存**。面板上的 CD 来自
`autoplay.py:_write_live()`：

```python
_cd[nm] = round(max(0.0, cd_of(nm) - (now - last[nm])), 2)
```

`cd_of` 在无尽火力下用 `COOLDOWN_INF`（skill1 0.70 / skill2 0.90 / skill3 0.70 /
scroll 1.20 / summon 3.00 / attack = `(COMBO_N-1)*ATTACK_GAP+0.50` = 3.50），
真实模式用 `COOLDOWN`（skill1 12.0 / skill2 12.0 / skill3 8.0 / scroll 25.0 /
summon 20.0 / sub 15.0 / attack 3.40）。

**面板上已经写明这一点**（「CD 是决策层计时器（无尽火力模式 COOLDOWN_INF，
不是内存真值）」），避免下一个人以为读的是内存。

按用户要求把 16 项砍到 6 项：

```js
const CD_NM=[['skill1','一技'],['skill2','二技'],['skill3','三技'],
  ['scroll','秘卷'],['summon','通灵'],['attack','普攻']];
```

变式（`c1a/c1c2/c2a/c3c2/c3a/c1La/c3La`）和奥义三项不再单列 —— 它们的 CD
与本体同类，决策层自己也只按 5 个主槽计时，列出来只会误导。

---

## 三、位置（★ 真 bug）：纵深轴把「离地高度」算进去了

### 3.1 坐标模型

`y = z + √2·h`，h = 离地高度。实测两条铁证（`prog/verify_addr.py`）：

```
T0 idle        self=(6.9069,-0.9045,-0.9045)
T2 after E     self=(7.6269,-0.9045,-0.9045)      ← 走动：只有 x 变
T5+1s          self=(-4.6883, 2.3533, -0.9045)    ← 被击飞：y 变了，z 没动
T5+2s          self=(-5.6883, 4.1917, -0.9045)
T5+4s          self=(-5.6883, 3.4803, -0.9045)
```

而 `prog/calib_yz.py` 的另一半证据：走 N/S 时 y、z **同向等量**变化（各 +1.874）。

所以旧公式 `dh = ((Δy) + (Δz))/√2` 展开就是 `√2·Δz + Δh` ——
**纵深里凭空多了一项高度**。

### 3.2 影响面（这不止是面板）

| 位置 | 用途 | 后果 |
|---|---|---|
| `field_norm.uv/ground_dist` | 所有几何计算的底座 | 一跳就偏 |
| `pos_live.grd` / `dist` / `dh` | `st["dist"]` 的唯一来源 | 采集日志的 `dist` 被污染 |
| `pos_live` 的 `_jump` 脏读判据 | `JUMP_MAX` 上限 | 被击飞被误判成脏读 → **回退成旧坐标 → 面板「位置卡住」** |
| `autoplay.Expert._pos_of` | 走位粘性闸门 | 我跳起来时以为「已经在动」，放开换向 |
| `obs_ext.uv` | obs40/42 的 `self_mid`/`self_side` | 空中误命中中场 |
| `monitor.drawMap` 纵轴 | 俯视图 | 红点凭空上窜 |
| `tf_dd.read` | Q32 通道派生量 | 同上 |

### 3.3 量化：85.9% 的空中帧纵深是错的

11xx 全部日志里，`max(hself,hopp) >= 0.3` 的帧有 **13226** 个，其中
新旧纵深差 > 0.5 的有 **11362 个（85.9%）**，最坏单帧差 **4.74 身位**
（`hopp=4.74`，旧公式把 4.74 米高度整根算进纵深）。

`dist` 的误差同理：`dist_old² = dx² + (√2·Δz + Δh)²`。

### 3.4 修法（七处，全部已落地）

统一口径：**地面纵深 = `z · √2`**。地面上 `y==z`，所以 `z·√2 == (y+z)/√2`，
**地面帧逐位不变**，只有空中才分叉 —— 这让修 bug 不必重算历史地面数据。

```python
# runtime/field_norm.py
def uv(p):          return float(p[0]), float(p[2]) * SQ2
def ground_dist(a,b):
    du = a[0]-b[0]; dv = (a[2]-b[2]) * SQ2
    return math.sqrt(du*du + dv*dv)

# runtime/pos_live.py  —— grd() 同上；dist/dh 用 z
# runtime/tf_dd.py     —— dh = (s[2]-o[2])*√2，并新增 dep_self/dep_opp
# runtime/autoplay.py  —— _pos_of 的 v 改 z*√2；_write_live 写入 dep_self/dep_opp
# runtime/obs_ext.py   —— uv() 同上（V_LO/V_HI 故意保持不变，见下）
# runtime/monitor.py   —— drawMap 纵轴改用 dep_self/dep_opp
```

`obs_ext.py` 的 `V_LO, V_HI` **故意没动**（保持 −3.86 / 2.19）：那是
`self_mid` / `self_side` 的判定带，改了会让 v12 及以前所有 ckpt 的特征口径
平移、必须重训。uv 修正后唯一的语义变化是「空中不再误命中 `self_mid`」，
影响 5.8% 的帧。真要按纯地面重定边界，正确值是 `[-3.87, -1.10]`
（`field_bounds.json` 四向实测 N/E/W v=−1.097、S v=−3.873），
但那必须配一次重训，不能偷偷改。

### 3.5 历史数据要重算（这条最重要，别漏）

`loc.self` / `loc.opp` 存的是 `(x, y, z)` **原值**，所以历史 JSONL 本身没坏；
坏的是 `loc.dist` 这个**派生值**（它按旧公式算好才写进去的）。

全部 11xx 日志实测：带 `loc.dist` 的行 **563260** 条，用新口径重算后
**304162 条（54.0%）差值 > 0.05**，差值 `p50 0.383 / p90 1.665 / p99 3.060 /
max 6.712`（最坏那帧把 6.7 身位的高度算成了距离）。

**所以任何用到 `loc.dist` 的分析都必须重算，不能直接用列里的数。**

```python
SQ2 = math.sqrt(2)
dx = s[0] - o[0]
dh = (s[2] - o[2]) * SQ2       # 新口径：地面纵深
dist = math.hypot(dx, dh)
```

`build_bc_atk.py`（BC 建集）用的 `loc.dist` 走的是 `obs` 里的现成维，不是
这一列，所以 v9~v12 数据集**不受影响**；但凡是「按 dist 分桶统计命中率」
这类分析（`.tmp/ab_h4.py`、`lock_stats.py`、本次的空战统计），数值都要按
新口径重跑一遍。

### 3.6 面板纵轴范围也重定了

- 旧：`AU0=-4.8, AU1=4.0`。而实测地面纵深（11xx 全部日志、112 万采样点）
  `p0.5 −5.29 / p1 −4.38 / p5 −3.89 / p50 −1.36 / p95 −1.07 / p99 −0.77`。
  正数那半边（0~4）**永远不会有数据** —— 两个点被挤在底部一条线上，
  看起来就像「位置不对」。
- 新：`AU0=-4.8, AU1=-0.4`，纵轴刻度 −4..−1，越界判据
  `|x|>8.6 || dep<-5.2/<-5.6 || dep>0.4/2.0`（`dep_opp` 曾出现 −10.7 脏读）。

---

## 四、顺手修掉的两个连带问题

1. **`autoplay.Expert.read()` 的 `_src_tf` 判据漏了 `dd_sig9`**
   ```python
   _src_tf = pr.get("src") == "transform"    # 旧
   _src_tf = pr.get("src") in ("transform","dd_sig9")   # 新
   ```
   9 槽 dd 通道报的是 `src="dd_sig9"`，旧判断把它当旧 float32 副本，于是走了
   严格盒判据 `abs(cand[1]) < 6.0` —— 而 `y = z + √2·h`，被击飞很容易超 6 →
   真坐标被丢、退回锚点 → 面板显示「对手不动」。同时 `src` 现在原样透传，
   不再统一写成 `"transform"`（排查时会看错链路）。

2. **`_write_live()` 新增 `dep_self/dep_opp/hself/hopp`**
   面板画图不能指望前端自己从 `(x,y,z)` 反算（前端已经因为用 y 而错过一次）。
   后端直接给干净的两列。

---

## 五、验收记录

```
# 修完后的真读（pid 12875，双方都在地面）
pos_live: self (-7.7335,-0.9045,-0.9045) opp (-1.4502,-0.9045,-0.9045)
          dist 6.2833  dh 0.0  dep_self -1.2792  dep_opp -1.2792  h 0.0/0.0
tf_dd   : dist_xz 6.2833  dh 0.0  dep_self -1.2791  dep_opp -1.2791
FN.uv/grd 与上面逐位一致

# 采集写出的 live_state.json（--run 24 --tag srccheck2）
src dd_sig9   self [-7.5313,-0.7719,-0.7719] dep_self -1.0916
              opp  [1.5539,-0.7719,-0.7719]  dep_opp  -1.0916   dist 9.0852
（dx = 9.0852，纵深差 0 → 距离 = |dx|，正确）

# 面板
_chk_monitor.py: html ids 50 / js refs 46 / 差集皆空 / JS 平衡 OK
CD 网格只剩 6 项：一技 二技 三技 秘卷 通灵 普攻
位置卡：我方 x/纵深 −7.53/−1.09、对手 1.55/−1.09，两点等高（都站地上）
```
