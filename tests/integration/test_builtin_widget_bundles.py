"""The widget bundles shipped in lv2/ are valid and discoverable: each declares a module that exists and defines the
class zynthian's control view instantiates (same name as the file)."""

import ast
import types
from pathlib import Path

import pytest

pytestmark = pytest.mark.integration

LV2_DIR = Path(__file__).resolve().parent.parent.parent / "lv2"
BUNDLES = sorted(p for pattern in ("*-zyngui.lv2", "*.zyngui.lv2") for p in LV2_DIR.glob(pattern))  # older and new naming


def _widget_modules(bundle):
    return sorted(bundle.glob("zynthian_widget_*.py"))


@pytest.mark.parametrize("bundle", BUNDLES, ids=lambda p: p.name)
def test_bundle_modules_define_their_class(bundle):
    for module in _widget_modules(bundle):
        tree = ast.parse(module.read_text())
        classes = {n.name for n in tree.body if isinstance(n, ast.ClassDef)}
        assert module.stem in classes, f"{module.name} must define class {module.stem}"


@pytest.mark.parametrize("bundle", BUNDLES, ids=lambda p: p.name)
def test_manifest_binaries_exist(bundle):
    import re
    text = (bundle / "manifest.ttl").read_text()
    for binary in re.findall(r"ui:binary\s+<([^>:]+)>", text):  # Relative to the bundle (not file:// URLs)
        assert (bundle / binary).is_file(), f"{bundle.name}: {binary} is missing"
    for helppage in re.findall(r"zyngui:help\s+<([^>]+)>", text):
        assert (bundle / helppage).is_file(), f"{bundle.name}: {helppage} is missing"


def test_dexed_widget_is_found_for_the_plugin(monkeypatch, tmp_path):
    """Discovery through the real lilv code, with the repo's lv2 folder as the built-in widgets dir"""
    from zyngine import zynthian_lv2 as z
    plugin = tmp_path / "plugins" / "dexed.lv2"
    plugin.mkdir(parents=True)
    (plugin / "manifest.ttl").write_text(
        "@prefix lv2: <http://lv2plug.in/ns/lv2core#> .\n@prefix doap: <http://usefulinc.com/ns/doap#> .\n"
        '<https://github.com/dcoredump/dexed.lv2> a lv2:Plugin ; lv2:binary <dexed.so> ; doap:name "Dexed" .\n')
    monkeypatch.setenv("LV2_PATH", f"{tmp_path / 'plugins'}:{LV2_DIR}")
    monkeypatch.setattr(z, "LV2_STAMP_FILE", str(tmp_path / "lv2.stamp"))
    monkeypatch.setattr(z, "ZYNGUI_BUILTIN_WIDGETS_DIR", str(LV2_DIR.parent))
    try:
        z.init_lilv()
        widgets = z.get_plugin_zyngui_widgets("https://github.com/dcoredump/dexed.lv2")
    finally:
        monkeypatch.undo()
        z.init_lilv()
    native = [w for w in widgets if w["fpath"].endswith("zynthian_widget_dexed_native.py")]
    assert len(native) == 1
    assert native[0]["label"] == "native dexed"
    assert native[0]["help"].endswith("zynthian_widget_dexed_native.html")
    assert native[0]["user"] is False
