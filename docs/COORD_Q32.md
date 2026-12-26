# 坐标为什么找了五天：Q32.32 定点 + 三分量语义

> 2026-11-09 定案。这一条推翻了过去所有坐标方案的前提。
> 对应交付件：`runtime/transform.py`、`runtime/pos_live.py`（默认数据源已切换）。

## 一句话结论

**角色世界坐标是 `KHTransform.m_position` 的 Q32.32 定点整数（`int64 / 2**32`），
不是 float32；三分量是 `(x, 离地高度, z)`，不是 `(x, y, z)`。**

## 一、为什么历史方案全灭

| 方案 | 文件 | 为什么失败 |
|---|---|---|
| 全 rw 段扫 float32 三元组 | `pos_val.py` | 坐标根本不是 float32 |
| 撞墙法（顶墙差分 15.30） | `pos_rebuild.py` | 同上；能「找到」的都是别处的副本 |
| 邻域扫描 | `pos_near.py` / `pos_graph.py` / `pos_find3` / `pos_mem --locate` | 同上 |
| 召唤前后全局差分 | `pos_opp4..9` | 差分到的 16 万候选是「把 self 坐标广播到对象池」，不是真表 |
| 按值搜出生点 `(4.0,-2.0,2.8)` | — | 368 个出生点缓存副本，传送不更新 |

**旧 `pos_live` 读到的那个 float32 `(x, y, z)` 其实是渲染坐标**：
`y` 是显示用的 y（出生 `-2.70016` / 复活点 `-2.0`），不是物理高度。
所以 `height_of() = (y−z)/√2` 在角色浮空时几乎不动 —— 这正是 `obs42` 的
`opp_height` 一直判不准、需要 `AirTracker` 那套「相对基线 + AIR_RISE」估算的根因。

## 二、怎么找到的

1. `_chain2.py`：把 `KHPlayerActor` 的 `0..0x800` 每 8 字节当指针 P，读 `P` 的类名。
   → 完整组件链，其中 **`+0x050 -> KHTransform`**（self/opp 都有；`+0x590` 是第二引用槽）。
2. `_pos3.py`：`KHTransform` 字段表（klass `0x78ad22756160`，14 条）：
   ```
   +0x0020 m_lastDisplayPosition   +0x0050 m_lastPosition    +0x0080 m_position
   +0x00b0 m_localPosition         +0x00e0 m_rotation        +0x0120 m_localRotation
   +0x0160 m_displayPosition       +0x0190 m_parent          +0x0198 m_children
   +0x01a8 m_direction             +0x01ac changeDir         +0x01b0 mapOffset
   ```
3. 按 float32 读全是 `6184650.0 / nan` → 不是 float32。
4. `_tr1.py`：按 **int64** 读 `m_position[0] = -20220953196`；
   `-20220953196 / 2**32 = -4.70806`，与 `pos_live` 的 self x `-4.7081` 完全吻合。
   走 `act1 2` 1.0 s 后 `0.69194` vs `0.6919`；走 `act1 6` 回到 `-4.88806`。

**Q32.32：值 = int64 / 4294967296.0。** 每分量占 **16 字节** = 8 字节值 + 8 字节标志（恒为 1）。

## 三、三分量语义：`(x, 离地高度, z)`

`_tr2.py` 四向走动（每步 `act1 d` 0.8 s）：

```
start            position = (-4.70806, 0.0, -2.70016)
act1 2 (E=+x)    position = (-0.56806, 0.0, -2.70016)   → 只有 x 变
act1 6 (W=-x)    position = (-4.88806, 0.0, -2.70016)   → 只有 x 变
act1 0 (N)       position = (-4.88806, 0.0, -0.82622)   → 只有 z 变
act1 4 (S)       position = (-4.88806, 0.0, -2.70016)   → 只有 z 变
```

⇒ **地面移动只在 x/z 两轴；中分量恒 0 = 站立贴地。**

打飞实验（`_tr4.py`，`summon_enemy()` 后 `act1 10`，每 0.12 s 采样，经 `pos_live`）：

```
t 0.49 → hO 1.067 | t 0.86 → 2.506 | t 1.22 → 3.697（峰）
t 1.71 → 1.366 | t 1.96 → 0.461 | t 2.20 → 0.440 → 落地
```

⇒ **浮空高度从此直读**，`AirTracker` 的估算法可以退役（现在只作兜底）。

## 四、`pos_live` 怎么兼容旧下游（零改动）

旧约定里 `(y, z)` 是一组旋转基：`v = (y+z)/√2` 是水平纵深、`h = (y−z)/√2` 是高度。
新源直接给 `(x, h, v)`，所以 `_read_tf()` 反解回旧约定：

```python
y = (v + h) / √2
z = (v - h) / √2
```

这样 `grd()` = `√(Δx² + Δv²)` 与 `height_of()` = `h` **自动变成正确值**，
`autoplay / nrt_env / dashboard / build_bc` 一行都不用改。
代价是多算两次乘除；实测 `pos_live.read()` **1.68 ms**（旧 float 路径 0.5 ms），
20 Hz 决策预算的 3.4%，可以接受。

## 五、实测验证（2026-11-09 18:47，pid 3988）

```
after summon   self=(7.733, -1.909, -1.909) opp=(7.733, -1.909, -1.909) dist=0.000
walk E         dX=+0.000 dZ=+0.000 dh=0.000     ← 已在 +x 墙边
walk W         dX=-4.320 dZ=+0.000 dh=0.000
walk N         dX=+0.000 dZ=+1.325 dh=0.000
walk S         dX=+0.000 dZ=-1.325 dh=0.000
knock-up       hO: 0 → 1.067 → 3.697（峰）→ 0.461 → 0
```

敌方坐标独立性（`_tf7.py`）：

```
summon    self=(-1.411,...) opp=(-1.411,...) dist=0.0
walked    self=(-7.711,...) opp=(-1.411,...) dist=6.3     ← opp 原地不动 = 真值
summon2   self=(-7.711,...) opp=(-7.711,...) dist=0.0
```

⇒ `opp_track.py` 的「召唤那刻 opp := self_pos」锚点法**不再需要**（`autoplay.read()`
仍保留它作第三级兜底，但 `dist_src` 现在会是 `transform`）。

## 六、静息噪声严格为零（`_tf5.py`，20 s / 242 采样）

```
self   min 0.0000  p50 0.0000  p99 0.0000  max 0.0000   ==0 的 242/242
opp    min 0.0000  p50 0.0000  p99 0.0000  max 0.0000   ==0 的 242/242
```

⇒ 真高度下待机**没有噪声**，`obs_ext` 的判据从
「`AIR_HARD=1.00` + `AIR_RISE=0.60` 相对基线」收紧为
「`AIR_HARD=0.45` + `AIR_RISE=0.35` 兜平台」；`AirTracker` 接口保留但不再是主角。

## 七、踩过的坑（勿重走）

1. **stride 是 16 不是 8**：每分量 = 8 字节值 + 8 字节标志。写成 `8*j` 会读到标志位，
   `read_fast` 返回 `self=(7.73282, 0.0, 0.0)` 这种假值。
2. **`Klass+0x10` 是指针**：`kname()` 必须 `cstr(rd, u64(rd, klass+0x10))`，少解一层会读出 `"u"`。
3. **`nrtclass` 的 `--top N` 只改打印条数，不改 `[class] SELECT`**：它按堆内引用次数取 top-1，
   `HealthBar` 会命中假类 `0x78ad11920440`（`curHP` 是垃圾整数）。必须用
   `klass_index.py` 按「`klass+0x40==klass+0x48==klass` 的结构判据」自己扫。
4. **进场瞬间 transform 全 0**：`read_fast()` 里 `s if s and any(s) else None`，
   让上层走「未定位」分支，**绝不返回假数**。

## 八之二、2026-11-10 回归：坐标「冻结」的两个真因（已修）

游戏重启后 `pos_live.read()` 反复返回同一组数（`self=(-1.7756,-1.8459,-1.8459)`），
且 `transform.read()` 的 `self`/`opp` 恒为 `None`。不是坐标系又变了，是**两处代码回归**：

1. **`transform.qvec()` 退回 stride 8**（第七节第 1 条又犯了）。
   `docs` 与 `addrs_for()` 注释都写着 stride=16，但 `qvec()` 实现是 `8*k` →
   读到的 y/z 全是「标志位 0」。已改为 `rd.block_bin(addr+off, 48)` +
   `struct.unpack_from("<q", b, 16*k)`。

2. **`action_mem.actors()` 用 `limit=8` 枚举 `KHPlayerActor`**。
   `KHPlayerActor` 有 200 个实例，真正带 `KHStatusComponent` 且 `+0x368 ∈ {0,1}`
   的两个（我方/对手）经常排在 8 名之后 → `actors()` 只返回 1 个（对手），
   `calibrate()` 拿不到 `self_actor`，`self_t`/`opp_t` 恒为 `None`，
   `pos_live` 只能回退到旧的 float32 死地址（那是出生点副本，永不更新）。
   已改为 `limit=256`。

修好后实测（16:16）：

```
actors  [(0x76983e06ea80, ai=1 对手), (0x76983e674000, ai=0 我方)]
calib   self_actor=0x76983e674000 self_t=0x76983e6dd900
        opp_actor =0x76983e06ea80 opp_t =0x76983e05cb40
走 E 1.5s  pos_live self=(1.252→7.732)      ← 跟随
走 N 1.5s  pos_live self=(z −2.707→−0.833)  ← 跟随
```

**定位活体 transform 的通用判据**（`KHTransform` 有 159 个实例，`transform_of()`
按 `+0x050`/`+0x590` 找的那两个里必有一个是死副本）：
扫 `KHPlayerActor` 实例的 `+0x050`，取「指向 `KHTransform` 且该 transform 的
`m_position` 会随走位变化」的那一个；`+0x590` 槽在场上可能是完全无关的类
（实测我方 `+0x590 = KHSceneTriggerCellDataItem`）。走位前后差分时**必须用
`act.send('move N')` + `act.send('move 8')`**，`release` 只抬技能键不抬摇杆，
摇杆卡住会让后续所有 move 静默失效（帧差恒 1.3）。

## 八之三、2026-11-10 第二次回归：**第三次**原因 —— 缓存指向的 transform 是死副本（已彻底修）

第八之二那次修完（stride 16 + limit 256），坐标只活了十几分钟又冻结了：
`pos_live.read()` 恒返回 `self=(1.3358,-0.5904,-0.5904) opp=(-7.658,-1.9223,-1.9223) dist=9.1889`，
而**注入完全正常**（`move 2` 帧差 30.84、`move 6` 撞墙 0.67）。

### 排掉的一堆可能性（别再重试）

| 假设 | 实测 | 结论 |
|---|---|---|
| 注入坏了 | `move E` 帧差 30.84 / `act1 10` 25.18 / `tap HUD_SKILL1` 24.24 | 注入正常 |
| 读通路是缓存 | 整窗 1.2s 两快照，741,178/107,569,152 float 变化（0.689%） | 是活内存 |
| stride 又错了 | `0x76981d88b240` 每个 Q32 值后跟 8 字节 flag=1 | stride 16 正确 |
| `cd_mem.window()` 能覆盖坐标 | 窗口 `0x7697e7ee2000`+410MB，角色段是 `0x76983d800000`+42MB，**相差 1.45 GB 不重叠** | 之前所有「整窗差分找不到坐标」都是扫错地方 |
| 屏幕视觉定位兜底 | `nrt_ring.locate()` 的 `opp_px` 在 4 张图上全是 `None` | 只能当辅助 |

### ★ 真因：`models/transform.json` 里缓存的 `self_t`/`opp_t` 是**出生点静态副本**

- `.tmp\t_hexdiff.py`：走 W 2.5s 前后对 `self_t`(0x76983e6dd900) 与 `opp_t`(0x76983e05cb40)
  各 0x200 字节逐字节比较 → **changed bytes: 0 / 0**（`read_block` 返回 `bad=0`，读成功）。
- 这两个地址 klass 都对、`+0x050 -> self_t`、`+0x3A8 -> KHStatusComponent` 也都能读，
  但它们**不是战斗实例**。`t_livetf.py` 确认它们仍在枚举列表里 → 不是「对象被回收」。
- 而 `read()` 只在 `c["pid"] != pid` 时重标定 → **同一 pid 内死缓存永不失效**，
  这就是「冻结能持续整局」的机制。

### ★ 真正活的那一对是这么找到的

1. `.tmp\t_actor_tfptr.py`：扫 256 个 `KHPlayerActor` 的 `0x000..0xC00`，
   每 8 字节当 u64 与 `KHTransform` 实例集取交集 → 只有 3~4 条 `+0x050 -> KHTransform`：
   `0x7697fd4c6000→0x7697fa98b900` / `0x7698272ea000→0x76981d88b240` /
   `0x76983e06ea80→0x76983e05cb40` / `0x76983e674000→0x76983e6dd900`。
2. `.tmp\t_tfdiff2.py`：**四向分别** `move` 1.5s 后对 147 个 `KHTransform` 的
   `0x00..0x400` 做 Q32.32 三元组差分 →
   **只有 `0x76981d88b240` 四向全部大幅变化**，且
   `+0x050/+0x060/+0x070/+0x080/+0x090/+0x0A0/+0x140/+0x150/+0x160/+0x170`
   是同一三元组的滚动副本。实测位移：E `Δx=+3.96`、N `Δz=+1.9632`、
   W `Δx=−8.1`（撞墙截断）、S `Δz=−1.9632`。
   > 上一版 `t_tfdiff.py` 报 0 候选的真因：**它固定用 `move 6`(W) 探测，
   > 而当时角色贴左墙、W 方向帧差只有 0.67** —— 拿「没动」当动作当然 0 命中。
3. 对手：开「敌人攻击」让 AI 自己走动，24 次 0.55s 采样 →
   除 self 外唯一持续变化的是 `0x7698390586c0`；
   改用 `panel.summon_enemy()`（**必须先 `P.OPEN` 开面板**，直接 `tap(1085,490)`
   点到的是地面）后，`0x76983e05cb40` 出现 1.719 的跳变并落到自身坐标上。

### 落地改动（`runtime/transform.py`）

- 新增 `tf_candidates(rd)`：枚举 `KHPlayerActor +0x050 -> KHTransform`，
  **不再用 `action_mem.actors()`**（它的 `+0x3A8`/`+0x368` 判据在本版本只能滤出 1 个
  而且常常不是战斗 actor）。
- 重写 `calibrate(probe=True)`：
  ① 枚举候选；② 走 E/N/W/S，**位移最大者 = 我方**（`_probe_self`）；
  ③ `panel.summon_enemy()` 把对手瞬移到身上，**移动过且落点在自身 1.5 身位内 = 对手**
  （`_probe_opp`）；④ 写 `models/transform.json`，并记录 `probe` 字段说明哪个方向探到的。
- `read()` 改为**直接读 `self_t`/`opp_t`**，并加 **冻结守卫** `_FREEZE`：
  连续 3 次（间隔 >4s）读数完全相同 → 判定缓存失效，**自动重标定**。

### 修复后实测（17:27，pid 3935）

```
calibrate  n_cand=3 self_t=0x76981d88b240 opp_t=0x76983e05cb40 probe=move0=1.96+summon
走 W 1.3s  self=[0.725,…] opp=[7.745,…] dist=7.020
走 S 1.3s  self=[0.725,…] opp=[7.745,…] dist=7.289
走 E 1.3s  self=[7.565,…] opp=[7.745,…] dist=1.971
走 N 1.3s  self=[7.565,…] opp=[7.745,…] dist=0.180
```

采集侧的直接收益（`autoplay.py` 6 局 / 2 局短跑对比）：

| 批次 | 步数 | 命中 | 总伤害 | **未归因** |
|---|---|---|---|---|
| `teach-1110-161729-fx1110`（冻结） | 3506 | 17 | 0.9667 | **1.8307** |
| `teach-1110-172611-cv1110`（修复后） | 500 | 14 | 1.1752 | **0.0281** |

→ **未归因伤害从 1.83 掉到 0.028**，说明之前「hp 掉血但 dmg/hit 记 0」不是归因代码坏，
而是**距离冻结在 9.19 身位 → 所有攻击都判成打空**。这一条同时解释了 `hit_auc` 那批
命中标签在近期批次大面积失真的现象。

## 八之四、2026-11-11 第四次回归：三个 bug 叠加（已彻底修）

这一轮坐标冻结查了很久，最后发现是**三个独立 bug 叠在一起**，任何一个没修都
会让「找坐标」这件事失败。记在这里，避免以后再踩。

### 8.4.1 `mem_dd.alive()` 恒为 False（假故障源）

```python
# 旧
def alive(pid):
    return cur_pid() == pid          # cur_pid() 返回 int，relaunch.pid() 返回 str
```

`relaunch.pid()` 用 `subprocess` 取 `pidof` 输出，是 **str**；`mem_dd.cur_pid()`
返回 **int**。任何 `alive(RL.pid())` 都是 `int == str` → 永远 `False`。

后果：**每次扫描都被判成「扫描把游戏搞崩了」**。由此产生了一整条错误结论链——
「`nrtclass --class` 会杀进程」「整段扫 2 GB 会杀进程」「dd 读 8 段就被杀」。
实际那些进程一直活着。修法：

```python
def alive(pid):
    try:
        return cur_pid() == int(pid)
    except Exception:
        return False
```

> 教训：**在拿这个判据推出任何结论之前，先打印一次 `alive()` 与自己 `pidof`
> 的结果对照**。一个恒 False 的存活检查比没有检查更糟。

### 8.4.2 `adb shell` 的 PTY 会把 `\n` 改成 `\r\n`（读通路静默错位）

同一条命令：

| 通道 | 读 16384 字节得到的长度 | 结果 |
|---|---|---|
| `adb shell <cmd>` | **16531** | 多出 323 个 `\r`，整段字节错位 |
| `adb exec-out <cmd>` | **16384** | 干净 |

错位的具体表现：读 `0x76515f716000` 的 8 字节对象头，得到 `0x76523275616000`
（= klass `0x765232756160` 左移 8 位）而不是 klass 本身。于是
`head == klass` 这条判据**永远不成立**，历史上「actor 链指向的不是 KHTransform」
「整段扫描 0 命中」「nrtclass 列表里 head 不符」全部由此产生。

修法（`runtime/mem_dd.py`）：新增 `sh_bytes_raw()` 走 `exec-out`，`read()` 改用它。

### 8.4.3 `+0x368 AI_Active` 被丢掉（self/opp 无法区分）

`_tf_from_actors()` 只返回 transform 地址，丢掉了 actor 上的 `+0x368`。
于是 self/opp 只能靠「谁在动」区分，而**训练场的「改变敌人位置」会把对手
瞬移到我方身上**——两个 transform 的坐标完全相同
（`(7.7438, -0.7594)`），看起来就是「同一份坐标的两个拷贝」。

实测结果（pid 1912，260 个 `KHPlayerActor` → 只有 2 个 `+0x050` 真的指向
`KHTransform`）：

```
actor=0x7651bbe5e540  tf=0x76515f7a2240  ai=1  ← 对手
actor=0x7651bbe5ea80  tf=0x76515f716000  ai=0  ← 我方
```

`AI_Active` 是唯一稳定的身份标识。新函数 `transform.tf_by_ai()` 用
`nrtclass --class` 拿 actor 列表（260 个、1~2 s、**安全**），逐个校验
`u64(actor+0x050)` 的对象头 == KHTransform klass，再按 `+0x368` 分成 self/opp。

### 8.4.4 修复后的三条判据全部通过（`runtime/_verify_two.py`）

```
start      self=(7.7438, 0.0, -0.7594) opp=(7.7438, 0.0, -0.7594) dist=0.0
after-walk self=(7.7438, 0.0, -2.7272) opp=(7.7438, 0.0, -0.7594) dist=1.39
walk-2     self=(-7.7362, 0.0, -0.7517) opp=(7.7438, 0.0, -0.7594) dist=15.48
after-summon self=(-7.7362,0.0,-0.7517) opp=(-7.7362,0.0,-0.7517) dist=0.0
→ 我方走位=True 对手静止=True 召唤后贴身=True ★ 两个地址独立且正确
```

`pos_live.read()` 之后连续跟走位：`self` 从 `-6.30 → 3.42 → -5.04` 变化，
`opp` 稳定在 `-7.736`，`dist` 在 `1.44 / 11.33 / 2.70` 之间真实变化，
`pos_ok=True src='transform'`。

### 8.4.5 顺带修掉的第五个 bug：`ninja_profile.detect()` 误判佩恩

旧实现「只要 `models/pain_keys.json` 存在就返回 `pain`」。那份文件只记录
**曾经测过佩恩的键位**，与「现在场上是哪个忍者」无关。实测后果：我方已换回
宇智波佐助，`--ninja` 未指定时仍套用佩恩的 `NAME_IDX`（attack 9 / ult_a 10 /
skill2 11 / skill1 12），**每次「技能一」实际按下的是佩恩奥义位**，整批数据
动作语义错位。

新实现只看显式标记：`models/transform.json` 的 `ninja` 字段（由
`ninja_profile.set_ninja()` 或带 `--ninja` 的采集写入）。**宁可不猜，也不要用错表。**

### 8.4.6 首次健康采集（`--ninja sasuke --bc-ckpt ../ckpt/_v9h_s0.pt`）

```
步数 760  命中 23  总伤害 1.5662  未归因 0.0000  血表脏读 0
dist min/max 0.00 / 8.37（不再冻结）
bc_act/bc_p/bc_top 三列 760/760 全部落盘
专家出招 49 拍，BC 同选 25 拍 = 51.0%
专家动作：skill3 19 / c1c2 11 / skill1 9 / c3a 6 / c1La 3 / attack 1
BC 动作：9:375 / 12:218 / 18:35 / 10:30 / 25:29 / 20:27 / 21:23 / 26:13
```

→ 未归因 0.0000、命中 23/760 = 3.0%、平均伤害 0.0021/步，与坐标正常时期
（`cv1110` 0.0024/步）同一量级。**坐标链路与 obs42/hist28/BC 并行记录全部打通。**

## 八之五、2026-11-12 第五次回归：版本更新后 klass 路线整体失效，改纯 dd 9 槽指纹

### 8.5.1 触发条件变了：1.80.80.8 停机更新
2026-11-11 23:40 → 11-12 10:00 全区停机更新，`versionName` 从 1.79.79.9 升到
**1.80.80.8**（`versionCode 1080080008`，`lastUpdateTime 2026-11-12 09:43:43`）。
设备同时重启，进程 pid 1912 → … → 12875 换了四轮，`models/transform.json`
（pid 1912 / `0x7651...`）与 `models/hp_side.json` 全部作废。

### 8.5.2 `nrtclass` 在这版必杀进程（无论类名）
`device/nrtclass.c` 的 `count_candidates()`（270 行）用 `CH = 4u << 20` 分块 +
`process_vm_readv` 单遍扫全部 heap 段（约 2 GB）。这一版腾讯 TP `libzyte.so`
（`Zygote: copy dst /data/misc/temp/lib64/x86_64/libzyte.so already existed`）会
在扫描过程中把进程打死：

```
logcat -b events: 10:27:59.732 am_crash: [381,0,com.tencent.KiHan,986201668,
                  Native crash,Segmentation fault,unknown,0,0]
                  10:27:59.xxx am_proc_died: [0,7902,...]
logcat -b main:   Zygote: Process 7902 exited due to signal 11 (Segmentation fault)
```

- 表现是「命令输出成功（`[class] SELECT klass*=... refs=112`），但 2 秒内进程死」；
  只看 stdout 会误以为成功。
- **`--class KHPlayerActor` 当场死，`--class KHTransform` 也是 2 秒内死**，
  和类名无关。判定被杀的唯一可靠信号是
  `adb logcat -b events -d | grep -E 'am_crash|am_proc_died'`
  （main buffer 里只有 Zygote 那行，容易漏）。

### 8.5.3 `nrtunity --scan/--diff` 同样不可用
`device/nrtunity.c` 的 `--scan` 单趟全量（`process_vm_readv`，2405 MB）是安全的，
但 `--diff` = `collect()` 两次 → **连续两趟全量必招 TP**（实测 10:49:54 崩）。
另外它的判据 `looks_like_transform`（`|q|²≈1` + pos + scale≈1）在 2405 MB 里
命中 43629 条，绝大多数是场景静态物体：按站立带 `y∈[-3.6,-2.0]` 过滤出的 56 个
候选，用 `--watch` + 走位差分**全部 `dxz=0.0000`**。这条路线在本版本没有产出。

### 8.5.4 唯一的活体判据：走位差分 + 精确形态指纹
单纯「值域 + 结构」判据在 2.2 GB 里只能抓到静态数据。有效做法是两步：

1. **先按精确形态筛出极少数候选**（`prog/sig9.py`）。9 槽结构的形态是固定的
   `A B B A 0 B A 0 B`（flag 全为 1），判据写成向量化比较：

   ```python
   vals, flags = w[0::2], w[1::2]          # 值槽 / flag 槽（stride 16 字节）
   A, B = vals[0:K], vals[1:1+K]
   ok = (A == vals[3:K+3]) & (A == vals[6:K+6]) \
      & (B == vals[2:K+2]) & (B == vals[5:K+5]) & (B == vals[8:K+8]) \
      & (vals[4:K+4] == 0) & (vals[7:K+7] == 0) & (A != B)
   ```

   全内存 2212 MB / 81.5 s → **只有 8 个命中**。

   注意 numpy 广播：`w[0::2]` 与 `w[1::2]` 在 `len(w)` 是奇数时长度差 1，
   会报 `operands could not be broadcast together with shapes (524279,) (524280,)`。
   要先 `if len(w) % 2: w = w[:-1]`，再取 `m = min(len(vals), len(flags))` 截齐。
   另外 `B = vals[1:K]` 是错的，必须是 `vals[1:1+K]`（否则每块只比较 K-1 个元素，
   末位漏检）。

2. **用走位差分在这 8 个里定归属**（`prog/locate2.py`）：
   - SELF 判据：`max(|走E前后|, |走W前后|) > 1.0` 取最大者。
     **不能要求「走 E 变 且 走 W 回原值」** —— 训练场某一向贴墙时帧差只有 1.6
     （真走时 27~42），会直接假阴性，实测第二次跑就 `没有地址满足 SELF 判据`。
   - OPP 判据：`panel.summon_enemy()` 把对手传送到我身上，**值等于新 self 的那个**。
   - 复核：走 E 后 self 位移 13.500 / opp 位移 0.000 → opp 不跟随，确认是独立实体。

### 8.5.5 轴语义（`prog/calib_yz.py` 实测，别猜）

```
move 6 (W)  ->  slot0 -13.860；slot3、slot6 同步       <- x 轴
move 0 (N)  ->  slot1 +1.874、slot2 +1.874（同向等量） <- y、z 同步 = 水平纵深
跳/被打     ->  slot1 +0.656，slot2 不变，slot4=slot7=0.656
```

所以 **`(slot0, slot1, slot2)` 就是旧 float32 路径的 `(x, y, z)`**，
`slot4`/`slot7` 是离地高度的独立副本。`pos_live.grd()` 与 `height_of()`
（`sqrt(dx^2 + ((dy+dz)/sqrt2)^2)` 与 `(y-z)/sqrt2`）**一行都不用改**。

> 这一条踩过坑：一开始返回 `(slot0, 0.0, slot1)`，那会把高度轴吃成纵深轴，
> 于是「走位只动 x」「距离算小一半」。标定脚本必须先跑再接线。

### 8.5.6 读通道：必须用 `nrtread` 的 int32 批量，不要用 dd

| 通道 | 一次 self+opp | 说明 |
|---|---|---|
| `mem_dd.read`（toybox dd） | **86 ms** | 每次起一个 dd 进程，只能排障用 |
| `nrtread` `R` 命令（int32 批量） | **1.3 ms** | 630~758 Hz，生产用这条 |

Q32.32 的 64 位值用两个 int32 拼回去：`hi + lo / 2^32`（`hi` 是有符号整数部分，
`lo` 是无符号小数部分）。`tf_dd.py` 已封装成 `slots()/pos()/read()`，带
`rd` 参数走快通道、不传 `rd` 回退 dd。

`tf_dd.pid()` 也不能用 `su`：新版 `su -c` 里 `PATH=` 为空，`pidof` 会返回空串
（`which pidof` 能查到、执行却无输出）。改成非 su 的
`adb shell pidof com.tencent.KiHan`，失败再解析 `adb shell ps -A` 里不含
`:xg_vip` 的那行。

### 8.5.7 重建结果（pid 12875）

```
[table] 0x7950e6e37b00 cur=3105960 (1.000)
        0x7951c3dcd840 cur=3105960 (1.000)
[probe] 放一发技能：0x7950e6e37b00 3105960->2674802  0x7951c3dcd840 不变
-> self=0x7951c3dcd840  opp=0x7950e6e37b00  (技能探针)

[RESULT] {"pid":12875, "self_t":"0x7950c89f16e0", "opp_t":"0x7951c479fb60",
          "probe":"dd_sig9"}
[orb] 0x7951c388f888  (orbs 4->3->4 差分)
```

`pos_live.read()` -> `src=dd_sig9`、`dist=2.773`、`hself=0.0`、630 Hz。
首次冒烟采集 `teach-1112-122849-smoke1112.jsonl`（120 步）：
`loc.self[0]` 62 个不同值（-7.72…2.74，**不冻结**）、`dist` 85 个不同值、
BC 三列 120/120、命中 6、未归因 0.0000、血表脏读 0。

## 八、还没解决的

- **判定框**：`KHColliderCom` 的 `m_hurtPos*/m_hurtSize*` 实测是常量垃圾（同一值反复出现），
  不是当前帧的 AABB。下一步查 `+0x98 m_attackBoxes` / `+0x1c8 m_lastAnimationBoxData` / `+0x1f8 m_aabbs`。
- **技能 CD**：`KHPlayerActionComponent` 无 CD 字段；候选在 `KHPlayerVKeyComponent`
  或 `PlayerModel +0x09b0 enemyCDConfig`（后者是「敌方 CD 配置 + 可见开关」）。
