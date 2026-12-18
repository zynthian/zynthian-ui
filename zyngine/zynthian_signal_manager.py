# ****************************************************************************
# ZYNTHIAN PROJECT: Zynthian Signal Manager (zynthian_signal_manager)
#
# zynthian signal manager
#
# Copyright (C) 2015-2026 Fernando Moyano <jofemodo@zynthian.org>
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

import logging
import traceback
from queue import SimpleQueue
from threading import Thread, Lock

# ----------------------------------------------------------------------------
# Zynthian Signal Manager Class
# ----------------------------------------------------------------------------


class zynthian_signal_manager:

    #-------------------------------------------------------------------------
    # Signal id
    #-------------------------------------------------------------------------

    S_ALL = 0  # Clients registering for this signal, will receive all signals
    S_STATE_MAN = 1
    S_CHAIN_MAN = 2
    S_CHAIN = 3
    S_AUDIO_RECORDER = 4
    S_AUDIO_PLAYER = 5
    S_SMF_RECORDER = 6
    S_ALSA_MIXER = 7
    S_MIXER = 8
    S_STEPSEQ = 9
    S_CUIA = 10
    S_GUI = 11
    S_MIDI = 12
    S_TRANSPORT = 13
    S_PROCESSOR = 14
    S_WSLEDS = 15
    S_PLUGIN_HOSTD = 16

    #-------------------------------------------------------------------------
    # Signal sub-id (owned by each corresponding class)
    #-------------------------------------------------------------------------

    # Processors
    SS_PROCESSOR_CTRL_SCREENS = 0
    SS_PROCESSOR_BYPASS = 1

    # State manager
    SS_LOAD_SNAPSHOT = 1
    SS_MIDI_PLAYER_STATE = 2
    SS_MIDI_RECORDER_STATE = 3
    SS_LOAD_ZS3 = 4
    SS_SAVE_ZS3 = 5
    SS_ALL_NOTES_OFF = 6
    SS_BUSY = 7

    # zyngui
    SS_GUI_SHOW_SCREEN = 0
    SS_GUI_SHOW_SIDEBAR = 1
    SS_GUI_CONTROL_MODE = 2
    SS_GUI_SHOW_FILE_SELECTOR = 3
    SS_GUI_TOGGLE_ALT_MODE = 4
    SS_GUI_SHOW_MESSAGE = 5
    SS_GUI_LAUNCHER_MODE = 6
    SS_GUI_VIEW_POS = 7
    SS_GUI_VIEW_SELECT = 8  # Selected item of a view (or view part) changed => view
    SS_GUI_VIEW_LIST = 9  # Item list of a view (or view part) changed => view
    SS_GUI_VIEW_STATE = 10  # Layout or other content of a view changed => view

    # MIDI events
    SS_MIDI_ALL = 0
    SS_MIDI_CC = 1
    SS_MIDI_PC = 2
    SS_MIDI_NOTE_ON = 3
    SS_MIDI_NOTE_OFF = 4
    SS_MIDI_SYSEX = 5

    # Chain manager
    SS_SET_ACTIVE_CHAIN = 1
    SS_MOVE_CHAIN = 2
    SS_ADD_CHAIN = 3
    SS_REMOVE_CHAIN = 4
    SS_REMOVE_ALL_CHAINS = 5
    SS_RENAME_CHAIN = 6
    SS_ADD_PROCESSOR = 7
    SS_REMOVE_PROCESSOR = 8
    SS_SET_MIDI_CHAN = 9

    # Sequencer
    SS_SEQ_PLAY_STATE = 1
    SS_SEQ_STATE = 2 # Change in overal state (model)
    SS_SEQ_PROGRESS = 3
    SS_SEQ_SELECT_PHRASE = 4
    SS_SEQ_TEMPO = 5
    SS_SEQ_TIMESIG = 6
    SS_SEQ_METRO = 7
    SS_SEQ_BEAT = 8

    # Mixer
    SS_ZYNMIXER_SET_VALUE = 1

    # Audio player
    SS_AUDIO_PLAYER_STATE = 1

    # Audio recorder
    SS_AUDIO_RECORDER_STATE = 1
    SS_AUDIO_RECORDER_ARM = 2

    # RGB LEDs
    SS_WSLEDS_UPDATE = 0

    # plugin-hostd: where it runs the chains' plugins changed (a worker died or came back, an instance was quarantined)
    SS_PLUGIN_HOSTD_PLACEMENT = 0

    last_signal = 16
    last_subsignal = 10

    def __init__(self):
        """ Create an instance of a signal manager

        Manages signaling. Clients register callbacks that are triggered when a given signal is received.
        """

        self.exit_flag = False

        # List of lists of registered callback functions.
        # Indexes ar signal & subsignal numbers
        self.signal_register = None
        self.reset_register()

        self.queue = SimpleQueue()
        # Serializes register/unregister. They replace the callback lists instead of changing them
        # (copy on write), so process_signal() needs no lock or copy while iterating them.
        self.register_lock = Lock()
        self.queue_thread = None
        self.start_queue_thread()

    def stop(self):
        self.exit_flag = True

    # ----------------------------------------------------------------------------
    # Signal register handling
    # ----------------------------------------------------------------------------

    def reset_register(self):
        # self.signal_register = [[[]] * self.last_subsignal] * self.last_signal
        self.signal_register = []
        for i in range(self.last_signal + 1):
            self.signal_register.append([])
            for j in range(self.last_subsignal + 1):
                self.signal_register[i].append([])

    def register(self, signal, subsignal, callback, queued=False):
        if 0 <= signal <= self.last_signal and 0 <= subsignal <= self.last_subsignal:
            # logging.debug(f"Registering callback '{callback.__name__}()' for signal({signal},{subsignal})")
            with self.register_lock:
                rlist = list(self.signal_register[signal][subsignal])
                for k, rdata in enumerate(rlist):
                    if rdata[0] == callback:
                        rlist[k] = (callback, queued)
                        break
                else:
                    rlist.append((callback, queued))
                self.signal_register[signal][subsignal] = rlist

    def register_queued(self, signal, subsignal, callback):
        self.register(signal, subsignal, callback, True)

    def unregister(self, signal, subsignal, callback):
        if 0 <= signal <= self.last_signal and 0 <= subsignal <= self.last_subsignal:
            # logging.debug(f"Unregistering callback '{callback.__name__}()' from signal({signal},{subsignal})")
            with self.register_lock:
                rlist = self.signal_register[signal][subsignal]
                self.signal_register[signal][subsignal] = [rdata for rdata in rlist if rdata[0] != callback]

    def unregister_all(self, callback):
        n = 0
        with self.register_lock:
            for i in range(self.last_signal):
                for j in range(self.last_subsignal):
                    rlist = self.signal_register[i][j]
                    new_rlist = [rdata for rdata in rlist if rdata[0] != callback]
                    if len(new_rlist) != len(rlist):
                        self.signal_register[i][j] = new_rlist
                        n += len(rlist) - len(new_rlist)
        if n == 0:
            logging.warning(f"Callback not registered")

    def process_signal(self, force_queued, signal, subsignal, **kwargs):
        if 0 <= signal <= self.last_signal and 0 <= subsignal <= self.last_subsignal:
            # logging.debug(f"Signal({signal},{subsignal}): {kwargs}")
            for rdata in self.signal_register[signal][subsignal]:
                if force_queued == 1 or rdata[1]:
                    self.queue.put_nowait((signal, subsignal, rdata[0], kwargs))
                else:
                    try:
                        #logging.debug(f"  => calling {rdata[0].__name__}(...)")
                        rdata[0](**kwargs)
                    except Exception as e:
                        logging.exception(f"Callback '{rdata[0].__name__}(...)' for signal({signal},{subsignal}): {e}")

    def send(self, signal, subsignal, **kwargs):
        """ Send direct call signal
        """
        self.process_signal(False, signal, subsignal, **kwargs)

    def send_queued(self, signal, subsignal, **kwargs):
        """ Send queued signal
        """
        self.process_signal(True, signal, subsignal, **kwargs)

    # ----------------------------------------------------------------------------
    # Queued signal handling
    # ----------------------------------------------------------------------------

    def start_queue_thread(self):
        self.queue_thread = Thread(target=self.queue_thread_task, args=())
        self.queue_thread.name = "SIGNAL_QUEUE"
        self.queue_thread.daemon = True  # thread dies with the program
        self.queue_thread.start()

    def queue_thread_task(self):
        while not self.exit_flag:
            try:
                data = self.queue.get(True, 1)
            except:
                continue
            try:
                # logging.debug(f"  => calling {data[2].__name__}(...)")
                data[2](**data[3])
            except Exception as e:
                logging.exception(f"Queued callback '{data[2].__name__}(...)' for signal({data[0]},{data[1]}): {e}")

# ---------------------------------------------------------------------------


global zynsigman
zynsigman = zynthian_signal_manager()  # Instance signal manager

# ---------------------------------------------------------------------------
