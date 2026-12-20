"""widget_check fixture: the real Pianoteq engine page builder on recorded Pianoteq parameter lists.

The widget draws different panels in each page of the instrument, so the item count is compared page by page
(and size by size): visiting the same page again must give the same count (no leaks).

Run (PT_FIXTURE = ny, clav, mkii or vibes selects the instrument):
  venv/bin/python .claude/skills/zynthian-lv2-plugin/scripts/widget_check.py zyngui/zynthian_widget_pianoteq.py \
      --fixture .claude/skills/zynthian-lv2-plugin/scripts/fixtures/pianoteq/fixture.py"""
import json, os, sys, types
HERE = os.path.dirname(os.path.abspath(__file__))
UI = os.path.abspath(os.path.join(HERE, *[".."] * 6))   # zynthian-ui root (this file lives in the skill)
if UI not in sys.path:
    sys.path.insert(0, UI)
INSTR = os.environ.get("PT_FIXTURE", "ny")
NAMES = {"ny": "Grand Steinway D (New York)", "clav": "Clavinet D6", "mkii": "Vintage Tines MKII",
         "vibes": "Vibraphone V-B"}


def make_pianoteq(h, proc, key):
    from zyngine import zynthian_engine_pianoteq as pt
    engine = object.__new__(pt.zynthian_engine_pianoteq)
    data = json.load(open(os.path.join(HERE, f"params_{key}.json")))
    engine.rpc = lambda method, params=None, id=0: data if method == "getParameters" else None
    engine.preset = ["x", "", "x", NAMES[key]]
    engine.instrument_class = {}
    engine.params = {}
    engine.fx_keys = {}
    engine.ui_tabs = []
    engine.ui_version = 0
    engine.ui_skin = "grand"
    engine._ctrl_screens = []
    engine.custom_gui_allow = True
    engine.get_custom_gui_allow = lambda: True
    engine.send_controller_value = lambda zctrl: None
    engine.nickname = "PT"
    engine.eng_code = "PT"
    engine.processors = [proc]
    engine.monitors_dict = {}
    engine.get_monitors_dict = lambda: {}
    proc.controllers_dict = {}
    proc.engine = engine
    proc.midi_chan = 0
    engine.get_controllers_dict(proc)
    proc.ctrl_screens_dict = {title: [proc.controllers_dict[s] for s in symbols] for title, symbols in engine._ctrl_screens}
    proc.zctrl_screens = list(proc.ctrl_screens_dict.values())
    proc.current_screen_index = 0


def setup(h):
    make_pianoteq(h, h.processor, INSTR)
    other = h.add_processor(2)
    make_pianoteq(h, other, "clav" if INSTR != "clav" else "ny")
    proc = h.processor
    h.view.list_data = [(None, 0, title, proc, i) for i, title in enumerate(proc.ctrl_screens_dict)]

    def select(i):
        h.log.append(("select", (i,), {}))
        h.processor.current_screen_index = i
    h.view.select = select
    h.view.zcontrollers = proc.zctrl_screens[0]

    counts = {}

    def expect_stable(what):
        key = (h.processor.id, h.processor.current_screen_index, h.widget.width, h.widget.height)
        n = h.item_count()
        base = counts.setdefault(key, n)
        if n != base:
            h.fail(f"{h.tag}: {what}: canvas items {base} -> {n} (page {key[1]})")
            counts[key] = n
            return False
        calls, afters = h.idle_calls()
        if (calls or afters) and not h.idle_failed:
            h.fail(f"{h.tag}: after {what}, idle refresh made {calls} canvas calls ({h.describe_calls()})")
            return False
        return True
    h.expect_stable = expect_stable


def checks(h):
    proc = h.processor
    print("tabs:", [(t, [p[0] for p in pages]) for t, pages in proc.engine.ui_tabs])
