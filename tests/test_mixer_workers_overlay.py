# -*- coding: utf-8 -*-
#
# The mixer's Workers band (docs/chain-placement-view.md, slice 3): a thin band under the strips of chains that share a
# plugin-hostd worker, one hue per worker, hatched where the plan is not what runs (a corner mark where the chain has no
# band), none with the switch off, a long press on it opening the chain's Placement. The plan of bands is read from the
# worker records (pure); the band is drawn on a real Tk canvas (under xvfb, marker gui); the strip's and the mixer's
# methods are taken from the source, as tkinter's screens and the GUI's native libraries are not here.
#
# Copyright (C) 2026 Pau Aliagas <linuxnow@gmail.com>
# SPDX-License-Identifier: GPL-2.0-or-later

import ast
import os
import re
import sys
import types
import logging
import importlib.util
from unittest import mock

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path[:0] = [HERE, ROOT]

import test_engine_plugin_hostd  # noqa: E402,F401  (the suite's bootstrap: zyngine importable)
from zyngine import zynthian_plugin_hostd_placement as placement  # noqa: E402


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, path))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


band_module = load("zynthian_gui_mixer_workers_under_test", "zyngui/zynthian_gui_mixer_workers.py")


def method(path, cls, name, scope=None):
    """The method of a class as the source has it, compiled over a scope of stand-ins."""
    with open(os.path.join(ROOT, path)) as f:
        tree = ast.parse(f.read())
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == cls:
            for fn in node.body:
                if isinstance(fn, ast.FunctionDef) and fn.name == name:
                    scope = {} if scope is None else scope
                    exec(compile(ast.Module([fn], []), path, "exec"), scope)
                    return scope[name]
    raise AssertionError(f"{cls}.{name} is not in {path}")


W = placement.worker


def workers(*records):
    return [W(*r) for r in records]


def map_of(workers_, plans=None):
    m = placement.placement_map()
    m.workers, m.plans, m.available, m.stale = workers_, plans, True, False
    return m


CHAIN_OF = {1000: 1, 1001: 1, 2000: 2, 2001: 2, 3000: 3, 4000: 4}.get


class TestPlanOfBands:

    def plan(self, m, members=None):
        members = members or {1: [1000, 1001], 2: [2000, 2001], 3: [3000], 4: [4000]}
        return placement.band_plan(m, members, CHAIN_OF, {c: {i: c for i in ii} for c, ii in members.items()})

    def test_bands_are_for_shared_workers_only_one_hue_per_worker(self):
        m = map_of(workers(("w400", 1, "clap", "up", "pack", "1", [1000, 2000]), ("w401", 2, "clap", "up", "pack", "2", [1001, 2001]),
                           ("w9", 3, "clap", "up", "own", None, [3000]), ("w103", 4, "lv2", "up", "chain", "4", [4000])))
        plan = self.plan(m)
        assert set(plan) == {1, 2}, "chain 3 runs alone and chain 4 in its own chain worker: nothing to say"
        assert (plan[1].hue, plan[2].hue) == (0, 0), "chains 1 and 2 share pack 1; the one band is the first worker's hue"
        m2 = map_of(workers(("w400", 1, "clap", "up", "pack", "1", [1000, 2000]), ("w401", 2, "clap", "up", "pack", "2", [2001, 3000])))
        plan = self.plan(m2)
        assert (plan[1].hue, plan[2].hue, plan[3].hue) == (0, 0, 1), "pack 1 is hue 0, pack 2 hue 1"

    def test_a_worker_keeps_its_hue_while_others_come_and_go(self):
        both = map_of(workers(("w400", 1, "clap", "up", "pack", "1", [1000, 2000]), ("w402", 2, "clap", "up", "pack", "2", [3000, 4000])))
        assert self.plan(both)[3].hue == 1
        only = map_of(workers(("w402", 2, "clap", "up", "pack", "2", [3000, 4000])))
        assert self.plan(only)[3].hue == 0, "the hue is the worker's rank among the shared ones: a list, cycled"

    def test_a_plan_that_is_not_what_runs_is_hatched_with_or_without_a_band(self):
        plans = {1: (((1000, 1001),), ((1000,), (1001,))), 3: (((3000,),), ((3000,),))}
        m = map_of(workers(("w400", 1, "clap", "up", "pack", "1", [1000, 2000]), ("w1", 2, "clap", "up", "own", None, [3000])), plans)
        plan = self.plan(m)
        assert plan[1] == placement.overlay(0, True)
        m = map_of(workers(("w1", 1, "clap", "up", "own", None, [1000]), ("w2", 2, "clap", "up", "own", None, [1001])), plans)
        assert self.plan(m) == {1: placement.overlay(None, True)}, "no shared worker: the hatched corner mark alone"

    def test_a_daemon_with_no_host_wide_plan_marks_no_chain_hatched(self):
        m = map_of(workers(("w400", 1, "clap", "up", "pack", "1", [1000, 2000])), None)
        assert self.plan(m) == {1: placement.overlay(0, False), 2: placement.overlay(0, False)}

    def test_a_chain_with_no_member_and_a_member_this_ui_does_not_own_are_ignored(self):
        m = map_of(workers(("w400", 1, "clap", "up", "pack", "1", [1000, 9999])))
        assert self.plan(m, {1: [1000], 5: []}) == {}, "9999 belongs to no chain here: the worker is not shared with one"


@pytest.mark.gui
class TestBandOnACanvas:

    @pytest.fixture
    def canvas(self):
        import tkinter
        root = tkinter.Tk()
        canvas = tkinter.Canvas(root, width=480, height=320)
        canvas.pack()
        yield canvas
        root.destroy()

    HUES = ("#e6194b", "#3cb44b", "#4363d8")

    def band(self, canvas, kit=480):
        return band_module.workers_band(canvas, 100, 295, 25, 60, band_module.band_height(kit), self.HUES, "workers_1")

    def state(self, canvas, item):
        return canvas.itemcget(item, "state")

    def test_it_is_hidden_until_a_chain_has_something_to_say(self, canvas):
        b = self.band(canvas)
        assert (self.state(canvas, b.band), self.state(canvas, b.mark)) == ("hidden", "hidden")

    def test_a_band_takes_its_workers_hue_and_a_plan_that_differs_hatches_it(self, canvas):
        b = self.band(canvas)
        b.draw(placement.overlay(1, False))
        assert (self.state(canvas, b.band), canvas.itemcget(b.band, "fill"), canvas.itemcget(b.band, "stipple")) == ("normal", "#3cb44b", "")
        b.draw(placement.overlay(4, True))  # the list is cycled
        assert (canvas.itemcget(b.band, "fill"), canvas.itemcget(b.band, "stipple")) == ("#3cb44b", "gray50")
        assert self.state(canvas, b.mark) == "hidden"

    def test_a_chain_with_no_band_gets_a_hatched_corner_mark(self, canvas):
        b = self.band(canvas)
        b.draw(placement.overlay(None, True))
        assert (self.state(canvas, b.band), self.state(canvas, b.mark), canvas.itemcget(b.mark, "stipple")) == ("hidden", "normal", "gray50")

    def test_drawing_none_hides_both_and_is_what_the_switch_off_does(self, canvas):
        b = self.band(canvas)
        b.draw(placement.overlay(0, True))
        b.draw(None)
        assert (self.state(canvas, b.band), self.state(canvas, b.mark)) == ("hidden", "hidden")

    def test_it_sits_in_the_legend_area_on_both_kits_and_moves_with_the_strip(self, canvas):
        for kit, height in ((480, 3), (800, 4)):
            b = self.band(canvas, kit)
            x0, y0, x1, y1 = canvas.coords(b.band)
            assert (y1 - y0, x1 - x0) == (height, 60)
            assert 295 <= y0 and y1 <= 295 + 25, "inside the legend area: no control moves"
            m0 = canvas.coords(b.mark)[0]
            b.move(-30)
            assert (canvas.coords(b.band)[0], canvas.coords(b.mark)[0]) == (x0 - 30, m0 - 30)


class TestLongPress:

    def strip(self, press_time, dragging=False):
        s = types.SimpleNamespace(gui_mixer=types.SimpleNamespace(press_event=types.SimpleNamespace(time=press_time), dragging=dragging),
                                  workers=band_module.workers_band, zyngui=mock.MagicMock(), chain=mock.MagicMock(),
                                  chain_manager=mock.MagicMock(), on_strip_release=mock.MagicMock(return_value=None))
        s.zyngui.cb_touch_release.return_value = False
        return s

    def release(self, s, at):
        return method("zyngui/zynthian_gui_mixer.py", "zynthian_gui_mixer_strip", "on_band_release")(s, types.SimpleNamespace(time=at))

    def test_a_long_press_opens_the_chains_placement_and_a_short_one_is_the_strips_own(self):
        s = self.strip(1000)
        assert self.release(s, 1000 + 401) == "break"
        s.zyngui.screens.__getitem__.assert_called_with("chain_placement")
        s.zyngui.show_screen.assert_called_once_with("chain_placement")
        s.on_strip_release.assert_not_called()
        s = self.strip(1000)
        self.release(s, 1000 + 120)
        s.on_strip_release.assert_called_once()
        s.zyngui.show_screen.assert_not_called()

    def test_a_drag_is_not_a_press(self):
        s = self.strip(1000, dragging=True)
        self.release(s, 5000)
        s.on_strip_release.assert_called_once()
        s.zyngui.show_screen.assert_not_called()


class TestSwitch:

    def mixer(self, strips, switch, overlay):
        scope = {"zynthian_gui_config": types.SimpleNamespace(mixer_workers=switch), "logging": logging,
                 "plugin_hostd": types.SimpleNamespace(mixer_overlay=overlay)}
        refresh = method("zyngui/zynthian_gui_mixer.py", "zynthian_gui_mixer", "refresh_workers", scope)
        return refresh, types.SimpleNamespace(chain_strips=strips)

    def strips(self):
        return [types.SimpleNamespace(chain=types.SimpleNamespace(chain_id=i), draw_workers=mock.MagicMock()) for i in (1, 2)]

    def test_on_draws_each_strips_overlay_and_off_asks_nothing_and_hides_all(self):
        ask = mock.MagicMock(return_value={1: placement.overlay(0, False)})
        strips = self.strips()
        refresh, mixer = self.mixer(strips, 1, ask)
        refresh(mixer)
        strips[0].draw_workers.assert_called_once_with(placement.overlay(0, False))
        strips[1].draw_workers.assert_called_once_with(None)
        strips = self.strips()
        ask.reset_mock()
        refresh, mixer = self.mixer(strips, 0, ask)
        refresh(mixer)
        ask.assert_not_called()
        for s in strips:
            s.draw_workers.assert_called_once_with(None)

    def test_a_failing_daemon_never_breaks_the_mixer(self):
        strips = self.strips()
        refresh, mixer = self.mixer(strips, 1, mock.MagicMock(side_effect=OSError("gone")))
        refresh(mixer)
        for s in strips:
            s.draw_workers.assert_called_once_with(None)

    def config_value(self, env):
        """`mixer_workers` as zynthian_gui_config's source reads it, over the real get_env_int."""
        with open(os.path.join(ROOT, "zyngui", "zynthian_gui_config.py")) as f:
            tree = ast.parse(f.read())
        pick = [n for n in tree.body if (isinstance(n, ast.FunctionDef) and n.name == "get_env_int") or
                (isinstance(n, ast.Assign) and any(getattr(t, "id", None) == "mixer_workers" for t in n.targets))]
        scope = {"os": os}
        with mock.patch.dict(os.environ, env, clear=False):
            os.environ.pop("ZYNTHIAN_UI_MIXER_WORKERS", None) if "ZYNTHIAN_UI_MIXER_WORKERS" not in env else None
            exec(compile(ast.Module(pick, []), "config", "exec"), scope)
        return scope["mixer_workers"]

    def test_on_by_default_and_a_persons_off_persists_through_the_config_file(self):
        assert self.config_value({}) == 1
        saved = []
        admin = method("zyngui/zynthian_gui_admin.py", "zynthian_gui_admin", "toggle_workers", {
            "zynthian_gui_config": types.SimpleNamespace(mixer_workers=1),
            "zynconf": types.SimpleNamespace(save_config=saved.append)})
        me = types.SimpleNamespace(zyngui=types.SimpleNamespace(screens={"mixer": mock.MagicMock()}), update_list=mock.MagicMock())
        admin(me)
        assert saved == [{"ZYNTHIAN_UI_MIXER_WORKERS": "0"}]
        assert self.config_value({"ZYNTHIAN_UI_MIXER_WORKERS": saved[0]["ZYNTHIAN_UI_MIXER_WORKERS"]}) == 0, "read back at the next start"
        me.zyngui.screens["mixer"].refresh_workers.assert_called_once()
