"""Bake what the browser can't compute: the glyph atlases (rasterised with the saver's own
glyph code) and the shared constants the JS renderer reads (build.py puts them in bundle.js).

Everything here reuses digital_rain code, so the wallpaper's glyph tiles and numbers are the
saver's, not a copy.
"""

import json
import os

import numpy as np
import pygame

from digital_rain import gl_renderer as gr
from digital_rain import glyphs, looks, settings


def _sheet_info(count):
    gx = gr.ATLAS_COLUMNS
    gy = (count + gx - 1) // gx
    return gx, gy


def bake_classic(out, fill=None):
    """The classic atlas, as an RGB PNG whose red channel is the coverage (the saver uploads
    the same red channel as a one-component texture)."""
    pairs, _source = glyphs.glyph_set(4.0, "")
    gx, gy = _sheet_info(len(pairs))
    cw, ch = gr.ATLAS_CELL
    sheet = pygame.Surface((gx * cw, gy * ch))
    if fill is not None:
        mx, my = gr.ATLAS_MARGIN
        iw, ih = cw - 2 * mx, ch - 2 * my
        stretch = glyphs.ink_stretch(pairs, iw, ih, fill)
    for i, (g, font, fx, fy) in enumerate(pairs):
        if fill is not None:
            tile = glyphs.render_glyph(g, font, fx, fy, iw, ih, stretch)
            sheet.blit(tile, ((i % gx) * cw + mx, (i // gx) * ch + my))
        else:
            tile = glyphs.render_glyph(g, font, fx, fy, cw, ch)
            sheet.blit(tile, ((i % gx) * cw, (i // gx) * ch))
    pygame.image.save(sheet, out)
    return [float(gx), float(gy), gr.ATLAS_MARGIN[0] / cw, gr.ATLAS_MARGIN[1] / ch, len(pairs)]


def bake_resurrections(out):
    """The Resurrections tiles: R glyph coverage, G glint, as an RGB PNG."""
    cov, glint = glyphs.resurrection_set()
    gx, gy = _sheet_info(len(cov))
    cw, ch = gr.ATLAS_CELL
    mx, my = gr.ATLAS_MARGIN
    sheet = np.zeros((gy * ch, gx * cw, 3), np.uint8)
    for i, (a, b) in enumerate(zip(cov, glint, strict=True)):
        x0, y0 = (i % gx) * cw + mx, (i // gx) * ch + my
        sheet[y0 : y0 + a.shape[0], x0 : x0 + a.shape[1], 0] = a
        sheet[y0 : y0 + b.shape[0], x0 : x0 + b.shape[1], 1] = b
    surface = pygame.image.frombytes(sheet.tobytes(), (gx * cw, gy * ch), "RGB")
    pygame.image.save(surface, out)
    return [float(gx), float(gy), mx / cw, my / ch, len(cov)]


def constants(atlases):
    """The numbers the JS renderer needs, from the saver's modules."""
    return {
        "cell": [settings.CELL_W, settings.CELL_H],
        "trail_rows": list(settings.TRAIL_LEN_ROWS),
        "layers": settings.LAYERS,
        "colors": {k: [list(v[0]), list(v[1])] for k, v in settings.COLORS.items()},
        "speed_rows_per_sec": list(settings.SPEED_ROWS_PER_SEC),
        "max_mon": gr.MAX_MON,
        "max_layers": gr.MAX_LAYERS,
        "palette_stops": gr.PALETTE_STOPS,
        "pyramid_levels": list(gr.PYRAMID_LEVELS),
        "no_ink_dots": list(gr.NO_INK_DOTS),
        "msg_hold": gr.MSG_HOLD,
        "pulse": [looks.PULSE_P, looks.PULSE_H],
        "neutral": {k: v for k, v in looks.NEUTRAL.items()},
        "optional_keys": list(looks.OPTIONAL_KEYS),
        "preset_names": list(settings.PRESET_NAMES),
        "atlases": atlases,
        "phrases": list(settings.PHRASES),
        "defaults": {
            **{key: settings.DEFAULTS[key] for key, *_ in PROPERTIES},
            **{key: spec["value"] for key, spec in WALLPAPER_ONLY.items()},
        },
    }


def bake(out_dir):
    """Write the atlas PNGs into out_dir and return the constants for the JS renderer."""
    os.makedirs(os.path.join(out_dir, "atlas"), exist_ok=True)
    pygame.init()
    fill = tuple(looks.PRESETS["film_1999"]["ink_fill"])
    atlases = {
        "classic": bake_classic(os.path.join(out_dir, "atlas", "classic.png")),
        "fill": bake_classic(os.path.join(out_dir, "atlas", "classic_fill.png"), fill),
        "resurrections": bake_resurrections(os.path.join(out_dir, "atlas", "resurrections.png")),
    }
    data = constants(atlases)
    with open(os.path.join(out_dir, "project.json"), "w", encoding="utf-8") as fh:
        json.dump(project_json(data["defaults"]), fh, indent=2)
    return data


# (settings key, label, kind, step). Order is the order in Wallpaper Engine's panel. Keys not
# listed here are deliberately left out of the wallpaper (wallpaper/README.md).
PROPERTIES = (
    ("preset", "Look", "combo", None),
    ("direction", "Direction", "combo", None),
    ("pulse", "1999 stammer", "bool", None),
    ("color", "Colour", "combo", None),
    ("bloom", "Glow", "slider", 0.01),
    ("scanlines", "Scanlines", "slider", 0.01),
    ("interlace", "Interlace", "bool", None),
    ("vignette", "Vignette", "slider", 0.01),
    ("flicker", "Flicker", "slider", 0.005),
    ("grain_ink", "Film grain", "slider", 0.005),
    ("speed", "Fall speed", "slider", 0.05),
    ("density", "Rain density", "slider", 0.05),
    ("glyph_scale", "Glyph size", "slider", 0.05),
    ("trail_falloff", "Trail fade", "slider", 0.05),
    ("depth", "Three depth layers", "bool", None),
    ("message", "Message in the rain", "combo", None),
    ("message_text", "Message text", "textinput", None),
    ("clock_24h", "24-hour clock", "bool", None),
    ("clock_position", "Fixed clock position", "combo", None),
    ("clock_layout", "Clock layout", "combo", None),
    ("clock_font_size", "Clock size (36 is standard)", "slider", 1),
    ("message_position", "Message position", "combo", None),
    ("message_font", "Message font (installed family name)", "textinput", None),
    ("message_font_size", "Message size (36 is standard)", "slider", 1),
    ("message_bold", "Bold message", "bool", None),
    ("message_italic", "Italic message", "bool", None),
    ("easter_egg", "Messages from the film", "bool", None),
)
# Properties with no saver setting: the wallpaper has no render-quality control otherwise.
WALLPAPER_ONLY = {
    "render_scale": {
        "text": "Render scale (lower is faster, softer)",
        "type": "slider",
        "value": 1.0,
        "min": 0.5,
        "max": 1.0,
        "step": 0.05,
        "editable": True,
    },
}
# The film looks fix these effects (dialog_model.FIXED_EFFECTS); only Custom unlocks them, so the
# panel shows them only then. Otherwise they look like sliders that do nothing.
CUSTOM_ONLY = ("color", "bloom", "scanlines", "interlace", "vignette", "flicker", "grain_ink")
MESSAGE_ONLY = {
    "message_text": "message.value == 'text' || message.value == 'both'",
    "clock_24h": "message.value != 'off' && message.value != 'text'",
    "clock_position": "message.value == 'clock_fixed'",
    "clock_font_size": (
        "message.value == 'clock' || message.value == 'clock_fixed' || message.value == 'both'"
    ),
    "clock_layout": (
        "message.value == 'clock' || message.value == 'clock_fixed' || message.value == 'both'"
    ),
    "message_position": (
        "message.value == 'text' || message.value == 'both' || easter_egg.value == true"
    ),
    "message_font": "message.value != 'off' || easter_egg.value == true",
    "message_font_size": "message.value != 'off' || easter_egg.value == true",
    "message_bold": "message.value != 'off' || easter_egg.value == true",
    "message_italic": "message.value != 'off' || easter_egg.value == true",
}
LABELS = {
    "custom": "Custom",
    "clock_fixed": "Clock (always on)",
    "stack": "Stacked: day, date, time",
    "time_first": "Time, then day and date",
    "two_lines": "Two lines: day and date, time",
    "one_line": "One line",
    "random": "Random",
    "both": "Clock and text",
    **settings.PRESET_TITLES,
}


def project_json(defaults):
    """The Wallpaper Engine project file, generated from settings.DEFAULTS, RANGES and ENUMS
    so the property ranges and defaults can't drift from the saver's."""
    props = {}
    for order, (key, label, kind, step) in enumerate(PROPERTIES):
        prop = {"order": order, "text": label, "type": kind, "value": defaults[key]}
        if kind == "slider":
            lo, hi = settings.RANGES[key]
            prop.update(min=lo, max=hi, step=step, editable=True)
        elif kind == "combo":
            values = settings.PRESET_NAMES if key == "preset" else settings.ENUMS[key]
            prop["options"] = [
                {"label": LABELS.get(v, v.replace("_", " ").capitalize()), "value": v}
                for v in values
            ]
        if key in CUSTOM_ONLY:
            prop["condition"] = "preset.value == 'custom'"
        elif key in MESSAGE_ONLY:
            prop["condition"] = MESSAGE_ONLY[key]
        props[key] = prop
    for key, spec in WALLPAPER_ONLY.items():
        props[key] = {"order": len(props), **spec}
    return {
        "file": "index.html",
        "title": "Digital Rain",
        "type": "web",
        "preview": "preview.png",
        "description": "The Matrix digital rain, rendered on the GPU. Film looks measured "
        "against the films. Glyphs by Rezmason (Matrix-Code font, see fonts/LICENSE).",
        "tags": ["Abstract", "Sci-Fi"],
        "general": {"properties": props},
    }
