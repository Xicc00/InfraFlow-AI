import { t } from "../../i18n.js";
import { useState } from "react";
import { LuSend, LuTrash2, LuPencil, LuCamera, LuInbox, LuWallet, LuSparkles, LuReceipt, LuCreditCard, LuHandCoins, LuPrinter } from "react-icons/lu";
import { api, fdate, go, krw, num, toast, useApp } from "../../lib.jsx";
import { Btn, Card, Checks, Empty, Field, Pill, RecBadge, Verdict } from "../../ui.jsx";
import { CAT_ICON } from "../receipts/index.js";
import { ApprovalBoxes } from "./ApprovalBoxes.jsx";
import { BudgetCard } from "./Trips.jsx";
import { DecisionPanel } from "./DecisionPanel.jsx";
import { AddFromInbox, EditExpense, ReportForm, SubmitModal } from "./ReportForms.jsx";

export function ReportBody({ r, reload, embedded }) {
  const { me } = useApp();
  const mine = r.user_id === me.user.id;
  const [edit, setEdit] = useState(false);
  const [editLine, setEditLine] = useState(null);
  const [adding, setAdding] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const pre = r.precheck || {};
  const remove = async (e) => { await api(`/api/expenses/${e.id}`, { method: "PATCH", body: { report_id: null } }); toast(t("Moved back to your inbox")); reload(); };
  return (
    <>
      <div className={embedded ? "" : "detail-grid"}>
        <div className="col">
          <ApprovalBoxes r={r} />
          <Card title={t("Trip")} action={r.can_edit ? <Btn size="sm" icon={LuPencil} onClick={() => setEdit(true)}>{t("Edit")}</Btn>
            : r.status !== "draft" && <Btn size="sm" icon={LuPrinter} onClick={() => go(`/reports/${r.id}/print`)}>{t("Archive sheet (PDF)")}</Btn>}>
            <dl className="kv">
              <dt>{t("Purpose")}</dt><dd>{r.purpose || "—"}</dd>
              <dt>{t("Destination")}</dt><dd>{r.destination || "—"} · {t(r.overseas ? "Overseas" : "Domestic")}</dd>
              <dt>{t("Dates")}</dt><dd>{fdate(r.start_date, true)} – {fdate(r.end_date, true)}</dd>
              <dt>{t("Cost Center")}</dt><dd>{r.cost_center || "—"}</dd>
              <dt>{t("Pre-Approval")}</dt><dd>{r.preapproval || "—"}</dd>
              <dt>{t("Employee")}</dt><dd>{r.employee} · {t(r.department)}</dd>
            </dl>
          </Card>
          <Card title={t("Expenses")} pad={false} action={r.can_edit && <div className="row gap"><Btn size="sm" icon={LuInbox} onClick={() => setAdding(true)}>{t("Add from inbox")}</Btn><Btn size="sm" icon={LuCamera} onClick={() => go("/receipts")}>{t("Scan")}</Btn></div>}>
            <table className="tbl lines">
              <tbody>
                {(r.expenses || []).map((e) => {
                  const I = CAT_ICON[e.category] || LuReceipt;
                  const probs = e.checks.filter((c) => ["error", "warn"].includes(c.sev));
                  return (
                    <tr key={e.id}>
                      <td><span className="cat"><I /></span></td>
                      <td><b>{e.merchant || e.category}</b> {e.receipt_url && <a href={e.receipt_url} target="_blank" rel="noreferrer" className="small">{t("receipt")}</a>}
                        {e.payment === "corporate" && <Pill><LuCreditCard /> {t("corporate card")}</Pill>}
                        <div className="muted small">{fdate(e.date)} {e.time}{e.extra.usedDate ? ` (${t("used {date}", { date: fdate(e.extra.usedDate) + (e.extra.usedTime ? " " + e.extra.usedTime : "") })})` : ""} · {t(e.category)}{e.category === "Hotel" ? ` · ${t("{n} night(s)", { n: e.nights })}` : ""}{["Meal", "Client Entertainment"].includes(e.category) ? ` · ${t("{n} people", { n: e.persons })}` : ""}</div>
                        {probs.map((c, i) => <div key={i} className={`line-flag ${c.sev}`}>{c.text} <span className="ref">{c.ref}</span></div>)}
                      </td>
                      <td className="r">{krw(e.amount_krw)}{e.currency !== "KRW" && <div className="muted small">{num(e.amount, e.currency === "USD" ? 2 : 0)} {e.currency}</div>}</td>
                      <td className="r nowrap">{r.can_edit && <><button className="icon-btn" onClick={() => setEditLine(e)} aria-label={t("Edit")}><LuPencil /></button><button className="icon-btn" onClick={() => remove(e)} aria-label={t("Remove")}><LuTrash2 /></button></>}</td>
                    </tr>
                  );
                })}
                {pre.per_diem && pre.per_diem.days > 0 && (
                  <tr className="pd"><td><span className="cat"><LuWallet /></span></td><td><b>{t("Per diem")}</b><div className="muted small">{pre.per_diem.label} · {t("no receipt needed (§6)")}</div></td><td className="r">{krw(pre.per_diem.total_krw)}</td><td /></tr>
                )}
                {!(r.expenses || []).length && <tr><td colSpan={4}><Empty title={t("No expense lines yet")}>{t("Add receipts from your inbox or scan new ones.")}</Empty></td></tr>}
              </tbody>
              <tfoot>
                <tr><td /><td><b>{t("Total claim")}</b></td><td className="r"><b>{krw(pre.total_krw)}</b></td><td /></tr>
                {r.corporate_krw > 0 && <tr className="sub"><td /><td>{t("Paid with the corporate card — not reimbursed (§12.3)")}</td><td className="r">−{krw(r.corporate_krw)}</td><td /></tr>}
                {(pre.advance_krw || 0) > 0 && <tr className="sub"><td /><td>{t("Travel advance already paid (§12.4)")}</td><td className="r">−{krw(pre.advance_krw)}</td><td /></tr>}
                {(r.corporate_krw > 0 || (pre.advance_krw || 0) > 0) && (
                  <tr><td /><td><b>{t(r.payout_krw < 0 ? (mine ? "You repay to the company (§14.3)" : "The employee repays (§14.3)")
                    : r.status === "paid" ? (mine ? "Paid to you" : "Paid to the employee") : (mine ? "To be paid to you" : "To be paid to the employee"))}</b></td>
                    <td className="r"><b>{krw(Math.abs(r.payout_krw))}</b></td><td /></tr>)}
              </tfoot>
            </table>
          </Card>
        </div>
        <div className="col">
          {r.my_approval_id && <DecisionPanel r={r} onDone={() => { reload(); }} />}
          <Card title={t(r.status === "draft" || r.status === "returned" ? "Pre-check before you submit" : "Policy check (at submission)")}>
            <Verdict verdict={pre.verdict} errors={pre.errors} warnings={pre.warnings} />
            <Checks items={pre.items} />
            {r.can_edit && <Btn kind="primary" icon={LuSend} onClick={() => setSubmitting(true)} disabled={!(r.expenses || []).length && !(pre.per_diem && pre.per_diem.days)}>{t("Submit for approval")}</Btn>}
          </Card>
          {r.finance_comment && r.status === "returned" && (
            <Card title={t("Returned by Finance (§3.5)")}><p className="small">{r.finance_comment}</p></Card>)}
          <BudgetCard b={r.budget} />
          <AdvanceCard r={r} reload={reload} />
          {r.ai && !r.my_approval_id && (
            <Card title={<><LuSparkles /> {t("What the approver sees")}</>}><RecBadge rec={r.ai.rec} /><p className="small">{r.ai.summary}</p></Card>
          )}
        </div>
      </div>
      {edit && <ReportForm title={t("Edit trip")} initial={{ ...r, overseas: !!r.overseas }} onClose={() => setEdit(false)}
        onSave={async (body) => { await api(`/api/reports/${r.id}`, { method: "PATCH", body }); setEdit(false); reload(); }} />}
      {editLine && <EditExpense e={editLine} reportId={r.id} onClose={() => setEditLine(null)} onSaved={reload} />}
      {adding && <AddFromInbox reportId={r.id} onClose={() => setAdding(false)} onDone={reload} />}
      {submitting && <SubmitModal r={r} onClose={() => setSubmitting(false)} onDone={() => { setSubmitting(false); reload(); }} />}
    </>
  );
}

/* §14 travel advance: requested on the draft (with the pre-approval), paid by Finance, deducted at settlement. */
function AdvanceCard({ r, reload }) {
  const { me, config } = useApp();
  const [est, setEst] = useState("");
  const [amt, setAmt] = useState("");
  const [busy, setBusy] = useState(false);
  const mine = r.user_id === me.user.id;
  const st = r.advance_status;
  if (!st && !(mine && r.status === "draft")) return null;
  if (!st && me.user.corporate_card) return null;
  const days = r.start_date && r.end_date ? (new Date(r.end_date) - new Date(r.start_date)) / 86400000 + 1 : 0;
  const ask = async () => {
    setBusy(true);
    try { await api(`/api/reports/${r.id}/advance`, { method: "POST", body: { estimate: Number(est), amount: Number(amt) } }); toast(t("Advance requested — Finance pays it to your payroll account")); reload(); }
    catch (e) { toast(e.message, "bad"); }
    setBusy(false);
  };
  return (
    <Card title={<><LuHandCoins /> {t("Travel advance (§14)")}</>}>
      {st ? (
        <p className="small">{t(st === "requested" ? "{amt} requested — waiting for Finance." : st === "paid" ? "{amt} paid before the trip — deducted from this report (§14.3)." : "{amt} settled with this report.",
          { amt: krw(r.advance_krw) })}{st === "paid" && r.advance_paid_at ? ` · ${fdate(r.advance_paid_at)}` : ""}</p>
      ) : (
        <>
          <p className="small muted">{t("For overseas trips of 5 days or more, or trips estimated over {amin} KRW: up to {apct}% of the estimated cost, paid before you leave.", { amin: num(config.limits.advance_min_estimate), apct: config.limits.advance_pct })}
            {r.advance_too_late ? "" : r.overseas && days >= 5 ? "" : ` ${t("This trip qualifies only if the estimate is over {amin} KRW.", { amin: num(config.limits.advance_min_estimate) })}`}</p>
          {r.advance_too_late ? <p className="small"><Pill kind="warn">{t("Too late")}</Pill> {t("An advance must be requested at least 5 business days before departure (§14.2).")}</p> : <>
          <div className="row gap wrap">
            <Field label={t("Estimated cost (KRW)")}><input type="number" min="0" value={est} onChange={(e) => { setEst(e.target.value); setAmt(String(Math.floor(Number(e.target.value || 0) * 0.7))); }} /></Field>
            <Field label={t("Advance (KRW)")} hint={t("max. {apct}%", { apct: config.limits.advance_pct })}><input type="number" min="0" value={amt} onChange={(e) => setAmt(e.target.value)} /></Field>
          </div>
          <Btn size="sm" loading={busy} disabled={!est || !amt} onClick={ask}>{t("Request advance")}</Btn></>}
        </>
      )}
    </Card>
  );
}
