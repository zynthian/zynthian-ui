"""Headless unit tests for zyngui.zynthian_widget_touch."""

from collections import Counter
import importlib.util
from pathlib import Path
import sys
import types
import unittest

ROOT = Path(__file__).resolve().parents[1]


class FakeFrame:
    def __init__(self, *args, **kwargs):
        pass

    def __getattr__(self, name):
        return lambda *args, **kwargs: None

    def destroy(self):
        pass


class FakeCanvas(FakeFrame):
    def __init__(self, *args, **kwargs):
        self.items = {}
        self.calls = Counter()

    def _create(self, kind, coords, options):
        self.calls["create"] += 1
        item = len(self.items) + 1
        self.items[item] = [kind, coords, dict(options)]
        return item

    def coords(self, item, *coords):
        self.calls["coords"] += 1
        self.items[item][1] = coords

    def itemconfigure(self, item, **kwargs):
        self.calls["configure"] += 1
        self.items[item][2].update(kwargs)

    def tag_raise(self, item):
        self.calls["raise"] += 1


for _kind in ("rectangle", "text", "line", "oval", "polygon", "arc"):
    def _mk(self, *args, _kind=_kind, **kwargs):
        return self._create(_kind, args, kwargs)
    setattr(FakeCanvas, "create_" + _kind, _mk)


class FakeFont:
    def __init__(self, *args, **kwargs):
        self.size = kwargs.get("size", 10)

    def measure(self, text):
        return len(str(text)) * self.size * 0.6


class FakeZCtrl:
    def __init__(
        self,
        symbol,
        name=None,
        value=0.5,
        vmin=0.0,
        vmax=1.0,
        default=0.5,
        is_integer=False,
        is_toggle=False,
        labels=None,
        ticks=None,
    ):
        self.symbol = symbol
        self.name = name or symbol
        self.short_name = self.name
        self.value = value
        self.value_min = vmin
        self.value_max = vmax
        self.value_default = default
        self.is_integer = is_integer
        self.is_toggle = is_toggle
        self.labels = labels
        self.ticks = ticks

    def set_value(self, val, send=True):
        self.value = val

    def reset_value(self):
        self.value = self.value_default

    def get_value2index(self):
        if self.ticks:
            best = 0
            best_d = abs(self.value - self.ticks[0])
            for i, t in enumerate(self.ticks):
                d = abs(self.value - t)
                if d < best_d:
                    best, best_d = i, d
            return best
        if self.labels:
            return max(0, min(len(self.labels) - 1, int(round(self.value))))
        return 0

    def get_value2label(self):
        if self.labels:
            return self.labels[self.get_value2index()]
        return ""


class FakeEngine:
    def __init__(self):
        self.custom_gui_allow = True

    def get_custom_gui_allow(self):
        return self.custom_gui_allow

    def get_monitors_dict(self):
        return {}


class FakeProcessor:
    def __init__(self, controllers_dict, ctrl_screens_dict):
        self.id = 1
        self.engine = FakeEngine()
        self.controllers_dict = controllers_dict
        self.ctrl_screens_dict = dict(ctrl_screens_dict)
        self.current_screen_index = 0


class FakeControlView:
    def __init__(self, processor):
        self.main_frame = FakeFrame()
        self.wide = True
        self.layout = {"rows": 4}
        self.shown = True
        self.alt_mode = False
        self.processor = processor
        self.list_data = []
        self.zcontrollers = []
        self.fill_list_calls = 0
        self.fill_list()

    def get_current_processor(self):
        return self.processor

    def get_alt_mode(self):
        return self.alt_mode

    def fill_list(self):
        self.fill_list_calls += 1
        self.list_data = []
        for idx, (title, ctrls) in enumerate(self.processor.ctrl_screens_dict.items()):
            self.list_data.append((0, idx, title, self.processor, idx))
        self.select(min(self.processor.current_screen_index, max(0, len(self.list_data) - 1)))

    def select(self, index):
        if not self.list_data:
            return
        index = max(0, min(len(self.list_data) - 1, index))
        row = self.list_data[index]
        self.processor.current_screen_index = row[4]
        self.zcontrollers = list(self.processor.ctrl_screens_dict.get(row[2], []))


_FAKED_MODULES = ("tkinter", "tkinter.font", "zyngui", "zyngui.zynthian_gui_config",
                  "zyngui.zynthian_widget_base", "zyngui.zynthian_widget_touch")


def _install_fake_tk_and_base():
    tk_mod = types.ModuleType("tkinter")
    tk_mod.Frame = FakeFrame
    tk_mod.Canvas = FakeCanvas
    tk_mod.LAST = "last"
    tk_font = types.ModuleType("tkinter.font")
    tk_font.Font = FakeFont
    tk_mod.font = tk_font

    zyngui_pkg = types.ModuleType("zyngui")
    cfg = types.ModuleType("zyngui.zynthian_gui_config")
    cfg.color_bg = "#0d0e12"
    cfg.color_panel_bg = "#1b1c22"
    cfg.color_panel_hl = "#252730"
    cfg.color_off = "#333644"
    cfg.color_on = "#4dabf7"
    cfg.color_hl = "#4dabf7"
    cfg.color_tx = "#f1f3f5"
    cfg.color_tx_off = "#808496"
    cfg.color_warn = "#ffd43b"
    cfg.color_error = "#ff6b6b"
    cfg.font_family = "Audiowide"
    cfg.zyngui = types.SimpleNamespace(alt_mode=False)

    sys.modules["tkinter"] = tk_mod
    sys.modules["tkinter.font"] = tk_font
    sys.modules["zyngui"] = zyngui_pkg
    sys.modules["zyngui.zynthian_gui_config"] = cfg
    zyngui_pkg.zynthian_gui_config = cfg

    # Load real zyngui/zynthian_widget_base.py from this repo!
    base_spec = importlib.util.spec_from_file_location(
        "zyngui.zynthian_widget_base", ROOT / "zyngui" / "zynthian_widget_base.py"
    )
    base_mod = importlib.util.module_from_spec(base_spec)
    sys.modules["zyngui.zynthian_widget_base"] = base_mod
    base_spec.loader.exec_module(base_mod)
    zyngui_pkg.zynthian_widget_base = base_mod

    touch_spec = importlib.util.spec_from_file_location(
        "zyngui.zynthian_widget_touch", ROOT / "zyngui" / "zynthian_widget_touch.py"
    )
    touch_mod = importlib.util.module_from_spec(touch_spec)
    sys.modules["zyngui.zynthian_widget_touch"] = touch_mod
    touch_spec.loader.exec_module(touch_mod)
    return touch_mod


class WidgetTouchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # The fakes replace real modules in sys.modules: give them back afterwards, or the tests running after
        # this class (e.g. tests/unit, which import zyngui.zynthian_gui_config inside the test) get the fake ones.
        cls._saved_modules = {name: sys.modules.get(name) for name in _FAKED_MODULES}
        cls.mod = _install_fake_tk_and_base()

    @classmethod
    def tearDownClass(cls):
        for name, module in cls._saved_modules.items():
            if module is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = module

    def _make_widget(self):
        cdict = {
            "cutoff": FakeZCtrl("cutoff", "Cutoff", value=0.7, default=1.0),
            "res": FakeZCtrl("res", "Resonance", value=0.2, default=0.0),
            "drive": FakeZCtrl("drive", "Drive", value=0.4, default=0.0),
            "mix": FakeZCtrl("mix", "Mix", value=1.0, default=1.0),
            "bypass": FakeZCtrl("bypass", "Bypass", value=0, is_toggle=True, labels=["Off", "On"], ticks=[0, 1]),
            "mode": FakeZCtrl("mode", "Mode", value=0, labels=["LP", "BP", "HP"], ticks=[0, 1, 2]),
            "extra_a": FakeZCtrl("extra_a", "Extra A", value=0.3, default=0.5),
            "extra_b": FakeZCtrl("extra_b", "Extra B", value=0, is_toggle=True, labels=["Off", "On"], ticks=[0, 1]),
        }
        raw_screens = {
            "Main": [cdict["cutoff"], cdict["res"], cdict["drive"], cdict["mix"]],
            "Options": [cdict["bypass"], cdict["mode"], cdict["extra_a"], cdict["extra_b"]],
        }
        proc = FakeProcessor(cdict, raw_screens)
        ctrl = FakeControlView(proc)
        w = self.mod.ZynthianTouchWidget(ctrl)
        w.width, w.height = 640, 400
        w.set_processor(proc)
        w.set_touch_sections([
            self.mod.TouchSection("Filter", "#ff922b", [
                self.mod.TouchSubpage("Filter: Main", [cdict["cutoff"], cdict["res"], cdict["drive"], cdict["mix"]]),
                self.mod.TouchSubpage("Filter: Mode", [cdict["bypass"], cdict["mode"]]),
            ]),
        ])
        w.show()
        w.redraw()
        return proc, ctrl, w

    def test_idle_redraw_zero_tk_calls(self):
        _, _, w = self._make_widget()
        before = dict(w.widget_canvas.calls)
        w.redraw()
        self.assertEqual(before, dict(w.widget_canvas.calls))

    def test_set_processor_same_instance_does_not_refill_list(self):
        proc, ctrl, w = self._make_widget()
        fills_before = ctrl.fill_list_calls
        # Host calls set_processor() on every page switch
        ctrl.select(1)
        w.set_processor(proc)
        self.assertEqual(ctrl.fill_list_calls, fills_before)
        self.assertEqual(w.active_subpage_idx, 1)

    def test_deduplication_and_fallback_controls(self):
        proc, _, w = self._make_widget()
        self.assertEqual(len(w._sections), 2)
        self.assertEqual(w._sections[1].title, "More")
        self.assertTrue(w._sections[1].is_fallback)
        extra_syms = {z.symbol for s in w._sections[1].subpages for z in s.controls}
        self.assertEqual(extra_syms, {"extra_a", "extra_b"})

        w.select_section(1)
        self.assertTrue(w.is_fallback_page)
        kinds = {hb[4] for hb in w.hitboxes}
        self.assertIn("slider", kinds)
        self.assertIn("toggle", kinds)

        # Toggle extra_b via touch
        hb = [h for h in w.hitboxes if h[4] == "toggle" and h[5]["zctrl"].symbol == "extra_b"][0]
        w._on_press(types.SimpleNamespace(x=(hb[0] + hb[2]) * 0.5, y=(hb[1] + hb[3]) * 0.5))
        self.assertEqual(proc.controllers_dict["extra_b"].value, 1)

    def test_zynthianic_navigation(self):
        _, ctrl, w = self._make_widget()
        self.assertFalse(w.cuia_arrow_up())
        self.assertFalse(w.cuia_arrow_down())
        self.assertFalse(w.cuia_arrow_left())
        self.assertFalse(w.cuia_arrow_right())

        self.assertTrue(w.cuia_arrow_down(["B"]))
        self.assertEqual(w.active_section_idx, 1)
        self.assertTrue(w.cuia_arrow_up(["B"]))
        self.assertEqual(w.active_section_idx, 0)

        ctrl.alt_mode = True
        self.assertTrue(w.cuia_arrow_right())
        self.assertEqual(w.active_section_idx, 1)
        self.assertTrue(w.cuia_arrow_left())
        self.assertEqual(w.active_section_idx, 0)

    def test_disable_custom_gui_restores_screens(self):
        proc, ctrl, w = self._make_widget()
        orig = list(w._original_screens.keys())
        proc.engine.custom_gui_allow = False
        w.hide()
        self.assertEqual(list(proc.ctrl_screens_dict.keys()), orig)
        proc.engine.custom_gui_allow = True
        w.show()
        self.assertEqual(list(proc.ctrl_screens_dict.keys()), w._page_order)
        w.destroy()
        self.assertEqual(list(proc.ctrl_screens_dict.keys()), orig)

    def test_choosing_another_widget_restores_screens(self):
        """Several widgets for a plugin: the pages of the widget that is no longer chosen must not stay"""
        proc, ctrl, w = self._make_widget()
        w.zyngui_module_path = "/widgets/mine.py"
        orig = list(w._original_screens.keys())
        proc.engine.custom_gui_fpath = "/widgets/mine.py"
        w.hide()
        self.assertEqual(list(proc.ctrl_screens_dict.keys()), w._page_order)  # Still the one in use
        w.show()
        proc.engine.custom_gui_fpath = "/widgets/other.py"                    # The user chose another widget
        w.hide()
        self.assertEqual(list(proc.ctrl_screens_dict.keys()), orig)
        w.show()                                                              # Not shown again by the control view...
        self.assertEqual(list(proc.ctrl_screens_dict.keys()), orig)           # ...but it would not take the pages back
        proc.engine.custom_gui_fpath = "/widgets/mine.py"                     # Chosen again
        w.show()
        self.assertEqual(list(proc.ctrl_screens_dict.keys()), w._page_order)

    def test_tab_scrubbing_and_overflow_arrows(self):
        _, _, w = self._make_widget()
        # 1. Press on section 0, drag right to section 1 without releasing -> switches section
        sec_hbs = [hb for hb in w.hitboxes if hb[4] == "section"]
        self.assertEqual(len(sec_hbs), 2)
        h0, h1 = sec_hbs[0], sec_hbs[1]
        w._on_press(types.SimpleNamespace(x=(h0[0] + h0[2]) * 0.5, y=(h0[1] + h0[3]) * 0.5))
        self.assertEqual(w.active_section_idx, 0)
        w._on_drag(types.SimpleNamespace(x=(h1[0] + h1[2]) * 0.5, y=(h1[1] + h1[3]) * 0.5))
        self.assertEqual(w.active_section_idx, 1)
        w._on_release(types.SimpleNamespace(x=(h1[0] + h1[2]) * 0.5, y=(h1[1] + h1[3]) * 0.5))

        # 2. Narrow width with many sections -> overflow scroll arrows appear and scroll
        z = list(w.processor.controllers_dict.values())[0]
        many = [
            self.mod.TouchSection(f"S{i}", "", [self.mod.TouchSubpage(f"S{i}: P1", "P1", [z])])
            for i in range(12)
        ]
        w.width = 320
        w.set_touch_sections(many, include_remaining=False, refresh_host=True)
        w.redraw()
        scroll_r = [hb for hb in w.hitboxes if hb[4] == "header_scroll" and hb[5] > 0]
        self.assertEqual(len(scroll_r), 1)
        w._on_press(types.SimpleNamespace(x=(scroll_r[0][0] + scroll_r[0][2]) * 0.5, y=(scroll_r[0][1] + scroll_r[0][3]) * 0.5))
        self.assertGreater(w._header_scroll, 0)


if __name__ == "__main__":
    unittest.main()
