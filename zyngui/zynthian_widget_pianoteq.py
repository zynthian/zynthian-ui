# ******************************************************************************
# ZYNTHIAN PROJECT: Zynthian GUI
#
# Zynthian Widget Class for "Pianoteq"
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

import time
import tkinter
import tkinter.font as tkfont

# Zynthian specific modules
from zyngui import zynthian_gui_config
from zyngui import zynthian_widget_base

def _mix(c0, c1, t):
    """Color between c0 (t=0) and c1 (t=1)"""
    a = [int(c0[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(c1[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * t):02x}" for x, y in zip(a, b))


def make_skin(bg, btn, panel, accent, pedal):
    """Palette of a skin: bg face plate, tab buttons, panels (cur = of the current page), ptx text on panels,
    tx text on the face plate, track/fill/handle sliders, led switch on"""
    ptx = "#15181b"
    return {"bg": bg, "tab": btn, "panel": panel, "panel_cur": _mix(panel, "#ffffff", 0.28), "ptx": ptx,
            "ptx_dim": _mix(panel, ptx, 0.62), "tx": _mix("#ffffff", bg, 0.12), "accent": accent,
            "track": _mix(panel, ptx, 0.42), "fill": "#262b31", "handle": ptx, "led": "#39d353", "pedal": pedal}


# ------------------------------------------------------------------------------
# Pianoteq widget: a face plate in the colors of the instrument, inspired by the native Pianoteq GUI
# ------------------------------------------------------------------------------
#
# The engine decides what is relevant for the loaded instrument (zynthian_engine_pianoteq.ui_tabs): which
# control pages exist, and how they are grouped in tabs (MAIN, ACTION, NOTES, FX, REVERB, MICS...).
# The widget draws them:
#
# - One tab per group of control pages, like the buttons of the native GUI. The tab of the page the knobs drive is
#   selected. Tapping a tab selects its first page.
# - One panel per control page, with its (up to 4) controls in the order of the 4 knobs: sliders, switches,
#   choices and the pedals of the instrument. The panel of the page the knobs drive is outlined: tapping a panel
#   or a control selects that page, so the knobs and the widget never disagree.
# - Tabs with more pages than fit on the screen show them in groups: the group of the current page is shown, and
#   the pager at the bottom right moves to the next group.
# - Touch: drag a slider; double tap to reset it to its default value; tap a switch or a choice; tap a pedal to
#   press or release it, or drag it up and down for partial pedalling.
# - Colors and decoration follow the instrument family, as in the native GUI (SKINS, engine.ui_skin).
# - Values are shown in their physical units when the engine knows them (engine.get_value_text()).


class zynthian_widget_pianoteq(zynthian_widget_base.zynthian_widget_base):
    # The switches of these CUIAs are handled on release as short or bold pushes (no push action nor auto-repeat)
    short_bold_cuias = ("arrow_up", "arrow_down")

    # Face plate colors by instrument family (engine.ui_skin), measured on the native GUI:
    # skin => (face plate, buttons, panels, accent, pedals). The rest of the palette derives from them (make_skin).
    SKIN_COLORS = {
        "grand": ("#181a1c", "#3b3e41", "#90969d", "#d9b36a", "#c9a45c"),
        "tines": ("#7e0209", "#404244", "#9ba1a6", "#ffd75e", "#c8ccd0"),
        "hohner": ("#a8490e", "#404244", "#9ba1a6", "#ffe08a", "#c8ccd0"),
        "syngular": ("#191c42", "#43464a", "#a2abb3", "#35e0ff", "#35e0ff"),
        "vibes": ("#88734a", "#414345", "#9da3a8", "#fff0a6", "#c8ccd0"),
        "wood": ("#a07a52", "#414345", "#9da3a8", "#fff3c4", "#c8ccd0"),
        "marimba": ("#60381f", "#414345", "#9da3a8", "#e8c07a", "#c8ccd0"),
        "steelpan": ("#3b3d3f", "#414345", "#9da3a8", "#7fd1ff", "#c8ccd0"),
        "historical": ("#3b1b0b", "#44413c", "#a59d93", "#e0b46a", "#c9a45c"),
        "harp": ("#3c2622", "#44413c", "#a59d93", "#e0b46a", "#c9a45c"),
        "guitar": ("#a4672c", "#44413c", "#a59d93", "#fff0b0", "#c9a45c"),
    }
    SKINS = {}
    DEFAULT_SKIN = "grand"

    PEDAL_NAMES = {
        "sustain_pedal": "Sustain", "sostenuto_pedal": "Sostenuto", "soft_pedal": "Una corda",
        "harmonic_pedal": "Harmonic", "lute_stop_pedal": "Buff stop", "celeste_pedal": "Celeste",
        "rattle_pedal": "Rattle", "mozart_rail": "Mozart rail", "super_sostenuto": "Super sost.",
        "pinch_harmonic_pedal": "Pinch harm.", "glissando_pedal": "Glissando", "thunder_pedal": "Thunder"
    }

    SANS = "DejaVu Sans"
    DOUBLE_TAP = 0.35   # Seconds between the taps that reset a slider

    def __init__(self, parent):
        super().__init__(parent)
        self.skin = self.SKINS[self.DEFAULT_SKIN]
        self.widget_canvas = tkinter.Canvas(self, width=1, height=1, bd=0, highlightthickness=0,
                                            bg=self.skin["bg"])
        self.widget_canvas.pack(fill=tkinter.BOTH, expand=True)
        self.widget_canvas.bind("<ButtonPress-1>", self.on_press)
        self.widget_canvas.bind("<B1-Motion>", self.on_motion)
        self.widget_canvas.bind("<ButtonRelease-1>", self.on_release)

        self.fonts = {}             # (family, size, weight) => Font
        self.model_key = None       # (processor id, engine ui version) of the model
        self.tabs = []              # [{"title", "pages": [{"index", "title", "kind", "zctrls"}]}]
        self.page_pos = {}          # control page index => (tab, position in the tab)
        self.layout_key = None      # What the drawn layout depends on
        self.hits = []              # [(x0, y0, x1, y1, kind, ref)] touch targets, topmost last
        self.controls = []          # Drawn controls (see draw_control)
        self.panels = {}            # page index => (panel fill item, outline item)
        self.cur_index = None       # Page marked as current in the drawing
        self.label_texts = {}       # Control name => text of its label (in 1 or 2 lines) in the panel being drawn
        self.drag = None            # Control being dragged
        self.last_tap = (None, 0.0)

    # --------------------------------------------------------------------------
    # Model: tabs and pages of the loaded instrument
    # --------------------------------------------------------------------------

    def build_model(self):
        """Tabs and pages from the engine's description of the loaded instrument and the processor's control pages"""
        proc = self.processor
        screens = proc.ctrl_screens_dict
        index_of = {title: i for i, title in enumerate(screens)}
        tabs = []
        listed = set()
        for tab_title, pages in proc.engine.ui_tabs:
            tab_pages = []
            for page_title, kind in pages:
                if page_title in index_of:
                    listed.add(page_title)
                    tab_pages.append({"index": index_of[page_title], "title": page_title, "kind": kind,
                                      "zctrls": screens[page_title]})
            if tab_pages:
                tabs.append({"title": tab_title, "pages": tab_pages})
        # No control is left out, whatever the engine described
        extra = [{"index": i, "title": title, "kind": None, "zctrls": screens[title]}
                 for title, i in index_of.items() if title not in listed]
        if extra:
            tabs.append({"title": "More", "pages": extra})
        self.tabs = tabs
        self.page_pos = {}
        for t, tab in enumerate(tabs):
            for p, page in enumerate(tab["pages"]):
                self.page_pos[page["index"]] = (t, p)
        self.skin = self.SKINS.get(getattr(proc.engine, "ui_skin", None), self.SKINS[self.DEFAULT_SKIN])
        self.widget_canvas.configure(bg=self.skin["bg"])

    def get_current_page(self):
        index = self.processor.current_screen_index
        if index not in self.page_pos:
            index = min(self.page_pos) if self.page_pos else None
        return index

    def get_capacity(self):
        """Panels that fit in the screen: 2 columns when it is wide enough"""
        return 4 if self.width >= 24 * zynthian_gui_config.font_size else 2

    def get_layout_key(self):
        index = self.get_current_page()
        tab, pos = self.page_pos.get(index, (0, 0))
        view = pos // self.get_capacity()
        return (self.width, self.height, self.processor.id, self.model_key, tab, view)

    # --------------------------------------------------------------------------
    # Drawing
    # --------------------------------------------------------------------------

    def get_font(self, size, weight="normal", family=None):
        size = max(8, int(size))
        key = (family or self.SANS, size, weight)
        font = self.fonts.get(key)
        if font is None:
            font = self.fonts[key] = tkfont.Font(family=key[0], size=-size, weight=weight)
        return font

    def fit_font(self, size, texts, width, weight="normal", family=None):
        """Biggest font (<= size) in which all the texts fit in width"""
        size = int(size)
        while True:
            font = self.get_font(size, weight, family)
            if size <= 8 or all(font.measure(t) <= width for t in texts):
                return font
            size -= 1

    @staticmethod
    def wrap_label(text, font, width):
        """The text in one line if it fits in width, else in two lines split at a space (the most even split that
        fits), else None"""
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

    def fit_labels(self, size, names, width, height):
        """Biggest font (<= size) in which every name fits in width, in one line or in two when 2 lines fit in
        height. Returns (font, {name: text})"""
        size = int(size)
        while True:
            font = self.get_font(size)
            texts = {}
            for name in names:
                text = self.wrap_label(name, font, width)
                if text is not None and "\n" in text and 2 * font.metrics("linespace") > height:
                    text = None
                if text is None:
                    break
                texts[name] = text
            else:
                return font, texts
            if size <= 8:
                return font, {name: name for name in names}
            size -= 1

    @staticmethod
    def mix(c0, c1, t):
        """Color between c0 (t=0) and c1 (t=1)"""
        t = min(1.0, max(0.0, t))
        a = [int(c0[i:i + 2], 16) for i in (1, 3, 5)]
        b = [int(c1[i:i + 2], 16) for i in (1, 3, 5)]
        return "#" + "".join(f"{round(x + (y - x) * t):02x}" for x, y in zip(a, b))

    @staticmethod
    def round_rect_points(x0, y0, x1, y1, r):
        # Points of the straight sides are doubled so the smoothed polygon keeps them straight
        return (x0 + r, y0, x0 + r, y0, x1 - r, y0, x1 - r, y0, x1, y0,
                x1, y0 + r, x1, y0 + r, x1, y1 - r, x1, y1 - r, x1, y1,
                x1 - r, y1, x1 - r, y1, x0 + r, y1, x0 + r, y1, x0, y1,
                x0, y1 - r, x0, y1 - r, x0, y0 + r, x0, y0 + r, x0, y0)

    def round_rect(self, x0, y0, x1, y1, r, **kwargs):
        return self.widget_canvas.create_polygon(self.round_rect_points(x0, y0, x1, y1, r), smooth=True, **kwargs)

    def draw(self):
        canvas = self.widget_canvas
        canvas.delete("all")
        self.hits = []
        self.controls = []
        self.panels = {}
        self.cur_index = None
        self.drag = None
        sk = self.skin
        w, h = self.width, self.height
        fs = zynthian_gui_config.font_size

        index = self.get_current_page()
        cur_tab, cur_pos = self.page_pos.get(index, (0, 0))

        # Tabs
        tab_h = max(36, min(46, int(h * 0.11)))
        n = len(self.tabs)
        tab_w = w / max(1, n)
        tab_titles = [tab["title"].upper() for tab in self.tabs]
        tab_font = self.fit_font(min(1.0 * fs, 0.4 * tab_h), tab_titles, tab_w - 0.8 * fs, "bold",
                                 zynthian_gui_config.font_family)
        for t, title in enumerate(tab_titles):
            x0 = t * tab_w
            cur = t == cur_tab
            canvas.create_rectangle(x0, 0, x0 + tab_w, tab_h, width=0, fill=sk["tab"] if cur else sk["bg"])
            if cur:
                canvas.create_rectangle(x0 + 6, tab_h - 4, x0 + tab_w - 6, tab_h - 1, width=0, fill=sk["accent"])
            canvas.create_text(x0 + tab_w / 2, tab_h / 2 - 1, text=title, font=tab_font,
                               fill=sk["accent"] if cur else sk["tx"])
            self.hits.append((x0, 0, x0 + tab_w, tab_h, "tab", t))

        # Panels of the visible group of pages
        pages = self.tabs[cur_tab]["pages"]
        capacity = self.get_capacity()
        view = cur_pos // capacity
        visible = pages[view * capacity:(view + 1) * capacity]
        pager_h = int(1.6 * fs) if len(pages) > capacity else 0
        margin = max(4, int(0.4 * fs))
        gap = max(4, int(0.4 * fs))
        cx0, cy0 = margin, tab_h + margin
        cx1, cy1 = w - margin, h - margin - pager_h
        if len(visible) == 1 or capacity == 2:
            cols = 1
        else:
            cols = 2
        rows = (len(visible) + cols - 1) // cols
        bw = (cx1 - cx0 - (cols - 1) * gap) / cols
        bh = min((cy1 - cy0 - (rows - 1) * gap) / rows, 4.2 * (cx1 - cx0) / cols)
        for k, page in enumerate(visible):
            c, r = k % cols, k // cols
            x0 = cx0 + c * (bw + gap)
            y0 = cy0 + r * (bh + gap)
            self.draw_panel(page, x0, y0, x0 + bw, y0 + bh)

        # Pager
        if pager_h:
            views = (len(pages) + capacity - 1) // capacity
            text = f"{view + 1} / {views}  \u25B6"
            font = self.get_font(0.9 * fs, "bold")
            px1, py = w - margin, h - margin - pager_h / 2
            canvas.create_text(px1 - 0.4 * fs, py, text=text, font=font, fill=sk["accent"], anchor=tkinter.E)
            bx0 = px1 - font.measure(text) - 2.4 * fs
            self.hits.append((bx0, h - margin - pager_h, px1, h, "pager", view))

        self.mark_page(index)
        for ctl in self.controls:
            self.update_control(ctl, True)

    def draw_panel(self, page, x0, y0, x1, y1):
        canvas = self.widget_canvas
        sk = self.skin
        fs = zynthian_gui_config.font_size
        pad = max(4, int(0.35 * fs))
        radius = max(5, int(0.6 * fs))
        panel = self.round_rect(x0, y0, x1, y1, radius, fill=sk["panel"], outline="")
        outline = self.round_rect(x0 + 1, y0 + 1, x1 - 1, y1 - 1, radius, fill="", outline=sk["accent"], width=3,
                                  state=tkinter.HIDDEN)
        self.panels[page["index"]] = (panel, outline)
        self.hits.append((x0, y0, x1, y1, "page", page["index"]))

        title_h = int(1.4 * fs)
        title_font = self.get_font(0.85 * fs, "bold", zynthian_gui_config.font_family)
        canvas.create_text(x0 + 1.5 * pad, y0 + title_h / 2 + 1, text=page["title"].upper(), font=title_font,
                           fill=sk["ptx_dim"], anchor=tkinter.W)

        zctrls = page["zctrls"]
        ry0 = y0 + title_h
        row_h = (y1 - ry0 - 0.5 * pad) / 4
        if page["kind"] == "pedals":
            self.draw_pedals(page, x0 + pad, ry0, x1 - pad, y1 - 0.5 * pad)
            return
        # Label column as wide as the longest label, within limits
        names = [zctrl.name for zctrl in zctrls]
        inner_w = x1 - x0 - 3 * pad
        font, self.label_texts = self.fit_labels(min(0.95 * fs, 0.42 * row_h), names, 0.42 * inner_w, row_h - 2)
        label_w = min(0.45 * inner_w, max(font.measure(line) for text in self.label_texts.values()
                                          for line in text.split("\n")) + pad) if names else 0.4 * inner_w
        for r, zctrl in enumerate(zctrls[:4]):
            self.draw_control(page, zctrl, x0 + 1.5 * pad, ry0 + r * row_h, x1 - 1.5 * pad, ry0 + (r + 1) * row_h,
                              label_w, font)

    # Kind of widget for a controller
    @staticmethod
    def get_kind(zctrl):
        labels = zctrl.labels
        if labels:
            if len(labels) == 2:
                return "toggle"
            if 3 <= len(labels) <= 4:
                return "choice"
        return "slider"

    def draw_control(self, page, zctrl, x0, y0, x1, y1, label_w, font):
        canvas = self.widget_canvas
        sk = self.skin
        fs = zynthian_gui_config.font_size
        kind = self.get_kind(zctrl)
        cy = (y0 + y1) / 2
        ctl = {"zctrl": zctrl, "kind": kind, "page": page["index"], "last": None, "box": (x0, y0, x1, y1)}
        ctl["label"] = canvas.create_text(x0, cy, text=self.label_texts.get(zctrl.name, zctrl.name), font=font,
                                          fill=sk["ptx"], anchor=tkinter.W, justify=tkinter.LEFT)
        right = x1
        gx0 = x0 + label_w
        if kind == "slider":
            vfont = self.get_font(font.cget("size") * 0.95 * -1 if font.cget("size") < 0 else font.cget("size"))
            vw = vfont.measure("-00.0 dB") + 4
            ctl["value"] = canvas.create_text(right, cy, text="", font=vfont, fill=sk["ptx_dim"], anchor=tkinter.E)
            tx0, tx1 = gx0 + 0.5 * fs, right - vw - 0.5 * fs
            if tx1 - tx0 < 4 * fs:
                tx1 = tx0 + 4 * fs
            th = max(3, int(0.28 * fs))
            canvas.create_rectangle(tx0, cy - th / 2, tx1, cy + th / 2, width=0, fill=sk["track"])
            ctl["fill"] = canvas.create_rectangle(tx0, cy - th / 2, tx0, cy + th / 2, width=0, fill=sk["fill"])
            hr = min(0.5 * (y1 - y0) - 2, 0.62 * fs)
            ctl["handle"] = canvas.create_oval(tx0 - hr, cy - hr, tx0 + hr, cy + hr, width=2, fill=sk["panel"],
                                               outline=sk["handle"])
            ctl["track"] = (tx0, tx1)
            # The fill starts at the value 0 when it is in the range of the control (pan, gains...)
            try:
                ctl["zero"] = self.processor.engine.get_zero_pos(zctrl) or 0.0
            except AttributeError:
                ctl["zero"] = 0.0
            self.hits.append((gx0, y0, x1, y1, "ctl", ctl))
        elif kind == "toggle":
            sw, sh = 2.4 * fs, 1.2 * fs
            sx1 = right - 0.2 * fs
            sx0 = sx1 - sw
            ctl["pill"] = self.round_rect(sx0, cy - sh / 2, sx1, cy + sh / 2, sh / 2, fill=sk["track"], outline="")
            kr = sh / 2 - 2
            ctl["knob"] = canvas.create_oval(sx0 + 2, cy - kr, sx0 + 2 + 2 * kr, cy + kr, width=0, fill=sk["panel"])
            ctl["track"] = (sx0 + 2, sx1 - 2 - 2 * kr)
            self.hits.append((x0, y0, x1, y1, "ctl", ctl))
        else:   # choice: segments
            labels = [self.short_label(label) for label in zctrl.labels]
            seg_x0, seg_x1 = gx0 + 0.3 * fs, right
            seg_w = (seg_x1 - seg_x0) / len(labels)
            sfont = self.fit_font(font.cget("size") * -1 if font.cget("size") < 0 else font.cget("size"),
                                  labels, seg_w - 6)
            sh = min(y1 - y0 - 4, 1.8 * fs)
            ctl["segs"] = []
            for i, label in enumerate(labels):
                sx0 = seg_x0 + i * seg_w
                bg = self.round_rect(sx0 + 1, cy - sh / 2, sx0 + seg_w - 1, cy + sh / 2, 0.35 * sh, fill=sk["track"],
                                     outline="")
                txt = canvas.create_text(sx0 + seg_w / 2, cy, text=label, font=sfont, fill=sk["ptx"])
                ctl["segs"].append((bg, txt))
            ctl["track"] = (seg_x0, seg_x1)
            self.hits.append((seg_x0, y0, seg_x1, y1, "ctl", ctl))
        self.controls.append(ctl)
        return ctl

    SHORT_LABELS = {"Stereophonic": "Stereo", "Monophonic": "Mono", "Microphones": "Mics"}

    @classmethod
    def short_label(cls, label):
        return cls.SHORT_LABELS.get(label, label)

    def draw_pedals(self, page, x0, y0, x1, y1):
        canvas = self.widget_canvas
        sk = self.skin
        fs = zynthian_gui_config.font_size
        zctrls = page["zctrls"][:4]
        n = max(1, len(zctrls))
        slot_w = (x1 - x0) / n
        name_h = 1.5 * fs
        font = self.fit_font(0.9 * fs, [self.pedal_name(z) for z in zctrls] or [""], slot_w - 4, "bold")
        vfont = self.get_font(0.85 * fs)
        for i, zctrl in enumerate(zctrls):
            sx0 = x0 + i * slot_w
            sx1 = sx0 + slot_w
            cx = (sx0 + sx1) / 2
            area_h = y1 - y0 - 2 * name_h
            pw = min(slot_w * 0.62, 3.4 * fs)
            ph = min(area_h * 0.5, 2.2 * fs)
            ctl = {"zctrl": zctrl, "kind": "pedal", "page": page["index"], "last": None,
                   "box": (sx0, y0, sx1, y1), "travel": max(4, area_h * 0.28)}
            top = y0 + 0.5 * name_h
            ctl["rest"] = top
            ctl["ph"] = ph
            ctl["pw"] = pw
            ctl["cx"] = cx
            # Slot, shaft and pedal face (it moves down when pressed)
            canvas.create_rectangle(cx - pw / 2 - 3, top - 2, cx + pw / 2 + 3, top + ph + ctl["travel"] + 4,
                                    width=0, fill=self.mix(sk["panel"], sk["ptx"], 0.25))
            ctl["face"] = self.round_rect(cx - pw / 2, top, cx + pw / 2, top + ph, 0.3 * ph, fill=sk["pedal"],
                                          outline=sk["handle"], width=2)
            ctl["shine"] = canvas.create_rectangle(cx - pw / 2 + 5, top + 3, cx + pw / 2 - 5, top + 5, width=0,
                                                   fill=self.mix(sk["pedal"], "#ffffff", 0.5))
            ctl["name"] = canvas.create_text(cx, y1 - name_h * 0.95, text=self.pedal_name(zctrl), font=font,
                                             fill=sk["ptx"])
            ctl["value"] = canvas.create_text(cx, y1 - name_h * 0.3, text="", font=vfont, fill=sk["ptx_dim"])
            self.hits.append((sx0, y0, sx1, y1, "ctl", ctl))
            self.controls.append(ctl)

    def pedal_name(self, zctrl):
        return self.PEDAL_NAMES.get(zctrl.symbol, zctrl.name)

    # --------------------------------------------------------------------------
    # Updating what changed
    # --------------------------------------------------------------------------

    def rel(self, zctrl):
        span = zctrl.value_max - zctrl.value_min
        if not span:
            return 0.0
        return min(1.0, max(0.0, (zctrl.value - zctrl.value_min) / span))

    def get_text(self, zctrl):
        """Value in physical units when the engine knows them"""
        try:
            text = self.processor.engine.get_value_text(zctrl)
        except Exception:
            text = None
        if text:
            return text
        if zctrl.labels:
            return str(zctrl.get_value2label())
        return f"{round(100 * self.rel(zctrl))} %"

    def update_control(self, ctl, force=False):
        zctrl = ctl["zctrl"]
        value = zctrl.value
        if value == ctl["last"] and not force:
            return
        ctl["last"] = value
        canvas = self.widget_canvas
        sk = self.skin
        kind = ctl["kind"]
        rel = self.rel(zctrl)
        if kind == "slider":
            tx0, tx1 = ctl["track"]
            x = tx0 + rel * (tx1 - tx0)
            _, y0, _, y1 = canvas.coords(ctl["handle"])
            hr = (y1 - y0) / 2
            canvas.coords(ctl["handle"], x - hr, y0, x + hr, y1)
            zero = tx0 + ctl["zero"] * (tx1 - tx0)
            _, fy0, _, fy1 = canvas.coords(ctl["fill"])
            canvas.coords(ctl["fill"], min(x, zero), fy0, max(x, zero), fy1)
            canvas.itemconfigure(ctl["value"], text=self.get_text(zctrl))
        elif kind == "toggle":
            on = rel > 0.5
            k0, k1 = ctl["track"]
            _, y0, _, y1 = canvas.coords(ctl["knob"])
            x = k1 if on else k0
            canvas.coords(ctl["knob"], x, y0, x + (y1 - y0), y1)
            canvas.itemconfigure(ctl["pill"], fill=sk["led"] if on else sk["track"])
        elif kind == "choice":
            index = zctrl.get_value2index(value)
            for i, (bg, txt) in enumerate(ctl["segs"]):
                cur = i == index
                canvas.itemconfigure(bg, fill=sk["fill"] if cur else sk["track"])
                canvas.itemconfigure(txt, fill=sk["panel"] if cur else sk["ptx"])
        elif kind == "pedal":
            top = ctl["rest"] + rel * ctl["travel"]
            cx, pw, ph = ctl["cx"], ctl["pw"], ctl["ph"]
            canvas.coords(ctl["face"], self.round_rect_points(cx - pw / 2, top, cx + pw / 2, top + ph, 0.3 * ph))
            canvas.coords(ctl["shine"], cx - pw / 2 + 5, top + 3, cx + pw / 2 - 5, top + 5)
            canvas.itemconfigure(ctl["face"], fill=self.mix(sk["pedal"], "#000000", 0.35 * rel))
            canvas.itemconfigure(ctl["value"], text="" if rel == 0 else self.get_text(zctrl))

    def mark_page(self, index):
        """Outline the panel of the page the knobs drive"""
        if index == self.cur_index:
            return
        canvas = self.widget_canvas
        sk = self.skin
        old = self.panels.get(self.cur_index)
        if old:
            canvas.itemconfigure(old[0], fill=sk["panel"])
            canvas.itemconfigure(old[1], state=tkinter.HIDDEN)
        new = self.panels.get(index)
        if new:
            canvas.itemconfigure(new[0], fill=sk["panel_cur"])
            canvas.itemconfigure(new[1], state=tkinter.NORMAL)
        self.cur_index = index

    def refresh_gui(self):
        if self.processor is None or self.width < 10 or self.height < 10:
            return
        engine = self.processor.engine
        model_key = (self.processor.id, engine.ui_version)
        if model_key != self.model_key:
            self.model_key = model_key
            self.build_model()
            self.layout_key = None
        if not self.tabs:
            return
        key = self.get_layout_key()
        if key != self.layout_key:
            self.layout_key = key
            self.draw()
            return
        self.mark_page(self.get_current_page())
        for ctl in self.controls:
            self.update_control(ctl)

    # --------------------------------------------------------------------------
    # GUI events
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

    def show_page(self, screen_index):
        """Select a control page of this processor in the control view, so the knobs drive it"""
        ctrl = self.zyngui_control
        # list_data entries for processor pages: (group, i, title, processor, screen_index)
        for i, data in enumerate(ctrl.list_data):
            if len(data) >= 5 and data[1] is not None and data[1] >= 0 \
                    and data[3] is self.processor and data[4] == screen_index:
                ctrl.select(i)
                return

    def move_tab(self, step):
        """Select the first page of the next (step 1) or previous (step -1) tab"""
        if not self.tabs:
            return False
        tab, _ = self.page_pos.get(self.get_current_page(), (0, 0))
        tab = min(len(self.tabs) - 1, max(0, tab + step))
        self.show_page(self.tabs[tab]["pages"][0]["index"])
        return True

    def arrow(self, step, params):
        """UP/DOWN: a short push moves one page (the default action) and a bold push one tab"""
        if params and str(params[0]).upper() == "B":
            return self.move_tab(step)
        return False

    def cuia_arrow_up(self, params=None):
        return self.arrow(-1, params)

    def cuia_arrow_down(self, params=None):
        return self.arrow(1, params)

    def find_hit(self, x, y):
        for x0, y0, x1, y1, kind, ref in reversed(self.hits):
            if x0 <= x <= x1 and y0 <= y <= y1:
                return kind, ref
        return None, None

    def set_from_x(self, ctl, x):
        zctrl = ctl["zctrl"]
        tx0, tx1 = ctl["track"]
        rel = min(1.0, max(0.0, (x - tx0) / (tx1 - tx0)))
        # 127 steps: what a MIDI CC can carry, so no CC is sent twice for the same value
        rel = round(rel * 127) / 127
        zctrl.set_value(zctrl.value_min + rel * (zctrl.value_max - zctrl.value_min))
        self.update_control(ctl)

    def set_rel(self, ctl, rel):
        zctrl = ctl["zctrl"]
        zctrl.set_value(zctrl.value_min + min(1.0, max(0.0, rel)) * (zctrl.value_max - zctrl.value_min))
        self.update_control(ctl)

    def on_press(self, event):
        self.drag = None
        kind, ref = self.find_hit(event.x, event.y)
        if kind == "tab":
            pages = self.tabs[ref]["pages"]
            if pages:
                self.show_page(pages[0]["index"])
        elif kind == "pager":
            cur_tab, _ = self.page_pos.get(self.get_current_page(), (0, 0))
            pages = self.tabs[cur_tab]["pages"]
            capacity = self.get_capacity()
            views = (len(pages) + capacity - 1) // capacity
            self.show_page(pages[((ref + 1) % views) * capacity]["index"])
        elif kind == "page":
            self.show_page(ref)
        elif kind == "ctl":
            ctl = ref
            if ctl["page"] != self.get_current_page():
                self.show_page(ctl["page"])
            zctrl = ctl["zctrl"]
            now = time.monotonic()
            if ctl["kind"] == "slider":
                if self.last_tap[0] is ctl and now - self.last_tap[1] < self.DOUBLE_TAP:
                    # Double tap: back to the default value
                    if zctrl.value_default is not None:
                        zctrl.set_value(zctrl.value_default)
                        self.update_control(ctl)
                    self.last_tap = (None, 0.0)
                    return
                self.last_tap = (ctl, now)
                self.drag = ctl
                self.set_from_x(ctl, event.x)
            elif ctl["kind"] == "toggle":
                zctrl.set_value(zctrl.value_min if self.rel(zctrl) > 0.5 else zctrl.value_max)
                self.update_control(ctl)
            elif ctl["kind"] == "choice":
                tx0, tx1 = ctl["track"]
                n = len(zctrl.labels)
                i = min(n - 1, max(0, int((event.x - tx0) / ((tx1 - tx0) / n))))
                zctrl.set_value(zctrl.ticks[i])
                self.update_control(ctl)
            elif ctl["kind"] == "pedal":
                # A tap presses or releases the pedal. Dragging it sets how far it is pressed.
                ctl["press_y"] = event.y
                ctl["press_rel"] = self.rel(zctrl)
                ctl["moved"] = False
                self.drag = ctl

    def on_motion(self, event):
        ctl = self.drag
        if ctl is None:
            return
        if ctl["kind"] == "slider":
            self.set_from_x(ctl, event.x)
        elif ctl["kind"] == "pedal":
            dy = event.y - ctl["press_y"]
            if ctl["moved"] or abs(dy) > 6:
                ctl["moved"] = True
                self.set_rel(ctl, ctl["press_rel"] + dy / ctl["travel"])

    def on_release(self, event):
        ctl = self.drag
        self.drag = None
        if ctl is not None and ctl["kind"] == "pedal" and not ctl["moved"]:
            self.set_rel(ctl, 0.0 if ctl["press_rel"] > 0.5 else 1.0)


zynthian_widget_pianoteq.SKINS = {name: make_skin(*colors) for name, colors in zynthian_widget_pianoteq.SKIN_COLORS.items()}

# ------------------------------------------------------------------------------
