#!/usr/bin/python3
# -*- coding: utf-8 -*-
# ******************************************************************************
# ZYNTHIAN PROJECT: Zynthian Engine (zynthian_omx_panel_data)
#
# A plugin panel's description as data: which part of the panel a screen shows, the words a curve's axis and a
# control's travel carry (omx-panel's panel domain), the curve_bind line plugin-hostd draws a display's points from and
# the reply of curve_points, and the outputs a meter is read from. Nothing here draws or computes a point: Zynthian
# draws in Tk (zyngui/zynthian_omx_panel_tk.py), plugin-hostd computes (omx-dsp's omx_curve_points). Standard library
# only.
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
