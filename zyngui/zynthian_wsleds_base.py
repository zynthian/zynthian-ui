# ******************************************************************************
# ZYNTHIAN PROJECT: Zynthian GUI
#
# Zynthian GUI Base Class for WS281X LEDs Management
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

import board
import logging
import traceback
import neopixel_spi as neopixel

# Zynthian specific modules
from zyngine.zynthian_signal_manager import zynsigman
from zyngui import zynthian_gui_config

# ---------------------------------------------------------------------------
# Zynthian GUI Base Class for WS281X LEDs Management
# ---------------------------------------------------------------------------


class zynthian_wsleds_base:

    def __init__(self, zyngui):
        self.zyngui = zyngui
        self.state_manager = self.zyngui.state_manager
        self.ctrldev_manager = self.state_manager.ctrldev_manager
        self.zynseq = self.zyngui.state_manager.zynseq

        # LED strip variables
        self.spi_board = None
        self.spi_freq = 6400000
        self.num_leds = 0
        self.wsleds = None

        # LED state variables
        self.blink_count = 0
        self.blink_state = False
        self.pulse_step = 0
        self.brightness = 1

        self.setup_colors()

        # Beat blinking variables
        self.beat = 0
        self.beat_state = False
        self.beat_color = self.wscolor_default
        self.beat_led = None
        self.metro_mode = 0

        self.ended = False

        self.wsled_state_enabled = True
        self.last_wsled_state = ""
        self.wsled_state_changed = False

    def setup_colors(self):
        # Predefined colors
        self.wscolor_off = self.create_color(0, 0, 0)
        self.wscolor_white = self.create_color(120, 120, 120)
        self.wscolor_red = self.create_color(140, 0, 0)
        self.wscolor_green = self.create_color(0, 220, 0)
        self.wscolor_yellow = self.create_color(160, 160, 0)
        self.wscolor_orange = self.create_color(190, 80, 0)
        self.wscolor_blue = self.create_color(0, 0, 220)
        self.wscolor_blue_light = self.create_color(0, 130, 130)
        self.wscolor_purple = self.create_color(130, 0, 130)
        self.wscolor_default = self.wscolor_blue
        self.wscolor_alt = self.wscolor_purple
        self.wscolor_active = self.wscolor_green
        self.wscolor_active2 = self.wscolor_orange
        self.wscolor_active3 = self.wscolor_blue_light
        self.wscolor_admin = self.wscolor_red
        self.wscolor_low = self.create_color(0, 100, 0)
        # Color Codes
        self.wscolors_dict = {
            str(self.wscolor_off): "0",
            str(self.wscolor_blue): "B",
            str(self.wscolor_green): "G",
            str(self.wscolor_red): "R",
            str(self.wscolor_orange): "O",
            str(self.wscolor_yellow): "Y",
            str(self.wscolor_purple): "P",
            str(self.wscolor_blue_light): "T"
        }

    def create_color(self, r, g, b):
        r = int(r * self.brightness)
        g = int(g * self.brightness)
        b = int(b * self.brightness)
        return (r << 16) | (g << 8) | b

    def create_color_from_hex(self, hexcolor):
        r = int(self.brightness * ((hexcolor >> 16) & 0xFF))
        g = int(self.brightness * ((hexcolor >> 8) & 0xFF))
        b = int(self.brightness * (hexcolor & 0xFF))
        return (r << 16) | (g << 8) | b

    def set_brightness(self, brightness):
        if brightness < 0:
            self.brightness = 0
        elif brightness > 1:
            self.brightness = 1
        else:
            self.brightness = brightness
        self.setup_colors()

    def get_brightness(self):
        return self.brightness

    def start(self):
        if self.num_leds > 0:
            try:
                self.spi_board = board.SPI()
                self.wsleds = neopixel.NeoPixel_SPI(self.spi_board,
                                                    self.num_leds,
                                                    pixel_order=neopixel.GRB,
                                                    auto_write=False,
                                                    frequency=self.spi_freq)
                self.ended = False
                self.light_on_all()
            except Exception as e:
                self.wsleds = None
                logging.error(f"Can't start RGB LEDs => {e}")

    def end(self):
        self.ended = True
        self.light_off_all()

    def get_num(self):
        return self.num_leds

    def set_led(self, i, wscolor):
        self.wsleds[i] = wscolor

    def get_led(self, i):
        color = self.wsleds[i]
        return (int(color[0]) << 16) | (int(color[1]) << 8) | int(color[2])

    def light_on_all(self):
        if self.num_leds > 0:
            # Light all LEDs
            for i in range(0, self.num_leds):
                self.wsleds[i] = self.wscolor_default
            self.show()

    def light_off_all(self):
        if self.num_leds > 0:
            # Light-off all LEDs
            for i in range(0, self.num_leds):
                self.wsleds[i] = self.wscolor_off
            self.show()

    def blink(self, i, color):
        if self.blink_state:
            self.wsleds[i] = color
        else:
            self.wsleds[i] = self.wscolor_off

    def pulse(self, i):
        if self.blink_state:
            color = self.create_color(
                0, int(self.brightness * self.pulse_step * 6), 0)
            self.pulse_step += 1
        elif self.pulse_step > 0:
            color = self.create_color(
                0, int(self.brightness * self.pulse_step * 6), 0)
            self.pulse_step -= 1
        else:
            color = self.wscolor_off
            self.pulse_step = 0

        self.wsleds[i] = color

    def metro_cb(self, mode, volume):
        self.metro_mode = mode
        if self.metro_mode == 0 or (self.metro_mode == 1 and self.zynseq.playing_sequences == 0):
            self.wsleds[self.beat_led] = self.beat_color

    def beat_cb(self, beat):
        if self.beat_led is None or self.metro_mode == 0 or (self.metro_mode == 1 and self.zynseq.playing_sequences == 0):
            return
        if self.beat != beat:
            self.beat = beat
            if self.beat == 1 and self.metro_mode != 4:
                self.beat_state = True
                self.wsleds[self.beat_led] = self.wscolor_active2
            elif self.beat_state:
                self.beat_state = False
                self.wsleds[self.beat_led] = self.wscolor_off
            else:
                self.beat_state = True
                self.wsleds[self.beat_led] = self.beat_color
            self.show()

    def update_tempo_wsled(self, workflow):
        if workflow == "tempo":
            self.beat_color = self.wscolor_active
        else:
            self.beat_color = self.wscolor_default
        if self.metro_mode == 0 or (self.metro_mode == 1 and self.zynseq.playing_sequences == 0):
            self.wsleds[self.beat_led] = self.beat_color

    def update(self):
        # Ignore refreshes once end() has lighted-off the LEDs, so a late call
        # from the status thread can't light them up again while exiting.
        #TODO: Refactor to remove shadow of Tk update() method.
        if self.ended:
            return

        # Power Save Mode
        if self.zyngui.state_manager.power_save_mode:
            if self.blink_count % 64 > 44:
                self.blink_state = True
            else:
                self.blink_state = False
            for i in range(0, self.num_leds):
                self.wsleds[i] = self.wscolor_off
            self.pulse(0)
            self.show()

        # Normal mode
        else:
            if self.blink_count % 4 > 1:
                self.blink_state = True
            else:
                self.blink_state = False
            try:
                self.update_wsleds()
            except Exception as e:
                logging.exception(traceback.format_exc())
            self.show()

        # Also in power save mode, so remote views (e.g. webconf mockup) light-off the LEDs like the device.
        # The power save pulse isn't a state color => reported as off.
        self.update_wsled_state()

        self.blink_count += 1

    def update_wsled_state(self):
        """Update the LED state string (wsled_state feedback, workflow capture, controller drivers) if needed"""
        if self.wsled_state_enabled and (self.zyngui.capture_log or self.zyngui.websocket_clients or self.ctrldev_manager.need_wsled_state()):
            try:
                wsled_state = []
                for i in range(self.num_leds):
                    c = str(self.get_led(i))
                    try:
                        wsled_state.append(self.wscolors_dict[c])
                    except:
                        wsled_state.append("0")
                wsled_state = ",".join(wsled_state)
                if wsled_state != self.last_wsled_state:
                    self.last_wsled_state = wsled_state
                    self.wsled_state_changed = True
                    if self.zyngui.capture_log:
                        self.zyngui.write_capture_log("LEDSTATE:" + wsled_state)
                        # logging.debug(f"Capturing LED state log => {wsled_state}")
            except Exception as e:
                logging.error(f"Generating LED state string => {e}")

    def reset_last_state(self):
        self.last_wsled_state = ""
        self.wsled_state_changed = False

    def enable_wsled_state(self):
        self.wsled_state_enabled = True

    def disable_wsled_state(self):
        self.wsled_state_enabled = False
        self.last_wsled_state = ""
        self.wsled_state_changed = False

    def update_wsleds(self):
        pass

    def show(self):
        self.wsleds.show()
        if self.wsled_state_enabled and not self.state_manager.power_save_mode:
            zynsigman.send(zynsigman.S_WSLEDS, zynsigman.SS_WSLEDS_UPDATE)

# ------------------------------------------------------------------------------
