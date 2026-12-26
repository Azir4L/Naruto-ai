"""field_norm.py —— 与设备无关的位置/朝向/距离归一化（nrt_env 的唯一坐标入口）

为什么要有这一层
----------------
换设备（云手机 / 真机 / 换个模拟器分辨率）时，真正会变的只有「观测怎么算」
这一层，模型权重本身与设备无关。把坐标换算写死在 nrt_env 里，
等于把设备耦合进了训练契约。

本模块把三件事集中到一处，并全部由实测常量驱动：

  1. 地面平面投影
       缓冲区里的 (x, y, z) 不是「右手世界坐标」。实测（撞墙法，pid 24748/8574 两次）：
         x 轴       = (1, 0, 0)              横向
         地面水平轴 = (0, 1, 1)/√2           同时影响 y 与 z
         高度轴     = (0, 1, -1)/√2          y 与 z 反向
       所以地面平面只有两个独立分量：
         u = x                               横向
         v = (y + z) / √2                    纵深
       这两个分量与 (x,z) 投影不同 —— 旧代码拿 z 当纵深是错的。

  2. 距离
         d = sqrt(Δu² + Δv²) = sqrt(Δx² + ((Δy+Δz)/√2)²)
       旧代码 pos_mem.read() 用的是 sqrt(Δx²+Δz²)，把高度混进去了。

  3. 归一化
        u_n = (u - U_MIN) / (U_MAX - U_MIN) ∈ [0,1]
        v_n = (v - V_MIN) / (V_MAX - V_MIN) ∈ [0,1]
       包围盒来自 models/field_bounds.json（field_bounds.py 实测写入）。
       读不到时退回 docs/FIELD_FALLBACK（依据：实测宽 15.30、两侧对称）。

  4. 朝向
        不要用 opp.x < self.x 这种布尔（只区分左右，且依赖相机视角）。
       改用对手相对方位角，输出 sin/cos 两维连续量：
         ang = atan2(dv, du)        du = u_opp - u_self, dv = v_opp - v_self
       再叠加「自己面朝角」若可得（当前拿不到，按 0 处理，cos/sin 仍有效）。

用法
----
    import field_norm as FN
    FN.reload()                                  # 读 field_bounds.json（可重复调）
    u, v   = FN.uv(self_xyz)
    d      = FN.ground_dist(self_xyz, opp_xyz)
    s, c   = FN.rel_dir(self_xyz, opp_xyz)
    su, sv = FN.norm_uv(self_xyz)
"""
import json
import math
import os

SQ2 = math.sqrt(2.0)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BOUNDS_PATH = os.path.join(ROOT, "models", "field_bounds.json")

# 兜底包围盒 —— 只在 models/field_bounds.json 缺失时使用。
# 依据：2026-11-04 撞墙法实测 x∈[-7.607,+7.693]（宽 15.30），
#   v 方向同场对称，取 ±7.65。注意这是「退化默认值」，
#   一旦跑过 py field_bounds.py 就以实测为准。
FALLBACK = {
    "u_min": -7.607, "u_max": 7.693,
    "v_min": -7.650, "v_max": 7.650,
    "width": 15.300, "depth": 15.300,
    "src": "fallback",
}

BOX = dict(FALLBACK)


def reload(path=None):
    """重新读包围盒。返回实际使用的 dict（带 src 字段）。"""
    global BOX
    p = path or BOUNDS_PATH
    try:
        with open(p, "r", encoding="utf-8") as f:
            d = json.load(f)
        need = ("u_min", "u_max", "v_min", "v_max")
        if all(k in d for k in need) and d["u_max"] > d["u_min"] and d["v_max"] > d["v_min"]:
            BOX = dict(d)
            BOX["src"] = os.path.basename(p)
            return BOX
    except Exception:
        pass
    BOX = dict(FALLBACK)
    return BOX


def uv(p):
    """(x,y,z) -> 地面平面坐标 (u, v)。

    ★★★ 2026-11-12 修（曾经是 `(y+z)/√2`，那是把高度混进了纵深）
    ──────────────────────────────────────────────────────────────
    坐标模型是 **y = z + √2·h**（h = 离地高度），实测证据：
      · 站地上走 N/S：y、z 同向等量变化（prog/calib_yz.py 各 +1.874）；
      · 被击飞：只有 y 变、z 纹丝不动
        （prog/verify_addr.py：self y 2.353→4.192，z 恒 -0.9045）。
    所以 (y+z)/√2 = z + h —— 角色一跳起来，纵深就被算大 h。
    地面时 y==z，`z*√2 == (y+z)/√2`，**与旧值逐位相同**，只有空中才分叉。
    """
    return float(p[0]), float(p[2]) * SQ2


def height_of(p):
    """相对地面高度（站立≈0，浮空为正）。"""
    return (float(p[1]) - float(p[2])) / SQ2


def ground_dist(a, b):
    """地面投影距离（**不含高度**，口径同 `uv()`，见其 docstring 的修正说明）。"""
    du = float(a[0]) - float(b[0])
    dv = (float(a[2]) - float(b[2])) * SQ2
    return math.sqrt(du * du + dv * dv)


def norm_uv(p, box=None):
    """归一化到 [0,1]。"""
    b = box or BOX
    u, v = uv(p)
    rng_u = max(1e-6, b["u_max"] - b["u_min"])
    rng_v = max(1e-6, b["v_max"] - b["v_min"])
    return ((u - b["u_min"]) / rng_u, (v - b["v_min"]) / rng_v)


def rel_dir(self_xyz, opp_xyz):
    """对手相对我方的方位角 -> (sin, cos)。

    换成连续量而非 `opp.x < self.x` 布尔，是为了：
      * 换分辨率/换相机时不会翻转语义；
      * 模型能区分「正前 / 侧前 / 正后」，而不是只有左右。
    """
    su, sv = uv(self_xyz)
    ou, ov = uv(opp_xyz)
    du, dv = ou - su, ov - sv
    n = math.sqrt(du * du + dv * dv)
    if n < 1e-6:
        return 0.0, 1.0
    return dv / n, du / n


def describe():
    b = BOX
    return ("field_norm[%s] u %.3f~%.3f (w %.3f)  v %.3f~%.3f (d %.3f)"
            % (b.get("src", "?"), b["u_min"], b["u_max"], b["u_max"] - b["u_min"],
               b["v_min"], b["v_max"], b["v_max"] - b["v_min"]))


reload()


if __name__ == "__main__":
    print(describe())
    s = (-7.737, -2.0, -2.05)
    o = (-7.537, -1.705, -2.0)
    print("self uv      =", tuple(round(x, 4) for x in uv(s)))
    print("opp  uv      =", tuple(round(x, 4) for x in uv(o)))
    print("ground_dist  =", round(ground_dist(s, o), 4))
    print("norm self    =", tuple(round(x, 4) for x in norm_uv(s)))
    print("rel_dir      =", tuple(round(x, 4) for x in rel_dir(s, o)))
    print("height self  =", round(height_of(s), 4))
