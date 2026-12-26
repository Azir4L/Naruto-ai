# BUGFIX 2026-12-07 —— 人工采集链：雷电窗口识别 + 键盘采集

范围：只动 `runtime/mumu_win.py`、`runtime/human_rec.py`。
其它 runtime 脚本（autoplay / nrt_env / addr_live / nrtvideo / nrt_obs / nrt_actions）一行未改。

背景两条 bug：
1. `mumu_win.find_device_window()` 只认 MuMu 标题，雷电 14 下返回 None，
   human_rec 一启动就 `return 1`「找不到设备窗口」。
2. `human_rec.main()` 从来没起 `KeyTracker`，`keyseq` 也没传给 `to_actions`。
   实测「用户打两分钟、鼠标只按下 1 次却有几十次技能命中」—— 手在键盘上，
   模拟器按键映射把键翻成触摸，只采鼠标等于什么都没采到。

---

## 一、`runtime/mumu_win.py`

### 1. 文件头 `mumu_win.py:1-12`
- 原：`mumu_win.py —— 在 Windows 宿主侧操作/观测 MuMu 设备窗口`
- 新：标题改为「模拟器设备窗口（雷电 / MuMu）」，并写明 **2026-12-07 起宿主同时支持雷电 14 与 MuMu 12**，
  以及「三层坐标系两者语义一致，拿到正确 hwnd 后换算代码无需分支」。

### 2. 常量 `mumu_win.py:45-52`
```python
DEVICE_TITLES = ["MuMu安卓设备-1", "MuMuNxDevice", "雷电模拟器"]
DEVICE_CLASSES = ["LDPlayerMainFrame", "MuMuNxDevice", "MuMuPlayer"]
```
- 原：`DEVICE_TITLES = ["MuMu安卓设备-1", "MuMuNxDevice"]`，无类名常量。
- 新：标题表加 `雷电模拟器`；新增 `DEVICE_CLASSES` 白名单（类名比标题可靠，标题会被皮肤/语言包改掉）。

### 3. 新增 `window_class()` / `window_title()` / `_window_area()` `mumu_win.py:57-75`
用 `GetClassNameW` / `GetWindowTextW` / `GetWindowRect` 取类名、标题、面积。原先只有内联的一次 `GetWindowTextW`。

### 4. 重写 `find_device_window()` `mumu_win.py:77-124`
- 原行为：先按 `DEVICE_TITLES` 精确 `FindWindowW`；退化分支枚举可见窗口但条件是
  `if "MuMu" not in t: continue`，**雷电下必然全被跳过 → 返回 None**；并且回调用的是
  `best_local`（它定义在 `EnumWindows` 之后，闭包里是局部的 `best`），走进退化分支且
  有标题命中的情况下会抛 `NameError`。
- 新行为：
  1. 先 `FindWindowW` 精确标题快路径；
  2. 再枚举可见顶层窗口打分：`class ∈ DEVICE_CLASSES` 记 2 分，标题含 `DEVICE_TITLES` 任一子串记 1 分；
     分数高者优先，同分取面积最大；
  3. 用模块级 `best = [hwnd, score, area]` 累加，**NameError 隐患消除**。
- MuMu 启动器（标题 `MuMu模拟器`，不含 `MuMu安卓设备`）不会误命中。

### 5. `__main__` 打印 `mumu_win.py:295-305`
新增 `class` / `title` 两行，便于一眼看出当前挂的是哪个宿主。

**坐标系语义未变**：`client_rect` / `content_rect` / `host_to_norm` / `game_to_host` 全未修改。

---

## 二、`runtime/human_rec.py`

### 1. 文件头补说明 `human_rec.py:25-45`
写清 2026-12-07 的缺口（只采鼠标等于没采到）、keymap 格式 `{vk_name: action_index}`、
优先级、以及「`.kmp` 的 x,y 不是 2560x1440」。

### 2. 延迟 import nrtvideo + 设备号探测 `human_rec.py:85-89, 124-176, 705-707`
- 原：模块顶层 `from nrtvideo import VideoStream`。
- 新：顶层不再 import nrtvideo；`_setup_video_env()` 先按「`NRT_ADB` 未设→找
  `D:/MuMu Player 12/nx_main/adb.exe`，再退 `shell/adb.exe`」「`NRT_SERIAL` 未设→
  `adb devices` 取第一台 online 设备」写进环境变量，然后 `_video_stream_cls()` 才 import。
- 为什么：`nrtvideo.py:21-22` 在**模块级**把 ADB/SERIAL 固化成常量，默认写死 MuMu 的
  `127.0.0.1:16416`；换成雷电（`emulator-5554`）后 `next_frame()` 永远返回 `(None, None)`。
  不改 nrtvideo（不归我），只在 human_rec 里提前把环境变量喂好。

### 3. 主循环防空帧 `human_rec.py:720-740`
- 原：`ts, fr = cap.next_frame()` 后直接 `ext.state(fr)` —— `fr=None` 时
  `nrt_obs.py:91` 抛 `TypeError: 'NoneType' object is not subscriptable`。
- 新：`if fr is None or ts is None` 累计 `null_frames`，跳过并 `time.sleep(0.01)`；
  若一帧都没拿到且已连续 30 次空帧，打印原因并退出循环（不再炸栈）。
  结束日志改为「画面 N 帧 / X 秒（空帧 M）」。

### 4. 新增键位表解析器 `human_rec.py:340-568`
| 函数 | 行 | 作用 |
|---|---|---|
| `HERE/MODELS/PAIN_KEYMAP` | 348-351 | 定位 `models/pain_keymap.json` |
| `KMP_DIRS/KMP_GLOBS` | 353-354 | `D:\leidian\LDPlayer14\vms\customizeConfigs` + `com.tencent.KiHan*.kmp` |
| `desc_to_action(desc)` | 369 | description 关键词 → 动作（技能1/2/3、普通攻击/普攻、替身、通灵、密卷）；子技能/暂停/表情/划动/穴/切换/模式/变 一律丢 |
| `kmp_entry_center(m)` | 383 | curve 取所有点中心；否则 `origin`/`point` |
| `load_kmp(path)` | 399 | `utf-8-sig` 读 `keyboardMappings` |
| `fit_kmp_affine(pairs)` | 405 | 用有描述锚点最小二乘拟合 `x_g=a*x_k+b`、`y_g=c*y_k+d`；锚点 <2 时按 10000 画布等比缩放 |
| `kmp_to_game` / `coords_to_action` | 429/434 | 投到游戏坐标后走 `classify_click` 反查按钮 / 摇杆 8 向 |
| `parse_kmp(path)` | 444 | kmp → `({vk_name: action}, stats)`，stats 含 `by_desc/by_geom/wasd/miss/entries` |
| `pain_json_keymap` | 503 | `pain_keymap.json` 若是 `{vk: int}` 直接用；现版本只有 `dev/wheel` 坐标、**不含键码**，返回 None |
| `find_kmp()` | 528 | 取 mtime 最新的 `.kmp` |
| `resolve_keymap(path)` | 539 | 优先级 `--keymap` > `pain_keymap.json` > 自动 `.kmp`，返回 `(keymap, source, stats)` |

关键取舍（写进代码注释）：
- **`.kmp` 的 x,y 不是 2560x1440**。实测 `(1).kmp` 里「普通攻击」落在 `(8940,8205)`、
  「暂停」`(9751,333)`，画布约 10000 见方。所以主判据是 `description` 中文名，
  几何投影只给「没有描述的 Curve/Point/Disc」兜底。
- **ClassKeyboardMacros 的 origin 不参与几何反查**：它只是图标位置，按下去是一串
  touch 序列；放它进来会把数字键 1~5（「1+普攻」宏）误记成技能1（第一版就踩了这个坑，
  23 个键里 12 个错，改成只认描述后降到 12 个正确键）。
- **ClassKeyboardDisc = WASD 摇杆**：`upKey→N(0)`、`rightKey→E(2)`、`downKey→S(4)`、`leftKey→W(6)`。

当前实测（`com.tencent.KiHan_2560x1440(火影).kmp`，2026-12-06 21:12 最新）：
```
7→attack  SPACE→substitute  I→skill2  U→skill1  J→attack  K→scroll
L→summon  O→skill3  W→N  D→E  S→S  A→W
stats = {'entries': 26, 'by_desc': 8, 'by_geom': 0, 'wasd': 4, 'miss': 17}
```

### 5. `to_actions()` 真的合并 keyseq `human_rec.py:571-651`
- 原：签名有 `keyseq=None`，函数体里**从来没用过**（第三个 bug）。
- 新：尾部把 `out + keyseq` 按时间排序，并对「同一个动作且间隔 < 60ms」去重
  （按键映射在 guest 里就是一次触摸，宿主侧偶尔同时看到鼠标 down，不去重会记两次）。

### 6. `main()` 命令行 `human_rec.py:659-668`
- 新增 `--keys`（默认开）/ `--no-keys` / `--keymap <path>` / `--key-gap`（默认 0.045，传给 `keys_to_actions`）。
- `--hz` 帮助文本改为「鼠标/键盘采样频率」。

### 7. `main()` 起 KeyTracker `human_rec.py:672-712`
- 原：只 `track = MouseTracker(hwnd, hz=args.hz)` + `track.start()`。
- 新：解析 keymap 并打印来源/命中（686-698），然后
  `ktrack = KeyTracker(hwnd, hz=args.hz) if args.keys else None` + `start()`；
  `finally` 里 `ktrack.stop()`（742）。

### 8. `main()` 统计与合并 `human_rec.py:751-760`
```
key_events = len(ktrack.events)
keyseq = keys_to_actions(ktrack.events, keymap, min_gap=args.key_gap)
seq = to_actions(track.clicks, track.moves, keyseq=keyseq)
```
打印「键采样 N 次…按键 down/up 事件 X 条 → 动作 Y 个」+「KeyTracker 线程采样数 N（>0 即证明它真的在跑）」。

### 9. npz meta 增加 keys 块 `human_rec.py:792-806`
```python
"keys": {"events": key_events, "actions": len(keyseq),
         "keymap_hits": len(keymap), "source": kmap_src}
```
`source ∈ {"pain_keymap.json" | "kmp" | "none"}`。

---

## 三、T4 自检（真实命令与输出）

### a) 编译
```
PS> py -m py_compile runtime\human_rec.py runtime\mumu_win.py; echo EXIT
EXIT=0
```

### b) `py -u runtime\mumu_win.py`
```
hwnd      = 6753794
class     = LDPlayerMainFrame
title     = 雷电模拟器
client    = (27, 23, 1693, 969)
content   = (27, 31, 1693, 952)
cursor    = (1301, 109)
attack(h) = (1574, 824)
skill1(h) = (1425, 880)
summon(h) = (1614, 258)
scroll(h) = (1618, 427)
stick(h)  = (291, 771)
EXIT=0
```
hwnd 非 None，content 1693x952（符合 1693x969 客户区 + 上下黑边 17px 的预期）。

### c) `py -u runtime\human_rec.py --dry-run --seconds 8`
```
窗口 6753794  class=LDPlayerMainFrame  title=雷电模拟器
内容区 (27,31) 1693x952
键位表：来源=kmp，解析到 12 个键
  来源文件：D:\leidian\LDPlayer14\vms\customizeConfigs\com.tencent.KiHan_2560x1440(火影).kmp
  kmp 命中：desc 8 / geom 0 / wasd 4 / 丢弃 17（共 26 条）
  7→attack  SPACE→substitute  I→skill2  U→skill1  J→attack  K→scroll  L→summon  O→skill3  W→N  D→E  S→S  A→W
准备 3 秒…
视频通道：adb=D:/MuMu Player 12/nx_main/adb.exe  serial=emulator-5554
● 开始录制（8 秒）
画面 248 帧 / 8.0 秒（空帧 0）
鼠标采样 1733 次，其中窗口内 1733 次（100%）
键采样 1652 次，其中窗口内 1652 次；按键 down/up 事件 0 条 → 动作 0 个
KeyTracker 线程采样数 1652（>0 即证明它真的在跑）
识别到 0 个动作（鼠标 0 + 键盘 0，合并去重后）
动作分布: {'still': 248}
RUN_EXIT=0
```
（0 键属预期：这 8 秒里没人按键。KeyTracker 采样 1652 次、窗口内 1652 次，证明线程在跑且认得出前台。）

### d) 单元级验证
脚本 `.tmp_keytest.py`（临时文件，已删）：
```
resolve_keymap -> source=kmp keys=12
keys_to_actions -> [(1.0, 9, 'key:J'), (1.5, 16, 'key:K'), (2.0, 13, 'key:SPACE')]
   t=1.00 act=9 attack     in_range=True
   t=1.50 act=16 scroll    in_range=True
   t=2.00 act=13 substitute in_range=True
autorepeat -> [(1.0, 9, 'key:J'), (1.4, 9, 'key:J')]     # 按住不放只算一次
parse_kmp -> keys=12 {'entries': 26, 'by_desc': 8, 'by_geom': 0, 'wasd': 4, 'miss': 17}
OK  keys_to_actions + parse_kmp 全部通过
EXIT=0
```
断言：3 个假 key 事件 → 3 个动作、全部 `0 <= act < 27`、索引与 keymap 一致、autorepeat 去抖成立。

### e) 额外：T3 的 meta 真的落盘
```
py -u runtime\human_rec.py --seconds 3 --out .tmp_meta_test.npz
shapes (91, 90, 160, 3) (91,) (91, 32)
meta= {'source': 'human', 'window': [27, 31, 1693, 952], 'clicks': 0, 'hit_rate': 1.0,
       'keys': {'events': 0, 'actions': 0, 'keymap_hits': 12, 'source': 'kmp'}}
```

---

## 四、还剩什么没验证

1. **真实按键的端到端**：8 秒 dry-run 期间没人按键（0 事件）。`KeyTracker` 捕获真实
   keybd_event / 物理按键这条链只用单元测试证明过，没在真人手上验。要验可以：
   `py runtime\human_rec.py --dry-run --seconds 20` 然后真人按 J/K/空格，
   看「按键 down/up 事件」是否涨、动作分布里是否出现 attack/scroll/substitute。
2. **哪个 .kmp 是对的**：目录里两套键位都指向火影但布局不同——
   `(1).kmp`（2026-10-25，28776B）：J=技能1、K=普攻、I=技能2、L=技能3、E=密卷、R=通灵、空格=替身；
   `(火影).kmp`（2026-12-06，21113B）：U=技能1、I=技能2、O=技能3、J=普攻、K=密卷、L=通灵、空格=替身。
   当前按 mtime 取最新的 `(火影).kmp`。若实际在用的是另一套，用
   `--keymap "D:\leidian\...\com.tencent.KiHan_2560x1440(1).kmp"` 覆盖即可。
3. **`7→attack`**：`.kmp` 里数字 7 是一条「2+普攻（其他）」宏，描述里含「普攻」被当成 attack。
   它在游戏里其实是连招，动作语义偏粗。要用精细标签得给宏单独建模，不在这次范围。
4. **组合方向（W+D 之类的斜向）**：当前 WASD 各自映射正交 4 向，同时按两键会按时间先后
   记成两个方向动作，没有合成 NE/SE/SW/NW。要合成得在 `keys_to_actions` 里做多键合并
   （没改，避免影响既有签名）。
5. **摇杆拖拽**：键盘侧只产出「方向 down」，不产出「按住多久」，游戏里长按走位无法区分。
6. **`pain_keymap.json` 的 dev/wheel 坐标没有接进分类**：现版本不含键码，只做了「若将来
   写成 `{vk: action}` 就直接用」的分支；它的 8+6 坐标表仍未参与 `classify_click`。
7. **npz 的 actions 仍是「帧对齐后的单值」**：按住走的持续时间信息没进样本，
   `HOLD_*` 那类动作这次没生成。

---

## 五、改动清单（一句话）

| 文件 | 位置 | 改了什么 |
|---|---|---|
| `runtime/mumu_win.py` | 1-12, 45-52, 57-75, 77-124, 295-305 | 雷电+MuMu 双宿主识别；修 NameError；类名/标题/面积打分 |
| `runtime/human_rec.py` | 25-45, 71, 85-89, 124-176, 340-568, 571-651, 659-668, 672-712, 720-740, 751-760, 792-806 | keymap 解析 + 起 KeyTracker + keyseq 合并 + meta.keys + 防空帧/设备号 |
