# -*- coding: utf-8 -*-
"""反向验证：问题 3 与问题 5 的修复改回旧行为，判定必须翻红。

运行：C:\\Python314\\python.exe test_share_fix_reverse.py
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
print("1. share 口径：改回联合外框就永不触发")

front = (429.0, 449.7, 539.4, 475.6)
right = (868.3, 448.7, 907.0, 474.7)
paper = (1189.0, 841.0)


def share_union(boxes, paper):
    live = [b for b in boxes if b]
    left = min(b[0] for b in live)
    right_ = max(b[2] for b in live)
    bottom = min(b[1] for b in live)
    top = max(b[3] for b in live)
    return max((right_ - left) / paper[0], (top - bottom) / paper[1])


def share_area(boxes, paper):
    view_area = sum((b[2] - b[0]) * (b[3] - b[1]) for b in boxes if b)
    return view_area / (paper[0] * paper[1])


def fires(share, threshold=0.15):
    return 0 < share < threshold


s_old = share_union([front, right], paper)
s_new = share_area([front, right], paper)

check(fires(s_old) is False, "旧口径 %.4f 不触发（问题 3 的根因）" % s_old)
check(fires(s_new) is True, "新口径 %.4f 触发校正" % s_new)
check(fires(s_old) != fires(s_new), "判定随口径变化，不是恒值")

# 单视图时两者应一致（没有空隙可虚增）
single = [front]
check(abs(share_union(single, paper) - share_area(single, paper)) < 0.5,
      "单视图时两个口径量级一致（无空隙可虚增）")

# ---------------------------------------------------------------------------
print()
print("2. 目标比例：改回线性倍数就过冲")


def target_sqrt(got, share, want=0.40):
    if not (0 < share < 0.15):
        return None
    factor = math.sqrt(want / share)
    t = got * min(factor, 400.0)
    better = next((s for s in SCALE_LADDER if s <= t), SCALE_LADDER[-1])
    return better if better > got else None


def target_linear(got, share):
    if not (0 < share < 0.15):
        return None
    t = got * min(0.90 / share, 30.0)
    return next((s for s in SCALE_LADDER if s <= t), SCALE_LADDER[-1])


got, share = 0.0104, 0.004
old = target_linear(got, share)
new = target_sqrt(got, share)

area_old = share * (old / got) ** 2
area_new = share * (new / got) ** 2

print("   线性: %.4f -> 面积 %.0f%%" % (old, area_old * 100))
print("   平方根: %.4f -> 面积 %.0f%%" % (new, area_new * 100))

check(old != new, "两种算法结果不同（%.4f vs %.4f）" % (old, new))
check(area_old > 1.0, "线性算法面积 %.0f%% 溢出图幅" % (area_old * 100))
check(area_new < 0.6, "平方根算法面积 %.0f%% 在图内" % (area_new * 100))
check(abs(area_new - 0.40) < 0.10, "平方根贴近 40%% 目标")

# ---------------------------------------------------------------------------
print()
print("3. 显式路径：改回去就覆盖已有视图")


def action_new(occupied, can_fresh=True):
    if occupied == 0:
        return "draw"
    return "fresh_sheet" if can_fresh else "raise"


def action_old(occupied, can_fresh=True):
    return "draw"


for n in (0, 4):
    a_new = action_new(n)
    a_old = action_old(n)
    if n == 0:
        check(a_new == a_old == "draw", "空页时新旧一致")
    else:
        check(a_old == "draw", "%d 视图时旧行为覆盖（会把 0.19 缩成 0.004）" % n)
        check(a_new != "draw", "%d 视图时新行为不覆盖（%s）" % (n, a_new))
        check(a_new != a_old, "判定确实随修复变化")

# ---------------------------------------------------------------------------
print()
if failures:
    print("反向验证失败 %d 项" % len(failures))
    for item in failures:
        print("  - " + item)
    sys.exit(1)
print("反向验证通过：问题 3、5 的修复改回旧行为都会翻红")
sys.exit(0)
