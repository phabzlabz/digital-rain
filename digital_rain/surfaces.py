"""Surface detection for the picture layer: which parts of a photograph are a floor, a wall or
a ceiling, and where the walls and the floor converge.

The picture layer's grid mode draws a corridor out of a photograph (walls and floor in
perspective, everything else flat). That needs a label for every part of the picture, which a
plain image cannot give. A monocular depth network (Depth Anything V2 Small, Apache 2.0) gives a
relative disparity map; on a flat surface disparity is an affine function of the image
coordinates, so sequential RANSAC finds the planes and the sign of each plane's gradient says
what it is. Anything that does not sit on a plane (a phone box, a cat, a chair, the sky) is
labelled frontal and drawn flat. The detector is plain numpy and takes the disparity map.

Packaging: Windows bundles the quantised ONNX model (assets/models) and onnxruntime, macOS a
Core ML conversion. The saver runs the network on a worker thread the first time it shows a
picture and caches the disparity map (a small .npz in `cache_dir()`), so each picture is analysed
once. Where neither network can run, `tools/dev/surface_cache.py` can fill the cache from another
Python; a picture with no cache entry is drawn by the older vanishing-point and depth-class path.
"""

import contextlib
import hashlib
import json
import math
import os
import threading
from collections import OrderedDict
from typing import NamedTuple

import numpy as np

from digital_rain import osapi, resources, view_angle

# Label codes, as written to the label texture (see FRONT .. CEILING and CODE_STEP).
FRONT, WALL_LEFT, WALL_RIGHT, FLOOR, CEILING = range(5)
KIND_NAMES = ("front", "wall left", "wall right", "floor", "ceiling")
CODE_STEP = 50  # label texture value = kind * CODE_STEP; 255 means "no detection"
NO_DETECTION = 255

DISPARITY_SIZE = 256  # long side of the cached disparity map and of the label map
# long side of the fine disparity map the flow grid is laid on (flow_field.tables `fine`), from
# crops of the picture (read at FINE_READ on its long side) in the network's own shape, each
# overlapping the next by FINE_OVERLAP of its width
FINE_SIZE = 1024
FINE_READ = 2048
FINE_OVERLAP = 0.3
NETWORK_THREADS = 1
MODEL_SIZE = 518  # the network's square input
PLANE_GRID = 96  # planes are found on this many points across and down
PLANE_TOLERANCE = 0.035  # disparity (0..1) a point may be off a plane and still be on it
LABEL_TOLERANCE = 1.5  # ... in units of the tolerance, when labelling every pixel
MAX_PLANES = 7
MIN_PLANE_SHARE = 0.05  # a plane needs this share of the points
RANSAC_TRIES = 1500
FRONTAL_SLOPE = 0.25  # |gradient| below this on both axes: faces the viewer
SLOPE_RATIO = 1.6  # one gradient axis this much steeper than the other classifies the plane
MIN_LINE_SLOPE = 0.15  # plane pairs whose gradients differ less than this meet in no usable line
VP_MARGIN = 0.6  # the vanishing point may lie this far outside the frame
VP_MAX_RMS = 0.06  # distance of the plane meeting lines from the vanishing point (picture shares)
VP_MIN_ANGLE = 0.25  # sine of the smallest angle between two meeting lines that fixes a point
SMOOTH_PASSES = 2
HORIZON_LOW, HORIZON_HIGH = 0.2, 0.8  # a guessed horizon stays in this band of the picture
ESTIMATE_CONFIDENCE = 0.55  # a vanishing point placed along one line, not fixed by two
# a perspective box (floor, walls, ceiling) needs this share of the picture on its surfaces; a
# picture that is mostly one object facing the viewer (a ship, a cat) has none, whatever the point
# found
MIN_BOX_SHARE = 0.5
# the fans also need the box to be sure of where it recedes: a vanishing point fixed by two meeting
# lines, the camera looking up, or a corridor (each side wall on this share of the picture). A box
# with only a guessed point (a patio under a table, a floor round a person) draws no fans.
CORRIDOR_WALL_SHARE = 0.2
# ... and the main wall plane on each side of a corridor must recede at least this steeply
# (disparity across the picture's width): a depth ramp the network makes of a graphic, a
# portrait's backdrop or a helmet is shallower than a real side wall
CORRIDOR_MIN_SLOPE = 0.8
# every box: at least this share of its surface labels on their own side of the vanishing point (a
# left wall left of it, a floor below it ...): surfaces that disagree with the point are not one box
MIN_SIDE_SHARE = 0.84
# a box has a wall: at least this share of the picture on the bigger side wall (a floor and a
# backdrop alone are a car or a landscape, not a street)
MIN_WALL_SHARE = 0.2
# ... and at most this share of ceiling (the shader draws no ceiling fans; a big "ceiling" is a sky
# ramp or a graphic)
MAX_CEILING_SHARE = 0.2

MODEL_NAME = "depth_anything_v2_small_q.onnx"
MODEL_ENV = "DIGITALRAIN_DEPTH_MODEL"
CACHE_ENV = "DIGITALRAIN_SURFACE_CACHE"
MEAN = np.array([0.485, 0.456, 0.406], np.float32)
STD = np.array([0.229, 0.224, 0.225], np.float32)


class Plane(NamedTuple):
    """disparity = a*u + b*v + c with u, v in 0..1 across and down the picture."""

    kind: int
    a: float
    b: float
    c: float
    share: float


class Detected(NamedTuple):
    labels: np.ndarray  # (h, w) uint8 kind per pixel
    planes: tuple
    vanishing: tuple | None  # (x, y, confidence) in picture shares, None: no usable point
    depth: np.ndarray | None = None  # (h, w) disparity 0 (far) .. 1 (near), the network's own
    # CAMERA_LEVEL or CAMERA_UP (looking up between buildings: rain comes at the camera)
    camera: int = 0
    # the ceiling labels fit one plane in the network's own depth (see _one_plane); worked out in
    # detect(), before the open background is taken out of the depth
    flat_ceiling: bool = True
    # the disparity at FINE_SIZE (see fine_disparity), padded like depth; None in older caches
    fine: np.ndarray | None = None


def cache_dir():
    """Where the cache is written: the saver's own folder (the container on the sandboxed Mac host,
    the only place it may write), or DIGITALRAIN_SURFACE_CACHE."""
    return os.environ.get(CACHE_ENV) or os.path.join(osapi.state_dir(), "surfaces")


def cache_dirs():
    """Folders searched for cached maps and the model, the written one first. Besides it, the
    settings folder (the sandbox may read any path, and tools/dev/surface_cache.py fills it from a
    normal shell)."""
    if os.environ.get(CACHE_ENV):
        return [os.environ[CACHE_ENV]]
    legacy = os.path.join(os.path.dirname(osapi.settings_read_path()), "surfaces")
    return [cache_dir()] + ([legacy] if legacy != cache_dir() else [])


# bumped when the cached maps change meaning: 2 = from the upright picture (EXIF orientation),
# 3 = with the fine map
CACHE_VERSION = "3"


def _cache_name(path):
    """Cache file name of one picture: keyed by its location, size and modification time, so an
    edited or replaced picture is analysed again."""
    info = os.stat(path)
    key = "%s|%d|%d|%s" % (os.path.abspath(path), info.st_size, info.st_mtime_ns, CACHE_VERSION)
    return hashlib.sha1(key.encode()).hexdigest()[:20] + ".npz"


def cache_path(path):
    """Where the cache file of a picture is written."""
    return os.path.join(cache_dir(), _cache_name(path))


def _cached_file(path):
    """The existing cache file of a picture in any searched folder, or None."""
    name = _cache_name(path)
    for folder in cache_dirs():
        candidate = os.path.join(folder, name)
        if os.path.isfile(candidate):
            return candidate
    return None


def _load_cached(path):
    found = _cached_file(path)
    if found is None:
        return None
    try:
        with np.load(found) as data:
            return data["disparity"].astype(np.float32)
    except OSError, ValueError, KeyError:
        return None


def _load_fine(path):
    found = _cached_file(path)
    if found is None:
        return None
    try:
        with np.load(found) as data:
            return data["fine"].astype(np.float32) if "fine" in data.files else None
    except OSError, ValueError, KeyError:
        return None


def _store(path, disparity, fine=None):
    os.makedirs(cache_dir(), exist_ok=True)
    target = cache_path(path)
    # unique per process and thread: several views write the same picture at once
    temp = "%s.%d.%d.tmp.npz" % (target, os.getpid(), threading.get_ident())
    try:
        maps = {"disparity": disparity.astype(np.float16)}
        if fine is not None:
            maps["fine"] = fine.astype(np.float16)
        np.savez(temp, **maps)
        os.replace(temp, target)
    except BaseException:
        with contextlib.suppress(OSError):
            os.remove(temp)
        raise


def _view_name(path):
    """Cache file name of a picture's view (view_angle), beside its disparity map."""
    return _cache_name(path)[: -len(".npz")] + ".view2.json"


def _load_view(path):
    """The cached view of a picture (view_angle.view_from_fit), or None."""
    name = _view_name(path)
    for folder in cache_dirs():
        candidate = os.path.join(folder, name)
        try:
            with open(candidate, encoding="utf-8") as fh:
                view = json.load(fh)
        except OSError, ValueError:
            continue
        if isinstance(view, dict) and all(
            isinstance(view.get(k), (int, float)) for k in ("point_y", "vfov", "pitch_unc")
        ):
            return view
    return None


def _store_view(path, view):
    os.makedirs(cache_dir(), exist_ok=True)
    target = os.path.join(cache_dir(), _view_name(path))
    temp = "%s.%d.%d.tmp" % (target, os.getpid(), threading.get_ident())
    try:
        with open(temp, "w", encoding="utf-8") as fh:
            json.dump(view, fh)
        os.replace(temp, target)
    except BaseException:
        with contextlib.suppress(OSError):
            os.remove(temp)
        raise


# apply_view: GeoCalib's view replaces the vanishing point's height when its pitch is known to
# within VIEW_TRUST degrees (one standard deviation). In a trial on 36 pictures, scenes with a
# real ground or eye level came in under about 5 degrees and abstract, painted or close-up
# pictures over it. A lens narrower than NARROW_LENS degrees (vertical field of view) makes lines
# barely converge: an isometric or long-lens view has no vanishing point to fan toward.
# 18 rather than 12: dense cities seen from high up with a long lens (14.5 degrees) fitted one
# floor plane over every building, and the fan raked rays across them; the 30 matrix-rain
# pictures run 12.3 to 15.2 and then 23 up, so nothing real sits near the line.
# A sweep of 204 wallpapers found GeoCalib confident but wrong on three kinds of picture with no
# real camera, which keep the planes' point: all-over repeating patterns (view_angle.structure
# under PATTERN_STRUCTURE; the two doodle wallpapers scored 0.04 and 0.08, real scenes 0.41 and
# up), and close-ups and posters, which it reads as a steep or tilted camera (pitch beyond
# VIEW_PITCH or roll beyond VIEW_ROLL degrees; level real scenes stayed within 10 and 8). A point
# off the frame is held within VIEW_CLAMP picture heights of it, so fans stay off the vertical.
VIEW_TRUST = 5.0
NARROW_LENS = 18.0
PATTERN_STRUCTURE = 0.2
VIEW_PITCH = 20.0
VIEW_ROLL = 10.0
VIEW_CLAMP = 1.0 / 3.0

# top_down: a camera looking straight down at flat ground (a car from above) has no vanishing
# point, yet GeoCalib reads it as level. On a level scene the ground nearest the camera is at the
# bottom, so disparity rises down the bottom half of the picture; looking down, it stays flat or
# falls. In the 204 sweep the median column slope of the bottom half, over the disparity range,
# was -0.85 and -0.40 on the two top-down car shots and -0.40 on a fire with no ground; the next
# was -0.29 and the middle picture scored 0.49. TOP_DOWN_SLOPE sits in that gap.
TOP_DOWN_SLOPE = -0.35


def apply_view(detected, view, centre_x=0.5):
    """`detected` with its vanishing point moved to the height the camera's view gives. `view` is
    view_angle.view_from_fit (None: unchanged). The point stays where the plane meeting lines fixed
    it across; a point only guessed goes to the picture's centre column (`centre_x` in the label
    map, which padding may shift), where a level camera's straight-ahead point lies. The roll is
    not used (the fans stay level). A narrow lens leaves no vanishing point, so nothing fans; an
    unsure view, a repeating pattern, or a steep or tilted camera leave the planes' point; a point
    off the frame is held within VIEW_CLAMP of it."""
    if view is None or detected.vanishing is None:
        return detected
    if view["vfov"] < NARROW_LENS:
        return detected._replace(vanishing=None)
    if not view["pitch_unc"] <= VIEW_TRUST:
        return detected
    if view.get("structure", 1.0) < PATTERN_STRUCTURE:
        return detected
    if abs(view.get("pitch", 0.0)) > VIEW_PITCH or abs(view.get("roll", 0.0)) > VIEW_ROLL:
        return detected
    y = float(view["point_y"])
    if not math.isfinite(y):
        return detected
    y = min(max(y, -VIEW_CLAMP), 1.0 + VIEW_CLAMP)
    x, _y, confidence = detected.vanishing
    if confidence <= ESTIMATE_CONFIDENCE:
        x = centre_x
    return detected._replace(vanishing=(float(x), y, float(confidence)))


def ground_slope(disparity):
    """Median over columns of the disparity slope down the bottom half of the map, over the
    map's disparity range (95th less 5th percentile). Positive on level ground, nearer at the
    bottom; flat or negative looking straight down."""
    disparity = np.asarray(disparity, np.float64)
    half = disparity[disparity.shape[0] // 2 :]
    if half.shape[0] < 2:
        return 0.0
    spread = np.percentile(disparity, 95) - np.percentile(disparity, 5) + 1e-6
    y = np.arange(half.shape[0]) / half.shape[0]
    y = y - y.mean()
    slopes = (y[:, None] * (half - half.mean(axis=0))).sum(axis=0) / (y**2).sum()
    return float(np.median(slopes) / spread)


def top_down(disparity):
    """True when the picture looks straight down at flat ground (see TOP_DOWN_SLOPE)."""
    return ground_slope(disparity) < TOP_DOWN_SLOPE


def model_path():
    """The ONNX model file, or None: DIGITALRAIN_DEPTH_MODEL, else the copy in assets/models,
    else the cache directory."""
    for candidate in [os.environ.get(MODEL_ENV), resources.asset_path("models", MODEL_NAME)] + [
        os.path.join(d, MODEL_NAME) for d in cache_dirs()
    ]:
        if candidate and os.path.isfile(candidate):
            return candidate
    return None


def resize(plane, height, width):
    """Resize a 2-D or 3-D float array (bilinear; area average first when shrinking by 2x or
    more, so thin lines do not alias)."""
    plane = np.asarray(plane, np.float32)
    while plane.shape[0] >= 2 * height and plane.shape[1] >= 2 * width:
        h, w = plane.shape[0] // 2 * 2, plane.shape[1] // 2 * 2
        plane = plane[:h, :w].reshape(h // 2, 2, w // 2, 2, *plane.shape[2:]).mean((1, 3))
    ys = (np.arange(height) + 0.5) * plane.shape[0] / height - 0.5
    xs = (np.arange(width) + 0.5) * plane.shape[1] / width - 0.5
    y0 = np.clip(np.floor(ys).astype(int), 0, plane.shape[0] - 1)
    x0 = np.clip(np.floor(xs).astype(int), 0, plane.shape[1] - 1)
    y1, x1 = np.minimum(y0 + 1, plane.shape[0] - 1), np.minimum(x0 + 1, plane.shape[1] - 1)
    fy = np.clip(ys - y0, 0.0, 1.0)
    fx = np.clip(xs - x0, 0.0, 1.0)
    if plane.ndim == 3:
        fy, fx = fy[:, None, None], fx[None, :, None]
    else:
        fy, fx = fy[:, None], fx[None, :]
    top = plane[y0][:, x0] * (1 - fx) + plane[y0][:, x1] * fx
    bottom = plane[y1][:, x0] * (1 - fx) + plane[y1][:, x1] * fx
    return top * (1 - fy) + bottom * fy


_session = None
_session_key = None
_session_lock = threading.Lock()


def _get_session(model):
    """One onnxruntime session per model file, kept for the process: building it reloads the
    27 MB model, which cost about as much as the inference itself for every picture."""
    global _session, _session_key
    import onnxruntime  # in requirements/requirements.txt; absent on macOS, which uses Core ML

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


def _onnx_predict(rgb, model):
    """The network's own output for an RGB uint8 picture, squashed into its square input."""
    session = _get_session(model)
    x = resize(rgb.astype(np.float32) / 255.0, MODEL_SIZE, MODEL_SIZE)
    x = ((x - MEAN) / STD).transpose(2, 0, 1)[None].astype(np.float32)
    return session.run(None, {session.get_inputs()[0].name: x})[0][0]


def estimate_disparity(rgb, model):
    """Relative disparity (larger is nearer) of an RGB uint8 picture, at DISPARITY_SIZE on the
    long side. Needs onnxruntime; raises ImportError without it."""
    out = _onnx_predict(rgb, model)
    height, width = rgb.shape[:2]
    scale = DISPARITY_SIZE / max(height, width)
    return resize(out, max(8, round(height * scale)), max(8, round(width * scale)))


_LOOKUP_KEEP = 8
_lookups = OrderedDict()
_lookups_lock = threading.Lock()


def lookup(path, pad=None):
    """The detected surfaces of a picture from its cached disparity map, or None when there is
    none (yet). Never runs the network: the picture is then drawn by the older path rather than
    waiting. `pad` (plane, fill) -> plane widens the map the way the picture was widened; the
    added sides have disparity 0, infinitely far, so they are open background.

    The last few results are kept, keyed by path, modification time and padding, so showing a
    picture again skips the five detect runs."""
    try:
        info = os.stat(path)
    except OSError:
        return None
    view = _load_view(path)
    key = (os.path.abspath(path), info.st_size, info.st_mtime_ns, pad, view is not None)
    with _lookups_lock:
        if key in _lookups:
            _lookups.move_to_end(key)
            return _lookups[key]
    disparity = _load_cached(path)
    if disparity is None:
        return None
    centre_x = 0.5
    looking_down = top_down(disparity)
    if pad is not None:
        # where the picture's centre column lands in the widened map
        cols = np.flatnonzero(pad(np.ones((1, disparity.shape[1]), np.float32), 0.0)[0])
        width = pad(disparity[:1], 0.0).shape[1]
        centre_x = (cols[0] + cols[-1] + 1) / 2.0 / width
        disparity = pad(disparity, 0.0)
    found = apply_view(detect_stable(disparity), view, centre_x)
    fine = _load_fine(path)
    if fine is not None:
        found = found._replace(fine=pad(fine, 0.0) if pad is not None else fine)
    if looking_down and found.vanishing is not None:
        found = found._replace(vanishing=None)
    with _lookups_lock:
        _lookups[key] = found
        while len(_lookups) > _LOOKUP_KEEP:
            _lookups.popitem(last=False)
    return found


# the plane fit is random (RANSAC): on a borderline picture one draw fixes the vanishing point and
# the next only guesses it, so the fans came and went between runs (and between machines, where the
# arithmetic differs in the last bits). Several draws vote instead.
STABLE_RUNS = 5


def detect_stable(disparity, runs=STABLE_RUNS):
    """detect() over `runs` seeds: the majority decides whether the picture is a confident box,
    and of the runs that agree, the one whose vanishing point is nearest their median is kept."""
    found = [detect(disparity, seed) for seed in range(runs)]
    votes = [confident_box(f) for f in found]
    side = sum(votes) * 2 > runs
    agree = [f for f, v in zip(found, votes, strict=True) if v == side]
    points = [f.vanishing for f in agree if f.vanishing is not None]
    if not points:
        return agree[0]
    middle = np.median(np.array([p[:2] for p in points]), 0)
    return min(
        (f for f in agree if f.vanishing is not None),
        key=lambda f: float(np.hypot(f.vanishing[0] - middle[0], f.vanishing[1] - middle[1])),
    )


def _backend():
    """Which depth network runs here: 'coreml' (macOS, in process), 'onnx' (the model file and
    onnxruntime are present) or None."""
    try:
        from digital_rain.mac import depth_coreml

        if depth_coreml.available():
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


def _spans(length, tile):
    """Starts of tiles of `tile` covering 0..length, each overlapping the next by FINE_OVERLAP."""
    if tile >= length:
        return [0]
    n = math.ceil((length - tile * FINE_OVERLAP) / (tile * (1.0 - FINE_OVERLAP)))
    return [round(x) for x in np.linspace(0, length - tile, max(2, n))]


def _feather(n, before, after, ramp):
    """1-D tile weight: rising over `ramp` texels where another tile lies before, falling after."""
    w = np.ones(n, np.float32)
    ramp = max(1, min(ramp, n // 2))
    edge = (np.arange(ramp, dtype=np.float32) + 0.5) / ramp
    if before:
        w[:ramp] = np.minimum(w[:ramp], edge)
    if after:
        w[-ramp:] = np.minimum(w[-ramp:], edge[::-1])
    return w


def fine_disparity(rgb, predict, model_size, coarse):
    """Disparity at FINE_SIZE on the long side: the network run on crops of the picture in its own
    shape (`model_size` width, height), so it is never squashed and sees more of the picture's
    detail, each crop's map fitted (scale and offset) to `coarse` (the whole picture's map) and
    feathered into the next. Its broad shape is the whole picture's, which the planes and labels
    were fitted to; the crops bring the detail finer than that map."""
    height, width = rgb.shape[:2]
    scale = FINE_SIZE / max(height, width)
    fh, fw = max(8, round(height * scale)), max(8, round(width * scale))
    whole = resize(np.asarray(coarse, np.float32), fh, fw)
    aspect = model_size[0] / model_size[1]
    tw, th = min(width, round(height * aspect)), min(height, round(width / aspect))
    if width / height >= aspect:
        th = height
    else:
        tw = width
    xs, ys = _spans(width, tw), _spans(height, th)
    total = np.zeros((fh, fw), np.float32)
    weight = np.zeros((fh, fw), np.float32)
    for y0 in ys:
        for x0 in xs:
            out = np.asarray(predict(rgb[y0 : y0 + th, x0 : x0 + tw]), np.float32)
            fx0, fx1 = round(x0 * scale), min(fw, round((x0 + tw) * scale))
            fy0, fy1 = round(y0 * scale), min(fh, round((y0 + th) * scale))
            tile = resize(out, fy1 - fy0, fx1 - fx0)
            ref = whole[fy0:fy1, fx0:fx1]
            a, b = np.linalg.lstsq(
                np.stack([tile.ravel(), np.ones(tile.size, np.float32)], 1), ref.ravel(), rcond=None
            )[0]
            ramp = round(FINE_OVERLAP * (fx1 - fx0 if len(xs) > 1 else fy1 - fy0))
            w = (
                _feather(fy1 - fy0, y0 > 0, y0 + th < height, ramp)[:, None]
                * _feather(fx1 - fx0, x0 > 0, x0 + tw < width, ramp)[None, :]
            )
            total[fy0:fy1, fx0:fx1] += (a * tile + b) * w
            weight[fy0:fy1, fx0:fx1] += w
    tiled = total / np.maximum(weight, 1e-6)
    # the broad shape from the whole picture's map and the detail above it from the crops, split by
    # one blur so no detail is counted twice
    broad = 2.0 * fw / np.asarray(coarse).shape[1]
    return (_blur2(whole, broad) + tiled - _blur2(tiled, broad)).astype(np.float32)


def _estimate(rgb, backend):
    """(disparity at DISPARITY_SIZE, disparity at FINE_SIZE) of an RGB uint8 picture."""
    height, width = rgb.shape[:2]
    if backend == "coreml":
        from digital_rain.mac import depth_coreml

        predict, model_size = depth_coreml.predict, depth_coreml.INPUT_SIZE
        scale = DISPARITY_SIZE / max(height, width)
        coarse = resize(predict(rgb), max(8, round(height * scale)), max(8, round(width * scale)))
    else:
        model = model_path()

        def predict(part):
            return _onnx_predict(part, model)

        model_size = (MODEL_SIZE, MODEL_SIZE)
        coarse = estimate_disparity(rgb, model)
    return coarse, fine_disparity(rgb, predict, model_size, coarse)


def fill_cache(path, load_rgb):
    """Run the depth network for one picture and cache its disparity map, and the view network
    (view_angle) and its view. True when the disparity map is cached.
    Slow (the first Core ML call several seconds, then about 50 ms; ONNX about half a second):
    call it from a background thread only. False without a backend."""
    have_depth = _cached_file(path) is not None
    view_backend = None if _load_view(path) is not None else view_angle.backend()
    if have_depth and view_backend is None:
        return True
    rgb = None
    if not have_depth:
        backend = _backend()
        if backend is None:
            return False
        try:
            rgb = load_rgb(path, FINE_READ)
            _store(path, *_estimate(rgb, backend))
            rgb = None  # the view network reads the picture at 1024, as before
        except ImportError, OSError:  # no runtime, a failed model, a read-only or sandboxed folder
            return False
    if view_backend is not None:
        # the camera's view (view_angle): without it the planes alone place the vanishing point
        try:
            if rgb is None:
                rgb = load_rgb(path, 1024)
            _store_view(path, view_angle.estimate(rgb, view_backend))
        except ImportError, OSError, ValueError, np.linalg.LinAlgError:
            pass
    return True


def can_estimate():
    """True when fill_cache could run here."""
    return _backend() is not None


def _fit_planes(points, rng):
    """Sequential RANSAC: planes (a, b, c) and their point counts, biggest first."""
    remaining = np.ones(len(points), bool)
    found = []
    design = np.c_[points[:, 0], points[:, 1], np.ones(len(points))]
    for _ in range(MAX_PLANES):
        idx = np.flatnonzero(remaining)
        if len(idx) < MIN_PLANE_SHARE * len(points):
            break
        # all candidate planes at once: three random points each, solved as one batch
        picks = rng.integers(0, len(idx), (RANSAC_TRIES, 3))
        samples = design[idx[picks]]  # (tries, 3, 3)
        targets = points[idx[picks], 2]
        determinant = np.linalg.det(samples)
        usable = np.abs(determinant) > 1e-9
        if not usable.any():
            break
        coefs = np.linalg.solve(samples[usable], targets[usable][..., None])[..., 0]
        counts = (np.abs(coefs @ design[idx].T - points[idx, 2][None, :]) < PLANE_TOLERANCE).sum(1)
        best_count, best = int(counts.max()), coefs[int(counts.argmax())]
        if best is None or best_count < MIN_PLANE_SHARE * len(points):
            break
        coef = best
        for _ in range(3):  # refit on the inliers
            inliers = remaining & (np.abs(design @ coef - points[:, 2]) < PLANE_TOLERANCE)
            if inliers.sum() < 3:
                break
            coef = np.linalg.lstsq(design[inliers], points[inliers, 2], rcond=None)[0]
        inliers = remaining & (np.abs(design @ coef - points[:, 2]) < PLANE_TOLERANCE)
        found.append((coef, int(inliers.sum()) / len(points)))
        remaining &= ~inliers
    return found


def classify(a, b):
    """What a plane of disparity gradient (a, b) is: the floor gets nearer toward the bottom
    of the picture (b > 0), a left wall toward the left (a < 0)."""
    if abs(a) < FRONTAL_SLOPE and abs(b) < FRONTAL_SLOPE:
        return FRONT
    if abs(b) > SLOPE_RATIO * abs(a):
        return FLOOR if b > 0 else CEILING
    if abs(a) > SLOPE_RATIO * abs(b):
        return WALL_LEFT if a < 0 else WALL_RIGHT
    return FRONT


def _majority(labels, passes):
    """Replace each label by the most common one in its 3x3 neighbourhood (specks go)."""
    for _ in range(passes):
        padded = np.pad(labels, 1, mode="edge")
        counts = np.zeros((len(KIND_NAMES),) + labels.shape, np.int8)
        for dy in range(3):
            for dx in range(3):
                window = padded[dy : dy + labels.shape[0], dx : dx + labels.shape[1]]
                for kind in range(len(KIND_NAMES)):
                    counts[kind] += window == kind
        labels = counts.argmax(0).astype(np.uint8)
    return labels


def _horizon(planes):
    """Row (0..1) of the horizon guessed from the biggest floor: the network's disparity is
    zero at the farthest point of the picture, so the floor plane's zero line is near the
    horizon when the picture has sky or a far end. None without a floor."""
    floors = [p for p in planes if p.kind == FLOOR]
    if not floors:
        return None
    floor = max(floors, key=lambda p: p.share)
    return float(np.clip(-(floor.a * 0.5 + floor.c) / floor.b, HORIZON_LOW, HORIZON_HIGH))


# a small ceiling (under this share) whose meeting lines spoil an otherwise agreeing vanishing
# point is left out of it: a stray patch of a street the fit takes for a ceiling (the shader
# draws no ceiling fans; leaving out a stray wall instead let portraits and graphics find a point)
STRAY_PLANE_SHARE = 0.1


def _meeting_lines(surfaces):
    lines = []
    for i, p in enumerate(surfaces):
        for q in surfaces[i + 1 :]:
            if p.kind == q.kind:
                continue
            na, nb, nc = p.a - q.a, p.b - q.b, p.c - q.c
            norm = float(np.hypot(na, nb))
            if norm < MIN_LINE_SLOPE:
                continue
            lines.append((na / norm, nb / norm, nc / norm, min(p.share, q.share)))
    return lines


def _fixed_point(lines):
    """(rms, x, y) where two or more meeting lines that are not (nearly) parallel cross, or None."""
    if len(lines) < 2:
        return None
    normals = np.array([[n[0], n[1]] for n in lines])
    offsets = np.array([n[2] for n in lines])
    weights = np.array([n[3] for n in lines])
    spread = max(
        abs(normals[i, 0] * normals[j, 1] - normals[i, 1] * normals[j, 0])
        for i in range(len(lines))
        for j in range(i + 1, len(lines))
    )
    if spread < VP_MIN_ANGLE:
        return None
    root = np.sqrt(weights)[:, None]
    point = np.linalg.lstsq(normals * root, -offsets * root[:, 0], rcond=None)[0]
    rms = float(np.sqrt(np.average((normals @ point + offsets) ** 2, weights=weights)))
    x, y = float(point[0]), float(point[1])
    if rms > VP_MAX_RMS or not (-VP_MARGIN < x < 1 + VP_MARGIN and -VP_MARGIN < y < 1 + VP_MARGIN):
        return None
    return rms, x, y


def _vanishing(planes):
    """Where the surfaces converge: the planes of a corridor meet pairwise in lines that all
    pass through one point (the one the corridor recedes to). Disparity from the network has an
    unknown scale and offset, but a difference of two planes keeps the line, so the lines are
    usable as they are. Two lines that agree fix the point (confidence 0.5..1), if need be with one
    small stray ceiling left out (STRAY_PLANE_SHARE); one line or none leaves it to be placed along
    that line at the guessed horizon (confidence ESTIMATE_CONFIDENCE).
    Returns (x, y, confidence), or None when the picture has no surface at all."""
    surfaces = [p for p in planes if p.kind != FRONT]
    if not surfaces:
        return None
    lines = _meeting_lines(surfaces)
    fixed = _fixed_point(lines)
    if fixed is None:
        tries = [
            _fixed_point(_meeting_lines([q for q in surfaces if q is not p]))
            for p in surfaces
            if p.kind == CEILING and p.share < STRAY_PLANE_SHARE
        ]
        tries = [t for t in tries if t is not None]
        fixed = min(tries) if tries else None
    if fixed is not None:
        rms, x, y = fixed
        return x, y, float(np.clip(1.0 - rms / VP_MAX_RMS * 0.5, 0.5, 1.0))
    horizon = _horizon(planes)
    if horizon is None:
        horizon = 0.5
    x = 0.5
    if lines:
        # the heaviest meeting line, met at the horizon row (or its nearest point if flat)
        na, nb, nc, _ = max(lines, key=lambda n: n[3])
        if abs(na) > 0.2:
            x = float(np.clip(-(nb * horizon + nc) / na, -0.3, 1.3))
        else:
            horizon = float(np.clip(-(na * x + nc) / nb, HORIZON_LOW, HORIZON_HIGH))
    return x, horizon, ESTIMATE_CONFIDENCE


# the depth network puts sky at 0; the far end of a street is above this
SKY_DISPARITY = (0.003, 0.012)


# Camera position. Rain falls straight down in the world, so on screen it follows where the world's
# verticals meet: nowhere for a level camera (straight down the faces); in the sky when looking up
# between buildings, where it comes from the sky toward the camera. Looking down is not detected.
CAMERA_LEVEL, CAMERA_UP = 0, 1
UP_SKY_SHARE = 0.02  # an up-view shows at least this share of sky between its walls ...
UP_SKY_HEIGHT = 0.6  # ... in a strip at least this share of the picture tall
UP_ABOVE_SKY = 0.05  # the verticals meet this far (picture height) above the top of the sky strip
UP_CONFIDENCE = 0.8


def _gravity_point(planes, depth):
    """(x, y, confidence) where the verticals meet when the camera looks up between buildings:
    side walls only (no floor or ceiling) and a tall strip of sky between them. None otherwise."""
    kinds = {p.kind for p in planes}
    if FLOOR in kinds or CEILING in kinds or not {WALL_LEFT, WALL_RIGHT} <= kinds:
        return None
    sky = depth < SKY_DISPARITY[0]
    if sky.mean() < UP_SKY_SHARE:
        return None
    ys, xs = np.nonzero(sky)
    if np.ptp(ys) < UP_SKY_HEIGHT * depth.shape[0]:
        return None  # sky over a street lies in a band along the top, not a strip between walls
    x = float((xs.mean() + 0.5) / depth.shape[1])
    return (x, float(ys.min() / depth.shape[0] - UP_ABOVE_SKY), UP_CONFIDENCE)


def detect(disparity, seed=0):
    """Planes, the per-pixel label map and the vanishing point of a disparity map."""
    disparity = np.asarray(disparity, np.float32)
    height, width = disparity.shape
    rng = np.random.default_rng(seed)
    grid = resize(disparity, PLANE_GRID, PLANE_GRID)
    low, high = float(grid.min()), float(grid.max())
    scale = max(high - low, 1e-6)
    grid = (grid - low) / scale
    ys, xs = np.mgrid[0:PLANE_GRID, 0:PLANE_GRID]
    points = np.stack(
        [((xs + 0.5) / PLANE_GRID).ravel(), ((ys + 0.5) / PLANE_GRID).ravel(), grid.ravel()], 1
    )
    fitted = _fit_planes(points, rng)
    planes = tuple(
        Plane(classify(float(c[0]), float(c[1])), float(c[0]), float(c[1]), float(c[2]), share)
        for c, share in fitted
    )
    labels = np.full((height, width), FRONT, np.uint8)
    depth = np.clip((disparity - low) / scale, 0.0, 1.0)
    if planes:
        u = (np.arange(width) + 0.5) / width
        v = (np.arange(height) + 0.5) / height
        full = (disparity - low) / scale
        residual = np.stack([full - (p.a * u[None, :] + p.b * v[:, None] + p.c) for p in planes])
        best = np.abs(residual).argmin(0)
        on_surface = np.abs(np.take_along_axis(residual, best[None], 0)[0]) < (
            LABEL_TOLERANCE * PLANE_TOLERANCE
        )
        kinds = np.array([p.kind for p in planes], np.uint8)
        # anything off every plane (nearer than the wall behind it, a gap, the sky) is frontal
        labels = np.where(on_surface, kinds[best], FRONT).astype(np.uint8)
        labels = _majority(labels, SMOOTH_PASSES)
    gravity = _gravity_point(planes, depth)
    if gravity is not None:
        # looking up, everything but the sky is a building face: a frontal patch (a balcony nearer
        # than the fitted wall) joins the wall on its side of the sky, or it shows as a dark notch
        left = np.arange(width) / width < gravity[0]
        side = np.where(left, WALL_LEFT, WALL_RIGHT).astype(np.uint8)
        labels = np.where((labels == FRONT) & (depth >= SKY_DISPARITY[0]), side[None, :], labels)
        return Detected(labels, planes, gravity, depth, CAMERA_UP)
    found = Detected(labels, planes, _vanishing(planes), depth)
    if found.vanishing is None:
        return found
    ceiling = (found.labels == CEILING) & ~_off_side(found)
    return found._replace(flat_ceiling=_one_plane(found, ceiling))


def sky_mask(detected):
    """1 where the depth network sees infinity (sky, clouds included), fading out by
    SKY_DISPARITY."""
    lo, hi = SKY_DISPARITY
    return 1.0 - np.clip((detected.depth - lo) / (hi - lo), 0.0, 1.0)


def box_share(detected):
    """Share of the picture on fitted surfaces that are not frontal (floor, walls, ceiling)."""
    return float(sum(p.share for p in detected.planes if p.kind != FRONT))


def has_box(detected):
    """Does the picture have a perspective box (enough floor, wall and ceiling)?"""
    return box_share(detected) >= MIN_BOX_SHARE


def side_share(detected):
    """Share of the wall, floor and ceiling labels that lie on their own side of the vanishing
    point (left wall left of it, right wall right of it, floor below, ceiling above); 1.0 without
    a point or any such label."""
    if detected.vanishing is None:
        return 1.0
    wrong = _off_side(detected)
    surfaces = int((detected.labels != FRONT).sum())
    return 1.0 if surfaces == 0 else 1.0 - float(wrong.sum()) / surfaces


def _off_side(detected):
    """True where a wall, floor or ceiling label lies on the wrong side of the vanishing point."""
    labels = detected.labels
    h, w = labels.shape
    vx, vy = detected.vanishing[0], detected.vanishing[1]
    right = ((np.arange(w) + 0.5) / w > vx)[None, :]
    below = ((np.arange(h) + 0.5) / h > vy)[:, None]
    return (
        ((labels == WALL_LEFT) & right)
        | ((labels == WALL_RIGHT) & ~right)
        | ((labels == FLOOR) & ~below)
        | ((labels == CEILING) & below)
    )


def on_side(detected):
    """The labels with every wall, floor or ceiling on the wrong side of the vanishing point made
    frontal: the perspective pass draws a fan by where a cell lies from the point, so such a patch
    (a left wall right of the point, a floor above it) would recede the wrong way. Up-views are
    left alone (everything streams out of the sky there)."""
    if detected.vanishing is None or detected.camera == CAMERA_UP:
        return detected
    labels = np.where(_off_side(detected), FRONT, detected.labels).astype(detected.labels.dtype)
    return detected._replace(labels=labels)


def _main_slope(detected, kind):
    planes = [p for p in detected.planes if p.kind == kind]
    return abs(max(planes, key=lambda p: p.share).a) if planes else 0.0


def confident_box(detected):
    """Does the picture have a perspective box whose recession is known well enough to draw its
    fans: has_box with the camera looking up; or has_box, a side wall (MIN_WALL_SHARE), little
    ceiling (MAX_CEILING_SHARE), surfaces that agree with the vanishing point (MIN_SIDE_SHARE),
    and that point fixed by two lines or walls on both sides (see CORRIDOR_WALL_SHARE)?"""
    if not has_box(detected):
        return False
    if detected.camera == CAMERA_UP:
        return True
    labels = detected.labels
    left = float((labels == WALL_LEFT).mean())
    right = float((labels == WALL_RIGHT).mean())
    if max(left, right) < MIN_WALL_SHARE or float((labels == CEILING).mean()) > MAX_CEILING_SHARE:
        return False
    if side_share(detected) < MIN_SIDE_SHARE:
        return False
    if detected.vanishing is not None and detected.vanishing[2] > ESTIMATE_CONFIDENCE:
        return True
    return (
        min(left, right) >= CORRIDOR_WALL_SHARE
        and min(_main_slope(detected, WALL_LEFT), _main_slope(detected, WALL_RIGHT))
        >= CORRIDOR_MIN_SLOPE
    )


def _one_plane(detected, region):
    """Is the region a single flat plane in the network's depth? A ceiling is flat by nature, but
    the network hangs a bowl or a ramp of depth on a flat graphic or a sky, which the plane fit
    cuts into stacked facets that all pass the label test. The region's own pixels must fit
    one plane within the labelling tolerance (rms of the residual), or it is no ceiling. The
    ground is not held to this: a hillside or a street is rarely one plane."""
    if detected.depth is None or not region.any():
        return True
    h, w = region.shape
    v, u = np.mgrid[0:h, 0:w]
    design = np.stack([(u[region] + 0.5) / w, (v[region] + 0.5) / h, np.ones(int(region.sum()))], 1)
    depth = detected.depth[region].astype(np.float64)
    coeffs = np.linalg.lstsq(design, depth, rcond=None)[0]
    rms = float(np.sqrt(np.mean((depth - design @ coeffs) ** 2)))
    return rms <= LABEL_TOLERANCE * PLANE_TOLERANCE


def _opened(mask, radius):
    """The mask with every part narrower than 2 * radius + 1 texels taken off (binary opening)."""
    if radius < 1:
        return mask
    size = 2 * radius + 1
    padded = np.pad(mask, radius, constant_values=False)
    h, w = mask.shape
    eroded = np.ones_like(mask)
    for dy in range(size):
        for dx in range(size):
            eroded &= padded[dy : dy + h, dx : dx + w]
    padded = np.pad(eroded, radius, constant_values=False)
    opened = np.zeros_like(mask)
    for dy in range(size):
        for dx in range(size):
            opened |= padded[dy : dy + h, dx : dx + w]
    return opened


def fan_regions(detected):
    """Per-region fans, for any picture: the labels that may be drawn in perspective, as a Detected
    whose labels are frontal everywhere else (the flat passes draw those, as for a picture
    with no structure), and whether any region is left.

    A floor or ceiling region fans toward the vanishing point, however small a share of the
    picture it covers: the point comes from the plane meeting lines when they fix one, else
    from the horizon estimate (vanishing, see _vanishing). A wall fans only when the meeting
    lines fix the point (a guessed point says nothing of where a wall recedes). Each label is
    kept only on its own side of the point (_off_side: a floor above it, a left wall right of
    it are not part of this recession). No picture-wide gate: a picture with no plane fit has
    no such label and stays as it is. The camera looking up is left as it is."""
    if detected.vanishing is None:
        return detected, False
    if detected.camera == CAMERA_UP:
        return detected, bool((detected.labels != FRONT).any())
    labels = np.where(_off_side(detected), FRONT, detected.labels)
    # a region thinner than a glyph cell (the stray slivers the plane fit leaves along an edge)
    # would draw as hair-thin streaks: a cell is about 2.5 texels of the label map at DISPARITY_SIZE
    radius = max(1, round(max(labels.shape) / DISPARITY_SIZE))
    keep = _opened(labels == FLOOR, radius)
    if detected.flat_ceiling:
        keep |= _opened(labels == CEILING, radius)
    if detected.vanishing[2] > ESTIMATE_CONFIDENCE:
        keep |= _opened(labels == WALL_LEFT, radius) | _opened(labels == WALL_RIGHT, radius)
    labels = np.where(keep, labels, FRONT).astype(detected.labels.dtype)
    return detected._replace(labels=labels), bool(keep.any())


def label_texels(detected, tone=None, rain=None):
    """(h, w, 4) uint8 texels for the label texture: R the kind of surface (kind * CODE_STEP),
    G the disparity (0 far, 255 near), which sets the glyph size of cells off every plane, B the
    coarse tone (see coarse_tone; 0 when not given), A the rain mask (see rain_mask; 0 when not
    given)."""
    depth = np.round(detected.depth * 255.0).astype(np.uint8)
    if tone is None:
        tone = np.zeros_like(depth)
    if rain is None:
        rain = np.zeros_like(depth)
    return np.ascontiguousarray(
        np.stack([detected.labels * CODE_STEP, depth, tone, rain], 2), np.uint8
    )


SUBJECT_DEPTH = (0.15, 0.35)  # rain_mask: parts nearer than this ramp can be subject ...
# ... if frontal, or if they stand out of a blur over the first share of the long side by the
# second in depth (the plane fit can take a small object for a wall)
SUBJECT_STAND = (0.06, 0.08)


def rain_mask(detected, drip=0.12):
    """Where the rain runs through the picture, uint8 at the label map's size: 255 on the subject
    (parts that are not far and face the viewer or stand out in front of their surroundings: the
    cat, a car, a ship; an out-of-focus backdrop and open background are far), then fading out
    below it over `drip` of the picture's height, so the streams that run through the subject drip
    on below it. `detected.depth` must already be zeroed on open background."""
    h, w = detected.labels.shape
    depth = detected.depth
    lo, hi = SUBJECT_DEPTH
    near = np.clip((depth - lo) / (hi - lo), 0.0, 1.0)
    share, rise = SUBJECT_STAND
    stand = np.clip((depth - _blur2(depth, max(h, w) * share)) / rise, 0.0, 1.0)
    out = np.maximum(detected.labels == FRONT, stand) * (near * near * (3.0 - 2.0 * near))
    if drip > 0.0:
        step = 1.0 / max(drip * h, 1.0)
        out = out.astype(np.float32)
        for y in range(1, h):
            out[y] = np.maximum(out[y], out[y - 1] - step)
    return np.round(np.clip(out, 0.0, 1.0) * 255.0).astype(np.uint8)


def _blur2(a, sigma):
    """Separable gaussian blur of a 2-D float array, edges padded."""
    radius = max(1, int(3 * sigma))
    taps = np.exp(-0.5 * (np.arange(-radius, radius + 1) / max(sigma, 1e-3)) ** 2)
    taps /= taps.sum()
    a = np.pad(a, radius, mode="edge")
    a = np.apply_along_axis(np.convolve, 0, a, taps, "valid")
    return np.apply_along_axis(np.convolve, 1, a, taps, "valid").astype(np.float32)


# subject_mask: an object stands out where its disparity exceeds the open-free average of its
# surroundings at any of these scales (shares of the long side) by SUBJECT_MARGIN, fully by
# SUBJECT_MARGIN + SUBJECT_SOFT. A plane (a wall, a floor) never does, edges included.
SUBJECT_SCALES = (0.06, 0.12, 0.25)
SUBJECT_MARGIN = 0.04
SUBJECT_SOFT = 0.06
MIN_NEAR_SHARE = 0.02  # own_light_tone: fewer near pixels than this, no near treatment
NEAR_DETAIL_SHARE = 0.03  # own_light_tone: neighbourhood of the near objects' detail stretch
NEAR_HALO_SHARE = 0.04  # own_light_tone: reach of the dimming round the near objects


def _blur_linear(a, sigma, odd):
    """Gaussian blur with the edges mirrored; `odd` mirrors about the edge value as well, so a
    linear ramp (a plane's disparity) blurs to itself right up to the border."""
    radius = max(1, min(int(3 * sigma), min(a.shape) - 1))
    taps = np.exp(-0.5 * (np.arange(-radius, radius + 1) / max(sigma, 1e-3)) ** 2)
    taps /= taps.sum()
    a = np.pad(a, radius, mode="reflect", reflect_type="odd" if odd else "even")
    a = np.apply_along_axis(np.convolve, 0, a, taps, "valid")
    return np.apply_along_axis(np.convolve, 1, a, taps, "valid").astype(np.float32)


def subject_mask(depth, open_mask):
    """0..1 per pixel: how clearly this is part of an object standing out in front of its
    surroundings (a person before a wall, a phone box in a street), from disparity relief. The
    open background (`open_mask`, sky and space) is left out of the surroundings, so a skyline
    against the sky is not an object."""
    depth = np.asarray(depth, np.float32)
    keep = 1.0 - np.clip(np.asarray(open_mask, np.float32), 0.0, 1.0)
    n = max(depth.shape)
    relief = np.zeros_like(depth)
    for share in SUBJECT_SCALES:
        # the open area takes the depth of what surrounds it, so it neither pulls the average
        # down nor mirrors negative across the picture's edge
        fill = _blur_linear(depth * keep, n * share, False)
        fill /= np.maximum(_blur_linear(keep, n * share, False), 1e-3)
        around = _blur_linear(depth * keep + fill * (1.0 - keep), n * share, True)
        relief = np.maximum(relief, depth - around)
    return np.clip((relief - SUBJECT_MARGIN) / SUBJECT_SOFT, 0.0, 1.0) * keep


def refine(detected, long_side):
    """The detection resampled to `long_side` texels on its long side (labels nearest, depth
    bilinear), so the tone carried with it is finer than the depth network's map."""
    h, w = detected.labels.shape
    if max(h, w) >= long_side:
        return detected
    nh, nw = max(1, round(h * long_side / max(h, w))), max(1, round(w * long_side / max(h, w)))
    ys = np.minimum((np.arange(nh) * h) // nh, h - 1)
    xs = np.minimum((np.arange(nw) * w) // nw, w - 1)
    depth = None if detected.depth is None else resize(detected.depth, nh, nw)
    return detected._replace(labels=detected.labels[ys][:, xs], depth=depth)


BLACK_LUM = 0.015  # own_light_tone: open background grows over pixels darker than this ...
OPEN_GROW = 12  # ... by up to this many label texels


def grow_open(open_mask, small):
    """The open masks (sky, space, backdrop; 0..1) are found on a blurred, smaller picture and stop
    short of the subject: grow them over the black pixels (`small`, luminance at the mask's size)
    they touch, up to the subject's edge."""
    opened = np.clip(open_mask, 0.0, 1.0) > 0.5
    black = small < BLACK_LUM
    for _ in range(max(1, round(OPEN_GROW * max(small.shape) / DISPARITY_SIZE))):
        grown = opened.copy()
        grown[1:] |= opened[:-1]
        grown[:-1] |= opened[1:]
        grown[:, 1:] |= opened[:, :-1]
        grown[:, :-1] |= opened[:, 1:]
        grown &= black | opened
        if (grown == opened).all():
            break
        opened = grown
    return np.maximum(np.clip(open_mask, 0.0, 1.0), _blur2(opened.astype(np.float32), 0.7))


def own_light_tone(
    lum,
    shape,
    open_mask,
    body=0.15,
    gamma=1.6,
    highlight=1.0,
    rim=0.0,
    blur=0.01,
    near=None,
    near_body=0.0,
    near_gamma=None,
    near_contrast=0.0,
    behind=1.0,
):
    """The subject shaded by the photo's own light, uint8 at `shape` (h, w): open background (sky,
    space, a plain backdrop; `open_mask` 0..1) is black; everything else keeps at least `body`
    (a dark side still carries code), its light and shade above that through `gamma`, plus
    small bright points brighter than their surroundings (lit windows, eyes, glints) at
    `highlight`, and an inner rim along the edge of the open background at `rim`.

    `near` (0..1 at `shape`, see subject_mask) marks objects standing out in front of their
    surroundings, such as people: they keep at least `near_body`, are shaded through
    `near_gamma`, and get their own small light and shade (eyes, mouth, folds) stretched by
    `near_contrast`, which the glyphs' own flicker would otherwise drown; what is right behind
    them is dimmed to `behind`, so a person darker than the wall behind them still stands out."""
    h, w = shape
    small = resize(np.clip(lum, 0.0, 1.0), h, w)
    subject = 1.0 - grow_open(open_mask, small)
    shade = _blur2(small * subject, max(h, w) * blur)
    lo, hi = np.percentile(shade[subject > 0.5] if (subject > 0.5).any() else shade, (2, 98))
    shade = np.clip((shade - lo) / max(hi - lo, 0.03), 0.0, 1.0)
    has_near = near is not None and float((near > 0.5).mean()) >= MIN_NEAR_SHARE
    if has_near:
        near = np.clip(near, 0.0, 1.0) * subject
        # the near objects' own range, not the brighter scene's
        inside = near > 0.5
        nlo, nhi = np.percentile(shade[inside], (2, 98))
        own = np.clip((shade - nlo) / max(nhi - nlo, 0.03), 0.0, 1.0)
        if near_contrast > 0.0:
            radius = max(h, w) * NEAR_DETAIL_SHARE
            weight = _blur2(near, radius) + 1e-3
            mean = _blur2(small * near, radius) / weight
            spread = np.sqrt(_blur2((small - mean) ** 2 * near, radius) / weight)
            detail = np.clip((small - mean) / (2.0 * spread + 0.03), -1.0, 1.0)
            own = np.clip(own + near_contrast * 0.5 * detail, 0.0, 1.0)
        own = own ** (gamma if near_gamma is None else near_gamma)
        own = near_body + (1.0 - near_body) * own
        shade = shade**gamma
        # dimmed only in a halo round the near objects: they stand out, the rest keeps its light
        halo = np.clip(_blur2(near, max(h, w) * NEAR_HALO_SHARE) * 2.0, 0.0, 1.0)
        shade = (body + (1.0 - body) * shade) * (1.0 - (1.0 - behind) * halo * (1.0 - near))
        shade = shade * (1.0 - near) + np.maximum(own, shade) * near
        body = 0.0
    else:
        shade = shade**gamma
    # points: the fine luminance above its neighbourhood, relative to the picture's own range
    local = _blur2(small, max(h, w) * 0.012)
    spread = max(float(np.percentile(small, 98) - np.percentile(small, 2)), 0.05)
    points = np.clip((small - local - 0.12 * spread) / (0.3 * spread), 0.0, 1.0) * highlight
    edge = np.clip((1.0 - _blur2(subject, 1.2)) * 3.0, 0.0, 1.0) * subject * rim
    if has_near:
        points = points * (1.0 - near)  # no sparkle over faces: the near detail draws them
    tone = np.maximum(np.maximum(body + (1.0 - body) * shade, points), edge) * subject
    return np.round(np.clip(tone, 0.0, 1.0) * 255.0).astype(np.uint8)


def coarse_tone(lum, shape, blur=0.01, open_mask=None):
    """Large-scale light and shade of the picture at `shape` (h, w), uint8: the raw luminance
    blurred over `blur` of the long side, then stretched so its 2nd to 98th percentile fills 0..255
    (a dark photo still gets full light-against-shade contrast). `open_mask` (0..1, at `shape`) is
    open background such as sky: it counts as dark, so the sky carries no glyphs."""
    h, w = shape
    small = resize(np.clip(lum, 0.0, 1.0) * 255.0, h, w)
    if open_mask is not None:
        small = small * (1.0 - np.clip(open_mask, 0.0, 1.0))
    sigma = max(h, w) * blur
    radius = max(1, int(3 * sigma))
    taps = np.exp(-0.5 * (np.arange(-radius, radius + 1) / sigma) ** 2)
    taps /= taps.sum()
    a = np.pad(small, radius, mode="edge")
    a = np.apply_along_axis(np.convolve, 0, a, taps, "valid")
    a = np.apply_along_axis(np.convolve, 1, a, taps, "valid").astype(np.float32)
    lo, hi = np.percentile(a, (2, 98))
    return np.round(np.clip((a - lo) / max(hi - lo, 8.0), 0.0, 1.0) * 255.0).astype(np.uint8)
