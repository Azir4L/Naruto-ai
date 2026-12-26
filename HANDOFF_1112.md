# 交接笔记 2026-11-12

> 承接 `HANDOFF_1111.md`。今天主线是「版本更新后把坐标/血量链路重建起来」，已全部打通，
> 并顺带做了训练监控面板 + v10 复评 + 一条差点骗过自己的时间留出结论。

## 一、今天做完的（按重要性）

### 1. 坐标链路按新版本重建（★ 最重要）

游戏更新到 `1.80.80.8`（`versionCode=1080080008`，`lastUpdateTime=2026-11-12 09:43:43`）。
**旧路线整体失效，且是会杀进程的那种失效：**

- `nrtclass --class <任何类>` → 腾讯 TP native crash
  （`logcat -b events` 有 `am_crash: [...Native crash,Segmentation fault]` + `am_proc_died`）。
  以前记录的「只有 KHPlayerActor 会杀」是错的，**KHTransform 也杀**。别再试。
- `nrtunity --diff`（连跑两趟全量 `process_vm_readv`）也杀。单趟 `--scan` 安全。
- `klass_rebase` 校验通过 **0 个类**；类名字符串不在 176MB 元数据段，
  而在 `0x7950e2cab000` 起的 128MB 段里，但**没有任何指针指向它** → 三阶段反推法走不通。

**现在的做法（纯 dd 通道）：**

```
9 槽 Q32.32 精确形态指纹：
  连续 9 个 stride16 槽，flag 槽（奇数索引）全 == 1
  值槽交替成 A,A,A,B,C,B,A,C,B 形态（A 出现 3 次一份、B 出现 4 份、两个零槽）
  第一趟全量 2212MB / 81.5s → 只出 8 个命中
再开 panel.SW_ENEMY_ATK 让 AI 跑位，14 帧跟踪振幅 → 定 opp
```

- **`self = 0x7950c89f16e0`**
- **`opp  = 0x7951c479fb60`**
- `models/transform.json` = `{"pid":12875,"self_t":"0x7950c89f16e0","opp_t":"0x7951c479fb60","probe":"dd_sig9","klass":null}`
- 一键复现：`cd runtime && py -u ../prog/locate2.py --write`（约 3 分钟）
- 读层：`runtime/tf_dd.py` 走 `nrtread` 的 `R` 命令（双 int32 拼 Q32.32），
  **1.3 ms/对、630~758 Hz**（原来的 `mem_dd` 走 `toybox dd` 是 86 ms，慢 86 倍）。

**★ 轴语义（`prog/calib_yz.py` 实测，别再搞错）**

```
slot0/3/6 = x（东西，move 6 → −13.86）
slot1/2/5/8 = 纵横共用（move 0(N) → slot1、slot2 同向等量 +1.874）
slot4/7 = 离地高度（普攻跳起 → +0.656）
→ (slot0, slot1, slot2) 就是旧 float32 路径的 (x, y, z)
```

第一版 `pos()` 返回 `(slot0, 0.0, slot1)` 是把高度吃成纵深，错误；已修。

### 2. 血量/奥义三表重建

```
py -u htable.py --probe    → self=0x7951c3dcd840 opp=0x7950e6e37b00 how="技能探针(b0 掉血)"
nrt_state.read()           → orb_field = 0x7951c388f888（自动跑 orbs 4→3→复位三态，45.8s）
```

### 3. 采集与数据集

| 文件 | 步数 | 说明 |
|---|---|---|
| `teach-1112-122849-smoke1112.jsonl` | 120 | 冒烟，`loc.self[0]` 62 个不同值（不冻结） |
| `teach-1112-122945-cfix4.jsonl` | 2369 | 6 局，命中 57、伤害 4.8380、未归因 0.0782 |
| `teach-1112-123454-v10a.jsonl` | 15333 | 40 局，**命中 437、伤害 32.5182、未归因 1.2398、血表脏读 0** |

`pos_ok 2369/2369 True`、`dist uniq 1066`、BC 三列 100% 落盘 → 采集链路健康。

### 4. v10 复评（详见 `docs/BC_SCORE_FORENSICS.md` §十三）

```
v10 = 1149 样本 / 47 组 / 10 类 / 多数类基线 0.416
分组池化 5 折（4 seed）: base 0.47 | hist Δ−0.0218±0.0206 | fold Δ+0.0960±0.0237
时间留出 20%（v10）    : base 0.5409（★ 但同一天数据切分 ≈ 分组留出，不算泛化证据）
时间留出 20%（v9）     : base 0.3265（这才是换环境的真实水平）
增量配对 A/B（5 seed） : old 0.5042~0.5193 → old+new +0.0082±0.0050（5/5 为正，未过 2σ）
```

**结论：obs70 的优势在 v10 上消失了（样本不足）；只有 `fold` 标签折叠跨版本稳定。**
**别拿 v9 的 0.5042 和 v10 的 0.4728 直接比**（类别集合/分母都不同）。

### 5. 训练监控面板（用户 2026-11-12 要求）

`runtime/monitor.py`，端口 **8771**，与 `dashboard.py`（对局状态）并存：

```
cd runtime && py -u monitor.py --port 8771
浏览器 http://127.0.0.1:8771/
```

- **只读磁盘，零设备连接**，可与采集同时跑（`dashboard.py` 会抢 `nrtread`，这个不会）。
- 卡片：采集进度 / 总步数 / 出招率 / 累计伤害、每局表、逐招命中表、动作分布、
  实时对局、缓存表健康度（五表 pid 一致性）、BC 并行记录、
  最近 30 拍、数据集/权重、**评估指标（分组/时间/增量三组 + 跨 seed 抖动判定）**。
- `--console` 单行模式：`py -u monitor.py --console`。
- 改完必须跑 `py -u _chk_monitor.py`（校验 HTML id 与 JS 引用一一对应）。

### 6. 出招率根因（已定位，未改）

`atk_hold` 占 48.4%，其中 77% 是真后摇（角色确实不动），**不能砍**。
真正的病根：**`reach_of(nm) = R[nm] + DASH[nm]` 把冲刺距离直接加进射程**，
`skill1` 射程 6.62 身位、`skill3` 4.14，而实测：

```
skill1: 0-0.9 身位 命中 4/4 | 2.2-3.0 2/11 | 3-4 身位 0/3 | 4-7.5 身位 2/11
skill3: 0-0.9 身位 命中 18/21 | 3-4 身位 1/13
c1c2:   0-0.9 身位 命中 24/28 = 86.2%（最准，却因为 DASH_MIN=0.70 常被贴身排除不了）
attack: 0.5 身位实测 dps 0.0417，静态表却给 0.0299 排最后
```

## 二、明天的第一件事

### 选项 A（推荐）：改决策层射程，出招率应能从 6.5% 提到 15%+

1. `autoplay.py:1393-1405` `reach_of()`：把 `DASH` 从射程里拆出去，
   改成 `R[nm]`（或按 `models/range_cal.json` 的 `_stat.reliable`）；
   若要用冲刺，改成「冲刺后落点判定」二段式。
2. `autoplay.py` `DASH_MIN = 0.70` → 0.3~0.4（贴身也能放冲刺招）。
3. `models/dps_table.json` 的 `OCCUPY` 用 §13.6 的实测值重算（attack 至少要排到 c1c2 之前）。
4. 改完跑对照组：`--run 400 --episodes 6 --tag reach1`，与 `cfix4` 的 2369 拍同口径比
   （出招率、严格命中率、总伤害）。

### 选项 B：补采稀有招

v10 里 `c1La` 只有 50 次、`c3La/scroll/attack` 几乎为 0，导致 BC 这几类 recall 掉
（`25 0.27→0.17`、`26 0.19→0.14`）。先看 `models/range_cal.json` 里这几招的可靠射程，
确认是「射程表不选它」还是「它本来就少见」。

## 三、明天开工前的三条前置检查

```powershell
$adb='D:\leidian\LDPlayer14\adb.exe'
& $adb devices                                                     # 应有 emulator-5554
& $adb shell pidof com.tencent.KiHan                                # 记下 pid（今天 12875）
py -u -c "import json;print(json.load(open('models/transform.json')))"   # pid 必须与上面一致
cd runtime; py -u transform.py                                      # 应打印 dist/dx 且 pos_ok
```

**pid 变了怎么办（游戏重启/被 TP 杀都会变）：**

```powershell
cd runtime
py -u -c "import arena; arena.restart_daemons(<新pid>)"   # 重启 nrtact/nrtread + forward
py -u ../prog/locate2.py --write                          # 约 3 分钟，重定 self/opp
py -u htable.py --probe                                   # 重定血量表
py -u -c "import nrt_state; print(nrt_state.read())"      # 重定 orb 表
```

## 四、别浪费时间的地方（今天踩过的）

| 别再试 | 为什么 |
|---|---|
| `nrtclass --class <任何类>` | 腾讯 TP native crash，新型号下必杀（不是内存问题，`MemAvailable 7GB`） |
| `nrtunity --diff` | 两次全量 `process_vm_readv` 招 TP。单趟 `--scan` 安全 |
| `nrtunity --scan` 的候当选活体坐标 | 43629 条全是场景静态物；站高带 44~56 条也全是锚点（`(0,-3,0)` 等） |
| `nrtdirty` soft-dirty | 雷电内核没开 `CONFIG_MEM_SOFT_DIRTY`，恒 0 脏页 |
| `adb shell input swipe` 拖摇杆 | 本版本游戏不消费；`input tap` / `keyevent` 有效。走位只能用 `nrtact move` |
| 走回去当复位 | 走 A→B 再走回，坐标不会回到原位；复位用 `input tap 1024 88`（HUD_RESET）×2 |
| 从**固定方向**判活 | 训练场经常贴墙，同一方向上次能走这次不走；必须四向都试 |
| `--hist` 单独跑 | `DIM` 停在 24，得到 52 维而不是 70 维；必须 `--use-obs42 --hist` |
| `Get-Content models\klass_index.json` | 60+MB 单行 JSON，直接灌爆上下文 |
| `py -u -c "...正则/切片..."` | PowerShell 5.1 会当表达式解析报语法错；一律写 .py 文件 |

## 五、当前环境常量

```
ADB    = D:\leidian\LDPlayer14\adb.exe
SERIAL = emulator-5554
PKG    = com.tencent.KiHan
版本    = 1.80.80.8 (versionCode 1080080008)
设备    = 2560x1440
摇杆    = (437,1105) r=198   ← device/nrtact.c:85 + runtime/nrtnet.py
HUD_RESET = (1024,88)
登录页  = 协议勾选 (202,1221) → 与安卓好友玩 (2137,1083) → 开始游戏 (1266,1218)
主城    = 决斗场 (1302,700)
决斗场  = 练习 (2430,1035) → 训练场
```

## 六、文件索引（今天新增/改动的）

```
runtime/tf_dd.py            Q32.32 快读层（nrtread R 命令，630 Hz）
runtime/pos_live.py         _read_tf 整段重写，src="dd_sig9"
runtime/monitor.py          ★ 训练监控面板（8771）
runtime/_chk_monitor.py     HTML id / JS 引用一致性校验
runtime/_doc_bc13.py        §十三 生成脚本
prog/locate2.py             一键重定 self/opp
prog/calib_yz.py            轴语义标定（必须跑）
prog/walk_probe2.py         按住期间采样判活（唯一可靠口径）
prog/q32_window.py          看 9 槽结构
prog/sig9.py                精确形态指纹全内存扫描
prog/enemy_track.py         14 帧跟踪定 opp
prog/verify2.py             四段交叉验证 self/opp
prog/shot.py                抓图给视觉模型
.tmp/cv_pool.py             分组池化 5 折（CV_SEED 控制分折）
.tmp/cv_time.py             时间留出 20%（按累计样本数切）
.tmp/cv_incr.py             增量配对 A/B（固定 val、只改训练集）
data/bc_atk_v10_obs42.npz   1149 样本 / 42 维
data/bc_atk_v10_hist70.npz  1149 样本 / 70 维（注意是 hist70，不是 hist）
ckpt/_cv_pool*.json         分组池化结果（s0..s3）
ckpt/_cv_time.json          时间留出结果
ckpt/_cv_incr*.json         增量配对结果
docs/BC_SCORE_FORENSICS.md  818 行，新增 §十三
docs/COORD_Q32.md           461 行，新增 §八之五
```
