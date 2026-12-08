"""Fine depth (surfaces.fine_disparity) and the flow grid laid on it (flow_field.tables `fine`)."""

import numpy as np

from digital_rain import flow_field, surfaces


def test_spans_cover_the_length_and_overlap():
    starts = surfaces._spans(1000, 400)
    assert starts[0] == 0 and starts[-1] + 400 == 1000
    gaps = np.diff(starts)
    assert (gaps <= 400 * (1.0 - surfaces.FINE_OVERLAP) + 1).all()
    assert surfaces._spans(300, 400) == [0]


def test_feather_ramps_only_where_another_tile_lies():
    w = surfaces._feather(20, True, False, 5)
    assert w[0] < 0.2 and w[-1] == 1.0 and (np.diff(w) >= 0).all()
    assert (surfaces._feather(20, False, False, 5) == 1.0).all()


def test_fine_disparity_runs_crops_in_the_models_shape_and_keeps_the_broad_shape():
    h, w = 600, 1600  # wider than the model's 518x392, so it takes several crops
    ys, xs = np.mgrid[0:h, 0:w].astype(np.float32)
    truth = 0.2 + 0.6 * ys / h + 0.05 * np.sin(xs / 7.0) + 0.03 * np.sin(xs / 1.5)  # slope, ripples
    rgb = np.zeros((h, w, 3), np.uint8)
    shapes = []

    # each crop answers the truth at its place, rescaled (the network's own scale and offset)
    starts = {}

    def predict_at(crop):
        key = len(shapes)
        shapes.append(crop.shape[:2])
        y0, x0 = starts[key]
        return 3.0 * truth[y0 : y0 + crop.shape[0], x0 : x0 + crop.shape[1]] + 1.0

    tw = round(h * 518 / 392)
    keys = [(0, x0) for x0 in surfaces._spans(w, tw)]
    starts.update(dict(enumerate(keys)))
    coarse = surfaces.resize(truth, 96, 256)
    fine = surfaces.fine_disparity(rgb, predict_at, (518, 392), coarse)
    assert max(fine.shape) == surfaces.FINE_SIZE
    assert all(abs(cw / ch - 518 / 392) < 0.01 for ch, cw in shapes)
    want = surfaces.resize(truth, *fine.shape)
    # the crops' scale and offset are fitted away, and the ripples the coarse map lost come back
    # without the ones it kept counted twice
    err = np.abs(fine - want)[4:-4, 4:-4].mean()
    assert err < 0.5 * np.abs(surfaces.resize(coarse, *fine.shape) - want)[4:-4, 4:-4].mean()
    assert err < 0.01


def test_the_fine_map_is_cached_beside_the_coarse_one(tmp_path, monkeypatch):
    monkeypatch.setenv(surfaces.CACHE_ENV, str(tmp_path / "cache"))
    picture = str(tmp_path / "a.jpg")
    open(picture, "wb").close()
    coarse = np.linspace(0, 1, 64, dtype=np.float32).reshape(8, 8)
    fine = surfaces.resize(coarse, 32, 32)
    surfaces._store(picture, coarse, fine)
    assert surfaces._load_fine(picture).shape == (32, 32)
    surfaces._store(picture, coarse)
    assert surfaces._load_fine(picture) is None


def _slope(h, w):
    ys = np.mgrid[0:h, 0:w][0].astype(np.float32)
    return (0.2 + 0.6 * ys / h).astype(np.float32)


def test_the_grid_keeps_its_spacing_at_any_number_of_texels():
    # the solve's pull toward zero scales with the texel, so a finer map is not squeezed
    spacing = []
    for scale in (1, 4):
        h, w = 24 * scale, 32 * scale
        vx, vy = np.zeros((h, w), np.float32), np.ones((h, w), np.float32)
        size = np.ones((h, w), np.float32)
        v, _u = flow_field.grid(vx, vy, size, _slope(h, w), np.zeros((h, w)), float(scale))
        spacing.append(np.diff(v, axis=0).mean() * h)
    assert np.isclose(spacing[0], spacing[1], rtol=0.05)
    assert np.isclose(spacing[1], 1.0, rtol=0.05)


def test_tables_on_a_fine_map_have_its_size_and_cover_the_same():
    h, w = 48, 64
    d = _slope(h, w)
    ys, xs = np.mgrid[0:h, 0:w].astype(np.float32)
    d = np.clip(d + 0.4 * np.exp(-(((xs - 32) / 14) ** 2 + ((ys - 30) / 12) ** 2)), 0, 1)
    d[: h // 6] = 0.0
    open_mask = (d <= 0.0).astype(np.float32)
    view = {"pitch": 0.0, "roll": 0.0, "vfov": 50.0, "structure": 0.8}
    coarse = flow_field.tables(d, open_mask, view, None)[0]
    fine = flow_field.tables(d, open_mask, view, None, fine=surfaces.resize(d, 4 * h, 4 * w))[0]
    assert fine.shape == (4 * h, 4 * w, 4)
    assert abs((fine[..., 2] > 0).mean() - (coarse[..., 2] > 0).mean()) < 0.1
