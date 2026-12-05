/* The assistant's body: where she is, how she moves and which animation plays.
   Behaviour after dsh-pet (idle cycle with random actions, turning, walking, drag-and-throw with gravity and bounce,
   impact reaction, work states, sleep) and the DeepSeek whale widget (squishy press that keeps the feet on the ground,
   snapping to the left/right edge and facing into the screen there). Everything moves by writing transforms straight
   to the DOM each frame; React only renders the bubble, the panel and the menu. */
import { StackedPlayer } from "./player.js";
import { ANIMS, VW, VH, FEET, BODY_L, BODY_R, CLICKS, WHISPER, MOVES, nextIdle, pickFrom, TRICKS } from "./anims.js";

const GRAVITY = 2200, BOUNCE = 0.5, FRICTION = 3, SNAP = 150, HARD_HIT = 1500, GROUND_GAP = 4;
const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
const ease = (p) => (p < 0.5 ? 2 * p * p : 1 - (-2 * p + 2) ** 2 / 2);

export default class PetEngine {
  constructor({ root, squash, canvas, scale, calm, reduced, onState }) {
    Object.assign(this, { root, squash, canvas, scale, calm, reduced, onState: onState || (() => {}) });
    this.player = new StackedPlayer(canvas, VW, VH);
    this.mode = "rest"; this.kind = "idle"; this.anim = "idle"; this.seq = 0;
    this.mirror = false; this.sleeping = false; this.panelOpen = false; this.locked = false;
    this.sx = 1; this.sy = 1; this.svx = 0; this.svy = 0; this.tilt = 0; this.vx = 0; this.vy = 0; this.pressing = false;
    this.samples = []; this.last = performance.now(); this.frame = 0; this.perch = 0; this.safeBottom = 0;
    this.layout(true);
    this.tick = this.tick.bind(this); this.onResize = () => this.layout(false);
    window.addEventListener("resize", this.onResize);
    this.raf = requestAnimationFrame(this.tick);
  }

  /* ---- geometry: the picture is VW×VH scaled; the body sits between BODY_L and BODY_R, feet at FEET ---- */
  get W() { return VW * this.scale; }
  get H() { return VH * this.scale; }
  get floor() { return Math.min(window.innerHeight - this.safeBottom, this.perch || Infinity) - GROUND_GAP - FEET * this.H; }
  get xMin() { return -BODY_L * this.W + 2; }
  get xMax() { return window.innerWidth - BODY_R * this.W - 2; }
  get center() { return this.x + ((BODY_L + BODY_R) / 2) * this.W; }

  /* iPhone: keep clear of the home indicator (safe area); CSS env() is only readable by measuring an element */
  measureSafe() {
    const probe = document.createElement("div");
    probe.style.cssText = "position:fixed;bottom:0;height:env(safe-area-inset-bottom,0px);width:0;visibility:hidden;pointer-events:none";
    document.body.appendChild(probe); this.safeBottom = probe.offsetHeight || 0; probe.remove();
  }

  /* If an input bar lies under her (Ask AI's question box, anything marked data-pet-perch), she stands on top of it
     instead of covering its buttons. */
  findPerch() {
    const l = this.x + BODY_L * this.W, r = this.x + BODY_R * this.W, vh = window.innerHeight;
    let top = 0;
    for (const el of document.querySelectorAll(".composer form, [data-pet-perch]")) {
      const b = el.getBoundingClientRect();
      if (!b.height || b.right < l || b.left > r || b.top > vh || b.top < vh * 0.4) continue;
      if (!top || b.top < top) top = b.top;
    }
    this.perch = top || 0;
  }

  layout(first) {
    this.measureSafe();
    this.canvas.style.width = `${this.W}px`; this.canvas.style.height = `${this.H}px`;
    if (first || this.x === undefined) {
      let saved = null;
      try { saved = JSON.parse(sessionStorage.getItem("infraflow-pet-pos") || "null"); } catch { /* private mode */ }
      this.x = saved ? saved.right ? this.xMax - saved.fromRight : saved.x : this.xMax - 14;
      this.mirror = !!(saved && saved.mirror);
      this.y = this.floor;
    }
    this.x = clamp(this.x, this.xMin, this.xMax);
    if (this.mode === "rest" || this.mode === "move" || this.mode === "glide") this.y = this.floor;
    this.applyMirror(); this.render();
  }

  setScale(k) { const c = this.center; this.scale = k; this.layout(false); this.x = clamp(c - ((BODY_L + BODY_R) / 2) * this.W, this.xMin, this.xMax); this.render(); }
  setCalm(c) { this.calm = c; }
  setPanelOpen(o) { this.panelOpen = o; if (o && this.mode === "move") { this.mode = "rest"; this.play("idle"); } }

  savePos() {
    try {
      const right = this.center > window.innerWidth / 2;
      sessionStorage.setItem("infraflow-pet-pos", JSON.stringify({ x: this.x, right, fromRight: this.xMax - this.x, mirror: this.mirror }));
    } catch { /* private mode */ }
  }

  applyMirror() { this.canvas.style.transform = this.mirror ? "scaleX(-1)" : ""; }

  /* ---- animation sequence ---- */
  play(name, { loop = false, kind = ANIMS[name]?.role || "action", then } = {}) {
    const seq = ++this.seq;
    this.kind = kind; this.anim = name;
    this.player.play(name, { loop, onEnd: () => { if (seq === this.seq) (then || (() => this.afterClip()))(); } });
    this.onState({ anim: name, kind });
  }

  afterClip() {
    if (this.sleeping || this.mode === "drag" || this.mode === "fly") return;
    if (this.kind === "turn") { this.mirror = !this.mirror; this.applyMirror(); }
    if (this.kind !== "idle") return this.play("idle", { kind: "idle" });
    const next = nextIdle(this.anim, this.calm || this.reduced || this.panelOpen || this.locked);
    if (next.kind === "move") return this.walk(next.name);
    this.play(next.name, { kind: next.kind });
  }

  start(anim) { this.play(anim || "idle", { kind: anim ? "greet" : "idle" }); }

  react(name, kind = "action") {
    if (this.sleeping) return this.wake();
    if (this.mode === "drag" || this.mode === "fly") return;
    if (this.mode === "move" || this.mode === "glide") { this.mode = "rest"; this.y = this.floor; }
    this.play(name, { kind });
  }
  click() { this.react(pickFrom(CLICKS, this.anim), "click"); }
  trick() { this.react(pickFrom(TRICKS, this.anim), "action"); }
  /* work states (dsh-pet): thinking · talk · success · error · waiting · busy · filing */
  work(state) {
    if (this.sleeping && state !== "talk") return;
    const name = { thinking: "thinking", success: "celebrate", error: "sigh", waiting: "waiting", busy: "busy", filing: "filing", talk: pickFrom(WHISPER, this.anim) }[state];
    if (!name) return;
    if (this.sleeping) { this.sleeping = false; this.onState({ sleeping: false }); }
    if (this.mode === "move" || this.mode === "glide") { this.mode = "rest"; this.y = this.floor; }
    if (this.mode === "drag" || this.mode === "fly") return;
    this.play(name, { loop: state === "thinking", kind: state === "talk" ? "whisper" : "work" });
  }
  settle() { if (this.kind === "work" && this.anim === "thinking") this.play("idle", { kind: "idle" }); }

  sleep() {
    if (this.sleeping || this.mode === "drag" || this.mode === "fly") return;
    this.sleeping = true; this.mode = "rest"; this.y = this.floor;
    this.onState({ sleeping: true });
    this.play("sleep-start", { kind: "sleep", then: () => this.play("sleep-loop", { loop: true, kind: "sleep" }) });
  }
  wake() {
    if (!this.sleeping) return false;
    this.sleeping = false; this.onState({ sleeping: false });
    this.play("sleep-end", { kind: "wake", then: () => this.play("idle", { kind: "idle" }) });
    return true;
  }

  walk(name) {
    const m = MOVES[name], k = this.W / 462 * (640 / 448);           // dsh-pet distances are for a 462-px-wide pet
    const want = (m.min + Math.random() * (m.max - m.min)) * k;
    let dir = this.mirror ? 1 : -1;                                      // unmirrored she faces left
    const room = (d) => (d > 0 ? this.xMax - this.x : this.x - this.xMin);
    if (room(dir) < m.min * k) dir = -dir;
    const dist = Math.min(want, room(dir) - 4);
    if (dist < 20) return this.play("idle", { kind: "idle" });
    this.mirror = dir > 0; this.applyMirror();
    this.moveState = { x0: this.x, dir, dist, lead: m.lead, tail: m.tail, sec: ANIMS[name].sec, name };
    this.mode = "move";
    this.play(name, { kind: "move", then: () => { if (this.mode === "move") { this.mode = "rest"; this.savePos(); } this.play("idle", { kind: "idle" }); } });
  }

  backToCorner() {
    this.wake();
    this.glideTo(this.xMax - 14, false);
  }

  glideTo(x, mirror) {
    this.mode = "glide"; this.glide = { x: clamp(x, this.xMin, this.xMax) };
    if (mirror !== undefined) { this.mirror = mirror; this.applyMirror(); }
  }

  /* ---- pointer: press (squish), drag (spring follow), throw (gravity, bounce, impact) ---- */
  down(px, py) {
    this.pressing = true; this.grab = { dx: px - this.x, dy: py - this.y, sx: px, sy: py };
    this.samples = [{ t: performance.now(), x: px, y: py }];
  }
  move(px, py) {
    if (!this.pressing) return false;
    const now = performance.now();
    this.samples.push({ t: now, x: px, y: py }); while (this.samples.length > 6) this.samples.shift();
    if (this.mode !== "drag" && Math.hypot(px - this.grab.sx, py - this.grab.sy) > 6) {
      if (this.sleeping) { this.sleeping = false; this.onState({ sleeping: false }); }
      this.mode = "drag"; this.play("dragged", { loop: true, kind: "drag" });
    }
    if (this.mode === "drag") this.target = { x: px - this.grab.dx, y: py - this.grab.dy };
    return this.mode === "drag";
  }
  up() {
    const wasDrag = this.mode === "drag";
    this.pressing = false;
    if (!wasDrag) { this.svy -= 1.6; this.svx += 0.6; return false; }   // released press: spring back up (Q弹)
    const a = this.samples[0], b = this.samples[this.samples.length - 1], dt = Math.max(16, b.t - a.t) / 1000;
    this.vx = clamp((b.x - a.x) / dt, -3200, 3200); this.vy = clamp((b.y - a.y) / dt, -3200, 3200);
    if (this.reduced) { this.vx = 0; this.vy = 0; }
    this.mode = "fly"; this.hardHit = false;
    return true;
  }

  land() {
    this.mode = "rest"; this.y = this.floor; this.vx = this.vy = 0;
    const c = this.center;
    if (c < SNAP) this.glideTo(this.xMin, true);                      // whale widget: snap to the edge, face into the screen
    else if (c > window.innerWidth - SNAP) this.glideTo(this.xMax, false);
    if (this.hardHit) this.play("bump-dizzy", { kind: "impact" }); else this.play("idle", { kind: "idle" });
    this.onState({ landed: this.hardHit ? "hard" : "soft" });
    this.savePos();
  }

  impact(speed) {
    const s = Math.min(0.3, speed / 5200);
    this.sy -= s; this.sx += s * 0.7;
    if (speed > HARD_HIT) this.hardHit = true;
  }

  tick(now) {
    this.raf = requestAnimationFrame(this.tick);
    const dt = Math.min(0.033, (now - this.last) / 1000); this.last = now;
    if (this.mode === "drag" && this.target) {
      const px = this.x, py = this.y, f = Math.min(1, dt * 22);
      this.x += (this.target.x - this.x) * f; this.y += (this.target.y - this.y) * f;
      this.vx = (this.x - px) / Math.max(dt, 0.001); this.vy = (this.y - py) / Math.max(dt, 0.001);
    } else if (this.mode === "fly") {
      this.vy += GRAVITY * dt; this.x += this.vx * dt; this.y += this.vy * dt;
      if (this.x < this.xMin) { this.x = this.xMin; if (Math.abs(this.vx) > 200) this.impact(Math.abs(this.vx)); this.vx = -this.vx * BOUNCE; }
      if (this.x > this.xMax) { this.x = this.xMax; if (Math.abs(this.vx) > 200) this.impact(Math.abs(this.vx)); this.vx = -this.vx * BOUNCE; }
      if (this.y < -this.H * 0.2) { this.y = -this.H * 0.2; this.vy = Math.abs(this.vy) * BOUNCE; }
      if (this.y >= this.floor) {
        this.y = this.floor;
        if (this.vy > 260) { this.impact(this.vy); this.vy = -this.vy * BOUNCE; this.vx *= 0.82; }
        else { this.vy = 0; this.vx *= Math.exp(-FRICTION * dt * 3); if (Math.abs(this.vx) < 40) this.land(); }
      }
    } else if (this.mode === "move" && this.moveState) {
      const m = this.moveState, v = this.player.current;
      if (this.anim === m.name && v && v.duration) {
        const p = clamp((v.currentTime - m.lead) / Math.max(0.5, m.sec - m.lead - m.tail), 0, 1);
        this.x = clamp(m.x0 + m.dir * m.dist * ease(p), this.xMin, this.xMax);
      }
      this.y = this.floor;
    } else if (this.mode === "glide") {
      const d = this.glide.x - this.x;
      this.x += d * Math.min(1, dt * 7); this.y = this.floor;
      if (Math.abs(d) < 0.5) { this.x = this.glide.x; this.mode = "rest"; this.savePos(); }
    } else {
      const f = this.floor;                          // standing: follow the floor smoothly when a perch appears or goes
      this.y += (f - this.y) * Math.min(1, dt * 12); if (Math.abs(f - this.y) < 0.3) this.y = f;
    }
    if (++this.frame % 20 === 0 && this.mode !== "drag" && this.mode !== "fly") this.findPerch();
    // squash & stretch spring (under-damped, so it wobbles and settles); pressing holds her squished, feet planted
    const tx = this.pressing && this.mode !== "drag" ? 1.06 : 1, ty = this.pressing && this.mode !== "drag" ? 0.9 : 1;
    this.svx += (-(this.sx - tx) * 260 - this.svx * 11) * dt; this.svy += (-(this.sy - ty) * 260 - this.svy * 11) * dt;
    this.sx += this.svx * dt; this.sy += this.svy * dt;
    const tiltTo = this.mode === "drag" || this.mode === "fly" ? clamp(this.vx / 60, -20, 20) : 0;
    this.tilt += (tiltTo - this.tilt) * Math.min(1, dt * 9);
    this.render();
  }

  render() {
    this.root.style.transform = `translate3d(${this.x.toFixed(1)}px, ${this.y.toFixed(1)}px, 0)`;
    this.squash.style.transform = `rotate(${this.tilt.toFixed(2)}deg) scale(${this.sx.toFixed(3)}, ${this.sy.toFixed(3)})`;
  }

  pause(p) { this.player.pause(p); }

  destroy() {
    cancelAnimationFrame(this.raf);
    window.removeEventListener("resize", this.onResize);
    this.player.destroy();
  }
}
