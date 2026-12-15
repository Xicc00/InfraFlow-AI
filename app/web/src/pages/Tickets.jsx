import { t, tj } from "../i18n.js";
import { useEffect, useState } from "react";
import { LuInbox, LuPlus, LuSparkles, LuSend, LuBookMarked, LuBot, LuUser } from "react-icons/lu";
import { api, ago, toast, useApi, useApp } from "../lib.jsx";
import { Answer, Btn, Card, Empty, Field, Modal, PageHead, Pill, Spinner, Status, Tabs } from "../ui.jsx";
import { DeskRequests, FormsAdmin, MyServiceRequests } from "./requests/ServiceRequests.jsx";

const tabParam = () => new URLSearchParams(window.location.hash.split("?")[1] || "").get("tab");

/* My requests: requests on forms (purchase, supplies, certificates, repairs) and questions to the Admin desk */
export function MyRequests() {
  const [tab, setTab] = useState(() => (tabParam() === "questions" ? "questions" : "forms"));
  const [creating, setCreating] = useState(false);
  const [asking, setAsking] = useState(false);
  return (
    <>
      <PageHead title={t("My requests")} sub={t("Requests on a form and questions to the Admin desk")}
        actions={<><Btn kind="ghost" icon={LuInbox} onClick={() => setAsking(true)}>{t("Ask a question")}</Btn><Btn kind="primary" icon={LuPlus} onClick={() => { setTab("forms"); setCreating(true); }}>{t("New request")}</Btn></>} />
      <Tabs tabs={[["forms", "Requests"], ["questions", "Questions"]]} value={tab} onChange={setTab} />
      {tab === "forms" ? <MyServiceRequests creating={creating} setCreating={setCreating} onQuestion={() => { setCreating(false); setAsking(true); }} />
        : <MyQuestions />}
      {asking && <NewRequest onClose={() => setAsking(false)} onDone={() => { setAsking(false); setTab("questions"); }} />}
    </>
  );
}

function MyQuestions() {
  const { refresh } = useApp();
  const { data, loading, reload } = useApi("/api/tickets");
  const [open, setOpen] = useState(null);
  const view = async (tk) => { setOpen(open === tk.id ? null : tk.id); if (tk.status === "answered" && !tk.seen) { await api(`/api/tickets/${tk.id}`); refresh(); reload(); } };
  return (
    <>
      <Card pad={false}>
        {loading ? <div className="card-b"><Spinner /></div> : !data.length ? <div className="card-b"><Empty icon={LuInbox} title={t("No requests")}>{t("When the AI can't answer, send the question to the Admin desk from the Ask page.")}</Empty></div> : (
          <ul className="tickets">
            {data.map((tk) => (
              <li key={tk.id} className={open === tk.id ? "open" : ""}>
                <button className="t-row" onClick={() => view(tk)}>
                  <span><b>{tk.subject}</b><small>#{tk.id} · {t("sent {when}", { when: ago(tk.created_at) })}</small></span>
                  <span className="row gap">{tk.status === "answered" && !tk.seen && <Pill kind="info">{t("New answer")}</Pill>}<Status s={tk.status} /></span>
                </button>
                {open === tk.id && (
                  <div className="t-body">
                    {tk.detail && <p className="muted small">{t("Your note:")} {tk.detail}</p>}
                    {tk.answer ? (
                      <div className="reply"><div className="who"><LuUser /> {tk.answered_by_name} · {t("Admin desk")} · {ago(tk.answered_at)}</div><Answer text={tk.answer} />
                        {tk.faq_ref && <Pill kind="info"><LuBookMarked /> {t("Published as {ref} — the AI now answers this for everyone", { ref: tk.faq_ref })}</Pill>}</div>
                    ) : <p className="muted">{t("Waiting for the Admin desk.")}</p>}
                  </div>
                )}
              </li>
            ))}
          </ul>
        )}
      </Card>
    </>
  );
}

function NewRequest({ onClose, onDone }) {
  const [s, setS] = useState(""); const [d, setD] = useState(""); const [busy, setBusy] = useState(false);
  const send = async () => { setBusy(true); try { await api("/api/tickets", { method: "POST", body: { subject: s, detail: d } }); toast(t("Sent to the Admin desk")); onDone(); } catch (e) { toast(e.message, "bad"); } setBusy(false); };
  return (
    <Modal title={t("New request to the Admin desk")} onClose={onClose} footer={<><Btn onClick={onClose}>{t("Cancel")}</Btn><Btn kind="primary" icon={LuSend} loading={busy} onClick={send}>{t("Send")}</Btn></>}>
      <p className="muted small">{tj("Tip: try {ask} first — most answers are instant.", { ask: <a href="#/ask">{t("Ask AI")}</a> })}</p>
      <Field label={t("Question")}><input value={s} onChange={(e) => setS(e.target.value)} placeholder={t("Can I claim a visa fee for the Tokyo trip?")} /></Field>
      <Field label={t("Details (optional)")}><textarea rows={3} value={d} onChange={(e) => setD(e.target.value)} /></Field>
    </Modal>
  );
}

function TicketDetail({ id, onChanged }) {
  const { data: tk, loading, reload } = useApi(`/api/tickets/${id}`);
  const [answer, setAnswer] = useState("");
  const [publish, setPublish] = useState(true);
  const [faqQ, setFaqQ] = useState("");
  const [busy, setBusy] = useState(null);
  useEffect(() => { if (tk) { setFaqQ(tk.subject); setAnswer(""); } }, [tk?.id]); // eslint-disable-line react-hooks/exhaustive-deps
  if (loading && !tk) return <Spinner />;
  if (!tk) return null;
  const draft = async () => { setBusy("draft"); try { const r = await api(`/api/tickets/${id}/draft`, { method: "POST" }); setAnswer(r.draft); } catch (e) { toast(e.message, "bad"); } setBusy(null); };
  const send = async () => {
    setBusy("send");
    try { await api(`/api/tickets/${id}/answer`, { method: "POST", body: { answer, publish, faq_question: faqQ } }); toast(t(publish ? "Answered and published to the FAQ" : "Answer sent")); reload(); onChanged(); }
    catch (e) { toast(e.message, "bad"); }
    setBusy(null);
  };
  return (
    <div className="col">
      <Card title={tk.subject} sub={`#${tk.id} · ${tk.employee} · ${t(tk.department)} · ${ago(tk.created_at)}`} action={<Status s={tk.status} />}>
        {tk.detail && <p><b>{t("Employee note:")}</b> {tk.detail}</p>}
        {tk.ai_answer && <div className="ai-attempt"><div className="who"><LuBot /> {t("What the AI answered")}</div><Answer text={tk.ai_answer} /></div>}
      </Card>
      {tk.status === "open" ? (
        <Card title={t("Reply")} sub={t("Answer once — publish it and the AI answers the next person instantly")}>
          <div className="row between"><span className="muted small">{t("Write it yourself or start from an AI draft.")}</span><Btn size="sm" icon={LuSparkles} loading={busy === "draft"} onClick={draft}>{t("Draft with AI")}</Btn></div>
          <textarea className="reply-box" rows={6} value={answer} onChange={(e) => setAnswer(e.target.value)} placeholder={t("Hi! …")} />
          <label className="check-inline"><input type="checkbox" checked={publish} onChange={(e) => setPublish(e.target.checked)} /> <b>{t("Publish to the FAQ")}</b> {t("— the AI will use this answer for similar questions")}</label>
          {publish && <Field label={t("FAQ question (how employees will ask it)")}><input value={faqQ} onChange={(e) => setFaqQ(e.target.value)} /></Field>}
          <Btn kind="primary" icon={LuSend} loading={busy === "send"} disabled={answer.trim().length < 5} onClick={send}>{t("Send answer")}</Btn>
        </Card>
      ) : (
        <Card title={t("Answer")}>
          <div className="who"><LuUser /> {tk.answered_by_name} · {ago(tk.answered_at)}</div>
          <Answer text={tk.answer || ""} />
          {tk.faq_ref && <Pill kind="info"><LuBookMarked /> {t("In the knowledge base as {ref}", { ref: tk.faq_ref })}</Pill>}
        </Card>
      )}
    </div>
  );
}

export function Desk() {
  const { refresh, me } = useApp();
  const [tab, setTab] = useState(() => tabParam() || "open");
  const forms = tab === "requests" || tab === "forms";
  const { data, loading, reload } = useApi(forms ? null : `/api/tickets?all=1${tab === "all" ? "" : `&status=${tab}`}`);
  const [sel, setSel] = useState(null);
  useEffect(() => { if (data && data.length && !data.some((tk) => tk.id === sel)) setSel(data[0].id); if (data && !data.length) setSel(null); }, [data]); // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <>
      <PageHead title={t("Admin desk")} sub={t("Questions the AI could not answer and requests on forms — every answer you publish becomes knowledge")} />
      <Tabs tabs={[["open", "Open questions"], ["answered", "Answered"], ["all", "All questions"], ["requests", "Requests", (me.badges && me.badges.desk_requests) || 0], ["forms", "Forms"]]}
        value={tab} onChange={(x) => { setTab(x); setSel(null); }} />
      {tab === "requests" ? <DeskRequests onChanged={refresh} /> : tab === "forms" ? <FormsAdmin /> : loading && !data ? <Spinner /> : !data.length ? <Card><Empty icon={LuInbox} title={t("No tickets here")}>{t("Inbox zero.")}</Empty></Card> : (
        <div className="appr">
          <div className="appr-list">
            {data.map((tk) => (
              <button key={tk.id} className={`appr-card ${sel === tk.id ? "on" : ""}`} onClick={() => setSel(tk.id)}>
                <div className="row between"><b className="clip">{tk.subject}</b><Status s={tk.status} /></div>
                <div className="muted small">{tk.employee} · {t(tk.department)} · {ago(tk.created_at)}</div>
                {tk.faq_ref && <Pill kind="info">{tk.faq_ref}</Pill>}
              </button>
            ))}
          </div>
          <div className="appr-main">{sel && <TicketDetail key={sel} id={sel} onChanged={() => { reload(); refresh(); }} />}</div>
        </div>
      )}
    </>
  );
}
