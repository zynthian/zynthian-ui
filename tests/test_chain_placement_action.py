# -*- coding: utf-8 -*-
#
# The one action of the Placement screen (docs/chain-placement-view.md, slice 4): `Run in its own process` sends
# `place <i> chain` to every plugin-hostd member of the chain in signal order after ONE confirmation that carries the
# engine's warning, and checked again sends `place <i> auto`. A member the qualification keeps alone (-546) is not a
# failure of the action. The mark is derived from the members' requests, never stored. The chain, its processors and the
# engine are the real ones; the daemon is the fake; the screen's base class is a stand-in.
#
# Copyright (C) 2026 Pau Aliagas <linuxnow@gmail.com>
# SPDX-License-Identifier: GPL-2.0-or-later

import os
import sys
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]

import test_engine_plugin_hostd as phtest  # noqa: E402
import test_chain_placement_view as view  # noqa: E402
from test_engine_plugin_hostd import ph  # noqa: E402

AMP, NOPIN = "PH/Amp", "PH/NoPin"
OWN, MARK_OFF, MARK_ON = "Run in its own process", chr(0x2610), chr(0x2612)


class action_case(view.view_case):

    def rows(self, screen):
        screen.fill_list()
        return [r[2] for r in screen.filled]

    def two(self, **kw):
        fake = self.serve(**kw)
        chain = self.chain()
        fake.verb_state_save = lambda directory: "resp -902"
        return fake, chain, self.add(chain, AMP), self.add(chain, AMP)

    def places(self, fake):
        return [line for line in fake.lines if line.startswith("place ") and not line.startswith("place 9990")]


class test_the_action(action_case):

    def test_it_is_offered_under_placement_and_nowhere_else(self):
        _, chain, _, _ = self.two()
        rows = self.rows(self.screen(chain))
        self.assertEqual(rows[-2:], ["> PLACEMENT", f"{MARK_OFF} {OWN}"])
        self.assertEqual(rows.count(f"{MARK_OFF} {OWN}"), 1)

    def test_a_chain_with_no_plugin_hostd_member_has_no_row(self):
        self.serve()
        rows = self.rows(self.screen(self.chain()))
        self.assertEqual(rows, ["No plugin-hostd workers for this chain"])
        self.assertIsNone(ph.chain_process(self.chain(7)))

    def test_a_daemon_without_place_offers_nothing(self):
        self.serve(placement=False)
        chain = self.chain()
        self.add(chain, AMP), self.add(chain, AMP)
        self.assertNotIn("> PLACEMENT", self.rows(self.screen(chain)))

    def test_one_confirm_with_the_engines_warning_then_place_chain_to_every_member_in_signal_order(self):
        fake, chain, a, b = self.two()
        screen = self.screen(chain)
        self.rows(screen)
        before = len(self.places(fake))
        screen.select_action(len(screen.filled) - 1, "S")
        screen.list_data[-1][0](screen.list_data[-1][1])
        screen.zyngui.show_confirm.assert_called_once_with(a.engine.place_warning(), screen.own_process_confirmed, True)
        self.assertEqual(len(self.places(fake)), before, "nothing is moved before the confirmation")
        screen.own_process_confirmed(True)
        self.assertEqual(self.places(fake)[before:], ["place 1000 chain", "place 1001 chain"])
        self.assertEqual((a.engine.place_request, b.engine.place_request), ("chain", "chain"))
        screen.zyngui.show_info.assert_called_once_with("Chain in its own process")
        self.assertEqual(self.rows(screen)[-1], f"{MARK_ON} {OWN}")

    def test_checked_again_sends_auto_to_every_member_and_the_planner_decides_again(self):
        fake, chain, a, b = self.two()
        screen = self.screen(chain)
        screen.own_process_confirmed(True)
        self.assertEqual(self.rows(screen)[-1], f"{MARK_ON} {OWN}")
        before = len(self.places(fake))
        screen.list_data[-1][0](screen.list_data[-1][1])
        screen.zyngui.show_confirm.assert_called_with(a.engine.place_warning(), screen.own_process_confirmed, False)
        screen.own_process_confirmed(False)
        self.assertEqual(self.places(fake)[before:], ["place 1000 auto", "place 1001 auto"])
        self.assertEqual((a.engine.place_request, b.engine.place_request), (None, None))
        self.assertEqual(self.rows(screen)[-1], f"{MARK_OFF} {OWN}")

    def test_a_member_the_qualification_keeps_alone_is_no_failure_of_the_action(self):
        fake, chain, a, b = self.two(verdicts={"urn:test:nopin": "isolated"})
        c = self.add(chain, NOPIN)
        screen = self.screen(chain)
        screen.own_process_confirmed(True)
        self.assertEqual(self.places(fake)[-3:], ["place 1000 chain", "place 1001 chain", "place 1002 chain"], "every member answered")
        self.assertEqual((a.engine.place_request, b.engine.place_request, c.engine.place_request), ("chain", "chain", None))
        self.assertEqual(fake.placed[1002], "own", "the daemon kept it alone")
        said = screen.zyngui.show_info.call_args[0][0]
        self.assertEqual(said, f"Chain in its own process; {c.get_name()} stays alone (needs isolation)")
        self.assertEqual(self.rows(screen)[-1], f"{MARK_ON} {OWN}", "the mark counts the members that may share")
        self.assertIn("needs-isolation", c.engine.place_refusal)

    def test_the_mark_is_derived_from_the_members_requests_and_mixed_members_are_said(self):
        fake, chain, a, b = self.two()
        c = self.add(chain, AMP)
        screen = self.screen(chain)
        self.assertEqual(self.rows(screen)[-1], f"{MARK_OFF} {OWN}")
        self.assertIsNone(a.engine.place("own"))
        self.assertIsNone(b.engine.place("chain"))
        rows = self.rows(screen)
        self.assertEqual(rows[-3:], ["> PLACEMENT", "members placed one by one", f"{MARK_OFF} {OWN}"])
        self.assertEqual(ph.chain_process(chain)[0], "mixed")
        before = len(self.places(fake))
        screen.own_process_confirmed(True)
        sent = self.places(fake)[before:]
        self.assertLess(sent.index("place 1000 auto"), sent.index("place 1000 chain"),
                        "the member put alone rejoins the plan first: chain needs its rack")
        chain_lines = [line for line in sent if line.endswith(" chain")]
        self.assertEqual(chain_lines[-3:], ["place 1000 chain", "place 1001 chain", "place 1002 chain"], "then every member, in signal order")
        self.assertEqual([x.engine.place_request for x in (a, b, c)], ["chain"] * 3, "taken, it places them all")
        self.assertEqual(self.rows(screen)[-1], f"{MARK_ON} {OWN}")
        self.assertEqual(ph.chain_process(chain)[0], "chain")
        self.assertIsNone(b.engine.place("auto"))
        self.assertEqual(ph.chain_process(chain)[0], "mixed", "no stored flag: one member back to auto is a mix")

    def test_a_refusal_that_is_not_isolation_is_told_by_name(self):
        fake, chain, a, b = self.two()
        fake.verb_place = lambda instance, mode: "resp -3" if instance == "1001" else type(fake).verb_place(fake, instance, mode)
        screen = self.screen(chain)
        screen.own_process_confirmed(True)
        said = screen.zyngui.show_info.call_args[0][0]
        self.assertTrue(said.startswith("Chain in its own process\n" + b.get_name() + ":"), said)


if __name__ == "__main__":
    phtest.unittest.main()
