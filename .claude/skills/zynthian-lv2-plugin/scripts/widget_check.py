#!/usr/bin/env python3
"""Headless test of a zynthian widget (zynthian_widget_<name>.py): no X11, no Tk, no device.

usage: widget_check.py WIDGET.py [--spec spec.json | --ports ports.json] [--fixture FIXTURE.py]
                       [--ui-dir DIR] [--sizes NAME,...] [-v]

  WIDGET.py   the widget module; its class must be zynthian_widget_<name>
  --spec      new_plugin.py spec.json (params -> controls, outputs -> monitors)
  --ports     lv2_ports.py / new_widget.py ports.json (input control ports -> controls, outputs -> monitors)
              Default: ../spec.json, ../ports.json or ./ports.json next to the widget, if found; otherwise the
              widget's MONITORS dict and 4 generic controls.
  --fixture   Python file for widgets that need more than a plain jalv processor (engine-specific data, several
              processors...). It may define:
                setup(h)   (h.Fake: hashable attribute bag for processors/engines) called after the fake processor is built, for each layout: change h.processor /
                           h.processors, add attributes, h.add_processor(), set proc.zctrl_screens (control
                           pages: [[zctrl, ...], ...]); h.zctrl_mod.zynthian_controller is the real class
                checks(h)  extra assertions at the end: call h.fail(msg) / h.warn(msg)
  --ui-dir    zynthian-ui source (real zynthian_controller and zynthian_widget_base are used).
              Default: $ZYNTHIAN_UI_DIR, the zynthian-ui this skill lives in, ~/Zynthian/zynthian-ui
  --sizes     subset of the screen sizes below (names)

Checks (FAIL = exit code 1):
  - the widget loads and builds with a fake tkinter (Canvas records every call)
  - self.rows (set by the base class from the layout) is never overwritten by the widget
  - refresh/update before the first resize and at tiny sizes doesn't raise
  - for each screen size/layout: idle refreshes (same data) make zero canvas calls and no after() timers
  - the number of live canvas items is the same each time a size comes back (no leaks), across resizes,
    control value changes, page changes and processor switches
  - monitor changes update the canvas (WARN if a monitor change draws nothing)
  - gestures: press/drag/release/wheel on every bound item and on a grid over the canvas don't raise and
    leave the controls in range; zynpot_cb/switch hooks (if defined) don't raise
  - UP/DOWN navigation: a widget that handles cuia_arrow_up/down must list them in short_bold_cuias (short push =
    subsection, bold push = section; FAIL otherwise), and the handlers must not raise with None, ["S"] and ["B"]
  - hidden widget: update() makes zero canvas calls
"""

import argparse
import importlib.util
import json
import math
import os
import sys
import traceback
import types

HERE = os.path.dirname(os.path.abspath(__file__))

# Widget area (width, height) of the control view for each layout. V5/Z2: widget in column 0, controls column at
# the right (rows 4). V4: widget in the centre column, controls at both sides (rows 2).
# The "-full" sizes are the fullscreen mode: same heights, but the controls are hidden, so the widget gets the width.
SIZES = {
    "z2-800x480": ("Z2", 590, 430),
    "z2-800x480-keypad": ("Z2", 470, 350),
    "z2-1280x720": ("Z2", 950, 650),
    "v4-800x480": ("V4", 434, 440),
    "v4-480x320": ("V4", 258, 288),
    "v4-320x240": ("V4", 170, 210),
    # Fullscreen widget (processor option): the controllers sidebar is hidden, the widget gets the whole width
    "z2-800x480-full": ("Z2", 800, 430),
    "z2-800x480-keypad-full": ("Z2", 800, 350),
    "z2-1280x720-full": ("Z2", 1280, 650),
    "v4-800x480-full": ("V4", 800, 440),
    "v4-480x320-full": ("V4", 480, 288),
    "v4-320x240-full": ("V4", 320, 210),
}
LAYOUTS = {
    "Z2": {'name': 'Z2', 'columns': 2, 'rows': 4, 'ctrl_pos': [(0, 1), (1, 1), (2, 1), (3, 1)], 'list_pos': (0, 0),
           'ctrl_orientation': 'horizontal', 'ctrl_order': (0, 1, 2, 3), 'ctrl_width': 0.25},
    "V4": {'name': 'V4', 'columns': 3, 'rows': 2, 'ctrl_pos': [(0, 0), (1, 0), (0, 2), (1, 2)], 'list_pos': (0, 1),
           'ctrl_orientation': 'vertical', 'ctrl_order': (0, 2, 1, 3), 'ctrl_width': 0.23},
}
BYPASS_LV2_SYMBOL = "lv2_enabled"  # DPF's LV2 symbol of the designated bypass param (new_plugin.py)


# ------------------------------------------------------------------------------
# Recorder of calls: permissive fake for objects whose API is too wide to fake (zyngui, zynsigman)
# ------------------------------------------------------------------------------

class Recorder:
    def __init__(self, name, log):
        object.__setattr__(self, "_name", name)
        object.__setattr__(self, "_log", log)

    def __getattr__(self, attr):
        if attr.startswith("__"):
            raise AttributeError(attr)
        child = Recorder(f"{self._name}.{attr}", self._log)
        object.__setattr__(self, attr, child)
        return child

    def __call__(self, *args, **kwargs):
        self._log.append((self._name, args, kwargs))
        return None


class Fake:
    """Attribute bag for fake processors, engines and chains: hashable by identity, like the real objects"""
    def __init__(self, **kw):
        self.__dict__.update(kw)

    def __repr__(self):
        return f"Fake({', '.join(f'{k}={v!r}' for k, v in self.__dict__.items() if isinstance(v, (int, str)))})"


# ------------------------------------------------------------------------------
# Fake tkinter
# ------------------------------------------------------------------------------

MUTATORS = {"create_arc", "create_bitmap", "create_image", "create_line", "create_oval", "create_polygon",
            "create_rectangle", "create_text", "create_window", "delete", "move", "moveto", "scale",
            "tag_raise", "tag_lower", "lift", "lower", "addtag_withtag", "addtag_all", "dtag", "insert", "dchars"}


class FakeTk:
    """Shared state of the fake tkinter: counters checked by the harness"""
    calls = []          # canvas mutations: (method, args)
    afters = []         # after()/after_idle() calls
    canvases = []

    @classmethod
    def reset_counters(cls):
        cls.calls = []
        cls.afters = []


class Widget:
    def __init__(self, master=None, cnf=None, **kw):
        self.master = master
        self._opts = dict(cnf or {}, **kw)
        self._binds = {}
        self._w = int(kw.get("width", 1) or 1)
        self._h = int(kw.get("height", 1) or 1)
        self.children = {}

    def configure(self, cnf=None, **kw):
        if isinstance(cnf, str) and not kw:
            return self._opts.get(cnf)
        kw = dict(cnf or {}, **kw)
        if kw:
            self._record("configure", (kw,))
            self._opts.update(kw)
            if "width" in kw:
                self._w = int(kw["width"])
            if "height" in kw:
                self._h = int(kw["height"])
        return None

    config = configure

    def cget(self, key):
        return self._opts.get(key)

    def __setitem__(self, key, value):
        self.configure(**{key: value})

    def __getitem__(self, key):
        return self._opts.get(key)

    def _record(self, method, args):
        pass

    def bind(self, sequence=None, func=None, add=None):
        if func is not None:
            self._binds.setdefault(sequence, []).append(func)
        return f"bind{id(func)}"

    def unbind(self, sequence, funcid=None):
        self._binds.pop(sequence, None)

    def bind_all(self, *args, **kw):
        pass

    def pack(self, *a, **kw): pass
    def grid(self, *a, **kw): pass
    def place(self, *a, **kw): pass
    def pack_forget(self): pass
    def grid_forget(self): pass
    def grid_remove(self): pass
    def place_forget(self): pass
    def grid_propagate(self, *a): pass
    def pack_propagate(self, *a): pass
    def columnconfigure(self, *a, **kw): pass
    def rowconfigure(self, *a, **kw): pass
    grid_columnconfigure = columnconfigure
    grid_rowconfigure = rowconfigure
    def destroy(self): pass
    def focus_set(self): pass
    def update_idletasks(self): pass
    def winfo_width(self): return self._w
    def winfo_height(self): return self._h
    def winfo_reqwidth(self): return self._w
    def winfo_reqheight(self): return self._h
    def winfo_ismapped(self): return True
    def winfo_viewable(self): return True
    def winfo_exists(self): return True
    def winfo_rootx(self): return 0
    def winfo_rooty(self): return 0
    def winfo_screenwidth(self): return 800
    def winfo_screenheight(self): return 480

    def after(self, ms, func=None, *args):
        FakeTk.afters.append(("after", ms, func))
        return f"after#{len(FakeTk.afters)}"

    def after_idle(self, func, *args):
        FakeTk.afters.append(("after_idle", 0, func))
        return f"after#{len(FakeTk.afters)}"

    def after_cancel(self, ident):
        pass


class Frame(Widget):
    pass


def _flat(args):
    res = []
    for a in args:
        if isinstance(a, (list, tuple)):
            res.extend(_flat(a))
        else:
            res.append(float(a))
    return res


class Canvas(Widget):
    def __init__(self, master=None, cnf=None, **kw):
        super().__init__(master, cnf, **kw)
        self.items = {}         # id -> {"type", "coords", "opts", "tags"}
        self.next_id = 1
        self.tag_binds = {}     # tag or id -> {sequence: [func]}
        FakeTk.canvases.append(self)

    def _record(self, method, args):
        FakeTk.calls.append((method, args))

    # Items
    def _create(self, kind, args, kw):
        self._record("create_" + kind, args)
        iid = self.next_id
        self.next_id += 1
        tags = kw.pop("tags", ())
        if isinstance(tags, str):
            tags = tuple(tags.split())
        self.items[iid] = {"type": kind, "coords": _flat(args), "opts": kw, "tags": list(tags)}
        return iid

    def create_arc(self, *a, **kw): return self._create("arc", a, kw)
    def create_bitmap(self, *a, **kw): return self._create("bitmap", a, kw)
    def create_image(self, *a, **kw): return self._create("image", a, kw)
    def create_line(self, *a, **kw): return self._create("line", a, kw)
    def create_oval(self, *a, **kw): return self._create("oval", a, kw)
    def create_polygon(self, *a, **kw): return self._create("polygon", a, kw)
    def create_rectangle(self, *a, **kw): return self._create("rectangle", a, kw)
    def create_text(self, *a, **kw): return self._create("text", a, kw)
    def create_window(self, *a, **kw): return self._create("window", a, kw)

    def find_withtag(self, tag):
        if isinstance(tag, int) or (isinstance(tag, str) and tag.isdigit()):
            return (int(tag),) if int(tag) in self.items else ()
        if tag == "all":
            return tuple(self.items)
        return tuple(i for i, it in self.items.items() if tag in it["tags"])

    def find_all(self):
        return tuple(self.items)

    def delete(self, *tags):
        self._record("delete", tags)
        for tag in tags:
            for i in self.find_withtag(tag):
                del self.items[i]

    def coords(self, tag, *args):
        ids = self.find_withtag(tag)
        if not args:
            return list(self.items[ids[0]]["coords"]) if ids else []
        self._record("coords", (tag,) + args)
        for i in ids[:1]:
            self.items[i]["coords"] = _flat(args)

    def itemconfigure(self, tag, cnf=None, **kw):
        if isinstance(cnf, str) and not kw:
            ids = self.find_withtag(tag)
            return self.items[ids[0]]["opts"].get(cnf) if ids else None
        kw = dict(cnf or {}, **kw)
        if not kw:
            return {}
        self._record("itemconfigure", (tag, kw))
        tags = kw.pop("tags", None)
        for i in self.find_withtag(tag):
            self.items[i]["opts"].update(kw)
            if tags is not None:
                self.items[i]["tags"] = list(tags.split() if isinstance(tags, str) else tags)

    itemconfig = itemconfigure

    def itemcget(self, tag, option):
        ids = self.find_withtag(tag)
        return self.items[ids[0]]["opts"].get(option) if ids else None

    def type(self, tag):
        ids = self.find_withtag(tag)
        return self.items[ids[0]]["type"] if ids else None

    def gettags(self, tag):
        ids = self.find_withtag(tag)
        return tuple(self.items[ids[0]]["tags"]) if ids else ()

    def addtag_withtag(self, newtag, tag):
        self._record("addtag_withtag", (newtag, tag))
        for i in self.find_withtag(tag):
            if newtag not in self.items[i]["tags"]:
                self.items[i]["tags"].append(newtag)

    def dtag(self, tag, tag_to_delete=None):
        self._record("dtag", (tag, tag_to_delete))
        for i in self.find_withtag(tag):
            t = tag_to_delete or tag
            if t in self.items[i]["tags"]:
                self.items[i]["tags"].remove(t)

    def move(self, tag, dx, dy):
        self._record("move", (tag, dx, dy))
        for i in self.find_withtag(tag):
            c = self.items[i]["coords"]
            self.items[i]["coords"] = [v + (dx if k % 2 == 0 else dy) for k, v in enumerate(c)]

    def moveto(self, tag, x="", y=""): self._record("moveto", (tag, x, y))
    def scale(self, *a): self._record("scale", a)
    def insert(self, *a): self._record("insert", a)
    def dchars(self, *a): self._record("dchars", a)

    def _restack(self, method, tag, above_below=None):
        self._record(method, (tag, above_below))
        ids = self.find_withtag(tag)
        moved = {i: self.items.pop(i) for i in ids}
        if method in ("tag_raise", "lift"):
            self.items.update(moved)
        else:
            self.items = {**moved, **self.items}

    def tag_raise(self, tag, above=None): self._restack("tag_raise", tag, above)
    def tag_lower(self, tag, below=None): self._restack("tag_lower", tag, below)
    lift = tag_raise
    lower = tag_lower

    def tag_bind(self, tag, sequence=None, func=None, add=None):
        if func is not None:
            self.tag_binds.setdefault(tag, {}).setdefault(sequence, []).append(func)
        return f"bind{id(func)}"

    def tag_unbind(self, tag, sequence, funcid=None):
        self.tag_binds.get(tag, {}).pop(sequence, None)

    # Geometry
    def bbox(self, tag="all"):
        boxes = [self._item_bbox(it) for i in self.find_withtag(tag) for it in (self.items[i],)]
        boxes = [b for b in boxes if b]
        if not boxes:
            return None
        return (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes))

    @staticmethod
    def _item_bbox(it):
        c = it["coords"]
        if not c:
            return None
        if len(c) == 2:
            x, y = c
            opts = it["opts"]
            if it["type"] == "text":
                font = opts.get("font")
                size = font_size_px(font)
                lines = str(opts.get("text", "")).split("\n")
                w = max(len(line) for line in lines) * size * 0.6 if lines else 0
                if opts.get("width"):
                    w = min(w, float(opts["width"]))
                h = size * 1.2 * len(lines)
            else:
                w = h = 16
            anchor = str(opts.get("anchor", "center"))
            x0 = x - w / 2 if not ("w" in anchor or "e" in anchor) else (x if "w" in anchor else x - w)
            y0 = y - h / 2 if not ("n" in anchor or "s" in anchor) else (y if "n" in anchor else y - h)
            return (x0, y0, x0 + w, y0 + h)
        xs, ys = c[0::2], c[1::2]
        return (min(xs), min(ys), max(xs), max(ys))

    def find_overlapping(self, x0, y0, x1, y1):
        res = []
        for i, it in self.items.items():
            if str(it["opts"].get("state", "")) == "hidden":
                continue
            b = self._item_bbox(it)
            if b and b[0] <= x1 and b[2] >= x0 and b[1] <= y1 and b[3] >= y0:
                res.append(i)
        return tuple(res)

    def find_closest(self, x, y, halo=None, start=None):
        found = self.find_overlapping(x, y, x, y)
        return found[-1:] if found else ()

    def canvasx(self, x, gridspacing=None): return x
    def canvasy(self, y, gridspacing=None): return y


class Font:
    def __init__(self, root=None, font=None, name=None, exists=False, **options):
        self.options = {"family": "TkDefaultFont", "size": 12, "weight": "normal", "slant": "roman"}
        if isinstance(font, tuple):
            self.options.update(dict(zip(("family", "size"), font[:2])))
        self.options.update(options)

    def measure(self, text, displayof=None):
        return int(len(str(text)) * font_size_px(self) * 0.6 + 0.5)

    def metrics(self, *options, **kw):
        size = font_size_px(self)
        m = {"ascent": int(size * 0.9), "descent": int(size * 0.3), "linespace": int(size * 1.2), "fixed": 0}
        if len(options) == 1:
            return m[options[0]]
        return m

    def actual(self, option=None, displayof=None):
        return self.options.get(option) if option else dict(self.options)

    def cget(self, option):
        return self.options.get(option)

    def configure(self, **options):
        if not options:
            return dict(self.options)
        self.options.update(options)

    config = configure

    def copy(self):
        return Font(**self.options)


def font_size_px(font):
    """Pixel size of a font given as a Font, a (family, size, ...) tuple or a 'family size' string"""
    size = 12
    if isinstance(font, Font):
        size = font.options.get("size", 12)
    elif isinstance(font, (tuple, list)) and len(font) > 1:
        size = font[1]
    elif isinstance(font, str) and len(font.split()) > 1:
        try:
            size = int(font.split()[1])
        except ValueError:
            pass
    try:
        return abs(float(size)) or 12
    except (TypeError, ValueError):
        return 12


class PhotoImage:
    def __init__(self, *a, **kw):
        self._w = int(kw.get("width", 16))
        self._h = int(kw.get("height", 16))

    def width(self): return self._w
    def height(self): return self._h
    def configure(self, **kw): pass
    config = configure
    def put(self, *a, **kw): pass
    def blank(self): pass
    def subsample(self, *a): return self
    def zoom(self, *a): return self


class Variable:
    def __init__(self, master=None, value=None, name=None):
        self._value = value

    def get(self): return self._value
    def set(self, value): self._value = value
    def trace_add(self, *a): return "trace"


def make_tkinter():
    tk = types.ModuleType("tkinter")
    tk.TkVersion = 8.6
    tk.Misc = tk.BaseWidget = Widget
    tk.Widget = Widget
    tk.Frame = tk.Label = tk.Button = tk.Scale = tk.Entry = tk.Text = tk.Listbox = tk.Scrollbar = Frame
    tk.Toplevel = tk.Tk = tk.LabelFrame = tk.Checkbutton = tk.Radiobutton = tk.Spinbox = tk.Message = Frame
    tk.Canvas = Canvas
    tk.PhotoImage = tk.BitmapImage = PhotoImage
    tk.StringVar = tk.IntVar = tk.DoubleVar = tk.BooleanVar = tk.Variable = Variable
    tk.TclError = type("TclError", (Exception,), {})
    tk.Event = types.SimpleNamespace
    consts = dict(N="n", S="s", E="e", W="w", NW="nw", NE="ne", SW="sw", SE="se", NS="ns", EW="ew", NSEW="nsew",
                  CENTER="center", NONE="none", X="x", Y="y", BOTH="both", LEFT="left", TOP="top", RIGHT="right",
                  BOTTOM="bottom", RAISED="raised", SUNKEN="sunken", FLAT="flat", RIDGE="ridge", GROOVE="groove",
                  SOLID="solid", HORIZONTAL="horizontal", VERTICAL="vertical", NUMERIC="numeric", CHAR="char",
                  WORD="word", BASELINE="baseline", INSIDE="inside", OUTSIDE="outside", SEL="sel", INSERT="insert",
                  END="end", CURRENT="current", ANCHOR="anchor", ALL="all", NORMAL="normal", DISABLED="disabled",
                  ACTIVE="active", HIDDEN="hidden", CASCADE="cascade", CHECKBUTTON="checkbutton", ROUND="round",
                  BUTT="butt", PROJECTING="projecting", BEVEL="bevel", MITER="miter", PIESLICE="pieslice",
                  CHORD="chord", ARC="arc", FIRST="first", LAST="last", MOVETO="moveto", SCROLL="scroll",
                  UNITS="units", PAGES="pages", TRUE=1, FALSE=0, YES=1, NO=0)
    for k, v in consts.items():
        setattr(tk, k, v)
    font = types.ModuleType("tkinter.font")
    font.Font = Font
    font.NORMAL, font.BOLD, font.ITALIC, font.ROMAN = "normal", "bold", "italic", "roman"
    font.families = lambda root=None, displayof=None: ("DejaVu Sans", "DejaVu Serif", "Audiowide")
    font.names = lambda root=None: ()
    font.nametofont = lambda name, root=None: Font(family=name)
    tk.font = font
    return {"tkinter": tk, "tkinter.font": font}


# ------------------------------------------------------------------------------
# Harness
# ------------------------------------------------------------------------------

class Harness:
    Fake = Fake

    def __init__(self, args):
        self.args = args
        self.verbose = args.verbose
        self.failures = []
        self.warnings = []
        self.log = []               # zyngui / zynsigman / engine calls
        self.processors = []
        self.processor = None
        self.widget = None
        self.widget_class = None
        self.monitors_spec = {}     # symbol -> (min, max)
        self.ports = []             # normalized control input ports
        self.plugin_uri = "http://example.org/plugins/test"
        self.plugin_name = "Test"

    # Reporting
    def fail(self, msg):
        if msg in self.failures:
            return
        self.failures.append(msg)
        print(f"FAIL  {msg}")

    def warn(self, msg):
        self.warnings.append(msg)
        print(f"WARN  {msg}")

    def ok(self, msg):
        print(f"PASS  {msg}")

    def info(self, msg):
        if self.verbose:
            print(f"      {msg}")

    def guard(self, what, func, *args):
        """Run func; on exception report a FAIL with the widget's frame and return the exception"""
        try:
            func(*args)
            return None
        except Exception as e:
            self.report(what, e)
            return e

    def report(self, what, e):
        """FAIL for an exception raised by the widget, located at the widget's frame"""
        tb = traceback.extract_tb(e.__traceback__)
        where = next((f"{os.path.basename(f.filename)}:{f.lineno}" for f in reversed(tb)
                      if f.filename == self.widget_path), f"{os.path.basename(tb[-1].filename)}:{tb[-1].lineno}")
        msg = f"{what}: {type(e).__name__}: {e} ({where})"
        if isinstance(e, AttributeError) and "'Fake' object" in str(e):
            msg += " -> not in the fake processor/engine: add it in a --fixture setup(h)"
        if self.verbose and msg not in self.failures:
            traceback.print_exception(e)
        self.fail(msg)

    # Environment
    def find_ui_dir(self):
        cands = [self.args.ui_dir, os.environ.get("ZYNTHIAN_UI_DIR"),
                 os.path.abspath(os.path.join(HERE, "..", "..", "..", "..")),
                 os.path.expanduser("~/Zynthian/zynthian-ui")]
        for d in cands:
            if d and os.path.isfile(os.path.join(d, "zyngine", "zynthian_controller.py")):
                return d
        sys.exit("ERROR: zynthian-ui source not found: use --ui-dir or set ZYNTHIAN_UI_DIR")

    def load_module(self, name, path):
        spec = importlib.util.spec_from_file_location(name, path)
        mod = importlib.util.module_from_spec(spec)
        sys.modules[name] = mod
        spec.loader.exec_module(mod)
        return mod

    def install_fakes(self, layout):
        ui = self.find_ui_dir()
        sys.modules.update(make_tkinter())
        # Native/system modules imported by zynthian_controller
        liblo = types.ModuleType("pyliblo3")
        liblo.send = Recorder("liblo.send", self.log)
        liblo.Address = lambda *a, **kw: ("osc", a)
        sys.modules["pyliblo3"] = sys.modules["liblo"] = liblo
        zyncoder = types.ModuleType("zyncoder")
        zyncoder.__path__ = []
        zyncore = types.ModuleType("zyncoder.zyncore")
        zyncore.lib_zyncore = Recorder("lib_zyncore", self.log)
        sys.modules["zyncoder"], sys.modules["zyncoder.zyncore"] = zyncoder, zyncore
        zyngine = types.ModuleType("zyngine")
        zyngine.__path__ = [os.path.join(ui, "zyngine")]
        sigman = types.ModuleType("zyngine.zynthian_signal_manager")
        sigman.zynsigman = Recorder("zynsigman", self.log)
        sys.modules["zyngine"], sys.modules["zyngine.zynthian_signal_manager"] = zyngine, sigman
        zyngine.zynthian_signal_manager = sigman
        self.zctrl_mod = self.load_module("zyngine.zynthian_controller",
                                          os.path.join(ui, "zyngine", "zynthian_controller.py"))
        zyngine.zynthian_controller = self.zctrl_mod
        # zynthian_gui_config: only what widgets use (no Tk root, no env parsing)
        zyngui_pkg = types.ModuleType("zyngui")
        zyngui_pkg.__path__ = []
        cfg = types.ModuleType("zyngui.zynthian_gui_config")
        colors = dict(color_bg="#000000", color_tx="#ffffff", color_tx_off="#e0e0e0", color_on="#ff0000",
                      color_off="#5a626d", color_hl="#00c000", color_ml="#f0f000", color_low_on="#b00000",
                      color_panel_bg="#3a424d", color_panel_hl="#2a323d", color_info="#8080ff",
                      color_error="#ff0000", color_variant="#a2adc0")
        for k, v in colors.items():
            setattr(cfg, k, v)
        cfg.color_panel_tx = cfg.color_ctrl_tx = cfg.color_tx
        cfg.color_ctrl_bg_on = cfg.color_on
        cfg.color_ctrl_bg_off = cfg.color_off
        cfg.color_ctrl_tx_off = cfg.color_tx_off
        cfg.color_header_bg = cfg.color_bg
        cfg.color_header_tx = cfg.color_tx
        cfg.font_family = "Audiowide"
        cfg.font_size = 16
        cfg.font_topbar = (cfg.font_family, 16)
        cfg.font_listbox = (cfg.font_family, 16)
        cfg.layout = layout
        cfg.gui_layout = layout["name"]
        cfg.wiring_layout = "V5" if layout["name"] == "Z2" else "V4"
        cfg.check_wiring_layout = lambda wls: any(cfg.wiring_layout.startswith(wl) for wl in wls)
        cfg.touch_navigation = ""
        cfg.select_ctrl = 3
        cfg.display_width, cfg.display_height = 800, 480
        cfg.screen_width, cfg.screen_height = 800, 480
        cfg.topbar_height = 48
        cfg.enable_touch_controller_switches = True
        cfg.top = Frame()
        zyngui = Recorder("zyngui", self.log)
        zyngui.chain_manager = types.SimpleNamespace(chains={}, processors={}, active_chain_id=1)
        zyngui.state_manager = Recorder("zyngui.state_manager", self.log)
        zyngui.screens = {}
        zyngui.wsleds = None
        cfg.zyngui = zyngui
        self.cfg = cfg
        zyngui_pkg.zynthian_gui_config = cfg
        sys.modules["zyngui"], sys.modules["zyngui.zynthian_gui_config"] = zyngui_pkg, cfg
        base = self.load_module("zyngui.zynthian_widget_base", os.path.join(ui, "zyngui", "zynthian_widget_base.py"))
        zyngui_pkg.zynthian_widget_base = base

    # Data model
    def load_data(self, module):
        path = self.args.spec or self.args.ports
        if not path:
            d = os.path.dirname(self.widget_path)
            for cand in (os.path.join(d, "..", "spec.json"), os.path.join(d, "..", "ports.json"),
                         os.path.join(d, "ports.json")):
                if os.path.isfile(cand):
                    path = cand
                    break
        if path:
            with open(path) as f:
                data = json.load(f)
            rel = os.path.relpath(path)
            print(f"data: {os.path.abspath(path) if rel.startswith('..') else rel}")
            if isinstance(data, dict):
                self.plugin_uri = data.get("uri", self.plugin_uri)
                self.plugin_name = data.get("name", self.plugin_name)
            if "params" in data:
                self.load_spec(data)
            else:
                self.load_ports(data.get("ports", data) if isinstance(data, dict) else data)
        else:
            print("data: none (MONITORS dict of the widget and 4 generic controls)")
            for i, (name, vmin, vmax, vdef) in enumerate((("Level", 0.0, 1.0, 0.8), ("Mode", 0, 2, 0),
                                                          ("Switch", 0, 1, 0), ("Freq", 20.0, 20000.0, 1000.0))):
                self.ports.append({"symbol": f"ctrl{i}", "name": name, "min": vmin, "max": vmax, "def": vdef,
                                   "integer": isinstance(vmax, int), "toggled": name == "Switch",
                                   "log": name == "Freq", "labels": ["A", "B", "C"] if name == "Mode" else None,
                                   "group": "Main"})
        for sym, desc in getattr(module, "MONITORS", {}).items():
            if sym not in self.monitors_spec:
                try:
                    self.monitors_spec[sym] = (float(desc[1]), float(desc[2]))
                except (TypeError, ValueError, IndexError):
                    self.monitors_spec[sym] = (0.0, 1.0)

    def load_spec(self, spec):
        groups = {g["symbol"]: g.get("name", g["symbol"]) for g in spec.get("groups", [])}
        for p in spec["params"]:
            hints = p.get("hints", [])
            if "hidden" in hints:
                continue
            sym = BYPASS_LV2_SYMBOL if p.get("designation") == "bypass" else p["symbol"]
            self.ports.append({"symbol": sym, "name": p["name"], "min": p["min"], "max": p["max"], "def": p["def"],
                               "integer": bool({"integer", "boolean"} & set(hints)) or bool(p.get("enum")),
                               "toggled": "boolean" in hints, "log": "logarithmic" in hints,
                               "trigger": "trigger" in hints, "labels": p.get("enum"),
                               "group": groups.get(p.get("group"), "Params")})
        for p in spec.get("outputs", []):
            self.monitors_spec[p["symbol"]] = (float(p["min"]), float(p["max"]))

    def load_ports(self, ports):
        for p in ports:
            if p.get("type") != "control":
                continue
            vmin = p.get("min") if p.get("min") is not None else 0.0
            vmax = p.get("max") if p.get("max") is not None else 1.0
            if p["direction"] == "out":
                if p["symbol"] not in ("latency", "lv2_latency"):
                    self.monitors_spec[p["symbol"]] = (float(vmin), float(vmax))
                continue
            props = p.get("properties", [])
            if "notOnGUI" in props:
                continue
            points = p.get("scale_points") or []
            self.ports.append({"symbol": p["symbol"], "name": p["name"], "min": vmin, "max": vmax,
                               "def": p.get("default") if p.get("default") is not None else vmin,
                               "integer": "integer" in props or "toggled" in props, "toggled": "toggled" in props,
                               "log": "logarithmic" in props, "trigger": "trigger" in props,
                               "labels": [sp[1] for sp in points] if len(points) > 1 else None,
                               "ticks": [sp[0] for sp in points] if len(points) > 1 else None,
                               "group": p.get("group") or "Params"})

    def make_zctrl(self, engine, p):
        """A real zynthian_controller with the options the jalv engine would give it (simplified)"""
        opts = {"name": p["name"], "short_name": p["name"], "group_symbol": p["group"].lower(),
                "group_name": p["group"], "is_logarithmic": p.get("log", False), "is_trigger": p.get("trigger", False),
                "is_bypass": p["symbol"] == BYPASS_LV2_SYMBOL, "not_on_gui": False}
        if p.get("labels"):
            ticks = p.get("ticks") or list(range(int(p["min"]), int(p["min"]) + len(p["labels"])))
            opts.update(labels=list(p["labels"]), ticks=ticks, value_min=ticks[0], value_max=ticks[-1],
                        value=p["def"], value_default=p["def"], is_integer=True, is_toggle=p.get("toggled", False))
        elif p.get("toggled"):
            opts.update(labels=["off", "on"], ticks=[int(p["min"]), int(p["max"])], value_min=int(p["min"]),
                        value_max=int(p["max"]), value="on" if p["def"] else "off",
                        value_default="on" if p["def"] else "off", is_toggle=True, is_integer=True)
        elif p.get("integer"):
            opts.update(value_min=int(p["min"]), value_max=int(p["max"]), value=int(p["def"]),
                        value_default=int(p["def"]), is_integer=True)
        else:
            opts.update(value_min=float(p["min"]), value_max=float(p["max"]), value=float(p["def"]),
                        value_default=float(p["def"]), is_integer=False)
        return self.zctrl_mod.zynthian_controller(engine, p["symbol"], opts)

    def add_processor(self, proc_id=None, eng_code="JV/test"):
        """Fake jalv processor with its own engine, controllers and monitors (fixtures may call it)"""
        proc_id = proc_id or len(self.processors) + 1
        engine = Fake()
        engine.nickname = engine.eng_code = eng_code
        engine.osc_target = None
        engine.plugin_url = self.plugin_uri
        engine.plugin_name = self.plugin_name
        engine.processors = []
        engine.monitors_dict = {sym: vmin for sym, (vmin, vmax) in self.monitors_spec.items()}
        engine.get_monitors_dict = lambda: engine.monitors_dict
        engine.send_controller_value = lambda zctrl: self.log.append(("engine.send_controller_value", (zctrl.symbol,
                                                                                                       zctrl.value), {}))
        proc = Fake(id=proc_id, chain_id=proc_id, eng_code=eng_code, engine=engine, midi_chan=0,
                                     current_screen_index=0, controllers_dict={}, name=f"Test {proc_id}")
        for p in self.ports:
            zctrl = self.make_zctrl(engine, p)
            zctrl.processor = proc
            proc.controllers_dict[zctrl.symbol] = zctrl
        proc.get_group_zctrls = lambda group: [z for z in proc.controllers_dict.values() if z.group_symbol == group]
        engine.processors.append(proc)
        self.processors.append(proc)
        chain = Fake(chain_id=proc_id, processors=[proc], zmop_index=None)
        proc.chain = chain
        self.cfg.zyngui.chain_manager.chains[proc_id] = chain
        self.cfg.zyngui.chain_manager.processors[proc_id] = proc
        return proc

    def get_screens(self, proc):
        """Control pages: proc.zctrl_screens if a fixture set it, otherwise the controls by group, 4 per page"""
        if getattr(proc, "zctrl_screens", None):
            return proc.zctrl_screens
        groups = {}
        for zctrl in proc.controllers_dict.values():
            groups.setdefault(zctrl.group_symbol, []).append(zctrl)
        screens = []
        for zctrls in groups.values():
            screens.extend(zctrls[i:i + 4] for i in range(0, len(zctrls), 4))
        return screens or [[]]

    def make_control_view(self, layout):
        view = types.SimpleNamespace()
        view.main_frame = Frame()
        view.layout = layout
        view.wide = True
        view.shown = True
        view.width, view.height = 800, 432
        view.widget_zctrl = None
        view.screen_info = None
        view.screen_processor = None
        view.zcontrollers = []
        view.zgui_controllers = []
        view.zyngui = self.cfg.zyngui
        return view

    def set_page(self, index):
        screens = self.get_screens(self.processor)
        self.processor.current_screen_index = index % len(screens)
        self.view.zcontrollers = screens[self.processor.current_screen_index]
        self.view.screen_processor = self.processor
        self.view.screen_info = (self.processor, self.view.zcontrollers)

    def select_processor(self, proc):
        self.processor = proc
        self.view.screen_processor = proc
        self.set_page(proc.current_screen_index)
        self.widget.set_processor(proc)

    # Widget helpers
    def canvas(self):
        cv = getattr(self.widget, "widget_canvas", None)
        return cv if isinstance(cv, Canvas) else None

    def item_count(self):
        return sum(len(c.items) for c in FakeTk.canvases)

    def resize(self, w, h):
        ev = types.SimpleNamespace(width=w, height=h, x=0, y=0, widget=self.widget)
        for cv in FakeTk.canvases:
            if cv.master is self.widget:
                cv._w, cv._h = w, h
        self.widget._w, self.widget._h = w, h
        # The base class binds <Configure> on the frame: dispatch it like Tk does
        funcs = self.widget._binds.get("<Configure>", [])
        if not funcs:
            self.widget.on_size(ev)
        for func in funcs:
            func(ev)

    def refresh(self, n=1):
        for _ in range(n):
            self.widget.update()

    def idle_calls(self, n=3):
        FakeTk.reset_counters()
        self.refresh(n)
        return len(FakeTk.calls), len(FakeTk.afters)

    def describe_calls(self, limit=4):
        names = {}
        for method, args in FakeTk.calls:
            names[method] = names.get(method, 0) + 1
        return ", ".join(f"{k} x{v}" for k, v in list(names.items())[:limit])

    # Phases
    def build(self):
        self.widget_path = os.path.abspath(self.args.widget)
        stem = os.path.splitext(os.path.basename(self.widget_path))[0]
        if not stem.startswith("zynthian_widget_"):
            sys.exit(f"ERROR: the widget file must be named zynthian_widget_<name>.py, not {stem}.py")
        name = stem[len("zynthian_widget_"):]
        try:
            module = self.load_module(stem, self.widget_path)
        except Exception:
            traceback.print_exc()
            self.fail("the widget module doesn't import (see the traceback)")
            return False
        self.widget_class = getattr(module, stem, None)
        if self.widget_class is None:
            self.fail(f"no class {stem} in the module: zynthian looks the class up by the file name")
            return False
        self.module = module
        self.name = name
        return True

    def instantiate(self, layout_name):
        """Fresh widget, processors and control view for a layout"""
        layout = LAYOUTS[layout_name]
        self.cfg.layout = layout
        self.cfg.gui_layout = layout_name
        self.cfg.wiring_layout = "V5" if layout_name == "Z2" else "V4"
        self.processors = []
        self.cfg.zyngui.chain_manager.chains.clear()
        self.cfg.zyngui.chain_manager.processors.clear()
        FakeTk.canvases = []
        self.view = self.make_control_view(layout)
        self.processor = self.add_processor()
        if self.fixture and hasattr(self.fixture, "setup"):
            self.fixture.setup(self)
        if self.guard(f"{layout_name}: creating the widget",
                      lambda: setattr(self, "widget", self.widget_class(self.view))):
            return False
        rows = layout["rows"]
        if self.widget.rows not in (rows, max(1, rows // 2)):
            self.fail(f"{layout_name}: widget.rows = {self.widget.rows} after __init__ (layout rows {rows}): self.rows "
                      "is the widget height in list rows, set by the base class; don't reuse the name")
        self.rows0 = self.widget.rows
        self.set_page(0)
        return True

    def check_rows(self, where):
        if self.widget.rows != self.rows0:
            self.fail(f"{where}: widget.rows changed {self.rows0} -> {self.widget.rows}: self.rows is the widget "
                      "height in list rows (base class); use another name for your own rows")
            self.rows0 = self.widget.rows

    def run_layout(self, layout_name, sizes):
        if not self.instantiate(layout_name):
            return
        w = self.widget
        # Before the widget is mapped: set_processor, show and refresh with the 1x1 size
        for what, func in (("set_processor() before the first resize", lambda: self.select_processor(self.processor)),
                           ("show()", w.show), ("update() at size 1x1", self.refresh)):
            if self.guard(f"{layout_name}: {what}", func):
                return
        self.check_rows(f"{layout_name}: set_processor/show")
        for tiny in ((1, 1), (8, 6), (40, 30)):
            self.guard(f"{layout_name}: resize to {tiny[0]}x{tiny[1]}", self.resize, *tiny)
            self.guard(f"{layout_name}: update() at {tiny[0]}x{tiny[1]}", self.refresh)
        counts = {}
        self.idle_failed = False
        for rnd in range(2):
            for name in sizes:
                _, width, height = SIZES[name]
                tag = f"{name} ({width}x{height})"
                if rnd:
                    # Come back from another size, so it's a real resize even when testing one size
                    self.guard(f"{tag}: resize", self.resize, width + 31, height + 17)
                if self.guard(f"{tag}: resize", self.resize, width, height) or self.guard(f"{tag}: update()",
                                                                                          self.refresh):
                    return
                self.check_rows(tag)
                n = self.item_count()
                if rnd == 0:
                    counts[name] = n
                    self.info(f"{tag}: {n} canvas items")
                    if n == 0 and self.canvas() is not None:
                        self.warn(f"{tag}: nothing drawn on the canvas")
                elif n != counts[name]:
                    self.fail(f"{tag}: {counts[name]} canvas items the first time, {n} after other sizes: items leak "
                              "(create them once, or delete the old ones before redrawing)")
                calls, afters = self.idle_calls()
                self.idle_failed |= bool(calls or afters)
                if calls:
                    self.fail(f"{tag}: idle refresh (same data) made {calls} canvas calls ({self.describe_calls()}): "
                              "compare with the last drawn values and skip unchanged items")
                if afters:
                    self.fail(f"{tag}: idle refresh scheduled {afters} after()/after_idle() timer(s): no polling, "
                              "draw from refresh_gui()")
        self.ok(f"{layout_name}: sizes {', '.join(sizes)}: no leaks, zero canvas calls when idle")
        last = sizes[-1]
        self.base_count = self.item_count()
        self.tag = f"{layout_name}/{last}"
        self.check_monitors()
        self.check_values()
        self.check_pages()
        self.check_processors()
        self.check_gestures()
        self.check_hooks()
        self.check_hidden()
        self.check_rows(self.tag)

    def expect_stable(self, what):
        n = self.item_count()
        if n != self.base_count:
            self.fail(f"{self.tag}: {what}: canvas items {self.base_count} -> {n}")
            self.base_count = n
            return False
        calls, afters = self.idle_calls()
        if (calls or afters) and not self.idle_failed:  # Already reported for the plain idle refresh
            self.fail(f"{self.tag}: after {what}, idle refresh made {calls} canvas calls ({self.describe_calls()})"
                      f"{f' and {afters} timers' if afters else ''}")
            return False
        return True

    def check_monitors(self):
        mons = self.processor.engine.monitors_dict
        if not mons:
            return
        ok = True
        silent = []
        for sym in list(mons):
            vmin, vmax = self.monitors_spec.get(sym, (0.0, 1.0))
            for value in (vmax, vmin + (vmax - vmin) * 0.37, vmin):
                mons[sym] = value
                FakeTk.reset_counters()
                if self.guard(f"{self.tag}: monitor {sym} = {value:g}", self.refresh):
                    return
                if value == vmax and not FakeTk.calls:
                    silent.append(sym)
            ok &= self.expect_stable(f"monitor {sym} changes")
        # Out-of-range and NaN-free extremes: plugins may send slightly out of range values
        for sym in mons:
            vmin, vmax = self.monitors_spec.get(sym, (0.0, 1.0))
            mons[sym] = vmax + (vmax - vmin)
        if self.guard(f"{self.tag}: monitors above their max", self.refresh):
            ok = False
        for sym in mons:
            mons[sym] = self.monitors_spec.get(sym, (0.0, 1.0))[0]
        self.refresh()
        if silent:
            self.warn(f"{self.tag}: changing monitor(s) {', '.join(silent)} draws nothing (unused, or not refreshed)")
        if ok:
            self.ok(f"{self.tag}: {len(mons)} monitor(s): {'' if silent else 'updates draw, '}item count stable")

    def check_values(self):
        ok = True
        drawn = []
        for zctrl in list(self.processor.controllers_dict.values()):
            for value in (zctrl.value_max, zctrl.value_min, zctrl.value_default):
                if value is None:
                    continue
                FakeTk.reset_counters()
                if self.guard(f"{self.tag}: {zctrl.symbol} = {value}", zctrl.set_value, value):
                    return
                self.guard(f"{self.tag}: update() after {zctrl.symbol} = {value}", self.refresh)
                if FakeTk.calls and zctrl.symbol not in drawn:
                    drawn.append(zctrl.symbol)
            ok &= self.expect_stable(f"control {zctrl.symbol} changes")
        if ok:
            self.ok(f"{self.tag}: control values min/max/default: item count stable"
                    f"{f' (drawn: {len(drawn)} of {len(self.processor.controllers_dict)})' if drawn else ''}")

    def check_pages(self):
        screens = self.get_screens(self.processor)
        if len(screens) < 2:
            return
        ok = True
        for i in list(range(1, len(screens))) + [0]:
            self.set_page(i)
            if self.guard(f"{self.tag}: page {i}", self.refresh):
                return
            ok &= self.expect_stable(f"page {i}")
        if ok:
            self.ok(f"{self.tag}: {len(screens)} control pages: item count stable")

    def check_processors(self):
        first = self.processor
        other = self.processors[1] if len(self.processors) > 1 else self.add_processor()
        ok = True
        for proc in (other, first):
            if self.guard(f"{self.tag}: set_processor({proc.id})", self.select_processor, proc) or \
                    self.guard(f"{self.tag}: update() after set_processor({proc.id})", self.refresh):
                return
            self.check_rows(f"{self.tag}: set_processor")
            if proc is other:
                # Another processor may draw a different number of items: only idle refreshes are checked
                count = self.base_count
                self.base_count = self.item_count()
                ok &= self.expect_stable(f"switching to processor {proc.id}")
                self.base_count = count
            else:
                ok &= self.expect_stable(f"switching back to processor {proc.id}")
        if ok:
            self.ok(f"{self.tag}: processor switch: item count stable")

    def gesture_points(self):
        """(x, y, reason) points: the centre of every item with tag bindings, then a 5x5 grid"""
        pts = []
        for cv in FakeTk.canvases:
            for tag in cv.tag_binds:
                for i in cv.find_withtag(tag)[:12]:
                    b = cv._item_bbox(cv.items[i])
                    if b:
                        pts.append(((b[0] + b[2]) / 2, (b[1] + b[3]) / 2, f"item {i} ({tag})"))
        w, h = self.widget._w, self.widget._h
        pts.extend((w * (i + 0.5) / 5, h * (j + 0.5) / 5, "grid") for j in range(5) for i in range(5))
        return pts

    def dispatch(self, cv, sequence, x, y, current, **kw):
        ev = types.SimpleNamespace(x=x, y=y, x_root=x, y_root=y, widget=cv, num=kw.get("num", 1),
                                   delta=kw.get("delta", 0), state=0, time=0, keysym="??", char="", type=sequence)
        aliases = {"<ButtonPress-1>": ("<ButtonPress-1>", "<Button-1>", "<1>"),
                   "<B1-Motion>": ("<B1-Motion>",), "<ButtonRelease-1>": ("<ButtonRelease-1>",),
                   "<Button-4>": ("<Button-4>", "<4>"), "<Button-5>": ("<Button-5>", "<5>"),
                   "<MouseWheel>": ("<MouseWheel>",)}[sequence]
        funcs = []
        if current is not None:
            for tag in [current] + cv.items[current]["tags"] if current in cv.items else []:
                for seq in aliases:
                    funcs.extend(cv.tag_binds.get(tag, {}).get(seq, []))
        for seq in aliases:
            funcs.extend(cv._binds.get(seq, []))
            if cv is not self.widget:
                funcs.extend(self.widget._binds.get(seq, []))
        for func in funcs:
            func(ev)
        return bool(funcs)

    def check_gestures(self):
        frame_binds = [seq for seq in self.widget._binds if seq != "<Configure>"]
        canvases = [cv for cv in FakeTk.canvases if cv._binds or cv.tag_binds] or \
                   ([self.canvas()] if frame_binds and self.canvas() else [])
        if not canvases:
            self.info(f"{self.tag}: no mouse/touch bindings")
            return
        h = self.widget._h
        handled = 0
        errors = 0
        before = {z.symbol: z.value for p in self.processors for z in p.controllers_dict.values()}
        for cv in canvases:
            for x, y, reason in self.gesture_points():
                found = cv.find_overlapping(x, y, x, y)
                current = found[-1] if found else None
                steps = (("<ButtonPress-1>", x, y, {}), ("<B1-Motion>", x, y - h * 0.1, {}),
                         ("<B1-Motion>", x, y + h * 0.3, {}), ("<B1-Motion>", x, y - h * 0.6, {}),
                         ("<ButtonRelease-1>", x, y - h * 0.6, {}), ("<Button-4>", x, y, {"num": 4}),
                         ("<Button-5>", x, y, {"num": 5}), ("<MouseWheel>", x, y, {"delta": 120}))
                for seq, ex, ey, kw in steps:
                    try:
                        handled += self.dispatch(cv, seq, ex, ey, current, **kw)
                    except Exception as e:
                        errors += 1
                        if errors == 1:
                            self.report(f"{self.tag}: {seq} at {x:.0f},{y:.0f} [{reason}]", e)
                        break
                self.guard(f"{self.tag}: update() after gestures at {x:.0f},{y:.0f}", self.refresh)
        changed = []
        for p in self.processors:
            for z in p.controllers_dict.values():
                if z.value != before.get(z.symbol):
                    changed.append(z.symbol)
                lo, hi = sorted((z.value_min, z.value_max)) if z.value_min is not None else (None, None)
                if lo is not None and not lo <= z.value <= hi:
                    self.fail(f"{self.tag}: gestures left {z.symbol} = {z.value}, out of [{lo}, {hi}]")
        if self.item_count() != self.base_count:
            self.info(f"{self.tag}: canvas items after gestures {self.base_count} -> {self.item_count()}")
            self.base_count = self.item_count()
        if errors > 1:
            self.fail(f"{self.tag}: gestures raised at {errors} points in all (the first one above)")
        if not errors and self.expect_stable("gestures"):
            self.ok(f"{self.tag}: gestures (press/drag/release/wheel, {handled} handler calls) raise nothing"
                    f"{f'; changed {len(set(changed))} control(s)' if changed else ''}")
        self.info(f"{self.tag}: controls changed by gestures: {', '.join(sorted(set(changed))) or 'none'}")

    def check_hooks(self):
        w = self.widget
        done = []
        if hasattr(w, "zynpot_cb"):
            for i in range(4):
                for d in (1, -1, 5):
                    if self.guard(f"{self.tag}: zynpot_cb({i}, {d})", w.zynpot_cb, i, d):
                        return
            done.append("zynpot_cb")
        if hasattr(w, "switch"):
            for i in range(4):
                for t in ("S", "B", "L"):
                    if self.guard(f"{self.tag}: switch({i}, '{t}')", w.switch, i, t):
                        return
            done.append("switch")
        if self.check_arrows():
            done.append("UP/DOWN")
        if hasattr(w, "update_wsleds"):
            leds = Recorder("wsleds", self.log)
            if self.guard(f"{self.tag}: update_wsleds([0, 1, 2])", w.update_wsleds, [0, 1, 2]) is None:
                done.append("update_wsleds")
            del leds
        if done:
            self.guard(f"{self.tag}: update() after hooks", self.refresh)
            self.base_count = self.item_count()
            self.ok(f"{self.tag}: hooks {', '.join(done)} raise nothing")

    def check_arrows(self):
        """UP/DOWN navigation: short push = subsection, bold = section, through short_bold_cuias (required)

        zynthian calls the CUIAs of short_bold_cuias on release with the parameter "S" or "B", and bypasses their
        push action (and its auto-repeat). A widget that handles the arrows any other way (it can't tell a short
        push from a bold one: the push action fires on press) is wrong.
        """
        w = self.widget
        handlers = {d: getattr(w, f"cuia_arrow_{d}", None) for d in ("up", "down")}
        handlers = {d: f for d, f in handlers.items() if callable(f)}
        try:
            cuias = getattr(w, "short_bold_cuias", ())
        except Exception:
            traceback.print_exc()
            self.fail(f"{self.tag}: short_bold_cuias raises (see the traceback)")
            return False
        if not isinstance(cuias, (tuple, list)) or any(not isinstance(c, str) or c != c.lower() for c in cuias):
            self.fail(f"{self.tag}: short_bold_cuias must be a tuple of lower case CUIA names, "
                      f"e.g. ('arrow_up', 'arrow_down'), not {cuias!r}")
            return False
        for side in ("left", "right"):
            if callable(getattr(w, f"cuia_arrow_{side}", None)):
                self.warn(f"{self.tag}: cuia_arrow_{side}: LEFT/RIGHT belong to zynthian (chain navigation)")
        if handlers and not all(f"arrow_{d}" in cuias for d in handlers):
            self.fail(f"{self.tag}: the widget handles {', '.join('cuia_arrow_' + d for d in handlers)} but doesn't list "
                      f"it in short_bold_cuias: UP/DOWN navigate with short pushes (subsections) and bold pushes "
                      f"(sections), which only exist on release (references/zynthian-widget.md, 'UP/DOWN navigation')")
            return False
        for cuia in cuias:
            if not callable(getattr(w, f"cuia_{cuia}", None)):
                self.fail(f"{self.tag}: short_bold_cuias lists '{cuia}' but the widget has no cuia_{cuia}()")
                return False
        for cuia in cuias:
            func = getattr(w, f"cuia_{cuia}")
            for params in (None, ["S"], ["B"]):
                if self.guard(f"{self.tag}: cuia_{cuia}({params})", func, params):
                    return False
        if cuias:
            self.guard(f"{self.tag}: update() after UP/DOWN", self.refresh)
            self.base_count = self.item_count()
        return bool(cuias)

    def check_hidden(self):
        w = self.widget
        if self.guard(f"{self.tag}: hide()", w.hide):
            return
        mons = self.processor.engine.monitors_dict
        for sym in mons:
            mons[sym] = self.monitors_spec.get(sym, (0.0, 1.0))[1]
        FakeTk.reset_counters()
        self.guard(f"{self.tag}: update() while hidden", self.refresh, 3)
        if FakeTk.calls:
            self.fail(f"{self.tag}: update() while hidden made {len(FakeTk.calls)} canvas calls")
        self.view.shown = False
        w.show()
        FakeTk.reset_counters()
        self.guard(f"{self.tag}: update() while the control view is hidden", self.refresh, 3)
        if FakeTk.calls:
            self.fail(f"{self.tag}: update() with the control view hidden made {len(FakeTk.calls)} canvas calls")
        self.view.shown = True
        self.guard(f"{self.tag}: update() after show()", self.refresh)
        self.ok(f"{self.tag}: hidden: no drawing")

    def run(self):
        sizes = self.args.sizes.split(",") if self.args.sizes else list(SIZES)
        unknown = [s for s in sizes if s not in SIZES]
        if unknown:
            sys.exit(f"ERROR: unknown size(s) {', '.join(unknown)}; known: {', '.join(SIZES)}")
        self.install_fakes(LAYOUTS[SIZES[sizes[0]][0]])
        self.fixture = None
        if self.args.fixture:
            self.fixture = self.load_module("widget_fixture", os.path.abspath(self.args.fixture))
        if not self.build():
            return 1
        self.load_data(self.module)
        print(f"widget: {self.name} ({len(self.ports)} controls, {len(self.monitors_spec)} monitors"
              f"{'; processors from the fixture' if self.fixture and hasattr(self.fixture, 'setup') else ''})")
        for layout_name in ("Z2", "V4"):
            names = [s for s in sizes if SIZES[s][0] == layout_name]
            if names:
                self.run_layout(layout_name, names)
        if self.fixture and hasattr(self.fixture, "checks") and self.widget is not None:
            self.guard("fixture checks", self.fixture.checks, self)
        print(f"\n{len(self.failures)} failure(s), {len(self.warnings)} warning(s)")
        return 1 if self.failures else 0


def main():
    ap = argparse.ArgumentParser(description="Headless test of a zynthian widget", usage=__doc__.split("\n\n")[1])
    ap.add_argument("widget")
    group = ap.add_mutually_exclusive_group()
    group.add_argument("--spec")
    group.add_argument("--ports")
    ap.add_argument("--fixture")
    ap.add_argument("--ui-dir")
    ap.add_argument("--sizes")
    ap.add_argument("-v", "--verbose", action="store_true")
    return Harness(ap.parse_args()).run()


if __name__ == "__main__":
    sys.exit(main())
