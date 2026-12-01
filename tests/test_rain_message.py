"""rain_message: masks, the message schedule, the letter front and the head latch."""

import random
import re
import time

import numpy as np
import pytest

from digital_rain import rain_message, settings


def schedule(**extra):
    cfg = dict(settings.DEFAULTS, message="clock", clock_24h=True, easter_egg=False)
    cfg.update(extra)
    return rain_message.MessageSchedule(cfg, random.Random(3))


def texts(spec):
    """The line texts of every item of a message spec."""
    return [t for item in spec for t, _rows in item[1]]


def free(text, *anchors):
    return ("free", ((text, 0),), anchors or (None,))


def test_clock_mask_fits_the_grid():
    mask, col0, _row0 = rain_message.message_mask("12:34", 96, 51)
    assert mask.shape[0] == 13
    assert mask.any()
    assert col0 + mask.shape[1] <= 96


def test_preview_sized_grids_get_no_mask():
    assert rain_message.message_mask("12:34", 25, 14) is None
    assert rain_message.message_mask("Wake up, Neo...", 25, 14) is None


def test_text_wraps_to_two_lines_on_a_narrow_grid_and_one_on_a_wide_one():
    narrow = rain_message.message_mask("Wake up, Neo...", 96, 38)
    wide = rain_message.message_mask("Wake up, Neo...", 172, 51)
    assert 15 <= narrow[0].shape[0] <= 27
    assert 7 <= wide[0].shape[0] <= 13


@pytest.mark.parametrize("text", ["   ", "​", "日本"])
def test_text_without_drawable_glyphs_gives_no_mask(text):
    assert rain_message.message_mask(text, 96, 38) is None


@pytest.mark.parametrize("index, position", list(enumerate(settings.CLOCK_POSITIONS)))
def test_each_clock_position_stays_in_its_third_of_the_screen(index, position):
    anchor = rain_message.anchor_of(position)
    mask, col0, row0 = rain_message.message_mask("12:34", 96, 51, anchor)
    column, row = index % 3, index // 3
    mid_col = col0 + mask.shape[1] / 2
    mid_row = row0 + mask.shape[0] / 2
    assert col0 >= 0
    assert col0 + mask.shape[1] <= 96
    assert row0 >= 0
    assert row0 + mask.shape[0] <= 51
    assert column * 32 <= mid_col < column * 32 + 32
    assert row * 17 <= mid_row < row * 17 + 17


def test_schedule_reveals_holds_and_hides():
    sched = schedule()
    assert sched.state(0.2) is None
    spec, reveal, hide, cycle = sched.state(3.0)
    assert (reveal, hide, cycle) == (rain_message.REVEAL_AT, 8.5, 0)
    assert re.fullmatch(r"\d{2}:\d{2}", texts(spec)[0])  # time_first: the time is line one
    assert sched.state(20.0) is None
    assert sched.state(37.0)[3] == 1


def test_twelve_hour_clock_has_no_leading_zero():
    sched = schedule(clock_24h=False, clock_layout="one_line")
    assert re.search(r" (1[0-2]|[1-9]):\d{2}$", texts(sched.state(3.0)[0])[0])


def test_both_alternates_clock_and_text():
    sched = rain_message.MessageSchedule(
        dict(settings.DEFAULTS, message="both", message_text="Wake up, Neo...", easter_egg=False)
    )
    assert texts(sched.state(37.0)[0]) == ["WAKE UP, NEO..."]


def test_off_shows_nothing():
    sched = rain_message.MessageSchedule(dict(settings.DEFAULTS, message="off", easter_egg=False))
    assert sched.state(3.0) is None


def test_fixed_clock_stays_up():
    sched = rain_message.MessageSchedule(
        dict(settings.DEFAULTS, message="clock_fixed", easter_egg=False)
    )
    assert sched.state(0.2) is None
    first = sched.state(3.0)
    later = sched.state(500.0)
    assert later[1] == first[1]
    assert later[3] == first[3]


def test_front_sweeps_down_the_lanes_then_rubs_out():
    mask = np.ones((3, 3), bool)
    lane = np.zeros((3, 3), int)
    along = np.repeat(np.arange(3)[:, None], 3, axis=1).astype(float)
    zero = np.zeros(1)

    def column(t):
        states = rain_message.cell_states(mask, 0, 0, lane, along, zero, zero, t, 0.0, 8.0)
        return states[:, 0].tolist()

    assert column(0.01) == [2, 0, 0]
    assert column(0.04) == [1, 2, 0]
    assert column(1.0) == [1, 1, 1]
    assert column(8.01) == [0, 1, 1]
    assert column(8.05) == [0, 0, 1]


def test_latch_notes_a_new_message_once():
    latch = rain_message.MessageLatch()
    assert latch.note_message(0, "12:34", False) is True
    assert latch.note_message(0, "12:34", False) is False
    assert latch.note_message(1, "12:35", False) is True
    assert latch.previous_text is None


def test_latch_keeps_the_previous_clock_text_for_the_always_up_clock():
    latch = rain_message.MessageLatch()
    latch.note_message(0, "12:34", True)
    latch.note_message(1, "12:35", True)
    assert latch.previous_text == "12:34"


def test_latch_converts_reveal_and_freezes_the_deletion():
    latch = rain_message.MessageLatch()
    latch.note_message(0, "hi", False)
    latch.update_clocks(0, "hi", reveal=1.0, hide=9.0, t=2.0, rain_offset=10.0)
    assert latch.reveal_clock == 11.0
    assert latch.hide_clock == 19.0
    # Once the hide time has passed, a changed rain offset must not move the deletion.
    latch.update_clocks(0, "hi", reveal=1.0, hide=9.0, t=9.5, rain_offset=50.0)
    assert latch.hide_clock == 19.0


def test_latch_never_deletes_the_always_up_clock():
    latch = rain_message.MessageLatch()
    latch.note_message(0, "12:34", True)
    latch.update_clocks(0, "12:34", reveal=1.0, hide=1.0e6, t=2.0, rain_offset=3.0)
    assert latch.hide_clock == -1.0


def style_of(pt):
    return rain_message.text_style(dict(settings.DEFAULTS, message_font_size=pt))


def clock_style_of(pt):
    return rain_message.text_style(dict(settings.DEFAULTS, clock_font_size=pt))


@pytest.mark.parametrize(
    "pt, c, cols, rows",
    [(10, 10 / 36, 345, 183), (18, 0.5, 192, 102), (36, 1.0, 96, 51), (72, 1.0, 96, 51)],
)
def test_fine_grid_follows_the_point_size(pt, c, cols, rows):
    got = rain_message.fine_grid(96, 51, style_of(pt)[0])
    assert got[0] == pytest.approx(c)
    assert got[1:] == (cols, rows)


def test_fine_grid_stops_shrinking_at_a_quarter_cell():
    assert rain_message.fine_grid(96, 51, style_of(8)[0]) == (0.25, 384, 204)
    assert rain_message.fine_grid(96, 51, 0.05)[0] == 0.25


def test_fine_grid_counts_from_the_rounded_pixel_cell():
    # 1920 x 1080 px, main cell 20 x 30: the 10 pt cell is round(5.56) x round(8.33) = 6 x 8
    c, cols, rows = rain_message.fine_grid(96, 36, style_of(10)[0], (1920, 1080, 20, 30))
    assert (cols, rows) == (320, 135)
    assert rain_message.fine_cell((20, 30), c) == (6, 8)


@pytest.mark.parametrize("pt", [10, 18, 27])
@pytest.mark.parametrize("anchor", [None, (2, 0)])
def test_small_sizes_keep_the_letter_rows_of_36_pt(pt, anchor):
    reference = rain_message.message_mask("12:34", 192, 102, anchor, style_of(36))
    c, got, _ = rain_message.message_layout((free("12:34", anchor),), 192, 102, style_of(pt))
    assert c < 1.0
    assert got[0].shape[0] == reference[0].shape[0]
    assert got[0].any()


def test_layout_at_36_pt_and_above_is_the_main_grid_mask():
    for pt in (36, 72):
        c, got, _ = rain_message.message_layout((free("12:34", None),), 96, 51, style_of(pt))
        want = rain_message.message_mask("12:34", 96, 51, None, style_of(pt))
        assert c == 1.0
        assert got[1:] == want[1:]
        assert np.array_equal(got[0], want[0])


def test_fine_anchor_keeps_the_two_cell_margin_on_the_fine_grid():
    anchor = rain_message.anchor_of("top_right")
    c, (mask, col0, row0), _ = rain_message.message_layout(
        (("fixed", (("12:34", 0),), anchor),), 96, 51, clock_style_of(10)
    )
    _c, fcols, _frows = rain_message.fine_grid(96, 51, clock_style_of(10)[4])
    assert row0 == 2
    assert col0 + mask.shape[1] == fcols - 2


def test_fine_states_for_a_changed_clock_keep_stable_cells_and_swap_the_rest():
    old = (np.ones((2, 3), bool), 0, 0)
    new = (np.array([[1, 1, 0], [1, 0, 1]], bool), 0, 0)
    codes = rain_message.change_codes(old, new)[0]
    along, lane = np.mgrid[0:2, 0:3]
    zero = np.zeros(3)
    args = (codes, 0, 0, lane, along, zero, zero)
    before = rain_message.fine_states(*args, 9.0, 10.0, 1e6, "down", True)
    after = rain_message.fine_states(*args, 20.0, 10.0, 1e6, "down", True)
    stable = codes == rain_message.STABLE
    assert (before[stable] == 1).all() and (after[stable] == 1).all()
    gone = codes == rain_message.VANISH
    assert (before[gone] == 1).all()
    assert (after[gone] == 0).all()
    came = codes == rain_message.APPEAR
    assert (after[came] > 0).all()


FIXED_NOW = time.struct_time((2026, 12, 1, 23, 7, 0, 1, 335, 0))  # Tuesday 1 December 2026
STYLE = rain_message.text_style(settings.DEFAULTS)


@pytest.mark.parametrize(
    "layout, lines",
    [
        ("stack", ["TUESDAY", "1 DEC 2026", "23:07"]),
        ("time_first", ["23:07", "TUESDAY 1 DEC"]),
        ("two_lines", ["TUE 1 DEC", "23:07"]),
        ("one_line", ["TUE 1 DEC 23:07"]),
    ],
)
def test_clock_layouts_show_day_date_and_time(layout, lines):
    got = rain_message.clock_lines(layout, True, FIXED_NOW)
    assert [t for t, _rows in got] == lines


def test_twelve_hour_clock_layout_has_no_leading_zero():
    got = rain_message.clock_lines("one_line", False, FIXED_NOW)
    assert got[0][0] == "TUE 1 DEC 11:07"


@pytest.mark.parametrize("layout", settings.CLOCK_LAYOUTS)
@pytest.mark.parametrize("position", settings.CLOCK_POSITIONS)
def test_every_clock_layout_fits_its_segment(layout, position):
    cfg = dict(settings.DEFAULTS, message="clock_fixed", clock_layout=layout)
    anchor = rain_message.anchor_of(position)
    spec = (("fixed", rain_message.clock_lines(layout, True, FIXED_NOW), anchor),)
    scale = rain_message.message_scale(cfg, 66)
    _c, got, _ = rain_message.message_layout(spec, 190, 66, STYLE, None, scale)
    mask, col0, row0 = got
    _c, fcols, frows = rain_message.fine_grid(190, 66, scale)
    assert mask.any()
    assert col0 >= 0 and row0 >= 0
    assert col0 + mask.shape[1] <= fcols and row0 + mask.shape[0] <= frows


def test_a_stacked_clock_uses_the_finer_grid_when_a_segment_is_short():
    cfg = dict(settings.DEFAULTS, message="clock_fixed", clock_layout="stack")
    assert rain_message.message_scale(cfg, 66) < 1.0
    assert rain_message.message_scale(cfg, 600) == 1.0
    cfg["clock_layout"] = "one_line"
    assert rain_message.message_scale(cfg, 66) == 1.0


def test_a_stacked_clock_shortens_the_day_on_a_narrow_screen():
    cfg = dict(settings.DEFAULTS, message="clock_fixed", clock_layout="time_first")
    cols, rows, px = 73, 39, (1536, 1152, 21, 29)  # a 4:3 display
    scale = rain_message.message_scale(cfg, rows)
    spec = (("fixed", rain_message.clock_lines("time_first", True, FIXED_NOW), (2, 0)),)
    _c, got, placed = rain_message.message_layout(spec, cols, rows, STYLE, px, scale)
    assert got is not None and got[0].any()


def rect(got):
    mask, col0, row0 = got
    return col0, row0, mask.shape[1], mask.shape[0]


def test_a_free_item_never_touches_the_fixed_clock():
    clock = ("fixed", rain_message.clock_lines("time_first", True, FIXED_NOW), (2, 0))
    cols, rows = 190, 66
    clock_rect = rect(rain_message.compose((clock,), cols, rows, STYLE)[0])
    margin = rain_message.EGG_MARGIN
    for anchor in rain_message.SEGMENTS:
        item = free("KNOCK, KNOCK, NEO.", anchor)
        got, placed = rain_message.compose((clock, item), cols, rows, STYLE)
        alone = rain_message.compose((item,), cols, rows, STYLE)[0]
        if placed:
            near = (
                alone[1] < clock_rect[0] + clock_rect[2] + margin
                and clock_rect[0] < alone[1] + alone[0].shape[1] + margin
                and alone[2] < clock_rect[1] + clock_rect[3] + margin
                and clock_rect[1] < alone[2] + alone[0].shape[0] + margin
            )
            assert not near, anchor
            assert (
                got[0].sum()
                == alone[0].sum() + rain_message.compose((clock,), cols, rows, STYLE)[0][0].sum()
            )
    assert rain_message.compose((clock, free("HI", (2, 0))), cols, rows, STYLE)[1] == 0


def test_a_free_item_falls_back_to_the_next_clear_anchor():
    clock = ("fixed", rain_message.clock_lines("time_first", True, FIXED_NOW), (2, 0))
    got, placed = rain_message.compose((clock, free("HI", (2, 0), (0, 2))), 190, 66, STYLE)
    assert placed == 1
    assert got[1] < 10 and got[2] == 2  # the box now reaches the clock and the bottom left


def test_position_candidates_leave_out_the_last_anchor():
    rng = random.Random(1)
    cands = rain_message.position_candidates("random", rng, (1, 1))
    assert (1, 1) not in cands and len(cands) == 8
    assert rain_message.position_candidates("centre", rng) == (None,)
    assert rain_message.position_candidates("bottom_left", rng) == ((0, 2),)


def egg_schedule(message, **extra):
    cfg = dict(settings.DEFAULTS, message=message, easter_egg=True)
    cfg.update(extra)
    return rain_message.MessageSchedule(cfg, random.Random(5))


def test_a_film_line_forms_from_the_rain_when_nothing_else_is_shown():
    sched = egg_schedule("off")
    assert sched.state(5.0) is None
    t = sched.egg_next + 0.1
    spec, reveal, hide, _n = sched.state(t)
    assert texts(spec)[0] in [rain_message.display_text(p) for p in settings.PHRASES]
    assert (reveal, hide) == (t, t + rain_message.EGG_HIDE_AFTER)
    assert sched.state(t + rain_message.EGG_LIFE + 0.1) is None


def test_the_next_film_line_comes_after_a_gap_and_somewhere_else():
    sched = egg_schedule("off")
    t = sched.egg_next + 0.1
    first = sched.state(t)[0][0][2][0]
    sched.state(t + rain_message.EGG_LIFE + 0.1)
    assert sched.egg_next >= t + rain_message.EGG_LIFE + rain_message.EGG_GAP[0]
    t = sched.egg_next + 0.1
    assert sched.state(t)[0][0][2][0] != first


def test_a_film_line_waits_for_the_plain_rain_between_messages():
    sched = egg_schedule("text", message_text="Hi")
    sched.egg_next = 0.0
    for t in (1.0, 10.0, 16.0):  # the message cycle is showing
        assert texts(sched.state(t)[0]) == ["HI"]
    gap = rain_message.REVEAL_AT + rain_message.SHOW_FOR + rain_message.EGG_IDLE_PAD
    assert sched.state(gap - 0.5) is None
    assert texts(sched.state(gap + 0.1)[0])[0] != "HI"
    # and it is gone before the next message starts
    assert sched.state(rain_message.REVEAL_AT + rain_message.CYCLE - 0.2) is None


def test_a_film_line_beside_the_fixed_clock_joins_its_spec_and_leaves_again():
    sched = egg_schedule("clock_fixed")
    assert [item[0] for item in sched.state(0.6)[0]] == ["fixed"]
    sched.egg_next = 0.0
    spec, _reveal, hide, n = sched.state(2.0)
    assert [item[0] for item in spec] == ["fixed", "free"]
    assert hide >= 1.0e5 and n == 1
    spec2, _r, _h, n2 = sched.state(2.0 + rain_message.EGG_HOLD_FIXED + 0.1)
    assert [item[0] for item in spec2] == ["fixed"]
    assert n2 == 2


def test_a_film_line_with_no_clear_place_retries_a_few_seconds_later():
    sched = egg_schedule("clock_fixed")
    sched.egg_next = 0.0
    assert len(sched.state(2.0, fit=lambda spec: False)[0]) == 1
    assert sched.egg_next == pytest.approx(2.0 + rain_message.EGG_RETRY)
    assert len(sched.state(2.5, fit=lambda spec: True)[0]) == 1  # not yet
    assert len(sched.state(5.1, fit=lambda spec: True)[0]) == 2


def test_no_film_lines_when_the_setting_is_off():
    sched = egg_schedule("off", easter_egg=False)
    assert all(sched.state(t) is None for t in range(0, 400, 5))


def _size_cfg(clock_pt, text_pt):
    return dict(
        settings.DEFAULTS,
        message="clock_fixed",
        clock_layout="time_first",
        easter_egg=True,
        clock_font_size=clock_pt,
        message_font_size=text_pt,
    )


def _on_screen_rows(spec, cfg, cols=190, rows=66):
    """Letter height of the only item of `spec`, in main-grid rows."""
    scale = rain_message.message_scale(cfg, rows)
    c, got, _ = rain_message.message_layout(
        spec, cols, rows, rain_message.text_style(cfg), (1920, 1080, 10, 16), scale
    )
    return got[0].shape[0] * c


@pytest.mark.parametrize("clock_pt", [18, 36, 72])
def test_clock_size_does_not_change_the_film_line_size(clock_pt):
    line = (free("WAKE UP", (2, 2)),)
    base = _on_screen_rows(line, _size_cfg(36, 36))
    assert abs(_on_screen_rows(line, _size_cfg(clock_pt, 36)) - base) <= 1.0


@pytest.mark.parametrize("text_pt", [18, 36, 72])
def test_film_line_size_does_not_change_the_clock_size(text_pt):
    clock = (("fixed", (("12:34", 10),), (2, 0)),)
    base = _on_screen_rows(clock, _size_cfg(36, 36))
    assert abs(_on_screen_rows(clock, _size_cfg(36, text_pt)) - base) <= 1.0


def test_clock_size_moves_the_clock_alone():
    clock = (("fixed", (("12:34", 10),), (2, 0)),)
    small = _on_screen_rows(clock, _size_cfg(18, 36))
    big = _on_screen_rows(clock, _size_cfg(72, 36))
    assert small < _on_screen_rows(clock, _size_cfg(36, 36)) < big


def test_clock_size_defaults_to_the_standard_size_and_is_clamped():
    assert settings.clean(None)["clock_font_size"] == settings.MESSAGE_FONT_REF_PT
    assert settings.clean({"clock_font_size": 500})["clock_font_size"] == 144.0
    assert settings.clean({"clock_font_size": 1})["clock_font_size"] == 8.0
    assert rain_message.text_style({"clock_font_size": 72})[4] == 2.0
