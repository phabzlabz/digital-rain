"""Picture checks: every film look draws a picture the way the 1999 look does.

The picture layer was tuned on film_1999. The later looks have another palette, a wider glow,
smaller glyphs and their own rain cell, and each of those once turned a picture into haze or lost
it. This check renders one made-up picture (a lit room: back wall with a bright panel, columns,
a floor running to the viewer, a dark ceiling with lamps) in both picture styles, in the three
film looks, and compares each later look with the 1999 frame of the same style:

- tone distance: the relative difference in mean brightness, in the 90th percentile and in glyph
  contrast (mean |L - blur(L)| / mean L), summed, on luminance scaled to each frame's own top,
  inside the area the 1999 frame lights (so a look's own black level does not count).
  Before the looks had picture values of their own this was 0.8 to 1.4; with them 0.1 to 0.45.
- legibility: correlation of 32x18 block brightness with the picture, which must not fall far
  below the 1999 frame's.

Needs a GL window and the real display driver. The depth map comes from the network this machine
has; without one the picture is drawn by the older detector in every look alike, and the
comparison still holds.

Usage: <venv python> tools/checks/check_pictures.py [--keep DIR]
"""

import os
import sys

import numpy as np
from PIL import Image, ImageFilter

TOOLS = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(TOOLS))
for folder in (ROOT, TOOLS):
    if folder not in sys.path:
        sys.path.insert(0, folder)

import hidden

hidden.setup()

import frame_harness as fh
from _gate import Checker, RunRoot, require_python

gate = Checker("check_pictures")

SIZE = (1440, 932)
TIMES = [8.0, 20.0]  # the first frame starts the picture, the second is measured
LOOKS = ("film_1999", "reloaded", "resurrections")
STYLES = ("grid", "classic")
# tone distance of a later look from the 1999 frame (see the module text), by picture style: the
# rain-drawn picture is tuned to within 0.1, the laid-over one to within 0.5
MAX_TONE_DISTANCE = {"grid": 0.3, "classic": 0.6}
# legibility of a later look, as a share of the 1999 frame's
MIN_LEGIBLE_SHARE = 0.75
BLOCKS = (32, 18)
# share of the 1999 frame's top above which a spot counts as picture (lit_area)
LIT_LEVEL = 0.08


def test_picture(width=1280, height=800):
    """A lit room in one-point perspective, as uint8 RGB."""
    y, x = np.mgrid[0:height, 0:width].astype(np.float32)
    u, v = x / width, y / height
    img = np.zeros((height, width), np.float32)
    # back wall between 0.3 and 0.7 of the width, 0.35 and 0.6 of the height
    wall = (np.abs(u - 0.5) < 0.2) & (v > 0.35) & (v < 0.6)
    img[wall] = 0.25
    panel = (np.abs(u - 0.5) < 0.08) & (v > 0.4) & (v < 0.55)
    img[panel] = 0.9
    # floor: brighter toward the viewer, with a lit pool under the panel
    floor = v >= 0.6
    img[floor] = (0.12 + 0.5 * (v - 0.6) / 0.4 * np.exp(-(((u - 0.5) / 0.35) ** 2)))[floor]
    # ceiling: dark, two lamps
    for cx in (0.38, 0.62):
        img += 0.8 * np.exp(-(((u - cx) / 0.05) ** 2 + ((v - 0.2) / 0.015) ** 2))
    # columns to both sides, nearer ones wider and brighter
    columns = ((0.08, 0.035, 0.5), (0.92, 0.035, 0.5), (0.22, 0.02, 0.35), (0.78, 0.02, 0.35))
    for cx, half, level in columns:
        img[(np.abs(u - cx) < half) & (v > 0.15) & (v < 0.9)] = level
    rng = np.random.default_rng(7)
    img += rng.normal(0.0, 0.01, img.shape).astype(np.float32)
    lum = np.clip(img, 0.0, 1.0)
    rgb = np.stack([lum * 0.85, lum, lum * 0.95], axis=2)
    return (rgb * 255).astype(np.uint8)


def luminance(frame):
    a = frame.astype(np.float32) / 255
    return 0.2126 * a[..., 0] + 0.7152 * a[..., 1] + 0.0722 * a[..., 2]


def _soft(lum, radius):
    image = Image.fromarray((np.clip(lum, 0.0, 1.0) * 255).astype(np.uint8))
    return np.asarray(image.filter(ImageFilter.GaussianBlur(radius)), np.float32) / 255


def _scaled(frame):
    lum = luminance(frame)
    return np.clip(lum / (np.percentile(lum, 99.9) + 1e-6), 0.0, 1.0)


def lit_area(reference):
    """Where the 1999 frame shows the picture: its luminance, blurred over a few cells, above
    LIT_LEVEL of its top. A look's own black level (the Resurrections green floor) lies outside."""
    return _soft(_scaled(reference), 12) > LIT_LEVEL


def tone(frame, area):
    """(mean, 90th percentile, glyph contrast) inside `area` of the frame's luminance over its own
    top. Glyph contrast is mean |L - blur(L)| / mean L: crisp glyphs score high, haze low."""
    lum = _scaled(frame)
    mean = float(lum[area].mean())
    contrast = float(np.abs(lum - _soft(lum, 6))[area].mean() / (mean + 1e-6))
    return mean, float(np.percentile(lum[area], 90)), contrast


def tone_distance(frame, reference):
    area = lit_area(reference)
    return sum(
        abs(a - b) / b for a, b in zip(tone(frame, area), tone(reference, area), strict=True)
    )


def _blocks(lum):
    bw, bh = BLOCKS
    h, w = lum.shape
    lum = lum[: h // bh * bh, : w // bw * bw]
    return lum.reshape(bh, lum.shape[0] // bh, bw, lum.shape[1] // bw).mean(axis=(1, 3)).ravel()


def legible(frame, picture):
    """Correlation of block brightness between the frame and the picture (cover-cropped)."""
    width, height = SIZE
    pic = Image.fromarray(picture)
    pw, ph = pic.size
    if pw / ph > width / height:
        cw = int(ph * width / height)
        pic = pic.crop(((pw - cw) // 2, 0, (pw - cw) // 2 + cw, ph))
    else:
        ch = int(pw * height / width)
        pic = pic.crop((0, (ph - ch) // 2, pw, (ph - ch) // 2 + ch))
    a = _blocks(luminance(np.asarray(pic.resize(SIZE))))
    b = _blocks(luminance(frame))
    return float(np.corrcoef(a, b)[0, 1]) if a.std() > 0 and b.std() > 0 else 0.0


def frames_of(folder, style):
    out = {}
    for look in LOOKS:
        cfg = fh.case_cfg(
            ROOT, look, image_dir=folder, image_mode=style, image_period=60.0, image_gap=0.0
        )
        out[look] = fh.gpu_frames(ROOT, cfg, SIZE, TIMES)[-1]
    return out


def style_gates(folder, style, picture, keep):
    print(f"pictures, style {style}:")
    frames = frames_of(folder, style)
    if keep:
        for look, frame in frames.items():
            Image.fromarray(frame).save(os.path.join(keep, f"{style}_{look}.png"))
    reference = frames["film_1999"]
    base = legible(reference, picture)
    print(f"  {'film_1999 legibility':34s} {base:10.3f}")
    gate.check(luminance(reference).mean() > 0.02, f"{style}: the 1999 frame is empty")
    for look in LOOKS[1:]:
        name = f"{style} {look} tone distance"
        value = tone_distance(frames[look], reference)
        ok = gate.within(name, value, None, MAX_TONE_DISTANCE[style])
        mark = "" if ok else "  FAIL"
        print(f"  {name:34s} {value:10.3f}  window - to {MAX_TONE_DISTANCE[style]:.3f}{mark}")
        name = f"{style} {look} legibility"
        value = legible(frames[look], picture)
        low = MIN_LEGIBLE_SHARE * base
        ok = gate.within(name, value, low, None)
        mark = "" if ok else "  FAIL"
        print(f"  {name:34s} {value:10.3f}  window {low:.3f} to -{mark}")


def main():
    if not require_python():
        return 1
    keep = sys.argv[sys.argv.index("--keep") + 1] if "--keep" in sys.argv else None
    if keep:
        os.makedirs(keep, exist_ok=True)
    with RunRoot("digitalrain_pictures_") as run:
        folder = run.subdir("pictures")
        os.environ["DIGITALRAIN_SURFACE_CACHE"] = run.subdir("cache")
        os.environ["DIGITALRAIN_IMAGE_SYNC"] = "1"
        picture = test_picture()
        path = os.path.join(folder, "room.png")
        Image.fromarray(picture).save(path)
        from digital_rain import image_layer, surfaces

        if surfaces._backend():
            surfaces.fill_cache(path, image_layer.load_rgb)
        for style in STYLES:
            gate.run(style_gates, folder, style, picture, keep)
    return gate.finish()


if __name__ == "__main__":
    sys.exit(main())
