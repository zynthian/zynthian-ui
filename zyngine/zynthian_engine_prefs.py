# -*- coding: utf-8 -*-
# ******************************************************************************
# ZYNTHIAN PROJECT: Zynthian Engine Preferences
#
# Local user preferences of the engines, global (not per chain nor per snapshot):
# whether the custom GUI widget is used and which one, ...
#
# They are saved in $ZYNTHIAN_CONFIG_DIR/engine_prefs.json, apart from engine_config.json (which is the list of
# engines and is rewritten by the engine database tools):
#
#   {"version": 1,
#    "engines": {
#      "https://github.com/dcoredump/dexed.lv2": {"custom_gui_allow": true,
#                                                 "custom_gui_widget": "http://zynthian.org/plugins/zyngui/..."},
#      "zynthian_engine_pianoteq": {"custom_gui_allow": false}
#    }}
#
# Engines are identified by a stable key (see zynthian_engine.get_pref_key): the plugin URI for LV2 plugins, the
# class name for the rest. A preference that is not in the file has its default value.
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

import os
import json
import logging

FILE_VERSION = 1


class zynthian_engine_prefs:

    def __init__(self, fpath=None):
        self._fpath = fpath
        self._engines = None  # Loaded on first use
        self.generation = 0  # Increased on every change: whoever caches a preference can check it
        # Default values of preferences, for the engines that don't have them saved. Set by the UI at startup, as
        # they depend on the display (the core knows nothing of it): defaults[name] = value
        self.defaults = {}

    @property
    def fpath(self):
        if self._fpath is None:
            self._fpath = f"{os.environ['ZYNTHIAN_CONFIG_DIR']}/engine_prefs.json"
        return self._fpath

    def load(self):
        """Read the file. A missing file is an empty one; a broken one is kept aside, as .bad"""
        self._engines = {}
        try:
            with open(self.fpath, "r") as f:
                data = json.load(f)
            engines = data["engines"]
            if not isinstance(engines, dict):
                raise ValueError("'engines' is not an object")
            self._engines = {key: prefs for key, prefs in engines.items() if isinstance(prefs, dict)}
        except FileNotFoundError:
            pass
        except Exception as e:
            logging.error(f"Can't read engine preferences from '{self.fpath}' => {e}")
            try:
                os.replace(self.fpath, self.fpath + ".bad")
            except OSError:
                pass

    def save(self):
        """Write the file in one step, so it is never left half written"""
        tmp = self.fpath + ".tmp"
        try:
            with open(tmp, "w") as f:
                json.dump({"version": FILE_VERSION, "engines": self._engines}, f, indent=2, sort_keys=True)
                f.write("\n")
            os.replace(tmp, self.fpath)
        except Exception as e:
            logging.error(f"Can't save engine preferences to '{self.fpath}' => {e}")

    def get(self, key, name, default=None):
        """Preference 'name' of the engine 'key', or default"""
        if self._engines is None:
            self.load()
        return self._engines.get(key, {}).get(name, default)

    def set(self, key, name, value):
        """Set a preference and save it. None removes it (back to its default)"""
        if self._engines is None:
            self.load()
        prefs = self._engines.get(key, {})
        if (value is None and name not in prefs) or (name in prefs and prefs[name] == value):
            return
        if value is None:
            prefs.pop(name, None)
        else:
            prefs[name] = value
        if prefs:
            self._engines[key] = prefs
        else:
            self._engines.pop(key, None)
        self.generation += 1
        self.save()


# Preferences of this user, shared by all the engines
engine_prefs = zynthian_engine_prefs()
