/* Plays the assistant's "stacked alpha" animations (web/tools/plane_assets.py): each MP4 is twice as tall as the picture,
   colour on top and the transparency mask below. One canvas shows them with real transparency in every browser
   (WebGL; a 2D-canvas fallback where WebGL is off). Two <video> elements take turns, so the next animation is already
   playing before it replaces the current one — no blank frame between clips. Files are fetched once into blob URLs
   (no byte-range requests needed, which Safari would otherwise require for video). */
import { animUrl } from "./anims.js";

const cache = new Map();          // name → Promise<blob URL>
export function load(name) {
  if (!cache.has(name)) {
    cache.set(name, fetch(animUrl(name)).then((r) => { if (!r.ok) throw new Error(r.status); return r.blob(); })
      .then((b) => URL.createObjectURL(b)).catch((e) => { cache.delete(name); throw e; }));
  }
  return cache.get(name);
}

const VS = `attribute vec2 p; varying vec2 uv; void main(){ uv = vec2((p.x + 1.0) * 0.5, (1.0 - p.y) * 0.5); gl_Position = vec4(p, 0.0, 1.0); }`;
const FS = `precision mediump float; varying vec2 uv; uniform sampler2D t;
void main(){ vec3 c = texture2D(t, vec2(uv.x, uv.y * 0.5)).rgb; float a = texture2D(t, vec2(uv.x, 0.5 + uv.y * 0.5)).r;
  a = clamp((a - 0.04) * 1.06, 0.0, 1.0); gl_FragColor = vec4(c * a, a); }`;

function makeVideo() {
  const v = document.createElement("video");
  v.muted = true; v.defaultMuted = true; v.playsInline = true; v.setAttribute("playsinline", ""); v.setAttribute("muted", "");
  v.preload = "auto"; v.disablePictureInPicture = true;
  return v;
}

export class StackedPlayer {
  constructor(canvas, w, h) {
    this.canvas = canvas; this.w = w; this.h = h;
    canvas.width = w; canvas.height = h;
    this.videos = [makeVideo(), makeVideo()];
    this.active = 0; this.token = 0; this.raf = 0; this.paused = false; this.blocked = false;
    this.gl = this.initGL();
    if (!this.gl) {                       // 2D fallback: read both halves from an off-screen canvas
      this.ctx = canvas.getContext("2d");
      this.off = document.createElement("canvas"); this.off.width = w; this.off.height = h * 2;
      this.octx = this.off.getContext("2d", { willReadFrequently: true });
    }
    this.loop = this.loop.bind(this);
    this.raf = requestAnimationFrame(this.loop);
  }

  initGL() {
    let gl = null;
    try { gl = this.canvas.getContext("webgl", { alpha: true, premultipliedAlpha: true, antialias: false, preserveDrawingBuffer: false }); } catch { gl = null; }
    if (!gl) return null;
    const sh = (type, src) => { const s = gl.createShader(type); gl.shaderSource(s, src); gl.compileShader(s); return s; };
    const pr = gl.createProgram();
    gl.attachShader(pr, sh(gl.VERTEX_SHADER, VS)); gl.attachShader(pr, sh(gl.FRAGMENT_SHADER, FS)); gl.linkProgram(pr);
    if (!gl.getProgramParameter(pr, gl.LINK_STATUS)) return null;
    gl.useProgram(pr);
    const buf = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, buf);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), gl.STATIC_DRAW);
    const loc = gl.getAttribLocation(pr, "p"); gl.enableVertexAttribArray(loc); gl.vertexAttribPointer(loc, 2, gl.FLOAT, false, 0, 0);
    const tex = gl.createTexture(); gl.bindTexture(gl.TEXTURE_2D, tex);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, false);
    gl.viewport(0, 0, this.w, this.h); gl.clearColor(0, 0, 0, 0);
    return gl;
  }

  /* Start an animation. Resolves when its first frame is on screen. onEnd fires when a non-looping clip finishes. */
  async play(name, { loop = false, onEnd } = {}) {
    const token = ++this.token;
    let url;
    try { url = await load(name); } catch { return false; }
    if (token !== this.token) return false;
    const next = this.videos[1 - this.active];
    next.onended = null; next.loop = loop; next.src = url;
    try { next.currentTime = 0; } catch { /* not loaded yet */ }
    next.onended = () => { if (token === this.token && onEnd) onEnd(); };
    try { await next.play(); this.blocked = false; } catch {
      this.blocked = true;                 // autoplay refused (power saving): try again on the next tap anywhere
      const retry = () => { window.removeEventListener("pointerdown", retry); if (token === this.token) this.play(name, { loop, onEnd }); };
      window.addEventListener("pointerdown", retry, { once: true });
      return false;
    }
    if (token !== this.token) return false;
    await new Promise((res) => {          // wait until a frame of the new clip can be drawn
      if (next.readyState >= 2) return res();
      next.addEventListener("loadeddata", () => res(), { once: true });
      setTimeout(res, 800);
    });
    if (token !== this.token) return false;
    const old = this.videos[this.active];
    this.active = 1 - this.active;
    old.onended = null; old.pause();
    return true;
  }

  get current() { return this.videos[this.active]; }

  loop() {
    this.raf = requestAnimationFrame(this.loop);
    if (this.paused) return;
    const v = this.current;
    if (!v || v.readyState < 2) return;
    if (v === this.lastV && v.currentTime === this.lastT) return;      // no new video frame since the last draw
    this.lastV = v; this.lastT = v.currentTime;
    if (this.gl) {
      const gl = this.gl;
      try { gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGB, gl.RGB, gl.UNSIGNED_BYTE, v); } catch { return; }
      gl.clear(gl.COLOR_BUFFER_BIT); gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
    } else {
      const { w, h } = this;
      this.octx.drawImage(v, 0, 0, w, h * 2);
      const top = this.octx.getImageData(0, 0, w, h), bot = this.octx.getImageData(0, h, w, h);
      for (let i = 3; i < top.data.length; i += 4) top.data[i] = bot.data[i - 3];
      this.ctx.putImageData(top, 0, 0);
    }
  }

  pause(p) {
    this.paused = p;
    const v = this.current;
    if (p) v.pause(); else if (!v.ended) v.play().catch(() => {});
  }

  destroy() {
    cancelAnimationFrame(this.raf); this.token++;
    for (const v of this.videos) { v.onended = null; v.pause(); v.removeAttribute("src"); v.load(); }
  }
}
