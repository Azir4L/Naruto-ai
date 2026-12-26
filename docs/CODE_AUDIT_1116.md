# 代码审查报告 · 2026-11-16 · task-5

**审查人**：code-audit（代码审查与漏洞排查）
**审查方式**：纯静态审查（只读源码 + 只读 `models/` 现有产物 + 只读 `.tmp/pcd_backup_monitor.py` 旧版备份）。**全程未执行 adb、未连接 9701-9704、未启停游戏或任何守护进程**，设备由 Lead 独占。
**审查范围**（7 个文件）：

| 文件 | 规模 | 变更新增内容 |
|---|---|---|
| `runtime/monitor.py` | 1907 行 / 91947 B | hb 双视图 + cd2 真值网格 + `/api/live` 快慢双路径（5755 字符） |
| `runtime/hp_fast.py` | 281 行 | `verify_cache()` + `find()` 的 hint 段排序 |
| `runtime/devguard.py` | 341 行 | 全新：读内存预算闸 |
| `runtime/addr_live.py` | 2072 行 | `from_tf()` / `_load_tf_sides()`，pid 优先级改过两次 |
| `runtime/ui_component.py` | 760 行 | `_meta_range()` / `_rw_segs()`，替换写死的 `0x718a*` 区间 |
| `runtime/cd_live.py` | 678 行 | 全新：CD 真值（视觉 + 静态表）采集器 |
| `runtime/nrtread.py` | 259 行 | `key` / `key_port` 双通道 |

**两条外部证据源**（非 7 文件，但构成根因链，必须一起看）：
- `device/nrtread.c`（设备侧 daemon 源码）：读失败返回**毒值**而不是错误，见 §7.1。
- `models/` 现有产物：`transform.json` / `addr_live.json` / `hp_side.json` / `live_hitbox.json`，用于**实测验证** pid 与 `TF_SIG_OFF` 方向，见 §4.4。

---

## 0. 结论摘要（最严重的 5 个）

按「会造成静默失效且影响面最大」排序。完整清单见 §8。

| # | 位置 | 一句话 |
|---|---|---|
| **1** | `device/nrtread.c:74` + `runtime/addr_live.py:394-401` | 设备侧读失败返回 `0x7BADBAD`（=207477933）而不是报错，Python 侧 `q64/i32` 照单全收 ⇒ **整个项目所有「读失败」都伪装成合法数值**，无人能察觉 |
| **2** | `runtime/ui_component.py:271-301` + `:317-366` + `:516-533` | `_meta_range()` 用 `(0,0)` 同时表达「无 maps 权限 / actor 缺失 / klass 不在段内 / 缓存过期」四种失败；`_cached()` 拿 `(0,0)` 做区间判断恒 False ⇒ `read()` 每拍 `return {}`，**面板技能全「—」且零日志** |
| **3** | `runtime/cd_live.py:502-504` + `runtime/monitor.py:761` + `:1280` | `snap["ok"] = True` 是硬编码常量 ⇒ `monitor._cd2_brief()` 的 `"ok"` 恒真 ⇒ 前端「真值为空」横幅分支**永远不可达**，7 槽全 None 也显示成「正常但没数」 |
| **4** | `runtime/devguard.py:247-248` | `check()` 只要 pid 没变就 `return True`，**永不调 `crashed_since()`**；而 `check()` 是 `guarded.__exit__` 唯一的体检入口，`runtime/orb_mem.py:174` 在用这条路径 ⇒「崩过一次又被系统自动重开、pid 复用」永远判通过 |
| **5** | `runtime/hp_fast.py:200` + `:264-276` | `find()` 读 `hp_side.json` 的 `seg_lo` 做段排序，但唯一的写者（`--write`）**从不写 `seg_lo`** ⇒ `hint` 恒 `None` ⇒ 排序是死代码，每次全量扫候选段 |

**另有 1 条跨文件发现（不在 7 文件清单内，但由 devguard 审查带出，P0 级）**：
`runtime/orb_mem.py:128-129` 的 `except ImportError: pass` 会**直接落到 `return True, ""`** —— 缺 `devguard.py` 时三道预算闸静默全失效（fail-open），而同函数的 `except Exception` 是 fail-closed 的，同一段里两种相反策略。详见 §3 D3b。

> 说明：任务点名要我对比 `.tmp/pcd_backup_monitor.py`，看新增的 try/except 是否吞错。**结论是新增的 5755 字符 hunk 没有引入任何新的吞错点**——现存的两处吞错（`tickLive` 的空 catch、`/api/live` 的 err-200）在改前备份里逐字存在（`OLD:416`、`OLD:1648`）。新增部分的真实缺陷是「白名单吞字段」「ok 依赖上游硬编码 True」「`_pid_uniform` 空集判真」这类，见 §1。

### 0.1 已核实「未发现问题」的点（不算凑数，是排除项）

任务要求「没发现问题就写未发现」。逐条列出我**专门验证过、确认没问题**的点，避免下一个人重复排查：

| 检查项 | 结论 | 证据 |
|---|---|---|
| `hp_fast.verify_cache()` 返回 None + `find()` 的 `if c:` 会不会把「合法的全 0」当失败 | **不会。未发现问题。** | `verify_cache` 成功返回 dict（`runtime/hp_fast.py:177-184`）、失败返回 `None`，`if c:` 对 dict 恒真；值域是 `0 <= cu <= mx`（`:170`）**包含 cu=0**（真打死），不判失败；`cu is None` 单独判过 |
| `addr_live._load_tf_sides()` 的 pid 优先级 | **正确：以真实 `pid()` 为准，缓存只兜底。** | `runtime/addr_live.py:903-907` 先 `int(pid())`，`:908-912` 才退 `d.get("pid")`；`:929` 用 `_cur` 与 `transform.json` 的 pid 比对 |
| `TF_SIG_OFF` 的减法方向（Δ 正负是否写反） | **正确：从 sig9 命中点要减 0x20。** | `models/transform.json` `self_t=0x764ec7937260` − 0x20 = `130080727855680` = `models/addr_live.json` 的 `self.tf`；`opp_t` 同样吻合。详见 §4 A5 |
| `monitor.py` 新增 hunk 是否引入新的 try/except 吞错 | **没有引入。** | 与 `.tmp/pcd_backup_monitor.py` 逐 hunk diff：`OLD:416`、`OLD:1648`、`OLD:1673` 三处与现版逐字相同；新增的 10 个 hunk 里没有新增 `except` 分支 |
| `cd_live.ninja_cd_sec()` 是否把 `null` 当 0 | **没有，写法正确。** | `runtime/cd_live.py:260-263` `if ui_slot and isinstance(cd,(int,float)) and cd > 0:` —— `None` 落不进 `isinstance`，`0` 也不满足 `> 0`，都被跳过而不是填 0 |
| `cd_live.write_atomic()` 的原子性 | **未发现问题。** | `runtime/cd_live.py:512-549` 写 `.tmp` 后 `os.replace`，`PermissionError` 有 8 次退避（`:515-523` 记录过 Windows 的坑） |
| `nrtread.read_i32()` 的分批 | **未发现问题。** | `runtime/nrtread.py:153 for i in range(0, len(addrs), 200)`，200 < 设备侧 `MAXA 512`，安全 |
| `nrtread.block_bin()` 的 `n==0` 处理 | **未发现问题。** | `runtime/nrtread.py:202-203` `if n == 0: raise RuntimeError(...)`，未映射页会抛异常而不是返回空 |
| `addr_live.pid(fast=True/soft=True)` 的非阻塞语义 | **未发现问题。** | `runtime/addr_live.py:213-214` fast 直接返回缓存；`:233-249` soft 单次探测 3 s/4 s、`retry=1`、失败 `return None`，符合 docstring `:207-210`/`:230-231` 的承诺 |

**跨范围提示**：`runtime/orb_mem.py:110-179` 是 `devguard` 唯一的生产接线段，审 devguard 必然要读它（见 §3 D3/D3b）。它不在 task-5 的 7 文件清单里，**建议 Lead 把它排进下一轮**。

---

## 1. `runtime/monitor.py`

### M1 · `_cd2_brief()` 白名单重建吞掉 `gray` / `label` —— 静默失效（确定）

`runtime/monitor.py:749-759`
```python
    for k in CD2_SLOTS:
        s = raw.get(k)
        if not isinstance(s, dict):
            slots[k] = None
            continue
        slots[k] = {
            "remain": _cd_num(s.get("remain")),
            "total": _cd_num(s.get("total")),
            "src": s.get("src"),
            "digits": s.get("digits"),
        }
```

**为什么是问题**：`cd_live.build_snapshot()` 每槽写 6 个字段（`runtime/cd_live.py:498-500`）：
```python
        slots[slot] = {"gray": gray, "label": label, "digits": int(nch),
                       "remain": remain, "total": total,
                       "src": "static" if total is not None else "none"}
```
这里只重建 4 个，`gray`（灰色遮罩占比，即「技能转圈的填充比例」）和 `label`（黄色数字掩码占比）**被静默丢弃**。前端 `renderCd2()` 拿不到这两个值，就无法做「OCR 读不出数字时用 gray 估算剩余 CD」的降级，也无法显示「视觉置信度」。这正是本项目 18 次静默失效的第 1 类形态：**白名单式重建 dict 吞掉新加的字段**——而且**该文件头注释里自己就记录过这个形态**。

**怎么改**：改成保留式重建，只做类型清洗、不做字段裁剪：
```python
        out = dict(s)                      # 先原样继承
        out["remain"] = _cd_num(s.get("remain"))
        out["total"] = _cd_num(s.get("total"))
        out["gray"] = _cd_num(s.get("gray"))
        out["label"] = _cd_num(s.get("label"))
        slots[k] = out
```
若担心 JSON 体积，把 `CD2_SLOTS` 白名单换成「上游字段集合 + 显式忽略表」的写法，并加一条断言：`assert set(out) >= {"remain","total","gray","label"}`。

### M2 · `"ok"` 判据恒真，前端横幅分支不可达 —— 静默失效（确定）

`runtime/monitor.py:761`
```python
        "ok": bool(d.get("t")) and bool(d.get("ok")),
```

**为什么是问题**：第二项 `d.get("ok")` 来自 `runtime/cd_live.py:502-504`：
```python
    snap = {"t": round(time.time(), 3), "pid": read_pid(),
            "ok": True, "src": "vision", "hz": 0.0,
            "slots": slots, "why": why}
```
`True` 是**字面常量**，无论 7 个槽是否全部 `remain=None` / `total=None` / `digits=0`，落盘永远是 `true`。所以 `_cd2_brief()` 的 `ok` 只要文件存在、`t` 非零就恒为 `True`（`_age()` 另算）。

后果链：`runtime/monitor.py:1250`
```js
  const fresh=!!d && !!d.ok && age!=null && age<=CD2_FRESH;
```
`fresh` 在「文件新鲜 + 全槽无数据」时为真 ⇒ 前端进入正常渲染分支；而 `runtime/monitor.py:1280`
```js
  }else if(!d.ok){
```
这条「真值为空 … ok=false」横幅**永远走不到**。

**怎么改**：`ok` 必须由数据本身推出，二选一：
1. 在 `cd_live.build_snapshot()` 里算：`"ok": any(v["remain"] is not None for v in slots.values()) and not all(v["total"] is None for v in slots.values())`；
2. 或在 `monitor._cd2_brief()` 里忽略上游 `ok`，自己算：`usable = sum(1 for v in slots.values() if v and v.get("remain") is not None)`，返回 `"ok": bool(usable)`，并额外返回 `"usable": usable` 供前端显示「7 槽里只有 2 槽有数」。

### M3 · `_pid_uniform` 在「一张表都没有」时判真 —— 判据恒真变体（确定）

`runtime/monitor.py:416-419`
```python
    pids = {k: v.get("pid") for k, v in out.items() if isinstance(v, dict)}
    uniq = {p for p in pids.values() if p is not None}
    out["_pid_uniform"] = (len(uniq) <= 1)
    out["_pids"] = pids
```
`runtime/monitor.py:1432`
```js
  h._pid_uniform?'<span class="ok">✓ 所有表 pid 一致</span>':...
```

**为什么是问题**：`models/` 现在**一张 CD 表都没有**（无 `live_cd.json`），`transform.json`/`addr_live.json` 里 `pid` 虽有值，但只要哪天几个文件同时缺失或被清空，`uniq` 就是空集，`len(uniq)==0 <= 1` ⇒ `_pid_uniform=True` ⇒ 面板亮绿写着「所有表 pid 一致」。**「没有任何证据」被渲染成「证据一致」**，与 §0 的 `still+move+cast≡100%` 同型。

**怎么改**：
```python
    out["_pid_n"] = len(uniq)
    out["_pid_uniform"] = (len(uniq) == 1) if uniq else None   # None = 无证据
```
前端三态：`=== true` 绿 / `=== false` 红 / `== null` 灰「无 pid 证据」。

### M4 · `_live_brief()` 里 `dist` 被 hb 无条件覆盖 —— 整体替换数据流里插快路径抹字段（确定）

`runtime/monitor.py:713-721`
```python
    if hb:
        for side, key in (("self", "self"), ("opp", "opp")):
            ...
        out["dist"] = hb.get("dist")
        out["pid"] = hb.get("pid") or out["pid"]
```

**为什么是问题**：`out["pid"]` 用了 `hb.get("pid") or out["pid"]` 兜底，但 `out["dist"]` 是**裸赋值**。`models/live_hitbox.json` 实测就是 `"ok": false, "dist": 0.0`；只要 `hb` 非空但 `dist` 是 `None`（hb_live 写入失败/该帧没算），`live_state.json` 里本来就好的 `dist` 会被抹成 `None`，前端 `dist` 显示「—」，且没有任何日志说明是谁抹的。两行相邻、写法不一致，说明作者意识到了这层风险却只补了一处。

**怎么改**：与下一行统一：
```python
        if hb.get("dist") is not None:
            out["dist"] = hb.get("dist")
```

### M5 · 两套槽表不一致：`CD2_ORDER` 7 项 vs `CD_NM` 6 项 —— 口径漂移（确定）

`runtime/monitor.py:1235-1237`
```js
const CD2_ORDER=[['skill1','一技'],['skill2','二技'],['skill3','三技'],['sub','替身'],
                 ['summon','通灵'],['scroll','秘卷'],['attack','普攻']];
```
`runtime/monitor.py:1316-1317`（注释在 `:1315` 自称「只列 5 主槽 + 普攻」）
```js
const CD_NM=[['skill1','一技'],['skill2','二技'],['skill3','三技'],
             ['scroll','秘卷'],['summon','通灵'],['attack','普攻']];
```
另外 `runtime/monitor.py:1400-1401` 在 `render(s)` 内部**又定义了一份同名 `CD_NM`**（同样是 6 项，注释在 `:1398-1399` 解释了为什么不列变式/奥义）。

**为什么是问题**：`sub`（替身）在 `_cd2_brief()` 的 `CD2_SLOTS`（`:734`，7 项）、`cd_live` 的 `CFG_AID_SLOT`（含 `46:"sub"`）、`ui_cd.SLOT_ORDER`（7 项）里都存在，唯独「内存侧 CD 网格」不显示它。三处同名/近名常量各写一份，改一处漏两处，是「同一指标两个口径」的标准来源。附带问题：`CD_NM` 在 `:1316`（`renderLiveNums` 内）和 `:1400`（`render(s)` 内）重复定义，是两个不同函数作用域里的独立数据 —— 不会抛 `SyntaxError`，但意味着**改一处另一处不会跟着改**。

**怎么改**：`monitor.py` 里只保留**一份**权威槽表，其余全部由它派生：
```js
const CD_SLOTS=[['skill1','一技'],['skill2','二技'],['skill3','三技'],['sub','替身'],
                ['summon','通灵'],['scroll','秘卷'],['attack','普攻']];
const CD_NM = CD_SLOTS.filter(([k])=>k!=='sub');   // 若内存侧确实没有替身位，显式过滤并注释原因
```
删除 `:1400-1401` 的重复定义。同时在 `_cd2_brief()` 里 `assert tuple(k for k,_ in CD2_ORDER_py) == CD2_SLOTS`。

### M6 · `drawMap` 的坏值判据只查 x，`-12345` 哨兵能直接画到图上（确定）

`runtime/monitor.py:1526`
```js
const bad=v=>!v||v.length<3||!isFinite(v[0]);
```
`runtime/monitor.py:1539-1540`
```js
  ... (Math.abs(x)>8.6||dS<-5.2||dS>0.4) ...
  ... (dO<-5.6||dO>2.0) ...
```

**为什么是问题**：`bad()` 只看 `v[0]`（x）是否有限。而设备侧读失败时返回的哨兵是**整组同值**（`device/nrtread.c:93` `v = -12345.0f`；实测 `models/live_hitbox.json` 里 `opp.pos=[129686445.0302,129686445.0302,129686445.0302]`）。x 有限 ⇒ `bad()` 判好 ⇒ `uv()` 取 `v[2]`，结果被 `Math.abs(x)>8.6` 之类的越界判据兜住——**这次侥幸没画出来，但兜住它的是「越界判据」而不是「坏值判据」**；一旦哨兵落在阈值内（例如 `-5.2~0.4` 之间），就会当作真实坐标作图。

**怎么改**：把哨兵判定放到 `bad()` 里，且判「三轴同值」这个特征：
```js
const SENTINEL=-12345.0;
const bad=v=>!v||v.length<3||![0,1,2].every(i=>isFinite(v[i]))
        ||v.every(c=>Math.abs(c-SENTINEL)<1e-3)
        ||(Math.abs(v[0])>30||Math.abs(v[2])>30);   // 与后端 uv_of/_hb_uv 同口径
```

### M7 · `tickLive()` 的空 catch 吞掉一切（历史遗留，非本次新增）

`runtime/monitor.py:1800`
```js
  }catch(e){ /* 网络抖动忽略：慢循环还会把状态补齐 */ }
```

**为什么是问题**：注释的前提是「慢循环 3 s 后补齐」，但慢循环 `render(s)` 只重画 `slow` 那半边；`CUR.health.cd2` / `CUR.health.hb` / `CUR.health.live` 三者**只有 `tickLive` 会写**（`:1782-1784`）。因此只要 `renderCd2`/`drawMap` 里抛一次 `TypeError`（例如 `o.total.toFixed` 遇到字符串），200 ms 循环就**永久停在旧值**，面板看起来「只是不刷新」，控制台里一行都不打。

**为什么不算本次新增**：旧版 `.tmp/pcd_backup_monitor.py:1648` 逐字相同（已 diff 确认）。**但新增的 `renderCd2` 让这条路径更容易被触发**（多了一个渲染函数、多了 `d.hz.toFixed(1)` 这类对类型敏感的操作）。

**怎么改**：至少把错误计数打到页面上：
```js
  }catch(e){
    window.__liveErr=(window.__liveErr||0)+1;
    if(window.__liveErr<3||window.__liveErr%50===0) console.error('[live]',e);
  }
```
并在健康表里显示 `__liveErr`。

### M8 · `/api/live` 异常仍返回 HTTP 200（历史遗留，非本次新增）

`runtime/monitor.py:1831-1834`
```python
        except Exception as e:
            body = json.dumps({"err": "%s: %s" % (type(e).__name__, str(e)[:200]), ...
        self.send_response(200)
```

**为什么是问题**：前端 `runtime/monitor.py:1779 if(L.err){ return; }` 会直接 return，不更新任何数据、不报错。一个永久性后端异常（例如 `MODELS` 路径算错）会让面板**永远停在最后一次成功的那一帧**，看上去像是「游戏没动」。

**怎么改**：`send_response(500)` 用于真实异常，`200 + {"err":...}` 只留给「数据暂缺」；前端 `if(L.err){ setBanner(L.err); return; }` 把 err 显示出来。

---

## 2. `runtime/hp_fast.py`

### H1 · `find()` 的 hint 排序是死代码：`seg_lo` 只被读、从不被写 —— 静默失效（确定）

`runtime/hp_fast.py:198-204`
```python
    hint = None
    try:
        hint = int(jload(SIDE_JSON).get("seg_lo") or 0) >> 32
    except Exception:
        hint = None
    if hint:
        cands.sort(key=lambda x: (0 if (x[0] >> 32) == hint else 1, x[2]))
```
`runtime/hp_fast.py:264-276`（唯一的写者）
```python
    if a.write:
        data = {"pid": int(r.get("pid") or 0), "self": ..., "opp": ...,
                "how": ..., "side_src": ..., "read_mb": ..., "sec": ..., "t": ...}
```

**为什么是问题**：全项目 grep `seg_lo`，作为 `hp_side.json` 字段出现的**只有** `runtime/hp_fast.py:200` 这一处读取；`--write` 写盘字段列表里没有它，其它 `hp_side.json` 写者（`probe` 脚本）也没有。实测 `models/hp_side.json` 现在的内容：
```
{"pid": 13956, "self": 130084655869376, "opp": 130084656095584, "how": "技能探针(单张掉血)", "t": 1794807076.1911068}
```
确实无 `seg_lo` ⇒ `hint` 恒 `None` ⇒ `if hint:` 恒假 ⇒ **排序整段是死代码**，`find()` 每次仍按 `x[2]`（段大小）从头扫。作者写了「★ 上次命中的段如果给了前缀线索，先扫同一地址前缀 —— 通常第一段就中」这条注释，但从未接线。

**怎么改**：在 `--write` 的 `data` 里补上：
```python
        "seg_lo": int(r["self"]) & ~0xFFFFFFFF,   # 或显式记录命中段的 lo
```
（若 `find()` 返回结构里没有段 lo，就在 `scan_seg` 命中时把 `lo` 一起带出来放进 `hits` 元素，再回填到返回值。）同时把 `hint` 的判据从 `if hint:` 改成 `if hint is not None:`——`>>32` 对低地址可能算出 0，`if hint:` 会把「段号 0」当没有。

### H2 · `scan_seg()` 对 `rd()` 的 None/短读静默跳过 —— 静默失效（确定）

`runtime/hp_fast.py:110-112`
```python
        buf = A.rd(pid, a, n)
        G.spend(n, "hp_fast")
        if buf and len(buf) >= 0x200:
```

**为什么是问题**：`A.rd()` 在 `su` 失败、段被 unmapped、`toybox dd` 短读等情况下会返回 `None` 或不足 `0x200` 的短 buffer（`runtime/addr_live.py:353-355`、`:375-376`）。这里**不计数、不打日志、不返回错误**，直接 `a += n` 走过。最终 `find()` 返回 `{"self": None, "opp": None, "how": "hp_fast(未凑齐)", "seen": [...]}`，调用方只能看到「没找到」，看不到「读全失败了」。而且 `G.spend(n, ...)` 在**读失败时也照记预算**（`:111` 在 `:112` 之前），会让预算闸以为已经读过。

**怎么改**：
```python
        buf = A.rd(pid, a, n)
        if not buf:
            bad_chunks += 1
            a += n
            continue
        G.spend(len(buf), "hp_fast")        # 按实际读到的字节记
        if len(buf) < 0x200:
            short_chunks += 1
            a += n
            continue
```
并把 `bad_chunks` / `short_chunks` 放进 `find()` 的返回值；`main()` 在非零时打印一行 `[hp_fast] 读取失败 N 块 / 短读 M 块`。

### H3 · `verify_cache()` 的「全 0」判定 —— **审查通过，未发现误判**

`runtime/hp_fast.py:170`
```python
        if mx != HP_FULL or cu is None or not (0 <= cu <= mx):
            return None
```
`runtime/hp_fast.py:190-191`
```python
        c = verify_cache(pid)
        if c:
```

**任务点名要核实这一条。结论：这里没问题。** 理由：
1. `verify_cache()` 成功时返回 **dict**（`runtime/hp_fast.py:177-184`），失败返回 **None**；`if c:` 对 dict 恒真、对 None 恒假 ⇒ 能正确区分。
2. 值域是 `0 <= cu <= mx`，**包含 `cu == 0`**。`cu == 0` 恰好是「血被打空」这个合法状态（本项目的真值目标），不会被判成失败。
3. `cu is None` 单独判了，所以「读到 0x7BADBAD」这种毒值**不会被这里拦下**——它会落在 `0 <= cu <= mx` 之外（207477933 > `HP_FULL` 3105960），因此 `mx != HP_FULL` 不一定触发，但 `cu <= mx` 会触发 ⇒ 实际返回 None。**这是巧合式正确**：靠的是毒值恰好大于 HP 上限。这一点要写进 §8，因为它依赖「HP_FULL 永远小于 0x7BADBAD」这个未经断言的假设。

**建议加固**（不改逻辑，只加断言）：
```python
        if cu == 0x7BADBAD or mx == 0x7BADBAD:
            print("[hp_fast] 读到设备毒值 0x7BADBAD，判定为读失败", flush=True)
            return None
```

---

## 3. `runtime/devguard.py`

### D1 · `check()` 只要 pid 没变就 return True，永不查崩溃日志 —— 静默失效（确定）

`runtime/devguard.py:244-258`
```python
def check(pid, why=""):
    ...
    p = game_pid()
    if p and p == int(pid):
        return True
    hits = crashed_since(int(pid))
```

**为什么是问题**：文件头 `runtime/devguard.py:43` 明确承诺「另加两条现场检查：调用前 `game_alive()`，调用后 `crashed_since(pid)`」。实现却在 pid 相同时**提前返回**，`crashed_since()` 只有 pid 变化后才执行。

后果：本项目的真实场景是「读内存把游戏搞崩了，游戏被系统/加速器自动重开」——`am_crash` 里有记录，但新 pid 未必与旧 pid 不同（pid 会复用），此时 `p == int(pid)` 成立 ⇒ `return True` ⇒ **「把游戏读崩了」被判为「一切正常」**。这与项目背景里 `process_vm_readv 大读招 TP（am_crash Native SIGSEGV，pid 2121 → 29888）` 的历史事故直接冲突。

**怎么改**：先查日志再判 pid：
```python
def check(pid, why=""):
    hits = crashed_since(int(pid))          # 先查，pid 相同也要查
    p = game_pid()
    if hits:
        for ts, tag, line in hits[:6]:
            print("[guard] ✘ 该 pid 有崩溃记录 %s %s %s" % (ts, tag, line))
        return False
    if p and p == int(pid):
        return True
    print("[guard] ✘ 游戏 pid 变了：老 %s 新 %s（%s）" % (pid, p, why))
    return False
```

### D2 · `assert_safe()` 的第二条阈值判据数学上不可达 —— 死代码（确定）

`runtime/devguard.py:229-234`
```python
    if n > MAX_CHUNK:
        raise Unsafe("单块 %d B > MAX_CHUNK %d B（%s）—— 拆成 8 MB 以下再读" ...)
    if n > MAX_CALL:
        raise Unsafe("单调用 %d B > MAX_CALL %d B（%s）—— 分批" ...)
```
常量：`runtime/devguard.py:81-82`
```python
MAX_CHUNK = 8 * MB          # 8 MB
MAX_CALL = 640 * MB         # 640 MB
```

**为什么是问题**：`MAX_CALL (640 MB) > MAX_CHUNK (8 MB)`，任何 `n > 640 MB` 必然先满足 `n > 8 MB` 被第一条拦下。第二条 `raise` **永远不可达**，其存在只制造「有两道防线」的假象。且两条的报错文案互相矛盾——第一条说「拆成 8 MB 以下」，也就是说这个函数实际语义是「单块 ≤ 8 MB」，那 `MAX_CALL` 这道「单调用」闸根本不该放在**同一个 `n`** 上比，应该拿「窗口累计」比（那里已经有 `WIN_MAX`）。

**怎么改**：删掉 `MAX_CALL` 判据，或改成比较累计：
```python
    if n > MAX_CHUNK:
        raise Unsafe(...)
    used = win_used()
    if used + n > MAX_CALL:      # 单调用给 640 MB 的空间，但累计不能超
        raise Unsafe(...)
```

### D3 · 唯一的接线段只有 `guarded()`，而 `guarded()` 默认拦不住；`assert_safe()` 零调用（确定）

先把「到底有没有人用」查清（grep `assert_safe|DG\.check\(|\.verdict\(|DG\.guarded|devguard as`，排除 `devguard.py` 自身）：

| 入口 | 生产调用者 | 说明 |
|---|---|---|
| `assert_safe()` | **无** | 只出现在 `runtime/devguard.py:48/50/57` 的**模块 docstring 用法示例**里 |
| `check()` | `runtime/devguard.py:294-295`（`guarded.__exit__`） | 间接，只在这一处 |
| `guarded()` | `runtime/orb_mem.py:174` | `with DG.guarded(pid, ORB_SCAN_MAX_MB, "orb_mem.locate"):` |
| `verdict()` | `runtime/orb_mem.py:118` | `v = DG.verdict()` |
| `spend()` | `runtime/hp_fast.py:111` | `G.spend(n, "hp_fast")`（只记账） |

**为什么是问题**：唯一真正的接线段是 `runtime/orb_mem.py:173-174`：
```python
        import devguard as DG
        with DG.guarded(pid, ORB_SCAN_MAX_MB, "orb_mem.locate"):
```
而 `DG.guarded()` 的签名是 `__init__(self, pid=None, est_mb=0.0, why="", allow_big=True)`（`runtime/devguard.py:264`），这次调用**没传 `allow_big`，取默认 `True`**。于是 `runtime/devguard.py:282-283` 那道唯一的硬闸：
```python
        if self.est_mb >= 512 and not self.allow_big:
            raise Unsafe("大扫被禁（%s，%.0f MB）" ...)
```
**永不触发**（`est_mb=ORB_SCAN_MAX_MB=900.0 >= 512` 满足，但 `allow_big=True`）。剩下的 `runtime/devguard.py:276-281` 只在窗口累计超 `WIN_MAX=1500 MB` 时 print + `sleep(8)`，然后**照读**。而能真正在一开始就拒绝 900 MB 单次读的 `assert_safe()`（`runtime/devguard.py:236-239` 的 `used + n > WIN_MAX → raise`）**零调用者**。

合起来的实际语义：**「900 MB 的受控重定位」这道闸，在窗口已经读了 1400 MB 时仍然会执行**，只是先睡 8 s。这与 `runtime/orb_mem.py:121-124` 自己写的判据不一致：
```python
        want = ORB_SCAN_MAX_MB
        used = float(v.get("win_mb") or 0.0)
        if used + want > 1500.0:
            return False, "窗口已读 %.0f MB + 预估 %.0f MB 超 1500 MB" % (used, want)
```
这条 `_scan_allowed()` 里**是对的**（`used + want > 1500` 就返回 False）。但 `_scan_allowed()` 与 `guarded()` 是两道独立检查，`guarded()` 并不复用它的结论——所以「闸门正确性」依赖调用方**先**调 `_scan_allowed()`。`runtime/orb_mem.py:164-168` 确实先调了，因此**当前路径是对的**；但这条正确性没有被任何断言或结构保证，任何新调用方只要直接 `with DG.guarded(...)` 就会绕过它。

**这是「18 次静默失效」的第 19 例变体**：不是「功能悄悄失效」，而是「功能的默认值让它在唯一的使用点失效」。

**怎么改**：
1. `guarded.__init__` 的 `allow_big` 默认改成 `False`（fail-closed），并让 `runtime/orb_mem.py:174` 显式传 `allow_big=True` 时才放行——这样「放行 900 MB」变成一个必须写出来的决定；
2. `__enter__` 超窗时不要 `sleep` 后继续，改成 `raise Unsafe`；
3. 把 `assert_safe(nbytes)` 接到 `runtime/orb_mem.py:174` 的 `with` 之前：
   ```python
   DG.assert_safe(int(ORB_SCAN_MAX_MB * DG.MB), "orb_mem.locate")
   ```
4. 接完线跑一次 `py -u runtime/devguard.py verdict` 看账本是否真的在动。

### D3b · `orb_mem._scan_allowed()` 对 `ImportError` 是 fail-open（跨文件，P0 级）

`runtime/orb_mem.py:116-132`
```python
    try:
        import devguard as DG
        v = DG.verdict()
        ...
    except ImportError:
        pass
    except Exception as e:
        return False, "devguard 检查异常 %r" % (e,)
    return True, ""
```

**为什么是问题**：`except ImportError: pass` 之后**直接落到 `return True, ""`**（`:132`）。也就是说只要 `devguard.py` 不在 `sys.path` 上（打包漏文件、改名、`runtime/` 没进路径），三道闸**全部静默失效**，`_scan_allowed()` 返回「允许」，然后 `runtime/orb_mem.py:174` 里那句 `import devguard as DG` 也会抛——但被 `:177-179` 的 `except Exception` 兜住并 `return None`：
```python
    except Exception as e:
        print("[orb_mem] 受控重定位被拒/失败 %r → 返回 None" % (e,), flush=True)
        return None
```
即：**少了 `devguard.py` 这个文件，行为从「受控重定位」变成「直接不做」，且日志只写「被拒/失败」，看不出是缺文件**。注意 `except ImportError: pass` 与 `except Exception: return False` 的**方向相反**——一个 fail-open，一个 fail-closed，同一段里两种策略。

**怎么改**：
```python
    except ImportError as e:
        return False, "devguard 缺失（%r）—— 预算闸无法工作，拒绝大扫" % (e,)
```

> 这一条严格说不在 7 文件范围内（`orb_mem.py` 未被列入审查范围），但它是 `devguard.py` 唯一的生产接线段，不写出来就等于「devguard 审查通过」。**建议 Lead 把 `runtime/orb_mem.py:110-179` 也纳入下一轮审查。**

### D4 · `guarded.__enter__` 超窗只 print + sleep，不抛 —— 闸门名义存在（确定）

`runtime/devguard.py:276-283`
```python
        if used + self.est_mb * MB > WIN_MAX:
            wait = COOLDOWN_S if used else 0.0
            print("[guard] 窗口已读 %.0f MB，本次预估 %.0f MB —— 先等 %.0f s" ...)
            if wait:
                time.sleep(wait)
        if self.est_mb >= 512 and not self.allow_big:
            raise Unsafe(...)
```

**为什么是问题**：超窗只睡 8 s 就继续（`COOLDOWN_S = 8.0`），**完全不阻止**这次大读；真正能 `raise` 的第二条要求 `not self.allow_big`，而 `runtime/devguard.py:264 __init__(..., allow_big=True)` 的默认值是 `True` ⇒ **默认配置下这条永不触发**。合起来：`guarded()` 的默认行为是「记录 + 等 8 秒 + 照读」。

**怎么改**：把默认改成 `allow_big=False`；超窗要么 `raise Unsafe`（fail-closed），要么至少 `print` 到 stderr 并 `mark_big()`，让 `verdict` 里能看到。

### D5 · `since_last_scan(scan_mb_floor=512.0)` 形参从未使用 —— 死参数（确定）

`runtime/devguard.py:146-152`
```python
def since_last_scan(scan_mb_floor=512.0):
    """距离上一次「大扫」过去了多少秒。None = 从没扫过。"""
    d = _load()
    last = d.get("last_big") or 0
    if not last:
        return None
    return max(0.0, _now() - float(last))
```

**为什么是问题**：`scan_mb_floor` 在函数体里**一次都没出现**。「多大的扫才算大扫」这个语义参数完全无效——函数签名在骗调用方。`mark_big()` 的调用点（`runtime/devguard.py:289-290`）另有一道 `if self.est_mb >= 512:` 硬编码阈值，与形参同名同义却是两处独立数字。

**怎么改**：要么用起来（`if d.get("last_big_mb", 0) < scan_mb_floor: return None`），要么删掉形参。

### D6 · `_sh()` 吞异常返回空串 ⇒ `game_alive()` 把「adb 挂了」判成「游戏没跑」（确定）

`runtime/devguard.py:168-174`（`_sh`）+ `:177-188`（`game_pid/game_alive`）+ `:240-241`
```python
    if not game_alive():
        raise Unsafe("游戏进程不在（%s）—— 先重启游戏再读")
```

**为什么是问题**：`_sh()` 的写法是 `except Exception: return ""`，`pidof` 因为 adb 服务端起不来而失败时返回空串 ⇒ `game_pid()` 返回 `None` ⇒ `game_alive()` 假 ⇒ `assert_safe()` 抛「游戏进程不在」。**把基础设施故障误报成游戏状态**，而且误报方向是「更安全」（拒绝读），所以平时不会有人注意到它报错报得不对——直到某次 adb 抖动导致整条链路停摆。

**怎么改**：让 `_sh()` 返回 `(ok, text)`，`game_alive()` 三态：`True` / `False` / `None`（探测失败），`assert_safe` 对 `None` 抛专门文案 `Unsafe("无法确认游戏状态（adb 探测失败）")`。

---

## 4. `runtime/addr_live.py`

### A1 · 设备侧毒值 `0x7BADBAD` 在 Python 侧被当成合法数值 —— 全项目最深的静默失效（确定）

`device/nrtread.c:74`
```c
        if (vm_read(g_pid, a, &v, 4) != 4) v = 0x7BADBAD;
```
`device/nrtread.c:93`
```c
        if (vm_read(g_pid, a, &v, 4) != 4) v = -12345.0f;
```
`runtime/addr_live.py:394-401`
```python
def q64(p, a):
    b = rd(p, a, 8)
    return struct.unpack("<q", b)[0] if len(b) == 8 else None
```

**为什么是问题**：设备侧在**读失败时返回假值而不是错误**（`0x7BADBAD = 207477933`；浮点是 `-12345.0`）。协议上根本没有「这次读失败了」的通道——`R` 命令的回应永远是一串十六进制数。于是：
- `q64()` 拿到 `0x7BADBAD` 会 `unpack` 成 `207477933`，**不返回 None**；
- `i32()` 同理；
- `read_f32()` 拿到 `-12345.0`，下游 `runtime/fld_scan.py:60 SENT = -12345.0`、`runtime/pos_live.py:185`、`runtime/dashboard.py:268-269` 都在**事后猜哨兵**，而不是从协议层拿到「失败」。

这就是为什么本项目的坐标会出 `models/live_hitbox.json` 里 `opp.pos=[129686445.0302, 129686445.0302, 129686445.0302]` 这种天文值，也是 §0 里所有「静默失效」的公共底座。

**怎么改**（按代价从低到高）：
1. **不改编协议**，在 Python 侧统一过滤：新增 `_TOXIC = {0x7BADBAD, -12345}`，让 `q64/i32/read_i32` 在返回值命中时 `return None` 并累加一个全局计数器 `_TOXIC_HITS`；`monitor.health()` 把计数器暴露出来。
2. **改编协议**（推荐）：`device/nrtread.c:74` 改成把失败位写进回包，例如失败输出 `"E"`，客户端 `_cmd_once` 遇到 `E` 抛 `RuntimeError`（现有 `_retry` 会重连一次，语义正好）。
3. 无论哪种，都要在 `docs/` 里把「`0x7BADBAD` / `-12345` 是读失败」写成正式契约，避免下一个人再写一套哨兵猜测。

### A2 · `_load_tf_sides()` 第一档以真实 pid 为准（**正确**），第二档无 pid 校验（**缺陷**）

`runtime/addr_live.py:903-912`
```python
    _cur = None
    try:
        _cur = int(pid())
    except Exception:
        _cur = None
    if not _cur:
        try:
            _cur = int(d.get("pid") or 0) or None
```

**任务点名要核实「现在到底以谁为准」。结论：以真实 pid（`pid()`）为准，addr_live 缓存 pid 只在前者拿不到时兜底。** 这是修好的那次（注释 `:898-902` 记录了旧 bug：`_cur = int(d.get("pid")) or None; _cur = _cur or int(pid())` —— 缓存里有 pid 就永远不问真实 pid）。验证：
- `runtime/addr_live.py:929 if t and (_cur is None or int(t.get("pid") or 0) == _cur):` —— 真实 pid 与 `transform.json` 的 pid 必须相等才采用；
- `models/transform.json` 的 `pid=13956` 与 `models/addr_live.json` 的 `pid=13956` 当前一致，符合预期。

**但第二档仍然没有 pid 校验**：
`runtime/addr_live.py:945-949`
```python
    # ── 二、退回 addr_live 自己的缓存（pid 会由 from_tf 的自证拦住）──
    if d.get("self") and isinstance(d.get("self"), dict) and d["self"].get("tf"):
        out = {"pid": d.get("pid"), "self": d["self"].get("tf"),
               "opp": (d.get("opp") or {}).get("tf")}
        return out
```

**为什么是问题**：注释的辩护是「pid 会由 from_tf 的自证拦住」。但自证（`runtime/addr_live.py:853-868` 的 `one()`）需要**至少一次成功的读**；而在 A1 的毒值世界里，读失败会返回 `207477933` 这类合法数值，`kname()` 可能因为读到一个「看起来像字符串指针」的毒值而返回垃圾而不抛异常。也就是说「自证」建立在「读一定诚实」这个前提上，而这个前提恰好被 A1 破坏了。这正是注释 `:914-919` 自己描述过的旧事故（「游戏重启 29888 → 2497 后读到上一次的 tf，白等 10.5 s」）同一个类，换了个位置复发。

**怎么改**：第二档也加 pid 校验，不匹配就返回 `{}`：
```python
    if d.get("self") and isinstance(d.get("self"), dict) and d["self"].get("tf"):
        if _cur is not None and int(d.get("pid") or 0) != _cur:
            return {}                      # 缓存属于上一个进程，直接作废
        ...
```

### A3 · `from_tf()` 的 pid 优先级与 `_load_tf_sides()` 相反 —— 口径不一致（确定）

`runtime/addr_live.py:843-844`
```python
    if p is None:
        p = st_tf.get("pid") or _PIDC.get("v") or pid(soft=True)
```
对照 `runtime/addr_live.py:903-907`（`_load_tf_sides` 里真实 pid 优先）。

**为什么是问题**：同一个模块里两个函数对「谁是权威 pid」的口径相反。`from_tf()` 优先信 `transform.json` 的 pid，`_load_tf_sides()` 优先信 `pid()`。当前 `models/` 两边 pid 都是 13956，所以看不出问题；一旦游戏重启、`transform.json` 尚未刷新，`from_tf()` 会拿旧 pid 去读，`runtime/addr_live.py:847-851` 的 `int(st_tf["pid"]) != int(p)` 校验又因为 p 本身就取自 st_tf 而**恒成立**（自己和自己比），等于没有校验。

**怎么改**：`from_tf()` 改成先取真实 pid，只有拿不到时才用 `st_tf.get("pid")`：
```python
    if p is None:
        p = pid(soft=True) or st_tf.get("pid") or _PIDC.get("v")
```
这样 `:847-851` 的校验才有意义。

### A4 · `one()` 里 opp 失败只降级成 `n_actors=1`，调用方无从得知 —— 静默降级（确定）

`runtime/addr_live.py:870-883`
```python
    s = one(st_tf["self"]) if st_tf.get("self") else None
    o = one(st_tf["opp"]) if st_tf.get("opp") else None
    if not s:
        print("[tf] self 侧 tf=%#x 反指针不自证" % st_tf["self"])
        return None
    ...
    st = {..., "n_actors": 2 if o else 1, ..., "opp": o or dict(empty)}
```

**为什么是问题**：self 侧失败 → 整条放弃（有 print）；opp 侧失败 → **静默**写入全 0 的 `opp`。下游 `addr_live._valid()` 会因为 `opp.actor == 0` 而走 `return "self"`（`:805-808`），最终表现为「敌方信息一直空着」，而日志里只有一句 `from_tf` 成功。实测 `models/addr_live.json` 现在是 `n_actors=2`（好），但只要 opp 侧的 `kname()` 返回 `None` 一次，就会静默变成 `n_actors=1`。

**怎么改**：opp 失败时也 print 一行，并把 `opp` 的错误原因写进 `st["opp_why"]`：
```python
    if not o and st_tf.get("opp"):
        print("[tf] opp 侧 tf=%#x 反指针不自证 → 敌方信息置空" % st_tf["opp"])
        st["opp_why"] = "from_tf: opp self-check failed"
```
`monitor.health()` 的 transform 块把 `opp_why` 透出来。

### A5 · `TF_SIG_OFF` 减法方向 —— **实测验证正确，未发现问题**

`runtime/addr_live.py:98`
```python
TF_SIG_OFF = TF_DISPLAY      # 0x20
```
`runtime/addr_live.py:931`
```python
            _off = 0 if t.get("tf") or not t.get("probe") else TF_SIG_OFF
```
`runtime/addr_live.py:937`
```python
                    out[side] = (int(v, 16) if isinstance(v, str) else int(v)) - _off
```

**实测**（离线读 `models/`，未连设备）：
- `models/transform.json`：`self_t="0x764ec7937260"`、`probe="dd_sig9"`、**无 `tf` 字段** ⇒ `_off = 0x20`；
- `0x764ec7937260 - 0x20 = 0x764ec7937240 = 130080727855680`；
- `models/addr_live.json` 的 `self.tf = 130080727855680` —— **完全相等**；
- `opp_t="0x764eaf4c26e0" - 0x20 = 130080320530112`，等于 `addr_live.json` 的 `opp.tf = 130080320530112` —— **完全相等**。

⇒ `TF_SIG_OFF` 的方向（从 sig9 命中点回到真实 tf 要**减**）与 `prog/locate2.py:216-217` 写 `self_t=hex(self_addr)`（命中地址）的约定一致。**这一段没问题。**

**但有一个相邻的坑**（不算 addr_live 的 bug，记在这里因为 `_load_tf_sides` 是受害者）：
`runtime/pos_mem.py:79-83`
```python
def save(pid, st, ot):
    with io.open(CACHE, "w", encoding="utf-8") as f:
        json.dump({"pid": pid, "self_t": "0x%x" % st, "opp_t": "0x%x" % ot}, f, ...)
```
它写 `transform.json` 时**不写 `probe`**。于是 `:931` 的 `not t.get("probe")` 为真 ⇒ `_off = 0` ⇒ 若那个地址其实是 sig9 命中点，就会**静默错 0x20 字节**。当前 `models/transform.json` 的写者是 `prog/locate2.py`（写了 `probe: "dd_sig9"`），所以现在是对的；`pos_mem.save()` 一旦被跑到就会把这个不变量破坏掉。
**怎么改**：`pos_mem.save()` 补 `"probe": "pos_mem"`（并让 `_load_tf_sides` 对未知 probe 视为「已是真实 tf」需要显式列出白名单，而不是靠「probe 缺失 = 无需还原」这种隐式规则）。

### A6 · `maps()` 失败返回 `[]`，与「0 段」不可区分（确定，也是 §5 的上游）

`runtime/addr_live.py:275-282`
```python
    txt = _run(["exec-out", "su -c 'cat /proc/%d/maps'" % int(p)]).decode("utf-8", "replace")
    rows = []
    for ln in txt.splitlines():
        m = re.match(r"([0-9a-f]+)-([0-9a-f]+)\s+(\S{4})\s+\S+\s+\S+\s+\S+\s*(.*)$", ln)
        if m:
            rows.append((int(m.group(1), 16), ...))
    return rows
```

**为什么是问题**：`su` 没有 root 权限、`/proc/<pid>/maps` 被 SELinux 挡、`pid` 已退出——三种情况都让 `txt` 为空 ⇒ `rows == []` ⇒ 调用方（`_load_tf_sides` 之外的 `ui_component._rw_segs`、`hp_fast.heap_candidates`、`klass_index`）全都得到「没有段」。而「没有段」在这些地方都是**合法的、正常的**结果（比如段确实被过滤光了），于是没人会怀疑权限。

**怎么改**：区分「命令失败」与「无匹配行」：
```python
    ok, txt = _run_ok(["exec-out", "su -c 'cat /proc/%d/maps'" % int(p)])
    if not ok:
        raise RuntimeError("maps 读取失败（su/权限/进程已退出）pid=%s" % p)
```
或返回 `None` 表失败、`[]` 表真空，并在每个调用点显式处理。

---

## 5. `runtime/ui_component.py`

### U1 · `_meta_range()` 用 `(0, 0)` 表达四种完全不同的失败 —— 静默失效（确定，§0 第 2 条）

`runtime/ui_component.py:271-301`
```python
def _meta_range(rd):
    """当前进程的 il2cpp 类元数据区间。从 self.actor 的 klass 指针反推。

    ★ 2026-11-16：原来四处写死 0x718a00000000..0x718a40000000，
      游戏重启后堆换到 0x764e*，该区间 0 段 → locate 扫 0 段、
      校验恒 false → UC.read() 恒 {}、角色技能全「—」。
      元数据段每次重启都换，只能实测；actor 的 klass 一定落在里面。
    """
    import addr_live as A
    pid = rd.pid()
    if _META["pid"] == pid and _META["lo"]:
        return _META["lo"], _META["hi"]
    a = None
    try:
        st = A._load()
        a = ((st.get("self") or {}).get("actor")) or 0
    except Exception:
        a = 0
    if not a:
        return 0, 0
    try:
        k = A.q64(rd, int(a))
    except Exception:
        k = 0
    if not k or k < 0x1000:
        return 0, 0
    for lo, hi, p, nm in A.maps(pid):
        if lo <= k < hi:
            _META.update(pid=pid, lo=lo, hi=hi)
            return lo, hi
    return 0, 0
```

**回答任务点名的两个问题**：
- **`_meta_range()` 在没有 maps 权限时返回什么？** → `(0, 0)`。走到 `for lo, hi, p, nm in A.maps(pid)` 时，`A.maps()` 因为没有权限返回 `[]`（见 A6），循环零次，落到 `runtime/ui_component.py:301 return 0, 0`。
- 另外三条路径也返回 `(0, 0)`：`addr_live.json` 里没有 `self.actor`（`:289-290`）、`q64` 读失败或读到小值（`:295-296`）、klass 指针落在所有段之外（`:301`）。

**为什么是问题**：**四种失败语义完全不同、修复动作完全不同，却共用同一个返回值，且一行日志都不打**。更糟的是 docstring `:274-277` 自己写明「该区间 0 段 → locate 扫 0 段、校验恒 false → UC.read() 恒 {}、角色技能全「—」」——**作者精确记录了这个失效形态，然后在新实现里用了一种同样无法区分的表达**。等于把 bug 从「写死区间」搬到了「返回值含义」。

### U2 · `_rw_segs()` 段数为 0 时返回 `[]`，`locate()` 静默扫 0 段（确定）

`runtime/ui_component.py:304-314`
```python
def _rw_segs(rd, min_mb=0.0625, max_mb=512.0):
    """全部 rw 段（不再用地址区间猜，靠结构校验把关）。"""
    import addr_live as A
    out = []
    for lo, hi, p, nm in A.maps(rd.pid()):
        if not p.startswith("rw"):
            continue
        mb = (hi - lo) / 1048576.0
        if min_mb <= mb <= max_mb:
            out.append((lo, hi))
    return out
```

**回答任务点名的第三个问题**：**返回 `[]`（不是 `None`）**。

`runtime/ui_component.py:138-173`（调用方）
```python
    segs = _rw_segs(rd, min_mb=0.25, max_mb=512.0)
    segs.sort(key=lambda x: x[1] - x[0])
    ...
    for lo, hi in segs:
        ...
            try:
                b = rd.block_bin(lo + off, n)
            except Exception:
                continue
    ...
    if best is None or best_n < 6:
        if verbose:
            print("[locate] 未找到有效组件")
        return None
```

**会不会让 `locate()` 静默扫 0 段然后返回空？会，而且是完全静默的。** 链式：
`A.maps()` 失败 → `[]` → `_rw_segs()` 返回 `[]` → `for lo, hi in segs` 零次 → `nread == 0`、`hits == []` → `best is None` → 打印 **`[locate] 未找到有效组件`** 并 `return None`。
这条日志与「扫了 1000 MB 但 pm 一处没命中」**完全同形**。注意 `:162-164` 那条 `print("[locate] %.0fMB / %.1fs  pm 命中 %d 处")` 只在有命中时打，所以 0 段时**连 `nread=0` 这个决定性数字都不会被打印出来**。

**怎么改**（U1/U2 一起）：
```python
    segs = _rw_segs(rd, ...)
    if not segs:
        raise RuntimeError("[locate] rw 段数为 0（maps 读取失败或无匹配段）pid=%s" % rd.pid())
    if verbose:
        print("[locate] 候选 %d 段 / %.0f MB" % (len(segs), sum(h-l for l,h in segs)/1048576.0))
```
并且让 `_meta_range()` 返回 `(lo, hi, why)`，`why` 取 `"cache" / "no-actor" / "no-maps" / "klass-out-of-range" / "ok"` 之一。

### U3 · `_cached()` 拿 `(0, 0)` 做区间判断，恒 False ⇒ 缓存永久失效（确定）

`runtime/ui_component.py:335-350`
```python
        c = json.load(open(CACHE, "r", encoding="utf-8"))
        if c.get("pid") != rd.pid():
            return None, []
        base = int(c["base"], 16)
        meta_lo, meta_hi = _meta_range(rd)
        ...
        if not (meta_lo <= (b.get_i64(base) or 0) < meta_hi):
            return None, []
```
（`:335` 的 `open()` 没有 `with`，是裸 `open`，句柄靠 GC —— 顺带记一笔。）

**为什么是问题**：`meta_lo == meta_hi == 0` ⇒ `0 <= x < 0` **恒 False** ⇒ 不管 `base` 对不对，一律 `return None, []`。于是：
- `models/ui_component_cache.json` **不存在**（实测），`_cached()` 第一行 `json.load` 就抛 `FileNotFoundError`，被 `:365-366 except Exception: return None, []` 吞掉；
- 即便文件存在，只要 `_meta_range()` 返回 `(0,0)`，缓存也永远校验失败。

`:354-362` 的 extra_slots 校验用同一对 `meta_lo/meta_hi`，因此 **extra 恒为空**。

### U4 · `read()` 在 `allow_locate=False` 时每拍 `return {}`，零日志（确定，链条终点）

`runtime/ui_component.py:525-533`
```python
    base, extra = _cached(rd, pm)
    if base is None:
        if not allow_locate:
            return {}
        base = locate(rd, st, sec=locate_sec, max_mb=locate_max_mb, verbose=True)
        _, extra = _cached(rd, pm)
    if not base:
        return {}
```

**为什么是问题**：这是 U1+U2+U3 的终点。轮询线程用 `allow_locate=False` 调 `read()`（正确设计：不能在采样线程里扫 1500 MB），于是每一拍都走 `:526-528 return {}`。面板上「角色技能全 —」的最终呈现就是这个 `{}`，而**代码路径上没有任何一处会说「因为没定位到 base」**。用户看到的现象与 18 次静默失效里的第 4 类（「整体替换的数据流里插快路径 → 把慢路径的字段抹成空白」）一模一样。

**怎么改**：`read()` 的返回值从 `{}` 升级为带原因的结构，或至少加一行**限频**日志：
```python
    if base is None:
        if not allow_locate:
            _warn_limited("uc.read: 无 base 缓存（未定位/缓存失效），本次返回空", rd.pid())
            return {}
```
`_warn_limited()` 每 pid 每 30 s 只打一行。

### U5 · `_q8/_i4/_b1/_f4` 全部吞异常并返回 `0`/`None` —— 静默失效（确定）

`runtime/ui_component.py:59-63`
```python
def _q8(rd, a, o):
    try:
        return struct.unpack_from("<Q", rd.read_block(a + o, 8)[0], 0)[0]
    except Exception:
        return 0
```
`runtime/ui_component.py:66-70`
```python
def _i4(rd, a, o):
    try:
        return struct.unpack_from("<i", rd.read_block(a + o, 4)[0], 0)[0]
    except Exception:
        return None
```

**为什么是问题**：两个问题叠在一起：
1. `rd.read_block()` 返回 `(buf, bad)`，这里只取 `[0]`，**`bad` 被丢弃**。而 `read_block` 在读不到时会用 `0xFF` 填充（`runtime/nrtread.py:220 buf[off:off + n] = bytes([255]) * n`）——所以「读失败」在这里表现为 `0xFFFFFFFFFFFFFFFF`，不是异常。
2. `_q8` 的失败值是 `0`，与「读到 0」**完全不可区分**。`_pm()` 依赖 `_q8`，`_pm` 返回 0 会让 `locate()` 在 `:136-137` 直接 `return None`。

**怎么改**：让底层返回 `None` 表失败，别用 `0`：
```python
def _q8(rd, a, o):
    if not a or a < 0x1000:
        return None
    buf, bad = rd.read_block(a + o, 8)
    if bad or len(buf) != 8:
        return None
    return struct.unpack_from("<Q", buf, 0)[0]
```
调用点全部改用 `is not None` 判。

### U6 · `aid` 用 `None` 同时表示「指针无效」与「未读」 —— 静默失效（确定）

`runtime/ui_component.py:606`（L4 分支）
```python
        e["aid"] = b3.get_i32(e["sk"] + 0x20) if PS._is_ptr(e["sk"] or 0) else None
```

**为什么是问题**：`None` 表示「`sk` 指针无效」；但 `get_i32` 自己也可能因为读失败返回 `0`（见 U5），所以「aid = 0」既可能是「技能确实没有 actionID」也可能是「读失败了」。下游 `cd_live` 用 `aid` 查 `CFG_AID_SLOT`，`0` 查不到就静默跳过这个槽。

**怎么改**：三态：`None` = 指针无效，`-1` 或 `"unread"` = 读失败，其余为真值；或让 `Batch` 层统一暴露 `bad` 计数。

---

## 6. `runtime/cd_live.py`

### C1 · `build_snapshot()` 的 `"ok": True` 是硬编码常量（确定，§0 第 3 条）

`runtime/cd_live.py:502-504`
```python
    snap = {"t": round(time.time(), 3), "pid": read_pid(),
            "ok": True, "src": "vision", "hz": 0.0,
            "slots": slots, "why": why}
```

**为什么是问题**：见 §1 M2 的完整链条。这是整条 CD 真值链路的**唯一裁判位**，而它是常量。`snap["why"]` 里其实已经积累了「ninja xxx: no row in table」「remain > total -> inconsistent」等真实诊断，但 `ok` 从不反映它们。

**怎么改**：
```python
    usable = [k for k, v in slots.items() if v.get("remain") is not None]
    known  = [k for k, v in slots.items() if v.get("total") is not None]
    snap = {..., "ok": bool(usable) and bool(known),
            "usable": len(usable), "known": len(known), ...}
```

### C2 · `read_pid()` 只认 `int` 类型，`pid` 是字符串就静默跳过（确定）

`runtime/cd_live.py:413-418`
```python
def read_pid():
    for name in ("addr_live.json", "live_state.json"):
        d = _jload(os.path.join(MODELS, name))
        if isinstance(d, dict) and isinstance(d.get("pid"), int):
            return d["pid"]
    return None
```

**为什么是问题**：`_jload()` 是 `json.load`，JSON 里 `13956` 是 int、`"13956"` 是 str，取决于写者。当前 `models/addr_live.json` 写的是 int（`addr_live._save` 里 `st["pid"] = pid(...)`），所以现在是好的。但 `runtime/pos_mem.py` / `_fix_*.py` 这类脚本一旦写字符串，`read_pid()` 会**静默跳到下一个文件**，最终返回 `None`，`snap["pid"]=None`，而 `monitor._cd2_brief()` 的 `_pid_uniform` 会因为「pid 为 None 被 `uniq` 过滤」而不报错（见 M3）。

**怎么改**：
```python
        v = d.get("pid")
        if isinstance(v, bool):
            continue
        if isinstance(v, (int, str)) and str(v).strip().isdigit():
            return int(v)
```

### C3 · `main()` 的 5 个输入只在启动时算一次，运行中永不刷新（确定）

`runtime/cd_live.py:588-596`
```python
    table_path, table = find_table(a.table)
    resid = a.resid or read_resid()
    ninja_sec, ninja_path = ninja_cd_sec(resid)
    item_ids = read_item_ids()
    model = load_digit_model(a.digit_model)
```

**为什么是问题**：这 5 个都是「跟着游戏状态变」的东西：
- `resid`（当前忍者）——**换忍者就变**，而 `resid` 决定 `table_cd_sec()` 和 `ninja_cd_sec()` 的全部结果；
- `table`——`skill_cd_table.json` 若由别的进程生成，启动时不存在就永远是 `None`；
- `model`——数字识别模型重训后不生效。

后果：换忍者后 `cd_live` 仍然用旧忍者的 CD 表算 `total`，`remain/total` 比例全错，而 `why` 里不会有任何提示。实测 `models/` 里 `skill_cd_table.json` / `cd_digit_model.json` / `cd_item_ids.json` **都不存在**，所以现在启动就是全 None —— 一旦以后补上文件，这个「只读一次」的写法会造成「文件在但改了不生效」。

**怎么改**：把这几样放进循环里的**低频重读**（例如每 2 s 或每 N 拍一次），且 `resid` 变化时打一行 `[cd] resid 90464 → 90248_p，重载 CD 表`。

### C4 · `main()` 里写盘失败只 print 不退出，帧率统计继续（确定）

`runtime/cd_live.py:650-653`
```python
        try:
            write_atomic(OUT, snap)
        except Exception as e:
            print("[cd] 写文件失败：%s" % e)
```

**为什么是问题**：`write_atomic` 内部已经退避重试 8 次（`:512-549`），仍然失败说明是权限/磁盘/句柄泄漏级别的故障。这里 print 之后继续下一拍，`snap["hz"]` 继续上涨，`monitor` 侧只会看到「数据变旧」。**「写不进去」和「没采到」在下游完全同形。**

**怎么改**：连续失败 N 次（例如 30）后写一条显式的失败标记文件（`models/live_cd.err`）或把 `snap["why"]` 里塞 `"write_failed"`，让 `monitor._cd2_brief()` 能透出来。

### C5 · `CFG_AID_SLOT` 缺 39 / 47，注释承认但不报警（已知，记一笔）

`runtime/cd_live.py:132-135`
```python
# 照 panel_stats.CFG_AID_SLOT，但只保留 read_ui_cd 真有的 7 个槽
# （39=奥义、47=副秘卷 在本进程无对应按钮）
CFG_AID_SLOT = {4: "attack", 37: "skill1", 38: "skill2", 45: "skill3", 46: "sub"}
```

**为什么是问题**：这不是 bug（注释说清了），但是**口径漂移的种子**：`ui_cd.SLOT_ORDER` 有 `summon`/`scroll`（靠 item id 前缀 `920`/`93` 映射，见 `:139`），而 `CFG_AID_SLOT` 没有。三条来源（actionID、item id 前缀、UI 槽）用三套规则拼 7 个槽，任一条改了另外两条不会跟着改。

**建议**：把三套映射集中到 `runtime/obs_contract.py` 这类单一契约文件里，并加运行时一致性断言。

---

## 7. `runtime/nrtread.py`

### N1 · `read_u32()` / `read_f32()` 不分批，与设备侧 `MAXA 512` 冲突（确定）

`runtime/nrtread.py:161-171`
```python
    def read_u32(self, addrs):
        rep = self._cmd("R " + ",".join("%#x" % a for a in addrs))
        return [int(t, 16) & 0xFFFFFFFF for t in rep.split(",")]

    def read_f32(self, addrs):
        rep = self._cmd("R " + ",".join("%#x" % a for a in addrs))
        return [struct.unpack("<f", struct.pack("<I", int(t, 16) & 0xFFFFFFFF))[0]
                for t in rep.split(",")]
```
对照 `runtime/nrtread.py:148-159`（`read_i32` **做了分批**）
```python
    def read_i32(self, addrs):
        out = []
        for i in range(0, len(addrs), 200):
            ...
```

**为什么是问题**：设备侧 `device/nrtread.c:36 #define MAXA 512`，`:71` 的循环是 `p && n < MAXA`，`:90` 同理 ⇒ 超过 512 个地址**静默截断**（不报错，只是少返回）。`read_i32` 每批 200 所以安全，`read_u32`/`read_f32` 完全不设限 ⇒ **返回的 list 短于传入的 addrs，且调用方普遍用 `zip()` 配对 ⇒ 全面错位**。

实证：
- `runtime/orb_opp_scan.py:117-121`
  ```python
            vals = rd.read_u32(addrs)
            ...
        for (a, va), vv in zip(zeroed, vals):
  ```
  整张 `zeroed` 全表进去，超过 512 就截断，`zip` 把第 513 个候选配到第 512 个值上 ⇒ 候选被系统性误判；
- 同一处 `:119-120` `except Exception: vals = [0] * len(addrs)` —— 把任何异常变成全 0，也是静默失效；
- 安全写法可参考 `runtime/cd_mem.py:123 out.extend(rd.read_f32(addrs[i:i + 200]))`。

**怎么改**：把分批逻辑提到公共位置，三个读函数共用：
```python
    def _read_many(self, addrs, conv, batch=200):
        out = []
        for i in range(0, len(addrs), batch):
            rep = self._cmd("R " + ",".join("%#x" % a for a in addrs[i:i + batch]))
            toks = rep.split(",")
            got = [conv(t) for t in toks]
            if len(got) != len(addrs[i:i + batch]):
                raise RuntimeError("nrtread: 批量读返回 %d / 请求 %d（设备侧 MAXA 截断？）"
                                   % (len(got), len(addrs[i:i + batch])))
            out.extend(got)
        return out
```
**关键是把「短返回」变成异常**，否则截断永远是静默的。

### N2 · `read_block()` 用 `0xFF` 填充失败块，`bad` 计数在 129 处调用中被大面积丢弃（确定）

`runtime/nrtread.py:209-221`
```python
    def read_block(self, addr, length, chunk=None):
        chunk = min(chunk or MAXBIN, MAXBIN)
        ...
            try:
                ...
            except Exception:
                n = min(chunk, length - off)
                buf[off:off + n] = bytes([255]) * n
                bad += 1
        return bytes(buf), bad
```

**为什么是问题**：`0xFF` 是**合法数据**。全项目 129 处 `read_block(` 调用（分布在 88 个文件）里，绝大多数写成 `raw, _ = ...` / `_bad` 丢弃（例：`runtime/ui_component.py:61/68/75/82`、`runtime/pos_mem.py:88 raw, _bad = rd.read_block(t, 0x28)`、`runtime/cdlight.py:83`、`runtime/cd_mem.py:115`、`prog/probe_hp_loose.py:46`）。于是：
- `struct.unpack_from("<Q", buf, 0)[0]` 得到 `0xFFFFFFFFFFFFFFFF`；
- 指针判据 `PS._is_ptr(0xFFFFFFFFFFFFFFFF)` 在某些实现里会被判成「合法指针」；
- 坐标读到 `NaN`/`-1`。

这是「读失败」第二次变成「合法数据」（第一次是 A1 的 `0x7BADBAD`）。

**怎么改**：二选一，不要保持现状：
1. **fail-loud**：把整块失败改成抛异常（`read_block` 不再返回部分结果），调用方按需 catch；
2. **fail-signal**：保留填充，但把 `bad` 变成必查——给一个 `read_block_ok()` 包装返回 `None` 表失败，或让 `Batch.flush()` 把 `bad` 计入并让调用方 `if not b.flush(): ...`（`runtime/ui_component.py:345-346` 已经是这个写法，但 `:359 be.flush()` 没检查）。

### N3 · `key_port()` 对未登记的 key 静默落 9703，而 9704 根本没有 daemon（确定）

`runtime/nrtread.py:49-51`
```python
def key_port(key):
    return _KEY_PORT.get(key or "default", PORT)
```
`runtime/nrtread.py:58`（docstring）
```
每个 key 走各自端口（见 `_KEY_PORT`），因此不会在设备侧串行 accept 上互堵。
```

**为什么是问题**，两层：

**（a）未登记 key 静默共用 9703。** `_KEY_PORT` 只有 `{"default": 9703, "item": 9704}`。任何新 key（例如以后加 `"carve"`）会落到 `PORT=9703`，与 default 抢同一条串行 accept 的连接——正是 docstring 说要避免的事，而且**没有任何提示**。

**（b）9704 实际上不存在 daemon。** grep 全项目：
- 只起 9703：`runtime/arena.py:78`、`runtime/guardian.py:138`（`setsid /data/local/tmp/nrtread --tcp 9703 --pid %d`）、`runtime/orb_world2.py:47`、`runtime/_dbg_culprit.py:92`、`runtime/_klass_probe.py:53`、`scripts/pack_deliver.py:510`；
- 只 forward 9703：`scripts/pack_deliver.py:511-512 adb forward tcp:9701` / `tcp:9703`、`runtime/_dbg_culprit.py:95`、`runtime/_klass_probe.py:56`；
- **没有任何一处启动 9704，也没有任何一处 forward 9704**。`runtime/nrtread.py:45` 只在注释里写「对应设备侧命令：nrtread --tcp 9704 …」。

使用方：`runtime/hit_live.py:446` 与 `:461` 调 `_A.use_conn("item")` → `runtime/addr_live.py:1598-1607` 设 `_RD["key"]="item"` → `runtime/addr_live.py:1678 r = NR.open_reader(_RD["key"], timeout=2.0)`。

⇒ **`Reader(port=9704)._connect()` 必然 `ConnectionRefused`，被 `runtime/addr_live.py:1708-1710 except Exception: _fast_drop(); return None` 吞掉**。所以「道具/秘卷 CD」这条线程永远走 40 ms 的 dd 兜底通道，`runtime/hit_live.py:465 self.err = "slow %.1fs" % _el` 只在超过 0.8 s 时才报 —— 面板上只看到「slow」，**看不到「9704 根本没起」**。

**怎么改**：
1. `key_port()` 对未登记 key 直接抛异常：`raise KeyError("nrtread: 未知通道 %r（已登记：%s）" % (key, sorted(_KEY_PORT)))`；
2. 在 `arena.py` / `guardian.py` 重启 nrtread 的地方补第二条 forward + 第二个 daemon 实例，或**把 `item` 改回 9703 并显式承认串行代价**；
3. `addr_live._fast()` 捕获异常时区分 `ConnectionRefused` 与其它，前者打一行 `[fast] item 通道未监听（9704）` 并置永久告警位。

### N4 · `_retry()` 丢弃首次失败原因（确定）

`runtime/nrtread.py:133-138`
```python
    def _retry(self, fn, *a):
        try:
            return fn(*a)
        except (OSError, RuntimeError, ValueError):
            self._connect()
            return fn(*a)
```

**为什么是问题**：第一次失败的具体原因（`unreadable` 还是 `short body` 还是连接断了）被完全丢弃。若第二次也失败，抛的是**第二次的**异常，而两者往往不同（第一次是 `RuntimeError: unreadable`，重连后第二次可能是 `OSError: ConnectionReset`）——排查时看到的原因不是真原因。

**怎么改**：
```python
        except (OSError, RuntimeError, ValueError) as e1:
            try:
                self._connect()
                return fn(*a)
            except Exception as e2:
                raise RuntimeError("nrtread: 首次失败 %r，重连后仍失败 %r" % (e1, e2)) from e1
```

### N5 · `_block_bin_once()` 同一段 length 校验连写两次，中间夹一行裸字符串（确定，代码卫生）

`runtime/nrtread.py:190-195`
```python
    def _block_bin_once(self, addr, length):
        if length <= 0 or length > MAXBIN:
            raise ValueError("block_bin: length %d out of range" % length)
        """二进制块读（设备侧 B 命令）：一次最多 256 KB，比 block() 快一个数量级。"""
        if length <= 0 or length > MAXBIN:
            raise ValueError("block_bin: length %d out of range" % length)
```

**为什么是问题**：不是功能 bug，但说明这段是复制粘贴的残留，且 `:193` 那行本该在函数开头的 docstring 被放到了第一个 `if` 之后，`help()` 看不到它。审查价值在于：**这类残留说明该函数最近被改动过而没被跑过**。

**怎么改**：删掉 `:194-195` 的重复 if，把 `:193` 提到函数第一行。

---

## 8. 「静默失效候选」清单

定义：**失败不抛异常、只返回 `None`/`{}`/`0`/假值，或返回值本身无法区分「没数据」与「失败」的路径**。按严重度分三档。

### P0 —— 已经能确认真实发生（有产物/有调用面证据）

| # | 位置 | 形态 | 现状证据 |
|---|---|---|---|
| 1 | `device/nrtread.c:74` `v = 0x7BADBAD` / `:93` `v = -12345.0f` | 读失败返回毒值 | 全项目下游用 `SENT = -12345.0` 反猜（`runtime/fld_scan.py:60` 等） |
| 2 | `runtime/ui_component.py:289-301` | `(0,0)` 表达 4 种失败 | `models/ui_component_cache.json` 不存在；docstring 自述曾因此「技能全 —」 |
| 3 | `runtime/ui_component.py:314` + `:144` | `[]` → 零次循环 → 只打「未找到有效组件」 | 同上 |
| 4 | `runtime/ui_component.py:526-528` | `allow_locate=False` 时 `return {}` | 轮询线程的正常调用方式 |
| 5 | `runtime/cd_live.py:503` `"ok": True` | 常量裁判 | `monitor.py:1280` 的横幅分支不可达 |
| 6 | `runtime/hp_fast.py:200` / `:264-276` | 只读不写的 `seg_lo` | `models/hp_side.json` 实测无该字段 |
| 7 | `runtime/monitor.py:418` | `len(uniq) <= 1` 空集判真 | 无 CD 表时面板亮绿 |
| 8 | `runtime/monitor.py:754-759` | 白名单重建吞 `gray`/`label` | `cd_live.py:498-500` 写 6 字段 |
| 9 | `runtime/devguard.py:247-248` | pid 未变即 return True | `devguard.py:43` docstring 与之矛盾 |
| 10 | `runtime/devguard.py:264` + `runtime/orb_mem.py:174` | `guarded(..., allow_big=True)` 默认值使唯一硬闸永不触发；`assert_safe()` 零调用 | grep 证明三条入口的实际接线：`orb_mem.py:174`、`orb_mem.py:118`、`hp_fast.py:111` |
| 10b | `runtime/orb_mem.py:128-129` | `except ImportError: pass` → 落到 `return True`（fail-open） | 缺 `devguard.py` 时预算闸静默全失效 |
| 11 | `runtime/addr_live.py:1708-1710` | 吞 `ConnectionRefused` | 全项目无 9704 daemon / forward |
| 12 | `runtime/nrtread.py:161/167` + `device/nrtread.c:36` | 不分批 → 静默截断 | `runtime/orb_opp_scan.py:117-121` 整表 + `zip` 错位 |

### P1 —— 条件成立就会静默失效

| # | 位置 | 形态 |
|---|---|---|
| 13 | `runtime/addr_live.py:945-949` | 第二档 tf 缓存无 pid 校验 |
| 14 | `runtime/addr_live.py:843-844` | `from_tf` 优先信 `transform.json` 的 pid，与 `_load_tf_sides` 口径相反 |
| 15 | `runtime/addr_live.py:872-883` | opp 自证失败 → 静默 `n_actors=1` |
| 16 | `runtime/addr_live.py:282` | `maps()` 失败返回 `[]` |
| 17 | `runtime/addr_live.py:366-367`、`:375-376` | `rd()` 吞异常/短读直接放弃剩余 |
| 18 | `runtime/hp_fast.py:112` | None/短读静默跳过整块 |
| 19 | `runtime/hp_fast.py:111` | 读失败也照记预算 |
| 20 | `runtime/ui_component.py:59-84` | `_q8` 失败返回 `0`（与「读到 0」不可区分）；全部丢 `bad` |
| 21 | `runtime/ui_component.py:365-366` | `except: return (None, [])` |
| 22 | `runtime/ui_component.py:596-629` | `aid=None` 与 `aid=0` 不可区分 |
| 23 | `runtime/cd_live.py:413-418` | `pid` 非 int 静默跳过 |
| 24 | `runtime/cd_live.py:588-596` | 5 个输入只读一次 |
| 25 | `runtime/cd_live.py:650-653` | 写盘失败只 print |
| 26 | `runtime/monitor.py:720` | `dist` 被 hb 无条件覆盖 |
| 27 | `runtime/monitor.py:1800` | 空 catch（历史遗留） |
| 28 | `runtime/monitor.py:1831-1834` | 异常仍 200（历史遗留） |
| 29 | `runtime/nrtread.py:220` | `0xFF` 填充 + `bad` 在 129 处调用中被大面积丢弃 |
| 30 | `runtime/nrtread.py:49-51` | 未登记 key 静默落 9703 |
| 31 | `runtime/nrtread.py:133-138` | 首次失败原因丢弃 |
| 32 | `runtime/devguard.py:168-174` | `_sh` 吞异常 → `game_alive()` 误判 |
| 33 | `runtime/devguard.py:276-281` | 超窗只 sleep 不抛 |
| 34 | `runtime/pos_mem.py:79-83` | 写 `transform.json` 不带 `probe`，会被 `_load_tf_sides` 误判 `_off=0` |

### P2 —— 判据/口径类（不一定静默，但会给出错误结论）

| # | 位置 | 形态 |
|---|---|---|
| 35 | `runtime/monitor.py:342-349` | transform 的 `ok` 只判字段非空，不判 pid 不判 age |
| 36 | `runtime/monitor.py:1526` | `bad()` 只查 x |
| 37 | `runtime/monitor.py:1235-1237` vs `:1316-1317` vs `:1400-1401` | 7 项 / 6 项 / 6 项三套槽表 |
| 38 | `runtime/devguard.py:229-234` | `MAX_CALL` 判据不可达 |
| 39 | `runtime/devguard.py:146-152` | `scan_mb_floor` 死参数 |
| 40 | `runtime/hp_fast.py:203` | `if hint:` 会把段号 0 当无 hint |

---

## 9. 建议新增的 `scripts/_chk_pack.py` 断言

格式与现有 `CHECKS` 一致：`("naruto-ai/相对路径", ["字面量", ...])`。**每一条都是源码里已存在的字面量**（已用 `Select-String -SimpleMatch` 逐条验证命中，命中次数见括号），用于**防止这些修复被回退**。

### 9.1 锁死「不能退回静默」的关键字面量

```python
    # 第 N 章 · 静默失效防回归（2026-11-16 审查）
    ("naruto-ai/runtime/ui_component.py", [
        "def _meta_range(rd):",
        "def _rw_segs(rd, min_mb=0.0625, max_mb=512.0):",
        "meta_lo, meta_hi = _meta_range(rd)",
        "segs = _rw_segs(rd, min_mb=0.25, max_mb=512.0)",
        "未找到有效组件",
    ]),                                          # 各命中 1-2 次
    ("naruto-ai/runtime/cd_live.py", [
        '"ok": True, "src": "vision"',           # 命中 2（含示例 JSON）
        "def read_pid():",
        'isinstance(d.get("pid"), int)',
    ]),
    ("naruto-ai/runtime/hp_fast.py", [
        "0 <= cu <= mx",                         # 命中 2
        "hp_fast(缓存自证)",
        "if buf and len(buf) >= 0x200:",
        "seg_lo",
    ]),
    ("naruto-ai/runtime/addr_live.py", [
        "TF_SIG_OFF = TF_DISPLAY",
        '_off = 0 if t.get("tf") or not t.get("probe") else TF_SIG_OFF',
        "if not s:",
        "n_actors",                              # 命中 3
        "pid(soft=True)",                        # 命中 3
    ]),
    ("naruto-ai/runtime/devguard.py", [
        "def assert_safe(nbytes, why=\"\"):",
        "if p and p == int(pid):",
        "MAX_CALL",                              # 命中 5
        "scan_mb_floor",
        "if exc_type is None:",
    ]),
    ("naruto-ai/runtime/nrtread.py", [
        '_KEY_PORT = {"default": 9703, "item": 9704}',
        "bytes([255])",
        "def read_u32(self, addrs):",
        "def read_f32(self, addrs):",
    ]),
    ("naruto-ai/runtime/monitor.py", [
        "CD2_SLOTS",                             # 命中 2
        "renderCd2",                             # 命中 3
        "_pid_uniform",                          # 命中 2
        "live_cd.json",                          # 命中 6
        "def _cd2_brief():",
    ]),
```

> 注意：`("naruto-ai/runtime/cd_live.py", ['"ok": True, "src": "vision"'])` 这条在**现在**是绿（因为字面量存在）；一旦按 §6 C1 修掉硬编码，它会变红——这正是预期行为，届时**改成新的判据字符串**（如 `'"usable": len(usable)'`）而不是删掉这条检查。

### 9.2 修复后应新增的「正向断言」

下面这些字面量**现在还不存在**，是修复完成后应加进 `CHECKS` 的（写在这里作为验收清单，先不要加，加了会红）：

| 目标文件 | 建议字面量 | 对上哪条 |
|---|---|---|
| `runtime/ui_component.py` | `"rw 段数为 0"` | U1/U2 的显式异常文案 |
| `runtime/ui_component.py` | `"no-maps"` | U1 的 `why` 取值 |
| `runtime/cd_live.py` | `'"usable": len(usable)'` | C1 |
| `runtime/hp_fast.py` | `'"seg_lo": '` | H1 补写者 |
| `runtime/devguard.py` | `"G.assert_safe"` | D3 接线 |
| `runtime/addr_live.py` | `"9704 通道未监听"` | N3 |
| `runtime/nrtread.py` | `"设备侧 MAXA 截断"` | N1 的短返回异常 |
| `runtime/monitor.py` | `'"_pid_uniform"] = (len(uniq) == 1) if uniq else None'` | M3 |

### 9.3 一条「跨文件一致性」断言（现在就能加，会绿）

`device/nrtread.c` 的 `MAXA` 与 `runtime/nrtread.py` 的分批常量必须匹配：

```python
    ("naruto-ai/device/nrtread.c",     ["#define MAXA 512"]),
    ("naruto-ai/runtime/nrtread.py",   ["range(0, len(addrs), 200)"]),
```

这两条把「设备侧上限 512」与「客户端每批 200」的对应关系钉在交付包里；任何人把 `MAXA` 改小或把 `200` 改大都会立刻红。

---

## 10. 附：本次审查用到的离线取证命令（可复现，均为只读）

```powershell
# 行号级定位（不改文件、不跑 adb）
Select-String -Path runtime\monitor.py -SimpleMatch -Pattern '_pid_uniform'
Get-Content runtime\ui_component.py | Select-Object -Skip 267 -First 35

# 新旧 monitor.py 对比（脚本已留在 .tmp/audit_diff.py）
py -u .tmp\audit_diff.py    # → .tmp/audit_monitor_diff.txt（10 个 hunk）

# 产物取证（models/ 只读）
Get-Content models\transform.json -Raw
Get-Content models\addr_live.json -Raw
Get-Content models\hp_side.json   -Raw
```

**未做的事**：没有执行 adb、没有连接 9701-9704、没有启停游戏或任何守护进程、没有修改任何被审代码。修复方案均由 Lead 决定。
