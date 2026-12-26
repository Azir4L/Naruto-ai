# -*- coding: utf-8 -*-
"""_p30 -- 两个真 bug：① attact 的 hunger 分支 hold 用了 HOLD_TICKS(6) 而不是 ATTACK_HOLD(1)；
② 撞墙被记成「摇杆失效」→ 448 次 stick_reset（9.8% 的拍）白抬手。

证据（.cap/teach-1108-165407-dps4.jsonl，4557 拍，runtime/_an26.py）：
  atk_hold 段 187 个 / 共 1278 拍，段长分布 {1:28, 3:26, 4:4, 6:63, 8:29, 10:9, 13:8, 16:12, 20:8}
    —— 3/4/8/10/13/16/20 与 HOLD_TICKS 表逐一对上；**63 段长度 6 就是 attack**
    （日志里 attack n=62），而 attack 的正确硬直是 ATTACK_HOLD=1（16 连本身已占 3.0 s 墙钟）。
    63 × 5 = 315 拍白等 = 6.9% 的整整一步。
  stick_reset 448 次里 357 次（80%）发生在 |x| > 6.8（离墙 0.9 身位内），
    前 1 拍动作 move_3 210 次 / move_5 128 次 —— DIR_UV[3]=(0.88,-0.47)、
    DIR_UV[5]=(-0.88,-0.46)，两个都带 +x/−x 分量，即「顶着墙推」。
"""
import io, ast

P = "runtime/autoplay.py"
s = io.open(P, encoding="utf-8").read()

# ---- ① hunger 分支的 attack 硬直 ----
old1 = """            self.last[sk0] = now
            self.note_skill(sk0)
            self.last_dir = -1
            # ★ 2026-11-08：普攻硬直统一为 `ATTACK_HOLD`（1 拍）。
            # 这一段原来硬编码 `3 if sk0 == "attack"`，另一处跟着 COMBO_N 现算，
            # 两处口径不一致；现在三处（回补 / 饥饿兜底 / 主分支）全部用同一个常量，
            # 理由见 `ATTACK_HOLD` 的注释（连按已占墙钟，再垫硬直是重复计费）。
            self._atk_hold = HOLD_TICKS.get(sk0, 8)"""
new1 = """            self.last[sk0] = now
            self.note_skill(sk0)
            self.last_dir = -1
            # ★ 2026-11-08：普攻硬直统一为 `ATTACK_HOLD`（1 拍）。
            # 这一段原来硬编码 `3 if sk0 == "attack"`，另一处跟着 COMBO_N 现算，
            # 两处口径不一致；现在三处（回补 / 饥饿兜底 / 主分支）全部用同一个常量，
            # 理由见 `ATTACK_HOLD` 的注释（连按已占墙钟，再垫硬直是重复计费）。
            self._atk_hold = HOLD_TICKS.get(sk0, 8)
            # ★ 2026-11-08 补：这里漏了 attack 的覆盖，于是 hunger 分支发出的普攻
            #   用的是 HOLD_TICKS["attack"]=6（skill_unlock 测的是「摇杆何时解锁」），
            #   而不是 ATTACK_HOLD=1。实测 dps4：187 个 atk_hold 段里有 **63 段长度
            #   正好是 6**（日志 attack n=62），63×5=315 拍白等 = 6.9% 的步数。
            #   ATTACK_HOLD=1 的理由：`run()` 的连按补键已经把 15×(0.20 s)=3.0 s
            #   墙钟占满，再垫 6 拍是重复计费（且那 6 拍里角色其实还在挥拳）。
            if sk0 == "attack":
                self._atk_hold = ATTACK_HOLD"""
assert s.count(old1) == 1, "anchor1 %d" % s.count(old1)
s = s.replace(old1, new1)

# ---- ② 撞墙不算「摇杆失效」 ----
old2 = """            dd = math.hypot(me[0] - self._last_me[0],
                            math.hypot(me[1] - self._last_me[1],
                                       me[2] - self._last_me[2]))
            if dd < 0.06:
                self._bad[d_prev] = self._bad.get(d_prev, 0) + 1
                self._frozen += 1
            else:
                self._bad[d_prev] = 0
                self._frozen = 0"""
new2 = """            dd = math.hypot(me[0] - self._last_me[0],
                            math.hypot(me[1] - self._last_me[1],
                                       me[2] - self._last_me[2]))
            # ★ 2026-11-08：撞墙 ≠ 摇杆失效，两者绝不能混记。
            #   实测 dps4（4557 拍）：448 次 stick_reset 里 **357 次（80%）发生在
            #   |x| > 6.8**（离 ±x 墙 0.9 身位内），前 1 拍动作 move_3 210 次、
            #   move_5 128 次 —— DIR_UV[3]=(0.88,-0.47)、DIR_UV[5]=(-0.88,-0.46)
            #   都带横向分量，就是「顶着墙推」。撞墙位移为 0 是物理必然，
            #   却会喂脏 `_bad` 并让 `_frozen` 涨到 STICK_RESET_N → 白抬手一次
            #   （代价 0.1 s，且下一次重按还有丢触点的风险，见 _pr3 实测 6/12）。
            #   正确做法：顶着墙推时只记账不算「失效」，让上层去换方向（贴墙分支）。
            _wx = 0.0
            try:
                _wx = float(DIR_UV[int(d_prev)][0])
            except Exception:
                _wx = 0.0
            _into_wall = ((me[0] > SPAN_X - 0.9 and _wx > 0.15)
                          or (me[0] < -SPAN_X + 0.9 and _wx < -0.15))
            if dd < 0.06:
                if _into_wall:
                    self._bad[d_prev] = 0          # 撞墙不是这个方向「不可用」
                else:
                    self._bad[d_prev] = self._bad.get(d_prev, 0) + 1
                    self._frozen += 1
            else:
                self._bad[d_prev] = 0
                self._frozen = 0"""
assert s.count(old2) == 1, "anchor2 %d" % s.count(old2)
s = s.replace(old2, new2)

ast.parse(s)
io.open(P, "w", encoding="utf-8", newline="\n").write(s)
print("patched autoplay.py", len(s))
