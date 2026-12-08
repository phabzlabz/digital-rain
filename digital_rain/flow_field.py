"""Flow grid for grid mode (ImageTuning.grid_flow, on by default): the picture's glyph streams
run down each surface the way rain would, instead of down the screen or toward one vanishing point.

From the depth network's disparity and GeoCalib's camera (view_angle) every texel of the label map
gets a direction:
- steep surfaces (a cliff, a car bonnet, a helmet's side): the fall line, gravity along the surface;
- near-flat surfaces (ground, water, a roof): rays away from the vanishing point, as the floor fans,
  or straight down without one;
- a camera that cannot be trusted for gravity (looking straight down, steep or rolled): the
  run-off, the direction the surface faces on screen, so rain runs off an object to its outline;
- flat faces running close to upright (a wall, a car door): today's straight columns, as the
  depth's broad errors would only bow their fall lines.
The direction field is smoothed across each surface but not across depth breaks (ridges,
silhouettes), and then turned into a grid: V along the streams, U across them, each the least
squares fit of its target gradient (the direction over the glyph size), cut at the same breaks.
The shader lays the glyph cells and the rain lanes on (U, V) (scene.frag img_flow).

All plain numpy; about a second per picture at the label map's size."""

import math

import numpy as np

from digital_rain import surfaces

STEEP = (0.3, 0.55)  # steepness (0 flat .. 1 vertical): VP rays below the first, fall line above
COHERENT = (0.5, 0.85)  # fall line coherence (0..1, see coherence) below which it stops steering
COHERENT_SPAN = 12.0  # texels over which it is measured
# cross-bilateral passes over the direction field: many, so the streams bend with the surface's
# broad shape, not with every panel and bump of the depth (wavy streams); about 0.3 s a picture
SMOOTH_ITERS = 400
RIDGE_POWER = 16.0  # how sharply the smoothing ignores neighbours running apart (cos^RIDGE_POWER)
EDGE = 0.04  # disparity step (0..1) that cuts the field and the grid: a ridge or silhouette
DEPTH_SHIFT = 0.08  # unknown shift of the relative disparity, guessed (bends the normals)
NORMAL_BLUR = 3.0  # texels of blur on the disparity before the normals
SIZE_NEAR, SIZE_FAR = 1.5, 0.6  # glyph size against the mid depth class's cell, near and far
RUNOFF_GAIN = 1.4  # run-off: screen tilt of the normal that counts as fully steep
SOLVE_ITERS = 400  # conjugate gradient steps per level
# pull toward 0 in the solve, per label map texel: it only fixes each cut-off part's offset, but it
# also squeezes the grid; the fit's own terms shrink with the texel squared, so the pull does too
SOLVE_PULL = 1e-6
# where the grid cannot follow the field (streams fanning out from a dome, swirls), its cells get
# squashed into slivers and the glyphs smear: a cell whose sides are off their size by more than
# MAX_STRETCH, or whose rows and columns meet at less than about 60 degrees, is left to the flat
# passes (today's grid)
MAX_STRETCH = 1.5
MAX_SKEW = 0.5
# even stream spacing: where the grid's columns (or rows) come out this many times too narrow or
# too wide, every second one is dropped or each is split in two, in power-of-two steps (a stream
# fanning out over a dome splits as it goes, as rain does); levels are smoothed over LEVEL_BLUR
# texels so a band of one level is never a speck
MAX_LEVEL = 3
LEVEL_BLUR = 4.0
LEVEL_PASSES = 3
# tables' A channel: (V level + MAX_LEVEL) * LEVEL_CODE + (U level + MAX_LEVEL), read unfiltered
LEVEL_CODE = 8  # scene.frag img_flow decodes it with these numbers (8, MAX_LEVEL 3)
DEFAULT_VFOV = 50.0
# what the flow grid hands back to today's grid besides squashed cells: near-flat surfaces (ground,
# water, a roof seen level: today's floor fans or columns already suit them) under FLAT_HANDBACK
# steepness, and plain far backdrops (a studio floor, a smooth sky the depth network puts at a
# distance): disparity under BACKDROP_DEPTH with luminance texture under BACKDROP_TEXTURE
FLAT_HANDBACK = 0.4
BACKDROP_DEPTH = 0.35
BACKDROP_TEXTURE = 0.012
# ... very far haze with a little more texture (a lit night sky with snow in front of it) ...
HAZE_DEPTH, HAZE_TEXTURE = 0.12, 0.02
# ... and anything badly out of focus (a blurred rock in front of the lens): fine detail under
# BLUR_SHARPNESS of the coarse detail (see sharpness)
BLUR_SHARPNESS = 0.09
# pictures with no solid surface to follow (a galaxy, a planet from orbit, an aerial beach, a flat
# graphic) keep today's grid whole: almost nothing stands out in front (under NO_SUBJECT of the
# picture, surfaces.subject_mask) and GeoCalib reads the camera as rolled over CONFUSED_ROLL
# degrees. In the 204 sweep this caught six such pictures and no picture the flow grid improved
# (landscapes have little subject too, but a level camera). A read unsure of the camera (pitch
# uncertainty over surfaces.VIEW_TRUST) that also finds few lines (structure under
# WEAK_STRUCTURE) counts as confused too: a text poster on black, a close-up of rock texture. Of
# the 204, only those two have that and little subject; real scenes that low (a crowd, a city
# model) have a subject
NO_SUBJECT = 0.08
CONFUSED_ROLL = 20.0
WEAK_STRUCTURE = 0.4
# camera_trusted(): a GeoCalib read this sure of its lines (structure) keeps gravity up to this
# pitch; the detector's own VIEW_PITCH is for placing the floor and stays strict
FLOW_PITCH = 45.0
FLOW_STRUCTURE = 0.6
# _flat(): over PLANE_SCALE texels, how much the depth's slope varies against the slope itself;
# below the first value a patch is a flat face (a wall, a car door) and takes the slope of its whole
# patch, so the depth's small ripples cannot rock the fall line; above the second it is shape
PLANE_SCALE = 8.0
PLANAR = (0.4, 0.8)
# directions(): degrees between a flat face's fall line and upright below which the face keeps
# today's rain (its straight columns), above which it is the surface's
WALL_ANGLE = (14.0, 24.0)


def _blur(a, sigma):
    return surfaces._blur2(np.asarray(a, np.float32), sigma)


def _sstep(a, b, x):
    t = np.clip((x - a) / (b - a), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def _normals(disparity, vfov, span=None, blur=NORMAL_BLUR):
    """Camera-space points and unit normals (OpenCV axes: x right, y down, z forward). `span`
    (lo, hi) fixes the disparity range mapped to 0..1, so two maps share one camera space."""
    h, w = disparity.shape
    d = _blur(disparity, blur) if blur else disparity
    lo, hi = span if span else (float(d.min()), float(d.max()))
    d = (d - lo) / max(hi - lo, 1e-6)
    z = 1.0 / (d + DEPTH_SHIFT)
    f = 0.5 * h / math.tan(math.radians(vfov) / 2.0)
    ys, xs = np.mgrid[0:h, 0:w].astype(np.float32)
    points = np.stack([(xs - w / 2) / f * z, (ys - h / 2) / f * z, z], -1)
    n = np.cross(np.gradient(points, axis=1), np.gradient(points, axis=0))
    n /= np.linalg.norm(n, axis=-1, keepdims=True) + 1e-9
    return points, n, f


def _edge_smooth(vx, vy, weight, d, iters):
    """Cross-bilateral smoothing: neighbours across a depth break count for nothing."""
    for _ in range(iters):
        sx, sy, sw = vx * weight, vy * weight, weight.copy()
        for dy, dx in ((0, 1), (0, -1), (1, 0), (-1, 0), (1, 1), (-1, -1), (1, -1), (-1, 1)):
            nd = np.roll(d, (dy, dx), (0, 1))
            k = np.exp(-(((d - nd) / EDGE) ** 2)) * np.roll(weight, (dy, dx), (0, 1))
            nx, ny = np.roll(vx, (dy, dx), (0, 1)), np.roll(vy, (dy, dx), (0, 1))
            # a neighbour running well apart (across a ridge, the flanks fall away from each
            # other) counts for little, so many passes calm the wobble but keep the ridge
            k = k * np.clip(vx * nx + vy * ny, 0.0, 1.0) ** RIDGE_POWER
            sx += nx * k
            sy += ny * k
            sw += k
        vx, vy = sx / sw, sy / sw
        n = np.hypot(vx, vy) + 1e-9
        vx, vy = vx / n, vy / n
    return vx, vy


def camera_trusted(view, disparity):
    """False when gravity from the view cannot be used: a camera looking straight down, or one
    GeoCalib reads as steep or rolled (close-ups and posters, see surfaces.apply_view)."""
    if surfaces.top_down(disparity):
        return False
    if abs(view.get("roll", 0.0)) > surfaces.VIEW_ROLL:
        return False
    limit = FLOW_PITCH if view.get("structure", 0.0) >= FLOW_STRUCTURE else surfaces.VIEW_PITCH
    return abs(view.get("pitch", 0.0)) <= limit


def _flat(disparity):
    """1 on a flat face (a wall, a car door), 0 where the slope bends (see PLANAR)."""
    gy, gx = np.gradient(_blur(disparity, 1.5))
    mx, my = _blur(gx, PLANE_SCALE), _blur(gy, PLANE_SCALE)
    spread = np.sqrt(_blur((gx - mx) ** 2 + (gy - my) ** 2, PLANE_SCALE))
    return 1.0 - _sstep(PLANAR[0], PLANAR[1], spread / (np.hypot(mx, my) + 1e-4))


def _calm(disparity, flat):
    """`disparity` with each flat face replaced by its PLANE_SCALE blur (a plane's blur is itself,
    less its ripples)."""
    return (flat * _blur(disparity, PLANE_SCALE) + (1.0 - flat) * disparity).astype(np.float32)


def _plane_normals(n, disparity, planes, flat, vfov):
    """`n` with each flat texel that lies on one of the detector's planes (surfaces.Plane, in the
    same 0..1 units as `disparity`) turned to that plane's own normal. Normals are blended, not
    depths: a blend of two depths would add slope wherever the weight changes."""
    h, w = disparity.shape
    u = (np.arange(w, dtype=np.float32) + 0.5) / w
    v = (np.arange(h, dtype=np.float32) + 0.5) / h
    fits = np.stack([p.a * u[None, :] + p.b * v[:, None] + p.c for p in planes])
    residual = np.abs(fits - disparity[None])
    best = residual.argmin(0)
    off = np.take_along_axis(residual, best[None], 0)[0]
    tolerance = surfaces.LABEL_TOLERANCE * surfaces.PLANE_TOLERANCE
    weight = _blur((1.0 - _sstep(0.5 * tolerance, tolerance, off)) * flat, 2.0)[..., None]
    d = _blur(disparity, NORMAL_BLUR)
    span = (float(d.min()), float(d.max()))
    own = np.zeros_like(n)
    for k in range(len(planes)):
        nk = _normals(fits[k], vfov, span, 0.0)[1]
        own += np.where((best == k)[..., None], nk, 0.0)
    m = weight * own + (1.0 - weight) * n
    return m / (np.linalg.norm(m, axis=-1, keepdims=True) + 1e-9)


def coherence(fx, fy, weight):
    """How far the unit directions (fx, fy) agree over COHERENT_SPAN texels, weighted by `weight`:
    1 where they all run one way (or straight against it), 0 where they point every which way."""
    c, s = fx * fx - fy * fy, 2.0 * fx * fy
    w = weight + 1e-3
    mw = _blur(w, COHERENT_SPAN)
    return np.hypot(_blur(c * w, COHERENT_SPAN), _blur(s * w, COHERENT_SPAN)) / mw


def directions(disparity, view, vanishing, planes=None):
    """(dx, dy, steepness) per texel: the unit screen direction the rain runs, and how much of it
    comes from the surface (1) rather than the vanishing point or the screen (0). Flat faces lying
    on one of `planes` (surfaces.Plane) take its normal; flat faces running close to upright get
    steepness 0, so they keep today's grid."""
    h, w = disparity.shape
    vfov = float(view.get("vfov", DEFAULT_VFOV)) if view else DEFAULT_VFOV
    flat = _flat(disparity)
    points, n, f = _normals(_calm(disparity, flat), vfov)
    if planes:
        n = _plane_normals(n, disparity, planes, flat, vfov)
    ys, xs = np.mgrid[0:h, 0:w].astype(np.float32)
    if view is not None and camera_trusted(view, disparity):
        p, r = math.radians(view.get("pitch", 0.0)), math.radians(view.get("roll", 0.0))
        g = np.array(
            [math.sin(r), math.cos(r) * math.cos(p), -math.cos(r) * math.sin(p)], np.float32
        )
        along = g - (n @ g)[..., None] * n
        steep = np.linalg.norm(along, axis=-1)
        q = points + 0.02 * points[..., 2:3] * along
        fx = q[..., 0] / q[..., 2] * f + w / 2 - xs
        fy = q[..., 1] / q[..., 2] * f + h / 2 - ys
        rays = vanishing is not None
    else:
        tilt = np.hypot(n[..., 0], n[..., 1])
        fx, fy = -n[..., 0], -n[..., 1]  # n points into the surface; the rain runs off it
        steep = np.clip(tilt * RUNOFF_GAIN, 0.0, 1.0)
        rays = False
    norm = np.hypot(fx, fy) + 1e-9
    fx, fy = fx / norm, fy / norm
    if rays:
        rx = ((xs + 0.5) / w - vanishing[0]) * (w / h)
        ry = (ys + 0.5) / h - vanishing[1]
    else:
        rx, ry = np.zeros_like(xs), np.ones_like(xs)
    norm = np.hypot(rx, ry) + 1e-9
    rx, ry = rx / norm, ry / norm
    t = _sstep(STEEP[0], STEEP[1], steep)
    # the surface steers the rain only where its fall line holds one direction over COHERENT_SPAN
    # texels: where it turns every few texels it follows noise in the depth (a city of buildings
    # smaller than the map can resolve), and the rays or columns are drawn instead
    t = t * _sstep(COHERENT[0], COHERENT[1], coherence(fx, fy, t))
    vx, vy = t * fx + (1 - t) * rx, t * fy + (1 - t) * ry
    norm = np.hypot(vx, vy) + 1e-9
    d = np.clip(disparity, 0.0, 1.0)
    vx, vy = _edge_smooth(vx / norm, vy / norm, 0.2 + t, d, SMOOTH_ITERS)
    # a flat face whose fall line runs close to upright (a wall, a car door: today's columns) gains
    # nothing but a bow from the depth's broad errors: count it as flat, so it keeps today's rain
    off = np.degrees(np.arccos(np.clip(np.abs(vy), 0.0, 1.0)))
    t = t * (1.0 - _blur(flat * (1.0 - _sstep(WALL_ANGLE[0], WALL_ANGLE[1], off)), 2.0))
    return vx, vy, t


def _solve(tx, ty, wx, wy, init, iters, eps=1e-4):
    """Least squares x with x[:, 1:] - x[:, :-1] ~ tx (weights wx) and x[1:] - x[:-1] ~ ty (wy),
    by conjugate gradients, a little pull toward 0 (`eps`) fixing each cut-off part's offset."""

    def apply(x):
        out = eps * x
        dx = (x[:, 1:] - x[:, :-1]) * wx
        dy = (x[1:] - x[:-1]) * wy
        out[:, 1:] += dx
        out[:, :-1] -= dx
        out[1:] += dy
        out[:-1] -= dy
        return out

    b = np.zeros_like(init)
    b[:, 1:] += wx * tx
    b[:, :-1] -= wx * tx
    b[1:] += wy * ty
    b[:-1] -= wy * ty
    x = init.copy()
    r = b - apply(x)
    p = r.copy()
    rr = float((r * r).sum())
    for _ in range(iters):
        ap = apply(p)
        alpha = rr / max(float((p * ap).sum()), 1e-30)
        x += alpha * p
        r -= alpha * ap
        new = float((r * r).sum())
        if new < 1e-14:
            break
        p = r + (new / rr) * p
        rr = new
    return x


def _down(a):
    h, w = a.shape[0] // 2 * 2, a.shape[1] // 2 * 2
    a = a[:h, :w]
    return 0.25 * (a[0::2, 0::2] + a[1::2, 0::2] + a[0::2, 1::2] + a[1::2, 1::2])


def _up(a, shape):
    return surfaces.resize(a.astype(np.float32), shape[0], shape[1])


def _weights(d, keep, edge=EDGE):
    """Edge weights of the grid solve: next to nothing across a depth break or open background."""
    wx = np.exp(-(((d[:, 1:] - d[:, :-1]) / edge) ** 2)) * (keep[:, 1:] * keep[:, :-1])
    wy = np.exp(-(((d[1:] - d[:-1]) / edge) ** 2)) * (keep[1:] * keep[:-1])
    return wx + 1e-3, wy + 1e-3


def _integrate(gx, gy, d, keep, levels=3, edge=EDGE):
    """x whose gradient (per texel) best fits (gx, gy), coarse to fine: the solve at half the
    size (gradients per coarse texel are twice as big) starts the finer one. `edge`: the
    disparity step between neighbours that cuts (EDGE on the label map; a finer map's steps are
    smaller in proportion), doubled at each coarser level."""
    if levels > 0 and min(gx.shape) >= 16:
        coarse = _integrate(
            2.0 * _down(gx),
            2.0 * _down(gy),
            _down(d),
            _down(keep),
            levels - 1,
            min(2.0 * edge, EDGE),
        )
        init = _up(coarse, gx.shape)
    else:
        init = np.zeros_like(gx)
    wx, wy = _weights(d, keep, edge)
    tx = 0.5 * (gx[:, 1:] + gx[:, :-1])
    ty = 0.5 * (gy[1:] + gy[:-1])
    return _solve(tx, ty, wx, wy, init, SOLVE_ITERS, SOLVE_PULL * (edge / EDGE) ** 2)


def grid(vx, vy, size, disparity, open_mask, scale=1.0):
    """(V, U) per texel in picture heights over glyph size: V grows along the streams, U across
    them (to the right of a stream running down). `scale`: texels per label map texel; the solve
    then starts that many halvings coarser and cuts at proportionally smaller steps."""
    levels = 3 + max(0, round(math.log2(scale)))
    edge = EDGE / scale
    h, _w = vx.shape
    d = np.clip(np.asarray(disparity, np.float32), 0.0, 1.0)
    keep = (np.asarray(open_mask) < 0.5).astype(np.float32)
    inv = (1.0 / h) / size  # one texel in picture heights, over the glyph size
    u = _integrate(vy * inv, -vx * inv, d, keep, levels, edge)
    # rows across the streams U actually got (not the ideal field), so they meet them square
    uy, ux = np.gradient(u)
    norm = np.hypot(ux, uy) + 1e-12
    sx, sy = -uy / norm, ux / norm
    flip = (sx * vx + sy * vy) < 0.0  # keep the field's sense: V grows the way the rain runs
    sx, sy = np.where(flip, -sx, sx), np.where(flip, -sy, sy)
    v = _integrate(sx * inv, sy * inv, d, keep, levels, edge)
    return v.astype(np.float32), u.astype(np.float32)


def _mode3(labels, passes):
    """Each integer label replaced by the most common one in its 3x3 neighbourhood."""
    lo = int(labels.min())
    shifted = (labels - lo).astype(np.uint8)
    for _ in range(passes):
        padded = np.pad(shifted, 1, mode="edge")
        kinds = int(shifted.max()) + 1
        counts = np.zeros((kinds,) + shifted.shape, np.int8)
        for dy in range(3):
            for dx in range(3):
                window = padded[dy : dy + shifted.shape[0], dx : dx + shifted.shape[1]]
                for k in range(kinds):
                    counts[k] += window == k
        shifted = counts.argmax(0).astype(np.uint8)
    return shifted.astype(np.int32) + lo


def level(x, size, scale=1.0):
    """x rescaled by powers of two so its cells are about their glyph size across: (x, level).
    `scale`: texels of this map per texel of the label map (the blurs are in those)."""
    h = x.shape[0]
    gy, gx = np.gradient(x)
    spread = np.hypot(gx, gy) * h * size  # cells of x per glyph cell
    lg = _blur(np.log2(np.maximum(spread, 1e-6)), LEVEL_BLUR * scale)
    k = np.clip(np.round(lg), -MAX_LEVEL, MAX_LEVEL).astype(np.int32)
    k = _mode3(k, round(LEVEL_PASSES * scale))
    return (x * np.exp2(-k)).astype(np.float32), k


def distortion(v, u, size, kv, ku, texel_scale=1.0):
    """Per texel, how far the grid's cells are from square glyph cells of their size, after the
    power-of-two levels kv, ku (taken from the unscaled grid, so a level's edge is no stretch): 1 at
    the MAX_STRETCH / MAX_SKEW limits, above it beyond them. Also (stretch part, skew part)."""
    h = v.shape[0]
    scale = h * size  # gradients per texel back to cells of their own size
    vy, vx = np.gradient(v)
    uy, ux = np.gradient(u)
    sv = np.hypot(vx, vy) * scale * np.exp2(-kv)
    su = np.hypot(ux, uy) * scale * np.exp2(-ku)
    stretch = np.maximum(np.maximum(sv, su), 1.0 / np.maximum(np.minimum(sv, su), 1e-6))
    skew = np.abs(vx * ux + vy * uy) / np.maximum(np.hypot(vx, vy) * np.hypot(ux, uy), 1e-9)
    a = np.log(stretch) / math.log(MAX_STRETCH)
    b = skew / MAX_SKEW
    return _blur(np.maximum(a, b), 1.5 * texel_scale), a, b


def sharpness(lum, shape, width=1024):
    """Fine detail over coarse detail of the picture (`lum` 0..1, full size), at `shape`: low where
    the picture is out of focus, whatever its brightness."""
    h, w = lum.shape
    step = max(1, w // width)
    small = np.asarray(lum[::step, ::step], np.float32)
    blur = surfaces._blur2
    fine = blur(np.abs(small - blur(small, 1.0)), 8.0)
    coarse = blur(np.abs(blur(small, 2.0) - blur(small, 8.0)), 8.0)
    return surfaces.resize(fine / (coarse + 0.004), shape[0], shape[1])


def _confused(view):
    """GeoCalib's read gives no camera to trust for a picture with little subject: rolled over
    CONFUSED_ROLL, or unsure of the pitch with few lines to go on."""
    if abs(view.get("roll", 0.0)) > CONFUSED_ROLL:
        return True
    unsure = view.get("pitch_unc", 0.0) > surfaces.VIEW_TRUST
    return unsure and view.get("structure", 1.0) < WEAK_STRUCTURE


def tables(disparity, open_mask, view, vanishing, lum=None, sharp=None, planes=None, fine=None):
    """Field tables for the shader (rows, cols, 4) float32: R = V, G = U (both before their levels),
    B = glyph size (0 where today's grid draws instead: open background, flat ground, plain
    backdrops, squashed cells), A = the two levels (see LEVEL_CODE), and (v_min, v_max) after
    levels. `lum` (0..1, the map's size) finds the plain backdrops and haze, `sharp` (see
    sharpness) what is out of focus, `planes` (the detector's) the flat faces. `fine`: the same
    disparity at more texels (surfaces.FINE_SIZE): the directions and what is handed back are
    still worked out on `disparity`, but the grid is laid on `fine`, so it is cut at the real
    silhouettes and the table has its size. None for a picture
    with no real camera (a repeating pattern) or no solid surface (see NO_SUBJECT), which keeps
    today's grid."""
    if view is not None and view.get("structure", 1.0) < surfaces.PATTERN_STRUCTURE:
        return None
    disparity = np.asarray(disparity, np.float32)
    if view is not None and _confused(view):
        subject = surfaces.subject_mask(disparity, open_mask) > 0.5
        if subject.mean() < NO_SUBJECT:
            return None
    vx, vy, steep = directions(disparity, view, vanishing, planes)
    size = SIZE_FAR + (SIZE_NEAR - SIZE_FAR) * np.clip(_blur(disparity, 4.0), 0.0, 1.0)
    # what today's grid draws instead (besides squashed cells, below), on the label map's scale
    good = (open_mask < 0.5) & (_blur(steep, 2.0) >= FLAT_HANDBACK)
    if lum is not None:
        gy, gx = np.gradient(_blur(lum, 0.7))
        texture = _blur(np.hypot(gx, gy), 3.0)
        d = np.clip(disparity, 0.0, 1.0)
        good &= ~((d < BACKDROP_DEPTH) & (texture < BACKDROP_TEXTURE))
        good &= ~((d < HAZE_DEPTH) & (texture < HAZE_TEXTURE))
    if sharp is not None:
        good &= _blur(sharp, 1.5) >= BLUR_SHARPNESS
    scale = 1.0
    if fine is not None and fine.shape[0] > disparity.shape[0]:
        fh, fw = fine.shape
        scale = fh / disparity.shape[0]
        vx, vy = surfaces.resize(vx, fh, fw), surfaces.resize(vy, fh, fw)
        norm = np.hypot(vx, vy) + 1e-9
        vx, vy = vx / norm, vy / norm
        size = surfaces.resize(size, fh, fw)
        open_mask = surfaces.resize(np.asarray(open_mask, np.float32), fh, fw)
        good = surfaces.resize(good.astype(np.float32), fh, fw) >= 0.5
        disparity = np.asarray(fine, np.float32)
    v, u = grid(vx, vy, size, disparity, open_mask, scale)
    lv, kv = level(v, size, scale)
    _, ku = level(u, size, scale)
    bad = distortion(v, u, size, kv, ku, scale)[0]
    # the shader scales V and U by their levels itself: scaled here, a level's edge would be a jump
    # the field texture's linear filter blends into a strip of wrong cells (a seam)
    good &= (open_mask < 0.5) & (bad <= 1.0)
    # no specks of either grid inside the other
    good = _blur(good.astype(np.float32), 1.5 * scale) >= 0.5
    size = np.where(good, size, 0.0).astype(np.float32)
    code = ((kv + MAX_LEVEL) * LEVEL_CODE + (ku + MAX_LEVEL)).astype(np.float32)
    out = np.ascontiguousarray(np.stack([v, u, size, code], 2), np.float32)
    return out, (float(lv.min()), float(lv.max()))
