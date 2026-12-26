# -*- coding: utf-8 -*-
"""奥义点像素读数（我方紫三角 + 敌方蓝白菱形）。

为什么不用内存（2026-12-10 全部实测负结果）：
  · AttributeInfo.mp (pm+0x38 -> ai+0x1d0) 在 2/4 与 4/4 两种状态下都读 0，
    maxmp=4 却是对的 —— 这个字段不是奥义点。
  · actor / PlayerModel / AttributeInfo 各 0x800 逐字节差分、1088 个二级指针对象
    0x300 扫描，都没有随奥义点变化的 int32（5 条路线全负结果）。
  · models/orb_field.json 那两个地址是 pid 11750 那局的，pid 一变全废。

★ 判据（2026-12-10 22:10 实测标定）：**看蓝通道均值，不看亮度。**
  · 我方紫三角「亮」= 高饱和紫红（B 高、G 低）；「暗」= 深紫近黑（B 也低）。
  · 敌方菱形「亮」= 青白（B≈G≈220）；「暗」= 深蓝（B≈100）。
  · 亮度 lum 在双方之间没有共同阈值（我方亮 130 vs 敌方亮 165），
    但**蓝通道 B 一个阈值 150 就同时切开两边**，实测：
        我方 2 点 B=[208,224,120,92]  3 点 B=[208,224,238,91]  4 点 B=[252,254,254,254]
        敌方 2 点 B=[99,97,220,225]（前 2 亮/后 2 暗或反之，取决于谁先集满）
  · 每颗取 23x23 方块，算 B 通道**均值**。阈值 150，边界余量 ≥30，干净。
  · 不许用「亮度 95 百分位」：我方第 1/2 颗图标自带白色高光边，
    不管点亮与否 95pct 都恒在 170 附近，四态实验证明它读不到变化。

坐标（逻辑 2560x1440，全屏绝对像素）：
  我方 4 颗 x = 250, 290, 330, 372 ; y = 182
  敌方 4 颗 x = 2114, 2148, 2195, 2234 ; y = 162
"""
import numpy as np

S_X = (250, 290, 330, 372)
S_Y = 182
O_X = (2114, 2148, 2195, 2234)
O_Y = 162
THRESH = 150.0
HALF = 11

# 抓帧用一条横带覆盖双方（y 120..205），比全屏 screencap 快得多
BAND = (120, 205)


def _bits(arr, xs, y, band_y0):
    """arr 是 band 的 uint8 (h,w,3) 或 (h,w,4)。返回 (n_lit, [B均值 ...], [0/1 ...])。"""
    yy = y - band_y0
    out, vals = [], []
    h, w = arr.shape[0], arr.shape[1]
    for x in xs:
        y0, y1 = max(0, yy - HALF), min(h, yy + HALF + 1)
        x0, x1 = max(0, x - HALF), min(w, x + HALF + 1)
        b = arr[y0:y1, x0:x1, :3]
        v = float(b[..., 2].astype(np.float32).mean()) if b.size else 0.0
        vals.append(round(v, 1))
        out.append(1 if v > THRESH else 0)
    return sum(out), vals, out


def read_from_array(arr, band_y0=BAND[0]):
    """arr: 从 band_y0 起的一段 RGB(A) uint8 数组。"""
    sn, sv, sb = _bits(arr, S_X, S_Y, band_y0)
    on, ov, ob = _bits(arr, O_X, O_Y, band_y0)
    return {"ok": True, "self": sn, "opp": on, "src": "pixel",
            "self_bits": sb, "opp_bits": ob, "self_b": sv, "opp_b": ov}


def read():
    """抓一条 band 并读双方奥义点。失败返回 ok=False（不猜数字）。"""
    import fastshot
    try:
        frames = fastshot.grab_multi([BAND])
    except Exception as e:
        return {"ok": False, "self": None, "opp": None, "src": "pixel",
                "err": "%s: %s" % (type(e).__name__, e)}
    if not frames:
        return {"ok": False, "self": None, "opp": None, "src": "pixel",
                "err": "grab_multi 返回空"}
    arr = frames[0]
    if arr is None:
        return {"ok": False, "self": None, "opp": None, "src": "pixel",
                "err": "band 帧为 None"}
    return read_from_array(arr, BAND[0])


if __name__ == "__main__":
    import json
    print(json.dumps(read(), ensure_ascii=False))
