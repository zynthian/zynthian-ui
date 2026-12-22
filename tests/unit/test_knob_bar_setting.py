"""The Knob Bar setting: zynthian_gui_config's knob_bar line and the Admin > UI toggle (the real source over stubs)."""

import ast
import os
import types
from unittest import mock

import pytest

pytestmark = pytest.mark.unit

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CONFIG = os.path.join(ROOT, "zyngui", "zynthian_gui_config.py")
ADMIN = os.path.join(ROOT, "zyngui", "zynthian_gui_admin.py")


def knob_bar(environ):
    """zynthian_gui_config's own knob_bar line, run under <environ>."""
    line = [n for n in ast.parse(open(CONFIG).read()).body if isinstance(n, ast.Assign)
            and isinstance(n.targets[0], ast.Name) and n.targets[0].id == "knob_bar"]
    assert len(line) == 1
    space = {"os": types.SimpleNamespace(environ=environ)}
    exec(compile(ast.Module(body=line, type_ignores=[]), CONFIG, "exec"), space)
    return space["knob_bar"]


def test_off_is_the_default_and_on_is_on():
    assert knob_bar({}) == "off"
    assert knob_bar({"ZYNTHIAN_UI_KNOB_BAR": "off"}) == "off"
    assert knob_bar({"ZYNTHIAN_UI_KNOB_BAR": "on"}) == "on"
    assert knob_bar({"ZYNTHIAN_UI_KNOB_BAR": " ON "}) == "on"
    assert knob_bar({"ZYNTHIAN_UI_KNOB_BAR": "nonsense"}) == "off"


def test_the_admin_toggle_flips_stores_and_redraws_the_list():
    fn = [n for c in ast.parse(open(ADMIN).read()).body if isinstance(c, ast.ClassDef) for n in c.body
          if isinstance(n, ast.FunctionDef) and n.name == "toggle_knob_bar"]
    assert len(fn) == 1
    config, conf, me = types.SimpleNamespace(knob_bar="off"), mock.Mock(), mock.Mock()
    space = {"zynthian_gui_config": config, "zynconf": conf, "logging": mock.Mock()}
    exec(compile(ast.Module(body=fn, type_ignores=[]), ADMIN, "exec"), space)
    space["toggle_knob_bar"](me)
    assert config.knob_bar == "on"
    conf.save_config.assert_called_with({"ZYNTHIAN_UI_KNOB_BAR": "on"})
    space["toggle_knob_bar"](me)
    assert config.knob_bar == "off"
    conf.save_config.assert_called_with({"ZYNTHIAN_UI_KNOB_BAR": "off"})
    assert me.update_list.call_count == 2


def test_the_menu_row_is_in_the_user_interface_section():
    text = open(ADMIN).read()
    assert text.index('"> USER INTERFACE"') < text.index("self.toggle_knob_bar, 0") < text.index('"> SCREEN"')
