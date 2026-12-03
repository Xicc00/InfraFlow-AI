import { LuMessagesSquare, LuCamera, LuFilePlus, LuCheckCheck, LuInbox, LuWallet, LuArrowRight, LuChartColumn, LuCircleHelp } from "react-icons/lu";
import { ago, fdate, go, krw, useApi, useApp } from "../lib.jsx";
import { Card, Empty, PageHead, Spinner, Status } from "../ui.jsx";

export default function Home() {
  const { me } = useApp();
  const { data, loading } = useApi("/api/home");
  const u = me.user, b = me.badges;
  const hour = new Date().getHours();
  const hello = hour < 12 ? "Good morning" : hour < 18 ? "Good afternoon" : "Good evening";
  return (
    <>
      <PageHead title={`${hello}, ${u.name.split(" ")[1] || u.name}`} sub={`${u.title} · ${u.department}`} />
      {(b.approvals > 0 || b.tickets > 0) && (
        <div className="callouts">
          {b.approvals > 0 && <a className="callout" href="#/approvals"><LuCheckCheck /><span><b>{b.approvals} report{b.approvals > 1 ? "s" : ""} waiting for your approval</b><small>Each one comes with an AI recommendation and the rules it checked.</small></span><LuArrowRight /></a>}
          {b.tickets > 0 && <a className="callout" href="#/desk"><LuInbox /><span><b>{b.tickets} open question{b.tickets > 1 ? "s" : ""} on the Admin desk</b><small>Answer once — publish as FAQ so the AI answers it next time.</small></span><LuArrowRight /></a>}
          {u.role === "executive" && <a className="callout" href="#/insights"><LuChartColumn /><span><b>Pilot results</b><small>CSAT, accuracy, admin time freed and where questions concentrate.</small></span><LuArrowRight /></a>}
        </div>
      )}
      <div className="quick">
        <a href="#/ask" className="q1 tilt"><LuMessagesSquare /><b>Ask a policy question</b><span>“What is the hotel limit in Tokyo?” — answered with the section it comes from.</span></a>
        <a href="#/receipts" className="q2 tilt"><LuCamera /><b>Snap a receipt</b><span>AI reads it, the rules check it before Finance does.{b.inbox ? ` ${b.inbox} in your inbox.` : ""}</span></a>
        <a href="#/reports" className="q3 tilt"><LuFilePlus /><b>Expense report</b><span>Per diem, approval chain and payment date worked out for you.</span></a>
      </div>
      {loading ? <Spinner /> : data && (
        <div className="grid2">
          <Card title="My reports" action={<a className="link" href="#/reports">All reports</a>}>
            {data.next_payment && (
              <div className="pay"><LuWallet /><span><span><b>{krw(data.next_payment.total_krw)}</b> will be paid on <b>{fdate(data.next_payment.payment_date, true)}</b></span><small>{data.next_payment.code} · {data.next_payment.title} (§12.1: paid with payroll on the 25th)</small></span></div>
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
            ) : <Empty title="No reports yet">Create one from the Reports page.</Empty>}
          </Card>
          <Card title="Questions & answers" action={<a className="link" href="#/requests">My requests</a>}>
            {data.tickets.length > 0 && (
              <ul className="list">
                {data.tickets.map((t) => (
                  <li key={t.id} className="click" onClick={() => go("/requests")}>
                    <span><b>{t.subject}</b><small>Admin desk · {t.status === "open" ? "waiting for an answer" : `answered ${ago(t.answered_at)}`}</small></span>
                    <Status s={t.status}>{t.status === "answered" && !t.seen ? "New answer" : t.status}</Status>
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
            ) : <Empty title="No questions yet"><a href="#/ask">Ask your first question →</a></Empty>}
          </Card>
        </div>
      )}
    </>
  );
}
