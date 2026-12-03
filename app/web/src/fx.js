/* Pointer-driven micro-interactions, installed once for the whole app (event delegation, no per-component code):
   - spotlight: cards light up under the cursor        (sets --mx / --my)
   - tilt:      tiles lean toward the cursor in 3D        (elements with .tilt)
   - magnetic:  primary buttons drift toward the cursor  (.btn.primary, .magnetic)
   All transforms are eased by the CSS spring curves, so they overshoot and settle ("q弹"). Off for reduced motion. */
const SPOT = ".card, .stat, .quick a, .appr-card, .demo-acc, .engine, .samples button, .drop";

export function installFx() {
  if (typeof window === "undefined" || window.__fx) return;
  window.__fx = true;
  const reduce = window.matchMedia("(prefers-reduced-motion: reduce)");
  const fine = window.matchMedia("(pointer: fine)");
  let tilted = null, magnet = null, frame = 0, last = null;

  const reset = (el, kind) => {
    if (!el) return;
    if (kind === "tilt") { el.style.setProperty("--rx", "0deg"); el.style.setProperty("--ry", "0deg"); el.classList.remove("tilting"); }
    if (kind === "mag") { el.style.setProperty("--tx", "0px"); el.style.setProperty("--ty", "0px"); }
  };

  const apply = () => {
    frame = 0;
    const e = last;
    if (!e) return;
    const t = e.target instanceof Element ? e.target : null;
    const spot = t && t.closest(SPOT);
    if (spot) {
      const r = spot.getBoundingClientRect();
      spot.style.setProperty("--mx", `${e.clientX - r.left}px`);
      spot.style.setProperty("--my", `${e.clientY - r.top}px`);
    }
    if (reduce.matches || !fine.matches) return;
    const tilt = t && t.closest(".tilt");
    if (tilt !== tilted) { reset(tilted, "tilt"); tilted = tilt; }
    if (tilt) {
      const r = tilt.getBoundingClientRect();
      const px = (e.clientX - r.left) / r.width - 0.5, py = (e.clientY - r.top) / r.height - 0.5;
      tilt.style.setProperty("--rx", `${(-py * 7).toFixed(2)}deg`);
      tilt.style.setProperty("--ry", `${(px * 9).toFixed(2)}deg`);
      tilt.classList.add("tilting");
    }
    const mag = t && t.closest(".btn.primary:not(:disabled), .magnetic");
    if (mag !== magnet) { reset(magnet, "mag"); magnet = mag; }
    if (mag) {
      const r = mag.getBoundingClientRect();
      const dx = e.clientX - (r.left + r.width / 2), dy = e.clientY - (r.top + r.height / 2);
      mag.style.setProperty("--tx", `${Math.max(-6, Math.min(6, dx * 0.18)).toFixed(1)}px`);
      mag.style.setProperty("--ty", `${Math.max(-4, Math.min(4, dy * 0.25)).toFixed(1)}px`);
    }
  };

  window.addEventListener("pointermove", (e) => { last = e; if (!frame) frame = requestAnimationFrame(apply); }, { passive: true });
  window.addEventListener("pointerleave", () => { reset(tilted, "tilt"); reset(magnet, "mag"); tilted = magnet = null; });
  document.addEventListener("pointerout", (e) => {
    if (!e.relatedTarget || !(e.relatedTarget instanceof Element)) { reset(tilted, "tilt"); reset(magnet, "mag"); tilted = magnet = null; }
  });
  // press feedback: a short squash that springs back (also for keyboard "click")
  document.addEventListener("pointerdown", (e) => {
    const b = e.target instanceof Element && e.target.closest(".btn, .chip, .icon-btn, .demo-acc, .quick a, .samples button, .csat button, .fb button");
    if (!b || reduce.matches) return;
    b.classList.remove("boing"); void b.offsetWidth; b.classList.add("boing");
  });
  document.addEventListener("animationend", (e) => { if (e.animationName === "boing") e.target.classList.remove("boing"); });
}
