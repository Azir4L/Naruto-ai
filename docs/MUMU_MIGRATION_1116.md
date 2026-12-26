# MuMu Player 12 迁移记录（MUMU_MIGRATION_1116）

> 日期：2026-11-17　作者：bugfixer　任务：team task-6（lead m01761 / m01825）
> 范围：只改 `runtime/` 下的 adb 解析入口；**device 侧协议、模型缓存、monitor.py、autoplay.py 一律未动**。
> 纪律：本文所有数字都来自本机实跑，命令与真实输出一并贴出；没实测的直接标【需核实】。

---

## 0. 一句话

主线模拟器从 **雷电 LDPlayer14（emulator-5554）** 切到 **MuMu Player 12（127.0.0.1:16416）**。
原来 5 个文件各自把 `D:/leidian/LDPlayer14/adb.exe` + `emulator-5554` 写死，
在 MuMu 上 adb 能启动但 `-s emulator-5554` 指向一台**不存在的设备**，
于是全部 adb 调用在 subprocess 层失败，上层只看到「游戏进程不在 / 血量读不出来 / 奥义点空」。
现在这些文件统一走 `runtime/adb_path.py`，解析顺序 = 环境变量 → adb 归属判断 → 各自默认值。

| 项目 | 迁移前 | 迁移后 |
|---|---|---|
| adb 可执行 | `D:/leidian/LDPlayer14/adb.exe` | `D:/MuMu Player 12/nx_main/adb.exe` |
| 设备序列号 | `emulator-5554` | `127.0.0.1:16416` |
| 架构 / ABI | x86_64 侧 `aarch64` 目录也在 | x86_64 |
| 读内存 | `nrtread --tcp 9703` | 同（协议未变） |
| 改动文件数 | — | **6 个 .py**（lead 点名 5 个 + addr_live.py 1 个必需项，见 §3.6） |

---

## 1. 迁移前后对照（本机实测）

### 1.1 adb 件本体

```
$ Test-Path -LiteralPath 'D:/MuMu Player 12/nx_main/adb.exe'
True            (6641760 B)

$ & 'D:/MuMu Player 12/nx_main/adb.exe' version
Android Debug Bridge version 1.0.41
Version 36.0.0-13206524
Installed as D:\MuMu Player 12\nx_main\adb.exe
Running on Windows 10.0.26200
```

⚠ **目录名带空格**（`MuMu Player 12`）。`os.path.isfile` / `subprocess.run` 直接吃，
不要自己拼不带引号的 shell 字符串。

### 1.2 设备列表（同一台机器上两套 adb 并存）

```
$ & 'D:/MuMu Player 12/nx_main/adb.exe' devices
List of devices attached
127.0.0.1:16416 device        ← MuMu（主线）
emulator-5556    device        ← 另一台（不是 5554！）

$ & 'D:/leidian/LDPlayer14/adb.exe' devices
List of devices attached
127.0.0.1:16416 device
emulator-5556    device
```

两条 adb 二进制版本兼容，**同一份 adb server 共享设备表**，所以「用哪条 adb」只影响可执行路径，
「用哪个序列号」才决定连哪台机。这两件事必须分开看，否则会误判成「换成 MuMu 的 adb 就自动连到 MuMu」。

### 1.3 MuMu 设备属性（不是雷电）

```
$ adb -s 127.0.0.1:16416 shell "getprop ro.build.version.sdk; getprop ro.product.cpu.abi; getprop ro.product.model; getprop ro.build.version.release"
35
x86_64
PLK110
15

$ adb -s 127.0.0.1:16416 shell "wm size; wm density"
Physical size: 1440x2560
Physical density: 360
```

- Android 15 / SDK 35 / ABI **x86_64** ⇒ 只能跑 `dist/bin/x86_64/` 下的设备侧二进制（**14 个**：nrtact nrtcap nrtcd nrtclass nrtctl nrtdirty nrthp nrthunt nrtmem nrtmeta nrtpos nrtread nrtrec nrtunity）。`dist/bin/aarch64` 只有 **13 个**（少 `nrtdirty`），且在这台 x86_64 设备上跑不了 —— 别把两边的目录当同一套。
- 分辨率面板值 **1440x2560**（竖屏），执行 `wm size` 返回的 Physical size 与 lead 记的 2560x1440 是同一块屏的两种写法，**以 wm size 输出为准**。

### 1.4 root 与游戏进程

```
$ adb -s 127.0.0.1:16416 shell "su -c id"
uid=0(root) gid=0(root) groups=0(root) context=u:r:ksu:s0        ← KernelSU

$ adb -s 127.0.0.1:16416 shell "pidof com.tencent.KiHan"
11525

$ adb -s 127.0.0.1:16416 shell "dumpsys window | grep -m2 mCurrentFocus"
  mCurrentFocus=Window{99cf0fb u0 com.tencent.KiHan/com.tencent.KiHan.MainActivity}
```

### 1.5 端口转发

```
$ adb -s 127.0.0.1:16416 forward --list
127.0.0.1:16416 tcp:9701 tcp:9701
127.0.0.1:16416 tcp:9703 tcp:9703
127.0.0.1:16416 tcp:9704 tcp:9704
127.0.0.1:16416 tcp:9705 tcp:9705

$ Get-NetTCPConnection -State Listen -LocalPort 9701,9703
listen 127.0.0.1:9703
listen 127.0.0.1:9701
```

设备侧活着的 daemon（`/proc/<pid>/cmdline`）：

```
25868  /data/local/tmp/nrtact  --tcp 9701
25872  /data/local/tmp/nrtread --tcp 9703 --pid 11525
25876  /data/local/tmp/nrtread --tcp 9705 --pid 11525
```

⚠ **9704 没有 daemon**（`_KEY_PORT["item"]=9704`），只有 forward 规则。
连 9704 会拿到空响应：

```
$ py .tmp\probe_ports.py        # 直接 socket 发 "P\n"
9703 -> b'OK 11525\n'
9704 -> b''                      ← 空，等价 ConnectionRefused
9705 -> b'OK 11525\n'
```

### 1.6 启动设备侧 daemon 的命令（照抄）

```powershell
$a = 'D:/MuMu Player 12/nx_main/adb.exe'
$s = '127.0.0.1:16416'
& $a -s $s shell "su -c 'setsid /data/local/tmp/nrtact --tcp 9701 </dev/null >/data/local/tmp/act.log 2>&1 &'"
& $a -s $s shell "su -c 'setsid /data/local/tmp/nrtread --tcp 9703 --pid 11525 </dev/null >/data/local/tmp/rd9703.log 2>&1 &'"
& $a -s $s forward tcp:9701 tcp:9701
& $a -s $s forward tcp:9703 tcp:9703
```

---

## 2. 性能实测（本机，2026-11-17 12:5x）

### 2.1 截图 `exec-out screencap -p`

```
$ 1..3 | %{ Measure-Command { & $a -s $s exec-out screencap -p > .cap\_mumu_cap.png } }
run 1  1.22 s   size=5762674
run 2  1.294 s  size=5752130
run 3  1.276 s  size=5760640
```

⚠ **与 lead 记录的 0.63~0.97 s 不一致**：我这三轮都是 **1.22~1.29 s**（同一台机、同一时刻、PNG 5.76 MB）。
差 2 倍的常见原因是 lead 那次在 `screencap` 前有 warm-up、或量的是 `adb exec-out` 不含落盘管道。
**结论口径：MuMu 截图 1.2 s 量级，比雷电（lead 记 3.60 s）仍然快约 3 倍，但不要按 0.6 s 排 panel 的 hz 预算。**
面板 `--hz` 按 1.2 s/帧算，理论天花板 ≈0.8 Hz，实测建议 0.5 Hz 保守起步。

### 2.2 内存读吞吐（nrtread `B` 二进制协议，256 KB/块）

选一个真实可读段（`70fef8819000` r--p，1143.9 MB）读 32 块：

```
$ py .tmp\nrt_perf2.py
pid = 11525
chunks=32 bytes=8388608 bad_blocks=0 sec=0.162 MB/s=49.53
```

对照：同一脚本读 `[anon:dalvik-main space]` 前 16 MB（该段大部分**未映射/不可读**）：

```
bytes=16515072 sec=23.336 MB/s=0.67
```

⇒ **`MB/s` 完全取决于读到的段是否真可读**。拿 bad_blocks>0 的段算吞吐会得出「MuMu 只有 0.67 MB/s」的错误结论。
lead 记的 50.7 MB/s 与我这里的 49.53 MB/s 一致（误差 2.3%），**采信 50 MB/s**。

### 2.3 maps 规模

```
$ py .tmp\live_smoke2.py
addr_live.ADB    = D:/MuMu Player 12/nx_main/adb.exe
addr_live.SER    = 127.0.0.1:16416
addr_live.pid    = 11525
addr_live.maps   = 6229 rows
first map        = (33554432, 234881024, 'rw-p', '[anon:dalvik-main space]')
```

---

## 3. 代码改动清单（逐文件、逐行）

统一原则：**把「adb 路径 + 序列号」收敛到 `runtime/adb_path.py` 一处**，其余文件只调用不复制。

### 3.1 `runtime/adb_path.py`

| 行 | 改动 |
|---|---|
| :24-27 | 新增 `_MUMU_SERIAL = "127.0.0.1:16416"`（+ 一行注释说明这是本机实测值） |
| :29-32 | `_CANDIDATES` **最前面**插入 `r"D:/MuMu Player 12/nx_main/adb.exe"`；雷电路径保留在其后作回退 |
| :71-90 | `find_serial()` 重写：① `NRT_SERIAL`/`LD_SERIAL`；② `NRT_ADB_PORT`/`MUMU_ADB_PORT` → `"127.0.0.1:<port>"`；③ `if "mumu" in find_adb().lower(): return _MUMU_SERIAL`；④ 兜底 `"emulator-5554"` |

原实现（回退用）：

```python
def find_serial():
    """设备序列号。环境变量优先，默认雷电/MuMu 常见的 emulator-5554。"""
    return os.environ.get("NRT_SERIAL") or os.environ.get("LD_SERIAL") \
        or "emulator-5554"
```

为什么排序是这样：**序列号必须跟着 adb 二进制走**。
MuMu 的 adb 只认 `127.0.0.1:<host_port>`；给它 `emulator-5554` 会 `device 'emulator-5554' not found`，
而这句报错发生在 `subprocess.run` 里，上层 `pidof` 只看到空字符串 ⇒ 误报「游戏没跑」。
这是本次迁移**唯一**真正会让人白查两小时的坑。

### 3.2 `runtime/nrt_env.py`

| 行 | 改动 |
|---|---|
| :42-44 | 新增 `from adb_path import find_adb as _find_adb, find_serial as _find_serial`（+2 行注释） |
| :313-314 | 类属性 `_ADB = _find_adb()` / `_SERIAL = _find_serial()`（原 :309-310 写死 `"D:/leidian/LDPlayer14/adb.exe"` / `"emulator-5554"`） |

`:329` 的 `subprocess.run([self._ADB, "-s", self._SERIAL, ...])` 未动。

### 3.3 `runtime/nrt_state.py`

| 行 | 改动 |
|---|---|
| :45-46 | 新增 `from adb_path import find_adb, find_serial  # noqa: E402` |
| :48-49 | `ADB = find_adb()` / `SERIAL = find_serial()`（原 :46-47 写死） |

模块级引用点 `:65` / `:170` 未动。

### 3.4 `runtime/orbs_hud.py`

| 行 | 改动 |
|---|---|
| :25-28 | 新增 `sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))` + `from adb_path import ...` |
| :30-31 | `ADB = find_adb()` / `SERIAL = find_serial()`（原 :25-26 写死） |

⚠ 这个文件经常被**当脚本直接跑**（`py runtime/orbs_hud.py`），没有外层 `sys.path` 注入，
所以这里必须自己 insert 一次；漏了就会 `ModuleNotFoundError: adb_path`。

### 3.5 `runtime/nrt_rollout.py`

| 行 | 改动 |
|---|---|
| :45-50 | `import sys as _sys` + `_sys.path.insert(...)` + `from adb_path import find_adb as _find_adb, find_serial as _find_serial` |
| :52-53 | `ADB = _find_adb()` / `SERIAL = _find_serial()`（原 :45-46 写死） |

### 3.6 `runtime/addr_live.py`（lead 点名的 5 个之外，**必需**）

| 行 | 改动 |
|---|---|
| :83 | 既有 `from adb_path import find_adb as _find_adb, find_serial as _find_serial`（迁移前就有） |
| :84 | `ADB = _find_adb()`（迁移前就有） |
| :85-88 | `SER = _find_serial()`，替换原来的 `SER = os.environ.get("LD_SERIAL", "emulator-5554")` |

依据（迁移前备份 `runtime/addr_live.py.bak.a1`）：

```
$ Select-String -Path runtime\addr_live.py.bak.a1 -Pattern 'ADB = |SER = '
84: ADB = _find_adb()
85: SER = os.environ.get("LD_SERIAL", "emulator-5554")     ← 只改了 adb，没改设备名
```

⇒ 只把 `ADB` 迁走、`SER` 留在 `emulator-5554`，结果是「对的 adb 连错的设备」，
`addr_live.pid(soft=True)` 返回 `None`、`maps()` 抛 `需要 root`——
这正是 `nrtread` 明明通（`P` → `OK 11525`）但 addr_live 全线读不到的原因。
**这条不修，前面 5 个文件全白改。**

### 3.7 明确没动的文件

- `runtime/monitor.py`、`runtime/autoplay.py`：不属于我，且
  `Select-String -Path runtime\monitor.py,runtime\autoplay.py -Pattern 'adb\.exe|LD_ADB|LD_SERIAL|from adb_path|ADB'` → **0 命中**，
  它们不自带 adb 路径，从 `nrt_state`/`nrt_env` 继承 ⇒ 迁移自动生效，无需改。
- `models/*.json` 里的地址数值：一个字节都没动（task-2 硬约束）。
- `device/*.c`：未动，设备侧二进制直接复用 `dist/bin/x86_64`。

---

## 4. 验证记录（真实输出）

### 4.1 静态

```
$ py -m py_compile runtime\adb_path.py runtime\nrt_env.py runtime\nrt_state.py runtime\orbs_hud.py runtime\nrt_rollout.py
adb_path py_compile EXIT=0
nrt_env py_compile EXIT=0
nrt_state py_compile EXIT=0
orbs_hud py_compile EXIT=0
nrt_rollout py_compile EXIT=0
```

### 4.2 解析结果

```
$ py -c "import sys;sys.path.insert(0,'runtime');import adb_path;print(adb_path.find_adb(), adb_path.find_serial())"
D:/MuMu Player 12/nx_main/adb.exe 127.0.0.1:16416

$ py -c "import sys;sys.path.insert(0,'runtime');import nrt_state as S;print(S.ADB, S.SERIAL)"
D:/MuMu Player 12/nx_main/adb.exe 127.0.0.1:16416
```

导入烟测（`runtime/` 下）：

```
nrt_state    D:/MuMu Player 12/nx_main/adb.exe 127.0.0.1:16416
orbs_hud     D:/MuMu Player 12/nx_main/adb.exe 127.0.0.1:16416
nrt_rollout  D:/MuMu Player 12/nx_main/adb.exe 127.0.0.1:16416
nrt_env      D:/MuMu Player 12/nx_main/adb.exe 127.0.0.1:16416
```

### 4.3 环境变量优先级矩阵（证明旧行为没被破坏）

```
$ py .tmp\mumu_env_matrix.py
--- 无环境变量 ---
resolved ADB=D:/MuMu Player 12/nx_main/adb.exe | SER=127.0.0.1:16416
--- NRT_ADB+NRT_SERIAL 指向雷电 ---
resolved ADB=D:/leidian/LDPlayer14/adb.exe | SER=emulator-5554
--- 只有 LD_SERIAL ---
resolved ADB=D:/MuMu Player 12/nx_main/adb.exe | SER=11.22.33.44:5555
--- MUMU_ADB_PORT=7555 ---
resolved ADB=D:/MuMu Player 12/nx_main/adb.exe | SER=127.0.0.1:7555
--- 只有 NRT_ADB 指向雷电 adb ---
resolved ADB=D:/leidian/LDPlayer14/adb.exe | SER=emulator-5554
```

⇒ 想回雷电，**设两个环境变量即可，不用改代码**（见 §6.1）。

### 4.4 端到端：进程 / maps / 读内存

```
$ py .tmp\live_smoke2.py
reader.pid()     = 11525
addr_live.pid    = 11525
addr_live.maps   = 6229 rows
read_block(0,256) len=256 bad=1        ← 地址 0 未映射，符合预期（bad 计数生效）
```

---

## 5. 已知残留与风险（**必须一起看**）

### 5.1 `LDPlayer14` 硬编码仍有 102 个文件 / 108 处

```
$ (Select-String -Path runtime\*.py -Pattern 'LDPlayer14' -Encoding UTF8).Count
108
$ (Select-String ... | Select-Object -ExpandProperty Filename -Unique).Count
102
```

其中**运行时主链**（会真的让功能静默失效的）：

```
devguard.py:84-85    ADB = os.environ.get("LD_ADB", "D:/leidian/LDPlayer14/adb.exe")
                     SERIAL = os.environ.get("LD_SERIAL", "emulator-5554")
cd_live.py:217-218   ADB = os.environ.get("NRT_ADB", "D:/leidian/LDPlayer14/adb.exe")
                     SERIAL = os.environ.get("NRT_SERIAL", "emulator-5554")
pos_mem.py:117-118   （同上）
relaunch.py:16-17    ADB = os.environ.get("LD_ADB", ...)   S = os.environ.get("LD_SERIAL", "emulator-5554")
nrt_loop.py:28-29    ADB = "D:/leidian/LDPlayer14/adb.exe"      ← 连 env 覆盖都没有
                     SERIAL = "emulator-5554"
```

### 5.2 devguard 静默失效（本次迁移最重要的连带影响）

```
$ py -c "...import devguard as G; print(G.ADB, G.SERIAL); print(G.verdict())"
D:/leidian/LDPlayer14/adb.exe emulator-5554
{'alive': None, 'probe_ok': False, 'pid': 0, 'win_mb': 0.0, 'since_last_scan_s': 50175.2, 'crashes': []}
```

`alive=None`（三态里的「探针失败」）被下游 `orb_mem._scan_allowed()` 当成 `not alive`：

```
$ py -c "...import orb_mem as O; print(O._scan_allowed())"
(False, '游戏不在（pid 0）')          ← 游戏明明在跑（pid 11525）
```

⇒ **奥义点内存扫描在 MuMu 上被永久闸死，而且理由文案是错的**（「游戏不在」）。
这是 task-2 里 D6（`_sh` 吞异常 → `game_pid()=0` → `alive=False`）在换模拟器后的真实爆发，
不是新 bug，是同一个根因换了触发条件。

**临时解（零代码，已验证）**：

```
$ $env:LD_ADB='D:/MuMu Player 12/nx_main/adb.exe'; $env:LD_SERIAL='127.0.0.1:16416'
$ py -c "...import devguard as G; print(G.ADB, G.SERIAL); print(G.verdict())"
D:/MuMu Player 12/nx_main/adb.exe 127.0.0.1:16416
{'alive': True, 'probe_ok': True, 'pid': 11525, 'win_mb': 0.0, 'since_last_scan_s': 50175.4, 'crashes': []}

$ py -c "...import orb_mem as O; print(O._scan_allowed())"
(True, '')
```

**永久解**（需要 lead 批范围）：`devguard.py:84-85` / `cd_live.py:217-218` / `pos_mem.py:117-118` / `relaunch.py:16-17` 改成 `from adb_path import find_adb, find_serial`，与本次 6 个文件同一写法。**我先没有擅自改**，因为它们不在 lead 给的文件清单里。

### 5.3 models 里的 pid 全是旧的

```
addr_live.json  pid=5620   mtime=2026-11-16 23:51
live_state.json pid=2164   mtime=2026-11-16 22:06
hp_side.json    pid=2164   mtime=2026-11-16 22:44
```

三个缓存里的 pid 与当前 11525 都不符。代码侧有 pid 校验（`hp_fast.verify_cache` / `addr_live._load_tf_sides` 第一档），会自己判失效，**不用手删**；
但 `addr_live.json` 是本次修过的 A2/A3 相关文件，pid 不符时走第二档无 pid 校验分支的风险仍在（见 `docs/BUGFIX_1116B.md` §A2）。

### 5.4 9704 缺 daemon

`_KEY_PORT["item"] = 9704`，但设备上只有 9703 / 9705 两个 nrtread。
任何 `open_reader("item")` 都会拿到空响应 → `nrtread._cmd` 抛 `RuntimeError`。
本次没修（属 nrtread N3 之后的新环境事实，不是本次迁移引入的）。

### 5.5 screencap 耗时与 lead 记录不一致

见 §2.1：我实测 1.22~1.29 s，lead 记 0.63~0.97 s。**按保守的 1.2 s 排预算。**

---

## 6. 回退方式

### 6.1 零代码软回退（推荐，最快）

不改任何文件，用环境变量把主线切回雷电。**两个前缀都要设**，因为不同模块读不同的：

```powershell
$env:LD_ADB   = 'D:/leidian/LDPlayer14/adb.exe'   # devguard / relaunch
$env:LD_SERIAL= 'emulator-5554'
$env:NRT_ADB  = 'D:/leidian/LDPlayer14/adb.exe'   # adb_path / nrt_env / addr_live / cd_live / pos_mem
$env:NRT_SERIAL='emulator-5554'
```

验证：

```
$ py -c "...import adb_path;print(adb_path.find_adb(), adb_path.find_serial())"
D:/leidian/LDPlayer14/adb.exe emulator-5554
```

撤销（回到 MuMu）：`Remove-Item Env:LD_ADB,Env:LD_SERIAL,Env:NRT_ADB,Env:NRT_SERIAL`。

⚠ `nrt_loop.py:28-29` 是纯硬编码、**无视 env**，软回退对它无效。

### 6.2 逐文件恢复原文

ROOT **不是 git 仓库**（`git rev-parse --is-inside-work-tree` → EXIT=128 / `fatal: not a git repository`），
没有 `git checkout` 可退。按下面把 6 处改回原样即可：

| 文件:行 | 恢复成 |
|---|---|
| `adb_path.py:24-32` | 删掉 `_MUMU_SERIAL` 与 `_CANDIDATES` 里的 MuMu 项 |
| `adb_path.py:71-90` | `return os.environ.get("NRT_SERIAL") or os.environ.get("LD_SERIAL") or "emulator-5554"` |
| `nrt_env.py:42-44` | 删掉 import 行 |
| `nrt_env.py:313-314` | `_ADB = "D:/leidian/LDPlayer14/adb.exe"` / `_SERIAL = "emulator-5554"` |
| `nrt_state.py:45-49` | `ADB = "D:/leidian/LDPlayer14/adb.exe"` / `SERIAL = "emulator-5554"` |
| `orbs_hud.py:25-31` | `ADB = "D:/leidian/LDPlayer14/adb.exe"` / `SERIAL = "emulator-5554"` |
| `nrt_rollout.py:45-53` | `ADB = "D:/leidian/LDPlayer14/adb.exe"` / `SERIAL = "emulator-5554"` |
| `addr_live.py:85-88` | `SER = os.environ.get("LD_SERIAL", "emulator-5554")` |

改完跑：

```powershell
py -m py_compile runtime\adb_path.py runtime\nrt_env.py runtime\nrt_state.py runtime\orbs_hud.py runtime\nrt_rollout.py
py -c "import sys;sys.path.insert(0,'runtime');import adb_path;print(adb_path.find_adb(), adb_path.find_serial())"
```

### 6.3 备份文件现状

```
runtime/addr_live.py.bak          100341 B  11-16 13:37
runtime/addr_live.py.bak.a1       102035 B  11-16 15:32
runtime/addr_live.py.bak.su       100768 B  11-16 13:37
```

⚠ **这三个 .bak 全部是 task-2 修复之前的旧版**，不能当「迁移前基线」用。实测（2026-11-17 13:0x）：

```
$ (Select-String -Path runtime\addr_live.py.bak* -Pattern 'code-audit').Count
bak       code-audit=  0
bak.su    code-audit=  0
bak.a1    code-audit=  0
$ (Select-String -Path runtime\addr_live.py -Pattern 'code-audit').Count
10
```

也就是说 .bak 里没有 A1 毒值过滤、没有 `_run_ex`、没有 `maps(strict=)`。
**恢复 .bak 会把 task-2 的 10 处 P0/P1 修复一起抹掉**，别这么干。
`addr_live.py` 没有「迁移前」快照（lead 在 13:01 还往里加了 early_stop 全量重扫的 P0），
要退只能手工撤 §3.6 那一行（`SER = _find_serial()` → `os.environ.get("LD_SERIAL", "emulator-5554")`）。

`adb_path.py` / `nrt_env.py` / `nrt_state.py` / `orbs_hud.py` / `nrt_rollout.py` **没有 .bak**，
只能用 §6.2 的表格手工还原（原文已在本文中完整给出）。

---

## 7. 换机 checklist（下次迁到第三台模拟器时照做）

1. `Test-Path -LiteralPath '<新 adb 路径>'`，注意路径带空格。
2. `& <adb> devices` 看序列号形态：`emulator-555X` 还是 `127.0.0.1:<port>`。
3. 把新 adb 路径插到 `adb_path._CANDIDATES` **最前面**；序列号形态写进 `find_serial()` 的 ③ 分支。
4. `py -m py_compile` 5 个文件 + §4.2 两行验证。
5. `pidof com.tencent.KiHan` 拿真实 pid；`dumpsys window | grep mCurrentFocus` 确认在前台。
6. 重新 `forward` 9701/9703/9705；`ps -A -o PID,NAME | grep nrt` 确认 daemon 起在**新 pid** 上。
7. `py -c "...import addr_live;print(addr_live.pid(soft=True), len(addr_live.maps(...)))"` 确认非 None。
8. 检查 `devguard.verdict()` 的 `alive` —— 若是 `None`，说明该文件还写死着旧 adb（§5.2）。

---

## 8. 未验证项

- **注入有效性**（`nrtact move 2` 帧差 27.6 / `act1 9` 帧差 29.3）是 lead 的记录，我没有复测。
  我这边 `py -c "socket...sendall(b'V\\n')"` 打到 9701 超时，说明 `V` 不是 nrtact 的合法命令，
  **不代表注入失效**。【需核实】
- MuMu 上 `hp_sanity` / `ui_component` / `cd_live` 的**整链**跑通未验证（只做了 import + 单点读）。
- `screencap` 耗时与 lead 记录的差异原因未定位（§2.1）。

---

## 9. 第二批 adb 接线（lead 批准后落地，2026-11-17 13:0x）

第一批 6 个文件只覆盖了「读内存 / 读 maps / 起 daemon」那条链。**面板与重登链仍写死雷电**，
实测症状按致命程度排：

| 文件 | 原写法 | 在 MuMu 上的后果 |
|---|---|---|
| `runtime/devguard.py:84-85` | `os.environ.get("LD_ADB", "D:/leidian/LDPlayer14/adb.exe")` + `"emulator-5554"` | `_sh()` 全部 `ok=False` ⇒ `game_alive()=None` ⇒ `orb_mem._scan_allowed()` 返 `(False,"游戏不在（pid 0）")` ⇒ **奥义点扫描永久闸死** |
| `runtime/cd_live.py:217-218` | `NRT_ADB` / `NRT_SERIAL` 同款 env-default | `screencap` device-not-found，`main()` 取帧 except 只 print 一行就继续循环 ⇒ 快照永不更新，面板读到过期文件 |
| `runtime/pos_mem.py:117-118` | 同上，写在 `_scan_transforms()` **函数体内** | `subprocess` 抛/空 stdout ⇒ `return []`，与「扫到 0 个 Transform」不可区分 |
| `runtime/relaunch.py:16-17` | `LD_ADB` / `LD_SERIAL` 同款 | 崩后重登的截图/tap/focus 轮询每条都 device-not-found ⇒ 原地空转 |

改法（与 §3 完全同一套，四个文件逐个）：

```python
from adb_path import find_adb as _find_adb, find_serial as _find_serial
ADB    = _find_adb()
SERIAL = _find_serial()          # relaunch.py 保持原变量名 S
```

`pos_mem.py` 额外把 `ADB`/`SERIAL` 提到**模块级**（原来只在函数体里是局部变量，
外部自检读 `pos_mem.ADB` 会得到 `AttributeError`）。该文件用 `import nrt_state as S`
（**不是 star-import**，`import \*` 计数实测 = 0），所以不存在「同名被覆盖」问题；
lead 之前量到的 `ADB=None / SER=<module 'nrt_state'>` 不是这个文件产生的。

### 9.1 验证（真实输出）

```
$ foreach 4 files: py -m py_compile runtime\<f>.py
devguard py_compile EXIT=0
cd_live py_compile EXIT=0
pos_mem py_compile EXIT=0
relaunch py_compile EXIT=0

$ py -c "import devguard;print(devguard.ADB,devguard.SERIAL);print(devguard.verdict())"
D:/MuMu Player 12/nx_main/adb.exe 127.0.0.1:16416
{'alive': True, 'probe_ok': True, 'pid': 11525, 'win_mb': 0.0, 'since_last_scan_s': 50649.9, 'crashes': []}

$ py -c "import orb_mem;print(orb_mem._scan_allowed())"
(True, '')

$ py -c "import pos_mem;print(pos_mem.ADB,pos_mem.SERIAL)"
D:/MuMu Player 12/nx_main/adb.exe 127.0.0.1:16416
```

回退权重仍然生效（`find_adb` 里 env 优先级最高）：

```
$ $env:LD_ADB='D:/leidian/LDPlayer14/adb.exe'; $env:LD_SERIAL='emulator-5554'
$ py -c "import devguard;print(devguard.ADB,devguard.SERIAL)"
env-override -> D:/leidian/LDPlayer14/adb.exe emulator-5554
```

### 9.2 顺手修掉 orb_mem 的理由文案（三态坍缩）

`runtime/orb_mem.py:119` 原来 `if not v.get("alive")` 把 `alive=None`（adb 探针失败）
和 `alive=False`（游戏真没跑）合并成同一句「游戏不在（pid 0）」，排查时直接把人带偏。
现在分开：`None` ⇒ `adb 探测失败（无法判断游戏是否在跑；ADB=… SERIAL=…）`。
反向验证（故意把 adb 指到不存在路径）：

```
alive= None
(False, 'adb 探测失败（无法判断游戏是否在跑；ADB=D:/MuMu Player 12/nx_main/adb.exe SERIAL=emulator-9999）')
--- 恢复后 ---
(True, '')
```

### 9.3 ⚠ `nrt_loop.py:28-29` 仍是纯硬编码

`ADB = "D:/leidian/LDPlayer14/adb.exe"` / `SERIAL = "emulator-5554"`，**连 env 覆盖都没有**，
§6.1 的软回退对它无效。本次不在批准范围内，未改。

---

## 10. MuMu 上坐标定位的两个坑（lead 实测，2026-11-17）

这两个坑的共同点：**代码不报错，只是给出「正常但空」的结果**，采集口径会静默作废。

### 10.1 坑一：`early_stop=2` 抓到的 sig9 候选可能全是「无主 Transform」⇒ ensure 直接 FAIL

`runtime/addr_live.py` 的 `locate()` 先用 `scan_pass(..., early_stop=2)` 拿 2 个
sig9 候选（sig9 = `KHTransform.m_position` 的九槽结构）省时间，再反查指针找 actor。

问题：**TransformAccessArray / 作业系统的 SoA 缓冲区里也有同形的九槽数据**，
它们没有 actor 指过来 —— 反查必然 0 命中。而 `early_stop=2` 只保证「凑够 2 个 sig9」，
**不保证这 2 个属于真 actor**。于是锚点 0 个 ⇒ ENSURE FAIL。

实测（MuMu pid 11525，训练营 佐助[侠隐江湖] vs 迪达拉[秽土转生]）：

```
early_stop=2  → tf=0x70fd5936d480 / 0x70fd594db240  指针反查 **0 命中**
                → 锚点 0 → ENSURE FAIL（旧版就死在这里）
全量扫（1495 MB / 38.6 s）→ 共 4 个 sig9，多出的
                tf=0x710050ba4b40 / 0x70fdd0ae6480
                反查命中 actor=0x71004c578540 (resID 90464204)
                       与 actor=0x70fddaaa5540 (resID 90248_p, clip di_idle)
```

**修法**（`runtime/addr_live.py:1727-1763`）：早停之后若**反查不出任何锚点**，
就 `early_stop=0` 重扫一次全量 sig9 再反查 —— 而不是像原来那样只在「指针侧」退回全量
（候选集本身是缺的，指针扫多宽都没用）。代价 +38 s，**只付在失败路径上**，成功路径完全不变。

修复后实测：`ENSURE OK 153.6s`，`self actor=0x70fd5c739540 resID=90464` /
`opp actor=0x70fddaaa5540 resID=90248_p`。

> 判据为什么可信：`resID=90464` 与面板/真值表里 90464 那一档对得上，
> `90248_p` 的 clip 是 `di_idle` —— 两个都是「有主人」的强证据，
> 不是随便凑出来的两个地址。

### 10.2 坑二：`devguard` 闸死 `orb_mem.locate`，奥义点整列静默变空

已在 §5.2 记症状、§9 记修复。这里只补**为什么它比 10.1 更致命**：

- 10.1 会在 `ensure()` 里**抛/打 ENSURE FAIL**，日志能看见，是「显式失败」；
- 10.2 的 `_scan_allowed()` 返回 `(False, "游戏不在（pid 0）")`，`locate()` 按**有意的降级**
  返回 `None`，调用方走视觉兜底 —— 于是**奥义点这一列整列变成空/兜底值，全程零报错**。
  采集跑的局数、帧数、其他列全部正常，只有这一列是假的。

⇒ 判据：只要 `orb_mem.locate()` 连续返回 `None` 而 `pidof com.tencent.KiHan` 有值，
**先查 `devguard.verdict()["alive"]` 是不是 `None`**，别去查游戏进程。

### 10.3 迁移后必跑的三行自检

```
$ py -c "import devguard;print(devguard.ADB,devguard.SERIAL,devguard.verdict()['alive'])"
$ py -c "import orb_mem;print(orb_mem._scan_allowed())"          # 必须是 (True, '')
$ py -c "import addr_live;print(addr_live.ADB,addr_live.SER,addr_live.pid(soft=True))"
```

