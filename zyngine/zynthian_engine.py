# ******************************************************************************
# ZYNTHIAN PROJECT: Zynthian Engine (zynthian_engine)
#
# zynthian_engine is the base class for the Zynthian Synth Engine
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
import subprocess
import re
import json
import glob
import copy
import logging
import pexpect
import fnmatch
import pyliblo3 as liblo
from time import sleep

import zynconf
import zynautoconnect
import zyngine.zynthian_controller as zynthian_controller
from zyngine.zynthian_engine_prefs import engine_prefs

# --------------------------------------------------------------------------------
# Basic Engine Class: Spawn a process & manage IPC communication using pexpect
# --------------------------------------------------------------------------------


class zynthian_basic_engine:

    # ---------------------------------------------------------------------------
    # Data dirs
    # ---------------------------------------------------------------------------

    ui_dir = os.environ.get('ZYNTHIAN_UI_DIR', "/zynthian/zynthian-ui")
    config_dir = os.environ.get('ZYNTHIAN_CONFIG_DIR', "/zynthian/config")
    data_dir = os.environ.get('ZYNTHIAN_DATA_DIR', "/zynthian/zynthian-data")
    my_data_dir = os.environ.get('ZYNTHIAN_MY_DATA_DIR', "/zynthian/zynthian-my-data")
    ex_data_dir = os.environ.get('ZYNTHIAN_EX_DATA_DIR', "/media/root")

    # ---------------------------------------------------------------------------
    # Initialization
    # ---------------------------------------------------------------------------

    def __init__(self, name=None, command=None, prompt=None, cwd=None):
        self.name = name
        self.proc = None
        self.proc_timeout = 30
        self.proc_start_sleep = None
        self.proc_exit = False
        self.command = command
        self.command_env = os.environ.copy()
        self.command_prompt = prompt
        self.command_cwd = cwd
        self.ignore_not_on_gui = False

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
                self.proc = pexpect.spawn(self.command, timeout=self.proc_timeout,
                                          env=self.command_env, cwd=self.command_cwd)
                self.proc.delaybeforesend = 0
                output = self.proc_get_output()

                if self.proc_start_sleep:
                    sleep(self.proc_start_sleep)

                return output

            except Exception as err:
                logging.error(
                    "Can't start engine {} => {}".format(self.name, err))

    def stop(self):
        if self.proc:
            try:
                logging.info("Stopping Engine " + self.name)
                self.proc_exit = True
                self.proc.terminate(True)
                self.proc = None
            except Exception as err:
                logging.error("Can't stop engine {} => {}".format(self.name, err))

    def proc_get_output(self):
        if self.command_prompt:
            self.proc.expect(self.command_prompt)
            return self.proc.before.decode()
        else:
            # logging.info("Command Prompt is not defined.")
            return None

    def proc_cmd(self, cmd):
        if self.proc:
            try:
                # logging.debug("proc command: "+cmd)
                self.proc.sendline(cmd)
                out = self.proc_get_output()
                # logging.debug("proc output:\n{}".format(out))
            except Exception as err:
                out = ""
                logging.error("Can't exec engine command: {} => {}".format(cmd, err))
            return out


# ------------------------------------------------------------------------------
# Synth Engine Base Class
# ------------------------------------------------------------------------------


class zynthian_engine(zynthian_basic_engine):

    # ---------------------------------------------------------------------------
    # Default Controllers & Screens
    # ---------------------------------------------------------------------------

    # Standard MIDI Controllers
    _ctrls = []

    # Controller Screens
    _ctrl_screens = []

    # ---------------------------------------------------------------------------
    # Config variables
    # ---------------------------------------------------------------------------

    preset_fexts = []
    root_bank_dirs = []

    # ---------------------------------------------------------------------------
    # Initialization
    # ---------------------------------------------------------------------------

    def __init__(self, state_manager=None):
        super().__init__()
        self.state_manager = state_manager
        # state_manager is None for API instances, e.g. the alsa_mixer instance used by webconf
        self.chain_manager = state_manager.chain_manager if state_manager else None

        self.custom_gui_fpath = None
        self.custom_gui_help_fpath = None  # Help page (HTML) for the custom GUI, if any

        self.type = "MIDI Synth"
        self.nickname = ""
        self.jackname = ""

        self.processors = []

        self.options = {
            'midi_chan': True,
            'replace': True,
            'ctrl_fb': False
        }

        self.osc_proto = liblo.UDP
        self.osc_target = None
        self.osc_target_port = None
        self.osc_server = None
        self.osc_server_port = None
        self.osc_server_url = None

        self.allow_preset_preload = True
        self.preset_favs = None
        self.preset_favs_fpath = None
        self.show_favs_bank = True
        self.monitors_dict = {}

    def reset(self):
        pass
        # TODO: OSC, IPC, ...

    def get_jackname(self):
        return self.jackname

    def config_remote_display(self):
        if 'ZYNTHIAN_X11_SSH' in os.environ and 'SSH_CLIENT' in os.environ and 'DISPLAY' in os.environ:
            return True
        elif subprocess.run(["systemctl", "-q", "is-active", "vncserver1"]).returncode:
            return False
        else:
            self.command_env['DISPLAY'] = ':1'
            return True

    # ---------------------------------------------------------------------------
    # Custom GUI widgets
    # ---------------------------------------------------------------------------

    def get_pref_key(self):
        """Key of this engine in the engine preferences (zynthian_engine_prefs), the same for all its instances"""
        return type(self).__name__

    def get_custom_gui_allow(self):
        """True if the custom GUI widget is used: a global preference of the engine, saved in the config directory"""
        return engine_prefs.get(self.get_pref_key(), "custom_gui_allow", engine_prefs.defaults.get("custom_gui_allow", True))

    def set_custom_gui_allow(self, v):
        engine_prefs.set(self.get_pref_key(), "custom_gui_allow", bool(v))

    def toggle_custom_gui_allow(self):
        self.set_custom_gui_allow(not self.get_custom_gui_allow())

    def get_custom_gui_fullscreen(self):
        """True if the custom GUI widget uses the whole screen, hiding the controllers sidebar: a global
        preference of the engine, saved in the config directory"""
        return engine_prefs.get(self.get_pref_key(), "custom_gui_fullscreen", False)

    def set_custom_gui_fullscreen(self, v):
        engine_prefs.set(self.get_pref_key(), "custom_gui_fullscreen", bool(v))

    def toggle_custom_gui_fullscreen(self):
        self.set_custom_gui_fullscreen(not self.get_custom_gui_fullscreen())

    def get_custom_gui_widgets(self):
        """The custom GUI widgets available for this engine: a list of dicts {'uri', 'label', 'fpath', 'help', ...},
        the default one first. Engines with a single widget return an empty list: there is nothing to choose."""
        return []

    def get_custom_gui_widget(self):
        """URI of the widget in use: the one chosen by the user (a global preference of the engine) if it is still
        available, else the first one. None if the engine has no choice of widgets."""
        widgets = self.get_custom_gui_widgets()
        if not widgets:
            return None
        uri = engine_prefs.get(self.get_pref_key(), "custom_gui_widget")
        for widget in widgets:
            if widget['uri'] == uri:
                return uri
        return widgets[0]['uri']

    def set_custom_gui_widget(self, uri):
        """Choose the widget in use. The choice is saved, so a widget installed later doesn't replace it"""
        widgets = self.get_custom_gui_widgets()
        if not any(widget['uri'] == uri for widget in widgets):
            return False
        engine_prefs.set(self.get_pref_key(), "custom_gui_widget", uri)
        return True

    # ---------------------------------------------------------------------------
    # Refresh Management
    # ---------------------------------------------------------------------------

    def refresh(self):
        pass

    def get_monitors_dict(self):
        return self.monitors_dict

    def reset_monitors(self):
        self.monitors_dict = {}

    # ---------------------------------------------------------------------------
    # OSC Management
    # ---------------------------------------------------------------------------

    def osc_init(self):
        if self.osc_server is None and self.osc_target_port:
            try:
                self.osc_target = liblo.Address('localhost', self.osc_target_port, self.osc_proto)
                logging.info("OSC target in port {}".format(self.osc_target_port))
                self.osc_server = liblo.ServerThread(None, self.osc_proto, reg_methods=False)
                # self.osc_server = liblo.Server(None, self.osc_proto, reg_methods=False)
                self.osc_server_port = self.osc_server.get_port()
                self.osc_server_url = liblo.Address('localhost', self.osc_server_port, self.osc_proto).get_url()
                logging.info("OSC server running in port {}".format(self.osc_server_port))
                self.osc_add_methods()
                self.osc_server.start()
            except liblo.AddressError as err:
                logging.error("OSC Server can't be started ({}). Running without OSC feedback.".format(err))

    def osc_end(self):
        if self.osc_server:
            try:
                self.osc_server.stop()
                self.osc_server.free()
                self.osc_server = None
                logging.info("OSC server stopped")
            except Exception as err:
                logging.error("OSC server can't be stopped => {}".format(err))

    def osc_add_methods(self):
        if self.osc_server:
            self.osc_server.add_method(None, None, self.cb_osc_all)

    def cb_osc_all(self, path, args, types, src):
        logging.info("OSC MESSAGE '{}' from '{}'".format(path, src.url))
        for a, t in zip(args, types):
            logging.debug("argument of type '{}': {}".format(t, a))

    # ---------------------------------------------------------------------------
    # Subproccess Management & IPC
    # ---------------------------------------------------------------------------

    def start(self):
        self.osc_init()
        return super().start()

    def stop(self):
        super().stop()
        self.osc_end()

    # ---------------------------------------------------------------------------
    # Auxiliary functions for bank & preset management
    # ---------------------------------------------------------------------------

    @staticmethod
    def find_some_preset_file(path, fexts, recursion=1):
        rules = []
        for ext in fexts:
            rules.append(fnmatch.translate("*." + ext))
        rerule = re.compile("(" + "|".join(rules) + ")", re.IGNORECASE)
        # TODO: Support levels of recrsions instead boolean
        if recursion:
            for item in glob.iglob(os.path.join(path, "**"), recursive=True):
                if rerule.match(item):
                    return True
        else:
            for item in glob.iglob(os.path.join(path, "*"), recursive=False):
                if rerule.match(item):
                    return True
        return False

    @staticmethod
    def find_all_preset_files(path, fexts, recursion=1):
        rules = []
        for ext in fexts:
            rules.append(fnmatch.translate("*." + ext))
        rerule = re.compile("(" + "|".join(rules) + ")", re.IGNORECASE)
        res = []
        # TODO: Support levels of recrsions instead boolean
        if recursion:
            for item in glob.iglob(os.path.join(path, "**"), recursive=True):
                if rerule.match(item):
                    res.append(item)
        else:
            for item in glob.iglob(os.path.join(path, "*"), recursive=False):
                if rerule.match(item):
                    res.append(item)
        return sorted(res, key=str.casefold)

    @classmethod
    def get_filelist(cls, dpath, fext, include_dirs=False, exclude_empty_dirs=True, info=None):
        files = []
        dirs = []
        if isinstance(dpath, str):
            dpath = [('_', dpath)]
        if isinstance(fext, str):
            fext = [fext]
        i = 0
        for dpd in dpath:
            dp = dpd[1]
            dn = dpd[0]
            try:
                for f in sorted(os.listdir(dp)):
                    if f.startswith('.'):
                        continue
                    path = os.path.join(dp, f)
                    if os.path.isfile(path):
                        parts = os.path.splitext(f)
                        ext = parts[1][1:].lower()
                        if ext in fext:
                            title = str.replace(parts[0], '_', ' ')
                            if dn != '_':
                                title = dn + '/' + title
                            # logging.info("filelist => " + title)
                            row = [os.path.join(dp, f), i, title, dn, f, ext]
                            if info:
                                row.append(info[1])
                            files.append(row)
                            i += 1
                    elif include_dirs and os.path.isdir(path) and (not exclude_empty_dirs or cls.find_some_preset_file(path, fext)):
                        row = [path, i, "> " + f, dn, f]
                        if info:
                            row.append(info[0])
                        dirs.append(row)
                        i += 1
            except Exception as e:
                #logging.warning(f"Can't access directory '{dp}' => {e}")
                pass

        return dirs + files

    @staticmethod
    def get_dirlist(dpath, exclude_empty=True):
        res = []
        if isinstance(dpath, str):
            dpath = [('_', dpath)]
        i = 0
        for dpd in dpath:
            dp = dpd[1]
            dn = dpd[0]
            try:
                for f in sorted(os.listdir(dp)):
                    dpath = os.path.join(dp, f)
                    if not os.path.isdir(dpath) or (exclude_empty and next(os.scandir(dpath), None) is None):
                        continue
                    if not f.startswith('.') and os.path.isdir(dpath):
                        title, ext = os.path.splitext(f)
                        title = str.replace(title, '_', ' ')
                        if dn != '_':
                            title = dn + '/' + title
                        res.append([dpath, i, title, dn, f])
                        i += 1
            except Exception as e:
                # logging.warning("Can't access directory '{}' => {}".format(dp,e))
                pass

        return res

    # Get bank dir list
    @classmethod
    def get_bank_dirlist(cls, fexts=None, root_bank_dirs=None, recursion=1, exclude_empty=True, internal_include_empty=False, info=None):
        if fexts is None:
            fexts = cls.preset_fexts
        if root_bank_dirs is None:
            root_bank_dirs = cls.root_bank_dirs
        return cls.get_dir_file_list(fexts=fexts, root_dirs=root_bank_dirs,
                                     recursion=recursion,
                                     exclude_empty=exclude_empty,
                                     internal_include_empty=internal_include_empty,
                                     dirs_only=True, info=info)

    # Get dir & file list
    @classmethod
    def get_dir_file_list(cls, fexts, root_dirs, recursion=1, exclude_empty=True, internal_include_empty=False, dirs_only=False, info=None):
        if not dirs_only:
            dir_marker = "> "
        else:
            dir_marker = ""

        # Don't overwrite original root_dirs variable!
        root_dirs = copy.copy(root_dirs)
        # Add source marker (SD)
        for i, rd in enumerate(root_dirs):
            root_dirs[i] = ("SD> " + rd[0], rd[1])
        # Add external storage to root_dirs
        for exd in zynconf.get_external_storage_dirs(cls.ex_data_dir):
            if not os.path.isdir(exd):
                continue
            if not exclude_empty or cls.find_some_preset_file(exd, fexts, recursion + 1):
                title = f"USB> {os.path.basename(exd)}"
                root_dirs.insert(0, (title, exd))

        # Generate list
        res = []
        for root_dir in root_dirs:
            if not os.path.isdir(root_dir[1]):
                continue
            sres = []
            walk = next(os.walk(root_dir[1]))
            walk[1].sort()
            for dir in walk[1]:
                dpath = walk[0] + "/" + dir
                if (not exclude_empty or internal_include_empty) or cls.find_some_preset_file(dpath, fexts, recursion):
                    title = dir_marker + dir
                    row = [dpath, None, title, None, dir]
                    if info:
                        row.append(info[0])
                    sres.append(row)

            # Add files in root dir
            if not dirs_only:
                sres += cls.get_filelist(root_dir[1], fexts, info=info)

            if len(sres):
                res.append([None, None, root_dir[0], None, None])
                res += sres

        return res

    # ---------------------------------------------------------------------------
    # Processor Management
    # ---------------------------------------------------------------------------

    def add_processor(self, processor):
        self.processors.append(processor)
        processor.jackname = self.jackname
        zynautoconnect.add_sidechain_ports(self.jackname)
        processor.refresh_controllers()

    def remove_processor(self, processor):
        try:
            self.processors.remove(processor)
            zynautoconnect.remove_sidechain_ports(processor.jackname)
            processor.jackname = None
        except Exception as e:
            logging.error(f"Processor {processor.get_name()} not found in engine's processors list => {e}")

    def get_free_parts(self):
        free_parts = list(range(0, 16))
        for processor in self.processors:
            try:
                free_parts.remove(processor.part_i)
            except:
                pass
        return free_parts

    def get_name(self, processor=None):
        return self.name

    def get_path(self, processor=None):
        return self.name

    # ---------------------------------------------------------------------------
    # MIDI Channel Management
    # ---------------------------------------------------------------------------

    def set_midi_chan(self, processor):
        pass

    def get_active_midi_channels(self):
        chans = []
        for processor in self.processors:
            if processor.midi_chan is None:
                return None
            elif 0 <= processor.midi_chan <= 15:
                chans.append(processor.midi_chan)
        return chans

    # ---------------------------------------------------------------------------
    # Bank Management
    # ---------------------------------------------------------------------------

    def get_bank_list(self, processor=None):
        return self.get_bank_dirlist()

    def set_bank(self, processor, bank):
        self.state_manager.zynmidi.set_midi_bank_msb(processor.get_midi_chan(), bank[1])
        return True

    # ---------------------------------------------------------------------------
    # Preset Management
    # ---------------------------------------------------------------------------

    def get_preset_list(self, bank, processor=None):
        logging.info('Getting Preset List for %s: NOT IMPLEMENTED!', self.name)
        return []

    def set_preset(self, processor, preset, preload=False):
        if isinstance(preset[1], int):
            self.state_manager.zynmidi.set_midi_prg(
                processor.get_midi_chan(), preset[1])
        else:
            self.state_manager.zynmidi.set_midi_preset(
                processor.get_midi_chan(), preset[1][0], preset[1][1], preset[1][2])
        return True

    def cmp_presets(self, preset1, preset2):
        try:
            if preset1[1][0] == preset2[1][0] and preset1[1][1] == preset2[1][1] and preset1[1][2] == preset2[1][2]:
                return True
            else:
                return False
        except:
            return False

    def is_preset_user(self, preset):
        return isinstance(preset[0], str) and preset[0].startswith(self.my_data_dir)

    def preset_exists(self, bank_info, preset_name):
        logging.error("Not implemented!!!")

    def allow_timer_preload(self, preset_data):
        return True

    # Implement in derived classes to enable features in GUI
    # def save_preset(self, bank_name, preset_name):
    # def delete_preset(self, bank_info, preset_info):
    # def rename_preset(self, bank_info, preset_info, new_name):

    # ---------------------------------------------------------------------------
    # Preset Favorites Management
    # ---------------------------------------------------------------------------

    def toggle_preset_fav(self, processor, preset):
        if self.preset_favs is None:
            self.load_preset_favs()

        try:
            del self.preset_favs[str(preset[0])]
            fav_status = False
        except:
            self.preset_favs[str(preset[0])] = [processor.bank_info, preset]
            fav_status = True

        try:
            with open(self.preset_favs_fpath, 'w') as f:
                json.dump(self.preset_favs, f)
        except Exception as e:
            logging.error("Can't save preset favorites! => {}".format(e))

        return fav_status

    def remove_preset_fav(self, preset):
        if self.preset_favs is None:
            self.load_preset_favs()
        try:
            del self.preset_favs[str(preset[0])]
            with open(self.preset_favs_fpath, 'w') as f:
                json.dump(self.preset_favs, f)
        except:
            pass  # Don't care if preset not in favs

    def get_preset_favs(self, processor):
        if self.preset_favs is None:
            self.load_preset_favs()

        return self.preset_favs

    def is_preset_fav(self, preset):
        if self.preset_favs is None:
            self.load_preset_favs()

        # if str(preset[0]) in [str(item[1][0]) for item in self.preset_favs.values()]:
        if str(preset[0]) in self.preset_favs:
            return True
        else:
            return False

    def load_preset_favs(self):
        if self.nickname:
            fname = self.nickname.replace("/", "_")
            self.preset_favs_fpath = self.my_data_dir + \
                "/preset-favorites/" + fname + ".json"

            try:
                with open(self.preset_favs_fpath) as f:
                    self.preset_favs = json.load(f)
            except:
                self.preset_favs = {}

            # TODO: Remove invalid presets from favourite's list

        else:
            logging.warning(
                "Can't load preset favorites until the engine have a nickname!")

    # ---------------------------------------------------------------------------
    # Controllers Management
    # ---------------------------------------------------------------------------

    def get_ctrl_options(self, ctrl, processor):
        if isinstance(ctrl[1], dict):
            build_from_options = True
            options = copy.copy(ctrl[1])
        else:
            build_from_options = False
            options = {}
            if isinstance(ctrl[1], int) and ctrl[1] > 0:
                options["midi_cc"] = ctrl[1]

        options["processor"] = processor
        options["midi_chan"] = processor.get_midi_chan()
        if build_from_options:
            return options

        # Add extra options depending on array length ...
        #if len(ctrl) > 4 and ctrl[0] no in processor.controllers_dict:
        if len(ctrl) > 4:
            # optional param 4 is graph path
            options['graph_path'] = ctrl[4]
        if len(ctrl) > 3:
            # optional param 3 is called value_max but actually could be a configuration object
            options['value_max'] = ctrl[3]
        if len(ctrl) > 2:
            options['value'] = ctrl[2]
        return options

    # Get zynthian controllers dictionary.
    # Updates existing processor dictionary.
    # + Default implementation uses a static controller definition array
    def get_controllers_dict(self, processor):
        if self._ctrls is not None:
            # Generate list of symbols
            symbols = []
            for ctrl in self._ctrls:
                symbols.append(ctrl[0])
            # Reset existing controllers or remove controllers no longer used
            for symbol in list(processor.controllers_dict):
                zctrl = processor.controllers_dict[symbol]
                if symbol in symbols:
                    zctrl.reset(self, symbol, full=False)
                else:
                    self.state_manager.chain_manager.clear_midi_binding(processor, symbol)
                    del processor.controllers_dict[symbol]
            # Regenerate / update controller dictionary
            for ctrl in self._ctrls:
                options = self.get_ctrl_options(ctrl, processor)
                # Controller already exists so reconfigure with new settings
                if ctrl[0] in processor.controllers_dict:
                    zctrl = processor.controllers_dict[ctrl[0]]
                    zctrl.set_options(options)
                # Create new controller
                else:
                    zctrl = zynthian_controller(self, ctrl[0], options)
                    processor.controllers_dict[zctrl.symbol] = zctrl
                    if processor.midi_autolearn:
                        self.state_manager.chain_manager.add_default_midi_binding(zctrl, processor)

        return processor.controllers_dict

    def get_ctrl_screen_name(self, gname, i):
        if i > 0:
            gname = "{} {}".format(gname, i)
        return gname

    def generate_ctrl_screens(self, zctrl_dict):
        if self._ctrl_screens is None:
            self._ctrl_screens = []

        # Sort controllers by display_priority
        zctrl_dict = dict(sorted(zctrl_dict.items(), key=lambda item: item[1].display_priority, reverse=True))

        # Get zctrls by group
        zctrl_group = {}
        for symbol, zctrl in zctrl_dict.items():
            gsymbol = zctrl.group_symbol
            if gsymbol not in zctrl_group:
                if zctrl.group_name:
                    zctrl_group[gsymbol] = [zctrl.group_name, {}]
                else:
                    zctrl_group[gsymbol] = [gsymbol, {}]
            zctrl_group[gsymbol][1][symbol] = zctrl
        if None in zctrl_group:
            zctrl_group[None][0] = "Params"

        for gsymbol, gdata in zctrl_group.items():
            ctrl_set = []
            gname = gdata[0]
            if len(gdata[1]) <= 4:
                c = 0
            else:
                c = 1
            for symbol, zctrl in gdata[1].items():
                try:
                    if not self.ignore_not_on_gui and zctrl.not_on_gui:
                        continue
                    # logging.debug("CTRL {}".format(symbol))
                    ctrl_set.append(symbol)
                    if len(ctrl_set) >= 4:
                        #logging.debug("ADDING CONTROLLER SCREEN {}".format(self.get_ctrl_screen_name(gname,c)))
                        self._ctrl_screens.append([self.get_ctrl_screen_name(gname, c), ctrl_set])
                        ctrl_set = []
                        c = c + 1
                except Exception as err:
                    logging.error("Generating Controller Screens => {}".format(err))

            if len(ctrl_set) >= 1:
                # logging.debug("ADDING CONTROLLER SCREEN {}",format(self.get_ctrl_screen_name(gname,c)))
                self._ctrl_screens.append([self.get_ctrl_screen_name(gname, c), ctrl_set])

    def send_controller_value(self, zctrl):
        raise Exception("NOT IMPLEMENTED!")

    # ---------------------------------------------------------------------------
    # Options and Extended Config
    # ---------------------------------------------------------------------------

    def get_options(self):
        return self.options

    def refresh_custom_gui(self):
        """Update custom_gui_fpath if the available widgets changed.
        Called by the GUI before showing the widget. Engines with dynamic widgets override it."""
        pass

    def get_extended_config(self):
        return None

    def set_extended_config(self, xconfig):
        pass

    # ---------------------------------------------------------------------------
    # API methods
    # ---------------------------------------------------------------------------

    @classmethod
    def get_zynapi_methods(cls):
        return [f for f in dir(cls) if f.startswith('zynapi_')]
        # callable(f) and

    # Remove double spacing
    @classmethod
    def remove_double_spacing(cls, lines):
        double_line = []
        for index, line in enumerate(lines):
            if line.strip() == "" and index > 0 and lines[index - 1].strip() == "":
                double_line.append(index)
        double_line.sort(reverse=True)
        for line in double_line:
            del lines[line]

# ******************************************************************************
