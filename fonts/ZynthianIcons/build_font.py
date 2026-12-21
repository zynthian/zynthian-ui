#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# ******************************************************************************
# ZYNTHIAN PROJECT: Zynthian Icons font builder
#
# Builds ZynthianIcons.ttf, a small icon font used by zynthian-ui.
# Icons:
# All icons are a badge with a symbol knocked out of it:
#  + SFZ: the official SFZ format logo (sfz_logo.svg, from https://sfzformat.com, CC0).
#  + SF2: "SF2" in thick rounded strokes, like the usual SF2 file icons.
#  + LV2: the classic LV2 badge: heavy "LV" and a superscript "2".
#  + H2: a blocky "H2", after the Hydrogen logo.
#  + Engine (standalone, not a plugin): a gear.
#  + Others: a short type label (e.g. "GIG"). The label
#    letters are taken from Rajdhani Bold (SIL Open Font License, see OFL-Rajdhani.txt),
#    so this font is distributed under the OFL too.
# Glyphs are monochrome: they take the text color.
#
# The icons are mapped to the Unicode Private Use Area (U+EB00...). Text in the UI
# font that contains these characters is rendered with this font by fontconfig's
# fallback, so a listbox item can show an icon followed by text.
#
# Usage: ./build_font.py  (needs python3-fonttools) => writes ZynthianIcons.ttf
#
# Copyright (C) 2026 Fernando Moyano <jofemodo@zynthian.org>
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
from fontTools.ttLib import TTFont
from fontTools.fontBuilder import FontBuilder
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.pens.transformPen import TransformPen
from fontTools.pens.reverseContourPen import ReverseContourPen
from fontTools.pens.boundsPen import BoundsPen
from fontTools.pens.cu2quPen import Cu2QuPen
from fontTools.pens.recordingPen import RecordingPen
from fontTools.svgLib import SVGPath

FONTS_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LABEL_FONT = "Rajdhani/Rajdhani-Bold.ttf"  # Default label font, relative to FONTS_DIR
SFZ_LOGO_FPATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sfz_logo.svg")

FAMILY_NAME = "Zynthian Icons"
STYLE_NAME = "Regular"
VERSION = "1.0"

# Icons: glyph name => (codepoint, builder function name or (label, label font)). In a label, a "|" splits
# the badge in 2 parts. Keep in step with type_icons in zyngui/zynthian_gui_engine.py
ICONS = {
    "sfz": (0xEB00, "build_sfz_glyph"),
    "sf2": (0xEB01, "build_sf2_glyph"),
    "gig": (0xEB02, ("GIG", LABEL_FONT)),
    "h2": (0xEB03, "build_h2_glyph"),
    "lv2": (0xEB04, "build_lv2_glyph"),
    "engine": (0xEB05, "build_gear_glyph"),
}

# Metrics (font units). The badge spans the UI font's cap height plus some margin.
UPM = 1000
ASCENT = 990
DESCENT = 285
BADGE_W = 1800          # Badge width
BADGE_H = 1060           # Badge height
BOTTOM = -200           # Badge bottom
RADIUS = 150            # Badge corner radius
LABEL_H = 800           # Label cap height
LABEL_MAX_W = 1660      # Max label width (it's condensed horizontally if wider)
LABEL_TRACKING = 30     # Extra space between label letters
SPLIT_GAP = 120          # Gap between the parts of a split badge
LSB = 40                # Space before the badge
RSB = 90                # Space after the badge
ADVANCE = LSB + BADGE_W + RSB


def draw_rounded_rect(pen, x0, y0, x1, y1, r):
    """Clockwise rounded rectangle (TrueType outer contour)"""
    pen.moveTo((x0 + r, y0))
    pen.qCurveTo((x0, y0), (x0, y0 + r))
    pen.lineTo((x0, y1 - r))
    pen.qCurveTo((x0, y1), (x0 + r, y1))
    pen.lineTo((x1 - r, y1))
    pen.qCurveTo((x1, y1), (x1, y1 - r))
    pen.lineTo((x1, y0 + r))
    pen.qCurveTo((x1, y0), (x1 - r, y0))
    pen.closePath()


def draw_hole(pen, x0, y0, x1, y1):
    """Counter-clockwise rectangle (TrueType hole)"""
    pen.moveTo((x0, y0))
    pen.lineTo((x1, y0))
    pen.lineTo((x1, y1))
    pen.lineTo((x0, y1))
    pen.closePath()


def draw_label(pen, label, label_font, x_center, y_base, y0, y1):
    """Knock out the label: its letter contours are drawn reversed inside the badge.
    A "|" in the label is a gap from y0 to y1 that splits the badge."""
    glyph_set = label_font.getGlyphSet()
    cmap = label_font.getBestCmap()
    hmtx = label_font["hmtx"]
    scale = LABEL_H / label_font["OS/2"].sCapHeight
    # Layout: list of (glyph name or None for split, width)
    items = []
    for c in label:
        if c == "|":
            items.append((None, SPLIT_GAP + LABEL_TRACKING))
        else:
            if items and items[-1][0] is not None:
                items.append(("", LABEL_TRACKING))
            n = cmap[ord(c)]
            items.append((n, hmtx[n][0] * scale))
    width = sum(w for n, w in items)
    xscale = min(1.0, LABEL_MAX_W / width)
    x = x_center - width * xscale / 2
    for n, w in items:
        w *= xscale
        if n is None:
            gx = x + w / 2
            draw_hole(pen, gx - SPLIT_GAP / 2, y0, gx + SPLIT_GAP / 2, y1)
        elif n:
            tpen = TransformPen(ReverseContourPen(pen), (scale * xscale, 0, 0, scale, x, y_base))
            glyph_set[n].draw(tpen)
        x += w


def build_badge_glyph(label, label_font):
    pen = TTGlyphPen(None)
    x0 = LSB
    y0 = BOTTOM
    draw_rounded_rect(pen, x0, y0, x0 + BADGE_W, y0 + BADGE_H, RADIUS)
    draw_label(pen, label, label_font, x0 + BADGE_W / 2, y0 + (BADGE_H - LABEL_H) / 2, y0, y0 + BADGE_H)
    return pen.glyph()


def draw_polygon(pen, points, hole=False):
    """Polygon with the right TrueType direction: clockwise for a fill, counter-clockwise for a hole"""
    area = sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(points, points[1:] + points[:1]))
    if (area < 0) == hole:
        points = points[::-1]
    pen.moveTo(points[0])
    for pt in points[1:]:
        pen.lineTo(pt)
    pen.closePath()


# Stroked letters layout (font units). Letters are polylines with rounded corners, drawn with a round pen.
STROKE_LETTERS = {
    # Letter box is 0..1 in both axes. Each letter is a list of strokes: (polyline, round start, round end).
    # A corner given as (x, y, 0) is square. Strokes must not overlap: they are knocked out of the badge.
    "S": [([(1, 1), (0, 1), (0, 0.5), (1, 0.5), (1, 0), (0, 0)], True, True)],
    "F": [([(1, 1), (0, 1), (0, 0)], True, True), ([("stem", 0.5), (0.8, 0.5)], False, True)],
    "2": [([(0, 1), (1, 1), (1, 0.5), (0, 0.5), (0, 0, 0), (1, 0)], True, True)],
}
SF2_STROKE = 150        # Stroke width
SF2_LETTER_W = 470      # Letter width (outer)
SF2_LETTER_H = 680      # Letter height (outer)
SF2_LETTER_GAP = 60     # Space between letters
SF2_CORNER_R = 140      # Corner radius (stroke center line). Limited to half the length of the segments.


def stroke_outline(points, w, r, round_start=True, round_end=True):
    """Outline of a polyline drawn with a pen of width w, with corners rounded with radius r
    (a point (x, y, 0) is a square corner) and round or flat ends. Returns a closed polygon."""
    import math
    radius = [p[2] if len(p) > 2 else r for p in points]
    points = [(p[0], p[1]) for p in points]
    # Center line, sampled: arcs at the corners
    center = [points[0]]
    for i in range(1, len(points) - 1):
        v = points[i]
        din = (v[0] - points[i - 1][0], v[1] - points[i - 1][1])
        dout = (points[i + 1][0] - v[0], points[i + 1][1] - v[1])
        lin = math.hypot(*din)
        lout = math.hypot(*dout)
        din = (din[0] / lin, din[1] / lin)
        dout = (dout[0] / lout, dout[1] / lout)
        ri = min(radius[i], lin / 2, lout / 2)
        if ri <= 0:
            center.append(v)
            continue
        a = (v[0] - din[0] * ri, v[1] - din[1] * ri)
        c = (a[0] + dout[0] * ri, a[1] + dout[1] * ri)
        a0 = math.atan2(a[1] - c[1], a[0] - c[0])
        a1 = math.atan2(v[1] + dout[1] * ri - c[1], v[0] + dout[0] * ri - c[0])
        if a1 - a0 > math.pi:
            a1 -= 2 * math.pi
        elif a0 - a1 > math.pi:
            a1 += 2 * math.pi
        steps = 8
        center += [(c[0] + ri * math.cos(a0 + (a1 - a0) * k / steps), c[1] + ri * math.sin(a0 + (a1 - a0) * k / steps))
                   for k in range(steps + 1)]
    center.append(points[-1])
    # Drop repeated points
    center = [p for k, p in enumerate(center) if k == 0 or math.dist(p, center[k - 1]) > 1e-6]
    n = len(center)
    # Mitered offsets on both sides
    left = []
    right = []
    for k in range(n):
        dirs = []
        if k > 0:
            dirs.append((center[k][0] - center[k - 1][0], center[k][1] - center[k - 1][1]))
        if k < n - 1:
            dirs.append((center[k + 1][0] - center[k][0], center[k + 1][1] - center[k][1]))
        normals = [(-dy / math.hypot(dx, dy), dx / math.hypot(dx, dy)) for dx, dy in dirs]
        nx = sum(v[0] for v in normals) / len(normals)
        ny = sum(v[1] for v in normals) / len(normals)
        miter = (w / 2) / (nx * nx + ny * ny)
        left.append((center[k][0] + nx * miter, center[k][1] + ny * miter))
        right.append((center[k][0] - nx * miter, center[k][1] - ny * miter))

    def cap(p, q, round_cap):
        """Points from p to q (both sides of an end), around the end"""
        if not round_cap:
            return []
        cx, cy = (p[0] + q[0]) / 2, (p[1] + q[1]) / 2
        a0 = math.atan2(p[1] - cy, p[0] - cx)
        return [(cx + w / 2 * math.cos(a0 - math.pi * k / 8), cy + w / 2 * math.sin(a0 - math.pi * k / 8))
                for k in range(1, 8)]

    outline = left + cap(left[-1], right[-1], round_end) + right[::-1] + cap(right[0], left[0], round_start)
    return [(round(x), round(y)) for x, y in outline]


def build_sf2_glyph():
    """Badge with "SF2" in thick rounded strokes knocked out"""
    pen = TTGlyphPen(None)
    draw_rounded_rect(pen, LSB, BOTTOM, LSB + BADGE_W, BOTTOM + BADGE_H, RADIUS)
    t = SF2_STROKE
    width = 3 * SF2_LETTER_W + 2 * SF2_LETTER_GAP
    x = LSB + (BADGE_W - width) / 2
    y = BOTTOM + (BADGE_H - SF2_LETTER_H) / 2
    # Stroke center line box
    cw = SF2_LETTER_W - t
    ch = SF2_LETTER_H - t
    for c in "SF2":
        for line, round_start, round_end in STROKE_LETTERS[c]:
            pts = []
            for p in line:
                if p[0] == "stem":
                    # Start at the right side of the letter stem
                    pts.append((x + t, y + t / 2 + p[1] * ch))
                else:
                    pts.append((x + t / 2 + p[0] * cw, y + t / 2 + p[1] * ch) + tuple(p[2:]))
            draw_polygon(pen, stroke_outline(pts, t, SF2_CORNER_R, round_start, round_end), hole=True)
        x += SF2_LETTER_W + SF2_LETTER_GAP
    return pen.glyph()


# Gear layout (font units)
GEAR_TEETH = 8          # Number of teeth
GEAR_R = 470            # Outer radius
GEAR_ROOT_R = 355       # Radius at the base of the teeth
GEAR_HOLE_R = 150       # Center hole radius
GEAR_TOOTH_TOP = 0.28   # Tooth width at the top, as a fraction of the tooth pitch
GEAR_TOOTH_BASE = 0.46  # Tooth width at the base, as a fraction of the tooth pitch


def build_gear_glyph():
    """Badge with a gear knocked out (its center hole stays filled)"""
    import math
    cx = LSB + BADGE_W / 2
    cy = BOTTOM + BADGE_H / 2
    pitch = 2 * math.pi / GEAR_TEETH
    points = []
    for i in range(GEAR_TEETH):
        a = math.pi / 2 + i * pitch
        for da, r in ((-GEAR_TOOTH_BASE / 2, GEAR_ROOT_R), (-GEAR_TOOTH_TOP / 2, GEAR_R),
                      (GEAR_TOOTH_TOP / 2, GEAR_R), (GEAR_TOOTH_BASE / 2, GEAR_ROOT_R)):
            points.append((round(cx + r * math.cos(a + da * pitch)), round(cy + r * math.sin(a + da * pitch))))
    pen = TTGlyphPen(None)
    draw_rounded_rect(pen, LSB, BOTTOM, LSB + BADGE_W, BOTTOM + BADGE_H, RADIUS)
    draw_polygon(pen, points, hole=True)
    hole = [(round(cx + GEAR_HOLE_R * math.cos(i * math.pi / 16)), round(cy + GEAR_HOLE_R * math.sin(i * math.pi / 16)))
            for i in range(32)]
    draw_polygon(pen, hole)
    return pen.glyph()


SFZ_LOGO_H = 860        # Max SFZ logo height
SFZ_LOGO_W = 1500       # Max SFZ logo width
SFZ_LOGO_BOLD = 18      # Outward offset of the logo outline, to make its strokes thicker (font units)


def flatten_contours(rpen, steps=6):
    """Flatten the recorded quadratic contours to polygons"""
    contours = []
    pts = []
    for op, args in rpen.value:
        if op == "moveTo":
            pts = [args[0]]
        elif op == "lineTo":
            pts.append(args[0])
        elif op == "qCurveTo":
            # Expand implied on-curve points. A None last point means a closed curve with no on-curve points.
            offs = list(args[:-1])
            on = args[-1]
            if on is None:
                on = ((offs[-1][0] + offs[0][0]) / 2, (offs[-1][1] + offs[0][1]) / 2)
                pts = [on]
            for k, c in enumerate(offs):
                if k < len(offs) - 1:
                    e = ((c[0] + offs[k + 1][0]) / 2, (c[1] + offs[k + 1][1]) / 2)
                else:
                    e = on
                p0 = pts[-1]
                for i in range(1, steps + 1):
                    t = i / steps
                    pts.append(((1 - t) ** 2 * p0[0] + 2 * (1 - t) * t * c[0] + t * t * e[0],
                                (1 - t) ** 2 * p0[1] + 2 * (1 - t) * t * c[1] + t * t * e[1]))
        elif op in ("closePath", "endPath"):
            if len(pts) > 1 and pts[0] == pts[-1]:
                pts.pop()
            contours.append(pts)
            pts = []
    return contours


def offset_polygon(points, d):
    """Move the polygon outline outwards by d. Mitered, with the miter clamped at sharp corners."""
    import math
    area = sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(points, points[1:] + points[:1]))
    o = 1 if area > 0 else -1   # Outward normal of an edge (dx, dy): (dy, -dx) for counter-clockwise
    n = len(points)
    result = []
    for k in range(n):
        p_prev, p, p_next = points[k - 1], points[k], points[(k + 1) % n]
        nx = ny = 0
        for (ax, ay), (bx, by) in ((p_prev, p), (p, p_next)):
            dx, dy = bx - ax, by - ay
            length = math.hypot(dx, dy) or 1
            nx += o * dy / length / 2
            ny += -o * dx / length / 2
        f = d / max(nx * nx + ny * ny, 0.25)
        result.append((p[0] + nx * f, p[1] + ny * f))
    return result


def build_sfz_glyph():
    """Badge with the SFZ logo knocked out"""
    svg = SVGPath(SFZ_LOGO_FPATH)
    bpen = BoundsPen(None)
    svg.draw(bpen)
    xmin, ymin, xmax, ymax = bpen.bounds
    scale = min(SFZ_LOGO_W / (xmax - xmin), SFZ_LOGO_H / (ymax - ymin))
    x = LSB + (BADGE_W - (xmax - xmin) * scale) / 2
    y = BOTTOM + (BADGE_H - (ymax - ymin) * scale) / 2
    pen = TTGlyphPen(None)
    draw_rounded_rect(pen, LSB, BOTTOM, LSB + BADGE_W, BOTTOM + BADGE_H, RADIUS)
    # The logo's SVG flips the y axis itself => coordinates are already y-up
    rpen = RecordingPen()
    svg.draw(TransformPen(Cu2QuPen(rpen, 1.0), (scale, 0, 0, scale, x - xmin * scale, y - ymin * scale)))
    # Knock out: the logo contours are holes in the badge. Assumes the logo letters have no counters.
    for poly in flatten_contours(rpen):
        draw_polygon(pen, [(round(x), round(y)) for x, y in offset_polygon(poly, SFZ_LOGO_BOLD)], hole=True)
    return pen.glyph()


# LV2 badge layout (font units, relative to the badge bottom-left corner and the "L" left side)
LV2_LETTER_H = 720      # Height of "L" and "V"
LV2_LETTER_Y = 170      # Bottom of "L" and "V"
LV2_L = [(0, 0), (600, 0), (600, 200), (230, 200), (230, 720), (0, 720)]
LV2_V = [(560, 720), (800, 0), (1000, 0), (1240, 720), (1010, 720), (900, 390), (790, 720)]
LV2_SUP_X = 1265        # Left side of the superscript "2"
LV2_SUP_H = 400         # Height of the superscript "2"


def build_lv2_glyph():
    """Badge with a heavy "LV" and a superscript "2" knocked out"""
    label_font = TTFont(os.path.join(FONTS_DIR, LABEL_FONT))
    glyph_set = label_font.getGlyphSet()
    name = label_font.getBestCmap()[ord("2")]
    scale = LV2_SUP_H / label_font["OS/2"].sCapHeight
    width = LV2_SUP_X + label_font["hmtx"][name][0] * scale
    x0 = LSB + (BADGE_W - width) / 2
    y0 = BOTTOM + LV2_LETTER_Y
    pen = TTGlyphPen(None)
    draw_rounded_rect(pen, LSB, BOTTOM, LSB + BADGE_W, BOTTOM + BADGE_H, RADIUS)
    for poly in (LV2_L, LV2_V):
        draw_polygon(pen, [(round(x0 + x), round(y0 + y)) for x, y in poly], hole=True)
    tpen = TransformPen(ReverseContourPen(pen), (scale, 0, 0, scale, x0 + LV2_SUP_X, y0 + LV2_LETTER_H - LV2_SUP_H))
    glyph_set[name].draw(tpen)
    return pen.glyph()


# Hydrogen icon layout (font units, relative to the badge bottom-left corner)
H2_STROKE = 210         # Letter stroke
H2_LETTER_W = 660       # Letter width
H2_LETTER_H = 740       # Letter height
H2_LETTER_GAP = 130     # Space between letters
H2_LETTER_Y = (BADGE_H - H2_LETTER_H) // 2  # Letter bottom


def build_h2_glyph():
    """Badge with a blocky H2 knocked out"""
    pen = TTGlyphPen(None)
    x0 = LSB
    y0 = BOTTOM
    draw_rounded_rect(pen, x0, y0, x0 + BADGE_W, y0 + BADGE_H, RADIUS)
    s, w, h = H2_STROKE, H2_LETTER_W, H2_LETTER_H
    m0 = (h - s) // 2
    m1 = m0 + s
    lx = x0 + (BADGE_W - 2 * w - H2_LETTER_GAP) / 2
    ly = y0 + H2_LETTER_Y
    letter_h = [(0, 0), (s, 0), (s, m0), (w - s, m0), (w - s, 0), (w, 0), (w, h), (w - s, h), (w - s, m1),
                (s, m1), (s, h), (0, h)]
    letter_2 = [(0, h), (w, h), (w, m0), (s, m0), (s, s), (w, s), (w, 0), (0, 0), (0, m1), (w - s, m1),
                (w - s, h - s), (0, h - s)]
    draw_polygon(pen, [(lx + x, ly + y) for x, y in letter_h], hole=True)
    lx += w + H2_LETTER_GAP
    draw_polygon(pen, [(lx + x, ly + y) for x, y in letter_2], hole=True)
    return pen.glyph()


def build_empty_glyph():
    return TTGlyphPen(None).glyph()


def build_font(fpath):
    glyph_order = [".notdef", "space"] + list(ICONS)
    glyphs = {".notdef": build_empty_glyph(), "space": build_empty_glyph()}
    metrics = {".notdef": (ADVANCE, 0), "space": (UPM // 4, 0)}
    cmap = {0x20: "space"}
    label_fonts = {}
    for name, (codepoint, spec) in ICONS.items():
        if isinstance(spec, str):
            glyphs[name] = globals()[spec]()
        else:
            label, font_fpath = spec
            if font_fpath not in label_fonts:
                label_fonts[font_fpath] = TTFont(os.path.join(FONTS_DIR, font_fpath))
            glyphs[name] = build_badge_glyph(label, label_fonts[font_fpath])
        metrics[name] = (ADVANCE, LSB)
        cmap[codepoint] = name

    fb = FontBuilder(UPM, isTTF=True)
    fb.setupGlyphOrder(glyph_order)
    fb.setupCharacterMap(cmap)
    fb.setupGlyf(glyphs)
    # The left side bearing must be the glyph's real left side, or renderers shift the glyph
    glyf = fb.font["glyf"]
    for name in ICONS:
        glyf[name].recalcBounds(glyf)
        metrics[name] = (ADVANCE, glyf[name].xMin)
    fb.setupHorizontalMetrics(metrics)
    fb.setupHorizontalHeader(ascent=ASCENT, descent=-DESCENT)
    fb.setupNameTable({
        "familyName": FAMILY_NAME,
        "styleName": STYLE_NAME,
        "uniqueFontIdentifier": f"{FAMILY_NAME} {STYLE_NAME} {VERSION}",
        "fullName": FAMILY_NAME,
        "psName": FAMILY_NAME.replace(" ", "") + "-" + STYLE_NAME,
        "version": f"Version {VERSION}",
        "copyright": "Copyright (C) 2026 Zynthian Project",
        "licenseDescription": "SIL Open Font License 1.1 (label letters from Rajdhani, (c) Indian Type Foundry; SFZ logo from sfzformat.com, CC0;)",
        "licenseInfoURL": "https://openfontlicense.org",
    })
    fb.setupOS2(sTypoAscender=ASCENT, sTypoDescender=-DESCENT, sTypoLineGap=0,
                usWinAscent=ASCENT, usWinDescent=DESCENT, sCapHeight=BOTTOM + BADGE_H,
                achVendID="ZYNT")
    fb.setupPost()
    fb.save(fpath)


if __name__ == "__main__":
    out_fpath = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ZynthianIcons.ttf")
    build_font(out_fpath)
    print(f"Written {out_fpath}")
