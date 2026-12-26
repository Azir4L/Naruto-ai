# 8771 面板 · 实时决斗场延迟 + CD 真值 + 判定框 复核报告（1116b）

面板进程：**PID 3656**（2026-11-16 22:39:36 起，`py -u runtime/monitor.py --port 8771`，日志 `.cap/mon_b_final.log`）
上一进程 PID 15008 已 taskkill。页面 `/` = 60311 B；`/api/live` = 3106 B；`build=1116b` 由 `runtime/monitor.py:318` 回传，证明跑的是新文件（monitor.py 103907 B，mtime 22:06:20）。
全部量测脚本在 `.tmp/`，日志在 `.cap/`。

---

## A. 端到端延迟：瓶颈在哪、改前改后各是多少

### A1 三段归因（全部实测，非估算）

| 段 | 量测方法 | 改前 | 改后 |
|---|---|---|---|
| TCP 三次握手 | `.tmp/lat_tcp.py`，直连 8771 建连 | p50 **6.138 ms** / p95 10.678 | 摊销为 0（连接复用） |
| HTTP 新建连接轮询 | `.tmp/lat3.py` urllib 每请求新建 | p50 **12.271 ms** / p95 13.294 | — |
| HTTP keep-alive 轮询 | `.tmp/lat3.py` 单连接连发 40 请求 | — | p50 **1.384 ms** / p95 1.933 |
| 服务端单拍 `srv_ms` | `/api/live` 自报 `cost.srv_ms` | p50 **7.16 ms** / p95 12.76 | p50 **1.25~1.28 ms** / p95 1.77~2.09 |
| 端到端数据年龄 | `.cap/ab_measure.log` 合成写者 14.1 Hz | p50 **49.8 ms** / p95 81.6 | p50 **41.3 ms** / p95 77.6 |

改后重启实测（`.tmp/accept_report.py`，N=40，单连接 keep-alive）：`wall_ms p50=1.54~1.95 / p95=2.59~2.70`，`srv_ms p50=1.25`。

### A2 根因 1：HTTP/1.0 每轮询重新握手（最大单块）

`runtime/monitor.py:1961` `protocol_version = "HTTP/1.1"`、`:1962` `timeout = 30`（改前无这两行 → 默认 HTTP/1.0，响应即断连）。
配合 `:1989` `self.send_header("Content-Length", str(len(body)))` 才能让客户端复用连接；`timeout=30` 防止空闲长连接把 `ThreadingHTTPServer`（`:2049`）线程挂死。
效果：握手 6.1 ms 从每拍成本里消失，keepalive 轮询 p50 12.27 → 1.38 ms（−88.7%）。

### A3 根因 2：同一拍里同一文件被 read+json.load 两遍

`runtime/monitor.py:323` `def _jload(path)`，按 `(st_mtime_ns, st_size)` 签名缓存；`:319` `_JCACHE`、`:320` `_JC={"hit","miss"}`、`:894-895` 把命中数回传给前端。
改前单拍 `builtins.open` 计数：`live_hitbox.json` ×2、`live_state.json` ×2、`live_cd.json` ×1 = **5 次**（`live_min()` `:860/:862` 与 `arena_view()` `:622` 各读一遍）。
改后：冷拍 3 次，稳态 **0 次**（`.tmp/ab_load.py`，40 轮）。
同拍耗时 A/B：`before_5bare p50=0.828 ms` → `after_warm p50=0.564 ms`（−31.9%）。写者落盘是 tmp+rename，rename 后 mtime 必变，不会读到半截文件；调用方只读不改（已 grep 核对）。

### A4 根因 3：轮询间隔（改 200→100→50 ms，但收益有地板）

`runtime/monitor.py:1946` `const LIVE_MS=50;`、`:1948` `setInterval(tickLive,LIVE_MS);`（改前 200）。`TICK_MS=3000` 慢循环不变（`:1932/:1947`）。
但 `.cap/ab_measure.log` 的四组实测说明**数据年龄的地板是写者周期**：

```
A 改前: 新建连接 + 200ms  n= 40 数据年龄[p50=49.8 p95=81.6] RTT[p50=9.1 p95=19.4]
B 只改协议: keep-alive+200ms n= 40 数据年龄[p50=42.8 p95=78.9] RTT[p50=7.5 p95= 9.1]
C 改后: keep-alive + 100ms  n= 80 数据年龄[p50=41.3 p95=77.6] RTT[p50=7.5 p95=13.0]
D 极限: keep-alive +  20ms  n=395 数据年龄[p50=41.3 p95=73.3] RTT[p50=2.2 p95= 8.4]
```

⇒ 轮询密于 100 ms 不再改善**年龄**（41.3 ms ≈ 写者 70.4 ms 周期的相位平均），50 ms 换来的是**每秒重画次数翻倍**（框跟随更连续），这是前端观感收益，不是延迟收益。要再往下压必须提 hb_live 的写盘频率，不在面板侧。

### A5 前端是否瓶颈：不是

`.tmp/tick_cost.js`（N=300，keepalive 打真实 8771，加载前端真实 JS）：

```
http keepalive   p50=1.716  p95=2.329  max=3.435 ms
JSON.parse       p50=0.027
renderLiveNums   p50=0.013
drawArena        p50=0.046  p95=0.076  max=0.682
renderHb         p50=0.004
renderCd2        p50=0.008
合计             p50=1.820  p95=2.600  max=3.644 ms
```

20 fps 折算主线程占用 ≈ 3.6%，其中 94% 是 HTTP 往返本身。payload 3089 B → 60.3 KB/s。
`.tmp/draw_ab2.js` 的量测：每拍无条件全量重建 `drawArena` 只花 0.075 ms/拍（主线程 0.15%），按 `hb.t` 去重能省 99.1% 但整体收益 <2 ms/s，属可选优化，本轮未引入（避免多一处状态）。

**A 节结论**：瓶颈是「每轮询重新三次握手」+「同拍重复反序列化」，两者合计把单拍从 1.4 ms 抬到 10.6 ms。均已消除。残留 1.2~1.9 ms 基本就是服务端读文件+序列化本身；再快需要动写者（hb_live 落盘频率），不属面板可改范围。

---

## B. CD 真值接线：pid 不匹配必须显式过期

### B1 后端

- `runtime/monitor.py:803` `def _cd2_brief(hb_pid=None)`：读 `models/live_cd.json`，返回 `ok/present/age/pid/hb_pid/pid_ok/hz/src/t/slots/why`（`:843-854`）。
- `:837-842` `pid_ok` 三态：任一侧缺 pid → `None`（无法判定，按不可用处理）；都有 → `int(pid)==int(hb_pid)`。
- `:892` `"cd2": _cd2_brief(hb.get("pid"))` —— 比对基准是 **hb_live 当前读的 pid**，不是面板自己的 pid。`:800` `CD2_SLOTS` 七槽固定顺序。

### B2 前端（`runtime/monitor.py`）

- `:1352` `const CD2_FRESH=5;` —— 5 s 内才算实时。
- `:1368` `const pidOk=!!d && d.pid_ok===true;` / `:1369` `const fresh=!!d && !!d.ok && age!=null && age<=CD2_FRESH && pidOk;`
- `:1374-1377` `fresh` 为假时槽位一律 `—`、类别 `cdn`（灰）；`:1381-1387` total / 进度条 / src 角标同样只在 `fresh` 时才渲染数值。
- `:1403-1411` pid 不匹配横幅（优先于 age 报，因为 pid 不符时「多久前写的」没意义）：`真值不可用 · 进程不匹配：live_cd.json 记的是 pid X，而当前在跑的游戏是 pid Y … 下面一律显示「—」`；`:1412-1415` age 过期横幅。
- `:1431` `src` 角标追加 `/ 当前 <hb_pid> ✗`。

### B3 用真实负载验证渲染结果（`.tmp/cd2_render_real.js`，vm 加载真实 PAGE JS + 拉真实 `/api/live`）

负载 `{present:true, ok:true, pid:2165, hb_pid:2164, pid_ok:false, age:9195.3, src:"vision", hz:1.4}`：

```
banner.display = ""（可见）
banner.innerHTML = "真值不可用 · 进程不匹配：live_cd.json 记的是 pid 2165，而当前在跑的游戏是 pid 2164。
  cd_live.py 盯的仍是上一次进训练场的那个进程，它认出的冷却不属于现在这局 → 下面一律显示「—」。（最后写入 9195.3 s 前）"
cd2src = "vision · 1.4 Hz · pid 2165 / 当前 2164 ✗"
七槽：值=— 类别=cdn total=— src=—
```

⇒ 现状就是 pid 2165 vs 实际 2164，面板显示的是「进程不匹配 · 一律 —」，**不再照常渲染数值**。这就是需求②要的效果。（`models/live_cd.json` 里那几个 `0.0/12.0/static` 数值现在一个都不会上屏。）

---

## C. 判定框与斜视角投影对齐复核（含渲染图）

### C1 投影公式本身自证

`runtime/monitor.py:1661` `function ar3(x,v,h)`，常量 `:1648-1657`（ARW=480/ARH=300、ARX=7.75、AV0=−4.2、AV1=−0.5、`CAM_D=6.53, CAM_H=16.87, CAM_F=198.0, CAM_H0=−226.5`）。
`.tmp/proj_check.py` 端点复算：近边 `v=AV0 → sc=30.322`，`px(±7.75)=5.0 / 475.0`，`y=285.0`；远边 `v=AV1 → sc=19.355`，`px=90.0 / 390.0`，`y=100.0` —— 与源码注释 `s_near=30.32 / s_far=19.35` 逐位吻合。

### C2 框与人是否同口径

`runtime/monitor.py:1270` `function hbRectArena(b,color,fill)`：`:1271` `cz=b[2]*HBS2`、`sz=b[5]*HBS2`（HBS2=√2，`:1226`），`:1274-1275` 底面/顶面各四点，`:1278-1282` 底面填充 + 顶面无填充 + 四竖边。
人物在 `:1759` `ar3(S[0],S[1],0)` 落地画（`S[1]` 就是 `z*√2`）。`:1670` 注释即「与坐标点同一投影（ar2px），所以框和点位天然对齐」。
`.tmp/render_align2.py` 用 22:24:34 最后一帧有效数据（pid=2164）复算：

| | 人脚像素 | hurt[0] 底面中心 | Δ |
|---|---|---|---|
| self | (347.37, 210.31) | (352.22, 211.08) | (+4.86, +0.77) px |
| opp | (340.23, 196.23) | (343.91, 196.94) | (+3.68, +0.70) px |

世界口径核对：self `pos z=−2.180 → v=z·√2=−3.0830`，框 `cz=−2.180 → v=−3.0830`，**Δv=0.0000**；opp 同样 0.0000。
⇒ 投影同口径，Δx 不是投影误差：`hurt[0].cx=4.3266` 比 `pos.x=4.1466` 大 0.18 世界（≈4.66 px @ sc=25.89），是 hb_live 给的框中心本身偏移，属数据源。`hurt[1]/[2]` 的 y 负偏移（腰 −26.7、头 −56.8 px）是设计如此。
atk 与 hurt 共用同一函数：合成框 `[4.9,1.0,−2.18,1.4,1.0,0.5]` → 底面 (354.0,217.9)(392.0,217.9)(378.6,178.6)(343.9,178.6)、顶面 y=153.9、宽 38.0 px 深 39.3 px，全在 480×300 内。

### C3 渲染校验图

![判定框对齐渲染校验](../.cap/proj_align.png)

`.cap/proj_align.png`（1440×900，3× 放大；脚本 `.tmp/render_align2.py`）：蓝=self hurt 三盒、橙=opp hurt 三盒、红=合成 atk 盒、白十字=脚点 `ar3(pos)`。三盒全部贴合人形、底面贴地、顶面在上，脚点落在 hurt[0] 底面内。

### C4 用户报的「框没了」：已修

根因不是投影，是 `hbFresh` 为假时整层被清空。改动：

- `:1288` `function hbFresh(d){ return !!d && !!d.ok && (d.age==null || d.age<1); }`（原 age<3，改成 1 s，停写能被立刻识别）。
- `:1676-1689` 不再 `innerHTML=''`：不新鲜时只 `bx.setAttribute('opacity','0.35')` 保留上一帧；新鲜时重画四层 `:1682-1685`（S.hurt 蓝 / O.hurt 橙 / S.atk 与 O.atk 红）。
- `:1290` `hbLagTxt()` + `:1738` `warn.push('⚠ '+hbLagTxt(hb)+'，判定框为上一帧')`，把「这批框有多旧」写在图上。
- 轨迹层已删：`:1637-1642` 注释保留，`.tmp/js_extract.py` 静态断言 `arTrailS=0 / arTrailO=0 / TR.get=0`。

`.tmp/stale_box.js`（两个 vm 上下文分别加载改前/改后 JS）：hb 停写 468 s 后 `arBox` 图元仍为 18、`opacity=0.35`、warn 文案为「⚠ 判定框读取失败（hb.ok=false），判定框为上一帧」。
**诚实标注**：这个文件对比两边结果相同，因为 `.tmp/page_js_before.js` 是在本轮改动之后才快照的；「改前会清空」只有 `:1672-1675` 的源码注释作证，旧版本文件已不存在 —— 此题【需核实】，能确证的只有「现在停写不清空、只降透明并明示」。

---

## D. 现在的现场状态（面板没问题的部分 vs 不是面板的部分）

**面板侧（已达标）**：`/api/live` HTTP 200，3106 B，`build=1116b`，`ts=22:39:48`，`srv_ms=1.37`；`hb/hz/t`、`arena.self/opp`、`cd2.slots`、`cost.srv_ms` 全部有值（`.tmp/accept_report.py` 的「字段非空检查: 全部有值」）。

**数据侧（不是面板能修的）**：
- `hb.ok=False`、`hb.age=913.8 s`（数据冻结在 `t=1794839035.498`≈22:24:34）。原因：`hb_live.py` 没在跑（`Get-CimInstance` 只见 monitor.py），且模拟器 22:25 被重启后游戏停在 `MainActivity` 主界面没进战斗 —— 我手动以 `--conn carve`（9705）起过一次，`[hb] 未进战斗：sig9 无候选（扫了 999 MB / 432 段）`，86.3 s 后退出。**要恢复实时框，必须先让游戏进训练场/战斗再起 hb_live。**
- `arena.age=1974.5 s`、`hp_src=live_state`：`models/live_state.json` 已死 ~33 min，面板按设计降级并标 `stale=True`。
- `cd2.pid=2165 vs hb_pid=2164、age=9369 s`：cd_live 也停着，`pid_ok=False` → 面板显示「进程不匹配 · 一律 —」（这就是 B 节要的行为）。

**没碰的东西**：面板全程只读 `models/*.json`，零设备连接；9703/9704 未触碰（9705 是我先前为 carve 建的手动映射，现已无进程使用）。

**改的文件**：只 `runtime/monitor.py`（103907 B）。`runtime/ui_cd.py` 未改（CD 真值全部由 monitor.py 内联渲染，没必要动）。无 git commit。
