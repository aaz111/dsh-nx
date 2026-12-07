# -*- coding: utf-8 -*-
"""问题 I：明细表自适应列宽。

背景：26 字符的文件名（40a230_bearing_housing.prt）在 30 mm 代号列里，
即使把字号压到地板 2.0 也要 35 mm —— 任何阈值放宽都救不了。
正确做法是在 180 mm 总宽内重新分配。

运行：C:\\Python314\\python.exe test_bom_columns.py
"""

import sys

sys.stdout.reconfigure(encoding="utf-8")

failures = []


def check(cond, msg):
    print(("  PASS  " if cond else "  FAIL  ") + msg)
    if not cond:
        failures.append(msg)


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


BOM_FIELDS = {
    "no": ("序号", "No.", 12.0),
    "part": ("代号", "Part No.", 30.0),
    "name": ("名称", "Name", 66.0),
    "qty": ("数量", "Qty", 12.0),
    "material": ("材料", "Material", 30.0),
    "note": ("备注", "Remarks", 30.0),
}
BOM_ORDER = ("no", "part", "name", "qty", "material", "note")


def distribute(rows, text_size=3.0, order=BOM_ORDER):
    """复刻 cmd_bom_table 里的列宽重分配。"""
    columns = [(key, BOM_FIELDS[key][1], BOM_FIELDS[key][2]) for key in order]
    want = {key: width for key, _, width in columns}
    for index, row in enumerate(rows):
        cells = {"no": str(index + 1),
                 "part": str(row.get("partNo") or "") or row.get("file") or "-",
                 "name": str(row.get("name") or ""),
                 "qty": str(int(row.get("quantity") or 0)),
                 "material": str(row.get("material") or ""),
                 "note": str(row.get("note") or "")}
        for key, _label, default in columns:
            if key not in cells:
                continue
            need = text_width_mm(cells[key], text_size) * 1.10
            if need > want.get(key, default):
                want[key] = need

    total_w = sum(width for _, _, width in columns)
    need_total = sum(want.get(key, width) for key, _, width in columns)
    if need_total > total_w:
        over = need_total - total_w
        donors = [key for key, _, _ in columns
                  if key not in ("part", "name") and want.get(key, 0) > 12.0]
        capacity = sum(want[key] - 12.0 for key in donors)
        if capacity > 0:
            take = min(over, capacity)
            for key in donors:
                share = (want[key] - 12.0) / capacity
                want[key] = max(12.0, want[key] - take * share)

    return [(key, round(want.get(key, width), 1)) for key, _, width in columns]


# ---------------------------------------------------------------------------
print("1. 报告里的真实数据")
rows = [
    {"file": "40a230_bearing_housing.prt", "name": "BRACKET", "quantity": 1},
    {"file": "40a250_motor_seat.prt", "name": "SEAT", "quantity": 1},
]
widths = dict(distribute(rows))
print("   " + ", ".join("%s=%.1f" % kv for kv in widths.items()))

check(widths["part"] > 30.0, "代号列被加宽（%.1f > 30）" % widths["part"])
total = sum(widths.values())
check(abs(total - 180.0) < 1.0, "总宽仍是 180 mm（%.1f）" % total)


# ---------------------------------------------------------------------------
print()
print("2. 加宽后是否真的放得下")
def fits(text, col, size=3.0):
    margin = min(6.0, max(2.5, col * 0.09))
    avail = max(4.0, (col - margin) * 0.97)
    s = size
    while s > 2.0 and text_width_mm(text, s) > avail:
        s = round(s - 0.2, 2)
    return text_width_mm(text, s) <= avail, s


for f in ("40a230_bearing_housing.prt", "40a250_motor_seat.prt"):
    ok, size = fits(f, widths["part"])
    check(ok, "%s @ %.1f mm 列放得下（字号 %.1f）" % (f, widths["part"], size))

# 对照：原始 30 mm 列
for f in ("40a230_bearing_housing.prt", "40a250_motor_seat.prt"):
    ok, size = fits(f, 30.0)
    check(ok is False, "%s 在原始 30 mm 列放不下（复现问题 I，字号已压到 %.1f）" % (f, size))


# ---------------------------------------------------------------------------
print()
print("3. 短内容不应被无谓加宽")
short_rows = [{"file": "bracket.prt", "name": "BRACKET", "quantity": 1}]
w2 = dict(distribute(short_rows))
check(w2["part"] == 30.0, "短文件名时代号列保持 30 mm（%.1f）" % w2["part"])
check(w2["name"] == 66.0, "名称列保持默认 66 mm（%.1f）" % w2["name"])


# ---------------------------------------------------------------------------
print()
print("4. 数值列让出空间但不低于下限")
w3 = dict(distribute(rows))
check(w3["no"] >= 12.0, "序号列不低于 12 mm（%.1f）" % w3["no"])
check(w3["qty"] >= 12.0, "数量列不低于 12 mm（%.1f）" % w3["qty"])
check(w3["material"] >= 12.0, "材料列不低于 12 mm（%.1f）" % w3["material"])


# ---------------------------------------------------------------------------
print()
print("5. labels 覆盖后不需要加宽")
covered = [{"file": "40a230_bearing_housing.prt", "name": "BRACKET",
            "quantity": 1, "partNo": "SKSJ-Ⅱ-4-03"}]
w4 = dict(distribute(covered))
check(w4["part"] <= 32.0,
      "有 partNo 时代号列不必加宽（%.1f）—— 说明 labels 是更优解" % w4["part"])


# ---------------------------------------------------------------------------
print()
if failures:
    print("失败 %d 项" % len(failures))
    for item in failures:
        print("  - " + item)
    sys.exit(1)
print("全部通过")
sys.exit(0)
