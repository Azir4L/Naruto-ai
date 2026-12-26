# -*- coding: utf-8 -*-
"""collider_live.py —— 从 KHColliderCom / AABB 读游戏**真实判定框**（世界坐标）

════════════════════════════════════════════════════════════════════════
为什么改用这条路（2026-11-13，老板实测反馈）
════════════════════════════════════════════════════════════════════════
原来用「框表静态数据 + 自己算 to_world」：
    框表 AnimationBoxData.attack_pos/size  → 局部坐标
    + 角色 pos + dir 镜像                  → 自己推世界框

实测问题：
  ① 木龙往前释放，框画成「以自身为中心」
  ② y 扎进地下
  ③ **技能实际范围比画出来的框大** —— 受击框还没接触到粉框就已经被击中

③ 是最致命的：说明「自己算的变换」和游戏内部算法不一致。

游戏内部真正的判定数据在这里：

    KHActor + 0x2b0 → KHColliderCom
        + 0x38   m_attackPos    FVector3   攻击框（局部/实时）
        + 0x68   m_attackSize   FVector3
        + 0x98   m_attackBoxes  List        多攻击框
        + 0xa0   m_weaponPos    FVector3
        + 0xd0   m_weaponSize   FVector3
        + 0x100  m_hurtPos0     SecFVector3 受击框（**加密**，读不出，见下）
        + 0x1f8  m_aabbs        List<AABB>  ★★★ 最终世界 AABB
        + 0x1c8  m_lastAnimationBoxData     原始局部数据

    AABB（sealed class，0x1e0 字节）
        + 0x10  m_center   FVector3   ★ 世界坐标中心
        + 0x40  m_size     FVector3   ★ 世界坐标尺寸
        + 0x70  m_halfSizeX FScalar
        + 0x80  m_halfSizeY FScalar
        + 0x90  m_p0       FVector3   ★ 四个角点（世界坐标）
        + 0xc0  m_p1
        + 0xf0  m_p2
        + 0x120 m_p3
        + 0x150 m_axis0    FVector3   轴（2.5D 里通常 = (1,0,0) 和 (0,0,1)）
        + 0x180 m_axis1
        + 0x1b0 m_minZ     FScalar
        + 0x1c0 m_maxZ     FScalar
        + 0x1d0 m_isNeedCollision Boolean

    ⇒ `m_aabbs` 里的每个 AABB 的 `m_center/m_size` **已经是世界坐标**，
      游戏用它做碰撞。直接读这个就不用自己算变换，也不会有语义猜错。

注意：SecFVector3 是加密结构（m_encX/Y/Z + s_key），受击框读不出明文，
      所以受击框仍需走框表。但**攻击框**能走 AABB，这是老板最关心的部分。
════════════════════════════════════════════════════════════════════════
"""
import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import addr_live as A  # noqa: E402

SC = float(1 << 32)

# KHColliderCom 偏移
CC_ATTACK_POS = 0x38
CC_ATTACK_SIZE = 0x68
CC_ATTACK_BOXES = 0x98
CC_WEAPON_POS = 0xA0
CC_WEAPON_SIZE = 0xD0
CC_AABBS = 0x1F8
CC_LAST_BOX = 0x1C8

# AABB 偏移
AB_CENTER = 0x10
AB_SIZE = 0x40
AB_HALF_X = 0x70
AB_HALF_Y = 0x80
AB_P0 = 0x90
AB_P1 = 0xC0
AB_P2 = 0xF0
AB_P3 = 0x120
AB_AXIS0 = 0x150
AB_AXIS1 = 0x180
AB_MINZ = 0x1B0
AB_MAXZ = 0x1C0
AB_NEED = 0x1D0

# AttackBox（AnimationBoxData.AttackBoxList 元素）
ABX_POS = 0x10
ABX_SIZE = 0x40


def _blk(p, addr, ln):
    """快通道块读（比 A.rd 快 40 倍）。

    ★ 2026-11-13：`A.rd` 走 dd 通道（fork toybox，每次 40 ms），
      一个 AABB 要读 center+size+p0..p3+axis+minZ/maxZ ≈ 10 次 = 400 ms，
      两个 actor 就 800 ms —— 直接把 144 Hz 的循环拖死。
      改用 `_fast_read_i32` 批量读：按 4 字节切地址，一次拿回。
    """
    if not addr or addr < 0x1000 or ln <= 0:
        return b""
    n = (ln + 3) // 4
    out = []
    for i in range(0, n, 200):
        part = [addr + (i + k) * 4 for k in range(min(200, n - i))]
        v = A._fast_read_i32(p, part)
        if not v or len(v) != len(part):
            return b""
        out.extend(v)
    return struct.pack("<%dI" % n,
                       *[x & 0xFFFFFFFF for x in out])[:ln]


def _scalar_buf(buf, off):
    """从已读出的 buffer 里解一个 FScalar。"""
    if off + 16 > len(buf):
        return 0.0
    raw, flag = struct.unpack_from("<qQ", buf, off)
    return raw / SC if flag else 0.0


def _vec3_buf(buf, off):
    if off + 48 > len(buf):
        return (0.0, 0.0, 0.0)
    return tuple(round(_scalar_buf(buf, off + k * 16), 6) for k in range(3))


def _scalar(p, addr):
    """FScalar = int64 值 + int64 flag，值 = raw / 2^32。"""
    b = _blk(p, addr, 16)
    return _scalar_buf(b, 0) if b else 0.0


def _vec3(p, addr):
    """FVector3 = 3 × (int64 值 + int64 flag)。"""
    b = _blk(p, addr, 48)
    return _vec3_buf(b, 0) if b else (0.0, 0.0, 0.0)


def _ptr_list(p, lst, cap=64):
    if not lst or lst < 0x1000:
        return []
    # ★★★ 2026-11-15：nowait + 快通道。原来 A.i32/A.rd 都走 dd
    #   （A.rd 单次最多 120 s × 4 重试），在采样热路径上会卡死面板。
    items = A._fq64(p, lst + 0x10, nowait=True)
    _nv = A._fast_read_i32(p, [lst + 0x18])
    n = _nv[0] if _nv else None
    if not items or not n or n < 0 or n > cap:
        return []
    _av = A._fast_read_i32(p, [items + 0x20 + i * 8 for i in range(n)])
    if not _av or len(_av) != n:
        return []
    return _av


def collider_of(p, actor):
    """KHActor + 0x2b0 → KHColliderCom 指针（无效返回 0）。"""
    if not actor or actor < 0x1000:
        return 0
    cc = A._fq64(p, actor + A.ACTOR_COLLIDER)
    return cc if (cc and cc > 0x1000) else 0


def read_aabbs(p, cc):
    """读 m_aabbs → [{center, size, p0..p3, minZ, maxZ, need}]（**世界坐标**）。

    这是游戏碰撞检测真正用的数据。空列表表示当前帧没有活跃判定。
    """
    if not cc:
        return []
    lst = A._fq64(p, cc + CC_AABBS)
    ptrs = _ptr_list(p, lst, cap=32)
    out = []
    for ap in ptrs:
        if ap <= 0x1000:
            continue
        try:
            # ★ 一个 AABB 只有 0x1e0 字节，整块读一次（原来分 10 次读，400 ms）
            buf = _blk(p, ap, 0x1E0)
            if not buf or len(buf) < AB_MAXZ + 16:
                continue
            size = _vec3_buf(buf, AB_SIZE)
            if not any(abs(v) > 1e-9 for v in size):
                continue
            out.append({
                "center": _vec3_buf(buf, AB_CENTER),
                "size": size,
                "p0": _vec3_buf(buf, AB_P0),
                "p1": _vec3_buf(buf, AB_P1),
                "p2": _vec3_buf(buf, AB_P2),
                "p3": _vec3_buf(buf, AB_P3),
                "axis0": _vec3_buf(buf, AB_AXIS0),
                "axis1": _vec3_buf(buf, AB_AXIS1),
                "minZ": round(_scalar_buf(buf, AB_MINZ), 6),
                "maxZ": round(_scalar_buf(buf, AB_MAXZ), 6),
                "need": bool(struct.unpack_from("<i", buf, AB_NEED)[0]),
            })
        except Exception:
            continue
    return out


def read_attack_boxes(p, cc):
    """读 m_attackBoxes（List<AttackBox>）→ [(pos, size)]，局部坐标。"""
    if not cc:
        return []
    lst = A._fq64(p, cc + CC_ATTACK_BOXES)
    out = []
    for bp in _ptr_list(p, lst, cap=32):
        if bp <= 0x1000:
            continue
        try:
            bb = _blk(p, bp + ABX_POS, ABX_SIZE - ABX_POS + 48)
            if not bb:
                continue
            pos = _vec3_buf(bb, 0)
            size = _vec3_buf(bb, ABX_SIZE - ABX_POS)
            if any(abs(v) > 1e-9 for v in size):
                out.append((pos, size))
        except Exception:
            continue
    return out


def read_attack(p, actor):
    """读一个 actor 的实时攻击判定。

    返回 {
        "aabbs":  [世界 AABB ...],     ← 首选，游戏真正用的
        "boxes":  [(pos,size) ...],    ← 多攻击框（局部）
        "pos":    (x,y,z),             ← 单框（局部）
        "size":   (x,y,z),
        "ok":     bool                  ← 是否有任何非空判定
    }
    """
    cc = collider_of(p, actor)
    rec = {"aabbs": [], "boxes": [], "pos": (0.0, 0.0, 0.0),
           "size": (0.0, 0.0, 0.0), "cc": cc, "ok": False}
    if not cc:
        return rec
    try:
        rec["aabbs"] = read_aabbs(p, cc)
        rec["boxes"] = read_attack_boxes(p, cc)
        ab = _blk(p, cc + CC_ATTACK_POS, CC_ATTACK_SIZE - CC_ATTACK_POS + 48)
        if ab:
            rec["pos"] = _vec3_buf(ab, 0)
            rec["size"] = _vec3_buf(ab, CC_ATTACK_SIZE - CC_ATTACK_POS)
    except Exception:
        pass
    rec["ok"] = bool(rec["aabbs"]) or bool(rec["boxes"]) or any(
        abs(v) > 1e-9 for v in rec["size"])
    return rec


def read_hurt(p, actor):
    """受击框。SecFVector3 加密，读不出明文，返回空（调用方走框表）。"""
    return []


# ---------------------------------------------------------------- 自检
def selftest():
    st = A._load()
    p = A.pid()
    print("[collider] pid=%s" % p)
    for side in ("self", "opp"):
        a = (st.get(side) or {}).get("actor")
        if not a:
            continue
        r = read_attack(p, a)
        print("\n%s actor=%#x collider=%s ok=%s" % (
            side, a, hex(r["cc"]) if r["cc"] else 0, r["ok"]))
        print("  单框 pos=%s size=%s" % (r["pos"], r["size"]))
        for i, b in enumerate(r["boxes"]):
            print("  box[%d] pos=%s size=%s" % (i, b[0], b[1]))
        for i, ab in enumerate(r["aabbs"]):
            print("  aabb[%d] center=%s size=%s" % (i, ab["center"], ab["size"]))
            print("          p0=%s p3=%s axis0=%s minZ=%.3f maxZ=%.3f need=%s"
                  % (ab["p0"], ab["p3"], ab["axis0"],
                     ab["minZ"], ab["maxZ"], ab["need"]))


if __name__ == "__main__":
    selftest()
