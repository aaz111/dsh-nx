# -*- coding: utf-8 -*-
"""实机验证后追加的三处修复，纯逻辑验证。

对应 dsh-nx实机验证报告.md 里的问题 A / B / C：
  A  render 丢弃新字段
  B1 比例校正只在 wizard 生效 + fitted 的负反馈
  B2 wizard 会改坏已有视图
  C  switch-to-local.ps1 的报错指向

运行：C:\\Python314\\python.exe test_aftermachine.py
"""

import os
import sys

sys.stdout.reconfigure(encoding="utf-8")

failures = []


def check(cond, msg):
    print(("  PASS  " if cond else "  FAIL  ") + msg)
    if not cond:
        failures.append(msg)


# ---------------------------------------------------------------------------
# A. nx_save 的 render 必须带上写盘证据
# ---------------------------------------------------------------------------
print("A. nx_save 输出字段")


def render_save(value):
    """复刻 tools.js 里 nx_save 的 render（单行版）。"""
    facts = []
    if isinstance(value.get("bytes"), int):
        facts.append("%d B" % value["bytes"])
    if value.get("modified"):
        facts.append(value["modified"])
    if value.get("dirty") is False:
        facts.append("unmodified")
    head = "saved %s" % (value.get("path") or value.get("fullPath") or "")
    if facts:
        head += "  (" + "  ·  ".join(facts) + ")"
    if value.get("warning"):
        head += "  ⚠ %s" % value["warning"]
    if value.get("leaf"):
        head += "  ·  part %s" % value["leaf"]
    return [{"type": "text", "text": head}]


old_render = "saved X\npart wedge"   # 旧 render 只取 fullPath 和 leaf

full = {"path": "D:/w/prt.prt", "bytes": 72203,
        "modified": "2026-12-07 16:56:17", "dirty": False, "leaf": "prt"}
parts = render_save(full)
out = parts[0]["text"]
check(len(parts) == 1, "render 只返回一个 text part")
check("\n" not in out, "输出是单行（多行会被工具结果层截成首行）")
check("72203 B" in out, "输出里带文件大小: %r" % ("72203 B" in out))
check("2026-12-07 16:56:17" in out, "输出里带修改时间")
check("unmodified" in out, "dirty=False 时标注 unmodified")
check(out != old_render and "72203" not in old_render,
      "新输出比旧输出多出写盘证据（旧版看不到这些）")

# 有 warning 时必须显眼
warned = {"path": "D:/w/prt.prt", "bytes": 100,
          "modified": "2026-12-07 16:00:00",
          "warning": "file size and timestamp did not change", "leaf": "prt"}
out2 = render_save(warned)[0]["text"]
check("⚠" in out2, "有 warning 时带醒目前缀")
check("did not change" in out2, "warning 正文可见")
check("\n" not in out2, "带 warning 时仍是单行")

# 没有 bytes（老 worker）时不能崩
minimal = {"fullPath": "D:/w/prt.prt", "leaf": "prt"}
out3 = render_save(minimal)[0]["text"]
check(out3.startswith("saved D:/w/prt.prt"), "缺字段时退回旧格式，不报错: %r" % out3)

# ---------------------------------------------------------------------------
# B1. fitted 的负反馈：陈旧小比例把阶梯拖死
# ---------------------------------------------------------------------------
print()
print("B1. 比例阶梯的负反馈")

SCALE_LADDER = (5.0, 4.0, 3.0, 2.5, 2.0, 1.5, 1.25, 1.0, 0.8, 0.75, 0.6, 0.5,
                0.4, 0.3, 0.25, 0.2, 0.15, 0.1, 0.05, 0.02)


def layout_ratio(base_scale, box_w_mm, factor_cap):
    """取阶梯里不超过 cap 的最大 factor，返回 (factor, 最终绝对比例, 视图宽)。"""
    factor = 0.02
    for rung in SCALE_LADDER:
        if rung <= factor_cap + 1e-9:
            factor = rung
            break
    return factor, base_scale * factor, box_w_mm * factor


# 报告实测：视图在 0.0417 时被压到 0.0054（框宽约 87 mm）
factor_old, final_old, w_old = layout_ratio(0.0417, 2076.0 * 0.0417, 0.35)
check(final_old < 0.0417, "旧行为：从 0.0417 出发只会越乘越小（终值 %.4f）" % final_old)
check(final_old < 0.05, "旧终值落到 0.05 以下，视图缩小一个数量级（%.4f）" % final_old)

# 新逻辑：base 低于 1:10 时先把基准归一到 1.0
def normalize(base_scale, box_w):
    if 0 < base_scale < 0.1:
        return 1.0, box_w / base_scale, base_scale
    return base_scale, box_w, None


base_n, box_n, anchor = normalize(0.0417, 2076.0 * 0.0417)
check(anchor == 0.0417, "识别出需要归一的小比例")
check(base_n == 1.0, "基准被归一到 1.0")
check(abs(box_n - 2076.0) < 1.0, "视图框同步换算回模型尺寸（%.1f mm），几何未变" % box_n)

factor_new, final_new, w_new = layout_ratio(base_n, box_n, 0.35)
check(final_new > final_old, "归一后终值更大（%.4f > %.4f）" % (final_new, final_old))
check(w_new > w_old, "归一后视图更宽（%.1f > %.1f mm）" % (w_new, w_old))

# 比例本来就正常时不能被归一
base_ok, box_ok, anchor_ok = normalize(0.5, 500.0)
check(anchor_ok is None and base_ok == 0.5 and box_ok == 500.0,
      "比例正常（0.5）时不干预")

# 边界：0.1 不该触发（阈值是 < 0.1）
_, _, anchor_edge = normalize(0.1, 100.0)
check(anchor_edge is None, "恰好在 0.1 时不触发归一")

# ---------------------------------------------------------------------------
# B1b. 统一的 undersized 守卫
# ---------------------------------------------------------------------------
print()
print("B1b. 视图占幅不足时的校正")


def guard(got, share, pinned=False):
    if pinned or not (0 < share < 0.15):
        return None
    target = got * min(0.90 / share, 30.0)
    return next((s for s in SCALE_LADDER if s <= target), SCALE_LADDER[-1])


r = guard(0.0054, 0.002)
check(r is not None, "占 0.2%% 时触发校正")
check(r > 0.0054, "校正后比例变大: 0.0054 -> %r" % r)

check(guard(0.2, 0.55) is None, "占 55%% 时不干预")
check(guard(0.1, 0.50, pinned=True) is None, "调用方显式给了比例时一律不干预")

# 报告里 wizard 那个案例：0.0417 占 1.1%
r2 = guard(0.0417, 0.011)
check(r2 is not None and r2 > 0.0417, "wizard 的 0.0417 @1.1%% 也会被拉起来: %r" % r2)

# ---------------------------------------------------------------------------
# B2. wizard 只能用空页
# ---------------------------------------------------------------------------
print()
print("B2. wizard 的页面约束")


def decide_wizard(sheet_exists, existing_views, named_ok=True):
    """复刻 cmd_drawing 里 wizard 的准入判断。"""
    if not sheet_exists or not named_ok:
        return "fitted"
    if existing_views > 0:
        return "fitted"
    return "wizard"


check(decide_wizard(True, 0) == "wizard", "空页 → 允许 wizard")
check(decide_wizard(True, 4) == "fitted", "页上已有 4 个视图 → 回退 fitted（不缩放它们）")
check(decide_wizard(False, 0) == "fitted", "没有可用页 → 回退 fitted")
check(decide_wizard(True, 0, named_ok=False) == "fitted", "无法把该页设为当前 → 回退 fitted")

# 关键：报告里的场景 —— 指定 Sheet 9 但 Sheet 3 有 4 个视图
# 旧行为会去动 Sheet 3；新行为根本不让 wizard 上场
check(decide_wizard(True, 4) == "fitted",
      "报告场景复现：Sheet 3 有 4 视图时 wizard 被拒绝，0.19 不会被改成 0.0417")

# ---------------------------------------------------------------------------
# C. switch-to-local.ps1 的占用提示
# ---------------------------------------------------------------------------
print()
print("C. 切换脚本的占用检测")


def hint_for(holders):
    if holders:
        return "占用进程: %s。先停掉 NX 会话" % "; ".join(holders)
    return "没有发现 NX 进程，请完全退出 DSH 桌面端后再试"


check("run_journal" in hint_for(["run_journal(PID 6696)"]),
      "能报出 run_journal 占用")
check("ugraf" in hint_for(["ugraf(PID 40520)"]), "能报出 ugraf 占用")
both = hint_for(["run_journal(PID 6696)", "ugraf(PID 40520)"])
check("run_journal" in both and "ugraf" in both, "两个都占用时都列出")
check("DSH" in hint_for([]), "确实没有 NX 进程时才提 DSH")
check("DSH" not in hint_for(["run_journal(PID 1)"]),
      "有 NX 占用时不再误导用户去查 DSH")

# 脚本文件本身要能通过语法解析
script = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                      "dsh-nx", "switch-to-local.ps1")
check(os.path.exists(script), "switch-to-local.ps1 存在")
if os.path.exists(script):
    with open(script, encoding="utf-8") as handle:
        body = handle.read()
    check("run_journal" in body and "ugraf" in body, "脚本里已加入进程检测")
    check("DSH 还在运行？" not in body, "旧的误导性提示已移除")
    # 第二轮：junction 断掉依赖解析链，改为复制
    check("New-Item -ItemType Junction" not in body,
          "已不再创建 junction（junction 会让 fiberPhase 变 null）")
    check("Copy-Item" in body, "改为复制内容到安装目录")
    check("Get-TreeHash" in body, "用仓库哈希判断是否已经是开发版")
    check("node_modules" in body, "脚本说明里提到依赖解析链")
    # 行尾不应是双重 CRLF
    lines = body.splitlines()
    check(len(lines) < 140, "行数正常（%d 行），未出现双空行膨胀" % len(lines))

# ---------------------------------------------------------------------------
print()
if failures:
    print("失败 %d 项" % len(failures))
    for item in failures:
        print("  - " + item)
    sys.exit(1)
print("全部通过")
sys.exit(0)
