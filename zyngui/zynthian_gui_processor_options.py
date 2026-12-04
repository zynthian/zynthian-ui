# ******************************************************************************
# ZYNTHIAN PROJECT: Zynthian GUI
#
# Zynthian GUI Porcessor Options Class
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

import logging
import random
from time import sleep

# Zynthian specific modules
import zynautoconnect
from zyngine.zynthian_signal_manager import zynsigman
from zyngui.zynthian_gui_selector_info import zynthian_gui_selector_info


# ------------------------------------------------------------------------------
# Zynthian processor Options GUI Class
# ------------------------------------------------------------------------------


class zynthian_gui_processor_options(zynthian_gui_selector_info):

    def __init__(self, parent=None, topbar=None):
        self.reset()
        super().__init__('Option', parent=parent, topbar=topbar)

    def reset(self):
        self.index = 0
        self.processor = None
        self.last_random = {}

    def fill_list(self):
        self.list_data = []

        self.list_data.append((None, None, "> Manage this processor"))

        # TODO Implement bypass for MIDI processors!!
        if self.processor.type == "Audio Effect" and self.processor.eng_code not in ("MI", "MR"):
            if self.processor.is_bypassed():
                title = "\u2612 Bypass"
            else:
                title = "\u2610 Bypass"
            self.list_data.append((self.processor.toggle_bypass, None, title, ["Bypass this processor.", "bypass.png"]))

        # Move processor
        if self.processor.type not in ("MIDI Synth", "Audio Generator") and self.processor.chain is not None:
            if self.processor.chain.get_processor_count(self.processor.type) > 1:
                self.list_data.append((self.start_move, None, "Move",
                                       ["Move processor position within chain.\n\nUse knob 3 to nudge along chain, moving between parallel and serial positioning. Use knob 4 to move to another chain.", "move_up_down.png"]))

        # Reload, replace and Remove processor
        if self.processor.eng_code not in ("MI", "MR"):
            if (self.processor.type != "MIDI Synth" or self.processor.engine.get_options()['replace']) and self.processor.eng_code != "CL":
                self.list_data.append((self.replace, None, f"Replace {self.processor.name}",
                                           ["Replace this processor with another of similar type.\n\nThe engine selection list will show, allowing selection of a new engine type.", "replace_processor.png"]))

            # Reload LV2 plugin processor
            if self.processor.eng_code.startswith("JV/") and self.processor.chain is not None:
                self.list_data.append((self.reload, None, f"Reload {self.processor.name}",
                                       ["Reload this processor, keeping its position, preset, parameters and MIDI-learn.\n\nUse it to load an updated plugin or widget, or to recover a plugin that stopped working.", "replace_processor.png"]))

            if self.processor.type in ("MIDI Tool", "Audio Effect"):
                self.list_data.append((self.processor_remove, None, "Remove", ["Remove this processor from the chain.", "delete.png"]))

        #if len(self.processor.get_bank_list()) > 1 or len(self.processor.preset_list) > 0 and self.processor.preset_list[0][0] != '':
        #    self.list_data.append((self.preset_list, None, "Presets"))

        if self.processor.type == "MIDI Synth":
            self.list_data.append((self.randomize, None, "Randomize parameters",
                                   ["Change all processor parameters to random values.\n\nThis is truely random so may produce undesirable effect, but can undo randomization.", "dice.png"]))
            if self.last_random:
                self.list_data.append((self.undo_randomize, None, "Undo Randomize", ["Undo the last parameter randomization.", "back.png"]))

        self.list_data.append((self.midi_clean, None, "Clean MIDI-learn",
                               ["Remove CC bindings from all parameters in this processor.", "delete_presets.png"]))
        self.list_data.append((self.midi_restore, None, "Restore MIDI-learn Defaults",
                               ["Clear all CC bindings in this processor and re-apply its engine's default bindings.", "delete_presets.png"]))

        # Allow engine custom GUI (widget)
        engine = self.processor.engine
        if engine.custom_gui_fpath:
            if engine.get_custom_gui_allow():
                self.list_data.append((self.toggle_custom_gui_allow, None, "\u2612 Custom GUI widget",  ["Load a custom GUI widget for this processor's engine.", "widget.png"]))
                # Several widgets available: choose one of them (exclusive)
                if engine.get_custom_gui_fullscreen():
                    self.list_data.append((self.toggle_custom_gui_fullscreen, None, "    \u2612 Fullscreen widget",
                                           ["The widget uses the whole screen, hiding the controllers.", "widget.png"]))
                else:
                    self.list_data.append((self.toggle_custom_gui_fullscreen, None, "    \u2610 Fullscreen widget",
                                           ["The widget uses the whole screen, hiding the controllers.", "widget.png"]))
                widgets = engine.get_custom_gui_widgets()
                if len(widgets) > 1:
                    current = engine.get_custom_gui_widget()
                    for widget in widgets:
                        mark = "\u25c9" if widget['uri'] == current else "\u25cb"
                        self.list_data.append((self.select_custom_gui_widget, widget['uri'], f"    {mark} {widget['label']}",
                                               ["Use this custom GUI widget for this processor's engine.", "widget.png"]))
            else:
                self.list_data.append((self.toggle_custom_gui_allow, None, "\u2610 Custom GUI widget",  ["Load a custom GUI widget for this processor's engine.", "widget.png"]))

        #self.list_data.append((self.control_view, None, "Control View"))
        # Processor info
        self.list_data.append((self.show_details, None, "Info", ["Show information about this processor.", "info.png"]))
        grouping = getattr(self.processor.engine, "grouping_text", lambda: None)()
        if grouping:
            self.list_data.append((self.show_grouping, None, "Grouping", [grouping, "info.png"]))

        engine = self.processor.engine
        if getattr(engine, "has_window", lambda: False)():
            title = "Hide plugin window" if engine.window_shown() else "Show plugin window"
            self.list_data.append((self.toggle_window, None, title,
                                   ["Show or hide the plugin's own window on the display.", "info.png"]))

        compare = getattr(engine, "compare_options", lambda: [])()
        if compare:
            self.list_data.append((None, None, "> Compare"))
            for step, title, info in compare:
                self.list_data.append((self.compare_step, step, title, [info, "info.png"]))

        spectrum = getattr(engine, "rta_options", lambda: [])()
        if spectrum:
            self.list_data.append((None, None, "> Spectrum"))
            for word, title, info in spectrum:
                self.list_data.append((self.choose_rta, word, title, [info, "info.png"]))
            for word, title, info in getattr(engine, "rta_draw_options", lambda: [])():
                self.list_data.append((self.choose_rta_draw, word, title, [info, "info.png"]))

        placement = getattr(engine, "placement_options", lambda: [])()
        if placement:
            self.list_data.append((None, None, "> Advanced: Placement"))
            for mode, title, info in placement:
                self.list_data.append((self.choose_placement, mode, title, [info, "info.png"]))

        self.list_data.append((None, None, "> Add to chain"))
        len_check = len(self.list_data)
        pos = "series" if self.processor.type in ["MIDI Synth", "MIDI Tool"] or self.processor.eng_code in ["MI", "MX"] else "parallel"
        if self.processor.type in ("MIDI Synth", "MIDI Tool"):
            self.list_data.append((self.add_midi_processor, None, "Insert MIDI Processor",
                                   [f"Insert a new MIDI processor in the chain in {pos} with this processor.", "midi_processor.png"]))
        if self.processor.type in ("MIDI Synth", "Audio Effect", "Audio Generator"):
            self.list_data.append((self.add_audio_processor, None, "Insert Audio Processor",
                                   [f"Insert a new audio processor in the chain in {pos} with this processor.", "audio_processor.png"]))
        if len(self.list_data) == len_check:
            self.list_data.pop() # Remove section title for empty section

        super().fill_list()

    def build_view(self):
        curproc = self.zyngui.get_current_processor()
        if curproc.id < -1:
            return False
        if self.processor != curproc:
            self.processor = curproc
            self.last_random = {}
        super().build_view()
        if self.index >= len(self.list_data):
            self.index = len(self.list_data) - 1
        zynsigman.register_queued(zynsigman.S_PROCESSOR, zynsigman.SS_PROCESSOR_BYPASS, self.bypass_cb)
        return True

    def hide(self):
        zynsigman.unregister(zynsigman.S_PROCESSOR, zynsigman.SS_PROCESSOR_BYPASS, self.bypass_cb)
        super().hide()

    def bypass_cb(self, zctrl):
        # Called from the signal queue thread: update the list in the Tk thread
        if self.processor and self.processor.type == "Audio Effect" and self.processor.eng_code not in ("MI", "MR"):
            self.after_idle_shown(self.update_list)

    def select_action(self, i, t='S'):
        self.index = i

        if self.list_data[i][0] is None:
            pass
        elif self.list_data[i][1] is None:
            self.list_data[i][0]()
        else:
            self.list_data[i][0](self.list_data[i][1])

    def show_details(self):
        self.zyngui.screens["engine"].show_details(self.processor.eng_code)

    def show_grouping(self):
        self.zyngui.show_info(self.processor.engine.grouping_text())

    def compare_step(self, step):
        failure = self.processor.engine.compare_step(step)
        if failure:
            self.zyngui.show_info(f"Compare: {failure}")
        self.update_list()

    def choose_rta(self, word):
        self.processor.engine.choose_rta(word)
        self.update_list()

    def choose_rta_draw(self, word):
        self.processor.engine.choose_rta_draw(word)
        self.update_list()
    def choose_placement(self, mode):
        """Move the plugin where the person chose, after the warning that a move restarts it; the reason line, or the
        refusal by name, said after it."""
        self.zyngui.show_confirm(self.processor.engine.place_warning(), self.place_confirmed, mode)

    def place_confirmed(self, mode):
        failure = self.processor.engine.place(mode)
        self.zyngui.show_info(failure or self.processor.engine.placement_text() or "Placement taken.")

    def toggle_window(self):
        failure = self.processor.engine.toggle_window()
        if failure:
            self.zyngui.show_info(f"Plugin window: {failure}")
        self.update_list()

    def add_processor(self, proc_type=None):
        if proc_type is None:
            proc_type = self.processor.type
        try:
            if self.processor.type == "MIDI Synth":
                if proc_type == "Audio Effect":
                    slot = -1
                else:
                    slot = None
            else:
                slot = self.processor.get_chain_slot() + 1
        except:
            slot = None
        self.zyngui.modify_chain({
            "chain_id": self.processor.chain.chain_id,
            "type": proc_type,
            "midi_thru": self.processor.midi_chan is not None,
            "audio_thru": proc_type == "Audio Effect",
            "slot": slot
        })

    def add_midi_processor(self):
        self.add_processor("MIDI Tool")

    def add_audio_processor(self):
        self.add_processor("Audio Effect")

    def processor_remove(self):
        self.zyngui.show_confirm(f"Do you want to remove {self.processor.engine.name} from chain?", self.do_remove, autoclose=False)

    def do_remove(self, unused=None):
        self.state_manager.start_busy("processor_options::do_remove", "Removing processor")
        self.chain_manager.remove_processor(self.processor.chain.chain_id, self.processor)
        zynautoconnect.request_audio_connect(True)
        zynautoconnect.request_midi_connect(True)
        self.processor = None
        self.zyngui.wait_show_loading(0.5)
        self.zyngui.prune_screen_history("processor_options", soft=False)
        self.state_manager.end_busy("processor_options::do_remove")

    def preset_list(self):
        self.zyngui.cuia_bank_preset(self.processor)

    def reload(self):
        chain_id = self.processor.chain.chain_id
        processor = self.chain_manager.reload_processor(self.processor)
        if processor:
            zynautoconnect.request_audio_connect(True)
            zynautoconnect.request_midi_connect(True)
            self.processor = processor
            self.zyngui.chain_control(chain_id, processor, reset=False)
        else:
            self.zyngui.show_info(f"Can't reload {self.processor.name}", 2000)
            if self.processor.chain is None:
                # Removed but not restarted => leave the options of the removed processor
                self.processor = None
                self.zyngui.prune_screen_history("processor_options", soft=False)

    def midi_clean(self):
        if self.processor:
            self.zyngui.show_confirm(f"Do you want to clean MIDI-learn for ALL controls in {self.processor.name}?",
                                     self.chain_manager.clean_midi_binding, self.processor)

    def midi_restore(self):
        if self.processor:
            self.zyngui.show_confirm(f"Do you want to restore MIDI-learn to defaults for ALL controls in {self.processor.name}?",
                                     self.chain_manager.restore_default_midi_binding, self.processor)

    def control_view(self):
        self.zyngui.chain_control(hmode=self.zyngui.SCREEN_HMODE_REPLACE)


    def toggle_custom_gui_allow(self):
        self.processor.engine.toggle_custom_gui_allow()
        self.update_list()

    def toggle_custom_gui_fullscreen(self):
        self.processor.engine.toggle_custom_gui_fullscreen()
        self.update_list()

    def select_custom_gui_widget(self, uri):
        self.processor.engine.set_custom_gui_widget(uri)
        self.update_list()

    # FX-Chain management

    def replace(self):
        self.zyngui.modify_chain({
            "chain_id": self.processor.chain.chain_id,
            "processor": self.processor,
            "type": self.processor.type
        })

    def start_move(self, proc=None):
        self.zyngui.screens.get('chain_manager').start_moving_processor()
        self.zyngui.show_screen('chain_manager')

    def randomize(self):
        refresh = not self.last_random
        for zctrl in self.processor.controllers_dict.values():
            if zctrl.is_integer:
                value = random.randint(zctrl.value_min, zctrl.value_max)
            else:
                value = random.random() * (zctrl.value_max - zctrl.value_min)
            self.last_random[zctrl.symbol] = zctrl.value
            zctrl.set_value(value)
        if refresh:
            self.fill_list()

    def undo_randomize(self):
        for zctrl in self.processor.controllers_dict.values():
            try:
                value = self.last_random[zctrl.symbol]
                self.last_random[zctrl.symbol] = zctrl.value
                zctrl.set_value(value)
            except:
                pass

    # Select Path

    def set_select_path(self):
        if self.processor:
            self.select_path.set("{} > Processor Options".format(self.processor.get_basepath()))
        else:
            self.select_path.set("Processor Options")

# ------------------------------------------------------------------------------
