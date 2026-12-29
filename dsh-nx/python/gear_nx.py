# -*- coding: utf-8 -*-
"""NXOpen involute cylindrical gear builder — NO GC Toolkit dependency.

Everything is real NX geometry created through the generic NXOpen modelling API:

  * tooth profile : closed periodic studio spline (involute flanks + tip/root arcs)
                    from gear_geom.involute_profile (pure math)
  * external spur : ExtrudeBuilder on the profile section
  * helical       : ThroughCurvesBuilder (solid) through profile sections rotated
                    along the face width (twist = z * tan(beta) / r_pitch)
  * internal      : outer cylinder (extrude of a circle) minus the tooth-space solid
  * herringbone   : two opposite-hand helical lofts, boolean unite

No NXOpen.Features.GCToolsFeatureCollection / CylinderGearBuilder is used, so the
gears do not need the GC Toolkit (and work on NX releases without it).
"""
import math
import gear_geom as G

_KINDS = ("external_spur", "external_helical", "internal_spur",
          "internal_helical", "herringbone", "rack",
          "bevel_straight", "bevel_helical", "bevel_spiral", "bevel_zerol", "worm",
          "worm_wheel")
_ALIASES = {
    "spur": "external_spur", "external": "external_spur",
    "spur_gear": "external_spur", "external_spur_gear": "external_spur",
    "helical": "external_helical", "helical_gear": "external_helical",
    "external_helical_gear": "external_helical",
    "internal": "internal_spur", "internal_spur_gear": "internal_spur",
    "internal_helical_gear": "internal_helical",
    "herringbone": "herringbone", "herringbone_gear": "herringbone",
    "double_helical": "herringbone", "double_helical_gear": "herringbone",
    "rack": "rack", "rack_gear": "rack", "straight_rack": "rack", "tooth_rack": "rack",
    "bevel": "bevel_straight", "bevel_gear": "bevel_straight",
    "straight_bevel": "bevel_straight", "bevel_gear_straight": "bevel_straight",
    "helical_bevel": "bevel_helical", "bevel_gear_helical": "bevel_helical",
    "spiral_bevel": "bevel_spiral", "bevel_gear_spiral": "bevel_spiral",
    "gleason": "bevel_spiral",
    "zerol": "bevel_zerol", "zerol_bevel": "bevel_zerol",
    "bevel_gear_zerol": "bevel_zerol",
    "worm": "worm", "worm_shaft": "worm",
    "worm_wheel": "worm_wheel", "wormwheel": "worm_wheel", "worm_gear": "worm_wheel",
    "wormwheel_gear": "worm_wheel",
}


def _pnt(NX, x, y, z):
    p = NX.Point3d()
    p.X, p.Y, p.Z = float(x), float(y), float(z)
    return p


def _vec(NX, x, y, z):
    v = NX.Vector3d()
    v.X, v.Y, v.Z = float(x), float(y), float(z)
    return v


def _expr(v):
    return ("%.6f" % float(v)).rstrip("0").rstrip(".")


def _spline_closed(part, NX, pts, z, rot):
    """Closed periodic studio spline through the rotated profile points at height z."""
    ca, sa = math.cos(rot), math.sin(rot)
    builder = part.Features.CreateStudioSplineBuilderEx(None)
    builder.Type = NX.Features.StudioSplineBuilderExTypes.ThroughPoints
    builder.Degree = 3
    builder.IsPeriodic = True
    manager = builder.ConstraintManager
    for (x, y) in pts:
        data = manager.CreateGeometricConstraintData()
        data.Point = part.Points.CreatePoint(
            _pnt(NX, x * ca - y * sa, x * sa + y * ca, z))
        manager.Append(data)
    builder.Validate()
    builder.CommitFeature()
    return builder.Curve


def _spline_closed_poles(part, NX, poles, z, rot):
    """Closed periodic cubic B-spline defined BY POLES (a least-squares fit: no
    interpolation ringing / sawtooth ripple).

    Fast path: the fitted periodic B-spline (uniform cubic, `poles`) is sampled at
    `_POLE_SAMPLES` points per pole interval and rebuilt as an NX interpolating Spline
    through those samples with the periodic end tangent (the closing point repeats the
    first).  The UF curve call costs ~0.1 ms where the ByPoles studio-spline builder
    needs ~0.5 s for ~900 poles (one Point object per pole).  Old builder stays as
    fallback."""
    try:
        sm = G.sample_closed_bspline(poles, _POLE_SAMPLES)
        ca, sa = math.cos(rot), math.sin(rot)
        pts3 = [(x * ca - y * sa, x * sa + y * ca, z) for (x, y) in sm]
        pts3.append(pts3[0])
        M = len(poles)
        tx = poles[1][0] - poles[M - 1][0]
        ty = poles[1][1] - poles[M - 1][1]
        tangent = (tx * ca - ty * sa, tx * sa + ty * ca, 0.0)
        return _uf_spline(part, NX, pts3,
                          slopes={0: tangent, len(pts3) - 1: tangent}, uniform=True)
    except Exception:
        pass
    ca, sa = math.cos(rot), math.sin(rot)
    builder = part.Features.CreateStudioSplineBuilderEx(None)
    builder.Type = NX.Features.StudioSplineBuilderExTypes.ByPoles
    builder.Degree = 3
    builder.IsPeriodic = True
    manager = builder.ConstraintManager
    for (x, y) in poles:
        data = manager.CreateGeometricConstraintData()
        data.Point = part.Points.CreatePoint(
            _pnt(NX, x * ca - y * sa, x * sa + y * ca, z))
        manager.Append(data)
    builder.Validate()
    builder.CommitFeature()
    return builder.Curve


def _polyline_section(part, NX, pts, z, rot):
    """Fallback: straight-line closed polygon (exact points, faceted)."""
    ca, sa = math.cos(rot), math.sin(rot)
    p3 = [(x * ca - y * sa, x * sa + y * ca, z) for (x, y) in pts]
    curves = []
    n = len(p3)
    for i in range(n):
        a = p3[i]
        c = p3[(i + 1) % n]
        curves.append(part.Curves.CreateLine(_pnt(NX, *a), _pnt(NX, *c)))
    section = part.Sections.CreateSection(0.0095, 0.01, 0.5)
    rule = part.ScRuleFactory.CreateRuleCurveDumb(curves)
    section.AddToSection([rule], curves[0], NX.NXObject.Null, NX.NXObject.Null,
                         _pnt(NX, *p3[0]), NX.Section.Mode.Create, False)
    return section


def _open_spline(part, NX, pts3):
    """Open cubic interpolating spline through 3D points (one smooth piece between two
    corners): UF curve first (~0.05 ms), StudioSpline builder as fallback."""
    try:
        return _uf_spline(part, NX, pts3)
    except Exception:
        pass
    builder = part.Features.CreateStudioSplineBuilderEx(None)
    builder.Type = NX.Features.StudioSplineBuilderExTypes.ThroughPoints
    builder.Degree = 3
    builder.IsPeriodic = False
    manager = builder.ConstraintManager
    for (x, y, z) in pts3:
        data = manager.CreateGeometricConstraintData()
        data.Point = part.Points.CreatePoint(_pnt(NX, x, y, z))
        manager.Append(data)
    builder.Validate()
    builder.CommitFeature()
    return builder.Curve


def _uf_spline(part, NX, pts3, slopes=None, uniform=False):
    """Interpolating cubic NX Spline through 3D points via the UF curve API.

    UF_CURVE_create_spline_thru_pts creates the same interpolating spline object without
    a feature builder: no feature commit and no per-point part Point objects (measured
    ~0.05 ms vs ~4 ms for a 12-point StudioSpline).  Chord-length parameters; optional
    slope vectors per point index (UF_CURVE_SLOPE_VEC); slope/curvature type NONE (-1)
    everywhere else.  Returns the NXOpen.Spline object."""
    import NXOpen.UF as UFM
    ufc = UFM.UFSession.GetUFSession().Curve
    n = len(pts3)
    if n < 4:
        raise ValueError("a cubic spline needs at least 4 points")
    data = []
    for (x, y, z) in pts3:
        c = UFM.CurvePtSlopeCrvatr_Struct()
        c.Point = [float(x), float(y), float(z)]
        c.SlopeType = -1
        c.CrvatrType = -1
        data.append(c)
    for idx, vec in (slopes or {}).items():
        c = data[idx]
        c.SlopeType = 2
        c.Slope = [float(vec[0]), float(vec[1]), float(vec[2])]
    if uniform:
        # evenly sampled closed curve: uniform knots keep the interpolant calm at the seam
        # (chord-length parameters there let the spline swing: wheel volume +0.14%, loft x20)
        params = [float(i) for i in range(n)]
    else:
        params = [0.0] * n
        acc = 0.0
        for k in range(1, n):
            acc += math.dist(pts3[k], pts3[k - 1])
            params[k] = acc
        if acc <= 0.0:
            params = [float(i) for i in range(n)]
    tag = ufc.CreateSplineThruPts(3, 0, n, data, params, 0)
    return NX.TaggedObjectManager.GetTaggedObject(tag)


def _multi_section(part, NX, pts, z=0.0, rot=0.0, corner_deg=14.0):
    """Section made of several smooth pieces: the polygon is split at its corners
    (turning angle > corner_deg) and each piece becomes its own spline (or line), joined
    into one closed section.  No single spline has to pass through a corner, so there is
    no corner ringing; straight / gentle runs stay exact."""
    ca, sa = math.cos(rot), math.sin(rot)
    P = [(x * ca - y * sa, x * sa + y * ca) for (x, y) in pts]
    n = len(P)
    turn = [0.0] * n
    for i in range(n):
        a = P[i - 1]; b = P[i]; c = P[(i + 1) % n]
        v1 = (b[0] - a[0], b[1] - a[1]); v2 = (c[0] - b[0], c[1] - b[1])
        l1 = math.hypot(*v1); l2 = math.hypot(*v2)
        if l1 < 1e-12 or l2 < 1e-12:
            continue
        cross = (v1[0] * v2[1] - v1[1] * v2[0]) / (l1 * l2)
        dot = (v1[0] * v2[0] + v1[1] * v2[1]) / (l1 * l2)
        turn[i] = abs(math.atan2(cross, dot))
    corners = [i for i in range(n) if turn[i] > math.radians(corner_deg)]
    if len(corners) < 2:
        return None
    curves = []
    m = len(corners)
    for k in range(m):
        i0 = corners[k]
        i1 = corners[(k + 1) % m]
        idx = [i0]
        i = i0
        while i != i1:
            i = (i + 1) % n
            idx.append(i)
        pts3 = [(P[i][0], P[i][1], z) for i in idx]
        if len(pts3) > 4 and _PIECE_TOL > 0.0:
            # Drop samples the chord keeps within _PIECE_TOL: a spline through the kept
            # points follows the same curve, at a fraction of the input points (each
            # through-point costs NX ~0.3-1 ms to build).
            simple = G.simplify_open([(p[0], p[1]) for p in pts3], _PIECE_TOL)
            if len(simple) >= 3:
                pts3 = [(x, y, z) for (x, y) in simple]
        if len(pts3) <= 3:
            for j in range(len(pts3) - 1):
                curves.append(part.Curves.CreateLine(_pnt(NX, *pts3[j]), _pnt(NX, *pts3[j + 1])))
        else:
            curves.append(_open_spline(part, NX, pts3))
    section = part.Sections.CreateSection(0.0095, 0.01, 0.5)
    rule = part.ScRuleFactory.CreateRuleCurveDumb(curves)
    section.AddToSection([rule], curves[0], NX.NXObject.Null, NX.NXObject.Null,
                         _pnt(NX, P[corners[0]][0], P[corners[0]][1], z), NX.Section.Mode.Create, False)
    return section


_CORNER_R = 0.30    # corner blend radius (mm) of the profile before spline resampling
_FIT = True         # section spline: True = least-squares BY-POLES fit, False = through points
_PIECE_TOL = 0.01   # chordal tolerance (mm) when dropping through-points from a profile piece
_POLE_SAMPLES = 4   # samples per pole interval when a fitted periodic B-spline becomes an NX spline


def _sec_u(i, ns):
    """Section fraction along the loft axis: cosine spacing (denser near both ends).
    NX ThroughCurves overshoots in the boundary intervals (the spline through the section
    curves bulges beyond the end sections); small end steps keep that overshoot tiny."""
    return 0.5 * (1.0 - math.cos(math.pi * i / float(ns - 1)))


def _res_n(pts, spacing=0.4, n_min=60, n_max=2000):
    """Profile discretisation count: points (through-spline) or poles (fit spline)."""
    n = int(round(G.polygon_perimeter(pts) / float(spacing)))
    return max(int(n_min), min(int(n_max), n))


def _profile_section(part, NX, pts, z=0.0, rot=0.0, method="auto", n_res=None):
    """Return (Section, method) for the closed profile; spline first, polyline fallback.

    n_res: resample the closed profile to this many evenly spaced (by arc length) points
    before the periodic spline — an interpolating cubic spline through unevenly spaced /
    corner points rings (the visible 'sawtooth' ripples), equal spacing keeps it smooth."""
    mkey = str(method).lower()
    if mkey in ("polyline", "line", "lines", "polygon"):
        return _polyline_section(part, NX, pts, z, rot), "polyline"
    if mkey in ("multi", "pieces"):
        sec = _multi_section(part, NX, pts, z, rot)
        if sec is not None:
            return sec, "multi"
        return _polyline_section(part, NX, pts, z, rot), "polyline"
    if n_res:
        # blend sharp corners (tip / root corners) so the spline cannot ring (spikes),
        # then resample evenly by arc length
        pts = G.round_corners(pts, _CORNER_R)
        use_fit = _FIT
        if mkey in ("fit", "poles", "fit-spline"):
            use_fit = True
        elif mkey in ("spline", "through"):
            use_fit = False
        if use_fit:
            try:
                pts_f = G.round_corners(pts, _CORNER_R * 1.4)   # a bit more corner blending for the fit
                poles, _dev = G.fit_closed_bspline(pts_f, n_res)
                sec = part.Sections.CreateSection(_spline_closed_poles(part, NX, poles, z, rot))
                return sec, "fit-spline"
            except Exception:
                pass
        pts = G.resample_closed(pts, n_res)
    try:
        curve = _spline_closed(part, NX, pts, z, rot)
        section = part.Sections.CreateSection(curve)
        return section, "spline"
    except Exception:
        return _polyline_section(part, NX, pts, z, rot), "polyline"


def _circle_section(part, NX, radius, z=0.0):
    arc = part.Curves.CreateArc(_pnt(NX, 0.0, 0.0, z), _vec(NX, 1.0, 0.0, 0.0),
                                _vec(NX, 0.0, 1.0, 0.0), float(radius), 0.0,
                                2.0 * math.pi)
    return part.Sections.CreateSection(arc)


def _spline_closed3d(part, NX, pts3):
    """Closed periodic studio spline through arbitrary 3D points."""
    builder = part.Features.CreateStudioSplineBuilderEx(None)
    builder.Type = NX.Features.StudioSplineBuilderExTypes.ThroughPoints
    builder.Degree = 3
    builder.IsPeriodic = True
    manager = builder.ConstraintManager
    for (x, y, z) in pts3:
        data = manager.CreateGeometricConstraintData()
        data.Point = part.Points.CreatePoint(_pnt(NX, x, y, z))
        manager.Append(data)
    builder.Validate()
    builder.CommitFeature()
    return builder.Curve


def _polyline_section3d(part, NX, pts3):
    curves = []
    n = len(pts3)
    for i in range(n):
        a = pts3[i]
        b = pts3[(i + 1) % n]
        curves.append(part.Curves.CreateLine(_pnt(NX, *a), _pnt(NX, *b)))
    section = part.Sections.CreateSection(0.0095, 0.01, 0.5)
    rule = part.ScRuleFactory.CreateRuleCurveDumb(curves)
    section.AddToSection([rule], curves[0], NX.NXObject.Null, NX.NXObject.Null,
                         _pnt(NX, *pts3[0]), NX.Section.Mode.Create, False)
    return section


def _section3d(part, NX, pts3, method="auto"):
    """Section from 3D points on an arbitrary plane (spline first, polyline fallback)."""
    if str(method).lower() in ("polyline", "line", "lines", "polygon"):
        return _polyline_section3d(part, NX, pts3), "polyline"
    try:
        return part.Sections.CreateSection(_spline_closed3d(part, NX, pts3)), "spline"
    except Exception:
        return _polyline_section3d(part, NX, pts3), "polyline"


def _bevel_pts3d(pts2d, d, scale, twist):
    """Tredgold equivalent gear outline (2D, z_v teeth) -> bevel gear section in 3D.

    Back-cone unrolling: the sector of the virtual gear holding z teeth (angular span
    2*pi*z/z_v) is unrolled onto the full 360 deg of the gear:
      rho -> cylindrical radius rho * f * cos(delta),  height R/cos(delta) - rho * f * sin(delta)
      phi -> gear angle (phi + pitch_v/2) * z_v / z
    (f = r_v / (m*z_v/2) normalises the rounded virtual tooth count so the pitch circle
    is exactly r = m*z/2).  `scale` shrinks the section about the cone apex (1 = big end,
    (R-b)/R = small end); `twist` rotates about the gear axis Z (helical bevel gears)."""
    delta = d["delta"]
    cd, sd = math.cos(delta), math.sin(delta)
    z = d["z"]
    z_v = d["z_v"]
    Bz = d["R"] / cd
    two_pi = 2.0 * math.pi
    pitch_v = two_pi / z_v
    sector = two_pi * z / z_v
    phi_hi = sector - pitch_v / 2.0
    r_v_int = 0.5 * float(d["module"]) * z_v
    f = (float(d["r"]) / cd) / r_v_int if r_v_int > 0 else 1.0
    k = float(z_v) / float(z)
    ct, st = math.cos(twist), math.sin(twist)
    # reorder the CCW profile so it starts at the sector start (-pitch_v/2)
    tagged = []
    for (u, v) in pts2d:
        phi = math.atan2(v, u)
        if phi < 0.0:
            phi += two_pi
        if phi > two_pi - pitch_v / 2.0:
            tagged.append((phi - two_pi, u, v))
        elif phi <= phi_hi:
            tagged.append((phi, u, v))
    out = []
    for (phi_u, u, v) in tagged:
        rho = math.hypot(u, v) * f
        th = (phi_u + pitch_v / 2.0) * k
        rr = rho * cd
        X = rr * math.cos(th) * scale
        Y = rr * math.sin(th) * scale
        Z = (Bz - rho * sd) * scale
        out.append((X * ct - Y * st, X * st + Y * ct, Z))
    return out


def _extrude(part, NX, section, height):
    builder = part.Features.CreateExtrudeBuilder(NX.Features.Extrude.Null)
    builder.Section = section
    builder.Direction = part.Directions.CreateDirection(
        _pnt(NX, 0.0, 0.0, 0.0), _vec(NX, 0.0, 0.0, 1.0),
        NX.SmartObject.UpdateOption.WithinModeling)
    builder.Limits.StartExtend.Value.SetFormula("0")
    builder.Limits.EndExtend.Value.SetFormula(_expr(height))
    return builder.CommitFeature()


def _loft(part, NX, NXOpen, sections):
    builder = part.Features.CreateThroughCurvesBuilder(None)
    builder.BodyPreference = NXOpen.Features.ThroughCurvesBuilderBodyPreferenceTypes.Solid
    builder.SectionsList.SetContents(list(sections))
    return builder.CommitFeature()


def _boolean(part, NX, NXOpen, target, tool, op):
    builder = part.Features.CreateBooleanBuilder(NXOpen.Features.BooleanFeature.Null)
    builder.Operation = getattr(NX.Features.FeatureBooleanType, op)
    builder.Target = target
    builder.Tool = tool
    return builder.Commit()


def _bodies_of(feature):
    try:
        return list(feature.GetBodies())
    except Exception:
        return []


def _measure(s, NX, bodies):
    box = s.Measurement.GetBoundingBoxProperties(bodies, 0, NX.Point3d(0.0, 0.0, 0.0), False)
    props = s.Measurement.GetBodyProperties(bodies, 0.999, False)
    return {
        "bodies": len(bodies),
        "bboxMin": [box[0][0].X, box[0][0].Y, box[0][0].Z],
        "bboxMax": [box[0][6].X, box[0][6].Y, box[0][6].Z],
        "bboxSize": list(box[2]),
        "volume": float(props[0][1]),
        "area": float(props[0][0]),
        "mass": float(props[0][2]),
        "density": float(props[4]),
        "centroid": [props[2].X, props[2].Y, props[2].Z],
    }


def build_gear(part, s, NXOpen, NX, args):
    """Build an involute cylindrical gear in `part`; return a result dict."""
    kind = str(args.get("kind") or "external_spur").strip().lower().replace("-", "_")
    kind = _ALIASES.get(kind, kind)
    if kind not in _KINDS:
        raise RuntimeError("unsupported gear kind %r — use: %s"
                           % (args.get("kind"), ", ".join(_KINDS)))
    try:
        module = float(args.get("module"))
        teeth = int(round(float(args.get("teeth"))))
    except Exception:
        raise RuntimeError("module (mm) and teeth are required numbers")
    if module <= 0 or teeth < (1 if kind in ("rack", "worm") else 3):
        raise RuntimeError("module must be > 0 and teeth >= 3 (rack: teeth >= 1, worm: starts >= 1)")
    pressure = float(args.get("pressureAngle") if args.get("pressureAngle") is not None else 20.0)
    helix = float(args.get("helixAngle") if args.get("helixAngle") is not None else 0.0)
    face = float(args.get("faceWidth") if args.get("faceWidth") is not None else 20.0)
    if face <= 0:
        raise RuntimeError("faceWidth must be > 0")
    handed = str(args.get("handedness") or "right").strip().lower()
    handed = "left" if handed in ("left", "l", "lh") else "right"
    addendum = float(args.get("addendumFactor") if args.get("addendumFactor") is not None else 1.0)
    clearance = float(args.get("clearance") if args.get("clearance") is not None else 0.25)
    shift = float(args.get("profileShift") if args.get("profileShift") is not None else 0.0)
    root_fillet = args.get("rootFillet")
    root_fillet = True if root_fillet is None else bool(root_fillet)
    n_side = int(args.get("nSide") or 8)
    n_tip = int(args.get("nTip") or 2)
    n_root = int(args.get("nRoot") or 3)
    nsec = max(3, int(args.get("sections") or 9))
    method = str(args.get("method") or "auto").strip().lower()
    if method == "auto" and kind != "worm_wheel":
        # clean profiles (involute gears, bevels, the worm lobe): split at the corners and
        # spline each piece (fast & exact, the corners are piece ends — no ringing);
        # only the worm wheel keeps the 'auto' path = least-squares ByPoles fit
        method = "multi"
    internal = kind.startswith("internal")
    helical_kind = kind in ("external_helical", "internal_helical", "herringbone")
    if helical_kind and abs(helix) < 1e-9:
        raise RuntimeError("helixAngle (deg) is required for %s" % kind)
    if kind == "rack":
        base_thickness = args.get("baseThickness")
        rd = G.rack_dims(module, teeth, pressure, addendum, clearance, shift, base_thickness)
        pts = G.rack_profile(module, teeth, pressure, addendum, clearance, shift, base_thickness)
        # a rack is straight-sided: a spline through the sparse corner points would overshoot
        # along the long straight edges, so the profile is always built from exact line segments
        sec, m = _profile_section(part, NX, pts, 0.0, 0.0, "polyline")
        feat = _extrude(part, NX, sec, face)
        bodies = _bodies_of(feat)
        if not bodies:
            raise RuntimeError("rack build produced no solid body")
        meas = _measure(s, NX, bodies)
        return {
            "kind": "rack", "module": module, "teeth": teeth, "pressureAngle": pressure,
            "faceWidth": face, "addendumFactor": addendum, "clearance": clearance,
            "profileShift": shift, "pitch": round(rd["pitch"], 4),
            "length": round(rd["length"], 4), "height": round(rd["height"], 4),
            "tipWidth": round(rd["w_tip"], 4), "rootWidth": round(rd["w_root"], 4),
            "baseThickness": round(rd["base"], 4),
            "profilePoints": len(pts), "profileArea": round(G.profile_area(pts), 4),
            "curveMethod": m, "features": [str(getattr(feat, "Name", "") or "")],
            "measure": meas,
        }

    if kind in ("bevel_straight", "bevel_helical", "bevel_spiral", "bevel_zerol"):
        cone_angle = float(args.get("coneAngle") if args.get("coneAngle") is not None else 45.0)
        face_factor = args.get("faceFactor")
        face_factor = 0.3 if face_factor is None else float(face_factor)
        face_w = args.get("faceWidth")
        helix_b = float(args.get("helixAngle") if args.get("helixAngle") is not None else 0.0)
        if kind in ("bevel_helical", "bevel_spiral") and abs(helix_b) < 1e-9:
            raise RuntimeError("helixAngle (deg) is required for %s" % kind)
        bd = G.bevel_dims(module, teeth, cone_angle, face_factor, face_w,
                          pressure, addendum, clearance, shift)
        delta = bd["delta"]
        z_big = bd["R"] * math.cos(delta)          # pitch point height of the big end
        z_small = z_big * (1.0 - bd["b"] / bd["R"])
        r_mid = bd["r"] * (1.0 - bd["b"] / (2.0 * bd["R"]))
        sign = 1.0 if handed == "right" else -1.0
        is_arc = kind in ("bevel_spiral", "bevel_zerol")
        ns_default = 9 if is_arc else 7
        ns = max(3, int(args.get("sections") or ns_default))
        fracs = [i / float(ns - 1) for i in range(ns)]
        if kind == "bevel_spiral":
            rots = G.bevel_twist_table(bd, abs(helix_b), sign, fracs)
        elif kind == "bevel_zerol":
            rots = G.bevel_twist_table(bd, 0.0, sign, fracs)
        elif kind == "bevel_helical":
            psi_total = sign * math.tan(math.radians(abs(helix_b))) * bd["b"] / r_mid
            rots = [psi_total * f for f in fracs]
        else:
            rots = [0.0] * ns
        methods = set()
        features = []
        secs = []
        pts2 = None
        _pts0 = G.involute_profile(module, teeth, pressure, 0.0, addendum, clearance, shift,
                                   False, n_side, n_tip, n_root, root_fillet=root_fillet)
        n_res = _res_n(_pts0)
        # straight-bevel approximation: planar gear sections (XY) whose module shrinks
        # linearly toward the cone apex — m(z) = m · z / z_big — lofted along Z
        for i in range(ns):
            frac = _sec_u(i, ns)              # 0 = big end, 1 = small end
            zi = z_big - (z_big - z_small) * frac
            mi = module * zi / z_big
            pts2 = G.involute_profile(mi, teeth, pressure, 0.0, addendum, clearance, shift,
                                      False, n_side, n_tip, n_root, root_fillet=root_fillet)
            sec, m = _profile_section(part, NX, pts2, zi, rots[i], method, n_res)
            methods.add(m)
            secs.append(sec)
        feat = _loft(part, NX, NXOpen, secs)
        features.append(feat)
        bodies = _bodies_of(feat)
        if not bodies:
            raise RuntimeError("bevel gear loft produced no solid body")
        meas = _measure(s, NX, bodies)
        return {
            "kind": kind, "module": module, "teeth": teeth,
            "pressureAngle": pressure,
            "helixAngle": (abs(helix_b) if kind in ("bevel_helical", "bevel_spiral") else 0.0),
            "handedness": handed,
            "faceWidth": round(bd["b"], 4),
            "addendumFactor": addendum, "clearance": clearance, "profileShift": shift,
            "coneAngle": round(cone_angle, 4), "coneDistance": round(bd["R"], 4),
            "equivalentTeeth": bd["z_v"],
            "pitchDiameter": round(bd["pitch_diameter"], 4),
            "tipDiameter": round(bd["tip_diameter"], 4),
            "rootDiameter": round(bd["root_diameter"], 4),
            "twistDeg": round(math.degrees(rots[-1] - rots[0]), 4),
            "midSpiralAngle": (abs(helix_b) if kind == "bevel_spiral" else 0.0),
            "sections": ns, "profilePoints": len(pts2),
            "profileArea": round(G.profile_area(pts2), 4),
            "curveMethod": ",".join(sorted(methods)),
            "features": [str(getattr(f, "Name", "") or "") for f in features],
            "measure": meas,
        }

    if kind == "worm_wheel":
        z2 = teeth
        starts = int(args.get("starts") if args.get("starts") is not None else 1)
        q = float(args.get("q") if args.get("q") is not None else 10.0)
        wd = G.worm_wheel_dims(module, z2, starts, q, face, pressure, addendum, clearance)
        mn = wd["mn"]
        alpha_n_deg = math.degrees(wd["alpha_n"])
        beta_deg = wd["helix_angle"]
        throat = True if args.get("throat") is None else bool(args.get("throat"))
        envelope = True if args.get("envelope") is None else bool(args.get("envelope"))
        sign = 1.0 if handed == "right" else -1.0
        twist_total = sign * wd["twist_total"]
        ns = max(5, int(args.get("sections") or 13))
        if throat or envelope:
            ns = max(ns, 13)
        if envelope:
            d_a1 = q * module + 2.0 * float(addendum) * module
            if face > 0.75 * d_a1 + 1e-9:
                raise RuntimeError(
                    "worm_wheel envelope: faceWidth %.2f > 0.75·d_a1 %.2f — the hob cannot reach "
                    "the face edges, leaving partial edge teeth with spike fins; reduce faceWidth "
                    "(recommended b ≤ 0.75·d_a1 = %g)" % (face, 0.75 * d_a1, 0.75 * d_a1))
        methods = set()
        secs = []
        last_pts = []
        if envelope:
            # 滚刀展成包络: the wheel section at each z is the envelope of the ZA worm hob
            # (worm tip extended by the clearance) under the meshing motion — the true
            # conjugate tooth surface instead of the involute approximation
            n_theta = int(args.get("envelopePoints") or 48)
            n_phi = int(args.get("envelopeSteps") or 240)
            n_res = None
            for i in range(ns):
                frac = _sec_u(i, ns)
                zi = face * frac
                sec_pts = G.worm_wheel_envelope_section(module, z2, starts, q, face, zi,
                                                        pressure, addendum, clearance,
                                                        throat=throat, n_theta=n_theta,
                                                        n_phi=n_phi)
                if sign < 0.0:
                    # left-hand worm: mirror the wheel across the X-Z plane
                    sec_pts = [(x, -y) for (x, y) in sec_pts]
                if n_res is None:
                    n_res = _res_n(sec_pts)
                sec, m = _profile_section(part, NX, sec_pts, zi, 0.0, method, n_res)
                methods.add(m)
                secs.append(sec)
                last_pts = sec_pts
        else:
            pts = G.involute_profile(mn, z2, alpha_n_deg, beta_deg, addendum, clearance, 0.0,
                                     False, n_side, n_tip, n_root, root_fillet=root_fillet)
            if throat:
                # raise the blank crest by one module (outer dia d_e2 = d_a2 + 2m) keeping the
                # root radius and the angle distribution — the involute tooth of a z2-tooth wheel
                # is already pointed before r_a-2m (crossed flanks), so the crest is lifted
                # radially instead of using a larger addendum; the annular throat then clamps
                # every crest down to its arc radius, flanks and roots stay intact
                pts = G.raise_crest(pts, 0.5 * wd["d2"] + 0.5 * module, wd["ra_blank"])
            n_res = _res_n(pts)
            for i in range(ns):
                frac = _sec_u(i, ns)
                zi = face * frac
                sec_pts = pts
                if throat:
                    # annular (toroidal) throat: the axial section of the throat surface is the
                    # arc of radius r_throat about the worm axis, so at axial position z the crest
                    # radius is a - sqrt(r_throat^2 - (z - b/2)^2) — every tooth crest is clamped
                    # to that radius; flanks below it and the root are untouched
                    r_lim = G.throat_tip_radius(wd, zi)
                    if r_lim < wd["ra_blank"] - 1e-9:
                        sec_pts = G.clamp_radius(pts, r_lim)
                sec, m = _profile_section(part, NX, sec_pts, zi, twist_total * frac, method, n_res)
                methods.add(m)
                secs.append(sec)
                last_pts = sec_pts
        feat = _loft(part, NX, NXOpen, secs)
        bodies = _bodies_of(feat)
        if not bodies:
            raise RuntimeError("worm wheel loft produced no solid body")
        wheel_body = bodies[0]
        features = [feat]
        meas = _measure(s, NX, bodies)
        return {
            "kind": "worm_wheel", "module": module, "teeth": z2, "starts": starts, "q": q,
            "envelope": bool(envelope),
            "pressureAngle": pressure, "faceWidth": round(face, 4),
            "helixAngle": round(beta_deg, 4), "leadAngle": round(wd["lead_angle"], 4),
            "handedness": handed, "centerDistance": round(wd["center_distance"], 4),
            "throatRadius": round(wd["throat_radius"], 4), "throat": bool(throat),
            "pitchDiameter": round(wd["pitch_diameter"], 4),
            "tipDiameter": round(wd["tip_diameter"], 4),
            "outerDiameter": round(wd["outer_diameter"] if throat else wd["tip_diameter"], 4),
            "rootDiameter": round(wd["root_diameter"], 4),
            "twistDeg": round(math.degrees(twist_total), 4),
            "sections": ns, "profilePoints": len(last_pts),
            "profileArea": round(G.profile_area(last_pts), 4),
            "curveMethod": ",".join(sorted(methods)),
            "features": [str(getattr(f, "Name", "") or "") for f in features],
            "measure": meas,
        }

    if kind == "worm":
        starts = int(teeth)
        q = float(args.get("q") if args.get("q") is not None else 10.0)
        length = face if args.get("faceWidth") is not None else 40.0
        if length <= 0:
            raise RuntimeError("faceWidth (worm length) must be > 0")
        wd = G.worm_dims(module, starts, q, length, pressure, addendum, clearance)
        pts = G.worm_profile(module, starts, q, pressure, addendum, clearance)
        n_res = _res_n(pts, spacing=0.3, n_min=60)
        turns = length / wd["lead"]
        ns = int(args.get("sections")) if args.get("sections") else max(9, int(math.ceil(turns * 10.0)) + 1)
        sign = 1.0 if handed == "right" else -1.0
        methods = set()
        secs = []
        for i in range(ns):
            zi = length * _sec_u(i, ns)
            phi = sign * 2.0 * math.pi * zi / wd["lead"]
            # the lobe tip arc is wide: the profile is arc-length resampled so the spline
            # follows it smoothly (a spline through the sparse raw crest points dipped into
            # a V-dent — the raw profile has 24 tip points, uniform resampling keeps it)
            sec, m = _profile_section(part, NX, pts, zi, phi, method, n_res)
            methods.add(m)
            secs.append(sec)
        feat = _loft(part, NX, NXOpen, secs)
        bodies = _bodies_of(feat)
        if not bodies:
            raise RuntimeError("worm loft produced no solid body")
        meas = _measure(s, NX, bodies)
        return {
            "kind": "worm", "module": module, "teeth": starts, "starts": starts,
            "pressureAngle": pressure, "faceWidth": round(length, 4),
            "length": round(length, 4), "q": q,
            "pitch": round(wd["pitch"], 4), "lead": round(wd["lead"], 4),
            "leadAngle": round(wd["lead_angle"], 4),
            "pitchDiameter": round(wd["pitch_diameter"], 4),
            "tipDiameter": round(wd["tip_diameter"], 4),
            "rootDiameter": round(wd["root_diameter"], 4),
            "handedness": handed,
            "twistDeg": round(math.degrees(sign * 2.0 * math.pi * length / wd["lead"]), 4),
            "sections": ns, "profilePoints": len(pts),
            "profileArea": round(G.profile_area(pts), 4),
            "profileAreaAnalytic": round(G.worm_area_analytic(module, starts, q, pressure, addendum, clearance), 4),
            "curveMethod": ",".join(sorted(methods)),
            "features": [str(getattr(feat, "Name", "") or "")],
            "measure": meas,
        }

    dims = G.gear_dims(module, teeth, pressure, helix, addendum, clearance, shift, internal)
    pts = G.involute_profile(module, teeth, pressure, helix, addendum, clearance, shift,
                             internal, n_side, n_tip, n_root, root_fillet=root_fillet)
    if len(pts) < 6:
        raise RuntimeError("tooth profile collapsed (%d points)" % len(pts))

    sign = 1.0 if handed == "right" else -1.0
    if args.get("twist") is not None:
        twist_total = math.radians(float(args.get("twist")))
        handed = "right" if twist_total >= 0 else "left"
    else:
        twist_total = sign * G.twist_rate(module, teeth, helix, pressure) * face

    methods = set()
    features = []
    if kind == "external_spur":
        n_res = _res_n(pts)
        sec, m = _profile_section(part, NX, pts, 0.0, 0.0, method, n_res)
        methods.add(m)
        feat = _extrude(part, NX, sec, face)
        features.append(feat)
        bodies = _bodies_of(feat)
    elif kind == "external_helical":
        secs = []
        n_res = _res_n(pts)
        for i in range(nsec):
            frac = _sec_u(i, nsec)
            sec, m = _profile_section(part, NX, pts, face * frac, twist_total * frac, method, n_res)
            methods.add(m)
            secs.append(sec)
        feat = _loft(part, NX, NXOpen, secs)
        features.append(feat)
        bodies = _bodies_of(feat)
    elif kind == "herringbone":
        half = 0.5 * face
        n2 = max(3, nsec // 2 + 1)
        secs1 = []
        n_res = _res_n(pts)
        for i in range(n2):
            frac = _sec_u(i, n2)
            sec, m = _profile_section(part, NX, pts, half * frac, 0.5 * twist_total * frac, method, n_res)
            methods.add(m)
            secs1.append(sec)
        f1 = _loft(part, NX, NXOpen, secs1)
        secs2 = []
        for i in range(n2):
            frac = _sec_u(i, n2)
            sec, m = _profile_section(part, NX, pts, half + half * frac,
                                      0.5 * twist_total * (1.0 - frac), method, n_res)
            methods.add(m)
            secs2.append(sec)
        f2 = _loft(part, NX, NXOpen, secs2)
        b1 = _bodies_of(f1)
        b2 = _bodies_of(f2)
        if not b1 or not b2:
            raise RuntimeError("herringbone loft produced no solid body")
        feat = _boolean(part, NX, NXOpen, b1[0], b2[0], "Unite")
        features.extend([f1, f2, feat])
        bodies = _bodies_of(feat) or b1
    else:  # internal_spur / internal_helical
        outer_d = args.get("outerDiameter")
        outer_d = float(outer_d) if outer_d is not None else 2.0 * (dims["rf"] + 2.5 * module)
        if outer_d <= 2.0 * dims["rf"]:
            raise RuntimeError("outerDiameter (%.3f) must exceed the root diameter (%.3f)"
                               % (outer_d, 2.0 * dims["rf"]))
        outer_sec = _circle_section(part, NX, 0.5 * outer_d, 0.0)
        f_outer = _extrude(part, NX, outer_sec, face)
        n_res = _res_n(pts)
        if kind == "internal_spur":
            sec, m = _profile_section(part, NX, pts, 0.0, 0.0, method, n_res)
            methods.add(m)
            f_in = _extrude(part, NX, sec, face)
        else:
            secs = []
            for i in range(nsec):
                frac = _sec_u(i, nsec)
                sec, m = _profile_section(part, NX, pts, face * frac, twist_total * frac, method, n_res)
                methods.add(m)
                secs.append(sec)
            f_in = _loft(part, NX, NXOpen, secs)
        b_out = _bodies_of(f_outer)
        b_in = _bodies_of(f_in)
        if not b_out or not b_in:
            raise RuntimeError("internal gear blank or tooth-space solid missing")
        feat = _boolean(part, NX, NXOpen, b_out[0], b_in[0], "Subtract")
        features.extend([f_outer, f_in, feat])
        bodies = _bodies_of(feat) or b_out

    if not bodies:
        raise RuntimeError("gear build produced no solid body")
    meas = _measure(s, NX, bodies)
    return {
        "kind": kind,
        "module": module,
        "teeth": teeth,
        "pressureAngle": pressure,
        "helixAngle": helix,
        "faceWidth": face,
        "handedness": handed,
        "addendumFactor": addendum,
        "clearance": clearance,
        "profileShift": shift,
        "rootFillet": bool(root_fillet and not internal and (dims["ra"] - dims["rb"] > 0.12 * dims["mt"])),
        "pitchDiameter": round(2.0 * dims["r"], 4),
        "baseDiameter": round(2.0 * dims["rb"], 4),
        "tipDiameter": round(2.0 * dims["ra"], 4),
        "rootDiameter": round(2.0 * dims["rf"], 4),
        "twistDeg": round(math.degrees(twist_total), 4),
        "sections": nsec if helical_kind else 1,
        "profilePoints": len(pts),
        "profileArea": round(G.profile_area(pts), 4),
        "curveMethod": ",".join(sorted(methods)) or "circle",
        "features": [str(getattr(f, "Name", "") or "") for f in features],
        "measure": meas,
    }
