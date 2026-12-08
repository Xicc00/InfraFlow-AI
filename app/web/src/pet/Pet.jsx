/* Flower — the assistant who lives in the bottom corner of the app.
   Click: chat · drag/throw: she flies and bounces · right-click / long-press: menu · rub her head: she giggles.
   She shows open tasks and suggests the next step when nobody has touched the page for a while, falls asleep after a few
   minutes, wakes up on activity, and reacts to what happens in the app (thinking while answering, cheering on success).
   Character and animations: dsh-pet (CC BY-NC-SA 4.0) — see infraflow/pet/LICENSE.md. */
import { useCallback, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { LuBot } from "react-icons/lu";
import { getLang, t } from "../i18n.js";
import { api, go } from "../lib.jsx";
import PetEngine from "./engine.js";
import PetPanel from "./PetPanel.jsx";
import { BODY_L, BODY_R, BODY_T, FEET, VH, VW } from "./anims.js";
import { load } from "./player.js";
import { fill, HELLO, LINES, PAGE_TIP, PET_NAME, SUGGEST } from "./texts.js";

const PREF = "infraflow-pet";
const SIZES = { s: 0.48, m: 0.6, l: 0.76 };
/* idle times; a test (or a curious admin) can shorten them: localStorage["infraflow-pet-timing"] = '{"suggest":3000,"sleep":9000}' */
const TIMING = (() => { try { return JSON.parse(localStorage.getItem("infraflow-pet-timing") || "{}"); } catch { return {}; } })();
const IDLE_SUGGEST = TIMING.suggest || 75 * 1000, IDLE_SLEEP = TIMING.sleep || 4 * 60 * 1000, SLEEP_TALK = TIMING.talk || 70 * 1000;
const WATCH = ["approvals", "trips", "answers", "tickets", "payments"];

const pick = (l) => l[Math.floor(Math.random() * l.length)];

function readPrefs() {
  const def = { size: window.innerWidth < 640 ? "s" : "m", calm: false, hidden: false };
  try { return { ...def, ...JSON.parse(localStorage.getItem(PREF) || "{}") }; } catch { return def; }
}

/* ASSISTANT_CHARACTER=simple (any commercial installation): the same chat and tasks behind a plain button — the
   dsh-pet artwork is licensed for non-commercial use only and is then neither shown nor served. */
export default function Pet({ character = "flower", ...props }) {
  return character === "simple" ? <SimpleAssistant {...props} /> : <Flower {...props} />;
}

function SimpleAssistant({ user, page = "home", aiOn = false }) {
  const [panel, setPanel] = useState(null);
  const [status, setStatus] = useState(null);
  const engine = useRef(null);
  const loadStatus = useCallback(async () => {
    if (!user || document.hidden) return;
    try { setStatus(await api("/api/pet/status")); } catch { /* offline: keep the last status */ }
  }, [user]);
  useEffect(() => { loadStatus(); }, [page, user && user.id]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { const i = setInterval(loadStatus, 60000); return () => clearInterval(i); }, [loadStatus]);
  useEffect(() => {                       // room under the last buttons of a page, so the corner button never covers them
    if (!user) return undefined;
    document.body.classList.add("with-assistant");
    return () => document.body.classList.remove("with-assistant");
  }, [user]);
  if (!user) return null;
  const n = status ? status.suggestions.length : 0;
  return (
    <>
      {!panel && <button type="button" className="assistant-btn" onClick={() => setPanel(n ? "tasks" : "chat")}
        aria-label={t("Open the assistant")} title={t("Open the assistant")}><LuBot />{n > 0 && <em>{n}</em>}</button>}
      {panel && createPortal(
        <PetPanel tab={panel} setTab={setPanel} onClose={() => setPanel(null)} user={user} page={page} aiOn={aiOn} status={status}
          reload={loadStatus} engine={engine} rightHalf anchor={null} onMenu={null} simple lang={getLang()} />, document.body)}
    </>
  );
}

function Flower({ user, page = "home", aiOn = false }) {
  const [prefs, setPrefsState] = useState(readPrefs);
  const [bubble, setBubble] = useState(null);           // { text, action?: { label, run } }
  const [panel, setPanel] = useState(null);             // null | "chat" | "tasks"
  const [menu, setMenu] = useState(null);               // { x, y }
  const [sleeping, setSleeping] = useState(false);
  const [status, setStatus] = useState(null);
  const [hearts, setHearts] = useState(0);
  const root = useRef(null), squash = useRef(null), canvas = useRef(null), eng = useRef(null);
  const st = useRef({ lastActive: Date.now(), suggested: false, lastDream: 0, rub: [], rubAt: 0, lastToast: 0, prev: null, press: null });
  const reduced = typeof window !== "undefined" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const name = PET_NAME;
  const statusRef = useRef(null);

  /* intro (first visit this session) · hello (page opened again) · back (returned to the tab) */
  const greet = (kind) => {
    if (!user) return say(t("Hi! I'm {pet}. Sign in and I'll show your tasks and answer your questions.", { pet: PET_NAME }));
    if (kind === "intro") return say(t("Hi {name}! I'm {pet}. Click me to chat or to see your tasks.", { name: user.name, pet: PET_NAME }));
    if (prefsRef.current.calm || stRef().panelOpen) return undefined;
    const ask = { label: t("Ask {pet}", { pet: PET_NAME }), run: () => setPanel("chat") };
    const tip = statusRef.current && statusRef.current.suggestions[0];
    if (tip && Math.random() < 0.5) {
      return say(t(HELLO.task, { name: user.name, tip: fill(SUGGEST[tip.key], tip.vals) }), { ms: 12000, action: { label: t("Go"), run: () => go(tip.link) } });
    }
    const h = new Date().getHours();
    const line = kind === "back" ? pick(HELLO.back)
      : Math.random() < 0.5 ? pick(HELLO.casual) : HELLO[h >= 5 && h < 11 ? "morning" : h < 17 ? "afternoon" : h < 22 ? "evening" : "night"];
    return say(t(line, { name: user.name }), { ms: 9000, action: ask });
  };
  const prefsRef = useRef(prefs); prefsRef.current = prefs;
  const panelRef = useRef(panel); panelRef.current = panel;
  const stRef = () => ({ panelOpen: !!panelRef.current });

  const setPrefs = (p) => setPrefsState((x) => { const n = { ...x, ...p }; try { localStorage.setItem(PREF, JSON.stringify(n)); } catch { /* private mode */ } return n; });

  const say = useCallback((text, opts = {}) => {
    clearTimeout(st.current.bubbleT);
    setBubble({ text, action: opts.action, id: Math.random() });
    st.current.bubbleT = setTimeout(() => setBubble(null), opts.ms || Math.min(14000, 4000 + text.length * 70));
  }, []);

  /* ---- the engine lives as long as she is shown ---- */
  useEffect(() => {
    if (prefs.hidden) return undefined;
    const e = new PetEngine({ root: root.current, squash: squash.current, canvas: canvas.current, scale: SIZES[prefs.size] || SIZES.m,
      calm: prefs.calm, reduced, onState: (s) => {
        if ("sleeping" in s) setSleeping(s.sleeping);
        if (s.landed === "hard") say(t(pick(LINES.dizzy)));
      } });
    eng.current = e;
    // a greeting every time the page is opened: an introduction the first time this session, then an offer to help or a
    // casual hello (time of day, or the most useful next step); again when someone comes back to the tab after a while
    let first = true;
    try { first = sessionStorage.getItem("infraflow-pet-hi") !== (user ? String(user.id) : "out"); } catch { /* private mode */ }
    try { sessionStorage.setItem("infraflow-pet-hi", user ? String(user.id) : "out"); } catch { /* private mode */ }
    e.start(first ? "curtsy" : prefs.calm ? null : "click-wave");
    const greetT = setTimeout(() => greet(first ? "intro" : "hello"), first ? 900 : 1500);
    ["idle", "click-hop", "click-wave", "dragged", "thinking", "chat-screen"].forEach((n) => load(n).catch(() => {}));   // warm the cache
    let hiddenAt = 0;
    const vis = () => {
      e.pause(document.hidden);
      if (document.hidden) { hiddenAt = Date.now(); return; }
      if (hiddenAt && Date.now() - hiddenAt > 30000 && !e.sleeping) { e.react("click-wave", "greet"); setTimeout(() => greet("back"), 700); }
      hiddenAt = 0;
    };
    document.addEventListener("visibilitychange", vis);
    return () => { clearTimeout(greetT); document.removeEventListener("visibilitychange", vis); e.destroy(); eng.current = null; };
  }, [prefs.hidden, user && user.id]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {                       // room under the last buttons of a page (Reject, Return, Save…) to scroll them above her
    if (prefs.hidden) return undefined;
    const cls = `with-pet-${prefs.size || "m"}`;
    document.body.classList.add(cls);
    return () => document.body.classList.remove(cls);
  }, [prefs.hidden, prefs.size]);
  useEffect(() => { if (eng.current) eng.current.setScale(SIZES[prefs.size] || SIZES.m); }, [prefs.size]);
  useEffect(() => { if (eng.current) eng.current.setCalm(prefs.calm); }, [prefs.calm]);
  useEffect(() => { if (eng.current) eng.current.setPanelOpen(!!panel); if (panel) setBubble(null); }, [panel]);

  /* ---- tasks: on page change, every minute, and when something new arrives ---- */
  const loadStatus = useCallback(async () => {
    if (!user || document.hidden) return;
    try {
      const s = await api("/api/pet/status");
      const prev = st.current.prev;
      st.current.prev = s;
      statusRef.current = s;
      setStatus(s);
      if (prev && eng.current && !panel) {
        const grew = WATCH.find((k) => (s.tasks[k] || 0) > (prev.tasks[k] || 0));
        const tip = grew && s.suggestions.find((x) => x.key === `s_${grew}`);
        if (tip) { eng.current.work("waiting"); say(`${t("New!")} ${fill(SUGGEST[tip.key], tip.vals)}`, { action: { label: t("Open"), run: () => go(tip.link) } }); }
      }
    } catch { /* offline: keep the last status */ }
  }, [user, panel, say]);
  useEffect(() => { loadStatus(); }, [page, user && user.id]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { const i = setInterval(loadStatus, 60000); return () => clearInterval(i); }, [loadStatus]);

  /* ---- idle: suggest the next step, then fall asleep; any activity wakes her ---- */
  useEffect(() => {
    if (prefs.hidden) return undefined;
    const active = () => {
      const s = st.current;
      s.lastActive = Date.now(); s.suggested = false;
      if (eng.current && eng.current.sleeping && !s.waking) {
        s.waking = true; eng.current.wake(); say(t(pick(LINES.wake)), { ms: 3500 });
        setTimeout(() => { s.waking = false; }, 4000);
      }
    };
    const evs = ["pointerdown", "keydown", "wheel", "touchstart"];
    let moveAt = 0;
    const moved = () => { const n = Date.now(); if (n - moveAt > 1000) { moveAt = n; active(); } };
    evs.forEach((e) => window.addEventListener(e, active, { passive: true }));
    window.addEventListener("pointermove", moved, { passive: true });
    const timer = setInterval(() => {
      const s = st.current, e = eng.current;
      if (!e || document.hidden) return;
      const idle = Date.now() - s.lastActive;
      if (idle > IDLE_SLEEP && !e.sleeping && !panel) { e.sleep(); say(t(pick(LINES.sleep)), { ms: 4000 }); s.lastDream = Date.now(); return; }
      if (e.sleeping && !prefs.calm && Date.now() - s.lastDream > SLEEP_TALK) { s.lastDream = Date.now(); say(t(pick(LINES.dream)), { ms: 5000 }); return; }
      if (idle > IDLE_SUGGEST && !s.suggested && !e.sleeping && !panel && !prefs.calm) {
        s.suggested = true;
        const tip = status && status.suggestions[0];
        e.work("talk");
        if (tip) say(fill(SUGGEST[tip.key], tip.vals), { ms: 15000, action: { label: t("Go"), run: () => go(tip.link) } });
        else if (PAGE_TIP[page]) say(t(PAGE_TIP[page]), { ms: 12000 });
      }
    }, TIMING.suggest ? 500 : 5000);
    return () => { evs.forEach((e) => window.removeEventListener(e, active)); window.removeEventListener("pointermove", moved); clearInterval(timer); };
  }, [prefs.hidden, prefs.calm, panel, status, page, say]);

  /* ---- reactions to the app: a success notice → she cheers, an error → she sighs ---- */
  useEffect(() => {
    const f = (ev) => {
      const e = eng.current, s = st.current;
      if (!e || e.sleeping || panel || Date.now() - s.lastToast < 8000) return;
      s.lastToast = Date.now();
      e.work(ev.detail && (ev.detail.kind === "bad" || ev.detail.kind === "warn") ? "error" : "success");
      setTimeout(loadStatus, 600);
    };
    window.addEventListener("infraflow:toast", f);
    return () => window.removeEventListener("infraflow:toast", f);
  }, [panel, loadStatus]);

  /* ---- pointer on her body ---- */
  const onDown = (ev) => {
    if (ev.button === 2) return;
    ev.stopPropagation();                                   // her own "wake up" handling below, not the page-activity one
    ev.currentTarget.setPointerCapture(ev.pointerId);
    const s = st.current;
    s.lastActive = Date.now(); s.suggested = false;
    s.press = { t: Date.now(), x: ev.clientX, y: ev.clientY, asleep: eng.current.sleeping };
    eng.current.down(ev.clientX, ev.clientY);
    setMenu(null);
    clearTimeout(s.longT);
    if (ev.pointerType !== "mouse") s.longT = setTimeout(() => { if (eng.current && eng.current.mode !== "drag") { eng.current.up(); s.press = null; setMenu({ x: ev.clientX, y: ev.clientY }); } }, 550);
  };
  const onMove = (ev) => {
    const e = eng.current; if (!e) return;
    if (e.move(ev.clientX, ev.clientY)) { clearTimeout(st.current.longT); setBubble(null); return; }
    if (ev.buttons || e.sleeping) return;
    // rubbing her head: four quick changes of direction over the upper body → giggle + hearts
    const s = st.current, r = root.current.getBoundingClientRect();
    if (ev.clientY > r.top + (BODY_T + 0.32) * e.H) { s.rub = []; return; }
    const now = Date.now();
    s.rub = s.rub.filter((p) => now - p.t < 1200); s.rub.push({ t: now, x: ev.clientX });
    let turns = 0;
    for (let i = 2; i < s.rub.length; i++) if ((s.rub[i].x - s.rub[i - 1].x) * (s.rub[i - 1].x - s.rub[i - 2].x) < 0) turns++;
    if (turns >= 4 && now - s.rubAt > 6000) {
      s.rubAt = now; s.rub = [];
      e.react("click-giggle", "click"); setHearts((h) => h + 1); say(t(pick(LINES.pet)), { ms: 3000 });
    }
  };
  const onUp = (ev) => {
    const e = eng.current, s = st.current; if (!e) return;
    clearTimeout(s.longT);
    if (!s.press) return;
    const thrown = e.up(), asleep = s.press.asleep;
    s.press = null;
    if (thrown || ev.type === "pointercancel") return;
    if (asleep || e.sleeping) { e.wake(); say(t(pick(LINES.wake)), { ms: 3000 }); return; }
    if (user) { setPanel((p) => (p ? null : "chat")); if (!panel) e.click(); }
    else { e.click(); say(t("Sign in first — then I can answer questions and show your tasks.")); }
  };
  const onKey = (ev) => {
    if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); if (user) setPanel((p) => (p ? null : "chat")); eng.current && eng.current.click(); }
    if (ev.key === "ContextMenu" || (ev.shiftKey && ev.key === "F10")) { ev.preventDefault(); const r = ev.currentTarget.getBoundingClientRect(); setMenu({ x: r.left, y: r.top }); }
  };

  if (prefs.hidden) {
    return <button className="pet-restore" onClick={() => setPrefs({ hidden: false })} title={t("Show {pet}", { pet: name })} aria-label={t("Show {pet}", { pet: name })}>
      <img src="/pet/avatar.png" alt="" /></button>;
  }

  const k = SIZES[prefs.size] || SIZES.m, W = VW * k, H = VH * k;
  const e = eng.current;
  const rightHalf = e ? e.center > window.innerWidth / 2 : true;
  const menuItems = [
    user && [t("Chat"), () => setPanel("chat")],
    user && [t("My tasks"), () => setPanel("tasks")],
    sleeping ? [t("Wake up"), () => eng.current.wake()] : [t("Sleep"), () => { eng.current.sleep(); say(t(pick(LINES.sleep)), { ms: 3500 }); }],
    [t("Do a trick"), () => eng.current.trick()],
    [prefs.calm ? t("Quiet mode: on") : t("Quiet mode: off"), () => setPrefs({ calm: !prefs.calm })],
    [t("Size: {s}", { s: { s: t("Small"), m: t("Medium"), l: t("Large") }[prefs.size] }), () => setPrefs({ size: { s: "m", m: "l", l: "s" }[prefs.size] || "m" })],
    [t("Back to the corner"), () => eng.current.backToCorner()],
    [t("Hide {pet}", { pet: name }), () => { setPanel(null); setPrefs({ hidden: true }); }],
    // the licence (CC BY-NC-SA 4.0) asks for credit: kept here, out of the way, and in infraflow/pet/LICENSE.md
    [t("Character credits"), () => say(t("Character art: {credit}", { credit: "溟月 (@上善无形, @ZipZipPipe) · dsh-pet · CC BY-NC-SA 4.0" }), { ms: 9000 })],
  ].filter(Boolean);

  return (
    <>
      <div className={`pet ${sleeping ? "sleeping" : ""} ${rightHalf ? "on-right" : "on-left"}`} ref={root} style={{ width: W, height: H }}>
        <div className="pet-squash" ref={squash} style={{ transformOrigin: `50% ${FEET * 100}%` }}>
          <canvas className="pet-canvas" ref={canvas} aria-hidden="true" />
        </div>
        <button type="button" className="pet-hit" aria-label={user ? t("{pet} — click to chat, right-click for the menu", { pet: name }) : name}
          style={{ left: BODY_L * W, width: (BODY_R - BODY_L) * W, top: BODY_T * H, height: (FEET - BODY_T) * H }}
          onPointerDown={onDown} onPointerMove={onMove} onPointerUp={onUp} onPointerCancel={onUp} onKeyDown={onKey}
          onContextMenu={(ev) => { ev.preventDefault(); setMenu({ x: ev.clientX, y: ev.clientY }); }} />
        {hearts > 0 && <span key={hearts} className="pet-hearts" style={{ left: 0.5 * W, top: BODY_T * H }} aria-hidden="true"><i>♥</i><i>♥</i><i>♥</i></span>}
        {sleeping && <span className="pet-zzz" style={{ left: 0.62 * W, top: (BODY_T + 0.05) * H }} aria-hidden="true"><i>z</i><i>z</i><i>Z</i></span>}
        {bubble && !panel && (
          <div className={`pet-bubble ${rightHalf ? "r" : "l"}`} key={bubble.id} style={{ bottom: (1 - BODY_T) * H + 2 }} role="status">
            <span>{bubble.text}</span>
            {bubble.action && <button type="button" onClick={() => { bubble.action.run(); setBubble(null); }}>{bubble.action.label}</button>}
            <button type="button" className="x" onClick={() => setBubble(null)} aria-label={t("Close")}>×</button>
          </div>
        )}
      </div>
      {menu && createPortal(
        <div className="pet-menu-bg" onPointerDown={() => setMenu(null)} onContextMenu={(ev) => { ev.preventDefault(); setMenu(null); }}>
          <div className="pet-menu" role="menu" style={{ left: Math.min(menu.x, window.innerWidth - 220), top: Math.max(8, Math.min(menu.y - 10, window.innerHeight - 40 * menuItems.length - 24)) }}
            onPointerDown={(ev) => ev.stopPropagation()} onKeyDown={(ev) => { if (ev.key === "Escape") setMenu(null); }}>
            {menuItems.map(([label, run], i) => (
              <button key={i} role="menuitem" autoFocus={i === 0} onClick={() => { setMenu(null); run(); }}>{label}</button>
            ))}
          </div>
        </div>, document.body)}
      {panel && user && createPortal(
        <PetPanel tab={panel} setTab={setPanel} onClose={() => setPanel(null)} user={user} page={page} aiOn={aiOn} status={status}
          reload={loadStatus} engine={eng} rightHalf={rightHalf} anchor={e ? { x: e.x, y: e.y, W, H } : null} onMenu={(x, y) => setMenu({ x, y })} lang={getLang()} />,
        document.body)}
    </>
  );
}
