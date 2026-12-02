#!/usr/bin/python3
# -*- coding: utf-8 -*-
# ******************************************************************************
# ZYNTHIAN PROJECT: Zynthian GUI
#
# Zynthian Widget: a page of an omx-panel panel's controls on a Tk canvas
#
# A plugin whose panel has a bar group, a curve or a meter is drawn by Zynthian's own toolkit, Tk and PIL
# (zynthian_omx_panel_tk), from omx-panel's description read as data
# (zynthian_omx_panel_data): the sections of the controls on the screen, a curve's section above them on every page, and
# the meters, through omx-dsp's view law (zynthian_meter_view), the same for a CLAP and an LV2 plugin. The pointer, the
# wheel and the keys go through the one gesture vocabulary (zynthian_panel_gestures); plugin-hostd computes each curve's
# points and its feedback port gives the meters. A plugin with none of these is drawn as the strips below.
#
# Under a curve the Tk panel can draw the measured spectrum (the Zynthian RTA's wiring): while the
# panel is shown and a display takes one, omx-dsp-rta-read runs as the panel's child, reading the taps the mode shows
# (the console's pre | post | both, and the delta), and the newest frame is handed to the view on each refresh. The
# child is ended and reaped when the panel is hidden, rebuilt or destroyed; a tap the mode shows that the engine
# does not answer, or a missing reader, leaves the curve without a spectrum, said once.
#
# Each control is a strip that moves with omx-panel's one gesture vocabulary (zynthian_panel_gestures): press and drag,
# Shift for fine, the wheel and the arrow keys for a step (Shift for five), double-click or Backspace for the declared
# default, a tap to select, a long press for `more`. The unit and the taper are the control's own; every number is
# read from omx-panel's schema/gestures.json at run time. Without it the strips are drawn and move with nothing.
#
# Copyright (C) 2026 Pau Aliagas <linuxnow@gmail.com>
#
# This program is free software; you can redistribute it and/or modify it under the terms
# of the GNU General Public License as published by the Free Software Foundation; either
# version 2 of the License, or any later version. See the LICENSE.txt file.
# ******************************************************************************

import logging
import threading
import time
import tkinter

import zynautoconnect

from zyngine import zynthian_omx_panel_data as panel_data
from zyngine import zynthian_panel_gestures as gestures
from zyngine import zynthian_position_law as position_law
from zyngine import zynthian_touch_layer as touch
from zyngui import zynthian_gui_config
from zyngui import zynthian_omx_panel_tk as panel_tk
from zyngui.zynthian_widget_base import zynthian_widget_base

MARGIN = 10
# A Zynthian makes Tk pointer events of its touch screen's touches (zyngui.multitouch, ~100 ms after the finger; X's own
# pointer too where xinput did not disable it). While the panel reads the screen's fingers itself (EvdevSource), a
# pointer event while a finger is down, or this long after the last finger moved or lifted, is one of those: dropped.
TOUCH_ECHO_S = 0.3
# While a spectrum reader runs, how often the widget looks whether its control screen is still the one shown: upstream's
# control screen hides no widget when another screen is shown over it, so the widget asks.
SCREEN_WATCH_MS = 250
_said = set()


def in_tk_thread():
    """Whether the caller is Tk's thread, the main one: a panel is built, given its readings and torn down there; a page
    change that reaches the widget from another thread (the CUIA thread) gives the build to Tk's (after_idle)."""
    return threading.current_thread() is threading.main_thread()


def log_once(key, msg, *args):
    if key not in _said:
        _said.add(key)
        logging.warning(msg, *args)


class zynthian_widget_omx_panel(zynthian_widget_base):

    def __init__(self, parent):
        super().__init__(parent)
        self.widget_canvas = tkinter.Canvas(self, bd=0, highlightthickness=0, relief=tkinter.FLAT,
                                            bg=zynthian_gui_config.color_bg)
        self.widget_canvas.grid(sticky="news")
        self.panel = None
        self.table_error = None
        self.selected = None
        self.shown_until = {}
        c = self.widget_canvas
        c.bind("<ButtonPress-1>", self.on_press)
        c.bind("<B1-Motion>", self.on_motion)
        c.bind("<ButtonRelease-1>", self.on_release)
        c.bind("<MouseWheel>", self.on_wheel)
        c.bind("<Button-4>", self.on_wheel)
        c.bind("<Button-5>", self.on_wheel)
        c.bind("<Key>", self.on_key)
        self.touch = self.slots = None
        self.reader = None  # the device's slots, one for the widget's life: a slot's position outlives a build
        self.touch_route = None  # where the reader's fingers go, see listen_touch
        self.polling = False
        self.touch_at = float("-inf")  # time.monotonic() of the last finger the slots gave the panel
        self.drawn = None  # the Tk panel of the screen's part of the panel (panel_tk.TkPanel), see build_drawn
        self.build_due = False  # a build asked from another thread waits for Tk's
        self.drawn_page = None
        self.drawn_state = None
        self.meter_at = {}
        self.spectrum = None  # the panel's omx-dsp-rta-read child (panel_data.SpectrumFeed) while it is shown
        self.rta_mode, self.rta_delta = "post", False
        try:  # Tk sees one pointer; a multi-touch screen's fingers come from the evdev slots (a pinch needs two), see listen_touch
            self.touch = touch.EvdevSource()
        except touch.NoTouchDevice as e:
            logging.info("no multi-touch for the panel's pinch: %s", e)

    def zctrls(self):
        """The page's slots, in order: a controller, or None for a slot the page leaves blank."""
        return [z for z in self.zyngui_control.zcontrollers if not getattr(z, "not_on_gui", False)]

    def build(self):
        if not in_tk_thread():
            # the page change's thread (CUIA): the panel is torn down and built by Tk's thread, which draws it, at
            # its next idle time or the plot task's next refresh, whichever comes first
            self.build_due = True
            self.after_idle(self.build_if_due)
            return
        self.build_due = False
        if self.build_drawn():
            self.listen_touch(self.drawn)
            return
        try:
            self.panel = gestures.Panel(self.zctrls(), self.width, self.height, MARGIN, on_word=self.on_word)
            self.table_error = None
        except gestures.GestureTableAbsent as e:
            self.panel, self.table_error = None, str(e)
            logging.error(e)
        self.listen_touch(self.panel)

    def listen_touch(self, target):
        """The screen's fingers to <target>, the Tk view or the strips, whichever this build made (never one it replaced);
        self.slots is the reader while there is a target, else None. The reader is made once, from the positions the device
        holds then, and its positions outlive a build: the kernel sends a slot's value only when it changes, so a finger
        that lands where its slot's last one lifted carries no position. The device's range is the display's."""
        self.slots = self.touch_route = None
        if not (self.touch and target):
            return
        if self.reader is None:
            size = (zynthian_gui_config.display_width, zynthian_gui_config.display_height)
            try:
                held = self.touch.positions() if hasattr(self.touch, "positions") else None
            except OSError as e:  # the slots start empty: a finger at its slot's last place is missed until one moves
                held = None
                log_once(("touch-positions", str(e)), "the touch device's slot positions are not read: %s", e)
            self.reader = touch.Slots(self.finger, self.touch.ranges, size, held)
        self.touch_route = touch.route(target)
        self.slots = self.reader
        if not self.polling:
            self.polling = True
            self.after(15, self.poll_touch)

    def finger(self, kind, pid, x, y, t):
        """A finger of the reader to the target, on the canvas (where the canvas is on the screen), timed as the pointer is
        (time.monotonic, not the device's clock). A finger that lands while the panel is hidden is not its; one that began
        on it is followed to its lift."""
        self.touch_at = time.monotonic()
        route = self.touch_route
        if route is None or (kind == "down" and not self.shown):
            return
        c = self.widget_canvas
        route(kind, pid, x - c.winfo_rootx(), y - c.winfo_rooty(), self.touch_at * 1000.0)

    def pointer_is_touch(self):
        """Whether this pointer event is a touch the slots gave the panel already (see TOUCH_ECHO_S); the slots are read
        first, so a finger that came before the event is known."""
        if not self.slots:
            return False
        if self.read_touch():
            self.refresh_gui()
        if not self.slots:
            return False
        return bool(self.slots.live) or time.monotonic() - self.touch_at < TOUCH_ECHO_S

    def build_if_due(self):
        if self.build_due:
            self.build()

    def read_touch(self):
        """Feed the reader what the device has now; True when anything came. A device that went away (unplugged, its
        driver reloaded: the kernel answers ENODEV) is dropped, said once naming it: the panel goes on with the pointer
        and no later build reads it."""
        try:
            return self.touch.poll(self.slots)
        except OSError as e:
            name = getattr(getattr(self.touch, "device", None), "name", None) or "the touch device"
            log_once(("touch-gone", name), "%s cannot be read any more (%s): the panel takes no more touch", name, e)
            self.touch = self.reader = self.slots = self.touch_route = None
            self.polling = False
            return False

    def poll_touch(self):
        if not self.slots:
            self.polling = False  # a later build with a target starts it again
            return
        if self.read_touch():
            self.refresh_gui()
        if self.slots:
            self.after(15, self.poll_touch)

    def on_size(self, event):
        if super().on_size(event):
            self.build()
            return True
        return False

    def set_processor(self, processor):
        super().set_processor(processor)
        self.build()

    def on_word(self, zctrl, word):
        if word == "select":
            self.selected = zctrl.symbol
        elif word == "more":
            self.zyngui_control.show_menu()  # the surface's menu: never a value change

    # ---- The Tk panel ----

    def page_keys(self):
        """The layout symbols of the controls on the screen, by their controller."""
        engine = self.processor.engine if self.processor else None
        drawn = getattr(engine, "drawn", None)
        by_param = layout_keys(drawn[0]) if drawn else {}
        keys = {}
        for z in self.zctrls():
            if z is None:  # a blank slot
                continue
            keys[engine_key(str(z.symbol), by_param)] = z
        return keys

    def build_drawn(self):
        """The Tk panel of the part of the panel this screen shows; False when there is none to draw."""
        engine = self.processor.engine if self.processor else None
        drawn = getattr(engine, "drawn", None)
        self.stop_spectrum()
        if self.drawn:
            self.drawn.close()
        self.drawn = self.drawn_state = None
        if not drawn or self.width < 2 or self.height < 2:
            return False
        keys = self.page_keys()
        part, self.display_map = panel_data.screen_part(drawn[0], set(keys))
        by_param = layout_keys(drawn[0])
        all_zctrls = {engine_key(str(sym), by_param): z for sym, z in engine.zctrls.items()}
        view = panel_tk.TkPanel(self.widget_canvas, part, self.width, self.height, all_zctrls, on_word=self.on_word)
        return self.opened(view, all_zctrls, keys)

    def opened(self, view, all_zctrls, keys):
        """The view is the screen's: its controls by index, its travels, the spectrum when shown."""
        self.controls = []  # (view index, controller)
        for i, key in enumerate(view.symbols):
            z = all_zctrls.get(key)
            if z is None:
                continue
            self.controls.append((i, z))
            if not z.labels:
                view.set_travel(i, z.value_min, z.value_max, z.value_default, (z.position_law or {}).get("step", 0.0),
                                bool(z.is_logarithmic), bool(z.is_integer))
        self.drawn = view
        self.drawn_page = tuple(sorted(keys))
        self.meter_at = {}
        if self.shown:
            self.start_spectrum()
        return True

    # ---- The spectrum under a curve ----

    def start_spectrum(self):
        """Start the reader for the shown view when one of its displays takes a spectrum (the panel says which: an
        empty spectrum is refused on a display with no log axis) and the engine answers the taps the mode shows."""
        self.stop_spectrum()
        engine = self.processor.engine
        engine.rta_offered = False  # until a reader starts: the options list the modes of a panel that shows a spectrum
        if hasattr(engine, "rta"):  # the processor's mode, chosen in its options (zynthian_gui_processor_options)
            self.rta_mode, self.rta_delta = engine.rta()
        self.follow_rta_draw()
        view = self.drawn
        window = panel_data.rta_window()
        if not view or not window:
            return False
        displays = [k for k in self.display_map if view.set_spectrum(k, None, self.rta_mode, self.rta_delta, window)]
        if not displays:
            return False
        post, pre, refusal = panel_data.rta_taps(self.processor.get_jackname(), getattr(engine, "rta_sharing", lambda p: [])(self.processor),
                                                 getattr(engine, "instance", None), zynautoconnect.get_ports)
        argv = panel_data.rta_argv(self.rta_mode, post, pre, panel_data.rta_bands(self.width))
        if argv is None:
            log_once(("rta", engine.name, self.rta_mode), "%s shows no %s spectrum: %s", engine.name, self.rta_mode,
                     refusal or "its taps are not answered")
            return False
        self.spectrum = panel_data.SpectrumFeed(view, displays, argv, self.rta_mode, self.rta_delta, window)
        if not self.spectrum.start():
            self.spectrum = None
            return False
        engine.rta_offered = True  # kept while the panel is hidden: the options are opened over it
        self.spectrum_paused = False
        self.watch_screen_later()
        return True

    def screen_shown(self):
        """The panel is on the screen: the widget shown and its control screen shown (another screen over the control
        screen, the options or the main menu, hides the control screen and leaves its widget shown)."""
        control = getattr(self, "zyngui_control", None)
        return bool(self.shown) and bool(getattr(control, "shown", True))

    def watch_screen_later(self):
        after = getattr(self, "after", None)
        if after:
            after(SCREEN_WATCH_MS, self.watch_screen)

    def watch_screen(self):
        """While a reader runs: once its control screen is not shown the reader is ended (paused), and the control
        screen's next refresh starts it again (follow_rta_mode)."""
        if not self.spectrum:
            return
        if self.screen_shown():
            self.watch_screen_later()
            return
        self.stop_spectrum()
        self.spectrum_paused = True

    def stop_spectrum(self):
        """End and reap the reader, if one runs."""
        feed, self.spectrum = self.spectrum, None
        if feed:
            feed.stop()

    def set_rta_mode(self, mode, delta=False):
        """The console's mode and delta, chosen on the processor (what its options do): a change ends the reader and
        starts it with the taps the new mode shows."""
        choose = getattr(self.processor.engine, "choose_rta", None)
        if choose:
            choose(panel_data.rta_choice_word(mode, delta))
        if (mode, bool(delta)) != (self.rta_mode, self.rta_delta):
            self.rta_mode, self.rta_delta = mode, bool(delta)
            if self.spectrum or self.shown:
                self.start_spectrum()

    def follow_rta_mode(self):
        """The processor's mode, chosen in its options while this panel stays shown under them (the control screen
        hides, its widget does not): a mode that differs from the reader's starts the reader again."""
        if getattr(self, "spectrum_paused", False):
            if self.screen_shown():
                self.start_spectrum()  # back on the control screen: the reader the watch ended
            return
        rta = getattr(self.processor.engine, "rta", None)
        if rta and self.shown and rta() != (self.rta_mode, self.rta_delta):
            self.start_spectrum()
        self.follow_rta_draw()

    def follow_rta_draw(self):
        """The processor's drawing (bars or line), chosen in its options: the view draws the next frame so; the reader
        goes on as it is, the bands are the same."""
        draw = getattr(self.processor.engine, "rta_draw", None)
        if draw and self.drawn and hasattr(self.drawn, "set_spectrum_draw"):
            self.drawn.set_spectrum_draw(draw())

    def show(self):
        was = self.shown
        super().show()
        if not was and self.drawn:
            self.start_spectrum()

    def hide(self):
        self.stop_spectrum()
        self.spectrum_paused = False
        super().hide()

    def destroy(self):
        self.stop_spectrum()
        self.processor.engine.rta_offered = False
        super().destroy()

    def fraction(self, z):
        if z.position_law:
            return position_law.scale_position(z.position_law, z.value)
        span = z.value_max - z.value_min
        return (z.value - z.value_min) / span if span else 0.0

    def refresh_drawn(self):
        """Give the Tk panel the values, the curves and the meters as they are now: each moves its own items."""
        view, engine = self.drawn, self.processor.engine
        if tuple(sorted(self.page_keys())) != self.drawn_page:
            self.build()
            view = self.drawn
            if not view:
                return False
        self.follow_rta_mode()
        values = tuple(z.value for _, z in self.controls)
        if values != self.drawn_state:
            self.drawn_state = values
            for i, z in self.controls:
                if z.labels and len(z.labels) > 2 and z.ticks:
                    at = min(range(len(z.ticks)), key=lambda k: abs(z.ticks[k] - z.value))
                    view.set_choice(i, at, len(z.ticks), z.labels[at])
                else:
                    view.set_value(i, self.fraction(z), z.get_value2label())
            for k, display in self.display_map.items():
                points, stems = engine.curve_drawing(display)
                if len(points) >= 2:
                    view.set_curve(k, points)
                if stems is not None:  # a delay's taps: its time_response has no point but these
                    view.set_stems(k, stems)
        if self.spectrum:
            self.spectrum.apply()
        now = time.monotonic()
        for i, sym in enumerate(view.meters):
            value = engine.meter(sym)
            if value is not None:
                elapsed = now - self.meter_at.get(sym, now)
                self.meter_at[sym] = now
                view.set_meter(i, value, elapsed)
        return True

    # ---- Pointer, wheel and keys ----

    def on_press(self, e):
        self.widget_canvas.focus_set()
        if self.pointer_is_touch():
            return
        if self.drawn:
            self.drawn.press(e.x, e.y, time.monotonic() * 1000.0)
            self.refresh_gui()
            return
        if self.panel:
            gestures.tk_press(_Routed(self.panel), e)
            self.refresh_gui()

    def on_motion(self, e):
        if self.pointer_is_touch():
            return
        if self.drawn:
            self.drawn.motion(e.x, e.y, time.monotonic() * 1000.0, fine=bool(e.state & 0x1))
            self.refresh_gui()
            return
        if self.panel:
            gestures.tk_motion(_Routed(self.panel), e)
            self.refresh_gui()

    def on_release(self, e):
        if self.pointer_is_touch():
            return
        if self.drawn:
            self.drawn.release(e.x, e.y, time.monotonic() * 1000.0)
            self.refresh_gui()
            return
        if self.panel:
            gestures.tk_release(_Routed(self.panel), e)
            self.refresh_gui()

    def on_wheel(self, e):
        if self.drawn:
            n = 1 if getattr(e, "num", 0) == 4 or getattr(e, "delta", 0) > 0 else -1
            self.drawn.step(e.x, e.y, n, time.monotonic() * 1000.0, coarse=bool(e.state & 0x1))
            self.refresh_gui()
            return
        row = self.panel and self.panel.row_at(e.y)
        if row:
            gestures.tk_wheel(row, e)
            self.refresh_gui()

    def on_key(self, e):
        if self.drawn:
            selected = next((z for z in self.zctrls() if z is not None and z.symbol == self.selected), None)
            self.drawn.key(e.keysym, time.monotonic() * 1000.0, shift=bool(e.state & 0x1), selected=selected)
            self.refresh_gui()
            return
        row = self.panel and self.selected and next((g for z, g in self.panel.rows if z.symbol == self.selected), None)
        if row:
            gestures.tk_key(row, e)
            self.refresh_gui()

    def refresh_gui(self):
        self.build_if_due()
        if self.drawn and self.refresh_drawn():
            return
        c = self.widget_canvas
        c.delete("all")
        if not self.panel:
            c.create_text(self.width / 2, self.height / 2, text=self.table_error or "", fill=zynthian_gui_config.color_tx_off)
            return
        for zctrl, g in self.panel.rows:
            x, y, w, h = g.target
            pos = g.travel.position(zctrl.value)
            top, bottom = y + h * 0.3, y + h * 0.7
            c.create_rectangle(MARGIN, top, w - MARGIN, bottom, outline=zynthian_gui_config.color_tx_off)
            c.create_rectangle(MARGIN, top, MARGIN + pos * (w - 2 * MARGIN), bottom, fill=zynthian_gui_config.color_on,
                               outline="")
            label = zctrl.short_name if zctrl.symbol != self.selected else f"> {zctrl.short_name}"
            c.create_text(MARGIN, y + h * 0.15, anchor="w", text=label, fill=zynthian_gui_config.color_tx)
            c.create_text(w - MARGIN, y + h * 0.15, anchor="e", text=zctrl.get_value2label(), fill=zynthian_gui_config.color_tx)


def layout_keys(layout):
    """{a controller's symbol: the layout's key of its control}, by the layout's `param`. omx-panel's layout
    (`describe --layout`) names a CLAP control by the symbol its parameter contract states (omx-comp's thresholdDb) and
    carries the parameter's number as `param`, which is what plugin-hostd's controller of it is keyed by ("0")."""
    keys = {}
    for c in layout.get("controls") or []:
        param = c.get("param")
        if isinstance(param, int) and not isinstance(param, bool) and c.get("symbol") is not None:
            keys[str(param)] = str(c["symbol"])
    return keys


def engine_key(symbol, by_param=None):
    """The layout's key of a plugin-hostd controller: the control whose `param` is the controller's number
    (layout_keys); else, for a layout that carries no `param`, a CLAP parameter's number is p<number> and an LV2 port
    keeps its symbol (zynthian_engine_plugin_hostd.symbol_of)."""
    if by_param and symbol in by_param:
        return by_param[symbol]
    return f"p{symbol}" if symbol.isdigit() else symbol


class _Routed:
    """The panel as the one control Tk's helpers move: a press picks the row, the rest follow it."""

    def __init__(self, panel):
        self.panel = panel

    def press(self, x, y, t, pid, ptype):
        self.panel.press(x, y, t, pid, ptype)

    def motion(self, x, y, t, pid, fine=False):
        self.panel.motion(x, y, t, pid, fine)

    def release(self, x, y, t, pid):
        self.panel.release(x, y, t, pid)


# ------------------------------------------------------------------------------
