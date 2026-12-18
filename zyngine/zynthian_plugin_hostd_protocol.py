# -*- coding: utf-8 -*-
# ******************************************************************************
# ZYNTHIAN PROJECT: plugin-hostd protocol (zynthian_plugin_hostd_protocol)
#
# What plugin-hostd declares about its own protocol. Its reply codes (number, name, sentence) and the grammar of a word
# of its lines are its Python client's (plugin_hostd_protocol), which reads the table its package installs; the
# defaults of its configuration are read from the daemon's installed file. Nothing here is typed twice.
# The line the daemon prints when it is ready is read by zynthian-sys's sbin/plugin-hostd-start.sh,
# which starts every plugin-hostd on a Zynthian.
#
# Copyright (C) 2026 Pau Aliagas <linuxnow@gmail.com>
#
# This program is free software; you can redistribute it and/or modify it under the terms
# of the GNU General Public License as published by the Free Software Foundation; either
# version 2 of the License, or any later version. See the LICENSE.txt file.
# ******************************************************************************

import os
import sys
import json
import logging

# the directory omx-contract-data installs its Python readers in: the catalog reader is read from there
SHARE_PATH = os.environ.get("ZYNTHIAN_OMX_CONTRACT_SHARE", "/usr/share/omx-contract")
if SHARE_PATH not in sys.path:
    sys.path.append(SHARE_PATH)

# Without omx-contract's reader or plugin-hostd's client (or with a client before its address codec) the module still
# imports: MISSING says which is absent, every reply_codes() fails with it (so the plugin-hostd engine does not start,
# and says why), the words of a line and a plugin's address raise ProtocolError, and no word reads as a CLAP address.
# The rest of Zynthian does not need them.
try:
    from omx_contract_catalog import load_catalog, sentence_of  # noqa: E402
    from plugin_hostd_protocol import Protocol, ProtocolError  # noqa: E402
    from plugin_hostd_protocol import words, quote, encode_path, decode_path, uri_word, pin_key  # noqa: F401
    # a plugin's address clap:<path>#<id> and key urn:clap:<id>: the protocol's codec, never a prefix spelled here
    from plugin_hostd_protocol import clap_address, clap_address_of, clap_address_parts, clap_key, clap_key_id, CLAP_PREFIX  # noqa: F401
    # the grouping reasons a plan gives, as constants the client writes from plugin-hostd's domain
    # plugin-hostd/grouping: a reason is compared with one of these, never with a word typed here
    from plugin_hostd_protocol import GroupingReason  # noqa: F401
    MISSING = None
except ImportError as e:
    MISSING = f"the Python module {e.name} is not installed, or is too old ({e})"
    Protocol = load_catalog = sentence_of = None

    class ProtocolError(Exception):
        """plugin-hostd's client is not installed: no line can be read or written."""

    def _absent(*args, **kwargs):
        raise ProtocolError(MISSING)

    words = quote = encode_path = decode_path = uri_word = pin_key = _absent
    clap_address = clap_address_of = clap_key = clap_key_id = _absent

    def clap_address_parts(address):
        """Without the codec no word reads as a CLAP address."""
        return None

    CLAP_PREFIX = None  # unknown without the codec: a caller asks MISSING first

    class _absent_names:
        """The names a client declares, without the client: asking one says which module is missing."""

        def __getattr__(self, name):
            raise ProtocolError(MISSING)

    GroupingReason = _absent_names()

# Where the files are: libplugin-hostd-protocol0 (plugin-hostd 0.16.0 on) installs them in its own directory, the
# daemon's as plugin-hostd.json; plugin-hostd before 0.16.0 installed that one as protocol.json in its directory.
# The first place that holds the daemon's file is the one read.
PLACES = (("/usr/share/plugin-hostd-protocol", "plugin-hostd.json"), ("/usr/share/plugin-hostd", "protocol.json"))
DAEMON_FILES = tuple(name for _, name in PLACES)
PROTOCOL_DIR = os.environ.get("ZYNTHIAN_PLUGIN_HOSTD_PROTOCOL_DIR")


def daemon_file(directory=None):
    """(directory, name) of the daemon's protocol file: in the given directory (or ZYNTHIAN_PLUGIN_HOSTD_PROTOCOL_DIR)
    under either name, else the first of PLACES that holds it; the first candidate when none does."""
    directory = directory or PROTOCOL_DIR
    places = [(directory, name) for name in DAEMON_FILES] if directory else list(PLACES)
    for d, name in places:
        if os.path.isfile(os.path.join(d, name)):
            return d, name
    return places[0]


def read(name, directory=None):
    """The JSON file plugin-hostd installs under that name; (contents, None), or ({}, why it is not there)."""
    path = os.path.join(directory or daemon_file()[0], name)
    try:
        with open(path) as f:
            return json.load(f), None
    except (OSError, ValueError) as e:
        return {}, f"plugin-hostd's protocol file {path} is not readable ({e})"


# ---- The words of a line (words, quote), the percent-encoded path of a clap: uri (encode_path, decode_path) and what
# a plugin's uri is as a word and as the key of a pin (uri_word, pin_key) are plugin-hostd's own: its Python client,
# plugin_hostd_protocol (python3-plugin-hostd-protocol), writes them once for every controller. They keep their names
# here for the modules that read them from this one.


def config_default(key, directory=None):
    """The default of a key of plugin-hostd's configuration, from the installed protocol file; None when the file
    or the key is absent."""
    directory, name = daemon_file(directory)
    for entry in read(name, directory)[0].get("config", []):
        if entry.get("key") == key:
            return entry.get("default")
    return None


# ---- The units: param_info answers a unit as an id of PARAM_UNITS, the item of omx-contract's domain param (in its
# contract directory), and that item gives each id the symbol a screen writes (its x-symbol: % for percent, nothing for
# the unit-less id). Both are read from the installed domain; no unit is spelt here.
CONTRACT_PATH = "/usr/share/omx-contract/contract.d"
UNITS_DOMAIN = ("param", "param.json")
UNITS_ITEM = "PARAM_UNITS"

_unit_symbols = {}  # contract directories => {unit id: its symbol}


def unit_symbols():
    """{unit id: its symbol} from PARAM_UNITS of the domain param in the first contract directory that holds it
    (OMX_CONTRACT_PATH's, else the installed one); {} when it cannot be read."""
    dirs = tuple(d for d in (os.environ.get("OMX_CONTRACT_PATH") or CONTRACT_PATH).split(":") if d)
    if dirs not in _unit_symbols:
        path = next((p for p in (os.path.join(d, *UNITS_DOMAIN) for d in dirs) if os.path.isfile(p)), None)
        try:
            if path is None:
                raise OSError("no %s in %s" % (os.path.join(*UNITS_DOMAIN), ", ".join(dirs)))
            with open(path) as f:
                members = json.load(f)["components"]["schemas"][UNITS_ITEM]["oneOf"]
            _unit_symbols[dirs] = {m["const"]: m["x-symbol"] for m in members}
        except (OSError, ValueError, KeyError, TypeError) as e:
            logging.warning("omx-contract's domain param is not readable (%s): no unit is shown", e)
            return {}
    return _unit_symbols[dirs]


def unit_symbol(unit):
    """The symbol a screen writes for a unit id: '' for the unit-less id and for a word PARAM_UNITS does not declare."""
    return unit_symbols().get(unit) or ""


def no_unit():
    """The unit-less id of PARAM_UNITS (the one whose symbol is empty); None when the domain cannot be read."""
    return next((unit for unit, symbol in unit_symbols().items() if symbol == ""), None)


def placement_words(directory=None):
    """plugin-hostd's placement words (plugin-hostd-protocol 0.22.2 on): the installed
    protocol file's placement section, its modes (auto, own, chain, pool), add's key place=, the reasons and their
    separators, the outcome words of a move (restart, unchanged). {} when the file declares no place key and no modes:
    an older plugin-hostd, to which no placement is offered and no place= is sent."""
    directory, name = daemon_file(directory)
    words = read(name, directory)[0].get("placement") or {}
    return words if words.get("place_key") and words.get("modes") else {}


# ---- The reply codes: the number of a code by its name, its name by its number and its sentence are the client's
# (Protocol: code, name, sentence), read from plugin-hostd-protocol's installed table, the contract directory's
# vocabularies and the owners' catalogs. A code is named as its owner names it: reply.<group>.<reason>. From
# plugin-hostd-protocol 0.5.8 on the table names every code the engine branches on, so mod-host's own list is not read.
# Which refusals are transient is the table's too (transient), and so are the verbs and feedback lines a decoded line is
# compared with (verb); the grouping reasons a plan gives are the client's GroupingReason, written from plugin-hostd's domain.


class instance_states:
    """The states instance_info answers for an instance plugin-hostd holds bypassed, in no worker, while its plugin's
    check runs or because the check refused it: the installed protocol file's instance_states, read once. A state the
    engine branches on is asked by name with need(), which gives None, and logs it once, when the file does not
    declare it."""

    def __init__(self, directory=None):
        directory, name = daemon_file(directory)
        rows = read(name, directory)[0].get("instance_states") or ()
        self.names = tuple(r["name"] for r in rows if isinstance(r, dict) and isinstance(r.get("name"), str))
        self.missing = []

    def need(self, name):
        """The state as the file declares it, None (logged once) when it does not."""
        if name in self.names:
            return name
        if name not in self.missing:
            self.missing.append(name)
            logging.error("plugin-hostd's protocol file declares no instance state %s: a held instance reads as down", name)
        return None

    def held(self, state):
        """Whether a state instance_info answered is one of an instance no worker holds."""
        return state in self.names


def device_language():
    """The language the device runs in, as its locale names it (LC_ALL, LC_MESSAGES, LANG): ca for ca_ES.UTF-8, en
    for C, POSIX or none."""
    for var in ("LC_ALL", "LC_MESSAGES", "LANG"):
        value = os.environ.get(var)
        if value:
            lang = value.split(".")[0].split("@")[0].split("_")[0]
            return "en" if lang in ("C", "POSIX", "") else lang
    return "en"


class reply_codes:
    """plugin-hostd's reply codes, as its client reads them once from the installed files.
    needs: the names the caller branches on. A file that is missing or unreadable, or a name no file declares,
    leaves loaded False and failure saying which, logged once as an error here. A caller that asks for each name where
    it uses it (need, one name per call) says verify() once when it has asked for all: the names asked are `needs`, the ones judged `judged`."""

    def __init__(self, needs=(), table=None, directory=None):
        self.client, failure = None, MISSING
        try:
            if not MISSING:
                self.client = Protocol(table=table)
        except (ProtocolError, KeyError, TypeError) as e:
            failure = f"plugin-hostd's protocol table is not usable: {e}"
        # the JACK metadata a worker sets on an instance's client (plugin-hostd-protocol 0.5.5 and later), from
        # the table the client read
        self.node_metadata = {}
        if self.client is not None:
            try:
                with open(self.client.table_path) as f:
                    self.node_metadata = {r["name"]: r for r in json.load(f).get("node_metadata", [])}
            except (OSError, ValueError, KeyError, TypeError) as e:
                logging.error("plugin-hostd's protocol table %s gives no node metadata (%s)", self.client.table_path, e)
        self.needs, self.judged, self.base_failure, self.logged = [], [], failure, False
        self.needs = list(needs)
        self.failure = self.loaded = None
        self.verify()

    def need(self, name):
        """The number a name stands for, and the name is one the caller branches on: a name no file declares gives None
        here and fails verify(), which says which. The name is the argument, the shape the thin-integration check
        (tools/restated_declarations.py) reads as asking the owner."""
        if name not in self.needs:
            self.needs.append(name)
        return self.find(name)

    def verify(self):
        """Judge the names asked so far: failure says the table is not usable, or which names no file declares, and
        loaded is False; logged once as an error. Returns loaded."""
        self.judged = list(self.needs)
        missing = [n for n in self.needs if self.find(n) is None]
        self.failure = self.base_failure or (
            f"plugin-hostd's protocol files do not declare {', '.join(missing)}" if missing else None)
        self.loaded = self.failure is None
        if self.failure and not self.logged:
            self.logged = True
            # a Zynthian without plugin-hostd's packages is not broken: it has no plugin-hostd engine
            (logging.info if MISSING else logging.error)("%s: the plugin-hostd engine will not start", self.failure)
        return self.loaded

    def instance_key(self):
        """The JACK metadata key a worker sets on each instance's client, its value the instance: what tells a
        plugin-hostd client from any other, never its name; None from a protocol before 0.5.5, which declares none."""
        return self.node_metadata.get("instance", {}).get("key")

    def find(self, name):
        """The number a name stands for; None for a name no file declares."""
        if self.client is not None:
            try:
                return self.client.code(name)
            except ProtocolError:
                pass
        return None

    def code(self, name):
        """The number a name stands for; KeyError for a name no file declares."""
        code = self.find(name)
        if code is None:
            raise KeyError(name)
        return code

    def name(self, code):
        return (self.client.name(code) if self.client is not None else None) or f"ERR_{-code}"

    def sentence(self, code, lang=None):
        """What an owner's code says to the operator in `lang` (the device's language by default): its owner's catalog
        sentence, else its English source sentence; None for a number no owner code has."""
        if self.client is None:
            return None
        lang = lang or device_language()
        source = self.client.sentence(code)
        name = self.client.names.get(code)
        owner = self.client.owners.get(name)
        if source is None or lang == "en" or owner is None:
            return source
        # an entry of an owner's catalog is a sentence or an object carrying it (omx-contract 3.18.0): the owner's
        # reader says which, and skips an entry made from another source sentence. The client's own sentence() hands
        # the object back whole in a language other than English, so the catalog is read here.
        return sentence_of(load_catalog(owner, lang, self.client.datadir), name, source)

    def meaning(self, code):
        """What a code says to the operator: its owner's sentence in the device's language, else its name."""
        return self.sentence(code) or self.name(code)

    def transient(self, code):
        """Whether a refusal is transient, as the protocol table declares it: the same request may succeed later with
        nothing changed by the caller (the worker not up yet, the storm bound spent, the verb dropped with its worker).
        False for a code the table does not declare, and without the client."""
        if self.client is None:
            return False
        try:
            return self.client.transient(code)
        except ProtocolError:
            return False

    @property
    def verb(self):
        """The verbs and feedback lines the protocol table declares, each a constant valued with its word (verb.output_set):
        a decoded line is compared with one of these, never with a word typed here. ProtocolError without the client."""
        if self.client is None:
            raise ProtocolError(self.failure or MISSING)
        return self.client.verb
