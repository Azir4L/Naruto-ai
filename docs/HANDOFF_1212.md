# 新会话交接单（2026-12-12 00:05，**2026-12-13 00:15 大改：obs44 已接全链**）

> 这份是**给下一个会话的第一页**。读它 3 分钟，再决定要不要翻 STATE/DEAD_ENDS。
> 用户两次明确要求「做好所有落地工作，以便我能在新会话无缝衔接」（m16269 / m07830）。

## 0. 三十秒版

1. **先读本文件 → 需要细节只读 `STATE.md` 的 §27（最新暂停点，obs44 接线）与 §26（观测链全内存化），
   `DEAD_ENDS.md` 的 N/O/Q/Y/Z 节。**
   **别通读 STATE.md（1300 行）和 docs/ 其它 74 个文件。**
2. **开工只跑一条**：双击项目根的 `一键开工.cmd`（等价 `py -u scripts/start.py`）。
   它打印 adb/pid/通道 → build 耗时 → 3 帧 p50 → 双方 hp/orbs/pos/CD → observe 的 v24。
2. **`runtime/adb_path.py` 已修好**：本机有两个模拟器（MuMu + 雷电），两者的 adb 都报 `emulator-5554`，
   旧版把 MuMu 排第一 → `pos_mem.ADB` / `addr_live.ADB` 全指向 MuMu（那台上没有游戏），
   造成**连续三天**「Transform 扫不到 / 坐标恒 0 / 血量读不出」的假象。现在 `find_adb()` 会实测
   `pidof com.tencent.KiHan` 挑出**看得见游戏的那台**，实测返回 `D:/leidian/LDPlayer14/adb.exe`。
3. **游戏 pid 极不稳定**（本轮实测 2110 → 31549 → 32738，每几分钟一次）。任何带 pid 的结论/缓存都必须写 pid。
4. **别连续跑 `nrtunity --scan` 全量扫描** —— 本轮因此把游戏打崩两次（SIGSEGV，见 DEAD_ENDS N2）。
5. 当前主线任务：**全内存观测 + 对手 CD 进模型**（人间道 UI 路线已被用户否掉），见 §3。

## 1. 本机环境（改过的部分用 ★ 标）

| 项 | 值 |
|---|---|
| 项目根 | `<PROJECT_ROOT>` |
| ★ adb 可执行 | `D:/leidian/LDPlayer14/adb.exe`（**唯一正确**，由 `adb_path.find_adb()` 自动挑） |
| ★ 设备 | `emulator-5554`（雷电）。MuMu 也报同一个 serial，**别用 serial 判断是哪台** |
| ★ 判据 | `adb shell pidof com.tencent.KiHan` 有输出 = 这台是对的 |
| 游戏包 | `com.tencent.KiHan`（注意和 `:xg_vip_service` 区分） |
| 设备上的工具 | `/data/local/tmp/{nrtread,nrtact,nrtunity,nrtcap,nrtcd,nrtmeta2,nrtclass}`（**必须绝对路径**） |
| 通道 | 9703 nrtread（内存读）、9701 nrtact（动作注入），起法见 §2 |
| 截图 | `adb shell screencap -p /sdcard/x.png` + `adb pull C:\Temp\x.png`（**不能 pull 到中文路径**） |

## 2. 每次开工先跑这一条

双击项目根的 `一键开工.cmd`（用户约定：不写代码只要一键）。等价命令：

```powershell
cd <PROJECT_ROOT>
py -u scripts\start.py
```

它依次打印：**adb 指向 / pid / 前台 Activity / 9701+9703 / `live_fast.build()` 耗时（失败会给出三种原因与对策）/ 3 帧 p50 / 双方 hp·orbs·pos·aid / 9 槽 CD 的 left·total·ready / `nrt_env.observe()` 的 24 维 + check + src·dist + opp_cd 槽数**。

只要通道断了（9701/9703 不 OPEN），先跑 `py -u .tmp\_chan3.py`。
实测输出样例（2026-12-12 00:12，游戏在练习场）：
```
[adb] D:/leidian/LDPlayer14/adb.exe  serial=emulator-5554
[pid] 32738
[focus] mCurrentFocus=Window{85f4402 u0 com.tencent.KiHan/com.tencent.KiHan.MainActivity}
9701 OPEN / 9703 OPEN
orb_field.json pid=2110 STALE ... 六项全 STALE（当前 pid 32738）
[像素] 奥义点 self=4 opp=2  ok=True
```

端口 CLOSED 才需要跑通道脚本 `py -u .tmp\_chan3.py`（幂等，重复跑无副作用）。手搓版：
```powershell
$ADB='D:\leidian\LDPlayer14\adb.exe'
& $ADB forward --remove-all; & $ADB forward tcp:9701 tcp:9701; & $ADB forward tcp:9703 tcp:9703
& $ADB shell "su -c 'killall -9 nrtread nrtact' </dev/null"
& $ADB shell "su -c 'nohup /data/local/tmp/nrtread --tcp 9703 >/data/local/tmp/nrt.log 2>&1 &' </dev/null"
& $ADB shell "su -c 'nohup /data/local/tmp/nrtact --tcp 9701 >/data/local/tmp/act.log 2>&1 &' </dev/null"
```
## 3. 当前主线：全内存观测（**已推翻「人间道 UI 像素」路线**）

~~对手 CD 只能靠人间道 UI 像素~~ → **内存直读已打通，对手 CD 是真值**（2026-12-12 23:00 起）。

用户 m06201 原话：「我不明白你要用人间道ui干嘛？这个又不是通用的，你要做的不应该是读内存找CD和位置这些数据吗？」
用户 m06864：「先不管这些特殊机制吧，先把基本的观测维度弄好，并且保证实战也能迅速建立观测。」

**现状（全部实测，详见 `STATE.md` §26）**

| 项 | 状态 | 入口 | 实测 |
|---|---|---|---|
| 双方血量 | ✅ 内存 | `live_fast` `frame()` → `self/opp['hp']` | 与像素一致 |
| 双方世界坐标 | ✅ 内存 | `frame()` → `self/opp['pos']`（`tf+0x20` 九槽，slot0/1/2=x,y,z） | 稳定 |
| 双方奥义点 | ✅ 内存 | `frame()` → `self/opp['orbs']` / `['orbs_max']` | 与 orb_px 6/6+8/8 一致 |
| 我方 9 槽 CD | ✅ 内存 | `frame()` → `self['cd'][slot]` = {total,left,sec,ready,used,why} | 递减实证 |
| **对手 9 槽 CD** | ✅ 内存 | `frame()` → `opp['cd'][slot]` | 递减实证（每 0.1 s 掉 3 帧） |
| 对手 CD 进观测 | ✅ **全链已通** | 采集 `autoplay` 写 `obs44` → 建集 `--use-obs44` → 运行时 `build_in(in_dim=44)` | check44 True；采集 6/6 行有 44 元素 |
| 每帧耗时 | ✅ | `Fast.frame()` 2 次 adb 往返 | **40~60 ms** |
| 首次 build | ✅ | `Fast.build()` | 冷 3.4 s / 暖 0.3 s |

**下一步唯一一件事**（STATE §27.6）：采一批**真实** obs44 日志（`--run N`）跑一轮 pipeline，
看 balacc 是否 > 2σ（0.0064）。接线本身已完成（§27.3 有 13 处落点表），不要再改。

obs44 的边界（务必记住）：它是 `obs34 + 对手 10 位`，**不是** obs42 的超集（没那 6 扩展维 + 2 空气维）。
想同时要扩展维就走「再开 obs52 = obs42 + 对手10」，等 obs44 有结论再说。

**已经确定能用的东西**（别重做）：
- 自己的奥义点：`runtime/orb_mem.py`，结构签名 + 跳变收敛，0.7 ms/次（`models/orb_field.json`，注意 pid）。
- 双方血量：像素法可靠（见 STATE §6.6 / DEAD_ENDS C）。内存地址**不可靠**（见 §4）。
- 全忍者离线 CD 表：`models/skillgroup_cd.json`（3,584 忍者）+ `runtime/cd_table.py`，用户已验收三条全对。
- 真人操作语料：`data/rec_actions.jsonl`（173,860 条按键 / 336 场 / 20 小时）。

## 4. 现在**不能**做的事（本轮实测出来的，别再试）

1. **连续 `nrtunity --scan --loose --limit 400000`**：单次 1.4~1.6 s、吐 11~13 万个 transform、
   输出 3~6.6 MB。连跑 3~4 次后游戏 SIGSEGV（`fault addr 0x4000206a5980` 落在 libil2cpp 段；
   另一次是 `je_large_dalloc` 堆损坏）。**要扫就一次，扫完把候选存盘，别反复扫。**
2. **拿旧 npz / 旧缓存地址去新时刻验证**：pid 一变全废（本轮 pid 换了 3 次）。
3. **SIGSTOP 冻结 + 4.3 GB 全量快照连做**：会把游戏拖进 ANR（上一轮已经踩过）。
4. **练习场做伤害因果标定**：木桩会自己回血，开 `禁止回复` 也挡不住复位回满。
5. **靠 BACK 键导航**：主界面必弹「是否退出游戏」对话框，且它吞掉后续所有 tap。
6. **自己写遍历全部 rw 段的 Python 扫描**（`dd` 逐段读回 PC 再 `find`）：17:42 那次 SIGSEGV
   就是这么来的（扫 327 段 / 2623 MB）。要扫一律走设备侧 `dd | grep`。
7. **`nrtclass` / `nrtread` 反复枚举**：2026-12-12 19:3x 那一串 `signal 9` 自杀就是它触发的。
   现在读内存一律用 `runtime/mem_dd_reader.py`（裸 `dd` 读 `/proc/PID/mem`，40 次 ×8 MB 压测无事）。
8. **手写 OLD 文本去 patch 大文件**：改 `nrt_env.py`/`cd_live.py` 前必须先 `read` 目标行段再拼 OLD，
   否则 `AssertionError: ('old', 0)`。改 `.md` 大文档一律 `io.open(p,'a')` 追加，**不要整篇覆盖**。

## 5. 已确认可用的观测通道（全绿，2026-12-12 23:50）

| 通道 | 状态 | 入口 |
|---|---|---|
| 自己奥义点 | ✅ 内存 0.5 ms | `live_fast` → `self['orbs']`（`orb_mem` 降为兜底） |
| 双方血量 | ✅ 内存 | `live_fast` → `self/opp['hp']` |
| 双方世界坐标 | ✅ 内存 | `live_fast` → `self/opp['pos']` |
| 我方剩余 CD（9 槽） | ✅ 内存 | `live_fast` → `self['cd']` |
| **对手剩余 CD（9 槽）** | ✅ 内存 | `live_fast` → `opp['cd']` |
| 对手 CD 进观测向量 | ✅ **全链通** | `obs_opp.to44` + `autoplay` 的 obs44 列 + `build_in(obs44=)` |
| 技能总 CD 离线表 | ✅ 查表 | `runtime/cd_table.py --ninja <id>` |
| 真人动作标签 | ✅ 离线 | `data/rec_actions.jsonl` + `runtime/rec_vkey.py` |

## 6. 坐标口径（已落地，勿再扫）

~~需要扫 transform 做前后差分~~ → **不用了**。`live_fast.T['self']['tf']` / `['opp']['tf']` 是
`KHTransform` 实例，`tf+0x20` 起九槽 float：**slot0/1/2 = x, y, z**（Q32.32 高 32 位是整数部分）。

- 实测自方 `(-5.0,-2.0,-2.0)` / 对手 `(4.0,-2.0,-2.0)`，走动时数值连续变化，静止时不动。
- `nrt_env.observe()` 的 `loc.src` 恒为 `mem:pos_live`，`dist` 用 `FN.ground_dist` 现算。
- ⚠ `tf+0x80`（`m_position`）**不是 Vector3**，别拿它当坐标；只用 `+0x20`。

## 7. 用户是谁 / 怎么跟他说话

- 决斗场高手，**不写代码**。要他做的事必须是一键 `.cmd` 或一句人话。
- 他的判断优先于任何指标。他说「这不是人打的」就以他为准，原话写进 `docs/REWARD_ALIGN_LOG.md`。
- 他刚说「总是崩溃」——是在说我反复扫内存把他游戏搞崩了。**下次开工先道歉一句，然后别再扫。**

## 8. 这一轮改了什么（全部已落盘、已实测）

### 8.1 2026-12-13 00:15：obs44 接全链（本轮）

- `runtime/autoplay.py` —— 5 处：`_opp_bits` 初始化 / `cd_bits_from_snap(_snap0,'opp')` /
  `v44` 组装（None→0.0）/ `pend.append` 加 `'obs44'` / `_flush` 白名单加 `'obs44'`；
  另改门条件 `(v42 is not None or v44 is not None)` 并把 `obs44=v44` 传给 `build_in`。
- `runtime/bc_actor.py` —— `OBS44_DIM=44`；`build_in(..., obs44=None)` 加 44 分支。
- `train/build_bc_atk.py` —— `--use-obs44` 参数、与 42/50 互斥硬失败、`DIM,KEY=44,'obs44'`、
  打印「我方 CD 均值 / 对手 CD 均值」、`ds_meta` flags 加 `use_obs44`。
- `scripts/start.py` —— 末两行新增 obs44 自检（`obs44=44 check44=True` + 对手 10 位）。

### 8.2 2026-12-12 23:50（上一轮）

新增：
- `scripts/start.py` + `一键开工.cmd` —— 一键开工自检，用户双击即可。
- `runtime/obs_opp.py` —— 对手 CD 观测视图（obs44），`to44(obs34, opp_cd_bits(st))`。

改动：
- `runtime/cd_live.py` —— `AID_SLOT` 里 **37/38 互换**（实测 aid 38 = 玩家口中的「技能一」）；
  `locate()` 改成「扫 KHBattleScene klass → scene+0xc8 → pmgr → List 反向下行」+ 设备侧 8 路并行
  `dd | grep -a -b -o -F -f` 分级短路（大段先扫）。**这修掉了「长按复位后 build 永久失败」。**
- `runtime/live_fast.py` —— 奥义点两级解码（`P_ORB=0x60 / P_ORB_MAX=0x68`）；
  `judge()` 修「复位后时钟帧号回退导致 TypeError」。
- `runtime/nrt_env.py` —— `_live_snap()` 接 `live_fast`（复用实例，失败才重建）；
  奥义点主路径换成内存（`chakra_self/chakra_opp`）。observe p50 从 420 ms → **54 ms**。
- `runtime/mem_dd_reader.py` —— `expand` 默认 False；按 `gap=65536` 同段合并页；
  BinRd 修 PTY `onlcr` 把 `\n` 撑成 `\r\n` 导致的**整帧字节错位**（这是曾经 locate 全 scene-bad 的真凶）。
- `runtime/adb_path.py`（更早一轮）—— 雷电优先 + `_sees_game()` 实测挑选。

## 9. 本文件的维护

- 新的暂停点写进 `STATE.md` 的最末一节（现在是 **§27**），不要改历史节。
  追加方式：`io.open(p,'a',encoding='utf-8')`，**不要整篇覆盖**（2026-12-12 00:09 用 tools.write 把
  DEAD_ENDS 从 537 行压成 4 KB 过，靠会话日志才恢复）。
- 本文件 2026-12-13 00:15 最后一次大改：obs44 从「视图就绪」改为「全链通」。
- **下次开工只需读本文件 + `STATE.md` §27 + §26**，其余按需 grep。
