# -*- coding: utf-8 -*-
"""ui_proc.py —— 控制台后端共用的进程/文件小工具（无第三方依赖）。"""
from __future__ import annotations

import ctypes
import json
import os
import subprocess
import time
from ctypes import wintypes

CREATE_NO_WINDOW = 0x08000000
DETACHED_PROCESS = 0x00000008
CREATE_NEW_PROCESS_GROUP = 0x00000200

_kernel32 = ctypes.windll.kernel32
_kernel32.OpenProcess.restype = wintypes.HANDLE
_kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
_kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
_kernel32.CloseHandle.argtypes = [wintypes.HANDLE]


def pid_alive(pid):
    """Windows 进程存活判断（OpenProcess + GetExitCodeProcess == STILL_ACTIVE）。"""
    try:
        pid = int(pid)
    except Exception:
        return False
    if pid <= 0:
        return False
    h = _kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return False
    try:
        code = wintypes.DWORD(0)
        ok = _kernel32.GetExitCodeProcess(h, ctypes.byref(code))
        return bool(ok) and code.value == 259
    finally:
        _kernel32.CloseHandle(h)


def kill_pid(pid, tree=True):
    try:
        args = ["taskkill", "/PID", str(int(pid)), "/F"]
        if tree:
            args.insert(3, "/T")
        subprocess.run(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       creationflags=CREATE_NO_WINDOW, timeout=10)
    except Exception:
        pass


def read_json(path, default=None):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def atomic_write_json(path, obj):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".tmp.%d" % os.getpid()
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False)
    os.replace(tmp, path)


def tail_lines(path, n=120, max_bytes=262144):
    try:
        sz = os.path.getsize(path)
        with open(path, "rb") as f:
            if sz > max_bytes:
                f.seek(sz - max_bytes)
                f.readline()
            data = f.read()
        txt = data.decode("utf-8", "replace")
        lines = txt.splitlines()
        return lines[-n:]
    except Exception:
        return []


def list_images():
    """tasklist 返回 {小写镜像名: [pid, ...]}，失败返回 {}。"""
    out = {}
    try:
        r = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True,
                           text=True, errors="replace", creationflags=CREATE_NO_WINDOW, timeout=8)
        for ln in (r.stdout or "").splitlines():
            parts = [x.strip().strip('"') for x in ln.split('","')]
            if len(parts) < 2:
                continue
            name = parts[0].strip('"').lower()
            try:
                pid = int(parts[1].strip('"'))
            except Exception:
                continue
            out.setdefault(name, []).append(pid)
    except Exception:
        pass
    return out


def scan_scripts():
    """枚举带 live_collect.py / ai_worker.py / cd_hud.py / ui_server.py 的 python 进程。
    返回 list[{'pid': int, 'script': str, 'cmdline': str}]；失败返回 []。"""
    res = []
    ps = ("$ErrorActionPreference='SilentlyContinue'; "
          "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match "
          "'live_collect\.py|ai_worker\.py|cd_hud\.py|ui_server\.py' } | "
          "ForEach-Object { [string]$_.ProcessId + '|' + ($_.CommandLine -replace [char]10,' ') }")
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-Command", ps],
                           capture_output=True, text=True, errors="replace",
                           creationflags=CREATE_NO_WINDOW, timeout=10)
        for ln in (r.stdout or "").splitlines():
            if "|" not in ln:
                continue
            pid_s, cmd = ln.split("|", 1)
            try:
                pid = int(pid_s.strip())
            except Exception:
                continue
            low = cmd.lower()
            for sc in ("live_collect.py", "ai_worker.py", "cd_hud.py", "ui_server.py"):
                if sc in low:
                    res.append({"pid": pid, "script": sc, "cmdline": cmd.strip()})
                    break
    except Exception:
        pass
    return res
