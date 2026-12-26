# 人工采集链独立验收（2026-12-07 · 雷电14）

- 验收人：verifier2（独立复算式验收：所有数字均本机实跑，不复用任何人的口述结论）
- 验收对象：runtime\human_rec.py / runtime\mumu_win.py（humfix 2026-12-07 的修复）
- 验收时点：2026-12-07 20:28:46 (+08:00)
- 被验文件指纹（验收时点，之后 3 分钟内未再变动）：

| 文件 | SHA256(前16) | 大小 | mtime | 行数 |
|---|---|---|---|---|
| runtime\human_rec.py | 4967180D4F0513D7 | 35917 B | 20:25:24 | 867 |
| runtime\mumu_win.py | 5A998BDAB1C63A23 | 11506 B | 20:18:59 | 308 |

过程留痕：humfix 20:20:20 的中间版 human_rec.py（SHA256 前16 = E719509178985CC8）我实测出致命时间基 bug（落盘 npz 的 actions 全为 still），他在 20:25:24 版修掉；下面 V1/V2/V4 的最终结果都在 20:25:24 版上重跑过，失败版证据保留在 V6-①。

环境：雷电 14（D:\leidian\LDPlayer14），adb 设备 emulator-5554，前台 com.tencent.KiHan/MainActivity，py = Python 3.11.9。

---

## V1 语法编译 — PASS

~~~powershell
py -m py_compile runtime\human_rec.py runtime\mumu_win.py
~~~

输出：

~~~
V1_EXIT=0
~~~

stderr 为空，两文件均可编译。

---

## V2 窗口识别 — PASS（hwnd 与题面一致；content 尺寸符合题面口径，但与真实画面区不符，见 V6-③）

~~~powershell
py -u runtime\mumu_win.py
~~~

输出：

~~~
hwnd      = 6753794
class     = LDPlayerMainFrame
title     = 雷电模拟器
client    = (27, 23, 1693, 969)
content   = (27, 31, 1693, 952)
cursor    = (495, 543)
attack(h) = (1574, 824)
skill1(h) = (1425, 880)
summon(h) = (1614, 258)
scroll(h) = (1618, 427)
stick(h)  = (291, 771)
V2_EXIT=0
~~~

判定依据：
- 6753794 == 0x670e02，与题面给的 hwnd 完全一致。
- content == (27,31,1693,952)，符合题面「约 1693x952」。
- 新代码：mumu_win.py:47 DEVICE_TITLES 含「雷电模拟器」；mumu_win.py:52 DEVICE_CLASSES = ["LDPlayerMainFrame","MuMuNxDevice","MuMuPlayer"]；mumu_win.py:77 find_device_window() 改为「FindWindowW 精确标题 → EnumWindows 打分（class 2 分 / 标题子串 1 分，同分取面积大者）」，旧版退路里未定义变量 best_local 的 NameError 隐患已消除（改成 best = [None, -1, 0] 列表）。

---

## V3 坐标映射独立核算 — PASS（算式自洽）；【需核实】映射基准本身与真实画面区不一致

我自己写的断言脚本 .tmp\v3_map.py：按钮常量**独立抄自** human_rec.py:92-113（不从被验模块 import，避免用它自己的常量给自己打分）。

~~~powershell
py -u .tmp\v3_map.py
~~~

输出：

~~~
hwnd = 6753794 hex = 0x670e02
client_rect  = (27, 23, 1693, 969)
content_rect = (27, 31, 1693, 952)
GAME_W,GAME_H = 2560 1440  content_scale = 0.661328 x 0.661111

name        game(lx,ly)      host(hx,hy)      in_cl  in_ct
attack      ( 2340, 1200) -> ( 1574,  824)     True   True
skill1      ( 2115, 1285) -> ( 1425,  880)     True   True
skill2      ( 2013, 1070) -> ( 1358,  738)     True   True
skill3      ( 2285,  900) -> ( 1538,  626)     True   True
substitute  ( 1682, 1255) -> ( 1139,  860)     True   True
summon      ( 2400,  344) -> ( 1614,  258)     True   True
scroll      ( 2407,  600) -> ( 1618,  427)     True   True
STICK_C     (  400, 1120) -> (  291,  771)     True   True

ASSERT_ALL_INSIDE_CLIENT  = True
ASSERT_ALL_INSIDE_CONTENT = True
round-trip max err (game px) = 1.2351
corner(0,0)       -> (27, 31)
corner(2560,1440) -> (1720, 983)
半径换算到虚拟化像素: {'attack': 79.4, 'skill1': 69.4, 'skill2': 62.8, 'skill3': 66.1, 'substitute': 46.3, 'summon': 56.2, 'scroll': 56.2}
摇杆圈半径换算: 99.2   拖动死区45: 29.8
~~~

结论：
- 8 个点（普攻 + 其余 6 个按钮 + 摇杆中心）全部落在 client 区 (27,23)-(1720,992) 内，也全部落在 content 区内；host_to_game(game_to_host(p)) 最大误差 1.24 game px（等于 1 个虚拟化像素的量化误差），说明映射函数本身可逆、自洽。
- 【需核实】基准区是错的：content_rect 用「主窗口 client 等比缩放」，而雷电的真实游戏画面在子窗口 RenderWindow 里（V6-③ 有像素铁证）。按真实区重算，7 个按钮读数偏差 44.6~70.0 game px（普攻 59.2 / 技能1 53.6 / 技能2 53.4 / 技能3 60.9 / 替身 44.6 / 通灵 70.0 / 密卷 66.8，摇杆中心 25.0）。全部仍在各自半径内（最紧的通灵已吃掉 82% 半径），不会当场点空，但余量被系统性吃掉。

---

## V4 KeyTracker 是否真被 main() 启用 — PASS（实例化 + 传参 + 端到端产动作，三项都实测）

### V4-a 代码位置（文件:行号，final 20:25:24 版）

runtime\human_rec.py：

| 位置 | 内容 |
|---|---|
| human_rec.py:738 | ktrack = KeyTracker(hwnd, hz=args.hz) if args.keys else None |
| human_rec.py:740 | ktrack.start() |
| human_rec.py:785 | seq = to_actions(track.clicks, track.moves, keyseq=keyseq) |
| human_rec.py:328 | def keys_to_actions(events, keymap, min_gap=0.045) |
| human_rec.py:470 | def parse_kmp(path) |
| human_rec.py:554 | def find_kmp() |
| human_rec.py:565 | def resolve_keymap(path=None) |

旧版是 seq = to_actions(track.clicks, track.moves)（无 keyseq 形参），且 KeyTracker 类存在但 main() 从未实例化 —— 这两处是真改了。

### V4-b dry-run 8 秒

~~~powershell
$env:NRT_ADB="D:\leidian\LDPlayer14\adb.exe"
py -u runtime\human_rec.py --dry-run --seconds 8
~~~

输出：

~~~
窗口 6753794  class=LDPlayerMainFrame  title=雷电模拟器
内容区 (27,31) 1693x952
键位表：来源=kmp，解析到 12 个键
  来源文件：D:\leidian\LDPlayer14\vms\customizeConfigs\com.tencent.KiHan_2560x1440(火影).kmp
  kmp 命中：desc 8 / geom 0 / wasd 4 / 丢弃 17（共 26 条）
  7→attack  SPACE→substitute  I→skill2  U→skill1  J→attack  K→scroll  L→summon  O→skill3  W→N  D→E  S→S  A→W
准备 3 秒…
视频通道：adb=D:\leidian\LDPlayer14\adb.exe  serial=emulator-5554
● 开始录制（8 秒）
画面 286 帧 / 8.0 秒（空帧 0）
鼠标采样 1690 次，其中窗口内 1690 次（100%）
键采样 1584 次，其中窗口内 1584 次；按键 down/up 事件 0 条 → 动作 0 个
KeyTracker 线程采样数 1584（>0 即证明它真的在跑）
识别到 1 个动作（鼠标 2 + 键盘 0，合并去重后）
动作分布: {'still': 286}
V4_EXIT=0
~~~

### V4-c 真按键注入 → KeyTracker → keys_to_actions（我自己的脚本 .tmp\v4b_inject.py）

不满足于「线程采样数 > 0」，用 keybd_event 注入 J/U/I/O/SPACE/K/L/W/7，看是否逐个变成动作：

~~~
hwnd = 6753794 0x670e02
is_foreground = True
keymap src = kmp  keys = 12
采样 samples = 565  inside_samples = 565
事件 events = 18
    1796646139.138 down 0x4A J
    ...
    1796646140.683 up   0x37 7
keys_to_actions -> 9 个动作:
    1796646139.138  9 attack      key:J
    1796646139.318 10 skill1      key:U
    1796646139.504 11 skill2      key:I
    1796646139.687 12 skill3      key:O
    1796646139.866 13 substitute  key:SPACE
    1796646140.045 16 scroll      key:K
    1796646140.228 15 summon      key:L
    1796646140.411  0 N           key:W
    1796646140.590  9 attack      key:7
~~~

### V4-d 真录制 10 秒 → 落 npz → 下游装载（.tmp\v4c_e2e.py）

~~~
● 开始录制（10 秒）
画面 355 帧 / 10.0 秒（空帧 0）
键采样 2013 次，其中窗口内 2013 次；按键 down/up 事件 14 条 → 动作 7 个
识别到 7 个动作（鼠标 0 + 键盘 7，合并去重后）
动作分布: {'still': 326, 'attack': 5, 'skill3': 5, 'skill1': 4, 'skill2': 4, 'scroll': 4, 'summon': 4, 'substitute': 3}
已保存 .tmp\v4_rec.npz（355 帧）
main() rc = 0
frames (355, 90, 160, 3) uint8 / actions (355,) int64 / numeric (355, 32) float32
unique actions = [8, 9, 10, 11, 12, 13, 15, 16]
counts = {8: 326, 9: 5, 10: 4, 11: 4, 12: 5, 13: 3, 15: 4, 16: 4}
~~~

判定：PASS。KeyTracker 被 main() 实例化并 start（738/740），keyseq 进了 to_actions（785），7 个按键全部落地为 7 种不同动作标签，不再是「起了线程但产不出动作」。

---

## V5 键位表解析独立复核 — PASS（desc 路线可用；geom 路线是死代码，见 V6-②）

我自己的最小解析器 .tmp\v5_verify.py：只用 stdlib json，自己按 x/10000*2560, y/10000*1440 换算画布，自己按 human_rec 的 BTN_GAME/BTN_RADIUS/摇杆圈复刻 classify_click 判定。

### V5-a com.tencent.KiHan_2560x1440(1).kmp（28776 B，38 条）

~~~
idx  class                vk   #pts  desc             kmp_center        game_xy(画布)      classify
0    ClassKeyboardCurve   192  4     暂停             ( 9751.0,  333.0) ( 2496.3,   48.0) None      d=311.3
1    ClassKeyboardDisc    -    -     (disc)           (1709.0, 7672.0) -                 STICK {'upKey':87,'rightKey':68,'downKey':83,'leftKey':65}
2    ClassKeyboardPoint   112  1     表情展开         (  333.0, 4144.0) (   85.2,  596.7) None      d=1727.1
3    ClassKeyboardPoint   113  1     表情             (  871.0, 4144.0) (  223.0,  596.7) None      d=1600.6
4    ClassKeyboardCurve    76  3     技能3            ( 8997.0, 6038.0) ( 2303.2,  869.5) skill3    d=35.6
5    ClassKeyboardCurve    75  2     普通攻击         ( 8940.0, 8205.0) ( 2288.6, 1181.5) attack    d=54.6
6    ClassKeyboardMacros   82  1     通灵             ( 8993.0, 2404.0) ( 2302.2,  346.2) None      d=97.8
7    ClassKeyboardMacros   69  1     密卷             ( 8993.0, 4066.0) ( 2302.2,  585.5) None      d=105.8
8    ClassKeyboardMacros   70  1     仙人兜白天/黑夜切换 ( 3732.0, 8367.0) (  955.4, 1204.8) None   d=728.3
15   ClassKeyboardMacros  221  1     右划动           ( 8319.0, 9044.0) ( 2129.7, 1302.3) skill1    d=22.7
16   ClassKeyboardCurve    32  2     替身             ( 6775.0, 8944.0) ( 1734.4, 1287.9) substitute d=61.9
17   ClassMouseDisc        74  1     技能1            ( 7805.0, 8859.0) ( 1998.1, 1275.7) None      d=117.3
33   ClassKeyboardMacros   71  1     下划动           ( 8026.0, 7725.0) ( 2054.7, 1112.4) skill2    d=59.4
36   ClassMouseDisc        73  1     技能2(可划动)    ( 8010.0, 6876.0) ( 2050.6,  990.1) skill2    d=88.2
37   ClassKeyboardCurve    72  2     技能2（普通点击）( 8169.0, 6825.0) ( 2091.3,  982.8) None      d=117.2
（9~14、18~32 共 22 条宏，坐标在画布左下/中下，classify 全 None）
-> 按 10000x10000 线性画布 + classify_click 能对上动作的坐标条目 = 6（其中 2 条是「右划动/下划动」宏，属误命中）
~~~

### V5-b com.tencent.KiHan_2560x1440(火影).kmp（21113 B，26 条，用户当前在用）

~~~
15   ClassKeyboardCurve    32  2     替身     ( 6775.0, 8944.0) ( 1734.4, 1287.9) substitute d=61.9
16   ClassMouseDisc        73  1     技能2    ( 7949.0, 6897.0) ( 2034.9,  993.2) skill2     d=79.9
18   ClassMouseDisc        85  1     技能1    ( 7821.0, 8887.0) ( 2002.2, 1279.7) None       d=112.9
19   ClassKeyboardCurve    74  2     普通攻击 ( 8940.0, 8205.0) ( 2288.6, 1181.5) attack     d=54.6
22   ClassKeyboardMacros   75  1     密卷     ( 8997.0, 4073.0) ( 2303.2,  586.5) None       d=104.6
23   ClassKeyboardMacros   76  1     通灵     ( 8997.0, 2397.0) ( 2303.2,  345.2) None       d=96.8
24   ClassKeyboardCurve    79  3     技能3    ( 8997.0, 6038.0) ( 2303.2,  869.5) skill3     d=35.6
-> 按 10000x10000 线性画布 + classify_click 能对上动作的坐标条目 = 4
~~~

### V5-c 结论：几条键能对上动作

| 指标 | (1).kmp（旧键位） | 火影.kmp（当前在用） |
|---|---|---|
| keyboardMappings 总数 | 38 | 26 |
| 按几何（10000 画布 + BTN_RADIUS）能对上动作 | 6（含 2 条划动宏误命中） | 4（技能1 差 112.9 > 105 掉；通灵/密卷靠 desc 救回） |
| 按 human_rec 的 desc 路线实际产出 | by_desc 9 + wasd 4 = 13 键 | by_desc 8 + wasd 4 = 12 键 |
| 覆盖 7 个动作 | 全 7（K=普攻 / L=技能3 / J=技能1 / SPACE=替身 / H=技能2 / R=通灵 / E=密卷） | 全 7（J=普攻 / U=技能1 / I=技能2 / O=技能3 / SPACE=替身 / K=密卷 / L=通灵）+ 1 个假映射 '7' |

- 曲线点数：技能3 3 点；普攻/替身/技能2 2 点；暂停 4 点；其余 Point 条目 1 点；Disc（摇杆）无曲线，只有 origin + radius=772（= 111.2 game px）。
- 与项目权威表 runtime\nrt_keys.py:48-66 对账：ACTION_KEY = {attack:J, skill1:U, skill2:I, skill3:O, sub:SPACE, scroll:K, summon:L} —— 与火影.kmp 解析结果完全一致，说明它选中的就是用户真实键位。

---

## V6 反向验收：假修 / 半修清单

### ① 【已修·必须记账】时间基不一致 → 整局动作全丢（20:20:20 版致命，20:25:24 版修好）

20:20:20 版我实测真录制：终端打印「识别到 7 个动作（键盘 7）」，落盘 npz 却是：

~~~
动作分布: {'still': 209}
unique actions = [8]  counts = {8: 209}
npz meta = {"clicks": 7, "hit_rate": 1.0, ...}
~~~

根因（我的诊断脚本 .tmp\v4d_diag.py 实测）：

~~~
next_frame: ts_us = 655398  ts/1e6 = 0.655  time.time() = 1796646240.072  差值 = 1796646239.417
stamps 范围 = 0.958 .. 6.967          # 相对流起点
seq_t 范围  = 1796646241.874 .. 1796646243.924   # 绝对 epoch
现状 offset=0      -> 动作分布 {'still': 145}（等价全丢）
补上 t_wall        -> {'summon':50,'N':33,'substitute':18,'skill3':14,'skill2':10,'attack':8,'skill1':6,'scroll':6}
~~~

runtime\nrtvideo.py:68 返回 int((time.time()-self.t0)*1e6)（相对），而 Mouse/KeyTracker 事件用 time.time()（绝对），相差 1.79e9 秒 → 「取上一个动作」的 while 条件永不成立 → 全部 still。20:25:24 版加 t_base = min(track.t0, ktrack.t0, cap.t0) 归一（human_rec.py:800-813），并把「取上一个动作」改成「动作窗口 [t, t+时长]」（human_rec.py:815-824，ACT_HOLD=0.30 / ACT_HOLD_MAX=1.20 / ACT_HOLD_MAX_MOVE=4.00 在 human_rec.py:126-128）。我已复验通过（V4-d 的 7 种动作）。
这条是真修，不是假修；但它属于「不复算就发现不了」的 bug —— 旧验收只看终端「识别到 N 个动作」就会判 PASS，而 npz 里其实是空的。

### ② 假修：fit_kmp_affine / kmp_to_game / coords_to_action 的「几何反查」是装饰性代码，一次都没生效

- 两个真实 .kmp 的 by_geom 恒为 0（dry-run 与 parse_kmp 一致）：火影.kmp {'entries':26,'by_desc':8,'by_geom':0,'wasd':4,'miss':17}；(1).kmp {'entries':38,'by_desc':9,'by_geom':0,'wasd':4,'miss':28}。
- 原因在 parse_kmp 自身：锚点 anchors 只能由**带 description 的条目**提供（human_rec.py:471-474），而带描述的条目在 :477-479 已经走 desc 路线；剩下「没描述且不是宏」的条目数 = 0 → 仿射投影拿不到任何增量。
- 破坏实验 .tmp\v6_geom.py：把火影.kmp 的 20 条 description 全清空写成 .tmp\nodesc.kmp 再解析：

~~~
{'entries': 26, 'by_desc': 0, 'by_geom': 0, 'wasd': 4, 'miss': 25}
keymap = {'W': 'N', 'D': 'E', 'S': 'S', 'A': 'W'}   # 7 个按钮全丢
~~~

结论：整套键位表 100% 依赖 .kmp 里的**中文字符串**（普通攻击/技能1/替身/通灵/密卷）。用户改键名、换套命名、换语言，采集链立刻退化成「只能采到 WASD」。代码里写着「锚点仿射投影 + classify_click 反查」的那套，在任何真实数据上都没跑过一次，却被当成第二层保障写进注释与日志。

### ③ 半修：content_rect() 一行没改，坐标系基准仍错（工具栏被当成游戏画面）

mumu_win.py:144-164 与 2026-11-02 版逐字相同：拿**主窗口 client（2540x1454，aspect 1.747）**等比缩放，而雷电把游戏画面画在子窗口 RenderWindow（client 2480x1395 = 精确 16:9）里，主窗口客户区还包着顶部 60px 工具栏 + 右侧 60px 边栏。

像素铁证（.tmp\v6_ncc.py，PrintWindow vs adb screencap 的 NCC）：

~~~
frame hwnd = 0x00670e02   RenderWindow = 0x00050df4
RenderWindow client = 2480x1395 ; frame client = 2540x1454
adb screencap = (1440, 2560, 3)
NCC( PrintWindow(RenderWindow)  , screencap ) = 0.9851
NCC( PrintWindow(主窗口原图)     , screencap ) = 0.4939
NCC( 主窗口按 content_rect 裁切  , screencap ) = 0.4966   (裁切 offset 0.0,12.6 size 2540x1428)
~~~

后果量化（.tmp\v6_offset.py，真实区虚拟化 (26.67,63.33) 1653.33x930 vs mumu_win 的 (27,31) 1693x952）：

| 按钮 | 半径 | 用真实坐标点 → human_rec 读回误差 | 反向 game_to_host 落点偏移 |
|---|---|---|---|
| attack | 120 | 59.2 | 60.1 |
| skill1 | 105 | 53.6 | 54.2 |
| skill2 | 95 | 53.4 | 54.7 |
| skill3 | 100 | 60.9 | 62.2 |
| substitute | 70 | 44.6 | 45.7 |
| summon | 85 | 70.0（吃掉 82%） | 71.8 |
| scroll | 85 | 66.8（吃掉 79%） | 67.9 |
| 摇杆中心 | 150 | 25.0 | — |

都还在半径内，不会马上翻车；但每个按钮的容差余量被系统性削掉一半以上。更关键：它同时是 npz meta["window"] 的来源，把错的区写进了数据集元数据。

### ④ 半修：npz 内的 meta 与项目权威契约（侧车 .meta.json）对不上，且无人消费

human_rec.py:839-857 把统计塞进 npz **内部**（meta=json.dumps(...)），字段 {source, window, clicks, hit_rate, keys:{events, actions, keymap_hits, source}}；而项目权威口径是 runtime\ds_meta.py 的**侧车** <npz>.meta.json（固定字段 file/states_shape/actions_shape/classes/n_groups/flags/git/timestamp/keys，check_npz() 缺侧车直接 SystemExit）。实测我采出的 .tmp\v4_rec.npz：

~~~
check_npz SystemExit: [ds_meta] meta-missing: ...\v4_rec.npz.meta.json（先用 write_npz_meta 补侧车）
~~~

另外 meta["clicks"] 记的是 len(seq)（鼠标+键盘合并后的动作数），hit_rate 只统计「点击落空」—— 键盘动作不计 miss，所以 hit_rate: 1.0 与 clicks: 7 两个字段**名不副实**（整场其实只有键盘动作）。下游 train\dataset.py 只读 frames/actions/numeric（numeric 实测 32 维，与 numeric32() 一致），根本不读这个 meta —— 写了等于没写。

### ⑤ 半修/污染：带描述宏被当成单键，'7' 会被记成一次「普攻」

parse_kmp 对带 description 的条目**无条件**按 desc 映射（human_rec.py:477-479），ClassKeyboardMacros 的排除只作用在「没描述」分支（human_rec.py:485）。于是：
- 火影.kmp 里 vk=55('7') desc="2+普攻（其他）" → 映射成 attack。用户按一次 7，宏实际先放技能2 再普攻，数据集只记一次 attack（V4-c 注入里 1796646140.590 9 attack key:7 就是它）。
- (1).kmp 里 '7'("1+普攻")、'8'("2+普攻") 同样被记成 attack。
- human_rec.py:483-486 的注释自称「没描述的一律丢，否则数字键 1~5 这种『1+普攻』宏会被误记成技能1」—— 意图只实现了一半，带描述的同类宏没被堵住。

### ⑥ 【需核实】find_kmp() 选「最新 mtime 的 .kmp」，与用户当前激活键位无关

human_rec.py:554-563：在**硬编码**的 D:\leidian\LDPlayer14\vms\customizeConfigs 下按 com.tencent.KiHan*.kmp 取 mtime 最大者。当前恰好选中 火影.kmp（2026-12-06 21:12）而不是 (1).kmp（2026-10-25），结果与 nrt_keys.ACTION_KEY 一致，但这是运气：
- 用户改回/另存一套键位，或雷电换安装盘符，自动探测会静默切到另一套键位且不报错。
- 建议：加一次「用 nrt_keys.ACTION_KEY 交叉校验解析结果」的硬失败，或把 --keymap 固化进采集命令。

### ⑦ 其他（不致命，记账）

- --dry-run 仍会起 screenrecord/adb + 3 秒倒计时（main() 里 cap = VideoStream(...) 早于 if args.dry_run: return 0），所以「dry-run 不崩」同时依赖 adb 通道正常。
- 15fps 采样（66ms/帧）vs 键盘 down→up 实测 85~95ms：dur 下限被夹到 0.05s，一次短按只压到 1~2 帧；更短的快速点按有整条动作落不到任何帧上的风险。
- 对齐用 t_base = min(track.t0, ktrack.t0, cap.t0)（human_rec.py:801-803）：现在 cap 先 start 所以取到流起点、正确；一旦有人把 track.start() 挪到 VideoStream.start() 之前，min() 会静默取到较早时基、给所有帧加固定偏移。应显式用 cap.t0。

---

## 总判定

**这条人工采集链现在「能采出可训练的动作标签」，但只在「用户真按键 + .kmp 里写了中文描述」这一条路径上成立。**

- 可用：窗口识别真认到 0x670e02（V2）；KeyTracker 真跑真映射，9 键→9 动作（V4-c）；desc 路线覆盖全部 7 个动作且与 nrt_keys.ACTION_KEY 一致（V5）；时间基已修并复验通过（V6-①）。
- 缺（按严重度）：① 键位表 100% 依赖 .kmp 中文 description，几何反查是死代码，换键名即全废（V6-②）；② content_rect 未修根因，鼠标路线与 meta["window"] 带 45~70 game px 系统偏差（V6-③）；③ npz meta 与 ds_meta 侧车契约不符且无人消费（V6-④）；④ 宏 '7'/'8' 被误记成普攻，污染标签（V6-⑤）。

**最严重的假修：V6-② 的 fit_kmp_affine / kmp_to_game / coords_to_action 几何反查链 —— 两个真实 .kmp 上 by_geom 恒为 0；把 description 清空后 keymap 从 12 键塌成 4 个 WASD，等于这套「锚点仿射投影」从来没工作过，却被当成「没有描述的曲线也能认出按钮」的兜底写进了注释与日志，会让下一个接手的人误以为键位解析有两层保障。**
