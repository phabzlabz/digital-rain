"""rain_saver: no monitors, too many monitors, a failing session; the Windows log file."""

import os

import pytest

from digital_rain import osapi, settings
from digital_rain.windows import rain_saver


def _mon(i):
    return dict(x=i * 100, y=0, w=100, h=100, dpi=1.0, id=f"m{i}", name=f"M{i}")


def test_more_monitors_than_the_renderers_draw_are_cut_and_logged(monkeypatch):
    logged = []
    monkeypatch.setattr(osapi, "log", logged.append)
    real = [_mon(i) for i in range(osapi.MAX_MONITORS + 2)]
    mons = rain_saver.layout_monitors(real, rain_saver.SessionOptions())
    assert len(mons) == osapi.MAX_MONITORS
    assert osapi.virtual_bounds(mons)[2] == osapi.MAX_MONITORS * 100
    assert logged and "monitors found" in logged[0]


def test_no_monitors_ends_the_session_cleanly(monkeypatch):
    logged = []
    monkeypatch.setattr(osapi, "log", logged.append)
    monkeypatch.setattr(osapi, "list_monitors", lambda: [])
    result = rain_saver.run_session(settings.clean(None), rain_saver.SessionOptions())
    assert result == "quit"
    assert any("NoMonitorsError" in line for line in logged)


def test_close_quits_the_display_even_if_the_renderer_fails():
    calls = []

    class Renderer:
        def close(self):
            raise RuntimeError("boom")

    class Display:
        def quit(self):
            calls.append("quit")

    class Pygame:
        display = Display()

    session = rain_saver.Session.__new__(rain_saver.Session)
    session.shown, session.renderer, session.pygame = False, Renderer(), Pygame()
    with pytest.raises(RuntimeError):
        session.close()
    assert calls == ["quit"]


@pytest.mark.skipif(os.name != "nt", reason="the Windows osapi")
def test_windows_log_writes_a_file(private_appdata):
    osapi.log("hello log")
    with open(osapi.log_path(), encoding="utf-8") as fh:
        assert "hello log" in fh.read()
    assert os.path.dirname(osapi.log_path()).startswith(str(private_appdata))
