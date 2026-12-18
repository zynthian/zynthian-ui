# -*- coding: utf-8 -*-
# ******************************************************************************
# ZYNTHIAN PROJECT: Zynthian Engine (zynthian_portable_path)
#
# Portable file paths in snapshots
#
# Copyright (C) 2026 Pau Aliagas <linuxnow@gmail.com>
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

"""A file a snapshot names is written by its ROOT, so the snapshot keeps working when the data directories move (another
image, another device) or a USB stick mounts under another label.

A portable path is a token ``<type:Root>/relative/path``:

* ``Root`` is ``User`` (ZYNTHIAN_MY_DATA_DIR), ``System`` (ZYNTHIAN_DATA_DIR) or ``External/<label>`` (a storage device
  mounted under ZYNTHIAN_EX_DATA_DIR, the directories ``zynconf.get_external_storage_dirs`` lists).
* ``type`` names the folder under a User or System root (``TYPE_FOLDERS``: ``sfz`` is ``soundfonts/sfz``, ...). A path on
  an external device is relative to its mount, and its type is ``file``.

A ``file://`` URI (an LV2 preset of the user's) is written as ``file://`` followed by the token of its path.

Both tables are declared here, once, and nowhere else: an engine does not declare roots of its own. A path under no
root is kept as it is. Reading a token resolves it under the CURRENT roots; reading an old absolute path keeps it when
the file is there and otherwise maps it, by its place under a known type folder or external mount, onto the current
roots. A snapshot file is never rewritten when it is read.

What is mapped: the path rows of a processor's state (``STATE_PATH_ROWS``) and the value of every controller that is a
path (``zctrl.is_path``: an LV2 plugin's atom:Path property, a sample or a kit), whatever the engine or the plugin.

It is an option, off by default (ZYNTHIAN_UI_SNAPSHOT_PORTABLE_PATHS, Admin > Portable Snapshot Paths): when it is off,
a snapshot is saved and loaded exactly as before, except that a token a snapshot already holds (saved while the
option was on) is still resolved.

A path may carry a selector after its file: fluidsynth's preset rows are ``<file.sf2>/<preset>`` and LinuxSampler's are
``<file.gig>#<instrument>``. Mapping is by prefix, so the selector travels with the path; a file's existence is checked
on the longest prefix (cut at ``/`` or ``#``) that is a file.
"""

import os
import re
import logging
from urllib.parse import unquote

import zynconf

# The folders a type of file is kept in, under the User and System roots.
TYPE_FOLDERS = {
    "sfz": "soundfonts/sfz",
    "sf2": "soundfonts/sf2",
    "gig": "soundfonts/gig",
    "files": "files",              # the file browser's folders (files/Samples, files/Audio, files/IRs, ...)
    "collections": "collections",  # the System collections, each with folders of its own
    "lv2": "presets/lv2",          # the user's LV2 preset bundles
    "puredata": "presets/puredata",
    "zynaddsubfx": "presets/zynaddsubfx",
    "zynbanks": "zynbanks",
    "sooperlooper": "presets/sooperlooper",
    "sysex": "presets/sysex",
}

FILE_URI = "file://"

# The type of a path on an external device: relative to the device's mount.
EXTERNAL_TYPE = "file"

# The fields of a processor's state that may hold a path: rows whose string elements are paths (a subdir row nests the
# row it came from as its 4th element).
STATE_PATH_ROWS = ("bank_info", "bank_subdir_info", "preset_info", "preset_subdir_info")

TOKEN_RE = re.compile(r"^<([a-z0-9]+):(User|System|External/[^>/]+)>/(.*)$", re.S)


# The option, off by default: read from the environment (zynthian_envars) at start, set by the Admin toggle.
OPTION_ENV = "ZYNTHIAN_UI_SNAPSHOT_PORTABLE_PATHS"


def env_flag(name):
    """An integer environment variable read as a switch; unset or not a number is off."""
    try:
        return bool(int(os.environ.get(name, "0")))
    except ValueError:
        return False


_enabled = env_flag(OPTION_ENV)


def enabled():
    """True when the option is on."""
    return _enabled


def set_enabled(on):
    """Turn the option on or off for this process (the caller saves it to the config)."""
    global _enabled
    _enabled = bool(on)


def data_roots():
    """[(root name, base directory)] of the User and System roots, read now (a test or a reconfigured device may move
    them)."""
    from zyngine.zynthian_engine import zynthian_basic_engine as base
    return [("User", base.my_data_dir), ("System", base.data_dir)]


def external_roots():
    """[(root name, mount directory)] of the external storage devices mounted now."""
    from zyngine.zynthian_engine import zynthian_basic_engine as base
    try:
        dirs = zynconf.get_external_storage_dirs(base.ex_data_dir)
    except Exception as e:
        logging.debug(f"external storage not listed: {e}")
        dirs = []
    return [(f"External/{os.path.basename(d.rstrip(os.sep))}", d.rstrip(os.sep)) for d in dirs]


def ex_data_dir():
    from zyngine.zynthian_engine import zynthian_basic_engine as base
    return base.ex_data_dir.rstrip(os.sep)


def type_roots():
    """[(type, root name, folder)] every token can be written against, the deepest folder first."""
    found = []
    for name, base in data_roots():
        for t, sub in TYPE_FOLDERS.items():
            found.append((t, name, os.path.join(base, sub)))
    for name, mount in external_roots():
        found.append((EXTERNAL_TYPE, name, mount))
    found.sort(key=lambda r: len(r[2]), reverse=True)
    return found


# The environment variable a host of plugins reads the data roots from: omx-clap-host's LV2 adapter, whose workers
# plugin-hostd starts with the daemon's environment (omx-clap, lv2-as-clap-adapter spec §6.5).
PATH_ROOTS_ENV = "OMX_CLAP_PATH_ROOTS"


def path_roots_env():
    """The roots as a host of plugins is told them: one ``<type>:<Root>=<folder>`` a line, from the same table as the
    tokens this module writes, so a plugin's own state names a file by the token a snapshot uses (an LV2 sampler's
    sample under plugin-hostd). Read now: a host started after the roots moved is told where they are."""
    return "\n".join(f"{t}:{name}={folder.rstrip(os.sep)}" for t, name, folder in type_roots())


def is_token(value):
    return isinstance(value, str) and TOKEN_RE.match(value) is not None


def under(path, folder):
    return path.startswith(folder.rstrip(os.sep) + os.sep)


def file_exists(path):
    """True when the path, or its longest prefix cut at '/' or '#', is a file (or the path is a directory). A path out
    of a file:// URI is read unquoted."""
    if path.startswith(FILE_URI):
        path = unquote(path[len(FILE_URI):])
    if os.path.exists(path):
        return True
    cut = path
    while True:
        i = max(cut.rfind(os.sep), cut.rfind("#"))
        if i <= 0:
            return False
        cut = cut[:i]
        if os.path.isfile(cut):
            return True
        if os.path.isdir(cut):
            return False


def to_portable(path):
    """The token naming an absolute path by its root, or the path as it is when it is under no root (or no path)."""
    if isinstance(path, str) and path.startswith(FILE_URI):
        return FILE_URI + to_portable(path[len(FILE_URI):]) if path[len(FILE_URI):].startswith(os.sep) else path
    if not isinstance(path, str) or not os.path.isabs(path):
        return path
    for t, name, folder in type_roots():
        if under(path, folder):
            return f"<{t}:{name}>/{path[len(folder.rstrip(os.sep)) + 1:]}"
    return path


def token_folder(t, root):
    """The folder a token's type and root name now stand for; None for an unknown type."""
    if root.startswith("External/"):
        return os.path.join(ex_data_dir(), root[len("External/"):]) if t == EXTERNAL_TYPE else None
    sub = TYPE_FOLDERS.get(t)
    if sub is None:
        return None
    base = dict(data_roots()).get(root)
    return os.path.join(base, sub) if base else None


def other_mounts(label):
    return [mount for name, mount in external_roots() if name != f"External/{label}"]


def from_portable(value):
    """The absolute path a token names under the current roots. A token of an external device whose label is not
    mounted is looked for on every mounted device by its relative path (a stick that mounts under another label).
    Anything that is not a token is returned as it is."""
    m = TOKEN_RE.match(value) if isinstance(value, str) else None
    if not m:
        return value
    t, root, rel = m[1], m[2], m[3]
    folder = token_folder(t, root)
    if folder is None:
        logging.warning(f"portable path {value}: unknown type '{t}', kept as it is")
        return value
    path = os.path.join(folder, rel)
    if root.startswith("External/") and not file_exists(path):
        for mount in other_mounts(root[len("External/"):]):
            moved = os.path.join(mount, rel)
            if file_exists(moved):
                logging.info(f"portable path {value}: found on {mount}")
                return moved
    if not file_exists(path):
        logging.warning(f"portable path {value}: {path} is not there")
    return path


def from_absolute(path):
    """An absolute path an older snapshot saved: kept when its file is there, otherwise mapped onto the current roots
    by its place under a type folder (…/soundfonts/sf2/<rel>) or under the external mount directory
    (<ex_data_dir>/<label>/<rel>). Kept as it is when nothing maps."""
    if not isinstance(path, str) or not os.path.isabs(path) or file_exists(path):
        return path
    candidates = []
    for t, sub in TYPE_FOLDERS.items():
        marker = os.sep + sub + os.sep
        i = path.rfind(marker)
        if i >= 0:
            rel = path[i + len(marker):]
            candidates += [os.path.join(base, sub, rel) for _, base in data_roots()]
    exd = ex_data_dir()
    if under(path, exd):
        label, _, rel = path[len(exd) + 1:].partition(os.sep)
        if rel:
            candidates += [os.path.join(mount, rel) for mount in other_mounts(label)]
    for c in candidates:
        if file_exists(c):
            logging.info(f"snapshot path {path} is now {c}")
            return c
    return path


def resolve(value):
    """What a snapshot's path field means on this device: a token resolved, an old absolute path kept or mapped."""
    if isinstance(value, str) and value.startswith(FILE_URI):
        rest = value[len(FILE_URI):]
        return FILE_URI + resolve(rest) if rest.startswith((os.sep, "<")) else value
    if is_token(value):
        return from_portable(value)
    return from_absolute(value)


def resolve_token(value):
    """A token resolved under the current roots (a file:// URI's too); anything else as it is."""
    if isinstance(value, str) and value.startswith(FILE_URI + "<"):
        return FILE_URI + from_portable(value[len(FILE_URI):])
    return from_portable(value)


def map_row(row, fn):
    """A copy of a state row with fn applied to each string element, nested rows included."""
    if isinstance(row, (list, tuple)):
        return [map_row(e, fn) for e in row]
    if isinstance(row, str):
        return fn(row)
    return row


def path_symbols(controllers_dict):
    """The symbols of a processor's controllers whose value is a path (zctrl.is_path)."""
    return [symbol for symbol, zctrl in (controllers_dict or {}).items() if getattr(zctrl, "is_path", False)]


def map_state(state, fn, paths=()):
    """A copy of a processor state with fn applied to the paths of its STATE_PATH_ROWS and to the value of each
    controller named in paths. The state given is not changed."""
    if not isinstance(state, dict):
        return state
    state = dict(state)
    for key in STATE_PATH_ROWS:
        if state.get(key):
            state[key] = map_row(state[key], fn)
    controllers = state.get("controllers")
    if isinstance(controllers, dict) and paths:
        controllers = dict(controllers)
        for symbol in paths:
            ctrl = controllers.get(symbol)
            if isinstance(ctrl, dict) and "value" in ctrl:
                controllers[symbol] = {**ctrl, "value": fn(ctrl["value"])}
        state["controllers"] = controllers
    return state


def portable_state(state, paths=()):
    """A processor state as a snapshot keeps it: every path under a root written as a token (paths: the symbols of
    the controllers that are paths). With the option off, the state as it is."""
    if not enabled():
        return state
    return map_state(state, to_portable, paths)


def resolved_state(state, paths=()):
    """A snapshot's processor state as this device reads it: tokens resolved, old absolute paths kept or mapped. With
    the option off, only tokens are resolved and every other path is kept as it is."""
    return map_state(state, resolve if enabled() else resolve_token, paths)
