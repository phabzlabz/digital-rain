"""A preview child leaves when its strip settles at another size, so the settings
window restarts it at the right one."""

from digital_rain.windows.rain_saver import StripWatch


def test_same_size_never_changes():
    watch = StripWatch((900, 178))
    assert not any(watch.changed((900, 178)) for _ in range(5))


def test_a_new_size_must_hold_for_two_polls():
    watch = StripWatch((900, 178))
    assert not watch.changed((2300, 178))
    assert watch.changed((2300, 178))


def test_a_drag_in_progress_never_triggers():
    watch = StripWatch((900, 178))
    assert not any(watch.changed((900 + 40 * i, 178)) for i in range(1, 20))


def test_returning_to_the_drawn_size_forgets_the_change():
    watch = StripWatch((900, 178))
    assert not watch.changed((1000, 178))
    assert not watch.changed((900, 178))
    assert not watch.changed((1000, 178))


def test_height_alone_counts():
    watch = StripWatch((900, 178))
    assert not watch.changed((900, 300))
    assert watch.changed((900, 300))
