# -*- coding: utf-8 -*-
#
# The control screens of REAL plugins as the UI draws them, by hand (not collected by CI): the screenshots of
# docs/plugin-panels.md. The engine of this tree adds each plugin to a plugin-hostd already listening on
# PHD_PORT (its feedback port PHD_PORT + 1, a jackd of its own);
# then the UI's own control screen (zyngui/zynthian_gui_control.py, its four controllers and, for a panel with bars,
# a curve or a meter, the panel's screen zynthian_widget_omx_panel) is built on a Tk display of the Zynthian's size and
# walked through every page the screen lists. Each page is taken from the X display with ImageMagick's `import`.
#
# Only the UI object (zynthian_gui) is a stand-in: it answers the current processor and the chain's processors. The
# native layer is the suite's fakes (tests/bootstrap.py). The process draws one display size and one look, so run it
# once per pair:
#
#   Xvfb :9 -screen 0 1024x768x24 &  DISPLAY=:9 W=480 H=320 WIRING=V4 LOOK=stock OUT=/tmp/shots \
#   PHD_PORT=17556 PHD_URIS="clap:/usr/lib/clap/omx-strip.clap#org.openmixer.strip" \
#   python3 -m pytest -s tools/panel_screens.py
#
# A plugin panel's meters are drawn through omx-dsp's meter view door, libomx-dsp-view.so.0 by its default name
# (zynthian_meter_view.LIBRARY); ZYNTHIAN_OMX_METER_VIEW names another build of it.
#
# LOOK=vintage sources zynthian-sys's config/ui-looks/vintage.sh (VINTAGE names the file). The daemon must run
# the plugin (on a desk with no qualification records: `require_pins 0` in its -c file), or the page cut misses the
# plugin's own remote-controls pages and every value is its default. Pass `-o timeout=0`: a plugin's pages take more
# than the suite's per-test minute.
#
# Copyright (C) 2026 Pau Aliagas <linuxnow@gmail.com>
# SPDX-License-Identifier: GPL-2.0-or-later

import json
import os
import re
import subprocess
import sys
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "tests"), ROOT]
import tests.bootstrap  # noqa: E402,F401  the fake native layer, before any production module

W, H = int(os.environ.get("W", "480")), int(os.environ.get("H", "320"))
LOOK = os.environ.get("LOOK", "stock")
OUT = os.environ.get("OUT", "/tmp/shots")
PORT = int(os.environ.get("PHD_PORT", "17556"))
URIS = os.environ.get("PHD_URIS", "clap:/usr/lib/clap/omx-strip.clap#org.openmixer.strip").split()
# a snapshot (.zss) whose PH processors are taken instead of PHD_URIS, each set to the snapshot's controller values
SNAPSHOT = os.environ.get("SNAPSHOT")
SETTLE = float(os.environ.get("SETTLE", "1.5"))
# VALUES='{"omx-eq8": {"symbol": value, ...}, ...}': the controller values set on a plugin (by its file's stem) through
# the engine before its pages are taken, read back from the daemon, as a snapshot's are; DUMP=1 prints its symbols
VALUES = json.loads(os.environ.get("VALUES") or "{}")
# RTA=pre|post|both (RTA_DELTA=1 for the delta): the curve panels' measured spectrum, the panel's omx-dsp-rta-read child
# reading the taps the mode shows while a signal plays into the plugin, the mode chosen in the processor's options
# (choose_rta: the options screen is taken too, ...-rta-<mode>-options); the screen refreshes as the UI's loop would
# (plot_zctrls), so the newest frame is drawn. Pictures are named ...-rta-<mode>[-delta]-<page>; RTA_PAGES takes
# only the first n pages (a curve's section is above every page).
RTA = os.environ.get("RTA")
RTA_DELTA = os.environ.get("RTA_DELTA") == "1"
RTA_PAGES = int(os.environ.get("RTA_PAGES", "0"))

# the UI's settings, after tests.bootstrap dropped every inherited ZYNTHIAN_* variable
os.environ.update(DISPLAY_WIDTH=str(W), DISPLAY_HEIGHT=str(H), ZYNTHIAN_WIRING_LAYOUT=os.environ.get("WIRING", "V4"),
                  ZYNTHIAN_UI_LOOK=LOOK)
if LOOK == "vintage":
    with open(os.environ["VINTAGE"]) as f:
        for line in f:
            m = re.match(r'export (ZYNTHIAN_UI_[A-Z0-9_]+)="?([^"\n]*)"?', line)
            if m:
                os.environ[m.group(1)] = m.group(2)
sys.argv[0] = "zynthian_main.py"  # zynthian_gui_config opens its Tk display only for the UI's own main

from zyngine import zynthian_state_manager  # noqa: E402,F401  the real package first, in the order the UI imports in
from zyngui import zynthian_gui_config as cfg  # noqa: E402
from test_engine_plugin_hostd import plugin_hostd_case, ph  # noqa: E402
from zyngine import zynthian_plugin_hostd_catalogue as cat  # noqa: E402


def slug(text):
    return re.sub(r"-+", "-", "".join(c if c.isalnum() else "-" for c in text)).strip("-").lower()[:48]


class Screens(plugin_hostd_case):

    def setUp(self):
        super().setUp()
        os.environ["PATH"] = "/usr/bin:/bin"  # the installed omx-panel and node
        self.port = PORT
        ph.daemon = ph.plugin_hostd_daemon(PORT)
        ph.daemon.start_script = os.path.join(self.tmp, "not-installed")
        os.makedirs(OUT, exist_ok=True)
        if RTA:  # the RTA's taps are the plugin's ports in the jackd the daemon runs on, as zynautoconnect reads them
            import jack
            self.jack = jack.Client("panel-screens", no_start_server=True)
            sys.modules["zynautoconnect"].get_ports.side_effect = (  # zynautoconnect.get_ports, on this client
                lambda name, is_input=None: self.jack.get_ports(name, is_input=is_input))

    def add_real(self, uri, n):
        """The plugin as the UI's catalogue has it from omx-clap-scan of its directory (its name, its features)."""
        path = uri[5:].partition("#")[0]
        scan = json.loads(subprocess.run(["omx-clap-scan", "--json", os.path.dirname(path)], capture_output=True,
                                         text=True, check=True, timeout=300).stdout)
        cat.add_catalogue(self.info, clap=cat.scanned_plugins(scan), binary="/usr/bin/plugin-hostd")
        return self.add(self.chain(n), "PH/" + uri)

    def control_screen(self, proc):
        from unittest import mock
        from zyngui.zynthian_gui_control import zynthian_gui_control
        zyngui = mock.MagicMock()
        zyngui.get_current_processor.return_value = proc
        zyngui.get_alt_mode.return_value = False
        zyngui.zynpot_pr_state = [0] * 4
        zyngui.chain_manager.get_processors.return_value = [proc]
        sm = zyngui.state_manager  # the topbar's status: nothing muted, recording or playing
        sm.zynmixer_bus.get_mute.return_value = False
        sm.audio_recorder.status = sm.status_audio_player = sm.status_midi_recorder = sm.status_midi_player = False
        sm.zynseq.libseq.isMidiRecord.return_value = False
        sm.zynseq.playing_sequences = 0
        sm.status_xrun = sm.status_undervoltage = sm.status_overtemp = False
        sm.status_cpu_load = 10
        zyngui.after_idle = cfg.top.after_idle  # the screen shows its widget on Tk's idle time
        zyngui.after = cfg.top.after
        cfg.zyngui = zyngui
        screen = zynthian_gui_control()
        screen.chain_manager, screen.state_manager = zyngui.chain_manager, sm
        return screen

    def take(self, name, screen=None):
        top = cfg.top
        end = time.monotonic() + SETTLE
        while time.monotonic() < end:  # the widget builds on Tk's idle time and draws then
            top.update()
            if RTA and screen is not None:
                screen.plot_zctrls()  # the UI's refresh: the widget hands the newest spectrum frame to the view
            time.sleep(0.02)
        path = os.path.join(OUT, name + ".png")
        subprocess.run(["import", "-window", "root", "-crop", f"{W}x{H}+0+0", "+repage", path], check=True)
        return path

    def choose_rta(self, screen, proc, word, name):
        """The spectrum's mode chosen the way a user does: the panel's long press opens the processor's options over
        the control screen (show_menu), the Spectrum row of `word` is selected, and the control screen is shown again.
        The options screen is the UI's own, drawn on this display and taken as a picture."""
        from zyngui.zynthian_gui_processor_options import zynthian_gui_processor_options
        screen.hide()
        options = zynthian_gui_processor_options()
        options.processor = proc
        options.fill_list()
        options.show()
        rows = [i for i, row in enumerate(options.list_data) if row[0] == options.choose_rta and row[1] == word]
        self.assertEqual(len(rows), 1, f"the options list no Spectrum {word}: {[row[2] for row in options.list_data]}")
        options.select(rows[0])
        path = self.take(name)
        print(f"  options {[row[2] for row in options.list_data if row[0] == options.choose_rta]} -> "
              f"{os.path.basename(path)}", flush=True)
        options.select_action(rows[0])
        print(f"  chose {word}: the processor's mode {proc.engine.rta()}", flush=True)
        options.hide()
        options.destroy()
        screen.show()
        for _ in range(3):
            cfg.top.update()
            screen.plot_zctrls(force=True)

    def snapshot_plugins(self):
        """[(uri, {symbol: value})] of the snapshot's PH processors, in its chains' order."""
        with open(SNAPSHOT) as f:
            snap = json.load(f)
        zs3 = snap["zs3"][snap.get("last_zs3_id", "zs3-0")]["processors"]
        out = []
        for chain in snap["chains"].values():
            for slot in chain["slots"]:
                for pid, code in slot.items():
                    if code.startswith("PH/clap:"):
                        ctl = zs3.get(pid, {}).get("controllers", {})
                        out.append((code[3:], {k: v["value"] for k, v in ctl.items()}))
        return out

    def test_every_page_of_each_plugin(self):
        plugins = self.snapshot_plugins() if SNAPSHOT else [
            (uri, VALUES.get(uri.rpartition("/")[2].split(".")[0], {})) for uri in URIS]
        for n, (uri, values) in enumerate(plugins, 1):
            proc = self.add_real(uri, n)
            engine = proc.engine
            if os.environ.get("DUMP") == "1":
                for symbol, z in engine.zctrls.items():
                    print(f"  zctrl {uri.rpartition('/')[2].split('.')[0]} {symbol} {z.name!r} = {z.value} [{z.value_min}, {z.value_max}] {z.labels or ''}", flush=True)
            for symbol, value in values.items():  # what loading the snapshot sets, through the engine to the daemon
                self.assertIn(symbol, engine.zctrls, f"{uri}: the snapshot sets {symbol}, a control the engine has not")
                engine.zctrls[symbol].set_value(value)
            if values:
                got = engine.read_values(values)
                print(f"  the daemon reads back: {got}", flush=True)
                for symbol, value in values.items():
                    self.assertAlmostEqual(float(got[symbol]), float(value), places=3, msg=f"{uri}: {symbol}")
            deadline = time.monotonic() + 30
            while not engine.drawn and time.monotonic() < deadline and not engine._ctrl_screens:
                time.sleep(1)
                engine.set_drawn_view()
            stem = slug(uri.rpartition("/")[2].split(".")[0])
            layout = engine.drawn[0] if engine.drawn else {}
            print(f"\n{uri}: {len(engine._ctrl_screens)} pages, panel screen "
                  f"{os.path.basename(engine.custom_gui_fpath or '-')}, displays "
                  f"{[d.get('kind') for d in layout.get('displays') or []]}, meters {len(layout.get('meters') or [])}",
                  flush=True)
            if os.environ.get("DUMP") == "1" and engine.drawn:  # each display's reply, as plugin-hostd answers it
                eph = sys.modules["zyngine.zynthian_engine_plugin_hostd"]
                for k, _ in enumerate(layout.get("displays") or []):
                    engine.curve_drawing(k)
                    try:
                        print(f"  curve_points {k}: {eph.daemon.call(eph.command('curve_points', engine.instance, k, 96))[1]!r}"[:400],
                              flush=True)
                    except Exception as e:
                        print(f"  curve_points {k}: {e!r}", flush=True)
            screen = self.control_screen(proc)
            screen.build_view()
            screen.fill_list()
            screen.show()
            pages = [i for i, row in enumerate(screen.list_data) if len(row) >= 5 and row[1] != -1]
            if RTA and RTA_PAGES:
                pages = pages[:RTA_PAGES]
            rta = f"rta-{RTA}{'-delta' if RTA_DELTA else ''}-" if RTA else ""
            print(f"  screens {[name for name, _ in engine._ctrl_screens]}", flush=True)
            for k, i in enumerate(pages):
                screen.set_mode_control()
                screen.select(i)
                for _ in range(3):
                    cfg.top.update()
                    screen.plot_zctrls(force=True)
                if RTA:
                    if k == 0:  # chosen as a user does: the processor's options, the Spectrum row (see choose_rta)
                        self.choose_rta(screen, proc, "delta" if RTA_DELTA else RTA, f"{stem}-{W}x{H}-{LOOK}-{rta}options")
                    for widget in screen.widgets.values():
                        if hasattr(widget, "set_rta_mode"):
                            print(f"  rta {widget.rta_mode}{' delta' if widget.rta_delta else ''}: reader "
                                  f"{widget.spectrum.argv if widget.spectrum else None}", flush=True)
                title = screen.list_data[i][2]
                zs = [z.short_name if z else "-" for z in (screen.zcontrollers or [])]
                path = self.take(f"{stem}-{W}x{H}-{LOOK}-{rta}{k:02d}-{slug(title)}", screen)
                print(f"  page {k:02d} {title!r}: {zs} -> {os.path.basename(path)}", flush=True)
            if RTA:  # the page list has no curve: no spectrum on it
                screen.hide()
                screen.destroy()
                continue
            # the list of pages (the screen in select mode): the home of the plugin's controls
            screen.set_mode_select()
            cfg.top.update()
            screen.hide_widgets()
            screen.select(pages[0])
            path = self.take(f"{stem}-{W}x{H}-{LOOK}-home")
            print(f"  home (page list) -> {os.path.basename(path)}", flush=True)
            screen.hide()
            screen.destroy()


if __name__ == "__main__":
    unittest.main()
