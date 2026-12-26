# -*- coding: utf-8 -*-
"""把 kit（step_read_part）的摘要翻译成 kit_rules 需要的输入，并做出 dsh-nx 的规则决策。

为什么要有这一步：kit 提供的是**几何事实**（HLR、圆柱、孔、外轮廓），它没有
dsh-nx 的**制图规则**（选最少视图、第一角对齐、间距 ≥10% 幅宽、20 mm 尺寸走廊、
剖切面选在最多内孔处、比例 1:1 优先）。规则在 kit_rules.py，本模块负责把
kit 的数据喂给规则，产出 kit_render.py 能执行的 rules 字典。

纯函数：不 import NXOpen，不 import OCP。可单测。
"""
from __future__ import annotations

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import kit_rules as R  # noqa: E402
import kit_features as F  # noqa: E402

# dsh-nx 的语义轴（0=X, 1=Y, 2=Z）与 kit 的"front"视图（主视）之间的对应。
# kit 的 recommended_projection 给出 front_view_dir / front_x_dir（模型坐标向量）。
# 一个视图"看的轴" = 视线方向 dominant_axis。

FRONT = "front"
TOP = "top"


def _axis_of(vec):
    return R.dominant_axis(vec)


def _sight_of_view(eye_dir, x_right_dir):
    """视图的视线方向 dominant_axis（0/1/2），斜向返回 None。"""
    return _axis_of(eye_dir)


def hole_list(summary):
    """把 kit 的 holes 归一成 [(diameter, axis)]。"""
    out = []
    det = summary.get("detected_features") or {}
    for hole in det.get("holes") or []:
        try:
            out.append((round(float(hole.get("diameter_mm") or 0.0), 3),
                        list(hole.get("axis") or [1.0, 0.0, 0.0])))
        except Exception:
            continue
    return out


def bore_holes(summary):
    """只取真正的「孔」圆柱（role == hole）—— 排除外轮廓圆柱。"""
    out = []
    det = summary.get("detected_features") or {}
    for hole in det.get("holes") or []:
        try:
            out.append((round(float(hole.get("diameter_mm") or 0.0), 3),
                        list(hole.get("axis") or [1.0, 0.0, 0.0])))
        except Exception:
            continue
    return out


def models_views(summary):
    """可用的候选视图：主视 + 俯视 + 左视 + 右视（回转件用轴向端视）。

    回转件也要保留正交视图候选：一个有键槽/偏心孔的轴，光靠 front+end 覆盖不了
    所有孔轴方向和槽截面；让 minimal_views 自己按「覆盖全部特征」去挑。
    同一 (eye, xdir) 的候选只留一个（end 与 right/top 可能是同一个方向）。
    """
    det = summary.get("detected_features") or {}
    rec = det.get("recommended_projection") or {}
    eye = rec.get("front_view_dir") or [0.0, -1.0, 0.0]
    xdir = rec.get("front_x_dir") or [1.0, 0.0, 0.0]
    rot = bool(det.get("is_rotational_part"))
    out = []

    def _add(name, e, x):
        key = tuple(round(float(v), 3) for v in list(e) + list(x))
        for item in out:
            k2 = tuple(round(float(v), 3) for v in
                       list(item["eye_dir"]) + list(item["x_right_dir"]))
            if k2 == key:
                return
        out.append({"name": name, "eye_dir": list(e), "x_right_dir": list(x),
                    "sight": _axis_of(e)})

    _add(FRONT, eye, xdir)
    if rot:
        # 回转件需要「沿轴看」的端视图：直径只有在轴向视图里才是圆。
        axis = det.get("primary_axis") or [1.0, 0.0, 0.0]
        ax = _axis_of(axis)
        eye_vec = [0.0, 0.0, 0.0]
        eye_vec[ax] = 1.0
        xdir_vec = [0.0, 0.0, 0.0]
        xdir_vec[(ax + 1) % 3] = 1.0
        _add("end", eye_vec, xdir_vec)
    # 正交四向（第一角）：俯看 +Z，左看 -X，右看 +X，后看 +Y。
    for name, e, x in (("top", [0.0, 0.0, 1.0], [1.0, 0.0, 0.0]),
                       ("left", [-1.0, 0.0, 0.0], [0.0, -1.0, 0.0]),
                       ("right", [1.0, 0.0, 0.0], [0.0, 1.0, 0.0]),
                       ("bottom", [0.0, 0.0, -1.0], [1.0, 0.0, 0.0]),
                       ("back", [0.0, 1.0, 0.0], [-1.0, 0.0, 0.0])):
        _add(name, e, x)
    return out


def wanted_requirements(summary):
    """dsh-nx minimal_views 的"需求"：各轴长度 + 每个真实孔/外圆柱直径。

    回转件横截面的外径等同于直径，不重复要求（GB 禁止同一尺寸标两次）。
    外壁圆柱也算（circle_features 的语义）。
    """
    det = summary.get("detected_features") or {}
    bbox = summary.get("bounding_box_mm", {}).get("size") or []
    wanted = set()
    diameters = set()
    # 真实孔（role=hole）
    for diameter, _axis in bore_holes(summary):
        if diameter > 0:
            wanted.add(("dia", diameter))
            diameters.add(round(diameter, 3))
    # 外轮廓圆柱（回转件的各段外径）—— dsh-nx 的 circle_features 也收它
    for cylinder in summary.get("cylinders") or []:
        try:
            if cylinder.get("role") != "outer":
                continue
            sweep = cylinder.get("sweep_deg") or 0.0
            if sweep < 359.0:
                continue
            diameter = round(float(cylinder.get("diameter_mm") or 0.0), 3)
            if diameter > 0:
                wanted.add(("dia", diameter))
                diameters.add(diameter)
        except Exception:
            continue

    rot = bool(det.get("is_rotational_part"))
    axis_primary = _axis_of(det.get("primary_axis") or [1.0, 0.0, 0.0])
    for axis in range(3):
        if axis >= len(bbox):
            continue
        extent = round(float(bbox[axis]), 3)
        if extent <= 0.0:
            continue
        # 回转件横截面尺度=直径：只有该轴确实绕圈(round)才跳过长度需求
        if rot and axis != axis_primary:
            continue
        wanted.add(("len", axis))
    return wanted


def view_candidates(summary):
    """kit_rules.minimal_views 需要的候选列表。"""
    out = []
    for view in models_views(summary):
        out.append({
            "name": view["name"],
            "sight": view["sight"],
            "has_straight": True,     # kit 的 HLR 输出的是真边，不是剪影
            "span_axis": None,
        })
    return out


def decide_views(summary, features=None):
    """视图选择：覆盖全部特征（尺寸 + 孔轴 + 槽截面），不是「最少两个视图」。

    `features` 来自 kit_features.feature_summary —— 有特征清单时加入
      ("hole_axis", a)  : 孔轴方向的视图里孔才是圆
      ("profile", sight) : 槽的横截面只在看槽走向的视图里成截面（T 型槽必须给侧视图）
    返回值仍按 kit_rules.VIEW_ORDER 排序，`front` 必选。
    """
    wanted = set(wanted_requirements(summary))
    feats = features or F.feature_summary(summary)
    for axis in feats.get("hole_axes") or []:
        wanted.add(("hole_axis", int(axis)))
    for d in feats.get("slot_dirs") or []:
        wanted.add(("profile", int(d)))
    cands = view_candidates(summary)
    chosen = R.minimal_views(wanted, cands, must=[FRONT])
    if not chosen:
        chosen = [FRONT]
    return chosen


def section_decision(summary, features=None):
    """是否值得画剖视 + 剖切面原点。

    - 只有存在真实孔（不是外圆柱）才有内部特征
    - 孔已全部在某个视图里成为圆（且不是多级腔）→ 剖视只重复轮廓，跳过
    - 孔多（≥16 个，阵列孔）→ 剖开会被切成大量孤立剖面环，审计报
      SECTION_ISOLATED_HATCH_ISLAND，跳过（导轨 38 孔、台面 40 孔、鞍座 70 孔）
    - 否则剖切面过最大孔轴（原 project_section_hlr 默认取 primary_axis_point 会切空）
    """
    holes = bore_holes(summary)
    if not R.has_internal_features(holes):
        return None
    # 阵列孔：数量一大，剖开就碎成一堆孤立环
    if len(holes) >= 16:
        return None
    # 剖切方向：沿交叉最多孔轴的方向
    direction = R.section_cut_direction(holes)
    # 现有视图（第一视图的选择）里是否已经有孔显示为圆
    views = decide_views(summary, features)
    sights = []
    for view in models_views(summary):
        if view["name"] in views:
            sights.append(view["sight"])
    if R.bores_already_visible(holes, sights, depth_kinds=len({round(d, 3) for d, _ in holes})):
        return None
    # 剖切面过最大孔轴；剖切方向是孔轴方向时，取最大孔轴就在剖平面上
    big = sorted(holes, key=lambda item: -item[0])[0]
    return {"direction": direction, "axis": big[1]}


def cut_origin_for(summary, hole_axis):
    """从 kit summary 找最大孔的轴点（剖切面过它）。"""
    det = summary.get("detected_features") or {}
    holes = det.get("holes") or []
    if not holes:
        return None
    big = sorted(holes, key=lambda h: -(h.get("diameter_mm") or 0))[0]
    pt = big.get("axis_point_mm")
    if pt:
        return list(pt)
    return None


def resolve_layout(summary, features=None):
    """选图幅 + 比例 + 视图组：按**实际视图组的外包块**去套图幅。

    旧版只拿 bbox 的 X/Y 当「两个视图并排」，对三视图/侧视的块会低估尺寸，
    结果要么图幅小到放不下，要么比例选得过大。现在用 layout_block 算真实块。
    """
    bbox = summary.get("bounding_box_mm", {}).get("size") or [0, 0, 0]
    feats = features or F.feature_summary(summary)
    views = decide_views(summary, feats)
    section = section_decision(summary, feats)
    dims = (bbox[0], bbox[1], bbox[2])
    names = [v for v in views if v in R.VIEW_GRID]
    if not names:
        names = [FRONT]
    for scale in (1.0, 0.5, 0.4, 0.25, 0.2, 0.125, 0.1, 0.05):
        sizes = {}
        for n in names:
            w, h = R.view_extent(n, dims)
            sizes[n] = (w * scale, h * scale)
        pick = R.pick_sheet_for_block(list(sizes.items()))
        if pick is not None:
            size = pick[0]
            rules = {"size": size, "scale": scale, "views": names,
                     "gap": R.view_gap(_sheet_wh(size)[0]),
                     "corridor": R.CORRIDOR,
                     "first_angle_pair": False}
            if section is not None:
                cut = cut_origin_for(summary, section.get("axis"))
                if cut is not None:
                    rules["section"] = {"cut_origin": cut,
                                        "direction": section.get("direction")}
            return rules
    rules = {"size": "A0", "scale": 0.05, "views": names,
             "gap": R.view_gap(1189.0), "corridor": R.CORRIDOR,
             "first_angle_pair": False}
    return rules


def _sheet_wh(name):
    table = {"A4H": (297.0, 210.0), "A3": (420.0, 297.0), "A2": (594.0, 420.0),
             "A1": (841.0, 594.0), "A0": (1189.0, 841.0)}
    return table.get(name, (420.0, 297.0))


def make_rules(summary, surfaces=None, bbox=None):
    feats = F.feature_summary(summary, surfaces, bbox)
    rules = resolve_layout(summary, feats)
    rules["features"] = feats
    return rules
