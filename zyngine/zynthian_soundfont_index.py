# -*- coding: utf-8 -*-
# ******************************************************************************
# ZYNTHIAN PROJECT: Zynthian Engine (zynthian_soundfont_index)
#
# Index of soundfonts (SFZ, SF2, GIG, Hydrogen drumkits) organized by category, used by the
# "Sampled Instrument" engine selector.
#
# Copyright (C) 2026 Fernando Moyano <jofemodo@zynthian.org>
#
# ******************************************************************************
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
# ******************************************************************************

"""
Soundfonts are stored in one root directory per format and source (System, User, ...):

    <root>/<category>/...   e.g. soundfonts/sfz/Pianos/Salamander Grand/Salamander.sfz
                                 soundfonts/sf2/Pianos/Giga Piano.sf2

The first-level folder is the category. Categories with the same name are merged across
formats and sources. Files in the root directory itself go to the "Other" category.

Hydrogen drumkits (soundfonts/hydrogen/<category>/<kit>/drumkit.xml) are played by Fabla, using the
LV2 preset generated for each kit (see generate_lv2_presets_hydrogen2fabla.py). Kits without a Fabla
preset are not listed. Fabla's factory presets are listed too.

Each indexed soundfont is an item (dict):
    format : "sfz", "sf2", "gig" or "h2"
    tag : Short format label to show to the user ("SFZ", "SF2", "GIG", "H2")
    eng_code : Code of the engine that plays it ("SF", "FS", "LS", "JV/Fabla")
    title : Title to show to the user
    path : Path of the soundfont file (Hydrogen: drumkit directory, or preset URL for Fabla's factory presets)
    category : Category name
    source : Source label of the root directory ("System", "User", ...)
    bank_info : Bank info to select in the engine (as returned by the engine's get_bank_list)
    preset_id : Preset ID to select in the engine, or None to let the user choose a preset

Scanning results are cached by directory modification time, so getting the index when nothing
changed costs a few stat calls. Adding a soundfont inside an existing instrument folder (deeper than
the category folder) doesn't change the category folder's mtime: call invalidate() after such changes.
"""

import os
import re
import glob
import logging

from zyngine.zynthian_engine import zynthian_engine
from zyngine.zynthian_engine_sfizz import zynthian_engine_sfizz
from zyngine.zynthian_engine_fluidsynth import zynthian_engine_fluidsynth
from zyngine.zynthian_engine_linuxsampler import zynthian_engine_linuxsampler
from zyngine import zynthian_lv2

OTHER_CATEGORY = "Other"

# Supported soundfont formats => (tag, engine code, engine class, file extensions)
SOUNDFONT_FORMATS = {
    "sfz": ("SFZ", "SF", zynthian_engine_sfizz, ("sfz",)),
    "sf2": ("SF2", "FS", zynthian_engine_fluidsynth, ("sf2", "sf3")),
    "gig": ("GIG", "LS", zynthian_engine_linuxsampler, ("gig",))
}

# Hydrogen drumkits => (tag, engine code). The kits are played by Fabla.
HYDROGEN_FORMAT = ("H2", "JV/Fabla")
HYDROGEN_PLUGIN = "Fabla"
HYDROGEN_ROOTS = [
    ("User", os.path.join(zynthian_engine.my_data_dir, "soundfonts/hydrogen")),
    ("System", os.path.join(zynthian_engine.data_dir, "soundfonts/hydrogen"))
]
# Fabla's factory presets => category. They are not Hydrogen kits but are listed with them.
FABLA_FACTORY_BANK = "Factory"
FABLA_FACTORY_CATEGORIES = {
    "fabla808": "Drum Machines",
    "fablaEasternHop": "Drum Machines",
    "fablaHardElectro": "Drum Machines",
    "fablaSavageDrums": "Drums"
}

# Cache: directory path => (mtime_ns, result)
_dir_cache = {}


def invalidate():
    """Forget all cached scanning results"""
    _dir_cache.clear()


def get_roots(fmt):
    """Get the root directories for a soundfont format

    fmt : Format ("sfz", "sf2" or "gig")
    Returns : List of (source label, directory path)
    """
    # TODO: Add external storage (USB) roots. Their items should go in categories prefixed by the
    # storage name (e.g. "USB> MyDisk"), so they don't get mixed with internal soundfonts.
    roots = []
    for label, dpath in SOUNDFONT_FORMATS[fmt][2].root_bank_dirs:
        # LinuxSampler labels are "User GIG", "System GIG"
        roots.append((label.split()[0], dpath))
    return roots


def _cached(dpath, scan_func):
    """Get result of scan_func(dpath), cached while dpath's mtime doesn't change"""
    try:
        mtime = os.stat(dpath).st_mtime_ns
    except OSError:
        _dir_cache.pop(dpath, None)
        return None
    try:
        cached_mtime, result = _dir_cache[dpath]
        if cached_mtime == mtime:
            return result
    except KeyError:
        pass
    result = scan_func(dpath)
    _dir_cache[dpath] = (mtime, result)
    return result


def _title_from_fname(fpath):
    return os.path.splitext(os.path.basename(fpath))[0].replace('_', ' ')


def _is_hidden(name):
    return name.startswith(".")


def _new_item(fmt, title, path, category, source, bank_info, preset_id):
    if fmt == "h2":
        tag, eng_code = HYDROGEN_FORMAT
    else:
        tag, eng_code = SOUNDFONT_FORMATS[fmt][:2]
    return {
        "format": fmt,
        "tag": tag,
        "eng_code": eng_code,
        "title": title,
        "path": path,
        "category": category,
        "source": source,
        "bank_info": bank_info,
        "preset_id": preset_id
    }


def _file_item(fmt, fpath, category, source):
    """Item for a soundfont file that is loaded as a bank (SF2, GIG). The user chooses the preset."""
    fname = os.path.basename(fpath)
    title = _title_from_fname(fpath)
    bank_info = [fpath, None, title, None, fname]
    return _new_item(fmt, title, fpath, category, source, bank_info, None)


def _scan_sfz_dir(dpath, category, source):
    """SFZ: the directory is a bank and each SFZ instrument in it is an item"""
    dname = os.path.basename(dpath)
    bank_info = [dpath, None, dname, None, dname]
    items = []
    for preset in zynthian_engine_sfizz._get_preset_list(bank_info):
        items.append(_new_item("sfz", preset[2], preset[0], category, source, bank_info, preset[0]))
    return items


def _scan_file_dir(fmt, dpath, category, source, recursive):
    fexts = SOUNDFONT_FORMATS[fmt][3]
    files = zynthian_engine.find_all_preset_files(dpath, fexts, recursion=1 if recursive else 0)
    return [_file_item(fmt, f, category, source) for f in files if os.path.isfile(f)]


def _scan_category_dir(fmt, dpath, category, source):
    if fmt == "sfz":
        return _scan_sfz_dir(dpath, category, source)
    else:
        return _scan_file_dir(fmt, dpath, category, source, recursive=True)


def _scan_root_dir(fmt, dpath, source):
    """Scan a root directory => (list of category dir names, items in the root directory)"""
    try:
        names = sorted(os.listdir(dpath), key=str.casefold)
    except OSError as e:
        logging.warning(f"Can't read soundfont directory '{dpath}' => {e}")
        return [], []
    subdirs = [n for n in names if not _is_hidden(n) and os.path.isdir(os.path.join(dpath, n))]
    if fmt == "sfz":
        # Only loose SFZ files. Sfizz preset list for a dir also includes files in its subdirs.
        fexts = SOUNDFONT_FORMATS[fmt][3]
        items = []
        bank_info = [dpath, None, OTHER_CATEGORY, None, os.path.basename(dpath)]
        for f in zynthian_engine.find_all_preset_files(dpath, fexts, recursion=0):
            if os.path.isfile(f):
                items.append(_new_item(fmt, _title_from_fname(f), f, OTHER_CATEGORY, source, bank_info, f))
    else:
        items = _scan_file_dir(fmt, dpath, OTHER_CATEGORY, source, recursive=False)
    return subdirs, items


# -----------------------------------------------------------------------------
# Hydrogen drumkits, played by Fabla
# -----------------------------------------------------------------------------

_kit_name_re = re.compile(rb"<name>([^<]*)</name>")
# Fabla presets: (cache file mtime, {preset label: (bank_info, preset URL)})
_fabla_presets = (None, {})


def _get_fabla_presets():
    """Get Fabla's presets from its presets cache, indexed by label. Reloaded when the cache file changes.

    Returns : Dictionary {preset label: (bank_info, preset URL)}
    """
    global _fabla_presets
    fpath = zynthian_lv2._get_plugin_preset_cache_fpath(HYDROGEN_PLUGIN)
    try:
        mtime = os.stat(fpath).st_mtime_ns
    except OSError:
        mtime = None
    if mtime is None or mtime != _fabla_presets[0]:
        presets = {}
        for bank_label, bank in zynthian_lv2.get_plugin_presets_cache(HYDROGEN_PLUGIN).items():
            # Same bank info as zynthian_engine_jalv.get_bank_list
            bank_info = (bank["bank_url"], None, bank_label, None)
            for preset in bank["presets"]:
                presets[preset["label"]] = (bank_info, preset["url"])
        _fabla_presets = (mtime, presets)
    return _fabla_presets[1]


def _get_kit_name(dpath):
    """Get the name of a hydrogen drumkit (first <name> tag in drumkit.xml) or None if it's not a drumkit"""
    try:
        with open(os.path.join(dpath, "drumkit.xml"), "rb") as f:
            res = _kit_name_re.search(f.read(4096))
    except OSError:
        return None
    if res:
        return res.group(1).decode("utf-8", "replace").strip()
    return os.path.basename(dpath)


def _scan_hydrogen_dir(dpath):
    """Scan a directory for hydrogen drumkits => list of (kit name, kit dir path)"""
    try:
        names = sorted(os.listdir(dpath), key=str.casefold)
    except OSError as e:
        logging.warning(f"Can't read hydrogen directory '{dpath}' => {e}")
        return []
    kits = []
    for name in names:
        kit_dpath = os.path.join(dpath, name)
        if not _is_hidden(name) and os.path.isdir(kit_dpath):
            kit_name = _get_kit_name(kit_dpath)
            if kit_name:
                kits.append((kit_name, kit_dpath))
    return kits


def _scan_hydrogen_root(dpath):
    """Scan a hydrogen root directory => (list of category dir names, kits in the root directory)"""
    kits = _scan_hydrogen_dir(dpath)
    kit_dpaths = set(kit[1] for kit in kits)
    try:
        subdirs = [n for n in sorted(os.listdir(dpath), key=str.casefold)
                   if not _is_hidden(n) and os.path.isdir(os.path.join(dpath, n)) and os.path.join(dpath, n) not in kit_dpaths]
    except OSError:
        subdirs = []
    return subdirs, kits


def _hydrogen_items(kits, category, source, fabla_presets):
    items = []
    for kit_name, kit_dpath in kits:
        try:
            bank_info, preset_url = fabla_presets[kit_name]
        except KeyError:
            continue
        items.append(_new_item("h2", kit_name.replace('_', ' '), kit_dpath, category, source, bank_info,
                               preset_url))
    return items


def _add_hydrogen_items(index):
    fabla_presets = _get_fabla_presets()
    if not fabla_presets:
        return
    for source, root in HYDROGEN_ROOTS:
        res = _cached(root, _scan_hydrogen_root)
        if not res:
            continue
        subdirs, root_kits = res
        items = _hydrogen_items(root_kits, OTHER_CATEGORY, source, fabla_presets)
        if items:
            index.setdefault(OTHER_CATEGORY, []).extend(items)
        for category in subdirs:
            kits = _cached(os.path.join(root, category), _scan_hydrogen_dir)
            items = _hydrogen_items(kits or [], category, source, fabla_presets)
            if items:
                index.setdefault(category, []).extend(items)
    # Fabla's factory presets
    for label, category in FABLA_FACTORY_CATEGORIES.items():
        try:
            bank_info, preset_url = fabla_presets[label]
        except KeyError:
            continue
        if bank_info[2] == FABLA_FACTORY_BANK:
            title = "Fabla " + label[5:]
            index.setdefault(category, []).append(_new_item("h2", title, preset_url, category, "Fabla",
                                                            bank_info, preset_url))


def get_index():
    """Get soundfont index

    Returns : Dictionary of item lists, indexed by category name. Items are sorted by title.
    """
    index = {}
    for fmt in SOUNDFONT_FORMATS:
        for source, root in get_roots(fmt):
            res = _cached(root, lambda d: _scan_root_dir(fmt, d, source))
            if not res:
                continue
            subdirs, root_items = res
            if root_items:
                index.setdefault(OTHER_CATEGORY, []).extend(root_items)
            for category in subdirs:
                dpath = os.path.join(root, category)
                items = _cached(dpath, lambda d: _scan_category_dir(fmt, d, category, source))
                if items:
                    index.setdefault(category, []).extend(items)
    _add_hydrogen_items(index)
    for items in index.values():
        items.sort(key=lambda item: item["title"].casefold())
    return index


def find_soundfont_file(fpath, fmt="sf2"):
    """Find a soundfont file that is not in its saved path anymore (e.g. moved to a category folder).
    It's searched by file name in the format's root directories.

    fpath : Saved path of the soundfont file
    fmt : Format
    Returns : Current path of the file or None if not found
    """
    fname = os.path.basename(fpath)
    for source, root in get_roots(fmt):
        for f in glob.iglob(os.path.join(glob.escape(root), "**", glob.escape(fname)), recursive=True):
            if os.path.isfile(f):
                return f
    return None
