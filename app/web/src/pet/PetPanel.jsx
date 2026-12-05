/* The window next to the assistant: Chat (replies type out while she talks; sources cited) and Tasks (open work with
   rolling counters, each trip/report on a four-step line, and suggested next steps). The chat lasts for the browser
   session and survives page changes and closing the window; signing out clears it. */
import { useEffect, useReducer, useRef, useState } from "react";
import { LuSend, LuX, LuEllipsis, LuArrowRight, LuMessageCircle, LuListChecks } from "react-icons/lu";
import { t } from "../i18n.js";
import { api, go } from "../lib.jsx";
import { CHIPS, fill, JOURNEY, PET_NAME, STAGES, SUGGEST, TILE, TILES_BY_ROLE } from "./texts.js";
import { BODY_L, BODY_R, BODY_T } from "./anims.js";

/* ---------------- chat store (module level, so a reply that arrives after the window closed is kept) ---------------- */
const store = { uid: null, msgs: [], pending: false, subs: new Set(), seen: new Set() };
const key = () => `infraflow-pet-chat-${store.uid}`;
function useStore(uid) {
  const [, force] = useReducer((x) => x + 1, 0);
  if (store.uid !== uid) {
    store.uid = uid;
    try { store.msgs = JSON.parse(sessionStorage.getItem(key()) || "[]"); } catch { store.msgs = []; }
    store.msgs.forEach((m) => store.seen.add(m.id));
  }
  useEffect(() => { store.subs.add(force); return () => { store.subs.delete(force); }; }, []);
  return store;
}
function save() {
  store.msgs = store.msgs.slice(-30);
  try { sessionStorage.setItem(key(), JSON.stringify(store.msgs.filter((m) => m.kind !== "error"))); } catch { /* private mode */ }
  store.subs.forEach((f) => f());
}
if (typeof window !== "undefined") {
  window.addEventListener("infraflow:logout", () => {
    try { Object.keys(sessionStorage).filter((k) => k.startsWith("infraflow-pet-chat-")).forEach((k) => sessionStorage.removeItem(k)); } catch { /* ignore */ }
    store.msgs = []; store.uid = null;
  });
}
const newId = () => `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;

async function send(text, { engine, page, reload }) {
  store.msgs.push({ role: "user", text, id: newId() }); store.pending = true; save();
  const e = engine.current;
  if (e) e.work("thinking");
  try {
    const history = store.msgs.slice(0, -1).filter((m) => !m.kind).slice(-8).map(({ role, text: x }) => ({ role, text: x }));
    const r = await api("/api/pet/chat", { method: "POST", body: { message: text, history, page } });
    store.msgs.push({ role: "pet", text: r.reply, sources: r.sources || [], show: r.show, note: r.note, offline: r.engine === "offline", id: newId() });
    if (engine.current) engine.current.work("talk");
    if (r.show === "tasks") reload();
  } catch (x) {
    store.msgs.push({ role: "pet", kind: "error", text: x.message, retry: text, id: newId() });
    if (engine.current) engine.current.work("error");
  } finally { store.pending = false; save(); }
}

/* ---------------- small pieces ---------------- */
function Typed({ text, animate }) {
  const [n, setN] = useState(animate ? 0 : text.length);
  useEffect(() => {
    if (!animate) return undefined;
    let i = 0, timer;
    const per = Math.max(1, Math.round(text.length / 110));
    const step = () => { i = Math.min(text.length, i + per); setN(i); if (i < text.length) timer = setTimeout(step, /[。！？.!?\n]/.test(text[i - 1]) ? 140 : 24); };
    timer = setTimeout(step, 80);
    return () => clearTimeout(timer);
  }, []); // eslint-disable-line react-hooks/exhaustive-deps
  return <>{text.slice(0, n)}{n < text.length && <i className="pet-caret" aria-hidden="true" />}</>;
}

/* the whale widget's rolling digits */
export function RollNum({ value }) {
  const [shown, setShown] = useState(0);
  useEffect(() => { const r = requestAnimationFrame(() => setShown(value || 0)); return () => cancelAnimationFrame(r); }, [value]);
  const digits = String(Math.max(0, shown)).split("");
  return (
    <span className="roll" aria-label={String(value || 0)}>
      {digits.map((d, i) => (
        <span key={digits.length - i} className="roll-d" aria-hidden="true">
          <span style={{ transform: `translateY(${-Number(d) * 10}%)` }}>{"0123456789".split("").map((x) => <i key={x}>{x}</i>)}</span>
        </span>
      ))}
    </span>
  );
}

function Tasks({ status, user, compact, onOpen }) {
  if (!status) return <p className="muted small">{t("Loading…")}</p>;
  const keys = [...(TILES_BY_ROLE[user.role] || TILES_BY_ROLE.employee)];
  Object.entries(status.tasks).forEach(([k, n]) => { if (n && !keys.includes(k) && TILE[k] && keys.length < 6) keys.push(k); });
  const tips = status.suggestions;
  const nav = (link) => { if (link) { go(link); onOpen && onOpen(); } };
  return (
    <div className={`pet-tasks ${compact ? "compact" : ""}`}>
      <div className="pet-tiles">
        {keys.slice(0, compact ? 4 : 6).map((k) => (
          <button key={k} type="button" className={`pet-tile ${status.tasks[k] ? "has" : ""}`} onClick={() => nav(TILE[k][1])} disabled={!TILE[k][1]}>
            <b><RollNum value={status.tasks[k] || 0} /></b><span>{t(TILE[k][0])}</span>
          </button>
        ))}
      </div>
      {!compact && status.journeys.length > 0 && (
        <section>
          <h4>{t("Trips and reports")}</h4>
          {status.journeys.map((j, i) => (
            <button key={i} type="button" className={`pet-journey s-${j.state}`} onClick={() => nav(j.link)}>
              <span className="pj-top"><b>{j.title}</b>{j.code && <code>{j.code}</code>}</span>
              <span className="pj-steps" aria-label={t(STAGES[Math.min(j.stage, 3)])}>
                {STAGES.map((s, n) => <i key={s} className={n < j.stage || j.stage === 4 ? "done" : n === j.stage ? "now" : ""} title={t(s)} />)}
              </span>
              <small>{fill(JOURNEY[j.key], j.vals)}</small>
            </button>
          ))}
          <div className="pj-legend" aria-hidden="true">{STAGES.map((s) => <span key={s}>{t(s)}</span>)}</div>
        </section>
      )}
      {tips.length > 0 ? (
        <section>
          {!compact && <h4>{t("Suggested next steps")}</h4>}
          {tips.slice(0, compact ? 2 : 6).map((s, i) => (
            <button key={i} type="button" className="pet-tip" onClick={() => nav(s.link)}><span>{fill(SUGGEST[s.key], s.vals)}</span><LuArrowRight /></button>
          ))}
        </section>
      ) : <p className="pet-clear">{t("All clear — nothing is waiting for you.")}</p>}
    </div>
  );
}

export default function PetPanel({ tab, setTab, onClose, user, page, aiOn, status, reload, engine, rightHalf, anchor, onMenu }) {
  const s = useStore(user.id);
  const [text, setText] = useState("");
  const list = useRef(null), input = useRef(null), box = useRef(null);
  const ctx = { engine, page, reload };

  useEffect(() => { if (tab === "tasks") reload(); }, [tab]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {                      // new reply: show its start; otherwise stay at the bottom
    const el = list.current; if (!el) return;
    const all = el.querySelectorAll(".pet-msg"), last = all[all.length - 1], m = s.msgs[s.msgs.length - 1];
    el.scrollTop = m && m.role === "pet" && !s.pending && last ? Math.max(0, last.offsetTop - el.offsetTop - 60) : el.scrollHeight;
  }, [s.msgs.length, s.pending, tab]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (tab === "chat" && input.current && window.innerWidth >= 640) input.current.focus(); }, [tab]);
  useEffect(() => {
    const esc = (e) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", esc);
    return () => window.removeEventListener("keydown", esc);
  }, [onClose]);
  useEffect(() => () => { s.msgs.forEach((m) => s.seen.add(m.id)); }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const submit = (q) => {
    const v = (q ?? text).trim();
    if (!v || s.pending) return;
    setText(""); send(v, ctx);
  };

  // place the window beside her (desktop) or as a sheet at the bottom (phones)
  const style = {};
  if (window.innerWidth >= 640 && anchor) {
    const vw = window.innerWidth, vh = window.innerHeight;
    const bodyL = anchor.x + BODY_L * anchor.W, bodyR = anchor.x + BODY_R * anchor.W, headY = anchor.y + BODY_T * anchor.H;
    const room = rightHalf ? bodyL - 16 : vw - bodyR - 16;
    if (room >= 380) { if (rightHalf) style.right = Math.max(12, vw - bodyL + 6); else style.left = Math.max(12, bodyR + 6); style.bottom = 14; }
    else { if (rightHalf) style.right = 12; else style.left = 12; style.bottom = Math.max(14, vh - headY + 6); }
  }
  const chips = CHIPS[user.role] || CHIPS.employee;
  const firstName = user.name;

  return (
    <div className="pet-panel" role="dialog" aria-label={t("Chat with {pet}", { pet: PET_NAME })} style={style} ref={box}>
      <header>
        <img src="/pet/avatar.png" alt="" className="pet-av" />
        <div className="pet-who"><b>{PET_NAME}</b><small><i className={aiOn ? "on" : "off"} />{aiOn ? t("InfraFlow assistant") : t("AI offline")}</small></div>
        <div className="pet-tabs" role="tablist">
          <button role="tab" aria-selected={tab === "chat"} className={tab === "chat" ? "on" : ""} onClick={() => setTab("chat")}><LuMessageCircle /><span>{t("Chat")}</span></button>
          <button role="tab" aria-selected={tab === "tasks"} className={tab === "tasks" ? "on" : ""} onClick={() => setTab("tasks")}><LuListChecks /><span>{t("Tasks")}</span>
            {status && status.suggestions.length > 0 && <em>{status.suggestions.length}</em>}</button>
        </div>
        <button className="icon-btn" onClick={(e) => { const r = e.currentTarget.getBoundingClientRect(); onMenu(r.left - 150, r.bottom + 4); }} aria-label={t("More")} title={t("More")}><LuEllipsis /></button>
        <button className="icon-btn" onClick={onClose} aria-label={t("Close")} title={t("Close")}><LuX /></button>
      </header>
      {tab === "tasks" ? (
        <div className="pet-body">
          <p className="pet-hello">{t("Here's where things stand, {name}.", { name: firstName })}</p>
          <Tasks status={status} user={user} />
        </div>
      ) : (
        <>
          <div className="pet-body pet-msgs" ref={list} aria-live="polite">
            {s.msgs.length === 0 && (
              <div className="pet-empty">
                <p className="pet-msg bot">{t("Hi {name}! Ask me about InfraFlow, the travel policy, your tasks — or anything else.", { name: firstName })}</p>
                <div className="pet-chips">{chips.map((c) => <button key={c} type="button" onClick={() => submit(t(c))}>{t(c)}</button>)}</div>
              </div>
            )}
            {s.msgs.map((m) => (
              <div key={m.id} className={`pet-msg ${m.role === "pet" ? "bot" : "user"} ${m.kind || ""}`}>
                {m.kind === "error" ? (
                  <>{m.text} <button type="button" className="link" onClick={() => { store.msgs = store.msgs.filter((x) => x.id !== m.id); submit(m.retry); }}>{t("Try again")}</button></>
                ) : m.role === "pet" ? <Typed text={m.text} animate={!s.seen.has(m.id)} /> : m.text}
                {m.note && <small className="pet-note">{t(m.note)}</small>}
                {m.sources && m.sources.length > 0 && (
                  <span className="pet-src">{m.sources.map((x) => <code key={x.ref} title={x.title}>{x.ref}</code>)}<span>{m.sources[0].title}</span></span>
                )}
                {m.show === "tasks" && <div className="pet-inline"><Tasks status={status} user={user} compact onOpen={onClose} />
                  <button type="button" className="link" onClick={() => setTab("tasks")}>{t("All tasks")} →</button></div>}
              </div>
            ))}
            {s.pending && <div className="pet-msg bot typing" aria-label={t("Thinking…")}><i /><i /><i /></div>}
          </div>
          <form className="pet-input" onSubmit={(e) => { e.preventDefault(); submit(); }}>
            <textarea ref={input} rows={1} value={text} maxLength={800} placeholder={t("Ask me anything…")} aria-label={t("Message")}
              onChange={(e) => setText(e.target.value)}
              onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); submit(); } }} />
            <button type="submit" className="pet-send" disabled={!text.trim() || s.pending} aria-label={t("Send")} title={t("Send")}><LuSend /></button>
          </form>
          {s.msgs.length > 0 && <button type="button" className="pet-clearchat link" onClick={() => { store.msgs = []; save(); }}>{t("Clear chat")}</button>}
        </>
      )}
      <footer className="pet-credit">
        {t("Character")}: 溟月 (@上善无形, @ZipZipPipe) · <a href="https://github.com/PC2005-cloud/dsh-pet" target="_blank" rel="noreferrer">dsh-pet</a> · CC BY-NC-SA 4.0
      </footer>
    </div>
  );
}
