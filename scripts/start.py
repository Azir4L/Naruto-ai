# -*- coding: utf-8 -*-
r"""一键开工（2026-12-12 23:45 定稿）：自检 + live_fast build + 3 帧快照 + 双方 CD 全表。

用法：
    cd <PROJECT_ROOT>
    py -u scripts\start.py          （或双击 一键开工.cmd）

它做的事（一条命令替代原来的 _boot.py + 手工 build）：
  1. adb 指向 / 游戏 pid / 前台 Activity / 9701+9703 端口
  2. live_fast 冷启动（无缓存的 grep 全扫 ~3.4 s；有缓存 0.3 s）
  3. 连打 3 帧，报 p50 耗时
  4. 打印 双方 血量 / 奥义点 / 坐标 / dist / 9 槽 CD 的 left/total/ready
  5. 打印 nrt_env.observe() 的 24 维观测（确认契约没坏）

失败分支都写清楚了要做什么，不需要再看别的文档。
"""
import os, sys, socket, subprocess, time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT); sys.path.insert(0, os.path.join(ROOT, 'runtime'))

def sh(*a, t=60):
    try:
        r = subprocess.run(list(a), capture_output=True, timeout=t)
        return (r.stdout or b'').decode('utf-8', 'ignore').strip()
    except Exception as e:
        return ''

print('=' * 60)
try:
    import adb_path
    ADB, SER = adb_path.find_adb(), adb_path.find_serial()
except Exception as e:
    print('[FATAL] adb_path:', e); raise SystemExit(1)
print('[adb] %s  serial=%s' % (ADB, SER))
PID = sh(ADB, 'shell', 'pidof', 'com.tencent.KiHan').split()[0] if sh(ADB,'shell','pidof','com.tencent.KiHan') else ''
print('[pid] %s' % (PID or '<<< 空：游戏没跑。判据 = adb shell pidof com.tencent.KiHan 有输出'))
if not PID:
    print('      → 先让用户在雷电里把游戏开到练习场/对局'); raise SystemExit(1)
for L in sh(ADB, 'shell', 'dumpsys', 'window').splitlines():
    if 'mCurrentFocus' in L:
        print('[focus] %s' % L.strip()); break
for port in (9701, 9703):
    s = socket.socket(); s.settimeout(2)
    try:
        s.connect(('127.0.0.1', port)); print('  %d OPEN' % port)
    except Exception:
        print('  %d CLOSED → 跑 py -u .tmp\\_chan3.py' % port)
    finally:
        s.close()

print('-' * 60)
import live_read as LR, live_fast as LF
t0 = time.time()
f = LF.Fast(pid=int(PID))
ok = f.build(verbose=False)
dt = (time.time() - t0) * 1000
print('[build] %.0f ms  ok=%s  （冷启动 ~3400 ms / 有 models/cd_locate.json 时 ~300 ms）'
      % (dt, bool(ok)))
if not ok:
    print('      → build 失败三种原因：①不在战斗界面（空场扫描必失败，回练习场）')
    print('        ②arena/klass 未就绪（游戏刚起来等 20 s）③models/cd_locate.json 的 pid 过期（会自动重扫）')
    raise SystemExit(2)

ts = []
for _ in range(3):
    t = time.time(); st = f.frame(); ts.append((time.time() - t) * 1000)
ts.sort()
print('[frame] p50 %.1f ms  （正常 40~60 ms）' % ts[1])

SLOTS = ('attack', 'skill1', 'skill2', 'skill3', 'ult', 'scroll', 'summon', 'sub', 'sub2')
for side in ('self', 'opp'):
    d = st[side]
    print('-' * 60)
    print('[%s] hp=%.3f  orbs=%s/%s  pos=(%.3f, %.3f, %.3f)  aid=%s'
          % (side, d['hp_ratio'], d.get('orbs'), d.get('orbs_max'),
             d['pos'][0], d['pos'][1], d['pos'][2], d.get('aid')))
    row = []
    for k in SLOTS:
        c = (d.get('cd') or {}).get(k)
        if not c:
            continue
        row.append('%s=%s/%s%s' % (k, c['left'], c['total'], '' if c['ready'] else '*'))
    print('  CD: ' + '  '.join(row))
print('  （*=冷却中；left 是剩余帧，total 是总帧，30 fps）')
_dst = st.get('dist')
print('[dist] %s  （0 表示两人叠在一起，测位置时先让敌人传送到远处）'
      % ('None' if _dst is None else '%.3f' % _dst))

print('-' * 60)
try:
    import nrt_env as NE, obs_contract as OC
    e = NE.NrtEnv()
    v, s2, loc = e.observe()
    okc, why = OC.check(v)
    print('[observe] v24=%s' % [round(float(x), 3) for x in v])
    _ld = loc.get('dist')
    print('[observe] check24=%s %s  src=%s  dist=%s'
          % (okc, why, loc.get('src'),
             'None' if _ld is None else '%.3f' % _ld))
    print('[observe] opp_cd 槽数=%d  （obs34 的 side="opp" 视图已可用）'
          % len(s2.get('opp_cd') or {}))
    # ★ 2026-12-12：obs44 = obs34 + 对手 10 个 CD 就绪位（训练链已接）
    try:
        import obs_opp as OO
        _bs = OO.self_cd_bits(st)
        _bo = OO.opp_cd_bits(st)
        _v34 = list(v) + [0.0 if b is None else float(bool(b)) for b in _bs]
        _v44 = OO.to44(_v34, _bo)
        _ok44, _why44 = OO.check44(_v44) if _v44 is not None else (False, 'None')
        print('[observe] obs44=%s check44=%s %s'
              % ('None' if _v44 is None else len(_v44), _ok44, _why44))
        print('[observe] 对手 CD 位 %s（%s）'
              % (_bo, ' '.join(OO.names44()[-10:])))
    except Exception as _e44:
        print('[observe] obs44 组装失败 %r' % (_e44,))
except Exception as ex:
    print('[observe] 失败 %r（不影响上面的内存快照）' % (ex,))
print('=' * 60)