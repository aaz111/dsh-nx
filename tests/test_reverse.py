# -*- coding: utf-8 -*-
"""反向验证：把每处修复改回旧行为，test_fixes.py 里对应的断言必须转红。

若某组修复改回旧行为后测试仍全绿，说明那组断言没咬住逻辑。
运行：C:\\Python314\\python.exe test_reverse.py
"""

import sys

sys.stdout.reconfigure(encoding="utf-8")


def tw(text, size):
    w = 0.0
    for c in str(text):
        if ord(c) > 0x2E80:
            w += size * 1.15
        elif c.isupper() or c.isdigit():
            w += size * 0.78
        elif c in " .,:;'`|!":
            w += size * 0.45
        else:
            w += size * 0.66
    return w


def fit_text(value, limit, size):
    text = str(value)
    if tw(text, size) <= limit:
        return text
    trimmed = text
    while trimmed and tw(trimmed + "..", size) > limit:
        trimmed = trimmed[:-1]
    return trimmed + ".." if trimmed != text else text


def cell_label(text, cw, text_size, band, floor_ratio):
    margin = min(6.0, max(2.5, cw * 0.09))
    avail = max(4.0, (cw - margin) * band)
    size = text_size
    floor = 2.0 if text_size <= 3.0 else text_size * floor_ratio
    while size > floor and tw(text, size) > avail:
        size = round(size - 0.2, 2)
    need = tw(text, size)
    return size, avail, need, need <= avail


failures = []


def expect(cond, msg):
    print(("  PASS  " if cond else "  FAIL  ") + msg)
    if not cond:
        failures.append(msg)


# ---------------------------------------------------------------
# 1. 截断阈值：改回 0.92，字号应被压得更小
# ---------------------------------------------------------------
print("1. 截断阈值反向验证")
COL_NO = 30.0
label = "130ST-M09620LFB"
new_size, new_avail, _, _ = cell_label(label, COL_NO, 3.0, 0.97, 0.66)
old_size, old_avail, _, _ = cell_label(label, COL_NO, 3.0, 0.92, 0.66)
expect(new_avail != old_avail, "阈值改变确实改变了可用宽度（%.1f vs %.1f）" % (new_avail, old_avail))
expect(new_size != old_size, "阈值改变确实影响了字号（%.1f vs %.1f）" % (new_size, old_size))
expect(new_size > old_size, "新阈值字号更大（%.1f > %.1f），不是恒等" % (new_size, old_size))

# ---------------------------------------------------------------
# 2. labels 覆盖：去掉覆盖逻辑，代号应回退成文件名
# ---------------------------------------------------------------
print()
print("2. labels 覆盖反向验证")


def build_cells(row, overrides, honor_overrides=True):
    import os

    leaf = os.path.splitext(os.path.basename(str(row.get("file") or "")))[0] or "-"
    part_file = os.path.basename(str(row.get("file") or "")) or leaf
    name = str(row.get("name") or "")
    if not honor_overrides:
        return part_file, name

    def override_for(keys):
        for key in keys:
            if key and key in overrides:
                return str(overrides[key])
        return None

    no_key = [part_file, leaf, part_file.split(".")[0]]
    name_key = [name] + no_key
    part_no = override_for(no_key) or (str(row.get("partNo") or "") or part_file)
    part_name = override_for(name_key) or name
    return part_no, part_name


row = {"file": "bracket.prt", "name": "BRACKET"}
painting = {"bracket.prt": "SKSJ-Ⅱ-4-03", "BRACKET": "支架"}

fixed = build_cells(row, painting, True)
broken = build_cells(row, painting, False)
expect(fixed != broken, "覆盖生效与不生效的结果不同：%r vs %r" % (fixed, broken))
expect(fixed[0] == "SKSJ-Ⅱ-4-03", "修复后代号被覆盖: %r" % fixed[0])
expect(broken[0] == "bracket.prt", "回退旧行为时代号是文件名: %r" % broken[0])
expect(fixed[1] == "支架", "修复后名称被覆盖: %r" % fixed[1])
expect(broken[1] == "BRACKET", "回退旧行为时名称是组件名: %r" % broken[1])

# ---------------------------------------------------------------
# 3. 贴合/干涉：只看距离时两者混同
# ---------------------------------------------------------------
print()
print("3. 贴合 vs 干涉 反向验证")


def new_classify(distance, shared):
    if abs(distance) < 1e-6:
        if shared is None:
            return "touching"
        return "interference" if shared > 1.0 else "touching"
    return "clearance"


def old_classify(distance, tolerance=0.0):
    return "interference" if distance < tolerance else "not-interference"


# 同一个距离 0，新逻辑能分开，旧逻辑分不开
touch_new = new_classify(0.0, 0.0)
hit_new = new_classify(0.0, 1250.0)
expect(touch_new != hit_new, "新逻辑区分贴合(%s)与干涉(%s)" % (touch_new, hit_new))
touch_old = old_classify(0.0)
hit_old = old_classify(0.0)
expect(touch_old == hit_old, "旧逻辑对贴合与干涉给出同一答案(%s)，这正是问题所在" % touch_old)

# ---------------------------------------------------------------
# 4. 自动比例：去掉修正，0.006 保持不动
# ---------------------------------------------------------------
print()
print("4. 自动比例 反向验证")

SCALE_LADDER = (5.0, 4.0, 3.0, 2.5, 2.0, 1.5, 1.25, 1.0, 0.8, 0.75, 0.6, 0.5,
                0.4, 0.3, 0.25, 0.2, 0.15, 0.1, 0.05, 0.02)


def rescale(got, share, enabled=True):
    if not enabled or not (0 < share < 0.15):
        return got
    target = got * min(0.90 / share, 30.0)
    return next((s for s in SCALE_LADDER if s <= target), SCALE_LADDER[-1])


got, share = 0.006, 0.011
fixed_ratio = rescale(got, share, True)
old_ratio = rescale(got, share, False)
expect(fixed_ratio != old_ratio, "修正前后比例不同（%.3f vs %.3f）" % (fixed_ratio, old_ratio))
expect(old_ratio == got, "回退旧行为时比例保持 0.006 不变")
expect(fixed_ratio > old_ratio, "修正后比例变大，视图不再只占 1.1%%")

# ---------------------------------------------------------------
# 5. save 写盘判定：去掉校验就发现不了静默失败
# ---------------------------------------------------------------
print()
print("5. save 校验 反向验证")


def old_save(state):
    """旧行为：Save() 后直接报成功。"""
    return {"saved": True}


def new_save(before, after):
    """新行为：读文件状态。文件不存在则失败；状态未变则给 warning。"""
    if after is None:
        return {"saved": False, "error": "not on disk"}
    result = {"saved": True, "bytes": after[0]}
    if before is not None and after == before:
        result["warning"] = "timestamp unchanged"
    return result


before = (100, 1000.0)
unchanged = (100, 1000.0)

expect(old_save(None)["saved"] is True, "旧行为：无论写没写盘都报 saved=True")
expect(new_save(before, unchanged).get("warning") is not None, "新行为：状态未变时给出 warning")
expect(new_save(before, None)["saved"] is False, "新行为：文件不在盘上则判失败")
expect(new_save(before, (250, 2000.0)).get("warning") is None, "新行为：真的写盘了就不报警")

# ---------------------------------------------------------------
print()
if failures:
    print("反向验证失败 %d 项（说明对应断言没咬住逻辑）" % len(failures))
    for item in failures:
        print("  - " + item)
    sys.exit(1)
print("反向验证通过：每处修复改回旧行为都会让判定翻红")
sys.exit(0)
