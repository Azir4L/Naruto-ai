# -*- coding: utf-8 -*-
"""hp 侧别自检：采集前判 models/hp_side.json 的 self/opp 是否反了。

## 为什么必须有这个文件（2026-11-14，第四十三章）

`models/hp_side.json` 里的 self/opp 是用**技能探针当时判出来的**，但训练场里有两条路径
会让两张 fighter table 的语义互换：

  · `panel.summon_enemy()` 销毁重建对手对象（地址全变）
  · `--enemy-atk` 打开后敌人侧走另一套 AI 初始化（`Local_AI_Service` 起 agent）

## 反了会怎样（这就是 §42「受击场命中率 2.3%」的真因）

`runtime/autoplay.py` 的 `dmg` / `hit` 全是由 `hp_o` 差分算出来的
（`:4076` `if dd > HIT_EPS:` 之后才 `pend[_best]["hit"] = True`）。opp 若指向我方：

  · 木桩场（我方不挨打）→ `hp_o` 恒 1.0 → `dmg`/`hit` 恒 0 → 「零伤害局 33%」
  · 受击场（我方挨打）→ `hp_o` 记的是**我方掉血** → `dmg` 列实际是 `dmg_taken`

## ★ 2026-11-16 事故：旧判据在受击场里 100% 换反（本次重写的原因）

旧判据只有行为差分：

    good    = d_opp > 1e-4 and |d_self| < d_opp/4
    swapped = d_self > 1e-4 and |d_opp| < d_self/4

「敌人攻击」开着时，`d_self` 的掉血其实是**我方在挨打**，旧代码把它读成
「我的攻击命中了 self 地址」→ 判 swapped → 把方向彻底换反。而 `good` 要求
`d_opp > 1e-4`，可我方当时贴脸 8 下普攻**对木桩 0 伤害**（同一天的第二个实验），
`d_opp` 恒 ≈0 ⇒ `good` 永不成立、`swapped` 必然成立 ⇒ **每一局都换反**。

证据（lead 两次独立实测，2026-11-16 22:0x）：
  · 不还手让对手连打 42 拍（71 s）：地址 A 1.0000→1.0000，地址 B 0.6296→0.1772；
    左红条（恒为我方）0.6416→0.1615，右红条 0.9934→0.9912。B 与左红条逐拍同步
    ⇒ **B=我方、A=对手**，而当时文件里写的是 self=A / opp=B。
  · 贴脸 8 次 act1 9：A 1.0000→1.0000，B 0.8647→0.7532 ⇒ 我方 0 伤害，
    B 掉的是被对手打。

## 现在的判据（三条同时成立才判）

1. **探测前关掉敌人攻击**（`panel.set_switch(panel.SW_ENEMY_ATK, False)`），
   同时打开「禁止回复」(`SW_NO_REGEN`)，探测结束**恢复原值**。
   这样 d_self 只可能来自我方的攻击，物理上排除「挨打被当成命中」。
2. **视觉交叉验证**：用 hp_bar 同一套判据量左右两条红血条（**左恒为我方**），
   得到「视觉上是谁在掉血」；再和「内存上是谁在掉血」比对。
   两边指向同一侧才算数，指向相反直接判「矛盾，不交换」。
3. **判不出就明说**：两边都没动 → `info["hit_zero"] = True` 并打印
   「这不是侧别问题，是命中问题」；**永不默认 swapped**。
   `do_swap` 的默认值因此从 True 改成 **False**，要交换必须调用方显式申请。

## 用法

    import hp_sanity
    ok, info = hp_sanity.quick_check()                  # 只查配置自洽（不碰设备）
    ok, info = hp_sanity.quick_check(touch_device=True)  # 顺便核对 pid 与当前进程
    ok, info = hp_sanity.verify(act)                     # 连打 4 下：只判，不交换
    ok, info = hp_sanity.verify(act, do_swap=True)        # 判反才交换并原子回写
    py hp_sanity.py --swap-now --why "hp_side.json 修复（视觉血条同步法…）"
    py hp_sanity.py --pin-pid                  # 游戏重启后回填 pid（-1 = 清空）

写盘一律走 `write_cfg()`：先留 `hp_side.json.bak.<时间戳>`，再 tmp + os.replace。
"""
import contextlib
import io
import json
import os
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
HP_PATH = os.path.join(ROOT, "models", "hp_side.json")

# 判据阈值（写在代码里，不许在调用处改）
HIT_MIN = 1e-4         # 行为判据：内存 ratio 至少掉这么多
VIS_MIN = 0.008        # 视觉判据：血条至少掉这么多（~453px 容器 → 约 4 px）
SELF_MAX_RATIO = 0.25  # 旧判据遗留：self 侧掉血超过 opp 侧 1/4 就认为"动了两边"
N_ATTACKS = 4

# 视觉读血的注入点（测试用；None = 走 nrt_state._bars() → relaunch.grab + hp_bar）
_BARS_FN = None

_TAG = u"[hp_sanity]"


# ---------------------------------------------------------------- 配置读写

def read_cfg_ex(path=None):
    """返回 (cfg, why)。why is None 表示读成功；否则 cfg={} 且 why 是**具体**原因。

    旧版 `read_cfg()` 把「文件不存在」「JSON 坏」「顶层不是对象」三种情况
    都吞成 `{}`，调用方只能看到「缺字段 pid/self/opp」这条与真因无关的报错。
    """
    p = path or HP_PATH
    try:
        with io.open(p, "r", encoding="utf-8") as f:
            txt = f.read()
    except FileNotFoundError:
        return {}, u"文件不存在：%s" % p
    except OSError as e:
        return {}, u"读不了 %s：%s" % (p, e)
    try:
        d = json.loads(txt)
    except ValueError as e:
        return {}, u"JSON 解析失败（%s: %s；前 80 字符 %r）" % (type(e).__name__, e, txt[:80])
    if not isinstance(d, dict):
        return {}, u"顶层不是 JSON 对象（是 %s）" % (type(d).__name__,)
    return d, None


def read_cfg():
    """兼容旧调用：读不到就返回 {}。想知道为什么，用 read_cfg_ex()。"""
    return read_cfg_ex()[0]


def _cfg_err(cfg):
    """校验一份 cfg 是否可写。返回 why 或 None。"""
    if not isinstance(cfg, dict):
        return u"不是 dict（%s）" % (type(cfg).__name__,)
    for k in ("self", "opp"):
        if k not in cfg:
            return u"缺字段 %s" % k
        try:
            v = int(cfg[k])
        except (TypeError, ValueError):
            return u"%s 不是整数（%r）" % (k, cfg.get(k))
        if v < 0x1000:
            return u"%s=0x%x 太小，不像堆地址" % (k, v)
    if int(cfg["self"]) == int(cfg["opp"]):
        return u"self 与 opp 是同一个地址 0x%x" % int(cfg["self"])
    return None


def write_cfg(cfg, why=None, backup=True, path=None):
    """原子写 hp_side.json。写前先留 .bak.<时间戳>。

    ★ 旧版 verify() 直接 `io.open(HP_PATH, "w").write(...)`：写一半崩掉就把
      唯一一份侧别配置毁成半截 JSON，而 `read_cfg()` 会把它静默吞成 {}。
    返回 (path, bak_path)。校验不过 → raise ValueError（不写盘）。
    """
    p = path or HP_PATH
    bad = _cfg_err(cfg)
    if bad:
        raise ValueError(u"hp_sanity.write_cfg 拒绝写坏配置：%s" % bad)
    d = os.path.dirname(p)
    if d and not os.path.isdir(d):
        os.makedirs(d)
    bak = None
    if backup and os.path.exists(p):
        bak = p + ".bak." + time.strftime("%Y%m%d-%H%M%S")
        shutil.copy2(p, bak)
    if why:
        cfg["how"] = why
    cfg.setdefault("t", time.time())
    tmp = p + ".tmp"
    with io.open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(cfg, ensure_ascii=False))
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, p)
    return p, bak


def quick_check(touch_device=False):
    """不碰设备（默认）：检查配置本身是否自洽。返回 (ok, info)。

    `touch_device=True` 时额外核对 pid 与当前游戏进程是否一致 ——
    这不是「配置对不对」而是「nrt_state.load() 会不会用这份文件」。
    """
    cfg, why = read_cfg_ex()
    info = {"path": HP_PATH, "cfg": cfg, "read": why}
    if why:
        info["why"] = u"读配置失败：%s" % why
        return False, info
    missing = [k for k in ("self", "opp") if k not in cfg]
    if missing:
        info["why"] = u"缺字段 %s（%s）" % (missing, why or u"文件能读但缺键")
        return False, info
    bad = _cfg_err(cfg)
    if bad:
        info["why"] = bad
        return False, info
    info["addr"] = {"self": "0x%x" % int(cfg["self"]), "opp": "0x%x" % int(cfg["opp"])}

    # pid 只做旁证：nrt_state.load() 靠它决定要不要采用这份文件
    if "pid" not in cfg or cfg.get("pid") in (None, "", 0):
        info["pid_check"] = "missing"
        info["pid_note"] = (u"文件没有 pid —— 侧别照样可信，但 nrt_state.load() 要求 pid "
                            u"与当前游戏进程一致，否则整份跳过（回落 hp_field.json / locate()）。"
                            u"游戏起来后跑 `py hp_sanity.py --pin-pid` 回填。")
        print("%s ⚠ %s" % (_TAG, info["pid_note"]))
    else:
        info["pid"] = cfg.get("pid")
        if not touch_device:
            info["pid_check"] = "skipped"
        else:
            try:
                import nrt_state as NS
                cur = int(NS._pid_int() or 0)
            except Exception as e:
                cur = None
                info["pid_check"] = "error"
                info["pid_why"] = u"取当前 pid 失败：%s: %s" % (type(e).__name__, e)
            if cur is not None:
                info["pid_now"] = cur
                if cur and int(cfg.get("pid") or 0) == cur:
                    info["pid_check"] = "match"
                else:
                    info["pid_check"] = "mismatch"
                    info["pid_why"] = (u"文件 pid=%s ≠ 当前 %s —— nrt_state.load() 会忽略这份文件，"
                                       u"侧别本身仍然有效；需要回填就跑 --pin-pid"
                                       % (cfg.get("pid"), cur))
                    print("%s ⚠ %s" % (_TAG, info["pid_why"]))
    # ★ 2026-12-13 07:2x：配置自洽 ≠ 地址还活着。hp_side.json 的 pid 对不上时
    #   quick_check() 以前照样返回 True（只看文件格式），而 nrt_state.read() 早就
    #   返回垃圾（实测 self=9.4e-10 / opp=0.0，真值 1.0 / 2.2e-05）。
    #   这里补一道「活地址核对」：拿 live_read 的 fighter table 地址与 cfg 比，
    #   对不上就说明这份配置已死，真值请走 live_read（见 STATE §29）。
    if touch_device:
        try:
            _r = _live()
            if _r:
                _now = {}
                for _nm in ("self", "opp"):
                    _t = int((_r.get(_nm) or {}).get("hp_tbl") or 0)
                    if _t:
                        _now[_nm] = _t
                info["live_tbl"] = {k: "0x%x" % v for k, v in _now.items()}
                if _now:
                    _same = all(int(cfg.get(k) or 0) == _now.get(k) for k in _now)
                    info["cfg_alive"] = bool(_same)
                    if not _same:
                        info["cfg_why"] = (u"hp_side.json 里的地址与当前 fighter table 不一致 —— "
                                           u"这份配置已失效；真血量走 live_read（fighter table +0x18）")
                        print("%s ⚠ %s" % (_TAG, info["cfg_why"]))
        except Exception as _e:
            info["live_err"] = "%s: %s" % (type(_e).__name__, _e)
    info["why"] = u"配置自洽（侧别仍需 verify() 验）"
    return True, info


# ---------------------------------------------------------------- 读数

# ---------------------------------------------------------------- 血量真值源
# ★ 2026-12-13 04:2x：本文件原来只走 `nrt_state.read()`（hp_side.json → hp_field.json
#   两级缓存）。实测这两个缓存都已过期：hp_side.json 是 pid=20094 的旧进程，
#   hp_field.json 的 4 个 cur/max 地址读就抛异常 → `nrt_state.read()` 返回的 ratio
#   是垃圾（实测 self=9.4e-10 / opp=0.0，而同一时刻真值是 1.0 / 2.2e-05）。
#   于是 verify() 的「行为判据」恒为「两边都不动」→ 永远打印
#   「连打 2 下、距离 0.00，两次差分为 0」——**这是读数死了，不是没打中**。
#   现在优先走 live_read（actor → pm → fighter table +0x18，真值已打通，见 STATE §29），
#   nrt_state 只作兜底。
_LIVE = {"st": None, "t": 0.0}


def _live():
    """live_read.read() 的一份快照（约 0.2 s 稳态；失败返回 None）。"""
    try:
        import live_read as LR
        r = LR.read(with_cd=False)
    except Exception:
        return None
    if not isinstance(r, dict) or not r.get("ok"):
        return None
    s = (r.get("self") or {}).get("hp_ratio")
    o = (r.get("opp") or {}).get("hp_ratio")
    if s is None or o is None:
        return None
    _LIVE["st"] = r
    _LIVE["t"] = time.time()
    return r


def _ratio(side_val_addr):
    """读一张 fighter table 当前的 hp ratio。

    先按 live_read 的 hp_tbl 地址匹配（真值），再退回 nrt_state 的老缓存。
    """
    r = _live()
    if r:
        for nm in ("self", "opp"):
            d = r.get(nm) or {}
            if int(d.get("hp_tbl") or 0) == int(side_val_addr):
                v = d.get("hp_ratio")
                return None if v is None else float(v)
    import nrt_state as NS
    r = NS.read(validate=False, with_orbs=False)
    if not r:
        return None
    s = r.get("self") or {}
    o = r.get("opp") or {}
    if int(s.get("addr") or 0) == int(side_val_addr):
        return float(s.get("ratio") or 0.0)
    if int(o.get("addr") or 0) == int(side_val_addr):
        return float(o.get("ratio") or 0.0)
    return None


def _pair():
    """读 (self_ratio, opp_ratio)。读不到 → (None, None)，不再用 0.0 冒充。

    ★ 2026-12-13 04:2x：优先 live_read（fighter table +0x18 真值）。老路
      `nrt_state.read()` 依赖 hp_side.json / hp_field.json，两份缓存都已死
      （pid=20094 旧进程 / 地址读就抛），会给出 self=9.4e-10、opp=0.0 这种
      「两边都像空了」的垃圾，让 verify() 永远判「两次差分为 0」。
    """
    r = _live()
    if r:
        s = (r.get("self") or {}).get("hp_ratio")
        o = (r.get("opp") or {}).get("hp_ratio")
        if s is not None and o is not None:
            return float(s), float(o)
    import nrt_state as NS
    r = NS.read(validate=False, with_orbs=False)
    if not r:
        return None, None
    s, o = r.get("self") or {}, r.get("opp") or {}
    if "ratio" not in s or "ratio" not in o:
        return None, None
    return float(s["ratio"]), float(o["ratio"])


def _bars():
    """量两条红血条 → {"self": 左, "opp": 右}（左恒为我方）。

    hp_bar 在形状/分辨率异常时会 raise，这里让它直穿：读不到血量就不该
    假装读到了 0.0（旧版会把「截图失败」当成「血条空了」）。
    """
    if _BARS_FN is not None:
        b = _BARS_FN()
    else:
        import nrt_state as NS
        b = NS._bars()
    out = {}
    for k in ("self", "opp"):
        v = b.get(k) if isinstance(b, dict) else None
        out[k] = float(v) if v is not None else None
    return out


def _bars_safe():
    """_bars() 的降级版：截图/形状异常 → ({}, 原因)，让调用方知道「没量到」而不是崩。

    ★ 旧版让 hp_bar 的 RuntimeError 直穿 verify()，autoplay 的调用点只会看到
      「侧别自检异常: RuntimeError(...)」，整次侧别检查被跳过 —— 与「测了但判不出」
      不可区分。现在降级成 visual_ok=False 并保留原因。
    """
    try:
        return _bars(), None
    except Exception as e:
        return {}, u"%s: %s" % (type(e).__name__, e)


def _side_of(a_self, a_opp, eps):
    """谁动了：'self' / 'opp' / 'both' / 'none'。"""
    s = a_self is not None and a_self > eps
    o = a_opp is not None and a_opp > eps
    if s and o:
        return "both"
    if s:
        return "self"
    if o:
        return "opp"
    return "none"


# ---------------------------------------------------------------- 开关

@contextlib.contextmanager
def _enemy_atk_off(enabled=True):
    """临时关掉「敌人攻击」并打开「禁止回复」，退出时恢复原值。

    ★ runtime/autoplay.py:3572 有耦合：`set_switch(SW_NO_REGEN, not enemy_atk)`。
      关掉敌人攻击后必须让 NO_REGEN 跟上（=True），否则木桩在我们探测的这几秒里
      回血，把 delta 抹平。
    失败不抛：把原因写进 info，交给 _decide() 降级（**关不掉就绝不允许交换**）。
    """
    info = {"want": bool(enabled), "applied": False, "why": None,
            "before": None, "after": None}
    if not enabled:
        info["why"] = u"调用方要求不动开关"
        yield info
        return
    P = None
    try:
        import panel as P
        before = {"enemy_atk": bool(P.is_on(P.SW_ENEMY_ATK)),
                  "no_regen": bool(P.is_on(P.SW_NO_REGEN))}
        info["before"] = before
        if before["enemy_atk"]:
            P.set_switch(P.SW_ENEMY_ATK, False)
        if not before["no_regen"]:
            P.set_switch(P.SW_NO_REGEN, True)
        after = {"enemy_atk": bool(P.is_on(P.SW_ENEMY_ATK)),
                 "no_regen": bool(P.is_on(P.SW_NO_REGEN))}
        info["after"] = after
        info["applied"] = (not after["enemy_atk"]) and after["no_regen"]
        if not info["applied"]:
            info["why"] = (u"开关没切到位（敌人攻击=%s 禁止回复=%s）"
                           % (u"开" if after["enemy_atk"] else u"关",
                              u"开" if after["no_regen"] else u"关"))
    except Exception as e:
        info["why"] = u"面板不可用：%s: %s" % (type(e).__name__, e)
    if not info["applied"]:
        print("%s ⚠ 探测期间未能关掉敌人攻击（%s）—— 本次结果只能靠视觉交叉验证，"
              u"行为上「self 侧掉血」将被判为矛盾而不是交换理由" % (_TAG, info["why"]))
    try:
        yield info
    finally:
        b = info.get("before")
        if P is not None and b:
            try:
                if bool(P.is_on(P.SW_ENEMY_ATK)) != b["enemy_atk"]:
                    P.set_switch(P.SW_ENEMY_ATK, b["enemy_atk"])
                if bool(P.is_on(P.SW_NO_REGEN)) != b["no_regen"]:
                    P.set_switch(P.SW_NO_REGEN, b["no_regen"])
            except Exception as e:
                print("%s ⚠ 开关没能恢复原值（%s: %s）—— 面板现在可能是「敌人攻击=关」，"
                      u"下次采集前请确认" % (_TAG, type(e).__name__, e))


def _approach(act, want=1.5, tries=8):
    """朝敌人走，直到 dist <= want。返回走过的次数与最终距离。

    ★ 方向不能硬编码（贴墙时一半方向恒无位移，见 §28.6），所以每步实测位移再决定下一步。

    ★ 2026-11-17 修复静默失效（docs/BUGFIX_1116B.md §10 P0-5；这条不在
      CODE_AUDIT_1116 里，是 MuMu 采集现场新发现的）：
      旧版 `d = 99.0` 是**初值**，一旦 pos_live 一拍都没给出 self/opp（旧代码
      `PL.read() or {}` 还把 None 吞成空 dict），循环第一拍就 break，却仍然
      `return {"dist": 99.0}` —— verify() 于是把 99.00 当真距离打印成
      「贴身 4 下、距离 99.00」（实测样本 .cap/smoke_mumu_130918.log）。现在：
        · dist=None 表示**没量到**（不是 99 米，也不是 0 米），另有 why 说明原因；
        · 读到毒值（|坐标| 远超场地，如设备侧 -12345.0）也算「没量到」，
          不再拿它算距离（毒值链见 docs/BUGFIX_1116B.md §15）；
        · ok=dist is not None，调用方可用一个布尔判掉，不必再猜 99.0 的含义。
    """
    import pos_live as PL
    import nrt_stick as ST
    moved = 0
    reads = 0
    d = None
    why = u"未开始"
    for _ in range(tries):
        st = PL.read()
        if not isinstance(st, dict) or not st:
            why = u"pos_live.read() 没返回 dict（拿到 %r）" % (type(st).__name__,)
            break
        me, th = st.get("self"), st.get("opp")
        if not (me and th):
            why = (u"pos_live 缺 self/opp（self=%r opp=%r；pos_ok=%r pos_why=%r）"
                   % (me, th, st.get("pos_ok"), st.get("pos_why")))
            break
        try:
            mv = [float(v) for v in me[:3]]
            tv = [float(v) for v in th[:3]]
        except (TypeError, ValueError) as e:
            why = u"坐标转 float 失败（%s: %s；self=%r opp=%r）" % (
                type(e).__name__, e, me, th)
            break
        if max([abs(v) for v in mv + tv] or [0.0]) > 200.0:
            why = u"坐标越界像毒值（self=%r opp=%r）—— 不拿它算距离" % (me, th)
            break
        reads += 1
        dx = tv[0] - mv[0]
        dz = tv[2] - mv[2]
        d = (dx * dx + dz * dz) ** 0.5
        if d <= want:
            why = u"已贴身（%.3f <= %.3f）" % (d, want)
            break
        if abs(dx) >= abs(dz):
            dd = 2 if dx > 0 else 6
        else:
            dd = 0 if dz > 0 else 4
        ST.move_dir(act, dd, hold=0.30, settle=0.22)
        time.sleep(0.10)
        moved += 1
    else:
        if d is None:
            why = u"%d 步走完仍没量到坐标" % (tries,)
        else:
            why = u"%d 步走完仍不够近（dist=%.3f > %.3f）" % (tries, d, want)
    act.send("reset")
    time.sleep(0.2)
    return {"moved": moved,
            "dist": (None if d is None else round(d, 3)),
            "reads": reads,
            "ok": d is not None,
            "why": why}


# ---------------------------------------------------------------- 判据

# 「行为 × 视觉」判据表（这张表就是本文件的核心，改结论前先读它）
#
# 物理前提：探测期间「敌人攻击」被关掉（_enemy_atk_off），所以这几秒里**唯一会掉血的
# 只有被我们普攻打中的那个对手**。于是两路观测各自说明一件事：
#
#   视觉「右血条掉了」(vis=opp)   → 我们打的确实是场上对手（左血条恒为我方，见 hp_bar 文件头）
#   行为「标为 opp 的地址掉了」   → 文件里的 opp 指向的确实是场上对手 ⇒ 方向**正确**
#   行为「标为 self 的地址掉了」  → 文件里的 self 指向的是场上对手 ⇒ 方向**反了**
#
# | 行为(beh) | 视觉(vis)        | 结论                                   |
# |-----------|------------------|----------------------------------------|
# | opp       | opp              | ok      （两路一致：方向正确）         |
# | self      | opp              | swapped （两路一致地指向「反了」）     |
# | opp       | self             | unknown （矛盾：我们打人却掉自己的条）  |
# | self      | self             | unknown （矛盾：见下）                  |
# | opp/self  | none             | unknown （血条可读但没动 ⇒ 存疑）       |
# | none      | *                | unknown （内存不动 ⇒ 地址失效/0 伤害）  |
# | both      | *                | unknown （两边都掉，分不清）            |
#
# ★ 2026-11-16 事故：旧判据没有视觉这一路，把「标为 self 的地址掉了」直接当成
#   「我方攻击命中了 self 地址 ⇒ 反了」。可那一局**敌人攻击是开着的**，self 地址
#   （=我方）掉血其实是我们在挨打 ⇒ 100% 换反。所以「敌人攻击已关掉」是 swapped
#   的**必要条件**，下面写成硬闸：enemy_atk_off 为假时永远不判 swapped。
# ★ 视觉不可用（截图失败）时，只有「行为 = opp + 敌人攻击已关」仍判 ok（此时唯一
#   的掉血来源已经物理排除），「行为 = self」一律 unknown —— 没有视觉就不许交换。
def _decide(d_self_b, d_opp_b, d_self_v, d_opp_v, enemy_atk_off, n, dist,
            visual_ok=True):
    """纯函数：四个 delta → (verdict, hit_zero, why)。

    verdict ∈ {"ok", "swapped", "unknown"}；why 是给人看的中文结论（会被写进日志）。
    视觉侧：d_self_v 是**左**血条（恒为我方）的掉血，d_opp_v 是**右**血条的掉血。
    """
    beh = _side_of(d_self_b, d_opp_b, HIT_MIN)
    vis = _side_of(d_self_v, d_opp_v, VIS_MIN) if visual_ok else "unavailable"
    fx = (u"行为 △self=%.6f/△opp=%.6f，视觉 △左=%.6f/△右=%.6f"
          % (d_self_b or 0.0, d_opp_b or 0.0, d_self_v or 0.0, d_opp_v or 0.0))
    # ★ 2026-11-17：dist=None ⇒ 距离**没量到**，不是 99 米。措辞里不许再写「%.2f」。
    dtxt = (u"距离未量到" if dist is None else u"距离 %.2f" % float(dist))

    # 1) 什么都没动：这是「打不中」，不是「侧别问题」
    if beh == "none" and vis in ("none", "unavailable"):
        return "unknown", True, (
            u"无法判定：连打 %d 下、%s，两次差分为 0（%s）—— "
            u"不要交换（旧版在这种情况下会交换，见 2026-11-16 事故）" % (n, dtxt, fx))

    # 2) 两侧同时掉血：分不清谁在挨打
    if beh == "both" or vis == "both":
        return "unknown", False, (
            u"无法判定：两侧同时掉血（行为=%s，视觉=%s；%s）—— 分不清谁在挨打，不交换"
            % (beh, vis, fx))

    # 3) 视觉不可用：只允许「行为=opp 且敌人攻击已关」这一种正向结论
    if not visual_ok:
        if beh == "opp" and enemy_atk_off:
            return "ok", False, (
                u"侧别正确（仅行为判据）：只有 opp 侧掉血 %.6f，且探测期间敌人攻击已关闭 "
                u"⇒ 掉血只可能来自我方攻击；本次血条读数不可用，未做视觉交叉验证"
                % d_opp_b)
        return "unknown", False, (
            u"无法判定：血条读数不可用（截图失败？），行为=%s（%s）—— 没有视觉佐证不交换，"
            u"更不能在「标为 self 的地址掉血」时交换（那正是 2026-11-16 换反的路径）"
            % (beh, fx))

    # 4) 血条可读但一格没动 —— 两条通道对不上，一律不交换
    if vis == "none":
        if beh == "opp":
            return "unknown", True, (
                u"无法判定：行为上标为 opp 的地址掉了 %.6f，但两条血条都没动"
                u"（△左=%.6f/△右=%.6f 均低于 %.4f）—— 行为与视觉不一致，不交换；"
                u"要么血条没同步（截图太早/被特效盖住），要么那 %.6f 不是掉血"
                % (d_opp_b, d_self_v or 0.0, d_opp_v or 0.0, VIS_MIN, d_opp_b))
        return "unknown", True, (
            u"无法判定：血条可读但两栏都没动（视觉 △左=%.6f/△右=%.6f 均低于 %.4f），"
            u"内存侧 behavior=%s（%s）—— 不交换；这更像命中问题而不是侧别问题"
            % (d_self_v or 0.0, d_opp_v or 0.0, VIS_MIN, beh, fx))

    # 5) 内存不动但血条动了：地址可能已失效（或 pid 变了）
    if beh == "none":
        return "unknown", False, (
            u"无法判定：视觉上%s血条掉血（△左=%.6f/△右=%.6f），但内存两侧都没动"
            u"（△self=%.6f/△opp=%.6f）—— 地址失效/pid 变了？不交换"
            % (u"我方" if vis == "self" else u"对手",
               d_self_v or 0.0, d_opp_v or 0.0, d_self_b, d_opp_b))

    # 6) 主表：两路都给出了方向
    if beh == "opp" and vis == "opp":
        return "ok", False, (
            u"侧别正确：对手掉血（行为 △opp=%.6f，视觉 △右血条=%.6f），我方两侧都未掉"
            u"（行为 △self=%.6f，视觉 △左血条=%.6f）"
            % (d_opp_b, d_opp_v, d_self_b, d_self_v))

    if beh == "self" and vis == "opp":
        if not enemy_atk_off:
            return "unknown", False, (
                u"无法判定：内存上标为 self 的地址掉了 %.6f 而标为 opp 的只掉 %.6f，视觉上却是"
                u"右血条（对手）在掉 —— 看起来是反的，但探测期间**敌人攻击没能关掉**，"
                u"self 侧掉血可能是我方在挨打，这正是 2026-11-16 把方向换反的路径，不交换"
                % (d_self_b, d_opp_b))
        return "swapped", False, (
            u"侧别是反的：视觉上对手（右血条）掉血 %.6f、我方（左血条）未掉 %.6f，而内存上"
            u"标为 self 的地址掉了 %.6f、标为 opp 的只掉 %.6f —— 敌人攻击已关闭，"
            u"掉血只能来自我方普攻 ⇒ self 指向的是对手"
            % (d_opp_v or 0.0, d_self_v or 0.0, d_self_b, d_opp_b))

    # 7) 剩下两种都没法用：beh=opp/vis=self（内存说对手掉、血条说我们掉）
    #    与 beh=vis=self（两路都说「我们标成 self 的那份在掉」）
    if beh == "opp" and vis == "self":
        return "unknown", False, (
            u"无法判定：内存说标为 opp 的地址掉了 %.6f（像是我方命中），左血条却说"
            u"我方掉了 %.6f —— 两条通道互相矛盾，不交换"
            % (d_opp_b, d_self_v or 0.0))
    return "unknown", False, (
        u"无法判定：行为与视觉都说「标为 self 的那份在掉 hp」（行为 △self=%.6f，"
        u"左血条 △=%.6f）—— 只有「敌人攻击已关」时才能读成「self 指的其实是对手」，"
        u"而这次敌人攻击的开关状态是 enemy_atk_off=%s，不足以排除「我方在挨打」，不交换"
        % (d_self_b, d_self_v or 0.0, enemy_atk_off))


# ---------------------------------------------------------------- 主流程

def side_from_tables(verbose=False):
    """★ 零攻击、零截图的侧别判定：拿 fighter table 的 +0xC8 去对 pm。

    为什么这是**权威判据**（2026-12-13 04:2x）：
      - 血量真值是「共享 fighter table」的 +0x18（见 runtime/hp_true.py / STATE §29）；
      - 每张表 +0xC8（和 +0xD0）就写着它属于哪个 PlayerModel；
      - 所以「这张表是谁的」根本不需要打一拳看谁掉血 —— 读一个指针就定了。
    老的物理判据（连打 4 下 + 量左右血条）只在「表地址与 pm 都不知道」的年代有意义，
    现在它反而是最慢、最容易判「无法判定」的那条路（实测 7.7 s 且 hit_zero）。

    返回 (ok, info)：
      ok=True  → self/opp 两张表都对得上当前 pm，侧别正常
      ok=False → info["why"] 说明是「读不到」还是「真的反了」
    """
    info = {"ver": 3, "how": "fighter_table+0xC8"}
    try:
        import live_read as _LR
        r = _LR.read(with_cd=False)
    except Exception as e:
        info["why"] = u"live_read.read() 异常：%s: %s" % (type(e).__name__, e)
        return False, info
    if not isinstance(r, dict) or not r.get("ok"):
        info["why"] = u"live_read.read() 没给出对局状态（不在对局里？）"
        return False, info
    spm = (r.get("self") or {}).get("pm") or 0
    opm = (r.get("opp") or {}).get("pm") or 0
    stbl = (r.get("self") or {}).get("hp_tbl") or 0
    otbl = (r.get("opp") or {}).get("hp_tbl") or 0
    info["pm"] = {"self": "0x%x" % spm if spm else 0, "opp": "0x%x" % opm if opm else 0}
    info["tbl"] = {"self": "0x%x" % stbl if stbl else 0, "opp": "0x%x" % otbl if otbl else 0}
    if not (spm and opm and stbl and otbl):
        info["why"] = (u"血量表未定位（pm self=%r opp=%r；tbl self=%r opp=%r）"
                       % (spm or None, opm or None, stbl or None, otbl or None))
        return False, info
    try:
        rd = _LR.reader().rd
        q = rd.read_i32([stbl + 0xC8, stbl + 0xC8 + 4, otbl + 0xC8, otbl + 0xC8 + 4])
        s_ref = (q[0] & 0xFFFFFFFF) | ((q[1] & 0xFFFFFFFF) << 32)
        o_ref = (q[2] & 0xFFFFFFFF) | ((q[3] & 0xFFFFFFFF) << 32)
    except Exception as e:
        info["why"] = u"读表头 +0xC8 失败：%s: %s" % (type(e).__name__, e)
        return False, info
    info["ref"] = {"self": "0x%x" % s_ref if s_ref else 0,
                   "opp": "0x%x" % o_ref if o_ref else 0}
    if s_ref == spm and o_ref == opm:
        info["why"] = u"两张表的 +0xC8 分别对上了 self/opp 的 pm —— 侧别正确"
        if verbose:
            print(u"%s %s" % (_TAG, info["why"]))
        return True, info
    if s_ref == opm and o_ref == spm:
        info["why"] = (u"两张表的 +0xC8 互换了（self 表→opp pm、opp 表→self pm）"
                       u"—— 这才是真正的「标反了」")
        return False, info
    info["why"] = (u"表头 +0xC8 与两侧 pm 都不匹配（表可能已被换宿主/上一局的空壳）"
                   u"—— 不是侧别问题，重跑一次 build 即可")
    return False, info


def verify(act=None, do_swap=False, n=N_ATTACKS, gap=0.35, want_dist=1.5,
           touch_switch=True, table_first=True):
    """验侧别。返回 (ok, info)。

    ★ 2026-12-13 04:2x：默认先用 `side_from_tables()`（零攻击、零截图、约 0.2 s）。
      它直接用 fighter table 的 +0xC8 对 pm —— 侧别判定的权威判据。只有它判不出
      （表没定位 / 表换宿主）才回落到老的「连打 n 下 + 量左右血条」物理验证。
      传 `table_first=False` 可强制走老路径（对照用）。

    老路径需要：已站在木桩旁边（dist 会自己走进去），act 是 nrtnet.ActClient 或 None。
    `do_swap=False`（默认）只判不改；要交换必须显式传 True。
    """
    if table_first:
        ok, inf = side_from_tables(verbose=True)
        inf["n"] = 0
        # 表判据是权威的：对得上就 ok；对不上（不管是「读不到」还是「真互换」）都
        # 直接返回原因 —— 绝不再空打 4 下去「看谁掉血」，那既慢又判不出。
        return ok, inf
    info = {"n": n, "ver": 2}
    ok0, base = quick_check()
    info["cfg"] = base.get("cfg")
    if not ok0:
        info["why"] = base.get("why")
        return False, info

    if act is None:
        import nrtnet as NN
        act = NN.ActClient()

    cfg = base["cfg"]
    a_self, a_opp = int(cfg["self"]), int(cfg["opp"])

    # ★ 必须先贴身再打，否则 act1 9 空放、两边都不掉血 → 只能判「无法判定」。
    try:
        info["approach"] = _approach(act, want=want_dist)
    except Exception as e:
        info["approach"] = {"moved": 0, "dist": None, "reads": 0, "ok": False,
                            "why": u"异常 %s: %s" % (type(e).__name__, e)}
    # ★ 2026-11-17 修复静默失效（CODE_AUDIT 本文件 H4）：
    #   旧版 `... or 99.0` 把「没量到距离」变成 99.0 米，再被 _decide() 当真值
    #   写进「距离 %.2f」的结论里 —— 现场日志「贴身 4 下、距离 99.00」就是这么来的。
    #   现在 dist=None 表示**没量到**，_decide() 收到 None 会改用「未量到」措辞，
    #   且 hit_zero 分支不再声称「贴身」。
    _ap = info.get("approach")
    if isinstance(_ap, dict) and _ap.get("dist") is not None:
        dist = float(_ap["dist"])
        info["dist_ok"] = True
    else:
        dist = None
        info["dist_ok"] = False
        info["dist_why"] = (u"_approach 没量到距离：%s" %
                            ((_ap or {}).get("why") if isinstance(_ap, dict) else _ap))
        print(u"%s ⚠ 没量到与木桩的距离（%s）—— 本次不声称「贴身」，"
              u"判据里距离一律按「未量到」处理" % (_TAG, info["dist_why"]))

    sw = {"applied": False, "why": u"未执行"}
    bars_why = []
    with _enemy_atk_off(touch_switch) as sw:
        r0_s, r0_o = _pair()
        b0, _bw = _bars_safe()
        if _bw:
            bars_why.append(u"before %s" % _bw)
        info["before"] = {"self": r0_s, "opp": r0_o, "bar": b0,
                          "switches": sw.get("before")}
        if r0_s is None or r0_o is None:
            info["why"] = u"行为读数失败：nrt_state.read() 没给出 self/opp 的 ratio（pid 变了？服务没起？）"
            info["switch"] = dict(sw)
            return False, info
        if r0_o >= 0.9995 and r0_s >= 0.9995:
            info["note"] = u"两边都满血，结果最干净"

        for _ in range(n):
            act.send("act1 9")
            time.sleep(gap)
        time.sleep(0.5)
        r1_s, r1_o = _pair()
        b1, _bw = _bars_safe()
        if _bw:
            bars_why.append(u"after %s" % _bw)
        info["after"] = {"self": r1_s, "opp": r1_o, "bar": b1}
        info["switch"] = dict(sw)

    if r1_s is None or r1_o is None:
        info["why"] = u"行为读数失败（打完后的那次读）：nrt_state.read() 返回 None"
        return False, info

    d_self_b = r0_s - r1_s
    d_opp_b = r0_o - r1_o
    info["d_self"] = round(d_self_b, 6)
    info["d_opp"] = round(d_opp_b, 6)

    visual_ok = all(b0.get(k) is not None and b1.get(k) is not None for k in ("self", "opp"))
    if visual_ok:
        d_self_v = b0["self"] - b1["self"]
        d_opp_v = b0["opp"] - b1["opp"]
        info["d_bar_self"] = round(d_self_v, 6)
        info["d_bar_opp"] = round(d_opp_v, 6)
    else:
        d_self_v = d_opp_v = None
        info["visual"] = u"不可用：" + (u"；".join(bars_why) if bars_why else u"读数缺一侧")
        print("%s ⚠ 血条读数不可用（before=%r after=%r；%s）—— 本次只有行为判据，"
              u"「标为 self 的地址掉血」不会因此被判为反了"
              % (_TAG, b0, b1, info["visual"]))

    info["visual_ok"] = visual_ok
    info["enemy_atk_off"] = bool(sw.get("applied"))
    verdict, hit_zero, why = _decide(d_self_b, d_opp_b, d_self_v, d_opp_v,
                                     bool(sw.get("applied")), n, dist,
                                     visual_ok=visual_ok)
    info["verdict"] = verdict
    info["hit_zero"] = bool(hit_zero)

    if hit_zero:
        # ★ 2026-11-17：距离没量到时不写「贴身」（那是没量到，不是贴到 99 米）
        _dtxt = (u"距离未量到" if dist is None else u"距离 %.2f" % float(dist))
        print(u"%s ⚠ %d 下、%s，对手血条视觉零变化 —— 这不是侧别问题，"
              u"是命中问题（见 docs/BUGFIX_1116B.md 的 HIT 小节）"
              % (_TAG, n, _dtxt))

    if verdict == "ok":
        info["why"] = why
        return True, info

    if verdict == "swapped":
        if not do_swap:
            info["why"] = why + u"；do_swap=False，只报不改"
            info["would_swap"] = {"self": "0x%x" % a_opp, "opp": "0x%x" % a_self}
            return False, info
        new = dict(cfg)
        new["self"], new["opp"] = a_opp, a_self
        new["how"] = (u"hp_sanity.verify 交换（行为 △self=%.6f/△opp=%.6f；"
                      u"视觉 △左=%.6f/△右=%.6f；敌人攻击已关闭）"
                      % (d_self_b, d_opp_b, d_self_v or 0.0, d_opp_v or 0.0))
        new["t"] = time.time()
        try:
            p, bak = write_cfg(new)
        except Exception as e:
            info["why"] = u"判反了但写盘失败（%s: %s）—— 文件未改，本次采集不要用 hp_o" % (
                type(e).__name__, e)
            return False, info
        info["cfg_after"] = new
        info["bak"] = bak
        info["why"] = why + u"；已交换并回写 %s（备份 %s）" % (p, bak)
        return True, info

    info["why"] = why
    return False, info


# ---------------------------------------------------------------- CLI

def _swap_now(why, path=None):
    """人工确认方向反了之后，把 self/opp 对调并原子回写（P0-1 用的写入路径）。"""
    cfg, err = read_cfg_ex(path)
    if err:
        raise SystemExit(u"%s 读不到配置：%s" % (_TAG, err))
    bad = _cfg_err(cfg)
    if bad:
        raise SystemExit(u"%s 配置本身就是坏的：%s" % (_TAG, bad))
    old = ("0x%x" % int(cfg["self"]), "0x%x" % int(cfg["opp"]))
    cfg["self"], cfg["opp"] = int(cfg["opp"]), int(cfg["self"])
    cfg["swapped_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    cfg["swapped_from"] = {"self": old[0], "opp": old[1]}
    p, bak = write_cfg(cfg, why=why, path=path)
    print(u"%s 已交换：self %s → 0x%x，opp %s → 0x%x"
          % (_TAG, old[0], int(cfg["self"]), old[1], int(cfg["opp"])))
    print(u"%s 写入 %s（备份 %s）" % (_TAG, p, bak))
    return 0


def _pin_pid(new_pid):
    cfg, err = read_cfg_ex()
    if err:
        raise SystemExit(u"%s 读不到配置：%s" % (_TAG, err))
    old = cfg.get("pid")
    if int(new_pid) <= 0:
        cfg.pop("pid", None)
        cfg["pid_note"] = u"%s 清空 pid（nrt_state.load() 将忽略本文件）" % time.strftime("%Y-%m-%d %H:%M")
        p, bak = write_cfg(cfg, path=None, backup=True)
        print(u"%s pid %s → (已删除)，写入 %s（备份 %s）" % (_TAG, old, p, bak))
        return 0
    cfg["pid"] = int(new_pid)
    cfg.pop("pid_note", None)
    cfg["pid_pinned_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    p, bak = write_cfg(cfg)
    print(u"%s pid %s → %s，写入 %s（备份 %s）" % (_TAG, old, int(new_pid), p, bak))
    return 0


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-swap", action="store_true", help=u"只报不交换（默认就是这样，保留兼容）")
    ap.add_argument("--swap", action="store_true", help=u"判反了就交换并回写")
    ap.add_argument("--n", type=int, default=N_ATTACKS)
    ap.add_argument("--gap", type=float, default=0.35)
    ap.add_argument("--dist", type=float, default=1.5, help=u"贴身目标距离")
    ap.add_argument("--no-switch", action="store_true", help=u"不动面板开关（只做视觉交叉验证）")
    ap.add_argument("--quick", action="store_true", help=u"只查配置，不碰设备")
    ap.add_argument("--swap-now", action="store_true", help=u"直接交换 self/opp 并回写（人工确认用）")
    ap.add_argument("--why", default=u"", help=u"配合 --swap-now：写进 how 字段的自证说明")
    ap.add_argument("--pin-pid", type=int, default=None, metavar="PID",
                    help=u"把 pid 回填成 PID（传 0 或 -1 = 清空，nrt_state 将忽略该文件）")
    a = ap.parse_args(argv)

    if a.swap_now:
        return _swap_now(a.why or u"hp_sanity 人工修方向（未写自证说明）")
    if a.pin_pid is not None:
        return _pin_pid(a.pin_pid)
    if a.quick:
        ok, info = quick_check(touch_device=True)
        print(json.dumps(info, ensure_ascii=False, indent=1))
        print(u"%s %s  %s" % (_TAG, u"OK" if ok else u"BAD", info.get("why")))
        return 0 if ok else 1

    ok, info = verify(do_swap=bool(a.swap) and not a.no_swap, n=a.n, gap=a.gap,
                      want_dist=a.dist, touch_switch=not a.no_switch)
    print(json.dumps(info, ensure_ascii=False, indent=1))
    print(u"%s %s  %s" % (_TAG, u"OK" if ok else u"BAD", info.get("why")))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
