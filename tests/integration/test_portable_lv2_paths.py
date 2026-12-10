# -*- coding: utf-8 -*-
"""Portable paths for an LV2 plugin's files (zyngine/zynthian_portable_path.py): a sampler's sample, a kit, an IR, held
by a controller that is a path (zctrl.is_path: the plugin's atom:Path property), and the user's LV2 presets, named by
file:// URIs.

The job: a sample chosen on a sampler (Jalv), save the snapshot, move the data root (or relabel the USB stick), load,
and the plugin is sent the same file. The engine is the real Jalv engine class with the real controller; only the
engine's process I/O is recorded, so what the test reads is the line jalv would be given. Nothing is typed per plugin:
any controller that is a path is mapped.
"""

import json
import os

import pytest

from zyngine import zynthian_portable_path as pp
from zyngine.zynthian_controller import zynthian_controller
from zyngine.zynthian_engine_jalv import zynthian_engine_jalv
from zyngine.zynthian_processor import zynthian_processor

from tests.integration.test_portable_paths import Roots, move, snapshot

WAV = b"RIFF....WAVEfmt "
SYMBOL = "P101_SAMPLE_FILE"


class Sent(list):
    """The lines the engine sent to jalv, in order."""


def jalv_engine(sent):
    eng = object.__new__(zynthian_engine_jalv)
    eng.nickname = "JV/Sampler"
    eng.preset_favs = {}
    eng.dyn_range_ctrls = {}
    eng.proc_cmd = lambda cmd: sent.append(cmd) or ""
    return eng


def sampler(sent):
    """A sampler processor: one controller that is a path (the plugin's sample property), one that is not."""
    eng = jalv_engine(sent)
    proc = zynthian_processor("JV/Sampler", {"TYPE": "MIDI Synth", "NAME": "sampler"}, id=1)
    proc.engine = eng
    proc.refresh_controllers = lambda: None
    proc.send_ctrl_midi_cc = lambda: None
    sample = zynthian_controller(eng, SYMBOL, {"name": "Sample", "is_path": True, "path_file_types": ["wav"],
                                               "value": None})
    gain = zynthian_controller(eng, "gain", {"name": "Gain", "value": 0.5, "value_min": 0.0, "value_max": 1.0})
    for z in (sample, gain):
        z.processor = proc
        z.graph_path = None
        z.midi_cc = None
    proc.controllers_dict = {SYMBOL: sample, "gain": gain}
    return proc


def choose(proc, path):
    proc.controllers_dict[SYMBOL].set_value(path, False)


def load(state):
    sent = Sent()
    proc = sampler(sent)
    proc.set_state(state)
    return proc, [line for line in sent if line.startswith(SYMBOL + "=")]


@pytest.mark.parametrize("root, folder", [("User", "files/Samples"), ("System", "collections/Drums/Samples")])
def test_save_move_the_root_load_sends_the_same_sample(root, folder, tmp_path, monkeypatch):
    before = Roots(monkeypatch, tmp_path / "image-a").apply()
    base = before.user if root == "User" else before.system
    f = before.put(os.path.join(base, folder, "kick 1.wav"), WAV)
    proc = sampler(Sent())
    choose(proc, f)
    saved = snapshot(proc.get_state())
    value = saved["controllers"][SYMBOL]["value"]
    assert value.startswith(("<files:", "<collections:")) and f"{root}>/" in value, value
    assert before.top not in json.dumps(saved)
    assert saved["controllers"]["gain"]["value"] == 0.5, "a controller that is no path is left as it is"

    after = move(before, tmp_path / "image-b", monkeypatch)
    proc2, lines = load(saved)
    moved = os.path.join(after.top, os.path.relpath(f, before.top))
    assert lines == [f"{SYMBOL}={moved}"], "the plugin is sent the sample under the moved root"
    assert proc2.controllers_dict[SYMBOL].value == moved
    with open(moved, "rb") as fh:
        assert fh.read() == WAV


def test_an_old_absolute_snapshot_still_loads_after_the_root_moved(tmp_path, monkeypatch):
    before = Roots(monkeypatch, tmp_path / "image-a").apply()
    f = before.put(os.path.join(before.user, "files", "Samples", "kick.wav"), WAV)
    old = snapshot({"controllers": {SYMBOL: {"value": f}}})  # tomita's snapshot: the absolute path
    after = move(before, tmp_path / "image-b", monkeypatch)
    _, lines = load(old)
    assert lines == [f"{SYMBOL}={os.path.join(after.user, 'files', 'Samples', 'kick.wav')}"]


def test_an_old_absolute_snapshot_whose_file_is_there_loads_it_as_it_is(tmp_path, monkeypatch):
    roots = Roots(monkeypatch, tmp_path / "image-a").apply()
    f = roots.put(os.path.join(roots.user, "files", "Samples", "kick.wav"), WAV)
    _, lines = load(snapshot({"controllers": {SYMBOL: {"value": f}}}))
    assert lines == [f"{SYMBOL}={f}"]


def test_a_usb_stick_that_mounts_under_another_label_maps(tmp_path, monkeypatch):
    roots = Roots(monkeypatch, tmp_path / "pi")
    stick = roots.mount("STICK")
    roots.apply()
    f = roots.put(os.path.join(stick, "kits", "snare.wav"), WAV)
    proc = sampler(Sent())
    choose(proc, f)
    saved = snapshot(proc.get_state())
    assert saved["controllers"][SYMBOL]["value"] == "<file:External/STICK>/kits/snare.wav"
    old = snapshot({"controllers": {SYMBOL: {"value": f}}})
    os.rename(stick, os.path.join(roots.media, "USB-2"))
    roots.labels = ["USB-2"]
    roots.apply()
    expected = f"{SYMBOL}={os.path.join(roots.media, 'USB-2', 'kits', 'snare.wav')}"
    assert load(saved)[1] == [expected]
    assert load(old)[1] == [expected]


def test_a_path_outside_every_root_is_kept_as_it_is(tmp_path, monkeypatch):
    Roots(monkeypatch, tmp_path / "image-a").apply()
    f = str(tmp_path / "elsewhere" / "kick.wav")
    proc = sampler(Sent())
    choose(proc, f)
    saved = snapshot(proc.get_state())
    assert saved["controllers"][SYMBOL]["value"] == f
    assert load(saved)[1] == [f"{SYMBOL}={f}"]


def test_a_snapshot_file_is_never_rewritten_on_load(tmp_path, monkeypatch):
    before = Roots(monkeypatch, tmp_path / "image-a").apply()
    f = before.put(os.path.join(before.user, "files", "Samples", "kick.wav"), WAV)
    fpath = tmp_path / "old.zss"
    fpath.write_text(json.dumps({"controllers": {SYMBOL: {"value": f}}}))
    text = fpath.read_text()
    move(before, tmp_path / "image-b", monkeypatch)
    state = json.loads(fpath.read_text())
    load(state)
    assert fpath.read_text() == text
    assert state == json.loads(text), "the state read from the file is not changed in place either"


def test_the_snapshot_zs3_names_the_sample_by_its_root(state_manager, tmp_path, monkeypatch):
    roots = Roots(monkeypatch, tmp_path / "image-a").apply()
    f = roots.put(os.path.join(roots.user, "files", "Samples", "kick.wav"), WAV)
    proc = sampler(Sent())
    choose(proc, f)
    proc.id = 901
    monkeypatch.setitem(state_manager.chain_manager.processors, 901, proc)
    state_manager.save_zs3("zs3-0")
    saved = snapshot(state_manager.zs3["zs3-0"]["processors"][901])
    assert saved["controllers"][SYMBOL]["value"] == "<files:User>/Samples/kick.wav"


# --- the user's LV2 presets, named by file:// URIs ----------------------------------------------------------------

def test_a_user_lv2_preset_uri_moves_with_the_root(tmp_path, monkeypatch):
    before = Roots(monkeypatch, tmp_path / "image-a").apply()
    ttl = before.put(os.path.join(before.user, "presets", "lv2", "Sampler-Mine.presets.lv2", "Mine.ttl"), b"@prefix")
    uri = "file://" + ttl
    proc = sampler(Sent())
    proc.preset_info = [uri, None, "Mine", "file://" + os.path.dirname(ttl) + "/"]
    saved = snapshot(proc.get_state())
    assert saved["preset_info"][0] == "file://<lv2:User>/Sampler-Mine.presets.lv2/Mine.ttl"
    assert saved["preset_info"][3] == "file://<lv2:User>/Sampler-Mine.presets.lv2/"
    old = snapshot({"preset_info": proc.preset_info})

    after = move(before, tmp_path / "image-b", monkeypatch)
    moved = "file://" + os.path.join(after.user, "presets", "lv2", "Sampler-Mine.presets.lv2", "Mine.ttl")
    assert pp.resolved_state(saved)["preset_info"][0] == moved
    assert pp.resolved_state(old)["preset_info"][0] == moved, "an old snapshot's URI maps too"


def test_a_uri_that_is_no_file_is_kept():
    for uri in ("http://example.org/lv2#preset", "file:relative.ttl", "urn:x"):
        assert pp.to_portable(uri) == uri and pp.resolve(uri) == uri


def test_only_the_controllers_that_are_paths_are_mapped(tmp_path, monkeypatch):
    roots = Roots(monkeypatch, tmp_path).apply()
    f = os.path.join(roots.user, "files", "Samples", "kick.wav")
    state = {"controllers": {SYMBOL: {"value": f}, "label": {"value": f}}}
    saved = pp.portable_state(state, [SYMBOL])
    assert saved["controllers"][SYMBOL]["value"] == "<files:User>/Samples/kick.wav"
    assert saved["controllers"]["label"]["value"] == f, "a controller that is no path keeps its value"
