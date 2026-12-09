// Pictures, Laid over the rain (image_mode classic) only: port of image_layer.ImageLayer's show
// (order, timing, the sweep from one picture to the next, the speed-up while one arrives or
// leaves) and its GPU upload. The analysis itself is src/analysis.js, run in a worker when the
// page may start one, else on the page between frames.
//
// Wallpaper Engine hands the page the folder's files through the image_dir directory property
// (fetchall: every file, subfolders included, with later additions and removals). In a plain
// browser ?pictures=a.jpg,b.png lists them instead.
"use strict";

const Pictures = (() => {
  const EXTENSIONS = [".jpg", ".jpeg", ".png", ".webp", ".bmp"]; // image_layer.IMAGE_EXTENSIONS
  const MAX_SIZE = 4096; // ImageLayer max_size: longest side the analysis sees
  const NO_DETECTION = 255; // surfaces.NO_DETECTION: the label map of a picture without one

  const isPicture = (name) => EXTENSIONS.some((e) => name.toLowerCase().endsWith(e));

  // The analysis worker, built from analysis.js's own source. null: run on the page instead.
  function startWorker() {
    try {
      const src =
        "(" + self.PictureAnalysisFactory.toString() + ")(self);\n" +
        "self.onmessage = (e) => {\n" +
        "  const j = e.data;\n" +
        "  try {\n" +
        "    const r = self.PictureAnalysis.analyse(j.pixels, j.w, j.h, 4, j.detail, j.cellPx, j.tune);\n" +
        "    self.postMessage({ id: j.id, r }, [r.texels.buffer, r.field.data.buffer]);\n" +
        "  } catch (err) { self.postMessage({ id: j.id, error: String(err) }); }\n" +
        "};\n";
      return new Worker(URL.createObjectURL(new Blob([src], { type: "text/javascript" })));
    } catch (e) {
      return null;
    }
  }

  // Decode a picture no bigger than MAX_SIZE on its long side -> { pixels (RGBA), w, h }.
  function decode(url) {
    return new Promise((resolve, reject) => {
      const img = new Image();
      img.onload = () => {
        try {
          const scale = Math.min(1, MAX_SIZE / Math.max(img.naturalWidth, img.naturalHeight));
          const w = Math.max(1, Math.round(img.naturalWidth * scale));
          const h = Math.max(1, Math.round(img.naturalHeight * scale));
          const canvas = document.createElement("canvas");
          canvas.width = w;
          canvas.height = h;
          const c = canvas.getContext("2d", { willReadFrequently: true });
          c.imageSmoothingQuality = "high";
          c.drawImage(img, 0, 0, w, h);
          resolve({ pixels: c.getImageData(0, 0, w, h).data, w, h });
        } catch (e) {
          reject(e);
        }
      };
      img.onerror = () => reject(new Error("cannot load " + url));
      img.src = url;
    });
  }

  class Show {
    // gl: the WebGL2 context; cfg: () => the current settings; tune: image_layer.TUNING
    constructor(gl, cfg, tune) {
      this.gl = gl;
      this.cfg = cfg;
      this.tune = tune;
      this.files = []; // URLs, in folder order
      this.worker = undefined;
      this.jobs = new Map(); // id -> { resolve, reject }
      this.nextId = 1;
      this.floatLinear = !!gl.getExtension("OES_texture_float_linear");
      this.aniso = gl.getExtension("EXT_texture_filter_anisotropic");
      this.noLabels = this.texture2d(1, 1, gl.RGBA8, gl.RGBA, gl.UNSIGNED_BYTE, new Uint8Array([NO_DETECTION, 0, 0, 0]), gl.NEAREST);
      this.cellPx = 0;
      this.reset();
    }

    // Forget the show (new settings or a new folder): pictures start again from the first.
    reset() {
      const c = this.cfg();
      this.period = Number(c.image_period) || this.tune.period;
      this.gap = Math.max(0, Number(c.image_gap) || 0);
      this.cycle = this.period + this.gap;
      this.shuffle = c.image_order === "shuffle";
      this.detail = Math.min(Math.max(Number(c.image_detail) || 0, 0), 1);
      this.rush = Math.max(1, Number(c.image_rush) || this.tune.boost);
      for (const pic of Object.keys(this.uploaded || {})) this.release(pic);
      this.uploaded = {}; // picture index -> { tex, field, size, vp, info }
      this.staged = {}; // picture index -> { result, step, tex, field }
      this.pending = null; // the picture being decoded and analysed
      this.bad = new Set();
      this.dead = false;
      this.number = -1;
      this.order = [];
      this.starts = [];
      this.startedAt = 0;
      this.end = -1;
      this.endedAt = 0;
      this.previousEnd = -1;
      this.lastState = null;
      this.t0 = null; // wall-clock origin: the show starts with the folder
    }

    get on() {
      return this.files.length > 0 && !this.dead;
    }

    // Wallpaper Engine's userDirectoryFilesAddedOrChanged: URL-encoded absolute paths.
    add(paths, prefix = "file:///") {
      const before = this.files.length;
      for (const p of paths) {
        const url = prefix + p;
        let name = p;
        try {
          name = decodeURIComponent(p);
        } catch (e) {
          // not URL-encoded after all: judge the name as it is
        }
        if (isPicture(name) && !this.files.includes(url)) this.files.push(url);
      }
      if (this.files.length !== before) this.changed();
    }

    remove(paths, prefix = "file:///") {
      const gone = new Set(paths.map((p) => prefix + p));
      const kept = this.files.filter((f) => !gone.has(f));
      if (kept.length === this.files.length) return;
      this.files = kept;
      this.changed();
    }

    clear() {
      if (!this.files.length) return;
      this.files = [];
      this.changed();
    }

    changed() {
      this.reset();
      if (this.onChange) this.onChange();
    }

    // ---- GPU -----------------------------------------------------------------------------

    texture2d(w, h, internal, format, type, data, filter) {
      const gl = this.gl;
      const t = gl.createTexture();
      gl.bindTexture(gl.TEXTURE_2D, t);
      gl.pixelStorei(gl.UNPACK_ALIGNMENT, 1);
      gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, false);
      gl.texImage2D(gl.TEXTURE_2D, 0, internal, w, h, 0, format, type, data);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, filter);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, filter);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
      return t;
    }

    release(pic) {
      const u = this.uploaded[pic];
      if (!u) return;
      this.gl.deleteTexture(u.tex);
      this.gl.deleteTexture(u.field);
      delete this.uploaded[pic];
    }

    // One step of a prepared picture's upload per frame, as ImageLayer._upload_step: the
    // picture, its mipmaps, then the depth field. True once done.
    uploadStep(pic) {
      const gl = this.gl;
      const s = this.staged[pic];
      const r = s.result;
      if (!s.tex) {
        // row 0 is the top, as the shaders sample (top-left origin)
        s.tex = this.texture2d(r.width, r.height, gl.RGBA8, gl.RGBA, gl.UNSIGNED_BYTE, r.texels, gl.LINEAR);
        return false;
      }
      if (!s.mips) {
        gl.bindTexture(gl.TEXTURE_2D, s.tex);
        gl.generateMipmap(gl.TEXTURE_2D);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR);
        if (this.aniso) {
          const most = gl.getParameter(this.aniso.MAX_TEXTURE_MAX_ANISOTROPY_EXT);
          gl.texParameterf(gl.TEXTURE_2D, this.aniso.TEXTURE_MAX_ANISOTROPY_EXT, Math.min(8, most));
        }
        s.mips = true;
        return false;
      }
      // The field tables are float. Linear filtering of 32-bit floats is an extension; without
      // it the tables go up as 16-bit floats, which always filter.
      const f = r.field;
      const n = f.width * f.height;
      const rgba = new Float32Array(n * 4);
      for (let i = 0; i < n; i++) {
        rgba[i * 4] = f.data[i * 3];
        rgba[i * 4 + 1] = f.data[i * 3 + 1];
        rgba[i * 4 + 2] = f.data[i * 3 + 2];
      }
      const field = this.texture2d(f.width, f.height, this.floatLinear ? gl.RGBA32F : gl.RGBA16F, gl.RGBA, gl.FLOAT, rgba, gl.LINEAR);
      this.uploaded[pic] = {
        tex: s.tex,
        field,
        size: [r.width, r.height],
        vp: r.vanishing,
        info: f.info,
      };
      delete this.staged[pic];
      return true;
    }

    // ---- preparation ---------------------------------------------------------------------

    analyse(pixels, w, h) {
      const job = { pixels, w, h, detail: this.detail, cellPx: this.cellPx, tune: this.tune };
      if (this.worker === undefined) this.worker = startWorker();
      if (this.worker) {
        return new Promise((resolve, reject) => {
          const id = this.nextId++;
          this.jobs.set(id, { resolve, reject });
          this.worker.onmessage = (e) => {
            const done = this.jobs.get(e.data.id);
            if (!done) return;
            this.jobs.delete(e.data.id);
            if (e.data.error) done.reject(new Error(e.data.error));
            else done.resolve(e.data.r);
          };
          this.worker.onerror = (e) => {
            // the worker could not run (a page that may not start one): on the page from now on
            e.preventDefault();
            this.worker.terminate();
            this.worker = null;
            this.jobs.delete(id);
            resolve(this.analyse(pixels, w, h));
          };
          // copied, not transferred: the page still has the pixels if the worker cannot run
          this.worker.postMessage({ id, ...job });
        });
      }
      return new Promise((resolve, reject) =>
        setTimeout(() => {
          try {
            resolve(PictureAnalysis.analyse(pixels, w, h, 4, job.detail, job.cellPx, job.tune));
          } catch (e) {
            reject(e);
          }
        }, 0),
      );
    }

    // Start preparing picture `pic` if nobody has (one at a time, as ImageLayer._want).
    want(pic) {
      if (pic in this.uploaded || pic in this.staged || this.bad.has(pic) || this.pending !== null) return;
      const files = this.files;
      this.pending = pic;
      decode(files[pic])
        .then(({ pixels, w, h }) => this.analyse(new Uint8Array(pixels.buffer), w, h))
        .then((result) => {
          if (files !== this.files) return; // the folder changed meanwhile
          this.staged[pic] = { result };
        })
        .catch((e) => {
          if (files !== this.files) return;
          console.warn("picture skipped:", files[pic], e);
          this.fail(pic);
        })
        .finally(() => {
          if (files === this.files && this.pending === pic) this.pending = null;
        });
    }

    // True once `pic` is on the GPU (one upload step per call).
    ready(pic) {
      if (pic in this.uploaded) return true;
      if (pic in this.staged) return this.uploadStep(pic);
      this.want(pic);
      return false;
    }

    fail(pic) {
      this.bad.add(pic);
      this.order = this.order.slice(0, this.number + 1);
      if (this.bad.size >= this.files.length) this.dead = true;
    }

    // Picture index of image `number`: in sequence, or shuffled a round at a time.
    pic(number) {
      let usable = [];
      for (let i = 0; i < this.files.length; i++) if (!this.bad.has(i)) usable.push(i);
      if (!usable.length) usable = [0];
      while (this.order.length <= number) {
        if (this.shuffle) {
          const round = usable.slice();
          for (let i = round.length - 1; i > 0; i--) {
            const j = Math.floor(Math.random() * (i + 1));
            [round[i], round[j]] = [round[j], round[i]];
          }
          if (round.length > 1 && this.order.length && round[0] === this.order[this.order.length - 1]) {
            [round[0], round[round.length - 1]] = [round[round.length - 1], round[0]];
          }
          this.order.push(...round);
        } else this.order.push(usable[this.order.length % usable.length]);
      }
      return this.order[number];
    }

    // ---- the show (ImageLayer.update) ----------------------------------------------------

    // Advance to wall-clock time `now` (seconds) and return the state
    // { mode, parity, start, previousStart, end, previousEnd } (mode 0: off).
    update(now, rainOffset) {
      const OFF = { mode: 0, parity: 0, start: 0, previousStart: 0, end: -1, previousEnd: -1 };
      if (!this.on) return OFF;
      if (this.t0 === null) this.t0 = now;
      const t = now - this.t0;
      if (t < this.tune.start) return OFF;
      const target = Math.floor((t - this.tune.start) / this.cycle);
      if (target > this.number) {
        if (!this.ready(this.pic(target))) return this.dead ? OFF : this.lastState || OFF;
        this.number = target;
        this.startedAt = t;
        const carry = this.gap <= 0 || this.end >= 0;
        this.previousEnd = this.gap > 0 ? this.end : -1;
        this.end = -1;
        this.starts = [now + rainOffset, ...(carry ? this.starts.slice(0, 1) : [])];
        const keep = new Set([this.pic(target), this.pic(Math.max(target - 1, 0)), this.pic(target + 1)]);
        for (const pic of Object.keys(this.uploaded)) if (!keep.has(Number(pic))) this.release(pic);
      }
      if (this.number < 0) return OFF;
      // the next picture is decoded while this one shows
      this.ready(this.pic(this.number + 1));
      if (this.gap > 0 && this.end < 0 && t >= this.startedAt + this.period) {
        // the rain takes the picture away, then rests until the next one
        this.end = now + rainOffset;
        this.endedAt = t;
      }
      const mode = this.starts.length === 2 ? 2 : 1;
      this.lastState = {
        mode,
        parity: this.number % 2,
        start: this.starts[0],
        previousStart: mode === 2 ? this.starts[1] : 0,
        end: this.end,
        previousEnd: mode === 2 ? this.previousEnd : -1,
      };
      return this.lastState;
    }

    // ImageLayer._boost_envelope: 0..1, how far into the speed-up of a picture arriving or
    // leaving wall-clock time `now` is.
    envelope(now) {
      const bt = this.tune.boost_time;
      if (this.number < 0 || bt <= 0 || this.t0 === null) return 0;
      const t = now - this.t0;
      let env = 0;
      for (const t0 of [this.startedAt, this.end >= 0 ? this.endedAt : -1e9]) {
        const x = t - t0;
        if (x >= 0 && x < bt) env = Math.max(env, Math.min(1, x / 0.4) * Math.min(1, (bt - x) / 1.0));
      }
      return env;
    }

    boostFactor(now) {
      return 1 + (this.rush - 1) * this.envelope(now);
    }

    boostDensity(now) {
      return 1 + this.tune.boost_density * (this.rush - 1) * this.envelope(now);
    }

    // [current, previous] picture of texture channels 0 and 1, swapped on odd images so each
    // picture keeps its channel while it sweeps (ImageLayer._channel_pictures).
    channels() {
      const number = Math.max(this.number, 0);
      const current = this.pic(number);
      let previous = number > 0 ? this.pic(number - 1) : current;
      if (!(previous in this.uploaded)) previous = current;
      return number % 2 === 0 ? [current, previous] : [previous, current];
    }

    // ImageLayer.detail_uniforms
    detailUniforms() {
      const tu = this.tune;
      const far = 1 + (tu.detail_far - 1) * this.detail;
      return [
        [tu.octave_near, tu.octave_mid * Math.sqrt(far), tu.octave_far * far],
        [5 + (tu.detail_min_px - 5) * this.detail, 0],
      ];
    }
  }

  return { Show, isPicture };
})();
