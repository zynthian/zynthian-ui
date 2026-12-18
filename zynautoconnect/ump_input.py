# -*- coding: utf-8 -*-
#
# A plugin-hostd plugin that reads MIDI 2.0 (plugin-hostd started with OMX_CLAP_UMP_INPUT=alsa, see zynthian-sys's
# ZYNTHIAN_PLUGIN_HOSTD_MIDI2) has no JACK midi_in: its note_input answers alsa-seq:<client>:<port>, a port of the
# ALSA sequencer, and that port is its one note input. A device is read on one path only:
#   - the autoconnect gives such a plugin no JACK route, whatever ports the graph shows (drop_jack_routes), and
#   - the devices its chain listens to are subscribed to its sequencer port with aconnect (plan, diff, apply).
# Nothing here opens a sequencer or a JACK client: the listing is the text of `aconnect -l`, and the commands go
# through a function the caller gives, so each step is tested on its own.
#
# Copyright (C) 2026 Pau Aliagas <linuxnow@gmail.com>
# SPDX-License-Identifier: GPL-2.0-or-later

import re

PREFIX = "alsa-seq:"


def seq_address(answer):
    """The address `aconnect` takes (client:port) from a note_input answer, None for the JACK answer (midi_in), for
    none (-) and for an answer that names no client and port."""
    if not answer or not answer.strip().startswith(PREFIX):
        return None
    address = answer.strip()[len(PREFIX):]
    client, _, port = address.partition(":")
    if not client or not port:
        return None
    return address


def parse_listing(text):
    """The ports of `aconnect -l` as (client number, client name, port number, port name); the connection lines
    (Connecting To, Connected From) are no ports."""
    ports = []
    client = None
    for line in text.splitlines():
        m = re.match(r"client (\d+): '(.*?)'(?: \[|$)", line)
        if m:
            client = (int(m.group(1)), m.group(2))
            continue
        m = re.match(r"\s+(\d+) '(.*)'\s*$", line)
        if m and client:
            ports.append((client[0], client[1], int(m.group(1)), m.group(2).strip()))
    return ports


def source_of(jack_name, ports):
    """The sequencer address (client:port) of a JACK MIDI source port, None when it is none or is not told apart.
    Two forms are read: a2j's `a2j:<client> [<number>] (capture): <port>`, which carries the client's number, and
    PipeWire's `Midi-Bridge:<names> (capture)`, matched on the client's and port's names the sequencer lists. A name
    that fits two ports is not guessed."""
    m = re.match(r"a2j:.* \[(\d+)\] \(capture\): (.*)$", jack_name)
    if m:
        found = {(c, p) for c, _, p, pname in ports if c == int(m.group(1)) and pname == m.group(2).strip()}
        return "%d:%d" % found.pop() if len(found) == 1 else None
    m = re.match(r"Midi-Bridge:(.*) \(capture\)$", jack_name)
    if m:
        text = m.group(1)
        found = {(c, p) for c, cname, p, pname in ports
                 if text in (pname, cname + pname, cname + " " + pname, cname + ":" + pname)}
        return "%d:%d" % found.pop() if len(found) == 1 else None
    return None


def drop_jack_routes(required_routes, processors, reads_ump, input_ports):
    """Leave a plugin that reads MIDI 2.0 no source on its JACK MIDI inputs, changed in place. The plugin's note_input
    decides, not the ports the graph shows: a worker that still has a midi_in (a daemon not restarted since the
    setting changed) would otherwise play every note twice.

    required_routes : sets of source port names indexed by destination port name
    processors : the chain manager's processors
    reads_ump : processor -> whether its note_input is a sequencer port
    input_ports : processor -> the names of its JACK MIDI input ports
    """
    for proc in processors:
        if reads_ump(proc):
            for name in input_ports(proc):
                if name in required_routes:
                    required_routes[name] = set()


def plan(sources, destination, ports):
    """(the pairs (source address, destination) to subscribe, the JACK ports of `sources` that are no sequencer port)."""
    pairs, unplaced = set(), []
    for name in sources:
        address = source_of(name, ports)
        if address:
            pairs.add((address, destination))
        else:
            unplaced.append(name)
    return pairs, unplaced


def diff(made, wanted):
    """(the pairs to subscribe, the pairs to take back) to go from the ones made to the ones wanted."""
    return set(wanted) - set(made), set(made) - set(wanted)


def apply(change, run):
    """Subscribe and unsubscribe the pairs of `change` (to make, to take back) with aconnect through run(command) ->
    (exit code, output). Returns [(pair, output)] of the ones that failed; a pair that is already subscribed, or no
    longer there to take back, is what was wanted."""
    failed = []
    make, back = change
    for pair in sorted(make):
        code, out = run(["aconnect", pair[0], pair[1]])
        if code and "already subscribed" not in out:
            failed.append((pair, out.strip()))
    for pair in sorted(back):
        code, out = run(["aconnect", "-d", pair[0], pair[1]])
        if code and "No subscription" not in out and "No such" not in out:
            failed.append((pair, out.strip()))
    return failed
