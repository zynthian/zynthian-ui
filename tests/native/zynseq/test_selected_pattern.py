"""The selected pattern after reset() / setState(), which delete every pattern.

Using a deleted pattern reads and writes freed memory, which may crash, so each case runs in a child process
(like zynmixer/test_exit.py): a crash fails the test instead of the test session.
"""

import json
import subprocess
import sys
import textwrap

import pytest

from tests.native.support import lib_path

pytestmark = [pytest.mark.native, pytest.mark.jack]

SCRIPT = textwrap.dedent("""
    import ctypes, json, sys
    u8, u32, flt = ctypes.c_uint8, ctypes.c_uint32, ctypes.c_float
    lib = ctypes.CDLL(sys.argv[1])
    lib.getState.restype = ctypes.c_char_p
    lib.setState.argtypes = [ctypes.c_char_p]
    lib.setState.restype = ctypes.c_bool
    lib.getSteps.restype = u32
    lib.getNoteVelocity.argtypes = [u32, u8]
    lib.getNoteVelocity.restype = u8
    lib.addNote.argtypes = [u32, u8, u8, flt, flt]
    lib.addNote.restype = ctypes.c_bool
    lib.init(b"zyntest_seq_selected")         # connects to $JACK_DEFAULT_SERVER
    lib.selectPattern(999)                    # the pattern editor's pattern
    lib.setBeatsInPattern(999, 7)
    lib.addNote(0, 60, 100, 1.0, 0.0)
    if sys.argv[2] == "reset":
        lib.reset()                           # e.g. a new/clean state
    else:
        lib.setState(lib.getState())          # e.g. a snapshot load
    # What the pattern editor does next if it is still shown: read the pattern, add a note
    print(json.dumps({"steps": lib.getSteps(), "velocity": lib.getNoteVelocity(0, 60),
                      "added": lib.addNote(1, 62, 100, 1.0, 0.0)}), flush=True)
""")


@pytest.mark.xfail(strict=True, reason="zynseq.cpp: reset() and setState() delete every pattern (SequenceManager::"
                                       "init()) but g_pPattern keeps pointing at the selected one, so the pattern "
                                       "functions use freed memory until the next selectPattern(). In the UI: a "
                                       "snapshot loaded by MIDI program change while the pattern editor is shown "
                                       "crashes zynthian")
@pytest.mark.parametrize("how", ["reset", "setState"])
def test_nothing_is_selected_after_the_patterns_are_deleted(zynseq, jack_server, how):
    """After reset()/setState() no pattern is selected: the getters return defaults and adding a note does nothing"""
    result = subprocess.run([sys.executable, "-c", SCRIPT, str(lib_path("zynseq")), how],
                            env={"JACK_DEFAULT_SERVER": jack_server.name, "PATH": "/usr/bin:/bin"},
                            capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr[-2000:]
    assert json.loads(result.stdout.splitlines()[-1]) == {"steps": 0, "velocity": 0, "added": False}
