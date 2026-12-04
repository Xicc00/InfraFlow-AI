/* Which animation plays when — after dsh-pet's config (idle / turn / move / random categories, work states, sleep),
   calmer for an office app: she idles about half the time. "calm" mode keeps only idle and reactions. */
import manifest from "./manifest.json";

export const ANIMS = manifest.anims;
export const [VW, VH] = manifest.size;          // 336 × 264 picture; feet on y ≈ 0.94, body between x ≈ 0.22 and 0.76
export const FEET = 0.94, BODY_L = 0.25, BODY_R = 0.73, BODY_T = 0.2;

const byRole = (r) => Object.keys(ANIMS).filter((k) => ANIMS[k].role === r);
export const CLICKS = byRole("click");
export const WHISPER = byRole("whisper");
const winter = () => [11, 0, 1].includes(new Date().getMonth());

// dsh-pet move parameters, distances at its 462-px pet: scaled to our size at run time
export const MOVES = {
  "walk-crab": { min: 60, max: 240, lead: 2, tail: 2 },
  "walk-float": { min: 40, max: 120, lead: 2, tail: 2 },
  "run-left": { min: 120, max: 320, lead: 1.75, tail: 4.8 },
};

const pick = (list, avoid) => { const l = list.filter((x) => x !== avoid); const p = l.length ? l : list; return p[Math.floor(Math.random() * p.length)]; };

/* What to do after one idle cycle. Returns { name, kind } — kind: idle | turn | move | action. */
export function nextIdle(last, calm) {
  if (calm) return { name: "idle", kind: "idle" };
  const pool = [["idle", 46], ["turn", 7], ["move", 9], ["small", 22], ["play", 12], ["snack", 2], ["winter", winter() ? 2 : 0]];
  let r = Math.random() * pool.reduce((s, [, w]) => s + w, 0);
  const [kind] = pool.find(([, w]) => (r -= w) < 0) || ["idle"];
  if (kind === "idle") return { name: "idle", kind };
  if (kind === "turn") return { name: "look-around", kind };
  if (kind === "move") return { name: pick(Object.keys(MOVES), last), kind };
  return { name: pick(byRole(kind), last), kind: "action" };
}

export const pickFrom = pick;
export const TRICKS = [...byRole("play"), "twirl", "celebrate"];
