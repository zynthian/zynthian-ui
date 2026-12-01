# -*- coding: utf-8 -*-
#
# A plugin-hostd panel's description as data (zyngine/zynthian_omx_panel_data.py): which part of the panel a screen
# shows, the curve_bind line plugin-hostd draws a display from, the replies it reads back, the meter's outputs and the
# spectrum's reader. The fixtures are `omx-panel describe --layout` and `omx-panel describe` of omx-plugins' omx-eq8,
# omx-geq and omx-comp descriptors.
#
# Copyright (C) 2026 Pau Aliagas <linuxnow@gmail.com>
# SPDX-License-Identifier: GPL-2.0-or-later

import functools
import importlib
import importlib.util
import json
import os
import shutil
import socket
import tempfile
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
FIXTURES = os.path.join(HERE, "fixtures", "omx_panel")
_spec = importlib.util.spec_from_file_location("omx_panel_data", os.path.join(HERE, "..", "zyngine", "zynthian_omx_panel_data.py"))
view = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(view)


def fixture(name):
    with open(os.path.join(FIXTURES, f"{name}.json")) as f:
        return json.load(f)


def installed_curves(test):
    """The test reads omx-dsp's installed curve.json (omx-dsp-contract): skipped, saying so, where it is not."""
    @functools.wraps(test)
    def run(self):
        if not view.curve_words()[0]:
            self.skipTest("not installed: omx-dsp's curve.json (omx-dsp-contract)")
        return test(self)
    return run


class ScreenPart(unittest.TestCase):

    @installed_curves
    def test_a_band_page_shows_its_section_and_the_curve_above_it(self):
        layout = fixture("omx-eq8")["layout"]
        part, displays = view.screen_part(layout, {"b2_freq", "b2_gain", "b2_q", "b2_on"})
        # omx-panel 0.17 lays the bands out as one matrix section, every band's controls in it
        self.assertEqual([s["key"] for s in part["sections"]], ["bands.band_1"])
        self.assertEqual([d["kind"] for d in part["displays"]], ["eq_response"])
        self.assertEqual(displays, {0: 0})
        # the controls keep their section, renumbered to the part's
        self.assertEqual({c["symbol"]: c["section"] for c in part["controls"] if c["symbol"].startswith("b2_")},
                         {"b2_type": 0, "b2_freq": 0, "b2_gain": 0, "b2_q": 0, "b2_on": 0})
        self.assertTrue(all(0 <= c["section"] < len(part["sections"]) for c in part["controls"]))

    def test_a_graphic_eq_page_shows_the_whole_row_of_bars(self):
        layout = fixture("omx-geq")["layout"]
        part, displays = view.screen_part(layout, {"band05", "band06", "band07", "band08"})
        self.assertEqual([s["key"] for s in part["sections"]], ["geq"])
        self.assertEqual(sum(len(b["controls"]) for b in part["sections"][0]["bars"]), 31)
        self.assertEqual(displays, {})

    @installed_curves
    def test_the_meters_stand_on_every_page(self):
        layout = fixture("omx-comp")["layout"]
        part, _ = view.screen_part(layout, {"duckOn"})
        self.assertEqual([m["symbol"] for m in part["meters"]], [m["symbol"] for m in layout["meters"]])
        self.assertIn("comp", [s["key"] for s in part["sections"]], "the transfer curve's section")

    def test_what_has_a_drawn_view(self):
        for name in ("omx-eq8", "omx-geq", "omx-comp"):
            self.assertTrue(view.drawn_parts(fixture(name)["layout"]), name)
        plain = dict(fixture("omx-geq")["layout"], sections=[{"key": "x", "label": "X"}], displays=[], meters=[])
        self.assertFalse(view.drawn_parts(plain))


class CurveBinding(unittest.TestCase):

    @installed_curves
    def test_a_dynamics_curve_is_bound_by_the_roles_omx_dsp_draws_it_from(self):
        description = fixture("omx-comp")["description"]
        line = view.curve_bind_line(7, 0, description).split()
        self.assertEqual(line[:5], ["curve_bind", "7", "0", "transfer_curve", "dynamics"])
        # the units are the standard ids the description serves (omx-panel 0.17): curve_bind takes :dB, refuses :db
        self.assertEqual(line[5:9], ["threshold=thresholdDb:dB", "ratio=ratio:ratio", "knee=kneeDb:dB",
                                       "makeup=makeupDb:dB"])
        # the roles bound are the ones omx-dsp declares a curve is drawn from (it may declare more in a later release),
        # in the description's order; the envelope's (attack, release) never are
        roles = view.curve_words()[1]
        self.assertEqual([term.split("=")[0] for term in line[5:]], [r["role"] for r in description["roles"] if r["role"] in roles])
        self.assertFalse({"attack", "release"} & {term.split("=")[0] for term in line[5:]})

    @installed_curves
    def test_an_eq_curve_indexes_its_bands(self):
        line = view.curve_bind_line(3, 0, fixture("omx-eq8")["description"]).split()
        self.assertEqual(line[:5], ["curve_bind", "3", "0", "eq_response", "eq"])
        self.assertIn("hpf_freq=hpf_freq:Hz", line)
        self.assertIn("band_freq.0=b1_freq:Hz", line)
        self.assertIn("band_gain.7=b8_gain:dB", line)

    @installed_curves
    def test_shapes_follow_the_role(self):
        d = {"family": "eq", "displays": [{"kind": "eq_response"}],
             "roles": [{"role": "band_type", "index": 0, "symbol": "t", "unit": "none", "shapes": ["bell", "notch"]},
                       {"role": "band_freq", "index": 1, "symbol": "f", "unit": "hz", "shape": "lowshelf"}]}
        self.assertEqual(view.curve_bind_line(1, 0, d),
                         "curve_bind 1 0 eq_response eq band_type.0=t:none@bell|notch band_freq.1=f:hz@lowshelf")

    def test_a_display_that_is_no_curve_binds_nothing(self):
        d = {"family": "dynamics", "displays": [{"kind": "gain_reduction_bar"}], "roles": []}
        self.assertIsNone(view.curve_bind_line(1, 0, d))

    def declaration(self, displays, roles, legs=None):
        """A contract directory holding only omx-dsp's curve.json with these ids; OMX_CONTRACT_PATH names it."""
        root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, root)
        os.makedirs(os.path.join(root, "omx-dsp", "primitives"))
        with open(os.path.join(root, "omx-dsp", "primitives", "curve.json"), "w") as f:
            json.dump({"CURVE_DISPLAYS": {"ids": displays}, "CURVE_ROLES": {"ids": roles},
                       **({} if legs is None else {"CURVE_LEGS": {"ids": legs}})}, f)
        patch = mock.patch.dict(os.environ, {"OMX_CONTRACT_PATH": root + ":/nowhere"})
        patch.start()
        self.addCleanup(patch.stop)
        return root

    @installed_curves
    def test_the_kinds_and_roles_are_the_owners_in_the_wires_spelling(self):
        kinds, roles = view.curve_words()   # the installed omx-dsp-contract
        self.assertIn("eq_response", kinds)
        self.assertIn("transfer_curve", kinds)
        self.assertIn("knee_start", roles)
        self.assertNotIn("kneeStart", roles)

    def test_a_role_the_owner_adds_is_bound_and_one_it_drops_is_not(self):
        self.declaration(["transferCurve", "phaseResponse"], ["threshold", "lookAhead"])
        d = {"family": "dynamics", "displays": [{"kind": "transfer_curve"}, {"kind": "phase_response"}, {"kind": "eq_response"}],
             "roles": [{"role": "threshold", "symbol": "t", "unit": "db"}, {"role": "look_ahead", "symbol": "l", "unit": "ms"},
                       {"role": "ratio", "symbol": "r", "unit": "ratio"}]}
        self.assertEqual(view.curve_bind_line(1, 0, d), "curve_bind 1 0 transfer_curve dynamics threshold=t:db look_ahead=l:ms")
        self.assertTrue(view.curve_bind_line(1, 1, d).startswith("curve_bind 1 1 phase_response "))
        self.assertIsNone(view.curve_bind_line(1, 2, d))

    def test_with_no_declaration_no_display_is_a_curve(self):
        root = self.declaration([], [])
        shutil.rmtree(os.path.join(root, "omx-dsp"))
        with self.assertLogs(level="WARNING") as logs:
            self.assertIsNone(view.curve_bind_line(7, 0, fixture("omx-comp")["description"]))
        self.assertIn("curve.json", logs.output[0])

    def test_the_module_keeps_no_copy_of_the_owners_words(self):
        with open(view.__file__) as f:
            source = f.read()
        for word in ("band_freq", "knee_start", "transfer_curve", "eq_response"):
            self.assertNotIn(f'"{word}"', source)

    def test_the_module_keeps_no_list_of_the_gesture_words(self):
        with open(view.__file__) as f:
            source = f.read()
        for word in ("drag", "second", "reset", "toggle", "paint"):
            self.assertNotIn(f'"{word}"', source)
        self.assertFalse(hasattr(view, "WORDS"))


    def test_the_points_of_a_reply(self):
        """curve_points' reply is '<count> <marks> <x>,<y> ...' (plugin-hostd-protocol's curve-points-reply): the marks
        one word after the count, '-' when none, and a delay's taps after the points ('stems ...'). These are the
        replies the protocol's grammar test holds, and omx-comp's as plugin-hostd 0.22.4 answered it."""
        self.assertEqual(view.curve_points("8 - -80.00,-80.00 -68.57,-68.57 -57.14,-57.14 -45.71,-45.71 -34.29,-34.29 "
                                           "-22.86,-22.86 -11.43,-16.36 0,-13.50"),
                         [(-80.0, -80.0), (-68.57, -68.57), (-57.14, -57.14), (-45.71, -45.71), (-34.29, -34.29),
                          (-22.86, -22.86), (-11.43, -16.36), (0.0, -13.5)])
        self.assertEqual(view.curve_points("3 1000,-6.00,2.00,fbs-fixed 20.00,1.00 40.0,2.00 80.0,0.00"),
                         [(20.0, 1.0), (40.0, 2.0), (80.0, 0.0)], "a mark is no point")
        self.assertEqual(view.curve_points("2 - 0,-80.00 500.0,-80.00 stems 1 0,0.00,1.000,right"),
                         [(0.0, -80.0), (500.0, -80.0)], "the taps after the points are no point")
        self.assertEqual(view.curve_points("0 -"), [])
        for bad in ("", "3 - 1,2 3,4", "2 - 1,2 nan,4", "x - 1,2", "2 1,2 3,4", "1 -"):
            self.assertEqual(view.curve_points(bad), [], bad)

    def test_the_taps_of_a_reply(self):
        """A delay's time_response answers no point but its taps, after the points as 'stems <count> <t>,<dB>,<shade>,<leg>
        ...' (plugin-hostd-protocol's curve-points-reply). Each is a stem the panel draws
        (its view's set_stems): time in ms, level in dB, shade, and its leg's letter, the leg word of omx-dsp's
        CURVE_LEGS, none for a tap on both legs. Before, they were read past and the delay drew an empty frame."""
        self.declaration([], [], legs=["both", "left", "right"])
        self.assertEqual(view.curve_stems("0 - stems 4 0,-4.44,1.000,both 250.0,-7.96,1.000,left 500.0,-13.98,0.538,right "
                                          "750.0,-20.00,0.290,left"),
                         [(0.0, -4.44, 1.0, " "), (250.0, -7.96, 1.0, "L"), (500.0, -13.98, 0.538, "R"),
                          (750.0, -20.0, 0.29, "L")])
        self.assertEqual(view.curve_stems("2 - 0,-80.00 500.0,-80.00 stems 1 0,0.00,1.000,right"),
                         [(0.0, 0.0, 1.0, "R")], "taps after points")
        self.assertIsNone(view.curve_stems("2 - 0,-80.00 500.0,-80.00"), "a reply with no taps has none to set")
        for bad in ("", "0 - stems 2 0,0.00,1.000,both", "0 - stems 1 0,0.00,1.000,middle", "0 - stems 1 0,nan,1.000,both",
                    "0 - stems 1 0,0.00,both", "0 - stems x 0,0.00,1.000,both", "x - stems 1 0,0.00,1.000,both"):
            self.assertIsNone(view.curve_stems(bad), bad)

    def test_a_leg_letter_follows_the_owners_legs(self):
        """The letters come from CURVE_LEGS as omx-dsp declares them, not from a list here: a leg the owner adds is
        lettered, one it drops is refused."""
        self.declaration([], [], legs=["both", "centre"])
        self.assertEqual(view.curve_stems("0 - stems 1 5,0.00,1.000,centre"), [(5.0, 0.0, 1.0, "C")])
        self.assertIsNone(view.curve_stems("0 - stems 1 5,0.00,1.000,left"))

    def test_a_feedback_line(self):
        # the feedback line's word is handed in (the engine gives the protocol client's verb.output_set): the module
        # types none, so a line is read by whatever word the client declares
        self.assertEqual(view.output_set("output_set 2 compGr -3.5", "output_set"), (2, "compGr", -3.5))
        self.assertIsNone(view.output_set("xruns 2", "output_set"))
        self.assertIsNone(view.output_set("output_set 2 compGr x", "output_set"))
        self.assertEqual(view.output_set("renamed 2 compGr -3.5", "renamed"), (2, "compGr", -3.5))
        self.assertIsNone(view.output_set("output_set 2 compGr -3.5", "renamed"))




class Feedback(unittest.TestCase):
    """The engine's feedback reader on a socket: the meters' last values by (instance, symbol)."""

    def test_the_last_value_of_each_output(self):
        import sys
        sys.path.insert(0, HERE)
        from test_engine_plugin_hostd import ph  # noqa: E402 (the engine module under the tests' stand-ins)
        server = socket.socket()
        server.bind(("127.0.0.1", 0))
        server.listen(1)
        fb = ph.plugin_hostd_feedback(server.getsockname()[1])
        fb.connect()
        conn, _ = server.accept()
        conn.sendall(b"output_set 4 compGr -1.5\0xruns 1\0output_set 4 compGr -6.25\0output_set 5 lvl 0.5\0")
        deadline = time.monotonic() + 2
        while len(fb.values) < 2 and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertEqual(fb.values, {(4, "compGr"): -6.25, (5, "lvl"): 0.5})
        self.assertEqual(fb.generation, 1)
        fb.close()
        conn.close()
        server.close()

    def test_no_feedback_port_is_said_and_nothing_else(self):
        import sys
        sys.path.insert(0, HERE)
        from test_engine_plugin_hostd import ph  # noqa: E402
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
        s.close()
        fb = ph.plugin_hostd_feedback(port)
        fb.connect()
        self.assertIsNone(fb.sock)
        self.assertEqual(fb.values, {})


if __name__ == "__main__":
    unittest.main()
