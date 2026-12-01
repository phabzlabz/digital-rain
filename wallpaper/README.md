# Wallpaper Engine wallpaper

A web (WebGL2) wallpaper for Wallpaper Engine that runs the same rain as the saver. It lives in this repository so the looks, shaders and glyph assets stay single-source.

Status: scaffold. `build.py` assembles the shaders and assets; the page and the JavaScript renderer are not written yet.

## Parity rule: a change to one is a change to the other

The saver (Windows and Mac) and the wallpaper render the same rain. A change that affects how the rain looks or what a setting does must be applied to both, or the pull request must say why the wallpaper is exempt.

| You change | Wallpaper effect |
|---|---|
| A shader in `assets/shaders/` | Picked up by `wallpaper/build.py`, which renders the templates and converts GLSL 330 to ES 3.00. Run `python wallpaper/build.py --check`, then load it in a browser. Syntax that ES 3.00 rejects is handled in `to_es300()`, not in the shader. |
| A preset in `assets/presets/` | Copied as is. Nothing else to do. |
| A glyph atlas or the film font | Copied as is. |
| `SCENE_PARAMS` or the pass structure in `gl_renderer.py` | Mirror it in `wallpaper/src/` (the JS renderer). |
| Uniform planning in `gl_renderer.py` (`_scene_plan`, `_final_plan`, `_frame_scene_uniforms`) or the look logic in `looks.py` | Mirror it in `wallpaper/src/`. This is the code that is duplicated by hand. |
| A setting in `settings.DEFAULTS`, `RANGES` or `ENUMS` | Add, or deliberately omit, the matching property in `wallpaper/project.json` (table below). |
| A look or a setting's behaviour in `README.md` or `wiki/` | Update the wallpaper column of the table below and the Workshop description. |

Both renderers are checked against the same golden frames (`tools/checks/golden/`). A pixel change made on purpose needs new goldens for the saver and a matching browser capture for the wallpaper.

## Settings

Kept as Wallpaper Engine properties:

`preset`, `direction`, `pulse`, `color`, `bloom`, `scanlines`, `interlace`, `vignette`, `flicker`, `speed`, `density`, `glyph_scale`, `trail_falloff`, `depth`, `easter_egg`, `message`, `message_text`, `clock_24h`, `clock_position`, and the message font family, bold, italic and size.

Left out, with the reason:

| Setting | Reason |
|---|---|
| `renderer` | A web page is always WebGL. |
| `upscaling`, `sharpness` | Wallpaper Engine sets the render quality. |
| `hdr`, `hdr_peak` | Chromium WebGL has no HDR output. |
| `frame_cap` | Wallpaper Engine's FPS setting does this. |
| `live_source`, `live_target`, `live_strength` | A web page can't read CPU or GPU load. |
| `monitors` | Wallpaper Engine runs one instance per monitor with its own profile. |
| `font_path` | A web page can't read an arbitrary file from disk. The film font is bundled. |
| `image_*` (pictures) | Deferred. Folder scanning isn't available to a web page, and the depth model needs a bundled or `onnxruntime-web` route. |

Keep this table and `project.json` in step with `digital_rain/settings.py`.

## Build

```powershell
python wallpaper/build.py            # writes dist/wallpaper/
python wallpaper/build.py --check    # temp build, fails on unconverted shaders (CI)
```

Run it from the dev venv (`requirements/requirements-dev.txt`). Test the folder in a browser, then in the Wallpaper Engine editor. Publishing to the Workshop is manual, through Wallpaper Engine's editor.

## Licences

The film font and atlases are Rezmason's (`assets/rezmason/LICENSE`), copied into the package as `fonts/LICENSE-Rezmason.txt`. Credit them in the Workshop description. The Matrix imagery carries a trademark risk that the owner decides on before publishing.
