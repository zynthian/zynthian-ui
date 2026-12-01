# -*- coding: utf-8 -*-
#
# The panel screen joins a PH controller to the layout's control by the layout's `param`. omx-panel's layout
# (`describe --layout`, 0.17) names a CLAP control by the symbol its parameter contract states (omx-comp's threshold
# is thresholdDb) and carries the parameter's number as `param`; plugin-hostd's controllers are keyed by that number
# ("0"). Keyed as p<number>, no controller of such a plugin was bound: every knob drew at its minimum and every value
# box was blank. The layout below is omx-panel 0.17's for omx-comp's first four controls.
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

LAYOUT = {
    "sections": [{"key": "comp", "label": "Comp"}, {"key": "key", "label": "Key"}],
    "controls": [
        {"symbol": "thresholdDb", "param": 0, "section": 0, "widget": "knob"},
        {"symbol": "ratio", "param": 1, "section": 0, "widget": "knob"},
        {"symbol": "kneeDb", "param": 2, "section": 0, "widget": "knob"},
        {"symbol": "keyHpHz", "param": 10, "section": 1, "widget": "knob"},
    ],
    "displays": [],
    "meters": [],
}


def load_widget():
    """zyngui/zynthian_widget_omx_panel.py with Tk, the widget base and the zyngine modules it imports stood in."""
    base = types.ModuleType("zyngui.zynthian_widget_base")
    base.zynthian_widget_base = type("zynthian_widget_base", (), {})
    zyngine = types.ModuleType("zyngine")
    zyngine.__path__ = []
    zyngui = types.ModuleType("zyngui")
    zyngui.__path__ = []
    modules = {"tkinter": mock.MagicMock(), "zyngine": zyngine, "zyngui": zyngui,
               "zyngui.zynthian_widget_base": base, "zyngui.zynthian_gui_config": mock.MagicMock(),
               "zyngui.zynthian_omx_panel_tk": mock.MagicMock()}
    for name in ("zynthian_omx_panel_data", "zynthian_panel_gestures", "zynthian_position_law", "zynthian_touch_layer"):
        modules["zyngine." + name] = mock.MagicMock()
        setattr(zyngine, name, modules["zyngine." + name])
    zyngui.zynthian_gui_config = modules["zyngui.zynthian_gui_config"]
    zyngui.zynthian_omx_panel_tk = modules["zyngui.zynthian_omx_panel_tk"]
    with mock.patch.dict(sys.modules, modules):
        spec = importlib.util.spec_from_file_location("omx_panel_widget_under_test",
                                                      os.path.join(ROOT, "zyngui", "zynthian_widget_omx_panel.py"))
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    return module


class join_by_param(unittest.TestCase):

    def setUp(self):
        self.widget = load_widget()

    def test_a_controller_is_keyed_by_the_symbol_of_the_control_with_its_param(self):
        by_param = self.widget.layout_keys(LAYOUT)
        self.assertEqual(by_param, {"0": "thresholdDb", "1": "ratio", "2": "kneeDb", "10": "keyHpHz"})
        self.assertEqual([self.widget.engine_key(s, by_param) for s in ("0", "1", "2", "10")],
                         ["thresholdDb", "ratio", "kneeDb", "keyHpHz"])

    def test_a_layout_without_param_keeps_the_old_keys(self):
        by_param = self.widget.layout_keys({"controls": [{"symbol": "p0"}, {"symbol": "gain"}]})
        self.assertEqual(by_param, {})
        self.assertEqual(self.widget.engine_key("0", by_param), "p0")
        self.assertEqual(self.widget.engine_key("gain", by_param), "gain")

    def test_a_param_that_is_no_number_is_not_a_join(self):
        layout = {"controls": [{"symbol": "a", "param": True}, {"symbol": "b", "param": "3"}, {"param": 4}]}
        self.assertEqual(self.widget.layout_keys(layout), {})


if __name__ == "__main__":
    unittest.main()
