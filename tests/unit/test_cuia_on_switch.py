"""zynthian_gui_config.is_cuia_on_switch: decides if a view needs a menu entry because no switch reaches it."""

import pytest

from zyngui import zynthian_gui_config


@pytest.fixture
def switches(monkeypatch):
    def set_actions(actions):
        monkeypatch.setattr(zynthian_gui_config, "custom_switch_ui_actions", actions)
    return set_actions


def ui_action(**kw):
    cuias = dict.fromkeys(("P", "S", "B", "L", "AP", "AS", "AB", "AL"), "")
    cuias.update(kw)
    return cuias


def test_no_switches(switches):
    switches([])
    assert not zynthian_gui_config.is_cuia_on_switch("SCREEN_ALSA_MIXER")


def test_bold_press(switches):
    switches([None, ui_action(S="SCREEN_MAIN_MENU", B="SCREEN_ALSA_MIXER")])
    assert zynthian_gui_config.is_cuia_on_switch("SCREEN_ALSA_MIXER")
    assert zynthian_gui_config.is_cuia_on_switch("screen_alsa_mixer")


def test_alt_press_with_params(switches):
    switches([ui_action(AL="SCREEN_ALSA_MIXER 1")])
    assert zynthian_gui_config.is_cuia_on_switch("SCREEN_ALSA_MIXER")


def test_other_actions_and_midi_switches(switches):
    switches([None, ui_action(S="SCREEN_ALSA_MIXER_X", B=None, L="SCREEN_ADMIN")])
    assert not zynthian_gui_config.is_cuia_on_switch("SCREEN_ALSA_MIXER")
