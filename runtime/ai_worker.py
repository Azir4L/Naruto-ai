# -*- coding: utf-8 -*-
"""ai_worker.py —— 控制台用的对战 AI 接入进程（自动检测对局 → 观测 → BC 模型 → 按键）。

设计：
  * 只作为 live_collect 的旁路消费者：tail 最新的 .cap/live/live-*.jsonl，
    不读内存、不建链，不与采集器抢资源。
  * live_status.json 的 state 变成 recording 时自动接入；对局结束/采集停止时
    松开自己按住的键并回到待命，下一局自动再次接入。
  * 观测唯一走 runtime/obs_spec.obs_row(dim=35, state=...) —— 与离线建集同一口径。
  * 模型 ckpt 必须是 in_dim=35（24 基础 + 10 CD + 替身），动作 0..16 与 live_to_npz 一致。
  * mode=observe 只推理写状态，不发送任何按键；mode=control 才注入。
  * 输入默认走 adb_act（guest 触摸，不依赖模拟器窗口焦点）；NRT_AI_INPUT=keyboard 可回退 nrt_keys。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if HERE not in sys.path:
    sys.path.insert(0, HERE)
if os.path.join(ROOT, "train") not in sys.path:
    sys.path.insert(0, os.path.join(ROOT, "train"))

import obs_spec as OBS
import obs_contract as OC
import ninja_identity as NI
import item_identity as II
import action_history as AH
import hud_read as HR
import nrt_keys as K
import knowledge_store as KS

ACTION_NAMES = ["N", "NE", "E", "SE", "S", "SW", "W", "NW", "still",
                "attack", "skill1", "skill2", "skill3", "substitute",
                "extra", "summon", "scroll"]
KEY_OF_ACTION = {9: "J", 10: "U", 11: "I", 12: "O", 13: "SPACE",
                 14: "I", 15: "L", 16: "K"}
CD_OF_ACTION = {10: "skill1", 11: "skill2", 12: "skill3", 13: "sub",
                14: "skill2", 15: "summon", 16: "scroll", 9: "attack"}


def _now_str():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def log(msg):
    print("[%s] %s" % (_now_str(), msg), flush=True)


def atomic_write_json(path, obj):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    data = json.dumps(obj, ensure_ascii=False)
    last = None
    # Windows 上读者短暂打开目标文件时 os.replace 会抛 PermissionError(13)；
    # 固定 tmp 名还会让并发写互相踩。改成唯一 tmp + 短重试，写状态失败绝不拖死 AI。
    for attempt in range(8):
        tmp = "%s.%d.%d.tmp" % (path, os.getpid(), attempt)
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                f.write(data)
                f.flush()
            for i in range(12):
                try:
                    os.replace(tmp, path)
                    return
                except PermissionError as e:
                    last = e
                    time.sleep(0.006 + 0.003 * i)
            raise last or PermissionError(path)
        except OSError as e:
            last = e
            try:
                if os.path.exists(tmp):
                    os.remove(tmp)
            except OSError:
                pass
            time.sleep(0.02 + 0.01 * attempt)
    raise last or OSError("atomic_write_json failed: %s" % path)


def read_json(path, default=None):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def load_model(ckpt):
    import torch
    sd = torch.load(ckpt, map_location="cpu", weights_only=False)
    if isinstance(sd, dict) and "state_dict" in sd and isinstance(sd["state_dict"], dict):
        sd = sd["state_dict"]
    w = sd.get("trunk.0.weight")
    if w is None or getattr(w, "dim", lambda: 0)() != 2:
        raise SystemExit("权重格式不对：缺少 trunk.0.weight")
    in_dim, hidden = int(w.shape[1]), int(w.shape[0])
    n_cls = int(sd["pi.weight"].shape[0])
    meta = {}
    try:
        with open(ckpt + ".meta.json", encoding="utf-8") as f:
            meta = json.load(f)
    except Exception:
        meta = {}
    ninja_dim = int(meta.get("ninja_dim") or 0)
    ninja_vocab = None
    if ninja_dim > 0:
        ninja_vocab = [str(x) for x in (meta.get("ninja_vocab") or [])]
        if ninja_dim != len(ninja_vocab) + 1:
            raise SystemExit("模型 meta 的忍者词表不一致：ninja_dim=%d vocab=%d"
                             % (ninja_dim, len(ninja_vocab)))
    extra_dim = int(meta.get("extra_dim") or 0)
    scroll_vocab = [str(x) for x in (meta.get("scroll_vocab") or [])]
    summon_vocab = [str(x) for x in (meta.get("summon_vocab") or [])]
    sfd = int(meta.get("scroll_feat_dim") or II.SCROLL_FEAT_DIM)
    smd = int(meta.get("summon_feat_dim") or II.SUMMON_FEAT_DIM)
    if extra_dim > 0:
        want_extra = sfd + smd + len(scroll_vocab) + len(summon_vocab) + 2
        if extra_dim != want_extra:
            raise SystemExit("模型 meta 的秘卷/通灵维度不一致：extra_dim=%d want=%d"
                             % (extra_dim, want_extra))
    action_dim = int(meta.get("action_feat_dim") or 0)
    if action_dim not in (0, AH.ACTION_DIM_V1, AH.ACTION_DIM_V2, AH.ACTION_DIM_V3, AH.ACTION_DIM_V4, AH.ACTION_DIM_V5, AH.ACTION_DIM, AH.ACTION_DIM_HARD):
        raise SystemExit("模型 meta 的 action_feat_dim=%s 不支持（只支持 0、%d、%d、%d、%d、%d 或 %d）" % (action_dim, AH.ACTION_DIM_V1, AH.ACTION_DIM_V2, AH.ACTION_DIM_V3, AH.ACTION_DIM_V4, AH.ACTION_DIM_V5, AH.ACTION_DIM))
    expected = 35 + (ninja_dim if ninja_vocab is not None else 0) + extra_dim + action_dim
    if in_dim != expected:
        raise SystemExit("模型输入 %d 维，与 meta 期望 %d 维不一致（35 状态%s%s%s）"
                         % (in_dim, expected, " + %d 忍者身份" % ninja_dim if ninja_vocab is not None else "",
                            " + %d 秘卷通灵" % extra_dim if extra_dim else "",
                            " + %d 动作历史" % action_dim if action_dim else ""))
    if n_cls < 17:
        raise SystemExit("模型输出 %d 类 < 17，无法覆盖实时动作" % n_cls)
    from train_ppo import PolicyNet
    net = PolicyNet(state_dim=in_dim, num_actions=n_cls, hidden=hidden)
    net.load_state_dict(sd)
    net.eval()
    items = {"dim": extra_dim, "scroll_vocab": scroll_vocab, "summon_vocab": summon_vocab,
             "scroll_feat_dim": sfd, "summon_feat_dim": smd}
    return net, torch, in_dim, n_cls, ninja_vocab, items, action_dim


class LiveTracker(object):
    """只消费采集器落盘的 jsonl，不碰内存。"""

    def __init__(self, ninja_vocab=None, items=None, action_dim=0):
        self.tail = HR.Tail()
        self.session = None
        self.last_i = None
        self.prev_row = None
        self.nh_state = {}
        self.ninja_vocab = ninja_vocab
        self.items = items or {"dim": 0}
        self.action_dim = int(action_dim or 0)
        self.prev_row_obs = None
        self.flow_mem = {}

    def reset_session(self, session):
        self.session = session
        self.last_i = None
        self.prev_row = None
        self.prev_row_obs = None
        self.nh_state = {}
        self.flow_mem = {}

    def next_row(self):
        row, age = self.tail.poll()
        if row is None or age > 2.5:
            return None, age
        if self.session and (not self.tail.path or os.path.basename(self.tail.path) != self.session):
            # tail 可能已切到下一局：不要拿别的对局的行来决策
            return None, age
        i = row.get("i")
        if i is not None and i == self.last_i:
            return None, age
        return row, age

    def observe(self, row):
        v, okpos = OBS.obs_row(row, self.prev_row, dim=35, state=self.nh_state)
        self.prev_row = row
        self.last_i = row.get("i")
        v = np.asarray(v, dtype=np.float32).ravel()
        if self.ninja_vocab is not None:
            v = np.concatenate([v, NI.encode_self_from_row(row, self.ninja_vocab)])
        if int(self.items.get("dim") or 0) > 0:
            blk = II.block_of_row(row, self.items.get("scroll_vocab") or [],
                                  self.items.get("summon_vocab") or [])
            v = np.concatenate([v, blk])
        if self.action_dim == AH.ACTION_DIM_V1:
            v = np.concatenate([v, AH.from_row(row, self.prev_row_obs)])
        elif self.action_dim in (AH.ACTION_DIM_V2, AH.ACTION_DIM_V3, AH.ACTION_DIM_V4, AH.ACTION_DIM_V5, AH.ACTION_DIM, AH.ACTION_DIM_HARD):
            v = np.concatenate([v, AH.from_row_full(row, self.prev_row_obs, self.flow_mem, dim=self.action_dim)])
        self.prev_row_obs = row
        ok24, why = OC.check(v[:24])
        return v, bool(okpos and ok24), why


def cd_ready(row, key):
    """读取我方（cds）某技能的 ready 标记；缺失一律当作 ready（不额外拦截）。"""
    d = (row.get("cds") or {}).get(key)
    if not isinstance(d, (list, tuple)) or len(d) < 3:
        return True
    left = d[0]
    try:
        if float(left) > 0.0:
            return False
    except Exception:
        pass
    return bool(d[2])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ckpt", required=True)
    ap.add_argument("--mode", default="observe", choices=("observe", "control"))
    ap.add_argument("--status", default=os.path.join(ROOT, "models", "ai_status.json"))
    ap.add_argument("--stop-file", default=os.path.join(ROOT, ".tmp", "ui_ai.stop"))
    ap.add_argument("--interval", type=float, default=0.08)
    ap.add_argument("--gate-cd", type=int, default=1)
    ap.add_argument("--advice-log", default="", help="DAgger 纠正记录 jsonl 路径（空=不记录；建议 .tmp/_dagger_advice.jsonl）")
    a = ap.parse_args()

    status = {
        "updated": time.time(), "updated_local": _now_str(), "pid": os.getpid(),
        "running": True, "state": "starting", "mode": a.mode,
        "ckpt": os.path.abspath(a.ckpt), "ckpt_name": os.path.basename(a.ckpt),
        "session": None, "reason": "启动中", "action": None, "action_name": "",
        "gated": False, "confidence": None, "top3": [], "fps": 0.0,
        "decisions": 0, "attached_at": None, "last_decision_t": None,
        "knowledge": {"count": 0, "active": 0, "rules": 0, "model": KS.MODEL},
    }

    def write_status(force=False):
        nonlocal _last_write
        nonlocal _last_status_err
        now = time.time()
        if not force and now - _last_write < 0.35:
            return
        status["updated"] = now
        status["updated_local"] = _now_str()
        try:
            atomic_write_json(a.status, status)
            _last_status_err = 0.0
        except Exception as e:
            if now - _last_status_err > 10.0:
                log("状态写入失败（忽略，不中断 AI）：%r" % (e,))
                _last_status_err = now
            return
        _last_write = now

    _last_write = 0.0
    _last_status_err = 0.0

    try:
        net, torch, in_dim, n_cls, ninja_vocab, items, action_dim = load_model(a.ckpt)
    except SystemExit as e:
        status.update(state="error", running=False, reason=str(e))
        atomic_write_json(a.status, status)
        log("载入失败：%s" % e)
        return 2
    except Exception as e:
        status.update(state="error", running=False, reason="载入模型失败：%r" % (e,))
        atomic_write_json(a.status, status)
        log("载入失败：%r" % (e,))
        return 2

    log("已载入 %s  in_dim=%d  classes=%d  ninja=%s  items=%s  actions=%d  mode=%s"
        % (a.ckpt, in_dim, n_cls,
           ("%d 维/%d 个 resID" % (len(ninja_vocab) + 1, len(ninja_vocab))) if ninja_vocab is not None else "off",
           ("%d 维/scroll %d/summon %d" % (items.get("dim", 0), len(items.get("scroll_vocab") or []),
                                             len(items.get("summon_vocab") or []))) if items.get("dim") else "off",
           action_dim, a.mode))
    tracker = LiveTracker(ninja_vocab=ninja_vocab, items=items, action_dim=action_dim)
    kb_pack = KS.load_compiled()
    kb_last_check = 0.0
    status["knowledge"] = {"count": kb_pack.get("count", 0), "active": kb_pack.get("active", 0),
                           "rules": len(kb_pack.get("rules") or []), "model": KS.MODEL,
                           "updated": kb_pack.get("updated_str") or ""}
    log("知识库：%d 条有效 / %d 条 / %d 条提示规则（%s）"
        % (kb_pack.get("active", 0), kb_pack.get("count", 0), len(kb_pack.get("rules") or []), KS.MODEL))
    st_path = os.path.join(ROOT, "models", "live_status.json")
    held_keys = set()          # 当前 AI 按住的移动键
    held_dir = None
    last_tap_t = {}
    ACT = None
    if os.environ.get("NRT_AI_INPUT", "adb").lower() != "keyboard":
        try:
            import adb_act as _AB
            ACT = _AB.AdbActClient()
            log("输入通道：adb 触摸（后台可用，不依赖窗口焦点）")
        except Exception as e:
            log("adb 输入初始化失败，回退键盘：%r" % (e,))
    if ACT is None:
        log("输入通道：nrt_keys 键盘（需模拟器窗口在前台）")
    status["input"] = "adb" if ACT is not None else "keyboard"
    last_wake = 0.0
    decisions = 0
    fps_t0 = time.time()
    fps_n = 0
    fps_val = 0.0
    control_ever = False

    def release_move():
        nonlocal held_keys, held_dir
        if ACT is not None:
            try:
                ACT.send("move 8")
            except Exception:
                pass
        for k in list(held_keys):
            try:
                K.up(k)
            except Exception:
                pass
        held_keys = set()
        held_dir = None

    def release_everything():
        release_move()
        if ACT is not None:
            try:
                ACT.send("release")
            except Exception:
                pass

    status["state"] = "waiting"
    status["reason"] = "等待采集器启动"
    write_status(force=True)

    try:
        while True:
            if os.path.exists(a.stop_file):
                try:
                    os.remove(a.stop_file)
                except OSError:
                    pass
                log("收到停止信号，退出")
                break

            ls = read_json(st_path, {}) or {}
            now = time.time()
            lp = ls.get("collector_pid")
            alive = False
            if lp:
                try:
                    import ui_proc
                    alive = ui_proc.pid_alive(lp)
                except Exception:
                    alive = True
            recording = bool(ls.get("recording")) and ls.get("state") == "recording"
            fresh = (now - float(ls.get("updated") or 0)) < 8.0
            session = ls.get("session")

            if not alive or not fresh:
                if tracker.session or held_keys or held_dir is not None:
                    release_everything()
                    tracker.reset_session(None)
                    log("采集器离线 → 松开按键并待命")
                status.update(state="waiting", reason="等待采集器启动", session=None)
                write_status()
                time.sleep(max(0.15, a.interval))
                continue

            if not recording:
                if tracker.session or held_keys or held_dir is not None:
                    release_everything()
                    tracker.reset_session(None)
                    status["session"] = None
                    log("对局结束 / 采集待机 → 松开按键并待命")
                # 训练场冷启动：采集器 confirm_live 要求状态变化才开录，而 AI 不在录时又不会出手。
                # 控制模式下由 AI 自己打一记 0.25s 的左右抖动，打破僵局；只对「已有 pm、没场景表」用。
                _pr = ls.get("probe") or {}
                if (ACT is not None and a.mode == "control" and ls.get("state") == "idle_frozen"
                        and _pr.get("pms") and int(_pr.get("tabs") or 0) == 0):
                    now_w = time.time()
                    if now_w - last_wake >= 2.5:
                        last_wake = now_w
                        try:
                            ACT.send("move %d" % (2 if int(now_w // 2.5) % 2 == 0 else 6))
                            time.sleep(0.25)
                            ACT.send("move 8")
                        except Exception as e:
                            log("冷启动抖动失败：%r" % (e,))
                status.update(state="waiting", reason="等待对局开始", session=None)
                write_status()
                time.sleep(max(0.12, a.interval))
                continue

            # 新对局开始 → 接入
            if tracker.session != session:
                release_everything()
                tracker.reset_session(session)
                status.update(state="attached", session=session,
                              reason="已接入当前对局", attached_at=_now_str(),
                              decisions=0, last_decision_t=None)
                decisions = 0
                fps_t0 = time.time(); fps_n = 0
                log("★ 检测到对局 → 接入 (%s) mode=%s" % (session, a.mode))
                write_status(force=True)

            row, age = tracker.next_row()
            if row is None:
                # 采集器说在录，但这一拍还没到 / 暂时没新行
                status["state"] = "attached"
                status["reason"] = "已接入，等待下一拍"
                # 行太久没更新 → 松键
                if (held_keys or held_dir is not None) and age > 2.5:
                    release_everything()
                write_status()
                time.sleep(a.interval)
                continue

            v, ok, why = tracker.observe(row)
            if not ok:
                status["reason"] = "坐标/观测无效，跳过这一拍"
                write_status()
                time.sleep(a.interval)
                continue

            if time.time() - kb_last_check >= 1.5:
                kb_last_check = time.time()
                kb_pack = KS.load_compiled()
                status["knowledge"] = {"count": kb_pack.get("count", 0), "active": kb_pack.get("active", 0),
                                       "rules": len(kb_pack.get("rules") or []), "model": KS.MODEL,
                                       "updated": kb_pack.get("updated_str") or ""}
            kb_bias = KS.bias_for_row(row, kb_pack)
            with torch.no_grad():
                lg, _ = net(torch.from_numpy(v).unsqueeze(0))
                if any(abs(float(x)) > 1e-6 for x in kb_bias):
                    lg = lg + torch.tensor(kb_bias, dtype=lg.dtype).unsqueeze(0)
                probs = torch.softmax(lg[:, :17], dim=1)[0].cpu().numpy()
            order = np.argsort(-probs)
            action = int(order[0])
            conf = float(probs[action])
            top3 = [[int(k), ACTION_NAMES[int(k)], round(float(probs[int(k)]), 4)] for k in order[:3]]
            raw_action = action
            gated = False

            if a.mode == "control":
                if action in CD_OF_ACTION and a.gate_cd:
                    if not cd_ready(row, CD_OF_ACTION[action]):
                        gated = True
                        # CD 没好：近身退回普攻（普攻可用时），否则原地
                        dist = row.get("dist")
                        atk_ok = cd_ready(row, "attack")
                        try:
                            near = dist is not None and float(dist) < 3.5
                        except Exception:
                            near = False
                        action = 9 if (near and atk_ok) else 8
                control_ever = True
                if action < 8:
                    if held_dir != action:
                        if ACT is not None:
                            ACT.send("move %d" % action)
                            held_keys = set()
                        else:
                            want = set(K.DIR_KEYS[action])
                            for k in list(held_keys - want):
                                try:
                                    K.up(k)
                                except Exception:
                                    pass
                            for k in sorted(want - held_keys):
                                try:
                                    K.down(k)
                                except Exception:
                                    pass
                            held_keys = want
                        held_dir = action
                elif action == 8:
                    release_move()
                else:
                    release_move()
                    # 同一离散动作去抖：同一动作 0.18s 内只发一次
                    t_now = time.time()
                    if t_now - last_tap_t.get(action, -99.0) >= 0.18:
                        if ACT is not None:
                            # extra(14) 与 skill2 是同一个按钮；其余 -> BTN_POS
                            btn = {9: 0, 10: 1, 11: 2, 12: 3, 13: 4,
                                   14: 2, 15: 6, 16: 7}.get(action)
                            if btn is not None:
                                try:
                                    ACT.send("tap %d" % btn)
                                except Exception as e:
                                    log("adb 触摸注入失败 btn=%s：%r" % (btn, e))
                            last_tap_t[action] = t_now
                        else:
                            key = KEY_OF_ACTION.get(action)
                            if key:
                                try:
                                    K.tap(key, 0.05)
                                except Exception as e:
                                    log("按键注入失败 %s：%r" % (key, e))
                                last_tap_t[action] = t_now

            decisions += 1
            fps_n += 1
            el = time.time() - fps_t0
            if el >= 1.0:
                fps_val = fps_n / el
                fps_n = 0
                fps_t0 = time.time()
            status.update(
                state="attached", reason="AI 决策中", action=action,
                action_name=ACTION_NAMES[action], raw_action=raw_action,
                gated=gated, confidence=round(conf, 4), top3=top3,
                decisions=decisions, fps=round(fps_val, 2),
                last_decision_t=time.time(),
                last_decision_local=_now_str(),
                last_row_i=row.get("i"),
                hp_self=(row.get("hpr") or [None, None])[0],
                hp_opp=(row.get("hpr") or [None, None])[1],
                rd=row.get("rd"),
            )
            write_status(force=True)

            # DAgger 纠正记录：AI 在 control 模式下每拍写出 (row_i, AI 选的动作)；真人同时操作时
            # 其动作事件由侧车 live-*.input.jsonl 记录，离线按 t 对齐即可得到 (s, a_ai, a_human)。
            if a.advice_log and a.mode == "control":
                try:
                    rec = {"t": time.time(), "row_i": row.get("i"), "row_t": row.get("t"),
                           "session": session, "rd": row.get("rd"),
                           "ai_action": int(action), "ai_raw_action": int(raw_action),
                           "ai_conf": round(float(conf), 4), "gated": bool(gated),
                           "ai_top3": top3}
                    with open(a.advice_log, "a", encoding="utf-8") as _f:
                        _f.write(json.dumps(rec, ensure_ascii=False) + "\n")
                except Exception as _e:
                    log("advice 写入失败：%r" % (_e,))

            # 若一局里用户切换模式文件不存在，循环检测停止文件即可
            time.sleep(a.interval)

    except KeyboardInterrupt:
        log("KeyboardInterrupt")
    except Exception as e:
        status.update(state="error", reason="运行异常：%r" % (e,))
        log("运行异常：%r" % (e,))
        try:
            atomic_write_json(a.status, status)
        except Exception:
            pass
        release_everything()
        return 1
    finally:
        if control_ever:
            release_everything()
        status.update(running=False, state="stopped", reason="已停止",
                      updated=time.time(), updated_local=_now_str())
        try:
            atomic_write_json(a.status, status)
        except Exception as e:
            log("退出状态写入失败：%r" % (e,))
        log("已退出")
    return 0


if __name__ == "__main__":
    sys.exit(main())
