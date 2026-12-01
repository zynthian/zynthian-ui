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
from zyngine import zynthian_position_law as position_law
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
            elif self.zctrl.position_law:
                self.value_plot = position_law.scale_position(self.zctrl.position_law, self.zctrl.value)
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
        # a title of words with a unit symbol (plugin-hostd's "Trim dB") is not split at its case changes ("d B")
        self.set_text(self.label_title, title, self.title_width, self.title_height,
                      getattr(self.zctrl, "camel_title", True))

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

    def cb_canvas_release(self, event):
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

# A UI look that draws the controller with Tk and PIL (docs/ui-look-vintage.md) takes the class's name here, so every
# screen importing zynthian_gui_controller gets the look's; stock leaves the class above as it is.
if zynthian_gui_config.ui_look != "stock":
    from zyngui.zynthian_gui_controller_tk import tk_look
    zynthian_gui_controller = tk_look(zynthian_gui_controller)
