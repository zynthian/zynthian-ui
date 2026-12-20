# ******************************************************************************
# ZYNTHIAN PROJECT: Zynthian Engine (zynthian_engine_pianoteq)
#
# zynthian_engine implementation for Pianoteq (>=v7.5)
#
# Copyright (C) 2023-2026 Fernando Moyano <jofemodo@zynthian.org>
#                         Holger Wirtz <holger@zynthian.org>
#                         Brian Walton <riban@zynthian.org>
#
# ******************************************************************************
#
# This program is free software; you can redistribute it and/or
# modify it under the terms of the GNU General Public License as
# published by the Free Software Foundation; either version 2 of
# the License, or any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU General Public License for more details.
#
# For a full copy of the GNU General Public License see the LICENSE.txt file.
#
# ******************************************************************************

import os
import re
import shutil
import struct
import logging
import requests
from time import sleep
from xml.etree import ElementTree
from subprocess import Popen, PIPE, check_output, run

from zynconf import ServerPort
from zyngine.zynthian_engine import zynthian_engine
from zyngine.zynthian_controller import zynthian_controller


""" Map of parameters to expose in UI
    0: Symbol used in MIDI mapping file
    1: Name
    2: Group
    3: Display priority
    4: Type [toggle, pedal, None (for continuous)]
    5: CC used to control parameter in PT
"""
pt_ctrl_map = {
    "volume": ["Volum", "Volume", "Main", 1000, None, 7],
    "condition": ["Cond", "Condition", "Main", 1000, None, None],
    "dynamics": ["Dyn", "Dynamics", "Main", 1000, None, None],
    "post_effect_gain": ["EffGain", "Post Effect Gain", "Main", 1000, None, None],

    "output_mode": ["Output", "Output Mode", "Settings", 990, None, None],
    "aftertouch": ["AfTouch", "Aftertouch", "Settings", 990, None, None],
    "diapason": ["Diap", "Diapason", "Settings", 990, None, None],
    "pitch_bend": ["PBend", "Pitch Bend", "Settings", 990, None, None],

    "keyboard_range_switch": ["KbRng", "Keyboard Range Switch", "Advanced", 980, 'hiden', None],

    "mute": ["Mute", "Mute", "Action", 970, None, None],
    "damper_noise": ["DampNois", "Damper Noise", "Action", 970, None, None],
    "pedal_noise": ["PSnd", "Pedal Noise", "Action", 970, None, None],
    "key_release_noise": ["KSnd", "Key Release Noise", "Action", 970, None, None],

    "sustain_pedal": ["SustP", "Sustain Pedal", "Pedals 1", 960, 'pedal', 64],
    "sostenuto_pedal": ["SostP", "Sostenuto Pedal", "Pedals 1", 960, 'pedal', 66],
    "soft_pedal": ["SoftP", "Soft Pedal", "Pedals 1", 960, 'pedal', 67],
    "harmonic_pedal": ["HarmP", "Harmonic Pedal", "Pedals 1", 960, 'pedal', 69],

    "rattle_pedal": ["Rattle", "Rattle Pedal", "Pedals 2", 959, 'pedal', None],
    "lute_stop_pedal": ["LutStp", "Lute Stop Pedal", "Pedals 2", 959, 'pedal', None],
    "celeste_pedal": ["Celes", "Celeste Pedal", "Pedals 2", 959, 'pedal', None],
    "mozart_rail": ["Mozart", "Mozart Rail", "Pedals 2", 959, 'pedal', None],

    "super_sostenuto": ["SSosP", "Super Sostenuto", "Pedals 3", 958, 'pedal', None],
    "pinch_harmonic_pedal": ["PinchH", "Pinch Harmonic Pedal", "Pedals 3", 958, 'pedal', None],
    "glissando_pedal": ["Gliss", "Glissando Pedal", "Pedals 3", 958, 'pedal', None],
    "reversed_sustain": ["RevSus", "Reversed Sustain", "Pedals 3", 958, 'toggle', None],

    "mic_1_mic_switch": ["Mic[1].MicOn", "Mic 1 enable", "Mic 1", 957, 'toggle', None],
    "mic_1_bus_1_volume": ["Mic[1].Bus[1].Volume", "Mic 1 volume", "Mic 1", 957, None, None],
    "mic_1_bus_1_pan": ["Mic[1].Bus[1].Pan", "Mic 1 pan", "Mic 1", 957, None, None],

    "mic_2_mic_switch": ["Mic[2].MicOn", "Mic 2 enable", "Mic 2", 957, 'toggle', None],
    "mic_2_bus_1_volume": ["Mic[2].Bus[1].Volume", "Mic 2 volume", "Mic 2", 957, None, None],
    "mic_2_bus_1_pan": ["Mic[2].Bus[1].Pan", "Mic 2 pan", "Mic 2", 957, None, None],

    "mic_3_mic_switch": ["Mic[3].MicOn", "Mic 3 enable", "Mic 3", 957, 'toggle', None],
    "mic_3_bus_1_volume": ["Mic[3].Bus[1].Volume", "Mic 3 volume", "Mic 3", 957, None, None],
    "mic_3_bus_1_pan": ["Mic[3].Bus[1].Pan", "Mic 3 pan", "Mic 3", 957, None, None],

    "mic_4_mic_switch": ["Mic[4].MicOn", "Mic 4 enable", "Mic 4", 957, 'toggle', None],
    "mic_4_bus_1_volume": ["Mic[4].Bus[1].Volume", "Mic 4 volume", "Mic 4", 957, None, None],
    "mic_4_bus_1_pan": ["Mic[4].Bus[1].Pan", "Mic 4 pan", "Mic 4", 957, None, None],

    "bounce_switch": ["MBOn", "Bounce Switch", "Mallet Bounce 1", 950, None, None],
    "bounce_delay": ["MBDel", "Bounce Delay", "Mallet Bounce 1", 950, None, None],
    "bounce_sync": ["MBSync", "Bounce Sync", "Mallet Bounce 1", 950, "toggle", None],
    "bounce_sync_speed": ["MBSyncS", "Bounce Sync Speed", "Mallet Bounce 1", 950, None, None],
    "bounce_velocity_sensitivity": ["MBVelS", "Bounce Vel Sens", "Mallet Bounce 2", 949, None, None],
    "bounce_delay_loss": ["MBAccel", "Bounce Delay Loss", "Mallet Bounce 2", 949, None, None],
    "bounce_velocity_loss": ["MBVelL", "Bounce Vel Loss", "Mallet Bounce 2", 949, None, None],
    "bounce_humanization": ["MBHuma", "Bounce Humanization", "Mallet Bounce 2", 949, None, None],

    "harpsichord_register_1": ["Regis[1]", "Harpsichord L8'", "Hapsichord", 940, 'toggle', None],
    "harpsichord_register_2": ["Regis[2]", "Harpsichord U8'", "Hapsichord", 940, 'toggle', None],
    "harpsichord_register_3": ["Regis[3]", "Harpsichord 4'", "Hapsichord", 940, 'toggle', None],

    "clavinet_low_mic": ["ClvMicL", "Clavinet Low Mic", "Clavinet", 930, None, None],
    "clavinet_high_mic": ["ClvMicH", "Clavinet High Mic", "Clavinet", 930, None, None],

    "guitar_legato": ["Legato", "Guitar Legato", "Guitar", 920, 'toggle', None],
    "guitar_easy_fingering": ["GFing", "Easy Fingering", "Guitar", 920, 'toggle', None],
    "virtuosity": ["Virt", "Guitar Virtuosity", "Guitar", 920, None, None],
    "fret": ["Fret", "Guitar Fret", "Guitar", 920, None, None],
    "guitar_body": ["GBody", "Guitar Body", "Guitar 2", 919, 'hiden', None],

    "nfx_lfo_rate": ["nfxLfoRt", "NFX LFO Rate", "NoteFX - Modulation 1", 910, None, None],
    "nfx_onset_duration": ["nfxOnset", "NFX Onset Duration", "NoteFX - Modulation 1", 910, None, None],
    "nfx_lfo_shape": ["nfxLfoSh", "NFX LFO Shape", "NoteFX - Modulation 1", 910, None, None],
    "nfx_lfo_skew": ["nfxLfoSk", "NFX LFO Skew", "NoteFX - Modulation 1", 910, None, None],
    "nfx_lfo_phase": ["nfxLfoP", "NFX LFO Phase", "NoteFX - Modulation 2", 909, None, None],
    "nfx_lfo_phase_locked": ["nfxLfoPL", "NFX LFO Phase Locked", "NoteFX - Modulation 2", 909, "toggle", None],
    "attack_envelope": ["AttkE", "NFX Attack Envelope", "NoteFX - Modulation 2", 909, None, None],
    "nfx_vibrato": ["nfxVibC", "NFX Vibrato", "NoteFX - Vibr & Trem", 908, None, None],
    "nfx_vibrato_offset": ["nfxVibB", "NFX Vibrato Offset", "NoteFX - Vibr & Trem", 908, None, None],
    "nfx_tremolo_depth": ["nfxTrmD", "NFX Tremolo Depth", "NoteFX - Vibr & Trem", 908, None, None],
    "nfx_tremolo_phase": ["nfxTrmP", "NFX Tremolo Phase", "NoteFX - Vibr & Trem", 908, None, None],

    "reverb_switch": ["RevrbOn", "Reverb Switch", "Reverb 1", 900, "toggle", None],
    "reverb_duration": ["RevDur", "Reverb Duration", "Reverb 1", 900, None, None],
    "reverb_mix": ["RevM", "Reverb Mix", "Reverb 1", 900, None, None],
    "room_dimensions": ["RevDim", "Room Dimensions", "Reverb 1", 900, None, None],
    "reverb_pre_delay": ["RevDel", "Reverb Pre-delay", "Reverb 2", 899, None, None],
    "reverb_early_reflections": ["RevEarl", "Reverb Early Reflections", "Reverb 2", 899, None, None],
    "reverb_tone": ["RevTon", "Reverb Tone", "Reverb 2", 899, None, None],

    "limiter_switch": ["LimOn", "Limiter Switch", "Limiter", 890, "toggle", None],
    "limiter_sharpness": ["LimSharp", "Limiter Sharpness", "Limiter", 890, None, None],
    "limiter_threshold": ["LimThr", "Limiter Threshold", "Limiter", 890, None, None],
    "limiter_gain": ["LimGain", "Limiter Gain", "Limiter", 890, None, None],

    "equalizer_switch": ["EquOn", "Equalizer Switch", "FX Switches", 880, "toggle", None],
    "effect_1_switch": ["Eff[1].Switch", "FX1 Switch ", "FX Switches", 880, "toggle", None],
    "effect_2_switch": ["Eff[2].Switch", "FX2 Switch", "FX Switches", 880, "toggle", None],
    "effect_3_switch": ["Eff[3].Switch", "FX3 Switch", "FX Switches", 880, "toggle", None],

    "effect_1_param_1": ["Eff[1].Param[1]", "FX1 Param1", "FX1-1", 870, None, None],
    "effect_1_param_2": ["Eff[1].Param[2]", "FX1 Param2", "FX1-1", 870, None, None],
    "effect_1_param_3": ["Eff[1].Param[3]", "FX1 Param3", "FX1-1", 870, None, None],
    "effect_1_param_4": ["Eff[1].Param[4]", "FX1 Param4", "FX1-1", 870, None, None],
    "effect_1_param_5": ["Eff[1].Param[5]", "FX1 Param5", "FX1-2", 869, None, None],
    "effect_1_param_6": ["Eff[1].Param[6]", "FX1 Param6", "FX1-2", 869, None, None],
    "effect_1_param_7": ["Eff[1].Param[7]", "FX1 Param7", "FX1-2", 869, None, None],
    "effect_1_param_8": ["Eff[1].Param[8]", "FX1 Param8", "FX1-2", 869, None, None],

    "effect_2_param_1": ["Eff[2].Param[1]", "FX2 Param1", "FX2-1", 860, None, None],
    "effect_2_param_2": ["Eff[2].Param[2]", "FX2 Param2", "FX2-1", 860, None, None],
    "effect_2_param_3": ["Eff[2].Param[3]", "FX2 Param3", "FX2-1", 860, None, None],
    "effect_2_param_4": ["Eff[2].Param[4]", "FX2 Param4", "FX2-1", 860, None, None],
    "effect_2_param_5": ["Eff[2].Param[5]", "FX2 Param5", "FX2-2", 859, None, None],
    "effect_2_param_6": ["Eff[2].Param[6]", "FX2 Param6", "FX2-2", 859, None, None],
    "effect_2_param_7": ["Eff[2].Param[7]", "FX2 Param7", "FX2-2", 859, None, None],
    "effect_2_param_8": ["Eff[2].Param[8]", "FX2 Param8", "FX2-2", 859, None, None],

    "effect_3_param_1": ["Eff[3].Param[1]", "FX3 Param1", "FX3-1", 850, None, None],
    "effect_3_param_2": ["Eff[3].Param[2]", "FX3 Param2", "FX3-1", 850, None, None],
    "effect_3_param_3": ["Eff[3].Param[3]", "FX3 Param3", "FX3-1", 850, None, None],
    "effect_3_param_4": ["Eff[3].Param[4]", "FX3 Param4", "FX3-1", 850, None, None],
    "effect_3_param_5": ["Eff[3].Param[5]", "FX3 Param5", "FX3-2", 849, None, None],
    "effect_3_param_6": ["Eff[3].Param[6]", "FX3 Param6", "FX3-2", 849, None, None],
    "effect_3_param_7": ["Eff[3].Param[7]", "FX3 Param7", "FX3-2", 849, None, None],
    "effect_3_param_8": ["Eff[3].Param[8]", "FX3 Param8", "FX3-2", 849, None, None]
}


# ------------------------------------------------------------------------------
# Instruments: what is relevant for each of them in the UI (see zynthian_widget_pianoteq)
# ------------------------------------------------------------------------------

# Pedals of the 4 pedal slots of the native GUI, as each instrument has them by default
PT_PEDAL_SETS = {
    "piano": ("soft_pedal", "harmonic_pedal", "sostenuto_pedal", "sustain_pedal"),
    "upright": ("soft_pedal", "celeste_pedal", "sostenuto_pedal", "sustain_pedal"),
    "steingraeber": ("soft_pedal", "celeste_pedal", "mozart_rail", "sustain_pedal"),
    "clavinet": ("lute_stop_pedal", "celeste_pedal", "harmonic_pedal", "sustain_pedal"),
    "mallets": ("soft_pedal", "celeste_pedal", "lute_stop_pedal", "sustain_pedal"),
    "strings": ("glissando_pedal", "pinch_harmonic_pedal", "lute_stop_pedal", "sustain_pedal"),
    "harpsichord": ("soft_pedal", "lute_stop_pedal", "rattle_pedal", "sustain_pedal"),
    "pianoforte": ("soft_pedal", "celeste_pedal", "rattle_pedal", "sustain_pedal"),
    "besendorfer": ("soft_pedal", "rattle_pedal", "sostenuto_pedal", "sustain_pedal"),
}

# Instrument families: widget skin (the colors of the native GUI), pedals and extra controls ("mallet": mallet
# bounce, "harpsichord": registers, "clavinet": pickups, "guitar": guitar mode)
PT_INSTRUMENTS = {}
for _skin, _pedals, _extras, _names in (
    ("grand", "piano", (), (
        "Grand Steinway D (New York)", "Grand Steinway D (Hamburg)", "Grand Steinway B", "Grand Shigeru Kawai SK-EX",
        "Grand Bösendorfer 280VC", "Grand C. Bechstein DG", "Grand Ant. Petrof", "Grand Petrof Mistral",
        "Grand Grotrian", "Grand Blüthner", "Grand YC5", "Grand K2")),
    ("grand", "steingraeber", (), ("Grand Steingraeber",)),
    ("grand", "upright", (), ("Upright U4",)),
    ("tines", "piano", (), ("Vintage Tines MKII", "Vintage Tines MKI", "Vintage Reeds")),
    ("hohner", "piano", (), ("Pianet N", "Pianet T", "Electra-Piano")),
    ("hohner", "clavinet", ("clavinet",), ("Clavinet D6",)),
    ("syngular", "piano", (), ("Syngular",)),
    ("vibes", "mallets", ("mallet",), ("Vibraphone V-B", "Vibraphone V-M")),
    ("wood", "mallets", ("mallet",), ("Celesta", "Glockenspiel", "Toy Piano", "Kalimba")),
    ("marimba", "mallets", ("mallet",), ("Marimba", "Xylophone")),
    ("steelpan", "mallets", ("mallet",), ("Steel Drum", "Spacedrum", "Hand Pan", "Tank Drum")),
    ("guitar", "strings", ("guitar",), ("Classical Guitar",)),
    ("harp", "strings", (), ("Concert Harp", "Celtic Harp", "Triple Harp")),
    ("historical", "harpsichord", ("harpsichord",), (
        "H. Ruckers II Harpsichord", "J. Salodiensis Virginal (1600)", "G. Giusti Harpsichord (1680)")),
    ("historical", "pianoforte", (), ("J. Weimes Pianoforte (1808)",)),
    ("historical", "besendorfer", (), ("I. Besendorfer (1829)",)),
    ("historical", "piano", (), (
        "Ph. Schmidt Square (1780)", "NY Steinway Square (1858)", "J. Dohnal (1795)", "S. Erard (1849)",
        "J.B. Streicher (1852)", "J. Broadwood (1796)", "I. Pleyel (1835)", "J. Frenzel (1841)",
        "C. Bechstein (1899)")),
):
    for _name in _names:
        PT_INSTRUMENTS[_name] = (_skin, _pedals, _extras)

# Same for instruments that aren't in the table (new ones), by Pianoteq's class of instruments
PT_CLASSES = {
    "Acoustic Piano": ("grand", "piano", ()),
    "Electric Piano": ("tines", "piano", ()),
    "Chromatic Percussion": ("vibes", "mallets", ("mallet",)),
    "Steelpan": ("steelpan", "mallets", ("mallet",)),
    "Guitar": ("guitar", "strings", ("guitar",)),
    "Piano Predecessor": ("historical", "harpsichord", ()),
    "Historical Piano": ("historical", "piano", ()),
}
PT_DEFAULT_INSTRUMENT = ("grand", "piano", ())

# Pedals that act as such but are named differently in the native GUI
PT_PEDAL_NAMES = {"lute_stop_pedal": "Buff Stop Pedal"}

# Effects of the 3 effect slots. A slot's parameters are named "Eff <slot> <code><param>" by Pianoteq, according to
# the effect it has loaded (and "Eff <slot> Param <n>" when it doesn't use them).
# Effect code => (effect name, {parameter code: name}). The parameters are shown in the order of Pianoteq's.
PT_FX_TYPES = {
    "Del": ("Delay", {"Mix": "Mix", "Time": "Time", "Fb": "Feedback", "Tone": "Tone", "Pol": "+/-", "Ping": "Ping-pong"}),
    "PEQ": ("EQ", {"1F": "Freq 1", "1G": "Gain 1", "1Q": "Q 1", "1T": "Shape 1",
                   "2F": "Freq 2", "2G": "Gain 2", "2Q": "Q 2", "2T": "Shape 2"}),
    "Trem": ("Tremolo", {"Rate": "Rate", "Dept": "Depth", "Mono": "Mono", "LfoSh": "Shape", "LfoSk": "Skew"}),
    "Chor": ("Chorus", {"Mix": "Mix", "Rate": "Rate", "Dept": "Depth", "Spac": "Stereo"}),
    "Wah": ("Wah", {"Mix": "Mix", "Pedal": "Wah", "Thr": "Sensitivity", "Rate": "Rate", "Dep": "Depth"}),
    "Flan": ("Flanger", {"Mix": "Mix", "Del": "Delay", "Rate": "Rate", "Dept": "Depth", "Fb": "Feedback",
                         "Spac": "Stereo"}),
    "Pha": ("Phaser", {"Mix": "Mix", "Pedal": "Phasing", "Rate": "Rate", "Int": "Intensity", "Fb": "Feedback",
                       "Spr": "Spread", "Stg": "Stages"}),
    "Cb": ("Amp", {"Mix": "Mix", "TLow": "Bass", "TMed": "Mid", "TTrb": "Treble", "Drv": "Drive"}),
}
PT_FX_PARAM_RE = re.compile(r"^Eff (\d) (" + "|".join(PT_FX_TYPES) + r"|Fuzz|Comp)(.+)$")

# Values as Pianoteq shows them: parameter => (unit, text of the value at 0, 1/16, 2/16 ... 1 of its range)
# (sampled with Pianoteq's JSON-RPC API, as it doesn't tell how a normalized value is shown)
PT_SCALES = {
    "volume": ("dB", "Off -42.8 -26.5 -23.8 -21.0 -18.2 -15.5 -12.7 -10.0 -7.2 -4.5 -1.7 +1.0 +3.8 +6.5 +9.3 +12.0"),
    "dynamics": ("dB", "1 7 13 20 26 32 38 44 50 57 63 69 75 81 88 94 100"),
    "condition": ("", "0 0.12 0.25 0.38 0.50 0.62 0.75 0.88 1.00 2.12 3.25 4.38 5.50 6.62 7.75 8.88 10.00"),
    "post_effect_gain": ("dB", "-12.0 -10.5 -9.0 -7.5 -6.0 -4.5 -3.0 -1.5 0 +1.5 +3.0 +4.5 +6.0 +7.5 +9.0 +10.5 +12.0"),
    "diapason": ("Hz", "20.0 145.0 268.5 389.8 422.0 430.8 434.5 437.5 440.0 442.5 445.5 449.2 458.5 518.6 776.8 1817.5 3380.0"),
    "pitch_bend": ("cents", "-4800 -4200 -3600 -3000 -2400 -1800 -1200 -600 0 +600 +1200 +1800 +2400 +3000 +3600 +4200 +4800"),
    "aftertouch": ("", "0 0.06 0.12 0.19 0.25 0.31 0.38 0.44 0.50 0.56 0.62 0.69 0.75 0.81 0.88 0.94 1.00"),
    "mute": ("", "0 0.06 0.12 0.19 0.25 0.31 0.38 0.44 0.50 0.56 0.62 0.69 0.75 0.81 0.88 0.94 1.00"),
    "damper_noise": ("dB", "Off -48 -35 -26 -19 -14 -9 -4 0 +4 +7 +10 +13 +16 +19 +22 +24"),
    "pedal_noise": ("dB", "Off -49 -36 -27 -20 -14 -9 -4 0 +4 +7 +11 +14 +17 +20 +22 +25"),
    "key_release_noise": ("dB", "Off -49 -36 -27 -20 -14 -9 -4 0 +4 +7 +11 +14 +17 +20 +22 +25"),
    "bounce_delay": ("ms", "50.00 50.03 50.38 51.75 55.16 61.94 73.72 92.36 120.00 159.03 212.08 281.98 371.84 484.94 624.81 795.18 1000.00"),
    "bounce_sync_speed": ("", "16d 16 8d 8t 4 2d 2 1d 1t 1/2 1/4d 1/4 1/8d 1/8t 1/16 1/32d 1/32t"),
    "bounce_velocity_sensitivity": ("%", "0 6 12 19 25 31 38 44 50 56 62 69 75 81 88 94 100"),
    "bounce_delay_loss": ("%", "0 1 1 2 3 4 5 7 10 14 19 26 35 46 61 78 100"),
    "bounce_velocity_loss": ("%", "0 1 2 3 5 8 11 15 20 26 33 41 50 61 72 86 100"),
    "bounce_humanization": ("%", "0 6 12 19 25 31 38 44 50 56 62 69 75 81 88 94 100"),
    "nfx_lfo_rate": ("Hz", "0 0.62 1.25 1.88 2.50 3.12 3.75 4.38 5.00 7.50 10.00 12.50 15.00 17.50 20.00 22.50 25.00"),
    "nfx_lfo_shape": ("", "0 0.12 0.25 0.38 0.50 0.62 0.75 0.88 1.00 1.12 1.25 1.38 1.50 1.62 1.75 1.88 2.00"),
    "nfx_lfo_skew": ("", "-1.00 -0.88 -0.75 -0.62 -0.50 -0.38 -0.25 -0.12 0 +0.12 +0.25 +0.38 +0.50 +0.62 +0.75 +0.88 +1.00"),
    "nfx_lfo_phase": ("°", "0 22 45 68 90 112 135 158 180 202 225 248 270 292 315 338 360"),
    "nfx_onset_duration": ("s", "0 0.31 0.62 0.94 1.25 1.56 1.88 2.19 2.50 2.81 3.12 3.44 3.75 4.06 4.38 4.69 5.00"),
    "nfx_vibrato": ("cents", "0 2 3 5 6 8 9 11 12 14 16 19 22 30 53 77 100"),
    "nfx_vibrato_offset": ("", "-1.00 -0.88 -0.75 -0.62 -0.50 -0.38 -0.25 -0.12 0 +0.12 +0.25 +0.38 +0.50 +0.62 +0.75 +0.88 +1.00"),
    "nfx_tremolo_depth": ("dB", "0 0.08 0.40 1.03 2.00 3.36 5.13 7.33 10.00 13.15 16.79 20.95 25.64 30.87 36.67 43.04 50.00"),
    "nfx_tremolo_phase": ("°", "0 22 45 68 90 112 135 158 180 202 225 248 270 292 315 338 360"),
    "attack_envelope": ("", "0 0.0040 0.0156 0.0458 0.1080 0.2174 0.3905 0.6451 1.0000 1.4750 2.0908 2.8689 3.8317 5.0022 6.4041 8.0617 10.0000"),
    "virtuosity": ("", "0 0.06 0.12 0.19 0.25 0.31 0.38 0.44 0.50 0.56 0.62 0.69 0.75 0.81 0.88 0.94 1.00"),
    "guitar_legato": ("", "0 0 0 0 0 0 0 0 1.00 1.00 1.00 1.00 1.00 1.00 1.00 1.00 2.00"),
    "guitar_body": ("", "0 0.06 0.12 0.19 0.25 0.31 0.38 0.44 0.50 0.56 0.62 0.69 0.75 0.81 0.88 0.94 1.00"),
    "clavinet_low_mic": ("", "-1.00 -0.88 -0.75 -0.62 -0.50 -0.38 -0.25 -0.12 0 +0.12 +0.25 +0.38 +0.50 +0.62 +0.75 +0.88 +1.00"),
    "clavinet_high_mic": ("", "-1.00 -0.88 -0.75 -0.62 -0.50 -0.38 -0.25 -0.12 0 +0.12 +0.25 +0.38 +0.50 +0.62 +0.75 +0.88 +1.00"),
    "reverb_duration": ("s", "0 0.13 0.32 0.55 0.80 1.07 1.37 1.68 2.00 2.34 2.69 3.05 3.42 3.80 4.19 4.59 5.00"),
    "reverb_mix": ("dB", "Off -43.8 -37.5 -31.2 -25.0 -18.8 -12.5 -6.2 0 +6.2 +12.5 +18.8 +25.0 +31.2 +37.5 +43.8 +50.0"),
    "room_dimensions": ("m", "5.00 7.81 10.62 13.44 16.25 19.06 21.88 24.69 27.50 30.31 33.12 35.94 38.75 41.56 44.38 47.19 50.00"),
    "reverb_pre_delay": ("s", "0 0.001 0.004 0.008 0.013 0.020 0.029 0.038 0.050 0.063 0.078 0.094 0.112 0.132 0.153 0.176 0.200"),
    "reverb_early_reflections": ("dB", "-20.0 -17.5 -15.0 -12.5 -10.0 -7.5 -5.0 -2.5 0 +2.5 +5.0 +7.5 +10.0 +12.5 +15.0 +17.5 +20.0"),
    "reverb_tone": ("", "-1.00 -0.88 -0.75 -0.62 -0.50 -0.38 -0.25 -0.12 0 +0.12 +0.25 +0.38 +0.50 +0.62 +0.75 +0.88 +1.00"),
    "limiter_sharpness": ("", "0 0.12 0.25 0.38 0.50 0.62 0.75 0.88 1.00 1.12 1.25 1.38 1.50 1.62 1.75 1.88 2.00"),
    "limiter_threshold": ("dB", "-25 -23 -22 -20 -19 -17 -16 -14 -12 -11 -9 -8 -6 -5 -3 -2 0"),
    "limiter_gain": ("dB", "-30 -28 -26 -23 -21 -19 -16 -14 -12 -10 -8 -5 -3 -1 +2 +4 +6"),
    "DelMix": ("%", "0 6 12 19 25 31 38 44 50 56 62 69 75 81 88 94 100"),
    "DelTime": ("ms", "1 9 23 43 70 104 145 194 250 314 387 468 557 654 761 876 1000"),
    "DelFb": ("%", "0 6 12 19 25 31 38 44 50 56 62 69 75 81 88 94 100"),
    "DelTone": ("", "-1.00 -0.88 -0.75 -0.62 -0.50 -0.38 -0.25 -0.12 0 +0.12 +0.25 +0.38 +0.50 +0.62 +0.75 +0.88 +1.00"),
    "DelPol": ("", "Off Off Off Off Off Off Off Off On On On On On On On On On"),
    "DelPing": ("", "Off Off Off Off Off Off Off Off On On On On On On On On On"),
    "PEQ1F": ("Hz", "40 59 88 131 194 288 427 633 939 1393 2067 3067 4551 6752 10017 14862 22050"),
    "PEQ1G": ("dB", "-25.0 -21.9 -18.8 -15.6 -12.5 -9.4 -6.2 -3.1 0 +3.1 +6.2 +9.4 +12.5 +15.6 +18.8 +21.9 +25.0"),
    "PEQ1Q": ("", "0.01 0.02 0.03 0.06 0.10 0.18 0.32 0.56 1.00 1.78 3.16 5.62 10.00 17.78 31.62 56.23 100.00"),
    "PEQ1T": ("", "Peak Peak High_Pass High_Pass Peak Peak Low_Shelve Low_Shelve High_Shelve High_Shelve High_Shelve Band_Pass Band_Pass Notch Notch Tilt Tilt"),
    "PEQ2F": ("Hz", "40 59 88 131 194 288 427 633 939 1393 2067 3067 4551 6752 10017 14862 22050"),
    "PEQ2G": ("dB", "-25.0 -21.9 -18.8 -15.6 -12.5 -9.4 -6.2 -3.1 0 +3.1 +6.2 +9.4 +12.5 +15.6 +18.8 +21.9 +25.0"),
    "PEQ2Q": ("", "0.01 0.02 0.03 0.06 0.10 0.18 0.32 0.56 1.00 1.78 3.16 5.62 10.00 17.78 31.62 56.23 100.00"),
    "PEQ2T": ("", "Peak Peak High_Pass High_Pass Peak Peak Low_Shelve Low_Shelve High_Shelve High_Shelve High_Shelve Band_Pass Band_Pass Notch Notch Tilt Tilt"),
    "TremRate": ("Hz", "0 0.02 0.11 0.40 1.02 2.11 3.86 6.42 10.00 14.78 20.97 28.78 38.43 50.14 64.15 80.69 100.00"),
    "TremDept": ("dB", "0 0.08 0.40 1.03 2.00 3.36 5.13 7.33 10.00 13.15 16.79 20.95 25.64 30.87 36.67 43.04 50.00"),
    "TremMono": ("", "Off Off Off Off Off Off Off Off On On On On On On On On On"),
    "TremLfoSh": ("", "0 0.12 0.25 0.38 0.50 0.62 0.75 0.88 1.00 1.12 1.25 1.38 1.50 1.62 1.75 1.88 2.00"),
    "TremLfoSk": ("%", "-100 -88 -75 -62 -50 -38 -25 -12 0 +12 +25 +38 +50 +62 +75 +88 +100"),
    "ChorMix": ("%", "0 6 12 19 25 31 38 44 50 56 62 69 75 81 88 94 100"),
    "ChorRate": ("Hz", "0.01 0.04 0.07 0.11 0.18 0.28 0.44 0.67 1.00 1.44 2.02 2.77 3.71 4.87 6.29 7.99 10.00"),
    "ChorDept": ("%", "0 6 12 19 25 31 38 44 50 56 62 69 75 81 88 94 100"),
    "ChorSpac": ("%", "0 6 12 19 25 31 38 44 50 56 62 69 75 81 88 94 100"),
    "WahMix": ("%", "0 6 12 19 25 31 38 44 50 56 62 69 75 81 88 94 100"),
    "WahPedal": ("", "0 0.06 0.12 0.19 0.25 0.31 0.38 0.44 0.50 0.56 0.62 0.69 0.75 0.81 0.88 0.94 1.00"),
    "WahThr": ("dB", "-32.00 -30.00 -28.00 -26.00 -24.00 -22.00 -20.00 -18.00 -16.00 -14.00 -12.00 -10.00 -8.00 -6.00 -4.00 -2.00 Off"),
    "WahRate": ("Hz", "Off 0.05 0.11 0.20 0.33 0.55 0.87 1.34 2.00 2.89 4.06 5.56 7.45 9.77 12.60 15.98 20.00"),
    "WahDep": ("%", "0 6 12 19 25 31 38 44 50 56 62 69 75 81 88 94 100"),
    "FlanMix": ("%", "0 6 12 19 25 31 38 44 50 56 62 69 75 81 88 94 100"),
    "FlanDel": ("ms", "0 0.75 1.50 2.25 3.00 3.75 4.50 5.25 6.00 6.75 7.50 8.25 9.00 9.75 10.50 11.25 12.00"),
    "FlanRate": ("Hz", "0.01 0.04 0.07 0.11 0.18 0.28 0.44 0.67 1.00 1.44 2.02 2.77 3.71 4.87 6.29 7.99 10.00"),
    "FlanDept": ("%", "0 6 12 19 25 31 38 44 50 56 62 69 75 81 88 94 100"),
    "FlanFb": ("%", "0 6 12 19 25 31 38 44 50 56 62 69 75 81 88 94 100"),
    "FlanSpac": ("%", "0 6 12 19 25 31 38 44 50 56 62 69 75 81 88 94 100"),
    "CbMix": ("%", "0 3 5 8 10 12 15 17 20 30 40 50 60 70 80 90 100"),
    "CbTLow": ("", "-1.00 -0.88 -0.75 -0.62 -0.50 -0.38 -0.25 -0.12 0 +0.12 +0.25 +0.38 +0.50 +0.62 +0.75 +0.88 +1.00"),
    "CbTMed": ("", "-1.00 -0.88 -0.75 -0.62 -0.50 -0.38 -0.25 -0.12 0 +0.12 +0.25 +0.38 +0.50 +0.62 +0.75 +0.88 +1.00"),
    "CbTTrb": ("", "-1.00 -0.88 -0.75 -0.62 -0.50 -0.38 -0.25 -0.12 0 +0.12 +0.25 +0.38 +0.50 +0.62 +0.75 +0.88 +1.00"),
    "CbDrv": ("dB", "-30.00 -26.25 -22.50 -18.75 -15.00 -11.25 -7.50 -3.75 0 +3.75 +7.50 +11.25 +15.00 +18.75 +22.50 +26.25 +30.00"),
    "PhaMix": ("%", "0 6 12 19 25 31 38 44 50 56 62 69 75 81 88 94 100"),
    "PhaPedal": ("", "0 0.06 0.12 0.19 0.25 0.31 0.38 0.44 0.50 0.56 0.62 0.69 0.75 0.81 0.88 0.94 1.00"),
    "PhaRate": ("Hz", "0 0.05 0.11 0.20 0.33 0.55 0.87 1.34 2.00 2.89 4.06 5.56 7.45 9.77 12.60 15.98 20.00"),
    "PhaInt": ("%", "0 6 12 19 25 31 38 44 50 56 62 69 75 81 88 94 100"),
    "PhaFb": ("%", "0 6 12 19 25 31 38 44 50 56 62 69 75 81 88 94 100"),
    "PhaSpr": ("", "0 0.06 0.12 0.19 0.25 0.31 0.38 0.44 0.50 0.56 0.62 0.69 0.75 0.81 0.88 0.94 1.00"),
    "PhaStg": ("", "2.00 4.38 6.75 9.12 11.50 13.88 16.25 18.62 21.00 23.38 25.75 28.12 30.50 32.88 35.25 37.62 40.00"),
    "mic_volume": ("dB", "Off -49.5 -39.0 -28.5 -18.0 -15.0 -12.0 -9.0 -6.0 -4.5 -3.0 -1.5 0 +1.5 +3.0 +4.5 +6.0"),
    "mic_pan": ("", "-1.00 -0.88 -0.75 -0.62 -0.50 -0.38 -0.25 -0.12 0 +0.12 +0.25 +0.38 +0.50 +0.62 +0.75 +0.88 +1.00"),
}
PT_SCALES = {k: (v[0], [t.replace("_", " ") for t in v[1].split()]) for k, v in PT_SCALES.items()}


# ------------------------------------------------------------------------------
# Pianoteq module helper functions
# ------------------------------------------------------------------------------


# True if pianoteq binary is installed. Fixes symlink if broken
def check_pianoteq_binary():
    if os.path.islink(PIANOTEQ_BINARY) and not os.access(PIANOTEQ_BINARY, os.X_OK):
        os.remove(PIANOTEQ_BINARY)

    if not os.path.isfile(PIANOTEQ_BINARY):
        try:
            os.symlink(PIANOTEQ_SW_DIR + "/Pianoteq 6 STAGE", PIANOTEQ_BINARY)
        except:
            return False

    if os.path.isfile(PIANOTEQ_BINARY) and os.access(PIANOTEQ_BINARY, os.X_OK):
        return True
    else:
        return False


# Get {'version_str', 'version', 'api', 'multicore', 'trial', 'product', 'name', 'jackname'} from pianoteq binary
def get_pianoteq_binary_info():
    info = {
        'version_str': '',
        'version': [0, 0, 0],
        'api': False,
        'multicore': '1',
        'trial': True,
        'product': '',
        'name': 'Pianoteq',
        'jackname': 'Pianoteq'
    }
    if check_pianoteq_binary():
        version_pattern = re.compile(r" version ([0-9]+\.[0-9]+\.[0-9]+)", re.IGNORECASE)
        stage_pattern = re.compile(" stage ", re.IGNORECASE)
        pro_pattern = re.compile(" pro ", re.IGNORECASE)
        trial_pattern = re.compile(" trial ", re.IGNORECASE)
        proc = Popen([PIANOTEQ_BINARY, "--version"], stdout=PIPE)
        for line in proc.stdout:
            l = line.rstrip().decode("utf-8")
            m = version_pattern.search(l)
            if m:
                # Get version info
                info['version_str'] = m.group(1)
                info['version'] = list(map(int, str(info['version_str']).split(".")))
                if info['version'][0] > 7 or info['version'][0] == 7 and info['version'][1] >= 5:
                    info['api'] = True
                else:
                    info['api'] = False
                if info['version'][0] == 6 and info['version'][1] == 0:
                    # Pianoteq 6.0 only offers multicore rendering on/off
                    info['multicore'] = '1'
                else:
                    info['multicore'] = '2'
                if info['version'][0] == 6 and info['version'][1] < 5:
                    info['jackname'] = "Pianoteq{}{}".format(info['version'][0], info['version'][1])
                # Get trial info
                m = trial_pattern.search(l)
                if m:
                    info['trial'] = True
                else:
                    info['trial'] = False
                # Get product info
                m = stage_pattern.search(l)
                if m:
                    info['product'] = "STAGE"
                else:
                    m = pro_pattern.search(l)
                    if m:
                        info['product'] = "PRO"
                    else:
                        info['product'] = "STANDARD"
        if info['product']:
            info['name'] += ' {}'.format(info['product'])
        if info['trial']:
            info['name'] += " (Demo)"
        if info['version_str']:
            info['name'] += " {}".format(info['version_str'])
        if info['product'] == "STANDARD":
            lkey = get_pianoteq_config_value('LKey')
            if len(lkey) > 0:
                lkey_product_pattern = re.compile(r" Pianoteq \d* (\w*)")
                m = lkey_product_pattern.search(lkey[0])
                if m:
                    info['product'] = m.group(1).upper()
    return info


def get_pianoteq_config_value(key):
    values = []
    if os.path.isfile(PIANOTEQ_CONFIG_FILE):
        root = ElementTree.parse(PIANOTEQ_CONFIG_FILE)
        for xml_value in root.iter("VALUE"):
            try:
                if xml_value.attrib['name'] == key:
                    values = xml_value.attrib['val'].split(';')
            except Exception as e:
                logging.warning(
                    f"Can't parse value for '{key}' from pianoteq config file '{PIANOTEQ_CONFIG_FILE}' => {e}")
    return values


def create_pianoteq_config():
    if not os.path.isfile(PIANOTEQ_CONFIG_FILE) or not os.stat(PIANOTEQ_CONFIG_FILE).st_size:
        logging.debug("Pianoteq configuration does not exist. Creating one...")
        if not os.path.exists(PIANOTEQ_CONFIG_DIR):
            os.makedirs(PIANOTEQ_CONFIG_DIR)
        info = get_pianoteq_binary_info()
        try:
            shutil.copy("{}/Pianoteq{}{} {}.prefs".format(PIANOTEQ_CONFIG_DIR,
                                                          info['version'][0], info['version'][1], info['product']),
                        PIANOTEQ_CONFIG_FILE)
        except:
            try:
                shutil.copy("{}/Pianoteq{}{}.prefs".format(PIANOTEQ_CONFIG_DIR,
                                                           info['version'][0], info['version'][1]),
                            PIANOTEQ_CONFIG_FILE)
            except:
                shutil.copy(os.environ.get('ZYNTHIAN_DATA_DIR', "/zynthian/zynthian-data") +
                            "/pianoteq/Pianoteq.prefs", PIANOTEQ_CONFIG_FILE)


def fix_pianoteq_config(samplerate):
    if os.path.isfile(PIANOTEQ_CONFIG_FILE):
        info = get_pianoteq_binary_info()

        try:
            rate_limit_flag = int(os.environ.get('ZYNTHIAN_PIANOTEQ_LIMIT_RATE', "1"))
        except:
            logging.error("Bad config value for sample rate limit flag")
            rate_limit_flag = 1

        internal_sr = samplerate
        if rate_limit_flag:
            while internal_sr > 24000:
                internal_sr = internal_sr / 2

        try:
            voice_limit = int(os.environ.get('ZYNTHIAN_PIANOTEQ_VOICE_LIMIT', "32"))
        except:
            logging.error("Bad config value for voice limit")
            voice_limit = 32

        try:
            cpu_overload_detection = int(os.environ.get('ZYNTHIAN_PIANOTEQ_CPU_OVERLOAD_DETECTION', "1"))
        except:
            logging.error("Bad config value for CPU overload detection flag")
            cpu_overload_detection = 1

        try:
            tree = ElementTree.parse(PIANOTEQ_CONFIG_FILE)
            root = tree.getroot()
            filter_nodes = []
            audio_setup_node = None
            midi_setup_node = None
            crash_node = None
            for xml_value in root.iter("VALUE"):
                if xml_value.attrib['name'] == 'engine_rate':
                    xml_value.set('val', str(internal_sr))
                elif xml_value.attrib['name'] == 'voices':
                    xml_value.set('val', str(voice_limit))
                elif xml_value.attrib['name'] == 'multicore':
                    xml_value.set('val', info['multicore'])
                elif xml_value.attrib['name'] == 'cpu_overload_detection':
                    xml_value.set('val', str(cpu_overload_detection))
                elif xml_value.attrib['name'] == 'midiArchiveEnabled':
                    xml_value.set('val', '0')
                elif xml_value.attrib['name'] == 'audio-setup':
                    audio_setup_node = xml_value
                elif xml_value.attrib['name'] == 'midi-setup':
                    midi_setup_node = xml_value
                elif xml_value.attrib['name'] == 'crash_detect':
                    crash_node = xml_value
                elif xml_value.attrib['name'].startswith('filter-state-'):
                    filter_nodes.append(xml_value)

            for node in filter_nodes:
                # Remove last state to avoid crash at startup
                root.remove(node)

            if audio_setup_node:
                logging.debug("Fixing Audio Setup")
                for devicesetup in audio_setup_node.iter('DEVICESETUP'):
                    devicesetup.set('deviceType', 'JACK')
                    devicesetup.set('audioOutputDeviceName', 'Auto-connect OFF')
                    devicesetup.set('audioInputDeviceName', 'Auto-connect OFF')
                    devicesetup.set('audioDeviceRate', str(samplerate))
                    devicesetup.set('forceStereo', '0')
            else:
                logging.debug("Creating new Audio Setup")
                value = ElementTree.Element('VALUE')
                value.set('name', 'audio-setup')
                devicesetup = ElementTree.SubElement(value, 'DEVICESETUP')
                devicesetup.set('deviceType', 'JACK')
                devicesetup.set('audioOutputDeviceName', 'Auto-connect OFF')
                devicesetup.set('audioInputDeviceName', 'Auto-connect OFF')
                devicesetup.set('audioDeviceRate', str(samplerate))
                devicesetup.set('forceStereo', '0')
                root.append(value)

            if midi_setup_node:
                logging.debug("Fixing MIDI Setup ")
                for midisetup in midi_setup_node.iter('midi-setup'):
                    midisetup.set('listen-all', '0')
            else:
                logging.debug("Creating new MIDI Setup")
                value = ElementTree.Element('VALUE')
                value.set('name', 'midi-setup')
                midisetup = ElementTree.SubElement(value, 'midi-setup')
                midisetup.set('listen-all', '0')
                root.append(value)

            if crash_node is not None:
                if crash_node.attrib['val']:
                    logging.warning("Pianoteq detected previous crash ({})".format(crash_node.attrib['val']))
                    crash_node.attrib['val'] = ''

            tree.write(PIANOTEQ_CONFIG_FILE)

        except Exception as e:
            logging.error("Fixing Pianoteq config failed: {}".format(e))
            return format(e)


def read_pianoteq_midi_mapping(file):
    result = {}
    with open(file, "rb") as f:
        data = f.read()
    if len(data) < 40:
        logging.error(f"Bad Format! Short read: {len(data)}")
        return result
    if struct.unpack("<I", data[0:4])[0] != 954245913:
        logging.error(f"Bad Format! Wrong magic header number: {struct.unpack('<I', data[0:4])[0]}")
        return result
    payload_len = struct.unpack("<i", data[4:8])[0]
    if payload_len + 8 != len(data):
        logging.error("Bad Format! Wrong length")
    pos = 8

    if get_pianoteq_binary_info()["version"][0] < 8:
        header = ["Flag 1", "Notes Channel", "Notes Transposition",
                  "Dialect", "MIDI Tuning", "Map length"]
    else:
        header = ["Flag 1", "Notes Channel", "Notes Transposition",
                  "Flag 2", "Flag 3", "Dialect", "MIDI Tuning", "Map length"]

    for key in header:
        result[key] = struct.unpack("<i", data[pos:pos + 4])[0]
        pos += 4
    result["map"] = {}
    while pos < len(data):
        logging.debug(f"Get data at {pos}")
        flag = struct.unpack("<i", data[pos:pos + 4])[0]
        pos += 4  # What is this extra flag?
        trigger_len = struct.unpack("<i", data[pos:pos + 4])[0]
        pos += 4
        trigger_str = data[pos:pos + trigger_len].decode()
        pos += trigger_len
        action_len = struct.unpack("<i", data[pos:pos + 4])[0]
        pos += 4
        action_str = data[pos:pos + action_len].decode()
        pos += action_len
        result["map"][trigger_str] = [action_str, flag]
    return result


def write_pianoteq_midi_mapping(config, file):
    data = bytes([25, 163, 224, 56, 0, 0, 0, 0])

    if get_pianoteq_binary_info()["version"][0] < 8:
        header = {"Flag 1": 4, "Notes Channel": -1,
                  "Notes Transposition": 0, "Dialect": 0, "MIDI Tuning": 0}
    else:
        header = {"Flag 1": 6, "Notes Channel": -1, "Notes Transposition": 0,
                  "Flag 2": -1, "Flag 3": -1, "Dialect": 0, "MIDI Tuning": 0}

    for key, val in header.items():
        if key in config:
            data += struct.pack("<i", config[key])
        else:
            data += struct.pack("<i", val)
    data += struct.pack("i", len(config["map"]))
    for key, val in config["map"].items():
        data += struct.pack("<i", val[1])
        data += struct.pack("<i", len(key))
        data += key.encode()
        data += struct.pack("<i", len(val[0]))
        data += val[0].encode()
    # Don't write the same data to disk
    try:
        with open(file, "rb") as f:
            current_data = f.read()
        if current_data[8:] == data[8:]:
            return
    except:
        pass
    with open(file, "wb") as f:
        l = f.write(data)
        f.seek(4)
        f.write(struct.pack("i", l - 8))


def save_midi_mapping(file):
    data = {"map": {}}
    busy_cc = {}

    def get_next_free_cc(cc):
        cc += 1
        while cc in busy_cc:
            cc += 1
        return cc

    # First, map controllers with specific cc
    for parconf in pt_ctrl_map.values():
        try:
            cc = parconf[5]
            if cc is not None and isinstance(cc, int) and 1 < cc < 128:
                busy_cc[cc] = True
                data["map"][f"Controller {cc}"] = [f"{{SetParameter|3|{parconf[0]}|0:1}}", 1]
                #logging.debug(f"Hardcoded Mapping {parconf[0]} => CC#{cc}")
        except:
            pass
    # Next, rest of controllers
    cc = 0
    for parconf in pt_ctrl_map.values():
        if parconf[5] is None:
            cc = get_next_free_cc(cc)
            if 0 < cc < 128:
                parconf[5] = cc
                busy_cc[cc] = True
                data["map"][f"Controller {cc}"] = [f"{{SetParameter|3|{parconf[0]}|0:1}}", 1]
                #logging.debug(f"Mapping {parconf[0]} => CC#{cc}")
    # Pitch bending
    data["map"]["Pitch Bend"] = ["{SetParameter|3|PBend|0.458333:0.541667}", 1]
    # Write MIDI map to file
    write_pianoteq_midi_mapping(data, file)


# ------------------------------------------------------------------------------
# Pianoteq module constants & parameter configuration/initialization
# ------------------------------------------------------------------------------

PIANOTEQ_SW_DIR = os.environ.get('ZYNTHIAN_SW_DIR', '/zynthian/zynthian-sw') + '/pianoteq'
PIANOTEQ_BINARY = PIANOTEQ_SW_DIR + '/pianoteq'
PIANOTEQ_CONFIG_DIR = os.path.expanduser('~') + '/.config/Modartt'
PIANOTEQ_DATA_DIR = os.path.expanduser('~') + '/.local/share/Modartt/Pianoteq'
PIANOTEQ_ADDON_DIR = PIANOTEQ_DATA_DIR + '/Addons'
PIANOTEQ_MY_PRESETS_DIR = PIANOTEQ_DATA_DIR + '/Presets'
PIANOTEQ_CONFIG_FILE = PIANOTEQ_CONFIG_DIR + '/Pianoteq.prefs'
PIANOTEQ_MIDIMAPPINGS_DIR = PIANOTEQ_DATA_DIR + '/MidiMappings'


# ------------------------------------------------------------------------------
# Pianoteq Engine Class
# ------------------------------------------------------------------------------


class zynthian_engine_pianoteq(zynthian_engine):
    # ---------------------------------------------------------------------------
    # Config variables
    # ---------------------------------------------------------------------------

    # Must assign here to avoid common (zynthian_engine class) instances being used
    # Standard MIDI Controllers
    _ctrls = []

    # Controller Screens
    _ctrl_screens = []

    # ----------------------------------------------------------------------------
    # Initialization
    # ----------------------------------------------------------------------------

    def __init__(self, zyngui=None, update_presets_cache=False):
        super().__init__(zyngui)
        self.info = get_pianoteq_binary_info()
        self.name = 'Pianoteq'
        self.nickname = "PT"
        self.jackname = self.info['jackname']

        self.show_demo = True
        self.command_prompt = None
        self.preset = ['', '', '', '']
        self.params = {}

        # Widget: skin and tabs of control pages relevant for the loaded instrument (see zynthian_widget_pianoteq)
        self.custom_gui_fpath = f"{self.ui_dir}/zyngui/zynthian_widget_pianoteq.py"
        help_dir = os.environ.get('ZYNTHIAN_HELP_DIR', "/zynthian/zynthian-help")
        self.custom_gui_help_fpath = f"{help_dir}/common/pianoteq.html"
        self.ui_skin = PT_DEFAULT_INSTRUMENT[0]
        self.ui_tabs = []
        self.ui_version = 0
        self.instrument_class = {}   # Pianoteq's class of each instrument
        self.fx_keys = {}            # Effect parameters => key of their scale in PT_SCALES

        create_pianoteq_config()
        save_midi_mapping(f"{PIANOTEQ_MIDIMAPPINGS_DIR}/zynthian.ptm")

        self.command = f"{PIANOTEQ_BINARY} --prefs {PIANOTEQ_CONFIG_FILE} --midimapping zynthian"
        if self.info['api']:
            self.command += f" --serve {ServerPort['pianoteq_rpc']}"
        if not self.config_remote_display():
            self.command += " --headless"

        self.start()

    def start(self):
        if self.proc:
            return
        logging.info("Starting Engine {}".format(self.name))
        try:
            sr = self.state_manager.get_jackd_samplerate()
        except:
            sr = 48000
        fix_pianoteq_config(sr)
        super().start()  # TODO: Use lightweight Popen - last attempt stopped RPC working
        # Wait for RPC interface to be available or 10s for <7.5 with GUI
        for i in range(10):
            info = self.get_info()
            if info:
                return
            sleep(1)
        self.stop()
        raise Exception("No response from Pianoteq RPC server")

    def stop(self):
        if not self.proc:
            return
        self.rpc('quit')
        if self.proc.isalive():
            self.proc.close(True)
        self.proc = None

    # ---------------------------------------------------------------------------
    # RPC-JSON API
    # ---------------------------------------------------------------------------

    #   Send a RPC request and return the result
    #   method: API method call
    #   params: List of parameters required by API method
    def rpc(self, method, params=None, id=0):
        url = f"http://127.0.0.1:{ServerPort['pianoteq_rpc']}/jsonrpc"
        if params is None:
            params = []
        payload = {
            "method": method,
            "params": params,
            "jsonrpc": "2.0",
            "id": id}
        try:
            result = requests.post(url, json=payload).json()
        except:
            return None
        #logging.debug(f"URL => {url}, payload => {payload}")
        #logging.debug(f"RESULT => {result}")
        return result

    # Get info
    def get_info(self):
        try:
            return self.rpc('getInfo')['result'][0]
        except:
            return None

    #   Load a preset by name
    #   preset_name: Name of preset to load
    #   bank: Name of bank preset resides (builtin presets have no bank)
    #   returns: True on success
    def load_preset(self, preset_name, bank):
        result = self.rpc('loadPreset', {'name': preset_name, 'bank': bank})
        return result and 'error' not in result

    #   Save a preset by name to "zynthian" bank
    #   preset_name: Name of preset to save
    #   Note: Overwrites existing preset if exists
    #   returns: True on success
    def save_preset(self, bank_info, preset_name):
        result = self.rpc('savePreset', {'name': preset_name, 'bank': 'My Presets'})
        return result and 'error' not in result

    def delete_preset(self, bank_info, preset):
        #return self.zynapi_remove_preset(f'{PIANOTEQ_MY_PRESETS_DIR}/{preset[1]}/{preset[0]}.fxp')
        result = self.rpc('deletePreset', {'name': preset[0], 'bank': 'My Presets'})
        return result and 'error' not in result

    def rename_preset(self, bank_info, preset, new_name):
        res = self.zynapi_rename_preset(f'{PIANOTEQ_MY_PRESETS_DIR}/{preset[1]}/{preset[0]}.fxp', new_name)
        sleep(1)
        return res

    #   Get a list of preset names for an instrument
    #   instrument: Name of instrument for which to load presets (default: all instruments)
    #   returns: list of [preset names, pt bank] or None on failure
    def get_presets(self, instrument=None):
        presets = []
        result = self.rpc('getListOfPresets')
        if result is None or 'result' not in result:
            return []
        for preset in result['result']:
            if instrument is None or preset['instr'] == instrument:
                presets.append([preset['name'], preset['bank']])
        return presets

    #   Get a list of groups (classes of instrument)
    #   returns: List of group names or None on failure
    def get_groups(self):
        groups = []
        result = self.rpc('getListOfPresets')
        if result is None or 'result' not in result:
            return None
        for preset in result['result']:
            if preset['class'] not in groups:
                groups.append(preset['class'])
        return groups

    #   Get a list of instruments
    #   group: Name of group to filter instruments (default: all groups)
    #   returns: List of lists [instrument name, licenced (bool)] or None on failure
    def get_instruments(self, group=None):
        instruments = []
        result = self.rpc('getListOfPresets')
        if result and 'result' in result:
            for preset in result['result']:
                self.instrument_class[preset['instr']] = preset['class']
                if (group is None or preset['class'] == group) and [preset['instr'], preset['license_status'] == 'ok'] not in instruments:
                    instruments.append([preset['instr'], preset['license_status'] == 'ok'])
        return instruments

    #   Get a list of parameters for the loaded preset
    #   returns: dictionary of all parameters indexed by parameter id: {name, value}
    #   API is too slow for UX so we don't use this. We use MIDI CC... but that limits quantity of controls.
    def get_params(self):
        params = {}
        result = self.rpc('getParameters')
        if result is None or 'result' not in result:
            return {}
        param_list = list(pt_ctrl_map.keys())
        for param in result['result']:
            id = param['id'].lower().replace(" ", "_").replace(".", "").replace("[", "_").replace("]", "_")
            id = id.replace("-", "_")
            if id[-1] == "_":
                id = id[:-1]
            #logging.debug(f"PARAM {id} INFO =>\n {param}")
            if id in param_list:
                index = param_list.index(id)
                param_options = pt_ctrl_map[id]
                params[id] = {
                    #'name': param['name'],
                    'name': param_options[1],
                    'rpc_name': param['name'],
                    'group': param_options[2],
                    'display_priority': 1000 * param_options[3] - index,
                    'value': param['normalized_value'],
                    'type': param_options[4],
                    'cc': param_options[5]
                }
            else:
                logging.debug(f"Parameter {param['id']} not supported")
        return params

    #   Get a value of a parameter for the loaded preset
    #   param: Parameter id
    #   returns: Normalized value (0.0..1.0)
    def get_param(self, param):
        params = self.get_params()
        if params and param in params:
            return params[param]['value']
        return 0

    #   Set a value of a parameter for the loaded preset
    #   param: Parameter id
    #   value: Normalized value (0.0..1.0)
    #   returns: True on success
    def set_param(self, param, value):
        result = self.rpc('setParameters', {'list': [{'id': param, 'normalized_value': value}]})
        return result and 'error' not in result

    # ---------------------------------------------------------------------------
    # Processor Management
    # ---------------------------------------------------------------------------

    def add_processor(self, processor):
        super().add_processor(processor)
        processor.auto_save_bank = True

    # ---------------------------------------------------------------------------
    # MIDI Channel Management
    # ---------------------------------------------------------------------------

    # ----------------------------------------------------------------------------
    # Bank Managament
    # ----------------------------------------------------------------------------

    def get_bank_list(self, processor=None):
        banks = []  # List of bank info: [uri/uid,?,name,?]
        instruments = self.get_instruments()
        for instrument in instruments:
            if instrument[1]:
                banks.append([instrument[0], None, instrument[0], instrument[1]])
        if self.show_demo:
            banks.append([None, 0, '---- DEMO Instruments ----', None])
            for instrument in instruments:
                if not instrument[1]:
                    banks.append([instrument[0], None, instrument[0], instrument[1]])
        return banks

    def set_bank(self, processor, bank):
        return True

    def get_name(self, processor=None):
        """Get display name, including the loaded instrument (e.g. "Pianoteq Steinway Hamburg")"""

        instrument = None
        if self.preset and self.preset[3]:
            instrument = self.preset[3]
        elif processor and processor.bank_name:
            instrument = processor.bank_name
        if instrument:
            return f"{self.nickname}: {instrument}"
        return self.name

    # ----------------------------------------------------------------------------
    # Preset Managament
    # ----------------------------------------------------------------------------

    def get_display_name(self, preset_name, bank_name):
        """Remove bank name from front of preset display name

        Attributes
        ----------
        preset_name : str
                Name of preset
        bank_name : str
                String to remove from front of display name
        """

        if preset_name.startswith(bank_name):
            display_name = preset_name[len(bank_name):]
        elif preset_name.startswith("NY Steinway D ") or preset_name.startswith("HB Steinway D "):
            display_name = preset_name[14:]
        elif preset_name.startswith("D. Schoffstoss "):
            display_name = preset_name[15:]
        elif preset_name.startswith("Electra "):
            display_name = preset_name[7:]
        else:
            display_name = preset_name
        if display_name.startswith(" - "):
            display_name = display_name[3:]
        if display_name:
            return display_name.strip()
        else:
            return preset_name

    def get_preset_list(self, bank, processor=None):
        # [uri/uid, pt bank, display name,zyn bank (pt instr)]
        presets = []
        result = self.get_presets(bank[2])
        user_presets = False
        stub = bank[0].split(" (")[0]
        if stub.startswith("Grand "):
            stub = stub[6:]
        for preset in result:
            if preset[1]:
                presets.append([preset[0], preset[1], self.get_display_name(preset[0], stub), bank[0]])
                user_presets = True
        if user_presets:
            presets.insert(0, [None, None, 'User Presets', ''])
            presets.append([None, None, 'Factory Presets', ''])
        for preset in result:
            if not preset[1]:
                presets.append([preset[0], preset[1], self.get_display_name(preset[0], stub), bank[0]])
        return presets

    def set_preset(self, processor, preset, preload=False):
        if self.load_preset(preset[0], preset[1]):
            self.preset = preset
            # Controllers and pages for the instrument (it also gets the parameters)
            processor.refresh_controllers()
            if processor.current_screen_index >= len(processor.ctrl_screens_dict):
                processor.current_screen_index = 0

            # Set parameter values
            for param in self.params:
                processor.controllers_dict[param].set_value(self.params[param]['value'], False)

            # Amend output_mode labels depending of the loaded preset
            if self.info['version'][0] < 9:
                if self.preset and self.preset[3] in ['CP-80', 'Vintage Tines MKI', 'Vintage Tines MKII', 'Vintage Reeds W1',
                                    'Clavinet D6', 'Pianet N', 'Pianet T', 'Electra-Piano']:
                    processor.controllers_dict['output_mode'].set_options(
                        {'labels': ['Line out (stereo)', 'Line out (mono)', 'Room mic', 'Binaural']})
                else:
                    processor.controllers_dict['output_mode'].set_options(
                        {'labels': ['Stereophonic', 'Monophonic', 'Microphones', 'Binaural']})

            #logging.debug(f"CONTROLLERS => {processor.controllers_dict}")
            #logging.debug(f"SCREENS => {processor.ctrl_screens_dict}")

            return True
        return False

    def is_preset_user(self, preset):
        return preset[1] != ''

    def preset_exists(self, bank_info, preset_name):
        # Instruments are presented as banks in Zynthian UI but user presets are saved in pianoteq banks
        presets = self.zynapi_get_presets({'name': 'My Presets', 'fullpath': f'{PIANOTEQ_MY_PRESETS_DIR}/My Presets'})
        for preset in presets:
            if preset['name'] == preset_name:
                return True
        return False

    def cmp_presets(self, preset1, preset2):
        try:
            if preset1[0] == preset2[0] and preset1[3] == preset2[3]:
                return True
            else:
                return False
        except:
            return False

    def is_modified(self):
        params = self.get_params()
        for param in params:
            try:
                if self.params[param]['value'] != params[param]['value']:
                    return True
            except:
                return True
        return False

    # ---------------------------------------------------------------------------
    # Controller management
    # ---------------------------------------------------------------------------

    # Get zynthian controllers dictionary:
    def get_controllers_dict(self, processor):
        if processor.controllers_dict is None:
            processor.controllers_dict = {}

        params = self.get_params()
        self.params = params
        for param_id, param_options in params.items():
            options = {
                'processor': processor,
                'name': param_options["name"],
                'short_name': param_options["name"],
                'value': param_options["value"],
                'value_default': param_options["value"],
                'value_min': 0.0,
                'value_max': 1.0,
                'is_integer': False,
                'not_on_gui': False,
                'midi_chan': processor.midi_chan,
                'midi_cc': param_options["cc"],
                'group_symbol': param_options["group"],
                'group_name': param_options["group"],
                'display_priority': param_options["display_priority"]
            }
            if param_id == 'output_mode':
                options['labels'] = ['Stereophonic', 'Monophonic', 'Microphones', 'Binaural']
                options['ticks'] = [0.0, 0.339, 0.67, 1.0]
                pass
            else:
                match param_options['type']:
                    case "pedal":
                        options['labels'] = ['Off', '1/4', '1/2', '3/4', 'On']
                    case "toggle":
                        options['labels'] = ['Off', 'On']
                    case "hiden":
                        options['not_on_gui'] = True

            # TODO Scale Diapason: 220..880Hz, Volume: 0..100 (maybe many parameters to be %)

            if param_id in processor.controllers_dict:
                processor.controllers_dict[param_id].set_options(options)
            else:
                zctrl = zynthian_controller(self, param_id, options)
                processor.controllers_dict[param_id] = zctrl

        if self.get_custom_gui_allow():
            # Only what is relevant for the instrument, as the widget shows it
            self.build_ui(processor, params)
        else:
            # Regenerate CTRL screens
            self.ui_tabs = []
            self.ui_version += 1
            self._ctrl_screens = []
            self.generate_ctrl_screens(processor.controllers_dict)

        return processor.controllers_dict

    # ---------------------------------------------------------------------------
    # Instrument-specific UI: control pages and widget
    # ---------------------------------------------------------------------------

    def get_instrument_name(self):
        """Name of the loaded instrument"""
        if self.preset and self.preset[3]:
            return self.preset[3]
        try:
            return self.get_info()['current_preset']['instrument']
        except Exception:
            return ""

    def get_instrument_info(self, instrument):
        """(skin, pedal set, extras) of an instrument"""
        info = PT_INSTRUMENTS.get(instrument)
        if info is None:
            info = PT_CLASSES.get(self.instrument_class.get(instrument), PT_DEFAULT_INSTRUMENT)
        return info

    def get_fx_slots(self, params):
        """Effects in the effect slots: [(slot, effect name, [(param id, name, scale key)])], for the used slots"""
        slots = []
        self.fx_keys = {}
        for slot in range(1, 4):
            effect = None
            fx_params = []
            for n in range(1, 9):
                param_id = f"effect_{slot}_param_{n}"
                try:
                    m = PT_FX_PARAM_RE.match(params[param_id]['rpc_name'])
                except KeyError:
                    continue
                if not m:
                    continue     # Not used by the effect
                code, pcode = m.group(2), m.group(3)
                names = PT_FX_TYPES.get(code, (code, {}))
                effect = names[0]
                fx_params.append((param_id, names[1].get(pcode, pcode), code + pcode))
                self.fx_keys[param_id] = code + pcode
            if effect:
                slots.append((slot, effect, fx_params))
        return slots

    def build_ui(self, processor, params):
        """Create the control pages of the loaded instrument, grouped in tabs for the widget

        Parameters that don't make sense for the instrument have no page: its pedals, the effects in its slots...
        """
        zctrls = processor.controllers_dict
        instrument = self.get_instrument_name()
        skin, pedal_set, extras = self.get_instrument_info(instrument)
        tabs = []
        screens = []
        names = {}     # New names of controllers

        def add_tab(title, pages):
            tab_pages = []
            for page_title, symbols, kind in pages:
                symbols = [symbol for symbol in symbols if symbol in zctrls]
                if symbols:
                    tab_pages.append((page_title, kind))
                    screens.append([page_title, symbols])
            if tab_pages:
                tabs.append((title, tab_pages))

        # Main
        pedals = [pedal for pedal in PT_PEDAL_SETS[pedal_set] if pedal in zctrls]
        for pedal in pedals:
            names[pedal] = PT_PEDAL_NAMES.get(pedal)
        main = [("Main", ["volume", "dynamics", "condition", "diapason"], None)]
        if "harpsichord" in extras:
            names.update({"harpsichord_register_1": "Lower 8'", "harpsichord_register_2": "Upper 8'",
                          "harpsichord_register_3": "4'"})
            main.append(("Registers", ["harpsichord_register_1", "harpsichord_register_2", "harpsichord_register_3"],
                         None))
        if "clavinet" in extras:
            names.update({"clavinet_low_mic": "Low pickup", "clavinet_high_mic": "High pickup"})
            main.append(("Pickups", ["clavinet_low_mic", "clavinet_high_mic"], None))
        if "guitar" in extras:
            main.append(("Guitar", ["virtuosity", "fret", "guitar_legato", "guitar_easy_fingering"], None))
        main.append(("Pedals", pedals, "pedals"))
        main.append(("Settings", ["pitch_bend", "aftertouch", "reversed_sustain"], None))
        add_tab("Main", main)

        # Action (and mallet bounce)
        action = ["mute", "key_release_noise", "pedal_noise"]
        if "clavinet" in extras:
            names["damper_noise"] = "Hammer stickiness"
            action.append("damper_noise")
        if "guitar" in extras:
            names["pedal_noise"] = "Finger noises"
        pages = [("Action", action, None)]
        if "mallet" in extras:
            pages.append(("Mallet Bounce", ["bounce_switch", "bounce_delay", "bounce_sync", "bounce_sync_speed"], None))
            pages.append(("Bounce 2", ["bounce_velocity_sensitivity", "bounce_delay_loss", "bounce_velocity_loss",
                                       "bounce_humanization"], None))
        add_tab("Action", pages)

        # Note effects
        names.update({
            "nfx_lfo_rate": "Rate", "nfx_onset_duration": "Onset", "nfx_lfo_shape": "Shape", "nfx_lfo_skew": "Skew",
            "nfx_vibrato": "Vibrato depth", "nfx_vibrato_offset": "Vibrato offset",
            "nfx_tremolo_depth": "Tremolo depth", "nfx_tremolo_phase": "Tremolo phase",
            "nfx_lfo_phase": "Phase", "nfx_lfo_phase_locked": "Phase lock", "attack_envelope": "Attack env."})
        add_tab("Notes", [
            ("Modulation", ["nfx_lfo_rate", "nfx_onset_duration", "nfx_lfo_shape", "nfx_lfo_skew"], None),
            ("Vibrato", ["nfx_vibrato", "nfx_vibrato_offset", "nfx_tremolo_depth", "nfx_tremolo_phase"], None),
            ("Phase", ["nfx_lfo_phase", "nfx_lfo_phase_locked", "attack_envelope"], None)])

        # Effects: only the slots the instrument uses
        slots = self.get_fx_slots(params)
        switches = [f"effect_{slot}_switch" for slot, effect, fx_params in slots] + ["equalizer_switch"]
        count = {}
        for slot, effect, fx_params in slots:
            count[effect] = count.get(effect, 0) + 1
        pages = []
        done = {}
        for slot, effect, fx_params in slots:
            title = effect if count[effect] == 1 else f"{effect} {slot}"
            names[f"effect_{slot}_switch"] = title
            if effect == "EQ":
                bands = [[p for p in fx_params if p[1].endswith(" 1")], [p for p in fx_params if p[1].endswith(" 2")]]
                chunks = [(f"{title} Band {i + 1}", band) for i, band in enumerate(bands) if band]
            else:
                chunks = [(title if i == 0 else f"{title} {i + 1}", fx_params[i * 4:(i + 1) * 4])
                          for i in range((len(fx_params) + 3) // 4)]
            for chunk_title, chunk in chunks:
                for param_id, name, key in chunk:
                    names[param_id] = name
                pages.append((chunk_title, [param_id for param_id, name, key in chunk], None))
        names["equalizer_switch"] = "Equalizer"
        add_tab("FX", [("FX Switches", switches, None)] + pages)

        add_tab("Reverb", [
            ("Reverb", ["reverb_switch", "reverb_duration", "reverb_mix", "room_dimensions"], None),
            ("Reverb 2", ["reverb_pre_delay", "reverb_early_reflections", "reverb_tone", "post_effect_gain"], None),
            ("Limiter", ["limiter_switch", "limiter_sharpness", "limiter_threshold", "limiter_gain"], None)])

        mics = range(1, 5)
        for mic in mics:
            for suffix in ("mic_switch", "bus_1_volume", "bus_1_pan"):
                names[f"mic_{mic}_{suffix}"] = f"Mic {mic}"
        add_tab("Mics", [
            ("Mics", [f"mic_{mic}_mic_switch" for mic in mics], None),
            ("Mic Levels", [f"mic_{mic}_bus_1_volume" for mic in mics], None),
            ("Mic Pans", [f"mic_{mic}_bus_1_pan" for mic in mics], None)])

        for symbol, name in names.items():
            if name and symbol in zctrls:
                zctrls[symbol].name = zctrls[symbol].short_name = name

        self._ctrl_screens = screens
        self.ui_skin = skin
        self.ui_tabs = tabs
        self.ui_version += 1

    @staticmethod
    def get_scale_key(zctrl):
        symbol = zctrl.symbol
        if symbol.startswith("mic_"):
            if symbol.endswith("_bus_1_volume"):
                return "mic_volume"
            if symbol.endswith("_bus_1_pan"):
                return "mic_pan"
        return symbol

    def get_scale(self, zctrl):
        """(unit, texts) of the physical values of a controller, or None if they aren't known"""
        return PT_SCALES.get(self.fx_keys.get(zctrl.symbol) or self.get_scale_key(zctrl))

    def get_value_text(self, zctrl):
        """The value of a controller as Pianoteq shows it, with its unit (None if it isn't known)"""
        scale = self.get_scale(zctrl)
        if scale is None:
            return None
        unit, texts = scale
        span = zctrl.value_max - zctrl.value_min
        pos = 16 * min(1.0, max(0.0, (zctrl.value - zctrl.value_min) / span)) if span else 0.0
        i = min(15, int(pos))
        frac = pos - i
        t0, t1 = texts[i], texts[i + 1]
        try:
            v0, v1 = float(t0), float(t1)
        except ValueError:
            # Not a number (Off, types of filters...): the nearest one
            return t0 if frac < 0.5 else t1
        decimals = max(len(t.split(".")[1]) if "." in t else 0 for t in (t0, t1))
        value = v0 + (v1 - v0) * frac
        text = f"{value:+.{decimals}f}" if t0.startswith("+") or t1.startswith("+") else f"{value:.{decimals}f}"
        return f"{text} {unit}" if unit else text

    def get_zero_pos(self, zctrl):
        """Position (0..1) in the range of a controller where its physical value is 0, None if it isn't in it"""
        scale = self.get_scale(zctrl)
        if scale is None:
            return None
        texts = scale[1]
        for i in range(16):
            try:
                v0, v1 = float(texts[i]), float(texts[i + 1])
            except ValueError:
                continue
            if v0 < 0 <= v1:
                return (i + (0 - v0) / (v1 - v0)) / 16
        return None

    def set_custom_gui_allow(self, v):
        super().set_custom_gui_allow(v)
        self.refresh_ui()

    def toggle_custom_gui_allow(self):
        super().toggle_custom_gui_allow()
        self.refresh_ui()

    def refresh_ui(self):
        """Controllers and pages are the instrument's ones with the widget, and all of them without it"""
        for processor in list(self.processors):
            processor.refresh_controllers()
            if processor.current_screen_index >= len(processor.ctrl_screens_dict):
                processor.current_screen_index = 0

    # def send_controller_value(self, zctrl):
    # self.set_param(zctrl.symbol, zctrl.value)

    # ---------------------------------------------------------------------------
    # API methods
    # ---------------------------------------------------------------------------

    @classmethod
    def zynapi_get_banks(cls):
        banks = []
        for d in os.listdir(PIANOTEQ_MY_PRESETS_DIR):
            if os.listdir(f'{PIANOTEQ_MY_PRESETS_DIR}/{d}'):
                banks.append({
                    'text': d,
                    'name': d,
                    'fullpath': f'{PIANOTEQ_MY_PRESETS_DIR}/{d}',
                    'readonly': False
                })
        banks.append({
            'text': 'Factory Presets',
            'name': '',
            'fullpath': '',
            'readonly': True
        })
        return banks

    @classmethod
    def zynapi_get_presets(cls, bank):
        presets = []
        if bank['name'] == '':
            all_presets = check_output(
                [PIANOTEQ_BINARY, '--list-presets']).decode('utf-8').split('\n')
            for preset in all_presets:
                if preset == '' or '/' in preset:
                    continue
                presets.append({
                    'text': preset,
                    'name': preset,
                    'fullpath': '',
                    'readonly': True
                })
        else:
            for f in os.listdir(f"{bank['fullpath']}"):
                if f.endswith('.fxp'):
                    presets.append({
                        'text': f,
                        'name': f[:-4],
                        'fullpath': f"{bank['fullpath']}/{f}",
                        'raw': f"{bank['fullpath']}/{f}",
                        'readonly': False
                    })
        return presets

    @classmethod
    def zynapi_download(cls, fullpath):
        return fullpath

    @classmethod
    def zynapi_get_formats(cls):
        return "fxp"

    @classmethod
    def zynapi_martifact_formats(cls):
        return "fxp"

    @classmethod
    def zynapi_install(cls, dpath, bank_path):
        fname, ext = os.path.splitext(dpath)
        if ext.lower() in ['.fxp']:
            shutil.move(dpath, bank_path)
        else:
            raise Exception("File doesn't look like a Pianoteq FXP preset")

    @classmethod
    def zynapi_rename_preset(cls, preset_path, new_preset_name):
        if preset_path[-4:].lower() != ".fxp":
            return False
        try:
            head, tail = os.path.split(preset_path)
            fname, ext = os.path.splitext(tail)
            new_preset_path = head + "/" + new_preset_name + ext
            os.rename(preset_path, new_preset_path)
            return True
        except:
            pass
        return False

    @classmethod
    def zynapi_remove_preset(cls, preset_path):
        if preset_path[-4:].lower() != ".fxp":
            return False
        run(["rm", preset_path])
        return True


# ******************************************************************************
