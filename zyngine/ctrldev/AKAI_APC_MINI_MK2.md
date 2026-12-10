# Akai APC mini mk2 Driver for Zynthian V5 (Vangelis)

Community control-device driver for the [Akai APC mini mk2](https://www.akaipro.com/apc-mini-mk2) USB pad controller, written for the Zynthian V5 "Vangelis" ctrldev framework. Version 2.2, tested on ZynthianOS Vangelis-2612.1 (zynthian-ui vangelis-2612.1, Kit V5 / Pi 5). It turns the APC mini mk2 into a full Zynbleton/ZynPad clip launcher, mixer and performance instrument.

## Features

- **Zynbleton clip launcher**: the 8x8 RGB pad grid mirrors the Zynbleton view (columns = chains, rows = phrases). Pad colours match the on-screen group palette exactly (dim = stopped, solid = playing, blink = queued, red blink = stopping).
- **Scene Launch buttons**: launch phrase rows, with LED feedback for playing / existing phrases.
- **Mode-dependent Track buttons**: Stop, Solo, Mute, Record-arm, Select chain (switch with Shift + Soft Key 1-5, matching the printed labels).
- **Fader modes**: Volume, Pan, Send, Device (Shift + Track 1-4); Master fader controls the main mixbus level.
- **Navigation**: Shift + Track 5-8 sends arrow-key CUIA navigation.
- **Drum mode**: Shift + Drum. Pads play the active chain in four identical 4x4 quadrants (Ableton drum-rack layout). All 64 pads light up in quadrant colours: lower-left blue, lower-right red, upper-left green, upper-right yellow; pressed pads flash at full brightness in their quadrant colour. `DRUM_LAYOUT` selects the note mapping: `mirror` (default) lets all quadrants play the same 16 GM drum notes 36-51; `expand` gives each quadrant its own 16-note block (36-51 / 52-67 / 68-83 / 84-99), so with an instrument that maps more notes (e.g. a bigger sfizz drum kit) each quadrant can address different sounds or kits. The driver repeatedly forces the device back to session mode and repaints during mode entry, so the lighting appears reliably on the first press.
- **Note mode**: Shift + Note. Pads play chromatic notes on the active chain; scale, root note, layout and octave are configured on the device (hold Shift + Note for the settings matrix).
- **Pattern recording**: notes played in drum/note mode are also fed into the step sequencer record input (ZMOP_STEP), so pattern recording captures them exactly like notes from a normal hardware controller.
- **Multi-port aware**: the APC mini mk2 exposes two USB MIDI ports (controller + notes). Zynthian loads one driver instance per port; the driver shares its mode state across both instances.

## Requirements

- Zynthian V5.x (Vangelis) with the `zyngine/ctrldev` framework
- Akai APC mini mk2 connected via USB (device mode set to "Ableton" is not required; the driver forces session mode on start)

## Installation

The driver is a single Python file: `zynthian_ctrldev_akai_apc_mini_mk2.py`

**Option A: webconf terminal**

1. In the webconf, open **System → Terminal**.
2. Copy the file to the user driver directory:

```bash
mkdir -p /zynthian/zynthian-ui/zyngine/ctrldev_user
cp zynthian_ctrldev_akai_apc_mini_mk2.py /zynthian/zynthian-ui/zyngine/ctrldev_user/
rm -rf /zynthian/zynthian-ui/zyngine/ctrldev_user/__pycache__
systemctl restart zynthian
```

(If you paste the file with the webconf text editor or `cat`, keep the exact filename; the module and class name must match.)

**Option B: SSH / SCP**

```bash
scp zynthian_ctrldev_akai_apc_mini_mk2.py root@zynthian.local:/zynthian/zynthian-ui/zyngine/ctrldev_user/
ssh root@zynthian.local "systemctl restart zynthian"
```

The driver auto-loads when the APC mini mk2 is detected. After a restart, verify in the log:

```bash
journalctl -b --no-pager | grep -i "apc mini"
```

You should see two `APC mini mk2: driver bound to '...'` lines (one per USB MIDI port). Note that the GUI on current Vangelis builds does not forward INFO-level logging to the journal, so the quickest check is simply pressing a pad: if Zynthian reacts and the pads light up, the driver is loaded.

## Control mapping

| Control | Session mode (default) | Shift + control |
| --- | --- | --- |
| Pad grid (8x8) | Launch / stop clips (chain column, phrase row) | Select chain & phrase, open pad editor |
| Scene Launch 1-5 | Launch phrase row | Set Track button mode (Stop / Solo / Mute / Rec / Select) |
| Scene Launch 6 (Drum) | Enter drum mode / leave drum mode (toggle) | Same via the native Shift+Drum combo |
| Scene Launch 7 (Note) | Enter note mode / leave note mode (toggle) | Same via the native Shift+Note combo |
| Scene Launch 8 (Stop All) | Stop all sequences | Stop all sequences |
| Track 1-4 (Vol/Pan/Send/Device) | Mode-dependent track function (LED feedback) | Fader mode: Volume / Pan / Send / Device |
| Track 5-8 (arrows) | Mode-dependent track function | Navigation: up / down / left / right |
| Faders 1-8 | Current fader mode (chain levels etc.) | same |
| Master fader | Main mixbus level | same |

**Mode switching**: press **Drum or Note without Shift** to enter drum / note mode from the launcher, and the same button again to return. Shift + Drum / Shift + Note work as native hardware combos for entering, and Shift + Drum also exits drum mode at any time (the driver recognizes the combo via the Shift button signal). Shift + Scene 1-5 also returns to the launcher. The driver restores the Zynbleton pad colours automatically.

**How mode switching works internally**: the APC's native firmware consumes the Shift+Drum / Shift+Note combos, so the driver drives its session/note/drum state machine from the device's mode announcements, plus one extra signal: during driver-internal drum mode the device is held in session mode, so the Shift button note-on always arrives. A drum announcement while Shift is held or was just pressed is therefore the user's Shift+Drum exit (at any time, even right after entering); a drum announcement without Shift is a native slip and gets stabilized. The plain Drum / Note buttons are direct toggles via SysEx, which is the most reliable path: no native combo is involved, and accidental launches of phrase rows 6/7 cannot happen.

## Drum / Note play modes

- **Drum mode**: the 8x8 matrix acts as four identical 4x4 quadrants, lower-left = drum-rack slots 1-16, mapped to GM drum notes 36-51 (C1 = bass drum). With the default `mirror` layout all four quadrants trigger the same 16 sounds; with `expand` each quadrant plays its own 16-note block (36-51 / 52-67 / 68-83 / 84-99). Drum mode is driver-internal (the device stays in session mode) so the driver can light the pads: each quadrant glows in its own dim colour (lower-left blue, lower-right red, upper-left green, upper-right yellow), the pressed pad flashes at full brightness in its quadrant colour. The lighting is independent of the loaded instrument, so it never needs repainting when chains or instruments change. Because Shift+Drum is also a native hardware combo (the device can slip into native drum mode and even swallow a single correction SysEx), the driver repeatedly forces session mode and repaints, spread over about a second, until the quadrant lighting appears on the first press.
- **Note mode**: pads play chromatic notes on the active chain. Choose a low base octave on the device: pad notes at 96 and above would collide with the button note range, so the highest octaves are not playable.
- In both modes the notes go to the **active chain** (its MIDI channel). Scene/Track buttons and faders keep working, and played notes are recorded when pattern recording is armed.
- The hardware manages its own pad LEDs in note mode; in drum mode the driver lights the drum zone. Zynbleton colours return when you exit.

## Configuration constants

All tuning constants are at the top of the file:

| Constant | Default | Meaning |
| --- | --- | --- |
| `dev_ids` | `["APC mini mk2 Control", "APC mini mk2 Notes"]` | MIDI input port names for auto-loading (as reported by `amidi -l` on ZynthianOS Vangelis); adjust if your ports are named differently |
| `PAD_ROWS_INVERTED` | `False` | Set to `True` if the pad grid appears vertically flipped vs. the Zynbleton screen |
| `DRUM_BASE_NOTE` | `36` | First GM drum note of the 4x4 drum quadrants |
| `DRUM_LAYOUT` | `"mirror"` | `"mirror"`: all quadrants play notes 36-51; `"expand"`: each quadrant plays its own 16-note block (36-51 / 52-67 / 68-83 / 84-99) |
| `DRUM_ZONE_ROWS` / `DRUM_ZONE_COLS` | `4` / `4` | Quadrant edges (rows/cols per quadrant) |
| `COL_DRUM_PAD` | `45` | Drum pad colour (palette velocity) of the lower-left quadrant: 45 = blue |
| `COL_DRUM_PAD_LR` / `COL_DRUM_PAD_UL` / `COL_DRUM_PAD_UR` | `72` / `33` / `13` | Quadrant colours: lower-right red, upper-left lime green, upper-right yellow |
| `GROUP_COLOURS_FALLBACK` | Zynbleton palette | Safety net if the live colour config lookup fails |

## Troubleshooting

- **Driver does not load**: check the exact MIDI port names with `amidi -l` (or in webconf, **MIDI**) and add them to `dev_ids`. On ZynthianOS Vangelis the two APC ports are named `APC mini mk2 Control` and `APC mini mk2 Notes`.
- **Pads vertically flipped**: set `PAD_ROWS_INVERTED = True`.
- **Drum/note modes dead**: the log must show two `driver bound to` lines. The APC mini mk2 sends play-mode notes on its second USB port; if that port is not bound, nothing reaches the driver.
- **Mode switching misbehaves**: the driver writes a diagnostic log to `/tmp/apc_mini_mk2_driver.log` (mode requests, mode changes, device mode announcements, re-asserts). Delete the file, reproduce the problem once, then read it via SSH: `cat /tmp/apc_mini_mk2_driver.log`. Deviating device announcements are re-asserted at most 5 times per user request; after that they are ignored, so a misbehaving device cannot lock up the controller.
- **Notes sound but are not recorded into patterns**: requires zyncoder with `ZMOP_STEP` support (V5.x). The driver feeds the step-sequencer record input automatically.
- **Stuck notes**: switching the active chain while holding pads can leave a note hanging (the note-off goes to the new chain). Just press the pad again after switching.

## Credits & License

- Written by **Anzound**, based on the official Vangelis reference driver `zynthian_ctrldev_akai_apc_40_mk2` by Brian Walton / Fernando Moyano.
- Driver development assisted by [Mistral Vibe](https://chat.mistral.ai) AI.
- Protocol details cross-checked against the [official Akai APC mini mk2 user guide (v1.7)](https://cdn.inmusicbrands.com/akai/apc-mini-mkii/APC%20mini%20mk2%20-%20User%20Guide%20-%20v1.7.pdf) and the community [Mugen MIDI/SysEx protocol documentation](https://mugenlighting.com/studio/developer/touchosc/touchosc-layout-for-akai-apc-mini-mk2/protocol-docs/).
- Licensed under the GNU General Public License v2 or later, like the Zynthian project.

Discussion and feedback: [Zynthian Forum thread on refactoring MIDI controller device drivers for Vangelis](https://discourse.zynthian.org/t/seeking-help-refactoring-midi-controller-device-drivers-for-vangelis/13218)
