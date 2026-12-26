# -*- coding: utf-8 -*-
"""ds_meta —— npz / ckpt 的元数据侧车 + 加载一致性自检。

背景：此前多次「静默失效」（训练用了错的 col38 口径、加载了维度不符的
ckpt 却不报错），根因是 npz 里只有 states/actions 等数组、没有任何超参
元数据。本模块在数据文件旁边写 `<path>.meta.json`，并提供 check_* 硬失败。

项目惯例：**硬失败优于静默** —— 一切不一致直接 raise SystemExit。

注意：train_bc_num.py 保存的是 `torch.save(net.state_dict(), path)`（只有
state_dict），所以 check_ckpt **绝不 torch.load 整个对象**，只读元数据侧车
（如需实测维度，由调用方先用「第一个二维权重 shape[1]」的 bc_actor 惯例
自行推断，再传给 write_ckpt_meta）。

用法：
    py runtime/ds_meta.py          # 自检 main，打印 PASS/FAIL
    from ds_meta import write_npz_meta, check_npz, write_ckpt_meta, check_ckpt
"""

import io
import json
import os
import subprocess
import sys
import time


def _git_short_hash(cwd=None):
    """从 cwd（默认调用方工作目录，其次模块目录）向上找 git 仓库取 HEAD 短哈希。

    NA 目录本身不是 git 仓库（`git rev-parse --show-toplevel` 逐层测过均 fatal:
    not a git repository），所以正常情况下返回 None —— 这是如实记录，不是故障。
    """
    for d in [os.getcwd() if cwd is None else cwd,
              os.path.dirname(os.path.abspath(__file__))]:
        d = os.path.abspath(d)
        for _ in range(8):
            if os.path.exists(os.path.join(d, ".git")):
                try:
                    out = subprocess.run(
                        ["git", "rev-parse", "--short", "HEAD"],
                        cwd=d, capture_output=True, text=True, timeout=10)
                    if out.returncode == 0:
                        return out.stdout.strip() or None
                except Exception:
                    pass
                return None
            parent = os.path.dirname(d)
            if parent == d:
                break
            d = parent
    return None


def _now():
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def _write_json(path, obj):
    """本机 PS 5.1 写 UTF8 带 BOM，必须用 Python + io.open 写（newline='\n'）。"""
    with io.open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
        f.write("\n")


def _read_json(path):
    try:
        with io.open(path, "r", encoding="utf-8-sig") as f:
            return json.load(f)
    except Exception:
        return None


# ---------------------------------------------------------------- npz 侧车 --

def write_npz_meta(npz_path, **fields):
    """在 npz 旁边写 <npz_path>.meta.json。

    固定字段：file / states_shape / actions_len(含 actions_shape) / classes /
    n_groups / flags / git / timestamp。其余经 **fields 原样合并（后者优先）。
    npz 里没有的数组（如 rewards/groups）对应字段写 null，不瞎编。
    """
    import numpy as np

    data = np.load(npz_path, allow_pickle=False)
    keys = set(data.files)
    S = data["states"] if "states" in keys else None
    A = data["actions"] if "actions" in keys else None
    G = data["groups"] if "groups" in keys else None

    classes = None
    if A is not None:
        try:
            classes = sorted(int(x) for x in np.unique(np.asarray(A).ravel()).tolist())
        except Exception:
            classes = sorted(set(np.asarray(A).ravel().tolist()))

    n_groups = None
    if G is not None:
        try:
            n_groups = int(np.unique(np.asarray(G).ravel()).shape[0])
        except Exception:
            n_groups = int(np.unique(np.asarray(G).astype(str)).shape[0])

    meta = {
        "file": os.path.basename(str(npz_path)),
        "states_shape": [int(x) for x in S.shape] if S is not None else None,
        "actions_shape": [int(x) for x in np.asarray(A).shape] if A is not None else None,
        "actions_len": int(A.shape[0]) if A is not None else None,
        "classes": classes,
        "n_classes": (len(classes) if classes is not None else None),
        "n_groups": n_groups,
        "flags": dict(fields.pop("flags", {}) or {}),
        "git": _git_short_hash(),
        "timestamp": _now(),
        "keys": sorted(keys),
    }
    meta.update(fields)  # 调用方任意附加字段（附加字段优先）

    out_path = str(npz_path) + ".meta.json"
    _write_json(out_path, meta)
    return out_path


def read_npz_meta(npz_path):
    """返回 meta dict；侧车不存在/损坏返回 None。"""
    return _read_json(str(npz_path) + ".meta.json")


def check_npz(npz_path, expect=None):
    """npz 元数据一致性检查；不一致 raise SystemExit（硬失败优于静默）。

    检查项：
      - 侧车存在（没有 → SystemExit "meta-missing"）
      - states.shape[0] == actions 长度 == groups 长度
      - states.shape[1] == expect["in_dim"]（若给了）
    """
    import numpy as np

    meta = read_npz_meta(npz_path)
    if meta is None:
        raise SystemExit("[ds_meta] meta-missing: %s（先用 write_npz_meta 补侧车）"
                         % (str(npz_path) + ".meta.json"))
    data = np.load(npz_path, allow_pickle=False)
    keys = set(data.files)
    S = data["states"] if "states" in keys else None
    A = data["actions"] if "actions" in keys else None
    G = data["groups"] if "groups" in keys else None

    n_states = int(S.shape[0]) if S is not None else None
    n_actions = int(A.shape[0]) if A is not None else None
    n_groups_rows = int(G.shape[0]) if G is not None else None

    if n_states is not None and n_actions is not None and n_states != n_actions:
        raise SystemExit("[ds_meta] npz 维度不一致: states=%d vs actions=%d (%s)"
                         % (n_states, n_actions, os.path.basename(str(npz_path))))
    if n_states is not None and n_groups_rows is not None and n_states != n_groups_rows:
        raise SystemExit("[ds_meta] npz 维度不一致: states=%d vs groups=%d (%s)"
                         % (n_states, n_groups_rows, os.path.basename(str(npz_path))))

    if S is not None:
        in_dim = int(S.shape[1])
        exp_in_dim = None
        if isinstance(expect, dict):
            exp_in_dim = expect.get("in_dim", expect.get("dim"))
        elif isinstance(expect, int):
            exp_in_dim = expect
        if exp_in_dim is not None and in_dim != int(exp_in_dim):
            raise SystemExit("[ds_meta] npz in_dim 不符: 实际 states.shape[1]=%d "
                             "期望 in_dim=%s (%s)"
                             % (in_dim, exp_in_dim, os.path.basename(str(npz_path))))
    return meta


# --------------------------------------------------------------- ckpt 侧车 --

def write_ckpt_meta(ckpt_path, in_dim, n_cls, obs_ver, flags=None):
    """在 ckpt 旁边写 <ckpt_path>.meta.json。

    in_dim/n_cls/obs_ver 必填（in_dim 用 states.shape[1] 或第一个二维权重
    shape[1] 实测取值），flags 记录本次训练开关。
    """
    meta = {
        "file": os.path.basename(str(ckpt_path)),
        "in_dim": int(in_dim),
        "n_cls": int(n_cls),
        "obs_ver": str(obs_ver),
        "flags": dict(flags or {}),
        "git": _git_short_hash(),
        "timestamp": _now(),
    }
    out_path = str(ckpt_path) + ".meta.json"
    _write_json(out_path, meta)
    return out_path


def read_ckpt_meta(ckpt_path):
    """返回 meta dict；侧车不存在/损坏返回 None。"""
    return _read_json(str(ckpt_path) + ".meta.json")


def check_ckpt(ckpt_path, in_dim):
    """ckpt 元数据一致性检查；in_dim 不一致 raise SystemExit。

    只读侧车，绝不 torch.load（state_dict 只有张量、没有超参，读了也白读；
    且 bc_actor.load_net 靠第一个二维权重推断维度，出错就是静默）。
    """
    meta = read_ckpt_meta(ckpt_path)
    if meta is None:
        raise SystemExit("[ds_meta] meta-missing: %s（先用 write_ckpt_meta 补侧车）"
                         % (str(ckpt_path) + ".meta.json"))
    actual = meta.get("in_dim")
    if actual is None:
        raise SystemExit("[ds_meta] ckpt meta 缺 in_dim: %s" % (str(ckpt_path) + ".meta.json"))
    if int(actual) != int(in_dim):
        raise SystemExit("[ds_meta] ckpt in_dim 不符: 权重 in_dim=%s 期望 %d (%s)"
                         % (actual, int(in_dim), os.path.basename(str(ckpt_path))))
    return meta


# -------------------------------------------------------------------- 自检 --

def _selftest():
    import numpy as np
    import tempfile
    import shutil

    tmp = tempfile.mkdtemp(prefix="ds_meta_selftest_")
    results = []

    def record(name, ok, detail=""):
        results.append((name, ok, detail))
        print("  %-34s %s %s" % (name, "PASS" if ok else "FAIL", detail))

    try:
        # --- npz write → read → check ---
        rng = np.random.RandomState(0)
        S = rng.randn(50, 7).astype(np.float32)
        A = rng.randint(0, 3, size=50).astype(np.int64)
        G = np.asarray(["f1#0"] * 30 + ["f2#1"] * 20)
        npz_path = os.path.join(tmp, "t.npz")
        np.savez(npz_path, states=S, actions=A, groups=G)

        p = write_npz_meta(npz_path, flags={"use_obs42": True, "hist": False},
                           note="selftest")
        record("npz.meta.json exists", os.path.exists(p))

        m = read_npz_meta(npz_path)
        ok = (isinstance(m, dict) and m["states_shape"] == [50, 7]
              and m["actions_len"] == 50 and m["classes"] == [0, 1, 2]
              and m["n_groups"] == 2 and m["flags"].get("use_obs42") is True
              and m.get("note") == "selftest" and "timestamp" in m)
        record("read_npz_meta fields", bool(ok),
               "git=%s" % m.get("git"))

        cm = check_npz(npz_path)              # 无 expect 也应通过
        cm = check_npz(npz_path, expect={"in_dim": 7})
        record("check_npz in_dim=7 ok", isinstance(cm, dict))

        # --- npz 反向：in_dim 不符必须 SystemExit ---
        bad = False
        try:
            check_npz(npz_path, expect={"in_dim": 8})
        except SystemExit:
            bad = True
        record("check_npz in_dim=8 raises SystemExit", bad)

        # --- npz 反向：没有 meta 必须 SystemExit(meta-missing) ---
        npz2 = os.path.join(tmp, "nometa.npz")
        np.savez(npz2, states=S, actions=A)
        bad = False
        try:
            check_npz(npz2)
        except SystemExit as e:
            bad = "meta-missing" in str(e)
        record("check_npz meta-missing raises", bad)

        # --- npz 内部一致性反向：states/actions 长度不等必须 SystemExit ---
        npz3 = os.path.join(tmp, "mismatch.npz")
        np.savez(npz3, states=S, actions=A[:30])
        write_npz_meta(npz3, flags={})
        bad = False
        try:
            check_npz(npz3)
        except SystemExit as e:
            bad = "维度不一致" in str(e)
        record("check_npz length mismatch raises", bad)

        # --- ckpt write → read → check（不 torch.load，纯侧车） ---
        ck = os.path.join(tmp, "m.pt")
        with io.open(ck, "wb") as f:
            f.write(b"fake-state-dict-bytes")   # 占位：check_ckpt 不读本体
        write_ckpt_meta(ck, in_dim=70, n_cls=17, obs_ver="42+28(hist)",
                        flags={"fold_actions": True})
        km = read_ckpt_meta(ck)
        ok = (isinstance(km, dict) and km["in_dim"] == 70 and km["n_cls"] == 17
              and km["obs_ver"] == "42+28(hist)" and km["flags"]["fold_actions"] is True)
        record("read_ckpt_meta fields", bool(ok))

        check_ckpt(ck, in_dim=70)
        record("check_ckpt in_dim=70 ok", True)

        bad = False
        try:
            check_ckpt(ck, in_dim=79)
        except SystemExit:
            bad = True
        record("check_ckpt in_dim=79 raises SystemExit", bad)

        bad = False
        try:
            check_ckpt(os.path.join(tmp, "nofile.pt"), in_dim=70)
        except SystemExit as e:
            bad = "meta-missing" in str(e)
        record("check_ckpt meta-missing raises", bad)

        # --- utf-8 无 BOM 验证 ---
        raw = io.open(p, "rb").read()
        record("meta.json no BOM", not raw.startswith(b"\xef\xbb\xbf"))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    n_fail = sum(1 for _, ok, _ in results if not ok)
    print("ds_meta selftest: %d/%d PASS" % (len(results) - n_fail, len(results)))
    if n_fail:
        raise SystemExit("FAIL: %d 项未过" % n_fail)
    print("ALL PASS")


if __name__ == "__main__":
    _selftest()
