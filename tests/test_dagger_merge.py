# -*- coding: utf-8 -*-
"""回归：dagger_merge 把 AI 每拍动作与侧车真人 act 事件按拍对齐（人先动手优先、再找后继动作）。"""
import os, sys, json, tempfile, shutil
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_ROOT, 'scripts')); sys.path.insert(0, os.path.join(_ROOT, 'runtime'))
import dagger_merge as DM

def test_join_prefers_human_first():
    evs = [{'k':'act','t':0.02,'act':9,'long':False,'dur':0.2},{'k':'act','t':0.30,'act':10,'long':True,'dur':0.6}]
    adv = [{'row_t':0.05,'ai_action':9,'row_i':1},{'row_t':0.25,'ai_action':8,'row_i':2}]
    j = DM.join_session(adv, evs, 0.45, 0.10)
    # row_t=0.05: 人先按(0.02 在 0.10s 前置窗内)优先取它；row_t=0.25: 前置窗内无事件，取后继 0.30 的 act10
    assert j[0]['human_action']==9 and j[0]['dt_ms']==-30.0, j
    assert j[1]['human_action']==10 and j[1]['dt_ms']==50.0 and j[1]['human_long'], j
def test_post_window_when_no_pre():
    evs = [{'k':'act','t':0.30,'act':10,'long':True,'dur':0.6}]
    adv = [{'row_t':0.05,'ai_action':9,'row_i':1}]
    j = DM.join_session(adv, evs, 0.45, 0.10)
    assert j[0]['human_action']==10 and j[0]['human_long'] and j[0]['dt_ms']==250.0, j
def test_no_human_action():
    evs = [{'k':'act','t':0.0,'act':9,'long':False,'dur':0.1}]
    adv = [{'row_t':1.0,'ai_action':9,'row_i':3}]
    j = DM.join_session(adv, evs, 0.45, 0.10)
    assert j[0] is None
def test_merge_agree_and_disagree():
    d = tempfile.mkdtemp(prefix='dgm_')
    ip = os.path.join(d,'live-test.input.jsonl')
    with open(ip,'w',encoding='utf-8') as f:
        f.write(json.dumps({'_input_meta':'live-input-1'})+'\n')
        f.write(json.dumps({'t':0.2,'k':'act','act':9,'dur':0.3,'long':False,'note':'key:J'})+'\n')
        f.write(json.dumps({'t':0.8,'k':'act','act':10,'dur':0.6,'long':True,'note':'key:U'})+'\n')
    ap = os.path.join(d,'adv.jsonl')
    with open(ap,'w',encoding='utf-8') as f:
        f.write(json.dumps({'session':os.path.join(d,'live-test.jsonl'),'rd':1,'row_i':1,'row_t':0.22,'ai_action':9})+'\n')
        f.write(json.dumps({'session':os.path.join(d,'live-test.jsonl'),'rd':1,'row_i':2,'row_t':0.85,'ai_action':8})+'\n')
        f.write(json.dumps({'session':os.path.join(d,'live-test.jsonl'),'rd':1,'row_i':3,'row_t':5.0,'ai_action':8})+'\n')
    merged, stats, per = DM.merge(ap, live_dir=d, window_s=0.45, window_pre_s=0.10)
    assert len(merged)==2, (len(merged), stats)
    assert merged[0]['agree'] and merged[0]['human_action']==9
    assert (not merged[1]['agree']) and merged[1]['human_action']==10 and merged[1]['human_long']
    assert stats['no_human_action']==1
    shutil.rmtree(d, ignore_errors=True)

if __name__ == '__main__':
    test_join_prefers_human_first(); test_post_window_when_no_pre(); test_no_human_action(); test_merge_agree_and_disagree()
    print('[PASS] dagger_merge')
