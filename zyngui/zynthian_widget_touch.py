# ******************************************************************************
# ZYNTHIAN PROJECT: Zynthian GUI
#
# Zynthian Touch Widget Base Class & Fallback Screen
#
# Copyright (C) 2026 Zynthian Contributors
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

"""Reusable touch widget base class, retained canvas, Zynthianic navigation,
standard touch controls and automatic fallback screen for Zynthian Tomita.
"""

from dataclasses import dataclass, field
import logging
import math
import time
import tkinter
import tkinter.font

from zyngui import zynthian_gui_config
from zyngui import zynthian_widget_base

DOUBLE_TAP_S = 0.35
DEFAULT_UPDATE_PERIOD = 0.06  # ~16 FPS cap for Raspberry Pi


# ------------------------------------------------------------------------------
# Color & Controller Helpers
# ------------------------------------------------------------------------------


def _parse_hex(color):
    if not isinstance(color, str):
        return None
    s = color.strip()
    if not s.startswith("#"):
        return None
    h = s[1:]
    if len(h) == 3:
        h = "".join(ch * 2 for ch in h)
    if len(h) != 6:
        return None
    try:
        return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    except ValueError:
        return None


def _fmt_hex(r, g, b):
    return (
        f"#{max(0, min(255, int(round(r)))):02x}"
        f"{max(0, min(255, int(round(g)))):02x}"
        f"{max(0, min(255, int(round(b)))):02x}"
    )


def mix_hex(c1, c2, t, fallback=None):
    """Linearly blend two #RRGGBB colors (t=0 -> c1, t=1 -> c2)."""
    rgb1 = _parse_hex(c1)
    rgb2 = _parse_hex(c2)
    if rgb1 is None or rgb2 is None:
        return fallback if fallback is not None else c1
    return _fmt_hex(
        rgb1[0] + (rgb2[0] - rgb1[0]) * t,
        rgb1[1] + (rgb2[1] - rgb1[1]) * t,
        rgb1[2] + (rgb2[2] - rgb1[2]) * t,
    )


def shift_hex(color, delta, fallback=None):
    """Brighten (delta > 0) or darken (delta < 0) a #RRGGBB color."""
    rgb = _parse_hex(color)
    if rgb is None:
        return fallback if fallback is not None else color
    return _fmt_hex(rgb[0] + delta, rgb[1] + delta, rgb[2] + delta)


def _desaturate_if_neon(color, fallback="#4ea1f3"):
    """Soften overly saturated neon theme colors into a refined studio accent."""
    rgb = _parse_hex(color)
    if rgb is None:
        return fallback
    r, g, b = rgb
    mx, mn = max(r, g, b), min(r, g, b)
    # Pure neon green from default Tk/Zynthian configs -> refine into steel blue
    if g > 130 and r < 50 and b < 50:
        return fallback
    if mx - mn > 200:
        return mix_hex(color, "#d8e0ec", 0.22, fallback=fallback)
    return color


def build_theme_palette(cfg=None):
    """Derive a refined, unified studio-hardware dark palette from Zynthian's theme."""
    cfg = cfg or zynthian_gui_config
    bg = getattr(cfg, "color_bg", "#0c0e13") or "#0c0e13"
    host_panel = getattr(cfg, "color_panel_bg", "#171a22") or "#171a22"
    text = getattr(cfg, "color_tx", "#f3f5f9") or "#f3f5f9"
    dim = getattr(cfg, "color_tx_off", "#838b9e") or "#838b9e"
    raw_accent = getattr(cfg, "color_hl", None) or getattr(cfg, "color_on", "#4ea1f3") or "#4ea1f3"
    accent = _desaturate_if_neon(raw_accent, fallback="#4ea1f3")
    warn = getattr(cfg, "color_warn", "#e5993e") or "#e5993e"
    error = getattr(cfg, "color_error", "#e06c75") or "#e06c75"

    # Keep surfaces dark and calm even when host color_panel_bg is lighter slate
    rgb_p = _parse_hex(host_panel)
    if rgb_p is not None and (0.299 * rgb_p[0] + 0.587 * rgb_p[1] + 0.114 * rgb_p[2]) > 46:
        panel = mix_hex(host_panel, bg, 0.58, fallback="#171a22")
    else:
        panel = host_panel

    panel_hi = shift_hex(panel, 16, fallback="#222633")
    track = mix_hex(panel, bg, 0.65, fallback="#0f1117")
    if track.lower() == panel.lower():
        track = shift_hex(panel, -12, fallback="#0f1117")

    border = mix_hex(panel, text, 0.14, fallback="#2c3140")
    border_hi = mix_hex(panel, text, 0.28, fallback="#464e66")
    bevel = shift_hex(panel, 22, fallback="#323846")
    cap = shift_hex(panel, 26, fallback="#373e4d")
    cap_hi = mix_hex(panel, text, 0.52, fallback="#8f99ad")
    lcd = mix_hex(track, bg, 0.55, fallback="#0c0f14")
    grid = mix_hex(track, border, 0.50, fallback="#1f232e")
    text_sub = mix_hex(text, dim, 0.42, fallback="#b4bccb")

    return {
        "bg": bg,
        "panel": panel,
        "panel_hi": panel_hi,
        "bevel": bevel,
        "cap": cap,
        "cap_hi": cap_hi,
        "lcd": lcd,
        "border": border,
        "border_hi": border_hi,
        "grid": grid,
        "track": track,
        "accent": accent,
        "signal": "#4cc38a",
        "amber": "#e5993e",
        "text": text,
        "text_sub": text_sub,
        "dim": dim,
        "warn": warn,
        "error": error,
    }


def reset_zctrl(zctrl):
    """Reset a controller to its default value safely across Tomita and mocks."""
    if zctrl is None:
        return
    if hasattr(zctrl, "reset_value"):
        try:
            zctrl.reset_value()
            return
        except Exception:
            pass
    default = getattr(zctrl, "value_default", None)
    if default is not None:
        zctrl.set_value(default, send=True)


def zctrl_kind(zctrl):
    """Classify a zctrl as 'toggle', 'enum', or 'numeric'."""
    if zctrl is None:
        return "numeric"
    if getattr(zctrl, "is_toggle", False):
        return "toggle"
    labels = getattr(zctrl, "labels", None)
    if labels:
        if len(labels) == 2:
            low = {str(x).strip().lower() for x in labels}
            if low <= {"off", "on", "0", "1", "false", "true", "no", "yes"}:
                return "toggle"
        return "enum"
    return "numeric"


def zctrl_norm(zctrl):
    """Read a controller's value normalized to [0.0, 1.0]."""
    if zctrl is None:
        return 0.0
    ticks = getattr(zctrl, "ticks", None)
    if ticks and len(ticks) > 1 and hasattr(zctrl, "get_value2index"):
        try:
            idx = zctrl.get_value2index()
            if idx is not None:
                return max(0.0, min(1.0, float(idx) / float(len(ticks) - 1)))
        except Exception:
            pass
    vmin = float(getattr(zctrl, "value_min", 0.0))
    vmax = float(getattr(zctrl, "value_max", 1.0))
    val = float(getattr(zctrl, "value", vmin))
    span = vmax - vmin
    if abs(span) < 1e-12:
        return 0.0
    return max(0.0, min(1.0, (val - vmin) / span))


def set_zctrl_norm(zctrl, norm):
    """Set a controller from a normalized [0.0, 1.0] position."""
    if zctrl is None:
        return
    norm = max(0.0, min(1.0, float(norm)))
    ticks = getattr(zctrl, "ticks", None)
    if ticks and len(ticks) > 1:
        idx = int(round(norm * (len(ticks) - 1)))
        idx = max(0, min(len(ticks) - 1, idx))
        zctrl.set_value(ticks[idx], send=True)
        return
    vmin = float(getattr(zctrl, "value_min", 0.0))
    vmax = float(getattr(zctrl, "value_max", 1.0))
    val = vmin + norm * (vmax - vmin)
    if getattr(zctrl, "is_integer", False):
        val = int(round(val))
    zctrl.set_value(val, send=True)


def zctrl_toggle(zctrl):
    """Toggle a boolean controller."""
    if zctrl is None:
        return
    if hasattr(zctrl, "toggle"):
        try:
            zctrl.toggle()
            return
        except Exception:
            pass
    ticks = getattr(zctrl, "ticks", None)
    if ticks and len(ticks) >= 2:
        cur = zctrl.get_value2index() if hasattr(zctrl, "get_value2index") else 0
        nxt = 0 if (cur or 0) > 0 else 1
        zctrl.set_value(ticks[nxt], send=True)
        return
    cur_n = zctrl_norm(zctrl)
    set_zctrl_norm(zctrl, 0.0 if cur_n >= 0.5 else 1.0)


def zctrl_step_enum(zctrl, step=1):
    """Advance an enum controller by `step` (wrapping)."""
    if zctrl is None:
        return
    labels = getattr(zctrl, "labels", None) or []
    ticks = getattr(zctrl, "ticks", None)
    n = len(ticks) if ticks else len(labels)
    if n <= 1:
        return
    cur = 0
    if hasattr(zctrl, "get_value2index"):
        try:
            idx = zctrl.get_value2index()
            if idx is not None:
                cur = int(idx)
        except Exception:
            cur = 0
    nxt = (cur + step) % n
    if ticks and len(ticks) == n:
        zctrl.set_value(ticks[nxt], send=True)
    else:
        zctrl.set_value(nxt, send=True)


def zctrl_set_enum_index(zctrl, idx):
    """Select an explicit index on an enum controller."""
    if zctrl is None:
        return
    labels = getattr(zctrl, "labels", None) or []
    ticks = getattr(zctrl, "ticks", None)
    n = len(ticks) if ticks else len(labels)
    if n <= 0:
        return
    idx = max(0, min(n - 1, int(idx)))
    if ticks and len(ticks) == n:
        zctrl.set_value(ticks[idx], send=True)
    else:
        zctrl.set_value(idx, send=True)


def format_zctrl_value(zctrl, fmt=None):
    """Format a controller value for display using labels or compact physical units."""
    if zctrl is None:
        return "--"
    if callable(fmt):
        try:
            return str(fmt(zctrl))
        except Exception:
            pass
    if hasattr(zctrl, "get_value2label"):
        try:
            lbl = zctrl.get_value2label()
            if lbl is not None and str(lbl) != "":
                return str(lbl)
        except Exception:
            pass
    val = getattr(zctrl, "value", 0.0)
    if getattr(zctrl, "is_integer", False) or isinstance(val, int):
        return f"{int(round(val))}"
    av = abs(float(val))
    if av >= 100.0:
        return f"{val:.0f}"
    if av >= 10.0:
        return f"{val:.1f}"
    return f"{val:.2f}"


# ------------------------------------------------------------------------------
# Retained Canvas (Zero-Allocation Per-Frame Tk Wrapper)
# ------------------------------------------------------------------------------


def _flatten(values):
    if len(values) == 1 and isinstance(values[0], (tuple, list)):
        values = values[0]
    if all(not isinstance(v, (tuple, list)) for v in values):
        return tuple(values)
    result = []
    for value in values:
        if isinstance(value, (tuple, list)):
            result.extend(_flatten(value))
        else:
            result.append(value)
    return tuple(result)


class RetainedCanvas(tkinter.Canvas):
    """Keep canvas items between frames and send only changed data to Tk.

    Drawing functions describe a frame using standard ``create_*`` calls inside
    ``begin_frame()`` / ``end_frame()``. Primitive slots are reused across frames;
    unused items are hidden and restored without ``delete()``/``create_*()`` churn.
    Identical frames issue zero Tk calls.
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._pool = {}
        self._counts = {}
        self._used = set()
        self._order = []
        self._z_order = []

    def begin_frame(self):
        self._counts = {}
        self._used = set()
        self._order = []

    def _create(self, kind, args, kwargs):
        coords = _flatten(args)
        options = dict(kwargs)
        options.setdefault("state", "normal")
        shape = (kind, tuple(sorted(options)))
        index = self._counts.get(shape, 0)
        self._counts[shape] = index + 1
        key = (shape, index)
        slot = self._pool.get(key)
        if slot is None:
            item = super()._create(kind, coords, options)
            slot = [item, coords, options, False]
            self._pool[key] = slot
            self._z_order.append(item)
        else:
            item, old_coords, old_options, hidden = slot
            if old_coords != coords:
                super().coords(item, *coords)
            changed = {k: v for k, v in options.items() if old_options.get(k) != v}
            if hidden:
                changed["state"] = options["state"]
            if changed:
                super().itemconfigure(item, **changed)
            slot[:] = [item, coords, options, False]
        self._used.add(key)
        self._order.append(slot[0])
        return slot[0]

    def end_frame(self):
        for key, slot in self._pool.items():
            if key not in self._used and not slot[3]:
                super().itemconfigure(slot[0], state="hidden")
                slot[3] = True
        it = iter(self._z_order)
        if not all(item in it for item in self._order):
            pos = {item: i for i, item in enumerate(self._z_order)}
            last_p = -1
            mismatch = len(self._order)
            for idx, item in enumerate(self._order):
                p = pos.get(item, -1)
                if p <= last_p:
                    mismatch = idx
                    break
                last_p = p
            tail = self._order[mismatch:]
            for item in tail:
                super().tag_raise(item)
            tail_set = set(tail)
            self._z_order = [x for x in self._z_order if x not in tail_set] + tail


# ------------------------------------------------------------------------------
# Declarative Section / Subpage Model
# ------------------------------------------------------------------------------


@dataclass
class TouchSubpage:
    """One 4-encoder control page belonging to a top-level widget section."""

    title: str
    controls: list
    label: str = ""
    meta: dict = field(default_factory=dict)
    is_fallback: bool = False


@dataclass
class TouchSection:
    """Top-level tab containing one or more 4-encoder subpages."""

    title: str
    accent: str = ""
    subpages: list = field(default_factory=list)
    is_fallback: bool = False


# ------------------------------------------------------------------------------
# Base Touch Widget Class
# ------------------------------------------------------------------------------


class ZynthianTouchWidget(zynthian_widget_base.zynthian_widget_base):
    """Base class for touch-compatible Zynthian widgets with Zynthianic navigation
    and an automatic fallback screen for uncustomized parameter pages.

    Navigation contract:
    - ALT off, LEFT / RIGHT: untouched (normal chain navigation).
    - ALT off, Short UP / DOWN: native page stepping across all subpages and
      across section boundaries without wrapping inside a section.
    - ALT off, Bold UP / DOWN: jump to previous / next top-level section.
    - ALT on, LEFT / RIGHT: jump to previous / next top-level section.
    - Short SELECT + encoder 4: native page list, synced with widget state.
    - No double-press gestures.
    """

    UPDATE_PERIOD = DEFAULT_UPDATE_PERIOD
    SHOW_ENCODER_BADGES = False
    ENC_BAR_MIX = 0.78
    ENC_OUTLINE_MIX = 0.22
    SLIDER_CAP_STYLE = "rect"  # "rect" (metallic fader cap) or "round" (circular knob cap)

    def __init__(self, parent):
        super().__init__(parent)
        self.pal = build_theme_palette(zynthian_gui_config)
        self.show_encoder_badges = bool(self.SHOW_ENCODER_BADGES)
        self._next_refresh = 0.0
        self._original_screens = {}
        self._owned_screens = None
        self._sections = []
        self._page_order = []
        self._page_index_map = {}
        self._section_first_page = {}
        self._section_last_page = {}

        self.active_section_idx = 0
        self.active_subpage_idx = 0
        self.active_page_title = ""
        self.is_fallback_page = False

        self.hitboxes = []
        self._drawn_zctrls = []
        self._drag_target = None
        self._last_tap_key = None
        self._last_tap_time = 0.0
        self._last_snapshot = None
        self._picker = None
        self._header_scroll = 0
        self._header_scroll_last_active = None
        self._subbar_scroll = 0
        self._subbar_scroll_last_key = None

        self._font_cache = {}
        self._tk_font_cache = {}
        self._fit_font_cache = {}

        self.widget_canvas = RetainedCanvas(
            self,
            highlightthickness=0,
            relief="flat",
            bg=self.pal["bg"],
        )
        self.widget_canvas.grid(sticky="news")
        self.widget_canvas.bind("<ButtonPress-1>", self._on_press)
        self.widget_canvas.bind("<B1-Motion>", self._on_drag)
        self.widget_canvas.bind("<ButtonRelease-1>", self._on_release)

    # ------------------------------------------------------------------
    # Lifecycle & Clean Page-List Restoration
    # ------------------------------------------------------------------

    def _custom_gui_allowed(self):
        """True while this widget is the one in use for its processor: the custom GUI is enabled and the user didn't
        choose another widget of the same plugin (the pages of this widget must not stay when another one is chosen)"""
        if not self.processor:
            return False
        engine = getattr(self.processor, "engine", None)
        chosen = getattr(engine, "custom_gui_fpath", None)
        mine = getattr(self, "zyngui_module_path", None)
        if chosen and mine and chosen != mine:
            return False
        if engine is not None and hasattr(engine, "get_custom_gui_allow"):
            try:
                return bool(engine.get_custom_gui_allow())
            except Exception:
                return True
        return True

    def _refresh_host_page_list(self, keep_title=None):
        try:
            ctrl = getattr(self, "zyngui_control", None)
            if ctrl is not None and ctrl.get_current_processor() is self.processor:
                ctrl.fill_list()
                if keep_title:
                    self.select_page(keep_title)
        except Exception as exc:
            logging.debug(f"TouchWidget: host list refresh error => {exc}")

    def _restore_original_screens(self, refresh_host=False):
        if (
            self.processor
            and self._owned_screens is not None
            and self.processor.ctrl_screens_dict is self._owned_screens
        ):
            self.processor.ctrl_screens_dict = dict(self._original_screens)
            idx = getattr(self.processor, "current_screen_index", 0)
            if not 0 <= idx < len(self.processor.ctrl_screens_dict):
                self.processor.current_screen_index = 0
            if refresh_host:
                self._refresh_host_page_list()

    def on_processor_changed(self, processor):
        """Override in subclasses to index controllers when bound to a new processor."""
        pass

    def build_sections(self):
        """Override in subclasses to return a list of TouchSection objects."""
        return []

    def set_processor(self, processor):
        same_bound = (
            processor is self.processor
            and processor is not None
            and self._owned_screens is not None
            and processor.ctrl_screens_dict is self._owned_screens
        )
        super().set_processor(processor)
        if same_bound:
            self.sync_from_host()
            self._last_snapshot = None
            return

        self._original_screens = (
            dict(processor.ctrl_screens_dict) if processor else {}
        )
        self._owned_screens = None
        self._sections = []
        self._page_order = []
        self._page_index_map = {}
        self._section_first_page = {}
        self._section_last_page = {}
        self._last_snapshot = None

        if processor is not None:
            self.on_processor_changed(processor)
            sections = self.build_sections()
            if sections:
                self.set_touch_sections(
                    sections,
                    include_remaining=True,
                    remaining_title="More",
                    refresh_host=True,
                )

    def show(self):
        self._next_refresh = 0.0
        if (
            self.processor
            and self._owned_screens is not None
            and self._custom_gui_allowed()
            and self.processor.ctrl_screens_dict is not self._owned_screens
        ):
            self.processor.ctrl_screens_dict = self._owned_screens
            idx = getattr(self.processor, "current_screen_index", 0)
            if not 0 <= idx < len(self._owned_screens):
                self.processor.current_screen_index = 0
            self._refresh_host_page_list()
        self._last_snapshot = None
        super().show()

    def hide(self):
        self._picker = None
        super().hide()
        if self.processor and not self._custom_gui_allowed():
            self._restore_original_screens(refresh_host=True)

    def destroy(self):
        self._restore_original_screens(refresh_host=False)
        super().destroy()

    def on_size(self, event):
        if not super().on_size(event):
            return False
        self._last_snapshot = None
        self.redraw()
        return True

    def get_monitors(self):
        if time.monotonic() < self._next_refresh:
            return
        super().get_monitors()

    def refresh_gui(self):
        now = time.monotonic()
        if now < self._next_refresh:
            return
        self._next_refresh = now + self.UPDATE_PERIOD
        self.sync_from_host()
        snap = self.state_snapshot()
        if snap != self._last_snapshot:
            self._last_snapshot = snap
            self.redraw()

    # ------------------------------------------------------------------
    # Declarative Section Registration & Deduplicated Remaining Pages
    # ------------------------------------------------------------------

    def set_touch_sections(
        self,
        sections,
        include_remaining=True,
        remaining_title="More",
        refresh_host=True,
    ):
        """Expose all section subpages as real Zynthian pages and append any
        remaining uncovered plugin controllers as fallback pages (no duplicates).
        """
        if not self.processor:
            return

        screens = {}
        page_order = []
        page_index_map = {}
        section_first_page = {}
        final_sections = []
        covered_ids = set()
        covered_symbols = set()

        def _register_page(sec_idx, sub_idx, subpage):
            title = subpage.title
            if title in screens:
                n = 2
                while f"{title} ({n})" in screens:
                    n += 1
                title = f"{title} ({n})"
                subpage = TouchSubpage(
                    title=title,
                    controls=list(subpage.controls),
                    label=subpage.label or title,
                    meta=dict(subpage.meta),
                    is_fallback=subpage.is_fallback,
                )
            screens[title] = list(subpage.controls)
            page_order.append(title)
            page_index_map[title] = (sec_idx, sub_idx, subpage)
            section_first_page.setdefault(sec_idx, title)
            for z in subpage.controls:
                if z is not None:
                    covered_ids.add(id(z))
                    sym = getattr(z, "symbol", None)
                    if sym:
                        covered_symbols.add(sym)
            return subpage

        for sec in sections:
            valid_subs = []
            sec_idx = len(final_sections)
            for sub in sec.subpages:
                ctrls = [z for z in sub.controls if z is not None]
                if not ctrls:
                    continue
                sub_clean = TouchSubpage(
                    title=sub.title,
                    controls=ctrls[:4],
                    label=sub.label or sub.title,
                    meta=dict(sub.meta),
                    is_fallback=sub.is_fallback,
                )
                valid_subs.append(_register_page(sec_idx, len(valid_subs), sub_clean))
            if valid_subs:
                final_sections.append(
                    TouchSection(
                        title=sec.title,
                        accent=sec.accent or self.pal["accent"],
                        subpages=valid_subs,
                        is_fallback=sec.is_fallback,
                    )
                )

        if include_remaining and self._original_screens:
            uncovered_all = []
            for orig_ctrls in self._original_screens.values():
                if not orig_ctrls:
                    continue
                for z in orig_ctrls:
                    if z is None:
                        continue
                    sym = getattr(z, "symbol", None)
                    if id(z) in covered_ids or (sym and sym in covered_symbols):
                        continue
                    covered_ids.add(id(z))
                    if sym:
                        covered_symbols.add(sym)
                    uncovered_all.append(z)
            if uncovered_all:
                remaining_subpages = []
                extra_sec_idx = len(final_sections)
                for chunk_i in range(0, len(uncovered_all), 4):
                    chunk = uncovered_all[chunk_i : chunk_i + 4]
                    pg_num = chunk_i // 4 + 1
                    pg_title = f"{remaining_title} {pg_num}"
                    sub = TouchSubpage(
                        title=pg_title,
                        controls=chunk,
                        label=pg_title,
                        is_fallback=True,
                    )
                    remaining_subpages.append(
                        _register_page(extra_sec_idx, len(remaining_subpages), sub)
                    )
                final_sections.append(
                    TouchSection(
                        title=remaining_title,
                        accent=self.pal["accent"],
                        subpages=remaining_subpages,
                        is_fallback=True,
                    )
                )

        if not screens:
            return

        self._sections = final_sections
        self._page_order = page_order
        self._page_index_map = page_index_map
        self._section_first_page = section_first_page
        self._owned_screens = screens
        self.processor.ctrl_screens_dict = screens

        idx = getattr(self.processor, "current_screen_index", 0)
        if not 0 <= idx < len(screens):
            self.processor.current_screen_index = 0

        self.sync_from_host()
        self._last_snapshot = None
        if refresh_host:
            self._refresh_host_page_list(keep_title=self.active_page_title)

    # ------------------------------------------------------------------
    # Host Sync & Zynthianic Navigation (Short/Bold UP/DOWN, ALT L/R)
    # ------------------------------------------------------------------

    def get_current_page_title(self):
        if not self.processor or not self.processor.ctrl_screens_dict:
            return ""
        keys = list(self.processor.ctrl_screens_dict.keys())
        idx = getattr(self.processor, "current_screen_index", 0)
        if 0 <= idx < len(keys):
            return keys[idx]
        return keys[0] if keys else ""

    def sync_from_host(self):
        """Sync active section/subpage/fallback state from host screen index."""
        title = self.get_current_page_title()
        if not title:
            return
        self.active_page_title = title
        info = self._page_index_map.get(title)
        if info is not None:
            sec_idx, sub_idx, subpage = info
            self.active_section_idx = sec_idx
            self.active_subpage_idx = sub_idx
            self.is_fallback_page = bool(subpage.is_fallback)
            self._section_last_page[sec_idx] = title
            self.on_page_selected(sec_idx, sub_idx, subpage)
        else:
            self.is_fallback_page = True

    def on_page_selected(self, sec_idx, sub_idx, subpage):
        """Override in subclasses to react when host page changes."""
        pass

    def select_page(self, title):
        """Select a page by title in zynthian_gui_control (syncs 4 encoders)."""
        if not self.processor or not title:
            return False
        ctrl = getattr(self, "zyngui_control", None)
        if ctrl is not None:
            list_data = getattr(ctrl, "list_data", None) or []
            for i, row in enumerate(list_data):
                if len(row) >= 5 and row[2] == title and row[3] is self.processor:
                    ctrl.select(i)
                    self.sync_from_host()
                    return True
        keys = list(self.processor.ctrl_screens_dict.keys())
        if title in keys:
            self.processor.current_screen_index = keys.index(title)
            if ctrl is not None and hasattr(ctrl, "zcontrollers"):
                zlist = self.processor.ctrl_screens_dict[title]
                ctrl.zcontrollers = list(zlist)
                if hasattr(ctrl, "set_zcontroller"):
                    for idx in range(4):
                        ctrl.set_zcontroller(idx, zlist[idx] if idx < len(zlist) else None)
            self.sync_from_host()
            return True
        return False

    def select_section(self, sec_idx, remember_subpage=True):
        """Jump to a top-level section by index."""
        if not self._sections:
            return False
        sec_idx = sec_idx % len(self._sections)
        target = None
        if remember_subpage:
            target = self._section_last_page.get(sec_idx)
        if not target or target not in self._page_index_map:
            target = self._section_first_page.get(sec_idx)
        if target:
            ok = self.select_page(target)
            self._last_snapshot = None
            self.redraw()
            return ok
        return False

    def jump_section(self, delta):
        """Step forward/backward across top-level sections (1st level)."""
        if not self._sections:
            return False
        if self.is_fallback_page and self.active_page_title not in self._page_index_map:
            nxt = 0 if delta > 0 else len(self._sections) - 1
        else:
            nxt = (self.active_section_idx + delta) % len(self._sections)
        return self.select_section(nxt, remember_subpage=False)

    @staticmethod
    def _is_bold(params):
        if not params:
            return False
        first = params[0] if isinstance(params, (list, tuple)) else params
        return str(first).strip().upper() == "B"

    def _is_alt(self):
        ctrl = getattr(self, "zyngui_control", None)
        if ctrl is not None and hasattr(ctrl, "get_alt_mode"):
            try:
                if ctrl.get_alt_mode():
                    return True
            except Exception:
                pass
        if getattr(self.zyngui, "alt_mode", False):
            return True
        return False

    def cuia_arrow_up(self, params=None):
        """Bold UP -> previous top-level section; Short UP -> native page step."""
        if self._is_bold(params) and self._sections:
            return self.jump_section(-1)
        return False

    def cuia_arrow_down(self, params=None):
        """Bold DOWN -> next top-level section; Short DOWN -> native page step."""
        if self._is_bold(params) and self._sections:
            return self.jump_section(1)
        return False

    def cuia_arrow_left(self, params=None):
        """ALT + LEFT -> previous top-level section; plain LEFT -> chain nav."""
        if self._picker is not None:
            self._step_picker_page(-1)
            return True
        if self._is_alt() and self._sections:
            return self.jump_section(-1)
        return False

    def cuia_arrow_right(self, params=None):
        """ALT + RIGHT -> next top-level section; plain RIGHT -> chain nav."""
        if self._picker is not None:
            self._step_picker_page(1)
            return True
        if self._is_alt() and self._sections:
            return self.jump_section(1)
        return False

    def cuia_back(self, params=None):
        if self._picker is not None:
            self.close_picker()
            return True
        return False

    @staticmethod
    def _switch_arrow_direction(swi):
        """Map a physical V5/Z2 custom switch index to 'up'/'down' if bound to ARROW_UP/DOWN."""
        try:
            idx = int(swi) - 4
            cfg = getattr(zynthian_gui_config, "custom_switch_ui_actions", None)
            if not cfg or idx < 0 or idx >= len(cfg):
                return None
            mapping = cfg[idx]
            if not isinstance(mapping, dict):
                return None
            dirs = set()
            for key in ("P", "S", "B"):
                act = mapping.get(key)
                if isinstance(act, str):
                    words = act.strip().upper().split()
                    if words and words[0] == "CUIA" and len(words) > 1:
                        words = words[1:]
                    if words:
                        tok = words[0].removeprefix("CUIA_")
                        if tok == "ARROW_UP":
                            dirs.add("up")
                        elif tok == "ARROW_DOWN":
                            dirs.add("down")
            if len(dirs) == 1:
                return next(iter(dirs))
        except Exception:
            return None
        return None

    def switch(self, swi, t="S"):
        """Handle Bold physical UP/DOWN presses to jump top-level sections."""
        if not self._sections or str(t).strip().upper() != "B":
            return False
        direction = self._switch_arrow_direction(swi)
        if direction == "up":
            return self.jump_section(-1)
        if direction == "down":
            return self.jump_section(1)
        return False

    # ------------------------------------------------------------------
    # Fonts & Metrics
    # ------------------------------------------------------------------

    def fit_font(self, text, max_w, size, bold=False, min_size=7):
        """Return a font tuple shrunk to fit `text` within `max_w` pixels."""
        fam = zynthian_gui_config.font_family
        s = max(min_size, int(size))
        txt = str(text)
        if not txt or max_w <= 0:
            return (fam, s, "bold") if bold else (fam, s)
        ck = (txt, int(max_w), s, bool(bold), min_size)
        cached = self._fit_font_cache.get(ck)
        if cached is not None:
            return cached
        while s > min_size:
            k = (s, bold)
            tf = self._tk_font_cache.get(k)
            if tf is None:
                try:
                    tf = tkinter.font.Font(
                        family=fam, size=s, weight="bold" if bold else "normal"
                    )
                except Exception:
                    tf = None
                self._tk_font_cache[k] = tf
            if tf is None or tf.measure(txt) <= max_w:
                break
            s -= 1
        key = (s, bold)
        if key not in self._font_cache:
            self._font_cache[key] = (fam, s, "bold") if bold else (fam, s)
        res = self._font_cache[key]
        if len(self._fit_font_cache) >= 512:
            self._fit_font_cache.clear()
        self._fit_font_cache[ck] = res
        return res

    def header_height(self):
        h = max(1, int(self.height))
        return max(34, min(44, int(h * 0.11)))

    def subbar_height(self):
        h = max(1, int(self.height))
        return max(38, min(48, int(h * 0.11)))

    # ------------------------------------------------------------------
    # Standard Touch Controls (Unified Zynthian Style)
    # ------------------------------------------------------------------

    def add_hitbox(self, x0, y0, x1, y1, kind, payload):
        self.hitboxes.append((x0, y0, x1, y1, kind, payload))
        if isinstance(payload, dict):
            for k in ("zctrl", "zx", "zy"):
                z = payload.get(k)
                if z is not None:
                    self._drawn_zctrls.append(z)

    def draw_rounded_rect(self, x0, y0, x1, y1, radius=9.0, fill="", outline="", width=1):
        """Draw a rectangle with crisp circular corners (RetainedCanvas-safe polygon)."""
        r = max(0.0, min(float(radius), (x1 - x0) * 0.5, (y1 - y0) * 0.5))
        if r < 1.5:
            return self.widget_canvas.create_rectangle(
                x0, y0, x1, y1, fill=fill, outline=outline, width=width
            )
        pts = []
        corners = (
            (x1 - r, y0 + r, -math.pi * 0.5, 0.0),
            (x1 - r, y1 - r, 0.0, math.pi * 0.5),
            (x0 + r, y1 - r, math.pi * 0.5, math.pi),
            (x0 + r, y0 + r, math.pi, math.pi * 1.5),
        )
        steps = 4
        for cx, cy, a0, a1 in corners:
            for s in range(steps + 1):
                a = a0 + (a1 - a0) * (s / steps)
                pts.extend([cx + math.cos(a) * r, cy + math.sin(a) * r])
        return self.widget_canvas.create_polygon(
            *pts, fill=fill, outline=outline, width=width
        )

    def draw_pill(self, x0, y0, x1, y1, text, active, accent, hit_kind, hit_payload):
        """Refined hardware-style button: calm surface + accent underline when active."""
        c = self.widget_canvas
        accent = accent or self.pal["accent"]
        fill = self.pal["panel_hi"] if active else self.pal["panel"]
        outline = self.pal["border_hi"] if active else self.pal["border"]
        fg = self.pal["text"] if active else self.pal["text_sub"]
        c.create_rectangle(x0, y0, x1, y1, fill=fill, outline=outline, width=1)
        if active:
            c.create_rectangle(x0 + 2, y1 - 3, x1 - 2, y1, fill=accent, outline="")
        fsz = max(8, min(13, int((y1 - y0) * 0.34)))
        c.create_text(
            (x0 + x1) * 0.5,
            (y0 + y1) * 0.5 - (1 if active else 0),
            text=text,
            fill=fg,
            font=self.fit_font(text, max(8, x1 - x0 - 8), fsz, bold=active),
        )
        if hit_kind is not None:
            self.add_hitbox(x0, y0, x1, y1, hit_kind, hit_payload)

    @staticmethod
    def _compute_tab_window(n, avail_w, min_tab_w, gap, scroll, active_idx, sync_active, arrow_w=30.0):
        """Return (start, count, has_arrows, new_scroll) for a horizontal tab bar."""
        if n <= 0:
            return 0, 0, False, 0
        if n * min_tab_w + max(0, n - 1) * gap <= avail_w:
            return 0, n, False, 0
        inner_w = max(min_tab_w, avail_w - 2.0 * (arrow_w + gap))
        vis = max(1, min(n, int((inner_w + gap) // (min_tab_w + gap))))
        max_scroll = max(0, n - vis)
        sc = max(0, min(max_scroll, int(scroll)))
        if sync_active and active_idx is not None and 0 <= active_idx < n:
            if active_idx < sc:
                sc = active_idx
            elif active_idx >= sc + vis:
                sc = active_idx - vis + 1
            sc = max(0, min(max_scroll, sc))
        return sc, vis, True, sc

    def draw_section_tab_content(self, bx0, y0, bx1, y1, sec, active, accent):
        """Render the interior label/icon of a 1st-level section tab. Override for custom icons."""
        c = self.widget_canvas
        fsz = max(8, min(13, int((y1 - y0) * 0.34)))
        c.create_text(
            (bx0 + bx1) * 0.5,
            (y0 + y1) * 0.5 - (1 if active else 0),
            text=sec.title,
            fill=self.pal["text"] if active else self.pal["dim"],
            font=self.fit_font(sec.title, max(8, bx1 - bx0 - 6), fsz, bold=active),
        )

    def draw_header_tabs(
        self,
        x0,
        y0,
        x1,
        y1,
        sections=None,
        active_idx=None,
        left_slot=None,
        right_slot=None,
        gap=4,
        min_tab_w=44.0,
    ):
        """Draw the unified 1st-level section tab bar with overflow scroll arrows and touch scrubbing."""
        c = self.widget_canvas
        sections = self._sections if sections is None else sections
        active_idx = self.active_section_idx if active_idx is None else active_idx
        tx0, tx1 = x0, x1

        if left_slot is not None:
            lw, lbl, active, col, kind, payload = left_slot
            self.draw_pill(tx0, y0, tx0 + lw, y1, lbl, active, col, kind, payload)
            tx0 += lw + 6

        if right_slot is not None:
            rw, lbl, active, col, kind, payload = right_slot
            self.draw_pill(tx1 - rw, y0, tx1, y1, lbl, active, col, kind, payload)
            tx1 -= rw + 6

        if not sections:
            return
        # Recessed container bar for tabs
        c.create_rectangle(tx0, y0, tx1, y1, fill=self.pal["track"], outline=self.pal["border"], width=1)
        n = len(sections)
        inner_pad = 2
        avail_w = max(24.0, tx1 - tx0 - 2 * inner_pad)
        arrow_w = max(26.0, min(32.0, (y1 - y0) * 0.65))
        sync_active = (active_idx != self._header_scroll_last_active)
        self._header_scroll_last_active = active_idx
        start, vis, has_arrows, sc = self._compute_tab_window(
            n, avail_w, min_tab_w, gap, self._header_scroll, active_idx, sync_active, arrow_w=arrow_w
        )
        self._header_scroll = sc

        tab_x0 = tx0 + inner_pad
        tab_x1 = tx1 - inner_pad
        col = self.pal["accent"]
        if has_arrows:
            can_l = sc > 0
            can_r = (sc + vis) < n
            self.draw_pill(
                tab_x0, y0 + 2, tab_x0 + arrow_w, y1 - 2,
                "◀", False, col if can_l else self.pal["border"],
                "header_scroll" if can_l else None, -max(1, vis // 2),
            )
            self.draw_pill(
                tab_x1 - arrow_w, y0 + 2, tab_x1, y1 - 2,
                "▶", False, col if can_r else self.pal["border"],
                "header_scroll" if can_r else None, max(1, vis // 2),
            )
            tab_x0 += arrow_w + gap
            tab_x1 -= arrow_w + gap

        tw = max(24.0, (tab_x1 - tab_x0 - gap * (vis - 1)) / vis)
        for pos, i in enumerate(range(start, start + vis)):
            sec = sections[i]
            bx0 = tab_x0 + pos * (tw + gap)
            bx1 = bx0 + tw
            active = (i == active_idx)
            if active:
                c.create_rectangle(bx0, y0 + 2, bx1, y1 - 2, fill=self.pal["panel_hi"], outline=self.pal["border_hi"], width=1)
                c.create_rectangle(bx0 + 3, y1 - 4, bx1 - 3, y1 - 1, fill=col, outline="")
            self.draw_section_tab_content(bx0, y0, bx1, y1, sec, active, col)
            self.add_hitbox(bx0, y0, bx1, y1, "section", i)

    def draw_subpage_bar(self, x0, y0, x1, y1, sec_idx=None, gap=4, min_tab_w=56.0):
        """Draw 2nd-level segmented subpage bar inside a recessed track with overflow arrows."""
        c = self.widget_canvas
        sec_idx = self.active_section_idx if sec_idx is None else sec_idx
        if not (0 <= sec_idx < len(self._sections)):
            return
        sec = self._sections[sec_idx]
        subs = sec.subpages
        if len(subs) <= 1:
            return
        c.create_rectangle(x0, y0, x1, y1, fill=self.pal["track"], outline=self.pal["border"], width=1)
        n = len(subs)
        pad = 2
        avail_w = max(24.0, x1 - x0 - 2 * pad)
        arrow_w = max(26.0, min(32.0, (y1 - y0) * 0.72))
        sub_key = (sec_idx, self.active_subpage_idx)
        sync_active = (sub_key != self._subbar_scroll_last_key)
        if self._subbar_scroll_last_key is not None and self._subbar_scroll_last_key[0] != sec_idx:
            self._subbar_scroll = 0
        self._subbar_scroll_last_key = sub_key
        start, vis, has_arrows, sc = self._compute_tab_window(
            n, avail_w, min_tab_w, gap, self._subbar_scroll, self.active_subpage_idx, sync_active, arrow_w=arrow_w
        )
        self._subbar_scroll = sc

        tab_x0 = x0 + pad
        tab_x1 = x1 - pad
        col = self.pal["accent"]
        if has_arrows:
            can_l = sc > 0
            can_r = (sc + vis) < n
            self.draw_pill(
                tab_x0, y0 + 2, tab_x0 + arrow_w, y1 - 2,
                "◀", False, col if can_l else self.pal["border"],
                "subbar_scroll" if can_l else None, -max(1, vis // 2),
            )
            self.draw_pill(
                tab_x1 - arrow_w, y0 + 2, tab_x1, y1 - 2,
                "▶", False, col if can_r else self.pal["border"],
                "subbar_scroll" if can_r else None, max(1, vis // 2),
            )
            tab_x0 += arrow_w + gap
            tab_x1 -= arrow_w + gap

        bw = max(24.0, (tab_x1 - tab_x0 - gap * (vis - 1)) / vis)
        for pos, i in enumerate(range(start, start + vis)):
            sub = subs[i]
            bx0 = tab_x0 + pos * (bw + gap)
            bx1 = bx0 + bw
            active = (i == self.active_subpage_idx)
            if active:
                c.create_rectangle(bx0, y0 + 2, bx1, y1 - 2, fill=self.pal["panel_hi"], outline=self.pal["border_hi"], width=1)
                c.create_rectangle(bx0 + 4, y1 - 4, bx1 - 4, y1 - 2, fill=col, outline="")
            fsz = max(8, min(12, int((y1 - y0) * 0.35)))
            c.create_text(
                (bx0 + bx1) * 0.5,
                (y0 + y1) * 0.5,
                text=sub.label or sub.title,
                fill=self.pal["text"] if active else self.pal["dim"],
                font=self.fit_font(sub.label or sub.title, max(8, bw - 8), fsz, bold=active),
            )
            self.add_hitbox(bx0, y0, bx1, y1, "subpage", sub.title)

    def _enc_color(self, accent=None):
        """Color used for active-encoder highlights (overridable by subclasses)."""
        return accent or self.pal["accent"]

    def _card_outline(self, active_enc, accent):
        """Subtle accent-tinted perimeter for encoder-bound cards."""
        if not active_enc:
            return self.pal["border"]
        return mix_hex(self.pal["border"], self._enc_color(accent), self.ENC_OUTLINE_MIX)

    def _enc_label_x0(self, x0, pad, enc_idx):
        """Left x-coordinate for card labels, leaving room when encoder badges are enabled."""
        if self.show_encoder_badges and enc_idx is not None:
            return x0 + 23
        return x0 + pad

    def _draw_enc_badge(self, x0, y0, enc_idx, enc_col):
        """Optional compact [1]..[4] badge for encoder-bound controls."""
        c = self.widget_canvas
        bx0, by0 = x0 + 6, y0 + 4
        bw, bh = 13, 13
        c.create_rectangle(
            bx0, by0, bx0 + bw, by0 + bh,
            fill=mix_hex(self.pal["panel"], enc_col, 0.25),
            outline=enc_col,
            width=1,
        )
        c.create_text(
            bx0 + bw * 0.5, by0 + bh * 0.5,
            text=str(int(enc_idx) + 1),
            fill=enc_col,
            font=self.fit_font("4", bw - 2, 8, bold=True),
        )

    def _draw_active_bar(self, x0, y0, y1, active_enc, accent, enc_idx=None):
        """Calm 2px left strip (+ optional [1..4] badge) showing a control is bound to a physical knob."""
        if not active_enc:
            return
        enc_col = self._enc_color(accent)
        self.widget_canvas.create_rectangle(
            x0 + 1, y0 + 2, x0 + 4, y1 - 2,
            fill=mix_hex(self.pal["panel"], enc_col, self.ENC_BAR_MIX),
            outline="",
        )
        if self.show_encoder_badges and enc_idx is not None:
            self._draw_enc_badge(x0, y0, enc_idx, enc_col)

    def draw_card(self, x0, y0, x1, y1, active=False, accent=None, enc_idx=None):
        """Unified beveled hardware card with top highlight and active-encoder rail/outline."""
        c = self.widget_canvas
        c.create_rectangle(
            x0, y0, x1, y1,
            fill=self.pal["panel"],
            outline=self._card_outline(active, accent),
            width=1,
        )
        bevel = self.pal.get("bevel")
        if bevel:
            c.create_line(x0 + 1, y0 + 1, x1 - 1, y0 + 1, fill=bevel, width=1)
        if active:
            self._draw_active_bar(x0, y0, y1, True, accent, enc_idx=enc_idx)

    def draw_led_pill(self, x0, y0, x1, y1, text, active, led_color, hit_kind, hit_payload):
        """Hardware LED toggle button (e.g. ECO) with status dot and bottom accent bar."""
        c = self.widget_canvas
        led_col = led_color or self.pal["signal"]
        fill = self.pal["panel_hi"] if active else self.pal["panel"]
        outline = led_col if active else self.pal["border"]
        c.create_rectangle(x0, y0, x1, y1, fill=fill, outline=outline, width=1)
        bevel = self.pal.get("bevel")
        if bevel:
            c.create_line(x0 + 1, y0 + 1, x1 - 1, y0 + 1, fill=bevel, width=1)
        if active:
            c.create_rectangle(x0 + 3, y1 - 3, x1 - 3, y1, fill=led_col, outline="")
        cy = (y0 + y1) * 0.5
        cx = (x0 + x1) * 0.5
        led_r = 3.2
        led_x = x0 + 11.0
        c.create_oval(
            led_x - led_r, cy - led_r, led_x + led_r, cy + led_r,
            fill=led_col if active else "",
            outline=led_col if active else self.pal["dim"],
            width=1.2,
        )
        c.create_text(
            cx + 5.0, cy, text=text,
            fill=self.pal["text"] if active else self.pal["dim"],
            font=self.fit_font(text, max(18, x1 - x0 - 18), 11, bold=active),
        )
        if hit_kind is not None:
            self.add_hitbox(x0, y0, x1, y1, hit_kind, hit_payload)

    def _draw_slider_cap(self, cx, cy, cap_w, cap_h, accent, vertical=False):
        """Hardware slider cap: 'rect' (metallic fader) or 'round' (circular knob)."""
        c = self.widget_canvas
        if self.SLIDER_CAP_STYLE == "round":
            r = max(6.0, min(9.5, (cap_h if not vertical else cap_w) * 0.48))
            c.create_oval(
                cx - r, cy - r, cx + r, cy + r,
                fill=accent, outline="#0a0d12", width=1.5,
            )
            ri = max(3.0, r - 2.0)
            c.create_oval(
                cx - ri, cy - ri, cx + ri, cy + ri,
                fill="", outline=mix_hex(accent, "#ffffff", 0.35), width=1,
            )
            if vertical:
                c.create_line(cx - r * 0.45, cy, cx + r * 0.45, cy, fill="#12161c", width=2)
            else:
                c.create_line(cx, cy - r * 0.45, cx, cy + r * 0.45, fill="#12161c", width=2)
            return
        x0, y0 = cx - cap_w * 0.5, cy - cap_h * 0.5
        x1, y1 = cx + cap_w * 0.5, cy + cap_h * 0.5
        c.create_rectangle(
            x0, y0, x1, y1,
            fill=self.pal.get("cap", self.pal["panel_hi"]),
            outline=self.pal.get("cap_hi", self.pal["border_hi"]),
            width=1,
        )
        if vertical:
            c.create_line(x0 + 2, cy, x1 - 2, cy, fill=self.pal["text"], width=2)
        else:
            c.create_line(cx, y0 + 2, cx, y1 - 2, fill=self.pal["text"], width=2)

    def _default_norm(self, zctrl):
        """Return normalized [0..1] position of zctrl.value_default, or None."""
        if zctrl is None:
            return None
        default = getattr(zctrl, "value_default", None)
        if default is None:
            return None
        ticks = getattr(zctrl, "ticks", None)
        if ticks and len(ticks) > 1:
            best = min(range(len(ticks)), key=lambda i: abs(ticks[i] - default))
            return best / float(len(ticks) - 1)
        vmin = float(getattr(zctrl, "value_min", 0.0))
        vmax = float(getattr(zctrl, "value_max", 1.0))
        span = vmax - vmin
        if abs(span) < 1e-12:
            return None
        return max(0.0, min(1.0, (float(default) - vmin) / span))

    def draw_slider(
        self,
        x0,
        y0,
        x1,
        y1,
        zctrl,
        label=None,
        accent=None,
        enc_idx=None,
        fmt=None,
    ):
        """Unified beveled hardware horizontal slider with slim groove, ticks & thumb cap."""
        c = self.widget_canvas
        accent = accent or self.pal["accent"]
        lbl = label if label is not None else getattr(zctrl, "short_name", None) or getattr(zctrl, "name", "")
        val_txt = format_zctrl_value(zctrl, fmt=fmt)
        norm = zctrl_norm(zctrl)

        self.draw_card(x0, y0, x1, y1, active=(enc_idx is not None), accent=accent, enc_idx=enc_idx)
        h = max(30.0, y1 - y0)
        compact = h < 66.0
        pad = 10 if compact else 12
        lbl_x0 = self._enc_label_x0(x0, pad, enc_idx)
        if compact:
            text_y = y0 + max(10.0, h * 0.28)
            cy = y0 + h * 0.72
            val_fsz, lbl_fsz = 11, 10
            cap_w, cap_h = 10.0, max(13.0, min(17.0, h * 0.36))
        else:
            block_h = 24.0 + 18.0 + 8.0
            top = y0 + max(8.0, (h - block_h) * 0.5)
            text_y = top + 10.0
            cy = min(y1 - 14.0, top + 36.0)
            val_fsz = 13 if h >= 80 else 12
            lbl_fsz = 11 if h >= 80 else 10
            cap_w, cap_h = 12.0, 18.0

        val_w = max(46.0, min(115.0, (x1 - x0) * 0.42))
        lbl_w = max(24.0, (x1 - pad - val_w - 4.0) - lbl_x0)
        c.create_text(
            lbl_x0, text_y, text=lbl, fill=self.pal["text_sub"], anchor="w",
            font=self.fit_font(lbl, lbl_w, lbl_fsz, bold=True),
        )
        c.create_text(
            x1 - pad, text_y, text=val_txt, fill=self.pal["text"], anchor="e",
            font=self.fit_font(val_txt, val_w, val_fsz, bold=True),
        )

        tx0 = x0 + pad
        tx1 = x1 - pad
        ty0, ty1 = cy - 2.0, cy + 2.0
        for frac in (0.0, 0.25, 0.5, 0.75, 1.0):
            gx = tx0 + (tx1 - tx0) * frac
            c.create_line(gx, ty0 - 4, gx, ty0 - 1, fill=self.pal["border"], width=1)
        c.create_rectangle(tx0, ty0, tx1, ty1, fill=self.pal["track"], outline=self.pal["border"], width=1)
        fx1 = tx0 + (tx1 - tx0) * norm
        if fx1 > tx0 + 2:
            c.create_line(tx0 + 1, cy, fx1, cy, fill=accent, width=2)
        dnorm = self._default_norm(zctrl)
        if dnorm is not None:
            dx = tx0 + (tx1 - tx0) * dnorm
            c.create_line(dx, ty1 + 2, dx, ty1 + 5, fill=self.pal["dim"], width=1)
        margin = 8.0 if self.SLIDER_CAP_STYLE == "round" else cap_w * 0.5
        thumb_x = max(tx0 + margin, min(tx1 - margin, fx1))
        self._draw_slider_cap(thumb_x, cy, cap_w, cap_h, accent, vertical=False)

        self.add_hitbox(
            x0,
            y0,
            x1,
            y1,
            "slider",
            {"zctrl": zctrl, "x0": tx0, "x1": tx1},
        )

    def draw_bipolar_slider(
        self,
        x0,
        y0,
        x1,
        y1,
        zctrl,
        label=None,
        accent=None,
        enc_idx=None,
        fmt=None,
        center=0.5,
    ):
        """Unified center-zero bipolar hardware slider (Transpose, Detune, Pan, EnvMod)."""
        c = self.widget_canvas
        accent = accent or self.pal["accent"]
        lbl = label if label is not None else getattr(zctrl, "short_name", None) or getattr(zctrl, "name", "")
        val_txt = format_zctrl_value(zctrl, fmt=fmt)
        norm = zctrl_norm(zctrl)

        self.draw_card(x0, y0, x1, y1, active=(enc_idx is not None), accent=accent, enc_idx=enc_idx)
        h = max(30.0, y1 - y0)
        compact = h < 66.0
        pad = 10 if compact else 12
        lbl_x0 = self._enc_label_x0(x0, pad, enc_idx)
        if compact:
            text_y = y0 + max(10.0, h * 0.28)
            cy = y0 + h * 0.72
            val_fsz, lbl_fsz = 11, 10
            cap_w, cap_h = 10.0, max(13.0, min(17.0, h * 0.36))
        else:
            block_h = 24.0 + 18.0 + 8.0
            top = y0 + max(8.0, (h - block_h) * 0.5)
            text_y = top + 10.0
            cy = min(y1 - 14.0, top + 36.0)
            val_fsz = 13 if h >= 80 else 12
            lbl_fsz = 11 if h >= 80 else 10
            cap_w, cap_h = 12.0, 18.0

        val_w = max(46.0, min(115.0, (x1 - x0) * 0.42))
        lbl_w = max(24.0, (x1 - pad - val_w - 4.0) - lbl_x0)
        c.create_text(
            lbl_x0, text_y, text=lbl, fill=self.pal["text_sub"], anchor="w",
            font=self.fit_font(lbl, lbl_w, lbl_fsz, bold=True),
        )
        c.create_text(
            x1 - pad, text_y, text=val_txt, fill=self.pal["text"], anchor="e",
            font=self.fit_font(val_txt, val_w, val_fsz, bold=True),
        )

        tx0 = x0 + pad
        tx1 = x1 - pad
        ty0, ty1 = cy - 2.0, cy + 2.0
        for frac in (0.0, 0.25, 0.5, 0.75, 1.0):
            gx = tx0 + (tx1 - tx0) * frac
            c.create_line(gx, ty0 - 4, gx, ty0 - 1, fill=self.pal["border"], width=1)
        c.create_rectangle(tx0, ty0, tx1, ty1, fill=self.pal["track"], outline=self.pal["border"], width=1)
        cx = tx0 + (tx1 - tx0) * max(0.0, min(1.0, float(center)))
        vx = tx0 + (tx1 - tx0) * norm
        c.create_line(cx, ty0 - 5, cx, ty1 + 5, fill=self.pal["border_hi"], width=1)
        if abs(vx - cx) > 2:
            c.create_line(min(cx, vx), cy, max(cx, vx), cy, fill=accent, width=2)
        margin = 8.0 if self.SLIDER_CAP_STYLE == "round" else cap_w * 0.5
        thumb_x = max(tx0 + margin, min(tx1 - margin, vx))
        self._draw_slider_cap(thumb_x, cy, cap_w, cap_h, accent, vertical=False)

        self.add_hitbox(
            x0,
            y0,
            x1,
            y1,
            "slider",
            {"zctrl": zctrl, "x0": tx0, "x1": tx1},
        )

    def draw_vfader(
        self,
        x0,
        y0,
        x1,
        y1,
        zctrl,
        label=None,
        accent=None,
        enc_idx=None,
        fmt=None,
    ):
        """Unified precision vertical hardware fader with 9 scale ticks and thumb cap."""
        c = self.widget_canvas
        accent = accent or self.pal["accent"]
        lbl = label if label is not None else getattr(zctrl, "short_name", None) or getattr(zctrl, "name", "")
        val_txt = format_zctrl_value(zctrl, fmt=fmt)
        norm = zctrl_norm(zctrl)

        active = enc_idx is not None
        c.create_rectangle(
            x0, y0, x1, y1,
            fill=self.pal["panel"],
            outline=self._card_outline(active, accent),
            width=1,
        )
        bevel = self.pal.get("bevel")
        if bevel:
            c.create_line(x0 + 1, y0 + 1, x1 - 1, y0 + 1, fill=bevel, width=1)
        if active:
            c.create_rectangle(
                x0 + 2, y0 + 1, x1 - 2, y0 + 4,
                fill=mix_hex(self.pal["panel"], self._enc_color(accent), self.ENC_BAR_MIX),
                outline="",
            )
        cx = (x0 + x1) * 0.5
        inner_w = max(16.0, x1 - x0 - 6.0)
        c.create_text(
            cx,
            y0 + 14,
            text=lbl,
            fill=self.pal["text"] if active else self.pal["text_sub"],
            font=self.fit_font(lbl, inner_w, 10, bold=True),
        )
        ty0 = y0 + 28
        ty1 = y1 - 28
        slot_w = 4.0
        tx0 = cx - slot_w * 0.5
        tx1 = cx + slot_w * 0.5
        for k in range(0, 9):
            gy = ty1 - (ty1 - ty0) * (k / 8.0)
            tlen = 4 if k in (0, 4, 8) else 2
            tcol = self.pal["border_hi"] if k in (0, 4, 8) else self.pal["border"]
            c.create_line(tx0 - tlen - 3, gy, tx0 - 3, gy, fill=tcol, width=1)
            c.create_line(tx1 + 3, gy, tx1 + tlen + 3, gy, fill=tcol, width=1)
        c.create_rectangle(
            tx0, ty0, tx1, ty1, fill=self.pal["track"], outline=self.pal["border"], width=1
        )
        fy0 = ty1 - (ty1 - ty0) * norm
        if ty1 > fy0 + 2:
            c.create_line(cx, fy0, cx, ty1 - 1, fill=accent, width=2)
        cap_w = max(14.0, min(22.0, (x1 - x0) * 0.56))
        cap_y = max(ty0 + 8, min(ty1 - 8, fy0))
        self._draw_slider_cap(cx, cap_y, cap_w, 11.0, accent, vertical=True)
        c.create_text(
            cx,
            y1 - 13,
            text=val_txt,
            fill=self.pal["text"] if active else self.pal["text_sub"],
            font=self.fit_font(val_txt, inner_w, 10, bold=active),
        )

        self.add_hitbox(
            x0,
            y0,
            x1,
            y1,
            "vfader",
            {"zctrl": zctrl, "y0": ty0, "y1": ty1},
        )

    def draw_toggle(self, x0, y0, x1, y1, zctrl, label=None, accent=None, enc_idx=None):
        """Unified hardware LED toggle card without dark OFF backing."""
        c = self.widget_canvas
        accent = accent or self.pal["accent"]
        lbl = label if label is not None else getattr(zctrl, "short_name", None) or getattr(zctrl, "name", "")
        is_on = zctrl_norm(zctrl) >= 0.5
        val_txt = (format_zctrl_value(zctrl) or ("ON" if is_on else "OFF")).upper()

        self.draw_card(x0, y0, x1, y1, active=(enc_idx is not None), accent=accent, enc_idx=enc_idx)
        pad = 12
        lbl_x0 = self._enc_label_x0(x0, pad, enc_idx)
        cy = (y0 + y1) * 0.5
        pill_w = min(74.0, (x1 - x0) * 0.34)
        pill_h = min(32.0, (y1 - y0) * 0.54)
        px0 = x1 - pad - pill_w
        px1 = x1 - pad
        py0 = cy - pill_h * 0.5
        py1 = cy + pill_h * 0.5
        c.create_rectangle(
            px0, py0, px1, py1,
            fill=mix_hex(accent, self.pal["panel"], 0.74) if is_on else self.pal["panel"],
            outline=accent if is_on else self.pal["border"],
            width=1,
        )
        if is_on:
            c.create_rectangle(px0 + 3, py1 - 3, px1 - 3, py1, fill=accent, outline="")
        c.create_text(
            (px0 + px1) * 0.5, cy,
            text=val_txt,
            fill=self.pal["text"] if is_on else self.pal["dim"],
            font=self.fit_font(val_txt, pill_w - 8, 11, bold=True),
        )
        c.create_text(
            lbl_x0, cy, text=lbl,
            fill=self.pal["text"] if is_on else self.pal["text_sub"],
            anchor="w",
            font=self.fit_font(lbl, max(24, px0 - (lbl_x0 + 6)), 11, bold=True),
        )
        self.add_hitbox(x0, y0, x1, y1, "toggle", {"zctrl": zctrl})

    def draw_enum(self, x0, y0, x1, y1, zctrl, label=None, accent=None, enc_idx=None):
        """Enumerated selector card (segmented pills for <=4 options, prev/next for >4)."""
        c = self.widget_canvas
        accent = accent or self.pal["accent"]
        lbl = label if label is not None else getattr(zctrl, "short_name", None) or getattr(zctrl, "name", "")
        labels = list(getattr(zctrl, "labels", None) or [])
        cur_idx = 0
        if hasattr(zctrl, "get_value2index"):
            try:
                idx = zctrl.get_value2index()
                if idx is not None:
                    cur_idx = int(idx)
            except Exception:
                cur_idx = 0

        self.draw_card(x0, y0, x1, y1, active=(enc_idx is not None), accent=accent, enc_idx=enc_idx)
        pad = 10
        lbl_x0 = self._enc_label_x0(x0, pad, enc_idx)
        h = max(44.0, y1 - y0)
        compact = h < 68.0
        btn_h = max(24.0, min(40.0, h * 0.44))
        hdr_off = 22.0 if compact else 28.0
        block_h = hdr_off + btn_h
        top = y0 + max(5.0, (h - block_h) * 0.5)

        c.create_text(
            lbl_x0,
            top + (8.0 if compact else 10.0),
            text=lbl,
            fill=self.pal["text"],
            anchor="w",
            font=self.fit_font(lbl, max(20, (x1 - lbl_x0) * 0.68), 12 if h >= 80 else 10, bold=True),
        )
        if len(labels) > 4:
            cnt = f"{cur_idx + 1} / {len(labels)}"
            c.create_text(
                x1 - pad,
                top + (8.0 if compact else 10.0),
                text=cnt,
                fill=self.pal["dim"],
                anchor="e",
                font=self.fit_font(cnt, 60, 10),
            )

        by0 = top + hdr_off
        by1 = min(y1 - (5.0 if compact else 8.0), by0 + btn_h)
        if 1 < len(labels) <= 4:
            gap = 4
            bw = (x1 - x0 - 2 * pad - gap * (len(labels) - 1)) / len(labels)
            for i, opt in enumerate(labels):
                ox0 = x0 + pad + i * (bw + gap)
                ox1 = ox0 + bw
                self.draw_pill(
                    ox0,
                    by0,
                    ox1,
                    by1,
                    str(opt),
                    i == cur_idx,
                    accent,
                    "enum_set",
                    {"zctrl": zctrl, "index": i},
                )
        else:
            val_txt = format_zctrl_value(zctrl)
            step_w = max(34.0, min(44.0, (x1 - x0) * 0.18))
            self.draw_pill(x0 + pad, by0, x0 + pad + step_w, by1, "◀", False, accent, "enum_step", {"zctrl": zctrl, "step": -1})
            self.draw_pill(x1 - pad - step_w, by0, x1 - pad, by1, "▶", False, accent, "enum_step", {"zctrl": zctrl, "step": 1})
            mx0 = x0 + pad + step_w + 4
            mx1 = x1 - pad - step_w - 4
            c.create_rectangle(mx0, by0, mx1, by1, fill=self.pal["panel"], outline=self.pal["border"], width=1)
            bevel = self.pal.get("bevel")
            if bevel:
                c.create_line(mx0 + 1, by0 + 1, mx1 - 1, by0 + 1, fill=bevel, width=1)
            disp_txt = f"{val_txt} ▾" if labels else val_txt
            c.create_text(
                (mx0 + mx1) * 0.5,
                (by0 + by1) * 0.5,
                text=disp_txt,
                fill=accent,
                font=self.fit_font(disp_txt, max(20, mx1 - mx0 - 8), 12, bold=True),
            )
            if labels:
                self.add_hitbox(
                    mx0, by0, mx1, by1, "enum_pick",
                    {"zctrl": zctrl, "label": lbl, "accent": accent},
                )

    @staticmethod
    def _infer_wave_kind(label):
        s = str(label or "").strip().lower()
        if "tri" in s:
            return "tri"
        if "sawd" in s or "down" in s or "ramp d" in s:
            return "saw_down"
        if "saw" in s or "ramp" in s:
            return "saw_up"
        if "sqr" in s or "sq" in s or "pulse" in s:
            return "square"
        if "sin" in s:
            return "sine"
        if "s&h" in s or "sh" in s or "sample" in s or "rand" in s:
            return "sh"
        if "noise" in s:
            return "noise"
        return "sine"

    def _draw_wave_icon(self, x0, y0, x1, y1, kind, color):
        c = self.widget_canvas
        w = max(8.0, x1 - x0)
        h = max(6.0, y1 - y0)
        ym = (y0 + y1) * 0.5
        amp = h * 0.42
        # Subtle center baseline for visual grounding
        c.create_line(x0, ym, x1, ym, fill=self.pal["grid"], width=1)
        pts = []
        if kind == "sine":
            steps = 22
            for i in range(steps + 1):
                t = i / steps
                pts.extend([x0 + t * w, ym - math.sin(t * 2.0 * math.pi) * amp])
        elif kind == "tri":
            pts = [
                x0, ym,
                x0 + w * 0.25, ym - amp,
                x0 + w * 0.75, ym + amp,
                x1, ym,
            ]
        elif kind == "saw_up":
            pts = [
                x0, ym + amp,
                x1, ym - amp,
                x1, ym + amp,
            ]
        elif kind == "saw_down":
            pts = [
                x0, ym + amp,
                x0, ym - amp,
                x1, ym + amp,
            ]
        elif kind == "square":
            pts = [
                x0, ym,
                x0, ym - amp,
                x0 + w * 0.5, ym - amp,
                x0 + w * 0.5, ym + amp,
                x1, ym + amp,
                x1, ym,
            ]
        elif kind == "sh":
            levels = (-0.55, 0.78, -0.18, 0.52, -0.78)
            sw = w / len(levels)
            for i, lv in enumerate(levels):
                lx0 = x0 + i * sw
                lx1 = lx0 + sw
                ly = ym - lv * amp
                if i > 0:
                    pts.extend([lx0, ly])
                pts.extend([lx0, ly, lx1, ly])
        else:  # noise
            levels = (0.15, -0.75, 0.85, -0.35, 0.65, -0.82, 0.45, -0.28, 0.72, -0.52)
            for i, lv in enumerate(levels):
                pts.extend([x0 + (i / (len(levels) - 1)) * w, ym - lv * amp])
        c.create_line(*pts, fill=color, width=2)

    @staticmethod
    def _short_wave_label(label):
        s = str(label or "").strip()
        sl = s.lower()
        if "sample" in sl or "s&h" in sl:
            return "S&H"
        if "saw" in sl and "down" in sl:
            return "Saw ↓"
        if "saw" in sl and "up" in sl:
            return "Saw ↑"
        if "tri" in sl:
            return "Tri"
        if "sqr" in sl or "square" in sl:
            return "Sqr"
        if "sin" in sl:
            return "Sine"
        return s

    def draw_wave_selector(
        self,
        x0,
        y0,
        x1,
        y1,
        zctrl,
        label=None,
        accent=None,
        enc_idx=None,
        wave_kinds=None,
    ):
        """Visual waveform selector with crisp vector wave icons (LFO / Osc shapes)."""
        c = self.widget_canvas
        accent = accent or self.pal["accent"]
        lbl = label if label is not None else getattr(zctrl, "short_name", None) or getattr(zctrl, "name", "Wave")
        labels = list(getattr(zctrl, "labels", None) or [])
        if not labels and wave_kinds:
            labels = list(wave_kinds)
        if not labels:
            self.draw_slider(x0, y0, x1, y1, zctrl, label=lbl, accent=accent, enc_idx=enc_idx)
            return

        cur_idx = 0
        if hasattr(zctrl, "get_value2index"):
            try:
                idx = zctrl.get_value2index()
                if idx is not None:
                    cur_idx = int(idx)
            except Exception:
                cur_idx = 0

        self.draw_card(x0, y0, x1, y1, active=(enc_idx is not None), accent=accent, enc_idx=enc_idx)
        pad = 10
        lbl_x0 = self._enc_label_x0(x0, pad, enc_idx)
        c.create_text(
            lbl_x0,
            y0 + 13,
            text=lbl,
            fill=self.pal["text_sub"],
            anchor="w",
            font=self.fit_font(lbl, max(24, (x1 - lbl_x0) * 0.58), 11, bold=True),
        )
        c.create_text(
            x1 - pad,
            y0 + 13,
            text=str(labels[min(cur_idx, len(labels) - 1)]),
            fill=accent,
            anchor="e",
            font=self.fit_font(str(labels[min(cur_idx, len(labels) - 1)]), max(24, (x1 - x0) * 0.4), 10, bold=True),
        )

        gap = 5
        n = len(labels)
        by0 = y0 + 26
        by1 = y1 - 8
        bw = max(22.0, (x1 - x0 - 2 * pad - gap * (n - 1)) / n)
        bh = max(24.0, by1 - by0)
        for i, opt in enumerate(labels):
            bx0 = x0 + pad + i * (bw + gap)
            bx1 = bx0 + bw
            sel = i == cur_idx
            fill = mix_hex(accent, self.pal["panel"], 0.80) if sel else self.pal["panel"]
            outline = accent if sel else self.pal["border"]
            fg = accent if sel else self.pal["text_sub"]
            c.create_rectangle(bx0, by0, bx1, by1, fill=fill, outline=outline, width=1)
            if sel:
                c.create_rectangle(bx0 + 3, by1 - 3, bx1 - 3, by1, fill=accent, outline="")
            wkind = wave_kinds[i] if (wave_kinds and i < len(wave_kinds)) else self._infer_wave_kind(opt)
            ipad_x = max(8.0, bw * 0.16)
            lbl_zone = max(16.0, min(20.0, bh * 0.30))
            iy0 = by0 + max(6.0, bh * 0.12)
            iy1 = max(iy0 + 12.0, by1 - lbl_zone - 4.0)
            self._draw_wave_icon(bx0 + ipad_x, iy0, bx1 - ipad_x, iy1, wkind, fg)
            short_lbl = self._short_wave_label(opt)
            c.create_text(
                (bx0 + bx1) * 0.5,
                by1 - lbl_zone * 0.5 - (1 if sel else 0),
                text=short_lbl,
                fill=self.pal["text"] if sel else self.pal["dim"],
                font=self.fit_font(short_lbl, max(12, bw - 6), 10, bold=sel),
            )
            self.add_hitbox(bx0, by0, bx1, by1, "enum_set", {"zctrl": zctrl, "index": i})

    def draw_filter_curve(
        self,
        x0,
        y0,
        x1,
        y1,
        z_cut,
        z_res,
        mode="lp",
        label_cut="Cutoff",
        label_res="Resonance",
        accent=None,
        fmt_cut=None,
        fmt_res=None,
        active_enc=False,
    ):
        """Interactive filter frequency-response graph with draggable Cutoff/Res handle."""
        c = self.widget_canvas
        accent = accent or self.pal["accent"]
        nx = zctrl_norm(z_cut)
        ny = zctrl_norm(z_res)

        c.create_rectangle(
            x0, y0, x1, y1,
            fill=self.pal["track"],
            outline=self._card_outline(active_enc, accent),
            width=1,
        )
        self._draw_active_bar(x0, y0, y1, active_enc, accent)
        for i in range(1, 4):
            gx = x0 + (x1 - x0) * i / 4.0
            gy = y0 + (y1 - y0) * i / 4.0
            c.create_line(gx, y0, gx, y1, fill=self.pal["grid"], width=1)
            c.create_line(x0, gy, x1, gy, fill=self.pal["grid"], width=1)

        # Compute clean 2-pole SVF-style response curve
        pad = 10.0
        gx0, gx1 = x0 + pad, x1 - pad
        gy0, gy1 = y0 + 24.0, y1 - pad
        gw = max(16.0, gx1 - gx0)
        gh = max(16.0, gy1 - gy0)
        fc = max(0.06, min(0.96, nx))
        q = 0.65 + ny * 5.2
        pts = []
        steps = 44
        for i in range(steps + 1):
            t = i / steps
            r = (t + 0.04) / (fc + 0.04)
            r2 = r * r
            denom = math.sqrt((1.0 - r2) ** 2 + (r / q) ** 2)
            if mode == "hp":
                mag = r2 / max(1e-4, denom)
            elif mode == "bp":
                mag = (r / q) / max(1e-4, denom)
            elif mode == "notch":
                mag = abs(1.0 - r2) / max(1e-4, denom)
            else:
                mag = 1.0 / max(1e-4, denom)
            # Map magnitude [0..~3.5] to vertical [0..1]
            db_norm = max(0.0, min(1.0, 0.58 * min(1.0, mag) + 0.42 * max(0.0, min(1.0, (mag - 1.0) / 3.0))))
            pts.extend([gx0 + t * gw, gy1 - db_norm * gh])
        # Soft translucent-style fill under the filter curve
        fill_poly = [gx0, gy1] + pts + [gx1, gy1]
        c.create_polygon(*fill_poly, fill=mix_hex(accent, self.pal["track"], 0.80), outline="")
        c.create_line(*pts, fill=accent, width=2.5)

        r_dot = 9
        px = (x0 + r_dot) + max(1.0, (x1 - x0) - 2 * r_dot) * nx
        py = (y1 - r_dot) - max(1.0, (y1 - y0 - 20) - 2 * r_dot) * ny
        c.create_line(px, y0 + 22, px, y1, fill=mix_hex(accent, self.pal["bg"], 0.6), width=1)
        c.create_oval(
            px - r_dot, py - r_dot, px + r_dot, py + r_dot,
            fill=accent, outline=self.pal["text"], width=2,
        )

        txt = f"{label_cut}: {format_zctrl_value(z_cut, fmt=fmt_cut)}  |  {label_res}: {format_zctrl_value(z_res, fmt=fmt_res)}"
        c.create_text(
            x0 + 8,
            y0 + 12,
            text=txt,
            fill=self.pal["text"],
            anchor="w",
            font=self.fit_font(txt, max(24, x1 - x0 - 16), 10, bold=True),
        )
        self.add_hitbox(
            x0,
            y0,
            x1,
            y1,
            "xy_pad",
            {"zx": z_cut, "zy": z_res, "x0": x0 + r_dot, "y0": y0 + 22, "x1": x1 - r_dot, "y1": y1 - r_dot},
        )

    def draw_xy_pad(
        self,
        x0,
        y0,
        x1,
        y1,
        zx,
        zy,
        label_x=None,
        label_y=None,
        accent=None,
        active_enc=False,
    ):
        """Interactive 2D XY pad (drag both axes, double-tap resets both)."""
        c = self.widget_canvas
        accent = accent or self.pal["accent"]
        nx = zctrl_norm(zx)
        ny = zctrl_norm(zy)

        c.create_rectangle(
            x0, y0, x1, y1,
            fill=self.pal["track"],
            outline=self._card_outline(active_enc, accent),
            width=1,
        )
        self._draw_active_bar(x0, y0, y1, active_enc, accent)
        for i in range(1, 4):
            gx = x0 + (x1 - x0) * i / 4.0
            gy = y0 + (y1 - y0) * i / 4.0
            c.create_line(gx, y0, gx, y1, fill=self.pal["grid"], width=1)
            c.create_line(x0, gy, x1, gy, fill=self.pal["grid"], width=1)

        r = 10
        px = (x0 + r) + max(1.0, (x1 - x0) - 2 * r) * nx
        py = (y1 - r) - max(1.0, (y1 - y0) - 2 * r) * ny
        c.create_line(px, y0, px, y1, fill=mix_hex(accent, self.pal["bg"], 0.6), width=1)
        c.create_line(x0, py, x1, py, fill=mix_hex(accent, self.pal["bg"], 0.6), width=1)
        c.create_oval(px - r, py - r, px + r, py + r, fill=accent, outline=self.pal["text"], width=2)

        lx = label_x or getattr(zx, "short_name", "X")
        ly = label_y or getattr(zy, "short_name", "Y")
        c.create_text(
            x0 + 8,
            y0 + 12,
            text=f"{lx}: {format_zctrl_value(zx)}  |  {ly}: {format_zctrl_value(zy)}",
            fill=self.pal["text"],
            anchor="w",
            font=self.fit_font(
                f"{lx}: {format_zctrl_value(zx)} | {ly}: {format_zctrl_value(zy)}",
                max(20, x1 - x0 - 16),
                10,
                bold=True,
            ),
        )
        self.add_hitbox(
            x0,
            y0,
            x1,
            y1,
            "xy_pad",
            {"zx": zx, "zy": zy, "x0": x0, "y0": y0, "x1": x1, "y1": y1},
        )

    # ------------------------------------------------------------------
    # Automatic Fallback Screen (Default Zynthian Touch Style)
    # ------------------------------------------------------------------

    def get_active_zctrls(self):
        """Return up to 4 zctrls bound to the current page."""
        ctrl = getattr(self, "zyngui_control", None)
        if ctrl is not None:
            zlist = getattr(ctrl, "zcontrollers", None)
            if zlist:
                return list(zlist[:4])
        if self.processor and self.active_page_title:
            zlist = self.processor.ctrl_screens_dict.get(self.active_page_title)
            if zlist:
                return list(zlist[:4])
        return []

    @classmethod
    def _is_waveform_enum(cls, zctrl):
        labels = getattr(zctrl, "labels", None) or []
        if not (3 <= len(labels) <= 8):
            return False
        hits = 0
        for lbl in labels:
            s = str(lbl).strip().lower()
            if any(k in s for k in ("sin", "tri", "saw", "ramp", "sqr", "sq", "pulse", "s&h", "sample", "noise", "rand")):
                hits += 1
        return hits >= max(2, int(len(labels) * 0.6))

    @staticmethod
    def _is_bipolar_numeric(zctrl):
        vmin = float(getattr(zctrl, "value_min", 0.0))
        vmax = float(getattr(zctrl, "value_max", 1.0))
        if vmin < 0.0 < vmax:
            return True
        txt = f"{getattr(zctrl, 'symbol', '')} {getattr(zctrl, 'name', '')}".lower()
        return any(k in txt for k in ("transpose", "detune", "pan", "balance", "tune"))

    def draw_auto_control(self, x0, y0, x1, y1, zctrl, accent=None, enc_idx=None, fmt=None):
        """Render a zctrl with the best-fitting visual control (toggle/wave/enum/bipolar/slider)."""
        kind = zctrl_kind(zctrl)
        if kind == "toggle":
            self.draw_toggle(x0, y0, x1, y1, zctrl, accent=accent, enc_idx=enc_idx)
        elif kind == "enum":
            if self._is_waveform_enum(zctrl):
                self.draw_wave_selector(x0, y0, x1, y1, zctrl, accent=accent, enc_idx=enc_idx)
            else:
                self.draw_enum(x0, y0, x1, y1, zctrl, accent=accent, enc_idx=enc_idx)
        elif self._is_bipolar_numeric(zctrl):
            vmin = float(getattr(zctrl, "value_min", 0.0))
            vmax = float(getattr(zctrl, "value_max", 1.0))
            center = (-vmin / (vmax - vmin)) if (vmin < 0.0 < vmax) else 0.5
            self.draw_bipolar_slider(
                x0, y0, x1, y1, zctrl, accent=accent, enc_idx=enc_idx, fmt=fmt, center=center
            )
        else:
            self.draw_slider(x0, y0, x1, y1, zctrl, accent=accent, enc_idx=enc_idx, fmt=fmt)

    def draw_control_grid(self, x0, y0, x1, y1, zctrls=None, accent=None, fmts=None):
        """Adaptive layout for 1..4 controllers with zero empty placeholder boxes."""
        raw = self.get_active_zctrls() if zctrls is None else list(zctrls[:4])
        items = [(idx, z) for idx, z in enumerate(raw) if z is not None]
        if not items:
            return
        accent = accent or self.pal["accent"]
        fmts = fmts or {}
        gap = 8
        n = len(items)
        w = max(40.0, x1 - x0)
        h = max(40.0, y1 - y0)

        if n == 1:
            idx, z = items[0]
            ch = min(h, 150.0)
            cy0 = y0 + (h - ch) * 0.5
            self.draw_auto_control(x0, cy0, x1, cy0 + ch, z, accent=accent, enc_idx=idx, fmt=fmts.get(idx))
            return

        if n == 2:
            ch = min(h, 160.0)
            cy0 = y0 + (h - ch) * 0.5
            cw = (w - gap) * 0.5
            for pos, (idx, z) in enumerate(items):
                cx0 = x0 + pos * (cw + gap)
                self.draw_auto_control(cx0, cy0, cx0 + cw, cy0 + ch, z, accent=accent, enc_idx=idx, fmt=fmts.get(idx))
            return

        if n == 3:
            cw = (w - gap) * 0.5
            ch = (h - gap) * 0.5
            for pos in range(2):
                idx, z = items[pos]
                cx0 = x0 + pos * (cw + gap)
                self.draw_auto_control(cx0, y0, cx0 + cw, y0 + ch, z, accent=accent, enc_idx=idx, fmt=fmts.get(idx))
            idx, z = items[2]
            self.draw_auto_control(x0, y0 + ch + gap, x1, y1, z, accent=accent, enc_idx=idx, fmt=fmts.get(idx))
            return

        # n == 4: classic 2x2 grid
        cw = (w - gap) * 0.5
        ch = (h - gap) * 0.5
        for pos, (idx, z) in enumerate(items):
            col = pos % 2
            row = pos // 2
            cx0 = x0 + col * (cw + gap)
            cy0 = y0 + row * (ch + gap)
            self.draw_auto_control(cx0, cy0, cx0 + cw, cy0 + ch, z, accent=accent, enc_idx=idx, fmt=fmts.get(idx))

    def focus_zctrl_page(self, zctrl):
        """Bind the 4 physical encoders to the subpage owning zctrl (within the current section)."""
        if zctrl is None or not (0 <= self.active_section_idx < len(self._sections)):
            return False
        if any(id(z) == id(zctrl) for z in self.get_active_zctrls()):
            return False
        sec = self._sections[self.active_section_idx]
        for sub in sec.subpages:
            if any(id(z) == id(zctrl) for z in sub.controls):
                self.select_page(sub.title)
                return True
        return False

    def draw_multi_quad_grid(self, x0, y0, x1, y1, subpages, accent=None, cols=2, fmts=None):
        """Render 2-3 subpages (8-12 controls) simultaneously; active quad shows encoder rail."""
        accent = accent or self.pal["accent"]
        fmts = fmts or {}
        entries = []
        for sub in subpages:
            if sub is None:
                continue
            is_act = (sub.title == self.active_page_title)
            for idx, z in enumerate(sub.controls):
                if z is not None:
                    entries.append((z, idx if is_act else None))
        n = len(entries)
        if n == 0:
            return
        cols = max(1, min(cols, n))
        rows = (n + cols - 1) // cols
        gap_x = 6.0
        gap_y = 4.0 if rows >= 5 else 6.0
        cw = (x1 - x0 - gap_x * (cols - 1)) / float(cols)
        ch = (y1 - y0 - gap_y * (rows - 1)) / float(rows)
        for pos, (z, enc_idx) in enumerate(entries):
            # Column-major for 2-column 8-control layouts (quad 1 left, quad 2 right)
            if cols == 2 and n == 8:
                col = pos // 4
                row = pos % 4
            else:
                row = pos // cols
                col = pos % cols
            cx0 = x0 + col * (cw + gap_x)
            cy0 = y0 + row * (ch + gap_y)
            sym = getattr(z, "symbol", "")
            self.draw_auto_control(
                cx0, cy0, cx0 + cw, cy0 + ch, z,
                accent=accent, enc_idx=enc_idx, fmt=fmts.get(sym),
            )

    def draw_group_bar(self, x0, y0, x1, y1, accent, items, gap=4):
        """Draw a full-width segmented tab bar: items = [(label, is_active, target_page_title), ...]."""
        c = self.widget_canvas
        accent = accent or self.pal["accent"]
        c.create_rectangle(x0, y0, x1, y1, fill=self.pal["track"], outline=self.pal["border"], width=1)
        n = max(1, len(items))
        bw = (x1 - x0 - 4 - gap * (n - 1)) / float(n)
        fsz = max(9, min(13, int((y1 - y0) * 0.33)))
        for i, (lbl, sel, page_title) in enumerate(items):
            bx0 = x0 + 2 + i * (bw + gap)
            bx1 = bx0 + bw
            if sel:
                c.create_rectangle(bx0, y0 + 2, bx1, y1 - 2, fill=self.pal["panel_hi"], outline=self.pal["border_hi"], width=1)
                c.create_rectangle(bx0 + 3, y1 - 4, bx1 - 3, y1 - 2, fill=accent, outline="")
            c.create_text(
                (bx0 + bx1) * 0.5, (y0 + y1) * 0.5, text=lbl,
                fill=self.pal["text"] if sel else self.pal["dim"],
                font=self.fit_font(lbl, max(10, bw - 6), fsz, bold=sel),
            )
            self.add_hitbox(bx0, y0, bx1, y1, "subpage", page_title)

    def draw_fallback_page(self, x0, y0, x1, y1, page_title=None, zctrls=None):
        """Render the More fallback section in standard 8-control Active-Quad pairs with tabs."""
        c = self.widget_canvas
        title = page_title or self.active_page_title or "Parameters"
        zctrls = self.get_active_zctrls() if zctrls is None else list(zctrls[:4])
        accent = self.pal["accent"]

        sub_h = self.subbar_height()
        sec = (
            self._sections[self.active_section_idx]
            if 0 <= self.active_section_idx < len(self._sections)
            else None
        )
        n_subs = len(sec.subpages) if sec else 0
        if sec and n_subs > 1:
            groups = [sec.subpages[i : i + 2] for i in range(0, n_subs, 2)]
            cur_g = min(len(groups) - 1, max(0, self.active_subpage_idx // 2))
            if len(groups) > 1:
                bar_items = []
                for gi, grp in enumerate(groups):
                    if len(grp) == 2:
                        g_lbl = f"{sec.title} {gi * 2 + 1}–{gi * 2 + 2}"
                    else:
                        g_lbl = grp[0].label or grp[0].title
                    bar_items.append((g_lbl, gi == cur_g, grp[0].title))
                self.draw_group_bar(x0, y0, x1, y0 + sub_h, accent, bar_items)
                by0 = y0 + sub_h + 6
            else:
                by0 = y0
            active_grp = groups[cur_g]
            if len(active_grp) == 2:
                self.draw_multi_quad_grid(x0, by0, x1, y1, active_grp, accent=accent, cols=2)
            else:
                self.draw_control_grid(x0, by0, x1, y1, zctrls=active_grp[0].controls, accent=accent)
            return

        c.create_rectangle(x0, y0, x1, y0 + sub_h, fill=self.pal["panel"], outline=self.pal["border"], width=1)
        c.create_text(
            (x0 + x1) * 0.5,
            y0 + sub_h * 0.5,
            text=title,
            fill=self.pal["text"],
            font=self.fit_font(title, max(40, x1 - x0 - 16), 11, bold=True),
        )
        self.draw_control_grid(x0, y0 + sub_h + 6, x1, y1, zctrls=zctrls, accent=accent)

    # ------------------------------------------------------------------
    # Touch Popup Picker Overlay (for steppers & long enums)
    # ------------------------------------------------------------------

    @staticmethod
    def _picker_grid_dims(n_items):
        if n_items <= 6:
            return 2, 3
        if n_items <= 12:
            return 3, 4
        return 4, 4

    def open_picker(self, title, items, current_idx, on_select, accent=None):
        """Open a touch-friendly paged grid overlay to pick an item by index."""
        items = [str(it) for it in (items or ())]
        if not items:
            return
        cur = max(0, min(len(items) - 1, int(current_idx or 0)))
        cols, rows = self._picker_grid_dims(len(items))
        per_page = cols * rows
        self._picker = {
            "title": str(title or "Select"),
            "items": items,
            "current_idx": cur,
            "on_select": on_select,
            "accent": accent or self.pal["accent"],
            "page": cur // per_page,
            "hover_idx": None,
        }
        self._last_snapshot = None
        self.redraw()

    def close_picker(self):
        if self._picker is None:
            return
        self._picker = None
        self._last_snapshot = None
        self.redraw()

    def _step_picker_page(self, delta):
        p = self._picker
        if p is None:
            return
        cols, rows = self._picker_grid_dims(len(p["items"]))
        per_page = cols * rows
        n_pages = max(1, (len(p["items"]) + per_page - 1) // per_page)
        p["page"] = (p["page"] + int(delta)) % n_pages
        self._last_snapshot = None
        self.redraw()

    def _draw_picker_overlay(self):
        p = self._picker
        if p is None:
            return
        c = self.widget_canvas
        w, h = float(self.width), float(self.height)
        accent = p["accent"]
        items = p["items"]
        cur = p["current_idx"]
        cols, rows = self._picker_grid_dims(len(items))
        per_page = cols * rows
        n_pages = max(1, (len(items) + per_page - 1) // per_page)
        page = max(0, min(n_pages - 1, p["page"]))
        p["page"] = page

        # Full-canvas backdrop (tap outside card closes picker)
        c.create_rectangle(0, 0, w, h, fill=self.pal["bg"], outline="")
        self.add_hitbox(0, 0, w, h, "picker_close", None)

        margin = 10.0
        px0, py0, px1, py1 = margin, margin, w - margin, h - margin
        c.create_rectangle(px0, py0, px1, py1, fill=self.pal["panel"], outline=accent, width=2)
        # Swallow taps inside card so only explicit buttons act
        self.add_hitbox(px0, py0, px1, py1, "picker_noop", None)

        hdr_h = max(38.0, min(46.0, (py1 - py0) * 0.14))
        c.create_rectangle(px0 + 1, py0 + 1, px1 - 1, py0 + hdr_h, fill=self.pal["track"], outline=self.pal["border"], width=1)

        close_w = 46.0
        bx_right = px1 - 6.0
        self.draw_pill(
            bx_right - close_w, py0 + 4.0, bx_right, py0 + hdr_h - 4.0,
            "✕", False, self.pal["border_hi"], "picker_close", None,
        )
        bx_right -= close_w + 6.0

        if n_pages > 1:
            nav_w = 40.0
            self.draw_pill(
                bx_right - nav_w, py0 + 4.0, bx_right, py0 + hdr_h - 4.0,
                "▶", False, accent, "picker_page", 1,
            )
            bx_right -= nav_w + 4.0
            pg_txt = f"{page + 1}/{n_pages}"
            pg_w = 44.0
            c.create_text(
                bx_right - pg_w * 0.5, py0 + hdr_h * 0.5,
                text=pg_txt, fill=self.pal["text_sub"],
                font=self.fit_font(pg_txt, pg_w, 11, bold=True),
            )
            bx_right -= pg_w + 4.0
            self.draw_pill(
                bx_right - nav_w, py0 + 4.0, bx_right, py0 + hdr_h - 4.0,
                "◀", False, accent, "picker_page", -1,
            )
            bx_right -= nav_w + 8.0

        title_max_w = max(40.0, bx_right - (px0 + 12.0))
        c.create_text(
            px0 + 12.0, py0 + hdr_h * 0.5,
            text=p["title"], fill=accent, anchor="w",
            font=self.fit_font(p["title"], title_max_w, 13, bold=True),
        )

        # Grid of option buttons
        gpad = 8.0
        gap = 6.0
        gx0, gy0 = px0 + gpad, py0 + hdr_h + gpad
        gx1, gy1 = px1 - gpad, py1 - gpad
        cw = (gx1 - gx0 - gap * (cols - 1)) / cols
        ch = (gy1 - gy0 - gap * (rows - 1)) / rows
        start = page * per_page
        end = min(len(items), start + per_page)
        hover = p.get("hover_idx")
        for slot, idx in enumerate(range(start, end)):
            r, col_i = divmod(slot, cols)
            ix0 = gx0 + col_i * (cw + gap)
            iy0 = gy0 + r * (ch + gap)
            ix1 = ix0 + cw
            iy1 = iy0 + ch
            is_hover = (idx == hover)
            is_cur = (idx == cur)
            if is_hover:
                fill = accent
                out = self.pal["text"]
                txt_col = "#11161f"
                bw = 2
            elif is_cur:
                fill = mix_hex(self.pal["panel_hi"], accent, 0.24)
                out = accent
                txt_col = self.pal["text"]
                bw = 2
            else:
                fill = self.pal["track"]
                out = self.pal["border"]
                txt_col = self.pal["text_sub"]
                bw = 1
            c.create_rectangle(ix0, iy0, ix1, iy1, fill=fill, outline=out, width=bw)
            lbl = items[idx]
            c.create_text(
                (ix0 + ix1) * 0.5, (iy0 + iy1) * 0.5,
                text=lbl,
                fill=txt_col,
                font=self.fit_font(lbl, max(16.0, cw - 10.0), 12 if rows <= 3 else 11, bold=(is_cur or is_hover)),
            )
            self.add_hitbox(ix0, iy0, ix1, iy1, "picker_item", idx)

    # ------------------------------------------------------------------
    # Frame Dispatch & Dirty Checking
    # ------------------------------------------------------------------

    def state_snapshot(self):
        """Return a hashable snapshot of visible state to skip idle redraws."""
        tracked = self._drawn_zctrls if self._drawn_zctrls else self.get_active_zctrls()
        vals = tuple(
            round(zctrl_norm(z), 4) for z in tracked
        )
        p = self._picker
        p_snap = (
            (p["title"], p["current_idx"], p["page"], len(p["items"]), p.get("hover_idx"))
            if p is not None
            else None
        )
        return (
            self.width,
            self.height,
            self.active_section_idx,
            self.active_subpage_idx,
            self.active_page_title,
            self.is_fallback_page,
            vals,
            p_snap,
            self._header_scroll,
            self._subbar_scroll,
        )

    def draw_custom_body(self, x0, y0, x1, y1):
        """Override in subclasses to render plugin-specific graphics & controls."""
        self.draw_fallback_page(x0, y0, x1, y1)

    def draw_frame(self):
        """Default full-frame renderer: header tabs + custom body or fallback."""
        w, h = self.width, self.height
        if w < 80 or h < 60:
            return
        pad = 6
        gap = 6
        hdr_h = self.header_height()
        if self._sections:
            self.draw_header_tabs(pad, pad, w - pad, pad + hdr_h, gap=gap)
            body_y0 = pad + hdr_h + gap
        else:
            body_y0 = pad

        if self.is_fallback_page:
            self.draw_fallback_page(pad, body_y0, w - pad, h - pad)
        else:
            self.draw_custom_body(pad, body_y0, w - pad, h - pad)

    def redraw(self):
        if self.width < 20 or self.height < 20:
            return
        self.hitboxes = []
        self._drawn_zctrls = []
        self.widget_canvas.begin_frame()
        try:
            self.draw_frame()
            if self._picker is not None:
                self._draw_picker_overlay()
        finally:
            self.widget_canvas.end_frame()

    # ------------------------------------------------------------------
    # Touch Gesture Handling (Drag + Double-Tap Reset)
    # ------------------------------------------------------------------

    def _find_hit(self, x, y):
        for hb in reversed(self.hitboxes):
            x0, y0, x1, y1, kind, payload = hb
            if x0 <= x <= x1 and y0 <= y <= y1:
                return kind, payload
        return None, None

    def _check_double_tap(self, tap_key):
        now = time.monotonic()
        is_dt = (
            tap_key is not None
            and tap_key == self._last_tap_key
            and (now - self._last_tap_time) <= DOUBLE_TAP_S
        )
        if is_dt:
            self._last_tap_key = None
            self._last_tap_time = 0.0
            return True
        self._last_tap_key = tap_key
        self._last_tap_time = now
        return False

    def _apply_drag(self, target, x, y):
        kind, payload = target
        if kind == "slider":
            z = payload["zctrl"]
            x0, x1 = payload["x0"], payload["x1"]
            norm = (x - x0) / max(1.0, x1 - x0)
            set_zctrl_norm(z, norm)
        elif kind == "vfader":
            z = payload["zctrl"]
            y0, y1 = payload["y0"], payload["y1"]
            norm = (y1 - y) / max(1.0, y1 - y0)
            set_zctrl_norm(z, norm)
        elif kind == "xy_pad":
            x0, y0, x1, y1 = payload["x0"], payload["y0"], payload["x1"], payload["y1"]
            nx = (x - x0) / max(1.0, x1 - x0)
            ny = (y1 - y) / max(1.0, y1 - y0)
            set_zctrl_norm(payload["zx"], nx)
            set_zctrl_norm(payload["zy"], ny)

    def on_custom_press(self, kind, payload, event):
        """Override in subclasses to handle custom hitbox kinds. Return True if handled."""
        return False

    def _on_press(self, event):
        kind, payload = self._find_hit(event.x, event.y)
        self._drag_target = None
        if kind is None:
            return

        if kind == "picker_noop":
            return

        if kind == "picker_close":
            self.close_picker()
            return

        if kind == "picker_page":
            self._step_picker_page(payload)
            return

        if kind == "picker_item":
            p = self._picker
            self._picker = None
            if p is not None and callable(p.get("on_select")):
                p["on_select"](int(payload))
            self._last_snapshot = None
            self.redraw()
            return

        if kind == "enum_pick":
            z = payload["zctrl"]
            labels = list(getattr(z, "labels", None) or [])
            cur_idx = 0
            if hasattr(z, "get_value2index"):
                try:
                    idx = z.get_value2index()
                    if idx is not None:
                        cur_idx = int(idx)
                except Exception:
                    cur_idx = 0
            self.open_picker(
                payload.get("label") or getattr(z, "short_name", None) or getattr(z, "name", "Select"),
                labels,
                cur_idx,
                lambda i, _z=z: zctrl_set_enum_index(_z, i),
                accent=payload.get("accent"),
            )
            if self._picker is not None:
                self._drag_target = ("picker_drag", (event.x, event.y, False))
            return

        if kind == "header_scroll":
            self._header_scroll = max(0, self._header_scroll + int(payload))
            self._last_snapshot = None
            self.redraw()
            return

        if kind == "subbar_scroll":
            self._subbar_scroll = max(0, self._subbar_scroll + int(payload))
            self._last_snapshot = None
            self.redraw()
            return

        if kind == "section_subpage_pick":
            if 0 <= self.active_section_idx < len(self._sections):
                sec = self._sections[self.active_section_idx]
                subs = sec.subpages
                if subs:
                    self.open_picker(
                        sec.title,
                        [s.label or s.title for s in subs],
                        self.active_subpage_idx,
                        lambda i, _subs=subs: self.select_page(_subs[i].title),
                    )
                    if self._picker is not None:
                        self._drag_target = ("picker_drag", (event.x, event.y, False))
            return

        if kind == "section":
            self._drag_target = ("section_scrub", None)
            self.select_section(payload, remember_subpage=True)
            return

        if kind == "subpage":
            self._drag_target = ("subpage_scrub", None)
            self.select_page(payload)
            self._last_snapshot = None
            self.redraw()
            return

        if kind == "section_step":
            if 0 <= self.active_section_idx < len(self._sections):
                subs = self._sections[self.active_section_idx].subpages
                if subs:
                    nxt = (self.active_subpage_idx + int(payload)) % len(subs)
                    self.select_page(subs[nxt].title)
                    self._last_snapshot = None
                    self.redraw()
            return

        if kind == "toggle":
            self.focus_zctrl_page(payload["zctrl"])
            zctrl_toggle(payload["zctrl"])
            self._last_snapshot = None
            self.redraw()
            return

        if kind == "enum_set":
            self.focus_zctrl_page(payload["zctrl"])
            zctrl_set_enum_index(payload["zctrl"], payload["index"])
            self._last_snapshot = None
            self.redraw()
            return

        if kind == "enum_step":
            self.focus_zctrl_page(payload["zctrl"])
            zctrl_step_enum(payload["zctrl"], step=payload["step"])
            self._last_snapshot = None
            self.redraw()
            return

        if kind == "enum_cycle":
            self.focus_zctrl_page(payload["zctrl"])
            mid = (payload["x0"] + payload["x1"]) * 0.5
            step = -1 if event.x < mid else 1
            zctrl_step_enum(payload["zctrl"], step=step)
            self._last_snapshot = None
            self.redraw()
            return

        if kind in ("slider", "vfader"):
            z = payload["zctrl"]
            self.focus_zctrl_page(z)
            if self._check_double_tap((kind, id(z))):
                reset_zctrl(z)
                self._last_snapshot = None
                self.redraw()
                return
            self._drag_target = (kind, payload)
            self._apply_drag(self._drag_target, event.x, event.y)
            self._last_snapshot = None
            self.redraw()
            return

        if kind == "xy_pad":
            zx, zy = payload["zx"], payload["zy"]
            self.focus_zctrl_page(zx)
            if self._check_double_tap(("xy_pad", id(zx), id(zy))):
                reset_zctrl(zx)
                reset_zctrl(zy)
                self._last_snapshot = None
                self.redraw()
                return
            self._drag_target = (kind, payload)
            self._apply_drag(self._drag_target, event.x, event.y)
            self._last_snapshot = None
            self.redraw()
            return

        was_picker_open = self._picker is not None
        if self.on_custom_press(kind, payload, event):
            if not was_picker_open and self._picker is not None:
                self._drag_target = ("picker_drag", (event.x, event.y, False))
            self._last_snapshot = None
            self.redraw()

    def _on_drag(self, event):
        if self._drag_target is None:
            return
        kind, payload = self._drag_target
        if kind == "picker_drag":
            if self._picker is None:
                self._drag_target = None
                return
            sx, sy, armed = payload
            if not armed and math.hypot(event.x - sx, event.y - sy) >= 12.0:
                armed = True
                self._drag_target = ("picker_drag", (sx, sy, True))
            if armed:
                new_hover = None
                for hx0, hy0, hx1, hy1, hk, hp in reversed(self.hitboxes):
                    if hk == "picker_item" and hx0 <= event.x <= hx1 and hy0 <= event.y <= hy1:
                        new_hover = int(hp)
                        break
                if new_hover != self._picker.get("hover_idx"):
                    self._picker["hover_idx"] = new_hover
                    self._last_snapshot = None
                    self.redraw()
            return
        if kind == "section_scrub":
            for hx0, _, hx1, _, hk, hp in self.hitboxes:
                if hk == "section" and hx0 <= event.x <= hx1:
                    if hp != self.active_section_idx:
                        self.select_section(hp, remember_subpage=True)
                    break
            return
        if kind == "subpage_scrub":
            for hx0, _, hx1, _, hk, hp in self.hitboxes:
                if hk == "subpage" and hx0 <= event.x <= hx1:
                    if hp != self.active_page_title:
                        self.select_page(hp)
                        self._last_snapshot = None
                        self.redraw()
                    break
            return
        self._apply_drag(self._drag_target, event.x, event.y)
        self._last_snapshot = None
        self.redraw()

    def _on_release(self, event):
        target = self._drag_target
        self._drag_target = None
        if target is not None and target[0] == "picker_drag":
            _, _, armed = target[1]
            p = self._picker
            if armed and p is not None and p.get("hover_idx") is not None:
                idx = int(p["hover_idx"])
                self._picker = None
                if callable(p.get("on_select")):
                    p["on_select"](idx)
                self._last_snapshot = None
                self.redraw()
