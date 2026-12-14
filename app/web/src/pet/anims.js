/* Which animation plays when — after dsh-pet's config (idle / turn / move / random categories, work states, sleep),
   calmer for an office app: she idles about half the time. "calm" mode keeps only idle and reactions. */
import manifest from "./manifest.json";

export const ANIMS = manifest.anims;
// each file's fingerprint is part of its address, so a browser never shows an older picture it kept under the same name
export const animUrl = (name) => `/pet/${name}.mp4?v=${ANIMS[name]?.v || ""}`;
export const AVATAR = `/pet/avatar.png?v=${manifest.avatar || ""}`;
export const [VW, VH] = manifest.size;          // 336 × 264 picture
export const FEET = 0.94, BODY_L = 0.22, BODY_R = 0.78, BODY_T = 0.38;   // the paper plane: x 76–262, top 102, shadow 248

const byRole = (r) => Object.keys(ANIMS).filter((k) => ANIMS[k].role === r);
export const CLICKS = byRole("click");
export const WHISPER = byRole("whisper");
const winter = () => [11, 0, 1].includes(new Date().getMonth());

// moves: distance range (in dsh-pet's units for a 462-px pet, scaled at run time) and the seconds at the start and end
// of the animation spent in place (lead, tail) — web/tools/plane_assets.py draws them to match
export const MOVES = {
  glide: { min: 80, max: 260, lead: 0.4, tail: 0.4 },
  "hop-along": { min: 40, max: 140, lead: 0.3, tail: 0.3 },
  swoop: { min: 120, max: 320, lead: 0.6, tail: 0.6 },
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
