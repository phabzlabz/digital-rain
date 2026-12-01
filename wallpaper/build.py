"""Assemble the Wallpaper Engine (web) wallpaper into dist/wallpaper/.

The shaders are not copied by hand: they are rendered from the same templates and
parameters the Python renderer uses (digital_rain.gl_renderer), then converted from
GLSL 330 core to WebGL2 (GLSL ES 3.00). Presets, glyph atlases and the film font are
copied from assets/. See wallpaper/README.md for the parity rules.

Usage (dev venv):  python wallpaper/build.py [--out DIR] [--check]
  --check  build into a temp folder and fail on any unconverted shader (used by CI).
"""

import argparse
import json
import os
import re
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

# Importing the renderer module builds every shader source (no window or GPU is touched).
from digital_rain import gl_renderer as gr  # noqa: E402

# name in the wallpaper -> GLSL source. These are the passes v1 needs; the HDR, FSR and
# multi-monitor-only programs are left out on purpose (see wallpaper/README.md).
SHADERS = {
    "fullscreen.vert": gr.FULLSCREEN_VS,
    "scene.frag": gr.SCENE_FS,
    "scene_pic.frag": gr.SCENE_PIC_FS,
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
    "assets/rezmason/matrixcode_msdf.png": "atlas/matrixcode_msdf.png",
    "assets/rezmason/megacity_msdf.png": "atlas/megacity_msdf.png",
    "assets/rezmason/resurrections_msdf.png": "atlas/resurrections_msdf.png",
    "assets/rezmason/resurrections_glint_msdf.png": "atlas/resurrections_glint_msdf.png",
    "assets/rezmason/Matrix-Code.ttf": "fonts/Matrix-Code.ttf",
    "assets/rezmason/glyph-order.txt": "fonts/glyph-order.txt",
    "assets/rezmason/LICENSE": "fonts/LICENSE-Rezmason.txt",
}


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
            fh.write(to_es300(source))
    for src, dst in COPY.items():
        src, dst = os.path.join(ROOT, src), os.path.join(out, dst)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        (shutil.copytree if os.path.isdir(src) else shutil.copy2)(src, dst)
    for name in ("index.html", "project.json"):
        path = os.path.join(HERE, name)
        if os.path.exists(path):
            shutil.copy2(path, out)
    src_js = os.path.join(HERE, "src")
    if os.path.isdir(src_js):
        shutil.copytree(src_js, os.path.join(out, "src"))
    # the shaders list, so the page loads exactly what the build produced
    with open(os.path.join(out, "manifest.json"), "w", encoding="utf-8") as fh:
        json.dump({"shaders": sorted(SHADERS), "max_mon": gr.MAX_MON}, fh, indent=2)
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", default=os.path.join(ROOT, "dist", "wallpaper"))
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    out = tempfile.mkdtemp(prefix="wallpaper-") if args.check else args.out
    build(out)
    placeholder = re.compile(r"^(?!\s*//).*%\(\w+\)[sdf]", re.M)  # comments may mention one
    leftovers = [n for n in SHADERS if placeholder.search(to_es300(SHADERS[n]))]
    if leftovers:
        sys.exit("unsubstituted placeholders in: " + ", ".join(leftovers))
    print("wallpaper build OK:", out)
    if args.check:
        shutil.rmtree(out)


if __name__ == "__main__":
    main()
