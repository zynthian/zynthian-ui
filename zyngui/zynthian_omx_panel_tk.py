#!/usr/bin/python3
# -*- coding: utf-8 -*-
# ******************************************************************************
# ZYNTHIAN PROJECT: a plugin-hostd plugin's panel drawn with Tk and PIL (zynthian_omx_panel_tk)
#
# The part of a panel a screen shows (zynthian_omx_panel_data.screen_part of `omx-panel describe --layout`), drawn by
# Zynthian's own toolkit: the layout is read as DATA, never as pixels.
# The view answers what zynthian_widget_omx_panel gives a view (set_value, set_choice, set_curve, set_stems,
# set_meter, set_spectrum, symbols, meters); every value moves canvas items (coords, itemconfig) and makes no image.
#
#   sections  a title and the controls of each section, laid out in Zynthian's own numbers (rows of cells in the
#             screen's width); a section with `bars` is its bar group, one column per bar
#   controls  knob, switch or selector by the gesture table's rule (zynthian_panel_gestures.widget_of), the same
#             drawing as the controller's (zynthian_gui_controller_tk: the PIL face under vintage, the arc under stock)
#   displays  a curve's frame on top, its axis the description's `axis` word (log-frequency, linear, time: read,
#             never inferred from the kind), the points as one polyline, a delay's taps as stems,
#             the measured spectrum (the RTA) as bars, or a line, under a log-frequency curve
#   meters    a column at the right, the fill and the peak marker from omx-dsp's view law through its door
#             (zynthian_meter_view); without the door the meter is not drawn, said once
#
# Input: pointer, wheel and keys reach the controls through zynthian_panel_gestures (Gestures per control, BarGroup per
# bar group), the gesture table omx-panel declares.
#
# Copyright (C) 2026 Pau Aliagas <linuxnow@gmail.com>
#
# This program is free software; you can redistribute it and/or modify it under the terms
# of the GNU General Public License as published by the Free Software Foundation; either
# version 2 of the License, or any later version. See the LICENSE.txt file.
# ******************************************************************************

import logging
import math

from zyngine import zynthian_meter_view as meter_view
from zyngine import zynthian_omx_panel_data as panel_data  # the panel's data: the curve's and the panel domain's words
from zyngine import zynthian_panel_gestures as gestures
from zyngui import zynthian_gui_config
from zyngui import zynthian_gui_controller_tk as tk_look
from zyngui import zynthian_text_fit as text_fit  # the one text fitter (#219)

# omx-panel's PANEL_DISPLAY_AXES (the panel domain of the contract directory), by their declared codes: the words are
# read, never written here; an unreadable declaration leaves every display without an axis, refused by name
AXIS_LINEAR, AXIS_LOG_FREQUENCY, AXIS_TIME = 0, 1, 2


def axes():
    """{code: word} of the axes the panel domain declares."""
    return panel_data.panel_words("PANEL_DISPLAY_AXES")
_said = set()


def say_once(key, msg, *args):
    if key not in _said:
        _said.add(key)
        logging.warning(msg, *args)


def vintage():
    """The controls are drawn as the controller is: the PIL face under the vintage look (its tokens are all set, or
    the config refused the preset and the look is stock), the arc under stock."""
    return getattr(zynthian_gui_config, "ui_look", "stock") == "vintage" and getattr(zynthian_gui_config, "tk_geometry", None)


class Box:
    __slots__ = ("x", "y", "w", "h")

    def __init__(self, x, y, w, h):
        self.x, self.y, self.w, self.h = x, y, w, h

    def rect(self):
        return self.x, self.y, self.x + self.w, self.y + self.h


class TkPanel:
    """One screen's part of a panel on <canvas>, <width> x <height>. <zctrls> {layout key: controller} gives each
    control its controller (the widget's engine_key), for its kind, its travel and its gestures."""

    MARGIN = 6
    GAP = 4

    def __init__(self, canvas, part, width, height, zctrls, on_word=None):
        self.c, self.part, self.width, self.height = canvas, part, width, height
        self.on_word = on_word or (lambda zctrl, word: None)
        self.controls = part.get("controls") or []
        self.symbols = [str(c["symbol"]) for c in self.controls]
        self.meters = [m["symbol"] for m in part.get("meters") or []]
        self.zctrls = {k: z for k, z in zctrls.items() if k in self.symbols}
        self.items = []          # every canvas item of the panel, for close()
        self.cells = {}          # control index -> {kind, box, items...}
        self.curves = {}         # display index -> {box, axis, line, stems, spectrum, ...}
        self.spectrum_draw = panel_data.RTA_DRAWS[0]  # bars or line (set_spectrum_draw)
        self.meter_parts = {}    # meter index -> {box, fill, marker, view}
        self.bar_groups = []     # (BarGroup, [(control index, bar box)])
        self.gestures = []       # (Gestures, control index)
        self.pressed = None
        self.photos = []
        try:
            self.table = gestures.load_table()
        except gestures.GestureTableAbsent as e:
            say_once(("gestures", str(e)), "%s: the panel is drawn and nothing on it moves", e)
            self.table = None
        self.lay_out()

    # ---- the layout: Zynthian's own numbers, from the screen's size

    def lay_out(self):
        m, gap = self.MARGIN, self.GAP
        W, H = self.width, self.height
        kinds = panel_data.curve_words()[0]
        displays = self.part.get("displays") or []
        curve_ds = [k for k, d in enumerate(displays) if d.get("kind") in kinds]
        meter_ds = [k for k, d in enumerate(displays) if d.get("kind") not in kinds]
        meter_w = 12 * len(self.meters) + (gap * (len(self.meters) - 1) if self.meters else 0)
        right = W - m - (meter_w + gap if self.meters else 0)
        top = m
        if curve_ds:  # a curve's section is above every page: the top of the screen, less of it on a small one
            ch = int((H - 2 * m) * (0.45 if H >= 360 else 0.35))
            cw = (right - m - gap * (len(curve_ds) - 1)) / len(curve_ds)
            for n, k in enumerate(curve_ds):
                self.build_curve(k, displays[k], Box(m + n * (cw + gap), top, cw, ch))
            top += ch + gap
        if self.meters:
            self.build_meters(Box(right + gap, m, meter_w, H - 2 * m))
        for k in meter_ds:
            say_once(("display", displays[k].get("kind")), "the %s display is drawn by its meters", displays[k].get("kind"))
        sections = self.part.get("sections") or []
        by_section = {}
        for i, c in enumerate(self.controls):
            by_section.setdefault(c.get("section"), []).append(i)
        shown = [s for s in range(len(sections)) if by_section.get(s)]
        if not shown:
            return
        sh = (H - m - top - gap * (len(shown) - 1)) / len(shown)
        for n, s in enumerate(shown):
            box = Box(m, top + n * (sh + gap), right - m, sh)
            self.build_section(sections[s], by_section[s], box)

    def add(self, item):
        self.items.append(item)
        return item

    def measure(self, text, px):
        """The width in px of <text> in the UI's font at <px> px high: Tk's own measure on a real canvas, else about 0.6
        of the height a character (a recording canvas, which has no font)."""
        try:
            return self.fonts().width(text, px)
        except Exception:
            return len(text) * 0.6 * px

    def fonts(self):
        """The UI's font family measured in pixels on this canvas (zynthian_text_fit.Fonts), made once."""
        if getattr(self, "_fonts", None) is None:
            self._fonts = text_fit.Fonts(zynthian_gui_config.font_family, root=self.c, pixels=True)
        return self._fonts

    @property
    def ruler(self):
        """This panel's measures as zynthian_text_fit takes them (width and linespace in px); measure() stays the one
        the tests replace."""
        return text_fit.Ruler(self.measure, self.linespace)

    def linespace(self, px):
        try:
            return self.fonts().linespace(px)
        except Exception:
            return 1.2 * px

    def fitting(self, labels, width):
        """(labels, px): the largest font, from the UI's size down to MIN_FS, at which every label measures within
        <width>; where none fits even there, the words two labels or more share are dropped from them first ("Band 1"
        -> "1", "HPF" stays), so a column's head is never drawn into the next one; a head still too wide is cut."""
        fs = zynthian_gui_config.font_size
        got = text_fit.largest(labels, width, self.ruler, fs)
        if got is None:
            words = [t.split() for t in labels]
            shared = {w for ws in words for w in ws if sum(w in other for other in words) > 1}
            labels = [" ".join(w for w in ws if w not in shared) or " ".join(ws) for ws in words]
            got = text_fit.largest(labels, width, self.ruler, fs)
        if got is None:
            return [text_fit.cut(t, width, self.ruler, text_fit.MIN_FS) for t in labels], text_fit.MIN_FS
        return labels, got[0]

    def text(self, x, y, text, colour, anchor="nw", size=None, justify=None):
        """<size>: the font's height in px (Tk's negative size: pixels, whatever the display's dpi)."""
        px = size or max(8, int(zynthian_gui_config.font_size * 0.8))
        font = (zynthian_gui_config.font_family, -int(px))
        kw = {"justify": justify} if justify else {}
        return self.add(self.c.create_text(x, y, anchor=anchor, text=text, fill=colour, font=font, **kw))

    def build_section(self, section, indices, box):
        cfg = zynthian_gui_config
        self.add(self.c.create_rectangle(*box.rect(), outline=cfg.color_panel_hl, width=1))
        th = max(10, int(cfg.font_size * 0.9))
        self.text(box.x + 4, box.y + 2, section.get("label") or section.get("key") or "", cfg.color_tx_off)
        inner = Box(box.x + 4, box.y + th + 6, box.w - 8, box.h - th - 10)
        bars = section.get("bars") or []
        keys = [str(k) for group in bars for k in group.get("controls") or []]
        rest = [i for i in indices if self.symbols[i] not in keys]
        if bars:  # the bar groups take the section, or its top two thirds when it has other controls too
            area = Box(inner.x, inner.y, inner.w, inner.h * (2 / 3 if rest else 1))
            gh = area.h / len(bars)
            for n, group in enumerate(bars):
                members = [self.symbols.index(str(k)) for k in group.get("controls") or [] if str(k) in self.symbols]
                self.build_bars(members, group.get("labels") or [], Box(area.x, area.y + n * gh, area.w, gh - 2))
            inner = Box(inner.x, inner.y + area.h, inner.w, inner.h - area.h)
        if not rest:
            return
        matrix = section.get("matrix")
        if matrix and matrix.get("cells"):
            self.build_matrix(matrix, rest, inner)
            return
        grid = self.grid([self.label_of(i) for i in rest], inner)
        for n, i in enumerate(rest):
            r, k = divmod(n, grid["cols"])
            self.build_control(i, Box(inner.x + k * grid["cw"], inner.y + r * grid["ch"], grid["cw"], grid["ch"]),
                               grid=grid)

    VALUE_SAMPLE = "0.000"  # the value a cell is sized for; a longer one is fitted when it is shown (show_value)
    SMALLEST_CONTROL = 16  # px: a grid whose controls come out smaller is not offered

    def label_of(self, i):
        return self.controls[i].get("label") or self.symbols[i]

    def grid(self, labels, inner):
        """The grid of a section's controls where they come out largest (owner 2026-12-03, #219): every
        column count, each with one-line and two-line labels (zynthian_text_fit, one
        size for the section, words whole); legible labels first (READABLE of the UI's size); among the grids within a
        tenth of the biggest control, the fewest empty cells, then the biggest label. A cell holds its label, its
        control and its value as one group, a row apart from the next. Returns cols, rows, cw, ch, lp (label px),
        lines ({label: lines}), lh (the label block's height), vp, vh (the value's), size (the control's)."""
        fs = zynthian_gui_config.font_size
        n = len(labels)
        floor = max(text_fit.MIN_FS, round(text_fit.READABLE * fs))
        cands = []
        for cols in range(1, n + 1):
            rows = math.ceil(n / cols)
            cw, ch = inner.w / cols, inner.h / rows
            vp = text_fit.line(self.VALUE_SAMPLE, cw - 6, self.ruler, fs)[0]
            vh = self.linespace(vp)
            for max_lines in (1, 2):
                got = text_fit.largest(labels, cw - 6, self.ruler, fs, max_lines=max_lines)
                if not got:
                    continue
                lp, lines = got
                lh = self.linespace(lp) * max(len(v) for v in lines.values())
                size = min(cw - 8, ch - lh - vh - 8 - max(6, vh // 2), 0.9 * min(cw, ch))
                if size < self.SMALLEST_CONTROL:
                    continue
                cands.append((lp >= floor, size, cols * rows - n, lp,
                              dict(cols=cols, rows=rows, cw=cw, ch=ch, lp=lp, lines=lines, lh=lh, vp=vp, vh=vh,
                                   size=int(size))))
        legible = [c for c in cands if c[0]] or cands
        if legible:
            top = max(c[1] for c in legible)
            return min((c for c in legible if c[1] >= 0.9 * top), key=lambda c: (c[2], -c[3], -c[1]))[4]
        # no grid gives a control of SMALLEST_CONTROL: one row, labels at MIN_FS cut to their cells
        cols = max(1, n)
        cw, ch = inner.w / cols, inner.h
        lp = text_fit.MIN_FS
        lines = {t: [text_fit.cut(t, cw - 6, self.ruler, lp)] for t in labels}
        vp = lp
        lh, vh = self.linespace(lp), self.linespace(vp)
        return dict(cols=cols, rows=1, cw=cw, ch=ch, lp=lp, lines=lines, lh=lh, vp=vp, vh=vh,
                    size=int(max(8, min(cw - 8, ch - lh - vh - 8))))

    def build_matrix(self, matrix, indices, box):
        """A section laid out as its matrix: a column per head, a row per row, each cell the control the layout names
        there (none for a null); the heads above, the rows' labels at the left. A control of the section the matrix
        does not place is drawn after it, in a row of its own."""
        cfg = zynthian_gui_config
        cells = matrix["cells"]
        heads, rows = matrix.get("heads") or [], matrix.get("rows") or []
        ncols = max(len(r) for r in cells)
        lw = min(64, box.w * 0.12)
        hh = max(10, int(cfg.font_size * 0.8))
        placed = {str(k) for r in cells for k in r if k is not None}
        extra = [i for i in indices if self.symbols[i] not in placed]
        nrows = len(cells) + (1 if extra else 0)
        cw, ch = (box.w - lw) / ncols, (box.h - hh) / nrows
        labels, px = self.fitting([h.get("label") or "" for h in heads[:ncols]], cw - 2)
        for k, label in enumerate(labels):
            self.text(box.x + lw + (k + 0.5) * cw, box.y, label, cfg.color_tx, anchor="n", size=px)
        row_labels, row_px = self.fitting([(rows[r].get("label") if r < len(rows) else "") or "" for r in range(len(cells))],
                                          lw - 2)
        for r, row in enumerate(cells):
            self.text(box.x, box.y + hh + (r + 0.5) * ch, row_labels[r], cfg.color_tx_off, anchor="w", size=row_px)
            for k, symbol in enumerate(row):
                if symbol is not None and str(symbol) in self.symbols:
                    self.build_control(self.symbols.index(str(symbol)),
                                       Box(box.x + lw + k * cw, box.y + hh + r * ch, cw, ch), labelled=False)
        for n, i in enumerate(extra):
            self.build_control(i, Box(box.x + lw + n * cw, box.y + hh + len(cells) * ch, cw, ch))

    # ---- a control: knob, switch or selector, the controller's drawing at the cell's size

    def build_control(self, i, box, labelled=True, grid=None):
        """<labelled>: the control's label above it; a matrix's cell is named by its head and its row instead. <grid>:
        the section's grid (grid()): the label, the control and the value as one group centred in the cell; without
        it (a matrix's cell) the label at the cell's top and the value at its foot."""
        cfg = zynthian_gui_config
        z = self.zctrls.get(self.symbols[i])
        label = self.label_of(i)
        cell = {"box": box}
        if grid:
            label_px, value_px, size = grid["lp"], grid["vp"], grid["size"]
            group = grid["lh"] + 3 + size + 3 + grid["vh"]
            gtop = box.y + (box.h - group) / 2
            lines = grid["lines"].get(label) or [label]
            ls = self.linespace(label_px)
            cell["label"] = self.text(box.x + box.w / 2, gtop + grid["lh"] - ls * len(lines), "\n".join(lines),
                                      cfg.color_tx_off, anchor="n", size=label_px, justify="center")
            top = gtop + grid["lh"] + 3
            value_y, value_anchor = top + size + 3, "n"
        else:
            label_px = text_fit.line(label, box.w - 2, self.ruler, cfg.font_size)[0] if labelled else 0
            value_px = text_fit.line(self.VALUE_SAMPLE, box.w - 2, self.ruler, cfg.font_size)[0]
            # a cell too short for its texts drops the value first, then the label: texts never overlap a control
            if box.h < label_px + value_px + 14:
                value_px = 0
            if box.h < label_px + 12:
                labelled, label_px = False, 0
            if labelled:
                cell["label"] = self.text(box.x + box.w / 2, box.y + 1, text_fit.cut(label, box.w - 2, self.ruler, label_px),
                                          cfg.color_tx_off, anchor="n", size=label_px)
            top = box.y + (label_px + 3 if labelled else 1)  # the label above, the value below: the control between
            size = int(max(8, min(box.w - 4, box.y + box.h - top - value_px - 3)))
            value_y, value_anchor = box.y + box.h - 1, "s"
        self.cells[i] = cell
        if z is None:  # a control no controller answers: its label alone
            cell["kind"] = None
            return
        kind = {"switch": "switch", "selector": "selector", "fader": "knob"}[gestures.widget_of(z)]
        cell["kind"] = kind
        cx, cy = box.x + box.w / 2, top + size / 2
        if value_px:
            cell["value"] = self.text(cx, value_y, "", cfg.color_ctrl_tx, anchor=value_anchor, size=value_px)
            cell["value_fit"] = (box.w - 4, value_px)
        if kind == "knob":
            r = size / 2
            cell["centre"] = (cx, cy, r)
            if vintage():
                face = tk_look.knob_face(int(2 * r), tk_look.tokens(), tk_look.geometry())
                cell["face"] = self.image(face, cx - int(r), cy - int(r))
                width = max(2, round(r * tk_look.G("KNOB_POINTER_WIDTH")))
                cell["pointer"] = self.add(self.c.create_line(cx, cy, cx, cy, fill=cfg.color_knob_pointer, width=width,
                                                              capstyle="round"))
            else:  # stock: upstream's arc, its ring in the off colour and the value in the on colour
                aw = max(2, int(r / 4))
                ring = (cx - r + aw / 2, cy - r + aw / 2, cx + r - aw / 2, cy + r - aw / 2)
                self.add(self.c.create_arc(*ring, start=-45, extent=270, style="arc", outline=cfg.color_off, width=aw))
                cell["arc"] = self.add(self.c.create_arc(*ring, start=225, extent=0, style="arc", outline=cfg.color_on,
                                                         width=aw))
        elif kind == "switch":
            h = max(8, int(size * 0.35))
            w = 2 * h
            l, t = cx - w / 2, cy - h / 2
            cell["pill"] = (l, t, l + w, t + h)
            track = getattr(cfg, "color_switch_track", None) or cfg.color_off
            cell["track"] = [self.add(self.c.create_oval(l, t, l + h, t + h, fill=track, width=0)),
                             self.add(self.c.create_oval(l + w - h, t, l + w, t + h, fill=track, width=0)),
                             self.add(self.c.create_rectangle(l + h / 2, t, l + w - h / 2, t + h, fill=track, width=0))]
            thumb = getattr(cfg, "color_switch_thumb", None) or cfg.color_tx
            cell["thumb"] = self.add(self.c.create_oval(l + 2, t + 2, l + h - 2, t + h - 2, fill=thumb, width=0))
        else:  # selector: a strip, the chosen segment in the on colour
            h = max(8, int(size * 0.3))
            l, t, rgt = box.x + 4, cy - h / 2, box.x + box.w - 4
            cell["strip"] = (l, t, rgt, t + h)
            self.add(self.c.create_rectangle(l, t, rgt, t + h, fill=cfg.color_panel_hl, outline=cfg.color_off))
            cell["chosen"] = self.add(self.c.create_rectangle(l, t, l, t + h, fill=cfg.color_on, width=0))
        if self.table is None:
            return
        travel = gestures.Travel.of(z, self.table["thresholds"])
        g = gestures.Gestures(kind, travel, lambda z=z: z.value, lambda v, z=z: z.set_value(v),
                              (box.x, box.y, box.w, box.h), orientation="vertical", travel_px=max(1, box.h),
                              on_word=lambda word, z=z: self.on_word(z, word), readonly=bool(z.readonly),
                              table=self.table)
        self.gestures.append((g, i))

    def photo_of(self, pil):
        """The Tk photo of a PIL image: the one call that needs a display."""
        from PIL import ImageTk
        return ImageTk.PhotoImage(pil)

    def image(self, pil, x, y):
        photo = self.photo_of(pil)
        self.photos.append(photo)  # Tk keeps no reference to the photo
        return self.add(self.c.create_image(x, y, anchor="nw", image=photo))

    # ---- a bar group: a column per bar, the fill moved by coords

    def build_bars(self, members, labels, box):
        cfg = zynthian_gui_config
        if not members:
            return
        lh = max(9, int(cfg.font_size * 0.6))
        bw = box.w / len(members)
        longest = max([len(t) for t in labels] + [1])
        every = max(1, math.ceil(longest * 0.6 * (lh - 2) / bw))  # a label every n bars, so the labels do not overlap
        bars, columns = [], []
        for n, i in enumerate(members):
            b = Box(box.x + n * bw + 1, box.y, max(2, bw - 2), box.h - lh - 2)
            self.add(self.c.create_rectangle(*b.rect(), fill=cfg.color_off, width=0))
            fill = self.add(self.c.create_rectangle(b.x, b.y + b.h, b.x + b.w, b.y + b.h, fill=cfg.color_on, width=0))
            if n < len(labels) and n % every == 0:
                self.text(b.x + b.w / 2, box.y + box.h, labels[n], cfg.color_tx_off, anchor="s", size=lh - 2)
            z = self.zctrls.get(self.symbols[i])
            # a bipolar travel (a gain about 0 dB) fills from its zero, as its zero line shows
            zero = None
            if z is not None and z.value_min < 0 < z.value_max and not z.ticks:
                zero = gestures.Travel.of(z, self.table["thresholds"]).position(0) if self.table else \
                    -z.value_min / (z.value_max - z.value_min)
                self.add(self.c.create_line(b.x, b.y + b.h * (1 - zero), b.x + b.w, b.y + b.h * (1 - zero),
                                            fill=cfg.color_tx_off))
            self.cells[i] = {"kind": "bar", "box": b, "fill": fill, "zero": zero}
            if z is not None and self.table is not None:
                bars.append((gestures.Travel.of(z, self.table["thresholds"]), lambda z=z: z.value, lambda v, z=z: z.set_value(v),
                             (b.x, b.y, b.w, b.h)))
                columns.append(i)
        if bars:
            group = gestures.BarGroup(bars, on_word=lambda word, column=None, cols=columns:
                                      self.on_word(self.zctrls.get(self.symbols[cols[column or 0]]), word),
                                      table=self.table)
            self.bar_groups.append((group, columns))

    # ---- a curve display

    def build_curve(self, k, display, box):
        cfg = zynthian_gui_config
        words = axes()
        axis = next((code for code, word in words.items() if word == display.get("axis")), None)
        curve = {"box": box, "axis": axis, "points": None}
        self.curves[k] = curve
        self.add(self.c.create_rectangle(*box.rect(), fill=cfg.color_off, outline=cfg.color_panel_hl))
        if axis is None:  # the axis is the description's, never inferred: a display without one is refused
            say_once(("axis", display.get("axis")), "a %s display has the axis %r, none of %s: it is not drawn",
                     display.get("kind"), display.get("axis"), ", ".join(words[k] for k in sorted(words)))
            self.text(box.x + 4, box.y + 4, "no axis", cfg.color_tx_off)
            curve["refused"] = True
            return
        inner = Box(box.x + 4, box.y + 4, box.w - 8, box.h - 8 - max(9, int(cfg.font_size * 0.6)))
        curve["inner"] = inner
        curve["guide"] = self.add(self.c.create_line(inner.x, inner.y, inner.x, inner.y, fill=cfg.color_panel_hl))
        curve["spectrum"] = []  # bars, made when the first frame comes
        curve["line"] = self.add(self.c.create_line(inner.x, inner.y, inner.x, inner.y, fill=cfg.color_on, width=2))
        curve["stems"] = []
        curve["handles"] = []
        if axis == AXIS_LOG_FREQUENCY:
            self.build_handles(curve)
        self.text(box.x + 4, box.y + box.h - 2, display.get("basis") or "", cfg.color_tx_off, anchor="sw")

    def build_handles(self, curve):
        """A band's handle on a log-frequency curve, for each band whose frequency the layout's roles bind to a
        controller: a dot at (its frequency, its gain), moved by the gesture table's `handle` (a horizontal drag is the
        frequency, the second travel the band's Q). Placed by set_curve, once the curve's frame is known."""
        cfg = zynthian_gui_config
        bands = {}
        for r in self.part.get("roles") or []:
            if str(r.get("role", "")).startswith("band_"):
                bands.setdefault(r.get("index"), {})[r["role"]] = self.zctrls.get(str(r.get("symbol")))
        for index in sorted(k for k in bands if k is not None):
            b = bands[index]
            freq = b.get("band_freq")
            if freq is None:
                continue
            item = self.add(self.c.create_oval(0, 0, 0, 0, fill=cfg.color_on, outline=cfg.color_tx, state="hidden"))
            handle = {"item": item, "freq": freq, "gain": b.get("band_gain"), "gesture": None}
            if self.table is not None:
                q = b.get("band_q")
                second = (gestures.Travel.of(q, self.table["thresholds"]), lambda q=q: q.value,
                          lambda v, q=q: q.set_value(v)) if q is not None else None
                handle["gesture"] = gestures.Gestures(
                    "handle", gestures.Travel.of(freq, self.table["thresholds"]), lambda z=freq: z.value,
                    lambda v, z=freq: z.set_value(v), (0, 0, 0, 0), orientation="horizontal",
                    travel_px=max(1, curve["inner"].w), on_word=lambda word, z=freq: self.on_word(z, word),
                    readonly=bool(freq.readonly), table=self.table, second=second)
            curve["handles"].append(handle)

    def place_handles(self, curve):
        x0, x1, lo, hi = curve["frame"]
        inner = curve["inner"]
        r = max(4, int(min(inner.w, inner.h) / 30))
        for h in curve["handles"]:
            f = h["freq"].value
            if not (f and f > 0):
                continue
            x = inner.x + (math.log10(f) - x0) / (x1 - x0) * inner.w
            g = h["gain"].value if h["gain"] is not None else 0.0
            y = inner.y + inner.h - (min(hi, max(lo, g)) - lo) / (hi - lo) * inner.h
            x = min(inner.x + inner.w, max(inner.x, x))
            self.c.coords(h["item"], x - r, y - r, x + r, y + r)
            self.c.itemconfig(h["item"], state="normal")
            if h["gesture"] is not None:
                h["gesture"].target = (x - 2 * r, y - 2 * r, 4 * r, 4 * r)

    def set_curve(self, k, points):
        curve = self.curves.get(k)
        if not curve or curve.get("refused") or len(points) < 2:
            return
        inner, axis = curve["inner"], curve["axis"]
        xs, ys = [p[0] for p in points], [p[1] for p in points]
        if axis == AXIS_LOG_FREQUENCY:
            if not all(x > 0 for x in xs):
                return
            hi = max(6.0, max(abs(y) for y in ys))
            hi = math.ceil(hi / 6) * 6
            lo = -hi
            x0, x1 = math.log10(xs[0]), math.log10(xs[-1])
            fx = lambda x: math.log10(x)  # noqa: E731
            self.c.coords(curve["guide"], inner.x, inner.y + inner.h / 2, inner.x + inner.w, inner.y + inner.h / 2)
        else:  # linear: input and output on one span, the unity line; time: from 0 to the last point
            lo, hi = min(min(xs), min(ys)), max(max(xs), max(ys))
            x0, x1 = (lo, hi) if axis == AXIS_LINEAR else (0.0, max(xs))
            fx = lambda x: x  # noqa: E731
            if axis == AXIS_LINEAR:
                self.c.coords(curve["guide"], inner.x, inner.y + inner.h, inner.x + inner.w, inner.y)
        if not (x1 > x0 and hi > lo):
            return
        curve["frame"] = (x0, x1, lo, hi)
        xy = []
        for x, y in points:
            xy += [inner.x + (fx(x) - x0) / (x1 - x0) * inner.w, inner.y + inner.h - (y - lo) / (hi - lo) * inner.h]
        self.c.coords(curve["line"], *xy)
        if curve.get("handles"):
            self.place_handles(curve)

    def set_stems(self, k, stems):
        """A delay's taps on its time axis: a line per tap from the floor to its level, shaded by its own shade."""
        curve = self.curves.get(k)
        if not curve or curve.get("refused") or curve["axis"] != AXIS_TIME:
            return
        cfg = zynthian_gui_config
        inner = curve["inner"]
        for item in curve["stems"]:
            self.c.delete(item)
        curve["stems"] = []
        if not stems:
            return
        t1 = max(1.0, max(s[0] for s in stems)) * 1.1
        lo = min(-60.0, min(s[1] for s in stems))
        for t, db, shade, letter in stems:
            x = inner.x + t / t1 * inner.w
            y = inner.y + inner.h - (db - lo) / (0.0 - lo) * inner.h
            colour = tk_look._hex(tk_look._mix(tk_look._rgb(cfg.color_off), tk_look._rgb(cfg.color_on), shade))
            curve["stems"].append(self.c.create_line(x, inner.y + inner.h, x, y, fill=colour, width=3))
            if letter.strip():
                curve["stems"].append(self.c.create_text(x, y - 2, anchor="s", text=letter, fill=cfg.color_tx_off))

    def set_spectrum_draw(self, word):
        """How the next frames are drawn: one of panel_data.RTA_DRAWS, bars (a bar per band) or line (a line joining the
        band levels, coloured as the bars are; in both the input stays the thin line over it). Any other is refused."""
        if word not in panel_data.RTA_DRAWS:
            raise ValueError(f"no spectrum drawing {word!r}")
        self.spectrum_draw = word

    def set_spectrum(self, k, frame, mode, delta, window):
        """The measured spectrum under a log-frequency curve: True when this display takes one (the widget asks with
        no frame first), False on any other display. A frame's bands are bars, or a line (set_spectrum_draw), in the
        level window omx-dsp declares."""
        curve = self.curves.get(k)
        if not curve or curve.get("refused") or curve["axis"] != AXIS_LOG_FREQUENCY or not window:
            return False
        if "spectrum_line" not in curve:  # the input over the output's fill, in both
            curve["spectrum_line"] = self.c.create_line(0, 0, 0, 0, fill=zynthian_gui_config.color_tx_off, width=1,
                                                        state="hidden")
        curve.setdefault("spectrum_trace", [])  # the line style's segments, one between each two bands
        if frame is None:
            for item in curve["spectrum"] + curve["spectrum_trace"] + [curve["spectrum_line"]]:
                self.c.itemconfig(item, state="hidden")
            return True
        cfg = zynthian_gui_config
        inner = curve["inner"]
        db_min, db_max, _ = window
        hz = frame["hz"]
        tap = frame.get("diff") if delta and frame.get("diff") is not None else None
        post, pre = frame.get("post"), frame.get("pre")
        levels = tap or (((pre or post) if mode == "pre" else (post or pre)) or ((), ()))[0]
        line = pre[0] if mode == "both" and tap is None and post and pre else None  # both: the input as a line
        deadband = panel_data.rta_deadband() if tap is not None else 0.0
        if len(curve["spectrum"]) != len(hz):
            for item in curve["spectrum"]:
                self.c.delete(item)
            curve["spectrum"] = [self.c.create_rectangle(0, 0, 0, 0, fill=cfg.color_low_on, width=0) for _ in hz]
            for item in curve["spectrum"]:
                self.c.tag_lower(item, curve["line"])
        if len(curve["spectrum_trace"]) != max(0, len(hz) - 1):
            for item in curve["spectrum_trace"]:
                self.c.delete(item)
            curve["spectrum_trace"] = [self.c.create_line(0, 0, 0, 0, fill=cfg.color_low_on, width=2, state="hidden")
                                       for _ in hz[1:]]
            for item in curve["spectrum_trace"]:
                self.c.tag_lower(item, curve["line"])
        as_line = self.spectrum_draw == "line"
        trace = []  # (x, y, colour) of each band, for the line style
        x0, x1 = math.log10(20.0), math.log10(20000.0)
        if curve.get("frame"):
            x0, x1 = curve["frame"][:2]
        edges = [math.log10(hz[0]) - (math.log10(hz[1]) - math.log10(hz[0])) / 2]
        edges += [(math.log10(a) + math.log10(b)) / 2 for a, b in zip(hz, hz[1:])]
        edges += [math.log10(hz[-1]) + (math.log10(hz[-1]) - math.log10(hz[-2])) / 2]
        for n, item in enumerate(curve["spectrum"]):
            db = levels[n] if n < len(levels) else float("-inf")
            u = (min(db_max, max(db_min, db)) - db_min) / (db_max - db_min) if math.isfinite(db) else 0.0
            if tap is not None:  # the delta about the window's middle
                u = 0.5 + max(-0.5, min(0.5, db / (db_max - db_min)))
            l = inner.x + (edges[n] - x0) / (x1 - x0) * inner.w
            r = inner.x + (edges[n + 1] - x0) / (x1 - x0) * inner.w
            l, r = max(inner.x, l), min(inner.x + inner.w, r - 1)
            bottom = inner.y + inner.h if tap is None else inner.y + inner.h / 2
            self.c.coords(item, l, bottom, r, inner.y + inner.h - u * inner.h)
            if tap is None:  # a bar in the bars' colour; the line style's trace in the text grey, apart from the red curve
                colour = cfg.color_tx_off if as_line else cfg.color_low_on
            elif not math.isfinite(db) or abs(db) <= deadband:
                colour = cfg.color_off  # within omx-dsp's deadband: no change
            else:
                colour = cfg.color_hl if db > 0 else cfg.color_info  # a boost, a cut
            self.c.itemconfig(item, state="normal" if r > l and not as_line else "hidden", fill=colour)
            x = inner.x + (math.log10(hz[n]) - x0) / (x1 - x0) * inner.w
            flat = tap is not None and colour == cfg.color_off  # the line runs flat about the middle in the deadband
            trace.append((min(inner.x + inner.w, max(inner.x, x)), inner.y + inner.h - (0.5 if flat else u) * inner.h, colour))
        for n, item in enumerate(curve["spectrum_trace"]):
            (xa, ya, ca), (xb, yb, cb) = trace[n], trace[n + 1]
            # a segment takes its bands' colour; between a boost and a cut, the louder end's
            colour = ca if ca == cb or tap is None else (ca if abs(ya - (inner.y + inner.h / 2)) >= abs(yb - (inner.y + inner.h / 2)) else cb)
            self.c.coords(item, xa, ya, xb, yb)
            self.c.itemconfig(item, state="normal" if as_line else "hidden", fill=colour)
        if line is None:
            self.c.itemconfig(curve["spectrum_line"], state="hidden")
        else:
            points = []
            for n, f in enumerate(hz):
                db = line[n] if n < len(line) else float("-inf")
                u = (min(db_max, max(db_min, db)) - db_min) / (db_max - db_min) if math.isfinite(db) else 0.0
                points += [inner.x + (math.log10(f) - x0) / (x1 - x0) * inner.w, inner.y + inner.h - u * inner.h]
            self.c.coords(curve["spectrum_line"], *points)
            # in the line style the output's trace is the same grey: the input then runs dashed, so the two read apart
            self.c.itemconfig(curve["spectrum_line"], state="normal", dash=(4, 3) if as_line else "")
            self.c.tag_raise(curve["spectrum_line"])
            self.c.tag_lower(curve["spectrum_line"], curve["line"])
        return True

    # ---- the meters: omx-dsp's view law through its door

    def build_meters(self, box):
        cfg = zynthian_gui_config
        lh = max(9, int(cfg.font_size * 0.6))
        for n, m in enumerate(self.part.get("meters") or []):
            b = Box(box.x + n * 16, box.y, 12, box.h - lh - 2)
            self.add(self.c.create_rectangle(*b.rect(), fill=cfg.color_off, width=0))
            label = (m.get("label") or m["symbol"])[:1]
            self.text(b.x + b.w / 2, box.y + box.h, label, cfg.color_tx_off, anchor="s", size=max(6, lh - 2))
            part = {"box": b}
            try:
                part["view"] = meter_view.Meter(m.get("min", -60), m.get("max", 0), kind=m.get("kind"))
            except meter_view.Absent as e:
                say_once(("meter", str(e)), "%s: the panel's meters are not drawn", e)
                self.meter_parts[n] = part
                continue
            part["fill"] = self.add(self.c.create_rectangle(b.x, b.y + b.h, b.x + b.w, b.y + b.h, fill=cfg.color_on, width=0))
            part["marker"] = self.add(self.c.create_line(b.x, b.y + b.h, b.x + b.w, b.y + b.h, fill=cfg.color_hl, width=2))
            self.meter_parts[n] = part

    def set_meter(self, i, value, elapsed):
        part = self.meter_parts.get(i)
        if not part or "view" not in part:
            return
        fill, marker = part["view"].tick(value, elapsed)
        b = part["box"]
        if part["view"].down:  # a gain reduction hangs from the top
            self.c.coords(part["fill"], b.x, b.y, b.x + b.w, b.y + b.h * fill)
            y = b.y + b.h * marker
        else:
            self.c.coords(part["fill"], b.x, b.y + b.h * (1 - fill), b.x + b.w, b.y + b.h)
            y = b.y + b.h * (1 - marker)
        self.c.coords(part["marker"], b.x, y, b.x + b.w, y)

    # ---- values: items move, no image

    def set_title(self, brand, name):
        pass  # the screen's title bar names the processor

    def set_surface(self, width, height, scale=1.0):
        pass  # laid out at construction for its size: the widget builds a new view on a resize

    def set_travel(self, *args):
        pass  # the travel is the controller's own (Travel.of), read by the gestures

    def show_value(self, cell, text):
        """A value's text in its cell: at the cell's value size when it fits, else smaller down to MIN_FS, else cut
        (zynthian_text_fit.line): a long word ("Sawtooth Up") never runs into the next cell."""
        room, px = cell.get("value_fit") or (None, None)
        if room is None:
            self.c.itemconfig(cell["value"], text=text)
            return
        size, shown = text_fit.line(str(text), room, self.ruler, px)
        self.c.itemconfig(cell["value"], text=shown, font=(zynthian_gui_config.font_family, -int(size)))

    def set_value(self, i, fraction, text):
        cell = self.cells.get(i)
        if not cell:
            return
        f = min(1.0, max(0.0, fraction))
        kind = cell.get("kind")
        if "value" in cell:
            self.show_value(cell, text)
        if kind == "knob":
            cx, cy, r = cell["centre"]
            if "pointer" in cell:
                travel = tk_look.G("KNOB_TRAVEL")
                a = math.radians(-travel / 2 + travel * f)
                r0, r1 = tk_look.G("KNOB_POINTER_FROM") * r, tk_look.G("KNOB_POINTER_TO") * r
                self.c.coords(cell["pointer"], cx + math.sin(a) * r0, cy - math.cos(a) * r0, cx + math.sin(a) * r1,
                              cy - math.cos(a) * r1)
            else:
                self.c.itemconfig(cell["arc"], start=225, extent=-270 * f)
        elif kind == "switch":
            l, t, r, b = cell["pill"]
            h = b - t
            on = f >= 0.5
            x = (r - h + 2) if on else (l + 2)
            self.c.coords(cell["thumb"], x, t + 2, x + h - 4, b - 2)
            cfg = zynthian_gui_config
            colour = cfg.color_on if on else (getattr(cfg, "color_switch_track", None) or cfg.color_off)
            for item in cell["track"]:
                self.c.itemconfig(item, fill=colour)
        elif kind == "bar":
            b = cell["box"]
            base = 0.0 if cell.get("zero") is None else cell["zero"]
            lo, hi = min(base, f), max(base, f)
            self.c.coords(cell["fill"], b.x, b.y + b.h * (1 - hi), b.x + b.w, b.y + b.h * (1 - lo))

    def set_choice(self, i, at, count, text):
        cell = self.cells.get(i)
        if not cell:
            return
        if "value" in cell:
            self.show_value(cell, text)
        if cell.get("kind") == "selector":
            l, t, r, b = cell["strip"]
            seg = (r - l) / max(1, count)
            self.c.coords(cell["chosen"], l + seg * at, t + 2, l + seg * (at + 1), b - 2)
        elif cell.get("kind") in ("knob", "switch", "bar"):
            self.set_value(i, at / max(1, count - 1), text)

    def draw(self, width=None, height=None, scale=1.0):
        """Nothing to convert: every value already moved its items. (None, None): no pixels, no dirty rectangles."""
        return None, None

    def close(self):
        for item in self.items:
            self.c.delete(item)
        for curve in self.curves.values():
            line = [curve["spectrum_line"]] if "spectrum_line" in curve else []
            for item in curve.get("stems", []) + curve.get("spectrum", []) + curve.get("spectrum_trace", []) + line:
                self.c.delete(item)
        self.items, self.photos, self.cells, self.curves, self.meter_parts = [], [], {}, {}, {}

    # ---- input: the gesture table's words, through zynthian_panel_gestures

    def target(self, x, y):
        for curve in self.curves.values():
            for h in curve.get("handles") or []:
                if h["gesture"] is not None and h["gesture"].inside(x, y):
                    return h["gesture"]
        for group, _ in self.bar_groups:
            if group.column(x, y) is not None:
                return group
        for g, _ in self.gestures:
            if g.inside(x, y):
                return g
        return None

    # a press, its motion and its release: the strips' routing (zynthian_panel_gestures.Held), a second finger the held
    # control's; looked up when called, so a stand-in of the gestures module never becomes this class's base

    def press(self, x, y, t, pid="mouse1", ptype="mouse"):
        return gestures.Held.press(self, x, y, t, pid, ptype)

    def motion(self, x, y, t, pid="mouse1", fine=False):
        return gestures.Held.motion(self, x, y, t, pid, fine)

    def release(self, x, y, t, pid="mouse1"):
        return gestures.Held.release(self, x, y, t, pid)

    def step(self, x, y, n, t, coarse=False):
        g = self.target(x, y)
        if g:
            g.step(n, t, coarse=coarse, source="wheel")

    def key(self, name, t, shift=False, selected=None):
        g = next((g for g, i in self.gestures if self.zctrls.get(self.symbols[i]) is selected), None) if selected else None
        if g:
            g.key(name, t, shift=shift)

    def tick(self, t):
        for g, _ in self.gestures:
            g.tick(t)
        for curve in self.curves.values():
            for h in curve.get("handles") or []:
                if h["gesture"] is not None:
                    h["gesture"].tick(t)
        for group, _ in self.bar_groups:
            group.tick(t)
