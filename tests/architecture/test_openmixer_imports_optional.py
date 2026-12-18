# -*- coding: utf-8 -*-
#
# Every OpenMixer package is optional: a Zynthian that never installed one still imports and runs. An OpenMixer module
# is one whose top-level name starts with one of OPENMIXER (omx-contract's, omx-panel's and omx-dsp's readers, the
# plugin-hostd client and protocol, plugin-db and plugin-qualification). The names are not listed by hand: they are
# read from the code. Two checks:
#  - written: in Zynthian's own code (not its tests or tools), each import of an OpenMixer module is either inside a
#    function (it runs when that function is asked for it) or in a try whose handler takes ImportError;
#  - run: in a fresh interpreter where every OpenMixer module the code names cannot be imported, whether this machine
#    has it or not, `zyngine` and every module that names one import.
#
# Copyright (C) 2026 Pau Aliagas <linuxnow@gmail.com>
# SPDX-License-Identifier: GPL-2.0-or-later

import ast
import json
import os
import subprocess
import sys

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OPENMIXER = ("omx", "plugin_hostd", "plugin_db", "plugin_qualification")
SKIP = {"tests", "tools", "docs", ".git", ".github", ".forgejo", "zyncoder", "venv"}
CATCHES = {"ImportError", "ModuleNotFoundError", "Exception", "BaseException"}


def sources():
    """Zynthian's own Python files, as paths relative to the repo."""
    for top, dirs, files in os.walk(REPO):
        rel = os.path.relpath(top, REPO)
        dirs[:] = sorted(d for d in dirs if not (rel == "." and d in SKIP) and not d.startswith("."))
        for name in sorted(files):
            if name.endswith(".py"):
                yield os.path.normpath(os.path.join(rel, name))


def openmixer(name):
    """The top-level name if this module is an OpenMixer one, else None."""
    top = (name or "").split(".")[0]
    return top if top.startswith(OPENMIXER) else None


def imports(path):
    """(top-level OpenMixer name, line, guarded) for each import of one in the file; guarded: inside a function, or in a
    try whose handler takes ImportError."""
    with open(os.path.join(REPO, path), encoding="utf-8-sig") as f:
        tree = ast.parse(f.read(), path)
    found = []

    def catches(handler):
        names = handler.type.elts if isinstance(handler.type, ast.Tuple) else [handler.type]
        return handler.type is None or any(isinstance(n, ast.Name) and n.id in CATCHES or
                                           isinstance(n, ast.Attribute) and n.attr in CATCHES for n in names)

    def walk(node, guarded):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            guarded = True
        if isinstance(node, ast.Try) and any(catches(h) for h in node.handlers):
            for child in node.body:
                walk(child, True)
            for child in node.handlers + node.orelse + node.finalbody:
                walk(child, guarded)
            return
        if isinstance(node, ast.Import):
            found.extend((openmixer(a.name), node.lineno, guarded) for a in node.names if openmixer(a.name))
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and openmixer(node.module):
            found.append((openmixer(node.module), node.lineno, guarded))
        for child in ast.iter_child_nodes(node):
            walk(child, guarded)

    walk(tree, False)
    return found


SCAN = {path: imports(path) for path in sources()}
SCAN = {path: found for path, found in SCAN.items() if found}
NAMES = sorted({name for found in SCAN.values() for name, _, _ in found})


def test_the_scan_sees_the_openmixer_imports():
    assert "zyngine/zynthian_engine_plugin_hostd.py" in SCAN, "the PH engine imports OpenMixer modules: the scan must see it"
    assert "plugin_hostd_protocol" in NAMES


def test_every_openmixer_import_is_guarded():
    bare = [f"{path}:{line} imports {name} unguarded" for path, found in SCAN.items() for name, line, guarded in found
            if not guarded]
    assert bare == [], "an OpenMixer import outside a function and outside try/except ImportError:\n" + "\n".join(bare)


PRELUDE = f"""
import sys
sys.path.insert(0, {REPO!r})
BLOCKED = {tuple(NAMES)!r}


class Absent:
    def find_spec(self, name, path=None, target=None):
        if name.split(".")[0] in BLOCKED:
            raise ModuleNotFoundError(f"No module named {{name!r}}", name=name)
        return None


sys.meta_path.insert(0, Absent())
import tests.bootstrap  # noqa
import importlib
import json
"""


def test_zynthian_imports_with_every_openmixer_module_absent():
    modules = ["zyngine"] + sorted(path[:-3].replace(os.sep, ".").removesuffix(".__init__") for path in SCAN)
    code = PRELUDE + f"""
failed = {{}}
for m in {modules!r}:
    try:
        importlib.import_module(m)
    except Exception as e:
        failed[m] = f"{{type(e).__name__}}: {{e}}"
print(json.dumps({{"failed": failed, "loaded": [m for m in BLOCKED if m in sys.modules]}}))
"""
    proc = subprocess.run([sys.executable, "-c", code], cwd=REPO, env=dict(os.environ, PYTHONWARNINGS="ignore"),
                          capture_output=True, text=True, timeout=120)
    assert proc.returncode == 0, proc.stderr[-2000:]
    out = json.loads(proc.stdout.strip().splitlines()[-1])
    assert out["failed"] == {}, "these do not import without the OpenMixer packages"
    assert out["loaded"] == [], "nothing blocked was imported"
