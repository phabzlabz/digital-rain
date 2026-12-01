// Port of digital_rain/rain_message.py: the time or a custom text formed by the rain.
// Hand-kept half of the saver/wallpaper pair (wallpaper/README.md). Differences: the mask is
// drawn with a canvas 2D font instead of pygame (an installed font is found by its family name).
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
  const DEFAULT_STYLE = { size: 1, family: "", bold: true, italic: false };

  // text_style(cfg): the size is a share of the standard 36 pt.
  const textStyle = (cfg) => ({
    size: Number(cfg.message_font_size || REF_PT) / REF_PT,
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

  function clockText(h24) {
    const d = new Date();
    const m = String(d.getMinutes()).padStart(2, "0");
    if (h24) return String(d.getHours()).padStart(2, "0") + ":" + m;
    return (d.getHours() % 12 || 12) + ":" + m;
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

  // message_mask at the standard size: {mask, w, h, col0, row0} or null.
  function maskFor(text, cols, rows, anchor, st = DEFAULT_STYLE) {
    const scale = st.size;
    text = displayText(text).trim();
    if (!text) return null;
    if (anchor) {
      const segW = Math.floor(cols / 3), segH = Math.floor(rows / 3);
      const room = Math.min(Math.floor((segH - 2) * Math.max(1, scale)), rows - 4);
      const top = Math.min(room, Math.max(4, Math.round(13 * scale)));
      const limit = Math.min(cols - MAX_COL_MARGIN, Math.floor(segW * 1.3 * Math.max(1, scale)));
      for (let n = top; n > 3; n--) {
        const got = tryRows([text], n, st);
        if (!got) return null;
        if (got.w <= limit) {
          const [ax, ay] = anchor;
          const c0 = ax === 0 ? 2 : ax === 2 ? cols - got.w - 2 : Math.floor((cols - got.w) / 2);
          const r0 = ay === 0 ? 2 : ay === 2 ? rows - n - 2 : Math.floor((rows - n) / 2);
          return { ...got, col0: Math.max(0, c0), row0: Math.max(0, r0) };
        }
      }
      return null;
    }
    const fit = cols - MAX_COL_MARGIN;
    let start = Math.min(
      Math.min(Math.max(Math.round(rows * 0.25 * scale), 7), Math.max(7, Math.round(13 * scale))),
      rows - 4,
    );
    if (start >= 7) {
      for (let n = start; n > 6; n--) {
        const got = tryRows([text], n, st);
        if (!got) return null;
        if (got.w <= fit) return { ...got, col0: Math.floor((cols - got.w) / 2), row0: Math.floor((rows - n) / 2) };
      }
    }
    if (text.includes(" ")) {
      start = Math.min(
        Math.min(Math.max(Math.round(rows * 0.5 * scale), 15), Math.max(15, Math.round(27 * scale))),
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

  // message_layout: {c, got} with got the mask on the grid it is drawn on (the main grid, or the
  // finer grid below 36 pt).
  function layout(text, cols, rows, anchor, st, px) {
    const [c, fcols, frows] = fineGrid(cols, rows, st.size, px);
    if (c < 1.0) return { c, got: maskFor(text, fcols, frows, anchor, { ...st, size: 1 }) };
    return { c, got: maskFor(text, cols, rows, anchor, st) };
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

  // MessageSchedule.state(t): null or [text, revealStart, hideStart, n].
  class Schedule {
    constructor(getCfg) {
      this.cfg = getCfg;
      this.texts = {};
      this.fixed = null;
    }
    text(n) {
      const cfg = this.cfg();
      if (!(n in this.texts)) {
        let mode = cfg.message;
        if (mode === "both") mode = n % 2 === 0 ? "clock" : "text";
        const txt = mode === "clock" ? clockText(cfg.clock_24h) : displayText(cfg.message_text);
        this.texts = { [n]: txt };
      }
      return this.texts[n];
    }
    fixedState(t) {
      if (t < REVEAL_AT) return null;
      const txt = clockText(this.cfg().clock_24h);
      if (!this.fixed || this.fixed[0] !== txt) this.fixed = [txt, t, this.fixed ? this.fixed[2] + 1 : 0];
      return [txt, this.fixed[1], 1.0e6, this.fixed[2]];
    }
    state(t) {
      const mode = this.cfg().message;
      if (mode === "clock_fixed") return this.fixedState(t);
      if (mode === "off" || t < REVEAL_AT) return null;
      const n = Math.floor((t - REVEAL_AT) / CYCLE);
      const start = REVEAL_AT + CYCLE * n;
      if (t >= start + SHOW_FOR) return null;
      return [this.text(n), start, start + HIDE_AFTER, n];
    }
  }

  // MessageLatch (rain offset is always 0 here: no live speed control).
  class Latch {
    constructor() {
      this.key = null;
      this.previousText = null;
      this.revealClock = 0;
      this.hideClock = 0;
      this.changeClock = -1;
      this.clockKey = null;
    }
    noteMessage(cycle, text, fixed) {
      if (this.key && this.key[0] === cycle && this.key[1] === text) return false;
      this.previousText = fixed && this.key !== null && cycle > 0 ? this.key[1] : null;
      this.key = [cycle, text];
      return true;
    }
    updateClocks(cycle, text, reveal, hide, t) {
      const k = cycle + "|" + text;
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

  return { Schedule, Latch, mainGrid, layout, fineCell, textStyle, changeCodes, anchorOf, CLOCK_GLITCH };
})();
