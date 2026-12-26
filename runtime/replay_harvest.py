# -*- coding: utf-8 -*-
"""replay_harvest.py —— 自动拉取精彩战报回放并交给采集器录制。

流程：视觉识别精彩战报列表里的观看按钮与观看人数（hl_ocr），按阈值筛选人气条目，
点击观看 -> 等待 live_collect 自动录制整段回放 -> 播放结束回到段位赛 -> 重新打开列表，
按缩略图去重，继续下一条。状态写 models/replay_harvest.json 供控制台展示。
"""
from __future__ import annotations
import argparse, base64, io, json, os, sys, time, traceback
import numpy as np
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import ui_proc as UP
import ui_server as US
import hl_ocr as HLO

MODELS = os.path.join(ROOT, 'models')
TMP = os.path.join(ROOT, '.tmp')
STATUS_PATH = os.path.join(MODELS, 'replay_harvest.json')
STATE_PATH = os.path.join(MODELS, 'replay_harvest_state.json')
STOP_PATH = os.path.join(MODELS, 'replay_harvest.stop')
LOG_PATH = os.path.join(TMP, 'ui_harvest.log')
ADB = os.environ.get('NRT_ADB') or r'D:\leidian\LDPlayer14\adb.exe'
SERIAL = os.environ.get('NRT_SERIAL') or 'emulator-5554'
CREATE_NO_WINDOW = 0x08000000 if os.name == 'nt' else 0
W=2560; H=1440
MATCH_THR = 14.0
UI_TPL_PATH = os.path.join(HERE, 'harvest_ui_templates.npz')
UI_CROPS = {
    'home': (200, 1180, 2350, 1340),
    'rank': (0, 160, 260, 1120),
    'report': (60, 60, 760, 320),
}
_UI_TPL = None


def _ui_tpls():
    global _UI_TPL
    if _UI_TPL is None:
        d = np.load(UI_TPL_PATH)
        _UI_TPL = {k: d['f_' + k] for k in UI_CROPS}
    return _UI_TPL


def ui_feat(img, key):
    x0, y0, x1, y1 = UI_CROPS[key]
    a = img.crop((x0, y0, x1, y1)).convert('L').resize((96, 24), Image.BILINEAR)
    return np.asarray(a, dtype=np.float32) / 255.0

def log(msg):
    line = '[%s] %s' % (time.strftime('%H:%M:%S'), msg)
    print(line, flush=True)

def read_json(p, d=None):
    return UP.read_json(p, d)

def write_json(p, obj):
    for i in range(8):
        try:
            UP.atomic_write_json(p, obj)
            return
        except Exception:
            time.sleep(0.03 + i * 0.03)
    raise

def adb(args, timeout=15):
    import subprocess
    return subprocess.run([ADB, '-s', SERIAL] + list(args), capture_output=True, timeout=timeout,
                          creationflags=CREATE_NO_WINDOW)

def tap(x, y):
    adb(['shell', 'input', 'tap', str(int(x)), str(int(y))], timeout=12)

def swipe(x1, y1, x2, y2, ms=550):
    adb(['shell', 'input', 'swipe', str(x1), str(y1), str(x2), str(y2), str(ms)], timeout=12)

def screencap():
    import subprocess
    for attempt in range(3):
        try:
            r = subprocess.run([ADB, '-s', SERIAL, 'exec-out', 'screencap', '-p'],
                               capture_output=True, timeout=10, creationflags=CREATE_NO_WINDOW)
            if r.returncode == 0 and r.stdout[:8] == b'\x89PNG\r\n\x1a\n':
                return Image.open(io.BytesIO(r.stdout)).convert('RGB')
        except Exception as e:
            log('screencap error: %r' % (e,))
        time.sleep(0.5)
    # fallback: shell screencap + pull
    import subprocess, tempfile
    tmp_local = os.path.join(TMP, '_hl_harvest_cap.png')
    subprocess.run([ADB, '-s', SERIAL, 'shell', 'screencap', '-p', '/sdcard/_hl_harvest.png'], capture_output=True, timeout=12, creationflags=CREATE_NO_WINDOW)
    subprocess.run([ADB, '-s', SERIAL, 'pull', '/sdcard/_hl_harvest.png', tmp_local], capture_output=True, timeout=12, creationflags=CREATE_NO_WINDOW)
    return Image.open(tmp_local).convert('RGB')

def row_centers(img):
    a = np.asarray(img).astype(np.int16)
    h, w = a.shape[:2]
    x0, x1 = min(2050, w), min(2350, w)
    sub = a[:, x0:x1, :]
    m = ((sub[:, :, 0] > 180) & (sub[:, :, 1] > 90) & (sub[:, :, 1] < 210) &
         (sub[:, :, 2] < 100) & ((sub[:, :, 0] - sub[:, :, 2]) > 120))
    ys = np.where(m.sum(axis=1) > 30)[0]
    runs = []
    for y in ys:
        if not runs or y - runs[-1][1] > 5:
            runs.append([int(y), int(y)])
        else:
            runs[-1][1] = int(y)
    out = []
    for a0, b0 in runs:
        # 只接受完整按钮（74px 高）；上下被裁掉一半的条目跳过，避免缩略图错位/OCR 半截。
        if b0 - a0 < 60 or b0 - a0 > 100:
            continue
        out.append((a0 + b0) // 2)
    return out

def thumb_arr(img, cy):
    crop = img.crop((760, cy - 60, 2050, cy + 60)).convert('L').resize((64, 16), Image.LANCZOS)
    return np.asarray(crop, dtype=np.float32)

def decode_thumb(b64):
    return np.frombuffer(base64.b64decode(b64), dtype=np.uint8).astype(np.float32).reshape(16, 64)

def encode_thumb(arr):
    return base64.b64encode(np.clip(arr, 0, 255).astype(np.uint8).tobytes()).decode('ascii')

def load_state():
    st = read_json(STATE_PATH, {}) or {}
    if not isinstance(st, dict):
        st = {}
    st.setdefault('next_id', 1)
    st.setdefault('entries', [])
    return st

def save_state(st):
    write_json(STATE_PATH, st)

class Harvester:
    def __init__(self, args):
        self.args = args
        self.min_views = max(0, int(args.min_views))
        self.state = load_state()
        self.entries = self.state['entries']
        self.status = {
            'state': 'running', 'pid': os.getpid(), 'started': time.time(), 'updated': time.time(),
            'min_views': self.min_views, 'scanned': len(self.entries), 'done': 0,
            'eligible': 0, 'skipped_low': 0, 'harvested': 0, 'current': None,
            'last': '', 'log': [], 'max_items': int(args.max_items or 0),
        }
        self.last_msg = ''
        self.harvested = 0
        self._refresh_counts()
        self.write_status()

    def _refresh_counts(self):
        self.status['scanned'] = len(self.entries)
        self.status['done'] = sum(1 for e in self.entries if e.get('status') == 'done')
        self.status['eligible'] = sum(1 for e in self.entries if e.get('views') is not None and e.get('views') >= self.min_views)
        self.status['skipped_low'] = sum(1 for e in self.entries if e.get('status') == 'skipped_low')

    def msg(self, text):
        self.last_msg = text
        log(text)
        self.status['last'] = text
        self.status.setdefault('log', []).append({'t': time.strftime('%H:%M:%S'), 'msg': text})
        self.status['log'] = self.status['log'][-8:]
        self.status['updated'] = time.time()

    def write_status(self, state=None):
        if state is not None:
            self.status['state'] = state
        self._refresh_counts()
        self.status['updated'] = time.time()
        try:
            write_json(STATUS_PATH, self.status)
        except Exception as e:
            log('status write error: %r' % (e,))

    def stop_requested(self):
        return os.path.exists(STOP_PATH)

    def match_entry(self, arr):
        best = None
        bestd = 1e9
        for e in self.entries:
            t = e.get('thumb')
            if not t:
                continue
            try:
                d = float(np.mean(np.abs(arr - decode_thumb(t))))
            except Exception:
                continue
            if d < bestd:
                bestd = d
                best = e
        if best is not None and bestd <= MATCH_THR:
            return best, bestd
        return None, bestd

    def scan_screen(self, img):
        rgb = np.asarray(img)
        rows = []
        for cy in row_centers(img):
            views = HLO.read_count(rgb, cy)
            arr = thumb_arr(img, cy)
            ent, dist = self.match_entry(arr)
            now = time.time()
            if ent is None:
                ent = {'id': self.state.get('next_id', 1), 'thumb': encode_thumb(arr),
                       'views': views, 'status': 'seen', 'first': now, 'at': now}
                self.state['next_id'] = int(ent['id']) + 1
                self.entries.append(ent)
                self.msg('新条目 #%d 观看=%s' % (ent['id'], views))
            else:
                if views is not None:
                    ent['views'] = views
                ent['at'] = now
            if views is not None:
                if ent.get('status') != 'done':
                    if views < self.min_views:
                        ent['status'] = 'skipped_low'
                    elif ent.get('status') == 'skipped_low':
                        ent['status'] = 'seen'
            rows.append({'cy': cy, 'views': (views if views is not None else ent.get('views')),
                         'arr': arr, 'entry': ent, 'dist': dist})
        save_state(self.state)
        return rows

    def is_list(self, img):
        return len(row_centers(img)) >= 2

    def is_end_screen(self, img):
        # 回放结束的“胜利/失败”结算画面：中部大面积暗底 + 大号金色/亮色字；菜单/列表 dark < 0.16
        arr = np.asarray(img)
        reg = arr[400:1100, 700:1860, :].astype('int32')
        dark = float((reg.max(axis=2) < 60).mean())
        return dark > 0.20

    def dismiss_popup(self, img):
        """拒绝“团队挑战邀请”等弹窗：弹窗左侧蓝色“拒绝”按钮位置固定 (~1042,821)。"""
        for _ in range(3):
            arr = np.asarray(img).astype(np.int16)
            reg = arr[720:880, 900:1250, :]
            ob = arr[700:860, 1250:1750, :]
            blue = float(((reg[:, :, 2] > 150) & (reg[:, :, 0] < 120) & (reg[:, :, 1] > 100)).mean())
            orange = float(((ob[:, :, 0] > 180) & (ob[:, :, 1] > 90) & (ob[:, :, 1] < 220) &
                             (ob[:, :, 2] < 120) & ((ob[:, :, 0] - ob[:, :, 2]) > 90)).mean())
            # 必须同时看到蓝色「拒绝」和橙色「接受」；否则主界面/段位赛页的蓝色会被误判成弹窗
            if blue < 0.06 or orange < 0.05:
                break
            log('检测到邀请弹窗，点拒绝 (blue=%.2f)' % blue)
            tap(1042, 821)
            time.sleep(1.2)
            img = screencap()
        return img

    def screen_kind(self, img):
        if self.is_list(img):
            return 'list'
        try:
            tpl = _ui_tpls()
            ds = {k: float(np.mean(np.abs(ui_feat(img, k) - tpl[k]))) for k in UI_CROPS}
            k = min(ds, key=ds.get)
            if ds[k] < 0.10:
                return k
        except Exception as e:
            log('screen_kind template error: %r' % (e,))
        # 注意：不要把“暗色画面”当结算页——选人/禁用/战斗暗场都会被 is_end_screen 判 True，
        # 在 ensure_list 里盲点会误触真实对战界面。结算页由 watch() 在录制结束后专门处理。
        return 'unknown'

    def open_list(self, tries=4):
        img = self.dismiss_popup(screencap())
        for k in range(max(4, tries * 3)):
            if self.stop_requested():
                return None
            if self.is_list(img):
                return img
            kind = self.screen_kind(img)
            if kind == 'home':
                tap(930, 1238); time.sleep(1.3)
            elif kind == 'rank':
                tap(217, 825); time.sleep(1.2)
            elif kind == 'report':
                tap(278, 952); time.sleep(1.6)
            else:
                # 禁用忍者选择/匹配等待/好友切磋/充值等未知界面：绝不盲点，避免误入真实对战
                self.msg('当前界面无法识别（非列表/段位赛/决斗场主页/结算页），停止导航')
                return None
            img = self.dismiss_popup(screencap())
        return img if self.is_list(img) else None

    def refresh_list(self):
        """已经在精彩战报列表时，点右上角红 X 关闭再重进，强制刷新列表内容。"""
        img = screencap()
        if self.is_list(img):
            tap(2375, 184)
            time.sleep(1.2)
        return self.open_list()

    def ensure_list(self):
        """无论当前在结算页/段位赛/主界面/弹窗，都持续恢复到精彩战报列表；只有人工停止才返回 None。"""
        while not self.stop_requested():
            try:
                img = self.dismiss_popup(screencap())
                kind = self.screen_kind(img)
                if kind == 'list':
                    return img
                if kind in ('home', 'rank', 'report'):
                    img = self.open_list(tries=1)
                    if img is not None:
                        return img
                else:
                    self.msg('当前界面无法识别（可能是结算/对战/选人界面），等待人工点回列表，不盲点')
            except Exception as e:
                log('ensure_list error: %r' % (e,))
            self.msg('未回到精彩战报列表，5 秒后重试（人工停止才退出）')
            for _ in range(5):
                if self.stop_requested():
                    return None
                time.sleep(1.0)
        return None

    def find_candidate(self, img=None):
        max_scrolls = int(self.args.max_scrolls or 60)
        img = img or self.open_list()
        if img is None:
            return None, None
        img = self.scroll_to_top(img)
        prev_sigs = None
        best = None
        best_step = None
        for step in range(max_scrolls):
            if self.stop_requested():
                return None, None
            rows = self.scan_screen(img)
            if not rows:
                self.write_status()
                time.sleep(0.8)
                img = self.dismiss_popup(screencap())
                continue
            cands = []
            for r in rows:
                e = r['entry']
                if e.get('status') == 'done':
                    continue
                v = r['views']
                if v is None or v < self.min_views:
                    continue
                cands.append(r)
            if cands:
                cands.sort(key=lambda r: -(r['views'] or 0))
                if best is None or (cands[0]['views'] or 0) > (best['views'] or 0):
                    best, best_step = cands[0], step
            cur_sigs = [r['arr'].tobytes() for r in rows]
            if prev_sigs is not None:
                # 如果滚屏前后所有行都互相匹配，说明到底了
                if len(cur_sigs) == len(prev_sigs):
                    same = True
                    for a in cur_sigs:
                        if not any(float(np.mean(np.abs(np.frombuffer(a, dtype=np.float32) - np.frombuffer(b, dtype=np.float32)))) <= MATCH_THR for b in prev_sigs):
                            same = False
                            break
                    if same:
                        self.msg('滚动到底（全程最高观看=%s）' % ((best or {}).get('views')))
                        break
            prev_sigs = cur_sigs
            swipe(1280, 1150, 1280, 450, 550)
            time.sleep(1.3)
            img = screencap()
            self.write_status()
        if best is None:
            self.msg('达到最大滚动次数')
            return None, img
        # 扫描可能已经滚到底部；回到目标所在的屏幕再点击，保证 cy 坐标正确
        self.msg('选中观看数最高条目 #%s（观看=%s，第 %d 屏）' % (best['entry'].get('id'), best.get('views'), int(best_step or 0) + 1))
        if best_step:
            img = self.scroll_to_top(screencap())
            for _ in range(best_step):
                swipe(1280, 1150, 1280, 450, 550)
                time.sleep(1.3)
                img = screencap()
            rows = self.scan_screen(img)
            for r in rows:
                if r['entry'].get('id') == best['entry'].get('id'):
                    return r, img
            # 若列表在滚动期间刷新，退回当前屏再找一次
            for r in rows:
                if (r.get('views') or 0) >= self.min_views and r['entry'].get('status') != 'done':
                    self.msg('目标已刷新，改选当前屏条目 #%s' % r['entry'].get('id'))
                    return r, img
            return None, img
        return best, img

    def watch(self, row):
        ent = row['entry']
        cy = row['cy']
        try:
            img0 = self.dismiss_popup(screencap())
            if not self.is_list(img0):
                self.msg('点击前不在精彩战报列表，跳过该条目')
                return 'nostart'
        except Exception as e:
            log('watch precheck error: %r' % (e,))
        before = read_json(os.path.join(MODELS, 'live_status.json'), {}) or {}
        before_sess = before.get('session')
        self.status['current'] = {'id': ent.get('id'), 'views': row.get('views'), 'stage': 'click', 'session': None}
        self.msg('观看条目 #%d（观看数 %s）' % (ent.get('id'), row.get('views')))
        self.write_status()
        tap(2200, cy)
        session = None
        saw_rec = False
        t0 = time.time()
        while time.time() - t0 < 30:
            ls = read_json(os.path.join(MODELS, 'live_status.json'), {}) or {}
            sess = ls.get('session')
            if ls.get('recording') and sess and sess != before_sess:
                session = sess
                saw_rec = True
                break
            time.sleep(0.5)
        if not saw_rec:
            self.msg('条目 #%d 未检测到回放录制开始' % ent.get('id'))
            self.status['current'] = None
            self.write_status()
            return 'nostart'
        ent['session'] = session
        self.status['current'] = {'id': ent.get('id'), 'views': row.get('views'), 'stage': 'watching', 'session': session}
        self.msg('回放录制开始 %s（条目 #%d）' % (session, ent.get('id')))
        self.write_status()
        t0 = time.time()
        finished = False
        stop_logged = False
        last_screen_check = 0.0
        while time.time() - t0 < 900:
            ls = read_json(os.path.join(MODELS, 'live_status.json'), {}) or {}
            lc = ls.get('last_closed') or {}
            if ls.get('state') == 'idle' and lc.get('file') == session:
                finished = True
                break
            # 回放结束会停在“胜利/失败”结算页，采集器不会自动停；
            # 每 2 秒看一次画面，检测到结算页就点一下屏幕退回菜单，让采集器自然收尾。
            now = time.time()
            idle_like = (ls.get('state') in ('idle', 'idle_frozen')) or ((ls.get('last_row_age') or 0) > 3.0)
            if now - last_screen_check >= 2.0 and idle_like:
                last_screen_check = now
                try:
                    img = screencap()
                    if not self.is_list(img) and self.is_end_screen(img):
                        self.msg('检测到结算画面，点一下屏幕退出结算')
                        tap(1280, 900)
                        time.sleep(1.5)
                except Exception as e:
                    log('检查结算画面失败：%r' % (e,))
            if self.stop_requested():
                if not stop_logged:
                    self.msg('收到停止请求，退出当前回放…')
                    stop_logged = True
                try:
                    tap(2453, 108)
                    time.sleep(1.2)
                    tap(1036, 899)
                    time.sleep(1.2)
                except Exception as e:
                    log('停止时退出回放失败：%r' % (e,))
                self.status['current'] = None
                self.write_status()
                return 'stop'
            time.sleep(0.8)
        if not finished:
            raise RuntimeError('等待回放 %s 结束超时' % session)
        ent['status'] = 'done'
        ent['at'] = time.time()
        ent['watched_at'] = time.strftime('%Y-%m-%d %H:%M:%S')
        save_state(self.state)
        self.harvested += 1
        self.status['harvested'] = self.harvested
        self.status['current'] = None
        self.msg('条目 #%d 录制完成：%s' % (ent.get('id'), session))
        self.write_status()
        # 回放结束会停在“胜利/失败”结算页（需要点一下才回决斗场菜单）
        try:
            time.sleep(1.0)
            img = screencap()
            if not self.is_list(img) and self.is_end_screen(img):
                tap(1280, 900)
                time.sleep(2.0)
        except Exception as e:
            log('跳过结算页失败：%r' % (e,))
        time.sleep(1.0)
        return 'ok'

    def scroll_to_top(self, img, max_swipes=12):
        """把精彩战报列表拉回最上方：列表重开后保留原滚动位置，不先回顶会漏掉顶部高人气条目。"""
        prev = None
        for _ in range(max_swipes):
            if self.stop_requested():
                return img
            small = np.asarray(img.crop((300, 260, 2300, 1200)).convert('L').resize((160, 64)), dtype=np.float32)
            if prev is not None and float(np.mean(np.abs(small - prev))) < 1.8:
                return img
            prev = small
            swipe(1280, 520, 1280, 1180, 450)
            time.sleep(1.0)
            img = screencap()
        return img

    def run(self):
        if self.args.dry_run:
            img = self.open_list()
            if img is None:
                self.msg('未找到精彩战报列表')
                return 2
            cnt = 0
            for step in range(int(self.args.max_scrolls or 60)):
                rows = self.scan_screen(img)
                if rows:
                    cnt += len(rows)
                    for r in rows:
                        self.msg('DRY 行 y=%d 条目#%s 观看=%s 状态=%s' % (r['cy'], r['entry'].get('id'), r['views'], r['entry'].get('status')))
                prev = [r['arr'] for r in rows]
                swipe(1280, 1150, 1280, 450, 550)
                time.sleep(1.3)
                img = screencap()
                rows2 = self.scan_screen(img)
                if rows2 and prev and all(min(float(np.mean(np.abs(r['arr'] - p))) for p in prev) <= MATCH_THR for r in rows2):
                    self.msg('DRY 滚动到底')
                    break
            self.msg('DRY 扫描完成：共 %d 行，符合人数 %d' % (cnt, sum(1 for e in self.entries if (e.get('views') or 0) >= self.min_views)))
            return 0
        img = self.ensure_list()
        if img is None:
            self.msg('收到停止请求')
            return 0
        last_ensure = time.time()
        while True:
            if self.stop_requested():
                self.msg('收到停止请求')
                return 0
            if self.args.max_items and self.harvested >= self.args.max_items:
                self.msg('达到本次上限 %d 条，收工' % self.args.max_items)
                return 0
            try:
                if time.time() - last_ensure >= 15:
                    last_ensure = time.time()
                    try:
                        rc = US.ensure_collector()
                        if rc.get('pid') and not rc.get('already'):
                            self.msg('采集器已重新启动 pid=%s' % rc.get('pid'))
                    except Exception as e:
                        log('ensure_collector error: %r' % (e,))
                img = self.ensure_list()
                if img is None:
                    if self.stop_requested():
                        self.msg('收到停止请求')
                        return 0
                    continue
                row, img = self.find_candidate(img)
                if row is None:
                    if self.stop_requested():
                        self.msg('收到停止请求')
                        return 0
                    self.msg('列表暂无符合条件的新条目；等待 20 秒后刷新重试（人工点击停止才结束）')
                    for _ in range(20):
                        if self.stop_requested():
                            self.msg('收到停止请求')
                            return 0
                        time.sleep(1.0)
                    try:
                        img = self.refresh_list()
                    except Exception as e:
                        log('refresh_list error: %r' % (e,))
                        img = None
                    if img is None:
                        self.msg('刷新列表失败，15 秒后重试')
                        for _ in range(15):
                            if self.stop_requested():
                                self.msg('收到停止请求')
                                return 0
                            time.sleep(1.0)
                    continue
                res = self.watch(row)
                if res == 'stop':
                    self.msg('收到停止请求')
                    return 0
                if res == 'ok':
                    img = self.ensure_list()
                else:
                    e = row['entry']
                    e['fails'] = int(e.get('fails', 0)) + 1
                    if e['fails'] >= 2:
                        e['status'] = 'error'
                    save_state(self.state)
                    img = self.ensure_list()
            except Exception as e:
                log('主循环异常: %r' % (e,))
                traceback.print_exc()
                self.msg('采集循环异常，5 秒后自动恢复：%s' % e)
                self.status['state'] = 'running'
                self.write_status()
                for _ in range(5):
                    if self.stop_requested():
                        self.msg('收到停止请求')
                        return 0
                    time.sleep(1.0)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--min-views', type=int, default=30)
    ap.add_argument('--max-items', type=int, default=0)
    ap.add_argument('--max-scrolls', type=int, default=60)
    ap.add_argument('--dry-run', action='store_true')
    a = ap.parse_args()
    os.makedirs(TMP, exist_ok=True)
    try:
        os.remove(STOP_PATH)
    except OSError:
        pass
    hv = Harvester(a)
    started_collector = False
    rc = 0
    try:
        r = US.ensure_collector()
        started_collector = not bool(r.get('already'))
        hv.msg('采集器：%s' % r.get('msg'))
        rc = hv.run()
        hv.write_status('done' if rc == 0 else 'error')
    except Exception as e:
        log('ERROR: %r' % (e,))
        traceback.print_exc()
        hv.msg('错误：%s' % e)
        hv.write_status('error')
        rc = 1
    finally:
        try:
            if os.path.exists(STOP_PATH):
                os.remove(STOP_PATH)
        except OSError:
            pass
        if started_collector:
            try:
                US.stop_collector(wait_s=6.0)
                hv.msg('已停止由本脚本启动的采集器')
            except Exception as e:
                log('stop_collector error: %r' % (e,))
        return rc

if __name__ == '__main__':
    sys.exit(main())
