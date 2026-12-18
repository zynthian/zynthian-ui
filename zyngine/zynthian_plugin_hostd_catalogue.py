# -*- coding: utf-8 -*-
# ******************************************************************************
# ZYNTHIAN PROJECT: plugin-hostd catalogue (zynthian_plugin_hostd_catalogue)
#
# The plugins the plugin-hostd engine offers: the LV2 instruments and effects
# zynthian_lv2 lists from the installed bundles, and the CLAP ones omx-clap-scan finds.
#
# Copyright (C) 2026 Pau Aliagas <linuxnow@gmail.com>
#
# This program is free software; you can redistribute it and/or modify it under the terms
# of the GNU General Public License as published by the Free Software Foundation; either
# version 2 of the License, or any later version. See the LICENSE.txt file.
# ******************************************************************************

import os
import json
import math
import shutil
import logging
import subprocess

from zyngine import zynthian_contract_dir
from zyngine import zynthian_plugin_hostd_protocol

CONFIG_DIR = os.environ.get('ZYNTHIAN_CONFIG_DIR', "/zynthian/config")
ENGINE_TYPES = ("MIDI Synth", "Audio Effect")
PLUGIN_ENGINES = ("plugin-hostd", "jalv")
# CLAP features: the engine type a plugin takes, then its category
CLAP_TYPES = (("instrument", "MIDI Synth"), ("audio-effect", "Audio Effect"))
CLAP_CATS = {
    "synthesizer": "Synth", "sampler": "Sampler", "drum": "Percussion", "drum-machine": "Percussion",
    "piano": "Piano", "organ": "Organ", "delay": "Delay", "reverb": "Reverb", "distortion": "Distortion",
    "compressor": "Dynamics", "expander": "Dynamics", "gate": "Dynamics", "limiter": "Dynamics",
    "transient-shaper": "Dynamics", "equalizer": "Filter & EQ", "filter": "Filter & EQ", "chorus": "Modulation",
    "flanger": "Modulation", "phaser": "Modulation", "tremolo": "Modulation", "pitch-shifter": "Pitch",
    "pitch-correction": "Pitch", "analyzer": "Analyzer", "surround": "Spatial", "ambisonic": "Spatial"}
clap_plugins = {}  # engine key => the plugin as scanned_plugins gives it


def scanned_plugins(document):
    """The plugins of the document `omx-clap-scan --json` writes (omx-clap docs/scan.md, its schema
    omx-clap-scan.schema.json), the ones that loaded, each with the file it is in. A file that gave no listing has
    no plugins, and a plugin that failed to create has an error and is left out."""
    plugins = []
    for file in document["files"]:
        for plugin in file.get("plugins", ()):
            if "error" in plugin:
                continue
            # a bound the plugin leaves open is null in the document
            params = [{"id": str(p["id"]), "name": p["name"], "min": -math.inf if p["min"] is None else float(p["min"]),
                       "max": math.inf if p["max"] is None else float(p["max"]), "default": float(p["default"]),
                       "stepped": "stepped" in p["flags"]} for p in plugin["params"]]
            plugins.append({"path": file["path"], "id": plugin["id"], "name": plugin["name"], "vendor": plugin["vendor"],
                            "version": plugin["version"], "features": plugin["features"], "params": params})
    return plugins


def clap_dirs():
    dirs = [d for d in os.environ.get("CLAP_PATH", "").split(":") if d]
    # then the declared default list: plugin-hostd-protocol's domain search-paths, the one plugin-hostd and plugin-qualify read
    try:
        dirs += zynthian_contract_dir.default_search_path("clap")
    except Exception as e:  # plugin-hostd-protocol is not installed, or declares no list: CLAP_PATH alone
        logging.warning(f"No declared CLAP search path ({e}): only CLAP_PATH is scanned")
    return [d for d in dict.fromkeys(dirs) if os.path.isdir(d)]


def scan_clap(cache_path=None):
    """omx-clap-scan of each CLAP directory, kept in a cache until a directory changes:
    the scan loads every plugin, so it does not run at every start."""
    cache_path = cache_path or os.path.join(CONFIG_DIR, "plugin-hostd-clap.json")
    stamp = {d: os.stat(d).st_mtime for d in clap_dirs()}
    try:
        with open(cache_path) as f:
            cache = json.load(f)
        if cache["stamp"] == stamp:
            return cache["plugins"]
    except (OSError, ValueError, KeyError):
        pass
    scanner = shutil.which("omx-clap-scan")
    if not scanner:
        logging.warning("omx-clap-scan is not installed: no CLAP plugins for plugin-hostd")
        return []
    plugins = []
    for d in stamp:
        try:
            out = subprocess.run([scanner, "--json", d], capture_output=True, text=True, timeout=300).stdout
            plugins += scanned_plugins(json.loads(out))
        except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError) as e:
            logging.error(f"omx-clap-scan {d} => {e}")
    try:
        with open(cache_path, "w") as f:
            json.dump({"stamp": stamp, "plugins": plugins}, f)
    except OSError as e:
        logging.warning(f"Can't write {cache_path} => {e}")
    return plugins


# jalv, as before this engine: a Zynthian that does not choose plugin-hostd keeps its menus as they were
DEFAULT_PLUGIN_ENGINE = "jalv"


def plugin_engine():
    """The engine the menus offer LV2 plugins through: ZYNTHIAN_PLUGIN_ENGINE, DEFAULT_PLUGIN_ENGINE when unset."""
    engine = os.environ.get("ZYNTHIAN_PLUGIN_ENGINE", "").strip().lower() or DEFAULT_PLUGIN_ENGINE
    if engine not in PLUGIN_ENGINES:
        logging.warning(f"ZYNTHIAN_PLUGIN_ENGINE={engine} is not one of {', '.join(PLUGIN_ENGINES)}: using {DEFAULT_PLUGIN_ENGINE}")
        engine = DEFAULT_PLUGIN_ENGINE
    return engine


def known_key(key, engines):
    """The engine key a saved key names now. Before the address was the protocol codec's, the catalogue keyed a CLAP
    plugin by its path as it is ("PH/clap:/usr/lib/clap/Surge XT.clap#<id>"); it is now the codec's address, its path
    percent-encoded ("PH/clap:/usr/lib/clap/Surge%20XT.clap#<id>"). A snapshot saved before still loads: a key the
    catalogue does not hold is read through the protocol's clap_address_of (either spelling to the address), and that
    key is used when the catalogue holds it. The snapshot file is never rewritten here. PRE: key a str, engines a mapping of engine keys.
    POST: key itself when engines holds it, it is no PH CLAP key or plugin-hostd's client is absent, else the address
    key when engines holds that, else key itself."""  # noqa: D205, D209
    if not isinstance(key, str):
        raise TypeError("an engine key is a str, not %r" % (key,))
    if key in engines or not key.startswith("PH/") or zynthian_plugin_hostd_protocol.MISSING:
        return key  # without plugin-hostd's client no address is read: the key as it was saved
    address = zynthian_plugin_hostd_protocol.clap_address_of(key[3:])
    return "PH/" + address if address is not None and "PH/" + address in engines else key


def jalv_twin(key):
    """The jalv entry an LV2 PH entry was made from, None for a CLAP one."""
    return None if key.startswith("PH/clap:") or not key.startswith("PH/") else "JV/" + key[3:]


NOT_INSTALLED_WHY = "plugin-hostd is not installed, so it cannot run this plugin"


def missing_modules():
    """Why the engine's Python side can't run here: the reasons of the modules that import a package that is not
    installed (plugin-hostd's client, omx-contract's readers), empty when nothing is missing."""
    from zyngine import zynthian_plugin_hostd_protocol, zynthian_position_law
    return [m.MISSING for m in (zynthian_plugin_hostd_protocol, zynthian_position_law) if m.MISSING]


def short_meaning(meaning):
    """The first clause of a protocol meaning: what the code says, without how the daemon goes on."""
    return (meaning or "").split(": ")[0].strip()


def refusal_text(word, meaning=None):
    """Why plugin-hostd did not load a plugin: what the code means, then the name its owner gives the code."""
    word = word or ""
    return f"{short_meaning(meaning) or 'plugin-hostd refused it'} ({word})"


def plugin_name(info):
    """A plugin's name, case and spacing aside, as the menus match a CLAP row and an LV2 row of one plugin."""
    return " ".join((info.get("NAME") or "").casefold().split()) or None


def add_format_lines(added):
    """Give each entry its FORMAT_LINE, the line the detail panel shows: the format the row runs, as the menu titles
    leave it out, and the other build when the plugin is installed in both formats, e.g.
    "CLAP, run by plugin-hostd (an LV2 build is also installed)"."""
    formats = {}
    for info in added.values():
        formats.setdefault(plugin_name(info), set()).add(info["FORMAT"])
    for info in added.values():
        line = f"{info['FORMAT']}, run by plugin-hostd"
        others = sorted(formats.get(plugin_name(info), set()) - {info["FORMAT"]}) if plugin_name(info) else []
        for other in others:
            line += f" ({'an' if other == 'LV2' else 'a'} {other} build is also installed)"
        info["FORMAT_LINE"] = line


def add_catalogue(engines, clap=None, binary="plugin-hostd"):
    """Add a PH entry for each LV2 instrument and effect in engines and each CLAP one omx-clap-scan
    finds, to engines and to zynthian_lv2's lists by type. An LV2 one is enabled when its jalv entry is.
    With plugin-hostd as the plugin engine, the menus list the PH entry and not its jalv one; the jalv
    entry stays in engines, so a chain that still holds it loads as it was saved. Every plugin is listed,
    whatever its qualification found (the menus mark the ones below the bar): no plugin is moved to jalv, which
    the user chooses with ZYNTHIAN_PLUGIN_ENGINE. PH entries are added only when plugin-hostd is installed or
    ZYNTHIAN_PLUGIN_ENGINE chooses it: otherwise none is, and the menus are as they were without this engine. Chosen
    but not installed, every PH entry is marked NOT_WORKING, with why in NOT_WORKING_WHY, so the menu says so; and so
    it is when the Python modules the engine needs are not (missing_modules)."""
    installed = shutil.which(binary) is not None
    try:
        from zyngine import zynthian_lv2
        by_type = zynthian_lv2.engines_by_type or {}
    except ImportError:
        by_type = {}
    # Entries of an earlier catalogue, saved with the engine config, are made again or dropped
    for key in [k for k in engines if k.startswith("PH/")]:
        by_type.get(engines.pop(key).get("TYPE"), {}).pop(key, None)
    by_ph = plugin_engine() == "plugin-hostd"
    if not installed and not by_ph:
        return {}  # neither installed nor chosen: no PH entry, the menus are as they were
    missing = missing_modules()
    available = installed and not missing
    added = {}
    for key, info in list(engines.items()):
        if key.startswith("JV/") and info.get("TYPE") in ENGINE_TYPES:
            entry = {k: v for k, v in info.items() if k not in ("ENGINE", "NOT_WORKING", "NOT_WORKING_WHY")}
            entry.update({"ID": f"ph{info.get('ID', '')}", "TITLE": f"{info['TITLE']} (PH)", "FORMAT": "LV2",
                          "ENABLED": bool(info.get("ENABLED"))})
            added["PH/" + key[3:]] = entry
    first_dir = {}  # CLAP id => the directory it was first found in, in search order
    # a CLAP plugin's address is the protocol's codec's: without the client no CLAP plugin is listed
    for plugin in ([] if zynthian_plugin_hostd_protocol.MISSING else scan_clap() if clap is None else clap):
        if first_dir.setdefault(plugin["id"], os.path.dirname(plugin["path"])) != os.path.dirname(plugin["path"]):
            continue  # the same plugin in a later directory is the same entry
        etype = next((t for f, t in CLAP_TYPES if f in plugin["features"]), None)
        if not etype:
            continue
        # The pin URI names the file and the id: DPF-built files share one id
        url = zynthian_plugin_hostd_protocol.clap_address(plugin['path'], plugin['id'])
        key = "PH/" + url
        clap_plugins[key] = plugin
        added[key] = {"ID": "phc" + url, "NAME": plugin["name"], "TITLE": f"{plugin['name']} (PH)",
                      "FORMAT": "CLAP", "TYPE": etype, "CAT": next((CLAP_CATS[f] for f in plugin["features"] if f in CLAP_CATS), "Other"),
                      "ENABLED": True, "INDEX": 9999, "URL": url, "UI": "",
                      "DESCR": f"Plugin by {plugin['vendor']}",
                      "QUALITY": 0, "COMPLEX": 0, "EDIT": 0}
    add_format_lines(added)
    if not available:
        why = f"{NOT_INSTALLED_WHY} ({'; '.join(missing)})" if missing else NOT_INSTALLED_WHY
        for info in added.values():
            info.update(NOT_WORKING="not installed", NOT_WORKING_WHY=why)
    engines.update(added)
    if by_ph and not available:
        reason = "; ".join(missing) or f"{binary} is not installed"
        logging.warning(f"ZYNTHIAN_PLUGIN_ENGINE is plugin-hostd but {reason}: "
                        "the menus list its plugins as not working until it is")
    for key, info in added.items():
        if info["TYPE"] in by_type:
            by_type[info["TYPE"]][key] = info
            twin = jalv_twin(key)
            if by_ph and twin:
                by_type[info["TYPE"]].pop(twin, None)
    return added


def set_enabled(engines, key, enabled):
    """Enable or disable an entry; a PH entry made from a jalv one carries the flag to it, as the
    catalogue makes the PH entry again from the jalv one on every load."""
    engines[key]["ENABLED"] = enabled
    twin = jalv_twin(key)
    if twin in engines:
        engines[twin]["ENABLED"] = enabled
