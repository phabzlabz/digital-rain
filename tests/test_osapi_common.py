from digital_rain.osapi import common


def mon(x, y, w, h, dpi=1.0, id="A"):
    return dict(x=x, y=y, w=w, h=h, dpi=dpi, id=id)


def test_virtual_bounds_spans_all_monitors_including_negative_origin():
    mons = [mon(0, 0, 1920, 1080), mon(-1280, 100, 1280, 1024), mon(1920, -200, 800, 600)]
    assert common.virtual_bounds(mons) == (-1280, -200, 4000, 1324)


def test_virtual_bounds_single_monitor():
    assert common.virtual_bounds([mon(0, 0, 800, 600)]) == (0, 0, 800, 600)


def test_clamp_dpi_limits_to_the_tuned_range():
    assert common.clamp_dpi(0.1) == common.MIN_DPI_SCALE
    assert common.clamp_dpi(10) == common.MAX_DPI_SCALE
    assert common.clamp_dpi(1.5) == 1.5


def test_dedupe_ids_suffixes_repeats_in_order():
    mons = [
        mon(0, 0, 1, 1, id="X"),
        mon(1, 0, 1, 1, id="X"),
        mon(2, 0, 1, 1, id="Y"),
        mon(3, 0, 1, 1, id="X"),
    ]
    assert [m["id"] for m in common.dedupe_ids(mons)] == ["X", "X|2", "Y", "X|3"]


def test_valid_refresh_rate_keeps_plausible_values_only():
    assert common.valid_refresh_rate(144, 60) == 144
    assert common.valid_refresh_rate(common.MIN_REFRESH_HZ, 60) == common.MIN_REFRESH_HZ
    assert common.valid_refresh_rate(0, 60) == 60
    assert common.valid_refresh_rate(common.MAX_REFRESH_HZ + 1, 60) == 60


def test_monitor_signature_rounds_dpi_and_changes_with_layout():
    a = [mon(0, 0, 100, 100, 1.5004)]
    b = [mon(0, 0, 100, 100, 1.5001)]
    c = [mon(0, 0, 100, 100, 2.0)]
    assert common.monitor_signature(a) == common.monitor_signature(b)
    assert common.monitor_signature(a) != common.monitor_signature(c)
