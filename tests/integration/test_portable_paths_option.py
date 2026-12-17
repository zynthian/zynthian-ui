# -*- coding: utf-8 -*-
"""Portable snapshot paths are an option, off by default (ZYNTHIAN_UI_SNAPSHOT_PORTABLE_PATHS).

With the option off a snapshot is saved and loaded exactly as before: absolute paths written, absolute paths handed to
the engine as they are, even when the file has moved. Only a token a snapshot already holds (saved while the option
was on) is still resolved, so turning the option off never breaks a snapshot saved with it.
"""

import os

from zyngine import zynthian_portable_path as pp
from tests.integration.test_portable_paths import Roots, choose, load, move, snapshot


def off(monkeypatch):
    monkeypatch.setattr(pp, "_enabled", False)


def test_the_option_is_off_by_default(monkeypatch):
    monkeypatch.delenv(pp.OPTION_ENV, raising=False)
    assert pp.env_flag(pp.OPTION_ENV) is False
    for value, on in (("1", True), ("0", False), ("", False), ("yes", False)):
        monkeypatch.setenv(pp.OPTION_ENV, value)
        assert pp.env_flag(pp.OPTION_ENV) is on, value


def test_the_toggle_turns_it_on_and_off(monkeypatch):
    monkeypatch.setattr(pp, "_enabled", False)
    pp.set_enabled(True)
    assert pp.enabled() is True
    pp.set_enabled(False)
    assert pp.enabled() is False


def test_off_a_snapshot_saves_the_absolute_path(tmp_path, monkeypatch):
    roots = Roots(monkeypatch, tmp_path / "image-a").apply()
    off(monkeypatch)
    proc, rel, loads = choose(roots, "sfizz")
    state = proc.get_state()
    assert state["preset_info"] == proc.preset_info and state["bank_info"] == proc.bank_info
    assert state["preset_info"][0] == os.path.join(roots.top, rel)


def test_off_the_snapshot_zs3_saves_the_absolute_path(state_manager, tmp_path, monkeypatch):
    roots = Roots(monkeypatch, tmp_path / "image-a").apply()
    off(monkeypatch)
    proc, rel, _ = choose(roots, "sfizz")
    proc.id = 900
    monkeypatch.setitem(state_manager.chain_manager.processors, 900, proc)
    state_manager.save_zs3("zs3-0")
    saved = state_manager.zs3["zs3-0"]["processors"][900]
    assert saved["preset_info"][0] == os.path.join(roots.top, rel)


def test_off_an_absolute_path_is_handed_to_the_engine_as_it_is(tmp_path, monkeypatch):
    before = Roots(monkeypatch, tmp_path / "image-a").apply()
    proc, rel, loads = choose(before, "sfizz")
    old = snapshot({"bank_info": proc.bank_info, "preset_info": proc.preset_info})
    move(before, tmp_path / "image-b", monkeypatch)
    off(monkeypatch)
    _, loaded = load("sfizz", old)
    assert loaded == [os.path.join(before.top, loads)], "not mapped onto the moved root: the path as it was saved"


def test_off_a_token_saved_with_the_option_on_still_loads(tmp_path, monkeypatch):
    before = Roots(monkeypatch, tmp_path / "image-a").apply()
    proc, rel, loads = choose(before, "sfizz")
    saved = snapshot(proc.get_state())
    assert saved["preset_info"][0].startswith("<sfz:System>/")
    after = move(before, tmp_path / "image-b", monkeypatch)
    off(monkeypatch)
    _, loaded = load("sfizz", saved)
    assert loaded == [os.path.join(after.top, loads)]
