# -*- coding: utf-8 -*-
#
# The names zynautoconnect gives JACK ports under PipeWire are the names they have under jack2. MIDI settings
# (snapshots' midi_capture, controller drivers, user port names) are kept by a port's uid (alias 0), the audio input
# and output screens show the card beside each port, and webconf (another JACK client) shows each MIDI port's
# friendly name. Measured on a Raspberry Pi 5 (Zynthian, a USB Audio CODEC, the USB gadget, snd-virmidi) under jack2
# (jackd -X raw, a2jmidid) and PipeWire 1.6.12: the uids below are what jack2 gave the same ports there; the USB
# keyboard is built from the same code path with a card the Pi did not have.
#
# Copyright (C) 2026 Pau Aliagas <linuxnow@gmail.com>
# SPDX-License-Identifier: GPL-2.0-or-later

import io
import json
import os
import tempfile
import unittest
from unittest import mock

from zynautoconnect import zynthian_autoconnect as ac


class port:
    """A JACK port: name, direction, aliases, uuid"""

    def __init__(self, name, is_output, aliases=(), uuid=0, is_physical=True):
        self.name = name
        self.shortname = name.split(":", 1)[1]
        self.is_output = is_output
        self.is_input = not is_output
        self.is_physical = is_physical
        self.aliases = list(aliases)
        self.uuid = uuid

    def set_alias(self, alias):
        self.aliases.append(alias)

    def unset_alias(self, alias):
        self.aliases.remove(alias)


def bridge_port(name, client, seq_port, card=None):
    """A Midi-Bridge port as pw-dump shows it (PipeWire 1.6.12)"""
    direction = "capture" if name.endswith("(capture)") else "playback"
    props = {"node.id": 47, "object.path": f"alsa:seq:default:client_{client}:{direction}_{seq_port}",
             "port.name": name.split(":", 1)[1], "port.physical": True}
    if card is not None:
        props["api.alsa.card"] = card
    return {"id": 100 + len(name), "type": "PipeWire:Interface:Port", "info": {"props": props}}


PW_DUMP = [
    {"id": 47, "type": "PipeWire:Interface:Node",
     "info": {"props": {"factory.name": "api.alsa.seq.bridge", "media.class": "Midi/Bridge", "node.name": "Midi-Bridge"}}},
    bridge_port("Midi-Bridge:Midi Through: Port-0 (capture)", 14, 0),
    bridge_port("Midi-Bridge:f_midi: (capture)", 28, 0, 3),
    bridge_port("Midi-Bridge:f_midi: (playback)", 28, 0, 3),
    bridge_port("Midi-Bridge:Virtual Raw MIDI 7-0:VirMIDI 7-0 (capture)", 44, 0, 7),
    bridge_port("Midi-Bridge:Virtual Raw MIDI 7-0:VirMIDI 7-0 (playback)", 44, 0, 7),
    bridge_port("Midi-Bridge:Mbox 2: MIDI 1 (capture)", 24, 0, 2),
    bridge_port("Midi-Bridge:Mbox 2: MIDI 1 (playback)", 24, 0, 2),
    bridge_port("Midi-Bridge:Pure Data:Pure Data Midi-In 1 (playback)", 129, 0),
    bridge_port("Midi-Bridge:Pure Data:Pure Data Midi-Out 1 (capture)", 129, 1),
]

# /proc/asound/seq/clients on the Pi (snd-virmidi loaded), with the keyboard's client and Pure Data's
SEQ_CLIENTS = """Client info
  cur  clients : 6

Client   0 : "System" [Kernel Legacy]
  Port   0 : "Timer" (Rwe-) [In/Out]
Client  14 : "Midi Through" [Kernel Legacy]
  Port   0 : "Midi Through Port-0" (RWe-) [In/Out]
    Connecting To: 128:0[r:0]
Client  24 : "Mbox 2" [Kernel Legacy]
  Port   0 : "Mbox 2 MIDI 1" (RWeX) [In/Out]
Client  28 : "f_midi" [Kernel Legacy]
  Port   0 : "f_midi" (RWeX) [In/Out]
Client  44 : "Virtual Raw MIDI 7-0" [Kernel Legacy]
  Port   0 : "VirMIDI 7-0" (RWeX) [In/Out]
Client 129 : "Pure Data" [User Legacy]
  Port   0 : "Pure Data Midi-In 1" (-We-) [Out]
  Port   1 : "Pure Data Midi-Out 1" (R-e-) [In]
"""

# /proc/asound/card<n>/midi0 (first line: the rawmidi device's name) and usbbus ("<bus>/<address>")
PROC = {
    "/proc/asound/card2/midi0": "Mbox 2\n\nOutput 0\n  Tx bytes     : 0\nInput 0\n  Rx bytes     : 0\n",
    "/proc/asound/card2/usbbus": "001/005\n",
    "/proc/asound/card3/midi0": "f_midi\n\nOutput 0\n  Tx bytes     : 0\nInput 0\n  Rx bytes     : 0\n",
    "/proc/asound/card7/midi0": "Virtual Raw MIDI\n\nOutput 0\n  Tx bytes     : 0\nInput 0\n  Rx bytes     : 0\n",
    "/proc/asound/seq/clients": SEQ_CLIENTS,
}

real_open = open


def fake_open(path, *args, **kwargs):
    if path in PROC:
        return io.StringIO(PROC[path])
    if str(path).startswith("/proc/asound"):
        raise FileNotFoundError(path)
    return real_open(path, *args, **kwargs)


class names(unittest.TestCase):

    def setUp(self):
        pw_dump = mock.MagicMock(name="pw-dump")
        pw_dump.return_value.stdout = json.dumps(PW_DUMP)
        usb_device = mock.MagicMock(port_numbers=(2,))
        patches = [mock.patch("subprocess.run", pw_dump),
                   mock.patch("builtins.open", fake_open),
                   mock.patch.object(ac, "ASOUND_DIR", "/proc/asound"),
                   mock.patch("os.path.isfile", lambda path: path in PROC),
                   mock.patch.object(ac.usb.core, "find", return_value=usb_device, create=True),
                   mock.patch.object(ac, "midi_bridge_ports", {}, create=True)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def jack2(self, name, is_output, card=None):
        """build_midi_port_name for jack2's port: jackd -X raw's "in-hw-<card>-<device>-<subdevice>-<name>" alias"""
        aliases = [f"{'in' if is_output else 'out'}-hw-{card}-0-0-{name}"] if card is not None else []
        return ac.build_midi_port_name(port(name, is_output, aliases))

    def pipewire(self, name, is_output):
        return ac.build_midi_port_name(port(name, is_output))

    def test_usb_device_has_jack2_uid(self):
        self.assertEqual(self.jack2("system:midi_capture_2", True, 2), ("USB:1.2/Mbox 2 IN 1", "Mbox 2"))
        self.assertEqual(self.pipewire("Midi-Bridge:Mbox 2: MIDI 1 (capture)", True), ("USB:1.2/Mbox 2 IN 1", "Mbox 2"))
        self.assertEqual(self.pipewire("Midi-Bridge:Mbox 2: MIDI 1 (playback)", False),
                         self.jack2("system:midi_playback_2", False, 2))

    def test_usb_device_id_finds_its_controller_driver(self):
        uid = self.pipewire("Midi-Bridge:Mbox 2: MIDI 1 (capture)", True)[0]
        with mock.patch.object(ac, "devices_in", [port("Midi-Bridge:Mbox 2: MIDI 1 (capture)", True, [uid, "Mbox 2"])]):
            self.assertEqual(ac.get_midi_in_devid(0), "Mbox 2 IN 1", "the ctrldev drivers' dev_ids are this")

    def test_usb_gadget_has_jack2_uid(self):
        self.assertEqual(self.pipewire("Midi-Bridge:f_midi: (capture)", True), ("USB:f_midi OUT 1 IN 1", "USB HOST"))
        self.assertEqual(self.pipewire("Midi-Bridge:f_midi: (playback)", False), ("USB:f_midi IN 1 OUT 1", "USB HOST"))

    def test_other_alsa_ports_have_a2jmidid_uid(self):
        # jack2: a2jmidid's ports, uid = port name (measured on the Pi)
        self.assertEqual(self.pipewire("Midi-Bridge:Virtual Raw MIDI 7-0:VirMIDI 7-0 (capture)", True),
                         ("a2j:Virtual Raw MIDI 7-0 [44] (capture): [0] VirMIDI 7-0",
                          "Virtual Raw MIDI 7-0 [44] (capture): [0] VirMIDI 7-0"))
        self.assertEqual(self.pipewire("Midi-Bridge:Virtual Raw MIDI 7-0:VirMIDI 7-0 (playback)", False)[0],
                         "a2j:Virtual Raw MIDI 7-0 [44] (playback): [0] VirMIDI 7-0")
        self.assertEqual(self.pipewire("Midi-Bridge:Midi Through: Port-0 (capture)", True)[0],
                         "a2j:Midi Through [14] (capture): [0] Midi Through Port-0")

    def test_a2j_name_replaces_characters_jack_refuses(self):
        with mock.patch.object(ac, "get_alsa_seq_names", return_value={(130, 0): ("Ardour v8.1", "MIDI #1")}):
            self.assertEqual(ac.a2j_port_name(130, 0, True), "Ardour v8 1 [130] (capture): [0] MIDI  1")

    def test_unknown_to_pw_dump_keeps_the_port_name_uid(self):
        self.assertEqual(self.pipewire("Midi-Bridge:Gone:Gone MIDI 1 (capture)", True),
                         ("ALSA:Gone:Gone MIDI 1 IN 1", "Gone:Gone MIDI 1"))

    def test_pure_data_ports(self):
        with mock.patch.object(ac, "jack_is_pipewire", False, create=True):
            self.assertEqual(ac.get_alsa_seq_client_jackname("Pure Data", 129), "Pure Data \\[129\\]")
        with mock.patch.object(ac, "jack_is_pipewire", True, create=True):
            regex = ac.get_alsa_seq_client_jackname("Pure Data", 129)
        import re
        bridge = [p["info"]["props"]["port.name"] for p in PW_DUMP[1:]]
        self.assertEqual([n for n in bridge if re.search(regex, f"Midi-Bridge:{n}")],
                         ["Pure Data:Pure Data Midi-In 1 (playback)", "Pure Data:Pure Data Midi-Out 1 (capture)"])


class client:
    def __init__(self, ports):
        self.ports = ports
        self.properties = {}

    def get_ports(self, name_pattern="", is_audio=False, is_midi=False, is_input=False, is_output=False,
                  is_physical=False):
        return [p for p in self.ports if p.name.startswith(name_pattern) and (p.is_input == is_input or p.is_output == is_output)
                and (p.is_physical or not is_physical)]

    def set_property(self, subject, key, value, type=''):
        self.properties[(subject, key)] = value


class audio_aliases(unittest.TestCase):
    """The audio input and output screens show "Input 1 (CODEC 1)": the card, from the port's alias"""

    def test_jack2_from_jackd_alias(self):
        ports = [port("system:capture_1", True, ["alsa_pcm:hw:CODEC:in1"]),
                 port("system:capture_2", True, ["alsa_pcm:hw:CODEC:in2"]),
                 port("system:playback_1", False, ["alsa_pcm:hw:CODEC:out1"])]
        with mock.patch.object(ac, "jack_is_pipewire", False, create=True), mock.patch.object(ac, "jclient", client(ports)):
            ac.update_system_audio_aliases()
        self.assertEqual([p.aliases for p in ports], [["CODEC 1"], ["CODEC 2"], ["CODEC 1"]])

    def test_pipewire_from_its_card(self):
        # pipewire-jack: no aliases, and its own system:monitor_<n> ports
        ports = [port("system:capture_1", True), port("system:capture_2", True),
                 port("system:monitor_1", True, is_physical=False), port("system:playback_1", False),
                 port("system:playback_2", False)]
        with mock.patch.object(ac, "jack_is_pipewire", True, create=True), mock.patch.object(ac, "jack_audio_device", "CODEC"), \
                mock.patch.object(ac, "jclient", client(ports)):
            ac.update_system_audio_aliases()
        self.assertEqual([p.aliases for p in ports], [["CODEC 1"], ["CODEC 2"], [], ["CODEC 1"], ["CODEC 2"]])


class published_names(unittest.TestCase):
    """Under PipeWire the aliases live in zynautoconnect only: webconf reads each friendly name as JACK metadata"""

    def test_friendly_names_are_published_once(self):
        jack_client = client([])
        with mock.patch.object(ac, "jclient", jack_client), \
                mock.patch.object(ac, "pipewire_port_aliases", {7: ["USB:f_midi OUT 1 IN 1", "USB HOST"], 8: ["CODEC 1"]}), \
                mock.patch.object(ac, "pipewire_port_pretty_names", {}, create=True):
            ac.publish_pipewire_port_names()
            self.assertEqual(jack_client.properties, {(7, ac.jack.METADATA_PRETTY_NAME): "USB HOST"})
            jack_client.properties.clear()
            ac.publish_pipewire_port_names()
            self.assertEqual(jack_client.properties, {}, "unchanged: not published again")
            ac.pipewire_port_aliases[7][1] = "My keyboard"
            ac.publish_pipewire_port_names()
            self.assertEqual(jack_client.properties, {(7, ac.jack.METADATA_PRETTY_NAME): "My keyboard"}, "a rename")


if __name__ == "__main__":
    unittest.main()
