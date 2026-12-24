// Port of the pass structure of digital_rain/gl_renderer.py for one monitor (no HDR, no FSR, and
// pictures Laid over the rain only): [reveal cache ->] scene -> bloom -> final, to the canvas.
// Uniform planning below mirrors _scene_plan, _final_plan and _frame_scene_uniforms; keep it
// in step with the Python (wallpaper/README.md).
"use strict";

class Rain {
  constructor(canvas, settings) {
    const B = window.RAIN_BUNDLE;
    this.B = B;
    this.D = B.data;
    this.canvas = canvas;
    const gl = (this.gl = canvas.getContext("webgl2", {
      alpha: false,
      antialias: false,
      depth: false,
      stencil: false,
      powerPreference: "high-performance",
    }));
    if (!gl) throw new Error("WebGL2 is not available");
    this.aniso = gl.getExtension("EXT_texture_filter_anisotropic");
    // the reveal cache is a float render target; without this extension there are no pictures
    this.floatTargets = !!gl.getExtension("EXT_color_buffer_float");
    this.rainOff = 0; // rain clock minus wall clock: the speed-up while a picture comes and goes
    this.lastT = null;
    this.cfg = settings;
    this.pictures = new Pictures.Show(gl, () => this.cfg, B.data.image_tuning);
    this.run = (Math.random() * 0xffffffff) >>> 0 || 1;
    this.frame = 0;
    this.programs = {};
    this.sceneCache = {};
    for (const [key, frag] of [
      ["down", "down.frag"],
      ["blur", "blur.frag"],
      ["final", "final.frag"],
    ]) {
      this.programs[key] = this.program(B.shaders["fullscreen.vert"], B.shaders[frag], key);
    }
    gl.bindVertexArray(gl.createVertexArray()); // attribute-less draws need one bound
    this.dummy = this.texture(1, 1, new Uint8Array([0, 0, 0, 255]));
    this.atlasTex = {};
    this.ready = Promise.all(
      Object.entries({
        classic: B.atlas_images.classic,
        fill: B.atlas_images.classic_fill,
        resurrections: B.atlas_images.resurrections,
      }).map(([key, url]) => this.loadAtlas(url).then((t) => (this.atlasTex[key] = t))),
    );
  }

  // ---- GL helpers -------------------------------------------------------------------------

  program(vs, fs, label) {
    const gl = this.gl;
    const compile = (type, src) => {
      const sh = gl.createShader(type);
      gl.shaderSource(sh, src);
      gl.compileShader(sh);
      if (!gl.getShaderParameter(sh, gl.COMPILE_STATUS)) {
        throw new Error(label + " shader: " + gl.getShaderInfoLog(sh));
      }
      return sh;
    };
    const p = gl.createProgram();
    gl.attachShader(p, compile(gl.VERTEX_SHADER, vs));
    gl.attachShader(p, compile(gl.FRAGMENT_SHADER, fs));
    gl.linkProgram(p);
    if (!gl.getProgramParameter(p, gl.LINK_STATUS)) {
      throw new Error(label + " link: " + gl.getProgramInfoLog(p));
    }
    const info = {};
    const n = gl.getProgramParameter(p, gl.ACTIVE_UNIFORMS);
    for (let i = 0; i < n; i++) {
      const u = gl.getActiveUniform(p, i);
      const name = u.name.replace(/\[0\]$/, "");
      info[name] = { loc: gl.getUniformLocation(p, u.name), type: u.type, size: u.size };
    }
    return { p, info };
  }

  // Set a uniform by name; unknown names (optimised out) are ignored, as in the saver.
  set(prog, name, v) {
    const u = prog.info[name];
    if (!u) return;
    const gl = this.gl;
    const arr = Array.isArray(v) || ArrayBuffer.isView(v);
    switch (u.type) {
      case gl.FLOAT:
        return arr ? gl.uniform1fv(u.loc, v) : gl.uniform1f(u.loc, v);
      case gl.FLOAT_VEC2:
        return gl.uniform2fv(u.loc, v);
      case gl.FLOAT_VEC3:
        return gl.uniform3fv(u.loc, v);
      case gl.FLOAT_VEC4:
        return gl.uniform4fv(u.loc, v);
      case gl.UNSIGNED_INT:
        return gl.uniform1ui(u.loc, v);
      default: // INT, BOOL, samplers
        return arr ? gl.uniform1iv(u.loc, v) : gl.uniform1i(u.loc, v);
    }
  }

  // The scene shader with the settings that only change on a property edit fixed as constants.
  // ANGLE compiles through HLSL, where the unused branches cost seconds: the film look alone
  // compiles in about 0.6 s, the general shader in 2 to 3 s. Variants are cached by their
  // constants; set() ignores a uniform that is now a constant.
  sceneVariant(consts) {
    const key = JSON.stringify(consts);
    if (this.sceneCache[key]) return this.sceneCache[key];
    let src = this.B.shaders["scene.frag"];
    for (const [name, [type, value]] of Object.entries(consts)) {
      const re = new RegExp(`^\\s*uniform\\s+${type}\\s+${name}\\s*;.*$`, "m");
      if (!re.test(src)) throw new Error("scene.frag has no uniform " + type + " " + name);
      src = src.replace(re, "const " + type + " " + name + " = " + value + ";");
    }
    return (this.sceneCache[key] = this.program(this.B.shaders["fullscreen.vert"], src, "scene"));
  }

  apply(prog, values) {
    for (const [k, v] of Object.entries(values)) this.set(prog, k, v);
  }

  texture(w, h, data, opts = {}) {
    const gl = this.gl;
    const t = gl.createTexture();
    gl.bindTexture(gl.TEXTURE_2D, t);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA8, w, h, 0, gl.RGBA, gl.UNSIGNED_BYTE, data);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    return t;
  }

  loadAtlas(url) {
    return new Promise((resolve, reject) => {
      const img = new Image();
      img.onload = () => {
        const gl = this.gl;
        const t = gl.createTexture();
        gl.bindTexture(gl.TEXTURE_2D, t);
        gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, false); // row 0 is GL row 0, as in the saver
        gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, false);
        gl.pixelStorei(gl.UNPACK_COLORSPACE_CONVERSION_WEBGL, gl.NONE);
        gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA8, gl.RGBA, gl.UNSIGNED_BYTE, img);
        gl.generateMipmap(gl.TEXTURE_2D);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
        if (this.aniso) {
          gl.texParameterf(gl.TEXTURE_2D, this.aniso.TEXTURE_MAX_ANISOTROPY_EXT, 4);
        }
        resolve(t);
      };
      img.onerror = () => reject(new Error("cannot load " + url));
      img.src = url;
    });
  }

  target(w, h, float = false) {
    const gl = this.gl;
    w = Math.max(1, w);
    h = Math.max(1, h);
    let tex;
    if (float) {
      tex = gl.createTexture();
      gl.bindTexture(gl.TEXTURE_2D, tex);
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA32F, w, h, 0, gl.RGBA, gl.FLOAT, null);
      for (const [k, v] of [
        [gl.TEXTURE_MIN_FILTER, gl.NEAREST],
        [gl.TEXTURE_MAG_FILTER, gl.NEAREST],
        [gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE],
        [gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE],
      ]) gl.texParameteri(gl.TEXTURE_2D, k, v);
    } else tex = this.texture(w, h, null);
    const fbo = gl.createFramebuffer();
    gl.bindFramebuffer(gl.FRAMEBUFFER, fbo);
    gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, tex, 0);
    return { tex, fbo, w, h };
  }

  bind(unit, tex) {
    const gl = this.gl;
    gl.activeTexture(gl.TEXTURE0 + unit);
    gl.bindTexture(gl.TEXTURE_2D, tex);
  }

  // ---- settings and layout ----------------------------------------------------------------

  // Build everything that depends on the settings or the canvas size. Called again when a
  // property or the size changes.
  configure(cfg) {
    this.cfg = cfg;
    const gl = this.gl;
    const D = this.D;
    const W = this.canvas.width;
    const H = this.canvas.height;
    this.size = [W, H];
    this.look = Looks.resolve(cfg);
    this.layers = Looks.activeLayers(cfg, this.look).slice(0, D.max_layers);
    // The scene and bloom render at k of the canvas size and are stretched by the final pass.
    // Glyphs keep their on-screen size (dpi scales with k) and lose sharpness instead.
    const k = Math.min(1, Math.max(0.25, Number(cfg.render_scale) || 1));
    const RW = Math.max(2, Math.round(W * k));
    const RH = Math.max(2, Math.round(H * k));
    this.k = k;
    this.rsize = [RW, RH];
    // Glyph size follows the display scaling, as in the saver (the Windows scale there): 1 on an
    // unscaled display of any resolution. It no longer grows with the height, which made the
    // glyphs a third larger than the saver's on a 3440 x 1440 screen.
    this.dpi = Math.max(1, Number(window.devicePixelRatio) || 1);

    this.freeTargets();
    this.sceneT = this.target(RW, RH);
    // Pictures, Laid over the rain: film looks falling down only, as in the saver (the shader's
    // classic picture path needs u_film 1 and u_dirmode 0).
    this.picturesOn =
      this.pictures.on && this.floatTargets && !!this.look.film && (this.look.direction || "down") === "down";
    this.pictures.reset();
    this.rainOff = 0;
    this.revT = null;
    if (this.picturesOn) {
      // GLRenderer._build_reveal_cache: one RGBA32F texel per main-layer cell, two cells of margin
      const [cols, rows, , ch] = this.revGrid();
      this.revRows = rows + 2;
      this.revT = this.target(cols + 2, rows + 2, true);
      this.pictures.cellPx = ch; // ImageLayer.cell_px: the rain cell height in render pixels
    }
    this.q = [
      this.target(RW >> 2, RH >> 2),
      this.target(RW >> 2, RH >> 2),
      this.target(RW >> 4, RH >> 4),
      this.target(RW >> 4, RH >> 4),
    ];
    this.pyr = D.pyramid_levels.map((lv) => [
      this.target(RW >> lv, RH >> lv),
      this.target(RW >> lv, RH >> lv),
    ]);
    this.sceneKey = null; // the cached scene is gone
    this.msg = new Message.Schedule(() => this.cfg);
    this.msgLatch = new Message.Latch();
    this.msgBoxes = null;
    if (this.msgTex) gl.deleteTexture(this.msgTex);
    this.msgTex = null;

    this.setStatic();
  }

  freeTargets() {
    const gl = this.gl;
    const all = [this.sceneT, this.revT, ...(this.q || []), ...(this.pyr || []).flat()];
    for (const t of all) {
      if (!t) continue;
      gl.deleteTexture(t.tex);
      gl.deleteFramebuffer(t.fbo);
    }
  }

  setStatic() {
    const D = this.D;
    const look = this.look;
    const cfg = this.cfg;
    const [W, H] = this.size;
    const final = this.programs.final;
    const gl = this.gl;

    const resurrections = look.glyph_set !== "classic";
    const stretched = !resurrections && look.ink_fill != null;
    this.atlasInfo = resurrections
      ? D.atlases.resurrections
      : stretched
        ? D.atlases.fill
        : D.atlases.classic;
    const ainfo = D.atlases.classic;

    const slicesOn = !!(cfg.depth && look.depth_slices);
    const msgOff = cfg.message === "off" && !cfg.easter_egg; // film lines use the message path too
    const scene = (this.programs.scene = this.sceneVariant({
      u_nmon: ["int", 1],
      ...(msgOff ? { u_msg_on: ["int", 0] } : {}), // the message path costs compile time
      // and so does the picture path: compiled in only while there are pictures to show
      ...(this.picturesOn ? {} : { u_img_on: ["int", 0], u_rev_pass: ["int", 0] }),

      u_film: ["int", look.film ? 1 : 0],
      u_set: ["int", resurrections ? 1 : stretched ? 2 : 0],
      u_dirmode: ["int", { down: 0, sideways: 1, diagonal: 2 }[look.direction] || 0],
      u_slices: ["float", slicesOn ? "1.0" : "0.0"],
      u_glint: ["float", resurrections ? Number(look.glint_gain).toFixed(6) : "0.0"],
    }));
    gl.useProgram(scene.p);
    const [RW, RH] = this.rsize;
    const mons = new Float32Array(D.max_mon * 4); // final pass: canvas pixels
    mons.set([0, 0, W, H]);
    const smons = new Float32Array(D.max_mon * 4); // scene pass: render pixels
    smons.set([0, 0, RW, RH]);
    const dpi = new Float32Array(D.max_mon).fill(1); // final: dot pitch per canvas pixel
    dpi[0] = this.dpi;
    const sdpi = new Float32Array(D.max_mon).fill(1); // scene: glyph size in render pixels
    sdpi[0] = this.dpi * this.k;
    this.apply(scene, {
      u_res: [RW, RH],
      u_nmon: 1,
      u_mon: smons,
      u_dpi: sdpi,
      u_dirmode: { down: 0, sideways: 1, diagonal: 2 }[look.direction] || 0,
      u_run: this.run,
      u_atlas: 0,
      u_atl: ainfo.slice(0, 4),
      u_atlas2: 4,
      u_atlas3: 5,
      u_atl2: D.atlases.resurrections.slice(0, 4),
      u_msg: 3,
      u_img0: 6,
      u_img1: 7,
      u_imgf0: 8,
      u_imgf1: 9,
      u_surf0: 10,
      u_surf1: 11,
      u_rev: 12,
      u_rev_pass: 0,
      u_rev_rh: this.picturesOn ? this.revRows : 1,
      u_msg_keep: cfg.message === "clock_fixed" && cfg.clock_over_pictures ? 1 : 0,
      u_msg_on: 0,
      u_msg_new: 1,
      u_msg_hold: D.msg_hold,
      u_msg_lay: new Int32Array(D.max_mon).fill(0).map((_, i) => (i === 0 && cfg.depth ? 1 : 0)),
      u_img_on: 0,
      u_live_density: 1.0,
      u_dens_boost: 1.0,
    });

    // _scene_plan
    const lay0 = new Float32Array(D.max_layers * 4);
    const lay1 = new Float32Array(D.max_layers * 4);
    this.layers.forEach((l, j) => {
      lay0.set([l.scale, l.dim, l.speed, l.density], j * 4);
      lay1.set([l.trail, l.soft, 0, 0], j * 4);
    });
    const [period, sequential, sync] = look.cycle;
    const cluster = look.cluster || [8.0, 0.0];
    const slices = !!(cfg.depth && look.depth_slices);
    const atlasInfo = resurrections ? D.atlases.resurrections : ainfo;
    this.apply(scene, {
      u_nlay: this.layers.length,
      u_lay0: lay0,
      u_lay1: lay1,
      u_base: look.base.map((c) => c / 255),
      u_head: look.head.map((c) => c / 255),
      u_falloff: look.falloff,
      u_gscale: cfg.glyph_scale * look.cell_scale,
      u_film: look.film ? 1 : 0,
      u_speed: look.speed,
      u_saw: [look.tooth, look.contrast, look.bias, look.flat],
      u_lead: look.lead_ratio,
      u_cycle: [period, sequential, sync, 0],
      u_rip_lay: cfg.depth ? 1 : 0,
      u_gamma: look.gamma,
      // pictures, per look (looks.NEUTRAL in the saver explains the keys)
      u_img_look: look.picture_tone || [1.0, 1.0],
      u_img_pcell: cfg.glyph_scale * (look.picture_cell_scale || 0.0),
      u_img_pset: !resurrections && look.picture_ink_fill != null ? 2 : 0,
      u_exit_hold: look.exit_hold,
      u_lanes: look.lanes,
      u_clus: [cluster[0], cluster[1]],
      u_defocus: look.defocus,
      u_set: resurrections ? 1 : stretched ? 2 : 0,
      u_nglyph: atlasInfo[4],
      u_cols: look.columns,
      u_glint: resurrections ? look.glint_gain : 0.0,
      u_slices: slices ? 1.0 : 0.0,
      u_pjit: slices ? look.depth_jitter : 0.0,
    });

    if (this.picturesOn) this.setPictureStatic(scene);

    // _final_plan
    gl.useProgram(final.p);
    const bloom = look.bloom;
    const dots = look.ink_dots || D.no_ink_dots;
    const pal = new Float32Array(D.palette_stops * 4);
    look.palette.slice(0, D.palette_stops).forEach(([pos, rgb], i) => pal.set([...rgb, pos], i * 4));
    this.apply(final, {
      u_res: [W, H],
      u_nmon: 1,
      u_mon: mons,
      u_ddpi: dpi,
      u_scene: 0,
      u_bloom1: 1,
      u_bloom2: 2,
      u_pyr1: 3,
      u_pyr2: 4,
      u_pyr3: 5,
      u_pyr4: 6,
      u_img0: 7,
      u_img1: 8,
      u_imgrev: 9,
      u_img_on: 0,
      u_vig: look.vignette,
      u_g1: bloom * 0.55,
      u_g2: bloom * 0.9,
      u_scan: look.scanlines,
      u_film: look.film ? 1 : 0,
      u_pal: pal,
      u_npal: Math.min(look.palette.length, D.palette_stops),
      u_cursor: look.cursor,
      u_grain: look.grain,
      u_toe: look.toe,
      u_pyr_on: look.pyramid ? 1 : 0,
      u_wr: look.glow_r.map((w) => bloom * w),
      u_wrp: (look.picture_glow || look.glow_r).map((w) => bloom * w),
      u_pic_glow: 0,
      u_wg: look.glow_g.map((w) => bloom * w),
      u_lcore: look.lead_core,
      u_lglow: look.lead_glow,
      u_lcap: look.lead_cap,
      u_grain_ink: look.grain_ink,
      u_ink_in_final: 1,
      u_dots: dots,
    });
    this.apply(this.programs.down, { u_tex: 0 });
    this.apply(this.programs.blur, { u_tex: 0 });
    this.bloomOn = look.bloom > 0;
  }

  // GLRenderer._init_image_static, the scene part: picture uniforms that never change.
  setPictureStatic(scene) {
    const tu = this.D.image_tuning;
    const [octaves, thinnest] = this.pictures.detailUniforms();
    this.apply(scene, {
      u_img_oct: octaves,
      u_img_detail: thinnest,
      u_img_lv: [tu.black_point, tu.level_gain, tu.edge_gain],
      u_img_dim: tu.dim,
      u_img_surf: [tu.surface_level, tu.surface_floor, tu.surface_edge],
      u_img_sdens: [tu.surface_density_low, tu.surface_density_high],
      u_img_sopen: [tu.open_edge_low, tu.open_edge_high, tu.water_edge],
      u_img_depthbias: tu.depth_bias,
      u_img_orient: tu.orient,
      u_img_persp: [tu.persp_on, tu.persp_reference, tu.persp_near],
      u_img_tone: tu.tone,
      u_img_settle: [tu.settle_rows, tu.settle_burst],
      u_img_move: tu.move,
      u_img_fill: tu.fill,
      u_img_rain: tu.rain,
      u_img_hold: tu.grid_hold,
      u_img_split: [tu.grid_split_rows, tu.grid_split_jitter],
      u_img_bk: [tu.grid_backstop, tu.grid_backstop_jitter],
      u_img_nfill: [tu.near_fill_amount, tu.near_fill_low, tu.near_fill_high],
      // grid mode (u_img_grid) is compiled out of the wallpaper, and its uniforms with it
    });
  }

  // The shader's rev_grid (GLRenderer.rain_grid): [cols, rows, cellW, cellH] of the main rain
  // layer in render pixels.
  revGrid() {
    const [RW, RH] = this.rsize;
    const look = this.look;
    const main = this.layers[this.cfg.depth ? 1 : 0] || this.layers[0];
    const f = Math.fround;
    const gscale = f(this.cfg.glyph_scale * look.cell_scale);
    let cw;
    let ch;
    if (look.columns > 0) {
      cw = ch = Math.max(4, Math.floor(f(f(f(RW / look.columns) * f(main.scale)) * gscale) + 0.5));
    } else {
      const sc = f(f(f(main.scale) * f(this.dpi * this.k)) * gscale);
      cw = Math.floor(f(this.D.cell[0] * sc) + 0.5);
      ch = Math.floor(f(this.D.cell[1] * sc) + 0.5);
    }
    return [Math.floor(RW / cw), Math.floor(RH / ch), cw, ch];
  }

  // GLRenderer._image_frame: the show's per-frame uniforms and textures. True with a picture up.
  pictureUniforms(t) {
    const { scene } = this.programs;
    const pics = this.pictures;
    let state;
    try {
      state = pics.update(t, this.rainOff);
    } catch (e) {
      console.warn("pictures off:", e); // a bad picture must never stop the rain
      pics.dead = true;
      state = { mode: 0 };
    }
    this.set(scene, "u_img_on", state.mode);
    this.picGlow = state.mode ? 1 : 0; // set on the final program when that pass is drawn
    if (!state.mode) return false;
    this.set(scene, "u_img_par", state.parity);
    this.set(scene, "u_img_rt", [state.start, state.previousStart]);
    this.set(scene, "u_img_end", state.end);
    this.set(scene, "u_img_pend", state.previousEnd);
    const [a, b] = pics.channels().map((pic) => pics.uploaded[pic]);
    this.set(scene, "u_img_fv0", a.info);
    this.set(scene, "u_img_fv1", b.info);
    this.set(scene, "u_img_size0", a.size);
    this.set(scene, "u_img_size1", b.size);
    this.set(scene, "u_img_vp0", a.vp);
    this.set(scene, "u_img_vp1", b.vp);
    this.bind(6, a.tex);
    this.bind(7, b.tex);
    this.bind(8, a.field);
    this.bind(9, b.field);
    this.bind(10, pics.noLabels);
    this.bind(11, pics.noLabels);
    return true;
  }

  // ---- drawing ----------------------------------------------------------------------------

  fullscreen() {
    this.gl.drawArrays(this.gl.TRIANGLES, 0, 3);
  }

  use(prog, target) {
    const gl = this.gl;
    gl.useProgram(prog.p);
    gl.bindFramebuffer(gl.FRAMEBUFFER, target ? target.fbo : null);
    gl.viewport(0, 0, target ? target.w : this.size[0], target ? target.h : this.size[1]);
  }

  // down-sample `src` into a, then blur a <-> b (the saver's _blur_chain)
  blurChain(srcTex, srcSize, a, b, thresh) {
    const { down, blur } = this.programs;
    this.use(down, a);
    this.bind(0, srcTex);
    this.set(down, "u_texel", [1 / srcSize[0], 1 / srcSize[1]]);
    this.set(down, "u_thresh", thresh);
    this.fullscreen();
    this.blurPair(a, b);
  }

  blurPair(a, b) {
    const blur = this.programs.blur;
    for (const [s, d, dx, dy] of [
      [a, b, 1 / a.w, 0],
      [b, a, 0, 1 / a.h],
    ]) {
      this.use(blur, d);
      this.bind(0, s.tex);
      this.set(blur, "u_dir", [dx, dy]);
      this.fullscreen();
    }
  }

  pyramid() {
    const { down } = this.programs;
    let src = this.sceneT;
    for (const [a, b] of this.pyr) {
      this.use(down, a);
      this.bind(0, src.tex);
      this.set(down, "u_texel", [0.5 / src.w, 0.5 / src.h]);
      this.set(down, "u_thresh", 0.0);
      this.fullscreen();
      this.blurPair(a, b);
      src = a;
    }
  }

  // Mirror of GLRenderer._mon_grid: [cols, rows, cellW, cellH, px, scale] for the message.
  messageGrid() {
    const [RW, RH] = this.rsize;
    const look = this.look;
    const [cols, rows, cw, ch] = Message.mainGrid(
      RW, RH, this.dpi * this.k, this.cfg.glyph_scale, look.cell_scale || 1, look.columns || 0);
    return [cols, rows, cw, ch, [RW, RH, cw, ch], Message.messageScale(this.cfg, rows)];
  }

  // t: seconds since start
  // Mirror of GLRenderer._message_uniforms. Returns the mask texture to bind.
  messageUniforms(t) {
    const gl = this.gl;
    const D = this.D;
    const { scene } = this.programs;
    if (this.cfg.message === "off" && !this.cfg.easter_egg) return null;
    const grid = this.messageGrid();
    const [cols, rows, cw, ch, px, scale] = grid;
    const st = Message.textStyle(this.cfg);
    // the film line only starts when every free item of the spec has a clear place
    const fit = (spec) =>
      Message.layout(spec, cols, rows, st, px, scale).placed === spec.filter((i) => i.kind === "free").length;
    const state = this.msg.state(t, fit);
    if (!state) {
      this.set(scene, "u_msg_on", 0);
      return null;
    }
    const [text, reveal, hide, n] = state;
    const fixed = this.cfg.message === "clock_fixed";
    if (this.msgLatch.noteMessage(n, text, fixed)) {
      const prev = this.msgLatch.previousText;
      const old = prev ? Message.layout(prev, cols, rows, st, px, scale).got : null;
      const lay = Message.layout(text, cols, rows, st, px, scale);
      const got = Message.changeCodes(old, lay.got);
      if (this.msgTex) gl.deleteTexture(this.msgTex);
      this.msgTex = null;
      this.msgBoxes = null;
      this.msgFine = null;
      if (got) {
        const lut = [0, 96, 192, 255];
        const data = new Uint8Array(got.codes.length);
        for (let i = 0; i < data.length; i++) data[i] = lut[got.codes[i]];
        const tex = gl.createTexture();
        gl.bindTexture(gl.TEXTURE_2D, tex);
        gl.pixelStorei(gl.UNPACK_ALIGNMENT, 1);
        gl.texImage2D(gl.TEXTURE_2D, 0, gl.R8, got.w, got.h, 0, gl.RED, gl.UNSIGNED_BYTE, data);
        for (const [k, v] of [
          [gl.TEXTURE_MIN_FILTER, gl.NEAREST],
          [gl.TEXTURE_MAG_FILTER, gl.NEAREST],
          [gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE],
          [gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE],
        ]) gl.texParameteri(gl.TEXTURE_2D, k, v);
        this.msgTex = tex;
        // below 36 pt the shader draws the message on its own finer cells, apart from the rain's
        const box = new Float32Array(D.max_mon * 4);
        const fbox = new Float32Array(D.max_mon * 4);
        const fcell = new Float32Array(D.max_mon * 2);
        const dims = [got.col0, got.row0, got.w, got.h];
        if (lay.c < 1.0) {
          fbox.set(dims);
          fcell.set(Message.fineCell([cw, ch], lay.c));
        } else box.set(dims);
        this.msgBoxes = box;
        this.msgFine = [fbox, fcell];
      }
      this.set(scene, "u_msg_box", this.msgBoxes || new Float32Array(D.max_mon * 4));
      this.set(scene, "u_msg_fbox", this.msgFine ? this.msgFine[0] : new Float32Array(D.max_mon * 4));
      this.set(scene, "u_msg_fcell", this.msgFine ? this.msgFine[1] : new Float32Array(D.max_mon * 2));
      this.set(scene, "u_msg_off", new Float32Array(D.max_mon));
    }
    if (!this.msgBoxes) {
      this.set(scene, "u_msg_on", 0);
      return null;
    }
    this.set(scene, "u_msg_on", 1);
    this.set(scene, "u_msg_t", [reveal, hide]);
    this.set(scene, "u_msg_n", n);
    this.msgLatch.updateClocks(n, text, reveal, hide, t);
    this.set(scene, "u_msg_rt", [this.msgLatch.revealClock, this.msgLatch.hideClock]);
    this.set(scene, "u_msg_ch", [this.msgLatch.changeClock, Message.CLOCK_GLITCH]);
    return this.msgTex;
  }

  render(t) {
    const gl = this.gl;
    const look = this.look;
    const { scene, final } = this.programs;
    const [RW, RH] = this.rsize;
    gl.disable(gl.BLEND);
    // the rain clock runs ahead of the wall clock while a picture arrives or leaves
    const dt = this.lastT === null ? 0 : Math.max(0, t - this.lastT);
    this.lastT = t;
    if (this.picturesOn) this.rainOff += dt * (this.pictures.boostFactor(t) - 1);

    // A look that steps its rain (film_1999, 24 fps) only changes the scene and bloom when the
    // step changes, so in between they are reused and only the final pass (grain, flicker,
    // scanlines) runs. Looks that move every frame render the scene every frame.
    const fps = look.step_fps;
    const key = fps > 0 ? Math.floor(t * fps + 1e-6) : -1;
    if (fps <= 0 || key !== this.sceneKey) {
      this.sceneKey = key;
      const ts = fps > 0 ? Looks.stepTime(t, fps) : t; // stepped, so the slow drifts hold too
      const rain = t + this.rainOff;
      const rs = fps > 0 ? Looks.stepTime(rain, fps) : rain;
      gl.useProgram(scene.p);
      this.bind(0, this.atlasTex.classic);
      this.bind(4, this.atlasTex.resurrections);
      this.bind(5, this.atlasTex.fill);
      for (const u of [3, 6, 7, 8, 9, 10, 11, 12]) this.bind(u, this.dummy);
      this.set(scene, "u_time", ts);
      this.set(scene, "u_rain_time", rs);
      const mtex = this.messageUniforms(ts);
      if (mtex) this.bind(3, mtex);
      this.set(scene, "u_ptime", Looks.stepTime(Looks.pulseTime(rs, look.pulse), fps));
      const [slot, prev, mix] = Looks.glyphPhase(ts, look.cycle[0], fps, look.crossfade);
      this.set(scene, "u_gslot", slot);
      this.set(scene, "u_gprev", prev);
      this.set(scene, "u_gmix", mix);
      if (this.picturesOn) {
        this.set(scene, "u_dens_boost", this.pictures.boostDensity(t));
        if (this.pictureUniforms(t)) {
          // GLRenderer._reveal_pass: the reveal of every main-layer cell, once a frame
          this.use(scene, this.revT);
          this.set(scene, "u_rev_pass", 1);
          this.fullscreen();
          this.set(scene, "u_rev_pass", 0);
          this.bind(12, this.revT.tex);
        }
      }
      this.use(scene, this.sceneT);
      this.fullscreen();

      // bloom: the pyramid, or the older two-level blur for looks without one
      if (look.pyramid) this.pyramid();
      else if (this.bloomOn) {
        this.blurChain(this.sceneT.tex, [RW, RH], this.q[0], this.q[1], look.film ? look.hipass : 0);
        this.blurChain(this.q[0].tex, [this.q[0].w, this.q[0].h], this.q[2], this.q[3], 0);
      }
    }

    // final, to the canvas
    this.use(final, null);
    this.bind(0, this.sceneT.tex);
    this.bind(1, this.q[0].tex);
    this.bind(2, this.q[2].tex);
    this.pyr.forEach(([a], j) => this.bind(3 + j, a.tex));
    for (const u of [7, 8, 9]) this.bind(u, this.dummy);
    const r = Math.random();
    this.set(final, "u_gain", 1.0 + look.flicker * (r - 0.5) * 2.0);
    this.set(final, "u_field", look.interlace ? this.frame % 2 : 0.0);
    this.set(final, "u_seed", this.frame % 997);
    this.set(final, "u_pic_glow", this.picGlow || 0);
    this.fullscreen();
    this.frame++;
  }
}
