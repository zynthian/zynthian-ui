#!/usr/bin/python3
# -*- coding: utf-8 -*-
# ******************************************************************************
# ZYNTHIAN PROJECT: Zynthian Control Device Driver
#
# Zynthian Control Device Driver for "Akai APC mini mk2"
# Target: Zynthian Vangelis (V5.x), zyngine/ctrldev framework
# Version 1.2 (2026-12-08), tested on Zynthian V5.1 (Vangelis)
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
#   Shift+Scene 6:         Drum mode: pads play the active chain (4x4 quadrants,
#                          Ableton drum-rack style, notes 36-51). Instrument-
#                          aware lighting: with Eka Pads on the active chain
#                          all 16 pads of the lower-left quadrant light up;
#                          with other instruments all 64 pads light up.
#                          Pads flash at full brightness while held.
#   Shift+Scene 7:         Note mode: pads play chromatic notes on the active
#                          chain (scale & octave configured on the device)
#   Exit play modes:       Scene 6/7 without Shift, or Shift+Scene 1-5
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
from time import sleep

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

# Drum mode LED zone: the 16 pads of the lower-left 4x4 quadrant play the
# drum notes 36-51 used by 16-pad drum instruments (e.g. Eka Pads). They are
# lit dim blue while idle and flash at full brightness while held; all
# other pads stay dark.
DRUM_ZONE_ROWS = 4         # Hardware rows 0-3 = bottom pad rows
DRUM_ZONE_COLS = 4         # Hardware cols 0-3 = left pad columns
COL_DRUM_PAD = 45          # blue: pad is assigned / used (palette velocity)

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
    _drum_all_pads = None       # Eka Pads detected during the last drum repaint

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
        self._sig_chain_man = []       # Chain-manager subsignals we registered for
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
            return
        self.__class__.hw_mode = mode  # Class attribute => syncs all port instances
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
                # at unpredictable moments during the transition, so repaint
                # several times with short pauses until the lighting sticks
                sleep(0.1)
                for _ in range(3):
                    self.refresh_drum_leds()
                    sleep(0.12)

    def request_hw_mode(self, mode):
        """Switch the device to session / note / drum mode via SysEx

        Drum mode is driver-internal: the device STAYS in session mode so the
        driver keeps full control of the pad LEDs (session mode is the only
        mode with the proven LED feedback channel/velocity semantics). Pads
        then arrive as session notes 0-63 and are translated to drum notes.
        Note mode uses the device's native note mode as before.
        """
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
        The 8x8 matrix splits into four identical 4x4 quadrants; the visible
        drum zone is the lower-left one (lit by refresh_drum_leds). All pads
        play the drum notes 36-51 used by 16-pad drum instruments (Eka Pads).
        """
        idx = note - 0x40 if note >= 0x40 else note  # Pad index, 0 = bottom-left
        if not 0 <= idx < 64:
            return
        row = idx // 8  # 0 = bottom pad row
        col = idx % 8
        dnote = DRUM_BASE_NOTE + (row % 4) * 4 + (col % 4)
        if vel > 0:
            self.play_note_on(dnote, vel)
            # Self-correction: if the active chain's instrument changed since
            # the last drum repaint (e.g. an instrument was loaded into the
            # active chain while drum mode was already running), repaint now
            # so the lighting always matches the active instrument
            if self.chain_uses_eka_pads() != self.__class__._drum_all_pads:
                self.refresh_drum_leds()
            # Flash the pressed pad at full brightness. The idle lighting is
            # painted exclusively by refresh_drum_leds (Eka Pads => the 16
            # pads of the lower-left quadrant, other instruments => all 64
            # pads), so no extra pad LEDs are touched here.
            if self.idev_out is not None:
                lib_zyncore.dev_send_note_on(self.idev_out, CHAN_LED_SOLID, idx, COL_DRUM_PAD)
        else:
            self.play_note_off(dnote)
            # Restore idle lighting of the pressed pad: its drum note was just
            # played, so it stays lit dim; the mirrors keep their state
            if self.idev_out is not None:
                lib_zyncore.dev_send_note_on(self.idev_out, CHAN_LED_DIM, idx, COL_DRUM_PAD)

    def chain_uses_eka_pads(self):
        """True if the active chain runs the Eka Pads drum sampler

        Detects the plugin by its LV2 URI / display name on any processor
        of the active chain (plugin URI: http://dmtry3.github.io/zynthian-eka/pads).
        """
        try:
            chain = self.chain_manager.active_chain
            if chain is None:
                return False
            for proc in chain.get_processors():
                for getter in (
                    lambda: proc.engine_info.get("uri", ""),
                    lambda: proc.get_plugin_uri(),
                    lambda: proc.get_name(),
                    lambda: proc.engine.name,
                ):
                    try:
                        s = str(getter() or "").lower()
                    except:
                        continue
                    if "eka" in s and "pads" in s:
                        return True
        except:
            pass
        return False

    def refresh_drum_leds(self):
        """Light the drum zone according to the active instrument

        With a known 16-pad drum instrument (Eka Pads) on the active chain,
        the 16 pads of the lower-left quadrant light up (the canonical
        zone). With any other instrument (e.g. a sfizz drum kit) all 64
        pads light up dim blue: every pad plays one of the 16 drum notes,
        mirrored across the four quadrants.
        """
        if self.idev_out is None:
            return
        all_pads = self.chain_uses_eka_pads()
        self.__class__._drum_all_pads = all_pads  # Cache for self-correction
        for idx in range(0x40):
            row = idx // 8  # 0 = bottom pad row
            col = idx % 8
            if all_pads:
                lit = row < DRUM_ZONE_ROWS and col < DRUM_ZONE_COLS
            else:
                lit = True
            if lit:
                lib_zyncore.dev_send_note_on(self.idev_out, CHAN_LED_DIM, idx, COL_DRUM_PAD)
            else:
                lib_zyncore.dev_send_note_on(self.idev_out, 0, idx, 0)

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
        # Repaint the drum zone when processors are added to / removed from
        # chains (e.g. an instrument is loaded into the active chain while
        # drum mode is running). Signal names verified on ZynthianOS Vangelis:
        # zynsigman.S_PROCESSOR + SS_ADD_PROCESSOR / SS_REMOVE_PROCESSOR.
        # Guarded: if a signal does not exist in this framework version, it
        # is simply skipped.
        try:
            from zyngine.zynthian_signal_manager import zynsigman
            if hasattr(zynsigman, "S_PROCESSOR"):
                for ss_name in ("SS_ADD_PROCESSOR", "SS_REMOVE_PROCESSOR"):
                    ss = getattr(zynsigman, ss_name, None)
                    if ss is not None:
                        try:
                            zynsigman.register(zynsigman.S_PROCESSOR, ss, self.cb_processor_signal)
                            self._sig_chain_man.append(ss)
                        except Exception:
                            pass
        except Exception:
            pass

    def cb_processor_signal(self, signal=None, subsignal=None, **kwargs):
        """Processor added / removed: repaint the drum zone so the lighting
        matches the active chain's instrument (e.g. Eka Pads just loaded)"""
        if self.__class__.hw_mode == DEV_MODE_DRUM:
            self.refresh_drum_leds()

    def end(self):
        self._shift = False
        self._fader_mode_btn = None
        for note in list(self._held_notes):  # Release held play-mode notes
            self.play_note_off(note)
        try:
            from zyngine.zynthian_signal_manager import zynsigman
            for ss in self._sig_chain_man:
                try:
                    zynsigman.unregister(zynsigman.S_PROCESSOR, ss)
                except Exception:
                    pass
        except Exception:
            pass
        self._sig_chain_man = []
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
        if self.hw_mode == DEV_MODE_DRUM:
            # Repaint the drum zone for the newly active chain / instrument
            self.refresh_drum_leds()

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
            try:
                # Mode change announcement: F0 47 7F 4F 62 00 01 <mode> F7
                if len(ev) >= 9 and ev[4] == 0x62 and ev[5] == 0x00 and ev[6] == 0x01:
                    # Device changed its mode (user pressed Shift+Drum/Note, etc.)
                    # In the driver-internal drum mode the device is deliberately
                    # kept in session mode. The device's hardware mode switch
                    # (Shift+Drum is also a native device combo) clears all pad
                    # LEDs, so the drum zone is repainted as soon as the device
                    # confirms it is (back) in session mode.
                    if self.hw_mode == DEV_MODE_DRUM and ev[7] == DEV_MODE_SESSION:
                        logging.debug("APC mini mk2: device back in session mode "
                                      "(driver-internal drum mode) => repaint drum zone")
                        self.refresh_drum_leds()
                    else:
                        self.set_hw_mode(ev[7])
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
                        zynthian_gui_config.zyngui.screens["mixer"].edit_pad()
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
                        # Shift + Drum: pads play drum notes on the active chain
                        self.request_hw_mode(DEV_MODE_DRUM)
                    elif idx == 6:
                        # Shift + Note: pads play chromatic notes on the active chain
                        self.request_hw_mode(DEV_MODE_NOTE)
                    elif idx == 7:
                        # Stop all clips: stop every sequence
                        for midi_chan in range(MAX_NUM_MIDI_CHANS + 1):
                            for phrase in range(self.zynseq.phrases):
                                self.zynseq.libseq.setPlayState(
                                    self.zynseq.scene, phrase, midi_chan, zynseq.SEQ_STOPPING)
                elif self.hw_mode != DEV_MODE_SESSION and idx in (5, 6):
                    # Drum / Note button without Shift: back to session mode
                    self.request_hw_mode(DEV_MODE_SESSION)
                else:
                    # Launch the phrase (scene row)
                    phrase = idx + self.scroll_v
                    self.zynseq.libseq.togglePlayState(
                        self.zynseq.scene, phrase, zynseq.PHRASE_CHANNEL)

            elif note == BTN_SHIFT:
                self._shift = True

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
            if note == BTN_SHIFT:
                self._shift = False
                if self._fader_mode_btn is not None:
                    self.update_track_led(self._fader_mode_btn)
                    self._fader_mode_btn = None
            return True

        return False

# ------------------------------------------------------------------------------
