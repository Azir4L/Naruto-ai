"""阶段 1 完整状态读取管道（血量 + 奥义点，双侧）

## 一、血量（内存，唯一权威）
Lua TValue 的 64 位整数，满血恒 **3105960**。fighter table 对称布局：

    base + 0x18  cur       base + 0x20  max
    base + 0x0F8 = 124238、0x100 = 256、0x198 = 1、0x1B8 = 65792   ← 结构指纹

    OPP  base ≈ 0x78937a6b5000
    SELF base ≈ 0x7893f0472000

`locate()` 用 `--exact 3105960` 找 max 副本 → 往前 0x20 得 base → 用指纹筛出
真 fighter table → 读 cur 与血条比对分配到 self/opp。两侧满血相同时会自动打一下
对手制造分化。

## 二、奥义点（视觉，已标定）
用户规则：命中对手 +1（上限 4）、放奥义清空、替身消耗 1 且只能受击时释放、复位回满。

- 权威读数：替身按钮下方 4 颗橙色小点（`orbs_hud.orbs`）
- 备用读数：左上血条下方 4 颗紫色菱形（`orbs_hud.orbs_diamond`）
- 敌方：右上 4 颗橙金菱形（`orbs_hud.enemy_orbs`）

## 用法
    py nrt_state.py --locate        定位并写缓存
    py nrt_state.py --read          读一次完整状态
    py nrt_state.py --loop 600      连读 600 秒（阶段 1 验收）
    py nrt_state.py --quiet --loop 600
"""
import json
import os
import struct
import subprocess

try:
    import nrtquiet  # noqa: F401  屏蔽 adb.exe 弹窗（m23836）
except Exception:
    pass
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hp_bar  # noqa: E402
import orbs_hud  # noqa: E402
import relaunch as R  # noqa: E402
# 2026-11-17 MuMu 迁移：adb/序列号统一走 adb_path（环境变量优先，其次各模拟器安装位置）。
from adb_path import find_adb, find_serial  # noqa: E402

ADB = find_adb()
SERIAL = find_serial()
HUNT = "/data/local/tmp/nrthunt"
HP_FULL = 3105960

_HERE = os.path.dirname(os.path.abspath(__file__))
CACHE = os.path.join(_HERE, "..", "models", "hp_field.json")
CAP = os.path.join(_HERE, "..", ".cap")

FINGERPRINT = {0x0F8: 124238, 0x100: 256, 0x198: 1, 0x1B8: 65792}
CHUNK = 120

PANEL_OPEN = (72, 504)
PANEL_CLOSE = (1344, 392)
SUMMON = (1085, 490)
SKILL1 = (2064, 1264)


def sh(cmd, timeout=90):
    r = subprocess.run([ADB, "-s", SERIAL, "shell", "su -c '%s'" % cmd],
                       capture_output=True, text=True, timeout=timeout)
    return r.stdout


def pid():
    out = sh("pidof com.tencent.KiHan").strip().split()
    return out[-1] if out else None


def sgn(v):
    return v - (1 << 32) if v > (1 << 31) else v


_READER = None


def reader():
    """nrtread 常驻连接的惰性单例（单次读 ~0.5 ms，取代每次 fork nrthunt 的 400 ms）。

    **必须用 nrtread.open_reader()**：设备侧 nrtread 的 accept 是串行的
    （serve(c); close(c);），每多一条独立连接，后面的全部在队列里干等到超时。
    2026-11-04 的「面板 pos timed out」就是 nrt_state / pos_live / orb_mem 各自
    建连接的后果。
    """
    global _READER
    try:
        import nrtread as _nr
        _READER = _nr.open_reader()          # 每次取共享单例，绝不缓存旧引用
    except Exception:
        _READER = False                      # 服务没起，退回慢路径
    return _READER or None


def read_words(addrs, timeout=60):
    """按 int32 批量读地址。优先走 nrtread（快 800 倍），失败回落 nrthunt。"""
    global _READER
    if not addrs:
        return []
    rd = reader()
    if rd is not None:
        try:
            if rd.pid() != _pid_int():
                rd.set_pid(_pid_int())
            v = rd.read_i32(addrs)
            if len(v) == len(addrs):
                return [x & 0xFFFFFFFF for x in v]
        except Exception:
            _READER = False
    res = []
    for i in range(0, len(addrs), CHUNK):
        part = addrs[i:i + CHUNK]
        out = sh("%s --pid %s --i32 --watch %s --rounds 1 --interval 60"
                 % (HUNT, pid(), ",".join("0x%x" % a for a in part)), timeout=timeout)
        got = None
        for ln in out.splitlines():
            ln = ln.strip()
            if ln.startswith("{"):
                got = [int(x) & 0xFFFFFFFF for x in json.loads(ln)["v"]]
                break
        if got is None:
            got = [0] * len(part)
        res += got
    return res


_PID_CACHE = {"v": 0, "t": 0.0}


def refresh_pid():
    """强制用 adb 重新取一次 pid 并写回缓存。

    ★ 2026-12-08：游戏重登/崩溃后 pid 会变，但设备侧 nrtread 是按旧 pid 起的
      常驻进程，它的 `P` 命令仍然回旧 pid。于是 _pid_int() 会一直骗人说
      「pid=8458」而真实是 11750 —— orb_locate / W.setup 都会拿着旧 pid 去
      cat /proc/8458/maps，得到 0 段 0 MB，然后静默「没有候选」。
      重建守护进程之后必须调这个，把缓存对齐到真实 pid。
    """
    p = pid()
    v = int(p) if p else 0
    _PID_CACHE["v"], _PID_CACHE["t"] = v, time.time()
    return v


def _pid_daemon():
    """走设备侧 nrtread 的 `P` 命令取 pid：0.5 ms，且**不启动 adb.exe**。

    为什么重要（m23836）：旧实现每 1 秒 `adb pidof` 一次，面板在
    DETACHED_PROCESS 下每次都会给 adb.exe 新建一个控制台窗口 → 用户看到
    每秒闪一个黑框。走常驻连接后彻底没有子进程。
    """
    try:
        r = reader()
        if r:
            return int(r.pid())
    except Exception:
        pass
    return 0


def _pid_int(timeout=30):
    """取游戏 pid（int）。优先设备侧 daemon（0.5 ms），失败才 adb（60~80 ms）。

    缓存 2 秒：pid 变化只发生在崩溃/重登，2 秒足够及时，也避免读循环里
    反复走 adb。
    """
    now = time.time()
    if now - _PID_CACHE["t"] < 2.0 and _PID_CACHE["v"]:
        return _PID_CACHE["v"]
    v = _pid_daemon()
    if not v:
        p = pid()
        v = int(p) if p else 0
    _PID_CACHE["v"], _PID_CACHE["t"] = v, now
    return v


# ★ 2026-12-14 11:4x（游戏连崩归因，见 DEAD_ENDS AT 节）：
#   nrthunt --sample 的 do_sample 第一遍按 4 KB 页把**全部 rw 段**读一遍
#   （当前 pid 实测 865 段 / 1415 MB），而 C 里 do_sample 从来不调
#   throttle_tick()（它只在 do_drop/do_pair 里被调，见 nrthunt.c:618/:1039），
#   于是一轮 1.66~1.9 s ≈ 745 MB/s 满速读，8 核雷电上把游戏挤到抢不到时间片。
#   三段隔离实测（.tmp/_iso.py，180 s 一段）：
#     A 纯待机 → 新增崩溃 0；B 只起 nrtact/nrtread → 0；
#     C 每 20 s 跑一次本函数 → 3 分钟内游戏连换 4 个 pid（SIGSEGV）。
#   本机没有 NDK、云端构建机 <BUILD_HOST> 已不可达 ⇒ 改不了 C 二进制，
#   只能在命令层降伤害：nice -n 19（最低 CPU 优先级）
#   + ionice -c 3（idle IO 类）+ taskset 80（十六进制掩码 = cpu7，
#   把扫描进程绑到游戏主线程之外的核）。设备上三个都有；
#   taskset 只吃老式掩码，taskset -c 会报 Unknown option 错误。
_HUNT_PFX = os.environ.get("NRT_HUNT_PFX", "nice -n 19 ionice -c 3 taskset 80 ")
_HUNT_PFX_OK = None      # None=还没试过 / True=带前缀可用 / False=退回裸命令


def _run_hunt(ex, timeout=90):
    """跑一条 nrthunt 命令，带 nice/ionice/taskset 前缀；设备不支持时自动退回裸命令。

    返回 (rc, out, err)。sh() 只回 stdout，判不了「前缀命令不存在」这类失败，
    所以这里自己发 subprocess —— 只在第一次判定时多花一次往返。
    """
    global _HUNT_PFX_OK
    pfx = _HUNT_PFX if _HUNT_PFX_OK is not False else ""
    outs = []
    for attempt in (0, 1):
        r = subprocess.run([ADB, "-s", SERIAL, "shell", "su -c '%s'" % (pfx + ex)],
                           capture_output=True, text=True, timeout=timeout)
        outs.append((r.returncode, r.stdout or "", r.stderr or ""))
        if not pfx:
            break
        rc, so, se = outs[-1]
        bad = ("not found" in se) or ("inaccessible" in se) or ("No such file" in se) \
            or ("Unknown option" in se) or (rc not in (0, None) and "nrthunt" not in so)
        if not bad:
            _HUNT_PFX_OK = True
            break
        # 前缀不可用：永久降级成裸命令，同一次调用立刻重试
        _HUNT_PFX_OK = False
        pfx = ""
    return outs[-1]


SCAN_CH = os.environ.get("NRT_SCAN_CH", "dd")   # dd | hunt

# ★★ 2026-12-14 13:1x 换通道（DEAD_ENDS AT 节 / AU 节）：
#   本函数原实现只有 nrthunt 一条路（process_vm_readv），已被证否：
#   tombstone_22/23 的 fault addr 完全相同 0x4000206a5b80、栈全是
#   libhoudini x4 + libzyte(腾讯 TP) ⇒ TP 检测到批量 process_vm_readv
#   后主动 SIGSEGV。改走设备侧 toybox dd | toybox grep：
#     · 不 ptrace，全量 723 段 / 960 MB 扫完 2.7 s，pid 全程不变
#       （受控实验 .tmp/_t_speed.py，13:11）；
#     · 分级扫（<4 MB 先扫，135 MB / ~1 s）能覆盖 fighter table 所在的
#       48 KB anon 小段，只有找不到才去碰 384 MB 大段。
#   NRT_SCAN_CH=hunt 可强制回退旧通道（只在调试时用）。


def find_max_copies_dd(value=None, verbose=False):
    """fp_scan 通道版：返回 int32 == value 的全部地址（升序去重）。

    与 nrthunt 版返回同一形状（list[int]），可直接互换。
    """
    import fp_scan as FS
    _v = int(value if value else HP_FULL)
    _p = pid()
    # ★★ 2026-12-14 13:2x 关键修改：find_small（<=4 MB 段）在对局内真实字节是
    #   581.7 MB，超 DEAD_ENDS AT2 的 160 MB 红线，实测 6.57 s 后游戏被 TP 杀。
    #   改用 find_tier：按 <64K / 64-128K / 128-256K / 256-512K / 512K-1M /
    #   1-4M 逐档扫，累计读量硬卡 160 MB，前四档合计仅 43.7 MB 就常能命中。
    # ★★ 2026-12-14 15:0x 实测（闪退真因，见 DEAD_ENDS AU 节）：
    #   TP 的判据是 **open /proc/PID/mem 的次数（及其速率）**，不是读量：
    #     · 31 次 open 读 1673 MB         → 活
    #     · 45 次 open 读  144 MB（合并）  → 活（dt 3.1 s）
    #     · 844 次 open（NP=2/gap0.1s）    → 59 s 时死
    #     · 300 次 open 只读 1.2 MB        → 死
    #   ⇒ 合并相邻小段把 open 次数压到个位数~几十，是唯一可长期跑的口径。
    # ★★ 2026-12-14 15:1x 二次修正（合并间隙的代价账，实测 pid=4114）：
    #   gap=8 MB 把 tier0 的 222 个 <=64KB 小段合并成 54 块，但**读量从 4.2 MB
    #   膨胀到 118.9 MB（28 倍浪费）** —— 省了 open 次数，却把所有空洞都读进来了。
    #   而 AU5 已证「读量大一样被杀」。所以 gap 必须小：0.25 MB 时
    #     tier0 135 块 / 8.8 MB（浪费 2.1 倍）、前四档合计 230 块 / 67.4 MB。
    #   230 opens 在 OPEN_RATE=20 下约 11.5 s，仍在限速安全区（<=10~20 opens/s）。
    # fd 通道下 find_tier 会忽略 merge 参数（不合并更快：见 fp_scan.find_tier 注释）。
    _mg = float(os.environ.get("NRT_MERGE_GAP_MB", "0.25"))
    _mc = float(os.environ.get("NRT_MERGE_CAP_MB", "4.0"))
    # ★★ 2026-12-14 17:5x 再次修正：fd 通道（open 恒 1）已经把 open 判据绕开，
    #   但**累计读量**仍是硬约束 —— 实测 pid=6402 在 3 分钟内被 fd 通道连读
    #   8.4 GB（合并模式 138 s）+ 2.7 GB（原始段 37 s）后仍 native crash
    #   （17:35:02 reason=5 status=11 pss=1.3GB）。所以每轮预算必须小：
    #   前四档（<=512 KB）合计约 44 MB，配合限速是最省的一枪。
    # ★ 2026-12-14 18:5x：默认 220 → 160，与 live_guard.RUN_MB(160) 同口径，
    #   否则 may_read 的 run-budget 会把每一轮都拒掉（见 fp_scan.find_tier 的截断）。
    _bm = float(os.environ.get("NRT_SCAN_BUDGET_MB", "160.0"))
    r = FS.find_tier(_p, _v, anon_only=True, budget_mb=_bm, verbose=verbose,
                     merge_gap_mb=_mg, merge_cap_mb=_mc,
                     max_opens=float(os.environ.get("NRT_MAX_OPENS", "16")) or None)
    if verbose:
        print("[dd] fp1=%d  tiered %.1f MB  opens=%s  hits=%d  dt=%.2f s"
              % (_v, r.get("used_mb", 0), r.get("opens", "?"),
                 len(r.get("hits") or []), r.get("dt", 0)), flush=True)
    return [int(h) for h in (r.get("hits") or [])]


def find_max_copies(value=None, all_rw=True, sample=0.01, hz=200, channel=None,
                     verbose=False):
    """扫出内存里所有 int32 == value 的地址。value 默认 HP_FULL(3105960)。

    ★ 2026-12-13：实战（好友切磋）里各忍者 maxHP 不一定等于 3105960，所以改成
      可以传值；调用方应先用 ai+A_MAXHP(0x1c8) 读出真实 max，再把值传进来。

    ★★ 2026-12-13 03:3x 两个提速/修正参数（pid=17475 实测）：
      all_rw=True   → 传 --all-rw，扫全部 rw 段（2107 段 / 3185.5 MB）。
                      默认 game_only 只用 959 段 / 2554.3 MB，且 nrthunt.c:113 的
                      anon_ok 要求 sz>=65536 —— **会把 48 KB 的 anon 小段整段丢掉**，
                      而 self 的 fighter table 就落在那儿，于是只找到 opp 一张表。
      sample/hz     → 默认原来的 0.1 s / 2 Hz 会在稳定筛选后 usleep 1 s 采样，
                      白白多花 ~1.5 s；改成 0.01 s / 200 Hz 只需 1 个采样轮，
                      实测 3.20 s → **1.66 s**，候选数完全相同（614 vs 614）。
    """
    _v = int(value if value else HP_FULL)
    _ch = (channel or SCAN_CH or "").lower()
    if _ch == "dd":
        return find_max_copies_dd(_v, verbose=verbose)
    _ex = "%s --pid %s --exact %d --sample %g --hz %g --out /data/local/tmp/_e.bin" % (
        HUNT, pid(), _v, sample, hz)
    if all_rw:
        _ex += " --all-rw"
    _run_hunt(_ex)
    subprocess.run([ADB, "-s", SERIAL, "pull", "/data/local/tmp/_e.bin",
                    os.path.join(CAP, "_e.bin")], capture_output=True)
    try:
        d = open(os.path.join(CAP, "_e.bin"), "rb").read()
    except OSError:
        return []
    m, cnt, r, h = struct.unpack("<IIII", d[:16])
    if cnt == 0:
        return []
    return list(struct.unpack("<%dQ" % cnt, d[16:16 + 8 * cnt]))


def _fingerprint_ok(base, word_at):
    for off, want in FINGERPRINT.items():
        v = word_at.get(base + off)
        if v is None or sgn(v) != want:
            return False
    return True


def _bars():
    im = R.grab()
    return {"self": hp_bar.red_ratio(im, *hp_bar.SELF_X),
            "opp": hp_bar.red_ratio(im, *hp_bar.OPP_X)}


def _make_diverged():
    """两侧都满血时无法区分 self/opp —— 主动打对手一下制造分化"""
    print("  两侧血量相同，打对手一下制造分化 …")
    R.tap(*PANEL_OPEN)
    time.sleep(0.85)
    R.tap(*SUMMON)
    time.sleep(0.85)
    R.tap(*PANEL_CLOSE)
    time.sleep(0.6)
    for _ in range(3):
        R.tap(*SKILL1)
        time.sleep(0.95)


def locate(verbose=True):
    cop = find_max_copies()
    if not cop:
        if verbose:
            print("没有找到 3105960 副本")
        return None
    bases = sorted({a - 0x20 for a in cop})
    probe = []
    for b in bases:
        probe += [b + off for off in FINGERPRINT]
    pv = read_words(probe)
    word_at = {a: pv[i] for i, a in enumerate(probe) if i < len(pv)}
    fighters = [b for b in bases if _fingerprint_ok(b, word_at)]
    if verbose:
        print("max 副本 %d 个 → 指纹匹配 fighter table %d 个" % (len(cop), len(fighters)))
    if not fighters:
        return None

    cur_addrs = [b + 0x18 for b in fighters]
    bars = _bars()
    vals = read_words(cur_addrs)
    if abs(bars["self"] - bars["opp"]) < 0.02:
        _make_diverged()
        bars = _bars()
        vals = read_words(cur_addrs)
    if verbose:
        print("血条 self=%.4f  opp=%.4f" % (bars["self"], bars["opp"]))

    cands = []
    for b, v in zip(fighters, vals):
        cur = sgn(v)
        if 0 <= cur <= HP_FULL:
            cands.append((b, cur, cur / HP_FULL))
            if verbose:
                print("    base=0x%x  cur=%d  ratio=%.4f" % (b, cur, cur / HP_FULL))

    rec = {"pid": pid(), "bar": bars, "ts": time.time(),
           "bases": [hex(b) for b in fighters]}
    used = set()
    for side in ("self", "opp"):
        bar = bars[side]
        pool = [c for c in cands if c[0] not in used]
        if not pool:
            continue
        pool.sort(key=lambda c: abs(c[2] - bar))
        b, cur, r = pool[0]
        if abs(r - bar) > 0.05:
            if verbose:
                print("  %-4s 无匹配（先让该侧掉血）" % side)
            continue
        used.add(b)
        rec["%s_cur" % side] = b + 0x18
        rec["%s_max" % side] = b + 0x20
        if verbose:
            print("  %-4s base=0x%x cur=0x%x  ratio=%.4f bar=%.4f diff=%.4f"
                  % (side, b, b + 0x18, r, bar, r - bar))

    if "self_cur" not in rec and "opp_cur" not in rec:
        return None
    os.makedirs(os.path.dirname(CACHE), exist_ok=True)
    json.dump(rec, open(CACHE, "w"), indent=2)
    if verbose:
        print("已写缓存 %s" % CACHE)
    return rec


def load():
    """读血量地址缓存。

    ★ 2026-11-06 修：两套缓存并存导致「训练场重建对象后血量全 0」。
      - `models/hp_side.json`  ← `htable.py --probe` 写的，带 pid + 技能探针验证，
        这是**唯一权威**（`htable.read_pair()` / `fixpanel.check_hp()` 都读它）。
      - `models/hp_field.json` ← `nrt_state.locate()` 写的旧格式，只在没有 side 文件时兜底。
    以前只管 hp_field，结果 probe 换了新地址、环境侧还在读旧的，
    `max` 读成指针值 → `ratio=0.0` → `env` 第 0 步就判「对手已死」，整局立刻结束
    （2026-11-06 采集 `d3` 只跑 12 步就是这么来的）。
    """
    from_side = os.path.join(_HERE, "..", "models", "hp_side.json")
    try:
        d = json.load(open(from_side))
        if int(d.get("pid") or 0) == _pid_int():
            return {"pid": d["pid"],
                    "self_cur": int(d["self"]) + 0x18,
                    "self_max": int(d["self"]) + 0x20,
                    "opp_cur": int(d["opp"]) + 0x18,
                    "opp_max": int(d["opp"]) + 0x20,
                    "src": "hp_side"}
    except Exception:
        pass
    try:
        d = json.load(open(CACHE))
        d.setdefault("src", "hp_field")
        return d
    except OSError:
        return None


def read(validate=True, with_orbs=True, with_opp_orbs=False):
    """返回 {pid, self:{hp,max,ratio,...}, opp:{...}, orbs:{self,opp?}}"""
    rec = load()
    cur_pid = _pid_int()
    if not rec or int(rec.get("pid") or 0) != cur_pid:
        rec = locate(verbose=False)
        if not rec:
            return None

    addrs, order = [], []
    for side in ("self", "opp"):
        if "%s_cur" % side in rec:
            addrs += [rec["%s_cur" % side], rec["%s_max" % side]]
            order.append(side)
    v = read_words(addrs)
    if len(v) < len(addrs):
        return None

    out = {"pid": str(cur_pid)}
    for k, side in enumerate(order):
        cur, mx = sgn(v[2 * k]), sgn(v[2 * k + 1])
        out[side] = {"hp": cur, "max": mx,
                     "ratio": (cur / mx) if mx else 0.0,
                     "addr": hex(rec["%s_cur" % side])}
    if with_orbs:
        # 奥义点走内存直读（0.44 ms，mem = orbs + 5）；读不到才退回视觉
        n = None
        try:
            import orb_mem as _OM
            n = _OM.get()
        except Exception:
            n = None
        if n is None:
            try:
                import orb_tracker as _OT
                n = int(_OT.get_global())
            except Exception:
                n, _detail = orbs_hud.orbs_fast()
        out["orbs"] = {"self": n}

    # ---- 画面校验：一次 adb 往返取齐 血条 / 双菱形 / 奥义点（~0.26 s）----
    need_pic = bool(validate or with_opp_orbs)
    if need_pic:
        hp_b = pip_b = None
        try:
            import fastshot as _FS
            hp_b, pip_b, _orb_b = orbs_hud.grab_state_bands()
        except Exception:
            pass
        if validate:
            if hp_b is not None:
                b_s, b_o = _FS.hp_from(hp_b)
            else:
                im2 = R.grab()
                b_s = hp_bar.red_ratio(im2, *hp_bar.SELF_X)
                b_o = hp_bar.red_ratio(im2, *hp_bar.OPP_X)
            for side, bar in (("self", b_s), ("opp", b_o)):
                if side in out and bar is not None:
                    out[side]["bar"] = bar
                    out[side]["diff"] = out[side]["ratio"] - bar
                    out[side]["ok"] = abs(out[side]["diff"]) < 0.03
        if with_opp_orbs and "orbs" in out:
            if pip_b is not None:
                out["orbs"]["opp"] = orbs_hud.enemy_orbs_from(pip_b)
            else:
                out["orbs"]["opp"] = orbs_hud.enemy_orbs(orbs_hud.grab())
        if validate and "orbs" in out:
            if pip_b is not None:
                out["orbs"]["self_diamond"] = orbs_hud.orbs_diamond_from(pip_b)
            else:
                out["orbs"]["self_diamond"] = orbs_hud.orbs_diamond(orbs_hud.grab())
    return out


def main():
    a = sys.argv[1:]
    quiet = "--quiet" in a
    a = [x for x in a if x != "--quiet"]
    if not a or a[0] == "--read":
        print(json.dumps(read(), ensure_ascii=False, indent=2))
    elif a[0] == "--locate":
        locate()
    elif a[0] == "--loop":
        n = int(a[1]) if len(a) > 1 else 10
        bad = 0
        t0 = time.time()
        for i in range(n):
            # 菱形窄带一次就取回来了，顺带读敌方奥义点不额外花时间
            r = read(validate=True, with_orbs=True, with_opp_orbs=True)
            if not r:
                print("%2d 读取失败" % i)
                bad += 1
                time.sleep(1.0)
                continue
            s, o = r.get("self", {}), r.get("opp", {})
            ob = r.get("orbs", {})
            if not quiet or i % 10 == 0:
                print("%4d %6.1fs self %6.3f %s | opp %6.3f %s | orbs %d/%d"
                      % (i, time.time() - t0,
                         s.get("ratio", -1),
                         "%+.4f" % s["diff"] if "diff" in s else "-",
                         o.get("ratio", -1),
                         "%+.4f" % o["diff"] if "diff" in o else "-",
                         ob.get("self", -1), ob.get("opp", -1)))
            if "ok" in s and not s["ok"]:
                bad += 1
            if "ok" in o and not o["ok"]:
                bad += 1
            time.sleep(1.0)
        print("异常 %d / %d  用时 %.0fs" % (bad, n, time.time() - t0))
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
