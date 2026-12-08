"""Flow grid (flow_field.py): directions down surfaces, the hand-backs to today's grid, and the
(V, U) grid the shader lays glyphs on. Synthetic disparity maps, small enough to run fast."""

import numpy as np

from digital_rain import flow_field, surfaces

H, W = 48, 64
LEVEL = {"pitch": 0.0, "roll": 0.0, "vfov": 50.0, "structure": 0.8}


def _coords():
    ys, xs = np.mgrid[0:H, 0:W].astype(np.float32)
    return (xs + 0.5) / W, (ys + 0.5) / H


def _mountain():
    """A mountain with a level camera: a peak at the top middle, its flanks falling away to either
    side and toward the viewer, over ground that gets nearer toward the bottom."""
    u, v = _coords()
    peak = 0.5 * (1.0 - (np.abs(u - 0.5) * 2.0) ** 0.6) * (1.0 - v)
    return np.clip(0.15 + 0.5 * v + peak, 0.0, 1.0).astype(np.float32)


def _wall():
    """A flat upright wall facing the camera."""
    return np.full((H, W), 0.4, np.float32)


def _dome():
    """A dome seen from straight above (a car roof): nearest in the middle."""
    u, v = _coords()
    return np.clip(
        0.2 + 0.7 * (1 - ((u - 0.5) / 0.45) ** 2 - ((v - 0.55) / 0.6) ** 2), 0, 1
    ).astype(np.float32)


def test_camera_trust_follows_pitch_roll_and_how_sure_geocalib_is():
    ground = np.tile(np.linspace(0.1, 0.9, H, dtype=np.float32)[:, None], (1, W))
    assert flow_field.camera_trusted(LEVEL, ground)
    steep = dict(LEVEL, pitch=30.0)
    assert flow_field.camera_trusted(steep, ground)
    assert not flow_field.camera_trusted(dict(steep, structure=0.4), ground)
    assert not flow_field.camera_trusted(dict(LEVEL, pitch=50.0), ground)
    assert not flow_field.camera_trusted(dict(LEVEL, roll=15.0), ground)


def test_a_plane_measures_flat_and_a_crease_does_not():
    u, _v = _coords()
    assert flow_field._flat(_wall())[8:-8, 8:-8].min() > 0.9
    crease = (0.3 + np.abs(u - 0.5)).astype(np.float32)
    assert flow_field._flat(crease)[:, W // 2 - 2 : W // 2 + 2].mean() < 0.5


def test_mountain_flanks_run_down_and_away_from_the_peak():
    disparity = _mountain()
    assert flow_field.camera_trusted(LEVEL, disparity)
    vx, vy, steep = flow_field.directions(disparity, LEVEL, None)
    rows = slice(H // 4, 3 * H // 4)
    left = np.s_[rows, W // 4 - 4 : W // 4 + 4]
    right = np.s_[rows, 3 * W // 4 - 4 : 3 * W // 4 + 4]
    assert steep[left].mean() > flow_field.FLAT_HANDBACK
    assert steep[right].mean() > flow_field.FLAT_HANDBACK
    # each flank's streams lean outward from the peak, not straight down the screen
    assert vx[left].mean() < -0.2 and vx[right].mean() > 0.2
    assert vy[left].mean() > 0.5 and vy[right].mean() > 0.5


def test_an_upright_flat_wall_keeps_todays_grid():
    _vx, _vy, steep = flow_field.directions(_wall(), LEVEL, None)
    assert steep[8:-8, 8:-8].max() < flow_field.FLAT_HANDBACK


def test_from_straight_above_rain_runs_off_to_the_outline():
    disparity = _dome()
    assert not flow_field.camera_trusted(LEVEL, disparity)
    vx, _vy, _steep = flow_field.directions(disparity, LEVEL, None)
    rows = slice(H // 2 - 4, H // 2 + 4)
    assert vx[rows, 8:16].mean() < -0.5
    assert vx[rows, W - 16 : W - 8].mean() > 0.5


def test_grid_v_runs_with_the_streams_and_u_across_them():
    vx, vy = np.zeros((H, W), np.float32), np.ones((H, W), np.float32)
    size = np.ones((H, W), np.float32)
    v, u = flow_field.grid(vx, vy, size, np.full((H, W), 0.5, np.float32), np.zeros((H, W)))
    dv_down = np.diff(v, axis=0).mean()
    du_right = np.diff(u, axis=1).mean()
    # one glyph cell per glyph size, in picture heights: 1 / H per texel at size 1
    assert np.isclose(dv_down, 1.0 / H, rtol=0.05)
    assert abs(np.diff(v, axis=1)).max() < 0.1 / H
    assert abs(du_right) > 0.9 / H
    assert abs(np.diff(u, axis=0)).max() < 0.1 / H


def test_a_square_grid_is_not_distorted():
    u, v = _coords()
    size = np.ones((H, W), np.float32)
    # one glyph cell per glyph size both ways, in picture heights
    gv, gu = v.astype(np.float32), (u * W / H).astype(np.float32)
    _lv, kv = flow_field.level(gv, size)
    _lu, ku = flow_field.level(gu, size)
    bad = flow_field.distortion(gv, gu, size, kv, ku)[0]
    assert bad[4:-4, 4:-4].max() < 1.0


def test_tables_draw_the_mountain_and_hand_back_open_background():
    disparity = _mountain()
    disparity[: H // 6] = 0.0
    open_mask = (disparity <= 0.0).astype(np.float32)
    out = flow_field.tables(disparity, open_mask, LEVEL, None)
    assert out is not None
    table, (v_min, v_max) = out
    assert table.shape == (H, W, 4) and table.dtype == np.float32
    assert v_max > v_min
    size = table[..., 2]
    assert (size[open_mask > 0.5] == 0.0).all()
    assert (size > 0.0).mean() > 0.2


def test_tables_keep_the_grid_before_its_levels_and_the_levels_apart():
    # scaled in the table, a level's edge is a jump the texture filter smears into a seam
    disparity = _mountain()
    disparity[: H // 6] = 0.0
    open_mask = (disparity <= 0.0).astype(np.float32)
    table, _ = flow_field.tables(disparity, open_mask, LEVEL, None)
    code = table[..., 3]
    assert (code == np.round(code)).all()
    kv = code // flow_field.LEVEL_CODE - flow_field.MAX_LEVEL
    ku = code % flow_field.LEVEL_CODE - flow_field.MAX_LEVEL
    assert (np.abs(kv) <= flow_field.MAX_LEVEL).all() and (np.abs(ku) <= flow_field.MAX_LEVEL).all()
    on = table[..., 2] > 0.0
    for raw in (table[..., 0], table[..., 1]):
        step = np.abs(np.diff(raw, axis=1))[on[:, 1:] & on[:, :-1]]
        assert step.max() < 20.0 * np.median(step) + 1e-6


def test_tables_keep_todays_grid_for_patterns_and_pictures_with_no_surface():
    disparity = _mountain()
    open_mask = np.zeros((H, W), np.float32)
    pattern = dict(LEVEL, structure=surfaces.PATTERN_STRUCTURE / 2)
    assert flow_field.tables(disparity, open_mask, pattern, None) is None
    flat = np.full((H, W), 0.3, np.float32)
    rolled = dict(LEVEL, roll=flow_field.CONFUSED_ROLL + 5.0)
    assert flow_field.tables(flat, open_mask, rolled, None) is None
    # a text poster on black: GeoCalib unsure of the pitch and finding few lines
    weak = surfaces.VIEW_TRUST + 1.0, flow_field.WEAK_STRUCTURE - 0.1
    poster = dict(LEVEL, pitch_unc=weak[0], structure=weak[1])
    assert flow_field.tables(flat, open_mask, poster, None) is None
    # sure of the pitch, or finding lines enough, it is a real scene and keeps its flow
    sure = dict(poster, pitch_unc=surfaces.VIEW_TRUST - 1.0)
    lined = dict(poster, structure=flow_field.WEAK_STRUCTURE + 0.1)
    assert flow_field.tables(flat, open_mask, sure, None) is not None
    assert flow_field.tables(flat, open_mask, lined, None) is not None


def test_sharpness_is_low_where_the_picture_is_out_of_focus():
    rng = np.random.default_rng(1)
    lum = rng.random((128, 128)).astype(np.float32)
    lum[:, :64] = surfaces._blur2(lum[:, :64], 4.0)
    sharp = flow_field.sharpness(lum, (32, 32))
    assert sharp[:, 4:12].mean() < sharp[:, 20:28].mean()


def test_coherence_is_high_for_one_direction_and_low_for_noise():
    rng = np.random.default_rng(1)
    ones = np.ones((40, 40), np.float32)
    assert flow_field.coherence(0.0 * ones, ones, ones)[10:30, 10:30].min() > 0.99
    # straight against itself is the same stream line
    fy = np.where(rng.random((40, 40)) < 0.5, 1.0, -1.0).astype(np.float32)
    assert flow_field.coherence(0.0 * ones, fy, ones)[10:30, 10:30].min() > 0.99
    a = rng.random((40, 40)) * 2 * np.pi
    noisy = flow_field.coherence(np.cos(a), np.sin(a), ones)[10:30, 10:30]
    assert noisy.mean() < flow_field.COHERENT[0]
