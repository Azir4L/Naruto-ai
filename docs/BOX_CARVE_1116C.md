# BOX_CARVE_1116C —— 90464 框表 carve（task-8）中途停机记录

**状态：未完成。** 因用户「电脑快没电」停机指令（lead m01335）在准备阶段中断。
**本轮写入的文件：0 个。** `models/box_tables/boxes_90464.json` 仍是原样 95 B（mtime 2026-11-16 15:01:04），未备份、未覆盖、未新建 `carve_once.py`。

---

## 0. 一句话结论

carve 没能开始，卡在**前置条件**上：`addr_live.ensure()` 报 `NotInBattle` —— 设备里游戏进程在（pid 5620），但内存里**没有 KHTransform 坐标结构**，即游戏停在登录页/主城/加载页，不在战斗场景。没有 actor 地址就无从 carve。

---

## 1. 任务板核对

`team_task_list` 实测返回只有 task-1…task-7（task-1/3/5/7 completed，task-2/4/6 in_progress）：

| id | rev | status | owner | subject |
|---|---|---|---|---|
| task-5 | 3 | completed | panelist | 面板：延迟优化 + CD 真值 + 判定框复核 |
| task-7 | 3 | completed | panelist | 判定框：修复 90464 框表为空 + 面板画飞行物/道具攻击框 |

**task-8 不在任务板上**（`team_task_list` 无此 id）⇒ 无法 claim，也没有 revision 可 complete。lead m01242 的内容已全部读过并照做。

---

## 2. 已完成的部分（只读诊断，全为实测数字）

### 2.1 起始故障：adb 设备通道整体挂死

23:37 第一次探测，四路设备桥全部「TCP 能连、命令无响应」：

~~~
port 9703  4029 ms  ERR TimeoutError: timed out
port 9704  4001 ms  ERR TimeoutError: timed out
port 9705  4001 ms  ERR TimeoutError: timed out
port 9701  4000 ms  ERR TimeoutError: timed out
~~~

同刻 `addr_live.ensure()` 失败：

~~~
[addr] ⚠ adb 命令失败 ['shell', 'pidof com.tencent.KiHan'] → TimeoutExpired ... timed out after 3.0 seconds
[addr] ⚠ adb 命令失败 ['shell', 'ps -A -o PID,NAME'] → TimeoutExpired ... timed out after 4.0 seconds
RuntimeError: 游戏进程不在（pidof 空）
~~~

`adb -s emulator-5554 shell "echo ALIVE"` 超过 25 s 无返回（Start-Job + Wait-Job 实测），但 `adb forward --list` 正常返回 5 条转发、`adb devices` 显示 `emulator-5554  device`。⇒ 卡在 adb server ↔ adbd 通道，不是转发丢失。

### 2.2 修复步骤与实测结果（可复用）

| # | 命令 | 结果 |
|---|---|---|
| 1 | `adb kill-server` + `adb start-server` | 设备变 `offline`，`forward --list` 清空 |
| 2 | `adb -s emulator-5554 reconnect` | `reconnecting emulator-5554 [device]`；3 s 后 `devices` 回到 `device` |
| 3 | `adb -s emulator-5554 shell "pidof com.tencent.KiHan"` | `5620`（游戏在跑） |
| 4 | `adb -s emulator-5554 forward tcp:970N tcp:970N`（N=1..5） | 5 条转发全部重建 |
| 5 | 逐口 ping `P` | 9703 `OK 5620` 19 ms、9704 `OK 5620` 2 ms、9705 `OK 5620` 11 ms、**9701 仍超时 4002 ms** |

**教训：`adb kill-server` 会连带清空 `adb forward`，必须手工重建 9701-9705，否则 nrtread 各口全部装死。**（9701 = nrtact，只走 tap/滑动；本次 carve 只走 9705，不受影响。）

设备侧守护进程仍在：`nrtact 18555` / `nrtread 18596, 18637, 18676`（`ps -A | grep nrt` 实测）。

### 2.3 真正的卡点：NotInBattle

桥修好后跑 `.tmp/carve_probe1.py`（内部调 `A.ensure(verbose=True)`）：

~~~
[addr] ⚠ rd(0x71bebda27010, 8) 只读到 0 字节：... B 0x71bebda27010,8 -> unreadable
[tf] self 侧 tf=0x71bebda27000 反指针不自证
[addr] 开始动态定位 pid=5620（约 2~3 min）
[addr] 待扫段 446 个 / 1260 MB（跳过 >64 MB 段）
[scan] 完成：sig9 0 / 1260 MB / 64.3s
addr_live.NotInBattle: sig9 无候选（扫了 1260 MB / 446 段）：当前进程里没有 KHTransform 坐标结构。
最常见原因=游戏停在登录页/主城/加载页，没有进战斗场景。
~~~

`models/addr_live.json`（mtime 22:22:21）里缓存的 self tf 指针 `0x71bebda27000` 已失效（反指针不自证），全量重扫 1260 MB 仍 0 命中 ⇒ **会话已离开战斗场景**。

---

## 3. 未完成的部分（下次从这里接着做）

1. **先确认在训练场**：`adb shell dumpsys window | grep mCurrentFocus` 应命中 `com.tencent.KiHan.MainActivity`，并肉眼/截图确认在训练场；否则先跑 `runtime/relaunch.py` 拉回。
2. **重跑 `A.ensure()` 拿 actor**：`.tmp/carve_probe0.py` 可直接复用（只打印不写盘）。
3. **验 clips 数**：`.tmp/carve_probe1.py` 已写好完整版——打印 `clipsDataList` / `clipsData(dict)` 两个指针、list size、逐 clip 的 `name / totalframes / renderframes / nkf`。**这一步还没成功跑过**（被 NotInBattle 挡在 `ensure` 那一行）。
4. **让佐助打一套再重读**（lead 假设）：relay act1 9/10/11/12、间隔 0.6 s，然后对比 count 变化。
5. **落盘**：用现成的 `py -u runtime/carve_boxes.py --side self --out models/box_tables`，无需新写 `carve_once.py`。**先备份**：`Copy-Item models\box_tables\boxes_90464.json models\box_tables\boxes_90464.json.bak.empty`。
6. **验收**：`py -c "import sys;sys.path.insert(0,'runtime');import box_live as BL;c=BL.load('90464');print(len(c), sum(1 for k in c if c[k].get('atk_keys')))"`，期望 clips≥10 且 with_atk≥3。

### 3.1 待验证的假设（不得当结论用）

「上次空表是因为 clips 没加载 / 取到了没在用的 actor 实例」—— **【需核实】**。
间接线索：`models/box_tables/boxes_90464.json` 内容为单个 `idle` clip、`totalframes=48`、`renderframes=48`、`nkf=0`、`frames=[]`，说明 `carve_actor()` **跑通了**（能读 club 名与帧数），只是没读到任何 keyframe。`runtime/carve_boxes.py:271` 的 `entries = _dict_entries(p, kf)` 返回空，可能是 (a) `kf` 指针为空，(b) Dictionary 布局偏移与实机不符。这两种与「clips 没加载」是**不同**根因，必须靠第 3 步的逐 clip `nkf` 打印来区分。

---

## 4. 对照物：同一脚本对 90011 是成功的

`models/box_tables/boxes_90011.json` = 208739 B；`box_live.load("90011")` → clips=82、with_atk_keys=24、atk keys 合计 58；其中 `90011_attack1:[3]`、`attack2:[4,6,7,8,11,13,14,15]`、`attack3:[3,4,5]`。
⇒ 90464 空表**不是代码不支持**，是数据/时机问题（该实测见 `docs/BOX_1116C.md` `5.1）。

---

## 5. 停机时环境状态（交接用）

| 项 | 状态 |
|---|---|
| 游戏进程 | pid **5620**，存活 |
| 场景 | **不在战斗场景**（sig9 全扫 1260 MB，0 命中） |
| adb | server 已重启，`emulator-5554  device` |
| 转发 | 9701-9705 已手工重建；9701 无响应，9702/9703/9704/9705 正常 |
| 面板 8771 | **无监听**（`Get-NetTCPConnection -LocalPort 8771` 为空）—— 上一轮 PID 27688 已消失，下次需重新拉起 |
| `runtime/monitor.py` | 108764 B，mtime 23:25:39（task-7 定稿版，**本轮 0 改动**） |
| `models/box_tables/boxes_90464.json` | 95 B，mtime 15:01:04，**未改动** |

---

## 6. 临时脚本（都在 .tmp/，可复用）

- `.tmp/carve_probe0.py` — 只打印 `A.ensure()` 的 pid / self.actor / opp.actor，不写文件
- `.tmp/carve_probe1.py` — **重点**：打印 clipsDataList / clipsData 指针、list size、逐 clip 的 name / totalframes / renderframes / nkf
- `.tmp/port_ping.py` — 逐口 ping `P`，判断设备桥死活
- `.tmp/nrt_probe.py` — 单口连接 + `read_i32` 计时

---

## 7. 诚实标注

- 本文数字全部来自本轮实测命令输出，无估算、无编造。
- 「上次空表根因」= **【需核实】**，见 `3.1。
- task-8 不在任务板上，本任务**未能 claim / complete**。
