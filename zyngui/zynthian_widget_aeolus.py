# ******************************************************************************
# ZYNTHIAN PROJECT: Zynthian GUI
#
# Zynthian Widget Class for "Aeolus" (pipe organ)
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

import re
import tkinter
import tkinter.font as tkfont

# Zynthian specific modules
from zyngui import zynthian_gui_config
from zyngui import zynthian_widget_base

# ------------------------------------------------------------------------------
# Aeolus widget: the stop jamb of the division (chain) being controlled
# ------------------------------------------------------------------------------
#
# - One tab per aeolus division (chain): the number of divisions depends on the keyboard configuration.
#   Tapping a tab selects that division's chain. The dots count the stops drawn in each division.
# - The stops of the current division, one row per "Stops (n)" control screen, so a row is what the 4 knobs
#   control. The row of the current screen is marked. Tapping a stop draws it in or out.
#   Swell divisions show the swell pedal: drag it to open or close the swell box.
#   When the 4 knobs aren't in a column (V4 layout), a corner mark on the tiles of the current row shows the
#   knob of each stop.
# - Drawn stops are ivory, as on a console. Labels are engraved as usual: flue stops black, reeds red,
#   couplers and tremulant blue.


class zynthian_widget_aeolus(zynthian_widget_base.zynthian_widget_base):

    WOOD = "#1c1712"            # stop jamb
    TAB_CUR = "#2b2620"
    TAB_TX = "#b3a68f"
    IVORY = "#efe6cf"           # drawn stop
    IVORY_EDGE = "#c9bc98"
    SHADOW = "#0b0907"
    OFF_FACE = "#2b2620"        # stop pushed in
    OFF_EDGE = "#3a332b"
    ROW_TX = "#b3a68f"
    ROW_CUR = IVORY

    # Label colors: (drawn, pushed in)
    LABEL_COLORS = {
        "flue": ("#1b1b1b", "#efe6cf"),
        "reed": ("#a3201a", "#ffb4a6"),
        "coupler": ("#1f3d73", "#c4d3f2"),
    }

    REEDS = ("Oboe", "Krumhorn", "Trumpet", "Fagott", "Trombone", "Bombarde")
    FRACTIONS = {"1/3": "⅓", "2/3": "⅔", "3/5": "⅗"}

    SERIF = "DejaVu Serif"
    TAB_SERIF = "FreeSerif"

    def __init__(self, parent):
        super().__init__(parent)
        self.widget_canvas = tkinter.Canvas(self, width=1, height=1, bd=0, highlightthickness=0, bg=self.WOOD)
        self.widget_canvas.pack(fill=tkinter.BOTH, expand=True)
        self.widget_canvas.bind("<ButtonPress-1>", self.on_press)
        self.widget_canvas.bind("<B1-Motion>", self.on_motion)
        self.widget_canvas.bind("<ButtonRelease-1>", self.on_release)

        self.tab_procs = []         # aeolus processors, in chain order
        self.layout_key = None      # (width, height, divisions, current division) of the drawn layout
        self.stops = []             # [(zctrl, face, shadow, name, pitch, kind)] of the current division
        self.stop_states = []       # Drawn (True) / pushed in (False), as drawn
        self.row_items = []         # [(marker, number)] per stops row
        self.row_marks = []         # [[knob corner mark]] per stops row (V4 layout)
        self.stop_marks = []        # Knob corner mark of each stop, or None
        self.cur_row = None
        self.tab_dots = {}          # processor => dots text item
        self.dots_counts = {}
        self.swell = None           # (zctrl, fill item, top, bottom) for swell divisions
        self.swell_value = None
        self.swell_drag = False

    # --------------------------------------------------------------------------
    # Stop names
    # --------------------------------------------------------------------------

    @classmethod
    def split_stop_name(cls, name):
        """'Quintflöte 2 2/3' => ('Quintflöte', "2⅔'"), 'Cymbel VI' => ('Cymbel', 'VI'), 'I+II' => ('I+II', '')"""
        m = re.match(r"^(.*?)\s+(\d+)(?:\s+(\d/\d))?$", name)
        if m:
            return m.group(1), m.group(2) + cls.FRACTIONS.get(m.group(3), "") + "'"
        m = re.match(r"^(.*?)\s+([IVX]+)$", name)
        if m:
            return m.group(1), m.group(2)
        return name, ""

    @classmethod
    def stop_kind(cls, name):
        if "+" in name or name == "Tremulant":
            return "coupler"
        if name.split()[0] in cls.REEDS:
            return "reed"
        return "flue"

    @staticmethod
    def split_two_lines(text):
        """Most balanced break of text in 2 lines, at a space or after a hyphen. None if it can't break."""
        best = None
        for i, ch in enumerate(text):
            if ch == " ":
                lines = (text[:i], text[i + 1:])
            elif ch == "-" and 0 < i < len(text) - 1:
                lines = (text[:i + 1], text[i + 1:])
            else:
                continue
            if best is None or max(map(len, lines)) < max(map(len, best)):
                best = lines
        return best

    @staticmethod
    def get_knob_corners():
        """Corner (top, left) of each knob's controller, or None if the knobs are in a single column (Z2)"""
        ctrl_pos = zynthian_gui_config.layout['ctrl_pos']
        rows = {pos[0] for pos in ctrl_pos}
        cols = {pos[1] for pos in ctrl_pos}
        if len(cols) < 2:
            return None
        return [(pos[0] == min(rows), pos[1] == min(cols)) for pos in ctrl_pos]

    def get_stop_rows(self, processor):
        """Stop names of the processor's division, one list per 'Stops (n)' control screen"""
        screens = processor.engine.instrument[processor.division]["ctrl_screens"]
        return [names for title, names in screens if title.startswith("Stops")]

    # --------------------------------------------------------------------------
    # Drawing
    # --------------------------------------------------------------------------

    @staticmethod
    def round_rect_points(x0, y0, x1, y1, r):
        # Points of the straight sides are doubled so the smoothed polygon keeps them straight
        return (x0 + r, y0, x0 + r, y0, x1 - r, y0, x1 - r, y0, x1, y0,
                x1, y0 + r, x1, y0 + r, x1, y1 - r, x1, y1 - r, x1, y1,
                x1 - r, y1, x1 - r, y1, x0 + r, y1, x0 + r, y1, x0, y1,
                x0, y1 - r, x0, y1 - r, x0, y0 + r, x0, y0 + r, x0, y0)

    def round_rect(self, x0, y0, x1, y1, r, **kwargs):
        return self.widget_canvas.create_polygon(self.round_rect_points(x0, y0, x1, y1, r), smooth=True, **kwargs)

    @staticmethod
    def fit_font(family, size, slant, texts, width, weight="bold"):
        """Font with the biggest size (<= size) that fits all the texts in width"""
        while True:
            font = tkfont.Font(family=family, size=-size, slant=slant, weight=weight)
            if size <= 8 or all(font.measure(t) <= width for t in texts):
                return font
            size -= 1

    def get_layout_key(self):
        return (self.width, self.height, tuple(p.id for p in self.tab_procs), self.processor.id)

    def draw(self):
        canvas = self.widget_canvas
        canvas.delete("all")
        self.stops = []
        self.stop_states = []
        self.row_items = []
        self.row_marks = []
        self.stop_marks = []
        self.cur_row = None
        self.tab_dots = {}
        self.dots_counts = {}
        self.swell = None
        self.swell_value = None

        w, h = self.width, self.height
        fs = zynthian_gui_config.font_size

        # Division tabs, in chain order, so LEFT/RIGHT (previous/next chain) move to the tab on that side
        tab_h = int(2.5 * fs)
        procs = self.tab_procs
        tab_w = w / len(procs)
        # FreeSerif is narrower than DejaVu Serif: bigger labels fit in 4 tabs.
        # When the names don't fit at a readable size, only the division number (III, II, I, P).
        tab_labels = [proc.engine.divisions[proc.division] for proc in procs]
        tab_font = self.fit_font(self.TAB_SERIF, int(1.3 * fs), "roman", tab_labels, tab_w - 0.6 * fs)
        if abs(tab_font.cget("size")) < fs:
            tab_labels = [label.split()[0] if " " in label else label[0] for label in tab_labels]
            tab_font = self.fit_font(self.TAB_SERIF, int(1.3 * fs), "roman", tab_labels, tab_w - 0.6 * fs)
        dots_font = (zynthian_gui_config.font_family, -int(0.9 * fs))
        for i, proc in enumerate(procs):
            x0 = i * tab_w
            cur = proc == self.processor
            tag = f"tab:{proc.id}"
            canvas.create_rectangle(x0, 0, x0 + tab_w, tab_h, width=0,
                                    fill=self.TAB_CUR if cur else self.WOOD, tags=tag)
            if cur:
                canvas.create_rectangle(x0 + 12, tab_h - 4, x0 + tab_w - 12, tab_h - 1, width=0,
                                        fill=self.IVORY, tags=tag)
            canvas.create_text(x0 + tab_w / 2, tab_h / 2, text=tab_labels[i],
                               font=tab_font, fill=zynthian_gui_config.color_tx if cur else self.TAB_TX, tags=tag)
            self.tab_dots[proc] = canvas.create_text(x0 + 6, -int(0.2 * fs), anchor=tkinter.NW, text="", font=dots_font,
                                                     fill=self.IVORY if cur else self.TAB_TX, tags=tag)

        # Swell pedal, only in the swell divisions
        swell_zctrl = self.processor.controllers_dict.get("Swell")
        swell_w = int(1.8 * fs) if swell_zctrl else 0

        # Stops: one row per control screen, always sized for 4 rows so the tiles don't change between divisions
        rows = self.get_stop_rows(self.processor)
        gx0, gy0 = int(1.6 * fs), tab_h + int(0.6 * fs)
        gx1, gy1 = w - int(0.6 * fs) - swell_w, h - int(0.5 * fs)
        row_h = (gy1 - gy0) / 4
        col_w = (gx1 - gx0) / 4
        pad = max(3, int(0.3 * fs))
        tile_w = col_w - 2 * pad
        tile_h = row_h - 2 * pad
        radius = max(4, int(0.5 * fs))

        stop_names = [name for row in rows for name in row]
        labels = [self.split_stop_name(name) for name in stop_names]
        name_size = min(int(0.38 * tile_h), int(1.1 * fs))
        text_w = tile_w - 2 * pad
        # Names that don't fit in 1 line at a readable size are broken in 2 lines
        one_line_font = tkfont.Font(family=self.SERIF, size=-max(8, int(0.8 * name_size)), weight="bold")
        name_lines = {}
        for label, pitch in labels:
            lines = None
            if one_line_font.measure(label) > text_w:
                lines = self.split_two_lines(label)
            name_lines[label] = lines or (label,)
        if any(len(lines) > 1 for lines in name_lines.values()):
            # 2 lines and the pitch must fit in the tile
            name_size = min(name_size, int(tile_h / 3.4))
        name_font = self.fit_font(self.SERIF, name_size, "roman",
                                  [line for lines in name_lines.values() for line in lines], text_w)
        knob_corners = self.get_knob_corners()
        mark_size = max(6, int(0.7 * fs))
        mark_in = max(2, radius // 2)
        coupler_font = tkfont.Font(family=self.SERIF, size=name_font.cget("size"), slant="italic", weight="bold")
        pitch_font = tkfont.Font(family=self.SERIF, size=-int(0.85 * abs(name_font.cget("size"))), weight="bold")

        row_font = (zynthian_gui_config.font_family, -int(0.7 * fs))
        number_font = tkfont.Font(family=self.SERIF, size=-int(0.9 * fs), weight="bold")
        for r, row in enumerate(rows):
            y0 = gy0 + r * row_h
            # A thick bar, with the row number over it
            marker = self.round_rect(pad, y0 + pad, gx0 - 1, y0 + row_h - pad, max(3, pad), width=0,
                                     fill=self.WOOD)
            number = canvas.create_text((pad + gx0 - 1) / 2, y0 + row_h / 2, text=str(r + 1),
                                        font=number_font, fill=self.ROW_TX)

            # Tapping the row number selects its control page: the knobs drive that row
            canvas.addtag_withtag(f"row:{r}", marker)
            canvas.addtag_withtag(f"row:{r}", number)

            self.row_items.append((marker, number))
            self.row_marks.append([])
            for c, name in enumerate(row):
                zctrl = self.processor.controllers_dict.get(name)
                if zctrl is None:
                    continue
                label, pitch = self.split_stop_name(name)
                kind = self.stop_kind(name)
                x0 = gx0 + c * col_w + pad
                ty0 = y0 + pad
                tag = f"stop:{len(self.stops)}"
                shadow = self.round_rect(x0 + 2, ty0 + 3, x0 + tile_w + 2, ty0 + tile_h + 3, radius,
                                         fill=self.SHADOW, outline="", tags=tag)
                face = self.round_rect(x0, ty0, x0 + tile_w, ty0 + tile_h, radius, tags=tag)
                cx = x0 + tile_w / 2
                font = coupler_font if kind == "coupler" else name_font
                lines = name_lines[label]
                text = "\n".join(lines)
                if pitch:
                    name_y, pitch_y = (0.36, 0.80) if len(lines) > 1 else (0.40, 0.74)
                    name_item = canvas.create_text(cx, ty0 + name_y * tile_h, text=text, font=font,
                                                   justify=tkinter.CENTER, tags=tag)
                    pitch_item = canvas.create_text(cx, ty0 + pitch_y * tile_h, text=pitch, font=pitch_font, tags=tag)
                else:
                    name_item = canvas.create_text(cx, ty0 + 0.5 * tile_h, text=text, font=font,
                                                   justify=tkinter.CENTER, tags=tag)
                    pitch_item = None
                # Corner mark of the knob that controls the stop, shown in the current row
                mark = None
                if knob_corners and c < len(knob_corners):
                    top, left = knob_corners[c]
                    mx = x0 + mark_in if left else x0 + tile_w - mark_in
                    my = ty0 + mark_in if top else ty0 + tile_h - mark_in
                    dx = mark_size if left else -mark_size
                    dy = mark_size if top else -mark_size
                    mark = canvas.create_polygon(mx, my, mx + dx, my, mx, my + dy, width=0,
                                                 state=tkinter.HIDDEN, tags=tag)
                    self.row_marks[-1].append(mark)
                self.stops.append((zctrl, face, shadow, name_item, pitch_item, kind))
                self.stop_marks.append(mark)
                self.stop_states.append(None)

        if swell_zctrl:
            sx0, sx1 = w - swell_w, w - int(0.6 * fs)
            sy0, sy1 = gy0 + pad, gy1 - int(1.4 * fs)
            # The touch area is wider than the gauge
            canvas.create_rectangle(sx0 - pad, sy0 - pad, w, sy1 + pad, width=0, fill=self.WOOD, tags="swell")
            self.round_rect(sx0, sy0, sx1, sy1, 4, fill=self.SHADOW, outline=self.OFF_EDGE, tags="swell")
            fill = canvas.create_rectangle(sx0 + 2, sy1 - 2, sx1 - 2, sy1 - 2, width=0,
                                           fill=self.LABEL_COLORS["flue"][1], tags="swell")
            canvas.create_text((sx0 + sx1) / 2, gy1 - 0.6 * fs, text="Sw", font=row_font, fill=self.TAB_TX)
            self.swell = (swell_zctrl, fill, sy0 + 2, sy1 - 2)

    def update_stops(self):
        canvas = self.widget_canvas
        for i, (zctrl, face, shadow, name_item, pitch_item, kind) in enumerate(self.stops):
            drawn = zctrl.value != zctrl.value_min
            if drawn == self.stop_states[i]:
                continue
            self.stop_states[i] = drawn
            color = self.LABEL_COLORS[kind][0 if drawn else 1]
            if drawn:
                canvas.itemconfig(face, fill=self.IVORY, outline=self.IVORY_EDGE)
                canvas.itemconfig(shadow, state=tkinter.NORMAL)
            else:
                canvas.itemconfig(face, fill=self.OFF_FACE, outline=self.OFF_EDGE)
                canvas.itemconfig(shadow, state=tkinter.HIDDEN)
            canvas.itemconfig(name_item, fill=color)
            if pitch_item:
                canvas.itemconfig(pitch_item, fill=color)
            if self.stop_marks[i]:
                canvas.itemconfig(self.stop_marks[i], fill=color)

    def update_row(self):
        row = self.processor.current_screen_index
        if row == self.cur_row:
            return
        canvas = self.widget_canvas
        for r, (marker, number) in enumerate(self.row_items):
            cur = r == row
            canvas.itemconfig(marker, fill=self.ROW_CUR if cur else self.WOOD)
            canvas.itemconfig(number, fill=self.WOOD if cur else self.ROW_TX)
            for mark in self.row_marks[r]:
                canvas.itemconfig(mark, state=tkinter.NORMAL if cur else tkinter.HIDDEN)
        self.cur_row = row

    def update_dots(self):
        for proc, item in self.tab_dots.items():
            count = sum(1 for zctrl in proc.controllers_dict.values() if zctrl.graph_path and zctrl.value)
            if count != self.dots_counts.get(proc):
                self.dots_counts[proc] = count
                self.widget_canvas.itemconfig(item, text="•" * count)

    def update_swell(self):
        if not self.swell:
            return
        zctrl, fill, top, bottom = self.swell
        if zctrl.value == self.swell_value:
            return
        self.swell_value = zctrl.value
        rel = (zctrl.value - zctrl.value_min) / (zctrl.value_max - zctrl.value_min)
        x0, _, x1, _ = self.widget_canvas.coords(fill)
        self.widget_canvas.coords(fill, x0, bottom - rel * (bottom - top), x1, bottom)

    def refresh_gui(self):
        if self.processor is None or self.width < 10 or self.height < 10:
            return
        key = self.get_layout_key()
        if key != self.layout_key:
            self.layout_key = key
            self.draw()
        self.update_stops()
        self.update_row()
        self.update_dots()
        self.update_swell()

    # --------------------------------------------------------------------------
    # GUI events
    # --------------------------------------------------------------------------

    def on_size(self, event):
        if super().on_size(event):
            self.layout_key = None

    def set_processor(self, processor):
        if processor != self.processor:
            self.layout_key = None
        super().set_processor(processor)
        # The control view sets the processor every time it shows the widget, so the tabs follow chains
        # added, removed or moved meanwhile, without checking the chain order on every refresh
        chain_order = list(zynthian_gui_config.zyngui.chain_manager.chains)
        self.tab_procs = sorted(processor.engine.processors,
                                key=lambda p: chain_order.index(p.chain_id) if p.chain_id in chain_order else len(chain_order))

    def get_monitors(self):
        pass

    def set_swell_from_y(self, y):
        zctrl, fill, top, bottom = self.swell
        rel = min(1.0, max(0.0, (bottom - y) / (bottom - top)))
        zctrl.set_value(zctrl.value_min + rel * (zctrl.value_max - zctrl.value_min))
        self.update_swell()

    def on_press(self, event):
        canvas = self.widget_canvas
        for item in reversed(canvas.find_overlapping(event.x, event.y, event.x, event.y)):
            for tag in canvas.gettags(item):
                if tag == "swell" and self.swell:
                    self.swell_drag = True
                    self.set_swell_from_y(event.y)
                    return
                if tag.startswith("stop:"):
                    self.stops[int(tag[5:])][0].toggle()
                    self.update_stops()
                    return
                if tag.startswith("row:"):
                    self.show_page(int(tag[4:]))
                    return
                if tag.startswith("tab:"):
                    proc_id = int(tag[4:])
                    if proc_id != self.processor.id:
                        for proc in self.processor.engine.processors:
                            if proc.id == proc_id:
                                self.zyngui.chain_control(proc.chain_id, proc)
                                break
                    return

    def show_page(self, screen_index):
        """Select a control page of this processor in the control view, so the knobs drive it"""
        ctrl = self.zyngui_control
        # list_data entries for processor pages: (group, i, title, processor, screen_index)
        for i, data in enumerate(ctrl.list_data):
            if len(data) >= 5 and data[1] is not None and data[1] >= 0 \
                    and data[3] is self.processor and data[4] == screen_index:
                ctrl.select(i)
                return

    def on_motion(self, event):
        if self.swell_drag and self.swell:
            self.set_swell_from_y(event.y)

    def on_release(self, event):
        self.swell_drag = False

# ------------------------------------------------------------------------------
