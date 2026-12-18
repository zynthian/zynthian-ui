"""The zyngui:widget lookup an engine hosting LV2 plugins uses lives in zynthian_lv2 (get_engine_widget).

The jalv engine keeps finding its widget through it, and any other engine hosting an LV2 plugin can call the same
function; the base engine carries no LV2 code. The zyngui:widget lookup itself is faked, so no lilv is needed.
"""

import types

import pytest

import tests.bootstrap  # noqa: F401  (sandbox + fakes before any zyngine import)

pytestmark = pytest.mark.unit

URI = "urn:zyntest:plugin"
WIDGET = {'uri': 'urn:zyntest:widget', 'fpath': '/w/zynthian_widget_x.py', 'help': '/w/help.html', 'user': False}


@pytest.fixture
def lv2(monkeypatch):
    from zyngine import zynthian_lv2 as z
    state = types.SimpleNamespace(widgets={URI: WIDGET}, lookups=[], fail=False)

    def lookup(url):
        state.lookups.append(url)
        if state.fail:
            raise RuntimeError("broken widget bundle")
        return state.widgets.get(url)

    monkeypatch.setattr(z, "get_plugin_zyngui_widget", lookup)
    monkeypatch.setattr(z, "check_lv2_changes", lambda: False)
    monkeypatch.setattr(z, "lv2_generation", 1)
    return state


def test_get_engine_widget_answers_the_declared_widget_and_its_help(lv2):
    from zyngine import zynthian_lv2
    assert zynthian_lv2.get_engine_widget(URI) == (WIDGET['fpath'], WIDGET['help'])


def test_get_engine_widget_answers_none_without_a_declared_widget(lv2):
    from zyngine import zynthian_lv2
    assert zynthian_lv2.get_engine_widget("urn:zyntest:other") == (None, None)


def test_get_engine_widget_never_raises(lv2):
    from zyngine import zynthian_lv2
    lv2.fail = True
    assert zynthian_lv2.get_engine_widget(URI, "Zyntest") == (None, None)


def jalv(plugin_url):
    """A jalv engine instance without running its (process-starting) constructor."""
    from zyngine.zynthian_engine_jalv import zynthian_engine_jalv
    eng = zynthian_engine_jalv.__new__(zynthian_engine_jalv)
    eng.custom_gui_fpath = None
    eng.custom_gui_help_fpath = None
    eng.custom_gui_generation = None
    eng.plugin_url = plugin_url
    eng.plugin_name = "Zyntest"
    return eng


def test_jalv_engine_finds_its_widget(lv2):
    eng = jalv(URI)
    assert eng.get_custom_gui_fpath() == WIDGET['fpath']
    assert eng.custom_gui_help_fpath == WIDGET['help']
    assert eng.custom_gui_generation == 1


def test_jalv_engine_refresh_follows_a_removed_widget(lv2, monkeypatch):
    from zyngine import zynthian_lv2 as z
    eng = jalv(URI)
    eng.custom_gui_fpath = eng.get_custom_gui_fpath()
    lv2.widgets.clear()
    monkeypatch.setattr(z, "lv2_generation", 2)
    eng.refresh_custom_gui()
    assert eng.custom_gui_fpath is None


def test_base_engine_carries_no_lv2_lookup():
    import importlib
    import inspect
    # by name: zyngine's package namespace binds zynthian_engine to the class, not the module
    base = importlib.import_module("zyngine.zynthian_engine")
    assert "zynthian_lv2" not in inspect.getsource(base)
    assert "get_custom_gui_fpath" not in vars(base.zynthian_engine)
