# The vintage look of the controllers

Zynthian draws a controller as an arc and a number. With `ZYNTHIAN_UI_LOOK=vintage` the same controllers are drawn as
hardware: a turned aluminium knob with a tick ring and a pointer, a pill switch, a segmented selector, and a recessed
display for a path or a counter. The look changes only the drawing: the controller's label, value text, MIDI learn
indicator and pickup marker are the stock ones, and every gesture works as before.

`stock`, the default, is the drawing Zynthian has always had. With the variable unset or `stock`, no new module is
imported.

## Choosing it

The look is a set of `ZYNTHIAN_UI_*` variables in `/zynthian/config/zynthian_envars.sh`. zynthian-sys ships the two
looks as files, `config/ui-looks/stock.sh` and `config/ui-looks/vintage.sh`, and `sbin/set_ui_look.sh <look>` writes
one into `zynthian_envars.sh`. Restart the UI to see it.

```
/zynthian/zynthian-sys/sbin/set_ui_look.sh vintage
systemctl restart zynthian
```

`set_ui_look.sh stock` goes back.

## What it reads

| Variable | What it is |
|---|---|
| `ZYNTHIAN_UI_LOOK` | `stock` or `vintage`; any other word is logged and draws stock |
| `ZYNTHIAN_UI_COLOR_KNOB_FACE`, `_EDGE`, `_CAP_HI`, `_KNURL`, `_POINTER` | the knob's metal: the cap, the rim, the cap's highlight, the knurled ring, the pointer |
| `ZYNTHIAN_UI_COLOR_SWITCH_TRACK`, `_THUMB` | the switch's pill and its thumb |
| `ZYNTHIAN_UI_KNOB_*`, `ZYNTHIAN_UI_SWITCH_*`, `ZYNTHIAN_UI_SELECTOR_*`, `ZYNTHIAN_UI_DISPLAY_*`, `ZYNTHIAN_UI_FRAME_WIDTH` | the drawing's geometry, 42 numbers: the knob's travel in degrees, its tick count, and each radius as a part of the knob's; the switch, selector and display sizes as parts of the arc box; the selection frame in pixels (`zyngui/zynthian_gui_config.py`, `TK_GEOMETRY`) |

The other colours (`ZYNTHIAN_UI_COLOR_BG`, `_ON`, `_HL`, `_PANEL_BG` and the rest) are the ones every look already
sets.

A `vintage` setting that leaves any of the drawing's variables unset, empty, or not a number of its type is refused:
the log names every missing one and the controllers draw stock. No value is guessed.

## How it draws

`zyngui/zynthian_gui_controller_tk.py`. The knob's face (ticks, shade, rim, knurl and cap) is drawn once per size with
PIL, supersampled and reduced, and cached; only the pointer is canvas lines. Moving a value moves canvas items and
never builds an image, so the look costs nothing per value change. A value set from another thread only marks the
controller dirty, as the stock controller does; all drawing happens on Tk's thread.

Which kind a controller is drawn as is the same rule the touch gestures use (`zynthian_panel_gestures.widget_of`): a
toggle is a switch, a controller with labels a selector, the rest a knob.

The panel screen of a PH plugin (`zyngui/zynthian_omx_panel_tk.py`) draws its knobs with the same faces under this
look, from the same cache; under stock it draws upstream's arc.

## Tests

`tests/test_tk_controller.py` draws each kind over a recording canvas and checks the items, the pixels of the face
against the tokens, the cache, the thread, and the refusal of an incomplete setting.
`tests/test_tk_controller_sabotage.py` breaks the module in a copy of the tree, one way at a time (a rule of its own
for the kind, an image per value, a default filled in, the wrong gradient), and requires each to turn the first file
red.
