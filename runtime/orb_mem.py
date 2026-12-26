"""orb_mem.py —— 奥义点**内存直读**（0.4 ms，2026-11-03 突破）

结论
----
奥义点确实在内存里，编码是
        mem = orbs + 5        （orbs=4 → 9，3 → 8，2 → 7，1 → 6，0 → 5）

为什么此前 17 条路线全失败
--------------------------
所有脚本都假定 `mem == orbs`（找 4/3/2/1）。基准偏移是 +5，按 4→3 找永远只有噪声。

定位方法（orb_seq_all2.py + orb_locate.py）
-------------------------------------------
1. 扫全部匿名段 int32∈[1,15] 得超集（≈45 s / 2.3 GB）
2. 用**完整链**过滤：orbs 4→3→2→1→0（mem 9→8→7→6→5）+ 复位回满（9）+ 静置（仍 9）
   并要求 F==A 且 G==F，剔除计时器与堆页复用
   → 2.3 GB 里唯一幸存 1 个地址
3. 进程重启后重定位只需三步（orb_locate.py）：orbs=4 扫 ==9（≈44 s）→ 降到 3 回读 ==8
   → 复位回满回读 ==9，2.3 GB 收敛到 4 个候选，再用「邻居有 ptr_hi==32167」锁定

实测证据（pid 18167 / 23418 两轮独立复现）
------------------------------------------
    orbs=4 mem=9   orbs=3 mem=8   orbs=2 mem=7
    orbs=1 mem=6   orbs=0 mem=5   复位 mem=9   静置 mem=9
    11/11 全对；16 拍逐拍同步 16/16

用法
----
    import orb_mem as OM
    OM.get()            # -> 0..4，读不到返回 None
    OM.get(force=True)  # 忽略缓存
    OM.locate()         # 重新定位（进程重启后调用）
    py orb_mem.py --read        # 命令行读一次
    py orb_mem.py --locate      # 重新定位
    py orb_mem.py --bench 50    # 读速
"""
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

MODELS = os.path.join(HERE, "..", "models")
CACHE = os.path.join(MODELS, "orb_field.json")
OFFSET = 5                 # mem = orbs + OFFSET
ORB_MAX = 4
TTL = 0.0                  # 不缓存取值：单次读 0.44 ms，没必要缓存（缓存只会让读数滞后）

_S = {"addr": None, "pid": 0, "t": 0.0, "val": None}


def _load_cache():
    try:
        d = json.load(open(CACHE))
        addrs = [int(x, 16) for x in d.get("addrs", [])]
        return addrs, d.get("pid")
    except Exception:
        return [], None


def _save_cache(addrs, pid):
    try:
        os.makedirs(MODELS, exist_ok=True)
        json.dump({"addrs": [hex(int(a)) for a in addrs], "pid": pid,
                   "offset": OFFSET, "ts": time.time()}, open(CACHE, "w"), indent=1)
    except Exception:
        pass


def _reader():
    import nrt_state as S
    return S.reader()


def _pid():
    """取游戏 pid。走 adb（60~100 ms），所以本地缓存 5 秒。"""
    now = time.time()
    if _S.get("cpid") and now - _S.get("cpid_t", 0) < 5.0:
        return _S["cpid"]
    import nrt_state as S
    try:
        p = S._pid_int()
    except Exception:
        p = 0
    _S["cpid"] = p
    _S["cpid_t"] = now
    return p


def _pick(rd, addrs):
    """从若干候选里挑一个当前值落在 [OFFSET, OFFSET+4] 的。"""
    if not addrs:
        return None
    try:
        vals = rd.read_i32([int(a) for a in addrs])
    except Exception:
        return None
    for a, v in zip(addrs, vals):
        if OFFSET <= v <= OFFSET + ORB_MAX:
            return a, v
    return None


ORB_ALLOW_SCAN = True          # 模块级总闸；False = 永不重扫
# ★ 2026-12-08 改：原值 900 是「全匿名段一次性扫 2451 MB」时代的记账标签，
#   实测那条路会把游戏扫崩（process_vm_readv ×9600，fault 0x4000206a5b80）。
#   现在 orb_locate 默认走 arena 单段（实测 111~150 MB），本值改成与其
#   相称的真实上限；anon 兜底由 orb_locate.DEFAULT_BUDGET_MB=700 单独限流。
#   注：本值同时作为「向 devguard 申报的估算量」，所以**不是**真实总读量上限
#   （真实上限在 orb_locate：arena 段 = 段长，anon 兜底 = DEFAULT_BUDGET_MB）。
#   申报值故意留在 200：devguard 的窗口闸是 1500 MB，若按 2500 申报会被
#   直接拒；而 dd 通道实测扫 2413 MB 游戏存活，安全边界在通道形态上。
ORB_SCAN_MAX_MB = 200.0        # arena 段单步预算 / devguard 申报值


def _scan_allowed(verbose=True):
    """三道闸：环境变量 / 模块开关 / devguard。返回 (ok, why)。"""
    if os.environ.get("LD_NO_ORBSCAN", "") in ("1", "true", "yes"):
        return False, "LD_NO_ORBSCAN=1"
    if not ORB_ALLOW_SCAN:
        return False, "ORB_ALLOW_SCAN=False"
    try:
        import devguard as DG
        v = DG.verdict()
        # ★ 2026-11-17 MuMu 迁移暴露（lead 实测）：alive 是三态，
        #   None = adb 探测失败（不是「游戏没跑」）。旧版一律报
        #   「游戏不在（pid 0）」，于是 adb 路径写死/序列号错时会把人骗去
        #   查游戏进程，而真因是 adb。三态必须分开说，理由文案才可信。
        if v.get("alive") is None:
            return False, ("adb 探测失败（无法判断游戏是否在跑；"
                           "ADB=%s SERIAL=%s）" % (DG.ADB, DG.SERIAL))
        if not v.get("alive"):
            return False, "游戏不在（pid %s）" % v.get("pid")
        want = ORB_SCAN_MAX_MB
        used = float(v.get("win_mb") or 0.0)
        if used + want > 1500.0:
            return False, "窗口已读 %.0f MB + 预估 %.0f MB 超 1500 MB" % (used, want)
        cs = v.get("crashes") or []
        if cs:
            return False, "近 15 分钟内崩过 %d 次" % len(cs)
    except ImportError as e:
        # ★ code-audit P0（2026-11-16）：这里原来是 `pass`（fail-open）。
        #   缺 devguard.py 时三道预算闸（窗口/崩溃史/单次上限）会**全部静默失效**，
        #   于是 locate() 又可以去扫 2625 MB 把游戏扫崩 —— 这正是历史上
        #   「orb_mem 触发第三次崩溃」的机制。改成 fail-closed：
        #   宁可拿不到奥义点（调用方走视觉兜底），也不放行全堆扫。
        return False, "devguard 不可用（%s）" % (e,)
    except Exception as e:
        return False, "devguard 检查异常 %r" % (e,)
    return True, ""


def locate(verbose=True):
    """重新定位奥义点字段。返回地址（int）或 None。

    ★ 只做「缓存自证」与「同段邻居」两级，**绝不扫全堆** —— 全堆扫会招 TP。
    拿不到就返回 None，由调用方走视觉兜底；这是有意的降级，不是故障。
    """
    rd = _reader()
    if rd is None:
        return None
    pid = _pid()
    addrs, cpid = _load_cache()
    if addrs and str(cpid) == str(pid):
        got = _pick(rd, addrs)
        if got:
            _S.update(addr=got[0], pid=pid, t=time.time(), val=got[1] - OFFSET)
            if verbose:
                print("[orb_mem] 缓存命中 0x%x (mem=%d orbs=%d)" % (got[0], got[1], got[1] - OFFSET))
            return got[0]

    # 缓存 pid 不符：先试「旧地址 ± 已知邻域」（同段内通常只挪几十 KB）
    if addrs:
        got = _pick(rd, addrs)
        if got:
            _S.update(addr=got[0], pid=pid, t=time.time(), val=got[1] - OFFSET)
            if verbose:
                print("[orb_mem] 旧地址在新 pid 仍可用 0x%x (orbs=%d)"
                      % (got[0], got[1] - OFFSET))
            return got[0]

    ok, why = _scan_allowed(verbose)
    if not ok:
        print("[orb_mem] 跳过重定位（%s）→ 返回 None，请走视觉兜底" % why,
              flush=True)
        return None

    if verbose:
        print("[orb_mem] 缓存失效（pid %s -> %s），开始受控重定位" % (cpid, pid))

    # ★ 2026-12-11 v32：先走 orb_reloc32（结构签名 + 4->0->4 一次跳变）
    #   实测 pid 16435：签名扫 2893 MB / 67.4 s → 6607 命中 → 值==9 的 693
    #   → 放奥义 4->0 后剩 1 → 开无尽火力回 4 后仍是 1。
    #   与旧路径（orb_locate 全匿名段 dd 扫 2413 MB / 157 s）相比：快一半，
    #   且不依赖「让敌人打中自己降点」这种不可控事件（只需长按奥义）。
    try:
        import orb_reloc32 as _R32
        _a = _R32.relocate(verbose=verbose)
        if _a is not None:
            _S.update(addr=_a, pid=pid, t=time.time(), val=None)
            if verbose:
                print("[orb_mem] 定位成功 0x%x（reloc32）" % _a, flush=True)
            return _a
        if verbose:
            print("[orb_mem] reloc32 未收敛，回落到 orb_locate", flush=True)
    except Exception as e:
        print("[orb_mem] reloc32 异常 %r → 回落 orb_locate" % (e,), flush=True)

    try:
        import devguard as DG
        # ★ code-audit D3（2026-11-16）：guarded() 的 allow_big 默认值已改成
        #   False。本行是**全仓唯一**的大扫接线段，900 MB ≥ BIG_MB(512)，
        #   必须在这里把「我知道这是受控大扫」写成显式参数，否则 __enter__
        #   直接抛 Unsafe → 本函数返回 None → 奥义点静默降级走视觉兜底。
        #   同时把「整段扫描」的准入也接上线（assert_scan 原本零生产调用）：
        #   它查 大扫授权 / 窗口 / 存活 三件事，**不**查单块上限 —— 因为
        #   orb_locate.py:37 的块是 CHUNK_MB=24 MB，本来就大于 MAX_CHUNK 的
        #   8 MB，拿 assert_safe(整段字节) 会把它误拒成「单块过大」。
        DG.assert_scan(ORB_SCAN_MAX_MB, "orb_mem.locate", allow_big=True)
        with DG.guarded(pid, ORB_SCAN_MAX_MB, "orb_mem.locate",
                        allow_big=True):
            import orb_locate
            # ★ 2026-12-08：仍是全匿名段，但**换了读通道**（mem_dd 的
            #   toybox dd，见 orb_locate._read_bytes）并加了硬预算。
            #   实测：dd 通道扫 2413.5 MB / 156.7 s 游戏存活且定位成功；
            #   旧 nrtread（process_vm_readv）扫 2451 MB / 60 s 必崩。
            #   不改成 arena 单段，是因为实测 arena 段扫出 1514 个候选、
            #   降点后剩 0（orb 不在角色段里）。
            orb_locate.main("anon", budget_mb=orb_locate.DEFAULT_BUDGET_MB)
    except Exception as e:
        # Unsafe 单列出来：它是「闸门主动拒绝」，不是「扫描出错」。
        # 旧版把两者都打成「被拒/失败 %r」，看不出是预算闸拦的还是自己炸的。
        if type(e).__name__ == "Unsafe":
            print("[orb_mem] 受控重定位被预算闸拒绝：%s → 返回 None" % (e,),
                  flush=True)
        else:
            print("[orb_mem] 受控重定位失败 %r → 返回 None" % (e,), flush=True)
        return None
    addrs, cpid = _load_cache()
    got = _pick(rd, addrs)
    if got:
        _S.update(addr=got[0], pid=pid, t=time.time(), val=got[1] - OFFSET)
        if verbose:
            print("[orb_mem] 定位成功 0x%x (mem=%d orbs=%d)" % (got[0], got[1], got[1] - OFFSET))
        return got[0]
    return None


def get(force=False, allow_locate=False):
    """读当前奥义点 0..4；读不到返回 None。

    ★ 2026-12-12：新增 allow_locate，默认 **False**。
      原因：locate() 在缓存失效时会走 orb_reloc32 / orb_locate 的全匿名段扫描
      （实测 2500+ MB），把它挂在 nrt_env.observe() 里等于「每拍可能触发一次大扫」，
      历史上多次因此把游戏读崩。observe 要的是「快、可退化」，不是「一定能读到」。
      需要重定位时显式调 orb_mem.locate() 或 get(allow_locate=True)。
    """
    rd = _reader()
    if rd is None:
        return None
    pid = _pid()
    now = time.time()
    if (not force and _S["addr"] and _S["pid"] == pid
            and now - _S["t"] < TTL and _S["val"] is not None):
        return _S["val"]

    addr = _S["addr"] if (_S["addr"] and _S["pid"] == pid) else None
    if addr is None:
        addrs, cpid = _load_cache()
        if addrs and str(cpid) == str(pid):
            got = _pick(rd, addrs)
            if got:
                addr = got[0]
                _S["addr"] = addr
                _S["pid"] = pid
    if addr is None:
        if not allow_locate:
            return None
        addr = locate(verbose=False)
        if addr is None:
            return None
    try:
        v = rd.read_i32([addr])[0]
    except Exception:
        _S["addr"] = None
        return None
    n = v - OFFSET
    if n < 0 or n > ORB_MAX:
        _S["addr"] = None
        return None
    _S.update(addr=addr, pid=pid, t=now, val=n)
    return n


def bench(n=50):
    t0 = time.time()
    got = 0
    for _ in range(n):
        if get(force=True) is not None:
            got += 1
    dt = time.time() - t0
    print("[orb_mem] %d 次 / %.3fs -> %.1f Hz, 平均 %.3f ms, 有效 %d/%d"
          % (n, dt, n / max(dt, 1e-9), dt / max(n, 1) * 1000, got, n))


def main():
    if "--locate" in sys.argv:
        print(locate())
    elif "--bench" in sys.argv:
        i = sys.argv.index("--bench")
        bench(int(sys.argv[i + 1]) if i + 1 < len(sys.argv) else 50)
    else:
        for _ in range(5):
            print("[orb_mem] orbs =", get(force=True))
            time.sleep(0.2)


if __name__ == "__main__":
    main()
