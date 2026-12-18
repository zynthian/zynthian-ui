# -*- coding: utf-8 -*-
#
# An LV2 sampler under plugin-hostd keeps its sample through a moved data root: choose a sample, save the snapshot,
# move the root (another image, another device) or relabel the USB stick, load, and the plugin is given the same
# file, read back by patch_get. The sample is the plugin's atom:Path property (read from its TTL), mapped as any
# controller that is a path is (zyngine/zynthian_portable_path.py): nothing is typed per plugin.
#
# Copyright (C) 2026 Pau Aliagas <linuxnow@gmail.com>
# SPDX-License-Identifier: GPL-2.0-or-later

import json
import os
import shutil
import sys
import tempfile

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_plugin_hostd_samples import samples_case, SAMPLE  # noqa: E402
from test_engine_plugin_hostd import ph, START_STUB  # noqa: E402
from zyngine import zynthian_portable_path as pp  # noqa: E402
from tests.integration.test_portable_paths import Roots, move  # noqa: E402

WAV = b"RIFF....WAVEfmt "
SYMBOL = "P101_SAMPLE_FILE"


class portable_case(samples_case):

    def setUp(self):
        super().setUp()
        self.mp = pytest.MonkeyPatch()
        self.addCleanup(self.mp.undo)
        self.top = tempfile.mkdtemp(prefix="portable-samples-")
        self.addCleanup(shutil.rmtree, self.top, True)

    def roots(self, name):
        return Roots(self.mp, os.path.join(self.top, name)).apply()

    def chosen(self, chain, path):
        proc = self.add(chain, "PH/Sampler")
        proc.controllers_dict[SYMBOL].set_value(path)
        return proc

    def reloaded(self, chain, state):
        again = self.add(chain, "PH/Sampler")
        again.set_state(json.loads(json.dumps(state)))
        return again


class test_the_sample_moves_with_its_root(portable_case):

    def test_save_move_the_root_load_the_plugin_reads_back_the_same_sample(self):
        fake = self.serve()
        chain = self.chain()
        before = self.roots("image-a")
        f = before.put(os.path.join(before.user, "files", "Samples", "kick 1.wav"), WAV)
        proc = self.chosen(chain, f)
        self.assertEqual(fake.patches[1000], {SAMPLE: f})
        state = json.loads(json.dumps(proc.get_state()))
        self.assertEqual(state["controllers"][SYMBOL]["value"], "<files:User>/Samples/kick 1.wav")

        after = move(before, os.path.join(self.top, "image-b"), self.mp)
        moved = os.path.join(after.user, "files", "Samples", "kick 1.wav")
        again = self.reloaded(chain, state)
        self.assertEqual(fake.patches[1001], {SAMPLE: moved}, "the plugin was given the sample under the moved root")
        self.assertEqual(again.engine.read_path(SYMBOL), moved, "patch_get reads the same sample back")
        with open(moved, "rb") as fh:
            self.assertEqual(fh.read(), WAV)

    def test_an_old_absolute_snapshot_still_loads_after_the_root_moved(self):
        fake = self.serve()
        chain = self.chain()
        before = self.roots("image-a")
        f = before.put(os.path.join(before.user, "files", "Samples", "kick.wav"), WAV)
        old = {"controllers": {SYMBOL: {"value": f}}}  # tomita's snapshot: the absolute path
        after = move(before, os.path.join(self.top, "image-b"), self.mp)
        again = self.reloaded(chain, old)
        moved = os.path.join(after.user, "files", "Samples", "kick.wav")
        self.assertEqual(fake.patches[1000], {SAMPLE: moved})
        self.assertEqual(again.engine.read_path(SYMBOL), moved)

    def test_a_usb_stick_that_mounts_under_another_label_maps(self):
        fake = self.serve()
        chain = self.chain()
        roots = Roots(self.mp, os.path.join(self.top, "pi"))
        stick = roots.mount("STICK")
        roots.apply()
        f = roots.put(os.path.join(stick, "kits", "snare.wav"), WAV)
        state = json.loads(json.dumps(self.chosen(chain, f).get_state()))
        self.assertEqual(state["controllers"][SYMBOL]["value"], "<file:External/STICK>/kits/snare.wav")
        os.rename(stick, os.path.join(roots.media, "USB-2"))
        roots.labels = ["USB-2"]
        roots.apply()
        again = self.reloaded(chain, state)
        moved = os.path.join(roots.media, "USB-2", "kits", "snare.wav")
        self.assertEqual(fake.patches[1001], {SAMPLE: moved})
        self.assertEqual(again.engine.read_path(SYMBOL), moved)


class test_the_user_preset_and_the_daemon_name_the_sample_by_its_root(portable_case):

    def test_a_user_preset_names_the_sample_by_its_root_and_loads_it_after_the_move(self):
        fake = self.serve()
        chain = self.chain()
        before = self.roots("image-a")
        f = before.put(os.path.join(before.user, "files", "Samples", "kick 1.wav"), WAV)
        proc = self.chosen(chain, f)
        proc.engine.my_data_dir = self.top
        path = proc.engine.save_preset(None, "Kick")
        with open(path) as fh:
            self.assertEqual(json.load(fh)["patch"], {SAMPLE: "<files:User>/Samples/kick 1.wav"},
                             "the preset names the sample by its root's token, never the root's directory")
        after = move(before, os.path.join(self.top, "image-b"), self.mp)
        moved = os.path.join(after.user, "files", "Samples", "kick 1.wav")
        other = self.add(chain, "PH/Sampler")
        self.assertTrue(other.engine.set_preset(other, [path, None, "Kick", "user"]))
        self.assertEqual(fake.patches[1001], {SAMPLE: moved}, "the plugin was given the sample under the moved root")
        self.assertEqual(other.controllers_dict[SYMBOL].value, moved)

    def test_an_old_user_preset_with_an_absolute_sample_still_loads_after_the_move(self):
        fake = self.serve()
        chain = self.chain()
        before = self.roots("image-a")
        f = before.put(os.path.join(before.user, "files", "Samples", "kick.wav"), WAV)
        old = os.path.join(self.top, "old.json")
        with open(old, "w") as fh:
            json.dump({"format": "org.openmixer.preset/2", "patch": {SAMPLE: f}}, fh)  # tomita's preset: absolute
        after = move(before, os.path.join(self.top, "image-b"), self.mp)
        proc = self.add(chain, "PH/Sampler")
        proc.engine.load_preset_files(old)
        self.assertEqual(fake.patches[1000], {SAMPLE: os.path.join(after.user, "files", "Samples", "kick.wav")})

    def test_the_daemon_is_started_with_the_data_roots_its_workers_name_files_by(self):
        ph.daemon.start_script = START_STUB
        roots = self.roots("image-a")
        self.add(self.chain(), "PH/Sampler")
        with open(os.path.join(self.tmp, f"roots-{self.port}")) as fh:
            given = dict(line.split("=", 1) for line in fh.read().splitlines())
        self.assertEqual(given["files:User"], os.path.join(roots.user, "files"))
        self.assertEqual(given["sfz:System"], os.path.join(roots.system, "soundfonts", "sfz"))
        self.assertEqual(given, dict(line.split("=", 1) for line in pp.path_roots_env().splitlines()),
                         "every root of the one table, as the tokens a snapshot writes")



class test_with_portable_paths_off_nothing_changes(portable_case):
    """Portable snapshot paths are an option, off by default: off, a user preset keeps the sample's own path and the
    daemon is started without the data roots, as before the option existed."""

    def off(self, name):
        roots = self.roots(name)
        self.mp.setattr(pp, "_enabled", False)
        return roots

    def test_the_preset_keeps_the_sample_s_own_path(self):
        fake = self.serve()
        chain = self.chain()
        roots = self.off("image-a")
        f = roots.put(os.path.join(roots.user, "files", "Samples", "kick.wav"), WAV)
        proc = self.chosen(chain, f)
        proc.engine.my_data_dir = self.top
        path = proc.engine.save_preset(None, "Kick")
        with open(path) as fh:
            self.assertEqual(json.load(fh)["patch"], {SAMPLE: f}, "the sample's own path, no token")
        other = self.add(chain, "PH/Sampler")
        self.assertTrue(other.engine.set_preset(other, [path, None, "Kick", "user"]))
        self.assertEqual(fake.patches[1001], {SAMPLE: f})

    def test_the_daemon_is_started_without_the_data_roots(self):
        ph.daemon.start_script = START_STUB
        self.off("image-a")
        self.mp.setenv(pp.PATH_ROOTS_ENV, "files:User=/elsewhere")
        self.add(self.chain(), "PH/Sampler")
        with open(os.path.join(self.tmp, f"roots-{self.port}")) as fh:
            self.assertEqual(fh.read(), "(unset)", "no roots given, none inherited")
