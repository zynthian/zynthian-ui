# -*- coding: utf-8 -*-
#
# The plugin-hostd engine against a fake daemon that follows the protocol of plugin-hostd's README.
# Runs in this suite's harness: zyncore is its fake, zynautoconnect and zynthian_lv2's plugin lookups are the stand-ins of
# tests/plugin_hostd_harness.py; the engine, zynthian_chain, zynthian_processor and zynthian_controller are the real ones.
# Skipped, naming what is missing, without the packages the engine needs (plugin_hostd_harness.need).
#
# Copyright (C) 2026 Pau Aliagas <linuxnow@gmail.com>
# SPDX-License-Identifier: GPL-2.0-or-later

import importlib
import os
import re
import sys
import json
import time
import types
import shutil
import signal
import socket
import logging
import tempfile
import unittest
from unittest import mock
from tests import plugin_hostd_harness as harness

harness.need()
import plugin_hostd_protocol  # noqa: E402

# grouping off is a setting of plugin-hostd before 0.24; from plugin-hostd-protocol 0.24 on grouping is always on, and the
# protocol declares no grouping-off reason
GROUPING_CAN_BE_OFF = hasattr(plugin_hostd_protocol.GroupingReason, "GROUPING_OFF")
NO_GROUPING_OFF = "this plugin-hostd-protocol has no grouping-off: grouping is always on"

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
FIXTURES = os.path.join(HERE, "fixtures", "plugin_hostd")
FAKE = os.path.join(HERE, "fake_plugin_hostd.py")
START_STUB = os.path.join(FIXTURES, "plugin-hostd-start")  # zynthian-sys's sbin/plugin-hostd-start.sh
sys.path[:0] = [HERE, ROOT]
# plugin-hostd's declared protocol is the one its package installs (ZYNTHIAN_PLUGIN_HOSTD_PROTOCOL_DIR names another
# place for a machine that has it elsewhere): there is no copy of it in this tree

# the ports and presets zynthian_lv2 answers for the test plugins (one registry, whoever imports this file)
LV2_PORTS = harness.LV2_PORTS
LV2_PRESETS = harness.LV2_PRESETS
_lv2 = harness.LV2

ph = importlib.import_module("zyngine.zynthian_engine_plugin_hostd")  # noqa: E402

from zyngine import zynthian_plugin_hostd_catalogue as cat  # noqa: E402
from zyngine import zynthian_plugin_hostd_grouping as grouping  # noqa: E402
from zyngine.zynthian_chain import zynthian_chain  # noqa: E402
from zyngine.zynthian_processor import zynthian_processor  # noqa: E402
from fake_plugin_hostd import fake_plugin_hostd  # noqa: E402
from fake_plugin_hostd import PLUGINS as fake_plugins  # noqa: E402


def add_line(uri, instance, mode=None):
    """The add line the engine sends: place=<mode>, auto unless given, where the installed protocol declares
    placement; else the line before it, the alias own for a plugin below our bar and nothing for the rest."""
    if ph.PLACEMENT:
        return f"add {uri} {instance} {ph.PLACEMENT['place_key']}{mode or ph.PlacementMode.AUTO}"
    return f"add {uri} {instance}" + (f" {mode}" if mode else "")


def PARAM_UNITS():
    """The members of PARAM_UNITS in omx-contract's installed domain param: the unit ids param_info answers."""
    root = (os.environ.get("OMX_CONTRACT_PATH") or "/usr/share/omx-contract/contract.d").split(":")[0]
    with open(os.path.join(root, "param", "param.json")) as f:
        return json.load(f)["components"]["schemas"]["PARAM_UNITS"]["oneOf"]


def unit_symbols():
    return {m["const"]: m["x-symbol"] for m in PARAM_UNITS()}


with open(os.path.join(FIXTURES, "omx-clap-scan.json")) as _f:
    CLAP_SCAN = json.load(_f)  # a document of omx-clap-scan --json, valid by omx-clap's omx-clap-scan.schema.json


def clap_plugin(ident, name, features, vendor="Test", version="1", inputs=0, outputs=1):
    """A plugin as the scanner's document lists it, with every field its schema requires."""
    def ports(count, name):
        return [{"id": 0, "name": name, "role": "main", "channels": 2, "kind": "unknown", "jack": [f"{name}_1"]}] * count
    return {"id": ident, "name": name, "vendor": vendor, "version": version, "description": "", "url": "",
            "features": list(features), "params": [], "remote_controls": [],
            "audio_ports": {"inputs": ports(inputs, "in"), "outputs": ports(outputs, "out")},
            "note_ports": {"inputs": 0, "outputs": 0}, "panel": None}


def clap_scan(*files):
    """The scanner's document of (path, plugin) files, in the order given."""
    return {"scanner": "omx-clap-scan", "version": CLAP_SCAN["version"],
            "files": [{"path": path, "plugins": [plugin]} for path, plugin in files]}


def clap_mverb(ident="studio.kx.distrho.MVerb", name="MVerb"):
    return clap_plugin(ident, name, ("audio-effect", "reverb", "stereo"), vendor="falkTX", version="1.0", inputs=1)


def lv2_info(name, uri, etype="Audio Effect"):
    return {"ID": name, "NAME": name, "TITLE": name, "TYPE": etype, "CAT": "Other", "ENABLED": True, "INDEX": 0,
            "URL": uri, "UI": "", "DESCR": "", "QUALITY": 0, "COMPLEX": 0, "EDIT": 0}


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def wait_for(predicate, what, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.02)
    raise AssertionError(f"timed out waiting for {what}")


def write_python_wrapper(path):
    """A python3 on PATH that runs this interpreter"""
    with open(path, "w") as f:
        f.write('#!/bin/sh\nexec "%s" "$@"\n' % sys.executable)
    os.chmod(path, 0o755)


class plugin_hostd_case(unittest.TestCase):

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name
        # PATH holds python3 for the fake daemon and nothing else, unless a test adds omx-panel
        self.bin = os.path.join(self.tmp, "bin")
        os.mkdir(self.bin)
        write_python_wrapper(os.path.join(self.bin, "python3"))  # not a symlink: the write guard follows links
        os.symlink(os.path.join(FIXTURES, "omx-panel"), os.path.join(self.bin, "omx-panel"))  # the pages are omx-panel's
        self.starts = os.path.join(self.tmp, "starts")
        patcher = mock.patch.dict(os.environ, {
            "PATH": self.bin, "FAKE_HOSTD_JOURNAL": os.path.join(self.tmp, "journal"),
            "START_STUB_LOG": self.starts, "START_STUB_DIR": self.tmp, "ZYNTHIAN_PLUGIN_ENGINE": "plugin-hostd"})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.auto = self.auto_descriptors()
        with open(os.path.join(self.tmp, "auto.json"), "w") as f:
            json.dump(self.auto, f)
        os.environ["FAKE_HOSTD_DESCRIPTORS"] = os.path.join(self.tmp, "auto.json")  # for a daemon the start script runs
        self.port = free_port()
        ph.daemon = ph.plugin_hostd_daemon(self.port)
        ph.daemon.start_script = os.path.join(self.tmp, "not-installed")
        ph.daemon.conf = os.path.join(self.tmp, "no.conf")
        self.addCleanup(lambda: (ph.daemon.stop(), ph.daemon.client.close()))
        ph._logged.clear()
        ph.layout_cache.clear()
        ph.drawn_cache.clear()
        ph.own_panels.clear()
        ph.description_cache.clear()
        os.environ.pop("OMX_PANEL_STUB_OLD", None)
        ph.probe_cache.clear()
        ph.DESCRIPTOR_WAIT = 0.5
        # zynautoconnect and zynthian_lv2's plugin lookups are the stand-ins; the menus' lists by type start empty
        harness.stand_in(self)
        # The catalogue makes the PH entries the tests add, from jalv's LV2 ones and the CLAP scan
        self.info = {"JV/Amp": lv2_info("Amp", "urn:test:amp"), "JV/NoPin": lv2_info("NoPin", "urn:test:nopin"),
                     "JV/Big": lv2_info("Big", "urn:test:big")}
        cat.add_catalogue(self.info, clap=cat.scanned_plugins(CLAP_SCAN), binary=FAKE)
        # The graph as a worker leaves it after a chain: a member it runs in the head's client has no port
        sys.modules["zynautoconnect"].get_ports.return_value = []
        # a protocol before 0.5.5 declares no instance key; test_hosted_client gives one
        sys.modules["zynautoconnect"].hosted_key.return_value = None
        sys.modules["zynautoconnect"].hosted_client.side_effect = None
        self.sm = mock.MagicMock()
        self.sm.chain_manager.engine_info = self.info
        self.sm.chain_manager.chains = {}
        self.next_id = 1

    def auto_descriptors(self):
        """A plugin of the fake with no descriptor of the test's own is described from its parameters, as a scan would."""
        auto = {}
        for uri, plugin in fake_plugins.items():
            path = os.path.join(self.tmp, "auto-" + re.sub(r"\W", "_", uri) + ".descriptor.json")
            controls = [{"id": (int(k) if k.isdigit() else k), "name": k.capitalize(), "kind": "travel",
                         "travel": {"min": v[2], "max": v[3], "unit": v[0], "default": v[4], "scale": v[1]},
                         "group": ["Params"], "meaning": "unknown"} for k, v in plugin["params"].items()]
            with open(path, "w") as f:
                json.dump({"origin": "scanned", "plugin": {"id": uri, "format": "lv2", "uri": uri, "name": uri}, "controls": controls}, f)
            auto[uri] = path
        return auto

    def serve(self, **kw):
        # a plugin of the fake with no descriptor of the test's own is described from its parameters, as a scan would
        given = kw.pop("descriptors", None)
        descriptors = self.auto_descriptors() if given is None else dict(given)  # the fake's plugins as they are now
        fake = fake_plugin_hostd(self.port, descriptors=descriptors, **kw).start()
        self.addCleanup(fake.stop)
        return fake

    def chain(self, chain_id=1):
        chain = zynthian_chain(chain_id, midi_chan=0)
        self.sm.chain_manager.chains[chain_id] = chain
        return chain

    def add(self, chain, code, xconfig=None):
        """What chain_manager.add_processor does: insert, start the engine, rebuild the graph."""
        proc = zynthian_processor(code, self.info[code], self.next_id)
        self.next_id += 1
        chain.insert_processor(proc)
        engine = ph.zynthian_engine_plugin_hostd(code, self.sm)
        if xconfig:
            engine.set_extended_config(xconfig)
        proc.set_engine(engine)
        chain.rebuild_graph()
        return proc

    def remove(self, chain, proc):
        """What chain_manager.remove_processor does: out of the chain, then stop the unused engine."""
        chain.remove_processor(proc)
        proc.engine.stop()

    def started(self):
        """The runs of plugin-hostd-start.sh: its arguments and the PHD_CONF it was given."""
        try:
            with open(self.starts) as f:
                return f.read().splitlines()
        except FileNotFoundError:
            return []

    def journal(self):
        try:
            with open(os.environ["FAKE_HOSTD_JOURNAL"]) as f:
                return [line.rstrip("\n").split(" ", 1) for line in f]
        except FileNotFoundError:
            return []


class test_daemon(plugin_hostd_case):

    def test_starts_a_daemon_when_none_answers_and_stops_only_that_one(self):
        ph.daemon.start_script = START_STUB
        chain = self.chain()
        proc = self.add(chain, "PH/Amp")
        started = ph.daemon.pid
        self.assertIsNotNone(started, "no daemon answered, so the engine starts one")
        self.assertEqual(self.started(), [f"{self.port} {self.port + 1} PHD_CONF={ph.daemon.conf}"],
                         "through zynthian-sys's script, on the engine's port and the feedback port after it, with its config")
        self.assertEqual({pid for pid, _ in self.journal()}, {str(started)}, "the add reached the started process")
        self.assertIn([str(started), add_line("urn:test:amp", 1000)], self.journal())
        self.remove(chain, proc)
        self.assertIsNone(ph.daemon.pid)
        with self.assertRaises(ProcessLookupError, msg="the daemon it started is stopped with its last instance"):
            os.kill(started, 0)

    def test_reuses_a_running_daemon_and_never_stops_it(self):
        fake = self.serve()
        chain = self.chain()
        proc = self.add(chain, "PH/Amp")
        self.assertIsNone(ph.daemon.pid, "a daemon answered, so none is started")
        self.assertEqual(self.started(), [], "and the start script is not run")
        self.assertIn(add_line("urn:test:amp", 1000), fake.lines)
        self.remove(chain, proc)
        ph.daemon.stop()
        self.assertNotIn("quit", fake.lines)
        self.assertEqual(ph.plugin_hostd_client(self.port).call("worker_list"), (0, ""),
                         "the daemon it did not start still answers")

    def test_mod_host_on_the_port_is_not_taken_for_plugin_hostd(self):
        fake = self.serve(mod_host=True)
        with self.assertRaises(ph.plugin_hostd_down):
            self.add(self.chain(), "PH/Amp")
        self.assertFalse([line for line in fake.lines if line.startswith("add")])

    def test_an_instance_number_taken_by_another_controller_is_skipped(self):
        fake = self.serve()
        fake.instances[1000] = "urn:test:amp"
        fake.params[1000] = {"gain": 0.0}
        proc = self.add(self.chain(), "PH/Amp")
        self.assertEqual(proc.jackname, "effect_1001")
        self.assertEqual(fake.instances[1001], "urn:test:amp")

    def test_refusals_are_exceptions_that_carry_their_names(self):
        self.serve()
        client = ph.plugin_hostd_client(self.port)
        with self.assertRaises(ph.plugin_hostd_error) as refused:
            client.call("frobnicate 1")
        self.assertEqual((refused.exception.code, refused.exception.name), (-902, "reply.host.invalid-operation"))
        with self.assertRaises(ph.plugin_hostd_error) as refused:
            client.call("descriptor_get urn:test:none")
        self.assertEqual(refused.exception.name, "reply.plugin-hostd.descriptor-absent")
        self.assertEqual(ph.plugin_hostd_error(-501, "x").name, "reply.plugin-hostd.placement-invalid")
        self.assertEqual(ph.plugin_hostd_error(-531, "x").name, "reply.plugin-hostd.descriptor-scan-failed")

    def test_a_daemon_that_does_not_answer_times_out(self):
        silent = socket.socket()
        silent.bind(("127.0.0.1", self.port))
        silent.listen(1)
        self.addCleanup(silent.close)
        client = ph.plugin_hostd_client(self.port)
        with self.assertRaises(ph.plugin_hostd_timeout):
            client.call("worker_list", timeout=0.2)
        self.assertIsNone(client.sock, "a late reply is never read as the next one")

    def test_a_dead_daemon_is_restarted_and_its_instances_replayed(self):
        ph.daemon.start_script = START_STUB
        chain = self.chain()
        amp1, amp2 = self.add(chain, "PH/Amp"), self.add(chain, "PH/Amp")
        amp2.controllers_dict["gain"].set_value(4.5)
        first = ph.daemon.pid
        os.kill(first, signal.SIGKILL)
        self.assertTrue(ph.daemon.wait_gone(5.0))
        amp1.controllers_dict["gain"].set_value(-2.0)
        self.assertNotEqual(ph.daemon.pid, first)
        second = str(ph.daemon.pid)
        lines = [line for pid, line in self.journal() if pid == second]
        for expected in (add_line("urn:test:amp", 1000), add_line("urn:test:amp", 1001), "param_set 1001 gain 4.5",
                         "chain 1 1000 1001"):
            self.assertIn(expected, lines)
        self.assertEqual(lines[-1], "param_set 1000 gain -2", "the command that met the dead daemon is sent last")
        self.assertLess(lines.index("param_set 1001 gain 4.5"), lines.index("chain 1 1000 1001"))


class test_protocol(plugin_hostd_case):
    """The reply codes are plugin-hostd's Python client's, read from the installed table alone: from
    plugin-hostd-protocol 0.5.8 on it names every code the engine branches on, and mod-host.json is not read."""

    def declared(self, reply_codes=None, host_errors=None, node_metadata=None):
        """(table, directory) of a protocol with the given codes, for a daemon that declares something else."""
        directory = os.path.join(self.tmp, "protocol")
        os.makedirs(directory, exist_ok=True)
        table = os.path.join(directory, "table.json")
        with open(table, "w") as f:
            table_data = {"commands": [], "feedback": [], "protocol_errors": [],
                          "reply_codes": [{"resp": c, "code": n} for n, c in (reply_codes or {}).items()]}
            if node_metadata is not None:
                table_data["node_metadata"] = node_metadata
            json.dump(table_data, f)
        with open(os.path.join(directory, "mod-host.json"), "w") as f:
            json.dump({"host_errors": host_errors or []}, f)
        return table, directory

    def codes(self, table, directory, needs=()):
        return ph.zynthian_plugin_hostd_protocol.reply_codes(needs=needs, table=table, directory=directory)

    def test_a_code_is_named_by_the_file_not_by_the_engine(self):
        p = self.codes(*self.declared(
            {"reply.test.odd": -777},
            host_errors=[{"name": "ERR_HOST_INVALID_URI", "value": -101}, {"name": "ERR_LV2_INVALID_URI", "value": -101}]))
        self.assertEqual((p.name(-777), p.code("reply.test.odd"), p.name(-101)),
                         ("reply.test.odd", -777, "ERR_101"), "a name mod-host.json alone declares is not read")
        self.assertIsNone(p.find("ERR_HOST_INVALID_URI"))
        self.assertEqual(p.name(-501), "ERR_501", "a code the files do not declare is a bare number")
        with self.assertRaises(KeyError):
            p.code("reply.plugin-hostd.placement-invalid")

    def test_the_instance_key_is_the_table_s(self):
        """The key a worker sets on an instance's client is the one the client's table declares, and a
        table before 0.5.5, which declares none, gives None"""
        key = "http://example.org/test#instance"
        p = self.codes(*self.declared(node_metadata=[{"name": "instance", "key": key}]))
        self.assertEqual(p.instance_key(), key)
        self.assertIsNone(self.codes(*self.declared()).instance_key())

    def test_the_installed_files_name_what_the_engine_branches_on(self):
        self.assertEqual(ph.protocol.name(-101), "reply.host.uri-invalid", "mod-host.json's name, not a retyped one")
        for code, name in ((-2, "reply.host.instance-already-exists"), (-529, "reply.plugin-hostd.descriptor-absent"),
                           (-902, "reply.host.invalid-operation")):
            self.assertEqual(ph.protocol.name(code), name)
        self.assertEqual(ph.CHAIN_FALLBACK_CODES, (-501, -519, -520, -521))
        self.assertEqual((ph.DESCRIPTOR_PENDING, ph.DESCRIPTOR_NONE), (-530, (-529, -531)))

    def test_the_codes_are_the_client_s_reading_of_the_table(self):
        """Every code of the installed table has the number, the name and the English sentence the client gives."""
        import plugin_hostd_protocol
        client = plugin_hostd_protocol.Protocol()
        self.assertGreater(len(client.codes), 40, "the installed table declares its codes")
        english = {"LANG": "C", "LC_ALL": "", "LC_MESSAGES": ""}
        with mock.patch.dict(os.environ, english):
            for name, code in client.codes.items():
                self.assertEqual((ph.protocol.code(name), ph.protocol.name(code)), (code, name))
                self.assertEqual(ph.protocol.sentence(code), client.sentence(code), name)

    def test_the_engine_types_no_reply_code(self):
        with open(ph.__file__) as f:
            source = f.read()
        self.assertEqual(re.findall(r"(?<![\w.\[])-(?:[1-9]|[1-9]\d\d)\b(?![.\w\]])", source), [],
                         "a reply code in the engine's source is a retyped one")

    def test_without_the_protocol_table_there_is_no_daemon_to_trust(self):
        table = os.path.join(self.tmp, "none", "table.json")
        with self.assertLogs(level=logging.ERROR) as logs:
            empty = self.codes(table, self.declared()[1], needs=ph.protocol.needs)
        self.assertFalse(empty.loaded)
        self.assertEqual(len(logs.records), 1, "said once, when the files are read")
        self.assertIn(table, logs.output[0])
        with mock.patch.object(ph, "protocol", empty):
            with self.assertRaises(ph.plugin_hostd_down) as down:
                ph.daemon.ensure()
        self.assertIn(table, str(down.exception), "the refusal names the file")

    def test_mod_host_json_is_not_read(self):
        table, directory = self.declared()
        os.remove(os.path.join(directory, "mod-host.json"))
        p = self.codes(table, directory)
        self.assertTrue(p.loaded, "the table alone is the protocol")
        self.assertIsNone(p.failure)

    def test_a_name_the_engine_branches_on_and_the_files_do_not_declare_is_a_failure(self):
        pending = "reply.plugin-hostd.descriptor-pending"
        needs = ph.protocol.needs
        self.assertEqual(ph.protocol.judged, needs, "the engine says verify() once it has asked for every name")
        self.assertIn(pending, needs, "the engine asks the owner for the name where it uses it")
        self.assertEqual(sorted(needs), sorted(["reply.plugin-hostd." + n for n in (
            "placement-invalid", "chain-duplicate", "chain-instance-busy", "chain-mixed-format", "descriptor-absent",
            "descriptor-scan-failed", "descriptor-pending", "pin-refused")] + ["reply.host.invalid-operation",
                                                                 "reply.host.memory-allocation",
                                                                 "reply.host.instance-already-exists"]))
        declared = {n: -700 - i for i, n in enumerate(needs) if n != pending and n.startswith("reply.")}
        host = [{"name": n, "value": -800 - i} for i, n in enumerate(needs) if n.startswith("ERR_")]
        with self.assertLogs(level=logging.ERROR):
            p = self.codes(*self.declared(declared, host_errors=host), needs=needs)
        self.assertFalse(p.loaded)
        self.assertIn("do not declare " + pending, p.failure)
        with mock.patch.object(ph, "protocol", p):
            with self.assertRaises(ph.plugin_hostd_down) as down:
                ph.daemon.ensure()
        self.assertIn(pending, str(down.exception))

    def test_a_name_asked_one_at_a_time_fails_verify_naming_each_the_files_lack(self):
        """the engine's own shape: need(name) where the name is used, verify() once; the same refusal as needs=."""
        table, directory = self.declared({"reply.plugin-hostd.a": -701})
        p = self.codes(table, directory)
        self.assertEqual((p.need("reply.plugin-hostd.a"), p.need("reply.plugin-hostd.b"), p.need("reply.plugin-hostd.c")),
                         (-701, None, None))
        self.assertTrue(p.loaded, "nothing is judged until verify")
        with self.assertLogs(level=logging.ERROR) as logs:
            self.assertFalse(p.verify())
            p.verify()
        self.assertEqual(len(logs.records), 1, "said once")
        self.assertFalse(p.loaded)
        self.assertIn("do not declare reply.plugin-hostd.b, reply.plugin-hostd.c", p.failure)
        self.assertEqual(p.needs, ["reply.plugin-hostd.a", "reply.plugin-hostd.b", "reply.plugin-hostd.c"])

    def test_the_engine_writes_each_code_it_needs_only_as_the_name_asked_of_the_owner(self):
        with open(ph.__file__) as f:
            source = f.read()
        named = re.findall(r"""(protocol\.\w+\()?["']reply\.[a-z-]+\.[a-z-]+["']""", source)
        self.assertGreaterEqual(len(named), 16)
        self.assertTrue(all(n in ("protocol.need(", "protocol.code(", "protocol.find(") for n in named),
                        "a reply code named anywhere but the argument of need, code or find is a retyped one")
        for verb in ("pin_accept", "pin_clear", "pin_reload"):
            self.assertIn('command("%s"' % verb, source)

    def test_the_daemon_file_is_read_where_libplugin_hostd_protocol0_installs_it(self):
        """plugin-hostd 0.16.0 moved it: /usr/share/plugin-hostd-protocol/plugin-hostd.json, no protocol.json. The
        defaults of its configuration are read from the first place that holds it."""
        new_home, old_home = os.path.join(self.tmp, "new"), os.path.join(self.tmp, "old")
        for home, name, value in ((new_home, "plugin-hostd.json", 7), (old_home, "protocol.json", 8)):
            os.makedirs(home)
            with open(os.path.join(home, name), "w") as f:
                json.dump({"config": [{"key": "odd", "default": value}]}, f)
        places = ((new_home, "plugin-hostd.json"), (old_home, "protocol.json"))
        files = ph.zynthian_plugin_hostd_protocol
        with mock.patch.object(files, "PROTOCOL_DIR", None), mock.patch.object(files, "PLACES", places):
            self.assertEqual(files.config_default("odd"), 7, "the new home is read first")
            self.assertEqual(files.config_default("odd", new_home), 7,
                             "a directory given holds the daemon's file under its new name")
            os.remove(os.path.join(new_home, "plugin-hostd.json"))
            self.assertEqual(files.config_default("odd"), 8, "a plugin-hostd before 0.16.0 still has its file read")

    def test_the_engine_reads_the_files_once_at_import(self):
        with mock.patch.object(ph.zynthian_plugin_hostd_protocol, "read", side_effect=AssertionError("read again")):
            self.serve()
            self.add(self.chain(), "PH/Amp")

    def test_the_engine_reads_the_installed_files_and_they_are_there(self):
        """No copy of the protocol is kept in this tree: a machine without plugin-hostd fails here, not skips."""
        home = ph.zynthian_plugin_hostd_protocol.daemon_file()
        self.assertTrue(os.path.isfile(os.path.join(*home)), f"plugin-hostd's protocol file {home} is not installed")
        self.assertTrue(ph.protocol.loaded, ph.protocol.failure)
        for command in ("plan_get", "estimate", "pin_accept", "descriptor_get"):
            declared = [v["name"] for v in ph.zynthian_plugin_hostd_protocol.read(home[1], home[0])[0]["verbs"]]
            self.assertIn(command, declared, f"the engine sends {command}, which the installed protocol lacks")

    def test_the_words_follow_the_installed_grammar(self):
        """The reader of words is plugin-hostd's Python client, and the installed grammar is the one it was written to:
        quoted words with \\" for a quote and \\\\ for a backslash (core.abnf, escaped-char, from plugin-hostd-protocol
        0.21.3), a path percent-encoded (the section Pins and qualification). An installed grammar that says otherwise
        needs a newer client."""
        directory, _ = ph.zynthian_plugin_hostd_protocol.daemon_file()
        with open(os.path.join(directory, "plugin-hostd-protocol.abnf")) as f:
            grammar_text = f.read()
        self.assertIn("quoted", grammar_text)
        self.assertIn("escaped-char", grammar_text)
        self.assertRegex(grammar_text, r"escaped-char\s*=\s*%x5C \(DQUOTE / %x5C\)",
                         "a quote and a backslash are the escapes")
        limits = ph.zynthian_plugin_hostd_protocol.read(*reversed(ph.zynthian_plugin_hostd_protocol.daemon_file()))[0]["pin_limits"]
        path_rule = next(entry["meaning"] for entry in limits if entry["name"] == "PATH")
        self.assertIn("percent-encoded", path_rule)
        for char in plugin_hostd_protocol.EXCLUDED.strip() + "%":
            self.assertIn(char, path_rule + " ", f"{char!r} is escaped by the grammar's path rule")

    def test_ready_is_the_start_scripts_to_say(self):
        """The engine waits for nothing of its own: zynthian-sys's script returns once the declared line is out."""
        with open(ph.__file__) as f:
            source = f.read()
        self.assertNotIn("ready_line", source)
        self.assertNotIn("readiness", source)
        self.assertNotIn("Popen", source, "no daemon is started but by the script")

    def test_a_start_script_that_fails_is_down_with_its_reason(self):
        ph.daemon.start_script = START_STUB
        os.environ["START_STUB_FAIL"] = "plugin-hostd did not print 'plugin-hostd ready!' in 10 s, see the log"
        with self.assertRaises(ph.plugin_hostd_down) as down:
            ph.daemon.ensure()
        self.assertIn("did not print 'plugin-hostd ready!'", str(down.exception))
        self.assertIsNone(ph.daemon.pid)

    def test_without_the_start_script_there_is_no_daemon(self):
        with self.assertRaises(ph.plugin_hostd_down) as down:
            ph.daemon.ensure()
        self.assertIn("not-installed is not installed", str(down.exception))

    def test_a_daemon_the_script_found_running_is_not_stopped_by_the_engine(self):
        """The script prints no PID for a daemon that was already up (a service, or another UI started it)."""
        self.serve()
        stub = os.path.join(self.bin, "already-running")
        with open(stub, "w") as f:
            f.write("#!/bin/sh\necho \"plugin-hostd is already running on port $1\" >&2\n")
        os.chmod(stub, 0o755)
        ph.daemon.start_script = stub
        # nothing answers when ensure first asks; the daemon that was already up answers once the script has run
        with mock.patch.object(ph.daemon, "identify", side_effect=[False, True]):
            ph.daemon.ensure()
        self.assertIsNone(ph.daemon.pid)


class test_command(unittest.TestCase):
    """A command line is plugin-hostd's client's writing of it from the protocol table, not a string of this module."""

    def test_a_line_is_the_client_s_encoding_of_the_verb_and_its_arguments(self):
        client = plugin_hostd_protocol.Protocol()
        for verb, args in (("worker_list", ()), ("add", ("urn:x", 1000)), ("add", ("urn:x", 1000, "own")),
                           ("chain", (3, 1000, 1001)), ("param_set", (1000, "gain", 0.25)),
                           ("param_set_many", (1000, "a", 1.0, "b", 0.5)), ("patch_set", (1000, "urn:p", "/a b.wav"))):
            self.assertEqual(ph.command(verb, *args), client.encode(verb, list(args)), verb)

    def test_a_number_has_the_protocol_s_one_spelling_and_a_word_is_quoted_when_it_has_to_be(self):
        self.assertEqual(ph.command("param_set", 1000, "gain", 25.0), "param_set 1000 gain 25")
        self.assertEqual(ph.command("param_set", 1000, "gain", 0.25), "param_set 1000 gain 0.25")
        self.assertEqual(ph.command("patch_set", 1000, "urn:p", "/data/a.wav"), "patch_set 1000 urn:p /data/a.wav")
        self.assertEqual(ph.command("patch_set", 1000, "urn:p", '/a "b".wav'), 'patch_set 1000 urn:p "/a \\"b\\".wav"')

    def test_a_line_the_table_does_not_declare_is_not_written(self):
        with self.assertRaises(plugin_hostd_protocol.ProtocolError):
            ph.command("no_such_verb", 1)
        with self.assertRaises(plugin_hostd_protocol.ProtocolError):
            ph.command("remove")
        with self.assertRaises(plugin_hostd_protocol.ProtocolError):
            ph.command("remove", "not-a-number")


class test_processor(plugin_hostd_case):

    def test_the_jack_client_is_the_one_carrying_the_instance_key(self):
        """With a protocol that declares the instance key, the processor's client is the one whose key
        names its instance, whatever that client is called"""
        ac = sys.modules["zynautoconnect"]
        ac.hosted_key.return_value = "http://openmixer.org/ns/plugin-hostd#instance"
        ac.hosted_client.side_effect = lambda instance: "Amp (%d)" % instance
        self.serve()
        chain = self.chain()
        a = self.add(chain, "PH/Amp")
        self.assertEqual(a.jackname, "Amp (1000)")
        ac.hosted_client.assert_called_with(1000)

    def test_add_gives_the_jack_client_of_the_instance(self):
        fake = self.serve()
        chain = self.chain()
        a, b = self.add(chain, "PH/Amp"), self.add(chain, "PH/Amp")
        self.assertEqual((a.jackname, b.jackname), ("effect_1000", "effect_1001"))
        self.assertEqual(a.engine.get_jackname(), "effect_1000")
        self.assertEqual(chain.audio_routes["effect_1001"], ["effect_1000"], "the chain connects it like any engine")
        self.assertEqual(sorted(fake.instances), [1000, 1001])

    def test_a_parameter_goes_out_and_comes_back(self):
        fake = self.serve()
        proc = self.add(self.chain(), "PH/Amp")
        gain = proc.controllers_dict["gain"]
        self.assertEqual((gain.value_min, gain.value_max, gain.name), (-20.0, 20.0, "Gain dB"),
                         "range and unit come from param_info, not from the LV2 port")
        gain.set_value(6.0)
        self.assertEqual(fake.params[1000]["gain"], 6.0)
        fake.params[1000]["gain"] = -3.5
        proc.engine.refresh_values()
        self.assertEqual(gain.value, -3.5)
        proc.controllers_dict["bypass"].set_value(1)
        self.assertEqual(fake.bypass[1000], 1)

    def gain_named(self, unit):
        """The name of the Amp's gain when param_info answers `unit` for it (one daemon per test)."""
        with mock.patch.dict(fake_plugins["urn:test:amp"], params={"gain": (unit, "linear", -20.0, 20.0, 0.0)}):
            self.serve()
            return self.add(self.chain(), "PH/Amp").controllers_dict["gain"].name

    def test_a_unit_is_shown_as_the_symbol_omx_contract_gives_its_id(self):
        """param_info answers a unit id of omx-contract's PARAM_UNITS (its domain param); the name shows the symbol the
        installed domain gives that id."""
        self.assertEqual(self.gain_named("percent"), "Gain " + unit_symbols()["percent"])

    def test_the_unit_less_id_shows_no_unit(self):
        no_unit = next(u for u, s in unit_symbols().items() if s == "")
        self.assertEqual(self.gain_named(no_unit), "Gain", "the unit-less id is no unit to show")

    def test_an_empty_unit_is_one_quoted_empty_word(self):
        self.assertEqual(self.gain_named('""'), "Gain", "the reply's words are the grammar's, not split at spaces")

    def test_the_unit_symbols_are_the_installed_domains_never_a_copy(self):
        """A domain param whose dB carries another symbol changes the name: nothing here keeps a table of units."""
        with tempfile.TemporaryDirectory() as root:
            os.makedirs(os.path.join(root, "param"))
            planted = [dict(m, **{"x-symbol": "decibel"}) if m["const"] == "dB" else m for m in PARAM_UNITS()]
            with open(os.path.join(root, "param", "param.json"), "w") as f:
                json.dump({"components": {"schemas": {"PARAM_UNITS": {"oneOf": planted}}}}, f)
            with mock.patch.dict(os.environ, {"OMX_CONTRACT_PATH": root}):
                self.assertEqual(self.gain_named("dB"), "Gain decibel")

    def test_a_word_the_domain_does_not_declare_is_no_unit(self):
        self.assertEqual(self.gain_named("decibels"), "Gain")

    def test_presets_are_listed_and_loaded(self):
        fake = self.serve()
        proc = self.add(self.chain(), "PH/clap:/usr/lib/clap/test.clap#org.test.synth")
        presets = proc.engine.get_preset_list(proc.engine.get_bank_list()[0], proc)
        self.assertEqual([(p[0], p[2]) for p in presets], [("factory:bright", "Bright Lead"), ("factory:warm", "Warm Pad")],
                         "sorted by name")
        self.assertTrue(proc.engine.set_preset(proc, presets[1]))
        self.assertIn("preset_load 1000 factory:warm", fake.lines)
        self.assertEqual(proc.controllers_dict["1"].value, 0.25, "the values are read back after the load")

    def test_an_lv2_plugin_with_no_presets_says_so_and_logs_nothing(self):
        self.serve()
        proc = self.add(self.chain(), "PH/Amp")
        with self.assertLogs(level=logging.WARNING) as logs:
            banks = proc.engine.get_bank_list(proc)
            presets = proc.engine.get_preset_list(banks[0], proc)
            logging.warning("end")
        self.assertEqual([(p[0], p[2]) for p in presets], [("", "No presets")], "one row says so")
        self.assertEqual(len(logs.records), 1, "nothing is logged for a plugin that has no presets")
        self.assertFalse(proc.engine.set_preset(proc, presets[0]), "the row loads nothing")

    def test_a_clap_plugin_whose_worker_lists_no_presets_says_so_and_logs_once(self):
        self.serve()
        proc = self.add(self.chain(), "PH/clap:/usr/lib/clap/lsp-plugins.clap#in.lsp-plug.limiter_mono")
        with self.assertLogs(level=logging.WARNING) as logs:
            self.assertEqual(proc.engine.get_preset_list(None, proc), [["", None, ph.zynthian_engine_plugin_hostd.NO_PRESETS, ""]])
            self.assertEqual(proc.engine.get_preset_list(None, proc), [["", None, ph.zynthian_engine_plugin_hostd.NO_PRESETS, ""]])
            logging.warning("end")
        self.assertEqual(len(logs.records), 2, "NO_PRESET_LIST is logged once")
        self.assertIn("reply.plugin-hostd.no-preset-list", logs.output[0])

    def lv2_amp_presets(self, my_data):
        """The cache Zynthian keeps for the LV2 Amp: two banks of its bundle and one of the user's, saved under jalv."""
        user = f"file://{my_data}/presets/lv2/Amp.presets.lv2/"
        LV2_PRESETS["Amp"] = {
            "Bundle A": {"bank_url": None, "presets": [{"label": "Loud_Lead", "url": "urn:test:amp#loud"}]},
            "Bundle B": {"bank_url": "urn:test:amp#bank-b", "presets": [{"label": "clean", "url": "urn:test:amp#clean"}]},
            "Mine": {"bank_url": user + "Mine", "presets": [{"label": "Gig", "url": user + "Gig.ttl"}]},
        }
        self.addCleanup(LV2_PRESETS.clear)
        amp = fake_plugins["urn:test:amp"]
        self.addCleanup(amp.__setitem__, "presets", amp["presets"])
        amp["presets"] = [("urn:test:amp#loud", "Loud Lead", {"gain": 6.0}), (user + "Gig.ttl", "Gig", {"gain": -2.0})]
        return user

    def test_an_lv2_and_a_clap_plugin_show_the_same_banks_and_menu_shape(self):
        self.serve()
        with tempfile.TemporaryDirectory() as my_data:
            self.lv2_amp_presets(my_data)
            lv2 = self.add(self.chain(), "PH/Amp")
            clap = self.add(self.chain(2), "PH/clap:/usr/lib/clap/test.clap#org.test.synth")
            for proc in (lv2, clap):
                proc.engine.my_data_dir = my_data
                proc.engine.save_preset(None, "zz Saved")
            menus = {}
            for name, proc in (("lv2", lv2), ("clap", clap)):
                banks = proc.engine.get_bank_list(proc)
                rows = [proc.engine.get_preset_list(bank, proc) for bank in banks]
                menus[name] = ([b[2] for b in banks], [[(type(r[0]), r[1], r[3]) for r in bank] for bank in rows],
                               [[r[2] for r in bank] for bank in rows])
                self.assertTrue(proc.auto_save_bank, "the save screen asks for no bank")
            self.assertEqual(menus["lv2"][0], ["Factory", "User"])
            self.assertEqual(menus["lv2"][0], menus["clap"][0], "the same bank names for both formats")
            self.assertEqual([len(b) for b in menus["lv2"][1]], [2, 2])
            self.assertEqual([len(b) for b in menus["clap"][1]], [2, 1])
            self.assertEqual(menus["lv2"][1][0][0], menus["clap"][1][0][0], "a row has the same shape for both formats")
            self.assertEqual(menus["lv2"][2], [["clean", "Loud Lead"], ["Gig", "zz Saved"]],
                             "plain names, sorted by name; the bundle's banks are one Factory, jalv's and ours one User")
            self.assertEqual(menus["clap"][2], [["Bright Lead", "Warm Pad"], ["zz Saved"]], "sorted the same way")

    def test_an_lv2_preset_loads_by_its_uri_whichever_bank_it_is_in(self):
        fake = self.serve()
        with tempfile.TemporaryDirectory() as my_data:
            user = self.lv2_amp_presets(my_data)
            proc = self.add(self.chain(), "PH/Amp")
            proc.engine.my_data_dir = my_data
            factory, mine = (proc.engine.get_preset_list(b, proc) for b in proc.engine.get_bank_list(proc))
            self.assertTrue(proc.engine.set_preset(proc, factory[1]))
            self.assertIn("preset_load 1000 urn:test:amp#loud", fake.lines)
            self.assertEqual(proc.controllers_dict["gain"].value, 6.0, "the values are read back after the load")
            self.assertEqual(mine[0][0], user + "Gig.ttl")
            self.assertTrue(proc.engine.is_preset_user(mine[0]) and not proc.engine.is_preset_user(factory[0]))
            self.assertTrue(proc.engine.set_preset(proc, mine[0]))
            self.assertEqual(proc.controllers_dict["gain"].value, -2.0)
            self.assertNotIn("preset_list 1000", fake.lines, "an LV2 plugin's presets are not asked of the worker")

    def test_an_lv2_plugin_that_rewrote_its_presets_shows_the_new_ones(self):
        """zynthian_lv2 makes the presets cache again when the plugin rewrote its presets (refresh_plugin_presets_cache,
        as jalv asks it): the list is read after that, so it shows what the plugin wrote."""
        self.serve()
        proc = self.add(self.chain(), "PH/Amp")
        asked = []

        def refresh(url, name):
            asked.append((url, name))
            LV2_PRESETS["Amp"] = {"Bundle": {"bank_url": None, "presets": [{"label": "Written", "url": "urn:test:amp#written"}]}}
            return True
        self.addCleanup(LV2_PRESETS.clear)
        with mock.patch.object(_lv2, "refresh_plugin_presets_cache", refresh):
            factory = proc.engine.get_preset_list(proc.engine.get_bank_list(proc)[0], proc)
        self.assertEqual(asked[0], ("urn:test:amp", "Amp"))
        self.assertEqual([(p[0], p[2]) for p in factory], [("urn:test:amp#written", "Written")])

    def amp_with_trigger(self, low, high, default):
        """The Amp with a port "fire" of this range, declared pprops:trigger by its TTL (zynthian_lv2's is_trigger)."""
        params = dict(fake_plugins["urn:test:amp"]["params"], fire=("-", "linear", low, high, default))
        patcher = mock.patch.dict(fake_plugins["urn:test:amp"], params=params)
        patcher.start()
        self.addCleanup(patcher.stop)
        ports = list(LV2_PORTS["urn:test:amp"])
        ports.append({"symbol": "fire", "name": "Fire", "value": default, "range": {"min": low, "max": high, "default": default},
                    "is_integer": False, "is_toggled": False, "is_trigger": True})
        patcher = mock.patch.dict(LV2_PORTS, {"urn:test:amp": ports})
        patcher.start()
        self.addCleanup(patcher.stop)
        fake = self.serve()
        return fake, self.add(self.chain(), "PH/Amp")

    @staticmethod
    def fired(fake):
        """The values the engine set the trigger port to, in order."""
        return [float(line.split()[-1]) for line in fake.lines if line.startswith("param_set 1000 fire ")]

    def test_an_lv2_trigger_fires_its_value_then_rests_at_its_default(self):
        fake, proc = self.amp_with_trigger(0.0, 1.0, 0.0)
        fire = proc.controllers_dict["fire"]
        self.assertTrue(fire.is_trigger and not fire.is_toggle)
        self.assertEqual((fire.get_trigger_rest(), fire.labels), (0.0, ["trig"]), "a one-shot rests at its default")
        self.assertIsNone(fire.position_law, "a trigger follows no position law")
        fire.set_value(1.0)
        self.assertEqual(fire.value, 0.0, "the controller rests again at once")
        wait_for(lambda: self.fired(fake) == [1.0, 0.0], "the firing and its reset")
        self.assertEqual(fake.params[1000]["fire"], 0.0, "the port is back at its rest value")

    def test_an_lv2_trigger_either_side_of_its_rest_is_a_nudge(self):
        fake, proc = self.amp_with_trigger(-1.0, 1.0, 0.0)
        fire = proc.controllers_dict["fire"]
        self.assertTrue(fire.is_nudge_trigger())
        fire.nudge(-1)
        wait_for(lambda: self.fired(fake) == [-1.0, 0.0], "a step down fires the minimum, then rests")

    def test_a_path_with_spaces_goes_to_the_daemon_as_one_word(self):
        """add takes a clap: uri's path percent-encoded or quoted (phd_add_uri): two spaces are not one."""
        fake = self.serve()
        for uri, word in (("clap:/usr/lib/clap/Surge XT.clap#org.test.surge", "clap:/usr/lib/clap/Surge%20XT.clap#org.test.surge"),
                          ("clap:/usr/lib/clap/Two  Spaces.clap#org.test.two",
                           "clap:/usr/lib/clap/Two%20%20Spaces.clap#org.test.two")):
            instance = ph.daemon.add(object(), uri)
            self.assertIn(f"add {word} {instance}", fake.lines)
            self.assertEqual(fake.instances[instance], uri, "the daemon took the path whole")

    def test_a_preset_name_with_a_backslash_reaches_the_daemon_as_it_is(self):
        """The name is one quoted word as the protocol client writes it, and the daemon's grammar reads it back whole."""
        fake = self.serve()
        proc = self.add(self.chain(), "PH/clap:/usr/lib/clap/test.clap#org.test.synth")
        with tempfile.TemporaryDirectory() as my_data:
            proc.engine.my_data_dir = my_data
            path = proc.engine.save_preset(None, 'a\\b "c"')
            line = "preset_save 1000 %s %s %s" % (*os.path.split(path), plugin_hostd_protocol.quote('a\\b "c"'))
            self.assertIn(line, fake.lines)
            self.assertEqual(plugin_hostd_protocol.words(line)[-1], 'a\\b "c"', "the name comes back as it was")
            with open(path) as f:
                self.assertEqual(json.load(f)["name"], 'a\\b "c"')

    def test_a_user_preset_is_saved_through_the_worker_and_loaded_renamed_and_deleted(self):
        fake = self.serve()
        with tempfile.TemporaryDirectory() as my_data:
            proc = self.add(self.chain(), "PH/clap:/usr/lib/clap/test.clap#org.test.synth")
            engine = proc.engine
            engine.my_data_dir = my_data
            user = engine.get_bank_list(proc)[1]
            self.assertEqual([r[2] for r in engine.get_preset_list(user, proc)], [ph.zynthian_engine_plugin_hostd.NO_PRESETS])
            proc.controllers_dict["1"].set_value(0.375)
            self.assertFalse(engine.preset_exists(user, "Gig Pad"))
            path = engine.save_preset(None, "Gig Pad")
            self.assertTrue(path and path.startswith(engine.user_dir() + os.sep) and " " not in path, path)
            self.assertIn('preset_save 1000 %s %s "Gig Pad"' % os.path.split(path), fake.lines,
                          "saved by the worker: the directory, the file name and the label, the label quoted")
            self.assertTrue(engine.preset_exists(user, "Gig Pad"))
            self.assertEqual(proc.bank_info[0], "user", "the processor is in User after a save")
            presets = engine.get_preset_list(user, proc)
            self.assertEqual([(p[0], p[2]) for p in presets], [(path, "Gig Pad")])
            self.assertTrue(engine.is_preset_user(presets[0]))
            proc.controllers_dict["1"].set_value(0.9)
            self.assertTrue(engine.set_preset(proc, presets[0]))
            self.assertIn(f"preset_load 1000 {path}", fake.lines, "loaded by its path")
            self.assertEqual(proc.controllers_dict["1"].value, 0.375, "the saved value is back")
            engine.rename_preset(user, presets[0], "Gig Pad 2")
            self.assertEqual([p[2] for p in engine.get_preset_list(user, proc)], ["Gig Pad 2"])
            self.assertEqual(engine.delete_preset(user, engine.get_preset_list(user, proc)[0]), 0)
            self.assertFalse(os.path.exists(path))
            self.assertFalse(hasattr(engine, "create_user_bank"), "no bank is created: there are two")

    def test_remove_takes_the_instance_out_of_the_daemon(self):
        fake = self.serve()
        chain = self.chain()
        a, b = self.add(chain, "PH/Amp"), self.add(chain, "PH/Amp")
        self.remove(chain, a)
        self.assertEqual(sorted(fake.instances), [1001])
        self.assertIsNone(a.jackname)

    def test_a_processor_moved_to_another_chain_keeps_its_instance(self):
        fake = self.serve()
        one, two = self.chain(1), self.chain(2)
        proc = self.add(one, "PH/Amp")
        proc.controllers_dict["gain"].set_value(5.0)
        one.remove_processor(proc)
        two.insert_processor(proc)
        one.rebuild_audio_graph()
        two.rebuild_audio_graph()
        self.assertEqual(proc.jackname, "effect_1000")
        self.assertNotIn("remove 1000", fake.lines)
        self.assertEqual(fake.params[1000]["gain"], 5.0)


class test_chain(plugin_hostd_case):

    def test_insert_reorder_and_remove_declare_the_chain(self):
        fake = self.serve()
        chain = self.chain()
        a, b, c = (self.add(chain, "PH/Amp") for _ in range(3))
        self.assertIn("chain 1 1000 1001", fake.lines)
        self.assertEqual(fake.chains[1], (1000, 1001, 1002))
        sent = fake.lines.count("chain 1 1000 1001 1002")
        chain.rebuild_graph()
        self.assertEqual(fake.lines.count("chain 1 1000 1001 1002"), sent, "an unchanged chain is not sent again")
        chain.nudge_processor(c, True)  # into the slot of b, in parallel: same order
        chain.nudge_processor(c, True)  # out of it, before b
        self.assertEqual(fake.chains[1], (1000, 1002, 1001))
        self.remove(chain, b)
        self.assertEqual(fake.chains[1], (1000, 1002))
        self.assertLess(fake.lines.index("chain 1 1000 1002"), fake.lines.index("remove 1001"))
        self.remove(chain, c)
        self.assertNotIn(1, fake.chains, "a chain of one member is cleared")
        self.assertIn("chain_clear 1", fake.lines)

    def test_a_refused_chain_falls_back_to_separate_workers_and_logs_once(self):
        fake = self.serve()
        chain = self.chain()
        self.add(chain, "PH/Amp")
        self.add(chain, "PH/Amp")
        self.assertEqual(fake.chains[1], (1000, 1001))
        with self.assertLogs(level=logging.WARNING) as logs:
            self.add(chain, "PH/NoPin")
            chain.rebuild_graph()
            self.add(chain, "PH/Amp")
            logging.warning("end")
        refused = [r for r in logs.output if "separate workers" in r]
        self.assertEqual(len(refused), 1)
        self.assertIn("reply.plugin-hostd.placement-invalid", refused[0])
        self.assertNotIn(1, fake.chains, "the chain it had is cleared, each member back in a worker of its own")
        self.assertEqual(fake.lines.count("chain 1 1000 1001 1002"), 1, "refused members are not sent again")

    def test_each_fallback_code_falls_back_and_another_refusal_does_not(self):
        fake = self.serve()
        chain = self.chain()
        self.add(chain, "PH/Amp")
        for code in (-501, -519, -520, -521, -518):
            ph.daemon.chain_refused.clear()
            ph.daemon.chains[1] = (1000, 9999)
            fake.chains[1] = (1000,)
            fake.verb_chain = lambda *args, code=code: f"resp {code}"
            self.add(chain, "PH/Amp") if code == -501 else chain.rebuild_graph()
            fell_back = code in ph.CHAIN_FALLBACK_CODES
            self.assertEqual(1 not in fake.chains, fell_back, f"code {code}")
            self.assertEqual(1 in ph.daemon.chain_refused, fell_back, f"code {code}")


class test_chain_jack_names(plugin_hostd_case):
    """The members of a CLAP chain are one jack client; the processors name the client the daemon says."""

    CLAP = "PH/clap:/usr/lib/clap/lsp-plugins.clap#in.lsp-plug.limiter_mono"

    def test_the_daemons_replies_name_the_chains_client(self):
        # The replies of the issue: three CLAP members added, chain 1 0 1 2, read back
        fake = self.serve()
        fake.verb_chain_get = lambda chain: "resp 0 w4 0,1,2 0,1,2"
        fake.verb_worker_list = lambda: "resp 1 w4:111797:clap:up:1:qualified:chain:1:0,1,2"
        ph.daemon.call("worker_list")
        ph.daemon.engines = {i: types.SimpleNamespace(jackname=f"effect_{i}") for i in (0, 1, 2)}
        self.addCleanup(ph.daemon.engines.clear)
        self.assertEqual(ph.chain_clients(1), {0: "effect_0", 1: "effect_0", 2: "effect_0"})

    def test_a_chain_of_clap_members_is_one_client_named_for_its_head(self):
        fake = self.serve()
        chain = self.chain()
        procs = [self.add(chain, self.CLAP) for _ in range(3)]
        self.assertEqual(fake.chains[1], (1000, 1001, 1002))
        self.assertEqual([p.jackname for p in procs], ["effect_1000"] * 3)
        self.assertEqual([p.engine.jackname for p in procs], ["effect_1000", "effect_1001", "effect_1002"],
                         "each engine still names its own instance")
        # Every connect is made on ports of the one client that exists: nothing is routed to or from
        # effect_1001 or effect_1002, and the client is not routed to itself
        clients = {name for dst, src in chain.audio_routes.items() for name in [dst] + src}
        self.assertNotIn("effect_1001", clients)
        self.assertNotIn("effect_1002", clients)
        self.assertEqual(chain.audio_routes["effect_1000"], [], "the head is fed by the chain's input")
        for out in chain.get_audio_out():
            self.assertEqual(chain.audio_routes[out], ["effect_1000"], "the chain's output is the client's")

    def test_a_mixed_lv2_and_clap_chain_is_one_client_named_for_its_head(self):
        fake = self.serve()
        chain = self.chain()
        a, b = self.add(chain, "PH/Amp"), self.add(chain, self.CLAP)
        self.assertEqual(fake.chains[1], (1000, 1001))
        self.assertIn(":lv2-clap:up:1:qualified:chain:1:1000,1001", fake.verb_worker_list())
        self.assertEqual((a.jackname, b.jackname), ("effect_1000", "effect_1000"))
        self.assertNotIn("effect_1001", {name for dst, src in chain.audio_routes.items() for name in [dst] + src})
        for out in chain.get_audio_out():
            self.assertEqual(chain.audio_routes[out], ["effect_1000"])

    def test_a_chain_of_lv2_members_keeps_a_client_per_member(self):
        self.serve()
        chain = self.chain()
        a, b = self.add(chain, "PH/Amp"), self.add(chain, "PH/Amp")
        self.assertEqual((a.jackname, b.jackname), ("effect_1000", "effect_1001"))

    def test_a_member_the_worker_does_not_run_keeps_its_own_client(self):
        fake = self.serve()
        chain_get = fake.verb_chain_get
        # 1001 is quarantined: declared, not running
        fake.verb_chain_get = lambda c: re.sub(r"(\S+) (\S+) (\S+)$", r"\1 \2 1000,1002", chain_get(c))
        chain = self.chain()
        procs = [self.add(chain, self.CLAP) for _ in range(3)]
        self.assertEqual([p.jackname for p in procs], ["effect_1000", "effect_1001", "effect_1000"])

    def test_a_member_taken_out_goes_back_to_its_own_client_and_the_head_moves(self):
        self.serve()
        chain = self.chain()
        a, b, c = (self.add(chain, self.CLAP) for _ in range(3))
        self.remove(chain, a)
        self.assertEqual((b.jackname, c.jackname), ("effect_1001", "effect_1001"), "the head is now 1001")
        self.remove(chain, c)
        self.assertEqual(b.jackname, "effect_1001")
        self.assertNotIn(1, ph.daemon.clients)

    def test_a_refused_chain_gives_every_member_its_own_client(self):
        self.serve()
        chain = self.chain()
        a, b = self.add(chain, self.CLAP), self.add(chain, self.CLAP)
        self.assertEqual((a.jackname, b.jackname), ("effect_1000", "effect_1000"))
        c = self.add(chain, "PH/NoPin")  # -501: the daemon will not run the three together
        self.assertEqual([p.jackname for p in (a, b, c)], ["effect_1000", "effect_1001", "effect_1002"])

    def test_a_restored_daemon_names_the_clients_again(self):
        fake = self.serve()
        chain = self.chain()
        procs = [self.add(chain, self.CLAP) for _ in range(2)]
        ph.daemon.client.close()
        fake.stop()
        fake2 = self.serve()
        ph.daemon.call("worker_list")
        self.assertEqual(fake2.chains[1], (1000, 1001))
        self.assertEqual([p.jackname for p in procs], ["effect_1000", "effect_1000"])


class test_plan(plugin_hostd_case):
    """sync_chain hands the chain to the daemon's planner and takes its segments."""

    CLAP = "PH/clap:/usr/lib/clap/lsp-plugins.clap#in.lsp-plug.limiter_mono"
    CLAP_URI = "clap:/usr/lib/clap/lsp-plugins.clap#in.lsp-plug.limiter_mono"
    ISOLATED = {"urn:test:amp": "isolated"}  # the Amp is a plugin the pin says to isolate

    def five(self, fake, order=("clap", "clap", "amp", "clap", "clap")):
        chain = self.chain()
        return chain, [self.add(chain, self.CLAP if kind == "clap" else "PH/Amp") for kind in order]

    def test_the_segments_are_the_daemons_and_a_lone_member_stays_its_own_client(self):
        # plan 1 1000 1001 1002 1003 1004 answered resp 0 1000,1001;1002;1003,1004
        fake = self.serve(planner=True, grouping=True, verdicts=self.ISOLATED)
        chain, procs = self.five(fake)
        self.assertEqual(fake.lines.count("plan 1 1000 1001 1002 1003 1004"), 1)
        self.assertEqual(fake.plans[1][0], [[1000, 1001], [1002], [1003, 1004]])
        self.assertNotIn("chain 1 1000 1001 1002 1003 1004", fake.lines, "the chain verb is not sent over a plan")
        self.assertEqual([p.jackname for p in procs],
                         ["effect_1000", "effect_1000", "effect_1002", "effect_1003", "effect_1003"])
        self.assertEqual([p.engine.jackname for p in procs], [f"effect_{i}" for i in range(1000, 1005)],
                         "each engine still names its own instance")
        clients = {name for dst, src in chain.audio_routes.items() for name in [dst] + src}
        self.assertEqual(clients & {f"effect_{i}" for i in (1001, 1004)}, set(), "no connect to a client that is not there")
        workers = fake.verb_worker_list()
        self.assertIn(":clap:up:1:qualified:chain:1.0:1000,1001", workers)
        self.assertIn(":clap:up:1:qualified:chain:1.2:1003,1004", workers)
        self.assertNotIn("chain:1.1:", workers, "a lone segment has no worker of its own to name")

    def test_a_segment_worker_of_the_lv2_row_keeps_a_client_per_member(self):
        fake = self.serve(planner=True, grouping=True)
        chain = self.chain()
        a, b = self.add(chain, "PH/Amp"), self.add(chain, "PH/Amp")
        self.assertIn(":lv2:up:1:qualified:chain:1.0:1000,1001", fake.verb_worker_list())
        self.assertEqual((a.jackname, b.jackname), ("effect_1000", "effect_1001"))

    def test_the_reason_of_every_member_left_alone_is_what_plan_get_says(self):
        fake = self.serve(planner=True, grouping=True, verdicts=self.ISOLATED)
        chain, procs = self.five(fake, ("clap", "amp", "clap", "clap", "amp"))
        self.assertEqual(fake.verb_plan_get(1), "resp 0 1000;1001;1002,1003;1004 1000:no-neighbour,1001:verdict-isolated,"
                                                "1004:verdict-isolated -;-;-,-;-")
        self.assertEqual([p.engine.grouping_reason() for p in procs],
                         ["no-neighbour", "verdict-isolated", None, None, "verdict-isolated"])
        self.assertEqual([p.engine.grouping_text() for p in procs],
                         [grouping.text("no-neighbour"),
                          grouping.text("verdict-isolated"), None, None,
                          grouping.text("verdict-isolated")])

    def test_a_member_leaving_replans_and_the_reasons_follow(self):
        fake = self.serve(planner=True, grouping=True, verdicts=self.ISOLATED)
        chain, procs = self.five(fake)
        self.remove(chain, procs[2])  # the isolated one
        self.assertEqual(fake.plans[1][0], [[1000, 1001, 1003, 1004]])
        self.assertEqual([p.jackname for p in procs if p is not procs[2]], ["effect_1000"] * 4)
        self.assertIsNone(ph.daemon.reasons.get(1002), "the reason of a removed instance is forgotten")
        self.assertEqual(ph.daemon.reasons, {})
        self.remove(chain, procs[1])
        self.remove(chain, procs[0])
        self.remove(chain, procs[3])
        self.assertNotIn(1, fake.plans, "a chain left with one member is cleared")
        self.assertIn("plan_clear 1", fake.lines)
        self.assertEqual(procs[4].jackname, "effect_1004")

    def test_an_unchanged_chain_is_not_planned_again(self):
        fake = self.serve(planner=True, grouping=True)
        chain, procs = self.five(fake, ("clap",) * 3)
        sent = fake.lines.count("plan 1 1000 1001 1002")
        chain.rebuild_graph()
        self.assertEqual(fake.lines.count("plan 1 1000 1001 1002"), sent)
        self.assertEqual(sent, 1)

    def test_a_member_the_worker_does_not_run_keeps_its_own_client(self):
        fake = self.serve(planner=True, grouping=True)
        worker_list = fake.verb_worker_list
        # 1001 is quarantined: it has a worker of its own and the segment's worker no longer runs it
        fake.verb_worker_list = lambda: worker_list().replace("1000,1001,1002", "1000,1002") \
            .replace("resp 1", "resp 2") + " w1:1:clap:up:1:qualified:own:1001"
        chain, procs = self.five(fake, ("clap",) * 3)
        self.assertEqual([p.jackname for p in procs], ["effect_1000", "effect_1001", "effect_1000"])

    def test_a_member_the_daemon_lists_in_the_segment_and_in_a_worker_of_its_own_keeps_its_own_client(self):
        fake = self.serve(planner=True, grouping=True)
        worker_list = fake.verb_worker_list
        fake.verb_worker_list = lambda: worker_list().replace("resp 1", "resp 2") + " w1:1:clap:up:1:qualified:own:1001"
        chain, procs = self.five(fake, ("clap",) * 3)
        self.assertEqual([p.jackname for p in procs], ["effect_1000", "effect_1001", "effect_1000"])

    def test_a_daemon_that_does_not_know_plan_gets_the_whole_chain_and_one_log_line(self):
        fake = self.serve(planner=False)
        with self.assertLogs(level=logging.WARNING) as logs:
            chain, procs = self.five(fake, ("clap",) * 3)
            chain.rebuild_graph()
            logging.warning("end")
        said = [r for r in logs.output if "does not answer plan" in r]
        self.assertEqual(len(said), 1, "the fallback is told once, not at every rebuild")
        self.assertEqual(fake.chains[1], (1000, 1001, 1002))
        self.assertEqual([p.jackname for p in procs], ["effect_1000"] * 3)
        self.assertEqual(fake.lines.count("plan 1 1000 1001"), 1, "the plan is asked once of such a daemon")
        self.assertEqual(ph.daemon.reasons, {})
        self.assertFalse(ph.daemon.plan_verbs)

    def test_a_refusal_of_chain_still_falls_back_with_the_old_daemon(self):
        fake = self.serve(planner=False)
        chain = self.chain()
        self.add(chain, "PH/Amp")
        self.add(chain, "PH/Amp")
        self.add(chain, "PH/NoPin")
        self.assertNotIn(1, fake.chains)
        self.assertIn(1, ph.daemon.chain_refused)

    @unittest.skipUnless(GROUPING_CAN_BE_OFF, NO_GROUPING_OFF)
    def test_with_grouping_off_nothing_runs_together(self):
        # the setting is the daemon's answer, and going around it with chain would group what it says not to
        fake = self.serve(planner=True, grouping=False, verdicts=self.ISOLATED)
        chain, procs = self.five(fake, ("clap",) * 3)
        self.assertNotIn(1, fake.chains)
        self.assertFalse([l for l in fake.lines if l.startswith("chain ")], "no chain line goes around the setting")
        self.assertEqual(fake.lines.count("plan 1 1000 1001"), 1)
        self.assertEqual(fake.lines.count("plan_clear 1"), 1, "the answered plan is not left kept")
        self.assertEqual(fake.lines.count("plan_get 1"), 1)
        self.assertEqual([p.jackname for p in procs], ["effect_1000", "effect_1001", "effect_1002"])
        self.assertEqual(ph.daemon.reasons, {}, "nothing is said of plugins that run alone by the setting")
        self.assertIs(ph.daemon.grouping, False)
        sent = len(fake.lines)
        self.add(chain, "PH/Amp")
        self.assertEqual([l for l in fake.lines[sent:] if l.startswith(("plan", "chain "))], [],
                         "once grouping is known to be off nothing is asked again")

    def test_a_refused_plan_leaves_every_member_alone_with_the_refusal_as_the_reason(self):
        fake = self.serve(planner=True, grouping=True)
        fake.verb_plan = lambda *args: "resp -501"
        with self.assertLogs(level=logging.WARNING) as logs:
            chain, procs = self.five(fake, ("clap",) * 3)
            logging.warning("end")
        self.assertEqual([p.jackname for p in procs], ["effect_1000", "effect_1001", "effect_1002"])
        self.assertEqual([p.engine.grouping_reason() for p in procs], ["plan-refused:-501"] * 3)
        self.assertEqual(procs[0].engine.grouping_text(), "Not grouped: the daemon refused the plan (reply.plugin-hostd.placement-invalid)")
        self.assertEqual(len([r for r in logs.output if "every member runs alone" in r]), 2, "one per change of members")

    def test_a_malformed_reply_is_logged_and_leaves_the_members_as_they_were(self):
        fake = self.serve(planner=True, grouping=True)
        fake.verb_plan = lambda *args: "resp 0 x;y"
        with self.assertLogs(level=logging.ERROR):
            chain, procs = self.five(fake, ("clap",) * 2)
        self.assertEqual([p.jackname for p in procs], ["effect_1000", "effect_1001"])

    def test_a_restored_daemon_is_planned_again(self):
        fake = self.serve(planner=True, grouping=True, verdicts=self.ISOLATED)
        chain, procs = self.five(fake)
        ph.daemon.client.close()
        fake.stop()
        fake2 = self.serve(planner=True, grouping=True, verdicts=self.ISOLATED)
        ph.daemon.call("worker_list")
        self.assertEqual(fake2.plans[1][0], [[1000, 1001], [1002], [1003, 1004]])
        self.assertEqual([p.jackname for p in procs],
                         ["effect_1000", "effect_1000", "effect_1002", "effect_1003", "effect_1003"])
        self.assertEqual(procs[2].engine.grouping_reason(), "verdict-isolated")


class test_grouping_texts(unittest.TestCase):

    def test_every_word_the_daemon_declares_has_a_text(self):
        declared = grouping.declared_words()
        self.assertIsNotNone(declared, "plugin-hostd's domain plugin-hostd/grouping is installed")
        self.assertFalse(hasattr(grouping, "TEXTS"), "no text is typed here")
        for word in declared - {grouping.GroupingReason.PLAN_REFUSED}:
            self.assertEqual(grouping.text(word), grouping.declared()[word])
            self.assertFalse(grouping.text(word).startswith("Not grouped: " + word), word)

    def test_the_text_of_a_refusal_names_the_code_by_the_daemons_name(self):
        self.assertEqual(grouping.text("plan-refused:-518", ph.protocol.name),
                         "Not grouped: the daemon refused the plan (reply.plugin-hostd.chain-unknown-instance)")
        self.assertEqual(grouping.text("plan-refused:-1234", ph.protocol.name),
                         "Not grouped: the daemon refused the plan (ERR_1234)")
        self.assertEqual(grouping.text("plan-refused:x"), "Not grouped: the daemon refused the plan (x)")

    def test_a_word_it_has_no_text_for_reads_as_the_word(self):
        self.assertEqual(grouping.text("brand-new"), "Not grouped: brand-new")

    def test_an_unreadable_declaration_is_none(self):
        self.assertIsNone(grouping.declared_words("/nonexistent"))


class test_plugin_ports_beyond_main(plugin_hostd_case):
    """A note input that reads MPE takes the chain's MPE switch: read off what plugin-hostd declares, never off the
    plugin's name."""

    def descriptor(self, ports):
        path = os.path.join(self.tmp, "ports.descriptor.json")
        with open(path, "w") as f:
            json.dump({"plugin": {"id": "urn:test:big"}, "controls": [], "ports": ports}, f)
        return path

    def test_mpe_is_read_off_the_note_input_dialects(self):
        mpe = [{"id": "notes", "kind": "note", "direction": "in", "dialects": ["clap", "midi", "midiMpe"]}]
        self.serve(descriptors={"urn:test:big": self.descriptor(mpe)})
        self.assertTrue(self.add(self.chain(), "PH/Big").engine.declares_mpe())

    def test_no_mpe_dialect_or_an_mpe_output_is_no_mpe(self):
        plain = [{"id": "notes", "kind": "note", "direction": "in", "dialects": ["clap", "midi"]},
                 {"id": "arp", "kind": "note", "direction": "out", "dialects": ["midiMpe"]}]
        self.serve(descriptors={"urn:test:big": self.descriptor(plain)})
        self.assertFalse(self.add(self.chain(), "PH/Big").engine.declares_mpe())


class test_plugin_window(plugin_hostd_case):

    def test_the_window_is_shown_and_hidden_by_instance(self):
        fake = self.serve()
        for uri in ("PH/Amp", "PH/clap:/usr/lib/clap/test.clap#org.test.synth"):
            engine = self.add(self.chain(), uri).engine
            self.assertTrue(engine.has_window())
            self.assertFalse(engine.window_shown())
            self.assertIsNone(engine.toggle_window())
            self.assertIn(engine.instance, fake.windows)
            self.assertTrue(engine.window_shown())
            self.assertIsNone(engine.toggle_window())
            self.assertNotIn(engine.instance, fake.windows)
            self.assertIn(f"hide_external_ui {engine.instance}", fake.lines)

    def test_a_descriptor_that_says_no_window_offers_none(self):
        path = os.path.join(self.tmp, "nogui.descriptor.json")
        with open(path, "w") as f:
            json.dump({"plugin": {"id": "urn:test:big", "gui": False}, "controls": []}, f)
        self.serve(descriptors={"urn:test:big": path})
        self.assertFalse(self.add(self.chain(), "PH/Big").engine.has_window())

    def test_a_refusal_is_returned_and_the_window_stays_closed(self):
        self.serve()
        engine = self.add(self.chain(), "PH/Amp").engine
        engine.instance = 4242
        self.assertTrue(engine.toggle_window())
        self.assertFalse(engine.window_shown())


class test_pages(plugin_hostd_case):

    def big(self):
        return self.serve(descriptors={"urn:test:big": os.path.join(FIXTURES, "big.descriptor.json")})

    def recorded(self, name, width):
        """What the real omx-panel printed for the descriptor: [(page name, [symbol or None])] as the engine names them."""
        with open(os.path.join(FIXTURES, f"{name}.pages{width}.json")) as f:
            return [(p.get("pageName") or p["sectionName"], [None if i is None else str(i) for i in p["ids"]]) for p in json.load(f)]

    def screens(self, proc):
        return [(n, k) for n, k in proc.engine._ctrl_screens]

    def test_the_screens_are_omx_panels_pages_of_four_as_they_come(self):
        runs = os.path.join(self.tmp, "omx-panel.log")
        os.environ["OMX_PANEL_STUB_LOG"] = runs
        self.big()
        proc = self.add(self.chain(), "PH/Big")
        want = self.recorded("big", 4)
        # the meters `gr` and `out` are read-only: their slots stay, blank
        self.assertEqual(self.screens(proc), [("Easy", ["p0", "p1", "p2", "p3"]), ("Main", ["p4", "p5", "p6", "p7"]),
                                              ("Main 2/2", ["p8", "p9", None, None])])
        self.assertEqual([n for n, _ in self.screens(proc)], [n for n, _ in want])
        self.assertTrue(all(len(k) == 4 for _, k in self.screens(proc)), "every screen is exactly four slots")
        self.assertEqual([z.symbol if z else None for z in proc.get_ctrl_screen("Main 2/2")], ["p8", "p9", None, None])
        p0 = proc.controllers_dict["p0"]
        self.assertEqual((p0.name, p0.value_min, p0.value_max, p0.group_name), ("Freq 0 Hz", 0, 100, "Easy"))
        self.assertNotIn("gr", proc.controllers_dict, "a meter is not a control")
        with open(runs) as f:
            first = f.read().splitlines()
        self.assertEqual(first[0].split()[0], "describe")
        self.assertEqual(first[0].split()[-3:], ["--pages", "--per-page", "4"])
        self.add(self.chain(2), "PH/Big")
        with open(runs) as f:
            self.assertEqual(len(f.readlines()), len(first), "the cut is cached per descriptor")
        os.utime(os.path.join(FIXTURES, "big.descriptor.json"))
        self.add(self.chain(3), "PH/Big")
        with open(runs) as f:
            self.assertEqual(len(f.readlines()), 2 * len(first), "a changed descriptor is cut again")

    def eq(self, width=None):
        self.serve(descriptors={"urn:test:big": os.path.join(FIXTURES, "eq.descriptor.json")})
        return self.add(self.chain(), "PH/Big")

    def test_the_same_controls_in_the_same_order_as_omx_panels_own_cut(self):
        proc = self.eq()
        want = self.recorded("eq", 4)
        got = [(n, [s[0] if s else None for s in rows]) for n, rows in proc.engine.pages()]
        self.assertEqual(got, want, "the engine adds, reorders and drops nothing")
        self.assertEqual([k for _, k in self.screens(proc)], [k for _, k in want])
        # Easy first, and a group keeps its slots at four: Band 1's gain and frequency sit on the Easy page, and its own
        # page (named "<section>: <group>") holds the rest in the band's places, the two on Easy left blank
        self.assertEqual(got[0], ("Easy", ["master", "gain1", "freq1", None]))
        self.assertEqual(got[1], ("Band: Band 1", [None, None, "q1", "width1"]))

    def test_the_surface_names_its_width_and_the_cut_follows(self):
        proc = self.eq()
        self.assertEqual([(n, [s[0] if s else None for s in rows]) for n, rows in proc.engine.pages(8)], self.recorded("eq", 8))
        self.assertEqual(self.screens(proc)[0][0], "Easy")
        self.assertEqual({len(k) for _, k in self.screens(proc)}, {ph.SURFACE_WIDTH})

    def test_a_hidden_control_keeps_its_slot_blank(self):
        base = os.path.join(self.tmp, "hid")
        shutil.copy(os.path.join(FIXTURES, "eq.descriptor.json"), base + ".descriptor.json")
        for kind in ("describe", "pages4", "pages8"):
            shutil.copy(os.path.join(FIXTURES, f"eq.{kind}.json"), f"{base}.{kind}.json")
        with open(base + ".pages4.json") as f:
            pages = json.load(f)
        band2 = next(p for p in pages if p["pageName"] == "Band: Band 2")
        band2["ids"][1] = None  # omx-panel's cut with the band's gain hidden by a governing control
        with open(base + ".pages4.json", "w") as f:
            json.dump(pages, f)
        self.serve(descriptors={"urn:test:big": base + ".descriptor.json"})
        proc = self.add(self.chain(), "PH/Big")
        self.assertEqual(dict(self.screens(proc))["Band: Band 2"], ["freq2", None, "q2", "width2"],
                         "the others keep their slots")
        self.assertEqual([z.symbol if z else None for z in proc.get_ctrl_screen("Band: Band 2")],
                         ["freq2", None, "q2", "width2"])

    REMOTE = "clap:/usr/lib/clap/test.clap#org.test.remote"

    def remote(self, pages=True):
        scan = clap_scan(("/usr/lib/clap/test.clap", clap_plugin("org.test.remote", "Remote",
                                                                 ("instrument", "synthesizer", "stereo"))))
        cat.add_catalogue(self.info, clap=cat.scanned_plugins(scan), binary=FAKE)
        descriptor = {"origin": "scanned", "plugin": {"id": "org.test.remote", "format": "clap"}, "controls": [
            {"id": i, "name": f"P{i}", "kind": "travel", "travel": {"min": 0, "max": 1, "default": 0.5}}
            for i in range(1, 13)]}
        path = os.path.join(self.tmp, "remote.descriptor.json")
        with open(path, "w") as f:
            json.dump(descriptor, f)
        fake = self.serve(descriptors={self.REMOTE: path})
        if not pages:
            fake_plugins[self.REMOTE]["remote"], saved = [], fake_plugins[self.REMOTE]["remote"]
            self.addCleanup(fake_plugins[self.REMOTE].__setitem__, "remote", saved)
        return fake

    def test_the_plugins_remote_pages_are_handed_to_omx_panel_and_come_back_as_given(self):
        runs = os.path.join(self.tmp, "omx-panel.log")
        os.environ["OMX_PANEL_STUB_LOG"] = runs
        self.remote()
        proc = self.add(self.chain(), "PH/" + self.REMOTE)
        with open(runs) as f:
            self.assertIn("--remote", f.read())
        self.assertEqual(self.screens(proc), [("Macros", ["3", "1", None, "2"]), ("Mixer", ["12", "1", None, None])],
                         "as declared: a control may sit on two pages, a slot of none is blank, nothing is merged here")
        self.assertEqual([z.symbol if z else None for z in proc.get_ctrl_screen("Mixer")], ["12", "1", None, None])

    def test_a_plugin_without_remote_pages_is_cut_from_its_description(self):
        runs = os.path.join(self.tmp, "omx-panel.log")
        os.environ["OMX_PANEL_STUB_LOG"] = runs
        self.remote(pages=False)
        proc = self.add(self.chain(), "PH/" + self.REMOTE)
        with open(runs) as f:
            self.assertNotIn("--remote", f.read())
        self.assertEqual([len(k) for _, k in self.screens(proc)], [4, 4, 4])

    def test_a_clap_parameter_is_addressed_by_its_number_not_by_the_layouts_name(self):
        # omx-panel names a CLAP parameter p<number> in its layout; plugin-hostd knows it by the number alone
        uri = "clap:/usr/lib/clap/test.clap#org.test.synth"
        fake = self.serve(descriptors={uri: os.path.join(FIXTURES, "synth.descriptor.json")})
        proc = self.add(self.chain(), "PH/" + uri)
        self.assertEqual([z.symbol if z else None for z in proc.get_ctrl_screen("Easy")], ["1", "2", None, None])
        proc.controllers_dict["2"].set_value(3)
        self.assertEqual(fake.params[1000]["2"], 3.0, "the value reaches the plugin")

    def test_without_omx_panel_there_are_no_pages_and_it_is_said_once(self):
        os.unlink(os.path.join(self.bin, "omx-panel"))
        self.big()
        with self.assertLogs(level=logging.WARNING) as logs:
            proc = self.add(self.chain(), "PH/Big")
            self.add(self.chain(2), "PH/Big")
            logging.warning("end")
        self.assertEqual(proc.engine._ctrl_screens, [], "no cut of the engine's own stands in")
        self.assertEqual(len([r for r in logs.output if "omx-panel is not installed" in r]), 1)

    SYNTH = "PH/clap:/usr/lib/clap/test.clap#org.test.synth"
    SYNTH_URI = "clap:/usr/lib/clap/test.clap#org.test.synth"

    def probe_stub(self, fail=False):
        os.symlink(os.path.join(FIXTURES, "plugin-hostd-probe"), os.path.join(self.bin, "plugin-hostd-probe"))
        log = os.path.join(self.tmp, "probe.log")
        os.environ["PROBE_STUB_LOG"] = log
        os.environ["PROBE_STUB_DESCRIPTOR"] = os.path.join(FIXTURES, "synth.descriptor.json")
        if fail:
            os.environ["PROBE_STUB_FAIL"] = "1"
        return log

    def test_without_a_descriptor_there_are_no_pages_the_catalogue_does_not_stand_in(self):
        self.serve(descriptors={})
        proc = self.add(self.chain(), self.SYNTH)
        self.assertEqual(proc.engine._ctrl_screens, [], "no cut of the engine's own from the scan's parameters")
        self.assertNotIn("1", proc.controllers_dict)

    def test_a_stepped_parameter_comes_from_the_daemons_descriptor(self):
        self.serve(descriptors={self.SYNTH_URI: os.path.join(FIXTURES, "synth.descriptor.json")})
        proc = self.add(self.chain(), self.SYNTH)
        wave = proc.controllers_dict["2"]
        self.assertEqual((wave.name, wave.is_integer, wave.value_max), ("Wave", True, 3))
        self.assertFalse(proc.controllers_dict["1"].is_integer)

    def test_a_stepped_parameter_comes_from_param_info_when_the_daemon_answers_it(self):
        plugins = {**fake_plugins, self.SYNTH_URI: {**fake_plugins[self.SYNTH_URI], "info": True}}
        with mock.patch.dict(fake_plugins, plugins):
            self.serve()
            proc = self.add(self.chain(), self.SYNTH)
        self.assertTrue(proc.controllers_dict["2"].is_integer)

    def probed(self, descriptors):
        log = self.probe_stub()
        self.serve(descriptors=descriptors)
        proc = self.add(self.chain(), self.SYNTH)
        with open(log) as f:
            self.assertEqual(f.read().split(), ["describe", self.SYNTH_URI])
        self.assertEqual((proc.controllers_dict["2"].name, proc.controllers_dict["2"].is_integer), ("Wave", True))

    def test_the_probe_describes_a_plugin_the_daemon_has_no_descriptor_for(self):
        self.probed({})  # -529

    def test_the_probe_describes_a_plugin_whose_scan_failed(self):
        self.probed({self.SYNTH_URI: None})  # -531

    def test_the_probe_runs_once_per_plugin(self):
        log = self.probe_stub()
        self.serve(descriptors={})
        self.add(self.chain(), self.SYNTH)
        self.add(self.chain(2), self.SYNTH)
        with open(log) as f:
            self.assertEqual(len(f.readlines()), 1)

    def test_a_probe_that_refuses_leaves_no_pages_and_says_so_once(self):
        self.probe_stub(fail=True)
        self.serve(descriptors={})
        with self.assertLogs(level=logging.WARNING) as logs:
            proc = self.add(self.chain(), self.SYNTH)
            self.add(self.chain(2), self.SYNTH)
        self.assertEqual(proc.engine._ctrl_screens, [])
        self.assertEqual(len([r for r in logs.output if "the probe made none" in r]), 1)

    def test_a_pending_scan_is_waited_for_not_probed(self):
        log = self.probe_stub()
        fake = self.serve(descriptors={self.SYNTH_URI: os.path.join(FIXTURES, "synth.descriptor.json")})
        answers = iter(["resp -530", "resp -530"])
        real = fake.verb_descriptor_get
        fake.verb_descriptor_get = lambda uri: next(answers, None) or real(uri)
        proc = self.add(self.chain(), self.SYNTH)
        self.assertTrue(proc.controllers_dict["2"].is_integer)
        self.assertFalse(os.path.exists(log), "-530 is ask again, not a missing descriptor")


class test_easy(plugin_hostd_case):
    # The Easy page, whose rule is omx-panel's: here, only that the engine reaches it

    def easy_plugin(self, easy=("p3", "p1")):
        with open(os.path.join(FIXTURES, "big.descriptor.json")) as f:
            descriptor = json.load(f)
        if easy:
            descriptor["easy"] = list(easy)
        path = os.path.join(self.tmp, "easy.descriptor.json")
        with open(path, "w") as f:
            json.dump(descriptor, f)
        fake = self.serve(descriptors={"urn:test:big": path})
        return fake, self.add(self.chain(), "PH/Big")

    def test_the_first_controller_page_is_easy_and_no_control_repeats(self):
        fake, proc = self.easy_plugin()
        pages = proc.engine.pages()
        self.assertEqual((pages[0][0], [r[0] if r else None for r in pages[0][1]]), ("Easy", ["p3", "p1", None, None]))
        symbols = [r[0] for _, rows in pages for r in rows if r]
        self.assertEqual(len(symbols), len(set(symbols)))
        self.assertEqual(proc.engine._ctrl_screens[0][1], ["p3", "p1", None, None], "the first screen is the Easy page")

    def test_easy_comes_before_the_plugins_remote_pages(self):
        fake, proc = self.easy_plugin()
        proc.engine.remote_ids = lambda dcontrols: [{"name": "Macros", "ids": ["p3", "p5"]}]
        proc.engine.pages_cache = None
        ph.layout_cache.clear()
        ph.drawn_cache.clear()
        ph.description_cache.clear()
        self.assertEqual([(n, [r[0] if r else None for r in rows]) for n, rows in proc.engine.pages()][:2],
                         [("Easy", ["p3", "p1", None, None]), ("Macros", ["p3", "p5", None, None])],
                         "a declared page is not edited: the Easy control may sit on it too")


class test_compare(plugin_hostd_case):
    # Compare A/B/C/D and undo, whose module is omx-panel's: here, only that the engine reaches it

    easy_plugin = test_easy.easy_plugin

    def values(self, fake):
        return fake.params[1000]

    def test_compare_goes_to_a_slot_and_back_with_one_param_set_per_control_that_differs(self):
        fake, proc = self.easy_plugin()
        engine = proc.engine
        proc.controllers_dict["p1"].set_value(25.0)
        self.assertIsNone(engine.compare_step(("switch", "B")), "an empty slot takes a copy")
        self.assertEqual(self.values(fake)["p1"], 25.0, "and nothing moves")
        proc.controllers_dict["p1"].set_value(75.0)
        sent = []
        real = engine.send_quiet
        engine.send = lambda line, timeout=5.0: sent.append(line) or real(line)
        self.assertIsNone(engine.compare_step(("switch", "A")))
        self.assertEqual(sent, [f"param_set {engine.instance} p1 25"], "one write, on the control path")
        self.assertEqual(self.values(fake)["p1"], 25.0)
        self.assertEqual(proc.controllers_dict["p1"].value, 25.0, "the screen follows")
        self.assertIsNone(engine.compare_step(("switch", "B")))
        self.assertEqual(self.values(fake)["p1"], 75.0)

    def test_undo_steps_back_a_move_after_a_pause(self):
        fake, proc = self.easy_plugin()
        engine = proc.engine
        before = proc.controllers_dict["p1"].value
        engine.compare_last_move = 0  # the last move was long ago
        proc.controllers_dict["p1"].set_value(75.0)
        self.assertEqual(len(engine.compare_queue), 1, "no process starts while a knob turns: the step only queues")
        engine.compare_last_move = 0  # and a step's own moves are no move of the user's, however long after
        self.assertIsNone(engine.compare_step(("undo", None)))
        self.assertEqual(self.values(fake)["p1"], before)
        self.assertEqual(engine.compare_queue, [])
        self.assertIsNone(engine.compare_step(("redo", None)))
        self.assertEqual(self.values(fake)["p1"], 75.0)
        self.assertEqual(engine.compare_queue, [], "a step of Compare's own queues nothing to come back to")

    def test_moves_within_the_pause_are_one_step(self):
        fake, proc = self.easy_plugin()
        engine = proc.engine
        engine.compare_last_move = 0
        proc.controllers_dict["p1"].set_value(50.0)
        proc.controllers_dict["p1"].set_value(60.0)
        proc.controllers_dict["p1"].set_value(70.0)
        self.assertEqual(len(engine.compare_queue), 1)

    def test_the_menu_names_the_running_slot_and_says_where_copy_goes(self):
        fake, proc = self.easy_plugin()
        engine = proc.engine
        titles = [t for _, t, _ in engine.compare_options()]
        self.assertEqual(titles[:6], ["\u2612 Compare A", "\u2610 Compare B", "\u2610 Compare C", "\u2610 Compare D", "Copy A to B", "Undo"])
        self.assertEqual(titles[6], "Redo")
        engine.compare_step(("switch", "D"))
        titles = [t for _, t, _ in engine.compare_options()]
        self.assertEqual(titles[3:5], ["\u2612 Compare D", "Copy D to A"])

    def test_the_slots_and_the_queue_bound_are_what_omx_panel_says(self):
        # an omx-panel with two slots and a ring of two steps: the menu and the queue follow it, the engine holds neither
        os.environ["OMX_PANEL_STUB_COMPARE"] = json.dumps({"format": "org.openmixer.compare/1", "slots": ["A", "B"],
                                                           "ringBound": 2})
        fake, proc = self.easy_plugin()
        engine = proc.engine
        titles = [t for _, t, _ in engine.compare_options()]
        self.assertEqual(titles, ["\u2612 Compare A", "\u2610 Compare B", "Copy A to B", "Undo", "Redo"])
        for value in (10.0, 20.0, 30.0, 40.0):
            engine.compare_last_move = 0
            proc.controllers_dict["p1"].set_value(value)
        self.assertEqual(len(engine.compare_queue), 2)
        self.assertFalse(hasattr(ph, "COMPARE_SLOTS") or hasattr(ph, "COMPARE_QUEUE"))

    def test_an_omx_panel_that_does_not_describe_compare_has_no_compare(self):
        os.environ["OMX_PANEL_STUB_COMPARE"] = "absent"
        fake, proc = self.easy_plugin()
        engine = proc.engine
        with self.assertLogs(level="WARNING") as logs:
            self.assertEqual(engine.compare_options(), [])
            self.assertEqual(engine.compare_options(), [])
        self.assertEqual(len([r for r in logs.output if "compare describe failed" in r]), 1)
        engine.compare_last_move = 0
        proc.controllers_dict["p1"].set_value(75.0)
        self.assertEqual(engine.compare_queue, [], "nothing waits for a Compare that is not there")

    def test_no_omx_panel_no_compare(self):
        os.unlink(os.path.join(self.bin, "omx-panel"))
        fake = self.serve()
        proc = self.add(self.chain(), "PH/Amp")
        self.assertEqual(proc.engine.compare_options(), [])

    def test_a_snapshot_keeps_the_slots_and_moves_no_value(self):
        fake, proc = self.easy_plugin()
        engine = proc.engine
        proc.controllers_dict["p1"].set_value(25.0)
        engine.compare_step(("switch", "B"))
        proc.controllers_dict["p1"].set_value(75.0)
        xconfig = json.loads(json.dumps(engine.get_extended_config()))
        self.assertEqual(xconfig["compare"]["active"], "B")
        self.assertEqual(xconfig["compare"]["slots"]["A"]["p1"], 25.0)
        again = self.add(self.chain(), "PH/Big", xconfig=xconfig)
        self.assertEqual(again.engine.compare_doc["active"], "B")
        again.engine.compare_step(("switch", "A"))
        self.assertEqual(fake.params[again.engine.instance]["p1"], 25.0, "the restored slot comes back")

    def test_a_snapshot_with_no_compare_stores_none(self):
        fake, proc = self.easy_plugin()
        fake.verb_state_save = lambda directory: "resp -902"
        self.assertIsNone(proc.engine.get_extended_config())

    @unittest.skipUnless(os.environ.get("OMX_PANEL_REAL"), "OMX_PANEL_REAL is 'node path/to/omx-panel.mjs', the real command")
    def test_the_real_command_answers_the_engine(self):
        fake, proc = self.easy_plugin(easy=None)
        os.unlink(os.path.join(self.bin, "omx-panel"))
        with open(os.path.join(self.bin, "omx-panel"), "w") as f:
            f.write(f'#!/bin/sh\nexec {os.environ["OMX_PANEL_REAL"]} "$@"\n')
        os.chmod(os.path.join(self.bin, "omx-panel"), 0o755)
        engine = proc.engine
        proc.controllers_dict["p1"].set_value(25.0)
        self.assertIsNone(engine.compare_step(("switch", "B")))
        proc.controllers_dict["p1"].set_value(75.0)
        self.assertIsNone(engine.compare_step(("switch", "A")))
        self.assertEqual(fake.params[1000]["p1"], 25.0)


class test_rta_mode(plugin_hostd_case):
    # The spectrum's mode is the processor's (docs/plugin-panels.md, RTA, Switching the mode): the
    # options list it while the panel shows a spectrum, and a snapshot keeps it beside the Compare slots

    easy_plugin = test_easy.easy_plugin

    def test_no_spectrum_shown_no_rows(self):
        fake, proc = self.easy_plugin()
        self.assertEqual(proc.engine.rta_options(), [])

    def test_the_rows_check_the_mode_shown_post_by_default(self):
        fake, proc = self.easy_plugin()
        engine = proc.engine
        engine.rta_offered = True
        rows = engine.rta_options()
        self.assertEqual([t for _, t, _ in rows],
                         ["\u2612 Spectrum post", "\u2610 Spectrum pre", "\u2610 Spectrum both", "\u2610 Spectrum delta"])
        self.assertEqual(engine.rta(), ("post", False))
        engine.choose_rta(rows[3][0])
        self.assertEqual(engine.rta(), ("both", True), "the delta is both, drawn as the gap")
        self.assertEqual([t for _, t, _ in engine.rta_options()][3], "\u2612 Spectrum delta")
        engine.choose_rta("pre")
        self.assertEqual(engine.rta(), ("pre", False))

    def test_a_word_that_is_no_mode_is_refused(self):
        fake, proc = self.easy_plugin()
        with self.assertRaises(ValueError):
            proc.engine.choose_rta("sideways")
        self.assertEqual(proc.engine.rta(), ("post", False))

    def test_a_snapshot_keeps_the_mode(self):
        fake, proc = self.easy_plugin()
        proc.engine.choose_rta("delta")
        xconfig = json.loads(json.dumps(proc.engine.get_extended_config()))
        self.assertEqual(xconfig["rta"], "delta")
        again = self.add(self.chain(), "PH/Big", xconfig=xconfig)
        self.assertEqual(again.engine.rta(), ("both", True))

    def test_the_draw_rows_check_the_drawing_bars_by_default(self):
        fake, proc = self.easy_plugin()
        engine = proc.engine
        self.assertEqual(engine.rta_draw_options(), [], "no spectrum shown, no Draw rows")
        engine.rta_offered = True
        self.assertEqual([t for _, t, _ in engine.rta_draw_options()], ["\u2612 Draw bars", "\u2610 Draw line"])
        engine.choose_rta_draw("line")
        self.assertEqual(engine.rta_draw(), "line")
        self.assertEqual([t for _, t, _ in engine.rta_draw_options()], ["\u2610 Draw bars", "\u2612 Draw line"])
        with self.assertRaises(ValueError):
            engine.choose_rta_draw("dots")
        self.assertEqual(engine.rta_draw(), "line")

    def test_a_snapshot_keeps_the_drawing(self):
        fake, proc = self.easy_plugin()
        proc.engine.choose_rta_draw("line")
        xconfig = json.loads(json.dumps(proc.engine.get_extended_config()))
        self.assertEqual(xconfig["rta_draw"], "line")
        self.assertNotIn("rta", xconfig, "the mode was never chosen: post, stored as nothing")
        again = self.add(self.chain(), "PH/Big", xconfig=xconfig)
        self.assertEqual(again.engine.rta_draw(), "line")
        self.assertEqual(again.engine.rta(), ("post", False))

    def test_a_processor_that_never_chose_stores_nothing_for_it(self):
        fake, proc = self.easy_plugin()
        fake.verb_state_save = lambda directory: "resp -902"
        self.assertIsNone(proc.engine.get_extended_config())


class test_placement(plugin_hostd_case):
    """The plugin card's Advanced: Placement, plugin-hostd's one add with place=<mode> and its move
    (place), on the words the installed plugin-hostd-protocol declares (0.22.2 on). The fake
    decides as plugin-hostd 0.23.4 does on its verdicts (tests/fake_plugin_hostd.py, decide)."""

    ISOLATED = {"urn:test:amp": "isolated"}

    def setUp(self):
        super().setUp()
        # with plugin-hostd-protocol 0.22.2 or later installed, a table without placement is an install
        # that missed it, never a pass of the old path
        self.assertTrue(ph.PLACEMENT, "the installed plugin-hostd-protocol declares no placement (0.22.2 on)")

    def test_the_four_modes_are_the_installed_protocols_words(self):
        with open(os.path.join(*ph.zynthian_plugin_hostd_protocol.daemon_file())) as f:
            declared = json.load(f)["placement"]["modes"]
        self.serve()
        proc = self.add(self.chain(), "PH/Amp")
        rows = proc.engine.placement_options()
        self.assertEqual([mode for mode, _, _ in rows], declared)
        self.assertEqual([title for _, title, _ in rows],
                         ["\u2612 Auto (recommended)", "\u2610 Alone", "\u2610 In chain", "\u2610 Shared pool"])

    def test_an_add_says_auto_and_the_card_shows_the_reason_line(self):
        fake = self.serve()
        proc = self.add(self.chain(), "PH/Amp")
        self.assertIn("add urn:test:amp 1000 place=auto", fake.lines)
        self.assertEqual(proc.engine.placement_text(), "Placed own: no-rack")
        self.assertIn("Placed own: no-rack", proc.engine.placement_options()[0][2], "the reason line is in each row's help")

    def test_a_move_names_the_placement_and_its_reasons(self):
        fake = self.serve()
        proc = self.add(self.chain(), "PH/Amp")
        self.assertIsNone(proc.engine.place("pool"))
        self.assertIn("place 1000 pool", fake.lines)
        self.assertEqual(fake.placed[1000], "pool")
        self.assertEqual(proc.engine.placement_text(), "Placed pool: person-choice, qualified-shared")
        self.assertEqual(proc.engine.place_request, "pool")
        self.assertEqual([t for _, t, _ in proc.engine.placement_options()][3], "\u2612 Shared pool")

    def test_a_refused_move_is_said_by_name_and_the_plugin_stays(self):
        fake = self.serve(verdicts=self.ISOLATED)
        proc = self.add(self.chain(), "PH/Amp")
        before = proc.engine.placement_text()
        said = proc.engine.place("pool")
        self.assertEqual(said, "REFUSED placement pool: plugin requires own (needs-isolation:2026-11-20).")
        self.assertEqual(fake.placed[1000], "own", "nothing moved")
        self.assertIsNone(proc.engine.place_request, "the refused mode is not kept")
        self.assertEqual(proc.engine.placement_text(), before + "\n" + said, "the card shows the refusal under the line")

    def test_an_explicit_choice_persists_with_the_snapshot_and_auto_does_not(self):
        fake = self.serve()
        chain = self.chain()
        proc = self.add(chain, "PH/Amp")
        fake.verb_state_save = lambda directory: "resp -902"
        self.assertIsNone(proc.engine.get_extended_config(), "auto stores nothing: it is decided again at load")
        proc.engine.place("own")
        xconfig = json.loads(json.dumps(proc.engine.get_extended_config()))
        self.assertEqual(xconfig["place"], "own")
        again = self.add(chain, "PH/Amp", xconfig=xconfig)
        self.assertIn(f"add urn:test:amp {again.engine.instance} place=own", fake.lines)
        self.assertEqual(again.engine.placement_text(), "Placed own: person-choice, qualified-shared")

    def test_a_snapshot_pool_the_qualification_refuses_is_reported_and_the_plugin_still_loads(self):
        fake = self.serve(verdicts=self.ISOLATED)
        proc = self.add(self.chain(), "PH/Amp", xconfig={"plugin": "urn:test:amp", "place": "pool"})
        self.assertEqual(fake.lines.count("add urn:test:amp 1000 place=pool"), 1)
        self.assertIn("add urn:test:amp 1000 place=auto", fake.lines)
        self.assertEqual(proc.engine.placement_text(),
                         "Placed own: no-rack\nREFUSED placement pool: plugin requires own (needs-isolation:2026-11-20).")

    def test_a_person_s_chain_is_sent_after_the_plan_made_the_rack(self):
        fake = self.serve(planner=True, grouping=True)
        chain = self.chain()
        fake.verb_state_save = lambda directory: "resp -902"
        a = self.add(chain, "PH/Amp")
        b = self.add(chain, "PH/Amp", xconfig={"plugin": "urn:test:amp", "place": "chain"})  # a snapshot's chain
        self.assertIn("add urn:test:amp 1001 place=auto", fake.lines, "a chain needs the rack: the add is auto")
        plan = fake.lines.index("plan 1 1000 1001")
        self.assertIn("place 1001 chain", fake.lines[plan:], "the person's chain is sent once the plan made the rack")
        self.assertEqual(b.engine.placed[0], "chain")
        self.assertIsNone(a.engine.place_request)

    def test_a_chain_outside_a_rack_is_refused_by_name(self):
        self.serve()
        proc = self.add(self.chain(), "PH/Amp")
        said = proc.engine.place("chain")
        self.assertIsNotNone(said)
        self.assertIsNone(proc.engine.place_request)

    def test_a_mode_that_is_no_placement_is_refused_before_the_wire(self):
        fake = self.serve()
        proc = self.add(self.chain(), "PH/Amp")
        with self.assertRaises(ValueError):
            proc.engine.place("sideways")
        self.assertFalse([line for line in fake.lines if line.startswith("place 1000")])


class test_placement_older_daemon(plugin_hostd_case):
    """A plugin-hostd-protocol before 0.22.2 declares no placement: the add is the line it was, and no Placement."""

    def test_an_older_plugin_hostd_gets_no_place_and_offers_no_placement(self):
        with mock.patch.object(ph, "PLACEMENT", {}):
            fake = self.serve()
            proc = self.add(self.chain(), "PH/Amp")
            self.assertIn(add_line("urn:test:amp", 1000), fake.lines)
            self.assertFalse([line for line in fake.lines if "place=" in line])
            self.assertEqual(proc.engine.placement_options(), [])

    def test_a_daemon_without_place_beside_a_newer_protocol_gets_the_old_add(self):
        # plugin-hostd-protocol 0.22.2 installed beside plugin-hostd 0.22.5: an add with place=auto would name its client
        fake = self.serve(placement=False)
        proc = self.add(self.chain(), "PH/Amp")
        if ph.PLACEMENT:  # a protocol that declares none never asks
            self.assertIn("place 9990 auto", fake.lines, "the daemon is asked once")
        self.assertIn("add urn:test:amp 1000", fake.lines)
        self.assertFalse([line for line in fake.lines if "place=" in line])
        self.assertEqual(proc.engine.placement_options(), [])
        with self.assertRaises(ValueError):
            proc.engine.place("own")
        self.assertEqual(len([line for line in fake.lines if line.startswith("place ")]), 1 if ph.PLACEMENT else 0)


class test_snapshot(plugin_hostd_case):

    def test_state_is_saved_and_loaded_into_a_new_instance(self):
        fake = self.serve()
        chain = self.chain()
        proc = self.add(chain, "PH/Amp")
        proc.controllers_dict["gain"].set_value(3.0)
        xconfig = json.loads(json.dumps(proc.engine.get_extended_config()))
        self.assertEqual(xconfig["plugin"], "urn:test:amp")
        fake.params[1000]["gain"] = 0.0
        again = self.add(chain, "PH/Amp", xconfig=xconfig)
        self.assertEqual(again.jackname, "effect_1001")
        self.assertEqual(fake.params[1001]["gain"], 3.0, "the saved state lands on the new instance number")
        self.assertEqual(fake.params[1000]["gain"], 0.0, "and on no other")
        self.assertEqual(again.controllers_dict["gain"].value, 3.0)

    def test_without_state_save_the_snapshot_keeps_parameters_only(self):
        fake = self.serve()
        fake.verb_state_save = lambda directory: "resp -902"
        proc = self.add(self.chain(), "PH/Amp")
        with self.assertLogs(level=logging.WARNING) as logs:
            self.assertIsNone(proc.engine.get_extended_config())
            self.assertIsNone(proc.engine.get_extended_config())
            logging.warning("end")
        self.assertEqual(len(logs.output), 2)
        self.assertIn("parameters and presets only", logs.output[0])
        self.assertEqual(proc.get_state()["controllers"]["gain"]["value"], 0.0)


class test_below_bar(plugin_hostd_case):
    """A plugin plugin-db does not answer shared for, chosen by the user, loads in plugin-hostd in a worker of its own;
    a refused one is first accepted as the user's choice. Nothing is handed to another host. The answers are plugin-db's
    golden ones (plugin_db_stub)."""

    def qualify(self, case=None):
        """plugin-db answers for urn:test:amp with this golden case; with none, its store does not hold the plugin."""
        import plugin_db_stub
        from zyngine import zynthian_plugin_qualification as qual
        directory = os.path.join(self.tmp, "plugin-db-stub")
        os.makedirs(directory, exist_ok=True)
        self.commands = plugin_db_stub.commands(directory, {"lv2:urn:test:amp": case} if case else {})
        patcher = mock.patch.object(ph, "qualification",
                                    qual.qualification(None, self.commands.plugin_db, self.commands.plugin_qualify))
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_a_refused_plugin_the_person_ran_isolated_is_accepted_and_added_in_a_worker_of_its_own(self):
        self.qualify("refused")
        with mock.patch.object(fake_plugin_hostd, "REFUSED", {"urn:test:amp"}):
            fake = self.serve()
            proc = self.add(self.chain(), "PH/Amp", xconfig={"plugin": "urn:test:amp", "isolated": True})
        lines = [l for l in fake.lines if l.split()[0] in ("pin_accept", "add")]
        self.assertEqual(lines, ["pin_accept urn:test:amp", add_line("urn:test:amp", 1000, "own")])
        self.assertEqual(proc.engine.replay_lines()[0], add_line("urn:test:amp", 1000, "own"))
        self.assertIsNone(ph.member_of(proc, "urn:test:amp"), "it joins no run")
        self.assertEqual(self.commands.calls()[0][:4], ["--system", "query", "--json", "lv2:urn:test:amp"])

    def test_a_refused_plugin_is_not_accepted_under_qualified_only_and_its_add_says_why(self):
        self.qualify("refused")
        with mock.patch.object(fake_plugin_hostd, "REFUSED", {"urn:test:amp"}), \
                mock.patch.dict(os.environ, {"ZYNTHIAN_PLUGIN_BAR": "qualified-only"}):
            fake = self.serve()
            with self.assertRaises(ph.plugin_hostd_error):
                self.add(self.chain(), "PH/Amp")
        self.assertNotIn("pin_accept", [l.split()[0] for l in fake.lines], "the user said no to refused plugins")

    def test_the_choice_taken_back_under_qualified_only_reaches_the_daemon_and_the_add_is_refused(self):
        # accepted under load-all (the daemon keeps the choice across restarts), then the bar is raised
        self.qualify("refused")
        with mock.patch.object(fake_plugin_hostd, "REFUSED", {"urn:test:amp"}):
            fake = self.serve()
            fake.accepted = {"urn:test:amp"}
            with mock.patch.dict(os.environ, {"ZYNTHIAN_PLUGIN_BAR": "qualified-only"}):
                with self.assertRaises(ph.plugin_hostd_error) as refused:
                    self.add(self.chain(), "PH/Amp")
        self.assertEqual([l for l in fake.lines if l.split()[0] in ("pin_accept", "pin_clear", "pin_reload", "add")],
                         ["pin_clear urn:test:amp", "pin_reload", add_line("urn:test:amp", 1000, "own")])
        self.assertEqual(refused.exception.code, -516)

    def alone(self, case):
        """A plugin plugin-db answers alone for runs in a worker of its own, and nothing is accepted."""
        self.qualify(case)
        fake = self.serve()
        self.add(self.chain(), "PH/Amp")
        self.assertEqual([l for l in fake.lines if l.split()[0] in ("pin_accept", "add")], [add_line("urn:test:amp", 1000, "own")])

    def test_an_isolated_only_plugin_runs_alone(self):
        self.alone("isolated-only")

    def test_a_plugin_not_measured_yet_runs_alone(self):
        self.alone("measurement-pending")

    def test_a_plugin_whose_conditions_are_not_met_runs_alone(self):
        self.alone("conditions-no-cell")

    def test_a_qualified_plugin_is_added_as_before(self):
        self.qualify("qualified")
        fake = self.serve()
        self.add(self.chain(), "PH/Amp")
        self.assertEqual([l for l in fake.lines if l.split()[0] in ("pin_accept", "add")], [add_line("urn:test:amp", 1000)])

    def test_a_plugin_plugin_db_has_no_answer_for_is_added_as_before(self):
        self.qualify()
        fake = self.serve()
        self.add(self.chain(), "PH/Amp")
        self.assertEqual([l for l in fake.lines if l.split()[0] in ("pin_accept", "add")], [add_line("urn:test:amp", 1000)])
        self.assertEqual(self.commands.calls()[0][:4], ["--system", "query", "--json", "lv2:urn:test:amp"], "it was asked")



class test_a_plugin_waiting_for_its_check(plugin_hostd_case):
    """plugin-hostd holds the instance of a plugin with no verdict bypassed: no worker, no JACK client, and an add
    answered like any other. The engine says what is true, and a bar that offers the plugin is the user's approval."""

    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(fake_plugin_hostd, "UNQUALIFIED", {"urn:test:amp"})
        patcher.start()
        self.addCleanup(patcher.stop)
        # the key is on a client only when a worker holds the instance, as the daemon's workers do
        self.fake = self.serve()
        sys.modules["zynautoconnect"].hosted_key.return_value = "http://openmixer.org/ns/plugin-hostd#instance"
        sys.modules["zynautoconnect"].hosted_client.side_effect = \
            lambda instance: None if instance in self.fake.bypassed or instance not in self.fake.instances else f"effect_{instance}"

    def wire(self):
        return [l.split()[0] for l in self.fake.lines if l.split()[0] in ("add", "pin_accept", "remove")]

    def test_under_a_bar_that_offers_it_the_plugin_is_approved_and_plays(self):
        proc = self.add(self.chain(), "PH/Amp")
        self.assertEqual(self.wire(), ["add", "pin_accept"])
        self.assertEqual(proc.engine.jackname, "effect_1000", "it is live, in a worker of its own")
        self.assertFalse(self.fake.bypassed)

    def test_under_qualified_only_it_is_not_approved_and_the_add_says_it_waits_for_its_check(self):
        with mock.patch.dict(os.environ, {"ZYNTHIAN_PLUGIN_BAR": "qualified-only"}):
            with self.assertRaises(ph.plugin_hostd_waiting) as e:
                self.add(self.chain(), "PH/Amp")
        self.assertIn("not been checked yet", str(e.exception))
        self.assertEqual(self.wire(), ["add", "remove"], "never approved, and the add is taken back, not left bypassed")
        self.assertFalse(self.fake.instances)
        self.assertEqual(ph.daemon.engines, {})

    def test_an_instance_a_worker_holds_with_no_client_is_not_taken_back(self):
        self.fake.UNQUALIFIED = set()
        sys.modules["zynautoconnect"].hosted_client.side_effect = lambda instance: None
        proc = self.add(self.chain(), "PH/Amp")
        self.assertEqual(proc.engine.jackname, "effect_1000", "a worker with no client keeps the old name")
        self.assertNotIn("remove", self.wire(), "it is a worker with no client, not a plugin waiting")

    def test_the_held_state_is_read_from_instance_info_not_inferred_from_worker_list(self):
        with mock.patch.dict(os.environ, {"ZYNTHIAN_PLUGIN_BAR": "qualified-only"}):
            with self.assertRaises(ph.plugin_hostd_waiting):
                self.add(self.chain(), "PH/Amp")
        sent = [l.split()[0] for l in self.fake.lines]
        after_add = sent[sent.index("add"):]
        self.assertEqual(after_add, ["add", "instance_info", "remove"], "the held state is asked of instance_info alone")

    def test_a_held_instance_whose_check_refused_it_says_the_refused_pin_sentence(self):
        """a held instance the check refused answers instance_info refused: under Qualified only the add is taken back
        with the refused pin's own refusal, not 'not been checked yet'"""
        real_add = self.fake.verb_add

        def add_then_refused(*args):
            reply = real_add(*args)
            self.fake.verdict("urn:test:amp", refused=True)
            return reply
        self.fake.verb_add = add_then_refused
        with mock.patch.dict(os.environ, {"ZYNTHIAN_PLUGIN_BAR": "qualified-only"}):
            with self.assertRaises(ph.plugin_hostd_error) as e:
                self.add(self.chain(), "PH/Amp")
        self.assertEqual(e.exception.code, ph.BAR_REFUSED)
        self.assertEqual(self.wire(), ["add", "remove"], "never approved, and the add is taken back")

    def test_an_answer_that_is_no_held_state_is_not_a_plugin_waiting(self):
        """a worker that holds the instance answers instance_info with its own state: nothing is approved or taken back"""
        self.fake.verb_instance_info = lambda n: f"resp 0 w{n} 1 backoff 0 0"
        proc = self.add(self.chain(), "PH/Amp")
        self.assertEqual(proc.engine.jackname, "effect_1000")
        self.assertNotIn("pin_accept", self.wire())
        self.assertNotIn("remove", self.wire())

class test_catalogue(plugin_hostd_case):

    def test_clap_files_that_share_a_plugin_id_are_separate_entries(self):
        # DPF-built files report one id for several files; the pin URI names the file too
        scan = clap_scan(*((f"/usr/lib/clap/{f}.clap", clap_mverb()) for f in ("3BandEQ", "3BandSplitter")))
        added = cat.add_catalogue({}, clap=cat.scanned_plugins(scan), binary=FAKE)
        self.assertEqual(sorted(added), ["PH/clap:/usr/lib/clap/3BandEQ.clap#studio.kx.distrho.MVerb",
                                         "PH/clap:/usr/lib/clap/3BandSplitter.clap#studio.kx.distrho.MVerb"])
        self.assertEqual(len({info["ID"] for info in added.values()}), 2)
        for key, info in added.items():
            self.assertEqual(key, "PH/" + info["URL"])
            self.assertEqual(cat.clap_plugins[key]["path"], info["URL"].split("#")[0][5:])

    def test_one_clap_id_in_two_directories_is_listed_once(self):
        surge = clap_mverb("org.surge-synth-team.surge-xt")
        scan = clap_scan(("/root/.clap/SurgeXT.clap", surge), ("/usr/local/lib/clap/Surge XT.clap", surge))
        added = cat.add_catalogue({"JV/Surge": lv2_info("Surge", "urn:surge")}, clap=cat.scanned_plugins(scan),
                                  binary=FAKE)
        self.assertEqual(sorted(added), ["PH/Surge", "PH/clap:/root/.clap/SurgeXT.clap#org.surge-synth-team.surge-xt"])

    SURGE_SCAN = clap_scan(("/usr/lib/clap/Surge XT.clap", clap_mverb("org.surge-synth-team.surge-xt", "Surge XT")),
                           ("/usr/lib/clap/mverb.clap", clap_mverb()))
    SURGE_CLAP = "PH/" + plugin_hostd_protocol.clap_address("/usr/lib/clap/Surge XT.clap", "org.surge-synth-team.surge-xt")

    def test_titles_keep_the_engine_mark_and_leave_the_format_out(self):
        added = cat.add_catalogue({"JV/Obxd": lv2_info("Obxd", "urn:obxd"), "JV/surge": lv2_info("Surge XT", "urn:surge")},
                                  clap=cat.scanned_plugins(self.SURGE_SCAN),
                                  binary=FAKE)
        self.assertEqual(added["PH/Obxd"]["TITLE"], "Obxd (PH)")
        self.assertEqual(added[self.SURGE_CLAP]["TITLE"], "Surge XT (PH)")
        for info in added.values():
            self.assertTrue(info["TITLE"].endswith(" (PH)"), info["TITLE"])
            self.assertNotRegex(info["TITLE"], r"\b(LV2|CLAP)\b")
            self.assertNotRegex(info["DESCR"], r"\b(LV2|CLAP)\b", "the format is said once, in the format line")

    def test_the_detail_line_names_the_format_and_the_other_installed_build(self):
        added = cat.add_catalogue({"JV/Obxd": lv2_info("Obxd", "urn:obxd"), "JV/surge": lv2_info("surge  XT", "urn:surge")},
                                  clap=cat.scanned_plugins(self.SURGE_SCAN),
                                  binary=FAKE)
        self.assertEqual(added[self.SURGE_CLAP]["FORMAT_LINE"],
                         "CLAP, run by plugin-hostd (an LV2 build is also installed)")
        self.assertEqual(added["PH/surge"]["FORMAT_LINE"], "LV2, run by plugin-hostd (a CLAP build is also installed)")
        self.assertEqual(added["PH/Obxd"]["FORMAT_LINE"], "LV2, run by plugin-hostd")
        self.assertEqual(added["PH/clap:/usr/lib/clap/mverb.clap#studio.kx.distrho.MVerb"]["FORMAT_LINE"],
                         "CLAP, run by plugin-hostd")

    def test_the_scanners_document_is_read(self):
        plugins = cat.scanned_plugins(CLAP_SCAN)
        self.assertEqual([f["path"] for f in CLAP_SCAN["files"] if "code" in f], ["/usr/lib/clap/broken.clap"])
        self.assertIn("error", CLAP_SCAN["files"][2]["plugins"][0], "the fixture holds a plugin that failed to create")
        self.assertEqual([p["id"] for p in plugins], ["in.lsp-plug.limiter_mono", "org.test.synth", "org.test.arp"])
        synth = plugins[1]
        self.assertEqual((synth["name"], synth["vendor"], synth["path"]),
                         ('Test "Pad" Synth', "Test Vendor Inc", "/usr/lib/clap/test.clap"))
        self.assertEqual(synth["params"][1], {"id": "2", "name": "Wave", "min": 0.0, "max": 3.0, "default": 0.0,
                                              "stepped": True})

    def test_the_scanner_is_asked_for_its_document(self):
        # a scanner that writes its document for --json and its listing for a person without: only the document is read
        clap = os.path.join(self.tmp, "clap")
        os.mkdir(clap)
        scanner = os.path.join(self.bin, "omx-clap-scan")  # the PATH of these tests
        with open(scanner, "w") as f:
            f.write('#!/bin/sh\nif [ "$1" = --json ] && [ "$2" = "%s" ]; then /bin/cat "%s"; else echo "file $1"; fi\n'
                    % (clap, os.path.join(FIXTURES, "omx-clap-scan.json")))
        os.chmod(scanner, 0o755)
        cache = os.path.join(self.tmp, "clap-cache.json")
        with mock.patch.object(cat, "clap_dirs", lambda: [clap]):
            plugins = cat.scan_clap(cache)
        self.assertEqual(plugins, cat.scanned_plugins(CLAP_SCAN))
        with mock.patch.object(cat, "clap_dirs", lambda: [clap]), mock.patch.object(cat.shutil, "which", lambda name: None):
            self.assertEqual(cat.scan_clap(cache), plugins, "an unchanged directory is not scanned again")

    def test_instruments_and_effects_enter_the_catalogue(self):
        engines = {"JV/ZamComp": lv2_info("ZamComp", "urn:zamaudio:ZamComp"),
                   "JV/Arp": lv2_info("Arp", "urn:test:arp", "MIDI Tool"),
                   "PH/clap:org.test.gone": lv2_info("Gone", "clap:/gone.clap#org.test.gone")}
        _lv2.engines_by_type["Audio Effect"]["PH/clap:org.test.gone"] = engines["PH/clap:org.test.gone"]
        added = cat.add_catalogue(engines, clap=cat.scanned_plugins(CLAP_SCAN), binary=FAKE)
        self.assertNotIn("PH/clap:org.test.gone", engines, "a plugin no longer installed leaves the catalogue")
        self.assertNotIn("PH/clap:org.test.gone", _lv2.engines_by_type["Audio Effect"])
        self.assertEqual(sorted(added), ["PH/ZamComp", "PH/clap:/usr/lib/clap/lsp-plugins.clap#in.lsp-plug.limiter_mono", "PH/clap:/usr/lib/clap/test.clap#org.test.synth"])
        self.assertEqual(added["PH/ZamComp"]["URL"], "urn:zamaudio:ZamComp")
        synth = added["PH/clap:/usr/lib/clap/test.clap#org.test.synth"]
        self.assertEqual((synth["TYPE"], synth["CAT"], synth["URL"], synth["ENABLED"]),
                         ("MIDI Synth", "Synth", "clap:/usr/lib/clap/test.clap#org.test.synth", True))
        self.assertEqual(added["PH/clap:/usr/lib/clap/lsp-plugins.clap#in.lsp-plug.limiter_mono"]["CAT"], "Dynamics")
        self.assertIs(_lv2.engines_by_type["MIDI Synth"]["PH/clap:/usr/lib/clap/test.clap#org.test.synth"], synth)
        self.assertTrue(set(added) <= set(engines))

    def test_neither_installed_nor_chosen_no_entry_is_added(self):
        os.environ.pop("ZYNTHIAN_PLUGIN_ENGINE")  # the setUp's choice, restored after the test
        engines = {"JV/ZamComp": lv2_info("ZamComp", "urn:zamaudio:ZamComp")}
        added = cat.add_catalogue(engines, clap=cat.scanned_plugins(CLAP_SCAN), binary=os.path.join(self.tmp, "absent"))
        self.assertEqual(added, {})
        self.assertEqual(list(engines), ["JV/ZamComp"], "the menus are as they were")

    def test_without_the_daemon_installed_the_entries_are_listed_saying_so(self):
        added = cat.add_catalogue({"JV/ZamComp": lv2_info("ZamComp", "urn:zamaudio:ZamComp")},
                                  clap=cat.scanned_plugins(CLAP_SCAN), binary=os.path.join(self.tmp, "absent"))
        self.assertTrue(added)
        self.assertEqual({info["NOT_WORKING"] for info in added.values()}, {"not installed"})
        self.assertEqual({info["NOT_WORKING_WHY"] for info in added.values()}, {cat.NOT_INSTALLED_WHY})


class test_protocol_03(plugin_hostd_case):
    """Protocol 0.3 of plugin-hostd-protocol: hello with tags and error words, tagged requests matched by tag, the
    bulk verbs. Each behaviour is driven against a daemon that speaks it and an old one that does not."""

    NEW = dict(hello=True, bulk=True)

    def big(self, **kw):
        return self.serve(descriptors={"urn:test:big": os.path.join(FIXTURES, "big.descriptor.json")}, **kw)

    def sent(self, fake, prefix):
        return [line for line in fake.lines if line.startswith(prefix)]

    # ---- hello ----

    def test_hello_is_the_first_line_and_asks_for_tags_and_error_words(self):
        fake = self.serve(**self.NEW)
        self.add(self.chain(), "PH/Amp")
        self.assertEqual(fake.wire[0], "hello 1 tags errors", "before any other line, and untagged")
        self.assertEqual(sum(w.endswith("hello 1 tags errors") for w in fake.wire), 1, "once per connection")
        self.assertEqual((ph.daemon.client.version, ph.daemon.client.granted), (1, ("tags", "errors")))

    def test_a_daemon_that_answers_not_found_or_a_refusal_to_hello_is_worked_with_as_before(self):
        for reply in ("not found", "resp -902"):
            with self.subTest(reply=reply):
                ph.daemon = ph.plugin_hostd_daemon(self.port)
                fake = self.serve(hello_reply=reply)
                chain = self.chain()
                proc = self.add(chain, "PH/Amp")
                proc.controllers_dict["gain"].set_value(3.0)
                self.assertEqual(fake.params[1000]["gain"], 3.0)
                self.assertIsNone(ph.daemon.client.version)
                self.assertEqual(ph.daemon.client.granted, ())
                self.assertFalse([w for w in fake.wire[1:] if w.startswith("@")], "no tag to a daemon that never granted them")
                self.assertFalse([w for w in fake.wire if "_many" in w], "no bulk line to a daemon that never said hello")
                self.remove(chain, proc)
                ph.daemon.client.close()
                fake.stop()
                time.sleep(0.05)
                self.port = ph.daemon.client.port = free_port()

    # ---- tags ----

    def test_every_request_after_hello_carries_its_own_tag(self):
        fake = self.serve(**self.NEW)
        proc = self.add(self.chain(), "PH/Amp")
        proc.controllers_dict["gain"].set_value(2.0)
        tagged = fake.wire[1:]
        self.assertTrue(len(tagged) >= 3)
        self.assertTrue(all(re.match(r"^@\S+ \S", w) for w in tagged), tagged)
        tags = [w.split()[0] for w in tagged]
        self.assertEqual(len(set(tags)), len(tags), "one tag per request")
        self.assertEqual(fake.params[1000]["gain"], 2.0, "the reply of each was matched to its request")

    def test_a_reply_of_another_tag_is_dropped_and_the_connection_kept(self):
        fake = self.serve(stale_tags=True, **self.NEW)
        client = ph.plugin_hostd_client(self.port)
        client.call("add urn:test:amp 1000")
        for _ in range(3):
            self.assertEqual(client.call("param_get 1000 gain"), (0, "0.0000"))
        self.assertTrue(fake.wire[-1].startswith("@"), "the requests were tagged, so the stale replies were sent")
        self.assertEqual(fake.connections, 1, "a stale reply is no reason to reconnect")
        self.assertIsNotNone(client.sock)

    def test_the_engine_does_not_restore_over_a_stale_reply(self):
        fake = self.serve(stale_tags=True, **self.NEW)
        proc = self.add(self.chain(), "PH/Amp")
        proc.controllers_dict["gain"].set_value(5.0)
        fake.params[1000]["gain"] = 7.0
        proc.engine.refresh_values()
        self.assertEqual(proc.controllers_dict["gain"].value, 7.0)
        self.assertTrue(fake.wire[-1].startswith("@"), "the requests were tagged, so the stale replies were sent")
        self.assertEqual((fake.connections, len(self.sent(fake, "add"))), (1, 1))

    # ---- error words ----

    def test_an_error_name_is_the_error_word_the_daemon_sent(self):
        self.serve(**self.NEW)
        client = ph.plugin_hostd_client(self.port)
        client.call("add urn:test:amp 1000")
        with self.assertRaises(ph.plugin_hostd_error) as refused:
            client.call("param_get 1000 nope")
        self.assertEqual((refused.exception.code, refused.exception.name, refused.exception.word),
                         (-103, "reply.host.param-symbol-invalid", "reply.host.param-symbol-invalid"))
        self.assertIn("reply.host.param-symbol-invalid", str(refused.exception))

    def test_an_old_daemon_has_its_error_names_from_the_protocol_files(self):
        self.serve()
        client = ph.plugin_hostd_client(self.port)
        with self.assertRaises(ph.plugin_hostd_error) as refused:
            client.call("chain_get 7")
        self.assertEqual((refused.exception.name, refused.exception.word), ("reply.plugin-hostd.no-such-chain", None))

    def test_a_refusal_with_a_position_keeps_the_position_and_no_word(self):
        self.serve(**self.NEW)
        client = ph.plugin_hostd_client(self.port)
        client.call("add urn:test:amp 1000")
        with self.assertRaises(ph.plugin_hostd_error) as refused:
            client.call("param_set_many 1000 gain 1 nope 2")
        self.assertEqual((refused.exception.code, refused.exception.position, refused.exception.word), (-103, 2, None))
        self.assertEqual(refused.exception.name, "reply.host.param-symbol-invalid")

    # ---- bulk reads ----

    def test_the_values_are_read_back_in_one_line(self):
        fake = self.big(**self.NEW)
        proc = self.add(self.chain(), "PH/Big")
        self.assertEqual(self.sent(fake, "param_get "), [], "build_controllers asked for the values in bulk")
        self.assertEqual(self.sent(fake, "param_get_many"), ["param_get_many 1000 " + " ".join(f"p{i}" for i in range(10))])
        for i in range(10):
            fake.params[1000][f"p{i}"] = float(i)
        fake.lines.clear()
        proc.engine.refresh_values()
        self.assertEqual(self.sent(fake, "param_get "), [])
        self.assertEqual(len(self.sent(fake, "param_get_many")), 1)
        self.assertEqual([proc.controllers_dict[f"p{i}"].value for i in range(10)], [float(i) for i in range(10)])

    def test_a_daemon_that_does_not_serve_the_bulk_verbs_is_read_one_by_one_and_asked_once(self):
        fake = self.big(hello=True)
        proc = self.add(self.chain(), "PH/Big")
        fake.params[1000]["p3"] = 42.0
        fake.lines.clear()
        proc.engine.refresh_values()
        self.assertEqual(len(self.sent(fake, "param_get ")), 10)
        self.assertEqual(self.sent(fake, "param_get_many"), [], "refused once, for the session")
        self.assertEqual(proc.controllers_dict["p3"].value, 42.0)

    def test_a_bulk_read_the_daemon_refuses_falls_back_to_one_by_one(self):
        fake = self.big(**self.NEW)
        proc = self.add(self.chain(), "PH/Big")
        fake.params[1000]["p1"] = 9.0
        fake.lines.clear()
        with mock.patch.object(fake, "verb_param_get_many", lambda *a: "resp -103"):
            proc.engine.refresh_values()
        self.assertEqual(len(self.sent(fake, "param_get ")), 10)
        self.assertEqual(proc.controllers_dict["p1"].value, 9.0)

    def test_an_old_daemon_is_read_one_by_one(self):
        fake = self.big()
        proc = self.add(self.chain(), "PH/Big")
        self.assertEqual(len(self.sent(fake, "param_get ")), 10)
        self.assertEqual(self.sent(fake, "param_get_many"), [])
        fake.params[1000]["p2"] = 5.0
        proc.engine.refresh_values()
        self.assertEqual(proc.controllers_dict["p2"].value, 5.0)

    # ---- bulk writes on replay ----

    def start_new(self, bulk="1"):
        ph.daemon.start_script = START_STUB
        os.environ["FAKE_HOSTD_PROTOCOL"] = "0.3"
        os.environ["FAKE_HOSTD_BULK"] = bulk

    def killed_and_replayed(self, bulk="1"):
        self.start_new(bulk)
        chain = self.chain()
        proc = self.add(chain, "PH/Amp")
        proc.controllers_dict["gain"].set_value(4.5)
        first = ph.daemon.pid
        os.kill(first, signal.SIGKILL)
        self.assertTrue(ph.daemon.wait_gone(5.0))
        proc.controllers_dict["gain"].set_value(-2.0)  # the command that meets the dead daemon
        second = str(ph.daemon.pid)
        self.assertNotEqual(second, str(first))
        return [line for pid, line in self.journal() if pid == second]

    def test_a_restored_daemon_gets_the_values_in_one_line(self):
        lines = self.killed_and_replayed()
        many = lines.index("param_set_many 1000 gain -2")
        self.assertLess(lines.index(add_line("urn:test:amp", 1000)), many)
        self.assertNotIn("param_set 1000 gain -2", lines[:many + 1], "the replay sent no line of its own for the value")

    def test_a_restored_daemon_that_serves_no_bulk_gets_one_line_per_value(self):
        lines = self.killed_and_replayed(bulk="0")
        self.assertIn("param_set_many 1000 gain -2", lines, "asked once, refused")
        self.assertEqual(lines.count("param_set 1000 gain -2"), 2, "the replay's, and the command that met the dead daemon")

    def test_replay_lines_group_the_values_of_a_bulk_daemon(self):
        fake = self.big(**self.NEW)
        engine = self.add(self.chain(), "PH/Big").engine
        engine.zctrls["p2"].value = 2.5
        lines = engine.replay_lines(bulk=True)
        self.assertEqual(lines[0], add_line("urn:test:big", 1000))
        self.assertEqual(len(lines), 3, "add, the values, the bypass")
        self.assertEqual(lines[2], "bypass 1000 0")
        self.assertTrue(lines[1].startswith("param_set_many 1000 p0 "), lines[1])
        self.assertIn(" p2 2.5", lines[1])
        old = engine.replay_lines()
        self.assertEqual(len(old), 12)
        self.assertTrue(all(line.startswith("param_set 1000 p") for line in old[1:-1]))

    def test_a_refused_bulk_write_is_put_back_value_by_value(self):
        fake = self.big(**self.NEW)
        proc = self.add(self.chain(), "PH/Big")
        proc.controllers_dict["p4"].set_value(33.0)
        fake.stop()
        time.sleep(0.05)
        fresh = self.serve(**self.NEW)
        fresh.verb_param_set_many = lambda *a: "resp -103 3"
        ph.daemon.restore()
        sent = self.sent(fresh, "param_set ")
        self.assertEqual(len(sent), 10)
        self.assertIn("param_set 1000 p4 33", sent)
        self.assertEqual(fresh.params[1000]["p4"], 33.0)



class test_engine_prefs(unittest.TestCase):
    """The engine preferences (zynthian_engine_prefs) of a PH engine are its plugin's, as jalv's are."""

    def engine(self, uri):
        engine = ph.zynthian_engine_plugin_hostd.__new__(ph.zynthian_engine_plugin_hostd)
        engine.plugin_uri = uri
        return engine

    def test_each_plugin_keeps_its_own_custom_gui_switch(self):
        from zyngine.zynthian_engine_prefs import zynthian_engine_prefs
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        prefs = zynthian_engine_prefs(os.path.join(tmp.name, "engine_prefs.json"))
        with mock.patch("zyngine.zynthian_engine.engine_prefs", prefs):
            amp, big = self.engine("urn:test:amp"), self.engine("clap:test.big")
            self.assertEqual(amp.get_pref_key(), "urn:test:amp", "an LV2 plugin's key is its URI, as under jalv")
            amp.set_custom_gui_allow(False)
            self.assertFalse(amp.get_custom_gui_allow())
            self.assertTrue(big.get_custom_gui_allow(), "another plugin keeps its own switch")


if __name__ == "__main__":
    unittest.main()
