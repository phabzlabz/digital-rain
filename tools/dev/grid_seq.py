"""Frame sequences of grid-mode pictures, to judge direction and perspective by motion.

    <venv python> tools/dev/grid_seq.py run LISTFILE OUT [--size 960x540] [--frames 4] [--step 0.25]
        [--label NAME ...] [--env KEY=VALUE ...]

LISTFILE holds one picture path per line. Each picture is staged alone in OUT/stage/NN (the show
then holds just it), its depth map is cached in OUT/cache, and `--frames` frames `--step` seconds
apart are rendered 20 s in (one process per picture) into OUT/LABEL/NN_K.png. Run it twice with
different --env (say DIGITALRAIN_IMAGE_GRID_FAN_REGIONS=0 and =1) and a different --label, then:

    <venv python> tools/dev/grid_seq.py sheet OUT LABEL_A LABEL_B

writes OUT/seq_NN.png: the frames of A over those of B, one file per picture.
"""

import argparse
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools", "checks"))
START = 20.0


def _save(arr, path):
    import pygame

    pygame.image.save(pygame.surfarray.make_surface(arr.swapaxes(0, 1).copy()), path)


def _load(path):
    import pygame

    return pygame.surfarray.array3d(pygame.image.load(path)).swapaxes(0, 1)


def one(stage, out_prefix, preset, size, frames, step):
    import frame_harness

    cfg = frame_harness.case_cfg(
        ROOT, preset, image_dir=stage, image_mode="grid", image_period=60.0, image_gap=0.0
    )
    times = [START - 12.0] + [START + k * step for k in range(frames)]
    for k, frame in enumerate(frame_harness.gpu_frames(ROOT, cfg, size, times)[1:]):
        _save(frame, "%s_%d.png" % (out_prefix, k))


def run(args):
    os.makedirs(args.out, exist_ok=True)
    os.environ["DIGITALRAIN_SURFACE_CACHE"] = os.path.join(args.out, "cache")
    from digital_rain import image_layer, surfaces

    os.makedirs(os.path.join(args.out, args.label), exist_ok=True)
    env = os.environ.copy()
    for item in args.env:
        key, value = item.split("=", 1)
        env[key] = value
    with open(args.list) as listing:
        paths = [p.strip() for p in listing if p.strip()]
    for i, path in enumerate(paths):
        stage = os.path.join(args.out, "stage", "%02d" % i)
        os.makedirs(stage, exist_ok=True)
        link = os.path.join(stage, os.path.basename(path))
        if not os.path.lexists(link):
            os.symlink(path, link)
        surfaces.fill_cache(link, image_layer.load_rgb)
        prefix = os.path.join(args.out, args.label, "%02d" % i)
        child = subprocess.run(
            [
                sys.executable,
                "-I",
                __file__,
                "one",
                stage,
                prefix,
                "--preset",
                args.preset,
                "--size",
                args.size,
                "--frames",
                str(args.frames),
                "--step",
                str(args.step),
            ],
            capture_output=True,
            text=True,
            env=env,
            check=False,
        )
        result = "ok" if child.returncode == 0 else child.stderr[-800:]
        print("%02d %s %s" % (i, os.path.basename(path), result))


def sheet(args):
    import numpy as np

    n = 0
    while os.path.exists(os.path.join(args.out, args.a, "%02d_0.png" % n)):
        rows = []
        for label in (args.a, args.b):
            frames = []
            k = 0
            while os.path.exists(os.path.join(args.out, label, "%02d_%d.png" % (n, k))):
                frames.append(_load(os.path.join(args.out, label, "%02d_%d.png" % (n, k))))
                k += 1
            rows.append(np.concatenate(frames, axis=1))
        _save(np.concatenate(rows, axis=0), os.path.join(args.out, "seq_%02d.png" % n))
        n += 1
    print(n, "sheets")


def main():
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("list")
    r.add_argument("out")
    r.add_argument("--label", default="a")
    r.add_argument("--env", nargs="*", default=[])
    o = sub.add_parser("one")
    o.add_argument("stage")
    o.add_argument("out")
    for s in (r, o):
        s.add_argument("--preset", default="film_1999")
        s.add_argument("--size", default="960x540")
        s.add_argument("--frames", type=int, default=4)
        s.add_argument("--step", type=float, default=0.25)
    c = sub.add_parser("sheet")
    c.add_argument("out")
    c.add_argument("a")
    c.add_argument("b")
    args = p.parse_args()
    if args.cmd == "run":
        run(args)
    elif args.cmd == "sheet":
        sheet(args)
    else:
        size = tuple(int(x) for x in args.size.split("x"))
        one(args.stage, args.out, args.preset, size, args.frames, args.step)


if __name__ == "__main__":
    main()
