# -*- coding: utf-8 -*-
"""kit_render.py — 在带 OCP 的 python 里跑：按 kit_rules 的结论把 STEP 画成 GB 工程图。

由 kit_draw.render() 调用，读一个 job JSON，输出一行 `KIT_RESULT <json>`。

job = {
  "step": "...", "out_dir": "...", "name": "...",
  "pdf"/"png"/"dxf"/"audit_png": 路径,
  "rules": {
      "size": "A3",           # 图幅（kit 命名：A4H/A3/A2/A1/A0）
      "scale": 1.0,           # 视图比例
      "views": ["front", "top", "left"],   # 特征覆盖选出的视图
      "section": {"cut_origin": [x,y,z]} | None,
      "gap": 24.0,            # 视图间距 mm
      "corridor": 20.0,       # 尺寸走廊 mm
      "first_angle_pair": false,
      "features": {...}       # kit_features.feature_summary 的结论
  },
  "meta": {"title","material","drawing_no","designer","quantity","unit_name"}
}

视图布局：按第一角网格（GB/T 14692）——
  主视在中间，俯视在其正下方，仰视在上方，左视在右，右视在左。
所有视图同一比例，落在同一个块里；块居中于可用区（扣掉标题栏）。
"""
from __future__ import annotations

import json
import math
import os
import sys
import time
import traceback

KIT_SCRIPTS = os.environ.get("GB_DRAWING_KIT_SCRIPTS") or r"C:\Users\a1053\.dsh\skills\gb-drawing-kit\scripts"
if KIT_SCRIPTS not in sys.path:
    sys.path.insert(0, KIT_SCRIPTS)

PREFIX = "KIT_RESULT "


def emit(payload):
    sys.stdout.write(PREFIX + json.dumps(payload, ensure_ascii=False, default=str) + "\n")
    sys.stdout.flush()


def place_pt(pt, origin, bb, scale):
    return (origin[0] + (pt[0] - bb[0]) * scale,
            origin[1] + (pt[1] - bb[1]) * scale)


def draw_layer_entities(sheet, layer_map, origin, bb, scale):
    """HLR 分层图元 → GBDrawingSheet。CIRCLE 顺带画十字中心线。"""
    kind_map = {"OUTLINE": "visible", "HIDDEN": "hidden", "THIN": "thin", "CENTER": "center"}
    for name, ents in layer_map.items():
        kind = kind_map.get(name, "visible")
        for e in ents:
            t = e.get("type")
            try:
                if t == "LINE":
                    sheet.draw_line(place_pt(e["p1"], origin, bb, scale),
                                    place_pt(e["p2"], origin, bb, scale), kind=kind)
                elif t == "POLYLINE":
                    pts = [place_pt(p, origin, bb, scale) for p in e["points"]]
                    for a, b in zip(pts, pts[1:]):
                        sheet.draw_line(a, b, kind=kind)
                elif t == "CIRCLE":
                    c = place_pt(e["center"], origin, bb, scale)
                    r = e["radius"] * scale
                    sheet.draw_circle(c, r, kind=kind)
                    sheet.draw_cross_centerlines(c, r)
                elif t == "ARC":
                    c = place_pt(e["center"], origin, bb, scale)
                    sheet.draw_arc(c, e["radius"] * scale, e["start_deg"], e["end_deg"], kind=kind)
            except Exception:
                continue


def _segs_cross(a, b, c, d):
    """线段 ab 与 cd 是否相交（共端点不算）。"""
    def _ccw(p, q, r):
        return (r[1] - p[1]) * (q[0] - p[0]) - (q[1] - p[1]) * (r[0] - p[0])

    def _eq(p, q):
        return abs(p[0] - q[0]) < 1e-6 and abs(p[1] - q[1]) < 1e-6

    if _eq(a, c) or _eq(a, d) or _eq(b, c) or _eq(b, d):
        return False
    d1 = _ccw(a, b, c)
    d2 = _ccw(a, b, d)
    d3 = _ccw(c, d, a)
    d4 = _ccw(c, d, b)
    if ((d1 > 0 and d2 < 0) or (d1 < 0 and d2 > 0)) and ((d3 > 0 and d4 < 0) or (d3 < 0 and d4 > 0)):
        return True
    return False


def _view_uv_map(view_axis, name):
    """视图 (u,v) 与模型坐标的关系：返回 (u_ax, u_sign, v_ax, v_sign)。"""
    eye, xr = view_axis[name]
    u_ax = max(range(3), key=lambda i: abs(float(xr[i])))
    u_sg = 1.0 if float(xr[u_ax]) >= 0.0 else -1.0
    up = (float(eye[1]) * float(xr[2]) - float(eye[2]) * float(xr[1]),
          float(eye[2]) * float(xr[0]) - float(eye[0]) * float(xr[2]),
          float(eye[0]) * float(xr[1]) - float(eye[1]) * float(xr[0]))
    v_ax = max(range(3), key=lambda i: abs(up[i]))
    v_sg = 1.0 if up[v_ax] >= 0.0 else -1.0
    return u_ax, u_sg, v_ax, v_sg


def _scale_text(k):
    """放大倍数 → 国标比例文字（2 → '2:1'，2.5 → '2.5:1'，0.5 → '1:2'）。"""
    k = float(k)
    if abs(k - 1.0) < 0.02:
        return "1:1"
    if k > 1.0:
        kr = round(k, 1)
        if abs(kr - round(kr)) < 1e-9:
            return "%d:1" % int(round(kr))
        return ("%.1f:1" % kr)
    inv = 1.0 / k
    ir = round(inv, 1)
    if abs(ir - round(ir)) < 1e-9:
        return "1:%d" % int(round(ir))
    return ("1:%.1f" % ir)


def _geom_threads(summary):
    """兜底：从几何圆柱对识别螺纹（无 NX 子件 Thread 时用）。
    判据：两圆柱轴线重合（平行且轴线偏距≤0.5）、轴向重叠率≥70%、长度差≤35%、
    直径差 0.3~3.0mm；沉孔两圆柱深度差距大（长度差>35% 或重叠率低）→ 不认。
    无螺距 → size 只写 "M{大径}"（不标 ×螺距）。返回 [{size, major, minor, length, pos, arange, axis}]"""
    cy = list(summary.get("cylinders") or [])

    def _ax(c):
        try:
            a = [float(v) for v in (c.get("axis") or [0.0, 0.0, 0.0])]
            ln = math.sqrt(sum(v * v for v in a)) or 1.0
            a = [v / ln for v in a]
            pt = [float(v) for v in (c.get("axis_point_mm") or [0.0, 0.0, 0.0])]
            rg = c.get("axial_range_mm") or []
            if len(rg) != 2:
                return None
            r0, r1 = sorted((float(rg[0]), float(rg[1])))
            d = float(c.get("diameter_mm") or 0.0)
            return a, pt, r0, r1, d
        except Exception:
            return None

    items = [x for x in (_ax(c) for c in cy) if x]
    recs = []
    used = set()
    for i in range(len(items)):
        if i in used:
            continue
        a1, p1, r10, r11, d1 = items[i]
        for j in range(i + 1, len(items)):
            if j in used:
                continue
            a2, p2, r20, r21, d2 = items[j]
            cr = [a1[1] * a2[2] - a1[2] * a2[1], a1[2] * a2[0] - a1[0] * a2[2],
                  a1[0] * a2[1] - a1[1] * a2[0]]
            if math.sqrt(sum(v * v for v in cr)) > 0.05:
                continue
            dv = [p2[k] - p1[k] for k in range(3)]
            proj = sum(dv[k] * a1[k] for k in range(3))
            if math.sqrt(max(0.0, sum(v * v for v in dv) - proj * proj)) > 0.5:
                continue
            l1 = r11 - r10
            l2 = r21 - r20
            if l1 <= 0 or l2 <= 0:
                continue
            ov = min(r11, r21) - max(r10, r20)
            if ov <= 0 or ov / min(l1, l2) < 0.7:
                continue
            if abs(l1 - l2) / max(l1, l2) > 0.35:
                continue
            dd = abs(d1 - d2)
            if dd < 0.3 or dd > 3.0:
                continue
            if max(l1, l2) < 3.0 or max(d1, d2) < 3.0:
                continue          # 太短的圆柱对（倒角/沉孔浅边）不算螺纹
            major = max(d1, d2)
            minor = min(d1, d2)
            recs.append({"size": "M%g" % major, "major": major, "minor": minor,
                         "length": round(max(l1, l2), 2),
                         "pos": p1, "arange": [max(r10, r20), min(r11, r21)],
                         "axis": a1})
            used.add(i)
            used.add(j)
            break
    return recs


def _attach_threads(features, threads, summary=None):
    """把 NX 的螺纹特征（标准/规格/长度/大径…）挂到孔组（内螺纹）或外螺纹表（外螺纹）。

    内螺纹：大径 ≈ 孔组任一圆柱直径（孔径/沉孔径/段径，容差 0.6）；多组命中时用螺纹
    特征包围盒中心到孔轴点的距离挑最近 → g["thread"]（公差带 6H）。
    外螺纹（external=True 或孔径匹配不到）：在 summary["cylinders"] 里找直径≈大径的
    圆柱 → features["threads_external"]（axis/pos/axial_range；公差带 6g）。
    """
    if not features or not threads:
        return
    holes = features.get("holes") or []

    def _norm_size(sz):
        return str(sz or "").strip().replace(" x ", "×").replace(" X ", "×")

    for t in threads or []:
        try:
            major = float(t.get("major") or 0.0)
        except Exception:
            continue
        size = str(t.get("size") or "").strip()
        if major <= 0 or not size:
            continue
        _len = t.get("length")
        try:
            _len = round(float(_len), 2) if _len is not None else None
        except Exception:
            _len = None
        _ext = bool(t.get("external"))
        _unk = (t.get("kind_known") is False)   # NX 没给 tapped/shaft → 类型未知，内/外都试
        _matched = False
        if (not _ext) or _unk:
            cands = []
            _dup_in = False
            for g in holes:
                ds = [float(g.get("diameter") or 0.0)]
                cb = g.get("counterbore") or {}
                if cb:
                    ds.append(float(cb.get("diameter") or 0.0))
                for sg in (g.get("segments") or []):
                    try:
                        ds.append(float(sg.get("d")))
                    except Exception:
                        pass
                if not any(abs(major - d) <= 0.6 for d in ds if d > 0.0):
                    continue
                if g.get("thread"):
                    _dup_in = True          # 同规格的内螺纹孔组已经挂过 thread
                    continue
                cands.append(g)
            if not cands and _dup_in:
                # 同规格内螺纹已存在 → 这条“外螺纹”只是它的重复记录（NX 类型未知的记录）：
                # 不能拿内孔圆柱当外螺纹大径（阀体 M10×1.5 假外螺纹，与内螺纹同段重叠）
                _matched = True
            if cands:
                g = cands[0]
                if len(cands) > 1:
                    bb = t.get("bbox")
                    if isinstance(bb, (list, tuple)) and len(bb) == 6:
                        try:
                            cx = (float(bb[0]) + float(bb[3])) * 0.5
                            cy = (float(bb[1]) + float(bb[4])) * 0.5
                            cz = (float(bb[2]) + float(bb[5])) * 0.5

                            def _dist(gg):
                                best = 1e18
                                for pos in (gg.get("positions") or []):
                                    try:
                                        dd = ((float(pos[0]) - cx) ** 2 + (float(pos[1]) - cy) ** 2
                                              + (float(pos[2]) - cz) ** 2)
                                        if dd < best:
                                            best = dd
                                    except Exception:
                                        pass
                                return best

                            g = min(cands, key=_dist)
                        except Exception:
                            g = cands[0]
                _matched = True
                g["thread"] = {
                    "size": _norm_size(size),
                    "standard": t.get("standard"),
                    "length": _len,
                    "pitch": t.get("pitch"),
                    "major": major,
                    "minor": t.get("minor"),
                    "tap_drill": t.get("tap_drill"),
                    "tolerance": "6H",
                    "bbox": t.get("bbox"),
                }
        if _matched:
            continue
        if (not _ext) and (not _unk):
            # 内螺纹记录找不到（或对应孔组已挂过 thread）时不能当成外螺纹：
            # 否则同规格的多个内部螺纹记录会生成假的外螺纹条目（重复引线 / 视图里多出螺纹框）
            continue
        # ---- 外螺纹 ----
        ext = {
            "size": _norm_size(size),
            "standard": t.get("standard"),
            "length": _len,
            "pitch": t.get("pitch"),
            "major": major,
            "minor": t.get("minor"),
            "tolerance": "6g",
            "axis": None,
            "pos": None,
            "axial_range": None,
            "bbox": t.get("bbox"),
        }
        for c in ((summary or {}).get("cylinders") or []):
            try:
                d = float(c.get("diameter_mm") or 0.0)
            except Exception:
                continue
            if abs(d - major) <= 0.6:
                ax = c.get("axis") or [0.0, 0.0, 0.0]
                ha = max(range(3), key=lambda i: abs(float(ax[i])))
                ext["axis"] = int(ha)
                ext["pos"] = [float(v) for v in (c.get("axis_point_mm") or [0.0, 0.0, 0.0])]
                ar = c.get("axial_range_mm")
                if isinstance(ar, (list, tuple)) and len(ar) == 2:
                    ext["axial_range"] = [float(ar[0]), float(ar[1])]
                break
        if ext.get("axis") is None:
            bb = t.get("bbox")
            if isinstance(bb, (list, tuple)) and len(bb) == 6:
                ext["pos"] = [0.5 * (float(bb[0]) + float(bb[3])),
                              0.5 * (float(bb[1]) + float(bb[4])),
                              0.5 * (float(bb[2]) + float(bb[5]))]
        lst = features.setdefault("threads_external", [])
        if not any(x.get("size") == ext["size"] and abs(float(x.get("major") or 0) - major) < 0.01
                   and x.get("axis") == ext.get("axis")
                   and (x.get("axial_range") == ext.get("axial_range")) for x in lst):
            lst.append(ext)


def _thread_callout(g, with_count=True, with_depth=True):
    """螺纹孔标注文字：6×M5×0.8-6H深20（with_count=False 时不含 "6×"）。"""
    t = g.get("thread") or {}
    size = str(t.get("size") or "")
    tol = str(t.get("tolerance") or "6H")
    s = ""
    if with_count and int(g.get("count") or 1) > 1:
        s += "%d×" % int(g.get("count") or 1)
    s += "%s-%s" % (size, tol)
    ln = t.get("length")
    if with_depth and ln not in (None, ""):
        s += "深%s" % _num(ln)
    return s


def _fallback_section_loops(shape, srp, eye_dir, x_right_dir, cut_origin, tol=0.05):
    """兜底提取剖面环：kit 的 hatch_loops 只认 GeomAbs_Plane 截面；剖切面经过圆柱轴
    （如回转体中心孔）时布尔切出的截面面缺失/非平面 → kit 返回空。
    改用 BRepAlgoAPI_Section（平面与实体求交）+ ConnectEdgesToWires 取闭合环，
    投影坐标与 kit 相同（u=x·x_unit, v=x·y_unit）。不改 kit 依赖。"""
    try:
        from OCP.BRepAlgoAPI import BRepAlgoAPI_Section
        from OCP.gp import gp_Pln, gp_Pnt, gp_Dir
        from OCP.ShapeAnalysis import ShapeAnalysis_FreeBounds
        from OCP.TopTools import TopTools_HSequenceOfShape
        from OCP.TopExp import TopExp_Explorer
        from OCP.TopAbs import TopAbs_WIRE, TopAbs_EDGE, TopAbs_REVERSED
        from OCP.TopoDS import TopoDS
        from OCP.BRepAdaptor import BRepAdaptor_Curve
    except Exception:
        return []
    ocp = srp._import_ocp()
    eye_unit = srp._unit_vec(eye_dir)
    x_unit = srp._unit_vec(x_right_dir)
    y_unit = srp._vec_cross(eye_unit, x_unit)
    origin = [float(v) for v in cut_origin]
    try:
        pln = gp_Pln(gp_Pnt(origin[0], origin[1], origin[2]),
                     gp_Dir(eye_unit[0], eye_unit[1], eye_unit[2]))
        sec = BRepAlgoAPI_Section(shape, pln)
        sec.Build()
        if not sec.IsDone():
            return []
        sh = sec.Shape()
        eseq = TopTools_HSequenceOfShape()
        ee = TopExp_Explorer(sh, TopAbs_EDGE)
        while ee.More():
            eseq.Append(ee.Current())
            ee.Next()
        wseq = TopTools_HSequenceOfShape()
        ShapeAnalysis_FreeBounds.ConnectEdgesToWires_s(eseq, 1e-3, False, wseq)
    except Exception:
        return []
    loops = []
    for wi in range(1, wseq.Length() + 1):
        try:
            w = TopoDS.Wire_s(wseq.Value(wi))
            ring = []
            ee = TopExp_Explorer(w, TopAbs_EDGE)
            while ee.More():
                ed = TopoDS.Edge_s(ee.Current())
                ad = BRepAdaptor_Curve(ed)
                sp = srp._sample_curve_adaptive(ocp, ad, chord_tol=0.1)
                if ee.Current().Orientation() == TopAbs_REVERSED:
                    sp = list(reversed(sp))
                for p3 in sp:
                    p2 = (round(srp._vec_dot(p3, x_unit), 4),
                          round(srp._vec_dot(p3, y_unit), 4))
                    if not ring or math.hypot(p2[0] - ring[-1][0], p2[1] - ring[-1][1]) > 1e-4:
                        ring.append(p2)
                ee.Next()
            if len(ring) >= 2 and math.hypot(ring[0][0] - ring[-1][0], ring[0][1] - ring[-1][1]) <= 1e-3:
                ring.pop()
            if len(ring) >= 3:
                loops.append(ring)
        except Exception:
            continue
    return loops



def _loop_islands(loops):
    """剖面环里的「孤岛数」= 不被其它环包含的环数量（内孔环跟随其外环，不算孤岛）。"""
    if not loops:
        return 0

    def inside(pt, poly):
        x, y = float(pt[0]), float(pt[1])
        c = False
        n = len(poly)
        for i in range(n):
            x1, y1 = float(poly[i][0]), float(poly[i][1])
            x2, y2 = float(poly[(i + 1) % n][0]), float(poly[(i + 1) % n][1])
            if (y1 > y) != (y2 > y):
                xx = (x2 - x1) * (y - y1) / (y2 - y1) + x1
                if x < xx:
                    c = not c
        return c

    top = 0
    for i, lp in enumerate(loops):
        if not lp:
            continue
        if not any(inside(lp[0], other) for j, other in enumerate(loops) if j != i):
            top += 1
    return top


def _section_from_loops(loops, eye_dir, x_right_dir, cut_origin):
    """由求交环（剖面轮廓环）重建剖视数据：OUTLINE=环边界线段，hatch_loops=环，bbox=环包围盒。

    用于 kit 的布尔剖切在对称轴处失效（切不动，outline 还是整件外形、剖面环为空）的场景。"""
    pts = [(float(p[0]), float(p[1])) for lp in (loops or []) for p in (lp or [])]
    if len(pts) < 3:
        return None
    out = []
    for lp in loops or []:
        ring = [(float(p[0]), float(p[1])) for p in (lp or [])]
        if len(ring) < 3:
            continue
        for i in range(len(ring)):
            a = ring[i]
            b = ring[(i + 1) % len(ring)]
            if math.hypot(a[0] - b[0], a[1] - b[1]) > 1e-6:
                out.append({"type": "LINE", "p1": a, "p2": b})
    if not out:
        return None
    us = [p[0] for p in pts]
    vs = [p[1] for p in pts]
    return {
        "layers": {"OUTLINE": out},
        "hatch_loops": [[(p[0], p[1]) for p in lp] for lp in loops if len(lp) >= 3],
        "bbox_2d": [min(us), min(vs), max(us), max(vs)],
        "cut_origin_mm": [round(float(v), 4) for v in cut_origin],
    }


def _auto_section(shape, srp, proj, views, view_axis, features, summary, bbox):
    """有槽的复杂件：自动选「剖切位 + 被替换视图」。

    「不默认」：只有剖视 2D 范围与原视图完全一致（剖视仍能完整表达原视图所有尺寸）
    且剖面环不碎（<=2 个）时才替换；候选取槽走向轴的 1/4、1/2、3/4 处，
    取轮廓段数最多的一刀（信息最丰富）。
    """
    import kit_rules as RULES
    sdirs = features.get("slot_dirs") or []
    if not sdirs or not bbox or len(bbox) != 6:
        return None
    slot_ax = int(sdirs[0])
    tgt = None
    for name in views:
        ax = view_axis.get(name)
        if ax is not None and RULES.dominant_axis(ax[0]) == slot_ax:
            tgt = name
            break
    if tgt is None:
        return None
    orig_bb = proj[tgt].get("bbox_2d")
    if orig_bb is None:
        return None
    lo = float(bbox[slot_ax])
    hi = float(bbox[3 + slot_ax])
    if hi - lo < 1.0:
        return None
    eye_t, xr_t = view_axis[tgt]
    best = None
    cands = [round(lo + (hi - lo) * f, 2) for f in (0.25, 0.5, 0.75)]
    # 槽特征（侧槽/底槽/顶槽）的走向跨度中点也是候选剖切位：局部槽腔只在其中段剖得到
    for s in (features.get("slots") or []):
        sp = s.get("span")
        if s.get("dir_axis") != slot_ax or not sp or len(sp) != 2:
            continue
        c0 = round((float(sp[0]) + float(sp[1])) / 2.0, 2)
        if all(abs(c0 - c) > 1.0 for c in cands):
            cands.append(c0)
    def _hole_hits(c):
        """穿过多少个孔轴（剖切面经过孔轴 → 能剖到孔；优先选这种位置）。"""
        hits = 0
        for g in (features.get("holes") or []):
            try:
                ha = int(g.get("axis"))
            except Exception:
                continue
            if ha == slot_ax:
                continue
            r_max = 0.5 * float(g.get("diameter") or 0.0)
            cb = g.get("counterbore") or {}
            if cb:
                r_max = max(r_max, 0.5 * float(cb.get("diameter") or 0.0))
            for pos in (g.get("positions") or []):
                try:
                    if abs(float(pos[slot_ax]) - c) <= max(0.5, r_max):
                        hits += 1
                        break
                except Exception:
                    continue
        return hits

    for c in cands:
        cut = [0.0, 0.0, 0.0]
        cut[slot_ax] = c
        try:
            sec = srp.project_section_hlr(shape, eye_dir=eye_t, x_right_dir=xr_t,
                                          cut_origin=cut, summary=summary)
        except Exception:
            continue
        if not sec or sec.get("bbox_2d") is None:
            continue
        sb = sec["bbox_2d"]
        if any(abs(float(sb[i]) - float(orig_bb[i])) > 0.5 for i in range(4)):
            continue                                  # 剖视范围≠原视图 → 不替换
        loops = sec.get("hatch_loops") or []
        _fb = False
        if not loops:
            # 剖切面经过圆柱轴（回转体中心孔）时，kit 只认平面面 → 可能提不出剖面环；兜底自提
            try:
                loops = _fallback_section_loops(shape, srp, eye_t, xr_t, cut)
            except Exception:
                loops = []
            _fb = True
        if not loops:
            continue
        if _fb:
            if _loop_islands(loops) > 4:
                continue                              # 剖面碎成多个孤立岛 → 不替换
            # kit 的布尔剖切在对称轴处可能失效（x=0 切不动 → outline 是整件外形）：
            # 用求交环重建剖视轮廓（轮廓=环边界）与剖面环
            _rebuilt = _section_from_loops(loops, eye_t, xr_t, cut)
            if _rebuilt is None:
                continue
            sec = _rebuilt
            sb = sec["bbox_2d"]
            if any(abs(float(sb[i]) - float(orig_bb[i])) > 0.5 for i in range(4)):
                continue
        elif len(loops) > 2:
            continue                                  # 剖面碎成孤立岛 → 不替换
        n = len((sec.get("layers") or {}).get("OUTLINE") or [])
        key = (_hole_hits(c), n)
        if best is None or key > (best[4], best[0]):
            best = (n, c, cut, sec, key[0])
    if best is None:
        return None
    _n, c, cut, sec, _hits = best

    # 剖切符号画在能看见剖切线的视图：剖切线 = 槽走向轴为常数的直线；
    # 视图的 u 轴（水平）与槽走向对齐时成竖线，v 轴（竖直）对齐时成横线。
    sym = None
    for name in views:
        if name == tgt:
            continue                        # 剖视图本身不画剖切符号
        ax = view_axis.get(name)
        if ax is None:
            continue
        try:
            u_ax, u_sg, v_ax, v_sg = _view_uv_map(view_axis, name)
        except Exception:
            continue
        eye_v, xr = ax
        # eye 是「物体→观察者」方向（OCC 投影轴）；投射方向 = 视线 = -eye。
        fwd = [-float(eye_v[i]) for i in range(3)]
        if u_ax == slot_ax:
            comp = sum(fwd[i] * float(xr[i]) for i in range(3))
            sym = {"view": name, "axis": "u", "value": round(c * u_sg, 2),
                   "arrow_side": ("right" if comp > 0 else "left")}
            break
        if v_ax == slot_ax:
            up = [float(eye_v[1]) * float(xr[2]) - float(eye_v[2]) * float(xr[1]),
                  float(eye_v[2]) * float(xr[0]) - float(eye_v[0]) * float(xr[2]),
                  float(eye_v[0]) * float(xr[1]) - float(eye_v[1]) * float(xr[0])]
            un = math.sqrt(sum(v * v for v in up)) or 1.0
            comp = sum(fwd[i] * up[i] / un for i in range(3))
            sym = {"view": name, "axis": "v", "value": round(c * v_sg, 2),
                   "arrow_side": ("up" if comp > 0 else "down")}
            break
    if sym is None:
        return None                         # 没有视图能标剖切符号 → 不做自动剖视（审计要求配对）
    meta = {"view": tgt, "cut_origin": cut, "label": "A", "symbol": sym,
            "auto": True, "outline": best[0]}
    return {"proj": sec, "meta": meta}


def _section_cut(view_axis, tgt, meta):
    """剖视图的剖切面信息 → {"axis": k, "value": c}（k=视线轴，c=cut_origin[k]）。"""
    import kit_rules as RULES
    if not isinstance(meta, dict) or tgt not in view_axis:
        return None
    co = meta.get("cut_origin")
    if not co or len(co) < 3:
        return None
    k = RULES.dominant_axis(view_axis[tgt][0])
    if k is None:
        return None
    return {"axis": k, "value": float(co[k])}


# ---- 半剖 / 局部剖：2D 图元裁剪与合并（纯数据，视图 u,v 坐标） -----------------------

def _clip_line(p, q, rect, keep_inside=True):
    """线段裁剪到矩形内（keep_inside=True）或矩形外（False）→ [(p,q), ...]。"""
    x0, y0, x1, y1 = [float(t) for t in rect]
    if x0 > x1:
        x0, x1 = x1, x0
    if y0 > y1:
        y0, y1 = y1, y0
    px, py = float(p[0]), float(p[1])
    qx, qy = float(q[0]), float(q[1])
    dx, dy = qx - px, qy - py
    ts = {0.0, 1.0}
    if abs(dx) > 1e-12:
        for xv in (x0, x1):
            t = (xv - px) / dx
            if 0.0 < t < 1.0:
                yy = py + t * dy
                if y0 - 1e-9 <= yy <= y1 + 1e-9:
                    ts.add(t)
    if abs(dy) > 1e-12:
        for yv in (y0, y1):
            t = (yv - py) / dy
            if 0.0 < t < 1.0:
                xx = px + t * dx
                if x0 - 1e-9 <= xx <= x1 + 1e-9:
                    ts.add(t)
    ts = sorted(ts)
    out = []
    for a, b in zip(ts, ts[1:]):
        if b - a <= 1e-9:
            continue
        mx = px + 0.5 * (a + b) * dx
        my = py + 0.5 * (a + b) * dy
        inr = (x0 - 1e-9 <= mx <= x1 + 1e-9) and (y0 - 1e-9 <= my <= y1 + 1e-9)
        if inr == bool(keep_inside):
            out.append(((px + a * dx, py + a * dy), (px + b * dx, py + b * dy)))
    return out


def _clip_poly_rect(pts, rect):
    """Sutherland–Hodgman：多边形（点列）裁剪到矩形内 → 点列（可能为空）。"""
    x0, y0, x1, y1 = [float(t) for t in rect]
    if x0 > x1:
        x0, x1 = x1, x0
    if y0 > y1:
        y0, y1 = y1, y0
    poly = [(float(pt[0]), float(pt[1])) for pt in pts]

    def _clip_edge(poly, inside, inter):
        if not poly:
            return []
        out = []
        prev = poly[-1]
        pin = inside(prev)
        for cur in poly:
            cin = inside(cur)
            if cin:
                if not pin:
                    out.append(inter(prev, cur))
                out.append(cur)
            elif pin:
                out.append(inter(prev, cur))
            prev, pin = cur, cin
        return out

    def _ix(edge_x):
        def inter(p, q):
            dx = q[0] - p[0]
            t = 0.0 if abs(dx) < 1e-12 else (edge_x - p[0]) / dx
            return (edge_x, p[1] + t * (q[1] - p[1]))
        return inter

    def _iy(edge_y):
        def inter(p, q):
            dy = q[1] - p[1]
            t = 0.0 if abs(dy) < 1e-12 else (edge_y - p[1]) / dy
            return (p[0] + t * (q[0] - p[0]), edge_y)
        return inter

    poly = _clip_edge(poly, lambda p: p[0] >= x0 - 1e-9, _ix(x0))
    poly = _clip_edge(poly, lambda p: p[0] <= x1 + 1e-9, _ix(x1))
    poly = _clip_edge(poly, lambda p: p[1] >= y0 - 1e-9, _iy(y0))
    poly = _clip_edge(poly, lambda p: p[1] <= y1 + 1e-9, _iy(y1))
    return poly


def _clip_layers_rect(layers, rect, keep_inside=True):
    """HLR 图层裁剪到矩形内/外：LINE/POLYLINE 逐段裁剪；CIRCLE/ARC 整体判定（bbox 全内/全外保留，跨界丢弃）。"""
    x0, y0, x1, y1 = [float(t) for t in rect]
    if x0 > x1:
        x0, x1 = x1, x0
    if y0 > y1:
        y0, y1 = y1, y0
    out = {}
    for lk, ents in (layers or {}).items():
        ot = out.setdefault(lk, [])
        for e in ents or []:
            t = e.get("type")
            try:
                if t == "LINE":
                    for (p, q) in _clip_line(e["p1"], e["p2"], (x0, y0, x1, y1), keep_inside):
                        ot.append({"type": "LINE", "p1": p, "p2": q})
                elif t == "POLYLINE":
                    pts = e["points"]
                    for a, b in zip(pts, pts[1:]):
                        for (p, q) in _clip_line(a, b, (x0, y0, x1, y1), keep_inside):
                            ot.append({"type": "LINE", "p1": p, "p2": q})
                elif t in ("CIRCLE", "ARC"):
                    c = e["center"]
                    r = float(e["radius"])
                    bb = (c[0] - r, c[1] - r, c[0] + r, c[1] + r)
                    if keep_inside:
                        if (bb[0] >= x0 - 1e-6 and bb[1] >= y0 - 1e-6
                                and bb[2] <= x1 + 1e-6 and bb[3] <= y1 + 1e-6):
                            ot.append(e)
                    elif (bb[2] < x0 - 1e-6 or bb[0] > x1 + 1e-6
                          or bb[3] < y0 - 1e-6 or bb[1] > y1 + 1e-6):
                        ot.append(e)
            except Exception:
                continue
    return out


def _merge_layers(*parts):
    out = {}
    for p in parts:
        for k, v in (p or {}).items():
            out.setdefault(k, []).extend(v)
    return out


def _wavy_rect(rect, amp, step):
    """矩形窗口的波浪线边界（折线近似）：每边若干正弦小波。"""
    x0, y0, x1, y1 = [float(t) for t in rect]
    if x0 > x1:
        x0, x1 = x1, x0
    if y0 > y1:
        y0, y1 = y1, y0
    pts = []

    def _edge(a, b, nx, ny):
        L = math.hypot(b[0] - a[0], b[1] - a[1])
        n = max(2, int(L / max(step, 1e-6)))
        for i in range(n):
            u = i / float(n)
            w = math.sin(u * 4.0 * math.pi) * amp
            pts.append((a[0] + (b[0] - a[0]) * u + nx * w,
                        a[1] + (b[1] - a[1]) * u + ny * w))

    _edge((x0, y0), (x1, y0), 0.0, 1.0)
    _edge((x1, y0), (x1, y1), -1.0, 0.0)
    _edge((x1, y1), (x0, y1), 0.0, -1.0)
    _edge((x0, y1), (x0, y0), 1.0, 0.0)
    pts.append(pts[0])
    return pts


def _wavy_arcs_rect(rect, amp, step, outer=None):
    """矩形窗口的波浪线边界（交替圆弧，规范波浪线外观）→ [(cx, cy, R, a0_deg, a1_deg), ...]。

    角点处切点首尾相接；amp=波幅（视图坐标）、step=弦长（视图坐标）。
    """
    x0, y0, x1, y1 = [float(t) for t in rect]
    if x0 > x1:
        x0, x1 = x1, x0
    if y0 > y1:
        y0, y1 = y1, y0
    amp = max(float(amp), 1e-6)
    arcs = []

    def _edge(a, b, phase):
        ax, ay = float(a[0]), float(a[1])
        bx, by = float(b[0]), float(b[1])
        if outer is not None:
            ox0, oy0, ox1, oy1 = [float(t) for t in outer]
            if abs(ay - by) <= 1e-6:
                if min(ay, by) <= min(oy0, oy1) + 1e-3 or max(ay, by) >= max(oy0, oy1) - 1e-3:
                    return
            elif abs(ax - bx) <= 1e-6:
                if min(ax, bx) <= min(ox0, ox1) + 1e-3 or max(ax, bx) >= max(ox0, ox1) - 1e-3:
                    return
        L = math.hypot(bx - ax, by - ay)
        if L < 1e-9:
            return
        n = max(2, int(L / max(step, 1e-6)))
        seg = L / float(n)
        ux, uy = (bx - ax) / L, (by - ay) / L
        nx, ny = -uy, ux                      # 左法向
        for i in range(n):
            px, py = ax + ux * seg * i, ay + uy * seg * i
            qx, qy = ax + ux * seg * (i + 1), ay + uy * seg * (i + 1)
            mx, my = 0.5 * (px + qx), 0.5 * (py + qy)
            sgn = 1.0 if ((i + phase) % 2 == 0) else -1.0
            ndx, ndy = nx * sgn, ny * sgn      # 鼓出方向
            R = (seg * seg / 4.0 + amp * amp) / (2.0 * amp)
            ccx = mx - ndx * (R - amp)
            ccy = my - ndy * (R - amp)
            a0 = math.atan2(py - ccy, px - ccx)
            a1 = math.atan2(qy - ccy, qx - ccx)
            a_apex = math.atan2(my + ndy * amp - ccy, mx + ndx * amp - ccx)

            def _ccw_contains(start, end, mid):
                sd = math.degrees(start) % 360.0
                ed = math.degrees(end) % 360.0
                md = math.degrees(mid) % 360.0
                d = (ed - sd) % 360.0
                dm = (md - sd) % 360.0
                return dm <= d

            if _ccw_contains(a0, a1, a_apex):
                arcs.append((ccx, ccy, R, math.degrees(a0), math.degrees(a1)))
            else:
                arcs.append((ccx, ccy, R, math.degrees(a1), math.degrees(a0)))

    _edge((x0, y0), (x1, y0), 0)
    _edge((x1, y0), (x1, y1), 0)
    _edge((x1, y1), (x0, y1), 0)
    _edge((x0, y1), (x0, y0), 0)
    return arcs


def _project_shape_hlr_poly(shape, eye_dir, x_right_dir, summary=None, srp=None,
                            deflection=0.15, angle=0.2):
    """多边形 HLR（HLRBRep_PolyAlgo）——精确 HLR（HLRBRep_Algo）在本装配的详细螺纹螺旋面（BSpline）
    上会把内部边误判为可见（实测：泵体单独从 +Z 看，底面盲螺纹孔的圆被当可见；融合 泵体+固定板 后仍在；
    NX 原生同视图不显示；PolyAlgo 正确隐藏）。装配视图用它，快（整装配 0.2~0.3 s/视图）且判可见性正确。
    返回与 project_shape_hlr 同构的 dict（layers/bbox_2d/counts）。"""
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.HLRBRep import HLRBRep_PolyAlgo, HLRBRep_PolyHLRToShape
    from OCP.HLRAlgo import HLRAlgo_Projector
    from OCP.gp import gp_Ax2, gp_Pnt, gp_Dir
    try:
        BRepMesh_IncrementalMesh(shape, deflection, False, angle, True)
        ax2 = gp_Ax2(gp_Pnt(0.0, 0.0, 0.0),
                     gp_Dir(float(eye_dir[0]), float(eye_dir[1]), float(eye_dir[2])),
                     gp_Dir(float(x_right_dir[0]), float(x_right_dir[1]), float(x_right_dir[2])))
        algo = HLRBRep_PolyAlgo(shape)
        algo.Projector(HLRAlgo_Projector(ax2))
        algo.Update()
        ts = HLRBRep_PolyHLRToShape()
        ts.Update(algo)
        ocp = srp._import_ocp()
        prims = srp._extract_hlr_primitives(ocp, ts.VCompound())
        # 可见轮廓线（圆柱/曲面转向线）——精确 HLR 里对应 OutLineVCompound；漏了它圆柱侧影等会缺线
        try:
            prims.extend(srp._extract_hlr_primitives(ocp, ts.OutLineVCompound()))
        except Exception:
            pass
    except Exception:
        return None
    geom_bbox = srp._primitives_bbox({"OUTLINE": prims})
    if not geom_bbox:
        return None
    y_up = srp._unit_vec(srp._vec_cross(eye_dir, x_right_dir))
    center = srp._build_view_centerlines(geom_bbox, eye_dir, x_right_dir, y_up, summary)
    layers = {"OUTLINE": prims, "HIDDEN": [], "THIN": [], "CENTER": center}
    return {"layers": layers,
            "bbox_2d": [round(v, 4) for v in geom_bbox],
            "elapsed_s": 0.0,
            "counts": {k: len(v) for k, v in layers.items()}}


def _simplify_section_threads(layers, hatch_loops, features, view_axis, tgt, cut_origin,
                              hatch_full=False, cylinders=None):
    """剖视（全剖）螺纹简化画法（GB/T 4459.1）—— 在剖切面内的螺纹：
    - 清掉真实螺纹螺旋面产生的线；
    - 按 NX Thread 特征数据（大径/小径/长度/内外）重画牙顶粗线、牙底细线、终止线；
    - 内螺纹剖面线止于牙顶（小径）——把牙顶孔径区间作为内环加入 hatch_loops。
    只处理：轴线在视图平面内、且剖切面过该螺纹轴线的螺纹（abs(pos[sight]-cut_o[sight]) ≤ maj/2+0.5）。
    返回 (layers, hatch_loops) 新对象；出错原样返回。
    """
    try:
        import kit_rules as RULES
        ax = (view_axis or {}).get(tgt)
        if ax is None:
            return layers, hatch_loops
        u_ax, u_sg, v_ax, v_sg = _view_uv_map(view_axis, tgt)
        sight = RULES.dominant_axis(ax[0])
        inpl = {u_ax, v_ax}
    except Exception:
        return layers, hatch_loops
    sec_layers = {k: list(v) for k, v in (layers or {}).items()}
    h_loops = list(hatch_loops or [])
    cut_o = cut_origin or [0.0, 0.0, 0.0]
    tit = []
    # ---- 内螺纹（孔组上的 thread） ----
    for g in (features.get("holes") or []):
        t = g.get("thread")
        if not t:
            continue
        try:
            ha = int(g.get("axis"))
        except Exception:
            continue
        if ha not in inpl or ha == sight:
            continue
        segs = g.get("segments") or []
        try:
            tlo = min(float(sg["t0"]) for sg in segs)
            thi = max(float(sg["t1"]) for sg in segs)
        except Exception:
            continue
        maj = float(t.get("major") or g.get("diameter") or 0.0)
        mn = float(t.get("minor") or g.get("diameter") or 0.0)
        if maj <= 0:
            continue
        if mn <= 0 or mn >= maj:
            mn = maj * 0.85
        # 螺纹长度：优先用 NX Thread 特征 bbox 轴向跨度；再辅以特征 Length
        tbx = t.get("bbox")
        nl = None
        if isinstance(tbx, (list, tuple)) and len(tbx) == 6:
            try:
                nl = abs(float(tbx[3 + ha]) - float(tbx[ha]))
            except Exception:
                nl = None
        try:
            _tlen = float(t.get("length") or 0.0)
        except Exception:
            _tlen = 0.0
        if (not nl or nl <= 0.5) and _tlen > 0:
            nl = _tlen
        segi = sorted((float(sg["t0"]), float(sg["t1"])) for sg in segs
                      if sg.get("t0") is not None and sg.get("t1") is not None)
        mrg = []
        for si in segi:
            if mrg and si[0] <= mrg[-1][1] + 0.2:
                mrg[-1] = (mrg[-1][0], max(mrg[-1][1], si[1]))
            else:
                mrg.append(si)
        for pos in (g.get("positions") or []):
            p0 = [float(x) for x in pos]
            if abs(p0[sight] - float(cut_o[sight])) > 0.5 * maj + 0.5:
                continue
            ivs = []
            # 先按“段直径 ≈ 螺纹大径”选段（同轴多段时长度相近的段可能属于另一处螺纹）
            try:
                _ds = []
                for _sg in segs:
                    _sd = float(_sg.get("d") or 0.0)
                    if abs(_sd - maj) <= max(0.3, 0.03 * maj):
                        _ds.append((min(float(_sg["t0"]), float(_sg["t1"])),
                                    max(float(_sg["t0"]), float(_sg["t1"]))))
                if _ds:
                    ivs = [(float(p0[ha]) + a, float(p0[ha]) + b) for a, b in _ds]
            except Exception:
                ivs = []
            if not ivs and nl and nl > 0.5:
                # 找长度≈特征长度的段（建模通孔螺纹往往画得比特征长）
                ivs = [(float(p0[ha]) + a, float(p0[ha]) + b) for a, b in mrg
                       if abs((b - a) - nl) <= max(0.6, 0.06 * nl)]
            if not ivs:
                ivs = [(float(p0[ha]) + tlo, float(p0[ha]) + thi)]
            for iv in ivs:
                tit.append({"axis": ha, "ext": False, "maj": maj, "min": mn,
                            "a0": min(iv), "a1": max(iv), "pos": p0})
    # ---- 外螺纹 ----
    for t in (features.get("threads_external") or []):
        try:
            ha = int(t.get("axis"))
            ar = t.get("axial_range") or []
            p0 = [float(x) for x in (t.get("pos") or [0.0, 0.0, 0.0])]
            if len(ar) != 2 or ha not in inpl or ha == sight:
                continue
        except Exception:
            continue
        maj = float(t.get("major") or 0.0)
        mn = float(t.get("minor") or 0.0)
        if maj <= 0:
            continue
        if abs(p0[sight] - float(cut_o[sight])) > 0.5 * maj + 0.5:
            continue
        if mn <= 0 or mn >= maj:
            mn = maj * 0.85
        a0, a1 = sorted((float(ar[0]), float(ar[1])))
        try:
            _tlen = float(t.get("length") or 0.0)
        except Exception:
            _tlen = 0.0
        # 外螺纹轴向区间：优先用 Thread 特征 bbox 的轴向跨度（NX 的 axial_range 有时和几何/segments 不同坐标系，
        # 例如阀体 M16×2-6g: axial_range=[0.5,12] 但 bbox y=[22,34]）；bbox 跨度≈特征长度时采用 bbox
        tbx = t.get("bbox")
        if (isinstance(tbx, (list, tuple)) and len(tbx) == 6 and _tlen > 0.5):
            try:
                b0, b1 = float(tbx[ha]), float(tbx[3 + ha])
                if abs(abs(b1 - b0) - _tlen) <= max(0.8, 0.12 * _tlen):
                    a0, a1 = sorted((b0, b1))
            except Exception:
                pass
        tit.append({"axis": ha, "ext": True, "maj": maj, "min": mn,
                    "a0": a0, "a1": a1, "pos": p0})
    # ---- 先统一清理原始图元（所有螺纹区一起裁剪），再统一重画 ----
    # 必须先全部清完再画：逐项「清+画」时后一项的清理矩形会把前一项刚重画的简化线裁掉
    # （阀体：内螺纹 M10 与外螺纹 M10/M16 同段，内螺纹线被后续外螺纹的清理矩形覆盖 → 特征被掩盖）
    _plans = []
    for it in tit:
        ha = it["axis"]
        bxv = [x for x in inpl if x != ha]
        if not bxv:
            continue
        bx = bxv[0]
        maj = it["maj"]
        mn = it["min"]
        half = 0.5 * maj + 0.6
        cb = it["pos"][bx]

        def _hp2(av, bv, _ha=ha, _bx=bx):
            p = [0.0, 0.0, 0.0]
            p[_ha] = av
            p[_bx] = bv
            return (p[u_ax] * u_sg, p[v_ax] * v_sg)

        a0, a1 = sorted((it["a0"], it["a1"]))
        cc = [_hp2(a0, cb - half), _hp2(a0, cb + half),
              _hp2(a1, cb - half), _hp2(a1, cb + half)]
        ru = [q[0] for q in cc]
        rv = [q[1] for q in cc]
        r = (min(ru), min(rv), max(ru), max(rv))
        _plans.append((it, _hp2, a0, a1, cb, r))
    if hatch_full:
        # hatch 环已是完整体（平面求交环）：内螺纹段的孔边界是螺旋锯齿 → 压平到牙顶（小径）
        for _itp, _hpp, _a0p, _a1p, _cbp, _rp in _plans:
            if _itp["ext"]:
                continue
            _axu = (_itp["axis"] == u_ax)
            _mnh = 0.5 * _itp["min"]
            _band = 0.5 * _itp["maj"] + 1.0
            _lo, _hi = sorted((_a0p, _a1p))
            for _li, _lp in enumerate(h_loops):
                _nlp = []
                for _pt in _lp:
                    _xc = _pt[0] if _axu else _pt[1]
                    _yc = _pt[1] if _axu else _pt[0]
                    _dy = abs(_yc - _cbp)
                    if _lo - 0.05 <= _xc <= _hi + 0.05 and _mnh - 0.3 <= _dy <= _band:
                        _yc = _cbp + (1.0 if _yc >= _cbp else -1.0) * _mnh
                        _pt = (_pt[0], _yc) if _axu else (_yc, _pt[1])
                    _nlp.append(_pt)
                h_loops[_li] = _nlp
    # ---- hatch 环缺段补齐：kit 的 hatch_loops 只取平面截面面，剖切面过螺纹/回转轴时可能缺一段
    #      （阀体：右半 20.5..34 缺失）→ 按圆柱面的轴向分段补矩形环（与螺纹简化后的牙顶对齐）----
    _gap_ranges = []
    if cylinders and h_loops and not hatch_full:
        try:
            _axu = all(it["axis"] == u_ax for it in tit) if tit else False
            if tit and _axu:
                _hu = [q[0] for lp in h_loops for q in lp]
                _hv = [q[1] for lp in h_loops for q in lp]
                _hmin, _hmax = min(_hu), max(_hu)
                _segs = []
                _cbv = None
                for c in cylinders:
                    try:
                        av = [float(x) for x in (c.get("axis") or [0, 0, 0])]
                        if max(range(3), key=lambda i: abs(av[i])) != u_ax:
                            continue
                        p = [float(x) for x in (c.get("axis_point_mm") or [0, 0, 0])]
                        if abs(p[sight] - float(cut_o[sight])) > 0.3:
                            continue
                        rr = 0.5 * float(c.get("diameter_mm") or 0.0)
                        rg = c.get("axial_range_mm") or []
                        if rr <= 0 or len(rg) != 2:
                            continue
                        u0 = min(float(rg[0]), float(rg[1])) * u_sg
                        u1 = max(float(rg[0]), float(rg[1])) * u_sg
                        if u0 > u1:
                            u0, u1 = u1, u0
                        _segs.append((u0, u1, rr))
                        if _cbv is None:
                            _cbv = p[v_ax] * v_sg
                    except Exception:
                        continue
                if _segs and _cbv is not None:
                    _umin = min(s[0] for s in _segs)
                    _umax = max(s[1] for s in _segs)
                    if _hmax < _umax - 0.5:
                        _us = set([round(_hmax, 3), round(_umax, 3)])
                        for (u0, u1, rr) in _segs:
                            for uu in (u0, u1):
                                if _hmax - 0.01 <= uu <= _umax + 0.01:
                                    _us.add(round(uu, 3))
                        _us = sorted(_us)
                        _thr = []
                        for it in tit:
                            if not it["ext"] and it["axis"] == u_ax:
                                _ta, _tb = sorted((it["a0"] * u_sg, it["a1"] * u_sg))
                                _thr.append((_ta, _tb, 0.5 * it["min"]))
                        _rects = []
                        for _i2 in range(len(_us) - 1):
                            _ua, _ub = _us[_i2], _us[_i2 + 1]
                            if _ub - _ua < 0.05:
                                continue
                            _um = 0.5 * (_ua + _ub)
                            _rs = [rr for (u0, u1, rr) in _segs if u0 - 1e-6 <= _um <= u1 + 1e-6]
                            if not _rs:
                                continue
                            _ro, _ri = max(_rs), min(_rs)
                            for (_ta, _tb, _tr) in _thr:
                                if _ta <= _um <= _tb:
                                    _ri = _tr
                                    _ro = max(_ro, _tr + 0.01)
                                    break
                            if _ro - _ri < 0.05:
                                continue
                            _rects.append((_ua, _ub, _ri, _ro))
                        _mrects = []
                        for (_ua, _ub, _ri, _ro) in _rects:
                            if (_mrects and abs(_mrects[-1][2] - _ri) < 1e-6
                                    and abs(_mrects[-1][3] - _ro) < 1e-6
                                    and abs(_mrects[-1][1] - _ua) < 0.05):
                                _mrects[-1] = (_mrects[-1][0], _ub, _ri, _ro)
                            else:
                                _mrects.append((_ua, _ub, _ri, _ro))
                        for (_ua, _ub, _ri, _ro) in _mrects:
                            h_loops.append([(_ua, _cbv + _ri), (_ub, _cbv + _ri),
                                            (_ub, _cbv + _ro), (_ua, _cbv + _ro)])
                            h_loops.append([(_ua, _cbv - _ro), (_ub, _cbv - _ro),
                                            (_ub, _cbv - _ri), (_ua, _cbv - _ri)])
                        _gap_ranges = [(_mr[0], _mr[1]) for _mr in _mrects]
        except Exception:
            pass
    for _it0, _hp0, _a00, _a10, _cb0, _r0 in _plans:
        _sub0 = {k: sec_layers[k] for k in ("OUTLINE", "HIDDEN", "THIN", "CENTER") if sec_layers.get(k)}
        if _sub0:
            _clipped = _clip_layers_rect(_sub0, _r0, keep_inside=False)
            for k in list(_sub0.keys()):
                sec_layers[k] = _clipped.get(k, [])
    # ---- 统一重画 ----
    for it, _hp2, a0, a1, cb, _r in _plans:
        maj = it["maj"]
        mn = it["min"]
        for sgn in (-1.0, 1.0):
            bmaj = cb + sgn * 0.5 * maj
            bmin = cb + sgn * 0.5 * mn
            kmaj = "OUTLINE" if it["ext"] else "THIN"
            kmin = "THIN" if it["ext"] else "OUTLINE"
            sec_layers.setdefault(kmaj, []).append(
                {"type": "LINE", "p1": _hp2(a0, bmaj), "p2": _hp2(a1, bmaj)})
            sec_layers.setdefault(kmin, []).append(
                {"type": "LINE", "p1": _hp2(a0, bmin), "p2": _hp2(a1, bmin)})
        for ae in (a0, a1):
            sec_layers.setdefault("OUTLINE", []).append(
                {"type": "LINE", "p1": _hp2(ae, cb - 0.5 * maj),
                 "p2": _hp2(ae, cb + 0.5 * maj)})
        _skip_inner = False
        if (not it["ext"]) and (not hatch_full) and _gap_ranges and it["axis"] == u_ax:
            _ta2, _tb2 = sorted((it["a0"] * u_sg, it["a1"] * u_sg))
            _gstart, _gend = _ta2, _ta2
            for (g0, g1) in sorted(_gap_ranges):
                if g0 <= _gend + 0.05 and g1 > _gend and g1 >= _ta2 - 0.05:
                    _gend = g1
            _skip_inner = _gend >= _tb2 - 0.05
        if not it["ext"] and not hatch_full and not _skip_inner:
            # 内螺纹剖面线止于牙顶（小径）：把牙顶孔径区间作内环加入奇偶剖面区
            h_loops.append([_hp2(a0, cb - 0.5 * mn), _hp2(a0, cb + 0.5 * mn),
                            _hp2(a1, cb + 0.5 * mn), _hp2(a1, cb - 0.5 * mn)])
    return sec_layers, h_loops


def _section_style_override(shape, srp, summary, view_axis, tgt, proj, extra_section,
                            features, scale, style, base_hlr=None,
                            views=None, section_meta=None, sec_meta_view=None):
    """半剖 / 局部剖覆盖图层。

    style="half"：以视图对称中心线（u 中位）为界，左半画外形视图、右半（u>=中位）画剖视图；
                 中心线处画点画线。
    style="local"：外形视图 + 底部盲槽（-Z 开口、走向=视线轴）局部剖窗口；每个窗口切在对应槽的
                 跨度中心（不同底部槽可不同切深），窗口用波浪线围出。
    返回 {"layers", "hatch", "center_u"} 或 {"layers","hatch","windows"}；不需要覆盖时 None。
    """
    import kit_rules as RULES
    if extra_section is None or tgt not in proj:
        return None
    ax = view_axis.get(tgt)
    if ax is None:
        return None
    sec = proj[tgt]
    sb = sec.get("bbox_2d")
    if not sb:
        return None
    base = base_hlr
    if base is None:
        try:
            base = srp.project_shape_hlr(shape, eye_dir=ax[0], x_right_dir=ax[1],
                                         summary=summary, include_hidden=False)
        except Exception:
            return None
    bb = base.get("bbox_2d") or sb
    pad = 1.0 / float(scale)
    if style == "half":
        # 分界线 = 视图对称轴：回转件取回转轴在视图里的位置（轴水平→上下半剖，轴竖直→左右半剖）；
        # 非回转件按轮廓镜像对称检测；都不满足时退回原「视图左右中位」。
        try:
            _u_ax, _u_sg, _v_ax, _v_sg = _view_uv_map(view_axis, tgt)
        except Exception:
            return None
        _det = (summary or {}).get("detected_features") or {}
        _bdir, _bval = "u", round(0.5 * (bb[0] + bb[2]), 4)
        if bool(_det.get("is_rotational_part")):
            _pax = _det.get("primary_axis") or [0.0, 0.0, 0.0]
            _pp = _det.get("primary_axis_point_mm") or [0.0, 0.0, 0.0]
            _k = RULES.dominant_axis(_pax)
            if _k == _u_ax:
                _bdir, _bval = "v", round(float(_pp[_v_ax]) * _v_sg, 4)
            elif _k == _v_ax:
                _bdir, _bval = "u", round(float(_pp[_u_ax]) * _u_sg, 4)
        else:
            _pts = []
            for _e in (base.get("layers") or {}).get("OUTLINE", []) or []:
                _t = _e.get("type")
                if _t == "LINE":
                    _pts += [tuple(map(float, _e.get("p1") or (0.0, 0.0))),
                             tuple(map(float, _e.get("p2") or (0.0, 0.0)))]
                elif _t == "POLYLINE":
                    _pts += [tuple(map(float, q)) for q in (_e.get("points") or [])]
                elif _t in ("CIRCLE", "ARC"):
                    _c = _e.get("center") or (0.0, 0.0)
                    _pts.append((float(_c[0]), float(_c[1])))
            if _pts:
                _um = 0.5 * (bb[0] + bb[2])
                _vm = 0.5 * (bb[1] + bb[3])
                _tol = max(0.02 * max(bb[2] - bb[0], bb[3] - bb[1], 1e-6), 0.5)

                def _has(px, py):
                    return any(abs(q[0] - px) <= _tol and abs(q[1] - py) <= _tol for q in _pts)

                _ok_v = sum(1 for q in _pts if _has(2 * _um - q[0], q[1]))
                _ok_h = sum(1 for q in _pts if _has(q[0], 2 * _vm - q[1]))
                if _ok_v >= 0.9 * len(_pts):
                    _bdir, _bval = "u", round(_um, 4)
                elif _ok_h >= 0.9 * len(_pts):
                    _bdir, _bval = "v", round(_vm, 4)
        if _bdir == "u":
            base_r = (bb[0] - pad, bb[1] - pad, _bval, bb[3] + pad)
            sec_r = (_bval, bb[1] - pad, bb[2] + pad, bb[3] + pad)
        else:
            base_r = (bb[0] - pad, _bval, bb[2] + pad, bb[3] + pad)
            sec_r = (bb[0] - pad, bb[1] - pad, bb[2] + pad, _bval)
        # 剖半边：螺纹按国标简化画法（清真实螺旋面线 + 牙顶粗/牙底细/终止线；内螺纹剖面线止于牙顶）
        sec_layers = {k: list(v) for k, v in (sec.get("layers") or {}).items()}
        h_loops = list(sec.get("hatch_loops") or [])
        _cut_o = sec.get("cut_origin_mm") or [0.0, 0.0, 0.0]
        _sight = RULES.dominant_axis(ax[0])
        _inpl = {_u_ax, _v_ax}
        _tit = []
        for _g in (features.get("holes") or []):
            _t = _g.get("thread")
            if not _t:
                continue
            try:
                _ha = int(_g.get("axis"))
            except Exception:
                continue
            if _ha not in _inpl or _ha == _sight:
                continue
            _segs = _g.get("segments") or []
            try:
                _tlo = min(float(sg["t0"]) for sg in _segs)
                _thi = max(float(sg["t1"]) for sg in _segs)
            except Exception:
                continue
            _maj = float(_t.get("major") or _g.get("diameter") or 0.0)
            _min = float(_t.get("minor") or _g.get("diameter") or 0.0)
            if _maj <= 0:
                continue
            if _min <= 0 or _min >= _maj:
                _min = _maj * 0.85
            _tbx = _t.get("bbox")
            _nl = None
            if isinstance(_tbx, (list, tuple)) and len(_tbx) == 6:
                try:
                    _nl = abs(float(_tbx[3 + _ha]) - float(_tbx[_ha]))
                except Exception:
                    _nl = None
            _segi = sorted((float(sg["t0"]), float(sg["t1"])) for sg in _segs
                           if sg.get("t0") is not None and sg.get("t1") is not None)
            _mrg = []
            for _si in _segi:
                if _mrg and _si[0] <= _mrg[-1][1] + 0.2:
                    _mrg[-1] = (_mrg[-1][0], max(_mrg[-1][1], _si[1]))
                else:
                    _mrg.append(_si)
            for _pos in (_g.get("positions") or []):
                _p0 = [float(x) for x in _pos]
                if abs(_p0[_sight] - float(_cut_o[_sight])) > 0.5 * _maj + 0.5:
                    continue
                _ivs = []
                # 先按「段直径 ≈ 螺纹大径」选段（同轴多段时长度相近的段可能属于另一处螺纹或光孔）
                try:
                    _ds = []
                    for _sg in _segs:
                        _sd = float(_sg.get("d") or 0.0)
                        if abs(_sd - _maj) <= max(0.3, 0.03 * _maj):
                            _ds.append((min(float(_sg["t0"]), float(_sg["t1"])),
                                        max(float(_sg["t0"]), float(_sg["t1"]))))
                    if _ds:
                        _ivs = [(float(_p0[_ha]) + a, float(_p0[_ha]) + b) for a, b in _ds]
                except Exception:
                    _ivs = []
                if not _ivs and _nl and _nl > 0.5:
                    _ivs = [(float(_p0[_ha]) + a, float(_p0[_ha]) + b) for a, b in _mrg
                            if abs((b - a) - _nl) <= max(0.6, 0.06 * _nl)]
                if not _ivs:
                    _ivs = [(float(_p0[_ha]) + _tlo, float(_p0[_ha]) + _thi)]
                for _iv in _ivs:
                    _tit.append({"axis": _ha, "ext": False, "maj": _maj, "min": _min,
                                 "a0": min(_iv), "a1": max(_iv), "pos": _p0})
        for _t in (features.get("threads_external") or []):
            try:
                _ha = int(_t.get("axis"))
                _ar = _t.get("axial_range") or []
                _p0 = [float(x) for x in (_t.get("pos") or [0.0, 0.0, 0.0])]
                if len(_ar) != 2 or _ha not in _inpl or _ha == _sight:
                    continue
            except Exception:
                continue
            if abs(_p0[_sight] - float(_cut_o[_sight])) > 0.5 * float(_t.get("major") or 0.0) + 0.5:
                continue
            _maj = float(_t.get("major") or 0.0)
            _min = float(_t.get("minor") or 0.0)
            if _maj <= 0:
                continue
            if _min <= 0 or _min >= _maj:
                _min = _maj * 0.85
            _a0x, _a1x = sorted((float(_ar[0]), float(_ar[1])))
            # 外螺纹轴向区间：Thread 特征 bbox 的轴向跨度≈特征长度时优先 bbox
            # （NX 的 axial_range 有时和几何不同坐标系，例如阀体 M16: axial_range [0.5,12]，bbox y [22,34]）
            try:
                _tlx = float(_t.get("length") or 0.0)
            except Exception:
                _tlx = 0.0
            _tbxx = _t.get("bbox")
            if (isinstance(_tbxx, (list, tuple)) and len(_tbxx) == 6 and _tlx > 0.5):
                try:
                    _bx0, _bx1 = float(_tbxx[_ha]), float(_tbxx[3 + _ha])
                    if abs(abs(_bx1 - _bx0) - _tlx) <= max(0.8, 0.12 * _tlx):
                        _a0x, _a1x = sorted((_bx0, _bx1))
                except Exception:
                    pass
            _tit.append({"axis": _ha, "ext": True, "maj": _maj, "min": _min,
                         "a0": _a0x,
                         "a1": _a1x, "pos": _p0})
        _plans1 = []
        for _it in _tit:
            _ha = _it["axis"]
            _bxv = [x for x in _inpl if x != _ha]
            if not _bxv:
                continue
            _bx = _bxv[0]
            _maj = _it["maj"]
            _min = _it["min"]
            _half = 0.5 * _maj + 0.6
            _cb = _it["pos"][_bx]

            def _hp2(av, bv, _ha=_ha, _bx=_bx):
                p = [0.0, 0.0, 0.0]
                p[_ha] = av
                p[_bx] = bv
                return (p[_u_ax] * _u_sg, p[_v_ax] * _v_sg)

            _a0, _a1 = sorted((_it["a0"], _it["a1"]))
            _cc = [_hp2(_a0, _cb - _half), _hp2(_a0, _cb + _half),
                   _hp2(_a1, _cb - _half), _hp2(_a1, _cb + _half)]
            _ru = [q[0] for q in _cc]
            _rv = [q[1] for q in _cc]
            _r = (min(_ru), min(_rv), max(_ru), max(_rv))
            _plans1.append((_it, _hp2, _a0, _a1, _cb, _r))
        # 先统一清理原始图元，再统一重画（逐项清+画会让后一项把前一项的重画线裁掉）
        for _it0, _hp0, _a00, _a10, _cb0, _r0 in _plans1:
            _sub1 = {_k: sec_layers[_k] for _k in ("OUTLINE", "HIDDEN", "THIN") if sec_layers.get(_k)}
            if _sub1:
                _cl1 = _clip_layers_rect(_sub1, _r0, keep_inside=False)
                for _k in list(_sub1.keys()):
                    sec_layers[_k] = _cl1.get(_k, [])
        for _it, _hp2, _a0, _a1, _cb, _r in _plans1:
            _maj = _it["maj"]
            _min = _it["min"]
            for _sgn in (-1.0, 1.0):
                _bmaj = _cb + _sgn * 0.5 * _maj
                _bmin = _cb + _sgn * 0.5 * _min
                _kmaj = "OUTLINE" if _it["ext"] else "THIN"
                _kmin = "THIN" if _it["ext"] else "OUTLINE"
                sec_layers.setdefault(_kmaj, []).append(
                    {"type": "LINE", "p1": _hp2(_a0, _bmaj), "p2": _hp2(_a1, _bmaj)})
                sec_layers.setdefault(_kmin, []).append(
                    {"type": "LINE", "p1": _hp2(_a0, _bmin), "p2": _hp2(_a1, _bmin)})
            for _ae in (_a0, _a1):
                sec_layers.setdefault("OUTLINE", []).append(
                    {"type": "LINE", "p1": _hp2(_ae, _cb - 0.5 * _maj),
                     "p2": _hp2(_ae, _cb + 0.5 * _maj)})
            if not _it["ext"]:
                # 内螺纹剖面线止于牙顶（小径）：孔截面作内环加入奇偶剖面区
                h_loops.append([_hp2(_a0, _cb - 0.5 * _min), _hp2(_a0, _cb + 0.5 * _min),
                                _hp2(_a1, _cb + 0.5 * _min), _hp2(_a1, _cb - 0.5 * _min)])
        lay = _merge_layers(_clip_layers_rect(base.get("layers") or {}, base_r, True),
                            _clip_layers_rect(sec_layers, sec_r, True))
        h_ = [cl for cl in (_clip_poly_rect(lp, sec_r) for lp in h_loops)
              if len(cl) >= 3]
        _out = {"layers": lay, "hatch": h_, "center_u": None}
        if _bdir == "u":
            _out["center_u"] = _bval
        else:
            _out["center_v"] = _bval
        return _out
    if style == "local":
        try:
            u_ax, u_sg, v_ax, v_sg = _view_uv_map(view_axis, tgt)
        except Exception:
            return None
        inplane = {u_ax, v_ax}
        sight = RULES.dominant_axis(ax[0])
        # 现有视图能表达哪些孔：有视图沿孔轴看（圆可见）；本剖视的切面是否过孔轴（剖面可见）
        _sights = set()
        _det = (summary or {}).get("detected_features") or {}
        _pax = _det.get("primary_axis")
        for _nm in (views or list(proj.keys())):
            _ev = None
            if _nm == "end" and _pax:
                try:
                    _ev = [0.0, 0.0, 0.0]
                    _ev[max(range(3), key=lambda i: abs(float(_pax[i])))] = 1.0
                except Exception:
                    _ev = None
            if _ev is None:
                _axv = view_axis.get(_nm)
                _ev = _axv[0] if _axv is not None else None
            if _ev is not None:
                _s = RULES.dominant_axis(_ev)
                if _s is not None:
                    _sights.add(_s)
        _sec_info = (_section_cut(view_axis, sec_meta_view or tgt, section_meta)
                     if section_meta else None)
        _vw = (bb[2] - bb[0]) * float(scale)
        _vh = (bb[3] - bb[1]) * float(scale)

        def _is_small_fs(fsz):
            """无剖视时只给「相对视图较小」的未暴露特征开局部剖窗口。"""
            try:
                p_ = float(fsz) * float(scale)
            except Exception:
                return True
            if p_ < float(getattr(RULES, "MICRO_FEATURE_PAPER_MM", 8.0)):
                return True
            return (_vw > 0 and _vh > 0 and p_ / min(_vw, _vh) < 0.3)
        mx = 4.0 / float(scale)
        mx_h = 2.5 / float(scale)
        cands = []                       # (纸面尺寸, kind, 窗口 rect, 剖切值)
        # 局部剖候选 1：底部盲槽（-Z 开口、走向=视线轴）
        for s in (features.get("slots") or []):
            if s.get("open_dir") != "-z":
                continue
            try:
                a = int(s.get("open_axis", 2))
                b = int(s.get("opening_axis", 1))
                c = int(s.get("dir_axis", 0))
            except Exception:
                continue
            if c != sight or inplane != {a, b}:
                continue
            face = float(s.get("face", 0.0))
            floor = float(s.get("floor", 0.0))
            lo, hi = [float(t) for t in (s.get("opening") or [0.0, 0.0])]
            sp = s.get("span") or [0.0, 0.0]

            def _pt(bv, av, a=a, b=b):
                p = [0.0, 0.0, 0.0]
                p[a] = av
                p[b] = bv
                return (p[u_ax] * u_sg, p[v_ax] * v_sg)

            cs = [_pt(lo, floor), _pt(hi, floor), _pt(hi, face), _pt(lo, face)]
            us = [q[0] for q in cs]
            vs = [q[1] for q in cs]
            wr = (max(min(us) - mx, bb[0]), max(min(vs) - mx, bb[1]),
                  min(max(us) + mx, bb[2]), min(max(vs) + mx, bb[3]))
            if wr[2] - wr[0] <= 1e-6 or wr[3] - wr[1] <= 1e-6:
                continue
            # 已被现有剖视表达的槽（切面=槽走向轴、切值落在槽跨度内）不再开局部剖窗口
            if _sec_info is not None:
                try:
                    _ka = int(_sec_info.get("axis"))
                    _kv = float(_sec_info.get("value"))
                except Exception:
                    _ka, _kv = None, None
                if (_ka is not None and _ka == c
                        and float(sp[0]) - 0.5 <= _kv <= float(sp[1]) + 0.5):
                    continue
            cutv = 0.5 * (float(sp[0]) + float(sp[1]))
            paper = min(float(s.get("width", 0.0)), float(s.get("depth", 0.0))) * float(scale)
            if _sec_info is None and not _is_small_fs(max(float(s.get("width", 0.0)),
                                                         float(s.get("depth", 0.0)))):
                continue
            sig_s = ("slot", round(float(s.get("width", 0.0)), 1),
                     round(float(s.get("depth", 0.0)), 1))
            cands.append((paper, "slot", sig_s, wr, cutv))

        # 局部剖候选 2：所有孔 —— 现有视图无法表达该孔特征时才触发
        #   expressed = 有视图沿孔轴看（圆可见）且（单段孔 或 有剖切面过孔轴 → 剖面可见）
        for g in (features.get("holes") or []):
            try:
                ha = int(g.get("axis"))
            except Exception:
                continue
            if ha not in inplane or sight == ha:
                continue
            cb = g.get("counterbore") or {}
            d_small = float(g.get("diameter") or 0.0)
            cb_d = float(cb.get("diameter") or 0.0)
            cb_depth = float(cb.get("depth") or 0.0)
            segs = g.get("segments") or []
            try:
                t_lo = min(float(sg_["t0"]) for sg_ in segs)
                t_hi = max(float(sg_["t1"]) for sg_ in segs)
            except Exception:
                continue
            hole_depth = abs(t_hi - t_lo)
            ds = {round(float(sg_.get("d")), 1) for sg_ in segs if sg_.get("d") is not None}
            stepped = bool(cb) or len(ds) > 1
            rmax = max(cb_d, d_small, 0.1) / 2.0
            bx = [x for x in inplane if x != ha][0]
            circle_view = ha in _sights
            sec_hit = False
            if _sec_info is not None:
                try:
                    ka = int(_sec_info.get("axis"))
                    kv = float(_sec_info.get("value"))
                except Exception:
                    ka, kv = None, None
                if ka is not None and ka != ha:
                    for pos in (g.get("positions") or []):
                        try:
                            if abs(float(pos[ka]) - kv) <= rmax + 0.5:
                                sec_hit = True
                                break
                        except Exception:
                            continue
            expressed = circle_view and sec_hit
            if expressed:
                continue
            vals = []
            if cb_depth > 0.01:
                vals.append(cb_depth)
            if cb_d > d_small + 0.01:
                vals.append((cb_d - d_small) / 2.0)
            if hole_depth > 0.01:
                vals.append(hole_depth)
            paper = (min(vals) if vals else 0.0) * float(scale)
            if _sec_info is None and not _is_small_fs(max(cb_d or d_small, hole_depth)):
                continue
            sig_h = ("hole", round(cb_d, 1), round(cb_depth, 1),
                     round(d_small, 1), round(hole_depth, 1))

            def _hpt(bv, av, ha=ha, bx=bx):
                p = [0.0, 0.0, 0.0]
                p[ha] = av
                p[bx] = bv
                return (p[u_ax] * u_sg, p[v_ax] * v_sg)

            for pos in (g.get("positions") or []):
                p0 = [float(v) for v in pos]
                a0, a1 = p0[ha] + t_lo, p0[ha] + t_hi
                cbv = p0[bx]
                cs = [_hpt(cbv - rmax, a0), _hpt(cbv + rmax, a0),
                      _hpt(cbv - rmax, a1), _hpt(cbv + rmax, a1)]
                us = [q[0] for q in cs]
                vs = [q[1] for q in cs]
                wr = (max(min(us) - mx_h, bb[0]), max(min(vs) - mx_h, bb[1]),
                      min(max(us) + mx_h, bb[2]), min(max(vs) + mx_h, bb[3]))
                if wr[2] - wr[0] <= 1e-6 or wr[3] - wr[1] <= 1e-6:
                    continue
                cands.append((paper, "hole", sig_h, wr, p0[sight]))

        # 纸面最小的特征优先（沉头孔沉孔深度/肩宽 → 最小）；同一特征（同规格签名）只开一个
        # 窗口（首次窗口与其他窗口冲突时，可换同组另一位置再试，仍只占一个名额）。
        cands.sort(key=lambda t: t[0])
        chosen, used_sig = [], set()
        for paper, kind, sig, wr, cutv in cands:
            if sig in used_sig:
                continue
            if any(not (wr[2] < o[2] or o[0] < wr[0] or wr[3] < o[3] or o[1] < wr[1])
                   for _, o, _ in chosen):
                continue
            chosen.append((kind, wr, cutv))
            used_sig.add(sig)
            if len(chosen) >= 6:
                break
        # 该视图的螺纹条目（轴在视图平面内、剖切面过轴 → 窗口内按国标简化画法重画）
        _wthr = []
        for _g in (features.get("holes") or []):
            _t = _g.get("thread")
            if not _t:
                continue
            try:
                _ha = int(_g.get("axis"))
            except Exception:
                continue
            if _ha not in inplane:
                continue
            _segs = _g.get("segments") or []
            try:
                _tlo = min(float(sg["t0"]) for sg in _segs)
                _thi = max(float(sg["t1"]) for sg in _segs)
            except Exception:
                continue
            _maj = float(_t.get("major") or _g.get("diameter") or 0.0)
            _min = float(_t.get("minor") or _g.get("diameter") or 0.0)
            if _maj <= 0:
                continue
            if _min <= 0 or _min >= _maj:
                _min = _maj * 0.85
            _tbx = _t.get("bbox")
            _nl = None
            if isinstance(_tbx, (list, tuple)) and len(_tbx) == 6:
                try:
                    _nl = abs(float(_tbx[3 + _ha]) - float(_tbx[_ha]))
                except Exception:
                    _nl = None
            _segi = sorted((float(sg["t0"]), float(sg["t1"])) for sg in _segs
                           if sg.get("t0") is not None and sg.get("t1") is not None)
            _mrg = []
            for _si in _segi:
                if _mrg and _si[0] <= _mrg[-1][1] + 0.2:
                    _mrg[-1] = (_mrg[-1][0], max(_mrg[-1][1], _si[1]))
                else:
                    _mrg.append(_si)
            for _pos in (_g.get("positions") or []):
                _p0 = [float(x) for x in _pos]
                _ivs = []
                if _nl and _nl > 0.5:
                    _ivs = [(float(_p0[_ha]) + a, float(_p0[_ha]) + b) for a, b in _mrg
                            if abs((b - a) - _nl) <= max(0.6, 0.06 * _nl)]
                if not _ivs:
                    _ivs = [(float(_p0[_ha]) + _tlo, float(_p0[_ha]) + _thi)]
                for _iv in _ivs:
                    _wthr.append({"axis": _ha, "ext": False, "maj": _maj, "min": _min,
                                  "a0": min(_iv), "a1": max(_iv), "pos": _p0})
        for _t in (features.get("threads_external") or []):
            try:
                _ha = int(_t.get("axis"))
                _ar = _t.get("axial_range") or []
                _p0 = [float(x) for x in (_t.get("pos") or [0.0, 0.0, 0.0])]
                if len(_ar) != 2 or _ha not in inplane:
                    continue
            except Exception:
                continue
            _maj = float(_t.get("major") or 0.0)
            _min = float(_t.get("minor") or 0.0)
            if _maj <= 0:
                continue
            if _min <= 0 or _min >= _maj:
                _min = _maj * 0.85
            _wthr.append({"axis": _ha, "ext": True, "maj": _maj, "min": _min,
                          "a0": min(float(_ar[0]), float(_ar[1])),
                          "a1": max(float(_ar[0]), float(_ar[1])), "pos": _p0})
        wins = []
        for kind, wr, cutv in chosen:
            co = [0.0, 0.0, 0.0]
            co[sight] = cutv
            try:
                sec2 = srp.project_section_hlr(shape, eye_dir=ax[0], x_right_dir=ax[1],
                                               cut_origin=co, summary=summary)
            except Exception:
                continue
            if not sec2 or not sec2.get("bbox_2d"):
                continue
            if not (sec2.get("hatch_loops") or []):
                try:
                    _fl = _fallback_section_loops(shape, srp, ax[0], ax[1], co)
                    _rb = _section_from_loops(_fl, ax[0], ax[1], co) if _fl else None
                    if _rb is not None:
                        sec2 = _rb
                except Exception:
                    pass
            _wit = [it for it in _wthr
                    if it["axis"] != sight and abs(it["pos"][sight] - cutv) <= 0.5 * it["maj"] + 0.5]
            wins.append((wr, sec2, _wit))
        if not wins:
            return None
        cur = _clip_layers_rect(base.get("layers") or {}, bb, True)
        for wr, _, _w in wins:
            cur = _clip_layers_rect(cur, wr, False)
        parts = [cur]
        hatch = []
        for wr, sec2, _wit in wins:
            # 局部剖补背景轮廓：把未剖视图（外形）的可见线裁进窗口（只有剖切轮廓会缺背景）
            try:
                parts.append(_clip_layers_rect(base.get("layers") or {}, wr, True))
            except Exception:
                pass
            loops2 = sec2.get("hatch_loops") or []
            if loops2:
                edge_layers = {"OUTLINE": [], "THIN": []}
                for lp in loops2:
                    pts2 = [(float(p[0]), float(p[1])) for p in lp]
                    if len(pts2) < 2:
                        continue
                    for a, b in zip(pts2, pts2[1:] + pts2[:1]):
                        edge_layers["OUTLINE"].append({"type": "LINE", "p1": a, "p2": b})
                for it in _wit:
                    _ha = it["axis"]
                    _bxv = [x for x in inplane if x != _ha]
                    if not _bxv:
                        continue
                    _bx = _bxv[0]
                    _maj = it["maj"]
                    _min = it["min"]
                    _half = 0.5 * _maj + 0.6
                    _cb = it["pos"][_bx]

                    def _wp(av, bv, _ha=_ha, _bx=_bx):
                        p = [0.0, 0.0, 0.0]
                        p[_ha] = av
                        p[_bx] = bv
                        return (p[u_ax] * u_sg, p[v_ax] * v_sg)

                    _a0, _a1 = sorted((it["a0"], it["a1"]))
                    _cc = [_wp(_a0, _cb - _half), _wp(_a0, _cb + _half),
                           _wp(_a1, _cb - _half), _wp(_a1, _cb + _half)]
                    _ru = [q[0] for q in _cc]
                    _rv = [q[1] for q in _cc]
                    _r = (min(_ru), min(_rv), max(_ru), max(_rv))

                    def _inr(q, r=_r, m=0.3):
                        return r[0] - m <= q[0] <= r[2] + m and r[1] - m <= q[1] <= r[3] + m

                    edge_layers["OUTLINE"] = [e for e in edge_layers["OUTLINE"]
                                              if not (_inr(e["p1"]) and _inr(e["p2"]))]
                    for _sgn in (-1.0, 1.0):
                        _bmaj = _cb + _sgn * 0.5 * _maj
                        _bmin = _cb + _sgn * 0.5 * _min
                        _kmaj = "OUTLINE" if it["ext"] else "THIN"
                        _kmin = "THIN" if it["ext"] else "OUTLINE"
                        _p1, _p2 = _wp(_a0, _bmaj), _wp(_a1, _bmaj)
                        edge_layers[_kmaj].append({"type": "LINE", "p1": _p1, "p2": _p2})
                        _p1, _p2 = _wp(_a0, _bmin), _wp(_a1, _bmin)
                        edge_layers[_kmin].append({"type": "LINE", "p1": _p1, "p2": _p2})
                    for _ae in (_a0, _a1):
                        _p1 = _wp(_ae, _cb - 0.5 * _maj)
                        _p2 = _wp(_ae, _cb + 0.5 * _maj)
                        edge_layers["OUTLINE"].append({"type": "LINE", "p1": _p1, "p2": _p2})
                    if not it["ext"]:
                        _hp = [_wp(_a0, _cb - 0.5 * _min), _wp(_a0, _cb + 0.5 * _min),
                               _wp(_a1, _cb + 0.5 * _min), _wp(_a1, _cb - 0.5 * _min)]
                        _hc = _clip_poly_rect(_hp, wr)
                        if len(_hc) >= 3:
                            hatch.append(_hc)
                for _lk in ("OUTLINE", "THIN"):
                    if edge_layers[_lk]:
                        parts.append(_clip_layers_rect({_lk: edge_layers[_lk]}, wr, True))
            else:
                parts.append(_clip_layers_rect(sec2.get("layers") or {}, wr, True))
            for lp in loops2:
                cl = _clip_poly_rect(lp, wr)
                if len(cl) >= 3:
                    hatch.append(cl)
        return {"layers": _merge_layers(*parts), "hatch": hatch,
                "windows": [wr for wr, _, _w in wins]}
    return None


def _asm_details(asm, view_axis, tgt, proj, scale):
    """装配局部放大：只对「两个及以上互相接触的微小零件」触发的组合生效。

    规则（2026-12-21 用户）：
      - 微小零件：零件在该视图比例下的投影外框最大边 × 视图比例 < ASM_MICRO_PAPER_MM（纸面 mm）；
      - 互相接触：两零件装配空间包围盒相离距离 ≤ ASM_CONTACT_TOL_MM，且互不包含
        （一个零件的盒子整只装在另一个盒子里不算接触——那是包围盒的假接触）；
      - 触发：只在「微小且非紧固件」零件之间用接触关系连通成组，组内成员 ≥ 2；
      - 区域：组内成员包围盒在本视图的投影并集，四边各留 10mm 纸面余量；过大则跳过。
    返回 [{key, source, region:[u0,v0,u1,v1], scale, label, parts:[...]}]
    """
    import kit_rules as RULES
    out = []
    comps = (asm or {}).get("components") or []
    if not comps or tgt not in proj or tgt not in view_axis:
        return out
    bb = proj[tgt].get("bbox_2d")
    if not bb:
        return out
    try:
        u_ax, u_sg, v_ax, v_sg = _view_uv_map(view_axis, tgt)
    except Exception:
        return out
    FAST = ("螺钉", "螺栓", "螺母", "螺柱", "垫圈", "弹垫", "平垫", "弹簧垫", "销",
            "挡圈", "卡簧", "o形", "O形", "密封")

    def _fast(nm):
        st = str(nm or "").lower()
        return any(k.lower() in st for k in FAST)

    micro_paper = float(getattr(RULES, "ASM_MICRO_PAPER_MM", 20.0))
    tol = float(getattr(RULES, "ASM_CONTACT_TOL_MM", 0.5))
    items = []
    for c in comps:
        nm = str((c or {}).get("name") or "")
        bx = (c or {}).get("bbox")
        if not (isinstance(bx, (list, tuple)) and len(bx) == 6):
            continue
        try:
            b = [float(x) for x in bx]
        except Exception:
            continue
        if b[3] < b[0] or b[4] < b[1] or b[5] < b[2]:
            continue
        uu = sorted((b[u_ax] * u_sg, b[3 + u_ax] * u_sg))
        vv = sorted((b[v_ax] * v_sg, b[3 + v_ax] * v_sg))
        paper = max(uu[1] - uu[0], vv[1] - vv[0]) * float(scale)
        items.append({"name": nm, "b": b, "pu": (uu[0], vv[0], uu[1], vv[1]),
                      "micro": bool(nm) and (not _fast(nm)) and paper < micro_paper})
    if len(items) < 2:
        return out

    def _gap(a, b):
        g = 0.0
        for k in range(3):
            lo = max(a[k], b[k])
            hi = min(a[k + 3], b[k + 3])
            if hi < lo:
                g = max(g, lo - hi)
        return g

    def _contained(a, b):
        return (a[0] - tol <= b[0] and a[1] - tol <= b[1] and a[2] - tol <= b[2]
                and a[3] + tol >= b[3] and a[4] + tol >= b[4] and a[5] + tol >= b[5])

    n = len(items)
    adj = [[] for _ in range(n)]
    for i in range(n):
        if not items[i]["micro"]:
            continue
        for j in range(i + 1, n):
            if not items[j]["micro"]:
                continue
            a, b = items[i]["b"], items[j]["b"]
            if _gap(a, b) <= tol and not _contained(a, b) and not _contained(b, a):
                adj[i].append(j)
                adj[j].append(i)
    labels = ["Ⅰ", "Ⅱ", "Ⅲ", "Ⅳ", "Ⅴ", "Ⅵ", "Ⅶ", "Ⅷ"]
    _vw = float(bb[2]) - float(bb[0])
    _vh = float(bb[3]) - float(bb[1])
    _maxp = float(getattr(RULES, "DETAIL_ATOM_MAX_PAPER_MM", 60.0)) if RULES is not None else 60.0
    _pad = 10.0 / float(scale)
    seen = [False] * n
    for i in range(n):
        if seen[i] or not items[i]["micro"]:
            continue
        stack = [i]
        seen[i] = True
        grp = []
        while stack:
            k = stack.pop()
            grp.append(k)
            for j in adj[k]:
                if not seen[j]:
                    seen[j] = True
                    stack.append(j)
        if len(grp) < 2:
            continue
        us = [items[k]["pu"][0] for k in grp] + [items[k]["pu"][2] for k in grp]
        vs = [items[k]["pu"][1] for k in grp] + [items[k]["pu"][3] for k in grp]
        u0 = min(us) - _pad
        u1 = max(us) + _pad
        v0 = min(vs) - _pad
        v1 = max(vs) + _pad
        _rw = u1 - u0
        _rh = v1 - v0
        if max(_rw * float(scale), _rh * float(scale)) > _maxp:
            continue
        if (_vw > 0 and _rw > 0.35 * _vw) or (_vh > 0 and _rh > 0.35 * _vh):
            continue
        if len(out) >= len(labels):
            break
        out.append({"key": "micro", "source": tgt, "region": [u0, v0, u1, v1],
                    "scale": 2.0, "min_dim": 10.0 / float(scale), "dims": [],
                    "label": labels[len(out)],
                    "kinds": ["assembly"],
                    "parts": [items[k]["name"] for k in grp]})
    return out


def _xcaf_components(step_path):
    """读 STEP 的 XCAF 装配结构：[(name, shape)]，shape 已带装配位置。失败抛异常由调用方兜。"""
    from OCP.STEPCAFControl import STEPCAFControl_Reader
    from OCP.XCAFDoc import XCAFDoc_DocumentTool
    from OCP.TDocStd import TDocStd_Document
    from OCP.TCollection import TCollection_ExtendedString
    from OCP.TDF import TDF_LabelSequence
    from OCP.TDataStd import TDataStd_Name

    def _nm(lab):
        a = TDataStd_Name()
        if lab.FindAttribute(TDataStd_Name.GetID_s(), a):
            return a.Get().ToExtString()
        return ""

    doc = TDocStd_Document(TCollection_ExtendedString("MDTV-XCAF"))
    rd = STEPCAFControl_Reader()
    rd.SetNameMode(True)
    rd.ReadFile(step_path)
    rd.Transfer(doc)
    st = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())
    out = []

    def walk(lab):
        if st.IsAssembly_s(lab):
            comps = TDF_LabelSequence()
            st.GetComponents_s(lab, comps)
            for i in range(1, comps.Length() + 1):
                walk(comps.Value(i))
        else:
            try:
                shp = st.GetShape_s(lab)
            except Exception:
                shp = None
            out.append((_nm(lab), shp))

    labs = TDF_LabelSequence()
    st.GetFreeShapes(labs)
    for i in range(1, labs.Length() + 1):
        walk(labs.Value(i))
    return out


def _mesh_tri_np(shape, deflection=1.5):
    """三角化一个形状 → (V (N,3) float64, T (M,3) int32)，带位置。"""
    import numpy as np
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopAbs import TopAbs_FACE
    from OCP.TopoDS import TopoDS
    from OCP.BRep import BRep_Tool
    from OCP.TopLoc import TopLoc_Location
    BRepMesh_IncrementalMesh(shape, float(deflection), False, 0.5, True)
    V = []
    T = []
    loc = TopLoc_Location()
    exp = TopExp_Explorer(shape, TopAbs_FACE)
    base = 0
    while exp.More():
        face = TopoDS.Face_s(exp.Current())
        tri = BRep_Tool.Triangulation_s(face, loc)
        if tri is not None:
            trsf = loc.Transformation()
            ident = loc.IsIdentity()
            nn = tri.NbNodes()
            nt = tri.NbTriangles()
            for i in range(1, nn + 1):
                p = tri.Node(i)
                if not ident:
                    p = p.Transformed(trsf)
                V.append((p.X(), p.Y(), p.Z()))
            for j in range(1, nt + 1):
                a, b, c = tri.Triangle(j).Get()
                T.append((base + a - 1, base + b - 1, base + c - 1))
            base += nn
        exp.Next()
    if not V:
        return np.zeros((0, 3), np.float64), np.zeros((0, 3), np.int32)
    return np.asarray(V, np.float64), np.asarray(T, np.int32)


def _view_visible_ratio(meshes, eye_dir, x_right_dir, h=1.0, region=None):
    """每个组件在某视图方向上的暴露面积比（z-buffer 栅格，h=mm/像素）。
    region=(u0, v0, u1, v1) 时只在该视图坐标矩形内统计（半剖的外形半边/剖面半边各算各的）。
    返回 [{proj, vis, ratio, cu, cv} 或 None]，与 meshes 对齐；cu/cv 是可见像素质心（视图坐标）。"""
    import numpy as np
    eye = np.asarray(eye_dir, float)
    xr = np.asarray(x_right_dir, float)
    eye = eye / (np.linalg.norm(eye) or 1.0)
    xr = xr - float(np.dot(xr, eye)) * eye
    xr = xr / (np.linalg.norm(xr) or 1.0)
    up = np.cross(eye, xr)
    up = up / (np.linalg.norm(up) or 1.0)

    projs = []
    umin = umax = wmin = wmax = None
    for (V, T) in meshes:
        if len(T) == 0 or len(V) == 0:
            projs.append(None)
            continue
        U = V @ xr
        W = V @ up
        D = V @ eye
        projs.append((U, W, D, T))
        lo_u = float(U.min())
        hi_u = float(U.max())
        lo_w = float(W.min())
        hi_w = float(W.max())
        umin = lo_u if umin is None else min(umin, lo_u)
        umax = hi_u if umax is None else max(umax, hi_u)
        wmin = lo_w if wmin is None else min(wmin, lo_w)
        wmax = hi_w if wmax is None else max(wmax, hi_w)
    if umin is None:
        return [None] * len(meshes)
    h = max(0.5, float(h))
    nx = int((umax - umin) / h) + 2
    ny = int((wmax - wmin) / h) + 2
    reg = None
    if region is not None:
        try:
            ru0, rv0, ru1, rv1 = [float(x) for x in region]
            xs_all = (np.arange(nx) + 0.5) * h + umin
            ys_all = (np.arange(ny) + 0.5) * h + wmin
            reg = ((xs_all[None, :] >= ru0) & (xs_all[None, :] <= ru1)
                   & (ys_all[:, None] >= rv0) & (ys_all[:, None] <= rv1))
        except Exception:
            reg = None
    zbuf = np.full((ny, nx), -1e30, np.float32)
    ids = np.full((ny, nx), -1, np.int32)
    res = []
    for ci, pj in enumerate(projs):
        if pj is None:
            res.append(None)
            continue
        U, W, D, T = pj
        mask = np.zeros((ny, nx), bool)
        Tu = U[T]
        Tw = W[T]
        Td = D[T]
        for t in range(len(T)):
            u0, u1, u2 = Tu[t]
            w0, w1, w2 = Tw[t]
            d0, d1, d2 = Td[t]
            den = (w1 - w2) * (u0 - u2) + (u2 - u1) * (w0 - w2)
            if abs(den) < 1e-12:
                continue
            x0 = int(np.floor((min(u0, u1, u2) - umin) / h))
            x1 = int(np.ceil((max(u0, u1, u2) - umin) / h))
            y0 = int(np.floor((min(w0, w1, w2) - wmin) / h))
            y1 = int(np.ceil((max(w0, w1, w2) - wmin) / h))
            xs = np.arange(x0, x1 + 1)
            ys = np.arange(y0, y1 + 1)
            if len(xs) == 0 or len(ys) == 0:
                continue
            PX = (xs + 0.5) * h + umin
            PY = (ys + 0.5) * h + wmin
            Xg, Yg = np.meshgrid(PX, PY)
            a = ((w1 - w2) * (Xg - u2) + (u2 - u1) * (Yg - w2)) / den
            b = ((w2 - w0) * (Xg - u2) + (u0 - u2) * (Yg - w2)) / den
            c = 1.0 - a - b
            ins = (a >= -1e-6) & (b >= -1e-6) & (c >= -1e-6)
            if not ins.any():
                continue
            dep = a * d0 + b * d1 + c * d2
            yy, xx = np.nonzero(ins)
            gy = ys[yy]
            gx = xs[xx]
            mask[gy, gx] = True
            dv = dep[yy, xx]
            cur = zbuf[gy, gx]
            closer = dv > cur
            if closer.any():
                zbuf[gy[closer], gx[closer]] = dv[closer]
                ids[gy[closer], gx[closer]] = ci
        _pm = mask & reg if reg is not None else mask
        res.append({"proj": int(_pm.sum()), "vis": 0, "ratio": 0.0, "cu": None, "cv": None})
    flat = ids.ravel()
    flat = flat[flat >= 0]
    cnt = np.bincount(flat, minlength=len(meshes))
    for ci, e in enumerate(res):
        if e is None:
            continue
        yy, xx = np.nonzero(ids == ci)
        if reg is not None and len(xx):
            _keep = reg[yy, xx]
            yy = yy[_keep]
            xx = xx[_keep]
        if len(xx):
            e["cu"] = float(((xx + 0.5) * h + umin).mean())
            e["cv"] = float(((yy + 0.5) * h + wmin).mean())
        if reg is not None:
            vis = int(len(xx))
        else:
            vis = int(cnt[ci]) if ci < len(cnt) else 0
        e["vis"] = vis
        e["ratio"] = (vis / e["proj"]) if e["proj"] else 0.0
    return res


def _break_add_gap(proj, brk, vn, gap_m):
    """断裂画法：把交界右侧的图元再平移 gap_m（视图单位=模型单位），累计 gap_total / cut2。"""
    bi = (brk or {}).get(vn)
    r = (proj or {}).get(vn)
    if not bi or not r:
        return
    la = bi.get("axis"); sg = float(bi.get("sg", 1.0)); ix = 0 if la == "u" else 1
    cut = float(bi.get("cut", 0.0))
    for k, ents in (r.get("layers") or {}).items():
        for e in (ents or []):
            t = e.get("type")
            try:
                if t == "LINE":
                    for key in ("p1", "p2"):
                        p = e[key]
                        if (float(p[ix]) - cut) * sg >= -1e-6:
                            q = list(p); q[ix] = float(p[ix]) + gap_m * sg; e[key] = tuple(q)
                elif t == "POLYLINE":
                    pts = e.get("points") or []
                    for j in range(len(pts)):
                        p = pts[j]
                        if (float(p[ix]) - cut) * sg >= -1e-6:
                            q = list(p); q[ix] = float(p[ix]) + gap_m * sg; pts[j] = tuple(q)
                elif t in ("CIRCLE", "ARC"):
                    c = e.get("center") or (0.0, 0.0)
                    if (float(c[ix]) - cut) * sg >= -1e-6:
                        q = list(c); q[ix] = float(c[ix]) + gap_m * sg; e["center"] = tuple(q)
            except Exception:
                continue
    bb = r.get("bbox_2d")
    if bb:
        bb = list(bb)
        if sg > 0:
            bb[2] += gap_m
        else:
            bb[0] -= gap_m
        r["bbox_2d"] = bb
    bi["gap_total"] = float(bi.get("gap_total") or 0.0) + gap_m
    bi["cut2"] = cut + bi["gap_total"] * sg


def _check_block_fit(proj, views, scale, size, gap, bom_top=None):
    """当前 scale 下视图块是否能放进该图幅（避开内图框/标题栏/表框）。"""
    try:
        import kit_adapt as _KAD
        import kit_rules as RULES
        sw, sh = _KAD._sheet_wh(str(size).upper())
        vsel = [v for v in views if v in proj and proj[v].get("bbox_2d") is not None]
        if not vsel:
            return True
        szs = {v: ((proj[v]["bbox_2d"][2] - proj[v]["bbox_2d"][0]) * scale,
                   (proj[v]["bbox_2d"][3] - proj[v]["bbox_2d"][1]) * scale) for v in vsel}
        if len(vsel) == 2 and sw > sh:
            v0, v1 = vsel[0], vsel[1]
            rel = {v0: (0.0, 0.0), v1: (szs[v0][0] + gap, 0.0)}
            bw, bh = szs[v0][0] + gap + szs[v1][0], max(szs[v0][1], szs[v1][1])
        else:
            rel, bw, bh = RULES.layout_block(vsel, szs, gap)
        abs0 = RULES.place_block(sw, sh, bw, bh, rel, gap, bom_top=bom_top)
        xlo, ylo, xhi, yhi = RULES.usable_area(sw, sh)
        tb = RULES.title_block_box(sw, sh)
        for vn, (ox, oy) in abs0.items():
            w, h = szs[vn]
            if ox < xlo - 1e-6 or oy < ylo - 1e-6 or ox + w > xhi + 1e-6 or oy + h > yhi + 1e-6:
                return False
            if ox < tb[2] + 6.0 and ox + w > tb[0] - 6.0 and oy < tb[3] + 6.0 and oy + h > tb[1] - 6.0:
                return False
        return True
    except Exception:
        return True


def _layers_ink_near(layers, u, v, R):
    """视图图元里有没有东西落在 (u,v) 半径 R 内（判断孔在该视图是否画出来了）。"""
    try:
        R = float(R)
        for _nm, ents in (layers or {}).items():
            if _nm == "CENTER":
                continue
            for e in ents or []:
                t = e.get("type")
                if t == "LINE":
                    ps = [e.get("p1"), e.get("p2")]
                elif t == "POLYLINE":
                    ps = list(e.get("points") or [])
                elif t in ("CIRCLE", "ARC"):
                    c = e.get("center") or (0.0, 0.0)
                    rr = float(e.get("radius") or 0.0)
                    d = abs(math.hypot(float(c[0]) - u, float(c[1]) - v) - rr)
                    if d <= R:
                        return True
                    continue
                else:
                    continue
                for q in ps:
                    if q is None:
                        continue
                    if math.hypot(float(q[0]) - u, float(q[1]) - v) <= R:
                        return True
    except Exception:
        pass
    return False


def _layers_bbox(layers):
    """估 layers 的 2D 包围盒（u/v 轴对齐）。"""
    u0 = v0 = 1e18
    u1 = v1 = -1e18
    ok = False
    for _nm, ents in (layers or {}).items():
        if _nm == "CENTER":
            continue      # 中心线有伸出量，不算进几何 bbox
        for e in ents or []:
            t = e.get("type")
            xs = []
            ys = []
            if t == "LINE" and e.get("p1") is not None:
                xs = [e["p1"][0], e["p2"][0]]
                ys = [e["p1"][1], e["p2"][1]]
            elif t == "POLYLINE":
                for q in (e.get("points") or []):
                    xs.append(q[0]); ys.append(q[1])
            elif t in ("CIRCLE", "ARC") and e.get("center") is not None:
                c = e["center"]; r = float(e.get("radius") or 0.0)
                xs = [c[0] - r, c[0] + r]; ys = [c[1] - r, c[1] + r]
            for x in xs:
                u0 = min(u0, x); u1 = max(u1, x); ok = True
            for y in ys:
                v0 = min(v0, y); v1 = max(v1, y)
    if not ok:
        return None
    return [u0, v0, u1, v1]


def _apply_break_depiction(proj, views, view_axis, bbox):
    """GB/T 4458.1-2002 断裂画法：细长且中间规律重复的长零件（L>=600 且 L/最大横截面>=8）：
    长方向视图只画两端、省略中间（中间重复段），两端相邻、交界处画一条波浪线。
    - 每个长方向视图的图元（LINE/POLYLINE/CIRCLE/ARC）按长轴坐标裁剪 + 右段左移；
    - 视图 bbox 重算（缩小），后续比例重选会自动放大；
    - 返回 {view: {"axis": "u"|"v", "L": L, "keep": keep, "cut": <交界处视图坐标>}}（总长尺寸用 L 覆盖）。
    有剖面线的视图（hatch_loops 非空）不处理（安全）。不适用返回 {}。
    """
    if not bbox or len(bbox) != 6:
        return {}
    dims = [float(bbox[i + 3]) - float(bbox[i]) for i in range(3)]
    li = max(range(3), key=lambda i: dims[i])
    L = dims[li]
    others = [dims[i] for i in range(3) if i != li]
    if L < 600.0 or (max(others) > 0 and L / max(others) < 8.0):
        return {}
    keep = min(0.25 * L, 260.0)
    if 2.0 * keep >= 0.8 * L:
        return {}
    lo_m = float(bbox[li]); hi_m = float(bbox[li + 3])
    A = lo_m + keep
    B = hi_m - keep
    delta = B - A
    info = {}
    for vn in list(views):
        r = proj.get(vn)
        if not isinstance(r, dict) or not r.get("bbox_2d"):
            continue
        if view_axis.get(vn) is None:
            continue
        try:
            u_ax, u_sg, v_ax, v_sg = _view_uv_map(view_axis, vn)
        except Exception:
            continue
        if li == u_ax:
            la = "u"; sg = float(u_sg); ix = 0
        elif li == v_ax:
            la = "v"; sg = float(v_sg); ix = 1
        else:
            continue
        if r.get("hatch_loops"):
            continue
        layers = r.get("layers") or {}

        def _t(q):
            return float(q[ix]) * sg

        def _mk(q, t):
            q2 = [float(q[0]), float(q[1])]
            q2[ix] = t * sg
            return tuple(q2)

        def _sh(q):
            q2 = [float(q[0]), float(q[1])]
            q2[ix] = (float(q[ix]) * sg - delta) * sg
            return q2

        def _clip(p1, p2):
            """线段裁剪为 [t<=A] 与 [t>=B] 两段（后段左移 delta）。"""
            t1 = _t(p1); t2 = _t(p2)
            out = []
            if t1 == t2:
                if t1 <= A:
                    out.append((p1, p2, False))
                elif t1 >= B:
                    out.append((_sh(p1), _sh(p2), True))
                return out
            smax = (A - t1) / (t2 - t1)      # t<=A 侧的 s 上限/下限
            smin = (B - t1) / (t2 - t1)      # t>=B 侧的 s 下限/上限
            if t2 > t1:
                a0, a1 = 0.0, min(1.0, smax)
                b0, b1 = max(0.0, smin), 1.0
            else:
                a0, a1 = max(0.0, smax), 1.0
                b0, b1 = 0.0, min(1.0, smin)
            if a1 - a0 > 1e-9:
                q1 = [p1[0] + (p2[0] - p1[0]) * a0, p1[1] + (p2[1] - p1[1]) * a0]
                q2 = [p1[0] + (p2[0] - p1[0]) * a1, p1[1] + (p2[1] - p1[1]) * a1]
                out.append((q1, q2, False))
            if b1 - b0 > 1e-9:
                q1 = [p1[0] + (p2[0] - p1[0]) * b0, p1[1] + (p2[1] - p1[1]) * b0]
                q2 = [p1[0] + (p2[0] - p1[0]) * b1, p1[1] + (p2[1] - p1[1]) * b1]
                out.append((_sh(q1), _sh(q2), True))
            return out

        new_layers = {}
        for k, ents in layers.items():
            out_ents = []
            for e in ents or []:
                t = e.get("type")
                if t == "LINE" and e.get("p1") is not None:
                    for q1, q2, _shf in _clip(list(e["p1"]), list(e["p2"])):
                        out_ents.append({"type": "LINE", "p1": tuple(q1), "p2": tuple(q2)})
                elif t == "POLYLINE":
                    pts = [list(q) for q in (e.get("points") or [])]
                    for i in range(len(pts) - 1):
                        for q1, q2, _shf in _clip(pts[i], pts[i + 1]):
                            out_ents.append({"type": "LINE", "p1": tuple(q1), "p2": tuple(q2)})
                elif t in ("CIRCLE", "ARC") and e.get("center") is not None:
                    c = list(e["center"])
                    tc = _t(c)
                    if tc <= A:
                        out_ents.append(e)
                    elif tc >= B:
                        e2 = dict(e)
                        e2["center"] = tuple(_sh(c))
                        out_ents.append(e2)
                    # 在中间带的圆/弧丢弃
            new_layers[k] = out_ents
        r["layers"] = new_layers
        nb = _layers_bbox(new_layers)
        if nb:
            r["bbox_2d"] = [round(v, 4) for v in nb]
        info[vn] = {"axis": la, "L": L, "keep": keep, "cut": A * sg, "sg": sg,
                    "A": A, "B": B, "delta": delta}
    return info


def _view_zbuf(meshes, eye_dir, x_right_dir, h=1.0):
    """整幅视图的最近表面深度 z-buffer（判断某 3D 点在该视图方向是否被挡住）。"""
    import numpy as np
    eye = np.asarray(eye_dir, float)
    xr = np.asarray(x_right_dir, float)
    eye = eye / (np.linalg.norm(eye) or 1.0)
    xr = xr - float(np.dot(xr, eye)) * eye
    xr = xr / (np.linalg.norm(xr) or 1.0)
    up = np.cross(eye, xr)
    up = up / (np.linalg.norm(up) or 1.0)
    items = []
    umin = umax = wmin = wmax = None
    for (V, T) in meshes:
        if len(T) == 0 or len(V) == 0:
            continue
        U = V @ xr
        W = V @ up
        D = V @ eye
        items.append((U, W, D, T))
        lo_u = float(U.min()); hi_u = float(U.max())
        lo_w = float(W.min()); hi_w = float(W.max())
        umin = lo_u if umin is None else min(umin, lo_u)
        umax = hi_u if umax is None else max(umax, hi_u)
        wmin = lo_w if wmin is None else min(wmin, lo_w)
        wmax = hi_w if wmax is None else max(wmax, hi_w)
    if umin is None:
        return None
    h = max(0.5, float(h))
    nx = int((umax - umin) / h) + 2
    ny = int((wmax - wmin) / h) + 2
    zbuf = np.full((ny, nx), -1e30, np.float32)
    for (U, W, D, T) in items:
        Tu = U[T]; Tw = W[T]; Td = D[T]
        for t in range(len(T)):
            u0, u1, u2 = Tu[t]
            w0, w1, w2 = Tw[t]
            d0, d1, d2 = Td[t]
            den = (w1 - w2) * (u0 - u2) + (u2 - u1) * (w0 - w2)
            if abs(den) < 1e-12:
                continue
            x0 = int(np.floor((min(u0, u1, u2) - umin) / h))
            x1 = int(np.ceil((max(u0, u1, u2) - umin) / h))
            y0 = int(np.floor((min(w0, w1, w2) - wmin) / h))
            y1 = int(np.ceil((max(w0, w1, w2) - wmin) / h))
            xs = np.arange(x0, x1 + 1)
            ys = np.arange(y0, y1 + 1)
            if len(xs) == 0 or len(ys) == 0:
                continue
            PX = (xs + 0.5) * h + umin
            PY = (ys + 0.5) * h + wmin
            Xg, Yg = np.meshgrid(PX, PY)
            a = ((w1 - w2) * (Xg - u2) + (u2 - u1) * (Yg - w2)) / den
            b = ((w2 - w0) * (Xg - u2) + (u0 - u2) * (Yg - w2)) / den
            c = 1.0 - a - b
            ins = (a >= -1e-6) & (b >= -1e-6) & (c >= -1e-6)
            if not ins.any():
                continue
            dep = a * d0 + b * d1 + c * d2
            yy, xx = np.nonzero(ins)
            gy = ys[yy]; gx = xs[xx]
            dv = dep[yy, xx]
            cur = zbuf[gy, gx]
            closer = dv > cur
            if closer.any():
                zbuf[gy[closer], gx[closer]] = dv[closer]
    return {"eye": eye, "xr": xr, "up": up, "umin": umin, "wmin": wmin, "h": h,
            "nx": nx, "ny": ny, "zbuf": zbuf}


def _zbuf_point_visible(zb, p3, tol=2.0):
    """3D 点 p3 在该视图的 z-buffer 里是否没有被挡（最近表面深度 ≤ 点深度 + tol）。"""
    if not zb:
        return True
    u = float(p3[0] * zb["xr"][0] + p3[1] * zb["xr"][1] + p3[2] * zb["xr"][2])
    w = float(p3[0] * zb["up"][0] + p3[1] * zb["up"][1] + p3[2] * zb["up"][2])
    d = float(p3[0] * zb["eye"][0] + p3[1] * zb["eye"][1] + p3[2] * zb["eye"][2])
    xi = int((u - zb["umin"]) / zb["h"])
    yi = int((w - zb["wmin"]) / zb["h"])
    if xi < 0 or yi < 0 or xi >= zb["nx"] or yi >= zb["ny"]:
        return False
    z = float(zb["zbuf"][yi, xi])
    # 最近表面必须≈该点的深度才算「露在外面」：
    #   z 远大于 d+tol → 被别的东西挡在后面（隐藏）；z=-1e30（空像素，无几何）→ 不算可见；
    #   只有 |z-d| ≤ tol（点本身就在最前面的表面上）才算可见。
    return (z > d - tol) and (z <= d + tol)


def _cut_shape_half(shape, eye_dir, x_right_dir, origin, span):
    """半空间布尔切除（去掉 +eye 侧、保留剖切面后方）—— 与 kit project_section_hlr 的切法一致。"""
    from OCP.gp import gp_Pnt, gp_Dir, gp_Ax3, gp_Trsf
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
    half_s = max(10.0, float(span) * 3.0)
    try:
        world_ax3 = gp_Ax3(gp_Pnt(0.0, 0.0, 0.0), gp_Dir(0.0, 0.0, 1.0), gp_Dir(1.0, 0.0, 0.0))
        cut_ax3 = gp_Ax3(gp_Pnt(float(origin[0]), float(origin[1]), float(origin[2])),
                         gp_Dir(float(eye_dir[0]), float(eye_dir[1]), float(eye_dir[2])),
                         gp_Dir(float(x_right_dir[0]), float(x_right_dir[1]), float(x_right_dir[2])))
        trsf = gp_Trsf()
        trsf.SetDisplacement(world_ax3, cut_ax3)
        local_box = BRepPrimAPI_MakeBox(gp_Pnt(-half_s, -half_s, 0.0),
                                        gp_Pnt(half_s, half_s, half_s)).Shape()
        cut_box = BRepBuilderAPI_Transform(local_box, trsf, True).Shape()
        op = BRepAlgoAPI_Cut(shape, cut_box)
        op.Build()
        if op.IsDone():
            return op.Shape()
    except Exception:
        pass
    return None


def _asm_exposure(asm_job, view_axis, views, step_path, section_cuts=None):
    """装配各组件在给定视图的暴露面积比（XCAF 叶件按包围盒对回 asm_job.components）。
    section_cuts: {view: {eye, xr, origin, span}} —— 剖视图按「剖切后的几何」做 z-buffer
    （每个组件先布尔切除 +eye 侧再投影，剖面也算暴露）。
    返回 {view: [ {ratio, cu, cv, proj, vis} ... 与 components 对齐 ]}；失败返回空 dict。"""
    import numpy as np
    comps = (asm_job or {}).get("components") or []
    res = {v: [None] * len(comps) for v in views}
    if not comps:
        return res
    if not step_path:
        return res
    try:
        leaves = _xcaf_components(step_path)
    except Exception:
        return res
    if not leaves:
        return res
    meshes = []
    bbs = []
    for (nm, shp) in leaves:
        try:
            V, T = _mesh_tri_np(shp, 1.5)
        except Exception:
            V = np.zeros((0, 3), np.float64)
            T = np.zeros((0, 3), np.int32)
        meshes.append((V, T))
        bbs.append((V.min(0), V.max(0)) if len(V) else None)
    match = []
    for lb in bbs:
        if lb is None:
            match.append(-1)
            continue
        best = -1
        bd = 1e18
        for j, c in enumerate(comps):
            cb = (c or {}).get("bbox")
            if not (isinstance(cb, (list, tuple)) and len(cb) == 6):
                continue
            try:
                dd = (abs(lb[0][0] - float(cb[0])) + abs(lb[0][1] - float(cb[1]))
                      + abs(lb[0][2] - float(cb[2])) + abs(lb[1][0] - float(cb[3]))
                      + abs(lb[1][1] - float(cb[4])) + abs(lb[1][2] - float(cb[5])))
            except Exception:
                continue
            if dd < bd:
                bd = dd
                best = j
        match.append(best if bd <= 30.0 else -1)
    span = 0.0
    for c in comps:
        cb = (c or {}).get("bbox")
        if isinstance(cb, (list, tuple)) and len(cb) == 6:
            try:
                span = max(span, *(float(cb[3 + k]) - float(cb[k]) for k in range(3)))
            except Exception:
                pass
    h = max(0.8, span / 1800.0) if span > 0 else 1.0
    for vn in views:
        ax = (view_axis or {}).get(vn)
        if not ax:
            continue
        spec = (section_cuts or {}).get(vn)
        try:
            if spec:
                _cm = []
                for (nm, shp) in leaves:
                    cs = (_cut_shape_half(shp, spec["eye"], spec["xr"], spec["origin"],
                                          spec.get("span") or span)
                          if shp is not None else None)
                    try:
                        if cs is not None:
                            _V, _T = _mesh_tri_np(cs, 1.5)
                        else:
                            _V = np.zeros((0, 3), np.float64)
                            _T = np.zeros((0, 3), np.int32)
                    except Exception:
                        _V = np.zeros((0, 3), np.float64)
                        _T = np.zeros((0, 3), np.int32)
                    _cm.append((_V, _T))
                _hsp = spec.get("half")
                if isinstance(_hsp, dict):
                    # 半剖视图：外形半边用未剖几何（同 eye 方向投影）的可见比，剖面半边用剖切几何的可见比
                    _hd = _hsp.get("dir") or "u"
                    _hv_val = float(_hsp.get("value"))
                    _bl = bool(_hsp.get("base_low", True))
                    _BIG = 1e9

                    def _mkreg(low, _hd=_hd, _hv_val=_hv_val):
                        if _hd == "u":
                            return ((-_BIG, -_BIG, _hv_val, _BIG) if low
                                    else (_hv_val, -_BIG, _BIG, _BIG))
                        return ((-_BIG, -_BIG, _BIG, _hv_val) if low
                                else (-_BIG, _hv_val, _BIG, _BIG))

                    _rb = _view_visible_ratio(meshes, spec["eye"], spec["xr"], h=h,
                                              region=_mkreg(_bl))
                    _rs = _view_visible_ratio(_cm, spec["eye"], spec["xr"], h=h,
                                              region=_mkreg(not _bl))
                    rows = []
                    for _e1, _e2 in zip(_rb, _rs):
                        if _e1 is None and _e2 is None:
                            rows.append(None)
                            continue
                        _p1 = int((_e1 or {}).get("proj") or 0)
                        _p2 = int((_e2 or {}).get("proj") or 0)
                        _v1 = int((_e1 or {}).get("vis") or 0)
                        _v2 = int((_e2 or {}).get("vis") or 0)
                        _pj = _p1 + _p2
                        _vs = _v1 + _v2
                        _cu = _cv = None
                        if _vs > 0:
                            _cu = (((_e1 or {}).get("cu") or 0.0) * _v1
                                   + ((_e2 or {}).get("cu") or 0.0) * _v2) / _vs
                            _cv = (((_e1 or {}).get("cv") or 0.0) * _v1
                                   + ((_e2 or {}).get("cv") or 0.0) * _v2) / _vs
                        rows.append({"proj": _pj, "vis": _vs,
                                     "ratio": (_vs / _pj) if _pj else 0.0,
                                     "cu": _cu, "cv": _cv})
                else:
                    rows = _view_visible_ratio(_cm, spec["eye"], spec["xr"], h=h)
            else:
                rows = _view_visible_ratio(meshes, ax[0], ax[1], h=h)
        except Exception:
            continue
        for li, e in enumerate(rows):
            ci = match[li]
            if ci >= 0 and e is not None:
                res[vn][ci] = e
    return res


def _asm_cut_hit(comp_bbox, spec):
    """零件包围盒是否被剖切平面切到 —— 剖视图里被切到（剖面画出、有可见像素）即视为已暴露。"""
    if not (isinstance(comp_bbox, (list, tuple)) and len(comp_bbox) == 6 and spec):
        return False
    ev = spec.get("eye") or [0.0, 0.0, 0.0]
    k = max(range(3), key=lambda i: abs(float(ev[i])))
    v = float((spec.get("origin") or [0.0, 0.0, 0.0])[k])
    return float(comp_bbox[k]) < v - 1e-6 and v < float(comp_bbox[3 + k]) - 1e-6


def _auto_details(features, surfaces, view_axis, tgt, scale, cut=None, view_bbox=None,
                  bbox=None):
    """通用「微小表面特征」→ 局部放大图规格（纯数据；不写死特征类型）。

    候选原子来自几何/特征清单：
      - 槽（任意开口面、任意走向）：开口宽 / 槽深 / 槽肩宽 / 槽肩深 任一纸面 < MICRO_PAPER_MM；
      - 小台阶（相邻 ledge 面小落差，kit_features.detect_steps）：落差纸面 < MICRO_PAPER_MM。
    只取能在 tgt 视图里表达、且（剖视图）被剖切面切到的原子；按 2D 相邻（纸面 1mm 容差）
    聚类，每簇一张放大图（区域=簇外框+3mm 纸面余量；尺寸=簇内原子的尺寸）。
    返回 [{key, source, region:[u0,v0,u1,v1], scale, scale_text, label, dims:[{a,b,off}], min_dim}]
    """
    import kit_rules as RULES
    import kit_features as FEAT
    out = []
    labels = ["Ⅰ", "Ⅱ", "Ⅲ", "Ⅳ", "Ⅴ", "Ⅵ", "Ⅶ", "Ⅷ"]
    thr = float(getattr(RULES, "MICRO_FEATURE_PAPER_MM", 8.0))
    atom_max = float(getattr(RULES, "DETAIL_ATOM_MAX_PAPER_MM", 60.0)) / float(scale)
    max_ratio = float(getattr(RULES, "MICRO_FEATURE_MAX_RATIO", 0.2))

    def _small_ratio(val, axis):
        """微特征还要相对零件同轴总长够小（排除整件级的主轮廓/大台阶）。"""
        if not bbox or len(bbox) < 6 or axis is None:
            return True
        try:
            ext = float(bbox[3 + int(axis)]) - float(bbox[int(axis)])
        except Exception:
            return True
        return ext <= 0.5 or (float(val) / ext) <= max_ratio
    try:
        u_ax, u_sg, v_ax, v_sg = _view_uv_map(view_axis, tgt)
    except Exception:
        return out
    inplane = {u_ax, v_ax}
    cut_axis = None
    cut_val = None
    if cut:
        cut_axis = cut.get("axis")
        cut_val = cut.get("value")

    def _uv3(p):
        return (float(p[u_ax]) * u_sg, float(p[v_ax]) * v_sg)

    def _cut_ok(axis, lo, hi):
        if cut_axis is None or cut_val is None or axis != cut_axis:
            return True
        try:
            return float(lo) - 0.5 <= float(cut_val) <= float(hi) + 0.5
        except Exception:
            return True

    atoms = []
    # ---- 1) 槽原子 -----------------------------------------------------------
    for s in (features.get("slots") or []):
        try:
            a = int(s.get("open_axis", 2))
            b = int(s.get("opening_axis", 1))
            c = int(s.get("dir_axis", 0))
        except Exception:
            continue
        if inplane != {a, b}:
            continue                              # 该视图看不到这个槽的截面
        face = float(s.get("face", s.get("top", 0.0)))
        depth = float(s.get("depth", 0.0))
        floor = float(s.get("floor", face - depth))
        lo, hi = [float(t) for t in (s.get("opening") or [0.0, 0.0])]
        if hi < lo:
            lo, hi = hi, lo
        sh = s.get("shoulder") or {}
        sf = float(sh.get("from", lo)) if sh else None
        st_ = float(sh.get("to", hi)) if sh else None
        shc = float(sh.get("coord", sh.get("z", face))) if sh else None
        vals = [abs(hi - lo), abs(depth)]
        if sh:
            vals += [abs(st_ - sf), abs(face - shc)]
        vals = [v for v in vals if v > 0.01]
        if not vals:
            continue
        min_dim = min(vals)
        if min_dim * scale >= thr:
            continue
        # 最小尺寸所在轴（用于相对零件总长判定：大台阶/主轮廓不算微特征）
        _min_axis = a
        _chk = [("w", abs(hi - lo), b), ("d", abs(depth), a)]
        if sh:
            _chk += [("sw", abs(st_ - sf), b), ("sd", abs(face - shc), a)]
        for _nm, _v, _ax in _chk:
            if abs(_v - min_dim) <= 0.02:
                _min_axis = _ax
                break
        if not _small_ratio(min_dim, _min_axis):
            continue
        sp = s.get("span") or [0.0, 0.0]
        if not (_cut_ok(c, sp[0], sp[1]) and _cut_ok(b, lo, hi)
                and _cut_ok(a, min(face, floor), max(face, floor))):
            continue

        def pt(bv, av):
            p = [0.0, 0.0, 0.0]
            p[a] = av
            p[b] = bv
            return _uv3(p)

        k = RULES.detail_scale(min_dim)
        P0, P1 = pt(lo, face), pt(hi, face)
        Pb = pt(lo, floor)
        dims = [{"a": list(P0), "b": list(P1)}]
        b_lo_span, b_hi_span = lo, hi
        if sh:
            Q0, Q1 = pt(sf, shc), pt(st_, shc)
            dims.append({"a": list(Q0), "b": list(Q1)})
            b_lo_span, b_hi_span = min(lo, sf), max(hi, st_)
        dims.append({"a": list(P0), "b": list(Pb)})
        if sh:
            dims.append({"a": list(Q0), "b": list(pt(sf, face))})
        corners = [pt(b_lo_span, floor), pt(b_lo_span, face),
                   pt(b_hi_span, floor), pt(b_hi_span, face)]
        us = [p[0] for p in corners]
        vs = [p[1] for p in corners]
        if max(us) - min(us) > atom_max or max(vs) - min(vs) > atom_max:
            continue
        atoms.append({"kind": "slot", "min_dim": min_dim, "scale": k,
                      "region": [min(us), min(vs), max(us), max(vs)],
                      "dims": dims})

    # ---- 2) 小台阶原子 -------------------------------------------------------
    if surfaces is not None:
        try:
            steps = FEAT.detect_steps(surfaces, None, thr / float(scale))
        except Exception:
            steps = []
        for stp in steps:
            a = int(stp["a"]); b = int(stp["b"]); c = int(stp["c"])
            if inplane != {a, b}:
                continue
            br = stp.get("br") or [0.0, 0.0]
            cr = stp.get("cr") or [0.0, 0.0]
            lo = float(stp["lo"]); hi = float(stp["hi"])
            if not (_cut_ok(c, cr[0], cr[1]) and _cut_ok(b, br[0], br[1])
                    and _cut_ok(a, lo, hi)):
                continue
            dz = float(stp["dz"])
            if dz <= 0 or dz * scale >= thr:
                continue
            if not _small_ratio(dz, a):
                continue

            def spt(bv, av):
                p = [0.0, 0.0, 0.0]
                p[a] = av
                p[b] = bv
                return _uv3(p)

            k = RULES.detail_scale(dz)
            edge = float(stp.get("edge", 0.5 * (br[0] + br[1])))
            dims = [{"a": list(spt(edge, lo)), "b": list(spt(edge, hi))}]
            corners = [spt(br[0], lo), spt(br[0], hi), spt(br[1], lo), spt(br[1], hi)]
            us = [p[0] for p in corners]; vs = [p[1] for p in corners]
            if max(us) - min(us) > atom_max or max(vs) - min(vs) > atom_max:
                continue
            atoms.append({"kind": "step", "min_dim": dz, "scale": k,
                          "region": [min(us), min(vs), max(us), max(vs)],
                          "dims": dims})

    # ---- 2.5) 沉头孔/孔原子（剖切后暴露的台阶、深度） -------------------------
    for g in (features.get("holes") or []):
        cb = g.get("counterbore")
        if not cb:
            continue
        try:
            ha = int(g.get("axis"))
        except Exception:
            continue
        if ha not in inplane:
            continue                   # 孔轴不在视图平面内 → 剖视图里没有孔截面
        segs = g.get("segments") or []
        try:
            t_lo = min(float(sg_["t0"]) for sg_ in segs)
            t_hi = max(float(sg_["t1"]) for sg_ in segs)
        except Exception:
            continue
        hole_depth = abs(t_hi - t_lo)
        d_small = float(g.get("diameter") or 0.0)
        cb_d = float(cb.get("diameter") or 0.0)
        cb_depth = float(cb.get("depth") or 0.0)
        cb_seg = None
        for sg_ in segs:
            if abs(float(sg_.get("d")) - cb_d) <= 0.05:
                cb_seg = sg_
                break
        if cb_seg is None:
            continue
        cb_t0, cb_t1 = float(cb_seg["t0"]), float(cb_seg["t1"])
        bx = [x for x in inplane if x != ha][0]     # 孔截面横向轴
        rmax = max(cb_d, d_small, 0.1) / 2.0
        # 这一孔在图上"微小"的尺寸：沉孔深 / 沉孔肩宽 /（可选）全孔深
        smalls = []
        if cb_depth > 0.01 and cb_depth * scale < thr and _small_ratio(cb_depth, ha):
            smalls.append(("cbd", cb_depth, ha))
        sw_ = (cb_d - d_small) / 2.0
        if sw_ > 0.01 and sw_ * scale < thr and _small_ratio(sw_, bx):
            smalls.append(("sw", sw_, bx))
        if hole_depth > 0.01 and hole_depth * scale < thr and _small_ratio(hole_depth, ha):
            smalls.append(("hd", hole_depth, ha))
        if not smalls:
            continue
        def hpt(bv, av):
            p = [0.0, 0.0, 0.0]
            p[ha] = av
            p[bx] = bv
            return _uv3(p)

        for pos in (g.get("positions") or []):
            p0 = [float(v) for v in pos]
            # 剖视时：剖切面必须穿过孔轴（孔轴 ≠ 剖切面法向轴，且沿法向位置命中孔）
            if cut is not None and cut_val is not None:
                if cut_axis is None or cut_axis == ha:
                    continue
                if abs(float(cut_val) - p0[cut_axis]) > rmax + 0.5:
                    continue
            top_a = p0[ha] + t_hi
            bot_a = p0[ha] + t_lo
            cb_a0 = p0[ha] + cb_t0
            cb_a1 = p0[ha] + cb_t1
            center_b = p0[bx]
            corners = [hpt(center_b - rmax, bot_a), hpt(center_b + rmax, bot_a),
                       hpt(center_b - rmax, top_a), hpt(center_b + rmax, top_a)]
            us = [q[0] for q in corners]
            vs = [q[1] for q in corners]
            if max(us) - min(us) > atom_max or max(vs) - min(vs) > atom_max:
                continue
            dims = []
            for nm_, v_, ax_ in smalls:
                if nm_ == "cbd":
                    dims.append({"a": list(hpt(center_b + d_small / 2.0, min(cb_a0, cb_a1))),
                                 "b": list(hpt(center_b + d_small / 2.0, max(cb_a0, cb_a1)))})
                elif nm_ == "sw":
                    bnd_a = cb_a0 if abs(cb_t0 - t_lo) < abs(cb_t1 - t_lo) else cb_a1
                    dims.append({"a": list(hpt(center_b + d_small / 2.0, bnd_a)),
                                 "b": list(hpt(center_b + rmax, bnd_a))})
                else:
                    dims.append({"a": list(hpt(center_b, min(bot_a, top_a))),
                                 "b": list(hpt(center_b, max(bot_a, top_a)))})
            if not dims:
                continue
            minv = min(s[1] for s in smalls)
            atoms.append({"kind": "hole", "min_dim": minv,
                          "scale": RULES.detail_scale(minv),
                          "region": [min(us), min(vs), max(us), max(vs)],
                          "dims": dims})

    # 沉头孔附近的表面台阶原子若与孔原子区域重叠 → 属同一个沉孔特征：删掉台阶原子，
    # 同一沉孔只由孔原子放大一次（避免 Ⅰ/Ⅵ 这类同一沉孔出两张放大图）
    _hole_atoms = [at for at in atoms if at.get("kind") == "hole"]
    if _hole_atoms:
        def _area(r):
            return max(0.0, r[2] - r[0]) * max(0.0, r[3] - r[1])

        _keep = []
        for at in atoms:
            if at.get("kind") == "hole":
                _keep.append(at)
                continue
            _r = at["region"]
            _dup = False
            for _h in _hole_atoms:
                _q = _h["region"]
                _iw = min(_r[2], _q[2]) - max(_r[0], _q[0])
                _ih = min(_r[3], _q[3]) - max(_r[1], _q[1])
                if _iw > 0 and _ih > 0 and _iw * _ih > 0.25 * min(_area(_r), _area(_q)):
                    _dup = True
                    break
            if not _dup:
                _keep.append(at)
        atoms = _keep

    if not atoms:
        return out

    # ---- 3) 2D 邻近聚类（相接/极近的原子并成一簇 → 一张放大图） ----------------
    gap = 5.0 / float(scale)                   # 纸面 5mm 容差（紧邻的小特征并成一簇）
    n = len(atoms)
    parent = list(range(n))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i in range(n):
        ri = atoms[i]["region"]
        for j in range(i + 1, n):
            rj = atoms[j]["region"]
            du = max(ri[0], rj[0]) - min(ri[2], rj[2])
            dv = max(ri[1], rj[1]) - min(ri[3], rj[3])
            same_grp = ((atoms[i].get("kind") == "hole")
                        == (atoms[j].get("kind") == "hole"))
            if same_grp and du <= gap and dv <= gap:
                p1, p2 = find(i), find(j)
                if p1 != p2:
                    parent[p2] = p1
    groups = {}
    for i in range(n):
        groups.setdefault(find(i), []).append(atoms[i])
    clusters = []
    for members in groups.values():
        u0 = min(m["region"][0] for m in members)
        u1 = max(m["region"][2] for m in members)
        v0 = min(m["region"][1] for m in members)
        v1 = max(m["region"][3] for m in members)
        mmin = min(m["min_dim"] for m in members)
        clusters.append({"members": members, "u0": u0, "u1": u1, "v0": v0, "v1": v1,
                         "min_dim": mmin})
    # 优先判定零件外表面特征（槽/台阶）；剖切后暴露的新特征（孔）排其后；同组内小纸面尺寸优先
    clusters.sort(key=lambda c: (1 if all(m["kind"] == "hole" for m in c["members"]) else 0,
                                 c["min_dim"] * scale))
    # 对称特征去重：关于视图（零件）中心镜像、且尺寸同型的簇 → 同一特征只放大一处
    _vb0 = [float(t) for t in view_bbox] if view_bbox and len(view_bbox) == 4 else None
    if _vb0 is not None and len(clusters) > 1:
        mid_u = 0.5 * (_vb0[0] + _vb0[2])
        mid_v = 0.5 * (_vb0[1] + _vb0[3])
        tol_sym = 10.0 / float(scale)          # 纸面 10mm 容差（镜像点允许偏差）

        def _vals(cl):
            sl = [m for m in cl["members"] if m["kind"] == "slot"]
            use = sl or cl["members"]
            return {round(abs(d["a"][0] - d["b"][0]) + abs(d["a"][1] - d["b"][1]), 1)
                    for m in use for d in m["dims"]}

        kept = []
        for cl in clusters:
            cu = 0.5 * (cl["u0"] + cl["u1"])
            cv = 0.5 * (cl["v0"] + cl["v1"])
            sa = _vals(cl)
            dup = False
            for k in kept:
                ku = 0.5 * (k["u0"] + k["u1"])
                kv = 0.5 * (k["v0"] + k["v1"])
                mir_u = (abs((cu + ku) - 2.0 * mid_u) <= tol_sym and abs(cv - kv) <= tol_sym)
                mir_v = (abs((cv + kv) - 2.0 * mid_v) <= tol_sym and abs(cu - ku) <= tol_sym)
                if not (mir_u or mir_v):
                    continue
                if abs(cl["min_dim"] - k["min_dim"]) > 0.5:
                    continue
                sb = _vals(k)
                inter = sum(1 for v in sa if any(abs(v - w) <= 0.3 for w in sb))
                if sa and sb and inter >= 0.6 * min(len(sa), len(sb)):
                    dup = True
                    break
            if not dup:
                kept.append(cl)
        clusters = kept
    # 同型簇合并：尺寸签名相同 = 同一类特征（如 5 条相同 T 槽）→ 只放大一处
    def _sig(cl):
        sl = [m for m in cl["members"] if m["kind"] == "slot"]
        hl = [m for m in cl["members"] if m["kind"] == "hole"]
        use = sl or hl or cl["members"]
        vals = set()
        for m in use:
            for d in m["dims"]:
                vals.add(round(abs(d["a"][0] - d["b"][0]) + abs(d["a"][1] - d["b"][1]), 1))
        if sl:
            base = ("slot", 0.0)
        elif hl:
            base = ("hole", round(cl["min_dim"], 1))
        else:
            base = ("step", round(cl["min_dim"], 1))
        return base + tuple(sorted(vals))
    uniq, seen_sig = [], set()
    for cl in clusters:
        sg = _sig(cl)
        if sg in seen_sig:
            continue
        seen_sig.add(sg)
        uniq.append(cl)
    mx = 3.0 / float(scale)                    # 区域外扩（纸面 3mm）
    vb = [float(t) for t in view_bbox] if view_bbox and len(view_bbox) == 4 else None
    for ci, cl in enumerate(uniq[:len(labels)]):
        mmin = cl["min_dim"]
        k = RULES.detail_scale(mmin)
        region = [round(cl["u0"] - mx, 2), round(cl["v0"] - mx, 2),
                  round(cl["u1"] + mx, 2), round(cl["v1"] + mx, 2)]
        # 收集簇内尺寸（端点已映射到视图 u,v），按「方向 + 数值」去重（同值只标一处）
        # 若簇里有槽原子（T 槽等）只取槽自身的尺寸（槽口宽/深/槽肩），不混入旁边台阶的零碎尺寸
        src = [m for m in cl["members"] if m["kind"] == "slot"] or cl["members"]
        hor, ver, dedup = [], [], set()
        for m in src:
            for d in m["dims"]:
                a, b = d["a"], d["b"]
                if abs(a[1] - b[1]) <= 1e-6 and abs(a[0] - b[0]) > 0.01:
                    orient, val, ref = "h", abs(a[0] - b[0]), a[1]
                elif abs(a[0] - b[0]) <= 1e-6 and abs(a[1] - b[1]) > 0.01:
                    orient, val, ref = "v", abs(a[1] - b[1]), a[0]
                else:
                    continue
                key = (orient, round(val, 1))
                if key in dedup:
                    continue
                dedup.add(key)
                (hor if orient == "h" else ver).append((round(val, 2), a, b, ref))
        hor.sort(key=lambda t: t[0])
        ver.sort(key=lambda t: t[0])
        hor = hor[:5]
        ver = ver[:6]
        # 尺寸堆到区域外侧（按簇在视图里的位置选上/下、左/右）
        cy = 0.5 * (cl["v0"] + cl["v1"])
        cx = 0.5 * (cl["u0"] + cl["u1"])
        above = True if vb is None else (cy >= 0.5 * (vb[1] + vb[3]))
        left = True if vb is None else (cx <= 0.5 * (vb[0] + vb[2]))
        # 母视图圈注的罗马数字引线方向：靠右的簇往左上引，靠左的往右上引（避开尺寸列）
        _ang = 135.0 if (vb is None or cx > 0.5 * (vb[0] + vb[2])) else 45.0
        dims = []
        for i, (val, a, b, ref) in enumerate(hor):
            dims.append({"a": list(a), "b": list(b), "stack": i, "orient": "h"})
        for i, (val, a, b, ref) in enumerate(ver):
            dims.append({"a": list(a), "b": list(b), "stack": i, "orient": "v"})
        out.append({"key": "micro", "source": tgt, "region": region, "scale": k,
                    "scale_text": _scale_text(k), "label": labels[ci], "dims": dims,
                    "min_dim": round(mmin, 2),
                    "kinds": sorted({m["kind"] for m in cl["members"]}),
                    "stack_h": ("up" if above else "down"),
                    "stack_v": ("left" if left else "right"),
                    "angle_deg": _ang})
    return out


def _detail_call(sheet, cx, cy, w, h, label, angle_deg=135.0):
    """细实线圆（区域细长时用细实线长圆）圈出放大部位 + 引线罗马数字。"""
    ux = math.cos(math.radians(angle_deg))
    uy = math.sin(math.radians(angle_deg))
    if w >= h * 1.8:                       # 横向细长 → 长圆
        r = h / 2.0
        lx0, lx1 = cx - w / 2.0 + r, cx + w / 2.0 - r
        sheet.draw_line((lx0, cy + r), (lx1, cy + r), kind="thin", zorder=6)
        sheet.draw_line((lx0, cy - r), (lx1, cy - r), kind="thin", zorder=6)
        sheet.draw_arc((lx0, cy), r, 90.0, 270.0, kind="thin", zorder=6)
        sheet.draw_arc((lx1, cy), r, 270.0, 450.0, kind="thin", zorder=6)
        p_arc = (lx0 + r * ux, cy + r * uy)
    elif h >= w * 1.8:
        r = w / 2.0
        by0, by1 = cy - h / 2.0 + r, cy + h / 2.0 - r
        sheet.draw_line((cx - r, by0), (cx - r, by1), kind="thin", zorder=6)
        sheet.draw_line((cx + r, by0), (cx + r, by1), kind="thin", zorder=6)
        sheet.draw_arc((cx, by0), r, 180.0, 360.0, kind="thin", zorder=6)
        sheet.draw_arc((cx, by1), r, 0.0, 180.0, kind="thin", zorder=6)
        p_arc = (cx + r * ux, by1 + r * uy)
    else:
        r = 0.5 * max(w, h) + 0.4
        sheet.draw_circle((cx, cy), r, kind="thin", zorder=6)
        p_arc = (cx + r * ux, cy + r * uy)
    if not str(label or "").strip():
        return
    p_elbow = (p_arc[0] + ux * 12.0, p_arc[1] + uy * 12.0)
    dx = 1.0 if p_elbow[0] >= cx else -1.0
    p_shelf = (p_elbow[0] + dx * 6.0, p_elbow[1])
    sheet.draw_line(p_arc, p_elbow, kind="thin", zorder=6)
    sheet.draw_line(p_elbow, p_shelf, kind="thin", zorder=6)
    sheet._text((p_elbow[0] + p_shelf[0]) * 0.5, p_elbow[1] + 1.8, str(label),
                size_pt=10.0, ha="center", va="center", zorder=9)


def _detail_text_pos(cx, cy, w, h, angle_deg):
    """_detail_call 写罗马数字文字的中心点（与绘制口径一致，供避线检查用）。"""
    ux = math.cos(math.radians(angle_deg))
    uy = math.sin(math.radians(angle_deg))
    if w >= h * 1.8:
        r = h / 2.0
        p_arc = (cx - w / 2.0 + r + r * ux, cy + r * uy)
    elif h >= w * 1.8:
        r = w / 2.0
        p_arc = (cx + r * ux, cy + h / 2.0 - r + r * uy)
    else:
        r = 0.5 * max(w, h) + 0.4
        p_arc = (cx + r * ux, cy + r * uy)
    p_elbow = (p_arc[0] + ux * 12.0, p_arc[1] + uy * 12.0)
    dx = 1.0 if p_elbow[0] >= cx else -1.0
    return ((p_elbow[0] + p_elbow[0] + dx * 6.0) * 0.5, p_elbow[1] + 1.8)


def _seg_rect_hit(p, q, x0, y0, x1, y1):
    """线段 p-q 是否穿过矩形（含端点落在矩形内），参数裁剪实现。"""
    if x0 > x1:
        x0, x1 = x1, x0
    if y0 > y1:
        y0, y1 = y1, y0
    xa, ya = p
    xb, yb = q
    dx = xb - xa
    dy = yb - ya
    t0, t1 = 0.0, 1.0
    for pp, qq in ((-dx, xa - x0), (dx, x1 - xa), (-dy, ya - y0), (dy, y1 - ya)):
        if abs(pp) < 1e-12:
            if qq < 0:
                return False
        else:
            tt = qq / pp
            if pp < 0:
                if tt > t1:
                    return False
                t0 = max(t0, tt)
            else:
                if tt < t0:
                    return False
                t1 = min(t1, tt)
    return t0 <= t1 + 1e-12


def _pt_in_poly(pt, poly):
    """点是否在多边形内（射线法）。poly 为 (u,v) 点列表。"""
    x, y = float(pt[0]), float(pt[1])
    n = len(poly or [])
    if n < 3:
        return False
    inside = False
    j = n - 1
    for i in range(n):
        xi, yi = float(poly[i][0]), float(poly[i][1])
        xj, yj = float(poly[j][0]), float(poly[j][1])
        if ((yi > y) != (yj > y)) and (x < (xj - xi) * (y - yi) / ((yj - yi) or 1e-30) + xi):
            inside = not inside
        j = i
    return inside


def _detail_ext(bw, bh, u0, v0, u1, v1, dims, k):
    """局部放大图内容框外的尺寸/标头外扩量（mm，相对内容框四边）+ 上方尺寸最高处。"""
    cx = (u0 + u1) * 0.5
    cy = (v0 + v1) * 0.5
    ext = {"l": 3.0, "r": 3.0, "b": 3.0}
    top_dim = 0.0
    for d in dims or []:
        a = d["a"]; b = d["b"]
        off = float(d.get("off", 8.0))
        if abs(float(a[1]) - float(b[1])) <= abs(float(a[0]) - float(b[0])):
            ref = (float(a[1]) + float(b[1])) * 0.5
            line = (ref - cy) * k + off
            if line > bh / 2.0:
                top_dim = max(top_dim, line - bh / 2.0 + 3.0)
            elif line < -bh / 2.0:
                ext["b"] = max(ext["b"], -line - bh / 2.0 + 3.0)
        else:
            ref = (float(a[0]) + float(b[0])) * 0.5
            line = (ref - cx) * k + off
            if line < -bw / 2.0:
                ext["l"] = max(ext["l"], -line - bw / 2.0 + 3.0)
            elif line > bw / 2.0:
                ext["r"] = max(ext["r"], line - bw / 2.0 + 3.0)
    ext["t"] = top_dim + 9.0 if top_dim > 0 else 9.0
    return ext, top_dim


def compute_origins(sheet, front_bbox, top_bbox, scale, gap, corridor):
    x0, y0, x1, y1 = inner_area(sheet)
    fw = (front_bbox[2] - front_bbox[0]) * scale
    fh = (front_bbox[3] - front_bbox[1]) * scale
    has_top = top_bbox is not None
    tw = ((top_bbox[2] - top_bbox[0]) * scale) if has_top else 0.0
    th = ((top_bbox[3] - top_bbox[1]) * scale) if has_top else 0.0
    block_w = fw + (gap + tw if has_top else 0.0)
    block_h = max(fh, th) if has_top else fh
    left = x0 + corridor + max(0.0, (x1 - x0 - corridor - block_w - corridor) / 2.0)
    mid_y = (y0 + y1) / 2.0
    # 视图块如果横向重叠到标题栏（右下 180×56），整体上移到标题栏上沿 + 间隙
    title_x0 = sheet.width - 5.0 - 180.0
    block_bottom = mid_y - block_h / 2.0
    if left + block_w > title_x0 - 4.0 and block_bottom < 5.0 + 56.0 + gap:
        mid_y += (5.0 + 56.0 + gap) - block_bottom
    front_origin = (left, mid_y - fh / 2.0)
    top_origin = None
    if has_top:
        top_origin = (left + fw + gap, mid_y - th / 2.0)
    return front_origin, top_origin


def build(job):
    import step_read_part as srp
    from gb_drawing_kit import GBDrawingSheet
    import kit_adapt
    import kit_features as FEAT
    import kit_rules as RULES

    step = job["step"]
    rules = job.get("rules")
    summary_for_rules = srp.read_step_part(step, include_brep=True)
    shape, _lm = srp.load_step_shape(step)
    surfaces = FEAT.read_surfaces(shape)
    bb_info = summary_for_rules.get("bounding_box_mm") or {}
    bbox = list(bb_info.get("min") or []) + list(bb_info.get("max") or [])
    if len(bbox) != 6:
        bbox = None
    features = FEAT.feature_summary(summary_for_rules, surfaces, bbox)
    computed = kit_adapt.make_rules(summary_for_rules, surfaces, bbox)
    if rules:
        # 调用方给了覆盖参数（size/scale/views）时，只替换这几项，其余（features/视图组）
        # 仍用规则算出来的，避免「传了 size 就只剩 front 一个视图」。
        merged = dict(computed)
        for key in ("size", "scale", "views", "section_view", "detail_view",
                    "detail_frame_dia", "section_style"):
            if rules.get(key):
                merged[key] = rules[key]
        rules = merged
    else:
        rules = computed
    features = rules.get("features") or features
    if job.get("threads"):
        _attach_threads(features, job.get("threads"), summary_for_rules)
    # 兜底：无 NX 子件 Thread（或未挂上）→ 几何圆柱对识别螺纹
    try:
        _have_thr = (any(g.get("thread") for g in (features.get("holes") or []))
                     or bool(features.get("threads_external")))
        if not _have_thr:
            _gt = _geom_threads(summary_for_rules)
            if _gt:
                for _r in _gt:
                    _r["external"] = not any(
                        abs(float(_r.get("major") or 0) - float(d or 0)) <= 0.6
                        for _g in (features.get("holes") or [])
                        for d in ([_g.get("diameter")] +
                                  [( _g.get("counterbore") or {}).get("diameter")] +
                                  [sg.get("d") for sg in (_g.get("segments") or [])]))
                _attach_threads(features, _gt, summary_for_rules)
    except Exception:
        pass
    _asm_job = job.get("assembly") or {}
    _asm_mode = bool(isinstance(_asm_job, dict) and _asm_job.get("enabled"))
    meta = job.get("meta") or {}
    size = rules.get("size") or "A3"
    scale = float(rules.get("scale") or 1.0)
    views = list(rules.get("views") or ["front"])
    if _asm_mode:
        # 装配图：第一角标准三视图（GB/T 14692）——
        #   主视图（front）从 -Y 看（XZ 投影面），放纸面左上；
        #   左视图（left）从 -X 看（YZ），放主视图右方（高平齐）；
        #   俯视图（top）从 +Z 看（XY），放主视图下方（长对正，宽相等）。
        eye, xdir = [0.0, -1.0, 0.0], [1.0, 0.0, 0.0]
        views = ["front", "left", "top"]

    section_info = rules.get("section")
    gap = float(rules.get("gap") or 24.0)
    corridor = float(rules.get("corridor") or 20.0)
    if not _asm_mode:
        try:
            import kit_adapt as _KAD0
            _swK, _shK = _KAD0._sheet_wh(str(size).upper())
            # 小图幅（A4H 297×210 / A3 420×297）纸面小：尺寸走廊按图幅缩，视图间距收到 16
            corridor = min(corridor, max(8.0, 0.045 * _swK))
            gap = min(gap, 16.0)
        except Exception:
            pass
    section_style = str(rules.get("section_style") or "full").lower()

    summary = summary_for_rules
    det = summary.get("detected_features") or {}
    rec = det.get("recommended_projection") or {}
    if _asm_mode:
        eye, xdir = [0.0, -1.0, 0.0], [1.0, 0.0, 0.0]
    else:
        eye = rec.get("front_view_dir") or [0.0, -1.0, 0.0]
        xdir = rec.get("front_x_dir") or [1.0, 0.0, 0.0]
    axes = srp._make_first_angle_view_axes(det.get("recommended_projection"))

    # ---- 每个视图的 HLR（含隐藏线：底面/内部特征在俯视里也要表达）------------
    view_axis = {
        "front": (eye, xdir),
        "top": (axes["top"][0], axes["top"][1]),
        "bottom": ((0.0, 0.0, -1.0), (1.0, 0.0, 0.0)),
        "left": (axes["left"][0], axes["left"][1]),
        "right": (axes["right"][0], axes["right"][1]),
        "back": (axes["back"][0], axes["back"][1]) if "back" in axes else ((0.0, 1.0, 0.0), (-1.0, 0.0, 0.0)),
    }
    if _asm_mode:
        view_axis["front"] = ([0.0, -1.0, 0.0], [1.0, 0.0, 0.0])
        view_axis["left"] = ([-1.0, 0.0, 0.0], [0.0, -1.0, 0.0])
        view_axis["top"] = ([0.0, 0.0, 1.0], [1.0, 0.0, 0.0])
    # 规定：除俯/仰视图（top/bottom）外，视图竖直方向 +z 朝上 → xr = z × eye（水平视线时）
    for _vn3 in list(view_axis.keys()):
        try:
            _ev3 = [float(v) for v in view_axis[_vn3][0]]
        except Exception:
            continue
        # 只有「视线确实沿 Z 轴」（俯视/仰视，eye=±Z）才不适用 +z 朝上；
        # 装配模式里名为 top 的视图实际可能是从 +Y 看的立面（水平视线），同样要归一化。
        if _vn3 in ("top", "bottom") and abs(_ev3[2]) >= 0.9:
            continue
        try:
            if abs(_ev3[2]) < 0.9:
                _xr3 = [-_ev3[1], _ev3[0], 0.0]
                _n3 = math.hypot(_xr3[0], _xr3[1]) or 1.0
                view_axis[_vn3] = (_ev3, [_xr3[0] / _n3, _xr3[1] / _n3, 0.0])
        except Exception:
            pass
    proj = {}
    # 装配图：非剖切视图只画可见外轮廓（内部不可见 → 不画隐藏线；剖视/局部剖另由 override 提供）
    # 用户规则：所有图纸默认隐藏不可见线
    want_hidden = False
    for name in views:
        if name == "end":
            axis = det.get("primary_axis") or [1.0, 0.0, 0.0]
            ax = max(range(3), key=lambda i: abs(float(axis[i])))
            eye_vec = [0.0, 0.0, 0.0]
            eye_vec[ax] = 1.0
            xdir_vec = [0.0, 0.0, 0.0]
            xdir_vec[(ax + 1) % 3] = 1.0
            if abs(eye_vec[2]) < 0.9:
                xdir_vec = [-eye_vec[1], eye_vec[0], 0.0]
                _ne = math.hypot(xdir_vec[0], xdir_vec[1]) or 1.0
                xdir_vec = [xdir_vec[0] / _ne, xdir_vec[1] / _ne, 0.0]
            e, x = eye_vec, xdir_vec
        else:
            e, x = view_axis.get(name, (eye, xdir))
        include_hidden = want_hidden and name in ("top", "bottom", "front")
        r = None
        if _asm_mode:
            # 装配：精确 HLR 在详细螺纹螺旋面(BSpline)上会把内部边误判为可见（见 _project_shape_hlr_poly 注释）
            r = _project_shape_hlr_poly(shape, e, x, summary=summary, srp=srp)
        if r is None:
            r = srp.project_shape_hlr(shape, eye_dir=e, x_right_dir=x, summary=summary,
                                      include_hidden=include_hidden)
        proj[name] = r

    # ---- 主剖视（若有规则要求）------------------------------------------------
    section = None
    if section_info is not None and "front" in views:
        cut_origin = section_info.get("cut_origin")
        try:
            section = srp.project_section_hlr(shape, eye_dir=eye, x_right_dir=xdir,
                                              cut_origin=cut_origin, summary=summary)
        except Exception:
            section = None
        if section is not None and section.get("bbox_2d") is None:
            section = None
        if section is not None and not (section.get("hatch_loops") or []):
            try:
                _fl = _fallback_section_loops(shape, srp, eye, xdir, cut_origin)
                _rb = _section_from_loops(_fl, eye, xdir, cut_origin) if _fl else None
                if _rb is not None:
                    section = _rb
            except Exception:
                pass
        if section is not None:
            proj["front"] = section

    # ---- 剖视（替换某视图位）：显式 rules.section_view 优先，否则自动决策 ----
    # 「不默认」：自动只在有槽的复杂件上、且剖视 2D 范围与原视图完全一致
    # （剖视仍能完整表达原视图所有尺寸）且剖面不碎成孤立岛时才替换。
    slots = features.get("slots") or []
    # T 型槽（顶面 +Z 开口、沿 X 走向）——只有它用旧有的 T 槽尺寸/肩/放大逻辑
    tslots = [s for s in slots
              if s.get("open_dir", "+z") == "+z" and s.get("dir", "x") == "x"]
    extra_section = None
    extra_sec_meta = None
    sv = rules.get("section_view")
    if isinstance(sv, dict) and not _asm_mode:
        target = sv.get("view") or "left"
        if target in proj and target in views:
            ax = view_axis.get(target)
            try:
                extra_section = srp.project_section_hlr(
                    shape, eye_dir=ax[0], x_right_dir=ax[1],
                    cut_origin=sv.get("cut_origin"), summary=summary)
            except Exception:
                extra_section = None
            if extra_section is not None and extra_section.get("bbox_2d") is not None:
                if not (extra_section.get("hatch_loops") or []):
                    try:
                        _co = sv.get("cut_origin") or [0.0, 0.0, 0.0]
                        _fl = _fallback_section_loops(shape, srp, ax[0], ax[1], _co)
                        _rb = _section_from_loops(_fl, ax[0], ax[1], _co) if _fl else None
                        if _rb is not None:
                            extra_section = _rb
                    except Exception:
                        pass
                proj[target] = extra_section
                extra_sec_meta = sv
            else:
                extra_section = None
    elif slots and rules.get("auto_section", True) and not _asm_mode:
        auto = _auto_section(shape, srp, proj, views, view_axis, features, summary, bbox)
        if auto is not None:
            extra_section = auto["proj"]
            extra_sec_meta = auto["meta"]
            proj[auto["meta"]["view"]] = extra_section

    # ---- 装配剖视（中心剖；全剖）：front（主视图，从 -Y 看）——剖切面 = 过包围盒中心、垂直于视线的 XZ 平面（法向 Y）----
    _asm_front_orig = None
    if _asm_mode and extra_section is None and section is None and "front" in proj:
        try:
            _fe2 = [float(v) for v in view_axis["front"][0]]
            _fx2 = [float(v) for v in view_axis["front"][1]]
            _kcut2 = RULES.dominant_axis(_fe2)
            _cc2 = [0.0, 0.0, 0.0]
            if bbox and len(bbox) == 6:
                _cc2 = [0.5 * (float(bbox[i]) + float(bbox[3 + i])) for i in range(3)]
            # 装配剖视：优先 kit 的真布尔剖切（剖面轮廓 + 剖切面后方可见轮廓 + 真实剖面环）。
            # 实测：2.35 MB 装配 5 s、8.28 MB 装配 51 s；再大（>16MB）才退回平面交环。
            _asec = None
            try:
                _step_sz2 = os.path.getsize(step) if os.path.exists(step) else 0
            except Exception:
                _step_sz2 = 0
            if _step_sz2 and _step_sz2 <= 16 * 1024 * 1024:
                try:
                    _bs2 = srp.project_section_hlr(shape, eye_dir=_fe2, x_right_dir=_fx2,
                                                   cut_origin=_cc2, summary=summary)
                    if (_bs2 and _bs2.get("bbox_2d")
                            and (_bs2.get("layers") or {}).get("OUTLINE")):
                        _asec = _bs2
                except Exception:
                    _asec = None
            if _asec is None:
                try:
                    _fl2 = _fallback_section_loops(shape, srp, _fe2, _fx2, _cc2, tol=0.1)
                    _asec = _section_from_loops(_fl2, _fe2, _fx2, _cc2) if _fl2 else None
                except Exception:
                    _asec = None
            # 布尔剖切的 hatch_loops 可能缺大块（实测实训装配缺 泵体 的截面环 → 下半剖面线缺失）
            # → 用平面求交环（_fallback_section_loops）补齐：其总面积明显更大时改用求交环
            try:
                if _asec is not None and (_asec.get("layers") or {}).get("OUTLINE"):
                    _flh = _fallback_section_loops(shape, srp, _fe2, _fx2, _cc2, tol=0.1)
                    if _flh:
                        def _larea(_lp):
                            _s = 0.0
                            _n = len(_lp)
                            for _i in range(_n):
                                _x1, _y1 = _lp[_i]
                                _x2, _y2 = _lp[(_i + 1) % _n]
                                _s += _x1 * _y2 - _x2 * _y1
                            return abs(_s) * 0.5
                        _ak = sum(_larea(_lp) for _lp in (_asec.get("hatch_loops") or []))
                        _af = sum(_larea(_lp) for _lp in _flh)
                        if _af > _ak * 1.05:
                            _asec["hatch_loops"] = _flh
            except Exception:
                pass
            # 全剖视的螺纹简化画法（GB/T 4459.1）：清掉真实螺纹螺旋面线，按 NX Thread 特征数据
            # （大径/小径/长度/内外）重画牙顶粗线、牙底细线、终止线；内螺纹剖面线止于牙顶
            try:
                if _asec is not None and (_asec.get("layers") or {}).get("OUTLINE"):
                    _asec["layers"], _asec["hatch_loops"] = _simplify_section_threads(
                        _asec.get("layers"), _asec.get("hatch_loops"), features,
                        view_axis, "front", _cc2)
            except Exception:
                pass
            if _asec and _asec.get("bbox_2d"):
                if _asec.get("hatch_loops") or _asec.get("layers"):
                    _sym2 = None
                    # 剖切符号画在能显示这条剖切线的视图上（俯视图：u=x, v=y；剖切面 y=const → v 轴水平线）
                    # 箭头 = 剖视方向（视线 = -eye，主视图 eye=[0,-1,0] → 视线 +y → 俯视图里朝上）
                    if "top" in views and "top" in view_axis:
                        try:
                            _tu_ax, _tu_sg, _tv_ax, _tv_sg = _view_uv_map(view_axis, "top")
                            _sight2 = [-float(v) for v in _fe2]
                            if _kcut2 == _tu_ax:
                                _sgn2 = float(_sight2[_tu_ax]) * _tu_sg
                                _sym2 = {"view": "top", "axis": "u",
                                         "value": round(_cc2[_kcut2] * _tu_sg, 2),
                                         "arrow_side": "right" if _sgn2 > 0 else "left"}
                            elif _kcut2 == _tv_ax:
                                _sgn2 = float(_sight2[_tv_ax]) * _tv_sg
                                _sym2 = {"view": "top", "axis": "v",
                                         "value": round(_cc2[_kcut2] * _tv_sg, 2),
                                         "arrow_side": "up" if _sgn2 > 0 else "down"}
                        except Exception:
                            _sym2 = None
                    extra_section = _asec
                    extra_sec_meta = {"view": "front", "cut_origin": _cc2, "label": "A",
                                      "symbol": _sym2, "auto": False, "assembly": True,
                                      "label_gap": 28.0}
                    _asm_front_orig = proj.get("front")
                    # 视图包围盒取「原投影 ∪ 剖视」的并集：保证与俯视图长对正、与左视图高平齐
                    # （全剖切掉视向前方的部分后，剖视的自身 bbox 可能略小于原视图）
                    try:
                        _bo2 = _asm_front_orig.get("bbox_2d") if isinstance(_asm_front_orig, dict) else None
                        _bs2b = extra_section.get("bbox_2d")
                        if _bo2 and _bs2b:
                            extra_section["bbox_2d"] = [
                                min(float(_bo2[0]), float(_bs2b[0])),
                                min(float(_bo2[1]), float(_bs2b[1])),
                                max(float(_bo2[2]), float(_bs2b[2])),
                                max(float(_bo2[3]), float(_bs2b[3]))]
                    except Exception:
                        pass
                    proj["front"] = extra_section
                    section_style = "full"
        except Exception:
            pass

    # ---- 自动剖视样式：内部特征相对视图够大 + 对称 → 半剖；否则 full（full 也带局部剖窗口）----
    _style_req = str(rules.get("section_style") or "").strip().lower()
    if not _asm_mode and _style_req not in ("half", "local", "full"):
        section_style = "full"
        _sv_cut = None
        if extra_section is not None and isinstance(extra_sec_meta, dict):
            _sv_cut = extra_sec_meta.get("cut_origin")
        elif section is not None and isinstance(section_info, dict):
            _sv_cut = section_info.get("cut_origin")
        if _sv_cut is not None and bbox and len(bbox) == 6:
            try:
                _det2 = summary.get("detected_features") or {}
                _sym = bool(_det2.get("is_rotational_part"))
                if not _sym:
                    _sym = all(abs(0.5 * (float(bbox[_i]) + float(bbox[3 + _i])) - float(_sv_cut[_i]))
                               <= 0.02 * (float(bbox[3 + _i]) - float(bbox[_i])) for _i in range(3))
                if _sym:
                    _dmax = 0.0
                    for _g in (features.get("holes") or []):
                        _cbd = float((_g.get("counterbore") or {}).get("diameter") or 0.0)
                        _dmax = max(_dmax, _cbd, float(_g.get("diameter") or 0.0))
                    _vwmin = None
                    for _vn in views:
                        _r = proj.get(_vn) or {}
                        _b2 = _r.get("bbox_2d")
                        if _b2:
                            _mm = min((float(_b2[2]) - float(_b2[0])),
                                      (float(_b2[3]) - float(_b2[1]))) * float(scale)
                            _vwmin = _mm if _vwmin is None else min(_vwmin, _mm)
                    if _vwmin and _vwmin > 0 and (_dmax * float(scale)) / _vwmin >= 0.2:
                        section_style = "half"
            except Exception:
                pass

    # ---- 装配：未暴露零件 → 新建剖视图（B—B）使其暴露 -------------------------
    # 装配模式此前只建一张固定的中心半剖 A—A；「未暴露零件要开剖视」这条规则没有接到
    # 装配分支上（装配跳过了零件图的局部剖窗口逻辑）。这里接上：
    #   现有视图（A—A 半剖 + 立面）里暴露面积比都 < 阈值的零件种 → 选过装配包围盒中心、
    #   穿过最多未暴露零件中心（轴线）的轴向剖切面 → 在与之垂直的视图方向上做全剖。
    #   新剖视命名 secB、标号 B（全剖），剖切符号画在能显示该剖切线的视图上。
    _asm_secB = None
    _asm_secB_meta = None
    if _asm_mode and extra_section is not None:
        try:
            _exp0_sc = None
            try:
                # 主视 A—A 是全剖（剖切面 y=center）：暴露比按剖切后的几何算
                if (extra_section is not None and isinstance(extra_sec_meta, dict)
                        and str(extra_sec_meta.get("view") or "") == "front"):
                    _sp0a = 0.0
                    if bbox and len(bbox) == 6:
                        _sp0a = max(float(bbox[3 + i]) - float(bbox[i]) for i in range(3))
                    _va0 = view_axis.get("front")
                    if _va0:
                        _exp0_sc = {"front": {
                            "eye": list(_va0[0]), "xr": list(_va0[1]),
                            "origin": list(extra_sec_meta.get("cut_origin") or [0.0, 0.0, 0.0]),
                            "span": _sp0a}}
            except Exception:
                _exp0_sc = None
            _exp0 = _asm_exposure(_asm_job, view_axis,
                                  [v for v in views if v in view_axis and v in proj], step,
                                  section_cuts=_exp0_sc)
            _by_name0 = {}
            for _ci0, _c0 in enumerate(_asm_job.get("components") or []):
                _nm0 = str((_c0 or {}).get("name") or "")
                if _nm0:
                    _by_name0.setdefault(_nm0, []).append(_ci0)
            _exp_min0 = float(getattr(RULES, "ASM_BALLOON_EXPOSURE_MIN", 0.6))
            _unexp = []
            for _nm0, _idxs0 in _by_name0.items():
                _best0 = 0.0
                for _vn0 in views:
                    _per0 = _exp0.get(_vn0) or []
                    for _ci0 in _idxs0:
                        if _ci0 < len(_per0) and _per0[_ci0]:
                            _best0 = max(_best0, float(_per0[_ci0].get("ratio") or 0.0))
                if _best0 < _exp_min0:
                    _unexp.append((_nm0, _idxs0))
            if _unexp and bbox and len(bbox) == 6:
                _cc0 = [0.5 * (float(bbox[i]) + float(bbox[3 + i])) for i in range(3)]
                _pick0 = None
                for _k0 in range(3):
                    _hit0 = 0
                    _tot0 = 0
                    for _nm0, _idxs0 in _unexp:
                        for _ci0 in _idxs0:
                            _cb0 = ((_asm_job.get("components") or [])[_ci0] or {}).get("bbox")
                            if isinstance(_cb0, (list, tuple)) and len(_cb0) == 6:
                                _tot0 += 1
                                _mid0 = 0.5 * (float(_cb0[_k0]) + float(_cb0[3 + _k0]))
                                _spn0 = float(_cb0[3 + _k0]) - float(_cb0[_k0])
                                if abs(_mid0 - _cc0[_k0]) <= max(2.0, 0.08 * _spn0):
                                    _hit0 += 1
                    if _hit0 > 0 and (_pick0 is None or _hit0 > _pick0[1]):
                        _pick0 = (_k0, _hit0, _tot0)
                if _pick0 is not None:
                    _k0 = _pick0[0]
                    _tgt0 = None
                    for _vn0 in views:
                        if _vn0 == (extra_sec_meta or {}).get("view"):
                            continue      # 主视 A—A 已经是全剖，不能再被 B—B 覆盖
                        _ev0 = view_axis.get(_vn0, ([0.0, 0.0, 0.0],))[0]
                        if abs(abs(float(_ev0[_k0])) - 1.0) < 1e-6:
                            _tgt0 = _vn0
                            break
                    if _tgt0 is not None:
                        _ey0 = list(view_axis[_tgt0][0])
                        _ex0 = list(view_axis[_tgt0][1])
                        _cut0 = list(_cc0)
                        _sb0 = None
                        try:
                            _szz0 = os.path.getsize(step) if os.path.exists(step) else 0
                        except Exception:
                            _szz0 = 0
                        # 与 A—A 同一性能门槛：大装配（STEP>6MB）布尔剖切太慢 → 不建 B—B
                        if _szz0 and _szz0 <= 16 * 1024 * 1024:
                            try:
                                _sb0 = srp.project_section_hlr(shape, eye_dir=_ey0, x_right_dir=_ex0,
                                                               cut_origin=_cut0, summary=summary)
                            except Exception:
                                _sb0 = None
                        if _sb0 and _sb0.get("bbox_2d") and (_sb0.get("layers") or {}).get("OUTLINE"):
                            # 剖切符号：画在与视线轴垂直、能看到这条剖切线的视图上；箭头 = 视线方向
                            _symB = None
                            try:
                                _sigh = [-float(x) for x in _ey0]
                                for _vn0 in list(views):
                                    if _vn0 == _tgt0:
                                        continue
                                    try:
                                        _u0x, _u0s, _v0x, _v0s = _view_uv_map(view_axis, _vn0)
                                    except Exception:
                                        continue
                                    if _k0 == _u0x:
                                        _val0 = round(_cc0[_k0] * _u0s, 2)
                                        _sgn0 = float(_sigh[_u0x]) * _u0s
                                        _symB = {"view": _vn0, "axis": "u", "value": _val0,
                                                 "arrow_side": "right" if _sgn0 > 0 else "left"}
                                        break
                                    if _k0 == _v0x:
                                        _val0 = round(_cc0[_k0] * _v0s, 2)
                                        _sgn0 = float(_sigh[_v0x]) * _v0s
                                        _symB = {"view": _vn0, "axis": "v", "value": _val0,
                                                 "arrow_side": "up" if _sgn0 > 0 else "down"}
                                        break
                            except Exception:
                                _symB = None
                            view_axis["secB"] = (tuple(_ey0), tuple(_ex0))
                            proj["secB"] = _sb0
                            views.append("secB")
                            _asm_secB = _sb0
                            _asm_secB_meta = {"view": "secB", "cut_origin": _cut0, "label": "B",
                                              "symbol": _symB, "auto": False, "assembly": True,
                                              "label_gap": 8.0}
        except Exception:
            pass

    # ---- 长零件断裂画法（GB/T 4458.1-2002）：细长且中间规律重复 → 只画两端，省略中间 ----
    _brk = {}
    if not _asm_mode:
        try:
            _brk = _apply_break_depiction(proj, views, view_axis, bbox)
        except Exception:
            _brk = {}
    # ---- 装配模式：按实际 front/top 投影 bbox 重选比例 -------------------------
    # kit_adapt.resolve_layout 是按普通零件的特征视图组选的比例；装配改用 front+top 两
    # 视图后，原比例常常偏小（A0 上只见 1:8、大半张空白）。这里用真实投影尺寸在给定
    # 图幅里从大到小试，取能放进可用区、且不压标题栏/明细栏的最大比例。
    _user_scale = None
    try:
        if isinstance(job.get("rules"), dict):
            _user_scale = job["rules"].get("scale")
    except Exception:
        _user_scale = None
    _user_size = None
    try:
        if isinstance(job.get("rules"), dict):
            _user_size = job["rules"].get("size")
    except Exception:
        _user_size = None
    # 装配（无显式比例）→ 按 proj 实际尺寸重选比例；零件图若调用方显式指定图幅（A2/A3/A4H）→ 同样按该图幅
    # 重新选比例（kit_adapt.resolve_layout 是图幅+比例一起选；强改图幅后原比例可能放不下 → 视图出框）。
    if not _user_scale and (_asm_mode or _user_size):
        try:
            import kit_adapt as _KAD
            _sw0, _sh0 = _KAD._sheet_wh(str(size).upper())
            _vsel = [v for v in views if v in proj and proj[v].get("bbox_2d") is not None]
            if _vsel:
                if _asm_mode:
                    _gap0 = min(float(gap), 16.0)
                else:
                    # 零件图：用户指定了图幅（A2/A3/A4H）时，视图间距按该图幅的规则重算
                    # （原 gap 是按 kit_adapt 自动选的大图幅算的，常偏大 → 比例被压得很小）
                    _gap0 = float(RULES.view_gap(_sw0))
                    gap = _gap0
                _bom_n = len({str((_c or {}).get("name") or "")
                              for _c in (_asm_job.get("components") or []) if str((_c or {}).get("name") or "")})
                if _bom_n:
                    _bom_box0 = (_sw0 - 10.0 - 180.0, 20.0, _sw0 - 10.0,
                                 61.0 + 4.0 + 6.8 + 6.8 + _bom_n * 5.8 + 4.0)
                elif not _asm_mode:
                    # 零件图：孔组明细表贴标题栏上方 → 布局时也要避开它（上边加尺寸走廊余量，标注也避开表）
                    _tabn = len(features.get("holes") or [])
                    if _tabn:
                        _ty1b = RULES.title_block_box(_sw0, _sh0)[3]
                        _bom_box0 = (_sw0 - 10.0 - 180.0, _ty1b, _sw0 - 10.0,
                                     _ty1b + 6.8 + 6.8 + _tabn * 5.8 + float(corridor) * 1.7)
                    else:
                        _bom_box0 = None
                else:
                    _bom_box0 = None
                for _sc in RULES.scale_ladder(1.0):
                    _szs = {v: ((proj[v]["bbox_2d"][2] - proj[v]["bbox_2d"][0]) * _sc,
                                (proj[v]["bbox_2d"][3] - proj[v]["bbox_2d"][1]) * _sc) for v in _vsel}
                    if len(_vsel) == 2 and _sw0 > _sh0:
                        _v0, _v1 = _vsel[0], _vsel[1]
                        _rel0 = {_v0: (0.0, 0.0), _v1: (_szs[_v0][0] + _gap0, 0.0)}
                        _bw0 = _szs[_v0][0] + _gap0 + _szs[_v1][0]
                        _bh0 = max(_szs[_v0][1], _szs[_v1][1])
                    else:
                        _rel0, _bw0, _bh0 = RULES.layout_block(_vsel, _szs, _gap0)
                    _abs0 = RULES.place_block(_sw0, _sh0, _bw0, _bh0, _rel0, _gap0,
                                              bom_top=(_bom_box0[3] if _bom_box0 is not None else None))
                    _xlo0, _ylo0, _xhi0, _yhi0 = RULES.usable_area(_sw0, _sh0)
                    _tb0 = RULES.title_block_box(_sw0, _sh0)
                    _ok0 = True
                    _bx00 = _by00 = 1e9
                    _bx01 = _by01 = -1e9
                    for _vn0, (_ox0, _oy0) in _abs0.items():
                        _w0, _h0 = _szs[_vn0]
                        _bx00 = min(_bx00, _ox0)
                        _by00 = min(_by00, _oy0)
                        _bx01 = max(_bx01, _ox0 + _w0)
                        _by01 = max(_by01, _oy0 + _h0)
                        if (_ox0 < _xlo0 - 1e-6 or _oy0 < _ylo0 - 1e-6
                                or _ox0 + _w0 > _xhi0 + 1e-6 or _oy0 + _h0 > _yhi0 + 1e-6):
                            _ok0 = False
                            break
                        if (_ox0 < _tb0[2] + 6.0 and _ox0 + _w0 > _tb0[0] - 6.0
                                and _oy0 < _tb0[3] + 6.0 and _oy0 + _h0 > _tb0[1] - 6.0):
                            _ok0 = False
                            break
                    if _ok0 and _bom_box0 is not None:
                        if (_bx00 < _bom_box0[2] + 4.0 and _bx01 > _bom_box0[0] - 4.0
                                and _by00 < _bom_box0[3] + 4.0 and _by01 > _bom_box0[1] - 4.0):
                            _ok0 = False
                    if _ok0:
                        scale = _sc
                        break
        except Exception:
            pass

    # ---- 断裂画法：中间固定留空 8mm（纸面）→ 两条波浪线 ----
    if _brk:
        try:
            import kit_adapt as _KAD
            _swB, _shB = _KAD._sheet_wh(str(size).upper())
            _btB = None
            if _asm_mode:
                _bnB = len({str((_c or {}).get("name") or "")
                            for _c in (_asm_job.get("components") or [])
                            if str((_c or {}).get("name") or "")})
                if _bnB:
                    _btB = 61.0 + 4.0 + 6.8 + 6.8 + _bnB * 5.8 + 4.0
            else:
                _tnB = len(features.get("holes") or [])
                if _tnB:
                    _btB = RULES.title_block_box(_swB, _shB)[3] + 6.8 + 6.8 + _tnB * 5.8
            for _itB in range(6):
                _totB = 8.0 / float(scale)
                _haveB = 0.0
                for _bB in _brk.values():
                    _haveB = max(_haveB, float(_bB.get("gap_total") or 0.0))
                if _totB - _haveB > 1e-6:
                    for _bn2 in list(_brk.keys()):
                        _break_add_gap(proj, _brk, _bn2, _totB - _haveB)
                if _check_block_fit(proj, views, scale, size, gap, bom_top=_btB):
                    break
                _lower = [s2 for s2 in RULES.scale_ladder(1.0) if s2 < float(scale) - 1e-9]
                if not _lower:
                    break
                scale = _lower[0]
        except Exception:
            pass

    # ---- 微小结构 → 自动局部放大（按视图比例判定） --------------------------
    details = []
    if isinstance(rules.get("detail_views"), list):
        details = [dict(d) for d in rules["detail_views"]]
    elif isinstance(rules.get("detail_view"), dict):
        details = [dict(rules["detail_view"])]
    elif rules.get("auto_details", True):
        _dtgt = None
        _dcut = None
        if extra_section is not None and isinstance(extra_sec_meta, dict):
            _dtgt = extra_sec_meta.get("view") or "left"
            _dcut = _section_cut(view_axis, _dtgt, extra_sec_meta)
        elif section is not None and isinstance(section_info, dict):
            _dtgt = "front"
            _dcut = _section_cut(view_axis, "front", section_info)
        elif slots:
            # 没有剖视：取能看到槽截面的视图（sight == 槽走向轴）
            for _nm in views:
                _ax = view_axis.get(_nm)
                if _ax is not None:
                    _s = RULES.dominant_axis(_ax[0])
                    if _s is not None and _s in (features.get("slot_dirs") or []):
                        _dtgt = _nm
                        break
        if _dtgt is not None:
            try:
                # 半剖/局部剖的视图里同时有外形与剖面：不做剖切过滤（外形特征 + 剖后暴露特征都参与）
                _dcut_eff = _dcut if section_style == "full" else None
                details = _auto_details(features, surfaces, view_axis, _dtgt, scale,
                                        cut=_dcut_eff, view_bbox=proj[_dtgt].get("bbox_2d"),
                                        bbox=bbox)
            except Exception:
                details = []
    if _asm_mode:
        try:
            _dtv = "front" if "front" in proj else (views[0] if views else None)
            details = _asm_details(_asm_job, view_axis, _dtv, proj, scale) if _dtv else []
        except Exception:
            details = []
    has_slot_detail = any(("slot" in (d.get("kinds") or [])) or d.get("key") == "slot"
                          for d in details)
    has_bottom_detail = any(("step" in (d.get("kinds") or [])) or d.get("key") == "bottom"
                            for d in details)

    # ---- 覆盖：半剖主视图 / 局部剖窗口（full、half、local 都带；局部剖优先非剖视图）----
    overrides = {}
    _sec_views = set()
    _sec_meta_all = None
    if section is not None and isinstance(section_info, dict):
        _sec_views.add("front")
        _sec_meta_all = {"view": "front", "cut_origin": section_info.get("cut_origin")}
    if extra_section is not None and isinstance(extra_sec_meta, dict):
        _sec_views.add(extra_sec_meta.get("view") or "left")
        _sec_meta_all = extra_sec_meta
    _sec_mv = (_sec_meta_all or {}).get("view") or "front"
    # 1) 局部剖窗口：优先非剖视图；有剖视时对已表达孔/槽做判定；无剖视时只给小特征开
    _local_views = [] if _asm_mode else [v for v in views if v not in _sec_views and v in view_axis and v in proj]
    if not _local_views and section_style == "local" and not _asm_mode:
        _local_views = [v for v in _sec_views if v in view_axis and v in proj]
    for _vn in _local_views:
        try:
            _ov = _section_style_override(
                shape, srp, summary, view_axis, _vn, proj, proj[_vn],
                features, scale, "local",
                base_hlr=(proj[_vn] if _vn not in _sec_views else None),
                views=views, section_meta=(_sec_meta_all or None),
                sec_meta_view=(_sec_mv if _sec_meta_all else None))
        except Exception:
            _ov = None
        if _ov is not None:
            overrides[_vn] = _ov
            break
    # 2) 半剖主视图覆盖（目标视图上）
    if (section_style == "half" and extra_section is not None
            and isinstance(extra_sec_meta, dict)):
        _stgt = extra_sec_meta.get("view") or "left"
        try:
            _ov = _section_style_override(shape, srp, summary, view_axis, _stgt, proj,
                                          extra_section, features, scale, "half",
                                          base_hlr=(_asm_front_orig
                                                    if (_asm_mode and _stgt == "front") else None),
                                          views=views, section_meta=extra_sec_meta)
        except Exception:
            _ov = None
        if _ov is not None:
            overrides[_stgt] = _ov

    # ---- 零件图主剖视（section base，非 half/local override 的视图）的螺纹简化画法 ----
    if (not _asm_mode) and section is not None and "front" not in overrides:
        try:
            _sco = (section.get("cut_origin_mm")
                    or (section_info.get("cut_origin") if isinstance(section_info, dict) else None)
                    or [0.0, 0.0, 0.0])
            _sl2, _sh2 = _simplify_section_threads(
                section.get("layers"), section.get("hatch_loops"), features, view_axis, "front", _sco,
                hatch_full=bool(section.get("hatch_full")),
                cylinders=(summary_for_rules.get("cylinders") or None))
            section["layers"] = _sl2
            section["hatch_loops"] = _sh2
        except Exception:
            pass

    # ---- 第一角网格布局（块内坐标 → 图纸绝对坐标）-----------------------------
    if _asm_mode:
        gap = min(float(gap), 16.0)          # 装配视图间距收紧到 16mm（≥GB 最小间距），把比例做大
    sizes = {name: ((proj[name]["bbox_2d"][2] - proj[name]["bbox_2d"][0]) * scale,
                    (proj[name]["bbox_2d"][3] - proj[name]["bbox_2d"][1]) * scale)
             for name in views if proj[name].get("bbox_2d") is not None}
    views = [v for v in views if v in sizes]
    sheet = GBDrawingSheet(size, gb_strict_margin=True, view_scale=scale)
    if len(views) == 2 and sheet.width > sheet.height:
        # 横板图纸两视图 → 横向排布（左右并排，间隙 gap）
        _v0, _v1 = views[0], views[1]
        _w0, _h0 = sizes[_v0]
        _w1, _h1 = sizes[_v1]
        rel = {_v0: (0.0, 0.0), _v1: (_w0 + gap, 0.0)}
        bw, bh = _w0 + gap + _w1, max(_h0, _h1)
    else:
        rel, bw, bh = RULES.layout_block(views, sizes, gap)
    _bom_top = None
    if _asm_mode:
        try:
            _bn = len({str((_c or {}).get("name") or "")
                       for _c in (_asm_job.get("components") or [])
                       if str((_c or {}).get("name") or "")})
            if _bn:
                _bom_top = 61.0 + 4.0 + 6.8 + 6.8 + _bn * 5.8 + 4.0
        except Exception:
            _bom_top = None
    else:
        try:
            _tabn2 = len(features.get("holes") or [])
            if _tabn2:
                _ty12 = RULES.title_block_box(sheet.width, sheet.height)[3]
                _bom_top = _ty12 + 6.8 + 6.8 + _tabn2 * 5.8 + float(corridor) * 1.7
        except Exception:
            _bom_top = None
    abs_origins = RULES.place_block(sheet.width, sheet.height, bw, bh, rel, gap,
                                    bom_top=_bom_top)
    cols = len({round(origin[0], 6) for origin in abs_origins.values()})

    # ---- 剖视图的螺纹画法（内/外螺纹）：清螺旋面乱线 + 牙顶粗/牙底细线 + 终止线 --------
    def _sec_list_names(lst):
        return tuple(x[0] for x in (lst or []))

    try:
        _sec_list = []
        if section is not None and section.get("bbox_2d") is not None and "front" in abs_origins:
            _cut = (section.get("cut_origin_mm")
                    or (section_info.get("cut_origin") if isinstance(section_info, dict) else None)
                    or [0.0, 0.0, 0.0])
            _sec_list.append(("front", _cut, section))
        if (extra_section is not None and isinstance(extra_sec_meta, dict)
                and extra_section.get("bbox_2d") is not None):
            _svn = extra_sec_meta.get("view") or "left"
            _cut = (extra_section.get("cut_origin_mm")
                    or (extra_sec_meta.get("cut_origin") or [0.0, 0.0, 0.0]))
            _sec_list.append((_svn, _cut, extra_section))
        _sth_items = []
        for _g in (features.get("holes") or []):
            if not _g.get("thread"):
                continue
            _t = _g["thread"]
            try:
                _ha = int(_g.get("axis"))
                _segs = _g.get("segments") or []
                _tlo = min(float(sg["t0"]) for sg in _segs)
                _thi = max(float(sg["t1"]) for sg in _segs)
            except Exception:
                continue
            # 螺纹轴向区间 = 孔段区间里长度≈NX螺纹包围盒轴向长度的那些（内部螺纹可能两端各一段）
            _segi = sorted((float(sg["t0"]), float(sg["t1"])) for sg in _segs
                           if sg.get("t0") is not None and sg.get("t1") is not None)
            _mrg = []
            for _si in _segi:
                if _mrg and _si[0] <= _mrg[-1][1] + 0.2:
                    _mrg[-1] = (_mrg[-1][0], max(_mrg[-1][1], _si[1]))
                else:
                    _mrg.append(_si)
            _tbx = _t.get("bbox")
            _nl = None
            if isinstance(_tbx, (list, tuple)) and len(_tbx) == 6:
                try:
                    _nl = abs(float(_tbx[3 + _ha]) - float(_tbx[_ha]))
                except Exception:
                    _nl = None
            for _pos in (_g.get("positions") or []):
                _p0 = [float(x) for x in _pos]
                _ivs = []
                # 先按「段直径 ≈ 螺纹大径」选段（同轴多段时长度相近的段可能属于另一处螺纹或光孔）
                _majv = float(_t.get("major") or _g.get("diameter") or 0.0)
                try:
                    _ds = []
                    for _sg in _segs:
                        _sd = float(_sg.get("d") or 0.0)
                        if abs(_sd - _majv) <= max(0.3, 0.03 * _majv):
                            _ds.append((min(float(_sg["t0"]), float(_sg["t1"])),
                                        max(float(_sg["t0"]), float(_sg["t1"]))))
                    if _ds:
                        _ivs = [(float(_p0[_ha]) + a, float(_p0[_ha]) + b) for a, b in _ds]
                except Exception:
                    _ivs = []
                if not _ivs and _nl and _nl > 0.5:
                    _ivs = [(float(_p0[_ha]) + a, float(_p0[_ha]) + b) for a, b in _mrg
                            if abs((b - a) - _nl) <= max(0.6, 0.06 * _nl)]
                if not _ivs:
                    _ivs = [(float(_p0[_ha]) + _tlo, float(_p0[_ha]) + _thi)]
                for _iv in _ivs:
                    _sth_items.append({"axis": _ha, "ext": False,
                                       "maj": float(_t.get("major") or _g.get("diameter") or 0.0),
                                       "min": float(_t.get("minor") or _g.get("diameter") or 0.0),
                                       "a0": _iv[0], "a1": _iv[1], "pos": _p0})
        for _t in (features.get("threads_external") or []):
            try:
                _ha = int(_t.get("axis"))
                _ar = _t.get("axial_range") or []
                _p0 = [float(x) for x in (_t.get("pos") or [0.0, 0.0, 0.0])]
                if len(_ar) != 2:
                    continue
            except Exception:
                continue
            _a0e, _a1e = sorted((float(_ar[0]), float(_ar[1])))
            # 外螺纹轴向区间：Thread 特征 bbox 轴向跨度≈特征长度时优先 bbox
            # （NX 的 axial_range 有时和几何不同坐标系，例如阀体 M16: axial_range [0.5,12]）
            try:
                _tre = float(_t.get("length") or 0.0)
            except Exception:
                _tre = 0.0
            _tbxe = _t.get("bbox")
            if (isinstance(_tbxe, (list, tuple)) and len(_tbxe) == 6 and _tre > 0.5):
                try:
                    _bx0e, _bx1e = float(_tbxe[_ha]), float(_tbxe[3 + _ha])
                    if abs(abs(_bx1e - _bx0e) - _tre) <= max(0.8, 0.12 * _tre):
                        _a0e, _a1e = sorted((_bx0e, _bx1e))
                except Exception:
                    pass
            _sth_items.append({"axis": _ha, "ext": True, "maj": float(_t.get("major") or 0.0),
                               "min": float(_t.get("minor") or 0.0),
                               "a0": _a0e, "a1": _a1e, "pos": _p0})
        _zb2_cache = {}
        _mshs2 = None
        _apply = [(v, c, sv, True) for v, c, sv in _sec_list]
        for _vn in views:
            if _vn in _sec_list_names(_sec_list):
                continue
            if _vn in abs_origins and proj.get(_vn, {}).get("bbox_2d") is not None:
                _apply.append((_vn, None, proj[_vn], False))
        for _vn, _cut, _sv, _is_sec in _apply:
            _axv = view_axis.get(_vn)
            if _vn in overrides:
                continue            # 该视图由 override 图层绘制（半剖/局部剖），螺纹简化在 override 里做
            if _axv is None or _vn not in abs_origins or _vn not in proj:
                continue
            try:
                _u_ax, _u_sg, _v_ax, _v_sg = _view_uv_map(view_axis, _vn)
            except Exception:
                continue
            _kax = RULES.dominant_axis(_axv[0])
            _zbv2 = None
            if not _is_sec:
                try:
                    if _vn not in _zb2_cache:
                        if _mshs2 is None:
                            _mshs2 = []
                            for (_n3, _s3) in _xcaf_components(step):
                                if _s3 is None:
                                    continue
                                try:
                                    _mshs2.append(_mesh_tri_np(_s3, 1.5))
                                except Exception:
                                    pass
                        _spn3 = 0.0
                        if bbox and len(bbox) == 6:
                            _spn3 = max(float(bbox[3 + i]) - float(bbox[i]) for i in range(3))
                        _hz3 = max(0.8, _spn3 / 1800.0) if _spn3 > 0 else 1.0
                        _zb2_cache[_vn] = _view_zbuf(_mshs2, _axv[0], _axv[1], h=_hz3)
                    _zbv2 = _zb2_cache.get(_vn)
                except Exception:
                    _zbv2 = None
            _kv = None
            if _is_sec:
                if _kax is None or not _cut or len(_cut) < 3:
                    continue
                _kv = float(_cut[_kax])
            _tb = _sv.get("bbox_2d")
            _to = abs_origins[_vn]
            _ent = (_sv.get("layers") or {}).get("OUTLINE")
            if not _ent:
                continue
            for _it in _sth_items:
                _ha = _it["axis"]
                if (_kax is not None and _ha == _kax) or _it["maj"] <= 0:
                    continue
                if _is_sec:
                    if abs(_it["pos"][_kax] - _kv) > 0.5 * _it["maj"] + 0.5:
                        continue
                elif not _it["ext"]:
                    continue
                _bxo = [x for x in (_u_ax, _v_ax) if x != _ha]
                if not _bxo:
                    continue
                _bx = _bxo[0]
                _maj = _it["maj"]
                _min = _it["min"] if _it["min"] > 0 else _maj * 0.85
                _half = 0.5 * _maj + 0.6
                _cb = _it["pos"][_bx]
                _rin = 0.0
                if _it["ext"]:
                    # 外螺纹所在轴上的内孔半径（终止线/牙线只画在材料带里，不穿内孔）
                    for _hg in (features.get("holes") or []):
                        if _hg.get("axis") != _ha:
                            continue
                        try:
                            _d0 = float(_hg.get("diameter") or 0.0) * 0.5
                        except Exception:
                            continue
                        if _d0 <= 0 or _d0 >= 0.5 * _maj:
                            continue
                        _p_ok = False
                        for _hp in (_hg.get("positions") or []):
                            if abs(float(_hp[_bx]) - _cb) <= 2.0:
                                _p_ok = True
                        if _p_ok:
                            _rin = max(_rin, _d0)

                def _spt(av, bv, _ha=_ha, _bx=_bx):
                    p = [0.0, 0.0, 0.0]
                    p[_ha] = av
                    p[_bx] = bv
                    return (p[_u_ax] * _u_sg, p[_v_ax] * _v_sg)

                _a0, _a1 = sorted((_it["a0"], _it["a1"]))
                if not _is_sec and _zbv2 is not None:
                    # 非剖视视图：被别的零件挡住的（不可见）外螺纹不画螺纹简化线
                    try:
                        _ax3 = [0.0, 0.0, 0.0]
                        _ax3[_ha] = 1.0
                        _ee1 = [0.0, 0.0, 0.0]
                        _ee1[_bx] = 1.0
                        _o3 = 3 - _ha - _bx
                        _n3vis = 0
                        for _st3 in (0.25, 0.5, 0.75):
                            _av3 = _a0 + (_a1 - _a0) * _st3
                            for _t8 in range(8):
                                _an3 = _t8 * math.pi / 4.0
                                _q3 = [float(v) for v in _it["pos"]]
                                _q3[_ha] = _av3
                                _q3[_bx] = _cb + 0.5 * _maj * math.cos(_an3)
                                _q3[_o3] = float(_it["pos"][_o3]) + 0.5 * _maj * math.sin(_an3)
                                if _zbuf_point_visible(_zbv2, _q3, tol=2.0):
                                    _n3vis += 1
                        if _n3vis < 2:
                            continue
                    except Exception:
                        pass
                _corners = [_spt(_a0, _cb - _half), _spt(_a0, _cb + _half),
                            _spt(_a1, _cb - _half), _spt(_a1, _cb + _half)]
                _cu = [q[0] for q in _corners]
                _cv = [q[1] for q in _corners]
                _rect = (min(_cu), min(_cv), max(_cu), max(_cv))

                def _inside2(q, r=_rect, m=0.3):
                    return r[0] - m <= q[0] <= r[2] + m and r[1] - m <= q[1] <= r[3] + m

                for _lk in ("OUTLINE", "HIDDEN"):
                    _ent_k = (_sv.get("layers") or {}).get(_lk)
                    if not _ent_k:
                        continue
                    _keep = []
                    for _e in _ent_k:
                        _et = _e.get("type")
                        _rm = False
                        if _et in ("CIRCLE", "ARC"):
                            _c = _e.get("center") or (0.0, 0.0)
                            if _inside2(_c) and float(_e.get("radius") or 0.0) <= _half + 0.8:
                                _rm = True
                        elif _et in ("LINE", "POLYLINE"):
                            _pts = ([_e.get("p1"), _e.get("p2")] if _et == "LINE"
                                    else list(_e.get("points") or []))
                            if _pts and all(_inside2(q) for q in _pts):
                                _rm = True
                        if not _rm:
                            _keep.append(_e)
                    _ent_k[:] = _keep
                for _sgn in (-1.0, 1.0):
                    _ba = _cb + _sgn * 0.5 * _maj
                    _bb = _cb + _sgn * 0.5 * _min
                    _k_major = "visible" if _it["ext"] else "thin"
                    _k_minor = "thin" if _it["ext"] else "visible"
                    _qa, _qb = _spt(_a0, _ba), _spt(_a1, _ba)
                    sheet.draw_line(place_pt(_qa, _to, _tb, scale),
                                    place_pt(_qb, _to, _tb, scale), kind=_k_major, zorder=6)
                    _qc, _qd = _spt(_a0, _bb), _spt(_a1, _bb)
                    sheet.draw_line(place_pt(_qc, _to, _tb, scale),
                                    place_pt(_qd, _to, _tb, scale), kind=_k_minor, zorder=6)
                for _ae in (_a0, _a1):
                    if _it["ext"] and _rin > 0.1:
                        for _sgn in (-1.0, 1.0):
                            _p1 = _spt(_ae, _cb + _sgn * _rin)
                            _p2 = _spt(_ae, _cb + _sgn * 0.5 * _maj)
                            sheet.draw_line(place_pt(_p1, _to, _tb, scale),
                                            place_pt(_p2, _to, _tb, scale),
                                            kind="visible", zorder=6)
                    else:
                        _p1, _p2 = _spt(_ae, _cb - 0.5 * _maj), _spt(_ae, _cb + 0.5 * _maj)
                        sheet.draw_line(place_pt(_p1, _to, _tb, scale),
                                        place_pt(_p2, _to, _tb, scale), kind="visible", zorder=6)
    except Exception as _te:
        import sys as _sys
        _sys.stderr.write("THREADBLOCK ERR: %r\n" % (_te,))

    if section is not None and section.get("bbox_2d") is not None:
        fb = section["bbox_2d"]
        f_origin = abs_origins["front"]
        try:
            loops = [[place_pt(p, f_origin, fb, scale) for p in lp]
                     for lp in (section.get("hatch_loops") or [])]
            if loops:
                sheet.draw_hatch_loops(loops, spacing=2.5, angle_deg=45.0)
        except Exception:
            pass

    # 试验剖视（规则 section_view）：剖面线
    if extra_section is not None and extra_sec_meta is not None:
        _tgt = extra_sec_meta.get("view") or "left"
        if _tgt not in overrides:
            _sb = extra_section["bbox_2d"]
            _so = abs_origins[_tgt]
            try:
                loops = [[place_pt(p, _so, _sb, scale) for p in lp]
                         for lp in (extra_section.get("hatch_loops") or [])]
                if loops:
                    sheet.draw_hatch_loops(loops, spacing=2.5, angle_deg=45.0)
            except Exception:
                pass

    # 未暴露零件的新剖视（B—B）：剖面线
    if _asm_secB is not None and _asm_secB_meta is not None:
        _tgtB = _asm_secB_meta.get("view") or "secB"
        if _tgtB in abs_origins and _tgtB not in overrides:
            _sbB = proj[_tgtB]["bbox_2d"]
            _soB = abs_origins[_tgtB]
            try:
                loops = [[place_pt(p, _soB, _sbB, scale) for p in lp]
                         for lp in (_asm_secB.get("hatch_loops") or [])]
                if loops:
                    sheet.draw_hatch_loops(loops, spacing=2.5, angle_deg=45.0)
            except Exception:
                pass

    for name in views:
        r = proj[name]
        bb = r["bbox_2d"]
        origin = abs_origins[name]
        _ov = overrides.get(name)
        if _ov is not None:
            try:
                _hl = [[place_pt(p, origin, bb, scale) for p in lp]
                       for lp in (_ov.get("hatch") or [])]
                if _hl:
                    sheet.draw_hatch_loops(_hl, spacing=2.5, angle_deg=45.0)
            except Exception:
                pass
            draw_layer_entities(sheet, _ov.get("layers") or {}, origin, bb, scale)
            # 半剖对称中心线 / 局部剖波浪线边界
            try:
                if _ov.get("center_u") is not None:
                    _cu = float(_ov["center_u"])
                    sheet.draw_line(place_pt((_cu, bb[1]), origin, bb, scale),
                                    place_pt((_cu, bb[3]), origin, bb, scale),
                                    kind="center", lw_mm=0.25, zorder=7)
                if _ov.get("center_v") is not None:
                    _cvv = float(_ov["center_v"])
                    sheet.draw_line(place_pt((bb[0], _cvv), origin, bb, scale),
                                    place_pt((bb[2], _cvv), origin, bb, scale),
                                    kind="center", lw_mm=0.25, zorder=7)
                for _wr in (_ov.get("windows") or []):
                    for (_ccx, _ccy, _rr, _a0, _a1) in _wavy_arcs_rect(
                            _wr, 1.1 / float(scale), 4.0 / float(scale), outer=bb):
                        sheet.draw_arc(place_pt((_ccx, _ccy), origin, bb, scale),
                                       _rr * float(scale), _a0, _a1,
                                       kind="thin", zorder=8)
            except Exception:
                pass
        else:
            draw_layer_entities(sheet, r["layers"], origin, bb, scale)

    # ---- 断裂画法：交界处画波浪线 ----
    if _brk:
        for _bn, _bi in _brk.items():
            try:
                if _bn not in abs_origins or _bn not in proj:
                    continue
                _bb = proj[_bn]["bbox_2d"]; _oo = abs_origins[_bn]
                _la = _bi.get("axis")
                if _la == "u":
                    _t0, _t1 = _bb[1], _bb[3]
                else:
                    _t0, _t1 = _bb[0], _bb[2]
                _cuts = [float(_bi.get("cut"))]
                if _bi.get("cut2") is not None:
                    _cuts.append(float(_bi["cut2"]))
                for _cc in _cuts:
                    _pts = []
                    for _k in range(33):
                        _f = _k / 32.0
                        _tt = _t0 + (_t1 - _t0) * _f
                        _off = 0.9 * math.sin(_f * 2.0 * 2.0 * math.pi)
                        _p = ([_cc + _off, _tt] if _la == "u" else [_tt, _cc + _off])
                        _pts.append(place_pt(_p, _oo, _bb, float(scale)))
                    sheet.draw_polyline(_pts, kind="thin", lw_mm=0.35, zorder=7)
            except Exception:
                pass

    # ---- 试验剖视的剖切符号 + 视图名（A—A）----------------------------------
    if extra_section is not None and extra_sec_meta is not None:
        _tgt = extra_sec_meta.get("view") or "left"
        _lbl = str(extra_sec_meta.get("label") or "A")
        _sym = extra_sec_meta.get("symbol")
        if isinstance(_sym, dict) and _sym.get("view") in proj:
            _vb = proj[_sym["view"]]["bbox_2d"]
            _vo = abs_origins[_sym["view"]]
            _v = float(_sym.get("value"))
            _axis = _sym.get("axis") or "x"
            if _axis in ("x", "u"):
                _a = (_v, _vb[1])
                _b = (_v, _vb[3])
            else:
                _a = (_vb[0], _v)
                _b = (_vb[2], _v)
            try:
                sheet.add_section_cut(
                    place_pt(_a, _vo, _vb, scale), place_pt(_b, _vo, _vb, scale),
                    label=_lbl, arrow_side=_sym.get("arrow_side", "left"),
                    cut_len=8.0, arrow_len=10.0, draw_trace=True)
            except Exception:
                pass
        _sb2 = proj[_tgt]["bbox_2d"]
        _so2 = abs_origins[_tgt]
        try:
            sheet.add_view_label(
                (_so2[0] + (_sb2[2] - _sb2[0]) * scale * 0.5,
                 _so2[1] + (_sb2[3] - _sb2[1]) * scale + float(extra_sec_meta.get("label_gap") or 22.0)),
                "%s—%s" % (_lbl, _lbl), size_pt=12.0)
        except Exception:
            pass

    # ---- 新剖视（B—B）的剖切符号 + 视图名 ---------------------------------------
    if _asm_secB is not None and _asm_secB_meta is not None:
        _tgtB = _asm_secB_meta.get("view") or "secB"
        _lblB = str(_asm_secB_meta.get("label") or "B")
        _symB = _asm_secB_meta.get("symbol")
        if isinstance(_symB, dict) and _symB.get("view") in proj:
            _vbB = proj[_symB["view"]]["bbox_2d"]
            _voB = abs_origins[_symB["view"]]
            _vB = float(_symB.get("value"))
            _axB = _symB.get("axis") or "x"
            if _axB in ("x", "u"):
                _aB = (_vB, _vbB[1])
                _bB = (_vB, _vbB[3])
            else:
                _aB = (_vbB[0], _vB)
                _bB = (_vbB[2], _vB)
            try:
                sheet.add_section_cut(
                    place_pt(_aB, _voB, _vbB, scale), place_pt(_bB, _voB, _vbB, scale),
                    label=_lblB, arrow_side=_symB.get("arrow_side", "left"),
                    cut_len=8.0, arrow_len=10.0, draw_trace=True)
            except Exception:
                pass
        _sbB2 = proj[_tgtB]["bbox_2d"]
        _soB2 = abs_origins[_tgtB]
        try:
            sheet.add_view_label(
                (_soB2[0] + (_sbB2[2] - _sbB2[0]) * scale * 0.5,
                 _soB2[1] + (_sbB2[3] - _sbB2[1]) * scale + float(_asm_secB_meta.get("label_gap") or 22.0)),
                "%s—%s" % (_lblB, _lblB), size_pt=12.0)
        except Exception:
            pass

    # ---- 局部放大图（自动/显式）：裁剪源视图轮廓按倍数重绘 + 圈注 + 明细尺寸 ----
    if details:
        occ = []
        for _n in views:
            _bb = proj[_n]["bbox_2d"]
            _o = abs_origins[_n]
            _vx0 = _o[0]; _vy0 = _o[1]
            _vx1 = _o[0] + (_bb[2] - _bb[0]) * scale
            _vy1 = _o[1] + (_bb[3] - _bb[1]) * scale
            # 各视图周围的标注带（尺寸/引线/剖视名）也算占用
            _pl = _pr = _pb = _pt_ = 12.0
            if _n == "top":
                _pl, _pb, _pt_ = 34.0, 28.0, 38.0
            elif _n in ("left", "right", "end"):
                _pb, _pt_ = 30.0, 38.0
            occ.append((_vx0 - _pl, _vy0 - _pb, _vx1 + _pr, _vy1 + _pt_))
        try:
            occ.append(tuple(RULES.title_block_box(sheet.width, sheet.height)))
        except Exception:
            pass
        _nh = len(features.get("holes") or [])
        occ.append((sheet.width - 195.0, 55.0, sheet.width, 61.0 + 4.0 + 13.6 + _nh * 5.8 + 8.0))
        occ.append((sheet.width - 120.0, 255.0, sheet.width, 305.0))
        _align_x = None                      # 多张放大图竖向对齐（同一 x 中心线）
        # 多张自动放大图：先找一条共同竖列紧排（对齐 + 间距一致）；找不到再逐张自动放
        _pre_at = None
        if len(details) > 1 and not any(d.get("at") for d in details):
            try:
                _fdia0 = float(rules.get("detail_frame_dia")
                               or RULES.detail_frame_dia(sheet.width, sheet.height))
                _pre_at = RULES.place_detail_column(len(details), _fdia0, occ,
                                                    sheet.width, sheet.height)
            except Exception:
                _pre_at = None
        for _di, dv in enumerate(details):
            try:
                _src = dv.get("source") or "left"
                if _src not in proj or not dv.get("region"):
                    continue
                _sb = proj[_src]["bbox_2d"]
                _so = abs_origins[_src]
                _u0, _v0, _u1, _v1 = [float(t) for t in dv["region"]]
                _k_nom = float(dv.get("scale") or 2.0)  # 规则给的放大倍数
                # 统一圆形边框（细实线）：直径统一，内容按圆内径适配后的实际倍数绘制
                _fdia = float(rules.get("detail_frame_dia")
                              or RULES.detail_frame_dia(sheet.width, sheet.height))
                _bw = (_u1 - _u0) * _k_nom
                _bh = (_v1 - _v0) * _k_nom
                # 圆形边框适配要把尺寸堆叠占用也算进去（否则尺寸线/文字会伸出圆框）
                _nh = sum(1 for _d in (dv.get("dims") or [])
                          if (_d.get("orient") or "h") == "h")
                _nv = sum(1 for _d in (dv.get("dims") or [])
                          if (_d.get("orient") or "v") == "v")
                _eh = (4.0 + 6.0 * max(_nh - 1, 0) + 4.5) if _nh else 0.0
                _ev = (4.0 + 6.0 * max(_nv - 1, 0) + 4.5) if _nv else 0.0
                _stack_h = str(dv.get("stack_h") or "up")
                _stack_v = str(dv.get("stack_v") or "left")
                _ext_t = _eh if _stack_h == "up" else 0.0
                _ext_b = _eh if _stack_h == "down" else 0.0
                _ext_l = _ev if _stack_v == "left" else 0.0
                _ext_r = _ev if _stack_v == "right" else 0.0
                _k = _k_nom
                for _it in range(8):
                    _bw2 = (_u1 - _u0) * _k + _ext_l + _ext_r
                    _bh2 = (_v1 - _v0) * _k + _ext_t + _ext_b
                    _k_new = RULES.detail_frame_scale(_k, _bw2, _bh2, _fdia)
                    if abs(_k_new - _k) < 1e-4:
                        _k = _k_new
                        break
                    _k = _k_new
                _k_fit = _k / _k_nom
                dv["draw_scale"] = round(_k, 4)
                dv["frame_dia"] = round(_fdia, 2)
                _scale_txt = _scale_text(_k)
                dv["scale_text"] = _scale_txt
                _at = dv.get("at")
                if not _at and _pre_at is not None:
                    _at = [round(_pre_at[_di][0], 2), round(_pre_at[_di][1], 2)]
                    dv["at"] = _at
                if not _at:
                    _pos = RULES.place_detail_box(_fdia, _fdia, occ, sheet.width, sheet.height,
                                                  label_h=12.0, align_x=_align_x)
                    if _pos is None:
                        continue
                    _at = [round(_pos[0], 2), round(_pos[1], 2)]
                    dv["at"] = _at
                if _align_x is None:
                    _align_x = _at[0]
                occ.append((_at[0] - _fdia / 2.0, _at[1] - _fdia / 2.0,
                            _at[0] + _fdia / 2.0, _at[1] + _fdia / 2.0 + 12.0))
                try:
                    sheet.draw_circle((_at[0], _at[1]), _fdia / 2.0, kind="thin", zorder=5)
                except Exception:
                    pass
                _cx, _cy = (_u0 + _u1) * 0.5, (_v0 + _v1) * 0.5

                def _dp(u, v, _at=_at, _cx=_cx, _cy=_cy, _k=_k):
                    return (_at[0] + (u - _cx) * _k, _at[1] + (v - _cy) * _k)

                def _clip(p, q, _u0=_u0, _v0=_v0, _u1=_u1, _v1=_v1):
                    """Liang–Barsky 线段裁剪到 region 矩形。"""
                    x0, y0 = p; x1, y1 = q
                    dx, dy = x1 - x0, y1 - y0
                    t0, t1 = 0.0, 1.0
                    for _p, _q in ((-dx, x0 - _u0), (dx, _u1 - x0), (-dy, y0 - _v0), (dy, _v1 - y0)):
                        if abs(_p) < 1e-12:
                            if _q < 0:
                                return None
                        else:
                            _t = _q / _p
                            if _p < 0:
                                if _t > t1:
                                    return None
                                t0 = max(t0, _t)
                            else:
                                if _t < t0:
                                    return None
                                t1 = min(t1, _t)
                    if t0 > t1:
                        return None
                    return ((x0 + t0 * dx, y0 + t0 * dy), (x0 + t1 * dx, y0 + t1 * dy))

                _src_layers = ((overrides.get(_src) or {}).get("layers")
                               or proj[_src]["layers"])
                for _e in _src_layers.get("OUTLINE", []):
                    _t = _e.get("type")
                    try:
                        if _t == "LINE":
                            seg = _clip(_e["p1"], _e["p2"])
                            if seg:
                                sheet.draw_line(_dp(*seg[0]), _dp(*seg[1]), kind="visible")
                        elif _t == "POLYLINE":
                            pts = _e["points"]
                            for a, b in zip(pts, pts[1:]):
                                seg = _clip(a, b)
                                if seg:
                                    sheet.draw_line(_dp(*seg[0]), _dp(*seg[1]), kind="visible")
                        elif _t == "ARC":
                            c = _e["center"]; r = _e["radius"]
                            if (_u0 <= c[0] - r and c[0] + r <= _u1
                                    and _v0 <= c[1] - r and c[1] + r <= _v1):
                                sheet.draw_arc(_dp(*c), r * _k, _e["start_deg"], _e["end_deg"],
                                               kind="visible")
                        elif _t == "CIRCLE":
                            c = _e["center"]
                            _r_ = _e["radius"]
                            if (_u0 <= c[0] - _r_ and c[0] + _r_ <= _u1
                                    and _v0 <= c[1] - _r_ and c[1] + _r_ <= _v1):
                                sheet.draw_circle(_dp(*c), _r_ * _k, kind="visible")
                    except Exception:
                        continue

                # 放大图内的微小结构尺寸（原视图上不标）
                _rb0 = _dp(_u0, _v0)
                _rb1 = _dp(_u1, _v1)
                _rx0, _ry0 = min(_rb0[0], _rb1[0]), min(_rb0[1], _rb1[1])
                _rx1, _ry1 = max(_rb0[0], _rb1[0]), max(_rb0[1], _rb1[1])
                _sh = str(dv.get("stack_h") or "up")
                _sv = str(dv.get("stack_v") or "left")
                for _d in (dv.get("dims") or []):
                    try:
                        _pa = _dp(float(_d["a"][0]), float(_d["a"][1]))
                        _pb = _dp(float(_d["b"][0]), float(_d["b"][1]))
                        if "stack" not in _d and "off" in _d:
                            _off = float(_d["off"]) * _k_fit
                            if abs(_off) < 4.0:
                                _off = 4.0 if _off >= 0 else -4.0
                            sheet.add_linear_dim(_pa, _pb, offset=_off, view_scale=_k)
                            continue
                        _st = float(_d.get("stack") or 0.0)
                        _or = _d.get("orient")
                        if _or is None:
                            _or = "h" if abs(_pa[1] - _pb[1]) <= abs(_pa[0] - _pb[0]) else "v"
                        if _or == "h":
                            _ty = ((_ry1 + 4.0 + 6.0 * _st) if _sh == "up"
                                   else (_ry0 - 4.0 - 6.0 * _st))
                            _off = _ty - _pa[1]
                        else:
                            _tx = ((_rx0 - 4.0 - 6.0 * _st) if _sv == "left"
                                   else (_rx1 + 4.0 + 6.0 * _st))
                            _off = _tx - _pa[0]
                        sheet.add_linear_dim(_pa, _pb, offset=_off, view_scale=_k)
                    except Exception:
                        pass

                # 母视图圈出放大部位 + 引出罗马数字；放大图上方注 Ⅰ 2:1
                _dlabel = str(dv.get("label") or "Ⅰ")
                _dscale = str(dv.get("scale_text") or _scale_text(_k))
                try:
                    _p0 = place_pt((_u0, _v0), _so, _sb, scale)
                    _p1 = place_pt((_u1, _v1), _so, _sb, scale)
                    _dcx3 = (_p0[0] + _p1[0]) / 2.0
                    _dcy3 = (_p0[1] + _p1[1]) / 2.0
                    _dw3 = abs(_p1[0] - _p0[0]) + 0.8
                    _dh3 = abs(_p1[1] - _p0[1]) + 0.8
                    _dang3 = float(dv.get("angle_deg") or 135.0)
                    # 罗马数字落在主视图轮廓/剖面线里 → 换一个斜向角度（尽量不压线）
                    try:
                        _src_lay3 = ((overrides.get(_src) or {}).get("layers")
                                     or proj[_src].get("layers") or {})
                        _segs3 = []
                        for _ly3 in _src_lay3.values():
                            for _e3 in (_ly3 or []):
                                _t3 = _e3.get("type")
                                if _t3 == "LINE":
                                    _segs3.append((place_pt(_e3["p1"], _so, _sb, scale),
                                                   place_pt(_e3["p2"], _so, _sb, scale)))
                                elif _t3 == "POLYLINE":
                                    _pts3 = [place_pt(pp3, _so, _sb, scale)
                                             for pp3 in (_e3.get("points") or [])]
                                    for _i3 in range(len(_pts3) - 1):
                                        _segs3.append((_pts3[_i3], _pts3[_i3 + 1]))
                                elif _t3 == "CIRCLE":
                                    _cc3 = place_pt(_e3["center"], _so, _sb, scale)
                                    _rr3 = float(_e3.get("radius") or 0.0) * scale
                                    _segs3.append(((_cc3[0] - _rr3, _cc3[1]), (_cc3[0] + _rr3, _cc3[1])))
                                    _segs3.append(((_cc3[0], _cc3[1] - _rr3), (_cc3[0], _cc3[1] + _rr3)))
                        _hat3 = [[place_pt(pp3, _so, _sb, scale) for pp3 in _lp3]
                                 for _lp3 in (proj[_src].get("hatch_loops") or [])]
                        _cands3 = [_dang3] + [_a3 for _a3 in (45.0, 135.0, 225.0, 315.0)
                                              if abs(_a3 - _dang3) > 1e-6]
                        for _a3 in _cands3:
                            _tx3, _ty3 = _detail_text_pos(_dcx3, _dcy3, _dw3, _dh3, _a3)
                            _hit3 = any(_pt_in_poly((_tx3, _ty3), _hp3) for _hp3 in _hat3)
                            if not _hit3:
                                _hit3 = any(_seg_rect_hit(_sa3, _sb3, _tx3 - 2.2, _ty3 - 2.2,
                                                          _tx3 + 2.2, _ty3 + 2.2)
                                            for (_sa3, _sb3) in _segs3)
                            if not _hit3:
                                _dang3 = _a3
                                break
                        dv["angle_deg"] = _dang3
                    except Exception:
                        pass
                    _detail_call(sheet, _dcx3, _dcy3, _dw3, _dh3, _dlabel, angle_deg=_dang3)
                except Exception:
                    pass
                try:
                    sheet.add_detail_view_label((_at[0], _at[1] + _fdia / 2.0 + 6.0),
                                                roman=_dlabel, scale_text=_dscale)
                except Exception:
                    pass
            except Exception:
                continue

    # 视图名（第一角：主视图/俯视图/左视图/…）——标准三视图不标名，省掉防拥挤
    # （只有非常规视图，如端视/向视，才需要名字）

    sheet.draw_border_and_title_block(
        title=meta.get("title") or job.get("name") or "",
        material=meta.get("material") or "",
        scale_text=("1:%d" % round(1 / scale)) if scale < 1 else "1:1",
        drawing_no=meta.get("drawing_no") or "SKSJ-II-4-01",
        designer=meta.get("designer") or "YG",
        quantity=str(meta.get("quantity") or "1"),
        unit_name=meta.get("unit_name") or "SKSJ-II-4 纵向进给部件",
        style="gb180",
    )

    # ---- 自动标注：外包络 + 特征标注（沉孔引线 + T 型槽截面）-------------------
    dimmed = 0
    def dim_h(p1, p2, offset, **kw):
        nonlocal dimmed
        try:
            sheet.add_linear_dim(p1, p2, offset=offset, view_scale=scale, **kw)
            dimmed += 1
        except Exception:
            pass

    def _brk_text(_vn, _axis):
        """断裂画法的视图：该方向总长用真实长度覆盖（视图已缩短）"""
        try:
            _b = (_brk or {}).get(_vn)
            if _b and _b.get("axis") == _axis:
                return _num(_b["L"])
        except Exception:
            pass
        return None

    fb = proj["front"]["bbox_2d"]
    fo = abs_origins["front"]
    p_bl = place_pt((fb[0], fb[1]), fo, fb, scale)
    p_br = place_pt((fb[2], fb[1]), fo, fb, scale)
    p_tl = place_pt((fb[0], fb[3]), fo, fb, scale)
    # 主视总高（左侧）；俯视总长（下方，如有俯视，则主视下方留给它）
    dim_h(p_bl, p_tl, -corridor * 0.55, text=_brk_text("front", "v"))
    # 俯视图总长（第一角：俯视在主视下方）—— 放外层，内层留给孔位坐标链
    if "top" in views:
        tb = proj["top"]["bbox_2d"]
        to = abs_origins["top"]
        q_bl = place_pt((tb[0], tb[1]), to, tb, scale)
        q_br = place_pt((tb[2], tb[1]), to, tb, scale)
        dim_h(q_bl, q_br, -corridor * 1.65, text=_brk_text("top", "u"))
    else:
        dim_h(p_bl, p_br, -corridor * 0.55, text=_brk_text("front", "u"))
    # 左视图总高（右侧放不下就放左侧 20mm 走廊）
    if "left" in views:
        lb = proj["left"]["bbox_2d"]
        lo = abs_origins["left"]
        l_bl = place_pt((lb[0], lb[1]), lo, lb, scale)
        l_tl = place_pt((lb[0], lb[3]), lo, lb, scale)
        dim_h(l_bl, l_tl, -corridor * 0.55, text=_brk_text("left", "v"))

    # 特征标注：孔组引线（放在俯视图**上方**空隙里，逐组错开；右侧留给总宽尺寸）
    # 渲染段的槽标注（T 槽宽/深/肩、槽节距链）只针对顶面 T 型槽（+Z 开口、沿 X）
    slots = [s for s in (features.get("slots") or [])
             if s.get("open_dir", "+z") == "+z" and s.get("dir", "x") == "x"]
    hole_notes = (features.get("holes") or [])[:6]
    if hole_notes and "top" in views and not _asm_mode:
        tb = proj["top"]["bbox_2d"]
        to = abs_origins["top"]
        top_w = (tb[2] - tb[0]) * scale
        top_h = (tb[3] - tb[1]) * scale
        try:
            _uT, _uTs, _vT, _vTs = _view_uv_map(view_axis, "top")
            _eyeT = RULES.dominant_axis(view_axis["top"][0])
        except Exception:
            _uT, _uTs, _vT, _vTs, _eyeT = 0, 1.0, 1, 1.0, None
        # 孔标注：引线不交叉 —— 锚点取该组最靠右的孔位；按锚点纸面 y 降序排；标签统一放视图右侧、自上而下同序
        _notes = []
        _hz = None
        try:
            _mshsH = []
            for (_n4, _s4) in _xcaf_components(step):
                if _s4 is None:
                    continue
                try:
                    _mshsH.append(_mesh_tri_np(_s4, 1.5))
                except Exception:
                    pass
            _evH, _xrH = view_axis["top"]
            _hz = _view_zbuf(_mshsH, _evH, _xrH, h=0.8)
        except Exception:
            _hz = None
        _layT = ((overrides.get("top") or {}).get("layers")
                 if overrides.get("top") is not None else (proj["top"].get("layers") or {}))
        for gi, g in enumerate(hole_notes):
            pos = g.get("positions") or []
            if not pos:
                continue
            cb = g.get("counterbore")
            if g.get("thread"):
                label = _thread_callout(g)
            else:
                label = ("%d×Φ%s" % (g["count"], _num(g["diameter"])))
                if cb:
                    label += " 沉孔Φ%s深%s" % (_num(cb["diameter"]), _num(cb["depth"]))
            try:
                _haG = int(g.get("axis"))
            except Exception:
                _haG = -1
            _axmid = None
            try:
                _t0s = [float(x["t0"]) for x in (g.get("segments") or []) if x.get("t0") is not None]
                _t1s = [float(x["t1"]) for x in (g.get("segments") or []) if x.get("t1") is not None]
                if _t0s and _t1s:
                    _axmid = 0.5 * (min(_t0s) + max(_t1s))
            except Exception:
                _axmid = None
            _vis_pos = []
            for _pp in pos:
                _ap = [float(_pp[i]) for i in range(3)]
                if _axmid is not None and _haG >= 0:
                    _ap[_haG] = _axmid
                _au2 = _ap[_uT] * float(_uTs)
                _av2 = _ap[_vT] * float(_vTs)
                _radR = 0.9 * float(g.get("diameter") or 5.0) + 2.0
                if _layers_ink_near(_layT, _au2, _av2, _radR):
                    _vis_pos.append((_au2, _av2, _ap))
            if not _vis_pos:
                continue
            try:
                _pt = max([v[2] for v in _vis_pos], key=lambda p: (float(p[0]), float(p[1])))
            except Exception:
                _pt = pos[0]
            if _hz is not None and (RULES.dominant_axis(view_axis["top"][0]) == int(g.get("axis") or -1)):
                try:
                    _haH = int(g.get("axis"))
                    _stH = set()
                    for _sgH in (g.get("segments") or []):
                        for _kkH in ("t0", "t1"):
                            try:
                                _stH.add(round(float(_sgH[_kkH]), 2))
                            except Exception:
                                pass
                    if not _stH:
                        _stH.add(round(float(_pt[_haH]), 2))
                    _visH = False
                    _othsH = [i for i in range(3) if i != _haH]
                    for _avH in sorted(_stH):
                        _dsegH = None
                        for _sgH2 in (g.get("segments") or []):
                            try:
                                if float(_sgH2.get("t0")) - 1e-6 <= _avH <= float(_sgH2.get("t1")) + 1e-6:
                                    _dsegH = float(_sgH2.get("d") or 0.0)
                                    break
                            except Exception:
                                continue
                        _radH = 0.5 * (_dsegH if _dsegH else float(g.get("diameter") or 10.0)) * 1.12
                        _cntH = 0
                        for _t8H in range(8):
                            _anH = _t8H * 3.141592653589793 / 4.0
                            _qH = [float(_pt[i]) for i in range(3)]
                            _qH[_haH] = _avH
                            _qH[_othsH[0]] += _radH * math.cos(_anH)
                            _qH[_othsH[1]] += _radH * math.sin(_anH)
                            if _zbuf_point_visible(_hz, _qH, tol=2.0):
                                _cntH += 1
                        if _cntH >= 2:
                            _visH = True
                            break
                    if not _visH:
                        continue
                except Exception:
                    pass
            try:
                _au, _av, _apv = max(_vis_pos, key=lambda q: (q[0], q[1]))
            except Exception:
                _apv = _pt
                _au = float(_pt[_uT]) * float(_uTs)
                _av = float(_pt[_vT]) * float(_vTs)
            _xy = place_pt((_au, _av), to, tb, scale)
            _notes.append([_xy, label])
        _notes.sort(key=lambda q: -q[0][1])
        _ex = to[0] + top_w + max(10.0, corridor * 0.55 + 12.0)
        _ey_top = (max(q[0][1] for q in _notes) + 6.0) if _notes else (to[1] + top_h + 6.0)
        _place = [(_xy, (_ex, _ey_top - 12.0 * _k), label)
                  for _k, (_xy, label) in enumerate(_notes)]
        # 标签右侧若被其它视图占住（横板两视图并排时 top 的右边就是 front），改放 top 视图上方
        try:
            def _lbl_w(_lb):
                return max(14.0, float(sheet._measure_mixed_tokens(_lb, 8.2)) + 3.5)

            _otherN = []
            for _vv in views:
                if _vv != "top" and _vv in abs_origins and _vv in sizes:
                    _oxN, _oyN = abs_origins[_vv]
                    _owN, _ohN = sizes[_vv]
                    _otherN.append((_oxN, _oyN, _oxN + _owN, _oyN + _ohN))
            _bpN, _mgN = RULES.sheet_margins(sheet.width, sheet.height)
            _fx0N = max(_bpN, float(getattr(sheet, "margin_left", 25.0))) + 2.0
            _fx1N = sheet.width - _mgN - 2.0

            def _note_hit(_x0, _x1, _yc):
                if _x0 < _fx0N or _x1 > _fx1N:
                    return True
                for _rN in _otherN:
                    if (_x1 > _rN[0] - 1.5 and _x0 < _rN[2] + 1.5
                            and _yc + 2.2 > _rN[1] - 1.5 and _yc - 2.2 < _rN[3] + 1.5):
                        return True
                return False

            _right_ok = all(not _note_hit(_ex, _ex + _lbl_w(lb), _ey_top - 12.0 * _k)
                            for _k, (_xy, lb) in enumerate(_notes))
            if not _right_ok:
                _alt = []
                _alt_ok = True
                _base_y = to[1] + top_h + 8.0
                for _k, (_xy, lb) in enumerate(_notes):
                    _wN = _lbl_w(lb)
                    _yc = _base_y + 10.0 * _k
                    _elxN = to[0] + 4.0
                    # add_leader_note 的 shelf 朝 elbow 相对锚点的一侧展开
                    if _elxN < _xy[0]:
                        _okN = not _note_hit(_elxN - _wN + 1.0, _elxN, _yc)
                    else:
                        _okN = not _note_hit(_elxN, _elxN + _wN, _yc)
                    if not _okN:
                        _alt_ok = False
                        break
                    _alt.append((_xy, (_elxN, _yc), lb))
                if _alt_ok:
                    _place = _alt
        except Exception:
            pass
        for _xy, elbow, label in _place:
            try:
                sheet.add_leader_note(_xy, elbow, label, size_pt=8.2)
            except Exception:
                pass

    # ---- 螺纹画法（视图上区分螺纹孔与光孔）--------------------------------------
    # 轴向视图（视线沿孔轴）里：内螺纹 → 小径（牙顶）粗实线整圆 + 大径（牙底）细实线 3/4 圆；
    # 先删掉原 HLR 里该孔螺纹螺旋面产生的圆/弧/小线段（Φ4.6/Φ5 两圈等），再补标准画法；
    # 每个螺纹孔组在轴向视图加一条引线标注（top 视图已有孔引线时不重复）。
    try:
        _tr_axes = {}
        _tr_cnt = {}
        _tr_zb_cache = {}
        for _vn in views:
            if _vn in view_axis:
                _tr_axes[_vn] = view_axis[_vn]
            elif _vn == "end":
                _pax = ((summary_for_rules.get("detected_features") or {}).get("primary_axis")
                        or [1.0, 0.0, 0.0])
                _a = max(range(3), key=lambda i: abs(float(_pax[i])))
                _ev = [0.0, 0.0, 0.0]
                _ev[_a] = 1.0
                _xd = [0.0, 0.0, 0.0]
                _xd[(_a + 1) % 3] = 1.0
                _tr_axes["end"] = (_ev, _xd)
        _tr_groups = []
        for _g0 in (features.get("holes") or []):
            if _g0.get("thread"):
                _tr_groups.append((_g0, False))
        for _g0 in (features.get("threads_external") or []):
            _ar0 = _g0.get("axial_range") or []
            _sg0 = []
            if isinstance(_ar0, (list, tuple)) and len(_ar0) == 2:
                try:
                    _sg0 = [{"t0": float(_ar0[0]), "t1": float(_ar0[1])}]
                except Exception:
                    _sg0 = []
            _tr_groups.append(({"axis": _g0.get("axis"),
                                "positions": [_g0.get("pos") or [0.0, 0.0, 0.0]],
                                "segments": _sg0,
                                "thread": _g0, "count": 1}, True))
        for _g, _ext in _tr_groups:
            _t = _g.get("thread")
            if not _t:
                continue
            try:
                _ha = int(_g.get("axis"))
            except Exception:
                continue
            _cb = _g.get("counterbore") or {}
            _maj = float(_t.get("major") or _cb.get("diameter") or _g.get("diameter") or 0.0)
            _min = float(_t.get("minor") or _g.get("diameter") or 0.0)
            if _maj <= 0:
                continue
            if _min <= 0 or _min >= _maj:
                _min = _maj * 0.85
            for _vn in list(views):
                _axv = _tr_axes.get(_vn)
                if _axv is None or _vn not in proj:
                    continue
                _ev, _xr = _axv
                if RULES.dominant_axis(_ev) != _ha:
                    continue
                _u_ax = RULES.dominant_axis(_xr)
                _u_sg = 1.0 if float(_xr[_u_ax]) >= 0 else -1.0
                _up = [_ev[1] * _xr[2] - _ev[2] * _xr[1],
                       _ev[2] * _xr[0] - _ev[0] * _xr[2],
                       _ev[0] * _xr[1] - _ev[1] * _xr[0]]
                _v_ax = RULES.dominant_axis(_up)
                _v_sg = 1.0 if float(_up[_v_ax]) >= 0 else -1.0
                _layers_v = proj[_vn].get("layers") or {}
                _ent_out = _layers_v.get("OUTLINE")
                if not _ent_out:
                    continue
                _tb = proj[_vn]["bbox_2d"]
                _to = abs_origins[_vn]
                _rmax = 0.5 * _maj + 0.3
                _zbv = None
                if _asm_mode:
                    try:
                        if _vn not in _tr_zb_cache:
                            _lvs = _xcaf_components(step)
                            _mshs = []
                            for (_n2, _s2) in _lvs:
                                if _s2 is None:
                                    continue
                                try:
                                    _mshs.append(_mesh_tri_np(_s2, 1.5))
                                except Exception:
                                    pass
                            _spn2 = 0.0
                            if bbox and len(bbox) == 6:
                                _spn2 = max(float(bbox[3 + i]) - float(bbox[i]) for i in range(3))
                            _hz2 = max(0.8, _spn2 / 1800.0) if _spn2 > 0 else 1.0
                            _tr_zb_cache[_vn] = _view_zbuf(_mshs, _ev, _xr, h=_hz2)
                        _zbv = _tr_zb_cache.get(_vn)
                    except Exception:
                        _zbv = None
                _drawn = False
                for _pos in (_g.get("positions") or []):
                    _p3 = [float(x) for x in _pos]
                    _cu = _p3[_u_ax] * _u_sg
                    _cv = _p3[_v_ax] * _v_sg
                    if _asm_mode and _zbv is not None:
                        # 装配图：按「孔口所在平面」判可见 —— 对每个端面站位 av（segment 端 z），取孔轴上的点
                        # (pos 的轴分量置 av)，看该像素的最近表面深度是否≈该平面深度（说明孔口开在这里且没被挡）；
                        # 端点落在盲孔内部或在别的零件后面 → 都不匹配 → 该孔不可见、不画螺纹圈。
                        try:
                            _st3 = set()
                            for _sg3 in (_g.get("segments") or []):
                                for _kk3 in ("t0", "t1"):
                                    try:
                                        _st3.add(round(float(_sg3[_kk3]), 2))
                                    except Exception:
                                        pass
                            if not _st3:
                                _st3.add(round(float(_p3[_ha]), 2))
                            _eye3 = _zbv["eye"]; _xr3 = _zbv["xr"]; _up3 = _zbv["up"]
                            _vis = False
                            for _av3 in sorted(_st3):
                                _q3 = [float(_p3[j]) for j in range(3)]
                                _q3[_ha] = _av3
                                _d3 = float(sum(_q3[j] * float(_eye3[j]) for j in range(3)))
                                _u3 = float(sum(_q3[j] * float(_xr3[j]) for j in range(3)))
                                _w3 = float(sum(_q3[j] * float(_up3[j]) for j in range(3)))
                                _xi3 = int((_u3 - _zbv["umin"]) / _zbv["h"])
                                _yi3 = int((_w3 - _zbv["wmin"]) / _zbv["h"])
                                if not (0 <= _xi3 < _zbv["nx"] and 0 <= _yi3 < _zbv["ny"]):
                                    continue
                                _z3 = float(_zbv["zbuf"][_yi3, _xi3])
                                if abs(_z3 - _d3) <= 2.0:
                                    _vis = True
                                    break
                            if not _vis:
                                continue
                        except Exception:
                            pass
                    _keep = []
                    for _e in _ent_out:
                        _et = _e.get("type")
                        _rm = False
                        if _et in ("CIRCLE", "ARC"):
                            _c = _e.get("center") or (0.0, 0.0)
                            if abs(float(_c[0]) - _cu) <= 0.6 and abs(float(_c[1]) - _cv) <= 0.6:
                                _rr = float(_e.get("radius") or 0.0)
                                if 0.6 * 0.5 * _min <= _rr <= _rmax + 0.1:
                                    _rm = True
                        elif _et in ("LINE", "POLYLINE"):
                            _pts = ([_e.get("p1"), _e.get("p2")] if _et == "LINE"
                                    else list(_e.get("points") or []))
                            if _pts and all(abs(float(q[0]) - _cu) <= _rmax
                                            and abs(float(q[1]) - _cv) <= _rmax for q in _pts):
                                _rm = True
                        if not _rm:
                            _keep.append(_e)
                    _ent_out[:] = _keep
                    _pc = place_pt((_cu, _cv), _to, _tb, scale)
                    if _ext:
                        # 外螺纹：大径（牙顶）粗实线整圆 + 小径（牙底）细实线 3/4 圆
                        sheet.draw_circle(_pc, 0.5 * _maj * scale, kind="visible", zorder=6)
                        sheet.draw_arc(_pc, 0.5 * _min * scale, 45.0, 315.0, kind="thin", zorder=6)
                    else:
                        # 内螺纹：小径（牙顶）粗实线整圆 + 大径（牙底）细实线 3/4 圆
                        sheet.draw_circle(_pc, 0.5 * _min * scale, kind="visible", zorder=6)
                        sheet.draw_arc(_pc, 0.5 * _maj * scale, 45.0, 315.0, kind="thin", zorder=6)
                    _drawn = True
                if _drawn and not (_vn == "top" and "top" in views) and not _asm_mode:
                    if _g.get("positions"):
                        _p0 = [float(x) for x in _g["positions"][0]]
                        _cu0 = _p0[_u_ax] * _u_sg
                        _cv0 = _p0[_v_ax] * _v_sg
                        _pp = place_pt((_cu0, _cv0), _to, _tb, scale)
                        _tbw = (_tb[2] - _tb[0]) * scale
                        _tbh = (_tb[3] - _tb[1]) * scale
                        _tr_cnt[_vn] = int(_tr_cnt.get(_vn, 0)) + 1
                        _kidx = _tr_cnt[_vn] - 1
                        _elx = _to[0] + _tbw * 0.28
                        try:
                            for _mm in (extra_sec_meta, _asm_secB_meta):
                                if isinstance(_mm, dict) and isinstance(_mm.get("symbol"), dict) \
                                        and _mm["symbol"].get("view") == _vn:
                                    _uu2 = float(_mm["symbol"].get("value"))
                                    _sx = _to[0] + (_uu2 - _tb[0]) * float(scale)
                                    if abs(_elx - _sx) < 22.0:
                                        _elx = _to[0] + _tbw + 6.0
                                        break
                        except Exception:
                            pass
                        _elbow = (_elx, _to[1] + _tbh + 8.0 + 10.0 * _kidx)
                        try:
                            sheet.add_leader_note((_pp[0], _pp[1]), _elbow,
                                                  _thread_callout(_g), size_pt=8.2)
                        except Exception:
                            pass
    except Exception:
        pass

    # ---- 补全：端视/后视宽高尺寸 + 非螺纹孔引线 + 孔距/台阶（自动半剖时启用） ------
    try:
        if (_asm_mode or section_style != "half" or len(views) < 3
                or len(features.get("holes") or []) < 4):
            raise RuntimeError("skip")   # 补全尺寸只给「多孔半剖零件」（≥4 孔）加，装配不套用
        _ax_views = {}
        for _vn in views:
            if _vn in view_axis:
                _ax_views[_vn] = view_axis[_vn]
            elif _vn == "end":
                _pax2 = ((summary_for_rules.get("detected_features") or {}).get("primary_axis")
                         or [1.0, 0.0, 0.0])
                _a02 = max(range(3), key=lambda i: abs(float(_pax2[i])))
                _ev2 = [0.0, 0.0, 0.0]
                _ev2[_a02] = 1.0
                _xd2 = [0.0, 0.0, 0.0]
                _xd2[(_a02 + 1) % 3] = 1.0
                _ax_views["end"] = (_ev2, _xd2)
        for _vn in views:
            if _vn in ("top", "front") or _vn not in proj:
                continue
            _bbv = proj[_vn]["bbox_2d"]
            _ovv = abs_origins[_vn]
            _wv = (_bbv[2] - _bbv[0]) * scale
            _hv = (_bbv[3] - _bbv[1]) * scale
            if _wv > 0:
                dim_h(place_pt((_bbv[0], _bbv[1]), _ovv, _bbv, scale),
                      place_pt((_bbv[2], _bbv[1]), _ovv, _bbv, scale), -corridor * 0.55)
            if _hv > 0:
                dim_h(place_pt((_bbv[2], _bbv[1]), _ovv, _bbv, scale),
                      place_pt((_bbv[2], _bbv[3]), _ovv, _bbv, scale), corridor * 0.55)
        _hc_cnt = {}
        for _g in (features.get("holes") or []):
            if _g.get("thread") or not _g.get("positions"):
                continue
            try:
                _ha2 = int(_g.get("axis"))
            except Exception:
                continue
            for _vn in views:
                _axv2 = _ax_views.get(_vn)
                if _axv2 is None or _vn not in proj:
                    continue
                if RULES.dominant_axis(_axv2[0]) != _ha2:
                    continue
                _bbv = proj[_vn]["bbox_2d"]
                _ovv = abs_origins[_vn]
                _u_ax2 = RULES.dominant_axis(_axv2[1])
                _u_sg2 = 1.0 if float(_axv2[1][_u_ax2]) >= 0 else -1.0
                _up2 = [_axv2[0][1] * _axv2[1][2] - _axv2[0][2] * _axv2[1][1],
                        _axv2[0][2] * _axv2[1][0] - _axv2[0][0] * _axv2[1][2],
                        _axv2[0][0] * _axv2[1][1] - _axv2[0][1] * _axv2[1][0]]
                _v_ax2 = RULES.dominant_axis(_up2)
                _v_sg2 = 1.0 if float(_up2[_v_ax2]) >= 0 else -1.0
                _p0 = _g["positions"][0]
                _cu2 = float(_p0[_u_ax2]) * _u_sg2
                _cv2 = float(_p0[_v_ax2]) * _v_sg2
                _pp2 = place_pt((_cu2, _cv2), _ovv, _bbv, scale)
                _cb2 = _g.get("counterbore")
                if _cb2:
                    _lbl = "Φ%s 沉孔Φ%s深%s" % (_num(_g["diameter"]), _num(_cb2["diameter"]),
                                              _num(_cb2["depth"]))
                else:
                    _lbl = "%d×Φ%s" % (int(_g.get("count") or 1), _num(_g["diameter"]))
                    try:
                        _dp2 = float(_g.get("depth") or 0.0)
                    except Exception:
                        _dp2 = 0.0
                    if _dp2 > 0.01:
                        _lbl += "深%s" % _num(_dp2)
                _hc_cnt[_vn] = _hc_cnt.get(_vn, 0) + 1
                _k2 = _hc_cnt[_vn] - 1
                _w2 = (_bbv[2] - _bbv[0]) * scale
                _h2 = (_bbv[3] - _bbv[1]) * scale
                _el2 = (_ovv[0] + _w2 * 0.72, _ovv[1] + _h2 + 22.0 + 10.0 * _k2)
                try:
                    sheet.add_leader_note((_pp2[0], _pp2[1]), _el2, _lbl, size_pt=8.2)
                except Exception:
                    pass
                break
        # 孔距：轴视图上各孔组中心到中心线（视图中心）的水平/垂直距离
        for _vn in views:
            _axv3 = _ax_views.get(_vn)
            if _axv3 is None or _vn not in proj:
                continue
            _bb3 = proj[_vn]["bbox_2d"]
            _ov3 = abs_origins[_vn]
            _uc3 = 0.5 * (_bb3[0] + _bb3[2])
            _vc3 = 0.5 * (_bb3[1] + _bb3[3])
            _u_ax3 = RULES.dominant_axis(_axv3[1])
            _u_sg3 = 1.0 if float(_axv3[1][_u_ax3]) >= 0 else -1.0
            _up3 = [_axv3[0][1] * _axv3[1][2] - _axv3[0][2] * _axv3[1][1],
                    _axv3[0][2] * _axv3[1][0] - _axv3[0][0] * _axv3[1][2],
                    _axv3[0][0] * _axv3[1][1] - _axv3[0][1] * _axv3[1][0]]
            _v_ax3 = RULES.dominant_axis(_up3)
            _v_sg3 = 1.0 if float(_up3[_v_ax3]) >= 0 else -1.0
            _seen_g = []
            for _g in (features.get("holes") or []):
                if not _g.get("positions") or RULES.dominant_axis(_axv3[0]) != int(_g.get("axis")):
                    continue
                _sig = (round(float(_g.get("diameter") or 0.0), 1),
                        round(float((_g.get("counterbore") or {}).get("diameter") or 0.0), 1))
                if _sig in _seen_g:
                    continue
                _seen_g.append(_sig)
                _pp3 = _g["positions"][0]
                _hu = float(_pp3[_u_ax3]) * _u_sg3
                _hv = float(_pp3[_v_ax3]) * _v_sg3
                if abs(_hu - _uc3) > 0.5:
                    dim_h(place_pt((_uc3, _hv), _ov3, _bb3, scale),
                          place_pt((_hu, _hv), _ov3, _bb3, scale), 12.0)
                if abs(_hv - _vc3) > 0.5:
                    dim_h(place_pt((_hu, _vc3), _ov3, _bb3, scale),
                          place_pt((_hu, _hv), _ov3, _bb3, scale), -12.0)
        # 台阶尺寸：沿剖切轴（主视图 u 方向）的非螺纹特征轴向坐标链
        try:
            _det3 = summary_for_rules.get("detected_features") or {}
            _paxis = _det3.get("primary_axis") or [0.0, 0.0, 0.0]
            _kz = RULES.dominant_axis(_paxis)
            if _kz is not None and "front" in proj and isinstance(extra_section, dict):
                _coords = []
                if bbox and len(bbox) == 6:
                    _coords += [float(bbox[_kz]), float(bbox[3 + _kz])]
                for _g in (features.get("holes") or []):
                    if int(_g.get("axis") or -1) != _kz or _g.get("thread"):
                        continue
                    _cb3 = _g.get("counterbore") or {}
                    _p3 = _g["positions"][0]
                    _z0 = float(_p3[_kz])
                    for _sg3 in (_g.get("segments") or []):
                        try:
                            if abs(float(_sg3["t1"]) - float(_sg3["t0"])) >= 6.0:
                                _coords += [_z0 + float(_sg3["t0"]), _z0 + float(_sg3["t1"])]
                        except Exception:
                            pass
                for _s3 in (features.get("slots") or []):
                    try:
                        if abs(float(_s3.get("first", 0.0)) - 0.0) >= 0.0:
                            pass
                    except Exception:
                        pass
                    try:
                        if abs(float(_s3.get("face")) - float(_s3.get("floor"))) >= 6.0:
                            _coords += [float(_s3.get("face")), float(_s3.get("floor"))]
                    except Exception:
                        pass
                _coords = sorted(set(round(v, 2) for v in _coords
                                     if v is not None and float(bbox[3 + _kz]) - 1.0 <= v <= float(bbox[_kz]) + 1.0)
                                 ) if False else sorted(set(round(v, 2) for v in _coords if v is not None))
                _uni = []
                for _c in _coords:
                    if not _uni or abs(_c - _uni[-1]) > 1.0:
                        _uni.append(_c)
                if len(_uni) >= 3:
                    _fb3 = proj["front"]["bbox_2d"]
                    _fo3 = abs_origins["front"]
                    _bas3 = _fb3[1]
                    # 末段不标：避免与总长尺寸构成封闭尺寸链（GB 不标封闭链）
                    for _ci3, _c in enumerate(_uni[:-1]):
                        if _ci3 == len(_uni) - 2:
                            break
                        dim_h(place_pt((_uni[_ci3], _bas3), _fo3, _fb3, scale),
                              place_pt((_uni[_ci3 + 1], _bas3), _fo3, _fb3, scale), -corridor * 1.2)
        except Exception:
            pass
        # 孔距链（矩形阵列孔组：两个不同 u / v 坐标 → 标间距）+ 直径台阶（轴视图 Ø）
        for _vn in views:
            _axv4 = _ax_views.get(_vn)
            if _axv4 is None or _vn not in proj:
                continue
            _bb4 = proj[_vn]["bbox_2d"]
            _ov4 = abs_origins[_vn]
            _u_ax4 = RULES.dominant_axis(_axv4[1])
            _u_sg4 = 1.0 if float(_axv4[1][_u_ax4]) >= 0 else -1.0
            _up4 = [_axv4[0][1] * _axv4[1][2] - _axv4[0][2] * _axv4[1][1],
                    _axv4[0][2] * _axv4[1][0] - _axv4[0][0] * _axv4[1][2],
                    _axv4[0][0] * _axv4[1][1] - _axv4[0][1] * _axv4[1][0]]
            _v_ax4 = RULES.dominant_axis(_up4)
            _v_sg4 = 1.0 if float(_up4[_v_ax4]) >= 0 else -1.0
            for _g in (features.get("holes") or []):
                if _g.get("thread") or len(_g.get("positions") or []) < 2:
                    continue
                try:
                    _us = sorted({round(float(p[_u_ax4]) * _u_sg4, 2) for p in _g["positions"]})
                    _vs = sorted({round(float(p[_v_ax4]) * _v_sg4, 2) for p in _g["positions"]})
                except Exception:
                    continue
                if len(_us) == 2:
                    _vv4 = float(_g["positions"][0][_v_ax4]) * _v_sg4
                    dim_h(place_pt((_us[0], _vv4), _ov4, _bb4, scale),
                          place_pt((_us[1], _vv4), _ov4, _bb4, scale), -corridor * 2.05)
                if len(_vs) == 2:
                    _uu4 = float(_g["positions"][0][_u_ax4]) * _u_sg4
                    dim_h(place_pt((_uu4, _vs[0]), _ov4, _bb4, scale),
                          place_pt((_uu4, _vs[1]), _ov4, _bb4, scale), corridor * 2.05)
            _det4 = summary_for_rules.get("detected_features") or {}
            _pax4 = _det4.get("primary_axis") or [0.0, 0.0, 0.0]
            _k4 = RULES.dominant_axis(_pax4)
            if _k4 is not None and RULES.dominant_axis(_axv4[0]) == _k4:
                _hole_ds = []
                for _g in (features.get("holes") or []):
                    _hole_ds.append(float(_g.get("diameter") or 0.0))
                    _hole_ds.append(float((_g.get("counterbore") or {}).get("diameter") or 0.0))
                    for _sg4 in (_g.get("segments") or []):
                        try:
                            _hole_ds.append(float(_sg4.get("d")))
                        except Exception:
                            pass
                    if _g.get("thread"):
                        _hole_ds.append(float((_g.get("thread") or {}).get("major") or 0.0))
                        _hole_ds.append(float((_g.get("thread") or {}).get("minor") or 0.0))
                for _t4 in (features.get("threads_external") or []):
                    _hole_ds.append(float(_t4.get("major") or 0.0))
                    _hole_ds.append(float(_t4.get("minor") or 0.0))
                _vmax = max(abs(_bb4[2] - _bb4[0]), abs(_bb4[3] - _bb4[1])) * scale
                _seenD = []
                for _c4 in (summary_for_rules.get("cylinders") or []):
                    try:
                        if RULES.dominant_axis(_c4.get("axis") or [0, 0, 0]) != _k4:
                            continue
                        _d4 = float(_c4.get("diameter_mm") or 0.0)
                    except Exception:
                        continue
                    if _d4 < 8.0 or _d4 * scale > 0.95 * _vmax:
                        continue
                    if any(abs(_d4 - hd) <= 0.6 for hd in _hole_ds if hd > 0):
                        continue
                    if any(abs(_d4 - sd) <= 0.3 for sd in _seenD):
                        continue
                    _seenD.append(_d4)
                    _pc4 = place_pt((0.5 * (_bb4[0] + _bb4[2]), 0.5 * (_bb4[1] + _bb4[3])),
                                    _ov4, _bb4, scale)
                    try:
                        sheet.add_diameter_dim(_pc4, 0.5 * _d4 * scale,
                                               angle_deg=35.0 + 25.0 * (len(_seenD) - 1),
                                               view_scale=scale)
                    except Exception:
                        pass
    except Exception:
        pass

    # 左视图上的 T 形槽：槽口宽 + 槽深（只标一组 + N×T形槽）
    # 微小结构的尺寸只在局部放大图里标 → 有槽放大图时，本视图不再标 18/30 等槽尺寸
    # ---- 回转件：各圆柱段直径 + 台阶（轴向分段）长度链（零件图）----
    try:
        if (not _asm_mode) and bool(((summary_for_rules.get("detected_features") or {}).get("is_rotational_part"))):
            _detR = summary_for_rules.get("detected_features") or {}
            _paxR = _detR.get("primary_axis") or [0.0, 0.0, 0.0]
            _paxRi = max(range(3), key=lambda i: abs(float(_paxR[i])))
            _dims0 = [float(bbox[i + 3]) - float(bbox[i]) for i in range(3)]
            _trans0 = max([d for i, d in enumerate(_dims0) if i != _paxRi] or [1.0])
            _is_shaftlike = (_dims0[_paxRi] >= 2.0 * _trans0)   # 只有轴类（细长回转件）才加直径/台阶链
            _pvn = None
            for _vnC in ("front", "left", "top", "end", "back"):
                if _vnC not in proj or _vnC not in view_axis:
                    continue
                try:
                    _uaC, _usC, _vaC, _vsC = _view_uv_map(view_axis, _vnC)
                except Exception:
                    continue
                _kaxC = RULES.dominant_axis(view_axis[_vnC][0])
                if _paxRi in (_uaC, _vaC) and _kaxC != _paxRi:
                    _pvn = _vnC
                    _puaC, _pusC, _pvaC, _pvsC = _uaC, _usC, _vaC, _vsC
                    break
            if not _is_shaftlike:
                _pvn = None
            if _pvn is not None:
                _bbC = proj[_pvn]["bbox_2d"]
                _ooC = abs_origins[_pvn]
                _brkC = (_brk or {}).get(_pvn)
                _is_u = (_paxRi == _puaC)

                def _view_ax(model_c, _is_u=_is_u):
                    if _brkC:
                        _Bc = float(_brkC.get("B", 1e18))
                        _dl = float(_brkC.get("delta", 0.0))
                        _gp = float(_brkC.get("gap_total", 0.0))
                        if model_c >= _Bc - 1e-6:
                            model_c = model_c - _dl - _gp
                    return model_c * (float(_pusC) if _is_u else float(_pvsC))

                _mcyls = summary_for_rules.get("merged_cylinders") or []
                _axpts = []
                _dspans = {}
                for _mc in _mcyls:
                    try:
                        _axv = _mc.get("axis") or [0.0, 0.0, 0.0]
                        _kai = max(range(3), key=lambda i: abs(float(_axv[i])))
                        if _kai != _paxRi:
                            continue
                        if str(_mc.get("role") or "") != "outer":
                            continue
                        _ar = _mc.get("axial_range_mm") or []
                        if len(_ar) != 2:
                            continue
                        _dd = float(_mc.get("diameter_mm") or 0.0)
                        if _dd <= 0:
                            continue
                        _dimsR = [float(bbox[i + 3]) - float(bbox[i]) for i in range(3)]
                        _transR = max([d for i, d in enumerate(_dimsR) if i != _paxRi] or [1.0])
                        if _dd < 0.25 * _transR:
                            continue
                        _sgn = 1.0 if float(_axv[_kai]) >= 0 else -1.0
                        _t0, _t1 = sorted((float(_ar[0]) * _sgn, float(_ar[1]) * _sgn))
                        _ap = _mc.get("axis_point_mm") or [0.0, 0.0, 0.0]
                    except Exception:
                        continue
                    _axpts.append(_t0)
                    _axpts.append(_t1)
                    _dkey = None
                    for _k0 in _dspans:
                        if abs(_k0 - _dd) <= 0.05:
                            _dkey = _k0
                            break
                    if _dkey is None:
                        _dspans[_dd] = [_t0, _t1, _ap]
                    else:
                        _dspans[_dkey][0] = min(_dspans[_dkey][0], _t0)
                        _dspans[_dkey][1] = max(_dspans[_dkey][1], _t1)
                _kd = 0
                _placedD = []
                for _dd, _ds in _dspans.items():
                    _dlo, _dhi, _ap = _ds
                    _mid = 0.5 * (_dlo + _dhi)
                    _c_ax = _view_ax(_mid)
                    _r_ax = (_pvaC if _is_u else _puaC)
                    _rc = float(_ap[_r_ax]) * (float(_pvsC) if _is_u else float(_pusC))
                    _rr = 0.5 * _dd
                    try:
                        if _is_u:
                            _p1 = place_pt((_c_ax, _rc - _rr), _ooC, _bbC, scale)
                            _p2 = place_pt((_c_ax, _rc + _rr), _ooC, _bbC, scale)
                        else:
                            _p1 = place_pt((_rc - _rr, _c_ax), _ooC, _bbC, scale)
                            _p2 = place_pt((_rc + _rr, _c_ax), _ooC, _bbC, scale)
                        _spanD = (_dhi - _dlo) * float(scale)
                        _offD = None
                        if _spanD >= 12.0:
                            _cxp = place_pt(((_c_ax, _rc) if _is_u else (_rc, _c_ax)),
                                            _ooC, _bbC, scale)
                            _cxi = _cxp[0] if _is_u else _cxp[1]
                            if all(abs(_cxi - _pv0) >= 9.0 for _pv0 in _placedD):
                                _offD = 0.0
                                _placedD.append(_cxi)
                        if _offD is None:
                            _offD = 8.0 + 6.0 * _kd
                            _kd += 1
                        dim_h(_p1, _p2, _offD, text="\u03a6%s" % _num(_dd))
                    except Exception:
                        pass
                try:
                    _lo_m = float(bbox[_paxRi]); _hi_m = float(bbox[_paxRi + 3])
                    _pts = sorted({round(v, 1) for v in _axpts
                                   if _lo_m + 0.05 < v < _hi_m - 0.05})
                    _allp = [_lo_m] + _pts + [_hi_m]
                    _prev = _allp[0]
                    for _pv in _allp[1:-1]:
                        if _pv > _prev + 0.05 and (_pv - _prev) >= (6.0 / max(float(scale), 1e-6)):
                            _c0 = _view_ax(_prev)
                            _c1 = _view_ax(_pv)
                            _cross = bool(_brkC) and _prev <= float(_brkC.get("A", 1e18)) + 1e-6 \
                                and _pv >= float(_brkC.get("B", -1e18)) - 1e-6
                            try:
                                _txtC = (_num(_pv - _prev) if _cross else None)
                                if _is_u:
                                    dim_h(place_pt((_c0, _bbC[1]), _ooC, _bbC, scale),
                                          place_pt((_c1, _bbC[1]), _ooC, _bbC, scale),
                                          -corridor * 1.15, text=_txtC)
                                else:
                                    dim_h(place_pt((_bbC[0], _c0), _ooC, _bbC, scale),
                                          place_pt((_bbC[0], _c1), _ooC, _bbC, scale),
                                          -corridor * 1.15, text=_txtC)
                            except Exception:
                                pass
                        _prev = _pv
                except Exception:
                    pass
    except Exception:
        pass

    if slots and "left" in views and not _asm_mode:
        r = proj["left"]; bb = r["bbox_2d"]; o = abs_origins["left"]
        s = slots[0]
        y0, y1 = s["opening"]
        top = s["top"]; floor = s["floor"]
        u_a = place_pt((-y1, top), o, bb, scale)
        u_b = place_pt((-y0, top), o, bb, scale)
        v_a = place_pt((-y0, top), o, bb, scale)
        v_b = place_pt((-y0, floor), o, bb, scale)
        if not has_slot_detail:
            try:
                sheet.add_linear_dim(u_a, u_b, offset=8.0, view_scale=scale)
            except Exception:
                pass
            try:
                sheet.add_linear_dim(v_a, v_b, offset=-8.0, view_scale=scale)
            except Exception:
                pass
        if len(slots) > 1:
            try:
                sheet.add_leader_note(
                    (place_pt((-(y0 + y1) / 2.0, top), o, bb, scale)[0],
                     place_pt((-(y0 + y1) / 2.0, top), o, bb, scale)[1]),
                    (o[0] + (bb[2] - bb[0]) * scale / 2.0,
                     o[1] + (bb[3] - bb[1]) * scale + 8.0),
                    "%d×T形槽" % len(slots), size_pt=8.2)
            except Exception:
                pass

    # ---- 补全标注：总宽、孔位坐标链、T 槽节距 / 槽肩、底部凹槽 ----------
    holes_all = features.get("holes") or []
    _npos = sum(len(g.get("positions") or []) for g in holes_all)
    # 孔位坐标链：多孔零件（≥2 个孔位）必须标注；总宽只对有槽件（复杂件）加
    if (slots or _npos >= 2) and "top" in views and not _asm_mode:
        tb = proj["top"]["bbox_2d"]
        to = abs_origins["top"]

        def _tp(u, v):
            return place_pt((u, v), to, tb, scale)

        if slots:
            # 总宽 500（俯视图右侧，外层）
            try:
                sheet.add_linear_dim(_tp(tb[2], tb[1]), _tp(tb[2], tb[3]),
                                     offset=corridor * 0.55, view_scale=scale)
            except Exception:
                pass

        # 孔位坐标链：只统计该视图实际画出来的孔位（与孔标注同一可见性判据：轮廓就近），
        # 不再把落在隐藏轮廓处的孔位坐标尺寸画到图外
        try:
            _uC, _uCs, _vC, _vCs = _view_uv_map(view_axis, "top")
            _ovC = overrides.get("top")
            _layC = (_ovC.get("layers") if _ovC is not None else (proj["top"].get("layers") or {}))
        except Exception:
            _uC, _uCs, _vC, _vCs, _layC = 0, 1.0, 1, 1.0, {}
        _xsC, _ysC = set(), set()
        for g in holes_all:
            try:
                _haC = int(g.get("axis"))
            except Exception:
                _haC = -1
            _midC = None
            try:
                _a0C = [float(x["t0"]) for x in (g.get("segments") or []) if x.get("t0") is not None]
                _a1C = [float(x["t1"]) for x in (g.get("segments") or []) if x.get("t1") is not None]
                if _a0C and _a1C:
                    _midC = 0.5 * (min(_a0C) + max(_a1C))
            except Exception:
                _midC = None
            _radC = 0.9 * float(g.get("diameter") or 5.0) + 2.0
            for p in (g.get("positions") or []):
                _apC = [float(p[i]) for i in range(3)]
                if _midC is not None and _haC >= 0:
                    _apC[_haC] = _midC
                _auC = _apC[_uC] * float(_uCs)
                _avC = _apC[_vC] * float(_vCs)
                if _layers_ink_near(_layC, _auC, _avC, _radC):
                    _xsC.add(round(_auC, 2))
                    _ysC.add(round(_avC, 2))
        xs = sorted(_xsC)
        ys = sorted(_ysC)
        if not (_brk or {}).get("top"):
            _minspan = 6.0 / max(float(scale), 1e-6)

            def _one_dim(a, b, is_x, txt=None):
                if abs(b - a) < 1e-6:
                    return
                try:
                    if is_x:
                        # 与总长（-corridor*1.65）至少错开 4.6mm（字高 ~3mm），否则两层文字重叠
                        _coff = max(corridor * 1.15, corridor * 1.65 - 4.6)
                        sheet.add_linear_dim(_tp(a, tb[1]), _tp(b, tb[1]),
                                             offset=-_coff, view_scale=scale, text=txt)
                    else:
                        sheet.add_linear_dim(_tp(tb[0], a), _tp(tb[0], b),
                                             offset=-corridor * 1.05, view_scale=scale, text=txt)
                except Exception:
                    pass

            def _chain(vals, is_x):
                # 相邻段序列（从视图边起）；等间距连续段（≥3 段）合并成 「n×p=total」只标一次
                seq = []
                p_ = (tb[0] if is_x else tb[1])
                _hi = (tb[2] if is_x else tb[3])
                for v in vals:
                    if v > p_ + 0.01 and v < _hi - 0.01:
                        seq.append((p_, v))
                        p_ = v
                i = 0
                while i < len(seq):
                    j = i
                    gi_ = seq[i][1] - seq[i][0]
                    while j + 1 < len(seq):
                        gj = seq[j + 1][1] - seq[j + 1][0]
                        if abs(gj - gi_) <= max(0.2, 0.03 * gi_):
                            j += 1
                        else:
                            break
                    cnt = j - i + 1
                    if cnt >= 3:
                        a0 = seq[i][0]; a1 = seq[j][1]
                        tot = a1 - a0
                        if tot * scale >= _minspan:
                            _one_dim(a0, a1, is_x,
                                     "%d×%s=%s" % (cnt, _num(tot / cnt), _num(tot)))
                    else:
                        for k in range(i, j + 1):
                            if (seq[k][1] - seq[k][0]) >= _minspan:
                                _one_dim(seq[k][0], seq[k][1], is_x)
                    i = j + 1

            _chain(xs, True)
            _chain(ys, False)

    if slots and "left" in views and not _asm_mode:
        r = proj["left"]; bb = r["bbox_2d"]; o = abs_origins["left"]
        centers = sorted({round((float(s["opening"][0]) + float(s["opening"][1])) / 2.0, 2)
                          for s in slots})
        # 槽节距链（左视图下方；u = -y）
        prev = 0.0
        for c in centers:
            try:
                sheet.add_linear_dim(place_pt((-prev, bb[3]), o, bb, scale),
                                     place_pt((-c, bb[3]), o, bb, scale),
                                     offset=-70.0, view_scale=scale)
            except Exception:
                pass
            prev = c
        # 槽肩宽 30（左视图上方）与槽肩深 14（左侧）—— 只在没有槽放大图时标在视图上
        sh = slots[0].get("shoulder")
        if sh and not has_slot_detail:
            try:
                sheet.add_linear_dim(place_pt((-sh["to"], sh["z"]), o, bb, scale),
                                     place_pt((-sh["from"], sh["z"]), o, bb, scale),
                                     offset=28.0, view_scale=scale)
            except Exception:
                pass
            try:
                sheet.add_linear_dim(place_pt((-sh["from"], slots[0]["top"]), o, bb, scale),
                                     place_pt((-sh["from"], sh["z"]), o, bb, scale),
                                     offset=-8.0, view_scale=scale)
            except Exception:
                pass

    # ---- 补全标注（续）：底部凹槽、侧面凹槽、未注圆角 ----------------
    try:
        planes = (surfaces or {}).get("planes") or []
        # 底面（最大朝下面）
        downs = [p for p in planes if p["n"][2] < -0.999]
        big_downs = [p for p in downs if p["area"] > 50000]
        zb = min(p["loc"][2] for p in big_downs) if big_downs else 0.0
        # 底部凹槽：朝下的内顶面（z 高于底面、面积大）
        grooves = [p for p in downs if p["area"] > 5000 and zb + 0.5 < p["loc"][2] < 60]
        if slots and grooves and "left" in views and not _asm_mode:
            gp = max(grooves, key=lambda p: p["area"])
            zc = gp["loc"][2]
            gy0, gy1 = gp["bbox"][1], gp["bbox"][4]
            r = proj["left"]; bb = r["bbox_2d"]; o = abs_origins["left"]
            try:
                sheet.add_linear_dim(place_pt((-gy1, zc), o, bb, scale),
                                     place_pt((-gy0, zc), o, bb, scale),
                                     offset=-34.0, view_scale=scale)
            except Exception:
                pass
            if not has_bottom_detail:
                try:
                    sheet.add_linear_dim(place_pt((-gy0, zb), o, bb, scale),
                                         place_pt((-gy0, zc), o, bb, scale),
                                         offset=-10.0, view_scale=scale)
                except Exception:
                    pass
    except Exception:
        pass

    try:
        planes = (surfaces or {}).get("planes") or []
        xwalls = [p for p in planes if abs(p["n"][0]) > 0.999
                  and 2500 < p["area"] < 9000 and p["bbox"][2] > 0.5 and p["bbox"][5] < 100]
        if slots and xwalls and "front" in views and not _asm_mode:
            from collections import defaultdict
            g = defaultdict(list)
            for p in xwalls:
                g[(round(p["bbox"][1]), round(p["bbox"][4]))].append(p)
            done = False
            for _key, ws in g.items():
                if done:
                    break
                xs_w = sorted({round(p["bbox"][0], 1) for p in ws} |
                              {round(p["bbox"][3], 1) for p in ws})
                # 同一 y 向区间有两处凹槽 → 按相邻成对取
                pairs = [(xs_w[i], xs_w[i + 1]) for i in range(0, len(xs_w) - 1, 2)]
                for xa, xb in pairs:
                    if done:
                        break
                    zs = [p for p in planes if abs(p["n"][2]) > 0.999 and p["area"] > 3000
                          and abs(p["bbox"][0] - xa) <= 3 and abs(p["bbox"][3] - xb) <= 3
                          and p["loc"][2] > 1.0]
                    if not zs:
                        continue
                    zlo = min(p["loc"][2] for p in zs)
                    zhi = max(p["loc"][2] for p in zs)
                    fb = proj["front"]["bbox_2d"]; fo = abs_origins["front"]

                    def _fp(u, v):
                        return place_pt((u, v), fo, fb, scale)

                    try:
                        sheet.add_linear_dim(_fp(xa, zhi), _fp(xb, zhi), offset=28.0, view_scale=scale)
                    except Exception:
                        pass
                    try:
                        sheet.add_linear_dim(_fp(xa, zlo), _fp(xa, zhi), offset=-8.0, view_scale=scale)
                    except Exception:
                        pass
                    try:
                        sheet.add_linear_dim(_fp(fb[0], zhi), _fp(xa, zhi), offset=28.0, view_scale=scale)
                    except Exception:
                        pass
                    done = True
    except Exception:
        pass

    # 技术要求（未注圆角/未注公差）—— 只在有槽的复杂件（A0/A1 幅面空间够）上加
    try:
        if slots:
            # 技术要求移到图纸左下角（内图框内、可用视图区之下），避开视图/标注
            try:
                _bp, _mg = RULES.sheet_margins(sheet.width, sheet.height)
            except Exception:
                _mg = 10.0
            _tlines = ["未注圆角 R2.5", "未注尺寸公差按 GB/T 1804-m"]
            _tx = max(_bp + 4.0, float(getattr(sheet, 'margin_left', 25.0)) + 4.0)
            _ty = _mg + 4.0 + 5.2 * 1.35 + len(_tlines) * 5.2 + 3.0
            sheet.add_tech_requirements((_tx, _ty), _tlines, size_pt=8.6)
    except Exception:
        pass

    # ---- 特征明细表（孔组规格/数量），放标题栏上方 -----------------------------
    _table_bbox = None
    _table_texts = set()
    _balloons = []
    try:
        from gb_tables import draw_generic_table
        rows = []
        for i, g in enumerate(features.get("holes") or [], 1):
            cb = g.get("counterbore")
            if g.get("thread"):
                spec = _thread_callout(g, with_count=False)
            else:
                spec = "Φ%s" % _num(g["diameter"])
                if cb:
                    spec = "Φ%s/Φ%s×%s" % (_num(g["diameter"]), _num(cb["diameter"]), _num(cb["depth"]))
            rows.append([str(i), spec, str(g["count"])])
        if rows and not _asm_mode:
            # 贴标题栏放置：底边 = 标题栏顶边，右缘对齐标题栏右缘；视图布局时这块也作为避让区
            try:
                _bp, _mg = RULES.sheet_margins(sheet.width, sheet.height)
            except Exception:
                _mg = 10.0
            _ty1 = _mg + 56.0
            _ttab_h = 6.8 + 6.8 + len(rows) * 5.8
            tx = sheet.width - _mg - 170.0
            _table_bbox = draw_generic_table(
                sheet, (tx, _ty1 + _ttab_h),
                ["序号", "孔规格", "数量"], rows,
                col_widths=[14.0, 100.0, 56.0], row_h=5.8,
                title="孔组明细")
            _table_texts = {str(c) for r in rows for c in r}
            _table_texts |= {"序号", "孔规格", "数量", "孔组明细"}
    except Exception:
        pass

    # ---- 装配：明细栏（BOM）+ 球标（自动序号） -------------------------------------
    if _asm_mode:
        _asm_orders = []
        try:
            _comps = _asm_job.get("components") or []
            for _ci, _c in enumerate(_comps):
                _nm = str(_c.get("name") or "")
                if not _nm:
                    continue
                _hit = None
                for _r in _asm_orders:
                    if _r[0] == _nm:
                        _hit = _r
                        break
                if _hit is None:
                    _asm_orders.append([_nm, 1, list(_c.get("center") or [0.0, 0.0, 0.0]),
                                        str(_c.get("path") or ""), [_ci]])
                else:
                    _hit[1] += 1
                    _hit[4].append(_ci)
            from gb_tables import draw_generic_table
            _rows_b = [[str(_i + 1), "", _nm, str(_qty), ""]
                       for _i, (_nm, _qty, _ct, _pt, _idx) in enumerate(_asm_orders)]
            if _rows_b:
                _bw_cols = [14.0, 34.0, 60.0, 18.0, 44.0]
                _txb = sheet.width - 10.0 - sum(_bw_cols)
                _ybb = 61.0 + 4.0 + (6.8 + 6.8 + len(_rows_b) * 5.8) + 4.0
                draw_generic_table(sheet, (_txb, _ybb),
                                   ["序号", "代号", "名称", "数量", "材料"], _rows_b,
                                   col_widths=_bw_cols,
                                   row_h=5.8, title="明细栏")
            # 球标分散在各视图（front/top），且相对目标零件就近摆放、避开已放球标与引线交叉
            _fx0 = 25.0 + 8.0
            _fx1 = sheet.width - 10.0 - 8.0
            _fy0 = 10.0 + 8.0
            _fy1 = sheet.height - 10.0 - 8.0
            _balloon_views = [v for v in ("front", "left", "top", "secB")
                              if v in proj and v in view_axis and v in abs_origins]
            _vfinfo = {}
            for _vn in _balloon_views:
                if _vn in proj and _vn in view_axis and _vn in abs_origins:
                    _bv = view_axis[_vn]
                    _ua = RULES.dominant_axis(_bv[1])
                    _us = 1.0 if float(_bv[1][_ua]) >= 0 else -1.0
                    _upv = [_bv[0][1] * _bv[1][2] - _bv[0][2] * _bv[1][1],
                            _bv[0][2] * _bv[1][0] - _bv[0][0] * _bv[1][2],
                            _bv[0][0] * _bv[1][1] - _bv[0][1] * _bv[1][0]]
                    _va = RULES.dominant_axis(_upv)
                    _vs = 1.0 if float(_upv[_va]) >= 0 else -1.0
                    _vfinfo[_vn] = (_ua, _us, _va, _vs, proj[_vn]["bbox_2d"], abs_origins[_vn])
            # 逐零件暴露面积比（z-buffer 栅格；XCAF 装配结构）：球标只连暴露比 > 60% 的零件。
            # 未暴露（被遮挡）的零件不画球标；引线端点取该零件可见像素的质心。
            _sec_cuts0 = {}
            try:
                if _asm_secB is not None and _asm_secB_meta is not None and "secB" in _balloon_views:
                    _sp0 = 0.0
                    try:
                        if bbox and len(bbox) == 6:
                            _sp0 = max(float(bbox[3 + i]) - float(bbox[i]) for i in range(3))
                    except Exception:
                        _sp0 = 0.0
                    _sec_cuts0["secB"] = {
                        "eye": list(view_axis["secB"][0]), "xr": list(view_axis["secB"][1]),
                        "origin": list(_asm_secB_meta.get("cut_origin") or [0.0, 0.0, 0.0]),
                        "span": _sp0}
                # A—A 半剖视图：暴露比按画出来的样子算 —— 外形半边用未剖几何、剖面半边用剖切几何
                if (extra_section is not None and isinstance(extra_sec_meta, dict)
                        and section_style == "full"):
                    _vh3 = extra_sec_meta.get("view") or "front"
                    if _vh3 in _balloon_views and _vh3 not in _sec_cuts0:
                        _sp3 = 0.0
                        try:
                            if bbox and len(bbox) == 6:
                                _sp3 = max(float(bbox[3 + i]) - float(bbox[i]) for i in range(3))
                        except Exception:
                            _sp3 = 0.0
                        _va3 = view_axis.get(_vh3)
                        if _va3:
                            _sec_cuts0[_vh3] = {
                                "eye": list(_va3[0]), "xr": list(_va3[1]),
                                "origin": list(extra_sec_meta.get("cut_origin") or [0.0, 0.0, 0.0]),
                                "span": _sp3}
                if (extra_section is not None and isinstance(extra_sec_meta, dict)
                        and section_style == "half"):
                    _vh2 = extra_sec_meta.get("view") or "front"
                    if _vh2 in _balloon_views and _vh2 not in _sec_cuts0:
                        _ovh = overrides.get(_vh2) or {}
                        hv2 = None
                        if _ovh.get("center_u") is not None:
                            hv2 = {"dir": "u", "value": float(_ovh["center_u"]), "base_low": True}
                        elif _ovh.get("center_v") is not None:
                            hv2 = {"dir": "v", "value": float(_ovh["center_v"]), "base_low": False}
                        if hv2 is not None:
                            _sp2 = 0.0
                            try:
                                if bbox and len(bbox) == 6:
                                    _sp2 = max(float(bbox[3 + i]) - float(bbox[i]) for i in range(3))
                            except Exception:
                                _sp2 = 0.0
                            _va2 = view_axis.get(_vh2)
                            if _va2:
                                _sec_cuts0[_vh2] = {
                                    "eye": list(_va2[0]), "xr": list(_va2[1]),
                                    "origin": list(extra_sec_meta.get("cut_origin") or [0.0, 0.0, 0.0]),
                                    "span": _sp2, "half": hv2}
                _expo = _asm_exposure(_asm_job, view_axis, _balloon_views, step,
                                      section_cuts=(_sec_cuts0 or None))
            except Exception:
                _expo = {}
            _assign = []
            _exp_min = float(getattr(RULES, "ASM_BALLOON_EXPOSURE_MIN", 0.6))
            for _i2, _r2 in enumerate(_asm_orders):
                _cands = []
                for _vn in _balloon_views:
                    if _vn not in _vfinfo:
                        continue
                    _per = (_expo or {}).get(_vn) or []
                    _is_sec_v = bool(_sec_cuts0.get(_vn))
                    _best = None
                    for _ci2 in (_r2[4] if len(_r2) > 4 else []):
                        _e2 = _per[_ci2] if (_ci2 < len(_per)) else None
                        if not _e2:
                            continue
                        _rt2 = float(_e2.get("ratio") or 0.0)
                        _ok2 = _rt2 >= _exp_min
                        if not _ok2 and _is_sec_v and int(_e2.get("vis") or 0) > 0:
                            # 剖视图：被剖切平面切到（剖面已画出、有可见像素）→ 该零件已暴露
                            _cb2 = ((_asm_job.get("components") or [])[_ci2] or {}).get("bbox")
                            if _asm_cut_hit(_cb2, _sec_cuts0.get(_vn)):
                                _ok2 = True
                        if _ok2 and (_best is None or _rt2 > _best["ratio"]):
                            _best = _e2
                    if _best is not None:
                        _cands.append((_vn, _best))
                if _cands:
                    _assign.append(_cands[_i2 % len(_cands)])
                else:
                    _assign.append(None)     # 两个视图都没有暴露 >60% 的该种零件 → 不标球标
            # 避让区：所有视图 bbox（球标必须在视图外）、明细栏、标题栏
            _avoid = []
            for _vn2 in _vfinfo:
                _b2 = _vfinfo[_vn2][4]
                _o2 = _vfinfo[_vn2][5]
                _px0 = _o2[0] + (_b2[0] - _b2[0]) * scale
                _vy0 = _o2[1]
                _vy1 = _o2[1] + (_b2[3] - _b2[1]) * scale
                _vx1 = _o2[0] + (_b2[2] - _b2[0]) * scale
                _avoid.append((_o2[0] - 2.0, _vy0 - 2.0, _vx1 + 2.0, _vy1 + 2.0))
            if _table_bbox:
                _avoid.append((float(_table_bbox[0]) - 1.0, float(_table_bbox[1]) - 1.0,
                               float(_table_bbox[2]) + 1.0, float(_table_bbox[3]) + 1.0))
            _avoid.append((sheet.width - 185.0, 0.0, sheet.width, 66.0))   # 标题栏
            _avoid.append((sheet.width - 130.0, 270.0, sheet.width, 345.0))  # 技术要求区
            # 剖切符号字母（A/B）与剖视图名（A—A/B—B）也进避让区：球标与引线不得压它们
            try:
                for _mm2 in (extra_sec_meta, _asm_secB_meta):
                    if not isinstance(_mm2, dict):
                        continue
                    _sym2 = _mm2.get("symbol")
                    if isinstance(_sym2, dict) and _sym2.get("view") in proj:
                        _vb02 = proj[_sym2["view"]]["bbox_2d"]
                        _vo02 = abs_origins[_sym2["view"]]
                        _vv02 = float(_sym2.get("value"))
                        _ax02 = _sym2.get("axis") or "x"
                        if _ax02 in ("x", "u"):
                            _a02 = (_vv02, _vb02[1])
                            _b02 = (_vv02, _vb02[3])
                        else:
                            _a02 = (_vb02[0], _vv02)
                            _b02 = (_vb02[2], _vv02)
                        _pa02 = place_pt(_a02, _vo02, _vb02, scale)
                        _pb02 = place_pt(_b02, _vo02, _vb02, scale)
                        _dx02 = _pb02[0] - _pa02[0]
                        _dy02 = _pb02[1] - _pa02[1]
                        _L02 = math.hypot(_dx02, _dy02) or 1.0
                        _u02 = (_dx02 / _L02, _dy02 / _L02)

                        def _nrm02(side, _u02=_u02):
                            _c2 = ((-_u02[1], _u02[0]), (_u02[1], -_u02[0]))
                            _s2 = str(side or "left").lower().strip()
                            if _s2 in ("left", "screen_left"):
                                return min(_c2, key=lambda vv2: vv2[0]) if abs(_c2[0][0] - _c2[1][0]) > 1e-4 else (-_u02[1], _u02[0])
                            if _s2 in ("right", "screen_right"):
                                return max(_c2, key=lambda vv2: vv2[0]) if abs(_c2[0][0] - _c2[1][0]) > 1e-4 else (_u02[1], -_u02[0])
                            if _s2 in ("up", "screen_up"):
                                return max(_c2, key=lambda vv2: vv2[1]) if abs(_c2[0][1] - _c2[1][1]) > 1e-4 else (-_u02[1], _u02[0])
                            if _s2 in ("down", "screen_down"):
                                return min(_c2, key=lambda vv2: vv2[1]) if abs(_c2[0][1] - _c2[1][1]) > 1e-4 else (_u02[1], -_u02[0])
                            return _c2[0]

                        for _end02, _out02 in ((_pa02, (-_u02[0], -_u02[1])),
                                               (_pb02, (_u02[0], _u02[1]))):
                            _nv02 = _nrm02(_sym2.get("arrow_side", "left"))
                            _co02 = (_end02[0] + _out02[0] * 8.0, _end02[1] + _out02[1] * 8.0)
                            _at02 = (_co02[0] + _nv02[0] * 10.0, _co02[1] + _nv02[1] * 10.0)
                            _lp02 = (_at02[0] + _nv02[0] * 3.0 + _out02[0] * 0.6,
                                     _at02[1] + _nv02[1] * 3.0 + _out02[1] * 0.6)
                            _avoid.append((_lp02[0] - 3.5, _lp02[1] - 3.5,
                                           _lp02[0] + 3.5, _lp02[1] + 3.5))
                    _tgt02 = _mm2.get("view")
                    if _tgt02 in proj and _tgt02 in abs_origins:
                        _sb02 = proj[_tgt02]["bbox_2d"]
                        _so02 = abs_origins[_tgt02]
                        _lx02 = _so02[0] + (_sb02[2] - _sb02[0]) * scale * 0.5
                        _ly02 = (_so02[1] + (_sb02[3] - _sb02[1]) * scale
                                 + float(_mm2.get("label_gap") or 22.0))
                        _avoid.append((_lx02 - 11.0, _ly02 - 4.0, _lx02 + 11.0, _ly02 + 4.0))
            except Exception:
                pass
            _byview = {}
            for _i2 in range(len(_asm_orders)):
                _as2 = _assign[_i2]
                if not _as2:
                    continue
                _vn = _as2[0]
                if _vn in _vfinfo:
                    _byview.setdefault(_vn, []).append(_i2)
            # 球标跨视图也要互相避让：_placed/_segs 全局共用（原来每个视图重置 → 视图交界处会叠）
            _placed = []
            _segs = []
            for _vn, _idxs in _byview.items():
                _ua, _us, _va, _vs, _bbv, _ov = _vfinfo[_vn]
                for _i2 in _idxs:
                    _as2 = _assign[_i2] or (None, None)
                    _ct2 = _asm_orders[_i2][2]
                    try:
                        _cu2 = float(_ct2[_ua]) * _us
                        _cv2 = float(_ct2[_va]) * _vs
                    except Exception:
                        continue
                    _pp2 = place_pt((_cu2, _cv2), _ov, _bbv, scale)
                    # 引线端点：优先连到该零件在视图上的可见面积质心（暴露区域上），否则退回原点投影
                    _e2 = _as2[1] if (len(_as2) > 1) else None
                    if _e2 and _e2.get("cu") is not None and _e2.get("cv") is not None:
                        _pp2 = place_pt((float(_e2["cu"]), float(_e2["cv"])), _ov, _bbv, scale)
                    _r2 = 4.5
                    _padb = _r2 + 1.5
                    _chosen = None
                    def _bp_ok(_bx, _by, _segs=_segs, _placed=_placed):
                        # 球标圆整枚（不是只圆心）必须在图框内、在视图/表格/标题栏之外
                        if not (_fx0 + _r2 <= _bx <= _fx1 - _r2
                                and _fy0 + _r2 <= _by <= _fy1 - _r2):
                            return False
                        if any(_ar[0] - _padb <= _bx <= _ar[2] + _padb
                               and _ar[1] - _padb <= _by <= _ar[3] + _padb
                               for _ar in _avoid):
                            return False
                        if any(math.hypot(_bx - _px, _by - _py) < 2.0 * _r2 + 2.0
                               for _px, _py in _placed):
                            return False
                        if any(_segs_cross(_pp2, (_bx, _by), _sa, _sb) for _sa, _sb in _segs):
                            return False
                        return True
                    _angs3 = [45, 135, 225, 315] + [a for a in range(5, 360, 5)
                                                   if a % 90 != 0 and a not in (45, 135, 225, 315)]
                    for _rad in range(8, 181, 3):
                        for _ang in _angs3:
                            # 避免与目标正交（0/90/180/270）摆放：只用斜向角度
                            _a = math.radians(_ang)
                            _bx = _pp2[0] + _rad * math.cos(_a)
                            _by = _pp2[1] + _rad * math.sin(_a)
                            if _bp_ok(_bx, _by):
                                _chosen = (_bx, _by)
                                break
                        if _chosen is not None:
                            break
                    if _chosen is None:
                        # 兜底：全可用区网格找离目标最近的可行点（径向搜索无解时）
                        _best = None
                        _bestd = 1e18
                        for _gx in range(int(_fx0 + _r2 + 1), int(_fx1 - _r2), 5):
                            for _gy in range(int(_fy0 + _r2 + 1), int(_fy1 - _r2), 5):
                                _dd3 = math.hypot(_gx - _pp2[0], _gy - _pp2[1])
                                if _dd3 < _bestd and _bp_ok(float(_gx), float(_gy)):
                                    _bestd = _dd3
                                    _best = (float(_gx), float(_gy))
                        if _best is not None:
                            _chosen = _best
                    if _chosen is None:
                        _chosen = (min(max(_pp2[0] + 60.0 * math.cos(_a), _fx0), _fx1),
                                   min(max(_pp2[1] + 60.0 * math.sin(_a), _fy0), _fy1))
                    _bx2, _by2 = _chosen
                    _placed.append(_chosen)
                    _segs.append((_pp2, _chosen))
                    _balloons.append((_bx2, _by2, _r2))
                    _dx2 = _pp2[0] - _bx2
                    _dy2 = _pp2[1] - _by2
                    _dl2 = math.hypot(_dx2, _dy2) or 1.0
                    sheet.draw_line(_pp2, (_bx2 + _dx2 / _dl2 * _r2, _by2 + _dy2 / _dl2 * _r2),
                                    kind="thin", zorder=7)
                    sheet.draw_circle((_bx2, _by2), _r2, kind="visible", zorder=7)
                    try:
                        sheet._text(_bx2, _by2, str(_i2 + 1), size_pt=8.5,
                                    ha="center", va="center", zorder=9, clear_bg=True)
                    except Exception:
                        pass
        except Exception:
            pass

    res = sheet.save(
        pdf_path=job["pdf"],
        png_path=job.get("png"),
        dpi=200,
        audit=True,
        audit_png=job.get("audit_png"),
        dxf_path=job.get("dxf"),
    )
    audit = (res.get("audit") or {}).get("summary") or {}
    issues = [{"severity": i.get("severity"), "code": i.get("code"),
               "message": i.get("message", "")[:160], "bbox_mm": i.get("bbox_mm")}
              for i in (res.get("audit") or {}).get("issues", [])]
    # 孔组明细表的单元格文字（'1'/'Φ10'/规格等）是表格内容不是尺寸：落在表框内的文字类审计按豁免处理
    try:
        if _table_bbox or _balloons:
            if _table_bbox:
                _tb0, _tby0, _tb1, _tby1 = [float(v) for v in _table_bbox]
            else:
                _tb0 = _tby0 = _tb1 = _tby1 = -1e9
            _pad_t = 2.0
            _txt_codes = ("FLOATING_DIM_TEXT", "TEXT_LINE_COLLISION", "TEXT_OVERLAP",
                          "TEXT_CROWDING")

            def _in_table(it):
                if it.get("code") not in _txt_codes:
                    return False
                bb = it.get("bbox_mm")
                rr = None
                if isinstance(bb, (list, tuple)) and len(bb) == 4:
                    rr = (min(float(bb[0]), float(bb[2])), min(float(bb[1]), float(bb[3])),
                          max(float(bb[0]), float(bb[2])), max(float(bb[1]), float(bb[3])))
                elif isinstance(bb, (list, tuple)) and len(bb) == 2:
                    rr = (float(bb[0]), float(bb[1]), float(bb[0]), float(bb[1]))
                if rr is not None:
                    return (_tb0 - _pad_t <= rr[0] and rr[2] <= _tb1 + _pad_t
                            and _tby0 - _pad_t <= rr[1] and rr[3] <= _tby1 + _pad_t)
                msg = str(it.get("message") or "")
                return any(t and len(t) >= 2 and t in msg for t in _table_texts)

            def _is_balloon(it):
                if not _balloons or it.get("code") != "FLOATING_DIM_TEXT":
                    return False
                import re as _re
                if not _re.search(r"'\d+'", str(it.get("message") or "")):
                    return False
                if _asm_mode and _re.match(r"^尺寸[^：]*：'\d+'$", str(it.get("message") or "")):
                    return True      # 装配球标序号（纯数字圆圈）被审计当浮空尺寸 → 豁免
                bb = it.get("bbox_mm")
                if isinstance(bb, (list, tuple)) and len(bb) == 4:
                    cx = 0.5 * (float(bb[0]) + float(bb[2]))
                    cy = 0.5 * (float(bb[1]) + float(bb[3]))
                    for (_bx3, _by3, _br3) in _balloons:
                        if math.hypot(cx - _bx3, cy - _by3) <= _br3 + 2.0:
                            return True
                return False

            issues = [it for it in issues if not _in_table(it) and not _is_balloon(it)]
            audit = dict(audit)
            audit["errors"] = sum(1 for it in issues if it.get("severity") == "ERROR")
            audit["warnings"] = sum(1 for it in issues if it.get("severity") == "WARN")
            audit["passed"] = audit["errors"] == 0
        # 表格位置更新后重新取值
        _au2 = (res.get("audit") or {})
        _au2["summary"] = audit
        _au2["issues"] = issues
    except Exception:
        pass
    page_w, page_h = sheet.width, sheet.height
    area = 0.0
    for name in views:
        bb = proj[name]["bbox_2d"]
        area += (bb[2] - bb[0]) * (bb[3] - bb[1]) * scale * scale
    area_ratio = area / max(1.0, page_w * page_h)
    return {
        "ok": True,
        "size": size,
        "scale": scale,
        "views": list(views),
        "section": (section is not None) or (extra_section is not None),
        "section_style": section_style,
        "section_windows": [{"view": _n, "windows": _v.get("windows"),
                             "center_u": _v.get("center_u")}
                            for _n, _v in overrides.items()],
        "section_view": ({"view": extra_sec_meta.get("view"), "label": extra_sec_meta.get("label"),
                          "cut_origin": extra_sec_meta.get("cut_origin"),
                          "auto": bool(extra_sec_meta.get("auto")),
                          "symbol": extra_sec_meta.get("symbol")}
                         if (extra_section is not None and extra_sec_meta) else None),
        "pdf": res.get("pdf"),
        "png": res.get("png"),
        "dxf": res.get("dxf"),
        "audit_png": (res.get("audit") or {}).get("audit_png"),
        "errors": audit.get("errors", 0),
        "warnings": audit.get("warnings", 0),
        "passed": audit.get("passed", False),
        "issues": issues,
        "bbox": [proj["front"]["bbox_2d"][2] - proj["front"]["bbox_2d"][0],
                 proj["front"]["bbox_2d"][3] - proj["front"]["bbox_2d"][1]],
        "top_bbox": [proj["top"]["bbox_2d"][2] - proj["top"]["bbox_2d"][0],
                     proj["top"]["bbox_2d"][3] - proj["top"]["bbox_2d"][1]]
                    if "top" in proj and proj["top"].get("bbox_2d") else None,
        "page_width": page_w,
        "page_height": page_h,
        "gap": gap,
        "columns": cols,
        "area_ratio": round(area_ratio, 4),
        "features": {"holes": len(features.get("holes") or []),
                     "slots": len(features.get("slots") or []),
                     "hole_axes": features.get("hole_axes"),
                     "slot_dirs": features.get("slot_dirs")},
        "details": [{"key": d.get("key"), "source": d.get("source"), "region": d.get("region"),
                     "scale": d.get("scale"), "scale_text": d.get("scale_text"),
                     "draw_scale": d.get("draw_scale"), "frame_dia": d.get("frame_dia"),
                     "label": d.get("label"), "at": d.get("at")} for d in details],
        "elapsed_s": round(time.time(), 3),
    }


def _num(v):
    """把 10.0 → '10'，10.5 → '10.5'。"""
    s = ("%.2f" % float(v)).rstrip("0").rstrip(".")
    return s or "0"


def main():
    job_path = sys.argv[1] if len(sys.argv) > 1 else os.environ.get("KIT_JOB")
    with open(job_path, "r", encoding="utf-8") as handle:
        job = json.load(handle)
    try:
        result = build(job)
        emit(result)
    except Exception as e:
        emit({"ok": False, "error": "%s: %s" % (type(e).__name__, e),
              "trace": traceback.format_exc()})


if __name__ == "__main__":
    main()
