# ******************************************************************************
# ZYNTHIAN PROJECT: Zynthian GUI
#
# Zynthian GUI Option Selector Class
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
import glob
import logging
from os.path import basename, splitext

# Zynthian specific modules
from zyngui.zynthian_gui_selector_info import zynthian_gui_selector_info

# ------------------------------------------------------------------------------
# Zynthian Option Selection GUI Class
# ------------------------------------------------------------------------------


class zynthian_gui_option(zynthian_gui_selector_info):

    def __init__(self):
        self.title = ""
        self.options = {}
        self.options_cb = None
        self.cb_select = None
        self.click_type = False
        self.close_on_select = True
        self.help_fpath = None
        super().__init__("Menu")

    def config(self, title, options, cb_select, close_on_select=True, click_type=False, index=None, help_fpath=None):
        """Configure the options menu

        title : Title of the menu
        options : Dictionary of options {label: param} or {label: [param, [info, icon]]}, or function returning it
        cb_select : Function called with (label, param) or (label, param, click type) when an option is selected
        close_on_select : True to close the menu when an option is selected
        click_type : True to pass the click type to cb_select
        index : Index of option to select (Default: keep selection if the menu didn't change, else first option)
        help_fpath : Help page for this menu (Default: generic selector help)
        """
        #TODO: Refactor to remove shadow of Tk config() method.
        self.help_fpath = help_fpath
        reset_index = False
        self.tts_title = title
        if title != self.title:
            self.title = title
            reset_index = True
        if callable(options):
            self.options_cb = options
            reset_index = True
            self.options = None
        else:
            self.options_cb = None
            if len(options) != len(self.options):
                reset_index = True
            self.options = options
        self.cb_select = cb_select
        self.close_on_select = close_on_select
        self.click_type = click_type
        if index is None:
            if reset_index:
                self.index = 0
        else:
            self.index = index

    def config_file_list(self, title, dpaths, fpat, cb_select, close_on_select=True, click_type=False):
        self.help_fpath = None
        self.title = title
        self.options = {}
        self.options_cb = None
        self.cb_select = cb_select
        self.close_on_select = close_on_select
        self.click_type = click_type
        self.index = 0

        if isinstance(dpaths, str):
            dpaths = [dpaths]
        if isinstance(dpaths, (list, tuple)):
            for dpath in dpaths:
                try:
                    for fpath in sorted(glob.iglob("{}/{}".format(dpath, fpat))):
                        fname = basename(fpath)
                        if fpat != "*":
                            fbase, fext = splitext(fname)
                        else:
                            fbase = fname

                        if os.path.isfile(fpath):
                            self.options[fbase] = fpath
                except Exception as err:
                    logging.warning("Can't get file list for {}/{}: {}".format(dpath, fpat, err))

    def fill_list(self):
        i = 0
        self.list_data = []
        if self.options_cb:
            self.options = self.options_cb()
        for k, v in self.options.items():
            if isinstance(v, list):
                self.list_data.append((v[0], i, k, *v[1:]))
            else:
                self.list_data.append((v, i, k))
            i += 1
        super().fill_list()

    def select_action(self, i, t='S'):
        if self.close_on_select:
            self.zyngui.close_screen()
        if self.cb_select and i < len(self.list_data):
            if self.click_type:
                self.cb_select(self.list_data[i][2], self.list_data[i][0], t)
            else:
                self.cb_select(self.list_data[i][2], self.list_data[i][0])
            if not self.close_on_select:
                self.fill_list()

    def set_select_path(self):
        self.select_path.set(self.title)

    def get_help_fpath(self, screen):
        fpaths = super().get_help_fpath(screen)
        if self.help_fpath and not self.param_editor_zctrl:
            fpaths.insert(0, self.help_fpath)
        return fpaths

    def topbar_short_touch_action(self):
        self.zyngui.back_screen()

# ------------------------------------------------------------------------------
