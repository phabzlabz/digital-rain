"""Assemble the Wallpaper Engine (web) wallpaper into dist/wallpaper/.

The shaders are not copied by hand: they are rendered from the same templates and
parameters the Python renderer uses (digital_rain.gl_renderer), then converted from
GLSL 330 core to WebGL2 (GLSL ES 3.00). Presets, glyph atlases and the film font are
copied from assets/. See wallpaper/README.md for the parity rules.

Usage (dev venv):  python wallpaper/build.py [--out DIR] [--check]
  --check  build into a temp folder and fail on any unconverted shader (used by CI).
"""

import argparse
import base64
import json
import os
import re
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)

# Importing the renderer module builds every shader source (no window or GPU is touched).
import bake  # noqa: E402

from digital_rain import gl_renderer as gr  # noqa: E402

# name in the wallpaper -> GLSL source. These are the passes v1 needs; the HDR, FSR and
# multi-monitor-only programs are left out on purpose (see wallpaper/README.md).
SHADERS = {
    "fullscreen.vert": gr.FULLSCREEN_VS,
    "scene.frag": gr.SCENE_FS,
    "down.frag": gr.DOWN_FS,
    "blur.frag": gr.BLUR_FS,
    "final.frag": gr.FINAL_FS,
}
ES_HEADER = "\n".join(
    [
        "#version 300 es",
        "precision highp float;",
        "precision highp int;",
        "precision highp sampler2D;",
        "",
    ]
)
COPY = {
    "assets/presets": "presets",
    "assets/rezmason/Matrix-Code.ttf": "fonts/Matrix-Code.ttf",
    "assets/rezmason/glyph-order.txt": "fonts/glyph-order.txt",
    "assets/rezmason/LICENSE": "fonts/LICENSE-Rezmason.txt",
}


# Features the wallpaper never uses, fixed to 0 so the compiler drops their code. ANGLE compiles
# the scene shader through HLSL, and with the picture and message paths left in it took 22 s on a
# cold start (3 s without). Each becomes a constant instead of a uniform; rain.js ignores the
# uniform setting for it. Pictures are Laid over the rain only, so the grid path (Drawn by the
# rain) stays out. u_msg_on, u_img_on and u_rev_pass are fixed per load in rain.js instead: 0
# unless the message is on or there are pictures to show.
OFF_FLAGS = ("u_img_grid",)


def specialise(name, source):
    if name != "scene.frag":
        return source
    for flag in OFF_FLAGS:
        source, n = re.subn(
            rf"^\s*uniform\s+int\s+{flag}\s*;.*$", f"const int {flag} = 0;", source, flags=re.M
        )
        if n != 1:
            raise ValueError(f"scene.frag has no 'uniform int {flag}' to fix to 0")
    return source


def to_es300(source):
    """GLSL 330 core -> GLSL ES 3.00. Only the header changes today; anything else the
    ES compiler rejects is found by the browser check and handled here, in one place."""
    body = re.sub(r"^\s*#version\s+330(\s+core)?\s*\n", "", source, count=1)
    if "#version" in body:
        raise ValueError("shader has a second #version line")
    return ES_HEADER + body


def build(out):
    if os.path.isdir(out):
        shutil.rmtree(out)
    os.makedirs(os.path.join(out, "shaders"))
    for name, source in SHADERS.items():
        with open(os.path.join(out, "shaders", name), "w", encoding="utf-8", newline="\n") as fh:
            fh.write(to_es300(specialise(name, source)))
    for src, dst in COPY.items():
        src, dst = os.path.join(ROOT, src), os.path.join(out, dst)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        (shutil.copytree if os.path.isdir(src) else shutil.copy2)(src, dst)
    for name in ("index.html",):
        path = os.path.join(HERE, name)
        if os.path.exists(path):
            shutil.copy2(path, out)
    shutil.copy2(os.path.join(ROOT, "docs", "screenshot.png"), os.path.join(out, "preview.png"))
    data = bake.bake(out)
    src_js = os.path.join(HERE, "src")
    if os.path.isdir(src_js):
        shutil.copytree(src_js, os.path.join(out, "src"), dirs_exist_ok=True)
    # One script holds the shaders, presets and constants: a web wallpaper loaded from disk
    # may not be allowed to fetch() local files, but it can always load a script.
    presets = {}
    for name in data["preset_names"]:
        path = os.path.join(ROOT, "assets", "presets", name + ".json")
        if os.path.exists(path):
            with open(path, encoding="utf-8") as fh:
                presets[name] = json.load(fh)
    shaders = {n: to_es300(specialise(n, s)) for n, s in SHADERS.items()}
    # Atlases go in as data URIs: a page loaded from disk can taint a WebGL texture made from a
    # file:// image, which a data: URI never does.
    images = {}
    for key in ("classic", "classic_fill", "resurrections"):
        with open(os.path.join(out, "atlas", key + ".png"), "rb") as fh:
            images[key] = "data:image/png;base64," + base64.b64encode(fh.read()).decode()
    bundle = {"shaders": shaders, "data": data, "presets": presets, "atlas_images": images}
    with open(os.path.join(out, "bundle.js"), "w", encoding="utf-8", newline="\n") as fh:
        fh.write("window.RAIN_BUNDLE = " + json.dumps(bundle) + ";\n")
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", default=os.path.join(ROOT, "dist", "wallpaper"))
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    out = tempfile.mkdtemp(prefix="wallpaper-") if args.check else args.out
    build(out)
    placeholder = re.compile(r"^(?!\s*//).*%\(\w+\)[sdf]", re.M)  # comments may mention one
    leftovers = [n for n in SHADERS if placeholder.search(to_es300(specialise(n, SHADERS[n])))]
    if leftovers:
        sys.exit("unsubstituted placeholders in: " + ", ".join(leftovers))
    print("wallpaper build OK:", out)
    if args.check:
        shutil.rmtree(out)


if __name__ == "__main__":
    main()
