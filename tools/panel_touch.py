# -*- coding: utf-8 -*-
#
# The plugin panels on a TOUCH screen, end to end, without a Zynthian's own screen. A virtual multi-touch screen
# (the evdev multi-touch protocol, type B: ABS_MT_SLOT, ABS_MT_TRACKING_ID, ABS_MT_POSITION_X/Y, with ABS_X/Y and
# BTN_TOUCH for its first finger, INPUT_PROP_DIRECT) is read by the two readers a Zynthian reads its screen with:
#
#   zyngui.multitouch.MultiTouch   Zynthian's own driver (zynthian_gui.py starts it): it disables the screen's X pointer
#                                  (xinput) and makes Tk pointer events of each touch (event_generate <ButtonPress-1>,
#                                  <B1-Motion>, <ButtonRelease-1> on the widget under the finger)
#   zynthian_touch_layer           the panel's own (zynthian_widget_omx_panel): EvdevSource's slots, every finger
#
# over the control screen of REAL plugins (omx-eq8, omx-comp) on plugin-hostd, as tools/panel_screens.py builds it
# (this file is its touch twin and reuses its harness). Every value is read back from the daemon.
#
#   T1 touch    a tap and a drag on a knob, a switch and an EQ band handle: the drag moves the controller, the tap on a
#               switch flips it, a tap on a knob or a handle selects it and moves nothing; a drag over a meter (read-only)
#               moves no controller
#   T2 pinch    two fingers on a band handle: the spread scales the band's Q (omx-panel's `pinch` = `second`)
#   T3 nav      WIRING=TOUCH_ONLY TOUCH_NAV=v5_keypad_left: a drag on the panel that ends over the touch keypad presses
#               no keypad button and changes no screen or page; a tap on the keypad's first button still does
#
# Arms (TOUCH_ARM): "pointer", the panel reads no touch device and every touch is MultiTouch's pointer; "slots", the
# panel reads the screen (EvdevSource) beside MultiTouch, as on a Zynthian whose touch device it may open.
# TOUCH_SABOTAGE: "unbind-pointer" (the canvas's pointer handlers unbound), "no-slots" (the panel's slots dropped).
#
# TOUCH_FEED: "uinput" (default), a kernel device through /dev/uinput, the proof; "pipe", the input_event bytes written
# to the two readers through pipes, filtered as the kernel's input core filters a multi-touch device's (Touchscreen.write),
# for a machine whose /dev/uinput is refused (no kernel node: device discovery and the kernel itself are not exercised).
# Run as root (a uinput run needs /dev/uinput: `modprobe uinput`) on an X display, with the plugin-hostd tools/panel_screens.py
# needs (python3-evdev and xinput installed):
#
#   PHD_PORT=17556 PHD_URIS="clap:/usr/lib/clap/omx-eq8.clap#org.openmixer.eq8 clap:/usr/lib/clap/omx-comp.clap#org.openmixer.comp" \
#   W=480 H=320 WIRING=V4 TOUCH_ARM=slots python3 -m pytest -x -q -s tools/panel_touch.py
#
# Copyright (C) 2026 Pau Aliagas <linuxnow@gmail.com>
# SPDX-License-Identifier: GPL-2.0-or-later

import os
import struct
import sys
import threading
import time
import traceback
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "tools"), os.path.join(ROOT, "tests"), ROOT]
import tests.bootstrap  # noqa: E402,F401  the fake native layer; it drops every inherited ZYNTHIAN_* variable

ARM = os.environ.get("TOUCH_ARM", "slots")
FEED = os.environ.get("TOUCH_FEED", "uinput")
SABOTAGE = os.environ.get("TOUCH_SABOTAGE", "")
WIRING = os.environ.get("WIRING", "V4")
NAV = "v5_keypad_left" if WIRING == "TOUCH_ONLY" else ""
if NAV:  # the touch keypad, shown, as a TOUCH_ONLY Zynthian has it
    os.environ.update(ZYNTHIAN_UI_TOUCH_NAVIGATION=NAV, ZYNTHIAN_TOUCH_SHOWN="1")

import evdev  # noqa: E402  the real binding: the shots image installs python3-evdev
from evdev import ecodes as E  # noqa: E402

MAX = 4095  # the screen's range on both axes


class Touchscreen:
    """The virtual screen: fingers in screen pixels, written as the kernel's input_event stream."""

    FORMAT = "llHHi"

    def __init__(self, width, height):
        self.w, self.h = width, height
        self.down = {}  # slot -> (x, y)
        self.tid = 100
        if FEED == "uinput":
            absinfo = evdev.AbsInfo(value=0, min=0, max=MAX, fuzz=0, flat=0, resolution=0)
            caps = {E.EV_KEY: [E.BTN_TOUCH],
                    E.EV_ABS: [(E.ABS_X, absinfo), (E.ABS_Y, absinfo),
                               (E.ABS_MT_SLOT, evdev.AbsInfo(0, 0, 9, 0, 0, 0)),
                               (E.ABS_MT_POSITION_X, absinfo), (E.ABS_MT_POSITION_Y, absinfo),
                               (E.ABS_MT_TRACKING_ID, evdev.AbsInfo(0, 0, 65535, 0, 0, 0))]}
            self.ui = evdev.UInput(caps, name="omx touch proof", input_props=[E.INPUT_PROP_DIRECT])
            self.path = self.ui.device.path
            deadline = time.monotonic() + 5
            while not os.path.exists(self.path) and time.monotonic() < deadline:
                time.sleep(0.05)
            print(f"  uinput touch screen {self.path} ({self.ui.device.name})", flush=True)
            self.pipes = []
        else:
            self.ui = None
            self.slot, self.sent_slot, self.held = 0, 0, {}  # the input core's state, see write
            self.pipes = [os.pipe(), os.pipe()]  # MultiTouch's, the panel's
            for _, w in self.pipes:
                os.set_blocking(w, False)
            print("  pipe feed: the input_event bytes reach the readers through pipes; no kernel node", flush=True)

    def write(self, etype, code, value):
        if self.ui:
            self.ui.write(etype, code, value)
            return
        # what the kernel's input core does to a multi-touch device's stream (uinput sets its slots up): a value equal to
        # the one the slot (or the axis, or the key) holds is not sent, and ABS_MT_SLOT is sent only before a value of
        # another slot than the last one sent; so a finger that lands where its slot's last finger was carries no X or Y
        if etype == E.EV_ABS and code == E.ABS_MT_SLOT:
            self.slot = value
            return
        if etype in (E.EV_ABS, E.EV_KEY):
            mt = etype == E.EV_ABS and E.ABS_MT_SLOT < code <= E.ABS_MT_TOOL_Y
            held = self.held.setdefault(self.slot if mt else None, {})
            if held.get((etype, code)) == value:
                return
            held[(etype, code)] = value
            if mt and self.slot != self.sent_slot:
                self.sent_slot = self.slot
                self.emit(E.EV_ABS, E.ABS_MT_SLOT, self.slot)
        self.emit(etype, code, value)

    def emit(self, etype, code, value):
        now = time.time()
        raw = struct.pack(self.FORMAT, int(now), int((now % 1) * 1e6), etype, code, value)
        for _, w in self.pipes:
            try:
                os.write(w, raw)
            except BlockingIOError:
                pass  # a reader that reads nothing (the pointer arm's panel): dropped, as the kernel drops for it

    def syn(self):
        if self.ui:
            self.ui.syn()
        else:
            self.write(E.EV_SYN, E.SYN_REPORT, 0)

    def dev(self, x, y):
        return round(x / self.w * MAX), round(y / self.h * MAX)

    def frame(self, slot, x=None, y=None, lift=False):
        self.write(E.EV_ABS, E.ABS_MT_SLOT, slot)
        if lift:
            self.write(E.EV_ABS, E.ABS_MT_TRACKING_ID, -1)
            self.down.pop(slot, None)
        else:
            if slot not in self.down:
                self.tid += 1
                self.write(E.EV_ABS, E.ABS_MT_TRACKING_ID, self.tid)
            dx, dy = self.dev(x, y)
            self.write(E.EV_ABS, E.ABS_MT_POSITION_X, dx)
            self.write(E.EV_ABS, E.ABS_MT_POSITION_Y, dy)
            self.down[slot] = (x, y)
        first = self.down.get(min(self.down)) if self.down else None
        if first:  # the single-touch report of the first finger, as a touch screen's driver makes it
            dx, dy = self.dev(*first)
            self.write(E.EV_ABS, E.ABS_X, dx)
            self.write(E.EV_ABS, E.ABS_Y, dy)
        self.write(E.EV_KEY, E.BTN_TOUCH, 1 if self.down else 0)
        self.syn()

    def tap(self, x, y, hold=0.05):
        self.frame(0, x, y)
        time.sleep(hold)
        self.frame(0, lift=True)
        time.sleep(0.45)  # past the double-tap time

    def drag(self, x, y, dx, dy, steps=12):
        self.frame(0, x, y)
        time.sleep(0.15)  # held: MultiTouch makes the press ~100 ms after the finger
        for k in range(1, steps + 1):
            self.frame(0, x + dx * k / steps, y + dy * k / steps)
            time.sleep(0.02)
        time.sleep(0.05)
        self.frame(0, lift=True)
        time.sleep(0.45)

    def pinch(self, a, b, spread, steps=10):
        """Finger a down, finger b 40 ms later, b moves away from a by <spread> px along a->b, both lift."""
        self.frame(0, *a)
        time.sleep(0.04)
        self.frame(1, *b)
        time.sleep(0.15)
        ux, uy = b[0] - a[0], b[1] - a[1]
        n = (ux * ux + uy * uy) ** 0.5 or 1.0
        for k in range(1, steps + 1):
            self.frame(1, b[0] + ux / n * spread * k / steps, b[1] + uy / n * spread * k / steps)
            time.sleep(0.02)
        time.sleep(0.05)
        self.frame(1, lift=True)
        self.frame(0, lift=True)
        time.sleep(0.45)

    def close(self):
        if self.ui:
            self.ui.close()
        for r, w in self.pipes:
            os.close(w)


class PipeSource:
    """zynthian_touch_layer.EvdevSource on the pipe feed: the same poll(), the device's ranges."""

    def __init__(self, fd):
        self.fd, self.ranges, self.buf = fd, ((0, MAX), (0, MAX)), b""
        os.set_blocking(fd, False)

    def positions(self):
        """EVIOCGMTSLOTS of the pipe feed: the positions its input core filter holds."""
        return {k: [v.get((E.EV_ABS, E.ABS_MT_POSITION_X), 0), v.get((E.EV_ABS, E.ABS_MT_POSITION_Y), 0)]
                for k, v in SCREEN.held.items() if k is not None}

    def poll(self, slots):
        got = False
        try:
            self.buf += os.read(self.fd, 65536)
        except BlockingIOError:
            pass
        size = struct.calcsize(Touchscreen.FORMAT)
        while len(self.buf) >= size:
            sec, usec, etype, code, value = struct.unpack(Touchscreen.FORMAT, self.buf[:size])
            self.buf = self.buf[size:]
            got = True
            slots.feed(etype, code, value, int(sec * 1000 + usec / 1000))
        return got


SCREEN = Touchscreen(int(os.environ.get("W", "480")), int(os.environ.get("H", "320")))

import panel_screens  # noqa: E402  the harness: the UI's settings, Tk's display, the daemon's case
from panel_screens import cfg  # noqa: E402
from zyngine import zynthian_touch_layer as touch  # noqa: E402
from zyngine import zynthian_plugin_hostd_protocol  # noqa: E402

if ARM == "pointer":
    def _no_device(*a, **k):
        raise touch.NoTouchDevice("TOUCH_ARM=pointer: the panel reads no touch device")
    touch.EvdevSource = _no_device
elif FEED == "pipe":
    touch.EvdevSource = lambda path=None: PipeSource(SCREEN.pipes[1][0])


def multitouch():
    """Zynthian's driver, as zynthian_gui.py starts it, on the virtual screen."""
    import tkinterweb  # noqa: F401  multitouch imports it (a stub where it is not installed)
    from zyngui.multitouch import MultiTouch
    sm = mock.MagicMock()
    sm.power_save_mode = False
    mt = MultiTouch(sm)
    if FEED == "pipe":
        mt.max_x = mt.max_y = MAX
        mt.scale_x, mt.scale_y = cfg.display_width / MAX, cfg.display_height / MAX
        mt._f_device = os.fdopen(SCREEN.pipes[0][0], "rb", buffering=0)
        mt.device_name = "pipe"
        mt.thread = threading.Thread(target=mt._run, name="Multitouch", daemon=True)
        mt.thread.start()
    if not mt._f_device:
        nodes = sorted(os.listdir("/dev/input")) if os.path.isdir("/dev/input") else "no /dev/input"
        raise AssertionError(f"MultiTouch found no multi-touch device among {nodes}")
    print(f"  MultiTouch reads {mt.device_name}", flush=True)
    return mt


class Touch(panel_screens.Screens):

    test_every_page_of_each_plugin = None  # the pictures are panel_screens.py's

    mt = None  # one driver for the run, as one UI has one

    def setUp(self):
        super().setUp()
        if Touch.mt is None:
            Touch.mt = multitouch()

    # ---- the screen

    def open(self, stem, page_title):
        uri = zynthian_plugin_hostd_protocol.clap_address(f"/usr/lib/clap/{stem}.clap", f"org.openmixer.{stem[4:]}")
        proc = self.add_real(uri, 1)
        engine = proc.engine
        deadline = time.monotonic() + 30
        while not engine.drawn and time.monotonic() < deadline:
            time.sleep(1)
            engine.set_drawn_view()
        screen = self.control_screen(proc)
        screen.build_view()
        screen.fill_list()
        screen.show()
        self.addCleanup(lambda: (screen.hide(), screen.destroy()))
        pages = [i for i, row in enumerate(screen.list_data) if len(row) >= 5 and row[1] != -1]
        page = next(i for i in pages if screen.list_data[i][2] == page_title)
        screen.set_mode_control()
        screen.select(page)
        self.pump(screen)
        widget = next(w for w in screen.widgets.values() if hasattr(w, "build_drawn") and w.shown)
        view = widget.drawn
        self.assertIsNotNone(view, f"{stem}: the panel is not drawn by Zynthian's Tk view")
        for k, curve in view.curves.items():
            if curve.get("handles") and "frame" not in curve:
                # plugin-hostd drew no curve (0.22.4 refuses omx-eq8's curve_bind: reply.host.param-symbol-invalid):
                # the handles are placed on a flat frame, 20 Hz to 20 kHz at 0 dB; the gestures, the
                # controllers and the daemon are the real ones
                view.set_curve(k, [(20.0, 0.0), (20000.0, 0.0)])
                print(f"  {stem}: the daemon drew no curve {k}; its band handles placed on a flat frame", flush=True)
        if os.environ.get("TOUCH_DEBUG"):
            for seq in ("<ButtonPress-1>", "<B1-Motion>", "<ButtonRelease-1>"):
                widget.widget_canvas.bind(seq, lambda e, s=seq: print(f"    {s} {e.x},{e.y} root {e.x_root},{e.y_root}",
                                                                      flush=True), add="+")
            c = widget.widget_canvas
            print(f"    canvas at {c.winfo_rootx()},{c.winfo_rooty()} {c.winfo_width()}x{c.winfo_height()}; display "
                  f"{cfg.display_width}x{cfg.display_height}", flush=True)
            kp = getattr(cfg, "touch_keypad", None)
            print(f"    main_x {getattr(cfg, 'main_x', None)} touch_shown {getattr(cfg, 'touch_shown', None)} root_frame at "
                  f"{cfg.root_frame.winfo_rootx()},{cfg.root_frame.winfo_rooty()} {cfg.root_frame.winfo_width()}x"
                  f"{cfg.root_frame.winfo_height()} place {cfg.root_frame.place_info()}; keypad "
                  f"{kp and (kp.winfo_rootx(), kp.winfo_rooty(), kp.winfo_width(), kp.winfo_height(), kp.winfo_ismapped())}; "
                  f"screen {screen.main_frame.winfo_rootx()},{screen.main_frame.winfo_rooty()}", flush=True)
        if SABOTAGE == "unbind-pointer":
            for seq in ("<ButtonPress-1>", "<B1-Motion>", "<ButtonRelease-1>"):
                widget.widget_canvas.unbind(seq)
        if SABOTAGE == "no-slots":
            widget.slots = None
        print(f"  {stem} page {page_title!r}: arm {ARM}, the panel's slots "
              f"{'built' if getattr(widget, 'slots', None) else 'none'}", flush=True)
        return proc, screen, widget, view

    def pump(self, screen, seconds=1.0):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            cfg.top.update()
            screen.plot_zctrls(force=True)
            time.sleep(0.02)

    def on_screen(self, widget, x, y):
        c = widget.widget_canvas
        return c.winfo_rootx() + x, c.winfo_rooty() + y

    def run_touches(self, screen, script):
        """<script>() in a thread while Tk's main loop runs, as on a Zynthian: MultiTouch's thread makes its pointer
        events through Tk's loop. The UI's refresh (plot_zctrls) runs every 50 ms."""
        failure = []

        def refresh():
            screen.plot_zctrls()
            cfg.top.after(50, refresh)

        def drive():
            try:
                time.sleep(0.3)
                script()
            except BaseException:
                failure.append(traceback.format_exc())
            finally:
                cfg.top.after(0, cfg.top.quit)

        cfg.top.after(50, refresh)
        t = threading.Thread(target=drive, daemon=True)
        t.start()
        cfg.top.mainloop()
        t.join(5)
        self.pump(screen, 0.3)
        self.assertFalse(failure, "".join(failure))

    def controls_of(self, widget, view):
        """[(kind, gesture, zctrl)] of the view's controls, and the band handles [(gesture, freq, q)]."""
        by_index = dict(widget.controls)
        out = [(view.cells.get(i, {}).get("kind"), g, by_index.get(i)) for g, i in view.gestures]
        handles = []
        for curve in view.curves.values():
            for h in curve.get("handles") or []:
                if h["gesture"] is not None and h["gesture"].target[2] > 0:
                    handles.append((h["gesture"], h["freq"], h["gesture"].second))
        return out, handles

    def center(self, widget, g):
        x, y, w, h = g.target
        return self.on_screen(widget, x + w / 2, y + h / 2)

    def readback(self, proc, z):
        got = proc.engine.read_values({str(z.symbol): z.value})
        return float(got[str(z.symbol)])

    # ---- T1: a tap and a drag

    def test_t1_tap_and_drag_on_eq8(self):
        proc, screen, widget, view = self.open("omx-eq8", "Bands: Band 1 – Band 2")
        controls, handles = self.controls_of(widget, view)
        knob = next(z for kind, g, z in controls if kind == "knob" and z is not None and not z.readonly)
        knob_g = next(g for kind, g, z in controls if z is knob)
        switch = next(z for kind, g, z in controls if kind == "switch" and z is not None and not z.readonly)
        switch_g = next(g for kind, g, z in controls if z is switch)
        self.assertTrue(handles, "the eq8 curve placed no band handle (no curve from plugin-hostd?)")
        handle_g, freq, _ = handles[0]
        before = {k: z.value for k, z in proc.engine.zctrls.items()}
        got = {}

        def script():
            SCREEN.tap(*self.center(widget, knob_g))
            got["knob tap"] = (knob.value, widget.selected)
            x, y = self.center(widget, knob_g)
            SCREEN.drag(x, y, 0, -60)
            got["knob drag"] = knob.value
            SCREEN.tap(*self.center(widget, switch_g))
            got["switch tap"] = switch.value
            x, y = self.center(widget, handle_g)
            SCREEN.tap(x, y)
            got["handle tap"] = (freq.value, widget.selected)
            SCREEN.drag(x, y, 50, 0)
            got["handle drag"] = freq.value

        self.run_touches(screen, script)
        print(f"  knob {knob.symbol} {before[knob.symbol]} -> tap {got['knob tap']} -> drag {got['knob drag']}; "
              f"switch {switch.symbol} {before[switch.symbol]} -> {got['switch tap']}; handle {freq.symbol} "
              f"{before[freq.symbol]} -> tap {got['handle tap']} -> drag {got['handle drag']}", flush=True)
        self.assertEqual(got["knob tap"], (before[knob.symbol], knob.symbol), "a tap on a knob selects it, no value")
        self.assertNotEqual(got["knob drag"], before[knob.symbol], "a drag on a knob moved nothing")
        self.assertNotEqual(got["switch tap"], before[switch.symbol], "a tap on a switch did not flip it")
        self.assertEqual(got["handle tap"], (before[freq.symbol], freq.symbol), "a tap on a handle selects it, no value")
        self.assertNotEqual(got["handle drag"], before[freq.symbol], "a drag on a band handle moved nothing")
        for z in (knob, switch, freq):
            self.assertAlmostEqual(self.readback(proc, z), float(z.value), places=2, msg=f"the daemon holds {z.symbol}")

    def test_t1_tap_and_drag_on_comp_and_its_meters(self):
        proc, screen, widget, view = self.open("omx-comp", "Easy")
        controls, _ = self.controls_of(widget, view)
        knob = next(z for kind, g, z in controls if kind == "knob" and z is not None and not z.readonly)
        knob_g = next(g for kind, g, z in controls if z is knob)
        self.assertTrue(view.meter_parts, "omx-comp's panel draws no meter")
        meter = view.meter_parts[min(view.meter_parts)]["box"]
        before = {k: z.value for k, z in proc.engine.zctrls.items()}
        got = {}

        def script():
            x, y = self.on_screen(widget, meter.x + meter.w / 2, meter.y + meter.h * 0.8)
            SCREEN.drag(x, y, 0, -meter.h * 0.6)
            got["meter drag"] = {k: z.value for k, z in proc.engine.zctrls.items()}
            x, y = self.center(widget, knob_g)
            print(f"    knob {knob.symbol} at {x},{y} target {knob_g.target}", flush=True)
            SCREEN.drag(x, y, 0, -60)
            got["knob drag"] = knob.value

        self.run_touches(screen, script)
        print(f"  meter drag changed {[k for k in before if got['meter drag'][k] != before[k]]}; knob {knob.symbol} "
              f"{before[knob.symbol]} -> {got['knob drag']}", flush=True)
        self.assertEqual(got["meter drag"], before, "a drag over a read-only meter moved a controller")
        self.assertNotEqual(got["knob drag"], before[knob.symbol], "a drag on a knob moved nothing")
        self.assertAlmostEqual(self.readback(proc, knob), float(knob.value), places=2)

    # ---- T2: a pinch on a band handle

    def test_t2_pinch_on_a_band_handle_scales_its_q(self):
        if ARM == "pointer":
            self.skipTest("TOUCH_ARM=pointer: Tk's pointer is one finger; a pinch is read from the panel's slots")
        proc, screen, widget, view = self.open("omx-eq8", "Bands: Band 1 – Band 2")
        _, handles = self.controls_of(widget, view)
        self.assertTrue(handles, "the eq8 curve placed no band handle")
        handle_g, freq, second = next((h for h in handles if h[2] is not None), (None, None, None))
        self.assertIsNotNone(handle_g, "no band handle has a Q (the gesture's second travel)")
        q0 = second[1]()
        f0 = freq.value
        x, y, w, h = handle_g.target
        # the gesture table's pinch: both fingers begin inside the control's target (here the handle's), within the
        # palm guard of each other
        a = self.on_screen(widget, x + w * 0.2, y + h / 2)
        b = self.on_screen(widget, x + w * 0.8, y + h / 2)
        spread = (b[0] - a[0]) * 2.0  # the spread triples
        got = {}

        def script():
            SCREEN.pinch(a, b, spread)
            got["q"] = second[1]()

        self.run_touches(screen, script)
        ratio = (b[0] - a[0] + spread) / (b[0] - a[0])
        print(f"  handle {freq.symbol} target {handle_g.target}: fingers {a} {b} spread +{spread:.1f} px (x{ratio:.2f});"
              f" Q {q0} -> {got['q']}; frequency {f0} -> {freq.value}", flush=True)
        self.assertNotEqual(got["q"], q0, "the pinch on a band handle did not change its Q")
        self.assertAlmostEqual(got["q"] / q0, ratio, delta=0.25 * ratio, msg="the Q is not scaled by the spread")

    # ---- T3: touch navigation beside the panel

    def test_t3_a_drag_on_the_panel_is_no_navigation(self):
        if not NAV:
            self.skipTest("WIRING is not TOUCH_ONLY: no touch keypad")
        proc, screen, widget, view = self.open("omx-eq8", "Bands: Band 1 – Band 2")
        keypad = cfg.touch_keypad
        self.assertIsNotNone(keypad, "TOUCH_ONLY drew no touch keypad")
        self.assertTrue(cfg.touch_shown, "the touch keypad is not shown")
        controls, _ = self.controls_of(widget, view)
        knob_g = next(g for kind, g, z in controls if kind == "knob" and z is not None and not z.readonly)
        queue = cfg.zyngui.cuia_queue
        page = screen.index
        bx0, by0, bx1, by1 = keypad.bbox("v5_button_0")
        key = (keypad.winfo_rootx() + (bx0 + bx1) / 2, keypad.winfo_rooty() + (by0 + by1) / 2)
        got = {}

        def script():
            queue.reset_mock()
            x, y = self.center(widget, knob_g)
            SCREEN.drag(x, y, key[0] - x, 0)  # sideways, ending over the keypad's first button
            got["drag"] = list(queue.put_nowait.call_args_list)
            SCREEN.drag(x, y, 0, 80)  # down, as a list's swipe
            got["swipe"] = list(queue.put_nowait.call_args_list)
            queue.reset_mock()
            SCREEN.tap(*key)
            got["key"] = [c.args for c in queue.put_nowait.call_args_list]

        self.run_touches(screen, script)
        print(f"  keypad at {keypad.winfo_rootx()},{keypad.winfo_rooty()}; drag -> {got['drag']}; swipe -> "
              f"{got['swipe']}; key tap -> {got['key']}; page {page} -> {screen.index}", flush=True)
        self.assertEqual(got["drag"], [], "a drag begun on the panel pressed a keypad button")
        self.assertEqual(got["swipe"], [], "a downward drag on the panel was taken as navigation")
        self.assertEqual(screen.index, page, "a drag on the panel changed the page")
        self.assertTrue(screen.shown, "a drag on the panel left the control screen")
        self.assertEqual(got["key"], [("zynswitch 4,P",), ("zynswitch 4,R",)], "the keypad's first button no longer works")


def tearDownModule():
    """MultiTouch's thread is not a daemon: stopped here, or the run never exits (pytest's timeout, 124, on a uinput run)."""
    if Touch.mt is not None:
        Touch.mt.stop()
    SCREEN.close()


if __name__ == "__main__":
    import unittest
    unittest.main()
