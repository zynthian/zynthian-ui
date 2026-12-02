#!/usr/bin/python3
# -*- coding: utf-8 -*-
# ******************************************************************************
# ZYNTHIAN PROJECT: Zynthian Engine (zynthian_omx_panel_data)
#
# A plugin panel's description as data: which part of the panel a screen shows, the words a curve's axis and a
# control's travel carry (omx-panel's panel domain), the curve_bind line plugin-hostd draws a display's points from and
# the reply of curve_points, the outputs a meter is read from, and the spectrum under a curve (omx-dsp-rta-read, run as the
# panel's child, its frames handed to the view). Nothing here draws or computes a point: Zynthian draws in Tk
# (zyngui/zynthian_omx_panel_tk.py), plugin-hostd computes (omx-dsp's omx_curve_points), omx-dsp-rta-read measures.
# Standard library only.
#
# Copyright (C) 2026 Pau Aliagas <linuxnow@gmail.com>
#
# This program is free software; you can redistribute it and/or modify it under the terms
# of the GNU General Public License as published by the Free Software Foundation; either
# version 2 of the License, or any later version. See the LICENSE.txt file.
# ******************************************************************************

import json
import logging
import math
import os
import re
import signal
import subprocess
import threading

# ---- What a screen shows of the panel ----

def drawn_parts(layout):
    """Whether the layout has anything the plain controller screens cannot show: a bar group, a display or a meter."""
    return bool(layout.get("displays") or layout.get("meters") or any(s.get("bars") for s in layout.get("sections", [])))


def screen_part(layout, keys):
    """The part of `layout` a screen shows for the controls `keys` (layout symbols) on it: their sections with
    every control, a display's section above them (a curve stays on every page of its panel), and the meters.
    Indices are renumbered; returns (part, {the part's display index: the layout's display index})."""
    sections = layout.get("sections", [])
    controls = layout.get("controls", [])
    displays = layout.get("displays", [])
    wanted = {c["section"] for c in controls if c["symbol"] in keys}
    wanted |= {d["section"] for d in displays if d.get("kind") in curve_words()[0]}
    order = [i for i in range(len(sections)) if i in wanted]
    new = {old: k for k, old in enumerate(order)}
    part = dict(layout)
    part["sections"] = [sections[i] for i in order]
    part["controls"] = [dict(c, section=new[c["section"]]) for c in controls if c["section"] in new]
    kept = [(i, d) for i, d in enumerate(displays) if d.get("section") in new]
    part["displays"] = [dict(d, section=new[d["section"]]) for _, d in kept]
    return part, {k: i for k, (i, _) in enumerate(kept)}


# ---- The curve a display draws: plugin-hostd computes it from a binding (protocol 0.5, curve_bind / curve_points) ----

CONTRACT_PATH = "/usr/share/omx-contract/contract.d"
_curve_words = {}  # contract directory => (display kinds, role words)


def curve_words(root=None):
    """(the display kinds drawn from a curve, the role words a curve is bound by) as omx-dsp declares them:
    CURVE_DISPLAYS and CURVE_ROLES of the curve.json its contract package installs, in the wire's spelling (snake
    case, the description's own words). A role of the description that is none of these (attack, release, mix) draws
    nothing and is not bound. Two empty tuples when the declaration cannot be read: no display is a curve then."""
    root = root or (os.environ.get("OMX_CONTRACT_PATH") or CONTRACT_PATH).split(":")[0]
    if root not in _curve_words:
        def wire(ids):
            return tuple("".join("_" + c.lower() if c.isupper() else c for c in i) for i in ids)
        try:
            with open(os.path.join(root, "omx-dsp", "primitives", "curve.json")) as f:
                doc = json.load(f)
            _curve_words[root] = wire(doc["CURVE_DISPLAYS"]["ids"]), wire(doc["CURVE_ROLES"]["ids"])
        except (OSError, ValueError, KeyError, TypeError) as e:
            logging.warning("omx-dsp's curve.json is not readable (%s): no curve is drawn", e)
            return (), ()
    return _curve_words[root]


_curve_legs = {}  # contract directory => leg words


def curve_legs(root=None):
    """The leg words a delay's tap lands on, omx-dsp's CURVE_LEGS of the curve.json curve_words reads, in their order
    (the first is the dry tap's, on both legs); () when the declaration cannot be read, said once per directory."""
    root = root or (os.environ.get("OMX_CONTRACT_PATH") or CONTRACT_PATH).split(":")[0]
    if root not in _curve_legs:
        try:
            with open(os.path.join(root, "omx-dsp", "primitives", "curve.json")) as f:
                _curve_legs[root] = tuple(json.load(f)["CURVE_LEGS"]["ids"])
        except (OSError, ValueError, KeyError, TypeError) as e:
            logging.warning("omx-dsp's curve.json declares no readable CURVE_LEGS (%s): no tap is drawn", e)
            _curve_legs[root] = ()
    return _curve_legs[root]


# ---- The words of a plugin's own panel: omx-panel's domain `panel`, read by code ----

PANEL_DOMAIN = ("panel", "panel.json")  # <contract dir>/panel/panel.json, installed by omx-panel-contract
_panel_words = {}  # (contract directory, item) => {code: word}


def panel_words(item, root=None):
    """{code: word} of a words item of omx-panel's domain `panel` (PANEL_DISPLAY_KINDS, PANEL_DISPLAY_SOURCES), each
    word's `x-code` as the domain document of the contract directory declares it (OMX_CONTRACT_PATH's first, else the
    installed one). {} when the document cannot be read, said once."""
    root = root or (os.environ.get("OMX_CONTRACT_PATH") or CONTRACT_PATH).split(":")[0]
    if (root, item) not in _panel_words:
        try:
            with open(os.path.join(root, *PANEL_DOMAIN)) as f:
                words = json.load(f)["components"]["schemas"][item]["oneOf"]
            _panel_words[root, item] = {w["x-code"]: w["const"] for w in words}
        except (OSError, ValueError, KeyError, TypeError) as e:
            logging.warning("omx-panel's domain panel has no readable %s in %s (%s): a panel's numbers stay numbers",
                            item, root, e)
            _panel_words[root, item] = {}
    return _panel_words[root, item]


def panel_word(item, value, root=None):
    """A display's kind or source of a plugin's own panel as its word: omx-clap-scan prints the number (omx-clap
    keeps no panel words), the word's code in `item` of the panel domain; a word is read as it is. A number the item
    has no word for stays the number, so it matches no word."""
    if isinstance(value, int) and not isinstance(value, bool):
        return panel_words(item, root).get(value, value)
    return value


def curve_bind_line(instance, index, description):
    """The curve_bind line of display `index` of a description (`omx-panel describe`'s): its kind, the family and a
    term per role, <role>[.<index>]=<symbol>:<unit>[@<shape>|...], the symbols as the daemon sets them. None for a
    display that is not a curve."""
    display = (description.get("displays") or [])[index]
    kinds, roles = curve_words()
    if display.get("kind") not in kinds:
        return None
    terms = []
    for r in description.get("roles", []):
        if r["role"] not in roles:
            continue
        role = r["role"] + (f".{r['index']}" if r["role"].startswith("band_") else "")
        term = f"{role}={r['symbol']}:{r.get('unit') or 'none'}"
        if r.get("shapes"):
            term += "@" + "|".join(r["shapes"])
        elif r.get("shape"):
            term += "@" + r["shape"]
        terms.append(term)
    return " ".join([f"curve_bind {instance} {index} {display['kind']} {description.get('family')}"] + terms)


def curve_points(reply):
    """The points of a curve_points reply, ascending in x; [] for a reply that is not one. The reply is
    '<count> <marks> <x>,<y> ...' (plugin-hostd-protocol's curve-points-reply): the marks are one word after the count,
    '-' when none, each band a feedback corrector planted otherwise; a delay's taps follow the points ('stems ...').
    Neither is a point: the marks and the taps are not drawn here."""
    words = reply.split()
    try:
        n = int(words[0])
        if len(words) < 2 or words[1].count(",") == 1:
            return []  # no marks word: a reply of another grammar
        points = [tuple(float(v) for v in w.split(",")) for w in words[2:n + 2]]
    except (IndexError, ValueError):
        return []
    if len(points) != n or any(len(p) != 2 or not all(math.isfinite(v) for v in p) for p in points):
        return []
    return points


def curve_stems(reply):
    """The taps of a curve_points reply, each (time ms, level dB, shade 0..1, letter) as the panel draws a
    stem (its view's set_stems); None for a reply with no taps or a malformed one. A delay's time_response answers
    them after the points, 'stems <count> <t>,<dB>,<shade>,<leg> ...' (plugin-hostd-protocol's curve-points-reply).
    The letter is the leg's, as CURVE_LEGS says it (curve_legs): none for the first, the dry tap's on both legs, else
    the leg word's initial; a leg word it does not hold refuses the reply."""
    words = reply.split()
    if "stems" not in words:
        return None
    at = words.index("stems")
    legs = curve_legs()
    try:
        int(words[0])
        n = int(words[at + 1])
        stems = []
        for w in words[at + 2:]:
            t, db, shade, leg = w.split(",")
            stems.append((float(t), float(db), float(shade), " " if leg == legs[0] else leg[0].upper()))
            if leg not in legs or not all(math.isfinite(v) for v in stems[-1][:3]):
                return None
    except (IndexError, ValueError):
        return None
    return stems if len(stems) == n else None


def output_set(line, verb):
    """A feedback line '<verb> <instance> <symbol> <value>' as (instance, symbol, value); None for any other. verb is the
    feedback line's word as the protocol's client declares it (its verb.output_set)."""
    words = line.split()
    if len(words) != 4 or words[0] != verb:
        return None
    try:
        return int(words[1]), words[2], float(words[3])
    except ValueError:
        return None


# ---- A meter's reading: the outputs it comes from ----

def meter_outputs(symbol, channels):
    """The outputs a meter's reading comes from: its symbol for one channel, `<symbol>_<channel>` from 0 for more, the
    host's naming (omx-clap-host doc/reference.md, Meters; omx-plugins' LV2 face names its output ports the same)."""
    n = channels if isinstance(channels, int) and not isinstance(channels, bool) and channels > 1 else 1
    return [symbol] if n == 1 else [f"{symbol}_{c}" for c in range(n)]


def meter_reading(kind, readings):
    """One reading of a meter's channels: a level's louder leg, a gain reduction's deepest; None until one came."""
    got = [r for r in readings if r is not None]
    if not got:
        return None
    return min(got) if kind == "gain-reduction" else max(got)


# ---- The spectrum under a curve: omx-dsp-rta-read as the panel's child (the Zynthian RTA's reader and wiring) ----

READER = "omx-dsp-rta-read"
MODES = ("pre", "post", "both")
# the four choices a user is offered, in the console's order, each the (mode, delta) the reader and the view take: the
# delta is both, drawn as the gap (docs/plugin-panels.md, RTA)
RTA_CHOICES = {"post": ("post", False), "pre": ("pre", False), "both": ("both", False), "delta": ("both", True)}
# how the view draws the bands, the console's BARS and LINE (bars first, the default): a bar per band, or a line joining
# the band levels; the reader gives log-spaced bands only, so a line joins those and is no full-FFT trace
RTA_DRAWS = ("bars", "line")


def rta_choice_word(mode, delta):
    """The choice's word of a (mode, delta): its key in RTA_CHOICES."""
    return next(w for w, md in RTA_CHOICES.items() if md == (mode, bool(delta)))


def rta_argv(mode, post_ports, pre_ports, bands, exe=None):
    """The reader's command line for the console's `mode`: --post for post, --pre for pre, both for both, each port
    named; None when the mode is none of these or a tap it shows is not answered (a tap nobody shows is never read)."""
    if mode not in MODES or (mode != "pre" and not post_ports) or (mode != "post" and not pre_ports):
        return None
    argv = [exe or os.environ.get("ZYNTHIAN_OMX_RTA_READ", READER)]
    for tap, ports in (("--post", post_ports if mode != "pre" else []), ("--pre", pre_ports if mode != "post" else [])):
        for port in ports:
            argv += [tap, port]
    return argv + ["--bands", str(int(bands))]


def rta_taps(client, sharing, instance, get_ports):
    """(post ports, pre ports, refusal) of `instance` (spec §3.3): the audio outputs of its jack client for POST, the
    audio inputs for PRE. `sharing` is the instances the client runs, in chain order ([instance] for a client of its
    own): only the LAST answers POST and only the FIRST answers PRE, so a member inside a grouped chain answers neither
    and is refused by name, never given another signal's spectrum. `get_ports` is zynautoconnect's (pattern, is_input):
    JACK-Client's, whose is_input is a filter flag, so is_input=False filters nothing; the direction is read from each
    port (its is_input), never assumed from the request."""
    if not client:
        return [], [], "no jack client"
    first, last = (not sharing or sharing[0] == instance), (not sharing or sharing[-1] == instance)

    def audio(is_input):
        return [p.name for p in get_ports(f"^{re.escape(client)}:", is_input=is_input)
                if getattr(p, "is_audio", True) and bool(getattr(p, "is_input", is_input)) == is_input]
    post, pre = audio(False) if last else [], audio(True) if first else []
    return post, pre, None if (first or last) else "no spectrum inside a grouped chain"


RTA_PATH = os.path.join("omx-dsp", "kernels", "rta.json")  # <contractdir>/omx-dsp/: omx-dsp's package of it
_rta_window_said = set()  # the contract roots whose rta.json was said unreadable


def rta_window(root=None):
    """(db_min, db_max, grid_db): the level window omx-dsp declares (RTA_LEVEL_DB_MIN, RTA_LEVEL_DB_MAX,
    RTA_LEVEL_GRID_DB of the rta.json its contract package installs), never restated here; None, said once, when it
    cannot be read, and no spectrum is drawn then."""
    root = root or (os.environ.get("OMX_CONTRACT_PATH") or CONTRACT_PATH).split(":")[0]
    try:
        with open(os.path.join(root, RTA_PATH)) as f:
            doc = json.load(f)["constants"]

        def number(key):
            v = doc[key]
            v = v.get("value") if isinstance(v, dict) else v
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
                raise ValueError(f"{key} is no number")
            return float(v)
        window = number("RTA_LEVEL_DB_MIN"), number("RTA_LEVEL_DB_MAX"), number("RTA_LEVEL_GRID_DB")
        if not (window[0] < window[1] and window[2] > 0):
            raise ValueError(f"{window} is no level window")
        return window
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        if root not in _rta_window_said:
            _rta_window_said.add(root)
            logging.warning("omx-dsp's rta.json is not readable (%s): no spectrum is drawn", e)
        return None


_rta_deadband_said = set()


def rta_deadband(root=None):
    """The gap in dB under which the delta is drawn as no change: RTA_DELTA_DEADBAND_DB of omx-dsp's rta.json, never
    restated here; 0.0, said once, when it cannot be read (every gap is then a boost or a cut)."""
    root = root or (os.environ.get("OMX_CONTRACT_PATH") or CONTRACT_PATH).split(":")[0]
    try:
        with open(os.path.join(root, RTA_PATH)) as f:
            v = json.load(f)["constants"]["RTA_DELTA_DEADBAND_DB"]
        v = v.get("value") if isinstance(v, dict) else v
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v < 0:
            raise ValueError(f"RTA_DELTA_DEADBAND_DB {v!r} is no deadband")
        return float(v)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        if root not in _rta_deadband_said:
            _rta_deadband_said.add(root)
            logging.warning("omx-dsp's rta.json declares no readable delta deadband (%s): every gap is drawn", e)
        return 0.0


def rta_bands(width_px):
    """As many bands as the display's width supports: one per 6 px, 16 to 64."""
    return max(16, min(64, int(width_px) // 6))


def _levels(values, n):
    if not isinstance(values, list) or len(values) != n:
        raise ValueError("a level list of another length")
    out = []
    for v in values:
        if v is None:
            out.append(float("-inf"))
        elif isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v):
            out.append(float(v))
        else:
            raise ValueError("a level that is no number")
    return out


def rta_frame(line):
    """One of the reader's lines as {"hz", "post": (db, peak) | None, "pre": (db, peak) | None, "diff": [...] | None},
    a null level as -INFINITY (silence); None for a line that is no frame."""
    try:
        doc = json.loads(line)
        hz = doc["hz"]
        if not isinstance(hz, list) or len(hz) < 2:
            return None
        hz = [float(h) for h in hz]
        if not all(math.isfinite(h) and h > 0 for h in hz) or any(b <= a for a, b in zip(hz, hz[1:])):
            return None
        frame = {"hz": hz, "post": None, "pre": None, "diff": None}
        for tap in ("post", "pre"):
            if doc.get(tap) is not None:
                frame[tap] = (_levels(doc[tap]["db"], len(hz)), _levels(doc[tap]["peak"], len(hz)))
        if frame["post"] is None and frame["pre"] is None:
            return None
        if doc.get("diff") is not None:
            frame["diff"] = _levels(doc["diff"], len(hz))
        return frame
    except (ValueError, TypeError, KeyError, AttributeError):
        return None


class SpectrumFeed:
    """The reader of one shown panel: a child in its own process group, its stdout read by a thread that keeps the
    newest frame; apply() hands that frame to the view's displays on the caller's (the UI's) thread, at most once per
    frame; stop() ends the child (SIGTERM, then SIGKILL after `grace`) and reaps it. A reader that ends by itself clears
    the spectrum and is said once by its exit status; a missing reader is named once and nothing runs."""

    def __init__(self, view, displays, argv, mode, delta, window):
        self.view, self.displays, self.argv = view, list(displays), list(argv)
        self.mode, self.delta, self.window = mode, bool(delta), window
        self.proc = self.thread = None
        self.lock = threading.Lock()
        self.frame = None
        self.fresh = False      # a frame (or the end) the view has not been given
        self.ended = None       # the reader's exit status once it ended by itself
        self.refused = set()    # displays the view refused: said once, not fed again
        self.stopping = False

    @property
    def running(self):
        return self.proc is not None and self.proc.poll() is None

    def start(self):
        try:
            self.proc = subprocess.Popen(self.argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                         stderr=subprocess.DEVNULL, start_new_session=True, close_fds=True)
        except OSError as e:
            logging.warning("%s cannot be started (%s): the panel shows no spectrum", READER, e)
            self.proc = None
            return False
        self.thread = threading.Thread(target=self._read, name="omx-dsp-rta-read", daemon=True)
        self.thread.start()
        return True

    def _read(self):
        proc = self.proc
        for line in proc.stdout:
            frame = rta_frame(line)
            if frame is not None:
                with self.lock:
                    self.frame, self.fresh = frame, True
        status = proc.wait()
        if not self.stopping:
            logging.warning("%s ended by itself with status %s: the panel shows no spectrum", READER, status)
            with self.lock:
                self.frame, self.fresh, self.ended = None, True, status

    def apply(self):
        """Hand the newest frame (or the end's empty spectrum) to the view; True when the view was given anything."""
        with self.lock:
            if not self.fresh:
                return False
            frame, self.fresh = self.frame, False
        given = False
        for d in self.displays:
            if d in self.refused:
                continue
            if self.view.set_spectrum(d, frame, self.mode, self.delta, self.window):
                given = True
            elif frame is not None:
                self.refused.add(d)
                logging.warning("the panel refuses a spectrum on display %s: it is not fed again", d)
        return given

    def stop(self, grace=1.0):
        proc, self.stopping = self.proc, True
        if proc is None:
            return
        if proc.poll() is None:
            for sig, wait in ((signal.SIGTERM, grace), (signal.SIGKILL, 5.0)):
                try:
                    os.killpg(proc.pid, sig)
                except ProcessLookupError:
                    break
                try:
                    proc.wait(wait)
                    break
                except subprocess.TimeoutExpired:
                    continue
        proc.wait()
        if self.thread is not None:
            self.thread.join(2.0)
        proc.stdout.close()
        self.proc = self.thread = None
