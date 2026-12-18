# -*- coding: utf-8 -*-
#
# Where plugin-hostd runs the chains' plugins, read as the daemon's records (docs/chain-placement-view.md): the map
# groups the chains per worker, marks planned != running, keeps a place it does not know raw, ignores a short record,
# and is hidden (never an error) with no plugin-hostd. Pure: the reader is handed an `ask`, no socket is opened.
#
# Copyright (C) 2026 Pau Aliagas <linuxnow@gmail.com>
# SPDX-License-Identifier: GPL-2.0-or-later

import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import test_engine_plugin_hostd  # noqa: E402,F401  (the suite's bootstrap: zyngine importable)
from zyngine import zynthian_plugin_hostd_placement as placement  # noqa: E402
from zyngine import zynthian_plugin_hostd_grouping as grouping  # noqa: E402

PACK = "w400:4513:clap:up:1:qualified:pack:1:1000,1001,2000,2001"
CHAIN = "w103:4514:lv2:up:1:qualified:chain:3:1002,1003"
OWN = "w1004:4515:clap:up:1:qualified:own:1004"
POOL = "w500:4516:lv2:up:1:fx:pool:fx:1005"


def asking(answers):
    """An `ask` over fixed replies by (verb, args); a verb not named is refused (None), as a daemon that does not know it."""
    return lambda verb, *args: answers.get((verb, *args))


class test_records(unittest.TestCase):

    def test_a_worker_record_keeps_the_place_word_and_its_key_as_the_daemon_wrote_them(self):
        pack, chain, own, pool = map(placement.parse_worker, (PACK, CHAIN, OWN, POOL))
        self.assertEqual((pack.place, pack.key, pack.members), ("pack", "1", [1000, 1001, 2000, 2001]))
        self.assertEqual((chain.place, chain.key, chain.pid), ("chain", "3", 4514))
        self.assertEqual((own.place, own.key, own.members), ("own", None, [1004]))
        self.assertEqual((pool.place, pool.key), ("pool", "fx"))
        self.assertEqual([placement.place_key(w) for w in (pack, chain, own, pool)], ["pack 1", "chain", "own", "pool fx"])

    def test_a_place_this_code_does_not_know_is_shown_as_the_word_it_is(self):
        w = placement.parse_worker("w9:1:clap:up:1:-:ring:7:1000")
        self.assertEqual((w.place, w.key), ("ring", "7"))
        self.assertEqual(placement.place_key(w), "ring 7")

    def test_a_record_of_fewer_fields_is_ignored(self):
        self.assertIsNone(placement.parse_worker("w1:4309:clap:up:own:1000"))
        self.assertEqual(placement.parse_workers(["w1:4309:clap:up:own:1000", OWN]), [placement.parse_worker(OWN)])

    def test_the_host_wide_plan_reads_planned_and_running_per_chain(self):
        plans = placement.parse_host_plan(["3:1002,1003:1002,1003", "5:2000,2001;2002:2000;2001;2002", "bad", "x:1:1"])
        self.assertEqual(plans, {3: (((1002, 1003),), ((1002, 1003),)),
                                 5: (((2000, 2001), (2002,)), ((2000,), (2001,), (2002,)))})

    def test_a_rack_reads_each_members_request_against_its_placement(self):
        self.assertEqual(placement.parse_rack(["auto", "1000/chain/chain,1001/-/pack"]),
                         ("auto", [(1000, "chain", "chain"), (1001, None, "pack")]))
        self.assertIsNone(placement.parse_rack(["auto", "1000/chain"]))
        self.assertIsNone(placement.parse_rack([]))

    def test_the_four_events_are_read_with_or_without_a_sequence_number(self):
        self.assertEqual(placement.parse_event("worker_died w1 12 signal:11 1000,1001"),
                         ("worker_died", ["w1", "12", "signal:11", "1000,1001"]))
        self.assertEqual(placement.parse_event("#42 instance_quarantined 1000 w1"), ("instance_quarantined", ["1000", "w1"]))
        for line in ("output_set 1000 gain 0.5", "worker_backoff w1 100", "", "#7"):
            self.assertIsNone(placement.parse_event(line), line)


class test_map(unittest.TestCase):

    answers = {("worker_list",): [PACK, CHAIN, OWN],
               ("plan_get",): ["3:1002,1003:1002,1003", "5:2000,2001:2000;2001"]}

    def read(self, **kw):
        return placement.placement_map().read(asking({**self.answers, **kw}))

    def test_a_chain_is_marked_only_where_the_plan_is_not_what_runs(self):
        m = self.read()
        self.assertFalse(m.differs(3))
        self.assertTrue(m.differs(5))
        self.assertFalse(m.differs(99), "a chain with no record has nothing to say")

    def test_the_chains_that_share_a_worker_are_the_workers_that_name_more_than_one(self):
        m = self.read()
        owner = {1000: 1, 1001: 1, 2000: 5, 2001: 5, 1002: 3, 1003: 3, 1004: 4}.get
        self.assertEqual(m.sharing(owner), {"w400": [1, 5]}, "pack 1 runs chains 1 and 5; chain 3's own worker is no one else's")
        self.assertEqual(m.sharing(lambda i: None if i >= 2000 else owner(i)), {}, "an instance this UI does not own is no chain")

    def test_a_daemon_with_no_host_wide_plan_get_gives_workers_alone_and_no_mark(self):
        m = placement.placement_map().read(asking({("worker_list",): [PACK]}))
        self.assertIsNone(m.plans)
        self.assertTrue(m.shown())
        self.assertFalse(m.differs(5), "no ≠ is made from a plan the daemon cannot give")
        self.assertEqual(len(m.workers), 1)

    def test_no_daemon_or_mod_host_is_an_empty_map_and_not_shown(self):
        m = placement.placement_map().read(asking({}))
        self.assertEqual((m.workers, m.plans, m.available, m.shown()), ([], None, False, False))
        self.assertFalse(self.read().shown(places=False), "a daemon with no place offers nothing")

    def test_an_invalidated_map_is_stale_until_it_is_read(self):
        m = self.read()
        self.assertFalse(m.stale)
        m.invalidate()
        self.assertTrue(m.stale)
        m.read(asking(self.answers))
        self.assertFalse(m.stale)
        self.assertEqual(m.reads, 2)

    def test_a_chains_reasons_are_the_daemons_words_and_their_text_the_daemons_sentence(self):
        detail = placement.chain_detail(
            asking({("plan_get", 3): ["1002,1003", "1002:grouped,1003:grouped", "-,-"], ("rack_get", 3): ["auto", "1002/chain/chain,1003/-/chain"]}),
            lambda reply: {"reasons": [{"instance": int(i.split(":")[0]), "reason": i.split(":")[1]} for i in reply[1].split(",")]}, 3)
        self.assertEqual(detail["reasons"], {1002: "grouped", 1003: "grouped"})
        self.assertEqual(detail["rack"], ("auto", [(1002, "chain", "chain"), (1003, None, "chain")]))
        self.assertTrue(grouping.text("grouped"), "the sentence is the daemon's, from the contract directory")

    def test_a_chain_the_daemon_refuses_leaves_its_parts_empty(self):
        self.assertEqual(placement.chain_detail(asking({}), lambda r: {"reasons": []}, 9), {"reasons": {}, "rack": None})


if __name__ == "__main__":
    unittest.main()
