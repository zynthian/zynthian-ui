# -*- coding: utf-8 -*-
#
# A plugin-hostd plugin that reads MIDI 2.0 (its note_input answers alsa-seq:<client>:<port>) has no JACK midi_in:
# a device is read on that one path only. The autoconnect leaves it no JACK route, whatever ports the graph shows,
# and subscribes the devices the chain listens to on the ALSA sequencer instead. The sequencer's listing is
# `aconnect -l` text; nothing here opens a sequencer.
#
# Copyright (C) 2026 Pau Aliagas <linuxnow@gmail.com>
# SPDX-License-Identifier: GPL-2.0-or-later

import os
import types
import unittest
import importlib.util

HERE = os.path.dirname(os.path.abspath(__file__))
SOURCE = os.path.join(HERE, "..", "zynautoconnect", "ump_input.py")

LISTING = """client 0: 'System' [type=kernel]
    0 'Timer           '
    1 'Announce        '
client 14: 'Midi Through' [type=kernel]
    0 'Midi Through Port-0'
client 20: 'Mbox 2' [type=kernel,card=2]
    0 'Mbox 2 MIDI 1   '
client 128: 'omx-ump-keyboard' [type=user,pid=4242]
    0 'out             '
        Connecting To: 130:0
client 130: 'omx-clap-host' [type=user,pid=4300]
    0 'effect_1000     '
        Connected From: 128:0
"""


def load():
    spec = importlib.util.spec_from_file_location("ump_input", SOURCE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def processor(name, ump, *ports):
    return types.SimpleNamespace(name=name, ump=ump, ports=list(ports))


class test_the_sequencer_address(unittest.TestCase):

    def test_the_answer_of_note_input_is_the_address_aconnect_takes(self):
        m = load()
        self.assertEqual(m.seq_address("alsa-seq:130:0"), "130:0")
        self.assertEqual(m.seq_address("alsa-seq:omx-clap-host:effect_1000\n"), "omx-clap-host:effect_1000")

    def test_midi_in_and_none_are_no_address(self):
        m = load()
        for answer in ("midi_in", "-", "", None, "alsa-seq:", "alsa-seq:130"):
            self.assertIsNone(m.seq_address(answer), answer)


class test_the_listing(unittest.TestCase):

    def test_clients_and_ports_are_read_with_their_numbers_and_names(self):
        m = load()
        ports = m.parse_listing(LISTING)
        self.assertIn((20, "Mbox 2", 0, "Mbox 2 MIDI 1"), ports)
        self.assertIn((130, "omx-clap-host", 0, "effect_1000"), ports)
        self.assertEqual(len(ports), 6, "the connection lines are no ports")


class test_a_jack_port_is_a_sequencer_port(unittest.TestCase):

    def test_a2j_names_carry_the_client_number(self):
        m = load()
        ports = m.parse_listing(LISTING)
        self.assertEqual(m.source_of("a2j:Mbox 2 [20] (capture): Mbox 2 MIDI 1", ports), "20:0")

    def test_midi_bridge_names_are_matched_on_client_and_port_names(self):
        m = load()
        ports = m.parse_listing(LISTING)
        self.assertEqual(m.source_of("Midi-Bridge:omx-ump-keyboardout (capture)", ports), "128:0")
        self.assertEqual(m.source_of("Midi-Bridge:Mbox 2 MIDI 1 (capture)", ports), "20:0")

    def test_a_name_that_matches_nothing_or_two_is_none(self):
        m = load()
        two = LISTING + "client 140: 'omx-ump-keyboard' [type=user]\n    0 'out'\n"
        ports = m.parse_listing(two)
        self.assertIsNone(m.source_of("Midi-Bridge:omx-ump-keyboardout (capture)", ports), "two clients, no guess")
        self.assertIsNone(m.source_of("zynseq:output", ports))
        self.assertIsNone(m.source_of("system:midi_capture_1", ports))


class test_one_path_only(unittest.TestCase):
    """A UMP plugin gets no route from a JACK port, whatever the graph shows of it."""

    def test_the_jack_routes_to_a_ump_plugin_are_dropped_even_when_a_port_is_there(self):
        m = load()
        routes = {"effect_1000:midi_in": {"ZynMidiRouter:ch0_out"}, "effect_1001:midi_in": {"ZynMidiRouter:ch1_out"}}
        procs = [processor("a", True, "effect_1000:midi_in"), processor("b", False, "effect_1001:midi_in")]
        m.drop_jack_routes(routes, procs, lambda p: p.ump, lambda p: p.ports)
        self.assertEqual(routes, {"effect_1000:midi_in": set(), "effect_1001:midi_in": {"ZynMidiRouter:ch1_out"}})

    def test_a_chain_with_no_ump_plugin_is_untouched(self):
        m = load()
        routes = {"effect_7:midi_in": {"ZynMidiRouter:ch0_out"}}
        m.drop_jack_routes(routes, [processor("a", False, "effect_7:midi_in")], lambda p: p.ump, lambda p: p.ports)
        self.assertEqual(routes, {"effect_7:midi_in": {"ZynMidiRouter:ch0_out"}})


class test_the_subscriptions(unittest.TestCase):

    def test_what_is_wanted_and_not_yet_made_is_made_and_what_is_not_wanted_is_taken_back(self):
        m = load()
        made = {("20:0", "130:0"), ("14:0", "130:0")}
        wanted = {("20:0", "130:0"), ("128:0", "130:0")}
        self.assertEqual(m.diff(made, wanted), ({("128:0", "130:0")}, {("14:0", "130:0")}))

    def test_the_plan_names_the_devices_it_could_not_place(self):
        m = load()
        ports = m.parse_listing(LISTING)
        pairs, unplaced = m.plan(["Midi-Bridge:Mbox 2 MIDI 1 (capture)", "zynseq:output"], "130:0", ports)
        self.assertEqual(pairs, {("20:0", "130:0")})
        self.assertEqual(unplaced, ["zynseq:output"])

    def test_the_commands_are_aconnect_and_a_taken_pair_is_no_failure(self):
        m = load()
        ran = []

        def run(cmd):
            ran.append(cmd)
            return 1, "No subscription is found" if "-d" in cmd else "Connection is already subscribed"
        failed = m.apply(({("20:0", "130:0")}, {("14:0", "130:0")}), run)
        self.assertEqual(sorted(ran), [["aconnect", "-d", "14:0", "130:0"], ["aconnect", "20:0", "130:0"]])
        self.assertEqual(failed, [], "already subscribed is what was wanted")

    def test_a_refusal_is_reported(self):
        m = load()
        failed = m.apply(({("20:0", "130:0")}, set()), lambda cmd: (1, "No such port"))
        self.assertEqual(failed, [(("20:0", "130:0"), "No such port")])


if __name__ == "__main__":
    unittest.main()
