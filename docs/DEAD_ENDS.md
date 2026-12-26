# 已证否清单（DEAD ENDS）—— 别再重试

> 目的：这里每一条都是**花过时间、已经证否**的路线。重试 = 白烧 token。
> 新结论进来时先往下加，再改 STATE.md。日期 = 首次证否日。
> 反例：如果某条后来被推翻，**不要删**，改成「~~旧结论~~ → 新结论（日期）」并写证据。

---

> ⚠ **2026-12-12 00:09 事故与恢复**：本轮写 N/O 两节时误用整篇覆盖，把本文件从 537 行压成 4,206 B。
> 已从 `%USERPROFILE%\.dsh\sessions\...\session.v4.jsonl.zstd`（zstd 多帧，41,787 帧，用 `zlib.zstdDecompressSync` 逐帧解）里
> 取到 12-11 23:44 的 `read` 工具结果（含完整 537 行带行号正文）并重建，A~M 全部回来，再追加 N/O。
> **教训：改大文档一律用 `tools.edit` 追加，不要 `tools.write` 整篇。**

## 速查卡（卡住先看这张表，再往下 grep）

> 实战 PVP 能不能采 → STATE §31.1（三条量要分开判）；重建耗时 → STATE §31.2

| 现象 / 你想干的事 | 直接看 |
|---|---|
| 血量恒 1.0、死后仍满血、找当前血量 | **AB**（四条死路）+ **AC**（判敌我）；现用 `runtime/hp_true.py`、说明在 STATE §29 |
| 找不到坐标、推了摇杆没位移、transform 缓存旧 pid | A1 A2 A3 D2；现用 `prog/locate2.py --sec 2.5 --write` |
| CD 读不到、想知道对手放了什么 | B / L / M / S / U / **Y8**（`SkillModel` 有逐帧真值） |
| 回放 / 精彩战报当训练数据 | ~~**AA**（已定论：回放态没有活 Fighter）+ **AL6**（.pvp 全❌）~~ → **2026-12-15 实测翻案（AA7）**：精彩战报播放态经 static 链可读动态 hp/pos/CD/aid，且已产出 164 个 BC 样本；.pvp 离线容器解析仍是未知 |
| 想靠加观测维度提分 / 哪一维是死的 | **AL1~AL4**（实测 uniq：obs76 只有 2 位活、obs82 3 个元组）+ STATE §45.2/§45.3 |
| 打斗段采不到 / 录出来全是假活 | **AK1~AK3** + STATE §43；v10 自愈已解（STATE §45.1） |
| 全量扫描把游戏扫崩、闪退 | **AW**（真正判据 = open 次数/速率 + 进程年龄，不是读量）+ **AX**（接线坑：DdReader 才是最大放大器）+ **AT**（旧的读量口径，~~已偏~~）+ A1 A2 **O** **Q（信号 9 自杀）** |
| 读内存想做限速 / 加预算闸 | **`runtime/live_guard.py`** + STATE **§58**（阈值表、五个接线点、离线验证）；坑看 **AX1~AX6** |
| 想用 dd\|grep 替代 nrthunt 扫描 | **AT4** + **AW2**（`grep -o` 每行只报第一处 ⇒ 必须加 `toybox tr '\000' '\012'`；不加就一堆假阴性） |
| 想加观测维度提分 / 子技能该不该进观测 | STATE §57.2/§57.3（obs43 A/B：Δ=−0.0006 噪声内）+ **AL1~AL4** |
| adb 连错模拟器 / 连续三天假故障 | **N**（最贵的一条） |
| 给 autoplay 日志加列、结果整列消失 | **Z2**（`_flush` 是白名单式重建） |
| obs44 权重不生效 / 接管永不触发 | **Z1 Z3** |
| 判定框（攻击/受击范围）怎么算 | STATE §30（obs52）+ `runtime/obs_hit.py`、`hit_live.py` |
| 内存读返回空、`R` 命令无响应 | **AD**（两条 nrtread 连接必须分清） |

## A. 内存 / 地址定位

### A1. ~~process_vm_readv 会崩，toybox dd 安全~~ → 反了（2026-12-10 实测，已推翻）
- 旧规矩（写在 STATE.md 第 7 节，12-08 写的）：「process_vm_readv 形态会崩（nrtread 扫 2451 MB/60 s 崩），toybox dd 形态安全（2413 MB/157 s 存活）」。
- **今天实测完全相反**：
  - `nrtread.block_bin`（设备侧 `B` 命令 → `process_vm_readv`）256 KB/块连读 **1032 MB / 21.2 s = 48.8 MB/s，游戏存活、pid 未变**（`.tmp\_bigread.py`）。单段 384 MB 也只需 8.1 s。
  - `mem_dd`（`toybox dd if=/proc/<pid>/mem`，`mem_dd.py:21 MAX_CHUNK=8MB`）扫 2055 MB 后游戏**两次** SIGSEGV（22:30:06 / 22:36:25，crash buffer 均为 `libhoudini.so` + `/data/misc/temp/lib64/x86_64/libzyte.so`，fault addr `0x4000206a5980`）。
- 新结论：**崩不崩看「单次读的块大小 + 谁在读」，不看总读量。** 256 KB 块走 nrtread 是安全的；8 MB 块走 dd 会被 TP/libhoudini 打死。
- 用户侧证据：m10778「又闪退了」；m10728「重启好了」。

### A2. `prog/locate2.py`（sig9 全段扫）是闪退元凶，不要跑
- 它 `scan_sig9` 用 `mem_dd` 按 `CH=8MB` 扫 2400 MB 预算，实测 2055 MB / 135 s 时把游戏扫崩。
- 且它 `reset_btn()` 写的是 `input tap 1024 88` ×2（短按），而真正的复位是长按 —— 见 D2。
- 替代：`runtime\tf_quick.py`（零扫描，从 PM.m_mainPlayer 拿 actor → actor+0x50 就是 tf）。

### A3. 血量表结构里没有 actor 指针，不能从 hp base 反推坐标
- `.tmp\_hp2tf.py` / `.tmp\_hp2tf2.py`：hp base+0x50 读出的 tf 的 `+0x10 owner` ≠ 自身；`+0x80`(resid)=0；`+0x2a0`(move)+0xb0=0。
- `.tmp\_actfind.py`：hp base 每 8 字节枚举指针找「`p+0x50 → tf` 且 `tf+0x10==p`」→ **0 命中**。
- `.tmp\_winread.py`：hp base ±0x8000 窗口 1701/1622 个堆指针，逐个查 `p+0x50` → **0 个候选**。
- → 血量表与 `KHPlayerActor` 是两套结构，只能各找各的。

### A5.1 血量内存直读（2026-12-11 打通，`runtime\hp_mem.py`）
- 判据：血量是 **int32 千分比（0..1000）**，紧邻 +4 处是常量 **1000**，形态 `[hp, 1000, 1000, 1000]`（部分副本 `[hp, 1000, hp, 1000]`）。
- 三步定位（**必须在有人正在掉血时跑**，全程同一进程同一连续窗口）：
  1. 全 rw 段（min_mb=0.25，0x7b50~0x7b54）扫 `a[i] in 1..1000 and a[i+1]==1000` → 约 2,700 个；扫 66 s。
  2. 立刻 10 次采样 × 0.45 s，只留**单调不增且总降幅 ≥ 5 千分比** → 剩 3~7 个。
  3. 读 ±16 B 自证 +4/+8/+12 里有 1000。
- 实测产物 `models\hp_mem.json`（pid=16435），3 个地址 `0x7b534107bc08 / 0x7b532cfdbf50 / 0x7b5234985878`。
- **注意**：这是「多副本」字段，每个角色/每层镜像都有一份，值会同步下降。做观测时取第一个即可，或按需取 max。
- 旧 A3/A4（从 hp base 反推 actor / 坐标）仍然不成立 —— hp base 邻域 4 KB 里没有指针。

### A4. hp base 所在段（4.8 MB）里 sig9 只有一个命中，且是静态墙边界
- 段 = `0x7a09d301e000-0x7a09d34ed000`；sig9 命中 `0x7a09d3104b60`。
- `.tmp\_v9.py` 四次采样（走 E / 退 E / 进 N / idle）slots 恒为 `(+7.7317, -2.0, -2.0, +7.7317, 0.0, -2.0)` → 是场地边界值，不是坐标。
- `.tmp\_hpwin_diff.py`：hp base ±64 KB 窗口走位前后差分，float/int32 变化候选 **全 0**。

### A5. ~~奥义点内存 5 条路线全部失败~~ → **已解决（2026-12-11，结构签名法）**
旧记录（保留，别再照它否定内存路线）：AttributeInfo.mp 在 2/4 与 4/4 都读 0；actor/pm/ai 各 0x800 差分 0 变化；1088 个二级指针对象 0x300 扫描无命中；`orb_mem.py --locate` 走 mem_dd 扫 2413 MB / 157 s。

**2026-12-11 实测突破（pid 16435，侠隐佐助 vs 秽土斑，练习场）**
- 编码确实是 **mem = orbs + 5**（旧版口径是对的，只是当年用来降点的事件源不可控）。
- **结构签名（32 字节）是唯一有效的一级过滤器**：
      +0   v        = orbs + 5        （5..9）
      +4  .. +20    = 0                （5 个 int32 全 0）
      +24  ptr_lo
      +28  ptr_hi   = 堆段高 16 位     （本版本 0x7b50..0x7b54；旧版 0x7da7）
  注意 `+28` 在**本版本是 0x7b52**，不是旧文档写的 0x7da7 —— 死认 0x7da7 会 0 命中。
- 全 rw 段（`all_rw_segs(pid,min_mb=0.25)`，656 段 / 2893 MB）扫签名：**67.4 s → 6607 命中**。
- 其中值 == 9（=4 点）的 693 个；**长按奥义 4→0** 后值 == 5 的只剩 **1 个**；开无尽火力推回 4 点它跟着回 9。
- 幸存地址（pid 16435）= **0x7b51247adbb8**。做成模块 `runtime\orb_reloc32.py`（`reloc32.relocate()` / `reloc32.read()`），
  已接入 `orb_mem.locate()` 作为首选路径（失败才回落旧 orb_locate），`orb_mem.get()` 实测 **0.7 ms/次**、与像素读一致。
- **降点要用「长按奥义」而不是「让敌人打中自己」**：`input swipe 2042 999 2042 999 1200`，一次到位；
  前提是**无尽火力必须关掉**（开着放奥义不扣点，用户 12-11 实测）。
- **反推对手奥义点失败**：复位 (2,2) 时签名池里 v==7 的 835 个，开无尽火力 (4,0) 后无一变 5 → 对手字段不在这个签名族里。对手点仍只能靠像素（`orb_px` 的 opp_bits）。

~~替代（已成功）：像素读~~ → 像素读仍是**真值来源**（`runtime\orb_px.py` + `orb_live.py`），内存读负责低延迟。两者必须对得上，对不上以像素为准。

### A6. 所有旧地址缓存已作废（pid 22168 / 11750 / 3935 都死了）
- `models\transform.json` pid=22168（21:16）
- `models\addr_live.json` pid=22168（22:15）
- `models\pos_field.json` pid=3935（11-10）
- `models\orb_field.json` pid=11750（12-08）
- 当前游戏 pid **32519**。任何 `pid` 字段对不上的缓存都必须丢弃，不要"试一下再说"。

### A7. `tf_quick.py --write` 在缓存作废时会卡住（2026-12-10 未解）
- 实测：`py -u runtime\tf_quick.py --write` 只打一行 `[tf] addr_live 缓存的 pid=22168 ≠ 当前 32519，丢弃该档` 然后 **> 90 s 无输出**（日志 `.tmp\_tfq.log`）。
- 原因推断：`addr_live.ensure()` 三级路径 `_valid → fast_relocate(scene) → locate()`，缓存全废时 `scene/pm` 也没了 → 直接落到 `locate()` 全量扫（就是 A2 的危险路径）。
- **明天第一件事**：给 `ensure()` 补一条「scene/pm 从 nrthunt 或 PM_LIST 枚举得来」的入口，或者从 `hp_field.json` 的段里按 `KHPlayerActor` 结构自证找 actor。**不要直接重跑。**

---

## B. CD 读取

### B1. 字形库 OCR 失败（2026-12-08）
- screencap 全屏 1.0~1.1 s/帧，13.5 s CD 窗口只有 12 帧，样本不够聚类；v2/v3 两轮均失败。

### B2. 盲扫哨兵 100.0 失败
- arena 段 14.2 MB 里有 **4,533 个** 100.0，无法区分。

### B3. 游戏内存里没有「剩余 CD 秒数」字段
- 只有全局帧计数器 `KHActorClock.m_frameIndex`（30 fps 连续递增，`clk+0x44`）。
- 正确做法：**触发时刻 = motion.clip 切到 `attack_<n>01` 的那一帧**；`remain = max(0, total - (f_now - f_trigger)/30)`。已实现 `runtime\cd_mem.py`。
- 因此 CD **必须常驻采样**（触发瞬间只存在 1 帧 = 0.033 s），不能按需读。

### B3.1 2026-12-11 补充：内存里确实没有「剩余 CD」的任何形态（回放态实测，别再挖）
- 回放战斗里技能图标上**确实显示 CD 数字 8 / 6 / 15**（截图 C:\Temp\pip1.png 证实），但那是 UI 每帧用「终点帧 - 当前帧」算出来画的。
- 四条形态全部证否（pid 16435，回放战斗态，单进程单窗口）：
  · 小整数递减（1..40）：全段 1541 万个命中，抽 20 万个采样 12 次，单调降的 658 个全是 `[4,4,4,4,0,0,0,0]` 型 GC 归零，**没有一个 15→14→13→… 的逐秒递减**。
  · `float 秒数`（1..60）：470 万个 100.0 哨兵 + 589 万个 1..60 float，0.5 s 内降 0.25~0.9 的 1056 个，20 次采样后 10 s 内单调降 6~14 s 的 = **0**。
  · `(cur, 1000)` 血量同构对：7797 个里只有 6 个在降，其中真正在动的唯一一个就是血量本身（rate -1.6/s）。
  · 帧号量级 [1000, 5e6] 的跳变后恒定（end_frame 假设）：52 万个变化值里，跳变幅度 100~3000 且之后恒定的 25 个全是 `197670→197158` 这类毫秒时间戳，**与 CD 时长（180~900 帧）不匹配**。
- 结论：**CD 只能算，不能读**。`remain = max(0, total_frames - (f_now - f_trigger)) / 30`，`total_frames` 查 STATE.md §10 的权威表。
- 血量不在这一条里 —— 血量**是可以内存直读的**，见 A5.1。

### B4. `cd_mem.py` 常驻被 9703 抢道（未解）
- 实测 478 s 后 `c None/None | f None/None`，伴随 `[nrtread] ⚠ 读到设备毒值 R ×6`。
- 计划：给 CD 单开 **9706** 通道（设备侧 `nrtread --tcp 9706` + `adb forward tcp:9706`），Python 侧 `nrtread.py:46 _KEY_PORT` 加 `"cd": 9706`。

### B5. `ui_cd.BTN` 的按钮坐标全错（2026-12-10 截图目视核实）
- 现役坐标（`runtime\ui_cd.py:34-43`）与真实按钮位不符，别再拿它做像素采样。
- 实测真实位置（逻辑 2560×1440）：一技能 ≈(2110,1010) r110 / 二技能 ≈(2260,1100) r140 / 三技能 ≈(1990,990) r95 / 普攻大圆 ≈(2180,1270) r150 / 小圆 ≈(1830,1270) r85 / 秘卷 ≈(1700,1270) r85。

---

## C. 奥义点（像素法，已成功，记录判据以免被改坏）

- 旧判据（亮度 95 百分位 > 150）**证否**：我方第 1/2 颗图标自带白高光边，不管亮灭 95pct 恒 ~170。
- 新判据：每颗取 23×23 方块算 **蓝通道(B)均值**，阈值 **150**，边界余量 ≥30。
- 坐标（2560×1440）：我方 x=250/290/330/372 y=182；敌方 x=2114/2148/2195/2234 y=162；采样带 `BAND=(120,205)`。
- 四态实测：复位 [208.5,224.2,119.8,91.8] → 2 点；命中 1 → [208.2,224.1,238.4,91.0] 3 点；命中 2 → [252,254,254,255] 4 点。敌方同构（B≈98 灭 / B≈224 亮）。
- **不要**用 `runtime\orb_opp.py --locate`：要点面板第三行让对手放奥义 + 复位，会打断对局。

---

## D. 采集 / 操作

### D1. `nrtact` 的 uinput 注入失效（1.80.80.8 起）
- `move/act1/rawdown` 的 `frame_diff` 只有 0.7~0.9；adb `input motionevent DOWN/MOVE/UP` 有 45~49。
- → 走位一律用 `runtime\touch_stick.py`（adb motionevent）。

### D2. 长按复位会整局重开
- 长按（`input swipe ... 1600`）= 整局重开、对象全重建，白跑一遍定位。
- 短按 = `input tap 1024 88`。

### D3. `adb root` 会让游戏崩
- 崩溃栈全在 `libhoudini` / `libzyte` / `libtersafe`（TP）。`scripts\relocate.cmd` 已在 12-08 去掉。

### D4. `--keep-move` 会毁掉数据质量
- 实测 kNN 天花板从 0.47 掉到 0.14（20 万移动帧灌进池子）。

---

## E. 工具 / 环境

### E1. PowerShell 重定向二进制截图必损坏
- `& $adb exec-out screencap -p > x.png` → 6.29 MB 坏 PNG（PIL `UnidentifiedImageError`）。
- 必须 `cmd.exe /c "$adb ... > x.png"`。

### E2. `cmd /c "x.cmd" < nul` 在 PowerShell 里语法错误
- 报 `The '<' operator is reserved for future use.`
- 正确：`cmd.exe /c "scripts\relocate.cmd < nul > .tmp\_log 2>&1"` 整条交给 cmd。

### E3. emulator-5554 offline 只能重启实例
- 试过全部无效：`adb reconnect`、`kill-server/start-server`、`adb connect 127.0.0.1:5555`、换端口、杀 MuMu 的 adb、`ldconsole adb --command`。
- 唯一解：重启雷电实例（用户 m10728「重启好了」验证）。

### E4. `read` 工具读 `.cmd` 报 invalid UTF-8
- 这些文件是 GBK。用 `Get-Content -Encoding Default` 或
  `[System.Text.Encoding]::GetEncoding(936).GetString([IO.File]::ReadAllBytes($p))`。

### E5. `.cmd` 必须 GBK + `chcp 936`
- `chcp 65001` 下 cmd.exe 按字节偏移推进批处理指针，多字节中文会行漂移（实测 locate2 被跑两次，多花 140 s）。

### E6. `screrenCap` 不能当帧率基础
- `adb exec-out screencap` raw 14.7 MB 每帧 0.38~1.1 s。要快只抓需要的行：`runtime\fastshot.py` 的 `grab_multi(bands)`。

### E7. `runtime\shot.py` 没有 `grab()`/`main()`
- 直接用会 AttributeError。用 `fastshot.py`。

---

## F. 训练 / 数据

### F1. `train/train_bc_num.py:51` 的 `split_by_group` 是坑
- `rng = np.random.RandomState(seed); rng.shuffle(uniq)` 让 seed 同时决定 val 文件集与初始化。
- → 绝不能用它的跨 seed 标准差当噪声底，绝不能换验证集比两轮。用 `scripts\pipeline.py`。

### F2. `bc_all_g_obs34.npz` 的 0.6922 不能当成绩
- 只考 11 类、val 2358 行、18.2% 完全重复帧。

### F3. 「加数据有害」是假象
- 根因同 F1。按时代分层后旧批 1104-1108 = 0.2799 vs 全语料 = 0.4820（+0.2020）。

---

## G. 面板（monitor.py）

### G1. `arRing` 必须是 `<polygon>`
- 渲染侧用 `setAttribute('points')` 写逐点投影，`<circle>` 不吃 points → 永远停在 (0,0)。

### G2. 过期横幅只看 `hb.age`，别看 `arena.age`
- `arena.age` 是 `live_state.json` 的 mtime，只有 autoplay 采集期才写，恒十几小时 → 误报「数据停在 27427 分钟前」。

### G3. `live_min()` 必须透传 `orbs` 和 `hp`
- 否则右栏奥义点永远是 19 天前那局的 4/4。

### G4. 朝向用 `hb.self.dir`，别用 jsonl 的 `move_N` 残留
- `_ST["last_move"]` 采集停着就永远不更新，会和实时数据反向。

---

## H. 回放 / 录像（LocalRecord）

### H1. 录像文件里没有逐帧血量 / CD（2026-12-11 多角度证否）
- 13B 记录形态 `[frame%256][01][P][01][F3][03][X][Y][01][40][00][Z][W]`。Y/Z 单调性检验：非增比例 0.22~0.26（Y）/ 0.52~0.54（Z），随机水平 → **不可能是剩余血量或剩余 CD**。
- round payload **不是 protobuf**（`pbs()` 只解出 f0 wt=0 len=0）；无 deflate/zlib 头；payload 内无落在合理血量区间的 float；无长度≥8 的递减整数游程。
- 血量只存在于 `top.f2 → f1 → 每玩家 → f4 → f7 → 每忍者 → f5=[c0,maxhp,hp,flag,x]`，全 332 场只有 1830 条、每条恒长 5 → **终局快照，不是时间序列**。

### H2. 回放能看到实时血条 ≠ 录像存了血量 → 是确定性重演
- `gm.dat` 字符串证据（`C:\Temp\il2\gm.dat`，615,809 条 ASCII 串）：
  `[REPLAY_HASH] record end-frame hash=0x{0:X} frame={1} seed={2}` /
  `[REPLAY_HASH] replay end-frame hash matched=0x{0:X} frame={1}` /
  `[REPLAY_HASH] replay skip compare: expectedHash=0` /
  `[REPLAY_HASH] f={0} rand={1} phase={2} p=[{3},{4},{5}] e=[{6},{7},{8}]` /
  `LogTrackerSaveBlock2Cos() rewind hash diff, roundIndex={0} rewindIndex={1}` /
  `CheckOverSize({0},{1}) hashList already contains frame_id:{0} keep:{1} skip:{2}` /
  `AddSyncFrames(), count=` / `[jump] PushCurRoundFrame() tartgetServerFrameIndex={0}, framesCount={1}`
- 机制 = 录像只存「双方输入事件 + seed + 每帧 rand + 帧哈希」，回放时**重跑一遍战斗模拟**，血条/CD 是模拟出来的，哈希不一致就 rewind 重算。
- → **别试图在本机复刻这套模拟器**：要重写物理 / 技能 / 状态机 / 伤害公式 / 帧同步，工程量≈半个游戏，且任一数值偏差就从校验点开始全盘错位。状态走内存直读，录像只当**动作标签**用。

### H3. 设备上没有 LogTrack.bin / AI_Record_Data（2026-12-11 实测）
- `files/` 下 27 个条目里只有 LocalRecord(335) / CacheRecord(6 个 .pvp) / StateRecord(**0 文件**)；`find /sdcard -iname *logtrack*` → 0 命中；`NNTrain/` 为空。
- 元数据里存在 `AI_Record_P1_{0}_P2_{1}_{2:yyyyMMdd_HHmmss}.json.gz` 与 `OnBattleEndRsp save LogTrack:{0}_{1}_{2}_LogTrack.bin`，但本机不产出 → 只在开发者模式/特定开关下写。**不要再找。**

---

## I. 录像语义标定（2026-12-11 起步）

### I1. 「用 CD 周期反推技能码」已证否
- 对每个 (X,Y) 码统计同一回合同一玩家的相邻帧 gap，判据「最小 gap ≥ 300 帧（10 s）」：332 文件 / 1141 回合 / 3348 个码，**只有 1 个候选** `X=0 Y=2`（间隔恒 1026 帧、像回合标记）；高频码全是 `X=2 Y=98..131` 的连续带（minGap 7~55、med≈409、frac≥300 仅 0.56~0.62）。
- 原因：录像按**事件**打点，不是状态轮询，同一码不会按 CD 周期重现。**别再试。**

### I2. `adb shell input tap` 不产生 /dev/input 事件（getevent 抓不到）
- `getevent -lt /dev/input/event4` 后台抓 + `input tap` → **0 行**；而手工 `sendevent` 能被完整抓到。
- → 模拟器注入走 Unity/系统层，不经内核 ihfd 设备。**别指望用 getevent 抓 AI/adb 注入的操作**；只有真鼠标在雷电窗口里点才进 evdev。

### I3. 不要试图「冻结回放」再扫内存
- 回放控制条只有倍速 `x1/x2/x4/x8`（设备坐标 140/213/288/362, y=1290），**没有暂停按钮**；4 次尝试全失败，画面始终在变。冻不住就没法做「同一时刻的确定快照」。

### I4. 录像回放 = 确定性重演（见 H2），语义标定只能靠「真人打 + 按键日志」
- 13 B 记录 = `[frame%256][01][P][01][F3][03][X][Y][01][40][00][Z][W]`，对应元数据日志串 `[PVP Replay] Record frame = {0}, type = {1} value = {2}` → **(frame, type, value) 三元组**。
- `gm.dat` 里 `vkey` 只出现在服务器协议层（402/403/404/407/429/495/504/508/510/511/512），**不是输入 vkey 枚举**；客户端输入 vkey 表不在元数据里 → 必须人工标定。
- ~~唯一可行路径：真人打 + 按键采集器 + 帧级互相关对齐~~ → **互相关对齐已被 I6 证否（2026-12-11）**。真人打 + 按键采集器这条采集手段仍然有效，但对齐方法要换（见 I6）。

### I5. 训练场「记录操作」页签不写 LocalRecord（2026-12-11 用户确认 + 实测）
- 训练场录制上限 15 s，录完点「完成」后 `files/` 下 10 分钟内 0 个新文件，LocalRecord 仍是 335 条。**录像只能从真人对局/好友切磋的结算界面点「保存录像」得到。**

### I6. 「按键时刻 ↔ 记录时刻」互相关对齐已证否；录像记录是周期性状态快照，不是按键事件流（2026-12-11 四局实采）
- 四局实采（S3 全键 / G1=WASD+J / G2=UIO / G3=KL+WASD）+ 4 条对应录像，同一天同一对号（P1 uid <OWNER_UID>「<OWNER_NICKNAME>」= 用户；P2 uid <ALT_UID>「<ALT_NICKNAME>」= 小号）。
- 高斯平滑归一化互相关（σ=1.5/3.0/6.0）：最好 r 仅 0.19~0.65，峰宽 ±5 帧内几乎同值 → 无判别力。
- 分键类互相关：MOVE 组 lag=+2096~+2526 帧、ATK 组 +3327~+5716 帧 → **不同键类给出完全不同的 lag**，不存在统一时钟偏移。
- **根因：录像记录不是「每次按键一条」，而是周期性状态快照**。每侧每轮恒定 **250~270 条**，相邻记录帧间隔众数 **6~7 帧（0.20~0.23 s）**，与按了多少次键无关。
  · 反证：G1 局 J 按下 **504 次**，P1 记录仍只有 244 条；G2 局几乎不按 J，P1 记录 266 条。→ 数量恒定，不是事件流。
- **Y 不是动作 id**：同 (P,X) 通道内 Y 在连续 6~7 帧里几乎 +1 递增（163→164、109→110→111→112、147→…→153），跳档重置。Y = 相位/计数器。
- **X 不是按键枚举，但会随「这局按什么键」整体迁移**：G1（J 按最多）P1 X1≈147~395 条；G2/G3（完全不按 J）**P1 的 X1 恒为 0**，全落 X2；S3 全键局 X1=175 / X2=91。→ X1 疑与「普攻 J 按住」相关，待证实。
- 集合差（打单动作局再取差集）同样失效：每局 (X,Y) 集合 160~300 个元素，没有任何一局被另一局包含，差集全是噪声。
- ~~**下一步做法**：标定改成「周期性快照 → MI / 列联表对齐」，并要求用户打一局**极端持续态**样本（长按单键 3 s、松开 1 s，逐键轮换）~~ → **已作废，见 I7（码表靠「计数配对」直接破出，不需要对齐，也不需要重采极端态样本）**。
### I7. 「时间轴对齐」这条路线整体作废 —— 语义标定已改用「计数配对」，不需要对齐（2026-12-11）

- 之前假设「必须先对齐按键日志与录像时间轴，才能定出 X/Y/Z 语义」。**这个前提是多余的。**
- **正确做法**：payload 里除 13 B 快照外，还有 **6 B 的 vkey 事件记录** `[01][00][CODE][01][00][STATE]`。
  它与真实按键**一一对应** —— 四局实采逐局逐键核对，日志 down 次数 == 录像码次数：
  · S3 全键：W10/10 A10/10 S9/9 D10/9 J8/8 U6/6 I5/5 O2/2 K6/6 L3/3
  · G1 WASD+J：W9/9 A7/7 S9/9 D6/6 **J504/483**
  · G2 UIO：A3/3 U21/21 I13/12 O10/10
  · G3 KL+WASD：W10/10 A10/10 S9/9 D9/9 K9/9 L3/3
- **码表（down / up 成对）**：A=0x02/0x09、D=0x03/0x0a、W=0x07/0x08、S=0x08/无独立 up、
  J=0x0b/0x12、U=0x65/0x6f、I=0x64/0x6e、O=0x66/0x70、K=0x67/0x71、L=0x68/0x72。
  · W 与 S 共用 0x07/0x08（同一「纵向」通道）→ 会导致「dup-down」假阳性，判违规时要先扣掉这一类。
- 已落地 `runtime/rec_vkey.py`：`rounds() / parse_round() / frame_index() / events() / press_events() / stats()`，
  帧号由两侧 13 B 锚点独立 unwrap 后内插，实测**全单调**（G1 r0 458 锚点 [1,2035]、vkey [271,2035]）。
- ~~必须先做时间轴对齐~~ → **不必**。凡是「需要知道日志 t 与录像 frame 的对应」的分析（互相关、MI 扫描、
  保存时刻倒推、F8 锚点、轮级均分）全部作废，别再试。
- 仍未定：`0x7d/0x7c/0x74/0x6a/0x26/0x78/0x69/0x73` 的语义（0x7e 已解，见下）、vkey 流的「侧归属」。

### I7b. 0x7e 的 state = 技能键按住位掩码（87.7%）
- 位权：J=1、I=2、U=4、O=8、(0x69)=16、K=32、L=64。
- 1523 条样本里 1336 条（87.7%）的 state 恰等于「此刻按住的技能键 OR 起来」的掩码。
- 不符样本全是「掩码有值但 state=0」→ 记录的是**按下瞬间之前 / 松开之后**的掩码，差半帧。
- 0x7d 同法只有 44/92 吻合 → **0x7d 不是掩码**，语义仍未知（紧跟在每个技能键 up 之后出现，疑似 CD/后摇标记）。






---

## J. 游戏自带 AI 训练记录（AI_Record_Data）—— 死路（2026-12-11 穷举）

### J1. 本机正式包不产生任何 AI 训练产物（全盘 0 命中，别再找）
逐项实测（pid 16435，com.tencent.KiHan 1.80.80.8）：
- `find /sdcard -maxdepth 7 -iname '*AI_Record*' | '*NNTrain*' | '*logtrack*' | '*.json.gz' | '*.tflite' | '*aitrain*' | '*aiconfig*'` → **全部 0 命中**。
- `files/` 27 条目里：`StateRecord` 空、`logs` 空、`1.80.80.8/NNTrain/` 空、`files/NNTrain/` 不存在。
- `/data/data/com.tencent.KiHan/files/` 只有 hawk_data / grobot / ano_tmp / mmkv，无 json.gz / AITrain / logtrack。
- `apollo_reslist.flist`(707 KB) grep `aitrain|NNTrain|tflite|AI_Record` → 0；`bundle/` 2313 个加密 assetbundle 不可读。
- shared_prefs 里只有 `*_PRACTICE_AI_TEAM_KEY`、`*_PVP_RECORD_NINJAINFO_KEY_4/5`，无训练记录键。
→ **AI 训练子系统是内部/开发者构建才启用的死代码路径，正式包不写盘、无开关暴露。**

### J2. 但代码里确实存在一整套（供以后有开发者包时用）
gm.dat 挖出的命名空间：
- 产物：`AI_Record_Data`、`AI_Record_P1_{0}_P2_{1}_{2:yyyyMMdd_HHmmss}.json.gz`。
- 配置：`AITrainConf/PvpInitConf`、`AITrainConf/commonConf`、`aitrainconfig.xml`、`aiCtrlParam`。
- 设置结构体字段：`autoStartAITrain / isAISupervisedLearning / aiDataDir / aiRecordFilePath / aiResultFilePath / recordPlayTimes / AITrainingBattleSetting / gameSpeed / TRAIN_ROUND_TIME / UseFakeFriendAndGeneralData / IsMainPlayerInLeft / UseBT / UseNN / UseControl / KHNNTrainAutoBattleToggle`。
- 官方调试面板 `KHDeepLearnAIUGUITool_*`：`additionalMovementProb / aiModelName(P2) / aiPlayModelType / aiPredictFreq / aoyiFightBackProb / controlType / fightActionProba / fightMissProb / friendFightBackProb / inferType / left+rightNinjaID / left+rightPsychicID / left+rightScrollID / observeBias / psyItemDelayFrames / roundCount / routerIPStr / routerPortStr / skillDelayFrames / startPattern / stateDelayFrames / substituteDelayFrame`。
- 类：`KHNNTrainContext/Workflow/Model/Plugin/Operation`、`UIKHNNTrainBattle`、`KHNNAITrain.Default/.Switch`、`DeepLearnAIProxyHelper`、`AITRainingNetManager_*`、`AITrainingUtils`（`GetRealActionIdBySkill / VKeyToInputSlot / InputActionToVkey / VkeyToInputAction / WriteNinjaDataToLocal`）、`SupervisedLearnAIDataBuilder`（`GetActionProgress / SetNinjaDynamic / SetStaticDataFromCurrentRoundData`）。
- 模型资源名：`NNTrain/warm_ai_general_model.tflite`、`NNTrain/warm_ai_hot_model.tflite`、`NNTrain/kihan_2023_test_model.tflite`、`NNTrain/game_settings_2022/2023`（**全部未随包下发**）。
- 中文开关：`切换到服务器推理(仅供训练侧使用)` / `切换到本地推理` / `让主玩家自动战斗` / `模型决策模式` / `停止攻击` / `AI动作多样性开关` / `AI寻路路径: {0} 条 (drawPaths={1})`。
- 触发 UI：`KHDebugerGUI`（`DebugerGUI_UseBigGUI` / `Debuger_YourName` / `DebuggableRecord` / `CopyLogToExternalDir`）。
- **找不到 KHDebugerGUI 的开启手势**：搜 `连续点击 / 版本号 / 调试 / 测试工具 / 隐藏入口` 全部 0 命中。


### I8. 替身（SPACE）在 vkey 码表里没有对应码（2026-12-11，未解）

已知 19 个码（A/D/W/S/J/U/I/O/K/L 的按下与松开 + 0x7e 掩码）里**没有 SPACE**。
40 场录像的码频次（降序）里，仍未定语义的是：

| 码 | 出现次数/40 场 | 猜测 |
|---|---|---|
| 0x7d | 3,161 | 押上（79/场偏多，可能是「长按类/复合」）|
| 0x7c | 1,345 | 押上 |
| 0x74 | 438 | 押上 |
| 0x6a | 336 | 押上 |
| 0x26 | 110 | 押上（2.75/场，最像替身）|
| 0x69 / 0x73 / 0x78 | 51 / 48 / 20 | 押上 |

**没有定论。** 要定得靠一次「只按 SPACE」的标定局（现有标定采集器能抓 SPACE=0x20）。
影响：真人语料里少一个动作类（`SUB`=13），机器集里 SUB 占 1.02%。

### I9. 「按真人分布对齐」不是免费午餐（2026-12-11，实验结论）

`--cw prior` + logit 偏置 alpha 扫描（同一份冻结 val，cw=prior 训练）：

| alpha | TVD vs 真人 | balacc | acc |
|---|---|---|---|
| 0（不校准）| 0.2384 | 0.3486 | 0.4504 |
| 0.25 | 0.1683 | 0.2498 | 0.4195 |
| **0.5（默认）** | **0.1211** | **0.2454** | **0.4030** |
| 0.75 | 0.0637 | 0.2378 | 0.3825 |
| 1.0 | 0.0314 | 0.2313 | 0.3620 |

三条参照线（缺一条就会误判模型水平）：
- `val 标签本身` TVD=**0.5065** ← 数据天花板
- `多数类 acc`=**0.2464**（skill3）← 分类下限
- `先验采样器 acc`=**0.1413**（不看输入、只按真人比例瞎猜）

→ 模型 acc 0.40 只比「不看输入瞎猜」高 0.26，比多数类高 0.16。**它现在主要靠分布先验，
不是靠看懂画面。** 这就是「只有动作没有观察」的定量后果。

### I10. 丢弃「人类 0 命中」的 5 类是小幅稳定收益（2026-12-11，3 seed）

机器集里人类从不做的类：`sub(13) / ult_a(22) / ult_c(24) / c1La(25) / c3La(26)`，占 4.9%（1,393/28,530）。
丢掉它们再训练（评估口径统一到「人类可做类」的 val，6,434 样本 / 12 类）：

| 训练集 | balacc | acc | TVD |
|---|---|---|---|
| 全量 21,800 | 0.3469±0.0038 | 0.4565±0.0027 | 0.2285±0.0020 |
| 丢 5 类 20,703 | **0.3577±0.0045** | **0.4589±0.0018** | **0.2138±0.0007** |

→ 三项全部朝好的方向动（balacc +0.011、TVD −0.015），且 seed 方差更小。**值得做，但收益小。**

### J3. 结论：改走「实机同采」，不必依赖录像也不需要 AI 记录
录像只有动作、AI 记录拿不到，那就**在真人对局进行时同时采两侧**：
1. `scripts/calib_key.py`（钩子版，合成键 70/70 = 100% 捕获）抓真实键盘时刻（本机 unix/perf_counter）。
2. `runtime/hp_mem.py` 读血量千分比、`runtime/orb_mem.py` 读奥义点、坐标待重定位。
3. 两者同一时钟，对齐精度到毫秒 —— **比录像强，录像只能到帧（33 ms）且要猜语义**。
录像的用途降级为：离线校验、对手侧动作（P2 的动作只有录像里有）。
缺口：`models/transform.json`(pid 22168) / `addr_live.json`(pid 22168) / `pos_field.json`(pid 3935) 全过期，
`A.ensure()` 报 `NeedScan('需全量定位（scene/pid 已变），采样线程不可扫')` → **坐标必须重定位**。


## K. 冻结采样（SIGSTOP）—— 2026-12-11 新增，当前唯一可行的「精确状态获取」手段

### K1. 冻结后内存完全静止（实测）
- `adb shell "su -c 'kill -STOP <pid>'"` → `/proc/<pid>/stat` 第三字段 = **T**；`kill -CONT` 恢复，游戏不崩、画面正常。
- 冻结态连读两次全量（0x7b51/0x7b52/0x7b53，687 段 / 2763 MB / 11,356 个 256KB 块）：`snapA 53.7 s` → `snapB 55.2 s` → **相同 11,356 / 变化 0**。
- 冻结期间 ADB 与 screencap 完全可用。**代价：游戏不推进，不能「边打边读」。**
- 正确读法：`rd = nrtread.open_reader('default'); rd.set_pid(PID)`。**`nrtread.R()` 不存在。**

### K2. 冻结差分的噪声底（解冻 2 s 再冻）
- 脚本 `runtime/freeze_diff2.py`（`idle <秒> <打印条数>`）。
- 实测（长安大街，无战斗）：解冻 **2.0 s** 再冻结 → `blocks_changed=2627 / int32_changed=885,961`。
- 对比运行态连续差分的历史值 **1.6 亿 int32** → 噪声降到 **1/180**，但仍不是零。
- 噪声组成：`0x7b5290xx` 段的动画/时间戳结构（成对 (x, 0) 交替）、`0x7b5320xx` 段递增计数器（如 57802755→59113475）。
- → **想把冻结差分用于定位字段，必须再加一条约束：同一事件重复 N 次、取交集的「每次都变且方向一致」**，不能只看一次差分。

### K3. 结论：直接调游戏播放引擎做不到，但有等价路径
**做不到的原因（证据链）**：
- `DirectlyEnterPvpFightFromReplayBlob` / `OnDirectlyEnterPvpFightFromReplayBlob` / `TryParseReplayBlobBytes` / `PlayUniversalRecordFile` 全部只存在于 **il2cpp 元数据的方法名字符表**里（gm.dat 偏移 5,770,793~5,770,885 一段连续的方法名列表），是**内部 C# 方法**，没有导出、没有 JNI 符号。
- 没有命令行 / Intent 入口：gm.dat 里 `GetCommandLineArgs` 只有 1 次命中（Unity 标准 API），`commandLine` / `ExtraIntent` / `GetIntent` / `DebugCommand` / `GMCommand` = **0 命中**。MainActivity 的 scheme 只有 `tencentkihandouyin` / `khlaunchandroid`，都没带 replay 参数解析。
- frida 路线已死（arm64 frida-server 启动即静默退出；x86_64 版 attach houhini 报 agent connection closed）。改 APK 重打包成本 >> 收益。
**等价路径（推荐）**：`回放（确定性重演） + SIGSTOP 冻结 + 内存直读` = 逐帧状态采样器。回放能重演 332 场真人 PVP，冻结能把任意一帧的内存完整、无噪声地读出来。
- 已知可直读：`runtime/hp_mem.py`（血量千分比）、`runtime/orb_mem.py`（自己奥义点，reloc32 已接入）。
- 未知待定位：坐标（`addr_live` 缓存全过期）、CD（内存里无字段，只能算）、回放当前帧号（元数据里有 `pvpFrameIndex` / `frameRecordCount` 字段名，回放态可定位）。
- 阻塞：**进回放/对局需要点 UI，当前主界面是长安大街 3D 场景，旧坐标（更多玩法 2050,1345 / 决斗场 1288,707）全部失效**。
### I11. 「连招判据 gap<=4 帧」与真人数据不符（2026-12-11 实测，别再照抄）
`runtime/rec_actionize.py:73` 用 `if 0 <= gap <= 4 and (nm, nm2) in COMBO` 判连招。在 332 场 / 1397 回合 / 173,860 条真实按键上实测：

| 连招对 | 样本 n | 间隔中位 | p10 | p90 |
| --- | --- | --- | --- | --- |
| 技能1→普攻 U>J | 5,151 | **55 帧（1.8 s）** | 15 | 102 |
| 技能2→普攻 I>J | 4,603 | **50 帧（1.7 s）** | 13 | 100 |
| 技能3→普攻 O>J | 695 | 46 帧 | 15 | 93 |
| 技能1→技能2 U>I | 2,430 | 53 帧 | 18 | 100 |
| 技能2→技能3 I>O | 381 | 42 帧 | 11 | 94 |
| 普攻→普攻 J>J | 24,061 | 38 帧 | 12 | 88 |

- 间隔直方图**没有近距峰**：`U>J` 的 1–5 帧只占 1%、≤20 帧合计 6.9%，而 121–180 帧占 24%、181–300 帧占 20%。其余连招对同构（`I>J` 8.2%、`U>I` 6.3%、`O>J` 8.3%）。
- 阈值扫描（`.tmp/_gscan.py`）：gap≤4 → 1,009 次（0.72/回合）；≤10 → 1,381；≤20 → 2,152；≤30 → 2,794；≤45 → 3,755；≤60 → 4,409；≤120 → 5,352（3.83/回合）。**单调上涨、无拐点** = 那些 gap 小的样本只是长尾的一小截，不是被单独机制生成的连招。
- 全域帧级统计（`train/owner_profile.py` → `models/owner_profile.json`，2,156,611 帧）：`move 98.64% / still 14.75% / skill 1.35% / **combo 0.01%** / hold 0.01%`；combo 明细 `c1a 3e-05 / c2a 2e-05 / c3a 1e-05 / c1c2 0 / c3c2 0`。
- 同键连按才是真信号：`J 13 帧 / W 11 / A 8 / D 13 / K 7 / U 9 / I 7`；bigram lift 最高的是 `NW>NW 8.3x / NE>NE 9.0x / still>still 6.6x / E>E 6.2x / W>W 5.4x`。
- → **结论**：真人语料里「跨技能连招」几乎不存在（要么是录像按键流不含组合、要么真人本来就不打这些固定连段）。c1a/c1c2/c2a/c3c2/c3a 五个类在数据上是空类，训练时它们只会分走梯度。要么按忍者逐个定义（用户 m15000 的意见），要么从动作空间移除。
## L. 离线技能 CD 表（2026-12-11 新增，★ 已解决「CD 只能算不能读」的数据源问题）

### L1. `StreamConfig/skillgroup.bytes` 是真值来源（B3 的补完）

- 设备路径 `/sdcard/Android/data/com.tencent.KiHan/files/1.80.80.8/StreamConfig/skillgroup.bytes`（13,301,790 B），已拉到 `C:\Temp\skillgroup.bytes`。
- 容器 = `<I 段长>`（4 字节小端，实测 355,577）+ 该段 protobuf（只是索引，含两个 len 343,823 / 11,747 的 blob）+ **记录流**。**真正的记录从 `4+355577` 开始**，直接是 protobuf 字段流（顶流解出 144,088 个字段 / 21,097 条记录）。
- 记录切分：**只在顶流**用 `tag==1 and wiretype==0` 切（`f1` = 9 位技能 iid，如 `904640101`）。f13 的 block 内部也有 `f1`（段序号），在子层切会把一条记录拆成一堆。
- 记录内：`f2` = 技能名（UTF-8）、**`f13` = 技能块列表**（repeated f1 → 每个 f1 解出「一个 block」）。
- block 内标量：`f1` = 段序号、`f24` = 动作 id（1257/1213/1011…）、**`f30` = CD 帧数（30 fps）**、`f26`（1/3）、`f27`（2）、`f34` = 后继技能 iid、`f29` = 前置技能 iid。
- iid 规则：`忍者id(5 位) + 槽位(2 位) + 变体(2 位)`。槽位 `01 普攻 / **03 一技能** / **02 二技能** / 04 三技能 / 05 秘卷 / 06 通灵 / 08 子技能 / 09 替身 / 10 组合技`；`64` = 积分赛（PVP 变体，同技能另一套数值）。
- ⚠ **02/03 顺序是反的（2026-12-11 修正）**：旧的「02=技A、03=技B」会让人把 30 帧的天守御劫当一技。三条独立证据见 L2。
- 产物：`models/skillgroup_cd.json`（**3,584 个忍者 / 20,402 条技能位 / 9,363 条带 CD**），生成脚本 `.tmp/_cddump.py`。

### L2. 与权威口述表逐条吻合（这就是真值，不是巧合）

| 忍者 | 技能 | 表内 `f30` | 用户口述 |
| --- | --- | --- | --- |
| 90464 佐助[侠隐江湖] | 一技 `0301` 炎凰燎云破 | 360 帧 = **12.0 s** | 一技 12.0 s ✔ |
| 90464 | 二技 `0201` 天守御劫 | 30 帧 = 1.0 s | 「二技不固定，取决于能量条」→ 1 s 只是基础值，不冲突 ✔ |
| 90464 | 三技 `0401` 惊蛰破阵曲 | 360 = **12.0 s** | 12.0 s ✔（用户 m13496 更正后的值） |
| 90464 | 秘卷 / 通灵 / 替身 | 450 / 600 / 450 = 15 / 20 / 15 | 15 / 20 / 15 ✔ |
| 90106 秽土斑 | 豪火灭却 / 须佐能乎 | 300 / 360 = 10 / 12 | — |
| 90393 漂泊佩恩 | 轮回六道 / 六道之力 / 技能C | 150 / 480 / 240 = 5 / 16 / 8 | — |

- **槽位 02/03 的三条独立证据**：① 只有这样「一技 12.0 s」才成立（反过来会让一技=1 s）；② `runtime/cd_mem.py:8` 的 clip 注释实测「**301=一技 201=二技**」，与 `CLIP_SLOT={'attack_301':'skill1','attack_201':'skill2'}` 一致；③ `models/ninja_90464.json` 的 `key_layout_note` 记录官方槽名错位（ejn 二技能槽装的是奥义键、ay 奥义槽装的是雷剑三技）。

- ⚠ **设备侧索引 11/12 与官方槽名的冲突（2026-12-11 复核，以实测为准）**：
  · 实测：`(2042,999)` 长按 1200 ms 能放奥义（m11357）。该点对应 `com.tencent.KiHan_2560x1440(火影).kmp` 里的 **技能2 = I 键**（origin 7949,6897 → 2035,993），所以**设备上 I 键就是奥义键**，即本项目动作空间的 **索引 11（skill2）= 天守御劫 = iid 0201 = 1.0 s 基础 CD**。
  · 由此：索引 10 = 0301 炎凰燎云破 12.0 s、索引 11 = 0201 天守御劫 1.0 s、索引 12 = 0401 惊蛰破阵曲 12.0 s —— 与用户口述「一技 12 / 二技看能量条 / 三技 12」逐项吻合。
  · `models/ninja_90464.json` 的 `actions[11]/[12]` 名字与设备相反（它按官方槽名把 11 写成惊蛰破阵曲、12 写成天守御劫），**读该 JSON 做按键映射时要以设备实测为准**；`game_cd_map()` 走的是设备口径，数值是对的。
- 全域分布（9,363 条）：450(15 s) 2,410 / 600(20 s) 1,943 / 300(10 s) 1,534 / 360(12 s) 801 / 240(8 s) 400 / 750(25 s) 351 / 540(18 s) 204 / 900(30 s) 161 / 270(9 s) 109 / 150(5 s) 108。
- `summon` 里 600(20 s) 1,159 条、450 只有 5 条 → 与用户「只有蛤蟆文太 15 s，其余全部 20 s」**方向一致**（表里 cd=450 的 5 条是野原琳/火龙卷/云隐通灵，正好是特例）。
- `sub` 里 450(15 s) 972 条、300(10 s) 171 条 → 替身不是全员 15 s，按忍者有差异（STATE §10 的「替身 15 s」只对 90464 成立）。

### L3. 落地模块

- `runtime/cd_table.py`：`load() / ninjas() / for_ninja(nid) / cd_frames(nid, slot) / cd_seconds(nid, slot) / skill(nid, slot) / remaining(nid, slot, frames_since) / find_by_name(kw) / summary()`。CLI `--summary / --ninja NID / --find 关键字`。
- `runtime/skill_cd.py`：`CDTracker(ninja_id, t=clock)`，方法 `press(slot, now) / remain(slot, now) / ready / frac / snapshot / ready_mask / reset`；无状态版 `remain_of(ninja, slot, seconds_since)`。`--selftest` 全过（8 项断言）。
- `runtime/nrt_actions.py` 末尾新增 `CD_SLOT_OF / game_cd_sec(ninja, action) / game_cd_map(ninja)`，与原有本地退避 `CD{}` **共存不冲突**（前者是游戏冷却，后者是动画退避）。`game_cd_map(90464)` 返回 `{10(SKILL1):12.0, 11(SKILL2):1.0, 12(SKILL3):12.0, 13(SUB):15.0, 15(SUMMON):20.0, 16(SCROLL):15.0}`（修映射后）。`extras` 用 `_norm()` 归一化 `extra1→extra`，避免 90393 的 `0801 技能C 8.0 s` 查不到。

### L4. ⚠ 触发时刻必须来自「成功释放」，不能来自物理按键

对 90464 / 90274 / 90081 等的真人录像做「同技能相邻两次按下」间隔统计（共 784/650/216 组）：

- `U`（一技）：min 1 帧、13.6% 的间隔 < 30 帧（1 s）、27.6% 落在 0~2 s 档。
- `I`（二技）：24.6% < 1 s；`O`（三技）：27.8% < 1 s。
- 隔 12~14 s 出现一个**次峰**（`U` 16.6% / `I` 10.6% / `O` 19.4%），与配置 CD 12 s 吻合，但那只是长尾里的一个小鼓包。
- 用「众数档是否落在 CD ±2 s」判定：52 组里平均只有 **20%** 命中 → **按键流本身不是释放流**。

→ **结论**：冷却中按键照样写进录像（玩家会连点/预输入），所以 `press()` 只能由「动画 clip 切到 attack_<n>01」或回放事件触发。拿物理按键当触发，`remain` 会恒为 0，等于没做。

### L5. 未定语义的 vkey 码（0x7d/0x7c/0x74/0x6a/0x69/0x73/0x26/0x78）不是「释放确认」

试过「技能键按下后 0~90 帧内最近的未定码」这条路：按 `RV.events()` 给的 `state` 过滤技能按下（`st==1`）后样本数 = **0**（`rec_vkey.py` 对大部分码 `state` 恒 0，`0x0b`（J）也恒 0）。改成不滤 state 后，8 个未定码的延迟分布没有固定峰。→ **别再用它们当释放确认信号。**

### L6. 别再做的事

- 别再用「CD 周期反推技能码」（DEAD_ENDS I1 已证否）。
- 别再在内存里找剩余 CD 秒数（B3 已证否：只有全局帧计数 `KHActorClock.m_frameIndex` @ `clk+0x44`，30 fps）。
- 别用 `cd_of()`（本地退避）当游戏 CD —— 它是动画前摇，`attack 0.25 / skill1 1.2` 与游戏 12 s 完全不同。

### L7. 「`cd_frames = None` 就是无 CD」是错的判据（2026-12-11 用户确认）

用户 m15990 原话：「白面具三技能是奥义，没有 CD，但是要满奥义点释放。但是游戏有时候会更新，忍者数值会有调整。等到更新时我会告诉你，然后你再读一下新的 CD。」

- **`None` 有两种成因**：① 真·无 CD（奥义 / 召唤 / 子技能 / 普攻）；② 换了一套 block 写法没解析到（90106 木遁·树界降临、90035 风遁·螺旋手里剑、90393 星爆天穹寂灭斩都是这种情况）。**不能一律当「无 CD」**。
- **不要把 `skill3` 当奥义的别名**。90464 三技能「惊蛰破阵曲」有 12.0 s CD。全表 `0401` 槽 93.8% 无 CD、仍有 6.2% 有 CD → 只能逐忍者确认，确认表在 `models/ult_skills.json`。
- 奥义的两个真实特征：**配置无 CD + 需满 4 奥义点**。后者在配置表里没有字段，只能靠用户确认或实战观察。

### L8. 别再把 skillgroup 解析逻辑写进 .tmp（2026-12-11）

- 解析器已固化：`runtime/skillgroup.py`（`parse / export / load / diff / sec`），刷新器 `scripts/cd_refresh.py`，一键 `scripts/更新CD表.cmd`。
- 产物 `models/skillgroup_cd.json` 顶层**多了一个 `_meta` 键**（src / src_bytes / sha256 / parsed_at / n_records）。任何 `for nid in load()` 的旧代码都会把 `_meta` 当忍者遍历 → 已在 `cd_table.load()` 里 `d.pop('_meta')`，**但直接 `json.load` 这个文件的脚本要自己剔**。
- 设备上取文件：`files/<最高版本号>/StreamConfig/skillgroup.bytes`，版本目录按数字段排序取最大（`1.80.80.8` 是 2026-12-11 的当前值）。
- `adb pull` 目标路径含中文必失败 → 脚本统一先落 `C:\Temp\skillgroup.bytes`。

### L9. 技能 CD 表已通过用户验收（2026-12-11，可作为训练真值）

用户 m15990 原话：「三条全对」。验证项：90464 一技 12.0 s / 90464 三技 12.0 s / 90081 二技「神威」12.0 s。
另加一条用户补充的机制：90081 三技「通灵之术·外道魔像」= 奥义、无 CD、需满奥义点。
→ **CD 表可以当训练用的 CD 真值，不用再靠像素读技能图标倒计时。**

## M. 对手技能 CD 能不能读 / 怎么知道对手放了什么（2026-12-11 深夜，用户 m16084 问）

### M1. CD 表**确实包含**通灵与秘卷，但口径是「按忍者模板」，不是「按玩家实际携带」

- 槽 `0601` summon：**1593 / 3584** 个忍者有条目。CD 分布：`600帧(20.0s)=1159` / `None=402` / `450(15.0s)=5` / `300(10.0s)=5` / 其余零散。
- 槽 `0501` scroll：**1756 / 3584** 个忍者有条目。CD 分布：`450(15.0s)=1058` / `None=641` / `300(10.0s)=20` / 其余零散。
- 条目名形如 `通灵兽技_XX` / `密卷技_XX` / `XX通灵兽技` / `XX密卷技`，**同一忍者只有一条** →
  表里记的是「这个忍者模板下的通灵/秘卷位 CD」，**不是「这个玩家带的蛤蟆文太 / 追牙术」**。
- 全部 0601 里 CD≠20.0 的只有 30 个忍者（如 90831/90832 野原琳 15.0、50758 漂泊佩恩 25.0、50754 30.0）。
- `92xxx` 段是**通灵兽动作本体**（122 个不同名字，如 `忍犬·大军` / `猿魔·乱舞` / `蛤蟆铁炮`），CD 单一值、绝大多数 20.0 —— 可按通灵兽名查，但**仍然不是玩家的配置**。
- ⚠ 用户 m16096 更正：录像 `f2` 玩家块里的 `'追牙术'` / `'火•弗卡伊'` **是战区名称，不是秘卷名**。别再拿它当秘卷证据。

### M2. **游戏 HUD 不显示对手技能 CD**（本机实测，别再试像素法）

练习场 `P.cast('技能一')` 让敌人出招后的像素差分（阈值 60，全 RGB 绝对差求和）：

| 区域 | 什么都不做 1.5 s（基线抖动） | 敌人出招后 |
|---|---|---|
| 左上对手 HUD (y0-300, x0-1100) | 2404 | **3462** |
| 右下我方技能区 (y900-1440, x1500-2560) | 423 | 42102（面板动画） |

→ 对手区只涨到基线的 1.44 倍，且无图标结构 → **对手侧没有技能图标/CD 遮罩可读**。
→ 火影手游 HUD 只给自己的技能区（右下），对手只有血条。真实对局同理。

### M3. 对手 CD = 查表 + 反推触发时刻，不是「读」

- **总 CD 随时可得**：拿到对手忍者 id → `cd_table.cd_seconds(nid,'skill1'|'skill2'|'skill3'|'scroll'|'summon'|'sub')`。
  忍者 id 在录像 `top.f2 → f2.f1 → 每玩家 → f4 → f7` 里有；对局加载/结算界面也能读到。
- **触发时刻没有直读通道**（与 B3 同根因：内存里没有「剩余 CD 秒数」字段）。三条路按可靠性：
  1. 离线：录像里 P=2 的 13B 锚点 + vkey 流（**侧别未证实，见 M4**）
  2. 在线：我方血量突变 + 对手动画切换（坐标未通）→ 只能到「对手打中了」，分不清技能
  3. 在线像素：**不可行**（M2）

### M4. vkey 流是否含对手按键：**未定**，不要当对手动作标签用

6 场统计（vkey 条数 / 双方 13B 锚点之和）：`1.15 / 1.46 / 0.00 / 1.13 / 1.03 / 1.19`。
13B 锚点侧别分布（120 场）：P1 主峰 `X=2`（38,307）、P2 主峰 `X=3`（24,120）→ **两侧确实都在录**。
但 vkey 记录**没有侧字段**（历史实测：五种位置规则在只有 P1 按键的标定局上全 50/50）。
→ 要定论必须做**双向标定**：小号对局里让对手只按固定几个键，看是否出现对应码。**当前不可用。**

### M5. 对训练的实际影响（战略判断）

- **离线 BC 训练不缺这块**：录像里的「观察」本来就缺，对手动作是缺失特征的一部分，加不加对手 CD 不改变上限。
- **在线实战才需要**：那时第一环（查表）已通，第二环（检测释放）只有离线一条路。
- 优先级建议：先补**自己**的观测完整性（坐标、血量内存），不要先啃对手 CD。

## N. ★ ADB 指向错模拟器 —— 连续三天假故障的根因（2026-12-12 修，最贵的一条）

### N1. 症状（全部是假象）
`pos_mem.locate()` 扫不到角色、`pos_field.json` 坐标恒为 `7.223,-0.683,-2.610`、`addr_live.ensure()` 报 `NeedScan`、
`hp_mem` 三个地址永不动、全内存 float 差分 237 万个候选全是垃圾。这些在 12-11 被写成「本版本内存布局变了 / POS_OFF=0x10 不匹配」。
**真正的根因是 adb 连错了设备。**

### N2. 根因
- 本机有两个模拟器：**雷电**（`D:/leidian/LDPlayer14/adb.exe`）与 **MuMu Player 12**（`D:/MuMu Player 12/nx_main/adb.exe`）。
- 两者的 `adb devices` **都报 `emulator-5554`**（同名不同机，serial 无法区分）。
- `runtime/adb_path.py` 的 `_CANDIDATES` 把 MuMu 排第一 → `find_adb()` 永远返回 MuMu 的 adb。
- MuMu 那台上只有 `com.android.launcher3`（它自己的桌面），**游戏根本没装/没起**。
- 于是 `pos_mem` / `addr_live` / `hp_mem` 的 adb 全打在 MuMu：能看到设备、能起 shell，但 `ps | grep KiHan` 空、`/proc/<pid>/maps` 不存在 → 上层只看到「扫到 0 个 Transform」。

### N3. 修法（已落地 `naruto-ai/runtime/adb_path.py`，备份 `naruto-ai/runtime/adb_path.py.bak-20261211` 5,614 B，`py -m py_compile` EXIT=0）
- `_CANDIDATES` 顺序改为 **雷电优先**（`D:/leidian/LDPlayer14`、`C:/leidian/LDPlayer14`，最后才是 MuMu）。
- `find_adb()` 在多个候选都存在时**逐个实测** `adb shell pidof com.tencent.KiHan`，谁有输出用谁（新函数 `_sees_game(exe, pkg="com.tencent.KiHan", timeout=8)`）。只有一台可用时不探测。
- 实测：`find_adb()` → `D:/leidian/LDPlayer14/adb.exe`，`find_serial()` → `emulator-5554`，`addr_live.pid()` → 真实游戏 pid。

### N4. 判据（写进任何新脚本）
```python
import adb_path
ADB = adb_path.find_adb()      # 不要再写死 D:/leidian/... 或 D:/MuMu/...
# 自检：adb shell pidof com.tencent.KiHan → 有输出才算对
```
**任何「读不到内存 / 扫不到对象」的结论，先验证 adb 指向，再怀疑内存布局。**

## O. 反复全量扫描把游戏打崩（2026-12-12，用户原话 m16403「总是崩溃」）

### O1. 实测崩溃记录（`adb shell logcat -d -b crash`）
```
12-11 23:57:12  pid 2110   SIGSEGV SEGV_MAPERR fault addr 0x4000206a5980  tid Thread-186
12-12 00:01:04  pid 31549  SIGSEGV SEGV_MAPERR fault addr 0x0           tid Thread-218
                backtrace #00 je_large_dalloc+29 (libc) → 堆损坏（jemalloc large dalloc）
```
两次都在连续跑 `nrtunity --scan --loose --limit 400000`（单次 1.4~1.6 s、吐 3~6.6 MB、11~13 万个 transform）之后；进程 uptime 仅 230 s。

### O2. 教训
1. **`nrtunity --scan` 不免费**：要 dump 十几万个 Transform，在 x86_64 + houdini 上反复做会踩堆。**一轮实验最多扫 2 次（A/B 快照），扫完立刻落盘做离线差分。**
2. 需要「稳定 + 位移」判据时，离线用多次落盘扫描求交集，**不要在线反复扫**。
3. 扫描期间别同时跑 `nrtread` 的大范围 `read_block`（内存压力叠加）。
4. 崩溃后 pid 必变（本轮 2110 → 31549 → 32738），所有带 pid 的缓存立刻作废。

### O3. 崩溃后恢复
```powershell
$ADB='D:\leidian\LDPlayer14\adb.exe'
& $ADB shell "su -c 'killall -9 nrtunity nrtmeta nrtmeta2 nrtclass nrthunt nrtdirty nrtctl' </dev/null"
& $ADB shell pidof com.tencent.KiHan     # 变了就重登（QQ 登录六步见 E 节）
py -u .tmp\_chan3.py                      # 重起 9701/9703
```
`killall -9 nrtread nrtact` 有时杀不掉（报 `bind: Address already in use`）属正常，此时端口仍通，直接用 socket 自测即可。

### O4. nrtunity 必须绝对路径
`adb shell "su -c 'nrtunity --pid N --scan'"` → `sh: nrtunity: inaccessible or not found`（rc 127）。必须写 `/data/local/tmp/nrtunity`。
另：`su -c` 里的命令**不能有裸 `--` 开头的参数被外层拆走** —— 实测 `su -c /data/local/tmp/nrtunity --pid 2110 --scan` 会报 `su: unrecognized option --pid`，必须整条用单引号包住：`su -c '... --pid 2110 --scan ...' </dev/null`。

## P. 2026-12-12 01:45 本轮新证否（对手 CD 内存路线）

### P1. Il2CppDumper 离线 dump 不可用 —— 元数据被自定义加密
`.tmp/dump/global-metadata.dat`(43,575,568 B) 与 `.tmp/il2cpp/global-metadata.dat`(44,576,004 B)
**头 4 字节都是 `94 43 72 12`** → magic=`0x12724394`，不是标准 `0xFAB11BAF`；版本字段读出来是 `-325170408`。
实跑 `.tmp/ildump/Il2CppDumper.exe libil2cpp.so global-metadata.dat out` →
`ERROR: Metadata file not found or encrypted.` 然后卡在 `Console.ReadKey`。
（若哪天还要试：本机只有 .NET 7.0.20，dumper 要 6.0.0 → 必须 `$env:DOTNET_ROLL_FORWARD='Major'`。）
→ **不要再用 metadata 反查字段偏移**，只能靠活进程标定。

### P2. libil2cpp.so 没有可用的 il2cpp 导出
ELF64 / e_machine=183(x86_64) / 26 个 section，`.dynsym` 2689 项、`.dynstr` size 0x1af87。
**2688 个导出里 "il2cpp" 前缀 0 个**（只有 `malloc/free/socket/connect` 这类 libc 转发桩）。
→ 不能靠 `dlsym` 按名找 `il2cpp_class_from_name` / `g_MetadataRegistration`。

### P3. sig9 唯一候选是假阳性（0x7540ff15d040）
纯 dd 通道扫 1267 MB 只命中 1 个 sig9 → `tf=0x7540ff15d040 x=-5.0000 z=-2.0000`。
读 tf−0x100 起 0x400 B 证明周围是 **stride 0x30 的指针三元组表**：
`[+0x00]=0x7541f359f570 / [+0x08]=0 / [+0x10]=1 / [+0x20]=0x7540fef6a3c0` 反复出现，
`tf+0x10`（应为 owner 反指针）= 表里的同一个指针、`tf+0x20` 也是 → 不是 KHTransform。
指针反查 0 命中（定向 44 MB 1.8 s + 全量 91.1 s 都是 0）。
**新判据**：sig9 命中后先看 `tf+0x10` 是否指向一个 class 名合法的对象，再决定要不要反查。

### P4. 全量扫描必崩，跟用哪条读通道无关
pid 6985 用 `KH_FASTSCAN_MB=0` 强制走 toybox dd，扫 1267 MB（90.6 s）+ 扩段 2530 MB（148.4 s），
**扫完 45 s 后** `12-12 01:35:30 Fatal signal 11 ... je_large_dalloc+29 (libc) → je_free → libtcb.so` 堆损坏。
→ 老 A1 结论「崩不崩看块大小不看总读量」**只对单次读成立**；整轮全量扫描照样把游戏打死。
**规则：不扫。需要地址就走 `nrtclass` 枚举对象，别再扫内存。**

### P5. `nrtclass` 是好的零扫描工具，但旧字段偏移筛不出真 actor
pid 6985 实测（进程健康时）：`[maps] 5338 segments (5 ms)` → `"KHPlayerActor" 字符串命中 20` →
`klass*=0x7541f24c5150 refs=1041` → `objs 300`，全流程 10.3 s，不崩游戏、不需要 su 之外的权限。
**但**用旧偏移筛（`+0x3A8` KHStatusComponent / `+0x390` model / `+0x368` AI）结果 `actors=0` —— 字段偏移要重标定。
另：`nrtclass` 必须以 `su -c '...'` 形式跑（直跑报 `load_maps failed` rc=3）。

---

## Q. 离线解析录像：能解到哪一步（2026-12-12 11:30 实测）

### Q1. 「纯解码录像 → 逐帧 hp/CD」在信息论上不成立（硬上界，别再试）
按 13B / 6B vkey / 其余 三分区算香农熵（.tmp/_pl32.py，2026_10_27T17_36_41 5 回合）：
- r0 30.1 bit/帧 / r1 30.9 / r2 26.9 / r3 30.0 / r4 36.5 → **全片约 30 bit/帧**。
- 对照：输入假设（每帧每侧 1 个动作 = 9 向 × 21 战动 ≈ 7.6 bit，两侧 15 bit/帧）；状态假设（pos_x/z + hp + 4 个 CD ≈ 80~110 bit/侧，两侧 170 bit/帧）。
- **30 ≪ 170，差 5~6 倍** ⇒ 录像里装的不是逐帧状态。配合 H2（确定性重演：REPLAY_HASH matched）与 I6/I7（13 B 是周期性快照、6 B vkey 与真实按键一一对应），结论闭合：**录像 = 输入 + seed + 每帧 rand 的哈希**。
- 注意：早前按 body 整体熵算出的 19.5 bit/帧是**低估**（分区后 30.1），旧数字不要再用。

### Q2. 13B 记录的三类模板（.tmp/_pl42.py 锚点法复核）
- 用 body.find(b'\xf3\x03') 做锚点（i=k-4，校验 b[i+1]==1 and b[i+2] in (1,2) and b[i+3]==1 and b[i+8]==1 and b[i+9]==0x40 and b[i+10]==0）与贪婪扫描**结果完全一致**（r0 295 条 / r1 463 条，差 0）⇒ 解析器无漏扫、无错位。
- **覆盖率 31.9% / 32.6%**（13 B × 条数 ÷ body）。剩余 67% 不是扫描吃歪，是真的还有别的记录。
- 记录间隔众数 **13**（r0 164 次 / r1 272 次），其次 22/28/34/47/31/32/38 ⇒ 记录是**变长**的，13 只是最常见的一种。
- 除 13 B 外还有：6 B vkey、41 B 周期 sync 模板、以及 \`01 f3 03 <XX> <YY> 01 40 00\` 的**第三类变体**（尾 2 字节是 190~300 个不同值）。

### Q3. 录像里的按键流是「我方」的（旧的「含对手输入」推测已修正）
用严格锚点定帧 + ±3 帧对齐（.tmp/_pl43.py）：
- 我方码集 {2,3,7,8,9,10,11,18,100,101,102,103,104,110..114} 命中我方真按键帧的比例：r0 92% / r1 46% / r2 81% / r3 26% / r4 97%。
- 非我方码（0x7e/0x7d/0x7c/0x6a/0x74/0x6e..0x72）是**另一类信号**，不是对手按键：0x7e 的 st 值分布 {0:122, 1:60, 2:38, 4:15, 9:5, 8:4} 是**技能位掩码**（SKILLBITS：J=1 I=2 U=4 O=8 K=32 L=64），0x7d 恒 st=0（97/99）、0x7c st 值大范围（7/19/16/22/31/37）= 另一组位掩码。
  ⇒ 这些是「同帧多键 / 长按 / 组合技」的复合编码，rec_actionize.seq_round 已经在处理。
- **r1/r3 命中率低（46%/26%）说明帧号对齐全靠 13 B 锚点、锚点间隔可达 22~47 帧**，对齐精度不足以做严格逐帧比对。要做真值对齐必须走「冻结 + nrtread」。
- ⇒ **推翻**「vkey 数远多于我方按键 ⇒ 含对手输入」的推断（_pl36 那个比较用了宽松 6 B 模板，混进了别的记录）。

### Q4. 旧结论「本地副本被 UTF-16LE 污染」只对 3/339 个文件成立
.tmp/_pl24.py：339 个本地副本里 **336 个 raw**（直接 protobuf），只有 3 个含 \xfd\xff 特征。设备上直接 adb pull 的原始文件更是全部 raw。**以后一律 adb pull 原文件，不要再从旧副本推断格式。**

### Q5. 第二套 ID：char_id（7 位）≠ game_settings 的 all_char_ids_dict（8 位 key）
- 录像元数据解出的 char_id：9008118 / 9050101 / 9051110 / 9041799 / 9010205 / 9330206 / 9150101 / 9010206 / 9025099 / 9010607 / 9053701 / 9051210 / 9043801（7 位）。
- 字典 key：90080001, 90081001, 90082001 …（8 位，9xxxx001 形式），447 条。
- 前缀匹配对不上（9008118 的前 4 位 9008 命中 10 个 key，无法唯一确定；9330206/9150101/9053701 命中 0 个）。
- ⇒ **两套 ID 体系，映射关系未建立**。做「录像 → 模型输入」时必须先解决这个（模型 char_ids 要的是字典值 0..446）。
- 待验证方向：char_id // 1000、或 90081 vs 90081001 的 …001 后缀关系（9008118 ≈ 90081001 + 变体号）。

### Q6. arena_lab.py 当前 fight 一致率 0.0% 的原因（不是模型坏）
状态向量是**占位填充**的：血量按回合线性衰减编、CD 恒 0、位置恒定。1008 维里 399 个连续维只有约 28 个被真正填了值。
模型对零/占位状态输出恒定动作（fight=12 / lr=1 / ud=1），因此与真人 0% 一致。
**要让这个数字有意义，必须先有真状态** → 走「冻结回放 + nrtread」。


---

## R 节 逆向 / 离线框架 证否（2026-12-12 11:40）

### R1 纯离线解码录像拿不到逐帧状态（信息量上界）
- 香农熵三分区实测（`_pl32.py`）：13 B 83,388 bit + vkey 21,099 + other 136,217 ⇒ 约 **30 bit/帧**。
- 「一帧完整战斗状态」需 pos_x/z + hp + 4 个 CD + 状态位 ≈ **170 bit/帧**。差 5~6 倍。
- ⇒ 录像装的是「输入 + 随机种子 + 帧哈希」，画面靠确定性重演。**不要再试图从录像字节里凑出 hp/CD。**

### R2 13 B 记录不是「状态快照」
- 13 B 里 7 个字节恒为常量（byte1/3/4/5/8/9/10 = 1,1,0xF3,3,1,0x40,0），只有 6 字节携带信息。
- byte11-12 的 16 位域与 frame 相关系数 0.99，但 `df vs dA` 一致率仅 2% ⇒ 是另一套独立时间轴，不是帧号也不是坐标。
- byte6 与「对手受击」无相关性（帧距分布与随机基线一致，`_pl41.py`）⇒ 不是受击状态。
- ⇒ 13 B = 「帧号 + 侧别 + 序号相位 + 独立时间轴」，全是同步/校验信息。

### R3 byte6 的两侧差异不是「敌我状态」
- side1 byte6 几乎恒 2、side2 在 3/4 交替 —— 早期把它当「我方稳定 / 对手受击」的解释是错的。

### R4 录像只存我方输入
- `_pl43.py` 严格锚点定帧：我方码集命中真按键帧 92%/46%/81%/26%/97%（低的两回合是锚点间隔 22~47 帧导致对齐不足）。
- 非我方码（0x7e / 0x7d / 0x7c）= 同帧多键 / 长按 / 组合技的**位掩码**，不是对手按键。
- ⇒ 「录像里有对手输入」的推测作废。

### R5 toybox grep 在 x86_64 模拟器上会段错误
- 11:38:31 tombstone：`Cmdline: grep -iE KiHan|lowmemory|lmkd|ANR|kill|died` → `libc.so(mstep/mwalk/regexec) > toybox(do_grep)` → SIGSEGV。
- ⇒ 设备侧 `su 0 sh` 脚本里**禁止 `grep -E` 带 `|` 交替**；用 `grep -F` 多次调用，或整段落盘后本地过滤。这个崩溃会被误判成「游戏又崩了」。

### R6 换 pid 后 nrtread 必须重绑
- 现象：`adb forward` 正常、端口 LISTEN、`P` 命令返回**旧** pid、所有 `W`/`B` 读返回 `ERR read` / `unreadable`。
- 原因：设备侧 nrtread 进程存活但内部 pid 是旧的；`killall -9 nrtread` 在某些 su 环境下静默失败。
- 正解：`adb shell "su -c 'pkill -9 nrtread; sleep 1; nohup /data/local/tmp/nrtread --tcp 9703 --pid <新pid> >/data/local/tmp/nrt.log 2>&1 &'"`，再读 `nrt.log` 确认 `[nrtread] pid=<新pid> listening`。

### R7 本机跑不了游戏的 .so
- APK 里只有 `lib/arm64/`（80 个 .so），无 x86/x86_64 目录；设备是 x86_64 + arm64 翻译层（`ro.enable.native.bridge.exec=1`）。
- 本机无 qemu-aarch64、无 WSL 发行版、无 unicorn/lief ⇒ `libLocalAIService.so` / `libRoosterNN.so` 无法离线 dlopen。
- ⇒ 自造框架必须建在 **Python + tflite** 上，不要试图复用游戏的 .so。

---

## S. CD / 血量 字段名取证（2026-12-12 12:00）—— 修正 B3，是入口不是死路

### S1. metadata 里 FighterState 的字段名是完整的
- global-metadata.dat（44,576,004 B，已拉到 C:/Temp/nnrec/gm.dat）。magic 被改（94 43 72 12 vs 标准 AF 1B B1 FA），Il2CppDumper 仍不可用，**但字符串表是明文**。
- 偏移 **40,958,095** 是 il2cpp string literal 表的一段，按字段声明顺序连续排列：
  hp / mp / can_be_hit / is_free / is_liedown / stun_frame / skill1_cd / skill2_cd / substitute_cd / item_skill_cd / psy_skill_left / psy_skill_cd / available_frame_input / last_frame_input / buff_infos / element_infos / cur_skill / hit_infos / hit_combo_num / vt_level / fight_special_time_remain / skill1_special_time_remain / skill2_special_time_remain / skill3_special_time_remain / item_skill_left / skill1_skill_left / skill2_skill_left / skill3_skill_left / can_be_caught / can_be_move / be_hit_boxes / hit_boxes / hold_flag / skill1_name / skill2_name / skill3_name / skillC_name / skillD_name
- 偏移 **7,774,313** 是同一份的另一拷贝（带 FighterState / AgentInferState / InputAction 类名，字段顺序一致）。
- 同区还有 EpisodeStartData(round_time/p1_char_id/p2_char_id/state_delay_frames/fight_action_proba)、HitInfo(source_skill_id/source_id/is_from_element)、ElementInfo(element_id/mp_cost/cur_frame/frame_stage/remain_frame_in_stage/total_frame_stage_num)、HitBox(octant_1st/octant_7th)。

**结论（推翻 B3 的隐含前提）**：客户端**确实有** skill1_cd / skill2_cd / substitute_cd / item_skill_cd / psy_skill_cd 这些字段。B3「CD 只能算不能读」是**当年不知道字段名和结构、盲扫单位选错**，不是字段不存在。
- B3.1 四条盲扫判据仍是有效记录（1..40 小整数、1..60 float 秒、(cur,1000) 对、[1000,5e6] 帧号，全不命中）。
- 现在能解释为什么漏：game_settings_pvp_67.json 里 skill_n_cd{0,35}、item_skill_cd{0,60}、psy_skill_cd{0,60} 是**秒**；但同族 ElementInfo 的 cur_frame / remain_frame_in_stage / total_frame_stage_num 是**帧**（0..3600）。盲扫 1..40 只覆盖秒，覆盖不到帧。
- **别再盲扫**。按结构定位（STATE §19 的 P1/P2）。

### S2. PVP 是帧同步（lockstep）—— 对手状态本来就在本地内存
- 证据闭合链：① 录像只存「输入事件 + seed + 每帧 rand + 帧哈希」（H2 日志 [REPLAY_HASH] replay end-frame hash matched）；② 回放 = 重跑一遍模拟；③ 13 B 记录 = (frame, type, value)（日志 [PVP Replay] Record frame = {0}, type = {1} value = {2}）。
- 帧同步的必然推论：**双方客户端的完整战斗状态（双方 hp / CD / 位置 / buff）都在本机内存**，UI 默认只画自己那半边。
- 所以「人间道看得到对手 CD」= 游戏内部本来就有这份数据。**读对手 CD 不存在「信息不可得」，只有「结构没定位」。**

### S3. 私服 / 外挂读 hp+CD 的三层做法
1. **L1 内存直读（本项目主线）**：定位 FighterState 结构体按偏移读。零注入、不进 TP 视野、崩了只重启。缺点：更新即变、pid 变即废。
2. **L2 引擎内 lua / hook**：游戏自带 NNTrain lua 后处理（7 份 .enc），ctx.self / ctx.oppo 就是 FighterState 表 —— **官方 AI 脚本本身读得到 ctx.oppo**。写个 lua 把 ctx.oppo 的 CD 打到文件是最干净的入口。约束：ext_conf.json 的 lua_post_process 指定用哪个 .enc，设备上 ext_conf 是加密的（head -c 300 = 乱码，grep lua_post_process = 0 命中），改它需重签，未验证。
3. **L3 私服服务端**：帧同步下服务端只转发输入，**没有额外状态**。私服读 hp/CD 也走 L1/L2，不存在「服务端有隐藏数据」。

**最重要一条**：官方 tflite 的输入 state_normalized[1,1008] 已经包含双方 hp 和全部 CD（FighterState 21 字段 + 20 buff + 20 element 展开 1008 维）。**拿到这 4032 字节 = 一次拿全**，比逐字段找高效一个量级。

### S4. 模型层级（ext_conf.json 的 model_configs，17 条 glob）
| ai_level | glob | model_setting |
|---|---|---|
| 0（最低） | warm_* | game_settings_2022 |
| 1 | pata_*（下忍/中忍/上忍/暗部/**影**） | game_settings_2023 |
| 2 | casual_* / pvp_casual_* / pvp1_ / pvp2_ / pvp3v3_ / pvp_all_casual_* / pvp_all_sup_* / pvp_all_casual_kw_* / pvp_all_warm_* / pve_casual_* | 2024 / pvp_67 / allninja_70 |
| 3 | humanLike_* / humanLikeV3_* | 2025 / 2025_v3 |
| **4（最高）** | act_* / act1059_* | act_1009 / act1059 |

- **pvp_film_285540_iter51 不在任何 glob 里 → 这个模型不会被加载**（待上线或回滚残留）。它参数最多（4.96 M / 791 张量）、输入最多（23 个，独有 8 个 event_* / last_action_*），但当前版本不生效。
- act1059_* 四个变体（act1059_without_trag / _Obito_ / _ying_ / _ying_zetsu_）文件大小全同 **14,759,765 B**，逐字节差异 **65.3% / 78.4% / 65.6%** ⇒ **同架构、不同权重**（角色特化），不是不同网络。
- 「影」有两处：pata_ai_ying_model（ai_level 1，段位陪练）与 act1059_ying_without_trag（ai_level 4，最高档）。问「最强是不是影」必须区分这两者。

---

## T. AI 模型驻留实测（2026-12-12 12:12）—— 练习场里没有任何 tflite

### T1. 实测结论：练习场不加载 AI 模型
pid=10284，练习场（佐助[侠隐江湖] vs 宇智波斑[秽土转生]），面板「敌人攻击」已点亮。
- **内存扫 TFL3 魔数：0 命中**。扫描范围 = 所有 `rw-p` / 不设限，共 **629.1 MB**，11.0 s 读完，`b.find(b'TFL3')` 一个都没有。
  （第一次只扫 `rw-p` ≥1MB 的前 160 MB，也是 0 命中。）
- **`/proc/<pid>/maps` 里无任何 tflite / NNTrain / .enc / .lua 数据文件映射**。唯一与 AI 相关的映射是 `libxlua.so`（Lua 运行时）。
- **`/proc/<pid>/fd` 连续采样（静默期 3 次 + 点普攻后 14 次，间隔 150 ms）：0 条命中** `.tflite` / `.enc` / `NNTrain` / `.lua`。
- **logcat 搜 `tflite` / `NNTrain` / `Interpreter` / `XNNPACK` / `hotfix` / `FighterState`：全部 0 命中**。
⇒ **练习场的对手不是 AI 驱动的**（面板上的「敌人攻击」只是让木桩按脚本反击），所以整条 tflite 推理链没被唤醒。

### T2. 游戏自有 so 全表（61 个，`/data/app/~~sV1Ar2.../lib/arm64/`）
`libil2cpp.so` / `libunity.so` / `libxlua.so` / `libRoosterNN.so` / `libtersafe.so`(TP) / `libtgpa.so` / `libtprt.so` / `libcgsdk*.so` / `libgcloud*.so` / `libMSDKPIX*.so`(13 个) / `libPix*.so` / `libfmod*.so` / `libCrashSight*.so` / `libpandora.so` / `libmmkv.so` / `libqimei.so` / `libxgVipSecurity.so` / `lib_burst_generated.so` 等。
- **没有任何一个叫 tflite / tensorflow / nnapi 的 so** ⇒ 若推理真在客户端跑，只能是 `libil2cpp.so` 内嵌 TFLite Micro / 或 `libRoosterNN.so`。**当前无证据表明被加载执行**（T1 的 0 命中已排除模型驻留）。

### T3. 所以「官方最强模型」的性质要说清
- **模型文件能拿**：29 个 `.tflite` 就在 `/sdcard/.../999/NNTrain/`，已拉到本地 `.cap/nn/`（14 个），本机可用 `ai_edge_litert.Interpreter` 直接跑（2.5 ms/前向，已实测）。
- **但「排位里打你的 AI」≠ 这些模型**。推断（**未证实**）：在线 PVP 的人机/托管由服务端下发动作，客户端不跑模型 —— 证据是客户端从不加载它们。
- **这些 tflite 的用途**是客户端自带的一种「AI 训练/陪练」功能（`ext_conf.json` 的 `model_configs` 17 条 glob 按 `ai_level` 0~4 分档选模型、`game_settings_*.json` 提供 1008 维输入契约、7 份 lua 做后处理）。**这条链在练习场没被唤醒，需要在正确的入口触发。**

### T4. 对「拿官方模型训练我们的模型」的可行性判断
可行，但要分清「能拿来干什么」：
- ✅ **能当 teacher 做蒸馏/行为克隆**：模型可读、可跑、可批量出动作，只要有合法 1008 维输入。
- ✅ **能当 CD 读法的 ground truth**：`action_mask_fight[1,21]` 就是「当前哪些动作合法」的位图 —— CD 未好时该位为 0。**这是验证我们读到的 CD 对不对的最强判据**，比对着 UI 数秒准得多。
- ⚠️ **不能直接搬来打排位**：模型吃的是引擎内部 state，我们的程序要自己在外部重建同样的 1008 维，重建错一位就输出垃圾。
- ⚠️ **不能当「更强网络的起点」**：我们缺的不是网络结构也不是参数，是**观测契约**（1008 维每一位的语义）和**对局数据**。

### P4 补充（2026-12-12 12:13:53 再次实测确认）
**跨段大批量读也会崩，不只是单次大块。** 本轮为找 tflite 魔数，对全部 `rw-p`/`r--p`/`rw-s` ≥4 MB 的段按 256 KB 分块顺序读，**累计只读了 629.1 MB、耗时 11.0 s** 就触发：
```
12-12 12:13:53.645  Fatal signal 11 (SIGSEGV) code 1 (SEGV_MAPERR) fault addr 0x0 in tid 10305 (Thread-179) pid 10284 (KiHan)
  #00 libc.so (je_large_dalloc+29)
  #01 libc.so (je_free+1967)
  #02 /system/vendor/lib64/arm64/libtcb.so
  #03 <anonymous:40006014b000>   ← rwxp 152 MB 段，就是 arm64 翻译层 JIT 区
```
与 11 月那次**同一签名**（je_free → libtcb）。⇒ 结论升级为：**只要累计读取量过几百 MB，无论块大小、无论是否分块，都会把翻译层的 free 链表踩坏。**
**安全上限（实测）：**
- 单次 `block_bin` ≤ 256 KB ✅
- 单轮实验累计 ≤ **160 MB** 未崩（12:12:32 那次 167.8 MB 正常返回）
- 累计 ≥ **629 MB** 必崩（12:13:06 那次）
- 实操建议：**单轮累计 ≤ 200 MB，两次扫描之间间隔 ≥ 30 s，扫完立刻 close 连接。**

---

## T 节 追加（2026-12-12 13:40）il2cpp 字段/实例 证否与已打通

### T1 ★ 已打通：klass -> FieldInfo 数组 -> 真实字段 offset
`klass+0x80` 指向 FieldInfo 数组，每条 **0x20 字节** = `<Q name_ptr, Q type_ptr, Q 保留, I offset @+0x18>`，`name_ptr` 是可直接读的 C 字符串。第 i 条地址 = `q(klass+0x80) + i*0x20`。
实测 `KHPlayerActor`（klass=`0x7a63024c5150`，ns=`KH`）解出 `m_playerModel = 0x390`、`AI_Active = 0x370`、`m_playerVKeyCom = 0x3a8`、`m_statusCom = 0x3b0`，与历史常量完全吻合。**以后要任何类的字段偏移，先 `nrtclass --class NAME` 拿 klass，再读 klass+0x80。**

### T2 ✗ 别拿 `klass+0xf0` 当 instance_size
实测 `KHPlayerActor` 的 `+0xf0` = 0（该字段在本版本不填）。判据一律用「字段偏移单调递增且 < 0x1000」。

### T3 ✗ 扫 klass 指针找 actor 实例 —— 死的（三种判据全空）
用 `struct.pack('<Q', klass)` 扫全部大 rw 段：192MB 元数据段 263 命中、384MB Unity 堆 0、`0x7a6198800000`(147.6MB) 0、`0x7a61c4e65000`(105.3MB) 0、`0x7a61db3e1000`(46.1MB) 165 命中。逐条验证 `+0x390 -> pm -> q(pm) klass 名含 PlayerModel` 与 `pm+0x258==actor`：**0 通过**。命中的全是 FieldInfo 的 type 引用与静态字段区（地址等差 0x20 / 0x40）。⇒ 找实例必须走**指针链**（scene->pm->m_playerList），不能扫 klass。

### T4 ✗ FighterState 在练习场/真人对战里不存在实例
`kihan_replay::FighterState` 是 **AI 推理用的状态快照**（配套方法 `BuildAIAgentInferState`、类 `AgentInferState`）。实测练习场（不加载任何 AI 模型）内存里没有任何 FighterState 实例，扫 klass 指针亦 0。⇒ **别再去内存里找 FighterState 对象**；CD 真值走 `PlayerModel` 的 `ItemSkill`（`+0x1c cdTimes` / `+0x24 lastFrameIndex`）与 `BattleUISkillComponent` 的 `SpellSlot`（`+0x44 isCD` / `+0x48 isCDTimeEscape`），代码在 `runtime/panel_stats.py` 与 `runtime/ui_component.py`。

### T5 崩溃归因定论（二分法：能被 `-b crash` 抓到的才是真崩）
- 真崩只有两种签名：(a) `fault addr 0x0 SEGV_MAPERR in Thread-NNN` = 我一次读太大；(b) `fault addr 0x4000206a5b80`，栈 `libhoudini.so+0x2f7513` = 我遍历了全部 rw 段（跑到 ~1600MB）。两者都带 `F DEBUG : Cmdline: com.tencent.KiHan`。
- `F DEBUG : Cmdline: grep -iE ...` 那条是 **toybox grep 自己段错误**（栈 `mstep/mwalk/regexec -> do_grep`），跟游戏无关，但会被误读成「游戏又崩了」。⇒ 设备侧一律不要 `grep -E` 带 `|`。
- **进程 40s 内换 pid 且 `logcat -b crash` 无新条目 = 重启，不是崩溃**。核对：`logcat -b events` 里 `am_proc_died [..,0,2]` 且同刻无 crash 记录，就是 relaunch 的杀-起节奏。
- 安全读法（本轮验证 16 分钟存活）：单块 <=8MB、只读**指定段**、绝不遍历全部 rw 段。192MB 段连续读 3 遍 + 46MB 段 1 遍 + 44.5MB 段 3 遍全部无碍。
---

## U 节 CD 读取工程细节证否（2026-12-12 16:06）

### U1. `arena()` 里 150~260MB 的 rw 匿名段有两个，必须自证
`0x7a6191800000`（259.6MB，内容是空的）与 `0x7a6300000000`（208MB，真 il2cpp arena）。直接取第一个会让所有 `KLASS_OFF` 命中错位。判据：`klass_name(lo + KLASS_OFF['KHPlayerActor']) == 'KHPlayerActor'`。

### U2. 扫描段序：小段优先，不要大段优先
同进程实测：按大小降 20.51 s / 820 MB / tested=819；地址升序 2.65 s / 140 MB / tested=1；**按大小升 1.56 s / 85 MB**。
大段（192MB arena、384MB Unity 堆）里 `klass` 的命中几乎全是 FieldInfo 表项的假阳性 —— 每个候选都要走 9 次 RPC 自证，代价远大于扫小段。

### U3. 「HUD 按钮 → CD 槽」映射是错的思路
实测（pid=5040）：轮盘左下(2002,1280) 无变化、轮盘中(2035,993) 打到 `skill1`、轮盘上(2303,869) 无变化；面板七键里只有 `技能一→skill2`、`秘卷→scroll` 有效，`奥义` 是复位信号。
⇒ 按钮与槽不是一对一（受形态/替身/连携影响，且面板按键指挥的是**对手**的脚本）。**槽语义一律以 `pm+0x338` 字典的 actionID 键为准**（4/37/38/39/40/41/45/46/47），不要试图从按钮反推。

### U4. `SkillModel +0x1c skillID` 与 `+0x20 actionID` 不是一回事
`+0x20 actionID` = 通用槽枚举（4/37/38/39/40/41/45/46/47），`+0x1c skillID` 才是带 resID 的技能号（904640101 等）。归槽只能看 `+0x20`。

### U5. `SkillGroup+0x28 name` 在新 pid 上读不出（返回 None）
不要用技能组名做归槽或校验；用 actionID。`grp_aid`（`+0x30`）可读且与 actionID 一致（秘卷槽 40 的 grp_aid=41，是唯一例外，属配置本身）。

---

## V 节 延迟 / 对手操作 / 坐标 —— 证否与新事实（2026-12-12 16:30）

- **V1 nrt_env 的 500 ms 不是物理延迟**：`nrt_env.py:216 lag_steps = max(1, round(0.50*hz))`，只影响奖励归因窗口。真实「点击→状态变化」实测 **22 ms（我方）/ 57 ms（对手）**。想提速改的是 hz 和 adb 通道，不是这个常量。
- **V2 每次 `subprocess.run(adb ...)` 是最大浪费**：39.8 ms vs 常驻 shell **7.39 ms**（5.4×）。30 Hz 闭环（60 步/2.00 s）已实测跑通。**别再写「起新 adb 进程」的下发代码。**
- **V3 `nrt_state.read` 有 766 ms 退化路径**：触发「两侧血量相同，打对手一下制造分化」的分支。**hp 一律走 `panel_stats.read_hp_orbs`（5.28 ms，先调 `PS._budget_reset()`）。**
- **V4 `TF_POS=0x80` 不是世界坐标**：连读稳定但值是 x=-0.0857/y=1/z=1；0x20/0x50/0x80/0xa0/0x160 五处同值。移动 0.9 s 前后，`tf` 前 0x200 与 `actor` 前 0x3c8 内**所有 float 三元组零变化** ⇒ 坐标不在这两段。**要坐标必须重新定位，别再拿 0x80 当 Vector3。**
- **V5 `InputModel.m_controlVkeys` 是空 List**：`pm+0x9f0` 对 self/opp 都存在、13 字段结构完整，但 `m_controlVkeys/m_controlAims/m_vkeyArgs` 全空、`m_controllerSid=0`、`m_controlFrameCount=0`。⇒ **对手的「虚拟按键」不从这条链走，别指望读他的按键值。**
- **V6 motion clip 名不可读**：`tl+0x20 → clip+0x10` 读成 `"0Â'"`。frame/total 可用（self 0..48、opp 0..61，30 fps），clip 语义缺失。
- **V7 Windows 上不能用 `select.select` 读 adb 管道**：`OSError: [WinError 10093] 应用程序没有调用 WSAStartup`。用 `threading.Thread(target=lambda: [q.put(l) for l in iter(p.stdout.readline, b'')])` + `queue.Queue`。
- **V8 `AdbActClient.send('rawdown'/'rawup')` 不支持**：返回 `[adb_act] 未支持命令`，0 ms。

---

## W 节  actor 生命周期 / 扫描致崩 证否（2026-12-12 17:47）

**W1｜长按复位后旧 actor 地址必须丢弃。**
复位会把战斗场景销毁重建。旧 actor 的 klass 指针残留（`kname()` 仍答 `KHPlayerActor`），
但 `+0x38 scene`/`+0x50 tf`/`+0x390 pm` 全为 0。靠缓存会一路读到全零，
表现为「CD 全 ready / hp 读垃圾」。判据：读 `q(actor+0x390)` 是否为 PlayerModel klass。

**W2｜禁止自己写「遍历全部 rw 段」的扫描脚本。**
已复现 3 次崩溃（12:13:53 pid 10284 629MB / 12:41:57 pid 15884 / 17:42:15 pid 3265 2623MB），
签名一律 `Fatal signal 11 SEGV_MAPERR fault addr 0x0 in Thread-NNN` + `libc.so (je_free+1967)`。
只用 `cd_live.CD.locate()`（小段优先 + 命中即自证即返回），它把累计读量压在百 MB 级；
`_loc13.py` 那种 2.6 GB 扫法必崩。

**W3｜nrtclass 的 `--class ... --inst` 列表第二次证实不可用。**
`--pid 4236 --class KHPlayerActor --top 1 --limit 12`（2.3 s，refs=1092）报的 12 个 obj：
5 个 `k=0x7a63024c5150` 但 `q(+0x390)` 指向 0x7a6307cad0d0 这类 arena 内部地址（不是 PlayerModel 实例）；
7 个 `UNREADABLE`（未映射）。⇒ 它的 inst 扫描命中的是 FieldInfo 引用槽，不是对象。

**W4｜`_loc18.py` 式「nrtclass 输出 + 立刻 MD 校验」也没救。**
即使把 nrtclass 与读取压进同一进程 2.3 s 内完成，地址依然是死的 ⇒ 问题在 nrtclass 的匹配逻辑，不在时序。

## X 节 观测换源 / 奥义点 证否（2026-12-12 18:15）

### X1 `pos_live.read()` 不能作为采集主源
它依赖 `models/transform.json`（`self_t/opp_t`），**pid 一变整块作废**，且不报错、直接返回 nrtread 毒值 `-12345.0`；
`_in_box` 判越界后 `Expert.read()` 返回 `None`，主循环 `break`，现象是「换了 pid 就再也采不到数据」，
而日志只留一行 `src='float' pos_ok=False why='box'`，极易误判成「正则/遮挡」。
⇒ **位置主源一律 `live_read.read()['self']['pos']`（自带 resolve，无缓存依赖）；`pos_live` 仅作降级。**

### X2 `orb_mem.get()` 默认不能扫
`orb_mem.get()` 原签名 `get(force=False)`，缓存失效时内部 `locate()` 会走 `orb_locate` 全匿名段扫描（实测 653 段 / 2576.2 MB，硬预算 2500 MB），
挂在 `nrt_env.observe()` 里等于每拍都可能触发大扫 —— 这正是 12-10 之后多次「读到崩」的来源之一。
⇒ 已改 `get(force=False, allow_locate=False)`，默认**只读缓存、绝不扫**。要显式扫必须传 `allow_locate=True`。

### X3 奥义点不能用 `live_read` 的 `mp`
`live_read` 返回的 `self['mp']/maxmp`、`opp['mp']/maxmp` 实测恒 `0/4`（连打 3 次普攻全程不变）。
⇒ `AttributeInfo.mp` 不是奥义点。唯一可靠来源仍是 `orb_px.read()` 像素（血条下 4+4 颗图标，蓝通道均值 >150 判亮），
但它 **200~320 ms/次**（band 截图），不能每拍调，必须节流（现用 `ORB_PX_INTERVAL = 0.8` s）。

### X4 面板「奥义」按钮不是出招，是复位
`.tmp/_cdmap2.py`：tap 面板奥义 (1087,491) 会让**双方全部槽的 used 一起刷新** = 重开信号。
⇒ 判「是否出招」不能看 used 是否变，要看**单侧** used/left 是否变。

## Q 节：信号 9 自杀 —— 读游戏内存会触发进程内保护自杀（2026-12-12 19:45）

**结论（本轮最贵的一条）**：游戏不是「崩溃」，是**被 kill -9（signal 9）**，而且**与读内存强相关**。

### 证据链
1. `logcat -b events` 里 19:3x 之后每一次都是：
   `am_proc_died: [0,<pid>,com.tencent.KiHan,0,2]` + `wm_finish_activity: [... proc died without state saved]`
   主进程**没有**对应的 `am_kill` 记录 ⇒ 不是 ActivityManager 杀的。
2. `Zygote: Process <pid> exited due to signal 9 (Killed)`，`/proc/meminfo` 里 MemAvailable 5.1 GB、`dmesg` 无 lmkd/OOM 记录 ⇒ 不是 OOM。
3. `/data/tombstones/` 最新一份是 `tombstone_31`（12-12 01:14），**19:3x–19:4x 没有任何新 tombstone** ⇒ 不是 native crash（SIGSEGV）。
   ⚠️ 旧结论「今天 8 次真崩溃」里的 17:42 / 18:29 / 18:37 / 18:51 那几条 **是** SIGSEGV（有 am_crash 记录），但 19:31 之后全部换成 signal 9，两种性质不同，别混。
4. **对照实验 A（静置）**：19:40:53–19:43:24 完全不动游戏，每 10 s 查一次 pid，**150 秒 pid=21803 一次没变**。
5. **对照实验 B（读内存）**：每次跑完 `nrtclass`（枚举实例）或 `nrtread` 批量读之后 **3–60 秒内** pid 就消失：
   - 19:36:06 跑 `_zc2.py` → 19:36:15 pid 18582 死
   - 19:36:55 跑 `_zd.py` → 19:37:09 pid 19457 死
   - 19:37:42 跑 `_zr.py` → 19:37:57 pid 20188 死
   - 19:39:0x 跑 `_snap2.py`（只截图）+ `nrtclass` → 19:39:25 pid 20914 死
6. **对照实验 C（换靶子）**：`su -c 'nrtclass --pid <sleep的pid> ...'` 对一个无关的 `sleep` 进程跑，**靶子 TracerPid=0、State=S、活着** ⇒ `nrtclass` 本身不 ptrace、不是工具自己有毒。

### 机制（实测指向）
- `dmesg` 里出现 `avc: denied { execute } for comm="sh" name="su" ... scontext=u:r:untrusted_app_30:s0:c73 app=com.tencent.KiHan`
  ⇒ **游戏进程自己在 fork/exec `su`**（不是我在跑，scontext 带 `app=com.tencent.KiHan`），即游戏带反 root/反内存读自检。
- `/data/misc/temp/lib64/{x86_64,arm64}/libzyte.so`（雷电 Zygote 每次启动都 `copy dst ... already existed`）是随进程注入的保护库；静态串里有 `_ZN3hsh14detect_profileEPm`、`/proc/self/maps` 两处引用。
  （**未证实**：还不能断言就是它发的 kill，只确认它是进程内被注入的保护组件。）
- 结论口径：**只要对游戏进程发起「枚举实例 / 批量读内存」，进程内保护大概率在 1 分钟内自己 `kill(getpid(),9)`。**

### 因此的纪律（必须遵守）
- **不要为了探索而反复跑 `nrtclass` / 全量扫描。** 每跑一次就是一次自杀风险，且会让用户看到「又闪退了」。
- 正确的省钱做法：**进一局 → 一次性把需要的类全枚举一遍并落盘地址 → 这一局内只用 nrtread 做小批量定点读**。
- 常驻的 `nrtread --tcp 9703` daemon（pid 6575）已于 19:44 杀掉；9703 端口已关闭。`nrtact`（9701，只注入动作不读内存）保留。

### 另一个附带纠正（别再被误导）
- `logcat -b crash` 里 19:37:27 / 19:38:19 / 19:40:14 那几条 `Fatal signal 11 (SIGSEGV) ... fault addr 0x...7ffc` 的 **Cmdline 是 `grep`**，是 **toybox 的 grep 自己崩了**（栈：`libc.so (mstep+754) → mwalk → regexec → toybox do_grep`），**不是游戏**。
  ⇒ 我上一轮把这些当成游戏崩溃是**误判**。教训：过滤 logcat 别用长正则 `grep -aE '...|...'` 直接在设备上跑，一律 `logcat -b X -d > /sdcard/f.txt` 落盘再 pull 回本机用 python 过滤。

### 追加实测（2026-12-12 19:56，静置对照延长到 12 分钟）
`_idle2.py` 每 10 s 查一次 pid，共 720 s：`T0 pid=21803 · +60/+120/…/+720 全部 ok`。
⇒ **只要不读游戏内存，游戏进程 12 分钟内 0 次退出**。这是「signal 9 由我的读操作触发」这一结论的最强单条证据。

---

## Y 节 观测链路全内存化后的证否与修正（2026-12-12 23:50）

### Y1｜~~读游戏内存必然触发 signal 9 自杀~~ → **只有 nrtread/nrtclass 会，裸 dd 不会**
Q 节记的「读内存触发进程内保护自杀」**只对 9703 通道（nrtread，process_vm_readv）与 nrtclass 成立**。
`adb exec-out toybox dd if=/proc/PID/mem` **压测 40 次 ×8 MB = 320 MB 连读、累计 9.4 s，pid 全程不变、零异常**（.tmp/_ddtest.py / _thr*.py）。
⇒ 现在所有读取走 `runtime/mem_dd_reader.py`（裸 dd + 常驻 shell），Q 节的「一次性装箱」纪律**对帧读已不需要**，但**别的通道仍然危险**：别把 nrtread 开回来做探索。

### Y2｜~~`AID_SLOT` 里 37=skill1 / 38=skill2~~ → **反了：38=玩家口中的技能一，37=技能二**
实测（`.tmp/_cal3.py`，侠隐佐助，**必须先等所有槽 left 归零再单点**）：点 (2002,1280)「技能一」→ self.aid **38**、CD 槽 skill2 起跑；点 (2035,993)「技能二」→ aid **37**、skill1 起跑。
已改 `runtime/cd_live.py:68-78`。⚠ 只在侠隐佐助上验证；换忍者用 `_cal3.py` 复测。
**教训：做按钮标定前必须先轮询到槽位空闲**，否则 CD 递减的残留会被误判成本次响应（`_cal.py` 第一版因此得出「三个按钮都只动 skill2」的假结论）。

### Y3｜~~常驻 adb shell 能用 stty raw 关掉换行转换~~ → **不能，只能软件还原**
常驻 `adb shell` 里 `tty` 返回 `not a tty`，`stty raw -echo` **静默失败**；`</dev/tty`、`-F /dev/tty`、`-opost` 五种写法全无效；`adb shell -T`（无 PTY）写 stdin 直接 `OSError: [Errno 22]`。
⇒ PTY 的 `onlcr` 一直生效，每个 `0x0a` 被撑成 `0x0d 0x0a`。若按原始字节数凑满就返回，**整帧之后的所有字段错位**（曾经 locate 一路 `scene-bad` 的真凶）。
`BinRd.raw_bin` 的修法：用 `_eff(b)=len(b)-b.count(b'\r\n')` 计有效长度，读满后 `dec = raw.replace(b'\r\n', b'\n')` 再切。

### Y4｜~~整段读（expand）能加速~~ → **必须 expand=False**
`DdReader._plan` 的 `expand=True` 会在段 ≤8 MB 时整段读，单帧飙到 **43.6 MB / 1.4 s**（12 次 _fetch / 28~39 个 dd）。
关掉后 **234 ms / calls=12 / 37 dd / 148 KB**。默认值已改 False（`mem_dd_reader.py:328`）。
页合并用 `gap=65536`（16 runs / 144 KB 性价比最好），但**必须 `_same_seg` 同段**，跨段合并会撞未映射空洞返回 EIO。

### Y5｜~~locate 慢是因为扫描算法不行~~ → **是段过滤把真 actor 所在的大段排除了**
旧 `locate` 过滤 `sz < 1 MB or sz > 64 MB`，而真 actor 在 **178.8 MB** 的匿名 rw 段里 ⇒ 扫到的 208 个候选全是 FieldInfo 假阳性。
现在扫**全部 rw 段**，并用 `KHBattleScene klass → scene+0xc8 → pmgr klass 校验 → pmgr+0x70 List` **反向下行**。冷 3.41 s / 暖 0.31 s。
**长按复位后旧 actor 变僵尸（kname 仍对、字段全 0），只有反向下行能救。**

### Y6｜~~设备侧 grep 很慢~~ → **`dd | grep -a -b -o -F -f` 有效吞吐 450~800 MB/s**
比「dd 读回 PC 再 find」快一个数量级，且不用把 2.6 GB 拉过 adb。
三个坑：① 设备 mksh 是 **32 位算术**，skip/count 必须在 PC 侧算成十进制；② `grep` **必须带 `-o`**，否则二进制流整段算一行；③ 并行写法是 `cmd1 & cmd2 & ... & wait; cat f* | base64 -w0`，`&;` 连写是语法错，dd 要带 `</dev/null`。

### Y7｜~~obs 的 260 ms 尖刺来自内存通道~~ → **全来自 orb_px 同步截图**
`fastshot.grab_multi` 与 `orb_px.read` 实测 **180~290 ms**，而内存读奥义点只要 **0.5 ms**。
奥义点已换内存主路径（`live_fast` → `self['orbs']`），observe p50 **420 ms → 54 ms**。`orb_px` 只作兜底（0.8 s 节流）。

### Y8｜~~对手 CD 没有剩余字段可读（B3）~~ → **有，且是逐帧真值**
B3 当时的结论是字段名对不上。实际 `SkillModel + DEFAULT_CD(0x198) / LAST_USE(0x1c0) / CD_TIMES(0x1c8)` 三元组 + 时钟帧号就能算 left/sec，**对手侧同样可读**。
实测（开「敌人攻击」25 s）：opp skill1 从 37 掉到 0 走完 13 个采样点、skill2 从 324 掉到 290 共 111 次变化，**每 0.09~0.10 s 掉 3 帧 ≈ 30 fps**。
进观测的入口是 `runtime/obs_opp.py` 的 `to44(obs34, opp_cd_bits(st))`（obs44），**注意 `obs_contract.EXT_DIM=34` 不许改**。

## Z 节（2026-12-13 00:10）obs44 接线阶段踩到/排掉的坑

Z1. **`if _bc is not None and v42 is not None:` 会静默吞掉 obs44 权重。**
    obs44 不是 obs42 的超集，`v42` 可能为 None 而 `v44` 有值；旧门条件让 `_pred_in` 恒 None，
    表现是「接管永不生效」但日志一切正常（bc_act 全空）。改成 `(v42 is not None or v44 is not None)`。
    `runtime/autoplay.py:4690`。

Z2. **`_flush` 是白名单式重建 dict，新字段不在里面就整列消失。**
    本轮 `pend.append` 加了 `'obs44'` 但 `_flush` 没加 → 日志里 6 行全是 `'obs44' in row == False`。
    这与历史上 want/starve/recov 被吞是同一个坑（`runtime/autoplay.py:4131` 的注释就写着）。
    加列必须**同时**改 `pend.append` 和 `_flush` 两处。

Z3. **`--use-obs44` 与 `--use-obs42/--use-obs50` 必须互斥硬失败。**
    两者是不同的向量（一个是「34+对手10」，一个是「40+空气2」），同时置位会让 KEY 选一个、
    语义却是另一个。已在 `train/build_bc_atk.py:378` 显式 `return 2`。

Z4. **`print("[bc_atk] 维度 %d（obs44...）" % (DIM, KEY, skip_no34))` 会 TypeError。**
    格式串里只有一个 `%d`（DIM），KEY 是字符串塞不进 %d。实测报
    `TypeError: %d format: a real number is required, not str`。改成 `% (DIM, skip_no34)`。

Z5. **`.tmp/_f44.txt` 这类清单必须先建文件再传 `--files`。**
    `build_bc_atk --files` 只吃存在的清单文件，路径不存在直接 FileNotFoundError（不是 glob）。
    清单内容是 `.cap/` 下的纯文件名、一行一个、无 BOM。

Z6. **冒烟用途的假 obs44 不能当训练数据。**
    本轮用「把我方 10 位取反」伪造对手位来验链路（`.tmp/_mk44.py`），
    建集只有 24 个样本、3 个分组、动作分布 {9:22, 23:2}。它的唯一用途是证明
    `--use-obs44` 能读、能算统计。任何 balacc 数字都无意义。

Z7. **`obs44` 的尾部 10 位语义必须锚在 `obs_contract.CD_SKILLS`，不许自创顺序。**
    一旦顺序与我方那 10 位不同构，「我方 skill1 好了」与「对手 skill1 好了」在下标上就无法类比，
    模型要重新学两套语义，等价于白扔一半样本。`runtime/obs_opp.py` 已按 CD_SKILLS + VARIANT_OF 写死。

Z8. **观测里的对手位 None 只能写 0.0，不能写 1.0、也不能用我方值顶替。**
    None 的语义是「对手没有这个槽（变式招）」或「这一拍没读到」；
    写 1.0 等于告诉网络「对手这招随时能放」，会诱导它去送；
    用我方值顶替则是伪造事实。`runtime/autoplay.py:4568` 的 `_ob` 列表推导已按 0.0 处理。

## AA. 2026-12-13 00:20 回放/战报当训练数据 —— 实测证否（含「回放态没有活 Fighter」）

### AA1. ~~回放播放中 `cd_live` 必然 resolve 失败，且原因不是段过滤~~（2026-12-15 10:3x 翻案，见 AA7）
- `live_read.Fast().build()` 在回放播放中抛 `RuntimeError: cd_live.resolve 失败: scan-miss(251)`。
- 手工复核（pid=17475，回放播放中）：`klass_of('KHBattleScene')`=0x7a6300da0b60，`_grep_hits` 命中 **256~299** 个，
  但「`c.kname(h)=='KHBattleScene'` 且 `q8(h+SCENE_PM=0xc8)` 的 kname=='KHPlayerManager'」的候选 = **0**。
  ⇒ 不是 Y5 那种「段被过滤掉」，是真没有活的 PlayerManager。

### AA2. ★ ~~回放态**存在**一个 KHPlayerActor，但它是空壳（这是本条的关键）~~（2026-12-15 10:3x 翻案，见 AA7）
- `klass_of('KHPlayerActor')`=0x7a63024c5150，命中 151~157；kname 与 PlayerModel 都合法的只有 **1 个**：
  `actor=0x7a619bd13a80 / pm=0x7a61c6086000 / scene=0x7a61b08132c0(KHBattleScene) / tf=0x7a61c6064480(KHTransform)`。
- 但字段全空：`ismain=0`、`A_CLOCK(0x240) 指针=0x0`、`A_TF(0x50) 指针=0x0`、`AttributeInfo(PM+0x38)=0x0`（hp 读不到）、
  `aid=0 / prev=4 / atk=0 / canmove=1 / dead=0`，连采 10 拍（1 s/拍）全部一致。
- ⇒ **回放是「画面层重演」，不实例化战斗 Actor**。所有依赖 actor 字段的采集手段（hp / pos / CD / aid）在回放里一律读不到，
  包括 `replay_hunt.py` 的 HealthBar 指纹法和 `replay_state.py` 的三传感器。**别再试。**
- ⇒ 也解释了 `_from_scene` 的 `why='players=1'`：list 里只有 1 个合法 actor，凑不出 self/opp 两个。

### AA3. 回放里**没有暂停按钮**（I3 的观察仍成立，SIGSTOP 也救不了）
- 本轮进「精彩战报」实际播放页，右上角只有「录像回放」标签与右侧「隐藏」眼睛图标；左上是回合数与倒计时。
- §17 / K1 的 `kill -STOP` 只能冻住进程，但回放态本身没有可读的 Fighter，冻住也只是冻住一个空壳 → **冻结对回放无意义**。

### AA4. 精彩战报 `.pvp` 与 LocalRecord `.bin` **不是同一种容器**，旧解析器直接失效
- `py -u runtime/replay_parse.py --file .cap/replays/h1.pvp`：**回合 6 / 总帧 0 / 时长 0.0 分钟 / 按键 0 次 / 状态采样 1813 条**。
- 13 B 采样能扫到（解出 28.7%~69.9% 字节），但 `frame` 字段**全 0** → `.pvp` 的帧号不在同一个位置，
  旧模板 `[frame%256][01][side][01][F3][03][b6][b7][01][40][00][b11][b12]` 对 `.pvp` 不成立。
- ⇒ 历史语料（336 场 / 173,860 条按键 / ~20 h）全部来自 LocalRecord `.bin`。
  `.pvp` 要复用必须**先做容器头解析**（未做，工作量未知）。
- 设备 `CacheRecord/` 当前 6 个 `.pvp`（1 个 UKF 19,780 B + 5 个 pvp1v1 65,368~87,465 B，最新 2026-11-13），**没有新抓的**。

### AA5. 结论（给用户的答复口径）
- ~~本地回放（LocalRecord `.bin`）：能当动作标签，不能当状态标签（H1/R1 已定，本轮再次印证）。~~
- ~~精彩战报（`.pvp`，即「点观看重演」）：比 .bin 更差 —— 连动作标签都拿不到（解析器不认），且播放态无 Fighter → 唯一可用的产物是录屏画面，不是状态序列。~~
- ~~想拿「高手对局」当训练数据，可行路径只剩：画面理解（视觉 BC）或让真人/AI 在练习场真打时同步落内存日志。~~
- → **2026-12-15 修订**：以上只对「离线解析 .pvp / 旧会话的空壳 Actor」成立；**在线播放精彩战报时** `live_collect` 走 static 链可读到动态状态并落盘，见 AA7。回放行没有真人按键输入（`in: []`），训练标签由 `aid` 段映射，和现有 live 语料口径一致。

### AA6. 导航坐标修正（2560x1440，本轮实测）
- 战报面板「观看」按钮 x≈2221；行 y **430 可用**（旧 `replay_grab.ROW_Y=[355,511,667,823]` 与
  `replay_hunt.ROW_Y=[395,632,867,1099]` 都偏上/偏下，实测 430 / 680 / 920 / 1150 更准）。
- 战报面板左侧四 tab：最近战报 / 本地回放 / 精彩战报 / 精彩时刻。
- 「观看」→ 约 6 s 阵容展示 → 战斗页；退出用左下返回 (219,1366)；练习场「退出战斗」约 (860,940)，之后约 4 s 过场。
- **官方路径（用户 m00347 口述，权威）**：`决斗场 → 段位赛 → 战报（左侧竖排第二项）→ 精彩战报（左上第二个 tab）`。
  之前的 `更多玩法 → ...` 是绕路，`replay_grab.py` / `replay_hunt.py` 里的 TAB_BATTLE=(227,853) 与此不一致，下次改脚本按这条走。

### AA7. 2026-12-15 10:3x 翻案：精彩战报播放态可在线采集（含逐回合 resID 修复）
- **导航实测（2560x1440，pid=2153）**：主城决斗场 `tap(1500,430)` → 段位赛 `tap(930,1238)` → 战报左 tab `tap(217,825)` → 精彩战报 `tap(278,952)` → 第一条观看 `tap(2200,410)`（当前布局第一行 y≈410 可点）。
- **在线回放有活状态**：`live_collect` 在播放时 `probe` 得 `pms=true, how='static', tabs=0`，自动进入 recording。会话 `.cap/live/live-20261215-103037.jsonl` 录到 1645 行 / 跨 5 回合：hp 从 3105960 变化到 1718812/1056581/639391，pos 变化 1073 次，aid/cd 均变化，frame 回落 3 次，约 10Hz。
- **逐回合忍者标签**：`live_to_npz.py` 原先把整份文件的 ninja 都写成 `_meta.ninja.self`（只首回合）；已改为每段取段首行 `ninja` 身份（`_resid = NI.self_id_from_row(r0) or _meta_resid`）。用 35+ninja 构建的临时集从 4450 样本/113 组增至 **4614 样本/120 组**：其中 `live-20261215-103037` 贡献 107 样本（rd1..rd5 共 5 组），`live-20261215-103620` 贡献 57 样本（rd1..rd2 共 2 组）；`live-20261215-103410`（中途接入、仅 27.7s）贡献 0。临时产物 `.tmp/ui_live35_replaytest.npz`（未覆盖 data/）。
- **resID 旧缓存 bug 与修复**：旧 `obs_ninja._RESID` 按 actor 地址永久缓存，回放换人复用地址时 rd1 右侧把佐助[须佐能乎]读成 90448_1[带土·漂泊浪客]；已给 `warm/warm_from` 加 `force=True` 重读，`live_collect.ensure_chain` 固定传 force=True。新会话 `live-20261215-103620.jsonl` 实测 rd1 = `['90294_p','90097_p']`（长门[青年] vs 宇智波佐助[须佐能乎]，对上截图）、rd2 = `['90294_p','90240_p']`（我爱罗[忍界大战]）。旧会话 `103037.jsonl`（修复前录）的 rd1 opp 仍是错误 90448_1，若并入训练需清洗或剔除该段。
- **可训练的动作标签口径**：回放行 `in: []`、无真人按键；`live_to_npz.py` 的动作标签来自 `aid` 段映射（`AID_ACT`，与现有 live 语料相同），因此回放能进入 BC 训练，但语义是「画面/动画动作」不是按键；纯状态分析可用全部行，BC 只取可映射段。当前 `data/ui_live35.npz`/`ckpt/ui_live35.pt` 仍是旧 4450 样本/40 维，尚未覆盖。

### AB. 血量读数的四条已证否路线（2026-12-13）

按时间顺序，全部重试过、全部不成立：

- **AB1. `ai + A_TSS_HP(0x1c0)` → hp_slot → hp_inner → arr[idx]^key**（`live_fast` 原链路）
  解出来**恒等于 maxhp 3105960**，打掉 11% 血之后仍然不变。这条路从 2026-11 一直用到 12-13。
  ~~期间所有 `hp_self/hp_opp` 恒 1.0 的语料都源于此~~ → **缩小口径**（2026-12-13 01:38 全语料审计，
  见 STATE §30.3）：339 个带 obs 的文件里只有 **32 个 / 10,531 行**（1.5%）血量是死值，
  其余 307 个文件的 `hp_opp` 最高有 2452 个唯一值、本来就是活的。
  另有独立的一件事：**238 个文件（59.5 万行）的 `hp_self` 恒 1.0** —— 那是练习场我方不掉血，
  与这条死链无关。**已换成 fighter table，见 STATE §29。**
- **AB2. `models/hp_field.json` 的 4 个 cur/max 地址**：pid=17475 那份（12-13 0:03）读就抛
  `RuntimeError`，是死快照。`hb_live`/`nrt_state` 拿它当兜底会静默拿到 None。
- **AB3. `models/hp_side.json`**：内容 `{"pid": 20094, ...}` 是旧进程；`htable.load_side()` 因
  pid 不符返回 None → `htable.read_pair()` 恒 None。
- **AB4. `runtime/hp_fast.py` 的 `FP={0x0F8:124238, 0x100:256}` 快扫**：`find(pid, budget_mb=384)`
  扫 379.5 MB / 40.2 s 后返回 `{'self': None, 'opp': None, 'how': 'hp_fast(未凑齐)'}`。
  它的判据只在「极小段」里找，扫漏了真正那张表。**不要再用它。**
- **AB5. `nrthunt --drop` / `--pair` 在 `ai/pm/actor` 三个结构里做差分**：
  `self pm` / `self ai` / `opp pm` / `opp ai` 打完一套后 **变化 0 处**；
  `actor` 只有 +0x388/+0x38c 的动作状态计数器在动。**血量字段不在这三个结构里。**

替代品就是 `runtime/hp_true.py`（fighter table），见 STATE §29。

### AC. 判敌我的两个坑（2026-12-13）
- `+0x198` 在这版游戏（pid=17475）**两张表都读成 1**，文档里「我方 0 / 对手 1」已过期 → 别用它判敌我。
- `+0xC8`（PlayerModel 指针）可靠：与 `live_fast.frame()` 的 `self['pm']/opp['pm']` 精确相等。
  但它在 build 时必须活着 —— 换场景/重启后为 0，此时 `hp_tbl_n < 2`，要重建。
- 「让木桩打我」用面板「敌人攻击」开关 + 等 20 s，**两次都没让任何一张表掉血** ——
  练习场的木桩 AI 默认不主动进攻（或需要站进它的射程且它还有 CD），这条路不能用来判敌我。

### AD. 两条 nrtread 连接必须分清：`R` 命令整体回空（2026-12-13）

同一台设备、同一个 pid，**存在两条互相独立的 nrtread 连接**，坏一条不影响另一条：

| 连接 | 谁在用 | 协议 | 2026-12-13 状态 |
|---|---|---|---|
| `cd_live.CD(pid).rd` / `live_read.reader()` | 血量（`hp_true`）/ 坐标 / CD / 奥义点（`live_fast`） | `B`（block_bin，256 KB 块） | **正常**，build 1.0~4.6 s、frame p50 39~205 ms |
| `addr_live._RD`（`A._fast()` 拿到的全局 Reader） | `hit_live` / `actor_live` / `box_live` / 判定框 | `R`（read_i32 单/多地址） | **坏过**：设备侧对 `R` 回空字符串 |

- 症状：`RuntimeError: nrtread: _cmd_once 重试仍失败；首次原因 RuntimeError: nrtread: R 0x7a61d9537e10 -> `（箭头后为空）。
  连单地址、双地址、4 地址、12 地址**全失败**；`hit_live.read()` 报
  `快通道不可用（key='item'）→ TimeoutError`，`actor_live.read()` 报
  `why=['self 无 motion（actor 地址可能已失效）']`，但同一时刻 `live_fast.Fast().build()` 是 `ok=True`。
- 定位手法：两者都失败时**先分清是哪条连接**，不要以为「内存读全废了」。
  `live_fast` 正常 = 数据源没问题，问题在 `addr_live._RD`。
- 恢复：调 `addr_live._fast_drop()` 强制重连（`_fast()` 命中 `_RD["r"]` 会直接返回缓存对象，
  非 None 就不走重连分支，所以坏的 Reader 会被一直复用）。
- ⚠ 不要写 `c.rd = NR.Reader()` 覆盖 `cd_live` 的连接 —— 会抢断串行 accept，
  之后 `klass_of` 返回 0x0、`_grep_hits` 命中 0。`CD()` 自带连接，直接用 `c.rd`。

### AE. 进对局检测：四条走过或差点再走的错路（2026-12-13 03:5x，pid=17475）

**AE1｜~~加载期预热得到的 scene 不能复用（b36 的结论）~~ → 可以复用，旧判断是「表还没建好就去看 scene」的误判。**
- 旧证据：t=4.48 s 扫到 prewarm scene=0x7a61b1046420，对局稳定后 locate 得到另一个 scene，
  `[cmp] prewarm scene in real? False` ⇒ 当时结论「过渡对象，不能复用」。
- 新证据（`.tmp/t_prewarm3.py`）：t=6.4 s 建的那套（self pm=0x7a61d9ed6000 / opp pm=0x7a619cd44000 /
  actor 0x7a61de34fa80 / 0x7a61de3bba80 / hp_tbl 两张）与对局稳定后重新 build 的**逐字段完全相同**。
- 修正口径：**判据不是「时间早」，而是「表 `+0xC8` 里已经有 pm」**。有 pm 就说明引擎已经把 player
  绑上 fighter table，此后 scene/actor/pm 就是最终对象，不会再换。表没 pm 时去看 scene 是在看空壳。
- 顺带：两次的 scene 0x7a61b1046420 → 0x7a61b1064b00 只差 0x6e0，同一段内相邻对象，不是「换了对象」。

**AE2｜不要在进局轮询里用 `locate()` 找 scene。**
- big pass 2.9 s、small pass 8.6 s；而等「表带 pm」在 t≈6.3~6.7 s 就已成立，且 pm→actor→scene
  链是零扫描（3 次指针跳转）。用 locate 做进局检测等于自己给自己加 3~11 s。
- `locate(big_only=True)` 只留给老 `wait_battle` 兜底，新路径（`wait_battle_fast`）不用它。

**AE3｜不要每拍查 pid。** `MD.cur_pid()` 走 `su pidof`，实测 **50.8 ms/次**；poll=0.15 的轮询每拍查一次
等于把预算全花在它身上。改成 1.5 s 缓存后，单拍验证从「必然超时」变成 116 ms。

**AE4｜不要逐个 `rd.read_i32([a])` 验证候选。** 6 个 fp1 候选逐个读 4 个槽 = **240 ms/拍**；
用 `cd_live._i32_batch`（三级降级批量）一次读 12 个地址 = **116 ms/拍**。候选越多差距越大。

**AE5｜`kname()` 单次 0.0 ms 是假象.** 它命中 klass 缓存后确实近零，但**首次**要走 `klass_of`
（枚举类，百毫秒级）。所以 `tables_from_cop` 里 kname 只对「已批量验证过 pm 的 ≤2 张表」调用，
不要对全部候选调用。




---

## AF 节｜obs76 / 忍者观测的踩坑（2026-12-13 04:15）

**AF1｜`obs76_why` 为 None 不等于「代码走到了但没异常」。**
现象：obs52 全好、obs76 整列 null、`obs76_why` 也是 None。原因是 obs76 那段里的
`_dd` 触发 `UnboundLocalError` 被 `except` 吞掉，而 except 分支只写 `v76 = None`、**没写 why**。
诊断列必须在 except 里赋值，否则「没走到」和「抛了但吞了」在日志里长得一模一样。

**AF2｜`obs_ninja._cd_total` 只认一种快照形状 = 14 维静默死。**
两种形状并存，必须都认：
- `live_fast.frame()` / `live_read.read()` → `snap['self']['cd']['skill1']['total']`
- 老 `cd_live.read()` → `snap['self']['skill1']['total']`
只认后者时，autoplay 传前者 ⇒ 7 槽全 0，且不报错。

**AF3｜练习场证不了 obs76 的正确性。**
练习场恒「侠隐佐助(90464) vs 宇智波斑[秽土转生](90106_p)」，忍者是常量，
24 维里 22 维 uniq=1。想验证 reach/grab/跨侧派生是否真的跟忍者走，**必须换忍者**
（用 `models/ninja_feat.json` 里两个 reach 明显不同的 resID 对比）。

**AF4｜`--use-obs76` 与 `--use-obs44/--use-obs50` 互斥**（build_bc_atk.py:398-403），
因为 obs76 以 obs52 为前半段、obs52 以 obs42 为前半段；obs44 不是 obs42 超集，无法拼接。

## AG 节｜位置读取的四条死路（2026-12-13 04:20，pid=17475）

**AG1｜`models/transform.json` 的地址会与当前 actor 的活 tf 脱钩，且 pid 只看「进程」不看「场景」。**
实测：transform.json 里 `self_t=0x7a61d9537da0 / opp_t=0x7a619d5ab6e0`（pid=17475，dd_sig9），
而同一进程里 fast_build 解出的活 tf 是 `0x7a61936cf6c0 / 0x7a6192350000` —— **同一个 pid 两套地址**。
`tf_dd.pos()` 对这 4 个地址一律返回 None：`slots()` 读到槽 0/1 = `(31331.0097,31331.0)` /
`(31329.868,31329.0)`，是别人的字段（判据 `abs>60 → None`，tf_dd.py:117-118）。
⇒ **判断 transform.json 能不能用，不能只看 pid，还要看它的 tf 是否等于当前 actor 的 tf。**

**AG2｜nrtread 的 `R` / `F` 文本命令在这台设备上整体失效（不是「某条连接坏了」）。**
实测三种写法全空应答：`read_i32`（R）、`read_f32`（F，报 `nrtread: F 0x7b5289c7f4cc,... -> `）、
`reset_reader()` 重建后的新连接（同样空）。**重连救不回来。**
唯一能用的是 `mem_dd_reader`（toybox dd）通道：同一批地址 `CD.rd.read_i32` 10.2 ms 正常返回。
`cd_live.py:86-96` 早在 2026-12-12 就切到 dd 了（`NRT_CHANNEL=rpc` 才是 nrtread），
**`pos_live.py` 一直漏改，写死 `nrtread.open_reader()`** —— 这是「位置读不到但没人发现」的根因。

**AG3｜`pos_live.read()` 的旧 float32 兜底地址（`SELF_ADDR/OPP_ADDR`）在当前局已死。**
失败形态是抛异常而不是返回 None：`SELF_ADDR` 未映射 → 设备侧回空 →
`RuntimeError: nrtread: _cmd_once 重试仍失败` → 直接把上游 `hp_sanity._approach()` 整段打死，
日志里就是 `[hp_sanity] ⚠ 没量到与木桩的距离`。
★ 修法不是「修好那条兜底」，而是**把兜底换源**：`pos_live.read()` 现在优先复用
`fast_build` 的 `tf+0x20`（活地址，20~25 ms/次），transform.json 与旧 float 都退到后面。

**AG4｜`mem_dd_reader` 单次 RPC 的固定开销约 10 ms，读 3 槽和读 6 槽同价。**
实测 `rd.block(a, 48)` = 8.7~10.6 ms、`rd.read_i32([6 个地址])` = 10.5~13.4 ms。
⇒ 想压到 ms 级不能靠「少读几个字」，只能靠**减少 RPC 次数**（一次块读把所有槽全拿回来），
或不要每帧都读位置（fast_build 复用时 20 ms，因为 pos+opp 两次块读）。

**AG5｜不要用 `nrt_state.find_max_copies()` 的默认值判「进程活着」。**
它的 `--exact` 只扫 `rw` 段且默认 game_only 过滤（nrthunt.c:113-115 `sz>=65536`），
小段里的表会被结构性漏掉 —— 这曾让「表找不到」被误诊成「进程死了」。
（详见 AE / AB 节，2026-12-13 03:10 那次 `--all-rw` 修复。）

---

## AH 节｜判定框链走 addr_live 会钉死主循环（2026-12-13 06:15）

**AH1｜`obs_hit.read()` 的默认 `A.ensure(allow_scan=True)` 在主循环里 = 145 s 卡死。**
`runtime/addr_live.py:1269 ensure()` 三级路径 `_valid(4ms) → from_tf → fast_relocate(16ms) → locate()`，
最后那档是**全量扫 1.3~2.2 GB ≈ 145 s**；采样线程里 `allow_scan=False` 才会改成抛 `NeedScan`。
实测两笔：`.tmp/_ax.py` 单次 `obs_hit.read()` **346 s**；`.cap/hteach-hb2.jsonl` 采集卡死 3 分钟。
**修法：判定框根本不需要 addr_live。** `obs_hit.st_from_fast(live_fast.Fast)` 直接从
`T['self'/'opp']` 合成 `{actor, tf, model, resID, pos}`，tf 上就有 pos(Q32.32×3)/dir/motionCom→timeline→clip+frame。
实测 **27 ms/拍、零扫描**。所有实时循环（human_teach / autoplay）一律：
`_OHIT.read(st=_OHIT.st_from_fast(env._fast), clips_cache=cc, allow_scan=False)`。

**AH2｜`nrt_env._live_snap()` 断链时退化到 `live_read.read()` = 单拍 186 s。**
`_LR.read()` 内部 `resolve(budget_s=90)` 会全量扫。实测 `.cap/hteach-hbtest.jsonl` 只有 **1 拍 / 186.6 s**。
**修法：实例开关 `nrt_env._no_slow_live = True`**（新增，默认 False），置 True 时 `_live_snap` 两轮 frame() 都失败就返 None，
交给心跳闸门重建 —— 绝不在采集循环里等 resolve。

**AH3｜`pos_ok` / 坐标读得到 ≠ 链路没断。** 退局后旧 float 地址仍能读出**旧值**
（`pos_live.read()` 第四档），实测断链 11.1 s 内 `posok` 恒 True、坐标恒 `(-5.0,-2.0,-2.0)`。
**唯一在 0.3 s 内翻的信号是 `live_fast` 的 clock frame**（`self.frame` → 0 或垃圾值），
所以断链判据必须用「frame 连续 N 拍不递增」，不能用「坐标读不到」。

**AH4｜`obs52/obs76` 整列缺失有两种成因，别混为一谈。**
(a) 链路断 = 日志刷 `[ohit] 判定框链需要全量重定位`，`obs52` 覆盖率 < 20%；
(b) 人没打 = `obs52` 十维全 `uniq=1`（站桩 426 拍实测），覆盖率 100%。
判据看**覆盖率**与 need-scan 计数，不看维度方差。
---

## AI 节｜一个坏 CD 地址能杀掉整帧观测（2026-12-13 07:15，pid=17475）

**AI1｜`DdReader.read_i32` 遇任一地址不可读就整批抛 —— 实时循环里等价于「全丢」。**
`runtime/mem_dd_reader.py` 的批量读是 all-or-nothing。`live_fast.Fast.frame()` 的第 2 轮批读里混着
CD 的**值地址** `arr+0x20+idx*4`，换对手/换回合后这些 `arr` 可能已被复用成浮点
（实测首个坏地址 `0x41200020` = 20.0f）。于是：

```
frame(with_cd=True)  -> ok=False why='r2:DdReader: 2/20 个地址取不到（首个 0x41200020）'
frame(with_cd=False) -> ok=True  fr=[0, 16384]        # 同一时刻
```
修法：`live_fast.Fast._read_soft()` 四级降级（整批 → 24 → 6 → 单条），失败槽填 None；
`frame()` 的 r1/r2 都改走它。**不要再写裸 `rd.read_i32(大批地址)`。**

**AI2｜心跳判据和观测读数必须走同一条路径，否则自愈会被瞒过去。**
`_hb_probe()` 用 `frame(with_cd=False)`（正常），`_live_snap()` 用默认 `with_cd=True`（恒失败）
⇒ 心跳看着一切正常、`env._live` 恒 None、obs42 连锁缺列 500 拍（`.cap/hteach-hb13.jsonl`）。
修法：`nrt_env._live_snap()` 在 `frame()` 失败时**再用 `with_cd=False` 读一次**。

**AI3｜`obs42` 缺列 ≠ `obs42` 算错，先看 NaN 索引分布。**
若 obs/obs34 的 NaN 恒落在 `[0,1,2,3,4,8..14,22,23]`，而 `5/6/7/15..21` 有值，
说明 observe() 走的是 noslow 早退分支（返回全 NaN 后又被 `_patch_pos_block` / 替身 CD 覆写），
即 **`env._live` 是 None**，不是 to40/to42 的 bug。直接查 `_live_snap` 的返回值。

## AJ 节｜换忍者后观测的三条坑（2026-12-13 12:40，pid=17475）

**AJ1｜`obs_ninja._RESID` 非空 ≠ resID 是对的。**
调用点原来写 `if not _ONJ._RESID: _ONJ.warm_cd()`。换忍者后 `_RESID` 里**仍有旧 actor 的键**
（dict 非空）⇒ 永远不再重读 ⇒ `_LAST` 冻在上一个人身上 ⇒ obs76 的 `s_reach_med/p90/grab`
与 `reach_diff/dash_any` 5 位整段错（hb21/hb22 实测这 5 位只有 1 个唯一值）。
修法：**无条件调 `warm_cd()`**（内部按 actor 地址缓存，命中零读、新 actor ~30 ms）。
判据：换人后 `obs76[59..61]` / `[74..75]` 应出现 ≥2 个唯一值。
（`runtime/human_teach.py:786` 与 `runtime/autoplay.py:4747` 两处都已改。）

**AJ2｜`_drop_caches()` 不清 `cd_live._CACHE` ⇒ 重建后 self 永远 frame=0。**
hb19 实测：重建 2.38 s 后 55 s 内 `self=0 opp=22418`，而同 pid 的另一进程读同一对象完全正常。
根因：CD 实例仍挂旧 self actor，`Fast.build()` 走 `resolve()` 直接返回缓存。
修法：`_drop_caches()` 里加 `cd_live._CACHE.clear()` + `live_read._LR.pop("c", None)`。

**AJ3｜换人重建的成功判据必须看双侧 frame，且要允许「反复 rebuild」。**
只看 self frame>0 ⇒ 换对手时「重建成功」但 opp 仍 0 ⇒ 下一拍立刻再判断链 ⇒ hb16 连刷 11 次。
而只「重建一次等 45 s」也不够：新对象由游戏在场景重载后创建（我方换人实测 >45 s 的那次是
hb18，放宽到 90 s 后 hb21~hb23 都是 1.4~6.5 s 就能等到）。
修法：等双侧、每 2 s 作废实例强制 rebuild、90 s 上限、每 5 s 打进度。



## AK 节｜实战链路「假活」：不校验就录了 830 拍垃圾（2026-12-13 14:24）

**AK1｜`ok24..ok82` 全 True ≠ 这一拍是真的。**
`_pvp_rec9.jsonl`（PVP_SECS=300，pid=17475）861 拍里，九档 ok 标志全程 True，
但只有 **31 拍（3.6%）** 通过物理校验：830 拍 `frame==0`（clk 读不到），
self 坐标去重后只有 **3 个值**（其中两个是 `31329.77` / `31330.72` 这种对象销毁后的残值），
hp 去重后只有 **4 个值**（`(3, 3416555)` 是两局不同 mxhp 混进同一行）。
⇒ 「能算出来」和「算的是真的」是两回事。**先做有效性闸门，再谈维度。**
`~~九档串跑 60/60 通过 = 可以采实战数据~~` → **60/60 只证明不崩，不证明有效**（STATE §42.9 已改口径）。

**AK2｜判据要用物理/结构不变量，不要用 hp。**
`hp==0` 在正常对局里也出现过（`hp=(0,3105960)` 是某一侧 hp=0 但仍在打）。
可靠的三个：`frame < 1`、`|pos[0]| > 30`、`self CD 槽数 < 5`。
已落地 `runtime/live_valid.py`（`check/describe/from_rec`），三处接线：
`human_teach` 每拍打 `live_ok/live_why`、`build_bc_atk` 的 `--keep-bad-live` 默认丢、
`pipeline.py` 无需改（默认行为对旧语料零变化：544 样本 → 544，丢假活 0）。

**AK3｜pm 一局一命，且开局有 ~11 s 建链空窗。**
`wait_battle_fast` 命中 pms 后（实测 52.1 s / 68.6 s）能立即 build；
但**用户一开打链路就塌**（t≈14.8 s 那次），今天两局都没抓到打斗段。
`RuntimeError: cd_live.from_pms 失败: pm-actor(self)=0`（`runtime/live_read.py:135`）
不是 bug —— 就是那一局已经结束。退局特征：`+P_ACTOR`/`+P_SKILLS` 读 0，但 `+P_RESTYPE` 仍有值。

~~**AK3 尾句「今天两局都没抓到打斗段」**~~ → **已被推翻（2026-12-13 15:51，STATE §45）**：v10 自愈录制（`.tmp/_pvp_rec10.jsonl`，PVP_SECS=600）**采到 627 拍、4 局、打斗段齐全、假活 0**；自愈 rebuild 在运行中真的生效 3 次（每次 `clk-frozen`×2 触发，1.38 / 1.83 / 2.78 s 重建成功）。⇒ 打斗段采不到是 v9 缺自愈，不是环境限制。

---

## AL 节｜「维度多 ≠ 有信息」：实测九档在真实对局上的自由度（2026-12-13 15:51）

**AL1｜obs76 实测 24 位里只有 2 位在动，obs82 只有 3 个唯一元组。**
627 拍真对局（`.tmp/_pvp_rec10.jsonl`，4 局，含打斗段）逐位 uniq：
obs76 = `[1,1,1,1,2,1,1,1,1,1,2,2,1,2,2,1,1,1,1,1,166,166,1,1]`（**只有 [20]/[21] gap_self_atk / gap_opp_atk 在动**）；
obs82 6 位全 uniq=2 且只有 3 个唯一元组；obs34 尾 10 位只有 8 个唯一元组。
⇒ **别再用「加维度」当提升手段**。STATE §30.6 的「24→82 全在噪声内」不是巧合，是新增维度在这份数据上**根本没被激活**。
要验一维是否值得加，先量它在真实对局上的 uniq；uniq≤2 的位不进网络。

**AL2｜CD 就绪位只有「这一局真按过的技能」会动。**
打斗段 self 槽 left uniq：skill1 103 / skill2 132 / scroll 73 / **attack 1 / skill3 1 / summon 1 / sub 1**；
opp：skill1 111 / ult 129 / skill2 67，其余各 1。
⇒ 一个只用一二技能+秘卷的玩家，会把 10 个 CD 位里的 6 位压成常量。
**采数据必须显式要求覆盖全部技能槽**，否则 obs34 永远只有 3~4 位活。

**AL3｜`btn_attack` 恒 1.0 是定义问题，不是 bug。**
attack 的 CD total = 0（STATE §42.6），就绪位必然恒真 ⇒ 这一维**结构上无法携带信息**。
同类：`v[22] opp_protect` 在 `runtime/nrt_env.py:770` 直接写 0.0（注明无内存来源）⇒ 恒死。

**AL4｜`no_hit_time` 在生产代码里是活的，在探针里是死的。**
`runtime/nrt_env.py:771` 是 `v[23]=_clip01(no_hit/10.0)`（`self.last_hit_t`，:672 初始化 / :935 重置）；
但临时探针 `.tmp/_pvp_rec10.py:41-76` 的 build24 是自写版，把 v[23] 写死 0.0。
⇒ **审活性时必须区分「生产口径」与「探针口径」**，否则会把活的维度误判为死。

**AL5｜回放标签时间精度以 ±133 ms 为准，不是 ±67 ms。**
92,354 个相邻锚点间隔：med=4 / mean=10.98 / p90=12 / **p99=260 / max=531 帧**。
STATE §41.1 的 ±67 ms 只取中位数，**低估了长尾**。任何用回放 vkey 做时间对齐的下游任务按 **±4 帧 = ±133 ms** 留余量。

**AL6｜回放/战报路线的最终定论（复核后不变）。**
339 文件全量重算：1,404 回合 / 2,163,154 帧 / 20.03 h / 173,933 按键。
- `.bin` 本地回放：**动作 ✅ / 状态 ❌**（REPLAY_SEMANTICS §2：Y、Z 非增比例 0.22~0.26 / 0.52~0.54 = 随机，无逐帧 hp/CD）。
- `.pvp` 精彩战报：**动作 ❌ / 状态 ❌**（AA2 空壳 Actor、AA4 容器不同 frame 全 0）。**唯一产物是录屏画面**。
⇒ 训练数据的**状态真值只能来自 PVP 直采**。回放能贡献的只有「我方 20 h 真按键标签」这一项。

---

## AM 节：判断「进没进回放」——两个错误判据 + 一个干净判据（2026-12-13 17:3x）

**AM1｜用「fp1 hp 表带 pm+actor」判回放开始：永远等不到。**
`DR.tables_from_cop` 在回放态恒返回空（回放不建真 `KHPlayerActor`，与 AA2 同因）。
主界面和回放**都是 tabs=0 / pm=0**，这条判据没有区分力，只会让你一直等到超时。

**AM2｜用「`PvpFramePlayer` 对象前 0x400 字节 md5 变了」判回放开始：会误触发。**
2026-12-13 17:2x 实测：t=69.4 s 报「内部状态变了」并进了采集阶段，
但整段采集里 `tabs` 恒 0、`pvp_sig` 恒 `df8588b6f256242f`（16 位 md5 完全没动）。
⇒ `PvpFramePlayer` 在**主界面也是常驻的**（实测 6 个实例），它内部的非帧字段会自己抖。
**「对象字节变了」≠「回放开始了」，别拿内存抖动当事件。**

**AM3｜干净的判据只有一条：`ReplayFramePlayer` 的实例数 > 0。**
主界面实测 **0 个**（全堆 2,717~3,082 段 / 3.6 GB，46 批，20.2 s 扫完一轮）；
`BattleReplayer` 同样 0。回放一开始这两个类必须被 new 出来，否则 metadata 里的
`ProcessOneFrame` / `PushServerSyncFrame` / `SendVkey` 全是死代码。**这条判据没有假阳性。**

**AM4｜`klass_of()` 不是 KHPlayerActor 专属，所有目标类都能解出 klass。**
实测（pid=17475）：

```
ReplayFramePlayer 0x7a6304232100  PvpFramePlayer 0x7a63024d0680  KHBattleScene 0x7a6300da0b60
KHPlayerManager   0x7a63028665e0  KHPlayerActor  0x7a63024c5150  BattleReplayer 0x7a6305f58f18
```

⇒ 回放态不需要重做地址发现，`arena()` + `KLASS_OFF` 那一套直接沿用。

**AM5｜`PvpFramePlayer` 对象里 `FrameVkeyData`/`UserVKeyState`/`ProcessVKeyArg` 是喂帧入口，但主界面是 0 帧。**
布局见 STATE §46.3：`+0x070 FrameVkeyData` / `+0x078 UserVKeyState` / `+0x080、+0x088 ProcessVKeyArg`；
另有 5 组 ×0xa0 的同 klass 块（`0x7a63045442b0`），组内 `+0x58/+0x60 -> List`1` 目前 **size=0**。
⇒ 回放开始后第一件该看的事：这几个 List 的 size 有没有从 0 涨起来。

## AN 回放态判据（2026-12-13 17:58）—— 四代守候器全部塌方，改用无差别连续采样

**AN1 · `_grep_hits(klass)` 命中 ≠ 该类的实例。**
实测：ReplayFramePlayer klass=`0x7a6304232100`，grep 命中给 4 个地址，逐个 q8(a) 全是
PvpFramePlayer klass=`0x7a63024d0680`。那 4 个是 PvpFramePlayer 对象，体内某字段存了
ReplayFramePlayer 的 klass 指针。**任何「grep 到就算存在」的判据都是假的。**

**AN2 · 对象头自证（q8(a)==klass）也不够：必须整段剔 arena + metadata。**
实测：KHBattleScene 真实例 547 / grep 命中 579。arena 段（`0x400034388d78` 起）是一张排满
KH* klass 指针的连续表，**每一格都过对象头校验**。必须剔掉：
arena（无路径 rw 段，150~260 MB）、metadata（`/dev/zero` rw 段，30~60 MB）、以及 `0x4000...` 低区，
只认主堆 `a >= 0x7a6000000000`。

**AN3 · 全堆深扫不能每轮做。**
2263 干净段 / 3.4 GB，4 个类一轮 = **60 s**。回放播完都轮不到第二轮。
要么滚动分片，要么降类数，要么别扫（优先）。

**AN4 · 画面运动量不是回放判据。**
主城待机动画让相邻截图 md5 恒不同：v7 在静止主界面测出 `motion=1.00` 连续 3 轮，直接误触发深扫。
另外 `exec-out screencap -p` 在 Windows 下字节被 CRLF 污染，连 md5 都不可信；
要截图必须 `shell screencap -p /sdcard/x.png` + `pull`。

**AN5 · `ReplayFramePlayer` / `BattleReplayer` 在真实回放期间的真实例是 0。**
18 类逐个 klass_of，回放中 `ReplayFramePlayer 实例=0`、`BattleReplayer 实例=0`；
活的是 `PvpFramePlayer=6` / `UniversalPvpFramePlayer=71` / `LocalFramePlayer=276` /
`PASLocalFramePlayer=14` / `ActorRewindController=6` / `PvPScoreRecordHandler=282`。
**⇒ 回放不是用 ReplayFramePlayer 播的，那个类名在 metadata 里存在但运行时不实例化。**
（截至 17:58 仍未定位真正的回放帧源；下次要么盯 `PASLocalFramePlayer` / `ActorRewindController`，
要么直接放弃内存判据，走 AN6。）

**AN6 · 定案：不判「在不在回放」，改成连续廉价采样 + 事后按 mv/hp 切段。**
`frame` 前进不代表状态活：主城实测 `frame` 以 29.4/s 稳定走（35670→38721），
但 `hp=(702981,0)`、`pos` 两侧都恒定不变 —— 读到的是**上一局残留的 PlayerModel + 全局帧钟**，
且那两个 pos 值与 AK1 的假值 `(-7.75,-2,-2)` 同源。
判活只看 **`mv_s/mv_o`（pos 变化拍数）与 `ch_s/ch_o`（hp 变化拍数）**，
不要看 `live_valid.check` 的 True（它只查 clk/pos/CD 不变量，对死人 pos 无判别力）。

**AN7 · pm 会换人，锁死就废。**
v8 只在第一次拿到 `pms` 就锁住，整个 42 拍都读同一个 PlayerModel。
v8.1 改成 `k=tuple(sorted(pm))` 变化或超 15 s 就重取。回放/新局开始时 pm 必换。

---

## AO 节｜「回放能读出观测」≠「能当训练数据」：三层收缩的定量证否（2026-12-13 18:45）

## AP 节｜采集器慢拍归因（2026-12-13 20:45）—— 别再怀疑后台扫描线程

### AP1 后台 fp1 扫描线程**不是**慢拍主因（A/B 实测）
`duel_ready.start_scanner()` 的 `_scan_loop` 每轮扫 2107 段 / 3185.5 MB，耗时 1.66~3.2 s。
看着很像元凶，实测不是：`naruto-ai/.tmp/_ab_scanner.py` 各 200 次 16 地址批量读：

| 条件 | p50 | p90 | p99 | mean |
|---|---|---|---|---|
| scanner ON | 17.1 ms | 20.8 | 30.9 | 18.4 ms |
| scanner OFF | 16.0 ms | 20.2 | 26.9 | 16.8 ms |

**只差 1.1 ms。且日志里的 slow 拍号间隔无周期性，与扫描轮次不同步。**
⇒ 想从"关掉扫描线程"入手省帧时间的，别做，收益为零还会让 pm 恢复变慢。

### AP2 也别只盯 `tables_from_cop` 主城态耗时
主城态实测 `tables_from_cop` **p50 32.5 / p90 38.1 / max 214.3 ms**（`cop=6 tabs=0`），
但录制里慢拍额外延迟是 **~130 ms**，对不上。原因：主城 `pairs` 为空 → `if not pairs: return []`
**提前返回**，后面最贵的 scene 循环根本没进。**拿主城数字推断对局内成本 = 错。**

### AP3 真凶：`tables_from_cop` 的 scene 链（`kname` 串行往返）
`duel_ready.py` 末段：
```
for r in out:
    if c.kname(a) != "KHPlayerActor": continue   # 3 次串行 adb 往返
    r["scene"] = c.q8(a + CL.A_SCENE)            # 再 1 次
```
`cd_live.kname` = `q8(obj)` + `q8(k+0x10)` + `rd.block(n,32)`。
对局内 2 张表全命中 ⇒ **~8 次往返 ≈ 120 ms**，每 `TAB_TTL=0.5` 秒插一次 ⇒
每 5.5 拍一个 0.23 s 慢拍（实测间隔直方图 `Counter({6:180, 5:70})`）。

**修法**：加 `want_scene` 形参，只要 pm 的调用方（`live_collect.probe`）传 False，
整段 scene 循环跳过，probe 降到 3 次批量读。**`wait_battle_fast` 等要 scene 的地方默认不变。**

### AP4 判断「有没有慢拍」的口径
看 `scripts\live_stat.py` 的 `dt中位` **不够** —— 慢拍只占 19.7%，中位仍是 0.10。
必须看 **dt 分位 p90**（慢拍时为 0.235）或 **slow 拍间隔直方图**（周期≈6 就是 AP3 复发）。


**AO1｜回放段的决策点数量是两位数，不是四位数。**
`.tmp/_replay_v81.jsonl`（350 拍，唯一含真回放观测的文件）按 >5 s 空档切段后，
有动作的有效段只有 4 段、合计 77 拍有 hp/pos；按 `A` 跳变到可映射 aid 统计决策点 =
**seg4:11 / seg5:12 / seg6:2 / seg8:2 = 共 27 个**（`.tmp/_dq10.py`）。
对比现役正式语料 28,530 样本（`reports/VERDICT_health36.md`），量级差 1,000 倍。
⇒ 不是"少一点"，是"少三个数量级"。

**AO2｜采样间隔是标签窗口的 12 倍，配对根本不成立。**
回放段 `dt` 中位 1.610~1.735 s；标签时间精度上限 `DEAD_ENDS.md:1344`（AL5）= ±133 ms。
⇒ 观测拍与真实按键时刻错位可达 ±800 ms。任何 BC 训练都要求 obs 落在动作前置窗口内，
这个错位让「同一拍既可能是按下前 0.8 s，也可能是按下后 0.8 s」，标签与观测不是同一个决策点。

**AO3｜2.75 Hz 的真因是脚本每拍重跑 build，不是内存读慢（★这条推翻了隐含假设）。**
设备侧 nrtread 原语实测（pid=17475，`runtime/mem_dd_reader.DdReader`）：
`read_u32×1 = 20.1 ms (50 Hz)` / `read_u32×37 = 12.6 ms (79 Hz)` / `block 64B = 12.7 ms` / `block 256B = 11.8 ms (85 Hz)`；
`runtime/live_fast.py:14` 自述 `frame()=49.4 ms` ⇒ 20 Hz 理论、15 Hz 稳。
但 `.tmp/_pvp_rec10.py:198` 与 `.tmp/_replay_v81.py:145` 都是「每拍 build() + sleep(0.2~0.3)」，
而 `live_fast.py:28` 明写 build **必须一局只做一次**（2~3 s 链重建）。
⇒ **采样率是可以修的，别再归因到"内存读不了那么快"。**

**AO4｜aid 语义不唯一，普攻标签结构性缺失。**
`models/action_ids.json`（pid=3988 那份）：`"4/2" = [attack, skill1, skill2, substitute, summon, c1a, c2a, c3a]`（8 义）、
`"38/2" = [skill1, extra, c1c2]`、`"39/2" = [skill3, c3c2]`。
唯一能唯一定位动作的内存量是「CD 由 0 变正」，实测 627 拍里只有 **10 次**（skill2=5 / skill1=4 / scroll=1）；
而 `attack` 的 CD total=0（`DEAD_ENDS.md:1335` AL3），**普攻没有"就绪"这个量**，
可它在正式语料里占 7,461/28,530=26%（`VERDICT_health36.md` 的 action 9）。
⇒ 即使采样率修好，普攻仍只能靠 aid 猜；这是结构缺口，加维度无解。

**AO5｜回放的独特价值在 20 h 真按键，不在状态。**
`data/rec_actions.jsonl` 173,860 条 / 332 场 / 20.03 h 是唯一"大量、真实、带时间戳"的标签源，
但它没有状态（REPLAY_SEMANTICS §2：Y/Z 非增比例 0.22~0.26/0.52~0.54 = 随机）。
唯一不需要状态的下游任务是「对手下一键预测器」（STATE §45.5 已实测 Markov K=3 封顶 0.300 / 多数类 0.219）。

## AQ 节｜长按/派生动作的可观测性（2026-12-13 21:00）—— 内存给不出 22..26

**AQ1｜「按住 J 不放」在 aid 上是连续段，不是孤立单拍。**
aid 稳定停在 4，第三局最长一段 **95 拍 / 9.78 s**（frame 853->1147，30.1 fps 连续前进）。
判据：`len(aid==4 段) >= 8` = 按住，`<= 3` = 点一下。
两局段长直方图见 STATE §54.1。**不要再用「长按=aid 只出现一次」这个直觉。**

**AQ2｜长按派生 22..26 不可能从内存反推。**
`nrt_actions.HOLD_SPEC` 的 25 c1La（一技能短 -> 普攻长 900 ms）在内存里只有 `38 -> 4`，
与「一技能后普通普攻」同形。用 `(prev==38, 后续 aid==4 段时长>=0.9s)` 反推：两局 4 个候选，
3 个 <0.9 s、1 个 0.21 s，**命中率 0/4**。要这 5 个动作只能用宿主侧键盘 hold 时长
（`human_rec.KeyTracker` + `keys_to_actions` 的 hold_dur 字段，`human_rec.py:348-356`）。

**AQ3｜`aid==39` 不是「放出奥义」。**
真奥义扣 4 点（`nrt_actions.ULT_COST=4`）。实测两局 orb 下降只有 `{-1: N}`（N=3/2），
**从未出现 -4**，且 5 次 -1 全在替身（aid 6->46）那一拍。
⇒ 两局各 9 次 aid==39 全是"按了没成招"。**AMAP 把 39 映射成「奥义」是错的**，别据此统计奥义使用率。
【需核实】39 的真实语义。

**AQ4｜只按 aid 跳变记决策点会丢 95% 的样本，但也不能改成逐拍。**
跳变标注：58 / 48 个决策点。逐拍标注：783/1451=54.0%、869/1393=62.4% 拍有动作。
逐拍会把一段 95 拍的长按切成 95 个重复样本（普攻占比虚高到 38%）⇒ 严重过采样。
正确口径：**跳变定决策点，长按段合并为一个 hold 动作并带时长**。

**AQ5｜模拟器不在前台，KeyTracker 采不到任何键。**
`human_rec.py:309-310` `inside = MW.is_foreground(hwnd)`，不在前台就 `cur=set()`。
实测此刻 `foreground=False`。接键盘源前必须先解决「采集时保持前台」。
`scan_keys` 单次 0.118 ms（`.tmp/_lc77.py`），250 Hz 只吃 4 ms/s，性能不是问题。

---

## AR 节 · 对手 CD 悬浮面板（HUD）——试过就废的路

**AR1（2026-12-13 21:40）给 tk 窗手工加 `WS_EX_LAYERED` 会让整窗从桌面消失。**
现象极误导：`IsWindowVisible()=1`、`GetWindowRect()` 正确、`PrintWindow(hwnd)` 能截到 3040 个唯一色的真实内容，
但 `BitBlt(GetDC(0))` 全屏截图和肉眼都看不到它。
根因：tk 的 `-transparentcolor` 内部已经建成分层窗并设好 color key，再 OR 一个 `WS_EX_LAYERED` 等于告诉 Windows
「我自己负责合成」，于是 DWM 不画。
补救全无效（别再试）：`SetLayeredWindowAttributes(hw, color, 0, LWA_COLORKEY)` / `(..,255,LWA_COLORKEY|LWA_ALPHA)` / `(hw,0,235,LWA_ALPHA)`。
**正确做法**：`(cur | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW) & ~WS_EX_LAYERED`，透明交给 tk 的 `-transparentcolor`。改完 exstyle=0xa8，立刻可见。

**AR2（2026-12-13 21:44）不声明 DPI 感知时，所有窗口坐标都是假的。**
同一台机器：不声明 → `GetSystemMetrics` 1707x1067、`MW.content_rect` (16,37,1653,929)；
声明 `SetProcessDpiAwarenessContext(-4)`（PerMonitorV2）→ 2560x1600、content=(24,56,2480,1395)。
拿假坐标算出的一切位置/缩放都错（旧 `_fit_scale` 为补偿它还乘了 2.4，面板大得盖住半个屏）。
**规矩**：任何要算屏幕坐标的脚本，`tk.Tk()` 或第一次 `GetSystemMetrics` 之前先声明 DPI 感知。

**AR3（2026-12-13 21:47）本机没有 wmic。**
`where.exe wmic` → `INFO: Could not find files for the given pattern(s)`；cmd 里 `wmic process where ...` 直接 `1\ was unexpected at this time`，
`errorlevel` 一路 1。cmd 里想按命令行分辨进程做不到（`tasklist` 只给映像名）。
**改用**：`powershell -NoProfile -Command "Get-CimInstance Win32_Process -Filter ... | Where CommandLine -like '*live_collect*'"`。

**AR4（2026-12-13 21:52）判某个 CD 槽是不是死槽，必须跨局统计。**
只看 `live-20261213-211558.jsonl` 一局 → scroll/summon/ult 全是 uniq=1 的常量，看着像死槽；
4 局 4430 拍合起来 → scroll 读秒 959 步 / 真释放 7 次、summon 353/3、ult 74/1，全是真数据。
只报单局结论会误删可用槽。判据：`left 下降>1 = 读秒`、`上升>1 = 真释放`，两个都数。

**AR5（2026-12-13 22:08）悬浮面板的高度绝不能随数据失活而重算。**
旧版 tick() 每拍按「当前 stale 或 total<=0」重新决定显示哪几行，采集器一停（或回合间隙数据断 1.5 s）
所有行同时消失 ⇒ 面板塌成只剩标题栏，肉眼看起来就是「只显示了一半」。
**规矩**：可见槽集合只增不减（出现过一次就常驻，失活时数字显示灰色「—」），高度只由槽数决定。
同理：编辑模式提示文字必须拆成两行居中的独立 item，单行 create_text 超宽会被静默裁掉右半。

**AR6（2026-12-13 22:09）自测脚本 terminate 杀不干净 panel_boot 拉起的子进程。**
panel_boot 用 subprocess.call(cd_hud.py) 前台等待，自测 p.terminate() 只杀 panel_boot，
cd_hud 会继续挂在桌面（连带多份面板重叠）。收尾一律按命令行正则 cd_hud|live_collect|panel_boot 全清，
再确认只剩一个真正的 live_collect。

## AS 节｜「按忍者分类训练」——先别拆数据集，拆了会饿死（2026-12-13 23:15）

用户 m10669 提的「每个忍者玩法不同、技能组不同」，方向对，但**落地方式不是按忍者切数据集**。
本节记录当轮实验的证否与正确替代路。

### AS1 别用单拍算忍者指纹（CD 总时长组合）

**现象**：`live-20261213-220957.jsonl` 拿每一拍单独算 `fp:xxxxxxxx`，一个文件里冒出 **7 种指纹**
（`fp:17ab8f68` 1205 拍 / `fp:de886c39` 698 / `fp:c082b1a6` 427 / …）。
追下去原因：**假活拍与链重建拍的 `cds` 缺槽**（`live_collect.tick` 在某些拍上 `cd` 只有
2~3 个槽，其余槽没读到）。

**正确做法**：整局所有拍逐槽取**众数**，且要求该 total 覆盖 `>= max(3, 30%)` 的拍才采信。
修后 11 局稳定落 5 组（见 STATE §56.2 表）。

**为什么必须修**：不修的话「同一个忍者」会被拆成 7 个身份，
按忍者分训的第一天就会把 612 样本的组拆成 6 份几十样本的碎片 —— 训练直接废掉。

### AS2 1400 样本规模上按忍者拆数据集 = 自杀

**实测**（`scripts/ninja_eval.py`，8 seed / 60 epoch，按文件留出）：

| 忍者可判组 | 组内分训 | 混训 | Δ |
|---|---|---|---|
| `fp:17ab8f68`（612 样本 / 6 文件 / 验证 145） | 0.1466 | **0.1652** | -0.0186（分训更差） |
| `fp:f15db4a4`（403 样本 / 2 文件 / 验证 232） | 0.0724 | **0.1578** | -0.0855（分训差一半以上） |

`f15db4a4` 组内只剩 **171** 个训练样本 ⇒ 掉到 0.0724，**低于该组多数类基线**，是纯数据饥饿。

**判决**：在样本数上到 3000+ / 每组之前，**不许按忍者拆训练集**。

### AS3 「技能组不同」是真的，但该进观测，不该进数据划分

同一个 `aid=38`：忍者 A 是螺旋丸、忍者 B 是千鸟。而 obs24 的 `v[8..14]` 只有
「CD 是否就绪」布尔位，**没有「这个位是什么技能」**。所以模型即使分忍者训，也看不见技能语义。

**替代路**：把忍者身份喂进**观测**（`models/ninja_feat.json` 已有 329 条
`reach_med/reach_p90/reach_max/dash_n/grab_n/n_clip/n_atk`），
按 `skills/naruto-ai-obs-contract-repair` 的判据（留出切分下 kNN 标签一致率 / logloss 增量）
先证明「加这一维值不值」，再动 obs 契约。

### AS4 跨忍者迁移不掉点 ⇒ 当前 16 个动作类的边界是共享的

`17ab8f68 → f15db4a4` **0.1557**、反向 **0.1332**，都还在混训水平（0.158~0.165）附近。
说明「走位 / 贴脸 / 按普攻」这类决策与忍者身份几乎无关。
⇒ 现阶段的瓶颈是**标签分布与观测信息量**，不是「没按忍者分开」。

### AS5 老语料没有 resID，别回头补

2026-12-13 之前 11 局的行字段里**没有 resID**，`_meta` 里也没有。
只能靠 CD 指纹兜底（AS1）。**不要试图从 `.pvp` / 回放反查那几局的忍者**：
回放容器里 Actor 是空壳（AL1/AL2），查不到等于白烧时间。

---

## AT 节｜「日常采集.cmd 让游戏闪退」——读量归因到 MB（2026-12-14 12:25）

用户 m11148 原话：「我发现日常采集.cmd会让游戏闪退，我已经连着闪退几次了」。
本节把这条从「怀疑扫描」升级成**可计算的物理结论**，并记下三条被实测推翻的旧结论。

### AT1 三段隔离实验：有罪的是 nrthunt 的全盘扫描

`.tmp/_iso.py`（603 s，EXIT 0），三段各 180 s：

| 段 | 内容 | 游戏崩溃次数 |
|---|---|---|
| A | 纯待机（不启任何工具） | **0** |
| B | 只起 nrtact + nrtread（不扫描） | **0** |
| C | 每 20 s 跑一次 `NS.find_max_copies(HT.FP1_VAL)` | **3 分钟内连换 4 个 pid**（2180→3654→4400→5169）|

events 日志逐条对上：`10:52:05 / 10:53:07(am_crash) / 10:54:05 / 10:54:58` 全是
`am_proc_died [0,PID,com.tencent.KiHan]`。⇒ 不是 daemon 重启、不是 probe、不是读对局内存。

### AT2 为什么必然崩：单轮读量 > 必崩线 1.5~2.2 倍

- `nrthunt` 的 `do_sample`（`device/nrthunt.c:150-…`）第一遍 :161-192 按 4 KB 页
  **顺序读全部 rw 段**，循环内**零 throttle、零 usleep**；
  `throttle_tick()`（:131-140）只在 :618(do_drop) / :1039(do_pair) 被调，**do_sample 里 0 次**。
- `--throttle-ms`(:1270) / `--chunk-mb`(:1271) / `--gap-ms`(:1272) 三个参数存在，
  但 `runtime/nrt_state.py` 一个都不传；**即使传也没用，因为 C 里根本没调 throttle_tick**。
- 当前进程实测 rw 段（pid=25536，maps 445,730 B）：**725 段 / 962.6 MB**；
  `--all-rw` 时实测到过 865 段 / **1415 MB**。而 DEAD_ENDS P4（:815）实测线是
  **累计读 ≥629 MB 必崩**、单轮 ≤160 MB 未崩、单块 ≤256 KB 安全。
- ⇒ **一轮就读掉 1.5~2.2 条命**，这是算术问题，不是概率问题。

### AT3 3 个超大段占 62.7% 读量（分级扫描的物理依据）

pid=25536 maps 直方图（`.tmp/_segstat.py`）：anon 417 段 / 830.1 MB + 文件背书 308 段 / 132.5 MB。

| bucket | count | MB | cum MB |
|---|---|---|---|
| <32K | 139 | 1.28 | 1.28 |
| 32K-64K | 86 | 2.96 | 4.25 |
| 64K-128K | 22 | 1.69 | 5.93 |
| 128K-512K | 75 | 16.11 | 22.04 |
| 512K-1M | 45 | 39.09 | 61.13 |
| 1-4M | 31 | 51.84 | 112.97 |
| 4-16M | 15 | 93.51 | 206.48 |
| 16-64M | 1 | 20.04 | 226.52 |
| **≥64M** | **3** | **603.59** | 830.11 |

anon top3：**384.00 MB @0x12c00000**（Unity 主堆）、144.57 MB @0x40006014b000、75.01 MB @0x7de5fdaac000。
文件背书 top：`/memfd:jit-cache` 64.00 MB、`/dev/fastpipe` 32.00 MB、`base.vdex` 17.15 MB、`[stack]` 8.00 MB。
⇒ **排掉这 3 段，剩下 726 段只有 359 MB；<512K 的 322 段只有 22 MB、<1M 的 367 段只有 61 MB。**
⇒ 可以做成「小段优先 + 分级升级」，把单轮读量压进 P4 安全窗（≤160 MB）。

> ★ **反例警告**：`runtime/cd_live.py:520-530` 记着段过滤 `sz<1MB or sz>64MB` 曾把
> **真 actor 所在的 178.8 MB 段**排除掉，导致 208 个候选全是假阳性。
> 且 `:683-687` 实测「真 actor 永远落在 ≥4MB 的大堆段，1893 个碎片段只烧 70% 时间」。
> ⇒ **小段优先只适用于「fps1/maxHP 常量」这类候选扫描，不适用于 actor/scene 定位。**

### AT4 dd|grep 不是替代通道（推翻「dd 安全」的旧读法）

`.tmp/_ddloop.py 260 12`（每 12 s 扫一遍全部 rw 段，NP=8）实测：

- `t=0 pid=26364 segs=1768 2252MB hits=13 aligned=9 dt=4.11s`
- `t=12 segs=2001 2435MB hits=9 aligned=6 dt=5.57s`；`t=24 hits=5 aligned=3 dt=4.08s`
- **`t=36 PID 26364 -> 13098`**（11:52:34.276 `am_proc_died`）
- `t=48 hits=12 dt=4.40s`；`t=60 dt=5.92s` → **11:53:39.097 `am_crash` + `am_proc_died`**

⇒ `runtime/mem_dd.py` docstring :1-14 的「dd 从单段顺序读 384 MB×6 完全安全」**只在
「单段顺序、总量可控」这种量级成立**；全量 2.4 GB / 4~6 s 连扫照样崩。
差别不在系统调用，在**访问多少个不同地址区域 + 多快**。

### AT5 纯待机对照（排除「游戏自己反复崩」）

`.tmp/_ctrl.py 360`（完全不启工具）11:53:57 起跑：pid=31516 从 et=00:31 活到 t=277 s，
之后换成 pid=10317 —— 那是我自己在 11:59 起采集器导致的重载，**不是崩溃**。
同一时段 `.tmp/_mon.py 150`（与采集器同跑）→ `MON_DONE deaths=1 new_tombstone=0`。
⇒ 稳定 pid 下待机/采集都不会崩；**连崩是扫描触发的**。

### AT6 目前唯一的降伤害手段（C 改不了）

- 本机 **无 NDK / clang.exe / gcc.exe / mingw**（`Get-Command` 全空）；
- 云构建机 **<BUILD_HOST> 不可达**（`ssh -F <SSH_CONFIG_PATH> -o BatchMode=yes -o ConnectTimeout=8`
  → `Connection timed out during banner exchange`，EXIT=255，两次确认）；
- `device/build.sh` 明写要在云端跑（`NDK=/opt/android-ndk-dl/android-ndk-r27c`）。
⇒ **只能纯 Python 降伤害**，已落地三条（见 STATE §57.6）：
`nice -n 19 ionice -c 3 taskset 80` 前缀 / 扫描占空比 100%→13% / 待机暂停 + `set_pid` 免 pkill。

### AT7 「uptime 60-70 s 必崩」是过度归纳（推翻）

tombstone 普查（`.tmp/_tb9.py`，28+ 文件）：2026-12-11 起就有 `libhoudini.so` /
`libc.so+libtcb.so` / `libart.so` 三条签名，**uptime 从 1 s 到 10078 s 都有**。
⇒ 不存在「启动后固定 60-70 s 必崩」这个规律；崩溃只与「当时在读什么」相关。

### AT8 环境事实（省下次 30 分钟）

- `adb shell id` = `uid=2000(shell)`；`MD.is_root()=False`；`MD.su_available()=True`（`exec-out su 0 id` = `uid=0(root)`）。
- **设备无 `monkey` 命令**；拉回前台用 `am start -n com.tencent.KiHan/com.tencent.KiHan.MainActivity`。
- 本机 **无 `wmic`**；`dumpsys activity activities | grep mResumedActivity` 返回空，改用 `topResumedActivity`。
- 设备支持 `nice` / `ionice` / `taskset`；**`taskset` 不支持 `-c`，只吃十六进制掩码**（`80`→cpu7，`ff`→0-7），`nproc=8`。
- `dumpsys window | grep` 会报 `Failed to write while dumping service window: Broken pipe`（无害）。
- **PowerShell 里统计分段不要用 hash 表 + `Where-Object`**（`$_` 会解析成整个对象，报
  `Cannot compare "@{size=...}" to "67108864"` 并刷屏到 spill）；用 py 脚本。
## AU. dd 通道读量上限实测：dd 一样会被 TP 杀（2026-12-14 13:1x）

**结论：`toybox dd|grep` 不是免死金牌。读到 2715 MB 全量 rw 后游戏 249 s 即崩，
崩溃签名与 process_vm_readv 完全一致。**

### AU1 决定性证据（tombstone_12，13:18:52）

- `Process uptime: 249s`、`pid: 17835, tid: 17856, name: Thread-179`。
- `signal 11 (SIGSEGV), code 1 (SEGV_MAPERR), fault addr 0x00004000206a5b80`
  —— **与 12:29/12:30 的 tombstone_22/23 逐字节相同**。
- 5 帧：`#00-#02 libhoudini.so` / `#03 /data/misc/temp/lib64/x86_64/libzyte.so` / `#04 libhoudini.so`。
- 同一 tombstone 里还有 `libtersafe.so`（TP 另一组件）的 arm backtrace：
  `#00 <anonymous:0x7de6b1062000>` / `#01-#02 libtersafe.so`。
- ⇒ **TP 判的是「访问了多少内存」，不是「用什么 syscall」**。dd 是 mmap+read，一样被
  算进访问量；`process_vm_readv` 只是更容易触发，不是唯一触发条件。

### AU2 读量账（pid=17835，对局内）

| 实验 | 段数 / 总量 | 结果 |
|---|---|---|
| `find_small` 小段合并 | ~700 段 → 数十块 / ~128 MB | 未崩（13:11 起多次） |
| `find_all` 全量 rw | **2002 段 / 2715.5 MB** | **249 s 后崩**（tombstone_12） |

注意：对局内 rw 总量 2715 MB，比桌面态 960 MB 大得多（战斗场景资源全载）。
**桌面态扫满 960 MB 不崩，不代表对局内扫 2715 MB 也不崩 —— 这是两次不同实验，别混。**
（13:07 那次 960 MB 全扫 pid 244 s 内不变，是真的；13:18 那次 2715 MB 崩，也是真的。）

### AU3 因此确立的硬纪律

1. **任何通道，单轮读量上限 160 MB**（沿用 AT2 实测线，dd 通道同样适用）。
2. 扫描**只碰小段**：fighter table 是 ~48 KB 的 anon 段，`find_small`（<=4 MB 段，
   合并后 ~128 MB）就够，**不要为「保险」去扫 144 MB / 384 MB 的大段**。
3. 桌面态/登录页**不扫**（`duel_ready.game_foreground()` 闸门，间隔 x6）。

### AU4 fp_scan.py 本轮修掉的两个真 bug

- **`find_all` 从不写 pattern 文件**：直接调 `grep_chunks`（语义是「用现成的 PAT」），
  于是扫的是上一次 `put_bytes` 残留的 pattern —— 实测同一进程连跑两次得 24 / 0
  两个完全不同结果。修法：`find_all` / `find_small` 开头自己 `put_bytes()`。
- **缺 `merge_near`**：701 个 <4 MB 段逐个 spawn `dd|grep` 要 2.60 s，进程启动开销
  完全盖住读盘（127.8 MB 本应 <0.3 s）。合并相邻段（gap 2 MB、单块上限 8 MB）后
  fork 次数降一个量级。

### AU5 grep 跨页重叠（必做，否则漏命中）

`toybox dd bs=4096 count=N` 是整页读，4 字节 pattern 若横跨 4096 边界会被两个 grep
各切一半、双方都不命中。`grep_chunks` 用 `count=$((cnt+1))` 多读 1 页，
`sed "s|^|$sk:$cnt:|"` 带出 cnt，PC 侧只保留 `off < cnt*4096` 的命中。
正对照：surfaceflinger / 游戏包名串在 `grep_segs` 与 `grep_chunks` 上命中数完全相同
（376 vs 376，13:11 实测）。

### AU6 其它实测口径（省下次）

- 设备侧 `sh -c` 单条命令行 > ~8 KB **静默失败**（文件根本不存在）⇒ `push_b64` 的
  `CHUNK=3000` 是必须的，不是保守。
- `su_sh` 必须是 `[adb,'-s',SERIAL,'exec-out','su','0','sh','-c',cmd]`；
  `mem_dd.sh_text_su` 没有 shell（按空格切词），写不了重定向。
- `sed` 里的变量必须用**双引号**包：`sed 's|^|$sk:|'` 会输出字面 `$sk:`。
- maps 解析 `if len(p) < 5: continue`（不是 <6）；匿名段只有 5 列，写成 <6 会把
  731 段/961 MB 的 rw 缩成 311 段/132 MB。


## AV 节｜闪退的**真正判据**是「/proc/PID/mem 的 open 次数与速率」，不是读量（2026-12-14 15:0x）

**一句话：读 1673 MB 可以活，读 1.2 MB 可以死。生死看的是 open 了多少次、多快。**

### AV1 八个受控实验（同一台模拟器，pid 逐个记录）

| 实验 | 做法 | open 次数 | 读量 | 结果 |
|---|---|---|---|---|
| A | `np=8` 并行读 300 个 anon 小段 | ~300 | 16 MB | **第 1 轮 2.82 s 就死** |
| B | `np=1` 串行读同一批 300 段 | 300 | 17 MB | **第 7 轮死**（cum 119 MB） |
| C | 只轮询 `pidof`，不读内存，6 min | 0 | 0 | 全程存活 |
| D | 读 **system_server** 的 1457 MB | 12 | 1457 MB | KiHan 全程存活 |
| E | 反复读同一大段 10 轮共 640 MB | 10 | 640 MB | 全程存活 |
| F | 每 open 只读 1 页，300 opens / 1.25 s | 300 | 1.2 MB | **5~25 s 内死** |
| G | 限速 `RATE=5` 300 opens / 60 s、`RATE=10` 400 opens / 44 s | 300 / 400 | ~1 MB | **两次都 SURVIVED**，hold 90 s 再验仍活 |
| H | `NP=2 GAP=0.06` 300 opens / 10.2 s | 300 | — | 存活（29.4 opens/s 也能过） |

**A/B/F vs E 的对照是决定性的**：316 次 open 读 1.2 MB 死，31 次 open 读 1673 MB 活。
⇒ TP 在数「短窗口内 open `/proc/self/mem` 的次数」。读量只是相关量，不是判据。

### AV2 两条崩溃签名（`/data/tombstones/tombstone_1x`）

- **libzyte 签名**（最稳定）：`fault addr 0x00004000206a5b80`、5 帧
  `libhoudini.so ×3 + /data/misc/temp/lib64/x86_64/libzyte.so + libhoudini.so`，
  同一 tombstone 里还有 `libtersafe.so` 的 arm backtrace。**process_vm_readv 与 toybox dd 都能复现**。
- **libtcb 签名**：`libc.so (je_free / je_large_dalloc) + libtcb.so + <anonymous:40006014b000>`，
  tid 常为 `Thread-184`。多出现在并行读时（je_free 释放缓冲时被保护线程破坏）。
- `exit-info` 三态：`reason=5 status=11` = native 崩溃（留 tombstone）；
  `reason=2 status=9` = 外部 SIGKILL（**不留 tombstone**，只有 am_proc_died）；
  `reason=10 subreason=21` = 我自己的 `am force-stop`（relaunch.py），别误判成崩溃。

### AV3 ★ 之前漏掉的真正放大器：录制时 `request_scan()` 被调 10 次/秒

`live_collect.probe()` 在 `tabs<2` 时无条件 `DR.request_scan()`（`runtime/live_collect.py:171`、`:183`）。
而 probe 每拍（10 Hz）都跑 ⇒ **event 恒 set ⇒ `_scan_loop` 的 `ev.wait(timeout=12)` 立刻返回
⇒ 扫描线程「跑完立刻再跑」，占空比 100%**。`SCAN_IDLE=12 s` 那道闸在录制时完全失效。
这就是「双击日常采集.cmd，几十秒内游戏就没了」的直接机制。

### AV4 已落地修法（`runtime/` 五个文件，全部 py_compile EXIT=0）

1. **`fp_scan.NP: 8 → 2`** —— 并行读是最容易触发 libtcb 签名的形态。
2. **`fp_scan.OPEN_RATE`（默认 20 opens/s）+ `_gap_sleep()`**：
   每个 `toybox dd` 前插 `sleep NP/OPEN_RATE`（实测 `NP=2 RATE=20 → "sleep 0.100; "`），
   插在 `grep_segs` / `grep_chunks` 的 worker 命令里。`NRT_OPEN_RATE<=0` 关闭限速（只给桌面态离线分析）。
3. **`find_tier` 三个新参数**：
   - `merge_gap_mb` / `merge_cap_mb`：**必须小**。实测 `gap=8 MB` 把 tier0 的 222 个 <=64KB 段
     并成 54 块，但读量 **4.2 MB → 118.9 MB（28 倍空洞浪费）**；`gap=0.25 / cap=4` 时
     前四档合计 **230 块 / 67.4 MB**。默认已改 `0.25 / 4.0`（`NRT_MERGE_GAP_MB` / `NRT_MERGE_CAP_MB`）。
   - `max_opens`（默认 90，env `NRT_MAX_OPENS`）：**一轮 open 数硬上限**。
   - `filter_fp`（默认 True）：命中后必须过 `filter_bases` 三元组指纹。
4. **`find_tier` 档位游标 `_TIER_CURSOR`**（`{pid, i}`）：
   带 `max_opens` 后一轮只能扫 ~90 块，若每轮都从 tier0 起，后四档永远扫不到。
   游标记住「上轮扫到哪档」，下轮从那档继续；命中/换 pid 归零。实测 4 轮覆盖 6 档全表。
5. **`duel_ready._scan_loop` 三道闸**（治「录制时闪退」的那一刀）：
   - `SCAN_MIN_GAP=25 s`（`NRT_SCAN_MIN_GAP`）：两轮全量扫描之间的硬间隔，**自己 sleep，不等 event**；
   - 连续无收获 → 指数退避 25/50/100/200 s（`SCAN_BACKOFF_MAX`），退避期间 event 被 set 也不提前醒
     （0.5 s 轮询，只检查 stop/pause）；
   - 零扫描快路径：先 `FS.verify_bases(FS.cand_load())`（8 字节/候选、**0 次 open**），
     只有自证全灭才退回全量扫，扫到后 `FS.cand_save()`。
6. **`filter_bases()` 三元组指纹**（`fp_scan.py`）：`base+0xF8==124238` 且 `base+0x100==256` 且
   `base+0xC8..0xD0` 非零 64 位 pm。**不加这条，`cand_save` 存的全是 protobuf 配置块里的假基址**
   （实测 `0x4000202d8d0f` 上下全是 `\x08\x80\x80\x80\x80` 变长整数）。
7. **`find_tier` 不再「命中即 break」**：tier0 常出一个假命中，旧代码直接交空结果；现在筛不出真表就继续下一档。

### AV5 量化效果（pid=4114 / 8753，非对局态）

| 配置 | 一次完整扫描 |
|---|---|
| 旧（NP=8、无合并、无上限） | **844 opens / 60 s / 读 ~600 MB** |
| 新（NP=2、gap=0.25、max_opens=90） | **90 opens / ~6.5 s / 读 6~154 MB**（按游标分档） |

### AV6 判死亡看 tombstone 时间戳，别把「pid 变了」当崩溃

14:57 那次 pid 1773 消失，`tombstone` 最新只到 12:58，`logcat -b events` 里是
`am_proc_died` + `am_kill ... remove task` ⇒ 是任务被清，不是 native crash。
**只有 `/data/tombstones` 出现新文件才算崩溃。**

### AV7 待办（下轮直接做）

- 在**真实对局内**用新配置跑一次完整扫描（本轮三次实测都在主城/launcher 态，没有 fighter table，命中 0 是正常的）。
- `models/fp_cand.json` 仍未写入有效基址 ⇒「零扫描路径」还没被真实命中过一次。
- `NRT_MAX_OPENS` 默认 90 是估算值；对局内实测后按需调。

## AW 节｜单 fd 通道 + grep 假阴性 + 「为什么昨天不崩、今天崩」的证据链（2026-12-14 17:5x）

### AW1 单 fd 通道（`fp_scan.grep_fd`）已跑通，但**没治好闪退**

- 实现：`exec 3</proc/PID/mem` 开一次，之后按 lo 升序用 `toybox dd bs=4096 skip=<delta> count=<n> <&3`（**skip 是 SEEK_CUR 相对位置，不是绝对偏移**），`opens` 恒为 1。
- 前提（上一轮的真凶）：`adb shell` 落 uid=2000(shell)，/proc/PID/mem 是 `-rw------- root root`，所以常驻 shell 必须是 `adb shell su 0 sh`（`mem_dd_reader.BinRd(root=True)`）。不改这个，fd 永远打不开。
- 实测（pid=6402，练习场战斗内，anon 1472 段 / 2686 MB）：

| 形态 | dd 数 | open | dt | 结果 |
|---|---|---|---|---|
| `grep_fd`(原始段、不合并) | 1472 | **1** | 37.1 s | 存活 |
| `grep_fd`(merge gap=256MB) | 20 | **1** | 138.3 s（空洞 8.4 GB）| 存活 |

  ⇒ **fd 通道下不要合并**：合并省的是 open，而 fd 的 open 恒为 1，合并只把未映射空洞也读一遍（慢 4 倍）。
  已在 `fp_scan.find_tier` 落地 `channel="fd"`（默认，env `NRT_SCAN_CH2`）；dd 通道才走 `merge_near`。

### AW2 `toybox grep -o` 的假阴性修法：管道插 `toybox tr '\000' '\012'`

- 语义：`-o` 是「**每行只报第一处**」。内存块常整块没有一个换行（NUL 主导）→ 整块当一行 → 只报 1 处；纯 NUL 块直接 0 命中。这就是 `grep_fd` 只报 11~37 个命中、`bases=[]` 的一半原因。
- 受控实验（64 KB 零填充 + 页 1/5/9/13 各写 4 字节 124238）：不 tr 时输出一堆 toybox 子命令名（`acpi base64 ...`）完全无意义；加 tr 后 `4096 / 20480 / 36864 / 53248` 四处全中且偏移精确；`tr | wc -c` 仍 = 65536 ⇒ 逐字节 1:1，**`grep -b` 的字节偏移不被破坏**。
- 已落地为 `fp_scan.TRNUL`，插在 `grep_fd` / `grep_chunks` 的 `dd ... | ` 与 `toybox grep` 之间。
- 遗留：pattern 含 NUL 时 toybox 按 3 字节前缀匹配 → 多出前缀型假命中，必须靠 `filter_bases` 三元组复核。
- **走死过的路（别再试）**：`toybox od -tx4 | grep`（语法自检都失明、2.8 MB/s，比 dd|grep 慢 100 倍）；`DdReader.read_i32` 读「多段各 5 个随机地址」会挂死 >4 分钟（`.tmp/_openbench.py`、`.tmp/_fb.py` 两次）；常驻 fd 上 `toybox od -j ADDR` 只有第一次有输出。

### AW3 练习场（自由练习）里**根本没有 fighter table**（第三次确认）

- pid=6402 战斗内：全量 8459 MB → 12 个命中 → 三元组 `f1 ok=0 / f1&f2 ok=0 / f1&f2&pm ok=0`、`bases=[]`。
- 与本文件 DUEL_FEASIBILITY 第 1 条、AF3（练习场恒「侠隐佐助 vs 秽土斑」）一致 ⇒ **真表定位只能在 PVP 真人对局里做，练习场证不了**；不要把练习场的 `bases=[]` 当扫描坏了。

### AW4 ★ 「为什么昨天不崩、今天崩」的证据链

1. **设备侧 TP 组件今天上午更新过**：`/data/misc/temp/lib64/x86_64/libzyte.so` mtime = **2026-12-14 10:04**（`/data/local/zte-ianaa/*` 是 2026-12-10 22:29，同一份 4216208 字节）。应用本体没变：`versionName=1.80.80.8`、`lastUpdateTime=2026-11-12 09:43`。
2. **本机 tombstones 里游戏真崩的记录全部从今天 13:18 才开始**：`tombstone_12`(13:18) 起才有 >100 KB 大 dump；`tombstone_00..11 / 14 / 25` 都是 26 KB 的 `Cmdline: grep` 崩溃（我自己的 grep 被打死），不是游戏。
3. **游戏主进程崩溃时间线**（`logcat -b events` + `exit-info` 双证）：`15:37:33(22845) / 16:02:39(24868) / 16:15:08(29925) / 17:35:02(6402) / 17:38:31(21838)` —— **全在今天**。
4. **同一套代码昨天（12-13）跑了整天采集没崩**：`.cap/hteach-hb20..hb23.jsonl` 时间 12-13 12:21~12:39，12-13 全天 tombstone 里没有一条游戏 dump。
5. 崩溃签名两条交替：`libzyte.so` @ `fault addr 0x4000206a5b80`（固定，5 帧）与 `libtcb.so`+`je_free`+`<anonymous:40006014b000>`（Thread-184）。两条都是 TP 自杀式 `SIGSEGV`。

⇒ **不是我们代码改坏了，是游戏侧 TP 在 12-14 10:04 更新后把判据收紧了**。昨天地那套「NP=8 并行扫」今天必崩；今天任何「读 /proc/PID/mem」的行为都在被记账。

### AW5 今天量出来的判据（互相矛盾，说明单一维度解释不了）

| 实验 | opens | 读量 | 用时 | 结果 |
|---|---|---|---|---|
| 31 opens（≥16 MB 段各一个长 dd） | 31 | 1673 MB | ~5 s | 活 |
| 300 opens 读 1 页/段 | 300 | 1.2 MB | 1.25 s | 死 |
| 16 opens 合并 1024 MB 块 | 16 | 1289 MB | 30 s | 活 |
| 48 opens 合并 384 MB 块 | 48 | 255 MB | 4.5 s | 死 |
| `grep_fd` 全量原始段 | 1 | 2686 MB | 37 s | 活（同局再读 8.4 GB 后死） |
| `grep_fd` 分 6 档、档间 12 s | 6 | **223 MB** | 40 s | **死**（tombstone_30，uptime 176 s） |
| 心跳：每拍 1 open + 6×4 KB，10 Hz | 2384 | 24 KB/拍 | 300 s | 活 |
| 空闲对照：只轮询 pid/focus，不读内存 | 0 | 0 | 300 s+ | 活 |

⇒ 单看 opens 或单看字节都不成立。**最可能的模型：TP 用「短窗口内的读事件数 × 数据量」做累计打分，且对新起的进程（uptime 短）更敏感** —— 17:38 那次只读 16.5 MB 就崩，而同一读法在 uptime 长的进程上活了 5 分钟。【需核实】这条还没做双盲对照。

### AW6 判死与判活的口径（必须同时看）

- `dumpsys activity exit-info com.tencent.KiHan` → `reason=5 (APP CRASH(NATIVE)) status=11` = 真崩；`reason=10 subreason=21` = 我自己 `am force-stop`；`subreason=22` = remove task。
- 新 tombstone 只有 `/data/tombstones/tombstone_NN`（无 .pb）且 >100 KB 才是游戏的；26 KB 那批 `Cmdline: grep` 是我自己的 grep 崩的。
- `pidof` 有值也可能是「重启后停在桌面的新进程」→ 必须同时看 `mCurrentFocus`。

### AW7 待办

- 真表定位只能等真人对局（PVP）；练习场永远 `bases=[]`。
- 若还要采集，必须先做「新进程冷启动后 N 秒内不读内存」的冷却闸（先测 `uptime` 再决定读不读）。
- `models/fp_cand.json` 仍是空的，零扫描快路径从未被真实命中过。




### AW8 老进程照样被 159 MB 扫描打崩（2026-12-14 19:19，推翻「新进程更敏感」单模型）
- 事实：pid 15877 **uptime 2173 s**（36 分钟，早过 COOL_S=1800 冷却闸），19:19:34 我手动跑 .tmp/_pvp_now.py（NRT_COOL_S=0）→ ind_max_copies_dd → p_scan.find_tier 读 **159.438 MB / 4 opens** → 17 s 后 19:19:51.343 崩：signal 11 SIGSEGV SEGV_MAPERR fault addr 0x4000206a5b80，栈 libhoudini + libzyte.so，exit-info reason=5 (APP CRASH(NATIVE)) status=11（tombstone_00 1,094,767 B）。
- ⇒ **进程年龄闸（COOL_S）挡不住一次 160 MB 级 fd 全量扫**；「新进程更敏感」不足以当唯一模型。今后这类扫必须：游戏不在对局/不在前台时不扫；单轮预算降到远低于 160 MB；或干脆不扫（走零扫描 nrtclass / 缓存基址）。
- 这次崩溃不是采集器造成的：采集器 ledger 18:58–19:19 是 0/260 MB、blocked=0，一直在待机。别把锅记到采集器头上（也别因此把采集器改回 220 MB 默认）。
- 复现入口固定：.tmp/_pvp_now.py 会做一次 find_max_copies(FP1_VAL, 160MB)，游戏在打的时候别跑。

## AX 节｜「预算闸」落地时踩的四个坑（2026-12-14 18:3x）

这一节记录把 live_guard 接进五个调用点时**实际踩到**的坑。每条都花过时间，重试就白烧。

### AX1 `edit` 的 old_string 在同一文件里有 2 处同构代码 ⇒ `matched 2 times`
- 现象：`ToolCallError: old_string matched 2 times in runtime/fp_scan.py`，改了 3 次都失败。
- 真因：`pid = int(pid or MD.cur_pid())\n    put_bytes(struct.pack("<i", int(value)))\n    rw = maps_rw(pid)`
  这个三行组合在 `fp_scan.py` 里**出现了两次**（`find_tier` 与上方另一个同构函数）。
- 正解：把 docstring 收尾 `"""` 或前一行的独特注释一起带进 old_string。
- 附：`put_bytes(struct.pack("<i", int(value)))` 在 `runtime/fp_scan.py` 共 **5 处**
  （:233 / :409 / :465 / :491 / :606），只有 :606 属于 `find_tier`。

### AX2 `may_read` 每次都要 `pidof`（一次 adb 往返 ~40 ms）⇒ 10 Hz 调用必须缓存
- 现象：把 `_scan_allowed()` 直接写成「每拍调 `LG.may_read(...)`」后，20 次调用花 0.178 s
  ≈ 每个 9 ms（还只是预热后的），10 Hz 下等于 40% 的 adb 占空比 —— 这个「额外 adb 流量」
  本身就是一种异常行为，等于用一个新的可疑模式替换旧的。
- 正解：`live_collect._SCAN_OK = {"t","v","why"}` + **3 s 缓存**。真正的最小间隔由
  `_scan_loop` 的 `SCAN_MIN_GAP=25 s` 兜底，3 s 缓存绰绰有余。

### AX3 `may_read` 的 blocked 计数器会被 10 Hz 刷成噪声
- 现象：冷却期里 10 Hz 主循环每秒涨 10 次 blocked，`models/live_budget.json` 里
  `blocked` 一小时内上万，看不出「到底是被哪条规则挡的」。
- 正解：`may_read(..., count=False)` —— 只探测不计数。主循环/探针一律传 False；
  真正的「拒绝并记录」只发生在真正要读的那一层。

### AX4 只接 `find_tier` 等于没接（`DdReader` 才是最大放大器）
- 算术：`DdReader._plan` 把地址按段聚合成 run，单 run 上限 `MAXSPAN=8 MB`。
  `live_fast.frame` 一帧 60 个地址若跨十几个段，一次 `_fetch` 就能读几十 MB；
  10 Hz ⇒ 数百 MB/s。这套放大器在 `live_guard` 之前**完全不受任何限速约束**
  （`fp_scan.OPEN_RATE` 只管 grep 通道，管不到 DdReader）。
- 正解：在 `DdReader._fetch` 里按 `need` 的字节量分档（>1 MB = scan，否则 tick），
  被拒就 `self.gated += 1` 后直接 return（返回空，让上层按「取不到」处理，不要抛）。
- 验证：`NRT_COOL_TICK_S=99999` 时 `rd.read_i32([0x12c10000])` →
  `gated 1 / opens 0 / calls 0`，错误信息是 `guard: cool-down(...)` ⇒ **一次 open 都没产生**。

### AX5 `rebuild()` 连败不退避 = 另一个雪崩源
- 旧行为：表丢了以后 tick 每拍都 `rebuild`，rebuild 内部「10 次 ensure_chain + sleep 0.3」，
  每次 ensure_chain 又调 `probe` ⇒ 10 Hz 下每秒几十次 adb 往返。
- 正解：连败次数 → 退避 5/10/20/40/60 s（封顶），命中清零。
- 这条与 AX2 是同一类错误：**把「重试」当成无成本的**。

### AX6 判死必须看 `exit-info`，不能只看 pid 变了
- 本周期复现的错误判断：`pidof` 从 29136 变成 26xxx 就以为「崩了」；实际是
  `am_proc_died` + task 被 remove，`/data/tombstones` 里**没有新文件**。
- 口径：`dumpsys activity exit-info com.tencent.KiHan | grep -A3 ApplicationExitInfo`，
  `reason=5 status=11` = native crash；`reason=10 subreason=21` = 自己 force-stop（relaunch 用的）；
  `subreason=22` = remove task。三者含义完全不同。


### AW9 冷却关掉也白搭：扫描本身 12 s 内触发 SIGKILL（2026-12-14 20:00）
- `NRT_COOL_S=0 / NRT_COOL_TICK_S=0`（日常采集.cmd 已写）后采集器扫描跑起来（ledger `[1797249505.5, 0, 159.172, 4]` pid 12887），**12 s 后游戏 exit-info reason=2 (SIGNALED) status=9 pss=1.4GB，tombstone 无新文件**（SIGKILL，非 native crash）。
- 同轮还挖出：`duel_ready._scan_loop` 调 `MD.cur_pid()` 但 `import mem_dd as MD` 只在 `_pid()` 里 → 每轮 NameError 被 except 吞，rounds 恒 0（冷却放行后「不扫」的真因）。已修（_scan_loop 头部 import mem_dd as MD）。
- ⇒ 结论：不是冷却就能换正常扫描；昨天 (12-13) 能跑而现在必杀的差别在游戏侧（TP libzyte.so 2026-12-14 10:04 更新，AW4）或扫描预算 160 MB 过大，冷却闸挡不住。重试扫描前先降 `NRT_SCAN_BUDGET_MB` 或找不扫的新路径。

## AY 节｜向后读重开 fd 是每帧 2 opens 的根 + 几个通道实测（2026-12-14 20:3x）

- **AY1 旧 `_fetch_fd` 只要 `grp[0][0] < _fd_cur` 就 `_fd_open`**：frame() 轮2（值地址）比轮1末尾低，
  于是**每帧 2 次 open**，10 Hz = 20 opens/s；再加 probe 8 opens/s = 28 opens/s（20:13 实测）。
  修法：`toybox xxd -s (lo-1) -l 1 <&3 >/dev/null` 做绝对 seek（实测 SEEK_SET 语义，读完 1 字节后
  fd 位置=lo，之后 `dd bs=4096 skip=0` 正好从 lo 读）；前提 lo-1 可读（用 maps 判断）。
- **AY2 toybox xxd 行为**：`-s N` 是绝对 seek（同一 fd 上先 -s 4 后 -s 0 读数翻回去）；
  `-l 0` 会被当成无限（会 dump 整个文件），不能拿来做 seek-only。
  dd 的 skip 是 SEEK_CUR 相对（`_t.bin` 实测：`xxd -s 4 -l 1 -p` 输出 '34'，之后 dd 读到 '56'）。
- **AY3 读量账本双记**：`live_collect.tick` 每拍 `note_read(0.5)` + DdReader 每次 fetch 也 note_read，
  4.2 MB/s 记到 tick 窗口 ⇒ `TICK_MB=80` 会在开录 ~19 s 触发 guard 停读。已删掉 collector 侧的估算记账。
- **AY4 持久 fd 必须跟 shell 生命周期**：DdReader.close() 关掉 `_sh`（常驻 shell）后，shell 里的 fd3 也没了，
  但旧代码不归零 `_fd_pid/_fd_cur` ⇒ 下次以为 fd 还在。已在 close() 里归零。

## AZ 节｜40 MB/轮 仍然致死；扫描命中率低（2026-12-14 20:47）

- AZ1 **40 MB × 2~5 轮（120~200 MB）仍会在 2~7 分钟内被杀**：pid 21342（5 轮 199 MB，20:45:17 崩）、pid 6324（3 轮 119 MB，20:47:23 崩），同签名 libzyte.so 0x23d920 / rip 0x7de5fbbe8513 / fault 0x4000206a5b80（或 5d00）。别再靠"降低单轮预算"。
- AZ2 **扫不到 ≠ 没进对局**：探测依赖 `_COPBUF['cop']` 里的表地址；match 期间扫描未命中 ⇒ probe 永远 tabs=0，日志全是 `[待机]`，不会开录。
- AZ3 **表的段尺寸**（tombstone_01 map 解析）：pid 29452 里表地址落在 1.02 / 1.55 / 2.23 / 20.8 MB 的 rw-anon 段；`TIER_KB` 最高档 (4096,16384) KB=16 MB，**20.8 MB 的段不匹配任何档，永远扫不到**。
- AZ4 **fp_cand 跨启动失效**：20:13 存的 3 个基址在新 pid 上 `verify_bases` 返回 []（其中 0x4000202d8c17 还是误报地址）。别把"零扫描自证"当已解决。
- AZ5 **上次录制文件在 20:13**；20:38~20:47 这段时间只有 [待机]，从未 [开录]。


## BA 节｜零扫描路线结案：外挂包无帮助、静态单例全零、只能手动一键找表（2026-12-14 21:1x）

- **BA1 静态单例锚点全零（证否）**：pid 15778 主城，7 个已知 il2cpp 类 `klass+0xb8` 全零（疑似 static_fields），`+0xb0` 是方法元数据不是静态字段 → KHPlayerManager/KHBattleScene/SkillModel/ItemSkill/PlayerActor/PlayerModel 无静态对象引用。`+0xb8` 静态字段偏移也不可复用。
- **BA2 外挂资源包解不出 Lua（证否）**：`火影改文件.zip` 是泡沫 v2.5 热更资源（`4177480332.assetbundle`，2.47 MB）。头是自定义 `UnityKH1FS\0`（多 3 字节），UnityFS 2021.3.16f1，flags=0x243；blocksInfo 按 LZ4 解码首条即 bad offset；manifest 称 DeepShield 双层 LCG 加密 `build_info.lua`。压缩包内 `校验.json` 自称 license_verification_removed=true、gameplay_tested=false。下载目录 `火影V11免卡密-单文件(1).sh` / `火影模拟器版.sh` 是 T-Protector ELF 壳（尾 tar 解开是加密 `.jm/orig.bin`）。结论：无可直接复用的偏移/代码，别再花时间解。
- **BA3 metadata 加密（未解）**：`global-metadata.dat` 44,576,004 B，头 8 字节 `94 43 72 12 18 4b 9e ec`（标准魔数 0xFAB11BAF 全文件 0 命中），Il2CppDumper 报 "Metadata file not found or encrypted."；中段明文字符串可搜。libil2cpp.so 214,743,000 B 无导出符号。
- **BA4 禁自动全量扫描（已改）**：`runtime/duel_ready.py` 新增 `NO_SCAN`（`NRT_NO_SCAN` 默认 1）；没缓存时只每 5 s 做 8 字节自证，不再自动 `find_max_copies`。新版找表：`runtime/locate_once.py` + `scripts/一键找表.cmd`（GBK，60 MB 预算单轮）。`scripts/日常采集.cmd` 已写入 `NRT_NO_SCAN=1`。
- **BA5 使用口径**：游戏重启 / 采集器长期 `[待机] tabs=0` 时，先在有效画面（对局或训练场）双击 `一键找表.cmd` 一次；采集器 5 s 内自动自证通过。找不到就再点一次（手动动作，不会自动重试）。
- **BA6 崩溃因果仍未闭环**：40 MB/轮待机 3 轮杀进程（20:45）、2 轮存活（20:09），「裸 dd 320 MB 不崩」旧记录与之矛盾。TP 12-14 10:04 更新后出现。最小触发实验（仅 open / 仅 exec dd / 仅读 8 B / 持久 fd 读 24 KB@10 Hz）**尚未做**。

- **BA7 自动找表（2026-12-14 21:3x，m32027）**：`duel_ready._scan_loop` 在 NO_SCAN 下用 `locate_once.locate()` 自动单轮找表（默认 20 s 起、指数退避至 180 s、换 pid 重置）；`scripts/日常采集.cmd` 写 `NRT_AUTO_LOCATE=1`。`一键找表.cmd` 保留为备用。若自动找表在待机时反复扫导致崩溃，先设 `NRT_AUTO_LOCATE=0` 回手动。

## BB 节｜待机盲扫跨过整局 → 改「进战斗才找表」（2026-12-14 21:3x，m32080）

- **BB1 证否「待机自动找表能兜住对局」**：21:22~21:32 旧采集器 pid 30480 待机盲扫 3 轮 40 MB 把预算扫到 120/260 MB，退避拉到 180 s，21:26~21:28 对局期间 tabs 恒 0，整局漏采。**待机期不做周期 locate**。
- **BB2 战斗信号判据**：`fastshot.hp()` 0.23 s（RAW screencap + HP 带 y110..131 同色阈值）；战斗中血条≈1.00，主城/登录≈0.0；阈值 0.55（与 duel_go.py 同）。**别用 relaunch.grab（1.7 s/次）**。
- **BB3 接线**：`live_collect.run()` 每 2 s 截图判血条；`0.55` 命中且无 pms → `DR.locate_now()` 立刻打断退避；战斗中 25 s 一次重试、每局≤3 次（防加载期空放）。`duel_ready.set_battle_signal(True)` 后待机 0 次盲扫（实测 60 s 心跳 `预算 0/260 MB opens 0/60`）。扫描线程输出经 `set_logger` 写进 collect 日志。
- **BB4 启动方式坑**：`Start-Process scripts\日常采集.cmd -WindowStyle Minimized` 会挂在 pwsh job 上不返回、也不起 live_collect；改用 `Start-Process python.exe -ArgumentList '-u','runtime\live_collect.py','--hz','10'` 并显式设置 cmd 里那套 NRT_* 环境变量。
- **BB5 战斗信号触发自动找表 = 必崩（2026-12-14 21:39:55–21:40:13 实机）**：pid 17093 进战斗→`locate_now`→单轮 40 MB `locate` 未命中→2 s 后游戏进程消失。**结论：战斗中也不许全量扫描；`AUTO_LOCATE` 默认改 0，采集器战斗时只记日志不扫。** 采集链路要恢复记录，只能等表基址可用且不扫描的路径（当前无）。
- **BB6 冻结进程 + 全量 nrthunt 照崩（2026-12-14 21:53，pid 6251，自由练习/训练场）**：实测 `SIGSTOP` + `nrthunt --pid 6251 --exact 124238 --sample 0.01 --hz 200 --all-rw` 只用 1.65 s，输出 4 个命中地址；结束立即 `SIGCONT`，2 s 后 `pidof` 仍为 6251，但随后过滤候选时 `read_block` 全部 bad=1，再查 pid 已变 10753（6251 死亡、游戏重启，用户确认闪退）。**结论：SIGSTOP 只冻住扫描期间的执行，解冻后 TP 仍清算；`--all-rw` 全量寻址这条路也作废。** 只有冻结 + 逐段 `dd` 小规模读取（8 段/24–40 MB，8.7 s 冻结）在本轮未立即崩，但也未找到真表（训练场内表不在 24–40 MB 匿名段）。


## BC 节｜零扫描静态链：采集器不再扫内存（2026-12-14 22:1x，m32512）

- **BC1 旧「BA1 klass+0xb8 全零」推翻**：pid 10753 下 `arena+0x236ac70`（KHGameLevelContext klass）的 `+0xb8` static_fields 有效；`sf+0xa0` → BattleWorldContext → `+0x10` KHBattleWorld → `+0x68` KHBattleScene → `+0xc8` KHPlayerManager → `+0x70` List<KHPlayerActor>（arr@+0x10, size@+0x18, items@arr+0x20）/`+0x80` main actor → actor+0x390 PlayerModel。**KHBattleScene 自己的 +0xb8 才是 0（§65 旧探针看错了字段）**。
- **BC2 新模块 runtime/static_chain.py**：`locate(pid=None,c=None,verbose=False)` 只做 maps 解析 + 数十次 tiny read，自证 KHGameLevelContext klass、KHBattleScene、PlayerModel 的 kname 与 `pm+0xac8==actor`；绝不调 resolve/locate/find_max_copies/nrthunt/screencap。返回 scene/self_pm/opp_pm/actors。实测训练场 pid10753：locate 持 fd 0.5~1.0 s，build 0.9 s，frame≈96 ms，live_valid=True，ninja 名读成功（大蛇丸/波风水门）。
- **BC3 接线**：fast_build.build(pms=..., scene=..., cop=[]) 不启动 fp1 扫描线程；pms 路径缓存未命中时 HP 表留空不回落扫描（`hp_true.find_cached(no_scan=True)`）。duel_ready.wait_battle_fast 改为只轮询 static_chain；live_collect.probe 只调 static_chain；已删除 live_collect 的 fastshot 截图/战斗信号和 start_scanner/heal_daemons 调用；tick 不再每 3 s probe，改用 frame 里的 pm 指针比对触发 rebuild。
- **BC4 真血量缺口**：fighter table 偏移缓存（models/hp_tbl_off.json）在新 pid 10753 失效；ActorAttribute._tssHP(0x50)/_tssMaxHP(0x58) 与 ai+0x1c0 TSS 链解码均=3105960（maxhp），**不提供当前血量**。零扫描方案下 hp 字段目前= maxhp（hp_src='tss'），obs 的 hp 比例维退化；待从 PlayerModel/场景对象找真血字段或新的静态偏移。绝不再用全量扫来补。
- **BC5 设备状态**：游戏 pid=10753；采集器 pid=27608（无扫描）在训练场待机，日志每 ~7 s 打「开录自证失败：表在但状态全冻结」属正常（训练场不动）；进实战位移一出现即 confirm_live 通过并开录。日常采集.cmd 仍 NRT_AUTO_LOCATE=0 / NRT_NO_SCAN=1。


## BD 节｜static 链 HP 陈旧 + 新语料负提升归因（2026-12-14 22:59）

- **HP 维在 12-14 static-chain 语料是坏的**：9 个新文件每局 hp_self/hp_opp/hp_diff 唯一值 1~5 个（只在 rd 切换跳变），12-13 旧文件 7~83 个逐帧变。根因：static 路径 hp_tbl 不可用回退 TSS 链（runtime/live_fast.py hp_src=tss；runtime/live_read.py:341）；真血量表只在 runtime/hp_true.py（F_PM=0xC8, F_CUR=0x18, F_MAX=0x20）。
- **但 HP 不是负提升主因**：把 0~2 维清零后，旧数据 live35_old_nohp 0.1605 vs 基线 0.1593（+0.0012 噪声内），全数据 live35_all_nohp 0.1411 vs old_nohp −0.0194。⇒ 负提升来自新局与旧局/忍者的分布差异，别只修 HP 就以为能回收。
- **新语料并入旧 val 显著负提升**：live35_all 0.1393 ± 0.0076 vs 基线 0.1593（Δ=−0.0200 > 阈值 0.0185）；新全量 val live35_v2 0.1533 ± 0.0060（新 val 不可与旧基线直接比）。数据文件 data/bc_live_obs35_all.npz（20 文件/2614 样本）、val data/val_split_live_v2.json；reports/VERDICT_live35_all.md、VERDICT_live35_v2.md、VERDICT_live35_old_nohp.md、VERDICT_live35_all_nohp.md。
- 修 live_to_npz.py：glob 必须排除 *.input.jsonl（侧车），否则 files 计数错。

## BE 节｜训练不看胜负 + 纯忍者 one-hot 无效 + resID 被清零（2026-12-14 23:3x，m33474）

- **训练损失不含胜负**：pipeline.py train_eval 只用 states/actions/cross_entropy（cw 默认 None），rewards/dones 未被使用（load_pool 也不取）。输局样本不会比赢局「学得更差」；不要用胜负重加权去解释 0.1533 这种低平衡准确率，先看标签质量/分布/类别覆盖。
- **纯指纹 one-hot 身份无正收益**：self 指纹 +6 维（41 维）old val 0.1420（Δ−0.0173，阈值 0.0176，噪声内）、v2 0.1519；self+opp +22 维（57 维）old val 0.1483（Δ−0.0110，阈值 0.0193，噪声内）、v2 0.1507。均低于 35 维基线 0.1593/0.1533。别再做指纹 one-hot；下一步用真实 resID+行为特征（ninja_feat）。
- **resID 清零 bug（已修）**：`runtime/live_collect.py` open_session 原第 434 行把 ensure_chain 已读好的 `self.resid` 重置成 [None,None]；新语料 meta.ninja/row.ninja 因此全 None，只有 ninfp。已删该行（py_compile 通过）；采集器已重启（旧 18584 → 新 python pid 22260），下一局新录才会记录真实 resID。
- 注意：`ensure_chain` 日志能打印中文忍者名（obs_ninja.warm_from 工作正常），只是被 open_session 清零；排查下一次 live 先看 meta.ninja.self/opp 是否非空。

## BF 节｜控制台 UI 的两个坑（2026-12-15 08:4x）

- **pywebview js_api 不能持有公开的 Window 属性**：`WindowApi` 里若 `self.win = win`，pywebview 会把整个原生窗口对象递归暴露/遍历，日志刷屏 `Error while processing win.native.AccessibilityObject... maximum recursion depth exceeded` + `CoreWebView2Controller members can only be accessed from UI thread`。改为私有 `self._win`（并删除其它公开窗口属性）后日志干净。
- **实时遥测 age 不能用会话内相对秒 `row['t']`**：live jsonl 的 t 是从录制开始的相对秒（如 219.27），直接 `time.time()-t` 会得到 1.79e9 秒。age 必须用文件 mtime（`os.stat(path).st_mtime`）。
- **scan_cached 快照复制**：`scan_scripts()` 返回 `list[dict]`，不能 `dict(...)` 复制；要 `list(SCAN_CACHE['items'])`，否则 /api/overview 500。
- **页面截图要 DPI 感知**：Windows 150% 缩放下非 DPI 感知进程的截图会裁剪；用 `SetProcessDpiAwareness(2)` 取 GetWindowRect 再截图；浏览器 headless 不受此影响。
- **窗口/接口备忘**：脚本 `scripts/AI控制台.cmd` 用 `pyw -3` 可无控制台启动（pythonw 路径 `%LOCALAPPDATA%\Programs\Python\Python311\pythonw.exe`）；单实例依赖 `models/ui_window.json` 与 Mutex。
- **hidden 属性挡不住作者 CSS 的 display**：`.palette{display:flex;inset:0;z-index:90;opacity:0}` 写在 `[hidden]` 之后会覆盖 UA 的 `[hidden]{display:none}`，命令面板虽透明却仍铺满全屏拦截所有鼠标点击（用户实测「控制台点不动」）。已补 `.palette[hidden],.drawer-backdrop[hidden]{display:none!important}`；排查全屏透明遮罩先查 `elementFromPoint` / `hidden` 元素的 display。

## BG 节｜控制台「启动 AI 没反应」= PROC_LOCK 自死锁（2026-12-15 09:0x，m34093）

- **根因**：`runtime/ui_server.py` 中 `PROC_LOCK = threading.Lock()` 非重入；`ensure_collector` / `ensure_ai_start` / `stop_collector` / `stop_ai` / `ensure_hud_start` / `stop_hud` 在 `with PROC_LOCK:` 内调用 `set_pid()`，而 `set_pid()` 又 `with PROC_LOCK:` → 永久自锁。采集器已在运行时点击启动 AI 先走 `ensure_collector` → `set_pid("collector", ...)` 立即死锁，HTTP 请求永不返回，前端看起来「点启动 AI 没用」，且之后所有启停按钮一起无响应。
- **修复**：`PROC_LOCK = threading.RLock()`；`ensure_collector` 先查 `live_status.json` 的 collector_pid（活着直接返回），再查缓存扫描；`ensure_ai_start` 先查缓存扫描 + `models/pids.json` 的 ai 记录再启动；各 stop 路径 `find_script(..., force=True)` 改 `force=False`（强制扫描会阻塞 10s 且受 SCAN_BUSY 影响）。
- **验收（2026-12-15 09:01）**：POST /api/ai/start 0.01~0.02s 返回 200，observe 拉起 pid=32708、control 拉起 pid=10784，日志均打印 `已载入 ...ui_live35.pt in_dim=35 classes=17`；POST /api/ai/stop 0.37s 正常退出。服务器重启后 pid=29128，App（pid=20160）继续复用 8772。
- **排查法**：单个 POST 超时但 `/api/health` 仍 200 → 怀疑处理线程持全局锁死锁；同模块内持锁调用会再次加锁的函数一律用 `RLock` 或把锁外提。
+

## BH 节｜控制台 AI 断联与焦点坑（2026-12-15 09:1x，m34183）

- **Windows 读状态文件会让 os.replace 抛 PermissionError(13/WinError 5)**：UI 轮询读 `models/ai_status.json` 与 worker 的 `os.replace(tmp, target)` 并发时，固定 tmp 名 + 无重试会让 worker 在 write_status 里崩掉（09:03 前的 traceback 在 ai_worker.py:58）。修法：唯一 tmp 名 + 短重试（`runtime/ai_worker.py:54`）、write_status 吞掉写失败（每 10s 一条日志，不中断控制），退出路径也包 try。
- **nrt_keys 全局键盘注入必须模拟器在前台**：用户实测点击启动 AI 后只有模拟器窗口保持焦点才能操作；`PostMessageW` 往 LDPlayer 子窗口（subWin hwnd 132930）发 WM_KEYDOWN/UP 返回 1 但角色不动，别走这条路。后台可用通道是 `adb_act.AdbActClient`（adb shell input motionevent/tap，guest 触摸），不依赖宿主焦点；control 模式已默认改用它（`NRT_AI_INPUT=keyboard` 回退）。
- **AI 动作 14(extra) 不能直接用 adb_act `act1 14`**：adb_act 的 do_index 把 14 映射到 btn5 备用点，而 ai_worker 训练动作 14 等价于 skill2；直接 `send("tap %d")` 按 {9:0,10:1,11:2,12:3,13:4,14:2,15:6,16:7} 映射。
- **训练场 AI 冷启动死锁**：collector 只在 confirm_live 看到状态变化才 recording，worker 只在 recording 才出手，站着不动点「启动 AI」永远等待。控制模式下 worker 在 idle_frozen + probe.pms + tabs==0 时先打 0.25s 左右抖动即可自动进 recording（`runtime/ai_worker.py:310`），实测 6s idle_frozen → 10s attached。
- **AI 控制产生的 live 会话会污染训练语料**：采集器 InputRecorder/行数据会记录 AI 通过 adb 注入的输入，重建数据集前应排除 AI 测试期间的 session 文件。
- **后台脚本直接 `subprocess.run(adb ...)` 会每 1~2 秒弹控制台抢前台**（2026-12-15 11:2x 用户反馈看不出电脑操作）：所有后台 adb 调用都必须加 `creationflags=0x08000000 (CREATE_NO_WINDOW)`；`replay_harvest.py` 的 tap/swipe/screencap、`adb_shell.py` 常驻 shell、`adb_act.py` 的 `_adb` 已补。排查时先看任务管理器里 adb.exe 的父进程，别误以为是采集器本身。


## BI 节｜实时 HP 表：不要战斗中全扫；新布局偏移与安全定位（2026-12-15 11:4x）

- **证否：战斗中 `hp_true.find_cached(no_scan=False)` / `nrt_state.find_max_copies()` 全扫会导致游戏闪退**。`find_max_copies` 默认 `NRT_SCAN_CH='dd'` → `fp_scan.find_tier` 大范围读取；11:32 与 11:38 两次把游戏杀到重启（pid 2153→2510→17961），日志 `fp1 扫描失败: int() argument ... not 'NoneType'` 是进程已被杀后的现象。以后战斗中只用 `no_scan=True` 的偏移缓存或 `fp_scan.grep_fd` 读单个小段。
- **新 `BattleWorldContext` 偏移随重启在 `sf+0xa0` 与 `sf+0xc0` 之间变化**：pid=2153/17475 是 `+0xa0`，pid=2510/17961 是 `+0xc0`。`runtime/static_chain.py` 已兼容两者并用 `kname=='BattleWorldContext'` 自证；只看指针非零不够。
- **HP 表新偏移（pid=17961, arena=0x720cb0000000）**：`models/hp_tbl_off.json` 已缓存 `self=-5774751680 (-0x15833b7c0)`、`opp=-5778908416 (-0x158732500)`；命中后 `find_cached(no_scan=True)` 零扫描返回 `n=2/how='off-cache'`，frame `hp_src='table'` 且逐击掉血（self 2004174→1966851, opp 1460172→1274348→1142482→1149946）。旧偏移相对 arena 是否跨版本稳定未验证，缓存 miss 不要退回全扫，按下面安全法。
- **安全定位法（实测成功，1 次 open / 0.7s）**：先由 static_chain 拿 pms；用 `fp_scan.grep_fd` 只读 self.actor/ai 所在的 16MB 段（`0x720b56fc4000`），筛 `+0xF8==124238 && +0x100==256`，得到候选 `0x720b578cdb00`（opp, pm=0x720b8d9eb000）与 `0x720b57cc4840`（self, pm=0x720c61e4d000），再按 `+0xC8==pm` 归属并 `_off_save`。指针图 BFS（1105 对象）和 0~512KB 小档 tier 扫描均 0 命中，别再走。
- **注意**：`live_collect.py:852-855` 写入的 `hp/hpr` 来自 `live_fast` frame；只要 `hp_tbl_n==2` 就会是实时表。`static_chain` 修复后需重启采集器/重新 locate 才会用新偏移；旧会话（`hp_src='tss'`）的常量满血行不能用于训练，需按 `hp_max_true`/hmax 或重新采集区分。


**HP 旧会话审计（2026-12-15 11:5x）**：`runtime/live_collect.py` 每拍新增 `hpsrc` 字段（`[S.hp_src,O.hp_src]`）便于脏数据审计。扫描 `.cap/live/live-*.jsonl`：20261214-20*~20261215-11* 系列每回合 `hp` 只变 3~6 次（仅回合切换，tss 快照污染）；20261213 系列 hpchg 100~600 为实时。重建训练集时旧的静态 HP 会话需剔除或重采；新采集在本偏移缓存命中后将标记 table。

## BJ 节｜fastshot HP 旧常量取不到血条；HUD 兜底接入（2026-12-15 12:0x）

- **证否：`fastshot.hp()` 在 2560x1440 回放战斗里恒返回 (0.0,0.0)** —— 根因是常量还停在 `HP_ROW=119`、`HP_Y0..Y1=110..131`，而实测血条在 y=86..103。改成 `HP_Y0,HP_Y1=82,108`、`HP_ROW=94`、`HP_SELF_X=(238,686)`、`HP_OPP_X=(1810,2264)` 后正常返回比例。另 `_run` 的 subprocess.run 必须带 `CREATE_NO_WINDOW`。
- **fighter table 偏移缓存不可跨场景依赖**：新回放中旧缓存 `find_fast` 返回 off-cache-miss，只读小段（≤128KB 共 28MB / actor 所在 18MB 与 178MB 段）也 0 hits；不要为了找表回落到 `find_cached(no_scan=False)`/`find_max_copies`（BI 节已记会闪退）。
- **当前正解**：`live_collect.py` 每 session 启 `hud_hp` 后台线程（fastshot.hp 每 ~0.35s），table 不可用时覆盖 `hp/hpr` 并标 `hpsrc='hud'`；实测 `live-20261215-120210.jsonl` 从 1.0 → 0.81 → 0.598 → 0.567 变化，控制台实时显示 38% vs 76%。

## BL 节｜八倍速回放不能直接当高精度素材（2026-12-15 12:2x）

- **速度条隐藏**：左下角倍速条需先点空白显示，再点 x8（设备坐标约 605,1330，2560x1440）；点一次只显示不选中。**新回合自动恢复 1x**（用户 m36071 实测），脚本若要全程 8x 必须每回合重设。
- **质量代价**：8x 会话 rd1 仅 65 行 / 7.1s / 30 段（1x 同长度通常数百行），每拍跨越约 0.8s 游戏逻辑，短于 ~0.1s 的动作可能漏采；rd2/rd3 自动回 1x 后恢复 329/181 行。**可采但只适合预览/筛人，不适合当高精度 BC 主素材**。
- **结束残留**：胜利页 hud 血条取到 [0,0]，采集器不会自动停，需脚本/人工 POST /api/collector/stop；8x 测试文件已移入 `.tmp/bad8x_test/`。

## BM 节｜自动提取知识不要只做动作计数（2026-12-15 14:1x，m36637）

- **证否**：汇总「动作出现 N 次 / 连招 N 次 / 秘卷使用 N 次」对决策没有价值；用户明确说旧提取没有任何有效博弈信息。必须从胜方视角提取事件链：拿到起手后的连招、对手替身/替身差处理、对手通灵应对、走位规避、秘卷/通灵语境作用，以及当时血量/替身/技能/CD 资源与收益（局面→操作→收益）。
- **数据前提**：无实时伤害事件（hpsrc 为空或 tss 静态，段内 hpr 无变化）的旧会话不能分析博弈；`knowledge_extract.extract_new` 已跳过 `has_damage=False` 的组。当前可用为 `live-20261215-120412.jsonl`（hud 实时 HP）和 `live-20261215-100759.jsonl`。
- **类别作用域**：`general` 类自动提取结果保持全局（不设 scope_ninja）；ninja/scroll/summon 才绑定源忍者，避免把全局经验锁死在一个忍者上。


## BN 节｜自动拉取战报错误的根因链（2026-12-15 14:58，m36860）
- **不要再用 PIL 当 ndarray 下标**：`screencap()` 返回 Image；`is_end_screen(img)` 必须先 `np.asarray(img)`。原件写成 `img[400:1100,...]` 抛 TypeError 被 except 吞掉，导致结算页永不退出（`runtime/replay_harvest.py:215`）。
- **任何 `open_list() is None` 都不能 raise 结束脚本**：持续模式必须 `ensure_list()` 无限恢复 + 主循环 try/except；只有 `models/replay_harvest.stop` 才允许结束（`:265`, `:476`）。
- **别在主循环紧邻启动 collector 立即再次 `ensure_collector()`**：进程还没写 live_status 时会重复拉起第二个 live_collect；至少隔 15 秒一次（`:515`）。
- **结算页判断要等采集 idle 或 last_row_age>3**，否则暗色战斗动画/VS 画面会被误判成结算页并乱点屏幕。


## BO 节｜HUD HP 兜底抓屏太频导致模拟器掉帧（2026-12-15 16:35，m37726）
- `fastshot.hp()` 每次都跑整屏 `screencap RAW`（2560x1440x4≈14MB，耗时 ~0.25s）；原 `hud_hp` 线程每 0.35s 调一次（~3Hz），开启采集/回放时设备主线程被持续拖住，表现为严重掉帧。
- 已把周期降到 1.2s，并把 `live_collect` 行里 HUD 值的有效期放宽到 2.5s；不要再把 0.35s 当作 HUD 兜底周期。
- 若将来要恢复到 >1Hz，先想办法只截取 HUD 小区域/直接读实时 HP 表，而不是整屏 RAW 抓取。
- **16:40 起默认彻底关闭 HUD 血量兜底抓屏**（`NRT_HUD_HP=0`）：用户确认实时血量显示太卡；UI 对非 `table` 来源显示 `—`。不要为了界面显示恢复整屏抓取。


## BP 节｜自动拉取不能在未知界面盲点（2026-12-15 16:50，m37807）
- 只看 `is_list`/`is_end_screen` 不够：选人、禁用、对战、好友切磋等画面一旦被当成可导航页面，`open_list` 的 (930,1238)/(217,825)/(278,952) 盲点会误触进入真实匹配/PvP，表现为模拟器一直卡、按键像被卡住。
- 必须先做屏幕分类（`runtime/harvest_ui_templates.npz`，0.10 均值差阈值），只对 home/rank/report 三个已知页面按固定坐标点；`unknown` 一律不点、只等待/等人工停止。
- `is_end_screen` 的暗色阈值不能用于通用分类：禁用忍者界面 dark=0.458、战斗暗场 dark=0.29、胜利页 dark=0.331，都会 >0.20。
- `dismiss_popup` 的蓝色检测也会在主界面/段位赛页误报（蓝区可达 0.63）；必须同时检查右侧橙色接受按钮（orange ≥0.05）才当作邀请弹窗。

## BQ 节｜END_QUIET=6s 会把同一局在换人过场处切成多段（2026-12-15 18:2x，m37875）
- 不要把“连续 6s 无有效拍”直接当成一局结束：回合切换/换人/加载期间 `clk-frozen` 实测可冻结 15~19s，`END_QUIET=6.0` 会把一局切成 68s/96s/115s 的多份 session（每份 rd 从 1 重数）。
- 已把 `runtime/live_collect.py:END_QUIET` 改为 25.0 并重启 collector；判据看日志 `[回合] 第 N 回合` + `无有效帧 Xs` 后再开新 session 且 ninja 换人，说明是同局断段。

## BS 节｜HP 表局部段扫描也不保证命中；HUD 改主机 PrintWindow（2026-12-15 19:2x）
- 进程重启后 `models/hp_tbl_off.json` 的 arena 相对偏移直接失效（pid 17961 条目在 pid 2021 上 miss）；不要用 `hp_true.find_cached(no_scan=False)` 全量扫。
- 2026-12-15 19:1x 在 pid=2021 战斗中试 `find_local_hint`（actor/pm/tf/ai/hp_inner 的 rw 段，1 fd open、146MB）→ grep 124238 仅 7 个假命中、两张真实表 0 命中。说明从“指针所在段找表”不是稳定布局；该路径默认关闭（`NRT_HP_LOCAL=0`），失败后不要扩段重试。
- 省 I/O 的替代：`runtime/hostshot.py` 走主机 `PrintWindow(RenderWindow, 2)`，30ms 一次抓全画面，不占模拟器/不走 adb；2Hz 采样 HUD 血条比 adb RAW(14MB,250ms) 轻两个数量级，已恢复实时 `hpsrc='hud'` 写行。
- 别把 `fastshot.py` 的 adb RAW 重新接到默认采集线程；它只留作手动探针。

## BT 节｜restype 不是硬体状态；硬体/保护先做可观测代理（2026-12-15 19:5x，m38461）
- 实测战斗期间 `restype`：self 恒 1，opp 恒 0（是阵营/侧标记，不是 protection/stun/硬体），不要把它当硬体状态喂模型。
- 正常对局/replay 拿不到官方 FighterState 实例；不要再在战斗中全内存找 protobuf/字段。硬体/受击/出招锁定候选代理：HP 下降事件、canmove、atk、atk/aid 连续拍数、墙角距离。
- 18 维代理已接入 `runtime/action_history.py`（action_dim 56→74）并显著提升固定 8-seed A/B（acc +4.68pp / bal +7.73pp）；`self_dead` 当前恒 0 因为 row.dead 未置 1，后续要查 dead 读取源或换字段。


### BU. 改 ACTION_DIM 常量时别丢掉旧模型兼容（2026-12-15 20:1x）
- 现象：`runtime/action_history.py` 的 ACTION_DIM 从 56→74→83 递增后，旧 56/74 维模型的 meta 会被误判为不兼容。
- 处理：显式保留 ACTION_DIM_V1=30 / V2=56 / V3=74 / ACTION_DIM=83；ai_worker.load_model 与 ui_server.model_info 都接受全部四档，from_row_full(dim=) 按旧档截断。
- 证据：旧备份 `.tmp/backup_selfcd_2012/ui_live35.pt` load_model 返回 in_dim=195, action_dim=74；新模型返回 in_dim=211, action_dim=83；LiveTracker.observe 输出 (211,) 正常。


### BV. 稀疏动作序列/衰减块在当前数据未过 2σ，不要当提升上线（2026-12-15 21:4x）
- 现象：38 维 [99:137]（上一不同动作类 one-hot + 最近使用衰减）8 seed 均值 acc +0.0059（2σ=0.0186）、bal +0.0178（2σ=0.0208），8/8 bal 正向但均值不足 2σ，判噪声内。
- 处理：不替换生产；`ACTION_DIM` 默认回退 99，保留 `ACTION_DIM_SEQ=137` 与 `_seq_vec/_seq_online` 供数据更多时复测；生产仍 227 维（action_feat_dim=99）。
- 教训：8/8 seed 同号不等于显著，必须按 |Δ|>2σ 判；后续优先补技能前后摇/起手窗口这类有明确信息量的时序特征。

### BW. 动作阶段/冷却变化 20 维在当前数据未过 2σ（2026-12-15 21:5x）
- 现象：20 维阶段块 8 seed acc +0.0055（2σ=0.0191）、bal +0.0080（2σ=0.0213），均噪声内。
- 处理：不上线、不重建；ACTION_DIM 默认回退 99，保留 V6=119 实验代码；生产仍 227 维。
- 教训：连续三组手工时序块（序列/阶段）均在 2σ 内，继续堆稀疏手工特征的收益已递减；优先找真实硬体状态或升级模型时序结构。

### BX. 8帧历史+Conv1d 时序模型当前数据也未过 2σ（2026-12-15 22:0x）
- 现象：TemporalNet（8帧×55序列，Conv1d编码）对比 MLP 基线：Δacc +0.0124（2σ=0.0253）、Δbal +0.0163（2σ=0.0322），点估计正向但噪声内（6/8、5/8 seeds）。
- 处理：不替换生产；`--seq-frames` 保留为默认关闭实验入口，生产仍 227 维 MLP。
- 教训：当前数据规模下继续加手工特征或小型时序模块难越过 2σ；优先扩数据/补真实硬体状态，避免为了上线而放宽判据。

## BY 节｜CD 面板“无真值”的两个底层坑（2026-12-15 22:50，m39042）
- 不要在战斗结束时继续写冻结行：静态链 `frame()` 仍 ok、`live_valid` 也 can pass，但 frame/pos/aid/cdo 全冻结；`END_QUIET` 只有 t_last_good 停止刷新才生效。已在 `runtime/live_collect.py` 加 `FRAME_FREEZE_SEC=2.0`（帧号 >2s 不前进就跳过、标 idle_frozen）。
- `live_guard.DAY_MB` 不能把正常 tick 小读算进 pid 累计总闸：20GB 上限在 10Hz 采集约 12h 就会把 `may_read(kind='tick')` 永久挡死，表现为 collector probe pms=false、CD 面板“无数据”。已改为 total-budget 只对 `kind != 'tick'`，tick 仍受窗口 TICK_MB/WIN_MB 限制。
- “文件还在增长 / HUD age 小”不等于数据新鲜：必须对比有意义签名（frame/rd/aid/pos/cdo）的最近变化时间；`runtime/hud_read.py::Tail.poll` 已用 `sig_t` 修正 age，冻结行 >1.5s 即判 stale。
- 已把污染会话 `live-20261215-223359*.jsonl`（4558 冻结行）与 `live-20261215-224624*.jsonl`（493/495 冻结行）移到 `.tmp/bad_frozen/`；下次重建训练集不会纳入它们。
- 实测：重启 collector/HUD 后当前 session 225052 正常 10Hz，HUD 数字与 cdo 对齐（如 替身 14 / 一技能 就绪）。

## BZ 节｜对局结束只靠 END_QUIET=25 会像“卡在录制中”（2026-12-15 23:0x，m39167）
 - 对局结束后静态链 clk-frozen，rebuild 连续失败；但 `_frame_frozen` 未在 rebuild 分支置位时 run 仍写 recording，用户会以为必须手动点「采集完毕」。已在 `runtime/live_collect.py` 的 `self.f is None` 与 `!ok` 分支先置 `_frame_frozen=True`，并把 run 状态切到 idle_frozen。
 - 只在「静默 >5s 且 rebuild_fail>=2」时提前收尾，保留 END_QUIET=25 防一次短暂失败把换人/VS 过场切成两段。实测退出回放后 ~14s 自动 close（静默 12.6s，fail 2 次），不再需要人工点停止。

## CA 节｜控制台两次训练 meta 的 val_acc 不能直接相减（2026-12-16 17:15）
- 现象：12-15 21:30 生产 8878 样本/245 组 val_acc=0.4941 / bal=0.4501；12-16 17:05 全量 14034 样本/382 组 val_acc=0.5347 / bal=0.5076，表面 +4.1pp/+5.8pp，很容易写成「新素材大涨」。
- 真因：`scripts/train_ui_model.py` 每次用 `RandomState(20261214+seed)` 对**当前全部组**重排取 15% 做 val；组数从 245 变 382 后验证组整体换血，两次分数不在同一把尺上。
- 正确做法：固定统一切分（本次用 `RandomState(20261215)` 取 57 val 组 / 1991 样本），旧素材训练臂只喂旧 245 组且剔除 val 组，全量臂喂旧+新，8 seeds 配对。结果真实增量是 val_acc +0.01450±0.00657（2σ=0.01315，8/8，边缘过线）、val_balacc +0.02453±0.01331（2σ=0.02662，8/8，严格未过线），不是 +4pp/+6pp。仅新素材训练反而更差（0.4455/0.4076）。
- 报告 `reports/VERIFY_newdata_20261216.md`；STATE §102。

## CB 节｜整局粗粒度质量标签（高/中/低）在当前 BC 上没有正收益（2026-12-17 16:50）
- 用每局结束血量差作整局质量代理，131 sessions 分三档（训练 105 局各 35 局），固定按 session 80/20 切 val（26 局 / 3531 样本），5 seeds×40ep：均匀 acc 0.49510±0.00533 / bal 0.44880±0.01193；按档权重 1.6/1.0/0.4 降为 0.49193 / 0.44159（Δacc 噪声内、Δbal −0.0072 噪声内）；剔除低质局降为 0.48728 / 0.43198（Δacc −0.00782 过 2σ，0/5 正向）。
- 结论：「好局多学、坏局少学」的整局权重法没有正向效果；整局标签只改同一局内所有帧的权重，不区分单帧决策好坏。别把「人工标高/中/低整局」当作提上限的首选；优先扩大对局量、做单决策级标签或改进观测。脚本 `.tmp/_quality_weight_exp.py`；STATE §103。
## CC 节｜自动质量预筛（剔垃圾局/坏帧）对 BC 指标无显著增益（2026-12-17 17:1x）
- 做法：`scripts/live_quality.py` 判 garbage（帧<20 或整局 hp_changes==0）→ 9 局全为 hp_static 木桩候选；bad_rows 取 `dead` 标志或任一方 hp<=0（含瞬时抖动 0）。`live_to_npz.py` 默认预筛，`--keep-bad` 回退。raw 17,860/488 组 → clean 16,732/477 组。
- 受控 A/B（`.tmp/_clean_ab.py`，固定组切分 73 val 组，统一在 2,385 干净 val 行，8 seeds×50ep）：acc 0.49397→0.49638（Δ +0.00241±0.01038，2σ 0.02077，4/8 正向），bal 0.46884→0.46504（Δ −0.00380±0.01806，2σ 0.03611）。两项均噪声内。
- 结论：坏样本仅占 6.3%（1,128/17,860）且主要落在静止类，预筛只是数据卫生、不指望提分；别把它当选素材/扩维级卖点。报告 `reports/VERDICT_quality_20261217.md`、STATE §104。

## CD 节｜技能命中代理与按键长按细标签：当前语料下信噪比/对齐不可靠（2026-12-17 17:1x）
- 技能命中代理（技能动作后 2 s 内同回合对手 hp 最低降幅，n=6,839）：50% 分位为 0；阈值 1000 命中 13.4%、5000 命中 13.2%、1e4 命中 12.8%。~86% 技能样本 2s 内看不到对手掉血，10 Hz 读帧抓不住命中，正例仅约 1~2 千条 → 不能当密集监督信号或加权依据。
- 侧车 `.input.jsonl`：122 个文件中 104 个含 act 事件、10 个无侧车（全为 12-13 会话）、17 个仅 meta 无 act；按最近 t 匹配 `|dt|<=0.6s` 覆盖 10,565/14,727=72%，lag 中位 ~195 ms。行内 `in` 字段 12-13 全无、12-14 起多数有；按段首对齐按键 run 仅 1,388/7,725 动作段匹配（普攻 423/2,591），因 `in` 只记当前按住的键、不区分触发键。→ 长按/短按细标签 ROI 低，先不做。
- npz `rewards` 全为 0，无回报通道；离线 RL / 带评价模仿需先补回报采集。脚本与数据 `.tmp/_sample_meta_probe.json`、`reports/live_quality.json`。

## CE 节｜离线 RL / 长按细标签 / DAgger 首轮：回报通道通了，但离线 RL 与长按加权都不涨 acc+bal（2026-12-17 18:05）
- 离线 RL（固定同切分、8 seeds）：AWR 用 return-to-go−V 加权 CE，acc +0.00919（过 2σ）但 **bal −0.01449（2σ=0.00856，显著变差）**——拿头部类换 acc，不是同时变好；加回类别权重 cw 后回到噪声内（Δacc −0.00048、Δbal +0.00075）；离线裁剪 PPO（GAE+KL）Δacc +0.00225（2σ 0.00804）、Δbal −0.00132（噪声内）。→ 固定轨迹离线 RL 不替换生产 ckpt；要真收益要么回报更密（每拍 shaped 而非仅回合结果），要么在线交互。
- 长按细标签（侧车 act dur≥0.5s 对齐 104 局、6,660 段；普攻长按 49.1%、二技能 10.6%）：段级长按加权 lp_w1.5/lp_w2.0 在固定切分 8 seeds 下 Δacc −0.00082/−0.00288、Δbal +0.00089/−0.00148 均噪声内 → **长按信息只做统计/分析，不当加权监督**。
- ⚠️ **泄漏教训**：把 long 标签直接作为输入特征拼进 state（lp_feat）会让 val acc 从 0.498 跳到 ~0.58~0.60（整整 +8~10pp）——那是把「目标动作的物理时长属性」喂给模型，属目标泄漏，不是特征有效；任何标签/侧车派生特征进 state 前必须先确认推理时可得。
- 硬观测 8 维（HARD）与受击命中加权均噪声内/变差（详见 STATE §105）；DAgger 仅完成记录/对齐接线与离线分歧评估，需实机采集后再谈增益。

## CF 节｜路线B 1008 维：反汇编重实现可冒烟，但拿 live 行填不出来，不能当官方标签（2026-12-17 22:1x）
- runtime/official_state.py v2 按 StateBuilderCasual::Build（0x76034）反汇编重写：build_state(rows)→(1,1008) float32，能喂 models/nn/pata_ai_ying_model.tflite；冒烟四头能出 argmax（ud0 lr0 fight5 v=-0.896）。详见 STATE §106。
- 已逐条核对：helper1 0x7897c = 52 floats（18 标量/bool + onehot7/4/5/5/5/4 + [u32(self+0x140)/100,0,0,0]）；ProcessSkill 0x796e8 = 41 floats；0x7a100 buff/element 每槽 19 floats × 20 槽；0x7b420 hit/be_hit 两段；0x7c5ac / 0x7c970 / 0x7cc3c 为 id/onehot 映射。
- 死路：live row 只有 35 维观测+HP+CD+orb+pos，没有 FighterState 的 +0x11c..+0x170 bool/枚举、buff 列表、hitbox、技能掩码、墙距/朝向；v2 用 0/近似填充 → 非零只有 102~117/1008，只是占位版。别把它的输出当官方 AI 标签或拿去算「路线B 蒸馏效果」；也别把 build_frame 的 104..167 全 0 当成官方真如此（§86 旧维度方程与本次 0x7a100 实测槽宽不符）。
- 要真对拍：实机进修炼宝典·模拟挑战（坐标见 STATE §86）抓官方 state buffer / 四头 logits，或采集补 FighterState 原始字段（docs/FIGHTER_STATE_SCHEMA.md）。



## CG 节｜新版新忍者 CD 毒值是 TSS 槽被写毒，不是缺表/采集器错位（2026-12-19 21:45）
- **别再归因于表缺或 rebuild**：`skillgroup_cd.json` 刷新只新增 29 条（90557/91557/90553 等），旧忍者 0 变更；90557 毒值（26230/92022/1333763222/7462…）出现在回合中途、aid=[4,6] 普通动作帧，日志无 rebuild/换回合 → 来自游戏内 TSS cd 槽本身。合法 total 最大 1,380，毒值最小 7,462。
- **修法**：`runtime/live_fast.py` / `runtime/cd_live.py` judge 层 `CD_MAX_FRAMES=1800` 钳制；历史 live 行里已写入的毒值仍在（`_flow_cd`/`_self_cd_vec`/`_cd_delta`/`obs_sub._one_side` 的 left/total 比值与 `fp_ninja` 指纹受污染），别拿未清洗的 .tmp 重建数据当最终口径。
- **控制台/UI 进程缓存**：`runtime/ui_server.py` 模块加载时读 `已加 `_NINJA_NAMES_MT` 按文件 mtime 自动重载名字表（2026-12-19 22:10 改），并已重启控制台（新 pid 32196，/api/health 200）；`/api/overview` 最新记录已显示 `漩涡鸣人·宇智波佐助 vs 旗木卡卡西宇智波带土[神威连结]`。

## CH 节｜新版忍者 CD 毒值真因 = TSS 槽内层 `inn` 被游戏重绑 + XOR `key` 每帧变（2026-12-19 22:05）
- **别再只做 total 钳制**：`CD_MAX_FRAMES=1800` 只是兜底。90557（旗木卡卡西宇智波带土[神威连结]）/90553 等新版忍者，SkillModel 的 TSS 槽（`sm+off -> sp -> inn`，off: d=0x198 / last=0x1c0 / cd=0x1c8）会被游戏重绑到新的 inner；旧 inner 释放后被复用，采集器缓存旧 `inn` 与旧 XOR `key`，之后每帧从旧地址解出毒值（26230/92022/1333763222…）。证据：`live-20261219-214124.jsonl` rd2 t90.57 起 90557 的 cdo 成组毒（377 行），t146.34 恢复；重建/换回合时无对应事件。
- **修法（已落地并实机验证）**：`runtime/cd_live.py` `CD.refresh_chains()` 每帧在 `CD.read()` 开头重走 `sm+off→sp→inn`，`meta_plan` 改为读 `inn+0x10/+0x14/+0x18/+0x1c`（lo/hi/key/idx），key 每帧现读；`runtime/live_fast.py` 每槽存 `sm_addr=sm+off`，`_frame_body` 轮1前 `_refresh_cd_inns(cds)`、轮1加读 `inn+0x18` 的 `ckey` 并用本帧 key 解密；诊断计数 `cd_inn_rebind`/`cd_key_chg`/`cd_last_rebind`。回归 `tests/test_cd_inn_refresh.py`（FakeRd 模拟 rebind + key 变）PASS，`py tests/run_all.py` 7/7 PASS。
- **实机验证**：重启采集器（POST /api/collector/stop → /start，pid 25804）后，`live-20261219-220338.jsonl`（22:03 起 5 回合 1,865 行，90557 作对手 3 回合 1,002 行）：毒值槽 **0**（旧代码的 214124 局 2,639 个、213506 局 1,079 个）；90557 rd2 skill1 `[573,600,0]→[4,600,0]` 104 拍单调递减 0 回跳、skill2 `[467,600,0]→[1,600,0]` 85 拍、scroll `[1050,1050,0]→[5,1050,0]`；not-ready 且 total=0 的行 0。
- **残留**：历史 live 行里已写入的毒值未清洗，`runtime/action_history.py` `_flow_cd`/`_self_cd_vec`/`_cd_delta`、`runtime/obs_sub.py` `_one_side`、`fp_ninja(row['cds'])` 对旧行仍会读到毒值；新采集的行干净。`runtime/cd_hud.py` 只 tail live 文件，自动显示干净行。
- **名称**：`models/skillgroup_cd.json`（21:18 刷新，records 21,178 / ninjas 3,587 / sha 1bb4587000852142，CHANGED 0 / ADDED 29）与 `models/ninja_names.json`（1367 条，补 90557/91557 → 旗木卡卡西宇智波带土[神威连结]）都已更新；`runtime/ui_server.py` 进程内 `_NINJA_NAMES` 是模块加载时缓存，刷新名字后需重启控制台进程（pid 35820，`runtime/ui_app.py`）才显示新名字。

## CI 节｜路线B：SendState/Inference 的外部 vector 不是 state_normalized（2026-12-19 23:5x）
- **别再指望从 per-agent payload 直接读 1008 维 state**：12-19 23:14–23:22 实抓 219 快照，payload (+8/+0x10 in, +0x20/+0x28 out) 全为 0 长度；它们是 SendState/Inference 接口的输入/输出缓冲（`0xdc410` 写 in 向量、`0xdc47c` 读 out 向量），与 StateBuilder 内部 state_normalized 无关。
- **旧 walker 读节点子指针用 +8/+0x10 是错的**：`0xdc410` 循环 `ldr x10,[x10,w11,uxtw #3]`（w11=cset），子指针在节点 +0/+8；key 在 +0x20；payload 指针在 +0x28。用错偏移会得到看似合理实则垃圾的节点，已在 `.tmp/_cap1008f.py` 修正。
- **state_normalized 很可能不是长期驻留的 float[1008]**：名字常量 0x4415c7 只被 0xd1c70 引用（函数 0xd1b40，由 0xd1448 调用），那段代码把名字写入 map<name,bytes>（node 0x58B，bytes 在 +0x38 vector）；是运行期构造 TFLite 输入 map 的路径，需在 ptr 非零窗口用 v6 watcher 抓运行时 map/engine 对象才能拿到值。
- **nrtread 单连接**：watcher 后台运行时第二客户端必超时；每次换探针先杀旧 watcher。

- **watcher 采样闸 bug（2026-12-20 00:0x）**：`if snap%12==0 or snap<4:` 且 snap 只在成功 dump 后 +1 → snap 到 4 后条件永不成立，整场只抓开头 4 帧；新脚本一律 `while alive: dump` 或在条件里用独立计数器（loop counter），别用 snap 自身做模。

- **v7 watcher 0 份快照（2026-12-20 00:15）**：v7 每 0.7s 用 `subprocess adb shell grep /proc/24802/maps` 取 base，但 adb shell uid=2000 读 `/proc/24802/maps` 返回 `Permission denied`（需 root；`su -c` 也没输出），`get_base()` 恒 None → 整场只打一行 start 日志、0 份快照。v8 `.tmp/_cap1008h.py` 不再起子进程：固定候选基址列表（首个 0x40003a400000）逐块 `nrtread.block_bin(base+0x50c618,8)` 找「像指针的值」定为 base，ptr 非零即 ALIVE，每 0.1s 一份（≤600 份），mgr 无效也记原始 obj。

## CJ 节｜训练轮数 epochs 配置的坑（2026-12-26）
- **控制台重训的 val_acc 与历史日志不可直接比**：`train_ui_model.py` 每次重训按组重切 15% val（`RandomState(20261214+seed)`），val 换血；比较必须固定切分多种子（本轮 `RandomState(20261226)`，116 组 / 3,809 样本）。
- **不要拉高 epochs**：本机 26,807 样本下 val_acc 在 K=45 见顶（0.5185），60 起单调下滑（K100 0.4876，K150 0.4813，K300 0.4749）；train_acc 到 100% 是过拟合（val_loss 1.54→5.0）。推荐 45（现有设置 50 可接受）；滑块 5–200 别拉满，设置页 5–300 同理。
- **10–20 epochs 欠拟合**：val_acc 只有 0.459–0.497，虽然 val_bal 反而高（稀有方向），是模型还不会分类时的假象，别被 bal 骗。
- **新素材边际收益在递减**：12-16 新批 +1.45pp（8/8，刚过 2σ）；12-18/19 新批 +1.80pp（8/8，未过）；12-21/24/25 新批 +0.61pp（7/8，未过，bal −0.33pp）。继续堆普通对局是低 ROI；瓶颈在信息不足/无评价信号，不在数据量。**单独喂最新素材显著差**（本轮 −7.2pp acc / −8.0pp bal，0/8；前几轮同样）。

## CK 节｜GitHub 敏感历史清理的坑（2026-12-26 19:40）
- **force push 重写 main 不够**：GitHub 缓存/仍按旧 SHA 可访问旧提交（本仓 `4622eab`、`f60e243` 在 force push 后仍 HTTP 200）。彻底清理需删除旧仓库或从根重建新仓库——本轮已把旧库改名 `Naruto-ai-legacy-20261226` 并把脱敏根提交推到全新 `Peaky-byte/Naruto-ai`；旧库仍含旧对象，必须删除后才能公开。
- **`gh repo delete` 需要 `delete_repo` scope**：当前 gh token scopes 没有该权限 → 403；`gh auth refresh` 的 device code 流程需要用户完成，不要以为强推干净就完事。
- **新建私有库后 GitHub 元数据短暂显示 size=0**（实际 refs/tree 可读、1,222 blobs）；以 `git ls-remote` / commit API 为准，别被即时 metadata 误导。
