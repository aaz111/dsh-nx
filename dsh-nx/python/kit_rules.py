# -*- coding: utf-8 -*-
"""dsh-nx 的制图规则，纯函数版（不依赖 NXOpen）。

从 nxworker.py 里抽出，供两条路共用：
  * dsh-nx 自己出图（NX 内部）
  * 走 gb-drawing-kit 出图（nx_drawing engine=auto/kit）

抽出的是「判断」部分：选几个视图、怎么排、间距多少、什么时候剖、图幅/比例。
不抽「怎么画」——两条路的绘图 API 完全不同（NXOpen DraftingViews vs GBDrawingSheet）。

视角约定
--------
dsh-nx 的语义轴：0=X, 1=Y, 2=Z。一个视图「看的方向」用 dominant_axis 表示：
  0 / 1 / 2  —— 沿该轴看（视线与轴平行）；斜向返回 None（isometric 类，不参与轴对齐）。
"""

import math

# 视图顺序：第一角投影。TOP 先（图在下方），FRONT 次（主视图）
VIEW_ORDER = ("TOP", "FRONT", "RIGHT", "LEFT", "BACK", "BOTTOM")


def dominant_axis(vector, tol=0.999):
    """0/1/2 for the axis a unit vector runs along, or None for an oblique direction."""
    best, best_value = None, 0.0
    for index in range(3):
        value = abs(float(vector[index]))
        if value > best_value:
            best, best_value = index, value
    return best if best_value > tol else None


def view_normal(matrix_tuple):
    """(Zx, Zy, Zz) of a viewing matrix — the direction the view looks along."""
    return (float(matrix_tuple[0]), float(matrix_tuple[1]), float(matrix_tuple[2]))


def projection_alignment(name):
    """Where a view sits relative to the front view, in first-angle projection.

    Returns ("x", -1) for a view stacked below, ("x", 1) above, ("y", 1) right,
    ("y", -1) left, or None for free views (isometric, section, detail).
    """
    head = str(name).split("@")[0].upper()
    if head == "TOP":
        return ("x", -1)
    if head == "BOTTOM":
        return ("x", 1)
    if head == "RIGHT":
        return ("y", 1)
    if head == "LEFT":
        return ("y", -1)
    if head == "BACK":
        return ("y", 2)
    return None


# ---- requirements -> views (the minimal-view rule) ---------------------------
#
# A linear size along model axis i is visible in any view that does NOT look down
# axis i (looking along it collapses that side to nothing).  A diameter only reads
# as a circle in a view that looks down its own axis.


def _satisfied_by(sight, wanted, diameters):
    """Which of the `wanted` requirements a view looking along `sight` can carry."""
    out = set()
    for kind, key in wanted:
        if kind == "len":
            if key != sight:
                out.add((kind, key))
        elif kind == "profile":
            # 槽的横截面（T 型槽/矩形槽的槽宽、槽深）只有在看槽走向方向的视图里才成截面
            if sight == key:
                out.add((kind, key))
        elif kind == "hole_axis":
            # 孔轴方向的视图里孔才是圆；否则只能靠剖视或虚线
            if sight == key:
                out.add((kind, key))
        else:
            for diameter in diameters:
                if diameter == key:
                    out.add((kind, key))
    return out


def minimal_views(wanted, candidates, must=None):
    """Greedy cover: pick views that satisfy every requirement.

    `must` — view names always kept (a drawing always has its front view).
    """
    wanted = set(wanted)
    if not wanted:
        return list(must or [])
    diameters = {key for kind, key in wanted if kind == "dia"}
    pool = []
    for cand in candidates:
        sight = cand.get("sight")
        has_straight = cand.get("has_straight", True)
        span_axis = cand.get("span_axis")
        satisfied = _satisfied_by(sight, wanted, diameters)
        # A silhouette-only view keeps only the turned length (the gap between two rims).
        if not has_straight:
            satisfied = {item for item in satisfied if item[0] != "len"}
            if span_axis is not None:
                satisfied.add(("len", span_axis))
        pool.append((cand.get("name"), satisfied))
    if not pool:
        return []

    chosen = []
    covered = set()
    names = {name for name, _ in pool}
    for name in (must or []):
        if name in names and name not in chosen:
            chosen.append(name)
            covered |= dict(pool)[name]
    # Greedy cover — keep adding views until no requirement is left uncovered,
    # even when that means three or four views for a complex part.
    for _ in range(len(pool)):
        best, best_gain, best_set = None, 0, set()
        for name, satisfied in pool:
            if name in chosen:
                continue
            gain = len(satisfied - covered)
            if gain > best_gain:
                best, best_gain, best_set = name, gain, satisfied
        if best is None or best_gain <= 0:
            break
        chosen.append(best)
        covered |= best_set
        if covered >= wanted:
            break

    # At least TWO views whenever the model offers them: one view cannot describe shape,
    # and its Ø callouts have nowhere to go.  Add the one contributing most still-uncovered.
    if len(chosen) < 2:
        best = None
        for name, satisfied in pool:
            if name in chosen:
                continue
            gain = len(satisfied - covered)
            if best is None or gain > best[0]:
                best = (gain, name)
        if best is not None:
            chosen.append(best[1])

    order = {n: i for i, n in enumerate(VIEW_ORDER)}
    return sorted(chosen, key=lambda n: order.get(str(n).split("@")[0].upper(), 9))


# ---- section view rules ------------------------------------------------------


def has_internal_features(holes):
    """True when the part carries a real hole/bore (not just an outside cylinder).

    `holes` is [(diameter, axis)] restricted to *bored* walls.  Callers pass the
    result of whatever discriminator they have (NX: Face.GetHoleData; kit: cylinder
    role == "hole").
    """
    return bool(holes)


def bores_already_visible(holes, view_sights, depth_kinds=None):
    """True when every bore already reads as a circle in one of the views on the sheet.

    `holes`       — [(diameter, axis)] (axis is a 3-vector)
    `view_sights` — sight axis (0/1/2) of each view already on the sheet
    `depth_kinds` — number of distinct bore diameters; >2 means a stepped cavity,
                    which a circle in plan does not describe, so a section earns its place.
    """
    if not holes:
        return True
    if depth_kinds is None:
        depth_kinds = len({round(float(d), 3) for d, _ in holes})
    if depth_kinds > 2:
        return False
    for sight in view_sights:
        if sight is None:
            continue
        for _diameter, axis in holes:
            if dominant_axis(axis) == sight:
                return True
    return False


def section_cut_direction(holes):
    """Which model axis to cut along so the section reveals the most.

    A bore whose axis is Z is invisible in a horizontal cut (the plane slices it into a
    plain circle); it is exposed by a vertical cut.  So cut along whichever axis crosses
    the most bore axes.  Returns 0/1/2, or None when there are no holes.
    """
    if not holes:
        return None
    counts = [0, 0, 0]
    for _diameter, axis in holes:
        axis_index = dominant_axis(axis)
        if axis_index is not None:
            counts[axis_index] += 1
    if not any(counts):
        return None
    return counts.index(max(counts))


# ---- layout rules ------------------------------------------------------------

LAYOUT_GAP_RATIO = 0.10      # gap between views >= 10 % of sheet width
LAYOUT_MIN_AREA = 0.0        # default: take the largest scale that fits
CORRIDOR = 20.0              # mm around every view for dimension line + text


def sheet_margins(width, height):
    """GB frame margins: 25 mm binding edge on the left (20 small), 10 mm (5 small) elsewhere."""
    large = width > 500.0
    return (25.0 if large else 20.0), (10.0 if large else 5.0)


def usable_area(sheet_w, sheet_h, reserve_title=True):
    """(x_lo, y_lo, x_hi, y_hi) available for views, with the dimension corridor and
    the GB title block (180 × 56, bottom-right) kept clear."""
    binding, margin = sheet_margins(sheet_w, sheet_h)
    usable_w = sheet_w - binding - margin
    inset = max(6.0, 0.045 * usable_w)
    x_lo, x_hi = binding + inset + CORRIDOR, sheet_w - margin - inset - CORRIDOR
    y_lo, y_hi = margin + inset + CORRIDOR, sheet_h - margin - inset - CORRIDOR
    if x_hi <= x_lo:
        x_lo, x_hi = binding + inset, sheet_w - margin - inset
    if y_hi <= y_lo:
        y_lo, y_hi = margin + inset, sheet_h - margin - inset
    return x_lo, y_lo, x_hi, y_hi


def title_block_box(sheet_w, sheet_h):
    """GB title block rect (x0, y0, x1, y1) in the bottom-right corner."""
    _binding, margin = sheet_margins(sheet_w, sheet_h)
    return (sheet_w - margin - 180.0, margin, sheet_w - margin, margin + 56.0)


def is_assembly_sized(sheet_w, sheet_h):
    """A4 is for parts; assemblies go on A3 or bigger so the parts list has room."""
    return sheet_w >= 420.0


def view_gap(sheet_width, gap_ratio=None):
    """Gap between views in mm: at least 10 % of the sheet width, 16 mm minimum."""
    ratio = LAYOUT_GAP_RATIO if gap_ratio is None else float(gap_ratio)
    return max(16.0, ratio * sheet_width)


def scale_ladder(limit=1.0):
    """Scale rungs, large to small, bounded by `limit` (largest allowed)."""
    ladder = (5.0, 4.0, 3.0, 2.5, 2.0, 1.5, 1.25, 1.0, 0.8, 0.75, 0.6, 0.5,
              0.4, 0.3, 0.25, 0.2, 0.15, 0.1, 0.05, 0.02)
    return [r for r in ladder if r <= limit + 1e-9]


def ratio_for_share(area_ratio, target=0.40, cap=30.0):
    """How much to multiply the view scale by to reach `target` area coverage.

    AREA scales with the SQUARE of the ratio, so a linear factor over-shoots badly:
    0.4 % needs ~10x to reach 40 %.  The factor is capped so a degenerate bounding box
    cannot send the ratio somewhere absurd.
    """
    if area_ratio <= 0:
        return 1.0
    import math
    return min(cap, math.sqrt(float(target) / area_ratio))


def area_share(boxes, sheet_w, sheet_h):
    """Fraction of the sheet the views themselves cover.

    Sum of single-view areas — NOT the enclosing box: two views 300 mm apart span far
    more than the ink they draw, and a guard built on the box never fires on a big
    assembly (that is the 100x inflation).
    """
    area = sum((b[2] - b[0]) * (b[3] - b[1]) for b in boxes if b)
    return area / max(1.0, sheet_w * sheet_h)


def rescale_target(current_scale, share, target=0.40, ladder=None):
    """Next ladder rung up when the views cover almost none of the sheet, else None."""
    if not (0 < share < 0.15):
        return None
    factor = ratio_for_share(share, target)
    wanted = current_scale * factor
    rungs = ladder if ladder is not None else scale_ladder(5.0)
    better = next((r for r in rungs if r >= wanted and r > current_scale), None)
    if better is None:
        better = rungs[-1] if rungs and rungs[-1] > current_scale else None
    return better


def first_angle_pair(sheet_w, sheet_h, anchor_box, partner_box, gap):
    """Place the two-view pair (anchor + partner) side by side at 55 % sheet height.

    First-angle puts the plan below the elevation, which for a two-view sheet is a tall
    narrow block using a third of the width.  A pair laid out horizontally gets the full
    width and a corridor between the views.  Returns positions in sheet mm (centres).
    """
    x_lo, y_lo, x_hi, y_hi = usable_area(sheet_w, sheet_h)
    a_w, a_h = anchor_box[2] - anchor_box[0], anchor_box[3] - anchor_box[1]
    p_w, p_h = partner_box[2] - partner_box[0], partner_box[3] - partner_box[1]
    tallest = max(a_h, p_h)
    cy = max(y_lo + tallest / 2.0, min(sheet_h * 0.55, y_hi - tallest / 2.0))
    total = a_w + gap + p_w
    left = x_lo + max(0.0, ((x_hi - x_lo) - total) / 2.0)
    return {
        "anchor": (left + a_w / 2.0, cy),
        "partner": (left + a_w + gap + p_w / 2.0, cy),
    }


# ---- sheet-size rule ----------------------------------------------------------


def pick_sheet(model_w, model_h, has_partner, candidates=None):
    """Smallest sheet that still lets the views be drawn at 1:1 (else the largest).

    GB/T 14690 prefers 1:1.  So try 1:1 first across every sheet, from small to large;
    only when no sheet fits does the caller drop to the next ratio rung.

    Returns (sheet_name, ratio, fits) or None if no candidate fits at all.
    """
    if candidates is None:
        candidates = SHEETS
    for name, sw, sh in candidates:
        gap = view_gap(sw)
        x_lo, y_lo, x_hi, y_hi = usable_area(sw, sh)
        need_w = model_w + (gap + model_w if has_partner else 0.0)
        need_h = model_h
        if need_w <= (x_hi - x_lo) and need_h <= (y_hi - y_lo):
            return name, 1.0, True
    return None


SHEETS = [("A4H", 297.0, 210.0), ("A3", 420.0, 297.0),
          ("A2", 594.0, 420.0), ("A1", 841.0, 594.0),
          ("A0", 1189.0, 841.0)]

# ---- multi-view first-angle layout -------------------------------------------
# Grid cells (column, row) around the front view.  GB/T 14692 first-angle:
#   top view BELOW front, bottom view ABOVE front, left view RIGHT of front,
#   right view LEFT of front, back view right of the left view.
# `end` is the axial end view of a turned part — put it where a left view sits.
VIEW_GRID = {
    "front": (0, 0), "top": (0, -1), "bottom": (0, 1),
    "left": (1, 0), "right": (-1, 0), "back": (2, 0), "end": (1, 0),
}


def view_extent(name, dims):
    """Envelope (w, h) in model mm of a named view for model extents (dx, dy, dz).

    A view looking down an axis collapses that axis; the other two span the paper.
    """
    dx, dy, dz = (float(dims[0]), float(dims[1]), float(dims[2]))
    head = str(name).split("@")[0].lower()
    if head in ("top", "bottom"):
        return (dx, dy)
    if head in ("left", "right"):
        return (dy, dz)
    if head == "end":
        return (dy, dz)
    return (dx, dz)          # front / back


def layout_block(views, sizes, gap):
    """Lay several views out on the first-angle grid.

    `views`  — view names in drawing order
    `sizes`  — {name: (w, h)} envelope on paper for each view
    Returns (origins, block_w, block_h) where origins maps name -> (x0, y0) of the
    view box in block coordinates (bottom-left of the block at 0,0).
    """
    names = [v for v in views if v in sizes]
    if not names:
        return {}, 0.0, 0.0
    cells = {}
    used = set()
    cols, rows = {}, {}
    for name in names:
        cx, cy = VIEW_GRID.get(str(name).split("@")[0].lower(), (0, 0))
        # 同格冲突（例如回转件同时选了 left 与 end）→ 向右顺延，避免两个视图叠一起
        while (cx, cy) in used:
            cx += 1
        used.add((cx, cy))
        cells[name] = (cx, cy)
        cols.setdefault(cx, []).append(name)
        rows.setdefault(cy, []).append(name)
    col_w = {c: max(sizes[n][0] for n in ns) for c, ns in cols.items()}
    row_h = {r: max(sizes[n][1] for n in ns) for r, ns in rows.items()}
    col_x, cursor = {}, 0.0
    for c in sorted(cols):
        col_x[c] = cursor
        cursor += col_w[c] + gap
    block_w = cursor - gap
    row_y, cursor = {}, 0.0
    for r in sorted(rows):
        row_y[r] = cursor
        cursor += row_h[r] + gap
    block_h = cursor - gap
    origins = {}
    for name in names:
        cx, cy = cells[name]
        w, h = sizes[name]
        origins[name] = (col_x[cx] + (col_w[cx] - w) / 2.0,
                         row_y[cy] + (row_h[cy] - h) / 2.0)
    return origins, block_w, block_h


def place_block(sheet_w, sheet_h, block_w, block_h, origins, gap, title_gap=None, bom_top=None):
    """Centre a laid-out block in the usable area, lifting it clear of the title block.

    `origins` are block-relative (from layout_block).  Returns absolute origins.

    `bom_top` — top edge (sheet mm, from the bottom) of the parts list / BOM drawn above
    the title block.  A block that extends into that right-hand column is lifted above the
    BOM as well, so the views are not squeezed down to a tiny scale just to dodge the table.
    """
    x_lo, y_lo, x_hi, y_hi = usable_area(sheet_w, sheet_h)
    left = x_lo + max(0.0, ((x_hi - x_lo) - block_w) / 2.0)
    bottom = y_lo + max(0.0, ((y_hi - y_lo) - block_h) / 2.0)
    tx0, ty0, tx1, ty1 = title_block_box(sheet_w, sheet_h)
    margin = float(gap if title_gap is None else title_gap)
    obstacle_top = ty1
    if bom_top is not None:
        obstacle_top = max(obstacle_top, float(bom_top))
    if left + block_w > tx0 - 4.0 and bottom < obstacle_top + margin:
        bottom = obstacle_top + margin
        if bottom + block_h > y_hi:
            bottom = max(y_lo, y_hi - block_h)
    return {name: (left + ox, bottom + oy) for name, (ox, oy) in origins.items()}


def block_fits(sheet_w, sheet_h, block_w, block_h, gap):
    """Does the block fit the sheet (usable area minus title block clearance)?"""
    x_lo, y_lo, x_hi, y_hi = usable_area(sheet_w, sheet_h)
    if block_w > (x_hi - x_lo) + 1e-6 or block_h > (y_hi - y_lo) + 1e-6:
        return False
    tx0, ty0, tx1, ty1 = title_block_box(sheet_w, sheet_h)
    # block must clear the title block either horizontally or vertically
    below_ok = (x_lo + block_w <= tx0 - 4.0)
    above_ok = (y_lo + block_h <= ty1) or (y_lo >= ty1 + gap)
    return below_ok or above_ok


def pick_sheet_for_block(block_dims, gap_fn=None, candidates=None):
    """Smallest GB sheet that fits a laid-out block (tuple of view sizes)."""
    if candidates is None:
        candidates = SHEETS
    for name, sw, sh in candidates:
        gap = view_gap(sw) if gap_fn is None else gap_fn(sw)
        sizes = {n: s for n, s in block_dims}
        _origins, bw, bh = layout_block(list(sizes.keys()), sizes, gap)
        if block_fits(sw, sh, bw, bh, gap):
            return name, sw, sh
    return None


# ---- 微小结构 → 局部放大（按视图比例判定；倍数按实际特征尺寸选） -----------------

MICRO_PAPER_MM = 15.0          # 图纸上尺寸 < 该长度 → 微小结构
MICRO_FEATURE_PAPER_MM = 8.0   # 局部放大触发阈值：表面特征在纸面上 < 该长度不便于标注 → 放大
MICRO_FEATURE_MAX_RATIO = 0.2  # 微特征相对零件同轴总长的上限（>20% 算主轮廓/大台阶，不算微特征）
DETAIL_ATOM_MAX_PAPER_MM = 60.0  # 单个微特征原子的纸面外框上限（过大的面配对/整面台阶不算局部特征）
ASM_MICRO_PAPER_MM = 20.0        # 装配：零件投影外框最大边 × 视图比例 < 该值（纸面 mm）才算「微小零件」
ASM_CONTACT_TOL_MM = 0.5         # 装配：两零件包围盒相离 ≤ 该值（模型 mm）才算「互相接触」
ASM_BALLOON_EXPOSURE_MIN = 0.6   # 装配：球标只连视图上暴露面积占自身投影面积 > 该比例（60%）的零件
DETAIL_SCALES = (2.0, 2.5, 4.0, 5.0)   # GB/T 14690 放大比例阶梯
DETAIL_MIN_PAPER_MM = 12.0     # 放大后最小特征尺寸在纸上至少这么大
DETAIL_FRAME_DIA_MM = 127.5    # 局部放大图圆形边框统一直径（图纸 mm；Ø170 半径缩 1/4）
DETAIL_FRAME_MAX_RATIO = 0.36  # 边框直径上限 = 图幅短边 × 该比例（小图幅自动收缩）


def detail_frame_dia(sheet_w, sheet_h, dia=DETAIL_FRAME_DIA_MM, ratio=DETAIL_FRAME_MAX_RATIO):
    """局部放大图圆形边框的统一直径：默认固定同一尺寸，受图幅短边比例上限约束。"""
    return min(float(dia), float(ratio) * min(float(sheet_w), float(sheet_h)))


def detail_frame_scale(k, bw, bh, dia, margin=4.0):
    """内容放进统一圆框后的实际倍数：内容对角线不超出圆内径（放得下保持 k）。

    bw/bh 是 nominal 倍数 k 下内容框的图纸尺寸（mm）；返回实际倍数（可能被圆框限制缩小）。
    """
    r = math.hypot(float(bw), float(bh)) / 2.0
    if r <= 1e-9:
        return float(k)
    avail = float(dia) / 2.0 - float(margin)
    if avail <= 0:
        return float(k)
    k2 = float(k) * min(1.0, avail / r)
    # 能落到标准档（1:1 / 2:1 …）且仍不超出圆框时，对齐标准档（比例标注与实际一致）
    for s in (1.0,) + tuple(DETAIL_SCALES):
        if k2 * 0.95 <= s <= k2 + 1e-9:
            return float(s)
    return k2


def is_micro(min_dim, scale, thr=MICRO_PAPER_MM):
    """该特征最小尺寸在图纸上（模型尺寸 × 视图比例）是否算「微小结构」。"""
    return float(min_dim) * float(scale) < float(thr) - 1e-9


def detail_scale(min_dim, ladder=DETAIL_SCALES, target=DETAIL_MIN_PAPER_MM):
    """按实际最小特征尺寸选局部放大倍数：取使 min_dim*k >= target 的最小阶梯值。"""
    for k in ladder:
        if float(min_dim) * float(k) >= float(target) - 1e-9:
            return float(k)
    return float(ladder[-1])


def box_hits(box, occ, pad=0.0):
    """box=(x0,y0,x1,y1) 是否与任一已占矩形重叠（可带 pad）。"""
    for o in occ or []:
        if not (box[2] + pad <= o[0] or o[2] + pad <= box[0]
                or box[3] + pad <= o[1] or o[3] + pad <= box[1]):
            return True
    return False


def place_detail_box(bw, bh, occ, sheet_w, sheet_h, label_h=9.0, gap=6.0, step=5.0,
                     align_x=None):
    """给局部放大图找位置（不固定）：

    - 优先右侧空白（放到视图组右侧、从可用区顶端向下扫）；
    - 位置不足时再扫其它空白（视图间/下方空白），从右到左、从上到下扫。
    - align_x 给定（多张局部放大图时）先在同一竖列（x=align_x）从顶向下找，保证上下对齐。
    内容框 (bw×bh) 中心返回 (cx, cy)，上方预留 label_h 给「Ⅰ 2:1」标头；
    都放不下返回 None。
    """
    x_lo, y_lo, x_hi, y_hi = usable_area(sheet_w, sheet_h)
    th = bh + label_h
    if bw > (x_hi - x_lo) + 1e-6 or th > (y_hi - y_lo) + 1e-6:
        return None

    def fits(cx, cy):
        box = (cx - bw / 2.0, cy - bh / 2.0, cx + bw / 2.0, cy + th - bh / 2.0)
        if box[0] < x_lo - 1e-6 or box[2] > x_hi + 1e-6 or box[1] < y_lo - 1e-6 or box[3] > y_hi + 1e-6:
            return False
        return not box_hits(box, occ)

    # 0) 对齐列（多张放大图：与首张同 x，从上往下找空位）
    if align_x is not None:
        cx = float(align_x)
        cy = y_hi - th / 2.0
        while cy >= y_lo + th / 2.0 - 1e-6:
            if fits(cx, cy):
                return (cx, cy)
            cy -= step

    # 1) 右侧空白：先看最右占用边到可用区右缘的宽够不够
    right = max((o[2] for o in occ), default=x_lo)
    col_x0 = right + gap
    col_x1 = x_hi
    if col_x1 - col_x0 >= bw - 1e-6:
        cx = col_x0 + (col_x1 - col_x0) / 2.0
        cy = y_hi - th / 2.0
        while cy >= y_lo + th / 2.0 - 1e-6:
            if fits(cx, cy):
                return (cx, cy)
            cy -= step
    # 2) 其它空白：从右往左、从上往下扫
    cx = x_hi - bw / 2.0
    while cx >= x_lo + bw / 2.0 - 1e-6:
        cy = y_hi - th / 2.0
        while cy >= y_lo + th / 2.0 - 1e-6:
            if fits(cx, cy):
                return (cx, cy)
            cy -= step
        cx -= step
    return None


def place_detail_column(count, dia, occ, sheet_w, sheet_h, label_h=12.0, gap=14.0, step=5.0):
    """多张局部放大图：在一条共同的竖列（同 x）里从上往下紧排，保证上下对齐、间距一致。

    优先最右侧；该列排不下（被占用/超出可用区）逐列向左移。返回 [(cx, cy), ...] 或 None。
    """
    x_lo, y_lo, x_hi, y_hi = usable_area(sheet_w, sheet_h)
    th = float(dia) + float(label_h)          # 单张占位高（圆 + 上方标头）
    total_h = count * th + (count - 1) * float(gap)
    if total_h > (y_hi - y_lo) + 1e-6 or dia > (x_hi - x_lo) + 1e-6:
        return None
    cx = x_hi - float(dia) / 2.0
    while cx >= x_lo + float(dia) / 2.0 - 1e-6:
        cy0 = y_hi - float(dia) / 2.0 - float(label_h)
        cy = cy0
        while cy - th / 2.0 >= y_lo - 1e-6:
            boxes = []
            ok = True
            cur = cy
            for _i in range(count):
                box = (cx - dia / 2.0, cur - dia / 2.0,
                       cx + dia / 2.0, cur + th - dia / 2.0)
                if (box[0] < x_lo - 1e-6 or box[2] > x_hi + 1e-6
                        or box[1] < y_lo - 1e-6 or box[3] > y_hi + 1e-6
                        or box_hits(box, occ)):
                    ok = False
                    break
                boxes.append((cx, cur))
                cur -= th + gap
            if ok:
                return boxes
            cy -= step
        cx -= step
    return None
