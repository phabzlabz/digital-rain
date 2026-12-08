# Rain direction on objects: research (8 Dec 2026)

Research and tuning log for the flow grid (`digital_rain/flow_field.py`), the In the rain grid
by default (`DIGITALRAIN_IMAGE_GRID_FLOW=0` turns it off). The contact sheets and scripts it names
lived in the local, untracked `build/rain-direction/` and are not part of the repo.

## Why "in the rain" looks wrong on non-box pictures

Grid mode knows five labels per pixel (front, left wall, right wall, floor, ceiling) and one
vanishing point for the whole picture (`surfaces.detect`, `fan_regions`; `img_persp` in
`scene.frag`). Walls and floors fan toward that point; everything else is "front" and gets
upright screen columns. A mountain, a car, a face or a ship is not a box: its surfaces face many
ways, so it either goes flat (front) or gets forced into a wall/floor label that fans toward a
point it has nothing to do with. GeoCalib fixed where the point is; it cannot fix the fact that
there is only one.

## What would fix it

Give every pixel its own direction, from its own surface orientation, and lay the glyph streams
along that direction field.

1. Surface normals per pixel.
2. A direction per pixel from the normal:
   - steep surfaces (cliff, car door, wall): the fall line, gravity projected onto the surface,
     which is where real rain runs. Gravity comes from GeoCalib, which we already run.
   - near-flat surfaces (floor, bonnet seen level, snowfield): no fall line; keep today's rays to
     the vanishing point, blended in by steepness.
   - camera not trustworthy (top-down, steep, no real camera): run "off" the surface, the screen
     direction of the normal's tilt (roof outward to the silhouette).
3. A parametrisation of that field: per pixel (u, v), v along the stream, u the stream index,
   cut at depth and normal breaks (ridges, the car's edge). Glyph cells then follow each facet
   and the streams break at ridges, like a texture wrapped on a mesh.

## Prototype (depth we already ship)

`build/rain-direction/fall.py` derives normals from the cached Depth Anything V2 map (256 px),
unprojects with GeoCalib's lens and takes the fall line. Sheets in `build/rain-direction/`
(streaks over the picture, normal map on the right; yellow steep, green sloped, blue flat).

- Mountain: the peak's flanks splay down each side, the left cliff runs straight down. The
  snowfield (flat) is noisy, as expected: that is where the vanishing-point rays take over.
- Top-down car: the normal map is clean (roof, bonnet, screens, sides all distinct), but
  GeoCalib reads a level camera, so the fall line is just "down the screen". The normal-tilt
  fallback would make rain run off the roof to the sides. Shows normals are usable even when the
  camera is not.
- Sky needs masking (sky_mask already exists).

So the shipped depth map is probably good enough to start; no new network needed for a first cut.

## Normal networks, if depth-derived normals are too soft

| Model | Size | Licence | Notes |
|---|---|---|---|
| Depth Anything V2 Small (shipped) | already in | Apache-2.0 | normals from depth: free, soft at edges, unknown depth shift bends them |
| MoGe-2 ViT-S normal | 35M params | code MIT; ViT-S weights licence not stated upstream | outputs normals directly; official ONNX; third-party Core ML conversion exists |
| Metric3D v2 ViT-S | small | BSD-2-Clause | depth and normals, official ONNX |
| DSINE | larger | custom Imperial College licence | best-known normal model, licence rules it out |

## Rendering approach

The shader already has a branch that reads per-picture (row, column, cell size) tables: the
depth field (`u_imgf0/1`, `img_glyphs`), and it draws warped cells from `g` via `floor`/`dFdx`.
The new field fits the same slot: a per-picture texture of (u, v, cell size, flags) built in
numpy and cached next to the depth map. Building it:

- direction field from normals and gravity (above), smoothed;
- stream function by a least-squares Poisson solve on the 256 px grid (u perpendicular to the
  field), with cuts at depth/normal discontinuities; v by integrating along the field;
- cell size from depth, as the depth field does now.

Known techniques this borrows from (non-photorealistic rendering): evenly spaced streamlines
(Jobard and Lefer 1997), hatching along surface directions (Hertzmann and Zorin 2000), stripe
patterns on surfaces (Knoppel et al. 2015), edge tangent flow (Kang et al. 2007).

Cost: offline per picture, cached, likely well under a second in numpy at 256 px. Shader cost
about the same as the depth field branch.

## Risks

- Streams converge and diverge along curved fields: spacing varies. Stripe-style
  parametrisation evens it out; plain streamlines do not.
- Noise on flat or textureless areas: blend to vanishing-point rays or upright columns by
  steepness and normal confidence.
- Wrong camera (top-down): handled by the normal-tilt fallback, gated on the existing top-down
  check and the GeoCalib gates.
- Patterns and posters (no real camera): keep today's behaviour.

## Suggested order

1. Direction-field sheets for all 204 pictures from the shipped depth (no shader work). Owner
   eyeballs whether the directions are right.
2. Parametrisation and a shader branch behind a setting; renders of about ten pictures
   (mountain, cars, faces, street, ship) against today.
3. Only if 1 shows soft or wrong normals: trial MoGe-2 ViT-S normal or Metric3D v2-S.

## Ten random pictures (8 Dec), fall line from shipped depth

Sheets `build/rain-direction/random-1.png` and `random-2.png` (picks 3, 8, 52, 71, 109, 118,
123, 125, 146, 147, seed 10). Sky masking works.

Right: upright figures run straight down; rounded tops (helmet, peaks, rocks under the moon,
icebergs, car body) splay down each side, which is the multi-direction look wanted. Normal maps
are clean enough to tell objects and facets apart on nearly every picture.

Wrong, by cause:
- Flat ground and water (icebergs, road): fall line undefined, streaks point anywhere. Needs the
  vanishing-point rays there, as planned.
- Zigzag on busy surfaces (city blocks, figures' lower halves): the field changes faster than a
  stream can follow. Needs smoothing over a larger area, edge-aware so ridges still break.
- Steep or top-down camera (city blocks): gravity wrong, so directions wrong. Needs the
  normal-tilt fallback, gated like the vanishing point.
- No real camera (text poster): invented structure. Keep today's behaviour (pattern gate).
- Blurred backdrops (behind the helmet): get streaks they should not. Use the existing subject
  and open-background masks.

## Round 2: the five fixes on the same ten (8 Dec)

Sheets `build/rain-direction/fixed-1.png`, `fixed-2.png` (same ten), `fixed-3.png` (city and
cape again, plus the top-down cars 179 and 19). Script `fall2.py`.

- Flat to vanishing-point rays: works. Iceberg water and the road now converge cleanly on the
  horizon; objects on them keep their own directions.
- Edge-aware smoothing: works. Peaks (rocks under the moon), helmet and icebergs read as clean
  facets; streams still break at silhouettes.
- Run-off for top-down: works. Both top-down cars: roof flat, streams run off over the sides,
  bonnet and boot forward.
- Run-off for narrow lens (isometric city, cape): wrong, radial starbursts. Narrow lens keeps
  the fall line; run-off only for steep and top-down.
- Backdrops: partly. Plain studio backdrops and some blur go; light beams in a night sky and
  the far half of busy scenes still get streaks.
- Text poster (109): not caught. GeoCalib calls it "unsure" with high structure, so the pattern
  gate never fires; needs its own check.
- Still busy: dense scenes (neon group, city, cape) have many small facets; at stream scale they
  may read as noise. Only a render will tell.

## Round 3: real renders (8 Dec), prototype branch rain-flow-prototype

Worktree `.claude/worktrees/rain-flow`, uncommitted. `digital_rain/flow_field.py` builds the
direction field and a stream grid (V along, U across, least squares, cut at depth breaks); the
field texture carries it (FieldInfo mode 3), and scene.frag's grid perspective pass draws cells
and rain lanes on it (img_flow). Switch: DIGITALRAIN_IMAGE_GRID_FLOW=1. About 0.2 s per picture.

Sheets in `build/rain-direction/`: `flow-render-1/2.png` (today left, flow right, 12 pictures),
`flow-gate-1/2.png` (today, flow, flow with squashed cells handed back to today's grid).

- Clear wins: rocks under the moon (each rock wrapped, streams down every flank), neon figures,
  the cape, the mountain, the Death Star (wraps the sphere). This is the look asked for.
- Smearing: where streams fan out over a dome or swirl (car roof, helmet, X-wings, city block)
  the grid squashes cells into slivers and glyphs smear into a liquid marbling. Plain least
  squares cannot space streams evenly when the field diverges.
- Backdrops: the plain studio backdrop round the car and a nebula sky get flow streams; the open
  mask needs widening for flow.
- The gate (hand squashed cells back to today's grid) removes the smear but leaves a patchwork,
  and those patches come out much brighter than today. Not the answer as built.

Next options, best first:
1. Even stream spacing: a stripe-pattern style grid (streams added or dropped where the field
   fans out) instead of one global U. Most work; the real fix.
2. Locally rotated grid: square cells turned to the local direction, no global U; seams where the
   direction turns, but glyphs never smear.
3. Keep the global grid but smooth the field harder on curved objects (fewer, broader facets).

## Round 4: fallback brightness fixed (8 Dec)

The bright patchwork was a shader bug: on flow pictures the flat passes skipped the depth-class
check, so all three drew every handed-back cell. Fixed in scene.frag; mean render brightness
0.100 against today's 0.100 (was 0.156). Sheets `flow-gate-fixed-1/2.png` (today, flow, flow with
fallback). Right column now: the rocks and mountain keep their flow; the car, X-wings, helmet and
most of the cape fall back to today, with no smear and only faint seams.

## Round 5: even stream spacing (8 Dec)

flow_field.level: where the grid's columns or rows come out too narrow or too wide, they are
rescaled by powers of two (every second stream dropped, or each split in two), levels smoothed so
no band is a speck. V is now solved across the streams U actually got, so rows meet them square.
Share of the non-sky picture the flow grid keeps (the rest falls back to today's grid): 64 to 84%
on the test pictures, up from 24 to 43% with the gate alone (skew was the main loss).

Sheets `flow-even-1/2.png` (today, flow with fallback, even spacing). Brightness unchanged (mean
0.100). The car roof, helmet dome, city tower, cape and X-wing planet now keep curved streams with
no marbling. Left: faint seams where streams split; rings on the car's right side at level edges;
plain backdrops and some skies (car backdrop, 146 sky) still get streams.

## Round 6: flat ground and backdrops back to today (8 Dec)

The flow grid now also hands back near-flat surfaces (steepness under 0.4: ground, water, a roof
seen level) and plain far backdrops (disparity under 0.35, little texture); the shader draws
those exactly as today, floor fans included. Stream levels smoothed wider (LEVEL_BLUR 4) for
fewer split seams. Sheets `flow-hand-1/2.png` (today, even spacing, this round). Iceberg water and
the road are back to today's fans, the car's backdrop to today's columns; objects keep their
flow. The sky round the lightsaber (146) still gets streams. Brightness unchanged (mean 0.100).

## Round 7: the lightsaber picture's sky (8 Dec)

The streaky areas were not sky the depth network missed: a dark out-of-focus rock in front of the
lens (read as near, 0.52) and a lit hazy sky with snow (far, texture just over the backdrop
limit). Depth relief and darkness do not separate them from wanted objects (the dark rocks under
the moon have less relief than that sky). Added: very far with light texture (disparity under
0.12, texture under 0.02) and badly out of focus (flow_field.sharpness, fine over coarse detail,
under 0.09) go back to today's grid. On the test pictures: haze 33% to 4%, blurred top-left rock
98% to 32%; cost, figures 66% to 58% and cape 44% to 33% coverage. The blurred rock at the bottom
left (sharpness 0.13, like the helmet's 0.14) is not caught. Sheet `sky146-fixed.png` (before,
after).

## Round 8: all 204 pictures (8 Dec)

`build/rain-direction/sweep-204/sweep-01..17.png` (each row: original, today, flow) and
`changes.txt` (mean pixel change per picture, sorted). No render failures; mean brightness 0.105
both ways. Median change 7.0 (0-255), 8 pictures under 1 (flow hands everything back).

From a look at sheets 1, 6, 12 and 16 (48 pictures):
- Wins: bodywork of cars (purple car 186, Porsche 185, Mini 181), ship hulls (Star Destroyer 006,
  Millennium Falcon 132), the mountain 183, waterfall cliff 007, figures (Boba Fett 136, Vader
  ink 140).
- Unchanged: night city skylines, bridges, crowds; flat or small structure goes back to today.
- Invented flow on pictures with no solid surface: the galaxy 002, the planet surface 000, the
  aerial beach 190. The pattern gate does not catch them (real structure, no real camera).
- Busy walls: the neon street's left wall 068, the TIE hangar's right wall 135 get wavy streams
  where today's columns are calmer.

## Round 9: no flow on pictures with no solid surface (8 Dec)

flow_field.tables returns None (today's grid, whole picture) when GeoCalib reads the camera as
rolled over 20 degrees and under 8% of the picture stands out as subject (surfaces.subject_mask).
The three no-surface pictures had 0 to 6% subject and roll 29 to 34; the wins had 13% and up,
except the mountain and waterfall (1 to 2%), whose cameras read level. Across the 204 it catches
six pictures, all with invented flow: planet 000, galaxy 002, top-down desk 011, solar-system
graphic 030, aerial dunes 173, aerial beach 190. Each now renders identically to today (mean
change 0.00). Sheet `nosurface-fixed.png` (today, flow before, flow now). No other picture changes.

## Round 10: busy walls

- 068's sideways wall streams were not ripply normals (neighbouring normals agree, median 0.99). GeoCalib read pitch −20.13°, just past the detector's 20° trust limit, so the whole picture ran in run-off mode and walls streamed along their normal tilt. 32 of 204 pictures sat in that band (pitch 20 to 43°, roll under 10°, not top-down).
- Fix kept: `camera_trusted` keeps gravity up to FLOW_PITCH 45° when GeoCalib's structure is at least 0.6 (VIEW_PITCH stays strict for the detector's floor). 068 now streams down its walls; 105, 115, 118, 167 and 039 are calmer. 153's background stays busy (it was before too).
- Tried and dropped: normals from the detector's fitted planes (planarise), also gated on normal coherence. Walls are already coherent, so it changed little and it flattened 006's hull.
- Tried and dropped: hand back texels whose fall line is within 8 to 16° of today's column. It flattened 125's mountain and 006's hull, the headline cases, and still missed 135's wall, whose wobble exceeds 16°.
- Still open: 135's right wall streams run vertical (fall line, about 4° median) but wobble and pack tighter than today's columns.

## Round 11: 135's wall

- The busy look was the wall's lower half: streams bowed into S-curves and squashed where they converged. The wall is close to one plane (single-plane rms 0.012 over a 0.19 range), but the depth's broad bends rock the fall line by about 7°. A perfect plane gives 1°.
- Didn't help enough: snapping near-vertical faces to gravity (the wall reads as leaning 30°); a wider normal blur (worse on 135); blending plane depths (adds slope where the weight changes). Blending the detector's plane normals and smoothing flat patches cut it to about 5°, still bowed.
- Kept: a flatness measure. Over 8 texels, how much the slope varies against the slope itself. Walls score about 0.3; mountains and hulls 1.2 to 1.9. A face that measures flat and whose fall line is within 14 to 24° of upright keeps today's columns. On flat faces, normals come from the fitted plane, and the squash limit is down from 1.8 to 1.5.
- Result: 135's right wall and 068's walls draw today's columns. 125's mountain (92% flow), 006's hull (87%) and the car slopes in 181 and 186 keep their flow. 183 loses some lower-left slope.

## Round 12: seams where streams split (8 Dec)

The seams came from the tables, not the levels. flow_field.tables stored V and U already scaled
by their power-of-two levels, so at a level's edge the stored value jumped (say 40 to 20), and
the field texture's linear filter blended across that jump: a strip a texel wide (about 6 px on
a 1440 px screen) where the cell index ran through every value in between, drawn as a thick,
jagged line of tiny cells. Now the tables keep V and U before their levels and carry the two
levels in the A channel (LEVEL_CODE); the shader reads the levels unfiltered (texelFetch) and
scales per pixel. Across a level's edge every second stream simply ends. Smeared pixels (two
neighbours in a row each more than a quarter cell apart) on the eight check pictures: down 55%
to 91% (the car 210k to 56k, 068 63k to 6k); what is left is real steep change inside a level.

146's blurred foreground rock (round 7's leftover) stays parked: none of six picture-only cues
separate it from in-focus soft surfaces. Speck-cleaned sharpness, fine detail relative to the
picture, edge re-blur defocus (the 4K wallpapers are upscaled, so every edge reads soft),
nearer-than-focus depth (snow and stars read as the sharpest thing: 105 of 204 pictures hit),
no crisp detail anywhere (173 of 204) and BLUR_SHARPNESS raised to 0.12 to 0.2 (1% to 46% of
the rock, 25 to 113 pictures) all fail. A learned defocus network would be the next step.

## Round 13: the text poster (109) (8 Dec)

109 (a disc of text on black) drew arcs round an invented dome. It passed both gates: structure
0.31 is over PATTERN_STRUCTURE, and the no-subject gate (2% subject, 77% open) only fired for a
camera rolled over CONFUSED_ROLL (109: 6 degrees). GeoCalib is unsure of its pitch (5.6, over
VIEW_TRUST), but so are 86 of the 204, and structure alone sits too near real scenes (city
model 52 at 0.34, stormtrooper crowd 154 at 0.36). Now an unsure read with structure under
WEAK_STRUCTURE (0.4) counts as confused as well, still only for pictures with little subject.
Of the 204 that catches 109 and 89 (a dark close-up of rock texture, which barely changes: most
of it was already on today's grid); 154 and 52 have a subject (44%, 21%) and keep their flow.

## Round 14: wavy streams (8 Dec)

Owner: some pictures brilliant, others hit and miss, lots of waviness. Measured on the 30
matrix-rain pictures as the stream direction's wobble against its own 8-texel average (cells the
flow grid draws): 6.2 degrees. Nearly all of it is in the direction field (6.5) rather than the
grid fit, and none of it is fine noise: blurring the depth before the normals changed nothing.
The fall line follows medium-sized relief in the depth (a car's panels and arches, a city of
buildings smaller than the map resolves). More depth detail does not help: the network run on
half-picture crops (twice the detail) gives the same or more wobble over the same picture span
(26: 2.8-3.2 to 3.8-4.1 degrees; 05 and 18 alike).

Two changes, the stiffest of three levels the owner was shown:
- coherence gate: the surface steers only where its fall line keeps one direction over
  COHERENT_SPAN (12) texels; elsewhere the rays or columns are drawn (05's buildings get columns);
- SMOOTH_ITERS 14 to 400, with neighbours running apart counting cos^RIDGE_POWER (16): the plain
  passes averaged a mountain's two flanks into each other across a smooth ridge (the flank test
  failed), now the ridge stays.
Wobble 6.2 to about 1.8 degrees, spacing wobble 0.076 to 0.033; about 0.8 s a picture. The flow
grid now draws on 24 of the 30 pictures (28 before).

## Round 15: resolution (8 Dec)

Owner's hunch: the grid is worked out too coarsely. Depth is now also read from crops of the
picture in the network's own shape (518x392 on Mac: the whole picture was squashed into it),
overlapping by FINE_OVERLAP (0.3), each fitted (scale and offset) to the whole picture's map and
feathered into the next. The broad shape comes from the whole picture's map and the detail above
it from the crops, split by one blur (a first version added the crops' detail on top of the whole
map's, so mid-sized relief was counted twice). Stored beside the coarse map as `fine`, 1024 on the
long side (CACHE_VERSION 3).

The (V, U) grid is solved on the fine map. Directions, labels, planes and the hand-backs stay at 256:
all are tuned in texels, and a sharper direction field changed nothing measurable (refining it at
512 or 1024 with the fine depth as edges: wobble within 0.05 degrees on 05, 13, 26, 30).

The first fine grid was worse (26's car 17 to 8 per cent drawn). Cause: the solve's pull toward 0
(it only fixes each cut-off part's offset) was a fixed 1e-4 per texel, while the fit's own terms
shrink with the texel squared, so at four times the texels it was 16 times stronger and squeezed
the grid (stream spacing 0.45 of its target). It now scales with the texel (SOLVE_PULL *
(edge / EDGE)^2). The same pull squeezed today's grid too (spacing 0.77 to 0.90): SOLVE_PULL is now
1e-6, so spacing is 0.98 to 1.0, with more of each picture drawn (13: 67 to 71 per cent).

Cost: about 3 s more per picture, once, when its depth is worked out. Going to 2048 would take
about 12 s for detail smaller than a glyph (at 3440 wide a 1024 texel is about 3.4 px).

Not resolution: 26's car is near black in the picture, and the network draws a whole body there
whose outline it guesses. The streams follow that body correctly by depth.

## Round 16: ragged black holes (8 Dec)

Sweep of the 30 after round 15: 10, 16 and 22 have ragged black holes where the picture is lit
(haze between towers, fog behind the creature, light rays). Not the sky mask: the flat backdrop
mask (background_mask: bright, smooth, joined to the frame edge), meant for a studio backdrop or
a plain day sky. A glow has no edge, so its hard bars tear a ragged line through the noisy pixels.

Grid mode only (classic mode keeps background_mask): soft_background_mask puts both bars on ramps
(grid_backdrop_soft 0.15 in luminance) and keeps what joins the edge. Soft edges alone left the
holes. In a picture whose rest is dark (median luminance under grid_backdrop_dark 0.15) the bright
smooth area is a light or haze, not a backdrop, and there is no backdrop at all. That fills all
three and changes no other matrix picture; in the wider library, dark pictures with a sky (Vader,
the star destroyer, the Bugattis at dusk) now draw that sky in glyphs instead of torn black.
Owner: ship it.

## Round 17: busy cities (9 Dec)

Sweep misses 01, 06, 09, 12, 27, 28 (dense cities from above) read as mush. 01 and 06 are labelled
97 per cent floor: from high up with a long lens (GeoCalib 14.5 degrees) the depth planes fit the
whole city as one ground plane, and the fan toward a point above the frame raked rays across every
building. NARROW_LENS 12 to 18: the 30 run 12.3 to 15.2 (27, 07, 06, 01, 29, 02) and then 23 up.
01 and 06 lose the rays; 02, 07 and 29 lose a faint fan in their bottom rows; 27 barely changes.
The rest of the mush is the glyph size: a lit window is half a glyph wide, so a dense city at
this scale is texture, not buildings.

## Tidy for the pull request

- Unit tests (`tests/test_flow_field.py`) on synthetic maps: camera trust, flatness, mountain flanks running down and outward, an upright wall handed back, run-off from above, the (V, U) grid, distortion, the whole-picture gates, sharpness.
- The run-off test found a sign error: the normals point into the surface, so run-off sent the rain toward an object's middle. It now runs off to the outline. Stills are unchanged (the streams are the same lines); only the direction the rain travels along them flips.

## Round 18: soft backdrop edge taken out (9 Dec)

Library sweep (30 pictures outside the matrix set, before round 13 against trunk): the waterfall
under a cloudy sky got ragged black patches inside its clouds. The soft backdrop's ramps reach
half a ramp under the brightness bar and half again over the flatness bar, so the smoother parts
of a lit cloud joined the backdrop in part and were drawn black. Off, the patches go; on the matrix
30 only 08 moves (0.5 per cent of pixels), so the soft edge bought nothing the dark rule had not
already done. In the library 14 of 30 move: the hard edge is a little more ragged round other
skies, with no torn clouds. Ramps only inside the bars (never past the hard mask) left dim blotches
across most skies, worse than either. Removed, with grid_backdrop_soft. Also seen: the clay flat-lay streaks diagonally
(GeoCalib pitch -40, structure 0.89, trusted; the network gives the ground a slope); the flow grid
has done that since round 1, left as a known miss. The forest tunnel's streams follow its arches,
as meant.
