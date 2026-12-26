# -*- coding: utf-8 -*-
"""dsh-nx → gb-drawing-kit 绘图桥。

把 dsh-nx 从 NX 导出的 STEP 交给 kit（OCP HLR + GB 画布 + gb_audit 审图）出图。
NX 自己只负责几何（STEP），视图/图框/剖面线/标注/审图全交给 kit —— 这是实机
验证（2026-12-14）确认的路线 C：NX 内部出图 --strict 13/13 FAIL，kit 链路 13/13
PASS（ERROR=0）。

调用约定
--------
本模块在 **dsh-nx 的 Python（NX 的 journal 解释器）** 里被 import，而 kit 的
OCP 依赖装在一个独立的 venv 里（系统 Python 3.14 装不上 cadquery-ocp）。
所以这里只做三件事：

  1. `discover()`   — 找 kit 目录 + 能 import OCP 的 python（探测，不硬编码）
  2. `render()`     — 用那个 python 跑 `kit_render.py`（一份一次性脚本），
                      由它完成 HLR + GB 画图 + 审图
  3. 把结果 dict 整理成 nx_drawing 的返回结构

**规则**（选几个视图、第一角对齐、间距、剖切、图幅/比例）不在 kit 里 —— kit 只给
画布和审图，它没有「最少视图」「视图间距 ≥10% 幅宽」「尺寸走廊 20 mm」这些规则。
规则来自 `kit_rules.py`（从 nxworker.py 抽出），由本模块在调用 kit 之前执行并把
结论作为参数传给 `kit_render.py`。
"""
from __future__ import annotations

import glob
import json
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
KIT_RENDER = os.path.join(HERE, "kit_render.py")

_PY_CACHE = []
_KIT_CACHE = []


# ---------------------------------------------------------------- discovery ----

def default_kit_roots():
    """Where gb-drawing-kit is normally installed (skill dir, or next to the plugin)."""
    roots = []
    env = os.environ.get("GB_DRAWING_KIT_HOME") or os.environ.get("DSH_GB_KIT")
    if env:
        roots.append(env)
    home = os.path.expanduser("~")
    roots.append(os.path.join(home, ".dsh", "skills", "gb-drawing-kit"))
    roots.append(os.path.join(home, ".dsh", "skills", "gb-drawing-kit", "scripts"))
    return roots


def find_kit(explicit=None):
    """Return the kit scripts dir (contains step_read_part.py), or None."""
    if _KIT_CACHE:
        return _KIT_CACHE[0]
    for candidate in ([explicit] if explicit else []) + default_kit_roots():
        if not candidate:
            continue
        root = os.path.abspath(candidate)
        for probe in (root, os.path.join(root, "scripts")):
            if os.path.isfile(os.path.join(probe, "step_read_part.py")):
                _KIT_CACHE.append(probe)
                return probe
    return None


def _has_ocp(exe):
    """True when this interpreter can import OCP (cadquery-ocp)."""
    try:
        probe = subprocess.run([exe, "-c", "import OCP; print(1)"],
                               stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=60)
        return probe.returncode == 0
    except Exception:
        return False


def default_python_candidates():
    """Interpreters that might carry cadquery-ocp — probed, never assumed."""
    out = []
    env = os.environ.get("GB_DRAWING_KIT_PYTHON") or os.environ.get("DSH_GB_KIT_PYTHON")
    if env:
        out.append(env)
    home = os.path.expanduser("~")
    # sibling venvs of a kit test folder (the common setup: <kit_test>/venv)
    out.append(os.path.join(home, ".dsh", "skills", "gb-drawing-kit", "venv",
                            "Scripts", "python.exe"))
    out.append(os.path.join(home, ".dsh", "skills", "gb-drawing-kit", ".venv",
                            "Scripts", "python.exe"))
    # DSH bundled runtimes
    try:
        out.extend(sorted(glob.glob(os.path.join(
            home, ".dsh", "dsh-runtimes", "*", "dependencies", "python", "python.exe"))))
    except Exception:
        pass
    # a venv next to wherever the plugin lives (dsh-nx ships next to nx-draft's venv)
    for probe in (os.path.join(os.path.dirname(HERE), ".venv", "Scripts", "python.exe"),
                  os.path.join(os.path.dirname(os.path.dirname(HERE)), ".venv", "Scripts",
                               "python.exe")):
        out.append(probe)
    # venvs of a kit test folder somewhere on the drives (E:\...\kit_test\venv was the
    # real setup: the kit skill itself has no venv, the test harness carries the OCP one)
    for root in (os.environ.get("GB_DRAWING_KIT_VENV_ROOTS") or "").split(";") + \
                ["E:\\GRAPH\\nx_work", "D:\\dsh\\work\\nx"]:
        if not root or not os.path.isdir(root):
            continue
        try:
            for child in sorted(os.listdir(root)):
                for sub in ("venv", ".venv"):
                    probe = os.path.join(root, child, sub, "Scripts", "python.exe")
                    if os.path.isfile(probe):
                        out.append(probe)
        except Exception:
            pass
    # plain PATH names
    for name in ("python", "python3"):
        found = shutil.which(name)
        if found:
            out.append(found)
    out.append(sys.executable)
    return out


def find_python(explicit=None):
    """Return an interpreter that can import OCP, or None."""
    if _PY_CACHE:
        return _PY_CACHE[0]
    for candidate in ([explicit] if explicit else []) + default_python_candidates():
        if not candidate or not os.path.exists(candidate):
            continue
        if _has_ocp(candidate):
            _PY_CACHE.append(candidate)
            return candidate
    return None


def available():
    """(kit_ok, python_ok, detail) — what nx_drawing reports about the kit path."""
    kit = find_kit()
    py = find_python()
    detail = {}
    if kit:
        detail["kit"] = kit
    if py:
        detail["python"] = py
    if not kit:
        detail["reason"] = ("gb-drawing-kit not found — install the skill, or set "
                            "GB_DRAWING_KIT_HOME to its directory")
    elif not py:
        detail["reason"] = ("no python with cadquery-ocp found — create a venv and "
                            "`pip install \"cadquery-ocp>=7.7.2,<7.9.4\" ezdxf reportlab "
                            "pymupdf`, or set GB_DRAWING_KIT_PYTHON")
    return bool(kit), bool(py), detail


# ---------------------------------------------------------------- render -------

def build_job(step_path, out_dir, name, rules, meta=None, threads=None, assembly=None):
    """What kit_render.py needs: the step, target paths, and the decisions from kit_rules."""
    out_dir = os.path.abspath(out_dir)
    return {
        "step": os.path.abspath(step_path),
        "out_dir": out_dir,
        "name": name,
        "pdf": os.path.join(out_dir, name + ".pdf"),
        "png": os.path.join(out_dir, name + ".png"),
        "dxf": os.path.join(out_dir, name + ".dxf"),
        "audit_png": os.path.join(out_dir, name + "_audit.png"),
        "rules": rules,
        "meta": meta or {},
        "threads": threads or [],
        "assembly": assembly or {},
    }


def render(step_path, out_dir, name, rules, meta=None, timeout=900, threads=None, assembly=None):
    """Run kit_render.py under the OCP-capable python.  Returns the result dict.

    Raises RuntimeError with a readable message when kit or its python is missing,
    so the caller (nx_drawing) can say why it fell back to the NX path.
    """
    kit_ok, py_ok, detail = available()
    if not kit_ok:
        raise RuntimeError("kit unavailable: %s" % detail.get("reason", "not found"))
    if not py_ok:
        raise RuntimeError("kit python unavailable: %s" % detail.get("reason", "not found"))

    job = build_job(step_path, out_dir, name, rules, meta, threads=threads, assembly=assembly)
    os.makedirs(out_dir, exist_ok=True)
    job_path = os.path.join(out_dir, "_kit_job.json")
    with open(job_path, "w", encoding="utf-8") as handle:
        json.dump(job, handle, ensure_ascii=False, indent=2)

    env = dict(os.environ)
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    env["GB_DRAWING_KIT_SCRIPTS"] = find_kit()
    try:
        proc = subprocess.run(
            [find_python(), KIT_RENDER, job_path],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, timeout=timeout)
    except Exception as error:
        raise RuntimeError("kit render failed to start: %r" % (error,))

    stdout = proc.stdout.decode("utf-8", errors="replace")
    stderr = proc.stderr.decode("utf-8", errors="replace")
    payload = None
    for line in stdout.splitlines():
        if line.startswith("KIT_RESULT "):
            try:
                payload = json.loads(line[len("KIT_RESULT "):])
            except Exception:
                payload = None
    if payload is None:
        raise RuntimeError("kit render produced no result (exit %s)\n%s\n%s"
                           % (proc.returncode, stdout[-2000:], stderr[-2000:]))
    if not payload.get("ok"):
        raise RuntimeError("%s\n%s" % (payload.get("error"), payload.get("trace", "")))
    return payload
