# -*- coding: utf-8 -*-
#
# A controller's title is split at each lower-to-upper case change for an LV2 symbol such as "CutoffFreq"
# (zynthian_gui_controller.set_text). A PH controller's title is words already, its label then its unit's symbol
# ("Trim dB"), and splitting it cut the symbol dB into "d B". A controller says whether its title may be split
# (camel_title, True unless the engine says otherwise); the PH engine says False.
#
# Copyright (C) 2026 Pau Aliagas <linuxnow@gmail.com>
# SPDX-License-Identifier: GPL-2.0-or-later

import importlib.util
import os
import sys
import types
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path[:0] = [HERE, ROOT]

from zyngine.zynthian_controller import zynthian_controller  # noqa: E402


def load_gui_controller():
    """zyngui/zynthian_gui_controller.py over a stand-in Tk: the title it would draw, recorded."""
    config = mock.MagicMock(font_family="Audiowide", font_size=16, ui_look="stock")  # what the module reads at import
    modules = {"zyngui": types.ModuleType("zyngui"), "zyngui.zynthian_gui_config": config,
               "tkinter": mock.MagicMock(Canvas=type("Canvas", (), {})), "tkinter.font": mock.MagicMock()}
    modules["zyngui"].__path__ = []
    modules["zyngui"].zynthian_gui_config = config
    with mock.patch.dict(sys.modules, modules):
        spec = importlib.util.spec_from_file_location("gui_controller_under_test",
                                                      os.path.join(ROOT, "zyngui", "zynthian_gui_controller.py"))
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    return module


class titles_are_not_camel_split(unittest.TestCase):

    def drawn_title(self, zctrl, title):
        module = load_gui_controller()
        drawn = []
        ctrl = types.SimpleNamespace(hidden=False, zctrl=zctrl, label_title=1, title_width=100, title_height=20,
                                     itemconfigure=lambda obj, text, font: drawn.append(text))
        ctrl.set_text = lambda *a, **k: module.zynthian_gui_controller.set_text(ctrl, *a, **k)
        with mock.patch.object(module, "get_cached_font_size", return_value=12), mock.patch.object(module, "tkFont"):
            module.zynthian_gui_controller.set_title(ctrl, title)
        return drawn[-1]

    def test_a_title_of_words_keeps_its_unit_symbol_whole(self):
        z = zynthian_controller(None, "1", {"name": "Trim dB", "camel_title": False})
        self.assertEqual(self.drawn_title(z, z.short_name), "Trim dB")
        self.assertNotIn("d B", self.drawn_title(z, "Gate Threshold dB"))

    def test_any_other_title_is_split_as_before(self):
        z = zynthian_controller(None, "CutoffFreq", {"name": "CutoffFreq"})
        self.assertTrue(z.camel_title)
        self.assertEqual(self.drawn_title(z, z.short_name), "Cutoff Freq")


if __name__ == "__main__":
    unittest.main()
