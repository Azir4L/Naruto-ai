# -*- coding: utf-8 -*-
"""ui_server.py —— 火影 AI 本地可视化控制台（纯标准库，127.0.0.1）。

职责：
  * 采集器 / AI 接入进程 / 对手 CD 面板 的启动、停止与状态展示
  * 最近对局列表；人工丢弃/恢复某局训练数据（移入 .cap/live/_discarded 并写 manifest）
  * 重建训练集（scripts/live_to_npz.py）与训练模型（scripts/train_ui_model.py）
  * 实时遥测（读取正在录制对局的最新一行）与事件日志

所有子进程独立后台运行，关闭本窗口不会中断采集/AI；状态经 models/*.json 共享。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import threading
import time
import traceback
import webbrowser
from collections import deque
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import ui_proc as UP
import knowledge_store as KS
import knowledge_extract as KE
import action_history as AH

LIVE_DIR = os.path.join(ROOT, ".cap", "live")
DISCARD_DIR = os.path.join(LIVE_DIR, "_discarded")
MODELS_DIR = os.path.join(ROOT, "models")
CKPT_DIR = os.path.join(ROOT, "ckpt")
DATA_DIR = os.path.join(ROOT, "data")
TMP_DIR = os.path.join(ROOT, ".tmp")
ASSETS = os.path.join(HERE, "ui_assets")

PIDS_FILE = os.path.join(MODELS_DIR, "ui_pids.json")
DISCARD_MANIFEST = os.path.join(MODELS_DIR, "ui_discarded.json")
SETTINGS_FILE = os.path.join(MODELS_DIR, "ui_settings.json")
LAST_JOB_FILE = os.path.join(MODELS_DIR, "ui_last_job.json")
LIVE_STATUS = os.path.join(MODELS_DIR, "live_status.json")
AI_STATUS = os.path.join(MODELS_DIR, "ai_status.json")
COLLECTOR_STOP = os.path.join(LIVE_DIR, "STOP")
AI_STOP = os.path.join(TMP_DIR, "ui_ai.stop")
HARVEST_STATUS = os.path.join(MODELS_DIR, "replay_harvest.json")
HARVEST_STOP = os.path.join(MODELS_DIR, "replay_harvest.stop")
HARVEST_LOG = os.path.join(TMP_DIR, "ui_harvest.log")
HARVEST_SCRIPT = os.path.join(HERE, "replay_harvest.py")
NINJA_NAMES_FILE = os.path.join(MODELS_DIR, "ninja_names.json")
_NINJA_NAMES = None

_NINJA_NAMES_MT = None

def _ninja_name_of(resid):
    global _NINJA_NAMES, _NINJA_NAMES_MT
    # ★ 2026-12-19：名字表被刷新（cd_refresh 补新忍者）后自动重载，不用重启控制台
    try:
        _mt = os.path.getmtime(NINJA_NAMES_FILE)
    except Exception:
        _mt = None
    if _NINJA_NAMES is None or _mt != _NINJA_NAMES_MT:
        try:
            with open(NINJA_NAMES_FILE, encoding="utf-8") as _f:
                _NINJA_NAMES = json.load(_f)
            _NINJA_NAMES_MT = _mt
        except Exception:
            _NINJA_NAMES = _NINJA_NAMES or {}
    if not resid:
        return None
    return _NINJA_NAMES.get(str(resid).split("_")[0])
DATASET_NPZ = os.path.join(DATA_DIR, "ui_live35.npz")
DEFAULT_CKPT = os.path.join(CKPT_DIR, "ui_live35.pt")

PY = sys.executable
FILE_RE = re.compile(r"^live-\d{8}-\d{6}\.jsonl$")
CREATE_DETACHED = UP.CREATE_NO_WINDOW | UP.DETACHED_PROCESS | UP.CREATE_NEW_PROCESS_GROUP

DEFAULT_SETTINGS = {
    "hz": 10,
    "ai_mode": "control",
    "ai_model": "ckpt/ui_live35.pt",
    "ai_gate_cd": True,
    "ai_interval": 0.08,
    "train_epochs": 45,
    "harvest_min_views": 20,
}

COLLECTOR_ENV = {
    "NRT_ADB": r"D:\leidian\LDPlayer14\adb.exe",
    "NRT_SERIAL": "emulator-5554",
    "NRT_NO_SCAN": "1",
    "NRT_AUTO_LOCATE": "0",
    "NRT_COOL_S": "0",
    "NRT_COOL_TICK_S": "0",
    "NRT_SCAN_BUDGET_MB": "40",
    "NRT_TAB_TTL": "3.0",
    "NRT_TICK_MB": "4000",
    "NRT_DAY_MB": "20000",
    "PYTHONIOENCODING": "gbk:replace",
    "PYTHONUNBUFFERED": "1",
}

EVENTS = deque(maxlen=400)
EVENTS_LOCK = threading.Lock()
PROC_LOCK = threading.RLock()  # 可重入：set_pid/stop 等会在持锁路径内再次取锁
JOB_LOCK = threading.Lock()
SCAN_LOCK = threading.Lock()
SCAN_CACHE = {"at": 0.0, "items": [], "images": {}}
SCAN_BUSY = {"on": False}
TEL_CACHE = {"key": None, "row": None, "source": None}
JOB = {"id": None, "kind": None, "running": False, "ok": None, "msg": "空闲",
       "lines": [], "started": None, "finished": None, "cmd": None}
AUTO_TRAIN = {"epochs": None}
DATASET_CACHE = {"key": None, "data": None}
INDEX_CACHE = {"key": None, "data": {}}
MODEL_CACHE = {}
SETTINGS_LOCK = threading.RLock()
HARVEST_LOCK = threading.Lock()


def now_str():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def event(msg, level="info"):
    rec = {"t": now_str(), "level": level, "msg": str(msg)}
    with EVENTS_LOCK:
        EVENTS.append(rec)
    print("[%s] %s" % (rec["t"], rec["msg"]), flush=True)


def read_settings():
    with SETTINGS_LOCK:
        s = dict(DEFAULT_SETTINGS)
        cur = UP.read_json(SETTINGS_FILE, {}) or {}
        if isinstance(cur, dict):
            for k in s:
                if k in cur:
                    s[k] = cur[k]
        return s


def save_settings(patch):
    with SETTINGS_LOCK:
        cur = read_settings()
        for k in list(DEFAULT_SETTINGS.keys()):
            if k in patch:
                cur[k] = patch[k]
        if not isinstance(cur.get("hz"), (int, float)) or not (1 <= float(cur["hz"]) <= 30):
            cur["hz"] = 10
        cur["hz"] = int(round(float(cur["hz"])))
        if cur.get("ai_mode") not in ("control", "observe"):
            cur["ai_mode"] = "control"
        try:
            cur["ai_interval"] = max(0.03, min(0.5, float(cur.get("ai_interval", 0.08))))
        except Exception:
            cur["ai_interval"] = 0.08
        try:
            cur["train_epochs"] = max(5, min(300, int(cur.get("train_epochs", 45))))
        except Exception:
            cur["train_epochs"] = 45
        try:
            cur["harvest_min_views"] = max(0, min(100000, int(cur.get("harvest_min_views", 20))))
        except Exception:
            cur["harvest_min_views"] = 20
        cur["ai_gate_cd"] = bool(cur.get("ai_gate_cd", True))
        cur["ai_model"] = str(cur.get("ai_model") or "ckpt/ui_live35.pt")
        UP.atomic_write_json(SETTINGS_FILE, cur)
        return cur


def load_pids():
    p = UP.read_json(PIDS_FILE, {}) or {}
    return p if isinstance(p, dict) else {}


def set_pid(name, pid):
    with PROC_LOCK:
        p = load_pids()
        if pid:
            p[name] = int(pid)
        else:
            p.pop(name, None)
        UP.atomic_write_json(PIDS_FILE, p)


def _refresh_scan():
    with SCAN_LOCK:
        if SCAN_BUSY["on"]:
            return
        SCAN_BUSY["on"] = True
    try:
        items = UP.scan_scripts()
        images = UP.list_images()
        with SCAN_LOCK:
            SCAN_CACHE.update(at=time.time(), items=items, images=images)
    finally:
        with SCAN_LOCK:
            SCAN_BUSY["on"] = False


def scan_cached(max_age=8.0, force=False):
    now = time.time()
    with SCAN_LOCK:
        have = SCAN_CACHE["at"] > 0
        fresh = have and (now - SCAN_CACHE["at"] < max_age)
        snap = (list(SCAN_CACHE["items"]), dict(SCAN_CACHE["images"]))
    if force:
        _refresh_scan()
        with SCAN_LOCK:
            return list(SCAN_CACHE["items"]), dict(SCAN_CACHE["images"])
    if fresh:
        return snap
    if have:
        # 有旧快照就先用旧的，后台刷新；不阻塞 /api/overview
        threading.Thread(target=_refresh_scan, daemon=True).start()
        return snap
    _refresh_scan()
    with SCAN_LOCK:
        return list(SCAN_CACHE["items"]), dict(SCAN_CACHE["images"])


def scan_loop():
    while True:
        try:
            scan_cached(force=True)
        except Exception:
            pass
        time.sleep(8.0)


def find_script(script, force=False):
    items, _ = scan_cached(force=force)
    for it in items:
        if it.get("script") == script and UP.pid_alive(it.get("pid")):
            return it
    return None


def proc_info(name):
    script = {"collector": "live_collect.py", "ai": "ai_worker.py", "hud": "cd_hud.py"}[name]
    rec = load_pids().get(name)
    it = find_script(script)
    pid = None
    if it:
        pid = int(it["pid"])
    elif rec and UP.pid_alive(rec) and not it:
        # 记录 pid 存活但扫描没看到（扫描失败或权限）→ 仍认为运行
        pid = int(rec)
    return {"running": bool(pid), "pid": pid, "script": script,
            "cmdline": (it or {}).get("cmdline")}


def ensure_collector():
    with PROC_LOCK:
        ls = UP.read_json(LIVE_STATUS, {}) or {}
        cp = ls.get("collector_pid")
        if cp and UP.pid_alive(cp):
            set_pid("collector", cp)
            return {"ok": True, "already": True, "pid": int(cp),
                    "msg": "采集器已在运行 (pid=%s)" % cp}
        it = find_script("live_collect.py")
        if it:
            set_pid("collector", it["pid"])
            return {"ok": True, "already": True, "pid": int(it["pid"]),
                    "msg": "采集器已在运行 (pid=%s)" % it["pid"]}
        try:
            os.remove(COLLECTOR_STOP)
        except OSError:
            pass
        env = os.environ.copy()
        env.update(COLLECTOR_ENV)
        env["PYTHONIOENCODING"] = "gbk:replace"
        s = read_settings()
        os.makedirs(TMP_DIR, exist_ok=True)
        args = [PY, "-u", os.path.join(HERE, "live_collect.py"), "--hz", str(s["hz"])]
        logf = open(os.path.join(TMP_DIR, "ui_collector.log"), "ab")
        try:
            p = subprocess.Popen(args, cwd=ROOT, env=env, stdout=logf, stderr=subprocess.STDOUT,
                                 stdin=subprocess.DEVNULL, creationflags=CREATE_DETACHED,
                                 close_fds=True)
        finally:
            logf.close()
        set_pid("collector", p.pid)
        event("启动采集器 pid=%d hz=%s" % (p.pid, s["hz"]))
        return {"ok": True, "already": False, "pid": p.pid,
                "msg": "采集器已启动 (pid=%d)" % p.pid}


def stop_collector(wait_s=6.0):
    with PROC_LOCK:
        it = find_script("live_collect.py")
        ls = UP.read_json(LIVE_STATUS, {}) or {}
        pid = int(it["pid"]) if it else None
        if not pid and ls.get("collector_pid") and UP.pid_alive(ls.get("collector_pid")):
            pid = int(ls["collector_pid"])
        if not pid:
            set_pid("collector", None)
            return {"ok": True, "msg": "采集器未在运行"}
        os.makedirs(LIVE_DIR, exist_ok=True)
        with open(COLLECTOR_STOP, "a", encoding="ascii") as f:
            f.write("stop\n")
        event("请求停止采集器 pid=%d（写 STOP）" % pid)
        t0 = time.time()
        while time.time() - t0 < wait_s:
            if not UP.pid_alive(pid):
                break
            time.sleep(0.15)
        if UP.pid_alive(pid):
            return {"ok": True, "stopping": True, "pid": pid,
                    "msg": "已发出停止信号，采集器仍在收尾（请稍候）"}
        set_pid("collector", None)
        return {"ok": True, "stopped": True, "pid": pid, "msg": "采集器已停止"}


def harvest_status():
    st = UP.read_json(HARVEST_STATUS, {}) or {}
    if not isinstance(st, dict):
        st = {}
    out = dict(st)
    pid = st.get("pid")
    running = bool(pid and UP.pid_alive(pid) and st.get("state") == "running")
    out["running"] = running
    out["stop_requested"] = os.path.exists(HARVEST_STOP)
    if st.get("state") == "running" and not running:
        out["state"] = "stopped"
    if not out.get("state"):
        out["state"] = "idle"
    out["min_views"] = int(out.get("min_views") or read_settings().get("harvest_min_views", 20))
    return out


def start_harvest(min_views=None):
    with HARVEST_LOCK:
        st = harvest_status()
        if st.get("running"):
            return {"ok": True, "already": True, "msg": "精彩战报采集已在运行", "harvest": st}
        if min_views is not None:
            save_settings({"harvest_min_views": min_views})
        s = read_settings()
        min_views = int(s.get("harvest_min_views", 20))
        try:
            os.remove(HARVEST_STOP)
        except OSError:
            pass
        env = os.environ.copy()
        env.update(COLLECTOR_ENV)
        env["PYTHONIOENCODING"] = "utf-8:replace"
        os.makedirs(TMP_DIR, exist_ok=True)
        args = [PY, "-u", HARVEST_SCRIPT, "--min-views", str(min_views)]
        logf = open(HARVEST_LOG, "ab")
        try:
            p = subprocess.Popen(args, cwd=ROOT, env=env, stdout=logf, stderr=subprocess.STDOUT,
                                 stdin=subprocess.DEVNULL, creationflags=CREATE_DETACHED,
                                 close_fds=True)
        finally:
            logf.close()
        event("启动精彩战报采集 pid=%d（观看数≥%d，入选条目 %s）" % (
            p.pid, min_views, st.get("eligible", 0)))
        # 等脚本把首份 running 状态写出来（通常 <0.5s），避免前端刷新看到旧状态
        t0 = time.time()
        while time.time() - t0 < 1.5:
            cur = UP.read_json(HARVEST_STATUS, {}) or {}
            if cur.get("pid") == p.pid and cur.get("state") == "running":
                break
            time.sleep(0.05)
        hs = harvest_status()
        return {"ok": True, "already": False, "pid": p.pid, "harvest": hs,
                "msg": "精彩战报采集已启动（观看数≥%d）" % min_views}


def stop_harvest():
    with HARVEST_LOCK:
        st = harvest_status()
        if not st.get("running"):
            return {"ok": True, "msg": "精彩战报采集未在运行", "harvest": st}
        try:
            with open(HARVEST_STOP, "w", encoding="ascii") as f:
                f.write("stop\n")
        except OSError:
            pass
        event("请求停止精彩战报采集（等待当前回放收尾）")
        return {"ok": True, "stopping": True, "msg": "已请求停止：当前回放结束后退出",
                "harvest": harvest_status()}


def model_info(path, load_weights=False):
    full = path if os.path.isabs(path) else os.path.join(ROOT, path)
    try:
        mt = os.path.getmtime(full)
        sz = os.path.getsize(full)
    except OSError:
        return None
    key = (full, mt, sz, bool(load_weights))
    if key in MODEL_CACHE:
        return MODEL_CACHE[key]
    meta_path = full + ".meta.json"
    meta = UP.read_json(meta_path, None)
    info = {
        "rel": os.path.relpath(full, ROOT).replace("\\", "/"),
        "file": os.path.basename(full), "abs": full,
        "size_kb": round(sz / 1024.0, 1),
        "mtime": datetime.fromtimestamp(mt).strftime("%Y-%m-%d %H:%M:%S"),
        "meta": meta if isinstance(meta, dict) else None,
        "in_dim": None, "n_cls": None, "hidden": None, "compatible": False,
        "error": None,
    }
    if isinstance(meta, dict):
        info["in_dim"] = meta.get("in_dim")
        info["n_cls"] = meta.get("n_cls")
        info["hidden"] = meta.get("hidden")
    elif not load_weights:
        info["error"] = "无 meta（旧模型）"
    else:
        try:
            import torch
            sd = torch.load(full, map_location="cpu", weights_only=False)
            if isinstance(sd, dict) and "state_dict" in sd:
                sd = sd["state_dict"]
            if isinstance(sd, dict) and "trunk.0.weight" in sd:
                w = sd["trunk.0.weight"]
                info["in_dim"] = int(w.shape[1])
                info["hidden"] = int(w.shape[0])
                info["n_cls"] = int(sd["pi.weight"].shape[0])
        except Exception as e:
            info["error"] = "读取权重失败: %r" % (e,)
    ninja_dim = 0
    ninja_vocab = None
    if isinstance(meta, dict):
        try:
            ninja_dim = int(meta.get("ninja_dim") or 0)
        except Exception:
            ninja_dim = -1
        if ninja_dim > 0:
            ninja_vocab = [str(x) for x in (meta.get("ninja_vocab") or [])]
    dim_ok = (ninja_dim == 0) or (ninja_vocab is not None and ninja_dim == len(ninja_vocab) + 1)
    extra_dim = 0
    scroll_vocab = []
    summon_vocab = []
    sfd, smd = 6, 12
    if isinstance(meta, dict):
        try:
            extra_dim = int(meta.get("extra_dim") or 0)
            sfd = int(meta.get("scroll_feat_dim") or 6)
            smd = int(meta.get("summon_feat_dim") or 12)
            scroll_vocab = [str(x) for x in (meta.get("scroll_vocab") or [])]
            summon_vocab = [str(x) for x in (meta.get("summon_vocab") or [])]
        except Exception:
            extra_dim = -1
            dim_ok = False
    if extra_dim > 0:
        want_extra = sfd + smd + len(scroll_vocab) + len(summon_vocab) + 2
        if extra_dim != want_extra:
            dim_ok = False
    action_dim = 0
    if isinstance(meta, dict):
        try:
            action_dim = int(meta.get("action_feat_dim") or 0)
        except Exception:
            action_dim = -1
            dim_ok = False
    if action_dim not in (0, AH.ACTION_DIM_V1, AH.ACTION_DIM_V2, AH.ACTION_DIM_V3, AH.ACTION_DIM_V4, AH.ACTION_DIM_V5, AH.ACTION_DIM):
        dim_ok = False
    expected = 35 + max(0, ninja_dim) + max(0, extra_dim) + max(0, action_dim)
    info["ninja_dim"] = ninja_dim
    info["ninja_vocab"] = ninja_vocab
    info["extra_dim"] = extra_dim
    info["action_feat_dim"] = action_dim
    info["scroll_vocab"] = scroll_vocab
    info["summon_vocab"] = summon_vocab
    info["compatible"] = bool(dim_ok and info["in_dim"] == expected and (info["n_cls"] or 0) >= 17)
    MODEL_CACHE[key] = info
    return info


def list_models():
    out = []
    try:
        for name in sorted(os.listdir(CKPT_DIR)):
            if not name.endswith(".pt"):
                continue
            info = model_info(os.path.join(CKPT_DIR, name), load_weights=False)
            if info:
                out.append({k: v for k, v in info.items() if k != "abs"})
    except OSError:
        pass
    return out


def check_model_file(rel):
    full = rel if os.path.isabs(rel) else os.path.join(ROOT, rel)
    info = model_info(full, load_weights=True)
    if not info:
        return False, "模型文件不存在：%s" % rel
    if not info["compatible"]:
        return False, "模型不兼容：需要 35 维状态/真实忍者身份/秘卷通灵特征/动作历史且至少 17 类输出（当前 in_dim=%s n_cls=%s ninja_dim=%s extra_dim=%s action_dim=%s）" % (
            info.get("in_dim"), info.get("n_cls"), info.get("ninja_dim"), info.get("extra_dim"), info.get("action_feat_dim"))
    return True, info


def ensure_ai_start(payload=None):
    with PROC_LOCK:
        it = find_script("ai_worker.py")
        if it and UP.pid_alive(it["pid"]):
            return {"ok": True, "already": True, "pid": int(it["pid"]),
                    "msg": "AI 进程已在运行 (pid=%s)" % it["pid"]}
        rec = load_pids().get("ai")
        if rec and UP.pid_alive(rec):
            return {"ok": True, "already": True, "pid": int(rec),
                    "msg": "AI 进程已在运行 (pid=%s)" % rec}
        s = read_settings()
        payload = payload or {}
        mode = payload.get("mode") or s["ai_mode"]
        if mode not in ("control", "observe"):
            mode = "control"
        model_rel = payload.get("model") or s["ai_model"]
        gate = payload.get("gate_cd")
        if gate is None:
            gate = s.get("ai_gate_cd", True)
        ok, info = check_model_file(model_rel)
        if not ok:
            return {"ok": False, "error": info}
        full = os.path.join(ROOT, info["rel"])
        try:
            os.remove(AI_STOP)
        except OSError:
            pass
        os.makedirs(TMP_DIR, exist_ok=True)
        args = [PY, "-u", os.path.join(HERE, "ai_worker.py"), "--ckpt", full,
                "--mode", mode, "--gate-cd", "1" if gate else "0",
                "--advice-log", os.path.join(TMP_DIR, "_dagger_advice.jsonl"),
                "--interval", str(s.get("ai_interval", 0.08))]
        logf = open(os.path.join(TMP_DIR, "ui_ai.log"), "ab")
        try:
            p = subprocess.Popen(args, cwd=ROOT, env=os.environ.copy(), stdout=logf,
                                 stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                 creationflags=CREATE_DETACHED, close_fds=True)
        finally:
            logf.close()
        set_pid("ai", p.pid)
        event("启动 AI pid=%d mode=%s model=%s gate_cd=%s" % (p.pid, mode, info["rel"], bool(gate)))
        return {"ok": True, "already": False, "pid": p.pid,
                "msg": "AI 已启动（%s，模型 %s），会自动检测对局并接入" % (
                    "接管按键" if mode == "control" else "仅观察", info["file"])}


def stop_ai(wait_s=5.0):
    with PROC_LOCK:
        it = find_script("ai_worker.py")
        pid = int(it["pid"]) if it else None
        rec = load_pids().get("ai")
        if not pid and rec and UP.pid_alive(rec):
            pid = int(rec)
        if not pid:
            set_pid("ai", None)
            return {"ok": True, "msg": "AI 未在运行"}
        os.makedirs(TMP_DIR, exist_ok=True)
        with open(AI_STOP, "a", encoding="ascii") as f:
            f.write("stop\n")
        event("请求停止 AI pid=%d" % pid)
        t0 = time.time()
        while time.time() - t0 < wait_s:
            if not UP.pid_alive(pid):
                break
            time.sleep(0.12)
        killed = False
        if UP.pid_alive(pid):
            UP.kill_pid(pid)
            killed = True
            event("AI 超时未退出，已终止 pid=%d" % pid, "warn")
        try:
            os.remove(AI_STOP)
        except OSError:
            pass
        set_pid("ai", None)
        return {"ok": True, "stopped": True, "pid": pid,
                "msg": "AI 已停止" + ("（强制结束）" if killed else "")}


def ensure_hud_start():
    with PROC_LOCK:
        it = find_script("cd_hud.py")
        if it and UP.pid_alive(it["pid"]):
            return {"ok": True, "already": True, "pid": int(it["pid"]),
                    "msg": "对手 CD 面板已在运行 (pid=%s)" % it["pid"]}
        rec = load_pids().get("hud")
        if rec and UP.pid_alive(rec):
            set_pid("hud", rec)
            return {"ok": True, "already": True, "pid": int(rec),
                    "msg": "对手 CD 面板已在运行 (pid=%s)" % rec}
        args = [PY, "-u", os.path.join(HERE, "cd_hud.py")]
        p = subprocess.Popen(args, cwd=ROOT, env=os.environ.copy(),
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             stdin=subprocess.DEVNULL, creationflags=CREATE_DETACHED,
                             close_fds=True)
        set_pid("hud", p.pid)
        event("启动对手 CD 面板 pid=%d" % p.pid)
        return {"ok": True, "already": False, "pid": p.pid,
                "msg": "对手 CD 面板已启动"}


def stop_hud():
    with PROC_LOCK:
        it = find_script("cd_hud.py")
        pid = int(it["pid"]) if it else None
        rec = load_pids().get("hud")
        if not pid and rec and UP.pid_alive(rec):
            pid = int(rec)
        if not pid:
            set_pid("hud", None)
            return {"ok": True, "msg": "对手 CD 面板未在运行"}
        UP.kill_pid(pid)
        event("关闭对手 CD 面板 pid=%d" % pid)
        set_pid("hud", None)
        return {"ok": True, "stopped": True, "pid": pid, "msg": "对手 CD 面板已关闭"}


# ---------------- 最近对局 ----------------
def read_index():
    p = os.path.join(LIVE_DIR, "index.jsonl")
    try:
        st = os.stat(p)
        key = (st.st_mtime, st.st_size)
    except OSError:
        return {}
    if INDEX_CACHE["key"] == key:
        return INDEX_CACHE["data"]
    mp = {}
    for ln in UP.tail_lines(p, 2000, max_bytes=1024 * 1024):
        try:
            d = json.loads(ln)
        except Exception:
            continue
        f = d.get("file") or d.get("name")
        if f:
            b = os.path.basename(str(f))
            cur = mp.setdefault(b, {})
            cur.update(d)
    INDEX_CACHE.update(key=key, data=mp)
    return mp


def read_discard_manifest():
    raw = UP.read_json(DISCARD_MANIFEST, {}) or {}
    items = raw.get("items") if isinstance(raw, dict) else raw
    out = {}
    if isinstance(items, dict):
        for k, v in items.items():
            b = os.path.basename(str(k))
            entry = dict(v) if isinstance(v, dict) else {}
            entry.setdefault("file", b)
            entry.setdefault("at", "")
            out[b] = entry
    elif isinstance(items, list):
        for v in items:
            if isinstance(v, dict) and v.get("file"):
                b = os.path.basename(str(v["file"]))
                out[b] = dict(v, file=b)
            elif isinstance(v, str):
                b = os.path.basename(v)
                out[b] = {"file": b}
    return out


def save_discard_manifest(mp):
    UP.atomic_write_json(DISCARD_MANIFEST, {"updated": now_str(), "items": mp})


def _meta_of(path):
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            ln = f.readline()
        d = json.loads(ln)
        m = d.get("_meta") if isinstance(d.get("_meta"), dict) else d
        return m if isinstance(m, dict) else {}
    except Exception:
        return {}


def _split_ts(name):
    m = re.match(r"live-(\d{4})(\d{2})(\d{2})-(\d{2})(\d{2})(\d{2})", name)
    if m:
        return "%s-%s-%s %s:%s:%s" % m.groups()
    return ""


def list_recent(limit=80):
    os.makedirs(LIVE_DIR, exist_ok=True)
    idx = read_index()
    disc = read_discard_manifest()
    ls = UP.read_json(LIVE_STATUS, {}) or {}
    active = ls.get("session") if ls.get("recording") else None
    rows = []
    try:
        names = os.listdir(LIVE_DIR)
    except OSError:
        names = []
    for name in names:
        if not name.endswith(".jsonl") or name.endswith(".input.jsonl"):
            continue
        if not FILE_RE.match(name):
            continue
        path = os.path.join(LIVE_DIR, name)
        try:
            st = os.stat(path)
        except OSError:
            continue
        meta = _meta_of(path)
        ie = idx.get(name, {})
        side = os.path.join(LIVE_DIR, name[:-6] + ".input.jsonl")
        start = meta.get("start") or ie.get("start")
        if isinstance(start, (int, float)):
            start_s = datetime.fromtimestamp(start).strftime("%Y-%m-%d %H:%M:%S")
        else:
            start_s = _split_ts(name) or datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M:%S")
        nm = ie.get("ninja_name") or meta.get("ninja_name") or ""
        if isinstance(nm, dict):
            nm = ("%s vs %s" % (nm.get("self", "?"), nm.get("opp", "?"))).strip()
        is_active = (name == active)
        rows_n = ie.get("rows")
        secs_n = ie.get("secs")
        hz_n = ie.get("hz") or meta.get("hz")
        if is_active:
            if ls.get("rows") is not None:
                rows_n = ls.get("rows")
            if isinstance(start, (int, float)):
                secs_n = round(max(0.0, time.time() - start), 1)
            if not hz_n:
                hz_n = ls.get("hz")
        rows.append({
            "file": name, "ts": name[5:20] if len(name) > 20 else name,
            "start": start_s, "mtime": datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
            "size_kb": round(st.st_size / 1024.0, 1),
            "rows": rows_n, "secs": secs_n, "hz": hz_n,
            "ninja_name": nm,
            "ninja_fp": ie.get("ninja_fp") or meta.get("ninja_fp") or "",
            "input": os.path.exists(side),
            "active": is_active, "recording": bool(is_active and ls.get("recording")),
            "discarded": False, "discarded_at": None, "reason": None,
        })
    present = set(r["file"] for r in rows)
    for b, ent in disc.items():
        if b in present or not FILE_RE.match(b):
            continue
        dp = os.path.join(DISCARD_DIR, b)
        try:
            st = os.stat(dp)
            size_kb = round(st.st_size / 1024.0, 1)
        except OSError:
            size_kb = None
        rows.append({
            "file": b, "ts": b[5:20], "start": ent.get("start") or _split_ts(b),
            "mtime": ent.get("mtime") or ent.get("at") or "", "size_kb": size_kb,
            "rows": ent.get("rows"), "secs": ent.get("secs"), "hz": ent.get("hz"),
            "ninja_name": ent.get("ninja_name") or "", "ninja_fp": ent.get("ninja_fp") or "",
            "input": bool(ent.get("input")), "active": False, "recording": False,
            "discarded": True, "discarded_at": ent.get("at"), "reason": ent.get("reason"),
        })
    for r in rows:
        r["status"] = "recording" if r["recording"] else ("discarded" if r["discarded"] else "done")
    rows.sort(key=lambda r: (r["file"]), reverse=True)
    return rows[:limit]


def discard_games(files, reason=""):
    os.makedirs(DISCARD_DIR, exist_ok=True)
    ls = UP.read_json(LIVE_STATUS, {}) or {}
    active = ls.get("session") if ls.get("recording") else None
    mp = read_discard_manifest()
    done, errors = [], []
    for f in files:
        b = os.path.basename(str(f))
        if not FILE_RE.match(b):
            errors.append("%s: 非法的对局文件名" % f)
            continue
        if b == active:
            errors.append("%s: 正在录制中，先停止采集/等这局结束再丢弃" % b)
            continue
        src = os.path.join(LIVE_DIR, b)
        if not os.path.exists(src):
            if b in mp:
                errors.append("%s: 已经丢弃过了" % b)
            else:
                errors.append("%s: 文件不存在" % b)
            continue
        meta = _meta_of(src)
        idx = read_index().get(b, {})
        side = b[:-6] + ".input.jsonl"
        src_side = os.path.join(LIVE_DIR, side)
        nm = idx.get("ninja_name") or meta.get("ninja_name") or ""
        if isinstance(nm, dict):
            nm = ("%s vs %s" % (nm.get("self", "?"), nm.get("opp", "?"))).strip()
        info = {
            "file": b, "at": now_str(), "reason": str(reason or "")[:200],
            "rows": idx.get("rows"), "secs": idx.get("secs"), "hz": idx.get("hz") or meta.get("hz"),
            "ninja_name": nm,
            "ninja_fp": idx.get("ninja_fp") or meta.get("ninja_fp") or "",
            "start": idx.get("start") or meta.get("start"),
            "input": os.path.exists(src_side),
        }
        try:
            dst = os.path.join(DISCARD_DIR, b)
            os.replace(src, dst)
            if os.path.exists(src_side):
                os.replace(src_side, os.path.join(DISCARD_DIR, side))
            mp[b] = info
            done.append(b)
            event("丢弃对局 %s（训练集将不再包含）" % b, "warn")
        except Exception as e:
            errors.append("%s: 移动失败 %r" % (b, e))
    if done:
        save_discard_manifest(mp)
    return {"ok": len(done) > 0 or not errors, "done": done, "errors": errors}


def restore_games(files):
    mp = read_discard_manifest()
    done, errors = [], []
    for f in files:
        b = os.path.basename(str(f))
        if not FILE_RE.match(b):
            errors.append("%s: 非法文件名" % f)
            continue
        src = os.path.join(DISCARD_DIR, b)
        dst = os.path.join(LIVE_DIR, b)
        if not os.path.exists(src):
            errors.append("%s: 回收站里不存在" % b)
            continue
        if os.path.exists(dst):
            errors.append("%s: 原位置已有同名文件" % b)
            continue
        try:
            os.replace(src, dst)
            side = b[:-6] + ".input.jsonl"
            ss = os.path.join(DISCARD_DIR, side)
            if os.path.exists(ss):
                os.replace(ss, os.path.join(LIVE_DIR, side))
            mp.pop(b, None)
            done.append(b)
            event("恢复对局 %s 到训练数据" % b)
        except Exception as e:
            errors.append("%s: 恢复失败 %r" % (b, e))
    if done:
        save_discard_manifest(mp)
    return {"ok": len(done) > 0 or not errors, "done": done, "errors": errors}


# ---------------- 数据集 / 训练任务 ----------------
def dataset_summary():
    try:
        st = os.stat(DATASET_NPZ)
        key = (st.st_mtime, st.st_size)
    except OSError:
        return None
    if DATASET_CACHE["key"] == key:
        return DATASET_CACHE["data"]
    try:
        import numpy as np
        db = np.load(DATASET_NPZ, allow_pickle=True)
        S = np.asarray(db["states"])
        A = np.asarray(db["actions"], dtype=np.int64).ravel()
        G = [str(x) for x in db["groups"].tolist()] if "groups" in db else []
        cnt = np.bincount(A).tolist() if len(A) else []
        n_cls = 17
        maj = (max(cnt[:n_cls]) / float(len(A))) if len(A) and cnt else 0.0
        nv = []
        nd = 0
        if "ninja_vocab" in db.files:
            nv = [str(x) for x in db["ninja_vocab"].tolist()]
            nd = int(db["ninja_dim"]) if "ninja_dim" in db.files else len(nv) + 1
        ev = [str(x) for x in db["scroll_vocab"].tolist()] if "scroll_vocab" in db.files else []
        mv = [str(x) for x in db["summon_vocab"].tolist()] if "summon_vocab" in db.files else []
        ed = int(db["extra_dim"]) if "extra_dim" in db.files else 0
        ad = int(db["action_feat_dim"]) if "action_feat_dim" in db.files else 0
        out = {
            "file": os.path.relpath(DATASET_NPZ, ROOT).replace("\\", "/"),
            "mtime": datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
            "samples": int(S.shape[0]) if len(S.shape) == 2 else int(S.shape[0]),
            "in_dim": int(S.shape[1]) if len(S.shape) == 2 else None,
            "groups": len(set(G)), "majority": round(float(maj), 4),
            "action_counts": cnt,
            "action_names": ["N", "NE", "E", "SE", "S", "SW", "W", "NW", "still", "attack", "skill1",
                             "skill2", "skill3", "substitute", "extra", "summon", "scroll"],
            "size_kb": round(st.st_size / 1024.0, 1),
            "ninja_dim": nd, "ninja_vocab": nv,
            "extra_dim": ed, "scroll_vocab": ev, "summon_vocab": mv,
            "action_feat_dim": ad,
        }
        try:
            import glob as _glob
            live = [f for f in _glob.glob(os.path.join(ROOT, ".cap", "live", "live-*.jsonl"))
                    if not f.endswith(".input.jsonl")]
            newer = [f for f in live if os.path.getmtime(f) > st.st_mtime + 0.5]
            out["live_sessions"] = len(live)
            out["new_sessions"] = len(newer)
            out["stale"] = bool(newer)
            out["latest_live"] = os.path.basename(max(live, key=os.path.getmtime)) if live else None
        except Exception:
            out["new_sessions"] = 0
            out["stale"] = False
    except Exception as e:
        out = {"file": os.path.relpath(DATASET_NPZ, ROOT), "error": repr(e)}
    DATASET_CACHE.update(key=key, data=out)
    return out


def job_snapshot(with_lines=80):
    with JOB_LOCK:
        d = {k: v for k, v in JOB.items() if k != "lines"}
        d["lines"] = list(JOB["lines"][-with_lines:])
        return d


def _job_thread(job_id, kind, cmd, ok_marker=None):
    global JOB
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUNBUFFERED"] = "1"
    lines = []
    ok = False
    msg = ""
    try:
        p = subprocess.Popen(cmd, cwd=ROOT, env=env, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                             errors="replace", creationflags=UP.CREATE_NO_WINDOW)
        for ln in p.stdout:
            ln = ln.rstrip("\r\n")
            lines.append(ln)
            if len(lines) > 600:
                lines = lines[-600:]
            with JOB_LOCK:
                JOB["lines"] = lines[-600:]
        rc = p.wait()
        ok = (rc == 0)
        if ok and ok_marker:
            ok = any(ok_marker in x for x in lines[-40:])
        msg = ("完成" if ok else "失败") + "（退出码 %s）" % rc
        event("%s任务%s：%s" % ("数据集" if kind == "dataset" else "训练", "成功" if ok else "失败", msg),
              "info" if ok else "err")
    except Exception as e:
        msg = "任务异常：%r" % (e,)
        lines.append(msg)
        event(msg, "err")
    with JOB_LOCK:
        JOB.update(running=False, ok=ok, msg=msg, lines=lines[-600:], finished=now_str())
        snap = dict(JOB)
    try:
        UP.atomic_write_json(LAST_JOB_FILE, {"id": job_id, "kind": kind, "ok": ok, "msg": msg,
                                              "finished": now_str(), "lines": lines[-120:]})
    except Exception:
        pass
    if kind == "dataset":
        ep = AUTO_TRAIN.get("epochs")
        if ep is not None:
            AUTO_TRAIN["epochs"] = None
            if ok:
                try:
                    r = start_train(ep)
                    if not r.get("ok"):
                        event("自动开始训练失败：%s" % (r.get("error") or r.get("msg") or ""), "err")
                except Exception as e:
                    event("自动开始训练异常：%r" % (e,), "err")


def start_job(kind, cmd, ok_marker=None):
    global JOB
    with JOB_LOCK:
        if JOB.get("running"):
            return {"ok": False, "error": "已有任务在运行（%s）" % JOB.get("kind")}
        jid = "%s-%s" % (kind, datetime.now().strftime("%H%M%S"))
        JOB = {"id": jid, "kind": kind, "running": True, "ok": None, "msg": "运行中…",
               "lines": [], "started": now_str(), "finished": None,
               "cmd": " ".join(os.path.basename(c) if i == 0 else c for i, c in enumerate(cmd))}
    event("开始任务 %s" % jid)
    t = threading.Thread(target=_job_thread, args=(jid, kind, cmd, ok_marker), daemon=True)
    t.start()
    return {"ok": True, "id": jid, "msg": "任务已开始"}


def start_dataset_build():
    os.makedirs(DATA_DIR, exist_ok=True)
    cmd = [PY, "-u", os.path.join(ROOT, "scripts", "live_to_npz.py"),
           "--glob", ".cap/live/live-*.jsonl", "--out", DATASET_NPZ, "--obs", "35",
           "--use-ninja", "--use-items", "--use-actions"]
    return start_job("dataset", cmd)


def start_train(epochs):
    try:
        epochs = max(5, min(300, int(epochs)))
    except Exception:
        epochs = 45
    ds = dataset_summary()
    need_build = (not os.path.exists(DATASET_NPZ)) or (not ds) or (not ds.get("samples")) or bool(ds.get("stale"))
    if need_build:
        reason = "新素材" if (ds and ds.get("stale")) else "训练集缺失/为空"
        AUTO_TRAIN["epochs"] = epochs
        r = start_dataset_build()
        if not r.get("ok"):
            AUTO_TRAIN["epochs"] = None
            return r
        r["auto_build"] = True
        r["msg"] = "检测到%s未纳入训练集，先重建训练集，完成后会自动开始训练" % reason
        event(r["msg"], "info")
        return r
    os.makedirs(CKPT_DIR, exist_ok=True)
    cmd = [PY, "-u", os.path.join(ROOT, "scripts", "train_ui_model.py"),
           "--npz", DATASET_NPZ, "--out", DEFAULT_CKPT, "--epochs", str(epochs)]
    r = start_job("train", cmd, ok_marker="[ui_train] saved")
    if r.get("ok"):
        try:
            ex = KE.start_async(trigger="train")
            r["knowledge_extract"] = {"started": bool(ex.get("started")), "already": bool(ex.get("already"))}
        except Exception as e:
            event("训练后自动提取知识启动失败：%r" % (e,), "err")
    return r


# ---------------- 实时遥测 ----------------
def live_telemetry():
    ls = UP.read_json(LIVE_STATUS, {}) or {}
    sess = ls.get("session") if ls.get("recording") else None
    path = os.path.join(LIVE_DIR, sess) if sess else None
    source = "active"
    if not path or not os.path.exists(path):
        source = "latest"
        try:
            cands = sorted([n for n in os.listdir(LIVE_DIR)
                            if FILE_RE.match(n) and n.endswith(".jsonl")], reverse=True)
            if cands:
                path = os.path.join(LIVE_DIR, cands[0])
        except OSError:
            path = None
    if not path:
        return None
    row = None
    try:
        st = os.stat(path)
        tkey = (path, st.st_size, st.st_mtime_ns, source)
        file_age = round(max(0.0, time.time() - st.st_mtime), 2)
    except OSError:
        tkey = (path, 0, 0, source)
        file_age = None
    if TEL_CACHE.get("key") == tkey:
        row = TEL_CACHE.get("row")
    else:
        for ln in reversed(UP.tail_lines(path, 80, max_bytes=262144)):
            try:
                d = json.loads(ln)
            except Exception:
                continue
            if isinstance(d, dict) and d.get("i") is not None and ("pos" in d or "cds" in d):
                row = d
                break
        TEL_CACHE.update(key=tkey, row=row, source=source)
    if row is None:
        return None
    out = {k: row.get(k) for k in ("i", "t", "hpr", "hp", "hmax", "hpsrc", "pos", "aid", "dist", "rd",
                                    "cds", "cdo", "dead", "ninja", "ninja_name", "ninfp") if k in row}
    # 逐回合忍者名：row.ninja 每拍刷新，但文件 meta 只记录开局双方；前端优先用它
    nja = row.get("ninja") or []
    if isinstance(nja, (list, tuple)) and len(nja) >= 2:
        out["ninja_name"] = [_ninja_name_of(nja[0]) or str(nja[0] or ""),
                             _ninja_name_of(nja[1]) or str(nja[1] or "")]
    out["file"] = os.path.basename(path)
    out["source"] = source
    out["age"] = file_age
    hpr = row.get("hpr") or []
    if isinstance(hpr, (list, tuple)) and len(hpr) >= 2:
        out["hp_self_pct"] = hpr[0]
        out["hp_opp_pct"] = hpr[1]
    return out


def overview():
    items, images = scan_cached(max_age=8.0)
    ls = UP.read_json(LIVE_STATUS, {}) or {}
    ai = UP.read_json(AI_STATUS, {}) or {}
    emu = any(("dnplayer" in k or "ldplayer" in k or "hd-player" in k) for k in images)
    game_pid = ls.get("game_pid")
    return {
        "ok": True,
        "now": time.time(), "now_str": now_str(),
        "server_pid": os.getpid(),
        "emulator": emu, "game_alive": bool(game_pid and UP.pid_alive(game_pid)),
        "processes": {n: proc_info(n) for n in ("collector", "ai", "hud")},
        "scripts": items,
        "live": ls,
        "ai": ai,
        "telemetry": live_telemetry(),
        "recent": list_recent(),
        "dataset": dataset_summary(),
        "models": list_models(),
        "settings": read_settings(),
        "job": job_snapshot(60),
        "harvest": harvest_status(),
        "knowledge": KS.summary(),
        "knowledge_extract": KE.status(),
        "events": list(EVENTS)[-30:],
        "discard_dir": os.path.relpath(DISCARD_DIR, ROOT).replace("\\", "/"),
    }


def logs_payload(n=200):
    with EVENTS_LOCK:
        ev = list(EVENTS)[-n:]
    return {"ok": True, "now_str": now_str(), "events": ev,
            "job": job_snapshot(400), "live": UP.read_json(LIVE_STATUS, {}) or {},
            "ai": UP.read_json(AI_STATUS, {}) or {}}


# ---------------- HTTP ----------------
class Handler(BaseHTTPRequestHandler):
    server_version = "NarutoUIConsole/1.0"

    def log_message(self, fmt, *args):
        pass

    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False)
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except Exception:
            pass

    def _json_body(self):
        try:
            ln = int(self.headers.get("Content-Length") or 0)
        except Exception:
            ln = 0
        if ln <= 0:
            return {}
        raw = self.rfile.read(min(ln, 2 * 1024 * 1024))
        try:
            d = json.loads(raw.decode("utf-8", "replace"))
            return d if isinstance(d, dict) else {}
        except Exception:
            return {}

    def _not_found(self):
        self._send(404, {"ok": False, "error": "not found"})

    def do_GET(self):
        try:
            u = urlparse(self.path)
            path = u.path
            if path in ("/", "/index.html"):
                return self._static("index.html", "text/html; charset=utf-8")
            if path == "/app.css":
                return self._static("app.css", "text/css; charset=utf-8")
            if path == "/app.js":
                return self._static("app.js", "application/javascript; charset=utf-8")
            if path == "/favicon.ico":
                return self._send(204, b"")
            if path == "/api/health":
                return self._send(200, {"ok": True, "now_str": now_str(), "pid": os.getpid()})
            if path == "/api/overview":
                return self._send(200, overview())
            if path == "/api/logs":
                qs = parse_qs(u.query)
                n = 200
                if "n" in qs:
                    try:
                        n = max(10, min(1500, int(qs["n"][0])))
                    except Exception:
                        pass
                return self._send(200, logs_payload(n))
            if path == "/api/recent":
                return self._send(200, {"ok": True, "recent": list_recent()})
            if path == "/api/knowledge":
                p = KS.payload(); p["extract"] = KE.status()
                return self._send(200, p)
            return self._not_found()
        except Exception as e:
            event("GET %s 异常：%r" % (self.path, e), "err")
            traceback.print_exc()
            self._send(500, {"ok": False, "error": repr(e)})

    def _static(self, name, ctype):
        fp = os.path.join(ASSETS, name)
        try:
            with open(fp, "rb") as f:
                data = f.read()
            return self._send(200, data, ctype)
        except OSError:
            return self._send(404, "asset missing: %s" % name, "text/plain; charset=utf-8")

    def do_POST(self):
        try:
            path = urlparse(self.path).path
            body = self._json_body()
            if path == "/api/collector/start":
                return self._send(200, ensure_collector())
            if path == "/api/collector/stop":
                return self._send(200, stop_collector())
            if path == "/api/ai/start":
                r = ensure_collector()
                if not r.get("ok"):
                    return self._send(409, r)
                res = ensure_ai_start(body)
                if r.get("already") is False:
                    res["collector_started"] = True
                return self._send(200 if res.get("ok") else 409, res)
            if path == "/api/ai/stop":
                return self._send(200, stop_ai())
            if path == "/api/hud/start":
                return self._send(200, ensure_hud_start())
            if path == "/api/hud/stop":
                return self._send(200, stop_hud())
            if path == "/api/harvest/start":
                mv = body.get("min_views")
                try:
                    mv = int(mv) if mv is not None else None
                except Exception:
                    mv = None
                return self._send(200, start_harvest(mv))
            if path == "/api/harvest/stop":
                return self._send(200, stop_harvest())
            if path == "/api/knowledge/add":
                try:
                    e = KS.add_entry(body.get("text"), category=body.get("category"),
                                     subject=body.get("subject"), summary_text=body.get("summary"),
                                     tags=body.get("tags"))
                except ValueError as ex:
                    return self._send(400, {"ok": False, "error": str(ex)})
                event("知识库新增 %s：%s" % (KS.CATEGORIES.get(e.get("category"), e.get("category")), e.get("summary") or e.get("text", "")[:40]))
                return self._send(200, {"ok": True, "entry": e, "knowledge": KS.payload()})
            if path == "/api/knowledge/update":
                try:
                    e = KS.update_entry(body.get("id"), body)
                except ValueError as ex:
                    return self._send(400, {"ok": False, "error": str(ex)})
                event("知识库更新 %s" % e.get("id"))
                return self._send(200, {"ok": True, "entry": e, "knowledge": KS.payload()})
            if path == "/api/knowledge/delete":
                try:
                    r = KS.delete_entry(body.get("id"))
                except ValueError as ex:
                    return self._send(400, {"ok": False, "error": str(ex)})
                event("知识库删除 %s" % body.get("id"))
                return self._send(200, {"ok": True, "knowledge": KS.payload()})
            if path == "/api/knowledge/approve":
                try:
                    e = KS.approve_entry(body.get("id"))
                except ValueError as ex:
                    return self._send(400, {"ok": False, "error": str(ex)})
                event("知识库通过 %s：%s" % (e.get("id"), e.get("summary") or e.get("subject") or ""))
                p = KS.payload(); p["extract"] = KE.status()
                return self._send(200, {"ok": True, "entry": e, "knowledge": p})
            if path == "/api/knowledge/reject":
                try:
                    e = KS.reject_entry(body.get("id"))
                except ValueError as ex:
                    return self._send(400, {"ok": False, "error": str(ex)})
                event("知识库拒绝 %s" % e.get("id"))
                p = KS.payload(); p["extract"] = KE.status()
                return self._send(200, {"ok": True, "entry": e, "knowledge": p})
            if path == "/api/knowledge/extract":
                try:
                    ms = max(1, min(50, int(body.get("max_sessions", 8))))
                    mg = max(1, min(20, int(body.get("max_groups", 6))))
                except Exception:
                    ms, mg = 8, 6
                r = KE.start_async(trigger="manual", max_sessions=ms, max_groups=mg)
                event("知识库手动提取：%s" % ("已启动" if r.get("started") else "已有任务在运行"))
                return self._send(200, {"ok": True, "extract": r.get("status") or KE.status(), "already": bool(r.get("already"))})
            if path == "/api/games/discard":
                files = body.get("files") or ([body["file"]] if body.get("file") else [])
                return self._send(200, discard_games(files, body.get("reason", "")))
            if path == "/api/games/restore":
                files = body.get("files") or ([body["file"]] if body.get("file") else [])
                return self._send(200, restore_games(files))
            if path == "/api/dataset/build":
                return self._send(200, start_dataset_build())
            if path == "/api/train/start":
                s = read_settings()
                epochs = body.get("epochs", s.get("train_epochs", 45))
                r = start_train(epochs)
                return self._send(200 if r.get("ok") else 409, r)
            if path == "/api/settings":
                cur = save_settings(body)
                return self._send(200, {"ok": True, "settings": cur})
            if path == "/api/open":
                target = str(body.get("target") or "")
                mp = {"live": LIVE_DIR, "discarded": DISCARD_DIR, "data": DATA_DIR,
                      "ckpt": CKPT_DIR, "reports": os.path.join(ROOT, "reports"),
                      "root": ROOT, "tmp": TMP_DIR}
                if target not in mp:
                    return self._send(400, {"ok": False, "error": "未知目录"})
                os.makedirs(mp[target], exist_ok=True)
                try:
                    os.startfile(mp[target])  # type: ignore[attr-defined]
                except Exception:
                    subprocess.Popen(["explorer", mp[target]])
                return self._send(200, {"ok": True, "msg": "已打开 %s" % mp[target]})
            return self._not_found()
        except Exception as e:
            event("POST %s 异常：%r" % (self.path, e), "err")
            traceback.print_exc()
            self._send(500, {"ok": False, "error": repr(e)})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8772)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--open", type=int, default=1)
    a = ap.parse_args()
    os.makedirs(LIVE_DIR, exist_ok=True)
    os.makedirs(MODELS_DIR, exist_ok=True)
    os.makedirs(TMP_DIR, exist_ok=True)
    saved = UP.read_json(LAST_JOB_FILE, None)
    if isinstance(saved, dict) and saved.get("lines"):
        with JOB_LOCK:
            JOB.update(id=saved.get("id"), kind=saved.get("kind"), running=False,
                       ok=saved.get("ok"), msg="上次：%s" % saved.get("msg"),
                       lines=list(saved.get("lines") or [])[-300:],
                       finished=saved.get("finished"), started=None, cmd=None)
    t = threading.Thread(target=scan_loop, daemon=True)
    t.start()
    try:
        httpd = ThreadingHTTPServer((a.host, a.port), Handler)
    except OSError as e:
        print("端口 %d 无法监听：%r" % (a.port, e))
        # 端口已占用时，探测是否已有控制台在跑
        try:
            import urllib.request
            with urllib.request.urlopen("http://%s:%d/api/health" % (a.host, a.port), timeout=2) as r:
                if r.status == 200:
                    if a.open:
                        webbrowser.open("http://%s:%d/" % (a.host, a.port))
                    return 0
        except Exception:
            pass
        return 2
    url = "http://%s:%d/" % (a.host, a.port)
    print("火影 AI 控制台已启动：%s" % url, flush=True)
    event("控制台启动 %s" % url)
    if a.open:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("收到 Ctrl-C，退出控制台（采集器/AI 子进程保持运行）", flush=True)
    finally:
        httpd.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
