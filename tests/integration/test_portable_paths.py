# -*- coding: utf-8 -*-
"""Portable sample and SoundFont paths in snapshots (zyngine/zynthian_portable_path.py).

The job: choose a soundfont, save the snapshot, MOVE the data root (another image, another device, a USB stick that
mounts under another label), load the snapshot, and the engine is given the same file. Each engine here is the real
engine class (sfizz, fluidsynth, linuxsampler) under the real processor; only the engine's process I/O is replaced by a
recorder, so what the test reads is the path the engine would send to sfizz_jack, fluidsynth or LinuxSampler.

A device whose data dirs move starts a new process with the new ZYNTHIAN_*_DATA_DIR, so the engines' folder lists
(root_bank_dirs, read at import) move with them: `Roots.apply` sets both, as a restart would.
"""

import json
import os
import shutil

import pytest

from zyngine import zynthian_portable_path as pp
from zyngine.zynthian_engine import zynthian_basic_engine
from zyngine.zynthian_processor import zynthian_processor
from zyngine.zynthian_engine_sfizz import zynthian_engine_sfizz
from zyngine.zynthian_engine_fluidsynth import zynthian_engine_fluidsynth
from zyngine.zynthian_engine_linuxsampler import zynthian_engine_linuxsampler

SFZ = b"<region> sample=piano.wav\n"
SF2 = b"RIFF....sfbk"
GIG = b"RIFF....DLS "


class Roots:
    """A device's data roots under one directory: <top>/my-data (User), <top>/data (System), <top>/media/<label>."""

    def __init__(self, monkeypatch, top):
        self.monkeypatch = monkeypatch
        self.top = str(top)
        self.labels = []

    @property
    def user(self):
        return os.path.join(self.top, "my-data")

    @property
    def system(self):
        return os.path.join(self.top, "data")

    @property
    def media(self):
        return os.path.join(self.top, "media")

    def mount(self, label):
        os.makedirs(os.path.join(self.media, label), exist_ok=True)
        self.labels.append(label)
        return os.path.join(self.media, label)

    def put(self, path, data):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as fh:
            fh.write(data)
        return path

    def apply(self):
        mp = self.monkeypatch
        mp.setattr(pp, "_enabled", True)  # the option on (it is off by default)
        for attr, value in (("my_data_dir", self.user), ("data_dir", self.system), ("ex_data_dir", self.media)):
            mp.setattr(zynthian_basic_engine, attr, value)
        mp.setattr(pp.zynconf, "get_external_storage_dirs",
                   lambda exd: [os.path.join(exd, label) for label in sorted(self.labels)])
        for cls, t in ((zynthian_engine_sfizz, "sfz"), (zynthian_engine_fluidsynth, "sf2"),
                       (zynthian_engine_linuxsampler, "gig")):
            mp.setattr(cls, "root_bank_dirs", [("User", f"{self.user}/soundfonts/{t}"),
                                               ("System", f"{self.system}/soundfonts/{t}")])
        return self


def move(old, new_top, monkeypatch):
    """The whole device tree moved to new_top; the old one is gone."""
    shutil.copytree(old.top, str(new_top))
    shutil.rmtree(old.top)
    moved = Roots(monkeypatch, new_top)
    moved.labels = list(old.labels)
    return moved.apply()


# --- the engines, real classes, process I/O recorded --------------------------------------------------------------

class Loaded(list):
    """The files an engine was told to load, in order."""


def sfizz_engine(loaded):
    eng = object.__new__(zynthian_engine_sfizz)
    eng.nickname = "SF"
    eng.preset_favs = {}
    eng.custom_ctrls, eng.custom_ctrl_screens = [], []

    def proc_cmd(cmd):
        if cmd.startswith("load_instrument "):
            loaded.append(cmd.split(" ", 1)[1].strip('"'))
            return "Instrument loaded"
        return ""
    eng.proc_cmd = proc_cmd
    eng.load_sfz_config = lambda path: True
    return eng


def fluidsynth_engine(loaded):
    eng = object.__new__(zynthian_engine_fluidsynth)
    eng.nickname = "FS"
    eng.preset_favs = {}
    eng.soundfont_index = {}

    def proc_cmd(cmd):
        if cmd.startswith("load "):
            loaded.append(cmd.split(" ", 1)[1].strip('"'))
            return f"loaded SoundFont has ID {len(loaded)}"
        return ""
    eng.proc_cmd = proc_cmd
    eng.unload_unused_soundfonts = lambda: False
    eng.load_bank_config = lambda path: None
    eng.set_all_presets = lambda: None
    return eng


def linuxsampler_engine(loaded):
    eng = object.__new__(zynthian_engine_linuxsampler)
    eng.nickname = "LS"
    eng.preset_favs = {}

    def ls_set_preset(processor, ls_engine, fpath, ii=0):
        loaded.append(f"{fpath}#{ii}")
        return True
    eng.ls_set_preset = ls_set_preset
    return eng


def processor(engine):
    proc = zynthian_processor("TEST", {"TYPE": "MIDI Synth", "NAME": "test"}, id=1)
    proc.engine = engine  # never set_engine: that would start the process
    proc.part_i = 0
    proc.refresh_controllers = lambda: None
    proc.send_ctrl_midi_cc = lambda: None
    return proc


# Per engine: the engine factory, the file it loads (under User/System soundfonts/<type>), the rows a user's choice
# leaves in the processor (bank_info, preset_info, in the engine's own shape), and how a loaded path reads back.

def sfizz_rows(folder):
    bank = os.path.join(folder, "Pianos")
    f = os.path.join(bank, "Grand", "grand.sfz")
    return f, [bank, None, "Pianos", None, "Pianos"], [f, 0, "Grand", "sfz", "Grand/grand.sfz"], f


def fluidsynth_rows(folder):
    f = os.path.join(folder, "GM.sf2")
    return f, [f, None, "GM", None, "GM.sf2"], [f + "/000-000 Piano", [0, 0, 0], "Piano", f], f


def linuxsampler_rows(folder):
    bank = os.path.join(folder, "Organs")
    f = os.path.join(bank, "organ.gig")
    return f, [bank, None, "Organs", None, "Organs"], [f + "#2", 0, "Organ", "gig", "organ.gig"], f + "#2"


ENGINES = {
    "sfizz": (sfizz_engine, "sfz", SFZ, sfizz_rows),
    "fluidsynth": (fluidsynth_engine, "sf2", SF2, fluidsynth_rows),
    "linuxsampler": (linuxsampler_engine, "gig", GIG, linuxsampler_rows),
}


def choose(roots, name, root="System"):
    """A user's choice on the device: the file put under the root, the processor holding the engine's rows."""
    make, t, data, rows = ENGINES[name]
    base = roots.system if root == "System" else roots.user
    f, bank_info, preset_info, loads = rows(os.path.join(base, "soundfonts", t))
    roots.put(f, data)
    proc = processor(make(Loaded()))
    proc.bank_info, proc.preset_info = bank_info, preset_info
    return proc, os.path.relpath(f, roots.top), os.path.relpath(loads, roots.top)


def snapshot(state):
    """What a snapshot file holds and gives back (JSON, as save_snapshot writes it)."""
    return json.loads(json.dumps(state))


def load(name, state):
    loaded = Loaded()
    proc = processor(ENGINES[name][0](loaded))
    proc.set_state(state)
    return proc, loaded


# --- the round trips -----------------------------------------------------------------------------------------------

@pytest.mark.parametrize("name", list(ENGINES))
@pytest.mark.parametrize("root", ["System", "User"])
def test_save_move_the_root_load_reads_the_same_file(name, root, tmp_path, monkeypatch):
    before = Roots(monkeypatch, tmp_path / "image-a").apply()
    proc, rel, loads = choose(before, name, root)
    saved = snapshot(proc.get_state())
    t = ENGINES[name][1]
    assert saved["preset_info"][0].startswith(f"<{t}:{root}>/"), saved["preset_info"]
    assert before.top not in json.dumps(saved), "no absolute path of the old root is left in the snapshot"

    after = move(before, tmp_path / "image-b", monkeypatch)
    proc2, loaded = load(name, saved)
    assert loaded == [os.path.join(after.top, loads)], "the engine is given the file under the moved root"
    with open(os.path.join(after.top, rel), "rb") as fh:
        assert fh.read() == ENGINES[name][2]
    assert proc2.preset_info[0].startswith(after.top + os.sep), "the processor holds the file under the current root"


@pytest.mark.parametrize("name", list(ENGINES))
def test_an_old_absolute_snapshot_still_loads_after_the_root_moved(name, tmp_path, monkeypatch):
    before = Roots(monkeypatch, tmp_path / "image-a").apply()
    proc, rel, loads = choose(before, name)
    old = snapshot({"bank_info": proc.bank_info, "preset_info": proc.preset_info})  # tomita's snapshot, absolute

    after = move(before, tmp_path / "image-b", monkeypatch)
    _, loaded = load(name, old)
    assert loaded == [os.path.join(after.top, loads)]


@pytest.mark.parametrize("name", list(ENGINES))
def test_an_old_absolute_snapshot_whose_file_is_there_loads_it_as_it_is(name, tmp_path, monkeypatch):
    roots = Roots(monkeypatch, tmp_path / "image-a").apply()
    proc, rel, loads = choose(roots, name)
    old = snapshot({"bank_info": proc.bank_info, "preset_info": proc.preset_info})
    _, loaded = load(name, old)
    assert loaded == [os.path.join(roots.top, loads)]


@pytest.mark.parametrize("name", list(ENGINES))
def test_a_usb_stick_that_mounts_under_another_label_maps(name, tmp_path, monkeypatch):
    roots = Roots(monkeypatch, tmp_path / "pi")
    stick = roots.mount("STICK")
    roots.apply()
    make, t, data, rows = ENGINES[name]
    f, bank_info, preset_info, loads = rows(os.path.join(stick, "sounds"))
    roots.put(f, data)
    proc = processor(make(Loaded()))
    proc.bank_info, proc.preset_info = bank_info, preset_info
    saved = snapshot(proc.get_state())
    assert saved["preset_info"][0].startswith("<file:External/STICK>/sounds/"), saved["preset_info"]
    old = snapshot({"bank_info": bank_info, "preset_info": preset_info})

    # the same stick, mounted as USB-2 now
    os.rename(stick, os.path.join(roots.media, "USB-2"))
    roots.labels = ["USB-2"]
    roots.apply()
    expected = os.path.join(roots.media, "USB-2", os.path.relpath(loads, stick))
    _, loaded = load(name, saved)
    assert loaded == [expected], "the token finds the file on the stick under its new label"
    _, loaded = load(name, old)
    assert loaded == [expected], "an old absolute path on the stick maps to the new label"


@pytest.mark.parametrize("name", list(ENGINES))
def test_a_path_outside_every_root_is_kept_as_it_is(name, tmp_path, monkeypatch):
    Roots(monkeypatch, tmp_path / "image-a").apply()
    make, t, data, rows = ENGINES[name]
    f, bank_info, preset_info, loads = rows(str(tmp_path / "elsewhere"))
    Roots(monkeypatch, tmp_path).put(f, data)
    proc = processor(make(Loaded()))
    proc.bank_info, proc.preset_info = bank_info, preset_info
    saved = snapshot(proc.get_state())
    assert saved["preset_info"] == preset_info and saved["bank_info"] == bank_info
    _, loaded = load(name, saved)
    assert loaded == [loads]


def test_a_snapshot_file_is_never_rewritten_on_load(tmp_path, monkeypatch):
    before = Roots(monkeypatch, tmp_path / "image-a").apply()
    proc, _, _ = choose(before, "sfizz")
    old = {"bank_info": proc.bank_info, "preset_info": proc.preset_info}
    fpath = tmp_path / "old.zss"
    fpath.write_text(json.dumps(old))
    text = fpath.read_text()
    move(before, tmp_path / "image-b", monkeypatch)
    state = json.loads(fpath.read_text())
    load("sfizz", state)
    assert fpath.read_text() == text
    assert state == old, "the state read from the file is not changed in place either"


# --- the snapshot's own processor states (state manager zs3) ------------------------------------------------------

def test_the_snapshot_zs3_names_the_file_by_its_root(state_manager, tmp_path, monkeypatch):
    roots = Roots(monkeypatch, tmp_path / "image-a").apply()
    proc, rel, loads = choose(roots, "sfizz")
    proc.id = 900
    monkeypatch.setitem(state_manager.chain_manager.processors, 900, proc)
    state_manager.save_zs3("zs3-0")
    saved = snapshot(state_manager.zs3["zs3-0"]["processors"][900])
    assert saved["preset_info"][0] == "<sfz:System>/Pianos/Grand/grand.sfz"
    assert saved["bank_info"][0] == "<sfz:System>/Pianos"
    after = move(roots, tmp_path / "image-b", monkeypatch)
    _, loaded = load("sfizz", saved)
    assert loaded == [os.path.join(after.top, loads)]


# --- the helper alone ----------------------------------------------------------------------------------------------

def test_tokens_round_trip_and_unknown_ones_are_kept(tmp_path, monkeypatch):
    roots = Roots(monkeypatch, tmp_path).apply()
    p = os.path.join(roots.user, "soundfonts", "sf2", "a b", "x.sf2")
    assert pp.to_portable(p) == "<sf2:User>/a b/x.sf2"
    assert pp.from_portable("<sf2:User>/a b/x.sf2") == p
    assert pp.from_portable("<zzz:User>/x") == "<zzz:User>/x"
    for v in (None, 3, "", "relative/x.sfz", "Piano", "file:///x"):
        assert pp.to_portable(v) == v and pp.resolve(v) == v
