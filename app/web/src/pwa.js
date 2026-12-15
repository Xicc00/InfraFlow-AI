/* The installable app: service worker (home screen, offline shell, push), the install prompt and push notifications
   on this device. Push needs HTTPS (or localhost) and, on iPhone, the app added to the Home Screen first. */
import { api } from "./lib.jsx";

let deferred = null;
const subs = new Set();
const ping = () => subs.forEach((f) => f());

export function startPwa() {
  if (!("serviceWorker" in navigator) || !(location.protocol === "https:" || ["localhost", "127.0.0.1"].includes(location.hostname))) return;
  window.addEventListener("load", () => { navigator.serviceWorker.register("/sw.js").catch(() => {}); });
  window.addEventListener("beforeinstallprompt", (e) => { e.preventDefault(); deferred = e; ping(); });
  window.addEventListener("appinstalled", () => { deferred = null; ping(); });
}

export const onPwaChange = (f) => { subs.add(f); return () => subs.delete(f); };
export const canInstall = () => !!deferred;
export const standalone = () => window.matchMedia?.("(display-mode: standalone)").matches || window.navigator.standalone === true;
export const isIos = () => /iphone|ipad|ipod/i.test(navigator.userAgent) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
export async function install() {
  if (!deferred) return false;
  deferred.prompt();
  const { outcome } = await deferred.userChoice;
  deferred = null; ping();
  return outcome === "accepted";
}

export const pushSupported = () => "serviceWorker" in navigator && "PushManager" in window && "Notification" in window && window.isSecureContext;

const keyBytes = (b64) => {
  const s = atob((b64 + "=".repeat((4 - (b64.length % 4)) % 4)).replace(/-/g, "+").replace(/_/g, "/"));
  return Uint8Array.from(s, (c) => c.charCodeAt(0));
};

async function current() {
  const reg = await navigator.serviceWorker.getRegistration("/");
  return reg ? reg.pushManager.getSubscription() : null;
}

/* "on" | "off" | "blocked" | "unsupported" */
export async function pushState() {
  if (!pushSupported()) return "unsupported";
  if (Notification.permission === "denied") return "blocked";
  return (await current()) ? "on" : "off";
}

export async function enablePush() {
  const { key, enabled } = await api("/api/push/key");
  if (!enabled || !key) throw new Error("Push notifications are switched off on this server.");
  if ((await Notification.requestPermission()) !== "granted") return "blocked";
  const reg = await navigator.serviceWorker.register("/sw.js");
  await navigator.serviceWorker.ready;
  const sub = (await reg.pushManager.getSubscription()) || await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: keyBytes(key) });
  await api("/api/push/subscribe", { method: "POST", body: sub.toJSON() });
  return "on";
}

export async function disablePush() {
  const sub = pushSupported() ? await current() : null;
  if (!sub) return "off";
  await api("/api/push/unsubscribe", { method: "POST", body: { endpoint: sub.endpoint } }).catch(() => {});
  await sub.unsubscribe().catch(() => {});
  return "off";
}
