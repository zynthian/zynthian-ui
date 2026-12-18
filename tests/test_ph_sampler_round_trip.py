# -*- coding: utf-8 -*-
#
# The samplers rule (owner 2026-12-04, 2026-12-10), on REAL plugins under a REAL plugin-hostd, in the virtual Zynthian:
# a sampler loads a sample from the user's data root, a Zynthian snapshot is saved, the data root MOVES (another image,
# another device), and the snapshot loads to the same sample, read back from the plugin and heard.
#
# Run by the zynthian-container CI job (openmixer-ops tools/zynthian-container, on our runners: its smoke step
# ph-samplers), inside the container, with OMX_ZYNTHIAN_CONTAINER=1; anywhere else every test skips, saying why (the
# openmixer-tests workflow has no JACK, no samplers and no zynthian-sys). Each case is one sampler at one placement
# (own: a worker of its own; chain: a chain's worker), driven the way the PH engine drives it:
#
#   - the daemon is started by the engine's own plugin_hostd_daemon.ensure(), through zynthian-sys's
#     plugin-hostd-start.sh, so the data roots reach the workers as the engine gives them (OMX_CLAP_PATH_ROOTS, from
#     zynthian_portable_path's one table); JACK is a private dummy server of the test's own;
#   - the sample (a 440 Hz tone the test writes under <my-data>/files/Samples) goes to the plugin's atom:Path property
#     by patch_set, the line the engine's command() writes, and patch_get must name it;
#   - the snapshot is what the engine keeps: the controller's value through portable_state (the root's token), and
#     the plugin's own state through state_save (the engine tars that folder into the snapshot);
#   - the move: the daemon stopped, the whole data tree renamed, the roots read again, a new daemon;
#   - the load, two ways: the plugin's state alone (state_load), and the snapshot's replay (the controller's value
#     resolved by resolved_state, then patch_set, as set_state does). After each, patch_get names the file under the
#     moved root and a note (A4 on samplv1, the kit's key on drumkv1) is rendered and compared with the one before the
#     move: within 0.5 dB, the 440 Hz tone dominant.
#
# The plugin's own state names the sample by the root's token only with omx-clap#349 (the LV2 adapter's data
# roots): an omx-clap-host whose --help does not name OMX_CLAP_PATH_ROOTS predates it, and the assertions that rest on
# it are expected to fail there (strict: they must go green, and the marker go, once the package carries it). They are
# never skipped. Sfizz runs where its LV2 bundle is installed; the Zynthian image has none yet, and says so.
#
# Copyright (C) 2026 Pau Aliagas <linuxnow@gmail.com>
# SPDX-License-Identifier: GPL-2.0-or-later

import importlib
import json
import math
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import wave

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
RATE = 48000
TONE_HZ = 440.0
LEVEL_TOL_DB = 0.5
JACK_SERVER = "ph-sampler-rt"
PORT = 5631
# zynthian-sys's start script as the image installs it (the test sandbox moves ZYNTHIAN_SYS_DIR, tests/bootstrap.py)
START_SCRIPT = os.path.join(os.environ.get("OMX_ZYNTHIAN_SYS_DIR", "/zynthian/zynthian-sys"), "sbin", "plugin-hostd-start.sh")

SAMPLERS = {
    "samplv1": {"uri": "http://samplv1.sourceforge.net/lv2", "prop": "http://samplv1.sourceforge.net/lv2#P101_SAMPLE_FILE",
                "note": 60, "bundle": "samplv1.lv2"},
    "drumkv1": {"uri": "http://drumkv1.sourceforge.net/lv2", "prop": "http://drumkv1.sourceforge.net/lv2#P101_SAMPLE_FILE",
                "note": 36, "bundle": "drumkv1.lv2"},
    "sfizz": {"uri": "http://sfztools.github.io/sfizz", "prop": "http://sfztools.github.io/sfizz:sfzfile",
              "note": 69, "bundle": "sfizz.lv2", "sfz": True},
}
PLACES = ("own", "chain")
LV2_DIRS = ("/usr/lib/lv2", "/usr/local/lib/lv2", "/zynthian/zynthian-plugins/lv2", "/usr/lib/x86_64-linux-gnu/lv2",
            "/usr/lib/aarch64-linux-gnu/lv2")
ISSUE = ("omx-clap#349 (plugin-hostd#494): the installed omx-clap-host has no data roots (its --help names no OMX_CLAP_PATH_ROOTS), "
         "so the plugin's own state names the sample by its absolute path")


def in_container():
    if os.environ.get("OMX_ZYNTHIAN_CONTAINER") != "1":
        return "the virtual Zynthian's round trip runs in the zynthian-container CI job (OMX_ZYNTHIAN_CONTAINER=1)"
    for tool in ("plugin-hostd", "omx-clap-host", "jackd"):
        if not shutil.which(tool):
            return f"{tool} is not installed"
    if not os.access(START_SCRIPT, os.X_OK):
        return f"zynthian-sys's {START_SCRIPT} is not installed"
    return None


def bundle_of(name):
    for d in LV2_DIRS:
        if os.path.isdir(os.path.join(d, SAMPLERS[name]["bundle"])):
            return os.path.join(d, SAMPLERS[name]["bundle"])
    return None


def host_has_roots():
    try:
        out = subprocess.run(["omx-clap-host", "--help"], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return False
    return "OMX_CLAP_PATH_ROOTS" in out.stdout + out.stderr


def db(x):
    return -200.0 if x <= 0 else 20 * math.log10(x)


def band_dbfs(samples, hz, width=20.0):
    """The amplitude, in dBFS, of what samples (a list of floats) hold within `width` Hz of `hz`: a Hann window, and the
    band's power by Parseval, so a tone a fraction of a hertz off the bin reads the same as one on it."""
    import numpy as np
    x = np.asarray(samples, dtype=float)
    if len(x) < 1024:
        return -200.0
    w = np.hanning(len(x))
    spec = np.abs(np.fft.rfft(x * w)) ** 2
    freqs = np.fft.rfftfreq(len(x), 1.0 / RATE)
    band = spec[(freqs >= hz - width) & (freqs <= hz + width)].sum()
    rms = math.sqrt(2.0 * band / (len(x) * float((w * w).sum())))
    return db(rms * math.sqrt(2.0))


def write_tone(path):
    """Two seconds of a 440 Hz sine at -6 dBFS, 16-bit mono."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(b"".join(struct.pack("<h", int(16384 * math.sin(2 * math.pi * TONE_HZ * i / RATE)))
                               for i in range(2 * RATE)))


class Device:
    """A device's data tree under one directory, <top>/my-data (User) and <top>/data (System), set as the Zynthian's
    roots the way a restart with other ZYNTHIAN_*_DATA_DIR sets them."""

    def __init__(self, mp, top):
        self.mp, self.top = mp, top
        self.user, self.system = os.path.join(top, "my-data"), os.path.join(top, "data")

    def apply(self, pp):
        from zyngine.zynthian_engine import zynthian_basic_engine as base
        self.mp.setattr(pp, "_enabled", True)  # portable snapshot paths on (the option is off by default)
        os.makedirs(self.user, exist_ok=True)
        os.makedirs(self.system, exist_ok=True)
        for attr, value in (("my_data_dir", self.user), ("data_dir", self.system),
                            ("ex_data_dir", os.path.join(self.top, "media"))):
            self.mp.setattr(base, attr, value)
        self.mp.setattr(pp.zynconf, "get_external_storage_dirs", lambda exd: [])
        return self


class Jack:
    """A private JACK server on the dummy driver, and the test's own client: MIDI out, two audio ins."""

    def __init__(self, out):
        os.environ["JACK_DEFAULT_SERVER"] = JACK_SERVER
        os.environ["JACK_NO_AUDIO_RESERVATION"] = "1"
        self.log = open(os.path.join(out, "jackd.log"), "w")
        self.proc = subprocess.Popen(["jackd", "-n", JACK_SERVER, "-d", "dummy", "-r", str(RATE), "-p", "256"],
                                     stdout=self.log, stderr=subprocess.STDOUT, start_new_session=True)
        import jack
        self.jack = jack
        deadline = time.monotonic() + 15
        while True:
            try:
                self.client = jack.Client("ph_sampler_rt", servername=JACK_SERVER, no_start_server=True)
                break
            except jack.JackError:
                if time.monotonic() > deadline or self.proc.poll() is not None:
                    raise AssertionError("the private JACK server did not start (see jackd.log)")
                time.sleep(0.2)
        self.midi = self.client.midi_outports.register("midi_out")
        self.ins = [self.client.inports.register(f"in_{i}") for i in (1, 2)]
        self.rec = None
        self.note = None
        self.client.set_process_callback(self.process)
        self.client.activate()

    def process(self, frames):
        self.midi.clear_buffer()
        if self.note is not None:
            self.midi.write_midi_event(0, self.note)
            self.note = None
        if self.rec is not None:
            self.rec.append(self.ins[0].get_array().copy())  # a copy of the block, the least the callback can do

    def plugin_ports(self, instance):
        """The audio outputs and MIDI input of the worker client that runs `instance`, found by the instance key the
        worker sets on its client (zynautoconnect.hosted_key), whatever its placement named the client."""
        key = "http://openmixer.org/ns/plugin-hostd#instance"
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            for uuid, props in self.jack.get_all_properties().items():
                value = props.get(key)
                if value is None or str(instance) not in value[0].decode(errors="replace").replace(",", " ").split():
                    continue
                try:
                    name = self.client.get_client_name_by_uuid(str(uuid))
                except Exception:
                    continue
                outs = self.client.get_ports(name + ":", is_audio=True, is_output=True)
                ins = self.client.get_ports(name + ":", is_midi=True, is_input=True)
                if outs and ins:
                    return outs, ins
            time.sleep(0.2)
        raise AssertionError(f"no JACK client carries instance {instance}: {self.client.get_ports()}")

    def render(self, instance, note, takes=4):
        """One note into the instance, its first output recorded: (the window before the note, the note's 1.5 s). A
        plugin loads a file on its worker after it named it (patch_get answers first), so a silent take is played
        again, a second later, up to `takes` times: the last take is the one measured, and a sample that never loads
        stays silent."""
        for _ in range(takes - 1):
            before, after = self.take(instance, note)
            if max((abs(x) for x in after), default=0.0) > 1e-3:
                return before, after
            time.sleep(1.0)
        return self.take(instance, note)

    def take(self, instance, note):
        outs, ins = self.plugin_ports(instance)
        for c in list(self.midi.connections):
            self.midi.disconnect(c)
        for p in self.ins:
            for c in list(p.connections):
                p.disconnect(c)
        self.client.connect(self.midi, ins[0])
        self.client.connect(outs[0], self.ins[0])
        self.rec = []
        time.sleep(0.5)
        before = self.rec
        self.rec = []
        self.note = (0x90, note, 110)
        time.sleep(1.5)
        after, self.rec = self.rec, None
        self.note = (0x80, note, 0)
        time.sleep(0.3)
        flat = lambda blocks: [float(x) for b in blocks for x in b]
        return flat(before), flat(after)

    def close(self):
        try:
            self.client.deactivate()
            self.client.close()
        except Exception:
            pass
        self.proc.terminate()
        try:
            self.proc.wait(10)
        except subprocess.TimeoutExpired:
            self.proc.kill()
        self.log.close()


def keep(out, label, before, after):
    """The render as a WAV beside the observations: the evidence of a red."""
    with wave.open(os.path.join(out, f"{label}.wav"), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(b"".join(struct.pack("<h", max(-32767, min(32767, int(x * 32767)))) for x in before + after))
    return measure(before, after)


def measure(before, after):
    """The level before the note, and the note's first second from its onset (the first sample above -60 dBFS), so
    two renders compare the same stretch of the sample whenever the note met the cycle."""
    on = next((i for i, x in enumerate(after) if abs(x) > 1e-3), len(after))
    after = after[on + RATE // 10:on + RATE]
    return {"before_dbfs": round(db(max((abs(x) for x in before), default=0.0)), 1),
            "peak_dbfs": round(db(max((abs(x) for x in after), default=0.0)), 1),
            "tone_dbfs": round(band_dbfs(after, TONE_HZ), 1),
            "off_tone_dbfs": round(band_dbfs(after, TONE_HZ * 1.5), 1)}


def state_texts(folder):
    """Every file state_save wrote, as text, with each base64 literal of it decoded beside it: a plugin that keeps its
    state as a chunk of its own (drumkv1's XML) names its sample inside one. Nothing is read per plugin."""
    import base64
    import html
    import re
    texts = {}
    for f in sorted(os.listdir(folder)):
        with open(os.path.join(folder, f), "rb") as fh:
            text = fh.read().decode(errors="replace")
        for chunk in re.findall(r'"""([A-Za-z0-9+/=\s]+)"""\^\^xsd:base64Binary', text):
            try:
                # an XML chunk escapes the token's brackets: read as the plugin will read it back
                text += "\n" + html.unescape(base64.b64decode("".join(chunk.split())).decode(errors="replace"))
            except ValueError:
                pass
        texts[f] = text
    return texts


def run_case(name, place, out, mp):
    """The whole job for one sampler at one placement; every observation in one dict."""
    sys.path[:0] = [ROOT]
    ph = importlib.import_module("zyngine.zynthian_engine_plugin_hostd")
    pp = importlib.import_module("zyngine.zynthian_portable_path")
    s = SAMPLERS[name]
    seen = {"sampler": name, "place": place}
    dev = Device(mp, os.path.join(out, "image-a")).apply(pp)
    sample = os.path.join(dev.user, "files", "Samples", "tone 440.wav")
    write_tone(sample)
    chosen = sample
    if s.get("sfz"):
        chosen = os.path.join(dev.user, "soundfonts", "sfz", "Tone", "tone.sfz")
        os.makedirs(os.path.dirname(chosen), exist_ok=True)
        shutil.copy(sample, os.path.join(os.path.dirname(chosen), "tone 440.wav"))
        with open(chosen, "w") as fh:
            fh.write("<region> sample=tone 440.wav pitch_keycenter=69\n")
    conf = os.path.join(out, "plugin-hostd.conf")
    with open(conf, "w") as fh:
        fh.write(f"clap_host omx-clap-host\nlv2_worker omx-clap-host\nrequire_pins 0\nstate_root {out}/state\n"
                 f"descriptor_dir {out}/descriptors\n")
    mp.setenv("PHD_STATE", os.path.join(out, "run"))
    jk = Jack(out)
    daemon = None

    def start():
        d = ph.plugin_hostd_daemon(PORT)
        d.conf = conf
        d.start_script = START_SCRIPT
        d.ensure()
        add = (ph.command("add", s["uri"], 1, "place=own") if place == "own"
               else " ".join([ph.command("add", s["uri"], 1), "to 1 place=chain"]))
        code, rest = d.client.call(add, 120)
        seen.setdefault("adds", []).append(rest)
        return d

    def patch_get(d):
        deadline = time.monotonic() + 10
        got = ""
        while time.monotonic() < deadline:
            _, got = d.client.call(ph.command("patch_get", 1, s["prop"]))
            got = got.strip().strip('"')
            if got and os.path.isabs(got) and os.path.exists(got):
                break
            time.sleep(0.2)
        return got

    try:
        daemon = start()
        daemon.client.call(ph.command("patch_set", 1, s["prop"], chosen))
        seen["loaded"] = patch_get(daemon)
        seen["sound_before"] = keep(out, "sound_before", *jk.render(1, s["note"]))
        # the snapshot: the controller's value as portable_state keeps it, and the plugin's state in its folder
        snap = os.path.join(out, "snapshot")
        os.makedirs(snap)
        state = pp.portable_state({"controllers": {"FILE": {"value": chosen}}}, ["FILE"])
        seen["controller_value"] = state["controllers"]["FILE"]["value"]
        daemon.client.call(ph.command("state_save", snap), 60)
        texts = state_texts(snap)
        seen["state_files"] = sorted(texts)
        seen["state_names_root_dir"] = any(dev.top in t or dev.top.replace(" ", "%20") in t for t in texts.values())
        seen["state_names_token"] = any("<files:User>/Samples/" in t or "<sfz:User>/Tone/" in t for t in texts.values())
        with open(os.path.join(out, "snapshot.json"), "w") as fh:
            json.dump(state, fh)
        # the move: another image, the whole data tree under another directory, a new daemon
        daemon.stop()
        daemon = None
        moved = Device(mp, os.path.join(out, "image-b"))
        os.rename(dev.top, moved.top)
        moved.apply(pp)
        target = os.path.join(moved.top, os.path.relpath(chosen, dev.top))
        seen["moved_file"] = target
        # the plugin's own state alone
        daemon = start()
        daemon.client.call(ph.command("state_load", snap), 60)
        seen["state_restored"] = patch_get(daemon)
        seen["sound_state"] = keep(out, "sound_state", *jk.render(1, s["note"]))
        daemon.stop()
        daemon = None
        # the snapshot's replay: the controller's value resolved under the moved root, sent as set_state sends it
        daemon = start()
        with open(os.path.join(out, "snapshot.json")) as fh:
            value = pp.resolved_state(json.load(fh), ["FILE"])["controllers"]["FILE"]["value"]
        seen["replayed_value"] = value
        daemon.client.call(ph.command("patch_set", 1, s["prop"], value))
        seen["replay_restored"] = patch_get(daemon)
        seen["sound_replay"] = keep(out, "sound_replay", *jk.render(1, s["note"]))
    finally:
        if daemon is not None:
            daemon.stop()
        jk.close()
        with open(os.path.join(out, "observed.json"), "w") as fh:
            json.dump(seen, fh, indent=1)
        print("PH-SAMPLER-RT " + json.dumps(seen), file=sys.stderr)
    return seen


CASES = [(n, p) for n in SAMPLERS for p in PLACES]


class Observed:
    """Each case's job, run once, the first time a test asks for it; a case's failure is its own."""

    def __init__(self, factory):
        self.factory, self.done = factory, {}

    def get(self, name, place):
        if (name, place) not in self.done:
            if not bundle_of(name):
                self.done[(name, place)] = f"{SAMPLERS[name]['bundle']} is not installed in this image"
            else:
                mp = pytest.MonkeyPatch()
                out = str(self.factory.mktemp(f"{name}-{place}"))
                try:
                    self.done[(name, place)] = run_case(name, place, out, mp)
                except Exception as e:
                    self.done[(name, place)] = e
                finally:
                    mp.undo()
        return self.done[(name, place)]


@pytest.fixture(scope="module")
def observed(tmp_path_factory):
    why = in_container()
    if why:
        print(f"skipping the PH sampler round trip: {why}", file=sys.stderr)
        pytest.skip(why)
    return Observed(tmp_path_factory)


def case(observed, name, place):
    got = observed.get(name, place)
    if isinstance(got, str):
        print(f"skipping {name} {place}: {got}", file=sys.stderr)
        pytest.skip(got)
    if isinstance(got, Exception):
        raise got
    return got


def same_sound(a, b):
    """b is the note a was: the same peak (within LEVEL_TOL_DB), after silence, and the sample's 440 Hz tone, 20 dB over
    the band a fifth above it. The peak, not the band's level: a block the test's own JACK callback missed changes the
    band's energy, never the peak of a sample played at one velocity."""
    def tone(m):
        return m["peak_dbfs"] > -40 and m["before_dbfs"] < m["peak_dbfs"] - 40 and m["tone_dbfs"] > m["off_tone_dbfs"] + 20
    return tone(a) and tone(b) and abs(a["peak_dbfs"] - b["peak_dbfs"]) <= LEVEL_TOL_DB


@pytest.mark.parametrize("name,place", CASES)
def test_the_sample_loads_and_plays(observed, name, place):
    got = case(observed, name, place)
    assert got["adds"][0].split()[0] == place, f"the instance runs at the placement asked: {got['adds'][0]}"
    assert os.path.basename(got["loaded"]) in ("tone 440.wav", "tone.sfz"), got
    s = got["sound_before"]
    assert s["before_dbfs"] < -80 and s["tone_dbfs"] > -40, f"the note is the 440 Hz sample, after silence: {s}"


@pytest.mark.parametrize("name,place", CASES)
def test_the_snapshot_names_the_sample_by_its_root(observed, name, place):
    got = case(observed, name, place)
    assert got["controller_value"].startswith(("<files:User>/Samples/", "<sfz:User>/Tone/")), got["controller_value"]


@pytest.mark.parametrize("name,place", CASES)
def test_the_replayed_snapshot_gives_the_same_sample_under_the_moved_root(observed, name, place):
    got = case(observed, name, place)
    assert got["replayed_value"] == got["moved_file"]
    assert got["replay_restored"] == got["moved_file"], "patch_get reads the sample under the moved root"
    assert same_sound(got["sound_before"], got["sound_replay"]), (got["sound_before"], got["sound_replay"])


PH_STATE = pytest.mark.xfail(not (in_container() is None and host_has_roots()), reason=ISSUE, strict=True)


@PH_STATE
@pytest.mark.parametrize("name,place", CASES)
def test_the_plugin_state_names_the_sample_by_its_root_token(observed, name, place):
    got = case(observed, name, place)
    assert not got["state_names_root_dir"] and got["state_names_token"], got["state_files"]


@PH_STATE
@pytest.mark.parametrize("name,place", CASES)
def test_the_plugin_state_alone_restores_the_same_sample_under_the_moved_root(observed, name, place):
    got = case(observed, name, place)
    assert got["state_restored"] == got["moved_file"], f"patch_get after state_load: {got['state_restored']}"
    assert same_sound(got["sound_before"], got["sound_state"]), (got["sound_before"], got["sound_state"])
