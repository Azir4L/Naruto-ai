# -*- coding: utf-8 -*-
"""游戏更新后刷新 CD 表：拉设备 skillgroup.bytes -> 重新解析 -> 与旧表比对 -> 写变更报告。

用法（用户只需双击 scripts\\更新CD表.cmd）：
    py -u scripts\\cd_refresh.py
    py -u scripts\\cd_refresh.py --dev 1.80.80.8      # 指定版本目录
    py -u scripts\\cd_refresh.py --local C:\\Temp\\skillgroup.bytes   # 用已拉好的文件
"""
import os, sys, subprocess, shutil, time, json

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT); sys.path.insert(0, os.path.join(ROOT, 'runtime'))

DEV_DIR = '/sdcard/Android/data/com.tencent.KiHan/files/{ver}/StreamConfig/skillgroup.bytes'
BASE_DIR = '/sdcard/Android/data/com.tencent.KiHan/files'
TMP = r'C:\Temp\skillgroup.bytes'   # adb pull 到中文路径必失败，只能先落 ASCII 路径
OUT_JSON = os.path.join(ROOT, 'models', 'skillgroup_cd.json')
REP_DIR = os.path.join(ROOT, 'reports')


def adb():
    from adb_path import find_adb
    return find_adb()


def sh(cmd, t=120):
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=t)
    return p.returncode, (p.stdout or '') + (p.stderr or '')


def latest_ver():
    """列出 files/ 下的版本目录，取数字版本号最大的。"""
    rc, out = sh([adb(), 'shell', 'ls', BASE_DIR], t=60)
    vers = []
    for ln in out.splitlines():
        ln = ln.strip()
        parts = ln.split('.')
        if len(parts) >= 3 and all(x.isdigit() for x in parts):
            vers.append(ln)
    if not vers:
        return None
    vers.sort(key=lambda v: [int(x) for x in v.split('.')])
    return vers[-1]


def pull(ver):
    dev = DEV_DIR.format(ver=ver)
    rc, out = sh([adb(), 'shell', 'ls', '-l', dev], t=60)
    if 'No such file' in out or rc != 0 or 'skillgroup' not in out:
        return None, 'dev missing: %s\n%s' % (dev, out.strip())
    rc2, out2 = sh([adb(), 'pull', dev, TMP], t=300)
    if rc2 != 0 or not os.path.exists(TMP):
        return None, 'pull failed: %s' % out2.strip()
    return TMP, 'ok %d B' % os.path.getsize(TMP)


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument('--dev', default=None, help='设备版本目录名，如 1.80.80.8')
    ap.add_argument('--local', default=None, help='已拉好的本地 skillgroup.bytes')
    ap.add_argument('--top', type=int, default=60)
    a = ap.parse_args()

    if a.local:
        src, msg = a.local, 'local'
    else:
        ver = a.dev or latest_ver()
        if not ver:
            print('[x] 找不到设备版本目录，模拟器可能没开或游戏没装'); return 2
        print('[*] 设备版本目录 = %s' % ver)
        src, msg = pull(ver)
        if not src:
            print('[x] 拉取失败：%s' % msg); return 3
        print('[*] 已拉取 %s  (%s)' % (src, msg))

    import skillgroup
    old_meta, old = (None, None)
    if os.path.exists(OUT_JSON):
        try:
            old_meta, old = skillgroup.load(OUT_JSON)
        except Exception as e:
            print('[!] 旧表读数失败（将当成首次导出）：%s' % e)

    meta, table = skillgroup.export(src, OUT_JSON)
    print('[*] 新表：records=%d ninjas=%d sha=%s' % (meta['n_records'], len(table), meta['sha256']))

    changed = added = removed = []
    if old is not None:
        added, removed, changed = skillgroup.diff(old, table)
        print('[*] 旧表 sha=%s parsed_at=%s' % (old_meta.get('sha256'), old_meta.get('parsed_at')))
        print('[*] 差异：CHANGED %d / ADDED %d / REMOVED %d' % (len(changed), len(added), len(removed)))

    lines = []
    lines.append('# CD 表更新报告 %s' % time.strftime('%Y-%m-%d %H:%M:%S'))
    lines.append('')
    lines.append('- 源文件：`%s`（%d B，sha256=%s）' % (meta['src'], meta['src_bytes'], meta['sha256']))
    lines.append('- 解析：%d 条记录 / %d 个忍者' % (meta['n_records'], len(table)))
    if old_meta:
        lines.append('- 旧表：sha256=%s，解析于 %s' % (old_meta.get('sha256'), old_meta.get('parsed_at')))
    lines.append('')
    if old is not None:
        lines.append('## 变更 %d 项' % len(changed))
        if changed:
            lines.append('')
            lines.append('| 忍者 | 槽 | 技能名 | 旧 CD | 新 CD |')
            lines.append('|---|---|---|---|---|')
            for nid, tail, nm, oc, nc, onm in changed[:200]:
                lines.append('| %s | %s | %s | %s s | %s s |' % (nid, tail, nm, skillgroup.sec(oc), skillgroup.sec(nc)))
        else:
            lines.append('（无变化）')
        if added:
            lines.append('')
            lines.append('## 新增 %d 项（前 60）' % len(added))
            for nid, tail, nm, cd in added[:60]:
                lines.append('- %s %s %s (%s s)' % (nid, tail, nm, skillgroup.sec(cd)))
        if removed:
            lines.append('')
            lines.append('## 移除 %d 项（前 60）' % len(removed))
            for nid, tail, nm, cd in removed[:60]:
                lines.append('- %s %s %s (%s s)' % (nid, tail, nm, skillgroup.sec(cd)))

    os.makedirs(REP_DIR, exist_ok=True)
    rp = os.path.join(REP_DIR, 'CD_CHANGES_%s.md' % time.strftime('%Y%m%d_%H%M%S'))
    open(rp, 'w', encoding='utf-8').write('\n'.join(lines) + '\n')
    print('[*] 报告已写：%s' % rp)

    if old is not None and changed:
        print('')
        print('== 变更明细（前 %d）==' % a.top)
        for nid, tail, nm, oc, nc, onm in changed[:a.top]:
            tag = '' if onm == nm else '  [名: %s -> %s]' % (onm, nm)
            print('  %s %s %-26s %s s -> %s s%s' % (nid, tail, str(nm), skillgroup.sec(oc), skillgroup.sec(nc), tag))
    return 0


if __name__ == '__main__':
    sys.exit(main())