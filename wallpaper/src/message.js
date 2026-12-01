// Port of digital_rain/rain_message.py: the clock, a custom text and the film lines, all formed by
// the rain. Hand-kept half of the saver/wallpaper pair (wallpaper/README.md). Differences: the mask
// is drawn with a canvas 2D font instead of pygame (an installed font is found by its family name).
"use strict";

const Message = (() => {
  const D = window.RAIN_BUNDLE.data;
  const [CELL_W, CELL_H] = D.cell;
  const REVEAL_AT = 0.5;
  const HIDE_AFTER = 8.0;
  const SHOW_FOR = 16.0;
  const CYCLE = 36.0;
  const MAX_COL_MARGIN = 4;
  const ALPHA_CUT = 0.35;
  const CLOCK_GLITCH = 1.6;
  const NEVER_HIDE_AFTER = 1.0e5;
  const STABLE = 3, APPEAR = 2, VANISH = 1;
  const POSITIONS = [
    "top_left", "top_center", "top_right",
    "middle_left", "middle_center", "middle_right",
    "bottom_left", "bottom_center", "bottom_right",
  ];
  const REF_PT = 36; // settings.MESSAGE_FONT_REF_PT
  const FINE_MIN_SCALE = 0.25;
  const FINE_MIN_CELL = 3;
  // _allow: how far a message may grow past its segment (the item's own size share, at least 1)
  const allow = (st) => (st.allow !== undefined ? st.allow : Math.max(1, st.size));
  const DEFAULT_STYLE = { size: 1, family: "", bold: true, italic: false };
  const STACK_WIDTH = 1.7; // widest stacked line, in segment widths
  // film lines ("Wake up, Neo..."): the saver's EGG_* constants
  const EGG_FIRST = [12, 25], EGG_GAP = [45, 90];
  const EGG_HIDE_AFTER = 6, EGG_LIFE = 11, EGG_HOLD_FIXED = 9, EGG_RETRY = 3;
  const EGG_MARGIN = 3, EGG_IDLE_PAD = 1;
  const DAYS = ["MONDAY", "TUESDAY", "WEDNESDAY", "THURSDAY", "FRIDAY", "SATURDAY", "SUNDAY"];
  const MONTHS = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"];
  const CLOCK_ROWS = { stack: [6, 6, 9], time_first: [10, 5], two_lines: [5, 6], one_line: [0] };
  const SEGMENTS = [0, 1, 2, 3, 4, 5, 6, 7, 8].map((i) => [i % 3, Math.floor(i / 3)]);

  // text_style(cfg): the sizes are shares of the standard 36 pt: size for text messages and film
  // lines, clockSize for the clock.
  const textStyle = (cfg) => ({
    size: Number(cfg.message_font_size || REF_PT) / REF_PT,
    clockSize: Number(cfg.clock_font_size || REF_PT) / REF_PT,
    family: cfg.message_font || "",
    bold: cfg.message_bold !== false,
    italic: !!cfg.message_italic,
  });
  const fontFor = (px, st) =>
    `${st.italic ? "italic " : ""}${st.bold ? "bold " : ""}${px}px ` +
    (st.family ? `"${st.family.replace(/"/g, "")}", ` : "") +
    '"Courier New", Courier, monospace';

  // fine_grid: the message's own grid for sizes under 36 pt: [c, cols, rows].
  function fineGrid(cols, rows, scale, px) {
    if (scale >= 1.0) return [1.0, cols, rows];
    const c = Math.max(scale, FINE_MIN_SCALE);
    const [w, h, cw, ch] = px;
    const fw = Math.max(FINE_MIN_CELL, Math.floor(cw * c + 0.5));
    const fh = Math.max(FINE_MIN_CELL, Math.floor(ch * c + 0.5));
    return [c, Math.floor(w / fw), Math.floor(h / fh)];
  }
  const fineCell = ([cw, ch], c) =>
    [cw, ch].map((v) => Math.max(FINE_MIN_CELL, Math.floor(v * c + 0.5)));

  function displayText(s) {
    let out = "";
    for (const ch of String(s).toUpperCase()) {
      const o = ch.codePointAt(0);
      if ((o >= 0x20 && o <= 0x7e) || (o >= 0xa0 && o <= 0x24f)) out += ch;
    }
    return out;
  }

  // The moment the clock shows; window.RAIN_NOW fixes it for the parity capture.
  const nowDate = () => (window.RAIN_NOW ? new Date(window.RAIN_NOW) : new Date());
  const uniform = ([lo, hi]) => lo + Math.random() * (hi - lo);

  // clock_lines: [[text, rows], ...] for the layout.
  function clockLines(layout, h24, d = nowDate()) {
    const day = DAYS[(d.getDay() + 6) % 7], month = MONTHS[d.getMonth()];
    const hh = h24 ? String(d.getHours()).padStart(2, "0") : String(d.getHours() % 12 || 12);
    const clock = hh + ":" + String(d.getMinutes()).padStart(2, "0");
    const rows = CLOCK_ROWS[layout] || CLOCK_ROWS.time_first;
    const date = d.getDate();
    let texts;
    if (layout === "stack") texts = [day, `${date} ${month} ${d.getFullYear()}`, clock];
    else if (layout === "two_lines") texts = [`${day.slice(0, 3)} ${date} ${month}`, clock];
    else if (layout === "one_line") texts = [`${day.slice(0, 3)} ${date} ${month} ${clock}`];
    else texts = [clock, `${day} ${date} ${month}`];
    return texts.map((t, i) => [t, rows[i]]);
  }

  function anchorOf(position) {
    const i = POSITIONS.indexOf(position) >= 0 ? POSITIONS.indexOf(position) : 2;
    return [i % 3, Math.floor(i / 3)];
  }

  // The main rain grid in render pixels: [cols, rows, cellW, cellH] (rain_message.main_grid, gpu).
  function mainGrid(w, h, dpi, glyphScale, cellScale, columns) {
    if (columns > 0) {
      const c = Math.max(4, Math.floor((w / columns) * glyphScale + 0.5));
      return [Math.floor(w / c), Math.floor(h / c), c, c];
    }
    const sc = dpi * glyphScale * cellScale;
    const cw = Math.floor(CELL_W * sc + 0.5);
    const ch = Math.floor(CELL_H * sc + 0.5);
    return [Math.floor(w / cw), Math.floor(h / ch), cw, ch];
  }

  let scratch = null;
  const ctx2d = (w, h) => {
    if (!scratch) scratch = document.createElement("canvas");
    scratch.width = Math.max(1, w);
    scratch.height = Math.max(1, h);
    const c = scratch.getContext("2d", { willReadFrequently: true });
    c.clearRect(0, 0, scratch.width, scratch.height);
    return c;
  };

  // Alpha bounding box of the canvas content: [left, top, right, bottom) or null.
  function inkRect(c) {
    const { width: w, height: h } = c.canvas;
    const a = c.getImageData(0, 0, w, h).data;
    let x0 = w, y0 = h, x1 = -1, y1 = -1;
    for (let y = 0; y < h; y++) {
      for (let x = 0; x < w; x++) {
        if (a[(y * w + x) * 4 + 3] > 0) {
          if (x < x0) x0 = x;
          if (x > x1) x1 = x;
          if (y < y0) y0 = y;
          if (y > y1) y1 = y;
        }
      }
    }
    return x1 < 0 ? null : [x0, y0, x1 + 1, y1 + 1];
  }

  const setFont = (c, px, st) => {
    c.font = fontFor(px, st);
    c.textBaseline = "alphabetic";
  };

  // _try_rows: mask (rows of Uint8 0/1) for the lines at nrows rows, or null.
  function tryRows(lines, nrows, st) {
    const px = (lines.length === 1 ? 8 : 4) * nrows;
    const probe = ctx2d(8, 8);
    setFont(probe, px, st);
    const ls = Math.ceil(px * 1.25);
    const widths = lines.map((l) => probe.measureText(l).width);
    const W = Math.ceil(Math.max(...widths)) + 8;
    const H = ls * lines.length + 8;
    const c = ctx2d(W, H);
    setFont(c, px, st);
    c.fillStyle = "#fff";
    c.textAlign = "center";
    const base = Math.round(px * 0.9);
    lines.forEach((l, i) => c.fillText(l, W / 2, 4 + i * ls + base));
    let ink = inkRect(c);
    if (!ink) return null;
    // Include the cap height of the first and last line, so a text without ascenders keeps its row.
    const cap = c.measureText("H");
    const capH = cap.actualBoundingBoxAscent || px * 0.7;
    const top = 4 + base - capH;
    const bottom = 4 + (lines.length - 1) * ls + base;
    ink = [ink[0], Math.min(ink[1], top), ink[2], Math.max(ink[3], bottom)];
    const iw = ink[2] - ink[0], ih = ink[3] - ink[1];
    if (iw <= 0 || ih <= 0) return null;
    const msgCols = Math.round(((iw / ih) * nrows * CELL_H) / CELL_W);
    if (msgCols < 1) return null;
    const full = srcCanvas(c, W, H); // the scratch canvas is reused (and cleared) next
    const small = ctx2d(msgCols, nrows);
    small.imageSmoothingEnabled = true;
    small.imageSmoothingQuality = "high";
    small.drawImage(full, ink[0], ink[1], iw, ih, 0, 0, msgCols, nrows);
    const data = small.getImageData(0, 0, msgCols, nrows).data;
    let max = 0;
    for (let i = 3; i < data.length; i += 4) max = Math.max(max, data[i]);
    if (max <= 0) return null;
    const mask = new Uint8Array(msgCols * nrows);
    let any = false;
    for (let i = 0; i < mask.length; i++) {
      if (data[i * 4 + 3] >= ALPHA_CUT * max) {
        mask[i] = 1;
        any = true;
      }
    }
    return any ? { mask, w: msgCols, h: nrows } : null;
  }

  function srcCanvas(c, W, H) {
    const copy = document.createElement("canvas");
    copy.width = W;
    copy.height = H;
    copy.getContext("2d").drawImage(c.canvas, 0, 0);
    return copy;
  }

  function split(text, nrows, st) {
    const c = ctx2d(8, 8);
    setFont(c, 4 * nrows, st);
    let best = null;
    for (let i = 0; i < text.length; i++) {
      if (text[i] !== " ") continue;
      const a = text.slice(0, i).trim(), b = text.slice(i + 1).trim();
      if (!a || !b) continue;
      const wide = Math.max(c.measureText(a).width, c.measureText(b).width);
      if (!best || wide < best[0]) best = [wide, [a, b]];
    }
    return best ? best[1] : null;
  }

  // _place: col0, row0 of a w x h block in the segment `anchor` of the 3 x 3 grid.
  function place(w, h, cols, rows, anchor) {
    const [ax, ay] = anchor;
    const c0 = ax === 0 ? 2 : ax === 2 ? cols - w - 2 : Math.floor((cols - w) / 2);
    const r0 = ay === 0 ? 2 : ay === 2 ? rows - h - 2 : Math.floor((rows - h) / 2);
    return { col0: Math.max(0, c0), row0: Math.max(0, r0) };
  }

  function segmentLimits(cols, rows, scale) {
    const segW = Math.floor(cols / 3), segH = Math.floor(rows / 3);
    const room = Math.min(Math.floor((segH - 2) * Math.max(1, scale)), rows - 4);
    const limit = Math.min(cols - MAX_COL_MARGIN, Math.floor(segW * 1.3 * Math.max(1, scale)));
    return [room, limit];
  }

  // _anchored_mask: one line as large as fits; else two lines; else tiny.
  function anchoredMask(text, cols, rows, anchor, st, canSplit) {
    const scale = st.size;
    const [room, limit] = segmentLimits(cols, rows, allow(st));
    const top = Math.min(room, Math.max(4, Math.round(13 * scale)));
    const spaced = canSplit && text.includes(" ");
    for (let n = top; n > 3; n--) {
      const got = tryRows([text], n, st);
      if (!got) return null;
      if (got.w <= limit && (n >= 6 || !spaced)) return { ...got, ...place(got.w, n, cols, rows, anchor) };
    }
    if (spaced) {
      for (let n = Math.min(room, Math.round(2 * top)); n > 9; n--) {
        const lines = split(text, n, st);
        if (!lines) break;
        const got = tryRows(lines, n, st);
        if (!got) return null;
        if (got.w <= limit) return { ...got, ...place(got.w, n, cols, rows, anchor) };
      }
      for (let n = 5; n > 3; n--) {
        const got = tryRows([text], n, st);
        if (got && got.w <= limit) return { ...got, ...place(got.w, n, cols, rows, anchor) };
      }
    }
    return null;
  }

  // message_mask at the standard size: {mask, w, h, col0, row0} or null. canSplit lets a long
  // text take two lines (the clock never does).
  function maskFor(text, cols, rows, anchor, st = DEFAULT_STYLE, canSplit = true) {
    const scale = st.size;
    text = displayText(text).trim();
    if (!text) return null;
    if (anchor) return anchoredMask(text, cols, rows, anchor, st, canSplit);
    const fit = cols - MAX_COL_MARGIN;
    let start = Math.min(
      Math.min(Math.max(Math.round(rows * 0.25 * allow(st)), 7), Math.max(7, Math.round(13 * scale))),
      rows - 4,
    );
    if (start >= 7) {
      for (let n = start; n > 6; n--) {
        const got = tryRows([text], n, st);
        if (!got) return null;
        if (got.w <= fit) return { ...got, col0: Math.floor((cols - got.w) / 2), row0: Math.floor((rows - n) / 2) };
      }
    }
    if (canSplit && text.includes(" ")) {
      start = Math.min(
        Math.min(Math.max(Math.round(rows * 0.5 * allow(st)), 15), Math.max(15, Math.round(27 * scale))),
        rows - 4,
      );
      if (start >= 15) {
        for (let n = start; n > 14; n--) {
          const lines = split(text, n, st);
          if (!lines) return null;
          const got = tryRows(lines, n, st);
          if (!got) return null;
          if (got.w <= fit) return { ...got, col0: Math.floor((cols - got.w) / 2), row0: Math.floor((rows - n) / 2) };
        }
      }
    }
    return null;
  }

  const sum = (a) => a.reduce((x, y) => x + y, 0);

  // _stack_mask: lines of different heights, centred on each other, in one segment.
  function stackMask(lines, cols, rows, anchor, st) {
    const scale = st.size;
    const [room] = segmentLimits(cols, rows, allow(st));
    const limit = Math.min(cols - MAX_COL_MARGIN, Math.floor(Math.floor(cols / 3) * STACK_WIDTH * allow(st)));
    const gap = 1;
    const total0 = sum(lines.map((l) => l[1])) + gap * (lines.length - 1);
    let f = Math.min(Math.max(1, scale), room / total0);
    let got, heights;
    for (;;) {
      heights = lines.map((l) => Math.max(4, Math.round(l[1] * f)));
      if (sum(heights) + gap * (lines.length - 1) <= room) {
        got = lines.map((l, i) => tryRows([l[0]], heights[i], st));
        if (got.some((g) => !g)) return null;
        if (Math.max(...got.map((g) => g.w)) <= limit) break;
      }
      if (heights.every((h) => h <= 4)) return null;
      f *= 0.92;
    }
    const width = Math.max(...got.map((g) => g.w));
    const height = sum(heights) + gap * (lines.length - 1);
    const mask = new Uint8Array(width * height);
    let y = 0;
    got.forEach((g, i) => {
      const x = Math.floor((width - g.w) / 2);
      for (let r = 0; r < g.h; r++) {
        for (let c = 0; c < g.w; c++) if (g.mask[r * g.w + c]) mask[(y + r) * width + x + c] = 1;
      }
      y += heights[i] + gap;
    });
    return { mask, w: width, h: height, ...place(width, height, cols, rows, anchor) };
  }

  // _lines_mask: one block of lines in a segment; all on one line when the stack will not fit.
  function linesMask(lines, cols, rows, anchor, st, canSplit) {
    if (lines.length > 1) {
      // the full day names first, then the short ones for a narrow screen, then one line
      const short = lines.map(([t, n]) => [t.split(" ").map((w) => (DAYS.includes(w) ? w.slice(0, 3) : w)).join(" "), n]);
      for (const tries of [lines, short]) {
        const got = stackMask(tries, cols, rows, anchor || [1, 1], st);
        if (got) return got;
      }
      return maskFor(lines.map((l) => l[0]).join(" "), cols, rows, anchor, st, false);
    }
    return maskFor(lines[0][0], cols, rows, anchor, st, canSplit);
  }

  const overlap = (a, b) =>
    a[0] < b[0] + b[2] && b[0] < a[0] + a[2] && a[1] < b[1] + b[3] && b[1] < a[1] + a[3];

  // compose: {got, placed}. A spec is a list of items: {kind: "fixed", lines, where: anchor} is
  // the clock, kept where it is; {kind: "free", lines, where: [anchors]} takes the first anchor
  // whose block stays EGG_MARGIN cells clear of every fixed block (null: the centre).
  function compose(spec, cols, rows, st, clockSt = st) {
    const parts = [], taken = [];
    let placed = 0;
    for (const item of spec) {
      if (item.kind !== "fixed") continue;
      const got = linesMask(item.lines, cols, rows, item.where, clockSt, false);
      if (got) {
        parts.push(got);
        taken.push([got.col0 - EGG_MARGIN, got.row0 - EGG_MARGIN, got.w + 2 * EGG_MARGIN, got.h + 2 * EGG_MARGIN]);
      }
    }
    for (const item of spec) {
      if (item.kind !== "free") continue;
      for (const anchor of item.where) {
        const got = linesMask(item.lines, cols, rows, anchor, st, true);
        if (!got) continue;
        if (taken.some((t) => overlap([got.col0, got.row0, got.w, got.h], t))) continue;
        parts.push(got);
        placed++;
        break;
      }
    }
    if (!parts.length) return { got: null, placed };
    const c0 = Math.min(...parts.map((p) => p.col0)), r0 = Math.min(...parts.map((p) => p.row0));
    const c1 = Math.max(...parts.map((p) => p.col0 + p.w)), r1 = Math.max(...parts.map((p) => p.row0 + p.h));
    const w = c1 - c0, h = r1 - r0;
    const mask = new Uint8Array(w * h);
    for (const p of parts) {
      for (let r = 0; r < p.h; r++) {
        for (let c = 0; c < p.w; c++) if (p.mask[r * p.w + c]) mask[(p.row0 - r0 + r) * w + p.col0 - c0 + c] = 1;
      }
    }
    return { got: { mask, w, h, col0: c0, row0: r0 }, placed };
  }

  // message_scale: the size share that picks the message grid (a stacked clock that would not fit
  // a segment of `rows` main rows takes the finer grid).
  function clockCap(size, heights, rows) {
    if (size >= 1.0 && heights.length > 1) {
      const total = sum(heights) + heights.length - 1;
      return Math.min(size, Math.max((Math.floor(rows / 3) - 2) / total, FINE_MIN_SCALE));
    }
    return size;
  }
  function messageScale(cfg, rows) {
    const st = textStyle(cfg);
    const sizes = [];
    if (["clock", "both", "clock_fixed"].includes(cfg.message)) {
      sizes.push(clockCap(st.clockSize, CLOCK_ROWS[cfg.clock_layout || "time_first"] || [], rows));
    }
    if (cfg.message === "text" || cfg.message === "both" || cfg.easter_egg) sizes.push(st.size);
    return sizes.length ? Math.min(...sizes) : st.size;
  }

  // message_layout: {c, got, placed}: the message on the grid it is drawn on (the main grid, or
  // the finer grid below 36 pt).
  function layout(spec, cols, rows, st, px, scale) {
    let freeSize = st.size;
    let clockSize = st.clockSize !== undefined ? st.clockSize : st.size;
    for (const item of spec) {
      if (item.kind === "fixed") clockSize = clockCap(clockSize, item.lines.map((l) => l[1]), rows);
    }
    if (scale === undefined) {
      const sizes = [];
      if (spec.some((i) => i.kind === "fixed")) sizes.push(clockSize);
      if (spec.some((i) => i.kind === "free")) sizes.push(freeSize);
      scale = sizes.length ? Math.min(...sizes) : freeSize;
    }
    const [c, fcols, frows] = fineGrid(cols, rows, scale, px);
    const freeAllow = Math.max(1, freeSize), clockAllow = Math.max(1, clockSize);
    if (c < 1.0) {
      // each item's letter height is its size over the grid's size; how far it may grow past its
      // segment still follows its own size
      freeSize /= scale;
      clockSize /= scale;
      cols = fcols;
      rows = frows;
    }
    return {
      c,
      ...compose(spec, cols, rows, { ...st, size: freeSize, allow: freeAllow }, { ...st, size: clockSize, allow: clockAllow }),
    };
  }

  // change_codes: merge the old and new masks into one code grid {codes, w, h, col0, row0}.
  function changeCodes(old, nw) {
    if (!nw) return null;
    if (!old) return { codes: nw.mask.map((v) => v * STABLE), w: nw.w, h: nw.h, col0: nw.col0, row0: nw.row0 };
    const c0 = Math.min(old.col0, nw.col0), r0 = Math.min(old.row0, nw.row0);
    const c1 = Math.max(old.col0 + old.w, nw.col0 + nw.w), r1 = Math.max(old.row0 + old.h, nw.row0 + nw.h);
    const w = c1 - c0, h = r1 - r0;
    const codes = new Uint8Array(w * h);
    const at = (m, x, y) => {
      const lx = x + c0 - m.col0, ly = y + r0 - m.row0;
      return lx >= 0 && ly >= 0 && lx < m.w && ly < m.h && m.mask[ly * m.w + lx] === 1;
    };
    for (let y = 0; y < h; y++) {
      for (let x = 0; x < w; x++) {
        const a = at(old, x, y), b = at(nw, x, y);
        codes[y * w + x] = a && b ? STABLE : b ? APPEAR : a ? VANISH : 0;
      }
    }
    return { codes, w, h, col0: c0, row0: r0 };
  }

  // position_candidates: the anchors a message may take, best first (message_position).
  function positionCandidates(position, avoid) {
    if (position === "random") {
      const key = (a) => (a ? a[0] + "," + a[1] : "n");
      const cands = SEGMENTS.filter((a) => key(a) !== key(avoid));
      for (let i = cands.length - 1; i > 0; i--) {
        const j = Math.floor(Math.random() * (i + 1));
        [cands[i], cands[j]] = [cands[j], cands[i]];
      }
      return cands;
    }
    if (position === "centre") return [null];
    return [anchorOf(position)];
  }

  // MessageSchedule: state(t, fit) is null or [spec, revealStart, hideStart, n]. fit(spec) says
  // whether the film line has a clear place on the screen.
  class Schedule {
    constructor(getCfg) {
      this.cfg = getCfg;
      this.cycles = {};
      this.last = null; // first anchor of the last message, so the next one moves
      this.egg = null; // the live film line: {item, start, n}
      this.eggCount = 0;
      this.eggNext = uniform(EGG_FIRST);
      this.fixed = null;
    }
    clockLines() {
      const cfg = this.cfg();
      return clockLines(cfg.clock_layout || "time_first", cfg.clock_24h);
    }
    cands() {
      const c = positionCandidates(this.cfg().message_position || "random", this.last);
      this.last = c[0];
      return c;
    }
    spec(n) {
      const cfg = this.cfg();
      if (!(n in this.cycles)) {
        let mode = cfg.message;
        if (mode === "both") mode = n % 2 === 0 ? "clock" : "text";
        const lines = mode === "clock" ? this.clockLines() : [[displayText(cfg.message_text), 0]];
        this.cycles = { [n]: [{ kind: "free", lines, where: this.cands() }] };
      }
      return this.cycles[n];
    }
    eggItem() {
      const phrases = D.phrases;
      const phrase = displayText(phrases[Math.floor(Math.random() * phrases.length)]);
      return { kind: "free", lines: [[phrase, 0]], where: this.cands() };
    }
    // Advance the film-line timeline: the live line or null. base: the items already shown; hold:
    // seconds it stays; window: [earliest, latest] start, or null.
    eggStep(t, fit, base, hold, window) {
      if (this.egg) {
        if (t < this.egg.start + hold) return this.egg;
        this.egg = null;
        this.eggNext = t + uniform(EGG_GAP);
      }
      if (!this.cfg().easter_egg || !D.phrases.length || t < this.eggNext) return null;
      if (window && !(window[0] <= t && t <= window[1])) return null;
      const item = this.eggItem();
      if (fit && !fit([...base, item])) {
        this.eggNext = t + EGG_RETRY;
        return null;
      }
      this.egg = { item, start: t, n: this.eggCount++ };
      return this.egg;
    }
    fixedState(t, fit) {
      if (t < REVEAL_AT) return null;
      const base = [{ kind: "fixed", lines: this.clockLines(), where: anchorOf(this.cfg().clock_position) }];
      const eg = this.eggStep(t, fit, base, EGG_HOLD_FIXED, null);
      const spec = eg ? [...base, eg.item] : base;
      const key = JSON.stringify(spec);
      if (!this.fixed || this.fixed[0] !== key) this.fixed = [key, t, this.fixed ? this.fixed[2] + 1 : 0, spec];
      return [this.fixed[3], this.fixed[1], 1.0e6, this.fixed[2]];
    }
    state(t, fit) {
      const mode = this.cfg().message;
      if (mode === "clock_fixed") return this.fixedState(t, fit);
      if (t < REVEAL_AT) return null;
      let window = null;
      if (mode !== "off") {
        const n = Math.floor((t - REVEAL_AT) / CYCLE);
        const start = REVEAL_AT + CYCLE * n;
        if (t < start + SHOW_FOR) return [this.spec(n), start, start + HIDE_AFTER, n];
        window = [start + SHOW_FOR + EGG_IDLE_PAD, start + CYCLE - EGG_LIFE - 0.5];
      }
      const eg = this.eggStep(t, fit, [], EGG_LIFE, window);
      if (!eg) return null;
      return [[eg.item], eg.start, eg.start + EGG_HIDE_AFTER, 1000000 + eg.n];
    }
  }

  // MessageLatch (rain offset is always 0 here: no live speed control). A message is a spec; two
  // are the same message when their JSON is.
  class Latch {
    constructor() {
      this.key = null;
      this.spec = null;
      this.previousText = null; // the spec before the last change of the always-up clock
      this.revealClock = 0;
      this.hideClock = 0;
      this.changeClock = -1;
      this.clockKey = null;
    }
    noteMessage(cycle, spec, fixed) {
      const json = JSON.stringify(spec);
      if (this.key && this.key[0] === cycle && this.key[1] === json) return false;
      this.previousText = fixed && this.key !== null && cycle > 0 ? this.spec : null;
      this.key = [cycle, json];
      this.spec = spec;
      return true;
    }
    updateClocks(cycle, spec, reveal, hide, t) {
      const k = cycle + "|" + JSON.stringify(spec);
      const isNew = this.clockKey !== k;
      const restart = isNew && this.previousText === null;
      if (isNew) {
        this.clockKey = k;
        if (this.previousText !== null) this.changeClock = reveal;
        else {
          this.revealClock = reveal;
          this.changeClock = -1;
        }
      }
      if (restart || t < hide) this.hideClock = hide >= NEVER_HIDE_AFTER ? -1 : hide;
    }
  }

  return {
    Schedule, Latch, mainGrid, layout, fineCell, textStyle, messageScale, changeCodes, anchorOf,
    CLOCK_GLITCH,
  };
})();
