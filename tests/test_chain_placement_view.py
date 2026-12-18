# -*- coding: utf-8 -*-
#
# What a chain shows of where plugin-hostd runs it (docs/chain-placement-view.md, slice 2): chain options' Workers row,
# the Placement screen with a row per worker, its reasons on a long press, RSS from /proc always and CPU only while the
# screen is shown. The chain, its processors and the engine are the real ones; the daemon is the fake; the screen's base
# class is a stand-in (as tests/test_processor_options.py has it), its code the real one.
#
# Copyright (C) 2026 Pau Aliagas <linuxnow@gmail.com>
# SPDX-License-Identifier: GPL-2.0-or-later

import os
import sys
import types
import tempfile
import unittest
import importlib.util
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path[:0] = [HERE, ROOT]

import test_engine_plugin_hostd as phtest  # noqa: E402
from test_engine_plugin_hostd import ph  # noqa: E402
from zyngine import zynthian_plugin_hostd_placement as placement  # noqa: E402

AMP = "PH/Amp"
CLAP = "PH/clap:/usr/lib/clap/lsp-plugins.clap#in.lsp-plug.limiter_mono"
V4, V5 = 480, 800  # the kits' widths: the font is the display's fortieth, so a row holds the same characters in both
CHARS = {V4: 36, V5: 36}


class selector_info:
    def __init__(self, *args, **kwargs):
        pass

    def show(self):
        self.shown = True

    def hide(self):
        self.shown = False

    def refresh_status(self):
        pass

    def fill_list(self):
        self.filled = list(self.list_data)

    def fill_listbox(self):
        pass

    def update_list(self):
        self.updates += 1
        self.fill_list()


def load_screen():
    config = mock.MagicMock(font_listbox=("sans", 12))
    modules = {"zyngui.zynthian_gui_config": config,
               "zyngui.zynthian_gui_selector_info": types.SimpleNamespace(zynthian_gui_selector_info=selector_info)}
    if "zyngui" not in sys.modules:
        modules["zyngui"] = types.ModuleType("zyngui")
        modules["zyngui"].__path__ = []
    with mock.patch.dict(sys.modules, modules):
        spec = importlib.util.spec_from_file_location("zynthian_gui_chain_placement_under_test",
                                                      os.path.join(ROOT, "zyngui", "zynthian_gui_chain_placement.py"))
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    return module


screen_module = load_screen()


class placement_daemon:
    """The daemon the placement view is about: it plans, groups and greets (plugin-hostd 0.22 on); the fake's defaults
    are an older daemon's, which the engine's own tests keep."""

    def serve(self, **kw):
        return super().serve(**{"planner": True, "grouping": True, "hello": True, **kw})


class view_case(placement_daemon, phtest.plugin_hostd_case):

    def two_chains(self, **kw):
        fake = self.serve(**kw)
        first, second = self.chain(1), self.chain(2)
        return fake, first, second

    def screen(self, chain, width=V4):
        screen = screen_module.zynthian_gui_chain_placement.__new__(screen_module.zynthian_gui_chain_placement)
        screen.chain, screen.index, screen.shown, screen.dirty, screen.last_read, screen.updates = chain, 0, True, False, 0.0, 0
        screen.figures = placement.proc_figures(root=self.tmp)
        screen.zyngui = mock.MagicMock()
        screen.listbox = mock.MagicMock(winfo_width=mock.MagicMock(return_value=width))
        return screen


class test_workers_row(view_case):

    def test_a_grouped_chain_is_one_worker_and_a_quarantined_member_splits_it_with_a_mark(self):
        fake, chain, _ = self.two_chains(feedback=True)
        a, b = self.add(chain, AMP), self.add(chain, CLAP)
        self.assertEqual(ph.workers_row(chain)[0], f"Workers 1: {a.get_name()}+{b.get_name()}")
        fake.quarantine(1001)
        phtest.wait_for(lambda: ph.daemon.placement.stale, "the event")
        row, whole = ph.workers_row(chain)
        self.assertEqual(row, f"Workers 2: {a.get_name()} · {b.get_name()} ≠")

    def test_a_worker_shared_with_other_chains_names_them_and_a_worker_alone_does_not(self):
        fake, first, second = self.two_chains()
        a, b = self.add(first, AMP), self.add(second, AMP)
        fake.packs[1] = [1000, 1001]
        ph.read_placement(force=True)
        self.assertEqual(ph.workers_row(first)[0], f"Workers 1: {a.get_name()} (with 2)")
        self.assertEqual(ph.workers_row(second)[0], f"Workers 1: {b.get_name()} (with 1)")
        fake.packs.clear()
        ph.read_placement(force=True)
        self.assertEqual(ph.workers_row(first)[0], f"Workers 1: {a.get_name()}")

    def test_the_row_is_one_line_cut_with_an_ellipsis_and_its_tooltip_is_whole(self):
        fake, chain, _ = self.two_chains()
        self.add(chain, AMP), self.add(chain, CLAP)
        short, whole = ph.workers_row(chain, 14)
        self.assertEqual(len(short), 14)
        self.assertTrue(short.endswith("…"))
        self.assertNotIn("\n", whole)
        self.assertTrue(whole.startswith(short[:-1]))

    def test_the_feature_is_hidden_never_an_error(self):
        _, chain, _ = self.two_chains(placement=False)
        self.add(chain, AMP)
        self.assertIsNone(ph.workers_row(chain), "a daemon with no place")
        self.assertIsNone(ph.workers_row(self.chain(5)), "a chain with no plugin-hostd member")

    def test_a_daemon_with_no_host_wide_plan_get_shows_the_workers_and_no_mark(self):
        fake, chain, _ = self.two_chains()
        fake.verb_plan_get = lambda *a: "resp -902" if not a else type(fake).verb_plan_get(fake, *a)
        self.add(chain, AMP), self.add(chain, CLAP)
        fake.quarantine(1001)
        ph.read_placement(force=True)
        row = ph.workers_row(chain)[0]
        self.assertTrue(row.startswith("Workers 2:"))
        self.assertNotIn("≠", row)


class test_row_fit(unittest.TestCase):

    def group(self, others=(), place="pack", key="1", members=(1000, 1001), differs=True, quarantined=True):
        w = placement.worker("w400", 4513, "clap", "up", place, key, list(members))
        return placement.group(w, list(members), list(others), differs, quarantined)

    NAMES = {1000: "Limiter Mono Stereo Deluxe", 1001: "Parametric Equalizer Linear Phase", 1002: "Delay"}

    def row(self, chars, **kw):
        return placement.worker_row(self.group(**kw), lambda i: self.NAMES.get(i, str(i)), "RSS 41 MB  CPU 12%", chars)

    def test_every_row_is_one_line_inside_the_room_of_each_kit(self):
        for kit, chars in CHARS.items():
            for others in ((), (3, 5), (3, 5, 7, 9, 11, 13)):
                text, _ = self.row(chars, others=others)
                self.assertLessEqual(len(text), chars, (kit, others, text))
                self.assertNotIn("\n", text)

    def test_the_figures_go_first_then_the_chains_then_the_members_are_cut(self):
        full, none = self.row(200, others=(3, 5))
        self.assertEqual(none, [])
        self.assertIn("pack 1 · with chains 3, 5", full)
        self.assertIn("RSS 41 MB  CPU 12%", full)
        self.assertTrue(full.endswith("quarantined ≠"))
        text, dropped = self.row(len(full) - 1, others=(3, 5))
        self.assertEqual((dropped, "RSS" in text, "with chains" in text), (["figures"], False, True))
        text, dropped = self.row(len(text) - 1, others=(3, 5))
        self.assertEqual((dropped, "with chains" in text), (["figures", "chains"], False))
        text, dropped = self.row(30, others=(3, 5))
        self.assertEqual(dropped, ["figures", "chains", "members"])
        self.assertTrue(text.startswith("pack 1  Limiter") and "…" in text and text.endswith("quarantined ≠"), text)

    def test_a_worker_alone_says_its_place_the_way_the_daemon_wrote_it(self):
        text, _ = self.row(200, place="own", key=None, members=(1002,), differs=False, quarantined=False)
        self.assertEqual(text, "own  Delay  RSS 41 MB  CPU 12%")

    def test_the_figures_of_a_worker_that_cannot_be_read_are_blank(self):
        self.assertEqual(placement.figures_text(None, None, True), "")
        self.assertEqual(placement.figures_text(41 * 1048576, None, True), "RSS 41 MB  CPU —")
        self.assertEqual(placement.figures_text(41 * 1048576, 12.4, False), "RSS 41 MB", "no CPU while the screen is hidden")


class test_proc_figures(unittest.TestCase):

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        self.now = 100.0
        self.f = placement.proc_figures(root=self.root, clock=lambda: self.now, ticks=100)

    def proc(self, pid, rss_kb=41000, utime=0, stime=0, comm="(worker (x) y)"):
        os.makedirs(f"{self.root}/{pid}", exist_ok=True)
        with open(f"{self.root}/{pid}/status", "w") as f:
            f.write(f"Name:\tworker\nVmPeak:\t99999 kB\nVmRSS:\t{rss_kb} kB\n")
        with open(f"{self.root}/{pid}/stat", "w") as f:
            f.write(f"{pid} {comm} S 1 1 1 0 -1 0 0 0 0 0 {utime} {stime} 0 0 20 0 1 0 1 1 1\n")

    def test_rss_is_one_read_of_the_status_in_bytes(self):
        self.proc(7)
        self.assertEqual(self.f.rss(7), 41000 * 1024)

    def test_cpu_is_the_delta_of_utime_and_stime_over_the_time_between_two_readings(self):
        self.proc(7, utime=100, stime=50)
        self.assertIsNone(self.f.cpu(7), "the first reading has no delta")
        self.now += 2.0
        self.proc(7, utime=120, stime=60)  # 30 ticks of 100 per second in 2 s: 15 % of one core
        self.assertAlmostEqual(self.f.cpu(7), 15.0)

    def test_a_process_that_died_between_the_list_and_the_read_has_no_figures_and_raises_nothing(self):
        self.assertEqual((self.f.rss(99), self.f.cpu(99)), (None, None))
        self.proc(8)
        self.f.cpu(8)
        os.remove(f"{self.root}/8/stat")
        self.assertIsNone(self.f.cpu(8))
        self.assertNotIn(8, self.f.last)

    def test_the_name_of_a_process_with_a_bracket_does_not_shift_the_fields(self):
        self.proc(9, utime=10, stime=0, comm="(a) b (c)")
        self.f.cpu(9)
        self.now += 1.0
        self.proc(9, utime=60, stime=0, comm="(a) b (c)")
        self.assertAlmostEqual(self.f.cpu(9), 50.0)


class test_placement_screen(view_case):

    def rows(self, screen):
        screen.fill_list()
        return screen.filled

    def test_one_row_per_worker_with_the_reasons_beside_it_and_the_rss_read(self):
        fake, chain, _ = self.two_chains()
        a, b = self.add(chain, AMP), self.add(chain, CLAP)
        worker = placement.parse_workers(ph.placement_ask("worker_list"))[0]
        os.makedirs(f"{self.tmp}/{worker.pid}")
        with open(f"{self.tmp}/{worker.pid}/status", "w") as f:
            f.write("VmRSS:\t41943 kB\n")
        screen = self.screen(chain)
        with mock.patch.object(screen_module, "row_chars", return_value=60):
            rows = self.rows(screen)
        self.assertEqual(rows[0][2], "> WORKERS")
        self.assertEqual([r[2] for r in rows[2:3]], ["> PLACEMENT"], "the action's own section follows the workers")
        text = rows[1][2]
        self.assertTrue(text.startswith(f"chain  {a.get_name()}+{b.get_name()}"), text)
        self.assertIn("RSS 41 MB", text)
        self.assertIn("CPU —", text, "the first reading of the CPU")
        self.assertIn(a.get_name(), rows[1][3][0])
        narrow = self.rows(self.screen(chain))[1][2]  # the narrowest kit's room: the figures are what is dropped
        self.assertEqual((len(narrow) <= 36, "RSS" in narrow, a.get_name() in narrow), (True, False, True), narrow)

    def test_a_long_press_says_the_reasons_as_the_daemon_words_them_and_a_short_one_does_not(self):
        fake, chain, _ = self.two_chains(verdicts={"urn:test:nopin": "isolated"})
        a, b = self.add(chain, AMP), self.add(chain, "PH/NoPin")
        screen = self.screen(chain)
        rows = self.rows(screen)
        self.assertGreaterEqual(len(rows), 3, "the isolated member runs alone, in a worker of its own")
        screen.select_action(1, "S")
        screen.zyngui.show_info.assert_not_called()
        for press in ("B", "L"):
            screen.zyngui.reset_mock()
            screen.select_action(2, press)
            said = screen.zyngui.show_info.call_args[0][0]
            self.assertIn(b.get_name(), said)
            self.assertIn(ph.zynthian_plugin_hostd_grouping.text("verdict-isolated"), said, "the daemon's sentence, from the contract directory")
            self.assertIn("asked", said)

    def test_the_title_rows_do_nothing(self):
        _, chain, _ = self.two_chains()
        self.add(chain, AMP)
        screen = self.screen(chain)
        self.rows(screen)
        screen.select_action(0, "B")
        screen.zyngui.show_info.assert_not_called()

    def test_a_chain_with_no_worker_says_so_instead_of_failing(self):
        _, chain, _ = self.two_chains(mod_host=False, placement=False)
        self.add(chain, AMP)
        rows = self.rows(self.screen(chain))
        self.assertEqual([r[2] for r in rows], ["No plugin-hostd workers for this chain"])


class test_cpu_only_while_shown(view_case):

    def test_nothing_is_read_while_hidden_and_the_cpu_comes_from_the_second_reading_on(self):
        _, chain, _ = self.two_chains()
        self.add(chain, AMP)
        screen = self.screen(chain)
        screen.shown = False
        reads = []
        screen.figures.cpu = lambda pid: reads.append(pid)
        screen.figures.rss = lambda pid: reads.append(pid)
        screen.refresh_status()
        screen.dirty = True
        screen.refresh_status()
        self.assertEqual((reads, screen.updates), ([], 0), "a hidden screen reads nothing, not /proc and not the daemon")
        screen.shown = True
        screen.refresh_status()
        self.assertEqual((len(reads) > 0, screen.updates), (True, 1))
        before = len(reads)
        screen.refresh_status()  # not dirty, and not 2 s since
        self.assertEqual(len(reads), before, "no read between the 2 s")
        with mock.patch.object(screen_module.time, "monotonic", return_value=screen.last_read + 2.5):
            screen.refresh_status()
        self.assertGreater(len(reads), before)

    def test_an_event_marks_the_screen_and_hiding_forgets_the_readings(self):
        _, chain, _ = self.two_chains()
        screen = self.screen(chain)
        screen.cb_placement("worker_died", [])
        self.assertTrue(screen.dirty)
        screen.figures.last[7] = (1, 1.0)
        screen.hide()
        self.assertEqual(screen.figures.last, {})
        screen.show()


if __name__ == "__main__":
    phtest.unittest.main()
