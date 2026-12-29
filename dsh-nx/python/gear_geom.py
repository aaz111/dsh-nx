# -*- coding: utf-8 -*-
"""Involute cylindrical gear geometry (pure math; no NX / GC Toolkit dependency).

Used by gear_nx.py (the NXOpen side) and by the unit tests in tests/test_gear_geom.py.

Conventions
-----------
* module is the NORMAL module m_n; for a helical gear the transverse module is
  m_t = m_n / cos(beta) and the transverse pressure angle is
  alpha_t = atan(tan(alpha_n) / cos(beta)) — the profile below is built in the
  transverse plane, then twisted along the face width.
* external gear: pitch radius r = m_t·z/2, base radius rb = r·cos(alpha_t),
  tip radius ra = r + (ha* + x)·m_t, root radius rf = r − (ha* + c* − x)·m_t,
  tooth half-angle at the pitch circle = pi/(2z) + 2·x·tan(alpha_t)/z.
* internal gear: teeth point inward — tip radius ra = r − (ha* − x)·m_t,
  root radius rf = r + (ha* + c* + x)·m_t, half-angle = pi/(2z) − 2·x·tan(alpha_t)/z.
* involute flank (external): theta(rho) = half + inv(alpha_t) − inv(alpha_rho) measured
  from the tooth centre line (tooth narrows toward the tip).
* below the base circle the involute does not exist. With root_fillet=True the flank is
  carried down to r_t = rb + 0.35·m_t and joined to the root circle by a cubic Bezier
  transition (tangent to the involute at r_t and to the root circle at angle
  0.922·pi/z from the tooth centre) — fitted against the NX GC feature's root fillet
  (deviation ≤ 0.13 mm at the root, ≤ 0.005 mm on the flanks for m2 z20). With
  root_fillet=False the old radial connector is used (sharp corner, deviation up to
  1.28 mm at the root).
"""
import math


def _inv(a):
    """Involute function inv(a) = tan(a) - a."""
    return math.tan(a) - a


def gear_dims(module, teeth, pressure_angle=20.0, helix_angle=0.0,
              addendum=1.0, clearance=0.25, profile_shift=0.0, internal=False):
    """Transverse-plane dimensions of an involute cylindrical gear (all mm / rad)."""
    z = int(teeth)
    if z < 3:
        raise ValueError("teeth must be >= 3")
    module = float(module)
    if module <= 0:
        raise ValueError("module must be > 0")
    beta = math.radians(float(helix_angle))
    if abs(beta) >= math.radians(80.0):
        raise ValueError("helix angle must be < 80 degrees")
    mt = module / math.cos(beta)
    alpha_t = math.atan(math.tan(math.radians(float(pressure_angle))) / math.cos(beta))
    r = 0.5 * mt * z
    rb = r * math.cos(alpha_t)
    if internal:
        ra = r - (float(addendum) - float(profile_shift)) * mt
        rf = r + (float(addendum) + float(clearance) + float(profile_shift)) * mt
    else:
        ra = r + (float(addendum) + float(profile_shift)) * mt
        rf = r - (float(addendum) + float(clearance) - float(profile_shift)) * mt
    return {
        "z": z, "module": module, "mt": mt, "alpha_t": alpha_t,
        "r": r, "rb": rb, "ra": ra, "rf": rf,
        "helix_angle": float(helix_angle), "internal": bool(internal),
        "addendum": float(addendum), "clearance": float(clearance),
        "profile_shift": float(profile_shift), "pressure_angle": float(pressure_angle),
    }


def twist_rate(module, teeth, helix_angle=0.0, pressure_angle=20.0):
    """d(theta)/dz (rad per mm) of the tooth trace on the pitch cylinder: tan(beta) / r."""
    d = gear_dims(module, teeth, pressure_angle, helix_angle)
    return math.tan(math.radians(float(helix_angle))) / d["r"]


def dedupe(points, eps=1e-6):
    out = []
    for p in points:
        if not out or abs(p[0] - out[-1][0]) > eps or abs(p[1] - out[-1][1]) > eps:
            out.append(p)
    if len(out) > 1 and abs(out[0][0] - out[-1][0]) <= eps and abs(out[0][1] - out[-1][1]) <= eps:
        out.pop()
    return out


def simplify_open(points, tol=0.01):
    """Ramer-Douglas-Peucker simplification of an OPEN polyline (both end points kept).

    Returns a subset of the input points: every dropped point lies within `tol` (mm) of
    the chord of the kept neighbours, so the polyline and the spline through the kept
    points stay within that bound.  A through-points NX spline costs ~0.3-1 ms per input
    point, and the raw profile samples (a tooth tip arc sampled 64-120 times, for one)
    are far denser than a cubic spline needs: simplifying a piece before creating the
    spline cuts the build time without changing the fitted geometry at that scale."""
    P = list(points)
    n = len(P)
    if n <= 3 or tol <= 0.0:
        return P
    keep = [False] * n
    keep[0] = keep[n - 1] = True
    stack = [(0, n - 1)]
    while stack:
        i, j = stack.pop()
        ax, ay = P[i]
        bx, by = P[j]
        dx, dy = bx - ax, by - ay
        L2 = dx * dx + dy * dy
        best = -1.0
        idx = -1
        for k in range(i + 1, j):
            px, py = P[k]
            if L2 <= 1e-18:
                d = math.hypot(px - ax, py - ay)
            else:
                t = ((px - ax) * dx + (py - ay) * dy) / L2
                d = math.hypot(px - (ax + t * dx), py - (ay + t * dy))
            if d > best:
                best = d
                idx = k
        if best > tol and idx >= 0:
            keep[idx] = True
            stack.append((i, idx))
            stack.append((idx, j))
    return [p for p, k in zip(P, keep) if k]


def _bezier(p0, p1, p2, p3, n):
    pts = []
    for i in range(n + 1):
        t = i / float(n)
        mt = 1.0 - t
        x = mt * mt * mt * p0[0] + 3 * mt * mt * t * p1[0] + 3 * mt * t * t * p2[0] + t * t * t * p3[0]
        y = mt * mt * mt * p0[1] + 3 * mt * mt * t * p1[1] + 3 * mt * t * t * p2[1] + t * t * t * p3[1]
        pts.append((x, y))
    pts[0] = p0
    pts[-1] = p3
    return pts


def involute_profile(module, teeth, pressure_angle=20.0, helix_angle=0.0,
                     addendum=1.0, clearance=0.25, profile_shift=0.0,
                     internal=False, n_side=8, n_tip=2, n_root=3,
                     root_fillet=True):
    """Closed transverse tooth profile as [(x, y), ...] (CCW, first point not repeated).

    external: all teeth around the outer rim (the gear blank outline)
    internal: the tooth-space outline of the internal gear (teeth point inward)
    root_fillet: external gears only — Bezier root transition (see module docstring);
                 False keeps the plain radial connector from the root circle to the base circle.
    """
    d = gear_dims(module, teeth, pressure_angle, helix_angle,
                  addendum, clearance, profile_shift, internal)
    z = d["z"]
    mt = d["mt"]
    alpha_t = d["alpha_t"]
    rb = d["rb"]
    ra = d["ra"]
    rf = d["rf"]
    if ra <= 0 or rf <= 0 or rf >= ra and not internal:
        raise ValueError("gear dimensions collapsed: ra=%.3f rf=%.3f" % (ra, rf))
    if internal and ra >= rf:
        raise ValueError("internal gear has no tooth depth: ra=%.3f rf=%.3f" % (ra, rf))
    inv_a = _inv(alpha_t)
    half = math.pi / (2.0 * z) + 2.0 * float(profile_shift) * math.tan(alpha_t) / z
    if internal:
        half = math.pi / (2.0 * z) - 2.0 * float(profile_shift) * math.tan(alpha_t) / z

    def phi(rho):
        rr = max(rho, rb)
        a_rho = math.acos(min(1.0, rb / rr))
        if internal:
            # internal gear: tooth widens toward the root (radius grows) -> +inv(a_rho)
            return half + (_inv(a_rho) - inv_a)
        # external gear: tooth narrows toward the tip -> half + inv(a) - inv(a_rho)
        return half + (inv_a - _inv(a_rho))

    n_side = max(1, int(n_side))
    n_tip = max(1, int(n_tip))
    n_root = max(1, int(n_root))
    pts = []
    if internal:
        r_tip = max(ra, rb)
        if r_tip >= rf:
            r_tip = ra
        for k in range(z):
            th0 = 2.0 * math.pi * k / z
            for i in range(n_side + 1):
                rho = rf + (r_tip - rf) * i / n_side
                ang = th0 - phi(rho)
                pts.append((rho * math.cos(ang), rho * math.sin(ang)))
            for i in range(1, n_tip + 1):
                ang = th0 - phi(r_tip) + (2.0 * phi(r_tip)) * i / n_tip
                pts.append((r_tip * math.cos(ang), r_tip * math.sin(ang)))
            for i in range(1, n_side + 1):
                rho = r_tip + (rf - r_tip) * i / n_side
                ang = th0 + phi(rho)
                pts.append((rho * math.cos(ang), rho * math.sin(ang)))
            a0 = th0 + phi(rf)
            a1 = th0 + 2.0 * math.pi / z - phi(rf)
            for i in range(1, n_root + 1):
                ang = a0 + (a1 - a0) * i / n_root
                pts.append((rf * math.cos(ang), rf * math.sin(ang)))
    else:
        # root transition (Bezier) constants fitted to the NX GC feature root fillet:
        # flank carried down to r_t = rb + 0.35·mt, root tangency at 0.922·pi/z
        rt = rb + 0.35 * mt
        alpha_r = 0.922 * math.pi / z
        use_fillet = bool(root_fillet) and ra - rb > 0.12 * mt and rt < ra - 0.05 * mt
        if use_fillet:
            def invp(rho):
                ang = -phi(rho)
                return (rho * math.cos(ang), rho * math.sin(ang))

            P0 = (rf * math.cos(-alpha_r), rf * math.sin(-alpha_r))
            P3 = invp(rt)
            T0 = (math.sin(alpha_r), math.cos(alpha_r))          # +e_theta at angle -alpha_r
            h = 1e-4
            q1 = invp(rt - h)
            q2 = invp(min(ra, rt + h))
            tv = (q2[0] - q1[0], q2[1] - q1[1])
            tl = math.hypot(tv[0], tv[1]) or 1.0
            T3 = (tv[0] / tl, tv[1] / tl)
            L = math.hypot(P3[0] - P0[0], P3[1] - P0[1])
            c = 0.45
            P1 = (P0[0] + c * L * T0[0], P0[1] + c * L * T0[1])
            P2 = (P3[0] - c * L * T3[0], P3[1] - c * L * T3[1])
            fl = _bezier(P0, P1, P2, P3, 8)
            fr = [(x, -y) for (x, y) in reversed(fl)]          # right side = mirror across the tooth axis
            for k in range(z):
                th0 = 2.0 * math.pi * k / z
                ct, st = math.cos(th0), math.sin(th0)

                def rot(x, y, _ct=ct, _st=st):
                    return (x * _ct - y * _st, x * _st + y * _ct)

                for (x, y) in fl[:-1]:
                    pts.append(rot(x, y))
                for i in range(n_side + 1):
                    rho = rt + (ra - rt) * i / n_side
                    ang = -phi(rho)
                    pts.append(rot(rho * math.cos(ang), rho * math.sin(ang)))
                for i in range(1, n_tip + 1):
                    ang = -phi(ra) + 2.0 * phi(ra) * i / n_tip
                    pts.append(rot(ra * math.cos(ang), ra * math.sin(ang)))
                for i in range(1, n_side + 1):
                    rho = ra - (ra - rt) * i / n_side
                    ang = phi(rho)
                    pts.append(rot(rho * math.cos(ang), rho * math.sin(ang)))
                for (x, y) in fr[1:]:
                    pts.append(rot(x, y))
                for i in range(1, n_root + 1):
                    ang = alpha_r + (2.0 * math.pi / z - 2.0 * alpha_r) * i / n_root
                    pts.append(rot(rf * math.cos(ang), rf * math.sin(ang)))
        else:
            r_start = max(rf, rb)
            for k in range(z):
                th0 = 2.0 * math.pi * k / z
                for i in range(n_side + 1):
                    rho = r_start + (ra - r_start) * i / n_side
                    ang = th0 - phi(rho)
                    pts.append((rho * math.cos(ang), rho * math.sin(ang)))
                for i in range(1, n_tip + 1):
                    ang = th0 - phi(ra) + (2.0 * phi(ra)) * i / n_tip
                    pts.append((ra * math.cos(ang), ra * math.sin(ang)))
                for i in range(1, n_side + 1):
                    rho = ra - (ra - r_start) * i / n_side
                    ang = th0 + phi(rho)
                    pts.append((rho * math.cos(ang), rho * math.sin(ang)))
                a0 = th0 + phi(r_start)
                a1 = th0 + 2.0 * math.pi / z - phi(r_start)
                for i in range(1, n_root + 1):
                    ang = a0 + (a1 - a0) * i / n_root
                    pts.append((rf * math.cos(ang), rf * math.sin(ang)))
    return dedupe(pts)


def raise_crest(points, r_from, r_new):
    """Radially lift the part of a closed profile above r_from up to radius r_new.

    Angles are kept, so the tip arc widens in proportion — used to build the raised blank of
    a worm wheel (outer dia d_e2 = d_a2 + 2m) without moving the root or making the involute
    flanks cross (an addendum of 2m would point the tooth before the tip)."""
    rs = [math.hypot(x, y) for (x, y) in points]
    r_old = max(rs) if rs else 0.0
    if r_new <= r_old or r_from >= r_old:
        return list(points)
    k = (r_new - r_from) / (r_old - r_from)
    out = []
    for (x, y), r in zip(points, rs):
        if r > r_from:
            s = (r_from + (r - r_from) * k) / r
            out.append((x * s, y * s))
        else:
            out.append((x, y))
    return out


def clamp_radius(points, r_max):
    """Clamp every profile point to radius <= r_max, keeping its angle.  The involute flank
    above r_max folds onto the arc of radius r_max, so the result is the same outline as a
    tooth whose crest lies on r_max (flanks below r_max and the root are unchanged)."""
    out = []
    for (x, y) in points:
        r = math.hypot(x, y)
        if r > r_max and r > 0.0:
            s = r_max / r
            out.append((x * s, y * s))
        else:
            out.append((x, y))
    return out


def throat_tip_radius(d, z):
    """Crest radius of a raised worm-wheel blank at axial position z after the annular
    (toroidal) throat cut:  a - sqrt(r_throat^2 - (z - b/2)^2)  inside the throat,
    the raised blank radius r_a_blank outside."""
    dz = float(z) - 0.5 * float(d["face_width"])
    rt = float(d["throat_radius"])
    if abs(dz) >= rt:
        return float(d["ra_blank"])
    return min(float(d["ra_blank"]),
               float(d["center_distance"]) - math.sqrt(rt * rt - dz * dz))


def worm_wheel_envelope_section(module, teeth, starts=1, q=10.0, face_width=20.0,
                                z=0.0, pressure_angle=20.0, addendum=1.0, clearance=0.25,
                                throat=True, n_theta=48, n_phi=180, smooth_deg=0.18):
    """Transverse section (wheel axial position z) of a worm wheel generated as the
    ENVELOPE of a ZA worm hob (滚刀展成).

    The hob is the ZA worm with its tip lengthened by the clearance:
    r_a_hob = r + (ha + c)·m, r_f_hob = r − (ha + c)·m — so it cuts the wheel root to
    a − r_a_hob = r2 − (ha+c)m and leaves the flank as the true conjugate surface.
    In the fixed plane Z = z the hob section of instant φ is the φ=0 section
    (derived from the helical surface: for profile point (rho, psi)
        alpha = pi − asin(d/rho),  X = (alpha − psi − φ)/k,  Y = a + rho·cos(alpha))
    translated by −φ/k along X and rotated by −φ·z1/z2 about the wheel axis.
    The wheel keeps the material outside the swept region: along every ray θ the
    outer boundary is r_tip(z) (blank throat) when not cut, otherwise the swept
    envelope boundary found by bisection (removed region is monotone along the ray).
    Returns 30·n_theta points (closed polygon, tooth centred at 90° in z = face/2)."""
    z2 = int(teeth)
    z1 = int(starts)
    module = float(module)
    q = float(q)
    face = float(face_width)
    r = 0.5 * q * module                 # worm pitch radius
    r2 = 0.5 * z2 * module               # wheel pitch radius
    a = 0.5 * (q * module + z2 * module)  # centre distance
    p = math.pi * module                 # axial pitch
    lead = z1 * p
    k = 2.0 * math.pi / lead             # rad per mm along the worm axis
    z0 = 0.5 * face
    d = float(z) - z0
    ta = math.tan(math.radians(float(pressure_angle)))
    ra_h = r + (float(addendum) + float(clearance)) * module
    rf_h = r - (float(addendum) + float(clearance)) * module
    ra2_h = ra_h * ra_h
    rf2_h = rf_h * rf_h
    half_c = 0.5 * math.pi
    coef = 2.0 * math.pi * ta / p
    # blank tip radius: throat torus (turned throat) or plain tip circle
    if throat:
        rt = r - float(addendum) * module
        ra_blank = r2 + (float(addendum) + 1.0) * module
        if abs(d) < rt:
            r_top = min(ra_blank, a - math.sqrt(rt * rt - d * d))
        else:
            r_top = ra_blank
    else:
        r_top = r2 + float(addendum) * module
    # meshing motion samples: phi = worm rotation, wheel turns phi*z1/z2
    phis = []
    for i in range(int(n_phi)):
        phi = 2.0 * math.pi * i / float(n_phi)
        psiw = phi * z1 / z2
        phis.append((math.cos(psiw), math.sin(psiw), phi / k))

    def removed(x, y):
        for (cs, sn, sh) in phis:
            xc = cs * x - sn * y + sh
            yc = sn * x + cs * y
            dy = yc - a
            rho2 = dy * dy + d * d
            if rho2 > ra2_h or rho2 < rf2_h:
                continue
            rho = math.sqrt(rho2)
            alpha = math.atan2(d, dy)
            if alpha < 0.0:
                alpha += 2.0 * math.pi
            psi = alpha - k * xc
            if psi > math.pi:
                psi -= 2.0 * math.pi
            elif psi < -math.pi:
                psi += 2.0 * math.pi
            if abs(psi) <= half_c + (r - rho) * coef:
                return True
        return False

    n = int(n_theta)
    # one meshing cycle (φ = 0..2π) turns the wheel by one tooth pitch (12°): the swept cut
    # near the top carves ONE tooth space; the wheel is 30-fold symmetric about its axis, so
    # the sector θ ∈ [84°, 96°] (tooth at 90° in the centre plane) is replicated 30 times
    fine = 4 if smooth_deg and smooth_deg > 0.0 else 1
    nf = n * fine
    stepf = 2.0 * math.pi / (30.0 * nf)
    th0 = math.radians(90.0) - 0.5 * stepf * nf   # sector start (tooth at 90° in z0)
    r_lo = r2 - (float(addendum) + float(clearance)) * module - 0.05
    rad_f = []
    for j in range(nf):
        th = th0 + stepf * j
        ct, st = math.cos(th), math.sin(th)
        if not removed(r_top * ct, r_top * st):
            rb = r_top
        else:
            hi, lo = r_top, r_lo
            for _ in range(14):
                mid = 0.5 * (lo + hi)
                if removed(mid * ct, mid * st):
                    hi = mid
                else:
                    lo = mid
            rb = 0.5 * (lo + hi)
        rad_f.append(rb)
    if fine > 1:
        # slight angular gaussian smoothing rounds the sharp crest / root corners of the
        # r(θ) polygon — the spline through un-rounded corner samples rings (spikes)
        sd = math.radians(float(smooth_deg)) / stepf
        kk = max(1, int(3.0 * sd))
        wts = [math.exp(-0.5 * (i / sd) ** 2) for i in range(-kk, kk + 1)]
        wsum = sum(wts)
        rad_s = []
        for j in range(nf):
            acc = 0.0
            for i, wv in zip(range(-kk, kk + 1), wts):
                acc += wv * rad_f[(j + i) % nf]
            rad_s.append(acc / wsum)
        rad_f = rad_s
    # despike: narrow local bumps inside the tooth groove (the swept cut near the wheel
    # face edges leaves small un-cut knobs) — a point well below the tooth crest level that
    # rises > 0.35 above BOTH side valleys (within +-0.8 deg) is sunk to the valley level.
    # Monotone flank slopes and the crest itself (r >= rmax - 0.25) are untouched.
    if fine > 1 and nf > 8:
        kmax = max(2, int(round(math.radians(0.8) / stepf)))
        rmax_f = max(rad_f)
        for _pass in range(12):
            changed = False
            for i in range(nf):
                v = rad_f[i]
                if v >= rmax_f - 0.25:
                    continue
                lm = v
                for dk in range(1, kmax + 1):
                    u = rad_f[(i - dk) % nf]
                    if u < lm:
                        lm = u
                if v - lm <= 0.35:
                    continue
                rm = v
                for dk in range(1, kmax + 1):
                    u = rad_f[(i + dk) % nf]
                    if u < rm:
                        rm = u
                if v - rm > 0.35:
                    rad_f[i] = lm if lm < rm else rm
                    changed = True
            if not changed:
                break
    sector = []
    for j in range(n):
        th = th0 + stepf * j * fine
        rr = rad_f[j * fine]
        sector.append((rr * math.cos(th), rr * math.sin(th)))
    pts = []
    for k in range(30):
        ang = 2.0 * math.pi * k / 30.0
        ca, sa = math.cos(ang), math.sin(ang)
        for (x, y) in sector:
            pts.append((x * ca - y * sa, x * sa + y * ca))
    return pts


def round_corners(points, radius=0.15, min_angle_deg=22.0, blend=4):
    """Replace sharp polygon corners (turning angle > min_angle_deg) by a short quadratic
    blend of ~radius; straight runs and gentler vertices are kept.

    A periodic cubic spline interpolating an un-rounded corner overshoots (a thin raised
    ridge/spike along the tooth crest edge); a small true blend removes the ringing."""
    P = list(points)
    n = len(P)
    if radius <= 0.0 or n < 4:
        return P
    out = []
    rad_min = math.radians(float(min_angle_deg))
    for i in range(n):
        p0 = P[i - 1]
        p1 = P[i]
        p2 = P[(i + 1) % n]
        v1x, v1y = p1[0] - p0[0], p1[1] - p0[1]
        v2x, v2y = p2[0] - p1[0], p2[1] - p1[1]
        L1 = math.hypot(v1x, v1y)
        L2 = math.hypot(v2x, v2y)
        if L1 < 1e-12 or L2 < 1e-12:
            out.append(p1)
            continue
        u1x, u1y = v1x / L1, v1y / L1
        u2x, u2y = v2x / L2, v2y / L2
        ang = math.atan2(abs(u1x * u2y - u1y * u2x), u1x * u2x + u1y * u2y)
        if ang < rad_min:
            out.append(p1)
            continue
        tlen = min(radius * math.tan(0.5 * ang), 0.45 * L1, 0.45 * L2)
        ax, ay = p1[0] - u1x * tlen, p1[1] - u1y * tlen
        bx, by = p1[0] + u2x * tlen, p1[1] + u2y * tlen
        for k in range(blend + 1):
            t = k / float(blend)
            mt = 1.0 - t
            out.append((mt * mt * ax + 2.0 * t * mt * p1[0] + t * t * bx,
                        mt * mt * ay + 2.0 * t * mt * p1[1] + t * t * by))
    return out


def _cardinal_bspline(x):
    """Uniform cubic cardinal B-spline basis (support |x| < 2)."""
    ax = abs(x)
    if ax >= 2.0:
        return 0.0
    t1 = 2.0 - ax
    t2 = 1.0 - ax if ax < 1.0 else 0.0
    return (t1 * t1 * t1 - 4.0 * t2 * t2 * t2) / 6.0


def fit_closed_bspline(points, n_poles, samples_per_pole=4, sweeps=600, tol=1e-9):
    """Least-squares fit of a closed uniform periodic cubic B-spline (n_poles control points)
    to a closed polygon (arc-length parametrised).

    Approximating (not interpolating) spline: few smooth control points, no ringing at
    corners / sampled noise.  Returns (poles, max_dev) where poles are [(x, y), ...] and
    max_dev is the largest distance between the fitted curve and the target samples."""
    M = max(8, int(n_poles))
    N = max(M * int(samples_per_pole), 4 * M)
    S = resample_closed(points, N)
    diag = [0.0] * M
    rhs = [[0.0, 0.0] for _ in range(M)]
    band = [[0.0] * M for _ in range(7)]          # band[d+3][i] = S_{i, i+d}
    ws_buf = []
    for k in range(N):
        t = M * k / float(N)
        i0 = int(math.floor(t)) - 1
        ws = []
        for j in range(4):
            js = i0 + j
            w = _cardinal_bspline(t - js)
            if w != 0.0:
                ws.append((js % M, w))
        ws_buf.append((ws, S[k]))
        tx, ty = S[k]
        for (i, wi) in ws:
            rhs[i][0] += wi * tx
            rhs[i][1] += wi * ty
        for (i, wi) in ws:
            for (j2, wj) in ws:
                d = j2 - i
                if d > 3:
                    d -= M
                elif d < -3:
                    d += M
                band[d + 3][i] += wi * wj
    P = [[rhs[i][0] / band[3][i] if band[3][i] else 0.0,
          rhs[i][1] / band[3][i] if band[3][i] else 0.0] for i in range(M)]
    for _ in range(int(sweeps)):
        dmax = 0.0
        for i in range(M):
            sx = rhs[i][0]
            sy = rhs[i][1]
            for d in (-3, -2, -1, 1, 2, 3):
                c = band[d + 3][i]
                if c != 0.0:
                    j = (i + d) % M
                    sx -= c * P[j][0]
                    sy -= c * P[j][1]
            pj = band[3][i]
            if pj:
                nxv = sx / pj
                nyv = sy / pj
                dd = abs(nxv - P[i][0]) + abs(nyv - P[i][1])
                if dd > dmax:
                    dmax = dd
                P[i][0] = nxv
                P[i][1] = nyv
        if dmax < tol:
            break
    # max deviation between fitted curve and target samples
    max_dev = 0.0
    for (ws, T) in ws_buf:
        cx = 0.0
        cy = 0.0
        for (i, wi) in ws:
            cx += wi * P[i][0]
            cy += wi * P[i][1]
        d = math.hypot(cx - T[0], cy - T[1])
        if d > max_dev:
            max_dev = d
    return [(p[0], p[1]) for p in P], max_dev


def sample_closed_bspline(poles, per_pole=4):
    """Sample the closed uniform periodic cubic B-spline defined by `poles`
    (the curve `fit_closed_bspline` fits: basis `_cardinal_bspline`, pole j at knot j).
    Returns `len(poles) * per_pole` points (starting at t = 0); the curve closes smoothly
    after the last one (periodic)."""
    M = len(poles)
    N = max(8, int(M) * int(per_pole))
    out = []
    for k in range(N):
        t = M * k / float(N)
        i0 = int(math.floor(t)) - 1
        cx = 0.0
        cy = 0.0
        for j in range(4):
            idx = i0 + j
            w = _cardinal_bspline(t - idx)
            if w:
                px, py = poles[idx % M]
                cx += w * px
                cy += w * py
        out.append((cx, cy))
    return out


def polygon_perimeter(points):
    """Closed polygon perimeter (mm)."""
    n = len(points)
    s = 0.0
    for i in range(n):
        a = points[i]
        b = points[(i + 1) % n]
        s += math.hypot(b[0] - a[0], b[1] - a[1])
    return s


def resample_closed(points, n):
    """Resample a closed polygon to n points equally spaced by arc length.

    A periodic cubic spline interpolating evenly spaced points has far less ripple than one
    interpolating the raw sparse profile samples (NX 'sawtooth' waviness on the tooth flank
    comes from the uneven spacing / kinks of the raw samples)."""
    P = list(points)
    N = len(P)
    n = max(8, int(n))
    seg = []
    cum = [0.0]
    for i in range(N):
        a = P[i]
        b = P[(i + 1) % N]
        L = math.hypot(b[0] - a[0], b[1] - a[1])
        seg.append(L)
        cum.append(cum[-1] + L)
    total = cum[-1]
    if total <= 0.0:
        return list(P)
    out = []
    j = 0
    for k in range(n):
        s = total * k / float(n)
        while j < N - 1 and cum[j + 1] < s:
            j += 1
        while j < N - 1 and seg[j] <= 0.0:
            j += 1
        L = seg[j]
        t = (s - cum[j]) / L if L > 0.0 else 0.0
        a = P[j]
        b = P[(j + 1) % N]
        out.append((a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1])))
    return out


def profile_area(points):
    """Signed area of a closed polygon (shoelace); positive for CCW."""
    s = 0.0
    n = len(points)
    for i in range(n):
        x1, y1 = points[i]
        x2, y2 = points[(i + 1) % n]
        s += x1 * y2 - x2 * y1
    return 0.5 * s


def tooth_thickness_at_pitch(module, teeth, pressure_angle=20.0, helix_angle=0.0,
                             profile_shift=0.0, internal=False):
    """Arc tooth thickness on the pitch circle (transverse plane), mm."""
    d = gear_dims(module, teeth, pressure_angle, helix_angle,
                  1.0, 0.25, profile_shift, internal)
    half = math.pi / (2.0 * d["z"]) + 2.0 * profile_shift * math.tan(d["alpha_t"]) / d["z"]
    if internal:
        half = math.pi / (2.0 * d["z"]) - 2.0 * profile_shift * math.tan(d["alpha_t"]) / d["z"]
    return 2.0 * half * d["r"]


# ---------------------------------------------------------------------------
# Rack (involute basic rack: straight flanks at the pressure angle)
# ---------------------------------------------------------------------------
def rack_dims(module, teeth, pressure_angle=20.0, addendum=1.0, clearance=0.25,
              profile_shift=0.0, base_thickness=None):
    """Rack dimensions (mm): pitch p = pi·m, tooth tip line at y=+ha, root line at
    y=-hf, solid base plate below the root line (thickness `base`, default m).
    Teeth are centred at (k + 0.5)·p along +X, k = 0..z-1, length L = z·p."""
    z = int(teeth)
    if z < 1:
        raise ValueError("rack teeth must be >= 1")
    module = float(module)
    if module <= 0:
        raise ValueError("module must be > 0")
    alpha = math.radians(float(pressure_angle))
    p = math.pi * module
    ha = float(addendum) * module
    hf = (float(addendum) + float(clearance)) * module
    # tooth thickness on the pitch line (reference line), with profile shift x
    s = math.pi * module / 2.0 + 2.0 * float(profile_shift) * module * math.tan(alpha)
    ta = math.tan(alpha)
    w_tip = s - 2.0 * ha * ta       # tooth width at the tip line y = +ha
    w_root = s + 2.0 * hf * ta      # tooth width at the root line y = -hf
    base = float(base_thickness) if base_thickness is not None else module
    if base <= 0:
        raise ValueError("baseThickness must be > 0")
    if w_tip <= 1e-6:
        raise ValueError("rack tooth tip collapsed (profile shift too negative or addendum too large)")
    if w_root >= p - 1e-6:
        raise ValueError("rack teeth overlap at the root line")
    return {
        "z": z, "module": module, "pressure_angle": float(pressure_angle),
        "pitch": p, "ha": ha, "hf": hf, "depth": ha + hf, "s_pitch": s,
        "w_tip": w_tip, "w_root": w_root, "base": base,
        "length": z * p, "height": ha + hf + base,
    }


def rack_profile(module, teeth, pressure_angle=20.0, addendum=1.0, clearance=0.25,
                 profile_shift=0.0, base_thickness=None):
    """Closed 2D outline of a rack, CCW, pitch line at y = 0, teeth along +X.

    Bottom edge at y = -(hf + base); tooth tips at y = +ha; root line at y = -hf.
    Straight flanks (pressure angle) with tip/root flats; no root fillet.
    """
    d = rack_dims(module, teeth, pressure_angle, addendum, clearance,
                  profile_shift, base_thickness)
    z = d["z"]
    p = d["pitch"]
    ha = d["ha"]
    hf = d["hf"]
    w_t = d["w_tip"]
    w_r = d["w_root"]
    base = d["base"]
    L = d["length"]
    pts = [(0.0, -hf - base), (L, -hf - base), (L, -hf)]
    for k in range(z - 1, -1, -1):
        c = (k + 0.5) * p
        pts.append((c + w_r / 2.0, -hf))
        pts.append((c + w_t / 2.0, ha))
        pts.append((c - w_t / 2.0, ha))
        pts.append((c - w_r / 2.0, -hf))
    pts.append((0.0, -hf))
    pts.append((0.0, -hf - base))
    return dedupe(pts)


def rack_area_analytic(module, teeth, pressure_angle=20.0, addendum=1.0, clearance=0.25,
                       profile_shift=0.0, base_thickness=None):
    """Analytic 2D area of the rack profile: base plate + z tooth trapezoids."""
    d = rack_dims(module, teeth, pressure_angle, addendum, clearance,
                  profile_shift, base_thickness)
    a_tooth = 0.5 * (d["w_root"] + d["w_tip"]) * (d["ha"] + d["hf"])
    return d["length"] * d["base"] + d["z"] * a_tooth


# ---------------------------------------------------------------------------
# Straight / helical bevel gears (intersecting axes) — Tredgold approximation
# ---------------------------------------------------------------------------
def bevel_dims(module, teeth, cone_angle=45.0, face_factor=0.3, face_width=None,
               pressure_angle=20.0, addendum=1.0, clearance=0.25, profile_shift=0.0):
    """Bevel gear dimensions (big end): pitch radius r = m·z/2, cone distance
    R = r / sin(delta), face width b = min(face_width, face_factor·R).
    The tooth profile is the Tredgold equivalent spur gear: r_v = r / cos(delta),
    z_v = round(z / cos(delta)) — built on the back cone and lofted to the cone apex."""
    z = int(teeth)
    module = float(module)
    if z < 3 or module <= 0:
        raise ValueError("bevel gear needs module > 0 and teeth >= 3")
    delta = math.radians(float(cone_angle))
    if not (0.0 < delta < math.pi / 2.0 - 1e-6):
        raise ValueError("coneAngle must be in (0, 90) degrees")
    r = 0.5 * module * z
    R = r / math.sin(delta)
    if face_width is not None:
        b = float(face_width)
    else:
        b = float(face_factor) * R
    if b <= 0 or b >= 0.98 * R:
        raise ValueError("face width b=%.3f must be in (0, 0.98·R=%.3f)" % (b, 0.98 * R))
    r_v = r / math.cos(delta)
    z_v = int(round(z / math.cos(delta)))
    if z_v < 3:
        z_v = 3
    ha = float(addendum) * module
    hf = (float(addendum) + float(clearance)) * module
    return {
        "z": z, "module": module, "cone_angle": float(cone_angle), "delta": delta,
        "r": r, "R": R, "b": b, "face_factor": b / R,
        "r_v": r_v, "z_v": z_v, "ha": ha, "hf": hf,
        "pitch_diameter": 2.0 * r,
        "tip_diameter": 2.0 * (r + ha * math.cos(delta)),
        "root_diameter": 2.0 * (r - hf * math.cos(delta)),
        "cone_distance": R, "face_width": b,
        "addendum": float(addendum), "clearance": float(clearance),
        "pressure_angle": float(pressure_angle),
    }


def bevel_profile(module, teeth, cone_angle=45.0, face_factor=0.3, face_width=None,
                  pressure_angle=20.0, addendum=1.0, clearance=0.25,
                  profile_shift=0.0, n_side=8, n_tip=2, n_root=3):
    """2D tooth outline of the Tredgold equivalent spur gear (z_v teeth, module m)
    plus its bevel dimensions dict. Returns (points, dims)."""
    d = bevel_dims(module, teeth, cone_angle, face_factor, face_width,
                   pressure_angle, addendum, clearance, profile_shift)
    pts = involute_profile(module, d["z_v"], pressure_angle, 0.0, addendum, clearance,
                           profile_shift, False, n_side, n_tip, n_root, root_fillet=True)
    return pts, d


def bevel_scale_min(d):
    """Scale factor of the small end about the cone apex: (R - b) / R."""
    return 1.0 - d["b"] / d["R"]

def bevel_twist_table(d, beta_mid_deg, hand=1.0, fracs=None, rho_factor=1.0, steps=240):
    """Tooth-trace rotation phi(frac) for a circular-arc (spiral / zerol) bevel gear.

    Sections are fraction frac = 0 (big end) .. 1 (small end) of the face width.
    The tooth trace is a circular arc of radius rho = rho_factor * (R - b/2) on the
    unrolled pitch cone:
        beta(s) = beta_mid + hand * (s - s_mid) / rho
        dphi/ds = -hand * tan(beta(s)) / (s * sin(delta))      (s = distance from the apex)
    so phi(big end) = 0 and phi grows toward the small end; hand = +1 right, -1 left.
    beta_mid = 0 gives the zerol bevel gear (tooth curved, zero mid-face spiral angle).
    """
    if fracs is None:
        fracs = [0.0, 0.25, 0.5, 0.75, 1.0]
    delta = d["delta"]
    sin_d = math.sin(delta)
    cos_d = math.cos(delta)
    z_big = d["R"] * cos_d
    z_small = z_big * (1.0 - d["b"] / d["R"])
    s_big = z_big / cos_d
    s_small = z_small / cos_d
    s_mid = 0.5 * (s_big + s_small)
    rho = float(rho_factor) * (d["R"] - 0.5 * d["b"])
    beta_m = math.radians(float(beta_mid_deg))
    h = float(hand)

    def integrand(s):
        b = h * (beta_m + (s - s_mid) / rho)
        return math.tan(b) / (s * sin_d)

    out = []
    n = max(20, int(steps))
    for frac in fracs:
        s = s_big - (s_big - s_small) * float(frac)
        a = s_big
        b = s
        if abs(b - a) < 1e-12:
            out.append(0.0)
            continue
        hh = (b - a) / n
        acc = 0.0
        for i in range(n):
            u0 = a + hh * i
            u1 = a + hh * (i + 1)
            acc += 0.5 * (integrand(u0) + integrand(u1)) * hh
        out.append(-acc)
    return out


def worm_dims(module, starts=1, q=10.0, length=40.0, pressure_angle=20.0,
              addendum=1.0, clearance=0.25):
    """ZA worm (阿基米德蜗杆) dimensions: reference radius r = q*m/2, tip r+ha*m,
    root r-hf*m, axial pitch p = pi*m, lead = z1*p, lead angle atan(z1/q)."""
    z1 = int(starts)
    if z1 < 1:
        raise ValueError("worm starts must be >= 1")
    module = float(module)
    if module <= 0:
        raise ValueError("module must be > 0")
    q = float(q)
    if q <= 0:
        raise ValueError("q (diameter quotient) must be > 0")
    r = 0.5 * q * module
    ha = float(addendum) * module
    hf = (float(addendum) + float(clearance)) * module
    ra = r + ha
    rf = r - hf
    if rf <= 0:
        raise ValueError("worm core radius <= 0 (q too small)")
    p = math.pi * module
    lead = z1 * p
    gamma = math.atan2(z1, q)
    ta = math.tan(math.radians(float(pressure_angle)))
    t_root = 0.5 * p + 2.0 * hf * ta
    t_tip = 0.5 * p - 2.0 * ha * ta
    if t_tip <= 1e-9:
        raise ValueError("worm tooth tip collapsed (addendum too large)")
    if t_root >= p - 1e-9:
        raise ValueError("worm thread overlaps at the root (q too small)")
    return {
        "z1": z1, "starts": z1, "module": module, "q": q, "length": float(length),
        "r": r, "ha": ha, "hf": hf, "ra": ra, "rf": rf,
        "pitch": p, "lead": lead, "lead_angle": math.degrees(gamma),
        "pressure_angle": float(pressure_angle), "addendum": float(addendum),
        "clearance": float(clearance), "t_root": t_root, "t_tip": t_tip,
        "pitch_diameter": 2.0 * r, "tip_diameter": 2.0 * ra, "root_diameter": 2.0 * rf,
    }


def worm_profile(module, starts=1, q=10.0, pressure_angle=20.0, addendum=1.0,
                 clearance=0.25, n_flank=32, n_tip=64, n_root=120):
    """2D transverse cross-section of a ZA worm at one axial station (one lobe).

    For each radius rho the axial tooth thickness is t(rho) = p/2 + 2(r - rho) tan(alpha);
    a thread advances by one axial pitch per turn, so the half angular width in the
    transverse plane is pi * t(rho) / p.  This section is rotated by
    theta(z) = z * 2*pi / lead as z runs along the axis (twisted-extrusion loft).
    The tip arc of a single-start worm is wide (about +-48 deg for q=10): enough tip
    samples are needed (default n_tip=24) — a sparse spline through the tip would dip
    into a V-shaped dent instead of a smooth crest."""
    d = worm_dims(module, starts, q, 1.0, pressure_angle, addendum, clearance)
    p = d["pitch"]
    r = d["r"]
    ra = d["ra"]
    rf = d["rf"]
    ta = math.tan(math.radians(float(pressure_angle)))

    def half(rho):
        return math.pi * (0.5 * p + 2.0 * (r - rho) * ta) / p

    ha_ = half(ra)
    hf_ = half(rf)
    if hf_ >= math.pi - 1e-6:
        raise ValueError("worm thread overlaps itself at the root")
    pts = []
    for i in range(n_flank + 1):
        rho = rf + (ra - rf) * i / n_flank
        a = -half(rho)
        pts.append((rho * math.cos(a), rho * math.sin(a)))
    for i in range(1, n_tip + 1):
        a = -ha_ + 2.0 * ha_ * i / n_tip
        pts.append((ra * math.cos(a), ra * math.sin(a)))
    for i in range(1, n_flank + 1):
        rho = ra - (ra - rf) * i / n_flank
        a = half(rho)
        pts.append((rho * math.cos(a), rho * math.sin(a)))
    a0 = hf_
    a1 = 2.0 * math.pi - hf_
    for i in range(1, n_root + 1):
        a = a0 + (a1 - a0) * i / n_root
        pts.append((rf * math.cos(a), rf * math.sin(a)))
    return dedupe(pts)


def worm_area_analytic(module, starts=1, q=10.0, pressure_angle=20.0, addendum=1.0,
                       clearance=0.25):
    """Transverse cross-section area of the worm = core disc + integral of 2*half(rho)*rho drho."""
    d = worm_dims(module, starts, q, 1.0, pressure_angle, addendum, clearance)
    p = d["pitch"]
    r = d["r"]
    ra = d["ra"]
    rf = d["rf"]
    ta = math.tan(math.radians(float(pressure_angle)))
    n = 4000
    acc = 0.0
    for i in range(n):
        rho = rf + (ra - rf) * (i + 0.5) / n
        half = math.pi * (0.5 * p + 2.0 * (r - rho) * ta) / p
        acc += 2.0 * half * rho * (ra - rf) / n
    return math.pi * rf * rf + acc

def worm_wheel_dims(module, teeth, starts=1, q=10.0, face_width=20.0, pressure_angle=20.0,
                    addendum=1.0, clearance=0.25):
    """Worm wheel matched to a ZA worm (90 deg crossed axes, same hand).

    Transverse module = module (m), z2 = teeth, d1 = q*m, d2 = m*z2, centre distance
    a = (d1+d2)/2, helix angle beta2 = worm lead angle atan(z1/q).  The wheel is a
    helical gear whose transverse profile uses the normal module mn = m*cos(beta2) and
    normal pressure angle chosen so the transverse pressure angle equals pressure_angle.
    The blank's tooth tip is raised by one module (outer diameter d_e2 = d_a2 + 2m) and the
    throat surface removes ONLY the raised crests of EVERY tooth: it is the annular
    (toroidal) surface swept about the wheel axis by the arc of radius = worm root radius +
    clearance = r1 - ha centred on the worm axis (distance a from the wheel axis, mid-face).
    In an axial section that arc is a circle of radius r_throat - hence the name — and the
    crest radius at axial position z is
        r_throat(z) = a - sqrt(r_throat^2 - (z - b/2)^2)   for |z - b/2| < r_throat
    (the throat circle d_a2 = d2 + 2ha at the centre plane, the raised d_e2 at the faces).
    Tooth flanks and roots are untouched."""
    z2 = int(teeth)
    z1 = int(starts)
    module = float(module)
    q = float(q)
    if z2 < 3:
        raise ValueError("worm wheel teeth must be >= 3")
    if z1 < 1:
        raise ValueError("worm starts must be >= 1")
    if module <= 0 or q <= 0:
        raise ValueError("module and q must be > 0")
    if float(face_width) <= 0:
        raise ValueError("face_width must be > 0")
    d1 = q * module
    d2 = module * z2
    a = 0.5 * (d1 + d2)
    gamma = math.atan2(z1, q)
    beta = gamma
    ha = float(addendum) * module
    hf = (float(addendum) + float(clearance)) * module
    ra2 = 0.5 * d2 + ha
    rf2 = 0.5 * d2 - hf
    ra1 = 0.5 * d1 + ha
    if rf2 <= 0:
        raise ValueError("worm wheel root radius <= 0")
    ra_blank = ra2 + module
    throat_radius = 0.5 * d1 - ha       # = r_f1 + c*m; arc radius of the annular throat
    mn = module * math.cos(beta)
    alpha_n = math.atan(math.tan(math.radians(float(pressure_angle))) * math.cos(beta))
    r2 = 0.5 * d2
    twist_rate = math.tan(beta) / r2
    return {
        "z2": z2, "z1": z1, "module": module, "q": q, "d1": d1, "d2": d2, "r2": r2,
        "center_distance": a, "lead_angle": math.degrees(gamma),
        "helix_angle": math.degrees(beta), "beta": beta, "gamma": gamma,
        "ha": ha, "hf": hf, "ra2": ra2, "ra_blank": ra_blank, "rf2": rf2, "ra1": ra1,
        "throat_radius": throat_radius, "mn": mn, "alpha_n": alpha_n,
        "blank_addendum": float(addendum) + 1.0,
        "pressure_angle": float(pressure_angle), "face_width": float(face_width),
        "twist_rate": twist_rate,
        "pitch_diameter": d2, "tip_diameter": 2.0 * ra2, "outer_diameter": 2.0 * ra_blank,
        "root_diameter": 2.0 * rf2,
        "twist_total": twist_rate * float(face_width),
    }
