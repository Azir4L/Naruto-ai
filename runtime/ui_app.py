# -*- coding: utf-8 -*-
"""ui_app.py —— 火影 AI 控制台桌面 App（pywebview / WebView2 无边框壳）。

用法：
  py runtime/ui_app.py            # 有控制台窗口（调试）
  pythonw runtime/ui_app.py       # 无黑窗（scripts\AI控制台.cmd 使用）

职责：
  * 进程内复用 runtime/ui_server.py 的 HTTP Handler（127.0.0.1），不另写一份 API
  * 无边框窗口，前端通过 pywebview.api 调 minimize / toggle_maximize / close / set_on_top / get_bounds / set_bounds
  * 窗口几何保存到 models/ui_window.json；启动时单实例（Windows 命名互斥）
  * 关闭窗口只退出界面进程；采集器 / AI / CD 面板子进程保持运行（与网页版一致）
"""
from __future__ import annotations

import json
import os
import sys
import threading
import time
import traceback
import urllib.request
from http.server import ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import ui_proc as UP
import ui_server as S

PORT_DEFAULT = 8772
HOST = "127.0.0.1"
TITLE = "NARUTO AI · 火影陪练控制台"
WINDOW_FILE = os.path.join(S.MODELS_DIR, "ui_window.json")
LOG_FILE = os.path.join(S.TMP_DIR, "ui_app.log")
ICON_FILE = os.path.join(S.ASSETS, "icon.ico")

DEFAULT_W, DEFAULT_H = 1400, 900
MIN_W, MIN_H = 980, 680


def _log(msg):
    try:
        line = "[%s] %s" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg)
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass


def _setup_logging():
    try:
        os.makedirs(S.TMP_DIR, exist_ok=True)
        f = open(LOG_FILE, "a", encoding="utf-8", buffering=1)
        if sys.stdout is None:
            sys.stdout = f
        if sys.stderr is None:
            sys.stderr = f
    except Exception:
        pass


def _single_instance():
    """Windows 命名互斥，防止双击多次开出多个界面。"""
    if os.name != "nt":
        return None
    try:
        import ctypes
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.CreateMutexW(None, False, "NarutoAI_Console_App_SingleInstance")
        if kernel32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
            try:
                kernel32.CloseHandle(handle)
            except Exception:
                pass
            return False
        return handle
    except Exception:
        return None


def _health(url):
    try:
        with urllib.request.urlopen(url.rstrip("/") + "/api/health", timeout=1.5) as r:
            return r.status == 200
    except Exception:
        return False


def _restore_last_job():
    saved = UP.read_json(S.LAST_JOB_FILE, None)
    if isinstance(saved, dict) and saved.get("lines"):
        with S.JOB_LOCK:
            S.JOB.update(id=saved.get("id"), kind=saved.get("kind"), running=False,
                         ok=saved.get("ok"), msg="上次：%s" % saved.get("msg"),
                         lines=list(saved.get("lines") or [])[-300:],
                         finished=saved.get("finished"), started=None, cmd=None)


def start_server():
    """返回 (url, httpd or None)。端口被已有控制台占用时复用之。"""
    os.makedirs(S.LIVE_DIR, exist_ok=True)
    os.makedirs(S.MODELS_DIR, exist_ok=True)
    os.makedirs(S.TMP_DIR, exist_ok=True)
    for port in range(PORT_DEFAULT, PORT_DEFAULT + 12):
        url = "http://%s:%d/" % (HOST, port)
        # 先探测已有控制台
        if port == PORT_DEFAULT and _health(url):
            _log("复用已运行的控制台服务 %s" % url)
            return url, None
        try:
            httpd = ThreadingHTTPServer((HOST, port), S.Handler)
        except OSError:
            if _health(url):
                _log("端口 %d 已被控制台占用，复用 %s" % (port, url))
                return url, None
            continue
        _restore_last_job()
        threading.Thread(target=S.scan_loop, daemon=True).start()
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        try:
            S.event("桌面控制台启动 %s" % url)
        except Exception:
            pass
        _log("控制台服务启动 %s" % url)
        return url, httpd
    raise RuntimeError("找不到可用的本地端口（%d..%d）" % (PORT_DEFAULT, PORT_DEFAULT + 11))


def load_geometry():
    g = UP.read_json(WINDOW_FILE, {}) or {}
    try:
        w = int(g.get("width", DEFAULT_W)); h = int(g.get("height", DEFAULT_H))
        x = g.get("x"); y = g.get("y")
        w = max(MIN_W, min(4000, w)); h = max(MIN_H, min(3000, h))
        x = None if x is None else int(x)
        y = None if y is None else int(y)
        return x, y, w, h, bool(g.get("maximized", False))
    except Exception:
        return None, None, DEFAULT_W, DEFAULT_H, False


def save_geometry(win):
    if win is None:
        return
    try:
        g = {"x": win.x, "y": win.y, "width": win.width, "height": win.height,
             "maximized": bool(win.state and "maximized" in str(win.state).lower())}
        UP.atomic_write_json(WINDOW_FILE, g)
    except Exception as e:
        _log("保存窗口几何失败：%r" % (e,))


class WindowApi(object):
    def __init__(self, win):
        # 注意：pywebview 会把 js_api 对象的公开属性递归暴露给 JS；
        # win 必须放在下划线私有属性里，否则会遍历整个原生窗口对象并刷屏报错。
        self._win = win

    def minimize(self):
        try:
            self._win.minimize()
        except Exception as e:
            _log("minimize 失败：%r" % (e,))

    def toggle_maximize(self):
        try:
            st = str(getattr(self._win, "state", "") or "").lower()
            if "maximized" in st:
                self._win.restore()
            else:
                self._win.maximize()
        except Exception as e:
            _log("toggle_maximize 失败：%r" % (e,))

    def close(self):
        save_geometry(self._win)
        try:
            self._win.destroy()
        except Exception as e:
            _log("close 失败：%r" % (e,))

    def set_on_top(self, on):
        try:
            self._win.on_top = bool(on)
        except Exception as e:
            _log("set_on_top 失败：%r" % (e,))

    def get_bounds(self):
        try:
            return {"x": int(self._win.x), "y": int(self._win.y),
                    "width": int(self._win.width), "height": int(self._win.height)}
        except Exception:
            return {"x": 0, "y": 0, "width": DEFAULT_W, "height": DEFAULT_H}

    def set_bounds(self, x, y, w, h):
        try:
            w = max(MIN_W, int(w)); h = max(MIN_H, int(h))
            st = str(getattr(self._win, "state", "") or "").lower()
            if "maximized" in st:
                return
            self._win.move(int(x), int(y))
            self._win.resize(w, h)
        except Exception as e:
            _log("set_bounds 失败：%r" % (e,))


def main():
    _setup_logging()
    _log("ui_app 启动 pid=%s exe=%s" % (os.getpid(), sys.executable))
    mutex = _single_instance()
    if mutex is False:
        _log("已有控制台实例在运行，退出本次启动")
        return 0
    try:
        import webview
    except Exception as e:
        _log("pywebview 导入失败：%r" % (e,))
        try:
            import webbrowser
            url, httpd = start_server()
            _log("回退到浏览器打开 %s" % url)
            webbrowser.open(url)
            if httpd is None:
                return 0
            while True:
                time.sleep(1.0)
        except Exception as e2:
            _log("浏览器回退失败：%r" % (e2,))
            return 2
    try:
        url, httpd = start_server()
        x, y, w, h, maximized = load_geometry()
        api_holder = {}

        def _on_closed():
            save_geometry(api_holder.get("api")._win if api_holder.get("api") else None)
            _log("窗口已关闭")
            if httpd is not None:
                try:
                    httpd.shutdown()
                except Exception:
                    pass

        api = WindowApi(None)
        win = webview.create_window(
            TITLE, url=url,
            width=w, height=h, x=x, y=y,
            frameless=True, easy_drag=False,
            resizable=True, min_size=(MIN_W, MIN_H),
            maximized=maximized,
            background_color="#090B10",
            text_select=False,
            confirm_close=False,
            js_api=api,
        )
        api._win = win
        api_holder["api"] = api
        try:
            win.events.closed += _on_closed
        except Exception as e:
            _log("绑定 closed 事件失败：%r" % (e,))
        _log("创建窗口 url=%s geometry=%s,%s %sx%s" % (url, x, y, w, h))
        kwargs = {"private_mode": False}
        try:
            storage = os.path.join(S.TMP_DIR, "ui_webview")
            os.makedirs(storage, exist_ok=True)
            kwargs["storage_path"] = storage
        except Exception:
            pass
        if os.path.exists(ICON_FILE):
            kwargs["icon"] = ICON_FILE
        try:
            webview.start(debug=False, **kwargs)
        except TypeError:
            webview.start(debug=False)
        _log("webview.start 返回")
        return 0
    except Exception as e:
        _log("ui_app 异常：%r\n%s" % (e, traceback.format_exc()))
        return 1


if __name__ == "__main__":
    sys.exit(main())
