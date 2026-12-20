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

import math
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
#   Swell divisions show a 4th row with the swell controls (swell box, tremulant frequency & amplitude), one line
#   each, legend at left and horizontal bar at right: drag the bars to change the value.
#   When the 4 knobs aren't in a column (V4 layout), a corner mark on the tiles of the current row shows the
#   knob of each stop.
# - The "Audio" control screens of the division's audio section show the spatial model of the division instead (see draw_map): where each
#   division sounds around the listener and how much direct sound, reflections and reverb it sends, with a bar
#   per controller. Drag on the map to move the current division around the listener.
#   Tapping the current division's tab switches between the stops and the spatial model.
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

    REVERB_FILL = "#5a4632"     # Room fill with the reverb send at maximum

    # Bar legends: controller => label
    BAR_LABELS = {"Swell": "Swell", "Trem Freq": "Trem Freq", "Trem Amp": "Trem Amp."}

    # Controllers of an aeolus audio section, as zynthian names them
    SPACE_CTRLS = ("Azimuth", "Width", "Direct", "Reflect", "Reverb")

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
        self.row_items = []         # [(screen index, marker, number)] per row of controllers
        self.row_marks = []         # [[knob corner mark]] per stops row (V4 layout)
        self.stop_marks = []        # Knob corner mark of each stop, or None
        self.cur_row = None
        self.tab_dots = {}          # processor => dots text item
        self.dots_counts = {}
        self.bars = []              # [(zctrl, fill item, left, right)] of the swell controls row
        self.bar_values = []        # Value of each bar, as drawn
        self.bar_drag = None        # Index of the bar being dragged
        self.bar_legends = []       # [(screen index, legend item)]
        self.space_values = None    # Spatial controller values of all divisions, as drawn
        self.map_geometry = None    # (center x, center y, size) of the spatial map
        self.map_drag = False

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

    def get_swell_row(self, processor):
        """Controller names of the 'Swell' control screen, empty if the division has no swell"""
        screens = processor.engine.instrument[processor.division]["ctrl_screens"]
        for title, names in screens:
            if title == "Swell":
                return names
        return []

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

    def is_space_screen(self, title):
        """True for the division's audio section screens, not for the global audio screen (first chain only)"""
        return title.startswith("Audio") and any(zctrl.symbol in self.SPACE_CTRLS
                                                 for zctrl in self.processor.ctrl_screens_dict[title])

    def get_view(self):
        """'space' for the division's audio section screens, 'stops' for the rest"""
        screens = list(self.processor.ctrl_screens_dict)
        index = self.processor.current_screen_index
        if 0 <= index < len(screens) and self.is_space_screen(screens[index]):
            return "space"
        return "stops"

    def get_layout_key(self):
        return (self.width, self.height, tuple(p.id for p in self.tab_procs), self.processor.id, self.get_view())

    def draw_row_marker(self, screen_index, x0, y0, x1, y1, text, font, pad):
        """A thick bar with the row number over it. Tapping it selects its control page: the knobs drive that row"""
        canvas = self.widget_canvas
        tag = f"row:{screen_index}"
        marker = self.round_rect(x0, y0, x1, y1, max(3, pad), width=0, fill=self.WOOD, tags=tag)
        number = canvas.create_text((x0 + x1) / 2, (y0 + y1) / 2, text=text, font=font, fill=self.ROW_TX, tags=tag)
        self.row_items.append((screen_index, marker, number))
        self.row_marks.append([])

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
        self.bars = []
        self.bar_values = []
        self.bar_drag = None
        self.bar_legends = []
        self.space_values = None
        self.map_geometry = None
        self.map_drag = False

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

        if self.get_view() == "space":
            self.draw_space(tab_h)
            return

        # Stops: one row per control screen, always sized for 4 rows so the tiles don't change between divisions.
        # Swell divisions add a row with the swell controls, after the stops, as its control screen.
        rows = self.get_stop_rows(self.processor)
        bar_names = [name for name in self.get_swell_row(self.processor) if name in self.processor.controllers_dict]
        gx0, gy0 = int(1.6 * fs), tab_h + int(0.6 * fs)
        gx1, gy1 = w - int(0.6 * fs), h - int(0.5 * fs)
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

        number_font = tkfont.Font(family=self.SERIF, size=-int(0.9 * fs), weight="bold")
        for r in range(len(rows) + (1 if bar_names else 0)):
            y0 = gy0 + r * row_h
            self.draw_row_marker(r, pad, y0 + pad, gx0 - 1, y0 + row_h - pad, str(r + 1), number_font, pad)
            if r == len(rows):
                bx0, by0, bx1, by1 = gx0 + pad, y0 + pad, gx1 - pad, y0 + row_h - pad
                line_h = (by1 - by0 - pad) / len(bar_names)
                labels = [self.BAR_LABELS.get(name, name) for name in bar_names]
                font = self.fit_font(self.SERIF, min(name_size, int(0.75 * line_h)), "roman", labels, (bx1 - bx0) / 3)
                self.draw_bars(r, bar_names, bx0, by0, bx1, pad, radius, font, max(map(font.measure, labels)),
                               line_h)
                continue
            for c, name in enumerate(rows[r]):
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

    def draw_bars(self, screen_index, names, x0, y0, x1, pad, radius, font, label_w, line_h):
        """A tile with a line per controller, its legend at left and a horizontal bar at right.
        Controllers with a symmetric range (Azimuth) fill the bar from its center."""
        canvas = self.widget_canvas
        self.round_rect(x0, y0, x1, y0 + len(names) * line_h + pad, radius, fill=self.OFF_FACE, outline=self.OFF_EDGE)
        bx0, bx1 = x0 + 4 * pad + label_w, x1 - 2 * pad
        bar_h = max(6, min(int(0.6 * line_h), int(0.8 * zynthian_gui_config.font_size)))
        for i, name in enumerate(names):
            zctrl = self.processor.controllers_dict[name]
            tag = f"bar:{len(self.bars)}"
            ly0 = y0 + pad / 2 + i * line_h
            cy = ly0 + line_h / 2
            # The whole line is the touch area
            canvas.create_rectangle(x0 + pad, ly0, x1 - pad, ly0 + line_h, width=0, fill=self.OFF_FACE, tags=tag)
            legend = canvas.create_text(x0 + 2 * pad, cy, text=self.BAR_LABELS.get(name, name), font=font,
                                        fill=self.ROW_TX, anchor=tkinter.W, tags=tag)
            self.bar_legends.append((screen_index, legend))
            by0, by1 = cy - bar_h / 2, cy + bar_h / 2
            self.round_rect(bx0, by0, bx1, by1, min(4, bar_h // 2), fill=self.SHADOW, outline=self.OFF_EDGE, tags=tag)
            left, right = bx0 + 2, bx1 - 2
            if zctrl.value_min == -zctrl.value_max:
                zero = (left + right) / 2
                canvas.create_line(zero, by0 - 2, zero, by1 + 2, fill=self.ROW_TX, tags=tag)
            else:
                zero = left
            fill = canvas.create_rectangle(zero, by0 + 2, zero, by1 - 2, width=0, fill=self.IVORY, tags=tag)
            self.bars.append((zctrl, fill, left, right, zero))
            self.bar_values.append(None)

    # --------------------------------------------------------------------------
    # Spatial model
    # --------------------------------------------------------------------------
    #
    # Aeolus renders each audio section (one per division in the default instrument) in Ambisonics B-format:
    # - The division's pipes are spread over 4 channels, panned in a stereo front: Width spreads them up to
    #   about 41 degrees to each side.
    # - Azimuth rotates the whole section (direct sound and reflections) around the listener: 0 is the front,
    #   +-0.5 the back, positive to the right.
    # - Direct, Reflect and Reverb are the levels of the direct sound, of the early reflections (diffuse, about
    #   60 degrees to each side of the source) and of the send to the global reverb.
    # The map is the church seen from above, with the listener at the center facing up: each division is an arc
    # of 4 pipes on its own ring (the rings only separate the divisions: aeolus has no distance).
    # The current division shows its direct sound ray, its reflections near the walls, and fills the room with
    # its reverb.

    @staticmethod
    def pan_angle(width, spread):
        """Angle (degrees) of a channel panned by aeolus with this width (Asection::process), spread 0.45 or 0.25"""
        g = spread * width
        s = 0.5 + g * (1 - g)
        d = g - 0.5
        return math.degrees(math.atan2(s + d, s - d))

    @staticmethod
    def mix(c0, c1, t):
        """Color between c0 (t=0) and c1 (t=1)"""
        t = min(1.0, max(0.0, t))
        a = [int(c0[i:i + 2], 16) for i in (1, 3, 5)]
        b = [int(c1[i:i + 2], 16) for i in (1, 3, 5)]
        return "#" + "".join(f"{round(x + (y - x) * t):02x}" for x, y in zip(a, b))

    @staticmethod
    def rel(zctrl):
        return (zctrl.value - zctrl.value_min) / (zctrl.value_max - zctrl.value_min)

    def get_audio_screens(self):
        """[(screen index, controller names)] of the division's audio sections screens ('Audio (1)', 'Audio (2)')"""
        index = list(self.processor.ctrl_screens_dict)
        screens = []
        for title, names in self.processor.engine.instrument[self.processor.division]["ctrl_screens"]:
            names = [name for name in names if name in self.SPACE_CTRLS and name in self.processor.controllers_dict]
            if title.startswith("Audio") and names and title in index:
                screens.append((index.index(title), names))
        return screens

    def draw_space(self, tab_h):
        canvas = self.widget_canvas
        w, h = self.width, self.height
        fs = zynthian_gui_config.font_size
        pad = max(3, int(0.3 * fs))
        radius = max(4, int(0.5 * fs))
        gy0, gy1 = tab_h + int(0.6 * fs), h - int(0.5 * fs)

        # Map, a square at left
        size = min(gy1 - gy0, int(0.58 * w))
        cx, cy = pad + size / 2, (gy0 + gy1) / 2
        canvas.create_rectangle(pad, cy - size / 2, pad + size, cy + size / 2, width=0, fill=self.WOOD, tags="map")
        self.map_geometry = (cx, cy, size)

        # Controllers at right, one tile per control screen, with its row marker
        screens = self.get_audio_screens()
        if not screens:
            return
        px0, px1 = pad + size + 2 * pad, w - int(0.6 * fs)
        mw = int(1.6 * fs)
        nlines = sum(len(names) for _, names in screens)
        line_h = (gy1 - gy0 - 2 * pad * len(screens)) / nlines
        labels = [self.BAR_LABELS.get(name, name) for _, names in screens for name in names]
        font = self.fit_font(self.SERIF, min(int(1.1 * fs), int(0.6 * line_h)), "roman", labels,
                             (px1 - px0 - mw) / 2.5)
        label_w = max(map(font.measure, labels))
        number_font = tkfont.Font(family=self.SERIF, size=-int(0.9 * fs), weight="bold")
        y = gy0
        for n, (screen_index, names) in enumerate(screens):
            th = len(names) * line_h + pad
            self.draw_row_marker(screen_index, px0, y, px0 + mw - pad, y + th, str(n + 1), number_font, pad)
            self.draw_bars(screen_index, names, px0 + mw, y, px1, pad, radius, font, label_w, line_h)
            y += th + pad

    def get_space_values(self):
        values = []
        for proc in self.tab_procs:
            for name in self.SPACE_CTRLS:
                zctrl = proc.controllers_dict.get(name)
                values.append(zctrl.value if zctrl else None)
        return tuple(values)

    def update_space(self):
        if not self.map_geometry:
            return
        values = self.get_space_values()
        if values != self.space_values:
            self.space_values = values
            self.draw_map()

    def draw_map(self):
        canvas = self.widget_canvas
        canvas.delete("dyn")
        cx, cy, size = self.map_geometry
        tags = ("dyn", "map")

        def point(theta, r):
            """Map point at theta degrees clockwise from the front (up), at distance r from the listener"""
            a = math.radians(theta)
            return cx + r * math.sin(a), cy - r * math.cos(a)

        def arc(r, theta0, theta1, **kwargs):
            # Tk arcs: degrees counterclockwise from the right
            return canvas.create_arc(cx - r, cy - r, cx + r, cy + r, start=90 - theta1, extent=theta1 - theta0,
                                     style=tkinter.ARC, tags=tags, **kwargs)

        cur = self.processor
        reflect = self.rel(cur.controllers_dict["Reflect"]) if "Reflect" in cur.controllers_dict else 0
        reverb = self.rel(cur.controllers_dict["Reverb"]) if "Reverb" in cur.controllers_dict else 0

        # The room: its fill is the reverb send, its walls the reflections
        half = 0.47 * size
        self.round_rect(cx - half, cy - half, cx + half, cy + half, max(4, int(0.04 * size)), tags=tags,
                        fill=self.mix(self.WOOD, self.REVERB_FILL, reverb),
                        outline=self.mix(self.OFF_EDGE, self.IVORY_EDGE, reflect), width=2)

        # Divisions, the current one at last (on top)
        procs = [p for p in self.tab_procs if p != cur] + [cur]
        label_font = tkfont.Font(family=self.TAB_SERIF, size=-max(9, int(0.06 * size)), weight="bold")
        for proc in procs:
            zaz = proc.controllers_dict.get("Azimuth")
            zwidth = proc.controllers_dict.get("Width")
            zdirect = proc.controllers_dict.get("Direct")
            if not (zaz and zwidth and zdirect):
                continue
            is_cur = proc == cur
            theta = 360 * zaz.value
            direct = self.rel(zdirect)
            outer = self.pan_angle(zwidth.value, 0.45)
            inner = self.pan_angle(zwidth.value, 0.25)
            r = size * (0.17 + 0.065 * min(proc.division, 3))

            if is_cur:
                # Reflections: 2 wave fronts near the walls, about 60 degrees to each side of the source
                if reflect > 0:
                    color = self.mix(self.WOOD, self.IVORY_EDGE, 0.25 + 0.75 * reflect)
                    for rr, k in ((0.40, 1.0), (0.44, 0.6)):
                        arc(rr * size, theta - 62, theta + 62, outline=self.mix(self.WOOD, color, k),
                            width=max(1, round(1 + 5 * reflect * k)))
                # Ring and direct sound ray
                canvas.create_oval(cx - r, cy - r, cx + r, cy + r, outline=self.OFF_EDGE, dash=(2, 4), tags=tags)
                x, y = point(theta, r)
                x1, y1 = point(theta, 0.05 * size)
                canvas.create_line(x, y, x1, y1, fill=self.mix(self.WOOD, self.IVORY, 0.3 + 0.7 * direct),
                                   width=max(1, round(1 + 4 * direct)), dash=(6, 4), arrow=tkinter.LAST,
                                   arrowshape=(8, 10, 4), tags=tags)
                front = self.IVORY
                pipe_color = self.mix(self.OFF_FACE, self.IVORY, 0.35 + 0.65 * direct)
            else:
                front = self.OFF_EDGE
                pipe_color = self.mix(self.OFF_FACE, self.TAB_TX, 0.3 + 0.5 * direct)

            # The division's front, from its left (t3) to its right (t0) channel, and its 4 pipes
            if outer > 0.5:
                arc(r, theta - outer, theta + outer, outline=front, width=3 if is_cur else 2)
            pr = size * (0.012 + 0.014 * direct) * (1 if is_cur else 0.8)
            for a in (-outer, -inner, inner, outer):
                x, y = point(theta + a, r)
                canvas.create_oval(x - pr, y - pr, x + pr, y + pr, fill=pipe_color,
                                   outline=self.SHADOW, tags=tags)
            # Division number, after the right end of the front
            label = proc.engine.divisions[proc.division]
            label = label.split()[0] if " " in label else label[0]
            offset = math.degrees((pr + 0.7 * label_font.measure(label)) / r)
            x, y = point(theta + outer + offset, r)
            canvas.create_text(x, y, text=label, font=label_font, fill=self.IVORY if is_cur else self.TAB_TX,
                               tags=tags)

        # The listener, facing the front
        hr = 0.035 * size
        canvas.create_polygon(cx - 0.45 * hr, cy - 0.8 * hr, cx, cy - 1.6 * hr, cx + 0.45 * hr, cy - 0.8 * hr,
                              fill=self.TAB_TX, outline="", tags=tags)
        canvas.create_oval(cx - hr, cy - hr, cx + hr, cy + hr, fill=self.TAB_TX, outline=self.SHADOW, tags=tags)

    def set_azimuth_from_xy(self, x, y):
        zctrl = self.processor.controllers_dict.get("Azimuth")
        if zctrl is None or not self.map_geometry:
            return
        cx, cy, size = self.map_geometry
        if abs(x - cx) < 0.04 * size and abs(y - cy) < 0.04 * size:
            return
        theta = math.atan2(x - cx, cy - y) / (2 * math.pi)
        zctrl.set_value(min(zctrl.value_max, max(zctrl.value_min, theta)))
        self.update_bars()
        self.update_space()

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
        for (screen_index, marker, number), marks in zip(self.row_items, self.row_marks):
            cur = screen_index == row
            canvas.itemconfig(marker, fill=self.ROW_CUR if cur else self.WOOD)
            canvas.itemconfig(number, fill=self.WOOD if cur else self.ROW_TX)
            for mark in marks:
                canvas.itemconfig(mark, state=tkinter.NORMAL if cur else tkinter.HIDDEN)
        for screen_index, legend in self.bar_legends:
            canvas.itemconfig(legend, fill=self.IVORY if screen_index == row else self.ROW_TX)
        self.cur_row = row

    def update_dots(self):
        for proc, item in self.tab_dots.items():
            count = sum(1 for zctrl in proc.controllers_dict.values() if zctrl.graph_path and zctrl.value)
            if count != self.dots_counts.get(proc):
                self.dots_counts[proc] = count
                self.widget_canvas.itemconfig(item, text="•" * count)

    def update_bars(self):
        for i, (zctrl, fill, left, right, zero) in enumerate(self.bars):
            if zctrl.value == self.bar_values[i]:
                continue
            self.bar_values[i] = zctrl.value
            x = left + self.rel(zctrl) * (right - left)
            _, y0, _, y1 = self.widget_canvas.coords(fill)
            self.widget_canvas.coords(fill, min(x, zero), y0, max(x, zero), y1)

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
        self.update_bars()
        self.update_space()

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

    def set_bar_from_x(self, i, x):
        zctrl, fill, left, right, zero = self.bars[i]
        rel = min(1.0, max(0.0, (x - left) / (right - left)))
        zctrl.set_value(zctrl.value_min + rel * (zctrl.value_max - zctrl.value_min))
        self.update_bars()

    def on_press(self, event):
        canvas = self.widget_canvas
        for item in reversed(canvas.find_overlapping(event.x, event.y, event.x, event.y)):
            for tag in canvas.gettags(item):
                if tag == "map":
                    self.map_drag = True
                    self.set_azimuth_from_xy(event.x, event.y)
                    return
                if tag.startswith("bar:"):
                    self.bar_drag = int(tag[4:])
                    self.set_bar_from_x(self.bar_drag, event.x)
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
                    if proc_id == self.processor.id:
                        self.toggle_view()
                    else:
                        for proc in self.processor.engine.processors:
                            if proc.id == proc_id:
                                self.zyngui.chain_control(proc.chain_id, proc)
                                break
                    return

    def toggle_view(self):
        """Switch between the stops and the spatial model, selecting the first control page of the other one"""
        screens = list(self.processor.ctrl_screens_dict)
        want_space = self.get_view() != "space"
        for i, title in enumerate(screens):
            if self.is_space_screen(title) == want_space:
                self.show_page(i)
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
        if self.bar_drag is not None:
            self.set_bar_from_x(self.bar_drag, event.x)
        elif self.map_drag:
            self.set_azimuth_from_xy(event.x, event.y)

    def on_release(self, event):
        self.bar_drag = None
        self.map_drag = False

# ------------------------------------------------------------------------------
