# -*- coding: utf-8 -*-
"""static_chain.py -- 零扫描静态链：从 il2cpp 全局单例直接走到本局 scene / 双方 PlayerModel。

实测链路（2026-12-14，pid=10753，训练场，全部 tiny reads，无截图、无内存扫描）：
    arena + KLASS_OFF['KHGameLevelContext']  -> KHGameLevelContext klass (名称自证)
    klass + 0xb8 -> static_fields
    sf    + 0xa0 -> BattleWorldContext
    ctx   + 0x10 -> KHBattleWorld
    world + 0x68 -> KHBattleScene
    scene + 0xc8 -> KHPlayerManager
    pmgr  + 0x70 -> List<KHPlayerActor> (arr@+0x10, size@+0x18, items@arr+0x20)
    pmgr  + 0x80 -> 我方 KHPlayerActor
    actor + 0x390 -> PlayerModel

返回值里的 pms 是 PlayerModel 指针（cd_live.from_pms 要求），不是 KHPlayerManager。
只做 maps 解析 + 数十次小读（每次几字节），不做任何大段扫描。
"""
from __future__ import annotations

import time

import cd_live as CL

# KHGameLevelContext 在 arena 里的 klass 偏移（来自 .tmp/_klasses.json 旧 dump，与 KLASS_OFF 同口径）
OFF_GAME_LEVEL_CONTEXT = 0x236ac70
KLASS_STATIC_FIELDS = 0xb8
SF_WORLD_CONTEXT = 0xa0
# ★ 2026-12-15 11:3x：进程重启（pid=2510）后 KHGameLevelContext 的 static_fields 里
#   BattleWorldContext 从 +0xa0 移到了 +0xc0（旧地址现在是 ThrottlingMonitorManager）。
#   两个偏移都试，用 kname=='BattleWorldContext' 自证，避免再被单偏移卡死。
SF_WORLD_CONTEXT_ALTS = (0xa0, 0xc0)
CTX_BATTLE_WORLD = 0x10
WORLD_SCENE = 0x68
SCENE_PMGR = 0xc8
PMGR_LIST = 0x70
PMGR_MAIN = 0x80
LIST_ITEMS = 0x10
LIST_SIZE = 0x18
ARRAY_START = 0x20
A_MODEL = 0x390

_ARENA_CACHE = {'pid': 0, 'arena': 0}
_LAST = {'t': 0.0, 'ok': False, 'why': ''}


def _ok(a):
    return 0x1000 < int(a or 0) < 0x7FFFFFFFF000


def _arena(c):
    if _ARENA_CACHE.get('pid') == c.pid and _ARENA_CACHE.get('arena'):
        return _ARENA_CACHE['arena']
    ar = c.arena()
    if ar:
        _ARENA_CACHE.update({'pid': c.pid, 'arena': ar})
    return ar


def reset_cache():
    _ARENA_CACHE.update({'pid': 0, 'arena': 0})


def locate(pid=None, c=None, verbose=False):
    """返回 dict(ok, pid, scene, pms={'self','opp'}, actors, ...) 或 None。

    失败时返回 None（绝不抛异常；调用方可用 last_error() 取原因）。
    不调用 c.locate()/c._klass_scan()/nrt_state.find_max_copies()/任何全量扫。
    """
    import mem_dd as MD
    global _LAST
    t0 = time.time()
    try:
        if c is None:
            p = int(pid or MD.cur_pid() or 0)
            if not p:
                _LAST = {'t': t0, 'ok': False, 'why': 'no-pid'}
                return None
            c = CL.CD(pid=p)
        p = int(c.pid)
        ar = _arena(c)
        if not ar:
            _LAST = {'t': t0, 'ok': False, 'why': 'no-arena'}
            return None
        k = ar + OFF_GAME_LEVEL_CONTEXT
        nm = c.klass_name(k)
        if nm != 'KHGameLevelContext':
            _LAST = {'t': t0, 'ok': False, 'why': 'klass-mismatch:%r' % (nm,)}
            return None
        sf = c.q8(k + KLASS_STATIC_FIELDS)
        if not _ok(sf):
            _LAST = {'t': t0, 'ok': False, 'why': 'no-static-fields'}
            return None
        ctx = 0
        for _off in SF_WORLD_CONTEXT_ALTS:
            _c = c.q8(sf + _off)
            if _ok(_c) and c.kname(_c) == 'BattleWorldContext':
                ctx = _c
                break
        if not _ok(ctx):
            _LAST = {'t': t0, 'ok': False, 'why': 'no-world-context'}
            return None
        world = c.q8(ctx + CTX_BATTLE_WORLD)
        if not _ok(world):
            _LAST = {'t': t0, 'ok': False, 'why': 'no-battle-world'}
            return None
        scene = c.q8(world + WORLD_SCENE)
        if not _ok(scene) or c.kname(scene) != 'KHBattleScene':
            _LAST = {'t': t0, 'ok': False, 'why': 'not-in-battle'}
            return None
        pmgr = c.q8(scene + SCENE_PMGR)
        if not _ok(pmgr):
            _LAST = {'t': t0, 'ok': False, 'why': 'no-player-manager'}
            return None
        main = c.q8(pmgr + PMGR_MAIN)
        lst = c.q8(pmgr + PMGR_LIST)
        if not _ok(lst):
            _LAST = {'t': t0, 'ok': False, 'why': 'no-player-list'}
            return None
        arr = c.q8(lst + LIST_ITEMS)
        n = c.i32(lst + LIST_SIZE)
        if not _ok(arr) or not n or not (2 <= int(n) <= 6):
            _LAST = {'t': t0, 'ok': False, 'why': 'bad-list(n=%r)' % (n,)}
            return None
        actors = []
        for i in range(int(n)):
            a = c.q8(arr + ARRAY_START + i * 8)
            if not _ok(a):
                continue
            pm = c.q8(a + A_MODEL)
            if not _ok(pm):
                continue
            try:
                if c.kname(pm) != 'PlayerModel':
                    continue
                if c.q8(pm + CL.P_ACTOR) != a:
                    continue
            except Exception:
                continue
            actors.append({'actor': a, 'pm': pm})
        if len(actors) < 2:
            _LAST = {'t': t0, 'ok': False, 'why': 'actors<2'}
            return None
        # 判敌我：优先 main == actor，其次 P_ISMAIN 的 i32 非 0（与 cd_live 口径一致）
        self_i = None
        for i, a in enumerate(actors):
            if main and a['actor'] == main:
                self_i = i
                break
        if self_i is None:
            for i, a in enumerate(actors):
                try:
                    if c.i32(a['pm'] + CL.P_ISMAIN):
                        self_i = i
                        break
                except Exception:
                    continue
        if self_i is None:
            self_i = 0
        opp_i = next((i for i in range(len(actors)) if i != self_i), None)
        if opp_i is None:
            _LAST = {'t': t0, 'ok': False, 'why': 'no-opp'}
            return None
        pms = {'self': int(actors[self_i]['pm']), 'opp': int(actors[opp_i]['pm']),
               'how': 'static'}
        out = {'ok': True, 'pid': p, 'arena': ar, 'klass': k, 'sf': sf,
               'ctx': ctx, 'world': world, 'scene': int(scene), 'pmgr': int(pmgr),
               'main': int(main or 0), 'pms': pms, 'actors': actors,
               'self_actor': int(actors[self_i]['actor']),
               'opp_actor': int(actors[opp_i]['actor']),
               'ms': (time.time() - t0) * 1000.0, 'ts': time.time()}
        _LAST = {'t': t0, 'ok': True, 'why': 'ok'}
        if verbose:
            print('[static] scene=%#x self_pm=%#x opp_pm=%#x %.0f ms'
                  % (out['scene'], pms['self'], pms['opp'], out['ms']), flush=True)
        return out
    except Exception as e:
        _LAST = {'t': t0, 'ok': False, 'why': '%s: %s' % (type(e).__name__, str(e)[:80])}
        return None


def last_error():
    return dict(_LAST)


if __name__ == '__main__':
    r = locate(verbose=True)
    if not r:
        print('FAIL', last_error())
    else:
        for k in ('pid', 'arena', 'scene', 'pmgr', 'main', 'self_actor', 'opp_actor', 'ms'):
            v = r.get(k)
            print('  %-10s %s' % (k, hex(v) if isinstance(v, int) and v > 1000 else v))
        print('  pms', {k: (hex(v) if isinstance(v, int) else v) for k, v in r['pms'].items()})
