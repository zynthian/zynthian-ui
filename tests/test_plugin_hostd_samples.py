# -*- coding: utf-8 -*-
#
# A sample, a kit or an SFZ named by a layer reaches the plugin through plugin-hostd's patch_set, on the plugin's own
# path property (read from its TTL, never typed per plugin), a path with a space in quotation marks; patch_get confirms
# it; a snapshot keeps it and a reload, or a daemon that came back, sends it again.
#
# Copyright (C) 2026 Pau Aliagas <linuxnow@gmail.com>
# SPDX-License-Identifier: GPL-2.0-or-later

import os
import sys
import json
import signal
import types
import logging
import importlib
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools"))
import convert_snapshots_to_ph as conv  # noqa: E402
import test_engine_plugin_hostd as base  # noqa: E402  the stand-ins and the protocol fixture
from zyngine.zynthian_engine import zynthian_basic_engine  # noqa: E402
from zyngine import zynthian_portable_path as portable_path  # noqa: E402
from test_engine_plugin_hostd import ph, lv2_info, START_STUB, plugin_hostd_case  # noqa: E402

SAMPLE = "http://sampler.test/lv2#P101_SAMPLE_FILE"
KIT = "http://kit.test/lv2#KIT_FILE"
TUNING = "http://kit.test/lv2#TUNING_FILE"
SPACED = "/zynthian/zynthian-data/soundfonts/sfz/Pianos/Zynthian Salamander Grand/Accurate Salamander Grand.sfz"


def path_port(symbol, name, uri, types=None):
    return {"symbol": symbol, "name": name, "range": {"min": None, "max": None}, "value": None, "is_toggled": False,
            "is_integer": False, "is_path": True, "uri": uri, "path_file_types": types, "path_preload": False}


gain = base.LV2_PORTS["urn:test:amp"][0]
base.LV2_PORTS["urn:test:sampler"] = [gain, path_port("P101_SAMPLE_FILE", "Sample", SAMPLE, ["wav"])]
SFZFILE = "http://sfztools.github.io/sfizz:sfzfile"
base.LV2_PORTS["urn:test:sfizz"] = [gain, path_port("sfzfile", "SFZ file", SFZFILE, ["sfz"])]
base.LV2_PORTS["urn:test:kit"] = [gain, path_port("KIT_FILE", "Kit", KIT, ["kit"]), path_port("TUNING_FILE", "Tuning", TUNING)]


FIXTURE_LV2 = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "lv2")
PATH_PROPERTY = "urn:zynthian-test:path-property"


class samples_case(plugin_hostd_case):

    def setUp(self):
        super().setUp()
        self.info["JV/Sampler"] = lv2_info("Sampler", "urn:test:sampler", "MIDI Synth")
        self.info["JV/Sfizz"] = lv2_info("Sfizz", "urn:test:sfizz", "MIDI Synth")
        self.info["JV/Kit"] = lv2_info("Kit", "urn:test:kit", "MIDI Synth")
        base.cat.add_catalogue(self.info, clap=base.cat.scanned_plugins(base.CLAP_SCAN), binary=base.FAKE)


class test_the_file_reaches_the_plugin(samples_case):

    def test_a_chosen_file_is_one_patch_set_on_the_property_the_ttl_names(self):
        fake = self.serve()
        proc = self.add(self.chain(), "PH/Sampler")
        zctrl = proc.controllers_dict["P101_SAMPLE_FILE"]
        self.assertTrue(zctrl.is_path, "the file is a path controller: the file browser opens on it")
        self.assertEqual(zctrl.path_file_types, ["wav"], "the types are the TTL's")
        zctrl.set_value("/data/sound.wav")
        self.assertEqual(fake.patches[1000], {SAMPLE: "/data/sound.wav"})
        self.assertIn(f'patch_set 1000 {SAMPLE} /data/sound.wav', fake.lines, "a bare word: nothing in it asks for quotes")

    def test_a_path_with_a_space_is_one_word(self):
        fake = self.serve()
        proc = self.add(self.chain(), "PH/Sampler")
        proc.controllers_dict["P101_SAMPLE_FILE"].set_value(SPACED)
        self.assertEqual(fake.patches[1000], {SAMPLE: SPACED}, "the daemon took the whole path as one word")
        self.assertIn(f'patch_set 1000 {SAMPLE} "{SPACED}"', fake.lines)

    def test_a_path_with_a_quote_is_escaped(self):
        fake = self.serve()
        proc = self.add(self.chain(), "PH/Sampler")
        proc.controllers_dict["P101_SAMPLE_FILE"].set_value('/data/the "one".wav')
        self.assertEqual(fake.patches[1000], {SAMPLE: '/data/the "one".wav'})

    def test_every_path_property_of_the_plugin_has_its_own_controller_and_uri(self):
        fake = self.serve()
        proc = self.add(self.chain(), "PH/Kit")
        proc.controllers_dict["KIT_FILE"].set_value("/data/a.kit")
        proc.controllers_dict["TUNING_FILE"].set_value("/data/b scl.scl")
        self.assertEqual(fake.patches[1000], {KIT: "/data/a.kit", TUNING: "/data/b scl.scl"},
                         "no property is typed in the engine: each URI is the plugin's own")

    def test_patch_get_confirms_it(self):
        self.serve()
        proc = self.add(self.chain(), "PH/Sampler")
        engine = proc.engine
        proc.controllers_dict["P101_SAMPLE_FILE"].set_value(SPACED)
        self.assertEqual(engine.read_path("P101_SAMPLE_FILE"), SPACED)

    def test_a_plugin_that_does_not_keep_the_file_is_said(self):
        fake = self.serve()
        proc = self.add(self.chain(), "PH/Sampler")
        fake.verb_patch_get = lambda instance, prop: "resp 0 /somewhere/else.wav"
        with self.assertLogs(level=logging.WARNING) as logs:
            proc.controllers_dict["P101_SAMPLE_FILE"].set_value("/data/sound.wav")
        self.assertTrue(any("/data/sound.wav" in l and "/somewhere/else.wav" in l for l in logs.output), logs.output)

    def test_a_plugin_without_a_path_property_has_no_file_controller(self):
        self.serve()
        proc = self.add(self.chain(), "PH/Amp")
        self.assertEqual([s for s, z in proc.controllers_dict.items() if z.is_path], [])

    def test_the_file_is_on_a_screen_of_the_processor(self):
        self.serve()
        proc = self.add(self.chain(), "PH/Sampler")
        screens = [symbols for _, symbols in proc.engine._ctrl_screens]
        self.assertTrue(any("P101_SAMPLE_FILE" in s for s in screens), screens)


class test_the_file_is_kept(samples_case):

    def test_a_snapshot_keeps_the_path_and_a_reload_sends_it_again(self):
        fake = self.serve()
        chain = self.chain()
        proc = self.add(chain, "PH/Sampler")
        proc.controllers_dict["P101_SAMPLE_FILE"].set_value(SPACED)
        state = json.loads(json.dumps(proc.get_state()))
        self.assertEqual(state["controllers"]["P101_SAMPLE_FILE"]["value"], SPACED)
        again = self.add(chain, "PH/Sampler")
        self.assertEqual(fake.patches[1001], {}, "a new instance has no file")
        again.set_state(state)
        self.assertEqual(fake.patches[1001], {SAMPLE: SPACED}, "the reload sent the saved path to the new instance")

    def test_a_snapshot_with_a_state_blob_still_sends_the_path(self):
        fake = self.serve()
        chain = self.chain()
        proc = self.add(chain, "PH/Sampler")
        proc.controllers_dict["P101_SAMPLE_FILE"].set_value("/data/sound.wav")
        state = json.loads(json.dumps(proc.get_state()))
        xconfig = json.loads(json.dumps(proc.engine.get_extended_config()))
        again = self.add(chain, "PH/Sampler", xconfig=xconfig)
        again.set_state(state)
        self.assertEqual(fake.patches[1001], {SAMPLE: "/data/sound.wav"})

    def test_a_daemon_that_came_back_is_given_the_file_again(self):
        ph.daemon.start_script = START_STUB
        proc = self.add(self.chain(), "PH/Sampler")
        proc.controllers_dict["P101_SAMPLE_FILE"].set_value(SPACED)
        first = ph.daemon.pid
        os.kill(first, signal.SIGKILL)
        self.assertTrue(ph.daemon.wait_gone(5.0))
        proc.controllers_dict["gain"].set_value(1.0)  # the command that meets the dead daemon
        second = str(ph.daemon.pid)
        self.assertNotEqual(second, str(first))
        lines = [line for pid, line in self.journal() if pid == second]
        self.assertIn(f'patch_set 1000 {SAMPLE} "{SPACED}"', lines)
        self.assertLess(lines.index(base.add_line("urn:test:sampler", 1000)), lines.index(f'patch_set 1000 {SAMPLE} "{SPACED}"'))

    def test_replay_lines_carry_no_patch_set_for_a_file_never_chosen(self):
        self.serve()
        proc = self.add(self.chain(), "PH/Sampler")
        self.assertFalse([l for l in proc.engine.replay_lines() if l.startswith("patch_set")])


class test_the_user_preset_keeps_the_file(samples_case):

    def saved(self, chain, name="Piano"):
        fake = self.serve()
        proc = self.add(chain, "PH/Sampler")
        proc.engine.my_data_dir = self.tmp
        proc.controllers_dict["P101_SAMPLE_FILE"].set_value(SPACED)
        path = proc.engine.save_preset(None, name)
        return fake, proc, path

    def test_a_saved_preset_names_the_file_and_loading_it_sends_it(self):
        chain = self.chain()
        fake, proc, path = self.saved(chain)
        with open(path) as f:
            self.assertEqual(json.load(f)["patch"], {SAMPLE: SPACED})
        other = self.add(chain, "PH/Sampler")
        other.engine.my_data_dir = self.tmp
        self.assertTrue(other.engine.set_preset(other, [path, None, "Piano", "user"]))
        self.assertEqual(fake.patches[1001], {SAMPLE: SPACED})
        self.assertEqual(other.controllers_dict["P101_SAMPLE_FILE"].value, SPACED, "and the controller shows it")


class sfz_folders(samples_case):

    def folders(self):
        self.my = os.path.join(self.tmp, "my")
        self.data = os.path.join(self.tmp, "data")
        files = {
            self.my: ["Mine/My Piano.sfz", "Mine/readme.txt"],
            self.data: ["Pianos/Salamander/Accurate Salamander Grand.sfz", "Pianos/Salamander/Samples/a0.wav",
                        "Pianos/Upright_Bright.sfz"],
        }
        for root, names in files.items():
            for name in names:
                path = os.path.join(root, "soundfonts", "sfz", name)
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "w") as f:
                    f.write("<region> sample=a0.wav\n")

    def roots(self, my, data):
        """The device's User and System roots, where Zynthian's engines and zynthian_portable_path read them (the
        basic engine's class), as a restart would set them; portable snapshot paths on (the option is off by default)."""
        patcher = mock.patch.object(portable_path, "_enabled", True)
        patcher.start()
        self.addCleanup(patcher.stop)
        for attr, value in (("my_data_dir", my), ("data_dir", data), ("ex_data_dir", os.path.join(self.tmp, "media"))):
            patcher = mock.patch.object(zynthian_basic_engine, attr, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def sfizz(self, chain=None, xconfig=None):
        self.folders()
        self.roots(self.my, self.data)
        proc = self.add(chain or self.chain(), "JV/Sfizz", xconfig=xconfig)
        proc.engine.my_data_dir, proc.engine.data_dir = self.my, self.data
        return proc


class test_an_sfz_is_browsed_as_the_sf_engine_does(sfz_folders):
    """L5: Sfizz under PH keeps what Zynthian's SF engine gives: a bank per soundfonts/sfz folder (User and System), a
    preset per SFZ file, the file chosen reaching the plugin as the patch_set of the property its TTL names (a type its
    TTL declares and Zynthian keeps a folder of: no plugin is named in the engine)."""

    def banks(self, proc):
        return [b for b in proc.engine.get_bank_list(proc) if b[0]]

    def test_the_banks_are_the_sfz_folders_then_factory_and_user(self):
        self.serve()
        proc = self.sfizz()
        names = [b[2] for b in proc.engine.get_bank_list(proc)]
        self.assertEqual(names, ["SD> User", "Mine", "SD> System", "Pianos", "Factory", "User"])

    def test_the_presets_are_the_sfz_files_of_the_bank_and_only_those(self):
        self.serve()
        proc = self.sfizz()
        pianos = [b for b in self.banks(proc) if b[2] == "Pianos"][0]
        presets = proc.engine.get_preset_list(pianos, proc)
        self.assertEqual([p[2] for p in presets], ["Salamander/Accurate Salamander Grand", "Upright Bright"])
        self.assertEqual([os.path.basename(p[0]) for p in presets], ["Accurate Salamander Grand.sfz", "Upright_Bright.sfz"])

    def test_a_plugin_whose_file_type_has_no_folder_has_only_factory_and_user(self):
        self.serve()
        self.folders()
        proc = self.add(self.chain(), "PH/Sampler")  # its type is wav: no soundfonts/wav
        proc.engine.my_data_dir, proc.engine.data_dir = self.my, self.data
        self.assertEqual([b[2] for b in proc.engine.get_bank_list(proc)], ["Factory", "User"])

    def test_a_chosen_preset_is_one_patch_set_on_the_ttls_property(self):
        fake = self.serve()
        proc = self.sfizz()
        proc.get_bank_list()
        proc.set_bank_by_name("Pianos")
        proc.load_preset_list()
        proc.set_preset_by_name("Upright Bright")
        wanted = os.path.join(self.data, "soundfonts", "sfz", "Pianos", "Upright_Bright.sfz")
        self.assertEqual(fake.patches[1000], {SFZFILE: wanted})
        self.assertEqual(proc.engine.read_path("sfzfile"), wanted, "patch_get says the plugin kept it")
        self.assertEqual(proc.controllers_dict["sfzfile"].value, wanted, "and the file controller shows it")

    def test_the_sfz_survives_a_snapshot_into_a_new_instance_by_preset_and_by_controller(self):
        """the round trip: choose in the browser, save the processor, a new instance loads it, the plugin is given the
        same SFZ (Zynthian's save is the processor's get_state, its restore the processor's set_state)"""
        fake = self.serve()
        chain = self.chain()
        proc = self.sfizz(chain)
        proc.get_bank_list()
        proc.set_bank_by_name("Pianos")
        proc.load_preset_list()
        proc.set_preset_by_name("Salamander/Accurate Salamander Grand")
        wanted = os.path.join(self.data, "soundfonts", "sfz", "Pianos", "Salamander", "Accurate Salamander Grand.sfz")
        self.assertEqual(fake.patches[1000], {SFZFILE: wanted})
        state = json.loads(json.dumps(proc.get_state()))
        portable = "<sfz:System>/Pianos/Salamander/Accurate Salamander Grand.sfz"
        self.assertEqual(state["controllers"]["sfzfile"]["value"], portable, "the snapshot names the file by its root")
        self.assertEqual(state["preset_info"][0], portable)
        self.assertEqual(state["bank_info"][0], "<sfz:System>/Pianos")
        again = self.sfizz(chain)
        self.assertEqual(fake.patches[1001], {})
        again.set_state(state)
        self.assertEqual(fake.patches[1001], {SFZFILE: wanted}, "the new instance has the SFZ the snapshot named")
        self.assertEqual(again.engine.read_path("sfzfile"), wanted)
        self.assertEqual(again.get_preset_name(), "Salamander/Accurate Salamander Grand")

    def test_the_snapshot_moves_with_the_soundfonts_root(self):
        """portable paths (owner 12-04): save, MOVE the soundfonts root, load: the same SFZ reads back by patch_get"""
        fake = self.serve()
        chain = self.chain()
        proc = self.sfizz(chain)
        proc.get_bank_list()
        proc.set_bank_by_name("Pianos")
        proc.load_preset_list()
        proc.set_preset_by_name("Upright Bright")
        state = json.loads(json.dumps(proc.get_state()))
        moved = os.path.join(self.tmp, "elsewhere")
        os.rename(self.data, moved)
        self.data = moved
        self.roots(self.my, moved)
        again = self.add(chain, "JV/Sfizz")
        again.engine.my_data_dir, again.engine.data_dir = self.my, moved
        again.set_state(state)
        wanted = os.path.join(moved, "soundfonts", "sfz", "Pianos", "Upright_Bright.sfz")
        self.assertEqual(fake.patches[1001], {SFZFILE: wanted})
        self.assertEqual(again.engine.read_path("sfzfile"), wanted)
        self.assertEqual(again.controllers_dict["sfzfile"].value, wanted)

    def test_a_file_under_no_root_is_kept_as_it_is(self):
        fake = self.serve()
        chain = self.chain()
        proc = self.sfizz(chain)
        outside = os.path.join(self.tmp, "mine.sfz")
        open(outside, "w").close()
        proc.controllers_dict["sfzfile"].set_value(outside)
        state = json.loads(json.dumps(proc.get_state()))
        self.assertEqual(state["controllers"]["sfzfile"]["value"], outside)
        again = self.sfizz(chain)
        again.set_state(state)
        self.assertEqual(fake.patches[1001], {SFZFILE: outside})


class test_a_native_sf_snapshot_plays_through_ph(sfz_folders):
    """L5, the job: a processor saved with Zynthian's native SF engine (sfizz_jack) loads its SFZ under the Sfizz LV2 in
    plugin-hostd as it was saved: its bank and preset rows in the native engine's own shape, the file by its portable
    path, read by the PH engine directly. No converter touches the state; the native rows are made by the native engine's
    own listing, and the save is the real processor's get_state."""

    def native_save(self, title):
        """The state a native SF processor saves after the user chose title in its browser."""
        from zyngine.zynthian_engine_sfizz import zynthian_engine_sfizz as native
        from zyngine.zynthian_processor import zynthian_processor
        roots = [("User", os.path.join(self.my, "soundfonts", "sfz")), ("System", os.path.join(self.data, "soundfonts", "sfz"))]
        bank = [b for b in native.get_bank_dirlist(recursion=2, root_bank_dirs=roots) if b[2] == "Pianos"][0]
        preset = [p for p in native._get_preset_list(bank) if p[2] == title][0]
        eng = object.__new__(native)  # never started: the save reads the processor's rows only
        eng.nickname, eng.preset_favs = "SF", {}
        proc = zynthian_processor("SF", {"TYPE": "MIDI Synth", "NAME": "Sfizz"}, id=1)
        proc.engine = eng
        proc.bank_info, proc.preset_info = bank, preset
        return json.loads(json.dumps(proc.get_state())), preset[0]

    def test_a_native_save_loads_the_same_sfz_under_ph(self):
        fake = self.serve()
        self.folders()
        self.roots(self.my, self.data)
        state, sfz = self.native_save("Upright Bright")
        self.assertEqual(state["processor_type"], "SF")
        self.assertEqual(state["preset_info"][0], "<sfz:System>/Pianos/Upright_Bright.sfz", "the native save is portable")
        proc = self.sfizz()
        proc.set_state(state)
        self.assertEqual(fake.patches[1000], {SFZFILE: sfz}, "the plugin was given the SFZ the native processor saved")
        self.assertEqual(proc.engine.read_path("sfzfile"), sfz, "patch_get reads it back")
        self.assertEqual(proc.get_preset_name(), "Upright Bright")

    def test_a_native_save_of_a_moved_device_loads_the_moved_sfz(self):
        """portable paths: the native save, the data root moved (another image), loaded under PH: the SFZ at its new place"""
        fake = self.serve()
        self.folders()
        self.roots(self.my, self.data)
        state, _ = self.native_save("Salamander")
        moved = os.path.join(self.tmp, "elsewhere")
        os.rename(self.data, moved)
        self.data = moved
        self.roots(self.my, moved)
        proc = self.add(self.chain(), "JV/Sfizz")
        proc.engine.my_data_dir, proc.engine.data_dir = self.my, moved
        proc.set_state(state)
        wanted = os.path.join(moved, "soundfonts", "sfz", "Pianos", "Salamander", "Accurate Salamander Grand.sfz")
        self.assertEqual(fake.patches[1000], {SFZFILE: wanted})
        self.assertEqual(proc.engine.read_path("sfzfile"), wanted)

    def test_an_old_absolute_native_save_loads_the_same_sfz(self):
        """a snapshot saved before portable paths names the SFZ by its absolute path: PH loads it as it is"""
        fake = self.serve()
        self.folders()
        self.roots(self.my, self.data)
        state, sfz = self.native_save("Upright Bright")
        state["preset_info"][0], state["bank_info"][0] = sfz, os.path.dirname(sfz)
        proc = self.sfizz()
        proc.set_state(state)
        self.assertEqual(fake.patches[1000], {SFZFILE: sfz})
        self.assertEqual(proc.engine.read_path("sfzfile"), sfz)


class test_the_opt_in_converter_changes_only_the_engine_code(sfz_folders):
    """tools/convert_snapshots_to_ph.py, run by hand only: a native SF slot becomes PH/Sfizz and its state is carried as
    it is (the PH engine reads it); without an LV2 build the slot stays. The original file is never written."""

    ENGINES = {"JV/Sfizz": {"URL": conv.NATIVE_FORMS["SF"], "TYPE": "MIDI Synth"}, "SF": {"URL": None, "TYPE": "MIDI Synth"}}

    def native_snapshot(self, sfz, bank):
        return {"schema_version": conv.SCHEMA_VERSION, "chains": {"1": {"slots": [{"1": "SF"}]}},
                "zs3": {"zs3-0": {"processors": {"1": {
                    "processor_type": "SF", "bank_info": bank, "bank_subdir_info": None,
                    "preset_info": [sfz, 0, "Upright Bright", "sfz", "Upright_Bright.sfz"], "preset_subdir_info": None,
                    "controllers": {"volume": {"value": 100}}}}}}}

    def test_the_slot_changes_and_the_state_is_carried(self):
        original = self.native_snapshot("<sfz:System>/Pianos/Upright_Bright.sfz", ["<sfz:System>/Pianos", None, "Pianos", None, "Pianos"])
        state = json.loads(json.dumps(original["zs3"]["zs3-0"]["processors"]["1"]))
        converted, rows = conv.convert_state(original, self.ENGINES)
        self.assertEqual(converted["chains"]["1"]["slots"], [{"1": "PH/Sfizz"}])
        self.assertEqual(rows[0][:3], ("1", "SF", "PH/Sfizz"))
        self.assertEqual(converted["zs3"]["zs3-0"]["processors"]["1"], state)

    def test_without_an_lv2_build_the_native_processor_stays(self):
        converted, rows = conv.convert_state(self.native_snapshot("/x.sfz", ["/", None, "x", None]), {"SF": {}})
        self.assertIsNone(converted)
        self.assertIn("no LV2 build", rows[0][3])


class test_the_real_reader_gives_the_file_property(unittest.TestCase):
    """zynthian_lv2.get_plugin_ports, reading a plugin's TTL through lilv, gives a list, and the engine's file properties
    are read from that list: a plugin with a patch:writable atom:Path property (sfizz's sfzfile) gets its file
    controller. The stand-ins above cannot say this: a dict there once hid a .values() that raised on every real plugin.
    Needs python3-lilv (a Zynthian, upstream's CI image); it skips, saying so, where lilv is a stub."""

    def setUp(self):
        if not isinstance(sys.modules.get("lilv"), types.ModuleType):
            self.skipTest("python3-lilv is not installed here: the real LV2 reader cannot run")
        self.lv2 = importlib.import_module("zyngine.zynthian_lv2")
        if not hasattr(self.lv2, "init_lilv"):
            self.skipTest("zyngine.zynthian_lv2 is a stand-in in this process, not the reader")
        saved = (self.lv2.world, self.lv2.lv2_signature)
        self.addCleanup(lambda: (setattr(self.lv2, "world", saved[0]), setattr(self.lv2, "lv2_signature", saved[1])))
        with mock.patch.dict(os.environ, {"LV2_PATH": FIXTURE_LV2}):
            self.lv2.init_lilv()

    def test_the_ports_are_a_list_holding_the_path_property(self):
        ports = self.lv2.get_plugin_ports(PATH_PROPERTY)
        self.assertIsInstance(ports, list)
        paths = [(p["symbol"], p["uri"], p["path_file_types"]) for p in ports if p["is_path"]]
        self.assertEqual(paths, [("sfzfile", PATH_PROPERTY + "#sfzfile", ["sfz"])])

    def test_the_engine_reads_its_file_property_from_it(self):
        engine = ph.zynthian_engine_plugin_hostd.__new__(ph.zynthian_engine_plugin_hostd)
        engine.plugin_uri, engine.nickname = PATH_PROPERTY, "PH/Path property"
        with self.assertNoLogs(level=logging.WARNING):
            properties = engine.path_properties()
        self.assertEqual(properties, [("sfzfile", "SFZ file", PATH_PROPERTY + "#sfzfile", ["sfz"])])
        self.assertEqual([symbol for symbol, _, _ in engine.param_list([])], ["volume"],
                         "the parameter fallback reads the same list, without the file")


if __name__ == "__main__":
    unittest.main()
