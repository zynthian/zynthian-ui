---
name: zynthian-operator
description: Operate a zynthian UI (real device, virtual zynthian container or local desktop UI) by sending CUIAs over its websocket and reading the screen state as text. Use when you need to navigate the zynthian UI, check what a view shows, or reproduce/test a UI behaviour, instead of taking screenshots.
---

# Zynthian operator

Drive the zynthian UI with `scripts/zynctl.py` (in this skill's directory). It sends CUIAs over the UI websocket
and reads the `screen_state` feedback, so every step returns the resulting view as text.
This is much cheaper and more reliable than screenshots: use screenshots only for views that report no list.

```
python3 .claude/skills/zynthian-operator/scripts/zynctl.py [--host HOST] [--full] STEP ...   # from zynthian-ui/
```

Steps run in order on one connection; each one prints what changed, and the full state is printed at the end:

| Step | Meaning |
|---|---|
| `state` | Print the current view (default when no steps are given) |
| `CUIA[:a,b]` | Send a CUIA: `ARROW_DOWN`, `SELECT:4`, `ZYNSWITCH:3,S`, `SCREEN_ADMIN` |
| `pick:LABEL` | Highlight the list item LABEL (exact, or unique case-insensitive substring). No action is performed |
| `open:LABEL` | `pick:LABEL` + `SELECT_ACTION`: performs the item's action |
| `wait:MS` | Wait and collect changes (slow actions: loading presets, engines) |
| `type:TEXT` | On-screen keyboard: replace the text being edited (`KEYBOARD_TEXT`). Commas are fine |
| `enter[:TEXT]` | On-screen keyboard: type TEXT (default: keep the current text) and press Enter: performs the action |
| `chains` | Print the chain list: id, mixer index, name, type, MIDI channel, zmop, mixer strip |
| `pattern` | Print the pattern shown in the pattern editor as JSON (to edit it and send it back) |
| `setpattern:N,JSON` / `setpattern:N,@FILE` | Replace pattern N (`SET_PATTERN_JSON`). Changes the setup! |
| `dpm[:S]` | Watch the audio levels of every chain for S seconds (default 1) |
| `dpm_global[:S]` | Watch the main bus levels only |
| `noteon:N[,VEL]` / `noteoff:N` | Play a MIDI note on the active chain (makes sound!) |
| `cuias[:cat,...]` | Print CUIAs from the zynthian-ui code, by category (no connection needed) |

Batch several steps in one call: `zynctl.py CHAIN_OPTIONS "pick:Add Audio-FX processor"`.
Lists longer than 30 items show a window around the selection; add `--full` for the whole list.

## Hosts

| Host | What | `--host` |
|---|---|---|
| Real device | The user's instrument | `zynthian.lan` (default, or `ZYNTHIAN_HOST`) |
| Virtual zynthian | LXC test container | `zynthian-pc.local` |
| Local desktop UI | Started from `~/Zynthian/zynthian-ui` | `localhost --port 8370` |

The UI websocket (port 8370) only listens on the device's localhost. By default zynctl connects through
webconf's bridge, `ws://HOST/zynws`. If the root password isn't the default one, pass `--password`
(or `ZYNTHIAN_PASSWORD`); a 403 error means it's missing or wrong. For TLS use `--url wss://HOST/zynws`
with `--ca FILE` (the zynthian CA, from `https://HOST/cert/zynthian-ca.crt`) or `--insecure`.
`--port 8370` connects straight to the UI websocket: local desktop UI, on the device itself, through an
SSH tunnel (`ssh -N -L 8370:localhost:8370 root@HOST`, then `--host localhost --port 8370`), or a UI
older than the localhost-only change.

The UI must run code with the `screen_state` websocket feedback (zynthian-ui commit 40f5a4a1 or later).

## Screen state

`state` prints the view name, the title (breadcrumb) and its lists, with the selection marked `>`:

```
screen: chain_options | title: 1#Noize Mak3r/Chain Options
  zyngui_selector: 9 items, selected 1
   [0] > PROCESSORS
  >[1] Add MIDI-FX processor
```

- Items starting with `> ` are section headers: they can't be selected.
- Composite views nest their parts: `zyngui_chain_control` has `chain_blocks` (left column, only while shown)
  and `zyngui_selector` (right). `zyngui_engine` has `categories` (left) and its engine list.
- Confirmation dialogs report `zyngui_confirm` (`text`). The on-screen keyboard reports `zyngui_keyboard`
  (see "How views behave"), printed as
  `zyngui_keyboard: text "Bass" (max 32) | selected key Enter | qwerty, shift off, alt off` ("(max N)" only
  when the text has a length limit).
  UIs without it (older than the `KEYBOARD_TEXT` CUIA) only report `screen: keyboard`.
  Other fullscreen modals (info, loading) only report the screen name for now.
- Grid menus report `zyngui_selector_grid` (button titles as items, plus `columns`).
- Pattern editors report `zyngui_pated_notes` / `zyngui_pated_cc`: see "Pattern editor" below.
- Views without a list (mixer, chain_manager, launcher, arranger, widgets, controller pages) only report the screen and
  the title: take a screenshot if you need to see them.

## Audio levels (DPM)

`dpm` and `dpm_global` read the `dpm_state` / `dpm_global` websocket feedback (zynthian-ui db2c8863 or later)
and print dBFS per chain: current A/B (left/right) and the max peak hold during the window:

```
zynctl.py noteon:60,80 dpm:1 noteoff:60
dpm_state over 1.0s, dBFS (A/B now | A/B peak hold max):
      main:  -7.9  -6.5 |  -2.9  -2.2
   chain 1:  -8.6  -7.2 |  -3.6  -2.9
```

- `-inf` is silence (-72dBFS or less). 0.0 is full scale: peaks at 0 mean clipping.
- Rows are chain **ids** (main bus = 0). Not the number before "#" in titles like "1#<chain name>": that's
  the MIDI channel (chains without MIDI, like mixbuses, have no "N#"). Use `chains` to map ids to names,
  MIDI channels and mixer positions.
- To set levels use the `MIXER` CUIA (category `mixer`, `zynctl.py cuias:mixer`): its `chain_index` is the
  strip position in the mixer (display order, -1 for the main bus), **not** the chain id: take it from the
  `index` column of `chains`. Check the result with `dpm` afterwards.
- Peak hold lasts ~2 s, so a `dpm` right after a sound still shows its peak.
- Measuring needs sound: play notes with `noteon`/`noteoff` (active chain), or ask the user to play.
  Always send the `noteoff`.

## Pattern editor

`SCREEN_PATTERN_EDITOR` opens the pattern of the active MIDI chain (from the launcher: the selected pad).
The notes editor reports `zyngui_pated_notes`, the CC editor `zyngui_pated_cc` (zynthian-ui code with
`getPatternState` in zynseq or later). `state` prints the pattern decoded, one line per event:

```
  zyngui_pated_notes:
    pattern: 2 events, beats 4, steps 16, scale 0, tonic 0, swing 0.0, ...
      step 0 dur 2: C4(60) vel 100 (stutter 8, chance 75%)
      step 4 dur 1: <pad name>(36) vel 110
      step 8 dur 1: CC74 10->90
    cursor: step 3, row 1, note 62
    pattern_index: 7
    phrase: 0
    sequence: 2
    midi_chan: 2
    edit_mode: 0
    chord_mode: 0          (CC editor: cc_num instead)
    keymap: <map name> | 36 <pad name>, 37 <pad name>, ...
```

- `pattern` is the content as stored by zynseq, live (edits, MIDI recording). The format, including the
  15-value event arrays, is `zynlibs/zynseq/pattern.schema.json`. Steps are pattern steps; `dur` and
  offsets are in steps too. Note events are `0x90` (value1 = note, value2 = velocity), CC events `0xB0`
  (value1 = CC number, value2 start/end = values).
- `cursor` is the selected cell: `row` is a keymap row in the notes editor (`note` is its MIDI note), the
  CC value in the CC editor.
- `keymap` (notes editor) is the map of the editor rows: `name` is the scale ("Chromatic", "Major", ...) or
  the custom map of the chain's instrument (drum kits, sample sets: from the engine or a `.midnam` file),
  and `keys` lists `[note, name]` for custom maps (null for scales). Use it to pick the notes of a drum kit
  instead of guessing or reading the instrument files; note events then show the key name.
- To write a pattern: `pattern` → edit the JSON → `setpattern:N,@file.json`. If N is the pattern shown,
  the editor reloads it and its state updates. Writing replaces the whole pattern and clears its undo
  history: only on the user's request.

## Navigation CUIAs

Generated from the zynthian-ui docstrings (`zynctl.py cuias:navigation`; add `screens` for direct view jumps,
or no filter for all the categories: transport, tempo, mixer, zs3, midi, tts, display, system, hardware):

```
ZYNPOT(index, delta): Turn an encoder. Encoder 3 is the select encoder: on list views it moves the selection. The other encoders change the controllers shown on the current view.
ZYNPOT_ABS(index, value): Set the controller of an encoder to an absolute value (0.0-1.0), if the current view supports it.
ZYNSWITCH(index, action=S|B|L|P|R): Push a switch. 0 -> Menu/Layer, 1 -> Back, 2 -> Snapshot, 3 -> Select. S/B/L = short/bold/long, P/R = press/release. Prefer the specific CUIAs.
ARROW_UP(), ARROW_DOWN(), ARROW_RIGHT(), ARROW_LEFT(): Push the arrow buttons.
BACK(): Push the BACK button.
SELECT_ACTION(t?=S|B|L|P): Push the SEL button: performs the action of the selected item, same as ZYNSWITCH 3. Use SELECT to highlight an item before.
BOLD_SELECT_ACTION(): Bold-push the SEL button: normally shows contextual options.
SELECT(index): Highlight a list item without performing its action. Indexes are the positions in the state's items.
MENU(): Show contextual menu.
Z2_ZYNPOT_TOUCH(index): Touch an encoder (Z2). While MIDI learning, it selects the controller to learn.
V5_ZYNPOT_SWITCH(index, action=S|B|L): Push an encoder's switch (V5).
KEYBOARD_TEXT(text, enter?): Type text in the on-screen keyboard, replacing the text being edited. enter=1 accepts it (performs the action).
```

Useful direct jumps (category `screens`): `SCREEN_MIXER`, `SCREEN_ADMIN`, `SCREEN_CHAIN_MANAGER`, `SCREEN_SNAPSHOT`,
`SCREEN_ZS3`, `MAIN_MENU`, `CHAIN_CONTROL`, `CHAIN_OPTIONS`, `BANK_PRESET`, `ADD_CHAIN`.

## How views behave

Fill this in as you learn it (keep it short).

- **mixer** (home view): ARROW_UP/DOWN change the volume of the selected strip (the title shows it as a
  toast, e.g. "Volume: -0.32dB (MDA ePiano)"). Don't use arrows here unless that's the goal.
- **chain_control**: right side is the embedded view (control pages, chain options, MIDI/audio config).
  ARROW_UP/DOWN move its list. `MENU` shows the chain blocks on the left; then ARROW_LEFT/RIGHT move through
  the blocks and open each one on the right. `BACK` hides the blocks. Without blocks, LEFT/RIGHT switch chain.
  `SELECT` isn't supported here: `pick:` moves with the arrows instead (selecting a control page is harmless).
- **engine** (processor type list, opened from "Add ... processor"): ARROW_UP/DOWN move the engine list,
  ARROW_LEFT/RIGHT change the category. `BACK` leaves without adding anything.
- **Grid menus** (`main_menu`, `add_chain`, reported as `zyngui_selector_grid` with `columns`): buttons in
  rows of `columns`; ARROW_LEFT/RIGHT move by one, ARROW_UP/DOWN by a row. `pick:` works (SELECT is supported).
  Empty cells are reported as "" so indexes match the buttons.
- **Confirmation dialog** (`confirm`, reported as `zyngui_confirm` with the question `text`): `SELECT_ACTION`
  answers Yes (performs the action), `BACK` answers No. Read the text before answering; Yes needs the user's OK
  whenever the action changes the setup.
- **Launcher** (`launcher`, it's the mixer in launcher mode): reports no state yet, so take a screenshot
  (`DISPLAY=:0 scrot` on the device). It's a grid of pads: one column per MIDI chain, one row per phrase
  (phrase list on the right). The cursor is a framed cell; ARROW_* move it one cell per push, and it keeps
  its position across views. `SCREEN_ZYNPAD` always shows the launcher; `SCREEN_LAUNCHER`, from the mixer in
  launcher mode, opens the pattern editor instead. From the launcher, `SCREEN_PATTERN_EDITOR` opens the
  pattern of the pad under the cursor; its title names the pad and the chain. Chains, pad names and
  layout depend on the current setup: read them from the screenshot (and `chains`) every time.
- **Pattern editors** (`pattern_editor`, `pated_cc`): editing by CUIAs not explored yet. Note what ARROW_*, SELECT_ACTION
  and the encoders do here as you learn it.
- **On-screen keyboard** (`keyboard`, reported as `zyngui_keyboard`: `text` being edited, `max_len`, highlighted
  key `selected`, `mode` qwerty/numpad, `shift` off/once/lock, `alt`): opened by renaming or saving (chain,
  preset, snapshot, ZS3...). It starts with the current name, or empty when there's none. Type with
  `type:TEXT`, accept with `enter` (or `enter:TEXT` in one step); `BACK` cancels. Key by key also works: ARROW_*
  move the highlighted key, `SELECT_ACTION` presses it, `SELECT_ACTION:B` on Del clears the text.
  Accepting changes the setup: only on the user's request.
- **Chain actions** (`chain_options`: Rename, Move, Remove, Export as snapshot, add processors, ...):
  `CHAIN_OPTIONS` opens them **for the active chain** (`>` in `chains`). To act on another chain, make it
  active first with `CHAIN_CONTROL:N`, N = its `index` in `chains` + 1 (0 = main); don't move through the
  mixer with arrows or encoders, they can change levels (showing chain_control changes nothing). Changing
  the active chain also changes where played notes go: restore it when you're done. Example: rename the
  chain at index 1 while the active one is at index 0 (renaming ends on `chain_manager`):
  `CHAIN_CONTROL:2 CHAIN_OPTIONS "open:Rename chain" "enter:New name" chains CHAIN_CONTROL:1 SCREEN_MIXER`.
- **Lists in general**: `SELECT_ACTION` performs the item; `BOLD_SELECT_ACTION` opens its options.

## Rules

- The real device is the user's instrument. Navigating and highlighting is fine; anything that changes the
  setup (adding/removing chains or processors, loading/saving snapshots or ZS3, presets, MIDI learn, mixer
  levels, writing patterns, power/reboot/restart) needs the user's explicit request. Follow each CUIA's "AI Guidance".
- Prefer `pick:` before `SELECT_ACTION`, and check the printed selection before performing an action.
  `open:` refuses to act when the label is ambiguous or not found.
- Notes make sound on the user's speakers: only play them when the user asked for a level check or agreed.
  Level changes (MIXER) change the setup: only on the user's request.
- Leave the UI where you found it (usually the mixer): end with `BACK`s or `SCREEN_MIXER`.
- Never run the test suite on the device (it once overwrote /zynthian/config).
- Undocumented CUIAs are not in the list on purpose: stubs or broken ones.

## Extending

- CUIA list: it comes from the `cuia_*` docstrings in `zyngui/zynthian_gui.py` (`Category:` tag, `AI Context:`,
  `Params:`, positional, in order), parsed by `zynagent/zynagent_tools.py`. Document CUIAs there as you learn them.
- View state: views implement `state_key` / `get_state(what)` and send the `SS_GUI_VIEW_*` zynsignals
  (see `zynthian_gui_selector.py`; `zynthian_gui_pated_base.py` for a view without a list). Views without
  it only report screen and title.
