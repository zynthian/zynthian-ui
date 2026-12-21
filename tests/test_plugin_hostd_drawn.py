# -*- coding: utf-8 -*-
#
# The engine's side of a panel's drawn view (bars, curves and meters drawn by the Tk panel): which plugins get
# the panel's own screen, the curve plugin-hostd computes for a display (curve_bind once, curve_points each time, bound
# again once after a respawn lost the binding), and a meter asked once per feedback connection. On the fake daemon of
# test_engine_plugin_hostd, with omx-panel's stub answering `describe --layout` from the files written here.
#
# Copyright (C) 2026 Pau Aliagas <linuxnow@gmail.com>
# SPDX-License-Identifier: GPL-2.0-or-later

import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_engine_plugin_hostd import FIXTURES, plugin_hostd_case, ph  # noqa: E402

PANEL_FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "omx_panel")


class drawn_view(plugin_hostd_case):

    def drawn_plugin(self, layout=True, panel=None):
        """urn:test:big (parameters p0..p9) described as a compressor: its description binds threshold to p0 and ratio
        to p1 for a transfer curve, and its layout (omx-comp's) has that curve and the meters."""
        base = os.path.join(self.tmp, "comp")
        shutil.copy(os.path.join(FIXTURES, "big.descriptor.json"), base + ".descriptor.json")
        shutil.copy(os.path.join(FIXTURES, "big.pages4.json"), base + ".pages4.json")
        with open(os.path.join(FIXTURES, "big.describe.json")) as f:
            described = json.load(f)
        with open(os.path.join(PANEL_FIXTURES, "omx-comp.json")) as f:
            comp = json.load(f)
        described["description"].update(family="dynamics", displays=comp["description"]["displays"], roles=[
            {"role": "threshold", "index": 0, "symbol": "p0", "unit": "db"},
            {"role": "ratio", "index": 0, "symbol": "p1", "unit": "ratio"},
            {"role": "attack", "index": 0, "symbol": "p2", "unit": "ms"}])
        with open(base + ".describe.json", "w") as f:
            json.dump(described, f)
        if layout:
            with open(base + ".layout.json", "w") as f:
                json.dump(comp["layout"], f)
        panels = {}
        if panel is not None:  # the document plugin-hostd-probe panel wrote, filed beside the descriptor
            panels["urn:test:big"] = os.path.join(self.tmp, "panels", "comp.json")
            os.makedirs(os.path.dirname(panels["urn:test:big"]), exist_ok=True)
            with open(panels["urn:test:big"], "w") as f:
                json.dump(panel, f)
        self.describes = os.path.join(self.tmp, "omx-panel.log")
        os.environ["OMX_PANEL_STUB_LOG"] = self.describes
        self.addCleanup(os.environ.pop, "OMX_PANEL_STUB_LOG", None)
        fake = self.serve(descriptors={"urn:test:big": base + ".descriptor.json"}, panels=panels)
        return fake, self.add(self.chain(), "PH/Big")

    def describe_lines(self):
        with open(self.describes) as f:
            return [line.split() for line in f if line.startswith("describe")]

    def test_the_plugins_own_panel_is_given_to_describe(self):
        # plugin-hostd files the plugin's own panel (panel_get): its family, roles and displays are the plugin's, and
        # omx-panel lays them out only when describe is given them with --panel
        declared = {"family": "dynamics", "sections": [{"key": "comp", "label": "Comp"}], "controls": [],
                    "roles": [{"role": "threshold", "index": 0, "paramId": 0}],
                    "displays": [{"kind": "transfer_curve", "section": 0, "source": "family"}]}
        self.drawn_plugin(panel={"plugin": {"format": "lv2", "id": "urn:test:big"}, "panel": declared})
        lines = self.describe_lines()
        self.assertTrue(lines, "omx-panel was run")
        for words in lines:
            self.assertIn("--panel", words, f"describe is given the plugin's panel: {' '.join(words)}")
            with open(words[words.index("--panel") + 1]) as f:
                self.assertEqual(json.load(f), declared, "the panel itself, as omx-panel's --panel reads it")

    def gr_bar(self, layout):
        """The meters the gain-reduction bar of a drawn layout reads, by symbol: its ids index the layout's meters."""
        bar = [d for d in layout["displays"] if d["kind"] == "gain_reduction_bar"][0]
        return [layout["meters"][k]["symbol"] if k is not None else None for k in bar["meters"]]

    def test_the_gr_bar_reads_meter_0_of_describes_meters_while_the_panel_carries_none(self):
        declared = {"family": "dynamics", "sections": [{"key": "comp", "label": "Comp"}], "controls": [], "roles": [],
                    "displays": [{"kind": "gain_reduction_bar", "section": 0, "source": "meters", "meterIds": [0, None]}]}
        _, proc = self.drawn_plugin(panel={"plugin": {"format": "lv2", "id": "urn:test:big"}, "panel": declared})
        layout = proc.engine.drawn[0]
        self.assertEqual([m["symbol"] for m in layout["meters"]], ["compGr", "compIn", "compOut", "compKey"])
        self.assertEqual(self.gr_bar(layout), ["compGr", None])

    def test_the_meters_the_panel_reply_carries_are_the_ones_drawn(self):
        # plugin-hostd's panel reply carries the plugin's meters (clap.meters/1) with its displays' meter ids: those
        # are the meters drawn, the GR bar's meter 0 the panel's own first, each with describe's facts of it
        declared = {"family": "dynamics", "sections": [{"key": "comp", "label": "Comp"}], "controls": [], "roles": [],
                    "displays": [{"kind": "gain_reduction_bar", "section": 0, "source": "meters", "meterIds": [0, None]}],
                    "meters": [{"symbol": "compGr", "kind": "gain-reduction"}, {"symbol": "compOut", "kind": "level"}]}
        _, proc = self.drawn_plugin(panel={"plugin": {"format": "lv2", "id": "urn:test:big"}, "panel": declared})
        layout = proc.engine.drawn[0]
        self.assertEqual([m["symbol"] for m in layout["meters"]], ["compGr", "compOut"])
        self.assertEqual(layout["meters"][0]["unit"], "dB", "describe's facts of the meter kept")
        self.assertEqual(self.gr_bar(layout), ["compGr", None])

    def test_a_panel_meter_id_beyond_its_meters_draws_no_bar_meter(self):
        declared = {"family": "dynamics", "sections": [{"key": "comp", "label": "Comp"}], "controls": [], "roles": [],
                    "displays": [{"kind": "gain_reduction_bar", "section": 0, "source": "meters", "meterIds": [3, None]}],
                    "meters": [{"symbol": "compGr", "kind": "gain-reduction"}]}
        with self.assertLogs(level="WARNING") as logs:
            _, proc = self.drawn_plugin(panel={"plugin": {"format": "lv2", "id": "urn:test:big"}, "panel": declared})
        self.assertEqual(self.gr_bar(proc.engine.drawn[0]), [None, None])
        self.assertTrue([m for m in logs.output if "meter 3" in m])

    def coded_panel(self, root=os.path.join(PANEL_FIXTURES, "contract.d")):
        """omx-comp 0.21.1's own panel as plugin-hostd files it from omx-clap-scan 0.35.1, which prints each display's
        kind as its code (omx-clap keeps no panel words): the transfer curve is kind 1 and reads meters 1 and 2,
        the gain-reduction bar is kind 0 and reads meter 0. The codes are read through the panel domain of the contract
        directory `root` (the fixture is omx-panel's contract.d/panel/panel.json, its two display items). Each drawn
        display's meters by symbol."""
        patch = mock.patch.dict(os.environ, {"OMX_CONTRACT_PATH": root})
        patch.start()
        self.addCleanup(patch.stop)
        with open(os.path.join(PANEL_FIXTURES, "omx-comp-0.21.1.panel.json")) as f:
            filed = json.load(f)
        self.assertEqual([d["kind"] for d in filed["panel"]["displays"]], [1, 0], "the fixture is in the scan's shape")
        _, proc = self.drawn_plugin(panel=dict(filed, plugin={"format": "lv2", "id": "urn:test:big"}))
        layout = proc.engine.drawn[0]
        return {d["kind"]: [layout["meters"][k]["symbol"] if k is not None else None for k in d["meters"]]
                for d in layout["displays"]}

    def test_a_panel_that_gives_its_display_kinds_as_codes_gives_each_display_its_meters(self):
        self.assertEqual(self.coded_panel(),
                         {"transfer_curve": ["compIn", "compOut"], "gain_reduction_bar": ["compGr", None]})

    def test_a_display_kinds_code_is_the_one_the_panel_domain_declares(self):
        # the domain decides, not a table of this tree: with the codes of transfer_curve and gain_reduction_bar
        # swapped, kind 1 is the bar's
        root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, root)
        with open(os.path.join(PANEL_FIXTURES, "contract.d", "panel", "panel.json")) as f:
            doc = json.load(f)
        for w in doc["components"]["schemas"]["PANEL_DISPLAY_KINDS"]["oneOf"]:
            w["x-code"] = {0: 1, 1: 0}.get(w["x-code"], w["x-code"])
        os.makedirs(os.path.join(root, "panel"))
        with open(os.path.join(root, "panel", "panel.json"), "w") as f:
            json.dump(doc, f)
        self.assertEqual(self.coded_panel(root),
                         {"transfer_curve": ["compGr", None], "gain_reduction_bar": ["compIn", "compOut"]})

    def refused_panel(self, how):
        os.environ["OMX_PANEL_STUB_PANEL_REFUSED"] = how
        self.addCleanup(os.environ.pop, "OMX_PANEL_STUB_PANEL_REFUSED", None)
        declared = {"family": "dynamics", "sections": [{"key": "comp", "label": "Comp"}], "controls": [], "roles": [],
                    "displays": [{"kind": "transfer_curve", "section": 0, "source": "family"}]}
        with self.assertLogs(level="WARNING") as logs:
            _, proc = self.drawn_plugin(panel={"plugin": {"format": "lv2", "id": "urn:test:big"}, "panel": declared})
            self.pages = proc.engine.pages()
        return proc, logs.output

    def test_a_panel_whose_family_describe_does_not_keep_is_described_without_it(self):
        # eq8's CLAP: describe alone infers family eq and its curve; given eq8's own panel over a scan whose meanings
        # are unknown it keeps family none. The plugin keeps what it had: described again without its panel, said once
        proc, logs = self.refused_panel("none")
        layout = proc.engine.drawn[0]
        self.assertEqual([d["kind"] for d in layout["displays"]], ["transfer_curve", "gain_reduction_bar"],
                         "the layout of the descriptor alone")
        self.assertEqual(os.path.basename(proc.engine.custom_gui_fpath), "zynthian_widget_omx_panel.py")
        self.assertEqual(sum("own panel" in m for m in logs), 1, logs)
        self.assertTrue(self.pages, "the controller pages of the descriptor alone")

    def test_a_panel_describe_refuses_to_lay_out_is_described_without_it(self):
        # omx-panel refusing the panel outright (exit 1, as with a widget the scan does not back)
        proc, logs = self.refused_panel("exit")
        self.assertEqual([d["kind"] for d in proc.engine.drawn[0]["displays"]], ["transfer_curve", "gain_reduction_bar"])
        self.assertTrue(self.pages)
        self.assertTrue([m for m in logs if "own panel" in m], logs)

    def test_a_plugin_with_no_panel_of_its_own_is_described_from_its_descriptor(self):
        self.drawn_plugin()
        self.assertTrue(self.describe_lines())
        self.assertFalse([w for w in self.describe_lines() if "--panel" in w])

    def test_a_panel_document_holding_no_panel_gives_describe_none(self):
        # plugin-hostd-probe panel answers "panel": null for a plugin that declares none (eq8)
        self.drawn_plugin(panel={"plugin": {"format": "lv2", "id": "urn:test:big"}, "panel": None})
        self.assertFalse([w for w in self.describe_lines() if "--panel" in w])

    def test_a_panel_with_a_curve_or_a_meter_gets_its_own_screen(self):
        _, proc = self.drawn_plugin()
        self.assertEqual(os.path.basename(proc.engine.custom_gui_fpath), "zynthian_widget_omx_panel.py")
        self.assertTrue(os.path.exists(proc.engine.custom_gui_fpath))

    # ---- The plugin's custom GUI widgets: tomita's choice (zynthian_engine), the LV2 lookup jalv uses ----

    WIDGET = {'uri': 'urn:test:widget', 'label': "Declared", 'fpath': '/w/zynthian_widget_declared.py',
              'bundle': '/w/', 'api_version': 1, 'help': '/w/help.html', 'user': True}

    def own_prefs(self):
        """The engine preferences in a file of the test's own, for the base engine and for jalv"""
        from zyngine.zynthian_engine_prefs import zynthian_engine_prefs
        prefs = zynthian_engine_prefs(os.path.join(self.tmp, "engine_prefs.json"))
        for name in ("zyngine.zynthian_engine", "zyngine.zynthian_engine_prefs", "zyngine.zynthian_engine_jalv"):
            patcher = mock.patch(f"{name}.engine_prefs", prefs)
            patcher.start()
            self.addCleanup(patcher.stop)
        return prefs

    def declare_widgets(self, *widgets):
        """zyngui:widget UIs declared for every LV2 plugin, by zynthian_lv2's own lookup (replaced for the test)"""
        lv2 = sys.modules["zyngine.zynthian_lv2"]
        lookup = mock.Mock(return_value=list(widgets))
        patcher = mock.patch.object(lv2, "get_plugin_zyngui_widgets", lookup)
        patcher.start()
        self.addCleanup(patcher.stop)
        return lookup

    def shown(self, engine):
        """The module the control screen shows for `engine`: zynthian_gui_control.show_widget's choice"""
        if not engine.get_custom_gui_allow():
            return None
        engine.refresh_custom_gui()
        return engine.custom_gui_fpath

    def test_a_declared_widget_comes_first_and_the_panel_is_the_other_choice(self):
        self.own_prefs()
        self.declare_widgets(self.WIDGET)
        _, proc = self.drawn_plugin()
        engine = proc.engine
        self.assertEqual([w['uri'] for w in engine.get_custom_gui_widgets()], ['urn:test:widget', ph.PANEL_WIDGET_URI])
        self.assertEqual(engine.get_custom_gui_widget(), 'urn:test:widget')
        self.assertEqual(self.shown(engine), '/w/zynthian_widget_declared.py')
        self.assertEqual(engine.custom_gui_help_fpath, '/w/help.html')

    def test_choosing_the_panel_shows_it_and_the_choice_is_the_plugins(self):
        prefs = self.own_prefs()
        self.declare_widgets(self.WIDGET)
        _, proc = self.drawn_plugin()
        engine = proc.engine
        self.assertTrue(engine.set_custom_gui_widget(ph.PANEL_WIDGET_URI))
        self.assertEqual(os.path.basename(self.shown(engine)), "zynthian_widget_omx_panel.py")
        self.assertIsNone(engine.custom_gui_help_fpath)
        self.assertEqual(prefs.get("urn:test:big", "custom_gui_widget"), ph.PANEL_WIDGET_URI,
                         "saved under the plugin's URI, as jalv saves it")
        self.assertFalse(engine.set_custom_gui_widget("urn:test:nowhere"), "a widget the plugin lacks is refused")

    def test_the_custom_gui_switch_off_shows_the_controller_pages(self):
        self.own_prefs()
        self.declare_widgets(self.WIDGET)
        _, proc = self.drawn_plugin()
        engine = proc.engine
        engine.toggle_custom_gui_allow()
        self.assertFalse(engine.get_custom_gui_allow())
        self.assertIsNone(self.shown(engine), "off: no custom screen, as on jalv")
        self.assertTrue(engine.custom_gui_fpath, "the processor options still offer the switch")
        engine.toggle_custom_gui_allow()
        self.assertEqual(self.shown(engine), '/w/zynthian_widget_declared.py')

    def test_jalv_and_ph_show_the_same_declared_widget_and_share_the_choice(self):
        self.own_prefs()
        other = dict(self.WIDGET, uri='urn:test:other', fpath='/w/zynthian_widget_other.py', help=None)
        self.declare_widgets(self.WIDGET, other)
        from zyngine.zynthian_engine_jalv import zynthian_engine_jalv
        jalv = zynthian_engine_jalv.__new__(zynthian_engine_jalv)
        jalv.plugin_url, jalv.plugin_name, jalv.custom_gui_fpath = "urn:test:big", "Big", None
        _, proc = self.drawn_plugin()
        self.assertEqual(self.shown(proc.engine), jalv.get_custom_gui_fpath())
        jalv.set_custom_gui_widget('urn:test:other')
        self.assertEqual(self.shown(proc.engine), '/w/zynthian_widget_other.py', "one preference per plugin")

    def test_a_widget_declared_later_is_found(self):
        self.own_prefs()
        lookup = self.declare_widgets()
        _, proc = self.drawn_plugin()
        engine = proc.engine
        self.assertEqual(os.path.basename(self.shown(engine)), "zynthian_widget_omx_panel.py")
        lookup.return_value = [self.WIDGET]
        lv2 = sys.modules["zyngine.zynthian_lv2"]
        with mock.patch.object(lv2, "lv2_generation", lv2.lv2_generation + 1):
            self.assertEqual(self.shown(engine), '/w/zynthian_widget_declared.py')

    def test_a_broken_widget_lookup_leaves_the_panel(self):
        self.own_prefs()
        lv2 = sys.modules["zyngine.zynthian_lv2"]
        with mock.patch.object(lv2, "get_plugin_zyngui_widgets", side_effect=RuntimeError("broken bundle")):
            with self.assertLogs(level="ERROR"):
                _, proc = self.drawn_plugin()
        self.assertEqual(os.path.basename(proc.engine.custom_gui_fpath), "zynthian_widget_omx_panel.py")

    def test_a_clap_plugin_asks_no_lv2_lookup(self):
        self.own_prefs()
        lookup = self.declare_widgets(self.WIDGET)
        engine = ph.zynthian_engine_plugin_hostd.__new__(ph.zynthian_engine_plugin_hostd)
        engine.plugin_uri, engine.plugin_name, engine.panel_gui_fpath = "clap:test.big", "Big", None
        self.assertEqual(engine.get_custom_gui_widgets(), [])
        lookup.assert_not_called()

    def test_a_panel_with_none_keeps_the_controller_screens(self):
        _, proc = self.drawn_plugin(layout=False)  # the stub's layout for no record has no bar group, display or meter
        self.assertIsNone(proc.engine.custom_gui_fpath)

    def test_an_omx_panel_without_describe_layout_is_said_once(self):
        os.environ["OMX_PANEL_STUB_NO_LAYOUT"] = "1"
        self.addCleanup(os.environ.pop, "OMX_PANEL_STUB_NO_LAYOUT", None)
        with self.assertLogs(level="INFO") as logs:
            _, proc = self.drawn_plugin()
        self.assertIsNone(proc.engine.custom_gui_fpath)
        self.assertEqual(sum("describe --layout" in m for m in logs.output), 1)

    def test_the_curve_is_bound_once_by_its_curve_roles_and_read_each_time(self):
        fake, proc = self.drawn_plugin()
        engine = proc.engine
        fake.params[engine.instance]["p0"] = -18.0
        self.assertEqual(engine.curve(0), [(20.0, -18.0), (20000.0, -18.0)])
        self.assertEqual(engine.curve(0), [(20.0, -18.0), (20000.0, -18.0)])
        binds = [l for l in fake.lines if l.startswith("curve_bind")]
        self.assertEqual(binds, [f"curve_bind {engine.instance} 0 transfer_curve dynamics threshold=p0:db ratio=p1:ratio"],
                         "once, and attack is no curve role")
        self.assertEqual(len([l for l in fake.lines if l.startswith("curve_points")]), 2)

    def test_a_binding_the_daemon_lost_is_made_again_once(self):
        fake, proc = self.drawn_plugin()
        engine = proc.engine
        engine.curve(0)
        fake.forget_curves()
        self.assertEqual(len(engine.curve(0)), 2, "bound again and drawn")
        self.assertEqual(len([l for l in fake.lines if l.startswith("curve_bind")]), 2)

    def test_a_delays_taps_are_read_with_its_points(self):
        # a delay's time_response answers no point but its taps ('stems ...'): curve_drawing hands both to the widget,
        # which gives the taps to the panel; before, they were read past and the delay's frame stayed empty
        root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, root)
        os.makedirs(os.path.join(root, "omx-dsp", "primitives"))
        with open(os.path.join(root, "omx-dsp", "primitives", "curve.json"), "w") as f:
            json.dump({"CURVE_DISPLAYS": {"ids": ["timeResponse"]}, "CURVE_ROLES": {"ids": ["time", "feedback"]},
                       "CURVE_LEGS": {"ids": ["both", "left", "right"]}}, f)
        patch = mock.patch.dict(os.environ, {"OMX_CONTRACT_PATH": root})
        patch.start()
        self.addCleanup(patch.stop)
        fake, proc = self.drawn_plugin()
        engine = proc.engine
        engine.drawn[1].update(family="delay", displays=[{"kind": "time_response", "section": 0, "source": "family"}],
                               roles=[{"role": "time", "index": 0, "symbol": "p0", "unit": "ms"},
                                      {"role": "feedback", "index": 0, "symbol": "p1", "unit": "none"}])
        fake.params[engine.instance]["p0"] = 300.0
        self.assertEqual(engine.curve_drawing(0), ([], [(0.0, 0.0, 1.0, " "), (300.0, -6.02, 0.5, "L")]))
        self.assertEqual(engine.curve(0), [], "and no point")
        self.assertEqual([line for line in fake.lines if line.startswith("curve_bind")],
                         [f"curve_bind {engine.instance} 0 time_response delay time=p0:ms feedback=p1:none"])

    def test_a_display_that_is_no_curve_asks_nothing(self):
        fake, proc = self.drawn_plugin()
        proc.engine.drawn[1]["displays"] = [{"kind": "gain_reduction_bar"}]
        self.assertEqual(proc.engine.curve(0), [])
        self.assertFalse([l for l in fake.lines if l.startswith("curve_")])

    def test_a_meter_is_monitored_once_per_feedback_connection(self):
        fake, proc = self.drawn_plugin()
        engine, fb = proc.engine, ph.daemon.client.feedback
        fb.sock, fb.generation = object(), 7  # a feedback connection, as connect leaves it
        self.addCleanup(setattr, fb, "sock", None)
        fb.values[(engine.instance, "compGr")] = -4.0
        self.assertEqual(engine.meter("compGr"), -4.0)
        self.assertEqual(engine.meter("compGr"), -4.0)
        self.assertEqual(fake.monitors, [(engine.instance, "compGr")])
        fb.generation = 8  # the connection came back: its monitors went with the old one
        engine.meter("compGr")
        self.assertEqual(fake.monitors, [(engine.instance, "compGr")] * 2)

    def test_a_stereo_meter_reads_its_channels_outputs(self):
        # A meter of two channels is two outputs, <symbol>_0 and <symbol>_1 (omx-clap-host's
        # doc/reference.md, Meters; the LV2 face's ports are named the same), and its reading is the louder leg. Asked
        # by its symbol alone, plugin-hostd has no such output and compIn and compOut stood empty.
        fake, proc = self.drawn_plugin()
        engine, fb = proc.engine, ph.daemon.client.feedback
        fb.sock, fb.generation = object(), 7
        self.addCleanup(setattr, fb, "sock", None)
        self.assertIsNone(engine.meter("compIn"), "no reading came yet")
        self.assertEqual(fake.monitors, [(engine.instance, "compIn_0"), (engine.instance, "compIn_1")])
        fb.values[(engine.instance, "compIn_1")] = -9.0
        self.assertEqual(engine.meter("compIn"), -9.0, "one leg read: that leg")
        fb.values[(engine.instance, "compIn_0")] = -2.5
        self.assertEqual(engine.meter("compIn"), -2.5, "the louder leg")
        fb.values[(engine.instance, "compIn")] = 0.0  # what no host publishes for a stereo meter is never read
        self.assertEqual(engine.meter("compIn"), -2.5)
        self.assertEqual(len(fake.monitors), 2, "monitored once per connection")

    def test_a_mono_meter_is_read_by_its_symbol(self):
        fake, proc = self.drawn_plugin()
        engine, fb = proc.engine, ph.daemon.client.feedback
        fb.sock, fb.generation = object(), 7
        self.addCleanup(setattr, fb, "sock", None)
        fb.values[(engine.instance, "compKey")] = -20.0
        self.assertEqual(engine.meter("compKey"), -20.0)
        self.assertEqual(fake.monitors, [(engine.instance, "compKey")])

    def test_no_feedback_connection_asks_no_monitor(self):
        fake, proc = self.drawn_plugin()
        self.assertIsNone(proc.engine.meter("compGr"))
        self.assertEqual(fake.monitors, [])


if __name__ == "__main__":
    unittest.main()
