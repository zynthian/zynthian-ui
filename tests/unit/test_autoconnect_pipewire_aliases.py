# -*- coding: utf-8 -*-
#
# zynautoconnect's MIDI port aliases under PipeWire. pipewire-jack keeps no aliases on another client's ports, so
# zynautoconnect keeps them itself (patch_jack_library). jack.Client.get_ports returns new port objects at every call:
# aliases kept on the object were gone at the next 2 s cycle, every hardware MIDI port looked new, and midi_autoconnect
# ran every cycle (30 times a minute on a Raspberry Pi 5 with PipeWire 1.6.12; none under jack2).
#
# Copyright (C) 2026 Pau Aliagas <linuxnow@gmail.com>
# SPDX-License-Identifier: GPL-2.0-or-later

import threading
import unittest
from unittest import mock

from zynautoconnect import zynthian_autoconnect as ac


def pipewire_port_class():
    """A JACK port class as pipewire-jack gives it: no aliases on another client's port, setting one fails.
    jack.Port compares equal by the server's port; here by its uuid."""

    class port:
        def __init__(self, name, uuid, is_output=True):
            self.name = name
            self.shortname = name.split(":", 1)[1]
            self.uuid = uuid
            self.is_output = is_output
            self.is_input = not is_output

        def __eq__(self, other):
            return isinstance(other, port) and other.uuid == self.uuid

        def __hash__(self):
            return hash(self.uuid)

        @property
        def aliases(self):
            return []

        def set_alias(self, alias):
            raise RuntimeError("pipewire-jack: not our port")

        def unset_alias(self, alias):
            raise RuntimeError("pipewire-jack: not our port")

    ac.patch_jack_library(port)
    return port


class fake_client:
    """get_ports returns a new object for each port at every call, as jack.Client does"""

    def __init__(self, port_class, physical):
        self.port_class = port_class
        self.physical = physical

    def get_ports(self, name_pattern="", is_audio=False, is_midi=False, is_input=False, is_output=False,
                  is_physical=False):
        if not is_physical:
            return []
        return [self.port_class(name, uuid, out) for name, uuid, out in self.physical
                if (is_output and out) or (is_input and not out)]


# A USB MIDI keyboard under PipeWire 1.6.12: its ports and their uuids
KEYBOARD = [("Midi-Bridge:Keystation 49 MK3:Keystation 49 MK3 MIDI 1 (capture)", 101, True),
            ("Midi-Bridge:Keystation 49 MK3:Keystation 49 MK3 MIDI 1 (playback)", 102, False)]


class pipewire_aliases(unittest.TestCase):

    def setUp(self):
        # no pw-dump: the keyboard keeps the name-derived uid
        for p in (mock.patch.object(ac, "pipewire_port_aliases", {}), mock.patch.object(ac, "midi_bridge_ports", {}, create=True),
                  mock.patch.object(ac, "get_midi_bridge_ports", return_value={}, create=True)):
            p.start()
            self.addCleanup(p.stop)
        self.port = pipewire_port_class()

    def test_a_new_object_for_the_same_port_keeps_its_aliases(self):
        first = self.port(KEYBOARD[0][0], 101)
        ac.update_midi_port_aliases(first)
        again = self.port(KEYBOARD[0][0], 101)
        self.assertEqual(again.aliases, ["ALSA:Keystation 49 MK3:Keystation 49 MK3 MIDI 1 IN 1",
                                         "Keystation 49 MK3:Keystation 49 MK3 MIDI 1"])

    def test_a_port_registered_again_has_no_aliases(self):
        ac.update_midi_port_aliases(self.port(KEYBOARD[0][0], 101))
        self.assertEqual(self.port(KEYBOARD[0][0], 107).aliases, [], "a new uuid is a new port, as under jack2")

    def test_unset_alias(self):
        first = self.port(KEYBOARD[0][0], 101)
        ac.update_midi_port_aliases(first)
        self.port(KEYBOARD[0][0], 101).unset_alias(first.aliases[1])
        self.assertEqual(len(self.port(KEYBOARD[0][0], 101).aliases), 1)

    def cycle(self):
        return ac.update_hw_midi_ports()

    def test_unchanged_ports_are_no_change(self):
        with mock.patch.object(ac, "jclient", fake_client(self.port, KEYBOARD)), \
                mock.patch.object(ac, "lock", threading.Lock()), \
                mock.patch.object(ac, "is_host_usb_connected", return_value=False), \
                mock.patch.object(ac, "hw_midi_src_ports", []), mock.patch.object(ac, "hw_midi_dst_ports", []):
            self.assertTrue(self.cycle(), "the keyboard is new")
            self.assertEqual([self.cycle() for _ in range(5)], [False] * 5,
                             "the same ports at the next cycles: midi_autoconnect does not run again")


if __name__ == "__main__":
    unittest.main()
