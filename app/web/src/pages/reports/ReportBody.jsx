import { t } from "../../i18n.js";
import { useState } from "react";
import { LuSend, LuTrash2, LuPencil, LuCamera, LuInbox, LuWallet, LuSparkles, LuReceipt } from "react-icons/lu";
import { api, fdate, go, krw, num, toast } from "../../lib.jsx";
import { Btn, Card, Checks, Empty, RecBadge, Verdict } from "../../ui.jsx";
import { CAT_ICON } from "../receipts/index.js";
import { ApprovalBoxes } from "./ApprovalBoxes.jsx";
import { DecisionPanel } from "./DecisionPanel.jsx";
import { AddFromInbox, EditExpense, ReportForm, SubmitModal } from "./ReportForms.jsx";

export function ReportBody({ r, reload, embedded }) {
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
          <Card title={t("Trip")} action={r.can_edit && <Btn size="sm" icon={LuPencil} onClick={() => setEdit(true)}>{t("Edit")}</Btn>}>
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
              <tfoot><tr><td /><td><b>{t("Total claim")}</b></td><td className="r"><b>{krw(pre.total_krw)}</b></td><td /></tr></tfoot>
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
