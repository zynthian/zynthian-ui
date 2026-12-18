"""The touch knob's Knob Bar (Admin > UI "Knob Bar", ZYNTHIAN_UI_KNOB_BAR = off | on).

The real controller widget, placed on a real Tk window the size of a display, driven by real pointer events, over a
real zynthian_controller: per mode, whether the bar shows, where it stands (across the main area, beside the knob,
never over it), the value mapped from the finger's x along the bar, ticked steps, a reversed ticked control, the
controls that keep their tap and drag (toggle, trigger, path), fine (alt) mode, the long press still sending the 'L'
knob-switch in both modes, and the bar's scale: marks, figures (thinned so none overlaps) and the value's needle.
Skipped without a display; run with ``./run_tests.sh gui`` (xvfb) or in CI.
"""

from unittest import mock

import pytest

from zyngine.zynthian_controller import zynthian_controller

pytestmark = pytest.mark.gui

SCREEN = (800, 480)  # a 5in display; the 7in one is in SCREENS
SCREENS = {"5in": (800, 480), "7in": (1024, 600)}
BUTTON1 = 0x100  # Button1Mask: a motion with the first button held


def knob_rect(screen):
    """The knob as a control screen lays it out: the right column, second row."""
    w, h = screen
    return (3 * w // 4, h // 4, w // 4, h // 4)  # x, y, width, height


@pytest.fixture
def screen():
    return SCREEN


@pytest.fixture
def tk_root(screen):
    import tkinter
    root = tkinter.Tk()
    root.geometry(f"{screen[0]}x{screen[1]}+0+0")
    yield root
    root.destroy()


@pytest.fixture
def config(monkeypatch, screen):
    from zyngui import zynthian_gui_config
    gui = mock.MagicMock()
    gui.get_alt_mode.return_value = False
    gui.chain_manager.get_midi_learn_from_zctrl.return_value = None
    monkeypatch.setattr(zynthian_gui_config, "zyngui", gui)
    monkeypatch.setattr(zynthian_gui_config, "layout", {"ctrl_orientation": "horizontal"}, raising=False)
    monkeypatch.setattr(zynthian_gui_config, "num_zynpots", 0, raising=False)
    monkeypatch.setattr(zynthian_gui_config, "font_family", "sans", raising=False)
    monkeypatch.setattr(zynthian_gui_config, "font_size", screen[0] // 40, raising=False)
    monkeypatch.setattr(zynthian_gui_config, "display_width", screen[0], raising=False)
    monkeypatch.setattr(zynthian_gui_config, "display_height", screen[1], raising=False)
    monkeypatch.setattr(zynthian_gui_config, "main_x", 0, raising=False)
    monkeypatch.setattr(zynthian_gui_config, "main_y", 0, raising=False)
    monkeypatch.setattr(zynthian_gui_config, "screen_width", screen[0], raising=False)
    monkeypatch.setattr(zynthian_gui_config, "screen_height", screen[1], raising=False)
    monkeypatch.setattr(zynthian_gui_config, "zynswitch_long_seconds", 2.0)
    monkeypatch.setattr(zynthian_gui_config, "zynswitch_bold_seconds", 0.3)
    monkeypatch.setattr(zynthian_gui_config, "knob_bar", "on")
    return zynthian_gui_config


class Knob:
    """A controller widget where a control screen puts one, its long-press timer recorded instead of run by Tk."""

    def __init__(self, root, config, zctrl, screen=SCREEN):
        from zyngui.zynthian_gui_controller import zynthian_gui_controller

        timers = self.timers = []

        class Touch(zynthian_gui_controller):
            def after(self, ms, func=None, *args):
                timers.append([ms, func])
                return len(timers)

            def after_cancel(self, ident):
                timers[ident - 1][1] = None

        self.root, self.config, self.zctrl, self.screen = root, config, zctrl, screen
        self.rect = knob_rect(screen)
        self.widget = Touch(0, root, zctrl)
        x, y, w, h = self.rect
        self.widget.place(x=x, y=y, width=w, height=h)
        root.update()
        self.widget.config(zctrl)
        self.widget.pixels_per_div = 5
        self.t = 0

    def push(self, x, y=50):
        self.t += 1000
        self.widget.event_generate("<ButtonPress-1>", x=x, y=y, time=self.t)

    def move(self, x, y=50):
        self.t += 200  # past the 100 ms debounce of the first touch
        self.widget.event_generate("<Motion>", x=x, y=y, time=self.t, state=BUTTON1)

    def release(self, x, y=50, after=200):
        self.t += after
        self.widget.event_generate("<ButtonRelease-1>", x=x, y=y, time=self.t, state=BUTTON1)

    def drag(self, *xs, release=True):
        self.push(xs[0])
        for x in xs[1:]:
            self.move(x)
        if release:
            self.release(xs[-1])

    def open(self):
        """Press and drag sideways a little: the bar shows; returns its geometry."""
        self.drag(50, 70, release=False)
        self.root.update()
        return self.widget.knob_bar_geom

    def x_at(self, frac):
        """The knob's own x of the point <frac> along the bar (the bar must be shown)."""
        g = self.widget.knob_bar_geom
        return round(g['x'] - g['kx'] + g['x0'] + frac * (g['x1'] - g['x0']))

    def drag_to(self, frac):
        """A whole drag that ends <frac> along the bar."""
        self.open()
        x = self.x_at(frac)
        self.move(x)
        self.release(x)

    def overlay(self):
        return self.widget.knob_bar_canvas

    def shown(self):
        c = self.overlay()
        return c is not None and bool(c.place_info())

    def figures(self):
        c = self.overlay()
        return {c.itemcget(i, "text"): c.coords(i)[0] for i in c.find_withtag("figure")}

    def marks(self, kind):
        c = self.overlay()
        return [c.coords(i)[0] for i in c.find_withtag(kind)]

    def needle_x(self):
        return self.overlay().coords("needle")[0]


def control(**options):
    z = zynthian_controller(None, "cutoff", {"name": "Cutoff", **options})
    z.nudge = mock.Mock(wraps=z.nudge)
    z.set_value = mock.Mock(wraps=z.set_value)
    return z


def ticked(ticks, labels=None):
    return control(ticks=ticks, labels=labels or [str(t) for t in ticks], value=ticks[0])


def knob(tk_root, config, zctrl, screen=SCREEN):
    return Knob(tk_root, config, zctrl, screen)


def overlaps(a, b):
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


# ---- Knob Bar on: where the bar stands

def test_the_bar_shows_while_dragging_sideways_and_goes_on_release(tk_root, config):
    k = knob(tk_root, config, control(value_min=0.0, value_max=1.0, value=0.25))
    k.drag(20, 60, release=False)
    assert k.shown()
    canvas = k.overlay()
    k.release(60)
    assert not k.shown()
    k.drag(20, 60, release=False)
    assert k.overlay() is canvas  # made once, reused by the next drag


def test_the_bar_spans_the_main_area_and_leaves_the_knob_visible(tk_root, config):
    k = knob(tk_root, config, control(value_min=0.0, value_max=1.0, value=0.25))
    k.open()
    c = k.overlay()
    x, y, w, h = c.winfo_x(), c.winfo_y(), c.winfo_width(), c.winfo_height()
    assert w >= 0.8 * SCREEN[0], "across the main area, not the knob's width"
    assert h >= 0.15 * SCREEN[1], "tall enough for a finger and its figures"
    assert 0 <= x and x + w <= SCREEN[0] and 0 <= y and y + h <= SCREEN[1]
    kx, ky, kw, kh = k.rect
    assert not overlaps((x, y, x + w, y + h), (kx, ky, kx + kw, ky + kh)), "the dragged knob stays in sight"


def test_a_knob_low_on_the_screen_gets_the_bar_above_it(tk_root, config):
    k = knob(tk_root, config, control(value_min=0.0, value_max=1.0, value=0.25))
    k.widget.place(x=600, y=360, width=200, height=120)
    tk_root.update()
    k.open()
    c = k.overlay()
    assert c.winfo_y() + c.winfo_height() <= 360


# ---- the value

def test_the_value_follows_the_fingers_x_along_the_bar(tk_root, config):
    z = control(value_min=-10.0, value_max=10.0, value=0.0, is_integer=False)
    k = knob(tk_root, config, z)
    for frac, value in ((0, -10.0), (0.25, -5.0), (0.75, 5.0), (1, 10.0), (1.5, 10.0), (-0.5, -10.0)):
        k.drag_to(frac)
        assert z.value == pytest.approx(value, abs=20 / 700), f"frac={frac}"  # a pixel of the bar
    z.nudge.assert_not_called()  # the bar sets the value, nothing nudges it


def test_the_needle_and_the_fill_stand_where_the_value_does(tk_root, config):
    z = control(value_min=0.0, value_max=1.0, value=0.25, is_integer=False)
    k = knob(tk_root, config, z)
    g = k.open()
    k.move(k.x_at(0.5))
    fill = k.overlay().coords("fill")
    vx = g['x0'] + k.widget.knob_bar_fraction() * (g['x1'] - g['x0'])
    assert k.widget.knob_bar_fraction() == pytest.approx(0.5, abs=0.01)
    assert k.needle_x() == pytest.approx(vx)
    assert fill[0] == pytest.approx(g['x0']) and fill[2] == pytest.approx(vx)
    assert k.overlay().itemcget("readout", "text") == k.widget.value_print


def test_the_needle_of_a_log_control_stands_at_its_value_on_the_log_scale(tk_root, config):
    z = control(value_min=20.0, value_max=20000.0, value=20.0, is_logarithmic=True, is_integer=False)
    k = knob(tk_root, config, z)
    k.open()
    figures = k.figures()
    z.set_value(10000.0)
    k.widget.knob_bar_draw()
    assert k.needle_x() == pytest.approx(figures["10k"], abs=1.5), "10k on the needle, 10k under it"


def test_alt_mode_is_fine_and_does_not_jump(tk_root, config):
    config.zyngui.get_alt_mode.return_value = True
    z = control(value_min=0.0, value_max=1.0, value=0.5, is_integer=False)
    k = knob(tk_root, config, z)
    g = k.open()
    assert z.value == pytest.approx(0.5)  # the bar shows where the value is, not where the finger is
    k.move(70 + 40)
    assert z.value == pytest.approx(0.5 + 0.1 * 40 / (g['x1'] - g['x0']))


def test_a_ticked_control_steps_and_reaches_both_ends(tk_root, config):
    z = ticked([0, 1, 2, 3])
    k = knob(tk_root, config, z)
    seen = []
    for frac in (0, 0.4, 0.6, 1):
        k.drag_to(frac)
        seen.append(z.value)
    assert seen == [0, 1, 2, 3]


def test_a_reversed_ticked_control_still_goes_up_to_the_right(tk_root, config):
    z = ticked([3, 2, 1, 0])
    assert z.range_reversed
    k = knob(tk_root, config, z)
    seen = []
    for frac in (0, 0.5, 1):
        k.drag_to(frac)
        seen.append(z.value)
    assert seen == [0, 2, 3]  # the right end is value_max, as the old drag's negated nudge had it
    z.nudge.assert_not_called()


# ---- the scale

def assert_on_majors(k):
    majors = k.marks("major")
    for text, x in k.figures().items():
        assert any(abs(x - m) < 0.5 for m in majors), f"figure {text!r} is not on a major mark"


def test_a_linear_scale_has_marks_and_figures_on_its_majors(tk_root, config):
    k = knob(tk_root, config, control(value_min=0, value_max=127, value=64))
    g = k.open()
    figures = k.figures()
    assert {"0", "127"} <= set(figures), "both ends are printed"
    assert len(figures) >= 4
    assert len(k.marks("minor")) > len(k.marks("major")), "minors between the majors"
    assert_on_majors(k)
    assert figures["0"] == pytest.approx(g['x0']) and figures["127"] == pytest.approx(g['x1'])


def test_a_log_scale_puts_its_decades_at_log_positions(tk_root, config):
    z = control(value_min=20.0, value_max=20000.0, value=1000.0, is_logarithmic=True, is_integer=False)
    k = knob(tk_root, config, z)
    g = k.open()
    figures = k.figures()
    assert {"20", "1k", "10k", "20k"} <= set(figures)
    length = g['x1'] - g['x0']
    for text, v in (("1k", 1000.0), ("10k", 10000.0)):
        assert figures[text] == pytest.approx(g['x0'] + k.widget.knob_bar_position(v) * length)
        assert abs(figures[text] - (g['x0'] + (v - 20) / 19980 * length)) > 20, "not a linear position"
    assert_on_majors(k)


def test_an_enumerated_control_shows_its_labels(tk_root, config):
    names = ["Sine", "Triangle", "Saw", "Square", "Noise"]
    k = knob(tk_root, config, ticked([0, 1, 2, 3, 4], names))
    g = k.open()
    figures = k.figures()
    assert set(figures) == set(names)
    for i, name in enumerate(names):
        assert figures[name] == pytest.approx(g['x0'] + i / 4 * (g['x1'] - g['x0']))


def test_a_long_enumeration_is_thinned_to_what_fits(tk_root, config):
    names = [f"Preset {i}" for i in range(128)]
    k = knob(tk_root, config, ticked(list(range(128)), names))
    k.open()
    figures = k.figures()
    assert {"Preset 0", "Preset 127"} <= set(figures), "the ends first"
    assert 3 <= len(figures) < 128
    assert_on_majors(k)


def test_a_range_across_zero_is_signed_with_0_as_the_accent(tk_root, config):
    k = knob(tk_root, config, control(value_min=-24.0, value_max=24.0, value=0.0, is_integer=False))
    k.open()
    figures = k.figures()
    assert any(f.startswith("+") for f in figures) and any(f.startswith("-") for f in figures)
    c = k.overlay()
    zero = [i for i in c.find_withtag("figure") if float(c.itemcget(i, "text")) == 0]
    assert len(zero) == 1 and c.itemcget(zero[0], "fill") == config.color_hl


CONTROLS = {
    "linear": dict(value_min=0.0, value_max=1.0, value=0.5, is_integer=False),
    "integer": dict(value_min=0, value_max=127, value=64),
    "log": dict(value_min=20.0, value_max=20000.0, value=1000.0, is_logarithmic=True, is_integer=False),
    "bipolar": dict(value_min=-60.0, value_max=12.0, value=0.0, is_integer=False),
    "enumerated": dict(ticks=list(range(40)), labels=[f"Wave {i}" for i in range(40)], value=0),
}


@pytest.mark.parametrize("screen", SCREENS.values(), ids=SCREENS.keys())
@pytest.mark.parametrize("kind", CONTROLS)
def test_figures_never_overlap(tk_root, config, screen, kind):
    k = knob(tk_root, config, control(**CONTROLS[kind]), screen)
    k.open()
    c = k.overlay()
    boxes = [c.bbox(i) for i in c.find_withtag("figure")]
    assert len(boxes) >= 3
    for i, a in enumerate(boxes):
        assert a[0] >= 0 and a[2] <= c.winfo_width() and a[3] <= c.winfo_height(), f"figure {i} off the bar"
        for b in boxes[i + 1:]:
            assert not overlaps(a, b), f"{a} overlaps {b}"


# ---- what keeps its old drag

@pytest.mark.parametrize("kind", ["is_toggle", "is_trigger", "is_path"])
def test_toggle_trigger_and_path_keep_their_drag(tk_root, config, kind):
    z = control(**{kind: True}, value_min=0, value_max=1, value=0)
    z.nudge = mock.Mock(return_value=True)
    k = knob(tk_root, config, z)
    k.drag(20, 120)
    assert k.overlay() is None, "no bar"
    assert z.nudge.called, "the old x drag nudges it"


def test_a_tap_still_toggles(tk_root, config):
    z = control(is_toggle=True, value_min=0, value_max=1, value=0)
    z.toggle = mock.Mock()
    k = knob(tk_root, config, z)
    k.push(50)
    k.release(50, after=100)
    z.toggle.assert_called_once()


def test_a_drag_down_the_knob_is_untouched(tk_root, config):
    z = control(value_min=0.0, value_max=1.0, value=0.25)
    k = knob(tk_root, config, z)
    k.push(50, 80)
    k.move(50, 20)
    assert k.overlay() is None
    assert z.nudge.called


def test_long_press_sends_L(tk_root, config):
    k = knob(tk_root, config, control(value_min=0.0, value_max=1.0, value=0.25))
    k.push(50)
    ms, func = k.timers[0]
    assert ms == 2000
    func()
    config.zyngui.cuia_v5_zynpot_switch.assert_called_once_with((0, 'L'))
    assert k.overlay() is None


def test_a_drag_cancels_the_long_press(tk_root, config):
    k = knob(tk_root, config, control(value_min=0.0, value_max=1.0, value=0.25))
    k.drag(20, 60, release=False)
    assert k.timers[0][1] is None  # cancelled: the bar and the knob's options do not both open


# ---- Knob Bar off

def test_off_draws_nothing_and_the_old_drag_nudges(tk_root, config):
    config.knob_bar = "off"
    z = control(value_min=0.0, value_max=1.0, value=0.25)
    z.nudge = mock.Mock(return_value=True)  # the old drag's own setting of the value is not this test's
    k = knob(tk_root, config, z)
    before, children = k.widget.find_all(), tk_root.winfo_children()
    k.drag(20, 60, 100)
    assert k.widget.find_all() == before and tk_root.winfo_children() == children, "nothing made"
    z.set_value.assert_not_called()
    assert z.nudge.called
    assert all(c.kwargs.get("fine") for c in z.nudge.call_args_list)  # the old sideways drag is fine


def test_off_a_ticked_control_nudges_by_the_old_drag(tk_root, config):
    config.knob_bar = "off"
    z = ticked([0, 1, 2, 3])
    z.nudge = mock.Mock(return_value=True)
    k = knob(tk_root, config, z)
    k.drag(20, 100)
    z.set_value.assert_not_called()
    assert z.nudge.called


def test_off_long_press_sends_L(tk_root, config):
    config.knob_bar = "off"
    k = knob(tk_root, config, control(value_min=0.0, value_max=1.0, value=0.25))
    k.push(50)
    k.timers[0][1]()
    config.zyngui.cuia_v5_zynpot_switch.assert_called_once_with((0, 'L'))
