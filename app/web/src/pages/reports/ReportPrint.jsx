// The archive copy of a report: one printable sheet (A4) with the 결재 approval boxes and their seals, every line,
// the policy check at submission, the approval history and the receipts — "Print / Save as PDF" in the browser.
import { t } from "../../i18n.js";
import { LuArrowLeft, LuPrinter, LuFileText } from "react-icons/lu";
import { fdate, go, isPdf, krw, num, useApi, useApp } from "../../lib.jsx";
import { Btn, Spinner } from "../../ui.jsx";
import { ApprovalBoxes } from "./ApprovalBoxes.jsx";

const DECISION = { approve: "Approved", return: "Returned", reject: "Rejected" };

export function ReportPrint({ id }) {
  const { config } = useApp();
  const { data: r, loading } = useApi(`/api/reports/${id}`);
  if (loading && !r) return <Spinner />;
  if (!r) return null;
  const pre = r.precheck || {};
  const pd = pre.per_diem || {};
  const flags = (pre.items || []).filter((x) => x.sev === "error" || x.sev === "warn");
  const lines = r.expenses || [];
  const receipts = lines.filter((e) => e.receipt_url);
  const now = new Date(), p2 = (n) => String(n).padStart(2, "0");
  const printed = `${now.getFullYear()}-${p2(now.getMonth() + 1)}-${p2(now.getDate())} ${p2(now.getHours())}:${p2(now.getMinutes())}`;
  return (
    <div className="print-wrap">
      <div className="print-bar">
        <Btn icon={LuArrowLeft} onClick={() => go(`/reports/${r.id}`)}>{t("Back to the report")}</Btn>
        <Btn kind="primary" icon={LuPrinter} onClick={() => window.print()}>{t("Print / Save as PDF")}</Btn>
        <span className="muted small">{t("In the print dialog choose \"Save as PDF\" to file the archive copy.")}</span>
      </div>
      <article className="print-sheet">
        <header className="ps-head">
          <div>
            <p className="ps-co">{config.company}</p>
            <h1>{t("Travel expense report")} <span>출장비 정산서</span></h1>
            <p className="ps-meta">{r.code} · {t(r.status === "paid" ? "Paid" : r.status === "approved" ? "Approved" : r.status === "submitted" ? "Waiting for approval" : r.status === "returned" ? "Returned" : r.status === "rejected" ? "Rejected" : "Draft")}{r.payment_date ? ` · ${t(r.paid ? "paid on {date}" : "payment on {date}", { date: fdate(r.payment_date, true) })}` : ""}</p>
          </div>
        </header>
        <ApprovalBoxes r={r} />
        <table className="ps-info">
          <tbody>
            <tr><th>{t("Employee")}</th><td>{r.employee} · {t(r.department)}</td><th>{t("Cost Center Code")}</th><td>{r.cost_center || "—"}</td></tr>
            <tr><th>{t("Trip purpose")}</th><td colSpan={3}>{r.purpose || "—"}</td></tr>
            <tr><th>{t("Destination")}</th><td>{r.destination}{r.overseas ? ` · ${t("overseas")}` : ""}</td><th>{t("Dates")}</th><td>{fdate(r.start_date, true)} – {fdate(r.end_date, true)}</td></tr>
            <tr><th>{t("Pre-Approval Number")}</th><td>{r.preapproval || "—"}{r.budget ? ` · ${t("estimate")} ${krw(r.budget.estimate)}` : ""}</td><th>{t("Submitted")}</th><td>{r.submitted_at ? fdate(r.submitted_at, true) : "—"}</td></tr>
          </tbody>
        </table>
        <h2>{t("Expenses")}</h2>
        <table className="ps-lines">
          <thead><tr><th>{t("Date")}</th><th>{t("Category")}</th><th>{t("Merchant")}</th><th className="r">{t("Amount")}</th><th className="r">KRW</th><th>{t("Paid with")}</th><th>{t("Receipt")}</th></tr></thead>
          <tbody>
            {lines.map((e) => (
              <tr key={e.id}>
                <td>{fdate(e.date)}</td><td>{t(e.category)}</td><td>{e.merchant}</td>
                <td className="r">{e.currency !== "KRW" ? `${num(e.amount, e.currency === "USD" || e.currency === "EUR" ? 2 : 0)} ${e.currency}` : ""}</td>
                <td className="r">{num(e.amount_krw)}</td>
                <td>{t(e.payment === "corporate" ? "Corporate card" : "Personal")}</td>
                <td>{e.receipt_url ? (isPdf(e.receipt) ? "PDF" : "✓") : t("on file")}</td>
              </tr>
            ))}
            {pd.days ? <tr><td colSpan={4}>{t("Per diem")} · {pd.label}</td><td className="r">{num(pd.total_krw)}</td><td colSpan={2} /></tr> : null}
          </tbody>
          <tfoot>
            <tr><td colSpan={4}>{t("Total claim")}</td><td className="r">{num(r.total_krw)}</td><td colSpan={2} /></tr>
            {r.corporate_krw ? <tr><td colSpan={4}>{t("Paid with the corporate card (not reimbursed)")}</td><td className="r">−{num(r.corporate_krw)}</td><td colSpan={2} /></tr> : null}
            {r.advance_krw && ["paid", "settled"].includes(r.advance_status) ? <tr><td colSpan={4}>{t("Travel advance already paid (§14)")}</td><td className="r">−{num(r.advance_krw)}</td><td colSpan={2} /></tr> : null}
            <tr className="ps-pay"><td colSpan={4}>{t(r.payout_krw < 0 ? "To repay to the company" : "Paid to the employee")}</td><td className="r">{num(Math.abs(r.payout_krw))}</td><td colSpan={2} /></tr>
          </tfoot>
        </table>
        <h2>{t("Policy check at submission")}</h2>
        {flags.length ? <ul className="ps-flags">{flags.map((x, i) => <li key={i} className={x.sev}>{x.text} <span>({x.ref})</span></li>)}</ul>
          : <p className="small">{t("All lines passed the policy checks.")}</p>}
        <h2>{t("Approval history")}</h2>
        <table className="ps-lines">
          <thead><tr><th>{t("Step")}</th><th>{t("Approver")}</th><th>{t("Decision")}</th><th>{t("When")}</th><th>{t("Comment")}</th></tr></thead>
          <tbody>
            {(r.approvals || []).filter((a) => a.step > 0 || Math.abs(a.step) === 99).map((a) => (
              <tr key={a.id}><td>{t(a.label)}</td><td>{a.approver}{a.behalf_name ? ` (${t("for {name}", { name: a.behalf_name })})` : ""}</td>
                <td>{a.decision ? t(DECISION[a.decision] || a.decision) : t("waiting")}</td><td>{a.decided_at ? fdate(a.decided_at, true) : "—"}</td><td>{a.comment ? t(a.comment) : ""}</td></tr>
            ))}
          </tbody>
        </table>
        {receipts.length > 0 && <>
          <h2 className="ps-break">{t("Receipts")}</h2>
          <div className="ps-receipts">
            {receipts.map((e) => (
              <figure key={e.id}>
                {isPdf(e.receipt) ? <div className="pdf-tile"><LuFileText /><b>PDF</b></div> : <img src={e.receipt_url} alt={e.merchant} />}
                <figcaption>{fdate(e.date)} · {e.merchant} · {num(e.amount_krw)} KRW{isPdf(e.receipt) ? ` · ${t("PDF e-receipt kept in the system")}` : ""}</figcaption>
              </figure>
            ))}
          </div>
        </>}
        <footer className="ps-foot">{t("Archive copy printed {when} from InfraFlow AI · amounts in KRW at the rate of each receipt date (§9.2)", { when: printed })}</footer>
      </article>
    </div>
  );
}
