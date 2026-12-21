# ******************************************************************************
# ZYNTHIAN PROJECT: Zynthian Engine (zynthian_engine_jalv)
#
# zynthian_engine implementation for Jalv Plugin Host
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
#
# For a full copy of the GNU General Public License see the LICENSE.txt file.
#
# ******************************************************************************

import os
import re
import sys
import copy
import signal
import shutil
import logging
import traceback
from time import sleep
#from datetime import datetime
from threading import Thread, Condition, RLock
from collections import deque
from time import monotonic
from subprocess import Popen, check_output, STDOUT, PIPE

import zynautoconnect
from zyncoder.zyncore import lib_zyncore
import zyngine.zynthian_lv2 as zynthian_lv2
from zyngine.zynthian_engine import zynthian_engine
from zyngine.zynthian_engine_prefs import engine_prefs
from zyngine.zynthian_controller import zynthian_controller
from zyngine.ctrlinfo import *


# ------------------------------------------------------------------------------
# Jalv Engine Base Class => Base Class Engine with basic LV2 functionality
# ------------------------------------------------------------------------------

class zynthian_engine_jalv_base(zynthian_engine):

    dyn_range_ctrls = {}  # Controllers with a dynamic range: their <sym>_set trigger controllers, indexed by symbol (see dyn_range_init)
    dyn_range_labels = {}  # Labels of a trigger's values (its scale points), indexed by its symbol (see dyn_range_monitor)
    RESTART_MAX = 3  # Automatic restarts allowed in RESTART_WINDOW seconds. More means the plugin crashes every time: give up
    RESTART_WINDOW = 60

    # ----------------------------------------------------------------------------
    # Initialization
    # ----------------------------------------------------------------------------

    def __init__(self, eng_code, state_manager, jackname=None):
        super().__init__(state_manager)

        self.proc_poll_thread = None
        self.restart_lock = RLock()  # Serializes restarting (crash recovery) and stopping jalv
        self.restart_times = deque()  # monotonic() of the recent automatic restarts

        if state_manager:
            self.eng_info = self.chain_manager.engine_info[eng_code]
        else:
            self.eng_info = zynthian_lv2.get_engines()[eng_code]

        self.type = self.eng_info["TYPE"]
        self.name = self.eng_info["NAME"]
        self.nickname = eng_code
        self.plugin_name = self.eng_info["NAME"]
        self.plugin_url = self.eng_info['URL']

        self.bypass_zctrl = None

        self.native_gui = False
        if 'UI' in self.eng_info:
            self.native_gui = self.eng_info['UI']

        if jackname:
            self.jackname = jackname
        else:
            self.jackname = self.chain_manager.get_next_jackname(self.plugin_name)

        logging.debug("CREATING JALV ENGINE => {}".format(self.jackname))

        if self.config_remote_display() and self.native_gui:
            if self.native_gui == "UI":
                self.command = ["jalv", "-s", "-n", self.jackname, self.plugin_url]
            else:
                if self.native_gui == "Qt5UI":
                    jalv_bin = "jalv.qt5"
                elif self.native_gui == "Qt4UI":
                    # jalv_bin = "jalv.qt4"
                    jalv_bin = "jalv.gtk3"
                else:  # elif self.native_gui=="X11UI":
                    jalv_bin = "jalv.gtk3"
                self.command = [jalv_bin, "--jack-name", self.jackname, self.plugin_url]
        else:
            self.command = ["jalv", "-n", self.jackname, self.plugin_url]

        # Use jalv's development version =>
        #self.command[0] = "/zynthian/zynthian-sw/jalv_asyncli/build/" + self.command[0]
        self.command_prompt = ">"
        # Jalv which uses PWD as the root for presets
        self.command_cwd = zynthian_engine.my_data_dir + "/presets/lv2"

        # Setup MIDI Controllers
        self._ctrls = []
        self._ctrl_screens = []

        #logging.debug(f"CTRLS => {self._ctrls}")
        #logging.debug(f"CTRL_SCREENS => {self._ctrl_screens}")

        # Generate LV2-Plugin Controllers
        self.lv2_monitors_dict = {}
        self.dyn_range_ctrls = {}
        self.lv2_zctrl_dict = self.get_lv2_controllers_dict()
        self.dyn_range_find()
        self.generate_ctrl_screens(self.lv2_zctrl_dict)

        # Instance jalv host with the plugin URI
        self.dyn_range_command()
        output = self.start()
        # Get Plugin & Jack names from Jalv starting text ...
        if output:
            for line in output.split("\n"):
                if line[0:10] == "JACK Name:":
                    self.jackname = line[11:].strip()
                    logging.debug("Jack Name => {}".format(self.jackname))
                    break

        self.reset()

    # ---------------------------------------------------------------------------
    # Subprocess Management & IPC
    # ---------------------------------------------------------------------------

    def start(self):
        if not self.proc:
            logging.info("Starting Engine {}".format(self.name))
            try:
                logging.debug("Command: {}".format(self.command))
                self.proc_exit = False
                # Turns out that environment's PWD is not set automatically
                # when cwd is specified for pexpect.spawn(), so do it here.
                if self.command_cwd:
                    self.command_env['PWD'] = self.command_cwd
                # Setting cwd is because we've set PWD above. Some engines doesn't
                # care about the process's cwd, but it is more consistent to set
                # cwd when PWD has been set.
                self.proc = Popen(self.command, env=self.command_env, cwd=self.command_cwd, shell=False,
                                  text=True, bufsize=1, stdout=PIPE, stderr=STDOUT, stdin=PIPE)
                output = self.proc_get_output()
                self.start_proc_poll_thread()
                return output

            except Exception as err:
                logging.error(
                    "Can't start engine {} => {}".format(self.name, err))

    def stop(self):
        with self.restart_lock:
            if self.proc:
                try:
                    logging.info("Stopping Engine " + self.name)
                    self.proc_exit = True
                    try:
                        self.proc.stdin.writelines(["\n"])
                    except Exception as e:
                        logging.error(f"Exception while ending jalv => {e}")
                    self.proc.terminate()
                    try:
                        self.proc.communicate(timeout=5)
                    except Exception as e:
                        logging.warning(f"Jalv engine '{self.name}' can't be terminated. Killing it! => {e}")
                        self.proc.kill()
                    self.proc = None
                except Exception as e:
                    logging.error(f"Can't stop engine {self.name} => {e}")

    def proc_cmd(self, cmd):
        #a = datetime.now()
        try:
            self.proc.stdin.writelines([cmd + "\n"])
            #logging.debug(f"Executed jalv command '{cmd}'")
        except BrokenPipeError:
            logging.error(f"Broken pipe when executing jalv command '{cmd}'")
            self.restart_proc(self.proc)
        except Exception as e:
            logging.error(f"Can't execute jalv command '{cmd}' => {e}")
        #tdus = (datetime.now() - a).microseconds
        #logging.debug(f"COMMAND ({tdus}): {cmd}")

    def proc_get_output(self):
        res = ""
        while not self.proc_exit:
            line = self.proc.stdout.readline()
            if not line:
                # EOF: jalv has exited
                self.log_proc_exit(self.proc)
                break
            line = line.strip()
            if line == self.command_prompt:
                break
            elif line:
                res += line
        return res

    def log_proc_exit(self, proc):
        """Log an unexpected exit of the jalv process, with its exit code or signal"""
        if self.proc_exit or proc is None:
            return
        try:
            proc.wait(timeout=1)
            code = proc.returncode
        except Exception:
            code = None
        if code is not None and code < 0:
            try:
                reason = f"killed by {signal.Signals(-code).name}"
            except ValueError:
                reason = f"killed by signal {-code}"
        else:
            reason = f"exit code {code}"
        logging.error(f"jalv process for '{self.jackname}' ended unexpectedly ({reason})")

    def restart_proc(self, dead_proc):
        """Restart jalv after an unexpected exit (sporadic crash) and restore the processor's state

        dead_proc : The jalv process that ended. Nothing is done if it isn't the current one anymore
        (already restarted) or if the engine is being stopped.
        """
        with self.restart_lock:
            if self.proc_exit or self.proc is not dead_proc:
                return
            now = monotonic()
            while self.restart_times and now - self.restart_times[0] > self.RESTART_WINDOW:
                self.restart_times.popleft()
            if len(self.restart_times) >= self.RESTART_MAX:
                logging.error(f"jalv process for '{self.jackname}' crashed {len(self.restart_times) + 1} times"
                              f" in {self.RESTART_WINDOW}s. Not restarting it again!")
                self.proc_exit = True
                return
            self.restart_times.append(now)
            logging.warning(f"Restarting jalv process for '{self.jackname}' ...")
            try:
                dead_proc.kill()
            except Exception:
                pass
            self.proc = None
            self.start()
            if not self.proc:
                return
            zynautoconnect.request_audio_connect()
            zynautoconnect.request_midi_connect()
            self.restore_proc_state()

    def restore_proc_state(self):
        """Send the processor's preset and current controller values to a restarted jalv"""
        for processor in self.processors:
            try:
                if processor.preset_info:
                    self.set_preset(processor, processor.preset_info)
                for zctrl in processor.controllers_dict.values():
                    # Not triggers (that would fire them), nor unset values or empty paths
                    if zctrl.is_trigger or zctrl.value is None or (zctrl.is_path and not zctrl.value):
                        continue
                    self.send_controller_value(zctrl)
            except Exception as e:
                logging.error(f"Can't restore the state of '{self.jackname}' => {e}")

    def proc_poll_line(self):
        return self.proc.stdout.readline()

    def proc_poll_thread_task(self):
        #self.minimize_autogenerated_gui()
        proc = self.proc
        while proc and not self.proc_exit:
            line = proc.stdout.readline()
            if not line:
                # EOF: jalv has exited. Leave, or readline() would return "" forever (busy loop)
                self.log_proc_exit(proc)
                # A new poll thread is started for the new process
                self.restart_proc(proc)
                break
            line = line.strip()
            if line:
                self.proc_poll_parse_line(line)

    def proc_poll_parse_line(self, line):
        #logging.debug(f"{self.jackname} PARSE => " + line)
        match line[0:5]:
            case "#CTR>":
                self.proc_parse_ctrl_value(line[6:])
            case "#MON>":
                self.proc_parse_mon_value(line[6:])
            case "#PRS>":
                self.proc_parse_preset(line[6:])
            case _:
                if line == self.command_prompt:
                    logging.debug(f"PROMPT {self.jackname} >")
                elif line:
                    logging.debug(f"LOG {self.jackname} > " + line)

    def proc_parse_ctrl_value(self, line):
        parts = line.split("=")
        if len(parts) == 2:
            symparts = parts[0].split("#", maxsplit=1)
            try:
                zctrl = self.lv2_zctrl_dict[symparts[1]]
                if zctrl.is_path:
                    val = parts[1]
                else:
                    try:
                        val = float(parts[1])
                    except Exception as e:
                        logging.warning(f"Wrong controller value when parsing jalv output => {line}")
                        return
                #logging.debug(f"#CTR> {symparts[1]} ({symparts[0]}) = {val}")
                if zctrl.get_ignore_engine_fb():
                    #logging.debug(f"Ignoring feedback value for {zctrl.symbol} from {self.name} => {val}")
                    pass
                elif zctrl.is_trigger:
                    # The echo of a firing or of its reset: nothing to show (it rests at its default)
                    pass
                else:
                    zctrl.set_value(val, False)
                if zctrl.graph_path is None:
                    try:
                        zctrl.graph_path = int(symparts[0])
                        #logging.debug(f"UPDATING JALV ZCTRL INDEX FOR '{symparts[1]}' => {zctrl.graph_path}")
                    except:
                        logging.warning(f"Cant't parse controller index from jalv output: {line}")
            except Exception as e:
                # TODO This shouldn't happen when property parameters are fully implemented
                logging.warning(f"Unknown controller symbol when parsing jalv output => {symparts[1]} ({symparts[0]})")
        else:
            logging.warning(f"Wrong controller format when parsing jalv output => {line}")

    def proc_parse_mon_value(self, line):
        parts = line.split("=")
        if len(parts) == 2:
            try:
                val = float(parts[1])
            except Exception as e:
                logging.warning(f"Wrong monitor value when parsing jalv output => {line}")
                return
            symparts = parts[0].split("#", maxsplit=1)
            #logging.debug(f"#MON> {symparts[1]} ({symparts[0]}) = {val}")
            try:
                self.lv2_monitors_dict[symparts[1]] = val
                if self.dyn_range_ctrls:
                    self.dyn_range_monitor(symparts[1])
            except Exception as e:
                # TODO This shouldn't happen when property parameters are fully implemented
                logging.warning(f"Unknown monitor when parsing jalv output => {line}")
        else:
            logging.warning(f"Wrong monitor format when parsing jalv output => {line}")

    def proc_parse_preset(self, line):
        parts = line.split(" ", maxsplit=1)
        if len(parts) == 2 and parts[1][0] == "(" and parts[1][-1] == ")":
            #self.add_preset(parts[0], parts[1][1:-1])
            self.chain_manager.reload_engine_preset_info(self.nickname)
            self.save_preset_uri = parts[0]
        else:
            logging.warning(f"Wrong preset format when parsing jalv output => {line}")

    def start_proc_poll_thread(self):
        self.proc_poll_thread = Thread(target=self.proc_poll_thread_task, args=())
        self.proc_poll_thread.name = f"proc_poll_{self.jackname}"
        self.proc_poll_thread.daemon = True  # thread dies with the program
        self.proc_poll_thread.start()

    # ---------------------------------------------------------------------------
    # Processor Management
    # ---------------------------------------------------------------------------

    def add_processor(self, processor):
        self.set_midi_chan(processor)
        super().add_processor(processor)

    def get_name(self, processor=None):
        return self.plugin_name

    def get_path(self, processor=None):
        return self.plugin_name

    # ---------------------------------------------------------------------------
    # MIDI Channel Management
    # ---------------------------------------------------------------------------

    def set_midi_chan(self, processor):
        processor.midi_chan_engine = processor.midi_chan

    # ----------------------------------------------------------------------------
    # Controllers Managament
    # ----------------------------------------------------------------------------

    # Customize the data for a LV2 controller
    # Returns False if controller must be ignored
    def customize_lv2_controller(self, info):
        return True


    def get_lv2_controllers_dict(self):
        logging.info("Getting Controller List from LV2 Plugin ...")
        zctrls = {}
        self.dyn_range_labels = {}
        self.bypass_zctrl = None
        ports = list(zynthian_lv2.get_plugin_ports(self.plugin_url))
        # A port designated lv2:enabled is the plugin's own bypass and takes precedence
        # over any port that merely looks like a bypass by its symbol.
        has_designated_bypass = any(info['is_bypass'] for info in ports)
        for info in ports:
            symbol = info['symbol']

            if not self.customize_lv2_controller(info):
                continue

            #logging.debug("Controller {} info =>\n{}!".format(symbol, info))
            #logging.debug(f"Controller {symbol} group => {info['group_symbol']}")

            try:
                if not info['is_bypass'] and self.type == "Audio Effect" and symbol.lower() in ("bypass", "enable"):
                    if has_designated_bypass:
                        # Redundant undesignated bypass/enable toggle => hide it so the
                        # designated one is the only bypass presented
                        info['not_on_gui'] = True
                    else:
                        # Detect a native bypass/enable toggle that is not designated as it should
                        info['is_bypass'] = True
                        # Deduce bypass logic => Assume default (initial) state is NOT bypassed
                        info['bypass_value'] = int(not info['value'])

                display_priority = info['display_priority']
                if info['group_display_priority'] > 0:
                    display_priority += 1000000 * info['group_display_priority']
                # Trigger (pprops:trigger) => fires a value, then the port is reset to its default (rest) value.
                # A trigger whose range lies either side of its default (e.g. -1/0/+1) is a nudge: turning the
                # knob up fires the maximum, down the minimum. Otherwise it is a one-shot that fires the maximum.
                if info['is_trigger']:
                    vmin = info['range']['min']
                    vmax = info['range']['max']
                    vdef = info['range']['default']
                    if vdef is None or vdef < vmin or vdef > vmax:
                        vdef = vmin
                    if info['is_integer']:
                        vmin, vmax, vdef = int(vmin), int(vmax), int(vdef)
                    options = {
                        'name': info['name'],
                        'group_symbol': info['group_symbol'],
                        'group_name': info['group_name'],
                        'value': vdef,
                        'value_default': vdef,
                        'value_min': vmin,
                        'value_max': vmax,
                        'is_toggle': False,
                        'is_trigger': True,
                        'is_integer': info['is_integer'],
                        'is_logarithmic': False,
                        'is_path': False,
                        'path_file_types': None,
                        'not_on_gui': info['not_on_gui'],
                        'display_priority': display_priority
                    }
                    if not vmin < vdef < vmax:
                        options['labels'] = ['trig']
                    zctrls[symbol] = zynthian_controller(self, symbol, options)
                    # A trigger's scale points label its values: a <sym>_set's are the labels of <sym>'s dynamic range
                    if len(info['scale_points']) > 1:
                        self.dyn_range_labels[symbol] = {int(p['value']): p['label'] for p in info['scale_points']}

                # If there is points info ...
                elif len(info['scale_points']) > 1:
                    labels = []
                    values = []
                    for p in info['scale_points']:
                        label = p['label']
                        # Add separation spaces to CamelCase long labels
                        if len(label) > 9:
                            label = camel_split_re.sub(' ', label)
                        labels.append(label)
                        values.append(p['value'])
                    zctrls[symbol] = zynthian_controller(self, symbol, {
                        'name': info['name'],
                        'group_symbol': info['group_symbol'],
                        'group_name': info['group_name'],
                        'value': info['value'],
                        'labels': labels,
                        'ticks': values,
                        'value_default': info['value'],
                        'value_min': values[0],
                        'value_max': values[-1],
                        'is_toggle': info['is_toggled'],
                        'is_trigger': info['is_trigger'],
                        'is_integer': info['is_integer'],
                        'is_logarithmic': False,
                        'is_bypass': info['is_bypass'],
                        'bypass_value': info['bypass_value'],
                        'is_path': False,
                        'path_file_types': None,
                        'not_on_gui': info['not_on_gui'],
                        'display_priority': display_priority
                    })

                # If it's a numeric controller ...
                elif info['is_integer']:
                    if info['is_toggled']:
                        if info['value'] == 0:
                            val = 'off'
                        else:
                            val = 'on'
                        zctrls[symbol] = zynthian_controller(self, symbol, {
                            'name': info['name'],
                            'group_symbol': info['group_symbol'],
                            'group_name': info['group_name'],
                            'value': val,
                            'labels': ['off', 'on'],
                            'ticks': [int(info['range']['min']), int(info['range']['max'])],
                            'value_default': val,
                            'value_min': int(info['range']['min']),
                            'value_max': int(info['range']['max']),
                            'is_toggle': True,
                            'is_trigger': False,
                            'is_integer': True,
                            'is_logarithmic': False,
                            'is_bypass': info['is_bypass'],
                            'bypass_value': info['bypass_value'],
                            'is_path': False,
                            'path_file_types': None,
                            'not_on_gui': info['not_on_gui'],
                            'display_priority': display_priority
                        })
                    else:
                        zctrls[symbol] = zynthian_controller(self, symbol, {
                            'name': info['name'],
                            'group_symbol': info['group_symbol'],
                            'group_name': info['group_name'],
                            'value': int(info['value']),
                            'value_default': int(info['value']),
                            'value_min': int(info['range']['min']),
                            'value_max': int(info['range']['max']),
                            'is_toggle': False,
                            'is_trigger': False,
                            'is_integer': True,
                            'is_logarithmic': info['is_logarithmic'],
                            'is_bypass': info['is_bypass'],
                            'bypass_value': info['bypass_value'],
                            'is_path': False,
                            'path_file_types': None,
                            'not_on_gui': info['not_on_gui'],
                            'display_priority': display_priority
                        })
                elif info['is_toggled']:
                    if info['value'] == 0:
                        val = 'off'
                    else:
                        val = 'on'
                    zctrls[symbol] = zynthian_controller(self, symbol, {
                        'name': info['name'],
                        'group_symbol': info['group_symbol'],
                        'group_name': info['group_name'],
                        'value': val,
                        'labels': ['off', 'on'],
                        'ticks': [info['range']['min'], info['range']['max']],
                        'value_default': val,
                        'value_min': info['range']['min'],
                        'value_max': info['range']['max'],
                        'is_toggle': True,
                        'is_trigger': False,
                        'is_integer': False,
                        'is_logarithmic': False,
                        'is_bypass': info['is_bypass'],
                        'bypass_value': info['bypass_value'],
                        'is_path': False,
                        'path_file_types': None,
                        'not_on_gui': info['not_on_gui'],
                        'display_priority': display_priority
                    })
                elif info['is_path']:
                    zctrls[symbol] = zynthian_controller(self, symbol, {
                        'name': info['name'],
                        'group_symbol': info['group_symbol'],
                        'group_name': info['group_name'],
                        'value': None,
                        'value_default': None,
                        'value_min': None,
                        'value_max': None,
                        'is_toggle': False,
                        'is_trigger': False,
                        'is_integer': False,
                        'is_logarithmic': False,
                        'is_path': True,
                        'path_file_types': info['path_file_types'],
                        'path_preload': info['path_preload'],
                        'not_on_gui': info['not_on_gui'],
                        'display_priority': display_priority
                    })
                else:
                    zctrls[symbol] = zynthian_controller(self, symbol, {
                        'name': info['name'],
                        'group_symbol': info['group_symbol'],
                        'group_name': info['group_name'],
                        'value': float(info['value']),
                        'value_default': float(info['value']),
                        'value_min': float(info['range']['min']),
                        'value_max': float(info['range']['max']),
                        'is_toggle': False,
                        'is_trigger': False,
                        'is_integer': False,
                        'is_logarithmic': info['is_logarithmic'],
                        'is_bypass': info['is_bypass'],
                        'bypass_value': info['bypass_value'],
                        'is_path': False,
                        'path_file_types': None,
                        'not_on_gui': info['not_on_gui'],
                        'display_priority': display_priority,
                        'envelope': info['envelope'],
                        'filter': info['filter'],
                        'drawbar': info['drawbar']
                    })

                if info['is_bypass']:
                    if self.bypass_zctrl is None:
                        self.bypass_zctrl = zctrls[symbol]
                    else:
                        # Only one bypass per processor => demote any extra one
                        zctrls[symbol].is_bypass = False

            # If control info is not OK
            except Exception as e:
                #logging.error(e)
                logging.exception(traceback.format_exc())

        # Setup zynthian bypass toggle
        if self.bypass_zctrl:
            # Reconfigure bypass zctrl to unify behaviour
            self.bypass_zctrl.set_options({"short_name": "bypass",
                                      "labels": ["inline", "bypass"],
                                      "ticks": [int(not self.bypass_zctrl.bypass_value), self.bypass_zctrl.bypass_value],
                                      "display_priority": 0})
        elif self.type == "Audio Effect":
            # Add jack-routing bypass zctrl
            self.bypass_zctrl = zctrls["bypass"] = zynthian_controller(self, 'bypass', {
                'name': "bypass",
                'is_toggle': True,
                'is_bypass': True,
                'bypass_value': 1,
                'value_max': 1,
                'value_default': 0,
                'value': 0,
                'processor': self,
                'labels': ['inline', 'bypass'],
                'ticks': [0, 1],
                "display_priority": 0
            })

        return zctrls

    def get_monitors_dict(self):
        self.proc_cmd("monitors")
        # Return current monitor values => No wait for the asynchronous response!
        return self.lv2_monitors_dict

    def get_controllers_dict(self, processor):
        # Get plugin static controllers
        zctrls = super().get_controllers_dict(processor)
        # Add plugin native controllers
        for zctrl in self.lv2_zctrl_dict.values():
            zctrl.set_options({"processor": processor})
        zctrls.update(self.lv2_zctrl_dict)
        return zctrls

    # ---------------------------------------------------------------------------
    # Trigger ports
    # ---------------------------------------------------------------------------

    # Most firings waiting to be sent. More are dropped (a fast spin of a nudge knob must not lag behind)
    TRIGGER_QUEUE_MAX = 32

    def get_trigger_hold(self):
        """Seconds to hold a fired trigger value, and then its rest value, before the next send.

        jalv applies every control change received during a period at the start of the next one, so a value and
        its reset sent in the same period would cancel out: the plugin would never see the trigger. Hold each
        for two jack periods (plus a margin), so the plugin runs at least once with each of them.
        """
        try:
            period = self.state_manager.jack_period
        except:
            period = None
        if not period:
            period = 1024 / 44100
        return 2 * period + 0.005

    def send_trigger_value(self, zctrl, value=None, coalesce=False):
        """Queue a trigger firing: the value is sent, held, then the port is reset to its rest value (LV2
        pprops:trigger => the host resets the port to its default after the run that saw it)

        zctrl : Trigger controller
        value : Value to fire (default: the controller's value)
        coalesce : True to replace a firing of the same controller still waiting (only the last value matters)
        """
        rest = zctrl.get_trigger_rest()
        if value is None:
            value = zctrl.value
        if value == rest:
            # Not a firing (e.g. restoring state) => just set the rest value
            self.send_controller_value_now(zctrl, rest)
            return
        if getattr(self, "trigger_cond", None) is None:
            # (created here: the engine classes do not share one __init__)
            self.trigger_queue = deque()
            self.trigger_cond = Condition()
            self.trigger_thread = None
        with self.trigger_cond:
            if coalesce:
                for i, item in enumerate(self.trigger_queue):
                    if item[0] is zctrl:
                        self.trigger_queue[i] = (zctrl, value, rest)
                        return
            if len(self.trigger_queue) >= self.TRIGGER_QUEUE_MAX:
                logging.debug(f"Trigger queue full, dropping '{zctrl.symbol}' => {value}")
                return
            self.trigger_queue.append((zctrl, value, rest))
            if self.trigger_thread is None:
                self.trigger_thread = Thread(target=self.trigger_thread_task, args=())
                self.trigger_thread.name = f"jalv_trigger_{self.nickname}"
                self.trigger_thread.daemon = True
                self.trigger_thread.start()
            self.trigger_cond.notify()

    def trigger_thread_task(self):
        while True:
            with self.trigger_cond:
                while not self.trigger_queue:
                    # Exit when idle for a while (started again by the next firing)
                    if not self.trigger_cond.wait(timeout=5.0) and not self.trigger_queue:
                        self.trigger_thread = None
                        return
                zctrl, value, rest = self.trigger_queue.popleft()
            try:
                hold = self.get_trigger_hold()
                self.send_controller_value_now(zctrl, value)
                sleep(hold)
                self.send_controller_value_now(zctrl, rest)
                sleep(hold)
            except Exception as e:
                logging.error(f"Can't send trigger '{zctrl.symbol}' => {e}")

    # ---------------------------------------------------------------------------
    # Dynamic range: a plugin that tells the host what a control port does now
    # ---------------------------------------------------------------------------
    #
    # LV2 control ports have a fixed range. A plugin whose control changes meaning (FM1Player: an endless knob of a
    # firmware, turning a parameter of the screen showing now, or a menu) can say what it does now with ports named
    # after it, for a control input <sym>:
    #   <sym>_val, <sym>_min, <sym>_max   control outputs: its value and range now (min == max: none, see below)
    #   <sym>_set                         a trigger input (pprops:trigger, resting below any range): sets the value
    #                                     (its scale points, if any, label the values of a range they cover)
    # While there is a range, the controller of <sym> has it (absolute: the GUI encoders, MIDI CC and its feedback
    # follow the real value), and its changes are sent through <sym>_set. Without one, <sym> is what the plugin
    # declares (FM1Player: a nudge, -1 / 0 / +1). jalv -p prints the outputs (#MON>) when they change: no polling.

    DYN_RANGE_HOLD = 0.5  # Seconds a value sent is kept, before the plugin's own value is shown again

    def dyn_range_find(self):
        """Find the controllers with a dynamic range (before the controller screens are made: their <sym>_set
        triggers are not shown, the controller of <sym> stands for them)"""
        self.dyn_range_ctrls = {}
        for symbol, zctrl in self.lv2_zctrl_dict.items():
            set_zctrl = self.lv2_zctrl_dict.get(symbol + "_set")
            if set_zctrl is not None and set_zctrl.is_trigger and not zctrl.is_path:
                self.dyn_range_ctrls[symbol] = set_zctrl
                set_zctrl.not_on_gui = True
                zctrl.dyn_range_hold = 0

    def dyn_range_command(self):
        """Have jalv print the outputs when they change (-p), if there are controllers with a dynamic range"""
        if self.dyn_range_ctrls:
            logging.info(f"Dynamic range controllers in {self.jackname}: {list(self.dyn_range_ctrls)}")
            if "-p" not in self.command:
                self.command.insert(1, "-p")
        elif "-p" in self.command:
            self.command.remove("-p")

    def dyn_range_monitor(self, msymbol):
        """A monitor value has been received: update the controller it describes"""
        symbol, _, suffix = msymbol.rpartition("_")
        if suffix not in ("val", "min", "max") or symbol not in self.dyn_range_ctrls:
            return
        try:
            vmin = self.lv2_monitors_dict[symbol + "_min"]
            vmax = self.lv2_monitors_dict[symbol + "_max"]
            val = self.lv2_monitors_dict[symbol + "_val"]
        except KeyError:
            return
        zctrl = self.lv2_zctrl_dict[symbol]
        if vmax > vmin:
            if not zctrl.engine_range or zctrl.value_min != vmin or zctrl.value_max != vmax:
                logging.debug(f"Dynamic range '{symbol}' => {vmin}..{vmax} = {val}")
                zctrl.set_engine_range(vmin, vmax, val, self.dyn_range_labels.get(symbol + "_set"))
                zctrl.dyn_range_hold = 0
            elif val != zctrl.value and monotonic() > zctrl.dyn_range_hold:
                # The plugin's own change (its panel, a preset ...): show it, and send it to the devices bound to it
                zctrl.set_value(val, False)
        elif zctrl.engine_range:
            logging.debug(f"Dynamic range '{symbol}' => none")
            zctrl.set_engine_range(None, None, None)

    def send_controller_value(self, zctrl):
        if zctrl.engine_range and zctrl.symbol in self.dyn_range_ctrls:
            # An absolute value, through the plugin's <sym>_set trigger (only the last of a fast turn matters)
            zctrl.dyn_range_hold = monotonic() + self.DYN_RANGE_HOLD
            self.send_trigger_value(self.dyn_range_ctrls[zctrl.symbol], round(zctrl.value), coalesce=True)
            return
        if zctrl.is_trigger and not zctrl.midi_cc and not zctrl.is_path:
            self.send_trigger_value(zctrl)
        else:
            self.send_controller_value_now(zctrl)

    def send_controller_value_now(self, zctrl, value=None):
        if value is None:
            value = zctrl.value
        if zctrl.midi_cc:
            try:
                lib_zyncore.zmop_send_ccontrol_change(zctrl.processor.chain.zmop_index,
                                                      zctrl.processor.midi_chan_engine,
                                                      zctrl.midi_cc,
                                                      zctrl.get_ctrl_midi_val())
            except Exception as e:
                logging.error(f"Can't send controller '{zctrl.symbol}' with CC{zctrl.midi_cc} to zmop {zctrl.processor.chain.zmop_index} => {e}")
        elif zctrl.graph_path is not None:
            if zctrl.is_path:
                if zctrl.value:
                    val = zctrl.value
                else:
                    # Some engines (Ratatouille, Neuralrack) doesn't reset the path property when sending the null string
                    val = '_'
                #logging.debug(f"set {zctrl.graph_path} {val}")
                self.proc_cmd(f"set {zctrl.graph_path} {val}")
            else:
                self.proc_cmd("set %d %.6f" % (zctrl.graph_path, value))
        else:
            if zctrl.is_path:
                if zctrl.value:
                    val = zctrl.value
                else:
                    # Some engines (Ratatouille, Neuralrack) doesn't reset the path property when sending the null string
                    val = '_'
                #logging.debug(f"{zctrl.symbol}={val}")
                self.proc_cmd(f"{zctrl.symbol}={val}")
            else:
                self.proc_cmd("%s=%.6f" % (zctrl.symbol, value))


# ------------------------------------------------------------------------------
# Jalv Engine Class => Engine for LV2 plugins
# ------------------------------------------------------------------------------

camel_split_re = re.compile(r'(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])|(?<=[A-Za-z])(?=[0-9])|(?<=[0-9])(?=[A-Za-z])')


class zynthian_engine_jalv(zynthian_engine_jalv_base):

    # ------------------------------------------------------------------------------
    # Custom plugin info
    # ------------------------------------------------------------------------------

    rbpi_version = os.environ.get('RBPI_VERSION', '')
    if "Raspberry Pi 4" in rbpi_version:
        rpi = "RPi4"
    elif "Raspberry Pi 3" in rbpi_version:
        rpi = "RPi3"
    else:
        rpi = "RPi2"

    # Plugins that required different GUI toolkit to that advertised or cannot run native GUI on Zynthian
    broken_ui = {
        # 'http://calf.sourceforge.net/plugins/Monosynth': {"RPi4:":True, "RPi3": False, "RPi2": False },
        # 'http://calf.sourceforge.net/plugins/Organ': {"RPi4:":True, "RPi3": False, "RPi2": False },
        # 'http://nickbailey.co.nr/triceratops': {"RPi4:":True, "RPi3": False, "RPi2": False },
        # 'http://code.google.com/p/amsynth/amsynth': {"RPi4:":True, "RPi3": False, "RPi2": False },
        # Disable because CPU usage and widget implemented in main UI
        'http://gareus.org/oss/lv2/tuna#one': {"RPi5": False, "RPi4": False, "RPi3": False, "RPi2": False},
        # Disable because CPU usage and widget implemented in main UI
        'http://gareus.org/oss/lv2/tuna#mod': {"RPi5": False, "RPi4": False, "RPi3": False, "RPi2": False},
        # "http://tytel.org/helm": {"RPi5": False, "RPi4": False, "RPi3": True, "RPi2": False},				 # Better CPU with gtk but only qt4 works on RPi4
        'https://git.code.sf.net/p/qmidiarp/arp': {"RPi5": "X11UI", "RPi4": "X11UI", "RPi3": "X11UI", "RPi2": "X11UI"},
        'https://git.code.sf.net/p/qmidiarp/lfo': {"RPi5": "X11UI", "RPi4": "X11UI", "RPi3": "X11UI", "RPi2": "X11UI"},
        'https://git.code.sf.net/p/qmidiarp/seq': {"RPi5": "X11UI", "RPi4": "X11UI", "RPi3": "X11UI", "RPi2": "X11UI"},
        'http://distrho.sf.net/plugins/3BandEQ': {"RPi5": False, "RPi4": False, "RPi3": False, "RPi2": False}
    }

    # For certain plugins its beneficial to set parameters not set
    # in preset files to their default values, for consistent loading
    # of preset files in the event of the parameter list being
    # extended from one plugin version to the next. For these we add
    # -D to the jalv argument list.

    plugins_custom_jalv_args = {
        'https://butoba.net/homepage/mimid.html': [ "-D" ]
    }

    dsp56300_plugins = ["Osirus", "OsTIrus", "Vavra", "Xenia", "JE8086", "NodalRed2x"]

    # ------------------------------------------------------------------------------
    # Native formats configuration (used by zynapi_install, preset converter, etc.)
    # ------------------------------------------------------------------------------

    plugin2native_ext = {
        "Dexed": "syx",
        "synthv1": "synthv1",
        "padthv1": "padthv1",
        "Obxd": "fxb"
        # "Helm": "helm"
    }

    plugin2preset2lv2_format = {
        "Dexed": "dx7syx",
        "synthv1": "synthv1",
        "padthv1": "padthv1",
        "Obxd": "obxdfxb"
        # "Helm": "helm"
    }

    plugin2native_presets_dir = {
        "TAL U-No-LX-V2": "/zynthian/zynthian-my-data/presets/TAL-U-No-LX",
        "Vavra": "/zynthian/zynthian-my-data/presets/Vavra",
        "Xenia": "/zynthian/zynthian-my-data/presets/Xenia"
    }

    # ---------------------------------------------------------------------------
    # Custom controller pages
    # ---------------------------------------------------------------------------

    plugin_ctrl_info = {
        "ctrls": {
            'breath': [2, 64],
            'volume': [7, 98],
            'panning': [10, 64],
            'modulation wheel': [1, 0],
            'expression': [11, 64],
            'filter cutoff': [74, 64],
            'filter resonance': [71, 64],
            'reverb': [91, 127],
            'chorus': [93, 127]
        },
        "ctrl_screens": {
            '_default_synth': ['modulation wheel'],
            'Calf Monosynth': ['modulation wheel'],
            'Calf Organ': [],
            'Dexed': [],
            'Fabla': [],
            'Foo YC20 Organ': [],
            'Helm': [],
            'MDA DX10': ['volume', 'modulation wheel'],
            'MDA JX10': ['volume', 'modulation wheel'],
            'MDA ePiano': ['volume', 'modulation wheel'],
            'MDA Piano': ['volume', 'modulation wheel'],
            'Nekobi': [],
            'Noize Mak3r': [],
            'Obxd': ['modulation wheel'],
            'Pianoteq 7 Stage': [],
            'Pianoteq 8 Stage': [],
            'Pianoteq 9 Stage': [],
            'Pianoteq 7': [],
            'Pianoteq 8': [],
            'Pianoteq 9': [],
            'Raffo Synth': [],
            'Red Zeppelin 5': [],
            'reMID': ['volume'],
            'String machine': [],
            'synthv1': [],
            'Surge': ['modulation wheel'],
            'padthv1': [],
            'VirtualJV': ['modulation wheel', 'expression', 'reverb', 'chorus'],
            'Vex': [],
            'amsynth': ['modulation wheel'],
            'JC303': [],
            'Novachord': []
        }
    }

    # ----------------------------------------------------------------------------
    # ZynAPI variables
    # ----------------------------------------------------------------------------

    zynapi_instance = None

    # ----------------------------------------------------------------------------
    # Initialization
    # ----------------------------------------------------------------------------

    def __init__(self, eng_code, state_manager, dryrun=False, jackname=None):
        zynthian_engine.__init__(self, state_manager)

        self.proc_poll_thread = None
        self.restart_lock = RLock()  # Serializes restarting (crash recovery) and stopping jalv
        self.restart_times = deque()  # monotonic() of the recent automatic restarts

        self.save_bank = None
        self.save_preset_uri = None

        if state_manager:
            self.eng_info = self.chain_manager.engine_info[eng_code]
        else:
            self.eng_info = zynthian_lv2.get_engines()[eng_code]

        self.type = self.eng_info["TYPE"]
        self.name = "Jalv/" + self.eng_info["NAME"]
        self.nickname = eng_code
        self.plugin_name = self.eng_info["NAME"]
        self.plugin_url = self.eng_info['URL']

        self.bypass_zctrl = None

        # WARNING Show all controllers for Gareus Meters, as they seem to be wrongly marked with property "not_on_gui"
        if self.plugin_url.startswith("http://gareus.org/oss/lv2/meters"):
            self.ignore_not_on_gui = True
        else:
            self.ignore_not_on_gui = False

        self.custom_gui_generation = None

        self.native_gui = False
        self.minimize_native_gui = False
        if 'UI' in self.eng_info:
            if self.plugin_url in self.broken_ui:
                self.native_gui = self.broken_ui[self.plugin_url][self.rpi]
            else:
                self.native_gui = self.eng_info['UI']

        if not dryrun:
            if jackname:
                self.jackname = jackname
            else:
                self.jackname = self.chain_manager.get_next_jackname(self.plugin_name)

            logging.debug("CREATING JALV ENGINE => {}".format(self.jackname))

            if self.config_remote_display() and self.native_gui:
                if self.native_gui == "UI":
                    self.command = ["jalv", "-s", "-n", self.jackname, self.plugin_url]
                else:
                    if self.native_gui == "Qt5UI":
                        jalv_bin = "jalv.qt5"
                    elif self.native_gui == "Qt4UI":
                        # jalv_bin = "jalv.qt4"
                        jalv_bin = "jalv.gtk3"
                    else:  # elif self.native_gui=="X11UI":
                        jalv_bin = "jalv.gtk3"
                        if not self.native_gui:
                            self.minimize_native_gui = True
                    self.command = [jalv_bin, "--jack-name", self.jackname, self.plugin_url]
            else:
                self.command = ["jalv", "-n", self.jackname, self.plugin_url]
                # Some plugins need a X11 display for running headless (QT5, QT6),
                # but some others can't run headless if there is a valid DISPLAY defined
                if not self.plugin_name.endswith("v1"):
                    self.command_env['DISPLAY'] = "X"

            # Add custom (per-plugin) jalv arguments:
            if self.plugin_url in self.plugins_custom_jalv_args:
                self.command = self.command[:1] + self.plugins_custom_jalv_args[self.plugin_url] + self.command[1:]

            # Use jalv's development version =>
            #self.command[0] = "/zynthian/zynthian-sw/jalv_asyncli/build/" + self.command[0]
            self.command_prompt = ">"
            # Jalv which uses PWD as the root for presets
            self.command_cwd = zynthian_engine.my_data_dir + "/presets/lv2"

            # Setup MIDI Controllers
            self._ctrls = []
            self._ctrl_screens = []

            # Search for a custom controller config for this plugin
            module_name = f"zyngine.ctrlinfo.ctrlinfo_{self.plugin_name}"
            if module_name in sys.modules:
                try:
                    self._ctrls = getattr(sys.modules[module_name], "ctrls", None)
                    self._ctrl_screens = getattr(sys.modules[module_name], "ctrl_screens", None)
                    logging.info("Using custom MIDI controllers file for '{}'.".format(self.plugin_name))
                except Exception as e:
                    logging.error(f"Wrong ctrlinfo module => {e}")

            # If not available or wrong, take from hardcoded controller configs
            if not self._ctrls or not self._ctrl_screens:
                self._ctrls = []
                self._ctrl_screens = []
                try:
                    if self.plugin_name in self.plugin_ctrl_info['ctrl_screens']:
                        logging.info("Using custom MIDI controllers for '{}'.".format(self.plugin_name))
                        ctrl_screens = self.plugin_ctrl_info['ctrl_screens'][self.plugin_name]
                    elif self.type == 'MIDI Synth':
                        logging.info("Using default MIDI controllers for '{}'.".format(self.plugin_name))
                        ctrl_screens = self.plugin_ctrl_info['ctrl_screens']['_default_synth']
                    else:
                        ctrl_screens = None
                    if ctrl_screens:
                        self._ctrl_screens = [['MIDI Controllers', copy.copy(ctrl_screens)]]
                        for ctrl_name in ctrl_screens:
                            self._ctrls.append([ctrl_name] + self.plugin_ctrl_info['ctrls'][ctrl_name])
                except Exception as e:
                    logging.error(f"Error setting MIDI controllers for '{self.plugin_name}' => {e}")

            #logging.debug(f"CTRLS => {self._ctrls}")
            #logging.debug(f"CTRL_SCREENS => {self._ctrl_screens}")

            # Reload LV2 data if bundles were added or updated
            zynthian_lv2.check_lv2_changes()

            # Generate LV2-Plugin Controllers
            self.lv2_monitors_dict = {}
            self.lv2_zctrl_dict = self.get_lv2_controllers_dict()
            self.dyn_range_find()
            self.generate_ctrl_screens(self.lv2_zctrl_dict)

            # Look for a custom GUI
            self.custom_gui_fpath = self.get_custom_gui_fpath()

            # Instance jalv host with the plugin URI
            self.dyn_range_command()
            output = self.start()
            # Get Plugin & Jack names from Jalv starting text ...
            if output:
                for line in output.split("\n"):
                    if line[0:10] == "JACK Name:":
                        self.jackname = line[11:].strip()
                        logging.debug("Jack Name => {}".format(self.jackname))
                        break

        # Get bank & presets info
        self.load_preset_info()

        self.reset()

    def load_preset_info(self):
        # The plugin may have rewritten its presets when jalv instantiated it => regenerate the cache if so
        try:
            zynthian_lv2.refresh_plugin_presets_cache(self.plugin_url, self.plugin_name)
        except Exception as e:
            logging.error(f"Can't refresh presets cache for '{self.plugin_name}' => {e}")
        self.preset_info = zynthian_lv2.get_plugin_presets_cache(self.plugin_name)

    def get_pref_key(self):
        """Engine preferences are per plugin, whatever the instance"""
        return self.plugin_url

    def get_custom_gui_widgets(self):
        """The zynthian widgets declared in the LV2 data for this plugin (plugin bundle or extension bundles,
        built-in or user), the default one first"""
        try:
            return zynthian_lv2.get_plugin_zyngui_widgets(self.plugin_url)
        except Exception as e:
            # A widget problem must never prevent the plugin from loading
            logging.error(f"Can't get zynthian widgets for '{self.plugin_name}' => {e}")
            return []

    def get_custom_gui_fpath(self):
        """Find the zynthian widget for this plugin: the one the user chose, or else the default one of
        the zyngui:widget UIs declared in the LV2 data."""
        self.custom_gui_generation = (zynthian_lv2.lv2_generation, engine_prefs.generation)
        self.custom_gui_help_fpath = None
        uri = self.get_custom_gui_widget()
        for widget in self.get_custom_gui_widgets():
            if widget['uri'] == uri:
                logging.info(f"Using {'user' if widget['user'] else 'built-in'} zynthian widget <{widget['uri']}> from '{widget['fpath']}'")
                self.custom_gui_help_fpath = widget['help']
                return widget['fpath']
        return None

    def set_custom_gui_widget(self, uri):
        if super().set_custom_gui_widget(uri):
            self.refresh_custom_gui()
            return True
        return False

    def refresh_custom_gui(self):
        """Look for the widget again if LV2 data changed (widget bundle added, removed or updated) or if the
        user chose another widget"""
        zynthian_lv2.check_lv2_changes()
        if self.custom_gui_generation != (zynthian_lv2.lv2_generation, engine_prefs.generation):
            fpath = self.get_custom_gui_fpath()
            if fpath != self.custom_gui_fpath:
                logging.info(f"Widget for '{self.plugin_name}' changed: {self.custom_gui_fpath} => {fpath}")
                self.custom_gui_fpath = fpath

    # ---------------------------------------------------------------------------
    # Subprocess Management & IPC
    # ---------------------------------------------------------------------------

    # Resize and minimize window for auto-generated native GUIs
    def minimize_autogenerated_gui(self):
        if self.minimize_native_gui:
            count = 0
            while count < 5:
                try:
                    window_id = check_output(["xdotool", "getactivewindow"], env=self.command_env, stderr=STDOUT)
                    if int(window_id) > 0:
                        check_output(["xdotool", "windowsize", window_id, "500", "500"], env=self.command_env, stderr=STDOUT)
                        check_output(["xdotool", "windowminimize", window_id], env=self.command_env, stderr=STDOUT)
                        return True
                except Exception as e:
                    pass
                sleep(0.1)
                count += 1
            return False
        return None

    # ---------------------------------------------------------------------------
    # MIDI Channel Management
    # ---------------------------------------------------------------------------

    def set_midi_chan(self, processor):
        super().set_midi_chan(processor)
        if self.plugin_name == "Triceratops":
            self.lv2_zctrl_dict["midi_channel"].set_value(processor.midi_chan + 1.5)
        elif self.plugin_name.startswith("SO-"):
            self.lv2_zctrl_dict["channel"].set_value(processor.midi_chan)
        elif self.plugin_name in self.dsp56300_plugins:
            processor.midi_chan_engine = 0
            lib_zyncore.zmop_set_midi_chan_trans(processor.chain.zmop_index,
                                                 processor.midi_chan,
                                                 processor.midi_chan_engine)

    # ----------------------------------------------------------------------------
    # Bank Managament
    # ----------------------------------------------------------------------------

    def get_bank_list(self, processor=None):
        bank_list = []
        for bank_label, info in self.preset_info.items():
            if info['bank_url'] is None:
                bank_uri = ""
            else:
                bank_uri = str(info['bank_url'])
            bank_list.append((bank_uri, None, bank_label, None))
        if len(bank_list) == 0:
            bank_list.append(("", None, "None", None))
        return bank_list

    def set_bank(self, processor, bank):
        return True

    def get_user_bank_urid(self, bank_name):
        return "file://{}/presets/lv2/{}.presets.lv2/{}".format(self.my_data_dir,
                                                                zynthian_engine_jalv.sanitize_text(self.plugin_name),
                                                                zynthian_engine_jalv.sanitize_text(bank_name))

    def create_user_bank(self, bank_name):
        bundle_path = "{}/presets/lv2/{}.presets.lv2".format(
            self.my_data_dir, zynthian_engine_jalv.sanitize_text(self.plugin_name))
        fpath = bundle_path + "/manifest.ttl"

        bank_id = zynthian_engine_jalv.sanitize_text(bank_name)
        bank_ttl = "\n<{}>\n".format(bank_id)
        bank_ttl += "\ta pset:Bank ;\n"
        bank_ttl += "\tlv2:appliesTo <{}> ;\n".format(self.plugin_url)
        bank_ttl += "\trdfs:label \"{}\" .\n".format(bank_name)

        # The bundle doesn't exist until the first user preset of this plugin is saved
        if not os.path.isfile(fpath):
            os.makedirs(bundle_path, exist_ok=True)
            bank_ttl = ("@prefix lv2: <http://lv2plug.in/ns/lv2core#> .\n"
                        "@prefix pset: <http://lv2plug.in/ns/ext/presets#> .\n"
                        "@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .\n") + bank_ttl

        with open(fpath, 'a+') as f:
            f.write(bank_ttl)

        # Cache is updated when saving the preset

    def rename_user_bank(self, bank, new_bank_name):
        if self.is_preset_user(bank):
            try:
                # TODO: This changes position of bank in list - Suggest using bank URI as key in preset_info
                zynthian_engine_jalv.lv2_rename_bank(bank[0], new_bank_name)
            except Exception as e:
                logging.error(e)

            # Update cache
            self.chain_manager.reload_engine_preset_info(self.nickname)
            #try:
            #    self.preset_info[new_bank_name] = self.preset_info.pop(bank[2])
            #    zynthian_lv2.save_plugin_presets_cache(self.plugin_name, self.preset_info)
            #except Exception as e:
            #    logging.error(e)

    def remove_user_bank(self, bank):
        if self.is_preset_user(bank):
            try:
                zynthian_engine_jalv.lv2_remove_bank(bank)
            except Exception as e:
                logging.error(e)

            # Update cache
            self.chain_manager.reload_engine_preset_info(self.nickname)
            #if bank[2] in self.preset_info:
            #    try:
            #        self.preset_info.pop(bank[2])
            #        zynthian_lv2.save_plugin_presets_cache(self.plugin_name, self.preset_info)
            #    except Exception as e:
            #        logging.error(e)

    def delete_user_bank(self, bank):
        if self.is_preset_user(bank):
            try:
                for preset in list(self.preset_info[bank[2]]['presets']):
                    # delete_preset takes a preset list entry (url, None, label, bank url), not the url alone
                    self.delete_preset(bank, (preset['url'], None, preset['label'], bank[0]), refresh_cache=False)
                self.remove_user_bank(bank)
                # TODO: self.processors[0].load_preset_list()
            except Exception as e:
                logging.error(e)

    # ----------------------------------------------------------------------------
    # Preset Management
    # ----------------------------------------------------------------------------

    def get_preset_list(self, bank, processor=None):
        preset_list = []
        try:
            for info in self.preset_info[bank[2]]['presets']:
                title = info['label'].replace("_", " ").strip()
                preset_list.append([info['url'], None, title, bank[0]])
        except:
            preset_list.append(("", None, "", None))

        return preset_list

    def set_preset(self, processor, preset, preload=False):
        if not preset[0]:
            return
        self.proc_cmd(f"preset {preset[0]}")
        return True

    def cmp_presets(self, preset1, preset2):
        try:
            if preset1[0] == preset2[0]:
                return True
            else:
                return False
        except:
            return False

    def is_preset_user(self, preset):
        return isinstance(preset[0], str) and preset[0].startswith(f"file://{self.my_data_dir}/presets/lv2/")

    def preset_exists(self, bank, preset_name):
        # TODO: This would be more robust using URI but that is created dynamically by save_preset()
        if not bank or bank[2] not in self.preset_info:
            return False
        try:
            for preset in self.preset_info[bank[2]]['presets']:
                if preset['label'] == preset_name:
                    return True
        except Exception as e:
            logging.error(e)
        return False

    def save_preset(self, bank, preset_name):
        if not bank:
            self.save_bank = ["", None, "None", None]
        else:
            self.save_bank = bank

        # Reset save_uri
        self.save_preset_uri = None
        # Send "save preset" command to jalv
        if self.save_bank[0]:
            cmd = f"save preset {self.save_bank[0]},{preset_name}"
        else:
            cmd = f"save preset {preset_name}"
        #logging.debug(f"SAVE PRESET COMMAND => {cmd}")
        self.proc_cmd(cmd)
        # Wait for save preset feedback
        i = 0
        while i < 20 and self.save_preset_uri is None:
            sleep(0.1)
            i += 1
        return self.save_preset_uri

    # Currently not used
    def add_preset(self, preset_uri, preset_name):
        logging.info(f"Add preset '{preset_name}' => {preset_uri}")
        # TODO: Re-order cache after adding!
        # Add to cache
        try:
            # Add bank if needed
            if self.save_bank[2] not in self.preset_info:
                self.preset_info[self.save_bank[2]] = {
                    'bank_url': self.save_bank[0],
                    'presets': []
                }
            # Add preset
            if not self.preset_exists(self.save_bank, preset_name):
                self.preset_info[self.save_bank[2]]['presets'].append(
                    {'label': preset_name,
                     "url": preset_uri})
                # Save presets cache
                zynthian_lv2.save_plugin_presets_cache(self.plugin_name, self.preset_info)
                # If added, return true
                return True
        except Exception as e:
            logging.error(e)
        return False

    def delete_preset(self, bank, preset, refresh_cache=True):
        if self.is_preset_user(preset):
            try:
                # Remove from LV2 ttl
                zynthian_engine_jalv.lv2_remove_preset(preset[0])
                # Remove from  cache
                if refresh_cache:
                    self.chain_manager.reload_engine_preset_info(self.nickname)
                    #for i, p in enumerate(self.preset_info[bank[2]]['presets']):
                    #    if p['url'] == preset[0]:
                    #        del self.preset_info[bank[2]]['presets'][i]
                    #        zynthian_lv2.save_plugin_presets_cache(self.plugin_name, self.preset_info)
                    #        break
            except Exception as e:
                logging.error(e)

        # Return number of remaining presets in bank
        try:
            n = len(self.preset_info[bank[2]]['presets'])
            if n > 0:
                return n
        except Exception as e:
            pass
        # If user bank is empty, delete it!
        zynthian_engine_jalv.lv2_remove_bank(bank)
        return 0

    def rename_preset(self, bank, preset, new_preset_name):
        if self.is_preset_user(preset):
            try:
                # Update LV2 ttl
                zynthian_engine_jalv.lv2_rename_preset(preset[0], new_preset_name)
                # Update cache
                self.chain_manager.reload_engine_preset_info(self.nickname)
                #for i, p in enumerate(self.preset_info[bank[2]]['presets']):
                #    if p['url'] == preset[0]:
                #        self.preset_info[bank[2]]['presets'][i]['label'] = new_preset_name
                #        zynthian_lv2.save_plugin_presets_cache(self.plugin_name, self.preset_info)
                #        break
            except Exception as e:
                logging.error(e)

    # ----------------------------------------------------------------------------
    # Controllers Managament
    # ----------------------------------------------------------------------------

    # Customize the data for a LV2 controller
    # Returns False if controller must be ignored
    def customize_lv2_controller(self, info):
        # Restrict to Channel 1 for DSP56300 plugins
        # TODO => Implement multi-timbral jalv engines
        if self.plugin_name in self.dsp56300_plugins:
            parts = info['name'].split(" ")
            if parts[0] == "Ch":
                if parts[1] == "1":
                    info['name'] = info['name'][5:]
                else:
                    return False
        return True

    # ---------------------------------------------------------------------------
    # API methods
    # ---------------------------------------------------------------------------

    @classmethod
    def init_zynapi_instance(cls, eng_code):
        if cls.zynapi_instance and cls.zynapi_instance.nickname != eng_code:
            cls.zynapi_instance.stop()
            cls.zynapi_instance = None

        if not cls.zynapi_instance:
            cls.zynapi_instance = cls(eng_code, None, True)
        else:
            logging.debug(
                "\n\n********** REUSING INSTANCE for '{}'***********".format(eng_code))

    @classmethod
    def refresh_zynapi_instance(cls):
        if cls.zynapi_instance:
            zynthian_lv2.generate_presets_cache_workaround()
            zynthian_lv2.generate_plugin_presets_cache(cls.zynapi_instance.plugin_url)
            eng_code = cls.zynapi_instance.nickname
            cls.zynapi_instance.stop()
            cls.zynapi_instance = cls(eng_code, None, True)

    @classmethod
    def zynapi_get_banks(cls):
        banks = []
        for b in cls.zynapi_instance.get_bank_list():
            if b[2]:
                banks.append({
                    'text': b[2],
                    'name': b[2],
                    'fullpath': b[0],
                    'raw': b,
                    'readonly': False if not b[0] or b[0].startswith("file:///") else True
                })
        return banks

    @classmethod
    def zynapi_get_presets(cls, bank):
        presets = []
        for p in cls.zynapi_instance.get_preset_list(bank['raw']):
            if p[2]:
                presets.append({
                    'text': p[2],
                    'name': p[2],
                    'fullpath': p[0],
                    'raw': p,
                    'readonly': False if not p[0] or p[0].startswith("file:///") else True
                })
        return presets

    @classmethod
    def zynapi_rename_bank(cls, bank_path, new_bank_name):
        if bank_path.startswith("file:///"):
            cls.lv2_rename_bank(bank_path, new_bank_name)
            cls.refresh_zynapi_instance()
        else:
            raise Exception("Bank is read-only!")

    @classmethod
    def zynapi_remove_bank(cls, bank_path):
        if bank_path.startswith("file:///"):
            bundle_path, bank_name = os.path.split(bank_path)
            bundle_path = bundle_path[7:]
            shutil.rmtree(bundle_path)
            cls.refresh_zynapi_instance()
        else:
            raise Exception("Bank is read-only")

    @classmethod
    def zynapi_rename_preset(cls, preset_path, new_preset_name):
        if preset_path.startswith("file:///"):
            cls.lv2_rename_preset(preset_path, new_preset_name)
            cls.refresh_zynapi_instance()
        else:
            raise Exception("Preset is read-only!")

    @classmethod
    def zynapi_remove_preset(cls, preset_path):
        if preset_path.startswith("file:///"):
            cls.lv2_remove_preset(preset_path)
            cls.refresh_zynapi_instance()
        else:
            raise Exception("Preset is read-only")

    @classmethod
    def zynapi_download(cls, fullpath):
        if fullpath.startswith("file:///"):
            bundle_path, bank_name = os.path.split(fullpath)
            bundle_path = bundle_path[7:]
            return bundle_path
        else:
            raise Exception("Bank is not downloadable!")

    @classmethod
    def zynapi_install(cls, dpath, bank_path):
        fname, ext = os.path.splitext(dpath)
        native_ext = cls.zynapi_get_native_ext()

        # Try to copy LV2 bundles ...
        if os.path.isdir(dpath):
            # Find manifest.ttl
            manifest_files = check_output(["find", dpath, "-type", "f", "-iname", "manifest.ttl"]).decode("utf-8").split("\n")
            # Copy LV2 bundle directories to destiny ...
            count = 0
            for f in manifest_files:
                bpath, fname = os.path.split(f)
                head, bname = os.path.split(bpath)
                if bname:
                    shutil.rmtree(zynthian_engine.my_data_dir +"/presets/lv2/" + bname, ignore_errors=True)
                    shutil.move(bpath, zynthian_engine.my_data_dir + "/presets/lv2/")
                    count += 1
            if count > 0:
                cls.refresh_zynapi_instance()
                return

        # Else, try to convert from native format ...
        if native_ext and (os.path.isdir(dpath) or ext[1:].lower() == native_ext):
            preset2lv2_cmd = ["preset2lv2", cls.zynapi_get_preset2lv2_format(), dpath]
            try:
                res = check_output(preset2lv2_cmd, stderr=STDOUT, cwd="/tmp").decode("utf-8")
                for bname in re.compile("Bundle '(.*)' generated").findall(res):
                    bpath = "/tmp/" + bname
                    logging.debug("Copying LV2-Bundle '{}' ...".format(bpath))
                    shutil.rmtree(zynthian_engine.my_data_dir + "/presets/lv2/" + bname, ignore_errors=True)
                    shutil.move(bpath, zynthian_engine.my_data_dir + "/presets/lv2/")
                cls.refresh_zynapi_instance()
            except Exception as e:
                raise Exception("Conversion from {} to LV2 failed! => {}".format(native_ext, e))

        # Else, try to copy to the native preset directory and run the preset regeneration script ...
        else:
            try:
                native_presets_dir = cls.plugin2native_presets_dir[cls.zynapi_instance.plugin_name]
                parts = os.path.split(dpath)
                shutil.rmtree(native_presets_dir + "/" + parts[1], ignore_errors=True)
                shutil.move(dpath, native_presets_dir)
                check_output(["regenerate_lv2_presets.sh", cls.zynapi_instance.plugin_url, "NO_LV2_CACHE_REGENERATION"])
                cls.refresh_zynapi_instance()
            except:
                raise Exception("Unknown preset format: {}".format(native_ext))

    @classmethod
    def zynapi_get_formats(cls):
        formats = "zip,tgz,tar.gz,tar.bz2,tar.xz"
        fmt = cls.zynapi_get_native_ext()
        if fmt:
            formats = fmt + "," + formats
        return formats

    @classmethod
    def zynapi_martifact_formats(cls):
        fmt = cls.zynapi_get_native_ext()
        if fmt:
            return fmt
        else:
            return "lv2"

    @classmethod
    def zynapi_get_native_ext(cls):
        try:
            return cls.plugin2native_ext[cls.zynapi_instance.plugin_name]
        except:
            return None

    @classmethod
    def zynapi_get_preset2lv2_format(cls):
        try:
            return cls.plugin2preset2lv2_format[cls.zynapi_instance.plugin_name]
        except:
            return None

    # --------------------------------------------------------------------------
    # LV2 Bundle TTL file manipulations
    # --------------------------------------------------------------------------

    @staticmethod
    def ttl_read_parts(fpath):
        with open(fpath, 'r') as f:
            data = f.read()
            parts = data.split(".\n")
        return parts

    @staticmethod
    def ttl_write_parts(fpath, parts):
        with open(fpath, 'w') as f:
            data = ".\n".join(parts)
            f.write(data)
            # logging.debug(data)

    @staticmethod
    def lv2_rename_bank(bank_path, new_bank_name):
        bank_path = bank_path[7:]
        bundle_path, bank_dname = os.path.split(bank_path)

        man_fpath = bundle_path + "/manifest.ttl"
        parts = zynthian_engine_jalv.ttl_read_parts(man_fpath)

        bmre1 = re.compile(r"<{}>".format(bank_dname))
        bmre2 = re.compile(r"(.*)a pset:Bank ;")
        brre = re.compile(r"([\s]+rdfs:label[\s]+\").*(\" )")
        for i, p in enumerate(parts):
            if bmre1.search(p) and bmre2.search(p):
                new_bank_name = zynthian_engine_jalv.sanitize_text(new_bank_name)
                parts[i] = brre.sub(lambda m, name=new_bank_name: m.group(1) + name + m.group(2), p)
                zynthian_engine_jalv.ttl_write_parts(man_fpath, parts)
                return

        raise Exception("Format doesn't match!")

    @staticmethod
    def lv2_rename_preset(preset_path, new_preset_name):
        preset_path = preset_path[7:]
        bundle_path, preset_fname = os.path.split(preset_path)

        man_fpath = bundle_path + "/manifest.ttl"
        man_parts = zynthian_engine_jalv.ttl_read_parts(man_fpath)
        prs_parts = zynthian_engine_jalv.ttl_read_parts(preset_path)

        bmre1 = re.compile(r"<{}>".format(preset_fname))
        bmre2 = re.compile(r"(.*)a pset:Preset ;")
        brre = re.compile(r"([\s]+rdfs:label[\s]+\").*(\" )")

        renamed = False
        for i, p in enumerate(man_parts):
            if bmre1.search(p) and bmre2.search(p):
                new_preset_name = zynthian_engine_jalv.sanitize_text(new_preset_name)
                man_parts[i] = brre.sub(lambda m, name=new_preset_name: m.group(1) + name + m.group(2), p)
                zynthian_engine_jalv.ttl_write_parts(man_fpath, man_parts)
                renamed = True  # TODO: This overrides subsequent assertion in prs_parts
                break

        for i, p in enumerate(prs_parts):
            if bmre2.search(p):
                # new_preset_name = zynthian_engine_jalv.sanitize_text(new_preset_name)
                prs_parts[i] = brre.sub(lambda m: m.group(1) + new_preset_name + m.group(2), p)
                zynthian_engine_jalv.ttl_write_parts(preset_path, prs_parts)
                renamed = True
                break

        if not renamed:
            raise Exception("Format doesn't match!")

    @staticmethod
    def lv2_remove_preset(preset_path):
        logging.debug(f"Removing LV2 preset '{preset_path}'")
        preset_path = preset_path[7:]
        bundle_path, preset_fname = os.path.split(preset_path)

        man_fpath = bundle_path + "/manifest.ttl"
        parts = zynthian_engine_jalv.ttl_read_parts(man_fpath)

        bmre1 = re.compile(r"<{}>".format(preset_fname))
        bmre2 = re.compile(r"(.*)a pset:Preset ;")
        for i, p in enumerate(parts):
            if bmre1.search(p) and bmre2.search(p):
                del parts[i]
                zynthian_engine_jalv.ttl_write_parts(man_fpath, parts)
                os.remove(preset_path)
                return True
        return False

    @staticmethod
    #   Remove a preset bank
    #   bank: Bank object to remove
    #   Returns: True on success
    def lv2_remove_bank(bank):
        logging.debug(f"Removing LV2 bank '{bank[0]}'")
        # The bank URI is file://<bundle>/<bank id>: the id is the sanitized bank name, not its label (bank[2])
        if not bank[0] or not bank[0].startswith("file://"):
            return False
        bundle_path, bank_id = os.path.split(bank[0][7:])
        man_fpath = bundle_path + "/manifest.ttl"
        try:
            parts = zynthian_engine_jalv.ttl_read_parts(man_fpath)
        except Exception as e:
            logging.error(f"Can't read {man_fpath} => {e}")
            return False

        # The bank's subject may be relative to the bundle (as written by create_user_bank) or absolute
        bank_ref = r"<(?:{}|{})>".format(re.escape(bank_id), re.escape(bank[0]))
        # lilv rewrites the manifest when saving presets, so the statements may come in any order
        bsre = re.compile(r"^\s*{}\s".format(bank_ref), re.MULTILINE)
        btre = re.compile(r"\sa\s+pset:Bank\s*[;,]?\s")
        removed = False
        for i, p in enumerate(parts):
            if bsre.search(p) and btre.search(p + "\n"):
                del parts[i]
                zynthian_engine_jalv.ttl_write_parts(man_fpath, parts)
                removed = True
                break

        # Remove the bank reference from the presets that still link to it
        brre = re.compile(r"^\s*pset:bank\s+{}\s*([;.])\s*$".format(bank_ref))
        for fname in os.listdir(bundle_path):
            if not fname.endswith(".ttl") or fname == "manifest.ttl":
                continue
            fpath = os.path.join(bundle_path, fname)
            with open(fpath) as ttl:
                lines = ttl.readlines()
            changed = False
            for index in range(len(lines) - 1, -1, -1):
                m = brre.match(lines[index])
                if not m:
                    continue
                del lines[index]
                changed = True
                if m.group(1) == ".":
                    # It was the last statement of the subject: the previous one ends it now
                    prev = index - 1
                    while prev >= 0 and not lines[prev].strip():
                        prev -= 1
                    if prev >= 0 and lines[prev].rstrip().endswith(";"):
                        lines[prev] = lines[prev].rstrip()[:-1].rstrip() + " .\n"
            if changed:
                zynthian_engine.remove_double_spacing(lines)
                with open(fpath, "w") as ttl:
                    ttl.writelines(lines)
        return removed

    @staticmethod
    def sanitize_text(text):
        # Remove bad chars
        bad_chars = ['.', ',', ';', ':', '!', '*', '+', '?', '@', '&', '$', '%', '=',
                     '"', '\'', '`', '/', '\\', '^', '<', '>', '[', ']', '(', ')', '{', '}']
        for i in bad_chars:
            text = text.replace(i, ' ')

        # Strip and replace (multi)spaces by single underscore
        text = '_'.join(text.split())
        text = '_'.join(filter(None, text.split('_')))

        return text

# ******************************************************************************
