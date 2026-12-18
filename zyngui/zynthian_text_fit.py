# -*- coding: utf-8 -*-
# ******************************************************************************
# ZYNTHIAN PROJECT: text fitting (zynthian_text_fit)
#
# The one way a text is fitted to its place on the PH screens (owner 2026-12-03, zynthian-ui#219): the plugin
# panel's labels, values, matrix heads and meter labels, the engine card, the chain's cost line and the engine and
# category lists. A text is MEASURED in its font, never guessed from a width per character; lines break between
# words, never inside one; the size steps down from the place's own to
# Zynthian's smallest (MIN_FS); a text that does not fit even there is cut at a whole word and says so.
#
# Every function takes a Measure (or anything with its two methods): width(text, size) and linespace(size), sizes as
# positive numbers in the unit the place draws in. Fonts() is the Tk one: points, as Zynthian's screens set their fonts,
# or pixels (Tk's negative sizes) for the plugin panel, which lays out in pixels whatever the display's dpi.
#
# Copyright (C) 2026 Pau Aliagas <linuxnow@gmail.com>
#
# This program is free software; you can redistribute it and/or modify it under the terms
# of the GNU General Public License as published by the Free Software Foundation; either
# version 2 of the License, or any later version. See the LICENSE.txt file.
# ******************************************************************************

MIN_FS = 8  # Zynthian's smallest text (zynthian_gui_controller.MIN_FS): a legibility floor, drawing code (section 8)
READABLE = 0.7  # under this fraction of the UI's size a label takes two lines rather than shrink further (Q2)
ELLIPSIS = "…"
MORE = "… tap for more"  # the card's cut: the rest is on the details screen the card opens (Q5)


class Fonts:
    """A Measure in one Tk font family: width(text, size), linespace(size) and font(size), the Font objects cached.
    pixels: sizes are pixels (Tk's negative size), else points. <root> is any Tk widget of the display."""

    def __init__(self, family, root=None, pixels=False):
        self.family, self.root, self.sign = family, root, -1 if pixels else 1
        self.cache = {}

    def font(self, size):
        size = int(size)
        if size not in self.cache:
            from tkinter import font as tkfont
            self.cache[size] = tkfont.Font(root=self.root, family=self.family, size=self.sign * size)
        return self.cache[size]

    def spec(self, size):
        """The (family, size) a widget's font option takes for <size>."""
        return self.family, self.sign * int(size)

    def width(self, text, size):
        return self.font(size).measure(text)

    def linespace(self, size):
        return self.font(size).metrics("linespace")


class Ruler:
    """A Measure from two functions: width(text, size) and linespace(size)."""

    def __init__(self, width, linespace):
        self.width, self.linespace = width, linespace


def sizes(top, floor=MIN_FS):
    """The sizes tried, largest first: <top> down to <floor> (never under MIN_FS, never above top)."""
    floor = max(MIN_FS, int(floor))
    return range(int(top), min(int(top), floor) - 1, -1)


def wrap(text, width, measure, size, limit=None):
    """The lines of <text> within <width> at <size>, broken only between words (a newline is a break too); None when a
    single word is wider than <width>. An empty paragraph is an empty line. Each word is measured once and a line is
    the sum of its words and spaces, checked whole before it is kept (kerning across a space moves a pixel at most).
    <limit>: stop after that many lines (the caller wants to know only whether it fits)."""
    widths = {}
    space = measure.width(" ", size)

    def w(word):
        if word not in widths:
            widths[word] = measure.width(word, size)
        return widths[word]

    lines = []
    for paragraph in str(text).split("\n"):
        if limit is not None and len(lines) > limit:
            break
        words, run = [], 0
        for word in paragraph.split():
            ww = w(word)
            if ww > width:
                return None
            if words and run + space + ww <= width:
                words.append(word)
                run += space + ww
                continue
            if words:
                lines.append(words)
                if limit is not None and len(lines) > limit:
                    words = None
                    break
            words, run = [word], ww
        if words is not None:
            lines.append(words)
    out = []
    for words in lines:  # each line checked whole: what does not fit after all starts the next line
        if not words:
            out.append("")
        while words:
            n = len(words)
            while n > 1 and measure.width(" ".join(words[:n]), size) > width:
                n -= 1
            out.append(" ".join(words[:n]))
            words = words[n:]
    return out


def largest(texts, width, measure, top, floor=MIN_FS, max_lines=1):
    """(size, {text: lines}): the largest size from <top> down to <floor> at which every one of <texts> is at most
    <max_lines> lines within <width>, words whole; None when there is none."""
    for size in sizes(top, floor):
        out = {}
        for t in texts:
            lines = wrap(t, width, measure, size)
            if lines is None or len(lines) > max_lines:
                break
            out[t] = lines
        else:
            return size, out
    return None


def labels(texts, width, measure, top, readable=None):
    """(size, {text: lines}) for labels that share one size: one line at the largest size that fits; two lines, broken
    between words, only when one line would put them under <readable> (READABLE of top) and two lines read larger; at
    worst one line at MIN_FS, a label still too wide there cut with an ellipsis (cut())."""
    readable = READABLE * top if readable is None else readable
    one = largest(texts, width, measure, top)
    if one and one[0] >= readable:
        return one
    two = largest(texts, width, measure, top, max_lines=2)
    if two and (one is None or two[0] > one[0]):
        return two
    if one:
        return one
    return MIN_FS, {t: [cut(t, width, measure, MIN_FS)] for t in texts}


def line(text, width, measure, top, floor=MIN_FS):
    """(size, text) of one line within <width>: the largest size from <top> down to <floor> at which <text> fits whole,
    else <floor> with the text cut (cut())."""
    for size in sizes(top, floor):
        if measure.width(text, size) <= width:
            return size, text
    size = max(MIN_FS, min(int(top), int(floor)))
    return size, cut(text, width, measure, size)


def cut(text, width, measure, size, end=ELLIPSIS):
    """<text> as it fits <width> at <size> on one line: whole, else cut at its last whole word that fits with <end>
    after it, else at a character (a single word wider than the place)."""
    if measure.width(text, size) <= width:
        return text
    words = text.split()
    for n in range(len(words) - 1, 0, -1):
        t = " ".join(words[:n]).rstrip(" ,.;:·") + end
        if measure.width(t, size) <= width:
            return t
    for n in range(len(text) - 1, 0, -1):
        t = text[:n].rstrip() + end
        if measure.width(t, size) <= width:
            return t
    return ""


def block(text, width, height, measure, top, floor=MIN_FS, more=MORE):
    """(size, lines) of a text block within <width> x <height>: the largest size from <top> down to <floor> at which
    all of it wraps (words whole) into <height>; else at <floor>, the lines that fit, the last one ending in <more>.
    A size whose text, laid end to end, is already more lines than the height holds is skipped unwrapped."""
    paragraphs = str(text).split("\n")
    for size in sizes(top, floor):
        room = int(height // measure.linespace(size))
        if room < 1 or sum(max(1, -(-measure.width(p, size) // width)) for p in paragraphs) > room:
            continue
        lines = wrap(text, width, measure, size, limit=room)
        if lines is not None and len(lines) <= room:
            return size, lines
    size = max(MIN_FS, min(int(top), int(floor)))
    room = max(1, int(height // measure.linespace(size)))
    whole = "\n".join(" ".join(w if measure.width(w, size) <= width else cut(w, width, measure, size) for w in p.split())
                      for p in paragraphs)
    lines = wrap(whole, width, measure, size, limit=room) or [""]
    if len(lines) <= room:
        return size, lines
    kept = lines[:room]
    last = kept[-1]
    while True:
        t = (last.rstrip(" ,.;:\u00b7") + more) if last else more.lstrip(ELLIPSIS + " ")
        if measure.width(t, size) <= width or not last:
            kept[-1] = t
            return size, kept
        last = " ".join(last.split()[:-1])
