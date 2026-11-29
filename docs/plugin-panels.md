# Plugin panels on the PH engine

A plugin run by the PH engine (plugin-hostd, `ZYNTHIAN_PLUGIN_ENGINE=plugin-hostd`) reaches the screen in one of two
ways:

- **Controller pages.** Every plugin. Its controls are cut into pages of four, one page per screen, and the control
  screen lists the pages between the four controllers (knobs at the corners) or beside them (knobs on the right, the
  V5's layout). The page order is the plugin's: the **Easy** page first (the controls a quick setup needs, as the
  plugin declares them), then each of its sections kept whole. A section with more than four controls goes on over
  pages counted `n/m` (`Gate`, `Gate 2/3`, `Gate 3/3`); a section with an inner group is named by both (`EQ: EQ 1`,
  `Bands: Band 1 – Band 2`). A page may hold fewer than four controls; the empty slot stays empty.
- **The panel screen.** A plugin whose panel has a curve, a meter or a bar group gets a drawn panel in the place of
  the page list: the page's four controls stay on the knobs, and the panel draws the plugin's sections with their
  values, its curve and its meters. Zynthian draws it itself, in Tk and PIL, from the panel omx-panel describes
  (`omx-panel describe --layout`, read as data); a meter's fall and peak marker are omx-dsp's meter view law, read
  through its view library (`libomx-dsp-view.so.0`). Without that library the meters are not drawn, and the log says so
  once.

A controller's title is its label and its unit's symbol (`Trim dB`, `HPF Slope dB/oct`, `Comp Mix %`); a control
with no unit shows none.

The pictures here were taken with `tools/panel_screens.py` (below) on a desktop, with the values set through the
engine and read back from plugin-hostd, not at the plugins' defaults: omx-eq8 with the high-pass on at 40 Hz, band 1 a
low shelf +6 dB at 100 Hz, band 4 a bell -9 dB at 400 Hz (Q 1.5), band 6 a bell +9 dB at 2.5 kHz and band 8 a high
shelf -6 dB; omx-comp at threshold -30 dB, ratio 6, knee 12 dB, makeup 6 dB; omx-delay with 3 taps at 400 ms,
feedback 0.5.

## Controller pages: omx-strip

omx-strip, a channel strip (input, filters, gate, EQ, compressor), has no curve or meter, so it is controller pages
alone. The page list and the Gate page, at 480x320:

![omx-strip: the page list](panels/omx-strip-480x320-stock-home.png)
![omx-strip: Gate](panels/omx-strip-480x320-stock-03-gate.png)
![omx-strip: EQ: EQ 1](panels/omx-strip-480x320-stock-06-eq-eq-1.png)

On the encoders: in the page list the **select** knob moves through the pages and a press opens one; on a page the
**four knobs** move the four controls in the order the page shows them. **Back** returns to the list. A touch on a
control selects it, a drag moves it.

## The panel screen

| What it draws | Plugin | Picture |
|---|---|---|
| a **transfer curve** (input level against output level; the thin diagonal is 1:1) and four **meters**, the gain-reduction one falling from the top | omx-comp | ![omx-comp](panels/omx-comp-480x320-stock-02-comp.png) |
| an **EQ response** (gain against frequency, 20 Hz to 20 kHz on a log axis) | omx-eq8 | ![omx-eq8](panels/omx-eq8-480x320-stock-02-bands-band-1-band-2.png) |
| a delay's **taps** (each tap a stem at its time, its height its level, dimmer as the feedback darkens it) | omx-delay | ![omx-delay](panels/omx-delay-480x320-stock-03-taps.png) |

A curve is computed by plugin-hostd from the plugin's values as they are now, so it moves as a knob moves; the word
`modelled` in its corner says it is computed, not measured. Touch a control on the panel and drag to move it; a
two-finger pinch changes a band's Q on a multi-touch screen; the wheel, the encoders and the arrow keys step it.

### The V5 layout: every controller on the right

`ZYNTHIAN_UI_GRAPHIC_LAYOUT` (web configurator, Interface > UI Options, Controller widgets layout) chooses where the
four controllers go. On Auto, a V5 (`ZYNTHIAN_WIRING_LAYOUT="V5"`) puts all four on the right, each a quarter of the
screen high, and the list or the panel fills the left:

![omx-eq8 on a V5: the page list](panels/omx-eq8-800x480-stock-home.png)
![omx-eq8 on a V5: a page](panels/omx-eq8-800x480-stock-02-bands-band-1-band-2.png)

## The measured spectrum under a curve

Under an EQ response the panel draws the **measured spectrum** of the plugin's signal: the curve says what the EQ is
set to do, the spectrum shows what the audio is. While the panel is shown, `omx-dsp-rta-read` (from omx-dsp) runs as the
panel's child: it listens to the plugin's JACK ports (it never feeds the mix) and ten times a second gives the
levels of log-spaced bands, which the panel draws as bars, or a line, under the curve. When the panel is hidden, or another
screen is shown over the control screen, the reader stops; it starts again when the panel is back.

The mode is chosen in the processor's options (the panel's long press, or the control screen's menu), under
**Spectrum**, the shown one checked:

![the processor's options](panels/omx-eq8-800x480-stock-rta-post-options.png)

| Mode | What is drawn | Pink noise at -18 dBFS through omx-eq8 |
|---|---|---|
| **post** (default) | what the plugin gives: the output's spectrum, filled | ![post](panels/omx-eq8-800x480-stock-rta-post-00-easy.png) |
| **pre** | what the plugin is given: the input's spectrum, filled | ![pre](panels/omx-eq8-800x480-stock-rta-pre-00-easy.png) |
| **both** | the output filled, the input as a line over it: where the fill rises above the line the EQ boosts, under it it cuts | ![both](panels/omx-eq8-800x480-stock-rta-both-00-easy.png) |
| **delta** | the output's level less the input's, per band, as bars about the middle of the window: up in one colour where the EQ boosts, down in another where it cuts, none within omx-dsp's deadband | ![delta](panels/omx-eq8-800x480-stock-rta-both-delta-00-easy.png) |

Under the modes, **Draw** chooses how the spectrum is drawn: **bars** (the default), a bar per band as in the pictures
above, or **line**, a line joining the band levels in the bars' colours. The reader gives log-spaced bands, so the line
joins those; it is no full-FFT trace. As a line, delta runs about the middle (a boost above, a cut below, flat within
the deadband), and both draws the output as the line with the input staying the thin line in its own colour.

The mode and the drawing are the processor's: a snapshot keeps them. It needs `omx-dsp-rta-read` on `PATH` (`ZYNTHIAN_OMX_RTA_READ` names
another) and omx-dsp's `rta.json` (omx-dsp-contract); without either the curve is drawn with no spectrum and the
reason is logged once. A plugin that shares one JACK client with others in a grouped chain shows the input only if it
is first in the group, the output only if it is last, and no spectrum in the middle.

## The vintage look

With `ZYNTHIAN_UI_LOOK=vintage` (`docs/ui-look-vintage.md`) the four controllers, and the knobs and switches of the
panel screen, are drawn as aluminium knobs, pill switches and segmented selectors:

![omx-comp, vintage](panels/omx-comp-480x320-vintage-02-comp.png)
![omx-strip, vintage](panels/omx-strip-480x320-vintage-03-gate.png)

## How the pictures are made

`tools/panel_screens.py` builds the UI's own control screen (`zyngui/zynthian_gui_control.py`, its four controllers,
the panel screen) on a Tk display of the Zynthian's size, adds each plugin to a running plugin-hostd through this
tree's engine, and takes every page the screen lists from the X display. Only the UI object is a stand-in. The
header of the tool lists its settings (size, wiring layout, look, the plugins, the values, the spectrum mode and the
signal). It is run by hand, not by the test suite:

```
Xvfb :9 -screen 0 1024x768x24 &
jackd -r -d dummy -r 48000 -p 256 &
plugin-hostd -p 17556 -f 17557 -c <a config with require_pins 0> &
DISPLAY=:9 W=480 H=320 WIRING=V4 LOOK=stock OUT=/tmp/shots PHD_PORT=17556 \
  PHD_URIS="clap:/usr/lib/clap/omx-eq8.clap#org.openmixer.eq8" \
  python3 -m pytest -s -o timeout=0 tools/panel_screens.py
```

The pictures above were taken in a Debian trixie container with plugin-hostd 0.22.5, omx-panel 0.17.5, omx-plugins
0.22.5, omx-clap-host 0.36.0, and omx-dsp 0.34.10's omx-dsp-rta-read and meter view library (`libomx-dsp-view0`), at
480x320 and 800x480; the spectrum pictures with pink noise at -18 dBFS played into the plugin's inputs by a JACK
client. With those packages plugin-hostd computes no curve for omx-plugins 0.22.5, so the curve frames are empty and
omx-delay and omx-comp show no display.

`tools/panel_touch.py` is the same harness on a touch screen: as root, with `modprobe uinput`, it makes a virtual
multi-touch screen that Zynthian's touch driver and the panel both read, then taps, drags and pinches the panels of
real plugins and reads every value back from plugin-hostd. Its header lists its settings.
