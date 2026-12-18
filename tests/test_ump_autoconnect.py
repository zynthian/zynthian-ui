# -*- coding: utf-8 -*-
#
# The autoconnect's half of MIDI 2.0 on a plugin-hostd plugin (zynautoconnect/ump_input.py is its logic, this is the
# module that calls it): the devices a chain listens to are subscribed to the sequencer port its plugin reads, and
# are taken back when the chain stops listening; with no plugin that reads MIDI 2.0 nothing runs at all, not even
# aconnect. The real autoconnect module, with the chain manager, the devices, the zyncore and the commands stood in.
#
# Copyright (C) 2026 Pau Aliagas <linuxnow@gmail.com>
# SPDX-License-Identifier: GPL-2.0-or-later

import inspect
import importlib
import types
import unittest
from unittest import mock

za = importlib.import_module("zynautoconnect.zynthian_autoconnect")

LISTING = """client 14: 'Midi Through' [type=kernel]
    0 'Midi Through Port-0'
client 20: 'Mbox 2' [type=kernel,card=2]
    0 'Mbox 2 MIDI 1   '
client 130: 'omx-clap-host' [type=user,pid=4300]
    0 'effect_1000     '
"""


def processor(seq):
    return types.SimpleNamespace(engine=types.SimpleNamespace(note_input_seq=lambda: seq))


def chain(zmop, *procs):
    return types.SimpleNamespace(zmop_index=zmop, get_processors=lambda type=None, slot=None: list(procs))


class test_devices_on_the_sequencer(unittest.TestCase):

    def setUp(self):
        self.ran = []
        self.listing = LISTING
        self.routes = {}  # (zmop, device index) -> bool, the chain's "listens to this device"
        self.devices = [None, types.SimpleNamespace(name="Midi-Bridge:Mbox 2 MIDI 1 (capture)"),
                        types.SimpleNamespace(name="zynseq:output")]
        self.lib = mock.Mock()
        self.lib.zmop_get_route_from.side_effect = lambda zmop, idev: self.routes.get((zmop, idev), False)
        for target, value in (("devices_in", self.devices), ("lib_zyncore", self.lib), ("ump_made", set()),
                              ("ump_unplaced", set()), ("run_aconnect", self.aconnect)):
            patcher = mock.patch.object(za, target, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def aconnect(self, cmd):
        self.ran.append(cmd)
        return (0, self.listing) if cmd == ["aconnect", "-l"] else (0, "")

    def manager(self, *chains):
        patcher = mock.patch.object(za, "chain_manager", types.SimpleNamespace(
            chains={i: c for i, c in enumerate(chains)}))
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_a_device_the_chain_listens_to_is_subscribed_to_its_plugin(self):
        self.manager(chain(3, processor("130:0")))
        self.routes = {(3, 1): True, (3, 2): True}
        za.ump_autoconnect()
        self.assertIn(["aconnect", "20:0", "130:0"], self.ran)
        self.assertEqual([c for c in self.ran if c[0] == "aconnect" and c[1] != "-l"], [["aconnect", "20:0", "130:0"]],
                         "the sequencer pseudo-port zynseq:output is no device of the sequencer")

    def test_a_device_the_chain_does_not_listen_to_is_not_subscribed(self):
        self.manager(chain(3, processor("130:0")))
        za.ump_autoconnect()
        self.assertEqual(self.ran, [["aconnect", "-l"]])

    def test_a_second_pass_makes_nothing_twice_and_a_dropped_device_is_taken_back(self):
        self.manager(chain(3, processor("130:0")))
        self.routes = {(3, 1): True}
        za.ump_autoconnect()
        self.ran.clear()
        za.ump_autoconnect()
        self.assertEqual(self.ran, [["aconnect", "-l"]])
        self.routes = {}
        za.ump_autoconnect()
        self.assertIn(["aconnect", "-d", "20:0", "130:0"], self.ran)

    def test_with_no_plugin_that_reads_midi2_nothing_runs(self):
        self.manager(chain(3, processor(None)))
        self.routes = {(3, 1): True}
        za.ump_autoconnect()
        self.assertEqual(self.ran, [], "not even aconnect -l: a Zynthian that does not turn it on pays nothing")

    def test_a_refused_subscription_is_tried_again_at_the_next_pass(self):
        self.manager(chain(3, processor("130:0")))
        self.routes = {(3, 1): True}
        refuse = [True]

        def run(cmd):
            self.ran.append(cmd)
            if cmd == ["aconnect", "-l"]:
                return 0, LISTING
            return (1, "No such port") if refuse[0] else (0, "")
        with mock.patch.object(za, "run_aconnect", run):
            za.ump_autoconnect()
            refuse[0] = False
            self.ran.clear()
            za.ump_autoconnect()
        self.assertIn(["aconnect", "20:0", "130:0"], self.ran)


class test_the_cycle_calls_it(unittest.TestCase):
    """Unit-tested but never called is not shipped: the MIDI autoconnect pass drops the JACK routes of a plugin that reads
    MIDI 2.0 before it connects anything, and subscribes the devices after."""

    def test_the_pass_drops_the_routes_before_it_connects_and_subscribes_after(self):
        source = inspect.getsource(za._midi_autoconnect)
        drop = source.index("ump_input.drop_jack_routes(")
        connect = source.index("# Connect and disconnect routes")
        subscribe = source.index("ump_autoconnect()")
        self.assertLess(drop, connect)
        self.assertLess(connect, subscribe)


class test_a_plugin_reads_midi2(unittest.TestCase):

    def test_it_is_what_the_engine_says(self):
        self.assertTrue(za.reads_ump(processor("130:0")))
        self.assertFalse(za.reads_ump(processor(None)))

    def test_an_engine_with_no_such_question_is_no(self):
        self.assertFalse(za.reads_ump(types.SimpleNamespace(engine=types.SimpleNamespace())))


if __name__ == "__main__":
    unittest.main()
