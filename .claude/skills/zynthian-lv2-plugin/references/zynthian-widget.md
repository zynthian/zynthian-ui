# Zynthian widgets for LV2 plugins

A zynthian widget is a Python/Tk module shown in the control view of a processor (`chain_control` → control
pages), next to the 4 controller knobs. For LV2 plugins it's declared in the LV2 data as a UI of class
`zyngui:widget`, so zynthian finds it through lilv like any other plugin UI.

## Data flow

| Direction | Mechanism | Rate |
|---|---|---|
| Plugin → widget | **LV2 output control ports** ("monitors"): jalv's `monitors` command prints them, the engine parses them into `processor.engine.lv2_monitors_dict` (symbol → float) | Requested on every `update()` (~32 ms) while the widget is shown; the reply is asynchronous, so `self.monitors` holds the values of the previous request |
| Widget → plugin | Input controls: `zctrl = self.processor.controllers_dict["symbol"]`, then `zctrl.set_value(v, True)`, `zctrl.nudge(±n)`, `zctrl.toggle()` | Immediate |
| Plugin params → widget | `self.processor.controllers_dict["symbol"].value` (current value of an input control) | Read when needed |
| Bypass | `self.processor.is_bypassed()`, `set_bypass(b)`, `toggle_bypass()` (works for the native `lv2_enabled` port and for zynthian's JACK-routing bypass alike: don't use the port value directly, it's inverted) | Immediate |

Consequences for the spec:
- Only floats. Arrays need one output port each (spectr30 uses 30). Keep it small (≤ ~64): every port is parsed
  every tick. Longer arrays: see "Arrays longer than ~64 values" (advanced, unverified).
- No atom/string/event data reaches the widget. Peaks between polls are lost unless the plugin holds them
  (peak-hold / decay in the DSP, reset when read is not possible: use a time-based decay).
- Only **input** control ports become zynthian controllers (pages of 4, grouped by `pg:group`, ordered by
  `lv2:displayPriority`, hidden with `pprop:notOnGUI`). Output ports never appear as controllers.

## Widget module

File `zynthian_widget_<name>.py`, defining class `zynthian_widget_<name>` (same name as the file stem; the loader
requires it) derived from `zyngui.zynthian_widget_base.zynthian_widget_base` (a `tkinter.Frame`):

```python
import tkinter
from zyngui import zynthian_gui_config
from zyngui import zynthian_widget_base

class zynthian_widget_mything(zynthian_widget_base.zynthian_widget_base):
    def __init__(self, parent):
        super().__init__(parent)          # sets self.processor = None, self.monitors = None, self.width/height
        self.widget_canvas = tkinter.Canvas(self, highlightthickness=0, relief='flat',
                                            bg=zynthian_gui_config.color_bg)
        self.widget_canvas.grid(sticky='news')
        # create all canvas items here, once

    def on_size(self, event):             # layout: called on resize; base returns False if size unchanged
        if not super().on_size(event):
            return
        # recompute coords of the items for self.width x self.height

    def refresh_gui(self):                # called ~every 32 ms while shown, after self.monitors was refreshed
        value = self.monitors.get("level")
        # update coords/itemconfigure ONLY if the value changed
```

Lifecycle and hooks (base class and `zyngui/zynthian_gui_control.py`):

| Hook | When | Notes |
|---|---|---|
| `__init__(parent)` | First time the widget is shown | `parent` is the control screen (`self.zyngui_control`) |
| `set_processor(processor)` | Each time it's shown for a processor | Override to read processor info; call `super()` |
| `on_size(event)` | Resize | Layout only |
| `update()` → `get_monitors()` → `refresh_gui()` | Every ~32 ms in control mode, while shown | Don't override `update()` |
| `show()` / `hide()` | Shown/hidden | `self.shown` |
| `zynpot_cb(i, dval)` | Knob turned | Return True to consume it (otherwise the knob moves its controller) |
| `switch(i, t)` | Switch pushed (`t`: S/B/L) | Return True to consume |
| `cuia_<name>(params)` | Any CUIA while the widget is current | Return True to consume. UP/DOWN: see "UP/DOWN navigation" below |
| `short_bold_cuias` | Class attribute or property (tuple) | `("arrow_up", "arrow_down")`: UP/DOWN arrive on release as short/bold pushes |
| `update_wsleds(leds)` | V5 LED refresh | Optional |
| `hide_on_select_mode()` | Select mode | Return False to keep it visible while browsing pages |

**Height**: by default the widget uses the full control area (`self.rows = layout['rows']`, 4 on V5/Z2, 2 on V4)
and hides the list of pages. A **half-height** widget sets `self.rows = max(1, self.rows // 2)` in `__init__` after
`super().__init__()`: the list of pages stays visible above it (like `zynthian_widget_drawbar.py`). Good for simple
widgets (a few meters, a value, a small graph); suggest it and ask the user when unsure.

**Built-in widgets take over designated pages**: when a page has a control designated `param:attack/decay/sustain/
release/delay/hold/fade` (envelope), `param:cutoffFrequency/resonance` (filter) or `param:drawbar`, zynthian shows its
built-in widget for that page instead of the plugin's widget (`zynthian_gui_control.get_screen_type`). Design pages
with that in mind: e.g. ADSR in its own group of 4 gets an envelope graph; the plugin widget shows on the other pages.

Module-level `MULTI_INSTANCE = True` creates one widget instance per processor (otherwise one shared instance,
re-targeted with `set_processor()`).

Look & feel: use `zynthian_gui_config` colours (`color_bg`, `color_panel_bg`, `color_panel_tx`, `color_on`,
`color_off`, `color_hl`, `color_tx`, `color_tx_off`, `color_warn`, `color_error`, ...), `font_family` and font sizes
derived from the widget height. Existing widgets to learn from: `zynthian-ui/lv2/*-zyngui.lv2/*.py` (spectr30 =
bars from many outputs, tunaone = text + indicator, nam/aidax = file info) and `zynthian-ui/zyngui/zynthian_widget_*.py`
(organelle = knob/switch handling, sooperlooper = controls from the widget).

Performance (it runs on a Raspberry Pi, at ~30 fps, in the UI thread):
- Create canvas items once; in `refresh_gui()` only `coords()` / `itemconfigure()`, and only when the value changed.
- No `delete()`/`create_*()` per tick, no images regenerated per tick, no threads, no file I/O.
- Avoid work when nothing changed (compare with the last drawn value).

## Fullscreen (required)

Every widget **must work fullscreen**. The processor options have a "Fullscreen widget" checkbox, shown under
"Custom GUI widget" and saved as a global preference of the plugin (`custom_gui_fullscreen` in
`$ZYNTHIAN_CONFIG_DIR/engine_prefs.json`). When it is on, the control view hides the controllers sidebar while
the widget is shown (the right column on Z2/V5, both side columns on V4) and the widget gets the whole screen width;
the sidebar comes back when the widget is hidden (select mode, another processor, widget off).

- Nothing to implement: the widget is just resized, so lay out from `self.width`/`self.height` in `on_size` and don't
  assume the narrow size (Z2: 590 → 800 px, V4: 434 → 800 px at 800×480). Don't use `self.wide`/`self.rows` to
  choose a layout.
- The widget must show everything it needs without the sidebar: the encoders and switches still work (they act on the
  current page's four controllers), but their values are no longer drawn by the sidebar, so the widget should show
  them (the control values are already visible in a good widget).
- `widget_check.py` runs every size also in fullscreen (`z2-…-full`, `v4-…-full`): look at those sizes too
  (`zyn_device.sh shot` with the option on).

## Touch ergonomics (soft guidance)

Guidelines, not rules: follow them unless the plugin has a good reason not to, and tell the user when you don't.
Sizes are for the 800×480 display; scale them with `zynthian_gui_config.display_height` (×0.66 on 480×320 V4).

- **Targets ≥ 34–44 px** in both directions (a finger is ~9 mm; the V5 screen is 7"), with **6–8 px gaps** between
  neighbouring targets. A target can be larger than what's drawn: bind the gesture to an invisible rectangle around
  a small mark. Headers/tab bars: `max(36, min(46, int(height * 0.11)))`.
- **Drag, don't tap-to-step**, for continuous values; keep tracking the finger after it leaves the item (bind the
  press on the item, motion/release on the canvas). Map the drag to the control's range (`zctrl.value_min/max`),
  never past it.
- **Double-tap resets to the default** (`zctrl.set_value(zctrl.value_default)`, ~0.35 s between taps, same item).
  Don't make it the only way to do anything: it's not discoverable. Mention it in the help page.
- **At most 2 levels of navigation** (e.g. tabs → items); up to ~6 tabs. No modal dialogs, no hidden long-press
  menus for basic actions (long-press in zynthian means "options").
- **Physical units** on screen: Hz/kHz, ms/s, dB, semitones, %, BPM, not raw 0–1 values. Use the control's own
  label when it has one (`zctrl.get_value2label()`); round to what the ear can tell (1 Hz below 100 Hz, 3 significant
  digits above; 0.1 dB).
- **Readable at arm's length**: text ≥ ~11 px high on 800×480, high contrast (zynthian colours), nothing important
  in colour alone (a meter in the warning zone also changes shape or shows the value).
- **Long labels wrap in two lines, they don't shrink the font.** Sizing the font so the longest label fits on one line
  makes the whole panel tiny when one name is long ("Reverb Early Reflections"). Fit each label in one line, else in
  two lines split at a space (most even split), and take the biggest font in which all of them fit: two lines only
  when the row is tall enough for them, and the shrinking font only as the last resort. See `wrap_label()` /
  `fit_labels()` in `zyngui/zynthian_widget_pianoteq.py`. Check the smallest layouts (V4 480×320 and 320×240) too.
- **The knobs are the precise input**: touch is for choosing and coarse moves; anything that needs fine control
  must also be reachable from the knobs (next section).
- Half-height widgets (see Height) leave the page list visible: often enough for simple widgets.

## UP/DOWN navigation: short = subsection, bold = section (the default, required)

A widget with more than one section (tabs, pages, views) navigates them with the **UP/DOWN** keys the zynthian way:

| Push | Moves between | Example |
|---|---|---|
| **short** | **subsections**: the next/previous item, carrying on into the adjacent section at its ends | the next panel/group of the page, the next control page of the tab |
| **bold** | **sections**: the next/previous section | the next/previous tab or page |

A widget with a single section needs nothing. With two levels, short is the finer one and bold the coarser. LEFT/RIGHT
are not used: zynthian keeps them for chain navigation. The **long** push is reserved: while a widget takes short/bold
pushes, UP/DOWN long move to the previous/next **processor of the chain** (stopping at the ends), handled by the
control view before the widget, which only ever gets `"S"` and `"B"`. Don't use it for anything else.

**The short push must carry on across sections.** After the **last** subsection of a section, a short DOWN goes to the
**first** subsection of the **next** section; before the **first** one, a short UP goes to the **last** subsection of the
**previous** section. So short pushes alone walk through the whole widget, in the order it is drawn, like the default
page navigation does (it is the same as stepping through the control pages). **Don't rotate inside the current
section** (the last subsection must not jump back to the first one). At the very first/last subsection of the widget
a short push does nothing (no wrap): this is what `zynthian_widget_pianoteq.py` and the KR-106 widget do. The bold
push is the shortcut: it jumps to the first subsection of the adjacent section.

**Don't build this from the default push action.** The arrows are wired as *push* actions: they fire when the button
is pressed, before it's known whether the push will be short or bold, and they auto-repeat while held. A widget that
needs both must take the push action over, which means waiting for the release and giving up auto-repeat. zynthian
does it for you when the widget lists the CUIAs in `short_bold_cuias`:

```python
class zynthian_widget_foo(zynthian_widget_base.zynthian_widget_base):

    # UP/DOWN reach the widget on release, as cuia_arrow_up(["S"]) / (["B"]): no push action, no auto-repeat
    short_bold_cuias = ("arrow_up", "arrow_down")

    def arrow(self, step, params):
        if params and str(params[0]).upper() == "B":
            return self.move_section(step)      # bold: first subsection of the adjacent section
        # short (or None: a keyboard arrow, which has no bold): next/previous subsection, carrying on into the
        # adjacent section after the last/before the first one, and stopping at the ends of the widget
        subs = self.subsections(self.section)
        pos = self.subsection + step
        if 0 <= pos < len(subs):
            return self.select_subsection(pos)
        if 0 <= self.section + step < len(self.sections):
            self.move_section(step)
            if step < 0:                        # going up: the last subsection of the previous section
                self.select_subsection(len(self.subsections(self.section)) - 1)
        return True

    def cuia_arrow_up(self, params=None):
        return self.arrow(-1, params)

    def cuia_arrow_down(self, params=None):
        return self.arrow(1, params)
```

- Keep the CUIA names in lower case. Return True when the push was used, **False to let zynthian do its default**
  (the next/previous control page). A widget that has no subsections just returns False for the short push: the
  default moves one control page and the widget follows (see the next section).
- **Keep the control view's page in sync**: a move that changes the page the knobs drive calls `show_page()` (next
  section). Moving to a new section selects its **first** subsection.
- **At the ends of the widget** the short push stops (no wrap). The bold push may wrap (the KR-106 widget does) or
  stop (Pianoteq does): say which in the help page.
- If the widget sometimes shows something else (native controller pages, a dialog, MIDI learn), make
  `short_bold_cuias` a property that returns `()` then, so the default push and auto-repeat come back:

  ```python
  @property
  def short_bold_cuias(self):
      return ("arrow_up", "arrow_down") if self.custom_panel_visible() else ()
  ```
- **Don't emulate it**: no double tap, no timers, no "second press within N ms", no hold detection, no rolling back
  a provisional move. A widget that needs one of these is missing `short_bold_cuias`.
- The touch targets (tabs, panels) do the same moves, so the three inputs agree: tap a tab = bold to that section,
  tap a panel = short to that subsection.
- Mention it in the help page: "UP/DOWN: short = next group (carries on into the next page), bold = next page".

Examples: `zynthian_widget_pianoteq.py` (tabs = sections, control pages = subsections), the KR-106 widget (pages =
sections, encoder groups = subsections).
Test: `widget_check.py` calls the handlers with `None`, `["S"]` and `["B"]` and fails when a widget handles the
arrows without `short_bold_cuias`. On the device, UP/DOWN need the wiring to have the arrows as push actions (V5)
or short/bold actions (Z2); `zynctl.py ZYNSWITCH:<n>,P wait:450 ZYNSWITCH:<n>,R` is a bold push (the arrows are
switches 17 (UP) and 21 (DOWN) on V5: `CUSTOM_SWITCH_<k>` is switch `k+3`).

## Encoders and widget in sync, both ways

The user mixes touch and the 4 knobs freely, so the widget must never disagree with the knobs. The pattern (used by
`zyngui/zynthian_widget_aeolus.py`):

- **Widget tabs/sections = control pages.** Design the plugin's `pg:group`s so each tab of the widget is one page of
  4 controls (what the knobs drive). Then there is one source of truth: the page selected in the control view.
- **Knobs → widget**: draw from the zctrl values (`zctrl.value`) in `refresh_gui()`, comparing with the last drawn
  value: a knob turn shows on the next tick, no hooks needed. Mark the controls of the current page
  (`self.processor.current_screen_index` = the page the knobs drive) so the user sees which ones the knobs move.
- **Select knob / page navigation → widget tab**: the standard page navigation changes `current_screen_index`: the
  arrows in control mode, or select mode (push the select knob, turn it to browse the pages, push again). The widget
  follows it in `refresh_gui()` (compare with the last drawn index). Widgets aren't refreshed in select mode
  (`zynthian_gui_control.plot_zctrls` updates them only in control mode): keep the default `hide_on_select_mode()`
  (the page list shows instead) and the widget shows the new tab when control mode comes back.
- **Widget tab tap → knobs**: select that page in the control view, so the knobs rebind to its 4 controls:

  ```python
  def show_page(self, screen_index):           # page of self.processor, in get_ctrl_screens() order
      ctrl = self.zyngui_control
      for i, data in enumerate(ctrl.list_data):  # (group, i, title, processor, screen_index) for processor pages
          if len(data) >= 5 and data[1] is not None and data[1] >= 0 \
                  and data[3] is self.processor and data[4] == screen_index:
              ctrl.select(i)                     # rebinds the knobs, updates current_screen_index and the title
              return
  ```

  Tested on the device (2026-12-17): `zynthian_widget_aeolus.py` uses it, tapping a row number selects that row's
  page. Check yours the first time (`state` with the zynthian-operator skill shows the selected page).
- **Widget drag → knobs**: `zctrl.set_value(v, True)`; the control view redraws the knob indicator of that zctrl
  by itself (`plot_zctrls` redraws dirty zctrls). Don't keep a private copy of the value in the widget.
- Several processors (chains) sharing a widget, like aeolus' divisions: a tab per processor, tapping it calls
  `self.zyngui.chain_control(proc.chain_id, proc)`. Use `MULTI_INSTANCE = True` whenever the widget keeps
  per-processor state (layout, last drawn values, selected tab): one shared instance re-targeted by `set_processor()`
  mixes them up.
- Consume `zynpot_cb()` only for what has no controller (e.g. scrolling a list in the widget): a consumed knob doesn't
  move its controller, so the knob and the page labels disagree.
- Test it with `widget_check.py --fixture` (`checks(h)`: a tap on a tab must call `zyngui.chain_control`, `h.log`
  has the calls; for `show_page()`, give `h.view` a `list_data` and a recording `select()` in `setup(h)`) and on the
  device by turning knobs, changing pages and tapping.

## Arrays longer than ~64 values (advanced, unverified)

> **Unverified technique**: no zynthian widget uses it yet. Prototype it, measure the CPU on the device and tell the
> user before building a plugin on it. Prefer reducing the data in the DSP (fewer bands, decimated curves, peak
> per bin) when it's enough.

Monitors only carry floats, one per output port, and each port costs parsing every tick. For a long array (a
waveform, a 256-band spectrum, a step sequence), send it in pages:

- **Plugin**: `N` output ports `page_0 … page_{N-1}` (N ≤ ~32) plus an output `page_index` echoing the page they
  hold, and a hidden input port `page_request` (`lv2:integer`, range 0…pages−1, `pprop:notOnGUI`, so it gets no
  knob/page but is still a zctrl in `processor.controllers_dict`). In `run()`: copy page `page_request` of the array
  into the output ports and set `page_index = page_request`. Real-time safe: only copies.
- **Widget**: in `refresh_gui()`, when `self.monitors["page_index"]` equals the page requested, store the `N` values
  in its copy of the array and request the next page with
  `self.processor.controllers_dict["page_request"].set_value(next, False)`. Redraw only the changed part. A full
  array takes `pages × 2` ticks or more (the monitors reply is one tick late): ~0.5 s for 256 values in pages of 32.
- **State**: LV2 can't exclude a control input from the plugin state, and zynthian snapshots save every controller,
  hidden ones too: `page_request` will be saved and restored. Make every value harmless (it only selects what the
  outputs show, never changes the sound) and never derive anything else from it.
- Not for data that changes faster than a full cycle (it tears: pages from different moments); for that, reduce the
  array.

## Declaring the widget (zyngui:widget)

Vocabulary: `http://zynthian.org/ns/lv2/zyngui#` (ontology bundle `zynthian-ui/lv2/zyngui.lv2/`).

```turtle
@prefix ui:     <http://lv2plug.in/ns/extensions/ui#> .
@prefix zyngui: <http://zynthian.org/ns/lv2/zyngui#> .

<PLUGIN_URI> ui:ui <WIDGET_UI_URI> .

<WIDGET_UI_URI>
	a zyngui:widget ;
	ui:binary <zynthian_widget_NAME.py> ;
	zyngui:apiVersion 1 ;
	zyngui:help <zynthian_widget_NAME.html> .
```

- **Case A** (own plugin): the triples are appended to the plugin bundle's `manifest.ttl` by the project's
  `make zyngui` step (DPF regenerates `manifest.ttl` on every build). Widget UI URI: `<PLUGIN_URI>#zyngui`.
- **Case B** (existing plugin): a separate **extension bundle** `<name>.zyngui.lv2/` (`<name>` = the target plugin's name; older built-in ones are `<name>-zyngui.lv2`) with only this manifest, the
  `.py` and the help page. It must NOT declare `<PLUGIN_URI> a lv2:Plugin` (lilv ignores a second declaration),
  and the triples must be in `manifest.ttl` (always loaded). One bundle may declare widgets for several plugins.
  Widget UI URI: `http://zynthian.org/plugins/zyngui/user/<name>#<name>` (user) or
  `http://zynthian.org/plugins/zyngui/<name>#<name>` (built-in).
- Locations (all in `LV2_PATH`): built-in widgets `zynthian-ui/lv2/` (zynthian-ui commits), user widgets
  `/zynthian/zynthian-plugins/lv2-widgets/` (published as zynthian packages, category Widgets), plugins
  `/zynthian/zynthian-plugins/lv2/`.
- **Promoting a user widget to built-in** (it is then shipped with zynthian-ui): copy the bundle to
  `zynthian-ui/lv2/<symbol>.zyngui.lv2/` (manifest, module, help page), drop `/user/` from the widget UI URI
  (`http://zynthian.org/plugins/zyngui/<symbol>#<symbol>`), keep the module name unless it clashes with another
  widget of the same plugin, and remove the user copy from `lv2-widgets` (else it is listed twice).
  `tests/integration/test_builtin_widget_bundles.py` checks every bundle in `lv2/`.
- **Several widgets for the same plugin** are fine (LV2 allows any number of UIs per plugin). zynthian lists them
  sorted by highest supported `zyngui:apiVersion`, then user widgets (files outside zynthian-ui) before built-in ones,
  then by URI: the first one is the default. With the processor option "Custom GUI widget" enabled, the processor
  options list them (a `rdfs:label` on the widget UI is the name shown, else it is derived from the end of its URI)
  and the user checks one, exclusively. The flag and the choice are global preferences of the plugin, saved in
  `$ZYNTHIAN_CONFIG_DIR/engine_prefs.json` (`zyngine/zynthian_engine_prefs.py`), not in snapshots. Custom widgets are
  **off by default on V4 layouts and on displays smaller than 800×480** (`zynthian_gui_config.custom_widgets_by_default`):
  there the user enables them in the processor options. Give your
  widget a label: `<WIDGET_UI_URI> rdfs:label "native dexed" .`
- Several plugins sharing one widget: list several `ui:ui` triples to the same UI.

## Help page

`zyngui:help` points to an HTML file in the bundle. Write a plain fragment (`<h1>`, `<p>`, `<ul>`, `<h2>`...): the
help screen adds the zynthian-help stylesheet and the `help_ui` body class, so it looks like the other help pages.
Shown with the help action on the processor's control view. Keep it short: what the widget shows, what each page
of controls does, tips.

## Hot reload (no UI restart)

- New/removed bundles in an `LV2_PATH` folder are detected when the widget is shown, a jalv engine is created or the
  engine list opens.
- Files updated **inside** an existing bundle (manifest, help): `touch $ZYNTHIAN_CONFIG_DIR/lv2.stamp`
  (`zyn_device.sh` does it).
- An updated widget `.py` is re-imported the next time it's shown (file mtime/size), old instances destroyed.
- Plugin binary / ports changes: the running jalv keeps the old code: use "Reload <plugin>" in the processor
  options (keeps preset, parameters, MIDI learn), or remove/add the processor.

## Code references (zynthian-ui)

- `zyngui/zynthian_widget_base.py`, `zyngui/zynthian_gui_control.py` (`show_widget`, `load_widget_module`,
  `plot_zctrls`), `zyngine/zynthian_engine_jalv.py` (`get_custom_gui_fpath`, `refresh_custom_gui`,
  `get_monitors_dict`), `zyngine/zynthian_lv2.py` (`get_plugin_zyngui_widgets`, `check_lv2_changes`,
  `get_plugin_ports`), `zyngine/zynthian_engine.py` (`get_custom_gui_allow/fullscreen/widget`),
  `zyngine/zynthian_engine_prefs.py` (the saved preferences), `zyngui/zynthian_gui_processor_options.py`.
