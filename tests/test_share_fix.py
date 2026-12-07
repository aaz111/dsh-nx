# -*- coding: utf-8 -*-
"""问题 3/5 修复后的纯逻辑验证。

对应 dsh-nx测试改动与问题.md 的问题 3（share 口径）与问题 5（显式路径缺检查）。
运行：C:\\Python314\\python.exe test_share_fix.py
"""

import math
import sys

sys.stdout.reconfigure(encoding="utf-8")

failures = []


def check(cond, msg):
    print(("  PASS  " if cond else "  FAIL  ") + msg)
    if not cond:
        failures.append(msg)


SCALE_LADDER = (5.0, 4.0, 3.0, 2.5, 2.0, 1.5, 1.25, 1.0, 0.8, 0.75, 0.6, 0.5,
                0.4, 0.3, 0.25, 0.2, 0.15, 0.1, 0.05, 0.02)


# ---------------------------------------------------------------------------
# 1. share 口径：面积 vs 联合外框
# ---------------------------------------------------------------------------
print("1. share 口径")

# 报告实测的 AskViewBorders
front = (429.0, 449.7, 539.4, 475.6)     # 宽 110.4, 高 25.9
right = (868.3, 448.7, 907.0, 474.7)     # 宽  38.7, 高 26.0
paper = (1189.0, 841.0)

union_w = max(front[2], right[2]) - min(front[0], right[0])
union_h = max(front[3], right[3]) - min(front[1], right[1])
share_old = max(union_w / paper[0], union_h / paper[1])

area_front = (front[2] - front[0]) * (front[3] - front[1])
area_right = (right[2] - right[0]) * (right[3] - right[1])
share_new = (area_front + area_right) / (paper[0] * paper[1])

print("   联合外框 %.0f x %.0f mm -> share = %.4f" % (union_w, union_h, share_old))
print("   面积之和 %.0f + %.0f mm2 -> share = %.4f" % (area_front, area_right, share_new))

check(share_old > 0.15, "旧口径 %.4f 超过阈值，校正永不触发（复现问题 3）" % share_old)
check(share_new < 0.15, "新口径 %.4f 低于阈值，校正会触发" % share_new)
check(share_old > share_new * 10,
      "两者差一个数量级以上（%.4f vs %.4f），正是报告说的虚高" % (share_old, share_new))


# ---------------------------------------------------------------------------
# 2. 目标比例：平方根而不是线性
# ---------------------------------------------------------------------------
print()
print("2. 目标比例算法")


def guard_target(got, share, want=0.40):
    if not (0 < share < 0.15):
        return None
    factor = math.sqrt(want / share)
    target = got * min(factor, 400.0)
    better = next((s for s in SCALE_LADDER if s <= target), SCALE_LADDER[-1])
    return better if better > got else None


# 报告场景：0.0104 @ 0.4%
r = guard_target(0.0104, 0.004)
check(r is not None, "0.4%% 时触发校正")
check(r > 0.0104, "校正后比例变大: 0.0104 -> %r" % r)

# 线性旧算法会怎样
def old_target(got, share):
    target = got * min(0.90 / share, 30.0)
    return next((s for s in SCALE_LADDER if s <= target), SCALE_LADDER[-1])


r_old = old_target(0.0104, 0.004)
print("   旧线性算法给: %.4f   新平方根给: %.4f" % (r_old, r))
check(r_old <= 0.0104 * 30.1, "旧算法被 30 倍上限夹住")

# 关键：面积随比例平方变化，线性倍数会过冲。
# 旧算法 0.0104 -> 0.3 是 28.8 倍线性 = 832 倍面积，从 0.4% 冲到 333%，远超图幅。
area_old = 0.004 * (r_old / 0.0104) ** 2
area_new = 0.004 * (r / 0.0104) ** 2
print("   旧算法实际面积: %.1f%%   新算法实际面积: %.1f%%" % (area_old * 100, area_new * 100))
check(area_old > 1.0, "旧算法把视图撑到图幅的 %.0f%%，必然溢出" % (area_old * 100))
check(area_new < 0.6, "新算法落在 60%% 以内，不溢出（%.1f%%）" % (area_new * 100))
check(abs(area_new - 0.40) < 0.10,
      "新算法接近 40%% 目标（%.1f%%）" % (area_new * 100))

# 40% 目标下，0.4% 需要 10 倍
need = math.sqrt(0.40 / 0.004)
check(9.9 < need < 10.1, "0.4%% 到 40%% 需要约 10 倍（实为 %.2f）" % need)

# 正常占幅不干预
check(guard_target(0.2, 0.55) is None, "占 55%% 时不干预")
check(guard_target(0.2, 0.15) is None, "恰好 15%% 时不干预（开区间）")
check(guard_target(0.2, 0.14) is not None, "14%% 时干预")

# 比例已经够大时不降级
check(guard_target(1.0, 0.14) is None or guard_target(1.0, 0.14) > 1.0,
      "比例已 1.0 时不会被降级")


# ---------------------------------------------------------------------------
# 3. 显式路径的「目标页为空」检查
# ---------------------------------------------------------------------------
print()
print("3. 显式路径的页面检查")


def explicit_path_action(occupied, can_make_fresh=True):
    """复刻 cmd_drawing 里显式路径的新准入逻辑。"""
    if occupied == 0:
        return "draw"
    if can_make_fresh:
        return "fresh_sheet"
    return "raise"


check(explicit_path_action(0) == "draw", "页为空 → 直接画")
check(explicit_path_action(4) == "fresh_sheet",
      "页上已有 4 视图 → 新开一张空页，不动原有视图（报告问题 5 的核心）")
check(explicit_path_action(4, can_make_fresh=False) == "raise",
      "开不出新页时明确报错，不再去缩放已有视图")

# 对照：旧行为无条件画
def explicit_path_old(occupied):
    return "draw"


check(explicit_path_old(4) == "draw", "旧行为：4 视图时照样在 Sheet 3 上画，把 0.19 缩成 0.004")
check(explicit_path_old(4) != explicit_path_action(4),
      "新旧行为在已有视图时不同 —— 这就是修复点")


# ---------------------------------------------------------------------------
# 4. 归一化后 cap 是否还能给出可用 factor
# ---------------------------------------------------------------------------
print()
print("4. 归一化后的 cap")

paper_w, paper_h = 1189.0, 841.0
# 归一后视图尺寸回到模型尺寸量级
sizes_norm = {"Front": (2076.0 * 0.6, 2076.0 * 0.14), "Right": (2076.0 * 0.21, 2076.0 * 0.14)}
corridor = 20.0
usable_w = paper_w - 25.0 - 10.0
usable_h = paper_h - 25.0 - 10.0
budget_w = max(40.0, usable_w - 2 * corridor) * 0.72
budget_h = max(40.0, usable_h - 2 * corridor) * 0.62
widest = max(v[0] for v in sizes_norm.values())
tallest = max(v[1] for v in sizes_norm.values())
cap = min(budget_w / (widest * 2.0), budget_h / tallest)
cap = max(0.1, min(cap, 2.0))
print("   widest=%.0f tallest=%.0f -> cap=%.4f" % (widest, tallest, cap))

factor = next((s for s in SCALE_LADDER if s <= cap + 1e-9), SCALE_LADDER[-1])
final = 1.0 * factor
check(factor > 0.02, "归一后能取到比最小档更大的 factor（%.3f）" % factor)
check(final > 0.0104, "最终比例高于报告里的 0.0104（%.4f）" % final)

# 对照：不归一（base=0.0104）时
final_old = 0.0104 * factor
check(final_old < 0.0104, "不归一时终值更小（%.5f），负反馈成立" % final_old)


# ---------------------------------------------------------------------------
print()
if failures:
    print("失败 %d 项" % len(failures))
    for item in failures:
        print("  - " + item)
    sys.exit(1)
print("全部通过")
sys.exit(0)
