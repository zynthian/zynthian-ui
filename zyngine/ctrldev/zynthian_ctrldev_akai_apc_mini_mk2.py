#!/usr/bin/python3
# -*- coding: utf-8 -*-
# ******************************************************************************
# ZYNTHIAN PROJECT: Zynthian Control Device Driver
#
# Zynthian Control Device Driver for "Akai APC mini mk2"
# Target: Zynthian Vangelis (V5.x), zyngine/ctrldev framework
# Version 2.2 (2026-12-10), tested on Zynthian V5.1 (Vangelis)
# Changelog 2.2: Shift+Drum exits drum mode at ANY time, and the plain
#   Drum / Note buttons are now full mode toggles. The 2.1 diagnostic log
#   proved that a "drum announced while in drum mode" message is the
#   user's Shift+Drum EXIT press whenever a Shift press is active or
#   recent (the Shift note-on always arrives in driver-internal drum
#   mode because the device sits in session mode). Previously a press
#   within DRUM_ENTRY_GUARD seconds after entry was misread as a native
#   slip and stabilized the user right back into drum mode. Now: Shift
#   active/recent => exit; no Shift => native slip => stabilize. The
#   plain Drum / Note buttons enter drum / note mode from the session
#   launcher (matching the printed labels and the README table), so they
#   can no longer launch phrase rows 6/7 by accident. Mode request
#   lockout reduced 2.5 s => 1.5 s for snappier toggling.
#
# Version 2.1 (2026-12-10), tested on Zynthian V5.1 (Vangelis)
# Changelog 2.1: Drum-mode EXIT via Shift+Drum. The 2.0 diagnostic log
#   proved that while the driver holds the device in session mode for the
#   quadrant colours (driver-internal drum mode), a second Shift+Drum is
#   swallowed by the device SILENTLY: no mode announcement and no button
#   note-on arrive (35 s of log silence while the user pressed the combo).
#   The device's native combo state is desynced from the hardware mode our
#   force-session SysEx set, so the combo becomes a no-op. Shift+Drum now
#   works as a real TOGGLE whenever its button note-on does arrive, and
#   raw SysEx + button note-on diagnostic logging records everything the
#   device sends. Reliable drum-mode exits (verified on hardware): the
#   plain Drum or Note button WITHOUT Shift, and Shift+Note (to note mode).
#
# Version 2.0 (2026-12-10), tested on Zynthian V5.1 (Vangelis)
# Changelog 2.0: Mode switching is now driven by the device's own mode
#   announcements. The 1.9 diagnostic log proved on real hardware that
#   Shift+Drum and Shift+Note are consumed by the device's NATIVE
#   firmware: the button note-ons never reach the driver, only the
#   mode announcements do. Earlier versions therefore worked only by
#   accident (blind announcement following) or fought the user's
#   intent (re-asserting against wanted announcements). The driver now
#   runs a small state machine on the announcements:
#     session + note/drum announcement  => enter that play mode
#     note + session/drum announcement  => switch accordingly
#     drum + note announcement          => switch to note mode
#     drum + drum shortly after entry   => native slip => stabilize
#     drum + drum later                 => user pressed Shift+Drum
#                                          again => exit to session
#     drum + session shortly after one of our force-session SysEx
#                                      => confirmation => repaint only
#     drum + session later              => user toggled the device
#                                          from native drum => exit
#   Shift+Drum / Shift+Note therefore toggle as intended, because the
#   hardware itself toggles natively and the driver follows it.
# Version 1.9 (2026-12-10), tested on Zynthian V5.1 (Vangelis)
# Changelog 1.9: Bounded mode re-assertion + diagnostic file log. The 1.8
#   announcement handler could ping-pong with the device forever (device
#   announces a deviating mode, driver re-asserts its target, device
#   announces again, ...), permanently blocking the MIDI thread: after
#   one failed switch attempt NOTHING responded anymore, not even the
#   launcher. Re-asserts are now capped (MAX_REASSERTS per explicit user
#   request); once the cap is reached, deviating announcements are
#   ignored until the next user request, so the thread always frees
#   itself. New diagnostic file log (/tmp/apc_mini_mk2_driver.log,
#   written by _diag()) because the Vangelis GUI does not forward INFO
#   logging to the journal: every mode request, change and device
#   announcement is recorded for remote diagnosis.
# Version 1.8 (2026-12-10), tested on Zynthian V5.1 (Vangelis)
# Changelog 1.8: Toggleable, driver-authoritative mode switching WITH a
#   debounce fix for the 1.6 entry problem. Mode entry can block the
#   MIDI thread for a second while the drum lighting stabilizes; a
#   second (impatient) press of Shift+Drum during that window used to
#   toggle straight back out, which looked like "cannot enter drum
#   mode". Mode requests are now debounced (MODE_REQUEST_LOCKOUT): every
#   request within the lockout window after the previous one is ignored,
#   so one deliberate press always lands in the requested mode. Press
#   ONCE and give the driver a moment. Also: Shift+Drum and Shift+Note
#   are toggles (pressing the combo again in the matching play mode
#   returns to the session launcher), the driver never adopts a device
#   mode announcement that deviates from its own target (the native
#   hardware combos can no longer hijack the mode), and the
#   stabilization is slightly faster (3 passes x 0.12s).
# Version 1.7 (2026-12-10), SUPERSEDED by 1.8: Rollback of the 1.6
#   changes to the proven 1.4 behavior - but that restores the original
#   problem: the native Shift+Drum combo announcement keeps dragging the
#   driver back into drum mode, so drum mode cannot be left via
#   Shift+Drum and note mode cannot be entered from drum mode.
# Version 1.6 (2026-12-10), SUPERSEDED: toggle + driver authority, but
#   without the debounce a second press during the blocking window
#   toggled straight back out (looked like broken mode entry).
# Version 1.5 (2026-12-10), tested on Zynthian V5.1 (Vangelis)
# Changelog 1.5: Drum mode now always lights ALL 64 pads in the quadrant
#   colours, regardless of the instrument. The Eka Pads special case
#   (only the lower-left 16 pads lit) was removed: the instrument
#   detection could fail on chains loaded later, and with all 64 pads
#   lit every pad visibly plays one of the 16 drum notes. New optional
#   DRUM_LAYOUT constant: "mirror" (default, all quadrants play drum
#   notes 36-51 like Ableton's drum rack) or "expand" (each quadrant
#   plays its own 16-note block: lower-left 36-51, lower-right 52-67,
#   upper-left 68-83, upper-right 84-99), so with an instrument that
#   maps more notes (e.g. a bigger sfizz drum kit) each quadrant can
#   address different sounds. The processor add/remove signal
#   repaint was removed along with the instrument detection (the
#   lighting no longer depends on the instrument).
# Version 1.4 (2026-12-10), tested on Zynthian V5.1 (Vangelis)
# Changelog 1.4: Robust drum-mode stabilization. Shift+Drum is also a NATIVE
#   hardware combo: around the driver's request the device can slip into
#   its native drum mode (clearing all pad LEDs) and can even swallow a
#   single "back to session" SysEx while it is still processing the combo.
#   A one-shot correction is therefore not enough (the colours used to
#   appear only on the second press). The driver now repeats "force session
#   mode + repaint" several times, spread over about a second, so the
#   lighting converges no matter when the hardware interferes. The drum
#   zone is also repainted when the Drum button is released (the native
#   combo can complete on release) and after a session-mode announcement.
# Changelog 1.3: Quadrant colours in drum mode. The four mirrored 4x4
#   quadrants now glow each in their own dim colour: lower-left blue,
#   lower-right red, upper-left green, upper-right yellow (pressed pads
#   flash at full brightness in their quadrant colour).
# Changelog 1.2: Instrument-aware drum zone lighting (blue). If the active
#   chain runs a known 16-pad drum instrument (Eka Pads), all 16 pads of
#   the lower-left quadrant light up immediately. With any other instrument
#   (e.g. a sfizz drum kit) all 64 pads light up: every pad plays one of the
#   16 drum notes (four mirrored quadrants). The drum zone is repainted
#   several times when entering drum mode because the device's hardware
#   mode switches can clear the pad LEDs at unpredictable moments.
# Changelog 1.1: Drum mode now runs driver-internal (device stays in session
#   mode) so the driver controls the pad LEDs: the drum zone (lower-left 4x4
#   quadrant, notes 36-51) glows dim blue and flashes on hit. The device's
#   hardware mode switches clear the pad LEDs, so the zone is repainted when
#   the device confirms session mode while the internal drum mode is active.
#   Note mode still uses the device's native note mode.
#
# Written by Anzound, based on the official Vangelis reference driver
# (zynthian_ctrldev_akai_apc_40_mk2 by Brian Walton / Fernando Moyano).
# Driver development assisted by Mistral Vibe AI (https://chat.mistral.ai).
#
# APC mini mk2 MIDI map (Session mode, cross-checked against the InMusic
# protocol documentation, third-party hardware-tested implementations and
# the official Akai user guide, manual version 1.7):
#
#   Pads (RGB):            Note 0x00-0x3F, note = row*8 + col (row 0 = BOTTOM row)
#   Track buttons 1-8:     Note 0x64-0x6B (red single-color LED)
#                          printed labels: Volume, Pan, Send, Device, ▲, ▼, ◀, ▶
#   Scene Launch 1-8:      Note 0x70-0x77 (green single-color LED)
#                          printed soft keys: Clip Stop, Solo, Mute, Rec Arm,
#                          Select, Drum, Note, Stop All Clips
#   Shift:                 Note 0x7A (no LED)
#   Faders 1-8:            CC 48-55 (channel 0)
#   Master fader:          CC 56 (channel 0)
#   Pad LED:               NoteOn, channel = behaviour, velocity = palette color
#   Button LED:            NoteOn, channel 0, velocity 0=off 1=on 2=blink
#   Mode announcement:     Device sends F0 47 7F 4F 62 00 01 <mode> F7 on change
#   Mode SysEx (set):      F0 47 7F 4F 62 00 01 <mode> F7 (0=Normal/Session)
#   Introduction SysEx:    F0 47 7F 4F 60 00 04 00 <maj> <min> <bugfix> F7
#   USB MIDI ports:        2 ports! "IN 1" = controller data (session pads,
#                          buttons, faders, SysEx), "IN 2" = note data played
#                          in drum/note mode. Zynthian loads one driver
#                          instance per port => hw_mode is a shared class
#                          attribute so both instances stay in sync.
#
# Control mapping (matches the labels printed on the device):
#   Pads:                 Zynbleton clips (col = chain, row = scene/phrase)
#   Scene buttons:         Launch phrase rows (scenes)
#   Track buttons:         Mode-dependent: stop chain / solo / mute / rec-arm /
#                          select chain (mode via Shift+Scene 1-5, like the
#                          printed soft keys)
#   Shift+Track 1-4:       Fader mode: Volume / Pan / Send / Device
#   Shift+Track 5-8:       Navigation: ARROW_UP / DOWN / LEFT / RIGHT
#   Shift+Scene 8:         Stop all clips (all sequences)
#   Shift+Pad:             Select chain & phrase, open pad editor
#   Shift+Scene 6:         Drum mode: pads play the active chain (4x4
#                          quadrants, Ableton drum-rack style). All 64 pads
#                          light up in quadrant colours: lower-left blue,
#                          lower-right red, upper-left green, upper-right
#                          yellow; pressed pads flash at full brightness in
#                          their quadrant colour. DRUM_LAYOUT selects the
#                          note mapping: "mirror" = all quadrants play the
#                          drum notes 36-51 (default), "expand" = each
#                          quadrant plays its own 16-note block
#                          (36-51 / 52-67 / 68-83 / 84-99).
#   Shift+Scene 7:         Note mode: pads play chromatic notes on the active
#                          chain (scale & octave configured on the device)
#   Exit play modes:       Scene 6/7 without Shift, Shift+Scene 1-5, or
#                          Shift+Scene 6/7 again (the device's native combo
#                          toggles the hardware; the driver follows the mode
#                          announcement back to session). NOTE: Shift+Drum
#                          and Shift+Note are consumed by the device's
#                          native firmware, so the driver learns about these
#                          switches from the device's mode announcements.
#   Recording:             Notes played in drum/note mode also feed the step
#                          sequencer record input (ZMOP_STEP), so pattern
#                          recording captures them like hardware input
#   Faders:                Chain levels / pan / send / active chain controls
#   Master fader:          Main mixbus level
#
# TODO / VERIFY ON HARDWARE:
#   1. dev_ids: check the exact device ID in webconf (MIDI) or the debug log
#      and adjust if the driver is not auto-loaded.
#   2. PAD_ROWS_INVERTED: if the pad grid appears vertically flipped compared
#      to the Zynbleton screen, set this to True.
#   3. The APC mini mk2 exposes 2 USB MIDI ports, so the log must show TWO
#      "driver bound to" lines (IN 1 + IN 2). If the second port is not
#      bound, check its exact name in webconf (MIDI) and add it to dev_ids.
#
# This program is free software; you can redistribute it and/or
# modify it under the terms of the GNU General Public License as
# published by the Free Software Foundation; either version 2 of
# the License, or any later version.
#
# ******************************************************************************

import logging
from time import sleep, monotonic

# Zynthian specific modules
from zyngine.ctrldev.zynthian_ctrldev_base import *
import zynautoconnect
from zyncoder.zyncore import lib_zyncore
from zynlibs.zynseq import zynseq
from zyngui import zynthian_gui_config
from zyngine.zynthian_chain_manager import MAX_NUM_MIDI_CHANS

# ------------------------------------------------------------------------------
# APC mini mk2 constants
# ------------------------------------------------------------------------------

# Button notes (input & LED feedback)
BTN_TRACK_1 = 0x64        # Track buttons 1-8 (0x64-0x6B), bottom row
BTN_SCENE_1 = 0x70        # Scene Launch buttons 1-8 (0x70-0x77), right column
BTN_SHIFT = 0x7A          # Shift button (no LED)

# Faders (CC, channel 0)
CC_FADER_1 = 48           # Channel faders 1-8 (CC 48-55)
CC_MASTER_FADER = 56      # Master fader (CC 56)

# MIDI channel (0-based) selects pad LED behaviour:
CHAN_LED_DIM = 1          # 0x91 => solid, 25% brightness
CHAN_LED_SOLID = 6        # 0x96 => solid, 100% brightness
CHAN_LED_BLINK = 14       # 0x9D => blinking 1/8

# Special palette colours (velocity byte of pad LED NoteOn)
COL_OFF = 0
COL_EMPTY_GREY = 1        # grey, like PAD_COLOUR_EMPTY on screen
COL_RED = 72              # like LAUNCHER_STOPPING_COLOUR ("apc": 72)

# Fallback group colours (velocity per group 0..32): the "apc" palette values
# from zynthian_gui_config.LAUNCHER_COLOUR, the same colour table the Zynbleton
# screen uses for its pads. The driver prefers the live config table; this list
# is only a safety net in case the config lookup ever fails.
GROUP_COLOURS_FALLBACK = [
    45, 13, 53, 33, 60, 80, 57, 37,   # MIDI channels 1..16
    1, 127, 16, 4, 69, 20, 65, 10,   #
    10, 65, 20, 69, 4, 16, 127, 1,   # Clip launchers (reversed 1..16)
    37, 57, 80, 60, 33, 53, 13, 45,  #
    1,                               # Main / phrase launcher: grey
]


def get_group_colour(group):
    """Pad LED velocity of the group colour, matching the on-screen Zynbleton palette

    Uses zynthian_gui_config.LAUNCHER_COLOUR, so hardware pads always show the
    same colour as the pads on the Zynbleton screen (blue, yellow, magenta,
    lime green, orange, ... for groups 1..16).
    """
    try:
        return zynthian_gui_config.LAUNCHER_COLOUR[group]["apc"]
    except:
        try:
            return GROUP_COLOURS_FALLBACK[group % len(GROUP_COLOURS_FALLBACK)]
        except:
            return COL_OFF

# Track button modes (Shift + Scene Launch 1-5, printed soft keys)
TRACK_MODE_STOP = 0       # Stop the chain's playing sequences (Akai default)
TRACK_MODE_SOLO = 1
TRACK_MODE_MUTE = 2
TRACK_MODE_RECORD = 3     # Audio record-arm
TRACK_MODE_SELECT = 4     # Select chain

# Fader modes (Shift + Track buttons 1-4, printed labels)
FADER_MODE_VOLUME = 0
FADER_MODE_PAN = 1
FADER_MODE_SEND = 2
FADER_MODE_DEVICE = 3

# Device modes (SysEx mode values & announcements)
DEV_MODE_SESSION = 0     # Session/Normal mode: pads = Zynbleton clips
DEV_MODE_NOTE = 1        # Note mode: pads play chromatic notes
DEV_MODE_DRUM = 2        # Drum mode: pads play drum notes (channel 10 input)

# Base note of the 4x4 drum quadrants (36 = C1, GM "Bass Drum 1")
DRUM_BASE_NOTE = 36

# Drum mode LED zone: the pads play drum notes mirrored or expanded across
# four identical 4x4 quadrants (see DRUM_LAYOUT). All 64 pads glow in their
# quadrant's dim colour so the quadrants are visible at a glance: lower-left
# blue, lower-right red, upper-left green, upper-right yellow. Pads flash
# at full brightness in their quadrant colour while held.
DRUM_ZONE_ROWS = 4         # Hardware rows 0-3 = bottom pad rows (quadrant edge)
DRUM_ZONE_COLS = 4         # Hardware cols 0-3 = left pad columns (quadrant edge)
COL_DRUM_PAD = 45          # blue (lower-left quadrant)
COL_DRUM_PAD_LR = 72       # red (lower-right quadrant)
COL_DRUM_PAD_UL = 33       # lime green (upper-left quadrant)
COL_DRUM_PAD_UR = 13       # yellow (upper-right quadrant)

# Drum mode note layout:
#   "mirror" (default): all four quadrants play the drum notes 36-51
#     (Ableton drum-rack style; the quadrants are mirrors of each other).
#   "expand": each quadrant plays its own 16-note block:
#     lower-left 36-51, lower-right 52-67, upper-left 68-83,
#     upper-right 84-99. With an instrument that maps more notes
#     (e.g. a bigger sfizz drum kit) each quadrant can address
#     different sounds / kits.
DRUM_LAYOUT = "mirror"

# Mode request debounce: entering drum mode can block the MIDI thread for
# about a second while the lighting stabilizes. A second press of the same
# button during that window would toggle straight back out (which used to
# look like "cannot enter the mode"). Mode requests closer together than
# this many seconds are ignored - press ONCE and give the driver a moment.
MODE_REQUEST_LOCKOUT = 1.5

# Shift+Drum exit window: during driver-internal drum mode the device sits
# in session mode, so the Shift button note-on always arrives. A drum
# announcement while Shift is held or within this many seconds after a
# Shift press is therefore the user's Shift+Drum EXIT combo; without a
# Shift press it is a native slip (stabilize instead of exiting).
SHIFT_COMBO_WINDOW = 1.0

# Drum mode announcement guards: "drum announced while in drum mode" right
# after entering is a native slip (stabilize), later it is the user's exit.
# "session announced while in drum mode" right after one of our force-session
# SysEx is a confirmation (repaint only), later it is the user's exit.
DRUM_ENTRY_GUARD = 3.0
FORCE_CONFIRM_WINDOW = 1.0

# Diagnostic file log: the Vangelis GUI does not forward INFO logging to
# the journal, so remote diagnosis writes a plain file we can cat via SSH.
DIAG_LOG = "/tmp/apc_mini_mk2_driver.log"


def _diag(msg):
    """Append a timestamped line to the driver's diagnostic log file"""
    try:
        with open(DIAG_LOG, "a") as f:
            f.write(f"{monotonic():12.2f} {msg}\n")
    except Exception:
        pass


def get_drum_pad_colour(idx):
    """Quadrant colour of drum pad <idx> (0 = bottom-left pad)

    Lower-left quadrant => blue, lower-right => red, upper-left => green,
    upper-right => yellow. Colour values are "apc" palette velocities from
    zynthian_gui_config.LAUNCHER_COLOUR (blue 45, red 72, lime green 33,
    yellow 13), matching the Zynbleton screen palette.
    """
    row = idx // 8  # 0 = bottom pad row
    col = idx % 8
    if row < DRUM_ZONE_ROWS:
        return COL_DRUM_PAD if col < DRUM_ZONE_COLS else COL_DRUM_PAD_LR
    return COL_DRUM_PAD_UL if col < DRUM_ZONE_COLS else COL_DRUM_PAD_UR

# If the pad grid appears vertically flipped compared to the Zynbleton screen,
# set this to True (see TODO / VERIFY ON HARDWARE above)
PAD_ROWS_INVERTED = False


class zynthian_ctrldev_akai_apc_mini_mk2(zynthian_ctrldev_zynpad, zynthian_ctrldev_zynmixer):

    dev_ids = ["APC mini mk2 Control", "APC mini mk2 Notes"]
    driver_name = "APC mini mk2"
    driver_description = "Akai APC mini mk2: Zynbleton/ZynPad clip launcher with scene launcher, " \
                         "mode-dependent track buttons (stop/solo/mute/rec-arm/select), " \
                         "fader modes (volume/pan/send/device) and navigation with LED feedback"

    # The APC mini mk2 exposes TWO USB MIDI ports: "IN 1" carries the controller
    # data (session pads, buttons, faders, SysEx), "IN 2" carries the note data
    # played in drum/note mode. Zynthian loads one driver instance per port, so
    # hw_mode and _held_notes are CLASS attributes shared by all instances.
    hw_mode = DEV_MODE_SESSION  # Current device mode (session/note/drum)
    _held_notes = set()         # Notes held in drum/note play mode
    _last_mode_request = 0.0   # monotonic time of the last mode request (debounce)
    _drum_entered_at = 0.0      # monotonic time of the last drum-mode entry
    _last_force_at = 0.0        # monotonic time of the last force-session SysEx
    _last_shift_on_at = 0.0     # monotonic time of the last Shift note-on

    # Function to initialise class
    def __init__(self, state_manager, idev_in, idev_out=None):
        super().__init__(state_manager, idev_in, idev_out)
        self.cols = 8   # 8 tracks / chains
        self.rows = 8   # 8 scenes / phrases
        self._shift = False            # True whilst shift button is held
        self.track_mode = TRACK_MODE_STOP
        self.fader_mode = FADER_MODE_VOLUME
        self._pad_playing = [[False] * self.cols for _ in range(self.rows)]
        self._fader_mode_btn = None    # Track button index lit as fader mode indicator
        # hw_mode & _held_notes are shared class attributes (see class body)

    # --------------------------------------------------------------------------
    # Helper: send manufacturer SysEx (F0 47 7F 4F <data> F7)
    # --------------------------------------------------------------------------

    def send_sysex(self, data):
        if self.idev_out is None:
            return
        msg = bytes([0xF0, 0x47, 0x7F, 0x4F]) + data + bytes([0xF7])
        logging.debug("APC mini mk2 SYSEX => " + msg.hex(" "))
        lib_zyncore.dev_send_midi_event(self.idev_out, msg, len(msg))

    def set_hw_mode(self, mode):
        """React to a device mode change (0=session, 1=note, 2=drum)

        Called when the device announces a mode change via SysEx or when the
        driver switches the mode itself. In drum / note mode the pads play
        notes on the active chain; the hardware then manages its own pad LEDs.
        """
        if mode == self.hw_mode:
            _diag(f"set_hw_mode {mode} == current, ignored")
            return
        _diag(f"set_hw_mode {self.__class__.hw_mode} -> {mode}")
        self.__class__.hw_mode = mode  # Class attribute => syncs all port instances
        if mode == DEV_MODE_DRUM:
            self.__class__._drum_entered_at = monotonic()
        # Release any notes still held from the previous mode
        for note in list(self._held_notes):
            self.play_note_off(note)
        if mode == DEV_MODE_SESSION:
            # Give the device a moment to apply the change, then restore
            # the Zynbleton clip colours on the pads
            sleep(0.1)
            self.refresh()
        else:
            name = "note" if mode == DEV_MODE_NOTE else "drum"
            logging.info(f"APC mini mk2: {name} mode - pads play the active chain")
            if mode == DEV_MODE_DRUM:
                # The device's hardware mode switches can clear the pad LEDs
                # at unpredictable moments during and after the transition,
                # and a single "back to session" SysEx can be swallowed while
                # the device is still processing the native Shift+Drum combo.
                # Repeat force+repaint spread out over ~1s until it sticks.
                sleep(0.1)
                self.stabilize_drum_leds()

    def request_hw_mode(self, mode):
        """Switch the device to session / note / drum mode via SysEx

        Drum mode is driver-internal: the device STAYS in session mode so the
        driver keeps full control of the pad LEDs (session mode is the only
        mode with the proven LED feedback channel/velocity semantics). Pads
        then arrive as session notes 0-63 and are translated to drum notes.
        Note mode uses the device's native note mode as before.

        Mode requests are debounced (MODE_REQUEST_LOCKOUT): mode entry can
        block the MIDI thread for a second while the drum lighting
        stabilizes, and a second impatient press during that window would
        otherwise toggle straight back out.
        """
        now = monotonic()
        if now - self.__class__._last_mode_request < MODE_REQUEST_LOCKOUT:
            logging.debug("APC mini mk2: mode request debounced")
            _diag(f"request mode={mode} DEBOUNCED")
            return
        self.__class__._last_mode_request = now
        _diag(f"request mode={mode}")
        if mode == DEV_MODE_DRUM:
            self.send_sysex(bytes.fromhex("62 00 01 00"))  # keep device in session mode
        else:
            self.send_sysex(bytes.fromhex(f"62 00 01 {mode:02X}"))
        self.set_hw_mode(mode)

    # --------------------------------------------------------------------------
    # Play modes (drum / note): pads play notes on the active chain
    # --------------------------------------------------------------------------

    def get_play_midi_chan(self):
        """MIDI channel of the active chain (receives the played notes)"""
        try:
            chain = self.chain_manager.active_chain
            if chain is not None and chain.midi_chan is not None:
                return chain.midi_chan
        except:
            pass
        return None

    def play_note_on(self, note, vel):
        """Send a note-on to the active chain (drum / note play modes)"""
        chan = self.get_play_midi_chan()
        if chan is None:
            return
        vel = max(1, vel)
        try:
            lib_zyncore.ui_send_note_on(chan, note, vel)
            self._held_notes.add(note)
        except Exception as e:
            logging.warning(f"APC mini mk2: can't play note {note} => {e}")
        # Also feed the step sequencer record input (zynseq jack "input"
        # port, connected from ZMOP_STEP), so played notes are recorded
        # into patterns like they would be from a hardware controller
        try:
            lib_zyncore.zmop_send_note_on(lib_zyncore.zmop_get_step_index(), chan, note, vel)
        except Exception:
            pass

    def play_note_off(self, note, vel=0):
        """Send a note-off to the active chain (drum / note play modes)"""
        chan = self.get_play_midi_chan()
        if chan is None or note not in self._held_notes:
            return
        try:
            lib_zyncore.ui_send_note_off(chan, note, vel)
        except Exception as e:
            logging.warning(f"APC mini mk2: can't stop note {note} => {e}")
        # Also end the note in the step sequencer record input
        try:
            lib_zyncore.zmop_send_note_off(lib_zyncore.zmop_get_step_index(), chan, note, vel)
        except Exception:
            pass
        self._held_notes.discard(note)

    def play_drum_pad(self, note, vel):
        """Drum mode pad event => 4x4 quadrants like Ableton's 16-slot drum rack

        In the driver-internal drum mode the pads arrive as session notes
        0-63 (native-mode pads >= 0x40 on channel 10 are still accepted).
        The 8x8 matrix splits into four identical 4x4 quadrants. Depending
        on DRUM_LAYOUT the quadrants either all play the drum notes 36-51
        ("mirror", default) or each quadrant plays its own 16-note block
        ("expand": 36-51 / 52-67 / 68-83 / 84-99). All pads are lit in
        their quadrant's colour (see get_drum_pad_colour).
        """
        idx = note - 0x40 if note >= 0x40 else note  # Pad index, 0 = bottom-left
        if not 0 <= idx < 64:
            return
        row = idx // 8  # 0 = bottom pad row
        col = idx % 8
        if DRUM_LAYOUT == "expand":
            # Quadrant note blocks: lower-left 36-51, lower-right 52-67,
            # upper-left 68-83, upper-right 84-99
            q = (2 if row >= DRUM_ZONE_ROWS else 0) + (1 if col >= DRUM_ZONE_COLS else 0)
            dnote = DRUM_BASE_NOTE + q * 16 + (row % 4) * 4 + (col % 4)
        else:
            # All quadrants mirror the drum notes 36-51
            dnote = DRUM_BASE_NOTE + (row % 4) * 4 + (col % 4)
        if vel > 0:
            self.play_note_on(dnote, vel)
            # Flash the pressed pad at full brightness in its quadrant colour.
            # The idle lighting is painted exclusively by refresh_drum_leds
            # (all 64 pads in their quadrant colours), so no extra pad LEDs
            # are touched here.
            if self.idev_out is not None:
                lib_zyncore.dev_send_note_on(self.idev_out, CHAN_LED_SOLID, idx, get_drum_pad_colour(idx))
        else:
            self.play_note_off(dnote)
            # Restore idle lighting of the pressed pad: its drum note was just
            # played, so it stays lit dim in its quadrant colour; the mirrors
            # keep their state
            if self.idev_out is not None:
                lib_zyncore.dev_send_note_on(self.idev_out, CHAN_LED_DIM, idx, get_drum_pad_colour(idx))

    def refresh_drum_leds(self):
        """Light all 64 pads in their quadrant's dim colour

        The lighting is independent of the active instrument: every pad
        plays one of the drum notes (mirrored or expanded across the four
        quadrants, see DRUM_LAYOUT), so all 64 pads are always lit. Each
        quadrant glows in its own dim colour (lower-left blue, lower-right
        red, upper-left green, upper-right yellow).
        """
        if self.idev_out is None:
            return
        for idx in range(0x40):
            lib_zyncore.dev_send_note_on(self.idev_out, CHAN_LED_DIM, idx, get_drum_pad_colour(idx))

    def stabilize_drum_leds(self, passes=3, delay=0.12):
        """Force session mode + repaint the drum zone until the lighting sticks

        Shift+Drum is also a NATIVE hardware combo: around the driver's
        request the device can slip into its native drum mode (clearing
        all pad LEDs) and it can even swallow a single "back to session"
        SysEx while it is still processing the combo. A one-shot
        correction is therefore not enough. This repeats the pair
        (force session mode, repaint), spaced out over about a second:
        once the hardware has really settled in session mode, the
        trailing repaints persist and the quadrant colours stay visible.
        """
        for _ in range(passes):
            self.__class__._last_force_at = monotonic()
            self.send_sysex(bytes.fromhex("62 00 01 00"))
            sleep(delay)
            self.refresh_drum_leds()
            sleep(delay)
        _diag("stabilize done")

    # --------------------------------------------------------------------------
    # Driver lifecycle
    # --------------------------------------------------------------------------

    def init(self):
        # Log the MIDI port of this instance (the APC mini mk2 exposes 2 ports,
        # so Zynthian runs one driver instance per port)
        try:
            logging.info(f"APC mini mk2: driver bound to '{zynautoconnect.get_midi_in_devid(self.idev)}'")
        except:
            pass
        # Introduction message: must be sent before any other device-specific message
        self.send_sysex(bytes.fromhex("60 00 04 00 01 00 00"))
        # Force "Normal" (session) mode so pads send notes 0-63 on channel 0
        self.send_sysex(bytes.fromhex("62 00 01 00"))
        sleep(0.05)
        self._shift = False
        self._fader_mode_btn = None
        self.__class__.hw_mode = DEV_MODE_SESSION
        self.set_scroll_mode(SCROLL_MODE_GUI_SEL)
        super().init()
        self.refresh_track_leds()

    def end(self):
        self._shift = False
        self._fader_mode_btn = None
        for note in list(self._held_notes):  # Release held play-mode notes
            self.play_note_off(note)
        super().end()  # Base classes switch LEDs off and unregister signals

    # --------------------------------------------------------------------------
    # ZynPad / Zynbleton LED feedback
    # --------------------------------------------------------------------------

    def update_pad(self, row, col, pad_info):
        """Update the pad at row,col (row 0 = top row of the Zynbleton view)

        row - phrase row (0 = top)
        col - chain column (0 = left) or self.cols for the phrase launcher
        pad_info - dictionary with sequence info ("state", "group", "empty", "repeat")
        """
        if self.idev_out is None:
            return

        # Phrase launcher => Scene Launch buttons (green single-color LEDs)
        if col >= self.cols:
            if not 0 <= row < 8:
                return
            velocity = 0
            try:
                state = pad_info["state"]
                if state in (zynseq.SEQ_PLAYING, zynseq.SEQ_CHILD_PLAYING):
                    velocity = 2  # blink whilst playing
                elif not pad_info["empty"]:
                    velocity = 1  # solid if phrase exists / has content
            except:
                pass
            lib_zyncore.dev_send_note_on(self.idev_out, 0, BTN_SCENE_1 + row, velocity)
            return

        # In drum / note mode this driver manages the pad LEDs itself
        # (drum zone lighting, see refresh_drum_leds); only keep the
        # play-state tracking for the Track button LEDs
        if self.hw_mode != DEV_MODE_SESSION:
            playing = False
            try:
                playing = pad_info["state"] in (zynseq.SEQ_PLAYING, zynseq.SEQ_CHILD_PLAYING)
            except:
                pass
            self._pad_playing[row][col] = playing
            if self.track_mode == TRACK_MODE_STOP:
                self.update_track_led(col)
            return

        # Clip launcher pads (RGB), colours matching the on-screen Zynbleton view
        playing = False
        color = COL_EMPTY_GREY
        led_chan = CHAN_LED_DIM
        try:
            state = pad_info["state"]
            group = pad_info["group"]
            playing = state in (zynseq.SEQ_PLAYING, zynseq.SEQ_CHILD_PLAYING)
            if not pad_info["empty"]:
                color = get_group_colour(group)
                if playing:
                    led_chan = CHAN_LED_SOLID  # solid 100%: playing
                elif state == zynseq.SEQ_STARTING:
                    led_chan = CHAN_LED_BLINK  # blink: queued / starting
                elif state in (zynseq.SEQ_STOPPING, zynseq.SEQ_STOPPING_SYNC,
                               zynseq.SEQ_FORCED_STOP, zynseq.SEQ_CHILD_STOPPING):
                    color = COL_RED            # red blink: stopping
                    led_chan = CHAN_LED_BLINK
                else:
                    led_chan = CHAN_LED_DIM    # dim 25%: stopped
        except:
            pass

        self._pad_playing[row][col] = playing
        if self.track_mode == TRACK_MODE_STOP:
            self.update_track_led(col)
        lib_zyncore.dev_send_note_on(self.idev_out, led_chan, self.xy_to_pad_note(row, col), color)

    def pad_off(self, col, row):
        """Light-off the pad specified with column & row"""
        if self.idev_out is None:
            return
        if col >= self.cols:
            if 0 <= row < 8:
                lib_zyncore.dev_send_note_on(self.idev_out, 0, BTN_SCENE_1 + row, 0)
        elif self.hw_mode != DEV_MODE_SESSION:
            # Drum / note mode: hardware manages its own pad LEDs
            self._pad_playing[row][col] = False
            if self.track_mode == TRACK_MODE_STOP:
                self.update_track_led(col)
        else:
            self._pad_playing[row][col] = False
            if self.track_mode == TRACK_MODE_STOP:
                self.update_track_led(col)
            lib_zyncore.dev_send_note_on(self.idev_out, 0, self.xy_to_pad_note(row, col), 0)

    # --------------------------------------------------------------------------
    # Track button LEDs (mode-dependent mixer / launcher feedback)
    # --------------------------------------------------------------------------

    def update_track_led(self, pos):
        """Update a Track button LED according to the current track mode"""
        if self.idev_out is None or not 0 <= pos < self.cols:
            return
        if self.track_mode == TRACK_MODE_STOP:
            # LED on if any sequence in this chain column is playing
            on = any(self._pad_playing[row][pos] for row in range(self.rows))
        elif self.track_mode == TRACK_MODE_SOLO:
            on = self.get_mixer_param("solo", pos) > 0
        elif self.track_mode == TRACK_MODE_MUTE:
            on = self.get_mixer_param("mute", pos) == 0  # LED on = audible
        elif self.track_mode == TRACK_MODE_RECORD:
            on = self.get_mixer_param("record", pos) > 0
        elif self.track_mode == TRACK_MODE_SELECT:
            try:
                chain = self.chain_manager.active_chain
                on = chain is not None and \
                    self.chain_ids_filtered[self.scroll_h + pos] == chain.chain_id
            except:
                on = False
        else:
            on = False
        lib_zyncore.dev_send_note_on(self.idev_out, 0, BTN_TRACK_1 + pos, 1 if on else 0)

    def refresh_track_leds(self):
        for pos in range(min(self.cols, len(self.chain_ids_filtered))):
            self.update_track_led(pos)

    def set_track_mode(self, mode):
        """Set the function of the Track buttons (Shift + Scene 1-5)"""
        self.track_mode = mode
        self.refresh_track_leds()

    def on_active_chain(self, active_chain_id=None):
        if active_chain_id is None:
            active_chain_id = self.chain_manager.active_chain.chain_id
        super().on_active_chain(active_chain_id)
        if self.track_mode == TRACK_MODE_SELECT:
            self.refresh_track_leds()

    # --------------------------------------------------------------------------
    # Mixer signal feedback
    # --------------------------------------------------------------------------

    def update_mixer_strip(self, chan, symbol, value, mixbus=False):
        """Mirror mixer changes (solo/mute/record) on the Track button LEDs"""
        if self.idev_out is None:
            return
        mode_symbol = {
            TRACK_MODE_SOLO: "solo",
            TRACK_MODE_MUTE: "mute",
            TRACK_MODE_RECORD: "record",
        }.get(self.track_mode)
        if symbol != mode_symbol:
            return
        try:
            pos = self.chain_manager.get_pos_by_mixer_chan(chan, mixbus) - self.scroll_h
        except TypeError:
            return
        self.update_track_led(pos)

    def refresh(self):
        super().refresh()
        self.refresh_track_leds()
        if self.hw_mode == DEV_MODE_DRUM:
            # Drum mode: keep the drum zone lighting up to date
            self.refresh_drum_leds()

    # --------------------------------------------------------------------------
    # Light off everything
    # --------------------------------------------------------------------------

    def light_off(self):
        if self.idev_out is None:
            return
        if self.hw_mode == DEV_MODE_DRUM:
            # Drum mode: the driver owns the pad LEDs, keep the drum zone lit
            self.refresh_drum_leds()
        else:
            for note in range(0x40):  # 64 RGB pads
                lib_zyncore.dev_send_note_on(self.idev_out, 0, note, 0)
        for note in range(BTN_TRACK_1, BTN_TRACK_1 + 8):  # Track buttons
            lib_zyncore.dev_send_note_on(self.idev_out, 0, note, 0)
        for note in range(BTN_SCENE_1, BTN_SCENE_1 + 8):  # Scene Launch buttons
            lib_zyncore.dev_send_note_on(self.idev_out, 0, note, 0)

    # --------------------------------------------------------------------------
    # State persistence (snapshots)
    # --------------------------------------------------------------------------

    def get_state(self):
        state = super().get_state()
        state["track_mode"] = self.track_mode
        state["fader_mode"] = self.fader_mode
        return state

    def set_state(self, state):
        super().set_state(state)
        if "track_mode" in state:
            self.set_track_mode(state["track_mode"])
        if "fader_mode" in state:
            self.fader_mode = state["fader_mode"]

    # --------------------------------------------------------------------------
    # Coordinate mapping helpers
    # --------------------------------------------------------------------------

    def xy_to_pad_note(self, row, col):
        """Convert (row, col) of the Zynbleton view to a pad note number"""
        if PAD_ROWS_INVERTED:
            return row * 8 + col
        # Notes 0-7 are the BOTTOM pad row => top view row uses highest notes
        return (self.rows - 1 - row) * 8 + col

    def pad_note_to_phrase(self, note):
        """Convert a pad note number to the phrase row (0 = top view row)"""
        row = note // 8  # 0 = bottom pad row
        if PAD_ROWS_INVERTED:
            return row + self.scroll_v
        return (self.rows - 1 - row) + self.scroll_v

    # --------------------------------------------------------------------------
    # MIDI event handler
    # --------------------------------------------------------------------------

    def midi_event(self, ev):
        # SysEx
        if ev[0] == 0xF0:
            logging.info(f"APC mini mk2 SysEx => {ev.hex(' ')}")
            _diag(f"sysex in {ev.hex(' ')}")
            try:
                # Mode change announcement: F0 47 7F 4F 62 00 01 <mode> F7
                if len(ev) >= 9 and ev[4] == 0x62 and ev[5] == 0x00 and ev[6] == 0x01:
                    # Mode change announcement: F0 47 7F 4F 62 00 01 <mode> F7
                    # IMPORTANT (verified with the diagnostic log on real
                    # hardware): Shift+Drum / Shift+Note are consumed by the
                    # device's NATIVE firmware. The button note-ons never
                    # reach the driver; the only reliable signal is the mode
                    # announcement the device sends when its native combo
                    # switches the mode. The driver therefore drives its
                    # state machine FROM the announcements:
                    #   session + note/drum announcement  => enter that mode
                    #   note + session/drum announcement   => switch
                    #   drum + note announcement           => switch to note
                    #   drum + drum while Shift is held or
                    #        recent                       => user's Shift+Drum
                    #        EXIT => back to the session launcher
                    #   drum + drum without Shift         => native slip =>
                    #        stabilize (force back to session + repaint)
                    #   drum + session shortly after one of our force-session
                    #        SysEx => confirmation => repaint only
                    #   drum + session later               => user toggled
                    #        the device from native drum => exit
                    ev7 = ev[7]
                    hw = self.__class__.hw_mode
                    now = monotonic()
                    _diag(f"announcement mode={ev7} hw={hw}")
                    if hw == DEV_MODE_SESSION:
                        if ev7 in (DEV_MODE_NOTE, DEV_MODE_DRUM):
                            # Native combo entered a play mode: follow it
                            self.set_hw_mode(ev7)
                    elif hw == DEV_MODE_NOTE:
                        if ev7 in (DEV_MODE_SESSION, DEV_MODE_DRUM):
                            # Native combo left note mode: follow it
                            self.set_hw_mode(ev7)
                    elif hw == DEV_MODE_DRUM:
                        if ev7 == DEV_MODE_NOTE:
                            # Shift+Note while in drum mode: switch to note
                            self.set_hw_mode(DEV_MODE_NOTE)
                        elif ev7 == DEV_MODE_DRUM:
                            # Verified with the 2.1 diagnostic log: during
                            # driver-internal drum mode the device sits in
                            # session mode, so the Shift note-on ALWAYS
                            # arrives and marks this announcement as the
                            # user's Shift+Drum EXIT combo - at any time,
                            # even right after entering drum mode. Without
                            # a Shift press it is a native slip.
                            shifted = (self._shift or
                                       now - self.__class__._last_shift_on_at < SHIFT_COMBO_WINDOW)
                            if shifted:
                                # User pressed Shift+Drum while in drum
                                # mode: exit to the session launcher.
                                logging.info("APC mini mk2: Shift+Drum exit "
                                             "=> session launcher")
                                _diag("drum exit (shift combo) -> session")
                                self.send_sysex(bytes.fromhex("62 00 01 00"))
                                self.set_hw_mode(DEV_MODE_SESSION)
                            elif now - self.__class__._drum_entered_at < DRUM_ENTRY_GUARD:
                                # Native slip right after entering drum mode:
                                # force the device back to session + repaint
                                logging.info("APC mini mk2: device slipped into native "
                                             "drum mode => stabilizing session mode")
                                _diag("native slip -> stabilize")
                                self.stabilize_drum_leds()
                            else:
                                # Late drum announcement without Shift: the
                                # device re-applied its native combo state.
                                # Treat it as an exit so the user is never
                                # trapped in drum mode.
                                logging.info("APC mini mk2: Shift+Drum exit "
                                             "=> session launcher")
                                _diag("drum exit (late, no shift) -> session")
                                self.send_sysex(bytes.fromhex("62 00 01 00"))
                                self.set_hw_mode(DEV_MODE_SESSION)
                        else:  # ev7 == DEV_MODE_SESSION
                            if now - self.__class__._last_force_at < FORCE_CONFIRM_WINDOW:
                                # Our own force-session SysEx was confirmed:
                                # repaint the drum zone only, stay in drum mode
                                logging.debug("APC mini mk2: session confirmed "
                                              "(driver-internal drum mode) => repaint drum zone")
                                for _ in range(2):
                                    self.refresh_drum_leds()
                                    sleep(0.12)
                            else:
                                # No recent force of ours: the user toggled
                                # the device (from native drum) to session
                                # => exit drum mode
                                logging.info("APC mini mk2: device back in session "
                                             "=> exit drum mode")
                                _diag("drum exit (session announce) -> session")
                                self.set_hw_mode(DEV_MODE_SESSION)
                # Introduction response: current fader values (informational)
                elif len(ev) >= 16 and ev[4] == 0x61:
                    logging.debug(f"APC mini mk2 fader values: {list(ev[7:16])}")
            except:
                pass
            return True

        if self.state_manager.power_save_mode:
            return True

        evtype = (ev[0] >> 4) & 0x0F
        chan = ev[0] & 0x0F
        note = ev[1] & 0x7F
        val = ev[2] & 0x7F

        if evtype == 0xB:
            # Faders
            if CC_FADER_1 <= note <= CC_FADER_1 + 7:
                pos = self.scroll_h + note - CC_FADER_1
                if self.fader_mode == FADER_MODE_VOLUME:
                    self.set_mixer_param("level", pos, val / 127.0)
                elif self.fader_mode == FADER_MODE_PAN:
                    self.set_mixer_param("balance", pos, val / 64.0 - 1.0)
                elif self.fader_mode == FADER_MODE_SEND:
                    send_id = self.chain_manager.get_send_id(0)
                    if send_id is not None:
                        self.set_mixer_param(f"send_{send_id}_level", pos, val / 127.0)
                elif self.fader_mode == FADER_MODE_DEVICE:
                    # Fader i controls controller i of the active chain
                    try:
                        zctrl = self.chain_manager.active_chain.zctrls[note - CC_FADER_1]
                        zctrl.midi_control_change(val)
                    except:
                        pass
            elif note == CC_MASTER_FADER:
                self.set_mixer_param("level", -1, val / 127.0)
            return True

        elif evtype == 0x9 and val > 0:
            # Note on
            if note >= 0x40:
                # Track / Scene / Shift buttons: log for remote diagnosis.
                # (Pads 0-63 are NOT logged - they would flood the file.)
                _diag(f"note-on {note:#04x} chan={chan} val={val}")
            # Drum / note play modes: pads play notes on the active chain
            if self.hw_mode != DEV_MODE_SESSION:
                if self.hw_mode == DEV_MODE_DRUM and note < 0x40:
                    # Driver-internal drum mode (device in session mode):
                    # pads 0-63 => 4x4 drum quadrants (notes 36-51)
                    self.play_drum_pad(note, val)
                    return True
                if chan == 9:
                    # Native drum mode pads arrive on MIDI channel 10 (index 9)
                    self.play_drum_pad(note, val)
                    return True
                elif note < 0x60:
                    # Note mode: chromatic notes below the button ranges
                    self.play_note_on(note, val)
                    return True
                # Track / Scene Launch / Shift buttons keep working below

            # Clip launcher pads => Zynbleton clips (chain column, phrase row)
            if note < 0x40:
                col = note % 8
                pos = self.scroll_h + col
                phrase = self.pad_note_to_phrase(note)
                chain = self.get_filtered_chain_by_index(pos)
                if chain is None or chain.midi_chan is None:
                    return True
                if self._shift:
                    # Shift + Pad: select chain & phrase, open pad editor
                    try:
                        self.chain_manager.set_active_chain_by_id(chain.chain_id)
                        self.zynseq.select_phrase(phrase)
                        self.state_manager.send_cuia("EDIT_PAD")  # Queued: the UI thread opens the editor
                    except Exception as e:
                        logging.warning(f"APC mini mk2: Can't open pad editor => {e}")
                else:
                    self.zynseq.libseq.togglePlayState(self.zynseq.scene, phrase, chain.midi_chan)

            # Track buttons
            elif BTN_TRACK_1 <= note < BTN_TRACK_1 + 8:
                idx = note - BTN_TRACK_1
                pos = self.scroll_h + idx
                if self._shift:
                    if idx < 4:
                        # Fader modes (printed labels: Volume, Pan, Send, Device)
                        self.fader_mode = idx
                        self._fader_mode_btn = idx
                        lib_zyncore.dev_send_note_on(self.idev_out, 0, note, 1)
                    else:
                        # Navigation (printed: ▲, ▼, ◀, ▶)
                        cuia = ("ARROW_UP", "ARROW_DOWN", "ARROW_LEFT", "ARROW_RIGHT")[idx - 4]
                        self.state_manager.send_cuia(cuia)
                elif self.track_mode == TRACK_MODE_STOP:
                    # Stop all sequences of this chain (like Ableton clip stop)
                    midi_chan = self.get_filtered_midi_chan_by_index(pos)
                    if midi_chan is not None:
                        for phrase in range(self.zynseq.phrases):
                            self.zynseq.libseq.setPlayState(
                                self.zynseq.scene, phrase, midi_chan, zynseq.SEQ_STOPPING)
                elif self.track_mode == TRACK_MODE_SOLO:
                    self.toggle_mixer_param("solo", pos)
                elif self.track_mode == TRACK_MODE_MUTE:
                    self.toggle_mixer_param("mute", pos)
                elif self.track_mode == TRACK_MODE_RECORD:
                    self.toggle_mixer_param("record", pos)
                elif self.track_mode == TRACK_MODE_SELECT:
                    try:
                        self.chain_manager.set_active_chain_by_id(self.chain_ids_filtered[pos])
                    except:
                        pass

            # Scene Launch buttons (printed soft keys: Clip Stop, Solo, Mute,
            # Rec Arm, Select, Drum, Note, Stop All Clips)
            elif BTN_SCENE_1 <= note < BTN_SCENE_1 + 8:
                idx = note - BTN_SCENE_1
                if self._shift:
                    if idx < 5:
                        if self.hw_mode != DEV_MODE_SESSION:
                            # Shift + Soft Key 1-5: back to session mode
                            self.request_hw_mode(DEV_MODE_SESSION)
                        else:
                            # Select the Track buttons function
                            self.set_track_mode(idx)
                    elif idx == 5:
                        # Shift + Drum: pads play drum notes on the active
                        # chain. NOTE: on real hardware this combo is usually
                        # consumed by the device's native firmware, so the
                        # button note never arrives here; the driver then
                        # follows the device's mode announcement (see
                        # midi_event). This request is only a fallback.
                        # If the note-on DOES arrive while we are already in
                        # drum mode, it is the user's EXIT press: go back to
                        # the session launcher (real toggle semantics).
                        if self.hw_mode == DEV_MODE_DRUM:
                            self.request_hw_mode(DEV_MODE_SESSION)
                        else:
                            self.request_hw_mode(DEV_MODE_DRUM)
                    elif idx == 6:
                        # Shift + Note: pads play chromatic notes on the
                        # active chain. Native-combo fallback, see above.
                        self.request_hw_mode(DEV_MODE_NOTE)
                    elif idx == 7:
                        # Stop all clips: stop every sequence
                        for midi_chan in range(MAX_NUM_MIDI_CHANS + 1):
                            for phrase in range(self.zynseq.phrases):
                                self.zynseq.libseq.setPlayState(
                                    self.zynseq.scene, phrase, midi_chan, zynseq.SEQ_STOPPING)
                elif idx in (5, 6):
                    # Drum / Note button without Shift: direct mode toggles.
                    # From the session launcher they enter drum / note mode
                    # (matching the printed labels and the README table); in
                    # a play mode the same button returns to the launcher.
                    # This is the RELIABLE exit (verified on hardware):
                    # during driver-internal drum mode the device is held in
                    # session mode, so plain button note-ons always arrive.
                    # It also prevents accidental launches of phrase rows
                    # 6/7 (which used to make the Drum LED blink green).
                    if self.hw_mode == DEV_MODE_SESSION:
                        self.request_hw_mode(DEV_MODE_DRUM if idx == 5 else DEV_MODE_NOTE)
                    else:
                        self.request_hw_mode(DEV_MODE_SESSION)
                else:
                    # Launch the phrase (scene row)
                    phrase = idx + self.scroll_v
                    self.zynseq.libseq.togglePlayState(
                        self.zynseq.scene, phrase, zynseq.PHRASE_CHANNEL)

            elif note == BTN_SHIFT:
                self._shift = True
                self.__class__._last_shift_on_at = monotonic()

            return True

        elif evtype == 0x8 or (evtype == 0x9 and val == 0):
            # Note off
            if self.hw_mode != DEV_MODE_SESSION:
                if self.hw_mode == DEV_MODE_DRUM and note < 0x40:
                    self.play_drum_pad(note, 0)
                    return True
                if chan == 9:
                    self.play_drum_pad(note, 0)
                    return True
                elif note < 0x60:
                    self.play_note_off(note)
                    return True
            # Releasing the Drum button (Scene 6) can complete the native
            # hardware combo; the device may clear the pad LEDs right after
            # the release => repaint the drum zone
            if self.__class__.hw_mode == DEV_MODE_DRUM and note == BTN_SCENE_1 + 5:
                self.refresh_drum_leds()
            if note == BTN_SHIFT:
                self._shift = False
                if self._fader_mode_btn is not None:
                    self.update_track_led(self._fader_mode_btn)
                    self._fader_mode_btn = None
            return True

        return False

# ------------------------------------------------------------------------------
