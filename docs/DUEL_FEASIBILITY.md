# 单挑决斗场（实战 PVP）可行性探针 —— 结论：不可行，暂不采用

> 用户 2026-11-08 提议（m42884）：
> 「火影周五到周一有单挑决斗场，每场是两边各选一个忍者加通灵加密卷出战，里面有真人，
>   有时候也会匹配人机，里面人机很强，疑似是影模型，你要试试用这个单挑决斗场训练吗?」
>
> 本文记录 2026-11-08 18:00 ~ 2026-11-09 10:00 的实测结论。

## 一句话结论

**在现役环境（雷电 14 + houdini ARM 转译 + libtersafe）里，单挑决斗场无法作为训练场**：
实战里拿不到血量真值，且每次尝试都伴随一次整机级闪退。**训练场仍是唯一可用数据源。**

## 为什么先做探针

对照四个硬约束，训练场和实战是两套完全不同的能力：

| | 训练场（在用） | 单挑决斗场（实战 PVP） |
|---|---|---|
| 血量真值 | `htable.read_pair()` 稳定 | 待验证 |
| 敌方坐标 | `opp_track.anchor()`（召唤那刻 self_pos） | **锚点法失效**（无召唤） |
| 复位 | `R.tap(1024,88)` 一键满血 | 无，一局约 3 分钟 |
| 对手 | 木桩（不反击、不替身） | 真人或人机（有替身、有节奏） |

所以顺序必须是：**先证明能拿到血量真值 → 再谈采集与训练**。
否则采到的只是一串「无标签的动作序列」，对 BC/PPO 都是废数据。

## 探针做了三次，全部失败在同一处

### 尝试 1（18:57）：`battle_probe.py`

- 判定「进战斗」用的是 **HealthBar 类实例数 ≥ 2** → 大厅里有 4 个实例，**误报**。
- 结果：在阵容页就开始 dump，`nrtread` 9703 拒绝连接（daemon 随崩溃一起没了）。

### 尝试 2（19:21）：`duel_run.py`

- 改用「HealthBar 实例数比大厅多」当判据，仍然不可靠。
- 期间 `HT.tables()` 被轮询：**每次都是设备侧对全内存（约 2.5 GB）做 `--exact 3105960` 扫描**。
- 日志：`HealthBar n=-1`（类名枚举抛异常）、`scan 0.7s tables=0`（扫描瞬间返回空）。
- 19:22:09 游戏 `reason=2 (SIGNALED) status=9` 退出，`pss=1.3GB`。

### 尝试 3（22:59）：`duel_go.py`

- **判定器 bug**：只要求「任一条血条是红的」→ 阵容页的**红色立绘**让 `opp=0.852` 直接满足条件
  → 整个导航一步没执行，后续 62 秒全量扫描是在阵容页上空转。
- 日志：`red self=0.000 opp=0.852` / `BATTLE after 4s` / `SCAN #1 61.9s tables=0` / `SCAN #2 62.8s tables=0`。
- 关键数据点：**实战里 `find_max_copies()` 扫满 62 秒，一张 fighter table 都没找到。**

## 三条硬阻

### 1. 实战里 `htable` 的定位路径不成立

`htable.tables()` 的判据是「`--exact 3105960` 的全内存副本 + 结构指纹
`{0x0F8:124238, 0x100:256, 0x198:1, 0x1B8:65792}`」。训练场里它稳定，实战里扫 62 秒 0 命中。

合理解释：实战的 fighter 表不在**匿名 rw 段**，或血量单位不是这个常量
（训练场是 PvE 木桩，PVP 可能有护盾/减伤/额外倍率层）。

### 2. 备选路径也被证伪

| 备选 | 实测 |
|---|---|
| `HealthBar` 类实例里读 `(cur, max)` | **3 个实例里 `== 3105960` 的偏移数为 0**（`hb_cal.py`） |
| `KHPlayerActor` 里 `struct_scan` 找坐标 | 训练场里结构不符（历史已证：四级链只 3/293 走通） |
| 敌方坐标锚点法 | 无「召唤敌人」按钮 → 锚点根本不存在 |

### 3. 每次尝试都伴随整机级闪退

崩溃证据（`dumpsys activity exit-info` + `/data/tombstones/`）：

```
19:08:53  pid 3707  reason=5 (APP CRASH(NATIVE)) status=11  pss=1.4GB  → tombstone_31
          x86 栈:  #00 je_large_dalloc+29 libc.so
                   #01 je_free+1967
                   #02 libtcb.so
                   #03 <anonymous:40006014b000>          ← houdini JIT
          ARM 栈:  #00 pc 0x2d92c0  lib/arm64/libtersafe.so
                   #01 pc 0x1fe368  lib/arm64/libtersafe.so
          Cause: null pointer dereference

19:22:09  pid 5522  reason=2 (SIGNALED) status=9   pss=1.3GB
19:29:54  pid 9325  重启（不是我操作的）
09:5x     pid 1808  再次整机重启（uptime 从 11970 → 183）
```

同一时间段还有两起**别的进程**的崩溃，说明是模拟器整体在抖，不只是我们：

```
18:54:52  com.android.systemui   崩在 /data/misc/temp/lib64/x86_64/libzyte.so
19:00:51  com.tencent.mobileqq:MSF 崩在 libhoudini.so (find_symbol_by_address)
```

这与 `docs/CRASH_ROOTCAUSE.md` 里定性的「TSS 反作弊 + houdini 转译」是同一个确定性缺陷，
落点仍是 `libtersafe.so` 的那两个函数。

### 我自己该认的一条责任

那 42 秒里我用 `HT.tables()` 轮询了 **14 次**，每次都是一次 2.5 GB 的全内存扫描。
训练场里跑几百次没事，**在实战 PVP 的高负载进程里连续做 14 次全量扫是明确不该做的**。
已落地纪律（见下）。

## 已落地的代码

### `runtime/duel.py`（新增，8596 字节）

单挑决斗场运行时适配层，把纪律写进代码而不是靠记性：

```python
SCAN_MAX = 2          # 每局最多几次全内存扫描
SCAN_COOL = 60.0      # 两次扫描之间至少隔这么多秒
HP_FULL = 3105960
```

- `find_tables(force=False)`：非 `force` 时先查 `models/duel_tables.json` 缓存，
  缓存命中就直接返回，**不会触发扫描**；被冷却挡住时返回空列表而不是硬扫。
- `read_pair_fast(tb)`：拿到表之后只读 4 个 int32（`base+0x18` / `base+0x20` × 2），约 0.5 ms。
- `decide_side(tb, act)`：打技能看哪个 index 掉血 → 判定 self/opp（实战两条血条同色，
  `hp_bar.red_ratio` 分不出敌我）。
- `side_from_damage(tb)`：被动法，挨打时看谁掉血。
- `ensure_daemons()`：崩溃后 `nrtread` 连不上 9703 的自动恢复。

### `runtime/duel_go2.py`（新增）

修正后的导航 + 探针一体脚本。关键修正：

```python
def in_battle():
    a, b = bars()
    return (a > 0.55 and b > 0.55), a, b     # ★ 必须两条同时红
```

上一版只判「任一红」→ 阵容页红色立绘就算进战斗。

### `runtime/hb_cal.py`（新增，负结果）

标定 `HealthBar` 实例内血量字段偏移。结论：**3 个实例里没有一个偏移等于 `3105960`**
→ `HealthBar` 组件本身不存血量，只有渲染用的归一化值。

## 如果以后还要试，必须满足的前置条件

1. **换掉 houdini**：需要 ARM 原生环境（云手机 ARM 实例 / 华为云 CPH），
   否则 `libtersafe.so` 的确定性崩溃无法根治（`docs/CRASH_ROOTCAUSE.md` 已论证换 MuMu 无效）。
2. **先在实战里把血量真值打通**：候选是 `libLocalAIService.so` 的 `FighterState.hp#12(int64)`
   ——但历史八条判据全灭，只在 AI 决策那一瞬序列化（见 `docs/NN_STATE_HUNT.md`）。
3. **敌方坐标**：实战无召唤 → 必须换「按值搜 + 移动验证」在真实小地图上重跑。
4. **节奏**：一局 3 分钟、无复位，采集吞吐只有训练场的 1/20 左右。

## 现在回到主线

训练场（宇佐佐助[侠隐江湖] vs 迪达拉[秽土转生]）继续推进：

- `RELEASE_GAP` 0.32 → 0.50（`_mv2.py` 实测 0.30 时 2/4 丢、0.50 起 4/4）
- `stick_reset` 585/5289 = 11%（423 次在 `|x|>=7` 贴墙）
- 长按派生定向补样本（`--cover-plan c1La,c3La`，目标每类 ≥200 条）
- `c2a` 补样本或从 `PRIORITY` 移除（时间留出两向 recall 全 0）
