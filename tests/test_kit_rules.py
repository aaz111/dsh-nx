# -*- coding: utf-8 -*-
"""kit_rules / kit_adapt 的规则单测（不依赖 NXOpen、OCP）。

覆盖 dsh-nx 的制图规则经 kit_adapt 适配到 kit 后的行为：
  1. 最少视图选择：非回转件 top+front；回转件 front+end
  2. 剖视判定：多级腔才剖；阵列孔不剖；无孔不剖
  3. 图幅/比例：1:1 优先，小图幅优先
  4. 第一角投影对齐 / 视图间距 / 尺寸走廊
  5. 比例校正：面积口径 + sqrt 反算

运行：python -X utf8 test_kit_rules.py
"""
import sys
import os

HERE = os.path.dirname(os.path.abspath(__file__))
PY = os.path.join(os.path.dirname(HERE), "dsh-nx", "python")
sys.path.insert(0, PY)

import kit_rules as R  # noqa: E402
import kit_adapt as A  # noqa: E402

failures = []


def check(cond, msg):
    print(("  PASS  " if cond else "  FAIL  ") + msg)
    if not cond:
        failures.append(msg)


# ---- 最少视图（直接测 kit_rules.minimal_views）--------------------------------
print("1. minimal_views")

# 板件：长宽高三个方向 + 两个孔
wanted = {("len", 0), ("len", 1), ("len", 2), ("dia", 10.0)}
cands = [
    {"name": "top", "sight": 2, "has_straight": True},
    {"name": "front", "sight": 1, "has_straight": True},
    {"name": "right", "sight": 0, "has_straight": True},
]
got = R.minimal_views(wanted, cands)
check(len(got) == 2, "板件取 2 个视图: %r" % got)
check(set(got) == {"top", "front"}, "板件 = top + front（right 被丢弃）: %r" % got)

# 回转件：长度沿轴 + 直径
wanted = {("len", 0), ("dia", 25.0), ("dia", 30.0)}
cands = [
    {"name": "front", "sight": 1, "has_straight": True},
    {"name": "end", "sight": 0, "has_straight": True},
]
got = R.minimal_views(wanted, cands)
check(len(got) == 2, "回转件取 2 个视图: %r" % got)
check("front" in got and "end" in got, "回转件 = 侧视 + 轴向端视: %r" % got)

# 只有一个候选时也返回它（不硬凑）
got = R.minimal_views({("len", 0)}, [{"name": "front", "sight": 1, "has_straight": True}])
check(got == ["front"], "单候选时返回单视图: %r" % got)

# 视图顺序：TOP 排在前
got = R.minimal_views({("len", 0), ("len", 2)}, [
    {"name": "front", "sight": 1, "has_straight": True},
    {"name": "top", "sight": 2, "has_straight": True},
])
check(got == ["top", "front"], "顺序 TOP 先于 FRONT: %r" % got)

# 剪影视图（无直边）只贡献一个 span 轴
wanted = {("len", 0), ("dia", 20.0)}
cands = [
    {"name": "front", "sight": 1, "has_straight": False, "span_axis": 0},
    {"name": "end", "sight": 0, "has_straight": True},
]
got = R.minimal_views(wanted, cands)
check(set(got) == {"front", "end"}, "剪影视图只保留 span 轴后仍被选中: %r" % got)


# ---- 剖视判定 -----------------------------------------------------------------
print()
print("2. section 判定")

# 无孔：不剖
check(R.has_internal_features([]) is False, "无孔 → 不剖")
# 有孔：剖
check(R.has_internal_features([(62.0, [1, 0, 0])]) is True, "有孔 → 可剖")

# 环形阵列孔（同轴多级）：剖切方向 = 该孔轴
check(R.section_cut_direction([(62.0, [1, 0, 0]), (28.0, [1, 0, 0])]) == 0,
      "两孔同轴 X → 剖切沿 X")

# 已有视图里孔显示为圆 → 不剖
check(R.bores_already_visible([(62.0, [1, 0, 0])], [0], depth_kinds=1) is True,
      "轴向视图可见孔时 → 不剖")
check(R.bores_already_visible([(62.0, [1, 0, 0])], [1], depth_kinds=1) is False,
      "只看侧视时 → 要剖")
# 多级腔（>2 种直径）——即使有视图，也剖
check(R.bores_already_visible([(62.0, [1, 0, 0]), (28.0, [1, 0, 0]), (15.0, [1, 0, 0])],
                              [0], depth_kinds=3) is False,
      "多级腔（3 种直径）→ 剖")


# ---- 图幅/比例 ----------------------------------------------------------------
print()
print("3. pick_sheet（1:1 优先，小图幅优先）")

r = R.pick_sheet(120.0, 120.0, has_partner=True)
check(r is not None and r[1] == 1.0, "120×120 双视图 → 1:1 优先（图幅不是最小）: %r" % (r,))
# 120+gap+120 ≈ 280 mm 宽，A4H 可用宽度放不下（227 mm），自然是 A3
check(r[0] == "A3", "两个 120 宽的视图需 A3 才放得下: %r" % (r[0],))

r = R.pick_sheet(1500.0, 300.0, has_partner=True)
check(r is None, "1500×300 双视图 1:1 放不下 → None（由调用方降比例）: %r" % (r,))

r = R.pick_sheet(24.0, 20.0, has_partner=True)
check(r is not None and r[0] == "A4H", "小件 → 最小图幅 A4H: %r" % (r,))


# ---- 布局常量 -----------------------------------------------------------------
print()
print("4. 视图间距 / 尺寸走廊 / 标题栏")

check(R.view_gap(420.0) >= 42.0, "A3 间距 = 10%% 幅宽（>=42）: %r" % R.view_gap(420.0))
check(R.CORRIDOR == 20.0, "尺寸走廊 20mm")
tb = R.title_block_box(420.0, 297.0)
check(tb == (235.0, 5.0, 415.0, 61.0) or (tb[2] - tb[0] == 180.0 and tb[3] - tb[1] == 56.0),
      "标题栏 180×56 右下: %r" % (tb,))
x_lo, y_lo, x_hi, y_hi = R.usable_area(420.0, 297.0)
check(x_lo > 25.0 and x_hi < 415.0 and y_lo > 5.0 and y_hi < 292.0,
      "可用区落在内框内（含走廊）: %r" % ([round(v, 1) for v in (x_lo, y_lo, x_hi, y_hi)],))

# 第一角：TOP 在主视图下方
check(R.projection_alignment("TOP") == ("x", -1), "第一角 TOP 在下方")
check(R.projection_alignment("RIGHT") == ("y", 1), "第一角右视在右侧")
check(R.projection_alignment("ISO") is None, "等轴测是自由视图")


# ---- 比例校正（dsh-nx 旧坑） --------------------------------------------------
print()
print("5. 面积口径与比例反算")

boxes = [(0.0, 0.0, 110.0, 26.0), (300.0, 0.0, 339.0, 26.0)]
share = R.area_share(boxes, 1189.0, 841.0)
check(share < 0.01, "面积口径 share = %.4f（不是联合外框的 0.40）" % share)

factor = R.ratio_for_share(0.004, 0.40)
check(9.0 < factor < 11.0, "0.4%% → 40%% 需要约 10 倍: %.2f" % factor)

check(R.ratio_for_share(0.004, 0.40) < 30.0, "未触发 30 倍上限")

# 视图已占 55% → 不需要校正
check(R.rescale_target(0.2, 0.55) is None, "占 55%% → 不校正")

# 目标比例代回：面积应接近 40%
got = R.rescale_target(0.0104, 0.004)
check(got is not None, "0.0104 @0.4%% → 校正到 %r" % (got,))


# ---- kit_adapt 的摘要翻译 ----------------------------------------------------
print()
print("6. kit_adapt：摘要 → 规则决策")

summary = {
    "bounding_box_mm": {"size": [120.0, 130.0, 135.0]},
    "detected_features": {
        "is_rotational_part": False,
        "primary_axis": [1.0, 0.0, 0.0],
        "recommended_projection": {"front_view_dir": [0, -1, 0], "front_x_dir": [1, 0, 0]},
        "holes": [
            {"diameter_mm": 62.0, "length_mm": 35.0, "axis": [1, 0, 0],
             "axis_point_mm": [0.0, 0.0, 52.0]},
            {"diameter_mm": 28.0, "length_mm": 5.0, "axis": [1, 0, 0],
             "axis_point_mm": [0.0, 0.0, 52.0]},
            {"diameter_mm": 15.0, "length_mm": 5.0, "axis": [0, 0, 1],
             "axis_point_mm": [-25.0, -50.0, 0.0]},
        ],
    },
    "cylinders": [],
}
got = A.decide_views(summary)
# 孔轴有 X 和 Z 两个方向：要在视图里都成圆，必须上左视图（sight=0）
check(set(got) == {"top", "front", "left"}, "多轴孔 → 覆盖全部孔轴的视图组: %r" % got)

sec = A.section_decision(summary)
check(sec is not None, "有孔且有腔 → 剖视: %r" % (sec,))

# 阵列孔不剖：38 个孔
arr = dict(summary)
arr["detected_features"] = dict(summary["detected_features"])
arr["detected_features"]["holes"] = [
    {"diameter_mm": 14.0, "length_mm": 12.0, "axis": [0, 0, 1],
     "axis_point_mm": [i * 10.0, 0.0, 0.0]} for i in range(38)
]
check(A.section_decision(arr) is None, "38 个阵列孔 → 不剖（避免剖面碎片）")

# 无孔不剖
none_sum = dict(summary)
none_sum["detected_features"] = dict(summary["detected_features"])
none_sum["detected_features"]["holes"] = []
check(A.section_decision(none_sum) is None, "无孔 → 不剖")

# 回转件：轴 + 圆柱 → front + end
rot = {
    "bounding_box_mm": {"size": [1547.0, 32.0, 32.0]},
    "detected_features": {
        "is_rotational_part": True,
        "primary_axis": [1.0, 0.0, 0.0],
        "recommended_projection": {"front_view_dir": [0, -1, 0], "front_x_dir": [1, 0, 0]},
        "holes": [],
    },
    "cylinders": [
        {"diameter_mm": 32.0, "role": "outer", "sweep_deg": 360.0, "axis": [1, 0, 0]},
        {"diameter_mm": 25.0, "role": "outer", "sweep_deg": 360.0, "axis": [1, 0, 0]},
        {"diameter_mm": 20.0, "role": "outer", "sweep_deg": 360.0, "axis": [1, 0, 0]},
    ],
}
got = A.decide_views(rot)
check("front" in got and "end" in got, "回转件 → 侧视 + 端视: %r" % got)

# 缺省 summary 不崩
check(A.decide_views({}) == ["front"], "空 summary → front")
check(A.section_decision({}) is None, "空 summary → 不剖")


# ---- 微小结构 → 局部放大（按视图比例判定；倍数按实际选） -----------------------
print("微小结构 / 局部放大")

# 按视图比例：0.5 比例下 30mm → 15mm 纸上；阈值 15mm → 30 不算、29 算
check(R.is_micro(14.0, 0.5), "14mm@0.5=7mm 纸上 → 微小")
check(not R.is_micro(30.0, 0.5), "30mm@0.5=15mm 纸上 → 不算微小")
check(R.is_micro(16.0, 0.5) and not R.is_micro(16.0, 1.0),
      "16mm：0.5 比例→8mm 算微小；1.0 比例→16mm 不算（按视图比例）")

# 倍数按实际最小特征：14 → 2:1（28≥12）；5 → 2.5:1（12.5≥12）；3 → 4:1（12）
check(R.detail_scale(14.0) == 2.0, "14mm → 2:1")
check(R.detail_scale(5.0) == 2.5, "5mm → 2.5:1")
check(R.detail_scale(3.0) == 4.0, "3mm → 4:1")
check(R.detail_scale(10.0) == 2.0, "10mm → 2:1")

# 位置：优先右侧空白
occ = [(100.0, 100.0, 500.0, 400.0), (500.0, 100.0, 700.0, 400.0)]
pos = R.place_detail_box(60.0, 60.0, occ, 900.0, 700.0, label_h=0.0)
check(pos is not None and pos[0] > 700.0, "右侧空白优先: %r" % (pos,))

# 右侧放不下时回退到其它空白（把上方封满 → 只能落到下方空白）
occ2 = [(100.0, 300.0, 831.0, 631.0)]
pos2 = R.place_detail_box(240.0, 60.0, occ2, 900.0, 700.0, label_h=0.0)
check(pos2 is not None and pos2[1] < 300.0, "右侧窄 → 回退到下方空白: %r" % (pos2,))
if pos2 is not None:
    bx = (pos2[0] - 120.0, pos2[1] - 30.0, pos2[0] + 120.0, pos2[1] + 30.0)
    check(not R.box_hits(bx, occ2), "回退位置不与占用区重叠")

# ---- 阶段37：局部放大图统一圆形边框（直径统一 + 内容适配圆框）----------------
print("局部放大图圆形边框")
import math  # noqa: E402
import kit_render as KR  # noqa: E402

check(R.detail_frame_dia(1189.0, 841.0) == 127.5, "A0 图幅：圆框统一直径 127.5mm（Ø170 半径缩 1/4）")
check(abs(R.detail_frame_dia(420.0, 297.0) - 0.36 * 297.0) < 1e-6,
      "A3 小图幅：圆框直径按短边比例收缩")
# 槽截面 2:1（60×60 内容，半径 42.4 < 63.75-4）→ 保持 2:1
check(R.detail_frame_scale(2.0, 60.0, 60.0, 127.5) == 2.0, "槽截面 2:1 在 127.5 圆框内保持不变")
# 底部台阶 2.5:1 长条（155×30 模型 → 387.5×75 图纸，半径 197.3）→ 被圆框限制缩小
k2 = R.detail_frame_scale(2.5, 387.5, 75.0, 127.5)
check(0.7 < k2 < 0.8, "底部长条 2.5:1 被 127.5 圆框限制（实得 %r，约 1:1.3）" % k2)
# 限制后的内容确实落在圆框内（半径留 4mm 余量）
check(math.hypot(155.0 * k2, 30.0 * k2) / 2.0 <= 127.5 / 2.0 - 4.0 + 1e-6,
      "限径后内容在圆框内（对角半径不超 R-4mm）")
# 多张放大图对齐：第二张给 align_x 时与首张同 x
occ3 = [(100.0, 100.0, 700.0, 631.0)]
pos3 = R.place_detail_box(127.5, 127.5, occ3, 900.0, 700.0, label_h=12.0)
pos4 = R.place_detail_box(127.5, 127.5, occ3 + [(pos3[0]-63.75, pos3[1]-63.75, pos3[0]+63.75, pos3[1]+75.75)],
                          900.0, 700.0, label_h=12.0, align_x=pos3[0])
check(pos4 is not None and abs(pos4[0] - pos3[0]) < 1e-6, "第二张放大图与首张同 x 对齐: %r / %r" % (pos3, pos4))
# 多张放大图同一竖列紧排（对齐 + 间距一致）
col = R.place_detail_column(2, 127.5, occ3, 900.0, 700.0)
check(col is not None and len(col) == 2 and abs(col[0][0] - col[1][0]) < 1e-6,
      "竖列紧排：两张同 x 对齐 %r" % (col,))
if col is not None and len(col) == 2:
    dcy = col[0][1] - col[1][1]
    check(abs(dcy - (127.5 + 12.0 + 14.0)) < 1e-6, "竖列紧排：间距一致（%r）" % dcy)
# 比例文字：放大写 k:1、缩小写 1:n
check(KR._scale_text(2.0) == "2:1" and KR._scale_text(2.5) == "2.5:1",
      "比例文字 2:1 / 2.5:1")
check(KR._scale_text(0.5) == "1:2" and KR._scale_text(0.9628) == "1:1",
      "比例文字缩小形式 1:2 / 近似 1:1")

# ---- 阶段39：槽识别扩展到侧面/底面（+Z / -Z / ±X / ±Y） ----------------------
print("槽识别（六面开口）")
import kit_features as F  # noqa: E402


def _pl(n, loc, bbox, inner=None):
    return {"n": list(n), "loc": list(loc), "bbox": list(bbox),
            "area": 1000.0, "inner": inner or []}


# 顶面 T 型槽（断口型）：槽口 20、槽深 5、槽肩宽 30 / 肩深 2
surf_top = {"planes": [
    _pl((0, 0, 1), (0, 0, 10), [0, 0, 10, 100, 40, 10]),
    _pl((0, 0, 1), (0, 0, 10), [0, 60, 10, 100, 100, 10]),
    _pl((0, 0, 1), (0, 0, 5), [0, 35, 5, 100, 65, 5]),
    _pl((0, 0, -1), (0, 0, 8), [0, 35, 8, 100, 40, 8]),
    _pl((0, 0, -1), (0, 0, 8), [0, 60, 8, 100, 65, 8]),
]}
st = F.detect_slots(surf_top, [0, 0, 0, 100, 100, 10])
check(len(st) == 1 and st[0]["open_dir"] == "+z" and st[0]["dir"] == "x"
      and st[0]["opening"] == [40.0, 60.0] and st[0]["depth"] == 5.0
      and st[0]["top"] == 10.0 and st[0]["floor"] == 5.0,
      "顶面 T 型槽：+z / dir x / 槽口[40,60] / 槽深 5")
check(st and st[0]["shoulder"] and st[0]["shoulder"]["width"] == 30.0
      and st[0]["shoulder"]["from"] == 35.0 and st[0]["shoulder"]["to"] == 65.0
      and st[0]["shoulder"]["z"] == 8.0 and st[0]["shoulder"]["depth"] == 2.0,
      "顶面 T 型槽槽肩：宽 30（35..65）肩深 2（z=8）")

# 底面盲槽（内环 wire）：-Z 开口，x 50..150 × y 20..80，槽底 z=20 → 槽深 20
surf_bot = {"planes": [
    _pl((0, 0, -1), (0, 0, 0), [0, 0, 0, 200, 100, 0], inner=[[50, 20, 0, 150, 80, 0]]),
    _pl((0, 0, -1), (0, 0, 20), [50, 20, 20, 150, 80, 20]),
]}
sb_ = F.detect_slots(surf_bot, [0, 0, 0, 200, 100, 50])
check(len(sb_) == 1 and sb_[0]["open_dir"] == "-z" and sb_[0]["dir"] == "x"
      and sb_[0]["opening"] == [20.0, 80.0] and sb_[0]["width"] == 60.0
      and sb_[0]["depth"] == 20.0 and sb_[0]["length"] == 100.0,
      "底面盲槽：-z / dir x / 开口[20,80] / 深 20 / 长 100")

# 侧面盲槽（+Y 面内环）：x 100..180 × z 10..50，槽底 y=80 → 深 20
surf_side = {"planes": [
    _pl((0, 1, 0), (0, 100, 0), [100, 100, 10, 180, 100, 50],
        inner=[[100, 100, 10, 180, 100, 50]]),
    _pl((0, 1, 0), (0, 80, 0), [100, 80, 10, 180, 80, 50]),
]}
ss = F.detect_slots(surf_side, [0, 0, 0, 300, 100, 60])
check(len(ss) == 1 and ss[0]["open_dir"] == "+y" and ss[0]["dir"] == "x"
      and ss[0]["opening"] == [10.0, 50.0] and ss[0]["depth"] == 20.0
      and ss[0]["length"] == 80.0,
      "侧面盲槽：+y / dir x / 开口[10,50] / 深 20 / 长 80")

# 底面垫脚 wire（槽底平面比开口大很多 → 不是槽底）不误判为槽
surf_pad = {"planes": [
    _pl((0, 0, -1), (0, 0, 0), [0, 0, 0, 100, 100, 0], inner=[[50, 20, 0, 80, 50, 0]]),
    _pl((0, 0, -1), (0, 0, 30), [40, 10, 30, 90, 60, 30]),
]}
check(F.detect_slots(surf_pad, [0, 0, 0, 100, 100, 50]) == [],
      "垫脚 wire（槽底平面比开口大）不算槽")

# 小孔 wire（10×10）不算槽
surf_hole = {"planes": [
    _pl((0, 0, -1), (0, 0, 0), [0, 0, 0, 100, 100, 0], inner=[[10, 10, 0, 20, 20, 0]]),
    _pl((0, 0, -1), (0, 0, 20), [10, 10, 20, 20, 20, 20]),
]}
check(F.detect_slots(surf_hole, [0, 0, 0, 100, 100, 50]) == [],
      "10×10 小孔 wire 不算槽")

# 槽走向轴聚合：slot_dirs 来自 dir_axis（含侧面/底面槽，可能含 y 轴）
summ_fake = {"detected_features": {"holes": [], "recommended_projection": {}}}
fs = F.feature_summary(summ_fake, {"planes": surf_top["planes"] + surf_bot["planes"]},
                       [0, 0, 0, 100, 100, 10])
check(fs["slot_dirs"] == [0], "slot_dirs 从槽走向轴聚合（顶槽+底槽均 dir x → [0]）")

# ---- 阶段40：通用微特征（不写死特征类型）→ 局部放大触发 ----------------------
print("通用微特征 → 局部放大")
st2 = F.detect_steps({"planes": [
    _pl((0, 0, 1), (0, 0, 10), [0, 0, 10, 100, 40, 10]),
    _pl((0, 0, 1), (0, 0, 8), [0, 40, 8, 100, 100, 8]),
]}, [0, 0, 0, 100, 100, 10], 5.0)
check(len(st2) == 1 and st2[0]["dz"] == 2.0 and st2[0]["a"] == 2 and st2[0]["b"] == 1,
      "小台阶识别：dz=2（z 10→8）、沿 y 相邻")

va = {"left": ([-1.0, 0.0, 0.0], [0.0, -1.0, 0.0])}   # left 视图：u=-y, v=z
slot_small = {"open_dir": "+z", "open_axis": 2, "opening_axis": 1, "dir_axis": 0,
              "opening": [40.0, 60.0], "width": 20.0, "depth": 5.0, "floor": 5.0,
              "top": 10.0, "face": 10.0, "span": [0.0, 100.0], "shoulder": None}
dd = KR._auto_details({"slots": [slot_small]}, {"planes": []}, va, "left", 1.0)
check(len(dd) == 1 and dd[0]["kinds"] == ["slot"] and dd[0]["min_dim"] == 5.0,
      "通用触发：槽深 5 < 8mm(纸面) → 出局部放大")
slot_big = dict(slot_small, opening=[0.0, 30.0], width=30.0, depth=12.0,
                floor=-2.0, top=10.0, face=10.0)
check(KR._auto_details({"slots": [slot_big]}, {"planes": []}, va, "left", 1.0) == [],
      "通用触发：槽 30×12（纸面都 ≥8mm）→ 不放大")
st_surf = {"planes": [
    _pl((0, 0, 1), (0, 0, 10), [0, 0, 10, 100, 40, 10]),
    _pl((0, 0, 1), (0, 0, 8), [0, 40, 8, 100, 100, 8]),
]}
dd2 = KR._auto_details({"slots": []}, st_surf, va, "left", 1.0)
check(len(dd2) == 1 and dd2[0]["kinds"] == ["step"] and dd2[0]["min_dim"] == 2.0,
      "通用触发：台阶落差 2 < 8mm → 出局部放大")

# 对称特征去重：两个关于视图中心镜像、尺寸相同的小台阶 → 只放大一处
surf_sym = {"planes": [
    _pl((0, 0, 1), (0, 0, 10), [0, 20, 10, 100, 40, 10]),
    _pl((0, 0, 1), (0, 0, 8), [0, 40, 8, 100, 60, 8]),
    _pl((0, 0, 1), (0, 0, 10), [0, 80, 10, 100, 100, 10]),
    _pl((0, 0, 1), (0, 0, 8), [0, 60, 8, 100, 80, 8]),
]}
vb_sym = [-120.0, 0.0, 0.0, 60.0]            # 视图中心 u=-60 → y 中心 60（左右镜像）
dd3 = KR._auto_details({"slots": []}, surf_sym, va, "left", 1.0, view_bbox=vb_sym)
check(len(dd3) == 1, "对称重复特征只放大一处（镜像两簇 → 1 张：%r）" % (len(dd3),))

# 相对尺寸判定：30mm 台阶在 z 总长 140 上占 21% (>20%) → 不算微特征（即使纸面 7.5<8mm）
surf_bigstep = {"planes": [
    _pl((0, 0, 1), (0, 0, 30), [0, 20, 30, 100, 40, 30]),
    _pl((0, 0, 1), (0, 0, 0), [0, 40, 0, 100, 60, 0]),
]}
bbig = [0.0, 0.0, 0.0, 200.0, 200.0, 140.0]
va_l = va
dd4 = KR._auto_details({"slots": []}, surf_bigstep, va_l, "left", 0.25, bbox=bbig)
check(dd4 == [], "相对尺寸判定：30mm 台阶 / 140mm 总高 = 21% >20% → 不算微特征")
bbig2 = [0.0, 0.0, 0.0, 200.0, 200.0, 400.0]
dd5 = KR._auto_details({"slots": []}, surf_bigstep, va_l, "left", 0.25, bbox=bbig2)
check(len(dd5) == 1, "相对尺寸判定：同台阶在 400mm 总高上占 7.5% → 仍算微特征")

# ---- 阶段42：半剖 / 局部剖 2D 裁剪与覆盖 -------------------------------------
print("半剖 / 局部剖")
seg_in = KR._clip_line((0.0, 0.0), (10.0, 0.0), (0.0, -1.0, 5.0, 1.0), True)
seg_out = KR._clip_line((0.0, 0.0), (10.0, 0.0), (0.0, -1.0, 5.0, 1.0), False)
check(len(seg_in) == 1 and abs(seg_in[0][1][0] - 5.0) < 1e-6, "线段裁剪到矩形内：x 0→5")
check(len(seg_out) == 1 and abs(seg_out[0][0][0] - 5.0) < 1e-6
      and abs(seg_out[0][1][0] - 10.0) < 1e-6, "线段裁剪到矩形外：x 5→10")
poly = KR._clip_poly_rect([(0, 0), (10, 0), (10, 10), (0, 10)], (0.0, 0.0, 5.0, 5.0))
check(len(poly) >= 3 and max(p[0] for p in poly) <= 5.0 + 1e-6
      and max(p[1] for p in poly) <= 5.0 + 1e-6, "剖面多边形裁剪到窗口内")


class _FakeSRP:
    @staticmethod
    def project_shape_hlr(shape, eye_dir=None, x_right_dir=None, summary=None, include_hidden=False):
        return {"layers": {"OUTLINE": [
            {"type": "LINE", "p1": (-10.0, 0.0), "p2": (10.0, 0.0)}]},
            "bbox_2d": [-10.0, -5.0, 10.0, 10.0]}

    @staticmethod
    def project_section_hlr(shape, eye_dir=None, x_right_dir=None, cut_origin=None, summary=None):
        return {"layers": {"OUTLINE": [
            {"type": "LINE", "p1": (-10.0, 2.0), "p2": (10.0, 2.0)}]},
            "hatch_loops": [[(-10.0, 0.0), (10.0, 0.0), (10.0, 10.0), (-10.0, 10.0)]],
            "bbox_2d": [-10.0, -5.0, 10.0, 10.0]}


va_h = {"left": ([-1.0, 0.0, 0.0], [0.0, -1.0, 0.0])}
proj_fake = {"left": _FakeSRP.project_section_hlr(None)}
ov_h = KR._section_style_override(None, _FakeSRP, {}, va_h, "left", proj_fake,
                                  proj_fake["left"], {"slots": []}, 1.0, "half")
check(ov_h is not None and abs(ov_h["center_u"] - 0.0) < 1e-6, "半剖：分界线在视图 u 中位 (0.0)")
_xs_h = [(min(e["p1"][0], e["p2"][0]), max(e["p1"][0], e["p2"][0]))
         for e in (ov_h or {}).get("layers", {}).get("OUTLINE", [])]
check(((-10.0, 0.0) in _xs_h) and ((0.0, 10.0) in _xs_h), "半剖：左半取外形、右半取剖视")
_hb = (ov_h or {}).get("hatch") or []
check(len(_hb) == 1 and min(p[0] for p in _hb[0]) >= -1e-6, "半剖：剖面线只留剖视半边")

slot_b = {"open_dir": "-z", "open_axis": 2, "opening_axis": 1, "dir_axis": 0,
          "opening": [2.0, 6.0], "width": 4.0, "depth": 3.0, "floor": 3.0, "face": 0.0,
          "span": [1.0, 4.0], "length": 3.0, "shoulder": None}
ov_l = KR._section_style_override(None, _FakeSRP, {}, va_h, "left", proj_fake,
                                  proj_fake["left"], {"slots": [slot_b]}, 1.0, "local")
check(ov_l is not None and len(ov_l.get("windows") or []) == 1
      and (ov_l.get("hatch") or []), "局部剖：底部盲槽窗口 + 窗口内剖面线")
check(ov_l is not None and len((ov_l.get("windows") or [])[0]) == 4,
      "局部剖：窗口为夹紧到视图内的矩形")

# 沉头孔：剖切后暴露的微小特征 → 局部放大原子（洞步 2.5 / 沉孔深 5）
feat_hole = {"slots": [], "holes": [{
    "axis": 2, "count": 2, "diameter": 10.0,
    "counterbore": {"diameter": 15.0, "depth": 5.0}, "depth": 12.0,
    "segments": [{"d": 15.0, "t0": 7.0, "t1": 12.0}, {"d": 10.0, "t0": 0.0, "t1": 7.0}],
    "positions": [[50.0, 30.0, 0.0], [60.0, 30.0, 0.0]]}]}
dd_h = KR._auto_details(feat_hole, {"planes": []}, va, "left", 0.25,
                        view_bbox=[-120.0, 0.0, 0.0, 60.0], bbox=[0.0, 0.0, 0.0, 100.0, 100.0, 40.0])
check(len(dd_h) == 1 and dd_h[0]["kinds"] == ["hole"] and dd_h[0]["min_dim"] == 2.5,
      "沉头孔微小特征（肩宽 2.5 / 沉孔深 5）→ 局部放大原子 kind=hole")
feat_hole_b = {"slots": [], "holes": [{
    "axis": 2, "count": 1, "diameter": 10.0, "counterbore": {"diameter": 15.0, "depth": 5.0},
    "segments": [{"d": 15.0, "t0": 7.0, "t1": 12.0}, {"d": 10.0, "t0": 0.0, "t1": 7.0}],
    "positions": [[2.0, 3.0, 0.0]]}]}
ov_h3 = KR._section_style_override(None, _FakeSRP, {}, va_h, "left", proj_fake,
                                   proj_fake["left"], feat_hole_b, 1.0, "local",
                                   section_meta={"view": "left", "cut_origin": [5.0, 0.0, 0.0]})
check(ov_h3 is not None and len(ov_h3.get("windows") or []) == 1,
      "局部剖：沉头孔窗口入选（剖切面过孔轴）")
# 同一特征（同规格沉头孔）多个位置 → 只开一个局部剖窗口（老逻辑会开 2 个不重叠窗口）
feat_two = {"slots": [], "holes": [{
    "axis": 2, "count": 2, "diameter": 3.0, "counterbore": {"diameter": 6.0, "depth": 5.0},
    "segments": [{"d": 6.0, "t0": 2.0, "t1": 7.0}, {"d": 3.0, "t0": 0.0, "t1": 2.0}],
    "positions": [[2.0, 2.0, 0.0], [2.0, -10.0, 0.0]]}]}
ov_h4 = KR._section_style_override(None, _FakeSRP, {}, va_h, "left", proj_fake,
                                   proj_fake["left"], feat_two, 1.0, "local")
check(ov_h4 is not None and len(ov_h4.get("windows") or []) == 1,
      "局部剖：同规格沉头孔多个位置只开一个窗口（重复特征过滤）")

# NX 螺纹特征 → 挂到孔组 + 螺纹标注文字
_feat_t = {"slots": [], "holes": [
    {"axis": 2, "count": 6, "diameter": 4.6, "counterbore": {"diameter": 5.0, "depth": 19.77},
     "segments": [{"d": 5.0, "t0": 59.73, "t1": 79.5}], "positions": [[-14.5, -25.1, 0.0]]},
    {"axis": 1, "count": 2, "diameter": 15.0, "counterbore": {"diameter": 16.0, "depth": 14.76},
     "segments": [{"d": 16.0, "t0": 17.24, "t1": 32.0}], "positions": [[0.0, 0.0, 46.0]]}]}
KR._attach_threads(_feat_t, [
    {"size": "M5 x 0.8", "standard": "Metric Coarse", "length": 20.0, "major": 5.0,
     "minor": 4.134, "bbox": [-17, -28, 59, -11, -22, 80]},
    {"size": "M16 x 2", "standard": "Metric Coarse", "length": 20.0, "major": 16.0,
     "minor": 13.835, "bbox": [-8, 17, 38, 8, 32, 53]}])
check(_feat_t["holes"][0]["thread"]["size"] == "M5×0.8"
      and _feat_t["holes"][1]["thread"]["size"] == "M16×2",
      "螺纹特征按大径挂到孔组（M5×0.8 / M16×2）")
check(KR._thread_callout(_feat_t["holes"][0]) == "6×M5×0.8-6H↓20",
      "螺纹标注文字：6×M5×0.8-6H↓20")
# 同一内螺纹组的重复记录（NX 每孔一个 Thread 特征）不得掉进外螺纹分支生成假外螺纹
_feat_t2 = {"slots": [], "holes": [{"axis": 2, "count": 6, "diameter": 4.6,
            "counterbore": {"diameter": 5.0, "depth": 19.77},
            "segments": [{"d": 5.0, "t0": 59.73, "t1": 79.5}],
            "positions": [[-14.5, -25.1, 0.0]]}]}
KR._attach_threads(_feat_t2, [
    {"size": "M5 x 0.8", "length": 20.0, "major": 5.0, "external": False},
    {"size": "M5 x 0.8", "length": 20.0, "major": 5.0, "external": False}],
    {"cylinders": [{"diameter_mm": 5.0, "axis": [0, 0, 1],
                    "axis_point_mm": [-14.5, -25.1, 0.0], "axial_range_mm": [59.73, 79.5]}]})
check(_feat_t2["holes"][0]["thread"]["size"] == "M5×0.8" and not _feat_t2.get("threads_external"),
      "内螺纹重复记录只挂一次，不生成假外螺纹条目")

# 装配局部放大：只在「两个及以上互相接触的微小零件」触发
_va_t = {"front": ([0.0, 0.0, 1.0], [1.0, 0.0, 0.0])}
_proj_t = {"front": {"bbox_2d": [0.0, 0.0, 4000.0, 1000.0]}}
_asm_t = {"components": [
    {"name": "零件A", "bbox": [0.0, 0.0, 0.0, 20.0, 20.0, 20.0]},
    {"name": "零件B", "bbox": [20.0, 0.0, 0.0, 40.0, 20.0, 20.0]}]}
_dd_t = KR._asm_details(_asm_t, _va_t, "front", _proj_t, 0.25)
check(len(_dd_t) == 1 and _dd_t[0]["key"] == "micro",
      "装配局部放大：两块互相接触的微小零件 → 1 张")
_asm_t2 = {"components": [
    {"name": "零件A", "bbox": [0.0, 0.0, 0.0, 20.0, 20.0, 20.0]},
    {"name": "零件B", "bbox": [60.0, 0.0, 0.0, 80.0, 20.0, 20.0]}]}
_dd_t2 = KR._asm_details(_asm_t2, _va_t, "front", _proj_t, 0.25)
check(len(_dd_t2) == 0, "装配局部放大：互不接触的微小零件 → 不生成")
_asm_t3 = {"components": [
    {"name": "零件A", "bbox": [0.0, 0.0, 0.0, 20.0, 20.0, 20.0]},
    {"name": "螺钉M8", "bbox": [20.0, 0.0, 0.0, 40.0, 20.0, 20.0]}]}
_dd_t3 = KR._asm_details(_asm_t3, _va_t, "front", _proj_t, 0.25)
check(len(_dd_t3) == 0, "装配局部放大：紧固件不参与组合")
_asm_t4 = {"components": [
    {"name": "大零件", "bbox": [0.0, 0.0, 0.0, 400.0, 20.0, 20.0]},
    {"name": "零件A", "bbox": [400.0, 0.0, 0.0, 420.0, 20.0, 20.0]}]}
_dd_t4 = KR._asm_details(_asm_t4, _va_t, "front", _proj_t, 0.25)
check(len(_dd_t4) == 0, "装配局部放大：非微小零件不参与（大零件+小零件）")

# 装配球标暴露面积比（z-buffer）：后画的更近零件遮挡前面零件 → 被遮挡者 ratio 0、露出者 1
import numpy as _np  # noqa: E402
_Vlo = _np.array([[0.0, 0.0, 0.0], [10.0, 0.0, 0.0], [0.0, 10.0, 0.0], [10.0, 10.0, 0.0]])
_Thi = _np.array([[0, 1, 2], [1, 3, 2]])
_Vhi = _Vlo.copy()
_Vhi[:, 2] = 5.0
_vr = KR._view_visible_ratio([(_Vlo, _Thi), (_Vhi, _Thi)], [0.0, 0.0, 1.0], [1.0, 0.0, 0.0], h=1.0)
check(_vr[0]["ratio"] < 0.05 and _vr[1]["ratio"] > 0.95,
      "装配球标暴露比：被遮挡零件 ≈0，完全露出的零件 ≈1")
_expo_t = KR._asm_exposure({"components": [{"name": "A"}]}, {"front": ([0, 0, 1], [1, 0, 0])},
                           ["front"], "")
check(_expo_t.get("front") == [None], "装配球标暴露比：缺 bbox/STEP 时安全返回空位")
_cb_t = [0.0, 0.0, 0.0, 10.0, 10.0, 10.0]
check(KR._asm_cut_hit(_cb_t, {"eye": [0.0, 1.0, 0.0], "origin": [0.0, 5.0, 0.0]})
      and not KR._asm_cut_hit(_cb_t, {"eye": [0.0, 1.0, 0.0], "origin": [0.0, 20.0, 0.0]}),
      "装配剖视暴露：剖切平面穿过包围盒才算被切到")


print()
if failures:
    print("失败 %d 项" % len(failures))
    for item in failures:
        print("  - " + item)
    sys.exit(1)
print("全部通过")
sys.exit(0)
