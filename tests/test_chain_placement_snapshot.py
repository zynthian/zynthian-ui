# -*- coding: utf-8 -*-
#
# A chain in its own process rides the snapshot as its members' requests (docs/chain-placement-view.md, slice 4): saved
# through the engine's extended config, restored before the add, the request sent once the plan made the rack. A
# plugin added later to such a chain inherits the request, derived from the members at the add. The chain, its
# processors and the engine are the real ones; the daemon is the fake.
#
# Copyright (C) 2026 Pau Aliagas <linuxnow@gmail.com>
# SPDX-License-Identifier: GPL-2.0-or-later

import os
import sys
import json

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]

import test_engine_plugin_hostd as phtest  # noqa: E402
import test_chain_placement_view as view  # noqa: E402
from test_engine_plugin_hostd import ph  # noqa: E402

AMP, NOPIN = "PH/Amp", "PH/NoPin"


class test_snapshot(view.placement_daemon, phtest.plugin_hostd_case):

    def own_process(self, chain):
        return ph.set_chain_process(chain, True)

    def saved(self, chain):
        return [json.loads(json.dumps(p.engine.get_extended_config())) for slot in chain.audio_slots for p in slot
                if isinstance(p.engine, ph.zynthian_engine_plugin_hostd)]

    def setUp(self):
        super().setUp()
        self.fake = self.serve()
        self.fake.verb_state_save = lambda directory: "resp -902"

    def test_a_chain_in_its_own_process_is_saved_as_its_members_requests_and_restored_with_them(self):
        chain = self.chain(1)
        self.add(chain, AMP), self.add(chain, AMP)
        self.own_process(chain)
        saved = self.saved(chain)
        self.assertEqual([x["place"] for x in saved], ["chain", "chain"])
        fresh = self.chain(2)  # a fresh chain of the same snapshot, against the same daemon
        a, b = (self.add(fresh, AMP, xconfig=x) for x in saved)
        self.assertEqual((a.engine.place_request, b.engine.place_request), ("chain", "chain"))
        ids = (a.engine.instance, b.engine.instance)
        plan = self.fake.lines.index(f"plan 2 {ids[0]} {ids[1]}")
        self.assertEqual([line for line in self.fake.lines[plan:] if line.startswith("place ")],
                         [f"place {ids[0]} chain", f"place {ids[1]} chain"], "sent after the plan made the rack, in signal order")
        self.assertEqual(ph.chain_process(fresh)[0], "chain")

    def test_a_plugin_added_later_inherits_chain_from_the_members(self):
        chain = self.chain()
        self.add(chain, AMP), self.add(chain, AMP)
        self.own_process(chain)
        c = self.add(chain, AMP)
        self.assertEqual(c.engine.place_request, "chain", "derived from the other members at the add")
        self.assertIn("add urn:test:amp 1002 place=auto", self.fake.lines, "the daemon refuses chain outside a rack: the add is auto")
        plan = max(i for i, line in enumerate(self.fake.lines) if line.startswith("plan 1 "))
        self.assertIn("place 1002 chain", self.fake.lines[plan:], "and the request follows the plan")
        self.assertEqual(self.fake.placed[1002], "chain")

    def test_it_is_derived_not_stored_and_not_inherited_from_a_mixed_chain(self):
        chain = self.chain()
        a, b = self.add(chain, AMP), self.add(chain, AMP)
        a.engine.place("chain")
        c = self.add(chain, AMP)
        self.assertIsNone(c.engine.place_request, "one member is not every member")
        self.assertIsNone(self.add(self.chain(3), AMP).engine.place_request, "a chain of one asks nothing of its first member")

    def test_a_restored_member_left_auto_stays_auto(self):
        chain = self.chain()
        self.add(chain, AMP), self.add(chain, AMP)
        self.own_process(chain)
        c = self.add(chain, AMP, xconfig={"plugin": "urn:test:amp"})  # a snapshot's member, its own choice is auto
        self.assertIsNone(c.engine.place_request)

    def test_a_member_that_may_not_share_does_not_stop_the_others_being_inherited_from(self):
        fake = self.serve.__self__ if False else self.fake
        fake.verdicts["urn:test:nopin"] = "isolated"
        chain = self.chain()
        self.add(chain, AMP), self.add(chain, AMP), self.add(chain, NOPIN)
        self.own_process(chain)
        d = self.add(chain, AMP)
        self.assertEqual(d.engine.place_request, "chain", "the isolated one is alone, whatever it asked")

    def test_nothing_is_inherited_without_place(self):
        self.fake.stop()
        fake = self.serve(placement=False)
        chain = self.chain()
        self.add(chain, AMP), self.add(chain, AMP)
        self.assertIsNone(self.add(chain, AMP).engine.place_request)
        self.assertFalse([line for line in fake.lines if "place=" in line])
