"""Pixel parity of the wallpaper against the saver's golden frames.

The wallpaper renders the same frame as tools/checks/frame_harness.py (1024x576, t = 5 s, glyph
scale 1, run 0, no upscaling) in a browser, posts it back, and this script compares it with
tools/checks/golden/gpu_<preset>_off.png using the saver's own comparison. The golden frames are
valid for the build machine's GPU. The limits are the saver's own gate. Measured on an RTX 4080:
no pixel off by more than 1 unit share 0, largest difference 2.

  python wallpaper/parity.py serve          # serves dist/wallpaper and accepts the captures
  (open http://localhost:8765/index.html?golden=film_1999&preset=film_1999&glyph_scale=1&run=0
   in a browser for each preset)
  python wallpaper/parity.py compare        # compares the captures in dist/parity/
"""

import functools
import http.server
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
OUT = os.path.join(ROOT, "dist", "parity")
PORT = 8765
PRESETS = ("film_1999", "reloaded", "resurrections")
MAX_SHARE = 0.001  # the saver's own gate (check_film GOLDEN_MAX_SHARE)
MAX_DIFF = 8  # largest channel difference, also the saver's gate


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
    for preset in PRESETS:
        capture = os.path.join(OUT, preset + ".png")
        if not os.path.exists(capture):
            print(f"{preset}: no capture")
            failed = True
            continue
        golden = fh.load_png(
            os.path.join(ROOT, "tools", "checks", "golden", f"gpu_{preset}_off.png")
        )
        img = fh.load_png(capture)
        if img.shape != golden.shape:
            print(f"{preset}: size {img.shape} != {golden.shape}")
            failed = True
            continue
        share, mxd = fh.gpu_compare(img, golden)
        ok = share <= MAX_SHARE and mxd <= MAX_DIFF
        failed |= not ok
        print(f"{preset}: share {share:.5f}  max diff {mxd}" + ("" if ok else "  FAIL"))
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    {"serve": serve, "compare": compare}[sys.argv[1] if len(sys.argv) > 1 else "compare"]()
