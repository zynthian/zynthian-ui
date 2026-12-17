# ******************************************************************************
# ZYNTHIAN PROJECT: Zynthian GUI
#
# Zynthian GUI MIDI Recorder Class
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
import logging
import tkinter
from os.path import isfile, join

# Zynthian specific modules
import zynconf
from zyngui import zynthian_gui_config
from zyngine.zynthian_controller import zynthian_controller
from zyngui.zynthian_gui_controller import zynthian_gui_controller
from zyngui.zynthian_gui_selector_info import zynthian_gui_selector_info
# Python wrapper for zynsmf (ensures initialised and wraps load() function)
from zynlibs.zynsmf import zynsmf
from zynlibs.zynsmf.zynsmf import libsmf  # Direct access to shared library
from zyngine.zynthian_signal_manager import zynsigman

# ------------------------------------------------------------------------------
# Zynthian MIDI Recorder GUI Class
# ------------------------------------------------------------------------------


class zynthian_gui_midi_recorder(zynthian_gui_selector_info):

    system_dir_sdc = os.environ.get('ZYNTHIAN_DATA_DIR', "/zynthian/zynthian-data") + "/files/Midi"
    capture_dir_sdc = os.environ.get('ZYNTHIAN_MY_DATA_DIR', "/zynthian/zynthian-my-data") + "/capture"
    user_dir_sdc = os.environ.get('ZYNTHIAN_MY_DATA_DIR', "/zynthian/zynthian-my-data") + "/files/Midi"
    ex_data_dir = os.environ.get('ZYNTHIAN_EX_DATA_DIR', "/media/root")

    def __init__(self):
        super().__init__('MIDI file', default_icon="file_midi.png", tiny_ctrls=False, zsel_hidden=False)
        self.info_canvas_relh = 0.6

        # Secondary controller
        self.mpl_zctrl = zynthian_controller(self, "midi_play_loop", {'name': "Loop", 'short_name': "Loop",
                                              "is_toggle": True, "ticks": [0, 1], "labels": ["off", "on"],
                                              'value': zynthian_gui_config.midi_play_loop})
        self.zgui_ctrl2 = zynthian_gui_controller(2, self.main_frame, self.mpl_zctrl, hidden=False,
                                                 orientation=self.layout['ctrl_orientation'])
        self.zgui_ctrl2.grid(row=self.layout['ctrl_pos'][2][0],
                            column=self.layout['ctrl_pos'][2][1],
                            sticky='news', pady=(0, 1))

    def grid_info_canvas(self):
        self.main_frame.rowconfigure(0, weight=0)
        self.main_frame.rowconfigure(1, weight=0)
        self.info_canvas.grid(row=0, column=self.layout['list_pos'][1] + 1, rowspan=2, sticky="news", padx=(2,2), pady=(2,2))

    def build_view(self):
        res = super().build_view()
        if not self.shown:
            zynsigman.register_queued(zynsigman.S_STATE_MAN, zynsigman.SS_MIDI_PLAYER_STATE, self.cb_midi_player_state)
            zynsigman.register_queued(zynsigman.S_STATE_MAN, zynsigman.SS_MIDI_RECORDER_STATE, self.cb_midi_recorder_state)
        return res

    def hide(self):
        if self.shown:
            self.hide_playing_bpm()
            zynsigman.unregister(zynsigman.S_STATE_MAN, zynsigman.SS_MIDI_PLAYER_STATE, self.cb_midi_player_state)
            zynsigman.unregister(zynsigman.S_STATE_MAN, zynsigman.SS_MIDI_RECORDER_STATE, self.cb_midi_recorder_state)
        super().hide()

    def fill_list(self):
        # self.index = 0
        self.list_data = [None]
        self.update_status_recording(self.zyngui.state_manager.status_midi_recorder)
        self.update_status_loop()
        i = 1

        def fill_from_source(source_dir, header_title):
            nonlocal i
            flist = self.get_filelist(source_dir)
            if len(flist) > 0:
                self.list_data.append([None, 0, header_title])
                for finfo in sorted(flist, key=lambda d: d['mtime'], reverse=True):
                    title = f"{finfo['title']} ({finfo['fduration']})"
                    self.list_data.append([finfo['fpath'], i, title, ["Select to play.\nBold to show options.", None]])
                    i += 1

        # External storage
        for exd in zynthian_gui_config.get_external_storage_dirs(self.ex_data_dir):
            fill_from_source(exd, f"USB> {os.path.basename(exd)} MIDI Tracks")

        # Internal storage
        fill_from_source(self.capture_dir_sdc, "SD> Captured MIDI Tracks")
        fill_from_source(self.user_dir_sdc, "SD> User MIDI Tracks")
        fill_from_source(self.system_dir_sdc, "SD> System MIDI Tracks")
        super().fill_list()
        self.update_status_playback(self.zyngui.state_manager.status_midi_player)


    def get_filelist(self, src_dir):
        res = []
        smf = libsmf.addSmf()

        for f in os.listdir(src_dir):
            fpath = join(src_dir, f)
            fname = f[:-4]
            fext = f[-4:].lower()
            if isfile(fpath) and fext in ('.mid'):
                # Get mtime
                mtime = os.path.getmtime(fpath)

                # Get duration
                try:
                    zynsmf.load(smf, fpath)
                    length = libsmf.getDuration(smf)
                except Exception as e:
                    length = 0
                    logging.warning(e)

                # Generate title
                title = fname.replace(";", ">", 1).replace(";", "/")

                res.append({
                    'fpath': fpath,
                    'fname': fname,
                    'fext': fext[1:],
                    'length': length,
                    'fduration': f"{int(length / 60)}:{int(length % 60):02}",
                    'mtime': mtime,
                    'title': title
                })

        libsmf.removeSmf(smf)
        return res

    # Signal callbacks run in the signal queue thread: update the list in the Tk thread

    def cb_midi_player_state(self, state):
        self.after_idle_shown(self.update_status_playback, state)

    def cb_midi_recorder_state(self, state):
        self.after_idle_shown(self.update_status_recording, state)

    def update_status_playback(self, state):
        item_labels = self.listbox.get(0, tkinter.END)
        for i, row in enumerate(self.list_data):
            if state and row[0] and row[0] == self.zyngui.state_manager.last_midi_file:
                item_label = '▶ ' + row[2]
            else:
                item_label = row[2]

            if item_labels[i] != item_label:
                self.listbox.delete(i)
                self.listbox.insert(i, item_label)

        if state:
            if zynthian_gui_config.transport_clock_source == "Internal":
                self.show_playing_bpm()
        else:
            self.hide_playing_bpm()

        self.select_listbox(self.index)

    def update_status_recording(self, state):
        if self.list_data:
            if state:
                self.list_data[0] = (("STOP_RECORDING", 0,
                                     "■ Stop MIDI Recording", ["Stop MIDI recording.", "midi_recorder.png"]))
            else:
                self.list_data[0] = (("START_RECORDING", 0,
                                     "⬤ Start MIDI Recording", ["Start MIDI recording.", "midi_recorder.png"]))
            self.listbox.delete(0)
            self.listbox.insert(0, self.list_data[0][2])
            self.select_listbox(self.index)

    def update_status_loop(self):
        if zynthian_gui_config.midi_play_loop:
            self.mpl_zctrl.set_value(1, False)
            libsmf.setLoop(True)
        else:
            self.mpl_zctrl.set_value(0, False)
            libsmf.setLoop(False)

    def select_action(self, i, t='S'):
        fpath = self.list_data[i][0]

        if fpath == "START_RECORDING":
            self.zyngui.state_manager.start_midi_record()
        elif fpath == "STOP_PLAYING":
            self.zyngui.state_manager.stop_midi_playback()
        elif fpath == "STOP_RECORDING":
            self.zyngui.state_manager.stop_midi_record()
        elif fpath:
            if t == 'S':
                self.zyngui.state_manager.toggle_midi_playback(fpath)
            else:
                self.show_smf_options()

    # Function to handle *all* switch presses.
    # swi: Switch index [0=Layer, 1=Back, 2=Snapshot, 3=Select]
    # t: Press type ["S"=Short, "B"=Bold, "L"=Long]
    # returns True if action fully handled or False if parent action should be triggered
    def switch(self, swi, t='S'):
        if swi == 0:
            if t == 'S':
                return True  # Block short layer press

    def show_smf_options(self):
        smf = self.list_data[self.index]
        smf_fname = smf[2]
        options = {}
        options["Rename"] = [smf, ["Rename MIDI file", None]]
        options["Delete"] = [smf, ["Delete MIDI file", None]]
        self.zyngui.screens['option'].config(f"MIDI file {smf_fname}", options, self.smf_options_cb)
        self.zyngui.show_screen('option')

    def show_menu(self):
        self.show_smf_options()

    def toggle_menu(self):
        if self.shown:
            self.show_menu()
        elif self.zyngui.get_current_screen() == "option":
            self.close_screen()

    def smf_options_cb(self, option, smf):
        if option == "Rename":
            name = os.path.basename(smf[0])[:-4]
            self.zyngui.show_keyboard(self.rename_smf, name)
        elif option == "Delete":
            self.delete_smf(smf)

    def rename_smf(self, new_name):
        smf = self.list_data[self.index]
        new_name = new_name.strip()
        if new_name != smf[2]:
            try:
                # TODO: Confirm rename if overwriting existing file
                parts = os.path.split(smf[0])
                new_fpath = f"{parts[0]}/{new_name}.mid"
                os.rename(smf[0], new_fpath)
                self.update_list()
            except Exception as e:
                logging.error("Failed to rename MIDI file => {}".format(e))

    def delete_smf(self, smf):
        self.zyngui.show_confirm(
            f"Do you really want to delete '{smf[2]}'?", self.delete_smf_confirmed, smf)

    def delete_smf_confirmed(self, smf):
        logging.info("Delete MIDI file: {}".format(smf[0]))
        try:
            os.remove(smf[0])
            self.update_list()
        except Exception as e:
            logging.error(f"Failed to delete MIDI file => {e}")

    def toggle_recording(self):
        self.zyngui.state_manager.toggle_midi_record()

    def show_playing_bpm(self):
        self.zgui_ctrl2.hide()
        self.zgui_ctrl2.config(self.zyngui.state_manager.zynseq.zctrl_tempo)
        self.zgui_ctrl2.show()

    def hide_playing_bpm(self):
        self.zgui_ctrl2.hide()
        self.zgui_ctrl2.config(self.mpl_zctrl)
        self.zgui_ctrl2.show()

    # Implement engine's method
    def send_controller_value(self, zctrl):
        if zctrl.symbol == "bpm":
            self.zyngui.state_manager.set_tempo(zctrl.value)
            logging.debug(f"SET PLAYING BPM => {zctrl.value}")
        elif zctrl.symbol == "midi_play_loop":
            logging.info(f"MIDI play loop => {zctrl.value}")
            zynthian_gui_config.midi_play_loop = bool(zctrl.value)
            libsmf.setLoop(zynthian_gui_config.midi_play_loop)
            zynconf.save_config({"ZYNTHIAN_MIDI_PLAY_LOOP": str(int(zynthian_gui_config.midi_play_loop))})

    def zynpot_cb(self, i, dval):
        if not self.shown:
            return False
        if self.zgui_ctrl2 and self.zgui_ctrl2.index == i:
            self.zgui_ctrl2.zynpot_cb(dval)
            return True
        else:
            return super().zynpot_cb(i, dval)

    def plot_zctrls(self, force=False):
        super().plot_zctrls()
        if self.zgui_ctrl2:
            if self.zgui_ctrl2.zctrl.is_dirty or force:
                self.zgui_ctrl2.calculate_plot_values()
                self.zgui_ctrl2.plot_value()
                self.zgui_ctrl2.zctrl.is_dirty = False

    # -------------------------------------------------------------------------
    # CUIA & LEDs methods
    # -------------------------------------------------------------------------

    def cuia_toggle_record(self, params=None):
        self.zyngui.state_manager.toggle_midi_record()
        return True

    def cuia_stop(self, params=None):
        self.zyngui.state_manager.stop_midi_playback()
        return True

    def cuia_toggle_play(self, params=None):
        self.zyngui.state_manager.toggle_midi_playback()
        return True

    def update_wsleds(self, leds):
        wsl = self.zyngui.wsleds
        # REC button
        if self.zyngui.state_manager.status_midi_recorder:
            wsl.set_led(leds[1], wsl.wscolor_red)
        else:
            wsl.set_led(leds[1], wsl.wscolor_alt)
        # STOP button
        wsl.set_led(leds[2], wsl.wscolor_alt)
        # PLAY button:
        if self.zyngui.state_manager.status_midi_player:
            wsl.set_led(leds[3], wsl.wscolor_green)
        else:
            wsl.set_led(leds[3], wsl.wscolor_alt)

    # -------------------------------------------------------------------------

    def set_select_path(self):
        self.select_path.set("MIDI Player")

# ------------------------------------------------------------------------------
