# Building and testing on a zynthian

`$SKILL/scripts/zyn_device.sh` wraps the device side (host: `ZYNTHIAN_HOST`, default `zynthian.lan`, user root,
ssh key auth). Ask the user before the first build/install of a session.

| Command | Does |
|---|---|
| `plugins [filter]` | List installed LV2 plugins (URI, name) matching a filter |
| `ports <URI>` | Ports of a plugin as JSON (symbol, direction, type, range, properties, group, UIs) |
| `build <project_dir>` | rsync the project to `/zynthian/zynthian-sw/plugins/<symbol>` (keeps build dirs) and `make -j4` there |
| `validate <project_dir>` | `bundle_check.py` on the bundle built on the device, with the local package script (next section; all in a sandbox under `/tmp`, nothing installed) |
| `install <project_dir>` | Copy `bin/<symbol>.lv2` to `/zynthian/zynthian-plugins/lv2`, touch `lv2.stamp`. First install only: `regenerate_engines_db.sh` + enable the plugin in the engines DB |
| `widget <bundle_dir>` | Copy a widget extension bundle to `/zynthian/zynthian-plugins/lv2-widgets`, touch `lv2.stamp` |
| `check <URI>` | lilv view of the plugin: ports summary, UIs, zynthian widget resolution (which file wins) |
| `package <dir> [png]` | Fill `package/info.yml` size (plugin: bundle built on the device; widget: the bundle) and copy a screenshot as the package image |
| `shot [:0\|:1]` | Screenshot of the zynthian display (`:0`) or the VNC display (`:1`, native GUIs) → local PNG path (Read it) |
| `log [minutes]` | Errors/tracebacks and widget/jalv messages from the UI service log |

## Step tests

0. **Widget, headless**: `widget_check.py` (next section) after every widget change: must end with 0 failures.
1. **Build**: `build` must end without errors. Warnings in your code: fix them.
2. **TTL / ports**: `check <URI>`: port symbols, ranges, groups and outputs as in `SPEC.md`; UIs list shows the
   DPF X11UI and the `zyngui:widget`; widget resolution points to the bundle's `.py`.
   **Bundle**: `validate` (or `tools/bundle_check.py` locally/CI): 0 failures; again after adding presets or
   samples, or changing `package/`.
3. **Install**: `install`; the plugin appears in the engine list (category from the LV2 class), enabled.
4. **In the UI** (drive it with the zynthian-operator skill:
   `python3 ~/Zynthian/zynthian-ui/.claude/skills/zynthian-operator/scripts/zynctl.py ...`):
   - Adding the processor changes the user's setup: only on the user's request (or let them do it).
   - Control pages: names/order of pages and controls, ranges, enum labels (`state` shows the page list).
   - Widget: open its page, `shot` to see it; `log` for widget errors. Feed it signal if it shows levels (ask the
     user to play, or `noteon`/`noteoff` with their OK; use `dpm` to confirm audio flows).
   - Help: `HELP` CUIA on the control view, `shot`.
5. **Native GUI**: needs VNC enabled on the zynthian (webconf → Interface → VNC) and the processor (re)created
   while VNC runs; `shot :1` to see it. Or test it locally with `jalv.gtk3 <URI>` on the desktop (x86 build).
6. **After changes**:
   - widget `.py`: `widget`/`install` again (or just copy the file), then show the widget again: hot reload.
   - help/manifest only: same, `lv2.stamp` is touched by the script.
   - DSP or ports: `build` + `install`, then "Reload <plugin>" in the processor options. If ports changed
     (added/removed/renamed), presets and snapshots of that plugin may not match anymore: tell the user.

## Headless widget test (`widget_check.py`)

Run it after every widget change, before copying anything to the device: seconds, no X11, no zynthian.

```
python3 $SKILL/scripts/widget_check.py <bundle>/zynthian_widget_<symbol>.py [--spec spec.json | --ports ports.json] [-v]
```

It loads the widget with a fake `tkinter` (a Canvas that records every call and tracks the live items), the real
`zynthian_controller` and `zynthian_widget_base` from zynthian-ui, and a fake jalv processor whose controls and
monitors come from the project's `spec.json` (case A) or `ports.json` (case B). Both are found next to the widget
when the generators' layout is kept (`../spec.json`, `../ports.json`); a built-in widget needs `--ports <workspace>/ports.json`.

| Check | Catches |
|---|---|
| `widget.rows` never changes | the widget reusing `self.rows` (its height in list rows, set by the base class) for its own rows |
| update before the first resize, at 1×1 and tiny sizes | division by zero / negative sizes before the widget is mapped |
| idle refreshes make **zero** canvas calls and no `after()` | redrawing unchanged data every ~32 ms (CPU on the Pi), polling timers |
| live item count is the same each time a size comes back, and across value changes, pages and processor switches | items created on every resize/refresh and never deleted (leak, slower canvas) |
| monitor changes draw something (WARN if not) | monitors read but not refreshed, wrong symbols |
| press/drag/release/wheel on every bound item and a 5×5 grid; values stay in range | gesture handlers that raise, drag that sets out-of-range values |
| `zynpot_cb`/`switch`/`update_wsleds` (if defined) don't raise | broken knob/switch hooks |
| hidden (widget or control view): `update()` draws nothing | drawing while not shown |

Sizes: Z2/V5 (rows 4: 590×430, 470×350 with the keypad, 950×650 at 1280×720) and V4 (rows 2: 434×440, 258×288,
170×210), each layout with a fresh widget; `--sizes z2-800x480,v4-480x320` for a subset. `-v` prints item counts,
the controls changed by gestures and the full tracebacks.
Each layout also runs at the fullscreen sizes (`-full`: 800×430, 800×350, 1280×650 on Z2; 800×440, 480×288, 320×210
on V4), where the controllers sidebar is hidden and the widget gets the whole width.

**Fixtures**, for widgets that need more than a plain jalv processor (engine-specific attributes, several
processors sharing an engine, custom control pages): `--fixture fixture.py` with `setup(h)` (called for each layout
after the default processor is built; use `h.Fake(...)` for processors/engines, `h.zctrl_mod.zynthian_controller`
for controls, `proc.zctrl_screens` for pages, `h.processors` / `h.processor`) and optionally `checks(h)` (extra
assertions with `h.fail()` / `h.warn()`; `h.log` has the calls to `zyngui`, `zynsigman` and the engine, e.g. a tap
that must call `zyngui.chain_control`). A FAIL ending in "not in the fake processor/engine" means the widget uses an
attribute the fake lacks: add it in a fixture.

Worked example: `scripts/fixtures/pianoteq/` (the real engine page builder on recorded parameter lists, for the
Pianoteq widget; the run command is in its docstring). Copy it as the starting point for another engine widget.

Limits: Tk geometry is approximated (text width = 0.6 × size per character), so it doesn't judge layout or looks:
`shot` on the device does. PIL/`ImageTk`, OpenGL and real fonts aren't faked.

## Bundle validation (`bundle_check.py`)

`templates/tools/bundle_check.py`, copied to `tools/` of each plugin project (`new_plugin.py`). It runs in three places:
the CI workflow (after the build, both archs: fails the build), `zyn_device.sh validate <dir>` (the aarch64 bundle,
after `build`) and locally (`python3 tools/bundle_check.py bin/<symbol>.lv2 --package "package/<Package>.sh"`). Needs
`python3-lilv` (+ `liblilv-dev` where it isn't installed: the bindings load `liblilv-0.so`); the package test also needs zynthian-packages (`--packages-dir`, default `$ZYNTHIAN_DIR/zynthian-packages`
or `~/Zynthian/zynthian-packages`).

| Check | Catches |
|---|---|
| the bundle is copied to a path with spaces and checked there | unquoted paths, absolute paths baked in at build time |
| TTL parses without lilv errors; `lilv verify`; the binary exists | broken TTL, missing `.so` |
| every factory preset loads, has a label, its ports are input controls of the plugin, values in range | presets left behind after renaming/removing ports, out-of-range values |
| file references in the TTL (`atom:Path`, `<file.ext>`, `"file.ext"`) are relative, inside the bundle and exist | samples/IRs referenced by absolute or `../` paths, missing files |
| the build path doesn't appear in the bundle's text files | `/home/...` or CI paths in TTL/presets/help |
| `zyngui:widget`: declared by a plugin, module defines `class zynthian_widget_<stem>`, help page exists | widget the loader can't find |
| package (`lv2_plugin` type): `installed` → install → upgrade → uninstall in a sandbox (fake `wget` serves the built bundle, fake `zyngine_tool.py`, all `ZYNTHIAN_*` dirs in a temp dir) | wrong download URL/arch, plugin not enabled, upgrades keeping stale files, uninstall leaving files, scripts that write user dirs (presets, samples, home) |

Release archives aren't downloaded: the package test checks the URL and installs the bundle just built. Widget
bundles (`*.zyngui.lv2`) can be checked too (no package test: their scripts are the `widget` type).

## Checks without the UI

- `zyn_device.sh ports <URI>`: what the plugin really exposes (after `install`).
- `ssh root@zynthian.lan lv2info <URI>`: full lilv view.
- jalv text mode for the DSP (careful: it creates a JACK client on the user's system; only with their OK):
  `jalv -n test <URI>` then type `monitors`, `controls`, `set <symbol> <value>`, `quit`.

## Gotchas

- **The first time a plugin bundle is copied to the device, run `regenerate_engines_db.sh`** (`install` does it):
  it adds new plugins to the engines DB (and their presets cache). Not needed when updating a plugin that's already
  in the DB. A plugin in `LV2_PATH` but not in the DB isn't
  offered in the engine list. New plugins are added **disabled**: `install` enables it (marked as user-edited, so
  later regenerations keep it enabled); otherwise enable it in webconf → Engines. Widget-only bundles (lv2-widgets)
  don't need it: they add no plugin.
- **Missing Cairo/X11 `-dev` packages → DPF silently builds no GUI** (no `<symbol>_ui.so`, no error). The CI
  workflow fails on it; locally, check `bin/<symbol>.lv2/` (or `pkg-config --modversion cairo x11`).
- `make gen` runs the plugin to write the TTL: a crash in the plugin constructor breaks the build at that step.
- DPF's own sources print warnings (`libsofd.c` `-Wformat-overflow`): expected, not yours. The first build compiles
  DGL (~20 s on a Pi 5); later builds only your files.
- lilv's Python bindings can't instantiate DPF plugins (no options/URID features): test the DSP with jalv.
- DPF prefixes audio port symbols with `lv2_` (`lv2_audio_in_1`...): only control port symbols are yours.
- Changing a control's range/default doesn't change values saved in snapshots/presets.
- The widget gets monitors only while it's shown in control mode: nothing is polled otherwise (zero idle cost).
- Device clock is UTC: timestamps in logs look off by the timezone offset.
