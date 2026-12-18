# -*- coding: utf-8 -*-
#
# The engine follows plugin-hostd by its feedback events, not by asking every two seconds (docs/chain-placement-view.md):
# a worker_died, worker_respawned, instance_restored or instance_quarantined makes the placement stale, tells the screens
# through zynsigman and runs follow_daemon once; with the feedback port taken nothing is asked in between, and only a
# daemon with no feedback port is polled as before. The chain, its processors and the engine are the real ones; the
# daemon, and the events it writes on its feedback port, are the fake.
#
# Copyright (C) 2026 Pau Aliagas <linuxnow@gmail.com>
# SPDX-License-Identifier: GPL-2.0-or-later

import os
import sys
import time
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import test_engine_plugin_hostd as phtest  # noqa: E402
import test_chain_placement_view as view  # noqa: E402
from test_engine_plugin_hostd import ph, wait_for  # noqa: E402
from zyngine.zynthian_signal_manager import zynsigman  # noqa: E402

CLAP = "PH/clap:/usr/lib/clap/lsp-plugins.clap#in.lsp-plug.limiter_mono"


class events_case(view.placement_daemon, phtest.plugin_hostd_case):

    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(ph, "WATCH_S", 0.05)  # a poll, where there is one, runs many times in a second
        patcher.start()
        self.addCleanup(patcher.stop)

    def grouped(self, **kw):
        """A daemon, and a chain of two plugins it groups: the watch has something to follow."""
        fake = self.serve(**kw)
        chain = self.chain()
        a, b = self.add(chain, CLAP), self.add(chain, CLAP)
        self.assertTrue(ph.daemon.runs, "the chain was declared, so the daemon is followed")
        return fake, chain, (a, b)

    def asked(self, fake):
        return len([line for line in fake.lines if line.startswith("plan_get")])


class test_events(events_case):

    def test_a_worker_died_makes_the_placement_stale_and_follows_the_daemon_once(self):
        fake, _, _ = self.grouped(feedback=True)
        wait_for(lambda: fake.feedback is not None, "the feedback port taken")
        ph.read_placement()
        self.assertFalse(ph.daemon.placement.stale)
        with mock.patch.object(ph, "follow_daemon") as follow:
            fake.emit("worker_died w100 4242 signal:11 1000,1001")
            wait_for(lambda: follow.call_count, "follow_daemon")
            time.sleep(0.3)
            self.assertEqual(follow.call_count, 1, "one event, one follow")
        self.assertTrue(ph.daemon.placement.stale, "the next reader asks the daemon again")

    def test_each_of_the_four_events_does_it_and_an_unrelated_line_does_not(self):
        fake, _, _ = self.grouped(feedback=True)
        wait_for(lambda: fake.feedback is not None, "the feedback port taken")
        for line in ("worker_died w1 1 exit:1 1000", "worker_respawned w1 2 1 20", "instance_restored 1000 w1",
                     "instance_quarantined 1000 w1", "#9 worker_died w1 1 exit:1 -"):
            ph.read_placement(force=True)
            reads = ph.daemon.placement.reads
            fake.emit(line)
            wait_for(lambda: ph.daemon.placement.stale, line)
            self.assertEqual(ph.daemon.placement.reads, reads, "an event asks the daemon nothing: the reader does")
        ph.read_placement(force=True)
        fake.emit("worker_backoff w1 100")
        fake.emit("output_set 1000 gain 0.5")
        fake.emit("worker_died w1 1 exit:1 1000")
        wait_for(lambda: ph.daemon.placement.stale, "the event after the unrelated lines")

    def test_the_screens_are_told_through_zynsigman(self):
        fake, _, _ = self.grouped(feedback=True)
        wait_for(lambda: fake.feedback is not None, "the feedback port taken")
        told = []
        seen = lambda event, fields: told.append((event, fields))  # noqa: E731
        zynsigman.register(zynsigman.S_PLUGIN_HOSTD, zynsigman.SS_PLUGIN_HOSTD_PLACEMENT, seen)
        self.addCleanup(zynsigman.unregister, zynsigman.S_PLUGIN_HOSTD, zynsigman.SS_PLUGIN_HOSTD_PLACEMENT, seen)
        fake.quarantine(1001)
        wait_for(lambda: len(told) == 4, "the four events of a crash")
        self.assertEqual([e for e, _ in told], ["worker_died", "instance_quarantined", "worker_respawned", "instance_restored"],
                         "in the daemon's order")

    def test_a_quarantine_is_followed_into_the_routes_and_seen_in_the_plan(self):
        fake, chain, (a, b) = self.grouped(feedback=True)
        wait_for(lambda: fake.feedback is not None, "the feedback port taken")
        self.assertEqual({a.get_jackname(), b.get_jackname()}, {"effect_1000"}, "one client for the run")
        fake.quarantine(1001)
        wait_for(lambda: b.get_jackname() == "effect_1001", "the quarantined member routed by its own client")
        m = ph.read_placement()
        self.assertTrue(m.differs(1), "the plan still says grouped, the daemon runs the member alone")


class test_no_poll_where_there_are_events(events_case):

    def test_with_the_feedback_port_taken_nothing_is_asked_without_an_event(self):
        fake, _, _ = self.grouped(feedback=True)
        wait_for(lambda: fake.feedback is not None and ph.daemon.client.feedback.live, "the feedback port taken")
        time.sleep(0.2)  # the add's own reads end
        before = self.asked(fake)
        time.sleep(1.0)  # twenty polls of WATCH_S
        self.assertEqual(self.asked(fake), before, "no plan_get without an event")

    def test_without_a_feedback_port_the_daemon_is_polled_as_before(self):
        fake, _, _ = self.grouped()
        self.assertFalse(ph.daemon.client.feedback.live)
        before = self.asked(fake)
        wait_for(lambda: self.asked(fake) >= before + 3, "the poll")

    def test_a_feedback_port_that_closes_puts_the_poll_back(self):
        fake, _, _ = self.grouped(feedback=True)
        wait_for(lambda: fake.feedback is not None and ph.daemon.client.feedback.live, "the feedback port taken")
        before = self.asked(fake)
        fake.feedback.close()
        wait_for(lambda: not ph.daemon.client.feedback.live, "the closed port seen")
        wait_for(lambda: self.asked(fake) >= before + 3, "the poll again")


class test_read_from_the_daemon(events_case):

    def test_the_map_reads_packs_the_host_wide_plan_and_a_rack_from_the_fake(self):
        fake, chain, (a, b) = self.grouped()
        fake.instances.update({2000: "urn:test:amp", 2001: "urn:test:amp"})  # two chains' instances, packed
        fake.packs[1] = [2000, 2001]
        m = ph.read_placement(force=True)
        self.assertTrue(ph.placement_shown())
        self.assertEqual({(w.place, w.key) for w in m.workers}, {("chain", "1.0"), ("pack", "1")})
        self.assertEqual(m.plans, {1: (((1000, 1001),), ((1000, 1001),))})
        self.assertFalse(m.differs(1))
        self.assertEqual(ph.placement.chain_detail(ph.placement_ask, lambda r: {"reasons": []}, 1)["rack"],
                         ("auto", [(1000, "auto", "own"), (1001, "auto", "own")]))

    def test_a_daemon_that_does_not_know_plan_get_with_no_chain_is_read_by_its_workers_alone(self):
        fake, _, _ = self.grouped()
        fake.verb_plan_get = lambda *a: "resp -902"
        m = ph.read_placement(force=True)
        self.assertTrue(m.available)
        self.assertIsNone(m.plans)
        self.assertFalse(m.differs(1))

    def test_mod_host_and_no_daemon_hide_the_feature_and_raise_nothing(self):
        self.serve(mod_host=True)
        self.assertFalse(ph.placement_shown())
        ph.daemon.stop()
        self.assertFalse(ph.placement_shown())

    def test_a_daemon_with_no_place_hides_it_too(self):
        self.serve(placement=False)
        self.assertFalse(ph.placement_shown())


if __name__ == "__main__":
    phtest.unittest.main()
