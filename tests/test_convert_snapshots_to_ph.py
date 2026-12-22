# -*- coding: utf-8 -*-
#
# tools/convert_snapshots_to_ph.py on fixture snapshots, with plugin-db's golden answers for what it reports
# (plugin_db_stub: the two commands are found on PATH, as the tool finds them), and a converted processor loaded by
# the real zynthian_processor into the PH engine against the fake plugin-hostd.
#
# Copyright (C) 2026 Pau Aliagas <linuxnow@gmail.com>
# SPDX-License-Identifier: GPL-2.0-or-later

import io
import os
import sys
import json
import shutil
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
FIXTURES = os.path.join(HERE, "fixtures", "snapshots")
sys.path[:0] = [HERE, os.path.join(ROOT, "tools")]

import convert_snapshots_to_ph as conv  # noqa: E402
import plugin_db_stub  # noqa: E402
import test_engine_plugin_hostd as phtest  # noqa: E402
import fake_plugin_hostd  # noqa: E402


SURGE = "lv2:https://surge-synthesizer.github.io/lv2/surge-xt"
ZAMCOMP_ADDRESS = "lv2:urn:zamaudio:ZamComp"


def load(path):
    with open(path) as f:
        return json.load(f)


def read_bytes(path):
    with open(path, "rb") as f:
        return f.read()


class converter_case(unittest.TestCase):

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = os.path.join(tmp.name, "snapshots")
        shutil.copytree(FIXTURES, self.dir)
        self.config = os.path.join(self.dir, "engine_config.json")

    def run_tool(self, *paths, answers=None, store=None, commands=True):
        """The tool, with plugin-db answering these addresses with these golden cases (an address it is not given is
        an entry its store does not hold). commands=False: neither command is installed."""
        out = io.StringIO()
        bin_dir = os.path.join(os.path.dirname(self.dir), "bin")
        os.makedirs(bin_dir, exist_ok=True)
        if commands:
            self.commands = plugin_db_stub.commands(bin_dir, answers)
        argv = ["--engine-config", self.config] + (["--store", store] if store else []) + list(paths)
        with mock.patch.dict(os.environ, {"PATH": bin_dir + os.pathsep + os.environ.get("PATH", "")}), \
                mock.patch.dict(os.environ, {} if commands else {"PATH": bin_dir}):
            code = conv.main(argv, out=out)
        return code, out.getvalue()

    def test_a_refused_plugin_is_converted_and_reported_in_plugin_dbs_sentences(self):
        code, report = self.run_tool(self.dir, answers={ZAMCOMP_ADDRESS: "refused", SURGE: "isolated-only"})
        new = load(os.path.join(self.dir, "one-jv-one-zy.ph.zss"))
        self.assertEqual(new["chains"]["1"]["slots"], [{"1": "ZY"}, {"2": "PH/ZamComp"}], "nothing is left on jalv")
        said = conv.tiers.answer_text(plugin_db_stub.expect("refused"))
        self.assertIn("converted  processor 2 JV/ZamComp -> PH/ZamComp (urn:zamaudio:ZamComp)\n"
                      f"  not loaded processor 2 PH/ZamComp: {said}\n", report)
        self.assertIn("3 snapshots read, 2 written; 2 processors converted, 4 left as they are; "
                      "1 converted processor not loaded (listed above)", report)
        # one that runs alone is loaded: converted, and nothing more is said of it
        self.assertIn("converted  processor 4 JV/Surge XT -> PH/Surge XT", report)
        self.assertNotIn("not loaded processor 4", report)

    def test_a_plugin_whose_files_are_gone_is_reported_too_and_the_named_store_is_the_one_asked(self):
        store = os.path.join(self.dir, "store")
        code, report = self.run_tool(os.path.join(self.dir, "one-jv-one-zy.zss"), answers={ZAMCOMP_ADDRESS: "absent"},
                                     store=store)
        said = conv.tiers.answer_text(plugin_db_stub.expect("absent"))
        self.assertIn(f"  not loaded processor 2 PH/ZamComp: {said}\n", report)
        self.assertEqual(self.commands.calls()[0][:5], ["--store", store, "query", "--json", ZAMCOMP_ADDRESS])

    def test_a_plugin_the_store_does_not_hold_is_converted_and_nothing_is_said_of_it(self):
        code, report = self.run_tool(os.path.join(self.dir, "one-jv-one-zy.zss"))
        self.assertEqual(self.commands.calls()[0][:4], ["--system", "query", "--json", ZAMCOMP_ADDRESS], "it was asked")
        self.assertNotIn("not loaded processor", report)
        self.assertIn("0 converted processors not loaded", report)

    def test_without_the_commands_the_snapshots_are_converted_and_the_report_says_plugin_db_is_not_asked(self):
        code, report = self.run_tool(self.dir, commands=False)
        self.assertEqual(code, 0)
        self.assertTrue(os.path.exists(os.path.join(self.dir, "one-jv-one-zy.ph.zss")))
        self.assertEqual(report.count("plugin-db is not asked: "), 1, "said once, not per plugin")
        self.assertIn("2 processors converted", report)

    def test_the_jalv_plugin_becomes_a_ph_one_and_the_rest_stays(self):
        src = os.path.join(self.dir, "one-jv-one-zy.zss")
        before = read_bytes(src)
        code, report = self.run_tool(src)
        self.assertEqual(code, 0)
        self.assertEqual(read_bytes(src), before, "the original is never touched")
        old, new = load(src), load(os.path.join(self.dir, "one-jv-one-zy.ph.zss"))
        self.assertEqual(new["chains"]["1"]["slots"], [{"1": "ZY"}, {"2": "PH/ZamComp"}])
        for zs3 in ("zs3-0", "zs3-1"):
            was, now = old["zs3"][zs3]["processors"]["2"], new["zs3"][zs3]["processors"]["2"]
            self.assertEqual(now["controllers"], was["controllers"], f"{zs3}: the same values and MIDI learn")
            self.assertEqual(now["preset_info"], ["urn:zamaudio:ZamComp#preset002", None, "Gentle", "factory"])
            self.assertEqual(now["bank_info"], ["factory", None, "Factory", None])
        self.assertEqual(new["zs3"]["zs3-0"]["processors"]["1"], old["zs3"]["zs3-0"]["processors"]["1"])
        # Everything that is not a JV processor is the same document
        for key in ("schema_version", "last_snapshot_fpath", "gui", "zynseq", "last_zs3_id"):
            self.assertEqual(new[key], old[key])
        self.assertEqual(new["zs3"]["zs3-0"]["chains"], old["zs3"]["zs3-0"]["chains"])
        self.assertIn("converted  processor 2 JV/ZamComp -> PH/ZamComp (urn:zamaudio:ZamComp)", report)
        self.assertIn("left       processor 1: ZY is not a jalv plugin", report)
        self.assertIn("1 snapshots read, 1 written; 1 processors converted, 1 left as they are", report)

    def test_a_preset_saved_under_jalv_goes_to_the_user_bank(self):
        user = "file:///zynthian/zynthian-my-data/presets/lv2/ZamComp.presets.lv2/Mine.ttl"
        state = conv.ph_processor_state({"preset_info": [user, None, "Mine", None], "bank_info": ["x", None, "x", None]})
        self.assertEqual((state["preset_info"], state["bank_info"]), ([user, None, "Mine", "user"], ["user", None, "User", None]))
        self.assertIsNone(conv.ph_processor_state({"preset_info": None})["preset_info"])

    def test_a_directory_and_every_reason_to_stay(self):
        code, report = self.run_tool(self.dir)
        new = load(os.path.join(self.dir, "mixed", "live-set.ph.zss"))
        self.assertEqual(new["chains"]["1"]["slots"], [{"3": "JV/Arpeggiator"}, {"4": "PH/Surge XT"}, {"5": "JV/Gone"}])
        self.assertEqual(new["chains"]["2"]["slots"], [{"6": "MD"}], "a MOD-UI chain keeps its engine")
        self.assertIsNone(new["zs3"]["zs3-0"]["processors"]["4"]["preset_info"], "no preset is made up")
        self.assertEqual(new["zs3"]["zs3-0"]["processors"]["3"]["controllers"], {"rate": {"value": 8}})
        self.assertFalse(os.path.exists(os.path.join(self.dir, "mixed", "old-schema.ph.zss")))
        for line in ("left       processor 3: JV/Arpeggiator is a MIDI Tool: plugin-hostd hosts instruments and effects",
                     "left       processor 5: JV/Gone is not in the engine config, so its plugin URL is unknown",
                     "left       processor 6: MD is not a jalv plugin",
                     "left       schema 4 is not 5: load and save it once in Zynthian, then convert",
                     "3 snapshots read, 2 written; 2 processors converted, 4 left as they are"):
            self.assertIn(line, report)

    def test_nothing_is_overwritten(self):
        target = os.path.join(self.dir, "one-jv-one-zy.ph.zss")
        with open(target, "w") as f:
            f.write("mine")
        code, report = self.run_tool(os.path.join(self.dir, "one-jv-one-zy.zss"))
        self.assertEqual(read_bytes(target).decode(), "mine")
        self.assertIn("exists, left as it is (nothing is overwritten)", report)
        self.assertIn("left       processor 2 JV/ZamComp: would become PH/ZamComp", report)
        self.assertIn("0 written", report)

    def test_a_second_run_reads_no_result_as_a_snapshot(self):
        self.run_tool(self.dir)
        code, report = self.run_tool(self.dir)
        self.assertNotIn(".ph.ph.zss", report)
        self.assertIn("3 snapshots read, 0 written", report)

    def test_a_snapshot_with_no_jalv_plugin_writes_nothing(self):
        path = os.path.join(self.dir, "plain.zss")
        with open(path, "w") as f:
            json.dump({"schema_version": 5, "chains": {"1": {"slots": [{"1": "ZY"}]}}, "zs3": {}}, f)
        code, report = self.run_tool(path)
        self.assertFalse(os.path.exists(os.path.join(self.dir, "plain.ph.zss")))
        self.assertIn("plain.zss: left as it is", report)

    def test_an_unreadable_engine_config_stops_before_any_file(self):
        self.config = os.path.join(self.dir, "absent.json")
        code, report = self.run_tool(self.dir)
        self.assertEqual(code, 2)
        self.assertFalse(os.path.exists(os.path.join(self.dir, "one-jv-one-zy.ph.zss")))


ZAMCOMP = {"params": {"threshold": ("dB", "linear", -60.0, 0.0, 0.0), "ratio": ("-", "linear", 1.0, 20.0, 2.0),
                      "attack": ("ms", "linear", 0.1, 100.0, 10.0)},
           "info": True, "presets": [("urn:zamaudio:ZamComp#preset002", "Gentle", {"ratio": 3.0, "attack": 5.0})]}
# Its LV2 ports, as the lilv stand-in gives them when the daemon has no descriptor
ZAMCOMP_PORTS = [{"symbol": s, "name": s.title(), "range": {"min": lo, "max": hi}, "value": d, "is_integer": False,
                  "is_toggled": False} for s, (_, _, lo, hi, d) in ZAMCOMP["params"].items()]


class converted_snapshot_loads(phtest.plugin_hostd_case):
    """The job: a converted snapshot's processor, loaded the way the state manager loads it, plays the
    plugin with the preset and the values the jalv one had."""

    def test_the_converted_processor_gets_its_preset_and_values_from_plugin_hostd(self):
        lv2 = sys.modules["zyngine.zynthian_lv2"]
        ports = lv2.get_plugin_ports
        for patcher in (mock.patch.dict(fake_plugin_hostd.PLUGINS, {"urn:zamaudio:ZamComp": ZAMCOMP}),
                        mock.patch.object(lv2, "get_plugin_ports", lambda uri: ZAMCOMP_PORTS
                                          if uri == "urn:zamaudio:ZamComp" else ports(uri))):
            patcher.start()
            self.addCleanup(patcher.stop)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        src = os.path.join(tmp.name, "one.zss")
        shutil.copy(os.path.join(FIXTURES, "one-jv-one-zy.zss"), src)
        conv.main(["--engine-config", os.path.join(FIXTURES, "engine_config.json"), src], out=io.StringIO())
        snapshot = load(os.path.join(tmp.name, "one.ph.zss"))
        code = snapshot["chains"]["1"]["slots"][1]["2"]
        state = snapshot["zs3"]["zs3-0"]["processors"]["2"]

        phtest.cat.add_catalogue(self.info, clap=[], binary=phtest.FAKE)  # no PH/ZamComp without its jalv entry
        self.assertNotIn(code, self.info)
        self.info["JV/ZamComp"] = phtest.lv2_info("ZamComp", "urn:zamaudio:ZamComp")
        phtest.cat.add_catalogue(self.info, clap=[], binary=phtest.FAKE)

        fake = self.serve()
        proc = self.add(self.chain(), code)
        proc.set_state(state)
        self.assertIn(phtest.add_line("urn:zamaudio:ZamComp", 1000), fake.lines)
        self.assertIn("preset_load 1000 urn:zamaudio:ZamComp#preset002", fake.lines)
        self.assertEqual(fake.params[1000], {"threshold": -18.5, "ratio": 4.0, "attack": 10.0},
                         "the saved values win over the preset's, as they did under jalv")


if __name__ == "__main__":
    unittest.main()
