import { t, tj } from "../i18n.js";
import { useEffect, useRef, useState } from "react";
import { LuSend, LuBot, LuBookOpen, LuInbox, LuLanguages, LuTriangleAlert, LuFileText, LuSparkles, LuMessageSquarePlus, LuCornerDownRight } from "react-icons/lu";
import { api, apiStream, toast, useApi, useApp } from "../lib.jsx";
import { Answer, Btn, CsatButtons, Field, Modal, PageHead, Pill, SourceText, Typing, useTypewriter } from "../ui.jsx";

function Typed({ text, fresh, onCite, onGrow, children }) {
  const [shown, done] = useTypewriter(text, fresh);
  useEffect(() => { if (fresh && onGrow) onGrow(); }, [shown.length, done]); // eslint-disable-line react-hooks/exhaustive-deps
  return <>{<Answer text={shown} onCite={onCite} />}{!done && <span className="caret" aria-hidden="true" />}{done && <div className="arrive">{children}</div>}</>;
}

function SourcePanel({ msg, active, setActive }) {
  if (!msg) return <div className="src-empty"><LuBookOpen /><b>{t("Sources appear here")}</b><span className="muted small">{t("Every answer shows the policy sections it used, with the matching words highlighted.")}</span></div>;
  if (!msg.found) return <div className="src-empty"><LuInbox /><b>{t("Not in the documents")}</b><span className="muted small">{t("The AI does not guess. Send the question to the Admin desk — their answer can become an FAQ.")}</span></div>;
  const terms = (msg.tokens || []).concat((msg.glossary || []).map((g) => g.matched));
  return (
    <div className="sources">
      <div className="src-h"><b>{t("Sources used")}</b><span className="muted small">{t(msg.mode === "ai" ? "the AI answered only from these" : "quoted from these")}</span></div>
      {msg.glossary && msg.glossary.length > 0 && (
        <div className="gloss"><LuLanguages /><span>“{msg.glossary[0].matched}” = <b>{msg.glossary[0].term}</b> <span className="muted">{t("(company glossary)")}</span></span></div>
      )}
      {(msg.sources || []).map((s) => (
        <details key={s.ref} open={active === s.ref || (!active && s === msg.sources[0])} className={`src ${active === s.ref ? "hl" : ""}`} onToggle={(e) => e.target.open && setActive(s.ref)}>
          <summary><span className="ref-tag">{s.ref}</span><span className="st">{t(s.title)}</span>{s.kind === "faq" && <Pill kind="info">{t("FAQ")}</Pill>}</summary>
          {s.text ? <SourceText text={s.text} terms={terms} /> : <p className="muted small">{t(s.doc)}</p>}
          <div className="muted small"><LuFileText /> {t(s.doc)}</div>
        </details>
      ))}
    </div>
  );
}

export default function Ask() {
  const { me, config } = useApp();
  const sug = useApi("/api/ask/suggestions");
  const [msgs, setMsgs] = useState([]);
  const [q, setQ] = useState("");
  const [busy, setBusy] = useState(false);
  const [sel, setSel] = useState(null);
  const [active, setActive] = useState(null);
  const [esc, setEsc] = useState(null);
  const [thread, setThread] = useState(null);      // the conversation a follow-up question belongs to
  const box = useRef(null);

  /* Coming back shows the last conversation. Within half an hour it simply goes on; later, a new question starts a new
     conversation (the old one stays above, faded). */
  useEffect(() => {
    api("/api/questions").then((h) => {
      if (!h.length) return;
      const last = h[0];
      const turns = h.filter((x) => x.thread_id === last.thread_id).slice(0, 4).reverse();
      setMsgs(turns.flatMap((x) => [{ role: "user", text: x.text, old: true },
        { role: "bot", id: x.id, answer: x.answer, found: !!x.found, old: true, rated: x.csat, ticket: x.escalated, sources: x.sources || [] }]));
      const age = Date.now() - new Date(String(last.created_at).replace(" ", "T")).getTime();
      if (age >= 0 && age < 30 * 60 * 1000) setThread(last.thread_id);
    }).catch(() => {});
  }, []);
  const newChat = () => { setMsgs([]); setThread(null); setSel(null); setActive(null); };
  useEffect(() => { if (box.current) box.current.scrollTop = box.current.scrollHeight; }, [msgs, busy]);

  const ask = async (text) => {
    const question = (text ?? q).trim();
    if (!question || busy) return;
    setQ(""); setBusy(true);
    const sid = Date.now();
    setMsgs((m) => [...m, { role: "user", text: question }, ...(config.ai_stream ? [{ role: "bot", sid, streaming: true, answer: "" }] : [])]);
    let got = false;
    try {
      let r;
      if (config.ai_stream) {
        try {        // the answer appears as the model writes it; the final text (citations checked) replaces it at the end
          r = await apiStream("/api/ask/stream", { question, thread_id: thread }, (kind, piece) => {
            if (kind === "delta") { got = true; setMsgs((ms) => ms.map((x) => (x.sid === sid ? { ...x, answer: x.answer + piece } : x))); }
          });
        } catch (e) {
          if (e.http || got) throw e;
          r = await api("/api/ask", { method: "POST", body: { question, thread_id: thread } });     // a proxy that cannot stream: one piece
        }
      } else r = await api("/api/ask", { method: "POST", body: { question, thread_id: thread } });
      if (r.thread_id) setThread(r.thread_id);
      const msg = { role: "bot", ...r, fresh: !got };
      setMsgs((m) => (config.ai_stream ? m.map((x) => (x.sid === sid ? msg : x)) : [...m, msg])); setSel(msg); setActive(null);
      if (r.warning) toast(r.warning, "warn");
    } catch (e) {
      setMsgs((m) => [...m.filter((x) => x.sid !== sid), { role: "bot", error: e.message }]); setQ(question);
    }
    setBusy(false);
  };
  const rate = (m, v) => api(`/api/questions/${m.id}/csat`, { method: "POST", body: { csat: v } }).then(() => toast(t("Thanks — ratings help the Admin team improve answers"))).catch((e) => toast(e.message, "bad"));
  const escalate = async (note) => {
    try {
      await api(`/api/questions/${esc.id}/escalate`, { method: "POST", body: { note } });
      setMsgs((m) => m.map((x) => (x === esc ? { ...x, ticket: true } : x)));
      toast(t("Sent to the Admin desk — you'll see the answer under My requests"));
      setEsc(null);
    } catch (e) { toast(e.message, "bad"); }
  };

  return (
    <>
      <PageHead title={t("Ask AI")} sub={t("Travel & Expense Policy and General Affairs Guide · answers only from company documents, with sources")}
        actions={msgs.length > 0 && <Btn size="sm" kind="ghost" icon={LuMessageSquarePlus} onClick={newChat} disabled={busy}>{t("New conversation")}</Btn>} />
      <div className="ask">
        <section className="chat card">
          <div className="msgs" ref={box}>
            <div className="msg bot intro">
              <span className="bot-av"><LuBot /></span>
              <div><p>{tj("Hi {name}! Ask me about limits, receipts, approvals or deadlines. I answer {only} and show which sections I used. English, 한국어 or 中文 are fine.", { name: me.user.name.split(" ")[1] || me.user.name, only: <b>{t("only from the company documents")}</b> })}</p></div>
            </div>
            {msgs.map((m, i) => m.role === "user" ? (
              <div key={i} className={`msg user ${m.old ? "old" : ""}`}><div>{m.text}</div></div>
            ) : (
              <div key={i} className={`msg bot ${sel === m ? "sel" : ""} ${m.old ? "old" : ""}`} onClick={() => !m.error && setSel(m)}>
                <span className="bot-av"><LuBot /></span>
                <div>
                  {m.error ? <p className="bad-c"><LuTriangleAlert /> {m.error}</p> : m.streaming ? (
                    m.answer ? <><Answer text={m.answer} onCite={() => {}} /><span className="caret" aria-hidden="true" /></>
                      : <><Typing /> <span className="muted small">{t("Searching the policy and writing an answer…")}</span></>) : (
                  <Typed text={m.answer} fresh={m.fresh} onGrow={() => { if (box.current) box.current.scrollTop = box.current.scrollHeight; }} onCite={(ref) => { setSel(m); setActive(ref); }}>
                    <div className="msg-meta">
                      {m.followup && !m.old && <Pill title={t("Read together with your previous question")}><LuCornerDownRight /> {t("follow-up")}</Pill>}
                      {!m.old && <span className="muted small">{m.mode === "ai" ? <><LuSparkles /> {m.provider} · {(m.latency_ms / 1000).toFixed(1)}s</> : t(m.provider)}</span>}
                      {m.found && !m.old && (m.sources || []).length > 0 && <button className="link small only-m" onClick={() => setSel(m)}>{t("{n} sources", { n: m.sources.length })}</button>}
                      {!m.old && <CsatButtons value={m.rated} onRate={(v) => rate(m, v)} />}
                      {m.ticket ? <Pill kind="info">{t("Sent to Admin desk")}</Pill> : (
                        <Btn size="sm" kind={m.found ? "ghost" : "primary"} icon={LuInbox} onClick={(e) => { e.stopPropagation(); setEsc(m); }}>
                          {t(m.found ? "Not what I need — ask Admin" : "Ask the Admin desk")}
                        </Btn>
                      )}
                    </div>
                    {sel === m && m.found && (m.sources || []).length > 0 && <div className="only-m inline-src"><SourcePanel msg={m} active={active} setActive={setActive} /></div>}
                  </Typed>
                  )}
                </div>
              </div>
            ))}
            {busy && !config.ai_stream && <div className="msg bot"><span className="bot-av"><LuBot /></span><div><Typing /> <span className="muted small">{t("Searching the policy and writing an answer…")}</span></div></div>}
          </div>
          <div className="composer">
            <div className="chips">
              {(sug.data?.chips || []).map((c) => <button key={c} className="chip" onClick={() => ask(c)} disabled={busy}>{c}</button>)}
            </div>
            <form onSubmit={(e) => { e.preventDefault(); ask(); }}>
              <textarea value={q} rows={1} placeholder={t(thread ? "Ask a follow-up, e.g. “And in Osaka?”, or a new question…" : "Ask about hotels, taxis, per diem, receipts, deadlines…")} onChange={(e) => setQ(e.target.value)}
                onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); ask(); } }} aria-label={t("Your question")} />
              <Btn kind="primary" icon={LuSend} type="submit" loading={busy} aria-label={t("Send")} />
            </form>
          </div>
        </section>
        <aside className="card src-panel only-d"><SourcePanel msg={sel} active={active} setActive={setActive} /></aside>
      </div>
      {esc && <EscalateModal msg={esc} onClose={() => setEsc(null)} onSend={escalate} />}
    </>
  );
}

function EscalateModal({ msg, onClose, onSend }) {
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  return (
    <Modal title={t("Ask the Admin desk")} onClose={onClose}
      footer={<><Btn onClick={onClose}>{t("Cancel")}</Btn><Btn kind="primary" icon={LuSend} loading={busy} onClick={async () => { setBusy(true); await onSend(note); setBusy(false); }}>{t("Send to Admin")}</Btn></>}>
      <p className="muted small">{tj("Your question and the AI's attempt go to the Admin desk. Their answer appears under {page}, and they can publish it as an FAQ so the AI answers it next time.", { page: <b>{t("My requests")}</b> })}</p>
      <Field label={t("Anything to add? (optional)")}><textarea rows={3} value={note} onChange={(e) => setNote(e.target.value)} placeholder={t("e.g. It's for the Singapore trip next month.")} /></Field>
    </Modal>
  );
}
