# ******************************************************************************
# ZYNTHIAN PROJECT: Zynthian GUI
#
# Main Class for Zynthian GUI
#
# Copyright (C) 2015-2026 Fernando Moyano <jofemodo@zynthian.org>
#
# ******************************************************************************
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
# ******************************************************************************

import os
import sys
import json
import ffmpeg
import logging
import traceback
import threading
import subprocess
import pyliblo3 as liblo
from time import sleep
from queue import Empty, SimpleQueue
from pathlib import Path
from time import monotonic
from datetime import datetime
from threading import Thread, Lock, Event
from websocket_server import WebsocketServer

# Zynthian specific modules
import zynconf
import zynautoconnect

from zyncoder.zyncore import lib_zyncore
from zynlibs.zynseq import *

from zyngine.zynthian_signal_manager import zynsigman
from zyngine.zynthian_state_manager import zynthian_state_manager

from zyngui import zynthian_gui_config
from zyngui import zynthian_gui_keybinding
from zyngine import zynthian_mainloop_lock
from zyngui.multitouch import MultiTouch

from zyngui.zynthian_gui_none import zynthian_gui_none
from zyngui.zynthian_gui_info import zynthian_gui_info
from zyngui.zynthian_gui_help import zynthian_gui_help
from zyngui.zynthian_gui_splash import zynthian_gui_splash
from zyngui.zynthian_gui_update_progress import zynthian_gui_update_progress, update_running
from zyngui.zynthian_gui_loading import zynthian_gui_loading
from zyngui.zynthian_gui_option import zynthian_gui_option
from zyngui.zynthian_gui_confirm import zynthian_gui_confirm
from zyngui.zynthian_gui_file_selector import zynthian_gui_file_selector
from zyngui.zynthian_gui_keyboard import zynthian_gui_keyboard, OSK_QWERTY, OSK_NUMPAD

from zyngui.zynthian_gui_engine import zynthian_gui_engine
from zyngui.zynthian_gui_add_chain import zynthian_gui_add_chain
from zyngui.zynthian_gui_chain_control import zynthian_gui_chain_control
from zyngui.zynthian_gui_chain_options import zynthian_gui_chain_options
from zyngui.zynthian_gui_chain_manager import zynthian_gui_chain_manager
from zyngui.zynthian_gui_processor_options import zynthian_gui_processor_options

from zyngui.zynthian_gui_bank import zynthian_gui_bank
from zyngui.zynthian_gui_preset import zynthian_gui_preset
from zyngui.zynthian_gui_control import zynthian_gui_control
from zyngui.zynthian_gui_control_xy import zynthian_gui_control_xy

from zyngui.zynthian_gui_midi_config import zynthian_gui_midi_config
from zyngui.zynthian_gui_midi_chan import zynthian_gui_midi_chan
from zyngui.zynthian_gui_midi_cc import zynthian_gui_midi_cc
from zyngui.zynthian_gui_midi_cc_range import zynthian_gui_midi_cc_range
from zyngui.zynthian_gui_midi_cc_single import zynthian_gui_midi_cc_single
from zyngui.zynthian_gui_midi_prog import zynthian_gui_midi_prog
from zyngui.zynthian_gui_midi_key_range import zynthian_gui_midi_key_range

from zyngui.zynthian_gui_audio_in import zynthian_gui_audio_in
from zyngui.zynthian_gui_audio_out import zynthian_gui_audio_out

from zyngui.zynthian_gui_snapshot import zynthian_gui_snapshot
from zyngui.zynthian_gui_zs3 import zynthian_gui_zs3
from zyngui.zynthian_gui_zs3_options import zynthian_gui_zs3_options

from zyngui.zynthian_gui_mixer import zynthian_gui_mixer
from zyngui.zynthian_gui_main_menu import zynthian_gui_main_menu
from zyngui.zynthian_gui_selector_grid import zynthian_gui_selector_grid

#from zyngui.zynthian_gui_arranger import zynthian_gui_arranger
from zyngui.zynthian_gui_pated_notes import zynthian_gui_pated_notes
from zyngui.zynthian_gui_pated_cc import zynthian_gui_pated_cc
from zyngui.zynthian_gui_midi_recorder import zynthian_gui_midi_recorder

from zyngui.zynthian_gui_admin import zynthian_gui_admin
from zyngui.zynthian_gui_midi_profile import zynthian_gui_midi_profile
from zyngui.zynthian_gui_wifi import zynthian_gui_wifi
from zyngui.zynthian_gui_bluetooth import zynthian_gui_bluetooth
from zyngui.zynthian_gui_cv_config import zynthian_gui_cv_config
from zyngui.zynthian_gui_brightness_config import zynthian_gui_brightness_config
from zyngui.zynthian_gui_touchscreen_calibration import zynthian_gui_touchscreen_calibration
from zyngui.zynthian_gui_tts import zynthian_gui_tts, zynthian_gui_tts_screen

from zyngui.zynthian_gui_control_test import zynthian_gui_control_test

# TODO This constant should go somewhere else
ZMOP_MOD_INDEX = 16   # Dedicated zmop for MOD-UI

# -------------------------------------------------------------------------------
# Zynthian Main GUI Class
# -------------------------------------------------------------------------------

class DebugLock():
    """ Helper debug class to log mutex lock access
        Replace Lock() with DebugLock() when debugging lock issues,
        e.g. self.screen_lock = DebugLock()
    """
    def __init__(self):
        self.lock = Lock()

    def acquire(self):
        traceback.print_stack(limit=2)
        self.lock.acquire()

    def release(self):
        traceback.print_stack(limit=2)
        self.lock.release()

# OSC mixer control names (upper case) mapped to mixer controller symbol and value type
OSC_MIXER_PARAMS = {
    "VOLUME": ("level", float),
    "FADER": ("level", float),
    "LEVEL": ("level", float),
    "BALANCE": ("balance", float),
    "MUTE": ("mute", int),
    "SOLO": ("solo", int),
    "MONO": ("mono", int)
}


class zynthian_websocket_server(WebsocketServer):
    """Websocket server that doesn't print a traceback for connections failing the handshake.

    Port probes (e.g. webconf checking if the UI websocket is up) and scanners connect and close without
    sending a request, and websocket_server fails with an AssertionError or a socket error.
    """

    def handle_error(self, request, client_address):
        err = sys.exc_info()[1]
        if isinstance(err, (AssertionError, OSError)):
            logging.debug(f"Websocket connection from {client_address} failed => {type(err).__name__}: {err}")
        else:
            logging.error(f"Websocket connection from {client_address} failed => {type(err).__name__}: {err}", exc_info=True)


class zynthian_gui:

    # Screen Modes
    SCREEN_HMODE_NONE = 0
    SCREEN_HMODE_ADD = 1
    SCREEN_HMODE_REPLACE = 2
    SCREEN_HMODE_RESET = 3

    def __init__(self):
        self.capture_dir_sdc = os.environ.get('ZYNTHIAN_MY_DATA_DIR', "/zynthian/zynthian-my-data") + "/capture"
        self.ex_data_dir = os.environ.get('ZYNTHIAN_EX_DATA_DIR', "/media/root")

        self.ignore_next_touch_release = False

        self.screens = {}
        self.screen_history = []
        self.current_screen = None
        self.screen_timer_id = None
        # Waits for Tk calls from other threads: the main thread can't deadlock waiting for this lock
        # while a thread showing a screen holds it (see zynthian_mainloop_lock).
        try:
            zynthian_mainloop_lock.set_tk(zynthian_gui_config.top.tk)
        except Exception as e:
            logging.error(f"Can't register the Tk main thread => {e}")
        self.screen_lock = zynthian_mainloop_lock.MainLoopLock()  # Reentrant lock to avoid concurrence problems when showing/closing screens
        self.busy_screen_pending = False    # True while a loading screen update is queued for the main thread
        self.current_processor = None

        self.state_manager = zynthian_state_manager()
        self.chain_manager = self.state_manager.chain_manager

        self.debug_thread = None
        self.busy_thread = None
        self.startup_done = False  # Set when the start task has shown the initial screen
        self.control_thread = None
        self.status_thread = None
        self.cuia_thread = None
        self.cuia_queue = self.state_manager.cuia_queue
        self.zynread_wait_flag = False
        self.zynpot_thread = None
        self.zynpot_event = Event()
        self.zynpot_lock = Lock()
        self.zynpot_dval = zynthian_gui_config.num_zynpots * [0]
        self.zynpot_pr_state = zynthian_gui_config.num_zynpots * [0]
        self.zynswitch_autolong_disabled = False
        self.dtsw = []

        self.exit_code = 0
        self.exit_flag = False
        self.exit_wait_count = 0

        self.status_counter = 0

        self.modify_chain_status = {"midi_thru": False, "audio_thru": False}

        self.capture_log = False
        self.capture_log_ts0 = None
        self.capture_log_fname = None
        self.capture_ffmpeg_proc = None
        self.touch = 0

        # Init LEDs
        self.wsleds = None
        self.wsleds_v5touch = None
        self.init_wsleds()

        # Init multitouch driver
        #if zynthian_gui_config.check_kit_version(["V5"]) or
        if os.environ.get('DISPLAY_ROTATION', 'None') == 'Inverted':
            self.multitouch = MultiTouch(self.state_manager, invert_x_axis=True, invert_y_axis=True)
        else:
            self.multitouch = MultiTouch(self.state_manager)

        # Load keyboard binding map
        zynthian_gui_keybinding.load()

        # OSC config values
        self.osc_proto = liblo.UDP
        self.osc_server_port = zynconf.ServerPort["cuia_osc"]

        # Dictionary of {OSC clients, last heartbeat} registered for mixer feedback
        self.osc_clients = {}
        self.osc_heartbeat_timeout = 120  # Heartbeat timeout period

        # Websocket config
        self.websocket_port = zynconf.ServerPort['websocket']
        self.websocket_server = None
        self.websocket_engine_thread = None
        self.websocket_server_thread = None
        self.websocket_sender_thread = None
        self.websocket_clients = {}
        # Feedback streams clients can subscribe to: {name: function returning the current value (None if no value yet)}
        self.websocket_feedback_streams = {
            "wsled_state": lambda: self.wsleds.last_wsled_state,
            "screen_state": lambda: None,  # The full state is sent by the main thread after subscribing
            "dpm_global": lambda: None,  # Sent by the DPM sampling task after subscribing
            "dpm_state": lambda: None,
            "chain_state": lambda: self.get_chain_state(),
            "power_save": lambda: self.state_manager.power_save_mode
        }
        self.power_save_sent = False  # Last power save mode sent by "power_save" feedback
        # Feedback queued for the websocket sender thread: (stream, JSON message)
        self.websocket_queue = SimpleQueue()
        # Serialize the writes to the websocket connections, done from several threads
        self.websocket_send_lock = threading.Lock()
        # "screen_state" feedback: signals are registered only while someone is subscribed
        self.screen_state_active = False
        self.screen_state_full = 0  # Send the full state on next update: 1 => if it changed, 2 => always
        self.screen_state_parts = {}  # Views (or view parts) with changes to send => "list" or "select"
        self.screen_state_title = False  # Title changed
        self.screen_state_pending = False  # Update scheduled
        self.screen_state_traces = []  # Title (breadcrumb) traces => (StringVar, trace id)
        self.screen_state_sent = {}  # Last state sent, to send only what changes
        # DPM feedback ("dpm_global", "dpm_state"): sampled only while someone is subscribed
        self.dpm_feedback_active = False
        self.dpm_global_sent = None  # Last main bus levels sent
        self.dpm_state_sent = {}  # Last levels sent for each chain => {chain_id: [a, b, a_hold, b_hold]}
        # Chain feedback ("chain_state"): signals are registered only while someone is subscribed
        self.chain_state_active = False
        self.chain_state_pending = False  # Update queued for the sender thread
        self.chain_state_json = ""  # Last chain state sent
        # Feedback streams subscribed by each client: {client id: set of stream names}
        self.websocket_subscriptions = {}

        self.prog_change = [0] * 16 # Track last program change for each MIDI channel

        # Restore ZynVoice TTS
        if zynthian_gui_config.tts_enabled:
            self.tts = zynthian_gui_tts(self.state_manager)
        else:
            self.tts = None

    # ---------------------------------------------------------------------------
    # Capture Log
    # ---------------------------------------------------------------------------

    def start_capture_log(self, title="ui_session"):
        now = datetime.now()
        self.capture_log_ts0 = now
        self.capture_log_fname = f"{title}-{now.strftime('%Y%m%d%H%M%S')}"
        if title == "ui_session":
            title = self.capture_log_fname
        self.capture_log = True
        self.start_capture_ffmpeg()
        if self.wsleds:
            self.wsleds.reset_last_state()
        self.write_capture_log(f"LAYOUT: {zynthian_gui_config.wiring_layout}")
        self.write_capture_log(f"RESOLUTION: {zynthian_gui_config.display_width},{zynthian_gui_config.display_height}")
        self.write_capture_log(f"TITLE: {title}")
        zynautoconnect.audio_connect_ffmpeg(timeout=2.0)

    def start_capture_ffmpeg(self):
        fbdev = os.environ.get("FRAMEBUFFER", "/dev/fb0")
        fpath = "{}/{}.mp4".format(self.capture_dir_sdc, self.capture_log_fname)
        #fpath = "rtp://localhost:1234"
        self.capture_ffmpeg_proc = ffmpeg.output(
            ffmpeg.input(":0", r=20, f="x11grab"),
            # ffmpeg.input(fbdev, r=20, f="fbdev"),
            # ffmpeg.input("sine=frequency=500", f="lavfi"),
            ffmpeg.input("ffmpeg", f="jack"),
            fpath,
            # vcodec="h264_v4l2m2m", acodec="aac") \
            #rtsp_transport="tcp",
            vcodec="libx264", pix_fmt="yuv420p", acodec="aac", preset="ultrafast", tune="zerolatency", movflags="faststart") \
            .global_args('-nostdin', '-hide_banner', '-nostats') \
            .run_async(quiet=True, overwrite_output=True)

    def stop_capture_ffmpeg(self):
        if self.capture_ffmpeg_proc:
            self.capture_ffmpeg_proc.terminate()
        self.capture_ffmpeg_proc = None

    def stop_capture_log(self):
        self.stop_capture_ffmpeg()
        self.capture_log = False
        self.capture_log_fname = None
        self.capture_log_ts0 = None

    def write_capture_log(self, message):
        if self.capture_log_fname:
            try:
                rts = str(datetime.now() - self.capture_log_ts0)
                fh = open("{}/{}.log".format(self.capture_dir_sdc, self.capture_log_fname), 'a')
                fh.write("{} {}\n".format(rts, message))
                fh.close()
            except Exception as e:
                logging.error("Can't write to capture log: {}".format(e))

    # ---------------------------------------------------------------------------
    # WSLeds Init
    # ---------------------------------------------------------------------------

    def init_wsleds(self):
        # Initialize physical LED controller as master LED controller
        # The wsleds modules are imported here, only for the detected hardware, because they import
        # board and neopixel_spi (CircuitPython), which are only usable on the supported boards.
        if zynthian_gui_config.check_wiring_layout(["V5"]):
            from zyngui.zynthian_wsleds_v5 import zynthian_wsleds_v5
            self.wsleds = zynthian_wsleds_v5(self)
            self.wsleds.start()
        elif zynthian_gui_config.check_wiring_layout(["Z2"]):
            from zyngui.zynthian_wsleds_z2 import zynthian_wsleds_z2
            self.wsleds = zynthian_wsleds_z2(self)
            self.wsleds.start()
        else:
            self.wsleds = None

        # Initialize virtual touch keyboard LED controller
        if zynthian_gui_config.touch_keypad:
            # Imported here for the same reason as above
            from zyngui.zynthian_wsleds_v5touch import zynthian_wsleds_v5touch
            wsleds_v5touch = zynthian_wsleds_v5touch(self)
            if self.wsleds:
                wsleds_v5touch.disable_wsled_state()
                wsleds_v5touch.start()
                self.wsleds_v5touch = wsleds_v5touch
            else:
                wsleds_v5touch.start()
                self.wsleds = wsleds_v5touch
                self.wsleds_v5touch = None

    # ---------------------------------------------------------------------------
    # Wiring Layout Init & Config
    # ---------------------------------------------------------------------------

    # Initialize custom switches, analog I/O, TOF sensors, etc.
    @staticmethod
    def wiring_midi_setup(current_chan=None):
        #logging.info("CUSTOM I/O SETUP...")

        # Configure Custom Switches
        for i, event in enumerate(zynthian_gui_config.custom_switch_midi_events):
            # logging.debug(f"\tSWITCH MIDI EVENT {i} => {event}")
            if event is not None:
                swi = 4 + i
                if event['type'] >= 0xF8:
                    lib_zyncore.setup_zynswitch_midi(swi, event['type'], 0, 0, 0)
                    logging.info(f"MIDI ZYNSWITCH {swi}: SYS-RT {event['type']}")
                else:
                    if event['chan'] is not None:
                        midi_chan = event['chan']
                    else:
                        midi_chan = current_chan

                    if midi_chan is not None:
                        lib_zyncore.setup_zynswitch_midi(swi, event['type'], midi_chan, event['num'], event['val'])
                        logging.info(f"MIDI ZYNSWITCH {swi}: {event['type']} CH#{midi_chan}, {event['num']}, {event['val']}")
                    else:
                        lib_zyncore.setup_zynswitch_midi(swi, 0, 0, 0, 0)
                        logging.info(f"MIDI ZYNSWITCH {swi}: DISABLED!")

        # Configure Zynaptik Analog Inputs (CV-IN)
        for i, event in enumerate(zynthian_gui_config.zynaptik_ad_midi_events):
            # logging.debug(f"\tCV-IN MIDI EVENT {i} => {event}")
            if event is not None:
                if event['chan'] is not None:
                    midi_chan = event['chan']
                else:
                    midi_chan = current_chan

                if midi_chan is not None:
                    lib_zyncore.setup_zynaptik_cvin(i, event['type'], midi_chan, event['num'])
                    logging.info(f"ZYNAPTIK CV-IN {i}: {event['type']} CH#{midi_chan}, {event['num']}")
                else:
                    lib_zyncore.disable_zynaptik_cvin(i)
                    logging.info(f"ZYNAPTIK CV-IN {i}: DISABLED!")

        # Configure Zynaptik Analog Outputs (CV-OUT)
        for i, event in enumerate(zynthian_gui_config.zynaptik_da_midi_events):
            # logging.debug(f"\tCV-OUT MIDI EVENT {i} => {event}")
            if event is not None:
                if event['chan'] is not None:
                    midi_chan = event['chan']
                else:
                    midi_chan = current_chan

                if midi_chan is not None:
                    lib_zyncore.setup_zynaptik_cvout(i, event['type'], midi_chan, event['num'])
                    logging.info(f"ZYNAPTIK CV-OUT {i}: {event['type']} CH#{midi_chan}, {event['num']}")
                else:
                    lib_zyncore.disable_zynaptik_cvout(i)
                    logging.info(f"ZYNAPTIK CV-OUT {i}: DISABLED!")

        # Configure Zyntof Inputs (Distance Sensor)
        for i, event in enumerate(zynthian_gui_config.zyntof_midi_events):
            if event is not None:
                if event['chan'] is not None:
                    midi_chan = event['chan']
                else:
                    midi_chan = current_chan

                if midi_chan is not None:
                    lib_zyncore.setup_zyntof(i, event['type'], midi_chan, event['num'])
                    logging.info(f"ZYNTOF {i}: {event['type']} CH#{midi_chan}, {event['num']}")
                else:
                    lib_zyncore.disable_zyntof(i)
                    logging.info(f"ZYNTOF {i}: DISABLED!")

    def reload_wiring_layout(self):
        try:
            zynconf.load_config()
            zynthian_gui_config.config_custom_switches()
            zynthian_gui_config.config_zynaptik()
            zynthian_gui_config.config_zyntof()
            self.zynswitches_midi_setup()
        except Exception as e:
            logging.error("ERROR configuring wiring: {}".format(e))

    # ---------------------------------------------------------------------------
    # OSC Management
    # ---------------------------------------------------------------------------

    def osc_init(self):
        try:
            self.osc_server = liblo.Server(self.osc_server_port, self.osc_proto)
            self.osc_server_port = self.osc_server.get_port()
            self.osc_server_url = liblo.Address('localhost', self.osc_server_port, self.osc_proto).get_url()
            logging.info("ZYNTHIAN-UI OSC server running in port {}".format(self.osc_server_port))
            self.osc_server.add_method(None, None, self.osc_cb_all)
        # except liblo.AddressError as err:
        except Exception as err:
            logging.error("ZYNTHIAN-UI OSC Server can't be started: {}".format(err))

    def osc_end(self):
        if self.osc_server:
            try:
                self.osc_server.free()
                logging.info("ZYNTHIAN-UI OSC server stopped")
            except Exception as err:
                logging.error("ZYNTHIAN-UI OSC server can't be stopped: {}".format(err))
        self.osc_server = None

    def osc_receive(self):
        while self.osc_server and self.osc_server.recv(0):
            pass

    def osc_mixer_control(self, part2, args):
        """ Handle an OSC mixer control message by setting the strip's mixer controller.

        part2 - Path after "/MIXER/" (upper case)
        args - OSC arguments
        """

        try:
            mixer, _, param = part2.rpartition("/")
            name = param.rstrip("0123456789")
            symbol, convert = OSC_MIXER_PARAMS[name]
            chan = int(param[len(name):])
            value = convert(args[0])
        except (KeyError, ValueError, IndexError):
            logging.warning(f"Invalid OSC mixer control '{part2}' {args}")
            return
        zctrl = self.state_manager.chain_manager.get_mixer_zctrl(chan, symbol, mixer == "BUS")
        if zctrl is None:
            logging.debug(f"OSC mixer control '{part2}': no such mixer strip or control")
            return
        zctrl.set_value(value)

    # @liblo.make_method("RELOAD_MIDI_CONFIG", None)
    # @liblo.make_method(None, None)
    def osc_cb_all(self, path, args, types, src):
        logging.info("OSC MESSAGE '{}' from '{}'".format(path, src.url))

        if not path.startswith("/"):
            logging.warning("Invalid OSC path. Must start with '/'")
            return
        parts = path.upper().split("/", 2)
        # TODO: message may have fewer parts than expected
        if parts[1] == "CUIA":
            # Execute action
            cuia = parts[2].upper()
            if cuia != "POWER_SAVE":
                self.state_manager.set_event_flag()
            if self.state_manager.is_busy():
                logging.debug("BUSY! Ignoring OSC CUIA '{}' => {}".format(cuia, args))
                return
            self.cuia_queue.put_nowait((cuia, args, src))
            # Run autoconnect if needed:
            # It is wasteful to run autoconnect after every CUIA message. The action should trigger if necessary
            # => NOOOOO!! Each CUIA should call autoconnect when needed
            #zynautoconnect.request_audio_connect()
            #zynautoconnect.request_midi_connect()
        elif parts[1] in ("MIXER", "DAWOSC"):
            #TODO: Fix OSC control of zynmixer
            self.state_manager.set_event_flag()
            part2 = parts[2]
            if part2 in ("HEARTBEAT", "SETUP"):
                if src.hostname not in self.osc_clients:
                    try:
                        if self.state_manager.zynmixer_chan.add_osc_client(src.hostname) < 0:
                            logging.warning("Failed to add OSC client registration {}".format(src.hostname))
                            return
                        if self.state_manager.zynmixer_bus.add_osc_client(src.hostname) < 0:
                            logging.warning("Failed to add OSC client registration {}".format(src.hostname))
                            return
                    except:
                        logging.warning("Error trying to add OSC client registration {}".format(src.hostname))
                        return
                self.osc_clients[src.hostname] = monotonic()
                self.state_manager.zynmixer_chan.enable_dpm(True)
                self.state_manager.zynmixer_bus.enable_dpm(True)
            else:
                self.osc_mixer_control(part2, args)
        else:
            logging.warning(f"Not supported OSC call '{path}'")

        # for a, t in zip(args, types):
        # logging.debug("argument of type '%s': %s" % (t, a))

    # ---------------------------------------------------------------------------
    # GUI Core Management
    # ---------------------------------------------------------------------------

    def create_screens(self):
        # Create Core UI Screens
        self.screens['none'] = zynthian_gui_none()
        self.screens['info'] = zynthian_gui_info()
        self.screens['help'] = zynthian_gui_help()
        self.screens['splash'] = zynthian_gui_splash()
        self.screens['update_progress'] = zynthian_gui_update_progress()
        self.screens['loading'] = zynthian_gui_loading()
        self.screens['option'] = zynthian_gui_option()
        self.screens['confirm'] = zynthian_gui_confirm()
        self.screens['keyboard'] = zynthian_gui_keyboard()
        self.screens['file_selector'] = zynthian_gui_file_selector()

        self.screens['engine'] = zynthian_gui_engine()
        self.screens['chain_control'] = zynthian_gui_chain_control()
        self.screens['chain_options'] = zynthian_gui_chain_options()
        self.screens['chain_manager'] = zynthian_gui_chain_manager()
        self.screens['add_chain'] = zynthian_gui_add_chain()
        self.screens['processor_options'] = zynthian_gui_processor_options()

        self.screens['midi_config'] = zynthian_gui_midi_config()
        self.screens['midi_chan'] = zynthian_gui_midi_chan()
        self.screens['midi_cc'] = zynthian_gui_midi_cc()
        self.screens['midi_cc_range'] = zynthian_gui_midi_cc_range()
        self.screens['midi_cc_single'] = zynthian_gui_midi_cc_single()
        self.screens['midi_prog'] = zynthian_gui_midi_prog()
        self.screens['midi_key_range'] = zynthian_gui_midi_key_range()

        self.screens['audio_out'] = zynthian_gui_audio_out()
        self.screens['audio_in'] = zynthian_gui_audio_in()

        self.screens['bank'] = zynthian_gui_bank()
        self.screens['preset'] = zynthian_gui_preset()
        self.screens['control'] = zynthian_gui_control()
        self.screens['control_xy'] = zynthian_gui_control_xy()

        self.screens['snapshot'] = zynthian_gui_snapshot()
        self.screens['zs3'] = zynthian_gui_zs3()
        self.screens['zs3_options'] = zynthian_gui_zs3_options()

        self.screens['mixer'] = zynthian_gui_mixer()
        self.screens['main_menu'] = zynthian_gui_main_menu()
        self.screens['grid_sel'] = zynthian_gui_selector_grid()

        # Special Control Screens (processor ID < -1)
        self.screens['tempo'] = self.screens['control']
        self.screens['alsa_mixer'] = self.screens['control']
        self.screens['audio2midi'] = self.screens['control']
        self.screens['audio_player'] = self.screens['control']

        #self.screens['arranger'] = zynthian_gui_arranger()
        self.screens['pattern_editor'] = zynthian_gui_pated_notes()
        self.screens['pated_cc'] = zynthian_gui_pated_cc()
        self.screens['midi_recorder'] = zynthian_gui_midi_recorder()

        self.screens['admin'] = zynthian_gui_admin()
        self.screens['wifi'] = zynthian_gui_wifi()
        self.screens['bluetooth'] = zynthian_gui_bluetooth()
        self.screens['midi_profile'] = zynthian_gui_midi_profile()
        self.screens['brightness_config'] = zynthian_gui_brightness_config()
        self.screens['touchscreen_calibration'] = zynthian_gui_touchscreen_calibration()
        self.screens['control_test'] = zynthian_gui_control_test()
        self.screens['tts'] = zynthian_gui_tts_screen()

        # Root screen
        self.screens['root'] = self.screens['mixer']
        self.screens['launcher'] = self.screens['mixer']
        #self.screens['root'] = self.screens['none']

        # Create Zynaptik-related screens
        try:
            if callable(lib_zyncore.init_zynaptik):
                self.screens['cv_config'] = zynthian_gui_cv_config()
        except:
            pass

        # Initialize switches
        try:
            self.zynswitches_init()
            self.zynswitches_midi_setup()
        except Exception as e:
            logging.error(f"ERROR initializing Switches & Wiring MIDI: {e}")

        # Initialize OSC
        self.osc_init()

        # Initialize WebSocket
        self.websocket_init()

        # Run debug thread
        if zynthian_gui_config.debug_thread:
            self.start_debug_thread()

        # Initial loading screen. We need "current_screen" from here ...
        self.show_loading("Starting User Interface")

        # Start processing signals, threads & polling
        self.register_signals()
        self.start_busy_thread()
        self.start_control_thread()
        self.start_status_thread()
        self.start_cuia_thread()
        self.start_zynpot_thread()
        self.start_polling()

    # --------------------------------------------------------------------------
    # Debug thread: set a breakpoint and exit when continue
    # --------------------------------------------------------------------------

    def start_debug_thread(self):
        self.debug_thread = Thread(target=self.debug_task, args=())
        self.debug_thread.name = "debug"
        self.debug_thread.daemon = True  # thread dies with the program
        self.debug_thread.start()

    def debug_task(self):
        breakpoint()
        self.screens['admin'].exit_to_console()

    # --------------------------------------------------------------------------
    # Start task => Must run as a thread, so we can go into tkinter loop
    # --------------------------------------------------------------------------

    def run_start_thread(self):
        self.start_thread = Thread(target=self.start_task, args=())
        self.start_thread.name = "start"
        self.start_thread.daemon = True  # thread dies with the program
        self.start_thread.start()

    def start_task(self):
        self.state_manager.start_busy("ui startup")

        snapshot_loaded = False
        if zynthian_gui_config.control_test_enabled:
            init_screen = "control_test"
        else:
            init_screen = "add_chain"
            # Try to load "last_state" snapshot...
            if zynthian_gui_config.restore_last_state:
                snapshot_loaded = self.state_manager.load_last_state_snapshot()
            # Try to load "default" snapshot...
            if not snapshot_loaded:
                snapshot_loaded = self.state_manager.load_default_snapshot()

        if snapshot_loaded:
            init_screen = "root"
        else:
            # Init MIDI Subsystem => MIDI Profile
            self.state_manager.init_midi()
            self.state_manager.init_midi_services()

        # Run autoconnect if needed
        zynautoconnect.request_audio_connect()
        zynautoconnect.request_midi_connect()

        self.state_manager.end_busy("ui startup")

        # Show initial screen
        self.show_screen(init_screen, zynthian_gui.SCREEN_HMODE_RESET)
        self.startup_done = True

    def hide_screens(self, exclude=None):
        if not exclude:
            exclude = self.current_screen
        exclude_obj = self.screens[exclude]

        for screen_name, screen_obj in self.screens.items():
            if screen_obj != exclude_obj:
                screen_obj.hide()

    def show_screen(self, screen=None, hmode=SCREEN_HMODE_ADD, params=None):
        with self.screen_lock:
            self.cancel_screen_timer()
            # self.current_processor = None

            if screen is None:
                if self.current_screen:
                    screen = self.get_current_screen()
                else:
                    screen = "root"
            if screen == "root":
                try:
                    if self.screens["mixer"].launcher_mode:
                        screen = "launcher"
                    else:
                        screen = "mixer"
                except:
                    logging.warning("Mixer view not yet created!")
                    screen = "mixer"
            elif screen == "pated":
                screen = self.screens["pattern_editor"].get_editor_screen()
            elif screen == "mixer":
                self.screens[screen].set_launcher_mode(False)
            elif screen == "launcher":
                self.screens[screen].set_launcher_mode(True)
            elif screen == "alsa_mixer":
                self.state_manager.alsa_mixer_processor.refresh_controllers(params)
                if params:
                    # Showing a subset of controls (e.g. a soundcard input): start on its first page
                    self.state_manager.alsa_mixer_processor.current_screen_index = 0
                self.current_processor = self.state_manager.alsa_mixer_processor
            elif screen == "tempo":
                self.state_manager.tempo_processor.refresh_controllers(params)
                self.current_processor = self.state_manager.tempo_processor
            elif screen == "audio2midi":
                self.current_processor = self.state_manager.audio2midi_processor
            elif screen == "audio_player":
                if self.state_manager.audio_player:
                    self.current_processor = self.state_manager.audio_player
                    # self.state_manager.audio_player.refresh_controllers()
                else:
                    logging.error("Audio Player not created!")
                    return
            # WARNING! Modified to fix access to Audio Player file list (bank/presets) => Could have side effects!!
            elif screen == "chain_control":
                self.current_processor = self.chain_manager.active_chain.current_processor

            if screen not in ("bank", "preset", "option"):
                self.chain_manager.restore_presets()

            root_screens = ("root", "mixer", "launcher")
            if screen in root_screens and self.current_screen in root_screens:
                dummy_show = True
            else:
                dummy_show = False

            if not dummy_show and not self.screens[screen].build_view():
                # self.show_screen_reset("mixer")
                self.close_screen()
                return

            if hmode == zynthian_gui.SCREEN_HMODE_ADD:
                if len(self.screen_history) == 0 or self.screen_history[-1] != screen:
                    self.prune_screen_history(screen)
                    self.screen_history.append(screen)
            elif hmode == zynthian_gui.SCREEN_HMODE_REPLACE:
                self.screen_history.pop()
                self.prune_screen_history(screen)
                self.screen_history.append(screen)
            elif hmode == zynthian_gui.SCREEN_HMODE_RESET:
                self.screen_history = [screen]

            if self.current_screen != screen:
                self.current_screen = screen
                if not dummy_show:
                    self.screens[screen].show()
                if not dummy_show:
                    self.hide_screens(exclude=screen)
                zynsigman.send(zynsigman.S_GUI, zynsigman.SS_GUI_SHOW_SCREEN, screen=screen)

    def show_modal(self, screen=None):
        self.show_screen(screen, hmode=zynthian_gui.SCREEN_HMODE_ADD)

    def replace_screen(self, screen=None):
        self.show_screen(screen, hmode=zynthian_gui.SCREEN_HMODE_REPLACE)

    def show_screen_reset(self, screen=None):
        self.show_screen(screen, hmode=zynthian_gui.SCREEN_HMODE_RESET)

    def show_current_screen(self):
        self.show_screen(self.current_screen)

    def is_shown_alsa_mixer(self):
        return self.current_processor == self.state_manager.alsa_mixer_processor

    def is_shown_audio2midi(self):
        return self.current_processor == self.state_manager.audio2midi_processor

    def is_shown_audio_player(self):
        return self.current_processor == self.state_manager.audio_player

    def close_screen(self, screen=None):
        """ Closes the current screen or optionally the specified screen """

        # Hold the screen lock while history is popped and the previous screen is shown,
        # so another thread (e.g. busy thread closing loading screen) can't interleave.
        with self.screen_lock:
            if screen is None:
                screen = self.get_current_screen()
            self.prune_screen_history(screen, soft=False)
            try:
                last_screen = self.screen_history.pop()
            except:
                last_screen = "root"

            if last_screen not in self.screens:
                logging.error(f"Can't back to screen '{last_screen}'. It doesn't exist!")
                last_screen = "root"
            elif last_screen in ("mixer", "launcher"):
                last_screen = "root"
            logging.debug(f"CLOSE SCREEN '{self.current_screen}' => Back to '{last_screen}'")
            self.show_screen(last_screen)

    def reset_screen_history(self):
        self.screen_history = []

    def purge_screen_history(self, screen):
        self.screen_history = list(filter(lambda i: i != screen, self.screen_history))

    def prune_screen_history(self, screen, soft=True):
        logging.debug(f"SCREEN HISTORY => {self.screen_history}")
        try:
            i = self.screen_history.index(screen)
            last_screen = self.screen_history[-1]
            self.screen_history = self.screen_history[0:i]
            if soft and screen == last_screen:
                self.screen_history.append(screen)
        except:
            pass
        logging.debug(f"PRUNE '{screen}' FROM SCREEN HISTORY => {self.screen_history}")

    def back_screen(self):
        try:
            res = self.screens[self.current_screen].back_action()
        except:
            res = False

        if not res:
            self.close_screen()

    def cancel_screen_timer(self):
        if self.screen_timer_id:
            zynthian_gui_config.top.after_cancel(self.screen_timer_id)
            self.screen_timer_id = None

    def toggle_screen(self, screen, hmode=SCREEN_HMODE_ADD):
        if self.current_screen != screen:
            self.show_screen(screen, hmode)
        else:
            self.close_screen()

    def get_current_screen(self):
        if self.current_screen in ("mixer", "launcher", "root"):
            screen = ("mixer", "launcher")[self.screens["mixer"].launcher_mode]
        else:
            screen = self.current_screen
        return screen

    def get_current_screen_obj(self):
        try:
            return self.screens[self.current_screen]
        except:
            return None

    def show_confirm(self, text, callback=None, cb_params=None, autoclose=True):
        with self.screen_lock:
            self.screens['confirm'].show(text, callback, cb_params, autoclose)
            self.current_screen = 'confirm'
            self.hide_screens(exclude='confirm')
        zynsigman.send(zynsigman.S_GUI, zynsigman.SS_GUI_VIEW_STATE, view=self.screens['confirm'])

    def show_keyboard(self, callback, text="", max_chars=None):
        self.screens['keyboard'].set_mode(OSK_QWERTY)
        with self.screen_lock:
            self.screens['keyboard'].show(callback, text, max_chars)
            self.current_screen = 'keyboard'
            self.hide_screens(exclude='keyboard')

    def show_numpad(self, callback, text="", max_chars=None):
        self.screens['keyboard'].set_mode(OSK_NUMPAD)
        with self.screen_lock:
            self.screens['keyboard'].show(callback, text, max_chars)
            self.current_screen = 'keyboard'
            self.hide_screens(exclude='keyboard')

    def show_info(self, text, tms=None):
        with self.screen_lock:
            self.screens['info'].show(text)
            self.current_screen = 'info'
            self.hide_screens(exclude='info')
        if tms:
            zynthian_gui_config.top.after(tms, self.hide_info)

    def add_info(self, text, tags=None):
        self.screens['info'].add(text, tags)

    def hide_info(self):
        if self.current_screen == 'info':
            self.close_screen()

    def hide_info_timer(self, tms=3000):
        if self.current_screen == 'info':
            self.cancel_screen_timer()
            self.screen_timer_id = zynthian_gui_config.top.after(tms, self.hide_info)

    def show_splash(self, text):
        with self.screen_lock:
            self.screens['splash'].show(text)
            self.current_screen = 'splash'
            self.hide_screens(exclude='splash')

    def show_update_progress(self):
        with self.screen_lock:
            self.cancel_screen_timer()
            self.screens['update_progress'].show()
            self.current_screen = 'update_progress'
            self.hide_screens(exclude='update_progress')

    def close_update_progress(self):
        if self.current_screen == 'update_progress':
            try:
                self.close_screen()
            except Exception as e:
                logging.error(f"Can't close update progress screen: {e}")
            if self.current_screen == 'update_progress':
                self.show_screen_reset("root")
        else:
            self.screens['update_progress'].hide()

    def show_loading(self, title="", details=""):
        self.screens['loading'].set_title(title)
        self.screens['loading'].set_details(details)
        with self.screen_lock:
            self.screens['loading'].show()
            self.current_screen = 'loading'
            self.hide_screens(exclude='loading')

    def show_loading_error(self, title="", details=""):
        self.screens['loading'].set_error(title)
        self.screens['loading'].set_details(details)
        with self.screen_lock:
            self.screens['loading'].show()
            self.current_screen = 'loading'
            self.hide_screens(exclude='loading')

    def show_loading_warning(self, title="", details=""):
        self.screens['loading'].set_warning(title)
        self.screens['loading'].set_details(details)
        with self.screen_lock:
            self.screens['loading'].show()
            self.current_screen = 'loading'
            self.hide_screens(exclude='loading')

    def show_loading_success(self, title="", details=""):
        self.screens['loading'].set_warning(title)
        self.screens['loading'].set_details(details)
        with self.screen_lock:
            self.screens['loading'].show()
            self.current_screen = 'loading'
            self.hide_screens(exclude='loading')

    def set_loading_title(self, title):
        self.screens['loading'].set_title(title)

    def set_loading_error(self, title):
        self.screens['loading'].set_error(title)

    def set_loading_warning(self, title):
        self.screens['loading'].set_waning(title)

    def set_loading_success(self, title):
        self.screens['loading'].set_success(title)

    def set_loading_details(self, details):
        self.screens['loading'].set_details(details)

    def calibrate_touchscreen(self):
        self.show_screen('touchscreen_calibration')

    def brightness_config(self):
        self.show_screen('brightness_config')

    def midi_in_config(self, chain=None):
        self.screens['midi_config'].set_chain(chain)
        self.screens['midi_config'].midi_input = True
        self.show_screen('midi_config')

    def midi_out_config(self, chain=None):
        self.screens['midi_config'].set_chain(chain)
        self.screens['midi_config'].midi_input = False
        self.show_screen('midi_config')

    def show_help(self, fpath=None):
        """ Show HTML help
        Args:
            fpath: Full path to the html document, filename for specific view or None for auto detection
        """

        def get_fpath(fpath):
            # Existing absolute paths (e.g. help pages inside LV2 widget bundles) are used as they are
            if os.path.isabs(fpath) and os.path.isfile(fpath):
                return fpath
            html_root = self.screens["help"].help_dir
            for b in ("/", "./"):
                if fpath.startswith(b):
                    fpath = f"{html_root}/{fpath[len(b):]}"
            p = Path(fpath).resolve()
            if not p.exists():
                for dir in [zynthian_gui_config.layout['name'], "common"]:
                    fpath = f"{html_root}/{dir}/{p.name}"
                    if Path(fpath).exists():
                        break
            return fpath

        # Get help page for the specified file
        if fpath:
            if fpath == "index:":
                self.screens['help'].load_file(fpath)
            else:
                fpath = get_fpath(fpath)
                if Path(fpath).exists():
                    self.screens['help'].load_file(fpath)
                else:
                    logging.error(f"Help file '{fpath}' doesn't exist.")
            return

        # Get help page for the current view: the view gives a list of candidate pages, from the
        # most specific to the most generic, and the first one that exists is shown.
        screen = str(self.current_screen)
        candidates = []
        curscreen_obj = self.get_current_screen_obj()
        if callable(getattr(curscreen_obj, "get_help_fpath", None)):
            try:
                res = curscreen_obj.get_help_fpath(screen)
                if isinstance(res, str):
                    candidates.append(res)
                elif res:
                    candidates += [fp for fp in res if fp]
            except Exception as e:
                logging.warning(f"Can't get help page for '{screen}' => {e}")
        # Views without their own lookup (e.g. fullscreen modals) use the view name
        candidates.append(f"{screen}.html")

        for fpath in candidates:
            fpath = get_fpath(fpath)
            if fpath and Path(fpath).exists():
                self.screens['help'].load_file(fpath)
                return

        logging.warning(f"No help for '{screen}' (tried {', '.join(candidates)})")

    # TODO: Rename - this is called for various chain manipulation purposes
    def modify_chain(self, status=None):
        """Manage the stages of adding or changing a processor or chain

        status - Dictionary of status (Default: continue with current status)
        """

        if status:
            self.modify_chain_status = status

        if "engine" in self.modify_chain_status:
            engine = self.modify_chain_status["engine"]
            # We always need an engine for creating or modifying a chain!
            if "chain_id" in self.modify_chain_status:
                chain_id = self.modify_chain_status["chain_id"]
                # Modifying an existing chain
                if "processor" in self.modify_chain_status:
                    # Replacing processor in existing chain
                    chain = self.chain_manager.get_chain(chain_id)
                    old_processor = self.modify_chain_status["processor"]
                    if chain and old_processor:
                        self.state_manager.start_busy("modify_chain", "Replacing processor")
                        processor = self.chain_manager.add_processor(chain_id, engine, chain.get_slot(old_processor))
                        if processor:
                            self.chain_manager.remove_processor(chain_id, old_processor)
                            chain.rebuild_graph()
                            zynautoconnect.autoconnect()
                            if processor.type =="MIDI Synth":
                                chain.init_MPE()
                            show_presets = self.load_modify_chain_soundfont(processor)
                            self.chain_control(chain_id, processor, force_bank_preset=True, reset=False,
                                               show_presets=show_presets)
                        self.state_manager.end_busy("modify_chain")
                else:
                    # Adding processor to existing chain
                    self.state_manager.start_busy("modify_chain", "Adding processor")
                    if "slot" in self.modify_chain_status:
                        slot = self.modify_chain_status["slot"]
                    else:
                        slot = None
                    processor = self.chain_manager.add_processor(chain_id, engine, slot)
                    if processor:
                        zynautoconnect.autoconnect()
                        show_presets = self.load_modify_chain_soundfont(processor)
                        self.chain_control(chain_id, processor, force_bank_preset=True, reset=False,
                                           show_presets=show_presets)
                    else:
                        #self.show_screen_reset("root")
                        self.chain_control(chain_id)
                        self.show_info("Failed to create processor", 1500)
                    self.state_manager.end_busy("modify_chain")
            else:
                # Creating a new chain
                if "midi_chan" in self.modify_chain_status:
                    # We know the MIDI channel so create a new chain and processor
                    self.state_manager.start_busy("modify_chain", "Creating new chain")
                    if "midi_thru" not in self.modify_chain_status:
                        self.modify_chain_status["midi_thru"] = False
                    if "audio_thru" not in self.modify_chain_status:
                        self.modify_chain_status["audio_thru"] = False
                    if "mixbus" not in self.modify_chain_status:
                        self.modify_chain_status["mixbus"] = False
                    # Detect MOD-UI special chain and assign dedicated zmop index
                    if self.modify_chain_status["engine"] == "MD":
                        zmop_index = ZMOP_MOD_INDEX
                    else:
                        zmop_index = None
                    if "pos" in self.modify_chain_status:
                        pos = self.modify_chain_status["pos"]
                    else:
                        pos = None
                    chain_id = self.chain_manager.add_chain(
                        None,
                        self.modify_chain_status["midi_chan"],
                        self.modify_chain_status["midi_thru"],
                        self.modify_chain_status["audio_thru"],
                        zmop_index,
                        chain_pos=pos,
                        fast_refresh=True
                    )
                    if chain_id is None:
                        self.show_screen_reset("root")
                        self.show_info("Failed to create chain", 1500)
                        return
                    chain = self.chain_manager.get_chain(chain_id)
                    processor = self.chain_manager.add_processor(chain_id, self.modify_chain_status["engine"])
                    if self.chain_manager.chains[chain_id].synth_slots or self.modify_chain_status["audio_thru"]:
                        if self.modify_chain_status["mixbus"]:
                            am_proc = self.chain_manager.add_processor(chain_id, "MR")
                            self.chain_manager.set_chain_title(chain_id, am_proc.name)
                        else:
                            am_proc = self.chain_manager.add_processor(chain_id, "MI")
                    self.chain_manager.rebuild_optimisation_cache()
                    zynautoconnect.request_audio_connect(True)
                    zynautoconnect.request_midi_connect(True)
                    if processor and processor.type =="MIDI Synth":
                        chain.init_MPE()
                    show_presets = self.load_modify_chain_soundfont(processor)
                    self.state_manager.end_busy("modify_chain")
                    self.reset_screen_history()
                    if processor:
                        if processor.eng_code == "CL":
                            self.show_screen("launcher")
                        else:
                            self.chain_control(chain_id, processor, force_bank_preset=True, reset=True,
                                               show_presets=show_presets)
                    else:
                        # Created empty chain
                        self.chain_control(chain_id)
                else:
                    # Select MIDI channel
                    logging.debug(self.modify_chain_status)
                    #if self.modify_chain_status["type"] == "MIDI Tool":
                        # Enable "ALl Channels" option for MIDI chains
                    #    chan_all = True
                    #else:
                    #    chan_all = False
                    self.screens["midi_chan"].set_mode("ADD", chan_all=True)
                    self.show_screen("midi_chan")

        elif "type" in self.modify_chain_status:
            # We know the type so select the engine
            self.show_screen("engine")
        else:
            # TODO: Offer type selection
            pass

    def load_modify_chain_soundfont(self, processor):
        """Load the soundfont chosen in the "Sampled Instrument" engine selector (if any) in a new processor

        processor : Processor created for playing the soundfont
        Returns : True if the user must choose a preset from the soundfont (preset list must be shown)
        """
        soundfont = self.modify_chain_status.get("soundfont")
        if not soundfont or not processor:
            return False
        if processor.set_bank_by_info(soundfont["bank_info"]) is False:
            logging.error(f"Can't load soundfont '{soundfont['path']}'")
            self.show_info(f"Can't load soundfont '{soundfont['title']}'", 1500)
            return False
        processor.load_preset_list()
        if soundfont["preset_id"]:
            if processor.set_preset_by_id(soundfont["preset_id"]) is False:
                logging.error(f"Can't load preset '{soundfont['preset_id']}'")
                return True
            return False
        elif len(processor.preset_list) == 1:
            processor.set_preset(0)
            return False
        return len(processor.preset_list) > 1

    def chain_control(self, chain_id=None, processor=None, hmode=SCREEN_HMODE_ADD, force_bank_preset=False, reset=True,
                      show_presets=False):
        if chain_id is None:
            chain_id = self.chain_manager.active_chain.chain_id
        else:
            self.chain_manager.set_active_chain_by_id(chain_id)

        if processor is None:
            self.current_processor = self.chain_manager.get_active_chain().current_processor
        elif processor in self.chain_manager.get_processors(chain_id):
            self.set_current_processor(processor)
        else:
            self.current_processor = None
            for t in ["MIDI Synth", "MIDI Tool", "Audio Effect", "Special"]:
                processors = self.chain_manager.get_processors(chain_id, t)
                if processors:
                    self.set_current_processor(processors[0])
                    break

        if self.current_processor and self.current_processor.id < -1:
            screen_name = "control"
        else:
            screen_name = "chain_control"
            if reset:
                # TODO => Refact current_processor code!
                # Avoid chain_control reset changing current processor:
                # => It does for certain engines that doesn't have controllers before chosing a preset.
                curproc = self.current_processor
                self.screens["chain_control"].reset()
                self.set_current_processor(curproc)

        if self.current_processor and show_presets:
            # Bank already selected => preset selector screen
            screen_name = 'preset'
        elif self.current_processor and force_bank_preset:
            # If not preset is selected => bank/preset selector screen
            if not self.current_processor.get_preset_name():
                if len(self.current_processor.get_bank_list()) > 1:
                    screen_name = 'bank'
                else:
                    self.current_processor.set_bank(0)
                    self.current_processor.load_preset_list()
                    if len(self.current_processor.preset_list) > 1:
                        screen_name = 'preset'
                    else:
                        if len(self.current_processor.preset_list):
                            self.current_processor.set_preset(0)
        self.show_screen(screen_name, hmode)

    def toggle_favorites(self):
        curproc = self.get_current_processor()
        if curproc:
            curproc.toggle_show_fav_presets()
            self.show_screen("preset")

    def show_favorites(self):
        curproc = self.get_current_processor()
        if curproc:
            self.cuia_bank_preset()
            if self.current_screen in ("bank", "preset"):
                curproc.set_show_fav_presets(True)
                self.show_screen("preset")

    def set_current_processor(self, processor):
        self.current_processor = processor
        try:
            self.chain_manager.active_chain.set_current_processor(processor)
        except:
            pass

    def get_current_processor(self):
        """ Get the currently selected processor object
            This may not be within a chain.
        """
        if self.current_processor:
            return self.current_processor
        try:
            return self.chain_manager.active_chain.current_processor
        except:
            return None

    def get_current_processor_wait(self):
        # Try until processor is ready
        for j in range(100):
            curproc = self.get_current_processor()
            if curproc:
                return curproc
            else:
                sleep(0.1)

    def get_alt_mode(self):
        try:
            return self.screens[self.current_screen].get_alt_mode()
        except:
            return False

    def clean_all(self):
        if self.chain_manager.get_chain_count() > 1:
            self.state_manager.save_last_state_snapshot()
        self.state_manager.clean_all()
        self.show_screen_reset('chain_manager')

    def clean_chains(self):
        if self.chain_manager.get_chain_count() > 1:
            self.state_manager.save_last_state_snapshot()
        self.state_manager.clean_chains()
        self.show_screen_reset('chain_manager')

    def clean_sequences(self):
        if self.chain_manager.get_chain_count() > 1:
            self.state_manager.save_last_state_snapshot()
        self.state_manager.clean_sequences()
        self.show_screen_reset('launcher')

    # -------------------------------------------------------------------
    # Callable UI Actions
    # -------------------------------------------------------------------

    @classmethod
    def get_cuia_list(cls):
        return [method[5:].upper() for method in dir(cls) if method.startswith('cuia_') is True]

    def callable_ui_action(self, cuia, params=None):
        logging.debug("CUIA '{}' => {}".format(cuia, params))
        screen_obj = self.get_current_screen_obj()
        # First, try screen-defined catch-all cuia function
        cuia_func = getattr(screen_obj, "callable_ui_action", None)
        if not callable(cuia_func) or not cuia_func(cuia, params):
            # Second, try screen-defined specific cuia function
            cuia_func_name = "cuia_" + cuia.lower()
            cuia_func = getattr(screen_obj, cuia_func_name, None)
            if not callable(cuia_func) or not cuia_func(params):
                # Third, call default CUIA function (defined in this class)
                cuia_func = getattr(self, cuia_func_name, None)
                if callable(cuia_func):
                    cuia_func(params)
                else:
                    logging.error("Unknown CUIA '{}'".format(cuia))
        # Capture CUIA for UI log
        if self.capture_log:
            self.write_capture_log("CUIA:{},{}".format(cuia, str(params)))

    def callable_ui_action_params(self, cuia_str):
        parts = cuia_str.split(" ", 2)
        cuia = parts[0]
        if len(parts) > 1:
            params = self.state_manager.parse_cuia_params(parts[1])
        else:
            params = None
        self.callable_ui_action(cuia, params)

    # -------------------------------------------------------------------------
    # CUIA functions
    # -------------------------------------------------------------------------
    #
    # Each CUIA function should be documented using the Google Docstring spec.
    #
    # Each CUIA receives a single "params" argument: None or a list of POSITIONAL
    # values (not keyword arguments). The "Params:" section lists the entries in the
    # order they appear in the list; the names are only labels. Optional entries
    # must be trailing: callers can only omit them from the end of the list.
    #
    # -------------------------------------------------------------------------
    """A short, one-line summary sentence describing what the function does.

    An optional longer paragraph providing additional architectural context,
    behavioral edge cases, or relative processing constraints for the AI.

    Params:
        cutoff (int): Description of the cutoff parameter. Include valid ranges
            or mathematical conversion tips here for the LLM.
        resonance (float): Description of the resonance parameter.
        bypass (bool, optional): Description of the bypass parameter.
            Defaults to False.

    Returns:
        bool: True if the OSC packet was transmitted successfully, False otherwise.

    Raises:
        ValueError: If the cutoff integer breaches safe system limits.
    """
    #
    # -------------------------------------------------------------------------

    # System CUIAs

    def cuia_nop(self, params):
        pass

    def cuia_toggle_alt_mode(self, params=None):
        pass

    def cuia_help(self, params=None):
        """Show the contextual help screen.

        Category: screens
        """

        self.show_help(params)

    def cuia_power_save(self, params=None):
        """Enter or leave the power save mode (screen and LEDs off).

        Category: system

        Params:
            mode (int): 0 to leave the power save mode. Any other value, or none, enters the power save mode.
        """

        if params != [0]:
            self.state_manager.reset_event_flag()
            self.state_manager.last_event_ts = monotonic() - zynthian_gui_config.power_save_secs
        else:
            self.state_manager.set_event_flag()

    def cuia_power(self, params=None):
        """Poweroff the zynthian device.

        Category: system

        AI Context:
            Only call this tool with the 'CONFIRM' param when user's command explicitly confirms the action.
            If not sure, call the action without the confirm parameter to ask for confirmation.

        Params:
            confirm (str) enum["CONFIRM"]: When value is "CONFIRM", zynthian don't ask for confirmation.
        """

        if params == ['CONFIRM']:
            self.screens['admin'].power_off_confirmed()
        else:
            self.screens['admin'].power()

    def cuia_reboot(self, params=None):
        """Reboot the zynthian device.

        Category: system

        AI Context:
            Only call this tool with the 'CONFIRM' param when user's command explicitly confirms the action.
            If not sure, call the action without the confirm parameter to ask for confirmation.

        Params:
            confirm (str) enum["CONFIRM"]: When value is "CONFIRM", zynthian don't ask for confirmation.
        """

        if params == ['CONFIRM']:
            self.screens['admin'].reboot_confirmed()
        else:
            self.screens['admin'].power()

    def cuia_restart_ui(self, params=None):
        """Restart the zynthian user interface.

        Category: system

        AI Context:
            Audio is interrupted while the UI restarts. Only call it when the user explicitly asks for it.
        """

        self.screens['admin'].restart_gui()

    def cuia_exit_ui(self, params=None):
        """Exit the zynthian user interface to the console.

        Category: system

        AI Context:
            The UI stops and is not restarted. Only call it when the user explicitly asks for it.
        """

        self.screens['admin'].exit_to_console()

    def cuia_reload_wiring_layout(self, params=None):
        """Reload the wiring layout (buttons, encoders) from the configuration.

        Category: system
        """

        self.reload_wiring_layout()

    def cuia_reload_midi_config(self, params=None):
        """Reload the MIDI configuration.

        Category: system
        """

        self.state_manager.reload_midi_config()

    def cuia_reload_key_binding(self, params=None):
        """Reload the keyboard bindings from the configuration.

        Category: system
        """

        zynthian_gui_keybinding.load()

    def cuia_last_state_action(self, params=None):
        """Save the last state snapshot, if "restore last state" is enabled, or delete it otherwise.

        Category: system

        It also saves the touch navigation setting and silences the TTS announcements. It's used before powering off or rebooting.
        """

        self.screens['admin'].last_state_action()

    def cuia_vnc_start(self, params=None):
        """Start the VNC service for zynthian UI and processor GUIs.

        Category: system

        In virtualized zynthians it only starts the VNC service for processor's GUIs.
        """

        self.state_manager.start_vncserver()

    def cuia_vnc_stop(self, params=None):
        """Stop the VNC service for zynthian UI and processor GUIs.

        Category: system

        In virtualized zynthians it only stops the VNC service for processor's GUIs.
        """

        self.state_manager.stop_vncserver()

    def cuia_workflow_capture_start(self, params=None):
        """Starts capturing workflow.

        Category: system
        """

        if params:
            title = params[0]
        else:
            title = "ui_session"
        self.start_capture_log(title)

    def cuia_workflow_capture_stop(self, params=None):
        """Stops capturing workflow.

        Category: system
        """

        self.stop_capture_log()

    def cuia_workflow_capture_text(self, params=None):
        """Includes a text note into the on-going workflow capture.

        Category: system
        """

        self.write_capture_log(f"TEXT: {params[0]}")

    # ZynVoice TTS actions
    def cuia_tts_announce(self, params=None):
        """ Announce a TTS message

        Category: tts

        Params:
            text (str) [REQUIRED]: Text to announce.
            replace (bool): True to clear queue and replace with this text
            urgent (bool): True to play next. False to append to end of queue.
            interrupt (bool): True to interrupt currently playing message. False to finish current announcement.
        """
        if self.tts:
            if params is None:
                params = ["", True, False, True]
            self.tts.announce(*params)

    def cuia_tts_stop(self, params=None):
        """ Stop current TTS announcement. Clear queue. 

        Category: tts
        """
        if self.tts:
            self.tts._tts.stop()

    def cuia_tts_pause(self, params=None):
        """ Pause current TTS announcement. Do not clear queue. 

        Category: tts
        """
        if self.tts:
            self.tts._tts.pause(True)

    def cuia_tts_resume(self, params=None):
        """ Resume paused TTS queue. 

        Category: tts
        """
        if self.tts:
            self.tts._tts.pause(False)

    def cuia_tts_toggle_pause(self, params=None):
        """ Toggle TTS pause 

        Category: tts
        """
        if self.tts:
            self.tts._tts.pause()

    def cuia_tts_toggle_enable(self, params=None):
        """ Toggle the TTS enabled state 

        Category: tts
        """

        if self.tts:
            zynthian_gui_config.tts_enabled = 0
            self.tts.close()
            self.tts = None
        else:
            zynthian_gui_config.tts_enabled = 1
            self.tts = zynthian_gui_tts(self.state_manager)
        zynconf.save_config({"ZYNTHIAN_TTS_ENABLED": str(zynthian_gui_config.tts_enabled)}, False)
        if self.screens["tts"].shown:
            self.screens["tts"].update_list()

    def cuia_tts_toggle_playback(self, params=None):
        """ Stop TTS if playing, else announce context info 

        Category: tts
        """
        if self.tts:
            if self.tts._tts.playing:
                self.tts._tts.stop()
            else:
                screen = self.screens[self.current_screen]
                try:
                    screen.tts_info()
                except:
                    self.tts.announce(f"View: {self.current_screen}", replace=True, interrupt=True)

    def cuia_tts_register(self, params=None):
        """Send the TTS announcements to a remote host via OSC.

        Category: tts

        Params:
            host (str): IP address of the remote host. Omit all parameters to stop sending.
            port (int): OSC port of the remote host.
            path (str): OSC path (default "/tts").
        """

        if self.tts:
            self.tts._tts.register_osc(params)

    # Panic Actions

    def cuia_all_notes_off(self, params=None):
        """Stop all playing notes.

        Category: midi


        AI Context:
            Call this action when the user say 'panic' or 'stop'.
        """

        self.state_manager.all_notes_off()
        sleep(0.1)
        self.state_manager.raw_all_notes_off()
        try:
            self.screens[self.current_screen].set_title("ALL NOTES OFF", None, None, 1)
        except:
            pass

    def cuia_all_sounds_off(self, params=None):
        """Stop all playing notes, sequences and audio playback.

        Category: midi

        AI Context:
            Call this action when the user say 'silence', 'shut up' or 'stop everything'.
        """

        self.state_manager.all_notes_off()
        self.state_manager.all_sounds_off()
        sleep(0.1)
        self.state_manager.raw_all_notes_off()
        zynautoconnect.reset_xruns()
        try:
            self.screens[self.current_screen].set_title("ALL SOUNDS OFF", None, None, 1)
        except:
            pass

    def cuia_clean_all(self, params=None):
        """Remove all chains and sequences.

        Category: system

        AI Context:
            Only call this tool with confirm='CONFIRM' when user's command explicitly confirms the action.
            If not sure, call the action without the confirm parameter to ask for confirmation.

        Params:
            confirm (str) enum["CONFIRM"]: When value is "CONFIRM", zynthian don't ask for confirmation.
        """

        if params == ['CONFIRM']:
            self.clean_all()
            # TODO: Should send signal so that UI can react
            self.show_screen_reset("chain_manager")

    # Audio & MIDI Recording/Playback actions

    def cuia_start_audio_record(self, params=None):
        """Starts the global audio recording.

        Category: transport
        """

        self.state_manager.audio_recorder.start_recording()

    def cuia_stop_audio_record(self, params=None):
        """Stops the global audio recording.

        Category: transport
        """

        self.state_manager.audio_recorder.stop_recording()

    def cuia_toggle_audio_record(self, params=None):
        """Toggles the global audio recording.

        Category: transport
        """

        self.state_manager.audio_recorder.toggle_recording()

    def cuia_start_audio_play(self, params=None):
        """Starts the global audio playback.

        Category: transport
        """

        self.state_manager.start_audio_player()

    def cuia_stop_audio_play(self, params=None):
        """Stops the global audio playback.

        Category: transport
        """

        self.state_manager.stop_audio_player(reset_pos=True)

    def cuia_toggle_audio_play(self, params=None):
        """Toggles the global audio playback.

        Category: transport
        """

        self.state_manager.toggle_audio_player()

    def cuia_audio_file_list(self, params=None):
        """Show the global audio player view. Same as SCREEN_AUDIO_PLAYER.

        Category: screens
        """

        self.show_screen("audio_player")
        return

    # Don't ask for a file each time we open the Audio Player
    def _cuia_audio_file_list(self, params=None):
        self.replace_screen('bank')
        n_banks = len(self.state_manager.audio_player.bank_list)
        if n_banks == 1 or self.state_manager.audio_player.bank_name:
            self.screens['bank'].click_listbox()
        elif n_banks == 0:
            self.close_screen()

    def cuia_start_midi_record(self, params=None):
        """Starts the MIDI (SMF) recording.

        Category: transport
        """

        self.state_manager.start_midi_record()

    def cuia_stop_midi_record(self, params=None):
        """Stops the MIDI (SMF) recording.

        Category: transport
        """

        self.state_manager.stop_midi_record()
        # TODO We should use signals for this
        if self.current_screen == "midi_recorder":
            self.screens['midi_recorder'].select()

    def cuia_toggle_midi_record(self, params=None):
        """Toggles the MIDI (SMF) recording.

        Category: transport
        """

        self.state_manager.toggle_midi_record()
        # TODO We should use signals for this
        if self.current_screen == "midi_recorder":
            self.screens['midi_recorder'].select()

    def cuia_start_midi_play(self, params=None):
        """Starts the MIDI (SMF) playback.

        Category: transport
        """

        self.state_manager.start_midi_playback()

    def cuia_stop_midi_play(self, params=None):
        """Stops the MIDI (SMF) playback.

        Category: transport
        """

        self.state_manager.stop_midi_playback()

    def cuia_toggle_midi_play(self, params=None):
        """Toggles the MIDI (SMF) playback.

        Category: transport

        The played SMF file is the currently selected one.
        """

        self.state_manager.toggle_midi_playback()

    def cuia_toggle_record(self, params=None):
        """Toggles the contextual recording action.

        Category: transport

        The contextual recording action depends of the current screen and the ALT mode status.
        Default is global audio recording. When ALT mode is enabled, the action is MIDI recording (SMF).
        If current screen is pattern editor, recording action is step sequencer pattern recording.
        """

        if self.get_alt_mode():
            self.cuia_toggle_midi_record()
        else:
            self.cuia_toggle_audio_record()

    def cuia_stop(self, params=None):
        """Stops the contextual playback action.

        Category: transport

        The contextual playback action depends of the current screen and the ALT mode status.
        Default is global audio playback. When ALT mode is enabled, the action is MIDI playback (SMF).
        If current screen is audio-clip control or pattern editor, playback action is specific.
        """

        if self.get_alt_mode():
            self.cuia_stop_midi_play()
        else:
            self.cuia_stop_audio_play()

    def cuia_toggle_play(self, params=None):
        """Toggles the contextual playback action.

        Category: transport

        The contextual playback action depends of the current screen and the ALT mode status.
        Default is global audio playback. When ALT mode is enabled, the action is SMF playback.
        If current screen is audio-clip control or pattern editor, playback action is specific.
        """

        if self.get_alt_mode():
            self.cuia_toggle_midi_play()
        else:
            self.cuia_toggle_audio_play()

    def cuia_tempo(self, params=None):
        """Show the tempo screen.

        Category: screens
        """

        self.state_manager.zynseq.tap_tempo()
        if self.current_screen != "tempo":
            self.show_screen("tempo")

    def cuia_set_tempo(self, params=None):
        """Sets the global clock tempo (BPM) for the Zynthian framework.

        Category: tempo

        AI Context:
            This tool is critical for timing. If the user mentions terms like
            'fast', 'slow', or 'groove', evaluate if this tool fits the request.
            Unless a decimal number is explictly soecified, always round up calculations to whole integer steps.

        Params:
            bpm (number) [REQUIRED]: The exact tempo value in beats per minute. Valid ranges are 10 to 400.
                Relative Changes: Use small relative changes of 1% and big relative changes of 10%.
        """

        try:
            self.state_manager.zynseq.set_tempo(params[0])
        except (AttributeError, TypeError):
            pass

    def cuia_toggle_seq(self, params=None):
        """Toggle the play state of a sequence (launcher pad) in the current scene.

        Category: transport

        Params:
            phrase (int) [REQUIRED]: Index of the phrase containing the sequence.
            sequence (int) [REQUIRED]: Index of the sequence within the phrase.
        """

        try:
            self.state_manager.zynseq.libseq.togglePlayState(self.state_manager.zynseq.scene, int(params[0]), int(params[1]))
        except (AttributeError, TypeError):
            pass

    def cuia_tempo_up(self, params=None):
        """Increase the global clock tempo (BPM).

        Category: tempo

        Params:
            delta (number): BPM to add (default 1).
        """

        if params:
            try:
                self.state_manager.zynseq.set_tempo(self.state_manager.zynseq.get_tempo() + params[0])
            except (AttributeError, TypeError):
                pass
        else:
            self.state_manager.zynseq.set_tempo(
                self.state_manager.zynseq.get_tempo() + 1)

    def cuia_tempo_down(self, params=None):
        """Decrease the global clock tempo (BPM).

        Category: tempo

        Params:
            delta (number): BPM to subtract (default 1).
        """

        if params:
            try:
                self.state_manager.zynseq.set_tempo(self.state_manager.zynseq.get_tempo() - params[0])
            except (AttributeError, TypeError):
                pass
        else:
            self.state_manager.zynseq.set_tempo(self.state_manager.zynseq.get_tempo() - 1)

    def cuia_tap_tempo(self, params=None):
        """Tap tempo: call it repeatedly, on the beat, to set the global clock tempo.

        Category: tempo
        """

        self.state_manager.zynseq.tap_tempo()

    def cuia_copy(self, params=None):
        pass

    def cuia_paste(self, params=None):
        pass

    # Zynpot & Zynswitch emulation CUIAs (low level)
    def cuia_zynpot(self, params=None):
        """Turn an encoder (zynpot) by a relative amount.

        Category: navigation

        AI Context:
            This action emulates turning an encoder knob. Encoder 3 is the select encoder: on list views it moves the selection.
            The other encoders change the controllers shown on the current view.

        Params:
            index (int) [REQUIRED]: Encoder index (0-3).
            delta (int) [REQUIRED]: Relative change, positive (clockwise) or negative.
        """

        try:
            i = int(params[0])
            d = int(params[1])
            self.get_current_screen_obj().zynpot_cb(i, d)
            if self.capture_log:
                self.write_capture_log("ZYNPOT:{},{}".format(i, d))
        except IndexError:
            logging.error("zynpot requires 2 parameters: index, delta, not {params}")
            return
        except Exception as e:
            logging.error(e)

    def cuia_zynpot_abs(self, params=None):
        """Set the controller of an encoder (zynpot) to an absolute value, if the current view supports it.

        Category: navigation

        Params:
            index (int) [REQUIRED]: Encoder index (0-3).
            value (number) [REQUIRED]: Normalized value, from 0.0 to 1.0.
        """

        try:
            self.get_current_screen_obj().zynpot_abs(*params)
        except AttributeError:
            pass
        except Exception as e:
            logging.error(e)

    def cuia_zynswitch(self, params=None):
        """Push a switch (button).

        Category: navigation

        AI Context:
            This action emulates pushing a hardware button. Switches 0-3 are: 0 -> Menu/Layer, 1 -> Back, 2 -> Snapshot, 3 -> Select.
            Higher indexes are device specific. Prefer the specific CUIAs (BACK, SELECT_ACTION, MENU, ...) when they exist.

        Params:
            index (int) [REQUIRED]: Switch index.
            action (str) [REQUIRED] enum['S', 'B', 'L', 'P', 'R']: 'S' -> short push, 'B' -> bold push, 'L' -> long push, 'P' -> pressed, 'R' -> released.
        """

        try:
            i = params[0]
            d = params[1]
            self.cuia_queue.put_nowait(("zynswitch", (i, d)))
        except IndexError:
            logging.error("zynswitch requires 2 parameters: index, delta, not {params}")
            return
        except Exception as e:
            logging.error(e)

    # Basic UI-Control CUIAs

    def cuia_arrow_up(self, params=None):
        """Arrow Up action.

        Category: navigation

        AI Context:
            This action emulates pushing the UP arrow button.
        """
        try:
            self.get_current_screen_obj().arrow_up()
        except (AttributeError, TypeError):
            pass

    def cuia_arrow_down(self, params=None):
        """Arrow Down action.

        Category: navigation

        AI Context:
            This action emulates pushing the DOWN arrow button.
        """

        try:
            self.get_current_screen_obj().arrow_down()
        except (AttributeError, TypeError):
            pass

    def cuia_arrow_right(self, params=None):
        """Arrow Right action.

        Category: navigation

        AI Context:
            This action emulates pushing the RIGHT arrow button.
        """

        try:
            self.get_current_screen_obj().arrow_right()
        except (AttributeError, TypeError):
            pass

    def cuia_arrow_left(self, params=None):
        """Arrow Left action.

        Category: navigation

        AI Context:
            This action emulates pushing the LEFT arrow button.
        """

        try:
            self.get_current_screen_obj().arrow_left()
        except (AttributeError, TypeError):
            pass

    cuia_arrow_next = cuia_arrow_right
    cuia_arrow_prev = cuia_arrow_left


    def cuia_back(self, params=None):
        """Back action.

        Category: navigation

        Normally closes the current view and showing the previous one.
        If param editor is enabled, exits and back to normal mode.
        It can be used to cancel actions.

        AI Context:
            This action emulates pushing the BACK button.
        """

        if params and params[0] == 'B':
            self.show_screen_reset('root')
        else:
            self.back_screen()


    def cuia_select_action(self, params=None):
        """Select action.

        Category: navigation

        The select actions normally refers to the selected item.

        AI Context:
            This action emulates pushing the SEL button. It performs the action of the selected item,
            same as ZYNSWITCH 3 with the same action type. Use SELECT to highlight an item before.
            It can be used to confirm actions.

        Params:
            t (string) enum['S', 'B', 'L', 'P']: Action type. The enum values means: 'S' -> short, 'B' -> bold, 'L' -> long, 'P' -> push.
        """

        try:
            if params:
                t = params[0]
            else:
                t = 'S'
            logging.debug(f"SWITCH_SELECT {t}")
            self.get_current_screen_obj().switch_select(t)
        except (AttributeError, TypeError):
            pass

    def cuia_bold_select_action(self, params=None):
        """Bold select action.

        Category: navigation

        The bold select actions normally refers to the selected item.

        AI Context:
            This action emulates bold-pushing the SEL button.
            It's normaly used to show contextual options.
        """

        self.cuia_select_action(['B'])

    # Select element in list => it receives an integer parameter!
    def cuia_select(self, params=None):
        """Highlight an item in the list of the current view, without performing its action.

        Category: navigation

        AI Context:
            This only moves the selection. Call SELECT_ACTION afterwards to perform the action of the selected item.
            The item indexes are the positions in the "items" list reported by the "screen_state" websocket feedback.

        Params:
            index (int) [REQUIRED]: Index of the item to highlight.
        """

        try:
            self.get_current_screen_obj().select(params[0])
        except (AttributeError, TypeError):
            pass

    def cuia_keyboard_text(self, params=None):
        """Type text in the on-screen keyboard, replacing the text being edited.

        Category: navigation

        AI Context:
            Only works while the on-screen keyboard is shown (screen "keyboard", opened by actions like
            "Rename chain" or "Save preset"). The "screen_state" feedback reports it as "zyngui_keyboard",
            with the current "text" and its "max_len" (longer text is cut).
            Without "enter", the text is only typed: call it again with enter=1, or BACK to cancel.
            With enter=1 the text is accepted, which performs the action (renames, saves, ...).

        Params:
            text (str) [REQUIRED]: Text to type. Empty string clears it.
            enter (bool): True to press Enter after typing (accept the text). Default False.
        """

        if self.current_screen != "keyboard" or not params:
            logging.warning("KEYBOARD_TEXT: the on-screen keyboard isn't shown")
            return
        enter = len(params) > 1 and str(params[1]).strip().lower() in ("1", "true", "yes", "enter")
        self.screens["keyboard"].set_text(params[0], enter)

    def cuia_mixer(self, params):
        """ Set the specified mixer parameter to a given value.

        Category: mixer

        AI Context:
            This function is used for changing a mixer parameter value in a chain.
            The chain can be specified by an index number. If no chain is specified, pass None to use current active chain.
            Internally, chain indexes are 0-based, but users use 1-base.

        Params:
            chain_index (int) [REQUIRED]: Index of mixer strip in display order. -1 for main mixbus. None for current active chain.
            param_symbol (str) [REQUIRED] enum['level', 'balance', 'gain', 'mute', 'record', 'solo', 'mono', 'pfl', 'ms', 'phase']: The parameter symbol.
            param_value (number or bool) [REQUIRED]: The parameter value. 'level' ranges from 0.0 to 1.0. 'balance' ranges from -1.0 to 1.0. 'gain' ranges from -40 to 40. All the rest are booleans.
        """
        try:
            if params[0] is None:
                chain = self.chain_manager.active_chain
            elif params[0] == -1:
                chain = self.chain_manager.chains[0]
            else:
                chain_id = list(self.chain_manager.chains)[params[0]]
                chain = self.chain_manager.chains[chain_id]
            action = params[1]
            value = params[2]
            chain.zynmixer_proc.controllers_dict[action].set_value(value)
        except Exception as e:
            logging.warning(f"Failed to set mixer - bad params? {params} => {e}")

    # -------------------------------------------------------------------
    # Screen management CUIAs
    # -------------------------------------------------------------------

    def cuia_toggle_screen(self, params=None):
        """Show a view, or close it if it's already shown.

        Category: screens

        Params:
            screen (str) [REQUIRED]: View name, like the "screen" reported by the "screen_state" websocket feedback (mixer, admin, chain_manager, snapshot, zs3, ...).
        """

        if params:
            self.toggle_screen(params[0])

    def cuia_show_screen(self, params=None):
        """Show a view, resetting the view history (BACK won't return to the previous view).

        Category: screens

        Params:
            screen (str) [REQUIRED]: View name, like the "screen" reported by the "screen_state" websocket feedback (mixer, admin, chain_manager, snapshot, zs3, ...).
        """

        if params:
            self.show_screen_reset(params[0])

    def cuia_screen_admin(self, params=None):
        """Show the admin view.

        Category: screens
        """

        self.show_screen("admin")

    def cuia_screen_mixer(self, params=None):
        """Show the mixer view, resetting the view history.

        Category: screens
        """

        self.show_screen_reset("mixer")

    def cuia_screen_chain_manager(self, params=None):
        """Show the chain manager view.

        Category: screens
        """

        self.show_screen("chain_manager")

    def cuia_screen_audio_mixer(self, params=None):
        """Show the audio mixer view.

        Category: screens
        """

        self.show_screen_reset("mixer")

    def cuia_screen_snapshot(self, params=None):
        """Show the snapshots view.

        Category: screens
        """

        self.show_screen("snapshot")

    def cuia_screen_zs3(self, params=None):
        """Show the subsnapshots (ZS3) view.

        Category: screens
        """

        self.screens["zs3"].enable_midi_learn()
        self.show_screen("zs3")

    def cuia_screen_midi_recorder(self, params=None):
        """Show the MIDI recorder/player view.

        Category: screens
        """

        self.show_screen("midi_recorder")

    def cuia_screen_audio_player(self, params=None):
        """Show the global audio player view.

        Category: screens
        """

        self.show_screen("audio_player")

    def cuia_screen_alsa_mixer(self, params=None):
        """Show the audio levels (ALSA levels) view.

        Category: screens
        """

        self.show_screen("alsa_mixer")

    def cuia_screen_audio2midi(self, params=None):
        """Show the audio to MIDI converter controls view: the audio input and MIDI output pages of a channel.

        Category: screens

        Params:
            channel (int, optional): Converter channel, 1 or 2. Defaults to the channel last shown.
        """

        if params:
            try:
                self.state_manager.audio2midi_processor.engine.set_channel(int(params[0]) - 1)
            except (ValueError, TypeError, AttributeError) as e:
                logging.warning(f"Can't set audio to MIDI channel => {e}")
        self.show_screen("audio2midi")

    def cuia_screen_launcher(self, params=None):
        """Show the launcher view.

        Category: screens
        """

        if self.current_screen == "mixer" and self.screens["mixer"].launcher_mode:
            self.show_screen("pated")
        else:
            self.show_screen_reset("launcher")

    def cuia_screen_zynpad(self, params=None):
        """Show the launcher (zynpad) view.

        Category: screens
        """

        self.show_screen("launcher")

    def cuia_screen_pattern_editor(self, params=None):
        """Show the pattern editor view.

        Category: screens
        """

        if self.current_screen == "launcher":
            success = self.screens['launcher'].edit_pad()
        else:
            success = False
        if not success:
            # If active chain is not a MIDI chain (Synth or MIDI FXs that receives a single MIDI channel) ...
            midi_chan = self.chain_manager.get_active_chain().midi_chan
            if midi_chan is None or midi_chan > 15:
                # Set active the first MIDI chain taht receives a single MIDI channel, if any
                midi_chain_ids = self.chain_manager.get_chain_ids_filtered(["synth", "midi"])
                if midi_chain_ids:
                    for chain_id in midi_chain_ids:
                        midi_chan = self.chain_manager.chains[chain_id].midi_chan
                        if midi_chan is not None and midi_chan <= 15:
                            self.chain_manager.set_active_chain_by_id(chain_id)
                            break
            if midi_chan is not None and midi_chan <= 15:
                self.screens['launcher'].edit_pattern()
            else:
                # Can't open pattern editor if no MIDI chain does exist!
                pass

    def cuia_screen_calibrate(self, params=None):
        """Show the touchscreen calibration view.

        Category: display
        """

        self.calibrate_touchscreen()

    def cuia_screen_clean(self, params=None):
        """Lock the touchscreen for 10 seconds, so it can be cleaned.

        Category: display

        AI Context:
            The UI doesn't respond during 10 seconds. Only call it when the user asks for it.
        """

        self.state_manager.start_busy("clean_screen", "Clean screen")
        for i in range(10, 0, -1):
            self.state_manager.set_busy_details(f"Closing in {i}s")
            sleep(1)
        self.state_manager.end_busy("clean_screen")

    def cuia_refresh_screen(self, params=None):
        """Rebuild and redraw the current view.

        Category: display

        Params:
            screen (str): Only refresh if this is the current view. Omit it to refresh any view.
        """

        if params is None or self.current_screen in params:
            self.screens[self.current_screen].build_view()
            with self.screen_lock:
                self.screens[self.current_screen].show()

    # -------------------------------------------------------------------
    # Menu, Chain Control & Options, Bank/Presets:
    # -------------------------------------------------------------------

    def cuia_show_navigation_grid(self, params):
        """Show a grid of buttons, configured by the caller.

        Category: display

        AI Context:
            Intended for key bindings and internal use. The config parameter is a list of button descriptions.

        Params:
            title (str) [REQUIRED]: Title shown in the topbar.
            config (str) [REQUIRED]: List of dictionaries, each one describing a button.
        """

        if params and len(params) >= 2:
            self.screens["grid_sel"].setup(params[0], params[1])
            self.show_screen("grid_sel")

    def cuia_main_menu(self, params=None):
        """Show the main menu.

        Category: screens
        """

        self.show_screen("main_menu")

    def cuia_add_chain(self, params=None):
        """Show add chain menu.

        Category: screens
        """

        pos = self.chain_manager.get_active_chain_index() + 1
        if pos >= len(self.chain_manager.chains):
            pos = len(self.chain_manager.chains) - 1
        self.screens["add_chain"].set_chain_pos(pos)
        self.show_screen("add_chain")

    def cuia_chain_control(self, params=None):
        """Show chain control view.

        Category: screens

        AI Context:
            Without params it shows the active chain. With a chain position it makes that chain
            the active one first: other actions on "the active chain" (CHAIN_OPTIONS, presets,
            notes) then apply to it.

        Params:
            chain (int): Position of the chain in the mixer, 1-based (the "index" in the chain
                list + 1). 0 selects the main chain.
        """

        try:
            # Select chain by index
            index = int(params[0])
            if index == 0:
                chain_id = 0
            else:
                chain_id = self.chain_manager.get_chain_id_by_index(index - 1)
        except:
            chain_id = self.chain_manager.active_chain.chain_id
        try:
            proc = params[1]
        except:
            proc = None
        self.chain_control(chain_id, proc)

    cuia_screen_control = cuia_chain_control

    def cuia_chain_options(self, params=None):
        """Show chain options.

        Category: screens
        """

        if self.is_shown_alsa_mixer() or self.is_shown_audio2midi():
            return
        if self.is_shown_audio_player():
            self.cuia_bank_preset()
            self.cuia_menu()
            return
        try:
            # Select chain by ID
            chain_id = params[0]
            # Select chain by index
            if isinstance(chain_id, int):
                if params[0] == 0:
                    chain_id = 0
                else:
                    chain_id = self.chain_manager.get_chain_id_by_index(params[0] - 1)
        except:
            chain_id = self.chain_manager.active_chain.chain_id

        if chain_id is not None:
            self.screens['chain_options'].set_chain(self.chain_manager.get_chain(chain_id))
            self.show_screen('chain_options')

    cuia_layer_options = cuia_chain_options

    def cuia_menu(self, params=None):
        """Show contextual menu.

        Category: navigation
        """

        show_menu_func = getattr(self.screens[self.current_screen], "show_menu", None)
        if callable(show_menu_func):
            show_menu_func()
            return
        self.show_screen("main_menu")

    def cuia_bank_preset(self, params=None):
        """Show presets selection view.

        Category: screens
        """

        if self.is_shown_alsa_mixer() or self.is_shown_audio2midi():
            return
        if params:
            try:
                self.current_processor = params
                self.chain_manager.get_active_chain().set_current_processor(self.current_processor)
            except:
                logging.error("Can't set processor passed as CUIA parameter!")
        elif not self.is_shown_audio_player():
            self.current_processor = self.chain_manager.get_active_chain().current_processor

        if self.current_screen == 'bank':
            if not self.screens['bank'].browse_back():
                self.close_screen()
        else:
            curproc = self.get_current_processor()
            if curproc:
                if self.current_screen == 'chain_control' and curproc.eng_code == "CL":
                    curproc.engine.request_file()
                elif self.current_screen == 'preset':
                    if not self.screens['preset'].browse_back():
                        bank_list = curproc.get_bank_list()
                        if len(bank_list) > 1:
                            self.replace_screen('bank')
                        else:
                            self.close_screen()
                else:
                    bank_list = curproc.get_bank_list()
                    if len(curproc.preset_list) > 0 and curproc.preset_list[0][0] != '':
                        self.screens['preset'].index = curproc.get_preset_index()
                        self.show_screen('preset')
                        if len(curproc.preset_list) == 0 or curproc.preset_list[0][0] == '':
                            # Handle change of bank name, e.g. via webconf
                            self.replace_screen('bank')
                    elif len(bank_list) > 0 and bank_list[0][0] != '':
                        self.show_screen('bank')
                    else:
                        self.show_screen('preset', hmode=zynthian_gui.SCREEN_HMODE_NONE)
                        self.screens['preset'].show_preset_options()

    cuia_preset = cuia_bank_preset

    def cuia_preset_fav(self, params=None):
        """Show the favorite presets.

        Category: screens
        """

        self.show_favorites()

    # -------------------------------------------------------------------
    # ZS3 management CUIAs:
    # -------------------------------------------------------------------

    def cuia_zs3_save(self, params=None):
        """Save the current state into a subsnapshot (ZS3), overwriting it.

        Category: zs3

        AI Context:
            This overwrites the ZS3. Only call it when the user explicitly asks to save it.

        Params:
            zs3 (int) [REQUIRED]: ZS3 index, as listed in the subsnapshots (ZS3) view. Key bindings may pass a ZS3 id (str) instead.
        """

        if params and len(params) >= 1:
            if isinstance(params[0], int):
                self.state_manager.save_zs3_by_index(params[0])
            else:
                self.state_manager.save_zs3(params[0])

    def cuia_zs3_load(self, params=None):
        """Load a subsnapshot (ZS3).

        Category: zs3

        Params:
            zs3 (int) [REQUIRED]: ZS3 index, as listed in the subsnapshots (ZS3) view. Key bindings may pass a ZS3 id (str) instead.
        """

        if params and len(params) >= 1:
            if isinstance(params[0], int):
                self.state_manager.load_zs3_by_index(params[0])
            else:
                self.state_manager.load_zs3(params[0])

    def cuia_zs3_next(self, params=None):
        """Load the next subsnapshot (ZS3), or the first one if none is loaded.

        Category: zs3

        Params:
            cycle (bool): True to go back to the first ZS3 after the last one.
        """

        if params and len(params) >= 1:
            cycle = bool(params[0])
        else:
            cycle = False
        self.state_manager.load_next_zs3(cycle)

    def cuia_zs3_prev(self, params=None):
        """Load the previous subsnapshot (ZS3).

        Category: zs3

        Params:
            cycle (bool): True to go to the last ZS3 after the first one.
        """

        if params and len(params) >= 1:
            cycle = bool(params[0])
        else:
            cycle = False
        self.state_manager.load_prev_zs3(cycle)

    # -------------------------------------------------------------------
    # MIDI Learn CUIAS:
    # -------------------------------------------------------------------

    def get_midi_learn_screen_obj(self):
        if self.current_screen == "chain_control" and self.screens["chain_control"].subscreen_name == "control":
            return self.screens["chain_control"].subscreen
        elif self.current_screen in ("alsa_mixer", "tempo", "audio2midi", "midi_key_range"):
            return self.screens[self.current_screen]

    def cuia_enable_midi_learn_cc(self, params=None):
        # TODO: Find zctrl
        if params and len(params) > 1:
            self.state_manager.enable_learn_cc(params[0], params[1])

    def cuia_disable_midi_learn_cc(self, params=None):
        """Disable the MIDI CC learning.

        Category: midi
        """

        self.state_manager.disable_learn_cc()

    def cuia_enable_midi_learn_pc(self, params=None):
        """Enable the MIDI program change learning, to bind a program change to a subsnapshot (ZS3).

        Category: midi

        Params:
            zs3_name (str): Name of the ZS3 to bind. Omit it to learn into a new ZS3.
        """

        if params and len(params) > 0:
            self.state_manager.enable_learn_pc(params[0])
        else:
            self.state_manager.enable_learn_pc("")

    def cuia_disable_midi_learn_pc(self, params=None):
        """Disable the MIDI program change learning.

        Category: midi
        """

        self.state_manager.disable_learn_pc()

    def cuia_enable_midi_learn(self, params=None):
        """Enter the MIDI learn mode on the current view.

        Category: midi
        """

        self.state_manager.set_midi_learn(True)
        try:
            self.get_midi_learn_screen_obj().enter_midi_learn()
        except:
            pass

    def cuia_disable_midi_learn(self, params=None):
        """Leave the MIDI learn mode.

        Category: midi
        """

        self.state_manager.set_midi_learn(False)
        try:
            self.get_midi_learn_screen_obj().exit_midi_learn()
        except:
            pass

    def cuia_toggle_midi_learn(self, params=None):
        """Toggle the MIDI learn mode on the current view.

        Category: midi
        """

        try:
            state = self.get_midi_learn_screen_obj().toggle_midi_learn()
            self.state_manager.set_midi_learn(state)
        except:
            if self.state_manager.midi_learn_state:
                self.cuia_disable_midi_learn(params)
            else:
                self.cuia_enable_midi_learn(params)

    def cuia_action_midi_unlearn(self, params=None):
        """Remove the MIDI bindings (MIDI learn) of the current view's selection.

        Category: midi

        AI Context:
            MIDI bindings are lost. Only call it when the user explicitly asks for it.
        """

        try:
            self.get_midi_learn_screen_obj().midi_unlearn_action()
        except (AttributeError, TypeError):
            pass

    # Learn control options
    def cuia_midi_learn_control_options(self, params=None):
        """Show the options (MIDI learn, unlearn, ...) of a controller of the current view.

        Category: midi

        Params:
            index (int) [REQUIRED]: Controller index on the view (0-3).
        """

        scrobj = self.get_midi_learn_screen_obj()
        if scrobj and params and len(params) > 0:
            scrobj.controller_options(params[0])

    # Learn control
    def cuia_midi_learn_control(self, params=None):
        """Start MIDI learning for a controller of the current view: the next MIDI CC received is bound to it.

        Category: midi

        Params:
            index (int) [REQUIRED]: Controller index on the view (0-3).
        """

        scrobj = self.get_midi_learn_screen_obj()
        if scrobj and params and len(params) > 0:
            scrobj.midi_learn(params[0])

    # Unlearn control
    def cuia_midi_unlearn_control(self, params=None):
        """Remove the MIDI bindings of a controller of the current view.

        Category: midi

        AI Context:
            MIDI bindings are lost. Only call it when the user explicitly asks for it.

        Params:
            index (int): Controller index on the view (0-3). Omit it to unlearn the controller being learned.
        """

        scrobj = self.get_midi_learn_screen_obj()
        if scrobj:
            if params and len(params) > 0:
                self.midi_learn_zctrl = scrobj.get_zcontroller(params[0])
            # if not parameter, unlearn selected learning control
            if self.midi_learn_zctrl:
                scrobj.midi_unlearn_action()

    # Unlearn all mixer controls
    def cuia_midi_unlearn_mixer(self, params=None):
        """Remove the MIDI bindings of all the mixer controls.

        Category: midi

        AI Context:
            MIDI bindings are lost. Only call it when the user explicitly asks for it.
        """

        for chain in self.chain_manager.chains.values():
            if chain.zynmixer_proc:
                self.chain_manager.clean_midi_binding(chain.zynmixer_proc)

    def cuia_midi_unlearn_node(self, params=None):
        if params and len(params) > 1:
            self.chain_manager.clear_midi_binding([params[0], params[1]])

    def cuia_midi_unlearn_chain(self, params=None):
        """Remove all the MIDI bindings of a chain.

        Category: midi

        AI Context:
            MIDI bindings are lost. Only call it when the user explicitly asks for it.

        Params:
            chain_id (int): Chain id. Omit it for the active chain.
        """

        if params and len(params) > 0:
            self.chain_manager.clean_midi_binding(params[0])
        else:
            self.chain_manager.clean_midi_binding(self.chain_manager.active_chain.chain_id)

    # -------------------------------------------------------------------
    # Z2 knob touch
    # -------------------------------------------------------------------
    def cuia_z2_zynpot_touch(self, params=None):
        """Touch an encoder (Z2 hardware). While MIDI learning, it selects the controller to learn.

        Category: navigation

        Params:
            index (int) [REQUIRED]: Encoder index (0-3).
        """

        if params and len(params) > 0:
            try:
                self.screens[self.current_screen].zctrl_touch(params[0])
            except AttributeError:
                pass
                # TODO: Should all screens be derived from base?

    # -------------------------------------------------------------------
    # V5 knob's switch action defaults
    # -------------------------------------------------------------------
    def cuia_v5_zynpot_switch(self, params):
        """Push an encoder's switch (V5 hardware).

        Category: navigation

        Params:
            index (int) [REQUIRED]: Encoder index (0-3).
            action (str) [REQUIRED] enum['S', 'B', 'L']: 'S' -> short push, 'B' -> bold push, 'L' -> long push.
        """

        try:
            if self.get_current_screen_obj().cuia_v5_zynpot_switch(params):
                return True
        except:
            pass
        try:
            i = params[0]
            t = params[1].upper()
        except:
            logging.error("Wrong parameters!")
            return
        if t == "L":
            if self.state_manager.zctrl_x and self.state_manager.zctrl_y:
                self.show_screen("control_xy")
        elif i == 3:
            if t == 'S':
                self.zynswitch_short(i)
            elif t == 'B':
                self.zynswitch_bold(i)

    # -------------------------------------------------------------------
    # MIDI CUIAs
    # -------------------------------------------------------------------

    def cuia_program_change(self, params=None):
        """Send a MIDI program change.

        Category: midi

        Params:
            program (str) [REQUIRED]: Program number (0-127), or "+"/"-" for the next/previous program.
            chan (int): MIDI channel (0-15). Omit it for the active chain's channel.
        """

        if params and len(params) > 0:
            if len(params) > 1:
                chan = int(params[1])
            else:
                try:
                    chan = int(self.chain_manager.get_active_chain().midi_chan)
                    if chan >= 16:
                        chan = 0
                except:
                    chan = 0
            if params[0] == "+":
                pgm = self.prog_change[chan] + 1
            elif params[0] == "-":
                pgm = self.prog_change[chan] - 1
            else:
                pgm = int(params[0])
            if 0 <= chan < 16 and 0 <= pgm < 128:
                lib_zyncore.write_zynmidi_program_change(chan, pgm)
                self.prog_change[chan] = pgm

    def cuia_zyn_cc(self, params=None):
        """Send a MIDI CC message.

        Category: midi

        AI Context:
            Intended for key bindings: when the last parameter is 'R' (key released), the release value is sent.

        Params:
            chan (int) [REQUIRED]: MIDI channel (0-15).
            cc (int) [REQUIRED]: CC number (0-127).
            value (int) [REQUIRED]: CC value (0-127).
        """

        if params and len(params) > 2:
            chan = int(params[0])
            cc = int(params[1])
            if params[-1] == 'R':
                if len(params) > 3:
                    lib_zyncore.write_zynmidi_ccontrol_change(chan, cc, int(params[3]))
            else:
                lib_zyncore.write_zynmidi_ccontrol_change(chan, cc, int(params[2]))

    # -------------------------------------------------------------------
    # Common methods to control views derived from zynthian_gui_base
    # -------------------------------------------------------------------
    def cuia_show_cursor(self, params=None):
        """Show the mouse cursor.

        Category: display
        """

        try:
            zynthian_gui_config.top.config(cursor="arrow")
        except (AttributeError, TypeError):
            pass

    def cuia_hide_cursor(self, params=None):
        """Hide the mouse cursor.

        Category: display
        """

        try:
            zynthian_gui_config.top.config(cursor="none")
        except (AttributeError, TypeError):
            pass

    def cuia_show_topbar(self, params=None):
        """Show the topbar of the current view.

        Category: display
        """

        try:
            self.screens[self.current_screen].show_topbar(True)
        except (AttributeError, TypeError):
            pass

    def cuia_hide_topbar(self, params=None):
        """Hide the topbar of the current view.

        Category: display
        """

        try:
            self.screens[self.current_screen].show_topbar(False)
        except (AttributeError, TypeError):
            pass

    def cuia_show_sidebar(self, params=None):
        """Show the sidebar (controllers) of the current view.

        Category: display
        """

        try:
            self.screens[self.current_screen].show_sidebar(True)
            zynsigman.send_queued(zynsigman.S_GUI, zynsigman.SS_GUI_SHOW_SIDEBAR, shown=True)
        except (AttributeError, TypeError):
            pass

    def cuia_hide_sidebar(self, params=None):
        """Hide the sidebar (controllers) of the current view.

        Category: display
        """

        try:
            self.screens[self.current_screen].show_sidebar(False)
            zynsigman.send_queued(zynsigman.S_GUI, zynsigman.SS_GUI_SHOW_SIDEBAR, shown=False)
        except (AttributeError, TypeError):
            pass

    def cuia_toggle_sidebar(self, params=None):
        """Toggle the sidebar (controllers) of the current view.

        Category: display
        """

        try:
            show = not self.screens[self.current_screen].sidebar_shown
            self.screens[self.current_screen].show_sidebar(show)
            zynsigman.send_queued(zynsigman.S_GUI, zynsigman.SS_GUI_SHOW_SIDEBAR, shown=show)
        except (AttributeError, TypeError):
            pass

    # -------------------------------------------------------------------
    # Zynaptik config CUIAs (CV/gate, etc.)
    # -------------------------------------------------------------------

    def cuia_zynaptik_cvin_set_volts_octave(self, params):
        """Set the volts per octave of the zynaptik CV inputs.

        Category: hardware

        Params:
            volts (number) [REQUIRED]: Volts per octave.
        """

        try:
            lib_zyncore.zynaptik_cvin_set_volts_octave(float(params[0]))
        except Exception as err:
            logging.debug(err)

    def cuia_zynaptik_cvin_set_note0(self, params):
        """Set the MIDI note of the zynaptik CV inputs for 0 volts.

        Category: hardware

        Params:
            note (int) [REQUIRED]: MIDI note number (0-127).
        """

        try:
            lib_zyncore.zynaptik_cvin_set_note0(int(params[0]))
        except Exception as err:
            logging.debug(err)

    def cuia_zynaptik_cvout_set_volts_octave(self, params):
        """Set the volts per octave of the zynaptik CV outputs.

        Category: hardware

        Params:
            volts (number) [REQUIRED]: Volts per octave.
        """

        try:
            lib_zyncore.zynaptik_cvout_set_volts_octave(float(params[0]))
        except Exception as err:
            logging.debug(err)

    def cuia_zynaptik_cvout_set_note0(self, params):
        """Set the MIDI note of the zynaptik CV outputs for 0 volts.

        Category: hardware

        Params:
            note (int) [REQUIRED]: MIDI note number (0-127).
        """

        try:
            lib_zyncore.zynaptik_cvout_set_note0(int(params[0]))
        except Exception as err:
            logging.debug(err)

    # -------------------------------------------------------------------
    # Zynseq CUIAs (patterns)
    # -------------------------------------------------------------------

    def cuia_set_pattern_json(self, params):
        """Set pattern data from a json string.

        Category: hardware

        Params:
            patnum (int) [REQUIRED]: Pattern number.
            json (str) [REQUIRED]: Pattern data in json format (zynlibs/zynseq/pattern.schema.json)
        """

        try:
            self.state_manager.zynseq.set_pattern_json(params[0], params[1])
        except Exception as err:
            logging.debug(err)

    # -------------------------------------------------------------------
    # CUIA backend API - TODO: Move to non-gui api
    # -------------------------------------------------------------------

    def cuia_api(self, params):
        """Access the backend API.

        Category: system

        Params:
            api (str): Which api to access: "sm" for state manager, "cm" for chain manager.
            method (str): Name of method to call.
            method_params: Any further entries are passed positionally to the method.
        """

        try:
            api, method, *params = params
            match api:
                case "sm":
                    fn = getattr(self.state_manager, method)
                case "cm":
                    fn = getattr(self.chain_manager, method)
                case _:
                    return
            fn(*params)
        except Exception as err:
             logging.debug(err)

    # -------------------------------------------------------------------
    # Zynswitch Event Management
    # -------------------------------------------------------------------

    def screen_wants_short_bold(self, cuia):
        """True if the current screen wants the short and bold pushes of the switches whose push action is cuia

        The push action is triggered when the switch is pressed and auto-repeats while it is held, so it can't
        tell a short from a bold push. A screen that needs them lists the CUIA in its short_bold_cuias attribute
        (a tuple of lower case names): the push action (and its auto-repeat) is bypassed, and the CUIA is called
        when the switch is released, with the parameter "S" (short), "B" (bold) or "L" (long). In the control
        view UP/DOWN long push move across the processors of the chain (handled before the widget).
        """
        cuias = getattr(self.get_current_screen_obj(), "short_bold_cuias", None)
        return bool(cuias) and cuia.split(" ", 1)[0].lower() in cuias

    def custom_switch_ui_action(self, i, t):
        action_config = zynthian_gui_config.custom_switch_ui_actions[i]
        if not action_config:
            return

        push_cuia = action_config.get("P")
        if push_cuia and self.screen_wants_short_bold(push_cuia):
            if t == "P":
                return      # Not handled: it is done on release, without auto-repeat
            if t in ("S", "B", "L"):
                self.callable_ui_action_params(f"{push_cuia.split(' ', 1)[0]} {t}")
                return True

        if t == "S" and self.check_current_screen_switch(action_config):
            cuia = action_config['B']
            if cuia:
                self.callable_ui_action_params(cuia)
                return

        if self.get_alt_mode():
            at = "A" + t
            if at in action_config:
                cuia = action_config[at]
                if cuia:
                    self.callable_ui_action_params(cuia)
                    return

        if t in action_config:
            cuia = action_config[t]
            if cuia:
                self.callable_ui_action_params(cuia)
                return True

    # Get the current workflow name by analyzing screen history
    def get_current_workflow(self):
        # [workflow base screen list, workflow allowed subscreens]
        workflows = {
            "menu": [["main_menu", "grid_sel"], []],
            "add_chain": [["add_chain"], ["engine", "midi_chan"]],
            "chain_manager": [["chain_manager"], ["chain_options", "midi_chan", "midi_cc", "midi_key_range", "midi_config", "processor_options", "audio_in", "audio_out"]],
            "admin": [["admin"], ["wifi", "bluetooth", "brightness_config", "touchscreen_calibration", "cv_config"]],
            "bank_preset": [["bank", "preset"], []],
            "chain_control": [["chain_control"], ["processor_options", "file_selector", "midi_cc_range", "midi_cc_single"]],
            "audio_player": [["audio_player"], ["midi_cc_range", "midi_cc_single"]],
            "alsa_mixer": [["alsa_mixer"], ["midi_cc_range", "midi_cc_single"]],
            "tempo": [["tempo"], ["midi_cc_range", "midi_cc_single"]],
            "audio2midi": [["audio2midi"], ["midi_cc_range", "midi_cc_single"]],
            "pated": [["pattern_editor", "pated_cc"], ["midi_prog"]],
            "snapshot": [["snapshot"], []],
            "zs3": [["zs3"], []]
        }

        sh = self.screen_history + [self.current_screen]

        # Look for a wokflow base screen in the screen history, including current screen
        def get_wf():
            i = len(sh) - 1
            while i >= 0:
                for wf, wfcfg in workflows.items():
                    if sh[i] in wfcfg[0]:
                        return [i, wf, wfcfg]
                i -= 1
            return None

        # Confirm next screens in history are allowed screens for this workflow
        wf_info = get_wf()
        if wf_info:
            i, wf, wfcfg = wf_info
            subscreens = ["option", "confirm", "keyboard"] + wfcfg[1]
            i += 1
            while (i < len(sh)):
                if sh[i] not in subscreens:
                    return None
                i += 1

            return wf
        return None

    def check_current_screen_switch(self, action_config):
        # BIG ÑAPA!!
        if action_config['B'] and action_config['B'].lower() == 'bank_preset' and self.current_screen in ("bank", "preset", "audio_player"):
            return True
        # if self.is_current_workflow_menu():
        if action_config['S']:
            short_action = action_config['S'].lower()
            if short_action.endswith(self.current_screen):
                return True
            if short_action == "menu" and self.current_screen in ("main_menu", "chain_manager"):
                return True
        return False

    def toggle_pated(self):
        if self.current_screen == "pated_cc":
            pated_screen = "pattern_editor"
        elif self.current_screen == "pattern_editor":
            pated_screen = "pated_cc"
        else:
            return
        cur_pated = self.get_current_screen_obj()
        pated = self.screens[pated_screen]

        pated.refresh_sequence_info()
        pated.load_pattern(cur_pated.pattern)

        #pated_obj.bank = cur_pated_obj.bank
        #pated_obj.sequence = cur_pated_obj.sequence
        #pated_obj.load_pattern(cur_pated_obj.pattern)
        #pated_obj.channel = cur_pated_obj.channel

        logging.debug(f"Opening {pated_screen}...")
        self.show_screen(pated_screen, self.SCREEN_HMODE_REPLACE)

    # -------------------------------------------------------------------
    # Switches
    # -------------------------------------------------------------------

    # Init Standard Zynswitches
    def zynswitches_init(self):
        logging.info(f"INIT {zynthian_gui_config.num_zynswitches} ZYNSWITCHES ...")
        self.dtsw = [datetime.now()] * zynthian_gui_config.num_zynswitches

    # Initialize custom switches, analog I/O, TOF sensors, etc.
    def zynswitches_midi_setup(self, current_chan=None):
        if current_chan is None:
            curproc = self.get_current_processor()
            if curproc:
                current_chan = curproc.midi_chan
        self.wiring_midi_setup(current_chan)

    def get_zynswitch_pr_state(self, i):
        if zynthian_gui_config.num_zynpots == 0:
            return 0
        try:
            zpi = zynthian_gui_config.zynpot2switch.index(i)
            return self.zynpot_pr_state[zpi]
        except:
            return 0

    def zynswitch_disable_autolong(self):
        self.zynswitch_autolong_disabled = True

    def zynswitch_enable_autolong(self):
        self.zynswitch_autolong_disabled = False

    def zynswitches(self):
        """Process physical switch triggers"""

        i = 0
        while i <= zynthian_gui_config.last_zynswitch_index:
            try:
                if i >= 4 and not zynthian_gui_config.custom_switch_ui_actions[i - 4]:
                    i += 1
                    continue
            except:
                i += 1
                continue
            # Increase the long push time limit when auto-long push is disabled or push-rotating
            if self.zynswitch_autolong_disabled or self.get_zynswitch_pr_state(i) > 1:
                zs_long_us = 20 * 1000000
            else:
                zs_long_us = zynthian_gui_config.zynswitch_long_us
            # dtus is 0 if switched pressed, dur of last press or -1 if already processed
            dtus = lib_zyncore.get_zynswitch(i, zs_long_us)
            if dtus >= 0:
                #logging.debug(f"ZYNSWITCH {i}: DTUS={dtus}, AUTOLONG-PUSH TIME LIMIT => {zs_long_us}")
                self.cuia_queue.put_nowait(("zynswitch", (i, self.zynswitch_timing(dtus))))
            i += 1

    def zynswitch_timing(self, dtus):
        """Get action based on switch held time

        dtus : Duration switch has been pressed
        Return : Letter indicating the action to take
        # TODO: Does not support Release which means that press and hold expires when Long press is reached
        """
        if dtus == 0:
            return "P"
        elif dtus > zynthian_gui_config.zynswitch_long_us:
            return "L"
        elif dtus > zynthian_gui_config.zynswitch_bold_us:
            return "B"
        elif dtus > 0:
            return "S"

    def zynswitch_push(self, i):
        self.state_manager.set_event_flag()

        if callable(getattr(self.screens[self.current_screen], "switch", None)):
            if self.screens[self.current_screen].switch(i, 'P'):
                return True

        # Standard 4 ZynSwitches
        if 0 <= i <= 3:
            pass
        # Custom ZynSwitches
        elif i >= 4:
            # logging.debug('Push Switch ' + str(i))
            return self.custom_switch_ui_action(i - 4, "P")

    def zynswitch_long(self, i):
        logging.debug('Looooooooong Switch '+str(i))

        if callable(getattr(self.screens[self.current_screen], "switch", None)):
            if self.screens[self.current_screen].switch(i, 'L'):
                return True

        # Standard 4 ZynSwitches
        if i == 0:
            self.cuia_help()
            return True

        elif i == 1:
            self.cuia_power()
            return True

        elif i == 2:
            self.cuia_screen_snapshot()
            return True

        elif i == 3:
            self.cuia_all_sounds_off()
            return True

        # Custom ZynSwitches
        elif i >= 4:
            return self.custom_switch_ui_action(i-4, "L")

    def zynswitch_bold(self, i):
        logging.debug('Bold Switch '+str(i))

        if callable(getattr(self.screens[self.current_screen], "switch", None)):
            if self.screens[self.current_screen].switch(i, 'B'):
                return True

        # Default actions for the 4 standard ZynSwitches
        if i == 0:
            self.show_screen('chain_manager')
            return True

        elif i == 1:
            try:
                self.screens[self.current_screen].disable_param_editor()
            except:
                pass
            #self.zyngui.show_screen("main_menu")
            self.show_screen_reset('root')
            return True

        elif i == 2:
            if self.current_screen == 'zs3':
                self.cuia_screen_snapshot()
            else:
                self.cuia_screen_zs3()
            return True

        elif i == 3:
            self.screens[self.current_screen].switch_select('B')
            return True

        # Custom ZynSwitches
        elif i >= 4:
            return self.custom_switch_ui_action(i - 4, "B")

    def zynswitch_short(self, i):
        logging.debug('Short Switch ' + str(i))

        if callable(getattr(self.screens[self.current_screen], "switch", None)):
            if self.screens[self.current_screen].switch(i, 'S'):
                return True

        # Default actions for the standard 4 ZynSwitches
        if i == 0:
            # self.cuia_menu()
            return True

        elif i == 1:
            self.back_screen()
            return True

        elif i == 2:
            self.cuia_toggle_midi_learn()
            return True

        elif i == 3:
            self.screens[self.current_screen].switch_select('S')
            return True

        # Custom ZynSwitches
        elif i >= 4:
            return self.custom_switch_ui_action(i - 4, "S")

    # ------------------------------------------------------------------
    # Defered Events
    # ------------------------------------------------------------------

    def zynswitch_defered(self, t, i):
        self.cuia_queue.put_nowait(("zynswitch", (i, t)))

    def after_idle(self, func, *args):
        zynthian_gui_config.top.after_idle(func, *args)

    # ------------------------------------------------------------------
    # Read Physical Zynswitches
    # ------------------------------------------------------------------

    def zynswitch_read(self):
        # TODO: Block control when busy but avoid ui lock-up
        # if self.state_manager.is_busy():
        # return

        # Read Zynswitches
        try:
            self.zynswitches()
        except Exception as err:
            # logging.exception(err)
            logging.exception(traceback.format_exc())

    # ------------------------------------------------------------------
    # Signal processing
    # ------------------------------------------------------------------

    def register_signals(self):
        zynsigman.register(zynsigman.S_MIDI, zynsigman.SS_MIDI_NOTE_ON, self.cb_midi_note_on)
        zynsigman.register(zynsigman.S_MIDI, zynsigman.SS_MIDI_NOTE_OFF, self.cb_midi_note_off)
        zynsigman.register_queued(zynsigman.S_GUI, zynsigman.SS_GUI_SHOW_FILE_SELECTOR, self.cb_show_file_selector)
        zynsigman.register_queued(zynsigman.S_GUI, zynsigman.SS_GUI_SHOW_MESSAGE, self.cb_show_message)
        zynsigman.register_queued(zynsigman.S_CHAIN_MAN, zynsigman.SS_SET_ACTIVE_CHAIN, self.cb_set_active_chain)
        if self.wsleds:
            zynsigman.register(zynsigman.S_STEPSEQ, zynsigman.SS_SEQ_BEAT, self.wsleds.beat_cb)
            zynsigman.register(zynsigman.S_STEPSEQ, zynsigman.SS_SEQ_METRO, self.wsleds.metro_cb)
        if self.wsleds_v5touch:
            zynsigman.register(zynsigman.S_STEPSEQ, zynsigman.SS_SEQ_BEAT, self.wsleds_v5touch.beat_cb)
            zynsigman.register(zynsigman.S_STEPSEQ, zynsigman.SS_SEQ_METRO, self.wsleds_v5touch.metro_cb)

    def unregister_signals(self):
        zynsigman.unregister(zynsigman.S_MIDI, zynsigman.SS_MIDI_NOTE_ON, self.cb_midi_note_on)
        zynsigman.unregister(zynsigman.S_MIDI, zynsigman.SS_MIDI_NOTE_OFF, self.cb_midi_note_off)
        zynsigman.unregister(zynsigman.S_GUI, zynsigman.SS_GUI_SHOW_FILE_SELECTOR, self.cb_show_file_selector)
        zynsigman.unregister(zynsigman.S_GUI, zynsigman.SS_GUI_SHOW_MESSAGE, self.cb_show_message)
        zynsigman.unregister(zynsigman.S_CHAIN_MAN, zynsigman.SS_SET_ACTIVE_CHAIN, self.cb_set_active_chain)
        if self.wsleds:
            zynsigman.unregister(zynsigman.S_STEPSEQ, zynsigman.SS_SEQ_BEAT, self.wsleds.beat_cb)
            zynsigman.unregister(zynsigman.S_STEPSEQ, zynsigman.SS_SEQ_METRO, self.wsleds.metro_cb)
        if self.wsleds_v5touch:
            zynsigman.unregister(zynsigman.S_STEPSEQ, zynsigman.SS_SEQ_BEAT, self.wsleds_v5touch.beat_cb)
            zynsigman.unregister(zynsigman.S_STEPSEQ, zynsigman.SS_SEQ_METRO, self.wsleds_v5touch.metro_cb)

    def cb_midi_note_on(self, izmip, chan, note, vel):
        """Handle MIDI_NOTE_ON signal

        izmip : MIDI input device index
        chan : MIDI channel
        note : Note number
        vel : Velocity value
        """

        # Pattern recording
        if self.current_screen == 'pattern_editor':
            self.screens['pattern_editor'].midi_note_on(note)
        # Preload preset (note-on)
        # => By default using delayed pre-load
        #    but this is customized for soundfont engines
        elif self.current_screen == 'preset':
            self.screens['preset'].midi_note_on(izmip, chan)
        # Note Range Learn
        elif self.current_screen == 'midi_key_range':
            if self.state_manager.midi_learn_state:
                self.screens['midi_key_range'].learn_note_range(note)
        # Channel activity
        elif self.current_screen == 'midi_chan':
            self.screens['midi_chan'].midi_chan_activity(chan)

    def cb_midi_note_off(self, izmip, chan, note, vel):
        """Handle MIDI_NOTE_OFF signal

        izmip : MIDI input device index
        chan : MIDI channel
        note : Note number
        vel : Velocity value
        """

        # Pattern recording
        if self.current_screen == 'pattern_editor':
            self.screens['pattern_editor'].midi_note_off(note)

    def cb_show_file_selector(self, cb_func, fexts=None, dirnames=None, path=None, preload=False):
        # Called from the signal queue thread: change screen in the Tk thread
        self.after_idle(self.show_file_selector, cb_func, fexts, dirnames, path, preload)

    def show_file_selector(self, cb_func, fexts=None, dirnames=None, path=None, preload=False):
        self.screens["file_selector"].config(cb_func, fexts=fexts, dirnames=dirnames, path=path, preload=preload)
        self.show_screen("file_selector")

    def cb_set_active_chain(self, active_chain_id):
        active_chain = self.chain_manager.get_active_chain()
        if active_chain:
            self.zynswitches_midi_setup(active_chain.midi_chan)

    def cb_show_message(self, message):
        try:
            self.get_current_screen_obj().set_title(message, None, None, 1)
        except Exception as e:
            logging.error(f"Can't show GUI message => {e}")

    # ------------------------------------------------------------------
    # Zynpot Thread
    # ------------------------------------------------------------------

    def start_zynpot_thread(self):
        self.zynpot_thread = Thread(target=self.zynpot_thread_task, args=())
        self.zynpot_thread.name = "zynpot"
        self.zynpot_thread.daemon = True  # thread dies with the program
        self.zynpot_thread.start()

    def zynpot_thread_task(self):
        while not self.exit_flag:
            self.zynpot_event.wait()
            self.zynpot_event.clear()
            for i in range(0, zynthian_gui_config.num_zynpots):
                if self.zynpot_dval[i] != 0:
                    try:
                        self.zynpot_lock.acquire()
                        dval = self.zynpot_dval[i]
                        self.zynpot_dval[i] = 0
                        self.zynpot_lock.release()
                        self.screens[self.current_screen].zynpot_cb(i, dval)
                        self.state_manager.set_event_flag()
                        if self.capture_log:
                            self.write_capture_log("ZYNPOT:{},{}".format(i, dval))
                    except Exception as err:
                        pass  # Some screens don't use controllers
                        logging.exception(err)

    # ------------------------------------------------------------------
    # Control Thread
    # ------------------------------------------------------------------

    def start_control_thread(self):
        self.control_thread = Thread(target=self.control_thread_task, args=())
        self.control_thread.name = "Control"
        self.control_thread.daemon = True  # thread dies with the program
        self.control_thread.start()

    def control_thread_task(self):
        j = 0
        while not self.exit_flag:
            # Read zynswitches & OSC events
            self.zynswitch_read()
            self.osc_receive()

            # Every 10 cycles...
            if j > 10:
                j = 0
                # Power Save Check
                self.state_manager.power_save_check()
                self.power_save_feedback()
            else:
                j += 1

            # Wait a little bit...
            sleep(0.01)

        # End Thread task
        self.osc_end()


    def plot_zctrls_task(self):
        # Refresh GUI Controllers, Widgets & DPM
        screen_obj = self.get_current_screen_obj()
        if screen_obj:
            plot_zctrls_func = getattr(screen_obj, "plot_zctrls", None)
            if plot_zctrls_func:
                try:
                    plot_zctrls_func()
                except Exception as e:
                    logging.error(e)
            # Refresh DPM meters here to share process in main thread
            if not self.state_manager.power_save_mode:
                refresh_dpm_func = getattr(screen_obj, "refresh_dpm", None)
                if refresh_dpm_func:
                    try:
                        refresh_dpm_func()
                    except Exception as e:
                        logging.error(e)

        if not self.exit_flag:
            zynthian_gui_config.top.after(32, self.plot_zctrls_task)

    # ------------------------------------------------------------------
    # Touch event management
    # ------------------------------------------------------------------

    def cb_touch(self, event):
        # logging.debug("CB EVENT TOUCH!!!")
        if self.capture_log:
            self.touch += 1
            self.write_capture_log(f"TOUCH:{event.x},{event.y}")
        if self.state_manager.power_save_mode:
            self.state_manager.set_event_flag()
            self.ignore_next_touch_release = True
            return "break"
        self.state_manager.set_event_flag()
        if self.multitouch.detect:
            self.multitouch.open_device()
            return "break"

    def cb_touch_release(self, event):
        # logging.debug("CB EVENT TOUCH RELEASE!!!")
        if self.capture_log and self.touch:
            self.touch -= 1
            self.write_capture_log(f"RELEASE:{event.x},{event.y}")
        self.state_manager.set_event_flag()
        if self.ignore_next_touch_release:
            # logging.debug("IGNORING EVENT TOUCH RELEASE!!!")
            self.ignore_next_touch_release = False
            return "break"

    # ------------------------------------------------------------------
    # "Busy" Animated Icon Thread
    # ------------------------------------------------------------------

    def start_busy_thread(self):
        self.busy_thread = Thread(target=self.busy_thread_task, args=())
        self.busy_thread.name = "Busy"
        self.busy_thread.daemon = True  # thread dies with the program
        self.busy_thread.start()
        # logging.debug(f"START BUSY {self.busy_thread}")

    def busy_thread_task(self):
        busy_timeout = 0
        busy_warn_time = 300
        while not self.exit_flag:
            # Software update running: its progress screen must stay. No busy screens.
            # (Not during UI startup: the startup loading screen works as usual)
            if self.startup_done and (self.current_screen == "update_progress" or update_running()):
                busy_timeout = 0
                sleep(0.1)
                continue
            if self.state_manager.is_busy() and (monotonic() - self.state_manager.busy_ts) > 0.1 :
                busy_timeout += 1
                self.request_busy_screen_update()
            else:
                busy_timeout = 0
                if self.current_screen == "loading":
                    self.request_busy_screen_update()

            try:
                if self.current_screen:
                    self.screens[self.current_screen].refresh_loading()
            except Exception as err:
                logging.error(f"refresh_loading() on screen '{self.current_screen}' => {err}")

            if busy_timeout == busy_warn_time:
                logging.warning(f"Clients have been busy for longer than {int(busy_warn_time / 10)}s: {self.state_manager.busy}")

            sleep(0.1)

    def request_busy_screen_update(self):
        """Ask the main (Tk) thread to show, update or close the loading screen (see busy_screen_update)"""

        if not self.busy_screen_pending:
            self.busy_screen_pending = True
            self.after_idle(self.busy_screen_update)

    def busy_screen_update(self):
        """Show, update or close the loading screen to match the busy state.

        Runs in the main (Tk) thread, so the busy thread doesn't make Tk calls for it.
        It must not block on screen_lock: as an idle callback it may run inside a Tk call
        (e.g. update_idletasks) of a thread that holds screen_lock, which would then wait forever
        for its call to return. If the lock is taken, it is retried later instead.
        """

        if not self.screen_lock.acquire(blocking=False):
            # Still pending: request_busy_screen_update() doesn't queue another one meanwhile
            self.busy_screen_pending = True
            self.after(50, self.busy_screen_update)
            return
        self.busy_screen_pending = False
        try:
            # Checked under the lock: busy may have ended and another screen shown meanwhile
            if self.state_manager.is_busy():
                busy_message = self.state_manager.get_busy_message()
                busy_details = self.state_manager.get_busy_details()
                # Show loading screen if busy and busy message
                if self.current_screen != "loading":
                    if busy_message:
                        self.show_loading(busy_message, busy_details)
                    return
                busy_error = self.state_manager.get_busy_error()
                if busy_error:
                    self.screens['loading'].set_error(busy_error)
                else:
                    busy_warning = self.state_manager.get_busy_warning()
                    if busy_warning:
                        self.screens['loading'].set_warning(busy_warning)
                    else:
                        busy_success = self.state_manager.get_busy_success()
                        if busy_success:
                            self.screens['loading'].set_success(busy_success)
                        elif busy_message:
                            self.screens['loading'].set_title(busy_message)
                if busy_details:
                    self.screens['loading'].set_details(busy_details)
            elif self.current_screen == "loading":
                # Another thread may have shown a new screen after ending busy (e.g. alsa_mixer from audio_in):
                # only the loading screen is closed.
                self.close_screen("loading")
        finally:
            self.screen_lock.release()

    def wait_close_loading(self, time=0):
        # The main thread shows and closes the loading screen: it can't wait for that
        if zynthian_mainloop_lock.in_main_thread():
            return
        while self.current_screen == "loading":
            sleep(0.05)
        if time > 0:
            dt = time - (monotonic() - self.state_manager.busy_ts)
            if dt > 0:
                sleep(dt)

    def wait_show_loading(self, time=0):
        # The main thread shows and closes the loading screen: it can't wait for that
        if zynthian_mainloop_lock.in_main_thread():
            return
        while self.current_screen != "loading":
            sleep(0.05)
        if time > 0:
            dt = time - (monotonic() - self.state_manager.busy_ts)
            if dt > 0:
                sleep(dt)

    # ------------------------------------------------------------------
    # Status Refresh Thread
    # ------------------------------------------------------------------

    def start_status_thread(self):
        self.status_thread = Thread(target=self.status_thread_task, args=())
        self.status_thread.name = "Status"
        self.status_thread.daemon = True  # thread dies with the program
        self.status_thread.start()

    def status_thread_task(self):
        while not self.exit_flag:
            # When in power save mode:
            # + Make LED refresh faster so the fading effect looks smooth
            # + Don't need to refresh status info because it's not shown
            if self.state_manager.power_save_mode:
                if self.wsleds:
                    self.wsleds.update()
                sleep(0.05)
            else:
                self.refresh_status()
                if self.wsleds:
                    self.wsleds.update()
                if self.wsleds_v5touch:
                    self.wsleds_v5touch.update()
                sleep(0.2)

    def refresh_status(self):
        # Refresh on-screen status
        try:
            self.screens[self.current_screen].refresh_status()
        except AttributeError:
            pass
        except Exception as e:
            logging.exception(traceback.format_exc())

    # ------------------------------------------------------------------
    # CUIA Thread
    # ------------------------------------------------------------------

    def start_cuia_thread(self):
        self.cuia_thread = Thread(target=self.task_cuia_thread, args=())
        self.cuia_thread.name = "CUIA"
        self.cuia_thread.daemon = True  # thread dies with the program
        self.cuia_thread.start()

    def task_cuia_thread(self):
        """Thread task to handle CUIA events

        Events are passed via cuia_queue and may be a space separated list:'cuia, param, param...' or list: [cuia, [params]]
        """

        zynswitch_cuia_ts = [None] * zynthian_gui_config.num_zynswitches
        zynswitch_repeat = {}
        zynswitch_wake = set()  # Switches pressed to wake from power save, until released
        zynpot_repeat = {}
        repeat_delay = 3  # Quantity of repeat intervals to delay before triggering auto repeat
        repeat_interval = 0.15  # Auto repeat interval in seconds

        while not self.exit_flag:
            cuia = "unknown"
            try:
                # Check for long press before release
                if not self.zynswitch_autolong_disabled:
                    long_ts = monotonic() - zynthian_gui_config.zynswitch_long_seconds
                    for i, ts in enumerate(zynswitch_cuia_ts):
                        if ts is not None and ts < long_ts:
                            zynswitch_cuia_ts[i] = None
                            try:
                                zpi = zynthian_gui_config.zynpot2switch.index(i)
                                zp_pr_state = self.zynpot_pr_state[zpi]
                            except:
                                zp_pr_state = 0
                            if zp_pr_state <= 1:
                                self.zynswitch_long(i)
                                # Capture log: ZYNSWITCH LONG (autolong)
                                if self.capture_log:
                                    self.write_capture_log(f"ZYNSWITCH:L,{i}")
                # Process events from queue
                event = self.cuia_queue.get(True, repeat_interval)
                params = None
                if isinstance(event, str):
                    if event == "__EXIT__":
                        break
                    # space seperated cuia param,param...
                    parts = event.split(" ", 2)
                    cuia = parts[0].lower()
                    if len(parts) > 1:
                        params = parts[1].split(",")
                else:
                    # list [cuia, [params]]
                    cuia = event[0].lower()
                    if len(event) > 1:
                        params = event[1]

                if cuia == "zynswitch":
                    # zynswitch has parameters: [switch, action] where action is P(ressed), R(eleased), S(hort), B(old), L(ong), X or Y
                    i = int(params[0])
                    t = params[1]
                    # A switch pressed during power save wakes the UI. Its push and short actions are
                    # ignored but bold and long actions still operate.
                    if self.state_manager.power_save_mode or i in zynswitch_wake:
                        self.state_manager.set_event_flag()
                        if t == 'P':
                            zynswitch_wake.add(i)
                            zynswitch_cuia_ts[i] = monotonic()
                            continue
                        zynswitch_wake.discard(i)
                        if t == 'R':
                            if zynswitch_cuia_ts[i] is None:
                                continue
                            t = self.zynswitch_timing(int(1000000 * (monotonic() - zynswitch_cuia_ts[i])))
                        if t == 'S':
                            zynswitch_cuia_ts[i] = None
                            continue
                    if t == 'R':
                        if zynswitch_cuia_ts[i] is None:
                            if i in zynswitch_repeat:
                                del zynswitch_repeat[i]
                            continue
                        else:
                            dtus = int(1000000 * (monotonic() - zynswitch_cuia_ts[i]))
                            zynswitch_cuia_ts[i] = None
                            t = self.zynswitch_timing(dtus)
                    if t == 'P':
                        pr = 0
                        if zynthian_gui_config.num_zynpots > 0:
                            try:
                                zynswitch_cuia_ts[i] = monotonic()
                                zpi = zynthian_gui_config.zynpot2switch.index(i)
                                self.zynpot_pr_state[zpi] = 1
                                pr = 1
                            except:
                                pass
                        if not pr:
                            if self.zynswitch_push(i):
                                zynswitch_repeat[i] = repeat_delay
                            else:
                                zynswitch_cuia_ts[i] = monotonic()
                    else:
                        if zynthian_gui_config.num_zynpots > 0:
                            try:
                                zpi = zynthian_gui_config.zynpot2switch.index(i)
                                if self.zynpot_pr_state[zpi] > 1:
                                    t = 'PR'
                                self.zynpot_pr_state[zpi] = 0
                            except:
                                pass
                        if t == 'S':
                            zynswitch_cuia_ts[i] = None
                            self.zynswitch_short(i)
                        elif t == 'B':
                            zynswitch_cuia_ts[i] = None
                            self.zynswitch_bold(i)
                        elif t == 'L':
                            zynswitch_cuia_ts[i] = None
                            self.zynswitch_long(i)
                        elif t == 'PR':
                            zynswitch_cuia_ts[i] = None
                        elif t == 'X':
                            zynswitch_cuia_ts[i] = None
                        else:
                            zynswitch_cuia_ts[i] = None
                            logging.warning("Unknown Action Type: {}".format(t))
                        if i in zynswitch_repeat:
                            del zynswitch_repeat[i]

                    # Capture log: ZYNSWITCH
                    if self.capture_log:
                        self.write_capture_log(f"ZYNSWITCH:{t},{i}")

                elif cuia == "zynpot":
                    # zynpot has parameters: [pot, delta, 'P'|'R']. 'P'&'R' are only used for keybinding to zynpot
                    if params and len(params) > 2:
                        i = int(params[0])
                        if params[2] == 'R' and i in zynpot_repeat:
                            del zynpot_repeat[i]
                        elif params[2] == 'P':
                            self.cuia_zynpot(params[:2])
                            zynpot_repeat[i] = [repeat_delay, params]
                    else:
                        self.cuia_zynpot(params)

                else:
                    result = self.callable_ui_action(cuia, params)
                    if len(event) > 2:
                        osc_src = event[2]
                        try:
                            osc_src = ("localhost", 1371)
                            liblo.send(osc_src, "/cuia_response", result)
                        except:
                            pass

                if cuia != "power_save":
                    self.state_manager.set_event_flag()

            except Empty:
                for i in zynswitch_repeat:
                    if zynswitch_repeat[i]:
                        zynswitch_repeat[i] -= 1
                    else:
                        self.zynswitch_push(i)
                for i in zynpot_repeat:
                    if zynpot_repeat[i][0]:
                        zynpot_repeat[i][0] -= 1
                    else:
                        self.cuia_zynpot(zynpot_repeat[i][1])

            except Exception as e:
                logging.error(f"CUIA '{cuia}' failed with params: {params}\n{traceback.format_exc()}")
                self.state_manager.set_busy_error(f"ERROR CUIA {cuia}: {params}", e)
                sleep(3)
                self.state_manager.clear_busy()

    # ------------------------------------------------------------------
    # Websocket Management
    # ------------------------------------------------------------------

    # Map HTML KeyboardEvent.code => X11 keysym name (for xdotool)
    ws_xkeys = {
        "Enter": "Return", "NumpadEnter": "KP_Enter", "Escape": "Escape", "Tab": "Tab",
        "Backspace": "BackSpace", "Delete": "Delete", "Insert": "Insert", "Space": "space",
        "ArrowUp": "Up", "ArrowDown": "Down", "ArrowLeft": "Left", "ArrowRight": "Right",
        "Home": "Home", "End": "End", "PageUp": "Prior", "PageDown": "Next",
        "ShiftLeft": "Shift_L", "ShiftRight": "Shift_R",
        "ControlLeft": "Control_L", "ControlRight": "Control_R",
        "AltLeft": "Alt_L", "AltRight": "Alt_R", "MetaLeft": "Super_L", "MetaRight": "Super_R",
        "CapsLock": "Caps_Lock", "Minus": "minus", "Equal": "equal",
        "BracketLeft": "bracketleft", "BracketRight": "bracketright", "Backslash": "backslash",
        "Semicolon": "semicolon", "Quote": "apostrophe", "Backquote": "grave",
        "Comma": "comma", "Period": "period", "Slash": "slash", "IntlBackslash": "less",
        "ContextMenu": "Menu"
    }

    def websocket_key_event(self, action, code):
        """Inject a keyboard event, coming from a websocket client, into the X display"""
        if action not in ("down", "up") or not isinstance(code, str):
            return
        if code in self.ws_xkeys:
            keysym = self.ws_xkeys[code]
        elif len(code) == 4 and code.startswith("Key") and code[3].isalpha():
            keysym = code[3].lower()
        elif len(code) == 6 and code.startswith("Digit") and code[5].isdigit():
            keysym = code[5]
        elif code.startswith("Numpad") and len(code) == 7 and code[6].isdigit():
            keysym = "KP_" + code[6]
        elif code[1:].isdigit() and code[0] == "F" and 1 <= int(code[1:]) <= 24:
            keysym = code
        else:
            logging.debug(f"Unsupported websocket key code '{code}'")
            return
        try:
            subprocess.run(["xdotool", "key" + action, keysym],
                           timeout=2, check=False,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception as e:
            logging.error(f"Can't inject websocket key '{code}': {e}")

    def websocket_send(self, client, data):
        """Send a JSON message to a websocket client. Returns False if it can't be sent."""
        try:
            payload = json.dumps(data)
            with self.websocket_send_lock:
                self.websocket_server.send_message(client, payload)
            return True
        except Exception:
            return False  # Ignore broken or dropped socket links

    def websocket_command(self, client, message):
        """Handle a text command from a websocket client: /subscribe <stream> ... or /unsubscribe <stream|*> ..."""
        words = message.split()
        cmd, streams = words[0], words[1:]
        subs = self.websocket_subscriptions.setdefault(client['id'], set())
        if cmd not in ("/subscribe", "/unsubscribe") or not streams:
            self.websocket_send(client, {"error": f"Bad command '{message}'. Use '/subscribe <stream>' or '/unsubscribe <stream|*>'"})
            return
        if cmd == "/subscribe":
            unknown = [n for n in streams if n not in self.websocket_feedback_streams]
            new_dpm = []
            for name in streams:
                if name in self.websocket_feedback_streams and name not in subs:
                    subs.add(name)
                    if name == "screen_state":
                        zynthian_gui_config.top.after_idle(self.screen_state_sync, True)
                    elif name in ("dpm_global", "dpm_state"):
                        new_dpm.append(name)
                    elif name == "chain_state":
                        self.chain_state_sync()
                    # Send the current value, so the client doesn't have to wait for a change
                    value = self.websocket_feedback_streams[name]()
                    if value:
                        self.websocket_send(client, {name: value})
            if new_dpm:
                zynthian_gui_config.top.after_idle(self.dpm_feedback_sync, new_dpm)
        else:
            unknown = [n for n in streams if n != "*" and n not in self.websocket_feedback_streams]
            if "*" in streams:
                subs.clear()
            else:
                subs.difference_update(streams)
            zynthian_gui_config.top.after_idle(self.screen_state_sync)
            zynthian_gui_config.top.after_idle(self.dpm_feedback_sync)
            self.chain_state_sync()
        if unknown:
            self.websocket_send(client, {"error": f"Unknown feedback stream(s): {' '.join(unknown)}. Available: {' '.join(self.websocket_feedback_streams)}"})
        self.websocket_send(client, {"subscriptions": sorted(subs)})

    def power_save_feedback(self):
        """Send "power_save" feedback when the power save mode changes, so remote views can show it (e.g. dim the screen)"""
        psm = bool(self.state_manager.power_save_mode)
        if psm != self.power_save_sent:
            self.power_save_sent = psm
            self.websocket_broadcast("power_save", psm)

    def websocket_has_subscribers(self, stream):
        return any(stream in subs for subs in list(self.websocket_subscriptions.values()))

    def websocket_broadcast(self, stream, value):
        """Send the value of a feedback stream to the clients subscribed to it"""
        if self.websocket_has_subscribers(stream):
            self.websocket_broadcast_payload(stream, json.dumps({stream: value}))

    def websocket_broadcast_payload(self, stream, payload):
        """Send a JSON message to the clients subscribed to a feedback stream"""
        for client_id, subs in list(self.websocket_subscriptions.items()):
            client = self.websocket_clients.get(client_id)
            if client and stream in subs:
                try:
                    with self.websocket_send_lock:
                        self.websocket_server.send_message(client, payload)
                except Exception:
                    pass  # Ignore broken or dropped socket links

    # --------------------------------------------------------------------------
    # "screen_state" websocket feedback
    #
    # The full state is sent after subscribing and when the screen or the layout of a view changes:
    #   {"screen": "control", "title": "...", "zyngui_chain_control": {"chain_blocks": {...}, "zyngui_selector": {...}}}
    # Otherwise, only the changed parts are sent, to be merged with the previous state:
    #   {"zyngui_chain_control": {"zyngui_selector": {"selected": 4}}}
    # The views send zynsigman signals when their state changes. Callbacks are registered only while someone is
    # subscribed, so there is no cost otherwise.
    # --------------------------------------------------------------------------

    def screen_state_sync(self, full=False):
        """Main thread: start/stop the screen state feedback, depending on the subscriptions"""
        active = self.websocket_has_subscribers("screen_state")
        if active and not self.screen_state_active:
            self.screen_state_active = True
            zynsigman.register(zynsigman.S_GUI, zynsigman.SS_GUI_SHOW_SCREEN, self.cb_screen_state_full)
            zynsigman.register(zynsigman.S_GUI, zynsigman.SS_GUI_VIEW_STATE, self.cb_screen_state_view)
            zynsigman.register(zynsigman.S_GUI, zynsigman.SS_GUI_VIEW_LIST, self.cb_screen_state_list)
            zynsigman.register(zynsigman.S_GUI, zynsigman.SS_GUI_VIEW_SELECT, self.cb_screen_state_select)
            for screen_obj in self.screens.values():
                select_path = getattr(screen_obj, "select_path", None)
                if select_path is not None and not getattr(screen_obj, "parent", None):
                    tid = select_path.trace_add("write", self.cb_screen_state_title)
                    self.screen_state_traces.append((select_path, tid))
        elif not active and self.screen_state_active:
            self.screen_state_active = False
            zynsigman.unregister(zynsigman.S_GUI, zynsigman.SS_GUI_SHOW_SCREEN, self.cb_screen_state_full)
            zynsigman.unregister(zynsigman.S_GUI, zynsigman.SS_GUI_VIEW_STATE, self.cb_screen_state_view)
            zynsigman.unregister(zynsigman.S_GUI, zynsigman.SS_GUI_VIEW_LIST, self.cb_screen_state_list)
            zynsigman.unregister(zynsigman.S_GUI, zynsigman.SS_GUI_VIEW_SELECT, self.cb_screen_state_select)
            for select_path, tid in self.screen_state_traces:
                select_path.trace_remove("write", tid)
            self.screen_state_traces = []
            self.screen_state_parts = {}
            self.screen_state_sent = {}
        if active and full:
            # New subscriber => always send the full state
            self.screen_state_full = 2
            self.screen_state_schedule()

    def cb_screen_state_full(self, **kwargs):
        self.screen_state_full = max(self.screen_state_full, 1)
        self.screen_state_schedule()

    def cb_screen_state_view(self, view):
        if self.get_state_path(view) is not None:
            self.cb_screen_state_full()

    def cb_screen_state_list(self, view):
        self.screen_state_parts[view] = "list"
        self.screen_state_schedule()

    def cb_screen_state_select(self, view):
        if view not in self.screen_state_parts:
            self.screen_state_parts[view] = "select"
            self.screen_state_schedule()

    def cb_screen_state_title(self, *args):
        self.screen_state_title = True
        self.screen_state_schedule()

    def screen_state_schedule(self):
        # Defer the update, so a burst of changes is sent as one message
        if not self.screen_state_pending:
            self.screen_state_pending = True
            zynthian_gui_config.top.after(20, self.screen_state_update)

    @staticmethod
    def get_screen_title(screen_obj):
        """Title (breadcrumb) of a view. Fullscreen modals have none."""
        select_path = getattr(screen_obj, "select_path", None)
        return select_path.get() if select_path is not None else ""

    def get_state_path(self, view):
        """Return the list of keys locating the state of a view (or view part), or None if it's not shown"""
        path = []
        root = None
        while view:
            if not view.state_key or not view.is_state_shown():
                return None
            path.insert(0, view.state_key)
            root = view
            view = view.get_state_parent()
        if root is not self.get_current_screen_obj():
            return None
        return path

    @staticmethod
    def get_state_diff(old, new):
        """Return the values of new that differ from old (nested), or None if some key of old is missing in new"""
        if old.keys() - new.keys():
            return None
        diff = {}
        for key, value in new.items():
            old_value = old.get(key)
            if isinstance(value, dict) and isinstance(old_value, dict):
                d = zynthian_gui.get_state_diff(old_value, value)
                if d is None:
                    return None
                if d:
                    diff[key] = d
            elif old_value != value:
                diff[key] = value
        return diff

    def screen_state_update(self):
        """Main thread: queue the screen state changes for the subscribers"""
        self.screen_state_pending = False
        parts, self.screen_state_parts = self.screen_state_parts, {}
        title, self.screen_state_title = self.screen_state_title, False
        full, self.screen_state_full = self.screen_state_full, 0
        if not self.screen_state_active:
            return
        try:
            screen_obj = self.get_current_screen_obj()
            # The screen may change before its signal arrives (views are filled while showing them)
            if self.current_screen != self.screen_state_sent.get("screen"):
                full = max(full, 1)
            if full:
                state = {"screen": self.current_screen}
                if screen_obj:
                    state["title"] = self.get_screen_title(screen_obj)
                    # Some views are not zynthian_gui_base (e.g. help) and have no state
                    state_key = getattr(screen_obj, "state_key", None)
                    if state_key:
                        state[state_key] = screen_obj.get_state()
                sent, self.screen_state_sent = self.screen_state_sent, state
                if full == 1:
                    # Send only the differences, unless the screen changed or some key was removed
                    diff = self.get_state_diff(sent, state)
                    if diff is not None and "screen" not in diff:
                        state = diff
            else:
                # Send only the values that differ from the last sent ones
                state = {}
                if title and screen_obj:
                    title = self.get_screen_title(screen_obj)
                    if title != self.screen_state_sent.get("title"):
                        state["title"] = self.screen_state_sent["title"] = title
                for view, what in parts.items():
                    path = self.get_state_path(view)
                    if not path:
                        continue
                    node = None
                    sent = self.screen_state_sent
                    for key in path:
                        sent = sent.setdefault(key, {})
                    for key, value in view.get_state(what).items():
                        if sent.get(key) != value:
                            sent[key] = value
                            if node is None:
                                node = state
                                for k in path:
                                    node = node.setdefault(k, {})
                            node[key] = value
            if state:
                # Serialized here, as later updates modify the dictionaries
                self.websocket_queue.put(("screen_state", json.dumps({"screen_state": state})))
        except Exception as e:
            logging.error(f"Can't get screen state => {e}")

    # --------------------------------------------------------------------------
    # DPM websocket feedback
    #
    # "dpm_global": main bus levels => {"dpm_global": [a, b, a_hold, b_hold]}
    # "dpm_state": levels of every chain with audio => {"dpm_state": {chain_id: [a, b, a_hold, b_hold], ...}}
    # Levels go from 0.0 (silence, -72dBFS or less) to 1.0 (0dBFS), linear in dB, rounded to 2 decimals.
    # Peak meters change every audio period, so they are sampled (10Hz), but only while someone is subscribed,
    # and only the changes are sent: nothing is sent while levels don't change (e.g. silence).
    # "dpm_state" sends all the chains after subscribing, then only the changed ones (null for removed chains).
    # --------------------------------------------------------------------------

    dpm_feedback_period_ms = 100

    def dpm_feedback_sync(self, new_subscriptions=()):
        """Main thread: start/stop the DPM sampling, depending on the subscriptions

        new_subscriptions: DPM streams just subscribed, to send them the full levels on next sample
        """
        active = self.websocket_has_subscribers("dpm_global") or self.websocket_has_subscribers("dpm_state")
        if "dpm_global" in new_subscriptions:
            self.dpm_global_sent = None
        if "dpm_state" in new_subscriptions:
            self.dpm_state_sent = {}
        if self.websocket_has_subscribers("dpm_state"):
            self.state_manager.zynmixer_chan.enable_dpm(True)
            self.state_manager.zynmixer_bus.enable_dpm(True)
        if active and not self.dpm_feedback_active:
            self.dpm_feedback_active = True
            self.dpm_feedback_task()
        elif not active:
            self.dpm_feedback_active = False
            self.dpm_global_sent = None
            self.dpm_state_sent = {}

    @staticmethod
    def get_dpm_levels(dpm):
        return [round(1.0 - dpm.a, 2), round(1.0 - dpm.b, 2), round(1.0 - dpm.a_hold, 2), round(1.0 - dpm.b_hold, 2)]

    def dpm_feedback_task(self):
        """Main thread task: sample the DPMs and queue the changes for the subscribers"""
        if not self.dpm_feedback_active or self.exit_flag:
            return
        try:
            zynmixer_bus = self.state_manager.zynmixer_bus
            if self.websocket_has_subscribers("dpm_state"):
                self.state_manager.zynmixer_chan.update_dpm_states()
                zynmixer_bus.update_dpm_states()
                levels = {}
                for chain_id, chain in list(self.chain_manager.chains.items()):
                    proc = chain.zynmixer_proc
                    if proc is not None and proc.mixer_chan is not None:
                        levels[str(chain_id)] = self.get_dpm_levels(proc.zynmixer.dpm[proc.mixer_chan])
                changes = {k: v for k, v in levels.items() if self.dpm_state_sent.get(k) != v}
                for k in self.dpm_state_sent.keys() - levels.keys():
                    changes[k] = None  # Removed chain
                if changes:
                    self.dpm_state_sent = levels
                    self.websocket_queue.put(("dpm_state", json.dumps({"dpm_state": changes})))
            elif self.websocket_has_subscribers("dpm_global"):
                zynmixer_bus.update_dpm_states(1)
            if self.websocket_has_subscribers("dpm_global"):
                levels = self.get_dpm_levels(zynmixer_bus.dpm[0])
                if levels != self.dpm_global_sent:
                    self.dpm_global_sent = levels
                    self.websocket_queue.put(("dpm_global", json.dumps({"dpm_global": levels})))
        except Exception as e:
            logging.error(f"Can't get DPM feedback => {e}")
        zynthian_gui_config.top.after(self.dpm_feedback_period_ms, self.dpm_feedback_task)

    # --------------------------------------------------------------------------
    # Chain manager websocket feedback ("chain_state")
    #
    # The full chain list is sent after subscribing and on every change (it's small and changes are rare):
    #   {"chain_state": {"active": 1, "chains": [{"id": 0, "index": 0, "name": "Main", ...}, ...]}}
    # The chain manager signals are registered only while someone is subscribed. Loading a snapshot or a ZS3
    # sends a single signal at the end. Some user actions send several (e.g. adding a chain: active chain, add
    # chain, add processor), so the state is built by the websocket sender thread after a short delay, to
    # report them once. It's only sent if it changed.
    # --------------------------------------------------------------------------

    chain_state_signals = (
        (zynsigman.S_CHAIN_MAN, zynsigman.SS_SET_ACTIVE_CHAIN),
        (zynsigman.S_CHAIN_MAN, zynsigman.SS_MOVE_CHAIN),
        (zynsigman.S_CHAIN_MAN, zynsigman.SS_ADD_CHAIN),
        (zynsigman.S_CHAIN_MAN, zynsigman.SS_REMOVE_CHAIN),
        (zynsigman.S_CHAIN_MAN, zynsigman.SS_REMOVE_ALL_CHAINS),
        (zynsigman.S_CHAIN_MAN, zynsigman.SS_RENAME_CHAIN),
        (zynsigman.S_CHAIN_MAN, zynsigman.SS_ADD_PROCESSOR),
        (zynsigman.S_CHAIN_MAN, zynsigman.SS_REMOVE_PROCESSOR),
        (zynsigman.S_CHAIN_MAN, zynsigman.SS_SET_MIDI_CHAN),
        (zynsigman.S_STATE_MAN, zynsigman.SS_LOAD_SNAPSHOT),
        (zynsigman.S_STATE_MAN, zynsigman.SS_LOAD_ZS3),
    )

    def chain_state_sync(self):
        """Register/unregister the chain manager signals, depending on the subscriptions"""
        active = self.websocket_has_subscribers("chain_state")
        if active and not self.chain_state_active:
            self.chain_state_active = True
            for signal, subsignal in self.chain_state_signals:
                zynsigman.register(signal, subsignal, self.cb_chain_state)
        elif not active and self.chain_state_active:
            self.chain_state_active = False
            for signal, subsignal in self.chain_state_signals:
                zynsigman.unregister(signal, subsignal, self.cb_chain_state)
            self.chain_state_json = ""

    def cb_chain_state(self, **kwargs):
        # Queue one update for the sender thread, whatever the quantity of signals
        if not self.chain_state_pending:
            self.chain_state_pending = True
            self.websocket_queue.put(("chain_state", None))

    def send_chain_state(self):
        """Sender thread: send the chain state to the subscribers, if it changed"""
        sleep(0.05)  # Report the signals of a single action once
        self.chain_state_pending = False
        try:
            state_json = json.dumps({"chain_state": self.get_chain_state()})
        except Exception as e:
            logging.error(f"Can't get chain state => {e}")
            return
        if state_json != self.chain_state_json:
            self.chain_state_json = state_json
            self.websocket_broadcast_payload("chain_state", state_json)

    def get_chain_state(self):
        """Return the chain manager state as a JSON serializable dictionary"""
        chains = []
        for index, (chain_id, chain) in enumerate(list(self.chain_manager.chains.items())):
            midi_chan = chain.midi_chan
            if isinstance(midi_chan, int) and 0 <= midi_chan < 16:
                midi_chan += 1
            elif midi_chan == 0xffff:
                midi_chan = "all"
            else:
                midi_chan = None
            proc = chain.zynmixer_proc
            if proc is not None and proc.mixer_chan is not None:
                mixer = {"bus": proc.zynmixer is self.state_manager.zynmixer_bus, "strip": proc.mixer_chan}
            else:
                mixer = None
            chains.append({
                "id": chain_id,
                "index": index,  # Position in the mixer (display order), as used by the MIXER CUIA
                "name": chain.get_name(),
                "title": chain.title or "",
                "type": chain.get_type(),
                "midi_chan": midi_chan,  # 1-16, "all" or None
                "zmop_index": chain.zmop_index,
                "mixer": mixer,
                "audio_thru": bool(chain.audio_thru),
                "midi_thru": bool(chain.midi_thru)
            })
        active = self.chain_manager.active_chain
        return {"active": active.chain_id if active else None, "chains": chains}

    def websocket_init(self):
        ws_note_chans = {}  # (client id, note) => MIDI channel of the note_on sent by that client (piano, controller)

        def ws_midi_chan():
            """MIDI channel of the active chain (None if it has none). The channel sent by clients is ignored."""
            try:
                chan = int(self.chain_manager.get_active_chain().midi_chan)
            except Exception:
                return None
            return chan if 0 <= chan <= 15 else None

        # Define callback functions for server events
        def client_left(client, server):
            if client:  # None when a connection closes before the websocket handshake (port probes)
                self.websocket_clients.pop(client['id'], None)
                self.websocket_subscriptions.pop(client['id'], None)
                zynthian_gui_config.top.after_idle(self.screen_state_sync)
                zynthian_gui_config.top.after_idle(self.dpm_feedback_sync)
                self.chain_state_sync()
                # Release the notes this client left held
                for key in [k for k in ws_note_chans if k[0] == client['id']]:
                    self.state_manager.zynmidi.note_off(ws_note_chans.pop(key), key[1])
            logging.debug(f"Websocket disconnected! Total active connections: {len(self.websocket_clients)}")

        def new_client(client, server):
            self.websocket_clients[client['id']] = client
            self.websocket_subscriptions[client['id']] = set()
            logging.debug(f"Websocket connected! Total active connections: {len(self.websocket_clients)}")

        def message_received(client, server, message):
            try:
                if message.lstrip().startswith("/"):
                    self.websocket_command(client, message.strip())
                    return
                data = json.loads(message)
                #logging.info(f"Received from WebSocket client #{client['id']}: {data}")
                if "cuia" in data:
                    self.cuia_queue.put_nowait((data['cuia'], data['args'], f"WS#{client['id']}"))
                elif "key" in data:
                    self.websocket_key_event(data["key"], data.get("code", ""))
                elif "midi" in data:
                    # MIDI from the browser (virtual piano, local MIDI controllers). The MIDI channel sent by the
                    # client is ignored: everything goes to the active chain's channel. The channel used by each
                    # note_on is remembered so its note_off matches even if the active chain changes meanwhile.
                    kind = data["midi"]
                    zynmidi = self.state_manager.zynmidi
                    if kind == "note_on":
                        chan = ws_midi_chan()
                        if chan is not None:
                            note = int(data["note"]) & 0x7F
                            ws_note_chans[(client['id'], note)] = chan
                            lib_zyncore.ui_send_note_on(chan, note, int(data.get("vel", 100)) & 0x7F)
                    elif kind == "note_off":
                        note = int(data["note"]) & 0x7F
                        chan = ws_note_chans.pop((client['id'], note), None)
                        if chan is not None:
                            lib_zyncore.ui_send_note_on(chan, note, 0)
                    else:
                        chan = ws_midi_chan()
                        if chan is not None:
                            val = int(data.get("val", 0))
                            if kind == "cc":
                                lib_zyncore.ui_send_ccontrol_change(chan, int(data["ctrl"]) & 0x7F, val & 0x7F)
                            elif kind == "pitch_bend":      # 14 bit, 8192 = centre
                                lib_zyncore.ui_send_pitchbend_change(chan, val & 0x3FFF)
                            elif kind == "program":
                                zynmidi.set_midi_prg(chan, val & 0x7F)
                            elif kind == "chan_pressure":
                                lib_zyncore.ui_send_chan_press(chan, val & 0x7F)
            except json.JSONDecodeError:
                # Fallback handler if the browser sends plain unformatted text instead of JSON
                logging.warning(f"Non-JSON string received from WebSocket client {client['id']}: {message}")
            except Exception as e:
                logging.error(f"Error handling browser WebSocket request: {e}")


        # Websocket worker thread
        def worker_thread():
            # Loop watching wsled state changes, ...
            while not self.exit_flag:
                if self.wsleds.wsled_state_changed:
                    self.wsleds.wsled_state_changed = False
                    self.websocket_broadcast("wsled_state", self.wsleds.last_wsled_state)
                # 50ms sleep keeps CPU overhead at near 0%
                sleep(0.05)

        # Websocket sender thread: sends the queued feedback. Blocks (no CPU) until there is something to send
        def sender_thread():
            while True:
                item = self.websocket_queue.get()
                if item is None:
                    break
                if item[0] == "chain_state":
                    self.send_chain_state()
                else:
                    self.websocket_broadcast_payload(*item)

        # Localhost only: remote clients go through webconf (wss://<host>/zynws), behind its login
        self.websocket_server = zynthian_websocket_server(host="127.0.0.1", port=self.websocket_port)
        self.websocket_server.set_fn_client_left(client_left)
        self.websocket_server.set_fn_new_client(new_client)
        self.websocket_server.set_fn_message_received(message_received)
        # Without run_forever, the network port remains totally closed!
        self.websocket_engine_thread = threading.Thread(target=self.websocket_server.run_forever, name="ZynWSEngine", daemon=True)
        self.websocket_engine_thread.start()
        # Worker thread
        self.websocket_server_thread = threading.Thread(target=worker_thread, name="ZynWSWorker", daemon=True)
        self.websocket_server_thread.start()
        # Sender thread
        self.websocket_sender_thread = threading.Thread(target=sender_thread, name="ZynWSSender", daemon=True)
        self.websocket_sender_thread.start()
        logging.info(f"ZYNTHIAN-UI WebSocket server running on port {self.websocket_port}")

    # ------------------------------------------------------------------
    # Thread ending on Exit
    # ------------------------------------------------------------------

    def exit(self, code=0):
        self.exit_code = code
        self.exit_flag = True
        self.websocket_queue.put(None)  # Ends the websocket sender thread
        self.exit_wait_count = 0
        logging.info("STOPPING ZYNTHIAN-UI...")
        zynthian_gui_config.top.after(1, self.do_exit)

    def do_exit(self):
        # Log exit message
        logging.info("EXITING ZYNTHIAN-UI...")

        # End signal manager queue processing
        zynsigman.stop()

        # Signal zynpot thread so it can unlock and finish normally
        self.zynpot_event.set()

        # Light-off LEDs
        if self.wsleds:
            self.wsleds.end()
        if self.wsleds_v5touch:
            self.wsleds_v5touch.end()

        # Print mimalloc stats
        try:
            self.state_manager.zynseq.libseq.print_mimalloc_stats()
        except:
            pass # Some builds do not include print_mimalloc_stats

        # Stop Multitouch driver
        self.multitouch.stop()

        # Stop State manager
        self.state_manager.stop()

        # Signal cuia thread so it can unlock and finish normally
        self.cuia_queue.put_nowait("__EXIT__")

        # Ends UI
        self.stop()

    def stop(self):
        # Get threads still running
        running_thread_names = []
        for t in [self.control_thread, self.status_thread, self.busy_thread, self.cuia_thread, self.state_manager.slow_thread, self.state_manager.fast_thread, self.multitouch.thread, self.zynpot_thread]:
            if t and t.is_alive():
                running_thread_names.append(t.name)
        if zynautoconnect.is_running():
            running_thread_names.append("Autoconnect")

        # Clean End
        if not running_thread_names:
            self.exit_wait_count = -1
            logging.info(f"All threads finished normally")
            zynthian_gui_config.top.quit()
        # End with running threads
        elif self.exit_wait_count > 10:
            for i in running_thread_names:
                logging.error(f"{i} thread failed to terminate")
            zynthian_gui_config.top.quit()
        # Still waiting threads to end ...
        else:
            self.exit_wait_count += 1
            zynthian_gui_config.top.after(160, self.stop)

    # ------------------------------------------------------------------
    # Polling
    # ------------------------------------------------------------------

    def start_polling(self):
        self.osc_timeout()
        self.plot_zctrls_task()
        self.update_progress_task()

    def update_progress_task(self):
        """Show the software update progress screen while an update is running (from any source)"""
        if self.exit_flag:
            return
        try:
            # Not while starting: the start task shows the initial screen when it ends
            if self.startup_done and self.current_screen != 'update_progress' and update_running():
                self.show_update_progress()
        except Exception as e:
            logging.error(e)
        zynthian_gui_config.top.after(2000, self.update_progress_task)

    def after(self, msec, func):
        zynthian_gui_config.top.after(msec, func)

    def osc_timeout(self):
        if not self.exit_flag:
            self.watchdog_last_check = monotonic()
            for client in list(self.osc_clients):
                if self.osc_clients[client] < self.watchdog_last_check - self.osc_heartbeat_timeout:
                    self.osc_clients.pop(client)
                    try:
                        self.state_manager.zynmixer_chan.remove_osc_client(client)
                        self.state_manager.zynmixer_bus.remove_osc_client(client)
                    except:
                        pass

            if not self.osc_clients and self.current_screen not in ("root", "mixer", "launcher") and not self.websocket_has_subscribers("dpm_state"):
                self.state_manager.zynmixer_chan.enable_dpm(False)
                self.state_manager.zynmixer_bus.enable_dpm(False)

            # Poll
            zynthian_gui_config.top.after(self.osc_heartbeat_timeout * 1000, self.osc_timeout)

    # ------------------------------------------------------------------
    # Zynthian Config Info
    # ------------------------------------------------------------------

    # This should be removed!!
    def get_zynthian_config(self, varname):
        return getattr(zynthian_gui_config, varname)

# ------------------------------------------------------------------------------
