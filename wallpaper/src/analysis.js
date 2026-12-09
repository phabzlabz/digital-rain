// Hand port of the brightness-only picture analysis in digital_rain/image_layer.py, the part
// "Laid over the rain" (image_mode classic) uses: analyse() with detect=False, through
// _load_luminance, background_mask, surface_tone (with open_regions' sky), local_lift,
// vanishing_point, depth_field and field_tables. Keep it in step with the Python; parity.py
// analysis runs both on the same pictures and compares the results.
//
// Plain functions on typed arrays, no DOM: the same file runs in the page, in a worker and in
// node (parity.py). Arrays the Python keeps as float32 are Float32Array here, so the stored
// values round the same way; the arithmetic between stores is float64.
//
// pygame.transform.smoothscale is ported bit for bit (pygame-ce's SIMD filters: a 14-bit
// fixed-point area average to shrink, 8-bit linear weights to grow), since the analysis
// quantises through it several times.
"use strict";

// The whole module is one function, so pictures.js can start a worker from its source text
// (a page loaded from disk cannot hand a worker a script file).
const PictureAnalysisFactory = function (root) {
  const LUMA = [0.2126, 0.7152, 0.0722];
  const STRETCH = [2.0, 98.0];
  const VANISHING_POINT_SIZE = 320;
  const DEPTH_FIELD_SIZE = 384;
  const SURFACE_TONE_SIZE = 384;
  const BACKGROUND_MASK_SIZE = 256;
  const EDGE_PERCENTILE = 93.0;
  const MAX_VOTERS = 4000;
  const DIAGONAL_MIN = 0.3;
  const DIAGONAL_FULL = 0.7;
  const CANDIDATE_GRID = [61, 49];
  const CANDIDATE_MARGIN = 0.1;
  const LINE_TOLERANCE = 0.035;
  const MIN_VOTE_DISTANCE = 0.05;
  const BORDER_FADE = 0.12;
  const DIRECTION_BINS = 16;
  const SURFACE_SCALE_SHARE = 0.04;
  const LOCAL_CONTRAST_SOFTEN = 0.06;
  const STRUCTURE_FLOOR = 0.012;
  const STRUCTURE_PERCENTILE = 90;
  const STRUCTURE_REL = 0.9;
  const STRUCTURE_SOFTEN = 0.5;
  const HORIZON_EDGE_MARGIN = 0.08;
  const f32 = Math.fround;

  // ---- small numpy equivalents -------------------------------------------------------------

  // Python's round(): halves go to the even neighbour.
  function pyRound(x) {
    const r = Math.round(x);
    return Math.abs(x % 1) === 0.5 && r % 2 !== 0 ? r - 1 : r;
  }

  // np.percentile, linear interpolation. `values` is any array-like of numbers.
  function percentile(values, q) {
    const s = Float64Array.from(values).sort();
    const n = s.length;
    if (!n) return NaN;
    const pos = ((n - 1) * q) / 100;
    const lo = Math.floor(pos);
    const hi = Math.min(lo + 1, n - 1);
    const frac = pos - lo;
    return s[lo] + (s[hi] - s[lo]) * frac;
  }

  // np.interp on one point: xp increasing.
  function interp(x, xp, fp) {
    const n = xp.length;
    if (x <= xp[0]) return fp[0];
    if (x >= xp[n - 1]) return fp[n - 1];
    let lo = 0;
    let hi = n - 1;
    while (hi - lo > 1) {
      const mid = (lo + hi) >> 1;
      if (xp[mid] <= x) lo = mid;
      else hi = mid;
    }
    const slope = (fp[lo + 1] - fp[lo]) / (xp[lo + 1] - xp[lo]);
    return slope * (x - xp[lo]) + fp[lo];
  }

  // A plane: { w, h, d } with d a typed array of w * h values, rows first.
  const plane = (w, h, Type = Float32Array) => ({ w, h, d: new Type(w * h) });

  // values[::step, ::step]
  function subsample(p, step, Type = Float32Array) {
    const w = Math.ceil(p.w / step);
    const h = Math.ceil(p.h / step);
    const out = plane(w, h, Type);
    for (let y = 0; y < h; y++) {
      const row = y * step * p.w;
      for (let x = 0; x < w; x++) out.d[y * w + x] = p.d[row + x * step];
    }
    return out;
  }

  const map = (p, fn, Type = Float32Array) => {
    const out = plane(p.w, p.h, Type);
    for (let i = 0; i < p.d.length; i++) out.d[i] = fn(p.d[i], i);
    return out;
  };

  // ---- filters (image_layer._box_blur_axis, _box_blur, _gaussian) --------------------------

  // Box blur of width 2r+1 along one axis by cumulative sums, as numpy does it (float64 sums,
  // so the same rounding); outside the array the edge value ("edge") or zero ("constant").
  function boxBlurAxis(p, r, axis, edge = true) {
    if (r < 1) return p;
    const { w, h } = p;
    const out = plane(w, h, Float64Array);
    const n = axis === 0 ? h : w;
    const lines = axis === 0 ? w : h;
    const width = 2 * r + 1;
    const padded = new Float64Array(n + 2 * r + 1);
    const sums = new Float64Array(n + 2 * r + 1);
    for (let l = 0; l < lines; l++) {
      const at = (i) => (axis === 0 ? p.d[i * w + l] : p.d[l * w + i]);
      for (let i = 0; i < padded.length; i++) {
        const j = i - (r + 1);
        padded[i] = j < 0 ? (edge ? at(0) : 0) : j >= n ? (edge ? at(n - 1) : 0) : at(j);
      }
      let acc = 0;
      for (let i = 0; i < padded.length; i++) sums[i] = acc += padded[i];
      for (let i = 0; i < n; i++) {
        const v = (sums[i + width] - sums[i]) / width;
        if (axis === 0) out.d[i * w + l] = v;
        else out.d[l * w + i] = v;
      }
    }
    return out;
  }

  function boxBlur(p, r, edge = true) {
    if (r < 1) return p;
    const rows = boxBlurAxis(p, r, 0, edge);
    const both = boxBlurAxis(rows, r, 1, edge);
    return { w: both.w, h: both.h, d: Float32Array.from(both.d) };
  }

  function gaussian(p, sigma) {
    const r = Math.max(1, pyRound(sigma * 0.9));
    for (let k = 0; k < 3; k++) p = boxBlur(p, r);
    return p;
  }

  // ---- pygame.transform.smoothscale on one 8-bit channel -----------------------------------

  // Shrink along rows: area average in 14-bit fixed point.
  function shrinkX(src, w, h, dw) {
    const out = new Uint8Array(dw * h);
    const space = Math.floor((0x4000 * w) / dw);
    const recip = Math.floor(0x40000000 / space);
    for (let y = 0; y < h; y++) {
      let acc = 0;
      let counter = space;
      let o = y * dw;
      const row = y * w;
      for (let x = 0; x < w; x++) {
        const p = src[row + x];
        if (counter > 0x4000) {
          acc += p;
          counter -= 0x4000;
        } else {
          const frac = 0x4000 - counter;
          out[o++] = Math.floor(((acc + ((p * counter) >> 14)) * recip) / 65536) & 255;
          acc = (p * frac) >> 14;
          counter = space - frac;
        }
      }
    }
    return out;
  }

  function transpose(src, w, h) {
    const out = new Uint8Array(w * h);
    for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) out[x * h + y] = src[y * w + x];
    return out;
  }

  // Grow along rows: linear between neighbours with 8-bit weights.
  function expandX(src, w, h, dw) {
    const out = new Uint8Array(dw * h);
    for (let x = 0; x < dw; x++) {
      const i0 = Math.floor((x * (w - 1)) / dw);
      const m1 = Math.floor((0x100 * ((x * (w - 1)) % dw)) / dw);
      const m0 = 0x100 - m1;
      const i1 = Math.min(i0 + 1, w - 1);
      for (let y = 0; y < h; y++) {
        out[y * dw + x] = ((src[y * w + i0] * m0 + src[y * w + i1] * m1) >> 8) & 255;
      }
    }
    return out;
  }

  // smoothscale of a w x h uint8 channel to dw x dh: across first, then down, as pygame does.
  function smoothscale(src, w, h, dw, dh) {
    let a = src;
    let cw = w;
    if (dw < w) a = shrinkX(a, w, h, dw);
    else if (dw > w) a = expandX(a, w, h, dw);
    cw = dw;
    if (dh !== h) {
      const t = transpose(a, cw, h);
      const s = dh < h ? shrinkX(t, h, cw, dh) : expandX(t, h, cw, dh);
      a = transpose(s, dh, cw);
    }
    return a;
  }

  // (np.clip(values, 0, 1) * 255).astype(np.uint8) of a float32 plane
  function toByte(p) {
    const out = new Uint8Array(p.d.length);
    for (let i = 0; i < out.length; i++) {
      const v = Math.min(Math.max(p.d[i], 0), 1);
      out[i] = Math.trunc(f32(v * 255));
    }
    return out;
  }

  // a uint8 channel as float32 0..1 (astype(float32) / 255.0)
  function fromByte(bytes, w, h) {
    const out = plane(w, h);
    for (let i = 0; i < bytes.length; i++) out.d[i] = bytes[i] / 255;
    return out;
  }

  // image_layer._wide_blur: shrink by `factor` and scale back up.
  function wideBlur(p, factor = 24) {
    const sw = Math.max(2, Math.floor(p.w / factor));
    const sh = Math.max(2, Math.floor(p.h / factor));
    const small = smoothscale(toByte(p), p.w, p.h, sw, sh);
    return fromByte(smoothscale(small, sw, sh, p.w, p.h), p.w, p.h);
  }

  // ---- masks -------------------------------------------------------------------------------

  // image_layer._flood: grow `seed` through 4-connected passable cells (bool planes, Uint8).
  function flood(seed, passable) {
    const { w, h } = seed;
    const out = plane(w, h, Uint8Array);
    const stack = [];
    for (let i = 0; i < seed.d.length; i++) {
      if (seed.d[i] && passable.d[i] && !out.d[i]) {
        out.d[i] = 1;
        stack.push(i);
      }
    }
    while (stack.length) {
      const i = stack.pop();
      const x = i % w;
      const y = (i - x) / w;
      const near = [x > 0 ? i - 1 : -1, x < w - 1 ? i + 1 : -1, y > 0 ? i - w : -1, y < h - 1 ? i + w : -1];
      for (const j of near) {
        if (j >= 0 && passable.d[j] && !out.d[j]) {
          out.d[j] = 1;
          stack.push(j);
        }
      }
    }
    return out;
  }

  function borderSeed(w, h) {
    const s = plane(w, h, Uint8Array);
    for (let x = 0; x < w; x++) s.d[x] = s.d[(h - 1) * w + x] = 1;
    for (let y = 0; y < h; y++) s.d[y * w] = s.d[y * w + w - 1] = 1;
    return s;
  }

  // image_layer._structure_mask
  function structureMask(small, tune, relative = false) {
    const blurred = gaussian(small, 2.0);
    const raw = map(small, (v, i) => Math.abs(v - blurred.d[i]));
    let detail = gaussian(raw, 3.0);
    const level = Math.max(STRUCTURE_FLOOR, tune.sky_detail * percentile(detail.d, STRUCTURE_PERCENTILE));
    if (relative) {
      const boosted = map(raw, (v, i) => v * (1.0 / Math.min(1.0, f32(f32(STRUCTURE_REL * blurred.d[i]) + STRUCTURE_SOFTEN))));
      detail = gaussian(boosted, 3.0);
    }
    const over = map(detail, (v) => (v > level ? 1 : 0));
    return map(boxBlur(over, 2), (v) => (v > 0.5 ? 1 : 0), Uint8Array);
  }

  // image_layer._top_of_structure: first structure row per column, as a share of the height.
  function topOfStructure(structure) {
    const { w, h } = structure;
    const out = new Float64Array(w);
    for (let x = 0; x < w; x++) {
      let y = 0;
      while (y < h && !structure.d[y * w + x]) y++;
      out[x] = y / h;
    }
    return out;
  }

  // image_layer.background_mask: open background, bright, smooth and joined to the frame edge.
  function backgroundMask(lum, tune) {
    const step = Math.max(1, Math.floor(Math.max(lum.h, lum.w) / BACKGROUND_MASK_SIZE));
    const small = subsample(lum, step);
    const mean = wideBlur(small, 6);
    const sq = wideBlur(map(small, (v) => v * v), 6);
    const open = map(small, (v, i) => {
      const m = mean.d[i];
      const dev = Math.sqrt(Math.max(f32(sq.d[i] - f32(m * m)), 0));
      return v > tune.background_luminance && f32(dev) < tune.background_flatness ? 1 : 0;
    }, Uint8Array);
    const bg = flood(borderSeed(small.w, small.h), open);
    const bytes = bg.d.map((v) => v * 255);
    return smoothscale(bytes, small.w, small.h, lum.w, lum.h); // uint8 0..255
  }

  // image_layer.open_regions (sky only: water is off in the shipped tuning, surface_water 0)
  function openSky(small, tune) {
    const { w, h } = small;
    const structure = structureMask(small, tune, tune.sky_relative > 0);
    const free = map(structure, (v) => 1 - v, Uint8Array);
    const top = plane(w, h, Uint8Array);
    top.d.fill(1, 0, w);
    let sky = flood(top, free);
    if (!sky.d.some((v) => v)) return sky;
    const seed = plane(w, h, Uint8Array);
    for (let x = 0; x < w; x++) seed.d[(h - 1) * w + x] = 1;
    for (let y = 0; y < h; y++) seed.d[y * w] = seed.d[y * w + w - 1] = 1;
    seed.d.fill(0, 0, Math.max(1, Math.floor(h / 3)) * w);
    const notSky = map(sky, (v) => 1 - v, Uint8Array);
    const groundSeed = map(seed, (v, i) => v & notSky.d[i], Uint8Array);
    const ground = flood(groundSeed, notSky);
    return map(sky, (v, i) => (v || !ground.d[i] ? 1 : 0), Uint8Array);
  }

  // image_layer.surface_tone -> [tone, open], both uint8 at full size
  function surfaceTone(lum, tune) {
    const { w, h } = lum;
    const step = Math.max(1, Math.floor(Math.max(h, w) / SURFACE_TONE_SIZE));
    const sw = Math.max(2, Math.floor(w / step));
    const sh = Math.max(2, Math.floor(h / step));
    const small = fromByte(smoothscale(toByte(lum), w, h, sw, sh), sw, sh);
    const sigma = Math.max(sw, sh) * SURFACE_SCALE_SHARE;
    const mean = gaussian(small, sigma);
    const sq = gaussian(map(small, (v) => v * v), sigma);
    const relative = map(small, (v, i) => {
      const m = mean.d[i];
      const dev = f32(Math.sqrt(Math.max(f32(sq.d[i] - f32(m * m)), 0)));
      return Math.min(Math.max(0.5 + f32(v - m) / f32(2.5 * dev + LOCAL_CONTRAST_SOFTEN), 0), 1);
    });
    let sky = plane(sw, sh, Uint8Array);
    if (tune.surface_sky > 0) sky = openSky(small, tune);
    let gamma = tune.surface_gamma;
    const lit = [];
    for (let i = 0; i < small.d.length; i++) if (!sky.d[i]) lit.push(small.d[i]);
    if (tune.surface_adapt > 0 && lit.length) {
      const median = percentile(lit, 50);
      if (median > 0.01 && median < tune.surface_adapt) {
        gamma = Math.min(gamma, Math.max(tune.surface_adapt_min, Math.log(tune.surface_adapt) / Math.log(median)));
      }
    }
    const tone = map(small, (v, i) =>
      f32(f32((1 - tune.surface_local) * f32(Math.pow(v, gamma))) + f32(tune.surface_local * relative.d[i])),
    );
    const open = map(sky, (v) => (v ? 1 : 0));
    return [smoothscale(toByte(tone), sw, sh, w, h), smoothscale(toByte(open), sw, sh, w, h)];
  }

  // image_layer.local_lift
  function localLift(lum, amount) {
    if (amount <= 0) return lum;
    const mean = wideBlur(lum);
    const sq = wideBlur(map(lum, (v) => v * v));
    return map(lum, (v, i) => {
      const m = mean.d[i];
      const dev = f32(Math.sqrt(Math.max(f32(sq.d[i] - f32(m * m)), 0)));
      const local = Math.min(Math.max(0.5 + f32(v - m) / f32(2.5 * dev + LOCAL_CONTRAST_SOFTEN), 0), 1);
      return Math.min(Math.max(v + amount * Math.max(f32(local) - v, 0) * (1 - m), 0), 1);
    });
  }

  // ---- vanishing point ---------------------------------------------------------------------

  // np.gradient along both axes: [grad_y, grad_x]
  function gradient(p) {
    const { w, h, d } = p;
    const gy = plane(w, h);
    const gx = plane(w, h);
    for (let y = 0; y < h; y++) {
      for (let x = 0; x < w; x++) {
        const i = y * w + x;
        gy.d[i] = h < 2 ? 0 : y === 0 ? d[i + w] - d[i] : y === h - 1 ? d[i] - d[i - w] : f32(d[i + w] - d[i - w]) / 2;
        gx.d[i] = w < 2 ? 0 : x === 0 ? d[i + 1] - d[i] : x === w - 1 ? d[i] - d[i - 1] : f32(d[i + 1] - d[i - 1]) / 2;
      }
    }
    return [gy, gx];
  }

  function lineSupport(cx, cy, vx, vy, lx, ly, wt) {
    const dx = cx - vx;
    const dy = cy - vy;
    const dist = Math.sqrt(dx * dx + dy * dy) + 1e-6;
    if (!(dist > MIN_VOTE_DISTANCE)) return 0;
    const miss = Math.abs(dx * ly - dy * lx) / dist / LINE_TOLERANCE;
    return wt * Math.exp(-(miss * miss));
  }

  const linspace = (a, b, n) => Float64Array.from({ length: n }, (_, i) => (n === 1 ? a : a + ((b - a) * i) / (n - 1)));

  // image_layer.vanishing_point on the lifted uint8 luminance -> [x, y, confidence]
  function vanishingPoint(lifted, tune) {
    const { w: width, h: height } = lifted;
    const step = Math.max(1, Math.floor(Math.max(height, width) / VANISHING_POINT_SIZE));
    const small = map(subsample(lifted, step, Uint8Array), (v) => v / 255);
    const [gy, gx] = gradient(small);
    const txx = boxBlur(map(gx, (v) => v * v), 3, false);
    const txy = boxBlur(map(gx, (v, i) => v * gy.d[i]), 3, false);
    const tyy = boxBlur(map(gy, (v) => v * v), 3, false);
    const n = small.d.length;
    const lineX = new Float32Array(n);
    const lineY = new Float32Array(n);
    const weight = new Float32Array(n);
    for (let i = 0; i < n; i++) {
      const xx = txx.d[i];
      const xy = txy.d[i];
      const yy = tyy.d[i];
      const coh = f32(Math.sqrt(f32(f32((xx - yy) ** 2) + f32(4 * f32(xy * xy)))) / f32(xx + yy + 1e-9));
      const angle = f32(0.5 * f32(Math.atan2(f32(2 * xy), f32(xx - yy))));
      lineX[i] = -Math.sin(angle);
      lineY[i] = Math.cos(angle);
      const diag = Math.abs(f32(Math.sin(f32(2 * angle))));
      const share = Math.min(Math.max(f32(diag - DIAGONAL_MIN) / f32(DIAGONAL_FULL - DIAGONAL_MIN), 0), 1);
      weight[i] = f32(f32(f32(Math.sqrt(f32(xx + yy))) * f32(coh * coh)) * share);
    }
    const sw = small.w;
    const sh = small.h;
    const aspect = width / height;
    const cut = percentile(weight, EDGE_PERCENTILE);
    const keep = [];
    for (let i = 0; i < n; i++) if (weight[i] > cut) keep.push(i);
    keep.sort((a, b) => weight[b] - weight[a] || a - b);
    const voters = keep.slice(0, MAX_VOTERS);
    const m = voters.length;
    const vx = new Float64Array(m);
    const vy = new Float64Array(m);
    const vlx = new Float64Array(m);
    const vly = new Float64Array(m);
    const vw = new Float64Array(m);
    voters.forEach((i, k) => {
      vx[k] = (((i % sw) + 0.5) / sw) * aspect;
      vy[k] = (Math.floor(i / sw) + 0.5) / sh;
      vlx[k] = lineX[i];
      vly[k] = lineY[i];
      vw[k] = weight[i];
    });
    const gridX = linspace(-CANDIDATE_MARGIN * aspect, (1 + CANDIDATE_MARGIN) * aspect, CANDIDATE_GRID[0]);
    const gridY = linspace(-CANDIDATE_MARGIN, 1 + CANDIDATE_MARGIN, CANDIDATE_GRID[1]);
    let best = -1;
    let bestRow = 0;
    let bestCol = 0;
    for (let r = 0; r < gridY.length; r++) {
      for (let c = 0; c < gridX.length; c++) {
        let score = 0;
        for (let k = 0; k < m; k++) score += lineSupport(gridX[c], gridY[r], vx[k], vy[k], vlx[k], vly[k], vw[k]);
        if (score > best) {
          best = score;
          bestRow = r;
          bestCol = c;
        }
      }
    }
    const x = gridX[bestCol] / aspect;
    const y = gridY[bestRow];
    const border = Math.min(x, 1 - x, y, 1 - y);
    const hist = new Float64Array(DIRECTION_BINS);
    for (let k = 0; k < m; k++) {
      const s = lineSupport(gridX[bestCol], gridY[bestRow], vx[k], vy[k], vlx[k], vly[k], vw[k]);
      let dir = Math.atan2(gridY[bestRow] - vy[k], gridX[bestCol] - vx[k]) % Math.PI;
      if (dir < 0) dir += Math.PI;
      hist[Math.min(Math.floor((dir / Math.PI) * DIRECTION_BINS), DIRECTION_BINS - 1)] += s;
    }
    const total = Math.max(hist.reduce((a, b) => a + b, 0), 1e-9);
    let entropy = 0;
    for (const v of hist) {
      const share = v / total;
      if (share > 0) entropy -= share * Math.log(share);
    }
    const count = Math.exp(entropy);
    const span = tune.vp_dirs_high - tune.vp_dirs_low;
    const confidence =
      Math.min(Math.max(border / BORDER_FADE, 0), 1) * Math.min(Math.max((count - tune.vp_dirs_low) / span, 0), 1);
    return [x, y, confidence];
  }

  // ---- depth field -------------------------------------------------------------------------

  // image_layer.horizon -> [horizon 0..1 of the height, confidence]
  function horizon(small, skyTop, tune) {
    const { w, h } = small;
    const skyCols = [];
    for (const v of skyTop) if (v > 0.03) skyCols.push(v);
    if (skyCols.length / skyTop.length < tune.horizon_sky_share || percentile(skyCols, 50) < tune.horizon_sky_depth) {
      return [0.5, 0];
    }
    const skyBottom = percentile(skyCols, 85);
    const horizontal = plane(w, h);
    for (let y = 0; y < h; y++) {
      for (let x = 0; x < w; x++) {
        const i = y * w + x;
        const gy = y > 0 && y < h - 1 ? f32(f32(small.d[i + w] - small.d[i - w]) * 0.5) : 0;
        const gx = x > 0 && x < w - 1 ? f32(f32(small.d[i + 1] - small.d[i - 1]) * 0.5) : 0;
        horizontal.d[i] = Math.abs(gy) > f32(2.5 * Math.abs(gx)) ? Math.abs(gy) : 0;
      }
    }
    const cut = percentile(horizontal.d, 90);
    const strong = boxBlur(map(horizontal, (v) => (v > cut ? 1 : 0)), 2);
    const score = new Float64Array(h);
    for (let y = 0; y < h; y++) {
      let on = 0;
      let run = 0;
      let longest = 0;
      for (let x = 0; x < w; x++) {
        if (strong.d[y * w + x] > 0) {
          on++;
          run++;
          longest = Math.max(longest, run);
        } else run = 0;
      }
      score[y] = (on / w) * 0.5 + longest / w;
    }
    const low = Math.trunc(0.2 * h);
    const high = Math.trunc((1.0 - HORIZON_EDGE_MARGIN) * h);
    for (let y = 0; y < h; y++) if (y < low || y >= high) score[y] = 0;
    let bestRow = 0;
    for (let y = 1; y < h; y++) if (score[y] > score[bestRow]) bestRow = y;
    const ratio = score[bestRow] / Math.max(percentile(score.subarray(low, high), 50), 1e-6);
    const lineY = bestRow / h;
    if (ratio >= tune.horizon_line_strength && skyBottom - 0.03 <= lineY && lineY <= skyBottom + 0.35) return [lineY, 1];
    if (!(HORIZON_EDGE_MARGIN < skyBottom && skyBottom < 1 - HORIZON_EDGE_MARGIN)) return [0.5, 0];
    return [skyBottom, 1];
  }

  // image_layer._finer
  function finer(size, shrink, detail, cellPx, tune) {
    let result = size * (1 + (shrink - 1) * detail);
    if (detail > 0 && cellPx > 0) result = Math.max(result, tune.detail_min_px / cellPx);
    return Math.min(result, size);
  }

  // image_layer.depth_field on the raw uint8 luminance -> [glyph size plane, horizon, mode]
  function depthField(raw, vpConfidence, detail, cellPx, tune) {
    const { w: width, h: height } = raw;
    const step = Math.max(1, Math.floor(Math.max(height, width) / DEPTH_FIELD_SIZE));
    const small = map(subsample(raw, step, Uint8Array), (v) => v / 255);
    const skyTop = topOfStructure(structureMask(small, tune));
    const [hy, hconf] = horizon(small, skyTop, tune);
    const n = tune.field_size;
    if (hconf <= 0 || tune.field_on <= 0) {
      const flat = finer(tune.field_flat, tune.detail_flat, detail, cellPx, tune);
      const out = plane(n, n);
      out.d.fill(flat);
      return [out, 0.5, vpConfidence > 0.5 ? 2 : 0];
    }
    const xs = Float64Array.from({ length: n }, (_, i) => (i + 0.5) / n);
    const ys = xs;
    const near = finer(tune.field_near, tune.detail_near, detail, cellPx, tune);
    const far = finer(tune.field_far, tune.detail_far, detail, cellPx, tune);
    const below = Math.max(1 - hy, HORIZON_EDGE_MARGIN);
    const sw = small.w;
    const colX = Float64Array.from({ length: sw }, (_, i) => (i + 0.5) / sw);
    const top = Float64Array.from(xs, (x) => interp(x, colX, skyTop));
    const half = Math.max(1, Math.floor(n / 25));
    const padded = new Float64Array(n + 2 * half);
    for (let i = 0; i < padded.length; i++) padded[i] = top[Math.min(Math.max(i - half, 0), n - 1)];
    const ranked = { w: n, h: 1, d: Float64Array.from({ length: n }, (_, i) => percentile(padded.subarray(i, i + 2 * half + 1), 70)) };
    const structureTop = boxBlur(ranked, half).d; // float32
    const g = plane(n, n, Float64Array);
    for (let y = 0; y < n; y++) {
      const ground = near * Math.min(Math.max((ys[y] - hy) / below, 0), 1);
      const fade = Math.min(Math.max(1 - (ys[y] - hy) / Math.max(tune.field_tower_fade, 1e-3), 0), 1);
      for (let x = 0; x < n; x++) {
        const st = structureTop[x];
        const tower = Math.min(f32(tune.field_tower * near * Math.max(f32(hy - st) / below, 0)), near);
        const belowTop = ys[y] > st - 0.02 ? 1 : 0;
        g.d[y * n + x] = Math.max(Math.max(ground, far), tower * belowTop * fade);
      }
    }
    let size = gaussian(map(g, (v) => Math.min(Math.max(v, far), near)), n * 0.012);
    const r = Math.trunc(n * tune.field_smooth * 0.9);
    if (r >= 1) {
      for (let k = 0; k < 3; k++) {
        const b = boxBlurAxis(size, r, 1);
        size = { w: b.w, h: b.h, d: Float32Array.from(b.d) };
      }
    }
    return [size, hy, 1];
  }

  // np.cumsum of a float32 sequence keeps float32
  // image_layer.field_tables -> { data: Float32Array RGB n x n, vMin, vMax }
  function fieldTables(size, focusX, focusY, aspect) {
    const n = size.h;
    const cols = size.w;
    const g = size.d;
    const ys = Float64Array.from({ length: n }, (_, i) => (i + 0.5) / n);
    const rowCoord = new Float64Array(n * cols);
    for (let x = 0; x < cols; x++) {
      let acc = 0;
      for (let y = 1; y < n; y++) {
        const a = f32(1 / g[y * cols + x]);
        const b = f32(1 / g[(y - 1) * cols + x]);
        acc = f32(acc + f32(0.5 * f32(a + b)));
        rowCoord[y * cols + x] = f32(acc / n);
      }
    }
    const index = Float64Array.from({ length: n }, (_, i) => i);
    const focusRow = Math.min(Math.max(focusY * n - 0.5, 0), n - 1);
    const column = new Float64Array(n);
    for (let x = 0; x < cols; x++) {
      for (let y = 0; y < n; y++) column[y] = rowCoord[y * cols + x];
      const at = interp(focusRow, index, column);
      for (let y = 0; y < n; y++) rowCoord[y * cols + x] -= at;
    }
    let vMin = Infinity;
    let vMax = -Infinity;
    for (const v of rowCoord) {
      vMin = Math.min(vMin, v);
      vMax = Math.max(vMax, v);
    }
    const vGrid = linspace(vMin, vMax, n);
    const sizeOnV = new Float32Array(n * cols);
    const gcol = new Float64Array(n);
    for (let x = 0; x < cols; x++) {
      for (let y = 0; y < n; y++) {
        column[y] = rowCoord[y * cols + x];
        gcol[y] = g[y * cols + x];
      }
      for (let j = 0; j < n; j++) sizeOnV[j * cols + x] = interp(interp(vGrid[j], column, ys), ys, gcol);
    }
    const colCoord = new Float64Array(n * cols);
    const focusCol = Math.min(Math.max(focusX * cols - 0.5, 0), cols - 1);
    const colIndex = Float64Array.from({ length: cols }, (_, i) => i);
    const row = new Float64Array(cols);
    for (let j = 0; j < n; j++) {
      let acc = 0;
      const across = (x) => f32(f32(aspect / sizeOnV[j * cols + x]) / cols);
      for (let x = 1; x < cols; x++) {
        acc = f32(acc + f32(0.5 * f32(across(x) + across(x - 1))));
        colCoord[j * cols + x] = acc;
      }
      for (let x = 0; x < cols; x++) row[x] = colCoord[j * cols + x];
      const at = interp(focusCol, colIndex, row);
      for (let x = 0; x < cols; x++) colCoord[j * cols + x] -= at;
    }
    const data = new Float32Array(n * cols * 3);
    for (let i = 0; i < n * cols; i++) {
      data[i * 3] = rowCoord[i];
      data[i * 3 + 1] = colCoord[i];
      data[i * 3 + 2] = g[i];
    }
    return { data, vMin, vMax };
  }

  // ---- the whole analysis ------------------------------------------------------------------

  // image_layer._load_luminance after the decode: RGBA (or RGB with channels 3) bytes ->
  // float32 luminance 0..1, stretched to the 2nd and 98th percentiles.
  function luminance(pixels, w, h, channels = 4) {
    const lum = plane(w, h);
    for (let i = 0; i < w * h; i++) {
      const o = i * channels;
      lum.d[i] = f32(f32(f32(pixels[o] * f32(LUMA[0])) + f32(pixels[o + 1] * f32(LUMA[1]))) + f32(pixels[o + 2] * f32(LUMA[2])));
    }
    const low = f32(percentile(lum.d, STRETCH[0]));
    const high = f32(percentile(lum.d, STRETCH[1]));
    const range = Math.max(f32(high - low), 1.0);
    for (let i = 0; i < lum.d.length; i++) lum.d[i] = Math.min(Math.max(f32(f32(lum.d[i] - low) / range), 0), 1);
    return lum;
  }

  // image_layer.analyse(detect=False). `pixels`: decoded picture, already no bigger than the
  // saver's max_size. Returns the texture data and uniforms of one picture:
  // { width, height, texels (RGBA8), vanishing [x, y, conf], field { width, height, data
  // (RGB float32), info [v_min, v_max, mode, smallest] } }.
  function analyse(pixels, w, h, channels, detail, cellPx, tune) {
    const lum = luminance(pixels, w, h, channels);
    const background = map({ w, h, d: backgroundMask(lum, tune) }, (v) => Math.trunc(f32(f32(v / 255) * 255)), Uint8Array);
    const [tone, darkOpen] = surfaceTone(lum, tune);
    const raw = map(lum, (v) => Math.trunc(f32(v * 255)), Uint8Array);
    const lifted = map(localLift(lum, tune.local_lift), (v) => Math.trunc(f32(v * 255)), Uint8Array);
    let vp = vanishingPoint(lifted, tune);
    let [size, hy, mode] = depthField(raw, vp[2], detail, cellPx, tune);
    if (tune.field_on <= 0 && mode !== 2) mode = -1;
    if (mode !== 2) vp = [vp[0], vp[1], 0];
    const tables = fieldTables(size, mode === 2 ? vp[0] : 0.5, hy, w / h);
    const texels = new Uint8Array(w * h * 4);
    for (let i = 0; i < w * h; i++) {
      texels[i * 4] = lifted.d[i];
      texels[i * 4 + 1] = background.d[i];
      texels[i * 4 + 2] = tone[i];
      texels[i * 4 + 3] = darkOpen[i];
    }
    let smallest = Infinity;
    for (const v of size.d) smallest = Math.min(smallest, v);
    return {
      width: w,
      height: h,
      texels,
      vanishing: vp,
      horizon: hy,
      field: { width: size.w, height: size.h, data: tables.data, info: [tables.vMin, tables.vMax, mode, smallest] },
    };
  }

  const api = { analyse, luminance, smoothscale, percentile, pyRound };
  root.PictureAnalysis = api;
  return api;
};

if (typeof module !== "undefined" && module.exports) module.exports = PictureAnalysisFactory({});
else {
  PictureAnalysisFactory(self);
  self.PictureAnalysisFactory = PictureAnalysisFactory;
}
