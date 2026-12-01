// Port of digital_rain/looks.py (resolve, step_time, glyph_phase, pulse_time) and
// settings.active_layers. This is the hand-kept half of the saver/wallpaper pair: when the
// Python changes, change this too (wallpaper/README.md). The numbers come from bundle.js.
"use strict";

const Looks = (() => {
  const B = window.RAIN_BUNDLE;
  const D = B.data;

  const hex = (s) => [0, 2, 4].map((i) => parseInt(s.replace("#", "").slice(i, i + 2), 16));

  // [[position 0..255, "RRGGBB"], ...] -> [[position 0..1, [r, g, b]], ...]
  const stops = (pairs) => pairs.map(([p, c]) => [p / 255, hex(c)]);

  // Piecewise-linear colour lookup (numpy.interp, clamped at both ends).
  function paletteRgb(st, x) {
    if (x <= st[0][0]) return st[0][1].slice();
    for (let i = 1; i < st.length; i++) {
      if (x <= st[i][0]) {
        const [p0, c0] = st[i - 1];
        const [p1, c1] = st[i];
        const f = (x - p0) / (p1 - p0);
        return c0.map((v, k) => v + (c1[k] - v) * f);
      }
    }
    return st[st.length - 1][1].slice();
  }

  const PRESETS = {};
  for (const [name, raw] of Object.entries(B.presets)) {
    const out = {};
    for (const [k, v] of Object.entries(raw)) {
      if (k.startsWith("_")) continue;
      out[k] = k === "palette" ? stops(v) : v;
    }
    PRESETS[name] = out;
  }

  // cfg: the user's settings (the same keys as settings.DEFAULTS).
  function resolve(cfg) {
    const name = cfg.preset;
    const look = { direction: cfg.direction, pulse: !!cfg.pulse };
    if (!PRESETS[name]) {
      const [base, head] = D.colors[cfg.color] || D.colors.film;
      Object.assign(look, D.neutral, {
        name: "custom",
        film: false,
        model: "drop",
        speed: D.speed_rows_per_sec,
        tooth: 75.0,
        contrast: 1.1,
        bias: -0.5,
        flat: -1.0,
        lead_ratio: 1.0,
        cursor: head.map((c) => c / 255),
        cursor_gain: 1.0,
        palette: [],
        cycle: [0.56, 0, 0.0],
        cell_scale: 1.0,
        hipass: 0.0,
        grain: 0.0,
        bloom: cfg.bloom,
        scanlines: cfg.scanlines,
        interlace: cfg.interlace,
        vignette: cfg.vignette,
        flicker: cfg.flicker,
        grain_ink: cfg.grain_ink,
        falloff: cfg.trail_falloff,
        base,
        head,
      });
      return look;
    }
    const preset = PRESETS[name];
    Object.assign(look, preset);
    for (const key of D.optional_keys) {
      if (look[key] === undefined || look[key] === null) look[key] = D.neutral[key];
    }
    look.name = name;
    look.film = true;
    look.model = "saw";
    const st = preset.palette.map(([p, rgb]) => [p, rgb.map((c) => c / 255)]);
    look.palette = st;
    look.cursor = preset.cursor.map((c) => (c / 255) * preset.cursor_gain);
    look.falloff = cfg.trail_falloff;
    look.base = paletteRgb(st, 0.706).map((c) => c * 255);
    look.head = st[st.length - 1][1].map((c) => c * 255);
    return look;
  }

  // settings.active_layers(cfg, look, slices=true)
  function activeLayers(cfg, look) {
    const own = look.layers;
    let layers;
    if (cfg.depth && look.depth_slices) layers = look.depth_slices;
    else if (own) layers = cfg.depth ? own : [own[Math.min(1, own.length - 1)]];
    else layers = cfg.depth ? D.layers : [D.layers[1]];
    return layers.map((l) => ({
      ...l,
      speed: l.speed * cfg.speed,
      density: Math.min(1.0, l.density * cfg.density),
    }));
  }

  const stepTime = (t, fps) => (fps <= 0 ? t : Math.floor(t * fps + 1e-6) / fps);

  function glyphPhase(t, period, fps, crossfade) {
    if (fps > 0) {
      const frames = Math.max(1, Math.round(period * fps));
      const n = Math.floor(t * fps + 1e-6);
      const slot = Math.floor(n / frames);
      const mix = crossfade && n % frames === 0 ? 0.5 : 0.0;
      return [slot, slot - 1, mix];
    }
    const slot = Math.floor(t / period);
    return [slot, slot - 1, 0.0];
  }

  function pulseTime(t, on) {
    if (!on) return t;
    const [P, H] = D.pulse;
    const n = Math.floor(t / P);
    const u = t - n * P;
    if (u < H) return n * P;
    return n * P + ((u - H) * P) / (P - H);
  }

  return { PRESETS, resolve, activeLayers, stepTime, glyphPhase, pulseTime, paletteRgb };
})();
