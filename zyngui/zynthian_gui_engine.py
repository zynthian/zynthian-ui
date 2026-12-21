# ******************************************************************************
# ZYNTHIAN PROJECT: Zynthian GUI
#
# Zynthian GUI Engine Selector Class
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

import tkinter
import tkinter.font
import logging
from time import sleep

# Zynthian specific modules
from zyngine import *
from zyngine import zynthian_lv2
from zyngine import zynthian_soundfont_index
from zyngine.zynthian_signal_manager import zynsigman
from zyngui import zynthian_gui_config
from zyngui.zynthian_gui_base import zynthian_gui_base
from zyngui.zynthian_gui_selector import zynthian_gui_selector
from zyngui.zynthian_gui_controller import zynthian_gui_controller

# ------------------------------------------------------------------------------
# Zynthian Engine Selection GUI Class
# ------------------------------------------------------------------------------


class zynthian_gui_engine(zynthian_gui_selector):

    engine_type_title = {
        "MIDI Synth": "MIDI Instrument",
        "Audio Effect": "Audio Effect",
        "MIDI Tool": "MIDI tool",
        "Audio Generator": "Audio Generator",
        "Special": "Special"
    }

    # Item type icons, in the "Zynthian Icons" font (fonts/ZynthianIcons). Shown by fontconfig fallback.
    type_icons = {
        "sfz": "\uEB00",
        "sf2": "\uEB01",
        "gig": "\uEB02",
        "h2": "\uEB03",
        "lv2": "\uEB04",
        "engine": "\uEB05"
    }

    # Titles for "MIDI Synth" subtypes
    engine_subtype_title = {
        "synth": "Synth Instrument",
        "sampled": "Sampled Instrument"
    }

    # Custom layout for GUI engine
    layout = {
        'name': 'gui_engine',
        'columns': 3,
        'rows': 4,
        'ctrl_pos': [
            (0, 2),
            (1, 2),
            (2, 2),
            (3, 2)
        ],
        'list_pos': (0, 1),
        'list_width': 0.5,
        'list2_pos': (0, 0),
        'list2_width': 0.21,
        'ctrl_orientation': 'horizontal',
        'ctrl_order': zynthian_gui_config.layout['ctrl_order'],
        'ctrl_width': 0.29
    }

    def __init__(self):
        self.proc_type = None
        self.subtype = None  # "MIDI Synth" subtype: None, "synth" or "sampled"
        self.soundfont_info = {}  # Info of the listed soundfonts, indexed by key (like engine info)
        self.zsel2 = None
        self.cat_index = 0
        self.engine_cats = None
        self.context_index = {}
        self.show_all = False
        self.info_canvas = None
        self.engine_info_dirty = False
        self.xswipe_sens = 10

        super().__init__('Engine', True, False)

        # ListBox for Categories
        self.lb2_bg = zynthian_gui_config.color_panel_bg
        self.lb2_fg = zynthian_gui_config.color_panel_tx
        self.listbox2_y0 = None
        self.listbox2_dragging = False
        self.listbox2 = tkinter.Listbox(
            self.main_frame,
            font=zynthian_gui_config.font_listbox,
            bd=7,
            highlightthickness=0,
            relief='flat',
            bg=self.lb2_bg,
            fg=self.lb2_fg,
            selectbackground=self.lb2_bg,
            selectforeground=self.lb2_fg,
            selectmode=tkinter.SINGLE)
        self.listbox2.bind("<Button-1>", self.cb_listbox2_push)
        self.listbox2.bind("<ButtonRelease-1>", self.cb_listbox2_release)
        self.listbox2.bind("<B1-Motion>", self.cb_listbox2_motion)
        self.listbox2.bind("<Button-4>", self.cb_listbox2_wheel)
        self.listbox2.bind("<Button-5>", self.cb_listbox2_wheel)
        self.listbox2.grid(
            row=self.layout['list2_pos'][0],
            column=self.layout['list2_pos'][1],
            rowspan=self.layout['rows'],
            padx=self.padx,
            pady=self.pady,
            sticky="news")

        # Canvas for engine info
        self.info_canvas = tkinter.Canvas(
            self.main_frame,
            width=1,  # zynthian_gui_config.fw2, #self.width // 4 - 2,
            height=1,  # zynthian_gui_config.fh2, #self.height // 2 - 1,
            bd=0,
            highlightthickness=0,
            bg=zynthian_gui_config.color_bg)
        self.info_canvas.bind('<ButtonRelease-1>', self.cb_info_press)
        # Position at top of column containing selector
        self.info_canvas.grid(row=0, column=self.layout['list_pos'][1] + 1, rowspan=4, sticky="news")

        # Marker for category page
        # self.cat_marker_greyline = self.info_canvas.create_rectangle(0, 2, 0.25 * self.width, 4, fill=zynthian_gui_config.color_off)
        # self.cat_marker_marker = self.info_canvas.create_rectangle(0, 0, 0, 0, fill=zynthian_gui_config.color_on)

        # Info layout
        ctrl_width = int(self.layout['ctrl_width'] * self.width)
        star_fs = int(ctrl_width * 0.16)
        # color_star = zynthian_gui_config.color_ml
        color_star = zynthian_gui_config.color_on
        color_star_off = zynthian_gui_config.color_off
        xpos = int(0.1 * star_fs)
        ypos = int(-0.3 * star_fs)
        info_width = ctrl_width - xpos
        self.quality_stars_bg_label = self.info_canvas.create_text(
            xpos,
            ypos,
            anchor=tkinter.NW,
            justify=tkinter.CENTER,
            width=info_width,
            text="★★★★★",
            # text="✱✱✱✱✱",
            font=(zynthian_gui_config.font_family, star_fs),
            fill=color_star_off,
            tags="stars")
        self.quality_stars_label = self.info_canvas.create_text(
            xpos,
            ypos,
            anchor=tkinter.NW,
            justify=tkinter.CENTER,
            width=info_width,
            text="",
            font=(zynthian_gui_config.font_family, star_fs),
            fill=color_star,
            tags="stars")
        ypos += int(1.2 * star_fs)
        self.complexity_stars_bg_label = self.info_canvas.create_text(
            xpos,
            ypos,
            anchor=tkinter.NW,
            justify=tkinter.CENTER,
            width=info_width,
            #text="⚈⚈⚈⚈⚈",
            text="⚙️⚙️⚙️⚙️⚙️",
            font=(zynthian_gui_config.font_family, star_fs),
            fill=color_star_off,
            tags="stars")
        self.complexity_stars_label = self.info_canvas.create_text(
            xpos,
            ypos,
            anchor=tkinter.NW,
            justify=tkinter.CENTER,
            width=info_width,
            text="",
            font=(zynthian_gui_config.font_family, star_fs),
            fill=color_star,
            tags="stars")
        ypos += int(1.6 * star_fs)

        self.description_label = self.info_canvas.create_text(
            xpos,
            ypos,
            anchor=tkinter.NW,
            justify=tkinter.LEFT,
            width=info_width,
            text="",
            # font=(zynthian_gui_config.font_family, int(0.8 * zynthian_gui_config.font_size)),
            font=("sans-serif", int(0.8 * zynthian_gui_config.font_size)),
            fill=zynthian_gui_config.color_panel_tx)

    def update_layout(self):
        # Call grandpa's method
        zynthian_gui_base.update_layout(self)
        ctrl_width = int(self.width * self.layout['ctrl_width'] * self.sidebar_shown)
        lb_width = int(self.width * self.layout['list_width'])
        lb2_width = int(self.width * self.layout['list2_width'])
        lb_weight = 3
        self.main_frame.columnconfigure(0, minsize=lb2_width, weight=lb_weight)
        self.main_frame.columnconfigure(1, minsize=lb_width, weight=lb_weight)
        self.main_frame.columnconfigure(2, minsize=ctrl_width, weight=self.sidebar_shown)
        if self.info_canvas:
            self.info_canvas.configure(height=int(0.6 * self.height))
            ctrl_width = int(self.layout['ctrl_width'] * self.width)
            star_fs = int(ctrl_width * 0.16)
            xpos = int(0.1 * star_fs)
            info_width = ctrl_width - xpos
            self.info_canvas.itemconfigure("stars", font=(zynthian_gui_config.font_family, star_fs))
            self.info_canvas.itemconfigure(self.description_label, width=info_width)

    def get_info(self, eng_code=None):
        if not eng_code:
            eng_code = self.list_data[self.index][0]
        try:
            return self.soundfont_info[eng_code]
        except KeyError:
            pass
        try:
            return self.chain_manager.engine_info[eng_code]
        except:
            #logging.warning(f"Can't get info for engine '{eng_code}'")
            return {"QUALITY": 0, "COMPLEX": 0, "DESCR": ""}

    def update_info(self):
        eng_info = self.get_info()
        quality_stars = "★" * eng_info["QUALITY"]
        self.info_canvas.itemconfigure(self.quality_stars_label, text=quality_stars)
        complexity_stars = "⚙️" * eng_info["COMPLEX"]
        self.info_canvas.itemconfigure(self.complexity_stars_label, text=complexity_stars)
        self.info_canvas.itemconfigure(self.description_label, text=eng_info["DESCR"])

    def show_details(self, eng_code=None):
        eng_info = self.get_info(eng_code)
        if "SOUNDFONT" not in eng_info and "TYPE" not in eng_info:
            return
        path = self.get_type_title()
        if self.engine_cats:
            path = path + "/" + self.engine_cats[self.cat_index]
        if eng_info:
            description = eng_info["DESCR"].replace("\n", "</p>\n<p>")
            html = f"""<html>
 <head>
  <link rel="stylesheet" href="style_details.css">
 </head>
 <body class="help_ui">
 <div class="details_container">
  <h1>{eng_info['NAME']}</h1>
  <div class="engine_path">{path}</div>
  <div class="quality">Quality: <span class="stars">{"★" * eng_info["QUALITY"]}</span></div>
  <div class="complexity">Complexity: <span class="stars">{"⚙️" * eng_info["COMPLEX"]}</span></div>
  <p class="description">{description}</p>
 </body>
</html>
"""
            self.zyngui.screens['help'].set_html(html)

    def get_engines_by_cat(self):
        self.chain_manager.get_engine_info()
        self.proc_type = self.zyngui.modify_chain_status["type"]
        if self.proc_type == "MIDI Synth":
            self.subtype = self.zyngui.modify_chain_status.get("subtype")
        else:
            self.subtype = None
        self.engines_by_cat = self.chain_manager.filtered_engines_by_cat(self.proc_type, all=self.show_all,
                                                                         subtype=self.subtype)
        if self.subtype == "sampled":
            self.add_soundfonts_by_cat()
        else:
            self.soundfont_info = {}
        for exclude in ["MI", "MR", "MX"]:
            try:
                self.engines_by_cat["Other"].pop(exclude)
            except:
                pass
        self.engine_cats = list(self.engines_by_cat.keys())
        self.cat_index = min(self.cat_index, len(self.engine_cats) - 1)
        # Fill category list
        self.listbox2.delete(0, tkinter.END)
        for cat in self.engine_cats:
            self.listbox2.insert(tkinter.END, cat)
        self.listbox2.itemconfig(self.cat_index, {'bg': self.lb2_fg, 'fg': self.lb2_bg})
        self.fit_categories()
        # self.engines_by_cat = sorted(self.engines_by_cat.items(), key=lambda kv: "!" if kv[0] is None else kv[0])

    def fit_categories(self):
        """Set the category list's font to the largest size, from the UI's down to 8, at which its longest category
        fits the column: on a 480x320 display the column is 100 px and "Percussion" and "Acoustic" were cut."""
        width = int(self.width * self.layout['list2_width']) - 2 * int(self.listbox2.cget("bd")) - 6
        size = zynthian_gui_config.font_size
        font = tkinter.font.Font(family=zynthian_gui_config.font_family, size=size)
        while size > 8 and max((font.measure(cat) for cat in self.engine_cats), default=0) > width:
            size -= 1
            font.configure(size=size)
        self.listbox2.configure(font=(zynthian_gui_config.font_family, size))

    def add_soundfonts_by_cat(self):
        """Merge soundfonts with the (sampled) engines in engines_by_cat, sorted by title inside each category"""
        self.soundfont_info = {}
        sf_index = zynthian_soundfont_index.get_index()
        # LinuxSampler is listed only if there is some GIG soundfont to play
        if not any(item["format"] == "gig" for items in sf_index.values() for item in items):
            for cat_engines in self.engines_by_cat.values():
                cat_engines.pop("LS", None)
            for cat in [cat for cat, cat_engines in self.engines_by_cat.items() if not cat_engines]:
                del self.engines_by_cat[cat]
        for cat, items in sf_index.items():
            cat_engines = self.engines_by_cat.get(cat, {})
            for item in items:
                key = f"{item['tag']}:{item['path']}"
                self.soundfont_info[key] = {
                    "NAME": item["title"],
                    "TITLE": item["title"],
                    "ENABLED": True,
                    "QUALITY": 0,
                    "COMPLEX": 0,
                    "DESCR": f"Played by {self.get_engine_name(item['eng_code'])}",
                    "SOUNDFONT": item
                }
                cat_engines[key] = self.soundfont_info[key]
            self.engines_by_cat[cat] = dict(sorted(cat_engines.items(), key=lambda kv: kv[1]["TITLE"].casefold()))
        # Sort categories by name, with "Other" at the end
        other = zynthian_soundfont_index.OTHER_CATEGORY
        cats = sorted(self.engines_by_cat.keys(), key=lambda c: (c == other, c.casefold()))
        self.engines_by_cat = {cat: self.engines_by_cat[cat] for cat in cats}

    def get_context_key(self):
        return f"{self.proc_type}/{self.subtype}#{self.cat_index}"

    def recall_context_index(self):
        try:
            self.index = self.context_index[self.get_context_key()]
        except:
            self.index = 0
            self.update_context_index()

    def update_context_index(self):
        self.context_index[self.get_context_key()] = self.index

    def build_view(self):
        self.show_all = False
        self.get_engines_by_cat()
        self.recall_context_index()
        return super().build_view()

    def hide(self):
        try:
            self.update_context_index()
        except:
            pass
        super().hide()

    def fill_list(self):
        self.list_data = []

        if self.proc_type in ("MIDI Tool", "Audio Effect"):
            self.list_data.append(("None", 0, "None", "None"))

        if self.engine_cats:
            # Fill engine list
            cat = self.engine_cats[self.cat_index]
            engines_info = self.engines_by_cat[cat]
            for eng in engines_info:
                i = len(self.list_data)
                info = engines_info[eng]
                title = info["TITLE"]
                if self.subtype in ("synth", "sampled"):
                    # Show the type of each item (soundfont format, LV2 plugin or standalone engine) with an icon
                    title = f"{self.get_item_icon(eng, info)} {title}"
                if self.show_all and "SOUNDFONT" not in info:
                    if info["ENABLED"]:
                        self.list_data.append((eng, i, "\u2612 " + title, info["NAME"]))
                    else:
                        self.list_data.append((eng, i, "\u2610 " + title, info["NAME"]))
                else:
                    self.list_data.append((eng, i, title, info["NAME"]))

        # Display help if no engines are enabled ...
        if len(self.list_data) == 0:
            self.list_data.append((None, len(self.list_data), "Bold-push to enable some engines"))
            self.index = 0
            self.update_context_index()

        if not self.show_all:
            self.engine_info_dirty = False

        super().fill_list()

    @staticmethod
    def get_engine_name(eng_code):
        try:
            return zynthian_lv2.engines[eng_code]["NAME"]
        except (KeyError, TypeError):
            return eng_code

    @classmethod
    def get_item_icon(cls, eng, info):
        """Icon for the type of a listed item: soundfont format, LV2 plugin or standalone engine.
        Icons are characters of the "Zynthian Icons" font, or the type's short label in brackets if there is no icon."""
        if "SOUNDFONT" in info:
            item_type = info["SOUNDFONT"]["format"]
            tag = info["SOUNDFONT"]["tag"]
        elif eng.startswith("JV/"):
            item_type = tag = "lv2"
        else:
            item_type = "engine"
            tag = eng
        try:
            return cls.type_icons[item_type]
        except KeyError:
            return f"[{tag.upper()}]"

    def select(self, index=None, set_zctrl=True):
        super().select(index, set_zctrl)
        self.update_info()
        self.update_context_index()

    def select_action(self, i, t='S'):
        if t == 'S':
            if i is not None and self.list_data[i][0]:
                engine = self.list_data[i][0]
                if engine in self.soundfont_info:
                    if not self.show_all:
                        self.select_soundfont(self.soundfont_info[engine]["SOUNDFONT"])
                    return
                # Not a soundfont => forget any soundfont selected before (e.g. going back from MIDI channel screen)
                self.zyngui.modify_chain_status.pop("soundfont", None)
                if self.show_all:
                    info = self.chain_manager.engine_info[engine]
                    info['ENABLED'] = not info['ENABLED']
                    if info['EDIT'] == 0:
                        info['EDIT'] = 1
                    self.engine_info_dirty = True
                    self.update_list()
                else:
                    self.zyngui.modify_chain_status["engine"] = engine
                    if "chain_id" in self.zyngui.modify_chain_status:
                        # Modifying existing chain
                        pass
                    else:
                        # Adding engine to new chain
                        if engine == "AP":
                            # TODO: Better done with engine flag
                            self.zyngui.modify_chain_status["audio_thru"] = False
                        if self.zyngui.modify_chain_status["type"] in ("Audio Effect", "Audio Generator") and not self.zyngui.modify_chain_status["midi_thru"]:
                            self.zyngui.modify_chain_status["midi_chan"] = None
                    self.zyngui.modify_chain()
        elif t == 'B':
            if not self.back_action():
                self.show_all = True
                self.get_engines_by_cat()
                self.update_list()

    def select_soundfont(self, item):
        """Add a processor with the engine that plays a soundfont, and load it"""
        self.zyngui.modify_chain_status["engine"] = item["eng_code"]
        self.zyngui.modify_chain_status["soundfont"] = item
        self.zyngui.modify_chain()

    def back_action(self):
        if self.show_all:
            if self.engine_info_dirty:
                self.chain_manager.save_engine_info()
                self.engine_info_dirty = False
            self.show_all = False
            self.get_engines_by_cat()
            self.update_list()
            return True
        else:
            return False

    def arrow_right(self):
        self.zynpot_cb(2, 1)

    def arrow_left(self):
        self.zynpot_cb(2, -1)

    def switch(self, swi, t='S'):
        if swi == 2:
            if t == 'S':
                self.show_details()
                return True

    def cuia_v5_zynpot_switch(self, params):
        i = params[0]
        t = params[1].upper()
        if i == 2 and t == 'S':
            self.show_details()
            return True
        return False

    def set_selector(self, zs_hidden=True):
        super().set_selector(zs_hidden)
        self.zselector.zctrl.engine = self
        if self.zsel2:
            self.zsel2.zctrl.set_options({'symbol': "cat_index", 'name': "Category", 'short_name': "Category",
                                          'value_min': 0, 'value_max': len(self.engine_cats) - 1,
                                          'value': self.cat_index})
            self.zsel2.config(self.zsel2.zctrl)
            self.zsel2.show()
        else:
            zsel2_ctrl = zynthian_controller(self, "cat_index",
                                             {'name': "Category", 'short_name': "Category", 'value_min': 0,
                                              'value_max': len(self.engine_cats) - 1, 'value': self.cat_index})
            self.zsel2 = zynthian_gui_controller(zynthian_gui_config.select_ctrl - 1, self.main_frame,
                                                 zsel2_ctrl, zs_hidden,
                                                 selcounter=True,
                                                 orientation=self.layout['ctrl_orientation'])
        if not self.zselector_hidden:
            self.zsel2.grid(row=self.layout['ctrl_pos'][2][0],
                            column=self.layout['ctrl_pos'][2][1], sticky="news", pady=(0, 1))

    def plot_zctrls(self):
        super().plot_zctrls()
        if self.zsel2.zctrl.is_dirty:
            self.zsel2.calculate_plot_values()
            self.zsel2.plot_value()
            self.zsel2.zctrl.is_dirty = False

    def set_cat(self, cat_index):
        # Highlight category in category lisbox
        self.listbox2.itemconfig(self.cat_index, {'bg': self.lb2_bg, 'fg': self.lb2_fg})
        self.cat_index = max(0, min(cat_index, len(self.engine_cats) - 1))
        self.listbox2.itemconfig(self.cat_index, {'bg': self.lb2_fg, 'fg': self.lb2_bg})
        self.listbox2.see(self.cat_index)
        # Load engines for the category
        self.recall_context_index()
        self.update_list()
        # Update header breadcrumb
        self.set_select_path()
        zynsigman.send(zynsigman.S_GUI, zynsigman.SS_GUI_VIEW_STATE, view=self)
        if self.zyngui.tts:
            try:
                self.zyngui.tts.announce(f"Category: {self.engine_cats[cat_index]}, Engine: {self.list_data[self.index][2]}")
            except IndexError:
                pass


    state_key = "zyngui_engine"

    def get_state(self, what="all"):
        state = super().get_state(what)
        if what == "all":
            state["categories"] = {"items": list(self.engine_cats), "selected": self.cat_index}
        return state

    def zynpot_cb(self, i, dval):
        if not self.shown:
            return False
        # Use secondary selector to move across categories
        if self.zsel2 and self.zsel2.index == i:
            self.zsel2.zynpot_cb(dval)
            if self.cat_index != self.zsel2.zctrl.value:
                self.set_cat(self.zsel2.zctrl.value)
            return True
        else:
            return super().zynpot_cb(i, dval)

    def send_controller_value(self, zctrl):
        if not self.shown:
            return
        if zctrl.symbol == "cat_index":
            if self.cat_index != zctrl.value:
                self.set_cat(zctrl.value)
        if zctrl.symbol == "Engine":
            self.select(zctrl.value)

    # --------------------------------------------------------------------------
    # Keyboard & Mouse/Touch Callbacks
    # --------------------------------------------------------------------------

    def cb_listbox2_push(self, event):
        if self.zyngui.cb_touch(event):
            return "break"
        cursel = self.listbox2.nearest(event.y)
        if cursel != self.cat_index:
            self.set_cat(cursel)
        return "break"

    def cb_listbox2_motion(self, event):
        cursel = self.listbox2.nearest(event.y)
        if cursel != self.cat_index:
            self.set_cat(cursel)

    def cb_listbox2_release(self, event):
        if self.zyngui.cb_touch_release(event):
            return "break"

    def cb_listbox2_wheel(self, event):
        if event.num == 5 or event.delta == -120:
            self.set_cat(self.cat_index + 1)
        elif event.num == 4 or event.delta == 120:
            self.set_cat(self.cat_index - 1)
        return "break"  # Consume event to stop scrolling of listbox

    def cb_info_press(self, event):
        self.show_details()

    # -------------------------------------------------------------------------

    def get_type_title(self):
        """Title of the engine type (or subtype) being selected"""
        if self.subtype in self.engine_subtype_title:
            return self.engine_subtype_title[self.subtype]
        try:
            return zynthian_lv2.engine_type_title[self.proc_type]
        except KeyError:
            return self.proc_type or ""

    def set_select_path(self):
        path = self.get_type_title()
        if self.engine_cats:
            path = path + "/" + self.engine_cats[self.cat_index]
        self.select_path.set(path)

    # --------------------------------------------------------------------------
    # ZynVoice TTS
    # --------------------------------------------------------------------------

    def tts_info(self):
        if not self.zyngui.tts:
            return
        eng_info = self.get_info()
        self.zyngui.tts.announce(f"View: Engine")
        self.zyngui.tts.announce(f"Category: {self.engine_cats[self.cat_index]}", False, False, False)
        try:
            self.zyngui.tts.announce(f"Engine: {self.list_data[self.index][2]}", False, False, False)
        except IndexError:
            pass
        complex = ["No", "Minimal", "Low", "Medium", "High", "Maximum"][eng_info["COMPLEX"]]
        self.zyngui.tts.announce(f"{eng_info['QUALITY']} stars. {complex} complexity. {eng_info['DESCR']}", False, False, False)
        self.zyngui.tts.announce(f"{self.index + 1} of {len(self.list_data)}", False, False, False)

# ------------------------------------------------------------------------------
