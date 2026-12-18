# ******************************************************************************
# ZYNTHIAN PROJECT: Zynthian GUI
#
# Zynthian GUI Mixer Workers Band: the thin band under a mixer strip that says its chain shares a plugin-hostd worker
# (one hue per worker), hatched where the plan is not what runs, or a hatched corner mark where the chain has no band
# (docs/chain-placement-view.md). Drawn in the strip's legend area, so no control moves; a long press on it opens the
# chain's Placement screen, a short one is the strip's own.
#
# Copyright (C) 2026 Pau Aliagas <linuxnow@gmail.com>
#
# ******************************************************************************
#
# This program is free software; you can redistribute it and/or
# modify it under the terms of the GNU General Public License as
# published by the Free Software Foundation; either version 2 of
# the License, or any later version. See the LICENSE.txt file.
#
# ******************************************************************************

import tkinter

LONG_PRESS_MS = 400  # the strip's own long press (zynthian_gui_mixer_strip.on_strip_release)
HATCH = "gray50"  # Tk's stipple: the hatch of a band whose plan is not what runs


def band_height(display_width):
    """3 px on the V4's 480 wide display, 4 px from the V5's 800."""
    return 4 if display_width >= 800 else 3


class workers_band:
    """The band and the corner mark of one strip, both hidden until a chain has something to say."""

    def __init__(self, canvas, x, legend_y, legend_height, width, height, hues, tag):
        self.canvas, self.hues, self.height = canvas, tuple(hues), height
        self.x, self.width = x, width
        y1 = legend_y + legend_height - 2  # above the strip's MIDI line
        self.band = canvas.create_rectangle(x, y1 - height, x + width, y1, width=0, state=tkinter.HIDDEN, tags=(tag, "workers"))
        size = height * 3
        self.mark = canvas.create_polygon(x + width - size, legend_y, x + width, legend_y, x + width, legend_y + size, width=0,
                                          state=tkinter.HIDDEN, tags=(tag, "workers"))
        self.shown = None

    def draw(self, overlay):
        """Show an overlay (a namedtuple of hue and hatched), or hide both for None."""
        self.shown = overlay
        c = self.canvas
        c.itemconfig(self.band, state=tkinter.HIDDEN)
        c.itemconfig(self.mark, state=tkinter.HIDDEN)
        if overlay is None:
            return
        hatch = HATCH if overlay.hatched else ""
        if overlay.hue is not None:
            c.itemconfig(self.band, state=tkinter.NORMAL, fill=self.hues[overlay.hue % len(self.hues)], stipple=hatch)
        else:
            c.itemconfig(self.mark, state=tkinter.NORMAL, fill=self.hues[0], stipple=hatch)

    def move(self, dx):
        self.x += dx
        self.canvas.move(self.band, dx, 0)
        self.canvas.move(self.mark, dx, 0)

    @staticmethod
    def is_long(press_time, release_time):
        return release_time - press_time > LONG_PRESS_MS
