import { useEffect, useRef, useState } from "react";
import { LuPlus, LuArrowLeft, LuSend, LuTrash2, LuPencil, LuCamera, LuInbox, LuThumbsUp, LuThumbsDown, LuCheck, LuUndo2, LuBan, LuWallet, LuSparkles, LuReceipt, LuFileText } from "react-icons/lu";
import { api, ago, fdate, go, krw, num, toast, useApi, useApp } from "../lib.jsx";
import { Btn, Card, Checks, Empty, ErrorBox, Field, Modal, PageHead, Pill, RecBadge, Seal, Spinner, Status, Verdict } from "../ui.jsx";
import { CAT_ICON, ExpenseFields, fixInput } from "./Receipts.jsx";

function ReportForm({ initial, onSave, onClose, title }) {
  const { me } = useApp();
  const [r, setR] = useState(initial || { title: "", purpose: "", destination: "", overseas: false, start_date: "", end_date: "", cost_center: me.user.cost_center || "", preapproval: "", meals_provided: 0 });
  const [busy, setBusy] = useState(false);
  const set = (k, v) => setR((x) => ({ ...x, [k]: v }));
  const save = async (e) => { e.preventDefault(); setBusy(true); try { await onSave(r); } catch (x) { toast(x.message, "bad"); } setBusy(false); };
  return (
    <Modal title={title} onClose={onClose} footer={<><Btn onClick={onClose}>Cancel</Btn><Btn kind="primary" loading={busy} onClick={save}>Save</Btn></>}>
      <form className="fields" onSubmit={save}>
        <Field label="Report title" className="span2"><input value={r.title} onChange={(e) => set("title", e.target.value)} placeholder="Tokyo client campaign trip" required /></Field>
        <Field label="Trip purpose" className="span2"><input value={r.purpose} onChange={(e) => set("purpose", e.target.value)} placeholder="Campaign shoot with the Tokyo agency" /></Field>
        <Field label="Destination"><input value={r.destination} onChange={(e) => set("destination", e.target.value)} placeholder="Tokyo" /></Field>
        <Field label="Trip type"><select value={r.overseas ? "1" : "0"} onChange={(e) => set("overseas", e.target.value === "1")}><option value="0">Domestic (Korea)</option><option value="1">Overseas</option></select></Field>
        <Field label="Start date"><input type="date" value={r.start_date} onChange={(e) => set("start_date", e.target.value)} /></Field>
        <Field label="End date"><input type="date" value={r.end_date} onChange={(e) => set("end_date", e.target.value)} /></Field>
        <Field label="Cost Center Code" hint="CC- + 4 digits · Marketing: budget code · IT: project code"><input value={r.cost_center} onChange={(e) => set("cost_center", e.target.value)} placeholder="CC-3107" /></Field>
        <Field label="Pre-Approval Number" hint={r.overseas ? "Required for overseas trips (§2.1)" : "Only if over 1,000,000 KRW (§2.2)"}><input value={r.preapproval} onChange={(e) => set("preapproval", e.target.value)} placeholder="PA-2026-118" /></Field>
        <Field label="Days with meals provided" hint="Per diem −30% on those days (§6.3)"><input type="number" min="0" value={r.meals_provided} onChange={(e) => set("meals_provided", Number(e.target.value))} /></Field>
      </form>
    </Modal>
  );
}

export function ReportList() {
  const { data, loading, error, reload } = useApi("/api/reports");
  const [creating, setCreating] = useState(false);
  return (
    <>
      <PageHead title="Expense reports" sub="Per diem, approval chain (§3) and payment date (§12) are worked out for you"
        actions={<Btn kind="primary" icon={LuPlus} onClick={() => setCreating(true)}>New report</Btn>} />
      <ErrorBox error={error} retry={reload} />
      <Card pad={false}>
        {loading ? <div className="card-b"><Spinner /></div> : !data.length ? <div className="card-b"><Empty icon={LuFileText} title="No reports yet">Create a report, then add receipts to it.</Empty></div> : (
          <table className="tbl click">
            <thead><tr><th>Report</th><th>Trip</th><th className="r">Total</th><th>Pre-check</th><th>Status</th></tr></thead>
            <tbody>
              {data.map((r) => (
                <tr key={r.id} onClick={() => go(`/reports/${r.id}`)}>
                  <td><b>{r.title || "Untitled"}</b><div className="muted small">{r.code}</div></td>
                  <td>{r.destination || "—"} {r.overseas ? <Pill>overseas</Pill> : null}<div className="muted small">{fdate(r.start_date)} – {fdate(r.end_date)}</div></td>
                  <td className="r">{krw(r.total_krw)}</td>
                  <td><Verdict compact {...r.precheck} /></td>
                  <td><Status s={r.status}>{r.stage}</Status>{!r.seen && <Pill kind="info">new</Pill>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
      {creating && <ReportForm title="New expense report" onClose={() => setCreating(false)}
        onSave={async (body) => { const r = await api("/api/reports", { method: "POST", body }); toast("Report created — now add receipts"); go(`/reports/${r.id}`); }} />}
    </>
  );
}

function EditExpense({ e, reportId, onClose, onSaved }) {
  const [f, setF] = useState({ merchant: e.merchant, date: e.date, time: e.time, total: e.amount, currency: e.currency, category: e.category, city: e.city, nights: e.nights, persons: e.persons });
  const [extra, setExtra] = useState(e.extra || {});
  const [checks, setChecks] = useState(e.checks);
  const [busy, setBusy] = useState(false);
  const t = useRef(null);
  useEffect(() => {
    clearTimeout(t.current);
    t.current = setTimeout(() => api("/api/receipts/check", { method: "POST", body: { fields: f, extra, receipt: e.receipt, receipt_hash: e.receipt_hash, report_id: reportId, expense_id: e.id } })
      .then((r) => setChecks(r.checks)).catch(() => {}), 300);
  }, [f, extra]); // eslint-disable-line react-hooks/exhaustive-deps
  const setField = (k, v) => setF((x) => ({ ...x, [k]: v }));
  const save = async () => {
    setBusy(true);
    try { await api(`/api/expenses/${e.id}`, { method: "PATCH", body: { fields: f, extra } }); onSaved(); onClose(); } catch (x) { toast(x.message, "bad"); }
    setBusy(false);
  };
  return (
    <Modal wide title={`Edit · ${e.merchant || e.category}`} onClose={onClose} footer={<><Btn onClick={onClose}>Cancel</Btn><Btn kind="primary" loading={busy} onClick={save}>Save line</Btn></>}>
      <div className="edit-grid">
        <div>{e.receipt_url ? <img className="thumb-lg" src={e.receipt_url} alt="Receipt" /> : <Pill>Paper receipt on file</Pill>}<ExpenseFields f={f} setField={setField} extra={extra} setExtra={setExtra} /></div>
        <div><Checks items={checks} renderInput={fixInput(extra, setExtra, setField)} /></div>
      </div>
    </Modal>
  );
}

function AddFromInbox({ reportId, onClose, onDone }) {
  const { data, loading } = useApi("/api/expenses");
  const [sel, setSel] = useState([]);
  const [busy, setBusy] = useState(false);
  const add = async () => {
    setBusy(true);
    for (const id of sel) { try { await api(`/api/expenses/${id}`, { method: "PATCH", body: { report_id: Number(reportId) } }); } catch (x) { toast(x.message, "bad"); } }
    setBusy(false); onDone(); onClose();
  };
  return (
    <Modal title="Add receipts from your inbox" onClose={onClose} footer={<><Btn icon={LuCamera} onClick={() => go("/receipts")}>Scan a new receipt</Btn><Btn kind="primary" loading={busy} disabled={!sel.length} onClick={add}>Add {sel.length || ""}</Btn></>}>
      {loading ? <Spinner /> : !data.length ? <Empty icon={LuInbox} title="Inbox is empty">Scan receipts on the Receipts page first.</Empty> : (
        <ul className="pick">
          {data.map((e) => (
            <li key={e.id}><label><input type="checkbox" checked={sel.includes(e.id)} onChange={(x) => setSel(x.target.checked ? [...sel, e.id] : sel.filter((i) => i !== e.id))} />
              <span><b>{e.merchant || e.category}</b><small>{fdate(e.date)} · {e.category}</small></span><span>{krw(e.amount_krw)}</span></label></li>
          ))}
        </ul>
      )}
    </Modal>
  );
}

export function DecisionPanel({ r, onDone }) {
  const [comment, setComment] = useState("");
  const [busy, setBusy] = useState(null);
  const [fb, setFb] = useState(r.ai?.feedback ?? null);
  const decide = async (decision) => {
    setBusy(decision);
    try {
      await api(`/api/approvals/${r.my_approval_id}/decide`, { method: "POST", body: { decision, comment } });
      toast(decision === "approve" ? "Approved" : decision === "return" ? "Returned to the employee" : "Rejected");
      onDone();
    } catch (x) { toast(x.message, "bad"); }
    setBusy(null);
  };
  const rate = (v) => { setFb(v); api(`/api/reports/${r.id}/feedback`, { method: "POST", body: { value: v } }).then(() => toast("Thanks — this tunes the recommendations")); };
  return (
    <Card className="decide" title="Your decision" sub="AI recommends, you decide (§3: 3 business days per approver)">
      <div className="ai-box">
        <RecBadge rec={r.ai?.rec} big />
        <p>{r.ai?.summary}</p>
        {r.note && <p className="note"><b>Employee note:</b> {r.note}</p>}
        <div className="fb">Was this recommendation helpful?
          <button className={fb === 1 ? "on" : ""} onClick={() => rate(1)} aria-label="Helpful"><LuThumbsUp /></button>
          <button className={fb === -1 ? "on" : ""} onClick={() => rate(-1)} aria-label="Not helpful"><LuThumbsDown /></button>
        </div>
      </div>
      <Field label="Comment to the employee (required to return or reject)"><textarea rows={2} value={comment} onChange={(e) => setComment(e.target.value)} placeholder="e.g. Please add the attendee list (§8.1)." /></Field>
      <div className="row gap wrap">
        <Btn kind="primary" icon={LuCheck} loading={busy === "approve"} onClick={() => decide("approve")}>Approve</Btn>
        <Btn kind="warn" icon={LuUndo2} loading={busy === "return"} onClick={() => decide("return")}>Return for correction</Btn>
        <Btn kind="ghost-bad" icon={LuBan} loading={busy === "reject"} onClick={() => decide("reject")}>Reject</Btn>
      </div>
    </Card>
  );
}

export function ReportBody({ r, reload, embedded }) {
  const [edit, setEdit] = useState(false);
  const [editLine, setEditLine] = useState(null);
  const [adding, setAdding] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const pre = r.precheck || {};
  const remove = async (e) => { await api(`/api/expenses/${e.id}`, { method: "PATCH", body: { report_id: null } }); toast("Moved back to your inbox"); reload(); };
  return (
    <>
      <div className={embedded ? "" : "detail-grid"}>
        <div className="col">
          <ApprovalBoxes r={r} />
          <Card title="Trip" action={r.can_edit && <Btn size="sm" icon={LuPencil} onClick={() => setEdit(true)}>Edit</Btn>}>
            <dl className="kv">
              <dt>Purpose</dt><dd>{r.purpose || "—"}</dd>
              <dt>Destination</dt><dd>{r.destination || "—"} · {r.overseas ? "Overseas" : "Domestic"}</dd>
              <dt>Dates</dt><dd>{fdate(r.start_date, true)} – {fdate(r.end_date, true)}</dd>
              <dt>Cost Center</dt><dd>{r.cost_center || "—"}</dd>
              <dt>Pre-Approval</dt><dd>{r.preapproval || "—"}</dd>
              <dt>Employee</dt><dd>{r.employee} · {r.department}</dd>
            </dl>
          </Card>
          <Card title="Expenses" pad={false} action={r.can_edit && <div className="row gap"><Btn size="sm" icon={LuInbox} onClick={() => setAdding(true)}>Add from inbox</Btn><Btn size="sm" icon={LuCamera} onClick={() => go("/receipts")}>Scan</Btn></div>}>
            <table className="tbl lines">
              <tbody>
                {(r.expenses || []).map((e) => {
                  const I = CAT_ICON[e.category] || LuReceipt;
                  const probs = e.checks.filter((c) => ["error", "warn"].includes(c.sev));
                  return (
                    <tr key={e.id}>
                      <td><span className="cat"><I /></span></td>
                      <td><b>{e.merchant || e.category}</b> {e.receipt_url && <a href={e.receipt_url} target="_blank" rel="noreferrer" className="small">receipt</a>}
                        <div className="muted small">{fdate(e.date)} {e.time}{e.extra.usedDate ? ` (used ${fdate(e.extra.usedDate)}${e.extra.usedTime ? " " + e.extra.usedTime : ""})` : ""} · {e.category}{e.category === "Hotel" ? ` · ${e.nights} night(s)` : ""}{["Meal", "Client Entertainment"].includes(e.category) ? ` · ${e.persons} people` : ""}</div>
                        {probs.map((c, i) => <div key={i} className={`line-flag ${c.sev}`}>{c.text} <span className="ref">{c.ref}</span></div>)}
                      </td>
                      <td className="r">{krw(e.amount_krw)}{e.currency !== "KRW" && <div className="muted small">{num(e.amount, e.currency === "USD" ? 2 : 0)} {e.currency}</div>}</td>
                      <td className="r nowrap">{r.can_edit && <><button className="icon-btn" onClick={() => setEditLine(e)} aria-label="Edit"><LuPencil /></button><button className="icon-btn" onClick={() => remove(e)} aria-label="Remove"><LuTrash2 /></button></>}</td>
                    </tr>
                  );
                })}
                {pre.per_diem && pre.per_diem.days > 0 && (
                  <tr className="pd"><td><span className="cat"><LuWallet /></span></td><td><b>Per diem</b><div className="muted small">{pre.per_diem.label} · no receipt needed (§6)</div></td><td className="r">{krw(pre.per_diem.total_krw)}</td><td /></tr>
                )}
                {!(r.expenses || []).length && <tr><td colSpan={4}><Empty title="No expense lines yet">Add receipts from your inbox or scan new ones.</Empty></td></tr>}
              </tbody>
              <tfoot><tr><td /><td><b>Total claim</b></td><td className="r"><b>{krw(pre.total_krw)}</b></td><td /></tr></tfoot>
            </table>
          </Card>
        </div>
        <div className="col">
          {r.my_approval_id && <DecisionPanel r={r} onDone={() => { reload(); }} />}
          <Card title={r.status === "draft" || r.status === "returned" ? "Pre-check before you submit" : "Policy check (at submission)"}>
            <Verdict verdict={pre.verdict} errors={pre.errors} warnings={pre.warnings} />
            <Checks items={pre.items} />
            {r.can_edit && <Btn kind="primary" icon={LuSend} onClick={() => setSubmitting(true)} disabled={!(r.expenses || []).length && !(pre.per_diem && pre.per_diem.days)}>Submit for approval</Btn>}
          </Card>
          {r.ai && !r.my_approval_id && (
            <Card title={<><LuSparkles /> What the approver sees</>}><RecBadge rec={r.ai.rec} /><p className="small">{r.ai.summary}</p></Card>
          )}
        </div>
      </div>
      {edit && <ReportForm title="Edit trip" initial={{ ...r, overseas: !!r.overseas }} onClose={() => setEdit(false)}
        onSave={async (body) => { await api(`/api/reports/${r.id}`, { method: "PATCH", body }); setEdit(false); reload(); }} />}
      {editLine && <EditExpense e={editLine} reportId={r.id} onClose={() => setEditLine(null)} onSaved={reload} />}
      {adding && <AddFromInbox reportId={r.id} onClose={() => setAdding(false)} onDone={reload} />}
      {submitting && <SubmitModal r={r} onClose={() => setSubmitting(false)} onDone={() => { setSubmitting(false); reload(); }} />}
    </>
  );
}

const stampDate = (ts) => (ts ? `${ts.slice(5, 7)}.${ts.slice(8, 10)}` : "");
const isFresh = (ts) => !!ts && Date.now() - new Date(ts.replace(" ", "T") + "+09:00").getTime() < 20000;

/* 결재란 — the approval boxes of a Korean paper form: one box per approver, stamped when they decide (§3). */
export function ApprovalBoxes({ r }) {
  const pre = r.precheck || {};
  const chain = pre.chain && pre.chain.length ? pre.chain : ["Direct Manager"];
  const steps = chain.map((label, i) => ({ label, a: (r.approvals || []).filter((x) => x.step === i + 1).slice(-1)[0] }));
  const sub = r.submitted_at && r.status !== "draft";
  const lastName = (n) => (n || "").split(" ")[0];
  return (
    <section className="card gyeol-card">
      <div className="gyeol">
        <div className="gyeol-side"><b>결재</b><span>Approval</span></div>
        <div className="gbox">
          <div className="gbox-h">Employee</div>
          <div className="gbox-b">{sub ? <Seal kind="submit" name={lastName(r.employee)} date={stampDate(r.submitted_at)} /> : <span className="gbox-empty">draft</span>}</div>
          <div className="gbox-f">{r.employee}</div>
        </div>
        {steps.map(({ label, a }) => (
          <div key={label} className={`gbox ${a && !a.decision ? "now" : ""}`}>
            <div className="gbox-h">{label}</div>
            <div className="gbox-b">
              {a && a.decision ? <Seal kind={a.decision} name={lastName(a.approver)} date={stampDate(a.decided_at)} fresh={isFresh(a.decided_at)} />
                : a ? <span className="gbox-wait">waiting<br />{ago(a.created_at)}</span> : <span className="gbox-empty">—</span>}
            </div>
            <div className="gbox-f">{a ? a.approver : "not yet"}</div>
          </div>
        ))}
      </div>
      {(r.approvals || []).filter((a) => a.comment).map((a) => <p key={a.id} className="gyeol-note"><b>{a.approver}:</b> {a.comment}</p>)}
      <p className="gyeol-pay">{r.payment_date
        ? <>{r.stage === "Paid" ? "Paid" : "Will be paid"} with payroll on <b>{fdate(r.payment_date, true)}</b> (§12.1)</>
        : <>Route by total claim (§3). Approved reports are paid with payroll on the 25th (§12.1).</>}</p>
    </section>
  );
}

function SubmitModal({ r, onClose, onDone }) {
  const pre = r.precheck;
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState(null);
  const submit = async () => {
    setBusy(true); setErr(null);
    try { await api(`/api/reports/${r.id}/submit`, { method: "POST", body: { note } }); toast("Submitted — your approver has been notified"); onDone(); }
    catch (x) { setErr(x.message); }
    setBusy(false);
  };
  return (
    <Modal title="Submit for approval" onClose={onClose} footer={<><Btn onClick={onClose}>Cancel</Btn><Btn kind="primary" icon={LuSend} loading={busy} onClick={submit}>Submit</Btn></>}>
      <p>Total <b>{krw(pre.total_krw)}</b> → approved by <b>{pre.chain.join(" → ")}</b>.</p>
      <Verdict verdict={pre.verdict} errors={pre.errors} warnings={pre.warnings} />
      {(pre.errors > 0 || pre.warnings > 0) && (
        <Field label={pre.errors ? "Explain the errors to your approver (required)" : "Note to your approver (optional)"}>
          <textarea rows={3} value={note} onChange={(e) => setNote(e.target.value)} placeholder="e.g. The conference hotel was full; Department Head approved the exception." />
        </Field>
      )}
      <ErrorBox error={err} />
    </Modal>
  );
}

export function ReportDetail({ id }) {
  const { data: r, loading, error, reload } = useApi(`/api/reports/${id}`);
  const del = async () => { if (!confirm("Delete this draft? Its receipts go back to your inbox.")) return; await api(`/api/reports/${id}`, { method: "DELETE" }); go("/reports"); };
  if (loading && !r) return <Spinner />;
  if (error) return <ErrorBox error={error} retry={reload} />;
  return (
    <>
      <button className="link back" onClick={() => window.history.length > 1 ? window.history.back() : go("/reports")}><LuArrowLeft /> Back</button>
      <PageHead title={r.title || r.code} sub={<>{r.code} · {r.employee} · <Status s={r.status}>{r.stage}</Status></>}
        actions={r.status === "draft" && r.can_edit && <Btn kind="ghost-bad" icon={LuTrash2} onClick={del}>Delete draft</Btn>} />
      <ReportBody r={r} reload={reload} />
    </>
  );
}
