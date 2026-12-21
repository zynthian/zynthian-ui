# -*- coding: utf-8 -*-
# ******************************************************************************
# ZYNTHIAN PROJECT: Zynthian widget for "Dexed", after the panels of Dexed's own GUI
#
# Plugin: <https://github.com/dcoredump/dexed.lv2>
# Declared as a zyngui:widget LV2 UI (see the bundle's manifest.ttl).
#
# One tab per operator (1-6) plus "Main", "Mod" and "MIDI", each drawn like the panels of the native GUI:
# every row of knobs is one control page of the processor (the pages of the customized Dexed.ttl in
# zynthian-data/lv2-custom/dexed.lv2), so the 4 knobs always drive the row marked in the widget.
# The widget keeps no state of its own and never changes the page list: it only finds which page holds
# each control (by symbol) and follows/selects pages in the control view.
#
# Algorithm table: msfa (Google, Apache License 2.0), as used by Dexed.
#
# Copyright (C) 2026 Zynthian
# License: GPL-3.0-or-later
# ******************************************************************************

import math
import time
import tkinter
from tkinter import font as tkfont

from zyngui import zynthian_gui_config
from zyngui import zynthian_widget_base

# --------------------------------------------------------------------------------------
# Palette: dark brown panels, teal accent, as the native GUI
# --------------------------------------------------------------------------------------

BG = "#17130f"
PANEL = "#2b251d"
PANEL_CUR = "#382f24"
ROW_CUR = "#5a4d39"
EDGE = "#0d0a07"
TX = "#d9d0bd"
TX_DIM = "#8f8672"
KNOB = "#14100c"
KNOB_RING = "#4d4538"
ARC = "#2fa898"
ARC_CUR = "#6fecd8"
LED_ON = "#ff4a36"
LED_OFF = "#4e2a24"
GRAPH_BG = "#0b0907"
GRAPH_FILL = "#1b5f57"
GRAPH_LINE = "#3cd0bb"
TAB = "#3a3226"
TAB_CUR = "#2fa898"
TAB_TX_CUR = "#0b0907"

SANS = "DejaVu Sans"
DOUBLE_TAP = 0.35       # Seconds between the taps that reset a control to its default
DRAG_PX = 160           # Vertical drag that covers the whole range of a knob

# --------------------------------------------------------------------------------------
# What is drawn: panels of rows of controls (a row = a control page). Boxes are fractions of the body.
# --------------------------------------------------------------------------------------

LABELS = {
    "osc_mode": "Mode", "osc_freq_coarse": "Coarse", "osc_freq_fine": "Fine", "osc_detune": "Detune",
    "operator_output_level": "Level", "amp_mod_sensitivity": "A Mod Sens", "key_vel_sensitivity": "Key Vel",
    "enable": "Enable",
    "kbd_lev_scl_lft_depth": "L Depth", "kbd_lev_scl_brk_pt": "Breakpoint", "kbd_lev_scl_rht_depth": "R Depth",
    "kbd_lev_scl_lft_curve": "L Curve", "kbd_rate_scaling": "Rate Scaling", "kbd_lev_scl_rht_curve": "R Curve",
    "master_tune": "Tune", "output": "Level", "transpose": "Transpose", "polymono": "Monophonic",
    "cutoff": "Cutoff", "resonance": "Reso", "engine": "Engine", "number_of_voices": "Voices",
    "algorithm_num": "Algorithm", "feedback": "Feedback", "oscillator_sync": "OSC Key Sync",
    "lfo_speed": "Speed", "lfo_delay": "Delay", "lfo_pitch_mod_depth": "PMD", "lfo_amp_mod_depth": "AMD",
    "lfo_waveform": "Wave", "lfo_sync": "LFO Key Sync", "pitch_mod_sensitivity": "P Mod Sens",
    "pitch_bend_range": "Bend Range", "pitch_bend_step": "Bend Step", "mod_wheel_range": "Wheel Range",
    "mod_wheel_assign": "Wheel Assign", "foot_ctrl_range": "Foot Range", "foot_ctrl_assign": "Foot Assign",
    "breath_ctrl_range": "Breath Range", "breath_ctrl_assign": "Breath Assign",
    "aftertouch_range": "AT Range", "aftertouch_assign": "AT Assign",
}
for _i in range(1, 5):
    LABELS[f"eg_level_{_i}"] = f"Level {_i}"
    LABELS[f"eg_rate_{_i}"] = f"Rate {_i}"
    LABELS[f"pitch_eg_level_{_i}"] = f"Level {_i}"
    LABELS[f"pitch_eg_rate_{_i}"] = f"Rate {_i}"


def label_of(symbol):
    """Short label of a control: the symbol without its operator prefix"""
    if symbol in LABELS:
        return LABELS[symbol]
    if symbol.startswith("op") and "_" in symbol:
        return LABELS.get(symbol.split("_", 1)[1])
    return None


def operator_section(n):
    p = f"op{n}_"
    return {
        "title": str(n), "op": n,
        "panels": [
            {"title": "Pitch", "box": (0, 0, .5, .34), "info": "freq",
             "rows": [[p + "osc_mode", p + "osc_freq_coarse", p + "osc_freq_fine", p + "osc_detune"]]},
            {"title": "Level / Sens", "box": (.5, 0, 1, .34),
             "rows": [[p + "operator_output_level", p + "amp_mod_sensitivity", p + "key_vel_sensitivity",
                       p + "enable"]]},
            {"title": "EG", "box": (0, .34, .5, 1), "graph": "eg",
             "graph_args": [p + f"eg_level_{i}" for i in range(1, 5)] + [p + f"eg_rate_{i}" for i in range(1, 5)],
             "rows": [[p + f"eg_level_{i}" for i in range(1, 5)], [p + f"eg_rate_{i}" for i in range(1, 5)]]},
            {"title": "Scaling", "box": (.5, .34, 1, 1), "graph": "scaling",
             "graph_args": [p + s for s in ("kbd_lev_scl_brk_pt", "kbd_lev_scl_lft_depth", "kbd_lev_scl_rht_depth",
                                            "kbd_lev_scl_lft_curve", "kbd_lev_scl_rht_curve")],
             "rows": [[p + "kbd_lev_scl_lft_depth", p + "kbd_lev_scl_brk_pt", p + "kbd_lev_scl_rht_depth"],
                      [p + "kbd_lev_scl_lft_curve", p + "kbd_rate_scaling", p + "kbd_lev_scl_rht_curve"]]},
        ]}


SECTIONS = [
    {"title": "Main", "panels": [
        {"title": "Main", "box": (0, 0, .5, .44), "rows": [["master_tune", "output", "transpose", "polymono"]]},
        {"title": "Filter / Engine", "box": (.5, 0, 1, .44),
         "rows": [["cutoff", "resonance", "engine", "number_of_voices"]]},
        {"title": "Algorithm", "box": (0, .44, 1, 1), "graph": "algorithm", "graph_args": ["algorithm_num", "feedback"],
         "side": True, "rows": [["algorithm_num", "feedback", "oscillator_sync"]]},
    ]},
    {"title": "Mod", "panels": [
        {"title": "LFO", "box": (0, 0, .5, .4), "rows": [["lfo_speed", "lfo_delay", "lfo_pitch_mod_depth",
                                                          "lfo_amp_mod_depth"]]},
        {"title": "LFO Wave", "box": (.5, 0, 1, .4), "rows": [["lfo_waveform", "lfo_sync", "pitch_mod_sensitivity"]]},
        {"title": "Pitch EG", "box": (0, .4, 1, 1), "graph": "eg",
         "graph_args": [f"pitch_eg_level_{i}" for i in range(1, 5)] + [f"pitch_eg_rate_{i}" for i in range(1, 5)],
         "rows": [[f"pitch_eg_level_{i}" for i in range(1, 5)], [f"pitch_eg_rate_{i}" for i in range(1, 5)]]},
    ]},
    {"title": "MIDI", "panels": [
        {"title": "Pitch Bend / Mod Wheel", "box": (0, 0, .5, .5),
         "rows": [["pitch_bend_range", "pitch_bend_step", "mod_wheel_range", "mod_wheel_assign"]]},
        {"title": "Foot / Breath", "box": (.5, 0, 1, .5),
         "rows": [["foot_ctrl_range", "foot_ctrl_assign", "breath_ctrl_range", "breath_ctrl_assign"]]},
        {"title": "Aftertouch", "box": (0, .5, .5, 1), "rows": [["aftertouch_range", "aftertouch_assign"]]},
    ]},
] + [operator_section(n) for n in range(1, 7)]

# --------------------------------------------------------------------------------------
# Algorithms: the flags of the 6 operators (operator 6 first), as msfa's fm_core.cc
#   bit 0/1: output to bus 1/2 (none: the output), bit 2: add to the bus, bit 4/5: input from bus 1/2,
#   bit 6: feedback input, bit 7: feedback output
# --------------------------------------------------------------------------------------

ALGORITHMS = [
    (0xc1, 0x11, 0x11, 0x14, 0x01, 0x14), (0x01, 0x11, 0x11, 0x14, 0xc1, 0x14),
    (0xc1, 0x11, 0x14, 0x01, 0x11, 0x14), (0xc1, 0x11, 0x94, 0x01, 0x11, 0x14),
    (0xc1, 0x14, 0x01, 0x14, 0x01, 0x14), (0xc1, 0x94, 0x01, 0x14, 0x01, 0x14),
    (0xc1, 0x11, 0x05, 0x14, 0x01, 0x14), (0x01, 0x11, 0xc5, 0x14, 0x01, 0x14),
    (0x01, 0x11, 0x05, 0x14, 0xc1, 0x14), (0x01, 0x05, 0x14, 0xc1, 0x11, 0x14),
    (0xc1, 0x05, 0x14, 0x01, 0x11, 0x14), (0x01, 0x05, 0x05, 0x14, 0xc1, 0x14),
    (0xc1, 0x05, 0x05, 0x14, 0x01, 0x14), (0xc1, 0x05, 0x11, 0x14, 0x01, 0x14),
    (0x01, 0x05, 0x11, 0x14, 0xc1, 0x14), (0xc1, 0x11, 0x02, 0x25, 0x05, 0x14),
    (0x01, 0x11, 0x02, 0x25, 0xc5, 0x14), (0x01, 0x11, 0x11, 0xc5, 0x05, 0x14),
    (0xc1, 0x14, 0x14, 0x01, 0x11, 0x14), (0x01, 0x05, 0x14, 0xc1, 0x14, 0x14),
    (0x01, 0x14, 0x14, 0xc1, 0x14, 0x14), (0xc1, 0x14, 0x14, 0x14, 0x01, 0x14),
    (0xc1, 0x14, 0x14, 0x01, 0x14, 0x04), (0xc1, 0x14, 0x14, 0x14, 0x04, 0x04),
    (0xc1, 0x14, 0x14, 0x04, 0x04, 0x04), (0xc1, 0x05, 0x14, 0x01, 0x14, 0x04),
    (0x01, 0x05, 0x14, 0xc1, 0x14, 0x04), (0x04, 0xc1, 0x11, 0x14, 0x01, 0x14),
    (0xc1, 0x14, 0x01, 0x14, 0x04, 0x04), (0x04, 0xc1, 0x11, 0x14, 0x04, 0x04),
    (0xc1, 0x14, 0x04, 0x04, 0x04, 0x04), (0xc4, 0x04, 0x04, 0x04, 0x04, 0x04),
]


def algorithm_layout(algo):
    """Diagram of an algorithm: ({operator: (x, y)} with x, y in 0..1 (y = 1 is the bottom row, the carriers),
    [(modulator, target)], feedback (from operator, to operator) or None)"""
    flags = ALGORITHMS[min(31, max(0, int(algo) - 1))]
    writers = {1: [], 2: []}
    edges = []
    carriers = []
    fb_in = fb_out = None
    for i, f in enumerate(flags):
        op = 6 - i
        bus_in = (f >> 4) & 3
        if bus_in:
            edges.extend((m, op) for m in writers[bus_in])
        if f & 0x40:
            fb_in = op
        if f & 0x80:
            fb_out = op
        bus_out = f & 3
        if not bus_out:
            carriers.append(op)
        elif f & 4:
            writers[bus_out].append(op)
        else:
            writers[bus_out] = [op]
    targets = {op: [t for m, t in edges if m == op] for op in range(1, 7)}
    depth = {}

    def get_depth(op):
        if op not in depth:
            depth[op] = 0 if op in carriers else 1 + max((get_depth(t) for t in targets[op]), default=0)
        return depth[op]

    for op in range(1, 7):
        get_depth(op)
    rows = max(depth.values())
    pos = {}
    for d in range(rows + 1):
        ops = [op for op in range(1, 7) if depth[op] == d]
        want = {op: (sum(pos[t][0] for t in targets[op]) / len(targets[op]) if targets[op] else 0.0) for op in ops}
        if d == 0:
            ops.sort()
            want = {op: i for i, op in enumerate(ops)}
        else:
            ops.sort(key=lambda op: (want[op], op))
        x = None
        for op in ops:
            x = want[op] if x is None else max(want[op], x + 1.0)
            pos[op] = (x, d)
    xs = [p[0] for p in pos.values()]
    x0, x1 = min(xs), max(xs)
    span = (x1 - x0) or 1.0
    norm = {op: ((x - x0) / span if x1 > x0 else 0.5, 1.0 - (d / rows if rows else 0.0)) for op, (x, d) in pos.items()}
    feedback = (fb_out, fb_in) if fb_in is not None and fb_out is not None else None
    return norm, edges, feedback


def eg_points(levels, rates):
    """Normalized (x, y) points of a 4 stage envelope: from L4 up to L1, L2, L3, held, then released to L4"""
    widths = [1.0 + 5.0 * (1.0 - min(99, max(0, r)) / 99.0) for r in rates]
    xs = [0.0]
    for w in widths[:3]:
        xs.append(xs[-1] + w)
    xs.append(xs[-1] + 2.5)
    xs.append(xs[-1] + widths[3])
    total = xs[-1]
    ys = [levels[3], levels[0], levels[1], levels[2], levels[2], levels[3]]
    return [(x / total, min(99, max(0, y)) / 99.0) for x, y in zip(xs, ys)]


def scaling_points(bp, ldepth, rdepth, lcurve, rcurve, steps=8):
    """Normalized (x, y) points of the level scaling around the breakpoint (curves: -LIN, -EXP, +EXP, +LIN)"""
    xb = min(99, max(0, bp)) / 99.0
    pts = []
    for i in range(steps + 1):                  # Left side: from the lowest key to the breakpoint
        t = 1.0 - i / steps
        pts.append((xb * i / steps, _scale_y(t, ldepth, lcurve)))
    for i in range(steps + 1):                  # Right side: from the breakpoint to the highest key
        t = i / steps
        pts.append((xb + (1.0 - xb) * t, _scale_y(t, rdepth, rcurve)))
    return pts


def _scale_y(t, depth, curve):
    shape = t if int(curve) in (0, 3) else t * t
    sign = -1.0 if int(curve) in (0, 1) else 1.0
    return 0.5 + 0.45 * sign * shape * min(99, max(0, depth)) / 99.0


def frequency_text(mode, coarse, fine, detune):
    """Frequency of an operator as the native GUI shows it: "f = 1.01 +3" (ratio) or "f = 100 Hz +3" (fixed)"""
    if int(mode) == 1:
        f = 10 ** (int(coarse) % 4 + fine / 100.0)
        text = f"f = {f:.0f} Hz" if f >= 100 else f"f = {f:.1f} Hz"
    else:
        f = (int(coarse) or 0.5) * (1 + fine / 100.0)
        text = "f = " + f"{f:.2f}".rstrip("0").rstrip(".")
    if int(detune):
        text += f" {int(detune):+d}"
    return text


# --------------------------------------------------------------------------------------
# Widget
# --------------------------------------------------------------------------------------

class zynthian_widget_dexed_native(zynthian_widget_base.zynthian_widget_base):

    # UP/DOWN reach the widget on release, as cuia_arrow_up/down(["S"]) / (["B"]): no push action, no auto-repeat
    short_bold_cuias = ("arrow_up", "arrow_down")

    def __init__(self, parent):
        super().__init__(parent)
        self.widget_canvas = tkinter.Canvas(self, width=1, height=1, bd=0, highlightthickness=0, bg=BG)
        self.widget_canvas.pack(fill=tkinter.BOTH, expand=True)
        self.widget_canvas.bind("<ButtonPress-1>", self.on_press)
        self.widget_canvas.bind("<B1-Motion>", self.on_motion)
        self.widget_canvas.bind("<ButtonRelease-1>", self.on_release)

        self.fonts = {}
        self.model_key = None
        self.sections = []          # [{"title", "panels", "pages": [page index]}]
        self.page_pos = {}          # page index => (section, position in the section)
        self.page_of = {}           # control symbol => page index
        self.layout_key = None
        self.hits = []
        self.controls = []
        self.drawn_rows = []              # Drawn rows: {"page", "bg", "controls"}
        self.panels = []
        self.graphs = []
        self.tabs = []
        self.cur_index = None
        self.base = 11
        self.drag = None
        self.last_tap = (None, 0.0)

    # --------------------------------------------------------------------------
    # Model: sections and the page of every control
    # --------------------------------------------------------------------------

    def build_model(self):
        proc = self.processor
        screens = proc.ctrl_screens_dict
        self.page_of = {}
        for index, zctrls in enumerate(screens.values()):
            for zctrl in zctrls:
                self.page_of[zctrl.symbol] = index
        zctrls = proc.controllers_dict
        sections = []
        used = set()
        for spec in SECTIONS:
            panels = []
            for panel in spec["panels"]:
                rows = [[s for s in row if s in zctrls] for row in panel["rows"]]
                rows = [row for row in rows if row]
                if rows:
                    panels.append(dict(panel, rows=rows))
                    used.update(s for row in rows for s in row)
            if panels:
                sections.append({"title": spec["title"], "panels": panels})
        # No control is left out, whatever the pages are
        extra = []
        for title, page in screens.items():
            symbols = [z.symbol for z in page if z.symbol not in used]
            if symbols:
                extra.append({"title": title, "rows": [symbols], "box": None})
        if extra:
            n = len(extra)
            for i, panel in enumerate(extra):
                panel["box"] = (0, i / n, 1, (i + 1) / n)
            sections.append({"title": "More", "panels": extra})
        self.sections = sections
        self.page_pos = {}
        for s, section in enumerate(sections):
            pages = []
            for panel in section["panels"]:
                for row in panel["rows"]:
                    page = self.page_of.get(row[0])
                    if page is not None and page not in pages:
                        pages.append(page)
            section["pages"] = pages
            for p, page in enumerate(pages):
                self.page_pos.setdefault(page, (s, p))

    def get_current_page(self):
        return self.processor.current_screen_index

    # --------------------------------------------------------------------------
    # Fonts and text helpers
    # --------------------------------------------------------------------------

    def get_font(self, size, weight="normal"):
        size = max(8, int(size))
        key = (size, weight)
        font = self.fonts.get(key)
        if font is None:
            font = self.fonts[key] = tkfont.Font(family=SANS, size=-size, weight=weight)
        return font

    def fit_font(self, size, texts, width, weight="normal"):
        """Biggest font (<= size) in which all the texts fit in width"""
        size = int(size)
        while True:
            font = self.get_font(size, weight)
            if size <= 8 or all(font.measure(t) <= width for t in texts):
                return font
            size -= 1

    @staticmethod
    def wrap_label(text, font, width):
        """The text in one line if it fits in width, else in two lines split at a space, else None"""
        if font.measure(text) <= width:
            return text
        words = text.split(" ")
        best = None
        for i in range(1, len(words)):
            lines = (" ".join(words[:i]), " ".join(words[i:]))
            w = max(font.measure(line) for line in lines)
            if w <= width and (best is None or w < best[0]):
                best = (w, "\n".join(lines))
        return best[1] if best else None

    @staticmethod
    def round_rect_points(x0, y0, x1, y1, r):
        return (x0 + r, y0, x0 + r, y0, x1 - r, y0, x1 - r, y0, x1, y0,
                x1, y0 + r, x1, y0 + r, x1, y1 - r, x1, y1 - r, x1, y1,
                x1 - r, y1, x1 - r, y1, x0 + r, y1, x0 + r, y1, x0, y1,
                x0, y1 - r, x0, y1 - r, x0, y0 + r, x0, y0 + r, x0, y0)

    def round_rect(self, x0, y0, x1, y1, r, **kwargs):
        return self.widget_canvas.create_polygon(self.round_rect_points(x0, y0, x1, y1, r), smooth=True, **kwargs)

    # --------------------------------------------------------------------------
    # Drawing: the canvas items of a section are created once per layout
    # --------------------------------------------------------------------------

    def get_layout_key(self):
        section = self.page_pos.get(self.get_current_page(), (0, 0))[0]
        return (self.width, self.height, self.processor.id, self.model_key, section)

    def draw(self):
        canvas = self.widget_canvas
        canvas.delete("all")
        self.hits = []
        self.controls = []
        self.drawn_rows = []
        self.panels = []
        self.graphs = []
        self.tabs = []
        self.cur_index = None
        w, h = self.width, self.height
        section_index = self.page_pos.get(self.get_current_page(), (0, 0))[0]
        section = self.sections[section_index]
        small = h < 300
        gap = 4 if small else 6
        self.base = max(9, min(13, int(h * 0.027)))      # Font size of the whole section

        # Tabs: the sections
        tab_h = max(30 if small else 36, min(46, int(h * 0.11)))
        n = len(self.sections)
        tab_w = w / n
        font = self.fit_font(tab_h * 0.42, [s["title"] for s in self.sections], tab_w - 8, "bold")
        for i, sec in enumerate(self.sections):
            x0, x1 = i * tab_w + 1, (i + 1) * tab_w - 1
            cur = i == section_index
            bg = self.round_rect(x0, 2, x1, tab_h - 2, 6, fill=TAB_CUR if cur else TAB, outline="")
            canvas.create_text((x0 + x1) / 2, tab_h / 2, text=sec["title"], font=font,
                               fill=TAB_TX_CUR if cur else TX)
            self.hits.append((x0, 0, x1, tab_h, "tab", i))
        body = (gap, tab_h + gap, w - gap, h - gap)

        for panel in section["panels"]:
            self.draw_panel(panel, body, gap)
        self.mark_page(self.get_current_page(), force=True)
        for ctl in self.controls:
            self.update_control(ctl, force=True)
        for graph in self.graphs:
            self.update_graph(graph, force=True)

    def draw_panel(self, panel, body, gap):
        canvas = self.widget_canvas
        bx0, by0, bx1, by1 = body
        bw, bh = bx1 - bx0, by1 - by0
        fx0, fy0, fx1, fy1 = panel["box"]
        x0, y0 = bx0 + fx0 * bw + (gap / 2 if fx0 > 0 else 0), by0 + fy0 * bh + (gap / 2 if fy0 > 0 else 0)
        x1, y1 = bx0 + fx1 * bw - (gap / 2 if fx1 < 1 else 0), by0 + fy1 * bh - (gap / 2 if fy1 < 1 else 0)
        pw, ph = x1 - x0, y1 - y0
        small = self.height < 300
        base = self.base
        pad = 4 if small else 6
        face = self.round_rect(x0, y0, x1, y1, 8, fill=PANEL, outline=EDGE, width=1)
        # Title
        title_font = self.get_font(base, "bold")
        title_h = title_font.metrics("linespace") + 2
        canvas.create_text(x0 + pad + 2, y0 + pad, anchor=tkinter.NW, text=panel["title"].upper(), font=title_font,
                           fill=TX_DIM)
        inner_y0 = y0 + pad + title_h
        inner_x0, inner_x1 = x0 + pad, x1 - pad
        inner_y1 = y1 - pad
        rows_x0, rows_x1, rows_y0 = inner_x0, inner_x1, inner_y0

        graph = None
        kind = panel.get("graph")
        info = panel.get("info")
        if kind:
            if panel.get("side"):
                gw = int((inner_x1 - inner_x0) * 0.56)
                box = (inner_x0, inner_y0, inner_x0 + gw, inner_y1)
                rows_x0 = inner_x0 + gw + pad
            else:
                gh = int((inner_y1 - inner_y0) * (0.3 if len(panel["rows"]) > 1 else 0.4))
                box = (inner_x0, inner_y0, inner_x1, inner_y0 + gh)
                rows_y0 = inner_y0 + gh + pad
            graph = self.draw_graph(kind, box, panel)
            if "num" in graph:
                canvas.coords(graph["num"], x1 - pad - 2, y0 + pad)
        if info:
            # Frequency readout, at the right of the title
            font = self.get_font(base + 1, "bold")
            text = canvas.create_text(x1 - pad - 2, y0 + pad, anchor=tkinter.NE, text="", font=font, fill=ARC_CUR)
            self.graphs.append({"kind": "freq", "item": text, "args": self.args_for(self.freq_args(panel)),
                                "last": None})

        n_rows = len(panel["rows"])
        row_gap = 3
        row_h = (inner_y1 - rows_y0 - row_gap * (n_rows - 1)) / n_rows
        for r, symbols in enumerate(panel["rows"]):
            ry0 = rows_y0 + r * (row_h + row_gap)
            self.draw_row(symbols, rows_x0, ry0, rows_x1, ry0 + row_h, base)

    @staticmethod
    def freq_args(panel):
        row = panel["rows"][0]
        return [s for s in row]

    def args_for(self, symbols):
        return [self.processor.controllers_dict.get(s) for s in symbols]

    # --- graphs ---

    def draw_graph(self, kind, box, panel):
        canvas = self.widget_canvas
        x0, y0, x1, y1 = box
        canvas.create_rectangle(x0, y0, x1, y1, fill=GRAPH_BG, outline=EDGE)
        graph = {"kind": kind, "box": box, "last": None, "args": self.args_for(panel["graph_args"])}
        if kind in ("eg", "scaling"):
            if kind == "eg":
                graph["fill"] = canvas.create_polygon(0, 0, 0, 0, 0, 0, fill=GRAPH_FILL, outline="")
            graph["line"] = canvas.create_line(0, 0, 0, 0, fill=GRAPH_LINE, width=2, joinstyle=tkinter.ROUND)
            if kind == "scaling":
                graph["mid"] = canvas.create_line(x0, (y0 + y1) / 2, x1, (y0 + y1) / 2, fill=KNOB_RING, dash=(2, 3))
                graph["bp"] = canvas.create_line(0, y0, 0, y1, fill=TX_DIM, dash=(2, 3))
        elif kind == "algorithm":
            graph["boxes"] = {}
            graph["lines"] = [canvas.create_line(0, 0, 0, 0, fill=TX_DIM, width=2) for _ in range(12)]
            graph["fb"] = canvas.create_line(0, 0, 0, 0, fill=LED_ON, width=2)
            for op in range(1, 7):
                rect = canvas.create_rectangle(0, 0, 0, 0, fill=KNOB, outline=KNOB_RING, width=2)
                text = canvas.create_text(0, 0, text=str(op), fill=TX)
                graph["boxes"][op] = (rect, text)
            graph["num"] = canvas.create_text(0, 0, anchor=tkinter.NE, text="", fill=ARC_CUR)
        self.graphs.append(graph)
        return graph

    def update_graph(self, graph, force=False):
        zctrls = graph["args"]
        if any(z is None for z in zctrls):
            return
        key = tuple(z.value for z in zctrls)
        if key == graph["last"] and not force:
            return
        graph["last"] = key
        canvas = self.widget_canvas
        kind = graph["kind"]
        if kind == "freq":
            mode, coarse, fine, detune = key
            canvas.itemconfigure(graph["item"], text=frequency_text(mode, coarse, fine, detune))
            return
        x0, y0, x1, y1 = graph["box"]
        m = 3
        gx0, gy0, gx1, gy1 = x0 + m, y0 + m, x1 - m, y1 - m
        if kind in ("eg", "scaling"):
            if kind == "eg":
                pts = eg_points(key[:4], key[4:])
            else:
                bp, ld, rd, lc, rc = key
                pts = scaling_points(bp, ld, rd, lc, rc)
                xb = gx0 + (gx1 - gx0) * min(99, max(0, bp)) / 99.0
                canvas.coords(graph["bp"], xb, y0, xb, y1)
            flat = []
            for x, y in pts:
                flat.extend((gx0 + x * (gx1 - gx0), gy1 - y * (gy1 - gy0)))
            canvas.coords(graph["line"], *flat)
            if kind == "eg":
                canvas.coords(graph["fill"], *flat, flat[-2], gy1, flat[0], gy1)
        elif kind == "algorithm":
            self.place_algorithm(graph, key[0])
            canvas.itemconfigure(graph["num"], text=f"{int(key[0])}", font=self.get_font(self.base + 1, "bold"))

    def place_algorithm(self, graph, algo):
        canvas = self.widget_canvas
        x0, y0, x1, y1 = graph["box"]
        pos, edges, feedback = algorithm_layout(algo)
        levels = sorted({round(y, 3) for _, y in pos.values()})
        n = len(levels)
        top_fb = bool(feedback and pos[feedback[0]][1] <= levels[0] + 1e-6)    # Feedback loop above the top row
        # Box size: as big as the width allows, then as the rows allow (4 rows: lower boxes)
        bs = max(12, min(int((x1 - x0) / 8.5), int((y1 - y0 - 6) / (n * 1.15 + (0.9 if top_fb else 0.3)))))
        bh = bs if n < 4 else max(10, int(bs * 0.8))
        top = bh / 2 + (bs * 0.45 if top_fb else 2)          # Centre of the first row
        bottom = bh / 2 + 3                                  # Margin under the last row
        mx = bs * 1.3
        font = self.get_font(bh * 0.6, "bold")
        cx = {op: x0 + mx + p[0] * ((x1 - x0) - 2 * mx) for op, p in pos.items()}
        span = (y1 - y0) - top - bottom
        row_of = {y: i for i, y in enumerate(levels)}
        cy = {op: y0 + top + (row_of[round(p[1], 3)] / (n - 1) if n > 1 else 0.5) * span for op, p in pos.items()}
        for op, (rect, text) in graph["boxes"].items():
            canvas.coords(rect, cx[op] - bs / 2, cy[op] - bh / 2, cx[op] + bs / 2, cy[op] + bh / 2)
            canvas.coords(text, cx[op], cy[op])
            canvas.itemconfigure(text, font=font)
            canvas.itemconfigure(rect, outline=GRAPH_LINE if pos[op][1] == 1.0 else KNOB_RING)
        for i, line in enumerate(graph["lines"]):
            if i < len(edges):
                m, t = edges[i]
                canvas.coords(line, cx[m], cy[m] + bh / 2, cx[t], cy[t] - bh / 2)
                canvas.itemconfigure(line, state=tkinter.NORMAL)
            else:
                canvas.itemconfigure(line, state=tkinter.HIDDEN)
        if feedback:
            fo, fi = feedback
            r = bs * 0.35
            if fo == fi:
                canvas.coords(graph["fb"], cx[fo] + bs / 2, cy[fo] - bh / 4, cx[fo] + bs / 2 + r, cy[fo] - bh / 4,
                              cx[fo] + bs / 2 + r, cy[fo] - bh / 2 - r, cx[fo], cy[fo] - bh / 2 - r, cx[fo],
                              cy[fo] - bh / 2)
            else:
                xr = max(cx[fo], cx[fi]) + bs / 2 + r
                canvas.coords(graph["fb"], cx[fo] + bs / 2, cy[fo], xr, cy[fo], xr, cy[fi], cx[fi] + bs / 2, cy[fi])
            canvas.itemconfigure(graph["fb"], state=tkinter.NORMAL)
        else:
            canvas.itemconfigure(graph["fb"], state=tkinter.HIDDEN)

    # --- rows and controls ---

    def draw_row(self, symbols, x0, y0, x1, y1, base):
        canvas = self.widget_canvas
        zctrls = [self.processor.controllers_dict[s] for s in symbols]
        page = self.page_of.get(symbols[0])
        bg = self.round_rect(x0, y0, x1, y1, 6, fill=PANEL, outline="")
        row = {"page": page, "bg": bg, "controls": []}
        self.drawn_rows.append(row)
        if page is not None:
            self.hits.append((x0, y0, x1, y1, "row", page))
        n = len(zctrls)
        cell_w = (x1 - x0) / n
        names = [label_of(s) or z.short_name for s, z in zip(symbols, zctrls)]
        # Labels: one line, or two when the cell is tall enough, in the biggest font in which all fit
        size = base
        while True:
            font = self.get_font(size)
            texts = [self.wrap_label(t, font, cell_w - 4) for t in names]
            lines = 2 if any(t and "\n" in t for t in texts) else 1
            if all(texts) and lines * font.metrics("linespace") <= (y1 - y0) * 0.4:
                break
            if size <= 8:
                texts = [t or n_ for t, n_ in zip(texts, names)]
                break
            size -= 1
        lh = lines * font.metrics("linespace")
        vfont = self.get_font(max(9, size), "bold")
        vh = vfont.metrics("linespace")
        for i, (symbol, zctrl) in enumerate(zip(symbols, zctrls)):
            cx0, cx1 = x0 + i * cell_w, x0 + (i + 1) * cell_w
            ctl = self.draw_control(zctrl, page, cx0, y0, cx1, y1, texts[i], font, vfont, lh, vh)
            row["controls"].append(ctl)
            self.controls.append(ctl)

    @staticmethod
    def get_kind(zctrl):
        if zctrl.is_toggle or (zctrl.labels and len(zctrl.labels) == 2):
            return "toggle"
        if zctrl.labels and len(zctrl.labels) > 2:
            return "choice"
        return "knob"

    def draw_control(self, zctrl, page, x0, y0, x1, y1, text, font, vfont, lh, vh):
        canvas = self.widget_canvas
        kind = self.get_kind(zctrl)
        cx = (x0 + x1) / 2
        ctl = {"zctrl": zctrl, "kind": kind, "page": page, "last": None, "box": (x0, y0, x1, y1), "cx": cx}
        ctl["label"] = canvas.create_text(cx, y0 + 2, anchor=tkinter.N, text=text, font=font, fill=TX, justify="center")
        room = (y1 - y0) - 4 - lh - vh - 6               # What is left for the knob
        d = max(10, min((x1 - x0) * 0.78, room, self.base * 4.6))      # Knobs don't grow with tall rows
        block = lh + 3 + d + 3 + vh
        ty = y0 + max(2, ((y1 - y0) - block) / 2)       # Label, knob and value stacked, centred in the cell
        canvas.coords(ctl["label"], cx, ty)
        cy = ty + lh + 3 + d / 2
        avail = d
        ctl["value"] = canvas.create_text(cx, cy + d / 2 + 3, anchor=tkinter.N, text="", font=vfont, fill=TX)
        if kind == "knob":
            r = d / 2
            ctl["r"], ctl["cy"] = r, cy
            ctl["body"] = canvas.create_oval(cx - r, cy - r, cx + r, cy + r, fill=KNOB, outline=KNOB_RING, width=2)
            ring = r + 3
            ctl["track"] = canvas.create_arc(cx - ring, cy - ring, cx + ring, cy + ring, start=225, extent=-270,
                                             style=tkinter.ARC, outline=KNOB_RING, width=2)
            ctl["arc"] = canvas.create_arc(cx - ring, cy - ring, cx + ring, cy + ring, start=225, extent=0,
                                           style=tkinter.ARC, outline=ARC, width=3)
            ctl["pointer"] = canvas.create_line(cx, cy, cx, cy, fill=TX, width=2, capstyle=tkinter.ROUND)
        elif kind == "toggle":
            pw, ph = min((x1 - x0) * 0.6, d * 1.3), max(10, min(d * 0.6, 22))
            ctl["pill"] = self.round_rect(cx - pw / 2, cy - ph / 2, cx + pw / 2, cy + ph / 2, ph / 2, fill=KNOB,
                                          outline=KNOB_RING)
            ctl["track"] = (cx - pw / 2 + ph / 2, cx + pw / 2 - ph / 2)
            ctl["led"] = canvas.create_oval(0, cy - ph / 2 + 3, 0, cy + ph / 2 - 3, fill=LED_OFF, outline="")
            ctl["cy"], ctl["ph"] = cy, ph
        else:
            bw, bh = (x1 - x0) - 6, max(14, min(avail, 26))
            ctl["pill"] = self.round_rect(cx - bw / 2, cy - bh / 2, cx + bw / 2, cy + bh / 2, 5, fill=KNOB,
                                          outline=KNOB_RING)
            ctl["choice_w"] = bw - 6
            canvas.itemconfigure(ctl["value"], anchor=tkinter.CENTER)
            canvas.coords(ctl["value"], cx, cy)
            canvas.tag_raise(ctl["value"])
        self.hits.append((x0, y0, x1, y1, "ctl", ctl))
        return ctl

    def get_text(self, zctrl):
        value = zctrl.value
        if zctrl.labels:
            try:
                return str(zctrl.get_value2label())
            except Exception:
                return ""
        if zctrl.is_integer:
            return f"{int(round(value)):+d}" if zctrl.value_min < 0 else str(int(round(value)))
        if zctrl.value_min < 0:
            return f"{value:+.2f}"
        if zctrl.value_max <= 2:
            return f"{round(value * 100)}%"
        return f"{value:.1f}"

    @staticmethod
    def rel(zctrl):
        span = zctrl.value_max - zctrl.value_min
        return 0.0 if not span else min(1.0, max(0.0, (zctrl.value - zctrl.value_min) / span))

    def update_control(self, ctl, force=False):
        zctrl = ctl["zctrl"]
        value = zctrl.value
        if value == ctl["last"] and not force:
            return
        ctl["last"] = value
        canvas = self.widget_canvas
        kind = ctl["kind"]
        rel = self.rel(zctrl)
        if kind == "knob":
            cx, cy, r = ctl["cx"], ctl["cy"], ctl["r"]
            if zctrl.value_min < 0 < zctrl.value_max:
                zero = -zctrl.value_min / (zctrl.value_max - zctrl.value_min)       # Bipolar: the arc starts at 0
                canvas.itemconfigure(ctl["arc"], start=225 - 270 * zero, extent=-(rel - zero) * 270)
            else:
                canvas.itemconfigure(ctl["arc"], start=225, extent=-270 * rel if rel > 0.004 else -0.5)
            angle = math.radians(225 - 270 * rel)
            canvas.coords(ctl["pointer"], cx + r * 0.25 * math.cos(angle), cy - r * 0.25 * math.sin(angle),
                          cx + r * 0.85 * math.cos(angle), cy - r * 0.85 * math.sin(angle))
            canvas.itemconfigure(ctl["value"], text=self.get_text(zctrl))
        elif kind == "toggle":
            on = rel > 0.5
            k0, k1 = ctl["track"]
            cy, ph = ctl["cy"], ctl["ph"]
            x = k1 if on else k0
            canvas.coords(ctl["led"], x - ph / 2 + 3, cy - ph / 2 + 3, x + ph / 2 - 3, cy + ph / 2 - 3)
            canvas.itemconfigure(ctl["led"], fill=LED_ON if on else LED_OFF)
            canvas.itemconfigure(ctl["value"], text=self.get_text(zctrl) if zctrl.labels else "")
        else:
            font = self.fit_font(12, [self.get_text(zctrl)], ctl["choice_w"], "bold")
            canvas.itemconfigure(ctl["value"], text=self.get_text(zctrl), font=font)

    def mark_page(self, index, force=False):
        """Highlight the row the knobs drive, and the controls in it"""
        if index == self.cur_index and not force:
            return
        canvas = self.widget_canvas
        for row in self.drawn_rows:
            cur = row["page"] == index
            canvas.itemconfigure(row["bg"], fill=ROW_CUR if cur else PANEL)
            for ctl in row["controls"]:
                if ctl["kind"] == "knob":
                    canvas.itemconfigure(ctl["arc"], outline=ARC_CUR if cur else ARC)
                    canvas.itemconfigure(ctl["body"], outline=ARC_CUR if cur else KNOB_RING)
                else:
                    canvas.itemconfigure(ctl["pill"], outline=ARC_CUR if cur else KNOB_RING)
        self.cur_index = index

    def refresh_gui(self):
        if self.processor is None or self.width < 10 or self.height < 10:
            return
        model_key = (self.processor.id, len(self.processor.ctrl_screens_dict))
        if model_key != self.model_key:
            self.model_key = model_key
            self.build_model()
            self.layout_key = None
        if not self.sections:
            return
        key = self.get_layout_key()
        if key != self.layout_key:
            self.layout_key = key
            self.draw()
            return
        self.mark_page(self.get_current_page())
        for ctl in self.controls:
            self.update_control(ctl)
        for graph in self.graphs:
            self.update_graph(graph)

    # --------------------------------------------------------------------------
    # Hooks
    # --------------------------------------------------------------------------

    def on_size(self, event):
        if super().on_size(event):
            self.layout_key = None

    def set_processor(self, processor):
        if processor != self.processor:
            self.layout_key = None
            self.model_key = None
        super().set_processor(processor)

    def get_monitors(self):
        pass

    # --------------------------------------------------------------------------
    # Navigation: UP/DOWN short = next/previous row (page), carrying on into the adjacent tab; bold = tab
    # --------------------------------------------------------------------------

    def show_page(self, screen_index):
        """Select a control page of this processor in the control view, so the knobs drive it"""
        ctrl = self.zyngui_control
        # list_data entries for processor pages: (group, i, title, processor, screen_index)
        for i, data in enumerate(ctrl.list_data):
            if len(data) >= 5 and data[1] is not None and data[1] >= 0 \
                    and data[3] is self.processor and data[4] == screen_index:
                ctrl.select(i)
                return True
        return False

    def move_section(self, step):
        """First row of the next (step 1) or previous (step -1) tab; stops at the ends"""
        pos = self.page_pos.get(self.get_current_page())
        if pos is None:
            return False
        target = pos[0] + step
        if 0 <= target < len(self.sections) and self.sections[target]["pages"]:
            self.show_page(self.sections[target]["pages"][0])
        return True

    def arrow(self, step, params):
        if not self.sections:
            return False
        if params and str(params[0]).upper() == "B":
            return self.move_section(step)
        pos = self.page_pos.get(self.get_current_page())
        if pos is None:
            return False                # Not one of the rows: the default page step
        section, p = pos
        pages = self.sections[section]["pages"]
        if 0 <= p + step < len(pages):
            self.show_page(pages[p + step])
        elif 0 <= section + step < len(self.sections) and self.sections[section + step]["pages"]:
            pages = self.sections[section + step]["pages"]
            self.show_page(pages[-1] if step < 0 else pages[0])
        return True

    def cuia_arrow_up(self, params=None):
        return self.arrow(-1, params)

    def cuia_arrow_down(self, params=None):
        return self.arrow(1, params)

    # --------------------------------------------------------------------------
    # Touch: tabs, rows (select the page) and controls (drag, tap, double tap)
    # --------------------------------------------------------------------------

    def find_hit(self, x, y):
        for x0, y0, x1, y1, kind, ref in reversed(self.hits):
            if x0 <= x <= x1 and y0 <= y <= y1:
                return kind, ref
        return None, None

    def set_value(self, ctl, value):
        zctrl = ctl["zctrl"]
        value = min(zctrl.value_max, max(zctrl.value_min, value))
        if zctrl.is_integer:
            value = int(round(value))
        zctrl.set_value(value, True)
        self.update_control(ctl)

    def on_press(self, event):
        self.drag = None
        kind, ref = self.find_hit(event.x, event.y)
        if kind == "tab":
            pages = self.sections[ref]["pages"]
            if pages and ref != self.page_pos.get(self.get_current_page(), (None,))[0]:
                self.show_page(pages[0])
        elif kind == "row":
            self.show_page(ref)
        elif kind == "ctl":
            ctl = ref
            zctrl = ctl["zctrl"]
            if ctl["page"] is not None and ctl["page"] != self.get_current_page():
                self.show_page(ctl["page"])
            if ctl["kind"] == "knob":
                now = time.monotonic()
                if self.last_tap[0] is ctl and now - self.last_tap[1] < DOUBLE_TAP:
                    if zctrl.value_default is not None:
                        self.set_value(ctl, zctrl.value_default)     # Double tap: the default value
                    self.last_tap = (None, 0.0)
                    return
                self.last_tap = (ctl, now)
                self.drag = (ctl, event.y, zctrl.value)
            elif ctl["kind"] == "toggle":
                self.set_value(ctl, zctrl.value_min if self.rel(zctrl) > 0.5 else zctrl.value_max)
            else:
                ticks = zctrl.ticks
                index = (zctrl.get_value2index(zctrl.value) + 1) % len(ticks)
                self.set_value(ctl, ticks[index])

    def on_motion(self, event):
        if self.drag is None:
            return
        ctl, y0, v0 = self.drag
        zctrl = ctl["zctrl"]
        self.set_value(ctl, v0 - (event.y - y0) / DRAG_PX * (zctrl.value_max - zctrl.value_min))

    def on_release(self, event):
        self.drag = None
