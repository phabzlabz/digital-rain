"""glyphs: a bad font is logged, a failed font-list lookup is not cached."""

import pygame

from digital_rain import glyphs, osapi


def test_font_list_failure_is_not_cached(monkeypatch):
    monkeypatch.setattr(glyphs, "_FONT_FILES", None)
    monkeypatch.setattr(osapi, "log", lambda msg: None)

    def broken():
        raise OSError("registry")

    monkeypatch.setattr(osapi, "font_files", broken)
    assert glyphs.font_file("Anything") is None
    assert glyphs._FONT_FILES is None
    monkeypatch.setattr(osapi, "font_files", lambda: {})
    glyphs.font_file("Anything")
    assert glyphs._FONT_FILES == {}


def test_bad_custom_font_is_logged_and_the_default_used(monkeypatch, tmp_path):
    pygame.font.init()
    logged = []
    monkeypatch.setattr(osapi, "log", logged.append)
    bad = tmp_path / "bad.ttf"
    bad.write_bytes(b"not a font")
    ents, source = glyphs.glyph_set(1.0, custom=str(bad), film_font="")
    assert source == "fallback" and ents
    assert any("bad.ttf" in line for line in logged)
