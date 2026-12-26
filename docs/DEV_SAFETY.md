# 设备内存读取安全边界（DEV_SAFETY）

本文记录 **2026-11-16** 一次真实崩溃取证 + 后续两次复现得到的读内存安全边界，
以及配套哨兵 `runtime/devguard.py` 的用法。目的只有一个：**让后续所有读内存的
脚本都不会把游戏扫崩**。

---

## 一、崩溃事实（不是推测）

`adb logcat -b events -d` 抓到：

```
11-16 13:16:10.047 am_proc_died: [0,2497,com.tencent.KiHan,0,2]
```

main buffer：

```
F/libc(2497): Fatal signal 11 (SIGSEGV), code 1 (SEGV_MAPERR),
              fault addr 0x4000206a5980 in tid 13910 (Thread-81), pid 2497
Process uptime: 1308s
#00-#02  /system/vendor/lib64/libhoudini.so
#03      /data/misc/temp/lib64/x86_64/libzyte.so
#04      libhoudini.so
```

崩溃前 `libtersafe.so` 栈被反复打印。`libzyte.so` 是雷鸣 VM 侧的保护库，
`libtersafe.so` 是游戏的保护模块 —— 两者交替出现，说明触发点在「大块读
`/proc/<pid>/mem`」这条路径上。

---

## 二、实测边界表

| 脚本 | 读量 | 耗时 | 结果 |
|---|---|---|---|
| `prog/locate2.py --write` | 2180 MB | 80.8 s | **安全**（连续小分块） |
| `addr_live.ensure()`（全量扫 + 反查） | 1299 MB | 87 s | **崩** |
| `ui_component.locate()` | 2622 MB | 22~53 s | **崩** |
| `.tmp/uc_diag2.py` | 1007 MB | — | **崩** |
| `nrtread` 的 `B` 协议（256 KB 切片） | 任意 | 1 ms/块 | **安全** |
| `hp_fast.verify_cache()` | 0 MB | 1~60 ms | 安全 |
| `hp_fast.find()` 单段 16 MB | 16 MB | 0.97 s | 安全 |

**结论：崩不崩不看总量，看是否触到大段整块读**（`process_vm_readv` /
`toybox dd` 一次几十 MB）。走 `nrtread` 的 `B` 协议做 256 KB 切片，读 2 GB
也不崩（`locate2.py` 就是这条路）。

---

## 三、`runtime/devguard.py` 的三个闸

```
MAX_CHUNK       = 8 MB        单块读上限
MAX_CALL        = 640 MB      单次调用上限
WIN_S / WIN_MAX = 120 s / 1500 MB   滑动窗口预算
COOLDOWN_S      = 8 s         两次大扫之间的强制间隔
```

账本落在 `naruto-ai/models/devguard.json`，**跨进程共享**，所以 `hb_live.py`、
`cd_live.py`、`autoplay.py` 三方加起来也不能超窗口预算。

接口：

```python
import devguard as DG

DG.verdict()                       # {"alive":bool,"pid":int,"win_mb":float,"crashes":[...]}
DG.assert_safe(nbytes, why)        # 超预算抛 Unsafe
DG.check(pid, why)                 # 轻量检查，返回 (ok, why)
with DG.guarded(pid, 900.0, "orb"):   # 推荐：上下文管理器，自动记账
    ...                            # 里面才可以做重活
DG.crashed_since(pid, minutes=15)  # 解析 logcat events buffer
```

CLI：

```
py devguard.py verdict     # 当前闸状态 + 近 15 分钟崩溃史
py devguard.py reset       # 清窗口账本（只在确认环境干净后用）
py devguard.py crash       # 只打崩溃史
```

---

## 四、用之前先问三个问题

1. **这次读多少 MB？** —— 超 900 MB 就必须走 `B` 协议切片，绝不能整块 dd。
2. **有没有别人在同一个窗口里读？** —— `devguard` 的窗口是全局的，
   `hb_live`（14 Hz 常驻）+ 一次 900 MB 扫描会直接顶到 1500 MB。
   **做大扫前先停 `hb_live` / `cd_live` / `autoplay`。**
3. **`nrtread` 的连接有没有被别人占？** —— 设备侧 `nrtread.c` 是
   **阻塞式串行 accept**，`hb_live` 独占 9703 时任何其它客户端都会排队到超时。
   读通道要单开就必须用 9704（`runtime/nrtread.py` 的 `open_reader("item")`）。

---

## 五、踩过的三个假象

**1. `su -c` 挂死 = 所有读内存脚本「看起来坏了」**

`adb root` 之后 `adb shell` 本身已是 root（`context=u:r:su:s0`），
裸 `su -c '...'` 会**永远等 stdin**，设备侧留下 `timeout` / `su` 僵尸，
连 `timeout 3` 都杀不掉。修法：一律加 `</dev/null`，或干脆不走 su。

症状就是这样一串「功能没做」：
- `probe_hp_loose.py` 报 `timed out after 300 seconds`
- `addr_live.maps()` 返回 0 行
- `from_tf()` 花 10 s 报「反指针不自证」

**2. `toybox dd` 卡 90 s = VM 半死，不是内存通道问题**

`adb devices` 显示 `offline`，`adb kill-server` / `adb reconnect` 都救不回。
唯一有效：`ldconsole.exe reboot --index 0`，15~40 s 后恢复。

**3. `pidof` 空 = 真的崩了，不是 adb 抖**

崩了之后 `am_proc_start` 会给一个新 pid。三张缓存表（`transform.json` /
`hp_side.json` / `orb_field.json`）的 `pid` 字段全部对不上，必须重建。
**但同一 pid 内换局/复位，三张表地址一个都不变**（实测点两次复位，
`self_tf` / `opp_tf` / `hp_self` / `hp_opp` / `orb_0..2` 全部一字不改）——
所以「每局都要重建」是被历史开销惯出来的错觉。

---

## 六、重建三张表的最短路径

```powershell
# 0) 先看环境是否健康
py runtime\devguard.py verdict

# 1) 坐标（2180 MB / 80 s，安全；先停 hb_live）
py prog\locate2.py --write --budget 2400

# 2) 血表（行为探针：召唤敌人贴身 + 放技能，看哪张掉血）
py prog\probe_hp_loose.py

# 3) 奥义点（内部走 devguard 受控路径，受 900 MB 闸约束）
py .tmp\fix_orb_run.py

# 4) 体检
py .tmp\update_all.py      # 三表 pid 是否一致 + 读一次
```

---

## 七、写新脚本时的硬规矩

1. **任何超过 8 MB 的读都必须经过 `devguard.guarded`**。
2. **不要自己拼 `su -c`**，用 `addr_live._A_SU()`（已加 `</dev/null`）。
3. **不要在 `hb_live` 运行时抢 9703**；要么停它，要么走 9704。
4. **失败必须显式**：返回 `None` / 抛异常 / 打日志三选一，
   绝不能 `except ImportError: pass` 后返回成功（这正是 `orb_mem` 曾经的
   fail-open，缺 `devguard.py` 时三道预算闸静默全失效）。
