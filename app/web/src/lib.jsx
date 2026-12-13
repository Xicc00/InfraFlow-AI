import { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";
import { getLang, t as tr, tm } from "./i18n.js";

/* ---------------- API ----------------
   The session lives in an HttpOnly cookie the server sets at sign-in: no script (and so no injected script) can read it.
   Every request names the app (X-Requested-With), which the server requires for changes made with that cookie (CSRF). */
const HEADERS = { "X-Requested-With": "InfraFlow" };
try { localStorage.removeItem("infraflow-token"); } catch { /* tokens of older versions are not kept in the browser */ }

export async function api(path, { method = "GET", body } = {}) {
  let r;
  try {
    r = await fetch(path, { method, credentials: "same-origin", headers: { "Content-Type": "application/json", "X-Lang": getLang(), ...HEADERS },
      body: body === undefined ? undefined : JSON.stringify(body) });
  } catch {
    throw Object.assign(new Error(tr("Cannot reach the server. Check your connection.")), { status: 0 });
  }
  let data = null;
  try { data = await r.json(); } catch { /* empty body */ }
  if (r.status === 401 && !path.startsWith("/api/auth/")) window.dispatchEvent(new Event("infraflow:logout"));
  if (r.status === 403 && data && data.mfa_setup_required) window.dispatchEvent(new Event("infraflow:mfa-setup"));
  if (r.status === 402 && data && data.billing_blocked) window.dispatchEvent(new Event("infraflow:paused"));   // the subscription ended meanwhile
  if (!r.ok) throw Object.assign(new Error(tr((data && data.error) || "Request failed ({code})", { code: r.status })), { status: r.status, data });
  return data;
}

/* A server-sent event stream from a POST (Ask AI): onEvent(kind, data) for each event. Resolves with the "done" data;
   rejects when the stream breaks, so the caller can fall back to the one-piece endpoint. */
export async function apiStream(path, body, onEvent) {
  const r = await fetch(path, { method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json", Accept: "text/event-stream",
    "X-Lang": getLang(), ...HEADERS }, body: JSON.stringify(body) });
  if (!r.ok || !r.body || !(r.headers.get("content-type") || "").startsWith("text/event-stream")) {
    let data = null;
    try { data = await r.json(); } catch { /* not JSON */ }
    throw Object.assign(new Error(tr((data && data.error) || "Request failed ({code})", { code: r.status })), { status: r.status, data, http: true });
  }
  const reader = r.body.getReader();
  const dec = new TextDecoder();
  let buf = "", done = null;
  for (;;) {
    const { value, done: end } = await reader.read();
    if (end) break;
    buf += dec.decode(value, { stream: true });
    let i;
    while ((i = buf.indexOf("\n\n")) >= 0) {
      const block = buf.slice(0, i); buf = buf.slice(i + 2);
      const kind = (block.match(/^event: (.*)$/m) || [])[1] || "message";
      const raw = (block.match(/^data: (.*)$/m) || [])[1];
      const data = raw ? JSON.parse(raw) : null;
      if (kind === "error") throw new Error(data?.error || "stream error");
      if (kind === "done") done = data;
      onEvent(kind, data);
    }
  }
  if (!done) throw new Error("stream ended early");
  return done;
}

/* Download a file from an authenticated endpoint (CSV exports, backups, my data). */
export async function downloadFile(path, filename) {
  const r = await fetch(path, { credentials: "same-origin", headers: { "X-Lang": getLang(), ...HEADERS } });
  if (!r.ok) {
    let msg = tr("Download failed ({code})", { code: r.status });
    try { const j = await r.json(); if (j.error) msg = tr(j.error); } catch { /* not JSON */ }
    throw new Error(msg);
  }
  const url = URL.createObjectURL(await r.blob());
  const a = Object.assign(document.createElement("a"), { href: url, download: filename });
  document.body.appendChild(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(url), 2000);
}

export function useApi(path) {
  const [s, set] = useState({ data: null, error: null, loading: true });
  const alive = useRef(true);
  const lang = getLang();          // texts the server writes (checks, statuses, notifications) are fetched again in the new language
  const load = useCallback(async () => {
    if (!path) return;
    set((x) => ({ ...x, loading: x.data === null }));        // a reload keeps showing the current data (and any form around it)
    try { const data = await api(path); if (alive.current) set({ data, error: null, loading: false }); }
    catch (e) { if (alive.current) set({ data: null, error: e.message, loading: false }); }
  }, [path, lang]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { alive.current = true; load(); return () => { alive.current = false; }; }, [load]);
  return { ...s, reload: load, setData: (data) => set((x) => ({ ...x, data: typeof data === "function" ? data(x.data) : data })) };
}

/* ---------------- router (hash based: works on any static host) ---------------- */
export function useRoute() {
  const get = () => (window.location.hash.slice(1) || "/home").split("?")[0];
  const [h, setH] = useState(get);
  useEffect(() => { const f = () => { setH(get()); window.scrollTo(0, 0); }; window.addEventListener("hashchange", f); return () => window.removeEventListener("hashchange", f); }, []);
  const parts = h.split("/").filter(Boolean);
  return { path: h, page: parts[0] || "home", id: parts[1], sub: parts[2] };
}
export const go = (p) => { window.location.hash = p; };

/* ---------------- app context ---------------- */
export const AppCtx = createContext(null);
export const useApp = () => useContext(AppCtx);

/* What a role may do, as the server says in config.duties (separation of duties, the IT administrator, who pays). */
const DUTY_DEFAULTS = { finance_view: ["admin", "executive", "finance", "auditor"], settings: ["admin", "executive", "auditor", "it", "finance"],
  billing: ["admin", "finance", "executive"], it: ["it", "admin"] };
export const duty = (key, role, duties) => (duties?.[key] || DUTY_DEFAULTS[key] || []).includes(role);

/* ---------------- toast ---------------- */
let toastFn = () => {};
export const toast = (msg, kind = "ok") => {
  toastFn(msg, kind);
  window.dispatchEvent(new CustomEvent("infraflow:toast", { detail: { kind } }));   // the assistant in the corner reacts
};
export function Toaster() {
  const [items, setItems] = useState([]);
  useEffect(() => {
    toastFn = (msg, kind) => {
      const id = Math.random();
      setItems((x) => [...x, { id, msg, kind }]);
      setTimeout(() => setItems((x) => x.filter((i) => i.id !== id)), 3600);
    };
  }, []);
  return <div className="toasts" role="status" aria-live="polite">{items.map((t) => <div key={t.id} className={`toast ${t.kind}`}>{t.msg}</div>)}</div>;
}

/* ---------------- formatting ---------------- */
export const krw = (n) => { const v = Math.round(n || 0); return `${v < 0 ? "−" : ""}₩${Math.abs(v).toLocaleString("en-US")}`; };   // −₩34,000, not ₩-34,000
export const num = (n, d = 0) => (n === null || n === undefined ? "—" : Number(n).toLocaleString("en-US", { maximumFractionDigits: d, minimumFractionDigits: d }));
const MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
export function fdate(s, withYear = false) {
  if (!s) return "—";
  const [y, m, d] = s.slice(0, 10).split("-").map(Number);
  const L = getLang();
  if (L === "ko") return `${withYear ? y + "년 " : ""}${m}월 ${d}일`;
  if (L === "zh") return `${withYear ? y + "年" : ""}${m}月${d}日`;
  return `${MON[m - 1]} ${d}${withYear ? ", " + y : ""}`;
}
export function ftime(s) { return s && s.length > 11 ? s.slice(11, 16) : ""; }
export function ago(s) {
  if (!s) return "";
  const t = new Date(s.replace(" ", "T") + "+09:00").getTime();
  const m = Math.round((Date.now() - t) / 60000);
  if (m < 1) return tr("just now");
  if (m < 60) return tr("{n} min ago", { n: m });
  const h = Math.round(m / 60);
  if (h < 24) return tr("{n}h ago", { n: h });
  const d = Math.round(h / 24);
  return d < 14 ? tr("{n}d ago", { n: d }) : fdate(s);
}
export const ROLE_LABEL = { employee: tm("Employee"), manager: tm("Manager"), admin: tm("Admin desk"), executive: tm("Executive"), finance: tm("Finance"), auditor: tm("Auditor"), it: tm("IT admin") };
export const REC = {
  approve: { label: "Approve", cls: "ok", text: "All lines pass the policy checks." },
  review: { label: "Review", cls: "warn", text: "Within policy except the warnings below." },
  return: { label: "Return", cls: "bad", text: "Errors must be fixed by the employee." },
};
export const CSAT = [["sat", "😊", "Satisfied"], ["neu", "😐", "Neutral"], ["unsat", "☹️", "Not satisfied"]];

/* read a File into a (down-scaled) JPEG data URL — receipts are re-encoded in the browser so uploads stay small */
export function fileToDataURL(file, max = 1600) {
  return new Promise((res, rej) => {
    if (!file.type.startsWith("image/")) return rej(new Error(tr("Please choose an image file (JPG, PNG, HEIC→JPG).")));
    const r = new FileReader();
    r.onerror = () => rej(new Error(tr("Could not read the file.")));
    r.onload = () => {
      const img = new Image();
      img.onerror = () => rej(new Error(tr("This image format is not supported by your browser.")));
      img.onload = () => {
        const s = Math.min(1, max / Math.max(img.width, img.height));
        const c = document.createElement("canvas");
        c.width = Math.round(img.width * s); c.height = Math.round(img.height * s);
        c.getContext("2d").drawImage(img, 0, 0, c.width, c.height);
        res(c.toDataURL("image/jpeg", 0.86));
      };
      img.src = r.result;
    };
    r.readAsDataURL(file);
  });
}
export function fileToBase64(file) {
  return new Promise((res, rej) => { const r = new FileReader(); r.onerror = () => rej(new Error(tr("Could not read the file."))); r.onload = () => res(String(r.result).split(",")[1]); r.readAsDataURL(file); });
}

/* true while the window is at most `px` wide — follows resizing and rotation (the layouts switch at 980 px) */
export function useNarrow(px = 980) {
  const q = `(max-width: ${px}px)`;
  const [narrow, setNarrow] = useState(() => typeof window !== "undefined" && window.matchMedia(q).matches);
  useEffect(() => {
    const m = window.matchMedia(q);
    const on = () => setNarrow(m.matches);
    m.addEventListener("change", on);
    on();
    return () => m.removeEventListener("change", on);
  }, [q]);
  return narrow;
}

/* a PDF e-receipt goes up as it is (no resizing); 8 MB like the server */
export function pdfToDataURL(file) {
  return new Promise((res, rej) => {
    if (file.type !== "application/pdf" && !/\.pdf$/i.test(file.name)) return rej(new Error(tr("Please upload a PDF file.")));
    if (file.size > 8 * 1024 * 1024) return rej(new Error(tr("File too large (max 8 MB).")));
    const r = new FileReader();
    r.onerror = () => rej(new Error(tr("Could not read the file.")));
    r.onload = () => res(String(r.result).replace(/^data:[^;]*;base64,/, "data:application/pdf;base64,"));
    r.readAsDataURL(file);
  });
}
export const isPdf = (url) => /\.pdf(\?|$)/i.test(url || "");
