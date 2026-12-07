"""How the camera looked at a picture: tilt (pitch, roll) and lens (vertical field of view), from
GeoCalib (Veicht et al., ECCV 2024; ETH Zurich, code Apache-2.0, weights CC BY 4.0).

GeoCalib's network predicts, for every pixel, the direction of "up" in the picture and the angle
of that pixel's ray above the horizontal (its latitude), with a confidence for each. A small
least-squares fit then finds the one pinhole camera (roll, pitch, focal length) that explains
those fields. The network runs through Core ML on macOS (mac/view_angle_coreml.py) and
onnxruntime elsewhere; the fit is GeoCalib's Levenberg-Marquardt step ported to numpy (the
shipped saver has no PyTorch).

What the saver takes from it (surfaces.apply_view): the height of the straight-ahead vanishing
point, where floors and ceilings converge, and whether the lens is so narrow that lines barely
converge at all (an isometric or telephoto view, which gets no fans). The roll is not used:
the fans stay level.
"""

import math
import os
import threading

import numpy as np

from digital_rain import resources

MODEL_NAME = "geocalib_fields_f16.onnx"
MODEL_ENV = "DIGITALRAIN_VIEW_MODEL"
SHORT_SIDE = 320  # GeoCalib's input: short side 320 ...
MULTIPLE = 32  # ... both sides a multiple of 32 ...
MAX_LONG = (
    1600  # ... long side at most this (the Core ML model's range): wider pictures are cropped
)
HUBER_SCALE = 1e-2  # GeoCalib's robust loss scale for both fields
FIT_STEPS = 30
NETWORK_THREADS = 1


def input_size(height, width):
    """(height, width) of the network input for a picture of this size: the short side SHORT_SIDE,
    the long side scaled to match and rounded to MULTIPLE (a slight stretch, at most half a
    multiple), at most MAX_LONG."""
    if height <= width:
        long_ = min(
            MAX_LONG, max(MULTIPLE, round(width * SHORT_SIDE / height / MULTIPLE) * MULTIPLE)
        )
        return SHORT_SIDE, long_
    long_ = min(MAX_LONG, max(MULTIPLE, round(height * SHORT_SIDE / width / MULTIPLE) * MULTIPLE))
    return long_, SHORT_SIDE


def prepare(rgb):
    """The picture as the network wants it: float32 (h, w, 3), 0..255, and the share of the
    picture's height and width it covers (1.0 unless a long picture was cut to MAX_LONG)."""
    from digital_rain import surfaces  # the shared resampler

    height, width = rgb.shape[:2]
    h, w = input_size(height, width)
    # crop the long side when even MAX_LONG cannot keep the aspect (wider than 5:1)
    keep_w = min(1.0, (w / h) / (width / height)) if width >= height else 1.0
    keep_h = min(1.0, (h / w) / (height / width)) if height > width else 1.0
    y0 = int(round(height * (1.0 - keep_h) / 2))
    x0 = int(round(width * (1.0 - keep_w) / 2))
    part = rgb[y0 : height - y0 or None, x0 : width - x0 or None]
    return surfaces.resize(part.astype(np.float32), h, w), keep_h, keep_w


def _model(params, px, py, cx, cy):
    """GeoCalib's perspective fields of a pinhole camera: unit up vectors and sin(latitude)."""
    roll, pitch, logf = params
    f = math.exp(logf)
    sr, cr, sp, cp = math.sin(roll), math.cos(roll), math.sin(pitch), math.cos(pitch)
    gx, gy, gz = -sr * cp, -cr * cp, sp  # Gravity.from_rp
    u, v = (px - cx) / f, (py - cy) / f
    upx, upy = gx - gz * u, gy - gz * v
    n = np.sqrt(upx * upx + upy * upy) + 1e-9
    slat = (u * gx + v * gy + gz) / np.sqrt(u * u + v * v + 1.0)
    return upx / n, upy / n, slat


def _huber_weight(squared):
    x = squared / HUBER_SCALE**2
    return np.where(x <= 1.0, 1.0, 1.0 / np.sqrt(x + 1e-8))


def fit(up, latitude, up_confidence, latitude_confidence, steps=FIT_STEPS):
    """Fit roll, pitch and focal length (pixels of the field) to the fields of one picture:
    up (2, h, w), latitude (h, w) in radians, confidences (h, w). Levenberg-Marquardt on GeoCalib's
    residuals (up vector difference, sin latitude difference), Huber-weighted and weighted by the
    confidences, from roll 0, pitch 0 and focal 0.7 * the long side. -> dict(roll, pitch, f,
    vfov, pitch_unc) with angles in radians; pitch_unc is the standard deviation of the pitch
    from the inverse Hessian, as GeoCalib reports it."""
    h, w = latitude.shape
    ys, xs = np.mgrid[0:h, 0:w]
    px, py = xs.ravel().astype(np.float64), ys.ravel().astype(np.float64)
    cx, cy = w / 2.0, h / 2.0
    ux = up[0].ravel().astype(np.float64)
    uy = up[1].ravel().astype(np.float64)
    norm = np.sqrt(ux * ux + uy * uy) + 1e-9
    ux, uy = ux / norm, uy / norm
    slat = np.sin(latitude.ravel().astype(np.float64))
    cu = up_confidence.ravel().astype(np.float64)
    cl = latitude_confidence.ravel().astype(np.float64)

    def residuals(p):
        mx, my, ml = _model(p, px, py, cx, cy)
        return ux - mx, uy - my, slat - ml

    def linearise(p):
        rx, ry, rl = residuals(p)
        weight_up = _huber_weight(rx * rx + ry * ry) * cu
        weight_lat = _huber_weight(rl * rl) * cl
        r = np.concatenate([rx, ry, rl])
        weights = np.concatenate([weight_up, weight_up, weight_lat])
        jac = np.empty((r.size, 3))
        for k in range(3):
            q = np.array(p, np.float64)
            q[k] += 1e-5
            jac[:, k] = (np.concatenate(residuals(q)) - r) / 1e-5
        return float((weights * r * r).sum()), jac, r, weights

    p = np.array([0.0, 0.0, math.log(0.7 * max(h, w))])
    damping = 0.1
    cost, jac, r, weights = linearise(p)
    for _ in range(steps):
        hess = jac.T @ (weights[:, None] * jac)
        grad = jac.T @ (weights * r)
        step = np.linalg.solve(hess + damping * np.diag(np.diag(hess)) + 1e-9 * np.eye(3), -grad)
        trial = p + step
        trial_cost, trial_jac, trial_r, trial_weights = linearise(trial)
        if trial_cost < cost:
            p, cost, jac, r, weights = trial, trial_cost, trial_jac, trial_r, trial_weights
            damping = max(damping / 10.0, 1e-6)
            if np.abs(step).max() < 1e-7:
                break
        else:
            damping = min(damping * 10.0, 1e2)
    hess = jac.T @ (weights[:, None] * jac)
    try:
        cov = np.linalg.inv(hess)
        pitch_unc = math.sqrt(max(float(cov[1, 1]), 0.0))
    except np.linalg.LinAlgError:
        pitch_unc = math.inf
    f = math.exp(p[2])
    return dict(
        roll=float(p[0]),
        pitch=float(p[1]),
        f=f,
        vfov=2.0 * math.atan(h / (2.0 * f)),
        pitch_unc=pitch_unc,
        height=h,
    )


def structure(rgb):
    """How much of a picture's contrast is large-scale layout rather than fine detail: the variance
    of 16-pixel block means over the variance of the pixels, on a grey copy at most 512 pixels on a
    side. A scene (sky over ground, a lit street) scores 0.4 and up; an all-over repeating pattern
    (a doodle wallpaper, formula sheets) under 0.1."""
    grey = np.asarray(rgb, np.float32)
    if grey.ndim == 3:
        grey = grey[..., :3] @ np.array([0.299, 0.587, 0.114], np.float32)
    step = max(1, int(math.ceil(max(grey.shape) / 512.0)))
    grey = grey[::step, ::step]
    b = 16
    h, w = grey.shape[0] // b * b, grey.shape[1] // b * b
    if h == 0 or w == 0:
        return 1.0
    grey = grey[:h, :w]
    total = float(grey.var())
    if total <= 1e-6:
        return 1.0
    return float(grey.reshape(h // b, b, w // b, b).mean(axis=(1, 3)).var()) / total


def view_from_fit(result, keep_h=1.0):
    """What the saver keeps of a fit, in picture terms: the straight-ahead vanishing point's height
    as a share of the picture height (0 top, 1 bottom; outside 0..1 when it lies off the frame:
    a camera looking up has it below, one looking down above), the vertical field of view of the
    whole picture, and the pitch, roll and pitch uncertainty, in degrees. Positive pitch: up."""
    h = result["height"]
    offset = result["f"] * math.tan(result["pitch"]) / h  # below the centre, in field heights
    return dict(
        point_y=0.5 + offset * keep_h,
        vfov=math.degrees(2.0 * math.atan(h / keep_h / (2.0 * result["f"]))),
        pitch=math.degrees(result["pitch"]),
        roll=math.degrees(result["roll"]),
        pitch_unc=math.degrees(result["pitch_unc"]),
    )


def model_path():
    """The ONNX model file, or None: DIGITALRAIN_VIEW_MODEL, else the copy in assets/models."""
    for candidate in (os.environ.get(MODEL_ENV), resources.asset_path("models", MODEL_NAME)):
        if candidate and os.path.isfile(candidate):
            return candidate
    return None


_session = None
_session_key = None
_session_lock = threading.Lock()


def _get_session(model):
    """One onnxruntime session per model file, kept for the process."""
    global _session, _session_key
    import onnxruntime

    with _session_lock:
        if _session is None or _session_key != model:
            options = onnxruntime.SessionOptions()
            options.intra_op_num_threads = NETWORK_THREADS  # never compete with the render loop
            options.inter_op_num_threads = 1
            _session = onnxruntime.InferenceSession(
                model, options, providers=["CPUExecutionProvider"]
            )
            _session_key = model
        return _session


def fields_onnx(picture, model):
    """The four GeoCalib fields of a prepared picture (prepare) through onnxruntime."""
    session = _get_session(model)
    x = (picture / 255.0).transpose(2, 0, 1)[None].astype(np.float32)
    up, latitude, up_conf, lat_conf = session.run(None, {"image": x})
    return up[0], latitude[0, 0], up_conf[0], lat_conf[0]


def backend():
    """Which network runs here: 'coreml' (macOS, in process), 'onnx' or None."""
    try:
        from digital_rain.mac import view_angle_coreml

        if view_angle_coreml.available():
            return "coreml"
    except ImportError:
        pass
    if model_path() is not None:
        try:
            import onnxruntime  # noqa: F401

            return "onnx"
        except ImportError:
            pass
    return None


def estimate(rgb, which):
    """The view of an RGB uint8 picture (view_from_fit), with the network `which` ('coreml' or
    'onnx'). Slow (about a second for the network and half a second for the fit): call it from a
    background thread only. Raises ImportError or OSError when the network cannot run."""
    picture, keep_h, _keep_w = prepare(rgb)
    if which == "coreml":
        from digital_rain.mac import view_angle_coreml

        fields = view_angle_coreml.predict(picture)
    else:
        model = model_path()
        if model is None:
            raise OSError("no view model")
        fields = fields_onnx(picture, model)
    view = view_from_fit(fit(*fields), keep_h)
    view["structure"] = structure(rgb)
    return view
