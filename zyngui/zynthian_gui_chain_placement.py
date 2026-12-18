# ******************************************************************************
# ZYNTHIAN PROJECT: Zynthian GUI
#
# Zynthian GUI Chain Placement Class: where plugin-hostd runs a chain's plugins, one row per worker
# (docs/chain-placement-view.md). The rows read the placement map the daemon's feedback events keep fresh; the RSS of a
# worker is one read of /proc, the CPU a /proc delta while this screen is shown, every 2 s, nothing while it is hidden.
#
# Copyright (C) 2026 Pau Aliagas <linuxnow@gmail.com>
#
# ******************************************************************************
#
# This program is free software; you can redistribute it and/or
# modify it under the terms of the GNU General Public License as
# published by the Free Software Foundation; either version 2 of
# the License, or any later version. See the LICENSE.txt file.
#
# ******************************************************************************

import time
import importlib
import tkinter.font

from zyngine.zynthian_signal_manager import zynsigman
from zyngui import zynthian_gui_config
from zyngui.zynthian_gui_selector_info import zynthian_gui_selector_info

# The module: zyngine's package exports the engine class under the same name
plugin_hostd = importlib.import_module("zyngine.zynthian_engine_plugin_hostd")
placement = plugin_hostd.placement

REFRESH_S = 2.0  # how often the CPU of the shown workers is read again, a local /proc read, no daemon verb
DEFAULT_CHARS = 36  # a row's room when the listbox has no size yet (the narrowest kit, V4 at 480x320)


def row_chars(listbox):
    """How many characters of the listbox's font one of its rows holds: the width of its widest digit, so a proportional
    font never makes a row wider than the list. One line, never sizing the layout."""
    try:
        width = listbox.winfo_width()
        digit = tkinter.font.Font(font=zynthian_gui_config.font_listbox).measure("0")
        return max(int(width / digit) - 1, 12) if width > 1 and digit > 0 else DEFAULT_CHARS
    except (tkinter.TclError, AttributeError, TypeError, ValueError):
        return DEFAULT_CHARS


class zynthian_gui_chain_placement(zynthian_gui_selector_info):

    def __init__(self, parent=None, topbar=None):
        super().__init__(selcap='Worker', parent=parent, topbar=topbar)
        self.index = 0
        self.chain = None
        self.figures = placement.proc_figures()
        self.dirty = False  # a feedback event said the placement changed
        self.last_read = 0.0

    def set_chain(self, chain=None):
        self.chain = self.zyngui.chain_manager.active_chain if chain is None else chain

    def build_view(self):
        if self.chain is None:
            return False
        super().build_view()
        if self.index >= len(self.list_data):
            self.index = max(len(self.list_data) - 1, 0)
        return True

    def show(self):
        zynsigman.register(zynsigman.S_PLUGIN_HOSTD, zynsigman.SS_PLUGIN_HOSTD_PLACEMENT, self.cb_placement)
        self.last_read = time.monotonic()
        super().show()

    def hide(self):
        zynsigman.unregister(zynsigman.S_PLUGIN_HOSTD, zynsigman.SS_PLUGIN_HOSTD_PLACEMENT, self.cb_placement)
        self.figures.last.clear()  # nothing is read while hidden, and the next reading is a first one
        super().hide()

    def cb_placement(self, event=None, fields=None):
        """An event of the daemon, on the signal thread: the list is drawn again by the main loop."""
        self.dirty = True

    def refresh_status(self):
        super().refresh_status()
        if self.shown and self.chain is not None and (self.dirty or time.monotonic() - self.last_read >= REFRESH_S):
            self.dirty = False
            self.last_read = time.monotonic()
            self.update_list()

    def fill_list(self):
        self.list_data = []
        groups, names = plugin_hostd.chain_placement(self.chain)
        if not groups:
            self.list_data.append((None, None, "No plugin-hostd workers for this chain"))
        else:
            self.list_data.append((None, None, "> WORKERS"))
            chars = row_chars(self.listbox)
            self.figures.forget([g.worker.pid for g in groups])

            def name(i):
                return names.get(i, str(i))
            for g in groups:
                rss = self.figures.rss(g.worker.pid)
                figs = placement.figures_text(rss, self.figures.cpu(g.worker.pid), True)
                text, dropped = placement.worker_row(g, name, figs, chars)
                reasons = plugin_hostd.worker_reasons(self.chain, g, names, dropped)
                full = f"{placement.place_key(g.worker)}: " + " + ".join(name(i) for i in g.members)
                self.list_data.append((self.show_reasons, (g, reasons), text, [f"{full}\n\n{reasons}", "info.png"]))
        process = plugin_hostd.chain_process(self.chain) if groups else None
        if process:  # the one action, here and nowhere else: its mark is derived from the members' requests
            state, members = process
            self.list_data.append((None, None, "> PLACEMENT"))
            if state == "mixed":
                self.list_data.append((None, None, "members placed one by one"))
            own = state == "chain"
            self.list_data.append((self.choose_own_process, not own, f"{chr(0x2612) if own else chr(0x2610)} Run in its own process",
                                   ["The chain's plugins run in one process of their own, shared with no other chain: the "
                                    "planner never packs it. Select again to give it back to the planner's decision.\n\n"
                                    "A plugin whose qualification needs isolation stays alone.", "info.png"]))
        super().fill_list()

    def choose_own_process(self, own):
        """After one confirmation: a move restarts a plugin, a short gap in its audio (the engine's own warning)."""
        process = plugin_hostd.chain_process(self.chain)
        warning = process[1][0].place_warning() if process else plugin_hostd.PLACE_WARNING
        self.zyngui.show_confirm(warning, self.own_process_confirmed, own)

    def own_process_confirmed(self, own):
        self.zyngui.show_info(plugin_hostd.set_chain_process(self.chain, own))
        self.update_list()

    def fill_listbox(self):
        super().fill_listbox()
        for i, val in enumerate(self.list_data):
            if val[0] is None:
                self.listbox.itemconfig(
                    i, {'bg': zynthian_gui_config.color_panel_hl, 'fg': zynthian_gui_config.color_tx_off})

    def select_action(self, i, t='S'):
        """A long press (bold or long, as a touch or a switch gives it) on a worker row says why its members run where they
        do; a short one only selects the row, whose reasons the info pane beside the list shows."""
        self.index = i
        row = self.list_data[i]
        if row[0] is not None and t in ("B", "L"):
            row[0](row[1])

    def show_reasons(self, payload):
        self.zyngui.show_info(payload[1])
