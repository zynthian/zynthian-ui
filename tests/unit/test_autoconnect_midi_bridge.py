# -*- coding: utf-8 -*-
#
# zynautoconnect's hardware MIDI ports under PipeWire. pipewire-jack names the ALSA MIDI ports
# "Midi-Bridge:<ALSA port name> (capture|playback)", with no aliases. Under jack2 Midi Through is a2j's and is
# skipped, and the USB gadget (f_midi) is skipped while no USB host is connected; under PipeWire both took the first
# ZynMidiRouter device slots, so a hardware device moved from dev0 to dev2 (on a Raspberry Pi 5 with an Mbox 2).
#
# Copyright (C) 2026 Pau Aliagas <linuxnow@gmail.com>
# SPDX-License-Identifier: GPL-2.0-or-later

import threading
import unittest
from unittest import mock

from zynautoconnect import zynthian_autoconnect as ac


class port:
    """A JACK port as jack.Client.get_ports returns it: a new object per call, equal by name"""

    def __init__(self, name, is_output, aliases=()):
        self.name = name
        self.shortname = name.split(":", 1)[1]
        self.is_output = is_output
        self.is_input = not is_output
        self.aliases = list(aliases)

    def __eq__(self, other):
        return isinstance(other, port) and other.name == self.name

    def __hash__(self):
        return hash(self.name)

    def set_alias(self, alias):
        self.aliases.append(alias)

    def unset_alias(self, alias):
        self.aliases.remove(alias)


# The physical MIDI ports under PipeWire 1.4.2 on a Raspberry Pi 5 with an Mbox 2: Midi Through, the USB gadget and
# the Mbox 2's MIDI
PIPEWIRE = [("Midi-Bridge:Midi Through Port-0 (capture)", True), ("Midi-Bridge:f_midi (capture)", True),
            ("Midi-Bridge:Mbox 2 MIDI 1 (capture)", True), ("Midi-Bridge:Midi Through Port-0 (playback)", False),
            ("Midi-Bridge:f_midi (playback)", False), ("Midi-Bridge:Mbox 2 MIDI 1 (playback)", False)]
# The same Pi under jack2 (-X raw): the f_midi ports carry the uid zynautoconnect gave them; a2j's Midi Through
JACK2 = [("system:midi_capture_1", True, ["USB:f_midi OUT 1 IN 1", "USB HOST"]), ("system:midi_capture_2", True, []),
         ("a2j:Midi Through [14] (capture): Midi Through Port-0", True, []),
         ("system:midi_playback_1", False, ["USB:f_midi IN 1 OUT 1", "USB HOST"]), ("system:midi_playback_2", False, [])]
# The USB gadget's ports on a Raspberry Pi 5 under PipeWire 1.6.12 (jack_lsp), and the aliases zynautoconnect gave the
# same ports under jack2 on that Pi (jack_lsp -A): system:midi_capture_1 "USB:f_midi OUT 1 IN 1",
# system:midi_playback_1 "USB:f_midi IN 1 OUT 1"
PIPEWIRE_1_6 = [("Midi-Bridge:f_midi: (capture)", True), ("Midi-Bridge:f_midi: (playback)", False)]


class fake_client:

    def __init__(self, physical):
        self.physical = physical

    def get_ports(self, name_pattern="", is_audio=False, is_midi=False, is_input=False, is_output=False,
                  is_physical=False):
        if not is_physical:
            return []
        return [port(*p) for p in self.physical if (is_output and p[1]) or (is_input and not p[1])]


class no_pw_dump(unittest.TestCase):
    """pw-dump not available: the Midi-Bridge ports' uids come from their JACK names"""

    def setUp(self):
        for p in (mock.patch.object(ac, "midi_bridge_ports", {}, create=True), mock.patch.object(ac, "get_midi_bridge_ports", return_value={}, create=True)):
            p.start()
            self.addCleanup(p.stop)


class hardware_midi_ports(no_pw_dump):

    def update(self, physical, host_usb=False):
        with mock.patch.object(ac, "jclient", fake_client(physical)), \
                mock.patch.object(ac, "lock", threading.Lock()), \
                mock.patch.object(ac, "is_host_usb_connected", return_value=host_usb), \
                mock.patch.object(ac, "hw_midi_src_ports", []), mock.patch.object(ac, "hw_midi_dst_ports", []):
            ac.update_hw_midi_ports()
            return [p.name for p in ac.hw_midi_src_ports], [p.name for p in ac.hw_midi_dst_ports]

    def test_pipewire_device_takes_the_first_slot(self):
        src, dst = self.update(PIPEWIRE)
        self.assertEqual(src, ["Midi-Bridge:Mbox 2 MIDI 1 (capture)"], "dev0 is the device, as under jack2")
        self.assertEqual(dst, ["Midi-Bridge:Mbox 2 MIDI 1 (playback)"])

    def test_pipewire_usb_gadget_with_a_host(self):
        src, dst = self.update(PIPEWIRE, host_usb=True)
        self.assertEqual(src, ["Midi-Bridge:f_midi (capture)", "Midi-Bridge:Mbox 2 MIDI 1 (capture)"])
        self.assertEqual(dst, ["Midi-Bridge:f_midi (playback)", "Midi-Bridge:Mbox 2 MIDI 1 (playback)"])

    def test_skipped_usb_gadget_keeps_its_names(self):
        # jack2 gives the gadget's ports their uid at the first cycle and finds them by it: they are skipped, named
        named = {}
        with mock.patch.object(ac, "update_midi_port_aliases", lambda p: named.setdefault(p.name, True)):
            self.update(PIPEWIRE)
        self.assertEqual(sorted(named), ["Midi-Bridge:Mbox 2 MIDI 1 (capture)", "Midi-Bridge:Mbox 2 MIDI 1 (playback)",
                                         "Midi-Bridge:f_midi (capture)", "Midi-Bridge:f_midi (playback)"])

    def test_jack2_unchanged(self):
        src, dst = self.update(JACK2)
        self.assertEqual(src, ["system:midi_capture_2"])
        self.assertEqual(dst, ["system:midi_playback_2"])

    def test_pipewire_uids_are_the_device_name(self):
        names = {p[0]: ac.build_midi_port_name(port(*p)) for p in PIPEWIRE}
        self.assertEqual(names["Midi-Bridge:Mbox 2 MIDI 1 (capture)"], ("ALSA:Mbox 2 MIDI 1 IN 1", "Mbox 2 MIDI 1"))
        self.assertEqual(names["Midi-Bridge:Mbox 2 MIDI 1 (playback)"], ("ALSA:Mbox 2 MIDI 1 OUT 1", "Mbox 2 MIDI 1"))
        self.assertEqual(names["Midi-Bridge:f_midi (capture)"], ("USB:f_midi OUT 1 IN 1", "USB HOST"), "jack2's uid")
        self.assertEqual(names["Midi-Bridge:f_midi (playback)"], ("USB:f_midi IN 1 OUT 1", "USB HOST"))
        # an input device finds its output as under jack2 (dev_in_2_dev_out: the uid's IN -> OUT)
        self.assertEqual(names["Midi-Bridge:Mbox 2 MIDI 1 (capture)"][0].replace("IN", "OUT"),
                         names["Midi-Bridge:Mbox 2 MIDI 1 (playback)"][0])


class usb_gadget_uid(no_pw_dump):
    """The USB gadget's ports have one uid under both stacks, so its saved MIDI settings follow it across a switch"""

    def jack2_name(self, is_output):
        # jackd -X raw names the gadget's ports by an "in-hw-<card>-<device>-<subdevice>-<name>" alias first
        alias = "in-hw-3-0-0-f_midi" if is_output else "out-hw-3-0-0-f_midi"
        midi0 = "f_midi\n\nOutput 0\nInput 0\n"
        with mock.patch("builtins.open", mock.mock_open(read_data=midi0)):
            return ac.build_midi_port_name(port("system:midi_capture_1" if is_output else "system:midi_playback_1",
                                                is_output, [alias]))

    def test_jack2_uids(self):
        self.assertEqual(self.jack2_name(True), ("USB:f_midi OUT 1 IN 1", "USB HOST"))
        self.assertEqual(self.jack2_name(False), ("USB:f_midi IN 1 OUT 1", "USB HOST"))

    def test_pipewire_uid_is_jack2_uid(self):
        for name, is_output in PIPEWIRE_1_6:
            self.assertEqual(ac.build_midi_port_name(port(name, is_output)), self.jack2_name(is_output), name)


if __name__ == "__main__":
    unittest.main()
