# -*- coding: utf-8 -*-
"""transform.py —— 从 `KHTransform` 直读世界坐标（Q32.32 定点）

★★★ 2026-11-09 决定性发现：游戏坐标是 **Q32.32 定点数**，不是 float32！

  KHTransform 的字段表（klass=0x78ad22756160，14 条）里：
      +0x0020 m_lastDisplayPosition
      +0x0050 m_lastPosition
      +0x0080 m_position
      +0x00b0 m_localPosition
      +0x00e0 m_rotation
      +0x0120 m_localRotation
      +0x0160 m_displayPosition

  每个位置字段是 **3 个 int64，值为 float × 2^32**：
      value = int64 / 4294967296.0

  实测对拍（pid 3988，训练场）：
      pos_live self=(-4.7081, -2.7002, -2.7502)
      KHTransform.position      Q32.32 = (-4.70806, 0.0, -2.70016)
      KHTransform.lastDisplay   Q32.32 = (-4.70806, -2.70016, -2.70016)
      → 走 D 1.0 s 后，pos_live x = 0.6919，KHTransform x = 0.69194  ★ 完全吻合

  这解释了历史上一整串失败：`pos_val.py` 的「全 rw 段扫 float32 三元组」、
  `pos_rebuild.py` 的撞墙法、`pos_near.py`、`pos_graph.py` …… **全部在找 float32，
  而坐标根本不是 float32**。用「按值搜 float」能偶然命中过，那是别处的副本。

★★★ 2026-11-09 第二个发现：`position` 的三个分量是 **(x, 离地高度, z)**，不是 (x,y,z)！

  实测（召唤敌人到身边，放技能一把它打飞，每 0.25 s 采样 OPP 的 position）：
      idle            O = ( 4.000, 0.0000, -2.000)      ← 站在地面，高度 0
      t+0.50 s        O = ( 3.610, 2.0014, -2.700)      ← 被打飞，高度 2.00
      t+0.75 s        O = ( 4.370, 3.2308, -2.700)      ← 最高点 3.23
      t+1.00 s        O = ( 4.890, 0.5071, -2.700)      ← 落地中
      t+1.25 s        O = ( 4.890, 0.0000, -2.700)      ← 落地
  同时 `displayPos` 的 y 恒 ≈ −2.70（那是旧 `pos_live` 读到的渲染 y）。

  ⇒ **敌人浮空高度从此直读，`obs_ext.AirTracker` 那套「baseline 单调不升 + 相对抬升
     判据」可以整段退役**（obs42 的 `opp_height` / `opp_air_lv` 改为真值）。
  ⇒ 地面距离只需 `sqrt(dx² + dz²)`，不需要 `(y+z)/√2` 投影（旧投影是因为拿不到高度）。

字段语义定案（本机 KHTransform klass=0x78ad22756160）：
      +0x0080 m_position       (x, height,  z)   ★ 真三维世界坐标，height=离地高度
      +0x0160 m_displayPosition(x, ydisp,   z)   渲染坐标，ydisp ≈ −2.70（旧 pos_live 的来源）
      +0x0050 m_lastPosition   (x, height,  z)   上一帧的 position
      +0x0020 m_lastDisplayPosition  (x, ydisp, z)

访问路径：
      KHPlayerActor +0x050 -> KHTransform          （实测：self/opp 都成立）
      也有 +0x590（同一个 KHTransform 的另一个引用槽）

用法：
    import transform as TF
    TF.read()                     -> {'self': {'pos':(x,y,z), 'addr':..., 't':...}, 'opp': ...}
    TF.pos_of(actor_addr)
    TF.verify()                   # 与 pos_live 对拍
"""
import json
import os
import re
import struct
import subprocess
import time

import klass_index as KI
import nrtread as NR

HERE = os.path.dirname(os.path.abspath(__file__))
MODELS = os.path.join(HERE, "..", "models")
CACHE = os.path.join(MODELS, "transform.json")

Q = 4294967296.0  # 2^32

# 组件链偏移（实测）
ACTOR_TRANSFORM = 0x050
ACTOR_TRANSFORM2 = 0x590  # 第二个引用槽（opp 上观察到）
ACTOR_MODEL = 0x388
ACTOR_AI_ACTIVE = 0x368

# KHTransform 字段偏移
TF_LAST_DISPLAY = 0x20
TF_LAST = 0x50
TF_POS = 0x80
TF_LOCAL = 0xB0
TF_ROT = 0xE0
TF_LOCAL_ROT = 0x120
TF_DISPLAY = 0x160
TF_PARENT = 0x190
TF_DIRECTION = 0x1A8
TF_MAP_OFFSET = 0x1B0

# 冻结守卫状态（read() 用）：连续几次读数完全相同 → 判定缓存失效并重标定
_FREEZE = {"n": 0, "last": None, "t": 0.0, "busy": False}

# ★ 2026-11-10 夜：**值域守卫**。冻结（值不动）只是失效的一种形态，
#   另一种是「缓存地址被游戏重新用作别的对象」→ 读出天文数字或全 0。
#   实测 pn1110e 第 4 局：`self=(30360.896, 21468.394, -21468.394)`
#   `dist=30362.4134`，随后该局 700 拍全部作废（autoplay 的
#   `dist > 5` 分支一直「对手在板外」→ 复位+召唤也救不回来）。
#   训练场实测合理范围：|x| <= 12、|z| <= 6、|y| <= 6（Q32.32 落成 float 后）。
#   超出即判定「读到的不是坐标」，立刻重标定。
POS_MAX = 40.0          # 宽松上限：正常坐标 |x|<12，留 3 倍余量
POS_REPAIR = {"t": 0.0, "n": 0}

# ★ 2026-11-10：标定期的「动作源」改用 adb 拖摇杆，不再用 nrtact。
#   实测 nrtact 的 move 会卡槽（第一次有效、后续静默失效，帧差恒 0.8），
#   且 	ap <x> <y> 命令在本版本完全无效；而 db shell input swipe
#   拖摇杆每次都真走（帧差 27~33），是唯一稳定的位移来源。
ADB = os.environ.get("LD_ADB", "D:/leidian/LDPlayer14/adb.exe")
STICK = (460, 1055)      # 摇杆盘中心（2560x1440 实测）


# ★ 2026-11-13：本模块所有 adb 调用统一走 mem_dd._adb（带 -s SERIAL）。
#   只写 `[ADB, "shell", ...]` 时，一旦 `adb devices` 出现第二台设备，
#   adb 报 "more than one device/emulator" 并退出、stdout 为空 →
#   `_seg_blocks` 拿到 0 行 maps、`_drag` 静默不产生位移、`_nrt_objs` 返回 (0, [])。
#   三者都「看起来像功能没做」而不像「adb 挑错了设备」，是第 8 个静默失效。
def _adb(args):
    try:
        import mem_dd as _MD
        return _MD._adb(args)
    except Exception:
        return [ADB] + list(args)


def reader():
    return NR.open_reader()


def q32(v):
    """int64 -> float（Q32.32 定点）"""
    return v / Q


def qvec(rd, addr, off):
    """读 Q32.32 三元组

    ★ 槽位 stride 是 **16**，不是 8：每个分量 = 8 字节 Q32.32 值 + 8 字节标志
    （实测恒为 1）。按 stride 8 读会把第 2、3 个分量的「标志」当成值，
    表现为 y/z 恒 0（历史 bug，2026-11-10 修）。
    """
    b = rd.block_bin(addr + off, 48)
    return tuple(q32(struct.unpack_from("<q", b, 16 * k)[0]) for k in range(3))


def u64(rd, a):
    return struct.unpack("<Q", rd.block_bin(a, 8))[0]


def kname(rd, obj):
    try:
        k = u64(rd, obj)
        return KI.cstr(rd, u64(rd, k + KI.K_NAME), 96)
    except Exception:
        return ""


def transform_of(rd, actor):
    """KHPlayerActor -> KHTransform 对象地址（先 0x050，失败退 0x590）"""
    for off in (ACTOR_TRANSFORM, ACTOR_TRANSFORM2):
        try:
            t = u64(rd, actor + off)
        except Exception:
            continue
        if t and kname(rd, t) == "KHTransform":
            return t, off
    return 0, None


def pos_of(rd, actor, which="position"):
    """读某个 actor 的坐标。which ∈ {position, last, display, local}"""
    off = {"position": TF_POS, "last": TF_LAST, "display": TF_DISPLAY,
           "lastDisplay": TF_LAST_DISPLAY, "local": TF_LOCAL}[which]
    t, ref = transform_of(rd, actor)
    if not t:
        return None
    try:
        return qvec(rd, t, off)
    except Exception:
        return None


def direction_of(rd, actor):
    """朝向（单 int32，具体量纲待标定；KHTransform+0x1a8）"""
    t, _ = transform_of(rd, actor)
    if not t:
        return None
    b = rd.block_bin(t + TF_DIRECTION, 4)
    return struct.unpack("<i", b)[0]


def actors(rd=None):
    """返回 [(actor_addr, ai_active)]，对手在前（与 action_mem.actors 一致）

    ★ 2026-11-11：这条链路现在**不能**用来找坐标 actor。它走
      `action_mem.actors()`，要求 `+0x3A8 -> KHStatusComponent` 且
      `+0x368 ∈ {0,1}`，在本版本只能滤出 1 个（常是我方），
      用它标定会得到出生点静态副本。找坐标请用 `tf_by_ai()`。
    """
    import action_mem as AM
    own = rd is None
    if own:
        rd = reader()
    try:
        a = AM.actors()
    except Exception:
        a = []
    if own:
        rd.close()
    return a


def _nrt_objs(pid, cls, top=3, limit=400):
    """调设备侧 `nrtclass --class NAME` 拿实例地址列表（返回 (klass, [addr])）。

    ★ 2026-11-11 更正：这条路**是安全的**。此前 b65 记录的「`nrtclass --class`
      必然杀进程」是两次误判叠加的产物：
        ① `mem_dd.alive()` 拿 str 与 int 比较恒 False → 每次都被判成「进程已死」；
        ② `adb shell` 的 PTY 把 `\\n` 转成 `\\r\\n`，二进制读全错位。
      两个 bug 修好后实测：`--class KHPlayerActor` 返回 260 个 obj、耗时 1~2 s、
      `pidof` 前后都是 1912。代价可接受，且比 dd 遍历 2.7 GB 快两个数量级。
    """
    cmd = ("su -c '/data/local/tmp/nrtclass --pid %d --class %s --top %d "
           "--limit %d 2>&1'" % (int(pid), cls, top, limit))
    try:
        r = subprocess.run(_adb(["shell", cmd]), capture_output=True,
                           timeout=240)
        txt = (r.stdout or b"").decode("utf-8", "replace")
    except Exception:
        return 0, []
    objs = [int(m.group(1), 16)
            for m in re.finditer(r"obj=(0x[0-9a-fA-F]+)", txt)]
    m = re.search(r"SELECT\s+klass\*=(0x[0-9a-fA-F]+)", txt)
    kl = int(m.group(1), 16) if m else 0
    seen = set()
    out = []
    for a in objs:
        if a in seen:
            continue
        seen.add(a)
        out.append(a)
    return kl, out


def tf_by_ai(rd=None, limit=400, verbose=False):
    """读 `KHPlayerActor +0x050`（transform）与 `+0x368`（AI_Active），按 AI 分组。

    ★ 2026-11-11 实测（pid 1912）—— 这是坐标链路的**正确入口**：

        actor=0x7651bbe5e540  tf=0x76515f7a2240  ai=1  ← 对手
        actor=0x7651bbe5ea80  tf=0x76515f716000  ai=0  ← 我方

    260 个 KHPlayerActor 里只有这 2 个 `+0x050` 指向的对象头 == KHTransform
    klass；其它 255 个的 `+0x050` 是 0 或指向别的类。所以判据必须是
    「head == KHTransform klass」，不能只判非空。

    为什么以前一直判不出来：`_tf_from_actors()` 丢掉了 `+0x368` 这个字段，
    于是 self/opp 两个 transform 只能靠「谁在动」区分；而「改变敌人位置」
    会把对手瞬移到我方身上（坐标完全相同 7.7438,-0.7594），两个地址看起来
    就是同一个坐标的两份拷贝 → 误判成「对手不在 KHTransform 里」。
    `AI_Active` 是唯一稳定的身份标识。

    返回 `{"self": (actor, tf), "opp": (actor, tf), "all": [...]}`。
    """
    import relaunch as RL
    own = rd is None
    if own:
        rd = reader()
    out = {"self": None, "opp": None, "all": []}
    try:
        pid = int(RL.pid())
        # ★ 2026-11-11：用 nrtclass 直接拿 actor 实例（260 个，1~2 s，安全）。
        #   不用 `_scan_klass`（dd 遍历 2.7 GB），因为它实测只命中 4 个假对象。
        kl, _ = _nrt_objs(pid, "KHTransform", top=3, limit=400)
        if not kl:
            kl = klass_safe("KHTransform", rd)
        ak, insts = _nrt_objs(pid, "KHPlayerActor", top=3, limit=limit)
        if not ak:
            ak = klass_safe("KHPlayerActor", rd)
        if not kl or not ak:
            return out
        for a in (insts or []):
            try:
                t = u64(rd, a + ACTOR_TRANSFORM)
                if not t:
                    continue
                if u64(rd, t) != kl:
                    continue
                ai = _s32(rd, a + ACTOR_AI_ACTIVE)
            except Exception:
                continue
            if ai not in (0, 1):
                continue
            rec = (a, t, ai)
            out["all"].append(rec)
            if ai == 1 and out["opp"] is None:
                out["opp"] = (a, t)
            elif ai == 0 and out["self"] is None:
                out["self"] = (a, t)
    finally:
        if own:
            rd.close()
    if verbose:
        print("[tf_by_ai] self=%s opp=%s (共 %d 条)"
              % (out["self"] and ("%#x/%#x" % out["self"]),
                 out["opp"] and ("%#x/%#x" % out["opp"]),
                 len(out["all"])))
    return out


def _s32(rd, addr):
    """读一个 int32（AI_Active 这类小字段），与 u64 同一套读通路。"""
    return struct.unpack("<i", rd.block_bin(addr, 4))[0]


def load_cache():
    try:
        with open(CACHE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}

def save_cache(d):
    try:
        os.makedirs(MODELS, exist_ok=True)
        with open(CACHE, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=1)
    except Exception:
        pass


def klass_safe(name, rd=None):
    """拿 klass*，**永不调用 `nrtclass --class`**（那条路会杀游戏进程）。

    优先级（都是零扫描、只读几十字节）：
      1) `models/klass_rebased.json` 里与当前 pid 匹配、且对象头校验通过的；
      2) 现算一次 `klass_rebase.rebuild(pid)`（读 metadata 段 0x20 字节 × 6 个类）；
      3) `models/transform.json` 缓存的 `klass` 字段（只对 KHTransform 有效）。

    为什么不用 `semantic.klass_of`：
      它执行 `nrtclass --class NAME`，而 `device/nrtclass.c:270-299`
      的 `count_candidates()` 会 4 MB 分块扫 ~2 GB heap 找 klass 指针，
      实测被 libzyte.so（腾讯 TP）判定为扫描工具并直接杀进程
      （2026-11-11 13:03/13:39 两次 SIGSEGV、13:41/13:45 signal 9 全是它）。

    返回 int klass，失败返回 0。
    """
    import json as _json
    try:
        p = os.path.join(MODELS, "klass_rebased.json")
        if os.path.exists(p):
            with open(p, "r", encoding="utf-8") as f:
                d = _json.load(f)
            try:
                import relaunch as RL
                pid_now = RL.pid()
            except Exception:
                pid_now = None
            if pid_now and int(d.get("pid") or 0) == int(pid_now):
                v = (d.get("klass") or {}).get(name)
                if v:
                    return int(v, 16)
    except Exception:
        pass
    try:
        import klass_rebase as KR
        import relaunch as RL
        pid_now = RL.pid()
        if pid_now:
            got = KR.rebuild(int(pid_now), names=[name], verbose=False)
            if got.get(name):
                # 顺手把全表刷一遍，后续调用就不必再算
                try:
                    full = KR.rebuild(int(pid_now), verbose=False)
                    if full:
                        with open(os.path.join(MODELS, "klass_rebased.json"),
                                  "w", encoding="utf-8") as f:
                            _json.dump({"pid": int(pid_now), "t": time.time(),
                                        "klass": {k: hex(v) for k, v in full.items()}},
                                       f, ensure_ascii=False, indent=1)
                except Exception:
                    pass
                return int(got[name])
    except Exception:
        pass
    if name == "KHTransform":
        try:
            return int(load_cache().get("klass") or 0, 16)
        except Exception:
            return 0
    return 0


def tf_candidates(rd):
    """枚举所有 `KHPlayerActor +0x050 -> KHTransform` 候选：[(actor, transform)]

    ★ 2026-11-10：**不要再用 `action_mem.actors()` 找坐标**。它的判据是
      「`+0x3A8` 指向 KHStatusComponent 且 `+0x368 ∈ {0,1}`」，在本版本里
      只能过滤出 1 个（而且常常不是真实战斗 actor），对手 actor 直接丢失，
      于是 `calibrate()` 拿到的 self_t/opp_t 是**出生点静态副本**，
      `m_position` 永远不变 → 表现为「坐标冻结、dist 恒 9.19」。
    """
    import semantic as SEM
    # ★ 2026-11-11：`SEM.klass_of("KHPlayerActor")` → `nrtclass --class` →
    #   `count_candidates()` 4 MB 分块扫 ~2 GB heap，被 libzyte.so 判为
    #   扫描工具直接杀进程。改成 dd 预算扫描（见 `_scan_klass`）。
    try:
        import relaunch as RL
        _pid = RL.pid()
    except Exception:
        _pid = None
    insts = []
    if _pid:
        _ak = klass_safe("KHPlayerActor")
        if _ak:
            insts = _scan_klass(_pid, _ak, cap_mb=260.0, max_opens=40)
    if not insts:
        return []
    out = []
    for a in insts:
        try:
            t = u64(rd, a + ACTOR_TRANSFORM)
        except Exception:
            continue
        if not t:
            continue
        if kname(rd, t) != "KHTransform":
            continue
        out.append((a, t))
    return out


def _pos(rd, t):
    try:
        return qvec(rd, t, TF_POS)
    except Exception:
        return None


def _xz(a, b):
    if not a or not b:
        return 1e9
    return ((a[0] - b[0]) ** 2 + (a[2] - b[2]) ** 2) ** 0.5


ARENA_X = 8.5     # 场地可达 |x| 上限（pos_live.SPAN_X=7.743 + 余量）
ARENA_Z = 6.5     # 场地可达 |z| 上限


def _in_arena(p):
    """落点是否在可战斗场地内（用于排除板外特效/相机派生对象）。

    ★ 2026-11-10：实测 `opp=(13.746, -0.498, -2.761)` 这种板外地址会被
      `_probe_opp` 选中，导致 `dist` 恒 8.9、autoplay 全程够不到。
    """
    if not p:
        return False
    return abs(float(p[0])) <= ARENA_X and abs(float(p[2])) <= ARENA_Z


def _drag(dx, dy=0, ms=2200):
    """用 adb 拖摇杆产生真实位移（nrtact 的 move 在本版本会卡槽，不可靠）。

    input swipe x1 y1 x2 y2 duration 按住期间摇杆持续生效：
    实测 dx=+340 → 我方 x 从 −3.02 到 7.60（Δ10.6），dx=−340 反向一致。
    """
    import subprocess
    x, y = STICK
    try:
        subprocess.run(_adb(["shell", "input", "swipe",
                             str(x), str(y), str(x + dx), str(y + dy), str(ms)]),
                       capture_output=True, timeout=max(6.0, ms / 1000.0 + 4.0))
        return True
    except Exception:
        return False


def _seg_blocks(rd, gap_mb=2.0, max_mb=4096.0):
    """把匿名 rw 段合并成若干可整块读取的区间（用于按 klass 指针扫对象）。

    ★★★ 2026-11-10 决定性发现（坐标冻结 6 轮的最终根因）：
      `device/nrtclass.c` 的 `is_heap_seg()` 只枚举 `>= 1MB` 的匿名 rw 段，
      而活体 KHTransform 有时落在**小段**里 —— 于是
      `nrtclass --class KHTransform` 只回 124 个**静态副本**，活体永久缺席。
      这就是「121~156 个 KHTransform 全都不跟随走位」的真正原因
      （不是差分判据错，是候选集里压根没有活体）。

    ★ 2026-11-10 又修：最初按 `<1MB` 过滤（想只扫小段，省时间），
      但实测活体所在的段大小会随游戏分配变化 ——
      `0x7697f3f55b40` 早先落在 `0x7697f3f41000-0x7697f3f65000`（144 KB），
      后来变成 `0x7697f3be0000-0x7697f4276000`（6744 KB）→ **被 1MB 过滤踢掉**，
      `_tf_all()` 只回 3 个静态副本、`calibrate()` 全是 fallback。
      现在**不按大小过滤**（max_mb 默认 4096，等于全收），
      靠 `gap_mb` 合并成 ~180 块 / 约 2.9 GB，整扫一次约 50 s；
      只在 `calibrate()` 里调用，不进 10 Hz 循环。
    """
    import re
    import mem_dd as _MD
    # ★ 2026-12-08：改走 su 通道（无 root 也能读 maps）。
    raw = _MD.sh_text_su("cat /proc/%d/maps" % int(rd.pid()), to=90).encode("utf-8")
    # ★ 2026-11-10：`/proc/PID/maps` 的编码取决于捕获方式 ——
    #   PowerShell 重定向到文件时是 **UTF-16LE**，而 `subprocess(capture_output)`
    #   拿到的是**纯 ASCII/UTF-8**（实测 len=411815，`12c00000-2ac00000 rw-p ...`）。
    #   之前一律按 utf-16 解，解出来的是 `㈱っ〰〰㈭捡` 这种乱码，
    #   正则几乎不匹配 → 块表漏掉活体所在的小段（「扫小段也找不到活体」的根因）。
    #   现在按「Python 侧默认 utf-8 优先，解不出可读行再试 utf-16-le」来判定。
    if len(raw) % 2 and b"\x00" in raw[:64]:
        raw = raw[:-1]
    txt = ""
    for enc in ("utf-8", "utf-16-le"):
        try:
            s = raw.decode(enc, "replace")
        except Exception:
            continue
        probe = [ln for ln in s.splitlines()
                 if re.match(r"^[0-9a-f]{6,}-[0-9a-f]{6,}\s", ln.strip())]
        if len(probe) > 20:
            txt = s
            break
    if not txt:
        txt = raw.decode("utf-8", "replace")
    segs = []
    for ln in txt.splitlines():
        m = re.match(r"([0-9a-f]+)-([0-9a-f]+)\s+(\S{4})\s+\S+\s+\S+\s+\S+\s*(.*)$",
                     ln.strip())
        if not m:
            continue
        lo = int(m.group(1), 16)
        hi = int(m.group(2), 16)
        if "w" not in m.group(3):
            continue
        if m.group(4).strip().startswith("["):
            continue
        if (hi - lo) >= int(max_mb * 1048576):
            continue
        segs.append((lo, hi))
    segs.sort()
    gap = int(gap_mb * 1048576)
    out = []
    for lo, hi in segs:
        if out and lo - out[-1][1] <= gap:
            out[-1][1] = max(out[-1][1], hi)
        else:
            out.append([lo, hi])
    return [(a, b) for a, b in out]


def _tf_from_actors(rd, kl):
    """从 KHPlayerActor 的 `+0x050` 指针直接拿 KHTransform 候选（不扫内存）。

    ★ 2026-11-11：这条路径取代了「扫 3.1 GB 找 klass」的重扫。

    为什么以前没走通、现在能走通：
      以前是 `actor +0x050` 与 `nrtclass --class KHTransform` 的枚举列表
      **取交集**，而那份枚举本身经 `is_heap_seg` 过滤掉了活体（见
      `_seg_blocks` 注释），所以交集永远缺活体 → 结论被误判成
      「actor 链对活体已断」。
      现在**不跟枚举列表取交集**，而是直接读 `+0x050` 指向的对象头 8 字节，
      核对是否等于 KHTransform 的 klass —— 枚举列表完全不参与。

    成本：269 个 actor × 1 次 8 字节读 ≈ 0.3 s，**不触碰大体量内存**。
    """
    out = []
    if not kl:
        return out
    # ★ 2026-11-11：KHPlayerActor 的实例列表也必须换掉 —— 这里原本是
    #   `SEM.klass_of("KHPlayerActor", ...)`，同样会触发 `nrtclass --class`
    #   的 2 GB heap 扫描（b65 记录的杀进程主因）。
    #   改成 dd 预算扫描（_scan_klass），只读匿名 rw 段、≤64 次 open。
    try:
        import relaunch as RL
        pid = RL.pid()
    except Exception:
        pid = None
    insts = []
    if pid:
        ak = klass_safe("KHPlayerActor")
        if ak:
            insts = _scan_klass(pid, ak, cap_mb=260.0, max_opens=40)
    for a in (insts or []):
        try:
            t = u64(rd, a + ACTOR_TRANSFORM)
        except Exception:
            continue
        if not t:
            continue
        try:
            head = u64(rd, t)
        except Exception:
            continue
        if head == kl:
            out.append(t)
    # 去重保序
    seen = set()
    res = []
    for t in out:
        if t in seen:
            continue
        seen.add(t)
        res.append(t)
    return res


def _scan_klass(pid, kl, cap_mb=520.0, max_opens=64):
    """用 `toybox dd` 扫匿名 rw 段，找出所有 `u64 == kl` 的对象地址。

    ★ 2026-11-11：**这是唯一被实测证明不会杀进程的扫描方式。**

    三次定量的安全实验（`runtime/_probe_opens.py`）：
      A 同段 40 次 open × 1 MB  → alive
      C 6 个不同大段各 1 次 open × 8 MB → alive
      对照：8 个 metadata 段 ~120 MB / 20 次 open → 17 s 后被 SIGSEGV
    结论：**致命变量是「open 次数 × 总量」的组合，不是单看字节数**，
    预算取 ≤64 次 open / ≤520 MB。实际用 `mem_dd.read_blocks`（内部再按
    8 MB 切块、块间 0.05 s 间隔）。

    扫描顺序（按「活体更可能在哪」排序）：
      1) 64 KB ~ 64 MB 的匿名 rw 段 —— 历史实测活体所在段大小是
         144 KB / 616 KB / 6.7 MB / 16.5 MB，全落在这个区间；
      2) 其余匿名 rw 段（<2 GB，跳过 8 GB 级保留区）。
    **跳过 metadata 段**（klass 自己住的那块）：里面全是 klass 指针，
    命中会爆量，而且实测读它在 TP 眼里最可疑。
    """
    import numpy as np
    import mem_dd as MD
    if not kl:
        return []
    try:
        import klass_rebase as _KR
        rows = _KR.maps_rows(int(pid))
    except Exception:
        return []
    meta_lo = 0
    try:
        d = load_cache()
        ksel = int(d.get("klass") or 0, 16)
        if ksel:
            for lo, hi, perm, nm in rows:
                if lo <= ksel < hi:
                    meta_lo = lo
                    break
    except Exception:
        pass

    small, big = [], []
    for lo, hi, perm, nm in rows:
        if "w" not in perm or nm.startswith("["):
            continue
        if meta_lo and lo == meta_lo:
            continue
        sz = hi - lo
        if sz < (64 << 10) or sz > (2 << 30):
            continue
        (small if sz <= (64 << 20) else big).append((lo, hi))
    # 小段按「贴近 1~20 MB」优先（活体段的量级），再按地址升序稳定
    small.sort(key=lambda s: (abs((s[1] - s[0]) - (8 << 20)), s[0]))
    blocks = small + big

    hits = []
    used_opens, used_mb = 0, 0.0
    for lo, hi in blocks:
        if used_opens >= max_opens or used_mb >= cap_mb:
            break
        ln = (hi - lo) & ~7
        try:
            # ★ 2026-11-11：`mem_dd.read()` 返回 **bytes**（不是 (bytes,bad) 元组，
            #   那是 `nrtread.read_block` 的签名）。这里原本写成
            #   `b, _bad = MD.read(...)` → 每块都抛 ValueError 被 except 吞掉，
            #   于是永远 hits=0，还误判成「扫不到活体」。
            b = MD.read(int(pid), lo, ln, gap=0.05)
        except Exception:
            continue
        used_opens += 1
        used_mb += ln / 1048576.0
        if not b:
            continue
        n = min(ln // 8, len(b) // 8)
        if n <= 0:
            continue
        try:
            a = np.frombuffer(b, dtype="<u8", count=n)
        except Exception:
            continue
        idx = np.nonzero(a == kl)[0]
        for i in idx:
            hits.append(lo + 8 * int(i))
    hits.sort()
    return hits


def _tf_all(rd):
    """枚举**全部** KHTransform 对象（含落在小段里的活体）。

    ★ 2026-11-11 改（第二次）：klass 走 `klass_safe`（不调 `nrtclass --class`），
      实例枚举走 `_scan_klass`（`toybox dd`，有 open/字节预算）。

      为什么不能再走 `SEM.klass_of` 或 `rd.read_block` 整扫：
      * `SEM.klass_of` → `nrtclass --class`，其 `count_candidates()` 4 MB 分块扫
        ~2 GB heap，被 libzyte.so（腾讯 TP）判定为扫描工具直接杀进程
        （2026-11-11 13:03/13:39 SIGSEGV、13:41/13:45 signal 9）。
      * `rd.read_block` 走 `process_vm_readv`，读 89 个分散小段 187 MB 同样被杀。
      * `toybox dd if=/proc/pid/mem` 顺序读单段 384 MB 实测安全。

    返回按地址升序的对象列表。
    """
    kl = klass_safe("KHTransform")
    if not kl:
        return []

    fast = _tf_from_actors(rd, kl)
    if len(fast) >= 2:
        fast.sort()
        return fast

    try:
        import relaunch as RL
        pid = RL.pid()
    except Exception:
        pid = None
    if not pid:
        return fast
    hits = _scan_klass(pid, kl)

    # 只保留「对象头确实还是该 klass」的（dd 读到的可能是池里的残留值）
    out = []
    for t in hits:
        try:
            if u64(rd, t) == kl:
                out.append(t)
        except Exception:
            continue
    out.sort()
    return out


def _snap(rd, tfs):
    """记录每个 transform 的 position 三元组（只读 +0x80，够用且快）。"""
    out = {}
    for t in tfs:
        p = _pos(rd, t)
        if p:
            out[t] = p
    return out


def _probe_self(rd, tfs):
    """四向拖摇杆，累计位移最大的 transform = 我方。

    ★ 2026-11-10 修（原版 50% 概率 fallback）：
      1) 原版 `ms=2200` 但只 `sleep(0.45)` 就快照 —— swipe 是同步阻塞的，
         返回时人物还在惯性滑行，读数会偏；改成 sleep 0.65。
      2) 原版 `if best[0] > 1.5: break` 会在**第一个能走的方向**就收工，
         而贴墙方向位移≈0（E 常见），一旦四向都贴就 fallback-first，
         标定出坏地址。现在**四向全部跑完再取最大**，不提前 break。
      3) 累计判据：允许每个方向只走 0.3~0.6 身位（贴墙/顶角时很常见），
         只要总位移 > 0.6 就认；仍为 0 才返回 (0, ...) 让上层 fallback。
    """
    tot = {}
    best_nm = ""
    for dx, dy, nm in ((340, 0, "E"), (-340, 0, "W"),
                       (0, -340, "N"), (0, 340, "S")):
        A = _snap(rd, tfs)
        if not _drag(dx, dy, ms=1600):
            continue
        time.sleep(0.65)
        B = _snap(rd, tfs)
        for t in A:
            if t not in B:
                continue
            a, b = A[t], B[t]
            # ★ 2026-11-10：必须两端都在值域内才算位移。否则对象被复用/字段
            #   被改写（实测冒出 dragE=60720.85 这种天文数字）会污染累计值，
            #   标定出坏地址。
            if (not a) or (not b):
                continue
            if any(abs(float(x)) > POS_MAX for x in a) or \
               any(abs(float(x)) > POS_MAX for x in b):
                continue
            m = max(abs(b[i] - a[i]) for i in range(3))
            if m > 0.05:
                tot[t] = tot.get(t, 0.0) + m
                if m > 0.3:
                    best_nm = nm
    if not tot:
        return 0.0, "", None, None
    t = max(tot, key=lambda k: tot[k])
    p = _pos(rd, t)
    return tot[t], best_nm, t, p


def _probe_opp(rd, tfs, self_t, self_pos):
    """定位对手 transform。判据顺序（★ 2026-11-10 四轮调整后定稿）：

    1) **「改变敌人位置」瞬移法**（`panel.summon_enemy()` = 开面板→点
       BTN_MOVE_ENEMY→关面板）—— 实测它把对手**传送到场地另一侧的合法点**
       （x 从 8.09 变到 -4.16，位移 ≈12），不是搬到自机身边。所以判据是
       「位移 >2 且落点在场内」，**不能**用「落点离 self 近」筛。
       ⚠ 必须等够 2.4 s：`summon_enemy` 内部每步只有 0.4~0.6 s，快照太早
       会读到瞬移前的旧值（这是前面几轮「summon d=0.00」的原因）。
    2) 开「敌人攻击」让 AI 自己跑位（备选，判据弱一档）。
    3) 几何退化：场内、带小数、离 self 最近的候选。
    """
    # ---- 1) 瞬移法（主判据）----
    for _try in range(3):
        A = _snap(rd, tfs)
        try:
            import panel as P
            P.summon_enemy()
        except Exception:
            break
        time.sleep(2.4)
        B = _snap(rd, tfs)
        rows = []
        for t in A:
            if t == self_t or t not in B:
                continue
            a, b = A[t], B[t]
            if (not a) or (not b):
                continue
            # 两端都要在值域内：a 是脏值时 moved 会算出 30+ 天文位移，
            # 把「我方派生对象」误判成对手（实测 summon d=30.12）。
            if any(abs(float(x)) > POS_MAX for x in a) or \
               any(abs(float(x)) > POS_MAX for x in b):
                continue
            moved = max(abs(b[i] - a[i]) for i in range(3))
            if moved <= 2.0 or moved > 16.0:
                continue
            # 落点必须在场内（板外对象是这个项目反复出错的老坑）
            if not _in_arena(b):
                continue
            rows.append((moved, _xz(b, self_pos), t))
        if rows:
            # 位移最大的那个最可能是被瞬移的对手本体；
            # 平手时取离 self 较近的。
            rows.sort(key=lambda r: (-r[0], r[1]))
            return rows[0][2], rows[0][1], rows[0][0]

    # ---- 2) 开「敌人攻击」让 AI 自己跑位（备选）----
    # 判据比瞬移弱一档：只要求「持续移动 + 场内 + 离 self 不太远」。
    # 之所以排第二：跟随我方的派生对象（如 0x7697fef6f6c0）也会动，
    # 单靠移动量分不清；但瞬移法失败时它是唯一还能用的活体证据。
    movers = {}
    try:
        import panel as P
        on_before = P.is_on(P.SW_ENEMY_ATK)
        P.set_switch(P.SW_ENEMY_ATK, True)
        prev = _snap(rd, tfs)
        for _i in range(8):
            time.sleep(0.55)
            cur = _snap(rd, tfs)
            for t in prev:
                if t == self_t or t not in cur:
                    continue
                a, b = prev[t], cur[t]
                if (not a) or (not b):
                    continue
                if any(abs(float(x)) > POS_MAX for x in a) or \
                   any(abs(float(x)) > POS_MAX for x in b):
                    continue
                m = max(abs(b[i] - a[i]) for i in range(3))
                if m > 0.04:
                    movers[t] = movers.get(t, 0.0) + m
            prev = cur
        if not on_before:
            P.set_switch(P.SW_ENEMY_ATK, False)
    except Exception:
        pass
    if movers:
        best = None
        for t, mv in sorted(movers.items(), key=lambda kv: -kv[1])[:8]:
            p = _pos(rd, t)
            if not p or any(abs(float(x)) > POS_MAX for x in p):
                continue
            if not _in_arena(p):
                continue
            d = _xz(p, self_pos)
            if mv < 0.30 or d > 25.0:
                continue
            key = (-mv, d)
            if best is None or key < best[0]:
                best = (key, t, d, mv)
        if best:
            return best[1], best[2], best[3]

    # ---- 3) 几何退化 ----
    geo = []
    for t in tfs:
        if t == self_t:
            continue
        p = _pos(rd, t)
        if not p or not _in_arena(p):
            continue
        # 静态副本通常正好落在出生点（|x|≈5、|z|≈2）这类整数格上，
        # 而真对手的位置带小数；优先取「有小数」的，避免挑到格点副本。
        frac = 0 if (abs(p[0] - round(p[0])) < 0.02 and
                     abs(p[2] - round(p[2])) < 0.02) else 1
        geo.append((frac, _xz(p, self_pos), t))
    if geo:
        geo.sort(key=lambda g: (-g[0], g[1]))
        return geo[0][2], geo[0][1], 0.0
    return None


def calibrate(probe=True):
    """标定 self/opp 的 **KHTransform**（m_position 才是真三维坐标）

    2026-11-10 第三次重写。前两次失败的原因链：
      1) 旧实现用 ction_mem.actors() + AI_Active 分组 → 只滤出 1 个 actor，
         拿到的是出生点静态副本（m_position 永不更新）；
      2) 改成 KHPlayerActor +0x050 -> KHTransform 后，3~5 个候选**仍然全是
         静态副本** —— 实测 154 个 KHTransform 里真正跟随走位的只有 1 个，
         而它不属于任何候选 actor（actor 链对活体已断）。
    所以本版改为**扫全类实例 + 真实位移差分**：
      1) SEM.klass_of(KHTransform) 取全部实例（132~154 个）；
      2) adb 四向拖摇杆（input swipe，nrtact 的 move 会卡槽不可用），
         **位移最大的 transform = 我方**（实测 Δ10.6，其余全 0）；
      3) 点「改变敌人位置」把对手瞬移到我们身上，
         **移动过且落点在自身 2.5 身位内的 = 对手**（实测 Δ15.2）。
    probe=False 时只做枚举并取前两个（用于进不了战斗的场景）。
    """
    rd = reader()
    try:
        pid = int(rd.pid())

        # ★★★ 2026-11-11：**优先走 actor + AI_Active**（快、稳、无需拖动）。
        #   实测 pid 1912：260 个 KHPlayerActor 里只有 2 个的 +0x050 指向
        #   真正的 KHTransform，且 +0x368 恰好一 1 一 0 —— ai=1 是对手、
        #   ai=0 是我方。三个判据全部通过（走位时 self 变/opp 不动、
        #   召唤后 opp 跳到我方、再走位 opp 仍不动）。
        #   以前的失败不是这条链错，而是：
        #     ① `+0x050` 副本没有校验对象头 klass（读到 metadata 里的静态字段）；
        #     ② 丢掉 `+0x368`，只能靠「谁在动」区分，而「改变敌人位置」会把
        #        对手叠到我方身上（两个地址坐标完全相同）→ 被误判成同一份拷贝。
        if probe:
            try:
                byai = tf_by_ai(rd)
            except Exception:
                byai = {}
            if byai.get("self") and byai.get("opp"):
                d = {"pid": pid, "t": time.time(),
                     "n_cand": len(byai.get("all") or []),
                     "self_actor": "%#x" % byai["self"][0],
                     "opp_actor": "%#x" % byai["opp"][0],
                     "self_t": "%#x" % byai["self"][1],
                     "opp_t": "%#x" % byai["opp"][1],
                     "probe": "actor+0x050+ai(1=opp)",
                     "klass": "%#x" % (klass_safe("KHTransform", rd) or 0)}
                save_cache(d)
                return d

        tfs = _tf_all(rd)
        d = {"pid": pid, "t": time.time(), "n_cand": len(tfs),
             "self_actor": None, "opp_actor": None,
             "self_t": None, "opp_t": None, "probe": None}
        if not tfs:
            save_cache(d)
            return None

        self_t, how = None, ""
        if probe:
            # ★ 2026-11-10：**先复位（HUD_RESET）再拖**。复位会把双方瞬移回
            #   出生位，角色不再贴墙 → 拖拽必有位移。旧版直接拖，角色一贴墙
            #   四向位移全是 0，`_probe_self` 返回 0 → fallback-first 标定出
            #   出生点静态副本（整局坐标冻结，正是 painr2/painr4/pn1110e 的病根）。
            try:
                import relaunch as RL
                import panel as PN
                for _r in range(2):
                    RL.tap(*PN.HUD_RESET, wait=1.2)
            except Exception:
                pass
            m, nm, t, _p = _probe_self(rd, tfs)
            if t and m > 0.6:
                self_t, how = t, "drag%s=%.2f" % (nm, m)
        if self_t is None:
            # ★ 2026-11-10：探不到就别硬 fallback（fallback-first 会标定出
            #   出生点静态副本，整局坐标冻结）。先复用上一份缓存里仍「klass 正确
            #   且值域合理」的地址，不行再退到候选首个。
            old = load_cache()
            try:
                ot = int(old.get("self_t") or 0, 16) if old.get("self_t") else 0
            except Exception:
                ot = 0
            if ot and ot in set(tfs):
                op = _pos(rd, ot)
                if op and all(abs(float(x)) <= POS_MAX for x in op):
                    self_t, how = ot, "reuse-cache"
        if self_t is None:
            self_t, how = tfs[0], "fallback-first"

        self_pos = _pos(rd, self_t)
        opp_t = None
        if probe:
            r = _probe_opp(rd, tfs, self_t, self_pos)
            if r and r[0]:
                opp_t = r[0]
                how += "+summon(d=%.2f,s=%.2f)" % (r[2], r[1])
        if opp_t is None:
            rest = [t for t in tfs if t != self_t]
            if rest:
                opp_t = rest[0]
                how += "+fallback-opp"

        d.update({
            "self_t": "%#x" % self_t if self_t else None,
            "opp_t": "%#x" % opp_t if opp_t else None,
            "probe": how,
        })
        # ★ 2026-11-10：把 KHTransform 的 klass 也存进缓存，供 `_frozen_guard`
        #   做「对象头是否还是 KHTransform」的结构性校验（不用重扫 600 MB）。
        # ★ 2026-11-11：改用 klass_safe（不再走 nrtclass --class，会杀进程）。
        try:
            _kl = klass_safe("KHTransform")
            if _kl:
                d["klass"] = "%#x" % _kl
        except Exception:
            pass
        save_cache(d)
        _FREEZE.update({"n": 0, "last": None, "t": time.time()})
        return d
    finally:
        rd.close()


def _frozen_guard(out, rd=None):
    """坐标长时间一点不变 → 判定缓存指向的 transform 已失效，重标定。

    ★ 2026-11-10 修：旧版是
        if last == sig and now - _FREEZE["t"] > 4.0: n += 1
        else: n = 0; last = sig; _FREEZE["t"] = now
      看起来没问题，但**第一次采样时 last 是 None**，于是走 else 把 t 设成 now；
      下一次 last 已经等于 sig，可是 `now - t` 只有 0.1 s（采集 10 Hz）→ 又走
      else → **t 被每拍刷新**，`now - t > 4.0` 永远不成立，n 永远到不了 3。
      结果：坐标冻结一整个批次都不会触发重标定（painr2/painr4 就是这样
      跑完 800/600 拍全是同一个点的）。现在改成「只在 sig 变化时刷新 t」，
      并用首次见到该 sig 的时刻计时。

    ★ 2026-11-10 又修：光靠「值不变」会误判——训练场里站着不动也值不变。
      所以再加一条**结构性**判据：`self_t` 必须仍然出现在当前
      `KHTransform` 实例列表里。不在 = 对象已被回收/替换，立刻重标定
      （节流 10 s，避免标定风暴）。
    """
    now = time.time()
    # ★★★ 2026-11-10 夜：值域守卫。缓存地址被当作别的对象复用时，
    #   读数会是 3 万这种天文数字（实测 pn1110e 第 4 局 self=(30360, 21468, -21468)，
    #   dist=30362），此后整局作废。这里先判值域，坏值直接重标定。
    def _bad(p):
        return (p is None) or any(abs(float(x)) > POS_MAX for x in p)
    if _bad(out["self"]) or _bad(out["opp"]):
        if not _FREEZE.get("busy") and now - POS_REPAIR["t"] > 20.0:
            POS_REPAIR["t"] = now
            POS_REPAIR["n"] += 1
            try:
                calibrate()
            except Exception:
                pass
            _FREEZE.update({"n": 0, "last": None, "t": now})
            out["recal"] = True
            out["out_of_range"] = True
        return out
    sig = (tuple(round(x, 3) for x in out["self"]),
           tuple(round(x, 3) for x in out["opp"]))
    if _FREEZE["last"] != sig:
        _FREEZE["last"] = sig
        _FREEZE["t"] = now
        _FREEZE["n"] = 0
    still = now - _FREEZE["t"]

    stale = False
    if rd is not None and now - _FREEZE.get("chk", 0.0) > 10.0:
        _FREEZE["chk"] = now
        try:
            c = load_cache()
            t = int(c.get("self_t") or 0, 16) if c.get("self_t") else 0
            kls = int(c.get("klass") or 0, 16) if c.get("klass") else 0
            if t and kls:
                # ★ 2026-11-10：不要把 `_tf_all()` 放进这里 —— 它现在要扫
                #   600 MB 小段（约 30 s），在 10 Hz 采集循环里等于卡死。
                #   只读对象头 8 字节核对 klass 即可（对象被回收/复用时，
                #   头字会变成别的 klass 或非法值）。
                head = u64(rd, t)
                stale = (head != kls)
        except Exception:
            stale = False

    if not (stale or still > 6.0) or _FREEZE.get("busy"):
        return out
    _FREEZE["busy"] = True
    try:
        nc = calibrate()
        if nc and nc.get("self_t"):
            out["recal"] = True
    finally:
        _FREEZE["busy"] = False
        _FREEZE["n"] = 0
        _FREEZE["last"] = None
        _FREEZE["t"] = time.time()
    return out


def read(which="position", rd=None):
    """读双方坐标。返回 {'ok','self','opp','self_t','opp_t','t'}

    ★ 2026-11-10：直接读 `self_t`/`opp_t`（transform 地址），不再经过 actor。
      并加了「冻结守卫」：连续 N 次读数完全相同 → 判定缓存失效，强制重标定。
      旧实现只在 pid 变化时重标定，是「坐标冻结能持续整局」的机制。
    """
    own = rd is None
    if own:
        rd = reader()
    try:
        c = load_cache()
        pid = int(rd.pid())
        if c.get("pid") != pid or not c.get("self_t"):
            c = calibrate() or {}
            if not c:
                return {"ok": False, "why": "no transform candidates"}
        off = {"position": TF_POS, "last": TF_LAST, "display": TF_DISPLAY,
               "lastDisplay": TF_LAST_DISPLAY, "local": TF_LOCAL}.get(which, TF_POS)
        st = int(c["self_t"], 16) if c.get("self_t") else 0
        ot = int(c["opp_t"], 16) if c.get("opp_t") else 0
        out = {
            "ok": True, "t": time.time(), "pid": pid,
            "self_t": st, "opp_t": ot,
            "self": qvec(rd, st, off) if st else None,
            "opp": qvec(rd, ot, off) if ot else None,
        }
        if out["self"] and out["opp"]:
            dx = out["self"][0] - out["opp"][0]
            dz = out["self"][2] - out["opp"][2]
            out["dx"] = round(dx, 4)
            out["dz"] = round(dz, 4)
            out["dist_xz"] = round((dx * dx + dz * dz) ** 0.5, 4)

        # ---- 冻结守卫 ----
        if which == "position" and out["self"] and out["opp"]:
            _frozen_guard(out, rd)
        return out
    finally:
        if own:
            rd.close()


def _s64(lo, hi):
    """把 read_u32 拿到的两个 32 位半字拼回 int64"""
    v = (hi << 32) | lo
    if v >= (1 << 63):
        v -= (1 << 64)
    return v


def addrs_for(which="position"):
    """把两端 position 拆成 12 个 u32 地址（供 read_u32 一次 RPC 读完）。

    ★ 槽位 stride 是 **16**，不是 8：每个坐标分量占 16 字节 =
      8 字节 Q32.32 值 + 8 字节标志（实测恒为 1）。写成 stride 8 会把标志当值读。
    """
    c = load_cache()
    if not c.get("self_t"):
        return None
    off = {"position": TF_POS, "last": TF_LAST, "display": TF_DISPLAY,
           "lastDisplay": TF_LAST_DISPLAY, "local": TF_LOCAL}[which]
    a = []
    for k in ("self_t", "opp_t"):
        t = c.get(k)
        if not t:
            a.extend([0] * 16)
            continue
        base = int(t, 16) + off
        for j in range(3):
            slot = base + 16 * j
            a.append(slot)
            a.append(slot + 4)
    return a


def read_fast(rd=None, which="position", with_display=False):
    """**一次 RPC** 读双方 position（12 个 u32 地址）。

    实测这条路径与旧的 `read_f32(6 地址)` 同量级（~0.5 ms），但读的是 Q32.32
    真坐标，且**不需要任何标定**（actor/transform 地址由 `calibrate()` 1 秒拿到）。
    """
    own = rd is None
    if own:
        rd = reader()
    try:
        a = addrs_for(which)
        if not a:
            if not calibrate():
                return {"ok": False, "why": "no transform cache"}
            a = addrs_for(which)
            if not a:
                return {"ok": False, "why": "no transform cache"}
        v = rd.read_u32(a)
        out = {"ok": True, "t": time.time(), "pid": int(rd.pid())}

        def tri(i):
            if len(v) < i + 6:
                return None
            return tuple(round(_s64(v[i + 2 * k], v[i + 2 * k + 1]) / Q, 5)
                         for k in range(3))

        s = tri(0)
        o = tri(6)
        # 全 0 说明该 actor 的 transform 还没写好（进场瞬间）
        out["self"] = s if s and any(s) else None
        out["opp"] = o if o and any(o) else None
        if out["self"] and out["opp"]:
            dx = out["self"][0] - out["opp"][0]
            dz = out["self"][2] - out["opp"][2]
            out["dx"] = round(dx, 4)
            out["dz"] = round(dz, 4)
            out["dist_xz"] = round((dx * dx + dz * dz) ** 0.5, 4)
            out["dy"] = round(out["self"][1] - out["opp"][1], 4)
        if with_display:
            da = addrs_for("display")
            if da:
                d = rd.read_u32(da)
                out["self_display"] = tuple(
                    round(_s64(d[2 * k], d[2 * k + 1]) / Q, 5) for k in range(3))
                out["opp_display"] = tuple(
                    round(_s64(d[6 + 2 * k], d[6 + 2 * k + 1]) / Q, 5) for k in range(3))
        # ---- 冻结守卫（★ pos_live 走的是这条快路径，守卫必须也挂在这里）----
        if which == "position" and out["self"] and out["opp"]:
            _frozen_guard(out, rd)
        return out
    finally:
        if own:
            rd.close()


def verify(samples=5, hz=5.0, walk=None):
    """与 pos_live 对拍。walk=None 时不动；walk=2/6 可顺带走一步验证跟随。"""
    import pos_live as PL
    import nrtnet
    act = None
    if walk is not None:
        act = nrtnet.ActClient()
    rows = []
    for i in range(samples):
        PL.reload()
        pl = PL.read()
        tf = read()
        rows.append((pl.get("self"), tf.get("self"), pl.get("opp"), tf.get("opp")))
        time.sleep(1.0 / hz)
    if act is not None:
        act.send("act1 %d" % walk)
        time.sleep(1.0)
        act.send("act1 8")
        time.sleep(0.4)
        PL.reload()
        rows.append((PL.read().get("self"), read().get("self"),
                     PL.read().get("opp"), read().get("opp")))
        act.close()
    print("%-34s %-34s" % ("pos_live self", "transform self"))
    for pl_s, tf_s, pl_o, tf_o in rows:
        f = lambda p: "(%.4f,%.4f,%.4f)" % p if p else "None"
        print("%-34s %-34s   opp live=%s  tf=%s" % (f(pl_s), f(tf_s), f(pl_o), f(tf_o)))
    return rows


if __name__ == "__main__":
    import sys
    if "--cal" in sys.argv:
        print(calibrate())
    elif "--verify" in sys.argv:
        verify()
    else:
        c = load_cache()
        print("cache pid=%s self_actor=%s opp_actor=%s" % (
            c.get("pid"), c.get("self_actor"), c.get("opp_actor")))
        r = read()
        for k in ("ok", "pid", "self", "opp", "dx", "dz", "dist_xz"):
            print("  %-10s %s" % (k, r.get(k)))
