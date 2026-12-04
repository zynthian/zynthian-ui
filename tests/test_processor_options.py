# -*- coding: utf-8 -*-
#
# The processor options screen (zyngui/zynthian_gui_processor_options.py) lists Show or Hide plugin window for a
# plugin-hostd plugin that has a window of its own, and a Grouping entry for one the daemon's plan left alone, with
# the text of the reason; none for any other processor. The base screens are stand-ins; the screen code is the real
# one.
#
# Copyright (C) 2026 Pau Aliagas <linuxnow@gmail.com>
# SPDX-License-Identifier: GPL-2.0-or-later

import os
import sys
import types
import unittest
import importlib.util
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path[:0] = [HERE, ROOT]


class selector_info:
    def __init__(self, *args, **kwargs):
        pass

    def fill_list(self):
        self.filled = list(self.list_data)


def load_screen():
    modules = {
        "zynautoconnect": mock.MagicMock(),
        "zyngine.zynthian_signal_manager": types.SimpleNamespace(zynsigman=mock.MagicMock()),
        "zyngui.zynthian_gui_selector_info": types.SimpleNamespace(zynthian_gui_selector_info=selector_info),
    }
    if "zyngine" not in sys.modules:
        pkg = types.ModuleType("zyngine")
        pkg.__path__ = [os.path.join(ROOT, "zyngine")]
        modules["zyngine"] = pkg
    if "zyngui" not in sys.modules:
        modules["zyngui"] = types.ModuleType("zyngui")
        modules["zyngui"].__path__ = []
    with mock.patch.dict(sys.modules, modules):
        spec = importlib.util.spec_from_file_location("zynthian_gui_processor_options_under_test",
                                                      os.path.join(ROOT, "zyngui", "zynthian_gui_processor_options.py"))
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    return module


screen_module = load_screen()


class processor_options_grouping(unittest.TestCase):

    def entries(self, engine):
        screen = screen_module.zynthian_gui_processor_options.__new__(screen_module.zynthian_gui_processor_options)
        screen.last_random = {}
        screen.zyngui = mock.MagicMock()
        engine.__dict__.setdefault("custom_gui_fpath", None)  # tomita reads it for its custom GUI entry
        screen.processor = mock.MagicMock(type="Audio Effect", eng_code="PH/x", engine=engine)
        screen.processor.is_bypassed.return_value = False
        screen.processor.chain.get_processor_count.return_value = 1
        screen.fill_list()
        return screen, [row for row in screen.filled if row[2] == "Grouping"]

    def test_a_plugin_left_alone_lists_the_reason(self):
        screen, rows = self.entries(types.SimpleNamespace(grouping_text=lambda: "Alone: no neighbour it can share a worker with"))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][3], ["Alone: no neighbour it can share a worker with", "info.png"])
        titles = [row[2] for row in screen.filled]
        self.assertEqual(titles.index("Grouping"), titles.index("Info") + 1)
        rows[0][0]()
        screen.zyngui.show_info.assert_called_once_with("Alone: no neighbour it can share a worker with")

    def test_a_plugin_with_no_reason_lists_nothing(self):
        self.assertEqual(self.entries(types.SimpleNamespace(grouping_text=lambda: None))[1], [])

    def test_an_engine_that_does_not_group_lists_nothing(self):
        self.assertEqual(self.entries(types.SimpleNamespace())[1], [])


class processor_options_window(unittest.TestCase):

    def window_rows(self, engine):
        screen = screen_module.zynthian_gui_processor_options.__new__(screen_module.zynthian_gui_processor_options)
        screen.last_random = {}
        screen.zyngui = mock.MagicMock()
        screen.update_list = mock.MagicMock()
        engine.__dict__.setdefault("custom_gui_fpath", None)  # tomita reads it for its custom GUI entry
        screen.processor = mock.MagicMock(type="Audio Effect", eng_code="PH/x", engine=engine)
        screen.processor.is_bypassed.return_value = False
        screen.processor.chain.get_processor_count.return_value = 1
        screen.fill_list()
        return screen, [row for row in screen.filled if row[2].endswith("plugin window")]

    def test_a_plugin_with_a_window_lists_show_then_hide(self):
        state = {"shown": False}
        engine = types.SimpleNamespace(has_window=lambda: True, window_shown=lambda: state["shown"],
                                       toggle_window=mock.MagicMock(return_value=None))
        screen, rows = self.window_rows(engine)
        self.assertEqual([r[2] for r in rows], ["Show plugin window"])
        rows[0][0]()
        engine.toggle_window.assert_called_once_with()
        state["shown"] = True
        self.assertEqual([r[2] for r in self.window_rows(engine)[1]], ["Hide plugin window"])

    def test_a_refused_window_says_why(self):
        engine = types.SimpleNamespace(has_window=lambda: True, window_shown=lambda: False,
                                       toggle_window=lambda: "resp -3")
        screen, rows = self.window_rows(engine)
        rows[0][0]()
        screen.zyngui.show_info.assert_called_once()

    def test_no_window_no_entry(self):
        engine = types.SimpleNamespace(has_window=lambda: False)
        self.assertEqual(self.window_rows(engine)[1], [])
        self.assertEqual(self.window_rows(types.SimpleNamespace())[1], [])



class processor_options_spectrum(unittest.TestCase):
    # the spectrum's mode under Spectrum, as Compare's slots: the engine's rows, chosen through the engine

    def rows(self, engine):
        screen = screen_module.zynthian_gui_processor_options.__new__(screen_module.zynthian_gui_processor_options)
        screen.last_random = {}
        screen.zyngui = mock.MagicMock()
        screen.update_list = mock.MagicMock()
        engine.__dict__.setdefault("custom_gui_fpath", None)  # tomita reads it for its custom GUI entry
        screen.processor = mock.MagicMock(type="Audio Effect", eng_code="PH/x", engine=engine)
        screen.processor.is_bypassed.return_value = False
        screen.processor.chain.get_processor_count.return_value = 1
        screen.fill_list()
        titles = [row[2] for row in screen.filled]
        if "> Spectrum" not in titles:
            return screen, []
        at = titles.index("> Spectrum") + 1
        return screen, [row for row in screen.filled[at:] if row[0] is not None][:4]

    def test_the_four_modes_are_listed_and_one_is_chosen(self):
        state = {"mode": "post"}
        engine = types.SimpleNamespace(
            rta_options=lambda: [(w, ("\u2612 " if w == state["mode"] else "\u2610 ") + "Spectrum " + w, "")
                                 for w in ("post", "pre", "both", "delta")],
            choose_rta=mock.MagicMock(side_effect=lambda w: state.update(mode=w)))
        screen, rows = self.rows(engine)
        self.assertEqual([r[2] for r in rows], ["\u2612 Spectrum post", "\u2610 Spectrum pre", "\u2610 Spectrum both",
                                                "\u2610 Spectrum delta"])
        screen.list_data = screen.filled
        screen.select_action(screen.filled.index(rows[1]))
        engine.choose_rta.assert_called_once_with("pre")
        screen.update_list.assert_called_once_with()
        self.assertEqual(self.rows(engine)[1][1][2], "\u2612 Spectrum pre")

    def test_the_draw_rows_follow_the_modes_and_one_is_chosen(self):
        state = {"draw": "bars"}
        engine = types.SimpleNamespace(
            rta_options=lambda: [(w, "\u2610 Spectrum " + w, "") for w in ("post", "pre", "both", "delta")],
            rta_draw_options=lambda: [(w, ("\u2612 " if w == state["draw"] else "\u2610 ") + "Draw " + w, "")
                                      for w in ("bars", "line")],
            choose_rta=mock.MagicMock(), choose_rta_draw=mock.MagicMock(side_effect=lambda w: state.update(draw=w)))
        screen, _ = self.rows(engine)
        titles = [row[2] for row in screen.filled]
        at = titles.index("> Spectrum") + 5
        draws = screen.filled[at:at + 2]
        self.assertEqual([r[2] for r in draws], ["\u2612 Draw bars", "\u2610 Draw line"], "under the four modes")
        screen.list_data = screen.filled
        screen.select_action(screen.filled.index(draws[1]))
        engine.choose_rta_draw.assert_called_once_with("line")
        engine.choose_rta.assert_not_called()
        screen.update_list.assert_called_once_with()
        screen, _ = self.rows(engine)
        self.assertIn("\u2612 Draw line", [row[2] for row in screen.filled])

    def test_no_spectrum_no_section(self):
        self.assertEqual(self.rows(types.SimpleNamespace(rta_options=lambda: []))[1], [])
        self.assertEqual(self.rows(types.SimpleNamespace())[1], [])

if __name__ == "__main__":
    unittest.main()


class processor_options_placement(unittest.TestCase):
    """Advanced: Placement lists the engine's rows; a choice asks first (a move restarts the plugin),
    then says the reason line, or the refusal by name."""

    def screen(self, engine):
        screen = screen_module.zynthian_gui_processor_options.__new__(screen_module.zynthian_gui_processor_options)
        screen.last_random = {}
        screen.zyngui = mock.MagicMock()
        engine.__dict__.setdefault("custom_gui_fpath", None)  # tomita reads it for its custom GUI entry
        screen.processor = mock.MagicMock(type="Audio Effect", eng_code="PH/x", engine=engine)
        screen.processor.is_bypassed.return_value = False
        screen.processor.chain.get_processor_count.return_value = 1
        screen.fill_list()
        return screen

    def engine(self, refusal=None):
        engine = mock.MagicMock()
        engine.has_window.return_value = False
        engine.grouping_text.return_value = None
        engine.compare_options.return_value = []
        engine.rta_options.return_value = []
        engine.placement_options.return_value = [("auto", "☒ Auto (recommended)", "help a"), ("own", "☐ Alone", "help o")]
        engine.place_warning.return_value = "Moving restarts it. Move it?"
        engine.place.return_value = refusal
        engine.placement_text.return_value = "Placed own: person-choice, qualified-shared"
        return engine

    def test_the_rows_follow_the_heading_and_a_choice_asks_before_it_moves(self):
        engine = self.engine()
        screen = self.screen(engine)
        titles = [row[2] for row in screen.filled]
        at = titles.index("> Advanced: Placement")
        self.assertEqual(titles[at + 1:at + 3], ["☒ Auto (recommended)", "☐ Alone"])
        screen.select_action(at + 2)
        engine.place.assert_not_called()
        screen.zyngui.show_confirm.assert_called_once_with("Moving restarts it. Move it?", screen.place_confirmed, "own")
        screen.place_confirmed("own")
        engine.place.assert_called_once_with("own")
        screen.zyngui.show_info.assert_called_once_with("Placed own: person-choice, qualified-shared")

    def test_a_refusal_is_shown_by_name(self):
        engine = self.engine("REFUSED placement pool: plugin requires own (needs-isolation:2026-11-20).")
        screen = self.screen(engine)
        screen.place_confirmed("pool")
        screen.zyngui.show_info.assert_called_once_with("REFUSED placement pool: plugin requires own (needs-isolation:2026-11-20).")

    def test_an_engine_with_no_placement_lists_no_heading(self):
        engine = self.engine()
        engine.placement_options.return_value = []
        self.assertNotIn("> Advanced: Placement", [row[2] for row in self.screen(engine).filled])
