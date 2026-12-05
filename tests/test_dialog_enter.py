"""Enter on a focused dialog control invokes that control, not the window's OK."""

import tkinter as tk

import pytest

from digital_rain.windows import dialog_widgets as dw


@pytest.fixture
def root():
    try:
        r = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    r.withdraw()
    dw.set_scale(r, 1.0)
    yield r
    r.destroy()


def test_button_enter_runs_its_command_and_stops(root):
    hits = []
    b = dw.Button(root, "Cancel", "#101010", command=lambda: hits.append(1))
    for key in ("<Return>", "<KP_Enter>"):
        assert "break" in b.bind(key), key
    b.invoke()
    assert hits == [1]


def test_dropdown_enter_is_bound_to_the_widget(root):
    d = dw.Dropdown(root, [("a", "A")], "#101010")
    for key in ("<Return>", "<KP_Enter>"):
        assert "break" in d.bind(key)
