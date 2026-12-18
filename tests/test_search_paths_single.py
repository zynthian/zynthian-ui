# -*- coding: utf-8 -*-
#
# The default plugin search paths are ONE declaration, plugin-hostd-protocol's domain search-paths (CSD-02), and the UI
# keeps none of its own: (a) the CLAP folders the plugin catalogue scans are the declared list (a plugin in
# /usr/local/lib/clap, a folder the old three-folder list also named, and ~/.clap, under the user's home), the system root
# being a scratch directory the declaration is re-rooted under; (b) the LV2 default the cache signature watches, when LV2_PATH
# is unset, is the declared list, multiarch folders included; (c) RATCHET: no module of the UI holds two folders of a
# declared list; the sabotage arm plants one and watches it go red. One list is Zynthian's own and stays: the LV2
# folders the signature watched before (zynthian_lv2.DEFAULT_LV2_PATH), watched only where no declaration is installed,
# so a Zynthian without plugin-hostd-protocol keeps its behaviour; (d) checks that it is used then and only then.
# Without the declaration installed (no plugin-hostd-protocol-contract) the tests that read it skip, saying so.
# Plain `python3 -m unittest`.
#
# Copyright (C) 2026 Pau Aliagas <linuxnow@gmail.com>
# SPDX-License-Identifier: GPL-2.0-or-later

import json
import os
import re
import shutil
import sys
import tempfile
import types
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path[:0] = [HERE, ROOT]

if "zyngine" not in sys.modules:
    _pkg = types.ModuleType("zyngine")
    _pkg.__path__ = [os.path.join(ROOT, "zyngine")]
    sys.modules["zyngine"] = _pkg

from zyngine import zynthian_contract_dir as proto  # noqa: E402
from zyngine import zynthian_plugin_hostd_catalogue as cat  # noqa: E402


def real_domain():
    """The installed domain's document (or the checkout's, by OMX_CONTRACT_PATH): the one declaration."""
    path = proto.domain("search-paths")
    if not path:
        raise unittest.SkipTest("the domain search-paths is in no contract directory: install plugin-hostd-protocol-contract")
    with open(path) as f:
        return json.load(f)


def declared(kind):
    return real_domain()["components"]["schemas"]["SEARCH_PATHS_" + kind.upper()]["x-value"][kind]


def re_rooted(root):
    """A contract directory whose search-paths domain is the real one with every /usr folder moved under root."""
    text = json.dumps(real_domain())
    text = re.sub(r'"(/usr/[^"]*)"', lambda m: json.dumps(root + m.group(1)), text)
    d = os.path.join(root, "contract.d", "search-paths")
    os.makedirs(d)
    with open(os.path.join(d, "search-paths.json"), "w") as f:
        f.write(text)
    return os.path.join(root, "contract.d")


# Zynthian's own list, kept for a Zynthian without the declaration: (file under the tree, the line that holds it)
ZYNTHIAN_DEFAULTS = {os.path.join("zyngine", "zynthian_lv2.py"): "DEFAULT_LV2_PATH = "}


def second_lists(tree, lists, skip=lambda path: False):
    """The python files under tree holding two or more folders of one list (Zynthian's own default line aside)."""
    bad = []
    for base, dirs, files in os.walk(tree):
        dirs[:] = [d for d in dirs if d not in (".git", "__pycache__", "tests", "docs")]
        for name in files:
            path = os.path.join(base, name)
            if not name.endswith(".py") or skip(path):
                continue
            with open(path, encoding="utf-8", errors="ignore") as f:
                text = f.read()
            own = ZYNTHIAN_DEFAULTS.get(os.path.relpath(path, tree))
            if own:
                text = "\n".join(line for line in text.splitlines() if not line.startswith(own))
            if any(len([x for x in folders if x in text]) >= 2 for folders in lists):
                bad.append(path)
    return bad


class SearchPathsSingle(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="zui-search-paths.")
        self.addCleanup(shutil.rmtree, self.root, True)

    def env(self, **extra):
        env = {"OMX_CONTRACT_PATH": re_rooted(self.root), "HOME": os.path.join(self.root, "home")}
        env.update(extra)
        patch = mock.patch.dict(os.environ, env)
        patch.start()
        self.addCleanup(patch.stop)
        os.environ.pop("CLAP_PATH", None)

    def test_clap_dirs_are_the_declared_list(self):
        real = real_domain()  # read before the environment is pointed at the scratch copy
        self.assertTrue(real)
        os.makedirs(os.path.join(self.root, "usr/local/lib/clap"))
        os.makedirs(os.path.join(self.root, "home/.clap"))
        self.env()
        dirs = cat.clap_dirs()
        self.assertIn(os.path.join(self.root, "usr/local/lib/clap"), dirs)
        self.assertEqual(dirs[0], os.path.join(self.root, "home/.clap"), "the user's folder comes first, as declared")

    def test_lv2_default_names_the_multiarch_folders(self):
        self.env()
        folders = proto.default_search_path("lv2")
        self.assertIn(os.path.join(self.root, "usr/lib/aarch64-linux-gnu/lv2"), folders)
        self.assertEqual(folders[0], os.path.join(self.root, "home/.lv2"))

    def test_an_absent_domain_is_refused_by_name(self):
        try:
            from plugin_hostd_protocol import search_paths  # noqa: F401  (the refusal is its client's)
        except ImportError as e:
            self.skipTest(f"no plugin-hostd-protocol client with search_paths here ({e})")
        with mock.patch.dict(os.environ, {"OMX_CONTRACT_PATH": os.path.join(self.root, "nowhere")}):
            with self.assertRaises(Exception) as why:
                proto.default_search_path("lv2")
        self.assertIn("search-paths", str(why.exception))

    def test_ratchet_no_second_list(self):
        lists = [declared("lv2"), declared("clap")]
        lists = [[f for f in l if not f.startswith("~")] for l in lists]
        self.assertEqual(second_lists(ROOT, lists), [])

    def test_ratchet_sabotage_a_planted_list_is_found_and_removed(self):
        lists = [[f for f in declared(k) if not f.startswith("~")] for k in ("lv2", "clap")]
        copy = os.path.join(self.root, "tree")
        os.makedirs(copy)
        self.assertEqual(second_lists(copy, lists), [])
        planted = os.path.join(copy, "planted.py")
        with open(planted, "w") as f:
            f.write("DIRS = [%r, %r]\n" % (lists[1][0], lists[1][1]))
        self.assertEqual(second_lists(copy, lists), [planted])
        os.remove(planted)
        self.assertEqual(second_lists(copy, lists), [])


class WithoutTheDeclaration(unittest.TestCase):
    """(d) Where no declaration is installed, the LV2 signature watches the folders Zynthian always watched, and the
    CLAP catalogue scans CLAP_PATH alone; with one installed, neither is read."""

    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="zui-search-paths.")
        self.addCleanup(shutil.rmtree, self.root, True)

    def watched(self, contract_path):
        from zyngine import zynthian_lv2
        seen = []
        real_stat = os.stat

        def stat(p, *a, **k):
            if sys._getframe(1).f_code.co_name == "get_lv2_signature":  # the signature's own reads, not a reader's
                seen.append(p)
            return real_stat(p, *a, **k)
        env = {"OMX_CONTRACT_PATH": contract_path}
        with mock.patch.dict(os.environ, env), mock.patch.object(zynthian_lv2.os, "stat", stat):
            os.environ.pop("LV2_PATH", None)
            zynthian_lv2.get_lv2_signature()
        return seen[:-1], zynthian_lv2.DEFAULT_LV2_PATH.split(":")

    def test_no_declaration_watches_zynthian_s_own_folders(self):
        seen, own = self.watched(os.path.join(self.root, "nowhere"))
        self.assertEqual(seen, own)

    def test_a_declaration_is_what_is_watched(self):
        real_domain()
        seen, own = self.watched(re_rooted(self.root))
        self.assertTrue(seen)
        self.assertFalse(set(seen) & set(own), "the declared list, re-rooted, and none of Zynthian's own")

    def test_no_declaration_scans_clap_path_alone(self):
        clap = os.path.join(self.root, "clap")
        os.makedirs(clap)
        with mock.patch.dict(os.environ, {"OMX_CONTRACT_PATH": os.path.join(self.root, "nowhere"), "CLAP_PATH": clap}):
            self.assertEqual(cat.clap_dirs(), [clap])


if __name__ == "__main__":
    unittest.main()
