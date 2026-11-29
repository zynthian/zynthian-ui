# ******************************************************************************
# ZYNTHIAN PROJECT: Zynthian Engine (zynthian_engine_sfizz)
#
# zynthian_engine implementation for Sfizz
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
import copy
import re
import glob
import shutil
import logging
from subprocess import check_output
import yaml
from pathlib import Path

from zyngine.zynthian_engine_sfz import zynthian_engine_sfz

# ------------------------------------------------------------------------------
# Sfizz Engine Class
# ------------------------------------------------------------------------------


class zynthian_engine_sfizz(zynthian_engine_sfz):

    # ---------------------------------------------------------------------------
    # Config variables
    # ---------------------------------------------------------------------------

    preset_fexts = ["sfz", "dspreset"]
    root_bank_dirs = [
        ('User', zynthian_engine_sfz.my_data_dir + "/soundfonts/sfz"),
        ('System', zynthian_engine_sfz.data_dir + "/soundfonts/sfz")
    ]

    # ---------------------------------------------------------------------------
    # Initialization
    # ---------------------------------------------------------------------------

    def __init__(self, state_manager=None, jackname=None):
        super().__init__(state_manager)
        self.name = "Sfizz"
        self.nickname = "SF"
        if jackname:
            self.jackname = jackname
        else:
            self.jackname = self.state_manager.chain_manager.get_next_jackname("sfizz")

        self.sfzpath = None

        try:
            pi_version = int(os.environ.get("RBPI_VERSION_NUMBER", "4"))
            if pi_version >= 5:
                self.num_voices = 64
                self.preload_size = 32768  # 8192, 16384, 32768, 65536
            elif pi_version == 4:
                self.num_voices = 48
                self.preload_size = 32768
            else:
                self.num_voices = 32
                self.preload_size = 32768
        except:
            self.num_voices = 64
            self.preload_size = 32768

        self.default_ctrls = self.default_ctrls + [['voices', {'value': self.num_voices, 'value_min': 1, 'value_max': 64, 'is_integer': True}]]
        self.default_ctrl_screens = copy.deepcopy(self.default_ctrl_screens)
        self.default_ctrl_screens[0][1].append('voices')

        self.command = f"sfizz_jack --client_name '{self.jackname}' --preload_size {self.preload_size} --num_voices {self.num_voices}"
        self.command_prompt = "> "

        self.reset()
        self.start()

    # ---------------------------------------------------------------------------
    # Subproccess Management & IPC
    # ---------------------------------------------------------------------------

    def stop(self):
        try:
            self.proc.sendline("quit")
            self.proc.expect("Closing...")
        except:
            super().stop()

    # ---------------------------------------------------------------------------
    # Bank Management
    # ---------------------------------------------------------------------------

    def get_bank_list(self, processor=None):
        return self.get_bank_dirlist(recursion=2)

    def set_bank(self, processor, bank):
        return True

    # ---------------------------------------------------------------------------
    # Preset Management
    # ---------------------------------------------------------------------------

    @classmethod
    def _get_preset_list(cls, bank):
        logging.info("Getting Preset List for %s" % bank[2])
        i = 0
        preset_list = []
        preset_dpath = bank[0]
        if os.path.isdir(preset_dpath):
            exclude_sfz = re.compile(r"[MOPRSTV][1-9]?l?\.sfz")
            for sd in glob.iglob(preset_dpath + "/*"):
                if os.path.isdir(sd):
                    flist = cls.find_all_preset_files(sd, cls.preset_fexts, recursion=0)
                    for f in flist:
                        filehead, filetail = os.path.split(f)
                        if not exclude_sfz.fullmatch(filetail):
                            filename, filext = os.path.splitext(f)
                            filename = filename[len(preset_dpath)+1:]
                            if len(flist) == 1:
                                dirname = filehead.split("/")[-1]
                                if dirname[-4:].lower() == ".sfz":
                                    dirname = dirname[:-4]
                                title = dirname.replace('_', ' ')
                            else:
                                title = filename.replace('_', ' ')
                            engine = filext[1:].lower()
                            preset_list.append([f, i, title, engine, "{}{}".format(filename, filext)])
                            i += 1
                else:
                    f = sd
                    filehead, filetail = os.path.split(f)
                    filename, filext = os.path.splitext(f)
                    if filext.lower() == ".sfz" and not exclude_sfz.fullmatch(filetail):
                        filename = filename[len(preset_dpath) + 1:]
                        title = filename.replace('_', ' ')
                        engine = filext[1:].lower()
                        preset_list.append([f, i, title, engine, "{}{}".format(filename, filext)])
                        i += 1

        preset_list.sort(key=lambda x:x[2].casefold())
        return preset_list

    def get_preset_list(self, bank, processor=None):
        return self._get_preset_list(bank)

    def set_preset(self, processor, preset, preload=False):
        try:
            self.sfzpath = preset[0]
            res = self.proc_cmd(f"load_instrument \"{self.sfzpath}\"")
            logging.debug(res)
            if "Instrument loaded" in res:
                self.load_sfz_config(self.sfzpath)
                processor.refresh_controllers()
                # processor.send_ctrl_midi_cc()
                return True
        except Exception as e:
            logging.error(e)
        return False

    def cmp_presets(self, preset1, preset2):
        try:
            if preset1[0] == preset2[0] and preset1[3] == preset2[3]:
                return True
            else:
                return False
        except:
            return False

    # ---------------------------------------------------------------------------
    # Controllers Management
    # ---------------------------------------------------------------------------

    def send_controller_value(self, zctrl):
        if zctrl.symbol == "voices":
            try:
                self.proc_cmd(f"set_voices {int(zctrl.value)}")
            except Exception as e:
                logging.error(f"Can't set sfizz voices => {e}")
        else:
            super().send_controller_value(zctrl)

    # ---------------------------------------------------------------------------
    # API methods
    # ---------------------------------------------------------------------------

    @classmethod
    def zynapi_get_banks(cls):
        banks = []
        for b in cls.get_bank_dirlist(recursion=2, exclude_empty=False):
            banks.append({
                'text': b[2],
                'name': b[4],
                'fullpath': b[0],
                'raw': b,
                'readonly': False
            })
        return banks

    @classmethod
    def zynapi_get_presets(cls, bank):
        presets = []
        for p in cls._get_preset_list(bank['raw']):
            head, tail = os.path.split(p[2])
            presets.append({
                'text': p[4],
                'name': tail,
                'fullpath': p[0],
                'raw': p,
                'readonly': False
            })
        return presets

    @classmethod
    def zynapi_new_bank(cls, bank_name):
        if bank_name.lower().startswith("sfz/"):
            bank_type = "sfz"
            bank_name = bank_name[4:]
        else:
            bank_type = "sfz"
        os.mkdir(zynthian_engine_sfizz.my_data_dir +
                 "/soundfonts/{}/{}".format(bank_type, bank_name))

    @classmethod
    def zynapi_rename_bank(cls, bank_path, new_bank_name):
        head, tail = os.path.split(bank_path)
        new_bank_path = head + "/" + new_bank_name
        os.rename(bank_path, new_bank_path)

    @classmethod
    def zynapi_remove_bank(cls, bank_path):
        shutil.rmtree(bank_path)

    @classmethod
    def zynapi_rename_preset(cls, preset_path, new_preset_name):
        head, tail = os.path.split(preset_path)
        fname, ext = os.path.splitext(tail)
        new_preset_path = head + "/" + new_preset_name + ext
        os.rename(preset_path, new_preset_path)

    @classmethod
    def zynapi_remove_preset(cls, preset_path):
        os.remove(preset_path)
        # TODO => If last preset in SFZ dir, delete it too!

    @classmethod
    def zynapi_download(cls, fullpath):
        fname, ext = os.path.splitext(fullpath)
        if ext and ext[0] == '.':
            head, tail = os.path.split(fullpath)
            return head
        else:
            return fullpath

    @classmethod
    def zynapi_install(cls, dpath, bank_path):
        # TODO: Test that bank_path fits preset type (sfz)
        if not os.path.isdir(bank_path):
            raise Exception("Destiny is not a directory!")
        if os.path.isdir(dpath):
            # Locate sfz files and move all them to first level directory
            try:
                cmd = ["find", dpath, "-type", "f", "-iname", "*.sfz"]
                sfz_files = check_output(cmd).decode("utf-8").split("\n")
                # Find the "shallower" SFZ file
                shallower_sfz_file = sfz_files[0]
                shallower_sfz_deep = shallower_sfz_file.count('/')
                for f in sfz_files:
                    deep = f.count('/')
                    if f and deep < shallower_sfz_deep:
                        shallower_sfz_file = f
                        shallower_sfz_deep = deep
                head, tail = os.path.split(shallower_sfz_file)
                logging.debug(f"Shallower SFZ => {head} / {tail}")
                # Move SFZ stuff to the top level
                if head and head != dpath:
                    for f in glob.glob(head + "/*"):
                        shutil.move(f, dpath)
                    shutil.rmtree(head)
            except Exception as e:
                raise Exception(f"Directory doesn't contain any SFZ file")

            if "/sfz/" in bank_path:
                shutil.move(dpath, bank_path)
            else:
                raise Exception("Destiny is not a SFZ bank!")
        else:
            raise Exception("Doesn't look like a SFZ soundfont")

    @classmethod
    def zynapi_get_formats(cls):
        return "zip,tgz,tar.gz,tar.bz2,tar.xz,7z,rar"

    @classmethod
    def zynapi_martifact_formats(cls):
        return "sfz"


# ******************************************************************************
