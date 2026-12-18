# -*- coding: utf-8 -*-
# ******************************************************************************
# ZYNTHIAN PROJECT: Zynthian Engine (zynthian_engine_plugin_hostd)
#
# zynthian_engine implementation for plugin-hostd: LV2 and CLAP plugins, each processor
# one instance of a shared daemon that speaks the mod-host protocol on its command port.
#
# Copyright (C) 2026 Pau Aliagas <linuxnow@gmail.com>
#
# This program is free software; you can redistribute it and/or modify it under the terms
# of the GNU General Public License as published by the Free Software Foundation; either
# version 2 of the License, or any later version. See the LICENSE.txt file.
# ******************************************************************************

import io
import os
import re
import json
import time
import base64
import shlex
import shutil
import signal
import socket
import logging
import tarfile
import tempfile
import threading
import subprocess

import zynautoconnect
from zyngine.zynthian_signal_manager import zynsigman
from zyngine import zynthian_plugin_hostd_protocol
from zyngine import zynthian_plugin_hostd_grouping
from zyngine import zynthian_plugin_hostd_estimate
from zyngine import zynthian_plugin_qualification
from zyngine import zynthian_plugin_hostd_placement as placement
from zyngine import zynthian_plugin_tiers
from zyngine import zynthian_portable_path as portable_path
try:
    from plugin_db import vocabulary as plugin_db_words
except ImportError:
    plugin_db_words = None  # without python3-plugin-db no answer is asked for (zynthian_plugin_qualification.MISSING)
from zyngine import zynthian_omx_panel_data as panel_data
from zyngine.zynthian_engine import zynthian_engine
from zyngine.zynthian_controller import zynthian_controller
from zyngine.zynthian_plugin_hostd_catalogue import clap_plugins

__all__ = ["zynthian_engine_plugin_hostd"]

# The command port. mod-host owns 5555 on a Zynthian, so the daemon takes another one.
DEFAULT_PORT = int(os.environ.get("ZYNTHIAN_PLUGIN_HOSTD_PORT", "5570"))
# Four-digit instance numbers, so no client name effect_N is a prefix of another one.
FIRST_INSTANCE = 1000
LAST_INSTANCE = 9989
TIMEOUT = 5.0
COMPARE_PAUSE = 1.0  # seconds: controller moves closer than this are one undo step
RUN_NUMBERS = 1000  # a chain's serial runs numbered to the daemon, see run_number
# Below-bar reasons that run a plugin in a worker of its own
qualification = zynthian_plugin_qualification.qualification()
RETRY_S = 60.0  # a run the daemon refused, or planned alone for a reason that can change, is asked again after this
WATCH_S = 2.0  # how often the grouped workers are read back, to follow what the daemon moves by itself
SLOW_TIMEOUT = 30.0  # add, chain, state_save and state_load spawn or move workers
START_TIMEOUT = 10.0  # the wait for the daemon's declared line, in plugin-hostd-start.sh
START_SCRIPT = os.path.join(os.environ.get("ZYNTHIAN_SYS_DIR", "/zynthian/zynthian-sys"), "sbin",
                            "plugin-hostd-start.sh")
DESCRIPTOR_WAIT = 5.0
PROBE_TIMEOUT = 30.0
# The worker rows whose chain is one JACK client, named like its head (measured on a Pi 5 with plugin-hostd
# 0.12.0 and omx-clap-host 0.22.1, jack_lsp on a private server: a chain on the clap row, and one on the
# lv2-clap row, LV2 members included, is the one client effect_<head> with the chain's ports; a chain on the
# lv2 row, run by mod-host, keeps a client per member). plugin-hostd declares the row, not the client, so
# this is the one fact here that comes from a measurement; a row not listed keeps a client per member.
ONE_CLIENT_ROWS = ("clap", "lv2-clap")
STATE_FILE_RE = re.compile(r"^effect_(\d+)(?=\D|$)")

# The reply codes are plugin-hostd's own declaration, never retyped here: each is asked by its owner's name
# (reply.<group>.<reason>) from plugin-hostd's Python client, once, here, and the name is only ever the argument of that
# question (protocol.need, protocol.code, protocol.find); without the files, or without a name below, the
# engine refuses to start and says which (protocol.verify). Ready, the line the daemon declares, is waited for by
# zynthian-sys's plugin-hostd-start.sh, the one place a plugin-hostd is started on a Zynthian.
protocol = zynthian_plugin_hostd_protocol.reply_codes()
_chain_fallback = (protocol.need("reply.plugin-hostd.placement-invalid"), protocol.need("reply.plugin-hostd.chain-duplicate"),
                   protocol.need("reply.plugin-hostd.chain-instance-busy"),
                   protocol.need("reply.plugin-hostd.chain-mixed-format"))
_descriptor_none = (protocol.need("reply.plugin-hostd.descriptor-absent"),
                    protocol.need("reply.plugin-hostd.descriptor-scan-failed"))
DESCRIPTOR_PENDING = protocol.need("reply.plugin-hostd.descriptor-pending")
protocol.need("reply.host.invalid-operation")
protocol.need("reply.host.memory-allocation")
INSTANCE_EXISTS = protocol.need("reply.host.instance-already-exists")  # a second add of one instance (0.5.8's table)
# a pin the user's plugin bar does not accept: the bar's own refusal, which a lowered bar lifts
BAR_REFUSED = protocol.need("reply.plugin-hostd.pin-refused")
protocol.verify()
uri_word = zynthian_plugin_hostd_protocol.uri_word
# the states instance_info answers for an instance the daemon holds bypassed, in no worker
HELD = zynthian_plugin_hostd_protocol.instance_states()
HELD_REFUSED = HELD.need("refused")
GroupingReason = zynthian_plugin_hostd_protocol.GroupingReason

# ---- Placement: where a plugin runs, plugin-hostd's choice (auto) or the person's (own, chain, pool).
# The words are plugin-hostd's: the modes, add's place= key, the reasons and their separators from the installed protocol
# file (placement_words), each mode as the client names it (PlacementMode, generated from the domain); none is typed
# here. Only the card's titles and help are this UI's. An older plugin-hostd declares none: no Placement is offered and
# no place= is sent, as before.
PLACEMENT = zynthian_plugin_hostd_protocol.placement_words()
PLACEMENT_REFUSED = protocol.find("reply.plugin-hostd.placement-refused")  # None before plugin-hostd-protocol 0.22.2
NO_INSTANCE = protocol.find("reply.host.instance-non-exists")  # what a daemon that has place answers for no instance
try:
    from plugin_hostd_protocol import PlacementMode
except ImportError:  # a client before plugin-hostd-protocol 0.22.2
    PlacementMode = None
try:
    from plugin_hostd_protocol import PlacementReason
except ImportError:  # no reason words in the client: nothing is known to need isolation
    PlacementReason = None
if not PlacementMode or PLACEMENT_REFUSED is None:
    PLACEMENT = {}
PLACEMENT_CARD = {
    PlacementMode.AUTO: ("Auto (recommended)", "plugin-hostd decides from the plugin's qualification: its pin, whether it "
                         "needs isolation, and its cost. Decided again each time the snapshot is loaded."),
    PlacementMode.OWN: ("Alone", "A worker of its own: the safest; the most memory and context switches."),
    PlacementMode.CHAIN: ("In chain", "The chain's one shared worker, in signal order: the cheapest; one crash stops the "
                          "chain."),
    PlacementMode.POOL: ("Shared pool", "A worker shared with the chain's other pool plugins."),
} if PLACEMENT else {}
PLACE_WARNING = "Moving a running plugin restarts it: a short gap in its audio. Move it?"


def command(verb, *args):
    """The line of a command as plugin-hostd's client writes it from the protocol table: the verb, then each argument
    as the table types it (an integer, a number in the protocol's one spelling, a word quoted when it has to be)."""
    return protocol.client.encode(verb, args)


CHAIN_FALLBACK_CODES = _chain_fallback if protocol.loaded else ()
DESCRIPTOR_NONE = _descriptor_none if protocol.loaded else ()

_logged = set()


def log_once(key, msg, *args):
    if key not in _logged:
        _logged.add(key)
        logging.warning(msg, *args)


def refusal_text(e):
    """What a refusal says to the person: its owner's sentence with the words the reply carries past the code put in its
    places, in the order the sentence names them (a refused placement: REFUSED placement pool: plugin requires own
    (needs-isolation:2026-11-20).); the sentence and the words as they came when they do not fit."""
    sentence = protocol.sentence(e.code) or e.name
    detail = e.detail.split()
    places = re.findall(r"\{(\w+)\}", sentence)
    if places and len(places) == len(detail):
        return sentence.format(**dict(zip(places, detail)))
    return " ".join([sentence, *detail])


def placing():
    """Whether placements are offered and sent: the installed protocol declares them and the daemon has them."""
    return bool(PLACEMENT) and daemon.speaks_place()


def reason_text(reason):
    """One reason of a placement reply as the card shows it: the word, its value after it in brackets
    (needs-isolation:2026-11-20 is "needs-isolation (2026-11-20)")."""
    word, _, value = reason.partition(PLACEMENT.get("reason_value_separator", ":"))
    return f"{word} ({value})" if value else word


compare_declared = {}  # {the omx-panel command: (its slots, its ring's bound) or None}


RTA_HELP = {
    "post": "Show what this processor gives: its output's spectrum.",
    "pre": "Show what this processor is given: its input's spectrum.",
    "both": "Show the output filled and the input as a line over it.",
    "delta": "Show the input and the output as lines, the gap coloured where the output is louder or quieter.",
}
RTA_DRAW_HELP = {
    "bars": "Draw the spectrum as a bar per band.",
    "line": "Draw the spectrum as a line joining the band levels.",
}


def compare_declaration():
    """What omx-panel says of Compare (`omx-panel compare describe`): (the slots, the ring's bound), asked once per
    command. None without an omx-panel, or with one that does not say it (the reason logged once): then no Compare."""
    panel = shutil.which("omx-panel")
    if not panel:
        return None
    if panel not in compare_declared:
        try:
            out = subprocess.run([panel, "compare", "describe"], stdin=subprocess.DEVNULL, capture_output=True, text=True,
                                 check=True, timeout=30)
            said = json.loads(out.stdout)
            slots, bound = tuple(said["slots"]), int(said["ringBound"])
            if not slots or bound < 1 or not all(isinstance(slot, str) for slot in slots):
                raise ValueError(f"slots {slots!r}, ring bound {bound!r}")
            compare_declared[panel] = (slots, bound)
        except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as e:
            log_once(("compare describe", panel), "omx-panel compare describe failed (%s): no Compare", e)
            compare_declared[panel] = None
    return compare_declared[panel]


class plugin_hostd_error(Exception):
    """A negative reply, carrying its code and its name."""

    def __init__(self, code, line, word=None, position=None, detail=""):
        self.code = code
        self.word = word  # the error word of a session granted errors, reply.<group>.<reason>
        self.position = position  # the pair a bulk line was refused at, from 1
        self.detail = detail  # the words the refusal carries past its code (a refused placement's mode, required, reason)
        self.name = word or protocol.name(code)  # the word when the daemon says it, else the protocol file's name
        self.meaning = protocol.meaning(code)
        # whether the refusal says something of the plugin that stands until the catalogue is made again: not when the
        # protocol declares it transient (the next add may be taken), nor when it is the user's bar's own (lowered,
        # the plugin loads)
        self.marks_plugin = not protocol.transient(code) and code != BAR_REFUSED
        at = f" at {position}" if position else ""
        super().__init__(f"'{line}' => {self.name} ({code}){at}")


class plugin_hostd_down(Exception):
    """No daemon answers and none could be started."""


class plugin_hostd_waiting(Exception):
    """The daemon holds the plugin's instance bypassed, in no worker, until the plugin's check gives a verdict or the user
    approves the plugin: the daemon is up and the plugin is not loaded. The text is what the person reads;
    plugin-hostd-protocol declares the state (instance_info's no-verdict) and no sentence for it."""


WAITING_TEXT = ("This plugin has not been checked yet and is not loaded. Approve the plugin (plugin bar: Warn on crashes "
                "or Load all) to load it now, or add it again once its check is done.")


class plugin_hostd_timeout(Exception):
    """The daemon took longer than the timeout to answer."""


FAILURES = (plugin_hostd_error, plugin_hostd_down, plugin_hostd_timeout)


# ---- Protocol client: one NUL-terminated line out, one NUL-terminated reply back ----

HELLO = "hello 1 tags errors"  # protocol 0.3 of plugin-hostd-protocol: tags and error words; seq is for the feedback port
HELLO_EXTENSIONS = ("tags", "errors")


class plugin_hostd_feedback:
    """The daemon's feedback port, read by a thread of its own: the last value of each output a monitor_output asked
    for (a meter), by (instance, symbol). A daemon started with a feedback port serves no command until a client takes
    that port, so the command connection takes it as it opens; a daemon with none (one an older UI started) refuses it,
    and the panels then draw their meters' frames alone."""

    def __init__(self, port, host="127.0.0.1"):
        self.host = host
        self.port = port
        self.sock = None
        self.values = {}
        self.generation = 0  # one more for each connection: a monitor ends with the connection that set it
        self.on_event = None  # called (event, fields) for each event that says the placement changed, on the reader's thread
        self.on_closed = None  # called when the daemon closed the connection on us

    def connect(self):
        self.close()
        try:
            self.sock = socket.create_connection((self.host, self.port), timeout=1.0)
        except OSError as e:
            log_once("feedback", "plugin-hostd has no feedback port %s (%s): the panels' meters stand still", self.port, e)
            return
        self.generation += 1
        threading.Thread(target=self.read, args=(self.sock,), daemon=True, name="plugin-hostd feedback").start()

    @property
    def live(self):
        """Whether the daemon's feedback port is taken: events will arrive, so nothing needs to be polled."""
        return self.sock is not None

    def close(self):
        if self.sock:
            try:
                self.sock.close()
            except OSError:
                pass
        self.sock = None

    def read(self, sock):
        try:
            self.read_lines(sock)
        finally:
            if self.sock is sock:  # the daemon went, this connection was not replaced
                self.sock = None
                if self.on_closed:
                    self.on_closed()

    def read_lines(self, sock):
        buf = b""
        sock.settimeout(None)
        while True:
            try:
                chunk = sock.recv(4096)
            except OSError:
                return
            if not chunk:
                return
            buf += chunk
            *lines, buf = buf.split(b"\0")
            for line in lines:
                text = line.decode(errors="replace")
                out = panel_data.output_set(text, protocol.verb.output_set)
                if out:
                    self.values[out[:2]] = out[2]
                elif self.on_event:
                    event = placement.parse_event(text)
                    if event:
                        self.on_event(*event)


class plugin_hostd_client:

    def __init__(self, port, host="127.0.0.1"):
        self.host = host
        self.port = port
        self.feedback = plugin_hostd_feedback(port + 1, host)
        self.sock = None
        self.buf = b""
        self.version = None  # the protocol version the daemon answered hello with; None for a daemon that does not
        self.granted = ()  # the extensions it granted
        self.tag_count = 0

    def close(self):
        if self.sock:
            self.sock.close()
        self.sock = None
        self.feedback.close()
        self.buf = b""
        self.version = None
        self.granted = ()

    def read_line(self, line, deadline, timeout):
        """The next NUL-terminated reply, as text."""
        try:
            while b"\0" not in self.buf:
                left = deadline - time.monotonic()
                if left <= 0:
                    raise socket.timeout()
                self.sock.settimeout(left)
                chunk = self.sock.recv(4096)
                if not chunk:
                    raise ConnectionResetError("plugin-hostd closed the connection")
                self.buf += chunk
        except socket.timeout:
            # The reply may still come: drop the connection so it is never read as the next one
            self.close()
            raise plugin_hostd_timeout(f"'{line}' got no reply in {timeout}s")
        reply, _, self.buf = self.buf.partition(b"\0")
        return reply.decode(errors="replace")

    def exchange(self, line, timeout):
        """Send a line; the raw text of its reply. With tags granted the line carries a tag of its own and the
        replies of any other tag are dropped: they answer a request that nobody waits for any more."""
        deadline = time.monotonic() + timeout
        tag = None
        if "tags" in self.granted:
            self.tag_count += 1
            tag = f"@z{self.tag_count}"
        try:
            self.sock.settimeout(timeout)
            self.sock.sendall((f"{tag} {line}" if tag else line).encode() + b"\0")
            while True:
                reply = self.read_line(line, deadline, timeout)
                if tag is None:
                    return reply
                head, _, rest = reply.partition(" ")
                if head == tag:
                    return rest
                logging.debug(f"plugin-hostd reply '{reply[:64]}' is not for {tag}, dropped")
        except OSError:
            self.close()
            raise

    def hello(self):
        """Open the session: ask for the protocol 0.3 extensions. A daemon that does not know hello (not found, or
        the refusal of an invalid operation) is an older one, and the session stays as it was: no tags, no error words, no bulk verbs."""
        words = self.exchange(HELLO, TIMEOUT).split()
        if len(words) >= 3 and words[0] == "resp" and words[1] == "0" and words[2].isdigit():
            self.version = int(words[2])
            self.granted = tuple(w for w in words[3:] if w in HELLO_EXTENSIONS)

    def call(self, line, timeout=TIMEOUT):
        """Send a line, return (code, rest) or raise plugin_hostd_error for a negative code.
        A connection error is raised as OSError; a timeout as plugin_hostd_timeout."""
        try:
            if self.sock is None:
                self.sock = socket.create_connection((self.host, self.port), timeout=TIMEOUT)
                self.feedback.connect()
                self.hello()
            reply = self.exchange(line, timeout)
        except OSError:
            self.close()
            raise
        words = reply.split(" ", 2)
        if len(words) < 2 or words[0] != "resp":
            raise plugin_hostd_error(protocol.code("reply.host.invalid-operation"), f"{line} (reply '{reply[:64]}')")
        code = int(words[1])
        rest = words[2] if len(words) > 2 else ""
        if code < 0:
            # The daemon's word for the code, when it was granted errors; the pair a bulk line was refused at
            head, _, tail = rest.partition(" ")
            word = head if head.startswith("reply.") else None
            if word:
                rest = tail
            raise plugin_hostd_error(code, line, word, int(rest) if rest.isdigit() else None,
                                     "" if rest.isdigit() else rest)
        return code, rest


# ---- The daemon: started when none answers, reused when one does (a service, or another UI started it) ----

class plugin_hostd_daemon:

    def __init__(self, port=DEFAULT_PORT):
        self.client = plugin_hostd_client(port)
        self.lock = threading.RLock()  # the watch and the estimate ask from threads of their own, on the one connection
        self.start_script = START_SCRIPT
        self.conf = os.environ.get("ZYNTHIAN_PLUGIN_HOSTD_CONF",
                                   os.path.join(zynthian_engine.config_dir, "plugin-hostd.conf"))
        self.pid = None  # set only when this process started the daemon
        self.engines = {}  # instance number => engine
        self.runs = {}  # zynthian chain id => {run number: member instances}, see run_number
        self.chains = {}  # run number => member instances declared to the daemon
        self.chain_refused = {}  # run number => members the daemon refused to run together
        self.clients = {}  # run number => {member instance: jack client of the run's worker}
        self.plans = {}  # run number => member instances the daemon planned
        self.reasons = {}  # member instance => the reason word plan_get gave for it
        self.plan_verbs = None  # whether the daemon answers plan: None until it was asked
        self.grouping = None  # False once a plan came back with grouping-off; None while that is not known
        self.bulk_verbs = None  # whether the daemon answers param_get_many and param_set_many: False once it refused them
        self.estimate_verb = None  # whether the daemon answers estimate: False once it refused it, for the session
        self.chain_figures = {}  # zynthian chain id => (steps, rate, quantum, footer text) of the chain as it is
        self.asked_at = {}  # run number => when it was last refused, or planned with a reason that can change
        self.pending = {}  # zynthian chain id => chain whose runs wait for the end of a busy section, see sync_chain
        self.synced = {}  # zynthian chain id => chain whose runs were declared, read back by the watch
        self.watch = None  # the thread that reads the grouped workers back, see watch_workers
        self.placement = placement.placement_map()  # where the workers run what, read on demand, stale after an event
        self.moved = threading.Event()  # a feedback event said the placement changed: follow_daemon runs, see watch_workers
        self.client.feedback.on_event = lambda event, fields: placement_event(event, fields)
        self.client.feedback.on_closed = self.moved.set  # the watch falls back to its poll
        self.places = None  # whether this daemon has place (speaks_place); None until asked on this connection

    def identify(self):
        """True when a plugin-hostd answers on the port: mod-host refuses worker_list."""
        try:
            self.client.call(command("worker_list"))
            return True
        except plugin_hostd_error:
            self.client.close()
            raise plugin_hostd_down(f"something that is not plugin-hostd answers on port {self.client.port}")
        except (OSError, plugin_hostd_timeout):
            return False

    def ensure(self):
        if not protocol.loaded:
            raise plugin_hostd_down(protocol.failure)
        if self.identify():
            return
        port = self.client.port
        if not os.access(self.start_script, os.X_OK):
            raise plugin_hostd_down(f"no daemon on port {port} and {self.start_script} is not installed")
        # The script returns once the daemon prints the line it declares for ready, and prints its PID; it
        # prints none for a daemon that was already running, which is then not this process's to stop
        cmd = [self.start_script, str(port), str(self.client.feedback.port)]  # the meters come on the feedback port
        # with portable snapshot paths on, the data roots, so a plugin's own state names a sample by the token a
        # snapshot uses (the workers inherit the daemon's environment, and omx-clap-host's LV2 adapter reads them): a
        # moved root keeps the sample. Off, the daemon is started as before.
        env = dict(os.environ, PHD_CONF=self.conf, READY_TIMEOUT=str(int(START_TIMEOUT)))
        env.pop(portable_path.PATH_ROOTS_ENV, None)
        if portable_path.enabled():
            env[portable_path.PATH_ROOTS_ENV] = portable_path.path_roots_env()
        logging.info(f"Starting plugin-hostd: {' '.join(cmd)}")
        try:
            done = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, text=True, env=env,
                                  timeout=START_TIMEOUT + 5, start_new_session=True)
        except (OSError, subprocess.SubprocessError) as e:
            raise plugin_hostd_down(f"{' '.join(cmd)} failed: {e}")
        if done.returncode != 0:
            why = (done.stderr.strip().splitlines() or [f"exit code {done.returncode}"])[-1]
            raise plugin_hostd_down(f"{' '.join(cmd)} => {why}")
        pid = done.stdout.strip()
        self.pid = int(pid) if pid.isdigit() else None
        # The script prints its PID once the daemon's ready line is in its log, which can be a moment before the port
        # answers a connection; the add that follows must not meet a refusal in that moment (a snapshot restore at the
        # UI's start did, and left the plugin out of the chain)
        deadline = time.monotonic() + START_TIMEOUT
        while not self.identify():
            if time.monotonic() >= deadline:
                raise plugin_hostd_down(f"{' '.join(cmd)} started a daemon that does not answer on port {port}")
            time.sleep(0.1)

    def call(self, line, timeout=TIMEOUT):
        """One command; if the connection is gone, bring the daemon back, replay and send it again."""
        with self.lock:
            if self.client.sock is None:
                self.restore()
            try:
                return self.client.call(line, timeout)
            except OSError as e:
                logging.warning(f"plugin-hostd connection lost ({e}), restoring")
            self.restore()
            return self.client.call(line, timeout)

    def restore(self):
        self.client.close()
        self.ensure()
        self.identify()  # the connection, and its hello, before the replay chooses its lines
        self.runs = {}
        self.chains = {}
        self.chain_refused = {}
        self.clients = {}
        self.plans = {}
        self.reasons = {}
        self.asked_at = {}
        self.plan_verbs = None  # the daemon that came back may be another version, with another setting
        self.grouping = None
        self.bulk_verbs = None
        self.places = None
        self.placement.reset()
        for instance in sorted(self.engines):
            for line in self.engines[instance].replay_lines(self.bulk_ok()):
                try:
                    self.client.call(line, SLOW_TIMEOUT)
                except plugin_hostd_error as e:
                    if line.startswith("param_set_many "):
                        # All or nothing, and refused: the values go one by one, as an old daemon takes them
                        self.bulk_refused(e)
                        self.replay_each(instance)
                        continue
                    # An instance that outlived the connection has nothing to put back
                    outlived = e.code == INSTANCE_EXISTS
                    if not outlived:
                        logging.error(f"plugin-hostd replay => {e}")
                    if line.startswith("add ") or outlived:
                        break
        for chain_manager in {id(e.chain_manager): e.chain_manager for e in self.engines.values()}.values():
            for chain in list(chain_manager.chains.values()):
                sync_chain(chain)

    def replay_each(self, instance):
        for line in self.engines[instance].param_lines():
            try:
                self.client.call(line, SLOW_TIMEOUT)
            except plugin_hostd_error as e:
                logging.error(f"plugin-hostd replay => {e}")

    def bulk_ok(self):
        """True when param_get_many and param_set_many are worth asking: the daemon answered hello, so it is of
        protocol 0.3, and it has not refused them yet. An older daemon is never asked."""
        return self.client.version is not None and self.bulk_verbs is not False

    def bulk_refused(self, error):
        """A bulk line was refused. A refusal of the whole verb (an invalid operation, no pair named) means the daemon
        does not serve it, for the session; a refusal at a symbol or a pair is that line's own."""
        if error.code == protocol.code("reply.host.invalid-operation") and error.position is None:
            self.bulk_verbs = False

    def held_state(self, instance):
        """The state of an instance the daemon holds bypassed, in no worker, as instance_info answers it: a word of the
        protocol's instance_states, no-verdict while its plugin's check runs, refused once the check refused it. None
        when a worker holds it, the daemon does not answer, or the reply does not read."""
        try:
            reply = self.call(command("instance_info", instance))[1]
            state = protocol.client.read_reply(protocol.client.verb.instance_info, reply.split())["state"]
        except (OSError, AttributeError, zynthian_plugin_hostd_protocol.ProtocolError, KeyError, *FAILURES):
            return None
        return state if HELD.held(state) else None
    def speaks_place(self):
        """Whether the daemon has the placement the installed protocol declares (plugin-hostd 0.23.4 on). The protocol
        package can be newer than the daemon (plugin-hostd-protocol 0.22.2 beside plugin-hostd 0.22.5), and an older
        add takes place=auto for a JACK client name, so the daemon is asked once per connection: place on an instance
        no add made is answered instance-non-exists by a daemon that has the verb; anything else, resp 0 included (what
        plugin-hostd 0.22.5 answers, read on the Pi 2026-11-30), is one that has not."""
        if not PLACEMENT:
            return False
        if self.places is None:
            try:
                self.call(command("place", LAST_INSTANCE + 1, PlacementMode.AUTO))
                self.places = False  # plugin-hostd 0.22.5 answers resp 0 (measured on the Pi, 2026-11-30): not the verb
            except plugin_hostd_error as e:
                self.places = e.code == NO_INSTANCE
            except (OSError, plugin_hostd_down, plugin_hostd_timeout):
                return False
            if not self.places:
                log_once("no place", "plugin-hostd has no place: no placement is offered and the add is the line it was")
        return self.places

    def accept_below_bar(self, uri):
        """The user chose a plugin below our bar: tell the daemon it is the user's choice, so its add is taken. The one
        place that names the verb. A refusal is logged and the add goes on: if it is refused too, it says why."""
        try:
            self.call(command("pin_accept", uri_word(uri)))
        except plugin_hostd_error as e:
            logging.warning(f"plugin-hostd pin_accept {uri} => {e}")

    def revoke_below_bar(self, uri):
        """The bar is qualified only: take back the user's choice the daemon may keep of this plugin, from an earlier time
        under a lower bar (the daemon keeps it across restarts), so its pin is refused again and the add says why. The one
        place that names the verbs: pin_clear forgets the pin with the choice, so the pin file is read again (pin_reload) to
        put its refusal back. A refusal is logged and the add goes on."""
        try:
            self.call(command("pin_clear", uri_word(uri)))
            self.call(command("pin_reload"))
        except plugin_hostd_error as e:
            logging.warning(f"plugin-hostd pin_clear {uri} => {e}")

    def add(self, engine, uri, words=()):
        """Add the plugin under the first free instance number and register the engine. words: what follows the
        instance (engine.add_words: place=<mode> on a plugin-hostd that declares placement, else own for a plugin that
        runs in a worker of its own, or nothing). The placement and the reasons the reply names go to the engine
        (take_placement). A placement the qualification refuses (a safety conflict, a person's pool) is said on the card
        (engine.place_refusal) and the plugin is added as plugin-hostd decides, place=auto: reported, never dropped."""
        for instance in range(FIRST_INSTANCE, LAST_INSTANCE + 1):
            if instance not in self.engines:
                try:
                    rest = self.call(command("add", uri_word(uri), instance, *words), SLOW_TIMEOUT)[1]
                except plugin_hostd_error as e:
                    if e.code == INSTANCE_EXISTS:  # taken by another controller of this daemon
                        continue
                    if e.code != PLACEMENT_REFUSED or not PLACEMENT:
                        raise
                    engine.place_refusal = refusal_text(e)
                    logging.warning("plugin-hostd add %s => %s: added as plugin-hostd decides", uri, engine.place_refusal)
                    words = [PLACEMENT["place_key"] + PlacementMode.AUTO]
                    rest = self.call(command("add", uri_word(uri), instance, *words), SLOW_TIMEOUT)[1]
                self.engines[instance] = engine
                if PLACEMENT and any(w.startswith(PLACEMENT["place_key"]) for w in words):
                    engine.take_placement(rest.split())  # resp <instance> <placement> <reasons>: code is the instance
                return instance
        raise plugin_hostd_error(protocol.code("reply.host.memory-allocation"), f"add {uri}")

    def remove(self, instance):
        with self.lock:
            self.engines.pop(instance, None)
            self.reasons.pop(instance, None)
            try:
                self.client.call(command("remove", instance))
            except (plugin_hostd_error, plugin_hostd_timeout, OSError) as e:
                logging.warning(f"plugin-hostd remove {instance} => {e}")
            if not self.engines:
                # The daemon serves one controller at a time: let another one in
                self.stop() if self.pid else self.client.close()

    def stop(self):
        """Stop the daemon, only if this process started it."""
        if not self.pid:
            return
        try:
            self.client.call(command("quit"), 2.0)
        except (OSError, *FAILURES):
            pass
        self.client.close()
        for sig in (signal.SIGTERM, signal.SIGKILL):
            if self.wait_gone(5.0):
                break
            try:
                os.kill(self.pid, sig)
            except OSError:
                break
        self.pid = None

    def wait_gone(self, timeout):
        """True once the daemon's process is gone: it is not this process's child, so it is polled."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                os.kill(self.pid, 0)
            except ProcessLookupError:
                return True
            except OSError:
                return False
            time.sleep(0.05)
        return False


daemon = plugin_hostd_daemon()


def worker_record(record):
    """One record of worker_list, <worker>:<pid>:<row>:<state>:<core>:<pool>:<place>:<instance>,... : (worker, row,
    state, place, key, members), the fields where plugin-hostd-protocol 0.5.8 declares them. The place is the word the
    daemon wrote (own, chain, pack, pool, or one this code does not know yet), its key (chain:<n>, pack:<k>) the number
    after it. A record of an older daemon, with fewer fields before the place, is read from the end: own or
    chain:<number>."""
    w = placement.parse_worker(record)
    if w:
        return (w.name, w.row, w.state, w.place, w.key, w.members)
    fields = record.split(":")
    if len(fields) < 5:
        return None
    chained = len(fields) >= 7 and fields[-3] == "chain"
    return (fields[0], fields[2], fields[3], "chain" if chained else fields[-2], fields[-2] if chained else None,
            [int(i) for i in fields[-1].split(",") if i.isdigit()])


def head_client(members):
    """{member: jack client} when the graph agrees that a worker runs these members as the one client of the first:
    no other member has a port left. A worker that refused to run them as one keeps a client per member, which the
    daemon may not say, and then {}: each member keeps its own, and the chain's routes connect them in order."""
    try:
        if any(zynautoconnect.get_ports(f"^{daemon.engines[i].jackname}:") for i in members[1:]):
            log_once(("clients", tuple(members)), "plugin-hostd: members %s of one worker keep their own clients", members)
            return {}
    except Exception as e:
        logging.debug(f"plugin-hostd client of {members} not read from the graph => {e}")
    return {i: daemon.engines[members[0]].jackname for i in members}


def rta_sharing(processor):
    """The instances run as `processor`'s jack client, in chain order (the order its worker runs them: the members
    lists clients are made from are the chain's); [its instance] for a client of its own. The RTA's taps read it
    (zynthian_omx_panel_data.rta_taps): only the first member answers PRE and only the last POST."""
    client = processor.get_jackname()
    shared = [i for i, c in daemon.clients.get(processor.chain_id, {}).items() if c == client]
    return shared or [processor.engine.instance]


def chain_clients(chain_id):
    """The jack client of each member the daemon's worker for this chain runs as one client, as the daemon
    says it: chain_get names the worker and the members it runs, worker_list the row of that worker.
    {} when the worker is not up, runs another row, or the daemon cannot say; a member it does not run
    (quarantined) keeps a client of its own."""
    try:
        worker, running = daemon.call(command("chain_get", chain_id))[1].split()[0:3:2]
        records = daemon.call(command("worker_list"))[1].split()
    except (OSError, ValueError, *FAILURES) as e:
        logging.debug(f"plugin-hostd chain {chain_id} read back => {e}")
        return {}
    for record in filter(None, map(worker_record, records)):
        if record[0] == worker and record[3] == "chain" and record[4] == str(chain_id):
            if record[1] not in ONE_CLIENT_ROWS or record[2] != "up":
                return {}
            members = [int(i) for i in running.split(",") if i.isdigit()]
            if members and all(i in daemon.engines for i in members):
                return head_client(members)
    return {}


class member_info:
    """What signal_steps needs of a member beyond its value. notes: the plugin takes notes, and heads its run, since a
    worker's one client reads MIDI for the run's head only (omx-clap docs/chain.md: notes to a member go through
    its ring, not through JACK, and Zynthian routes a chain's MIDI to each processor's client). widths: its main audio
    input and output channels, None when not known: a worker runs a chain only of members whose input and output are
    as wide as the head's output (omx-clap's chain library refuses any other, OMX_CLAP_CHAIN_ERR_WIDTH), so a run
    ends where the width changes, a stereo effect after a mono one; a mono effect after a stereo one joins it only with
    a worker that runs it (mono_in_stereo)."""
    __slots__ = ("value", "notes", "widths")

    def __init__(self, value, notes=False, widths=None):
        self.value, self.notes, self.widths = value, notes, widths


def unwrap(member):
    return member.value if isinstance(member, member_info) else member


MONO_IN_STEREO = (0, 26, 1)  # the omx-clap-host that runs it, for a worker that declares nothing
mono_in_stereo_cache = {}  # worker binary => whether it does


def worker_says(worker, option):
    """What the worker prints for an option, "" when it does not answer it."""
    try:
        out = subprocess.run([worker, option], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return ""
    return out.stdout if out.returncode == 0 else ""


def clap_worker():
    """The worker program the daemon runs a CLAP chain with: the default of its configuration's clap_host, as the
    daemon's installed protocol file declares it; None without that file."""
    return zynthian_plugin_hostd_protocol.config_default("clap_host")


def mono_in_stereo(worker=None):
    """Detect once whether the installed worker (clap_worker() by default) runs a member of 1 channel in and out inside
    a stereo chain, its input the sum of both channels and its output given to both, the way zynautoconnect wires a
    mono plugin between stereo ones. The worker's --capabilities says it; a worker whose --help lists no such option is
    judged by its version. An older worker refuses that chain (OMX_CLAP_CHAIN_ERR_WIDTH); no worker named is a no."""
    worker = worker or clap_worker()
    if not worker:
        return False
    if worker not in mono_in_stereo_cache:
        # an omx-clap-host older than the option warns, says 0 and starts a host: asked only when --help lists it
        declared = worker_says(worker, "--capabilities") if "--capabilities" in worker_says(worker, "--help") else ""
        if declared:
            mono_in_stereo_cache[worker] = "mono_in_stereo" in declared.split()
        else:
            found = re.search(r"(\d+)\.(\d+)\.(\d+)", worker_says(worker, "--version"))
            mono_in_stereo_cache[worker] = bool(found) and tuple(int(n) for n in found.groups()) >= MONO_IN_STEREO
    return mono_in_stereo_cache[worker]


def joins(run, member):
    """Whether a member may join the run in hand: it takes no notes, and its widths match the head's output, or it is
    mono under a stereo head and the worker runs that (mono_in_stereo)."""
    if not isinstance(member, member_info):
        return True
    if member.notes:
        return False
    head = run[0] if run else None
    if member.widths is None or not isinstance(head, member_info) or head.widths is None:
        return True
    if member.widths[0] == member.widths[1] == head.widths[1]:
        return True
    return member.widths == (1, 1) and head.widths[1] == 2 and mono_in_stereo()


def signal_steps(slots):
    """The chain's plugin-hostd members in signal order, as the steps a signal takes. A slot is a list of members, None
    for a processor of something else. A step is a tuple of parallel branches, a branch a tuple of members in series.
    A slot of one member extends the run in hand, since a worker runs a chain in series in one JACK client; a slot of
    several is parallel, so each of its members is a branch alone; any slot that holds something else ends the run,
    since the signal has to go through that processor (the mixer strip, a jalv plugin) on its way to the next member."""
    steps, run = [], []
    for slot in slots:
        if len(slot) == 1 and slot[0] is not None:
            if run and not joins(run, slot[0]):  # it takes notes, or its width changes: it heads a run of its own
                steps.append(tuple([tuple(unwrap(m) for m in run)]))
                run = []
            run.append(slot[0])
            continue
        if run:
            steps.append(tuple([tuple(unwrap(m) for m in run)]))
            run = []
        branches = tuple((unwrap(member),) for member in slot if member is not None)
        if branches:
            steps.append(branches)
    if run:
        steps.append(tuple([tuple(unwrap(m) for m in run)]))
    return steps


def audio_path_slots(chain):
    """The slots a chain's signal goes through: the chain's graph takes its source from the last synth slot."""
    return chain.synth_slots[-1:] + chain.audio_slots


def member_of(p, value):
    """What signal_steps is given for a processor: None for one of another engine, else the value with what decides
    the runs it may join (member_info). A plugin below our bar keeps its worker of its own: it joins no run."""
    if not isinstance(p.engine, zynthian_engine_plugin_hostd) or value is None or p.engine.runs_apart():
        return None
    return member_info(value, p.engine.takes_notes(), p.engine.main_widths())


def chain_steps(chain):
    """signal_steps of a zynthian chain, of the plugin refs of its plugin-hostd members."""
    return signal_steps([[member_of(p, getattr(p.engine, "plugin_uri", None)) for p in slot]
                         for slot in audio_path_slots(chain)])


def menu_refs(chain, eng_code, info, replacing=None):
    """The steps to ask the estimate for while a row of the plugin menu is highlighted: the chain's with the row's
    plugin in the place the chain options give it, in the slot of the processor being replaced, else before the mixer
    strip for an effect, and first for anything else; [] for a row the daemon does not run, or when it has no ref."""
    if eng_code.split("/")[0] != "PH" or not info.get("URL"):
        return []
    slots = [[info["URL"] if p is replacing else p.engine.plugin_uri if isinstance(p.engine, zynthian_engine_plugin_hostd)
              else None for p in slot] for slot in (audio_path_slots(chain) if chain else ())]
    if replacing is None or not any(info["URL"] in slot for slot in slots):
        at = 0
        if info.get("TYPE") == "Audio Effect":
            strips = [i for i, slot in enumerate(audio_path_slots(chain) if chain else ())
                      if slot and slot[0].eng_code in ("MI", "MR")]
            at = strips[0] if strips else len(slots)
        slots.insert(at, [info["URL"]])
    return signal_steps(slots)


def estimate(rate, quantum, refs):
    """The daemon's figures for a chain of these plugin refs at this rate and quantum, from its qualification
    records, as plugin-hostd's client reads them (read_estimate). estimate_unavailable once the daemon has refused the verb as
    mod-host does, and for the rest of the session, so it is not asked again; a refusal of the question itself
    (a plugin it does not know) is a plugin_hostd_error, and no figure."""
    if daemon.estimate_verb is False:
        raise zynthian_plugin_hostd_estimate.estimate_unavailable()
    try:
        reply = daemon.call(command("estimate", rate, quantum, *(uri_word(r) for r in refs)))[1]
    except plugin_hostd_error as e:
        if e.code == protocol.code("reply.host.invalid-operation"):
            daemon.estimate_verb = False
            logging.warning("plugin-hostd does not answer estimate: no chain figures this session")
            raise zynthian_plugin_hostd_estimate.estimate_unavailable()
        raise
    daemon.estimate_verb = True
    return protocol.client.read_estimate(reply.split())


def estimate_steps(rate, quantum, steps):
    """The figures of a chain as signal_steps gives it, one estimate for each branch: a branch is what one worker
    runs. Latency adds along the steps, and a step takes its longest branch; everything else adds up. A member the
    records lack is named by its place among all of them. The figures by the names read_estimate gives them."""
    total = {"latency_frames": 0, "cpu_percent": 0.0, "ram_bytes": 0, "workers": 0, "unknown_count": 0, "members": []}
    place = 0
    for step in steps:
        longest = 0
        for branch in step:
            est = estimate(rate, quantum, branch)
            longest = max(longest, est["latency_frames"])
            total["cpu_percent"] += est["cpu_percent"]
            total["ram_bytes"] = None if total["ram_bytes"] is None or est["ram_bytes"] is None \
                else total["ram_bytes"] + est["ram_bytes"]
            total["workers"] += est["workers"]
            total["unknown_count"] += est["unknown_count"]
            total["members"] += [{**m, "member": place + m["member"]} for m in est["members"]]
            place += len(branch)
        total["latency_frames"] += longest
    return total


def audio_format(state_manager):
    """(rate, quantum) of the audio device, None when it does not say integers."""
    try:
        rate, quantum = state_manager.get_jackd_samplerate(), state_manager.get_jackd_blocksize()
    except Exception:
        return None
    return (rate, quantum) if isinstance(rate, int) and isinstance(quantum, int) else None


def figure_chain(chain, state_manager):
    """Ask, off the caller's thread, for the figures of the chain as it is: they are in daemon.chain_figures
    when the answer is there. The chain view shows them."""
    steps, fmt = chain_steps(chain), audio_format(state_manager)
    if not steps or fmt is None or daemon.estimate_verb is False:
        daemon.chain_figures.pop(chain.chain_id, None)
        return
    if daemon.chain_figures.get(chain.chain_id, (None,))[0:3] == (steps, *fmt):
        return

    def ask():
        try:
            text = zynthian_plugin_hostd_estimate.footer(estimate_steps(fmt[0], fmt[1], steps))
        except Exception as e:
            logging.debug(f"plugin-hostd estimate of chain {chain.chain_id} => {e}")
            return
        if chain_steps(chain) == steps:  # the chain has not moved on since the question
            daemon.chain_figures[chain.chain_id] = (steps, fmt[0], fmt[1], text)
    threading.Thread(target=ask, daemon=True).start()


def busy(chain):
    """Whether a busy section of the state manager is running (a snapshot load, an add, a removal): the runs are then
    declared once, when it ends (flush_pending)."""
    for slot in chain.synth_slots + chain.audio_slots:
        for p in slot:
            if isinstance(p.engine, zynthian_engine_plugin_hostd):
                return getattr(p.engine.state_manager, "is_busy", lambda: False)() is True
    return False


def sync_chain(chain):
    """Run each serial run of the plugin-hostd members of a zynthian chain in one worker, in signal order, then give
    each processor the jack client it has now: its run's for the members a worker runs as one client, the client of
    its instance for every other.
    Called from the chain's graph rebuild, so after insert, remove, swap and nudge. Inside a busy section the daemon is
    not asked: the chain waits for its end (flush_pending), so a snapshot load or an edit of several steps declares
    each run once, and a removed member is gone from the daemon before its run is declared without it (else its
    worker would be spawned for it alone, just to be removed)."""
    if busy(chain):
        daemon.pending[chain.chain_id] = chain
    else:
        daemon.pending.pop(chain.chain_id, None)
        declare_chain(chain)
        daemon.synced[chain.chain_id] = chain
        ensure_watch()
    apply_clients(chain)


def apply_clients(chain):
    """Give each plugin-hostd processor of the chain its jack client; True when one of them changed."""
    clients = {}
    for number in daemon.runs.get(chain.chain_id, ()):
        clients.update(daemon.clients.get(number, {}))
    engines, changed = [], False
    for slot in chain.synth_slots + chain.audio_slots:
        for p in slot:
            if isinstance(p.engine, zynthian_engine_plugin_hostd) and p.engine.instance is not None:
                jackname = clients.get(p.engine.instance, p.engine.jackname)
                changed |= p.jackname != jackname
                p.jackname = jackname
                engines.append(p.engine)
    if engines:
        figure_chain(chain, engines[0].state_manager)
    else:
        daemon.chain_figures.pop(chain.chain_id, None)
    return changed


def flush_pending(state=None, **kw):
    """The end of a busy section (zynsigman SS_BUSY, state False): declare the chains that waited, and rebuild the
    graph of every one whose clients changed so that its routes and autoconnect follow."""
    if state is not False or not daemon.pending:
        return
    chains, daemon.pending = list(daemon.pending.values()), {}
    rebuilt = False
    for chain in chains:
        declare_chain(chain)
        daemon.synced[chain.chain_id] = chain
        if apply_clients(chain):
            chain.rebuild_audio_graph()
            rebuilt = True
    ensure_watch()
    if rebuilt:
        zynautoconnect.request_audio_connect(True)
        zynautoconnect.request_midi_connect(True)


zynsigman.register(zynsigman.S_STATE_MAN, zynsigman.SS_BUSY, flush_pending)


def ensure_watch():
    if daemon.runs and (daemon.watch is None or not daemon.watch.is_alive()):
        daemon.watch = threading.Thread(target=watch_workers, name="plugin-hostd watch", daemon=True)
        daemon.watch.start()


def watch_workers():
    """Follow the daemon while there are grouped workers (follow_daemon). With the daemon's feedback port taken the
    feedback events say when a worker died, came back or was quarantined, so nothing is asked in between: the thread
    waits for one. Without a feedback port (a daemon an older UI started) it reads the workers back every WATCH_S."""
    watched = daemon
    while watched is daemon and watched.runs:
        if watched.client.feedback.live:
            watched.moved.wait()
        else:
            watched.moved.wait(WATCH_S)
        watched.moved.clear()
        if watched is daemon and watched.runs:
            follow_daemon()


def placement_event(event, fields):
    """A feedback event that says the placement changed, on the feedback reader's thread: the map is stale, the watch
    follows the daemon, and what shows the placement is told. Nothing is asked of the daemon here."""
    logging.debug("plugin-hostd %s %s", event, " ".join(fields))
    daemon.placement.invalidate()
    daemon.moved.set()
    zynsigman.send_queued(zynsigman.S_PLUGIN_HOSTD, zynsigman.SS_PLUGIN_HOSTD_PLACEMENT, event=event, fields=fields)


def placement_ask(verb, *args):
    """The words after resp <n> of a reply to the placement reader, or None when the daemon refuses it or is not there.
    A verb the installed client has no form for (plan_get with no chain, before its table has it) is written bare."""
    try:
        try:
            line = command(verb, *args)
        except ValueError:  # ProtocolError: the client's table has no such form yet (plan_get with no chain)
            if args:
                raise
            line = verb
        return daemon.call(line)[1].split()
    except (OSError, ValueError, *FAILURES):
        return None


def read_placement(force=False):
    """The placement map, read from the daemon when it is stale (an event, or never read) or `force`."""
    if force or daemon.placement.stale:
        daemon.placement.read(placement_ask)
    return daemon.placement


def placement_shown():
    """Whether the placement is offered: a plugin-hostd with `place` is there. Hidden, never an error, otherwise (mod-host,
    no daemon, a daemon before place)."""
    return bool(placing() and read_placement().shown())


def placement_members(chain):
    """[(instance, processor)] of the chain's plugin-hostd members in signal order."""
    return [(p.engine.instance, p) for slot in chain.synth_slots + chain.audio_slots for p in slot
            if isinstance(p.engine, zynthian_engine_plugin_hostd) and p.engine.instance is not None]


def instance_chain(instance):
    """The zynthian chain of an instance this UI owns, None for one it does not."""
    engine = daemon.engines.get(instance)
    return next((p.chain_id for p in (engine.processors if engine else ()) if p.chain_id is not None), None)


def chain_placement(chain):
    """([groups], {instance: display name}) of the workers that run the chain's plugin-hostd members, read from the
    daemon when an event made the last reading stale. Nothing ([], {}) when there is no member, or no plugin-hostd with
    place: the feature is hidden, never an error."""
    members = placement_members(chain)
    if not members or not placement_shown():
        return [], {}
    run_of = {i: number for number, run in daemon.runs.get(chain.chain_id, {}).items() for i in run}
    groups = placement.chain_groups(daemon.placement, [i for i, _ in members], instance_chain, run_of)
    return groups, {i: p.get_name() for i, p in members}


def mixer_overlay(chains):
    """{chain id: overlay} for the chains of the mixer that the Workers band marks (a shared worker, or a plan that is not
    what runs). {} with no plugin-hostd member among the chains, or no plugin-hostd with place: nothing is asked then."""
    members = {c.chain_id: [i for i, _ in placement_members(c)] for c in chains}
    members = {k: v for k, v in members.items() if v}
    if not members or not placement_shown():
        return {}
    runs_of = {cid: {i: number for number, run in daemon.runs.get(cid, {}).items() for i in run} for cid in members}
    return placement.band_plan(daemon.placement, members, instance_chain, runs_of)


def chain_process(chain):
    """How the chain's plugin-hostd members stand on running in a process of their own: (state, members) with the state
    `chain` (every member that may share a worker requests chain), `auto` (none requests anything) or `mixed` (placed one
    by one in processor options), derived from the members' requests and replies, never stored. None when the action is
    not offered: no member, no place, or no member the qualification lets share."""
    members = [p.engine for _, p in placement_members(chain)]
    sharing = [e for e in members if e.may_share()]
    if not sharing or not placement_shown():
        return None
    asked = {e.place_request for e in sharing}
    state = "chain" if asked == {PlacementMode.CHAIN} else "auto" if asked == {None} else "mixed"
    return state, members


def set_chain_process(chain, own):
    """Put the chain in a process of its own (place <i> chain to every plugin-hostd member in signal order), or give it
    back to the planner (place <i> auto). A member whose qualification forbids chain stays alone and is not a failure of
    the action; any other refusal is told by name. The sentence the screen shows."""
    state = chain_process(chain)
    if state is None:
        return "Nothing to place: no plugin-hostd worker for this chain"
    mode = PlacementMode.CHAIN if own else PlacementMode.AUTO
    alone, failed = [], []
    for _, p in placement_members(chain):
        engine = p.engine
        if own and engine.runs_apart() and engine.placement != "own":
            # alone or in the pool by the person's choice: it is in no rack, which chain needs; auto puts it back in the plan
            engine.place(PlacementMode.AUTO)
        failure = engine.place(mode)
        if failure and own and not engine.may_share():
            alone.append(p.get_name())
        elif failure:
            failed.append(f"{p.get_name()}: {failure}")
    text = "Chain in its own process" if own else "Back to plugin-hostd's decision"
    if alone:
        text += "; " + ", ".join(alone) + (" stays" if len(alone) == 1 else " stay") + " alone (needs isolation)"
    if failed:
        text += "\n" + "\n".join(failed)
    return text


def workers_row(chain, chars=None):
    """(the row as chain options shows it, the whole text for its tooltip) or None: `Workers 2: gate+amp+cab · delay`."""
    groups, names = chain_placement(chain)
    if not groups:
        return None

    def name(i):
        return names.get(i, str(i))
    return placement.workers_row(groups, name, chars), placement.workers_row(groups, name)


def worker_reasons(chain, g, names, dropped=()):
    """What a long-press on a worker row says: for each member of the chain in it the daemon's sentence for its plan
    reason (plan_get <run>) and what its rack asked against what runs (rack_get <run>), then the placement the last add
    or place answered; what the row had no room for."""
    runs = {i: number for number, run in daemon.runs.get(chain.chain_id, {}).items() for i in run}
    details = {}
    lines = []
    for i in g.members:
        number = runs.get(i)
        if number is not None and number not in details:
            details[number] = placement.chain_detail(placement_ask, protocol.client.read_plan_get, number)
        detail = details.get(number, {"reasons": {}, "rack": None})
        reason = detail["reasons"].get(i) or daemon.reasons.get(i)
        lines.append(f"{names.get(i, i)}: " + (zynthian_plugin_hostd_grouping.text(reason, protocol.name) if reason
                                                else "no reason to be alone"))
        rack = dict((m[0], m[1:]) for m in (detail["rack"] or ("", []))[1])
        if i in rack and rack[i][0]:
            lines.append(f"  asked {rack[i][0]}, runs {rack[i][1] or '-'}")
        engine = daemon.engines.get(i)
        said = engine.placement_text() if engine else None
        if said:
            lines.append("  " + said.replace("\n", "\n  "))
    if g.others:
        lines.append(f"Shared with chains {placement.chain_ids(g.others)}")
    if dropped:
        lines.append("Not shown for want of room: " + ", ".join(dropped))
    return "\n".join(lines)


def follow_daemon():
    """A member the daemon quarantined after a crash, or a run it planned again by itself, leaves the clients Zynthian
    routes by out of date: the chain's graph is rebuilt, so that a member that runs in a worker of its own is routed
    through its own client again."""
    for chain_id, chain in list(daemon.synced.items()):
        if chain_id in daemon.pending or chain_id not in daemon.runs:
            continue
        try:
            now = {number: read_clients(number) for number in daemon.runs[chain_id]}
        except Exception as e:
            logging.debug(f"plugin-hostd watch of chain {chain_id} => {e}")
            continue
        if all(now[number] == daemon.clients.get(number, {}) for number in now):
            continue
        logging.info("plugin-hostd moved members of chain %s: its routes follow", chain_id)
        daemon.clients.update(now)
        if apply_clients(chain):
            chain.rebuild_audio_graph()
            zynautoconnect.request_audio_connect(True)


def read_clients(number):
    """The clients of a run as the daemon and the graph say they are now: a plan's segments, or a declared chain."""
    if number in daemon.plans:
        try:
            segments = protocol.client.read_plan_get(daemon.call(command("plan_get", number))[1].split())["segments"]
        except (OSError, ValueError, *FAILURES):
            return daemon.clients.get(number, {})
        return segment_clients(number, segments)
    if number in daemon.chains:
        return chain_clients(number)
    return {}


def serial_runs(chain):
    """The runs of two or more plugin-hostd instances of a zynthian chain that may share a worker, each in signal
    order: signal_steps says which. A member of a parallel slot, or one with nothing in series beside it, is in none
    and has a worker of its own."""
    steps = signal_steps([[member_of(p, getattr(p.engine, "instance", None)) for p in slot]
                          for slot in audio_path_slots(chain)])
    return [branch for step in steps for branch in step if len(branch) > 1]


def run_number(chain_id, k):
    """The number the daemon knows run k of a zynthian chain by: the chain's own for the first, and above every chain
    id for the others (a chain id fits a byte, chain_manager's MIDI learn table packs it in one)."""
    return chain_id if k == 0 else (chain_id + 1) * RUN_NUMBERS + k


def declare_chain(chain):
    """Hand each serial run of the chain to the daemon. A number whose members now belong to another run is cleared
    first: the daemon refuses a member that another chain holds."""
    chain_id = chain.chain_id
    wanted = stable_numbers(chain_id, serial_runs(chain), daemon.runs.get(chain_id, {}))
    for number, members in daemon.runs.get(chain_id, {}).items():
        if number not in wanted or any(set(members) & set(other) for n, other in wanted.items() if n != number):
            declare_run(number, ())
    for number, members in wanted.items():
        declare_run(number, members)
    if wanted:
        daemon.runs[chain_id] = wanted
    else:
        daemon.runs.pop(chain_id, None)


def stable_numbers(chain_id, runs, before):
    """{number: members} for the chain's runs: a run keeps the number of the run it shares most members with, so an
    edit elsewhere in the chain leaves its worker alone; a run that shares none takes the lowest free number."""
    wanted, left = {}, []
    for members in runs:
        best = max((n for n in before if n not in wanted and set(before[n]) & set(members)),
                   key=lambda n: len(set(before[n]) & set(members)), default=None)
        if best is None:
            left.append(members)
        else:
            wanted[best] = members
    k = 0
    for members in left:
        while run_number(chain_id, k) in wanted or run_number(chain_id, k) in before:
            k += 1
        wanted[run_number(chain_id, k)] = members
    return wanted


def declare_run(number, members):
    """Hand a run's members to the daemon: to its planner, which decides what runs together, or, for a
    daemon that has no plan verb or has grouping off, as one chain, the way plugin-hostd 0.12 took them."""
    if daemon.plan_verbs is not False and daemon.grouping is not False:
        if plan_chain(number, members):
            return
    if daemon.plan_verbs is False:
        # a daemon with no planner (plugin-hostd 0.12) has no grouping setting either: chain is its only way
        declare_whole_chain(number, members)
        return
    # the daemon has grouping off: nothing runs together, and a run declared before (a daemon restarted with the
    # setting changed comes back through restore, which forgets them) is let go
    declare_whole_chain(number, ())


def declare_whole_chain(chain_id, members):
    if not members:
        daemon.chain_refused.pop(chain_id, None)
        daemon.asked_at.pop(chain_id, None)
    if daemon.chains.get(chain_id, ()) == members:
        return
    if daemon.chain_refused.get(chain_id) == members and not due(chain_id):
        return
    try:
        if members:
            daemon.call(command("chain", chain_id, *members), SLOW_TIMEOUT)
            daemon.chains[chain_id] = members
            daemon.chain_refused.pop(chain_id, None)
            daemon.clients[chain_id] = chain_clients(chain_id)
            return
    except plugin_hostd_error as e:
        if e.code not in CHAIN_FALLBACK_CODES:
            logging.error(f"plugin-hostd chain {chain_id} => {e}")
            return
        log_once(("chain", chain_id), "plugin-hostd runs chain %s in separate workers: %s", chain_id, e.name)
        daemon.chain_refused[chain_id] = members
        daemon.asked_at[chain_id] = time.monotonic()
    except (plugin_hostd_down, plugin_hostd_timeout) as e:
        logging.error(f"plugin-hostd chain {chain_id} => {e}")
        return
    daemon.clients.pop(chain_id, None)
    if daemon.chains.pop(chain_id, None):
        try:
            daemon.call(command("chain_clear", chain_id))
        except (OSError, *FAILURES) as e:
            logging.debug(f"plugin-hostd chain_clear {chain_id} => {e}")


def due(number):
    """Whether a run that was refused, or planned alone for a reason that can change, is to be asked again."""
    asked = daemon.asked_at.get(number)
    return asked is not None and time.monotonic() - asked >= RETRY_S


# ---- The plan: the daemon says which of the members run together ----

def plan_answered():
    """False when the daemon does not know the plan verbs, asked with a read that a daemon which has
    them answers: plan_get of a chain nobody planned is the daemon's no-such-plan refusal, a daemon without them
    refuses the verb as mod-host does."""
    try:
        daemon.call(command("plan_get", 0))
    except plugin_hostd_error as e:
        return e.code != protocol.code("reply.host.invalid-operation")
    except (OSError, plugin_hostd_down, plugin_hostd_timeout):
        return True
    return True


def forget_plan(chain_id):
    """Every member of the chain back in a worker of its own, and nothing left of what was said of it."""
    for instance in daemon.plans.pop(chain_id, ()):
        daemon.reasons.pop(instance, None)
    daemon.clients.pop(chain_id, None)


def clear_plan(chain_id):
    try:
        daemon.call(command("plan_clear", chain_id))
    except (OSError, *FAILURES) as e:
        logging.debug(f"plugin-hostd plan_clear {chain_id} => {e}")


def segment_clients(chain_id, segments):
    """{member: jack client} for the members of the segments whose worker is one client: worker_list names the
    worker of segment k as place chain:<chain>.<k> and its row; the head of the members it runs gives the client.
    A member that has a worker of its own (quarantined out of its segment) keeps its own."""
    try:
        records = daemon.call(command("worker_list"))[1].split()
    except (OSError, *FAILURES) as e:
        logging.debug(f"plugin-hostd chain {chain_id} read back => {e}")
        return {}
    workers = list(filter(None, map(worker_record, records)))
    alone = {i for w in workers if w[3] == "own" for i in w[5]}
    clients = {}
    for _, row, state, place, number, members in workers:
        if place != "chain" or row not in ONE_CLIENT_ROWS or state != "up":
            continue
        owner, _, k = number.partition(".")
        if owner != str(chain_id) or not k.isdigit() or int(k) >= len(segments):
            continue
        running = [i for i in members if i not in alone]
        if running and all(i in daemon.engines for i in running):
            clients.update(head_client(running))
    return clients


def plan_chain(chain_id, members):
    """Plan the chain. False when the daemon cannot plan (no plan verb, or grouping off), and the chain is
    then declared whole; True when the plan is the daemon's answer and has been taken."""
    if members == daemon.plans.get(chain_id, ()) and not due(chain_id):
        return True
    if not members:
        daemon.asked_at.pop(chain_id, None)
        if chain_id in daemon.plans:
            clear_plan(chain_id)
        forget_plan(chain_id)
        return True
    if daemon.chains.get(chain_id):  # a chain of the same number the controller declared before
        declare_whole_chain(chain_id, ())
    try:
        reply = daemon.call(command("plan", chain_id, *members), SLOW_TIMEOUT)[1]
        segments = protocol.client.read_plan(reply.split())["segments"]
    except plugin_hostd_error as e:
        if e.code == protocol.code("reply.host.invalid-operation") and not plan_answered():
            daemon.plan_verbs = False
            logging.warning("plugin-hostd does not answer plan: chain %s runs as one chain, as plugin-hostd 0.12 does",
                            chain_id)
            return False
        return plan_refused(chain_id, members, e)
    except (plugin_hostd_down, plugin_hostd_timeout, ValueError) as e:
        logging.error(f"plugin-hostd plan {chain_id} => {e}")
        return True
    daemon.plan_verbs = True
    try:
        read = protocol.client.read_plan_get(daemon.call(command("plan_get", chain_id))[1].split())["reasons"]
    except (OSError, ValueError, *FAILURES) as e:
        logging.error(f"plugin-hostd plan_get {chain_id} => {e}")
        read = []
    first = {}
    for r in read:  # an instance's first reason is its reason
        first.setdefault(r["instance"], r)
    reasons = {i: r["reason"] for i, r in first.items()}
    # grouping off is a setting of plugin-hostd before 0.24: a protocol that declares no such reason (plugin-hostd-protocol
    # 0.24 on, where grouping is always on) never answers it
    off = getattr(GroupingReason, "GROUPING_OFF", None)
    if off is not None and any(r["word"] == off for r in first.values()):
        # The daemon answered the plan and moved nothing: the setting grouping is off, so the chain is
        # declared whole, as it was before there was a plan
        daemon.grouping = False
        logging.info("plugin-hostd has grouping off: chain %s is declared as one chain", chain_id)
        clear_plan(chain_id)
        forget_plan(chain_id)
        return False
    if any(len(segment) > 1 for segment in segments):
        daemon.grouping = True
    forget_plan(chain_id)
    daemon.plans[chain_id] = members
    daemon.reasons.update(reasons)
    for instance in members:  # a person's chain needs the rack the plan just made
        if instance in daemon.engines:
            daemon.engines[instance].apply_chain_request()
    daemon.clients[chain_id] = segment_clients(chain_id, segments)
    if any(r["retry"] for r in read):  # a reason the qualification sync or a pin can lift
        daemon.asked_at[chain_id] = time.monotonic()
    else:
        daemon.asked_at.pop(chain_id, None)
    return True


def plan_refused(chain_id, members, e):
    """The daemon refused the plan and moved nothing: a plan it had stays, so it is cleared, and every
    member runs alone with the refusal as its reason."""
    if chain_id in daemon.plans:
        clear_plan(chain_id)
    forget_plan(chain_id)
    logging.warning("plugin-hostd plan %s => %s: every member runs alone", chain_id, e.name)
    daemon.plans[chain_id] = members
    daemon.reasons.update({i: f"{GroupingReason.PLAN_REFUSED}:{e.code}" for i in members})
    daemon.asked_at[chain_id] = time.monotonic()
    return True


# ---- Controller pages from omx-panel's layout of the plugin's descriptor ----

SURFACE_WIDTH = 4  # the controls a Zynthian screen shows, one per encoder: the one declaration of the page width here

layout_cache = {}  # (descriptor path, mtime, width, remote, panel) => (pages, the description's controls by symbol)
description_cache = {}  # (descriptor path, mtime, panel) => the description panel_layout read
own_panels = {}  # (panel document path, mtime) => the file holding its panel alone, None when it holds none
own_panel_dir = None


def own_panel(path):
    """The plugin's own panel for omx-panel's --panel, from the document plugin-hostd filed (panel_get): that document
    is {"plugin", "panel"}, and --panel reads the panel itself, so it is written alone to a file of ours. None when
    there is no document or it holds no panel (a plugin that declares none answers "panel": null)."""
    global own_panel_dir
    if not path:
        return None
    try:
        key = (path, os.stat(path).st_mtime)
    except OSError:
        return None
    if key not in own_panels:
        own_panels[key] = None
        try:
            with open(path) as f:
                declared = json.load(f).get("panel")
            if isinstance(declared, dict):
                if own_panel_dir is None:
                    own_panel_dir = tempfile.mkdtemp(prefix="zynthian-omx-panels-")
                name = os.path.join(own_panel_dir, f"{len(own_panels)}-{os.path.basename(path)}")
                with open(name, "w") as f:
                    json.dump(declared, f)
                own_panels[key] = name
        except (OSError, ValueError, AttributeError) as e:
            log_once(("own panel", path), "the panel plugin-hostd filed in %s cannot be read (%s): the descriptor "
                     "alone is described", path, e)
    return own_panels[key]


def panel_meters(layout, panel):
    """`layout` with the meters the plugin's own panel declares, when plugin-hostd's panel reply carries them
    (clap.meters/1): the layout's meters are the panel's, in its order, each with describe's facts of the meter of
    that symbol, and each display's meter ids are the panel's display of that kind's, indices into those meters (the
    gain-reduction bar reads its meter 0); a kind the panel gives as a code is read as its word first. An id beyond them is said once and drawn as none. A panel that carries no meters leaves
    describe's meters and their ids as they are."""
    try:
        with open(panel) as f:
            declared = json.load(f)
    except (TypeError, OSError, ValueError):
        return layout
    meters = declared.get("meters") if isinstance(declared, dict) else None
    if not isinstance(meters, list) or not meters:
        return layout
    facts = {m.get("symbol"): m for m in layout.get("meters") or []}
    drawn = []
    for m in meters:
        symbol = str(m.get("symbol") or m.get("id"))
        drawn.append({**m, **facts.get(symbol, {}), "symbol": symbol})
    own = {}  # the panel's displays by kind word: omx-clap-scan prints the kind's code (panel_data.panel_word)
    for d in declared.get("displays") or []:
        own.setdefault(panel_data.panel_word("PANEL_DISPLAY_KINDS", d.get("kind")), []).append(d)
    displays = []
    for d in layout.get("displays") or []:
        mine = own.get(d.get("kind")) or []
        ids = mine.pop(0).get("meterIds") if mine else None
        if isinstance(ids, list):
            kept = []
            for k in ids:
                if k is not None and not (isinstance(k, int) and 0 <= k < len(drawn)):
                    log_once(("meter id", panel, d.get("kind"), k), "the %s display of %s names meter %s, beyond the %d "
                             "meters its panel declares: drawn without it", d.get("kind"), panel, k, len(drawn))
                    k = None
                kept.append(k)
            d = dict(d, meters=kept)
        displays.append(d)
    return dict(layout, meters=drawn, displays=displays)


def panel_args(panel):
    """describe's arguments for the plugin's own panel file (own_panel), none without one."""
    return ["--panel", panel] if panel else []


def symbol_of(param):
    """omx-panel's name for a parameter id: a CLAP parameter's number is p<number>, an LV2 port keeps its symbol."""
    return param if isinstance(param, str) else f"p{param}"


def declared_family(panel):
    """The family the plugin's own panel (own_panel's file) declares, None when it declares none."""
    try:
        with open(panel) as f:
            return json.load(f).get("family")
    except (OSError, ValueError, AttributeError):
        return None


def panel_refused(path, panel, why):
    log_once(("own panel refused", path, panel), "omx-panel does not take the plugin's own panel %s for %s (%s): it "
             "is described from its descriptor alone", panel, path, why)


def panel_layout(path, width=None, remote=None, panel=None):
    """panel_layout_with, given the plugin's own panel; when describe does not take that panel (it keeps none of the
    family the panel declares, or refuses to lay it out), the plugin keeps what its descriptor alone gives, said once."""
    if panel:
        cut = panel_layout_with(path, width, remote, panel)
        if cut is None:
            panel_refused(path, panel, "describe refused it")
        else:
            described = description_cache.get((path, os.stat(path).st_mtime, panel)) or {}
            family = declared_family(panel)
            if not family or described.get("family") == family:
                return cut
            panel_refused(path, panel, f"family {described.get('family')}, not its {family}")
    return panel_layout_with(path, width, remote, None)


def panel_layout_with(path, width=None, remote=None, panel=None):
    """omx-panel's cut of the plugin's descriptor into pages of `width` slots (the Zynthian screen's, unless a surface
    names its own): `describe --pages --per-page <width>`, the skin applied, the Easy controls first, the groups kept
    whole, a hidden control's slot left blank (None). The host's remote-controls pages, when it has them, are handed
    over as `--remote`, the plugin's own panel (own_panel) as `--panel`. Returns (pages, {symbol: the description's
    control}), or None with the reason logged."""
    width = width or SURFACE_WIDTH
    try:
        key = (path, os.stat(path).st_mtime, width, json.dumps(remote), panel)
    except OSError:
        return None
    if key in layout_cache:
        return layout_cache[key]
    omx_panel = shutil.which("omx-panel")
    if not omx_panel:
        log_once("omx-panel", "omx-panel is not installed: plugin-hostd has no controller pages")
        return None
    remote_file = None
    try:
        extra = []
        if remote:
            with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
                json.dump(remote, f)
                remote_file = f.name
            extra = ["--remote", remote_file]

        def run(*args):
            cmd = [omx_panel, "describe", "--descriptor", path, *panel_args(panel), *args]
            return json.loads(subprocess.run(cmd, capture_output=True, text=True, check=True, timeout=30).stdout)

        pages = run("--pages", "--per-page", str(width), *extra)
        description = run()["description"]
        controls = description.get("controls", [])
        description_cache[(path, key[1], panel)] = description
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as e:
        if not panel:  # with the plugin's own panel, panel_layout says it and describes again without
            log_once(("omx-panel", path), "omx-panel describe of %s failed (%s): plugin-hostd has no controller pages",
                     path, e)
        return None
    finally:
        if remote_file:
            os.unlink(remote_file)
    layout_cache[key] = (pages, {str(c["symbol"]): c for c in controls})
    return layout_cache[key]


drawn_cache = {}  # (descriptor path, mtime, panel) => (the layout the panel draws, the description), or None


def panel_drawn(path, panel=None):
    """panel_drawn_with, given the plugin's own panel; when describe does not take that panel (it keeps none of the
    family the panel declares, or refuses to lay it out), the drawn view is the descriptor's alone, said once."""
    if panel:
        drawn = panel_drawn_with(path, panel)
        if drawn is None:
            panel_refused(path, panel, "describe refused it")
        else:
            family = declared_family(panel)
            if not family or drawn[1].get("family") == family:
                return drawn
            panel_refused(path, panel, f"family {drawn[1].get('family')}, not its {family}")
    return panel_drawn_with(path, None)


def panel_drawn_with(path, panel=None):
    """What the panel's own screen draws (zynthian_omx_panel_tk): (layout, description), the layout from
    `describe --layout` (the derivation's, its displays included) and the description its curve terms are bound by.
    None, said once, when omx-panel cannot give them (not installed, or one with no --layout). The plugin's own panel
    (own_panel), when it has one, is given to both: its family, roles and displays are the plugin's."""
    try:
        key = (path, os.stat(path).st_mtime, panel)
    except OSError:
        return None
    if key in drawn_cache:
        return drawn_cache[key]
    drawn_cache[key] = None
    omx_panel = shutil.which("omx-panel")
    if not omx_panel:
        log_once("omx-panel", "omx-panel is not installed: plugin-hostd has no controller pages")
        return None
    try:
        def run(*args):
            cmd = [omx_panel, "describe", "--descriptor", path, *panel_args(panel), *args]
            return json.loads(subprocess.run(cmd, capture_output=True, text=True, check=True, timeout=30).stdout)

        layout = run("--layout")
        description = description_cache.get(key) or run()["description"]
        if isinstance(layout, dict):
            layout = panel_meters(layout, panel)
        if not isinstance(description, dict) or not isinstance(layout, dict) or "description" in layout \
                or not isinstance(layout.get("sections"), list):
            raise ValueError("this omx-panel prints no layout for describe --layout")
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as e:
        if panel:  # panel_drawn says it and describes again without the plugin's own panel
            return None
        log_once(("omx-panel layout", path), "omx-panel describe --layout of %s failed (%s): the panel has no drawn view",
                 path, e)
        return None
    drawn_cache[key] = (layout, description)
    return drawn_cache[key]


probe_cache = {}  # plugin uri => the descriptor file plugin-hostd-probe describe wrote, None when it refused


def probe_descriptor(uri, why):
    """The daemon has no descriptor (absent, or its scan failed): describe the plugin here, once."""
    if uri not in probe_cache:
        probe_cache[uri] = None
        probe = shutil.which("plugin-hostd-probe")
        if not probe:
            log_once(("descriptor", uri), "plugin-hostd has no descriptor for %s (%s) and plugin-hostd-probe "
                     "is not installed", uri, why)
            return None
        target = uri if zynthian_plugin_hostd_protocol.clap_address_parts(uri) is not None else f"lv2:{uri}"
        out_dir = os.path.join(tempfile.gettempdir(), "plugin-hostd-probe")
        os.makedirs(out_dir, exist_ok=True)
        path = os.path.join(out_dir, re.sub(r"[^A-Za-z0-9._-]+", "_", uri) + ".json")
        try:
            done = subprocess.run([probe, "describe", target], capture_output=True, timeout=PROBE_TIMEOUT)
            if done.returncode == 0 and done.stdout.strip():
                with open(path, "wb") as f:
                    f.write(done.stdout)
                probe_cache[uri] = path
        except (OSError, subprocess.SubprocessError) as e:
            logging.warning("plugin-hostd-probe describe %s failed (%s)", target, e)
        if not probe_cache[uri]:
            log_once(("descriptor", uri), "plugin-hostd has no descriptor for %s (%s) and the probe made none",
                     uri, why)
    return probe_cache[uri]


# ---- The engine: one per processor, its plugin one instance of the shared daemon ----

class zynthian_engine_plugin_hostd(zynthian_engine):

    def __init__(self, eng_code, state_manager=None):
        super().__init__(state_manager)
        self.eng_info = self.chain_manager.engine_info[eng_code]
        self.type = self.eng_info["TYPE"]
        self.name = self.plugin_name = self.eng_info["NAME"]
        self.nickname = eng_code
        self.plugin_uri = self.eng_info["URL"]
        self.instance = None
        self.placement = None  # own when the plugin is below our bar and runs in a worker of its own
        self.place_request = None  # the person's placement mode, rides the snapshot; None is auto
        self.run_isolated = False  # the person ran a plugin plugin-hostd refused anyway, alone (L12): rides the snapshot
        self.placed = None  # (placement, [reasons]) as the last add or place answered them, see take_placement
        self.keeps_alone = False  # the daemon refused a mode the qualification forbids: it keeps this plugin alone
        self.restored = False  # a snapshot's extended config reached this engine: a person's choices are in it, none is inherited
        self.place_refusal = None  # what the last refused placement said, shown on the card until a placement is taken
        self.notes = None  # whether the plugin takes notes, see takes_notes
        self.widths = False  # its main input and output channels, see main_widths; False until asked
        self.preset_key = None
        self.pending_state = None
        self.compare_doc = None  # the slots, rides the snapshot; see Compare below
        self.rta_word = "post"  # the spectrum's mode, the processor's, rides the snapshot; see The spectrum's mode below
        self.rta_draw_word = panel_data.RTA_DRAWS[0]  # how the spectrum is drawn, kept the same way
        self.rta_offered = False  # the panel shows a spectrum (zynthian_widget_omx_panel): the options list the modes
        self.compare_ring = None  # the undo steps; as the console's journal, not saved
        self.compare_queue = []  # values to come back to, handed to omx-panel at the next step
        self.compare_settled = {}
        self.compare_last_move = 0.0
        self.compare_moving = False
        self.bypass_zctrl = None
        self.zctrls = {}
        self.path_zctrls = {}  # symbol => the controller of a plugin's file property (a sample, a kit, an SFZ), see Files below
        self.path_uris = {}  # symbol => the URI of that patch property, from the plugin's TTL
        self.labels = {}
        self._ctrls = []
        self._ctrl_screens = []
        self.screen_pages = []
        self.drawn = None  # (layout, description) of the panel's drawn view, see panel_drawn
        self.curves_bound = {}  # display index => the curve_bind line the daemon holds for it
        self.monitored = {}  # meter symbol => the feedback connection its monitor_output was set on
        self.options['ctrl_fb'] = False

    def get_pref_key(self):
        """Engine preferences (the Custom GUI widget switch, the widget chosen, ...) are per plugin, as jalv's: the
        plugin URI, so every PH plugin keeps its own, and an LV2 plugin keeps the ones it has under jalv"""
        return self.plugin_uri

    def client_name(self):
        """The JACK client of this instance: the one carrying plugin-hostd's instance key, whatever it is called
        (plugin-hostd-protocol's node_metadata, from 0.5.5). The worker sets the key before it answers the add.
        A protocol before 0.5.5 declares no key, and its daemon's client is effect_<instance>.
        No client, and instance_info answers a state of an instance the daemon holds bypassed: it waits for the
        plugin's check (plugin_hostd_waiting), or its check refused it (the refused pin's own refusal); the user's bar
        that offers such a plugin is the user's approval (the add of a refused one is accepted the same way), so the
        daemon is told (pin_accept), which makes the instance live at once."""
        if zynautoconnect.hosted_key() is None:
            return f"effect_{self.instance}"
        name = zynautoconnect.hosted_client(self.instance)
        held = daemon.held_state(self.instance) if name is None else None
        if held is not None:
            if zynthian_plugin_tiers.plugin_bar() != plugin_db_words.bar.qualifiedOnly and \
                    (held != HELD_REFUSED or self.run_isolated):  # a refused one is accepted only by the person's choice
                daemon.accept_below_bar(self.plugin_uri)
                name = zynautoconnect.hosted_client(self.instance)
            if name is None:
                # the check goes on in the daemon (its request stays): the add is taken back, not left bypassed with no engine
                line = command("instance_info", self.instance)
                daemon.remove(self.instance)
                self.instance = None
                if held == HELD_REFUSED:
                    # its check refused it: the refused pin's own refusal, as the add of it says from now on
                    raise plugin_hostd_error(BAR_REFUSED, line)
                raise plugin_hostd_waiting(WAITING_TEXT)
        if name is None:
            logging.error("plugin-hostd instance %s: no JACK client carries its instance key; is the worker older than "
                          "the protocol, or the server one that keeps no metadata?", self.instance)
            return f"effect_{self.instance}"
        return name

    def add_processor(self, processor):
        if self.instance is None:
            self.placement = self.below_bar_placement()
            self.inherit_chain_request(processor)
            self.instance = daemon.add(self, self.plugin_uri, self.add_words())
            self.jackname = self.client_name()
            self.zctrls = self.build_controllers()
            self.compare_settled = self.compare_values()
            self.generate_ctrl_screens(self.zctrls)
            self.path_zctrls = self.build_path_controllers()
            self.generate_ctrl_screens(self.path_zctrls)
            self.set_drawn_view()
            if self.pending_state:
                self.load_state(self.pending_state)
                self.pending_state = None
        if processor not in self.processors:
            self.processors.append(processor)
        # a save always goes to User: the save screen asks for no bank
        processor.auto_save_bank = True
        processor.jackname = self.jackname
        self.set_midi_chan(processor)
        processor.refresh_controllers()

    # ---- What the plugin's note input reads: MPE ----

    def declares_mpe(self):
        """True when the plugin's descriptor says its note input reads MPE (a note port with the midiMpe dialect,
        CLAP_NOTE_DIALECT_MIDI_MPE): the chain's MPE switch is then sent to it, whatever the plugin is called."""
        path = self.descriptor_path()
        if not path:
            return False
        try:
            with open(path) as f:
                ports = json.load(f).get("ports") or []
        except (OSError, ValueError, AttributeError):
            return False
        return any(isinstance(p, dict) and p.get("kind") == "note" and p.get("direction") == "in"
                   and "midiMpe" in (p.get("dialects") or ()) for p in ports)

    def below_bar_placement(self):
        """own for a plugin plugin-db does not answer shared for (it runs alone, or it is refused), after telling the
        daemon a refused one is the user's choice; None for the rest. It runs in plugin-hostd either way: no plugin is
        handed to another host."""
        try:
            answer = qualification.refresh().answer(self.plugin_uri, *(audio_format(self.state_manager) or (None, None)))
        except Exception as e:
            logging.warning(f"Can't ask plugin-db about {self.plugin_uri} => {e}")
            return None
        if answer is None:
            return None
        refused = answer["state"] == plugin_db_words.states.refused
        if refused:
            if self.run_isolated and zynthian_plugin_tiers.plugin_bar() != plugin_db_words.bar.qualifiedOnly:
                daemon.accept_below_bar(self.plugin_uri)
            else:
                # never by itself: only the person's "Run isolated" on the refused row (run_isolated) accepts the pin.
                # Without it, or under qualified-only (the user saying no to refused plugins), the choice the daemon may
                # keep from an earlier time is taken back and the add says why
                daemon.revoke_below_bar(self.plugin_uri)
        return "own" if refused or answer["runs"] == plugin_db_words.runs.alone else None

    def main_widths(self):
        """(main input channels, main output channels) from the plugin's scanned descriptor, asked once; None when
        the daemon has no descriptor for it, or it does not say: then nothing is split on its width."""
        if self.widths is False:
            self.widths = None
            try:
                path = daemon.call(command("descriptor_get", uri_word(self.plugin_uri)))[1].strip().strip('"')
                with open(path) as f:
                    ports = json.load(f).get("ports", [])
                width = {p.get("direction"): p.get("channels") for p in ports if p.get("role") == "main"}
                if isinstance(width.get("in"), int) and isinstance(width.get("out"), int):
                    self.widths = (width["in"], width["out"])
            except (OSError, ValueError, AttributeError, *FAILURES):
                pass
        return self.widths

    def takes_notes(self):
        """Whether the plugin takes notes, as the daemon's note_input answers it (midi_in, or - for none), asked once.
        A daemon that does not answer it leaves every plugin free to join a run: the synth heads its run anyway."""
        if self.notes is None and self.instance is not None:
            try:
                self.notes = daemon.call(command("note_input", self.instance))[1].strip() not in ("", "-")
            except (OSError, *FAILURES):
                self.notes = False
        return bool(self.notes)

    # ---- Placement: the card's Placement, the reply's reason line, the move ----

    def add_words(self):
        """What add says after the instance. With plugin-hostd's placement: place=<mode>, the person's own or pool, own
        for a plugin below our bar, else auto, which a chain's plan places afterwards (a person's chain included: it needs the plan's rack, see
        apply_chain_request). Without it, as before: own for a plugin below our bar, nothing for the rest."""
        if not placing():
            return (self.placement or "").split()
        apart = self.place_request if self.place_request in (PlacementMode.OWN, PlacementMode.POOL) else None
        if apart is None and self.placement == "own":  # below our bar: alone, as the alias own said before
            apart = PlacementMode.OWN
        return [PLACEMENT["place_key"] + (apart or PlacementMode.AUTO)]

    def runs_apart(self):
        """Whether the plugin stays out of the chain's planned runs: below our bar (own), or the person put it alone or
        in the pool. A person's chain and auto are planned with the rest."""
        return self.placement == "own" or self.place_request in (
            (PlacementMode.OWN, PlacementMode.POOL) if placing() else ())

    def may_share(self):
        """Whether the qualification lets this plugin share a worker: false once the daemon's last placement reply named
        needs-isolation, or it refused a mode for it: it keeps the plugin alone, and a chain request of it is
        answered so. Nothing says so before one of those, and the plugin is taken to share."""
        return not self.keeps_alone and (not PlacementReason or not any(
            r.split(PLACEMENT.get("reason_value_separator", ":"))[0] == PlacementReason.NEEDS_ISOLATION
            for r in (self.placed[1] if self.placed else ())))

    def inherit_chain_request(self, processor):
        """A plugin added to a chain whose other plugin-hostd members, the ones that may share a worker, all request chain
        asks for chain too: the chain stays in its own process (docs/chain-placement-view.md, Q2). Derived from the members
        at the add, no flag of the chain is kept; the request is sent once the plan made the rack (apply_chain_request), as
        any person's chain is, because the daemon refuses chain for an instance in no rack. A snapshot's own requests are
        never overridden: a member the person left auto stays auto."""
        chain = getattr(processor, "chain", None)
        if self.place_request is not None or self.restored or chain is None:
            return
        others = [p.engine for p in (q for slot in chain.synth_slots + chain.audio_slots for q in slot)
                  if isinstance(p.engine, zynthian_engine_plugin_hostd) and p.engine is not self and p.engine.instance is not None
                  and p.engine.may_share()]
        if others and placing() and all(e.place_request == PlacementMode.CHAIN for e in others):
            self.place_request = PlacementMode.CHAIN

    def take_placement(self, words):
        """The placement and reasons an add or a place reply names after its number: [placement, reasons, ...];
        nothing to take from a reply that names none (an older plugin-hostd, an alias)."""
        if len(words) >= 2 and PLACEMENT:
            self.placed = (words[0], words[1].split(PLACEMENT["reason_separator"]))

    def placement_text(self):
        """The card's reason line, "Placed own: person-choice, needs-isolation (2026-11-20)", and a refusal under it;
        None when plugin-hostd named no placement."""
        lines = []
        if self.placed:
            placement, reasons = self.placed
            lines.append(f"Placed {placement}: {', '.join(reason_text(r) for r in reasons)}")
        if self.place_refusal:
            lines.append(self.place_refusal)
        return "\n".join(lines) or None

    def placement_options(self):
        """The rows of the processor options' Placement: [(mode, title, help)], the chosen one checked, the reason line
        in each help; none on a plugin-hostd that declares no placement."""
        if self.instance is None or not placing():
            return []
        chosen = self.place_request or PlacementMode.AUTO
        said = self.placement_text()
        rows = []
        for mode in PLACEMENT["modes"]:
            title, help = PLACEMENT_CARD.get(mode, (mode, mode))
            mark = chr(0x2612) if mode == chosen else chr(0x2610)
            rows.append((mode, f"{mark} {title}", f"{help}\n\n{said}" if said else help))
        return rows

    def place_warning(self):
        """What the card asks before a move: plugin-hostd restarts a moved plugin, a short gap in its audio."""
        return PLACE_WARNING

    def place(self, mode):
        """Move the running plugin (place <instance> <mode>): None when plugin-hostd took it, else what it said, the
        plugin staying where it was (a refusal: the safety conflict by name). The mode is kept for the snapshot only when
        taken; the chain is planned again, since the plugin joins or leaves its runs."""
        if mode not in PLACEMENT.get("modes", ()) or not placing():
            raise ValueError(f"no placement {mode!r}")
        try:
            reply = daemon.call(command("place", self.instance, mode), SLOW_TIMEOUT)[1]
        except plugin_hostd_error as e:
            self.place_refusal = refusal_text(e)
            self.keeps_alone = e.code == PLACEMENT_REFUSED
            return self.place_refusal
        except (OSError, plugin_hostd_down, plugin_hostd_timeout) as e:
            return f"plugin-hostd did not answer the move: {e}"
        self.place_request = None if mode == PlacementMode.AUTO else mode
        self.place_refusal = None
        self.keeps_alone = False
        self.take_placement(reply.split())
        for processor in self.processors:
            if processor.chain is not None:
                sync_chain(processor.chain)
        return None

    def apply_chain_request(self):
        """A person's chain, sent after the chain's plan put the plugin in its rack (the plan's add is auto)."""
        if self.place_request is not None and self.instance is not None and placing() and \
                self.place_request == PlacementMode.CHAIN:
            try:
                self.take_placement(daemon.call(command("place", self.instance, PlacementMode.CHAIN), SLOW_TIMEOUT)[1]
                                    .split())
                self.place_refusal = None
            except plugin_hostd_error as e:
                self.place_refusal = refusal_text(e)
                self.keeps_alone = e.code == PLACEMENT_REFUSED
                logging.warning("plugin-hostd place %s chain => %s", self.instance, self.place_refusal)

    def grouping_reason(self):
        """The reason word the daemon's plan gave for this plugin, None when it has none."""
        return daemon.reasons.get(self.instance)

    def grouping_text(self):
        """What the plugin's entry says of why it is not grouped with its neighbours, None when nothing."""
        reason = self.grouping_reason()
        return zynthian_plugin_hostd_grouping.text(reason, protocol.name) if reason else None

    def remove_processor(self, processor):
        # The instance stays until stop: a processor moved to another chain keeps its plugin
        if processor in self.processors:
            self.processors.remove(processor)
        processor.jackname = None

    def stop(self):
        if self.instance is not None:
            daemon.remove(self.instance)
            self.instance = None
        self.curves_bound = {}
        self.monitored = {}

    # ---- The drawn view: the bars, curves and meters of the panel, drawn in Tk ----

    def set_drawn_view(self):
        """The panel's own screen (zynthian_widget_omx_panel) for a plugin whose panel has a bar group, a curve or a
        meter, for CLAP and LV2 alike: what the plain controller screens cannot show. Any other keeps them alone."""
        path = self.descriptor_path()
        self.drawn = panel_drawn(path, self.own_panel()) if path else None
        if self.drawn and panel_data.drawn_parts(self.drawn[0]):
            self.custom_gui_fpath = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "zyngui",
                                                 "zynthian_widget_omx_panel.py")
        else:
            self.custom_gui_fpath = None

    def curve(self, display):
        """The points of display `display` of the description, as plugin-hostd computes them from the plugin's values
        now (curve_drawing's points); [] when it draws none."""
        return self.curve_drawing(display)[0]

    def curve_drawing(self, display):
        """(the points, the taps) of display `display` of the description, as plugin-hostd computes them from the
        plugin's values now (curve_bind once, then curve_points): the points as curve_points() reads them, the taps a
        delay's time_response answers as curve_stems() reads them, None when the reply has none. ([], None) when it
        draws nothing (its reply says why, logged once)."""
        if not self.drawn or self.instance is None:
            return [], None
        description = self.drawn[1]
        line = panel_data.curve_bind_line(self.instance, display, description)
        if not line:
            return [], None
        for attempt in (0, 1):
            try:
                if self.curves_bound.get(display) != line:
                    daemon.call(line)
                    self.curves_bound[display] = line
                reply = daemon.call(command("curve_points", self.instance, display, 96))[1]
                return panel_data.curve_points(reply), panel_data.curve_stems(reply)
            except plugin_hostd_error as e:
                # a respawned instance lost its binding: bind again, once
                self.curves_bound.pop(display, None)
                if attempt or e.code != protocol.find("reply.plugin-hostd.curve-term-missing"):
                    log_once(("curve", self.plugin_uri, display), "plugin-hostd draws no curve %s for %s: %s", display,
                             self.plugin_uri, e)
                    return [], None
            except (OSError, plugin_hostd_down, plugin_hostd_timeout) as e:
                log_once(("curve", self.plugin_uri, display), "plugin-hostd draws no curve %s for %s: %s", display,
                         self.plugin_uri, e)
                return [], None
        return [], None

    def rta_sharing(self, processor):
        """The instances processor's jack client runs, in chain order (rta_sharing)."""
        return rta_sharing(processor)

    def meter(self, symbol):
        """The last reading of meter `symbol` of the drawn layout from the feedback port, None until one came: a meter
        of more than one channel is one output per channel (panel_data.meter_outputs), read as one value
        (panel_data.meter_reading). Each output's monitor is asked once per feedback connection."""
        if self.instance is None:
            return None
        fb = daemon.client.feedback
        facts = next((m for m in (self.drawn[0].get("meters") or [] if self.drawn else []) if m.get("symbol") == symbol), {})
        outputs = panel_data.meter_outputs(symbol, facts.get("channels"))
        for output in outputs:
            if fb.sock is not None and self.monitored.get(output) != fb.generation:
                self.monitored[output] = fb.generation
                try:
                    daemon.call(command("monitor_output", self.instance, output))
                except (OSError, *FAILURES) as e:
                    log_once(("meter", self.plugin_uri, output), "plugin-hostd monitors no %s for %s: %s", output,
                             self.plugin_uri, e)
        return panel_data.meter_reading(facts.get("kind"), [fb.values.get((self.instance, o)) for o in outputs])

    def replay_lines(self, bulk=False):
        """What puts the instance back in a daemon that lost it: the add, the preset, every value. bulk: the values
        of the parameters in one param_set_many line, for a daemon of protocol 0.3."""
        lines = [command("add", uri_word(self.plugin_uri), self.instance, *self.add_words())]
        if self.preset_key:
            lines.append(command("preset_load", self.instance, self.preset_key))
        lines += self.path_lines()
        params = [z for z in self.zctrls.values() if z is not self.bypass_zctrl]
        if bulk and params:
            lines.append(command("param_set_many", self.instance, *(word for z in params for word in (z.symbol, z.value))))
            return lines + [self.value_line(z) for z in self.zctrls.values() if z is self.bypass_zctrl]
        return lines + [self.value_line(zctrl) for zctrl in self.zctrls.values()]

    def param_lines(self):
        """One param_set per parameter, the way every daemon takes them."""
        return [self.value_line(z) for z in self.zctrls.values() if z is not self.bypass_zctrl]

    def read_values(self, symbols):
        """{symbol: the daemon's text of its value, or None where it has none}: one param_get_many for a daemon of
        protocol 0.3, a param_get per symbol for any other, and for a bulk line that is refused or answers another
        number of values (it is all or nothing, so one symbol it lacks refuses every one)."""
        symbols = list(symbols)
        if symbols and daemon.bulk_ok():
            try:
                values = daemon.call(command("param_get_many", self.instance, *symbols))[1].split()
                if len(values) == len(symbols):
                    return dict(zip(symbols, values))
            except plugin_hostd_error as e:
                daemon.bulk_refused(e)
            except FAILURES:
                pass
        return {symbol: self.send_quiet(command("param_get", self.instance, symbol)) for symbol in symbols}

    def send(self, line, timeout=TIMEOUT):
        try:
            return daemon.call(line, timeout)
        except FAILURES as e:
            logging.error(f"plugin-hostd {e}")

    def send_quiet(self, line):
        """The reply of a query, None when the daemon has no answer for it (no parameter contract, no such symbol)."""
        try:
            return daemon.call(line)[1]
        except FAILURES:
            return None

    # ---- The plugin's own window (CLAP gui or an LV2 UI, the user never sees which) ----

    def has_window(self):
        """True unless the descriptor says the plugin has no window of its own."""
        path = self.descriptor_path()
        if not path:
            return True
        try:
            with open(path) as f:
                return json.load(f).get("plugin", {}).get("gui", True) is not False
        except (OSError, ValueError, AttributeError):
            return True

    def window_shown(self):
        return getattr(self, "window_open", False)

    def toggle_window(self):
        """Show the plugin's window on the display, or hide it. Returns the reply text when the daemon refuses."""
        verb = protocol.verb.hide_external_ui if self.window_shown() else protocol.verb.show_external_ui
        try:
            daemon.call(command(verb, self.instance))
        except FAILURES as e:
            logging.error(f"plugin-hostd {e}")
            return str(e)
        self.window_open = verb == protocol.verb.show_external_ui
        return None

    def get_name(self, processor=None):
        return self.plugin_name

    def get_path(self, processor=None):
        return self.plugin_name

    def set_midi_chan(self, processor):
        processor.midi_chan_engine = processor.midi_chan

    # ---- Controllers ----

    def descriptor_path(self):
        """The descriptor file of the plugin: the daemon's scan of it, else a describe of our own."""
        deadline = time.monotonic() + DESCRIPTOR_WAIT
        while True:
            try:
                return daemon.call(command("descriptor_get", uri_word(self.plugin_uri)))[1].strip().strip('"')
            except plugin_hostd_error as e:
                if e.code == DESCRIPTOR_PENDING and time.monotonic() <= deadline:  # the add's scan still runs
                    time.sleep(0.25)
                    continue
                if e.code in DESCRIPTOR_NONE:
                    return probe_descriptor(self.plugin_uri, e.name)
                log_once(("descriptor", self.plugin_uri), "plugin-hostd has no descriptor for %s (%s)",
                         self.plugin_uri, e.name)
                return None
            except (plugin_hostd_down, plugin_hostd_timeout):
                return None

    def own_panel(self):
        """The plugin's own panel for omx-panel (own_panel): the document plugin-hostd filed beside the descriptor
        (panel_get), its panel stage waited for as the descriptor's scan is. None when it filed none: a plugin that
        declares no panel, a scan that wrote none, or a daemon that has no panel_get (mod-host)."""
        deadline = time.monotonic() + DESCRIPTOR_WAIT
        while True:
            try:
                return own_panel(daemon.call(command("panel_get", uri_word(self.plugin_uri)))[1].strip().strip('"'))
            except plugin_hostd_error as e:
                if e.code == DESCRIPTOR_PENDING and time.monotonic() <= deadline:  # its panel stage still runs
                    time.sleep(0.25)
                    continue
                return None
            except (plugin_hostd_down, plugin_hostd_timeout):
                return None

    def param_list(self, dlist):
        """(symbol, name, meta) in the plugin's own order: its descriptor, else its CLAP scan or its LV2 ports.
        The ports and the scan carry no scale: a stepped parameter is the descriptor's or param_info's to say."""
        if dlist:
            return [(str(c["id"]), c.get("label") or c.get("name"), c) for c in dlist]
        if self.nickname in clap_plugins:
            return [(p["id"], p["name"], {"travel": {"min": p["min"], "max": p["max"], "default": p["default"]}})
                    for p in clap_plugins[self.nickname]["params"]]
        try:
            ports = self.lv2_ports()
        except Exception as e:
            logging.error(f"Can't read the ports of {self.plugin_uri} => {e}")
            return []
        return [(p["symbol"], p["name"], {"travel": {"min": p["range"]["min"], "max": p["range"]["max"],
                 "default": p["value"]}, "kind": "trigger" if p.get("is_trigger") else "toggle" if p["is_toggled"] else "travel"})
                for p in ports if not p.get("is_path")]

    def remote_ids(self, dcontrols):
        """The plugin's own remote-control pages (clap.remote-controls) as the host reports them, for omx-panel's cut:
        [{"name", "ids"}], a slot a control's id or None. Empty when it has none or the daemon cannot say."""
        if self.instance is None:
            return []
        try:
            count = daemon.call(command("remote_pages", self.instance))[0]
        except FAILURES:
            return []
        result = []
        for n in range(count):
            try:
                words = shlex.split(daemon.call(command("remote_page_get", self.instance, n))[1])
            except (ValueError,) + FAILURES:
                continue
            # <page_id> <section> <page_name> then eight slots, "-" for an empty one
            if len(words) < 3:
                continue
            ids = [None if w == "-" else dcontrols[w]["id"] if w in dcontrols else int(w) if w.isdigit() else w for w in words[3:]]
            if any(i is not None for i in ids):
                result.append({"name": words[2] or words[1], "ids": ids})
        return result

    def pages(self, width=None):
        """[(page name, [slot])] as omx-panel cuts the plugin's description at `width` (the Zynthian screen's): every page has
        exactly `width` slots, a slot (symbol, label, unit, descriptor control) or None where the control is hidden, read-only
        or empty. Nothing here builds, merges, reorders or cuts a page."""
        width = width or SURFACE_WIDTH
        path = self.descriptor_path()
        dcontrols, ids = {}, {}
        if path:
            try:
                with open(path) as f:
                    for c in json.load(f).get("controls", []):
                        dcontrols[str(c["id"])] = c
                        ids[symbol_of(c["id"])] = str(c["id"])
            except (OSError, ValueError, KeyError) as e:
                logging.error(f"Can't read descriptor {path} => {e}")
        cut = panel_layout(path, width, self.remote_ids(dcontrols), self.own_panel()) if path else None
        if not cut:
            return []
        result = []
        for page in cut[0]:
            slots = []
            for pid in page["ids"]:
                key = None if pid is None else str(pid)
                dc, lc = dcontrols.get(key, {}), cut[1].get(symbol_of(pid), {}) if pid is not None else {}
                if key is None or lc.get("widget") in ("meter", "display") or dc.get("readonly"):
                    slots.append(None)  # the slot stays, blank
                else:
                    slots.append((key, lc.get("label") or dc.get("name"), None, dc))
            if any(slots) or all(i is None for i in page["ids"]):
                result.append((page.get("pageName") or page.get("sectionName"), slots))
        return result

    blank_slots = True  # a screen keeps a hidden control's slot, blank (processor.build_ctrl_screen)

    def generate_ctrl_screens(self, zctrl_dict):
        """The screens are omx-panel's pages as they come: the page's name, its slots in order, a blank slot None. The base
        cutter, which would cut by group in fours and close every gap, is not asked."""
        if zctrl_dict is not self.zctrls:
            return super().generate_ctrl_screens(zctrl_dict)  # the signal-path controls are no plugin page
        names = set()
        for name, rows in self.screen_pages:
            while name in names:
                name += " +"
            names.add(name)
            self._ctrl_screens.append([name, [slot[0] if slot and slot[0] in zctrl_dict else None for slot in rows]])

    def build_controllers(self):
        """A zctrl per control, grouped by the page that first shows it: each page of omx-panel's cut is one screen
        (generate_ctrl_screens). Unit, scale and range come from param_info when it answers, else from the descriptor."""
        zctrls = {}
        pages = self.screen_pages = self.pages()
        priority = sum(len(rows) for _, rows in pages) + 1
        values = self.read_values(slot[0] for _, rows in pages for slot in rows if slot)
        triggers = self.lv2_triggers()
        for k, (page_name, rows) in enumerate(pages):
            for slot in rows:
                if slot is None or slot[0] in zctrls:  # a blank slot; a control on a second page is the first's
                    continue
                symbol, label, unit, meta = slot
                travel = meta.get("travel", {})
                o = {"min": travel.get("min", 0.0), "max": travel.get("max", 1.0), "unit": unit or travel.get("unit"),
                     "default": travel.get("default", meta.get("default", 0.0)), "scale": travel.get("scale", "linear")}
                info = self.send_quiet(command("param_info", self.instance, symbol))
                if info:
                    w = zynthian_plugin_hostd_protocol.words(info)  # the grammar's words: a unit may be a quoted ""
                    o.update(unit=w[0], scale=w[1], min=float(w[2]), max=float(w[3]), default=float(w[4]))
                value = values.get(symbol)
                # the symbol omx-contract's PARAM_UNITS gives the unit id: none for the unit-less id or an undeclared word
                shown = zynthian_plugin_hostd_protocol.unit_symbol(o["unit"])
                zopts = {"name": f"{label} {shown}" if shown else label, "camel_title": False,
                         "group_symbol": f"page{k}", "group_name": page_name, "display_priority": priority,
                         "value_min": o["min"], "value_max": o["max"], "value_default": o["default"],
                         "is_logarithmic": o["scale"] == "log",
                         "is_integer": o["scale"] == "stepped"}
                kind = "trigger" if symbol in triggers else meta.get("kind")
                if o["scale"] in ("linear", "log") and kind not in ("toggle", "choice", "trigger"):
                    # the position law is the contract's; only these controllers follow it
                    zopts["position_law"] = {"scale": o["scale"], "min": o["min"], "max": o["max"]}
                    if travel.get("step"):
                        # the declared step: a gesture's step is this and not a number of its own
                        zopts["position_law"]["step"] = travel["step"]
                if kind == "trigger":
                    zopts.update(self.trigger_options(o))
                elif kind == "toggle":
                    zopts.update(is_toggle=True, is_integer=True, value_min=0, value_max=1, labels=["off", "on"],
                                 ticks=[0, 1], value_default=int(bool(meta.get("default"))))
                elif meta.get("kind") == "choice" and meta.get("values"):
                    zopts.update(labels=meta.get("labels") or meta["ids"], ticks=meta["values"], is_integer=True,
                                 value_min=meta["values"][0], value_max=meta["values"][-1])
                    if meta.get("default") in meta.get("ids", []):
                        zopts["value_default"] = meta["values"][meta["ids"].index(meta["default"])]
                zopts["value"] = float(value) if value and kind != "trigger" else zopts["value_default"]
                zctrls[symbol] = zynthian_controller(self, symbol, zopts)
                self.labels[symbol] = label
                priority -= 1
        if self.type == "Audio Effect":
            self.bypass_zctrl = zctrls["bypass"] = zynthian_controller(self, "bypass", {
                "name": "bypass", "is_toggle": True, "is_bypass": True, "bypass_value": 1, "value_max": 1,
                "value_default": 0, "value": 0, "labels": ["inline", "bypass"], "ticks": [0, 1],
                "display_priority": 0, "not_on_gui": True})
        return zctrls

    def get_controllers_dict(self, processor):
        zctrls = super().get_controllers_dict(processor)
        for zctrl in self.zctrls.values():
            zctrl.set_options({"processor": processor})
        zctrls.update(self.zctrls)
        zctrls.update(self.path_zctrls)
        return zctrls

    def value_line(self, zctrl):
        if zctrl.is_path:
            return self.path_line(zctrl)
        if zctrl is self.bypass_zctrl:
            return command("bypass", self.instance, int(zctrl.value))
        return command("param_set", self.instance, zctrl.symbol, zctrl.value)

    def send_controller_value(self, zctrl):
        if self.instance is not None and zctrl.is_path:
            self.send_path(zctrl)
        elif self.instance is not None and zctrl.is_trigger:
            self.send_trigger(zctrl)
        elif self.instance is not None:
            self.send(self.value_line(zctrl))
            if zctrl is not self.bypass_zctrl:
                self.compare_note_move(zctrl)

    def refresh_values(self):
        """Read every value back, after a preset or a state changed them in the plugin."""
        values = self.read_values(s for s, z in self.zctrls.items() if z is not self.bypass_zctrl)
        for symbol, value in values.items():
            if value and not self.zctrls[symbol].is_trigger:  # a trigger rests at its default: no value to show
                self.zctrls[symbol].set_value(float(value), False)
        for symbol in self.path_zctrls:
            path = self.read_path(symbol)
            if path:
                self.path_zctrls[symbol].set_value(path, False)
        self.compare_settle()

    # ---- Triggers ----
    # A trigger (an LV2 port with pprops:trigger, or a control the descriptor calls one) fires a value and rests at its
    # default, as zynthian_engine_jalv builds and sends it: the controller sends the fired value, and this engine puts
    # the port back to its rest value, each held for two periods so the plugin runs at least once with each. A trigger
    # whose range lies either side of its rest is a nudge (zynthian_controller.is_nudge_trigger); any other is labelled
    # "trig" and fires its maximum.

    TRIGGER_QUEUE_MAX = 32  # firings waiting to be sent; more are dropped, so a fast spin does not lag behind

    def lv2_triggers(self):
        """The symbols of the LV2 plugin's ports declared pprops:trigger (zynthian_lv2's is_trigger); none for a CLAP one."""
        if not self.is_lv2():
            return set()
        try:
            return {p["symbol"] for p in self.lv2_ports() if p.get("is_trigger")}
        except Exception as e:
            log_once(("triggers", self.plugin_uri), "no trigger ports read for %s: %s", self.plugin_uri, e)
            return set()

    @staticmethod
    def trigger_options(o):
        """The controller options of a trigger of range o (min, max, default): it rests at its default, else its
        minimum, as zynthian_engine_jalv's trigger controller."""
        vmin, vmax, rest = o["min"], o["max"], o["default"]
        if rest is None or not vmin <= rest <= vmax:
            rest = vmin
        options = {"is_trigger": True, "is_toggle": False, "is_logarithmic": False, "value_min": vmin,
                   "value_max": vmax, "value_default": rest}
        if not vmin < rest < vmax:
            options["labels"] = ["trig"]
        return options

    def trigger_hold(self):
        """Seconds a fired value, and then the rest value, is held: two periods and a margin."""
        period = getattr(self.state_manager, "jack_period", None)
        if not isinstance(period, (int, float)) or period <= 0:
            period = 1024 / 44100
        return 2 * period + 0.005

    def send_trigger(self, zctrl):
        """Queue a firing: its value is sent, held, then the rest value is sent and held. A value that is the rest
        value (a state being restored) is just sent."""
        rest = zctrl.get_trigger_rest()
        if zctrl.value == rest:
            self.send(command("param_set", self.instance, zctrl.symbol, rest))
            return
        if getattr(self, "trigger_cond", None) is None:
            self.trigger_queue, self.trigger_cond, self.trigger_thread = [], threading.Condition(), None
        with self.trigger_cond:
            if len(self.trigger_queue) >= self.TRIGGER_QUEUE_MAX:
                logging.debug(f"Trigger queue full, dropping '{zctrl.symbol}' => {zctrl.value}")
                return
            self.trigger_queue.append((zctrl.symbol, zctrl.value, rest))
            if self.trigger_thread is None:
                self.trigger_thread = threading.Thread(target=self.trigger_task, name=f"ph_trigger_{self.nickname}",
                                                       daemon=True)
                self.trigger_thread.start()
            self.trigger_cond.notify()

    def trigger_task(self):
        while True:
            with self.trigger_cond:
                while not self.trigger_queue:
                    # ends when idle for a while; the next firing starts it again
                    if not self.trigger_cond.wait(timeout=5.0) and not self.trigger_queue:
                        self.trigger_thread = None
                        return
                symbol, value, rest = self.trigger_queue.pop(0)
            try:
                hold = self.trigger_hold()
                for v in (value, rest):
                    if self.instance is None:
                        break
                    self.send(command("param_set", self.instance, symbol, v))
                    time.sleep(hold)
            except Exception as e:
                logging.error(f"Can't send trigger '{symbol}' => {e}")

    # ---- Files ----
    # A plugin that plays a sample, a kit or an SFZ takes the file through a patch property whose range is a path
    # (atom:Path). The properties are the plugin's own: their URIs and file types are read from its TTL (zynthian_lv2),
    # never typed here, and each is a controller that opens the file browser. The file reaches the plugin as
    # patch_set <instance> <property uri> <path>, the path in quotation marks (a space ends a word otherwise); patch_get
    # reads it back. plugin-hostd keeps the line in the instance's ledger and puts it back after a worker respawn
    # (plugin-hostd-protocol: patch_set is a recorded state verb, keyed by its property); a daemon that is replaced
    # is given it again by replay_lines, a snapshot keeps it as the controller's value, a user preset in its "patch" member.

    def lv2_ports(self):
        """The plugin's LV2 control ports and patch properties, as zynthian_lv2.get_plugin_ports reads them from its TTL:
        a list of dicts in the plugin's order, empty when it gives none. Raises what the reader raises."""
        from zyngine import zynthian_lv2
        return list(zynthian_lv2.get_plugin_ports(self.plugin_uri) or [])

    def path_properties(self):
        """[(symbol, name, property URI, file types)] of the plugin's file properties: an LV2 plugin's patch:writable
        properties whose range is atom:Path. A CLAP plugin has none."""
        if not self.is_lv2():
            return []
        try:
            ports = self.lv2_ports()
        except Exception as e:
            log_once(("paths", self.plugin_uri), "no file properties for %s: %s", self.plugin_uri, e)
            return []
        return [(p["symbol"], p["name"], p["uri"], p.get("path_file_types")) for p in ports
                if p.get("is_path") and p.get("uri")]

    def build_path_controllers(self):
        zctrls = {}
        for symbol, name, uri, types in self.path_properties():
            if symbol in self.zctrls:
                continue
            self.path_uris[symbol] = uri
            zctrls[symbol] = zynthian_controller(self, symbol, {
                "name": name, "group_symbol": "files", "group_name": "Files", "value": "", "value_default": "",
                "value_min": None, "value_max": None, "is_path": True, "path_file_types": types,
                "display_priority": len(self.zctrls) + 1})
        return zctrls

    def path_line(self, zctrl):
        """The patch_set of a chosen file, "" for none (a file cannot be taken back, only replaced)."""
        if not zctrl.value:
            return ""
        return command("patch_set", self.instance, self.path_uris[zctrl.symbol], zctrl.value)

    def path_lines(self):
        return [line for line in (self.path_line(z) for z in self.path_zctrls.values()) if line]

    def read_path(self, symbol):
        """The file the plugin reports for the property (patch_get), "" when it has none, None when the daemon has no answer."""
        return self.send_quiet(command("patch_get", self.instance, self.path_uris[symbol]))

    def send_path(self, zctrl):
        """Give the plugin the file; patch_get tells whether it kept it, and a plugin that did not is said."""
        line = self.path_line(zctrl)
        if not line or self.send(line) is None:
            return False
        kept = self.read_path(zctrl.symbol)
        if kept != zctrl.value:
            logging.warning(f"plugin-hostd {self.plugin_name} was given {zctrl.value} for {zctrl.symbol} and reports {kept}")
            return False
        return True

    # ---- Compare ----
    # Compare A/B/C/D and undo are omx-panel's (its docs/compare.md), one module for every host: here its command is run, its
    # moves are sent as any controller's value and its document rides the snapshot.

    def compare_values(self):
        return {s: float(z.value) for s, z in self.zctrls.items() if z is not self.bypass_zctrl and not isinstance(z.value, str)}

    def compare_queue_step(self, values):
        """A step waiting for the next omx-panel run, kept within its ring's bound. Without Compare nothing waits."""
        declared = compare_declaration()
        if declared:
            self.compare_queue = (self.compare_queue + [values])[-declared[1]:]

    def compare_settle(self):
        """The values changed by something other than a controller: a step to come back to."""
        values = self.compare_values()
        if self.compare_settled and values != self.compare_settled:
            self.compare_queue_step(self.compare_settled)
        self.compare_settled = values

    def compare_note_move(self, zctrl):
        """A controller moved. After a pause the values before it are a step to come back to; no process starts here."""
        if self.compare_moving:
            return
        now = time.monotonic()
        if now - self.compare_last_move > COMPARE_PAUSE and self.compare_settled:
            self.compare_queue_step(dict(self.compare_settled))
        self.compare_last_move = now
        self.compare_settled[zctrl.symbol] = float(zctrl.value)

    def compare_step(self, step):
        """step: (op, slot) of `omx-panel compare`. None when it landed, else what went wrong, to tell the user."""
        op, slot = step
        panel = shutil.which("omx-panel")
        if not panel:
            return "omx-panel is not installed"
        values = self.compare_values()
        request = {"doc": self.compare_doc, "ring": self.compare_ring, "captures": self.compare_queue, "values": values}
        try:
            out = subprocess.run([panel, "compare", op, *(["--to", slot] if slot else [])], input=json.dumps(request),
                                 capture_output=True, text=True, check=True, timeout=SLOW_TIMEOUT)
            answer = json.loads(out.stdout)
        except (OSError, ValueError, subprocess.SubprocessError) as e:
            log_once(("compare", str(e)), "omx-panel compare %s failed (%s)", op, e)
            return getattr(e, "stderr", None) or str(e)
        self.compare_queue = [values] if op == "switch" else []
        self.compare_ring = answer["ring"]
        if op in ("switch", "copy"):
            self.compare_doc = answer["doc"]
        self.compare_moving = True
        try:
            for move in answer["moves"]:
                zctrl = self.zctrls.get(move["symbol"])
                if zctrl is not None:
                    zctrl.set_value(move["value"], True)
        finally:
            self.compare_moving = False
        self.compare_settled = self.compare_values()
        return None

    def compare_options(self):
        """The rows of the processor's options: [(the step, title, help)]. None without an omx-panel that has it, the release
        of the compare verbs, or a control to compare."""
        declared = compare_declaration()
        if not declared or not self.compare_values():
            return []
        slots = declared[0]
        active = self.compare_doc["active"] if self.compare_doc else slots[0]
        if active not in slots:
            return []
        rows = [(("switch", s), f"{chr(0x2612) if s == active else chr(0x2610)} Compare {s}",
                 "Compare settings of this processor. Presets are not touched.") for s in slots]
        to = slots[(slots.index(active) + 1) % len(slots)]
        rows.append((("copy", to), f"Copy {active} to {to}", f"Put the running values in slot {to}."))
        rows.append((("undo", None), "Undo", "Step back this processor's last change."))
        rows.append((("redo", None), "Redo", "Step forward again."))
        return rows

    # ---- The spectrum's mode ----
    # The mode the panel's spectrum shows (docs/plugin-panels.md, RTA): the processor's, chosen in its
    # options while the panel shows a spectrum, and kept by a snapshot beside the Compare slots.

    def rta(self):
        """(mode, delta) the panel's reader and view take."""
        return panel_data.RTA_CHOICES[self.rta_word]

    def choose_rta(self, word):
        """One of RTA_CHOICES' words; any other is refused."""
        if word not in panel_data.RTA_CHOICES:
            raise ValueError(f"no spectrum mode {word!r}")
        self.rta_word = word

    def rta_options(self):
        """The rows of the processor's options: [(word, title, help)], none for a panel that shows no spectrum."""
        if not self.rta_offered:
            return []
        return [(w, f"{chr(0x2612) if w == self.rta_word else chr(0x2610)} Spectrum {w}", RTA_HELP[w])
                for w in panel_data.RTA_CHOICES]

    def rta_draw(self):
        """How the panel draws the spectrum: one of RTA_DRAWS."""
        return self.rta_draw_word

    def choose_rta_draw(self, word):
        """One of RTA_DRAWS' words; any other is refused."""
        if word not in panel_data.RTA_DRAWS:
            raise ValueError(f"no spectrum drawing {word!r}")
        self.rta_draw_word = word

    def rta_draw_options(self):
        """The Draw rows of the processor's options, under the modes: [(word, title, help)], none when rta_options has none."""
        if not self.rta_offered:
            return []
        return [(w, f"{chr(0x2612) if w == self.rta_draw_word else chr(0x2610)} Draw {w}", RTA_DRAW_HELP[w])
                for w in panel_data.RTA_DRAWS]

    # ---- Presets ----
    # Every plugin shows the same two banks, whatever its format: Factory, the presets the
    # plugin ships, and User, the user's; plain names, sorted by name, the same save, rename and delete. The format is
    # only in a preset's key: an LV2 preset's URI (its bundle's, or a user preset Zynthian saved under jalv, from
    # zynthian_lv2's cache), a key of the daemon's preset_get for a CLAP preset, or the path of a preset file the worker
    # wrote through preset_save. A bank with nothing in it shows one row that says so, which loads nothing.

    NO_PRESETS = "No presets"
    FACTORY = ("factory", None, "Factory", None)
    USER = ("user", None, "User", None)

    def is_lv2(self):
        return zynthian_plugin_hostd_protocol.clap_address_parts(self.plugin_uri) is None

    def lv2_preset_info(self):
        """Zynthian's presets cache of the LV2 plugin, made again first when the plugin rewrote its presets (a plugin
        may rewrite them when it is instantiated), as zynthian_engine_jalv's load_preset_info does."""
        from zyngine import zynthian_lv2
        try:
            zynthian_lv2.refresh_plugin_presets_cache(self.plugin_uri, self.plugin_name)
        except Exception as e:
            log_once(("presets-refresh", self.nickname), "can't refresh the LV2 presets cache of %s: %s", self.plugin_name, e)
        try:
            return zynthian_lv2.get_plugin_presets_cache(self.plugin_name) or {}
        except Exception as e:
            log_once(("presets", self.nickname), "no LV2 presets cache for %s: %s", self.plugin_name, e)
            return {}

    def user_dir(self):
        return os.path.join(self.my_data_dir, "presets", "plugin-hostd", re.sub(r"[^A-Za-z0-9._-]+", "_", self.plugin_name))

    def is_lv2_user_url(self, url):
        return isinstance(url, str) and url.startswith(f"file://{self.my_data_dir}/presets/lv2/")

    def preset_files(self):
        """[(path, name)] of the preset files the worker wrote for this plugin."""
        found = []
        try:
            names = os.listdir(self.user_dir())
        except OSError:
            return found
        for f in names:
            if f.endswith(".json"):
                path = os.path.join(self.user_dir(), f)
                try:
                    with open(path) as fh:
                        found.append((path, json.load(fh).get("name") or f[:-5]))
                except (OSError, ValueError) as e:
                    log_once(("user-preset", path), "a user preset of %s cannot be read (%s): %s", self.plugin_name, path, e)
        return found

    def factory_presets(self):
        """[(key, name)] of the presets the plugin ships."""
        if self.is_lv2():
            return [(p["url"], p["label"].replace("_", " ").strip()) for info in self.lv2_preset_info().values()
                    for p in info.get("presets", []) if not self.is_lv2_user_url(p.get("url"))]
        presets = []
        try:
            for i in range(daemon.call(command("preset_list", self.instance))[0]):
                key, _, name = daemon.call(command("preset_get", self.instance, i))[1].partition(" ")
                presets.append((key, name or key))
        except FAILURES as e:
            log_once(("presets", self.nickname), "plugin-hostd lists no presets for %s: %s", self.plugin_name, e)
        return presets

    def user_presets(self):
        """[(key, name)] of the user's presets: the files saved through plugin-hostd, and an LV2 plugin's under jalv."""
        lv2 = [(p["url"], p["label"].replace("_", " ").strip()) for info in self.lv2_preset_info().values()
               for p in info.get("presets", []) if self.is_lv2_user_url(p.get("url"))] if self.is_lv2() else []
        return self.preset_files() + lv2

    # A plugin whose file property takes a type Zynthian keeps a folder of (soundfonts/<type>: sfz, sf2, gig) is browsed as
    # Zynthian's own engine for that type is: a bank per folder, a preset per file, a chosen file going to the plugin as the
    # property's patch_set. The type is the one the plugin's TTL declares (mod:fileTypes), the folders are Zynthian's.

    def file_type_roots(self):
        """[(type, property symbol, [(root label, folder)])] of the file properties whose type has a soundfonts folder,
        User and System as Zynthian's engines list them; the folders that exist."""
        found = []
        for symbol, _, _, types in self.path_properties():
            for t in types or []:
                t = t.strip().lower()
                roots = [(label, os.path.join(base, "soundfonts", t)) for label, base in
                         (("User", self.my_data_dir), ("System", self.data_dir))]
                roots = [(label, d) for label, d in roots if os.path.isdir(d)]
                if t and roots:
                    found.append((t, symbol, roots))
        return found

    def file_bank_of(self, bank):
        """(type, symbol) of the file bank a bank row is, None for the Factory and User banks and for a heading row."""
        if not bank or not bank[0] or bank[0] in (self.FACTORY[0], self.USER[0]):
            return None
        for t, symbol, roots in self.file_type_roots():
            if any(bank[0] == d or bank[0].startswith(d + os.sep) for _, d in roots):
                return t, symbol
        return None

    def get_bank_list(self, processor=None):
        banks = []
        for t, _, roots in self.file_type_roots()[:1]:  # the first type with a folder: one file property is browsed
            banks += self.get_bank_dirlist(fexts=[t], root_bank_dirs=roots, recursion=2)
        return banks + [self.FACTORY, self.USER]

    def set_bank(self, processor, bank):
        return True

    def get_file_preset_list(self, bank, t):
        """The files of one type in a bank's folder, a preset each, as Zynthian's own engines list them."""
        presets = []
        for i, f in enumerate(self.find_all_preset_files(bank[0], [t], recursion=1)):
            name = os.path.relpath(f, bank[0])
            presets.append([f, i, os.path.splitext(name)[0].replace("_", " "), t, name])
        return sorted(presets, key=lambda p: p[2].casefold())

    def get_preset_list(self, bank, processor=None):
        file_bank = self.file_bank_of(bank)
        if file_bank:
            return self.get_file_preset_list(bank, file_bank[0]) or [["", None, self.NO_PRESETS, ""]]
        user = bool(bank) and bank[0] == self.USER[0]
        listed = self.user_presets() if user else self.factory_presets()
        presets = [[key, None, name, (self.USER if user else self.FACTORY)[0]]
                   for key, name in sorted(listed, key=lambda p: p[1].lower())]
        return presets or [["", None, self.NO_PRESETS, ""]]

    def is_preset_user(self, preset):
        if not preset or not isinstance(preset[0], str):
            return False
        return preset[0] == self.USER[0] or preset[0].startswith(self.user_dir() + os.sep) or self.is_lv2_user_url(preset[0])

    def edit_preset_file(self, path, **members):
        with open(path) as fh:
            doc = json.load(fh)
        doc.update(members)
        with open(path + ".tmp", "w") as fh:
            json.dump(doc, fh, indent=2)
        os.replace(path + ".tmp", path)

    def preset_exists(self, bank, preset_name):
        return any(name == preset_name.strip() for _, name in self.preset_files())

    def save_preset(self, bank, preset_name):
        """The instance into a user preset file through the worker (preset_save), whatever the bank asked; its path,
        None when the save failed."""
        name = preset_name.strip()
        file = re.sub(r"[^A-Za-z0-9._-]+", "_", name) + ".json"
        path = os.path.join(self.user_dir(), file)
        os.makedirs(self.user_dir(), exist_ok=True)
        if self.send(command("preset_save", self.instance, self.user_dir(), file, name)) is None:
            return None
        self.preset_key = path
        # by their root's token, as a snapshot keeps them, with portable snapshot paths on: a moved data root keeps the
        # preset's files. Off, the paths as they are.
        keep = portable_path.to_portable if portable_path.enabled() else (lambda value: value)
        files = {self.path_uris[s]: keep(z.value) for s, z in self.path_zctrls.items() if z.value}
        if files:
            self.edit_preset_file(path, patch=files)
        for processor in self.processors:
            if not processor.bank_list:
                processor.get_bank_list()
            processor.set_bank_by_id(self.USER[0])
        return path

    def delete_preset(self, bank, preset):
        if preset and isinstance(preset[0], str) and preset[0].startswith(self.user_dir() + os.sep):
            os.unlink(preset[0])
        return len(self.user_presets())

    def rename_preset(self, bank, preset, new_preset_name):
        if preset and isinstance(preset[0], str) and preset[0].startswith(self.user_dir() + os.sep):
            self.edit_preset_file(preset[0], name=new_preset_name.strip())

    def set_file_preset(self, preset):
        """A file preset is the file: the property's controller takes it and the plugin is given it. None when the
        preset is no file of a browsed type."""
        for t, symbol, roots in self.file_type_roots():
            zctrl = self.path_zctrls.get(symbol)
            if zctrl and len(preset) > 3 and preset[3] == t and os.path.isfile(preset[0]):
                zctrl.set_value(preset[0], False)
                self.preset_key = preset[0]
                return self.send_path(zctrl)
        return None

    def set_preset(self, processor, preset, preload=False):
        done = self.set_file_preset(preset) if preset and isinstance(preset[0], str) else None
        if done is not None:
            return done
        if not preset or not preset[0] or self.send(command("preset_load", self.instance, preset[0])) is None:
            return False
        self.preset_key = preset[0]
        self.load_preset_files(preset[0])
        self.refresh_values()
        return True

    def load_preset_files(self, key):
        """The files a user preset names (its "patch" member, written by save_preset) go to the plugin: a root's token
        resolved under the root as it is now, an older preset's absolute path kept or mapped as a snapshot's is (kept
        as it is with portable snapshot paths off)."""
        resolve = portable_path.resolve if portable_path.enabled() else portable_path.resolve_token
        if not self.path_zctrls or not os.path.isfile(key):
            return
        try:
            with open(key) as fh:
                files = json.load(fh).get("patch") or {}
        except (OSError, ValueError, AttributeError) as e:
            log_once(("user-preset", key), "a user preset of %s cannot be read (%s): %s", self.plugin_name, key, e)
            return
        for symbol, zctrl in self.path_zctrls.items():
            path = resolve(files.get(self.path_uris[symbol]))
            if path:
                zctrl.set_value(path, False)
                self.send_path(zctrl)

    def cmp_presets(self, preset1, preset2):
        try:
            return preset1[0] == preset2[0]
        except (TypeError, IndexError):
            return False

    # ---- Snapshots: the plugin's own state through state_save and state_load ----

    def get_extended_config(self):
        """What a snapshot keeps past the controllers: the plugin's state, the Compare slots and a chosen spectrum mode
        and drawing."""
        config = self.state_config()
        if self.compare_doc:
            config = {**(config or {"plugin": self.plugin_uri}), "compare": self.compare_doc}
        if self.rta_word != "post":
            config = {**(config or {"plugin": self.plugin_uri}), "rta": self.rta_word}
        if self.run_isolated:  # the person's override of a refusal persists with the chain
            config = {**(config or {"plugin": self.plugin_uri}), "isolated": True}
        if self.rta_draw_word != panel_data.RTA_DRAWS[0]:
            config = {**(config or {"plugin": self.plugin_uri}), "rta_draw": self.rta_draw_word}
        if self.place_request:  # an explicit choice persists; auto is decided again at load
            config = {**(config or {"plugin": self.plugin_uri}), "place": self.place_request}
        return config

    def state_config(self):
        """The files state_save writes for this instance, as a base64 tar."""
        if self.instance is None:
            return None
        with tempfile.TemporaryDirectory(prefix="ph-state-") as tmp:
            try:
                daemon.call(command("state_save", tmp), SLOW_TIMEOUT)
            except FAILURES as e:
                log_once("state-save-failed", "plugin-hostd state_save failed (%s): snapshots keep parameters and presets only", e)
                return None
            buf = io.BytesIO()
            with tarfile.open(fileobj=buf, mode="w:gz") as tar:
                for name in sorted(os.listdir(tmp)):
                    m = STATE_FILE_RE.match(name)
                    if m and int(m[1]) == self.instance:
                        tar.add(os.path.join(tmp, name), arcname="effect_X" + name[m.end(1):])
        return {"plugin": self.plugin_uri, "state": base64.b64encode(buf.getvalue()).decode()}

    def set_extended_config(self, xconfig):
        """Called before the processor is added: the state waits for the instance."""
        if not xconfig or xconfig.get("plugin") != self.plugin_uri:
            return
        self.compare_doc = xconfig.get("compare")
        self.restored = True
        if xconfig.get("rta") in panel_data.RTA_CHOICES:
            self.rta_word = xconfig["rta"]
        if xconfig.get("rta_draw") in panel_data.RTA_DRAWS:
            self.rta_draw_word = xconfig["rta_draw"]
        if xconfig.get("place") in PLACEMENT.get("modes", ()):
            self.place_request = xconfig["place"]
        self.run_isolated = xconfig.get("isolated") is True
        if "state" not in xconfig:
            return
        if self.instance is None:
            self.pending_state = xconfig
        else:
            self.load_state(xconfig)

    def load_state(self, xconfig):
        with tempfile.TemporaryDirectory(prefix="ph-state-") as tmp:
            with tarfile.open(fileobj=io.BytesIO(base64.b64decode(xconfig["state"])), mode="r:gz") as tar:
                for member in tar.getmembers():
                    if member.name.startswith("effect_X") and ".." not in member.name:
                        member.name = f"effect_{self.instance}" + member.name[len("effect_X"):]
                        tar.extract(member, tmp, filter="data")
            if self.send(command("state_load", tmp), SLOW_TIMEOUT) is not None:
                self.refresh_values()
