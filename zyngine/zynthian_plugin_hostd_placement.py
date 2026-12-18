# -*- coding: utf-8 -*-
# ******************************************************************************
# ZYNTHIAN PROJECT: plugin-hostd placement (zynthian_plugin_hostd_placement)
#
# Where plugin-hostd runs each chain's plugins: the workers (worker_list), the host-wide plan against what runs
# (plan_get with no chain), a rack's requests against its placements (rack_get), and the feedback events that say
# one of them changed. Pure functions over the daemon's records plus one map that holds the last reading: nothing here
# opens a socket (the reader is handed an `ask`), so the records are testable as lines. The design is
# docs/chain-placement-view.md: the UI only READS the placement and asks for a mode through `place`; it writes no plan.
#
# Copyright (C) 2026 Pau Aliagas <linuxnow@gmail.com>
#
# This program is free software; you can redistribute it and/or modify it under the terms
# of the GNU General Public License as published by the Free Software Foundation; either
# version 2 of the License, or any later version. See the LICENSE.txt file.
# ******************************************************************************

import threading
from collections import namedtuple

from zyngine import zynthian_plugin_hostd_protocol

# The words of plugin-hostd's lines are the protocol table's own, read through its Python client (verb.<name>), never typed
# here: the verbs this reads, and the feedback events that say the placement changed (a worker died or came back, an
# instance came back or was quarantined, placed own until cleared). Without the protocol files there is no client and no
# event: nothing is read, and the engine refuses to start for it anyway.
_protocol = zynthian_plugin_hostd_protocol.reply_codes()
VERB = _protocol.client.verb if _protocol.loaded else None
EVENTS = (VERB.worker_died, VERB.worker_respawned, VERB.instance_restored, VERB.instance_quarantined) if VERB else ()

# One record of worker_list: <worker>:<pid>:<format>:<state>:<core>:<pool>:<place>:<i>,<i>,... A place is a word alone
# (own) or a word and its key (chain:<n>, pack:<k>, pool:<name>), which adds a field. `place` is the word as the daemon
# wrote it, so a place this code does not know yet (a later word) is kept raw, never mapped.
worker = namedtuple("worker", "name pid row state place key members")


def parse_worker(record):
    """A worker record as a `worker`, None for one of fewer fields (the shape before the core and pool fields)."""
    fields = record.split(":")
    if len(fields) < 8:
        return None
    keyed = len(fields) >= 9
    return worker(fields[0], int(fields[1]) if fields[1].isdigit() else None, fields[2], fields[3], fields[6],
                  fields[7] if keyed else None, [int(i) for i in fields[-1].split(",") if i.isdigit()])


def parse_workers(words):
    """The workers of a worker_list reply (the words after resp <n>), in the daemon's order."""
    return [w for w in map(parse_worker, words) if w]


def segments_of(text):
    """The segments of a plan, <i>,<i>;<i> as ((i, i), (i,)); - or nothing is no segment."""
    return tuple(tuple(int(i) for i in s.split(",") if i.isdigit()) for s in text.split(";") if s and s != "-")


def parse_host_plan(words):
    """The host-wide plan_get reply (the words after resp <n>): {chain: (planned, running)}, each the segments of the
    record <chain>:<planned>:<running>. A record of another shape is ignored."""
    plans = {}
    for record in words:
        fields = record.split(":")
        if len(fields) == 3 and fields[0].isdigit():
            plans[int(fields[0])] = (segments_of(fields[1]), segments_of(fields[2]))
    return plans


def parse_rack(words):
    """A rack_get reply (the words after resp 0): (the rack's default placement, [(instance, request, placed)]),
    each member <instance>/<request>/<placed>, - for none. None for a reply of another shape."""
    if not words:
        return None
    members = []
    for item in (words[1].split(",") if len(words) > 1 and words[1] != "-" else ()):
        parts = item.split("/")
        if len(parts) != 3 or not parts[0].isdigit():
            return None
        members.append((int(parts[0]), *(None if p == "-" else p for p in parts[1:])))
    return words[0], members


def parse_event(line):
    """(event, fields) for a feedback line that says the placement changed, else None. The line may carry the
    sequence number the seq extension puts first (#<n>)."""
    words = line.split()
    if words and words[0].startswith("#"):
        words = words[1:]
    if words and words[0] in EVENTS:
        return words[0], words[1:]
    return None


def place_key(w):
    """What a worker's place is as a person reads it: `own`, `chain`, `pack 1`, `pool name`, an unknown word as it is."""
    return w.place if w.key is None or w.place == "chain" else f"{w.place} {w.key}"


class placement_map:
    """The last reading of the placement, held until an event marks it stale. `available` is true once a worker_list
    was answered (a plugin-hostd is there; mod-host refuses it); `plans` is None while the daemon has no host-wide
    plan_get (before plugin-hostd's planner), and no mark of planned != running is made from it."""

    def __init__(self):
        self.lock = threading.Lock()
        self.reset()

    def reset(self):
        self.available = False
        self.stale = True
        self.workers = []
        self.plans = None  # {chain: (planned, running)}
        self.reads = 0  # how many times the daemon was read, for the tests

    def invalidate(self):
        self.stale = True

    def read(self, ask):
        """Read worker_list and the host-wide plan_get through `ask(verb, *args)`, which gives the words after resp
        <n> of the reply, or None for a refusal or no daemon. Marks the map fresh."""
        with self.lock:
            self.reads += 1
            listed = ask(VERB.worker_list)
            self.available = listed is not None
            self.workers = parse_workers(listed) if self.available else []
            plans = ask(VERB.plan_get) if self.available else None
            self.plans = None if plans is None else parse_host_plan(plans)
            self.stale = False
        return self

    def shown(self, places=True):
        """Whether the feature is offered: a plugin-hostd answered and has `place`. Hidden, never an error, otherwise."""
        return bool(self.available and places)

    def workers_of(self, instance):
        """The workers that hold an instance (more than one while a respawn is under way)."""
        return [w for w in self.workers if instance in w.members]

    def differs(self, chain):
        """Whether the plan of a hostd chain is not what runs. False when the daemon has no host-wide plan."""
        if not self.plans or chain not in self.plans:
            return False
        planned, running = self.plans[chain]
        return planned != running

    def sharing(self, chain_of):
        """{worker name: sorted chain ids} for the workers that run the members of more than one chain, `chain_of`
        giving the chain of an instance (None for one this UI does not own)."""
        shared = {}
        for w in self.workers:
            chains = {chain_of(i) for i in w.members} - {None}
            if len(chains) > 1:
                shared[w.name] = sorted(chains)
        return shared


def chain_detail(ask, read_plan_get, run):
    """What one hostd chain says about itself: {"reasons": {instance: reason}, "rack": (default, [(instance, request,
    placed)]) or None}. `read_plan_get` is the protocol client's reader of a plan_get reply; a verb the daemon refuses
    leaves its part empty."""
    detail = {"reasons": {}, "rack": None}
    plan = ask(VERB.plan_get, run)
    if plan is not None:
        try:
            for r in read_plan_get(plan)["reasons"]:
                detail["reasons"].setdefault(r["instance"], r["reason"])
        except (ValueError, KeyError, TypeError):
            pass
    rack = ask(VERB.rack_get, run)
    if rack is not None:
        detail["rack"] = parse_rack(rack)
    return detail


# ---- What a chain shows of it (chain options' Workers row, the Placement screen) ----

group = namedtuple("group", "worker members others differs quarantined")  # members: this chain's instances, signal order
ELLIPSIS = "…"
NOT_EQUAL = "≠"


def segment_of(segments, instance):
    """The segment of a plan that holds the instance, () when none does."""
    return next((s for s in segments if instance in s), ())


def member_differs(m, run, instance):
    """Whether the plan puts the instance with other members than the ones it runs with: its planned segment is not the
    segment it runs in. False when the daemon gives no host-wide plan."""
    if not m.plans or run not in m.plans:
        return False
    planned, running = m.plans[run]
    return segment_of(planned, instance) != segment_of(running, instance)


def chain_groups(m, order, chain_of, run_of):
    """The workers that run this chain's members, as groups in the signal order of their first member. `order` is the
    chain's plugin-hostd instances in signal order, `chain_of` the chain of any instance (None when this UI does not own
    it) and `run_of` the hostd chain a member's run is declared as. A member quarantined out of its segment is one
    the plan groups and whose worker is its own; a member no worker lists is in no group."""
    groups = []
    for w in m.workers:
        mine = [i for i in order if i in w.members]
        if not mine:
            continue
        mark = [member_differs(m, run_of.get(i), i) for i in mine]
        groups.append(group(w, mine, sorted({chain_of(i) for i in w.members} - {None, chain_of(mine[0])}),
                            any(mark), any(mark) and w.place == "own"))
    return sorted(groups, key=lambda g: order.index(g.members[0]))


def ellipsize(text, chars):
    """The text on one line of at most `chars`, cut with an ellipsis."""
    return text if len(text) <= chars else text[:max(chars - 1, 0)] + ELLIPSIS


def chain_ids(ids):
    return ", ".join(map(str, ids))


def workers_row(groups, names, chars=None):
    """chain options' row, `Workers 2: gate+amp+cab · delay`: the members by display name (`names` gives one), + inside
    a worker and a middle dot between workers; a shared worker adds `(with 3, 5)`, and a chain whose plan is not what
    runs ends with ≠. One line: cut to `chars` with an ellipsis."""
    parts = ["+".join(names(i) for i in g.members) + (f" (with {chain_ids(g.others)})" if g.others else "") for g in groups]
    text = f"Workers {len(groups)}: " + " · ".join(parts) + (f" {NOT_EQUAL}" if any(g.differs for g in groups) else "")
    return text if chars is None else ellipsize(text, chars)


def worker_row(g, names, figures, chars):
    """One row of the Placement screen: (text, dropped), the text one line of at most `chars`, `dropped` naming what did
    not fit, the figures first and then the chains it is shared with. The members are cut with an ellipsis last."""
    place = place_key(g.worker)
    tail = (" quarantined" if g.quarantined else "") + (f" {NOT_EQUAL}" if g.differs else "")
    shared = f" \u00b7 with chains {chain_ids(g.others)}" if g.others else ""
    members = "+".join(names(i) for i in g.members)
    for figs, sh in ((figures, shared), ("", shared), ("", "")):
        text = f"{place}{sh}  {members}" + (f"  {figs}" if figs else "") + tail
        if len(text) <= chars:
            return text, (["figures"] if figures and not figs else []) + (["chains"] if shared and not sh else [])
    room = max(chars - len(f"{place}  ") - len(tail), 1)
    text = ellipsize(f"{place}  {ellipsize(members, room)}{tail}", chars)
    return text, (["figures"] if figures else []) + (["chains"] if shared else []) + ["members"]


def megabytes(n):
    return f"{round(n / 1048576)} MB"


def figures_text(rss, cpu, cpu_wanted):
    """`RSS 41 MB  CPU 12%`: the RSS when it could be read, the CPU only while the screen is shown (`cpu_wanted`), `CPU -`
    on its first reading. Nothing at all for a worker that could not be read."""
    parts = []
    if rss is not None:
        parts.append(f"RSS {megabytes(rss)}")
    if cpu_wanted and rss is not None:
        parts.append("CPU —" if cpu is None else f"CPU {round(cpu)}%")
    return "  ".join(parts)


class proc_figures:
    """A worker's RSS and CPU from /proc: the RSS one read of /proc/<pid>/status, the CPU the delta of utime+stime of
    /proc/<pid>/stat between two readings over the time between them, so it exists from the second reading on. A process
    that cannot be read (it died between the list and the read) has no figures, never an error."""

    def __init__(self, root="/proc", clock=None, ticks=None):
        import os
        import time
        self.root = root
        self.clock = clock or time.monotonic
        self.ticks = ticks or os.sysconf("SC_CLK_TCK")
        self.last = {}  # pid => (cpu ticks, when)

    def rss(self, pid):
        """Bytes resident, None when unreadable."""
        try:
            with open(f"{self.root}/{pid}/status") as f:
                for line in f:
                    if line.startswith("VmRSS:"):
                        return int(line.split()[1]) * 1024
        except (OSError, ValueError, IndexError):
            pass
        return None

    def cpu(self, pid):
        """Percent of one core since the last reading of this pid; None on the first (or an unreadable) one."""
        try:
            with open(f"{self.root}/{pid}/stat") as f:
                fields = f.read().rpartition(")")[2].split()
            ticks = int(fields[11]) + int(fields[12])  # utime, stime: fields 14 and 15, state is the first after the name
        except (OSError, ValueError, IndexError):
            self.last.pop(pid, None)
            return None
        now = self.clock()
        before = self.last.get(pid)
        self.last[pid] = (ticks, now)
        if before is None or now <= before[1]:
            return None
        return 100.0 * (ticks - before[0]) / self.ticks / (now - before[1])

    def forget(self, alive):
        """Drop the readings of workers that are no more."""
        for pid in set(self.last) - set(alive):
            del self.last[pid]


# ---- What the mixer shows of it: a band under the strips of chains that share a worker ----

overlay = namedtuple("overlay", "hue hatched")  # hue: the worker's index among the shared ones (None: no band), hatched: plan != running


def worker_order(w):
    """The order shared workers take their hues in: by place word, then the key as a number where it is one, so a
    worker keeps its hue while others come and go."""
    key = w.key or ""
    return (w.place, 0, int(key), "") if key.isdigit() else (w.place, 1, 0, key)


def band_plan(m, members_of, chain_of, runs_of):
    """{chain: overlay} for the chains the mixer marks. `members_of` is {chain: its plugin-hostd instances}, `runs_of`
    {chain: {instance: hostd chain}}. A chain whose members run in a worker some other chain shares gets a band, one hue
    for each such worker; a chain with a plan that is not what runs is hatched, banded or not. A chain whose members all
    run in workers no other chain shares, and whose plan is what runs, is not in the plan: it has nothing to say."""
    shared = m.sharing(chain_of)
    hue = {w.name: k for k, w in enumerate(sorted((w for w in m.workers if w.name in shared), key=worker_order))}
    plan = {}
    for chain, instances in members_of.items():
        if not instances:
            continue
        mine = next((hue[w.name] for w in m.workers if w.name in hue and set(w.members) & set(instances)), None)
        hatched = any(member_differs(m, runs_of.get(chain, {}).get(i), i) for i in instances)
        if mine is not None or hatched:
            plan[chain] = overlay(mine, hatched)
    return plan
