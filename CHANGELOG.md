# Changelog

Notable changes to Digital Rain. Versions follow [semantic versioning](https://semver.org/).

## Unreleased

### Fixed

- Pictures in the Reloaded and Resurrections looks: a picture is now drawn as clearly as in the 1999 look, in both picture styles. Before, the glyphs ran together into bright haze, because the picture's brightness and glow were set for the 1999 look alone, Reloaded's small glyphs shrank to dashes, and Resurrections drew the picture in glyphs a little over half the size. Each look now sets its own picture brightness and glow, and both draw the picture in glyphs of the 1999 look's size. The 1999 look is unchanged.
- Pictures Laid over the rain in the Resurrections look were close to invisible: the picture's glyphs were read from the wrong glyph sheet. They now use the look's own glyphs.

### Changed

- Checks: `check_pictures.py` joins the GPU tier of the gate. It draws one picture in every film look and both picture styles and holds Reloaded and Resurrections to the 1999 look's tone and glyph contrast.
- Pull requests merge through a Mergify merge queue: a maintainer adds the `queue` label, and Mergify merges `main` in, runs `checks` on that head and squash-merges, one at a time. CI stays on GitHub-hosted runners, because the repository is public.

## 2.3.0 (2026-12-09)

### Added

- Wallpaper Engine: pictures Laid over the rain. Pick a Picture folder in the wallpaper's panel and its pictures form over the rain one after another, as in the saver, with Order, Picture detail, Time per picture, Rain between pictures, Transition speed-up and Keep clock over pictures. Each picture is analysed in the page by a port of the saver's analysis that gives the same result. Drawn by the rain stays saver-only. Checked in Wallpaper Engine on Windows: the folder is read and pictures form and sweep over the rain.
- Wallpaper Engine: the Workshop description and the update steps are in the wiki page, for the owner to paste into the editor.

## 2.2.0 (2026-12-09)

### Changed

- Pictures: the two styles are now called Drawn by the rain (was In the rain) and Laid over the rain (was Over the rain), and the help line under them describes the selected one, including the wait of up to 10 seconds the first time a picture is drawn by the rain. Saved settings keep working.
- macOS: the saver is 57 MB smaller (209 MB, the disk image 139 MB). The build drops the tests, docs and examples of the packages it bundles, and modules the saver never loads.
- Pictures drawn by the rain: glyph streams now run down each surface of the picture the way rain would, so a mountain's flanks, a car's bonnet or a ship's hull each get their own direction instead of one for the whole picture. Directions come from the depth map's surface slopes and the camera's tilt (GeoCalib). From straight above, rain runs off an object to its outline. Streams stay evenly spaced, splitting as they fan out. Flat ground, upright walls, plain or hazy backdrops, out-of-focus areas and places where the streams would squash keep the usual grid. So do pictures with no solid surface to follow (a galaxy, a flat graphic, a text poster on black).
- Pictures drawn by the rain: the height of the vanishing point now comes from the camera's tilt and lens, read from the picture by GeoCalib's network, instead of being guessed from the depth planes. Fans stay level (the camera's roll is ignored). When the network is unsure (pitch uncertainty above 5 degrees, as on drawings and abstract art) the old placement is kept. A very narrow lens (under 12 degrees, such as an isometric city view) has no single vanishing point, so those pictures draw no fans. Pictures with no real camera keep the old placement too: all-over repeating patterns (doodle wallpapers) and close-ups or posters that read as a camera tilted more than 10 degrees or pitched more than 20. A picture looking straight down at flat ground (a car from above) draws no fans: the depth map stops getting nearer toward the bottom. A point above or below the frame is held within a third of the picture height of it. The view is cached beside the depth map, so each picture is read once.

### Deprecated

- Pictures drawn by the rain: the older grid, with one direction for the whole picture (straight down or toward one vanishing point), is deprecated. `DIGITALRAIN_IMAGE_GRID_FLOW=0` still turns it on for now; it will be removed as a mode of its own. The flow grid keeps using it for flat ground, walls and backdrops.

### Fixed

- Pictures drawn by the rain: a lit cloudy sky no longer gets ragged black patches inside its clouds. The backdrop's soft edge reached into the clouds' textured parts; the backdrop now has a hard edge again, as before.
- Pictures drawn by the rain: a picture taken with a long lens (narrower than 18 degrees top to bottom, was 12) draws no floor or ceiling fan. A dense city seen from high up was read as one floor under every building, and the fan raked streaks of perspective across it.
- Pictures drawn by the rain: lit haze, fog and light rays in a dark picture keep their glyphs. A bright smooth area at the picture's edge was taken for a plain backdrop and drawn black, which tore a ragged hole out of the picture. In a dark picture it is now drawn like the rest, so a sky over a dark scene gets glyphs too.
- Pictures drawn by the rain: the flow grid is now laid at 1024 texels on the picture's long side instead of 256, on a depth map read from overlapping crops of the picture in the depth network's own shape, so streams stop at an object's real outline rather than a blocky one. Streams also keep their intended spacing: the grid was squeezed to about 0.8 of it. Each picture's depth is worked out again once (about 3 seconds more per picture).
- Pictures drawn by the rain: glyph streams no longer wave along every panel and bump of the picture's depth. They bend with a surface's broad shape and keep their ridges, and where a surface's direction changes every few glyphs (a distant city) the rain falls straight instead
- Pictures drawn by the rain: a lit far shore or object that the depth network puts at infinity, cut off from the open sky (under a bridge deck, round a car), is no longer drawn as empty sky. It showed as a black band across the picture. It now gets glyphs when it is lit more than the open sky (grid_sky_enclosed)
- Pictures drawn by the rain: a floor's glyph rows now reach the far end of the floor. Near the horizon they flattened into unreadable streaks, so the floor seemed to start well below where it does in the picture. Rows now flatten no further than half the glyph's own shape and then shrink only as fast as the columns. The same goes for ceilings
- Pictures drawn by the rain: where the flow grid's streams split in two (or two merge into one) there is no longer a jagged seam of tiny glyph cells. The grid's levels are now applied per pixel on the GPU instead of being blended between table entries.
- Pictures drawn by the rain: floors and ceilings no longer fan from a hard-edged wedge under the vanishing point, which put the same block in the middle of most pictures. The whole floor now recedes, and the fan fades into the flat rows where its rays get close to horizontal.
- Mac Options: the Message page no longer shows a blank block when Show in the rain is Off or Your text. The rows below the hidden clock rows move up.

## 2.1.1 (2026-12-07)

### Fixed

- Grid pictures (the rain mode) showed direction and perspective for only a few pictures, because floors and walls had to cover over half the frame. Floor and ceiling regions now fan toward the picture's vanishing point region by region, so a road, a floor or a ceiling follows its perspective. Rays flatter than about 27 degrees on screen, non-planar ceilings and thin slivers are left as they were. The shader now draws ceiling fans too.
- Grid pictures: lit things the depth model puts at infinity (cables, lamps, a far skyline) are no longer blanked as sky, and the glow is drawn low in a night sky instead of being left black.
- Classic pictures (over the rain): dark photos keep their content. Smooth dark areas were filled in as sky and drawn too dim, so a picture showed its outline and little else. Sky is now judged against local brightness, with a per-picture tone lift.
- Classic pictures: water detection is off by default (`surface_water` 0.0, was 0.8), so dark roads, cars and far water keep their glyphs instead of showing as a black band.
- Classic pictures: a bright or foggy sky keeps only a faint glyph floor, so it no longer washes over the skyline, while a light beam or glow that stands out from its surroundings keeps its glyphs.
- Pictures: a horizon within 8% of the top or bottom edge counts as no horizon, so smooth or dark pictures keep flat glyph sizes instead of oversized ones.
- Two tests that only failed on macOS now pass there.

## 2.1.0 (2026-12-06)

### Added

- A log file on Windows: `%APPDATA%\DigitalRain\logs\saver.log`. The saver had no console, so a failure left no trace. Past 500 KB the file is renamed to `saver.log.1` (one older copy is kept) and a new one starts. Messages that went to standard error now also go to the file.
- The release workflow has a shared `checks` job (tag against `version_info.txt` and `pyproject.toml`, lint, tests, fast checks) that gates both builds, so a failing check stops the Windows installer and the Mac disk image alike.
- Dependabot checks the pip requirements and the pinned GitHub Actions weekly.
- Pillow is a run-time requirement (`requirements/requirements.txt` and `requirements/requirements-mac.txt`), so the built saver, not only a source checkout, can decode large JPEGs at reduced size.
- Keep clock over pictures (Message and clock page, on by default): the always-up clock stays readable while a picture is up, instead of being drawn over by it. The picture goes on behind and around the letters, which are not dimmed by it.

### Changed

- The Wallpaper Engine properties panel is grouped like the saver's settings, with the saver's page names, labels and order.
- Pictures decode once instead of twice, and the depth model's session is built once and kept, instead of being rebuilt for every picture. The lookups for a picture's surfaces are cached, and the cached depth maps are stored uncompressed.
- The Mac saver keeps the compiled Core ML depth model in the cache folder, so a launch after the first skips the compile.
- The message font, the message masks and the clock text are cached instead of being rebuilt every frame.
- The renderer sets the FSR constants once, skips the bloom passes when a look has no bloom, and the scene shader fetches the grid reveal once per pixel.
- The frame limiter sleeps through the whole gap, without spinning, when vsync paces the buffer swap (GPU renderer, one monitor, frame cap at the display's refresh rate).
- Timed developer runs wait for the GPU, so the `render_median_ms` they report is the whole frame.
- CI runs on pull requests and on pushes to `main` only, and a newer push cancels the run still going.
- Settings pages reordered: fall direction and stutter moved to Motion and layout, the font moved to Look, and the Graphics and Pictures pages follow a tidier order.
- The GPU renderer loads the picture code only when the look can show pictures, which trims about 40 ms from the start of runs without them.
- The rain speed-up while a picture arrives and leaves (`image_rush`) now also works over the rain (classic picture mode). It only worked in the rain mode before, so the setting did nothing in the classic mode.
- The wallpaper's glyph size follows the display scaling, as the saver's does, instead of growing with the screen height. On a 3440 x 1440 screen the glyphs were a third larger than the saver's.

### Fixed

- The settings preview redraws at the right size after the dialog is resized or moved to another monitor. The preview child leaves once its strip has settled at a different size (two checks 0.4 s apart agree, so a drag in progress does not restart it), and the settings window starts a new one.
- Pressing Enter in the settings window presses the focused button or control instead of OK.
- A number too big for a float in the settings file (or in a per-monitor override) no longer crashes loading. The value is ignored and the default stays.
- A failure while the saver runs is logged with its traceback and ends the saver cleanly, instead of leaving an error or a stuck window.
- With no monitor the saver logs it and exits. With more than eight, it draws the first eight and logs that.
- A custom font that cannot be loaded is logged, and the failure is no longer remembered as if the font had loaded. When a bundled font file is missing, the saver falls back to a font list for the platform. A bundled preset that cannot be read is logged with its name.
- The textures of pictures that were still uploading are freed when the saver closes.
- The Mac saver releases its views and notification observers when macOS drops them, and logs a GL failure and an HDR mismatch instead of failing silently.
- Several views or monitors writing the same cached depth map at once no longer share a temporary file, and on the Mac Core ML loads the model under a lock.
- The full-screen saver window is sized to the whole screen while it is still hidden, so the bottom strip of the screen, where the taskbar sits, is drawn from the first frame.

## 2.0.0

### Added

- `NOTICE.md`: additional terms under GPL-3.0 section 7. Redistributed versions keep the credit, are marked as modified under a different name, and do not use the authors' names to promote them.
- Film grain (Look page, Custom look, 0 to 0.2, default 0): fine grain on the rain, in the saver (GPU and software drawing) and the wallpaper. The film looks keep their own grain.
- Clock size (Message and clock page, 8 to 144 pt, default 36): the clock now has its own size, apart from text messages and the film lines. The letter font's size sets only those two. Saver and wallpaper.
- Clock layout (Stack, Time first, Two lines, One line): the clock now shows the day and date as well as the time.
- Message position (default Random): where a text message or a film line forms. Random picks a different segment each time.
- A Wallpaper Engine wallpaper in `wallpaper/`: the same rain, looks, clock and messages as a web page, built by `python wallpaper/build.py` and attached to releases as `DigitalRain-Wallpaper.zip`. It has no pictures, HDR, upscaling or load response.

### Changed

- The film lines ("Wake up, Neo...") are now formed by the rain, in the message font, instead of typed in a box over it. They can appear beside the always-up clock and never overlap shown text. The wallpaper does the same.
- Own product names no longer say "Matrix". The files (`DigitalRain.scr`, `DigitalRain.zip`, `DigitalRain-mac.zip`, `DigitalRain.saver`), the install folder, the settings folder (`%APPDATA%\DigitalRain`), the Mac bundle ID (`net.phabzlabz.digitalrain`) and the environment variables (`MATRIX_*` is now `DIGITALRAIN_*`) were renamed. There is no migration: uninstall the old version, reinstall, and enter your settings again.

### Fixed

- The Wallpaper Engine wallpaper no longer shows a status text in the top left corner. It appears only when the page is opened with `?debug`. Errors still show.
- The macOS release build no longer fails its bundle check on a module that was removed with the film-lines change.

## 1.1.0

### Added

- Transition speed-up (Pictures page, 1x to 4x, default 2x): how much faster the rain falls while a picture arrives and while it leaves. 1x keeps the normal speed.

### Changed

- Picture detail now works in the rain picture mode. Higher settings draw every part of the picture with smaller characters, so edges, wheels and windows read more clearly. The default is unchanged.
- Pictures in the rain mode arrive and leave much faster. The rain speeds up and carries more lanes during each transition, and the big characters split into the small picture characters in one step.
- A leaving picture now stays visible under the falling strings until they have passed, instead of being wiped out behind each head.
- The next picture waits until the last one has fully arrived or cleared, so two pictures never overlap.

## 1.0.1

### Fixed

- No grey screen when the saver starts or closes. On Windows the window now appears with its first frame and hides before it closes; on macOS the view stays black until the rain draws.

## 1.0.0

First public release.

### Windows

- `DigitalRain-Setup.exe`: a per-user installer that needs no administrator rights, upgrades in place, uninstalls from Settings > Apps and keeps your settings. It warms the saver up and offers to set it as the screensaver.
- A GPU renderer, with a software renderer as the fallback, and frames paced at each display's refresh rate.
- Per-monitor settings, and a settings window with a live preview. The screensaver picker's preview shows the rain live too.
- HDR output (`hdr`, `hdr_peak`) and optional AMD FSR 1.0 upscaling (`upscaling`, `sharpness`).
- `--warm-up`: a short hidden run after an install so the first real start is quick.

### macOS

- `DigitalRain.dmg`, holding `Digital Rain.saver`. It uses the same renderer as Windows and has every feature listed under Both.
- A native options sheet, opened from Options in System Settings, with the same six pages as the Windows settings window.

### Both

- Film look presets: `film_1999`, `reloaded` and `resurrections`, measured against film stills, with trail directions and the 1999 pulse.
- Live load mode: CPU or GPU load drives the rain's speed and density.
- A clock or text message formed by the rain, with a fixed clock in nine screen positions.
- A Letter font option for the rain message, the clock and the typed film messages.
- Pictures from a folder, shown over the rain or in it. Over the rain, a picture forms from its own characters. In the rain, the falling characters brighten to draw it, with depth.

### Releases

- Each release carries `DigitalRain-Setup.exe`, `DigitalRain.dmg`, `DigitalRain-Wallpaper.zip` and `SHA256SUMS.txt`, with build provenance attestations.
- The saver shows as "Digital Rain"; its files and settings folder keep the name `DigitalRain`.
