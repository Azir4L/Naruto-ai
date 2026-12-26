# -*- coding: utf-8 -*-
"""离线技能 CD 表（免内存、免 UI、免重放）。

数据来源：设备 `/sdcard/Android/data/com.tencent.KiHan/files/<ver>/StreamConfig/skillgroup.bytes`
（1.80.80.8 版 13,301,790 B）。容器 = `<I 段长>` + 段 protobuf（索引）+ 记录流（protobuf）。
记录 key = `f1 wt=0` = 9 位技能 iid；CD 在 `f13 -> repeated f1 -> block -> f30`（帧，30 fps）。
解析器在 runtime/skillgroup.py；游戏更新后用 scripts/cd_refresh.py 重跑并自动比对差异。

iid 结构：忍者id(5 位) + 槽位(2 位) + 变体(2 位)，例 90464 02 01。
"""
import json, os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PATH = os.path.join(ROOT, 'models', 'skillgroup_cd.json')
ULT_PATH = os.path.join(ROOT, 'models', 'ult_skills.json')
FPS = 30.0

# 槽位尾号 -> 槽位名。**02/03 已核实并互换**（2026-12-11，用户 m15990 三条数值全对）：
#   0301 = 一技能（90464 炎凰燎云破 360 帧 = 12.0 s）
#   0201 = 二技能（90464 天守御劫 30 帧 = 1.0 s 基础值；白面具 90081 神威 360 帧 = 12.0 s 用户已确认）
#   0401 = 三技能（90464 惊蛰破阵曲 360 帧 = 12.0 s 用户已确认）
SLOT_NAME = {
    '0101': 'attack', '0201': 'skill2', '0301': 'skill1', '0401': 'skill3',
    '0501': 'scroll', '0601': 'summon', '0801': 'extra', '0901': 'sub',
    '1001': 'combo1', '6401': 'pvp_variant',
}

# 名称归一化：json 里存的是 dump 时的槽位名，调用方可能用另一套名（旧 skillA/skillB、
# 或 extra/extra1）。比较前两边都过一遍 _norm，避免「extra 查不到 extra1」这种哑火。
_ALIAS = {'extra1': 'extra', 'skillA': 'skill2', 'skillB': 'skill1', 'skillC': 'skill3'}


def _norm(s):
    return _ALIAS.get(s, s)


_DB = None
_ULT = None


def load(path=None):
    """载入并缓存全表。返回 {忍者id: {尾号: {name, slot, cd_frames, cd_sec, nblocks}}}。"""
    global _DB
    if _DB is not None and path is None:
        return _DB
    p = path or PATH
    with open(p, 'r', encoding='utf-8') as f:
        d = json.load(f)
    # skillgroup.py 导出的文件顶层带 _meta（版本/哈希/解析时间），不是忍者条目，必须剔掉
    d.pop('_meta', None)
    if path is None:
        _DB = d
    return d


def meta(path=None):
    """读表里的 _meta（源文件 sha256 / 字节数 / 解析时间）。没有则返回 {}。"""
    p = path or PATH
    with open(p, 'r', encoding='utf-8') as f:
        d = json.load(f)
    return d.get('_meta', {})


def ninjas():
    """全部忍者 id（字符串，5 位）。"""
    return sorted(load().keys())


def for_ninja(nid):
    """某忍者的全部技能位。nid 接受 int 或 str。"""
    return load().get(str(nid), {})


def _find(nid, slot):
    d = for_ninja(nid)
    s = _norm(str(slot))
    for k, v in d.items():
        if k == str(slot) or _norm(k) == s or _norm(v.get('slot')) == s:
            return v
    return None


def cd_frames(nid, slot):
    """CD 帧数（int）或 None。None 的两种含义：配置未写 CD，或该忍者没这个槽。"""
    e = _find(nid, slot)
    return None if e is None else e.get('cd_frames')


def cd_seconds(nid, slot):
    """CD 秒数（float）或 None。"""
    f = cd_frames(nid, slot)
    return None if f is None else round(f / FPS, 3)


def skill(nid, slot):
    """整条记录 {name, slot, cd_frames, cd_sec, nblocks} 或 None。"""
    return _find(nid, slot)


def remaining(nid, slot, frames_since_trigger):
    """距下次就绪还剩多少帧。无 CD 返回 0，查不到返回 None。"""
    f = cd_frames(nid, slot)
    if f is None:
        return None
    return max(0, int(f) - int(frames_since_trigger))


def ult_skills():
    """人工确认过的「奥义槽」表 {忍者id: [槽位名或尾号]}。"""
    global _ULT
    if _ULT is not None:
        return _ULT
    if not os.path.exists(ULT_PATH):
        _ULT = {}
        return _ULT
    try:
        with open(ULT_PATH, encoding='utf-8') as f:
            d = json.load(f)
        d.pop('_note', None)
        _ULT = {k: list(v) for k, v in d.items()}
    except Exception:
        _ULT = {}
    return _ULT


def is_ult(nid, slot):
    """该技能是不是奥义。只认人工确认表；未确认一律 False（别按槽位名瞎猜）。

    奥义的两个特征（用户 2026-12-11 确认，90081 白面具三技能=通灵之术·外道魔像）：
      ① 配置里没有 CD（cd_frames=None）；② 要满 4 个奥义点才能放。
    但「skill3 = 奥义」不是普遍规律 —— 90464 侠隐佐助的三技能是有 12 s CD 的普通技能。
    所以只能逐忍者确认，确认一个写一个进 models/ult_skills.json。
    """
    lst = ult_skills().get(str(nid))
    if not lst:
        return False
    # 调用方可能传尾号（0401）也可能传槽名（skill3），先解析成一对等价写法再比
    cands = {str(slot), _norm(str(slot))}
    e = _find(nid, slot)
    if e is not None:
        if e.get('slot'):
            cands.add(_norm(str(e['slot'])))
        for k, v in for_ninja(nid).items():
            if v is e:
                cands.add(k)
                cands.add(_norm(k))
    return any(_norm(str(x)) in cands or str(x) in cands for x in lst)


def find_by_name(keyword, limit=200):
    """按技能名搜索（返回 (忍者id, 尾号, 记录)）。"""
    out = []
    for nid, slots in load().items():
        for tail, e in slots.items():
            if keyword and keyword in (e.get('name') or ''):
                out.append((nid, tail, e))
                if len(out) >= limit:
                    return out
    return out


def summary():
    d = load()
    n_entries = sum(len(v) for v in d.values())
    n_cd = sum(1 for v in d.values() for e in v.values() if e.get('cd_frames') is not None)
    return {'ninjas': len(d), 'entries': n_entries, 'with_cd': n_cd, 'fps': FPS,
            'meta': meta()}


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument('--summary', action='store_true')
    ap.add_argument('--ninja')
    ap.add_argument('--find')
    a = ap.parse_args()
    if a.summary:
        print(summary()); return
    if a.find:
        for nid, tail, e in find_by_name(a.find):
            print('%s %s %-28s %s s' % (nid, tail, e.get('name'), e.get('cd_sec'))); return
    if a.ninja:
        for tail, e in sorted(for_ninja(a.ninja).items()):
            ult = ' ULT' if is_ult(a.ninja, tail) else ''
            print('%s %-10s %-28s %s s%s' % (tail, str(e.get('slot')), str(e.get('name')), e.get('cd_sec'), ult))
        return
    print(summary())


if __name__ == '__main__':
    main()