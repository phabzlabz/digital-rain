# Wallpaper Engine wallpaper

Digital Rain also exists as a Wallpaper Engine wallpaper. It is a web page (WebGL2) that draws the same rain as the saver, with the same film looks, shaders and glyph atlases. It lives in the `wallpaper/` folder of this repository so those assets stay single-source. The saver is the product that is released and supported on its own; the wallpaper is a second front end for it.

## What it does

- All three film looks and Custom, with the saver's presets, colours, bloom, scanlines, interlace, vignette, flicker, speed, density, glyph size, trail falloff and depth.
- The clock, your own text and the film lines, formed by the rain exactly as in the saver, with the same Clock layout, Message position and Letter font settings.
- Pictures Laid over the rain: pick a Picture folder in the panel and its pictures are formed over the rain one after another, with the saver's Order, Picture detail, Time per picture, Rain between pictures and Transition speed-up, and the same sweep from one picture to the next. Each picture is analysed in the page by a port of the saver's analysis, which gives the same result as the saver's (`wallpaper/parity.py analysis`). As in the saver, pictures show with the film looks falling straight down.
- Render scale (0.5 to 1.0), which only the wallpaper has. The scene and bloom render at that fraction of the canvas and the final pass stretches them, so it trades sharpness for GPU time. Glyphs keep their on-screen size.

It is a single instance per monitor. Wallpaper Engine gives each monitor its own profile, so the saver's per-monitor looks have no counterpart.

## How pictures work

The Picture folder is a Wallpaper Engine directory property (`image_dir`, `fetchall` mode). Wallpaper Engine sends the page every file in the folder, subfolders included, and tells it when files are added, changed or removed, so the show follows the folder while it runs. The page keeps the JPG, PNG, WebP and BMP files, puts them in the saver's Order (sequence or shuffle) and shows each for Time per picture.

For each picture the page decodes it (to at most 4096 px on the long side), analyses it in a background worker, and uploads the result to the GPU a step per frame, while the previous picture is still showing. The analysis is a port of the saver's Laid over the rain analysis, with the saver's image scaling ported bit for bit, so the page and the saver read a picture the same way (`python wallpaper/parity.py analysis` checks it). The picture then forms out of the rain and the next one sweeps over it, as in the saver. An empty folder, or Custom, gives plain rain. A picture that cannot be read is skipped.

Only this one style is in the wallpaper. Drawn by the rain needs the depth networks, which run in the saver's Python. The wallpaper's rain shader only includes the picture code while there are pictures, so the rain alone starts as fast as before; with pictures it compiles once more, and the driver caches it.

Checked in Wallpaper Engine on Windows with a folder of pictures: they form over the rain and sweep one after another.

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
3. For pictures, set Picture folder to a folder of your own images. Pictures show with the three film looks, not Custom.
4. Adjust the properties in the panel. They are grouped like the saver's settings window: Look, Motion and layout, Message and clock, Graphics (the wallpaper-only Render scale), then Pictures, with the saver's labels and order. React to computer load has no wallpaper counterpart and is left out. Properties that do not apply are hidden, for example the film-fixed effects until the look is Custom.

## Publishing to the Workshop

Publishing is manual, through the Wallpaper Engine editor's Share Wallpaper. Credit Rezmason for the film font and atlases in the description (the licence file is already bundled as `fonts/LICENSE-Rezmason.txt`), set the tags and visibility, and keep the same project folder for later updates so the editor reuses the Workshop item. The Matrix imagery carries a trademark risk ([[Licensing-and-credits]]) that the owner decides on before a public Workshop or release upload.

### Updating a published item (2.3.0, pictures)

1. Unzip the new `DigitalRain-Wallpaper.zip` over the project folder you first published from, so the editor still finds the Workshop item. Do not make a new folder.
2. Open the project in the Wallpaper Engine editor, check `preview.png`, and check the properties panel shows the Pictures page.
3. Open Share Wallpaper, choose Update (not Publish new), paste the description below, and add a change note such as: "New: pick a picture folder and your pictures form over the rain, one after another."
4. Confirm the item's visibility is unchanged.

### Workshop description

> Digital Rain is a Matrix-style falling green code wallpaper with the glyph rain from the Matrix films, drawn on the GPU. Now with your own pictures: choose a folder and your images form out of the falling code, one after another. It is the Wallpaper Engine edition of the free Digital Rain screensaver for Windows and macOS, and it shares the saver's looks, shaders and glyph atlases.
>
> NEW in 2.3.0: Pictures. Pick a Picture folder and your own photos, art or wallpapers (JPG, PNG, WebP, BMP) appear as if made of green code, then the next one sweeps over the last. Choose the order (sequence or shuffle), the picture detail, how long each picture stays, how much rain falls between pictures, and the transition speed-up. Add or remove pictures while it runs and it follows the folder. Keep the clock on screen over your pictures if you like. Pictures show with the three film looks.
>
> Looks: pick The Matrix (1999), Reloaded (2003), Resurrections (2021) or Custom. Each film look is measured against the films. Custom opens the colour, bloom, scanlines, interlace, vignette, flicker, film grain, speed, density, glyph size, trail falloff and depth settings.
>
> Messages: the clock, your own text and lines from the film form out of the falling code itself. Choose the clock layout (stacked, time first, two lines or one line), its size, and where messages appear on screen.
>
> Performance: render scale (0.5 to 1.0) trades sharpness for GPU time. Each monitor uses its own Wallpaper Engine profile.
>
> Left out: pictures drawn by the rain's depth networks, HDR, upscaling and load response. A web wallpaper cannot do them. The screensaver has them.
>
> Credits: glyphs and font atlases by Rezmason, with the licence in the package at fonts/LICENSE-Rezmason.txt. Based on madkoding's matrix-screensaver. Free software under GPL-3.0, with source, screensaver downloads and release notes at https://github.com/phabzlabz/digital-rain
>
> Digital Rain is an unofficial fan project and is not affiliated with Warner Bros. The Matrix is a trademark of Warner Bros. Entertainment Inc.
>
> Also known as: digital rain, matrix rain, matrix code, falling code, green code, code rain, matrix wallpaper, matrix screensaver, hacker wallpaper, cyberpunk, sci-fi, terminal, photo wallpaper, picture slideshow, custom image wallpaper.

## The release asset

The release workflow builds the wallpaper on the Windows runner and attaches `DigitalRain-Wallpaper.zip` to the release, listed in `SHA256SUMS.txt` and covered by the build provenance attestation. See [[Build-and-release]]. The upload to the Workshop is not part of it.
