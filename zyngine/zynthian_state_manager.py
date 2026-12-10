# ****************************************************************************
# ZYNTHIAN PROJECT: Zynthian State Manager (zynthian_state_manager)
#
# zynthian state manager
#
# Copyright (C) 2015-2026 Fernando Moyano <jofemodo@zynthian.org>
#                         Brian Walton <riban@zynthian.org>
#
# ****************************************************************************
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
# ****************************************************************************

import os
import re
import ctypes
import logging
import traceback
from copy import deepcopy
from glob import glob
from threading import Thread
from queue import SimpleQueue
from datetime import datetime
from time import sleep, monotonic
from json import JSONEncoder, JSONDecoder
from subprocess import check_output, Popen, STDOUT, PIPE
from os.path import basename, isdir, isfile, join, dirname, splitext

# Zynthian specific modules
import zynconf
import zynautoconnect

from zyncoder.zyncore import lib_zyncore
from zynlibs.zynaudioplayer import *
from zynlibs.zynseq import zynseq
# Python wrapper for zynsmf (ensures initialised and wraps load() function)
from zynlibs.zynsmf import zynsmf
from zynlibs.zynsmf.zynsmf import libsmf  # Direct access to shared library
from zynlibs.zynmixer import zynmixer

from zyngine.zynthian_chain_manager import *

from zyngine.zynthian_signal_manager import zynsigman
from zyngine.zynthian_ctrldev_manager import zynthian_ctrldev_manager
from zyngine.zynthian_audio_recorder import zynthian_audio_recorder
from zyngine.zynthian_legacy_snapshot import zynthian_legacy_snapshot, SNAPSHOT_SCHEMA_VERSION
from zyngine import zynthian_midi_filter
from zyngine import zynthian_portable_path

from zyngui import zynthian_gui_config

# ----------------------------------------------------------------------------
# Zynthian State Manager Class
# ----------------------------------------------------------------------------


zynthian_dir = os.environ.get('ZYNTHIAN_DIR', "/zynthian")
ui_dir = os.environ.get('ZYNTHIAN_UI_DIR', "/zynthian/zynthian-ui")
my_data_dir = os.environ.get('ZYNTHIAN_MY_DATA_DIR', "/zynthian/zynthian-my-data")
ex_data_dir = os.environ.get('ZYNTHIAN_EX_DATA_DIR', "/media/root")
capture_dir_sdc = my_data_dir + "/capture"

MAIN_MIXBUS_ID = -1
ALSA_ID = -2
AUDIO_PLAYER_ID = -3
TEMPO_ID = -4
AUDIO2MIDI_ID = -5
ROUTER_CHAIN_OUT_RE = re.compile(r"^ZynMidiRouter:ch\d+_out$")  # MIDI router output feeding a chain (zmop)
AUDIO2MIDI_UID = zynautoconnect.AUDIO2MIDI_UID  # MIDI port UID of the audio to MIDI converter's output 1
AUDIO2MIDI_UIDS = zynautoconnect.AUDIO2MIDI_UIDS  # MIDI port UID of each output

class zynthian_state_manager:

    def __init__(self):
        """ Create an instance of a state manager

        Manages full Zynthian state, i.e. snapshot
        """

        logging.info("Creating state manager")

        self.root_access = bool(os.getuid() == 0)

        self.busy = set()  # Set of clients indicating they are busy doing something (may be used by UI to show progress)
        self.busy_message = None
        self.busy_error = None
        self.busy_warning = None
        self.busy_success = None
        self.busy_details = None
        self.busy_ts = None
        self.start_busy("zynthian_state_manager")

        self.snapshot_dir = os.environ.get('ZYNTHIAN_MY_DATA_DIR', "/zynthian/zynthian-my-data") + "/snapshots"
        self.default_snapshot_fpath = join(self.snapshot_dir, "default.zss")
        self.last_state_snapshot_fpath = join(self.snapshot_dir, "last_state.zss")
        # Increments each time a snapshot is loaded - modules may use to update if required
        self.last_snapshot_count = 0
        self.last_snapshot_fpath = ""
        self.snapshot_bank = None  # Name of snapshot bank (without path)
        self.snapshot_program = 0
        self.zs3 = {}  # Dictionary or zs3 configs indexed by "ch/pc"
        self.last_zs3_id = None

        # Power saving
        self.power_save_mode = False
        self.last_event_flag = False
        self.last_event_ts = monotonic()

        # Status
        self.status_xrun = 0
        self.status_undervoltage = False
        self.overtemp_warning = 75  # Temperature limit before warning overtemperature
        self.status_overtemp = False
        self.status_cpu_load = 0  # 0..100
        self.status_audio_player = False  # True if playing
        self.status_midi_recorder = False
        self.status_midi_player = False
        self.last_midi_file = None
        self.status_midi = False
        self.status_midi_zmop = 0x0 # 16-bit MIDI activity indicator, 1-bit per ZMOP
        self.status_midi_clock = False
        self.update_available = False  # True when updates available from repositories
        self.checking_for_updates = False  # True whilst checking for updates

        self.midi_filter_script = None
        self.midi_learn_state = False # False for disabled, None for learning global, chain id for learning chain
        # When ZS3 Program Change MIDI learning is enabled, the name used for creating new ZS3, empty string for auto-generating a name. None when disabled.
        self.midi_learn_pc = None
        self.midi_learn_zctrl = None   # zctrl currently being learned
        self.sync = False  # True to request file system sync
        self.zctrl_x = None
        self.zctrl_y = None

        self.cuia_queue = SimpleQueue()  # Queue for CUIA calls

        self.get_throttled_file = None
        self.hwmon_thermal_file = None
        self.hwmon_undervolt_file = None

        self.zynmixer_chan = zynmixer.ZynMixer() # zynmixer used for channel strips
        self.zynmixer_bus = zynmixer.ZynMixer(True) # zynmixer used for buses, e.g main, fx return, etc.
        for mixer in (self.zynmixer_chan, self.zynmixer_bus):
            mixer.set_meter_config(zynthian_gui_config.dpm_range_db, zynthian_gui_config.dpm_decay_db_per_s,
                                   zynthian_gui_config.dpm_hold_s, zynthian_gui_config.fader_zero_db)
        self.chain_manager = zynthian_chain_manager(self)
        self.reset_zs3()

        self.zynseq = zynseq.zynseq(self)
        self.alsa_mixer_processor = self.chain_manager.add_processor(None, "MX", None, ALSA_ID)
        self.tempo_processor = self.chain_manager.add_processor(None, "TP", None, TEMPO_ID) #TODO: Use zynseq engine directly
        self.audio2midi_processor = self.chain_manager.add_processor(None, "AM", None, AUDIO2MIDI_ID)

        self.audio_recorder = zynthian_audio_recorder(self)
        self.ctrldev_manager = None
        self.audio_player = None
        self.audio2midi_in = [[], []]  # Audio inputs (physical input indices, mixed) of each converter input
        self.audio2midi_routes = {}  # Chains (zmops) routed from each converter output (by uid) while it has no port

        # List of lists [rate, cb, schedule] for registered regularly repeating callbacks
        self.slow_update_callbacks = []

        # Initialize SMF MIDI recorder and player
        try:
            self.smf_player = libsmf.addSmf()
            libsmf.attachPlayer(self.smf_player)
        except Exception as e:
            logging.error(e)

        try:
            self.smf_recorder = libsmf.addSmf()
            libsmf.attachRecorder(self.smf_recorder)
        except Exception as e:
            logging.error(e)

        # Initialize internal MIDI sender
        self.zynmidi = zynthian_zcmidi()

        self.exit_flag = False
        self.slow_thread = None
        self.fast_thread = None
        self.start()
        self.set_power_save_mode(False)

        self.end_busy("zynthian_state_manager")

    def start(self):
        """Start state manager"""

        self.start_busy("start state")
        # Initialize SOC sensors monitoring

        # Sysfs->hwmon monitoring interface
        try:
            sfpath = '/sys/class/hwmon/hwmon0/temp1_input'
            self.hwmon_thermal_file = open(sfpath)
            logging.debug(f"Opened temperature sensor '{sfpath}'")
        except:
            self.hwmon_thermal_file = None
            logging.error("Can't access temperature sensor.")

        try:
            result = glob("/sys/class/hwmon/**/in0_lcrit_alarm")
            self.hwmon_undervolt_file = open(result[0])
            logging.debug(f"Opened undervoltage sensor '{result[0]}'")
        except:
            try:
                result = glob("/sys/devices/platform/soc/soc:firmware/raspberrypi-hwmon/hwmon/**/in0_lcrit_alarm')")
                self.hwmon_undervolt_file = open(result[0])
                logging.debug(f"Opened undervoltage sensor '{result[0]}'")
            except:
                self.hwmon_undervolt_file = None
                logging.warning("Can't access undervoltage sensor.")

        # RBPi native sensors monitoring interface
        if self.hwmon_thermal_file is None or self.hwmon_undervolt_file is None:
            try:
                self.get_throttled_file = open('/sys/devices/platform/soc/soc:firmware/get_throttled')
            except:
                self.get_throttled_file = None

        # Start VNC as configured
        self.default_vncserver()

        self.chain_manager.add_chain(0)
        self.ctrldev_manager = zynthian_ctrldev_manager(self)
        zynautoconnect.start(self)
        self.jack_period = self.get_jackd_blocksize() / self.get_jackd_samplerate()
        self.main_mixbus_proc = self.chain_manager.add_processor(0, "MR", 0, MAIN_MIXBUS_ID)
        self.reload_midi_config()
        self.create_audio_player()
        self.exit_flag = False
        self.slow_thread = Thread(target=self.slow_thread_task)
        self.slow_thread.name = "Status Manager Slow"
        self.slow_thread.daemon = True  # thread dies with the program
        self.slow_thread.start()

        self.fast_thread = Thread(target=self.fast_thread_task)
        self.fast_thread.name = "Status Manager Fast"
        self.fast_thread.daemon = True  # thread dies with the program
        self.fast_thread.start()

        zynsigman.register(zynsigman.S_AUDIO_PLAYER, zynsigman.SS_AUDIO_PLAYER_STATE, self.cb_status_audio_player)

        self.end_busy("start state")

    def stop(self):
        """Stop state manager"""

        self.start_busy("stop state")

        zynsigman.unregister(zynsigman.S_AUDIO_PLAYER, zynsigman.SS_AUDIO_PLAYER_STATE, self.cb_status_audio_player)

        self.exit_flag = True
        if self.fast_thread and self.fast_thread.is_alive():
            self.fast_thread.join()
        self.fast_thread = None
        if self.slow_thread and self.slow_thread.is_alive():
            self.slow_thread.join()
        self.slow_thread = None

        self.last_snapshot_fpath = ""
        self.zynseq.transport_stop("ALL")
        zynautoconnect.pause()
        self.chain_manager.remove_all_chains(True)
        self.reset_zs3()
        self.zynseq.reset()
        self.ctrldev_manager.unload_all_drivers()
        self.destroy_audio_player()
        zynautoconnect.stop()

        if self.hwmon_thermal_file:
            self.hwmon_thermal_file.close()
            self.hwmon_thermal_file = None
        if self.hwmon_undervolt_file:
            self.hwmon_undervolt_file.close()
            self.hwmon_undervolt_file = None
        if self.get_throttled_file:
            self.get_throttled_file.close()
            self.get_throttled_file = None

        self.end_busy("stop state")

    def reset(self):
        """Reset state manager to clean initial start-up state"""

        self.start_busy("reset state")
        self.stop()
        sleep(0.2)
        self.start()
        self.end_busy("reset state")
        #self.clear_busy()  # TODO Is this needed?

    def clean(self, chains=True, zynseq=True):
        """Remove Chains & Sequences.
        chains : True for cleaning all chains
        sequences : True for cleaning zynseq state (sequences)
        """

        self.mute()
        # self.zynseq.transport_stop("ALL")
        self.zynseq.libseq.stop()
        if zynseq:
            self.zynseq.reset()
        if chains:
            zynautoconnect.pause()
            try:
                self.chain_manager.remove_all_chains(True)
                self.reset_zs3()
                self.zynmixer_chan.reset()
                self.zynmixer_bus.reset()
                self.reload_midi_config()
                zynautoconnect.request_midi_connect(True)
                zynautoconnect.request_audio_connect(True)
            finally:
                zynautoconnect.resume()
            self.chain_manager.chains[0]
        self.mute(False)

    def clean_all(self):
        """Remove ALL Chains & Sequences."""

        self.start_busy("clean all", "cleaning all...")
        try:
            self.clean(chains=True, zynseq=True)
            self.last_snapshot_fpath = ""
        finally:
            self.end_busy("clean all")

    def clean_chains(self):
        """Remove ALL chains while keeping sequences."""

        self.start_busy("clean chains", "cleaning chains...")
        try:
            self.clean(chains=True, zynseq=False)
        finally:
            self.end_busy("clean chains")

    def clean_sequences(self):
        """Remove ALL sequences while keeping chains."""

        self.start_busy("clean sequences", "cleaning sequences...")
        try:
            self.clean(chains=False, zynseq=True)
        finally:
            self.end_busy("clean sequences")

    def mute(self, mute=True, wait=0.01):
        self.main_mixbus_proc.controllers_dict["mute"].set_value(mute)
        sleep(wait)

    # -------------------------------------------------------------------------
    # Internal parameters and core limits
    # -------------------------------------------------------------------------

    def get_num_zmop_chains(self):
        return NUM_ZMOP_CHAINS

    def get_max_num_zmops(self):
        return MAX_NUM_ZMOPS

    def get_num_midi_devs_in(self):
        return NUM_MIDI_DEVS_IN

    def get_num_midi_devs_out(self):
        return NUM_MIDI_DEVS_OUT

    def get_max_num_midi_devs(self):
        return MAX_NUM_MIDI_DEVS

    def get_zmip_seq_index(self):
        return ZMIP_SEQ_INDEX

    def get_zmip_step_index(self):
        return ZMIP_STEP_INDEX

    def get_zmip_int_index(self):
        return ZMIP_INT_INDEX

    def get_zmip_ctrl_index(self):
        return ZMIP_CTRL_INDEX

    def get_zmop_mod_index(self):
        return ZMOP_MOD_INDEX

    def get_zmop_step_index(self):
        return ZMOP_STEP_INDEX

    # -------------------------------------------------------------------------
    # Busy state management
    # -------------------------------------------------------------------------

    def start_busy(self, clid, message=None, details=None, tts=True):
        """Add client to list of busy clients
        clid : Client id
        """

        if not self.busy:
            self.busy_ts = monotonic()
            zynsigman.send(zynsigman.S_STATE_MAN, zynsigman.SS_BUSY, state=True, tts=tts)
        self.busy.add(clid)
        if message:
            self.busy_message = message
        if details:
            self.busy_details = details
        #logging.debug(f"Start busy for {clid}. Message: '{message}', Details: '{details}', Current clients: {self.busy})")

    def end_busy(self, clid):
        """Remove client from list of busy clients
        clid : Client id
        """

        try:
            self.busy.remove(clid)
        except:
            pass
        if len(self.busy) == 0:
            self.busy_message = None
            self.busy_error = None
            self.busy_warning = None
            self.busy_success = None
            self.busy_details = None
            zynsigman.send(zynsigman.S_STATE_MAN, zynsigman.SS_BUSY, state=False)
        #logging.debug(f"End busy for {clid}. Remaining clients: {self.busy}")

    def clear_busy(self):
        self.busy.clear()
        self.busy_message = None
        self.busy_error = None
        self.busy_warning = None
        self.busy_success = None
        self.busy_details = None
        zynsigman.send(zynsigman.S_STATE_MAN, zynsigman.SS_BUSY, state=False)

    def is_busy(self, client=None):
        """Check if clients are busy
        client : Name of client to check (Default: all clients)
        Returns : True if any clients are busy
        """

        if client:
            return client in self.busy
        return len(self.busy) > 0

    def set_busy_message(self, message, details=None):
        """Set busy message
        message : message text
        """

        if len(self.busy) > 0:
            self.busy_message = message
            if details:
                self.details = details

    def get_busy_message(self):
        """Returns busy message and clean it
        return message text
        """

        res = self.busy_message
        self.busy_message = None
        return res

    def set_busy_error(self, message, details=None):
        """Set busy error message
        message : message text
        """

        if len(self.busy) > 0:
            self.busy_error = message
            if details:
                self.details = details

    def get_busy_error(self):
        """Returns busy error message and clean it
        return message text
        """

        res = self.busy_error
        self.busy_error = None
        return res

    def set_busy_warning(self, message, details=None):
        """Set busy warning message
        message : message text
        """

        if len(self.busy) > 0:
            self.busy_warning = message
            if details:
                self.details = details

    def get_busy_warning(self):
        """Returns busy warning message and clean it
        return message text
        """

        res = self.busy_warning
        self.busy_warning = None
        return res

    def set_busy_success(self, message, details=None):
        """Set busy success message text
        details : details text
        """

        if len(self.busy) > 0:
            self.busy_success = message
            if details:
                self.details = details

    def get_busy_success(self):
        """Returns busy success message and clean it
        return message text
        """

        res = self.busy_success
        self.busy_success = None
        return res

    def set_busy_details(self, details):
        """Set busy details text
        details : details text
        """

        if len(self.busy) > 0:
            self.busy_details = details

    def get_busy_details(self):
        """Returns busy details and clean it
        return details text
        """

        res = self.busy_details
        self.busy_details = None
        return res

    # ----------------------------------------------------------------------------
    # CUIA Queue
    # ----------------------------------------------------------------------------

    def send_cuia(self, cuia, params=None):
        self.cuia_queue.put_nowait((cuia, params))

    def parse_cuia_params(self, params_str):
        params = []
        for i, p in enumerate(params_str.split(",")):
            try:
                params.append(int(p))
            except:
                params.append(p.strip())
        return params

    # ------------------------------------------------------------------
    # Background task threads
    # ------------------------------------------------------------------

    def slow_thread_task(self):
        """Perform slow / low priority background tasks"""

        status_counter = 0
        xruns_status = self.status_xrun
        midi_status = self.status_midi
        midi_clock_status = self.status_midi_clock
        # Short delay after startup before first slow update
        next_second_check = monotonic() + 2
        self.add_slow_update_callback(3600, self.check_for_updates)

        while not self.exit_flag:
            # Get CPU Load
            # self.status_cpu_load = max(psutil.cpu_percent(None, True))
            self.status_cpu_load = zynautoconnect.get_jackd_cpu_load()
            now = monotonic()

            try:
                # Get SOC sensors (once each 5 refreshes)
                if status_counter > 5:
                    status_counter = 0

                    self.status_overtemp = False
                    self.status_undervoltage = False

                    # RBPi native sensors interface
                    if self.get_throttled_file:
                        try:
                            self.get_throttled_file.seek(0)
                            thr = int('0x%s' % self.get_throttled_file.read(), 16)
                            if thr & 0x1:
                                self.status_undervoltage = True
                            elif thr & (0x4 | 0x2):
                                self.status_overtemp = True
                        except Exception as e:
                            logging.error(e)

                    # Alternate sensor interface
                    elif self.hwmon_thermal_file and self.hwmon_undervolt_file:
                        try:
                            self.hwmon_thermal_file.seek(0)
                            res = int(self.hwmon_thermal_file.read())/1000
                            # logging.debug(f"CPU Temperature => {res}")
                            if res > self.overtemp_warning:
                                self.status_overtemp = True
                        except Exception as e:
                            logging.error(e)

                        try:
                            self.hwmon_undervolt_file.seek(0)
                            res = self.hwmon_undervolt_file.read()
                            if res == "1":
                                self.status_undervoltage = True
                        except Exception as e:
                            logging.error(e)

                    else:
                        self.status_overtemp = False
                        self.status_undervoltage = False

                else:
                    status_counter += 1

                # MIDI Player
                # TODO: Add callback from MIDI player to avoid polling (and regular access to c-lib)
                status_midi_player = libsmf.getPlayState()
                if self.status_midi_player != status_midi_player:
                    self.status_midi_player = status_midi_player
                    if status_midi_player == 0:
                        self.zynseq.transport_stop("zynsmf")
                    zynsigman.send(zynsigman.S_STATE_MAN, zynsigman.SS_MIDI_PLAYER_STATE, state=status_midi_player)

                # MIDI Recorder
                # TODO: Add callback from MIDI recorder to avoid polling (and regular access to c-lib)
                status_midi_recorder = libsmf.isRecording()
                if self.status_midi_recorder != status_midi_recorder:
                    self.status_midi_recorder = status_midi_recorder
                    zynsigman.send(zynsigman.S_STATE_MAN, zynsigman.SS_MIDI_RECORDER_STATE, state=status_midi_recorder)

                # Sequencer Status => It must be improved using callbacks
                self.zynseq.update_state()

                # Clean some status flags
                if xruns_status:
                    self.status_xrun = 0
                    xruns_status = 0
                if self.status_xrun:
                    xruns_status = self.status_xrun

                self.status_midi_zmop = lib_zyncore.zmop_get_midi_activity()
                if midi_status:
                    self.status_midi = False
                    midi_status = False
                if self.status_midi:
                    midi_status = True

                if midi_clock_status:
                    self.status_midi_clock = False
                    midi_clock_status = False
                if self.status_midi_clock:
                    midi_clock_status = True

                if self.sync:
                    self.sync = False
                    os.sync()

                if now > next_second_check:
                    for cb in self.slow_update_callbacks:
                        if now > cb[2]:
                            try:
                                cb[1]()
                                cb[2] = now + cb[0]
                            except Exception as e:
                                logging.error(e)
                    next_second_check = now + 1

            except Exception as e:
                logging.exception(e)

            sleep(0.2)

    def cb_status_audio_player(self, id, play_state, loop, pos, varispeed):
        if id == self.audio_player.handle:
            self.status_audio_player = play_state

    def fast_thread_task(self):
        """Perform fast / high priority background tasks"""

        while not self.exit_flag:
            # Process MIDI events
            self.zynmidi_read()
            # Sequencer Beat & Progress => TODO Improved by callbacks?
            self.zynseq.update_beat()
            self.zynseq.update_progress()
            sleep(0.01)

    def add_slow_update_callback(self, rate, cb):
        """Add a callback to be called every "rate" seconds

        rate - time in seconds between callbacks
        cb - Callback function
        """

        self.remove_slow_update_callback(cb)
        self.slow_update_callbacks.append([rate, cb, 0])

    def remove_slow_update_callback(self, cb):
        """Remove a callback added with add_slow_update_callback

        cb - Callback function
        """

        for entry in self.slow_update_callbacks:
            if entry[1] == cb:
                self.slow_update_callbacks.remove(entry)
                break

    # ------------------------------------------------------------------
    # MIDI processing
    # ------------------------------------------------------------------

    def zynmidi_read(self):
        try:
            n = lib_zyncore.get_zynmidi_num_pending()
            if n <= 0:
                return
            midi_events = (ctypes.c_uint32 * n)()
            n = lib_zyncore.read_zynmidi_buffer(midi_events, n)
            i = 0
            while i < n:
                ev = midi_events[i].to_bytes(4, 'big')
                i += 1
                izmip = ev[0]
                evhead = ev[1]
                ev = ev[1:]

                # Process SysEx
                if evhead == 0xF0:
                    # logging.debug(f"RECEIVED SYSEX FROM {izmip}...")
                    sysex_data = bytearray(ev)
                    while i < n:
                        chunk = midi_events[i].to_bytes(4, 'big')
                        sysex_data.extend(chunk)
                        if 0xF7 in chunk:
                            break
                        i += 1
                    # This is probably not correct and we should continue reading in the next period
                    if i == n:
                        logging.error(f"SysEx message from device {izmip} is not terminated")
                        continue
                    # Crop data until find the 0xF7 mark
                    while sysex_data[-1] != 0xF7:
                        del sysex_data[-1]
                    # logging.debug(f"  SYSEX DATA => {sysex_data}")
                    ev = bytes(sysex_data)

                # Try to manage with a control device driver
                if self.ctrldev_manager.midi_event(izmip, ev):
                    self.status_midi = True
                    self.last_event_flag = True
                    continue

                evtype = (evhead >> 4) & 0x0F
                chan = evhead & 0x0F

                # logging.info(f"MIDI EVENT: IZMIP={izmip}, TYPE={evtype}, CHAN={chan}")

                # System Messages (Common & RT)
                if evtype == 0xF:
                    # SysEx
                    if chan == 0x0:
                        # Handle SysEx from external devices only
                        if izmip < self.get_max_num_midi_devs():
                            zynsigman.send_queued(zynsigman.S_MIDI, zynsigman.SS_MIDI_SYSEX, izmip=izmip, data=ev)
                    # Clock
                    elif chan == 0x8:
                        self.status_midi_clock = True
                        continue
                    # Tick
                    elif chan == 0x9:
                        continue
                    # Active Sense
                    elif chan == 0xE:
                        continue
                    # Reset
                    elif chan == 0xF:
                        pass

                # Master MIDI Channel...
                elif chan == zynthian_gui_config.master_midi_channel:
                    logging.info(f"MASTER MIDI MESSAGE: {ev.hex()}")
                    # Webconf configured messages for Snapshot Control...
                    if ev == zynthian_gui_config.master_midi_program_change_up:
                        logging.debug("PROGRAM CHANGE UP!")
                        self.load_snapshot_by_prog(self.snapshot_program + 1)
                    elif ev == zynthian_gui_config.master_midi_program_change_down:
                        logging.debug("PROGRAM CHANGE DOWN!")
                        self.load_snapshot_by_prog(self.snapshot_program - 1)
                    elif ev == zynthian_gui_config.master_midi_bank_change_up:
                        logging.debug("BANK CHANGE UP!")
                        self.set_snapshot_midi_bank(self.snapshot_bank + 1)
                    elif ev == zynthian_gui_config.master_midi_bank_change_down:
                        logging.debug("BANK CHANGE DOWN!")
                        self.set_snapshot_midi_bank(self.snapshot_bank - 1)
                    # Program Change => Snapshot Load
                    elif evtype == 0xC:
                        pgm = ev[1] & 0x7F
                        logging.debug("PROGRAM CHANGE %d" % pgm)
                        self.start_busy("load_snapshot", "loading snapshot")
                        self.load_snapshot_by_prog(pgm)
                        self.end_busy("load_snapshot")
                    # Control Change...
                    elif evtype == 0xB:
                        ccnum = ev[1] & 0x7F
                        ccval = ev[2] & 0x7F
                        if ccnum == zynthian_gui_config.master_midi_bank_change_ccnum:
                            logging.debug(f"BANK CHANGE {ccval}")
                            self.set_snapshot_midi_bank(ccval)
                        elif ccnum == 120:
                            self.all_sounds_off()
                        elif ccnum == 123:
                            self.all_notes_off()
                        else:
                            if self.midi_learn_zctrl:
                                self.chain_manager.add_midi_binding(self.midi_learn_zctrl, ccnum, chan, izmip, self.midi_learn_state)
                    # Master Note CUIA with ZynSwitch emulation
                    elif evtype == 0x8 or evtype == 0x9:
                        note = str(ev[1] & 0x7F)
                        vel = ev[2] & 0x7F
                        if note in zynthian_gui_config.master_midi_note_cuia:
                            cuia_str = zynthian_gui_config.master_midi_note_cuia[note]
                            parts = cuia_str.split(" ", 2)
                            cuia = parts[0].lower()
                            if len(parts) > 1:
                                params = self.parse_cuia_params(parts[1])
                            else:
                                params = None
                            # Emulate Zynswitch Push/Release with Note On/Off
                            if cuia == "zynswitch" and len(params) == 1:
                                if evtype == 0x8 or vel == 0:
                                    params.append('R')
                                else:
                                    params.append('P')
                                self.cuia_queue.put_nowait((cuia, params))
                            # Or normal CUIA
                            elif evtype == 0x9 and vel > 0:
                                self.cuia_queue.put_nowait((cuia, params))

                # Control Change...
                elif evtype == 0xB:
                    ccnum = ev[1] & 0x7F
                    ccval = ev[2] & 0x7F
                    # logging.debug("MIDI CONTROL CHANGE: CH{}, CC{} => {}".format(chan, ccnum, ccval))
                    if ccnum < 120:
                        if not self.midi_learn_zctrl:
                            self.chain_manager.midi_control_change(izmip, chan, ccnum, ccval)
                        zynsigman.send_queued(zynsigman.S_MIDI, zynsigman.SS_MIDI_CC,
                                              izmip=izmip, chan=chan, num=ccnum, val=ccval)
                    # Special CCs >= Channel Mode
                    elif ccnum == 120:
                        self.all_sounds_off_chan(chan)
                    elif ccnum == 123:
                        self.all_notes_off_chan(chan)

                # Program Change...
                elif evtype == 0xC:
                    pgm = ev[1] & 0x7F
                    logging.info(f"MIDI PROGRAM CHANGE: CH#{chan}, PRG#{pgm}")
                    # MIDI learn SubSnapShot (ZS3)
                    if self.midi_learn_pc is not None:
                        # When using internal PC, ignore MIDI channel
                        if izmip == 0xFF:
                            self.save_zs3(f"*/{pgm}")
                        else:
                            self.save_zs3(f"{chan}/{pgm}")
                        send_signal = True
                    else:
                        # select SubSnapShot (ZS3)
                        if zynthian_gui_config.midi_prog_change_zs3:
                            # When using internal PC, ignore MIDI channel
                            if izmip == 0xFF:
                                send_signal = self.load_zs3(f"*/{pgm}")
                            else:
                                send_signal = self.load_zs3(f"{chan}/{pgm}")
                        # or select preset
                        else:
                            # Sends to active chain's MIDI channel when device uses ACTI mode
                            if zynautoconnect.get_midi_in_dev_mode(izmip):
                                chan = self.chain_manager.get_active_chain().midi_chan
                            send_signal = self.chain_manager.set_midi_prog_preset(chan, pgm)
                    if send_signal:
                        zynsigman.send_queued(zynsigman.S_MIDI, zynsigman.SS_MIDI_PC, izmip=izmip, chan=chan, num=pgm)

                # Note Off
                elif evtype == 0x8:
                    # Handle external devices only
                    if izmip < self.get_max_num_midi_devs():
                        zynsigman.send_queued(zynsigman.S_MIDI, zynsigman.SS_MIDI_NOTE_OFF,
                                        izmip=izmip, chan=chan, note=ev[1] & 0x7f, vel=ev[2] & 0x7f)

                # Note On
                elif evtype == 0x9:
                    # Handle external devices only
                    if izmip < self.get_max_num_midi_devs():
                        zynsigman.send_queued(zynsigman.S_MIDI, zynsigman.SS_MIDI_NOTE_ON,
                                        izmip=izmip, chan=chan, note=ev[1] & 0x7f, vel=ev[2] & 0x7f)

                # Flag MIDI event
                self.status_midi = True
                self.last_event_flag = True

        except Exception as err:
            logging.exception(err)


    # ---------------------------------------------------------------------------
    # Power Saving
    # ---------------------------------------------------------------------------

    def power_save_check(self):
        if zynthian_gui_config.power_save_secs <= 0:
            return
        # DPM hold is inverted square law (0.0 = 0dBFS, 1.0 = silence).
        hold_limit = 1.0 - 10.0 ** (min(0.0, zynthian_gui_config.audio_power_threshold) / 40.0)
        if self.last_event_flag or self.zynmixer_bus.dpm[0].a_hold < hold_limit or self.zynmixer_bus.dpm[0].b_hold < hold_limit:
            self.last_event_ts = monotonic()
            self.last_event_flag = False
            if self.power_save_mode:
                self.set_power_save_mode(False)
        elif self.power_save_mode:
            self.zynmixer_bus.update_dpm_states()
        elif (monotonic() - self.last_event_ts) > zynthian_gui_config.power_save_secs:
            self.set_power_save_mode(True)

    def set_power_save_mode(self, psm=True):
        self.power_save_mode = psm
        if psm:
            logging.info("Power Save Mode: ON")
            self.ctrldev_manager.sleep_on()
            self.last_event_flag = False
            self.last_event_ts = monotonic() - zynthian_gui_config.power_save_secs
            try:
                check_output(["powersave_control.sh", "on"])
            except Exception as e:
                logging.error(e)
        else:
            logging.info("Power Save Mode: OFF")
            try:
                check_output(["powersave_control.sh", "off"])
            except Exception as e:
                logging.error(e)
            self.ctrldev_manager.sleep_off()

    def set_event_flag(self):
        self.last_event_flag = True

    def reset_event_flag(self):
        self.last_event_flag = False

    # ----------------------------------------------------------------------------
    # Snapshot Save & Load
    # ----------------------------------------------------------------------------

    def get_schema(self):
        return SNAPSHOT_SCHEMA_VERSION

    def get_state(self):
        """Get a dictionary describing the full state model"""

        # What the last state held of a processor that could not be built stays in it: save_zs3 only knows the live ones
        unbuilt = self.chain_manager.__dict__.get("unbuilt", {})
        held = {i: p for i, p in self.zs3.get("zs3-0", {}).get("processors", {}).items() if str(i) in unbuilt}
        self.save_zs3("zs3-0", "Last state")
        self.purge_zs3()
        if held:
            self.zs3["zs3-0"].setdefault("processors", {}).update(held)
        state = {
            'schema_version': SNAPSHOT_SCHEMA_VERSION,
            'last_snapshot_fpath': self.last_snapshot_fpath,
            'midi_profile_state': self.get_midi_profile_state(),
            'chains': self.chain_manager.get_state(),
            'zs3': self.zs3,
            'last_zs3_id': self.last_zs3_id,
            'gui': {
                'pinned_chains': self.chain_manager.get_pinned_count()
            }
        }

        engine_states = {}
        for eid, engine in self.chain_manager.zyngines.items():
            engine_state = engine.get_extended_config()
            if engine_state:
                engine_states[eid] = engine_state
        for proc_id, kept in unbuilt.items():
            if kept["eng_config"]:
                engine_states.setdefault(f"PH#{proc_id}" if kept["eng_code"].startswith("PH/") else kept["eng_code"], kept["eng_config"])
        if engine_states:
            state["engine_config"] = engine_states

        # zynseq json
        self.zynseq.refresh_state()
        state['zynseq'] = self.zynseq.state

        return state

    def export_chain(self, fpath, chain_id):
        """Save just a single chain to a snapshot file

        fpath: Full filename and path
        chain_id: Chain to export
        """
        self.start_busy("export chain", "exporting chain")
        try:
            # Get state
            state = self.get_state()
            procs = []
            for id in list(state["chains"]):
                if id != chain_id:
                    del state["chains"][id]
                else:
                    for slot in state["chains"][id]["slots"]:
                        for proc in slot.keys():
                            procs.append(proc)
            for zs3 in list(state["zs3"]):
                if zs3 != "zs3-0":
                    del state["zs3"][zs3]
                else:
                    if "processors" in state["zs3"][zs3]:
                        for proc in list(state["zs3"][zs3]["processors"]):
                            if proc not in procs:
                                del state["zs3"][zs3]["processors"][proc]
                    for id in list(state["zs3"][zs3]["chains"]):
                        if id != chain_id:
                            del state["zs3"][zs3]["chains"][id]
                    for key in ["global", "midi_capture", "active_chain"]:
                        try:
                            del state["zs3"][zs3][key]
                        except:
                            pass

            for key in ["last_snapshot_fpath", "midi_profile_state", "zynseq"]:
                try:
                    del state[key]
                except:
                    pass

            # JSON Encode
            json = JSONEncoder().encode(state)
            with open(fpath, "w") as fh:
                logging.info(f"Saving snapshot {fpath} ...")
                # logging.debug(f"Snapshot JSON Data =>\n{json}")
                fh.write(json)
                fh.flush()
                os.fsync(fh.fileno())
        except Exception as e:
            logging.exception(traceback.format_exc())
            logging.error("Can't export chain file '%s': %s" % (fpath, e))
            self.set_busy_error("ERROR saving snapshot", e)
            sleep(2)
            self.end_busy("export chain")
            return False

        self.end_busy("export chain")
        return True

    def save_snapshot(self, fpath, extra_data=None):
        """Save current state model to file

        fpath : Full filename and path
        extra_data : Dictionary to add to snapshot, e.g. UI specific config
        Returns : True on success
        """

        self.start_busy("save snapshot", "saving snapshot")
        try:
            # Get state
            state = self.get_state()
            if isinstance(extra_data, dict):
                state = {**state, **extra_data}
            # JSON Encode
            json = JSONEncoder().encode(state)
            with open(fpath, "w") as fh:
                logging.info(f"Saving snapshot {fpath} ...")
                # logging.debug(f"Snapshot JSON Data =>\n{json}")
                fh.write(json)
                fh.flush()
                os.fsync(fh.fileno())
        except Exception as e:
            logging.exception(traceback.format_exc())
            logging.error("Can't save snapshot file '%s': %s" % (fpath, e))
            self.set_busy_error("ERROR saving snapshot", e)
            sleep(2)
            self.end_busy("save snapshot")
            return False

        if basename(fpath) != "last_state.zss":
            self.last_snapshot_fpath = fpath

        self.end_busy("save snapshot")
        return True

    def load_snapshot(self, fpath, load_chains=True, load_sequences=True, merge=False):
        """Loads a snapshot from file

        fpath : Full path and filename of snapshot file
        load_chains : True to load chains
        load_sequences : True to load sequences into step sequencer
        Returns : State dictionary or None on failure
        """

        self.start_busy("load snapshot", "loading snapshot")
        try:
            with open(fpath, "r") as fh:
                json = fh.read()
                logging.info(f"Loading snapshot '{fpath}' ...")
                # logging.debug(f"Snapshot JSON Data =>\n{json}")
        except Exception as e:
            logging.error("Can't load snapshot '%s': %s" % (fpath, e))
            self.end_busy("load snapshot")
            return None

        mute = self.zynmixer_bus.get_mute(0)
        try:
            snapshot = JSONDecoder().decode(json)
            self.set_busy_details("fixing legacy snapshot")
            converter = zynthian_legacy_snapshot(self)
            state = converter.convert_state(snapshot)

            if load_sequences:
                self.clean_sequences()

            # Load chains
            if load_chains:
                # Mute output to avoid unwanted noises
                self.mute(True)

                zynautoconnect.pause()
                if "chains" in state:
                    if "engine_config" in state:
                        engine_config = state["engine_config"]
                    else:
                        engine_config = None

                    if merge:
                        # Remove elements that are not to be merged
                        for key in ["last_snapshot_fpath", "last_zs3_id", "midi_profile_state", "zynseq"]:
                            try:
                                del state[key]
                            except:
                                pass
                        # Need to reassign chains and processor ids
                        chain_map = {}  # Map of new chain id indexed by old id
                        proc_map = {}   # Map of new processor id indexed by old id
                        # Don't import main chain
                        try:
                            del state["chains"]["0"]
                        except:
                            pass
                        new_proc_id = 0
                        for id in self.chain_manager.processors:
                            if new_proc_id <= id:
                                new_proc_id = id + 1

                        for chain_id, chain_state in state["chains"].items():
                            # Fix mixer channel
                            new_chain_id = 1
                            while new_chain_id in self.chain_manager.chains:
                                new_chain_id += 1
                            chain_map[chain_id] = new_chain_id
                            for slot, procs in enumerate(chain_state["slots"]):
                                new_procs = {}
                                for old_proc_id, proc in procs.items():
                                    new_procs[new_proc_id] = proc
                                    proc_map[old_proc_id] = new_proc_id
                                    new_proc_id += 1
                                chain_state["slots"][slot] = new_procs
                        # Fix zs3
                        procs = {}
                        for proc_id, proc_config in state["zs3"]["zs3-0"]["processors"].items():
                            if proc_id in proc_map:
                                procs[proc_map[proc_id]] = proc_config
                        state["zs3"]["zs3-0"]["processors"] = procs
                        chains = {}
                        for chain_id, chain_config in state["zs3"]["zs3-0"]["chains"].items():
                            if chain_id == '0':
                                continue
                            chains[chain_map[chain_id]] = chain_config

                            if "midi_cc" in chain_config:
                                for cc, map in chain_config["midi_cc"].items():
                                    for ctrl_cfg in map:
                                        if str(ctrl_cfg[0]) in proc_map:
                                            ctrl_cfg[0] = proc_map[str(ctrl_cfg[0])]
                        state["zs3"]["zs3-0"]["chains"] = chains
                        # We don't want to merge MIDI capture
                        try:
                            del state["zs3"]["zs3-0"]["midi_capture"]
                        except:
                            pass

                    self.chain_manager.set_state(state['chains'], engine_config, merge)
                self.chain_manager.stop_unused_engines()
                zynautoconnect.resume()

            # Load Sequences after loading chains
            if load_sequences and "zynseq" in state:
                if not self.zynseq.set_state(state["zynseq"]):
                    self.set_busy_warning("Invalid sequence data within snapshot")
                    sleep(2)

            # After loading sequiences, load initial state (ZS3-0)
            if load_chains:
                if "last_zs3_id" in state:
                    self.last_zs3_id = state["last_zs3_id"]
                else:
                    self.last_zs3_id = None
                zs3 = self.sanitize_zs3_from_json(state["zs3"])
                if not merge:
                    self.zs3 = zs3
                if self.last_zs3_id not in self.zs3:
                    self.last_zs3_id = None
                self.load_zs3(zs3["zs3-0"], autoconnect=False)
                try:
                    mute |= state['zs3']['zs3-0']['processors'][MAIN_MIXBUS_ID]['controllers']['mute']["value"]
                except:
                    pass

                # After loading initial state, enable midi autolearn in all processors
                for proc in self.chain_manager.processors.values():
                    proc.set_midi_autolearn(True)

                if "midi_profile_state" in state:
                    self.set_midi_profile_state(state["midi_profile_state"])

                # GUI
                if "gui" in state:
                    self.chain_manager.set_pinned(state["gui"].get("pinned_chains", 1))


            # Save last snapshot info and get snapshot's program number
            self.last_snapshot_count += 1
            if basename(fpath) != "last_state.zss":
                self.last_snapshot_fpath = fpath
                program = self.get_program_from_snapshot_fpath(fpath)
            elif "last_snapshot_fpath" in state:
                self.last_snapshot_fpath = state["last_snapshot_fpath"]
                program = self.get_program_from_snapshot_fpath(self.last_snapshot_fpath)
            else:
                program = None
            # Try to get program number
            if program is not None:
                self.snapshot_program = program

        except Exception as e:
            state = None
            logging.exception("Invalid snapshot: %s" % e)
            self.set_busy_error("ERROR: Invalid snapshot", e)
            sleep(2)

        zynautoconnect.request_midi_connect(True)
        zynautoconnect.request_audio_connect(True)

        # Init MPE after MIDI connection
        self.chain_manager.init_MPE()

        # Restore mute state
        self.mute(mute, 0)

        # Signal snapshot loading
        zynsigman.send_queued(zynsigman.S_STATE_MAN, zynsigman.SS_LOAD_SNAPSHOT)

        self.end_busy("load snapshot")
        return state

    @staticmethod
    def get_program_from_snapshot_fpath(fpath):
        try:
            res = int(basename(fpath)[:3])
            return res
        except Exception as e:
            return None

    def set_snapshot_midi_bank(self, bank):
        """Set the current snapshot bank

        bank: Snapshot bank (0..127)
        """

        for bank in glob(f"{self.snapshot_dir}/{bank:03d}*"):
            if isdir(bank):
                self.snapshot_bank = basename(bank)
                return

    def load_snapshot_by_prog(self, program, bank=None):
        """Loads a snapshot from its MIDI program and bank

        program : MIDI program number
        bank : MIDI bank number (Default: Use last selected bank)
        Returns : True on success
        """

        if bank is None:
            bank = self.snapshot_bank
        if bank is None:
            return  # Don't load snapshot if invalid bank selected
        if 0 <= program <= 127:
            logging.debug(f"Searching snapshot by program number ({program}) => {self.snapshot_dir}/{bank}/{program:03d}-*.zss")
            files = glob(f"{self.snapshot_dir}/{bank}/{program:03d}-*.zss")
            if files:
                self.load_snapshot(files[0])
                return True
        else:
            logging.warning(f"Program number ({program}) out of range")
        return False

    def backup_snapshot(self, path):
        """Make a backup copy of a snapshot file"""

        if isfile(path):
            dpath = dirname(path)
            fbase, fext = splitext(basename(path))
            ts_str = datetime.now().strftime("%Y%m%d%H%M%S")
            budir = dpath + "/.backup"
            if not isdir(budir):
                os.mkdir(budir)
            os.rename(path, "{}/{}.{}{}".format(budir, fbase, ts_str, fext))

    def save_default_snapshot(self):
        self.save_snapshot(self.default_snapshot_fpath)

    def load_default_snapshot(self):
        if isfile(self.default_snapshot_fpath):
            return self.load_snapshot(self.default_snapshot_fpath)

    def save_last_state_snapshot(self):
        self.save_snapshot(self.last_state_snapshot_fpath)

    def load_last_state_snapshot(self):
        if isfile(self.last_state_snapshot_fpath):
            return self.load_snapshot(self.last_state_snapshot_fpath)

    def delete_last_state_snapshot(self):
        try:
            os.remove(self.last_state_snapshot_fpath)
        except:
            pass

    # ----------------------------------------------------------------------------
    # ZS3 management
    # ----------------------------------------------------------------------------

    def get_zs3_title(self, zs3_id=None):
        """Get ZS3 title

        zs3_id : ZS3 ID (default: Use last loaded zs3)
        Returns : Title as string
        """

        try:
            if zs3_id is None:
                zs3_id = self.last_zs3_id
            return self.zs3[zs3_id]["title"]
        except:
            return zs3_id

    def set_zs3_title(self, zs3_id, title):
        self.zs3[zs3_id]["title"] = title

    def get_zs3_note(self, zs3_id=None):
        """Get ZS3 note

        zs3_id : ZS3 ID (default: Use last loaded zs3)
        Returns : Note as string, empty if the ZS3 has none
        """

        try:
            if zs3_id is None:
                zs3_id = self.last_zs3_id
            return self.zs3[zs3_id].get("note", "")
        except:
            return ""

    def set_zs3_note(self, zs3_id, note):
        """Set ZS3 note

        zs3_id : ZS3 ID
        note : Note as string. An empty note removes the key.
        """

        if note:
            self.zs3[zs3_id]["note"] = note
        else:
            self.zs3[zs3_id].pop("note", None)

    def toggle_zs3_restore_flag(self, zs3_id, type, id=None):
        zs3_state = self.zs3[zs3_id]
        if type == "midi_learn":
            zs3_state["restore_midi_learn"] = not zs3_state.get("restore_midi_learn", False)
            return
        try:
            proc_id = int(id)
            tstate = zs3_state[type][proc_id]
        except:
            return
        try:
            tstate["restore"] = not tstate["restore"]
        except:
            if type == "processors" and proc_id == ALSA_ID:
                # No override yet: invert the global default
                tstate["restore"] = not zynthian_gui_config.snapshot_mixer_settings
            else:
                tstate["restore"] = False


    def load_zs3(self, zs3_id, autoconnect=True):
        """Restore a ZS3

        zs3_id : ID of ZS3 to restore or zs3 dict
        Returns : True on success
        """

        active_phrase = 0
        is_live_state = not isinstance(zs3_id, str)
        if isinstance(zs3_id, str):
            # Try loading exact match
            try:
                zs3_state = self.zs3[zs3_id]
            except:
                # else ignore MIDI channel => try loading "program change" match
                try:
                    zs3_id = f"*/{zs3_id.split('/')[1]}"
                    zs3_state = self.zs3[zs3_id]
                except:
                    logging.info(f"Not found ZS3 matching '{zs3_id}'")
                    return False
        else:
            try:
                zs3_state = zs3_id
                zs3_id = self.last_zs3_id
                if zs3_id is None:
                    zs3_id = "zs3-0"
            except:
                zs3_id = "zs3-0"

        restored_chains = []
        restored_cc_mapping = []
        restore_midi_learn = is_live_state or zs3_id == "zs3-0" or zs3_state.get("restore_midi_learn", False)
        mute_pause = False
        if "chains" in zs3_state:
            self.set_busy_details("restoring chains state")
            for chain_id, chain_state in zs3_state["chains"].items():
                chain_id = int(chain_id)
                try:
                    restore_flag = chain_state["restore"]
                except:
                    restore_flag = True
                if not restore_flag:
                    continue
                chain = self.chain_manager.get_chain(chain_id)
                if chain:
                    restored_chains.append(chain_id)
                else:
                    continue

                if "midi_chan" in chain_state:
                    if chain.midi_chan is not None and chain.midi_chan != chain_state['midi_chan']:
                        self.chain_manager.set_midi_chan(chain_id, chain_state['midi_chan'])

                if chain.zmop_index is not None:
                    if "note_low" in chain_state:
                        lib_zyncore.zmop_set_note_low(chain.zmop_index, chain_state["note_low"])
                    else:
                        lib_zyncore.zmop_set_note_low(chain.zmop_index, 0)
                    if "note_high" in chain_state:
                        lib_zyncore.zmop_set_note_high(chain.zmop_index, chain_state["note_high"])
                    else:
                        lib_zyncore.zmop_set_note_high(chain.zmop_index, 127)
                    if "transpose_octave" in chain_state:
                        lib_zyncore.zmop_set_transpose_octave(chain.zmop_index, chain_state["transpose_octave"])
                    else:
                        lib_zyncore.zmop_set_transpose_octave(chain.zmop_index, 0)
                    if "transpose_semitone" in chain_state:
                        lib_zyncore.zmop_set_transpose_semitone(chain.zmop_index, chain_state["transpose_semitone"])
                    else:
                        lib_zyncore.zmop_set_transpose_semitone(chain.zmop_index, 0)

                if "midi_in" in chain_state:
                    chain.midi_in = self.fix_chain_router_midi_in(chain, chain_state["midi_in"])
                if "midi_out" in chain_state:
                    chain.midi_out = chain_state["midi_out"]
                if "audio_in" in chain_state:
                    chain.audio_in = chain_state["audio_in"]
                chain.audio_out = []
                if "audio_out" in chain_state:
                    for out in chain_state["audio_out"]:
                        if isinstance(out, list):
                            chain.audio_out.append(f"{self.chain_manager.processors[out[0]].jackname}:{out[1]}")
                        elif isinstance(out, str) and out.startswith("system:playback_["):
                            # Nasty temporary fix for change of output routing
                            chain.audio_out.append("^system:playback_1$|^system:playback_2$")
                        elif out not in chain.audio_out:
                            chain.audio_out.append(out)
                chain.rebuild_graph()

                if restore_midi_learn:
                    # Current (correct) chain MIDI-learn state
                    self.chain_manager.clean_midi_binding(chain_id)

        if mute_pause:
            # Wait for soft mutes to apply before changing settings
            sleep(self.jack_period)

        if "processors" in zs3_state:
            for proc_id, proc_state in zs3_state["processors"].items():
                try:
                    id = int(proc_id)
                except (TypeError, ValueError):
                    logging.error(f"Invalid processor ID in ZS3 state: {proc_id}")
                    continue
                try:
                    restore_flag = proc_state["restore"]
                except:
                    # Audio levels use the global setting unless this ZS3 has an override
                    restore_flag = zynthian_gui_config.snapshot_mixer_settings if id == ALSA_ID else True
                if not restore_flag:
                    continue
                try:
                    processor = self.chain_manager.processors[id]
                    if id < 0 or processor.chain_id in restored_chains:
                        self.set_busy_details(f"restoring {processor.get_basepath()} state")
                        processor.set_state(proc_state)
                except Exception as e:
                    logging.error(f"Failed to restore processor {proc_id} state => {e}")

        if "active_chain" in zs3_state:
            self.chain_manager.set_active_chain_by_id(zs3_state["active_chain"])
        if "active_phrase" in zs3_state:
            active_phrase = zs3_state["active_phrase"]

        if "midi_capture" in zs3_state:
            self.set_busy_details("restoring midi capture state")
            self.set_midi_capture_state(zs3_state['midi_capture'], restore_midi_learn=restore_midi_learn)

        if "global" in zs3_state:
            try:
                zynautoconnect.set_ext_clock_device_name(zs3_state["global"]["clock_source"])
            except:
                zynautoconnect.set_ext_clock_device_name(None)
            try:
                zynautoconnect.set_midi_clock_output_ports(zs3_state["global"]["clock_outputs"])
            except:
                zynautoconnect.set_midi_clock_output_ports([])
            try:
                zynautoconnect.set_zynseq_exclude_ports(zs3_state["global"]["zynseq_excluded_inputs"])
            except:
                zynautoconnect.set_zynseq_exclude_ports([])

            if "midi_transpose" in zs3_state["global"]:
                lib_zyncore.set_global_transpose(int(zs3_state["global"]["midi_transpose"]))

            if "zctrl_x" in zs3_state["global"]:
                try:
                    processor = self.chain_manager.processors[zs3_state["global"]["zctrl_x"][0]]
                    self.zctrl_x = processor.controllers_dict[zs3_state["global"]["zctrl_x"][1]]
                except:
                    self.zctrl_x = None
            if "zctrl_y" in zs3_state["global"]:
                try:
                    processor = self.chain_manager.processors[zs3_state["global"]["zctrl_y"][0]]
                    self.zctrl_y = processor.controllers_dict[zs3_state["global"]["zctrl_y"][1]]
                except:
                    self.zctrl_y = None
            if "zynaptik" in zs3_state["global"]:
                try:
                    zynaptik_config = zs3_state["global"]["zynaptik"]
                    lib_zyncore.zynaptik_cvin_set_volts_octave(ctypes.c_float(zynaptik_config["cvin_volts_octave"]))
                    lib_zyncore.zynaptik_cvin_set_note0(zynaptik_config["cvin_note0"])
                    lib_zyncore.zynaptik_cvout_set_volts_octave(ctypes.c_float(zynaptik_config["cvout_volts_octave"]))
                    lib_zyncore.zynaptik_cvout_set_note0(zynaptik_config["cvout_note0"])
                except:
                    pass

        if not is_live_state:
            self.last_zs3_id = zs3_id
        self.zynseq.select_phrase(active_phrase, True)
        zynsigman.send(zynsigman.S_STATE_MAN, zynsigman.SS_LOAD_ZS3, zs3_id=zs3_id)

        if autoconnect:
            zynautoconnect.request_midi_connect(True)
            zynautoconnect.request_audio_connect(True)
        return True

    def get_next_zs3_index(self):
        used_indexes = []
        for zid, state in self.zs3.items():
            if state['title'].startswith("ZS3-"):
                try:
                    used_indexes.append(int(state['title'].split('-')[1]))
                except:
                    pass
            elif zid.startswith("zs3-"):
                try:
                    used_indexes.append(int(zid.split('-')[1]))
                except:
                    pass

        used_indexes.sort()
        try:
            return max(used_indexes[-1] + 1, len(self.zs3))
        except:
            return len(self.zs3)

    @staticmethod
    def is_global_proc_id(proc_id):
        """True for global processors with their own restore option in ZS3s (audio levels, audio player, tempo...)"""
        try:
            proc_id = int(proc_id)
        except (TypeError, ValueError):
            return False
        return proc_id < 0 and proc_id != MAIN_MIXBUS_ID

    def save_zs3(self, zs3_id=None, title=None):
        """Store current state as ZS3

        zs3_id : ID of zs3 to save / overwrite (Default: Create new id)
        title : ZS3 title (Default: Create new title)
        """

        index = self.get_next_zs3_index()

        if zs3_id is None:
            zs3_id = f"zs3-{index}"

        if title is None:
            title = self.midi_learn_pc

        if not title:
            # Existing ZS3s => keep current title
            if zs3_id in self.zs3:
                title = self.zs3[zs3_id]['title']
            # New ZS3 => autogenerate title
            else:
                title = f"ZS3-{index}"

        # Store persistent config
        restore_flags = {}  # Restore options of processors => {proc_id: bool}. Absent: default.
        omit_chains = []
        restore_midi_learn = False
        note = ""
        if zs3_id in self.zs3:
            zs3 = self.zs3[zs3_id]
            if "processors" in zs3:
                for proc_id, proc in zs3["processors"].items():
                    # Keep explicit True too: the default of global processors (e.g. audio levels) may be False
                    if "restore" in proc:
                        restore_flags[proc_id] = proc["restore"]
            if "chains" in zs3:
                for chain_id, chain in zs3["chains"].items():
                    if "restore" in chain and not chain["restore"]:
                        omit_chains.append(chain_id)
            restore_midi_learn = zs3.get("restore_midi_learn", False)
            note = zs3.get("note", "")
        # ZS3-0 (last state) restores the global processors (e.g. audio levels) like the last loaded ZS3
        if zs3_id == "zs3-0" and self.last_zs3_id != "zs3-0" and self.last_zs3_id in self.zs3:
            for proc_id in [pid for pid in restore_flags if self.is_global_proc_id(pid)]:
                del restore_flags[proc_id]
            for proc_id, proc in self.zs3[self.last_zs3_id].get("processors", {}).items():
                if "restore" in proc and self.is_global_proc_id(proc_id):
                    restore_flags[proc_id] = proc["restore"]

        # Initialise zs3
        self.zs3[zs3_id] = {
            "title": title,
            "active_chain": self.chain_manager.active_chain.chain_id,
            "active_phrase": self.zynseq.phrase,
            "global": {}
        }
        if restore_midi_learn:
            self.zs3[zs3_id]["restore_midi_learn"] = True
        if note:
            self.zs3[zs3_id]["note"] = note

        chain_states = {}
        for chain_id, chain in self.chain_manager.chains.items():
            chain_state = {}
            if chain_id in omit_chains:
                chain_state["restore"] = False
            if chain.is_midi():
                note_low = lib_zyncore.zmop_get_note_low(chain.zmop_index)
                if note_low > 0:
                    chain_state["note_low"] = note_low
                note_high = lib_zyncore.zmop_get_note_high(chain.zmop_index)
                if note_high < 127:
                    chain_state["note_high"] = note_high
                transpose_octave = lib_zyncore.zmop_get_transpose_octave(chain.zmop_index)
                if transpose_octave:
                    chain_state["transpose_octave"] = transpose_octave
                transpose_semitone = lib_zyncore.zmop_get_transpose_semitone(chain.zmop_index)
                if transpose_semitone:
                    chain_state["transpose_semitone"] = transpose_semitone
                chain_state["midi_chan"] = chain.midi_chan
                if chain.midi_in:
                    chain_state["midi_in"] = chain.midi_in.copy()
                if chain.midi_out:
                    chain_state["midi_out"] = chain.midi_out.copy()
            chain_state["audio_in"] = chain.audio_in.copy()
            chain_state["audio_out"] = []
            for out in chain.audio_out:
                if out in zynautoconnect.get_sidechain_portnames():
                    client_name, port_name = out.split(":", 1)
                    for i, proc in self.chain_manager.processors.items():
                        if proc.jackname == client_name:
                            out = [i, port_name]
                            break
                chain_state["audio_out"].append(out)
            if chain_state:
                chain_states[chain_id] = chain_state
        if chain_states:
            self.zs3[zs3_id]["chains"] = chain_states

        # Add processors
        processor_states = {}
        for id, processor in self.chain_manager.processors.items():
            processor_state = {
                "bank_info": processor.bank_info,
                "bank_subdir_info": processor.bank_subdir_info,
                "preset_info": processor.preset_info,
                "preset_subdir_info": processor.preset_subdir_info,
                "controllers": {},
                "current_screen_index": processor.current_screen_index
            }

            if id in restore_flags:
                processor_state["restore"] = restore_flags[id]

            # Add controllers
            for symbol, zctrl in processor.controllers_dict.items():
                processor_state["controllers"][symbol] = zctrl.get_state()
            # files under a data root are named by the root, so the snapshot moves with them (zynthian_portable_path)
            processor_states[id] = zynthian_portable_path.portable_state(
                processor_state, zynthian_portable_path.path_symbols(processor.controllers_dict))
        if processor_states:
            self.zs3[zs3_id]["processors"] = processor_states

        # Add MIDI capture state
        mcstate = self.get_midi_capture_state()
        if mcstate:
            self.zs3[zs3_id]["midi_capture"] = mcstate

        # Add global parameters
        self.zs3[zs3_id]["global"]["clock_source"] = zynautoconnect.get_ext_clock_device_name()
        self.zs3[zs3_id]["global"]["clock_outputs"] = zynautoconnect.get_midi_clock_output_ports()
        self.zs3[zs3_id]["global"]["zynseq_excluded_inputs"] = zynautoconnect.get_zynseq_exclude_ports()
        self.zs3[zs3_id]["global"]["midi_transpose"] = lib_zyncore.get_global_transpose()
        try:
            processor_id = self.zctrl_x.processor.id
            symbol = self.zctrl_x.symbol
            self.zs3[zs3_id]["global"]["zctrl_x"] = [processor_id, symbol]
        except:
            pass
        try:
            processor_id = self.zctrl_y.processor.id
            symbol = self.zctrl_y.symbol
            self.zs3[zs3_id]["global"]["zctrl_y"] = [processor_id, symbol]
        except:
            pass
        try:
            if callable(lib_zyncore.init_zynaptik):
                lib_zyncore.zynaptik_cvin_get_volts_octave.restype = ctypes.c_float
                lib_zyncore.zynaptik_cvout_get_volts_octave.restype = ctypes.c_float
                zynaptik_config = {
                    "cvin_volts_octave": lib_zyncore.zynaptik_cvin_get_volts_octave(),
                    "cvin_note0": lib_zyncore.zynaptik_cvin_get_note0(),
                    "cvout_volts_octave": lib_zyncore.zynaptik_cvout_get_volts_octave(),
                    "cvout_note0": lib_zyncore.zynaptik_cvout_get_note0()
                }
                self.zs3[zs3_id]["global"]["zynaptik"] = zynaptik_config
        except:
            pass

        if zs3_id != 'zs3-0':
            self.last_zs3_id = zs3_id
        zynsigman.send(zynsigman.S_STATE_MAN, zynsigman.SS_SAVE_ZS3, zs3_id=zs3_id)

    def delete_zs3(self, zs3_id):
        """Remove a ZS3

        zs3_id : Index of ZS3 to remove
        """
        try:
            del (self.zs3[zs3_id])
            if self.last_zs3_id == zs3_id:
                self.last_zs3_id = None

        except:
            logging.info("Tried to remove non-existant ZS3")

    def clone_zs3(self, zs3_id, title=None):
        """Copy a ZS3, placing the copy directly after it

        Saving a new ZS3 stores the *current* state; this copies the state the
        source ZS3 already holds, so the copy is exact however much has been
        touched since it was loaded. The copy gets a new 'zs3-N' id and so no
        program change of its own.

        zs3_id : ZS3 ID to copy
        title : Title for the copy (Default: autogenerate as for a new ZS3)
        Returns : ID of the copy, or None if there is nothing to copy
        """

        if zs3_id == "zs3-0" or zs3_id not in self.zs3:
            logging.info(f"Can't clone ZS3 '{zs3_id}'")
            return None
        index = self.get_next_zs3_index()
        new_zs3_id = f"zs3-{index}"
        self.zs3[new_zs3_id] = deepcopy(self.zs3[zs3_id])
        if not title:
            title = f"ZS3-{index}"
        self.zs3[new_zs3_id]["title"] = title
        self.move_zs3(new_zs3_id, self.get_zs3_ids().index(zs3_id) + 1)
        return new_zs3_id

    def move_zs3(self, zs3_id, index):
        """Move a ZS3 within the stepping order

        Stepping and the ZS3 screen both walk the zs3 dictionary in insertion
        order, so reordering is rebuilding that dictionary with its keys in a
        new order. 'zs3-0' keeps whatever slot it had: it is not part of the
        stepping order, and the ZS3 screen lists it apart from the saved ZS3s.

        zs3_id : ZS3 ID to move
        index : New position, zero-based, among the ZS3s that stepping walks
        Returns : True if the order changed
        """

        zs3_ids = self.get_zs3_ids()
        try:
            current = zs3_ids.index(zs3_id)
        except ValueError:
            logging.info(f"Tried to move non-existent ZS3 '{zs3_id}'")
            return False
        index = min(max(index, 0), len(zs3_ids) - 1)
        if index == current:
            return False
        zs3_ids.insert(index, zs3_ids.pop(current))

        moved = iter(zs3_ids)
        zs3 = {}
        for key in self.zs3:
            if key == "zs3-0":
                zs3[key] = self.zs3[key]
            else:
                new_key = next(moved)
                zs3[new_key] = self.zs3[new_key]
        self.zs3 = zs3
        return True

    def reset_zs3(self):
        """Remove all ZS3"""

        # ZS3 list (subsnapshots)
        self.zs3 = {}

    def sanitize_zs3_from_json(self, zs3_state):
        """Fix chain & processor ID keys in ZS3 data decoded from JSON"""

        # TODO: Temporal compatibility fix with older vangelis => To remove!!
        if 'last_zs3' in zs3_state:
            if self.last_zs3_id is None:
                self.last_zs3_id = zs3_state['last_zs3']
            del zs3_state['last_zs3']

        for zs3_key, state in zs3_state.items():
            if 'chains' in state:
                fixed_chains = {}
                for chain_id, chain_state in state['chains'].items():
                    try:
                        chain_id = int(chain_id)
                    except:
                        logging.error(
                            f"Chain in ZS3 {zs3_key} has an invalid ID: {chain_id}")
                        continue
                    fixed_chains[chain_id] = chain_state
                state['chains'] = fixed_chains
            if 'processors' in state:
                fixed_processors = {}
                for processor_id, processor_state in state['processors'].items():
                    try:
                        processor_id = int(processor_id)
                    except:
                        logging.error(
                            f"Processor in ZS3 {zs3_key} has an invalid ID: {processor_id}")
                        continue
                    fixed_processors[processor_id] = processor_state
                state['processors'] = fixed_processors

        return zs3_state

    def purge_zs3(self):
        """Remove non-existant chains and processors from ZS3 state"""

        for key, state in self.zs3.items():
            if state["active_chain"] not in self.chain_manager.chains:
                state["active_chain"] = self.chain_manager.active_chain.chain_id
            if "processors" in state:
                for processor_id in list(state["processors"]):
                    if int(processor_id) not in self.chain_manager.processors \
                            and str(processor_id) not in self.chain_manager.__dict__.get("unbuilt", {}):
                        logging.debug(
                            f"Purging processor {processor_id} from ZS3 {key}")
                        del state["processors"][processor_id]
            if "chains" in state:
                for chain_id in list(state["chains"]):
                    if int(chain_id) not in self.chain_manager.chains:
                        logging.debug(
                            f"Purging chain {chain_id} from ZS3 {key}")
                        del state["chains"][chain_id]

    def get_last_zs3_index(self):
        return list(self.zs3.keys()).index(self.last_zs3_id)

    def get_zs3_id_by_index(self, index):
        try:
            return list(self.zs3.keys())[index]
        except:
            logging.warning(f"Can't find ZS3 with index {index}")

    def save_zs3_by_index(self, index):
        zs3_id = self.get_zs3_id_by_index(index)
        if zs3_id:
            return self.save_zs3(zs3_id)

    def load_zs3_by_index(self, index):
        zs3_id = self.get_zs3_id_by_index(index)
        if zs3_id:
            return self.load_zs3(zs3_id)

    def get_zs3_ids(self):
        """Get the ZS3 ids that stepping walks, in order

        Excludes 'zs3-0', which is the state the snapshot was saved in rather
        than a registration, and which the ZS3 screen already lists apart from
        the saved ZS3s.
        Returns : List of ZS3 ids
        """

        return [zs3_id for zs3_id in self.zs3 if zs3_id != "zs3-0"]

    def load_next_zs3(self, cycle=False):
        """Restore the next ZS3, or the first if none is loaded

        cycle: Bool. True for cycling zs3s.
        Returns : True on success
        """

        zs3_ids = self.get_zs3_ids()
        if not zs3_ids:
            return False
        try:
            index = zs3_ids.index(self.last_zs3_id) + 1
        except ValueError:
            # Nothing loaded, or the default state is loaded => start at the first
            index = 0
        if index >= len(zs3_ids):
            if cycle:
                index = 0
            else:
                return False
        return self.load_zs3(zs3_ids[index])

    def load_prev_zs3(self, cycle=False):
        """Restore the previous ZS3, or the last if none is loaded

        cycle: Bool. True for cycling zs3s.
        Returns : True on success
        """

        zs3_ids = self.get_zs3_ids()
        if not zs3_ids:
            return False
        try:
            index = zs3_ids.index(self.last_zs3_id) - 1
        except ValueError:
            # Nothing loaded, or the default state is loaded => start at the last
            index = len(zs3_ids) - 1
        if index < 0:
            if cycle:
                index = len(zs3_ids) - 1
            else:
                return False
        return self.load_zs3(zs3_ids[index])

    # ------------------------------------------------------------------
    # Jackd Info
    # ------------------------------------------------------------------

    def get_jackd_samplerate(self):
        """Get the samplerate that jackd is running"""

        return zynautoconnect.get_jackd_samplerate()

    def get_jackd_blocksize(self):
        """Get the block size used by jackd"""

        return zynautoconnect.get_jackd_blocksize()

    # ------------------------------------------------------------------
    # All Notes/Sounds Off => PANIC!
    # ------------------------------------------------------------------

    def all_sounds_off(self):
        logging.info("All Sounds Off!")
        for chan in range(16):
            lib_zyncore.ui_send_ccontrol_change(chan, 120, 0)
        self.zynseq.transport_stop("ALL")

    def all_notes_off(self):
        logging.info("All Notes Off!")
        self.zynseq.libseq.stop()
        for chan in range(16):
            lib_zyncore.ui_send_ccontrol_change(chan, 123, 0)
        try:
            lib_zyncore.zynaptik_all_gates_off()
        except:
            pass
        zynsigman.send_queued(zynsigman.S_STATE_MAN, zynsigman.SS_ALL_NOTES_OFF, chan=None)

    def raw_all_notes_off(self):
        logging.info("Raw All Notes Off!")
        lib_zyncore.ui_send_all_notes_off()

    def all_sounds_off_chan(self, chan):
        logging.info(f"All Sounds Off for channel {chan}!")
        lib_zyncore.ui_send_ccontrol_change(chan, 120, 0)

    def all_notes_off_chan(self, chan):
        logging.info(f"All Notes Off for channel {chan}!")
        lib_zyncore.ui_send_ccontrol_change(chan, 123, 0)
        zynsigman.send_queued(zynsigman.S_STATE_MAN, zynsigman.SS_ALL_NOTES_OFF, chan=chan)

    def raw_all_notes_off_chan(self, chan):
        logging.info(f"Raw All Notes Off for channel {chan}!")
        lib_zyncore.ui_send_all_notes_off_chan(chan)

    # ------------------------------------------------------------------
    # MPE initialization
    # ------------------------------------------------------------------

    def init_mpe_zones(self, lower_n_chans, upper_n_chans):
        # Configure Lower Zone
        if not isinstance(lower_n_chans, int) or lower_n_chans < 0 or lower_n_chans > 0xF:
            logging.error(
                f"Can't initialize MPE Lower Zone. Incorrect num of channels ({lower_n_chans})")
        else:
            lib_zyncore.ctrlfb_send_ccontrol_change(0x0, 0x79, 0x0)
            lib_zyncore.ctrlfb_send_ccontrol_change(0x0, 0x64, 0x6)
            lib_zyncore.ctrlfb_send_ccontrol_change(0x0, 0x65, 0x0)
            lib_zyncore.ctrlfb_send_ccontrol_change(0x0, 0x06, lower_n_chans)

        # Configure Upper Zone
        if not isinstance(upper_n_chans, int) or upper_n_chans < 0 or upper_n_chans > 0xF:
            logging.error(
                f"Can't initialize MPE Upper Zone. Incorrect num of channels ({upper_n_chans})")
        else:
            lib_zyncore.ctrlfb_send_ccontrol_change(0xF, 0x79, 0x0)
            lib_zyncore.ctrlfb_send_ccontrol_change(0xF, 0x64, 0x6)
            lib_zyncore.ctrlfb_send_ccontrol_change(0xF, 0x65, 0x0)
            lib_zyncore.ctrlfb_send_ccontrol_change(0xF, 0x06, upper_n_chans)

    # ----------------------------------------------------------------------------
    # MIDI Capture State
    # ----------------------------------------------------------------------------

    def get_midi_capture_state(self):
        """Get state related to midi input (capture): flags, chain routing, etc.

        Returns : dictionary with state
        """
        mcstate = {}
        ctrldev_state_drivers = self.ctrldev_manager.get_state_drivers()
        for izmip in range(NUM_MIDI_DEVS_IN):
            if zynautoconnect.devices_in[izmip] is None:
                continue
            try:
                uid = zynautoconnect.devices_in[izmip].aliases[0]
            except:
                logging.error(f"No aliases for device connected to {izmip} => Skipping!")
                continue
            routed_chains = []
            for ch in range(MAX_NUM_ZMOPS):
                if lib_zyncore.zmop_get_route_from(ch, izmip):
                    routed_chains.append(ch)
            mcstate[uid] = {
                "zmip_input_mode": bool(lib_zyncore.zmip_get_flag_active_chain(izmip)),
                "zmip_sysex": bool(lib_zyncore.zmip_get_flag_sysex(izmip)),
                #"zmip_system": bool(lib_zyncore.zmip_get_flag_system(izmip)),
                #"zmip_system_rt": bool(lib_zyncore.zmip_get_flag_system_rt(izmip)),
                "disable_ctrldev": self.ctrldev_manager.get_disabled_driver(uid),
                "ctrldev_driver": self.ctrldev_manager.get_driver_class_name(izmip),
                "routed_chains": routed_chains,
                "midi_learn": {}
            }
            # Ctrldev driver state
            if uid in ctrldev_state_drivers:
                mcstate[uid]["ctrldev_state"] = ctrldev_state_drivers[uid]
            # Audio inputs of the audio to MIDI converter input feeding this output (input 1 => output 1, ...)
            if uid in AUDIO2MIDI_UIDS:
                mcstate[uid]["audio_in"] = list(self.audio2midi_in[AUDIO2MIDI_UIDS.index(uid)])
            # Add MIDI mapping
            for key, zctrls in self.chain_manager.midi_cc_binding.items():
                cc, chan, zmip, chain_id = self.chain_manager.unpack_midi_bind_key(key)
                ss_key = f"{chain_id:02x}{chan:02x}{cc:02x}"
                if izmip == zmip:
                    mcstate[uid]["midi_learn"][ss_key] = []
                    for zctrl in zctrls:
                        mcstate[uid]["midi_learn"][ss_key].append([zctrl.processor.id, zctrl.symbol])

        # Routing of the audio to MIDI converter outputs while the converter isn't running (e.g. JACK restart)
        for uid, routes in self.audio2midi_routes.items():
            if uid not in mcstate:
                mcstate[uid] = {"routed_chains": list(routes), "midi_learn": {},
                                "audio_in": list(self.audio2midi_in[AUDIO2MIDI_UIDS.index(uid)])}

        mcstate["zynmidi"] = {"midi_learn": {}}
        # Add global / absolute MIDI mapping
        """ TODO: Internal MIDI learn is not (correctly) inplemented
        for key, zctrls in self.chain_manager.midi_cc_binding.items():
            if 0xff0000 == key & 0xff0000:
                key_low = key & 0xff7f
                mcstate["zynmidi"]["midi_learn"][key_low] = []
                for zctrl in zctrls:
                    mcstate["zynmidi"]["midi_learn"][key_low].append([zctrl.processor.id, zctrl.symbol])
        """

        return mcstate

    @staticmethod
    def fix_chain_router_midi_in(chain, midi_in):
        """Get the MIDI inputs of a chain from its saved state, fed by its own MIDI router output

        A chain's processors are fed by the router output of its zmop ("ZynMidiRouter:chN_out"). The zmop is
        assigned when the chain is created and may differ from the one in a saved state (e.g. it wasn't free), so
        a saved router output could be another chain's: the chain would play the other chain's MIDI and not its own.

        chain : Chain object
        midi_in : MIDI inputs from the saved state
        Returns : MIDI inputs with any router output replaced by the chain's own (removed if it has no zmop)
        """

        result = []
        for src in midi_in:
            if isinstance(src, str) and ROUTER_CHAIN_OUT_RE.match(src):
                if chain.zmop_index is None or chain.zmop_index < 0:
                    logging.warning(f"Chain {chain.chain_id} has no MIDI router output: ignoring MIDI input {src}")
                    continue
                own = f"ZynMidiRouter:ch{chain.zmop_index}_out"
                if src != own:
                    logging.warning(f"Chain {chain.chain_id} MIDI input {src} isn't its router output: using {own}")
                src = own
            if src not in result:
                result.append(src)
        return result

    def set_midi_capture_state(self, mcstate=None, restore_midi_learn=True):
        """ Set midi input (capture) state: flags, chain routing, etc.
        Args:
            mcstate : dictionary with state. None for reset state to defaults.
            restore_midi_learn: True to restore absolute MIDI CC binding
        """
        if mcstate:
            ctrldev_state_drivers = {}
            for uid, state in mcstate.items():
                #logging.debug(f"MCSTATE {uid} => {state}")
                if uid != "zynmidi":
                    izmip = zynautoconnect.get_midi_in_devid_by_uid(uid, zynthian_gui_config.midi_usb_by_port)
                    if izmip is None:
                        if uid in AUDIO2MIDI_UIDS:
                            # Converter not running: routing is applied when it starts
                            try:
                                self.audio2midi_routes[uid] = list(state["routed_chains"])
                            except:
                                pass
                            self.set_audio2midi_in_state(uid, state)
                        continue
                    try:
                        lib_zyncore.zmip_set_flag_active_chain(izmip, bool(state["zmip_input_mode"]))
                    except:
                        pass
                    # Snapshots without this key predate the option => SysEx disabled
                    lib_zyncore.zmip_set_flag_sysex(izmip, bool(state.get("zmip_sysex", False)))
                    """
                    try:
                        lib_zyncore.zmip_set_flag_system(izmip, bool(state["zmip_system"]))
                    except:
                        pass
                    try:
                        lib_zyncore.zmip_set_flag_system_rt(izmip, bool(state["zmip_system_rt"]))
                    except:
                        pass
                    """
                    if uid in AUDIO2MIDI_UIDS:
                        self.set_audio2midi_in_state(uid, state)
                    zynautoconnect.update_midi_in_dev_mode(izmip)
                    try:
                        # TODO: Use ctrldev_driver=None to disable driver
                        if state["disable_ctrldev"]:
                            self.ctrldev_manager.unload_driver(izmip, True)
                        else:
                            self.ctrldev_manager.load_driver(izmip, state["ctrldev_driver"])
                    except:
                        pass
                    try:
                        ctrldev_state_drivers[uid] = state["ctrldev_state"]
                    except:
                        pass
                    # Route chain zmops
                    try:
                        routed_chains = state["routed_chains"]
                        for ch in range(0, 16):
                            lib_zyncore.zmop_set_route_from(ch, izmip, ch in routed_chains)
                    except:
                        pass
                else:
                    izmip = 0xff

                # MIDI-learn state
                if restore_midi_learn:
                    try:
                        midi_learn_state = state["midi_learn"]
                    except:
                        try:
                            midi_learn_state = state["midi_cc"]
                        except:
                            midi_learn_state = None
                    if midi_learn_state:
                        for key, cfg in midi_learn_state.items():
                            key = int(key, 16)
                            for proc_id, symbol in cfg:
                                try:
                                    processor = self.chain_manager.processors[proc_id]
                                except:
                                    continue
                                try:
                                    zctrl = processor.controllers_dict[symbol]
                                except:
                                    logging.warning(f"Can't MIDI learn '{symbol}'. Controller not found in processor {proc_id}.")
                                    continue
                                chan = (key >> 8) & 0xff
                                cc = key & 0x7f
                                chain_id = (key >> 16) & 0xff
                                if chain_id == 0xff:
                                    chain_id = None
                                self.chain_manager.add_midi_binding(zctrl, cc, chan, izmip, chain_id)
            self.ctrldev_manager.set_state_drivers(ctrldev_state_drivers)

        else:
            zynautoconnect.reset_midi_in_dev_all()
        self.update_audio2midi_outputs()

    # ------------------------------------------------------------------
    # MIDI learning
    # ------------------------------------------------------------------

    def set_midi_learn(self, state):
        """Enable / disable MIDI learn in MIDI router

        state : True to enable MIDI learn
        """

        lib_zyncore.set_midi_learning_mode(state)
        self.midi_learn_state = state

    def enable_learn_cc(self, zctrl):
        """Enable MIDI CC learning

        zctrl : zctrl to learn to
        """

        self.disable_learn_pc()
        self.midi_learn_zctrl = zctrl
        self.midi_learn_zctrl.midi_cc_mode_reset()
        self.set_midi_learn(True)

    def disable_learn_cc(self):
        """Disables MIDI CC learning"""

        self.midi_learn_zctrl = None
        self.set_midi_learn(False)

    def get_midi_learn_zctrl(self):
        try:
            return self.midi_learn_zctrl
        except:
            return None

    def enable_learn_pc(self, zs3_name=""):
        self.disable_learn_cc()
        self.midi_learn_pc = zs3_name
        self.set_midi_learn(True)

    def disable_learn_pc(self):
        self.midi_learn_pc = None
        self.set_midi_learn(False)

    # ---------------------------------------------------------------------------
    # MIDI Router Init & Config
    # ---------------------------------------------------------------------------

    def init_midi(self):
        """Initialise MIDI configuration"""
        try:
            # Set active MIDI channel
            lib_zyncore.set_active_midi_chan(zynthian_gui_config.active_midi_channel)
            # Set Global Tuning
            self.fine_tuning_freq = zynthian_gui_config.midi_fine_tuning
            lib_zyncore.set_tuning_freq(ctypes.c_double(self.fine_tuning_freq))
            # Set MIDI Master Channel
            lib_zyncore.set_midi_master_chan(zynthian_gui_config.master_midi_channel)
            # Setup MIDI filter rules
            self.init_midi_filter()
        except Exception as e:
            logging.error(f"ERROR initializing MIDI : {e}")

    def init_midi_filter(self):
        """Reload MIDI Filter Rules"""
        if self.midi_filter_script:
            self.midi_filter_script.clean()
        midi_filter_rules = zynthian_gui_config.midi_filter_rules
        if zynthian_gui_config.midi_chanpress_cc > 0:
            midi_filter_rules += f"\nMAP  CP =>  CC#{zynthian_gui_config.midi_chanpress_cc}\n"
        self.midi_filter_script = zynthian_midi_filter.MidiFilterScript(midi_filter_rules)

    def reload_midi_config(self):
        """Reload MIDI configuration from saved state"""

        zynconf.load_config()
        midi_profile_fpath = zynconf.get_midi_config_fpath()
        if midi_profile_fpath:
            zynconf.load_config(True, midi_profile_fpath)
            zynthian_gui_config.set_midi_config()
            zynthian_gui_config.set_mmc_config()
            self.init_midi()
            self.init_midi_services()
            zynautoconnect.request_midi_connect()

    def init_midi_services(self):
        """Start/Stop MIDI aux. services"""

        self.default_rtpmidi()
        self.default_qmidinet()
        self.default_touchosc()
        self.default_bluetooth()
        self.start_audio2midi()

    # -------------------------------------------------------------------
    # MIDI profile
    # -------------------------------------------------------------------

    def get_midi_profile_state(self):
        """Get MIDI profile state as an ordered dictionary"""

        midi_profile_state = {}
        for key in os.environ.keys():
            if key.startswith("ZYNTHIAN_MIDI_"):
                midi_profile_state[key[14:]] = os.environ[key]
        midi_profile_state["port_names"] = zynautoconnect.get_port_friendly_names()
        return midi_profile_state

    def set_midi_profile_state(self, state):
        """Set MIDI profile from state

        state : MIDI profile state dictionary
        """

        if state is not None:
            for key in state:
                if key == "port_names":
                    zynautoconnect.set_midi_port_names(state[key])
                # Drop Master Channel config, as it's global
                elif not key.startswith("MASTER_"):
                    os.environ["ZYNTHIAN_MIDI_" + key] = state[key]
            zynthian_gui_config.set_midi_config()
            self.init_midi()
            self.init_midi_services()
            zynautoconnect.request_midi_connect()
            return True

    def reset_midi_profile(self):
        """Clear MIDI profiles"""

        self.reload_midi_config()

    # ---------------------------------------------------------------------------
    # Global Audio Player
    # ---------------------------------------------------------------------------

    def create_audio_player(self):
        if not self.audio_player:
            self.audio_player = self.chain_manager.add_processor(None, "AP", None, AUDIO_PLAYER_ID)
            self.audio_player.name = "Audio Player"

    def destroy_audio_player(self):
        if self.audio_player:
            self.chain_manager.remove_processor(None, self.audio_player)
            self.audio_player = None
            self.status_audio_player = False

    def start_audio_player(self):
        if (self.audio_player.preset_name and os.path.exists(self.audio_player.preset_info[0])) or zynaudioplayer.get_filename(self.audio_player.handle):
            zynaudioplayer.start_playback(self.audio_player.handle)
        else:
            self.audio_player.engine.load_latest()
            zynaudioplayer.start_playback(self.audio_player.handle)

    def stop_audio_player(self, reset_pos=False):
        zynaudioplayer.stop_playback(self.audio_player.handle)
        if reset_pos:
            zynaudioplayer.set_position(self.audio_player.handle, 0.0)

    def toggle_audio_player(self):
        """Toggle playback of global audio player"""

        if zynaudioplayer.get_playback_state(self.audio_player.handle):
            self.stop_audio_player()
        else:
            self.start_audio_player()

    # ---------------------------------------------------------------------------
    # Global MIDI Player
    # ---------------------------------------------------------------------------

    def get_new_capture_fpath(self, ext="mid"):
        exdirs = zynthian_gui_config.get_external_storage_dirs(ex_data_dir)
        path = None
        filename = None
        if exdirs:
            for path in exdirs:
                if not self.check_mount_readonly(path):
                    filename = datetime.now().strftime("%Y-%m-%d_%H%M%S")
                    break
        if not filename:
            path = capture_dir_sdc
            filename = datetime.now().strftime("%Y-%m-%d_%H%M%S")
        if self.last_snapshot_fpath and len(self.last_snapshot_fpath) > 4:
            filename += "_" + os.path.basename(self.last_snapshot_fpath[:-4])
        filename = filename.replace("/", ";").replace(">", ";").replace(" ; ", ";")
        return f"{path}/{filename}.{ext}"

    def check_mount_readonly(self, path):
        stat = os.statvfs(path)
        return bool(stat.f_flag & os.ST_RDONLY)

    def start_midi_record(self):
        if not libsmf.isRecording():
            libsmf.unload(self.smf_recorder)
            libsmf.startRecording()
            zynsigman.send(zynsigman.S_STATE_MAN, zynsigman.SS_MIDI_RECORDER_STATE, state=True)
            return True
        else:
            return False

    def stop_midi_record(self):
        result = False
        if libsmf.isRecording():
            logging.info("STOPPING MIDI RECORDING ...")
            libsmf.stopRecording()

            fpath = self.get_new_capture_fpath("mid")
            if zynsmf.save(self.smf_recorder, fpath):
                self.sync = True
                self.last_midi_file = fpath
                result = True

            zynsigman.send(zynsigman.S_STATE_MAN, zynsigman.SS_MIDI_RECORDER_STATE, state=False)

        return result

    def toggle_midi_record(self):
        if libsmf.isRecording():
            self.stop_midi_record()
        else:
            self.start_midi_record()

    def set_tempo(self, tempo):
        self.zynseq.set_tempo(tempo)

    def start_midi_playback(self, fpath):
        self.stop_midi_playback()
        if fpath is None:
            if self.last_midi_file:
                fpath = self.last_midi_file
            else:
                # Get latest file
                latest_mtime = 0
                for dir in [capture_dir_sdc] + zynthian_gui_config.get_external_storage_dirs(ex_data_dir):
                    for fn in glob(f"{dir}//*.mid"):
                        mtime = os.path.getmtime(fn)
                        if mtime > latest_mtime:
                            fpath = fn
                            latest_mtime = mtime

        if fpath is None:
            logging.info("No track to play!")
            return self.status_midi_player

        try:
            zynsmf.load(self.smf_player, fpath)
            tempo = libsmf.getTempo(self.smf_player, 0)
            logging.info(f"STARTING MIDI PLAY '{fpath}' => {tempo}BPM")
            self.set_tempo(tempo)
            libsmf.startPlayback()
            self.zynseq.transport_start("zynsmf")
            if libsmf.getPlayState() != zynsmf.PLAY_STATE_STOPPED:
                self.status_midi_player = True
                zynsigman.send(zynsigman.S_STATE_MAN, zynsigman.SS_MIDI_PLAYER_STATE, state=True)
                self.status_midi_player = False
            self.last_midi_file = fpath
        except Exception as e:
            logging.error(f"ERROR STARTING MIDI PLAY: {e}")
            return False
        return self.status_midi_player

    def stop_midi_playback(self):
        if libsmf.getPlayState() != zynsmf.PLAY_STATE_STOPPED:
            libsmf.stopPlayback()
            self.zynseq.transport_stop("zynsmf")
            self.status_midi_player = False
            zynsigman.send(zynsigman.S_STATE_MAN, zynsigman.SS_MIDI_PLAYER_STATE, state=False)
        return self.status_midi_player

    def toggle_midi_playback(self, fname=None):
        if libsmf.getPlayState() == zynsmf.PLAY_STATE_STOPPED:
            return self.start_midi_playback(fname)
        else:
            return self.stop_midi_playback()

    # ---------------------------------------------------------------------------
    # Core Network Services
    # ---------------------------------------------------------------------------

    def start_vncserver(self, save_config=True):
        if not self.root_access:
            return
        # Start VNC for Zynthian-UI
        self.start_busy("start_vncserver", "starting VNC")

        if not zynconf.is_service_active("vncserver0") and not zynconf.is_service_active("virtual_zynthian"):
            try:
                logging.info("STARTING VNC-UI SERVICE")
                self.set_busy_details("starting VNC-UI service")
                check_output(["systemctl", "start", "novnc0"])
                zynthian_gui_config.vncserver_enabled = 1
            except Exception as e:
                logging.error(e)
                self.set_busy_error("ERROR STARTING VNC-UI", e)
                sleep(2.0)

        # Start VNC for Engine's native GUIs
        if not zynconf.is_service_active("vncserver1"):
            # Save state and stop engines
            if self.chain_manager.get_chain_count() > 1:
                self.save_last_state_snapshot()
                restore_state = True
            else:
                restore_state = False
            # Start VNC for Engines
            try:
                logging.info("STARTING VNC-ENGINES SERVICE")
                self.set_busy_details("starting VNC-ENGINES service")
                check_output(["systemctl", "start", "novnc1"])
                zynthian_gui_config.vncserver_enabled = 1
            except Exception as e:
                logging.error(e)
                self.set_busy_error("ERROR STARTING VNC-ENGINES", e)
                sleep(2.0)
            # Restore state
            if restore_state:
                self.load_last_state_snapshot()

        # Update Config
        if save_config:
            zynconf.save_config({
                "ZYNTHIAN_VNCSERVER_ENABLED": str(zynthian_gui_config.vncserver_enabled)
            })

        self.end_busy("start_vncserver")

    def stop_vncserver(self, save_config=True):
        if not self.root_access:
            return
        self.start_busy("stop_vncserver", "stopping VNC")

        # Stop VNC for Zynthian-UI
        if zynconf.is_service_active("vncserver0"):
            try:
                logging.info("STOPPING VNC-UI SERVICE")
                self.set_busy_details("stopping VNC-UI service")
                check_output(["systemctl", "stop", "vncserver0"])
                zynthian_gui_config.vncserver_enabled = 0
            except Exception as e:
                logging.error(e)
                self.set_busy_error("ERROR STOPPING VNC-UI", e)
                sleep(2.0)

        # Start VNC for Engine's native GUIs
        if zynconf.is_service_active("vncserver1"):
            # Save state and stop engines
            if len(self.chain_manager.processors) > 0:
                self.save_last_state_snapshot()
                restore_state = True
            else:
                restore_state = False
            # Stop VNC for engiens
            try:
                logging.info("STOPPING VNC-ENGINES SERVICE")
                self.set_busy_details("stopping VNC-ENGINES service")
                check_output(["systemctl", "stop", "vncserver1"])
                zynthian_gui_config.vncserver_enabled = 0
            except Exception as e:
                logging.error(e)
                self.set_busy_error("ERROR STOPPING VNC-ENGINES", e)
                sleep(2.0)
            # Restore state
            if restore_state:
                self.load_last_state_snapshot()

        # Update Config
        if save_config:
            zynconf.save_config({
                "ZYNTHIAN_VNCSERVER_ENABLED": str(zynthian_gui_config.vncserver_enabled)
            })

        self.end_busy("stop_vncserver")

    # Start/Stop VNC Server depending on configuration
    def default_vncserver(self):
        if zynthian_gui_config.vncserver_enabled:
            self.start_vncserver(False)
        else:
            self.stop_vncserver(False)

    # ---------------------------------------------------------------------------
    # MIDI Network Services
    # ---------------------------------------------------------------------------

    # Start/Stop NetUMP-MIDI-2.0 depending on configuration
    def default_netump(self):
        if zynthian_gui_config.midi_netump_enabled:
            self.start_netump(False)
        else:
            self.stop_netump(False)

    def start_netump(self, save_config=True, wait=0):
        service = "jacknetumpd"
        if zynconf.is_service_active(service):
            zynthian_gui_config.midi_netump_enabled = 1
            return
        if not self.root_access:
            return
        self.start_busy("start_netump", "starting NetUMP MIDI 2.0")
        logging.info("STARTING Network MIDI 2.0")
        try:
            check_output(["systemctl", "start", service])
            zynthian_gui_config.midi_netump_enabled = 1
            # Update MIDI profile
            if save_config:
                zynconf.update_midi_profile({
                    "ZYNTHIAN_MIDI_NETUMP_ENABLED": str(zynthian_gui_config.midi_netump_enabled)
                })
            # Call autoconnect after a little time
            sleep(wait)
            zynautoconnect.request_midi_connect(True)
        except Exception as e:
            logging.error(e)
            self.set_busy_error("ERROR STARTING Network MIDI 2.0", e)
            sleep(2.0)

        self.end_busy("start_netump")

    def stop_netump(self, save_config=True, wait=0):
        service = "jacknetumpd"
        if not zynconf.is_service_active(service):
            zynthian_gui_config.midi_netump_enabled = 0
            return
        if not self.root_access:
            return
        self.start_busy("stop_netump", "stopping Network MIDI 2.0")
        logging.info("STOPPING Network MIDI 2.0")
        try:
            check_output(["systemctl", "stop", service])
            zynthian_gui_config.midi_netump_enabled = 0
            # Update MIDI profile
            if save_config:
                zynconf.update_midi_profile({
                    "ZYNTHIAN_MIDI_NETUMP_ENABLED": str(zynthian_gui_config.midi_netump_enabled)
                })
            sleep(wait)

        except Exception as e:
            logging.error(e)
            self.set_busy_error("ERROR STOPPING Network MIDI 2.0", e)
            sleep(2.0)

        self.end_busy("stop_netump")

    # Start/Stop RTP-MIDI depending on configuration
    def default_rtpmidi(self):
        if zynthian_gui_config.midi_rtpmidi_enabled:
            self.start_rtpmidi(False)
        else:
            self.stop_rtpmidi(False)

    def start_rtpmidi(self, save_config=True, wait=0):
        service = "jackrtpmidid"
        if zynconf.is_service_active(service):
            zynthian_gui_config.midi_rtpmidi_enabled = 1
            return
        if not self.root_access:
            return
        self.start_busy("start_rtpmidi", "starting RTP-MIDI")
        logging.info("STARTING RTP-MIDI")
        try:
            check_output(["systemctl", "start", service])
            zynthian_gui_config.midi_rtpmidi_enabled = 1
            # Update MIDI profile
            if save_config:
                zynconf.update_midi_profile({
                    "ZYNTHIAN_MIDI_RTPMIDI_ENABLED": str(zynthian_gui_config.midi_rtpmidi_enabled)
                })
            # Call autoconnect after a little time
            sleep(wait)
            zynautoconnect.request_midi_connect(True)
        except Exception as e:
            logging.error(e)
            self.set_busy_error("ERROR STARTING RTP-MIDI", e)
            sleep(2.0)

        self.end_busy("start_rtpmidi")

    def stop_rtpmidi(self, save_config=True, wait=0):
        service = "jackrtpmidid"
        if not zynconf.is_service_active(service):
            zynthian_gui_config.midi_rtpmidi_enabled = 0
            return
        if not self.root_access:
            return
        self.start_busy("stop_rtpmidi", "stopping RTP-MIDI")
        logging.info("STOPPING RTP-MIDI")
        try:
            check_output(["systemctl", "stop", service])
            zynthian_gui_config.midi_rtpmidi_enabled = 0
            # Update MIDI profile
            if save_config:
                zynconf.update_midi_profile({
                    "ZYNTHIAN_MIDI_RTPMIDI_ENABLED": str(zynthian_gui_config.midi_rtpmidi_enabled)
                })
            sleep(wait)

        except Exception as e:
            logging.error(e)
            self.set_busy_error("ERROR STOPPING RTP-MIDI", e)
            sleep(2.0)

        self.end_busy("stop_rtpmidi")

    def start_qmidinet(self, save_config=True, wait=0):
        service = "qmidinet"
        if zynconf.is_service_active(service):
            zynthian_gui_config.midi_network_enabled = 1
            return
        if not self.root_access:
            return
        self.start_busy("start_qmidinet", "starting QMidiNet")
        logging.info("STARTING QMidiNet")
        try:
            check_output(["systemctl", "start", service])
            zynthian_gui_config.midi_network_enabled = 1
            # Update MIDI profile
            if save_config:
                zynconf.update_midi_profile({
                    "ZYNTHIAN_MIDI_NETWORK_ENABLED": str(zynthian_gui_config.midi_network_enabled)
                })
            # Call autoconnect after a little time
            sleep(wait)
            zynautoconnect.request_midi_connect(True)
        except Exception as e:
            logging.error(e)
            self.set_busy_error("ERROR STARTING QMidiNet", e)
            sleep(2.0)

        self.end_busy("start_qmidinet")

    def stop_qmidinet(self, save_config=True, wait=0):
        service = "qmidinet"
        if not zynconf.is_service_active(service):
            zynthian_gui_config.midi_network_enabled = 0
            return
        if not self.root_access:
            return
        self.start_busy("stop_qmidinet", "stopping QMidiNet")
        logging.info("STOPPING QMidiNet")
        try:
            check_output(["systemctl", "stop", service])
            zynthian_gui_config.midi_network_enabled = 0
            # Update MIDI profile
            if save_config:
                zynconf.update_midi_profile({
                    "ZYNTHIAN_MIDI_NETWORK_ENABLED": str(zynthian_gui_config.midi_network_enabled)
                })
            sleep(wait)
        except Exception as e:
            logging.error(e)
            self.set_busy_error("ERROR STOPPING QMidiNet", e)
            sleep(2.0)

        self.end_busy("stop_qmidinet")

    # Start/Stop QMidiNet depending on configuration
    def default_qmidinet(self):
        if zynthian_gui_config.midi_network_enabled:
            self.start_qmidinet(False)
        else:
            self.stop_qmidinet(False)

    def start_touchosc2midi(self, save_config=True, wait=0):
        service = "touchosc2midi"
        if zynconf.is_service_active(service):
            zynthian_gui_config.midi_touchosc_enabled = 1
            return
        if not self.root_access:
            return
        self.start_busy("start_touchosc2midi", "starting Touch-OSC")
        logging.info("STARTING touchosc2midi")
        try:
            check_output(["systemctl", "start", service])
            zynthian_gui_config.midi_touchosc_enabled = 1
            # Update MIDI profile
            if save_config:
                zynconf.update_midi_profile({
                    "ZYNTHIAN_MIDI_TOUCHOSC_ENABLED": str(zynthian_gui_config.midi_touchosc_enabled)
                })
            # Call autoconnect after a little time
            zynautoconnect.request_midi_connect(True)
            sleep(wait)
        except Exception as e:
            logging.error(e)
            self.set_busy_error("ERROR STARTING Touch-OSC", e)
            sleep(2.0)

        self.end_busy("start_touchosc2midi")

    def stop_touchosc2midi(self, save_config=True, wait=0):
        service = "touchosc2midi"
        if not zynconf.is_service_active(service):
            zynthian_gui_config.midi_touchosc_enabled = 0
            return
        if not self.root_access:
            return
        self.start_busy("stop_touchosc2midi", "stopping Touch-OSC")
        logging.info("STOPPING touchosc2midi")
        try:
            check_output(["systemctl", "stop", service])
            zynthian_gui_config.midi_touchosc_enabled = 0
            # Update MIDI profile
            if save_config:
                zynconf.update_midi_profile({
                    "ZYNTHIAN_MIDI_TOUCHOSC_ENABLED": str(zynthian_gui_config.midi_touchosc_enabled)
                })
            sleep(wait)
        except Exception as e:
            logging.error(e)
            self.set_busy_error("ERROR STOPPING Touch-OSC", e)
            sleep(2.0)

        self.end_busy("stop_touchosc2midi")

    # Start/Stop TouchOSC depending on configuration
    def default_touchosc(self):
        if zynthian_gui_config.midi_touchosc_enabled:
            self.start_touchosc2midi(False)
        else:
            self.stop_touchosc2midi(False)

    # Unblock all soft-blocked bluetooth controllers
    def unblock_bluetooth_controllers(self):
        self.start_busy("Unblock Bluetooth Controllers")
        for row in check_output(["rfkill", "-n"], encoding="utf-8").split("\n"):
            parts = row.split()  # ID, type, device, soft blocked, hard blocked
            if len(parts) == 5 and parts[1].strip() == "bluetooth" and parts[3].strip() == "blocked":
                logging.debug(f"Unblocking {parts[0].strip()}")
                check_output(["rfkill", "unblock", parts[0].strip()])
        self.end_busy("Unblock Bluetooth Controllers")

    def select_bluetooth_controller(self, controller):
        if controller.count(":") != 5:
            logging.error(f"Bad controller address ({controller})!")
            return
        self.unblock_bluetooth_controllers()
        proc = Popen('bluetoothctl', stdin=PIPE, stdout=PIPE, stderr=PIPE, encoding='utf-8')
        for addr in check_output(["bluetoothctl", "list"], timeout=1, encoding="utf-8").split():
            if addr.count(":") == 5:
                proc.stdin.write(f"select {addr}\n")
                if controller == addr:
                    proc.stdin.write(f"power on\n")
                else:
                    proc.stdin.write(f"power off\n")
                proc.stdin.flush()
        proc.stdin.write(f"exit\n")
        proc.stdin.flush()
        zynthian_gui_config.ble_controller = controller
        zynconf.update_midi_profile({
            "ZYNTHIAN_MIDI_BLE_CONTROLLER": zynthian_gui_config.ble_controller
        })

    def start_bluetooth(self, save_config=True, wait=0):
        service = "bluetooth"
        if zynconf.is_service_active(service):
            zynthian_gui_config.bluetooth_enabled = 1
            self.select_bluetooth_controller(zynthian_gui_config.ble_controller)
            return
        if not self.root_access:
            return
        self.start_busy("start_bluetooth", "starting Bluetooth")
        logging.info("STARTING Bluetooth")
        try:
            check_output(["systemctl", "start", service], timeout=2)
            sleep(wait)
            zynthian_gui_config.bluetooth_enabled = 1
            self.select_bluetooth_controller(zynthian_gui_config.ble_controller)
            # Update MIDI profile
            if save_config:
                zynconf.update_midi_profile({
                    "ZYNTHIAN_MIDI_BLE_ENABLED": str(zynthian_gui_config.bluetooth_enabled)
                })
            # Call autoconnect after a little time
            zynautoconnect.request_midi_connect(True)
        except Exception as e:
            logging.error(e)
            self.set_busy_error("ERROR STARTING Bluetooth", e)
            sleep(2.0)

        self.end_busy("start_bluetooth")

    def stop_bluetooth(self, save_config=True, wait=0):
        service = "bluetooth"
        if not zynconf.is_service_active(service):
            zynthian_gui_config.bluetooth_enabled = 0
            return
        if not self.root_access:
            return
        self.start_busy("stop_bluetooth", "stopping Bluetooth")
        logging.info("STOPPING bluetooth")
        try:
            check_output(["systemctl", "stop", service], timeout=1)
            sleep(wait)
            zynthian_gui_config.bluetooth_enabled = 0
            # Update MIDI profile
            if save_config:
                zynconf.update_midi_profile({
                    "ZYNTHIAN_MIDI_BLE_ENABLED": str(zynthian_gui_config.bluetooth_enabled)
                })
        except Exception as e:
            logging.error(e)
            self.set_busy_error("ERROR STOPPING Bluetooth", e)
            sleep(2.0)

        self.end_busy("stop_bluetooth")

    # Start/Stop Bluetooth depending on configuration
    def default_bluetooth(self):
        if zynthian_gui_config.bluetooth_enabled:
            self.start_bluetooth(False)
        else:
            self.stop_bluetooth(False)

    def is_audio2midi_running(self):
        """Check if the audio to MIDI converter (global processor) is running"""
        try:
            return self.audio2midi_processor.engine.is_running()
        except:
            return False

    def start_audio2midi(self):
        """Start the audio to MIDI converter (JACK client). It always runs (its ports can be routed) but only
        analyses the outputs routed to a chain that have a connected audio input, so it costs nothing until used."""

        if self.is_audio2midi_running():
            return
        logging.info("STARTING audio to MIDI converter")
        try:
            if not self.audio2midi_processor.engine.start_converter():
                raise Exception("Can't start JACK client")
        except Exception as e:
            logging.error(f"Can't start audio to MIDI converter => {e}")
            return
        zynautoconnect.request_midi_connect(True)
        zynautoconnect.request_audio_connect(True)

    def update_audio2midi_outputs(self):
        """Activate the audio to MIDI converter outputs routed to a chain, deactivate the others (cost no CPU)"""

        try:
            engine = self.audio2midi_processor.engine
            zmops = [chain.zmop_index for chain in self.chain_manager.chains.values() if chain.zmop_index is not None]
            for output, zmip in enumerate(zynautoconnect.get_audio2midi_zmips()):
                active = zmip is not None and any(lib_zyncore.zmop_get_route_from(zmop, zmip) for zmop in zmops)
                engine.set_output_active(output, active)
        except Exception as e:
            logging.error(f"Can't update audio to MIDI outputs => {e}")

    def set_audio2midi_input(self, channel, audio_in):
        """Set the audio input of a converter channel

        channel : Channel (0..1): converter input and output
        audio_in : Physical audio input (1..), 0 for none
        """

        audio_in = [audio_in] if audio_in else []
        if audio_in != self.audio2midi_in[channel]:
            self.audio2midi_in[channel] = audio_in
            zynautoconnect.request_audio_connect()
        self.refresh_audio2midi_ctrls()

    def refresh_audio2midi_ctrls(self):
        try:
            self.audio2midi_processor.engine.refresh_audio_in_ctrls()
        except Exception as e:
            logging.warning(f"Can't refresh audio to MIDI controllers => {e}")

    def audio2midi_default_input(self, output):
        """Connect the first audio input to the converter channel of an output if the channel has no audio input.
        Used when the user routes a converter output to a chain, so it works without more setup. Both channels on the
        same audio input share one detector (with the same detection settings).

        output : Output / channel (0..1)
        Returns : True if the input was connected
        """

        if self.audio2midi_in[output]:
            return False
        self.set_audio2midi_input(output, 1)
        return True

    def set_audio2midi_in_state(self, uid, state):
        """Restore the audio inputs of the converter input feeding an output from its MIDI capture state

        uid : UID of the output's port
        state : MIDI capture state of the port. No "audio_in": not connected.
        """

        audio_in = state.get("audio_in", [])
        index = AUDIO2MIDI_UIDS.index(uid)
        if audio_in != self.audio2midi_in[index]:
            self.audio2midi_in[index] = list(audio_in)
            zynautoconnect.request_audio_connect()
            self.refresh_audio2midi_ctrls()

    def forget_audio2midi_port(self, zmip, uid):
        """A converter output's port has gone (converter stopped, e.g. JACK restart): remember its routing and route
        its zmip to all chains, the default for the device that takes it next

        zmip : MIDI input device index of the port
        uid : Port UID
        """

        self.audio2midi_routes[uid] = [zmop for zmop in range(16) if lib_zyncore.zmop_get_route_from(zmop, zmip)]
        for zmop in range(16):
            lib_zyncore.zmop_set_route_from(zmop, zmip, 1)

    def restore_audio2midi_port(self, zmip, uid, restored=False):
        """A converter output's port has appeared: restore its routing, or route it to no chain (by default the
        outputs aren't analysed: they cost CPU only once routed)

        zmip : MIDI input device index of the port
        uid : Port UID
        restored : True if its state (and routing) has been restored from the ZS3
        """

        routes = self.audio2midi_routes.pop(uid, None)
        if routes is None and restored:
            return
        for zmop in range(16):
            lib_zyncore.zmop_set_route_from(zmop, zmip, routes is not None and zmop in routes)

    # ---------------------------------------------------------------------------
    # Zynthian Config Info
    # ---------------------------------------------------------------------------

    def get_zynthian_config(self, varname):
        return getattr(zynthian_gui_config, varname, None)

    def allow_rbpi_headphones(self):
        try:
            return self.alsa_mixer_processor.engine.allow_rbpi_headphones()
        except:
            return False

    def check_for_updates(self):
        if self.checking_for_updates:
            return
        self.checking_for_updates = True

        def update_thread():
            logging.debug("************ CHECKING FOR UPDATES ... ************")
            try:
                repos = ["zynthian-ui", "zynthian-sys", "zynthian-webconf", "zynthian-data", "zyncoder"]
                # If attached to last stable => Detect if new tag relase available
                if os.environ.get('ZYNTHIAN_STABLE_TAG', "") == "last":
                    stable_branch = os.environ.get('ZYNTHIAN_STABLE_BRANCH', "oram")
                    for repo in repos:
                        path = f"/zynthian/{repo}"
                        branch = get_repo_branch(path)
                        # Get last tag release
                        check_output(["git", "-C", path, "remote", "update", "origin", "--prune"],
                                     encoding="utf-8", stderr=STDOUT)
                        stags = check_output(["git", "-C", path, "tag", "-l", f"{stable_branch}-*"],
                                             encoding="utf-8", stderr=STDOUT).strip().split("\n")
                        last_stag = stags[-1].strip()
                        #logging.debug(f"STABLE TAG RELEASES => {stags}")
                        if branch != last_stag:
                            #logging.info(f"For reposiroty '{repo}', current branch ({branch}) != last tag release ({last_stag})!")
                            self.update_available = True
                            break
                # else => Check for commits to pull
                else:
                    for repo in repos:
                        path = f"/{zynthian_dir}/{repo}"
                        branch = get_repo_branch(path)
                        local_hash = check_output(["git", "-C", path, "rev-parse", "HEAD"],
                                                  encoding="utf-8", stderr=STDOUT).strip()
                        remote_hash = check_output(["git", "-C", path, "ls-remote", "origin", branch],
                                                   encoding="utf-8", stderr=STDOUT).strip().split("\t")[0]
                        #logging.debug(f"*********** BRANCH {branch} => local hash {local_hash}, remote hash {remote_hash} ****************")
                        if local_hash != remote_hash:
                            self.update_available = True
                            break
            except Exception as e:
                logging.warning(e)
            self.checking_for_updates = False

        def get_repo_branch(path):
            res = check_output(["git", "-C", path, "rev-parse", "--abbrev-ref", "HEAD"],
                               encoding="utf-8", stderr=STDOUT).strip()
            parts = res.split("/", 1)
            if len(parts) > 1 and parts[0] == 'heads':
                return parts[1]
            else:
                return res

        thread = Thread(target=update_thread, args=())
        thread.name = "Check update"
        thread.daemon = True  # thread dies with the program
        thread.start()

    # ---------------------------------------------------------------------------
