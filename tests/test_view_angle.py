"""view_angle (GeoCalib's fit ported to numpy) and how surfaces uses the view it gives."""

import math

import numpy as np
import pytest

from digital_rain import surfaces, view_angle


def _fields(roll_deg, pitch_deg, vfov_deg, h=48, w=80):
    """The perfect fields of a pinhole camera, as the network would predict them."""
    f = h / 2.0 / math.tan(math.radians(vfov_deg) / 2.0)
    ys, xs = np.mgrid[0:h, 0:w]
    params = (math.radians(roll_deg), math.radians(pitch_deg), math.log(f))
    upx, upy, slat = view_angle._model(params, xs.astype(float), ys.astype(float), w / 2.0, h / 2.0)
    up = np.stack([upx, upy]).astype(np.float32)
    latitude = np.arcsin(np.clip(slat, -1.0, 1.0)).astype(np.float32)
    ones = np.ones((h, w), np.float32)
    return up, latitude, ones, ones


@pytest.mark.parametrize("roll,pitch,vfov", [(0, 0, 40), (4, 12, 55), (-3, -20, 30)])
def test_fit_recovers_the_camera_of_perfect_fields(roll, pitch, vfov):
    r = view_angle.fit(*_fields(roll, pitch, vfov))
    assert math.degrees(r["roll"]) == pytest.approx(roll, abs=0.3)
    assert math.degrees(r["pitch"]) == pytest.approx(pitch, abs=0.3)
    assert math.degrees(r["vfov"]) == pytest.approx(vfov, abs=1.0)
    assert r["pitch_unc"] < math.radians(1.0)


def test_noisy_fields_give_a_larger_pitch_uncertainty():
    up, latitude, uc, lc = _fields(0, 5, 40)
    clean = view_angle.fit(up, latitude, uc, lc)["pitch_unc"]
    noisy = view_angle.fit(up, latitude, uc * 0.05, lc * 0.05)["pitch_unc"]
    assert noisy > 3 * clean


def test_looking_up_puts_the_straight_ahead_point_below_the_centre():
    up_view = view_angle.view_from_fit(view_angle.fit(*_fields(0, 15, 40)))
    down_view = view_angle.view_from_fit(view_angle.fit(*_fields(0, -15, 40)))
    assert up_view["point_y"] > 0.5 > down_view["point_y"]
    # tan(15) * f / h with f = h / 2 / tan(20): 0.368 of the height below the centre
    assert up_view["point_y"] == pytest.approx(
        0.5 + math.tan(math.radians(15)) / 2 / math.tan(math.radians(20)), abs=0.01
    )


def test_input_size_keeps_a_320_short_side_and_multiples_of_32():
    assert view_angle.input_size(1080, 1920) == (320, 576)
    assert view_angle.input_size(720, 1720) == (320, 768)
    assert view_angle.input_size(1920, 1080) == (576, 320)
    assert view_angle.input_size(100, 2000) == (320, view_angle.MAX_LONG)


def test_prepare_crops_only_pictures_wider_than_the_model_takes():
    picture, keep_h, keep_w = view_angle.prepare(np.zeros((90, 160, 3), np.uint8))
    assert picture.shape == (320, 576, 3) and keep_h == 1.0 and keep_w == 1.0
    picture, keep_h, keep_w = view_angle.prepare(np.zeros((50, 1000, 3), np.uint8))
    assert picture.shape == (320, view_angle.MAX_LONG, 3) and keep_w < 1.0


def _detected(vanishing):
    labels = np.full((40, 60), surfaces.FLOOR, np.uint8)
    plane = surfaces.Plane(surfaces.FLOOR, 0.0, 1.0, 0.0, 0.8)
    return surfaces.Detected(labels, (plane,), vanishing, np.zeros((40, 60), np.float32), 0)


def _view(point_y=0.62, vfov=40.0, pitch_unc=2.0, pitch=0.0, roll=0.0, structure=0.8):
    return dict(
        point_y=point_y, vfov=vfov, pitch=pitch, roll=roll, pitch_unc=pitch_unc, structure=structure
    )


def test_apply_view_moves_a_guessed_point_to_the_centre_column_at_the_view_height():
    guessed = _detected((0.3, 0.2, surfaces.ESTIMATE_CONFIDENCE))
    assert surfaces.apply_view(guessed, _view()).vanishing == pytest.approx(
        (0.5, 0.62, surfaces.ESTIMATE_CONFIDENCE)
    )
    assert surfaces.apply_view(guessed, _view(), centre_x=0.45).vanishing[0] == pytest.approx(0.45)


def test_apply_view_keeps_the_column_the_planes_fixed():
    fixed = _detected((0.3, 0.2, 1.0))
    assert surfaces.apply_view(fixed, _view()).vanishing == pytest.approx((0.3, 0.62, 1.0))


def test_apply_view_leaves_the_point_alone_when_the_view_is_unsure():
    guessed = _detected((0.3, 0.2, surfaces.ESTIMATE_CONFIDENCE))
    unsure = _view(pitch_unc=surfaces.VIEW_TRUST + 1.0)
    assert surfaces.apply_view(guessed, unsure).vanishing == (
        0.3,
        0.2,
        surfaces.ESTIMATE_CONFIDENCE,
    )
    assert surfaces.apply_view(guessed, None) is guessed


def test_a_narrow_lens_draws_no_fans():
    guessed = _detected((0.3, 0.2, surfaces.ESTIMATE_CONFIDENCE))
    narrow = surfaces.apply_view(guessed, _view(vfov=surfaces.NARROW_LENS - 1.0))
    assert narrow.vanishing is None
    assert not surfaces.fan_regions(narrow)[1]


def test_a_point_far_off_the_frame_is_held_near_it():
    guessed = _detected((0.3, 0.2, surfaces.ESTIMATE_CONFIDENCE))
    above = surfaces.apply_view(guessed, _view(point_y=-2.0)).vanishing
    below = surfaces.apply_view(guessed, _view(point_y=3.0)).vanishing
    assert above[1] == pytest.approx(-surfaces.VIEW_CLAMP)
    assert below[1] == pytest.approx(1.0 + surfaces.VIEW_CLAMP)


@pytest.mark.parametrize(
    "view",
    [
        _view(structure=surfaces.PATTERN_STRUCTURE / 2),  # an all-over repeating pattern
        _view(pitch=surfaces.VIEW_PITCH + 5.0),  # a close-up read as a steep camera
        _view(pitch=-(surfaces.VIEW_PITCH + 5.0)),
        _view(roll=surfaces.VIEW_ROLL + 5.0),  # a poster read as a tilted camera
    ],
)
def test_pictures_with_no_real_camera_keep_the_planes_point(view):
    guessed = _detected((0.3, 0.2, surfaces.ESTIMATE_CONFIDENCE))
    assert surfaces.apply_view(guessed, view).vanishing == (0.3, 0.2, surfaces.ESTIMATE_CONFIDENCE)


def test_structure_tells_a_repeating_pattern_from_a_scene():
    rng = np.random.default_rng(1)
    pattern = rng.integers(0, 256, (360, 640, 3)).astype(np.uint8)
    scene = np.zeros((360, 640, 3), np.uint8)
    scene[:180] = 200  # bright sky over dark ground
    scene[180:] = 40
    scene = np.clip(scene + rng.integers(0, 20, scene.shape), 0, 255).astype(np.uint8)
    assert view_angle.structure(pattern) < surfaces.PATTERN_STRUCTURE
    assert view_angle.structure(scene) > 0.9
    assert view_angle.structure(np.zeros((40, 40, 3), np.uint8)) == 1.0


def test_the_view_is_cached_beside_the_disparity_map_and_used_by_lookup(tmp_path, monkeypatch):
    monkeypatch.setenv(surfaces.CACHE_ENV, str(tmp_path / "cache"))
    picture = tmp_path / "p.png"
    picture.write_bytes(b"not decoded here")
    disparity = np.tile(np.linspace(0.0, 1.0, 40, dtype=np.float32)[:, None], (1, 60))
    surfaces._store(str(picture), disparity)
    assert surfaces._load_view(str(picture)) is None
    assert surfaces.lookup(str(picture)).vanishing[1] != pytest.approx(0.7)
    surfaces._store_view(str(picture), _view(point_y=0.7))
    assert surfaces._load_view(str(picture))["point_y"] == 0.7
    assert surfaces.lookup(str(picture)).vanishing == pytest.approx(
        (0.5, 0.7, surfaces.ESTIMATE_CONFIDENCE)
    )


def test_ground_slope_tells_looking_down_from_a_level_scene():
    rows = np.linspace(0.0, 1.0, 40, dtype=np.float32)[:, None]
    level = np.tile(rows, (1, 60))  # nearer toward the bottom
    flat = np.full((40, 60), 0.5, np.float32)
    flat[:20] = np.tile(rows[:20], (1, 60))  # ground seen from above: no change down the bottom
    falling = np.tile(1.0 - rows, (1, 60))
    assert surfaces.ground_slope(level) > 0.5
    assert not surfaces.top_down(level)
    assert surfaces.ground_slope(flat) == pytest.approx(0.0, abs=1e-6)
    assert surfaces.top_down(falling)
    assert surfaces.ground_slope(np.zeros((1, 10), np.float32)) == 0.0


def test_lookup_draws_no_fans_when_looking_straight_down(tmp_path, monkeypatch):
    monkeypatch.setenv(surfaces.CACHE_ENV, str(tmp_path / "cache"))
    picture = tmp_path / "p.png"
    picture.write_bytes(b"not decoded here")
    falling = np.tile(np.linspace(1.0, 0.0, 40, dtype=np.float32)[:, None], (1, 60))
    surfaces._store(str(picture), falling)
    surfaces._store_view(str(picture), _view(point_y=0.7))
    assert surfaces.lookup(str(picture)).vanishing is None


def test_fill_cache_skips_the_view_without_a_backend(tmp_path, monkeypatch):
    monkeypatch.setenv(surfaces.CACHE_ENV, str(tmp_path / "cache"))
    picture = tmp_path / "p.png"
    picture.write_bytes(b"x")
    surfaces._store(str(picture), np.zeros((8, 8), np.float32))
    monkeypatch.setattr(view_angle, "backend", lambda: None)
    assert surfaces.fill_cache(
        str(picture), lambda *_: pytest.fail("decoded a picture for nothing")
    )
    assert surfaces._load_view(str(picture)) is None
