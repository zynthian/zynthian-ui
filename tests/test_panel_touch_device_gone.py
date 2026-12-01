# -*- coding: utf-8 -*-
#
# A touch screen that goes away while the panel reads it (unplugged, its driver reloaded, a uinput screen closed): the
# kernel answers the next read with ENODEV. The panel stops reading it, says so once, and goes on with the pointer;
# before, the OSError came out of the Tk `after` callback (zynthian_widget_omx_panel.poll_touch) as a traceback, and
# out of every pointer event too (pointer_is_touch).
#
# Copyright (C) 2026 Pau Aliagas <linuxnow@gmail.com>
# SPDX-License-Identifier: GPL-2.0-or-later

import errno
import os
import sys
import types
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_omx_panel_join_by_param import load_widget  # noqa: E402  (the widget under stand-ins for Tk and the GUI)

widget_mod = load_widget()


class GoneSource:
    """An EvdevSource whose device went away: every read raises ENODEV, as evdev's read does then."""
    device = types.SimpleNamespace(name="omx-vtouch", path="/dev/input/event9")
    ranges = ((0, 4095), (0, 4095))

    def __init__(self):
        self.reads = 0

    def poll(self, slots):
        self.reads += 1
        raise OSError(errno.ENODEV, "No such device")


class TouchDeviceGone(unittest.TestCase):

    def widget(self):
        w = widget_mod.zynthian_widget_omx_panel.__new__(widget_mod.zynthian_widget_omx_panel)
        w.touch, w.slots, w.reader = GoneSource(), types.SimpleNamespace(live={}), object()
        w.touch_route, w.polling, w.touch_at = (lambda *a: None), True, float("-inf")
        w.after_calls = []
        w.after = lambda ms, f: w.after_calls.append(f)
        w.refresh_gui = lambda: None
        widget_mod._said.clear()
        return w

    def test_the_poll_stops_reading_a_device_that_went_away_and_says_so_once(self):
        w = self.widget()
        source = w.touch
        with self.assertLogs(level="WARNING") as said:
            w.poll_touch()
        self.assertIsNone(w.slots, "the reader is dropped")
        self.assertIsNone(w.touch, "the device is not read again")
        self.assertFalse(w.polling)
        self.assertEqual(w.after_calls, [], "no further poll is scheduled")
        self.assertEqual(source.reads, 1)
        self.assertIn("omx-vtouch", "\n".join(said.output), "the device is named")
        self.assertEqual(len(said.output), 1)

    def test_a_pointer_event_after_it_is_a_pointer_event(self):
        w = self.widget()
        with self.assertLogs(level="WARNING"):
            self.assertFalse(w.pointer_is_touch(), "with no device every pointer event is the pointer's")
        self.assertFalse(w.pointer_is_touch())
        self.assertIsNone(w.touch)

    def test_a_later_build_reads_no_device(self):
        w = self.widget()
        with self.assertLogs(level="WARNING"):
            w.poll_touch()
        w.listen_touch(object())
        self.assertIsNone(w.slots, "a build after the device went away has no touch reader")


if __name__ == "__main__":
    unittest.main()
