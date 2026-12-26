"""cd_live.py —— 双方技能/通灵/秘卷/替身 CD 直读（真值，不是自算）。

2026-12-12 打通。数据源三层，全部实测：
  ① ItemSkill  +0x1c cdTimes（总帧数）/ +0x24 lastFrameIndex（上次使用帧）
  ② SkillModel +0x198 m_defaultCdTime / +0x1c0 last / +0x1c8 cdTimes（TSS 加密槽）
  ③ SkillGroup +0x38 _tssCd_times
本模块用 ② —— 它按 actionID 归槽，能同时覆盖 技能1/2/3、奥义、秘卷、通灵、替身。

指针链（零扫描，全部走 scene → pmgr → playerList）：
  actor +0x038 -> KHBattleScene
  scene +0x0c8 -> KHPlayerManager
  pmgr  +0x070 -> List<KHPlayerActor>（长度 2）
  actor +0x390 -> PlayerModel
  pm    +0x338 -> Dictionary<actionID, SkillModel>
  SkillModel +off -> KHTssSdtIntSlot -> +0x10 -> {arr@+0x10, key@+0x18, idx@+0x1c}
  值 = u32(arr + 0x20 + idx*4) ^ key

只要拿到任意一个 actor 就能进这条链，**不需要扫内存**。
"""

import json
import os
import re
import struct
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
CACHE = os.path.join(ROOT, 'models', 'cd_locate.json')

FPS = 30.0

# actor 结构
A_TF = 0x50
A_SCENE = 0x38
A_CLOCK = 0x240
A_MODEL = 0x390
A_AI_ACTIVE = 0x370
# scene 结构
SCENE_PM = 0xc8
# playerManager 结构
PM_LIST = 0x70
PM_MAIN = 0x80
# PlayerModel 结构
P_SKILLS = 0x338        # Dictionary<int actionID, SkillModel>
P_ISMAIN = 0x5a0
P_RESTYPE = 0x990
P_ACTOR = 0xac8
# SkillModel 的 TSS 槽
SM_DEFAULT_CD = 0x198
SM_LAST_USE = 0x1c0
SM_CD_TIMES = 0x1c8
# clock
CLK_FRAME = 0x44

# klass 在 il2cpp arena 段里的固定偏移（实测 pid=5040，跨进程稳定）
# 名字不对时会自动回落到 metadata 名串扫描（28 s），但正常情况下 0.1 s 命中
KLASS_OFF = {
    'KHBattleScene': 0x0da0b60,
    'KHPlayerActor': 0x24c5150,
    'PlayerModel': 0x258cb40,
    'KHTransform': 0x27d8ea0,
    'KHPlayerManager': 0x28665e0,
    'ItemSkill': 0x324ed00,
    'SkillModel': 0x32ae6d0,
}

# ★ 2026-12-12 23:4x 实测修正：37/38 与 UI 按钮是**交叉**的。
#   证据（pid 17475，侠隐佐助[侠隐江湖]，练习场，等全部槽归零后逐键单点）：
#     tap 底部「技能一」(2002,1280) → self aid=38，槽 skill2 由 0 变 run/360；
#     tap 底部「技能二」(2035, 993) → self aid=37，槽 skill1 变 run、skill2 同步 219/360；
#     tap 普攻 (2289,1182) → aid=4；替身 (1734,1288) → aid=46 且 orbs 2→1。
#   ⇒ aid 38 才是玩家口中的「技能一」，aid 37 是「技能二」。旧表把两者写反，
#     后果是 obs34 的 v9(名为 skill1) 装的是二技能的冷却、v10 反之。
#   ⚠ 该结论只在侠隐佐助上实测过；佩恩时代 tap 一技能无响应（多段技能），
#     无法交叉验证。换忍者后请用 .tmp/_cal3.py 复测一次再信。
AID_SLOT = {4: 'attack', 37: 'skill2', 38: 'skill1', 39: 'ult', 40: 'scroll',
            41: 'summon', 45: 'skill3', 46: 'sub', 47: 'sub2'}
SLOTS = ('attack', 'skill1', 'skill2', 'skill3', 'ult', 'scroll', 'summon', 'sub', 'sub2')


def _ok(a):
    return 0x1000 < a < 0x7FFFFFFFF000


# ★★ 2026-12-12 21:1x 通道切换：nrtread(process_vm_readv) → mem_dd_reader(toybox dd)。
#   证据：nrtread 每次读后 3~60 s 内进程 signal 9 自杀（DEAD_ENDS Q，三次复现）；
#   纯 dd 连读 320 MB 稳态 44 MB/s，pid 全程不变。dd 版与本模块 API 完全同签名，
#   所以只换这一行，read()/tss/y/read 全部不动。
#   回退开关：NRT_CHANNEL=rpc 环境变量（排障用，会重新招 TP）。
def _rd():
    if os.environ.get('NRT_CHANNEL', 'dd').lower() == 'rpc':
        import nrtread
        return nrtread.open_reader()
    import mem_dd_reader
    return mem_dd_reader.open_reader()


def _pid():
    import mem_dd as MD
    try:
        return int(MD.sh_text_su('pidof com.tencent.KiHan').strip().split()[0])
    except Exception:
        return None


class CD:            
    """一个 pid 的 CD 读取器。构造后 `read()` 每帧只要 0.6 ms。"""

    def __init__(self, rd=None, pid=None):
        self.rd = rd or _rd()
        self.pid = pid or _pid()
        if self.pid:
            self.rd.set_pid(self.pid)
        self.actors = {}         # name -> actor addr
        self.scene = 0           # KHBattleScene 对象地址（比 actor 长寿，做锚点）
        self.chains = {}         # name -> {slot: (addr, key)}
        self.stat = {'resolve': 0, 'reads': 0, 'miss': 0}

    # ---------------------------------------------------------------- 基础读
    def q8(self, a):
        if not _ok(a):
            return 0
        try:
            b = self.rd.block(a, 8)
        except Exception:
            return 0
        return struct.unpack('<Q', b)[0] if b and len(b) == 8 else 0

    def i32(self, a):
        if not _ok(a):
            return None
        try:
            b = self.rd.block(a, 4)
        except Exception:
            return None
        return struct.unpack('<i', b)[0] if b and len(b) == 4 else None

    def klass_name(self, k):
        """klass 指针 -> 类名。注意 klass+0x10 才是 name 指针（+0x00 是 image）。"""
        if not _ok(k):
            return None
        n = self.q8(k + 0x10)
        if not _ok(n):
            return None
        try:
            return self.rd.block(n, 32).split(b'\x00')[0].decode('latin1')
        except Exception:
            return None

    def kname(self, obj):
        k = self.q8(obj)
        if not _ok(k):
            return None
        n = self.q8(k + 0x10)
        if not _ok(n):
            return None
        try:
            return self.rd.block(n, 32).split(b'\x00')[0].decode('latin1')
        except Exception:
            return None

    def pairs(self, d, cap=64):
        """Dictionary -> [(key, value)]。d 必须是字典对象本身，不是字段槽。"""
        if not _ok(d):
            return []
        ent = self.q8(d + 0x18)
        cnt = self.i32(d + 0x20)
        if not _ok(ent) or cnt is None or not (0 < cnt <= cap):
            return []
        try:
            raw = self.rd.block_bin(ent + 0x20, cnt * 0x18)
        except Exception:
            return []
        out = []
        for i in range(cnt):
            o = i * 0x18
            k = struct.unpack('<i', raw[o + 8:o + 12])[0]
            v = struct.unpack('<Q', raw[o + 0x10:o + 0x18])[0]
            out.append((k, v))
        return out

    def tss_inn(self, sm, off):
        """SkillModel 上的 TSS 加密槽 -> (内层结构地址 inn, xor key)。读不到返回 None。

        ★ 只缓存 inn，绝不缓存「值地址」：inn 里 +0x10 是环形数组首址、
        +0x18 是 xor key、+0x1c 是**轮转游标 idx**。每用一次技能 idx 就会换槽，
        缓存的 (arr + 0x20 + idx*4) 立刻指向旧副本 —— 表现是 CD 恒 left=0、
        数值不再递减（2026-12-12 17:5x 踩过，整轮读数退化成常量 34113）。
        """
        sp = self.q8(sm + off)
        if not sp:
            return None
        inn = self.q8(sp + 0x10)
        if not _ok(inn):
            return None
        try:
            b = self.rd.block(inn, 0x20)
        except Exception:
            return None
        arr = struct.unpack('<Q', b[0x10:0x18])[0]
        key = struct.unpack('<I', b[0x18:0x1c])[0]
        idx = struct.unpack('<i', b[0x1c:0x20])[0]
        if not _ok(arr) or not (0 <= idx < 64):
            return None
        return (inn, key)

    def tss(self, sm, off):
        """单次读取用：(值地址, xor key)。★ 每帧复用请走 tss_inn，别缓存值地址。"""
        t = self.tss_inn(sm, off)
        if not t:
            return None
        inn, key = t
        try:
            b = self.rd.block(inn + 0x10, 0x14)
        except Exception:
            return None
        arr = struct.unpack('<Q', b[0:8])[0]
        idx = struct.unpack('<i', b[12:16])[0]
        if not _ok(arr) or not (0 <= idx < 64):
            return None
        return (arr + 0x20 + idx * 4, key)

    # ------------------------------------------------- 批量读（降往返）
    def _i32_batch(self, addrs, chunk=24):
        """批量读 i32，单个地址失败不拖死整批。

        ★ 2026-12-13 03:4x 修的致命缺陷（locate 一直 scan-miss 的真凶）：
          mem_dd_reader.read_i32 遇到任一地址不可读就整批抛异常，旧 q8_many /
          _heads 直接 except 后 return out（全 0），于是 61 个合法候选的 head
          全读成 0 → 与 klass 比对必然全不相等 → locate 报 scan-miss。
          实测：同一个 scene 0x7a61b10642c0 单独读 head 完全正确
          （0x7a6300da0b60 = KHBattleScene），批量读就是 0。
        现在改成「整批试 → 失败按 chunk 切 → 再失败逐条」，失败槽填 None。
        """
        n = len(addrs)
        out = [None] * n
        if not n:
            return out
        try:
            v = self.rd.read_i32(addrs)
            if v and len(v) == n:
                return list(v)
        except Exception:
            pass
        for lo in range(0, n, chunk):
            sl = addrs[lo:lo + chunk]
            try:
                v = self.rd.read_i32(sl)
                if v and len(v) == len(sl):
                    out[lo:lo + chunk] = list(v)
                    continue
            except Exception:
                pass
            for k, a in enumerate(sl):
                try:
                    v = self.rd.read_i32([a])
                    if v and len(v) == 1:
                        out[lo + k] = v[0]
                except Exception:
                    pass
        return out

    def q8_many(self, addrs):
        """一次 read_i32 读完一批 64 位指针（lo/hi 成对读再拼）。失败槽为 0。"""
        out = [0] * len(addrs)
        if not addrs:
            return out
        req = []
        idx = []
        for i, a in enumerate(addrs):
            if not _ok(a):
                continue
            idx.append(i)
            req.extend([a, a + 4])
        if not req:
            return out
        v = self._i32_batch(req)
        for j, i in enumerate(idx):
            lo = v[j * 2]
            hi = v[j * 2 + 1]
            if lo is None or hi is None:
                continue
            out[i] = ((hi & 0xffffffff) << 32) | (lo & 0xffffffff)
        return out

    def tss_inn_many(self, items):
        """批量版 tss_inn。items=[(sm,off)] -> [(inn,key) | None]。

        ★ 2026-12-12 22:5x：resolve 原来对每个槽调 2~3 次单地址读，48 个槽
          = 96~144 次 adb 往返 ≈ 2 s。全部下标一次批读后降到 4 次往返。
          语义与 tss_inn 完全一致（只缓存 inn，不缓存值地址）。
        """
        n = len(items)
        res = [None] * n
        sps = self.q8_many([sm + off for sm, off in items])
        inns = self.q8_many([sp + 0x10 if _ok(sp) else 0 for sp in sps])
        live = [i for i in range(n) if _ok(inns[i])]
        if not live:
            return res
        req = []
        for i in live:
            b = inns[i]
            req.extend([b + 0x10, b + 0x14, b + 0x18, b + 0x1c])
        try:
            v = self.rd.read_i32(req)
        except Exception:
            return res
        if not v or len(v) != len(req):
            return res
        for j, i in enumerate(live):
            o = j * 4
            arr = ((v[o + 1] & 0xffffffff) << 32) | (v[o] & 0xffffffff)
            key = v[o + 2] & 0xffffffff
            idx = v[o + 3]
            if not _ok(arr) or not (0 <= idx < 64):
                continue
            res[i] = (inns[i], key)
        return res

    def refresh_chains(self):
        """★ 2026-12-19：每帧跟随 SkillModel 的 TSS 槽：sm+off -> sp -> inn。

        新版忍者（90557 等）的槽会被游戏重绑到新的 inner：旧 inner 释放后被复用，
        缓存的 inn 解出来就是毒值（26230/92022/…）。这里每帧重走指针链，inn 变了
        就更新 chains（key 在 read() 里每帧从 inn+0x18 现读）。返回变更的槽数。
        """
        ents = []
        for nm in ('self', 'opp'):
            for slot, v in (self.chains.get(nm) or {}).items():
                sm = v.get('sm')
                if not _ok(sm):
                    continue
                for k, off in (('d', SM_DEFAULT_CD), ('last', SM_LAST_USE),
                               ('cd', SM_CD_TIMES)):
                    if v.get(k):
                        ents.append((v, k, sm + off))
        if not ents:
            return 0
        sps = self.q8_many([a for _v, _k, a in ents])
        inns = self.q8_many([sp + 0x10 if _ok(sp) else 0 for sp in sps])
        changed = 0
        for (v, k, _a), inn in zip(ents, inns):
            if _ok(inn) and inn != v[k][0]:
                v[k] = (inn, v[k][1])
                changed += 1
        return changed

    # ---------------------------------------------------------------- 解析
    def _build_chains(self, names, pms):
        """names/pms 已知时建立 CD 链（resolve 与 from_pms 共用）。"""
        sd = self.q8_many([pm + P_SKILLS for pm in pms])
        # 每个 (nm, aid, sm) 展开成 3 个 TSS 槽，最后一次性批读
        ents = []
        for nm, pm, d in zip(names, pms, sd):
            for aid, sm in self.pairs(d):
                ents.append((nm, AID_SLOT.get(aid, 'aid%d' % aid), sm))
        items = []
        for nm, slot, sm in ents:
            items.extend([(sm, SM_DEFAULT_CD), (sm, SM_LAST_USE), (sm, SM_CD_TIMES)])
        got = self.tss_inn_many(items)
        self.chains = {nm: {} for nm in names}
        for i, (nm, slot, sm) in enumerate(ents):
            self.chains[nm][slot] = {'sm': sm,
                                     'd': got[i * 3],
                                     'last': got[i * 3 + 1],
                                     'cd': got[i * 3 + 2]}
        return bool(self.chains)

    def resolve(self, verbose=False, budget_s=90.0, allow_locate=True):
        """建立 name -> {slot: (addr,key)} 的地址表。走 scene 快链，失败才扫描。

        ★ 2026-12-13 13:2x：budget_s / allow_locate 两个参数是给实战用的。
          PVP 里 locate 一旦跑起来要 90 s，而调用方（进局轮询）等不起；
          allow_locate=False 时只试 scene/actor 快链（~0.3 s），失败立刻返回。
        """
        t0 = time.time()
        ok = self._anchor()
        if not ok and allow_locate:
            ok = self.locate(verbose=verbose, budget_s=budget_s)
        if not ok:
            return False
        names = list(self.actors)
        pms = self.q8_many([self.actors[nm] + A_MODEL for nm in names])
        self._build_chains(names, pms)
        self.stat['resolve'] = time.time() - t0
        return bool(self.chains)

    def from_pms(self, pms, scene=0, verbose=False):
        """★ 2026-12-13 13:2x 新增：**不扫内存**，直接用外部已解析好的两侧 PlayerModel
        指针建立 CD 链。

        动机（PVP 实测）：实战里 cd_live.resolve 的 scene 快链与 locate 扫描都会
        scan-miss（真 scene 不在 rw 段里的 klass 命中集合里 / 或预算内没命中），
        而 fp1 指纹扫出的 fighter table 自带 pm（tbl+0xC8），
        pm→+P_ACTOR(0xac8) 就是 KHPlayerActor —— 这条链在实战里能走通。
        于是把「pm 从哪来」与「CD 链怎么建」解耦：pms 由调用方给。

        pms = {'self': pm, 'opp': pm}。校验 pm+P_ACTOR 必须是 KHPlayerActor。
        返回 True 表示 actors / scene / chains 全部就绪。
        """
        t0 = time.time()
        names = [nm for nm in ('self', 'opp') if _ok(int(pms.get(nm) or 0))]
        if len(names) != 2:
            self.stat['why'] = 'pms-missing'
            return False
        actors = {}
        for nm in names:
            pm = int(pms[nm])
            a = self.q8(pm + P_ACTOR)
            if not _ok(a):
                self.stat['why'] = 'pm-actor(%s)=0' % nm
                return False
            try:
                if self.kname(a) != 'KHPlayerActor':
                    self.stat['why'] = 'pm-actor(%s)=bad' % nm
                    return False
            except Exception:
                self.stat['why'] = 'pm-actor(%s)=read-fail' % nm
                return False
            actors[nm] = a
        self.actors = actors
        # scene：优先用外部给的，否则从 actor 上溯（实战里可能为 0，不影响 CD 读）
        if _ok(int(scene or 0)):
            self.scene = int(scene)
        else:
            sc = 0
            for nm in names:
                try:
                    sc = self.q8(actors[nm] + A_SCENE)
                except Exception:
                    sc = 0
                if _ok(sc):
                    break
            self.scene = sc if _ok(sc) else 0
        ok = self._build_chains(names, [int(pms[nm]) for nm in names])
        self.stat['resolve'] = time.time() - t0
        self.stat['how'] = 'from_pms'
        if ok:
            self._save_cache()
        if verbose:
            print('[cd] from_pms %.0f ms actors=%s scene=%#x chains=%s'
                  % ((time.time() - t0) * 1000,
                     {k: hex(v) for k, v in actors.items()}, self.scene or 0,
                     {k: len(v) for k, v in (self.chains or {}).items()}))
        return ok

    def _anchor(self):
        """尝试从缓存拿锚点。全部要自证，任何一步失败返回 False。

        ★ 2026-12-12 23:3x：缓存里现在同时存 scene 与两个 actor，**优先用 scene**。
          实测（长按复位 3000 ms 后）：缓存的两个 actor 都变僵尸（kname 仍是
          KHPlayerActor，但 +A_SCENE/+A_MODEL 被清零）⇒ 走 actor 上溯必然
          scene-bad；而 scene 对象本身在回合重建后地址不变、
          +0xc8 -> 活的 KHPlayerManager，一次下行就拿到新 actor。
          缓存 scene 失效时才回落到 actor 上溯（兼容老缓存文件）。
        """
        try:
            c = json.load(open(CACHE, 'r', encoding='utf-8'))
        except Exception:
            return False
        if int(c.get('pid') or 0) != self.pid:
            self.stat['why'] = 'pid-changed'
            return False
        scene = int(c.get('scene') or 0)
        if _ok(scene) and self.kname(scene) == 'KHBattleScene':
            if self._from_scene(scene):
                return True
        actor = int(c.get('self_actor') or 0)
        if not _ok(actor) or self.kname(actor) != 'KHPlayerActor':
            self.stat['why'] = 'actor-bad'
            return False
        return self._from_actor(actor)

    def _heads(self, addrs):
        """一批对象地址 -> 对象头（klass 指针）。一次 read_i32 批读，错过返回 0。"""
        out = [0] * len(addrs)
        req = []
        idx = []
        for i, a in enumerate(addrs):
            if not _ok(a):
                continue
            idx.append(i)
            req.extend([a, a + 4])
        if not req:
            return out
        v = self._i32_batch(req)
        for j, i in enumerate(idx):
            lo = v[j * 2]
            hi = v[j * 2 + 1]
            if lo is None or hi is None:
                continue
            out[i] = ((hi & 0xffffffff) << 32) | (lo & 0xffffffff)
        return out

    def _from_actor(self, actor):
        scene = self.q8(actor + A_SCENE)
        if self.kname(scene) != 'KHBattleScene':
            self.stat['why'] = 'scene-bad'
            return False
        return self._from_scene(scene)

    def _from_scene(self, scene):
        """以 KHBattleScene 为锚点反向下行：scene -> pmgr -> List -> 两个 actor。

        ★ 2026-12-12 23:2x 新增。回合重建（长按复位 / 新开一局）后，旧 actor
          对象全部变僵尸：kname 仍是 KHPlayerActor，但 +A_SCENE / +A_MODEL
          已被清零 ⇒ 走 actor->scene 上溯的 locate 永远 scene-bad。
          而 scene 本身每次回合重建都会刷新（实测 0x7a61bf1cc2c0），
          且它的 +0xc8 一定指向活的 KHPlayerManager。
        """
        pmgr = self.q8(scene + SCENE_PM)
        if self.kname(pmgr) != 'KHPlayerManager':
            self.stat['why'] = 'pmgr-bad'
            return False
        lp = self.q8(pmgr + PM_LIST)
        if not _ok(lp):
            self.stat['why'] = 'list-bad'
            return False
        b = self.rd.block(lp, 0x20)
        arr = struct.unpack('<Q', b[0x10:0x18])[0]
        n = struct.unpack('<i', b[0x18:0x1c])[0]
        if not _ok(arr) or not (0 < n <= 8):
            self.stat['why'] = 'list-empty(%s)' % n
            return False
        raw = self.rd.block_bin(arr + 0x20, n * 8)
        found = {}
        for i in range(n):
            a = struct.unpack('<Q', raw[i * 8:i * 8 + 8])[0]
            if self.kname(a) != 'KHPlayerActor':
                continue
            pm = self.q8(a + A_MODEL)
            if self.kname(pm) != 'PlayerModel' or self.q8(pm + P_ACTOR) != a:
                continue
            try:
                ismain = self.rd.block(pm + P_ISMAIN, 1)[0]
            except Exception:
                continue
            found['self' if ismain else 'opp'] = a
        if len(found) != 2:
            self.stat['why'] = 'players=%d' % len(found)
            return False
        self.actors = found
        self.scene = scene
        self._save_cache();
        return True

    # ------------------------------------------------- 设备侧并行 grep 扫描
    # ★ 2026-12-12 22:5x 重写 locate。
    #   旧实现的致命缺陷（这轮才查清）：段过滤 sz<1MB or sz>64MB 把真 actor
    #   所在的 178.8MB 匿名 rw 段直接排除了，于是扫到的 208 个候选全是
    #   FieldInfo 假阳性（scene-bad），最后报 scan-miss。而真 actor 恰恰就
    #   在那个大段里（实测 0x7a61c5ec6000，段 0x7a61c479a000+178.8MB）。
    #   新做法分三段：
    #     ① 设备侧 toybox grep 并行扫**全部** rw 段找 klass 指针出现的地址
    #        （2445 MB / 4.3 s / 567 MB/s，输出只有几 KB 回 PC）；
    #     ② PC 侧一次 read_i32 批量读全部候选的 tf/pm/sc 三个字段做粗筛；
    #     ③ 少数据幸存者再用 scene 的 klass 指针比对 + _from_actor 完整自证。
    #   合计 ~6~8 s，且不再漏掉大段。
    SCAN_NP = 8
    SCAN_PAT = '/data/local/tmp/_nrt_pat'
    SCAN_SEG = '/data/local/tmp/_nrt_seg'

    def _grep_hits(self, ka, segs, verbose=False):
        """设备侧并行 grep，返回 klass 指针出现过的全部字节地址（去重升序）。

        segs = [(lo, pages)]。设备 mksh 的算术是 32 位（$((1.3e14/4096)) 溢出），
        所以页号必须在 PC 侧算好、以十进制字面量写进段表文件。
        """
        MD = _md()
        hx = ''.join('\\x%02x' % c for c in struct.pack('<Q', ka))
        MD.sh_text_su('printf "%s" > %s' % (hx, self.SCAN_PAT))
        MD.sh_text_su('rm -f %s %s_*' % (self.SCAN_SEG, self.SCAN_SEG))
        for i in range(0, len(segs), 40):
            body = '\n'.join('%d %d' % (lo // 4096, n) for lo, n in segs[i:i + 40] if n > 0)
            if body:
                MD.sh_text_su('printf "%s\\n" >> %s' % (body, self.SCAN_SEG))
        parts = []
        # ★ 2026-12-13 02:3x 修：原来是 NR%NP==k+1，k=NP-1 时条件变成 NR%8==8
        #   （永假）⇒ 最后一个 worker 的段表是空的，整整 1/8 的大段从没被扫过。
        #   实测后果：真 KHBattleScene 落在被丢掉的那一份里，big 扫出来 271 个
        #   假阳性、0 命中，locate 冷跑必 MISS（small 再烧 7.6 s 也白费）。
        #   改成 NR%NP==k（k 从 0 起）后 big 1.7 s 一次命中。
        for k in range(self.SCAN_NP):
            parts.append("awk 'NR%%%d==%d' %s > %s_%d"
                         % (self.SCAN_NP, k, self.SCAN_SEG, self.SCAN_SEG, k))
        MD.sh_text_su('; '.join(parts))
        jobs = []
        for k in range(self.SCAN_NP):
            f = '%s_%d' % (self.SCAN_SEG, k)
            jobs.append('( while read sk n; do toybox dd if=/proc/%d/mem bs=4096 '
                        'skip=$sk count=$n 2>/dev/null </dev/null | toybox grep -a -b -o '
                        '-F -f %s | sed "s|^|$sk:|"; done < %s )'
                        % (self.pid, self.SCAN_PAT, f))
        b = MD.sh_bytes_raw(' & '.join(jobs) + ' & wait', to=600)
        txt = '' if not b else b.decode('latin1')
        out = set()
        for sk, o in re.findall(r'(\d+):(\d+):', txt):
            out.add(int(sk) * 4096 + int(o))
        return sorted(out)

    SCAN_MIN_BIG = 4 * 1048576

    def _rw_segs(self):
        """maps 里全部 rw 段 -> [(lo, pages)]。"""
        try:
            txt = _md().sh_text_su('cat /proc/%d/maps' % self.pid)
        except Exception:
            return []
        segs = []
        for ln in txt.splitlines():
            p = ln.split()
            if len(p) < 5 or not p[1].startswith('rw'):
                continue
            try:
                lo, hi = [int(x, 16) for x in p[0].split('-')]
            except Exception:
                continue
            if hi <= lo:
                continue
            segs.append((lo, (hi - lo) // 4096))
        return segs

    def _verify_scenes(self, hits, t0, budget_s, verbose=False, tag=''):
        """scene 候选自证：heap 过滤 -> 批量读 +0xc8 -> 头 == KHPlayerManager -> 反向下行。

        ★ 2026-12-12 23:2x：locate 的扫描目标从 KHPlayerActor 改为 KHBattleScene。
          理由（实测）：回合重建后旧 actor 全是僵尸（头 klass 还在、+A_SCENE 清零），
          而 scene 每次都刷新。走 scene 只需要一次 grep + 两次批读就能唯一确定。
        """
        base = self.arena()
        HI = (base >> 40) if base else 0
        cand = [a for a in hits if a and (not HI or (a >> 40) == HI)]
        if not cand:
            if verbose:
                print('[locate] %s hits=%d cand=0 MISS' % (tag, len(hits)))
            return False
        pms = self.q8_many([a + SCENE_PM for a in cand])
        keep = [(a, p) for a, p in zip(cand, pms)
                if p and (not HI or (p >> 40) == HI)]
        if not keep:
            if verbose:
                print('[locate] %s hits=%d cand=%d pm=0 MISS'
                      % (tag, len(hits), len(cand)))
            return False
        kpm = self.klass_of('KHPlayerManager')
        hd = self._heads([p for _, p in keep]) if kpm else [0] * len(keep)
        ntest = 0
        for (a, p), h in zip(keep, hd):
            if kpm and h != kpm:
                continue
            if time.time() - t0 > budget_s:
                break
            ntest += 1
            if self._from_scene(a):
                if verbose:
                    print('[locate] %s %.2fs tested=%d HIT scene=%#x'
                          % (tag, time.time() - t0, ntest, a))
                return True
        if verbose:
            print('[locate] %s hits=%d cand=%d pm=%d tested=%d MISS'
                  % (tag, len(hits), len(cand), len(keep), ntest))
        return False

    def _verify_hits(self, hits, t0, budget_s, verbose=False, tag=''):
        """粗筛（tf/pm/sc 三指针都像地址）+ scene klass 比对 + _from_actor 完整自证。"""
        hooks = []
        for a in hits:
            hooks.extend([a + A_TF, a + A_TF + 4, a + A_MODEL, a + A_MODEL + 4,
                          a + A_SCENE, a + A_SCENE + 4])
        cand = []
        try:
            v = self.rd.read_i32(hooks)
        except Exception:
            v = None
        if v and len(v) == len(hooks):
            for i, a in enumerate(hits):
                o = i * 6
                tf = (v[o] & 0xffffffff) | ((v[o + 1] & 0xffffffff) << 32)
                pm = (v[o + 2] & 0xffffffff) | ((v[o + 3] & 0xffffffff) << 32)
                sc = (v[o + 4] & 0xffffffff) | ((v[o + 5] & 0xffffffff) << 32)
                if _ok(tf) and _ok(pm) and _ok(sc):
                    cand.append((a, sc))
        else:
            cand = [(a, 0) for a in hits]
        kscene = self.klass_of('KHBattleScene')
        tested = 0
        for a, sc in cand:
            if time.time() - t0 > budget_s:
                break
            if kscene and sc and self.q8(sc) != kscene:
                continue
            tested += 1
            if self._from_actor(a):
                if verbose:
                    print('[locate] %s %.2fs tested=%d HIT'
                          % (tag, time.time() - t0, tested))
                return True
        if verbose:
            print('[locate] %s hits=%d cand=%d tested=%d MISS'
                  % (tag, len(hits), len(cand), tested))
        return False

    def locate(self, verbose=True, budget_s=90.0, big_only=False):
        """扫描找 KHBattleScene：先扫 >=4MB 的大段，全部未命中才补扫碎片段。

        big_only=True 时只扫大段（约 1.9~2.9 s）就返回，用于「进局轮询」：
        ★ 2026-12-13 03:4x 实测：真 scene 永远落在 ≥4MB 的大段里（几次都是
          big pass 首次命中），而 small pass 要 8.6 s。轮询如果每拍都跑到
          small，一次进入对局就被拖到 11.7 s。轮询只扫 big。

        ★ 2026-12-12 22:5x 实测（pid 17475，同一进程同一时刻）：
            BIG(>=4MB)   67 段 / 2183 MB / 1.46 s / 183 hits → **命中真 actor**
            SMALL(<4MB) 1893 段 /  552 MB / 3.47 s /  10 hits → 0 个真 actor
          真 actor 永远落在大堆段；那 1893 个碎片段只烧掉 70% 的时间。
          所以段过滤不是「越小越好」也不是「全部扫」——是**先大后小、分级短路**。
        """
        t0 = time.time()
        segs = self._rw_segs()
        if not segs:
            self.stat['why'] = 'no-maps'
            return False
        kscene = self.klass_of('KHBattleScene')
        if not kscene:
            self.stat['why'] = 'no-klass'
            return False
        big = [s for s in segs if s[1] * 4096 >= self.SCAN_MIN_BIG]
        small = [s for s in segs if s[1] * 4096 < self.SCAN_MIN_BIG]
        ntest = 0
        groups = (('big', big),) if big_only else (('big', big), ('small', small))
        for tag, group in groups:
            if not group or time.time() - t0 > budget_s:
                continue
            hits = self._grep_hits(kscene, group)
            if verbose:
                print('[locate] %s grep %.2fs segs=%d hits=%d'
                      % (tag, time.time() - t0, len(group), len(hits)))
            if not hits:
                continue
            ntest += len(hits)
            if self._verify_scenes(hits, t0, budget_s, verbose, tag):
                return True
        if verbose:
            print('[locate] %.1fs MISS hits=%d' % (time.time() - t0, ntest))
        self.stat['why'] = 'scan-miss(%d)' % ntest
        return False

    def _save_cache(self):
        try:
            os.makedirs(os.path.dirname(CACHE), exist_ok=True)
            json.dump({'pid': self.pid,
                       'scene': self.scene or 0,
                       'self_actor': self.actors.get('self'),
                       'opp_actor': self.actors.get('opp'),
                       'ts': time.strftime('%Y-%m-%d %H:%M:%S')},
                      open(CACHE, 'w', encoding='utf-8'), indent=1)
        except Exception:
            pass

    def arena(self):
        """il2cpp 的 klass 竞技场：maps 里那个 150~260MB 的 rw 匿名段。

        实测所有 klass 都落在这段的 base + 固定偏移上（跨进程基址常是
        0x7a6300000000，但不要写死 —— 每次从 maps 取）。

        ★ 2026-12-12 修：本进程里 150~260MB 的匿名 rw 段有两个
        （0x7a6191800000 259.6MB 是空的、0x7a6300000000 208MB 才是 arena），
        早期版本直接返回第一个 ⇒ klass 偏移全错、locate 0 命中。
        现在每个候选都用 KHPlayerActor 偏移自证类名。
        """
        cand = []
        t = _md().sh_text_su('cat /proc/%d/maps' % self.pid)
        for ln in t.splitlines():
            p = ln.split()
            if len(p) < 5 or not p[1].startswith('rw'):
                continue
            nmx = ' '.join(p[5:])
            if nmx and not nmx.startswith('['):
                continue
            lo, hi = [int(x, 16) for x in p[0].split('-')]
            # ★ 2026-12-14 13:1x：窗口从 150~300MB 放宽到 120~400MB。
            #   证据（pid=2362/10266 maps）：这段布局里根本没有 150~300MB 的段，
            #   只有 384.0MB（anon rw-p）和 144.6MB（rwxp）——旧窗口两个都取不到，
            #   arena() 返回 0，klass_of() 直接退化成 28 s 的 metadata 名串扫描。
            #   放宽后由下面 klass_name 自证，假候选不会误中。
            if 120 * 1048576 < hi - lo < 400 * 1048576:
                cand.append(lo)
        for lo in cand:
            if self.klass_name(lo + KLASS_OFF['KHPlayerActor']) == 'KHPlayerActor':
                self._arena = lo
                return lo
        return 0

    def klass_of(self, name, verbose=False):
        """类名 -> klass。两条路：arena 偏移表（0.1 s）> metadata 名串反查（28 s）。"""
        base = self.arena()
        if base:
            off = KLASS_OFF.get(name)
            if off is not None:
                k = base + off
                if self.klass_name(k) == name:
                    return k
                if verbose:
                    print('[klass] arena 偏移失配 %s base=%#x off=%#x got=%r'
                          % (name, base, off, self.klass_name(k)))
        return self._klass_scan(name, verbose=verbose)

    def _klass_scan(self, name, verbose=False):
        """兜底：在运行期 metadata 段找类名串，扫 arena 找指向它的指针。"""
        t = _md().sh_text_su('cat /proc/%d/maps' % self.pid)
        mdseg = None
        arena = (0, 0)
        for ln in t.splitlines():
            p = ln.split()
            if len(p) < 5:
                continue
            lo, hi = [int(x, 16) for x in p[0].split('-')]
            nmx = ' '.join(p[5:])
            if p[1].startswith('rw') and '/dev/zero' in nmx and 30 * 1048576 < hi - lo < 60 * 1048576:
                mdseg = (lo, hi)
            # ★ 2026-12-14 13:1x：与 arena() 同步放宽到 120~400MB（旧 150~260MB 在新布局上取不到）
            if p[1].startswith('rw') and (not nmx) and 120 * 1048576 < hi - lo < 400 * 1048576:
                arena = (lo, hi)
        if not mdseg or not arena:
            return 0
        try:
            data = _md().read(self.pid, mdseg[0], mdseg[1] - mdseg[0])
        except Exception:
            return 0
        pat = name.encode() + b'\x00'
        cand = []
        i = 0
        while True:
            j = data.find(pat, i)
            if j < 0:
                break
            cand.append(mdseg[0] + j)
            i = j + 1
        if not cand:
            return 0
        picks = [struct.pack('<Q', a) for a in cand]
        CH = 262144
        lo, hi = arena
        off = 0
        while off < hi - lo:
            n = min(CH, hi - lo - off)
            try:
                b = self.rd.block_bin(lo + off, n)
            except Exception:
                off += n
                continue
            for pp in picks:
                j = 0
                while True:
                    j = b.find(pp, j)
                    if j < 0:
                        break
                    k = lo + off + j - 0x10
                    if self.klass_name(k) == name:
                        if verbose:
                            print('[klass] 扫描命中 %s = %#x' % (name, k))
                        return k
                    j += 1
            off += len(b)
        return 0

    # ---------------------------------------------------------------- 读一帧
    def read(self, resolve_if_needed=True):
        """返回 {'frame':int, 'self':{slot:...}, 'opp':{...}, 'ok':bool}。

        ★ 2026-12-12 修：TSS 槽的**值地址不能缓存**。inn+0x1c 是轮转游标 idx，
        每用一次技能就换槽；缓存值地址读到的是旧副本（CD 恒 left=0、不再递减）。
        所以每帧流程是：① 批量读每个 inn 的 (arr.lo, arr.hi, idx)
        ② 批量读 (arr+0x20+idx*4) 的值 ③ 只读两个 clock 帧号。
        全部走 read_i32 批 RPC，实测 3 轮 ≈ 2.0 ms/帧。
        """
        if not self.chains and resolve_if_needed and not self.resolve():
            return {'ok': False, 'why': self.stat.get('why', 'no-chain')}
        # ★ 2026-12-19：先跟随槽指针（sm+off->sp->inn），inn 被游戏重绑时更新缓存
        try:
            self.refresh_chains()
        except Exception:
            pass
        # clock 帧号
        frames = {}
        clk_addr = {}
        for nm in ('self', 'opp'):
            actor = self.actors.get(nm)
            clk = self.q8(actor + A_CLOCK) if _ok(actor) else 0
            clk_addr[nm] = (clk + CLK_FRAME) if _ok(clk) else 0
            frames[nm] = 0
        # ① 元数据：每个 tss 槽的 inn -> (arr.lo, arr.hi, idx)
        meta_addrs = []
        meta_plan = []
        for nm in ('self', 'opp'):
            for slot, v in (self.chains.get(nm) or {}).items():
                for k in ('d', 'last', 'cd'):
                    t = v.get(k)
                    if not t:
                        continue
                    inn = t[0]
                    # ★ 2026-12-19：key 每帧从 inn+0x18 现读（重绑后 key 也换）
                    meta_addrs.extend((inn + 0x10, inn + 0x14, inn + 0x18, inn + 0x1c))
                    meta_plan.append((nm, slot, k, t))
        try:
            mv = self.rd.read_i32(meta_addrs) if meta_addrs else []
        except Exception as e:
            self.stat['miss'] += 1
            return {'ok': False, 'why': 'meta:%s' % e}
        # ② 值地址
        val_addrs = [clk_addr['self'], clk_addr['opp']]
        plan = []
        for i, (nm, slot, k, t) in enumerate(meta_plan):
            lo, hi, ky, idx = mv[i * 4], mv[i * 4 + 1], mv[i * 4 + 2], mv[i * 4 + 3]
            if ky is None or idx is None:
                continue
            key = ky & 0xFFFFFFFF
            if isinstance(t, dict) and len(t) >= 2:
                t[1] = key
            arr = ((hi & 0xFFFFFFFF) << 32) | (lo & 0xFFFFFFFF)
            if not _ok(arr) or not (0 <= idx < 64):
                continue
            val_addrs.append(arr + 0x20 + idx * 4)
            plan.append((nm, slot, k, key))
        # ③ 值 + 帧号
        try:
            vals = self.rd.read_i32(val_addrs)
        except Exception as e:
            self.stat['miss'] += 1
            return {'ok': False, 'why': 'read:%s' % e}
        self.stat['reads'] += 1
        fr = {'self': vals[0], 'opp': vals[1]}
        raw = {}
        for i, (nm, slot, k, key) in enumerate(plan):
            v = vals[2 + i]
            u = (v & 0xFFFFFFFF) ^ (key & 0xFFFFFFFF)
            if u >= 0x80000000:
                u -= 0x100000000
            raw.setdefault(nm, {}).setdefault(slot, {})[k] = u
        out = {'ok': True, 'frame': fr['self'], 'frames': fr,
               'self': {}, 'opp': {}, 'pid': self.pid}
        for nm in ('self', 'opp'):
            f = fr[nm]
            for slot in SLOTS:
                r = (raw.get(nm) or {}).get(slot)
                if not r:
                    continue
                out[nm][slot] = _judge(r.get('d'), r.get('last'), r.get('cd'), f)
        return out

    def close(self):
        try:
            self.rd.close()
        except Exception:
            pass


# ★ 2026-12-19：新版新忍者（90557 等）的 TSS cd 槽会读出毒值（26230/92022/1333763222…）。
# 全量 311,357 行实测：合法 total 最大值 1380（scroll 46 s@30fps），毒值最小 7462。
# 超过 CD_MAX_FRAMES 的 total 一律视为被污染，回落到 d，再不行按「无 CD/就绪」处理。
CD_MAX_FRAMES = 1800


def _judge(d, last, cd, frame):
    """把一个槽的原始帧数变成人读的 CD 状态。

    last < 0      -> 从未使用（游戏用 -cdTimes 作哨兵），视为就绪
    cd <= 0       -> 该招没有 CD（普攻/三技能以外的槽）
    last > frame  -> 数据还没同步（刚开局），按就绪处理
    """
    raw_tot = cd if (cd and cd > 0) else (d if (d and d > 0) else 0)
    cleaned = 0
    for v in (cd, d):
        try:
            v = int(v or 0)
        except Exception:
            v = 0
        if 0 < v <= CD_MAX_FRAMES:
            cleaned = v
            break
    tot = cleaned
    if raw_tot and raw_tot > CD_MAX_FRAMES and tot <= 0:
        return {'total': 0, 'left': 0, 'sec': 0.0, 'ready': True, 'used': None, 'why': 'poison'}
    if tot <= 0:
        return {'total': 0, 'left': 0, 'sec': 0.0, 'ready': True, 'used': None, 'why': 'no-cd'}
    if last is None:
        return {'total': tot, 'left': 0, 'sec': 0.0, 'ready': False, 'used': None, 'why': 'no-last'}
    if last < 0:
        return {'total': tot, 'left': 0, 'sec': 0.0, 'ready': True, 'used': None, 'why': 'never-used'}
    if frame is None or last > frame:
        return {'total': tot, 'left': 0, 'sec': 0.0, 'ready': True, 'used': last, 'why': 'unsynced'}
    left = tot - (frame - last)
    if left < 0:
        left = 0
    return {'total': tot, 'left': left, 'sec': left / FPS, 'ready': left == 0,
            'used': last, 'why': 'ok' if left else 'ready'}


def _md():
    import mem_dd
    return mem_dd


_CACHE = {}


# ★ 2026-12-13 06:3x：resolve 失败后的冷却表 {pid: 失败时刻}。
#   实测（.tmp/_tick_probe.py，真退局重进）：链路断掉后本函数每次都走
#   CD.resolve() 的全量 locate，单拍 10.7 s；主循环判据再快也救不回来。
#   断链重建是 human_teach 心跳闸门 / duel_ready 的职责，这里只做「读」，
#   失败就进冷却（默认 6 s）直接返回，绝不每拍重扫。
_FAIL_AT = {}
RESOLVE_COOL = 6.0


def read(st=None, p=None, reuse=True, verbose=False, allow_resolve=True):
    """单帧读取入口。reuse=True 时复用上一个 CD 实例（省掉 236 ms 的链解析）。

    allow_resolve=False：只读不定位。resolve 失败会进 6 s 冷却，冷却期内
    直接返回 why=resolve-cooldown（实时采集循环用这个，避免单拍 10 s）。
    """
    global _CACHE
    pid = p or _pid()
    if not pid:
        return {'ok': False, 'why': 'no-pid'}
    _t_fail = _FAIL_AT.get(pid) or 0.0
    c = _CACHE.get(pid) if reuse else None
    # ★ 只读模式（allow_resolve=False）：只要手上没有**已定位成功**的实例，
    #   就立刻返回，绝不再调 c.resolve()。实测冷却到期后重试那一次是 11.6 s
    #   （_tick2.py tick67 cdwhy=scan-miss(285)），实时循环扛不住。
    #   重建一律由外部（心跳闸门 / duel_ready）显式触发。
    if not allow_resolve and (c is None or _t_fail):
        return {'ok': False, 'why': 'resolve-cooldown', 'pid': pid}
    if c is None:
        c = CD(pid=pid)
        _CACHE = {pid: c}
        if not c.resolve(verbose=verbose):
            _FAIL_AT[pid] = time.time()
            return {'ok': False, 'why': c.stat.get('why', 'resolve-failed'), 'pid': pid}
        _FAIL_AT.pop(pid, None)
    r = c.read()
    if not r.get('ok'):
        c.chains = {}
        if not allow_resolve:
            # 只读模式：实例还在但不认了 —— 标记坏掉，交给上面的冷却。
            _CACHE.pop(pid, None)
            _FAIL_AT[pid] = time.time()
            return {'ok': False, 'why': 'stale', 'pid': pid}
        if not c.resolve(verbose=verbose):
            _FAIL_AT[pid] = time.time()
            return {'ok': False, 'why': c.stat.get('why', 're-resolve-failed'), 'pid': pid}
        _FAIL_AT.pop(pid, None)
        r = c.read()
    return r


if __name__ == '__main__':
    import sys
    r = read(verbose=True)
    print('pid', r.get('pid'), 'ok', r.get('ok'), r.get('why', ''), 'frame', r.get('frame'))
    for nm in ('self', 'opp'):
        print('--', nm)
        for slot, v in (r.get(nm) or {}).items():
            print('   %-7s total=%-4s left=%-5s %.2fs %s %s' % (
                slot, v['total'], v['left'], v['sec'],
                'READY' if v['ready'] else 'CD', v['why']))