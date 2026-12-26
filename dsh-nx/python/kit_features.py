# -*- coding: utf-8 -*-
"""图纸「特征清单」：把 B-Rep 几何变成「需要表达的制图特征」。

对应 dsh-nx 的规则「复杂零件必须把全部特征表达在图纸上」：

  * kit 的 `step_read_part.summary` 只给几何统计（孔列表、键槽、推荐视图轴），
    不是「图纸必须表达的特征集」。
  * 本模块从 **面级 B-Rep** 抽取：
      - 孔组：按（位置、轴线）合并成一根「孔柱」，多段直径 → 沉孔/阶梯孔；
        再按（规格、深度区间）归并成「N× 同规格孔」的组
      - 槽：顶面被断开的缺口（槽口）+ 更宽的槽肩 + 更深的槽底 → T 型槽/矩形槽
  * 输出纯 dict（不含 OCP 对象），规则层（kit_adapt）与渲染层（kit_render）都用它。

OCP 只在 `read_surfaces` 里用；其余函数纯 python，可单测。
"""
from __future__ import annotations

import math


def _r(v, n=2):
    return round(float(v), n)


def read_surfaces(shape, ocp=None):
    """读面级几何 → {"planes": [...], "cylinders": [...]}（纯 dict）。

    plane:     {n:[x,y,z], loc:[x,y,z], bbox:[x0,y0,z0,x1,y1,z1], area,
                inner:[[x0..z1], ...]}   # 面的内环（孔/槽口 wire）bbox 列表
    cylinder:  {d, axis:[x,y,z], loc:[x,y,z], bbox:[...], area}

    plane 的 n 已按 face.Orientation() 修正为「朝材料外」的法向：
    OCP 平面自身的 normal 与面朝向无关，同一平面上的两个面可能符号相反。
    """
    if ocp is None:
        from OCP.BRepAdaptor import BRepAdaptor_Surface
        from OCP.TopExp import TopExp_Explorer
        from OCP.TopAbs import TopAbs_FACE, TopAbs_WIRE, TopAbs_REVERSED
        from OCP.TopoDS import TopoDS
        from OCP.GeomAbs import GeomAbs_Plane, GeomAbs_Cylinder
        from OCP.GProp import GProp_GProps
        from OCP.BRepGProp import BRepGProp
        from OCP.Bnd import Bnd_Box
        from OCP.BRepBndLib import BRepBndLib
        from OCP.BRepTools import BRepTools
    else:
        BRepAdaptor_Surface = ocp["BRepAdaptor_Surface"]
        TopExp_Explorer = ocp["TopExp_Explorer"]
        TopAbs_FACE = ocp["TopAbs_FACE"]
        TopAbs_WIRE = ocp["TopAbs_WIRE"]
        TopAbs_REVERSED = ocp["TopAbs_REVERSED"]
        TopoDS = ocp["TopoDS"]
        GeomAbs_Plane = ocp["GeomAbs_Plane"]
        GeomAbs_Cylinder = ocp["GeomAbs_Cylinder"]
        GProp_GProps = ocp["GProp_GProps"]
        BRepGProp = ocp["BRepGProp"]
        Bnd_Box = ocp["Bnd_Box"]
        BRepBndLib = ocp["BRepBndLib"]
        BRepTools = ocp["BRepTools"]

    planes, cylinders = [], []
    exp = TopExp_Explorer(shape, TopAbs_FACE)
    while exp.More():
        face = TopoDS.Face_s(exp.Current())
        surf = BRepAdaptor_Surface(face, True)
        props = GProp_GProps()
        BRepGProp.SurfaceProperties_s(face, props)
        area = float(props.Mass())
        box = Bnd_Box()
        BRepBndLib.Add_s(face, box)
        b = [float(v) for v in box.Get()]
        kind = surf.GetType()
        flip = (face.Orientation() == TopAbs_REVERSED)
        if kind == GeomAbs_Plane:
            n = surf.Plane().Axis().Direction()
            p = surf.Plane().Location()
            nv = [float(n.X()), float(n.Y()), float(n.Z())]
            if flip:
                nv = [-v for v in nv]
            inner = []
            try:
                outer_w = BRepTools.OuterWire_s(face)
                wexp = TopExp_Explorer(face, TopAbs_WIRE)
                while wexp.More():
                    wd = wexp.Current()
                    if not wd.IsSame(outer_w):
                        wbox = Bnd_Box()
                        BRepBndLib.Add_s(wd, wbox)
                        inner.append([float(v) for v in wbox.Get()])
                    wexp.Next()
            except Exception:
                inner = []
            planes.append({"n": nv,
                           "loc": [float(p.X()), float(p.Y()), float(p.Z())],
                           "bbox": b, "area": area, "inner": inner})
        elif kind == GeomAbs_Cylinder:
            c = surf.Cylinder()
            d = c.Axis().Direction()
            q = c.Location()
            cylinders.append({"d": 2.0 * float(c.Radius()),
                              "axis": [float(d.X()), float(d.Y()), float(d.Z())],
                              "loc": [float(q.X()), float(q.Y()), float(q.Z())],
                              "bbox": b, "area": area})
        exp.Next()
    return {"planes": planes, "cylinders": cylinders}


def _merge(intervals, tol=0.5):
    out = []
    for a, b in sorted(intervals):
        if out and a <= out[-1][1] + tol:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return out


def _z_levels(planes):
    """法向 ±Z 的平面按 (z, 法向符号) 汇总面积与跨度。"""
    out = {}
    for p in planes:
        if abs(p["n"][2]) < 0.999:
            continue
        sign = 1 if p["n"][2] > 0 else -1
        key = (round(p["loc"][2], 2), sign)
        g = out.get(key)
        if g is None:
            g = {"z": key[0], "sign": sign, "areas": 0.0}
            out[key] = g
        g["areas"] += p["area"]
    return out


_AXIS_NAME = ("x", "y", "z")
_OPEN_DIR = {(0, 1): "+x", (0, -1): "-x", (1, 1): "+y", (1, -1): "-y",
             (2, 1): "+z", (2, -1): "-z"}
SLOT_MIN_DEPTH = 3.0     # 槽深下限（mm）：更浅的台阶不算槽
SLOT_MIN_GAP = 5.0       # 断口型槽口宽下限（mm）
SLOT_MIN_POCKET = 20.0   # 内环盲槽口短边下限（mm）：孔/沉孔（Φ≤15）不算槽


def _slot_shoulder(planes, a, s, face_c, depth, b, lo, hi):
    """介于开口面与槽底之间的台阶面（法向 ±axis 的 ledge，比槽口宽）→ 槽肩（T 型槽的宽部）。"""
    cands = []
    for p in planes:
        if abs(p["n"][a]) <= 0.999:
            continue
        inward = s * (face_c - p["loc"][a])
        if not (0.5 < inward < depth - 0.5):
            continue
        lo_p, hi_p = p["bbox"][b], p["bbox"][b + 3]
        if lo_p >= lo - 40.0 and hi_p <= hi + 40.0 and (lo_p < lo - 0.5 or hi_p > hi + 0.5):
            cands.append((inward, lo_p, hi_p))
    if not cands:
        return None
    inward = min(t[0] for t in cands)
    band = [t for t in cands if abs(t[0] - inward) <= 0.5]
    lo_p = min(t[1] for t in band)
    hi_p = max(t[2] for t in band)
    return {"coord": round(face_c - s * inward, 2), "z": round(face_c - s * inward, 2),
            "from": round(lo_p, 2), "to": round(hi_p, 2),
            "width": round(hi_p - lo_p, 2), "depth": round(inward, 2)}


def detect_slots(surfaces, bbox):
    """检测开口在六个外表面（±X/±Y/±Z 任一侧）上的槽/槽腔。

    开口来源两类：
      1) 该侧最外面被槽切成多块 → 沿面内轴 b 的区间断开（通槽/T 型槽口）；
      2) 面里的内环（孔/槽口 wire）→ 局部凹槽（盲槽/腔）口。
    槽底 = 与开口面法向同向、朝内更深、且覆盖槽口的平面；介于两者之间、
    比槽口宽的同向面 = 槽肩（T 型槽宽部）。

    返回 [{dir:'x'|'y'|'z', dir_axis, open_dir:'+z'/'-z'/...,
           open_axis, opening_axis, opening:[lo,hi]（opening_axis 坐标）,
           width, length, top/floor（开口面/槽底沿 open_axis 的坐标）, face,
           depth, shoulder:{coord,z,from,to,width,depth}|None,
           width2, depth1, through}]
    """
    planes = surfaces.get("planes") or []
    bnd = [float(v) for v in bbox[:6]]
    slots = []
    seen = set()

    def _inward_floor(a, s, face_c, b, lo, hi, full_rect=None, near_match=False):
        """同向、朝内更深、覆盖开口（或矩形 full_rect）的最近平面 → (depth, plane)。

        near_match=True（内环盲槽）：槽底平面在原面内两轴的 bbox 应与开口矩形基本同大
        （不允许只是「更大的面碰巧盖住」——否则会把别的腔底误当槽底）。
        """
        best = None
        for p in planes:
            if p["n"][a] * s <= 0.999:
                continue
            inward = s * (face_c - p["loc"][a])
            if inward <= 0.5:
                continue
            if full_rect is not None:
                ok = all(p["bbox"][q] <= full_rect[q][0] + 1.0
                         and p["bbox"][q + 3] >= full_rect[q][1] - 1.0
                         for q in full_rect)
                if near_match and ok:
                    ok = all(p["bbox"][q] >= full_rect[q][0] - 2.0
                             and p["bbox"][q + 3] <= full_rect[q][1] + 2.0
                             for q in full_rect)
            else:
                ok = (p["bbox"][b] <= lo + 1.0 and p["bbox"][b + 3] >= hi - 1.0)
            if ok and (best is None or inward < best[0]):
                best = (inward, p)
        return best

    def _record(a, s, b, lo, hi, face_c, depth, cspan, through):
        c = 3 - a - b
        length = cspan[1] - cspan[0]
        key = (a, s, b, round(lo, 1), round(hi, 1), round(face_c, 1),
               round(depth, 1), round(cspan[0], 1), round(cspan[1], 1))
        if key in seen:
            return
        seen.add(key)
        sh = _slot_shoulder(planes, a, s, face_c, depth, b, lo, hi) if through else None
        slots.append({
            "dir": _AXIS_NAME[c], "dir_axis": c,
            "open_dir": _OPEN_DIR[(a, s)], "open_axis": a, "opening_axis": b,
            "opening": [round(lo, 2), round(hi, 2)], "width": round(hi - lo, 2),
            "top": round(face_c, 2), "floor": round(face_c - s * depth, 2),
            "face": round(face_c, 2), "depth": round(depth, 2),
            "length": round(length, 2),
            "span": [round(cspan[0], 2), round(cspan[1], 2)],
            "shoulder": sh,
            "width2": round(sh["width"], 2) if sh else round(hi - lo, 2),
            "depth1": round(sh["depth"], 2) if sh else round(depth, 2),
            "through": bool(through),
        })

    # ---- 1) 被槽切成多块的外表面：沿面内轴的区间断开（通槽 / T 型槽）---------
    for a in (2, 0, 1):
        for s in (1, -1):
            boundary = bnd[3 + a] if s > 0 else bnd[a]
            outer = [p for p in planes
                     if p["n"][a] * s > 0.999 and abs(p["loc"][a] - boundary) <= 0.6]
            if not outer:
                continue
            other = [i for i in range(3) if i != a]
            for b in (other[1], other[0]):
                spans = [(p["bbox"][b], p["bbox"][b + 3]) for p in outer]
                merged = _merge(spans)
                for i in range(len(merged) - 1):
                    lo, hi = merged[i][1], merged[i + 1][0]
                    if hi - lo <= 0.5:
                        continue
                    got = _inward_floor(a, s, boundary, b, lo, hi)
                    if got is None:
                        continue
                    depth = got[0]
                    if depth < SLOT_MIN_DEPTH or (hi - lo) < SLOT_MIN_GAP:
                        continue
                    c = 3 - a - b
                    _record(a, s, b, lo, hi, boundary, depth,
                            (bnd[c], bnd[3 + c]), True)

    # ---- 2) 面里的内环（孔/槽口 wire）：局部凹槽（盲槽/腔）口 ----------------
    for a in (0, 1, 2):
        for s in (1, -1):
            for p in planes:
                if p["n"][a] * s <= 0.999 or not p.get("inner"):
                    continue
                face_c = p["loc"][a]
                other = [i for i in range(3) if i != a]
                for wb in p["inner"]:
                    ext = {q: (wb[q], wb[q + 3]) for q in other}
                    du = ext[other[0]][1] - ext[other[0]][0]
                    dv = ext[other[1]][1] - ext[other[1]][0]
                    if min(du, dv) < SLOT_MIN_POCKET:
                        continue
                    got = _inward_floor(a, s, face_c, other[0], 0.0, 0.0,
                                        full_rect=ext, near_match=True)
                    if got is None:
                        continue
                    depth = got[0]
                    if depth < SLOT_MIN_DEPTH:
                        continue
                    # 槽走向 = 开口矩形较长的面内轴；开口宽 = 较短轴
                    c, b = (other[0], other[1]) if du >= dv else (other[1], other[0])
                    lo, hi = ext[b]
                    _record(a, s, b, lo, hi, face_c, depth,
                            ext[c], False)

    return slots


def detect_steps(surfaces, bbox, max_step):
    """相邻 ledge 平面之间的小落差台阶（任意轴、任意朝向；不写死特征）。

    ledge 面 = 法向沿轴 a 的平面（|n[a]|>0.999）。对同一轴 a 的两平面 f1/f2：
      - 落差 dz = loc1[a]-loc2[a] ∈ (0.5, max_step]；
      - 沿面内轴 b 相邻（区间相接/重叠）、沿另一面内轴 c 有重叠（≥2mm）。
    返回 [{a, b, c, dz, lo, hi, br:[b0,b1], cr:[c0,c1], edge}]：
      lo/hi = 低/高（沿 a）、br/cr = 台阶在 b/c 轴的范围、edge = 沿 b 的台阶分界点。
    """
    planes = (surfaces or {}).get("planes") or []
    out = []
    seen = set()
    for a in (0, 1, 2):
        ledges = [p for p in planes if abs(float(p["n"][a])) > 0.999]
        others = [i for i in range(3) if i != a]
        for f1 in ledges:
            for f2 in ledges:
                dz = float(f1["loc"][a]) - float(f2["loc"][a])
                if dz <= 0.5 or dz > max_step:
                    continue
                # 真实台阶的两张 ledge 面朝同一侧（朝材料外法向同向）；法向相反的是
                # 两物体相向的内表面（如孔底与腔顶），bbox 重叠会造出假台阶
                if float(f1["n"][a]) * float(f2["n"][a]) <= 0.0:
                    continue
                for b in others:
                    c = [q for q in others if q != b][0]
                    b1 = (f1["bbox"][b], f1["bbox"][b + 3])
                    b2 = (f2["bbox"][b], f2["bbox"][b + 3])
                    gap = max(b1[0], b2[0]) - min(b1[1], b2[1])
                    if gap > 1.0:
                        continue
                    lo_c = max(f1["bbox"][c], f2["bbox"][c])
                    hi_c = min(f1["bbox"][c + 3], f2["bbox"][c + 3])
                    if hi_c - lo_c < 2.0:
                        continue
                    if gap <= -1.0:            # bbox 重叠 → 取交（局部小面）
                        lo_b, hi_b = max(b1[0], b2[0]), min(b1[1], b2[1])
                        edge = 0.5 * (lo_b + hi_b)
                    else:                       # 相接/相邻 → 以接触点为中心的局部窗口
                        edge = 0.5 * (max(b1[0], b2[0]) + min(b1[1], b2[1]))
                        w = max(0.5 * min(b1[1] - b1[0], b2[1] - b2[0]), 2.0)
                        lo_b, hi_b = edge - w, edge + w
                    key = (a, b, round(dz, 2), round(lo_b, 1), round(hi_b, 1),
                           round(lo_c, 1), round(hi_c, 1))
                    if key in seen:
                        continue
                    seen.add(key)
                    out.append({"a": a, "b": b, "c": c, "dz": round(dz, 2),
                                "lo": round(float(f2["loc"][a]), 2),
                                "hi": round(float(f1["loc"][a]), 2),
                                "br": [round(lo_b, 2), round(hi_b, 2)],
                                "cr": [round(lo_c, 2), round(hi_c, 2)],
                                "edge": round(edge, 2)})
    return out


def hole_groups(summary):
    """把 summary 的 holes 归并成「N× 同规格孔」组。

    同 (位置, 轴) 的多段圆柱面合成一根孔柱（多段异径 = 沉孔/阶梯孔），
    再按 (段签名) 归并成组。

    返回 [{axis:0/1/2, count, positions:[[x,y,z]...], segments:[{d,t0,t1}],
           diameter, counterbore:{diameter,depth}|None, depth}]
    """
    det = (summary or {}).get("detected_features") or {}
    holes = det.get("holes") or []

    def axis_index(axis):
        best = max(range(3), key=lambda i: abs(float(axis[i])))
        return best if abs(float(axis[best])) > 0.999 else None

    columns = {}
    for h in holes:
        try:
            d = _r(h.get("diameter_mm") or 0.0)
            ai = axis_index(h.get("axis") or [0, 0, 1])
            if ai is None:
                continue
            rng = h.get("axial_range_mm") or [0.0, 0.0]
            pt = [round(float(v), 1) for v in (h.get("axis_point_mm") or [0.0, 0.0, 0.0])]
            key = (ai, pt[0], pt[1], pt[2])
            col = columns.setdefault(key, {"axis": ai, "point": pt, "segs": set()})
            col["segs"].add((d, _r(rng[0]), _r(rng[1])))
        except Exception:
            continue

    groups = {}
    for col in columns.values():
        segs = tuple(sorted(col["segs"], key=lambda s: (-s[0], s[1])))
        g = groups.setdefault(segs, {"axis": col["axis"], "positions": [], "count": 0})
        g["positions"].append(col["point"])
        g["count"] += 1

    out = []
    for segs, g in groups.items():
        segments = [{"d": s[0], "t0": s[1], "t1": s[2]} for s in segs]
        big, small = segments[0], segments[-1]
        cb = None
        if len(segments) > 1 and big["d"] > small["d"] + 0.01:
            cb = {"diameter": big["d"], "depth": round(abs(big["t1"] - big["t0"]), 2)}
        depth = round(max(s["t1"] for s in segments) - min(s["t0"] for s in segments), 2)
        out.append({"axis": g["axis"], "count": g["count"], "positions": g["positions"],
                    "segments": segments, "diameter": small["d"],
                    "counterbore": cb, "depth": depth})
    out.sort(key=lambda g: (-g["count"], -g["diameter"]))
    return out


def feature_summary(summary, surfaces=None, bbox=None):
    """一份给规则层/渲染层用的特征清单。"""
    groups = hole_groups(summary)
    slots = detect_slots(surfaces, bbox) if surfaces and bbox else []
    axes = sorted({g["axis"] for g in groups})
    dirs = sorted({int(s.get("dir_axis", 0 if s["dir"] == "x" else 1)) for s in slots})
    return {"holes": groups, "slots": slots,
            "hole_axes": axes, "slot_dirs": dirs,
            "complex": bool(slots) or len(axes) > 1 or any(g["counterbore"] for g in groups)}
