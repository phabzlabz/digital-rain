# Wallpaper Engine wallpaper

Digital Rain also exists as a Wallpaper Engine wallpaper. It is a web page (WebGL2) that draws the same rain as the saver, with the same film looks, shaders and glyph atlases. It lives in the `wallpaper/` folder of this repository so those assets stay single-source. The saver is the product that is released and supported on its own; the wallpaper is a second front end for it.

## What it does

- All three film looks and Custom, with the saver's presets, colours, bloom, scanlines, interlace, vignette, flicker, speed, density, glyph size, trail falloff and depth.
- The clock, your own text and the film lines, formed by the rain exactly as in the saver, with the same Clock layout, Message position and Letter font settings.
- Pictures Laid over the rain: pick a Picture folder in the panel and its pictures are formed over the rain one after another, with the saver's Order, Picture detail, Time per picture, Rain between pictures and Transition speed-up, and the same sweep from one picture to the next. Each picture is analysed in the page by a port of the saver's analysis, which gives the same result as the saver's (`wallpaper/parity.py analysis`). As in the saver, pictures show with the film looks falling straight down.
- Render scale (0.5 to 1.0), which only the wallpaper has. The scene and bloom render at that fraction of the canvas and the final pass stretches them, so it trades sharpness for GPU time. Glyphs keep their on-screen size.

It is a single instance per monitor. Wallpaper Engine gives each monitor its own profile, so the saver's per-monitor looks have no counterpart.

## What it leaves out

| Saver feature | Why the wallpaper does not have it |
|---|---|
| Pictures drawn by the rain | That style needs the depth networks, which run in the saver's Python and not in a web page. Laid over the rain is supported. A later step could analyse pictures ahead of time; nothing is planned yet. |
| Include subfolders | Wallpaper Engine always reads the folder's subfolders too. |
| HDR | Chromium's WebGL has no HDR output. |
| Upscaling (FSR), sharpness | Wallpaper Engine sets the render quality. |
| Frame cap | Wallpaper Engine's FPS setting does this. |
| React to computer load | A web page cannot read CPU or GPU load. |
| Custom font file | A web page cannot read an arbitrary file from disk. The film font is bundled, and the Letter font setting names an installed family instead. |
| Software renderer | A web page is always WebGL. |

The full table, with each setting key, is in `wallpaper/README.md`.

## How it is built

`python wallpaper/build.py` assembles `dist/wallpaper/`. It converts the saver's GLSL 330 shaders to ES 3.00, bakes the glyph atlases with the saver's own glyph code, writes the constants the page shares with the saver into `bundle.js`, and generates `project.json` (the Wallpaper Engine properties) from `settings.DEFAULTS`, `RANGES` and `ENUMS`. `bundle.js` holds everything the page needs, so it never calls `fetch()` on a local file.

| File | What it is |
|---|---|
| `wallpaper/build.py`, `wallpaper/bake.py` | The build, the atlas baking and the `project.json` generator. |
| `wallpaper/index.html`, `wallpaper/src/main.js` | The page: Wallpaper Engine properties, canvas size and the frame loop. |
| `wallpaper/src/rain.js` | Hand port of the pass structure and uniform planning in `gl_renderer.py`. |
| `wallpaper/src/looks.js` | Hand port of `looks.resolve` and the time helpers. |
| `wallpaper/src/message.js` | Hand port of `rain_message.py`: the schedule, the place search, the clock layouts and the mask, drawn with a canvas font instead of pygame. |

The shaders and presets are not ported. They are the saver's files, converted at build time. The JavaScript is the half that is hand-kept.

## Keeping it in step with the saver

A change that affects how the rain looks or what a setting does is applied to both, or the pull request says why the wallpaper is exempt. `CONTRIBUTING.md` states the rule, and `wallpaper/README.md` lists what each kind of change needs. The saver's CI gate runs `python wallpaper/build.py --check`, which builds into a temporary folder and fails on a shader the converter cannot handle.

Pixel parity is checked by hand, because it needs a GPU and a browser. `python wallpaper/parity.py serve` serves the build, and a browser capture of each golden is compared with the saver's golden frames in `tools/checks/golden/` using the saver's own comparison. The three film looks match to within 2 units a channel. The message golden (the stacked clock at a fixed time) matches outside the clock's own box. Inside it the letters come from two font rasterisers, pygame in the saver and the browser's canvas in the wallpaper, so their pixels differ, but both place the box at the same cells. [[Checks-and-tests]] lists the goldens.

## Installing it

The wallpaper is not installed by `DigitalRain-Setup.exe`, because Wallpaper Engine may not be on the machine and its projects folder varies by Steam library.

1. Get `DigitalRain-Wallpaper.zip` from a [release](https://github.com/phabzlabz/digital-rain/releases/latest), or build it with `python wallpaper/build.py`.
2. Unzip it (or copy `dist/wallpaper`) into Wallpaper Engine's projects folder, normally `steamapps\common\wallpaper_engine\projects\myprojects\DigitalRain`, then pick it in Wallpaper Engine. Or open the folder from the Wallpaper Engine editor.
3. Adjust the properties in the panel. They are grouped like the saver's settings window: Look, Motion and layout, Message and clock, Graphics (the wallpaper-only Render scale), then Pictures, with the saver's labels and order. React to computer load has no wallpaper counterpart and is left out. Properties that do not apply are hidden, for example the film-fixed effects until the look is Custom.

## Publishing to the Workshop

Publishing is manual, through the Wallpaper Engine editor's Share Wallpaper. Credit Rezmason for the film font and atlases in the description (the licence file is already bundled as `fonts/LICENSE-Rezmason.txt`), set the tags and visibility, and keep the same project folder for later updates so the editor reuses the Workshop item. The Matrix imagery carries a trademark risk ([[Licensing-and-credits]]) that the owner decides on before a public Workshop or release upload.

## The release asset

The release workflow builds the wallpaper on the Windows runner and attaches `DigitalRain-Wallpaper.zip` to the release, listed in `SHA256SUMS.txt` and covered by the build provenance attestation. See [[Build-and-release]]. The upload to the Workshop is not part of it.
