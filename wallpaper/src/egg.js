// Port of digital_rain/easter_egg.py (timing) and GLRenderer._draw_egg (look): the occasional
// typed film message. Drawn on a 2D canvas over the GL canvas, not in the shader. Hand-kept half
// of the saver/wallpaper pair (wallpaper/README.md).
"use strict";

const Egg = (() => {
  const PHRASES = window.RAIN_BUNDLE.data.phrases;
  const FIRST_DELAY = [12.0, 25.0];
  const GAP = [45.0, 90.0];
  const TYPE_SPEED = 0.11;
  const HOLD = 2.8;
  const FADE = 1.2;
  const uniform = ([a, b]) => a + Math.random() * (b - a);

  class Timer {
    constructor() {
      this.nextStart = uniform(FIRST_DELAY);
      this.phrase = "";
      this.start = null;
    }
    // -> [text, shown, alpha, cursor] or null
    update(t) {
      if (this.start === null) {
        if (t < this.nextStart) return null;
        this.start = t;
        this.phrase = PHRASES[Math.floor(Math.random() * PHRASES.length)];
      }
      const age = t - this.start;
      const n = this.phrase.length;
      const typeTime = n * TYPE_SPEED;
      let shown, alpha;
      if (age < typeTime) [shown, alpha] = [Math.floor(age / TYPE_SPEED) + 1, 1.0];
      else if (age < typeTime + HOLD) [shown, alpha] = [n, 1.0];
      else if (age < typeTime + HOLD + FADE) [shown, alpha] = [n, 1.0 - (age - typeTime - HOLD) / FADE];
      else {
        this.start = null;
        this.nextStart = t + uniform(GAP);
        return null;
      }
      return [this.phrase, Math.min(shown, n), alpha, Math.floor(age * 2.2) % 2 === 0];
    }
  }

  class Overlay {
    constructor(canvas) {
      this.canvas = canvas;
      this.c = canvas.getContext("2d");
      this.timer = new Timer();
      this.dirty = false;
    }
    // size: canvas pixels; look and dpi as in Rain; enabled: easter_egg on and message off.
    draw(t, [W, H], dpi, look, enabled) {
      const state = enabled ? this.timer.update(t) : null;
      if (!state && !this.dirty) return;
      const c = this.c;
      if (this.canvas.width !== W || this.canvas.height !== H) {
        this.canvas.width = W;
        this.canvas.height = H;
      }
      c.clearRect(0, 0, W, H);
      this.dirty = false;
      if (!state) return;
      this.dirty = true;
      const [text, shown, alpha, cursor] = state;
      const height = Math.max(8, Math.floor(H * 0.05 * Math.sqrt(dpi)));
      const x = W * 0.10, y = H * 0.42;
      c.font = `bold ${height}px "Courier New", Courier, monospace`;
      c.textBaseline = "top";
      const tw = c.measureText(text).width;
      const th = height * 1.15;
      const pad = height * 0.6;
      c.fillStyle = `rgba(0,0,0,${0.88 * alpha})`;
      c.fillRect(x - pad, y - pad * 0.6, tw + pad * 2 + height, th + pad * 1.2);
      const rgb = look.film ? [230, 0, 0] : look.head.map(Math.round);
      c.fillStyle = `rgba(${rgb[0]},${rgb[1]},${rgb[2]},${alpha})`;
      c.fillText(text.slice(0, shown), x, y);
      if (cursor && alpha > 0) {
        const cw = tw / text.length;
        const cur = look.film ? [179 * alpha, 0, 0] : look.base.map((v) => Math.round(v * alpha));
        c.fillStyle = `rgb(${cur[0]},${cur[1]},${cur[2]})`;
        c.fillRect(x + cw * shown, y + th * 0.12, cw * 0.8, th * 0.76);
      }
    }
  }

  return { Overlay };
})();
