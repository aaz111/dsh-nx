# -*- coding: utf-8 -*-
"""gear_geom 的纯几何单测（不依赖 NXOpen / GC 工具箱）。

覆盖无 GC 渐开线齿轮的齿廓数学：
  1. 分度圆/基圆/齿顶/齿根半径（外直齿、斜齿、内直齿、变位）
  2. 端面参数：m_t = m_n/cosβ，α_t = atan(tanα_n/cosβ)，扭转率 tanβ/r
  3. 齿廓面积与 GC 圆柱齿轮实测体积对比（GC 特征实测值，误差 < 0.5%）
  4. 点列闭合、无重复点、逆时针（正面积）、无自交
  5. 齿根 Bezier 过渡（root_fillet=True）与径向直连（False）的差异及半径范围
  6. 变位系数 x 影响：齿顶/齿根半径与齿厚

运行：python -X utf8 test_gear_geom.py
"""
import sys
import os
import math

HERE = os.path.dirname(os.path.abspath(__file__))
PY = os.path.join(os.path.dirname(HERE), "dsh-nx", "python")
sys.path.insert(0, PY)

import gear_geom as G  # noqa: E402

failures = []


def check(cond, msg):
    print(("  PASS  " if cond else "  FAIL  ") + msg)
    if not cond:
        failures.append(msg)


def _ccw(p, q, r):
    return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])


def _seg_cross(a, b, c, d):
    d1 = _ccw(a, b, c)
    d2 = _ccw(a, b, d)
    d3 = _ccw(c, d, a)
    d4 = _ccw(c, d, b)
    return ((d1 > 0) != (d2 > 0)) and ((d3 > 0) != (d4 > 0))


def self_intersections(pts):
    n = len(pts)
    cnt = 0
    for i in range(n):
        for j in range(i + 2, n):
            if i == 0 and j == n - 1:
                continue
            if _seg_cross(pts[i], pts[(i + 1) % n], pts[j], pts[(j + 1) % n]):
                cnt += 1
    return cnt


# ---- 1. 直齿参数 ---------------------------------------------------------
d = G.gear_dims(2, 20, 20.0, 0.0)
check(abs(d["r"] - 20.0) < 1e-9, "直齿分度圆 r = m·z/2 = 20")
check(abs(d["rb"] - 20.0 * math.cos(math.radians(20.0))) < 1e-9, "基圆 rb = r·cosα")
check(abs(d["ra"] - 22.0) < 1e-9, "齿顶圆 ra = r + ha*·m = 22")
check(abs(d["rf"] - 17.5) < 1e-9, "齿根圆 rf = r − (ha*+c*)·m = 17.5")

# ---- 2. 斜齿端面参数与扭转率 ---------------------------------------------
dh = G.gear_dims(2, 20, 20.0, 15.0)
mt = 2.0 / math.cos(math.radians(15.0))
check(abs(dh["mt"] - mt) < 1e-9, "斜齿 m_t = m_n/cosβ")
check(abs(dh["alpha_t"] - math.atan(math.tan(math.radians(20.0)) / math.cos(math.radians(15.0)))) < 1e-9,
      "斜齿 α_t = atan(tanα_n/cosβ)")
check(abs(dh["r"] - 0.5 * mt * 20) < 1e-9, "斜齿分度圆 r = m_t·z/2")
kk = G.twist_rate(2, 20, 15.0)
check(abs(kk - math.tan(math.radians(15.0)) / dh["r"]) < 1e-12, "扭转率 = tanβ/r")
check(abs(math.degrees(kk * 25.0) - 18.5365) < 1e-3, "B=25 时总扭转 18.5365°（右旋）")

# ---- 3. 齿廓面积 vs GC 实测体积 ------------------------------------------
cases = [
    ("外直齿 m2 z20 B20", dict(module=2, teeth=20, pressure_angle=20, helix_angle=0, internal=False),
     20.0, 24696.3),
    ("外斜齿 m2 z20 β15 B25", dict(module=2, teeth=20, pressure_angle=20, helix_angle=15, internal=False),
     25.0, 33135.5),
    ("内直齿 m2 z40 B20 外径100", dict(module=2, teeth=40, pressure_angle=20, helix_angle=0, internal=True),
     20.0, 56222.8),
    ("人字齿 m2 z24 β20 B30", dict(module=2, teeth=24, pressure_angle=20, helix_angle=20, internal=False),
     30.0, 60728.9),
]
for name, kw, face, gc in cases:
    pts = G.involute_profile(**kw)
    a = G.profile_area(pts)
    if kw["internal"]:
        vol = (math.pi * 50.0 ** 2 - a) * face
    else:
        vol = a * face
    rel = abs(vol - gc) / gc
    check(rel < 0.005, "%s: 体积 %.1f vs GC %.1f（相差 %.2f%% < 0.5%%）" % (name, vol, gc, rel * 100))

# ---- 4. 点列闭合 / 顺序 / 半径范围 / 自交 ----------------------------------
pf = G.involute_profile(2, 20, 20.0, 0.0)                      # 默认 Bezier 齿根过渡
pr = G.involute_profile(2, 20, 20.0, 0.0, root_fillet=False)   # 径向直连
d2 = G.gear_dims(2, 20, 20.0, 0.0)
check(len(pf) == 20 * (8 + 9 + 2 + 8 + 8 + 3) - 20, "齿根过渡点列数 = 37 点/齿 × 20 = 740（根弧末点与下齿首点去重）")
check(len(pr) == 20 * (8 + 1 + 2 + 8 + 3), "径向直连点列数 = 22 点/齿 × 20 = 440")
for nm, pp in (("齿根过渡", pf), ("径向直连", pr)):
    check(G.profile_area(pp) > 0, "%s 外齿廓逆时针（有向面积为正）" % nm)
    check((pp[0][0] - pp[-1][0]) ** 2 + (pp[0][1] - pp[-1][1]) ** 2 > 1e-8, "%s 首尾点不重复" % nm)
    dup = sum(1 for i in range(len(pp))
              if abs(pp[i][0] - pp[i - 1][0]) < 1e-9 and abs(pp[i][1] - pp[i - 1][1]) < 1e-9)
    check(dup == 0, "%s 无相邻重复点" % nm)
    rs = [math.hypot(x, y) for x, y in pp]
    check(abs(max(rs) - d2["ra"]) < 1e-6, "%s 最大半径 = 齿顶圆 22" % nm)
    check(abs(min(rs) - d2["rf"]) < 1e-6, "%s 最小半径 = 齿根圆 17.5" % nm)
    check(self_intersections(pp) == 0, "%s 无自交" % nm)

# ---- 5. 齿根过渡：去掉角部材料（面积略小），对 GC 体积 24696.3 → 24693.1 --
af = G.profile_area(pf)
ar = G.profile_area(pr)
check(af < ar, "齿根 Bezier 过渡比径向直连略少材料（%.2f < %.2f mm²）" % (af, ar))
check(abs(af * 20.0 - 24696.3) / 24696.3 < 0.002,
      "齿根过渡齿廓体积 %.1f vs GC 24696.3（%.3f%%）" % (af * 20.0, 100 * (af * 20.0 - 24696.3) / 24696.3))

# ---- 6. 变位 --------------------------------------------------------------
ds = G.gear_dims(2, 20, 20.0, 0.0, profile_shift=0.5)
check(abs(ds["ra"] - 23.0) < 1e-9, "变位 x=+0.5：齿顶圆 46")
check(abs(ds["rf"] - 18.5) < 1e-9, "变位 x=+0.5：齿根圆 37")
ps = G.involute_profile(2, 20, 20.0, 0.0, profile_shift=0.5)
check(G.profile_area(ps) > af, "正变位齿厚增大（面积增大）")
check(abs(G.tooth_thickness_at_pitch(2, 20, 20.0) - math.pi * 2 / 2.0) < 1e-9,
      "x=0 分度圆齿厚 = πm/2")

# ---- 7. 内齿参数 ----------------------------------------------------------
di = G.gear_dims(2, 40, 20.0, 0.0, internal=True)
check(abs(di["ra"] - 38.0) < 1e-9 and abs(di["rf"] - 42.5) < 1e-9,
      "内直齿 m2 z40：齿顶圆 76 / 齿根圆 85")
pi = G.involute_profile(2, 40, 20.0, 0.0, internal=True)
check(len(pi) == 40 * (8 + 1 + 2 + 8 + 3) - 40, "内齿廓点列数 = 840（每齿 21 点，去重后）")
check(G.profile_area(pi) > 0, "内齿空间廓逆时针（正面积）")
check(abs(max(math.hypot(x, y) for x, y in pi) - di["rf"]) < 1e-6, "内齿廓最大半径 = 齿根圆 42.5")

# ---- 8. 参数校验 ----------------------------------------------------------
try:
    G.gear_dims(2, 2)
    check(False, "teeth < 3 必须抛 ValueError")
except ValueError:
    check(True, "teeth < 3 抛 ValueError")
try:
    G.gear_dims(0, 20)
    check(False, "module <= 0 必须抛 ValueError")
except ValueError:
    check(True, "module <= 0 抛 ValueError")


# ---- 9. 齿条 rack ----------------------------------------------------------
rd = G.rack_dims(2, 16, 20.0, 1.0, 0.25, 0.0, 2.0)
check(abs(rd["pitch"] - math.pi * 2) < 1e-9 and abs(rd["length"] - 16 * math.pi * 2) < 1e-9,
      "齿条 p=πm=6.283, L=z·p=100.531")
check(abs(rd["ha"] - 2) < 1e-9 and abs(rd["hf"] - 2.5) < 1e-9 and abs(rd["depth"] - 4.5) < 1e-9,
      "齿条齿顶 2 / 齿根 2.5 / 全齿高 4.5")
check(abs(rd["w_tip"] - 1.6857) < 1e-3 and abs(rd["w_root"] - 4.9614) < 1e-3,
      "齿顶宽 1.686 / 齿根宽 4.961（πm/2 ± h·tanα）")
rp = G.rack_profile(2, 16, 20.0, 1.0, 0.25, 0.0, 2.0)
check(len(rp) == 68, "齿条轮廓 68 点（16 齿 × 4 + 4）")
area_r = G.profile_area(rp)
area_a = G.rack_area_analytic(2, 16, 20.0, 1.0, 0.25, 0.0, 2.0)
check(abs(area_r - area_a) < 1e-6, "齿条面积 = 解析面积 440.360 mm²")
check(self_intersections(rp) == 0, "齿条轮廓无自交")
check(abs(area_r * 20.0 - 8807.19) < 0.1, "齿条体积（B=20）= 8807.19 mm³")
xs_r = [q[0] for q in rp]
ys_r = [q[1] for q in rp]
check(abs(min(xs_r)) < 1e-9 and abs(max(xs_r) - 16 * math.pi * 2) < 1e-6,
      "齿条 X 范围 0..100.531")
check(abs(min(ys_r) + 4.5) < 1e-9 and abs(max(ys_r) - 2.0) < 1e-9,
      "齿条 Y 范围 -4.5..+2（齿顶线 +2，齿根线 -2.5，底板厚 2）")
try:
    G.rack_dims(2, 0)
    check(False, "齿条 teeth < 1 必须抛 ValueError")
except ValueError:
    check(True, "齿条 teeth < 1 抛 ValueError")

# ---- 10. 锥齿轮（相交轴，Tredgold 当量齿轮） --------------------------------
bd = G.bevel_dims(2.5, 20, 45.0, 0.3)
check(abs(bd["R"] - 35.3553) < 1e-3 and abs(bd["b"] - 10.6066) < 1e-3,
      "锥齿轮 m2.5 z20 δ45: R=r/sinδ=35.355, b=Φ_R·R=10.607")
check(bd["z_v"] == 28, "当量齿数 z_v = round(z/cosδ) = 28")
check(abs(bd["tip_diameter"] - 53.5355) < 1e-3 and abs(bd["root_diameter"] - 45.5806) < 1e-3,
      "大端齿顶圆 53.536 / 齿根圆 45.581 = d ± 2h·cosδ")
check(abs(G.bevel_scale_min(bd) - 0.7) < 1e-9, "小端缩放比 (R−b)/R = 0.7")
bp, bd2 = G.bevel_profile(2.5, 20, 45.0, 0.3)
check(len(bp) == 28 * 37 and G.profile_area(bp) > 0, "当量齿轮齿廓 1036 点（28 齿 × 37）")
check(abs(G.bevel_dims(2.5, 20, 45.0, 0.3, face_width=8.0)["b"] - 8.0) < 1e-9,
      "faceWidth 直接给定 b=8 mm")
try:
    G.bevel_dims(2.5, 20, 90.0)
    check(False, "coneAngle=90 必须抛 ValueError")
except ValueError:
    check(True, "coneAngle=90 抛 ValueError")
# 锥距 R、分度圆 d=50、分锥角 45° → δ/2 半锥齿轮 1:1 配对：两轮 δ 之和 90°
check(abs(bd["pitch_diameter"] - 50.0) < 1e-9, "分度圆 d = m·z = 50")

# ---- 11. 弧齿/零度弧齿锥齿轮 & 蜗杆 -----------------------------------------
_sp_r = G.bevel_twist_table(bd, 35.0, 1.0, [0.0, 0.5, 1.0])
_sp_l = G.bevel_twist_table(bd, 35.0, -1.0, [0.0, 0.5, 1.0])
_ze_r = G.bevel_twist_table(bd, 0.0, 1.0, [0.0, 0.5, 1.0])
_ze_l = G.bevel_twist_table(bd, 0.0, -1.0, [0.0, 0.5, 1.0])
check(_sp_r[0] == 0.0 and abs(math.degrees(_sp_r[2]) - 20.101) < 0.05, "弧齿 βm=35° 右旋：小端扭转 20.10°")
check(abs(_sp_l[2] + _sp_r[2]) < 1e-9, "弧齿左/右旋扭转镜像")
check(abs(_ze_r[1]) > 1e-3 and abs(_ze_r[2]) < 0.01, "零度弧齿：中段弯曲 1.14°、小端净扭角 ≈0（−0.30°）")
check(abs(_ze_l[1] + _ze_r[1]) < 1e-9, "零度弧齿左/右旋镜像")
wd = G.worm_dims(2.0, 1, 10.0, 40.0)
check(abs(wd["lead"] - 2 * math.pi) < 1e-9 and abs(wd["lead_angle"] - 5.7106) < 1e-3,
      "蜗杆 m2 z1=1 q10：导程 6.283、导程角 5.711°")
check(abs(wd["tip_diameter"] - 24.0) < 1e-9 and abs(wd["root_diameter"] - 15.0) < 1e-9,
      "蜗杆齿顶 Ø24 / 齿根 Ø15")
wp = G.worm_profile(2.0, 1, 10.0)
area_w = G.profile_area(wp)
check(len(wp) >= 200 and area_w > 0, "蜗杆横截面默认加密到 %d 点（flank32/tip64/root120）、正面积" % len(wp))
check(abs(area_w - 316.6) < 0.5, "蜗杆横截面面积 %.2f mm²（解析 317.01）" % area_w)
check(abs(G.worm_area_analytic(2.0, 1, 10.0) - 317.009) < 0.05, "蜗杆解析截面积 317.01 mm²")
_tip = [q for q in wp if math.hypot(q[0], q[1]) > 11.99]
check(len(_tip) >= 60, "蜗杆齿顶圆弧 ≥60 个采样点（样条平滑，无 V 形凹陷）")

# ---- 12. 蜗轮（配套蜗杆 wheel） ---------------------------------------------
ww = G.worm_wheel_dims(2, 30, 1, 10, 20.0)
check(abs(ww["d1"] - 20) < 1e-9 and abs(ww["d2"] - 60) < 1e-9 and abs(ww["center_distance"] - 40) < 1e-9,
      "蜗轮 m2 z2=30 配 q10 z1=1：d1=20 d2=60 中心距 a=40")
check(abs(ww["lead_angle"] - 5.7106) < 1e-3 and abs(ww["helix_angle"] - 5.7106) < 1e-3,
      "蜗轮螺旋角 β2 = 蜗杆导程角 γ = 5.711°")
check(abs(ww["throat_radius"] - 8.0) < 1e-9,
      "环面喉部圆弧半径 = 蜗杆齿根半径 7.5 + c·m 0.5 = 8.0（= r1 − ha）")
check(abs(ww["tip_diameter"] - 64) < 1e-9 and abs(ww["outer_diameter"] - 68) < 1e-9
      and abs(ww["root_diameter"] - 55) < 1e-9,
      "蜗轮喉圆 Ø64 / 毛坯外径 Ø68 (= d_a2 + 2m) / 齿根 Ø55")
check(abs(ww["ra_blank"] - 34) < 1e-9 and abs(ww["ra2"] - 32) < 1e-9,
      "毛坯齿顶半径 34、喉圆半径 32（只削齿顶 2 mm = 1 个模数）")
_dw = G.gear_dims(ww["mn"], 30, math.degrees(ww["alpha_n"]), ww["helix_angle"])
check(abs(_dw["mt"] - 2.0) < 1e-9 and abs(math.degrees(_dw["alpha_t"]) - 20.0) < 1e-6,
      "蜗轮法向换算回端面：m_t=2、α_t=20°")
check(abs(math.degrees(ww["twist_total"]) - 3.8197) < 1e-3, "齿宽 20 上总扭转 3.82°")
check(abs(G.throat_tip_radius(ww, 10.0) - 32.0) < 1e-9,
      "环面喉部：中面齿顶半径 32（喉圆 Ø64）")
check(abs(G.throat_tip_radius(ww, 0.0) - 34.0) < 1e-9 and abs(G.throat_tip_radius(ww, 20.0) - 34.0) < 1e-9,
      "环面喉部：齿宽两端齿顶半径 34（外径 Ø68）")
check(abs(G.throat_tip_radius(ww, 12.5) - (40.0 - math.sqrt(64.0 - 6.25))) < 1e-9,
      "环面喉部：轴向剖面为圆弧 r(z)=a−√(r_throat²−(z−b/2)²)，z=12.5 → 32.401")
_stdp = G.involute_profile(ww["mn"], 30, math.degrees(ww["alpha_n"]), ww["helix_angle"],
                           1.0, 0.25, 0.0, False, 8, 2, 3, root_fillet=True)
_raised = G.raise_crest(_stdp, 31.0, 34.0)
_cl = G.clamp_radius(_raised, 32.0)
_rs = [math.hypot(x, y) for x, y in _cl]
check(max(_rs) <= 32.0 + 1e-9 and abs(min(_rs) - 27.5) < 1e-9,
      "clamp_radius 把齿顶压到 32、齿根 27.5 保留（每个齿都被削）")
check(abs(max(_rs) - 32.0) < 1e-9 and sum(1 for r in _rs if abs(r - 32.0) < 1e-9) >= 60,
      "clamp_radius 每个齿的齿顶都压到 r=32 圆弧上（≥60 点）")

# ---- 13. 蜗杆滚刀展成包络（worm_wheel_envelope_section） --------------------
_ep = G.worm_wheel_envelope_section(2, 30, 1, 10, 20.0, 10.0, n_phi=240)
check(len(_ep) == 30 * 48, "展成截面 1440 点（30 齿 × 48 点/齿距）")
_ers = [math.hypot(x, y) for x, y in _ep]
check(abs(min(_ers) - 27.5) < 0.01 and abs(max(_ers) - 32.0) < 0.01,
      "展成中面 z=10：齿根 27.5（= a − 滚刀齿顶 12.5）、齿顶 32（喉圆 Ø64）")
_eang = [math.degrees(math.atan2(y, x)) % 360.0 for (x, y) in _ep]
_sector = sorted((a, r) for a, r in zip(_eang, _ers) if 84.0 <= a < 96.0)
_above = [a for a, r in _sector if r > 30.0]
check(abs((max(_above) - min(_above)) - 6.0) < 0.3,
      "展成中面节圆齿厚 6.00° = 3.142 mm = πm/2（滚刀与蜗轮节圆齿厚共轭）")
check(abs(G.profile_area(_ep) - 2814.0) < 2.0,
      "展成中面截面积 2814 mm²（齿距一半齿、一半槽，根部 27.5）")
_e0 = G.worm_wheel_envelope_section(2, 30, 1, 10, 20.0, 0.0, n_phi=240)
_e0r = [math.hypot(x, y) for x, y in _e0]
check(abs(min(_e0r) - 32.537) < 0.02 and abs(max(_e0r) - 34.0) < 1e-6,
      "展成端面 z=0：滚刀只能够到 32.54（√(12.5²−10²) → 齿顶 34−…），外径 34 保留（浅槽）")
# 30 个齿：中面 30 个齿槽（齿宽 20 > 0.75·d_a1=18 时端面齿不完整，故用中面计数）
_elow = [r < 31.5 for r in _ers]
_nrun = sum(1 for i in range(len(_elow)) if _elow[i] and not _elow[i - 1])
check(_nrun == 30, "展成中面 30 个齿槽（30 齿全周，齿根 <31.5 的槽 30 个）")

# ---- 14. 等弧长重采样（消除周期样条波纹/锯齿） --------------------------------
_pr = G.involute_profile(2, 20, 20.0, 0.0, 1.0, 0.25, 0.0, False, 8, 2, 3, root_fillet=True)
_per = G.polygon_perimeter(_pr)
check(_per > 120.0, "P1(z20 m2) 齿廓周长 %.1f mm > 120" % _per)
_pr1500 = G.resample_closed(_pr, 1500)
check(len(_pr1500) == 1500, "resample_closed 输出 1500 点")
_tot = sum(math.hypot(_pr1500[(i + 1) % 1500][0] - _pr1500[i][0],
                      _pr1500[(i + 1) % 1500][1] - _pr1500[i][1]) for i in range(1500))
check(abs(_tot - _per) < 0.005 * _per, "等弧长重采样：折线总长 = 原周长（差 <0.5%，角点弦差）")
def _seg_dist(p, a, b):
    abx, aby = b[0] - a[0], b[1] - a[1]
    L2 = abx * abx + aby * aby
    t = ((p[0] - a[0]) * abx + (p[1] - a[1]) * aby) / L2 if L2 > 0 else 0.0
    t = max(0.0, min(1.0, t))
    return math.hypot(p[0] - (a[0] + t * abx), p[1] - (a[1] + t * aby))


_on = max(min(_seg_dist(p, _pr[i], _pr[(i + 1) % len(_pr)]) for i in range(len(_pr)))
          for p in _pr1500)
check(_on < 1e-6, "等弧长重采样：所有点都在原齿廓折线上")
check(abs(G.profile_area(_pr1500) - G.profile_area(_pr)) / G.profile_area(_pr) < 0.005,
      "等弧长重采样保持齿廓面积（误差 <0.5%）")

# ---- 15. 最小二乘极点拟合（ByPoles 光滑截面） --------------------------------
_poles, _dev = G.fit_closed_bspline(G.round_corners(_pr, 0.30), 620)
check(len(_poles) == 620, "fit_closed_bspline 返回 620 个极点")
check(_dev < 0.05, "拟合最大偏差 %.4f mm < 0.05（角点圆化）" % _dev)
check(all(abs(p[0]) < 25 and abs(p[1]) < 25 for p in _poles), "极点都在齿轮附近（有界）")
# 极点生成的均匀周期三次 B 样条面积应接近原轮廓
_sam = []
_M = 620
for k in range(2000):
    t = _M * k / 2000.0
    cx = cy = 0.0
    for j in range(-2, 3):
        w = G._cardinal_bspline(t - (int(t) + j))
        if w:
            i = (int(t) + j) % _M
            cx += w * _poles[i][0]
            cy += w * _poles[i][1]
    _sam.append((cx, cy))
check(abs(G.profile_area(_sam) - G.profile_area(_pr)) / G.profile_area(_pr) < 0.01,
      "拟合样条面积与原齿廓差 <1%% (%.2f vs %.2f)" % (G.profile_area(_sam), G.profile_area(_pr)))


# ---- simplify_open：样条过点的 RDP 去点（nx_gear 提速用）
_wp = G.worm_profile(2, 1, 10)
_sim = G.simplify_open(_wp, 0.01)
check(len(_sim) < len(_wp) * 0.8, "simplify_open 简化蜗杆轮廓 %d -> %d 点" % (len(_wp), len(_sim)))
check(_sim[0] == _wp[0] and _sim[-1] == _wp[-1], "simplify_open 保留首尾点")
_j = 0
_worst = 0.0
for _p in _wp:
    if _j < len(_sim) and _p == _sim[_j]:
        _j += 1
        continue
    _a = _sim[_j - 1]
    _b = _sim[_j]
    _vx, _vy = _b[0] - _a[0], _b[1] - _a[1]
    _L2 = _vx * _vx + _vy * _vy
    if _L2 > 1e-18:
        _t = ((_p[0] - _a[0]) * _vx + (_p[1] - _a[1]) * _vy) / _L2
        _t = max(0.0, min(1.0, _t))
        _ux, _uy = _a[0] + _t * _vx, _a[1] + _t * _vy
        _worst = max(_worst, math.hypot(_p[0] - _ux, _p[1] - _uy))
check(_worst <= 0.01 + 1e-9, "simplify_open 去掉的点到相邻弦距离 <= tol (%.4f)" % _worst)


# ---- sample_closed_bspline：拟合周期 B 样条采样（nx_gear 用插值样条重建 ByPoles 曲线）
_circ = [(10.0 * math.cos(2 * math.pi * i / 360), 10.0 * math.sin(2 * math.pi * i / 360)) for i in range(360)]
_poles, _dev = G.fit_closed_bspline(_circ, 48)
_smp = G.sample_closed_bspline(_poles, 4)
check(len(_smp) == 48 * 4, "sample_closed_bspline 点数 = 极点数×每段采样数")
_r = max(math.hypot(x, y) for x, y in _smp)
check(abs(_r - 10.0) < 0.01, "sample_closed_bspline 圆半径误差 <0.01 (%.5f)" % _r)


print()
if failures:
    print("失败 %d 项" % len(failures))
    for item in failures:
        print("  - " + item)
    sys.exit(1)
print("全部通过")
sys.exit(0)
