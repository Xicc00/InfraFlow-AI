import { t, tj } from "../i18n.js";
import { LuMessagesSquare, LuCamera, LuFilePlus, LuCheckCheck, LuInbox, LuWallet, LuArrowRight, LuChartColumn, LuCircleHelp } from "react-icons/lu";
import { ago, fdate, go, krw, useApi, useApp } from "../lib.jsx";
import { Card, Empty, PageHead, Spinner, Status } from "../ui.jsx";

export default function Home() {
  const { me } = useApp();
  const { data, loading } = useApi("/api/home");
  const u = me.user, b = me.badges;
  const hour = new Date().getHours();
  const hello = t(hour < 12 ? "Good morning, {name}" : hour < 18 ? "Good afternoon, {name}" : "Good evening, {name}", { name: u.name.split(" ")[1] || u.name });
  return (
    <>
      <PageHead title={hello} sub={`${t(u.title)} · ${t(u.department)}`} />
      {(b.approvals > 0 || b.tickets > 0) && (
        <div className="callouts">
          {b.approvals > 0 && <a className="callout" href="#/approvals"><LuCheckCheck /><span><b>{t(b.approvals > 1 ? "{n} reports waiting for your approval" : "{n} report waiting for your approval", { n: b.approvals })}</b><small>{t("Each one comes with an AI recommendation and the rules it checked.")}</small></span><LuArrowRight /></a>}
          {b.tickets > 0 && <a className="callout" href="#/desk"><LuInbox /><span><b>{t(b.tickets > 1 ? "{n} open questions on the Admin desk" : "{n} open question on the Admin desk", { n: b.tickets })}</b><small>{t("Answer once — publish as FAQ so the AI answers it next time.")}</small></span><LuArrowRight /></a>}
          {u.role === "executive" && <a className="callout" href="#/insights"><LuChartColumn /><span><b>{t("Pilot results")}</b><small>{t("CSAT, accuracy, admin time freed and where questions concentrate.")}</small></span><LuArrowRight /></a>}
        </div>
      )}
      <div className="quick">
        <a href="#/ask" className="q1 tilt"><LuMessagesSquare /><b>{t("Ask a policy question")}</b><span>{t("“What is the hotel limit in Tokyo?” — answered with the section it comes from.")}</span></a>
        <a href="#/receipts" className="q2 tilt"><LuCamera /><b>{t("Snap a receipt")}</b><span>{t("AI reads it, the rules check it before Finance does.")}{b.inbox ? " " + t("{n} in your inbox.", { n: b.inbox }) : ""}</span></a>
        <a href="#/reports" className="q3 tilt"><LuFilePlus /><b>{t("Expense report")}</b><span>{t("Per diem, approval chain and payment date worked out for you.")}</span></a>
      </div>
      {loading ? <Spinner /> : data && (
        <div className="grid2">
          <Card title={t("My reports")} action={<a className="link" href="#/reports">{t("All reports")}</a>}>
            {data.next_payment && (
              <div className="pay"><LuWallet /><span><span>{tj("{amount} will be paid on {date}", { amount: <b>{krw(data.next_payment.payout_krw ?? data.next_payment.total_krw)}</b>, date: <b>{fdate(data.next_payment.payment_date, true)}</b> })}</span><small>{data.next_payment.code} · {data.next_payment.title} {t("(§12.1: paid with payroll on the 25th)")}</small></span></div>
            )}
            {data.reports.length ? (
              <ul className="list">
                {data.reports.map((r) => (
                  <li key={r.id} onClick={() => go(`/reports/${r.id}`)} className="click">
                    <span><b>{r.title || r.destination || r.code}</b><small>{r.code} · {fdate(r.start_date)}–{fdate(r.end_date)} · {krw(r.total_krw)}</small></span>
                    <Status s={r.status}>{r.stage}</Status>
                  </li>
                ))}
              </ul>
            ) : <Empty title={t("No reports yet")}>{t("Create one from the Reports page.")}</Empty>}
          </Card>
          <Card title={t("Questions & answers")} action={<a className="link" href="#/requests">{t("My requests")}</a>}>
            {data.tickets.length > 0 && (
              <ul className="list">
                {data.tickets.map((tk) => (
                  <li key={tk.id} className="click" onClick={() => go("/requests")}>
                    <span><b>{tk.subject}</b><small>{t("Admin desk")} · {tk.status === "open" ? t("waiting for an answer") : t("answered {when}", { when: ago(tk.answered_at) })}</small></span>
                    <Status s={tk.status}>{tk.status === "answered" && !tk.seen ? t("New answer") : t(tk.status)}</Status>
                  </li>
                ))}
              </ul>
            )}
            {data.questions.length ? (
              <ul className="list">
                {data.questions.map((q) => (
                  <li key={q.id}><span className="qline"><LuCircleHelp className={q.found ? "ok-c" : "warn-c"} /> {q.text}</span><small className="muted">{ago(q.created_at)}</small></li>
                ))}
              </ul>
            ) : <Empty title={t("No questions yet")}><a href="#/ask">{t("Ask your first question →")}</a></Empty>}
          </Card>
        </div>
      )}
    </>
  );
}
