"""Selection of the audio levels (ALSA mixer) controls of a soundcard input or output (issue #1831)"""

import pytest

from zyngine.zynthian_engine_alsa_mixer import zynthian_engine_alsa_mixer


def cfg(ctrl_name, chan, ctrl_type, group, name=None, idx=0, array=False):
    return {"name": name or ctrl_name, "graph_path": [ctrl_name, idx, chan, ctrl_type, array], "group_symbol": group}


# Like a HifiBerry DAC+ ADC Pro / ZynADAC: stereo levels, per-side enums, shared switches
CTRLS = {
    "ADC_0": cfg("ADC", 0, "capture_level", "input", "ADC 1"),
    "ADC_1": cfg("ADC", 1, "capture_level", "input", "ADC 2"),
    "ADC_Left_Input": cfg("ADC Left Input", 0, "enum", "input"),
    "ADC_Right_Input": cfg("ADC Right Input", 0, "enum", "input"),
    "PGA_Gain_Left": cfg("PGA Gain Left", 0, "enum", "input"),
    "PGA_Gain_Right": cfg("PGA Gain Right", 0, "enum", "input"),
    "ADC_Mic_Bias": cfg("ADC Mic Bias", 0, "enum", "other"),
    "Digital_0": cfg("Digital", 0, "playback_level", "output", "Digital 1"),
    "Digital_1": cfg("Digital", 1, "playback_level", "output", "Digital 2"),
    "Digital_switch": cfg("Digital", 1, "switch", "output"),
    "Master": cfg("Master", 0, "playback_level", "output"),  # Mono level => all outputs
    "Line_2": cfg("Line", 0, "capture_level", "input", "Line 2", idx=1, array=True),
}


@pytest.fixture
def engine(monkeypatch):
    e = zynthian_engine_alsa_mixer.__new__(zynthian_engine_alsa_mixer)
    e.device_name = "test"
    monkeypatch.setattr(e, "get_mixer_zctrls", lambda device_name, ctrl_list: CTRLS)
    return e


@pytest.mark.parametrize("symbol, chan", [
    ("ADC_0", 0), ("ADC_1", 1), ("ADC_Left_Input", 0), ("ADC_Right_Input", 1), ("PGA_Gain_Right", 1),
    ("Digital_switch", None), ("Master", None), ("Line_2", 1)])
def test_ctrl_chan(symbol, chan):
    assert zynthian_engine_alsa_mixer.get_ctrl_chan(CTRLS[symbol]) == chan


def test_callable_graph_path_applies_to_all_channels():
    assert zynthian_engine_alsa_mixer.get_ctrl_chan({"graph_path": print}) is None


def test_second_input_gets_its_own_controls(engine):
    assert engine.get_io_ctrl_list([1], "input") == ["ADC_1", "ADC_Right_Input", "PGA_Gain_Right", "Line_2"]


def test_first_input_doesnt_get_outputs_or_other_controls(engine):
    assert engine.get_io_ctrl_list([0], "input") == ["ADC_0", "ADC_Left_Input", "PGA_Gain_Left"]


def test_stereo_output(engine):
    assert engine.get_io_ctrl_list([0, 1], "output") == ["Digital_0", "Digital_1", "Digital_switch", "Master"]
