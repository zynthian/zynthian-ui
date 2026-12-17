# -*- coding: utf-8 -*-
#
# zynautoconnect's main audio device (jack_audio_device): the ALSA card the JACK server drives. The "Dummy" branches
# and the ALSA card lists (alsa_in/alsa_out hot-plug, TTS) read it. Under jack2 it is the "hw:" argument of jackd's
# command line; under PipeWire (pipewire-jack's libjack) there is no jackd process, so it is the card of the ALSA sink
# PipeWire drives.
#
# Copyright (C) 2026 Pau Aliagas <linuxnow@gmail.com>
# SPDX-License-Identifier: GPL-2.0-or-later

import json
import os
import tempfile
import unittest
from unittest import mock

from zynautoconnect import zynthian_autoconnect as ac


class proc:
    def __init__(self, name, cmdline):
        self.info = {"pid": 1, "name": name, "cmdline": cmdline}


JACKD = proc("jackd", ["jackd", "-P", "70", "-s", "-S", "-d", "alsa", "-d", "hw:M2", "-r", "48000", "-p", "256", "-n", "3"])
OTHERS = [proc("systemd", ["/sbin/init"]), proc("python3", ["python3", "zynthian_main.py"])]


def node(name, card, media_class="Audio/Sink"):
    return {"id": 40 + card, "type": "PipeWire:Interface:Node",
            "info": {"props": {"node.name": name, "media.class": media_class, "device.api": "alsa",
                               "api.alsa.pcm.card": card, "alsa.card": card}}}


def default_sink(name):
    return {"id": 30, "type": "PipeWire:Interface:Metadata", "props": {"metadata.name": "default"},
            "metadata": [{"subject": 0, "key": "default.audio.sink", "type": "Spa:String:JSON", "value": {"name": name}}]}


# pw-dump's shape (PipeWire 1.4, WirePlumber 0.5: the "default" metadata and the ALSA sink nodes, the card an integer),
# with the Zynthian Pi's cards: the Mbox 2 (card 2) and snd-dummy (card 3)
PW_DUMP = [default_sink("alsa_output.usb-Avid_Mbox_2.pro-output-0"),
           node("alsa_output.platform-Dummy.pro-output-0", 3),
           node("alsa_input.usb-Avid_Mbox_2.pro-input-0", 2, "Audio/Source"),
           node("alsa_output.usb-Avid_Mbox_2.pro-output-0", 2)]


class jack_audio_device(unittest.TestCase):

    def setUp(self):
        self.asound = tempfile.TemporaryDirectory()
        for card, card_id in ((2, "M2"), (3, "Dummy")):
            os.makedirs(f"{self.asound.name}/card{card}")
            with open(f"{self.asound.name}/card{card}/id", "w") as f:
                f.write(card_id + "\n")
        self.pw_dump = mock.MagicMock(name="pw-dump")
        self.pw_dump.return_value.stdout = json.dumps(PW_DUMP)
        patches = [mock.patch.object(ac, "ASOUND_DIR", self.asound.name, create=True),
                   mock.patch("subprocess.run", self.pw_dump)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(self.asound.cleanup)

    def device(self, procs):
        with mock.patch.object(ac.psutil, "process_iter", return_value=procs):
            return ac.get_jack_audio_device()

    def test_jack2_reads_jackd_hw_argument(self):
        self.assertEqual(self.device(OTHERS + [JACKD]), "M2")
        self.pw_dump.assert_not_called()

    def test_jack2_dummy(self):
        dummy = proc("jackd", ["jackd", "-d", "alsa", "-d", "hw:Dummy"])
        self.assertEqual(self.device([dummy]), "Dummy")

    def test_jack2_without_hw_argument_is_empty_and_never_asks_pipewire(self):
        self.assertEqual(self.device([proc("jackd", ["jackd", "-d", "dummy", "-r", "48000"])]), "")
        self.pw_dump.assert_not_called()

    def test_pipewire_reads_the_card_of_the_default_sink(self):
        self.assertEqual(self.device(OTHERS), "M2")

    def test_pipewire_without_default_takes_the_first_alsa_sink(self):
        self.pw_dump.return_value.stdout = json.dumps(PW_DUMP[1:])
        self.assertEqual(self.device(OTHERS), "Dummy")

    def test_no_server_found_is_empty(self):
        self.pw_dump.side_effect = FileNotFoundError("pw-dump")
        self.assertEqual(self.device(OTHERS), "")

    def test_pipewire_without_alsa_sink_is_empty(self):
        self.pw_dump.return_value.stdout = json.dumps([PW_DUMP[0]])
        self.assertEqual(self.device(OTHERS), "")


if __name__ == "__main__":
    unittest.main()
