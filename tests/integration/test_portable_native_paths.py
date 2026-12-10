# -*- coding: utf-8 -*-
"""Portable paths for the native engines whose preset is a file or a folder outside the soundfonts: Pure Data (a patch
folder under presets/puredata), ZynAddSubFX (an .xiz under presets/zynaddsubfx/banks or zynbanks), SooperLooper (an
.slsess under presets/sooperlooper), the audio player (a file under files/Audio or files/Samples) and SysEx (presets/
sysex). Their folders are rows of the one table in zyngine/zynthian_portable_path.py; no engine is typed.

The job: choose a preset, save, move the data root, load, and the engine is handed the preset under the moved root.
Each engine is the real class under the real processor; its set_preset (OSC to ZynAddSubFX and SooperLooper, a
restart of Pure Data, the audio player's library) is replaced by a recorder of the row it is handed.
"""

import importlib
import inspect
import json
import os
import pkgutil

import pytest

import zyngine
from zyngine import zynthian_portable_path as pp
from zyngine.zynthian_engine import zynthian_basic_engine
from zyngine.zynthian_processor import zynthian_processor
from zyngine.zynthian_engine_puredata import zynthian_engine_puredata
from zyngine.zynthian_engine_zynaddsubfx import zynthian_engine_zynaddsubfx
from zyngine.zynthian_engine_sooperlooper import zynthian_engine_sooperlooper
from zyngine.zynthian_engine_audioplayer import zynthian_engine_audioplayer
from zyngine.zynthian_engine_sysex import zynthian_engine_sysex

from tests.integration.test_portable_paths import Roots, move, snapshot

# engine | root | the preset, relative to the root's base | its type | the row the engine lists it as
ENGINES = {
    "puredata": (zynthian_engine_puredata, "User", "presets/puredata/Synths/Sawbass", "puredata",
                 lambda f: [f, None, "Sawbass", None, "Sawbass"]),
    "zynaddsubfx-user": (zynthian_engine_zynaddsubfx, "User", "presets/zynaddsubfx/banks/Mine/0001-Pad.xiz",
                         "zynaddsubfx", lambda f: [f, [0, 0, 1], "Pad", "xiz", "0001-Pad.xiz"]),
    "zynaddsubfx-system": (zynthian_engine_zynaddsubfx, "System", "zynbanks/Organ/0001-Church.xiz", "zynbanks",
                           lambda f: [f, [0, 0, 1], "Church", "xiz", "0001-Church.xiz"]),
    "sooperlooper": (zynthian_engine_sooperlooper, "User", "presets/sooperlooper/Live.slsess", "sooperlooper",
                     lambda f: [f, None, "Live", None]),
    "audioplayer": (zynthian_engine_audioplayer, "System", "files/Audio/Takes/take 1.wav", "files",
                    lambda f: [f, None, "take 1", None, "take 1.wav"]),
    "sysex": (zynthian_engine_sysex, "User", "presets/sysex/Synth/patch.syx", "sysex",
              lambda f: [f, None, "patch", None, "patch.syx"]),
}


def engine(cls, handed):
    eng = object.__new__(cls)
    eng.nickname = cls.__name__
    eng.preset_favs = {}
    eng.set_bank = lambda processor, bank: True
    eng.get_preset_list = lambda bank, processor=None: []
    eng.set_preset = lambda processor, preset, preload=False: handed.append(preset[0]) or True
    return eng


def processor(eng):
    proc = zynthian_processor("TEST", {"TYPE": "MIDI Synth", "NAME": "test"}, id=1)
    proc.engine = eng
    proc.refresh_controllers = lambda: None
    proc.send_ctrl_midi_cc = lambda: None
    return proc


def choose(roots, name):
    cls, root, rel, t, row = ENGINES[name]
    f = os.path.join(roots.user if root == "User" else roots.system, rel)
    if name == "puredata":
        roots.put(os.path.join(f, "main.pd"), b"#N canvas")
    else:
        roots.put(f, b"data")
    proc = processor(engine(cls, []))
    proc.preset_info = row(f)
    return proc, f


def load(name, state):
    handed = []
    proc = processor(engine(ENGINES[name][0], handed))
    proc.set_state(state)
    return proc, handed


@pytest.mark.parametrize("name", list(ENGINES))
def test_save_move_the_root_load_hands_the_engine_the_same_preset(name, tmp_path, monkeypatch):
    cls, root, rel, t, row = ENGINES[name]
    before = Roots(monkeypatch, tmp_path / "image-a").apply()
    proc, f = choose(before, name)
    saved = snapshot(proc.get_state())
    assert saved["preset_info"][0].startswith(f"<{t}:{root}>/"), saved["preset_info"]
    assert before.top not in json.dumps(saved)
    after = move(before, tmp_path / "image-b", monkeypatch)
    _, handed = load(name, saved)
    assert handed == [os.path.join(after.top, os.path.relpath(f, before.top))]
    assert os.path.exists(handed[0])


@pytest.mark.parametrize("name", list(ENGINES))
def test_an_old_absolute_snapshot_still_loads_after_the_root_moved(name, tmp_path, monkeypatch):
    before = Roots(monkeypatch, tmp_path / "image-a").apply()
    proc, f = choose(before, name)
    old = snapshot({"preset_info": proc.preset_info})
    after = move(before, tmp_path / "image-b", monkeypatch)
    _, handed = load(name, old)
    assert handed == [os.path.join(after.top, os.path.relpath(f, before.top))]


@pytest.mark.parametrize("name", list(ENGINES))
def test_an_old_absolute_snapshot_whose_file_is_there_loads_it_as_it_is(name, tmp_path, monkeypatch):
    roots = Roots(monkeypatch, tmp_path / "image-a").apply()
    proc, f = choose(roots, name)
    _, handed = load(name, snapshot({"preset_info": proc.preset_info}))
    assert handed == [f]


@pytest.mark.parametrize("name", ["puredata", "audioplayer"])
def test_a_usb_stick_that_mounts_under_another_label_maps(name, tmp_path, monkeypatch):
    cls, root, rel, t, row = ENGINES[name]
    roots = Roots(monkeypatch, tmp_path / "pi")
    stick = roots.mount("STICK")
    roots.apply()
    f = roots.put(os.path.join(stick, "mine", os.path.basename(rel)), b"data")
    proc = processor(engine(cls, []))
    proc.preset_info = row(f)
    saved = snapshot(proc.get_state())
    assert saved["preset_info"][0].startswith("<file:External/STICK>/mine/")
    old = snapshot({"preset_info": proc.preset_info})
    os.rename(stick, os.path.join(roots.media, "USB-2"))
    roots.labels = ["USB-2"]
    roots.apply()
    expected = [os.path.join(roots.media, "USB-2", "mine", os.path.basename(rel))]
    assert load(name, saved)[1] == expected
    assert load(name, old)[1] == expected


@pytest.mark.parametrize("name", list(ENGINES))
def test_a_path_outside_every_root_is_kept_as_it_is(name, tmp_path, monkeypatch):
    cls, root, rel, t, row = ENGINES[name]
    Roots(monkeypatch, tmp_path / "image-a").apply()
    f = str(tmp_path / "elsewhere" / os.path.basename(rel))
    proc = processor(engine(cls, []))
    proc.preset_info = row(f)
    saved = snapshot(proc.get_state())
    assert saved["preset_info"][0] == f
    assert load(name, saved)[1] == [f]


def test_a_snapshot_file_is_never_rewritten_on_load(tmp_path, monkeypatch):
    before = Roots(monkeypatch, tmp_path / "image-a").apply()
    proc, f = choose(before, "puredata")
    fpath = tmp_path / "old.zss"
    fpath.write_text(json.dumps({"preset_info": proc.preset_info}))
    text = fpath.read_text()
    move(before, tmp_path / "image-b", monkeypatch)
    state = json.loads(fpath.read_text())
    load("puredata", state)
    assert fpath.read_text() == text and state == json.loads(text)


def engine_classes():
    for info in pkgutil.iter_modules(zyngine.__path__):
        if not info.name.startswith("zynthian_engine_"):
            continue
        try:
            module = importlib.import_module(f"zyngine.{info.name}")
        except Exception:
            continue
        for _, cls in inspect.getmembers(module, inspect.isclass):
            if cls.__module__ == module.__name__ and getattr(cls, "root_bank_dirs", None):
                yield cls


def test_every_folder_an_engine_lists_its_banks_from_is_in_the_table():
    """A new engine, or a new bank folder, whose folder is not a row of the table would be saved by absolute path:
    this names it."""
    base = zynthian_basic_engine
    classes = list(engine_classes())
    assert len(classes) >= 6, [c.__name__ for c in classes]
    missing = []
    for cls in classes:
        for label, folder in cls.root_bank_dirs:
            if not pp.is_token(pp.to_portable(os.path.join(folder, "x"))):
                missing.append(f"{cls.__name__}: {label} {folder}")
    assert not missing, missing
