"""libzynmixer at any JACK period size, including a period the library was not told about in time.

mixer.c is compiled with ``period_harness.c`` (a stand-in for libjack, see its header) and AddressSanitizer, so
an out-of-bounds write in the process callback fails the run instead of corrupting memory silently. Both
builds are checked: the channel mixer and the mixbus (``-DMIXBUS``).

The case that crashed on a device ("Adventures in pipewire" on the Zynthian forum, a 1024-frame quantum):
PipeWire's JACK library (0.3.x) can answer ``jack_get_buffer_size()`` with ``(jack_nframes_t)-1`` before the
client is active, when no latency is configured, and then runs the first period at the real quantum without a
buffer-size callback. The mixer sized its buffers from that answer.
"""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

pytestmark = [pytest.mark.native]

HERE = Path(__file__).resolve().parent
SRC = HERE.parents[2] / "zynlibs" / "zynmixer"
# Last sample of output_00a/b for DC 0.5 / 0.25 on every input at unity: the channel strip passes it; on the
# mixbus, the main bus adds the aux bus (normalised into main) to its own input.
EXPECTED = {"chan": (0.5, 0.25), "mixbus": (1.0, 0.5)}
MAX_PERIOD = 8192   # the largest period JACK2 and PipeWire run


def _build_reason():
    if shutil.which("gcc") is None:
        return "gcc not installed"
    probe = subprocess.run(["gcc", "-fsanitize=address", "-x", "c", "-", "-o", os.devnull],
                           input=b"#include <jack/jack.h>\nint main(void){return 0;}\n", capture_output=True)
    if probe.returncode:
        return "cannot build with <jack/jack.h> and -fsanitize=address: " + probe.stderr.decode()[-200:]
    return None


@pytest.fixture(scope="module")
def harness(tmp_path_factory):
    reason = _build_reason()
    if reason:
        pytest.skip(reason)
    out = tmp_path_factory.mktemp("zynmixer_period")
    binaries = {}
    for variant, defines in (("chan", []), ("mixbus", ["-DMIXBUS"])):
        binary = out / f"harness_{variant}"
        subprocess.run(["gcc", "-g", "-O1", "-fsanitize=address", "-fno-omit-frame-pointer", *defines,
                        f"-I{SRC}", str(HERE / "period_harness.c"), str(SRC / "mixer.c"),
                        "-lm", "-lpthread", "-o", str(binary)], check=True)
        binaries[variant] = binary
    return binaries


def run(binary, reported, frames, notify="late", solo=0):
    # max_allocation_size_mb: a device's memory, so that an allocation sized from a nonsense period fails as it
    # does there (returns NULL) instead of reserving gigabytes of address space
    env = {"PATH": "/usr/bin:/bin",
           "ASAN_OPTIONS": "detect_leaks=0:abort_on_error=0:max_allocation_size_mb=1024:allocator_may_return_null=1",
           "HARNESS_REPORTED": str(reported), "HARNESS_FRAMES": str(frames), "HARNESS_NOTIFY": notify,
           "HARNESS_SOLO": str(solo)}
    return subprocess.run([str(binary)], env=env, capture_output=True, text=True, timeout=60)


def outputs(result):
    assert result.returncode == 0, result.stderr[-3000:]
    assert result.stdout.splitlines()[-1] == "done"
    fields = dict(f.split("=") for f in result.stdout.splitlines()[0].split())
    return float(fields["out_a"]), float(fields["out_b"])


@pytest.mark.parametrize("variant", ["chan", "mixbus"])
@pytest.mark.parametrize("frames", [64, 128, 256, 512, 1024, 2048, 4096, MAX_PERIOD])
def test_period_announced_before_it_runs(harness, variant, frames):
    """The ordering of jackd2: the library is told the size, then runs periods of that size."""
    assert outputs(run(harness[variant], 256, frames, notify="before")) == pytest.approx(EXPECTED[variant])


@pytest.mark.parametrize("variant", ["chan", "mixbus"])
@pytest.mark.parametrize("reported", [0xFFFFFFFF, 0])
@pytest.mark.parametrize("frames", [64, 1024, 2048])
def test_unusable_reported_size_then_real_period_without_callback(harness, variant, reported, frames):
    """jack_get_buffer_size() said -1 (or 0) at start; the server then runs real periods and never calls back."""
    assert outputs(run(harness[variant], reported, frames, notify="never")) == pytest.approx(EXPECTED[variant])


@pytest.mark.parametrize("variant", ["chan", "mixbus"])
@pytest.mark.parametrize("frames", [1024, 2048, MAX_PERIOD])
def test_period_larger_than_announced_does_not_overrun(harness, variant, frames):
    """Started at 256, periods of ``frames`` before the buffer-size callback arrives (or without one)."""
    for notify in ("late", "never"):
        assert outputs(run(harness[variant], 256, frames, notify=notify)) == pytest.approx(EXPECTED[variant])


@pytest.mark.parametrize("variant", ["chan", "mixbus"])
def test_period_beyond_the_maximum_is_refused_with_silence(harness, variant):
    """A period no JACK server runs is refused: silent outputs and a log line, never a write past the buffers."""
    result = run(harness[variant], 256, 2 * MAX_PERIOD, notify="before")
    assert outputs(result) == (0.0, 0.0)
    assert "exceeds" in result.stderr


def test_period_change_after_solo(harness):
    """The channel mixer points its solo buffers at JACK's solo port buffers while a strip is soloed; a period
    change must not free them."""
    assert outputs(run(harness["chan"], 256, 1024, notify="late", solo=1)) == pytest.approx(EXPECTED["chan"])
