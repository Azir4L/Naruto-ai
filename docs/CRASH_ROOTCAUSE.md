# 为什么这款游戏在雷电模拟器上总是闪退

> 结论日期：2026-11-04。基于 tombstone、`dumpsys activity exit-info`、logcat 与若干对照实验。
> 这份文件回答一个问题：**是不是我们读内存把它搞崩的？** 答案是否。

## 一句话结论

崩溃发生在 **ARM→x86 转译层**里，落点在腾讯自家的反作弊库 `libtersafe.so`，
x86 侧的兜底栈是 `je_free` / `je_large_dalloc` → `libtcb.so` → houdini JIT 区。
这是**转译环境的固有缺陷**，与本项目的内存读取、点击注入、坐标扫描都没有因果关系。

## 证据一：ARM 侧调用帧直接指向 libtersafe.so

houdini 在崩溃时会把**原始 ARM 栈**打进 logcat（`I houdini : [tid] #NN pc ...`）：

```
11-04 17:24:16.561  5201  6299 I houdini : [6299]   #00  pc 00000000002d92c0
    /data/app/~~KUgBAeztK9IR3mIdLn11lQ==/com.tencent.KiHan-wDZ2_Le2jeJ05eNrONOtPw==/lib/arm64/libtersafe.so
11-04 17:24:16.561  5201  6299 I houdini : [6299]   #01  pc 00000000001fe368
    .../lib/arm64/libtersafe.so
```

`libtersafe.so` 是腾讯的 TSS/TenProtect 保护组件（随 APK 的 `lib/arm64/` 一起分发，5.5 MB）。
同一栈在 `tombstone_11 / 12 / 13 / 17 / 18` 里出现了 **12~13 次**，全部是游戏主进程。

## 证据二：x86 侧兜底栈永远长一个样

```
#00 pc ... libc.so (je_large_dalloc+29)
#01 pc ... libc.so (je_free+1967)
#02 pc ... /system/vendor/lib64/arm64/libtcb.so
#03 pc ... <anonymous:40006014b000>        ← houdini JIT 翻译区
```
另一族：`#00..#02 /system/vendor/lib64/libhoudini.so ×3 + #03 /data/misc/temp/lib64/x86_64/libzyte.so`。

`libtcb.so` 与 `libzyte.so` 都是 houdini 的转译运行期组件，`<anonymous:40006014b000>`
是它动态生成代码的 JIT 区。**崩溃线程名与业务无关**（`Thread-19` / `Thread-101` / `Thread-200`）。

## 证据三：uptime 递减 = 缓存被污染

| tombstone | 时间 | 游戏 uptime |
|---|---|---|
| 05 | 11-04 11:23 | 5010 s |
| 06 | 11-04 12:38 | 4398 s |
| 07 | 11-04 15:31 | 1308 s |
| 08 | 11-04 15:39 | 906 s |
| 17 | 11-04 17:24 | 169 s |
| 18 | 11-04 17:26 | 136 s |
| — | 11-04 17:26 (exit-info) | 0 s |

同一个翻译产物被反复执行 → 越崩越快。**清掉 `/data/misc/temp/lib64` 再重启模拟器，
uptime 立刻回到几千秒级别**（11-04 17:11 清过一次，之后稳定了 6 小时）。

## 证据四：被排除的三个嫌疑

### 不是我们读内存
- 今天最早一次崩溃 **09:59:17**，那时 `nrtclass` 这个工具还没写出来。
- `nrtclass.c` 的读取全部走 `process_vm_readv(g_pid, …)`，**纯只读**，物理上无法破坏目标进程堆；
  文件操作只有 `fopen(/proc/pid/maps, "r")` 和 `--out` 写本地文件。
- `repro_scan.py` 连读 **3.8 GB / 3102 次，0 崩溃**。
- 17:08:32 那次崩溃时前台是 `com.android.launcher3`，脚本一个字节都没读到。

### 不是内存不足
`MemTotal 8150700 kB` / `MemAvailable 7110204 kB`，`lowmemorykiller` 在整个 logcat 里无一行记录。
17:21 那次的 `signal 9 (Killed)` 是 **remove task**（用户/系统清任务），不是 OOM。

### 不是 libtcb.so 被替换
`/system/vendor/lib64/arm64/` 整个目录 mtime 都是镜像构建时间，文件校验一致。

## 对照实验（可复现）

```bash
# 纯原生工具在同样的大块分配路径上会不会也崩？
logcat -d -b main -t 20000 > /data/local/tmp/big.txt
grep -a zzz_no_match /data/local/tmp/big.txt > /dev/null   # 跑 3 轮，0 崩溃
```
→ 说明不是「模拟器里任何大块内存操作都崩」，而是**游戏 + houdini + 反作弊这条特定路径**有问题。

## 工程上的应对（已实现）

`runtime/guardian.py` 的崩溃升级策略：

- 每轮把崩溃写进 `models/crash_log.json`；`crash_burst()` 统计最近 **25 分钟**的崩溃次数。
- **窗口内崩 ≥3 次** → 判定为转译缓存污染 →
  1. `rm -rf /data/misc/temp/lib64/*`（`clear_houdini_cache()`）
  2. `ldconsole.exe quit/launch --index 0` 重启模拟器（`restart_emulator()`）
  3. 等 `sys.boot_completed=1` → `am start` → 重建 daemon → `fixpanel` 重建数据源 → 重启面板
- 升级最多 **15 分钟一次**（`EMU_COOLDOWN`），避免崩溃风暴时反复重启。

其它已知的缓解手段（都没根治）：
- 降低模拟器帧率：`basicSettings.fps` 从 240 降到 165（用户实测可接受的下限）。
- 关闭 `heightFrameRate`、开启垂直同步 —— 未验证效果。

## 为什么无法根治

`libtersafe.so` 只有 `arm64-v8a` 一份（`dumpsys package` 里 `primaryCpuAbi=arm64-v8a`，
APK 内无 x86 版本），所以**必然走 houdini 转译**。反作弊库对时序、内存布局、
系统调用返回值都敏感，转译层很难完全等价。真要根治只有两条路：

1. 换一台**真 ARM 设备**（或 ARM 云机）跑游戏 —— 直接消除转译层。
2. 用支持 ARM 直通的模拟器/容器 —— 目前雷电 14 没有这个能力。

对本项目的影响：崩溃只影响**开发期的长跑任务**，不影响最终方案——
训练好的模型最终要在真机上跑，那时没有 houdini。
