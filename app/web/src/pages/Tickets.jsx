import { useEffect, useState } from "react";
import { LuInbox, LuPlus, LuSparkles, LuSend, LuBookMarked, LuBot, LuUser } from "react-icons/lu";
import { api, ago, toast, useApi, useApp } from "../lib.jsx";
import { Answer, Btn, Card, Empty, Field, Modal, PageHead, Pill, Spinner, Status, Tabs } from "../ui.jsx";

export function MyRequests() {
  const { refresh } = useApp();
  const { data, loading, reload } = useApi("/api/tickets");
  const [open, setOpen] = useState(null);
  const [creating, setCreating] = useState(false);
  const view = async (t) => { setOpen(open === t.id ? null : t.id); if (t.status === "answered" && !t.seen) { await api(`/api/tickets/${t.id}`); refresh(); reload(); } };
  return (
    <>
      <PageHead title="My requests" sub="Questions you sent to the Admin desk" actions={<Btn icon={LuPlus} onClick={() => setCreating(true)}>New request</Btn>} />
      <Card pad={false}>
        {loading ? <div className="card-b"><Spinner /></div> : !data.length ? <div className="card-b"><Empty icon={LuInbox} title="No requests">When the AI can't answer, send the question to the Admin desk from the Ask page.</Empty></div> : (
          <ul className="tickets">
            {data.map((t) => (
              <li key={t.id} className={open === t.id ? "open" : ""}>
                <button className="t-row" onClick={() => view(t)}>
                  <span><b>{t.subject}</b><small>#{t.id} · sent {ago(t.created_at)}</small></span>
                  <span className="row gap">{t.status === "answered" && !t.seen && <Pill kind="info">New answer</Pill>}<Status s={t.status} /></span>
                </button>
                {open === t.id && (
                  <div className="t-body">
                    {t.detail && <p className="muted small">Your note: {t.detail}</p>}
                    {t.answer ? (
                      <div className="reply"><div className="who"><LuUser /> {t.answered_by_name} · Admin desk · {ago(t.answered_at)}</div><Answer text={t.answer} />
                        {t.faq_ref && <Pill kind="info"><LuBookMarked /> Published as {t.faq_ref} — the AI now answers this for everyone</Pill>}</div>
                    ) : <p className="muted">Waiting for the Admin desk.</p>}
                  </div>
                )}
              </li>
            ))}
          </ul>
        )}
      </Card>
      {creating && <NewRequest onClose={() => setCreating(false)} onDone={() => { setCreating(false); reload(); }} />}
    </>
  );
}

function NewRequest({ onClose, onDone }) {
  const [s, setS] = useState(""); const [d, setD] = useState(""); const [busy, setBusy] = useState(false);
  const send = async () => { setBusy(true); try { await api("/api/tickets", { method: "POST", body: { subject: s, detail: d } }); toast("Sent to the Admin desk"); onDone(); } catch (e) { toast(e.message, "bad"); } setBusy(false); };
  return (
    <Modal title="New request to the Admin desk" onClose={onClose} footer={<><Btn onClick={onClose}>Cancel</Btn><Btn kind="primary" icon={LuSend} loading={busy} onClick={send}>Send</Btn></>}>
      <p className="muted small">Tip: try <a href="#/ask">Ask AI</a> first — most answers are instant.</p>
      <Field label="Question"><input value={s} onChange={(e) => setS(e.target.value)} placeholder="Can I claim a visa fee for the Tokyo trip?" /></Field>
      <Field label="Details (optional)"><textarea rows={3} value={d} onChange={(e) => setD(e.target.value)} /></Field>
    </Modal>
  );
}

function TicketDetail({ id, onChanged }) {
  const { data: t, loading, reload } = useApi(`/api/tickets/${id}`);
  const [answer, setAnswer] = useState("");
  const [publish, setPublish] = useState(true);
  const [faqQ, setFaqQ] = useState("");
  const [busy, setBusy] = useState(null);
  useEffect(() => { if (t) { setFaqQ(t.subject); setAnswer(""); } }, [t?.id]); // eslint-disable-line react-hooks/exhaustive-deps
  if (loading && !t) return <Spinner />;
  if (!t) return null;
  const draft = async () => { setBusy("draft"); try { const r = await api(`/api/tickets/${id}/draft`, { method: "POST" }); setAnswer(r.draft); } catch (e) { toast(e.message, "bad"); } setBusy(null); };
  const send = async () => {
    setBusy("send");
    try { await api(`/api/tickets/${id}/answer`, { method: "POST", body: { answer, publish, faq_question: faqQ } }); toast(publish ? "Answered and published to the FAQ" : "Answer sent"); reload(); onChanged(); }
    catch (e) { toast(e.message, "bad"); }
    setBusy(null);
  };
  return (
    <div className="col">
      <Card title={t.subject} sub={`#${t.id} · ${t.employee} · ${t.department} · ${ago(t.created_at)}`} action={<Status s={t.status} />}>
        {t.detail && <p><b>Employee note:</b> {t.detail}</p>}
        {t.ai_answer && <div className="ai-attempt"><div className="who"><LuBot /> What the AI answered</div><Answer text={t.ai_answer} /></div>}
      </Card>
      {t.status === "open" ? (
        <Card title="Reply" sub="Answer once — publish it and the AI answers the next person instantly">
          <div className="row between"><span className="muted small">Write it yourself or start from an AI draft.</span><Btn size="sm" icon={LuSparkles} loading={busy === "draft"} onClick={draft}>Draft with AI</Btn></div>
          <textarea className="reply-box" rows={6} value={answer} onChange={(e) => setAnswer(e.target.value)} placeholder="Hi! …" />
          <label className="check-inline"><input type="checkbox" checked={publish} onChange={(e) => setPublish(e.target.checked)} /> <b>Publish to the FAQ</b> — the AI will use this answer for similar questions</label>
          {publish && <Field label="FAQ question (how employees will ask it)"><input value={faqQ} onChange={(e) => setFaqQ(e.target.value)} /></Field>}
          <Btn kind="primary" icon={LuSend} loading={busy === "send"} disabled={answer.trim().length < 5} onClick={send}>Send answer</Btn>
        </Card>
      ) : (
        <Card title="Answer">
          <div className="who"><LuUser /> {t.answered_by_name} · {ago(t.answered_at)}</div>
          <Answer text={t.answer || ""} />
          {t.faq_ref && <Pill kind="info"><LuBookMarked /> In the knowledge base as {t.faq_ref}</Pill>}
        </Card>
      )}
    </div>
  );
}

export function Desk() {
  const { refresh } = useApp();
  const [tab, setTab] = useState("open");
  const { data, loading, reload } = useApi(`/api/tickets?all=1${tab === "all" ? "" : `&status=${tab}`}`);
  const [sel, setSel] = useState(null);
  useEffect(() => { if (data && data.length && !data.some((t) => t.id === sel)) setSel(data[0].id); if (data && !data.length) setSel(null); }, [data]); // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <>
      <PageHead title="Admin desk" sub="Questions the AI could not answer — every answer you publish becomes knowledge" />
      <Tabs tabs={[["open", "Open"], ["answered", "Answered"], ["all", "All"]]} value={tab} onChange={(t) => { setTab(t); setSel(null); }} />
      {loading && !data ? <Spinner /> : !data.length ? <Card><Empty icon={LuInbox} title="No tickets here">Inbox zero.</Empty></Card> : (
        <div className="appr">
          <div className="appr-list">
            {data.map((t) => (
              <button key={t.id} className={`appr-card ${sel === t.id ? "on" : ""}`} onClick={() => setSel(t.id)}>
                <div className="row between"><b className="clip">{t.subject}</b><Status s={t.status} /></div>
                <div className="muted small">{t.employee} · {t.department} · {ago(t.created_at)}</div>
                {t.faq_ref && <Pill kind="info">{t.faq_ref}</Pill>}
              </button>
            ))}
          </div>
          <div className="appr-main">{sel && <TicketDetail key={sel} id={sel} onChanged={() => { reload(); refresh(); }} />}</div>
        </div>
      )}
    </>
  );
}
