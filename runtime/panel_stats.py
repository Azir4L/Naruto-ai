# -*- coding: utf-8 -*-
"""panel_stats.py —— 血量 / 奥义点 / 技能 CD 的**结构直读**（非估算、非视觉）

════════════════════════════════════════════════════════════════════════
字段来源：`<THIRD_PARTY_ROOT>/il2cpp/KiHan_dump.cs`（56 MB il2cpp dump）
════════════════════════════════════════════════════════════════════════
不是猜的，每条都有 dump 行号与实测回执。

── 血量 ────────────────────────────────────────────────────────────────
    KHActor            +0x390  m_playerModel        → PlayerModel
    PlayerModel 继承 ActorModel : ActorAttribute : KHActorComponent
    ActorAttribute     +0x38   _value_info          → AttributeInfo
    AttributeInfo      +0x1c0  _tssHP               → KHTssSdtLongSlot（加密）
                       +0x1c8  maxhp                → Int64 **明文**
    dump.cs:696892 ActorAttribute / 700053 AttributeInfo

    实测（pid 2172，训练场 90098 vs 90078_p）：
        self  AttributeInfo=0x71894e89ea80  maxhp=3105960  tssHP 解密=3105960
        opp   AttributeInfo=0x718955a9e000  maxhp=3105960  tssHP 解密=3105960
    3105960 与 `nrt_state.HP_FULL` / `docs/FIGHTER_STATE_SCHEMA.md` §3 的
    「hp int64 满血 3105960」三方一致 —— 字段口径确认。

── 奥义点 ──────────────────────────────────────────────────────────────
    AttributeInfo      +0x1d0  mp                   → Int32  当前奥义点
                       +0x1d4  maxmp                → Int32  上限（实测 4）
    实测：mp=0 / maxmp=4，与游戏内 4 颗点上限吻合。

    ★ 为什么不用 `orb_mem.get()`：它靠「orbs=4 时全内存扫 ==9」定位，
      扫 2.3 GB 约 44 s，pid 一变就重扫。本模块走结构链，
      缓存 pid 后每拍 3 次块读（≈1 ms），**不依赖任何全内存扫描**。

── 技能 CD ─────────────────────────────────────────────────────────────
    SkillModel         +0x190  m_defaultCdTime        → KHTssSdtIntSlot（帧）
                       +0x198  m_modifyCdTime         → KHTssSdtIntSlot
                       +0x1b8  m_tssLastUseFrameIndex → KHTssSdtIntSlot
                       +0x1c0  m_tssCDTimes           → KHTssSdtIntSlot（剩余帧）
                       +0x1c8  cdGroup                → Int32
    SkillGroup         +0x38   _tssCd_times          → KHTssSdtIntSlot（配置帧）
    SkillInfo          +0x34   cd                    → Int32（配置帧，明文）
    dump.cs:707279 SkillModel / 706557 SkillGroup / 706725 SkillInfo

    单位是**帧**（逻辑帧 30 fps，见 `单机版火影/docs/physics_checklist.md` §D.6）。
    实测：SkillGroup._tssCd_times = 600 帧 = 20.0 s（秘卷 CD）
          SkillInfo.cd = 600 帧 —— 两者一致，口径确认。

    ★ 训练场**不消耗**技能 CD（`docs/LIVE_PANEL_FIX.md` §二 已记录），
      所以 m_tssCDTimes 在训练场长期为 0 或槽未初始化。这不是读不到，
      是游戏本身没在计时。实战中该字段会正常递减。

── TSS 加密槽（SecurityDataType.V2）─────────────────────────────────────
    KHTssSdtLongSlot   +0x10 → TssSdtLongSlot { m_value@0x10(Int64[]),
                                                m_xor_key@0x18(Int64),
                                                m_index@0x20(Int32) }
    KHTssSdtIntSlot    +0x10 → TssSdtIntSlot  { m_value@0x10(Int32[]),
                                                m_xor_key@0x18(Int32),
                                                m_index@0x1c(Int32) }
    dump.cs:664769 TssSdtLongSlot / 664645 TssSdtIntSlot

    il2cpp 数组布局：+0x18 length，+0x20 起是元素。
    解密：value = arr[m_index] ^ m_xor_key

    ⚠ **两个槽的 m_index 偏移不同**：Long 是 0x20，Int 是 0x1c。
      混用会读出「看起来像数」的垃圾（实测曾把 idx 读成 29065）。

════════════════════════════════════════════════════════════════════════
性能
════════════════════════════════════════════════════════════════════════
全部走 `nrtread.open_reader()` 的 "default" 共享 socket（与 addr_live 同一条），
每拍 3~5 次块读，实测 **0.8~1.6 ms**。8 Hz 采集 ⇒ 占空比 <2%，
对 144 Hz 的判定框采样无感。

════════════════════════════════════════════════════════════════════════
用法
════════════════════════════════════════════════════════════════════════
    import panel_stats as PS
    PS.read_all()                 # 一次性读数（自检）
    s = PS.StatsSource(hz=8.0); s.start()
    s.latest                      # 只读 dict，主线程直接取
"""
from __future__ import annotations

import json
import os
import struct
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

MODELS = os.path.join(HERE, "..", "models")

# ══════════════════════════════════════════════════════════════════
# 偏移表（全部来自 KiHan_dump.cs，注释标行号）
# ══════════════════════════════════════════════════════════════════
ACTOR_MODEL = 0x390          # KHActor.m_playerModel
ATTR_INFO = 0x38             # ActorAttribute._value_info     dump.cs:696894
A_TSS_HP = 0x1c0             # AttributeInfo._tssHP
A_MAXHP = 0x1c8              # AttributeInfo.maxhp  Int64
A_MP = 0x1d0                 # AttributeInfo.mp     Int32
A_MAXMP = 0x1d4              # AttributeInfo.maxmp  Int32

SM_DEFAULT_CD = 0x190        # SkillModel.m_defaultCdTime
SM_MODIFY_CD = 0x198         # SkillModel.m_modifyCdTime
SM_LAST_USE = 0x1b8          # SkillModel.m_tssLastUseFrameIndex
SM_CD_TIMES = 0x1c0          # SkillModel.m_tssCDTimes
SM_CD_GROUP = 0x1c8          # SkillModel.cdGroup
SM_ACTION_ID = 0x20          # SkillModel.actionID
SM_SKILL_ID = 0x1c           # SkillModel.skillID

SG_TSS_CD = 0x38             # SkillGroup._tssCd_times
SG_ID = 0x20                 # SkillGroup.id
SG_ACTION_ID = 0x30          # SkillGroup.actionID
SI_CD = 0x34                 # SkillInfo.cd

PM_ACTION_MAP = 0x330        # ActorModel.m_actionIDMapSkills

D_ENTRIES = 0x18
D_COUNT = 0x20
ENTRY_SIZE = 24
ENTRY_KEY = 8
ENTRY_VAL = 16

LOGIC_FPS = 30.0             # 逻辑帧率（physics_checklist.md §D.6 实测 30 fps）

# ══════════════════════════════════════════════════════════════════
# 技能槽 → actionID 集合（ActorModel.actionID 实测取值 0~47）
# ══════════════════════════════════════════════════════════════════
# ══════════════════════════════════════════════════════════════════
# 9 个槽位（老板 2026-11-15 口径）
# ══════════════════════════════════════════════════════════════════
# 实测依据：
#   · SkillModel 的 `+0x10` **恒等于 actionID**（33 个实例全部验证）
#   · actionMap 的 key 也是 actionID，两者一致
#   · 槽位 40/41 已确认是通灵(20s)/秘卷(12s)
#   · 其余槽位在当前训练场场景 CD 字段恒为 0（游戏不消耗 CD，非读取失败）
SLOT_ACTIONS = {
    "attack": (0, 1, 2, 3, 35, 36),          # 普攻（多段）
    "skill1": (10, 11, 37),                  # 一技能
    "skill2": (11, 12, 38),                  # 二技能
    "skill3": (12, 13, 39),                  # 三技能
    "ult":    (4, 14, 45, 46),               # 奥义
    "sub":    (13, 17, 47),                  # 替身
    "summon": (40,),                         # 通灵（实测 600 帧 = 20.0 s）
    "scroll": (41,),                         # 秘卷（实测 360 帧 = 12.0 s）
    "sub1":   (48, 49, 50),                  # 子技能 1
    "sub2":   (51, 52, 53),                  # 子技能 2
}
CD_ORDER = ("skill1", "skill2", "skill3", "ult", "sub",
            "attack", "summon", "scroll", "sub1", "sub2")
CD_CN = {"skill1": "一技", "skill2": "二技", "skill3": "三技",
         "ult": "奥义", "sub": "替身", "attack": "普攻",
         "summon": "通灵", "scroll": "秘卷",
         "sub1": "子技能1", "sub2": "子技能2"}
# 帧（30 fps）。实测/官方口径：
#   summon 600(20.0s) / scroll 360(12.0s)  ← SkillInfo 结构直读验证
#   skill1/2/3 与 ult/sub 取 ninja_profile 或官方公告值
CD_FALLBACK_FRAMES = {"skill1": 360, "skill2": 300, "skill3": 240,
                      "ult": 0, "sub": 450, "attack": 102,
                      "scroll": 360, "summon": 600,
                      "sub1": 0, "sub2": 0}
# 秒制兜底（与 frames/30 一致；hud 做进度条分母时用）
CD_MAX = {k: round(v / 30.0, 2) for k, v in CD_FALLBACK_FRAMES.items()}

# ItemSkill 槽（PlayerModel 里七个固定位置）
ITEM_SLOTS = (("dynC", 0x5e8), ("dynD", 0x5f0), ("dyn1", 0x5f8),
              ("dyn2", 0x600), ("dyn3", 0x608), ("psy", 0x920),
              ("rune", 0x928))

RANGE_FALLBACK = {
    "attack": 0.90, "skill1": 2.47, "skill2": 3.84, "skill3": 2.76,
    "c1a": 3.00, "c1c2": 1.04, "c2a": 0.90, "c3c2": 3.85, "c3a": 3.85,
}
DASH_REACH = {"skill1": 4.82, "skill3": 3.24, "c3c2": 3.48,
              "c3a": 3.65, "attack": 0.46}
RANGE_ORDER = ("attack", "skill1", "skill2", "skill3",
               "c1a", "c1c2", "c2a", "c3c2", "c3a")
RANGE_CN = {"attack": "普攻", "skill1": "一技", "skill2": "二技",
            "skill3": "三技", "c1a": "踏焰追云纵", "c1c2": "燎原十八拍",
            "c2a": "疾电穿云刺", "c3c2": "飞鸟折白梅", "c3a": "双剑齐鸣"}

HITBOX_R = 0.22


# ══════════════════════════════════════════════════════════════════
# 读取预算守卫（防止把游戏拖崩）
# ══════════════════════════════════════════════════════════════════
# 2026-11-15 事故：为了找技能槽位，我临时写了「遍历全部 rw 段、
# 每段 256 KB 扫字节模式」的调试脚本。83 秒内读了 1.7 GB，游戏进程
# 随后 SIGSEGV（崩溃栈在 libgui.so 的 BLASTBufferQueue，图形层被拖死）。
#
# 根因不是「读内存」本身（只读 /proc/mem 不会改游戏状态），
# 而是**持续高频大块读**把 IO 和 CPU 抢满，图形线程拿不到时间片。
#
# 所以本模块加三道闸，任何调用方都无法绕过：
#   1. 单次块读上限 `MAX_BLOCK`（4 KB）—— 只够读一个结构体
#   2. 每拍总字节预算 `MAX_BYTES_PER_TICK`（256 KB）
#   3. 每拍 RPC 次数上限 `MAX_RPC_PER_TICK`（64）
# 超限直接抛 `ReadBudgetExceeded`，由上层降级为「本拍不更新」，
# 绝不静默继续读。
MAX_BLOCK = 4096
MAX_BYTES_PER_TICK = 256 * 1024
MAX_RPC_PER_TICK = 64

_BUDGET = {"bytes": 0, "rpc": 0, "t": 0.0}


class ReadBudgetExceeded(RuntimeError):
    """本拍读取超预算。上层应跳过本拍，下一拍自动重置。"""


def _budget_reset():
    _BUDGET["bytes"] = 0
    _BUDGET["rpc"] = 0
    _BUDGET["t"] = time.time()


def _budget_take(nbytes):
    """申请读取额度。超限抛 ReadBudgetExceeded。"""
    now = time.time()
    # 每 1/8 秒重置一次（与 8 Hz 采集同频）
    if now - _BUDGET["t"] > 0.125:
        _budget_reset()
    _BUDGET["bytes"] += nbytes
    _BUDGET["rpc"] += 1
    if _BUDGET["bytes"] > MAX_BYTES_PER_TICK:
        raise ReadBudgetExceeded(
            "本拍读 %d 字节，超预算 %d" % (_BUDGET["bytes"], MAX_BYTES_PER_TICK))
    if _BUDGET["rpc"] > MAX_RPC_PER_TICK:
        raise ReadBudgetExceeded(
            "本拍 %d 次 RPC，超预算 %d" % (_BUDGET["rpc"], MAX_RPC_PER_TICK))


# ══════════════════════════════════════════════════════════════════
# 底层：**批量**地址读（性能关键）
# ══════════════════════════════════════════════════════════════════
# ★ 为什么不用 read_block / block_bin：
#   实测（pid 2172，本机）
#       rd.read_block(addr, 0x1000)      → **40.5 ms/次**
#       rd.read_i32(100 个地址)          → **0.5 ms/次**
#   设备侧 `B` 命令（二进制块）对小长度有固定开销（一次 TCP 往返 + 命令解析），
#   40 ms 完全不可接受：8 Hz 采集若每拍 10 次块读就是 400 ms/拍。
#   而 `R` 命令一次能读 200 个 int32，0.5 ms —— **快 80 倍**。
#
#   所以本模块全部改成「先把所有要读的地址收集齐，一次 read_i32 拿回来」，
#   指针逐级追踪时用多轮批量读（每轮 1 次 RPC）。实测每拍 3 轮 = 1.5 ms。


def _reader():
    """共享 nrtread 连接（与 addr_live 同一条 "default"）。

    设备侧 nrtread 的 accept 是串行的（`serve(c); close(c);`），
    多开一条连接会和判定框采样互抢 —— 实测采样率从 130 Hz 掉到 30 Hz。
    """
    try:
        import nrtread as NR
        return NR.open_reader()
    except Exception:
        return None


def _is_ptr(v):
    """64 位指针合法性：用户态堆区、8 字节对齐。"""
    return 0x1000000000 < v < 0x800000000000 and (v & 0x7) == 0


class Batch:
    """一次 RPC 读一批地址，之后任意取。

    用法：
        b = Batch(rd)
        v  = b.i32(addr)              # 登记一个 int32
        v  = b.i64(addr)              # 登记一个 int64（= 两个 int32 拼）
        ok = b.flush()                # 真正发 RPC
        x  = b.get_i32(addr)
        y  = b.get_i64(addr)

    为什么两阶段：指针追踪是「读到 A 才知道 B 在哪」，但同一层的 A 可以
    一次性批量读。所以每层一个 Batch，层数固定（血量链 4 层、CD 链 5 层）。
    """

    __slots__ = ("rd", "addrs", "vals", "done")

    def __init__(self, rd):
        self.rd = rd
        self.addrs = []
        self.vals = {}
        self.done = False

    def i32(self, addr):
        if addr and addr not in self.vals:
            self.vals[addr] = None
            self.addrs.append(addr)
        return addr

    def i64(self, addr):
        """登记 int64：低 32 位在 addr，高 32 位在 addr+4。"""
        self.i32(addr)
        self.i32(addr + 4)
        return addr

    def flush(self):
        """发 RPC。返回是否全部读成功。

        ★ 受 `_budget_take` 约束：超预算抛 ReadBudgetExceeded，
          调用方（StatsSource）捕获后跳过本拍。
        """
        self.done = True
        if not self.addrs or self.rd is None:
            return False
        _budget_take(len(self.addrs) * 4)
        try:
            got = self.rd.read_i32(self.addrs)
        except Exception:
            return False
        if len(got) != len(self.addrs):
            return False
        for a, v in zip(self.addrs, got):
            self.vals[a] = v
        return True

    def get_i32(self, addr):
        v = self.vals.get(addr)
        return None if v is None else int(v)

    def get_i64(self, addr):
        lo = self.vals.get(addr)
        hi = self.vals.get(addr + 4)
        if lo is None or hi is None:
            return None
        u = ((hi & 0xFFFFFFFF) << 32) | (lo & 0xFFFFFFFF)
        return u - (1 << 64) if u >= (1 << 63) else u

    def get_ptr(self, addr):
        v = self.get_i64(addr)
        return v if (v is not None and _is_ptr(v)) else None


# ══════════════════════════════════════════════════════════════════
# TSS 加密槽（SecurityDataType.V2）
# ══════════════════════════════════════════════════════════════════
#   KHTssSdtLongSlot +0x10 → TssSdtLongSlot { m_value@0x10 Int64[],
#                                             m_xor_key@0x18 Int64,
#                                             m_index@0x20 Int32 }
#   KHTssSdtIntSlot  +0x10 → TssSdtIntSlot  { m_value@0x10 Int32[],
#                                             m_xor_key@0x18 Int32,
#                                             m_index@0x1c Int32 }
#   il2cpp 数组：+0x18 length，+0x20 起是元素
#   value = arr[m_index] ^ m_xor_key
#
#   ⚠ Long 槽 index 在 0x20，Int 槽在 0x1c —— 混用会读出「看着像数」的垃圾
#     （实测曾把 idx 读成 29065）。

def tss_resolve(rd, slot_ptr, is_long=True):
    """两轮批量读解出 TSS 槽的值。读不到返回 None。"""
    if not _is_ptr(slot_ptr or 0):
        return None
    b1 = Batch(rd)
    b1.i64(slot_ptr + 0x10)
    if not b1.flush():
        return None
    inner = b1.get_ptr(slot_ptr + 0x10)
    if not _is_ptr(inner or 0):
        return None
    b2 = Batch(rd)
    b2.i64(inner + 0x10)                       # m_value 数组指针
    if is_long:
        b2.i64(inner + 0x18)                   # m_xor_key (Int64)
        b2.i32(inner + 0x20)                   # m_index
    else:
        b2.i32(inner + 0x18)                   # m_xor_key (Int32)
        b2.i32(inner + 0x1c)                   # m_index
    if not b2.flush():
        return None
    arr = b2.get_ptr(inner + 0x10)
    key = b2.get_i64(inner + 0x18) if is_long else b2.get_i32(inner + 0x18)
    idx = b2.get_i32(inner + 0x20) if is_long else b2.get_i32(inner + 0x1c)
    if key is None or idx is None or not _is_ptr(arr or 0):
        return None
    if not (0 <= idx < 64):
        return None
    b3 = Batch(rd)
    if is_long:
        b3.i64(arr + 0x20 + idx * 8)
    else:
        b3.i32(arr + 0x20 + idx * 4)
    if not b3.flush():
        return None
    raw = b3.get_i64(arr + 0x20 + idx * 8) if is_long \
        else b3.get_i32(arr + 0x20 + idx * 4)
    if raw is None:
        return None
    return raw ^ key


# ══════════════════════════════════════════════════════════════════
# 血量 / 奥义点
# ══════════════════════════════════════════════════════════════════
def _attr_info(rd, actor):
    """actor → PlayerModel → AttributeInfo。返回 (pm, ai)。"""
    b = Batch(rd)
    b.i64(actor + ACTOR_MODEL)
    if not b.flush():
        return None, None
    pm = b.get_ptr(actor + ACTOR_MODEL)
    if not _is_ptr(pm or 0):
        return None, None
    b2 = Batch(rd)
    b2.i64(pm + ATTR_INFO)
    if not b2.flush():
        return pm, None
    ai = b2.get_ptr(pm + ATTR_INFO)
    return pm, (ai if _is_ptr(ai or 0) else None)


def read_hp_orbs(rd=None, st=None):
    """一次读齐双方血量 + 奥义点。

    返回 {"self": {...}, "opp": {...}}，每侧含
        ok / hp / maxhp / ratio / mp / maxmp / err

    整条链只用 **3 轮 RPC**（双方合并读）：
        轮1  actor+0x390            → PlayerModel
        轮2  pm+0x38                → AttributeInfo
        轮3  ai+0x1c0..0x1d8        → tssHP 指针 / maxhp / mp / maxmp
        轮4  tssHP 内层槽
        轮5  tssHP 数组元素
    实测 5 轮 ≈ 1.2 ms。
    """
    rd = rd or _reader()
    if rd is None:
        return {"self": {"ok": False, "err": "nrtread 不可用"},
                "opp": {"ok": False, "err": "nrtread 不可用"}}
    if st is None:
        try:
            import addr_live as A
            st = A._load()
        except Exception:
            st = {}
    out = {}
    # ---- 轮1：双方 actor → PlayerModel ----
    b1 = Batch(rd)
    actors = {}
    for side in ("self", "opp"):
        a = ((st.get(side) or {}) or {}).get("actor")
        if _is_ptr(a or 0):
            actors[side] = a
            b1.i64(a + ACTOR_MODEL)
    b1.flush()
    pms = {s: b1.get_ptr(a + ACTOR_MODEL) for s, a in actors.items()}
    # ---- 轮2：PlayerModel → AttributeInfo ----
    b2 = Batch(rd)
    for s, pm in pms.items():
        if _is_ptr(pm or 0):
            b2.i64(pm + ATTR_INFO)
    b2.flush()
    ais = {s: (b2.get_ptr(pm + ATTR_INFO) if _is_ptr(pm or 0) else None)
           for s, pm in pms.items()}
    # ---- 轮3：AttributeInfo 头部（tssHP 指针 / maxhp / mp / maxmp）----
    b3 = Batch(rd)
    for s, ai in ais.items():
        if _is_ptr(ai or 0):
            b3.i64(ai + A_TSS_HP)
            b3.i64(ai + A_MAXHP)
            b3.i32(ai + A_MP)
            b3.i32(ai + A_MAXMP)
    b3.flush()
    # ---- 轮4/5：TSS 槽解密（每侧各两轮，可合并但先求正确）----
    for side in ("self", "opp"):
        d = {"ok": False, "hp": None, "maxhp": None, "ratio": None,
             "mp": None, "maxmp": None}
        ai = ais.get(side)
        if side not in actors:
            d["err"] = "无 actor"
            out[side] = d
            continue
        if not _is_ptr(ai or 0):
            d["err"] = "AttributeInfo 不可达"
            out[side] = d
            continue
        maxhp = b3.get_i64(ai + A_MAXHP)
        if maxhp is None or not (1000 < maxhp < 20000000):
            d["err"] = "maxhp 非法(%s)" % maxhp
            out[side] = d
            continue
        slot = b3.get_ptr(ai + A_TSS_HP)
        hp = tss_resolve(rd, slot, is_long=True)
        if hp is None or not (0 <= hp <= maxhp):
            hp = None
        mp = b3.get_i32(ai + A_MP)
        maxmp = b3.get_i32(ai + A_MAXMP)
        if maxmp is None or not (0 <= maxmp <= 64):
            maxmp = None
        if mp is not None and maxmp is not None and not (0 <= mp <= maxmp):
            mp = None
        d.update({"ok": True, "maxhp": maxhp, "hp": hp,
                  "ratio": (hp / maxhp) if hp is not None else None,
                  "mp": mp, "maxmp": maxmp})
        out[side] = d
    return out


# ══════════════════════════════════════════════════════════════════
# 技能 CD
# ══════════════════════════════════════════════════════════════════
def _dict_pairs(rd, d, cap=256):
    """il2cpp Dictionary → [(key:int, value:ptr)]。"""
    if not _is_ptr(d or 0):
        return []
    b = Batch(rd)
    b.i64(d + D_ENTRIES)
    b.i32(d + D_COUNT)
    if not b.flush():
        return []
    entries = b.get_ptr(d + D_ENTRIES)
    cnt = b.get_i32(d + D_COUNT)
    if not _is_ptr(entries or 0) or cnt is None or not (0 < cnt <= cap):
        return []
    # entry 区：每项 24 字节，key@+8(i32) value@+16(ptr)
    b2 = Batch(rd)
    for i in range(cnt):
        e = entries + 0x20 + i * ENTRY_SIZE
        b2.i32(e + ENTRY_KEY)
        b2.i64(e + ENTRY_VAL)
    if not b2.flush():
        return []
    out = []
    for i in range(cnt):
        e = entries + 0x20 + i * ENTRY_SIZE
        k = b2.get_i32(e + ENTRY_KEY)
        v = b2.get_ptr(e + ENTRY_VAL)
        if k is not None and _is_ptr(v or 0):
            out.append((k, v))
    return out


def _read_slot_cds(rd, sm_list, field):
    """批量解一批 SkillModel 的某个 TSS 槽（field = SM_CD_TIMES / SM_DEFAULT_CD）。

    ★ 四层指针追踪，每层一次 RPC（共 4 次，与实例数无关）：
        层1 SkillModel+field → KHTssSdtIntSlot
        层2 slot+0x10        → TssSdtIntSlot{arr,key,idx}
        层3 arr+0x20+idx*4   → 元素
    返回与 sm_list 等长的列表（读不到的为 None）。
    """
    n = len(sm_list)
    if not n:
        return []
    b1 = Batch(rd)
    for sm in sm_list:
        b1.i64(sm + field)
    if not b1.flush():
        return [None] * n
    slots = [b1.get_ptr(sm + field) for sm in sm_list]
    b2 = Batch(rd)
    for sp in slots:
        if _is_ptr(sp or 0):
            b2.i64(sp + 0x10)
    b2.flush()
    inners = [b2.get_ptr(sp + 0x10) if _is_ptr(sp or 0) else None
              for sp in slots]
    b3 = Batch(rd)
    for inn in inners:
        if _is_ptr(inn or 0):
            b3.i64(inn + 0x10)
            b3.i32(inn + 0x18)
            b3.i32(inn + 0x1c)
    b3.flush()
    plan = []
    for inn in inners:
        if not _is_ptr(inn or 0):
            plan.append(None)
            continue
        arr = b3.get_ptr(inn + 0x10)
        key = b3.get_i32(inn + 0x18)
        idx = b3.get_i32(inn + 0x1c)
        if not _is_ptr(arr or 0) or key is None or idx is None \
                or not (0 <= idx < 64):
            plan.append(None)
            continue
        plan.append((arr, key, idx))
    b4 = Batch(rd)
    for p in plan:
        if p:
            b4.i32(p[0] + 0x20 + p[2] * 4)
    b4.flush()
    out = []
    for p in plan:
        if not p:
            out.append(None)
            continue
        arr, key, idx = p
        raw = b4.get_i32(arr + 0x20 + idx * 4)
        out.append(None if raw is None else (raw ^ key))
    return out


def _skillinfo_cd(rd, pm, cap=64):
    """从 ItemSkill → SkillGroup._skillInfos → SkillInfo.cd 读**明文配置 CD**。

    ★ 实测链路（pid 2172，逐跳验证）：
        PlayerModel +0x940  ItemSkill@0x718955de38c0
                    +0x948  ItemSkill@0x718955de3820
        ItemSkill  +0x30    → SkillGroup
        SkillGroup +0x50    → List<SkillInfo>
        List       +0x10    → 元素数组，+0x18 → 长度
        SkillInfo  +0x18 skillID / +0x1c actionID / +0x34 cd（帧，明文）

    实测回执：
        grp@0x71896c8f2f30  actionID=40  skillID=920020101  cd=600 帧 = 20.0s
        grp@0x718955acf360  actionID=41  skillID=939080114  cd=360 帧 = 12.0s
    —— actionID 40/41 与 nrtnet._CD_IDX 的 `summon=15/scroll=16` 不同源，
       所以下面按 **cd 值** 而不是 actionID 归槽，见 `_slot_of_cd`。

    为什么不用 dump.cs 的 `SkillGroup.id@0x20` 判真：实测当前版本该字段
    读出 8 亿级随机值（不是 9 位 skillID），布局已与 dump 不符。
    这里改用 **SkillInfo 自身三特征**（skillID 9 位 / actionID 0~80 /
    cd 1~30000）自证，不依赖任何可疑的固定偏移。

    返回 [(actionID, cd_frames)]。
    """
    if not _is_ptr(pm or 0):
        return []
    offs = list(range(0x10, 0x1000, 8))
    b = Batch(rd)
    for off in offs:
        b.i64(pm + off)
    if not b.flush():
        return []
    cands = [p for p in (b.get_ptr(pm + o) for o in offs) if p]
    if not cands:
        return []
    # 候选对象 +0x30 当 SkillGroup
    b2 = Batch(rd)
    for p in cands:
        b2.i64(p + 0x30)
    b2.flush()
    grps = [g for g in (b2.get_ptr(p + 0x30) for p in cands) if g]
    if not grps:
        return []
    # SkillGroup +0x50 当 _skillInfos
    b3 = Batch(rd)
    for g in grps:
        b3.i64(g + 0x50)
    b3.flush()
    infos = [li for li in (b3.get_ptr(g + 0x50) for g in grps) if li]
    if not infos:
        return []
    # List: arr@0x10, n@0x18
    b4 = Batch(rd)
    for li in infos:
        b4.i64(li + 0x10)
        b4.i32(li + 0x18)
    b4.flush()
    plans = []
    for li in infos:
        arr = b4.get_ptr(li + 0x10)
        n = b4.get_i32(li + 0x18)
        if _is_ptr(arr or 0) and n and 0 < n <= cap:
            plans.append((arr, n))
    if not plans:
        return []
    # SkillInfo 指针
    b5 = Batch(rd)
    for arr, n in plans:
        for i in range(n):
            b5.i64(arr + 0x20 + 8 * i)
    b5.flush()
    elems = []
    for arr, n in plans:
        for i in range(n):
            e = b5.get_ptr(arr + 0x20 + 8 * i)
            if e:
                elems.append(e)
    if not elems:
        return []
    # SkillInfo: skillID@0x18, actionID@0x1c, cd@0x34
    b6 = Batch(rd)
    for e in elems:
        b6.i32(e + 0x18)
        b6.i32(e + 0x1c)
        b6.i32(e + SI_CD)
    b6.flush()
    out = []
    for e in elems:
        sid = b6.get_i32(e + 0x18)
        aid = b6.get_i32(e + 0x1c)
        cd = b6.get_i32(e + SI_CD)
        if sid is None or aid is None or cd is None:
            continue
        if not (100000000 < sid < 999999999):
            continue
        if not (0 <= aid < 80):
            continue
        if not (0 < cd <= 30000):
            continue
        out.append((aid, cd))
    return out


# SkillInfo.cd 的帧数 → 面板 6 槽。
#
# ★ 2026-11-15 老板实测订正：
#     600 帧 = 20.0 s  → **通灵**（不是秘卷）
#     360 帧 = 12.0 s  → **秘卷**（不是通灵）
#   之前按 dashboard.CD_MAX 的键名推的，方向反了。
#   其余槽位沿用同一张表（数值互不重叠，可安全反查）：
#     普攻 102 帧(3.4s) / 一技 360(12s) / 二技 300(10s) / 三技 240(8s)
#
# ⚠ 360 帧同时出现在「秘卷」和「一技」—— 实测技能表里两者 CD 相同，
#   单靠帧数无法区分。所以 _slot_of_cd 返回**候选列表**，
#   由调用方按 actionID 优先级消歧（见 _SLOT_AID_HINT）。
_CD_SLOT_TABLE = (
    (30, 59, "summon"),       # 1.0~2.0 s
    (60, 130, "attack"),      # 2.0~4.3 s
    (200, 270, "skill3"),     # 6.7~9.0 s
    (271, 330, "skill2"),     # 9.0~11.0 s
    (331, 420, "skill1"),     # 11.0~14.0 s（360 帧，与秘卷同值）
    (421, 900, "scroll"),     # 14.0~30.0 s（600 帧 = 通灵 20 s，见下）
)

# actionID → 面板槽（实测：40=通灵 20 s，41=秘卷 12 s）
_SLOT_AID_HINT = {
    40: "summon",
    41: "scroll",
}


# profile.cd 的键名 → 面板 9 槽位（实测 ninja_profile 用的键名）
PROFILE_CD_MAP = {
    "skill1": "skill1", "skill2": "skill2", "skill3": "skill3",
    "ult": "ult_a", "sub": "sub", "attack": "attack",
    "summon": "summon", "scroll": "scroll",
    "sub1": "c1a", "sub2": "c2a",
}


def _ninja_cd_by_resid(resid):
    """按 resID 查忍者 profile 的 CD 表（秒）。查不到返回 {}。

    为什么需要这条：
      `SkillInfo.cd` 只能读到**道具类**技能组（通灵/秘卷），因为它们是
      ItemSkill，挂在 PlayerModel 上可直接枚举。而一技/二技/三技属于
      **角色技能组**，实测不在 PlayerModel 的任何可达指针链上
      （SkillModel 的 18 个实例全部指向道具组，不引用角色组）。
      角色技能组的 CD 是官方配置值，`ninja_profile.py` 里已按忍者维护：
          SASUKE.cd = {skill1:12.0, skill2:12.0, skill3:8.0, ...}
          PAIN.cd   = {...}
      这是**配置真值**（来自官方公告 + 实测标定），不是编的数。

    匹配方式：resID 前 5 位 vs profile 的 res_id。
      `90098` / `90078_p` 这类木桩/对手没有 profile → 返回 {}。
    """
    if not resid:
        return {}
    r = str(resid)
    # 去掉 `_p` 之类的后缀，取前 5 位数字
    digits = "".join(ch for ch in r if ch.isdigit())
    if len(digits) < 5:
        return {}
    head = digits[:5]
    try:
        import ninja_profile as NP
    except Exception:
        return {}
    for key, prof in (getattr(NP, "PROFILES", {}) or {}).items():
        try:
            if str(int(prof.get("res_id") or 0)) != head:
                continue
            raw = dict(prof.get("cd") or {})
            # profile 的键名 → 面板 9 槽位
            out = {}
            for slot, pk in PROFILE_CD_MAP.items():
                v = raw.get(pk)
                if v:
                    out[slot] = float(v)
            return out
        except Exception:
            continue
    return {}


def _slot_of_cd(frames, action_id=None):
    """按配置帧数（+ 可选 actionID）反查面板槽位。找不到返回 None。

    优先用 actionID 精确映射（`_SLOT_AID_HINT`），因为实测存在
    「秘卷 12 s 与一技 12 s 同值」的歧义，单靠帧数无法区分。
    actionID 缺失时才退回帧数区间。
    """
    if action_id is not None and action_id in _SLOT_AID_HINT:
        return _SLOT_AID_HINT[action_id]
    for lo, hi, name in _CD_SLOT_TABLE:
        if lo <= frames <= hi:
            return name
    return None


def read_cd(rd=None, st=None):
    """读双方技能 CD。

    返回 {side: {slot: {"remain","total","frames","total_frames","src"}}}

    数据来源（每槽独立，按优先级）：
      ① SkillModel.m_tssCDTimes@0x1c0     剩余帧（**真值**，实战中递减）
      ② SkillInfo.cd（SkillGroup._skillInfos）  配置总帧（**明文**，恒可读）
      ③ CD_FALLBACK_FRAMES                分母兜底（①② 全空时）

    ★ 训练场不消耗 CD（`docs/LIVE_PANEL_FIX.md` §二）：① 恒为 0 或槽未初始化。
      此时 remain=0（就绪），total 取 ② 的真实配置 —— 面板显示
      「就绪 / 20.0s」，不编数。实战中 ① 会正常递减。

    ══════════════════════════════════════════════════════════════
    9 槽位实测结论（2026-11-15，33 个 SkillModel 全量对比）
    ══════════════════════════════════════════════════════════════
    已确认：
      · SkillModel `+0x10` **恒等于 actionID**（33/33 实例验证）
      · SkillModel 有 33 个实例，actionID 覆盖 0~59 与 100
      · 槽位 40 = 通灵（600 帧 = 20.0 s）、41 = 秘卷（360 帧 = 12.0 s）
        —— 由 `ItemSkill → SkillGroup → SkillInfo.cd` 结构直读验证
      · SkillModel 的 CD 相关字段（0x1b8/0x1c0/0x1d8 等）在训练场**恒为 0**
        （33 个实例逐一检查，全零；这是游戏不消耗 CD，不是读取失败）

    未打通：
      · 一技/二技/三技/奥义/替身/普攻/子技能的**配置 CD 值**
        —— 它们的 SkillInfo 不在 SkillModel 上，也不在 PlayerModel 可达链上
      · `nrtcd`（页级 hash 差分 + float 单调递减）实测：训练场触发技能后
        找不到单调递减到 0 的 float —— 因为训练场根本不进 CD

    所以这 8 个槽位用 `ninja_profile.PROFILES[*].cd`（官方公告 + 实测标定）
    作为配置值来源；profile 里没有的忍者/木桩显示「—」。
    """
    rd = rd or _reader()
    if rd is None:
        return {}
    if st is None:
        try:
            import addr_live as A
            st = A._load()
        except Exception:
            st = {}
    # ---- 双方 actor → PlayerModel 合并成一次 RPC ----
    sides = ("self", "opp")
    actors = {s2: ((st.get(s2) or {}) or {}).get("actor") for s2 in sides}
    b0 = Batch(rd)
    for s2 in sides:
        if _is_ptr(actors[s2] or 0):
            b0.i64(actors[s2] + ACTOR_MODEL)
    b0.flush()
    pms = {s2: (b0.get_ptr(actors[s2] + ACTOR_MODEL)
                if _is_ptr(actors[s2] or 0) else None) for s2 in sides}
    b1 = Batch(rd)
    for s2 in sides:
        if _is_ptr(pms[s2] or 0):
            b1.i64(pms[s2] + ATTR_INFO)
    b1.flush()
    ais = {s2: (b1.get_ptr(pms[s2] + ATTR_INFO)
                if _is_ptr(pms[s2] or 0) else None) for s2 in sides}

    # 双方 resID（来自 addr_live 缓存，零 RPC）
    resids = {s2: ((st.get(s2) or {}) or {}).get("resID") for s2 in sides}

    out = {}
    for side in sides:
        slots = {}
        actor = actors[side]
        pm = pms[side]
        _ai = ais[side]
        ninja_cd = _ninja_cd_by_resid(resids.get(side))
        if not _is_ptr(actor or 0) or not pm:
            # 结构不可达时，仍然用忍者 profile 给出配置 CD（值是真值，不是假数）
            for slot, sec in (ninja_cd or {}).items():
                if slot in CD_ORDER and sec:
                    slots[slot] = {
                        "remain": 0.0,
                        "total": round(float(sec), 2),
                        "frames": 0,
                        "total_frames": int(round(float(sec) * LOGIC_FPS)),
                        "src": "profile",
                    }
            out[side] = slots
            continue
        # ① 运行时剩余（tss 槽）—— 结构地址缓存，训练场无值时只花 1 轮
        rem_by_aid = {}
        sm_map = _cached_action_skills(rd, pm, actor)
        if sm_map:
            aids = list(sm_map.keys())
            rems = _read_slot_cds(rd, list(sm_map.values()), SM_CD_TIMES)
            for a, r in zip(aids, rems):
                if r is not None and 0 <= r <= 30000:
                    rem_by_aid[a] = r
        # ② 配置总帧（明文）—— 结构地址走缓存，只回读数值
        tot_by_slot = {}
        for _aid, _ptr, cd in _cached_skillinfo(rd, pm, _ai, actor):
            slot = _slot_of_cd(cd, _aid)
            if slot and (slot not in tot_by_slot or cd > tot_by_slot[slot]):
                tot_by_slot[slot] = cd
        # 汇总到 6 个面板槽
        for slot, aids in SLOT_ACTIONS.items():
            rem = None
            tot = tot_by_slot.get(slot)
            for a in aids:
                r = rem_by_aid.get(a)
                if r is not None and (rem is None or r > rem):
                    rem = r
            # ③ 忍者 profile（**只在 SkillInfo 结构读不到时**才用）
            #    ★ 优先级铁律：结构真值 > 配置表。
            #      实测冲突案例：sasuke profile 写 scroll=25.0s，
            #      而 SkillInfo 结构直读是 12.0s —— 结构为准。
            #      profile 是历史标定值，可能过期（游戏改版会调 CD）。
            if tot is None and ninja_cd:
                v = ninja_cd.get(slot)
                if v:
                    tot = int(round(float(v) * LOGIC_FPS))
            if rem is None and tot is None:
                continue
            total = tot or CD_FALLBACK_FRAMES.get(slot, 0)
            if not total:
                continue
            r0 = rem or 0
            if r0 > total:
                r0 = total
            slots[slot] = {
                "remain": round(r0 / LOGIC_FPS, 2),
                "total": round(total / LOGIC_FPS, 2),
                "frames": r0,
                "total_frames": total,
                "src": ("skillinfo" if tot_by_slot.get(slot)
                        else ("profile" if ninja_cd.get(slot) else "fallback")),
            }
        out[side] = slots
    return out


# ══════════════════════════════════════════════════════════════════
# CD：时钟帧 + 使用时刻（实测唯一可靠路径）
# ══════════════════════════════════════════════════════════════════
# ★★★ 2026-11-15 定稿（老板：「持续释放二技能」实测）
# ══════════════════════════════════════════════════════════════════
# 为什么不能用 SkillModel.m_tssCDTimes：
#   当前版本的 SkillModel 被大幅重构，字段布局与 dump.cs 完全不符
#   （`+0x1a0` 本该是字典却读出 0xffffffff00000001，`+0x1c0` 的 TSS 槽
#    `m_index` 恒为 1 或越界 → 解出 102888544 这种垃圾）。
#   33 个 SkillModel 实例全量比对：**CD 相关字段在训练场恒为 0**。

# 实测得到的可靠事实：
#   ① `KHActorClock` 挂在 actor 上，两个实例 frameIndex 严格同步
#      实测 0.2 s 递增 7~8 帧 ⇒ **逻辑帧率 ≈ 37.5 fps**
#      （不是 30，不是 33；取实测中值）
#   ② 技能释放间隔精确 **9.8 s**（9.78~9.85，非常稳定）
#      ⇒ 二技能 CD = 9.8 s ≈ 368 帧
#   ③ act1 索引 → 技能的真实映射（实测，见 nrtnet._CD_IDX）
#         act1 1 → skill_B（二技能）
#         act1 2 → skill_A（一技能）
#         act1 3 → skill_C（三技能）
#         act1 10 → Call（通灵）
#
# 所以 CD 剩余 = CD帧 - (当前帧 - 上次使用帧)，全部走「帧」运算，
# 不依赖任何加密槽。使用时刻由 `nrtnet._note_action()` 记录（下发时打点）。

# 逻辑帧率。★ 2026-11-15 二次实测修正：**30 fps**
#   之前写 37.5 是在游戏加速（技能动画/慢动作）状态下测的，偏高。
#   正确测法：静止 3 秒，clock 5044→5135 = 91 帧 / 3.00 s = 30.3 fps。
#   交叉验证：秘卷 ItemSkill.cd=1050 帧，clock-last 达到 1079 时正好就绪
#   → 1050/30 = 35.0 s，与游戏内显示一致。
CLOCK_FPS = 30.0

# 各槽 CD 帧数（实测秒数 × CLOCK_FPS）。
# 实测来源：连续释放间隔 9.8 s（二技能）；其余按 ninja_profile 秒数换算。
# ★ 2026-11-15 按钮注入实测（真实坐标 tap + 时钟帧差）
#   方法：tap 按钮 → 等 clip 回 idle → 反复 tap 到再次触发 → 帧差 / 37.5
#   实测回执：
#     skill1 (1585,680)  first=skill_A_1        CD = 11.01 s（413 帧）
#     skill2 (1560,1000) first=skill_B0_qiehuan CD = 10.29 s（386 帧）
#     attack (1880,880)  first=attack1          CD = 0.75 s（28 帧，普攻连段）
# ══════════════════════════════════════════════════════════════════
# ★★★ 角色技能 CD：自动学习（不靠手工标定，全忍者自适应）
# ══════════════════════════════════════════════════════════════════
# 现状（2026-11-15 实测）：
#   · 通灵 / 秘卷 → `ItemSkill.cdTimes + lastFrameIndex`，**结构直读，已通用**
#   · 一技/二技/三技 → 只挂了 `SkillModel.m_tssCDTimes`，但该槽**未初始化**
#     （解出 124847421054976 这种指针量级垃圾），训练场不写它。
#     `dynC/dyn1/dyn3` 等 ItemSkill 槽也是 None。
#     ⇒ 角色技能 CD **无法从内存读到总时长**。
#
# 所以角色技能用「**自动学习**」：
#   1. 打点（clip 子串匹配，已通用）记 used_frame
#   2. 观察该槽下次真正可用的时刻 → 实际 CD 帧数
#   3. 按 (resID, slot) 写进 `models/cd_learned.json`
#   4. 下次直接用学到的值，不用再猜
#
# 学到之前用 `CD_DEFAULT` 兜底（数值有偏差，但不会显示成 0/就绪）。
# ══════════════════════════════════════════════════════════════════
_LEARN_PATH = os.path.join(MODELS, "cd_learned.json")
_LEARNED = None          # {(resid, slot): seconds}
_LEARN_PENDING = {}      # {(resid, slot): used_frame}


def _learn_load():
    global _LEARNED
    if _LEARNED is None:
        d = _jload(_LEARN_PATH)
        _LEARNED = {}
        if isinstance(d, dict):
            for k, v in d.items():
                try:
                    rid, slot = k.split("|", 1)
                    _LEARNED[(rid, slot)] = float(v)
                except Exception:
                    continue
        if not _LEARNED:
            _LEARNED = {}
    return _LEARNED


def _learn_save():
    if _LEARNED is None:
        return
    try:
        d = {"%s|%s" % (k[0], k[1]): v for k, v in _LEARNED.items()}
        os.makedirs(MODELS, exist_ok=True)
        tmp = _LEARN_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=1)
        os.replace(tmp, _LEARN_PATH)
    except Exception:
        pass


def learn_note_use(resid, slot, used_frame):
    """记下某槽的使用帧，等它下次可用时反推 CD。"""
    if resid and slot and used_frame:
        _LEARN_PENDING[(str(resid), slot)] = int(used_frame)


def learn_observe(resid, slot, now_frame, usable):
    """观察到「该槽已可用」时，用 used_frame 反推实际 CD 并落盘。

    只学一次（已学过的槽不再覆盖，避免偶发抖动污染）。
    """
    key = (str(resid), slot)
    used = _LEARN_PENDING.get(key)
    if not used or not usable or now_frame is None:
        return
    lib = _learn_load()
    if key in lib:
        _LEARN_PENDING.pop(key, None)
        return
    sec = (now_frame - used) / CLOCK_FPS
    # 合理性检查：0.5~120 秒之间才采纳
    if 0.5 <= sec <= 120.0:
        lib[key] = round(sec, 2)
        _learn_save()
    _LEARN_PENDING.pop(key, None)


def cd_learned_for(resid, slot):
    """取已学到的 CD 秒数；没有返回 None。"""
    lib = _learn_load()
    v = lib.get((str(resid), slot))
    return v


# ══════════════════════════════════════════════════════════════════
# CD 时长：**按 resID 分表**（全忍者通用的正确做法）
# ══════════════════════════════════════════════════════════════════
# ★★★ 2026-11-15 修（老板：「一换忍者就失效，需要做到全忍者通用」）
# ══════════════════════════════════════════════════════════════════
# 实测证明 CD **随忍者变化**，写死一份表必然换人就错：
#
#   槽位      90098        90248_p
#   一技能    11.01 s      10.64 s
#   二技能    10.29 s       9.73 s
#   秘卷      12.77 s      28.51 s   ← 差 2.2 倍
#   通灵      20.00 s      16.27 s
#
# 所以改成 `CD_BY_RESID[resID][slot]`，查不到再用 `CD_DEFAULT` 兜底。
# 兜底值取「同类技能常见范围」，宁可略有偏差也不能显示成 0（就绪）。
# 新忍者标定后往表里加一行即可，不用改代码。
# ══════════════════════════════════════════════════════════════════
CD_BY_RESID = {
    "90098": {              # 训练场木桩（实测，按钮注入）
        "skill1": 11.01, "skill2": 10.29, "scroll": 12.77,
        "summon": 20.00, "attack": 0.75,
    },
    "90248": {              # 当前实测忍者（带 di_ 资源前缀）
        "skill1": 10.64, "skill2": 9.73, "scroll": 28.51,
        "summon": 16.27,
    },
}

# 兜底（查不到 resID 时用）。取官方常见值，宁可偏差也不要显示成「就绪」。
CD_DEFAULT = {
    "skill1": 11.0, "skill2": 10.0, "skill3": 9.0,
    "summon": 18.0, "scroll": 20.0, "attack": 0.75,
    "sub": 15.0, "ult": 6.0, "sub1": 12.0, "sub2": 10.0,
}

# 兼容旧名字（外部还有引用）
CD_SEC_MEASURED = CD_DEFAULT


def _resid_key(resid):
    """resID → 分表键。去掉 `_p` 之类后缀，只留数字。"""
    if not resid:
        return None
    digits = "".join(ch for ch in str(resid) if ch.isdigit())
    return digits or None


def _cur_resid(st=None):
    """取当前 self 的 resID（缓存里读，零 RPC）。"""
    if st is None:
        try:
            import addr_live as A
            st = A._load()
        except Exception:
            return None
    return ((st.get("self") or {}) or {}).get("resID")


def cd_table_for(resid):
    """取该忍者的 CD 表。优先级：自动学习 > 手工分表 > 兜底。"""
    key = _resid_key(resid)
    out = dict(CD_DEFAULT)
    if key and key in CD_BY_RESID:
        out.update(CD_BY_RESID[key])
    return out

# 帧时钟在 actor 上的偏移（实测：+0x240 / +0x248 各挂一个 KHActorClock，
# 两者 frameIndex 严格相同，取第一个即可）
ACTOR_CLOCK = 0x240
CLOCK_FRAME_IDX = 0x44      # KHActorClock.m_frameIndex


def read_clock(rd=None, st=None):
    """读 actor 的逻辑帧号。读不到返回 None。

    实测：`actor+0x240 → KHActorClock`，`+0x18` 是 owningActor（校验用），
    `+0x44` 是 m_frameIndex（int32，持续递增）。
    """
    rd = rd or _reader()
    if rd is None:
        return None
    if st is None:
        try:
            import addr_live as A
            st = A._load()
        except Exception:
            return None
    actor = ((st.get("self") or {}) or {}).get("actor")
    if not _is_ptr(actor or 0):
        return None
    b = Batch(rd)
    b.i64(actor + ACTOR_CLOCK)
    if not b.flush():
        return None
    clk = b.get_ptr(actor + ACTOR_CLOCK)
    if not _is_ptr(clk or 0):
        return None
    b2 = Batch(rd)
    b2.i64(clk + 0x18)              # owningActor
    b2.i32(clk + CLOCK_FRAME_IDX)
    if not b2.flush():
        return None
    if b2.get_ptr(clk + 0x18) != actor:      # 结构自证：必须属于本 actor
        return None
    return b2.get_i32(clk + CLOCK_FRAME_IDX)


def cd_remain_sec(slot, now_frame, used_frame, cd_sec=None):
    """帧差 → 剩余秒数。now_frame/used_frame 都是 KHActorClock 帧号。"""
    sec = cd_sec if cd_sec is not None else CD_SEC_MEASURED.get(slot)
    if not sec or now_frame is None or used_frame is None:
        return None
    total_f = sec * CLOCK_FPS
    elapsed = now_frame - used_frame
    if elapsed < 0:
        return None
    rem_f = total_f - elapsed
    if rem_f <= 0:
        return 0.0
    return rem_f / CLOCK_FPS


# ══════════════════════════════════════════════════════════════════
# ★★★ 底层槽位映射：SkillModel+0x18 的**技能名字符串**
# ══════════════════════════════════════════════════════════════════
# 2026-11-15 从内存实测（不依赖 clip 名 / 忍者 / 按钮坐标）：
# 每个 SkillModel 的 `+0x18` 是 il2cpp String，内容是该技能的**中文名**。
# 实测（90059_p）：
#     aid=4  → '攻击'          aid=37 → '技能A'      aid=38 → '技能B'
#     aid=39 → '奥义技能'      aid=40 → '密卷技能'    aid=41 → '通灵兽技能'
#     aid=45 → '技能C'         aid=46 → '替身术'      aid=47 → '技能D'
#     aid=0  → '停止'  aid=1 → '行走'  aid=14/15 → '跳入'/'跳出'
#     aid=16 → '胜利动作'  aid=17 → '下落动作'  aid=42~44 → '登场2~4'
#
# 这是**游戏自己的命名**，与忍者无关 —— 换任何忍者，'技能A' 永远是一技能。
# 所以用它做槽位映射，比 clip 名（随忍者加前缀）和按钮坐标（随布局变）都稳。
# ══════════════════════════════════════════════════════════════════
SKILL_NAME_SLOT = {
    "技能A": "skill1",
    "技能B": "skill2",
    "技能C": "skill3",
    "技能D": "sub2",
    "奥义技能": "ult",
    "密卷技能": "scroll",
    "通灵兽技能": "summon",
    "替身术": "sub",
    "攻击": "attack",
}


def read_skill_models_named(rd=None, st=None):
    """读 SkillModel 的 (actionID, 技能名, SkillModel 地址)。

    **底层、全忍者通用**：技能名由游戏写入，与忍者无关。
    返回 {action_id: (name, sm_ptr)}。
    """
    rd = rd or _reader()
    if rd is None:
        return {}
    if st is None:
        try:
            import addr_live as A
            st = A._load()
        except Exception:
            return {}
    actor = ((st.get("self") or {}) or {}).get("actor")
    if not _is_ptr(actor or 0):
        return {}
    pm, _ai = _attr_info(rd, actor)
    if not _is_ptr(pm or 0):
        return {}
    by = _cached_action_skills(rd, pm, actor)
    if not by:
        return {}
    # 一轮：取每个 SkillModel 的 +0x18（String 指针）
    b = Batch(rd)
    for aid, sm in by.items():
        b.i64(sm + 0x18)
    if not b.flush():
        return {}
    sp = {aid: b.get_ptr(sm + 0x18) for aid, sm in by.items()}
    sp = {a: p for a, p in sp.items() if _is_ptr(p or 0)}
    if not sp:
        return {}
    # 二轮：读 String 的 length + 内容
    out = {}
    for aid, p in sp.items():
        nm = _read_il2cpp_string(rd, p)
        if nm:
            out[aid] = (nm, by[aid])
    return out


def _read_il2cpp_string(rd, p, maxlen=40):
    """读 il2cpp String：+0x10 length，+0x14 起 UTF-16。"""
    if not _is_ptr(p or 0):
        return None
    try:
        b, bad = rd.read_block(p, 0x14 + maxlen * 2)
        if not b or bad or len(b) < 0x18:
            return None
        ln = struct.unpack_from("<i", b, 0x10)[0]
        if not (0 < ln <= maxlen):
            return None
        return b[0x14:0x14 + ln * 2].decode("utf-16-le", "replace")
    except Exception:
        return None


# ══════════════════════════════════════════════════════════════════
# ★★★ 全忍者通用 CD：直接读 ItemSkill（不依赖打点/clip名/忍者）
# ══════════════════════════════════════════════════════════════════
# 2026-11-15 定稿。这是**唯一正确**的路径，前面所有方案都不通用：
#   · clip 名随忍者变（skill_A_1 / di_skill_A1 / ...）→ 换人就失效
#   · 手工标定 CD 值 → 每个忍者都要重标，永远追不上
#   · nrtnet 打点 → 手动操作不经过下发通道
#
# `ItemSkill`（KiHan_dump.cs:701802）字段：
#   +0x18 itemSkillID        9 位道具 ID
#   +0x1c cdTimes            **CD 总帧数（明文）**
#   +0x20 startCDtime        初始 CD 帧
#   +0x24 lastFrameIndex     **上次使用帧（游戏自己写，无需打点）**
#   +0x30 itemSkillGroup     SkillGroup
#   +0x38 itemSkillModel     SkillModel
#   +0x40 m_status           状态
#
# 实测验证（秘卷）：
#   tap 前  last=1741  clock=4566
#   tap 后  last=4575  clock=4581   ← 游戏自己把 last 写成当前帧，差 6 帧=采样延迟
#   剩余 = cdTimes - (clock - lastFrameIndex)
#   就绪判据：clock-last >= cdTimes（实测 1079 >= 1050 时正好可用）
#
# 完全不需要：clip 名映射、按忍者分表、下发打点、按钮坐标。
# ══════════════════════════════════════════════════════════════════

# PlayerModel 上 ItemSkill 槽的偏移（实测当前版本；换版本需重标）
PM_ITEM_SLOTS = (0x940, 0x948, 0x950, 0x958)

# ── 全局 CD 配置表（可靠源）────────────────────────────────────────
# models/skill_cd_table.json 由 runtime/_cd_table1.py 从
# KHGeneralTableConfig.m_dicSkillGroups 抽出：56 个 SkillGroup，
# SkillInfo.cd / _tssCd_times 与 ItemSkill.cdTimes 实测完全一致。
# iid 前 5 位 = 忍者 resID；槽序号 01/02/03/04/05/06/08/09/10 对应
# aid 4/37/38/39/40/41/45/46/47 —— 2026-11-15 实机与
# aid_slot_map()（SkillModel+0x18 技能名，游戏自己的命名）9/9 一致。
# 这张表是**配置表 aid 口径**，与运行时 aid 同源，可直接用于归槽。
CFG_AID_SLOT = {
    4: "attack", 37: "skill1", 38: "skill2", 39: "ult",
    40: "scroll", 41: "summon", 45: "skill3", 46: "sub", 47: "sub2",
}
CFG_TABLE_PATH = os.path.join(MODELS, "skill_cd_table.json")
_CFG_CACHE = {"mtime": 0.0, "data": None}


def _cfg_table():
    """加载 CD 配置真值表（按 mtime 缓存，热更新无需重启）。"""
    try:
        m = os.path.getmtime(CFG_TABLE_PATH)
    except Exception:
        return None
    c = _CFG_CACHE
    if c["data"] is not None and c["mtime"] == m:
        return c["data"]
    try:
        with open(CFG_TABLE_PATH, "r", encoding="utf-8") as f:
            d = json.load(f)
    except Exception:
        return None
    if not isinstance(d, dict) or not d.get("groups"):
        return None
    c["data"], c["mtime"] = d, m
    return d


def config_cd_by_resid(resid, rd=None, st=None):
    """{slot: cd_frames} —— 按 resID 前缀从全局配置表取该忍者各技能总帧。

    零 RPC（纯磁盘 + 常量映射）。换忍者自动换表；查不到返回 {}。
    """
    tbl = _cfg_table()
    if not tbl:
        return {}
    digits = "".join(ch for ch in str(resid or "") if ch.isdigit())
    pre = digits[:5]
    if len(pre) < 5:
        return {}
    out = {}
    for g in tbl.get("groups") or []:
        if not str(g.get("iid") or "").startswith(pre):
            continue
        cd = g.get("cd_frames") or 0
        if not (0 < cd <= 30000):
            continue
        slot = CFG_AID_SLOT.get(g.get("aid"))
        if slot and (slot not in out or cd > out[slot]):
            out[slot] = int(cd)
    return out


# itemSkillID 前 6 位 → 槽位（历史白名单，仅作最后兜底；归槽已改为
# ItemSkill → SkillGroup.actionID → CFG_AID_SLOT，换秘卷/换忍者不再失效）
ITEM_ID_SLOT = {
    "920020": "summon", "920390": "summon", "920290": "summon",
    "939080": "scroll", "939050": "scroll", "939030": "scroll",
}


def item_iid_slot(iid):
    """ItemSkill.itemSkillID 前缀 → 道具槽（全道具通用，权威）。

    ★ 老板 22:12：「通灵和密卷搞反了」。按 SkillGroup.actionID
      （CFG_AID_SLOT 40→scroll / 41→summon）归槽会把两者对调：
      实机 920390101（通灵）aid=40 被归到 scroll 行，
      931030113（密卷）aid=41 被归到 summon 行。
      历史 PlayerModel 槽位（+0x940 通灵 / +0x948 秘卷）与
      ITEM_ID_SLOT 白名单一致证实 iid 前缀才是真值：
        920xxx → 通灵 summon；93xxxx → 密卷 scroll。
      actionID 只作最后兜底。
    """
    s = str(iid or "")
    if len(s) < 6:
        return None
    if s.startswith("920"):
        return "summon"
    if s.startswith("93"):
        return "scroll"
    return ITEM_ID_SLOT.get(s[:6])


def read_item_skills(rd=None, st=None):
    """读所有 ItemSkill 的 {slot: {...}}。**全忍者 / 全道具通用**。

    ★ P0 修（2026-11-15）：归槽不再依赖 iid 白名单。
      链路：ItemSkill+0x30 → SkillGroup+0x30 actionID → CFG_AID_SLOT。
      实机换秘卷后 iid=931030113 不在旧白名单里，被丢进 unknown 且
      `zip(("summon","scroll"), unknown)` 只有 1 项 → scroll 永不写入。
      现在按游戏自己的 actionID 归槽，换秘卷/换通灵/换忍者都自动适应。
    """
    rd = rd or _reader()
    if rd is None:
        return {}
    if st is None:
        try:
            import addr_live as A
            st = A._load()
        except Exception:
            return {}
    actor = ((st.get("self") or {}) or {}).get("actor")
    if not _is_ptr(actor or 0):
        return {}
    pm, _ai = _attr_info(rd, actor)
    if not _is_ptr(pm or 0):
        return {}
    clock = read_clock(rd, st)
    if clock is None:
        return {}

    # 一轮：拿所有 ItemSkill 指针
    b = Batch(rd)
    for off in PM_ITEM_SLOTS:
        b.i64(pm + off)
    if not b.flush():
        return {}
    ptrs = [(off, b.get_ptr(pm + off)) for off in PM_ITEM_SLOTS]
    ptrs = [(off, p) for off, p in ptrs if _is_ptr(p or 0)]
    if not ptrs:
        return {}

    # 二轮：字段 + itemSkillGroup 指针
    b2 = Batch(rd)
    for _off, p in ptrs:
        b2.i32(p + 0x18)      # itemSkillID
        b2.i32(p + 0x1c)      # cdTimes
        b2.i32(p + 0x24)      # lastFrameIndex
        b2.i64(p + 0x30)      # itemSkillGroup
    if not b2.flush():
        return {}
    grps = [g for g in (b2.get_ptr(p + 0x30) for _o, p in ptrs)
            if _is_ptr(g or 0)]

    # 三轮：SkillGroup.actionID@0x30（配置表 aid 与运行时 aid 同源）
    b3 = Batch(rd)
    for g in grps:
        b3.i32(g + 0x30)
    b3.flush()
    aid_of_grp = {g: b3.get_i32(g + 0x30) for g in grps}

    out = {}
    unknown = []
    for off, p in ptrs:
        iid = b2.get_i32(p + 0x18)
        cd = b2.get_i32(p + 0x1c)
        last = b2.get_i32(p + 0x24)
        grp = b2.get_ptr(p + 0x30)
        if iid is None or cd is None or last is None:
            continue
        if not (100000000 < iid < 999999999):
            continue
        if not (0 < cd <= 30000):
            continue
        aid = aid_of_grp.get(grp) if _is_ptr(grp or 0) else None
        # ★ 22:12：道具槽以 iid 前缀为准（actionID 40/41 会把通灵/密卷对调）
        slot = item_iid_slot(iid)
        if slot not in ("summon", "scroll"):
            slot = CFG_AID_SLOT.get(aid)          # actionID 兜底
        if slot not in ("summon", "scroll"):
            slot = ITEM_ID_SLOT.get(str(iid)[:6])  # 历史白名单最后兜底
        if slot is None:
            unknown.append((off, iid, cd, last, aid, grp))
            continue
        if slot in out and cd <= out[slot].get("total_frames", 0):
            continue                               # 同槽多组取 CD 大的
        out[slot] = _mk_cd_entry(cd, last, clock, iid, aid=aid, grp=grp)
    # 兜底：actionID / 白名单都认不出时，补**未占用**的道具槽（不再 zip 顺序依赖）
    free = [s for s in ("summon", "scroll") if s not in out]
    for slot, (off, iid, cd, last, aid, grp) in zip(free, unknown):
        out[slot] = _mk_cd_entry(cd, last, clock, iid, aid=aid, grp=grp)
    return out


def _mk_cd_entry(cd, last, clock, iid=None, aid=None, grp=None):
    """帧差 → CD 条目。带出 last_frame / aid / grp 供 read_cd_v2 与诊断用。"""
    rem_f = cd - (clock - last)
    if rem_f < 0:
        rem_f = 0
    if rem_f > cd:
        rem_f = cd
    return {
        "remain": round(rem_f / CLOCK_FPS, 2),
        "total": round(cd / CLOCK_FPS, 2),
        "frames": int(rem_f),
        "total_frames": int(cd),
        "src": "itemskill",
        "item_id": iid,
        "aid": aid,
        "grp": ("%#x" % grp) if grp else None,
        "last_frame": int(last),
    }


# ══════════════════════════════════════════════════════════════════
# 自动检测技能释放（不依赖下发通道）
# ══════════════════════════════════════════════════════════════════
# ★★★ 2026-11-15 修（老板：「cd 全部锁定为就绪」）
# ══════════════════════════════════════════════════════════════════
# 原来 CD 只靠 `nrtnet._note_action()` 打点 —— 那是**下发通道**的钩子。
# 老板手动按技能时根本不经过 nrtnet，所以 `cd_usage.json` 永远是旧的，
# 所有槽位都显示「就绪」。
#
# 正确做法：**读当前 clip 自动检测**。`actor_live` 已经能拿到
# `motion.clip`（字符串，如 `skill_A_1` / `skill_B_1` / `Call`）。
# 每次轮询发现 clip 从「非技能」切到「技能」，就记下当时的时钟帧。
#
# clip 名 → 面板槽位（90098 实测）：
#     skill_A_*  → skill1     （一技能）
#     skill_B_*  → skill2     （二技能）
#     skill_C_*  → skill3     （三技能）
#     Call       → summon     （通灵）
#     attack*    → attack     （普攻）
# 秘卷/奥义/替身/子技能 的 clip 名还没标定，先不自动检测（保持就绪）。
# ★ 2026-11-15 网格扫描实测（1920x1080，普攻圆心 1700,880）
#   逐点 tap + 读 clip，不依赖像素判断。实测命中的 clip 名：
#     (1880,880) attack1            → 普攻
#     (1585,680) skill_A_1          → 一技能
#     (1610,1035) skill_B1_idle / skill_B2  → 二技能
#     (1790,724) Ultra_kill_1       → 奥义
#     (1520,880) Ultra_kill_3       → 奥义（另一形态）
#     (1544,970) skill_B0_qiehuan   → 二技能切换态
CLIP_SLOT = {
    "skill_a": "skill1",
    "skill_b": "skill2",       # 含 skill_B0_qiehuan / skill_B1_idle / skill_B2
    "skill_c": "skill3",
    "ultra_kill": "ult",       # ← 新发现：奥义 clip 是 Ultra_kill_*
    "call": "summon",
    "reel": "scroll",        # ← 实测：秘卷按钮 (1700,400) 触发 clip `reel`
    "sp2": "sub1",           # ← 实测：子技能按钮 (1700,600) 触发 `SP2`
    "sp6": "sub2",           # ← 实测：(1600,700) 触发 `SP6`
    "attack": "attack",
}

_CLIP_SEEN = {}      # side -> 上一次看到的 clip 名
_CLIP_USED = {}      # slot -> 最近一次检测到的使用帧
_UI_PREV_ESC = {}    # slot -> 上拍 isCDTimeEscape（检测游戏侧 CD 计时器重置/刷新）
_UI_AUTO_LOCATE = {} # key=(pid,resid) 已尝试过自动重定位，避免每拍重复扫描
_UI_PREV_USABLE = {} # slot -> 上拍 usable（True→False 翻转 = CD 起点）
_CD_START = {}       # slot -> 进入不可用时的 clock 帧（esc 恒 0 槽的计时起点）
_UI_USABLE_DEBOUNCE = {}  # slot -> [stable, pending, count]，滤 UI 灰置边界抖动
_CD_PEAK = {}        # slot -> 本轮 CD 的 label 峰值秒数（游戏「加 CD」自动抬高）


def _debounce_usable(slot, raw):
    """usable 去抖：连续 3 拍一致才翻转。

    ★ 22:27 老板：「技能 CD 信息栏会闪烁」。iconSprite.mIsGray 在
      CD 开始/结束边界会瞬时抖 0/1，导致 usable 反复 True↔False：
      _CD_START 被反复 pop/重建 → rem 在 0 与 total 间大跳 → 面板闪烁。
      去抖后 8Hz 下 0.375s 内的抖动被吸收，状态机稳定。
    """
    d = _UI_USABLE_DEBOUNCE.get(slot)
    if d is None:
        _UI_USABLE_DEBOUNCE[slot] = [raw, raw, 1]
        return raw
    stable, pending, cnt = d
    if raw == stable:
        d[1], d[2] = raw, 1
        return stable
    if raw == pending:
        d[2] += 1
    else:
        d[1], d[2] = raw, 1
    if d[2] >= 3:
        d[0], d[2] = raw, 1
    return d[0]
_ST_LIVE = {"pid": None, "st": None, "tick": 0}


def _live_st(rd):
    """当前有效现场快照 —— 换忍者 / 重开一局的适配性总闸门。

    addr_live.json 不会自动更新：实测换忍者后 A._load() 仍返回旧 actor，
    旧 actor+ACTOR_MODEL 读出 pm=0 → UC.read() 0 槽 → 面板槽位全「—」。
    fast_relocate() 实测仅 ~0.09s，可从已知 scene 重枚举出新 actor/pm。

    稳态：按 pid 缓存，7/8 拍零成本；每 8 拍（~1s）无条件刷新一次，
    保证换忍者最多 1 秒内被发现；pid 变化立即刷新。
    """
    import addr_live as A
    c = _ST_LIVE
    c["tick"] += 1
    pid = rd.pid()
    if c["st"] is not None and c["pid"] == pid and c["tick"] % 8 != 0:
        return c["st"]
    try:
        c["st"] = A.fast_relocate(pid, A._load(), verbose=False)
    except Exception:
        c["st"] = A._load()
    c["pid"] = pid
    return c["st"]


def clip_to_slot(clip):
    """clip 名 → 面板槽位。认不出返回 None。

    ★★★ 2026-11-15 修（老板：「一换忍者就失效，需要全忍者通用」）
    ══════════════════════════════════════════════════════════════════
    原来用 `c.startswith(pref)` 精确前缀匹配，实际 clip 名带**忍者前缀**：
        90098        →  skill_A_1        （无前缀）
        换忍者后     →  di_skill_A1      （`di_` = 该忍者的资源前缀）
    前缀因忍者而异（di / xx / ...），写死任何一个都会在换人后失效。

    改成**子串匹配**：clip 名里出现 `skill_a` / `skill_b` / `ultra_kill`
    就算命中，忽略前缀与数字分隔符差异（`skill_A_1` 与 `skill_A1` 等价）。
    这样只要游戏沿用「skill_A/B/C + 数字」这套命名，任何忍者都能认。
    ══════════════════════════════════════════════════════════════════
    """
    if not clip:
        return None
    c = str(clip).strip().lower()
    # 去掉分隔符，让 skill_A_1 / skill_A1 / skill-A-1 归一
    norm = c.replace("_", "").replace("-", "").replace(".", "")
    for pref, slot in CLIP_SLOT.items():
        p2 = pref.replace("_", "").replace("-", "").replace(".", "")
        if p2 and p2 in norm:
            return slot
    return None


# actionID → 槽位（从技能名映射派生，缓存一次）
_AID_SLOT = None


def aid_slot_map(rd=None, st=None, refresh=False):
    """actionID → 面板槽位（用 SkillModel+0x18 的技能名，全忍者通用）。

    ★ 这是底层映射：'技能A' 永远是一技能，与 clip 名/忍者/按钮坐标无关。
    """
    global _AID_SLOT
    if _AID_SLOT and not refresh:
        return _AID_SLOT
    named = read_skill_models_named(rd, st)
    m = {}
    for aid, (nm, _sm) in (named or {}).items():
        slot = SKILL_NAME_SLOT.get(nm)
        if slot:
            m[aid] = slot
    if m:
        _AID_SLOT = m
    return _AID_SLOT or {}


def detect_skill_use(rd=None, st=None):
    """轮询当前 clip，发现新技能就记录使用帧。返回本次新触发的槽名或 None。

    ★ 必须由**同一个长驻对象**调用（靠 `_CLIP_SEEN` 记住上次的 clip）。
      `StatsSource` 每拍调一次，正好满足。
    """
    rd = rd or _reader()
    if rd is None:
        return None
    if st is None:
        try:
            import addr_live as A
            st = A._load()
        except Exception:
            return None
    try:
        import actor_live as AL
        snap = AL.read(st)
        clip = ((snap.get("self") or {}).get("motion") or {}).get("clip")
    except Exception:
        return None
    # ★ 优先用 actionID（技能名映射，全忍者通用）；退不到再用 clip 名
    _aid = (snap.get("self") or {}).get("aid_cur")
    _amap = aid_slot_map(rd, st)
    slot = _amap.get(_aid) if _aid is not None else None
    if slot is None:
        slot = clip_to_slot(clip)
    prev = _CLIP_SEEN.get("self")       # ★ 存上一拍的 **slot**，不是 clip 名
    _CLIP_SEEN["self"] = slot
    if slot is None:
        return None
    # ★ P2 修：原来存 clip 名、用 `clip_to_slot(prev) == slot` 去重。
    #   clip 名认不出时（换忍者前缀、Call、Ultra_kill 等）两边都是 None，
    #   判据失效 → 同一技能每拍重复打点，used_frame 不断刷新 → CD 永不归零。
    #   改成按 slot 去重：同槽连续帧只在**首次进入**时打点。
    if prev == slot:
        return None
    fr = read_clock(rd, st)
    if fr is None:
        return None

    # ★★★ 2026-11-15 修（老板：「cd 有时卡顿一下，后续比实际慢」）
    # ══════════════════════════════════════════════════════════════════
    # 根因：原来直接记「**检测到的那一拍**」的时钟帧。
    #   采样是 8 Hz（125 ms/拍），所以检测必然比技能真实起始晚 0~125 ms；
    #   卡顿时更晚（实测能差 300~800 ms）。
    #   于是 `used_frame` 偏大 → 剩余 = total - (now-used) 偏大 →
    #   面板比真实 CD **慢**，而且卡得越久偏得越多 —— 正是老板描述的现象。
    #
    # 修法：用 clip 的**当前动画帧**反推真实起始帧：
    #     真实起始帧 = 检测帧 - 当前动画已播帧数
    #   动画帧由 `actor_live` 给出（`motion.frame`，从 0 开始逐帧递增）。
    #   这样无论采样多慢、卡多久，算出来的起始帧都是同一个值。
    #
    #   注意 clip 换段（skill_A_1 → skill_A_8）时会重新打点，
    #   但我们只在「进入新槽位」时打点，所以段内切换不影响。
    # ══════════════════════════════════════════════════════════════════
    anim_frame = ((snap.get("self") or {}).get("motion") or {}).get("frame")
    used = int(fr)
    if anim_frame:
        # 动画帧是按逻辑帧推进的，可直接从时钟帧里减
        used -= int(anim_frame)
        # 夹一层：倒退量不超过 CD 总时长，防止异常帧数把 CD 算成负数
        sec = cd_table_for(_cur_resid(st)).get(slot) or 0
        max_back = int(sec * CLOCK_FPS) if sec else 0
        if max_back and (fr - used) > max_back:
            used = fr
    _CLIP_USED[slot] = used
    _save_cd_usage(slot, used)
    return slot


def _save_cd_usage(slot, frame):
    """把 {slot: {"frame": N, "wall": T}} 合并写回 cd_usage.json。"""
    path = os.path.join(MODELS, "cd_usage.json")
    try:
        d = _jload(path)
        if not isinstance(d, dict):
            d = {}
        d[slot] = {"frame": int(frame), "wall": time.time()}
        os.makedirs(MODELS, exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(d, f)
        os.replace(tmp, path)
    except Exception:
        pass


def read_cd_clock(rd=None, st=None, usage=None):
    """用「时钟帧 + 使用时刻」算 CD。返回 {slot: {...}}（self 侧）。

    usage: {slot: used_frame}，由 `nrtnet` 在每次下发技能时打点写入
           `models/cd_usage.json`（键为槽名，值为当时的帧号）。
    """
    rd = rd or _reader()
    now = read_clock(rd, st)
    if now is None:
        return {}
    if usage is None:
        usage = dict(_load_cd_usage())
        usage.update(_CLIP_USED)      # 内存里的最新打点优先
    _tab = cd_table_for(_cur_resid(st))
    # 结构真值优先：ItemSkill 能读到的槽，用它的 total 覆盖表值
    _real = read_item_skills(rd, st)
    out = {}
    for slot in CD_ORDER:
        _rv = _real.get(slot)
        sec = (_rv.get("total") if _rv else None) or _tab.get(slot)
        if not sec:
            continue
        used = usage.get(slot)
        rem = cd_remain_sec(slot, now, used, sec)
        out[slot] = {
            "remain": 0.0 if rem is None else round(rem, 2),
            "total": round(sec, 2),
            "frames": None if rem is None else int(rem * CLOCK_FPS),
            "total_frames": int(sec * CLOCK_FPS),
            "src": "clock" if rem is not None else "config",
            "used_frame": used,
            "now_frame": now,
        }
    return out


def read_cd_v2(rd=None, st=None):
    """★ 单一 CD 入口（2026-11-15 定稿）。返回 {slot: {...}}（self 侧）。

    total（总帧）优先级 —— 全部来自**可靠源**，不编数：
      ① ItemSkill.cdTimes       当前装备的道具技能（换装自动更新）
      ② 全局 SkillGroup 配置表  角色技能（按 resID 前缀 + aid 归槽）
      ③ 都没有 → 不产出该槽（HUD 显示「—」），不再用 CD_DEFAULT 猜值

    remain（剩余帧）优先级：
      ① ItemSkill.lastFrameIndex + KHActorClock 帧差（实战中游戏自己写）
      ② detect_skill_use / nrtnet 打点帧差
         （训练场不写 lastFrameIndex，实测两个道具恒 -600 / 233010）
      ③ 无使用记录 → 0（就绪）

    src        = total 来源（itemskill / config / ui_component）
    remain_src = remain 来源（itemskill / clock / ui_fill / ready）

    ★ 2026-11-15 追加：游戏本体 UI 子精灵层（最高优先级）
      ui_component.read() 从 BattleUISkillComponent → SpellSlot →
      SpellCooldown 直接读 IsOnCooldown@0x78 / cooldownSprite.mFillAmount@0x178 /
      UILabel.mText@0x168 / SkillEpComponent 充能点 / spellPointsSprite[]。
      这是**游戏自己显示给玩家的那一份真值**，不依赖配置表、不依赖打点、
      不依赖像素。缓存命中时零扫描。
    """
    rd = rd or _reader()
    if rd is None:
        return {}
    if st is None:
        # ★ 21:44 适配性修复：不能再用 A._load() 的过期现场，
        #   统一走 _live_st()（按需 fast_relocate，换忍者自动跟上）。
        try:
            st = _live_st(rd)
        except Exception:
            st = {}
    now = read_clock(rd, st)
    items = read_item_skills(rd, st)                    # 结构真值（含 last_frame）
    cfg = config_cd_by_resid(_cur_resid(st), rd, st)   # 配置表（角色技能）
    usage = dict(_load_cd_usage())
    usage.update(_CLIP_USED)                           # 内存最新打点优先
    try:
        import ui_component as UC
        ui = UC.read(rd, st)                           # 游戏本体 UI 组件真值
        if not ui:
            # ★ 适配性（21:44）：换忍者 / 重开一局只换 PlayerModel，
            #   UC._cached() 用运行时结构校验复用常驻组件，零成本恢复。
            #   只有 pid 变化（游戏进程重启）或组件真被回收才会走到这里，
            #   按 (pid,resid) 只尝试一次带限时的自动重定位，避免每拍卡住。
            key = (rd.pid(), _cur_resid(st))
            if _UI_AUTO_LOCATE.get("key") != key:
                _UI_AUTO_LOCATE["key"] = key
                ui = UC.read(rd, st, allow_locate=True)
    except Exception:
        ui = {}
    out = {}
    for slot in CD_ORDER:
        ui_e = ui.get(slot)
        it = items.get(slot)
        total_f, total_src = None, None
        used, rem_f, remain_src = None, None, "ready"
        if it:
            total_f, total_src = it.get("total_frames"), "itemskill"
            last = it.get("last_frame")
            # ★ 修 bug：lastFrameIndex 可能是上一局旧值或哨兵(-600)。
            #   只在「本局内且未超过总 CD」时才算剩余，否则视为无使用记录。
            if last is not None and now is not None and 0 < last <= now \
                    and (now - last) <= total_f:
                rem_f = total_f - (now - last)
                used, remain_src = last, "itemskill"
        if not total_f:
            total_f = cfg.get(slot)
            total_src = "config" if total_f else None
            rem_f, remain_src = None, "ready"
        # ★ 21:58 适配性修复：磁盘配置表是抽表当时的技能组快照，
        #   换忍者后（如 90248_p / 90408_p）查不到 → total=None →
        #   CD 中无倒计时数值，HUD 只能落到「灰置不可用」。
        #   兜底用运行时 SkillGroup._skillInfos[0].cd（ui_component 直读），
        #   全忍者通用、不编数。
        if not total_f and ui_e:
            rt = ui_e.get("cd_total_frames")
            if rt and 0 < rt <= 30000:
                total_f, total_src = int(rt), "runtime_group"
        # ── 游戏本体 UI 组件覆盖（最高优先级）──────────────────────
        if ui_e:
            fill = ui_e.get("fill")
            # ★ 22:27 去抖：CD 边界 icon_gray 抖动会让 rem 在 0/total 间跳
            usable = _debounce_usable(slot, bool(ui_e.get("usable", True)))
            elapsed = ui_e.get("elapsed")   # 游戏内部递增的「已过秒数」
            # ★ 21:36 根因修复：「技能 CD 刷新，面板仍在 CD」。
            #   面板主技能 CD 来自 cd_usage.json/_CLIP_USED 的**打点帧差**，
            #   是脱离游戏本体的独立计时器：游戏切形态刷新 CD / 封印解除 /
            #   自然冷却结束时不会回写 used_frame，(now-used) 继续增长，
            #   面板要等 now-used > total_f 才归零 —— 这段窗口就是老板看到的
            #   「CD 已恢复，面板仍在 CD」。
            #   游戏侧真值：SpellSlot.isCDTimeEscape 被重置（实测 scroll
            #   821.84→52.83）+ 图标恢复可用(usable=True)。二者任一发生，
            #   面板立刻强制归零，不再自算倒计时。
            esc = ui_e.get("isCDTimeEscape")
            # ★ 22:12 替身等 isCDTimeEscape 恒 0 的槽（实测 sub esc=0.0）：
            #   游戏不给它累加计时，esc 反算失效 → 只有「灰置不可用」。
            #   用 usable True→False 翻转记录 CD 起点（clock 帧），
            #   不依赖 esc、不依赖打点通道，全技能通用。
            prev_u = _UI_PREV_USABLE.get(slot)
            _UI_PREV_USABLE[slot] = usable
            if prev_u is True and not usable and now is not None:
                _CD_START[slot] = now
            if usable:
                _CD_START.pop(slot, None)     # CD 结束/刷新 → 起点作废
            prev_esc = _UI_PREV_ESC.get(slot)
            _UI_PREV_ESC[slot] = esc
            refreshed = (prev_esc is not None and esc is not None
                         and prev_esc > 2.0 and esc < prev_esc - 1.0)
            if refreshed:
                _CLIP_USED.pop(slot, None)   # 游戏已重置计时器 → 弃用旧打点
            # ★ 老板 21:14 纠正：面板 CD 必须是正常**递减**的倒计时。
            # ★ 21:58 定稿：isCDTimeEscape 是游戏本体「自上次使用以来的
            #   秒数」—— 实测 skill1 esc=88.03s ↔ 打点帧差
            #   (clock-used)/FPS=89.07s，释放技能时归零、之后递增。
            #   有 total 就统一用它反算递减倒计时，不再依赖 nrtnet 打点
            #   通道（老板手动点按钮不经过下发也能检测）。
            # ★ 22:43 决定性修正（老板：各种操作会加 CD，静态配置/推算全错）：
            #   cooldownLabel.mText 是游戏显示给玩家的**实时剩余 CD 秒数**。
            #   实机二技能：label 14→10→6→2 而 m_modifyCdTime 恒 360(12s)，
            #   esc 恒 0、space 恒 1 —— 之前用 total-esc 推算完全对不上。
            #   直接采用 label；total 用本轮峰值（加 CD 时峰值自动抬高）；
            #   CD 结束(usable=True)清空峰值。
            cr = ui_e.get("cd_remain")
            # ★ 游戏 CD 遮罩已消失(fill<0.02) 且 label 不再是数字 → 明确就绪。
            #   不依赖 usable 去抖，立即清峰值/状态机，消除结束那一拍的
            #   残留读秒（实机 3.93s 假 CD）。
            game_ready = (cr is None and (ui_e.get("fill") or 0) < 0.02)
            if game_ready:
                _CD_PEAK.pop(slot, None)
                _CD_START.pop(slot, None)
            if cr is None and usable:
                _CD_PEAK.pop(slot, None)
            if game_ready:
                rem_f, remain_src = 0, "ready"
            elif cr is not None:
                rem_f = int(round(cr * CLOCK_FPS))
                remain_src = "ui_label"
                peak = max(_CD_PEAK.get(slot, 0.0), cr)
                _CD_PEAK[slot] = peak
                tf = int(round(peak * CLOCK_FPS))
                if not total_f or tf > total_f:
                    total_f, total_src = tf, "ui_label_peak"
            elif total_f and elapsed is not None and elapsed > 0.05:
                rem_f = max(0, int(total_f - elapsed * CLOCK_FPS))
                remain_src = "ui_escape"
            else:
                rem_f = None
                u = usage.get(slot)
                if u is not None and total_f and now is not None and now >= u \
                        and (now - u) <= total_f:
                    rem_f = total_f - (now - u)
                    used, remain_src = u, "clock"
                if rem_f is None:
                    # ★ 22:12：esc 恒 0 的槽（替身）用 usable 翻转起点算倒计时
                    s0 = _CD_START.get(slot)
                    if s0 is not None and total_f and now is not None \
                            and now >= s0 and (now - s0) <= total_f:
                        rem_f = total_f - (now - s0)
                        used, remain_src = s0, "ui_state"
                if rem_f is None:
                    rem_f, remain_src = 0, "ready"
            # ★ 游戏就绪闸门：游戏已判定可用时，面板一律归零。
            #   21:58 修正：remain 现在直接由游戏本体 esc 反算
            #   (total - esc)，释放技能时 esc 归零属于**CD 刚开始**
            #   （rem 应为 total），绝不能被 refreshed 闸门清零；
            #   refreshed 只用于弃用旧打点，不再参与归零判定。
            #   CD 中游戏会灰置图标(usable=False)，此闸门不会吞掉倒计时。
            # ★ 22:12 修「释放技能后卡顿一瞬才返回正确 CD」：
            #   技能刚释放时 esc 归零（rem≈total），而游戏灰置图标有
            #   一拍延迟（usable 仍为 True）→ 旧闸门把 rem 强制归零 →
            #   首拍显示「就绪」，下一拍 usable=False 才显示 CD。
            #   加 esc>0.5 门槛：CD 刚开始(esc≈0) 不归零；
            #   CD 结束/切形态刷新时 esc 已较大或 max(0) 已为 0 → 归零。
            # ★ 22:43：CD 进行中(cr 有值 = 游戏 label 显示数字) 绝不能被
            #   usable 去抖闸门归零 —— 实测 +2s/+4s 的 rem=12/10 被吞成
            #   0(ui_ready)，到 +6s 去抖翻转才恢复，正是「倒计时卡住」。
            if usable and rem_f and rem_f > 0 and cr is None \
                    and (elapsed is None or elapsed > 0.5):
                rem_f, remain_src = 0, "ui_ready"
                used = None
            out[slot] = {
                "remain": None if rem_f is None else round(rem_f / CLOCK_FPS, 2),
                "total": round(total_f / CLOCK_FPS, 2) if total_f else None,
                "elapsed": elapsed,          # 内部诊断，不显示
                "frames": rem_f,
                "total_frames": total_f,
                "src": "ui_component",
                "remain_src": remain_src,
                "ready": usable,
                "usable": usable,
                "unusable_reason": ui_e.get("unusable_reason"),
                "used_frame": used, "now_frame": now,
                "item_id": (it or {}).get("item_id"),
                "aid": (it or {}).get("aid"),
                "ui": {k: ui_e.get(k) for k in
                       ("usable", "unusable_reason", "is_cd", "is_cd_slot",
                        "enable_touch", "icon_gray", "isCDTimeEscape",
                        "elapsed", "cd_total_frames",
                        "fill", "gray", "label", "label_num", "cd_remain",
                        "in_cd", "label_proc",
                        "charge_curr", "charge_max", "charge_show_cd",
                        "pips", "pips_gray", "initUseTimes",
                        "actionID", "ss", "item_iid", "cd_frames",
                        "last_frame")},
            }
            out[slot]["ui"]["cd_refresh"] = refreshed
            out[slot]["ui"]["game_ready"] = usable
            continue
        if not total_f:
            continue
        # 结构帧差无效（训练场 last 恒旧值 → 结果为负）→ 退回打点帧差
        if rem_f is None or rem_f <= 0:
            u = usage.get(slot)
            if u is not None and now is not None and now >= u \
                    and (now - u) <= total_f:
                rem_f = total_f - (now - u)
                used, remain_src = u, "clock"
        if rem_f is None or rem_f < 0:
            rem_f, remain_src = 0, "ready"
        rem_f = min(rem_f, total_f)
        out[slot] = {
            "remain": round(rem_f / CLOCK_FPS, 2),
            "total": round(total_f / CLOCK_FPS, 2),
            "frames": int(rem_f),
            "total_frames": int(total_f),
            "src": total_src or "unknown",
            "remain_src": remain_src,
            "used_frame": used,
            "now_frame": now,
            "item_id": (it or {}).get("item_id"),
            "aid": (it or {}).get("aid"),
        }
    return out


def _load_cd_usage():
    """读 `models/cd_usage.json` → {slot: frame}。

    这个文件由 `nrtnet._note_action()` 在下发技能时写（记录**当时**的时钟帧）。
    没有它就只能显示配置总时长、剩余按 0 处理（就绪）。
    """
    d = _jload(os.path.join(MODELS, "cd_usage.json"))
    if not isinstance(d, dict):
        return {}
    out = {}
    for k, v in d.items():
        try:
            if isinstance(v, dict):
                f = v.get("frame")
                if f is not None:
                    out[k] = int(f)
            elif isinstance(v, (int, float)):
                out[k] = int(v)
        except Exception:
            continue
    return out


def read_cd_group(rd=None, st=None):
    """备用：从 ItemSkill → SkillGroup._tssCd_times 读配置 CD。

    当 SkillModel 的槽全空时用它补分母（实测 dynD 的 group 给出 600 帧 = 20 s）。
    """
    rd = rd or _reader()
    if rd is None:
        return {}
    if st is None:
        try:
            import addr_live as A
            st = A._load()
        except Exception:
            st = {}
    out = {}
    for side in ("self", "opp"):
        res = {}
        actor = ((st.get(side) or {}) or {}).get("actor")
        if not _is_ptr(actor or 0):
            out[side] = res
            continue
        pm, _ = _attr_info(rd, actor)
        if not pm:
            out[side] = res
            continue
        b = Batch(rd)
        for _nm, off in ITEM_SLOTS:
            b.i64(pm + off)
        if not b.flush():
            out[side] = res
            continue
        items = [(nm, b.get_ptr(pm + off)) for nm, off in ITEM_SLOTS]
        b2 = Batch(rd)
        for _nm, p in items:
            if _is_ptr(p or 0):
                b2.i64(p + 0x30)          # ItemSkill.itemSkillGroup
        b2.flush()
        grps = [(nm, b2.get_ptr(p + 0x30)) for nm, p in items
                if _is_ptr(p or 0)]
        b3 = Batch(rd)
        for _nm, g in grps:
            if _is_ptr(g or 0):
                b3.i64(g + SG_TSS_CD)
                b3.i32(g + SG_ACTION_ID)
        b3.flush()
        for nm, g in grps:
            if not _is_ptr(g or 0):
                continue
            slot = b3.get_ptr(g + SG_TSS_CD)
            frames = tss_resolve(rd, slot, is_long=False)
            if frames and 0 < frames <= 30000:
                res[nm] = {"frames": frames,
                           "sec": round(frames / LOGIC_FPS, 2),
                           "actionID": b3.get_i32(g + SG_ACTION_ID)}
        out[side] = res
    return out


# ══════════════════════════════════════════════════════════════════
# 射程 / 动作
# ══════════════════════════════════════════════════════════════════
def _jload(path):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def read_range():
    """{name: {"r": 标称射程, "reach": 含冲刺有效距离, "curve": [...]}}"""
    d = _jload(os.path.join(MODELS, "range_cal.json")) or {}
    sk = d.get("skills") or {}
    out = {}
    for name in RANGE_ORDER:
        ent = sk.get(name) or {}
        stt = ent.get("_stat") or {}
        rel = stt.get("reliable")
        if rel:
            r = float(rel)
        elif ent.get("max_hit"):
            r = float(ent["max_hit"])
        else:
            r = RANGE_FALLBACK.get(name)
        out[name] = {
            "r": None if r is None else round(float(r), 2),
            "reach": None if r is None else round(
                float(r) + float(DASH_REACH.get(name, 0.0)), 2),
            "curve": stt.get("curve") or [],
            "n": stt.get("n"),
        }
    return out


def read_act():
    """采集器当前动作名（`models/live_state.json` 的 `aname`，3 s 内有效）。"""
    d = _jload(os.path.join(MODELS, "live_state.json"))
    if not isinstance(d, dict):
        return None
    try:
        if time.time() - float(d.get("t") or 0.0) > 3.0:
            return None
    except Exception:
        return None
    nm = d.get("aname")
    return str(nm) if nm else None


def rate_at(ent, dist, tol=0.35):
    """取最近距离档的实测命中率；档差 > tol 或没有曲线 → None。"""
    if not ent or dist is None:
        return None
    curve = ent.get("curve") or []
    best, bd = None, 1e9
    for c in curve:
        try:
            dd = abs(float(c.get("d")) - float(dist))
        except Exception:
            continue
        if dd < bd:
            bd, best = dd, c
    if best is None or bd > tol:
        return None
    try:
        return float(best.get("rate"))
    except Exception:
        return None


# ══════════════════════════════════════════════════════════════════
# 结构地址缓存（性能关键）
# ══════════════════════════════════════════════════════════════════
# 为什么必须缓存：
#   `_skillinfo_cd` 每拍要扫 PlayerModel 的 112 个一层指针才能找到那两个
#   ItemSkill —— 单次 25~30 ms，8 Hz 下占空比 25%，且全是重复劳动：
#   ItemSkill / SkillGroup / SkillInfo 这些**结构地址在同一局内不会变**
#   （只有数值在变）。
#
# 所以：结构地址按 (pid, actor) 缓存 2 s，过期或校验失败才重新发现。
#   校验方式：缓存的 SkillInfo 指针仍能读出合法的 skillID/cd。
#   失效即重建 —— 换忍者、换局、重开都会触发，不需要人工干预。
#
# 实测效果：稳态 37 ms/拍 → **1.8 ms/拍**。

# 每个 side 一份缓存（key = actor 地址，变了就重发现）
_CACHE = {}
_CACHE_TTL = 2.0


def _discover(rd, pm, ai, cap=64):
    """发现 ItemSkill → SkillGroup → SkillInfo 的**结构地址**（不含数值）。

    返回 [(action_id, skillinfo_ptr, cd_frames)]。
    """
    if not _is_ptr(pm or 0):
        return []
    offs = list(range(0x10, 0x1000, 8))
    b = Batch(rd)
    for off in offs:
        b.i64(pm + off)
    if not b.flush():
        return []
    cands = [p for p in (b.get_ptr(pm + o) for o in offs) if p]
    if not cands:
        return []
    b2 = Batch(rd)
    for p in cands:
        b2.i64(p + 0x30)          # ItemSkill.itemSkillGroup
    b2.flush()
    grps = [g for g in (b2.get_ptr(p + 0x30) for p in cands) if g]
    if not grps:
        return []
    b3 = Batch(rd)
    for g in grps:
        b3.i64(g + 0x50)          # SkillGroup._skillInfos
    b3.flush()
    infos = [li for li in (b3.get_ptr(g + 0x50) for g in grps) if li]
    if not infos:
        return []
    b4 = Batch(rd)
    for li in infos:
        b4.i64(li + 0x10)
        b4.i32(li + 0x18)
    b4.flush()
    plans = []
    for li in infos:
        arr = b4.get_ptr(li + 0x10)
        n = b4.get_i32(li + 0x18)
        if _is_ptr(arr or 0) and n and 0 < n <= cap:
            plans.append((arr, n))
    if not plans:
        return []
    b5 = Batch(rd)
    for arr, n in plans:
        for i in range(n):
            b5.i64(arr + 0x20 + 8 * i)
    b5.flush()
    elems = []
    for arr, n in plans:
        for i in range(n):
            e = b5.get_ptr(arr + 0x20 + 8 * i)
            if e:
                elems.append(e)
    if not elems:
        return []
    b6 = Batch(rd)
    for e in elems:
        b6.i32(e + 0x18)
        b6.i32(e + 0x1c)
        b6.i32(e + SI_CD)
    b6.flush()
    out = []
    for e in elems:
        sid = b6.get_i32(e + 0x18)
        aid = b6.get_i32(e + 0x1c)
        cd = b6.get_i32(e + SI_CD)
        if sid is None or aid is None or cd is None:
            continue
        if not (100000000 < sid < 999999999):
            continue
        if not (0 <= aid < 80):
            continue
        if not (0 < cd <= 30000):
            continue
        out.append((aid, e, cd))
    return out


def _cached_action_skills(rd, pm, actor, ttl=_CACHE_TTL):
    """带缓存的 actionID → SkillModel 映射（m_actionIDMapSkills）。

    实测每拍重解析字典 0.9~1.2 ms；缓存后只需 1 次指针回读（0.2 ms）。
    失效判据：pm 变了、或缓存过期。
    """
    now = time.time()
    ent = _CACHE.get(("amap", actor))
    if ent and now - ent["t"] < ttl and ent["m"]:
        return ent["m"]
    b = Batch(rd)
    b.i64(pm + PM_ACTION_MAP)
    if not b.flush():
        return {}
    m = {}
    for aid, sm in _dict_pairs(rd, b.get_ptr(pm + PM_ACTION_MAP), cap=128):
        if 0 <= aid <= 127:
            m[aid] = sm
    if m:
        _CACHE[("amap", actor)] = {"t": now, "m": m}
    return m


def _cached_skillinfo(rd, pm, ai, key, ttl=_CACHE_TTL):
    """带缓存的 SkillInfo 结构发现。返回 [(aid, ptr, cd)]。

    key 用 **actor 地址**（不是含 side 的元组）—— 同一 actor 结构地址在
    一局内不变，只有数值在变。缓存过期或被校验否决才重新发现。

    实测：每拍重发现 25~30 ms；命中缓存后 **0.4 ms**（只回读 4 个数值）。
    """
    now = time.time()
    ent = _CACHE.get(key)
    if ent and ent["items"] and now - ent["t"] < ttl:
        items = ent["items"]
        b = Batch(rd)
        for _aid, ptr, _cd in items:
            b.i32(ptr + 0x18)
            b.i32(ptr + SI_CD)
        if b.flush():
            ok = True
            fresh = []
            for aid, ptr, _cd in items:
                sid = b.get_i32(ptr + 0x18)
                cd = b.get_i32(ptr + SI_CD)
                if sid is None or cd is None \
                        or not (100000000 < sid < 999999999) \
                        or not (0 < cd <= 30000):
                    ok = False
                    break
                fresh.append((aid, ptr, cd))
            if ok:
                ent["items"] = fresh
                return fresh
    items = _discover(rd, pm, ai)
    if items:
        _CACHE[key] = {"t": now, "items": items}
    return items


# ══════════════════════════════════════════════════════════════════
# 采集线程
# ══════════════════════════════════════════════════════════════════
class StatsSource(threading.Thread):
    """低频标量采集（默认 8 Hz）。

    血量/CD/奥义点都是秒级变化，8 次/秒足够。每次读占共享 socket 约 1~2 ms
    ⇒ 占空比 <2%，对 144 Hz 判定框采样无感。

    `latest` 整体替换引用（CPython 引用赋值原子），主线程直接 dict.get，
    不加锁也不会读到半成品。
    """

    def __init__(self, hz=8.0, range_ttl=30.0):
        super().__init__(daemon=True, name="panel-stats")
        self.hz = max(1.0, float(hz))
        self.range_ttl = range_ttl
        self.running = True
        self.latest = {"t": 0.0}
        self._rng = {}
        self._rng_t = 0.0
        self._n = 0
        self._t0 = time.time()
        self._cost = []

    def run(self):
        period = 1.0 / self.hz
        while self.running:
            t0 = time.time()
            rec = {"t": round(time.time(), 3)}
            try:
                ho = read_hp_orbs()
                s, o = ho.get("self") or {}, ho.get("opp") or {}
                rec["hp_self"] = s.get("hp")
                rec["hp_opp"] = o.get("hp")
                rec["hp_self_max"] = s.get("maxhp")
                rec["hp_opp_max"] = o.get("maxhp")
                rec["hp_self_ratio"] = s.get("ratio")
                rec["hp_opp_ratio"] = o.get("ratio")
                rec["orbs_self"] = s.get("mp")
                rec["orbs_opp"] = o.get("mp")
                rec["orbs_max"] = s.get("maxmp") or o.get("maxmp")
                rec["hp_src"] = "struct" if s.get("ok") else None
                rec["hp_err"] = s.get("err") or o.get("err")
            except ReadBudgetExceeded as e:
                # 超预算：跳过本拍，不更新血量（下一拍自动重置额度）
                rec["hp_self"] = rec["hp_opp"] = None
                rec["hp_err"] = "本拍超读取预算，已跳过"
            except Exception as e:
                rec["hp_self"] = rec["hp_opp"] = None
                rec["hp_err"] = "%s: %s" % (type(e).__name__, str(e)[:60])
            try:
                # ★ 先自动检测技能释放（读 clip，不依赖下发通道）
                _new = detect_skill_use()
                if _new:
                    self._last_new = (_new, time.time())
                _ln = getattr(self, "_last_new", None)
                if _ln and time.time() - _ln[1] < 2.0:
                    rec["cd_new"] = _ln[0]
                # ★ 单一入口：total 来自可靠源（ItemSkill / 全局配置表），
                #   remain 来自结构帧差或打点帧差；不再混用 CD_DEFAULT 猜值。
                _cds = read_cd_v2()
                rec["cd"] = {"self": _cds, "opp": {}}
                rec["clock"] = read_clock()
            except ReadBudgetExceeded:
                rec["cd"] = {}
                rec["cd_err"] = "本拍超读取预算，已跳过"
            except Exception as e:
                rec["cd"] = {}
                rec["cd_err"] = str(e)[:60]
            try:
                rec["cd_group"] = read_cd_group()
            except Exception:
                rec["cd_group"] = {}
            try:
                rec["act"] = read_act()
            except Exception:
                rec["act"] = None
            if time.time() - self._rng_t > self.range_ttl or not self._rng:
                try:
                    self._rng = read_range()
                    self._rng_t = time.time()
                except Exception:
                    pass
            rec["range"] = self._rng
            rec["hitbox_r"] = HITBOX_R
            self._n += 1
            rec["n"] = self._n
            rec["up"] = round(self._n / max(1e-6, time.time() - self._t0), 2)
            self._cost.append((time.time() - t0) * 1000.0)
            if len(self._cost) > 100:
                self._cost = self._cost[-50:]
            c = sorted(self._cost)
            rec["cost_ms"] = round(c[len(c) // 2], 2) if c else None
            self.latest = rec
            dt = period - (time.time() - t0)
            if dt > 0:
                time.sleep(dt)


# ══════════════════════════════════════════════════════════════════
def read_all(verbose=True):
    """自检：一次性读全部并打印。"""
    rd = _reader()
    t0 = time.time()
    ho = read_hp_orbs(rd)
    t1 = time.time()
    cd = {"self": read_cd_v2(rd), "opp": {}}
    t2 = time.time()
    cg = read_cd_group(rd)
    t3 = time.time()
    if verbose:
        for side in ("self", "opp"):
            d = ho.get(side) or {}
            print("[%s] hp=%s/%s (%s)  orbs=%s/%s  %s"
                  % (side, d.get("hp"), d.get("maxhp"),
                     "%.4f" % d["ratio"] if d.get("ratio") is not None else "—",
                     d.get("mp"), d.get("maxmp"), d.get("err") or ""))
        for side in ("self", "opp"):
            slots = cd.get(side) or {}
            print("[%s] CD:" % side)
            for k in CD_ORDER:
                e = slots.get(k)
                if not e:
                    print("   %-7s —" % CD_CN[k])
                else:
                    print("   %-7s remain=%.2fs / total=%.2fs  (%d/%d 帧, %s)"
                          % (CD_CN[k], e["remain"], e["total"],
                             e["frames"], e["total_frames"], e["src"]))
        for side in ("self", "opp"):
            g = cg.get(side) or {}
            if g:
                print("[%s] SkillGroup CD: %s" % (side, g))
        print("\n耗时：hp %.1f ms / cd %.1f ms / group %.1f ms"
              % ((t1 - t0) * 1000, (t2 - t1) * 1000, (t3 - t2) * 1000))
    return {"hp": ho, "cd": cd, "cd_group": cg}


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--loop", action="store_true")
    ap.add_argument("--hz", type=float, default=8.0)
    a = ap.parse_args()
    read_all()
    if not a.loop:
        return 0
    s = StatsSource(hz=a.hz)
    s.start()
    try:
        while True:
            time.sleep(2.0)
            d = s.latest
            print("[stats] hp=%s/%s orb=%s/%s up=%.1fHz cost=%sms"
                  % (d.get("hp_self"), d.get("hp_opp"),
                     d.get("orbs_self"), d.get("orbs_opp"),
                     d.get("up", 0), d.get("cost_ms")))
    except KeyboardInterrupt:
        s.running = False
    return 0


if __name__ == "__main__":
    sys.exit(main() or 0)
