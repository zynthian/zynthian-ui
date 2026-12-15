"""Sabotage arms of the Knob Bar tests: each arm breaks one thing in a COPY of the tree and runs the Knob Bar tests
there; every arm must turn them red, and the unbroken copy must run them all green (the control, which proves the
copy runs the same tests and none is skipped). Needs a display, as the tests it runs do.
"""

import os
import re
import shutil
import subprocess
import sys

import pytest

pytestmark = pytest.mark.gui

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CONTROLLER = os.path.join("zyngui", "zynthian_gui_controller.py")
CONFIG = os.path.join("zyngui", "zynthian_gui_config.py")
ADMIN = os.path.join("zyngui", "zynthian_gui_admin.py")
TESTS = [os.path.join("tests", "gui", "test_knob_bar.py"), os.path.join("tests", "unit", "test_knob_bar_setting.py")]
COPY_ENV = "ZYNTHIAN_TEST_KNOB_BAR_SABOTAGE_COPY"

ARMS = {
    "the bar shows with the setting off": ('zynthian_gui_config.knob_bar == "on" and not self.hidden', 'not self.hidden'),
    "the bar never shows": ('zynthian_gui_config.knob_bar == "on" and not self.hidden', 'False and not self.hidden'),
    "the bar stays after release": ("            self.knob_bar_canvas.place_forget()", "            pass"),
    "the value maps from x the wrong way": ("frac = (x - g['x0']) / length  # the finger",
                                            "frac = 1 - (x - g['x0']) / length  # the finger"),
    "a reversed ticked control not honoured": ('z.set_value(z.ticks[n - 1 - i if z.range_reversed else i])',
                                               'z.set_value(z.ticks[i])'),
    "ticks not stepped": ('i = round(frac * (n - 1))', 'i = int(frac * (n - 1))'),
    "a toggle gets the bar": ('and not (z.is_toggle or z.is_trigger or z.is_path or z.readonly)',
                              'and not (z.is_trigger or z.is_path or z.readonly)'),
    "the drag keeps the long press": ("                    if self.press_id and self.active_motion_axis:\n"
                                      "                        self.after_cancel(self.press_id)\n"
                                      "                        self.press_id = None\n", ""),
    "the long press is dropped": ("        self.zyngui.cuia_v5_zynpot_switch((self.index, 'L'))\n", "        pass\n"),
    "the long press sends B": ("self.zyngui.cuia_v5_zynpot_switch((self.index, 'L'))",
                               "self.zyngui.cuia_v5_zynpot_switch((self.index, 'B'))"),
    "fine mode jumps": ("frac = f0 + (x - xs) / length * self.KNOB_BAR_FINE",
                        "frac = (x - g['x0']) / length * self.KNOB_BAR_FINE"),
    "the bar is confined to the knob's width": ("        w = aw - 2 * m\n        x = ax + m\n",
                                                "        w = self.winfo_width()\n        x = kx\n"),
    "figures overlap": ("if all(box[1] + gap <= b[0] or b[1] + gap <= box[0] for b in boxes):", "if True:"),
    "a log control gets linear ticks": ("elif z.is_logarithmic and z.value_max > 0:", "elif False:"),
    "an enumerated control loses its labels": ("add(i / (n - 1), str(z.labels[j])", "add(i / (n - 1), str(z.ticks[j])"),
    "the needle stands at the wrong x": ("c.coords('needle', vx,", "c.coords('needle', vx - g['x0'],"),
    "the default is on": ("os.environ.get('ZYNTHIAN_UI_KNOB_BAR', \"off\")", "os.environ.get('ZYNTHIAN_UI_KNOB_BAR', \"on\")",
                          CONFIG),
    "the admin toggle does not store": ('        zynconf.save_config({"ZYNTHIAN_UI_KNOB_BAR": zynthian_gui_config.knob_bar})\n',
                                        '', ADMIN),
}


def run_copy(tmp_path, mutation=None):
    tree = tmp_path / "tree"
    # zyncoder-src and zynthian-data-src are CI's own checkouts, read through ZYNCODER_DIR and ZYNTHIAN_TEST_DATA_REPO:
    # the copy needs neither, and copying zynthian-data's links (zynbanks -> /usr/share/...) trips the write guard
    shutil.copytree(ROOT, tree, symlinks=True,
                    ignore=shutil.ignore_patterns(".git", "__pycache__", "venv", "build", ".pytest_cache",
                                                  "zyncoder-src", "zynthian-data-src"))
    if mutation:
        old, new, *module = mutation
        path = tree / (module[0] if module else CONTROLLER)
        code = path.read_text()
        assert old in code, f"the arm did not land: {old!r} is not in {path.name}"
        path.write_text(code.replace(old, new))
    return subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *TESTS], cwd=tree,
                          capture_output=True, text=True, env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1", **{COPY_ENV: "1"}))


skip_in_copy = pytest.mark.skipif(bool(os.environ.get(COPY_ENV)), reason="inside a sabotage copy: the arms do not nest")


@skip_in_copy
def test_the_unbroken_copy_runs_every_test_green(tmp_path):
    r = run_copy(tmp_path)
    assert r.returncode == 0, r.stdout[-3000:]
    summary = r.stdout.strip().splitlines()[-1]
    assert re.search(r"\b\d+ passed\b", summary) and "skipped" not in summary, summary


@skip_in_copy
@pytest.mark.parametrize("arm", ARMS)
def test_the_arm_turns_the_knob_bar_tests_red(tmp_path, arm):
    r = run_copy(tmp_path, ARMS[arm])
    assert r.returncode == 1, f"the arm {arm!r}: rc={r.returncode}\n{r.stdout[-3000:]}"
