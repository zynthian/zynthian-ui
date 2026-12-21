"""Engine preferences: local user preferences of the engines, saved in the config directory
(zyngine/zynthian_engine_prefs.py) and how the engines use them (custom GUI widget flag and choice)."""

import json
import sys

import pytest

from zyngine.zynthian_engine import zynthian_engine
from zyngine.zynthian_engine_prefs import zynthian_engine_prefs

# ``from zyngine import zynthian_engine`` yields the class (zyngine/__init__ star-imports it): go via sys.modules
engine_module = sys.modules["zyngine.zynthian_engine"]

pytestmark = pytest.mark.unit


@pytest.fixture
def prefs(tmp_path):
    return zynthian_engine_prefs(str(tmp_path / "engine_prefs.json"))


# --- the store --------------------------------------------------------------------------------------------------
def test_missing_file_means_defaults(prefs):
    assert prefs.get("any", "custom_gui_allow") is None
    assert prefs.get("any", "custom_gui_allow", True) is True


def test_set_is_saved_and_read_back_by_another_instance(prefs):
    prefs.set("urn:plugin", "custom_gui_allow", False)
    data = json.load(open(prefs.fpath))
    assert data == {"version": 1, "engines": {"urn:plugin": {"custom_gui_allow": False}}}
    other = zynthian_engine_prefs(prefs.fpath)
    assert other.get("urn:plugin", "custom_gui_allow", True) is False


def test_preferences_of_an_engine_are_independent(prefs):
    prefs.set("a", "custom_gui_allow", False)
    prefs.set("b", "custom_gui_widget", "urn:w")
    assert prefs.get("a", "custom_gui_widget") is None
    assert prefs.get("b", "custom_gui_allow", True) is True


def test_none_removes_the_preference_and_empty_engines(prefs):
    prefs.set("a", "custom_gui_allow", False)
    prefs.set("a", "custom_gui_allow", None)
    assert json.load(open(prefs.fpath))["engines"] == {}


def test_generation_changes_only_when_something_changes(prefs):
    g = prefs.generation
    prefs.set("a", "x", 1)
    assert prefs.generation == g + 1
    prefs.set("a", "x", 1)
    prefs.set("a", "never_set", None)
    assert prefs.generation == g + 1


def test_a_broken_file_is_kept_aside_and_ignored(prefs):
    open(prefs.fpath, "w").write("{not json")
    assert prefs.get("a", "x", "default") == "default"
    assert open(prefs.fpath + ".bad").read() == "{not json"
    prefs.set("a", "x", 1)
    assert json.load(open(prefs.fpath))["engines"] == {"a": {"x": 1}}


def test_saving_leaves_no_temporary_file(prefs, tmp_path):
    prefs.set("a", "x", 1)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["engine_prefs.json"]


def test_default_path_is_in_the_config_directory(monkeypatch):
    monkeypatch.setenv("ZYNTHIAN_CONFIG_DIR", "/some/where")
    assert zynthian_engine_prefs().fpath == "/some/where/engine_prefs.json"


# --- the engines ------------------------------------------------------------------------------------------------
class EngineWithWidgets(zynthian_engine):
    """Two widgets to choose from, as an LV2 plugin with an alternative widget"""
    WIDGETS = [{"uri": "urn:w1", "label": "One", "fpath": "/w/one.py", "help": None, "user": True},
               {"uri": "urn:w2", "label": "Two", "fpath": "/w/two.py", "help": None, "user": True}]

    def get_pref_key(self):
        return "urn:plugin"

    def get_custom_gui_widgets(self):
        return self.WIDGETS


@pytest.fixture
def engine(prefs, monkeypatch):
    monkeypatch.setattr(engine_module, "engine_prefs", prefs)
    return EngineWithWidgets()


def test_custom_gui_is_allowed_by_default(engine):
    assert engine.get_custom_gui_allow() is True


def test_the_flag_is_global_for_the_engine_and_saved(engine, prefs):
    engine.toggle_custom_gui_allow()
    assert engine.get_custom_gui_allow() is False
    assert EngineWithWidgets().get_custom_gui_allow() is False             # Another instance
    assert prefs.get("urn:plugin", "custom_gui_allow") is False
    engine.set_custom_gui_allow(True)
    assert prefs.get("urn:plugin", "custom_gui_allow") is True


def test_the_flag_of_other_engines_is_not_affected(engine):
    engine.set_custom_gui_allow(False)
    assert zynthian_engine().get_custom_gui_allow() is True


def test_the_first_widget_is_the_default(engine):
    assert engine.get_custom_gui_widget() == "urn:w1"


def test_the_chosen_widget_is_saved_and_exclusive(engine, prefs):
    assert engine.set_custom_gui_widget("urn:w2") is True
    assert engine.get_custom_gui_widget() == "urn:w2"
    assert EngineWithWidgets().get_custom_gui_widget() == "urn:w2"
    assert prefs.get("urn:plugin", "custom_gui_widget") == "urn:w2"
    engine.set_custom_gui_widget("urn:w1")
    assert engine.get_custom_gui_widget() == "urn:w1"


def test_choosing_the_default_is_saved_too(engine, prefs):
    # A widget installed later, that sorts first, must not replace what the user chose
    engine.set_custom_gui_widget("urn:w1")
    assert prefs.get("urn:plugin", "custom_gui_widget") == "urn:w1"


def test_an_unknown_widget_is_refused(engine, prefs):
    assert engine.set_custom_gui_widget("urn:nope") is False
    assert prefs.get("urn:plugin", "custom_gui_widget") is None


def test_a_widget_that_is_gone_falls_back_to_the_first(engine, prefs):
    prefs.set("urn:plugin", "custom_gui_widget", "urn:uninstalled")
    assert engine.get_custom_gui_widget() == "urn:w1"


def test_engine_without_choice_has_no_widget_list(prefs, monkeypatch):
    monkeypatch.setattr(engine_module, "engine_prefs", prefs)
    engine = zynthian_engine()
    assert engine.get_custom_gui_widgets() == []
    assert engine.get_custom_gui_widget() is None


def test_fullscreen_is_off_by_default_and_saved_per_engine(engine, prefs):
    assert engine.get_custom_gui_fullscreen() is False
    engine.toggle_custom_gui_fullscreen()
    assert engine.get_custom_gui_fullscreen() is True
    assert EngineWithWidgets().get_custom_gui_fullscreen() is True       # Another instance
    assert prefs.get("urn:plugin", "custom_gui_fullscreen") is True
    assert zynthian_engine().get_custom_gui_fullscreen() is False        # Another engine
    engine.set_custom_gui_fullscreen(False)
    assert prefs.get("urn:plugin", "custom_gui_fullscreen") is False


def test_fullscreen_is_independent_of_the_widget_flag(engine):
    engine.set_custom_gui_fullscreen(True)
    engine.set_custom_gui_allow(False)
    assert engine.get_custom_gui_fullscreen() is True


# --- defaults depending on the display -----------------------------------------------------------------------------
def test_the_ui_can_change_the_default_of_the_flag(engine, prefs):
    prefs.defaults["custom_gui_allow"] = False
    assert engine.get_custom_gui_allow() is False
    assert EngineWithWidgets().get_custom_gui_allow() is False


def test_a_saved_choice_wins_over_the_default(engine, prefs):
    prefs.defaults["custom_gui_allow"] = False
    engine.set_custom_gui_allow(True)
    assert engine.get_custom_gui_allow() is True
    prefs.defaults["custom_gui_allow"] = True
    engine.set_custom_gui_allow(False)
    assert engine.get_custom_gui_allow() is False


@pytest.mark.parametrize("layout_name, width, height, expected", [
    ("Z2", 800, 480, True),     # V5/Z2 display
    ("Z2", 1280, 720, True),    # Bigger displays
    ("V4", 800, 480, False),    # V4 layout, even on the big display
    ("V4", 480, 320, False),
    ("Z2", 480, 320, False),    # Smaller than the V5 display
    ("Z2", 800, 320, False),
])
def test_custom_widgets_by_default_depends_on_layout_and_display(monkeypatch, layout_name, width, height, expected):
    from zyngui import zynthian_gui_config as cfg
    monkeypatch.setattr(cfg, "layout", {"name": layout_name}, raising=False)
    monkeypatch.setattr(cfg, "display_width", width, raising=False)
    monkeypatch.setattr(cfg, "display_height", height, raising=False)
    assert cfg.custom_widgets_by_default() is expected


def test_custom_widgets_are_on_without_a_display(monkeypatch):
    from zyngui import zynthian_gui_config as cfg
    monkeypatch.delattr(cfg, "display_width", raising=False)
    assert cfg.custom_widgets_by_default() is True
