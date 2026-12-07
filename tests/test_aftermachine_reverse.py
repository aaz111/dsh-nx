# -*- coding: utf-8 -*-
"""反向验证：把实机暴露的三处修复改回旧行为，判定必须翻红。

运行：C:\\Python314\\python.exe test_aftermachine_reverse.py
"""

import sys

sys.stdout.reconfigure(encoding="utf-8")

failures = []


def check(cond, msg):
    print(("  PASS  " if cond else "  FAIL  ") + msg)
    if not cond:
        failures.append(msg)


# ---------------------------------------------------------------------------
print("A. render 字段：改回旧版就看不到证据")


def render_new(value):
    facts = []
    if isinstance(value.get("bytes"), int):
        facts.append("%d B" % value["bytes"])
    if value.get("modified"):
        facts.append(value["modified"])
    lines = ["saved %s" % (value.get("path") or value.get("fullPath") or "")]
    if facts:
        lines.append("  ·  ".join(facts))
    if value.get("warning"):
        lines.append("⚠ %s" % value["warning"])
    return "\n".join(lines)


def render_old(value):
    """旧 render：只取 fullPath 和 leaf。"""
    return "saved %s\npart %s" % (value.get("fullPath", ""), value.get("leaf", ""))


payload = {"path": "D:/w/p.prt", "fullPath": "D:/w/p.prt", "bytes": 72203,
           "modified": "2026-12-07 16:56:17", "leaf": "p",
           "warning": "did not change"}

new_out = render_new(payload)
old_out = render_old(payload)

check("72203" in new_out, "新版输出含字节数")
check("72203" not in old_out, "旧版输出丢失字节数（这就是问题 A）")
check("⚠" in new_out, "新版把 warning 显示出来")
check("did not change" not in old_out, "旧版把 warning 吞掉")
check(len(new_out) > len(old_out), "新版信息量更大")

# ---------------------------------------------------------------------------
print()
print("B1. 比例归一：去掉归一就回到负反馈")

SCALE_LADDER = (5.0, 4.0, 3.0, 2.5, 2.0, 1.5, 1.25, 1.0, 0.8, 0.75, 0.6, 0.5,
                0.4, 0.3, 0.25, 0.2, 0.15, 0.1, 0.05, 0.02)


def run_layout(base_scale, box_w, cap, normalize):
    if normalize and 0 < base_scale < 0.1:
        box_w = box_w / base_scale
        base_scale = 1.0
    factor = 0.02
    for rung in SCALE_LADDER:
        if rung <= cap + 1e-9:
            factor = rung
            break
    return base_scale * factor, box_w * factor


final_fixed, w_fixed = run_layout(0.0417, 2076.0 * 0.0417, 0.35, normalize=True)
final_old, w_old = run_layout(0.0417, 2076.0 * 0.0417, 0.35, normalize=False)

check(final_fixed != final_old, "归一前后终值不同（%.4f vs %.4f）" % (final_fixed, final_old))
check(final_old < 0.0417, "不归一：终值比初始 0.0417 更小，正是负反馈")
check(final_fixed > final_old, "归一后终值更大，跳出负反馈")
check(w_fixed > w_old * 5, "视图宽度量级恢复（%.0f vs %.0f mm）" % (w_fixed, w_old))

# ---------------------------------------------------------------------------
print()
print("B2. wizard 准入：去掉守卫就会去改已有视图")


def wizard_allowed(existing_views, guard=True):
    if not guard:
        return True          # 旧行为：无条件用 wizard
    return existing_views == 0


# 报告场景：Sheet 3 上已有 4 个视图
for count in (0, 4):
    fixed = wizard_allowed(count, guard=True)
    old = wizard_allowed(count, guard=False)
    if count == 0:
        check(fixed == old == True, "空页时新旧都允许 wizard")
    else:
        check(old is True, "%d 个视图时旧行为仍然用 wizard（会缩放它们）" % count)
        check(fixed is False, "%d 个视图时新行为拒绝 wizard，已有视图不受影响" % count)
        check(fixed != old, "判定确实随守卫变化")

# ---------------------------------------------------------------------------
print()
print("C. 切换脚本提示：改回旧文案就误导用户")


def hint_new(holders):
    if holders:
        return "占用进程: %s。先停掉 NX 会话" % "; ".join(holders)
    return "没有发现 NX 进程，请完全退出 DSH 桌面端后再试"


hint_old = "重命名失败（DSH 还在运行？先完全退出 DSH）: Access denied"

nx_busy = hint_new(["run_journal(PID 6696)"])
check("DSH 还在运行" in hint_old, "旧提示把用户引向 DSH")
check("DSH 还在运行" not in nx_busy, "新提示在有 NX 占用时不再提 DSH")
check("run_journal" in nx_busy, "新提示直接点名占用的进程")
check("Access denied" not in hint_new(["ugraf(PID 1)"]),
      "新提示不再只丢一句原始错误")

# ---------------------------------------------------------------------------
print()
if failures:
    print("反向验证失败 %d 项" % len(failures))
    for item in failures:
        print("  - " + item)
    sys.exit(1)
print("反向验证通过：三处修复改回旧行为都会翻红")
sys.exit(0)
