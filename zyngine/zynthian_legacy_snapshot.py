# ****************************************************************************
# ZYNTHIAN PROJECT: Zynthian Legacy Snapshots
#
# Legacy snapshots conversion
#
# Copyright (C) 2015-2026 Fernando Moyano <jofemodo@zynthian.org>
#                         Brian Walton <riban@zynthian.org>
#
# ****************************************************************************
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
# ****************************************************************************

import os
import logging
from math import ceil, log, log10
from json import JSONDecoder, loads
import base64

from zyngine.zynthian_chain_manager import zynthian_chain_manager
from zyngine import zynthian_state_manager
from zyngine.zynthian_engine_fluidsynth import zynthian_engine_fluidsynth
from zyngui import zynthian_gui_config

SNAPSHOT_SCHEMA_VERSION = 6

# LV2 soundfont players removed from zynthian (FluidPlug & AVL drums). Their soundfonts are in the SF2 collection.
# Engine key => (LV2 bundle, soundfont path relative to the SF2 directory)
REMOVED_SF2_PLUGINS = {
    "JV/AirFont320": ("AirFont320.lv2", "General MIDI/AirFont320.sf2"),
    "JV/FluidGM": ("FluidGM.lv2", "General MIDI/FluidR3_GM.sf2"),
    "JV/Fluid Bass": ("FluidBass.lv2", "Bass/FluidBass.sf2"),
    "JV/Fluid Brass": ("FluidBrass.lv2", "Brass/FluidBrass.sf2"),
    "JV/Fluid Chromatic Percussion": ("FluidChromPerc.lv2", "Percussion/FluidChromPerc.sf2"),
    "JV/Fluid Drums": ("FluidDrums.lv2", "Drums/FluidDrums.sf2"),
    "JV/Fluid Ensemble": ("FluidEnsemble.lv2", "Strings/FluidEnsemble.sf2"),
    "JV/Fluid Ethnic": ("FluidEthnic.lv2", "Ethnic/FluidEthnic.sf2"),
    "JV/Fluid Guitars": ("FluidGuitars.lv2", "Guitars/FluidGuitars.sf2"),
    "JV/Fluid Organs": ("FluidOrgans.lv2", "Organs/FluidOrgans.sf2"),
    "JV/Fluid Percussion": ("FluidPercussion.lv2", "Percussion/FluidPercussion.sf2"),
    "JV/Fluid Pianos": ("FluidPianos.lv2", "Pianos/FluidPianos.sf2"),
    "JV/Fluid Pipes": ("FluidPipes.lv2", "Woodwinds/FluidPipes.sf2"),
    "JV/Fluid Reeds": ("FluidReeds.lv2", "Woodwinds/FluidReeds.sf2"),
    "JV/Fluid SoundFX": ("FluidSoundFX.lv2", "Sound FX/FluidSoundFX.sf2"),
    "JV/Fluid Strings": ("FluidStrings.lv2", "Strings/FluidStrings.sf2"),
    "JV/Fluid SynthFX": ("FluidSynthFX.lv2", "Synths/FluidSynthFX.sf2"),
    "JV/Fluid SynthLeads": ("FluidSynthLeads.lv2", "Synths/FluidSynthLeads.sf2"),
    "JV/Fluid SynthPads": ("FluidSynthPads.lv2", "Synths/FluidSynthPads.sf2"),
    "JV/Drumkits Percussion": ("AVL_Drumkits_Perc.lv2", "Percussion/AVL_Drumkits_Perc.sf2"),
    "JV/Black Pearl 4A": ("Black_Pearl_4A.lv2", "Drums/Black_Pearl_4A.sf2"),
    "JV/Black Pearl 4B": ("Black_Pearl_4B.lv2", "Drums/Black_Pearl_4B.sf2"),
    "JV/Black Pearl 5": ("Black_Pearl_5.lv2", "Drums/Black_Pearl_5.sf2"),
    "JV/Red Zeppelin 4": ("Red_Zeppelin_4.lv2", "Drums/Red_Zeppelin_4.sf2"),
    "JV/Red Zeppelin 5": ("Red_Zeppelin_5.lv2", "Drums/Red_Zeppelin_5.sf2"),
    # AVL drums plugin: Black Pearl & Red Zeppelin kits are replaced by the closest FluidPlug kits
    "JV/Black Pearl Drumkit": ("avldrums.lv2", "Drums/Black_Pearl_4A.sf2"),
    "JV/Black Pearl Drumkit Multi": ("avldrums.lv2", "Drums/Black_Pearl_4A.sf2"),
    "JV/Red Zeppelin Drumkit": ("avldrums.lv2", "Drums/Red_Zeppelin_4.sf2"),
    "JV/Red Zeppelin Drumkit Multi": ("avldrums.lv2", "Drums/Red_Zeppelin_4.sf2"),
    "JV/Blonde Bop Drumkit": ("avldrums.lv2", "Drums/Blonde_Bop.sf2"),
    "JV/Blonde Bop Drumkit Multi": ("avldrums.lv2", "Drums/Blonde_Bop.sf2"),
    "JV/Blonde Bop HotRod Drumkit": ("avldrums.lv2", "Drums/Blonde_Bop_HotRod.sf2"),
    "JV/Blonde Bop HotRod Drumkit Multi": ("avldrums.lv2", "Drums/Blonde_Bop_HotRod.sf2"),
    "JV/Buskman's Holiday Percussion": ("avldrums.lv2", "Percussion/Buskmans_Holiday.sf2")
}


class zynthian_legacy_snapshot:

    def __init__(self, state_manager=None):
        self.state_manager = state_manager
        self.engine_info = zynthian_chain_manager.get_engine_info()
        self.snapshot = None

    def convert_file(self, fpath):
        """Converts legacy snapshot to current version

        fpath : Snapshot filename including path
        Returns : Dictionary representing zynthian state model
        """

        try:
            with open(fpath, "r") as fh:
                json = fh.read()
                snapshot = JSONDecoder().decode(json)
        except Exception as e:
            logging.error("Can't load snapshot '%s': %s" % (fpath, e))
            return None

        return self.convert_state(snapshot)

    def convert_state(self, snapshot):
        """Converts a legacy snapshot to current version

        snapshot : Snapshot as dictionary
        Returns : Current state model as dictionary or None if snapshot is more recent than current version
        """

        if "schema_version" not in snapshot:
            snapshot["schema_version"] = 0
        snapshot["schema_version"] = ceil(snapshot["schema_version"])
        if snapshot["schema_version"] > SNAPSHOT_SCHEMA_VERSION:
            return None
        self.snapshot = snapshot

        # Iterate through each version, applying fixes to move to next version
        for version in range(snapshot["schema_version"], SNAPSHOT_SCHEMA_VERSION):
            logging.info(f"Converting snapshot from schema V{version} to V{version+1}")
            getattr(self, f'version_{version}')()
        # Not a schema change: it depends on the installed plugins
        self.replace_removed_sf2_plugins()
        return self.snapshot

    def replace_removed_sf2_plugins(self):
        """Replace removed LV2 soundfont players by FluidSynth processors, playing the same soundfont & program.
        Only if the plugin is not installed.
        """
        try:
            chains = self.snapshot["chains"]
        except (KeyError, TypeError):
            return
        lv2_dpath = os.path.join(os.environ['ZYNTHIAN_PLUGINS_DIR'], "lv2")
        sf2_dpath = os.path.join(os.environ['ZYNTHIAN_DATA_DIR'], "soundfonts", "sf2")
        replaced = {}  # Soundfont path, indexed by processor id
        for chain in chains.values():
            for slot in chain.get("slots", []):
                for proc_id, eng_code in slot.items():
                    try:
                        bundle, sf2_relpath = REMOVED_SF2_PLUGINS[eng_code]
                    except (KeyError, TypeError):
                        continue
                    if os.path.isdir(os.path.join(lv2_dpath, bundle)):
                        continue
                    sf2_fpath = os.path.join(sf2_dpath, sf2_relpath)
                    sf2_fpath = zynthian_engine_fluidsynth.find_moved_soundfont(sf2_fpath) or sf2_fpath
                    logging.info(f"Replacing removed plugin '{eng_code}' by FluidSynth with '{sf2_fpath}'")
                    slot[proc_id] = "FS"
                    replaced[str(proc_id)] = sf2_fpath
        if not replaced:
            return

        presets = {}  # Soundfont presets, indexed by soundfont path
        for zs3 in self.snapshot.get("zs3", {}).values():
            for proc_id, proc_state in zs3.get("processors", {}).items():
                try:
                    sf2_fpath = replaced[str(proc_id)]
                except KeyError:
                    continue
                if sf2_fpath not in presets:
                    presets[sf2_fpath] = zynthian_engine_fluidsynth.read_sf2_presets(sf2_fpath)
                # Plugin's program control is the preset index (presets sorted by bank & program)
                try:
                    prog_index = int(proc_state["controllers"]["program"]["value"])
                except (KeyError, TypeError, ValueError):
                    prog_index = 0
                fname = os.path.basename(sf2_fpath)
                proc_state["bank_info"] = [sf2_fpath, None, os.path.splitext(fname)[0], None, fname]
                proc_state["bank_subdir_info"] = None
                proc_state["preset_subdir_info"] = None
                try:
                    bank, prog, name = presets[sf2_fpath][prog_index]
                    proc_state["preset_info"] = [f"{sf2_fpath}/{bank:03d}-{prog:03d} {name}",
                                                 [bank % 128, bank // 128, prog], name.replace('_', ' '), sf2_fpath]
                except IndexError:
                    proc_state.pop("preset_info", None)
                # Plugin controllers don't apply to FluidSynth
                proc_state["controllers"] = {}

    def version_5(self):
        # Convert snapshot schema V5 to V6

        # Aubionotes service replaced by the audio to MIDI converter (global processor), which has no enable
        # option: it works when its audio input and MIDI output are routed (as aubionotes' were)
        mp_state = self.snapshot.get("midi_profile_state")
        if isinstance(mp_state, dict):
            mp_state.pop("AUBIONOTES_ENABLED", None)
        for zs3 in self.snapshot.get("zs3", {}).values():
            midi_capture = zs3.get("midi_capture")
            if isinstance(midi_capture, dict) and "AUBIO:in" in midi_capture:
                aubio_cfg = midi_capture.pop("AUBIO:in")
                midi_capture.setdefault(zynthian_state_manager.AUDIO2MIDI_UID, aubio_cfg)

        # Convert MIDI CC binding
        def add_binding(target, key, bindings):
            # Merge bindings into target without sharing list references or adding duplicates
            dest = target.setdefault(key, [])
            for binding in bindings:
                binding = list(binding)
                if binding not in dest:
                    dest.append(binding)

        for zs3 in self.snapshot.get("zs3", {}).values():
            # Collect chain bindings (and remove them from the chain config) using the new key format
            chain_binding = {}
            for chain_id, chain_cfg in zs3.get("chains", {}).items():
                midi_learn = chain_cfg.pop("midi_learn", None)
                if not midi_learn:
                    continue
                for key, bindings in midi_learn.items():
                    try:
                        new_key = f"{int(chain_id):02X}{int(key):04X}"
                    except (ValueError, TypeError):
                        logging.warning(f"Ignoring invalid MIDI learn key '{key}' in chain {chain_id}")
                        continue
                    add_binding(chain_binding, new_key, bindings)

            for dev, dev_cfg in zs3.get("midi_capture", {}).items():
                old_learn = dev_cfg.get("midi_learn", {})
                new_learn = {}
                for key, bindings in old_learn.items():
                    try:
                        new_key = f"ff{int(key):04X}"
                    except (ValueError, TypeError):
                        # Not a decimal int, so assume the key is already in the new hex format
                        new_key = key
                    add_binding(new_learn, new_key, bindings)
                # Chain bindings applied to any device in the old model, so add them to every device
                if dev not in ("zynseq:output", "CV/Gate", "zynmidi"):
                    for key, bindings in chain_binding.items():
                        add_binding(new_learn, key, bindings)
                dev_cfg["midi_learn"] = new_learn

        # Convert mixer fader law
        fader_unity = 0.75  # Must match FADER_UNITY in mixer.c
        fader_headroom_db = -zynthian_gui_config.fader_zero_db
        fader_exp = fader_headroom_db / (1.0 - fader_unity) * fader_unity * log(10.0) / 20.0

        def legacy_level_to_fader_level(level):
            # Convert a legacy level (linear gain) to a fader position, i.e. gainToLevel() in mixer.c
            try:
                gain = float(level)
            except (ValueError, TypeError):
                return level
            if gain <= 0.0:
                fader_level = 0.0
            elif gain >= 1.0:
                # Not expected from legacy snapshots but handle it, clipped to top of throw
                fader_level = min(1.0, fader_unity + (1.0 - fader_unity) * 20.0 * log10(gain) / fader_headroom_db)
            else:
                fader_level = fader_unity * gain ** (1.0 / fader_exp)
            return round(fader_level, 6)

        # Find the mixer processors (channel strips and mixbuses)
        mixer_ids = {str(zynthian_state_manager.MAIN_MIXBUS_ID)}
        for chain_cfg in self.snapshot.get("chains", {}).values():
            for slot in chain_cfg.get("slots", []):
                if not isinstance(slot, dict):
                    continue
                for proc_id, proc_type in slot.items():
                    if proc_type in ("MI", "MR"):
                        mixer_ids.add(str(proc_id))

        for zs3 in self.snapshot.get("zs3", {}).values():
            for proc_id, proc_cfg in zs3.get("processors", {}).items():
                if str(proc_id) not in mixer_ids:
                    continue
                for symbol in ("level", "aux_level"):
                    ctrl_cfg = proc_cfg.get("controllers", {}).get(symbol)
                    if not isinstance(ctrl_cfg, dict):
                        continue
                    for key in ("value", "midi_cc_val1", "midi_cc_val2"):
                        if key in ctrl_cfg:
                            ctrl_cfg[key] = legacy_level_to_fader_level(ctrl_cfg[key])

    def version_4(self):
        # Convert snapshot from schema V4 to V5

        mixer_map = {16: zynthian_state_manager.MAIN_MIXBUS_ID} # Map of "MI" mixer proc id indexed by old mixer chan
        if "chains" in self.snapshot:
            # Get list of used processor ids:
            proc_ids = []
            for chain_config in self.snapshot["chains"].values():
                if "slots" in chain_config:
                    for slot in chain_config["slots"]:
                        for id in slot:
                            proc_ids.append(int(id))
            if proc_ids:
                proc_ids.sort()
                next_id = proc_ids[-1] + 1
            else:
                next_id = 1

            # Insert mixer processors in audio chains and remove mixer channel/fader refs
            audio_procs = []
            for id, info in self.engine_info.items():
                if info["TYPE"] ==  "Audio Effect":
                    audio_procs.append(id)
            for chain_id, chain_config in self.snapshot["chains"].items():
                try:
                    mixer_chan = chain_config.pop("mixer_chan")
                    if "slots" not in chain_config:
                        chain_config["slots"] = []
                    try:
                        fader_pos = chain_config.pop("fader_pos")
                        for slot in chain_config["slots"]:
                            proc_type = list(slot.values())[0]
                            if proc_type in audio_procs:
                                break
                            fader_pos += 1
                    except:
                        fader_pos = len(chain_config["slots"])
                    if chain_id == "0":
                        chain_config["slots"].insert(fader_pos, {str(zynthian_state_manager.MAIN_MIXBUS_ID):"MR"})
                    else:
                        chain_config["slots"].insert(fader_pos, {str(next_id):"MI"})
                        mixer_map[int(mixer_chan)] = int(next_id)
                        next_id += 1
                except:
                    pass
                if "midi_cc" in chain_config:
                    # Chain MIDI CC mapping => base state (zs3-0) processor controllers.
                    # Processor ids are converted to int below. Reuse the existing key, whatever its type, so
                    # a processor is never duplicated. New keys are strings, as when loaded from JSON.
                    zs3 = self.snapshot.setdefault("zs3", {}).setdefault("zs3-0", {})
                    zs3.setdefault("processors", {})
                    for cc, cfg in chain_config["midi_cc"].items():
                        proc_id = str(int(cfg[0]))
                        proc_id = next((k for k in zs3["processors"] if str(k) == proc_id), proc_id)
                        symbol = cfg[1]
                        zs3["processors"].setdefault(proc_id, {"controllers":{}})
                        zs3["processors"][proc_id].setdefault("controllers", {})
                        zs3["processors"][proc_id]["controllers"].setdefault(symbol, {})
                        zs3["processors"][proc_id]["controllers"][symbol].setdefault("midi_cc", [chain_id, None, int(cc), 0])

        if "zs3" in self.snapshot:
            for zs3 in self.snapshot["zs3"].values():
                try:
                    mixer = zs3.pop("mixer")
                    zs3.setdefault("chains", {})
                    zs3.setdefault("processors", {})
                    # convert proc_id from sting to int
                    for proc_id in list(zs3["processors"]):
                        zs3["processors"][int(proc_id)] = zs3["processors"].pop(proc_id)
                    for chan, proc_id in mixer_map.items():
                        key = f"chan_{chan:02d}"
                        proc_id = int(proc_id)
                        if key in mixer:
                            for param, val in mixer[key].items():
                                zs3["processors"].setdefault(proc_id, {})
                                zs3["processors"][proc_id].setdefault("controllers", {})
                                zs3["processors"][proc_id]["controllers"][param]={"value":val}
                    if "midi_learn" in mixer:
                        for key, conf in mixer["midi_learn"].items():
                            chan, cc = key.split(",")
                            strip_id = conf[0]
                            proc_id = int(mixer_map[int(strip_id)])
                            symbol = conf[1]
                            zs3["processors"].setdefault(proc_id, {"controllers":{}})
                            zs3["processors"][proc_id]["controllers"].setdefault(symbol, {})
                            zs3["processors"][proc_id]["controllers"][symbol].setdefault("midi_cc", [None, int(chan), int(cc), 0])
                except:
                    pass
                if "chains" in zs3:
                    for chain_id, cfg in zs3["chains"].items():
                        if "midi_cc" in cfg:
                            for cc, midi_cfgs in cfg["midi_cc"].items():
                                for midi_cfg in midi_cfgs:
                                    proc_id = int(midi_cfg[0])
                                    symbol = midi_cfg[1]
                                    zs3["processors"].setdefault(proc_id, {"controllers":{}})
                                    zs3["processors"][proc_id]["controllers"].setdefault(symbol, {})
                                    zs3["processors"][proc_id]["controllers"][symbol].setdefault("midi_cc", [int(chain_id), None, int(cc), 0])
                """ This is not saved correctly in previous versions - no MIDI channel so ignore here.
                if "midi_capture" in zs3:
                    for uid, cfg in zs3["midi_capture"].items():
                        if "midi_cc" in cfg:
                            for cc, midi_cfgs in cfg["midi_cc"].items():
                                for midi_cfg in midi_cfgs:
                                    proc_id = int(midi_cfg[0])
                                    symbol = midi_cfg[1]
                                    dev = zynautoconnect.get_midi_in_devid_by_uid(uid)
                                    if dev is None:
                                        dev_ex = 0
                                    else:
                                        dev_ex = (2 ** 32 - 1) ^ (1 << dev)
                                    zs3["processors"].setdefault(proc_id, {"controllers":{}})
                                    zs3["processors"][proc_id]["controllers"].setdefault(symbol, {})
                                    zs3["processors"][proc_id]["controllers"][symbol].setdefault("midi_cc", [None, int(chan), int(cc), dev_ex])
                """


    def version_3(self):
        # Convert snapshot from schema V3 to V4

        # Convert binary seq to json

        fpath = "/tmp/snapshot.zynseq"
        try:
            # Save RIFF data to tmp file
            b64_bytes = self.snapshot["zynseq_riff_b64"].encode("utf-8")
            binary_riff_data = base64.decodebytes(b64_bytes)
            with open(fpath, "wb") as fh:
                fh.write(binary_riff_data)
            a = self.state_manager.zynseq.libseq.convertToJson(bytes(fpath, "utf-8")).decode("utf-8")
            self.state_manager.zynseq.libseq.freeState()
            self.snapshot["zynseq"] = loads(a)
            del self.snapshot["zynseq_riff_b64"]
            for scene in self.snapshot["zynseq"]["scenes"]:
                num_seq = len (scene["phrases"][0]["sequences"])
                for phrase_idx, phrase in enumerate(scene["phrases"]):
                    for seq in range(num_seq):
                        try:
                            if phrase["sequences"][seq]:
                                continue
                        except:
                            if seq == 0:
                                del scene["phrases"][phrase_idx]
                            break
                        phrase["sequences"][seq] = {
                            'followAction': 1,
                            'followParam': 0,
                            'group': seq,
                            'tracks': [{'chan': seq}]}


        except Exception as e:
            logging.warning(e)

    def version_2(self):
        # Convert snapshot from schema V2 to V3

        # Fix CC bpass-through
        for chain, chain_conf in self.snapshot["chains"].items():
            cc_route = [64, 66, 67, 69]
            try:
                for cc, val in enumerate(chain_conf["cc_route"]):
                    if val:
                        cc_route.append(cc)
            except:
                pass
            chain_conf["cc_route"] = cc_route

    def version_1(self):
        # Convert snapshot from schema V1 to V2

        # This conversion needs a running state manager
        if not self.state_manager:
            return

        # Migrate stored Output Level values
        try:
            amixer_ctrls = self.snapshot["alsa_mixer"]["controllers"]
            for symbol in ["Digital_0", "Digital_1"]:
                v = amixer_ctrls[symbol]["value"]
                amixer_ctrls[symbol]["value"] = self.state_manager.alsa_mixer_processor.controllers_dict[symbol].ticks[v]
        except:
            pass

    def version_0(self):
        # Convert legacy snapshots from before we started to use schema versioning
        self.convert_old_legacy()
        self.jackname_counters = {}
        self.aeolus_count = 0
        self.setBfree_count = 0

        state = {
            "schema_version": SNAPSHOT_SCHEMA_VERSION,
            "midi_profile_state": {},
            'chains': {},
            "zs3": {
                "zs3-0": {
                    "title": "Last state",
                    "chains": {},
                    "processors": {},
                    "mixer": {},
                },
            },
            "engine_config": {},
            "audio_recorder_armed": [],
            "zynseq_riff_b64": "",
            "alsa_mixer": {},
            "zyngui": {
                "processors": {}
            }
        }

        try:
            state["zs3"]["zs3-0"]["active_chain"] = int(f"{self.snapshot['index']:02d}") + 1
        except:
            pass

        try:
            state["last_snapshot_fpath"] = self.snapshot["last_snapshot_fpath"]
        except:
            pass

        try:
            state["midi_profile_state"] = self.snapshot["midi_profile_state"]
            single_active_channel = state["midi_profile_state"]["SINGLE_ACTIVE_CHANNEL"]
        except:
            single_active_channel = True

        try:
            for id, value in self.snapshot["extended_config"].items():
                if value:
                    state["engine_config"][id] = value
        except:
            pass

        try:
            state["audio_recorder_armed"] = self.snapshot["audio_recorder_armed"]
        except:
            pass

        try:
            state["zynseq_riff_b64"] = self.snapshot["zynseq_riff_b64"]
        except:
            pass

        note_range_state = []
        if "note_range" in self.snapshot:
            if len(self.snapshot["note_range"]) == 16:
                note_range_state = self.snapshot["note_range"]

        # Get processors
        processors = {}
        chains = {}
        global_midi_cc = {}

        for proc_id, layer in enumerate(self.snapshot["layers"]):
            if layer['engine_nick'] == "AI":
                continue
            if layer['engine_nick'] == "MX":
                try:
                    state["alsa_mixer"]["controllers"] = layer["controllers_dict"]
                except:
                    pass
                continue

            midi_chan = layer["midi_chan"]
            chain_id = midi_chan + 1
            if chain_id > 16:
                chain_id = 0
            if chain_id not in chains:
                chains[chain_id] = {
                    "midi_processors": [],  # Temporary list of processors in chain - used to build slots
                    "synth_processors": [],  # Temporary list of processors in chain - used to build slots
                    "audio_processors": [],  # Temporary list of processors in chain - used to build slots
                    "mixer_chan": midi_chan,
                    "midi_chan": None,
                    "slots": []
                }
                chain_state = {
                    "audio_out": [],
                    "midi_thru": False,
                    "audio_in": [],
                    "audio_thru": False
                }
                if midi_chan < 16:
                    chains[chain_id]["midi_chan"] = midi_chan
                    chain_state["note_low"] = note_range_state[midi_chan]["note_low"]
                    chain_state["note_high"] = note_range_state[midi_chan]["note_high"]
                    chain_state["transpose_octave"] = note_range_state[midi_chan]["octave_trans"]
                    chain_state["transpose_semitone"] = note_range_state[midi_chan]["halftone_trans"]
                else:
                    chain_id = 0
                chain_state["midi_cc"] = {}

                if "controllers_dict" in layer:
                    for symbol, cfg in layer["controllers_dict"].items():
                        try:
                            midi_learn_cc = cfg.pop("midi_learn_cc")
                            if "midi_learn_chan" in cfg:
                                midi_learn_chan = cfg.pop("midi_learn_chan")
                                if midi_learn_chan not in global_midi_cc:
                                    global_midi_cc[midi_learn_chan] = {}
                                if midi_learn_cc not in global_midi_cc[midi_learn_chan]:
                                    global_midi_cc[midi_learn_chan][midi_learn_cc] = [
                                    ]
                                global_midi_cc[midi_learn_chan][midi_learn_cc].append(
                                    (proc_id, symbol))
                                # TODO: Add global midi learn to midi capture
                            # TODO: Do not add global midi learn to chain
                            if midi_learn_cc not in chain_state["midi_cc"]:
                                chain_state["midi_cc"][midi_learn_cc] = []
                            chain_state["midi_cc"][midi_learn_cc].append(
                                (proc_id, symbol))
                        except:
                            pass
                # Save chain_state in state data struct
                state["zs3"]["zs3-0"]["chains"][chain_id] = chain_state

            jackname = self.build_jackname(layer["engine_name"], midi_chan)
            try:
                for input in self.snapshot["audio_capture"][jackname]:
                    if input.startswith("system:capture_"):
                        state["zs3"]["zs3-0"]["chains"][chain_id]["audio_in"].append(int(input.split("_")[1]))
            except:
                pass

            # Get engine info
            try:
                info = self.engine_info[layer['engine_nick']]
            except:
                info = {}
            if info and not jackname.startswith("audioin"):
                if info["TYPE"] == "Audio Effect":
                    chains[chain_id]["audio_processors"].append(jackname)
                elif info["TYPE"] == "MIDI Tool":
                    chains[chain_id]["midi_processors"].append(jackname)
                else:
                    chains[chain_id]["synth_processors"].append(jackname)
                if jackname.startswith("aeolus"):
                    layer["bank_info"] = ("General", 0, "General")
                    layer["preset_info"][0] = layer["preset_info"][2]
                processors[jackname] = {
                    "id": proc_id,
                    "info": info,
                    "nick": layer["engine_nick"],
                    "midi_chan": midi_chan,
                    "bank_info": layer["bank_info"],
                    "preset_info": layer["preset_info"],
                    "controllers": layer["controllers_dict"],
                }
                if not layer["bank_info"]:
                    processors[jackname]["bank_info"] = [
                        "None", None, "None", None]
                if not layer["preset_info"]:
                    processors[jackname]["preset_info"] = layer["preset_index"]

                # Add zyngui specific stuff (should maybe be in GUI code?)
                state["zyngui"]["processors"][proc_id] = {}
                if "show_fav_presets" in layer:
                    state["zyngui"]["processors"][proc_id]["show_fav_presets"] = layer["show_fav_presets"]
                if "active_screen_index" in layer and layer["active_screen_index"] >= 0:
                    state["zyngui"]["processors"][proc_id]["active_screen_index"] = layer["active_screen_index"]

        # Create map of audio only channels for 'sidechaining'
        audio_only_chains = {}
        for chain_id, chain in chains.items():
            if len(chain["midi_processors"]) + len(chain["synth_processors"]) > 0 or len(chain["audio_processors"]) == 0:
                continue
            audio_only_chains[chain_id] = None

        aeolus_done = False
        setBfree_done = False
        for chain_id, chain in chains.items():
            audio_out = []
            midi_out = []
            # Add audio slots
            proc_count = len(chain["audio_processors"])
            if proc_count > 0:
                slot = []
                # Populate last slot
                for proc in chain["audio_processors"]:
                    if proc in self.snapshot["audio_routing"]:
                        last_slot = True
                        route = self.snapshot["audio_routing"][proc]
                        for dst in route:
                            if dst in chain["audio_processors"]:
                                last_slot = False
                                break  # processor feeds another processor so not in last slot
                        if last_slot:
                            slot.append(proc)
                            audio_out = route
                            proc_count -= 1
                    else:
                        logging.warning(
                            f"No audio routing info for processor {proc} in chain {chain_id}!")

                if slot:
                    chain["slots"].insert(0, slot)

                # Populate rest of slots
                while proc_count > 0:
                    slot = []
                    for proc in chain["audio_processors"]:
                        if proc in self.snapshot["audio_routing"]:
                            route = self.snapshot["audio_routing"][proc]
                            for dst in route:
                                if dst in chain["slots"][0]:
                                    slot.append(proc)
                                    if not audio_out:
                                        audio_out = route
                                    proc_count -= 1
                                    if proc_count < 1:
                                        break
                        else:
                            proc_count -= 1
                            logging.warning(
                                f"No audio routing info for processor {proc} in chain {chain_id}!")

                        if proc_count < 1:
                            break

                    if slot:
                        chain["slots"].insert(0, slot)

            # Add synth slot
            if chain["synth_processors"]:
                chain["slots"].insert(0, chain["synth_processors"])
                if not chain["audio_processors"]:
                    try:
                        proc_name = chain["synth_processors"][0]
                        if (proc_name == "aeolus" and aeolus_done) or (proc_name == "setBfree" and setBfree_done):
                            chain["mixer_chan"] = None
                        else:
                            audio_out = self.snapshot["audio_routing"][chain["synth_processors"][0]]
                            if proc_name == "aeolus":
                                aeolus_done = True
                            if proc_name == "setBfree":
                                setBfree_done = True
                    except:
                        pass  # MIDI only chains for synth engines should be ignored

            # Add MIDI slots
            proc_count = len(chain["midi_processors"])
            if proc_count > 0:
                slot = []
                # Populate last slot
                for proc in chain["midi_processors"]:
                    last_slot = True
                    route = self.snapshot["midi_routing"][proc]
                    for dst in route:
                        if dst in chain["midi_processors"]:
                            last_slot = False
                            break  # processor feeds another processor so not in last slot
                    if last_slot:
                        slot.append(proc)
                        if not chain["synth_processors"]:
                            midi_out = route
                        proc_count -= 1
                if slot:
                    chain["slots"].insert(0, slot)
                while proc_count > 0:
                    slot = []
                    for proc in chain["midi_processors"]:
                        route = self.snapshot["midi_routing"][proc]
                        for dst in route:
                            if dst in chain["slots"][0]:
                                slot.append(proc)
                                proc_count -= 1
                                if proc_count < 1:
                                    break
                        if proc_count < 1:
                            break
                    if slot:
                        chain["slots"].insert(0, slot)

            if chain["midi_processors"] and not chain["synth_processors"] and not chain["audio_processors"]:
                state["zs3"]["zs3-0"]["chains"][chain_id]["midi_thru"] = True
                chain["mixer_chan"] = None
                audio_out = []
            if not chain["midi_processors"] and not chain["synth_processors"]:
                state["zs3"]["zs3-0"]["chains"][chain_id]["audio_thru"] = True
                chain["midi_chan"] = None
                if chain["mixer_chan"] > 16:
                    chain["mixer_chan"] = 16

            # Fix-up audio outputs
            if chain_id == 0:
                state["zs3"]["zs3-0"]["chains"][chain_id]["audio_out"].append("system:playback_[1,2]$")
            else:
                for out in audio_out:
                    if out == "mixer":
                        state["zs3"]["zs3-0"]["chains"][chain_id]["audio_out"].append(0)
                    elif isinstance(out, int):
                        state["zs3"]["zs3-0"]["chains"][chain_id]["audio_out"].append(out)

            state["zs3"]["zs3-0"]["chains"][chain_id]["midi_out"] = midi_out
            fixed_slots = []
            for slot in chain["slots"]:
                fixed_slot = {}
                for processor in slot:
                    fixed_slot[f"{processors[processor]['id']}"] = f"{processors[processor]['nick']}"
                if fixed_slot:
                    fixed_slots.append(fixed_slot)
            chain["slots"] = fixed_slots

            if chain_id in audio_only_chains:
                audio_only_chains[chain_id] = chain['audio_processors'][0]

            chain.pop("midi_processors")
            chain.pop("synth_processors")
            chain.pop("audio_processors")

        # Fix main chain
        try:
            chains[0] = chains.pop(257)
            chains[0]["midi_chan"] = None
            # chains[0]["mixer_chan"] = None
        except:
            pass

        state["chains"] = chains

        # ZS3
        state["zs3"]["zs3-0"]["mixer"] = {}
        try:
            if isinstance(self.snapshot["mixer"], dict):
                state["zs3"]["zs3-0"]["mixer"] = self.snapshot["mixer"]
            else:
                for i, mixer_ch in enumerate(self.snapshot["mixer"]):
                    state["zs3"]["zs3-0"]["mixer"][f"chan_{i:02d}"] = mixer_ch
        except:
            pass

        for proc in processors.values():
            state["zs3"]["zs3-0"]["processors"][proc["id"]] = {
                "bank_info": proc["bank_info"],
                "preset_info": proc["preset_info"],
                "controllers": proc["controllers"]
            }

        next_id = 1
        if "learned_zs3" in self.snapshot:
            for zs3 in self.snapshot["learned_zs3"]:
                # Ignore channel if "stage mode" is enabled
                if not single_active_channel and "midi_learn_chan" in zs3:
                    midi_chan = zs3["midi_learn_chan"]
                else:
                    midi_chan = None
                if "midi_learn_prognum" in zs3:
                    midi_pgm = zs3["midi_learn_prognum"]
                else:
                    midi_chan = None
                    midi_pgm = None
                if midi_pgm is None:
                    zs3_id = f"zs3-{next_id}"
                    next_id += 1
                elif midi_chan is None:
                    zs3_id = f"*/{midi_pgm}"
                else:
                    zs3_id = f"{midi_chan}/{midi_pgm}"

                zs3_title = zs3["zs3_title"]
                if zs3_title == "New ZS3":
                    zs3_title = zs3_id

                state["zs3"][zs3_id] = {
                    "title": zs3_title,
                    "active_chain": int(zs3['index']) + 1,
                    "chains": {},
                    "processors": {},
                    "midi_learn_cc": {
                        "absolute": {},
                        "chain": {}
                    },
                    "mixer": zs3["mixer"]
                }
                self.jackname_counters = {}
                self.aeolus_count = 0
                self.setBfree_count = 0
                for layer in zs3["layers"]:
                    jackname = self.build_jackname(
                        layer["engine_name"], layer["midi_chan"])
                    if jackname in processors:
                        if jackname.startswith("aeolus"):
                            layer["bank_info"] = ("General", 0, "General")
                            layer["preset_info"][0] = layer["preset_info"][2]
                        proc = processors[jackname]
                        state["zs3"][zs3_id]["processors"][proc["id"]] = {
                            "bank_info": layer["bank_info"],
                            "preset_info": layer["preset_info"],
                            "controllers": layer["controllers_dict"]
                        }

                for chain_id, chain in chains.items():
                    chain_state = {
                        # "audio_out": [],
                        # "midi_thru": False,
                        # "audio_in": [],
                        # "audio_thru": False,
                        # "midi_cc": {}
                    }
                    midi_chan = chain["midi_chan"]
                    if isinstance(midi_chan, int) and midi_chan < 16:
                        chain_state["note_low"] = note_range_state[midi_chan]["note_low"]
                        chain_state["note_high"] = note_range_state[midi_chan]["note_high"]
                        chain_state["transpose_octave"] = note_range_state[midi_chan]["octave_trans"]
                        chain_state["transpose_semitone"] = note_range_state[midi_chan]["halftone_trans"]
                    # Save chain_state in state data struct
                    state["zs3"][zs3_id]["chains"][chain_id] = chain_state

        # Fix ZS3 mixer MIDI learn
        for zs3 in state["zs3"].values():
            if "mixer" in zs3:
                zs3["mixer"]["midi_learn"] = {}
                for strip, config in zs3["mixer"].items():
                    if strip == "main":
                        strip_id = 16
                    else:
                        try:
                            strip_id = int(strip.split('_')[1])
                            if strip_id > 16:
                                strip_id = 16
                        except:
                            continue
                    for symbol, params in config.items():
                        try:
                            if 'midi_learn_chan' in params:
                                chan = params.pop('midi_learn_chan')
                            else:
                                chan = None
                            if 'midi_learn_cc' in params:
                                cc = params.pop('midi_learn_cc')
                            else:
                                cc = None
                            if cc is not None and chan is not None:
                                zs3["mixer"]["midi_learn"][f"{chan},{cc}"] = [
                                    strip_id, symbol]
                        except:
                            pass
                        try:
                            config[symbol] = config[symbol]["value"]
                        except:
                            pass

        # Fix audio routing
        for id, zs3 in state["zs3"].items():
            if "chains" in zs3:
                for chain_id, chain in zs3["chains"].items():
                    """
                    mout = False
                    out = []
                    for aout in chain["audio_out"]:
                        try:
                            out.append(processors[aout]['id'])
                        except:
                            if not aout.startswith("system:playback_"):
                                out.append(aout)
                            else:
                                mout = True
                    chain["audio_out"] = out.copy()
                    if mout and "mixer" not in chain["audio_out"]:
                        chain["audio_out"].append("mixer")
                    """
                    if chain_id == 0:
                        if state["chains"][0]["slots"]:
                            chain["audio_in"] = ["zynmixer:send"]
                        else:
                            chain["audio_in"] = []

                    # TODO: Handle multiple outputs... Identify single common processor chain to move to main chain.

        # Emulate clone by setting destination midi channel to source midi channel
        if "clone" in self.snapshot:
            active_midi_channel = "0"
            for clone_from_chan, clone_cfg in enumerate(self.snapshot["clone"]):
                for clone_to_chan, cfg in enumerate(clone_cfg):
                    try:
                        if cfg["enabled"]:
                            state["chains"][clone_to_chan +
                                            1]["midi_chan"] = state["chains"][clone_from_chan + 1]["midi_chan"]
                            active_midi_channel = "1"
                    except Exception as e:
                        logging.warning(
                            "Failed to emulate cloning from {clone_from_chan} to {clone_to_chan}")

            state["midi_profile_state"]["ACTIVE_CHANNEL"] = active_midi_channel

        self.snapshot = state
        return

    def build_jackname(self, engine_name, midi_chan):
        """Build the legacy jackname for the engine name

        engine_name : Engine type name
        midi_chan : Engine MIDI channel
        Returns : Jackname as string
        """

        if engine_name.startswith("Jalv/"):
            name = engine_name[5:]
        else:
            name = engine_name

        if name == "LinuxSampler":
            if name not in self.jackname_counters:
                self.jackname_counters[name] = 0
            jackname = f"LinuxSampler:CH{self.jackname_counters[name]}_"
            self.jackname_counters[name] += 1
        elif name == "Audio Input":
            jackname = f"audioin-{midi_chan:02d}"
        elif name == "ZynAddSubFX":
            if name not in self.jackname_counters:
                self.jackname_counters[name] = 0
            jackname = f"zynaddsubfx:part{self.jackname_counters[name]}/"
            self.jackname_counters[name] += 1
        elif name == "FluidSynth":
            if name not in self.jackname_counters:
                self.jackname_counters[name] = 0
            jackname = f"fluidsynth:(l|r)_{self.jackname_counters[name]:02d}"
            self.jackname_counters[name] += 1
        elif name == "Aeolus":
            if self.aeolus_count:
                jackname = f"aeolus{self.aeolus_count}"
            else:
                jackname = "aeolus"
            self.aeolus_count += 1
        elif name == "setBfree":
            if self.setBfree_count:
                jackname = f"setBfree{self.setBfree_count}"
            else:
                jackname = "setBfree"
            self.setBfree_count += 1
        elif name.startswith("Pianoteq"):
            jackname = "Pianoteq"
        elif name == "SooperLooper":
            jackname = "sooperlooper"
        else:
            if name in ["Sfizz"]:
                name = name.lower()
            if name not in self.jackname_counters:
                self.jackname_counters[name] = 0
            jackname = f"{name.replace(' ', '_')}-{self.jackname_counters[name]:02d}"
            self.jackname_counters[name] += 1

        return jackname

    def convert_old_legacy(self):
        """Convert from older legacy snapshot format state
        state : Dictionary containing state model
        Returns : State fixed to newer legacy format
        """

        newer = True
        if "layers" in self.snapshot:
            for layer in self.snapshot["layers"]:
                if "zs3_list" in layer:
                    newer = False
                    break
        if newer:
            return self.snapshot

        zs3_index = 0
        for midi_chan in range(0, 16):
            for prog_num in range(0, 128):
                lstates = [None] * len(self.snapshot['layers'])
                note_range = [None] * 16
                root_layer_index = None
                for li, lss in enumerate(self.snapshot['layers']):
                    if 'zs3_list' in lss and midi_chan == lss['midi_chan']:
                        lstate = lss['zs3_list'][prog_num]
                        if not lstate:
                            continue
                        try:
                            root_layer_index = self.root_layers.index(
                                self.layers[li])
                        except:
                            pass
                        lstate['engine_name'] = lss['engine_name']
                        lstate['engine_nick'] = lss['engine_nick']
                        lstate['engine_jackname'] = self.layers[li].engine.jackname
                        lstate['midi_chan'] = midi_chan
                        lstate['show_fav_presets'] = lss['show_fav_presets']
                        if 'active_screen_index' in lstate:
                            lstate['current_screen_index'] = lstate['active_screen_index']
                            del lstate['active_screen_index']
                        if 'note_range' in lstate:
                            # TODO: Move to ZS3
                            if lstate['note_range']:
                                note_range[midi_chan] = lstate['note_range']
                            del lstate['note_range']
                        lstates[li] = lstate

                if root_layer_index is not None:
                    zs3_new = {
                        'index': root_layer_index,
                        'layers': lstates,
                        'note_range': note_range,
                        'zs3_title': "Legacy ZS3 #{}".format(zs3_index + 1),
                        'midi_learn_chan': midi_chan,
                        'midi_learn_prognum': prog_num
                    }
                    self.learned_zs3.append(zs3_new)
                    # logging.debug("ADDED LEGACY ZS3 #{} => {}".format(zs3_index, zs3_new))
                    zs3_index += 1