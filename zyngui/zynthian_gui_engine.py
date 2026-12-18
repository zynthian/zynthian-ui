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
import importlib
from time import sleep

# Zynthian specific modules
from zyngine import *
from zyngine import zynthian_lv2
from zyngine.zynthian_signal_manager import zynsigman
from zyngine import zynthian_plugin_hostd_catalogue
from zyngine import zynthian_plugin_hostd_estimate
# The module: zyngine's package exports the engine class under the same name
plugin_hostd = importlib.import_module("zyngine.zynthian_engine_plugin_hostd")
from zyngine import zynthian_plugin_qualification
from zyngine import zynthian_plugin_tiers
from zyngui import zynthian_gui_config
from zyngui.zynthian_gui_base import zynthian_gui_base
from zyngui.zynthian_gui_selector import zynthian_gui_selector
from zyngui.zynthian_gui_controller import zynthian_gui_controller
from zyngui import zynthian_text_fit as text_fit  # the one text fitter (#219)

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
        self.zsel2 = None
        self.cat_index = 0
        self.engine_cats = None
        self.context_index = {}
        self.show_all = False
        self.info_canvas = None
        self.engine_info_dirty = False
        self.xswipe_sens = 10
        self.qualification = zynthian_plugin_qualification.qualification()
        self.menu_entries = {}
        self.list_order = "state"  # one of zynthian_plugin_tiers.ORDERS
        self.hosted_only = False  # list only the plugins plugin-hostd runs
        self.bar = zynthian_plugin_tiers.plugin_bar()  # what the menus offer: one of tiers.BARS
        # The chain's figures with the highlighted plugin in it, asked of plugin-hostd off this thread
        self.estimator = zynthian_plugin_hostd_estimate.estimator(plugin_hostd.estimate_steps)
        self.estimate_key = None
        self.estimate_text = ""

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

        self.build_estimate_label()
        self.build_info_card()

    def build_estimate_label(self):
        """The line under the lists: what the chain costs with the highlighted plugin in it."""
        self.estimate_label = tkinter.Label(
            self.main_frame, text="", anchor="w", bd=0,
            font=("sans-serif", int(0.8 * zynthian_gui_config.font_size)),
            bg=zynthian_gui_config.color_bg, fg=zynthian_gui_config.color_panel_tx)
        self.estimate_label.grid(row=self.layout['rows'], column=0, columnspan=self.layout['columns'],
                                 padx=self.padx, sticky="we")

    def build_info_card(self):
        """The card beside the list: the highlighted entry's stars, gears and words."""
        # Canvas for engine info
        self.info_canvas = tkinter.Canvas(
            self.main_frame,
            width=1,  # zynthian_gui_config.fw2, #self.width // 4 - 2,
            height=1,  # zynthian_gui_config.fh2, #self.height // 2 - 1,
            bd=0,
            highlightthickness=0,
            bg=zynthian_gui_config.color_bg)
        self.info_canvas.bind('<ButtonRelease-1>', self.cb_info_press)
        # laid out again at its real size once the grid gives it one (place_card)
        self.info_canvas.bind('<Configure>', lambda e: self.update_info() if getattr(self, "list_data", None) else None)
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
            if getattr(self, "list_data", None):
                self.update_info()  # the card is laid out again for its new size (place_card)

    def get_info(self, eng_code=None):
        if not eng_code:
            eng_code = self.list_data[self.index][0]
        try:
            return self.chain_manager.engine_info[eng_code]
        except:
            #logging.warning(f"Can't get info for engine '{eng_code}'")
            return {"QUALITY": 0, "COMPLEX": 0, "DESCR": ""}

    def update_info(self):
        eng_info = self.get_info()
        quality_stars = "★" * eng_info.get("QUALITY", 0)
        self.info_canvas.itemconfigure(self.quality_stars_label, text=quality_stars)
        complexity_stars = "⚙️" * eng_info.get("COMPLEX", 0)
        self.info_canvas.itemconfigure(self.complexity_stars_label, text=complexity_stars)
        self.place_card(self.card_text(eng_info))

    estimate_unknown = ""  # why a member of the chain is unknown, from the last estimate (the card shows it)

    def card_text(self, eng_info):
        """The card's words under the stars (owner 2026-12-03, #219): the row's
        tag with its latency figure (zynthian_plugin_tiers.card_tag), the format line, why it does not work, why a
        member of the chain is unknown, and the description. plugin-db's sentences are on the details screen (show_details),
        which a tap on the card opens."""
        rows = getattr(self, "list_data", None) or []
        code = rows[self.index][0] if 0 <= self.index < len(rows) else None
        tag = zynthian_plugin_tiers.card_tag(self.plugin_answer(eng_info)) if (code or "").startswith("PH/") else None
        # the description last: a long one is the part the card's fit may cut ('... tap for more'), never the reasons
        said = self.description_text(dict(eng_info, DESCR=""), self.estimate_unknown or None)
        return "\n\n".join(t for t in (tag, said, (eng_info.get("DESCR") or "").strip()) if t)

    def card_size(self):
        """(width, height) of the card: the canvas's own once it is mapped; before that (the first show), its column of
        the layout and the body's height less the cost line, which is what the grid gives it. A card given a size of
        its own (a test) keeps it."""
        c = self.info_canvas
        w, h = c.winfo_width(), c.winfo_height()
        if w > 1 and h > 1:
            return w, h
        w, h = int(float(c.cget("width"))), int(float(c.cget("height")))
        if w > 1 and h > int(0.6 * self.height):
            return w, h
        return int(self.layout['ctrl_width'] * self.width), self.height - self.estimate_label.winfo_reqheight()

    def place_card(self, text):
        """The stars, the gears and <text> stacked in the card, each 2 px below the last, all inside it: the stars no
        taller than 7 % of the screen, the text fitted to the room left (zynthian_text_fit.block: words whole, down to
        MIN_FS, '... tap for more' at worst)."""
        c = self.info_canvas
        w, h = self.card_size()
        family = zynthian_gui_config.font_family
        stars = text_fit.Fonts(family, root=c)
        star_fs = int(self.layout['ctrl_width'] * self.width * 0.16)
        cap = 0.07 * getattr(zynthian_gui_config, "display_height", self.height)
        while star_fs > text_fit.MIN_FS and stars.linespace(star_fs) > cap:
            star_fs -= 1
        x = 2
        c.itemconfigure("stars", font=(family, star_fs), width=0)
        y = 0
        for bg, fg in ((self.quality_stars_bg_label, self.quality_stars_label),
                       (self.complexity_stars_bg_label, self.complexity_stars_label)):
            c.coords(bg, x, y)
            c.coords(fg, x, y)
            y = c.bbox(bg)[3] + 2
        sans = text_fit.Fonts("sans-serif", root=c)
        size, lines = text_fit.block(text, w - x - 2, h - y - 2, sans, int(0.8 * zynthian_gui_config.font_size))
        c.coords(self.description_label, x, y)
        c.itemconfigure(self.description_label, text="\n".join(lines), font=sans.spec(size), width=0)

    @staticmethod
    def not_working_text(eng_info):
        why = eng_info.get("NOT_WORKING_WHY") or eng_info.get("NOT_WORKING")
        return f"Not working: {why}" if why else ""

    @staticmethod
    def description_text(eng_info, below=None):
        """The description the info panel shows: the engine's, then the line naming a plugin's format, which the
        menu titles leave out, then why it does not work, or why it is below our bar."""
        return "\n\n".join(t for t in (eng_info.get("DESCR", ""), eng_info.get("FORMAT_LINE", ""),
                                        zynthian_gui_engine.not_working_text(eng_info), below) if t)

    def jackd_settings(self):
        """(rate, quantum) of jackd, (None, None) when it can't say."""
        try:
            return self.zyngui.state_manager.get_jackd_samplerate(), self.zyngui.state_manager.get_jackd_blocksize()
        except Exception:
            return None, None

    def plugin_answer(self, eng_info):
        """plugin-db's answer for a plugin-hostd entry at the current rate and quantum, None for any other or when
        it has none."""
        if not eng_info.get("URL") or eng_info.get("NOT_WORKING"):
            return None
        try:
            return self.qualification.answer(eng_info["URL"], *self.jackd_settings())
        except Exception as e:
            logging.debug(f"No plugin-db answer for {eng_info.get('URL')} => {e}")
            return None

    def below_bar_text(self, eng_info, eng_code=None):
        """What plugin-db says of the highlighted plugin-hostd plugin, in sentences; None for any other entry."""
        eng_code = eng_code or (self.list_data[self.index][0] if getattr(self, "list_data", None) else None)
        if not (eng_code or "").startswith("PH/"):
            return None
        return zynthian_plugin_tiers.answer_text(self.plugin_answer(eng_info))

    def show_details(self, eng_code=None):
        eng_info = self.get_info(eng_code)
        try:
            path = zynthian_lv2.engine_type_title[eng_info["TYPE"]]
        except:
            path = eng_info["TYPE"]
        if self.engine_cats:
            path = path + "/" + eng_info["CAT"]
        if eng_info:
            below = self.below_bar_text(eng_info, eng_code)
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
  {f'<div class="format">{eng_info["FORMAT_LINE"]}</div>' if eng_info.get("FORMAT_LINE") else ""}
  {f'<div class="not_working">{self.not_working_text(eng_info)}</div>' if self.not_working_text(eng_info) else ""}
  {f'<div class="below_bar">{below}</div>' if below else ""}
  <p class="description">{description}</p>
 </body>
</html>
"""
            self.zyngui.screens['help'].set_html(html)

    def get_engines_by_cat(self):
        self.chain_manager.get_engine_info()
        self.proc_type = self.zyngui.modify_chain_status["type"]
        self.engines_by_cat = self.chain_manager.filtered_engines_by_cat(self.proc_type, all=self.show_all)
        for exclude in ["MI", "MR", "MX"]:
            try:
                self.engines_by_cat["Other"].pop(exclude)
            except:
                pass
        # Each menu as qualification orders it; a category whose plugins are all hidden goes too
        self.menu_entries = self.qualified_entries(self.engines_by_cat)
        self.engines_by_cat = {cat: engines for cat, engines in self.engines_by_cat.items()
                               if self.menu_entries[cat] or not engines}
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

    def qualified_entries(self, engines_by_cat):
        """{cat: [(engine, text, style)]}: the plugins tagged with plugin-db's words for them at the current rate
        and quantum, in the chosen order, the ones the bar does not offer dropped. Plain titles in their own order
        if plugin-db can't be asked."""
        rate, quantum = self.jackd_settings()
        try:
            q = self.qualification.refresh()
            return {cat: zynthian_plugin_tiers.menu_entries(engines, lambda url: q.answer(url, rate, quantum),
                                                             self.bar, self.list_order, self.hosted_only)
                    for cat, engines in engines_by_cat.items()}
        except Exception as e:
            logging.error(f"Can't ask plugin-db about the plugins => {e}")
            return {cat: [(eng, info["TITLE"], False) for eng, info in engines.items()]
                    for cat, engines in engines_by_cat.items()}

    def recall_context_index(self):
        try:
            self.index = self.context_index[self.proc_type + "#" + str(self.cat_index)]
        except:
            self.index = 0
            self.update_context_index()

    def update_context_index(self):
        self.context_index[self.proc_type + "#" + str(self.cat_index)] = self.index

    def build_view(self):
        self.show_all = False
        self.get_engines_by_cat()
        self.recall_context_index()
        return super().build_view()

    def hide(self):
        try:
            self.context_index[self.zyngui.modify_chain_status["type"]] = self.index
        except:
            pass
        super().hide()

    def fill_list(self):
        self.list_data = []

        if self.proc_type in ("MIDI Tool", "Audio Effect"):
            self.list_data.append(("None", 0, "None", "None"))

        greyed = []
        below = []
        if self.engine_cats:
            # Fill engine list
            cat = self.engine_cats[self.cat_index]
            engines_info = self.engines_by_cat[cat]
            for eng, text, grey in self.menu_entries[cat]:
                i = len(self.list_data)
                info = engines_info[eng]
                if grey == zynthian_plugin_tiers.BELOW:
                    below.append(i)
                elif grey:
                    greyed.append(i)
                if self.show_all:
                    if info["ENABLED"]:
                        self.list_data.append((eng, i, "\u2612 " + text, info["NAME"]))
                    else:
                        self.list_data.append((eng, i, "\u2610 " + text, info["NAME"]))
                else:
                    self.list_data.append((eng, i, text, info["NAME"]))

        # Display help if no engines are enabled ...
        if len(self.list_data) == 0:
            self.list_data.append((None, len(self.list_data), "Bold-push to enable some engines"))
            self.index = 0
            self.update_context_index()

        if not self.show_all:
            self.engine_info_dirty = False

        super().fill_list()
        self.fit_lists()
        for i in greyed:
            self.listbox.itemconfig(i, {'fg': zynthian_gui_config.color_tx_off})
        for i in below:
            self.listbox.itemconfig(i, {'fg': zynthian_gui_config.color_warn})

    def fit_lists(self):
        """The plugin list's and the categories' text at the largest size, from the UI's down to MIN_FS, at which their
        longest entry fits its column (owner 2026-12-03, #219, section 8): a row is one line in one font."""
        fonts = text_fit.Fonts(zynthian_gui_config.font_family, root=self.listbox)
        padx = sum(self.padx) if isinstance(self.padx, (tuple, list)) else 2 * self.padx
        for box, share, texts in ((self.listbox, 'list_width', [str(row[2]) for row in self.list_data]),
                                  (self.listbox2, 'list2_width', [str(t) for t in self.engine_cats or []])):
            room = int(self.width * self.layout[share]) - padx - 2 * int(box.cget("bd")) - 2
            got = text_fit.largest(texts, room, fonts, zynthian_gui_config.font_size)
            box.configure(font=fonts.spec(got[0] if got else text_fit.MIN_FS))

    def select(self, index=None, set_zctrl=True):
        super().select(index, set_zctrl)
        self.update_info()
        self.update_context_index()
        self.ask_estimate()

    def ask_estimate(self):
        """The chain's figures with the highlighted plugin in it, asked of plugin-hostd while the highlight
        rests; the answer is shown when it comes, and the list is never waited for."""
        refs = []
        try:
            fmt = plugin_hostd.audio_format(self.zyngui.state_manager)
            status = self.zyngui.modify_chain_status
            if fmt and not self.show_all and self.list_data and self.list_data[self.index][0]:
                eng_code = self.list_data[self.index][0]
                chain = self.chain_manager.get_chain(status["chain_id"]) if "chain_id" in status else None
                refs = plugin_hostd.menu_refs(
                    chain, eng_code, self.chain_manager.engine_info[eng_code], status.get("processor"))
        except Exception as e:
            logging.debug(f"No chain figures for the highlighted plugin => {e}")
        self.estimate_key = (self.proc_type, self.cat_index, self.index, tuple(refs))
        self.set_estimate_text("")
        if refs:
            self.estimator.request(self.estimate_key, fmt[0], fmt[1], refs)
            self.main_frame.after(150, self.poll_estimate)

    def poll_estimate(self):
        result = self.estimator.result
        if result and result[0] == self.estimate_key:
            self.set_estimate_text(result[1] or "")
        elif self.shown and self.estimate_key[3]:
            self.main_frame.after(150, self.poll_estimate)

    def set_estimate_text(self, result):
        """<result>: the estimator's (line, why a member is unknown), or a line, or nothing. The line is fitted to the
        screen's width (zynthian_text_fit.line); the reason goes to the card (owner 2026-12-03, #219)."""
        line, unknown = result if isinstance(result, tuple) else (result or "", "")
        self.estimate_text = line
        sans = text_fit.Fonts("sans-serif", root=self.estimate_label)
        padx = sum(self.padx) if isinstance(self.padx, (tuple, list)) else 2 * self.padx
        size, shown = text_fit.line(line, self.width - padx - 2, sans, int(0.8 * zynthian_gui_config.font_size))
        self.estimate_label.configure(text=shown, font=sans.spec(size))
        if unknown != self.estimate_unknown:
            self.estimate_unknown = unknown
            if getattr(self, "list_data", None) and self.info_canvas:
                self.update_info()

    def select_action(self, i, t='S'):
        if t == 'S':
            if i is not None and self.list_data[i][0]:
                engine = self.list_data[i][0]
                if self.show_all:
                    info = self.chain_manager.engine_info[engine]
                    zynthian_plugin_hostd_catalogue.set_enabled(self.chain_manager.engine_info, engine, not info['ENABLED'])
                    if info['EDIT'] == 0:
                        info['EDIT'] = 1
                    self.engine_info_dirty = True
                    self.update_list()
                else:
                    self.choose_or_ask(engine)
        elif t == 'B':
            if not self.back_action():
                self.show_all = True
                self.get_engines_by_cat()
                self.update_list()

    def refused_by_plugin_hostd(self, engine):
        """Whether plugin-hostd's record refuses this plugin-hostd entry: its row is marked and its add is refused until
        the person runs it isolated."""
        info = self.chain_manager.engine_info.get(engine)
        if not info or not engine.startswith("PH/"):
            return False
        answer = self.plugin_answer(info)
        return bool(answer) and answer["state"] == zynthian_plugin_tiers.v.states.refused

    def choose_or_ask(self, engine):
        """Add the plugin, except a refused one: its row says why and offers the one override, Run isolated, a worker of
        its own (never mod-host or jalv, never by itself); the choice goes with the add and rides the chain's snapshot."""
        if not self.refused_by_plugin_hostd(engine):
            self.choose_engine(engine)
            return
        info = self.chain_manager.engine_info[engine]
        reason = zynthian_plugin_tiers.answer_text(self.plugin_answer(info))
        self.zyngui.show_confirm(
            f"{info['NAME']}: {reason}\n\nRun isolated: it runs in a worker of its own, so a crash stays there. "
            "Saved with the chain.", self.run_isolated, engine)

    def run_isolated(self, engine):
        """The person chose Run isolated on a refused row: the add carries it in the engine's own config."""
        self.choose_engine(engine, {"plugin": self.chain_manager.engine_info[engine]["URL"], "isolated": True})

    def choose_engine(self, engine, engine_config=None):
        self.zyngui.modify_chain_status["engine"] = engine
        self.zyngui.modify_chain_status.pop("engine_config", None)
        if engine_config:
            self.zyngui.modify_chain_status["engine_config"] = engine_config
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

    # --------------------------------------------------------------------------
    # List options: the order and the plugin-hostd filter
    # --------------------------------------------------------------------------

    order_titles = {"state": "State", "name": "Name", "latency": "Latency"}
    bar_titles = zynthian_plugin_tiers.BAR_TITLES

    def show_menu(self):
        if not zynthian_plugin_tiers.BARS:
            # without plugin-db's reader the list has no states, figures or bar to choose: the main menu, as before
            self.zyngui.show_screen("main_menu")
            return
        options = {"Sort by": None}
        for order, title in self.order_titles.items():
            mark = "\u2612" if order == self.list_order else "\u2610"
            options[f"{mark} {title}"] = ("order", order)
        options["Filter"] = None
        mark = "\u2612" if self.hosted_only else "\u2610"
        options[f"{mark} plugin-hostd plugins only"] = ("hosted_only", not self.hosted_only)
        options["Plugins offered"] = None
        for bar, title in self.bar_titles.items():
            mark = "\u2612" if bar == self.bar else "\u2610"
            options[f"{mark} {title}"] = ("bar", bar)
        self.zyngui.screens['option'].config("Plugin list", options, self.list_options_cb)
        self.zyngui.show_screen('option')

    def refresh_bar(self):
        """Take the bar the configuration holds now (the admin menu may have changed it) and redraw the list."""
        self.bar = zynthian_plugin_tiers.plugin_bar()
        if self.shown:
            self.get_engines_by_cat()
            self.update_list()

    def toggle_menu(self):
        if self.shown:
            self.show_menu()
        elif self.zyngui.get_current_screen() == "option":
            self.close_screen()

    def list_options_cb(self, option, value):
        what, value = value
        if what == "order":
            self.list_order = value
        elif what == "bar":
            self.bar = zynthian_plugin_tiers.set_plugin_bar(value)
        else:
            self.hosted_only = value
        self.index = 0
        self.get_engines_by_cat()
        self.update_context_index()
        self.update_list()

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

    def set_select_path(self):
        path = ""
        try:
            path = zynthian_lv2.engine_type_title[self.zyngui.modify_chain_status["type"]]
            # chain = self.chain_manager.chains[self.zyngui.modify_chain_status["chain_id"]].get_name()
            # path = f"{chain}#{path}"
        except:
            pass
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
        self.zyngui.tts.announce(f"{eng_info['QUALITY']} stars. {complex} complexity. {self.description_text(eng_info)}", False, False, False)
        self.zyngui.tts.announce(f"{self.index + 1} of {len(self.list_data)}", False, False, False)

# ------------------------------------------------------------------------------
