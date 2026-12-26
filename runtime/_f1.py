# -*- coding: utf-8 -*-
"""把「朝向可靠度」落进 autoplay：dot 判据 + 距闸从 0.55 降到 0.10 + 连按中途重校朝向。"""
import io, ast

P = "../runtime/autoplay.py"
src = io.open(P, "r", encoding="utf-8", newline="").read()
n0 = len(src)

# ---- 1) 常量区：COMBO_HOLD_MIN 改判据 ----
old1 = (
'COMMBO_MARK\n')
old1 = (
'COMBO_HOLD_MIN = 0.55\n')
new1 = (
'# ★ 2026-11-08 晚重写（runtime/attack_min_range.py 第二版，每档 4 次）：\n'
'#   第一版说「0.3 身位是空档」，那是**朝向 bug 造成的假象** —— 它的 face()\n'
'#   只发 act1 2(E)/6(W)，而对手偏移主要在 v 轴，角色朝东西而敌人在南北时\n'
'#   平A 直接挥空。原始数据里同一个距离一半中一半不中（0.41→0.0000/0.1093、\n'
'#   0.42→0.1010/0.0000）就是证据。\n'
'#   第二版改用与 Expert.dir_toward() 同一张 DIR_UV 八向表，并记录点积 dot：\n'
'#     dot>=0.92 的样本，实际距离 0.03~0.45 全部命中（平均 0.0867~0.1102，\n'
'#     空 0/33），0.9~1.2 也全部命中 → **根本没有距离空档**。\n'
'#   所以拉杆闸不该按距离，而该按「方向可不可信」。\n'
'COMBO_HOLD_MIN = 0.10   # 只挡真正的重合噪声（此时 du/dv 无定义）\n'
'COMBO_DOT_MIN = 0.92    # 方向点积下限：低于此值说明八向里没有一个贴近真实连线\n'
)
assert src.count(old1) == 1, "count(hold-min)=%d" % src.count(old1)
src = src.replace(old1, new1, 1)

# ---- 2) dir_facing() + dir_toward() 复用 ----
old2 = (
'    def dir_toward(self, me, them, side_offset=0):\n')
new2 = (
'    def dir_facing(self, me, them):\n'
'        """返回 (方向 0..7 或 8, 点积 dot)。dot 越接近 1 说明这个方向越贴近真实连线。\n'
'\n'
'        ★ 为什么把 dot 单独暴露出来（2026-11-08）：`attack_min_range.py` 第二版\n'
'        证明「平A 打空」的真因不是距离而是朝向 —— dot>=0.92 时 0.03~1.20 身位\n'
'        全部命中，dot 不足时同一距离时中时不中。调用方（连按拉杆）必须自己\n'
'        判断方向可不可信，不能拿到一个 0..7 就无条件往下发。\n'
'        """\n'
'        du = them[0] - me[0]\n'
'        dv = FN.uv(them)[1] - FN.uv(me)[1]\n'
'        L = (du * du + dv * dv) ** 0.5\n'
'        if L < 1e-6:\n'
'            return 8, 0.0\n'
'        du, dv = du / L, dv / L\n'
'        best, bv = 8, -9e9\n'
'        for d, (bu, bvv) in enumerate(DIR_UV):\n'
'            dot = du * bu + dv * bvv\n'
'            if dot > bv:\n'
'                bv, best = dot, d\n'
'        return best, bv\n'
'\n'
'    def dir_toward(self, me, them, side_offset=0):\n')
if src.count(old2) != 1:
    raise SystemExit("count(dir_toward)=%d" % src.count(old2))
src = src.replace(old2, new2, 1)

# dir_toward 主体改成复用 dir_facing
old3 = (
'        du = them[0] - me[0]\n'
'        dv = FN.uv(them)[1] - FN.uv(me)[1]\n'
'        L = (du * du + dv * dv) ** 0.5\n'
'        if L < 1e-6:\n'
'            return 8\n'
'        du, dv = du / L, dv / L\n'
'        best, bv = 8, -9e9\n'
'        for d, (bu, bv_) in enumerate(DIR_UV):\n'
'            dot = du * bu + dv * bv_\n'
'            if dot > bv:\n'
'                bv, best = dot, d\n'
'        if side_offset and best != 8:\n'
'            best = (best + side_offset) % 8\n'
'        return best\n')
new3 = (
'        best, _dot = self.dir_facing(me, them)\n'
'        if side_offset and best != 8:\n'
'            best = (best + side_offset) % 8\n'
'        return best\n')
if src.count(old3) != 1:
    raise SystemExit("count(dir_toward body)=%d" % src.count(old3))
src = src.replace(old3, new3, 1)

io.open(P, "w", encoding="utf-8", newline="").write(src)
ast.parse(src)
print("ok part1  %d -> %d" % (n0, len(src)))
