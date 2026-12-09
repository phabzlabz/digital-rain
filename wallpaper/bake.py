"""Bake what the browser can't compute: the glyph atlases (rasterised with the saver's own
glyph code) and the shared constants the JS renderer reads (build.py puts them in bundle.js).

Everything here reuses digital_rain code, so the wallpaper's glyph tiles and numbers are the
saver's, not a copy.
"""

import dataclasses
import json
import os

import numpy as np
import pygame

from digital_rain import dialog_model, glyphs, image_layer, looks, settings
from digital_rain import gl_renderer as gr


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
        # the picture analysis and show (src/analysis.js, src/pictures.js) read the saver's tuning
        "image_tuning": dataclasses.asdict(image_layer.TUNING),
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


# Panel pages kept from the saver's dialog (dialog_model.PAGES). React to computer load has no
# wallpaper counterpart (wallpaper/README.md). Graphics holds the wallpaper-only render_scale,
# since the saver's Graphics page is otherwise all omitted settings.
PANEL_PAGES = ("look", "motion", "message", "rendering", "images")
# Control kind and slider step of each kept key. Everything else about a row, its page, its
# position and its label, comes from dialog_model so the two panels cannot drift apart.
CONTROLS = {
    "preset": ("combo", None),
    "direction": ("combo", None),
    "pulse": ("bool", None),
    "color": ("combo", None),
    "bloom": ("slider", 0.01),
    "scanlines": ("slider", 0.01),
    "vignette": ("slider", 0.01),
    "flicker": ("slider", 0.005),
    "grain_ink": ("slider", 0.005),
    "trail_falloff": ("slider", 0.05),
    "interlace": ("bool", None),
    "speed": ("slider", 0.05),
    "density": ("slider", 0.05),
    "glyph_scale": ("slider", 0.05),
    "depth": ("bool", None),
    "message": ("combo", None),
    "clock_position": ("combo", None),
    "clock_layout": ("combo", None),
    "clock_font_size": ("slider", 1),
    "clock_24h": ("bool", None),
    "message_text": ("textinput", None),
    "message_position": ("combo", None),
    "message_font": ("textinput", None),
    "message_bold": ("bool", None),
    "message_italic": ("bool", None),
    "message_font_size": ("slider", 1),
    "easter_egg": ("bool", None),
    "clock_over_pictures": ("bool", None),
    # Pictures: Laid over the rain only (image_mode classic), so How pictures appear is left out;
    # Wallpaper Engine always reads a directory property's subfolders, so Include subfolders is too
    "image_dir": ("directory", None),
    "image_order": ("combo", None),
    "image_detail": ("slider", 0.05),
    "image_period": ("slider", 5),
    "image_gap": ("slider", 1),
    "image_rush": ("slider", 0.1),
}
# Wording that differs from dialog_model.LABELS, and why. The saver's font picker holds bold,
# italic and size inside one dialog, so those three have no saver label; Wallpaper Engine has
# no picker, so each is its own row and says what it is for.
LABEL_OVERRIDES = {
    "message_bold": "Bold letters",
    "message_italic": "Italic letters",
    "message_font_size": "Letter size (36 is standard)",
}


def page_keys(page):
    """The kept setting keys of one saver page, in the saver's row order."""
    keys = []
    for key, kind in dialog_model.PAGE_ROWS[page]:
        if kind == "box":
            keys.extend(dialog_model.BOX_KEYS)
        elif kind == "fontpick":
            keys.extend(dialog_model.FONT_KEYS)
        else:
            keys.append(key)
    return [k for k in keys if k in CONTROLS]


def label_for(key):
    return LABEL_OVERRIDES.get(key) or dialog_model.LABELS[key]


# Panel order: ("group", page) header rows and ("prop", key) rows. Wallpaper Engine has no real
# sections, so a header is a label-only text property.
PANEL = []
for _page in PANEL_PAGES:
    PANEL.append(("group", _page))
    PANEL.extend(("prop", k) for k in page_keys(_page))
    if _page == "rendering":
        PANEL.append(("prop", "render_scale"))
PROPERTIES = tuple(
    (k, label_for(k), *CONTROLS[k]) for kind, k in PANEL if kind == "prop" and k in CONTROLS
)
# Properties with no saver setting: the wallpaper has no render-quality control otherwise.
WALLPAPER_ONLY = {
    "render_scale": {
        "text": "Render scale (lower is faster, softer)",  # saver has no such setting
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
    "clock_over_pictures": "message.value == 'clock_fixed'",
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
    specs = {k: (label, kind, step) for k, label, kind, step in PROPERTIES}
    for kind, key in PANEL:
        order = len(props)
        if kind == "group":
            props[f"group_{key}"] = {
                "order": order,
                "text": f"<h3>{dialog_model.PAGE_TITLES[key]}</h3>",
                "type": "text",
            }
            continue
        if key in WALLPAPER_ONLY:
            props[key] = {"order": order, **WALLPAPER_ONLY[key]}
            continue
        label, ptype, step = specs[key]
        prop = {"order": order, "text": label, "type": ptype, "value": defaults[key]}
        if ptype == "slider":
            lo, hi = settings.RANGES[key]
            prop.update(min=lo, max=hi, step=step, editable=True)
        elif ptype == "directory":
            # fetchall: the page gets every file of the folder, and later changes, through
            # userDirectoryFilesAddedOrChanged / userDirectoryFilesRemoved (src/main.js)
            prop["mode"] = "fetchall"
        elif ptype == "combo":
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
    return {
        "file": "index.html",
        "title": "Digital Rain",
        "type": "web",
        "preview": "preview.png",
        "description": "The Matrix digital rain, rendered on the GPU. Film looks measured "
        "against the films. Your own pictures can form over the rain: pick a Picture folder. "
        "Glyphs by Rezmason (Matrix-Code font, see fonts/LICENSE).",
        "tags": ["Abstract", "Sci-Fi"],
        "general": {"properties": props},
    }
