# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Pau Aliagas <linuxnow@gmail.com>
"""A plugin's address clap:<path>#<id> (and key urn:clap:<id>) is plugin-hostd-protocol's grammar, formatted and read
by its codec only (plugin_hostd_protocol.clap_address and its readers, re-exported by zyngine's
zynthian_plugin_hostd_protocol). The protocol's identity ratchet runs over this whole tree, tests and tools included,
with no allow-list: pkg-config's identityratchet of plugin-hostd-protocol, or IDENTITY_RATCHET; none is a failure by name.

Before the codec, the catalogue named a CLAP plugin "clap:<path as it is>#<id>": a .clap with a space in its name was
a quoted or split word on the daemon's line, and a '%' in it an escape the daemon decoded (contract audit CSD-04).
Without plugin-hostd-protocol's client (and its -devel package for the ratchet) the tests skip, saying so; the
client's absence itself is tests/test_openmixer_imports_optional.py's."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)

from zyngine import zynthian_plugin_hostd_catalogue as cat  # noqa: E402
from zyngine import zynthian_plugin_hostd_protocol as proto  # noqa: E402
from zyngine import zynthian_plugin_qualification as qual  # noqa: E402
from test_engine_plugin_hostd import clap_plugin, clap_scan  # noqa: E402


def ratchet():
    env = os.environ.get("IDENTITY_RATCHET")
    if env:
        return env
    try:
        return subprocess.run(["pkg-config", "--variable=identityratchet", "plugin-hostd-protocol"], capture_output=True,
                              text=True).stdout.strip()
    except FileNotFoundError:
        return ""


class IdentityRatchet(unittest.TestCase):
    def setUp(self):
        self.tool = ratchet()
        if not (self.tool and os.path.isfile(self.tool)):
            self.skipTest("no identity ratchet (%r): install plugin-hostd-protocol-devel >= 0.23.0 or set IDENTITY_RATCHET"
                          % self.tool)

    def test_the_ratchet_refuses_each_planted_rule(self):
        r = subprocess.run([sys.executable, self.tool, "--self-test"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_a_hand_built_address_in_a_copy_of_the_catalogue_is_refused(self):
        work = tempfile.mkdtemp()
        try:
            src = open(os.path.join(ROOT, "zyngine", "zynthian_plugin_hostd_catalogue.py")).read()
            plant = src.replace("zynthian_plugin_hostd_protocol.clap_address(plugin['path'], plugin['id'])",
                                "f\"cl" "ap:{plugin['path']}#{plugin['id']}\"")
            self.assertNotEqual(plant, src)
            with open(os.path.join(work, "catalogue.py"), "w") as f:
                f.write(plant)
            r = subprocess.run([sys.executable, self.tool, work], capture_output=True, text=True)
            self.assertEqual(r.returncode, 1, r.stdout)
            self.assertRegex(r.stdout, r"catalogue\.py:\d+: template: ")
        finally:
            shutil.rmtree(work)

    def test_no_line_of_this_tree_builds_or_reads_an_address_by_hand(self):
        r = subprocess.run([sys.executable, self.tool, ROOT], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


class TheCodecsAddress(unittest.TestCase):
    def setUp(self):
        if proto.MISSING:
            self.skipTest(proto.MISSING)

    def test_the_catalogue_names_a_spaced_clap_by_its_encoded_address(self):
        path = "/usr/lib/clap/Surge XT 100%.clap"
        scan = clap_scan((path, clap_plugin("org.surge-synth-team.surge-xt", "Surge XT", ("instrument", "synthesizer"))))
        engines = {}
        cat.add_catalogue(engines, clap=cat.scanned_plugins(scan), binary=sys.executable)  # an installed one
        address = proto.clap_address(path, "org.surge-synth-team.surge-xt")
        self.assertEqual(address, "clap:/usr/lib/clap/Surge%20XT%20100%25.clap#org.surge-synth-team.surge-xt")
        self.assertIn("PH/" + address, engines, "the entry is keyed by the codec's address: %s" % sorted(engines))
        self.assertEqual(proto.clap_address_parts(address), (path, "org.surge-synth-team.surge-xt"))

    def test_plugin_db_names_the_plugin_of_an_address_by_its_id(self):
        self.assertEqual(qual.address(proto.clap_address("/opt/#1/x y.clap", "org.example.x")), "clap:org.example.x")
        self.assertEqual(qual.address("http://lv2plug.in/plugins/eg-amp"), "lv2:http://lv2plug.in/plugins/eg-amp")


if __name__ == "__main__":
    unittest.main()
