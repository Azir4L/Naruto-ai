# -*- coding: utf-8 -*-
'''calib_key.py v2 -- 键盘/鼠标事件采集（Windows 低级钩子，事件驱动，不轮询）

v1 用 GetAsyncKeyState 轮询（实测 401 Hz）。理论上 8 ms 短按漏 1%，2 ms 短按漏更多。
v2 改成 WH_KEYBOARD_LL / WH_MOUSE_LL 钩子：每个 down/up 由系统回调，零漏检，
时间戳用 perf_counter（亚微秒分辨率），CPU 占用接近 0。

用法:
  py -u scripts/calib_key.py                  -> .tmp/keys_<时间>.csv
  py -u scripts/calib_key.py --out X.csv
  py -u scripts/calib_key.py --bench          -> 自测（合成按键，验证零漏检）

按键: F8 = 分段标记,  F9 = 停止保存
CSV:  # START <epoch> / # ISO <本地时间> / # t_sec<TAB>key<TAB>down<TAB>x<TAB>y
'''
import os, sys, time, ctypes, argparse
from ctypes import wintypes

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
user32 = ctypes.WinDLL('user32', use_last_error=True)
kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)

WH_KEYBOARD_LL = 13
WH_MOUSE_LL = 14
WM_APP = 0x8000

class POINT(ctypes.Structure):
    _fields_ = [('x', wintypes.LONG), ('y', wintypes.LONG)]

class MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [('pt', POINT), ('mouseData', wintypes.DWORD), ('flags', wintypes.DWORD),
                ('time', wintypes.DWORD), ('dwExtraInfo', ctypes.c_void_p)]

class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [('vkCode', wintypes.DWORD), ('scanCode', wintypes.DWORD),
                ('flags', wintypes.DWORD), ('time', wintypes.DWORD), ('dwExtraInfo', ctypes.c_void_p)]

HOOKPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)

# 全部显式声明 argtypes/restype：否则 LPARAM 被按 c_int 转换，负值会 OverflowError
user32.CallNextHookEx.argtypes = [ctypes.c_void_p, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
user32.CallNextHookEx.restype = ctypes.c_ssize_t
user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, ctypes.c_void_p, wintypes.DWORD]
user32.SetWindowsHookExW.restype = ctypes.c_void_p
user32.UnhookWindowsHookEx.argtypes = [ctypes.c_void_p]
user32.GetCursorPos.argtypes = [ctypes.POINTER(POINT)]
user32.GetCursorPos.restype = wintypes.BOOL
user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), ctypes.c_void_p, wintypes.UINT, wintypes.UINT]
user32.GetMessageW.restype = ctypes.c_int
user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
user32.DispatchMessageW.restype = ctypes.c_ssize_t
user32.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.PostThreadMessageW.restype = wintypes.BOOL
user32.keybd_event.argtypes = [wintypes.BYTE, wintypes.BYTE, wintypes.DWORD, ctypes.c_void_p]
user32.keybd_event.restype = None

NAMES = {}
for c in range(0x30, 0x3A):
    NAMES[c] = chr(c)
for c in range(0x41, 0x5B):
    NAMES[c] = chr(c)
for i in range(1, 13):
    NAMES[0x6F + i] = 'F%d' % i
NAMES.update({
    0x20: 'SPACE', 0x08: 'BACKSPACE', 0x09: 'TAB', 0x0D: 'ENTER', 0x1B: 'ESC',
    0x10: 'SHIFT', 0x11: 'CTRL', 0x12: 'ALT', 0x14: 'CAPS',
    0x25: 'LEFT', 0x26: 'UP', 0x27: 'RIGHT', 0x28: 'DOWN',
    0x2D: 'INSERT', 0x2E: 'DELETE', 0x24: 'HOME', 0x23: 'END',
    0x21: 'PAGEUP', 0x22: 'PAGEDOWN',
    0xC0: 'BACKTICK', 0xBD: 'MINUS', 0xBB: 'EQUAL', 0xDB: 'LBRACKET',
    0xDD: 'RBRACKET', 0xDC: 'BACKSLASH', 0xBA: 'SEMI', 0xDE: 'QUOTE',
    0xBC: 'COMMA', 0xBE: 'PERIOD', 0xBF: 'SLASH',
    0x60: 'NUM0', 0x61: 'NUM1', 0x62: 'NUM2', 0x63: 'NUM3', 0x64: 'NUM4',
    0x65: 'NUM5', 0x66: 'NUM6', 0x67: 'NUM7', 0x68: 'NUM8', 0x69: 'NUM9',
    0x6A: 'NUMMUL', 0x6B: 'NUMADD', 0x6D: 'NUMSUB', 0x6E: 'NUMDEC', 0x6F: 'NUMDIV',
})

VK_F8 = 0x77
VK_F9 = 0x78


class Rec(object):
    def __init__(self, path):
        self.path = path
        self.buf = []
        self.n_down = 0
        self.n_ev = 0
        self.t0 = time.perf_counter()
        self.e0 = time.time() - self.t0
        self.last_flush = self.t0
        self.last_hb = self.t0
        self.quiet = False
        self.nsplit = 0
        self.f = open(path, 'w', encoding='utf-8', newline='')
        self.f.write('# START %.3f' % self.e0)
        self.f.write('# ISO ' + time.strftime('%Y-%m-%d %H:%M:%S', time.localtime()) + chr(10))
        self.f.write('# t_sec' + chr(9) + 'key' + chr(9) + 'down' + chr(9) + 'x' + chr(9) + 'y' + chr(10))
        self.f.flush()

    def add(self, tpc, key, down, x, y):
        self.n_ev += 1
        if down:
            self.n_down += 1
        self.buf.append('%.4f' % (tpc - self.t0) + chr(9) + key + chr(9) + ('1' if down else '0') + chr(9) + str(x) + chr(9) + str(y))
        now = time.perf_counter()
        if len(self.buf) >= 16 or (now - self.last_flush) > 0.25:
            self.flush(now)

    def flush(self, now=None):
        if self.buf:
            self.f.write(chr(10).join(self.buf) + chr(10))
            self.buf = []
        self.f.flush()
        now = now or time.perf_counter()
        self.last_flush = now
        if not self.quiet and (now - self.last_hb) > 3.0:
            self.last_hb = now
            print('[hb] %.1fs  事件 %d  按下 %d' % (now - self.t0, self.n_ev, self.n_down))

    def split(self, why, tpc):
        self.nsplit += 1
        self.flush()
        self.f.write('# SPLIT %d  t=%.4f  abs=%.3f  %s' % (self.nsplit, tpc - self.t0, self.e0 + tpc - self.t0, why) + chr(10))
        self.f.flush()
        if not self.quiet:
            print('[split] 第 %d 个分段标记 @ %.2fs' % (self.nsplit, tpc - self.t0))

    def close(self):
        self.flush()
        try:
            self.f.close()
        except Exception:
            pass


def install(rec, on_quit):
    def kb_proc(nCode, wParam, lParam):
        if nCode >= 0:
            kb = ctypes.cast(lParam, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
            vk = int(kb.vkCode)
            down = wParam in (0x100, 0x104)
            up = wParam in (0x101, 0x105)
            if down or up:
                p = POINT()
                user32.GetCursorPos(ctypes.byref(p))
                nm = NAMES.get(vk, 'VK_%02X' % vk)
                tpc = time.perf_counter()
                if vk == VK_F8 and down:
                    rec.split('F8', tpc)
                elif vk == VK_F9 and down:
                    rec.add(tpc, nm, 1, p.x, p.y)
                    rec.flush()
                    on_quit('F9')
                    return user32.CallNextHookEx(None, nCode, wParam, lParam)
                else:
                    rec.add(tpc, nm, 1 if down else 0, p.x, p.y)
        return user32.CallNextHookEx(None, nCode, wParam, lParam)

    MSG_MAP = {0x201: 'MOUSE_L', 0x202: 'MOUSE_L', 0x204: 'MOUSE_R', 0x205: 'MOUSE_R',
               0x207: 'MOUSE_M', 0x208: 'MOUSE_M'}

    def ms_proc(nCode, wParam, lParam):
        if nCode >= 0 and wParam in MSG_MAP:
            ms = ctypes.cast(lParam, ctypes.POINTER(MSLLHOOKSTRUCT)).contents
            down = wParam in (0x201, 0x204, 0x207)
            rec.add(time.perf_counter(), MSG_MAP[wParam], 1 if down else 0, int(ms.pt.x), int(ms.pt.y))
        return user32.CallNextHookEx(None, nCode, wParam, lParam)

    kp = HOOKPROC(kb_proc)
    mp = HOOKPROC(ms_proc)
    hk = user32.SetWindowsHookExW(WH_KEYBOARD_LL, kp, None, 0)
    hm = user32.SetWindowsHookExW(WH_MOUSE_LL, mp, None, 0)
    if not hk or not hm:
        raise OSError('SetWindowsHookEx 失败 err=%d' % ctypes.get_last_error())
    return hk, hm, kp, mp


def pump(tid_holder, stop_flag):
    msg = wintypes.MSG()
    while True:
        r = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
        if r == 0 or r == -1:
            break
        if msg.message == WM_APP + 1 or msg.message == 0x12:
            break
        user32.TranslateMessage(ctypes.byref(msg))
        user32.DispatchMessageW(ctypes.byref(msg))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', default='')
    ap.add_argument('--quiet', action='store_true')
    ap.add_argument('--bench', action='store_true')
    ap.add_argument('--dur', type=int, default=0)
    a = ap.parse_args()

    if a.bench:
        return bench()

    out = a.out or os.path.join(ROOT, '.tmp', 'keys_' + time.strftime('%Y%m%d_%H%M%S') + '.csv')
    if not os.path.isabs(out):
        out = os.path.join(ROOT, out)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    rec = Rec(out)
    rec.quiet = a.quiet
    tid = kernel32.GetCurrentThreadId()
    done = {'v': False}

    def on_quit(why):
        done['v'] = True
        user32.PostThreadMessageW(tid, WM_APP + 1, 0, 0)

    hk = install(rec, on_quit)
    print('[ready] 钩子已装（键盘 + 鼠标）。')
    print('        F8 = 打一个分段标记；F9 = 停止并保存。')
    print('[out] ' + out)
    pump([tid], done)
    rec.close()
    print('[OK] 采集结束：事件 %d 条；按下 %d 次；分段 %d 个；文件 %s' % (rec.n_ev, rec.n_down, rec.nsplit, out))
    return 0


def bench():
    import threading
    out = os.path.join(ROOT, '.tmp', '_bench.csv')
    rec = Rec(out)
    rec.quiet = True
    tid = kernel32.GetCurrentThreadId()
    hits = {'n': 0}
    orig = rec.add

    def add2(tpc, key, down, x, y):
        if down:
            hits['n'] += 1
        orig(tpc, key, down, x, y)
    rec.add = add2
    hk = install(rec, lambda w: None)

    plan = [(0x55, 20), (0x49, 8), (0x4F, 4), (0x4A, 2), (0x4B, 1), (0x4C, 20), (0x55, 2)]
    sent = {'n': 0}

    def worker():
        time.sleep(0.4)
        for vk, ms in plan:
            for _ in range(10):
                keybd = user32.keybd_event
                keybd(vk, 0, 0, 0)
                sent['n'] += 1
                time.sleep(ms / 1000.0)
                keybd(vk, 0, 2, 0)
                time.sleep(0.03)
            time.sleep(0.05)
        time.sleep(0.3)
        user32.PostThreadMessageW(tid, WM_APP + 1, 0, 0)

    th = threading.Thread(target=worker)
    th.start()
    pump([tid], None)
    th.join(3.0)
    rec.close()
    print('[bench] 合成按下 %d 次，钩子收到 %d 次  -> 捕获率 %.1f%%' % (sent['n'], hits['n'], 100.0 * hits['n'] / max(1, sent['n'])))
    print('[bench] 明细：每档 10 连击，按住时长 20/8/4/2/1/20/2 ms')
    try:
        os.remove(out)
    except Exception:
        pass
    return 0 if hits['n'] >= sent['n'] else 1


if __name__ == '__main__':
    sys.exit(main())