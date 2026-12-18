# -*- coding: utf-8 -*-
#
# "Run isolated" (L12 of docs/ph-coverage.md): a plugin plugin-hostd refused is added only by the person's one override
# on its row, in a worker of its own, never by itself; the choice rides the snapshot with the chain, so a saved and
# loaded chain still runs it alone. The engine, the chain and the processor are the real ones; the daemon is the fake;
# the row is the real engine screen with its stand-ins.
#
# Copyright (C) 2026 Pau Aliagas <linuxnow@gmail.com>
# SPDX-License-Identifier: GPL-2.0-or-later

import json
import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]

import test_engine_menu as menu  # noqa: E402  the engine screen with its stand-ins
import test_engine_plugin_hostd as engine_tests  # noqa: E402  the engine and its fake daemon
from test_engine_plugin_hostd import ph, add_line  # noqa: E402
from fake_plugin_hostd import fake_plugin_hostd  # noqa: E402

AMP = "PH/Amp"
URI = "urn:test:amp"
ISOLATED = {"plugin": URI, "isolated": True}


class run_isolated_engine(engine_tests.plugin_hostd_case):

    qualify = engine_tests.test_below_bar.qualify

    def setUp(self):
        super().setUp()
        self.qualify("refused")
        patcher = mock.patch.object(fake_plugin_hostd, "REFUSED", {URI})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.fake = self.serve()

    def pins(self):
        return [l for l in self.fake.lines if l.split()[0] in ("pin_accept", "pin_clear", "pin_reload", "add")]

    def test_a_refused_plugin_is_never_added_by_itself_and_its_add_says_why(self):
        with self.assertRaises(ph.plugin_hostd_error) as refused:
            self.add(self.chain(), AMP)
        self.assertEqual(refused.exception.code, -516)
        self.assertNotIn("pin_accept", [l.split()[0] for l in self.fake.lines], "no choice was made: nothing is accepted")

    def test_a_choice_the_daemon_kept_from_an_earlier_time_is_not_a_choice(self):
        self.fake.accepted = {URI}
        with self.assertRaises(ph.plugin_hostd_error):
            self.add(self.chain(), AMP)
        self.assertEqual(self.pins()[:2], [f"pin_clear {URI}", "pin_reload"])

    def test_run_isolated_accepts_the_pin_and_adds_it_in_a_worker_of_its_own(self):
        proc = self.add(self.chain(), AMP, xconfig=ISOLATED)
        self.assertEqual(self.pins(), [f"pin_accept {URI}", add_line(URI, 1000, "own")])
        self.assertIsNone(ph.member_of(proc, URI), "it joins no run")
        self.assertTrue(proc.engine.run_isolated)

    def test_qualified_only_still_says_no_to_a_refused_plugin_whatever_the_snapshot_holds(self):
        with mock.patch.dict(os.environ, {"ZYNTHIAN_PLUGIN_BAR": "qualified-only"}):
            with self.assertRaises(ph.plugin_hostd_error):
                self.add(self.chain(), AMP, xconfig=ISOLATED)
        self.assertNotIn("pin_accept", [l.split()[0] for l in self.fake.lines])

    def test_the_choice_is_saved_with_the_chain_and_a_loaded_chain_is_still_isolated(self):
        chain = self.chain(1)
        saved_proc = self.add(chain, AMP, xconfig=ISOLATED)
        saved = json.loads(json.dumps(saved_proc.engine.get_extended_config()))
        self.assertIs(saved["isolated"], True)
        self.assertEqual(saved["plugin"], URI)
        self.remove(chain, saved_proc)
        self.fake.lines.clear()
        self.fake.accepted = set()  # the daemon forgot the choice: only the snapshot remembers it
        loaded = self.add(self.chain(2), AMP, xconfig=saved)
        self.assertTrue(loaded.engine.run_isolated)
        self.assertEqual(self.pins(), [f"pin_accept {URI}", add_line(URI, loaded.engine.instance, "own")])
        self.assertEqual(self.fake.placed[loaded.engine.instance], "own", "the daemon runs it alone")
        self.assertTrue(json.loads(json.dumps(loaded.engine.get_extended_config()))["isolated"], "and it saves again")

    def test_a_held_instance_the_check_refused_is_not_accepted_without_the_choice(self):
        self.fake.REFUSED = set()
        self.fake.UNQUALIFIED = {URI}  # the daemon takes the add and holds it bypassed, in no worker
        # the key is on a client only when a worker holds the instance, as the daemon's workers do (a protocol that
        # declares the key: the harness's default is one before 0.5.5, which declares none)
        sys.modules["zynautoconnect"].hosted_key.return_value = "http://openmixer.org/ns/plugin-hostd#instance"
        sys.modules["zynautoconnect"].hosted_client.side_effect = \
            lambda instance: None if instance in self.fake.bypassed or instance not in self.fake.instances else f"effect_{instance}"
        real_add = self.fake.verb_add

        def add_then_refused(*args):
            reply = real_add(*args)
            self.fake.verdict(URI, refused=True)  # its check refused it
            return reply
        self.fake.verb_add = add_then_refused
        with self.assertRaises(ph.plugin_hostd_error) as e:
            self.add(self.chain(), AMP)
        self.assertEqual(e.exception.code, ph.BAR_REFUSED)
        self.assertNotIn("pin_accept", [l.split()[0] for l in self.fake.lines])

    def test_a_plugin_nobody_overrode_saves_no_flag(self):
        self.fake.REFUSED = set()
        proc = self.add(self.chain(), AMP)
        self.assertNotIn("isolated", proc.engine.get_extended_config() or {})


class run_isolated_row(unittest.TestCase):
    """The refused row asks first, with the reason and the one override; nothing else asks."""

    def setUp(self):
        menu.engine_menu.setUp(self)  # the real engine screen with its stand-ins, not a second run of its tests
        self.screen.chain_manager.engine_info = self.engines
        self.screen.zyngui.modify_chain_status = {"type": "Audio Effect", "midi_thru": False}
        self.screen.bar = "load-all"
        self.screen.list_data = [("PH/Pending", 0, "", ""), ("PH/Refused", 1, "", "")]

    def test_the_refused_row_asks_with_its_reason_before_anything_is_added(self):
        self.screen.select_action(1)
        self.screen.zyngui.show_confirm.assert_called_once()
        text, callback, params = self.screen.zyngui.show_confirm.call_args.args
        self.assertIn("Refused Amp", text, "the display name")
        self.assertNotIn("urn:", text, "never the URI")
        self.assertIn("Run isolated", text)
        self.assertIn("worker of its own", text)
        self.assertNotIn("engine", self.screen.zyngui.modify_chain_status, "asked, not chosen")
        self.screen.zyngui.modify_chain.assert_not_called()

    def test_run_isolated_adds_it_with_the_choice_in_its_config(self):
        self.screen.select_action(1)
        _, callback, params = self.screen.zyngui.show_confirm.call_args.args
        callback(params)
        status = self.screen.zyngui.modify_chain_status
        self.assertEqual(status["engine"], "PH/Refused")
        self.assertEqual(status["engine_config"], {"plugin": "urn:q:refused", "isolated": True})
        self.screen.zyngui.modify_chain.assert_called_once()

    def test_a_plugin_that_is_not_refused_is_added_without_a_question(self):
        self.screen.select_action(0)
        self.screen.zyngui.show_confirm.assert_not_called()
        self.assertEqual(self.screen.zyngui.modify_chain_status["engine"], "PH/Pending")
        self.assertNotIn("engine_config", self.screen.zyngui.modify_chain_status)

    def test_there_is_no_mod_host_or_jalv_choice_on_the_row(self):
        self.screen.select_action(1)
        text = self.screen.zyngui.show_confirm.call_args.args[0].lower()
        self.assertNotIn("mod-host", text)
        self.assertNotIn("jalv", text)


if __name__ == "__main__":
    unittest.main()
