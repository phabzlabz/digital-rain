"""Pixel parity of the wallpaper against the saver's golden frames.

The wallpaper renders the same frame as tools/checks/frame_harness.py (1024x576, t = 5 s, glyph
scale 1, run 0, no upscaling) in a browser, posts it back, and this script compares it with
tools/checks/golden/gpu_<preset>_off.png using the saver's own comparison. The golden frames are
valid for the build machine's GPU. The limits are the saver's own gate. Measured on an RTX 4080:
no pixel off by more than 1 unit share 0, largest difference 2.

  python wallpaper/parity.py serve          # serves dist/wallpaper and accepts the captures
  (open http://localhost:8765/index.html?golden=film_1999&preset=film_1999&glyph_scale=1&run=0
   in a browser for each preset, and for the message golden
   index.html?golden=film_1999_message&preset=film_1999&glyph_scale=1&run=0&message=clock_fixed
   &clock_layout=stack&clock_position=top_right&clock_24h=1&easter_egg=0&runup=4
   &now=2026-12-01T23:07:00)
  python wallpaper/parity.py compare        # compares the captures in dist/parity/

Picture analysis (Laid over the rain): the wallpaper analyses each picture in the browser with a
hand port of image_layer.analyse (src/analysis.js). This runs the saver's analysis and the port, in
node, on the same decoded pictures and fails when they differ by more than the limits below:

  python wallpaper/parity.py analysis
"""

import dataclasses
import functools
import http.server
import json
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
OUT = os.path.join(ROOT, "dist", "parity")
PORT = 8765
PRESETS = ("film_1999", "reloaded", "resurrections")
# the message golden: the stacked always-up clock at a fixed time, after a 4 s run-up
MESSAGE = "film_1999_message"
MESSAGE_BOX = (512, 0, 1024, 224)  # x0, y0, x1, y1 of the stacked clock (top right) with its glow
MAX_SHARE = 0.001  # the saver's own gate (check_film GOLDEN_MAX_SHARE)
MAX_DIFF = 8  # largest channel difference, also the saver's gate


# Picture analysis limits. The texture channels are 8-bit and go through several quantising
# resamples; the depth field tables are float.
TEXEL_MEAN = 0.25  # mean absolute difference per channel, in 8-bit units
TEXEL_SHARE = 0.01  # share of texels off by more than TEXEL_OFF
TEXEL_OFF = 2
VP_OFF = 0.021  # vanishing point position: one candidate grid step (1.2 / 60, picture widths)
VP_CONF_OFF = 0.02
FIELD_OFF = 1e-3  # depth field tables and their v range, absolute


class Handler(http.server.SimpleHTTPRequestHandler):
    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def do_POST(self):
        name = os.path.basename(self.path.split("name=")[-1]) or "capture"
        os.makedirs(OUT, exist_ok=True)
        with open(os.path.join(OUT, name + ".png"), "wb") as fh:
            fh.write(self.rfile.read(int(self.headers["Content-Length"])))
        self.send_response(204)
        self.end_headers()

    def log_message(self, *args):
        pass


def serve():
    directory = os.path.join(ROOT, "dist", "wallpaper")
    handler = functools.partial(Handler, directory=directory)
    print(f"serving {directory} on http://localhost:{PORT}/ (captures go to {OUT})")
    http.server.ThreadingHTTPServer(("127.0.0.1", PORT), handler).serve_forever()


def compare():
    sys.path.insert(0, os.path.join(ROOT, "tools", "checks"))
    sys.path.insert(0, ROOT)
    import frame_harness as fh

    failed = False
    for preset in (*PRESETS, MESSAGE):
        capture = os.path.join(OUT, preset + ".png")
        if not os.path.exists(capture):
            print(f"{preset}: no capture")
            failed = True
            continue
        name = f"gpu_{preset}.png" if preset == MESSAGE else f"gpu_{preset}_off.png"
        golden = fh.load_png(os.path.join(ROOT, "tools", "checks", "golden", name))
        img = fh.load_png(capture)
        if img.shape != golden.shape:
            print(f"{preset}: size {img.shape} != {golden.shape}")
            failed = True
            continue
        if preset == MESSAGE:
            # The letters come from two font rasterisers (pygame and the browser's canvas), so the
            # clock's own pixels differ. The box is checked by the saver and the wallpaper placing
            # it at the same cells, and everything outside it must still match.
            x0, y0, x1, y1 = MESSAGE_BOX
            img, golden = img.copy(), golden.copy()
            img[y0:y1, x0:x1] = golden[y0:y1, x0:x1]
        share, mxd = fh.gpu_compare(img, golden)
        ok = share <= MAX_SHARE and mxd <= MAX_DIFF
        failed |= not ok
        print(f"{preset}: share {share:.5f}  max diff {mxd}" + ("" if ok else "  FAIL"))
    sys.exit(1 if failed else 0)


def _test_pictures(folder):
    """(name, path, detail, cell_px) of the parity pictures: drawn ones that reach every branch of
    the analysis (sky and horizon, a street-canyon vanishing point, a flat portrait) and the
    repository's own screenshots."""
    import numpy as np
    from PIL import Image

    rng = np.random.default_rng(7)
    os.makedirs(folder, exist_ok=True)

    def save(name, lum):
        path = os.path.join(folder, name + ".png")
        rgb = np.clip(lum, 0, 255).astype(np.uint8)
        Image.fromarray(np.stack([rgb, (rgb * 0.9).astype(np.uint8), rgb // 2 + 40], 2)).save(path)
        return path

    # a skyline: smooth sky over buildings with lit windows, a shore line, rippled water
    w, h = 960, 540
    y = np.arange(h)[:, None] * np.ones((1, w))
    city = 230.0 - 80.0 * y / h
    shore = int(h * 0.62)
    x0 = 0
    while x0 < w:
        bw = min(int(rng.integers(40, 110)), w - x0)
        top = int(rng.integers(int(h * 0.2), int(h * 0.5)))
        city[top:shore, x0 : x0 + bw] = rng.integers(30, 70)
        win = rng.random((shore - top, bw)) > 0.93
        city[top:shore, x0 : x0 + bw][win] = 220
        x0 += bw + int(rng.integers(0, 12))
    city[shore : shore + 3] = 250
    city[shore + 3 :] = (
        60
        + 25 * np.sin(np.arange(h - shore - 3)[:, None] * 0.9)
        + rng.normal(0, 6, (h - shore - 3, w))
    )
    # converging lines: a corridor seen down its length, no sky
    w2, h2 = 800, 500
    lines = np.full((h2, w2), 90.0) + rng.normal(0, 4, (h2, w2))
    vx, vy = 470, 210
    for angle in np.linspace(0.0, 2 * np.pi, 40, endpoint=False):
        for r in range(900):
            px, py = int(vx + r * np.cos(angle)), int(vy + r * np.sin(angle))
            if 0 <= px < w2 and 0 <= py < h2:
                lines[py, px : px + 2] = 200
    # a portrait: a lit, textured face on a dark backdrop
    w3, h3 = 600, 720
    yy, xx = np.mgrid[0:h3, 0:w3]
    face = ((xx - 300) / 170.0) ** 2 + ((yy - 340) / 230.0) ** 2 < 1
    portrait = np.full((h3, w3), 12.0) + rng.normal(0, 2, (h3, w3))
    portrait[face] = 150 + 50 * np.sin(xx[face] * 0.05) + rng.normal(0, 12, face.sum())
    pictures = [
        ("city", save("city", city), 0.0, 0.0),
        ("city_detail", os.path.join(folder, "city.png"), 0.6, 18.0),
        ("corridor", save("corridor", lines), 0.0, 0.0),
        ("portrait", save("portrait", portrait), 0.0, 0.0),
    ]
    for name in ("picture", "screenshot", "look-reloaded"):
        pictures.append((name, os.path.join(ROOT, "docs", name + ".png"), 0.0, 0.0))
    return pictures


def analysis():
    """Run the saver's picture analysis and the wallpaper's port on the same pictures and
    compare them."""
    import numpy as np

    sys.path.insert(0, ROOT)
    os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
    from digital_rain import image_layer as il

    node = shutil.which("node")
    if node is None:
        sys.exit("analysis parity needs node on the PATH")
    work = os.path.join(OUT, "analysis")
    os.makedirs(work, exist_ok=True)
    pictures = _test_pictures(os.path.join(work, "pictures"))
    job = {"tuning": dataclasses.asdict(il.TUNING), "pictures": []}
    saver = {}
    for name, path, detail, cell_px in pictures:
        rgb = il.load_rgb(path, 4096)
        raw = os.path.join(work, name + ".rgb")
        rgb.tofile(raw)
        h, w = rgb.shape[:2]
        job["pictures"].append(
            {
                "rgb": raw,
                "width": w,
                "height": h,
                "detail": detail,
                "cell_px": cell_px,
                "out": os.path.join(work, name + ".js"),
            }
        )
        saver[name] = il.analyse(path, 4096, detail, cell_px, detect=False)
    with open(os.path.join(work, "job.json"), "w", encoding="utf-8") as fh:
        json.dump(job, fh)
    subprocess.run(
        [node, os.path.join(HERE, "parity_analysis.js"), os.path.join(work, "job.json")], check=True
    )

    failed = False
    for (name, *_), pic in zip(pictures, job["pictures"], strict=True):
        py = saver[name]
        with open(pic["out"] + ".json", encoding="utf-8") as fh:
            js = json.load(fh)
        problems = []
        a = np.frombuffer(py.texels, np.uint8).reshape(py.height, py.width, 4).astype(int)
        b = np.fromfile(pic["out"] + ".texels", np.uint8)
        if b.size != a.size:
            print(f"{name}: texel count {b.size} != {a.size}  FAIL")
            failed = True
            continue
        diff = np.abs(a - b.reshape(a.shape))
        report = []
        for c, label in enumerate(("lum", "background", "tone", "open")):
            mean, share = diff[..., c].mean(), (diff[..., c] > TEXEL_OFF).mean()
            report.append(f"{label} {mean:.3f}/{share:.4f}")
            if mean > TEXEL_MEAN or share > TEXEL_SHARE:
                problems.append(label)
        vp, jvp = py.vanishing_point, js["vanishing"]
        vp_off = max(abs(vp.x - jvp[0]), abs(vp.y - jvp[1]))
        if vp_off > VP_OFF or abs(vp.confidence - jvp[2]) > VP_CONF_OFF:
            problems.append(
                f"vanishing point {tuple(round(v, 3) for v in vp)} vs {[round(v, 3) for v in jvp]}"
            )
        info, jinfo = py.field.info, js["field"]["info"]
        if info.mode != jinfo[2]:
            problems.append(f"field mode {info.mode} vs {jinfo[2]}")
        tables = np.frombuffer(py.field.data, np.float32)
        jtables = np.fromfile(pic["out"] + ".field", np.float32)
        field_off = float(np.abs(tables - jtables).max()) if tables.size == jtables.size else np.inf
        range_off = max(
            abs(info.v_min - jinfo[0]),
            abs(info.v_max - jinfo[1]),
            abs(info.smallest_size - jinfo[3]),
        )
        if max(field_off, range_off) > FIELD_OFF:
            problems.append(f"field off by {max(field_off, range_off):.2e}")
        failed |= bool(problems)
        print(
            f"{name} ({py.width}x{py.height}, {js['ms']} ms in node): {'  '.join(report)}  "
            f"vp off {vp_off:.4f}  mode {int(info.mode)}  field off {max(field_off, range_off):.1e}"
            + ("  FAIL: " + "; ".join(problems) if problems else "")
        )
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    {"serve": serve, "compare": compare, "analysis": analysis}[
        sys.argv[1] if len(sys.argv) > 1 else "compare"
    ]()
