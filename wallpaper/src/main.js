// Page glue: settings (Wallpaper Engine properties, or the defaults in a plain browser), the
// canvas size and the frame loop.
"use strict";

(() => {
  const canvas = document.getElementById("c");
  const errBox = document.getElementById("err");
  const fail = (e) => {
    errBox.dataset.err = "1";
    errBox.style.color = "#f66";
    errBox.textContent = String((e && e.stack) || (e && e.message) || e);
    console.error(e);
  };

  const cfg = { ...window.RAIN_BUNDLE.data.defaults };
  let rain = null;
  let dirty = true;
  let t0 = performance.now();

  // Wallpaper Engine calls this with only the properties that changed.
  window.wallpaperPropertyListener = {
    applyUserProperties(props) {
      for (const [key, p] of Object.entries(props)) {
        if (key in cfg && p.value !== undefined) cfg[key] = p.value;
      }
      dirty = true;
    },
  };

  // A plain browser can set properties through the address bar for testing: ?speed=1.5&preset=reloaded
  const params = new URLSearchParams(location.search);
  if (params.has("now")) window.RAIN_NOW = params.get("now"); // fixes the clock, for the parity capture
  for (const [key, raw] of params) {
    if (!(key in cfg)) continue;
    const cur = cfg[key];
    cfg[key] = typeof cur === "number" ? Number(raw) : typeof cur === "boolean" ? raw === "1" : raw;
  }

  function resize() {
    const dpr = window.devicePixelRatio || 1;
    const w = Math.max(2, Math.floor(window.innerWidth * dpr));
    const h = Math.max(2, Math.floor(window.innerHeight * dpr));
    if (canvas.width !== w || canvas.height !== h) {
      canvas.width = w;
      canvas.height = h;
      dirty = true;
    }
  }
  window.addEventListener("resize", resize);

  // Status text for the first 20 seconds (or always with ?debug), so a black wallpaper says why.
  const debug = /[?&]debug/.test(location.search);
  const status = (extra) => {
    if (!debug && performance.now() - t0 > 20000) {
      if (!errBox.dataset.err) errBox.textContent = "";
      return;
    }
    const gl = rain && rain.gl;
    const info = gl && gl.getExtension("WEBGL_debug_renderer_info");
    errBox.style.color = errBox.dataset.err ? "#f66" : "#6f6";
    if (errBox.dataset.err) return;
    errBox.textContent =
      "Digital Rain  frame " + (rain ? rain.frame : "-") + "  canvas " + canvas.width + "x" + canvas.height +
      "  window " + window.innerWidth + "x" + window.innerHeight +
      "\n" + (info ? gl.getParameter(info.UNMASKED_RENDERER_WEBGL) : "no gl") +
      "\nGL error " + (gl ? gl.getError() : "-") + "  look " + cfg.preset + "  first frame " + window.firstFrameMs + " ms" + (extra || "");
  };

  // Parity capture (wallpaper/parity.py): render the saver's golden frame (the same size, time and
  // three-frame run-up as tools/checks/frame_harness.py gpu_frames) once and POST it as a PNG.
  // ?golden=film_1999&size=1024x576&t=5&glyph_scale=1&run=0 on the page's own origin.
  function golden() {
    const [w, h] = (params.get("size") || "1024x576").split("x").map(Number);
    const t = Number(params.get("t") || 5);
    canvas.width = w;
    canvas.height = h;
    rain.run = Number(params.get("run") || 0);
    rain.configure(cfg);
    // runup: seconds of frames before t, for a message that needs time to form
    const runup = Math.round(Number(params.get("runup") || 0) * 60);
    for (let j = runup + 2; j >= 0; j--) {
      const tt = t - j / 60;
      rain.frame = Math.round(tt * 60);
      rain.render(tt);
    }
    canvas.toBlob((blob) => {
      fetch("/save?name=" + encodeURIComponent(params.get("golden")), { method: "POST", body: blob })
        .then(() => (errBox.textContent = "golden saved"))
        .catch(fail);
    }, "image/png");
  }

  function frame() {
    requestAnimationFrame(frame);
    try {
      resize();
      if (dirty) {
        rain.configure(cfg);
        dirty = false;
      }
      const t = (performance.now() - t0) / 1000;
      rain.render(t);
      if (!window.firstFrameMs) window.firstFrameMs = Math.round(performance.now());
      status();
    } catch (e) {
      fail(e);
    }
  }

  try {
    resize();
    rain = window.rain = new Rain(canvas, cfg); // window.rain: for debugging in a browser
    errBox.textContent = "Digital Rain: loading glyphs...";
    rain.ready.then(() => (params.has("golden") ? golden() : requestAnimationFrame(frame))).catch(fail);
  } catch (e) {
    fail(e);
  }
})();
