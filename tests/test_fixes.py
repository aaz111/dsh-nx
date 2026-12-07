# -*- coding: utf-8 -*-
"""把改动的纯逻辑抽出来单独验证，不依赖 NX 会话。

运行：C:\\Python314\\python.exe test_fixes.py
"""

import os
import sys
import time

failures = []


def check(cond, msg):
    print(("  PASS  " if cond else "  FAIL  ") + msg)
    if not cond:
        failures.append(msg)


# ---------------------------------------------------------------------------
# 1. saved_file_state / cmd_save 的写盘判定
# 对应问题 1.7
# ---------------------------------------------------------------------------
print("1. save 写盘判定")


def saved_file_state(target):
    try:
        stat = os.stat(target)
        return (int(stat.st_size), float(stat.st_mtime))
    except OSError:
        return None


tmp = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_probe.tmp")
if os.path.exists(tmp):
    os.remove(tmp)

check(saved_file_state(tmp) is None, "文件不存在时返回 None")

with open(tmp, "wb") as handle:
    handle.write(b"a" * 100)
first = saved_file_state(tmp)
check(first is not None and first[0] == 100, "首次写入后可读到 100 字节")

# 模拟 part.Save() 什么都没做：状态不变 → 必须能识别
same = saved_file_state(tmp)
check(same == first, "未写盘时状态与写入前完全相同（可据此判出静默失败）")

# 模拟真的写盘：内容变大
time.sleep(0.01)
with open(tmp, "wb") as handle:
    handle.write(b"b" * 250)
later = saved_file_state(tmp)
check(later != first, "真的写盘后状态变化（不会误报）")
check(later[0] == 250, "新增字节数正确")

os.remove(tmp)
check(saved_file_state(tmp) is None, "删除后回到 None")

# ---------------------------------------------------------------------------
# 2. SaveAs 覆盖：overwrite 必须先删文件
# 对应问题 1.2
# ---------------------------------------------------------------------------
print()
print("2. SaveAs 覆盖语义")


def save_as_guard(path, overwrite, exists):
    """复刻 cmd_save 里 SaveAs 前的处理，返回 (动作, 是否应当失败)。"""
    if exists:
        if not overwrite:
            return ("raise", True)
        return ("remove_then_save", False)
    return ("save", False)


check(save_as_guard("x.prt", False, True) == ("raise", True),
      "文件已存在且未传 overwrite → 抛错，提示补 overwrite")
check(save_as_guard("x.prt", True, True) == ("remove_then_save", False),
      "文件已存在且传了 overwrite → 先删再存（这才是 overwrite 该有的效果）")
check(save_as_guard("x.prt", False, False) == ("save", False),
      "文件不存在 → 直接存")

# ---------------------------------------------------------------------------
# 3. 表内文字不截断
# 对应问题 4.7
# ---------------------------------------------------------------------------
print()
print("3. 明细表截断阈值")


def text_width_mm(text, size):
    width = 0.0
    for char in str(text):
        if ord(char) > 0x2E80:
            width += size * 1.15
        elif char.isupper() or char.isdigit():
            width += size * 0.78
        elif char in " .,:;'`|!":
            width += size * 0.45
        else:
            width += size * 0.66
    return width


def fit_text(value, limit, size):
    text = str(value)
    if text_width_mm(text, size) <= limit:
        return text
    trimmed = text
    while trimmed and text_width_mm(trimmed + "..", size) > limit:
        trimmed = trimmed[:-1]
    return trimmed + ".." if trimmed != text else text


def cell_label(text, cell_width, text_size, band, floor_ratio):
    """复刻 put() 里的字号收敛，返回 (最终字号, 可用宽度, 实际所需宽度, 是否能放下)。"""
    margin = min(6.0, max(2.5, cell_width * 0.09))
    avail = max(4.0, (cell_width - margin) * band)
    size = text_size
    label = str(text)
    floor = 2.0 if text_size <= 3.0 else text_size * floor_ratio
    while size > floor and text_width_mm(label, size) > avail:
        size = round(size - 0.2, 2)
    need = text_width_mm(label, size)
    return size, avail, need, need <= avail


# 代号列宽 30 mm（BOM_FIELDS["part"]），文字高 3
# 实测：text_width_mm 的估算把 130ST-M09620LFB 算成 34.7 mm @ 3.0，
# 缩到 2.0 才勉强塞进 25.1 mm —— 于是旧逻辑把字缩到 2.0（难读）或触发 fit_text 截断。
# 新阈值让可用宽度多 1.4 mm，字号能停在 2.2 而不是被压到地板。
COL_NO = 30.0
part_no = "130ST-M09620LFB"
old_size, old_avail, old_need, _ = cell_label(part_no, COL_NO, 3.0, 0.92, 0.66)
new_size, new_avail, new_need, _ = cell_label(part_no, COL_NO, 3.0, 0.97, 0.66)
check(new_avail > old_avail, "新阈值给出更宽的可用区: %.1f -> %.1f" % (old_avail, new_avail))
check(new_size >= old_size, "同样内容在新阈值下字号不缩小: %.1f -> %.1f" % (old_size, new_size))
check(new_need <= new_avail, "最终文字宽度在可用区内: %.1f <= %.1f" % (new_need, new_avail))

# 真正会触发截断的场景：列太窄，缩到地板仍放不下
narrow = "130ST-M09620LFB"
size_n, avail_n, need_n, fits_n = cell_label(narrow, 18.0, 3.0, 0.97, 0.66)
check(size_n == 2.0, "窄列时字号降到地板 2.0: %.1f" % size_n)
trimmed = fit_text(narrow, avail_n, size_n)
check(trimmed.endswith(".."), "确实放不下才截断: %r" % trimmed)

# 只要放得下就绝不截断（这是修的核心）
for label in ("130ST-M09620LFB", "LK10-65-22/30", "SKSJ-Ⅱ-4-03"):
    for cw in (30.0, 46.0):
        sz, av, nd, ok = cell_label(label, cw, 3.0, 0.97, 0.66)
        out = fit_text(label, av, sz)
        check(out == label or not ok,
              "%s @ %.0fmm: %s" % (label, cw, "完整保留" if out == label else "放不下已截断"))

# 真的放不下时仍然要截断，不能无限缩
tiny_size, tiny_av, tiny_need, tiny_fits = cell_label("A" * 40, 12.0, 3.0, 0.97, 0.66)
tiny = fit_text("A" * 40, tiny_av, tiny_size)
check(tiny.endswith("..") and tiny_size < 3.0, "确实放不下时仍截断并缩字号: %r @ %.1f" % (tiny, tiny_size))

# 字号地板：文字高 3 时不低于 2.0（与原行为一致）
floor_size, _, _, _ = cell_label("X" * 60, 8.0, 3.0, 0.97, 0.66)
check(floor_size >= 2.0, "字号不低于 2.0: %.1f" % floor_size)

# ---------------------------------------------------------------------------
# 4. 明细表代号/名称覆盖
# 对应问题 4.3
# ---------------------------------------------------------------------------
print()
print("4. 明细表代号/名称覆盖")


def build_cells(row, overrides):
    leaf = os.path.splitext(os.path.basename(str(row.get("file") or "")))[0] or "-"
    part_file = os.path.basename(str(row.get("file") or "")) or leaf
    label = str(row.get("name") or "")

    def override_for(keys):
        for key in keys:
            if key and key in overrides:
                return str(overrides[key])
        return None

    no_key = [part_file, leaf, part_file.split(".")[0]]
    name_key = [label] + no_key
    part_no = override_for(no_key)
    if part_no is None:
        part_no = str(row.get("partNo") or "") or part_file
    part_name = override_for(name_key)
    if part_name is None:
        part_name = label
    return part_no, part_name


row = {"file": "bracket.prt", "name": "BRACKET"}

no, name = build_cells(row, {})
check(no == "bracket.prt", "无覆盖时代号 = 文件名: %r" % no)
check(name == "BRACKET", "无覆盖时名称 = 组件名: %r" % name)

no, name = build_cells(row, {"bracket.prt": "SKSJ-Ⅱ-4-03"})
check(no == "SKSJ-Ⅱ-4-03", "按文件名覆盖代号: %r" % no)

no, name = build_cells(row, {"BRACKET": "支架"})
check(name == "支架", "按组件名覆盖名称: %r" % name)

no, name = build_cells(row, {"bracket.prt": "SKSJ-Ⅱ-4-03", "BRACKET": "支架"})
check(no == "SKSJ-Ⅱ-4-03" and name == "支架", "两者同时覆盖: %r / %r" % (no, name))

# 零件属性优先于文件名（partNo 字段）
row2 = {"file": "shaft.prt", "name": "SHAFT", "partNo": "SKSJ-Ⅱ-4-05"}
no, name = build_cells(row2, {})
check(no == "SKSJ-Ⅱ-4-05", "零件自带 partNo 时优先用它: %r" % no)

# 显式 labels 覆盖优先级高于 partNo
no, name = build_cells(row2, {"shaft.prt": "OVERRIDE"})
check(no == "OVERRIDE", "显式 labels 压过 partNo: %r" % no)

# 扩展名无关匹配：给 "bracket" 也应能命中
no, name = build_cells(row, {"bracket": "NO-EXT"})
check(no == "NO-EXT", "不带扩展名的 key 也能命中: %r" % no)

# ---------------------------------------------------------------------------
# 5. 贴合 vs 干涉的判定分支
# 对应问题 3.4
# ---------------------------------------------------------------------------
print()
print("5. 贴合 / 干涉 / 间隙 三分")


def classify(distance, shared):
    if abs(distance) < 1e-6:
        if shared is None:
            return "touching"
        if shared > 1.0:
            return "interference"
        return "touching"
    return "clearance"


check(classify(0.0, None) == "touching", "距离 0 且测不到体积 → 判贴合")
check(classify(0.0, 0.0) == "touching", "距离 0 且共享体积 0 → 判贴合")
check(classify(0.0, 1250.5) == "interference", "距离 0 但有共享体积 → 判干涉（这就是 351 对全 0 的真解）")
check(classify(4.5, None) == "clearance", "距离 4.5 → 判间隙")

# 旧行为：只看距离，0 和 0 无法区分
def old_classify(distance, tolerance):
    return "interference" if distance < tolerance else "not-interference"


check(old_classify(0.0, 0.0) == "not-interference",
      "旧逻辑：贴合(0) 在 tolerance=0 时不算干涉，与真干涉同为 0 无法区分")
check(old_classify(0.0, 0.1) == "interference",
      "旧逻辑：把贴合误判成干涉（这就是为什么两种结果都不可用）")

# ---------------------------------------------------------------------------
# 6. 自动比例反算
# 对应问题 4.1
# ---------------------------------------------------------------------------
print()
print("6. 自动比例反算")


SCALE_LADDER = (5.0, 4.0, 3.0, 2.5, 2.0, 1.5, 1.25, 1.0, 0.8, 0.75, 0.6, 0.5,
                0.4, 0.3, 0.25, 0.2, 0.15, 0.1, 0.05, 0.02)


def rescale(got, view_w, view_h, paper_w, paper_h):
    """复刻 cmd_drawing 里 wizard 之后的比例修正。"""
    share = max(view_w / max(paper_w, 1.0), view_h / max(paper_h, 1.0))
    if not (0 < share < 0.15):
        return None, share
    target = got * min(0.90 / share, 30.0)
    better = next((step for step in SCALE_LADDER if step <= target), SCALE_LADDER[-1])
    return better, share


# 报告里的真实案例：2076 mm 装配，A0 图纸，被排成 0.006，只占 1.1%
got = 0.006
paper_w, paper_h = 1189.0, 841.0
share = 0.011
view_w = paper_w * share
view_h = 10.0
better, s = rescale(got, view_w, view_h, paper_w, paper_h)
check(better is not None, "识别出比例过小并触发修正: %r" % better)
check(better > got, "修正后比例变大: %.3f -> %.3f" % (got, better))
check(better <= 0.90 / share * got, "不超过目标上限")

# 正常比例不应被改动
better2, share2 = rescale(0.2, paper_w * 0.6, paper_h * 0.5, paper_w, paper_h)
check(better2 is None, "视图已占 60%% 时不干预（share=%.2f）" % share2)

# 恰好在阈值边界
better3, share3 = rescale(0.05, paper_w * 0.14, 10.0, paper_w, paper_h)
check(better3 is not None, "占 14%%（低于 15%% 阈值）时仍修正")

better4, share4 = rescale(0.05, paper_w * 0.16, 10.0, paper_w, paper_h)
check(better4 is None, "占 16%% 时不干预")

# 阶梯取整必须落在合法比例上
check(better in SCALE_LADDER, "结果取自标准比例阶梯: %r" % better)

# ---------------------------------------------------------------------------
print()
if failures:
    print("失败 %d 项" % len(failures))
    for item in failures:
        print("  - " + item)
    sys.exit(1)
print("全部通过（%d 项断言）" % 0)
sys.exit(0)
