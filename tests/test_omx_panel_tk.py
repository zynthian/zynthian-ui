# -*- coding: utf-8 -*-
#
# A plugin-hostd plugin's panel drawn with Tk and PIL. From the
# recorded `describe --layout` documents of omx-eq8 (a curve and bands), omx-geq (a bar group) and omx-comp (a transfer
# curve and metered levels), zyngui/zynthian_omx_panel_tk.py makes one item set per section, control, bar, curve and
# meter; a value, a curve's points and a meter's reading move items and make no image; pointer, wheel and keys reach the
# controllers through zynthian_panel_gestures; the widget draws only this panel; the curve's axis is the description's
# word, the meter's marker omx-dsp's view law.
#
# The canvas is the recording one of tests/ui_look_helpers.py; the config is zynthian_gui_config's own lines under
# the vintage and the stock presets; PIL is real; the gesture table is the installed omx-panel's.
#
# Copyright (C) 2026 Pau Aliagas <linuxnow@gmail.com>
# SPDX-License-Identifier: GPL-2.0-or-later

import ast
import json
import os
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock

from tests.ui_look_helpers import KNOB, ROOT, STOCK, VINTAGE, Canvas, Zctrl, config_under, load_module

try:
    import PIL  # noqa: F401
except ImportError:
    PIL = None

PANEL = os.path.join(ROOT, "zyngui", "zynthian_omx_panel_tk.py")
TK = os.path.join(ROOT, "zyngui", "zynthian_gui_controller_tk.py")
WIDGET = os.path.join(ROOT, "zyngui", "zynthian_widget_omx_panel.py")
METER = os.path.join(ROOT, "zyngine", "zynthian_meter_view.py")
FIXTURES = os.path.join(ROOT, "tests", "fixtures", "omx_panel")


def recorded(name):
    with open(os.path.join(FIXTURES, name + ".json")) as f:
        return json.load(f)["layout"]


class TkCanvas(Canvas):
    """The recording canvas with the items the panel draws, and every call that could make an image counted."""

    def __init__(self, parent=None, **kw):
        super().__init__(parent, **kw)
        self.moves = 0

    def create_line(self, *xy, **kw): return self._item("line", *xy, **kw)
    def create_oval(self, *xy, **kw): return self._item("oval", *xy, **kw)

    def coords(self, item, *xy):
        self.moves += 1
        super().coords(item, *xy)

    def tag_lower(self, item, below=None):
        for i in self._ids(item):
            self.order.remove(i)
            self.order.insert(0, i)


def load_panel(environ):
    """zyngui/zynthian_omx_panel_tk.py under the config of <environ>, the controller's Tk module beside it, and the real
    gesture, meter-view and panel-data modules. Returns (module, config, the PIL images made)."""
    values = config_under(environ)
    config = types.ModuleType("zyngui.zynthian_gui_config")
    config.__dict__.update({k: v for k, v in values.items() if k != "said"}, font_family="sans", font_size=12,
                           color_ctrl_tx=values.get("color_tx"))
    gui = types.ModuleType("zyngui")
    gui.__path__ = [os.path.join(ROOT, "zyngui")]
    gui.zynthian_gui_config = config
    images = []  # every PIL image made into a Tk photo
    modules = {"zyngui": gui, "zyngui.zynthian_gui_config": config}
    with mock.patch.dict(sys.modules, modules):
        tk_look = load_module("zyngui.zynthian_gui_controller_tk", TK)
        sys.modules["zyngui.zynthian_gui_controller_tk"] = gui.zynthian_gui_controller_tk = tk_look
        module = load_module("zynthian_omx_panel_tk_under_test", PANEL)
    module.__dict__["tk_look"] = tk_look
    module.TkPanel.photo_of = lambda self, image: images.append(image) or ("photo", len(images))
    return module, config, images


def zctrls_of(layout):
    """A controller per control of the layout, keyed by its layout symbol: a switch for a switch, a knob otherwise."""
    out = {}
    for c in layout["controls"]:
        if c.get("widget") == "switch":
            out[str(c["symbol"])] = Zctrl(symbol=str(c["symbol"]), value=0, value_min=0, value_max=1, ticks=[0, 1],
                                          labels=["off", "on"], is_toggle=True)
        else:
            out[str(c["symbol"])] = Zctrl(symbol=str(c["symbol"]), value=0.0, value_min=-12.0, value_max=12.0,
                                          value_default=0.0)
    return out


def installed_table():
    """omx-panel's declaration as installed here, or the file ZYNTHIAN_TEST_OMX_GESTURES names; None without either
    (tests/test_panel_gestures.py reads it so)."""
    from zyngine import zynthian_panel_gestures as pg
    try:
        return os.environ.get("ZYNTHIAN_TEST_OMX_GESTURES") or pg.table_path()
    except (OSError, pg.GestureTableAbsent):
        return None


class Gestures:
    """The table's path: omx-panel's own, as every gesture test reads it."""
    path = installed_table()


@unittest.skipUnless(PIL, "no PIL")
@unittest.skipUnless(Gestures.path, "not installed: omx-panel's schema/gestures.json (omx-panel; or name it with ZYNTHIAN_TEST_OMX_GESTURES)")
class TkPanelCase(unittest.TestCase):
    environ = dict(VINTAGE, ZYNTHIAN_UI_LOOK="vintage", **KNOB)
    W, H = 800, 400

    def setUp(self):
        self.module, self.config, self.images = load_panel(self.environ)

    def panel(self, name, keys=None):
        from zyngine import zynthian_omx_panel_data as panel_data
        layout = recorded(name)
        zctrls = zctrls_of(layout)
        part, display_map = panel_data.screen_part(layout, set(keys or zctrls))
        canvas = TkCanvas()
        view = self.module.TkPanel(canvas, part, self.W, self.H, zctrls)
        return view, canvas, zctrls, display_map


class Structure(TkPanelCase):

    def test_eq8_a_curve_on_top_and_a_cell_per_control_of_its_sections(self):
        view, c, zctrls, displays = self.panel("omx-eq8")
        self.assertEqual(sorted(view.curves), [0], "the eq_response display")
        self.assertEqual(view.curves[0]["axis"], self.module.AXIS_LOG_FREQUENCY, "the description's axis word, read")
        self.assertEqual(self.module.axes()[self.module.AXIS_LOG_FREQUENCY], recorded("omx-eq8")["displays"][0]["axis"])
        self.assertEqual(len(view.cells), len(view.symbols), "one cell per control of the part")
        kinds = {cell["kind"] for cell in view.cells.values()}
        self.assertEqual(kinds, {"knob", "switch"})
        heads = [o["text"] for o in c.of("text") if o.get("anchor") == "n"]
        self.assertEqual(heads[:3], ["HPF", "Band 1", "Band 2"], "the matrix's heads name its columns")
        hpf, b1 = view.cells[view.symbols.index("hpf_freq")]["box"], view.cells[view.symbols.index("b1_freq")]["box"]
        self.assertEqual(hpf.y, b1.y, "a row of the matrix is one parameter across the bands")
        self.assertLess(hpf.x, b1.x)
        curve_top = view.curves[0]["box"].y + view.curves[0]["box"].h
        self.assertTrue(all(cell["box"].y >= curve_top for cell in view.cells.values()), "the curve is above the controls")

    def test_a_matrixs_heads_never_overlap_on_a_small_screen(self):
        """At 480x320 omx-eq8's ten band columns are about 22 px wide: the heads were drawn at the 7 px floor whatever
        they measured, and "HPF", "Band 1", "Band 2" ran into each other. A head is measured (here a character is 0.75
        of the font's height, about what Zynthian's font is); one that does not fit drops the words its neighbours
        share ("Band 1" -> "1"), and the font is the largest at which every head fits its column."""
        self.module.TkPanel.measure = lambda view, text, px: len(text) * 0.75 * px
        self.addCleanup(delattr, self.module.TkPanel, "measure")
        self.W, self.H = 250, 200
        view, c, zctrls, _ = self.panel("omx-eq8")
        heads = sorted((o for o in c.of("text") if o.get("anchor") == "n" and o.get("fill") == self.config.color_tx),
                       key=lambda o: o["coords"][0])
        self.assertEqual(len(heads), 10)
        spans = [(o["coords"][0] - len(o["text"]) * 0.75 * -o["font"][1] / 2,
                  o["coords"][0] + len(o["text"]) * 0.75 * -o["font"][1] / 2) for o in heads]
        for (a, b), (l, r), o in zip(spans, spans[1:], heads):
            self.assertLessEqual(b, l, f"{o['text']!r} runs into the next head: {spans}")
        self.assertEqual([o["text"] for o in heads][:3], ["HPF", "1", "2"], "the shared word goes, the band's number stays")

    def test_a_matrixs_heads_keep_their_words_where_they_fit(self):
        self.module.TkPanel.measure = lambda view, text, px: len(text) * 0.6 * px
        self.addCleanup(delattr, self.module.TkPanel, "measure")
        view, c, zctrls, _ = self.panel("omx-eq8")  # 800 px wide: every head fits whole
        heads = [o["text"] for o in c.of("text") if o.get("anchor") == "n" and o.get("fill") == self.config.color_tx]
        self.assertEqual(heads[:3], ["HPF", "Band 1", "Band 2"])

    def test_geq_a_bar_per_band_and_no_knob(self):
        view, c, zctrls, _ = self.panel("omx-geq")
        self.assertEqual(sorted({cell["kind"] for cell in view.cells.values()}), ["bar"])
        self.assertEqual(len(view.cells), 31)
        self.assertEqual(len(view.bar_groups), 2, "the layout's two bar groups")
        self.assertEqual(self.images, [], "a bar is two rectangles: no image")

    def test_comp_a_linear_transfer_curve_and_a_meter_column(self):
        view, c, zctrls, _ = self.panel("omx-comp")
        self.assertEqual({d["axis"] for d in view.curves.values()}, {self.module.AXIS_LINEAR})
        self.assertEqual(view.meters, [m["symbol"] for m in recorded("omx-comp")["meters"]])
        self.assertEqual(sorted(view.meter_parts), list(range(len(view.meters))), "one meter part per meter")

    def test_a_knob_face_per_size_not_per_knob(self):
        view, c, zctrls, _ = self.panel("omx-comp")
        knobs = [cell for cell in view.cells.values() if cell["kind"] == "knob"]
        self.assertGreater(len(knobs), 3)
        sizes = {int(2 * cell["centre"][2]) for cell in knobs}
        built = [k for k in self.module.tk_look.BUILDS if k[0] == "knob"]
        self.assertEqual(len(built), len(sizes), "the face is built once per size, from the controller's cache")

    def test_a_display_with_no_axis_word_is_refused_by_name(self):
        layout = recorded("omx-eq8")
        layout["displays"] = [dict(layout["displays"][0], axis=None)]
        from zyngine import zynthian_omx_panel_data as panel_data
        part, _ = panel_data.screen_part(layout, set(zctrls_of(layout)))
        with self.assertLogs(level="WARNING") as said:
            view = self.module.TkPanel(TkCanvas(), part, self.W, self.H, zctrls_of(layout))
        self.assertTrue(view.curves[0].get("refused"))
        self.assertIn("none of linear, log-frequency, time", "\n".join(said.output))
        view.set_curve(0, [(20.0, 0.0), (20000.0, 3.0)])  # nothing to draw on: no inference from the kind


class ValuesMoveItems(TkPanelCase):

    def test_a_value_moves_the_pointer_and_makes_no_image(self):
        view, c, zctrls, _ = self.panel("omx-comp")
        i = next(i for i, cell in view.cells.items() if cell["kind"] == "knob" and "value" in cell)
        before = list(self.images)
        pointer = view.cells[i]["pointer"]
        view.set_value(i, 0.0, "-12 dB")
        at0 = c.items[pointer]["coords"]
        view.set_value(i, 1.0, "+12 dB")
        at1 = c.items[pointer]["coords"]
        self.assertNotEqual(at0, at1)
        self.assertEqual(self.images, before, "a value makes no image")
        self.assertEqual(c.items[view.cells[i]["value"]]["text"], "+12 dB")

    def test_a_switch_moves_its_thumb(self):
        view, c, zctrls, _ = self.panel("omx-eq8")
        i = next(i for i, cell in view.cells.items() if cell["kind"] == "switch")
        thumb = view.cells[i]["thumb"]
        view.set_value(i, 0.0, "off")
        off = c.items[thumb]["coords"]
        view.set_value(i, 1.0, "on")
        self.assertGreater(c.items[thumb]["coords"][0], off[0], "on is to the right")
        self.assertEqual(c.items[view.cells[i]["track"][0]]["fill"], self.config.color_on)

    def test_a_bar_fills_to_its_fraction(self):
        view, c, zctrls, _ = self.panel("omx-geq")
        cell = view.cells[0]
        view.set_value(0, 0.75, "+6 dB")
        x0, y0, x1, y1 = c.items[cell["fill"]]["coords"]
        b = cell["box"]
        self.assertAlmostEqual(y0, b.y + b.h * 0.25)
        self.assertAlmostEqual(y1, b.y + b.h * 0.5, msg="a gain of -12..+12 dB fills from its 0 dB, the middle")
        view.set_value(0, 0.25, "-6 dB")
        x0, y0, x1, y1 = c.items[cell["fill"]]["coords"]
        self.assertAlmostEqual((y0, y1), (b.y + b.h * 0.5, b.y + b.h * 0.75), msg="a cut fills down from 0 dB")

    def test_the_curves_points_on_the_log_axis(self):
        view, c, zctrls, _ = self.panel("omx-eq8")
        built = list(self.images)
        points = [(20.0, 0.0), (200.0, 0.0), (2000.0, 9.0), (20000.0, 0.0)]
        view.set_curve(0, points)
        xy = c.items[view.curves[0]["line"]]["coords"]
        inner = view.curves[0]["inner"]
        xs = xy[0::2]
        self.assertAlmostEqual(xs[0], inner.x)
        self.assertAlmostEqual(xs[-1], inner.x + inner.w)
        self.assertAlmostEqual(xs[1] - xs[0], xs[2] - xs[1], msg="a decade is the same width: the log axis")
        ys = xy[1::2]
        self.assertAlmostEqual(ys[0], inner.y + inner.h / 2, msg="0 dB at the middle: dB symmetric about 0")
        self.assertLess(ys[2], ys[0], "+9 dB above it")
        self.assertEqual(self.images, built, "points move one polyline")

    def test_a_linear_curve_has_its_unity_line(self):
        view, c, zctrls, _ = self.panel("omx-comp")
        k = next(iter(view.curves))
        view.set_curve(k, [(-60.0, -60.0), (-20.0, -20.0), (0.0, -10.0)])
        xy = c.items[view.curves[k]["line"]]["coords"]
        inner = view.curves[k]["inner"]
        self.assertAlmostEqual(xy[0], inner.x)
        self.assertAlmostEqual(xy[1], inner.y + inner.h, msg="-60 in, -60 out: the corner")
        guide = c.items[view.curves[k]["guide"]]["coords"]
        self.assertEqual(guide, (inner.x, inner.y + inner.h, inner.x + inner.w, inner.y))

    def test_a_spectrum_frame_moves_bars_under_the_curve(self):
        view, c, zctrls, _ = self.panel("omx-eq8")
        view.set_curve(0, [(20.0, 0.0), (20000.0, 0.0)])
        built = list(self.images)
        window = (-90.0, 0.0, 10.0)
        self.assertTrue(view.set_spectrum(0, None, "post", False, window), "a log-frequency display takes a spectrum")
        hz = [31.5, 63.0, 125.0, 250.0, 500.0, 1000.0, 2000.0, 4000.0, 8000.0, 16000.0]
        frame = {"hz": hz, "post": ([-30.0] * 10, [-20.0] * 10), "pre": None, "diff": None}
        self.assertTrue(view.set_spectrum(0, frame, "post", False, window))
        bars = view.curves[0]["spectrum"]
        self.assertEqual(len(bars), 10)
        inner = view.curves[0]["inner"]
        top = c.items[bars[5]]["coords"][3]
        self.assertAlmostEqual(top, inner.y + inner.h - (60.0 / 90.0) * inner.h, msg="-30 dB in a -90..0 window")
        self.assertEqual(self.images, built, "a frame makes no image")

    HZ = [31.5, 63.0, 125.0, 250.0, 500.0, 1000.0, 2000.0, 4000.0, 8000.0, 16000.0]

    def spectrum(self, frame, mode, delta, deadband=None):
        view, c, zctrls, _ = self.panel("omx-eq8")
        view.set_curve(0, [(20.0, 0.0), (20000.0, 0.0)])
        if deadband is not None:
            patch = mock.patch.object(self.module.panel_data, "rta_deadband", lambda root=None: deadband, create=True)
            patch.start()
            self.addCleanup(patch.stop)
        self.assertTrue(view.set_spectrum(0, frame, mode, delta, (-90.0, 0.0, 10.0)))
        return view, c

    def test_both_fills_the_output_and_draws_the_input_as_a_line_over_it(self):
        """both: the output filled, the input a line over it, where the fill rises above the line the EQ boosts. Before,
        both drew the output alone, the same as post."""
        frame = {"hz": self.HZ, "post": ([-30.0] * 10, [-20.0] * 10), "pre": ([-60.0] * 5 + [-20.0] * 5, [-50.0] * 10),
                 "diff": None}
        view, c = self.spectrum(frame, "both", False)
        curve, inner = view.curves[0], view.curves[0]["inner"]
        line = c.items[curve["spectrum_line"]]
        self.assertEqual(line["state"], "normal")
        ys = line["coords"][1::2]
        self.assertEqual(len(ys), 10, "a point per band")
        self.assertAlmostEqual(ys[0], inner.y + inner.h - (30.0 / 90.0) * inner.h, msg="-60 dB in a -90..0 window")
        self.assertAlmostEqual(ys[9], inner.y + inner.h - (70.0 / 90.0) * inner.h)
        self.assertAlmostEqual(c.items[curve["spectrum"][0]]["coords"][3], inner.y + inner.h - (60.0 / 90.0) * inner.h,
                               msg="the output stays the fill")
        view.set_spectrum(0, frame, "post", False, (-90.0, 0.0, 10.0))
        self.assertEqual(c.items[curve["spectrum_line"]]["state"], "hidden", "post draws no input line")

    def test_delta_colours_a_boost_and_a_cut_apart_outside_omx_dsps_deadband(self):
        """delta: the output less the input about the middle, a boost in one colour, a cut in another, a gap within
        omx-dsp's deadband (RTA_DELTA_DEADBAND_DB) in neither. Before, every bar was the post fill's colour."""
        frame = {"hz": self.HZ, "post": ([-30.0] * 10, [-20.0] * 10), "pre": ([-30.0] * 10, [-20.0] * 10),
                 "diff": [6.0, 6.0, 0.5, -0.5, -6.0, -6.0, 0.0, 3.0, -3.0, 0.0]}
        view, c = self.spectrum(frame, "both", True, deadband=1.0)
        fills = [c.items[b]["fill"] for b in view.curves[0]["spectrum"]]
        boost, cut, flat = self.config.color_hl, self.config.color_info, self.config.color_off
        self.assertEqual(fills, [boost, boost, flat, flat, cut, cut, flat, boost, cut, flat])
        self.assertNotEqual(boost, cut)

    def shown(self, c, items):
        return [c.items[i]["state"] for i in items]

    def test_line_joins_the_band_levels_hides_the_bars_and_bars_come_back(self):
        frame = {"hz": self.HZ, "post": ([-30.0] * 5 + [-60.0] * 5, [-20.0] * 10), "pre": None, "diff": None}
        view, c = self.spectrum(frame, "post", False)
        curve, inner = view.curves[0], view.curves[0]["inner"]
        self.assertEqual(set(self.shown(c, curve["spectrum"])), {"normal"}, "bars by default")
        self.assertEqual(set(self.shown(c, curve["spectrum_trace"])), {"hidden"})
        view.set_spectrum_draw("line")
        view.set_spectrum(0, frame, "post", False, (-90.0, 0.0, 10.0))
        self.assertEqual(set(self.shown(c, curve["spectrum"])), {"hidden"}, "no bar in the line style")
        segments = curve["spectrum_trace"]
        self.assertEqual(len(segments), 9, "a segment between each two bands")
        self.assertEqual(set(self.shown(c, segments)), {"normal"})
        first, last = c.items[segments[0]]["coords"], c.items[segments[-1]]["coords"]
        self.assertAlmostEqual(first[1], inner.y + inner.h - (60.0 / 90.0) * inner.h, msg="-30 dB at the first band")
        self.assertAlmostEqual(last[3], inner.y + inner.h - (30.0 / 90.0) * inner.h, msg="-60 dB at the last band")
        self.assertEqual(first[2:4], tuple(c.items[segments[1]]["coords"][0:2]), "the segments join")
        self.assertEqual({c.items[s]["fill"] for s in segments}, {self.config.color_tx_off}, "the text grey")
        self.assertNotEqual(self.config.color_tx_off, c.items[curve["line"]]["fill"], "apart from the curve's colour")
        view.set_spectrum_draw("bars")
        view.set_spectrum(0, frame, "post", False, (-90.0, 0.0, 10.0))
        self.assertEqual(set(self.shown(c, curve["spectrum"])), {"normal"}, "and back")
        self.assertEqual(set(self.shown(c, segments)), {"hidden"})
        with self.assertRaises(ValueError):
            view.set_spectrum_draw("dots")

    def test_delta_as_a_line_runs_about_the_middle_flat_in_the_deadband(self):
        frame = {"hz": self.HZ, "post": ([-30.0] * 10, [-20.0] * 10), "pre": ([-30.0] * 10, [-20.0] * 10),
                 "diff": [6.0, 6.0, 0.5, -0.5, -6.0, -6.0, 0.0, 3.0, -3.0, 0.0]}
        view, c = self.spectrum(frame, "both", True, deadband=1.0)
        view.set_spectrum_draw("line")
        view.set_spectrum(0, frame, "both", True, (-90.0, 0.0, 10.0))
        curve, inner = view.curves[0], view.curves[0]["inner"]
        middle = inner.y + inner.h / 2
        ys = [c.items[s]["coords"][1] for s in curve["spectrum_trace"]] + [c.items[curve["spectrum_trace"][-1]]["coords"][3]]
        self.assertLess(ys[0], middle, "a boost above the middle")
        self.assertGreater(ys[4], middle, "a cut below")
        self.assertEqual([ys[2], ys[3], ys[6], ys[9]], [middle] * 4, "flat within the deadband")
        boost, cut = self.config.color_hl, self.config.color_info
        fills = [c.items[s]["fill"] for s in curve["spectrum_trace"]]
        self.assertEqual((fills[0], fills[4]), (boost, cut), "the bars' colours")

    def test_both_as_a_line_keeps_the_input_as_the_thin_line(self):
        frame = {"hz": self.HZ, "post": ([-30.0] * 10, [-20.0] * 10), "pre": ([-60.0] * 10, [-50.0] * 10), "diff": None}
        view, c = self.spectrum(frame, "both", False)
        view.set_spectrum_draw("line")
        view.set_spectrum(0, frame, "both", False, (-90.0, 0.0, 10.0))
        curve = view.curves[0]
        self.assertEqual(c.items[curve["spectrum_line"]]["state"], "normal", "the input, its own colour")
        self.assertEqual(set(self.shown(c, curve["spectrum_trace"])), {"normal"}, "the output, the line")
        self.assertEqual(set(self.shown(c, curve["spectrum"])), {"hidden"})
        self.assertEqual(c.items[curve["spectrum_line"]].get("dash"), (4, 3), "the input dashed in the line style")
        self.assertFalse(c.items[curve["spectrum_trace"][0]].get("dash"), "the output's trace solid")
        view.set_spectrum_draw("bars")
        view.set_spectrum(0, frame, "both", False, (-90.0, 0.0, 10.0))
        self.assertFalse(c.items[curve["spectrum_line"]].get("dash"), "solid again over the bars")

    def test_a_transfer_curve_takes_no_spectrum(self):
        view, c, zctrls, _ = self.panel("omx-comp")
        self.assertFalse(view.set_spectrum(next(iter(view.curves)), None, "post", False, (-90.0, 0.0, 10.0)))


class Meters(TkPanelCase):

    def test_without_omx_dsps_door_no_meter_is_drawn_and_it_is_said(self):
        with mock.patch.dict(os.environ, {"ZYNTHIAN_OMX_METER_VIEW": "/nonexistent/libomx-dsp-view.so.0"}):
            self.module.meter_view._door.clear()
            self.module._said.clear()
            with self.assertLogs(level="WARNING") as said:
                view, c, _, _ = self.panel("omx-comp")
        self.assertTrue(all("view" not in p and "fill" not in p for p in view.meter_parts.values()), "no raw meter")
        self.assertIn("meters are not drawn", "\n".join(said.output))
        view.set_meter(0, -6.0, 0.05)  # nothing to move, and no error

    def test_with_the_door_the_marker_is_the_view_laws(self):
        door = build_door()
        if door is None:
            self.skipTest("no compiler or no omx-dsp header to build the door from")
        with mock.patch.dict(os.environ, {"ZYNTHIAN_OMX_METER_VIEW": door}):
            self.module.meter_view._door.clear()
            view, c, _, _ = self.panel("omx-comp")
        i = next(i for i, m in enumerate(recorded("omx-comp")["meters"]) if m["symbol"] == "compIn")
        part = view.meter_parts[i]
        b = part["box"]
        view.set_meter(i, 0.0, 0.0)  # a loud reading: the marker takes it at once
        top = c.items[part["marker"]]["coords"][1]
        view.set_meter(i, -60.0, 1.0)  # silence a second later: the fill drops, the marker falls 18 dB of a 66 dB span
        fill_top = c.items[part["fill"]]["coords"][1]
        fell = c.items[part["marker"]]["coords"][1]
        self.assertAlmostEqual(fill_top, b.y + b.h, msg="the fill follows the reading")
        span = 6 - (-60)
        self.assertAlmostEqual((fell - top) / b.h, 18.0 / span, places=6, msg="the fall is omx-dsp's: 18 dB/s")

    def test_a_gain_reduction_meter_hangs_from_the_top(self):
        # METER_DECIMATION keeps a gainReduction's deepest value: 0 dB is no reduction, an empty bar, and the bar grows
        # down from the top as the reduction deepens (omx-comp's compGr, -60..0 dB). Drawn as a level, 0 dB filled it.
        door = build_door()
        if door is None:
            self.skipTest("no compiler or no omx-dsp header to build the door from")
        with mock.patch.dict(os.environ, {"ZYNTHIAN_OMX_METER_VIEW": door}):
            self.module.meter_view._door.clear()
            view, c, _, _ = self.panel("omx-comp")
        i = next(i for i, m in enumerate(recorded("omx-comp")["meters"]) if m["symbol"] == "compGr")
        part = view.meter_parts[i]
        b = part["box"]
        view.set_meter(i, 0.0, 0.0)
        x0, y0, x1, y1 = c.items[part["fill"]]["coords"]
        self.assertAlmostEqual(y1 - y0, 0.0, msg="no reduction: an empty bar")
        view.set_meter(i, -12.0, 0.0)
        x0, y0, x1, y1 = c.items[part["fill"]]["coords"]
        self.assertAlmostEqual(y0, b.y, msg="the bar hangs from the top")
        self.assertAlmostEqual((y1 - y0) / b.h, 12.0 / 60.0, places=6, msg="12 dB of a 60 dB span")
        self.assertAlmostEqual(c.items[part["marker"]]["coords"][1], y1, msg="the marker takes the deepest at once")


class Input(TkPanelCase):

    def test_a_drag_on_a_knob_moves_its_controller(self):
        view, c, zctrls, _ = self.panel("omx-comp")
        i = next(i for i, cell in view.cells.items() if cell["kind"] == "knob")
        z = zctrls[view.symbols[i]]
        b = view.cells[i]["box"]
        x, y = b.x + b.w / 2, b.y + b.h / 2
        before = z.value
        view.press(x, y, 0.0)
        for k in range(1, 20):
            view.motion(x, y - 4 * k, 10.0 * k)
        view.release(x, y - 80, 300.0)
        self.assertGreater(z.value, before, "dragged up: the value rose, through the gesture table's knob")

    def test_a_second_touch_elsewhere_neither_steals_nor_strands_the_drag(self):
        """The view's press once re-targeted on every press, so a second finger landing on another control
        while one dragged a knob dropped the drag and left the knob owned by a finger that had lifted: every later press
        on it was refused. The second finger is the held knob's, which refuses it; the drag goes on."""
        view, c, zctrls, _ = self.panel("omx-comp")
        knobs = [i for i, cell in view.cells.items() if cell["kind"] == "knob"]
        z, other = zctrls[view.symbols[knobs[0]]], zctrls[view.symbols[knobs[1]]]
        b, o = view.cells[knobs[0]]["box"], view.cells[knobs[1]]["box"]
        x, y = b.x + b.w / 2, b.y + b.h / 2
        before, other_before = z.value, other.value
        view.press(x, y, 0.0, "touch1", "touch")
        for k in range(1, 6):
            view.motion(x, y - 4 * k, 10.0 * k, "touch1")
        view.press(o.x + o.w / 2, o.y + o.h / 2, 60.0, "touch2", "touch")
        mid = z.value
        for k in range(6, 20):
            view.motion(x, y - 4 * k, 10.0 * k, "touch1")
        view.release(o.x + o.w / 2, o.y + o.h / 2, 250.0, "touch2")
        view.release(x, y - 80, 300.0, "touch1")
        self.assertGreater(mid, before, "the drag moved the knob before the second touch")
        self.assertGreater(z.value, mid, "the drag went on after the second touch")
        self.assertEqual(other.value, other_before, "the second touch moved nothing")
        self.assertIsNone(view.pressed, "both fingers lifted: nothing is held")
        again = z.value
        view.press(x, y, 1000.0, "touch3", "touch")
        for k in range(1, 10):
            view.motion(x, y + 4 * k, 1000.0 + 10.0 * k, "touch3")
        view.release(x, y + 40, 1200.0, "touch3")
        self.assertLess(z.value, again, "a later drag on the knob is taken: it was not left owned")

    def test_a_drag_on_a_bar_paints_its_column(self):
        view, c, zctrls, _ = self.panel("omx-geq")
        b = view.cells[0]["box"]
        z = zctrls[view.symbols[0]]
        view.press(b.x + b.w / 2, b.y + b.h * 0.9, 0.0)
        for k in range(1, 10):
            view.motion(b.x + b.w / 2, b.y + b.h * (0.9 - 0.08 * k), 10.0 * k)
        view.release(b.x + b.w / 2, b.y + b.h * 0.2, 200.0)
        self.assertGreater(z.value, 0.0)


class Handles(TkPanelCase):

    def eq8(self):
        from zyngine import zynthian_omx_panel_data as panel_data
        layout = recorded("omx-eq8")
        zctrls = zctrls_of(layout)
        for k in range(1, 9):
            zctrls[f"b{k}_freq"].__dict__.update(value_min=20.0, value_max=20000.0, value=40.0 * 2 ** k)
            zctrls[f"b{k}_q"].__dict__.update(value_min=0.1, value_max=10.0, value=1.0)
        for z in zctrls.values():
            z.value_range = z.value_max - z.value_min
        part, _ = panel_data.screen_part(layout, set(zctrls))
        canvas = TkCanvas()
        view = self.module.TkPanel(canvas, part, self.W, self.H, zctrls)
        view.set_curve(0, [(20.0, 0.0), (20000.0, 0.0)])
        return view, canvas, zctrls

    def test_a_handle_per_band_at_its_frequency_on_the_log_axis(self):
        view, c, zctrls = self.eq8()
        handles = view.curves[0]["handles"]
        self.assertEqual(len(handles), 8, "one per band whose frequency a role binds")
        inner = view.curves[0]["inner"]
        xs = [sum(c.items[h["item"]]["coords"][0::2]) / 2 for h in handles]
        steps = [b - a for a, b in zip(xs, xs[1:])]
        self.assertTrue(all(abs(st - steps[0]) < 1e-6 for st in steps), "an octave apart each: equal steps on a log axis")
        self.assertAlmostEqual(xs[0], inner.x + (np_log(80.0) - np_log(20.0)) / (np_log(20000.0) - np_log(20.0)) * inner.w)

    def test_a_drag_moves_the_bands_frequency_and_the_wheel_its_q(self):
        view, c, zctrls = self.eq8()
        h = view.curves[0]["handles"][3]
        x, y = (sum(c.items[h["item"]]["coords"][0::2]) / 2, sum(c.items[h["item"]]["coords"][1::2]) / 2)
        f0, q0 = zctrls["b4_freq"].value, zctrls["b4_q"].value
        view.press(x, y, 0.0)
        for k in range(1, 15):
            view.motion(x + 5 * k, y, 10.0 * k)
        view.release(x + 70, y, 200.0)
        self.assertGreater(zctrls["b4_freq"].value, f0, "dragged right: a higher frequency, through the handle gesture")
        view.set_curve(0, [(20.0, 0.0), (20000.0, 0.0)])  # the refresh places it again
        x, y = (sum(c.items[h["item"]]["coords"][0::2]) / 2, sum(c.items[h["item"]]["coords"][1::2]) / 2)
        view.step(x, y, 1, 1000.0)
        self.assertNotEqual(zctrls["b4_q"].value, q0, "the wheel is the handle's second: the band's Q")

    def test_a_second_touch_on_the_held_handle_pinches_its_q(self):
        """The view's press once re-targeted on every press, so a second finger never reached the handle the
        first held. Both fingers begin inside the handle's target within the palm guard; the spread triples, so does Q."""
        view, c, zctrls = self.eq8()
        h = view.curves[0]["handles"][3]
        tx, ty, tw, th = h["gesture"].target
        a, b = (tx + tw * 0.2, ty + th / 2), (tx + tw * 0.8, ty + th / 2)
        f0, q0 = zctrls["b4_freq"].value, zctrls["b4_q"].value
        view.press(*a, 0.0, "touch1", "touch")
        view.press(*b, 40.0, "touch2", "touch")
        spread = b[0] - a[0]
        for k in range(1, 11):
            view.motion(b[0] + 2 * spread * k / 10, b[1], 40.0 + 10 * k, "touch2")
        view.release(b[0] + 2 * spread, b[1], 200.0, "touch2")
        view.release(*a, 210.0, "touch1")
        self.assertAlmostEqual(zctrls["b4_q"].value, 3 * q0, places=6, msg="the pinch scales Q by the spread's ratio")
        self.assertEqual(zctrls["b4_freq"].value, f0, "a pinch moves no frequency")
        self.assertIsNone(view.pressed, "both fingers lifted: nothing is held")


def np_log(x):
    import math
    return math.log10(x)


class TheBoundary(unittest.TestCase):

    def imports(self, path):
        tree = ast.parse(open(path).read())
        out = set()
        for n in ast.walk(tree):
            if isinstance(n, ast.ImportFrom):
                out |= {f"{n.module}.{a.name}" for a in n.names}
            elif isinstance(n, ast.Import):
                out |= {a.name for a in n.names}
        return out

    def test_no_marker_is_computed_in_python(self):
        # the fall is the door's; this tree types no rule for it
        for path in (PANEL, METER):
            src = open(path).read()
            self.assertNotIn("elapsed_s +=", src)
            self.assertNotRegex(src, r"peak\s*-\s*\w*fall")

    def test_the_widget_draws_with_tk(self):
        src = open(WIDGET).read()
        self.assertIn("panel_tk.TkPanel(", src)


_built = {}


def build_door():
    """omx-dsp's meter view door: the shipped libomx-dsp-view.so.0 when $ZYNTHIAN_TEST_OMX_METER_VIEW names it, else
    one built here from omx-dsp's installed header, so the adapter is held against the real law; None without either."""
    if "door" in _built:
        return _built["door"]
    shipped = os.environ.get("ZYNTHIAN_TEST_OMX_METER_VIEW", "")
    if os.path.isfile(shipped):
        _built["door"] = shipped
        return shipped
    # OMXDSP_INCLUDE: an include directory holding omx-dsp/ and omx-contract/ (a source tree's), else the installed ones
    include = os.environ.get("OMXDSP_INCLUDE", "/usr/include")
    header = os.path.join(include, "omx-dsp", "mix", "meter_view.h")
    cc = shutil.which("cc") or shutil.which("gcc")
    if not cc or not os.path.isfile(header):
        _built["door"] = None
        return None
    d = tempfile.mkdtemp(prefix="meter-door-")
    src = os.path.join(d, "door.c")
    with open(src, "w") as f:
        f.write("#include <stddef.h>\n#include <omx-dsp/mix/meter_view.h>\n"
                "size_t omxdsp_meter_view_size(void) { return sizeof(struct omx_meter_view); }\n"
                "double omxdsp_meter_view_step(struct omx_meter_view *v, double f, double dt, double fall, double floor)"
                " { return omx_meter_view_step(v, f, dt, fall, floor); }\n"
                "bool omxdsp_meter_view_clip(struct omx_meter_view *v, bool c) { return omx_meter_view_clip(v, c); }\n"
                "void omxdsp_meter_view_clip_clear(struct omx_meter_view *v) { omx_meter_view_clip_clear(v); }\n")
    out = os.path.join(d, "libomx-dsp-view.so.0")
    r = subprocess.run([cc, "-shared", "-fPIC", "-O2", "-I", include, "-o", out, src, "-lm"], capture_output=True, text=True)
    _built["door"] = out if r.returncode == 0 else None
    if r.returncode:
        sys.stderr.write(f"skipping the door: {r.stderr[:400]}\n")
    return _built["door"]


if __name__ == "__main__":
    unittest.main()
