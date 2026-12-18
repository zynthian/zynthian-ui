# -*- coding: utf-8 -*-
#
# Every text of the PH zones fits its zone (owner 2026-12-03, zynthian-ui#219):
# inside the zone and at least 2 px from every other text, at the sizes of Zynthian V4 (480x320, font 14) and
# Zynthian V5 (800x480, font 16), in REAL Tk with the kits' fonts (Audiowide; DejaVu Sans, the Pi's sans-serif). The
# zones:
#   - Dexed's panel (zyngui/zynthian_omx_panel_tk.py): its eleven controls as the Pi's describe gave them, on the
#     widget's canvas as the Pi draws it, 258x288 on V4 with the side controls shown, 480x288 with them hidden, 599x440
#     on V5 (measured on the kit pictures of zynthian-ui#218);
#   - the engine screen (zyngui/zynthian_gui_engine.py): the category list (0.21 of the width), the plugin list (0.5),
#     the card (0.29, the body's height less the cost line) and the cost line (the whole width), the body being the
#     screen less Zynthian's top bar (a tenth of the height on V4, a twelfth on V5), with the Synth menu of the Pi
#     (names and descriptions from its engine list), Dexed highlighted, a chain with one unknown member; and Calf
#     Monosynth's longer description and Hex Forge's 3918 characters on the card.
# Red on the code before section 8 (labels overlapping, tags, categories, the cost line and the card cut).
#
# Needs a display and the kits' fonts (Audiowide and the others are in the tree's fonts/; DejaVu Sans is
# fonts-dejavu-core): without either it skips and says which (measured in another font it would prove nothing). To run
# it: copy fonts/*/*.[ot]tf into a fonts directory, fc-cache -f, and run it under Xvfb.
#
# Copyright (C) 2026 Pau Aliagas <linuxnow@gmail.com>
# SPDX-License-Identifier: GPL-2.0-or-later

import importlib.util
import os
import sys
import tempfile
import types
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path[:0] = [HERE, ROOT]

DISPLAY = os.environ.get("DISPLAY")
KIT_FONTS = ("Audiowide", "DejaVu Sans")


def missing_fonts():
    """The kits' font families fontconfig does not list here (all of them when it cannot be asked)."""
    import subprocess
    try:
        listed = subprocess.run(["fc-list", ":", "family"], capture_output=True, text=True, timeout=30).stdout
    except (OSError, subprocess.SubprocessError):
        return list(KIT_FONTS)
    families = {f.strip() for line in listed.splitlines() for f in line.split(",")}
    return [f for f in KIT_FONTS if f not in families]


MISSING_FONTS = missing_fonts() if DISPLAY else []
NOT_HERE = ("skipping: no display" if not DISPLAY else
            f"skipping: the kits' fonts are not installed ({', '.join(MISSING_FONTS)}): fonts/ and fonts-dejavu-core")
GAP = 2  # px between two texts
KITS = {  # Zynthian V4 and V5: the screen, the UI's font size, the panel's canvas (side controls shown, hidden)
    "V4": dict(W=480, H=320, fs=14, panel=[(258, 288), (480, 288)]),
    "V5": dict(W=800, H=480, fs=16, panel=[(599, 440)]),
}
DEXED = [  # (symbol, label, kind, value text, fraction)
    ("cutoff", "Cutoff", "knob", "1.000", 1.0), ("resonance", "Resonance", "knob", "0.000", 0.0),
    ("output", "Gain", "knob", "1.000", 0.5), ("engine", "Engine", "selector", "MSFA", 0.5),
    ("polyphony", "Num of Voices", "knob", "16", 0.5), ("monophonic", "Poly/Mono", "switch", "off", 0.0),
    ("master_tune", "Master Tune", "knob", "0.000", 0.5), ("algorithm", "Algorithm", "knob", "5", 0.1),
    ("feedback", "Feedback", "knob", "6", 0.8), ("osc_key_sync", "OSC KeySync", "switch", "off", 0.0),
    ("transpose", "Transpose", "knob", "12", 0.5)]
SYNTHS = {  # the Pi's Synth menu (engine_config.json), title -> description
    "Calf Monosynth": "Simple monophonic synthesizer with 2 oscillators, multimode filter and an envelope. Designed to "
                      "maximize flexibility while minimizing the number of controls. Useful for synth basses and leads. ",
    "Dexed": "Full featured emulation of the Yamaha DX-7, the legendary 1980's FM synthesizer. Presets.",
    "Kars": "Simple karplus-strong plucked string synth.",
    "MDA DX10": "Simple FM synthesizer.",
    "MDA JX10": "Polyphonic synthesizer.",
    "MiMi-d": "A polyphonic synth.",
    "Mutated Instruments": "A dual macro-oscillator synth with Braids + Plaits, a modulation matrix and fancy filters. "
                           "Braid & Plaits generate complex timbres difficult to emulate with a classic analog approach.",
    "String machine": "Virtual string machine.",
    "Sunset Circuits": "A synth.",
    "Triceratops": "Polyphonic synthesizer.",
    "Hex Forge": " ".join(["A forge of hexes, every one of them described at length."] * 70),  # 3920 characters
}


def texts_of(canvas):
    """[(text, bbox)] of the canvas's text items that show something."""
    canvas.update_idletasks()
    out = []
    for i in canvas.find_all():
        if canvas.type(i) == "text" and str(canvas.itemcget(i, "text")).strip() and canvas.itemcget(i, "state") != "hidden":
            out.append((canvas.itemcget(i, "text"), tuple(canvas.bbox(i)), tuple(canvas.coords(i))))
    return out


def misfits(items, w, h):
    """The texts outside (0, 0, w, h) and the pairs of texts closer than GAP. Two items drawn at one point on purpose
    (the card's stars over their grey ones) are one text."""
    outside = [t for t, b, _ in items if b[0] < 0 or b[1] < 0 or b[2] > w or b[3] > h]
    close = []
    for k, (ta, a, pa) in enumerate(items):
        for tb, b, pb in items[k + 1:]:
            if pa == pb:
                continue
            if a[0] < b[2] + GAP and b[0] < a[2] + GAP and a[1] < b[3] + GAP and b[1] < a[3] + GAP:
                close.append((ta[:24], tb[:24]))
    return outside, close


@unittest.skipUnless(DISPLAY and not MISSING_FONTS, NOT_HERE)
class Fonts(unittest.TestCase):

    def test_the_kits_fonts_are_the_ones_measured(self):
        import tkinter
        from tkinter import font as tkfont
        root = tkinter.Tk()
        self.addCleanup(root.destroy)
        families = set(tkfont.families(root))
        for family in ("Audiowide", "DejaVu Sans"):
            self.assertIn(family, families, f"{family} is not installed: a fit measured in another font proves nothing")


# ---- Dexed's panel

def panel_view(root, w, h, fs):
    from tests.test_omx_panel_tk import load_panel
    from tests.ui_look_helpers import STOCK, Zctrl
    import tkinter
    module, config, _ = load_panel(dict(STOCK))
    config.font_family, config.font_size = "Audiowide", fs
    layout = {"sections": [{"key": "general", "label": "General"}], "displays": [], "meters": [],
              "controls": [{"symbol": s, "label": label, "section": 0} for s, label, *_ in DEXED]}
    zctrls = {}
    for s, label, kind, *_ in DEXED:
        if kind == "switch":
            zctrls[s] = Zctrl(symbol=s, value=0, value_min=0, value_max=1, ticks=[0, 1], labels=["off", "on"],
                              is_toggle=True)
        elif kind == "selector":
            zctrls[s] = Zctrl(symbol=s, value=1, value_min=0, value_max=2, ticks=[0, 1, 2], labels=["Modern", "MSFA", "OPL"])
        else:
            zctrls[s] = Zctrl(symbol=s, value=0.5, value_min=0.0, value_max=1.0)
    canvas = tkinter.Canvas(root, width=w, height=h, highlightthickness=0, bd=0)
    canvas.pack()
    view = module.TkPanel(canvas, layout, w, h, zctrls)
    for i, (_, _, _, text, f) in enumerate(DEXED):
        view.set_value(i, f, text)
    return view, canvas


@unittest.skipUnless(DISPLAY and not MISSING_FONTS, NOT_HERE)
class DexedPanel(unittest.TestCase):

    def test_every_label_and_value_inside_the_panel_and_apart(self):
        import tkinter
        for kit, k in KITS.items():
            for w, h in k["panel"]:
                with self.subTest(kit=kit, size=f"{w}x{h}"):
                    root = tkinter.Tk()
                    try:
                        _, canvas = panel_view(root, w, h, k["fs"])
                        items = texts_of(canvas)
                        self.assertGreaterEqual(len(items), 2 * len(DEXED), "a label and a value per control")
                        outside, close = misfits(items, w, h)
                        self.assertEqual(outside, [], "texts outside the panel")
                        self.assertEqual(close, [], "texts closer than 2 px")
                    finally:
                        root.destroy()

    def test_the_controls_grow_with_the_room(self):
        # owner 2026-11-28: when there is room the widgets grow, not the empty space around them
        import tkinter
        sizes = {}
        for kit, (w, h) in (("V4", (258, 288)), ("V5", (599, 440))):
            root = tkinter.Tk()
            try:
                view, _ = panel_view(root, w, h, KITS[kit]["fs"])
                sizes[kit] = max(2 * c["centre"][2] for c in view.cells.values() if "centre" in c)
            finally:
                root.destroy()
        self.assertGreater(sizes["V5"], 80, f"a V5 knob {sizes['V5']:.0f} px: the panel spreads instead of growing")


# ---- The engine screen

def stand_in(name, **attrs):
    module = types.ModuleType(name)
    module.__dict__.update(attrs)
    return module


class Selector:
    """zynthian_gui_selector's part the engine screen leans on: fill_list puts list_data's labels in the listbox."""

    def __init__(self, *args):
        pass

    def fill_list(self):
        import tkinter
        self.listbox.delete(0, tkinter.END)
        for row in self.list_data:
            self.listbox.insert(tkinter.END, row[2])


class Base:
    """zynthian_gui_base's part the engine screen's update_layout leans on: nothing (the grid is the screen's own)."""

    def update_layout(self):
        pass


def load_engine(kit):
    import tkinter
    from tests.ui_look_helpers import STOCK, config_under
    import test_engine_plugin_hostd  # noqa: F401  the stand-ins of the native libraries the screen's imports need
    k = KITS[kit]
    values = {x: v for x, v in config_under(dict(STOCK)).items() if x != "said"}
    gui_config = stand_in("zyngui.zynthian_gui_config", layout={"ctrl_order": []}, font_family="Audiowide",
                          font_size=k["fs"], font_listbox=("Audiowide", k["fs"]), screen_width=k["W"],
                          screen_height=k["H"], display_width=k["W"], display_height=k["H"],
                          topbar_height=k["H"] // (12 if k["W"] >= 800 else 10), **values)
    modules = {
        "zyngui": stand_in("zyngui", __path__=[os.path.join(ROOT, "zyngui")], zynthian_gui_config=gui_config),
        "zyngui.zynthian_gui_config": gui_config,
        "zyngui.zynthian_gui_base": stand_in("zyngui.zynthian_gui_base", zynthian_gui_base=Base),
        "zyngui.zynthian_gui_selector": stand_in("zyngui.zynthian_gui_selector", zynthian_gui_selector=Selector),
        "zyngui.zynthian_gui_controller": stand_in("zyngui.zynthian_gui_controller", zynthian_gui_controller=object),
        "zyngine.zynthian_lv2": stand_in("zyngine.zynthian_lv2", engines_by_type={}, engine_type_title={}),
    }
    with mock.patch.dict(sys.modules, modules), \
            mock.patch.object(sys.modules["zyngine"], "zynthian_lv2", modules["zyngine.zynthian_lv2"], create=True):
        spec = importlib.util.spec_from_file_location(f"zynthian_gui_engine_fit_{kit}",
                                                      os.path.join(ROOT, "zyngui", "zynthian_gui_engine.py"))
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    return module, gui_config


class EngineScreen:
    """The engine screen of <kit> on a real Tk root, its zones at the kit's sizes."""

    def __init__(self, kit, root, tmp):
        import plugin_db_stub
        from zyngine import zynthian_plugin_qualification as qual
        from zyngine import zynthian_plugin_hostd_estimate as estimate
        import tkinter
        module, cfg = load_engine(kit)
        k = KITS[kit]
        self.W, self.H = k["W"], k["H"]
        self.body = self.H - cfg.topbar_height
        engines = {f"PH/{n}": {"NAME": n, "TITLE": f"{n} (PH)", "TYPE": "MIDI Synth", "CAT": "Synth", "URL": f"urn:fit:{n}",
                               "DESCR": d, "QUALITY": 5, "COMPLEX": 5, "ENABLED": True, "EDIT": 0,
                               "FORMAT_LINE": "LV2, run by plugin-hostd"} for n, d in SYNTHS.items()}
        commands = plugin_db_stub.commands(tmp, {f"lv2:urn:fit:{n}": "qualified" for n in SYNTHS})
        s = object.__new__(module.zynthian_gui_engine)
        s.chain_manager = mock.MagicMock()
        s.chain_manager.engine_info = engines
        s.chain_manager.filtered_engines_by_cat.side_effect = lambda t, all: {"Synth": dict(engines), "Sampler": {},
                                                                                "Piano": {}, "Organ": {}, "Acoustic": {},
                                                                                "Percussion": {}, "Other": {}}
        s.zyngui = mock.MagicMock()
        s.zyngui.modify_chain_status = {"type": "MIDI Synth"}
        s.zyngui.state_manager.get_jackd_samplerate.return_value = 48000
        s.zyngui.state_manager.get_jackd_blocksize.return_value = 256
        s.qualification = qual.qualification(None, commands.plugin_db, commands.plugin_qualify)
        s.cat_index, s.show_all, s.engine_info_dirty, s.index, s.context_index = 0, False, False, 0, {}
        s.list_order, s.hosted_only, s.bar = "state", False, "warn-on-crashes"
        s.update_list = lambda: None
        s.width, s.height, s.padx, s.pady, s.sidebar_shown = self.W, self.body, (2, 2), (0, 0), True
        s.layout = dict(module.zynthian_gui_engine.layout)
        s.main_frame = tkinter.Frame(root, width=self.W, height=self.body)
        s.main_frame.pack()
        lw2, lw = int(self.W * s.layout["list2_width"]), int(self.W * s.layout["list_width"])
        self.list_w, self.cat_w = lw - 4, lw2 - 4  # less the grid's padx (2, 2)
        s.listbox = tkinter.Listbox(s.main_frame, font=cfg.font_listbox, bd=7, highlightthickness=0, relief="flat")
        s.listbox2 = tkinter.Listbox(s.main_frame, font=cfg.font_listbox, bd=7, highlightthickness=0, relief="flat")
        s.lb2_fg, s.lb2_bg = "#ffffff", "#3a424d"
        s.estimator = estimate.estimator(lambda rate, quantum, refs: EST)
        s.build_estimate_label()
        s.build_info_card()
        s.update_layout()  # the screen's own grid: its three columns at 0.21, 0.5 and 0.29 of the width, as on the Pi
        self.card_w = int(self.W * s.layout["ctrl_width"])
        self.cost_h = s.estimate_label.winfo_reqheight()
        self.card_h = self.body - self.cost_h
        s.info_canvas.configure(width=self.card_w, height=self.card_h)
        root.update()  # mapped: the card is the size the grid gives it, which is what the Pi draws in
        assert (s.info_canvas.winfo_width(), s.info_canvas.winfo_height()) == (self.card_w, self.card_h), \
            f"the grid gave the card {s.info_canvas.winfo_width()}x{s.info_canvas.winfo_height()}, not {self.card_w}x{self.card_h}"
        self.s, self.estimate = s, estimate

    def show(self, name):
        s = self.s
        s.get_engines_by_cat()
        s.fill_list()
        s.index = next(i for i, row in enumerate(s.list_data) if row[0] == f"PH/{name}")
        s.update_info()
        with mock.patch.object(self.estimate, "reason", lambda code: "No plugin with that address"):
            s.set_estimate_text(s.estimator.answer(48000, 256, ["x"]))


EST = {"latency_frames": 0, "cpu_percent": 0.0, "ram_bytes": 33.7e6, "workers": 0, "unknown_count": 1,
       "members": [{"member": 0, "code": 17}]}


def width_of(font_spec, text, root):
    from tkinter import font as tkfont
    return tkfont.Font(root=root, font=font_spec).measure(text)


@unittest.skipUnless(DISPLAY and not MISSING_FONTS, NOT_HERE)
class Engine(unittest.TestCase):

    def screen(self, kit):
        import tkinter
        root = tkinter.Tk()
        self.addCleanup(root.destroy)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        return EngineScreen(kit, root, tmp.name), root

    def test_every_row_and_category_fits_its_list(self):
        for kit in KITS:
            with self.subTest(kit=kit):
                e, root = self.screen(kit)
                e.show("Dexed")
                for box, inner in ((e.s.listbox, e.list_w), (e.s.listbox2, e.cat_w)):
                    room = inner - 2 * 7 - GAP  # the listbox's bd=7 on each side
                    font = box.cget("font")
                    wide = [t for t in box.get(0, "end") if width_of(font, t, root) > room]
                    self.assertEqual(wide, [], f"rows wider than their list ({room} px)")

    def test_the_cost_line_fits_the_screens_width(self):
        for kit in KITS:
            with self.subTest(kit=kit):
                e, root = self.screen(kit)
                e.show("Dexed")
                label = e.s.estimate_label
                text = label.cget("text")
                self.assertTrue(text.startswith("chain"), text)
                self.assertLessEqual(width_of(label.cget("font"), text, root), e.W - 4 - GAP, text)

    def test_the_card_fits_its_zone(self):
        for kit in KITS:
            for name in ("Dexed", "Calf Monosynth", "Hex Forge"):
                with self.subTest(kit=kit, plugin=name):
                    e, root = self.screen(kit)
                    e.show(name)
                    items = texts_of(e.s.info_canvas)
                    outside, close = misfits(items, e.card_w, e.card_h)
                    self.assertEqual(outside, [], f"texts outside the {e.card_w}x{e.card_h} card")
                    self.assertEqual(close, [], "texts closer than 2 px")
                    words = " ".join(" ".join(t for t, _, _ in items).split())  # the lines joined back
                    self.assertIn("qualified", words, "the tag words lead the card")
                    self.assertIn("No plugin with that address", words, "why a member is unknown is on the card")


if __name__ == "__main__":
    unittest.main()
