# Wallpaper Engine wallpaper

A web (WebGL2) wallpaper for Wallpaper Engine that runs the same rain as the saver. It lives in this repository so the looks, shaders and glyph assets stay single-source.

Status: v2.3.0 renders, with pictures Laid over the rain. All three film looks and Custom run in a browser (WebGL2) with the shaders unchanged apart from the header, at 1 to 3 ms a frame on an RTX 4080. Pixel parity: the three film looks match the saver's golden frames to within 2 units a channel (`parity.py`), and the message golden matches outside the clock's own box. Pictures are Laid over the rain only (`image_mode` classic), analysed in the page by a port of the saver's analysis that matches it exactly on the parity pictures (`parity.py analysis`). Releases attach the build as `DigitalRain-Wallpaper.zip`; the Workshop upload is manual. The wiki page [Wallpaper Engine](../wiki/Wallpaper-Engine.md) is the overview.

## Layout

| Path | What it is |
|---|---|
| `build.py` | Assembles `dist/wallpaper/`: converts the shaders, bakes the atlases, writes `bundle.js` and `project.json`. |
| `bake.py` | Rasterises the glyph atlases with the saver's own glyph code, exports the shared constants, and generates `project.json` from `settings.DEFAULTS`, `RANGES` and `ENUMS`. |
| `index.html`, `src/main.js` | The page: Wallpaper Engine properties, canvas size, frame loop. `?preset=reloaded&speed=1.5` sets properties in a plain browser. |
| `src/looks.js` | Hand port of `looks.resolve`, `settings.active_layers` and the time helpers. |
| `src/message.js` | Hand port of `rain_message.py`: the message and clock. |
| `src/rain.js` | Hand port of the pass structure and uniform planning in `gl_renderer.py`, the picture reveal pass included. |
| `src/analysis.js` | Hand port of the brightness-only picture analysis in `image_layer.py` (`analyse` with `detect=False`), with `pygame.transform.smoothscale` ported bit for bit. Runs in a worker built from its own source, or on the page when a worker cannot start. |
| `src/pictures.js` | Hand port of `image_layer.ImageLayer`: the order, timing, sweep and speed-up of the show, and the texture upload. |
| `parity_analysis.js` | Runs `src/analysis.js` in node for `parity.py analysis`. Not shipped. |

`bundle.js` holds the shaders, presets, constants and atlases, so the page never needs `fetch()` on a local file.

## Parity rule: a change to one is a change to the other

The saver (Windows and Mac) and the wallpaper render the same rain. A change that affects how the rain looks or what a setting does must be applied to both, or the pull request must say why the wallpaper is exempt.

| You change | Wallpaper effect |
|---|---|
| A shader in `assets/shaders/` | Picked up by `wallpaper/build.py`, which renders the templates and converts GLSL 330 to ES 3.00. Run `python wallpaper/build.py --check`, then load it in a browser. Syntax that ES 3.00 rejects is handled in `to_es300()`, not in the shader. |
| A preset in `assets/presets/` | Copied as is. Nothing else to do. |
| A glyph atlas or the film font | Copied as is. |
| `SCENE_PARAMS` or the pass structure in `gl_renderer.py` | Mirror it in `wallpaper/src/` (the JS renderer). |
| Uniform planning in `gl_renderer.py` (`_scene_plan`, `_final_plan`, `_frame_scene_uniforms`, `_init_image_static`, `_image_frame`) or the look logic in `looks.py` | Mirror it in `wallpaper/src/`. This is the code that is duplicated by hand. |
| The classic picture analysis in `image_layer.py` (`analyse` without `detect`, and the helpers it calls) or the show in `ImageLayer` | Mirror it in `src/analysis.js` or `src/pictures.js`, then run `python wallpaper/parity.py analysis` (CI runs it too). `ImageTuning` values reach the page through `bake.py`, so a tuning change needs nothing more. |
| A setting in `settings.DEFAULTS`, `RANGES` or `ENUMS` | Add, or deliberately omit, the matching property in `wallpaper/project.json` (table below). |
| A look or a setting's behaviour in `README.md` or `wiki/` | Update the wallpaper column of the table below and the Workshop description. |

Both renderers are checked against the same golden frames (`tools/checks/golden/`): run `python wallpaper/parity.py serve`, open `index.html?golden=<preset>&preset=<preset>&glyph_scale=1&run=0&message=off&easter_egg=0` in a browser for film_1999, reloaded and resurrections, then `python wallpaper/parity.py compare`. The message golden (`gpu_film_1999_message.png`) is captured with the URL in the docstring of `parity.py` (the stacked clock at a fixed `now`, after a 4 s `runup`); the clock's own box is not compared, because the saver rasterises the letters with pygame and the wallpaper with the browser's canvas font, but both must place it at the same cells. A pixel change made on purpose needs new goldens for the saver and a matching browser capture for the wallpaper.

## Settings

The panel follows the saver's settings dialog: the same pages as header rows, the same order inside each page, and the saver's labels (`dialog_model.PAGES`, `PAGE_ROWS`, `LABELS`; `bake.py` reads them, and `tests/test_wallpaper_project.py` fails if they drift). Wallpaper Engine has no real sections, so each page header is a label-only text property (`group_look` and so on). The page with no wallpaper counterpart, React to computer load, is omitted (table below).

| Panel group | Properties, in panel order |
|---|---|
| Look | `preset` (Film look), `color`, `bloom`, `scanlines`, `vignette`, `flicker`, `grain_ink`, `trail_falloff` (Trail length), `interlace`. The film looks fix the effects, so `color` to `interlace` show only for Custom. |
| Motion and layout | `direction`, `speed`, `pulse` (Stutter), `density`, `glyph_scale` (Character size), `depth` |
| Message and clock | `message` (Show in the rain), `clock_position`, `clock_layout`, `clock_font_size`, `clock_24h`, `message_text` (Your text), `message_font` (Letter font), `message_bold`, `message_italic`, `message_font_size`, `message_position`, `easter_egg` |
| Graphics | `render_scale` (wallpaper-only) |
| Pictures | `image_dir` (Picture folder), `image_order`, `image_detail`, `image_period`, `image_gap`, `image_rush` |

`clock_over_pictures` (Keep clock over pictures) sits in Message and clock, shown only for the always-on clock.

Pictures: `image_dir` is a Wallpaper Engine directory property in `fetchall` mode. Wallpaper Engine sends the page every file in the folder and its subfolders, and later additions and removals, through `userDirectoryFilesAddedOrChanged` and `userDirectoryFilesRemoved` (`src/main.js`); the page keeps the JPG, PNG, WebP and BMP files. In a plain browser `?pictures=pics/a.jpg,pics/b.png` lists pictures by URL instead. Each picture is decoded to at most 4096 px on its long side, analysed in a worker and uploaded a step per frame, while the previous one shows. The picture path of the scene shader (`u_img_on`, `u_rev_pass`) is compiled in only while there are pictures, so the rain alone keeps its short compile. Only the film looks falling straight down show pictures, as in the saver. Tried in Wallpaper Engine on Windows: its browser lets the page read the pixels of a picture loaded from the folder, so the analysis runs and pictures form over the rain. If a picture ever fails to read (a tainted canvas), it is skipped and the rain carries on plain; the console says `picture skipped:`.

Wording that differs from the saver, because the saver has no label for it: the font picker's bold, italic and size become their own rows here (Bold letters, Italic letters, Letter size). They are `LABEL_OVERRIDES` in `bake.py`. The saver's Keep clock on screen switch is the `clock_fixed` choice of Show in the rain here.

The list is `CONTROLS` and `PANEL` in `bake.py`, which generates `project.json`.

Wallpaper-only (`WALLPAPER_ONLY` in `bake.py`): `render_scale` (0.5 to 1.0). The scene and bloom render at that fraction of the canvas and the final pass stretches them, so it trades sharpness for GPU time. Glyphs keep their on-screen size.

Message and clock: `src/message.js` ports `rain_message.py` (schedule, latch, change codes, mask layout) and draws the mask with a canvas font instead of pygame. The font settings (`message_font`, `message_font_size`, `message_bold`, `message_italic`) and the finer grid for sizes under 36 pt are ported; the family is looked up by name among the installed fonts and falls back to Courier New. With the message off, the shader's message path is compiled out; turning it on costs a longer first compile (about 5 s cold, then cached by the driver).

`easter_egg` (the film lines): formed by the rain like any message, through the same shader path, so they need no overlay canvas. `src/message.js` holds the schedule (`Schedule.state(t, fit)`), the place search (`compose`) and the clock layouts, mirroring `rain_message.py`. A line takes a segment clear of the fixed clock (`message_position`, random by default) and waits `EGG_RETRY` seconds when none fits.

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
| `image_mode` | Laid over the rain only. Drawn by the rain needs the depth networks, which a web page does not run. |
| `image_subfolders` | Wallpaper Engine always includes a directory property's subfolders. |

Keep this table and `project.json` in step with `digital_rain/settings.py`.

## Performance

- The scene shader is specialised at build time (`OFF_FLAGS`) and per look at load (`sceneVariant` in `rain.js`): unused feature flags and per-look values become constants. ANGLE's cold compile went from 22 s to under 1 s.
- Looks with `step_fps` (film_1999, 24 fps) render the scene and bloom only when the step changes; the final pass (grain, flicker, scanlines) runs every frame. Slow drifts are stepped with it.
- Wallpaper Engine's own FPS setting still applies on top.

## Build

```powershell
python wallpaper/build.py            # writes dist/wallpaper/
python wallpaper/build.py --check    # temp build, fails on unconverted shaders (CI)
```

Run it from the dev venv (`requirements/requirements-dev.txt`). To test in a browser, serve the folder (`python -m http.server --directory dist/wallpaper`); opening `index.html` straight from disk can be blocked by the browser. Then try it in the Wallpaper Engine editor. Publishing to the Workshop is manual, through Wallpaper Engine's editor.

## Licences

The film font and atlases are Rezmason's (`assets/rezmason/LICENSE`), copied into the package as `fonts/LICENSE-Rezmason.txt`. Credit them in the Workshop description. The Matrix imagery carries a trademark risk that the owner decides on before publishing.
