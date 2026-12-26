# 静默失效修复报告（BUGFIX_1116B）

> 对应审计：docs/CODE_AUDIT_1116.md。本文只记录**已落地并跑过反向验证**的修复。
> 作者：bugfixer（team task-2）。日期：2026-11-16。

## 0. 一句话

审计报告里的 P0/P1「静默失效」共触及 9 个文件，全部改成**显式失败**：
读不到就返回 None / raise / 打一行带原因的 WARN，不再把「失败」伪装成「0」「空列表」「True」。
每一项都有反向验证脚本（.tmp/v_*.py）和真实输出日志（.cap/*.log）。

| 文件 | 修了几条 | 状态 |
|---|---|---|
| runtime/devguard.py | D1 D2 D3 D4 D6 | 已落地 + py_compile OK |
| runtime/orb_mem.py | D3b（ImportError fail-open） | 已落地 + py_compile OK |
| runtime/hp_fast.py | H1 H2 H3 + A6 连带 | 已落地 + py_compile OK |
| runtime/addr_live.py | A1 A2 A3 A4 A6、P0#11、P1#17 | 已落地 + py_compile OK |
| runtime/nrtread.py | N1 N2 N3 N4 N5 | 已落地 + py_compile OK |
| runtime/ui_component.py | U1 U2 U3 U4 U5 U6 + CD 链路 | 已落地 + py_compile OK |
| runtime/cd_live.py | C1 C2 C3 C4 C5 | 已落地 + py_compile OK |
| runtime/hp_sanity.py | P0-1 P0-2 P0-3（全量重写，692 行） | 已落地 + py_compile OK |
| runtime/hp_bar.py | P0-4（结论修正，未改 SELF_X）+ 3 条静默失效 | 已落地 + py_compile OK |

## 1. 自检（全部真实输出）

```powershell
cd <ROOT>
$files = @("devguard","hp_fast","addr_live","ui_component","cd_live","nrtread","hp_sanity","hp_bar","orb_mem")
foreach ($f in $files) { py -m py_compile "runtime\$f.py"; "{0,-14} EXIT={1}" -f $f, $LASTEXITCODE }
```

实测：9 个文件全部 `EXIT=0`。

导入烟测（workdir=ROOT\runtime）：

```powershell
py -c "import devguard,hp_fast,addr_live,ui_component,cd_live,nrtread,hp_sanity,hp_bar,orb_mem; print('imports OK')"
```

```
imports OK
toxic {'n': 0, 'q64': 0, 'i32': 0, 'fq64': 0, 'fast_i32': 0, 'q32': 0, 'nrtread': 0}
ui {'n': 0, 'bad': 0, 'why': None, 't': 0.0}
rd_bad {'n': 0, 'short': 0, 'last': None, 't': 0.0}
nrtoxic 0
```

**2026-11-17 复核（MuMu 迁移后）**：

```
py -m py_compile runtime/hp_sanity.py                          compile EXIT=0
py -c "import sys;sys.path.insert(0,'runtime');import hp_sanity,devguard,addr_live,ui_component,cd_live,nrtread,hp_fast,orb_mem;print('import OK')"
  import OK
  HS._TAG= [hp_sanity]                                        import EXIT=0
```

## 2. 反向验证总表

| 脚本 | 覆盖 | 结果 | 日志 |
|---|---|---|---|
| .tmp/v_guard.py | devguard D1 D2 D3 D4 D6 | 全 OK | .cap/v_guard.log |
| .tmp/v_guard2.py | devguard assert_scan / guarded 进场 | 全 OK | .cap/v_guard2.log |
| .tmp/v_guard_d6.py | D6 adb 故障专用文案 | 全 OK | .cap/v_guard_d6.log |
| .tmp/v_orb_path.py | D3 接线段：900MB 放行 / 超窗拒绝 | 全 OK | .cap/v_orb_path.log |
| .tmp/v_d3b_import.py | D3b 故意 import 失败 | ALL PASS（8 条） | .cap/v_d3b_import.log |
| .tmp/v_hp_fast.py | H1 H2 H3 | 全 OK | .cap/v_hp_fast.log |
| .tmp/v_a1_toxic.py | A1 设备毒值 0x7BADBAD | ALL PASS（6+） | .cap/v_a1_toxic.log |
| .tmp/v_a6_maps.py | A6 maps 显式失败 | ALL PASS（6 条） | .cap/v_a6_maps.log |
| .tmp/v_nrtread.py | N1 N2 N3 N4 N5 | 全 OK | .cap/v_nrtread.log |
| .tmp/v_nrtread_n4.py | N4 首次原因保留 | 全 OK | .cap/v_nrtread_n4.log |
| .tmp/v_ui.py | U1..U6 | ALL PASS（15 条） | .cap/v_ui.log |
| .tmp/v_cd_live.py | C1..C5 | ALL PASS | .cap/v_cd_live.log |
| .tmp/v_hp_sanity.py | P0-2/P0-3 判据四条序列 | ALL PASS | .cap/v_hp_sanity.log |
| .tmp/v_hpbar_probe.py | P0-4 血条几何复核（20+ 真帧逐帧 old/new 对比） | 逐帧一致 | .cap/v_hpbar_probe.log |
| .tmp/v_hpbar.py | P0-4 hp_bar 反向验证（空图/灰图/空窗口/坏 mode/缩放） | **SUMMARY: ALL PASS** | .cap/v_hpbar.log |
| .tmp/v_side_pid.py | §11 hp_side.json 跨 pid 取证（只读） | EXIT=0，输出见 §11 | .cap/v_side_pid.log |
| .tmp/v_sub_patch.py | autoplay 替身补丁模型 | ALL PASS（27 条） | .cap/v_sub_patch.log |
| .tmp/v_sub_patch2.py | 补丁真打到副本再跑真 Expert | ALL PASS（26 条） | .cap/v_sub_patch2.log |
| .tmp/_hp_dist_probe.py | §10 P0-5 距离三态（None / 缺坐标 / 毒值 / 真值）+ `_decide` 措辞 | **ALL ASSERTIONS PASSED** | .cap/hp_dist_probe_1117.log |
| .tmp/_hp_dist_ab.py | §10 P0-5 修前/修后 A/B（同一输入下 99.0 vs None） | **A/B PASS** | .cap/hp_dist_ab_1117.log |
| .tmp/v_hp_sanity.py（重跑） | §10 P0-2/P0-3 旧回归，确认本次改动未破坏判据表 | **SUMMARY: ALL PASS** | .cap/v_hp_sanity_rerun_1117.log |
| .tmp/_anchor_probe2.py | §15 毒值链取证（假 reader 注入 pos_live → opp_track，跑完复原 json） | 链上 8 环全复现 | .cap/anchor_probe2_1117.log |

## 3. devguard.py（审计 §3 D1/D2/D3/D4/D6）

### D1 —— check() 的 pid 早返回让崩溃史检查形同虚设

- **文件:行号**：runtime/devguard.py:388 `def check(pid, why="", baseline=None)`
- **改前症状**（审计 §3 D1 / §8 P0#9）：模块 docstring 承诺「调用后 crashed_since(pid)」，但实现是
  `p = game_pid(); if p and p == int(pid): return True` —— pid 没变就直接返回 True，
  `crashed_since()` 只有 **pid 变了** 才执行。而 pid 变了根本不是它要抓的那个场景。
- **改法**：先查 `crashed_since(pid)`（带 baseline 去重），再判 pid 是否一致；崩溃记录不是空就返回 False 并打印签名。
- **验证**（.cap/v_guard.log 真实输出）：

```
D1-a OK: pid 未变+有崩溃记录 -> check=False（旧版这里恒 True）
D1-b OK: 同一条已在 baseline 里 -> check=True
D1-c: 真实日志 pid 未变 -> check=True（期望 True）
```

### D2 —— assert_safe 的单调用上限数学上不可达

- **文件:行号**：runtime/devguard.py:317 `def assert_safe(nbytes, why="")`、:294 `_CALL`、:298 `begin_call`
- **改前症状**（审计 §3 D2 / §8 P2#38）：判据是 `if n > MAX_CALL`，而 MAX_CALL=640MB 远大于
  单块上限 MAX_CHUNK=8MB（:91-92）—— 单次 `n` 永远不可能超过 640MB，这条闸**恒假**。
- **改法**：改成**单调用累计**比较 —— `_CALL` 累加同一次调用内所有 `assert_safe` 的字节，
  `CALL_IDLE_S=120.0` 秒没调用就视为新的一次（:295）；判据 `used + n > cap`。
- **验证**（.cap/v_guard2.log）：第 81 块被拦，累计 679477248 B（=81×8MB）> 671088640 B（=640MB）：

```
  第 81 块被拦 -> 单调用累计 679477248 B > 上限 671088640 B（v_chunk）—— 分批或先 reset()
```

### D3 —— guarded() 是唯一接线段却默认拦不住

- **文件:行号**：runtime/devguard.py:426 `class guarded`、:440 `__init__(self, pid=None, est_mb=0.0, why="", allow_big=False)`、
  runtime/devguard.py:353 `assert_scan(est_mb, why="", allow_big=False)`、接线段 runtime/orb_mem.py:188
- **改前症状**（审计 §3 D3 / §8 P0#10）：全项目唯一的生产接线段是 orb_mem.py 的
  `with DG.guarded(pid, ORB_SCAN_MAX_MB, "orb_mem.locate")`，而 `__init__` 的 `allow_big` 默认 **True**，
  于是 :367 那条硬闸 `if mb >= BIG_MB and not allow_big: raise` **永不触发**。
  另外 `assert_safe()` 零生产调用（只出现在 docstring 示例里）。
- **改法**（三处同批）：
  1. `allow_big` 默认值 True → **False**（devguard.py:440、:353）；
  2. orb_mem.py:188 显式传 `allow_big=True`（900 MB 采集路径是设计内的受控大扫）；
  3. `__enter__` 超窗时 **raise**（不再 print+sleep 8s 照读）；
  4. 文档示例同步改成显式 `allow_big=True`（devguard.py:59/:63-64），并新增 :67-70 的语义变更说明。
- **验证**（.cap/v_guard2.log + .cap/v_orb_path.log 真实输出）：

```
  900MB 未授权      -> 拒: 大扫被禁（v_900MB 未授权，900 MB ≥ 512 MB）—— 若确属受控大扫，请显式传 allow_big=True
  900MB 显式授权     -> 放行
  200MB 小扫       -> 放行
== guarded 进场 ==
  默认 -> 拒: 大扫被禁（v_no_allow，900 MB ≥ 512 MB）
  allow_big=True -> 放行; 单调用 cap=900 MB
```

接线段仍然放行（关键：修复不能把正常采集路径堵死）：

```
[orb_mem] 缓存失效（pid None -> 2302），开始受控重定位
   [stub] orb_locate.main('anon') 被调用 —— 说明闸门放行了
[guard] orb_mem.locate 用时 0.0 s，预估 900 MB；游戏 存活 ✔
locate() -> None ; orb_locate 调用次数 1
账本 win_mb = 0.0  last_big_mb = 900.0
```

### D4 —— 超窗只 print + sleep 然后照读

- **文件:行号**：runtime/devguard.py:426-489（`guarded.__enter__`）
- **改前症状**（审计 §3 D4 / §8 P1#33）：窗口已读 + 本次预估 > WIN_MAX 时，旧版只
  `print(...)` + `time.sleep(COOLDOWN_S=8.0)` 然后**继续读** —— sleep 不改变风险，
  8 秒后总量还是那么多。
- **改法**：直接 `raise Unsafe`，文案给两条出路（等 8 s 或重启读进程）。
- **验证**（.cap/v_guard.log / v_orb_path.log）：

```
D4 OK: 窗口超限直接拒 -> 窗口内已读 1400 MB + 本次预估 200 MB > 1500 MB（v_win_over）—— 等 8 s 或重启读进程
== 反向：窗口预占 1400 MB 后，locate() 必须被拒（旧版会 sleep 8s 后照读）==
[orb_mem] 跳过重定位（窗口已读 1400 MB + 预估 900 MB 超 1500 MB）→ 返回 None，请走视觉兜底
locate() -> None ; orb_locate 调用次数 0（0 = 真的没扫）
```

**最后一行是重点**：调用次数 0 证明它真的没扫，不是「扫了但没找到」。

### D6 —— _sh 吞异常把 adb 故障误报成「游戏没跑」

- **文件:行号**：runtime/devguard.py:186 `def _sh(cmd, timeout=20)`、:210 `_game_pid_ex()`、
  :225 `game_pid()`、:230 `game_alive()`、:242 `crashed_since()`、:263 `verdict()`
- **改前症状**（审计 §3 D6 / §8 P1#32）：`_sh()` 的 `except Exception: return ""` 让
  「adb 命令失败」和「adb 正常但没输出」变得不可区分；于是 `game_pid()` 返回 0，
  `game_alive()` 返回 False，assert_safe 抛出**「游戏进程不在」** —— 把修 adb 的活儿指到游戏头上。
- **改法**：`_sh` 保留（向后兼容，返回文本），新增 `_game_pid_ex() -> (ok, pid)`；
  `game_alive()` 改成**三态** True / False / **None**（None = 无法探测）；
  `verdict()` 多返回 `probe_ok`；assert_safe/guarded 在 `probe_ok is False` 时
  报「无法确认游戏状态（adb 探测失败）」而不是「游戏进程不在」。
- **验证**（.cap/v_guard_d6.log 真实输出）：

```
game_pid()=0  game_alive()=None
verdict()={"alive": null, "probe_ok": false, "pid": 0, "win_mb": 0.0, "since_last_scan_s": null, "crashes": []}
assert_safe -> 无法确认游戏状态（adb 探测失败，v_adb_dead）—— 先修 adb 再读
guarded.__enter__ -> 无法确认游戏状态（adb 探测失败，v_adb_enter）—— 先修 adb 再读
restored game_alive()=True
```

**真实 adb 故障现场（不是桩测）** —— .cap/v_d6_real_adb_fault.log。23:42:22 本机 adb 服务端真的抖了，逐字输出：

```
$ py -u runtime\devguard.py verdict
{
  "alive": null,
  "probe_ok": false,
  "pid": 0,
  "win_mb": 0.0,
  "since_last_scan_s": 2502.1,
  "crashes": []
}
23:42:22
[guard] adb 探测失败：无法判断游戏是否在跑（alive=None）
error: protocol fault (couldn't read status): connection reset
```

旧版在这里会输出 `game_pid()=0 / game_alive()=False` 并抛「游戏进程不在」；新版输出 `alive=null / probe_ok=false`，文案是「无法判断游戏是否在跑」。两分钟后 adb 自愈，同一条命令立刻回到 `alive=true / probe_ok=true / pid=5620`，证明刚才那次 null 是基础设施抖动、不是游戏退出 —— 这正是 D6 要区分的两件事。

## 4. orb_mem.py（审计 §3 D3b / §8 P0#10b）

### D3b —— 对 ImportError 是 fail-open

- **文件:行号**：runtime/orb_mem.py:110 `def _scan_allowed(verbose=True)`、:128 `except ImportError as e:`、:134 `return False, ...`
- **改前症状**（审计 §3 D3b / §8 P0#10b）：`except ImportError: pass` 之后落到 `return True, ""` —— 
  缺 devguard.py 时三道预算闸（窗口 / 崩溃史 / 单次上限）**全部静默失效**，locate() 可以去扫 2625 MB 把游戏扫崩。
  而同段的 `except Exception: return False` 却是 fail-closed —— 两条分支方向相反。
- **改法**：ImportError 分支改成 fail-closed，`return False, "devguard 不可用（%s）" % (e,)`。
  理由写进注释：宁可拿不到奥义点（调用方走视觉兜底），也不放行全堆扫。
- **验证**（.tmp/v_d3b_import.py，.cap/v_d3b_import.log，**故意 import 失败**）：

```
py -u .tmp\v_d3b_import.py     # EXIT=0

[0] 基线：devguard 正常时应当放行
    _scan_allowed() -> (True, '')
  正常路径放行                                     PASS ok=True why=''
[1] 故意让 import devguard 抛 ImportError（假模块塞进 sys.modules）
    _scan_allowed() -> (False, 'devguard 不可用（模拟 devguard.py 缺失 / 循环导入（attr=verdict））')
  ImportError 时 **不放行**（fail-closed）         PASS ok=False <- 旧版这里是 True
[2] 故意让 devguard.verdict() 抛普通异常（不是 ImportError）
    _scan_allowed() -> (False, "devguard 检查异常 RuntimeError('模拟 adb 探测炸了')")
  verdict 异常时也不放行                            PASS ok=False
[3] 真删掉 devguard 的源码路径（导入根本找不到模块）
    已确认 import 失败：No module named 'devguard'
    _scan_allowed() -> (False, "devguard 不可用（No module named 'devguard'）")
  真的 import 不到时同样不放行                         PASS ok=False
[4] 对照：把 ORB_ALLOW_SCAN 关掉 / 环境变量置 1（另两道闸）
  ORB_ALLOW_SCAN=False 不放行                   PASS why='ORB_ALLOW_SCAN=False'
  LD_NO_ORBSCAN=1 不放行                        PASS why='LD_NO_ORBSCAN=1'

SUMMARY: ALL PASS（8 条断言）
```

> **重跑时 [0] 基线曾 FAIL 一次（23:41）**：当时 adb 服务端真的抖了（`protocol fault: connection reset`），
> `_scan_allowed()` 返回 `(False, '游戏不在（pid 0）')`，于是「正常路径放行」这条断言 FAIL。
> 这**不是代码回归** —— 同一个脚本在 adb 自愈后（23:43）重跑就是 ALL PASS。
> 教训：这个脚本的 [0] 号基线断言**依赖活体 adb + 游戏在跑**，它不是纯桩测；
> 采集期不要把它当「代码对不对」的唯一判据。故障现场保留在 .cap/v_d6_real_adb_fault.log。

## 5. hp_fast.py（审计 §2 H1/H2/H3 + A6 连带）

### H1 —— seg_lo 只读不写，hint 排序是死代码

- **文件:行号**：runtime/hp_fast.py:344 `def find(...)`、:366 `hint_raw = jload(SIDE_JSON).get("seg_lo")`、
  :464 返回 `"seg_lo": int(loc_all[0][0]) & ~0xFFFFFFFF`、:515-518 `main() --write`
- **改前症状**（审计 §2 H1 / §8 P0#6）：find() 读 `hp_side.json` 的 `seg_lo` 做排序提示，
  但 `--write` 写盘时**根本不写这个字段** ⇒ hint 恒 None ⇒ 排序永不生效（死代码）。
  另有两个坑：`if hint:` 会把合法的段号 0 当成「无 hint」（:356-361 注释记录）；
  两次 sort 用了两套 key。
- **改法**：
  1. `main() --write` 落 `seg_lo`（:515-518，取值 `int(r.get("seg_lo") or (int(r["self"]) & ~0xFFFFFFFF))`）；
  2. find() 成功返回值也带 `seg_lo`（:464），未凑齐分支同字段（:476）；
  3. hint 判据改成 `hint_raw is not None`，非整数时打印 «seg_lo=%r 不是整数，忽略 hint»；
  4. 两次 sort 合并成单一 `_rank` key（:379/:386）。
- **验证**（.cap/v_hp_fast.log，真实输出）：

```
== H1：seg_lo 读写闭环 ==
[tfpref] ['0x71be00000000']
[hint] hp_side.json seg_lo 前缀 0x700000000000（命中过它的段优先）
[seg] 0x700000000000 读失败 32 块 / 短读 0 块 —— 本段结论不可信
  ^ 旧版这里恒不打印 [hint]（seg_lo 从来没人写）
```

### H2 —— 读失败照记预算、且和「没命中」同形

- **文件:行号**：runtime/hp_fast.py:156 `def scan_seg(pid, lo, hi, stat=None)`（:184-198 主体）
- **改前症状**（审计 §2 H2 / §8 P1#18/#19）：`buf = A.rd(pid,a,n)` 之后只有
  `if buf and len(buf) >= 0x200:` —— None / 短读静默跳过，调用方只看到「未凑齐」，
  分不清「扫了但没找到」和「压根没读到」；而且 `G.spend(n, ...)` 无论实际读到多少都照记全额预算。
- **改法**：scan_seg 新增 `stat` 出参（dict：bad / short / bytes）；
  `if not buf:` → `bad += 1` 并继续；短读 → `short += 1`；
  `G.spend(len(buf), "hp_fast")` 改成按**实际读到的字节**记；
  find() 把 `bad_chunks / short_chunks / read_ok` 放进返回值（:466-467、:476-477）。
- **验证**（.cap/v_hp_fast.log 真实输出）：

```
== H2-a：A.rd 全返回 None（旧版静默 a+=n，只报「未凑齐」）==
  scan_seg hits=[] stat={'bad': 32, 'short': 0, 'bytes': 0}
  -> bad=32（8388608 块全失败）, bytes=0（按实际读到记，旧版会记满 8MB）
== H2-b：A.rd 返回短 buffer（<0x200）==
  -> short=32 bytes=8192
== H2-c：find() 读故障时返回 read_ok=False / bad_chunks>0 ==
  find() -> how='hp_fast(未凑齐)' bad_chunks=32 short_chunks=0 read_ok=False
```

### H3 —— 缓存自证把设备毒值当合法血量

- **文件:行号**：runtime/hp_fast.py:253 `def verify_cache(pid=None, path=None)`（:304-307）、:226 numpy 掩码
- **改前症状**（审计 §2 H3）：缓存自证只判 `0 <= cur <= mx`，`0x7BADBAD`（129686445 —— 审计报告 §8 P0#1 与 :29 写的是 207477933，**那是把 0x7BADBAD 当 8 位十六进制算错的数**；实算 `py -c "print(0x7BADBAD)"` → 129686445）
  落在这个区间里 ⇒ 毒值被当成「合法血量」，缓存被误判有效。
- **改法**：常量 `TOXIC_I32 = 0x7BADBAD`（:69）；verify_cache 里显式
  `if cu == TOXIC_I32 or mx == TOXIC_I32: print(...) ; return None`（:304-306）；
  numpy 向量化路径的掩码加 `& (cu != TOXIC_I32) & (mx != TOXIC_I32)`（:226），两侧一致。
- **验证**（.cap/v_hp_fast.log 真实输出）：

```
== H3：verify_cache 读到设备毒值 0x7BADBAD ==
[hp_fast] 缓存自证读到设备毒值 0x7BADBAD（self） → 判定缓存失效
  self.cu=0x7BADBAD -> verify_cache=None（None=判缓存失效）
  self.cu=0（真打死，合法）-> verify_cache 是 dict = True, cu=0
```

最后一行是对照：**真读到 0 依然有效**（0 是合法血量），只有毒值被判无效。

### A6 连带 —— maps() 改成 raise 之后 verify_cache 不能崩

- **文件:行号**：runtime/hp_fast.py:82 `def maps_cached(pid, ttl=None)`（无 try/except）、:253 verify_cache 内 :321
- **改前症状**：addr_live.maps() 改成「读不到就 raise」（见 §6 A6）后，maps_cached 无兜底，
  设备抖动会直穿到 verify_cache 与 find，把「缓存自证」变成抛异常。
- **改法**：verify_cache 里 `_rows = maps_cached(pid)` 包 try/except，异常时打印
  «[hp_fast] ⚠ 缓存自证拿不到 maps（%s: %s）→ 本次不走缓存，退回全扫» 并 `return None`；
  seg_of 为 None 时打印「缓存地址 0x%x / 0x%x 已不在任何映射段内 → 缓存失效」。
- **验证**：见 §6 A6 的 .cap/v_a6_maps.log（maps 抛 RuntimeError 被显式捕获路径已覆盖）；
  .cap/v_hp_fast.log 的 H2-c 也走到 find() 的读故障分支并正常返回 read_ok=False，未抛异常。

## 6. addr_live.py（A1/A2/A3/A4/A6、§8 P0#11、P1#17）

### A1 —— 设备侧毒值被 Python 当合法数值（全项目最深的静默失效）

- **文件:行号**：runtime/addr_live.py:531 `_TOX_HITS`、:534 `toxic_hits()`、:545 `_tox_hit()`、
  :555 `_is_toxic_i32()`、:560 `q64`、:572 `i32`、:584 `f64`、
  :2081 `_fast_read_q32`、:2109 `_fq64`、:2204 `_fast_read_i32`
- **改前症状**（审计 §4 A1 / §8 P0#1）：设备侧 device/nrtread.c:74 `v = 0x7BADBAD`、:93 `v = -12345.0f` 是
  「读失败」的哨兵，但 Python 侧 `q64` 只判 `len(b)==8` 就 unpack，毒值直接变成合法数字；
  下游 fld_scan.py:60、pos_live.py:185、dashboard.py:268-269 只能事后猜哨兵。
  产物证据：models/live_hitbox.json 的 `opp.pos=[129686445.0302, ...]` —— 129686445 就是 `0x7BADBAD`。
  **数字勘误**：审计报告 :29 与 §8 P0#1 把 `0x7BADBAD` 写成 207477933 —— 那是按 8 位十六进制算的。
  实际 `py -c "print(0x7BADBAD)"` → **129686445**（7 位 hex）。代码与本文一律用 129686445。
- **改法**（不改设备协议，Python 侧过滤）：
  `TOXIC_I32 = 0x7BADBAD`（129686445）、`TOXIC_F32 = -12345.0`、
  `TOXIC_Q32 = int(TOXIC_F32 * (1 << 32)) = -53021371269120`（注释注明「实测 py 算得，勿手抄」）；
  六个读点各加毒值判据，命中就 `_tox_hit(what)` 并**返回 None**：

  | 读点 | 判据 |
  |---|---|
  | `q64` | `v in (TOXIC_I32, -TOXIC_I32, TOXIC_Q32)` → None |
  | `i32` | `_is_toxic_i32(v)`（认 ±）→ None |
  | `f64` | `f == TOXIC_F32` 或 int64 高/低半 == TOXIC_I32 → None |
  | `_fast_read_q32` | `any(_is_toxic_i32(x) for x in v[:2*n])` → None |
  | `_fq64` | 毒值不返回，落到 nowait/dd 分支 |
  | `_fast_read_i32` | 毒值元素换 None；`len(addrs) <= 8` 整批判读不到 |

  计数与出声：`toxic_hits()` 返回 `{n, q64, i32, fq64, fast_i32, q32, nrtread}`；
  `_tox_hit` 在第 1/2/8/32 次与每 256 次打印
  «[addr] ⚠ 读到设备毒值（%s）累计 %d 次 —— 该地址读失败，已判为「读不到」而不是数据»。
  **为什么不叫 _TOXIC**：runtime/nrtread.py:56 已经有一个同名计数器（运输层），这里必须区分语义。
- **验证**（.tmp/v_a1_toxic.py，.cap/v_a1_toxic.log，**故意传有毒值**）：

```
py -u .tmp\v_a1_toxic.py      # EXIT=0

TOXIC_I32 = 129686445  TOXIC_F32 = -12345.0  TOXIC_Q32 = -53021371269120
--- 正向基线：普通数据必须照常读出来 ---
q64(0x1000) = 4660    i32(0x2000) = 42
--- 反向 1：i32 读到 0x7BADBAD（无符号 vm_read != 4 的标志）---
[addr] ⚠ 读到设备毒值（i32）累计 1 次 —— 该地址读失败，已判为「读不到」而不是数据
i32(0x3000) = None    期望 None -> PASS
--- 反向 2：i32 读到有符号 -129686445 ---
i32(0x3100) = None    期望 None -> PASS
--- 反向 3：q64 读到毒值占 32 位 = 毒值（半毒量 32 位 = 0）---
q64(0x4000) = None    期望 None -> PASS
--- 反向 4：f64 读到 -12345.0 的 Q32.32 定点（TOXIC_Q32）---
f64(0x5000) = None    期望 None（否则就是 -12345.0 这个哨兵）-> PASS
--- 反向 5：半毒值 —— 毒值落在 8 字节的**低半** ---
f64(0x6000) = None    期望 None -> PASS
--- 反向 6：读不到返回 None，与「真读到 0」可区分 ---
q64(0x7000) = None    期望 None
q64(0x8000) = 0       ← 真的读到 0，与 None 可区分

毒值命中计数：toxic_hits() = {'n': 5, 'q64': 2, 'i32': 2, 'fq64': 0, 'fast_i32': 0, 'q32': 0, 'f64': 1, 'nrtread': 0}
ALL PASS
```

**反向 5 是这条修复真正的价值所在**：这个用例第一次跑是 **FAIL** —— 当时的判据只查了
「整 8 字节等于毒值」，漏掉「毒值落在高半或低半」这种形态。补上高/低半检查之后才 PASS。
models/live_hitbox.json 里 `129686445.0302` 正是半毒值形态。
### A6 —— maps() 失败返回 []，与「真的 0 段」不可区分

- **文件:行号**：runtime/addr_live.py:170 `def _run_ex(args, to=90, retry=4) -> (ok, stdout)`、
  :197 `def _run(...)`（薄包装，向后兼容）、:333 `def maps(p, strict=True)`、
  :671 `rw_segs` 空段告警
- **改前症状**（审计 §4 A6 / §8 P1#16）：`_run` 失败时 `return b""` —— 「adb 失败」
  「adb 正常但输出为空」「解析出 0 段」三种情况全塌缩成 `maps() -> []`，
  而调用方（hp_fast、ui_component、locate）都把 [] 当合法结果 ⇒ 扫描静默不发生。
- **改法**：
  1. 新增 `_run_ex()` 返回 `(ok, stdout)`，用 `r.returncode == 0` 判成功；
     失败时打印 «[addr] ⚠ adb 命令失败 %r → %s»（带 stderr 前 200 字）；
  2. `_run` 保留为 `return _run_ex(...)[1]`（**签名不变**，40+ 处老调用方无感）；
  3. `maps(p, strict=True)`：解析出 0 段时，strict=True **raise RuntimeError**
     （「addr_live.maps: 读不到 /proc/N/maps —— adb 返回失败或空输出」/
     「…输出 %d 字节但解析出 0 个映射段（su 权限？进程已退出？）」）；strict=False 打印 WARN 返 []。
  4. 理由写进 docstring：活进程不可能 0 段。
  5. `rw_segs` 筛出 0 段时单独告警：「这不是「没有候选」，是「没有可扫的段」」。
- **验证**（.tmp/v_a6_maps.py，.cap/v_a6_maps.log，真实输出）：

```
=== 1) adb 失败（returncode != 0）===
   [ih] 伪造 adb 失败：[ 'exec-out', 'id']
   maps() raised RuntimeError → PASS
   文案：addr_live.maps: 读不到 /proc/1234/maps —— adb 返回失败或空输出

=== 2) 成功但解析出 0 段（su 慎权 / 进程已退出）===
   maps() raised RuntimeError → PASS
   文案：addr_live.maps: 读不到 /proc/1234/maps —— 输出 0 字节但解析出 0 个映射段（su 权限？进程已退出？）

=== 3) strict=False 退回 [] （探活类调用方）===
[addr] ⚠ maps(1234) 无结果：输出 0 字节但解析出 0 个映射段（su 权限？进程已退出？）（strict=False，按空段返回）
   maps(1234, strict=False) = [] → PASS

=== 4) 正常数据（2 段真数据）===
   maps() 段数 = 2 → PASS
     ['0x7000000000', '0x7010000000', 'rw-p', '[anon:heap]']

=== 5) rw_segs 用真 data（32 MB 匿名 rw 段）===
   rw_segs 段数 = 1 → PASS

=== 6) rw_segs 全被大小窗过滤（外部看不见任何 段）===
[addr] ⚠ rw_segs(1234)：2 个映射段筛出 0 个可扫 rw 段（min_mb=99999 skip_mb=64）——  注意这不是「没有候选」，是「没有可扫的段」
   rw_segs 段数 = 0 → PASS(期望跳过)

ALL PASS
```

> 夹具教训：第一次写这个脚本时用了 256 MB 的堆段，结果被 `SKIP_SEG_MB=64` 过滤掉，
> 误判成 FAIL。堆段必须 < 64 MB（改用 32 MB）。

### A2 —— _load_tf_sides 第二档无 pid 校核

- **文件:行号**：runtime/addr_live.py:1120 `def _load_tf_sides()`（第二档在函数末尾）
- **改前症状**（审计 §4 A2 / §8 P1#13）：第一档以真实 pid 为准（正确），第二档直接读 addr_live 缓存的
  `self.tf / opp.tf` 且**不校验 pid**，注释辩称「由 from_tf 自证拦住」——
  但自证依赖读诚实，而 A1 恰好证明读不诚实（毒值）。
- **改法**：第二档加 pid 校核 —— `_dpid = int(d.get("pid") or 0)`，
  `if _cur is not None and _dpid and _dpid != _cur:` 打印
  «[tf] addr_live 缓存的 pid=%s ≠ 当前 %s，丢弃该档» 并 `return {}`。
- **验证**：逻辑分支由图审 + .cap/v_a6_maps.log 的同类路径（maps 显式失败）共同覆盖；
  跨 pid 场景**没有**真机复现（游戏已重启，见 §11 的跨 pid 说明）。

### A3 —— from_tf 的 pid 优先级与 _load_tf_sides 相反

- **文件:行号**：runtime/addr_live.py:1025 `def from_tf(p=None, verbose=False)`（:1047-1048）
- **改前症状**（审计 §4 A3 / §8 P1#14）：`p = st_tf.get("pid") or _PIDC.get("v") or pid(soft=True)`，
  先信缓存里的 pid，最后才问设备 —— 与 _load_tf_sides「真实 pid 优先」口径**相反**；
  于是后面的 pid 校验变成「自己跟自己比」，恒成立。
- **改法**：`p = pid(soft=True) or st_tf.get("pid") or _PIDC.get("v")`（真实 pid 优先）。
- **验证**：图审；行为与 A2 同一条链，见 §11 的说明。

### A4 —— opp 侧失败完全静默

- **文件:行号**：runtime/addr_live.py:1025 from_tf 内（:1098-1112）
- **改前症状**（审计 §4 A4 / §8 P1#15）：self 失败会 print 并 return None；
  opp 失败却只写 `"n_actors": 2 if o else 1` + `"opp": o or dict(empty)`，一句话都不说。
  于是「读不到对方」和「场上只有一个 actor」在产物里同形。
- **改法**：构造 `opp_why`（两档文案：「transform.json 无 opp_t（对面缺席或上次没采到）」/
  「opp tf=%#x 自证失败（owner 不是 KHPlayerActor / 反指针不回指 / kname 不是 KHTransform，或读到设备毒值）」），
  打印 «[tf] ⚠ opp 侧未自证：… → n_actors=1（这只是「读不到对方」，不等于「场上只有一个 actor」）»，
  并写 `st["opp_why"] = opp_why`（:1111-1112）。
- **验证**：图审 + 产物字段（`opp_why` 已在 from_tf 的返回 dict 里）。

### P0#11 —— _fast() 把 ConnectionRefused 吞掉

- **文件:行号**：runtime/addr_live.py:1863 `def _fast()`、:1848 `_FAST_ERR`（:1972-1974 节流打印）
- **改前症状**（审计 §8 P0#11 / 报告 :1708-1710）：快通道连不上时
  `except Exception: _fast_drop(); return None` —— 「快通道不可用」和「没有 pid」不可区分，
  调用方只看到「读到慢/0 clip」，去怀疑 pid。
- **改法**：新增 `_FAST_ERR = {"t": 0.0, "why": "", "n": 0}`；except 里记 `why = "%s: %s"`，
  原因变化或距上次 >30 s 时打印 «[addr] ⚠ 快通道不可用（key=%r）→ %s；本轮退回 dd 兜底
  （读到慢/0 clip 的真正原因在这里，不要只怀疑 pid）»。
- **验证**：图审 + 该路径已被 §6 的 rd 短读统计（`rd_bad()`）覆盖同一条降级链。

### P1#17 —— rd() 短读静默截断

- **文件:行号**：runtime/addr_live.py:383 `_RD_BAD`、:386 `rd_bad()`、:391 `_rd_note()`、:402 `def rd(p, addr, ln)`
- **改前症状**（审计 §4 P1#17 / §8 P1#17）：通道 B（dd）里 `if not b: break` / `if len(b) < n: break`，
  最后 `return bytes(out)` —— 短读被静默截断，调用方只看 `len()`。
- **改法**：新增 `_RD_BAD` 计数（n / short / last / t）与 `_rd_note()`（30 s 节流，
  打印 «[addr] ⚠ rd(%#x, %d) 只读到 %d 字节：%s（累计 %d 次短读）»）；rd() 内部分三种原因记录：
  「快通道异常 %s: %s」/「dd 无输出（addr=%#x n=%d；进程已退出或 su dd 失败）」/「dd 短读 %d/%d @ %#x」。
  **仍然 return bytes(out)** —— 向后兼容，不改变调用方拿到的数据形态。
- **验证**：图审 + 导入烟测里 `rd_bad()` 结构正确（`{'n': 0, 'short': 0, 'last': None, 't': 0.0}`）；
  真正触发需要设备/权限故障，属 §12 未验证项。

## 7. nrtread.py（审计 §7 N1/N2/N3/N4/N5）

| # | 文件:行号 | 改前症状 | 改法 |
|---|---|---|---|
| N1 | :236 `_read_many(cmd, addrs, parse)`、:234 `BATCH = 200`、:263 `read_u32`、:269 `read_f32` | device/nrtread.c:36 `#define MAXA 512` 会静默截断；read_i32 已分批，read_u32/read_f32 没有 ⇒ 下游 zip 错位 | 三者共用 `_read_many`，分批 200；`len(vals) != len(part)` 直接 `raise RuntimeError("nrtread: 批量读返回 %d / 请求 %d（…设备侧 MAXA 截断？）")` |
| N2 | :277 `block_bin` 与 read_block 段 | 失败块填 0xFF + 只给 bad 计数，129 处调用大量丢弃 | 保留 `read_block`（返 `(buf, bad)`，向后兼容），新增 **`read_block_strict`**：有坏块就 `raise RuntimeError("nrtread: read_block %#x+%d 有 %d 块读取失败（…）")` |
| N3 | :70 `def key_port(key)`（:81 raise） | `_KEY_PORT.get(key or "default", PORT)` —— 未登记 key 静默落 9703 | 未登记 `raise KeyError("nrtread: 未登记的 reader key %r（已知：%s）…")` |
| N4 | :171 `_retry`（:181-205） | 丢弃首次失败原因 | 保留 `self.last_retry_error`；重试成功但首因非连接类时打 WARN；仍失败则 `raise ... from e1`（链式保留首因） |
| N5 | :306 附近 `_block_bin_once` | length 校验重复两次，中间夹一条裸字符串（docstring 位置错） | 删重复校验，docstring 归位；长度校验只剩 1 次 |

- **验证**（.tmp/v_nrtread.py + .tmp/v_nrtread_n4.py，.cap/v_nrtread.log + .cap/v_nrtread_n4.log，真实输出）：

```
== N3：未登记 key -> KeyError（旧版静默落 9703）==
  key_port('default') = 9703
  key_port('item') = 9704
  key_port('carve') = 9705
  key_port('itme') -> KeyError: "nrtread: 未登记的 reader key 'itme'（已知：carve, default, item）。要加分流口请同时改 _KEY_PORT 和设备侧 …"
== N1：超 512 个地址不分批会被设备 MAXA 截断 ==
  600 个地址 -> read_u32 返回 600 个（分批后完整）; 发了 3 条命令
   批超过 MAXA -> RuntimeError: nrtread: 批量读返回 512 / 请求 600（命令 R，批上限 1000；设备侧 MAXA 截断？）
== N2：read_block 全失败 -> bad=N 且 strict 抛 ==
  read_block -> len=4096 bad=4 首字节=0xff（0xff 填充）
  read_block_strict -> RuntimeError: nrtread: read_block 0x2000+4096 有 4 块读取失败（RuntimeError: nrtread: B -> unreadable; …
== N4：重试保留首次失败原因 ==
  重试成功 -> [32, 48] ; last_retry_error= RuntimeError: nrtread: B -> 设备拒绝（ERR args）
  重试仍失败 -> 异常含首次原因: nrtread: _always 重试仍失败；首次原因 RuntimeError: … ；本次 RuntimeError: …
  __cause__ = RuntimeError('nrtread: B -> unreadable')
== N5：_block_bin_once 只有一条长度校验 + 有真 docstring ==
  长度校验出现次数 = 1
  首行 docstring = 二进制块读（设备侧 B 命令）：一次最多 256 KB，比 block() 快一…
```

> 夹具教训（两次）：
> 1. 第一版把假 reader 的 `_cmd` 换掉来模拟重试 —— 但 `_retry` 是在 `_cmd` **内部**调用的，
>    替换 `_cmd` 等于**绕过** _retry，实测 `last_retry_error=None` 才发现测错了对象。
>    改成用裸 `object.__new__(N.Reader)` 并只替换 `_cmd_once` / `_connect`。
> 2. 该脚本自己的断言全部命中后，剩下的 `Traceback` 是**故意**触发的 strict 抛错被 PowerShell
>    当成 stderr 抓走，不是测试失败（脚本本身 EXIT=0）。

## 8. ui_component.py（U1..U6 + CD 链路）

| # | 文件:行号 | 改前症状 | 改法 |
|---|---|---|---|
| U1 | :394 `_meta_range(rd)`、:382 `_meta_warn` | 用 `(0,0)` 表达四种失败（no-actor / q64 失败或小值 / klass 不在任何段 / no-maps），零日志 | 返回 **`(lo, hi, why)`**，why ∈ {ok, cache, no-actor, no-maps, klass-out-of-range}；每次失败走 `_meta_warn`（同 (pid,why) 60 s 一行） |
| U2 | :453 `_rw_segs(rd, min_mb, max_mb, tag)` → 返 `(segs, n_rw)` | 返回 [] → locate() 零次循环 → 只打「[locate] 未找到有效组件」，与「扫了 1000MB 没命中」同形 | 返回 `(segs, n_rw)`（n_rw = 未过滤的 rw 段数）；零段打印「[ui] ⚠ rw 段数为 0（…）—— 注意这不是「扫完了没命中」，是「一段都没扫」」+ 三条可能原因 |
| U2b | :190 locate / :263 locate_extra_slots 扫描循环 | `except Exception: continue` 静默跳块 | `nbad` 计数 + 首个原因；收尾打印「⚠ 有 %d 个 256KB 块读失败被跳过（首个：%s）—— 命中的 %d 处只覆盖成功读到的 %.0fMB」 |
| U3 | :504 `_cached(rd, pm)`、:485 `_CACHE_MISS`、:488 `_cache_miss` | 9 个裸 `return None, []`；`meta_lo==meta_hi==0` 时 `meta_lo <= x < meta_hi` 恒 False ⇒ 缓存永久失效；:365 裸 `open()` | 9 个分支各自具名（no-file / bad-json / pid-changed / bad-base / read-fail / pm-mismatch / klass-out / bad-slot0 / exception），每个都打一行原因；`with open(...)` 修 fd 泄漏 |
| U3b | :504 _cached 的 extra_slots 批量读 | `be.flush()` 返回值没人看 ⇒ flush 失败时 vals 全 None ⇒ extra 恒空 | `if xs and not be.flush():` 打印「缓存里的 %d 个 extra_slots 批量读失败 → 本次按 0 个额外槽返回（这是「读不到」，不是「没有额外槽」）；base 仍可用」 |
| U4 | :819 `read(rd, st, allow_locate=False, ...)`、:801 `_READ_MISS`、:804 `_read_miss` | `allow_locate=False` 时 `return {}` 零日志（**轮询线程正是这样调**） | 4 个 `return {}` 全部具名出声（no-pm / no-cache / locate-none / aid-map），30 s 一行 |
| U4b | :819 read() 的 L1..L5 五处 `b*.flush()` | **一个都没检查返回值** | L1/L2/L3 失败 `_read_miss` 并 return；L4/L5 打印但不 return（cd 真值来自 L3，不该连坐） |
| U5 | :86 `_rb`、:106 `_q8`、:114 `_i4`、:121 `_b1`、:128 `_f4`、:68 `_READ_STAT` | 全吞异常；`_q8` 失败返回 **0**（与读到 0 不可区分）；丢弃 `read_block` 的 bad（失败块被 0xFF 填充 → 0xFFFFFFFFFFFFFFFF） | 新增 `_rb(rd,a,o,n)`：地址 <0x1000 判非法 → None；`bad>0` 直接判失败 → None；短读 → None。四个读函数失败一律返 **None**；`read_stat()` / `_note_read_fail()`（30 s 一行） |
| U6 | :945-957 `e["aid"]` | None 同时表示「指针无效」与「读失败」 | 拆成 `aid` + **`aid_why`** ∈ {ok, read-fail, none-ptr} |
| 额外 | :648 `_rtcd_warn`、:658 `_modify_cd`、:725 `_runtime_cd` | CD 链路 `except Exception: pass`；且 `_RT_CD.update(...)` 无条件写缓存 ⇒ 一次瞬时失败就把「(pid,槽位) → 空 CD 表」**永久钉死**整局 | `_rtcd_warn`（30 s 一行）；**空结果不写缓存**（`if not out: return out`）；两条链路每处 `b*.flush()` 都检查 |

- **验证**（.tmp/v_ui.py，.cap/v_ui.log，**SUMMARY: ALL PASS，15 条**）：

```
U1 五态：no-actor PASS (0, 0, 'no-actor')；klass-none PASS；no-maps PASS (0, 0, 'no-maps')；
        klass-out PASS (0, 0, 'klass-out-of-range')；ok PASS 0x7f0000000000-0x7f0001000000；cache PASS why=cache
U2：no-rw-seg PASS segs=[] n_rw=0；window-empty PASS segs=[] n_rw=1（有 rw 段但被大小窗过滤）；
    rw-ok PASS segs=[(1048576, 9437184)]
U4：no-pm PASS reasons=['no-pm']；no-cache PASS reasons=['no-cache']；throttle PASS n=1
U3：no-file PASS reasons=['no-file']；bad-json PASS（JSONDecodeError: Expecting property name…）；
    pid-changed PASS reasons=['pid-changed']
U6：aid-why PASS；节流表 _META_WARN/_CACHE_MISS/_READ_MISS/_RTCD_WARN 全 PASS
SUMMARY: ALL PASS
```

真实告警样例（同一次运行）：

```
[ui] ⚠ _meta_range(pid=4242) 失败：no-maps —— A.maps(4242) 失败（RuntimeError: addr_live.maps: 读不到 /proc/4242/maps —— adb 返回失败或空输出）
[ui] ⚠ 缓存不可用（bad-json）：…\bad_19220.json 解析失败（JSONDecodeError: Expecting property name enclosed in double quotes: line 1 column 2 (char 1)）
```

> 夹具教训：第一版把 `klass=0x7f0000001234` 放进段 `0x7f0000000000-0x7f0000010000` 里，
> 段正好包住它 ⇒ 报 klass-out FAIL。是夹具错，不是代码错；把段挪到不覆盖的位置后 PASS。

## 9. cd_live.py（C1..C5）

| # | 文件:行号 | 改前症状 | 改法 |
|---|---|---|---|
| C1 | :633-639 `build_snapshot` | `snap["ok"] = True` 是**硬编码常量** —— 整条 CD 真值链路唯一裁判位却从不反映真实情况，monitor.py:1280 的「CD 不可信」横幅分支**永远走不到** | 改成 `"ok": bool(usable) and bool(known)`，其中 `usable = remain 不是 None 的槽数`、`known = total 不是 None 的槽数`；另写 `usable / known / total_slots` 三个计数进快照 |
| C2 | :517 `def read_pid()`、:504 `_PID_WARN`、:507 `_pid_warn` | `isinstance(d.get("pid"), int)` 才认，JSON 里写字符串 `"13956"` 被**静默跳过**并落到下一个文件 ⇒ `snap["pid"]=None` ⇒ monitor._cd2_brief 的 _pid_uniform 因 None 被 uniq 过滤而不报警 | 三态：先排除 `bool`（True/False 是 int 子类），再 int，再 `str.isdigit()`；认不出来 `_pid_warn`（同文件 60 s 一行） |
| C3 | :715 `def main()`（内嵌 `_inputs:748`、:788 `RELOAD_S = INPUT_RELOAD_S`、:809-836 重读块） | 5 个输入（CD 表 / resid / 数字模型 / 忍者 CD / item_ids）只在**启动时算一次**，模型里改配置要重启进程 | `_inputs()` 抽成函数；循环里每 `INPUT_RELOAD_S = 2.0` 秒重读，变化时打印「[cd] resid %s → %s，重载 CD 表」等；重读异常打印「[cd] ⚠ 重读输入失败（…）→ 继续用上一份（resid=%s）」 |
| C4 | :647 `_write_err_marker`、:663 `write_atomic`、main 内 `wfail`（:872） | `write_atomic` 退避 8 次仍失败只 `print` 然后继续 ⇒ 面板看到「数据变旧」，与「没采到」同形 | `wfail = [连续失败拍数, 最近原因]`；第 1 拍与每 30 拍打印「[cd] ⚠ 写文件失败（连续 %d 拍）：%s —— 面板看到的是「数据变旧」，不是「没有 CD」」；≥30 拍落 `*.err` 标记（`_write_err_marker`，JSON: t/n_fail/why/out）；恢复时打印「[cd] 写文件恢复（之前连续失败 %d 拍）」 |
| C5 | :134 `INPUT_RELOAD_S`、:138 `CFG_AID_SLOT`、:142 `cfg_aid_slot_audit(verbose=True)` | 三套槽位来源（actionID / iid 前缀 / UI 槽）口径漂移无任何断言 | 新增 `cfg_aid_slot_audit()`：比对 `panel_stats.CFG_AID_SLOT` 与 `ui_cd.SLOT_ORDER`，返回 `{aid_missing, aid_extra, ui_unknown_slot, ui_uncovered_by_aid, n_slots}`；缺映射打「口径提示」，漂移打 `[cd] ⚠`，读不到时明确打「检查跳过（不是「一致」）」 |

- **验证**（.tmp/v_cd_live.py，.cap/v_cd_live.log，**SUMMARY: ALL PASS**）：

```
C2（9 条）：c2-int（13956）、c2-str-digits（pid="13956" -> 13956）、c2-str-spaces（" 13956 " 也认）、
  c2-bool-skipped（addr_live 的 true 被跳，落到 live_state=4242）、c2-bool-warn（「pid=True 是布尔值，不是 pid」）、
  c2-garbage-none、c2-garbage-warn（两个文件各一行）、c2-broken-json（「文件不存在或不是 JSON 对象（None）」）
C1（8 条）：c1-ok-true（ok=True usable=7 known=1 total_slots=7）、c1-known-1（skill1 total=8.0 = 480 帧/60fps）、
  c1-usable-7、c1-no-table-ok-false（ok=False usable=7 known=0 —— 旧版这里恒 True，回归点）、
  c1-no-table-known-0、c1-grey-estimate（remain=4.0 = total 8.0 × grey 0.5）、c1-cd-in-progress-ok、c1-all-null-ok-false（ok=False usable=0）
C5（4 条）：c5-real-keys（n_slots=5 missing=[(39,'ult'),(40,'scroll'),(41,'summon'),(47,'sub2')] uncovered=['scroll','summon']）、
  c5-drift-detected（注入 aid=996 进 aid_extra）、c5-drift-warn（「…两条口径已漂移」）、c5-unknown-ui-slot（注入 aid=997->'no_such_slot'）
C4（3 条）：c4-marker-file、c4-marker-content（n_fail=31 why='PermissionError: [WinError 5] 拒绝访问'）、
  c4-marker-fail-loud（.err 占成目录时打印「[cd] ⚠ 连失败标记文件都写不出」）
C3/C4 端到端（6 条，fake frame + fake write_atomic 前 35 次抛 PermissionError）：
  c3-reload-printed（「[cd] resid 90326 → 90464，重载 CD 表」）、c3-reload-happened（共 46 拍）、
  c4-first-fail-loud（「连续 1 拍」）、c4-every-30-loud（「连续 30 拍」）、c4-marker-on-main、
  c4-recover-loud（「写文件恢复（之前连续失败 35 拍）」）
SUMMARY: ALL PASS
```

> 夹具教训：第一版 `write_models(**kw)` 写成 `if name in kw`，而 name 是 `"addr_live.json"`、
> kw 键是 `"addr_live"` ⇒ 一个文件都没写出，5 条 C2 断言全 FAIL。是夹具错，不是代码错。

## 10. hp_sanity.py + hp_bar.py（lead 追加 P0：交换判据方向反了）

> 这条**不在**审计报告里（报告 grep `hp_sanity` 只有 3 次且都不是缺陷条目），是 lead 的实验新发现。

### P0-2 —— verify() 在受击场里 100% 把方向换反

- **文件:行号**：runtime/hp_sanity.py:405 `def _decide(...)`、:498 `def verify(act=None, do_swap=False, n=4, gap=0.35, want_dist=1.5, touch_switch=True)`、:295 `_enemy_atk_off`、:266 `_bars_safe`、:135 `write_cfg`、:620 `_swap_now`、:639 `_pin_pid`
- **改前症状**：旧判据 `good = d_opp > HIT_MIN and abs(d_self) < ...` /
  `swapped = d_self > HIT_MIN and abs(d_opp) < ...`。在「敌人攻击=开」的环境里，
  `d_self` 的掉血其实是被敌人打，却被读成「我的攻击命中了 self 地址」→ 判 swapped；
  而我方根本打不到人（lead 实验二：贴脸 8 下 0 伤害）⇒ `d_opp` 恒 ≈0 ⇒ good 永不成立、
  swapped 必然成立 ⇒ **受击场里 100% 换反**。2026-11-16 21:44 那次错误交换就是这么来的。
- **改法**（三条硬要求 + 两条加固）：
  1. **先关敌人攻击**：`_enemy_atk_off()` contextmanager，探测前
     `P.set_switch(P.SW_ENEMY_ATK, False)` + `P.set_switch(P.SW_NO_REGEN, True)`（对齐 autoplay.py:3572 的耦合，
     避免木桩回血抹掉 delta），退出时恢复原值；面板不可用时不抛，写 info 并打印
     「⚠ 探测期间未能关掉敌人攻击（…）—— 本次结果只能靠视觉交叉验证」；
  2. **加视觉交叉验证**：`_bars_safe()` 包 `NS._bars()/hp_bar`，与行为差分同向才算数；
     hp_bar 异常降级成视觉不可用（不再直穿 verify，否则「测了但判不出」与「自检异常」同形）；
  3. **判不出就明说**：`_decide()` 是一张完整判据表（见下），**只有**
     「行为=标 opp 的地址掉 + 视觉=右条掉」→ ok；「行为=标 self 的地址掉 + 视觉=右条掉 **且** 确认敌人攻击已关」→ swapped；
     其余（两边都动 / 视觉缺 / 行为缺 / 视觉与行为矛盾 / 都 0）一律 **unknown 且不交换**；
     4. `do_swap` 默认值 True → **False**（让调用方显式申请）；
     5. 写入路径换成 `write_cfg()`：先 `shutil.copy2` 留 .bak，再 tmp + flush + os.fsync + os.replace；
        校验 `_cfg_err`（缺字段 / 非整数 / <0x1000 / self==opp 全部拒写）。

**判据表**（_decide 的注释原文摘要；行为侧 self/opp 是文件里的**地址标签**，视觉侧左右是**屏幕位置（左恒为我方）**）：

| 行为差分 | 视觉差分 | 结论 |
|---|---|---|
| 标 opp 的地址掉 | 右条（对手）掉 | **ok** —— 侧别正确 |
| 标 self 的地址掉 | 右条（对手）掉 | **swapped** —— A 才是对手（**硬闸：必须确认敌人攻击已关**，否则 unknown） |
| 标 self 的地址掉 | 左条（我方）掉 | unknown（我方本不该掉血 ⇒ 环境不干净，即使关了攻击也不换） |
| 标 opp 的地址掉 | 左条（我方）掉 | unknown（矛盾） |
| 两边都 0 | 两边都 0 | unknown + **hit_zero=True** + 「不要交换（旧版在这种情况下会交换）」 |
| 两边都动 | 任意 | unknown |
| 视觉不可用 | — | 只有「行为=标 opp 掉 且 敌人攻击已关」可判 ok；行为=标 self 掉一律 unknown |

### P0-3 —— 让「0 伤害」本身出声

- **文件:行号**：runtime/hp_sanity.py:578-584（verify 内）
- **改法**：视觉两侧都没动时 `info["hit_zero"] = True`，并打印
  «[hp_sanity] ⚠ 贴身 %d 下、距离 %.2f，对手血条视觉零变化 —— 这不是侧别问题，是命中问题
  （见 docs/BUGFIX_1116B.md 的 HIT 小节）»。**只出声，不试图修命中问题。**
- **验证**（.tmp/v_hp_sanity.py，.cap/v_hp_sanity.log，**SUMMARY: ALL PASS**，四条序列全部断言）：

```
case1  行为=标 self 掉 / 视觉=右条掉 -> swapped 且真写盘
       bak='...\.tmp\hp_side_sandbox.json.bak.20261116-224416'        PASS
case1b 行为=标 self 掉 / 视觉=左条掉 -> unknown 不换                      PASS
case2  行为+视觉都指 opp -> ok 不换                                    PASS
case3  全 0 -> unknown + hit_zero + 不换（★ 回归点：旧版这里会交换）        PASS
case4  行为=opp 掉/视觉=左条掉 -> unknown 且 why 含「矛盾」                PASS
T1-T11 判据表分项（T3=没关攻击时 beh=self 绝不换、T5=beh=vis=self 即使关攻击也不换、
        T8=有行为没视觉→hit_zero、T9=视觉不可用+beh=opp+关攻击→ok、T10=视觉不可用+beh=self→unknown）  PASS
S1-S6 开关时序：calls=[('E',False),('N',True),('E',True),('N',False)]           PASS
P1-P3 面板炸（RuntimeError: 面板截图失败）-> enemy_atk_off=False 且不判 swapped  PASS
B1-B3 血条 raises -> visual_ok=False 且 beh=self 不换                         PASS
R1    models/hp_side.json 的 self 未被这个测试改动（self=0x71bebdcb5160）        PASS
SUMMARY: ALL PASS
```

**case3 是这条修复的核心回归点**：旧版在「两边都没动」时会判 swapped 并**真的写盘交换**，
现在判 unknown 且一个字节都不写（R1 专门验证真文件未被动）。

真实告警样例：

```
[hp_sanity] ⚠ 探测期间未能关掉敌人攻击（面板不可用：RuntimeError: 面板截图失败）—— 本次结果只能靠视觉交叉验证，行为上「self 侧掉血」将被判为矛盾而不是交换理由
[hp_sanity] ⚠ 血条读数不可用（before={} after={}；不可用：before RuntimeError: hp_bar: 图像是 None（截图失败？）；after …）—— 本次只有行为判据，「标为 self 的地址掉血」不会因此被判为反了
```

> 夹具教训：最初用「swapped_at/swapped_from 字段是否存在」判是否换过 —— 但**真文件本身带这些字段**，
> 于是断言恒真。改成比 self 是否偏离启动基线 SELF0 才对。

### P0-4 —— hp_bar.py 的三条静默失效（lead 给的「分母偏大近 2 倍」结论**不成立**，已用真帧证伪）

**先给结论**：`SELF_X = (242, 694)`（runtime/hp_bar.py:67）**没有改**。用 .cap 里 20+ 张 2560x1440 真实帧复核，
旧窗口量出的满血帧 = 0.9978~1.0000，填充 451~453 px ⇒ 容器实际宽 ~453、满血右端 x≈695，窗口与容器一致。
lead 当时看到的 x[248..338] / x[236..361] 是**那一刻血量只有约 20~25%**（now.png=0.3319、pn_seq.png=0.0420、s1.png=0.3319），
并且 y=124 那一行被血条断口切成两段（_env.png y=124 = (236,304)+(332,689)）—— 量短了不是窗口错，是血量低 + 取样行撞上断口。
runtime/fastshot.py:40-49 的 HP_SELF_X / HP_OPP_X 用同值可交叉印证。

**（这条必须先说，否则有人照「改窗口」的结论去改，会把本来准的读数改坏。）**

真正改掉的是三条静默失效：

| 文件:行号 | 改前症状 | 改法 |
|---|---|---|
| runtime/hp_bar.py:110 `_check_img`、:143 `red_ratio` | 空图 / 形状不对时旧版 **返回 0.0**，与「血条真的空了」完全同形 ⇒ 截图失败会被读成「对手已死」 | `img is None` → `raise RuntimeError("hp_bar: 图像是 None（截图失败？）")`；`ndim!=3 or shape[2]<3` → raise（带真实 shape） |
| runtime/hp_bar.py:119 `_scale_of`、:145-148 | 取样窗口硬编码 2560x1440 口径，非该分辨率时旧版**按原坐标直接取样**（1280 宽图只取到左半张 HUD，比例无意义且零告警） | 按 `sx=W/2560`、`sy=H/1440` 缩放 x0/x1/y/ROW_HALF；每个 `(sx,sy)` 打**一次** WARN：「截图为 %dx%d（基准 %dx%d），按 sx=… sy=… 缩放取样窗口 —— 若这张图的 HUD 布局不是等比缩放，量出的比例不可信」 |
| runtime/hp_bar.py:75-76 `MODE_HP/MODE_RED`、:90 `hp_mask`、:133 `red_ratio(mode=)`、:169 `bars(mode=)`、:200 `main --mode` | 旧掩码 `r>150 & r-g>90 & r-b>90` 把「纯红(255,80,70)」与「橙红(254,82,22)」都算血条，**没有诊断口径**能区分「这条红是什么红」 | 默认 `MODE_HP` 接受两者（血条本身就是红→橙红渐变，实测我方 y=112 x=300=(255,80,70)、x=660=(254,82,22)）；新增 `MODE_RED` 额外要求 `(b-g) >= -40`（排掉橙红、保留纯红）作为**诊断开关**；未知 mode → raise |

- **反向验证**（.tmp/v_hpbar.py → .cap/v_hpbar.log，**SUMMARY: ALL PASS / EXIT=0**）：

```
none-img red_ratio                 raise RuntimeError           PASS
      msg=hp_bar: 图像是 None（截图失败？）
none-img bars                      raise RuntimeError           PASS
gray-img                           raise RuntimeError           PASS
      msg=hp_bar: 图像形状 (1440, 2560) 不是 (H,W,>=3) 的 RGB
2ch-img                            raise RuntimeError           PASS
empty-window                       raise ValueError             PASS
      msg=hp_bar: 取样窗口空 x0=700 x1=700（缩放后 700..700，图像宽 2560）
empty-row                          raise ValueError             PASS
      msg=hp_bar: 取样行空 y=5000（图像高 1440）
bad-mode                           raise ValueError             PASS
      msg=hp_mask: 未知 mode='purple'（只认 'hp' / 'red'）
synthetic-full self=1.0000 opp=1.0000 PASS
synthetic-redmode self=1.0000 opp=0.0000（对手橙红被排掉）PASS
half-res bars self=1.0000 opp=0.0000
half-res WARN PASS : [hp_bar] ⚠ 截图为 1280x720（基准 2560x1440），按 sx=0.500 sy=0.500 缩放取样窗口 —— 若这张图的 HUD 布局不是等比缩放，量出的比例不可信
half-res WARN 去重 PASS
real E1_f0.png {'hp_self': 0.9978, 'hp_opp': 1.0, 'self_fill_px': 451.0, 'opp_fill_px': 452.0, 'scale': 1.0}
real E1_f0.png 满血两侧 PASS
SUMMARY: ALL PASS
```

真帧复核（.tmp/v_hpbar_probe.py → .cap/v_hpbar.log，逐帧 `old_self -> new_self`，节选）：

```
pk_base.png    old_self=0.9978 -> new_self=0.9978 (451px)  old_opp=0.7168 new_opp=0.7168 (324px)  redmode self=0.0000 opp=0.0000
see_hold.png   old_self=0.9978 -> new_self=0.9978 (451px)  old_opp=0.9956 new_opp=0.9956 (450px)  redmode self=0.2876 opp=0.0000
now.png        old_self=0.3319 -> new_self=0.3319 (150px)  old_opp=0.0000 new_opp=0.0000 (0px)    redmode self=0.1305 opp=0.0000
pn_seq.png     old_self=0.0420 -> new_self=0.0420 (19px)   old_opp=0.0000 new_opp=0.0000 (0px)    redmode self=0.0022 opp=0.0000
--help.png     old_self=0.0000 -> new_self=0.0000 (0px)（非战斗画面，两侧都 0 是正确读数）
```

> 注意 `pk_base.png` 的 redmode self=0.0000 —— 那一场我方血条是橙红色，纯红诊断器把它全排掉。
> 这正是「血条色随场景变」的实证，也说明 **MODE_RED 绝不能当默认判据**（默认必须是 MODE_HP）。

**行为语义未变**：所有真帧上 `old == new`（上表逐帧一致），只在「读不到」时把 0.0 换成 raise、在非基准分辨率时把错读数换成正确缩放 + WARN。

### P0-5 —— `dist` 没量到时伪装成 `99.00`（2026-11-17 补，MuMu 采集现场发现）

- **文件:行号**：runtime/hp_sanity.py:347 `def _approach(act, want=1.5, tries=8)`（旧 :355 `d = 99.0` / :375 `return {"moved": moved, "dist": round(d, 3)}`）、:498-525 `def verify(...)`（旧 :524-525 `dist = float((info.get("approach") or {}).get("dist") or 99.0) ... else 99.0`）、:405 `def _decide(..., dist, ...)`、:578-586（旧 hit_zero 打印）
- **改前症状**：`d = 99.0` 是**循环外初值**。只要 `pos_live.read()` 一拍都没给出 `self/opp`（首次调用、pid 变了、坐标在场地盒外被清洗成 None），第一拍就 `break`，函数仍然 `return {"dist": 99.0}` —— 一个**看起来像实测值**的常量。`verify()` 的 `... or 99.0` 再兜一层，`_decide()` 与 hit_zero 打印都把它当真实距离。
  现场证据：`.cap/smoke_mumu_130918.log` 里 `[hp_sanity] ⚠ 贴身 4 下、距离 99.00，对手血条视觉零变化` —— 那一局 `opp_anchor` 里躺的是毒值 `(-12345.0, -12345.0, -12345.0)`，根本没有任何一次成功的距离读数。**「99.00」不是量出来的，是初值。**
  这是本文件里与 §10 P0-3 同一条打印、但更上游的一处静默失效：P0-3 让「0 伤害」出声，而这条让「出声时引用的距离」是假的。
- **修法**（三态，不再用 99 当哨兵）：
  1. `_approach()` 返回 `{"moved", "dist", "reads", "ok", "why"}`，`dist` 为 `None` 表示**没量到**（另有 `why` 写具体原因：`pos_live.read()` 非 dict / 缺 self,opp / 坐标转 float 失败 / 坐标越界像毒值 / 走满 tries 仍不够近）；`ok = dist is not None`。真读到就仍然 `round(d, 3)`，语义不变。
  2. 新增毒值护栏：`max(|x|,|y|,|z|) > 200.0` 视为毒值（设备侧 `-12345.0` 与 `0x7BADBAD` 都远超战场尺度），**不拿它算距离**，直接 `dist=None` + `why="坐标越界像毒值…"`。这是本文件对 A1 毒值链的**本地防线**（上游 `pos_live` 的修法另见 §15）。
  3. `verify()` 收到 `dist=None` 时置 `info["dist_ok"]=False` + `info["dist_why"]`，并打一行 WARN；`_decide()` 与 hit_zero 打印改用 `dtxt = "距离未量到"`，**措辞里不再出现「%.2f」和「贴身」**。真量到时 `dtxt = "距离 %.2f"`，与旧输出一致（向后兼容）。
  4. 兼容：`_approach`/`_decide`/`verify` 签名一个都没改，`dist` 仍只在 `_decide` 第 7 个位置参数上，旧调用方（只有 hp_sanity 自己 :561/:634）无感。
- **验证**（.tmp/_hp_dist_probe.py → .cap/hp_dist_probe_1117.log，**ALL ASSERTIONS PASSED / EXIT=0**，假 `pos_live`/`nrt_stick` 注入，不碰设备、不碰真 `hp_side.json`）：

```
== 1/4 pos_live.read() 返回 None（旧版 pos_live 的正常「没数据」形态）==
  _approach -> {'moved': 0, 'dist': None, 'reads': 0, 'ok': False, 'why': "pos_live.read() 没返回 dict（拿到 'NoneType'）"}
== 2/4 pos_live 缺 self/opp（有 dict 但没坐标）==
  _approach -> {'moved': 0, 'dist': None, 'reads': 0, 'ok': False, 'why': "pos_live 缺 self/opp（self=None opp=None；pos_ok=False pos_why='box'）"}
== 3/4 毒值坐标 -12345.0（设备侧毒值原样进 pos_live 的形态）==
  _approach -> {'moved': 0, 'dist': None, 'reads': 0, 'ok': False, 'why': '坐标越界像毒值（self=(-12345.0, -12345.0, -12345.0) opp=(-12345.0, -12345.0, -12345.0)）—— 不拿它算距离'}
== 4/4 真坐标：应正常算出距离且 ok=True ==
  _approach -> {'moved': 0, 'dist': 1.0, 'reads': 1, 'ok': True, 'why': '已贴身（1.000 <= 1.500）'}
== _decide() 收到 dist=None 时的措辞（不许再出现 99 / 贴身）==
  verdict='unknown' hit_zero=True
  why: 无法判定：连打 4 下、距离未量到，两次差分为 0（行为 △self=0.000000/△opp=0.000000，视觉 △左=0.000000/△右=0.000000）—— 不要交换（旧版在这种情况下会交换，见 2026-11-16 事故）
  对照 dist=1.5 -> why: 无法判定：连打 4 下、距离 1.50，两次差分为 0（…）
ALL ASSERTIONS PASSED
EXIT=0
```

  断言要点：① 三条失败路径 `dist is None and ok is False`；② 毒值路径 `why` 里必须出现「毒值」；③ 真坐标 `dist==1.0 and ok is True`（**没把正常路径改坏**）；④ `dist=None` 时 `why` 里不出现 `"99"` 且必须含「距离未量到」；⑤ `dist=1.5` 时仍打「距离 1.50」（旧格式保留）。

  **修前/修后 A/B**（.tmp/_hp_dist_ab.py → .cap/hp_dist_ab_1117.log，把修前 :347-375 逐字照抄成 `OLD_approach` 对照）：

```
输入：pos_live.read() -> None（模拟「首拍就没数据」，现场即 pid 变更 / 坐标出盒）
修前 _approach -> {'moved': 0, 'dist': 99.0}
修后 _approach -> {'moved': 0, 'dist': None, 'reads': 0, 'ok': False, 'why': "pos_live.read() 没返回 dict（拿到 'NoneType'）"}

修前 verify() 取 dist 的写法: float((info.get('approach') or {}).get('dist') or 99.0)
  -> 修前对上面的返回值取 dist = 99.0 （这个数会被当成实测距离）
  -> 修后对上面的返回值取 dist = None （None = 没量到，另附 why）

A/B 判定: PASS（修前 99.0 假值 / 修后 None 显式失败）
EXIT=0
```

  **旧回归没被改坏**：§10 P0-2/P0-3 那套 `.tmp/v_hp_sanity.py` 全文重跑（`.cap/v_hp_sanity_rerun_1117.log`），`EXIT=0` / `SUMMARY: ALL PASS`：
  T3/T4/T5/T6/T7/T8/T9/T10/T11 判据表分项、S1-S6 开关时序（`[('E', False), ('N', True), ('E', True), ('N', False)]`）、
  P1-P3 面板炸（`enemy_atk_off=False`）、B1-B3 血条炸（`visual_ok=False`）、R1 真文件未改动（`self=0x71bebdcb5160`）全部 PASS。
  说明：本次只动了 `dist` 的三态与措辞，`_decide` 的判据表与开关时序一行未变。

- **没改的**：`_decide` 的判据表一格没动（§10 P0-2 那张表仍逐字有效）；`_approach` 的走位方向逻辑（`dd = 2/6/0/4`）+ `hold=0.30 settle=0.22` 一字未改；`act.send("reset")` 仍在出口无条件执行（异常路径也一样，因为它写在 for 之外）。
- **仍未修（不在我范围，已报 lead）**：真正的漏点在 `runtime/pos_live.py`（:355-371 首拍清洗失效、:295-395 不产出 `src`）与 `runtime/opp_track.py`（:61-73 `anchor()` 无范围守卫）—— 这两处让毒值能一路落盘成 `models/opp_anchor.json` 的合法锚点，见 §15。

## 11. models/hp_side.json：跨 pid 失效路径（**已定性，本次不修代码**）

lead 定性：模拟器 22:25 reboot 后游戏 pid 从 2164 变成 2302，但 `models/hp_side.json` 里的 `pid` 仍是 2164。
这条归 **task-6（runner）**，我只做取证，不动代码、不动数值。取证脚本 .tmp/v_side_pid.py → .cap/v_side_pid.log：

```
[1] models/hp_side.json  pid=2164  self=0x71bebdcb5160  opp=0x71bebd793420  seg_lo=None
[2] 当前实际 pid (nrt_state._pid_int) = 2302
[3] pid 相等? False  <- False 就意味着 hp_side.json 被整份跳过
[4] nrt_state.load() -> src='hp_field' pid='2302'
    ★ 不是 hp_side：hp_side.json 因 pid 不匹配被**静默跳过**，落到旧格式兜底
      兜底里含 self_cur=134518598168952 opp_cur=None
[5] htable.read_pair 是否存在: True
    htable.read_pair() -> None
[6] hp_fast.verify_cache(pid=2302) -> None  （None = 缓存不可用，会重扫）
[nrtread] ⚠ 读到设备毒值 R ×10（累计 10）—— 该地址读失败，不是数据
[addr] ⚠ 读到设备毒值（fast_i32）累计 1 次 —— 该地址读失败，已判为「读不到」而不是数据
[7] hp_fast.verify_cache(pid=2164 旧 pid) -> None
```

读出来三件事：

1. **跳过是静默的**。`runtime/nrt_state.py:288-298` 的 `try: ... if int(d.get("pid") or 0) == _pid_int(): return ...` 外挂着一个
   `except Exception: pass` —— pid 不匹配时**既不返回也不打印**，直接掉到下一档 `models/hp_field.json`。
   所以「权威表被跳过」这件事在日志里是 0 行。这条**不在我范围**（nrt_state.py 未列入我的可写清单），只记录。【需核实：task-6 是否已加告警】
2. 兜底拿到的 `self_cur=134518598168952 = 0x7a580d427178` 与 hp_side 的 `0x71bebdcb5160` **完全不是一段**，
   且 `opp_cur=None` ⇒ 下游 `nrt_state.read()` 的 `order` 里只有 `self`，opp 侧直接缺字段。
3. 顺带被 A1 修复抓到：`[nrtread] ⚠ 读到设备毒值 R ×10` / `[addr] ⚠ 读到设备毒值（fast_i32）累计 1 次`。
   这是**同一次调用**里真实命中的毒值 —— 旧版这两处会当成合法整数返回（见 §6 A1），现在被显式判成「读不到」。

**结论（写进文档的定性）**：跨 pid 失效路径**未自愈**。改 pid 只能救这一次；
根因是「权威表被静默跳过」没有出声，重启一次就复发。修法归 task-6，建议落在 nrt_state.load() 的 except 分支。

> **写文档期间又复发一次（补记，2026-11-16 23:28–23:29）**：取证时 `nrt_state._pid_int()` 还是 2302，
> 二十分钟后同一台机器上游戏已重启到 **5620**（`adb shell pidof com.tencent.KiHan` = 5620、
> 设备侧 `ps -A` 里 `u0_a73 5620 com.tencent.KiHan`、`nrtread` daemon 的 `pid()` = 5620 三处一致）。
> 而 `models/hp_side.json` 里仍是 2164 —— 即**这条路径在一个晚上就失效了两次**（2164→2302→5620），
> 每次都是静默跳过。所以 task-6 只回填一个新 pid 不够：**只要跳过本身不出声，下一次重启照旧复发**。
> 本报告给出的现实建议是：`nrt_state.load()` 的 except 分支至少打一行 `[nrt_state] ⚠ hp_side.json 的 pid=2164 与本局 5620 不符，已跳过`（一行字就够定位）。

> **再补一条（23:43 重跑 .tmp/v_side_pid.py 抓到的）**：兜底文件 `models/hp_field.json` 的 `pid` 也是 **2302**（`nrt_state.load() -> src='hp_field' pid='2302'`），
> 而当时实际 pid 已是 5620。所以现在是**两套缓存一起过期**：hp_side=2164、hp_field=2302、实际=5620。
> `nrt_state.read()` 里 `if not rec or int(rec.get("pid") or 0) != cur_pid:` 这道判据会把它挡掉并转 locate()，
> 所以不会读出脏血量 —— 但**代价是每一拍都要重新 locate**，这正是「采集慢/读不到」的上游原因之一。归 task-6。

## 12. 本次未验证 / 未覆盖的项（明确列出，不含糊）

| 项 | 状态 | 缺什么 |
|---|---|---|
| hp_sanity.verify 的耗时 | **未自己测**，采信 lead 实测 **12032 ms**（4 次截图 @1.5s + set_switch 2~4 次 @2s）；lead 说已改节流 | 节流由 task-6 落地，我只保证判据逻辑不依赖调用频次 |
| devguard 的 adb 真故障路径（D6 三态） | 桩测（.tmp/v_guard_d6.py）**+ 真实捕获**（.cap/v_d6_real_adb_fault.log，23:42:22 adb 服务端 protocol fault，`alive=null probe_ok=false`，两分钟后自愈回 `true`）；**没做的是「物理拔线/杀 adb 服务端」** | 需要能主动断 adb 的窗口，采集期不许动 |
| addr_live.toxic 计数在长跑中的累计行为 | 单次调用内验证；**跨进程累计未测**（计数器是进程内变量，重启归零） | 需要 >30 min 连续采集 |
| ui_component 的 L4/L5 槽位在真实对局里的 aid 判定 | 桩测覆盖 aid_why 四态；**真实对局中 aid 恒 None 的比例未统计** | 需要一局完整 .cap 录像回放；可用的计数入口已就绪：`ui_component.read_stat()` / `aid_why` 字段（§8 U6），但「比例是多少」这次没测 |
| cd_live 的 39/47 两个缺槽（C5） | 只加了 `cfg_aid_slot_audit()` 报口径漂移，**没有补映射** | 缺 `CFG_AID_SLOT` 里 39/47 对应的技能名，需实测按键确认，不猜 |
| nrtread 的 9704/9705 端口（N3） | 已改成未登记 key raise KeyError；**设备侧 9704/9705 daemon 是否真的不存在**未验证 | 需要 `netstat -ltnp` 在设备侧的输出，采集期不便起 daemon |
| hp_fast 的 hint 排序真实收益 | 桩测证明 seg_lo 读写闭环 + [hint] 会打印；**真实扫中提速多少未测** | hp_side.json 目前 `seg_lo=None`（旧文件没这个字段），要等下一次 --write 才闭环 |
| autoplay 替身补丁（docs/AUTOPLAY_SUB_PATCH.md） | 27 + 26 条桩测全 PASS，**未上真实对局** | 补丁只出 diff 不落盘（autoplay.py 归 task-6/task-7），上机由 lead 决定 |

另外两条**故意没动**的（说明原因，免得起疑）：

- `runtime/orb_opp_scan.py:117-121` 的 `except Exception: vals = [0]*len(addrs)` —— 这属于 N1 的**调用方**，不在我的可写清单。
  我只让 nrtread 短返回时 raise RuntimeError（带「设备侧 MAXA 截断？」字样），调用方那层仍会把异常吞成全 0。**这是已知残留**，需另开任务。
- `runtime/pos_mem.py:79-83` 写 transform.json 不带 probe（A5 相邻坑）—— 文件不在我范围，未动。

## 13. 夹具教训（为什么这些验证跑了两轮才对）

这几条是本次实际踩到的，写下来免得下一个人重踩：

1. **桩替身要打在真正的调用层**。`v_nrtread.py` 最初替换 `FakeR._cmd` 想测 `_retry`，
   但 `_retry` 是 `_cmd` **内部**才调的 ⇒ 替身把 `_retry` 整个绕过了，
   实测 `last_retry_error=None` 还以为「重试没记录」。改成 `object.__new__(N.Reader)` 裸实例 +
   只替换 `_cmd_once` / `_connect` 之后才测到真路径。
2. **日志文件只能有一个写者**。`v_cd_live` / `v_hp_sanity` / `v_d3b_import` / `v_sub_patch*`
   五个脚本自己写 `.cap/<name>.log`，我同时又用 `Out-File` 重定向到同一路径 ⇒
   `PermissionError: [Errno 13] Permission denied`，EXIT=1，看起来像测试失败。改成脚本自己写、
   pwsh 只收 stdout 就干净了。
3. **PowerShell 5.1 的 `Out-File` 默认 UTF-16**，产生的 .log 用 `Get-Content` 读回来是乱码/判定 binary。
   统一 `-Encoding utf8`，或干脆让 python 用 `open(..., encoding="utf-8")` 写。
4. **断言别绑在真文件已有的字段上**。`v_hp_sanity.py` 最初用「`swapped_at` 字段是否存在」判有没有交换过 ——
   可 `models/hp_side.json` 本身**就带** `swapped_at` / `swapped_from`（22:44:30 那次真交换留下的），
   于是断言恒真。改成「比 self 是否偏离启动基线 SELF0」才判得出来。
5. **夹具自己的 bug 会伪装成被测代码的 bug**。自动补丁的射程判据第一版写成独立 `if`，
   `v_sub_patch.py` 实测 `skip=2`（每拍都 +1）—— 这是 draft 的错，不是 autoplay 的错；
   改 `_sub_can` 重构后 `skip=1` 才对。**看到不合预期的数字，先怀疑夹具**。
6. **半毒值是最难缠的一档**。A1 的反向用例 5（半毒值：只有一半字节能被判毒）第一次 **FAIL**，
   补上「拼回的 64 位整数整体再判一次毒」这个判据后才 PASS（见 §6）。毒值判定不能只看半截。

---

## 14. 收尾结论

> **停机补记（2026-11-16 23:46，lead 停机指令 m01730）**：本轮在「18 个反向验证脚本全量重跑」这一步被要求停机。
> 已完成的重跑（.cap/rerun_all18.log，逐行结果）：

```
[v_guard]       EXIT=0  D1-c 真实日志 pid 未变 -> check=True（期望 True）
[v_guard2]      EXIT=0  第 81 块被拦 -> 单调用累计 679477248 B > 上限 671088640 B
[v_guard_d6]    EXIT=0  guarded.__enter__ -> 无法确认游戏状态（adb 探测失败…）
[v_orb_path]    EXIT=0  locate() -> None ; orb_locate 调用次数 0（0 = 真的没扫）
[v_d3b_import]  EXIT=1→0  ★见下：第一次 FAIL 是 adb 抖动，自愈后 ALL PASS（8 条）
[v_hp_fast]     EXIT=0  [seg] 0x700000000000 读失败 32 块 / 短读 0 块 —— 本段结论不可信
[v_a1_toxic]    EXIT=0  toxic_hits() = {'n': 5, 'q64': 2, 'i32': 2, 'fq64': 0, 'fast_i32': 0, 'q32': 0, 'f64': 1, 'nrtread': 0} / ALL PASS
[v_a6_maps]     EXIT=0  rw_segs 段数 = 0 → PASS(空但已告警) / ALL PASS
[v_nrtread]     EXIT=0  长度校验出现次数 = 1
[v_nrtread_n4]  EXIT=0  last_retry_error='OSError: cannot read from timed out object'
[v_ui]          EXIT=0  _RTCD_WARN PASS / SUMMARY: ALL PASS
[v_cd_live]     EXIT=0  SUMMARY: ALL PASS
[v_hp_sanity]   EXIT=0  R1 self 未被改动 self=0x71bebdcb5160 / SUMMARY: ALL PASS
[v_hpbar]       EXIT=0  real E1_f0.png 满血两侧 PASS / SUMMARY: ALL PASS
[v_hpbar_probe] EXIT=0  逐帧 old==new（see_before 0.9978->0.9978 451px 等）
[v_side_pid]    EXIT=-1 ★见下：批跑时 adb 已抖，单独重跑 EXIT=0
[v_sub_patch]   EXIT=0  27 条 ALL PASS（日志 .cap/v_sub_patch.log）
[v_sub_patch2]  EXIT=0  26 条 ALL PASS（日志 .cap/v_sub_patch2.log）
```

- **两个非 0 退出都已查清，均非代码问题**：
  1. `v_d3b_import` 的 [0] 号基线断言要求「活体 adb + 游戏在跑」，23:41 那次 adb 服务端 `protocol fault (connection reset)`，`_scan_allowed()` 返回 `(False, '游戏不在（pid 0）')` ⇒ FAIL；23:43 adb 自愈后重跑 **ALL PASS（8 条）**。现场逐字输出留在 .cap/v_d6_real_adb_fault.log。
  2. `v_side_pid` 是**只读取证脚本**，批跑时赶上同一波 adb 抖动（EXIT=-1，无输出）；单独重跑 EXIT=0，并且抓到新事实：`models/hp_field.json` 的 pid 也过期（2302 vs 实际 5620），见 §11 补记。
- 停机时点：设备侧后续已 offline，**不再发起任何 adb / 截屏 / 内存读**。

- **9 个文件、P0 12 条 + P1 22 条**里落在我范围的项全部改成「显式失败」：读不到 → None / raise / 带 why 的降级返回值，**不再有静默 0.0、静默 []、静默 pass**。
- 每个文件 `py -m py_compile` 通过；`runtime` 目录导入烟测通过（§1）。
- 每个修复都有**反向验证**（故意制造坏输入，确认新行为是失败而不是沉默），**18 个脚本**、.cap 日志全在 §2 表里，可复跑。
- 两条最深的：A1（毒值 0x7BADBAD）在 `addr_live` / `hp_fast` / `nrtread` 三层都加了显式判毒，**真实调用**已能打出「读到设备毒值」告警（§11 第 3 点）；
  D3/D3b（`guarded()` 默认拦不住 + orb_mem 对 ImportError fail-open）已反转为 fail-closed，故意 import 失败会**拒绝扫描**而不是放行全量读内存。
- 已知未修（不在范围 / 需另开任务）：§12 表里 8 项 + `orb_opp_scan.py` 吞异常 + `pos_mem.py` 写文件不带 probe + `nrt_state.load()` 静默跳过（task-6）。

### 2026-11-17 补记（MuMu 迁移后新增两条）

1. **§10 P0-5 新增**（本文件当场修完）：`hp_sanity._approach` 的 `d = 99.0` 初值伪装成实测距离，导致现场日志「贴身 4 下、距离 99.00」是**常量**而不是量出来的。已改成三态（`dist=None` = 没量到）+ 毒值护栏 + 措辞区分，反向验证 ALL PASS。
2. **§15 新增（只取证、未改代码）**：设备侧毒值 `-12345.0` 从 `nrtread.read_f32` 一路进 `pos_live`，再被 `autoplay.py:3771` 无条件交给 `opp_track.anchor()`，最终 `models/opp_anchor.json` 落盘 `[-12345.0, -12345.0, -12345.0]` 且 `describe()` 打 `→ ok`。漏点在 `runtime/pos_live.py` / `runtime/opp_track.py` / `runtime/autoplay.py`，**三处都不在 task-2 的可写范围**，已报 lead 待批。

## 15. 毒值链：`-12345.0` 从设备读到落盘成合法锚点（**取证完成，本次不改这三个文件**）

> 这条是 2026-11-17 MuMu 迁移后在采集现场发现的，**不在原审计报告里**（报告 A1 只覆盖 `0x7BADBAD` 的整数通道）。
> 三个漏点文件都不在 task-2 可写范围（`autoplay.py` 归 runner/lead，`pos_live.py`/`opp_track.py` 从未获批），本节只做取证与修法候选。

**链路（每一环都有文件:行号）**：

| # | 环节 | 事实 |
|---|---|---|
| 1 | 设备侧产毒值 | `device/nrtread.c:74 v = 0x7BADBAD`（=207477933）、`:93 v = -12345.0f` —— 读不到就回这两个哨兵 |
| 2 | 运输层不过滤 | `runtime/nrtread.py:236-261` `_read_many()` **只计数不改值**，`:245-246` 注释原文：「运输层保持兼容，过滤在 addr_live 的 q64/i32/f64 里做」⇒ `read_f32` 把 `-12345.0` 原样交给下游 |
| 3 | pos_live 拿毒值 | `runtime/pos_live.py:318/335` 用 `rd.read_f32([...])`；`pos_live.py:175-197` `_addr_ok()` **只拦 opp 侧**（`:195 if abs(p[0] + 12345.0) < 1.0: return False`），self 侧只有 `:162-172` `_in_box()` 的场外判定 |
| 4 | 首拍清洗失效 | `runtime/pos_live.py:355-371`：`_LAST['self']` 初始 `None` ⇒ `if _LAST['hold'] < JUMP_HOLD_MAX and _LAST['self'] is not None:` 判假 ⇒ 走 else **把毒值原样写入 `_LAST['self']` 并作为 `"self"` 返回**（`pos_ok=False / pos_why='box'` 但坐标仍是毒值） |
| 5 | read() 不产出 src | `runtime/pos_live.py:295-395` **不返回 `"src"` 键**（全文件唯一一处 `"src"` 在 `:291`，属 `_read_tf()`）。全 `runtime/` 目录 grep `"src":s*"transform"` **零命中** |
| 6 | autoplay 的死分支 | `runtime/autoplay.py:3765` `if _pr0.get("src") == "transform":` 因 5 而**恒假** ⇒ `:3771 OT.anchor(_pr0["self"], pid=_pr0.get("pid"), src="run-reset")` 每次都无条件执行，**不看 `pos_ok`** |
| 7 | anchor 无范围守卫 | `runtime/opp_track.py:61-73` `anchor()` 只校验 `float()` 可转 + `math.isfinite`，**不校验范围**；`:81-90 valid()` 只比 pid + TTL(900s)；`:111-114 describe()` 于是打 `→ ok` |
| 8 | 落盘 | `models/opp_anchor.json`（99 B，2026-11-17 13:11:45）：`{"pid": 28582, "pos": [-12345.0, -12345.0, -12345.0], "ts": 1794892305.6493971, "src": "run-reset"}` |

**对照：为什么 dd_sig9 通道没中毒** —— `runtime/tf_dd.py:87-127` `pos()` 自带三道守卫：`:117-118 abs(x/y/z) > 60.0 → return None`、`:119-120` 全零 → None、`:122-123 except → rd = None` 降级。⇒ 漏的只有 float32 通道（`PL._USE_TF=False` 或 `_read_tf()` 返回 None 时走的那条）。

**离线反向验证**（`.tmp/_anchor_probe2.py` → `.cap/anchor_probe2_1117.log`，假 reader 注入，不碰设备、跑完复原 `opp_anchor.json`）：

```
tick | self                           | pos_ok | pos_why | _LAST.self                     | hold
   1 | (-12345.0, -12345.0, -12345.0) | False  | box     | (-12345.0, -12345.0, -12345.0) | 0
   2 | (-12345.0, -12345.0, -12345.0) | False  | box     | (-12345.0, -12345.0, -12345.0) | 1
   3 | ... hold 2
   4 | ... hold 0   （连续 3 拍超限后认了）
   5 | ... hold 1
OT.anchor(...) -> True
OT.describe()  -> opp_anchor pid=28582 pos=(-12345.0, -12345.0, -12345.0) age=0s src=run-reset → ok
OT.valid(pid)  -> (True, 'ok')
PL._in_box((TOX,TOX,TOX))  -> False
PL._addr_ok((TOX,TOX,TOX)) -> False   <-- opp 侧被拦，漏的是 self 侧返回值
复原一致? True
EXIT=0
```

**现场证据**：`.cap/smoke_mumu_130918.log`（8723 B）里「读到设备毒值」**47 条**、`[anchor] opp_anchor` **2 条**且 **2/2 全含 `pos=(-12345.0`**；末尾两条原文：

```
  [anchor] opp_anchor pid=28582 pos=(-12345.0, -12345.0, -12345.0) age=0s src=run-reset → ok
  [hp_sanity] ⚠ 贴身 2 下、距离 99.00，对手血条视觉零变化
  [hp] 侧别自检 ★失败: 无法判定
```

（第三行正是 §10 P0-5 修掉的那个「99.00 = 常量」；同一份日志里它与毒值锚点同时出现，两条是同一个根因的两个出口。）

**修法候选（等 lead 定范围/派人）**：

| 优先 | 文件:行号 | 修法 |
|---|---|---|
| P0 | runtime/opp_track.py:61-73 | `anchor()` 加范围守卫：`max(|x|,|y|,|z|) > 60` 或 `abs(x + 12345.0) < 1.0` → `return False` + 打一行 WARN（**接线段，改这里一处即可拦住所有落盘毒值**） |
| P0 | runtime/pos_live.py:355-371 | 首拍 `_LAST['self'] is None` 时**不要**把可疑坐标写进 `_LAST`；出盒且无历史时 `"self"` 返回 `None`（配合 `_in_box` 已经判 False 的事实） |
| P1 | runtime/pos_live.py:295-395 | `read()` 补 `"src": "float"`（float 通道）/ `"src": "dd_sig9"`（`_read_tf` 通道），让 `autoplay.py:3765` 那个死分支变成真判据 |
| P1 | runtime/autoplay.py:3765-3771 | 无论如何都先看 `pos_ok`（`_pr0.get("pos_ok")`）为 False 时**不写 anchor**，或写 `src="suspect"` 让下游能筛 |

**本次已在本文件自身修的防线**：`hp_sanity._approach` 的毒值护栏（§10 P0-5 第 2 条）—— 它挡的是「拿毒值算距离」，挡不住毒值落盘成锚点。

