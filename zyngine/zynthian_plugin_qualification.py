# -*- coding: utf-8 -*-
# ******************************************************************************
# ZYNTHIAN PROJECT: plugin qualification (zynthian_plugin_qualification)
#
# What plugin-db answers about a plugin on this machine. Nothing is read, judged or worded here: the answer is
# plugin-db's reader's (python3-plugin-db, `plugin-db query --json <address> <here>`), a dict of the words of its
# vocabulary:
#
#   state    unqualified, qualified, isolated-only, conditions-unmet, refused, absent
#   runs     shared, alone, not-loaded
#   reason   why, a word with its sentence in the device's language (plugin_db.why)
#   source   none, local, reference
#   tier     in-process, isolated, or None: the answering record's, never worked out here
#   figures  None, or the latency in ms at this rate and quantum, the line and where it stands against it
#            (within, over, unmeasured)
#
# The facts of here (the machine class, the host and its version, the hosting epoch, the rules, the record schema)
# are plugin-qualify's constants: `plugin-qualify here --json` prints them, and the rate and the quantum are jackd's.
# The store is plugin-db's system store (/var/lib/plugin-db, asked with --system), the one plugin-qualify's sync
# service fills with --system; a store named to qualification() is asked instead. plugin-db reads one store per call
# and its default without --system is the user's (~/.local/state/plugin-db), which holds nothing on a device.
#
# A row is addressed as plugin-db addresses it: lv2:<uri> for an LV2 plugin, clap:<id> for a CLAP one (our URL of a
# CLAP plugin is clap:<path>#<id>).
#
# Copyright (C) 2026 Pau Aliagas <linuxnow@gmail.com>
#
# This program is free software; you can redistribute it and/or modify it under the terms
# of the GNU General Public License as published by the Free Software Foundation; either
# version 2 of the License, or any later version. See the LICENSE.txt file.
# ******************************************************************************

import json
import logging
import subprocess

# Without python3-plugin-db the module still imports: MISSING says so, and asking for an answer raises HereError with it
try:
    import plugin_db
    from plugin_db.query import COMMAND
    MISSING = None
except ImportError as e:
    plugin_db = COMMAND = None
    MISSING = f"the Python module {e.name} is not installed (python3-plugin-db)"

from zyngine import zynthian_plugin_hostd_protocol

# plugin-db's format word of a CLAP plugin, the first half of its address <format>:<id>
FORMAT_CLAP = "clap"

HERE_COMMAND = "plugin-qualify"


class HereError(Exception):
    """the facts of here could not be read: no answer can be asked for"""


def address(url):
    """plugin-db's address of one of our plugin URLs; None for a URL that is no plugin's."""
    if not url or zynthian_plugin_hostd_protocol.MISSING:  # without the protocol's codec no address can be read
        return None
    parts = zynthian_plugin_hostd_protocol.clap_address_parts(url)
    if parts is not None:  # the protocol's codec reads a CLAP address; plugin-db names the plugin <format>:<id>
        return "%s:%s" % (FORMAT_CLAP, parts[1]) if parts[1] else None
    if url.startswith(zynthian_plugin_hostd_protocol.CLAP_PREFIX):  # a clap: word the codec refuses (an empty path or
        return None  # id, a bad escape) names no plugin, and is never read as an LV2 URI
    return f"lv2:{url}"


def here_facts(command=HERE_COMMAND):
    """The facts of here plugin-qualify owns, as `plugin-qualify here --json` prints them. HereError when it can't."""
    try:
        r = subprocess.run([command, "here", "--json"], capture_output=True, text=True)
    except OSError as e:
        raise HereError(f"{command} here --json => {e}")
    if r.returncode:
        raise HereError(f"{command} here --json exits {r.returncode}: {r.stderr.strip()}")
    try:
        facts = json.loads(r.stdout)
    except ValueError as e:
        raise HereError(f"{command} here --json does not print JSON => {e}")
    if not isinstance(facts, dict):
        raise HereError(f"{command} here --json does not print an object")
    return facts


class qualification:
    """The answers of plugin-db's reader, here. One command run per plugin, rate and quantum, kept until refresh()."""

    def __init__(self, store=None, command=COMMAND, here_command=HERE_COMMAND):
        self.store = store
        self.command = command
        self.here_command = here_command
        self.here = None
        self.answers = {}

    def refresh(self):
        """Forget what was answered: the next answer is asked again. Returns self."""
        self.here = None
        self.answers = {}
        return self

    def answer(self, url, rate=None, quantum=None):
        """plugin-db's answer for the plugin of one of our URLs at this rate and quantum; None for a URL that is no
        plugin's and for an entry the command can't answer for (logged). HereError when the facts of here can't be
        read: then nothing can be asked."""
        target = address(url)
        if target is None:
            return None
        if MISSING:
            raise HereError(MISSING)
        if self.here is None:
            self.here = here_facts(self.here_command)
        key = (target, rate, quantum)
        if key not in self.answers:
            try:
                # the system store, which the plugin-qualify-sync service fills (--system), unless a store is named
                self.answers[key] = plugin_db.query(target, {**self.here, "rate": rate, "quantum": quantum},
                                                    store=self.store, system=self.store is None, command=self.command)
            except (plugin_db.QueryError, OSError, ValueError) as e:
                logging.debug(f"plugin-db has no answer for {target} => {e}")
                self.answers[key] = None
        return self.answers[key]
