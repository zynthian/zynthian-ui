# ******************************************************************************
# ZYNTHIAN PROJECT: Zynthian GUI
#
# Zynthian GUI Controller Class
#
# Copyright (C) 2015-2026 Fernando Moyano <jofemodo@zynthian.org>
#
# ******************************************************************************
#
# This program is free software; you can redistribute it and/or
# modify it under the terms of the GNU General Public License as
# published by the Free Software Foundation; either version 2 of
# the License, or any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU General Public License for more details.
#
# For a full copy of the GNU General Public License see the LICENSE.txt file.
#
# ******************************************************************************

import os
import re
import math
import tkinter
import logging
import textwrap
from tkinter import font as tkFont

# Zynthian specific modules
from zyncoder.zyncore import lib_zyncore
from zyngui import zynthian_gui_config

# ------------------------------------------------------------------------------
# Font size cache
# ------------------------------------------------------------------------------

MIN_FS = 8
cache_font_size = {}

def get_cached_font_size(text, width):
    try:
        #logging.debug(f"CACHED FONT SIZE [{width}][{text}] => {cache_font_size[width][text]}")
        return cache_font_size[width][text]
    except:
        return None

def save_cached_font_size(text, width, fs):
    if width not in cache_font_size:
        cache_font_size[width] = {}
    cache_font_size[width][text] = fs
    #logging.debug(f"SAVE CACHED FONT SIZE [{width}][{text}] => {fs}")

camel_split_re = re.compile(r'(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])|(?<=[A-Za-z])(?=[0-9])|(?<=[0-9])(?=[A-Za-z])')

# ------------------------------------------------------------------------------
# Knob Bar scale: the marks and figures along the bar
# ------------------------------------------------------------------------------

KNOB_BAR_MARK_PX = 3  # two marks never stand closer than this: the lesser one is left out


def knob_bar_figure(value, decimals=None, signed=False):
    """A figure as the scale prints it: 1000 -> 1k, 2500 -> 2.5k, 2000000 -> 2M; <decimals> places below 1000
    (None: up to three significant digits); <signed> puts '+' before a positive figure."""
    if abs(value) < 1e-12:
        value = 0.0
    for div, suffix in ((1e6, "M"), (1e3, "k")):
        if abs(value) >= div:
            text = f"{round(value / div, 3):g}{suffix}"
            break
    else:
        text = f"{float(f'{value:.3g}'):g}" if decimals is None else f"{value:.{decimals}f}"
    return "+" + text if signed and value > 0 else text


def knob_bar_step(span, most):
    """The 1-2-5 step that cuts <span> into at most <most> intervals."""
    raw = span / max(1, most)
    e = 10 ** math.floor(math.log10(raw))
    for m in (1, 2, 5, 10):
        if m * e >= raw * (1 - 1e-9):
            return m * e
    return 10 * e


def knob_bar_scale(zctrl, position, length, measure, gap):
    """The marks along a bar <length> px long, for <zctrl>: a list of (x, figure or None, major, accent), x in px
    from the bar's left end.

    position(value) -> 0..1 is the control's own taper, so a mark stands where that value is set. measure(text) is
    a figure's width in px and <gap> the least space between two figures. Figures are thinned by priority until
    none overlaps: the ends first, then the landmarks (0 of a bipolar range, a log scale's decades), then the other
    majors, then the rest; a figure always sits on a major mark.
    - Enumerated (ticks): one mark per step, its label as figure; majors every k steps, k from the widest label.
    - Logarithmic: a mark at each 1..9 of every decade, majors at 1, 2 and 5, figures 100, 1k, 10k...
    - Linear: majors at a 1-2-5 step (as many as the widest figure lets fit), minors between them; a range across 0
      prints signed figures (+6, -6) and marks 0 as the accent.
    """
    z = zctrl
    marks = []  # [x, figure, major, accent, priority]; priority None: no figure

    def add(p, figure, major, priority, accent=False):
        marks.append([p * length, figure, major, accent, priority])

    if z.ticks:
        n = len(z.ticks)
        if n == 1:
            add(0.0, str(z.labels[0]), True, 0)
        else:
            widest = max(measure(str(label)) for label in z.labels)
            k = max(1, math.ceil((widest + gap) * (n - 1) / max(1, length)))
            for j in range(n):
                i = n - 1 - j if z.range_reversed else j
                end = i in (0, n - 1)
                major = end or i % k == 0
                add(i / (n - 1), str(z.labels[j]), major, 0 if end else 2 if major else 3)
    elif z.is_logarithmic and z.value_max > 0:
        add(0.0, knob_bar_figure(z.value_min), True, 0)
        add(1.0, knob_bar_figure(z.value_max), True, 0)
        low = z.value_min if z.value_min > 0 else z.value_max / 1000
        decade = 10.0 ** math.floor(math.log10(low))
        while decade < z.value_max:
            for m in range(1, 10):
                v = decade * m
                if z.value_min < v < z.value_max:
                    add(position(v), knob_bar_figure(v), m in (1, 2, 5), 1 if m == 1 else 2 if m in (2, 5) else None)
            decade *= 10
    elif z.value_range:
        lo, hi = z.value_min, z.value_max
        signed = lo < 0 < hi
        decimals = 0
        for _ in range(2):  # the step sets the decimals, the decimals the figures' width, the width the step
            widest = max(measure(knob_bar_figure(v, decimals, signed)) for v in (lo, hi))
            step = knob_bar_step(hi - lo, int(length // (widest + gap)))
            if z.is_integer:
                step = max(1, step)
            decimals = 0 if z.is_integer else max(0, -math.floor(math.log10(step) + 1e-9))
        mantissa = round(step / 10 ** math.floor(math.log10(step) + 1e-9))
        minor = step / (4 if mantissa == 2 else 5)
        if z.is_integer and minor < 1:
            minor = 1 if step >= 2 else step
        add(0.0, knob_bar_figure(lo, decimals, signed), True, 0)
        add(1.0, knob_bar_figure(hi, decimals, signed), True, 0)
        for i in range(math.ceil(lo / minor - 1e-9), math.floor(hi / minor + 1e-9) + 1):
            v = i * minor
            if not (lo < v < hi) or abs(v - lo) < 1e-9 * step or abs(v - hi) < 1e-9 * step:
                continue
            major = abs(v / step - round(v / step)) < 1e-6
            accent = signed and abs(v) < 1e-9 * step
            add((v - lo) / (hi - lo), knob_bar_figure(v, decimals, signed) if major else None, major,
                1 if accent else 2 if major else None, accent)

    # Figures, by priority: one is printed only where it overlaps none already printed
    boxes = []
    for mark in sorted(marks, key=lambda mk: 9 if mk[4] is None else mk[4]):
        if mark[4] is None:
            mark[1] = None
            continue
        half = measure(mark[1]) / 2
        box = (mark[0] - half, mark[0] + half)
        if all(box[1] + gap <= b[0] or b[1] + gap <= box[0] for b in boxes):
            boxes.append(box)
            mark[2] = True
        else:
            mark[1] = None
    # Marks: figured first, then majors, then the rest; one too close to a mark already kept is left out
    kept = []
    for mark in sorted(marks, key=lambda mk: (mk[1] is None, not mk[2], 9 if mk[4] is None else mk[4])):
        if all(abs(mark[0] - k[0]) >= KNOB_BAR_MARK_PX for k in kept):
            kept.append(mark)
    return [(x, figure, major, accent) for x, figure, major, accent, _ in sorted(kept, key=lambda mk: mk[0])]

# ------------------------------------------------------------------------------
# Controller GUI Class
# ------------------------------------------------------------------------------


class zynthian_gui_controller(tkinter.Canvas):

    GUI_CTRL_NONE		= 0
    GUI_CTRL_ARC		= 1
    GUI_CTRL_TRIANGLE	= 2
    GUI_CTRL_RECTANGLE	= 3

    # Instantiate an instance of a gui controller
    #  index: Index of zynpot
    #  parent: GUI element hosting this controller
    #  zctrl: zynthian_controller to control
    #  hidden: True to disable GUI display (only use zynpot/zctrl interface)
    #  selcounter: True to configure as a counter - no value graph and value is 1-based (otherwise zero-based)
    #  graph: Type of graph to plot [GUI_CTRL_NONE, GUI_CTRL_ARC, GUI_CTRL_TRIANGLE, GUI_CTRL_RECTANGLE] Default: GUI_CTRL_ARC
    def __init__(self, index, parent, zctrl=None, hidden=False, selcounter=False, graph_type=zynthian_gui_config.ctrl_graph, orientation=None):
        self.zyngui = zynthian_gui_config.zyngui
        self.zctrl = None
        self.pickup = False

        self.step = 0
        self.selector_counter = selcounter
        self.graph_type = graph_type
        self.value_plot = 0  # Normalised position of plot start point
        self.value_print = None
        self.value_font = tkFont.Font(family=zynthian_gui_config.font_family, size=zynthian_gui_config.font_size)
        if orientation:
            self.vertical = (orientation == 'vertical' and not selcounter)
        else:
            self.vertical = (zynthian_gui_config.layout['ctrl_orientation'] == 'vertical' and not selcounter)

        self.hidden = hidden  # Always hidden => in such a case, self.shown means "enabled"
        self.shown = False  # Currently shown/enabled
        self.refresh_plot_value = False
        self.title = ""
        self.preselection = None
        self.control_screen = None  # zynthian_gui_control instance owning this controller (if any)

        self.pixels_per_div = 1
        self.touch_accel = 300
        self.press_id = None
        self.knob_bar_canvas = None  # the Knob Bar, a canvas on the top window: made on the first bar shown, never if "off"
        self.knob_bar_geom = None  # where the bar stands while it is shown
        self.knob_bar_start = None  # (x, fraction) where the bar's drag began

        # Initialise dimensions here but set to correct values in on_size
        self.title_width = 1
        self.title_height = 1
        self.value_width = 1
        self.value_height = 1

        self.index = index
        self.enabled = True

        # Create Canvas
        if not hidden:
            self.color_graph = zynthian_gui_config.color_ctrl_bg_on
            super().__init__(parent,
                width=1,
                height=1,
                bd=0,
                highlightthickness=0,
                bg=zynthian_gui_config.color_panel_bg)
            match self.graph_type:
                case self.GUI_CTRL_ARC:
                    self.graph = self.create_arc(0, 0, 1, 1,
                        style=tkinter.ARC,
                        outline=self.color_graph,
                        tags='gui')
                    self.graph_pickup = self.create_arc(0, 0, 1, 1,
                        style=tkinter.ARC,
                        outline=zynthian_gui_config.color_ctrl_tx_off)
                    self.plot_value_func = self.plot_value_arc
                    self.on_size_graph = self.on_size_arc
                case self.GUI_CTRL_RECTANGLE:
                    self.graph_pickup = self.create_rectangle(
                        (0, 0, 0, 0),
                        fill=zynthian_gui_config.color_ctrl_bg_off,
                        width=0,
                        state=tkinter.HIDDEN)
                    self.graph = self.create_rectangle(
                        (0, 0, 0, 0),
                        fill=self.color_graph,
                        width=0,
                        tags='gui')
                    self.plot_value_func = self.plot_value_rectangle
                    self.on_size_graph = self.on_size_rectangle
                case self.GUI_CTRL_TRIANGLE:
                    self.graph_pickup = self.create_polygon(
                        (0, 0, 0, 0),
                        fill=zynthian_gui_config.color_ctrl_bg_off,
                        state=tkinter.HIDDEN)
                    self.graph = self.create_polygon(
                        (0, 0, 0, 0),
                        fill=self.color_graph,
                        tags='gui')
                    self.plot_value_func = self.plot_value_triangle
                    self.on_size_graph = self.on_size_triangle
                case _:
                    self.plot_value_func = lambda self: False
                    self.on_size_graph = lambda self : False

            self.label_title = self.create_text(0, 0,
                fill=zynthian_gui_config.color_panel_tx,
                tags='gui')
            self.set_title(self.title)

            self.value_text = self.create_text(0, 0, width=1,
                justify=tkinter.CENTER,
                fill=zynthian_gui_config.color_ctrl_tx,
                font=self.value_font.copy(),
                text=self.value_print,
                tags='gui')

            self.midi_bind = self.create_text(
                0, 0,
                anchor=tkinter.S,
                justify=tkinter.CENTER,
                font=(zynthian_gui_config.font_family, int(0.6 * zynthian_gui_config.font_size)),
                tags='gui')

            # Bind canvas events
            self.canvas_push_event = None
            self.bind("<Button-1>", self.cb_canvas_push)
            self.bind("<ButtonRelease-1>", self.cb_canvas_release)
            self.bind("<B1-Motion>", self.cb_canvas_motion)
            self.bind("<Button-4>", self.cb_canvas_wheel)
            self.bind("<Button-5>", self.cb_canvas_wheel)
            self.bind("<Configure>", self.on_size)

        # Setup Controller and Zyncoder
        self.config(zctrl)

        # Show / enable controller
        self.show()

    # Handle resize
    def on_size(self, event):
        self.on_size_graph(event)
        self.set_title(self.title)
        if self.zctrl:
            if not self.zctrl.labels and not self.zctrl.is_path:
                self.calculate_value_font_size()
            self.calculate_plot_values()
            self.set_drag_scale()
            self.plot_value_func()

    def set_drag_scale(self):
        hh = self.winfo_height()
        self.pixels_per_div = hh // 20
        if self.zctrl:
            if self.zctrl.is_path:
                self.pixels_per_div = 1
            elif isinstance(self.zctrl.ticks, list):
                n = len(self.zctrl.ticks)
                if n > 0:
                    self.pixels_per_div = hh // n
            else:
                # Integer
                if self.zctrl.value_range == 0:
                    self.pixels_per_div = 1
                elif self.zctrl.is_integer:
                    self.pixels_per_div = hh // self.zctrl.value_range
                # Float
                else:
                    self.pixels_per_div = int(hh * self.zctrl.nudge_factor / self.zctrl.value_range)
            if self.zctrl.is_toggle:
                self.pixels_per_div = hh // 3
        if self.pixels_per_div == 0:
            self.pixels_per_div = 1

    # Handle resize of arc graph
    def on_size_arc(self, event):
        ww = self.winfo_width()
        hh = self.winfo_height()
        radius = min(ww, hh) // 2
        if radius > 4:
            radius -= 4
        arc_width = radius // 4
        self.value_width = 2 * (radius - arc_width - 1)  # Use all the arc interior area
        self.value_height = self.value_width
        #self.value_height = radius - arc_width          # Use only the middle area

        # x0, y0 center of arc
        if self.vertical:
            x0 = ww // 2
            y0 = hh - radius + arc_width - 4
            self.title_width = ww - 4
            self.title_height = y0 - radius
            self.coords(self.label_title, 4, 2)
            self.itemconfigure(self.label_title, width=self.title_width, anchor='nw', justify=tkinter.LEFT)
        else:
            x0 = ww - radius - 2
            y0 = hh // 2
            if self.selector_counter:
                y0 -= radius // 3 + 2
            self.title_width = self.title_height = int(ww - radius * 2)
            self.coords(self.label_title, 4, 4)
            self.itemconfigure(self.label_title, width=self.title_width, anchor='nw', justify=tkinter.LEFT)

        self.coords(self.value_text, x0, y0)
        self.itemconfigure(self.value_text, font=self.value_font.copy(), width=self.value_width)
        if not self.selector_counter:
            # x1,y1 top left of arc, x2,y2 bottom right of arc
            x1 = x0 - radius
            y1 = y0 - radius
            x2 = x0 + radius
            y2 = y0 + radius
            self.coords(self.graph, x1 + arc_width, y1 + arc_width, x2 - arc_width, y2 - arc_width)
            self.itemconfigure(self.graph, width=arc_width)
            self.coords(self.graph_pickup, x1 + arc_width, y1 + arc_width, x2 - arc_width, y2 - arc_width)
            self.itemconfigure(self.graph_pickup, width=arc_width)


        self.itemconfigure(self.midi_bind, font=(zynthian_gui_config.font_family, max(self.value_width // 7, MIN_FS)))
        self.coords(self.midi_bind, x0, hh - 2)

    # Handle resize of rectangle graph
    def on_size_rectangle(self, event):
        ww = self.winfo_width()
        hh = self.winfo_height()
        hrect = int(0.35 * hh)
        x1 = 4
        y1 = hh // 2 - hrect // 4
        x2 = ww - 4
        y2 = y1 + hrect

        self.value_width = self.title_width = x2
        self.value_height = self.title_height = hh // 3
        self.coords(self.label_title, 2, 2)
        self.itemconfigure(self.label_title, width=self.title_width, anchor='nw', justify=tkinter.LEFT)

        vty = y1 + hrect // 2
        vtx = ww // 2
        self.coords(self.value_text, vtx, vty)
        self.itemconfigure(self.value_text, font=self.value_font.copy(), width=ww - 8)
        if not self.selector_counter:
            self.coords(self.graph, (x1, y1, x2, y2))
            self.coords(self.graph_pickup, (x1, y1, x2, y2))

        self.itemconfigure(self.midi_bind, font=(zynthian_gui_config.font_family, self.value_width // 7))
        self.coords(self.midi_bind, ww // 2, hh - 2)

    # Handle resize of triangle graph
    def on_size_triangle(self, event):
        ww = self.winfo_width()
        hh = self.winfo_height()
        htri = int(0.4 * hh)
        x1 = 4
        y1 = hh // 2 + 3 * htri // 4
        x2 = ww - 4
        y2 = y1 - int(htri)

        self.title_width = x2
        self.title_height = hh // 3
        self.coords(self.label_title, 2, 2)
        self.itemconfigure(self.label_title, width=self.title_width, anchor='nw', justify=tkinter.LEFT)

        self.value_width = ww - 4
        self.value_height = hh // 3

        vty = 2 * hh // 3
        vtx = ww // 2
        self.coords(self.value_text, vtx, vty)
        self.itemconfigure(self.value_text, font=self.value_font.copy(), width=ww - 8)

        if not self.selector_counter:
            self.coords(self.graph, (x1, y1, x2, y1, x2, y2))
            self.coords(self.graph_pickup, (x1, y1, x2, y1, x2, y2))

        self.itemconfigure(self.midi_bind, font=(zynthian_gui_config.font_family, self.value_width // 7))
        self.coords(self.midi_bind, ww // 2, hh - 2)

    def show(self):
        self.shown = True
        if self.hidden:
            return
        if self.zctrl:
            if not self.zctrl.labels and not self.zctrl.is_path:
                self.calculate_value_font_size()
            self.calculate_plot_values()
            self.plot_value()
            self.set_drag_scale()
            self.pickup = True
            # TODO: calculate_value_font_size, calculate_plot_values, set_drag_scale always called together - optimse to single function?
            # => Note "calculate_plot_values()" is called from zynthian_gui_control
            self.itemconfig('gui', state=tkinter.NORMAL)
            self.set_title(self.title)
            if self.selector_counter or self.zctrl.is_path:
                self.itemconfig(self.graph, state=tkinter.HIDDEN)
        else:
            self.itemconfig('gui', state=tkinter.HIDDEN)
        self.itemconfig(self.graph_pickup, state=tkinter.HIDDEN)

    def hide(self):
        self.shown = False
        if self.hidden:
            return

    def _set_color_graph(self, color):
        match self.graph_type:
            case self.GUI_CTRL_ARC:
                self.itemconfig(self.graph, outline=color)
            case self.GUI_CTRL_RECTANGLE:
                self.itemconfig(self.graph, fill=color)
            case self.GUI_CTRL_TRIANGLE:
                self.itemconfig(self.graph, fill=color)

    def set_color_graph(self, color):
        try:
            self.color_graph = color
            self._set_color_graph(self.color_graph)
        except:
            pass

    def restore_color_graph(self):
        self._set_color_graph(self.color_graph)

    def set_color_readonly(self):
        self._set_color_graph(zynthian_gui_config.color_ctrl_bg_off)

    def enable(self, enable=True):
        self.enabled = enable
        if enable:
            self.unset_hl()
        else:
            self.set_hl(zynthian_gui_config.color_ctrl_bg_off)

    def set_hl(self, color=zynthian_gui_config.color_hl):
        try:
            self.color_graph = color
            self._set_color_graph(self.color_graph)
            #self.itemconfig(self.label_title, fill=color)
            #self.itemconfig(self.value_text, fill=color)
        except:
            pass

    def unset_hl(self):
        try:
            self.color_graph = zynthian_gui_config.color_ctrl_bg_on
            self._set_color_graph(self.color_graph)
            #self.itemconfig(self.label_title, fill=zynthian_gui_config.color_panel_tx)
            #self.itemconfig(self.value_text, fill=zynthian_gui_config.color_panel_tx)
        except:
            pass

    def calculate_plot_values(self):
        if self.hidden or self.zctrl is None:
            return
        if self.zctrl.ticks:
            n = len(self.zctrl.ticks)
            try:
                i = self.zctrl.get_value2index()
                self.value_print = self.zctrl.labels[i]
                if n > 2:
                    self.value_plot = (i + 1) / n
                else:
                    self.value_plot = i
            except Exception as err:
                logging.error(f"Calc Error => {err}")
                self.value_plot = self.zctrl.value
                self.value_print = "ERR"
        elif self.zctrl.is_path:
            self.value_plot = 0
            if self.zctrl.value:
                parts = os.path.split(self.zctrl.value)
                self.value_print = parts[1]
            else:
                self.value_print = self.format_print.format("None")
        else:
            if self.zctrl.value_range == 0:
                self.value_plot = 0
            elif self.zctrl.is_logarithmic:
                if self.zctrl.value_min < 0:
                    self.value_plot = math.log10((9 * self.zctrl.value - (10 * self.zctrl.value_min)) / self.zctrl.value_range)
                else:
                    self.value_plot = math.log10((9 * self.zctrl.value - (10 * self.zctrl.value_min - self.zctrl.value_max)) / self.zctrl.value_range)
            else:
                if self.zctrl.value_min < 0:
                    self.value_plot = (self.zctrl.value) / self.zctrl.value_range
                else:
                    self.value_plot = (self.zctrl.value - self.zctrl.value_min) / self.zctrl.value_range
            if self.selector_counter:
                val = self.zctrl.value + 1
            else:
                val = self.zctrl.value

            if self.zctrl.is_logarithmic:
                absval = abs(val)
                if absval < 10.0:
                    self.format_print = "{:.3f}"
                elif absval < 100.0:
                    self.format_print = "{:.2f}"
                elif absval < 1000.0:
                    self.format_print = "{:.1f}"
                else:
                    self.format_print = "{:.0f}"
                self.value_print = self.format_print.format(val)
            elif self.format_print and -1000 < val < 1000:
                self.value_print = self.format_print.format(val)
            else:
                self.value_print = str(int(val))

        self.refresh_plot_value = True

    def plot_value(self):
        if self.shown and self.zctrl and self.refresh_plot_value:
            if not self.hidden:
                if self.zctrl.readonly:
                    self.set_color_readonly()
                else:
                    self.restore_color_graph()
                if self.zctrl.labels or self.zctrl.is_path:
                    self.calculate_value_font_size(self.value_print)
                self.plot_value_func()
            self.refresh_plot_value = False

    def plot_value_rectangle(self):
        if not self.selector_counter and not self.zctrl.is_path:
            ww = self.winfo_width()
            hh = self.winfo_height()
            hrect = int(0.35 * hh)
            x1 = 4
            y1 = hh // 2 - hrect // 4
            x2 = 4 + int((ww - 8) * self.value_plot)
            y2 = y1 + hrect
            if self.zctrl:
                if isinstance(self.zctrl.labels, list):
                    n = len(self.zctrl.labels)
                    if n > 2:
                        xw = max(4, ww // n)
                        x1 = x2 - xw
                elif self.zctrl.value_range and self.zctrl.value_min < 0 and self.zctrl.value_max >= 0:
                    x1 = 4 + (8 - ww) * self.zctrl.value_min / self.zctrl.value_range
                    x2 = x1 + x2 - 4
            self.coords(self.graph, (x1, y1, x2, y2))
        self.itemconfig(self.value_text, text=self.value_print, font=self.value_font.copy())

    def plot_value_triangle(self):
        if not self.selector_counter and not self.zctrl.is_path:
            ww = self.winfo_width()
            hh = self.winfo_height()
            htri = int(0.4 * hh)
            x1 = 4
            y1 = hh // 2 + 3 * htri // 4
            x2 = 4 + int((ww - 8) * self.value_plot)
            y2 = y1 - int(htri * self.value_plot)
            self.coords(self.graph, (x1, y1, x2, y1, x2, y2))
        self.set_text(self.value_text, self.value_print, self.value_width, self.value_height, False)

    def plot_value_arc(self):
        if not self.selector_counter and not self.zctrl.is_path:
            degmax = 300
            degd = -degmax * self.value_plot
            deg0 = 90 + degmax / 2
            if self.zctrl:
                if isinstance(self.zctrl.labels, list):
                    n = len(self.zctrl.labels)
                    if n > 2:
                        arc_len = max(5, degmax // n)
                        deg0 += degd + arc_len
                        degd = -arc_len
                elif self.zctrl.value_range and self.zctrl.value_min <= 0 <= self.zctrl.value_max:
                    deg0 += degmax * self.zctrl.value_min / self.zctrl.value_range
            self.itemconfig(self.graph, start=deg0, extent=degd)
        self.itemconfig(self.value_text, text=self.value_print, font=self.value_font.copy())
        #self.set_text(self.value_text, self.value_print, self.value_width, self.value_height, False)

    def plot_midi_bind(self, midi_cc, color=zynthian_gui_config.color_ctrl_tx):
        if self.hidden:
            return
        self.itemconfig(self.midi_bind, text=str(midi_cc), fill=color)

    def erase_midi_bind(self):
        if self.hidden:
            return
        self.itemconfig(self.midi_bind, text="")

    def set_midi_bind(self, preselection=None):
        self.preselection = preselection
        if self.hidden:
            return
        if self.zctrl:
            if self.zctrl.is_path:
                self.erase_midi_bind()
            elif self.selector_counter:
                #self.erase_midi_bind()
                self.plot_midi_bind(f"/{self.zctrl.value_range + 1}")
            elif preselection is not None or self.zctrl == self.zyngui.state_manager.get_midi_learn_zctrl():
                if self.control_screen and self.control_screen.get_midi_learn() > 1:
                    self.plot_midi_bind("??#??", zynthian_gui_config.color_ml)
                else:
                    self.plot_midi_bind("??#??", zynthian_gui_config.color_hl)
            elif self.zctrl == self.zyngui.state_manager.zctrl_x:
                self.plot_midi_bind("X", zynthian_gui_config.color_alt2)
            elif self.zctrl == self.zyngui.state_manager.zctrl_y:
                self.plot_midi_bind("Y", zynthian_gui_config.color_alt2)
            elif midi_learn_params := self.zyngui.chain_manager.get_midi_binding_from_zctrl(self.zctrl):
                automate = ""
                key = None
                bind_type = 0
                for ml in midi_learn_params:
                    match ml[1]:
                        case "automate":
                            automate = "A:"
                        case "chain":
                            key = ml[0]
                            bind_type = 1
                        case "global":
                            key = ml[0]
                            bind_type = 2
                if key is not None:
                    cc, chan, zmip, chain_id = self.zyngui.chain_manager.unpack_midi_bind_key(key)
                if self.zctrl.midi_cc_mode == -1:
                    mode = "\u23fa"
                else:
                    mode = ""
                match bind_type:
                    case 2: # global
                        if chan < 16:
                            self.plot_midi_bind(f"{mode}{automate}{chan + 1}#{cc}", zynthian_gui_config.color_ml)
                        else:
                            self.plot_midi_bind(f"{mode}{automate}{cc}", zynthian_gui_config.color_ml)
                    case 1: #chain
                        if chan < 16:
                            self.plot_midi_bind(f"{mode}{automate}{chan + 1}#{cc}", zynthian_gui_config.color_hl)
                        else:
                            self.plot_midi_bind(f"{mode}{automate}{cc}", zynthian_gui_config.color_hl)
                    case _:
                        self.plot_midi_bind(automate)
            else:
                self.erase_midi_bind()
                return False
            return True
        return False

    def set_text(self, obj_id, title, max_width, max_height, camel=True):
        if max_width < 10:
            return

        title = str(title).strip().replace("_", " ")
        if camel and len(title) > 4:
            title = camel_split_re.sub(' ', title)

        fskey = f"{max_width}x{max_height}x{camel}"
        fs = get_cached_font_size(title, fskey)
        if fs:
            font = tkFont.Font(family=zynthian_gui_config.font_family, size=fs)
            self.itemconfigure(obj_id, text=title, font=font)
            return

        fs = int(1.0 * zynthian_gui_config.font_size)
        font = tkFont.Font(family=zynthian_gui_config.font_family, size=fs)

        if self.graph_type == self.GUI_CTRL_ARC:
            # Find any words that are individually too wide to fit
            words = textwrap.wrap(title, 10, break_long_words=False)
            for word in words:
                while font.measure(word) > max_width and fs > MIN_FS:
                    fs -= 1
                    font.config(size=fs)

        # Reduce text font size until it fits vertically
        while True:
            # Iterate until text height is less than max height or min size
            self.itemconfigure(obj_id, text=title, font=font)
            bbox = self.bbox(obj_id)
            if bbox is None or bbox[3] - bbox[1] <= max_height:
                break
            if fs >= MIN_FS:
                fs -= 1
                font.config(size=fs)
            else:
                break

        save_cached_font_size(title, fskey, fs)
        return

    def set_title(self, title):
        if self.hidden:
            return
        self.title = title
        self.set_text(self.label_title, title, self.title_width, self.title_height)

    def calculate_value_font_size(self, val_text=None):
        if self.value_width < 10:
            return
        if val_text is None:
            if self.zctrl.is_path:
                val_text = "0000000"
            elif self.zctrl.labels:
                val_text = "0" * len(max(self.zctrl.labels, key=len))
            elif self.format_print:
                val_text = max([self.format_print.format(self.zctrl.value_min), self.format_print.format(self.zctrl.value_max)], key=len)
                val_text = re.sub(r'[1-9]', '0', val_text)
            elif self.zctrl.is_logarithmic:
                if self.zctrl.value_max > 1000:
                    val_text = "00000"
                else:
                    val_text = "000.0"
            else:
                text_len = max(len(str(self.zctrl.value_min)), len(str(self.zctrl.value_max)))
                val_text = "0" * text_len

        fs = get_cached_font_size(val_text, self.value_width)
        if fs:
            self.value_font.config(size=fs)
            return

        # Split long labels and take longest word
        if self.zctrl.labels and len(val_text) > 10:
            words = textwrap.wrap(val_text, 10, break_long_words=False)
            if len(words) > 1:
                val_text = max(words, key=len) + "..."

        max_fs = int(1.15 * zynthian_gui_config.font_size)
        # Optimization: Start from an estimated size and decide if increase or reduce size
        #fs = (max_fs - MIN_FS) // 2
        fs = min(max(self.value_width // len(val_text), MIN_FS), max_fs)
        #logging.debug(f"INITIAL ESTIMATED FONT SIZE FOR '{val_text}'=> {fs}")
        self.value_font.config(size=fs)
        vw = self.value_font.measure(val_text)
        if vw > self.value_width:
            # Reduce font size until it fits
            while fs > MIN_FS:
                fs -= 1
                self.value_font.config(size=fs)
                vw = self.value_font.measure(val_text)
                if vw <= self.value_width:
                    break
        elif vw < self.value_width:
            # Increase font size until it fits
            while fs < max_fs:
                fs += 1
                self.value_font.config(size=fs)
                vw = self.value_font.measure(val_text)
                if vw > self.value_width:
                    fs -= 1
                    self.value_font.config(size=fs)
                    break
                elif vw == self.value_width:
                    break
        save_cached_font_size(val_text, self.value_width, fs)
        return

    def config(self, zctrl):
        #TODO: Refactor to remove shadow of Tk config() method.
        #logging.debug("CONFIG CONTROLLER %s => %s" % (self.index,zctrl.name))

        self.step = 0  # By default, use adaptative step size based on rotary speed
        self.format_print = None
        self.zctrl = zctrl
        if zctrl is None:
            #self.set_title("")
            self.erase_midi_bind()
            return

        self.title = zctrl.short_name
        #self.set_title(zctrl.short_name)
        self.set_midi_bind()

        # List of values => Selector
        if isinstance(zctrl.ticks, list):
            if len(zctrl.ticks) <= 32:
                # If few values => use fixed step=1 (no adaptative step size!)
                self.step = 1
        # Numeric value
        else:
            # Path
            if zctrl.is_path:
                self.format_print = "{}"
            # Integer
            elif zctrl.is_integer:
                # If few values => use fixed step=1 (no adaptative step size!)
                if zctrl.value_range <= 32:
                    self.step = 1
            # Linear Float
            elif not zctrl.is_logarithmic:
                if zctrl.nudge_factor_fine < 0.01:
                    self.format_print = "{:.3f}"
                elif zctrl.nudge_factor_fine < 0.1:
                    self.format_print = "{:.2f}"
                else:
                    self.format_print = "{:.1f}"
            # Logarithmic float => It's calculated on-the-fly depending of the displayed value

        #logging.debug(f"ZCTRL '{zctrl.short_name} ({zctrl.symbol})' = {zctrl.value} ({zctrl.value_min} -> {zctrl.value_max}, {self.step}); {zctrl.labels}; {zctrl.ticks}")
        self.setup_zynpot()

    # --------------------------------------------------------------------------
    # Zynpot Callbacks (rotaries!)
    # --------------------------------------------------------------------------

    def setup_zynpot(self):
        if self.index < zynthian_gui_config.num_zynpots:
            try:
                lib_zyncore.setup_behaviour_zynpot(self.index, self.step)
            except Exception as err:
                logging.error(f"{err}")

    def zynpot_abs(self, val):
        if self.zctrl:
            value = self.zctrl.value_min + val * (self.zctrl.value_range)
            if self.pickup:
                if abs(value - self.zctrl.value) < (self.zctrl.value_max - self.zctrl.value_min) * 0.01:
                    self.pickup = False
                    self.itemconfig(self.graph_pickup, state=tkinter.HIDDEN)
                else:
                    self.refresh_plot_value = True
                    self.itemconfig(self.graph_pickup, start=240 - 300 * val, extent=12)
                    self.itemconfig(self.graph_pickup, state=tkinter.NORMAL)
            else:
                self.zctrl.set_value(self.zctrl.value_min + val * self.zctrl.value_range)

    def zynpot_cb(self, dval):
        if self.zctrl:
            if self.index < zynthian_gui_config.num_zynpots and self.zyngui.zynpot_pr_state[self.index] > 0:
                self.zyngui.zynpot_pr_state[self.index] += 1
                fine = True
            else:
                fine = self.zyngui.get_alt_mode()
            #logging.debug(f"ZCTRL_NUDGE({dval}, fine={fine} => ")
            return self.zctrl.nudge(dval, fine=fine)
        else:
            return False

    # This is used by touch interface
    def nudge(self, dval, fine=False):
        if self.preselection is not None and self.control_screen:
            self.control_screen.zctrl_touch(self.preselection)
        elif self.zctrl:
            return self.zctrl.nudge(dval, fine=fine)
        else:
            return False

    # --------------------------------------------------------------------------
    # Keyboard & Mouse/Touch Callbacks
    # --------------------------------------------------------------------------

    def cb_canvas_push(self, event):
        self.canvas_push_event = event
        self.active_motion_axis = 0  # +1=dragging in y-axis, -1=dragging in x-axis
        self.canvas_motion_y0 = event.y
        self.canvas_motion_x0 = event.x
        self.canvas_motion_dx = 0
        self.press_id = self.after(int(zynthian_gui_config.zynswitch_long_seconds * 1000), self.cb_long_press)
        #logging.debug(f"CONTROL {self.index} PUSH => {self.canvas_push_event} ({self.canvas_motion_x0},{self.canvas_motion_y0})")

    # Knob Bar (setting knob_bar): the sideways drag of a continuous or ticked control sets its value from a scaled
    # bar laid across the main area, above or below the dragged knob, and the value follows the finger along it.
    KNOB_BAR_FINE = 0.1  # share of the range the bar's length covers in fine (alt) mode
    KNOB_BAR_MARGIN = 0.02  # side margins and gap to the knob, as a share of the main area's width
    KNOB_BAR_HEIGHT = 0.36  # the bar's height, as a share of the main area's height (less where there is no room)

    def knob_bar_applies(self):
        z = self.zctrl
        return (zynthian_gui_config.knob_bar == "on" and not self.hidden and z is not None and self.preselection is None
                and not (z.is_toggle or z.is_trigger or z.is_path or z.readonly))

    def knob_bar_position(self, value):
        # Where <value> stands along the bar, 0..1: the control's own taper (linear or logarithmic)
        z = self.zctrl
        if z.value_range == 0:
            return 0.0
        if z.is_logarithmic:
            f = math.log10(max((9 * value - (10 * z.value_min - z.value_max)) / z.value_range, 1e-9))
        else:
            f = (value - z.value_min) / z.value_range
        return min(1.0, max(0.0, f))

    def knob_bar_fraction(self):
        # Where the control's value stands along the bar, 0..1 (the right end is the higher value)
        z = self.zctrl
        if z.ticks:
            n = len(z.ticks)
            if n < 2:
                return 0.0
            i = z.get_value2index()
            return (n - 1 - i if z.range_reversed else i) / (n - 1)
        return self.knob_bar_position(z.value)

    def knob_bar_set(self, frac):
        # Set the control to the value at <frac> along the bar (ticked controls: the nearest tick)
        z = self.zctrl
        frac = min(1.0, max(0.0, frac))
        if z.ticks:
            n = len(z.ticks)
            i = round(frac * (n - 1))
            z.set_value(z.ticks[n - 1 - i if z.range_reversed else i])
        elif z.is_logarithmic:
            z.set_value((z.value_range * 10 ** frac + 10 * z.value_min - z.value_max) / 9)
        else:
            z.set_value(z.value_min + frac * z.value_range)

    def knob_bar_drag(self, event):
        if self.knob_bar_geom is None:
            self.knob_bar_show()
        g = self.knob_bar_geom
        x = event.x + g['kx'] - g['x']  # the finger, on the bar
        length = g['x1'] - g['x0']
        if self.knob_bar_start is None:
            self.knob_bar_start = (x, self.knob_bar_fraction())
        xs, f0 = self.knob_bar_start
        if self.zctrl.ticks or not self.zyngui.get_alt_mode():
            frac = (x - g['x0']) / length  # the finger's place along the bar is the value
        else:
            frac = f0 + (x - xs) / length * self.KNOB_BAR_FINE  # fine: from where the value was, no jump
        self.knob_bar_set(frac)
        self.knob_bar_draw()

    def knob_bar_font(self, size, height):
        # The theme's font at <size>, made smaller until a line fits in <height> px
        font = tkFont.Font(family=zynthian_gui_config.font_family, size=max(MIN_FS, int(size)))
        while font.cget('size') > MIN_FS and font.metrics('linespace') > height:
            font.config(size=font.cget('size') - 1)
        return font

    def knob_bar_show(self):
        # Lay the bar across the main area, above or below the knob (whichever has more room), and draw its scale
        top = self.winfo_toplevel()
        cfg = zynthian_gui_config
        ax = getattr(cfg, 'main_x', 0) or 0
        ay = getattr(cfg, 'main_y', 0) or 0
        aw = getattr(cfg, 'screen_width', 0) or top.winfo_width()
        ah = getattr(cfg, 'screen_height', 0) or top.winfo_height()
        kx, ky = self.winfo_rootx() - top.winfo_rootx(), self.winfo_rooty() - top.winfo_rooty()
        kh = self.winfo_height()
        m = max(2, round(self.KNOB_BAR_MARGIN * aw))
        above, below = ky - ay - 2 * m, ay + ah - ky - kh - 2 * m
        h = max(min(self.KNOB_BAR_HEIGHT * ah, max(above, below)), 0.2 * ah)
        y = ky - m - h if above > below else ky + kh + m
        y = min(max(y, ay), ay + ah - h)
        w = aw - 2 * m
        x = ax + m
        h = int(h)

        if self.knob_bar_canvas is None:
            self.knob_bar_canvas = tkinter.Canvas(top, bd=0, highlightthickness=0, bg=cfg.color_panel_bg)
        c = self.knob_bar_canvas
        c.delete('all')
        fs = cfg.font_size
        self.knob_bar_figure_font = self.knob_bar_font(0.8 * fs, 0.2 * h)
        self.knob_bar_readout_font = self.knob_bar_font(1.3 * fs, 0.28 * h)
        measure = self.knob_bar_figure_font.measure
        gap = measure("  ")
        z = self.zctrl
        if z.ticks:
            ends = (str(z.labels[0]), str(z.labels[-1]))
        else:
            ends = (knob_bar_figure(z.value_min, 2), knob_bar_figure(z.value_max, 2))
        pad = max(max(measure(e) for e in ends) / 2 + 4, m)
        x0, x1 = pad, w - pad
        ry0, ry1 = int(0.42 * h), int(0.56 * h)  # the rail
        major = max(6, int(0.12 * h))
        self.knob_bar_geom = dict(x=x, y=y, w=w, h=h, kx=kx, x0=x0, x1=x1, ry0=ry0, ry1=ry1)

        c.create_rectangle(0, 0, w - 1, h - 1, outline=cfg.color_ctrl_bg_off, width=1, tags='frame')
        c.create_rectangle(x0, ry0, x1, ry1, fill=cfg.color_ctrl_bg_off, width=0, tags='rail')
        c.create_rectangle(x0, ry0, x0, ry1, fill=self.color_graph, width=0, tags='fill')
        for mx, label, is_major, accent in knob_bar_scale(z, self.knob_bar_position, x1 - x0, measure, gap):
            colour = cfg.color_hl if accent else cfg.color_ctrl_tx if is_major else cfg.color_ctrl_tx_off
            length = major if is_major or accent else major // 2
            c.create_line(x0 + mx, ry1, x0 + mx, ry1 + length, fill=colour, width=2 if is_major or accent else 1,
                          tags=('scale', 'mark', 'major' if is_major or accent else 'minor'))
            if label is not None:
                c.create_text(x0 + mx, ry1 + major + 2, text=label, anchor=tkinter.N, fill=colour,
                              font=self.knob_bar_figure_font, tags=('scale', 'figure'))
        c.create_line(x0, ry0 - 0.08 * h, x0, ry1 + 0.04 * h, fill=cfg.color_ctrl_tx, width=3, tags='needle')
        c.create_text(x0, ry0 - 0.1 * h, anchor=tkinter.S, fill=cfg.color_ctrl_tx, font=self.knob_bar_readout_font,
                      tags='readout')
        c.place(x=x, y=y, width=w, height=h)
        tkinter.Misc.tkraise(c)  # over the screen (a canvas's own lift() raises its items)

    def knob_bar_draw(self):
        # The value on the bar: the fill, the needle at the value's x and the value's read-out above it
        g, c = self.knob_bar_geom, self.knob_bar_canvas
        h = g['h']
        vx = g['x0'] + self.knob_bar_fraction() * (g['x1'] - g['x0'])
        z = self.zctrl
        start = g['x0']
        if not z.ticks and not z.is_logarithmic and z.value_min < 0 < z.value_max:
            start = g['x0'] + self.knob_bar_position(0) * (g['x1'] - g['x0'])  # bipolar: the fill grows from 0
        c.coords('fill', min(start, vx), g['ry0'], max(start, vx), g['ry1'])
        c.coords('needle', vx, g['ry0'] - 0.08 * h, vx, g['ry1'] + 0.04 * h)
        self.calculate_plot_values()
        text = str(self.value_print)
        half = self.knob_bar_readout_font.measure(text) / 2 + 2
        c.itemconfig('readout', text=text)
        c.coords('readout', min(max(vx, half), g['w'] - half), g['ry0'] - 0.1 * h)

    def knob_bar_hide(self):
        self.knob_bar_start = None
        self.knob_bar_geom = None
        if self.knob_bar_canvas is not None:
            self.knob_bar_canvas.place_forget()

    def cb_canvas_release(self, event):
        self.knob_bar_hide()
        if self.press_id:
            self.after_cancel(self.press_id)
            self.press_id = None
        else:
            return # Long press already handled
        if self.active_motion_axis == 0:
            if self.canvas_push_event and self.zctrl:
                dts = (event.time - self.canvas_push_event.time) / 1000
                self.canvas_push_event = None
                #logging.debug(f"CONTROL {self.index} RELEASE => {dts}, {motion_rate}")
                # Short-push => toggle/trigger the zcontrol when it has sense
                if dts < zynthian_gui_config.zynswitch_bold_seconds:
                    if self.zctrl.is_toggle:
                        self.zctrl.toggle()
                    elif self.zctrl.is_trigger:
                        self.zctrl.set_value(self.zctrl.value_max)
                    elif self.zctrl.is_path:
                        self.zctrl.nudge(1)
                    elif self.zctrl.ticks:
                        if self.zctrl.value == self.zctrl.value_max:
                            self.zctrl.set_value(self.zctrl.value_min)
                        else:
                            self.zctrl.nudge(1)
                # Bold-push => touch widgets emulates V5 hardware knob-switches
                elif dts < zynthian_gui_config.zynswitch_long_seconds:
                    self.zyngui.cuia_v5_zynpot_switch((self.index, 'B'))

    def cb_long_press(self):
        #logging.debug("Long press")
        self.press_id = None
        # Long-push => touch widgets emulates V5 hardware knob-switches
        self.zyngui.cuia_v5_zynpot_switch((self.index, 'L'))

    def cb_canvas_motion(self, event):
        if self.canvas_push_event:
            dts = (event.time - self.canvas_push_event.time) / 1000
            if dts > 0.1:  # debounce initial touch
                dy = self.canvas_motion_y0 - event.y
                dx = event.x - self.canvas_motion_x0

                # Lock drag to x or y axis only after one has been started
                if self.active_motion_axis == 0:
                    if abs(dy) > self.pixels_per_div:
                        self.active_motion_axis = 1
                    elif abs(dx) > self.pixels_per_div:
                        self.active_motion_axis = -1
                    if self.press_id and self.active_motion_axis:
                        self.after_cancel(self.press_id)
                        self.press_id = None

                if self.zctrl:
                    if self.active_motion_axis == 1:
                        # Y-axis drag active
                        if abs(dy) >= self.pixels_per_div:
                            if self.zctrl.range_reversed:
                                self.nudge(-dy // self.pixels_per_div, self.zyngui.get_alt_mode())
                            else:
                                self.nudge(dy // self.pixels_per_div, self.zyngui.get_alt_mode())
                            self.canvas_motion_y0 = event.y + dy % self.pixels_per_div
                    elif self.active_motion_axis == -1 and self.knob_bar_applies():
                        self.knob_bar_drag(event)
                    elif self.active_motion_axis == -1:
                        # X-axis drag active
                        if abs(dx) >= self.pixels_per_div:
                            if self.zctrl.range_reversed:
                                self.nudge(-dx // self.pixels_per_div, True)
                            else:
                                self.nudge(dx // self.pixels_per_div, True)
                            self.canvas_motion_x0 = event.x + dx % self.pixels_per_div

                elif self.active_motion_axis == -1:
                    # X-axis drag active
                    self.canvas_motion_dx = dx

    def cb_canvas_wheel(self, event):
        if self.zctrl:
            if event.num == 5 or event.delta == -120:
                self.nudge(-1)
            if event.num == 4 or event.delta == 120:
                self.nudge(1)

# ------------------------------------------------------------------------------
