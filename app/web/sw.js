/* InfraFlow AI service worker: the app opens from the home screen and shows push notifications.
   - pages: network first (a fresh app after every deploy); offline, the last app shell that was seen
   - app-<hash>.js / style-<hash>.css / fonts / icons: kept once fetched (their names change when they change)
   - /api/ and receipt files are never cached: answers, amounts and receipts stay on the server */
const SHELL = "infraflow-shell-v1";
const ASSETS = "infraflow-assets-v1";

self.addEventListener("install", (e) => { self.skipWaiting(); e.waitUntil(caches.open(SHELL).then((c) => c.add("/").catch(() => {}))); });
self.addEventListener("activate", (e) => {
  e.waitUntil((async () => {
    for (const k of await caches.keys()) if (![SHELL, ASSETS].includes(k)) await caches.delete(k);
    await self.clients.claim();
  })());
});

self.addEventListener("fetch", (e) => {
  const req = e.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin || url.pathname.startsWith("/api/") || url.pathname.startsWith("/pet/")) return;
  if (req.mode === "navigate") {
    e.respondWith((async () => {
      try {
        const res = await fetch(req);
        if (res.ok) (await caches.open(SHELL)).put("/", res.clone());
        return res;
      } catch {
        return (await caches.match("/")) || new Response("Offline", { status: 503, headers: { "Content-Type": "text/plain" } });
      }
    })());
    return;
  }
  if (/^\/(app|style|chunk)-[A-Z0-9]{8}\.(js|css)$/.test(url.pathname) || url.pathname.startsWith("/fonts/") || url.pathname.startsWith("/icons/")) {
    e.respondWith((async () => {
      const hit = await caches.match(req);
      if (hit) return hit;
      const res = await fetch(req);
      if (res.ok) (await caches.open(ASSETS)).put(req, res.clone());
      return res;
    })());
  }
});

/* a push from the server: { title, body, url, tag } (encrypted end to end; only this browser can read it) */
self.addEventListener("push", (e) => {
  let d = {};
  try { d = e.data ? e.data.json() : {}; } catch { d = { title: "InfraFlow AI", body: e.data ? e.data.text() : "" }; }
  e.waitUntil(self.registration.showNotification(d.title || "InfraFlow AI", {
    body: d.body || "", tag: d.tag || undefined, data: { url: d.url || "/" }, icon: "/icons/icon-192.png", badge: "/icons/badge-96.png",
  }));
});

self.addEventListener("notificationclick", (e) => {
  e.notification.close();
  const target = new URL((e.notification.data && e.notification.data.url) || "/", self.location.origin).href;
  e.waitUntil((async () => {
    const wins = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
    const same = wins.find((w) => new URL(w.url).origin === self.location.origin);
    if (same) { await same.focus(); return same.navigate ? same.navigate(target) : undefined; }
    return self.clients.openWindow(target);
  })());
});
