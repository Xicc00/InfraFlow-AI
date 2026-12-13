import { t } from "../../i18n.js";
import { ago, fdate, useApp } from "../../lib.jsx";
import { Seal } from "../../ui.jsx";

const stampDate = (ts) => (ts ? `${ts.slice(5, 7)}.${ts.slice(8, 10)}` : "");

const isFresh = (ts) => !!ts && Date.now() - new Date(ts.replace(" ", "T") + "+09:00").getTime() < 20000;

/* 결재란 — the approval boxes of a Korean paper form: one box per approver, stamped when they decide (§3). */

export function ApprovalBoxes({ r }) {
  const pre = r.precheck || {};
  const chain = pre.chain && pre.chain.length ? pre.chain : ["Direct Manager"];
  const steps = chain.map((label, i) => ({ label, a: (r.approvals || []).filter((x) => x.step === i + 1).slice(-1)[0] }));
  const sub = r.submitted_at && r.status !== "draft";
  const lastName = (n) => (n || "").split(" ")[0];
  const style = useApp().config?.seal_style || "korean";
  return (
    <section className="card gyeol-card">
      <div className="gyeol">
        <div className="gyeol-side"><b>결재</b><span>{t("Approval")}</span></div>
        <div className="gbox">
          <div className="gbox-h">{t("Employee")}</div>
          <div className="gbox-b">{sub ? <Seal kind="submit" style={style} name={lastName(r.employee)} date={stampDate(r.submitted_at)} /> : <span className="gbox-empty">{t("draft")}</span>}</div>
          <div className="gbox-f">{r.employee}</div>
        </div>
        {steps.map(({ label, a }) => (
          <div key={label} className={`gbox ${a && !a.decision ? "now" : ""}`}>
            <div className="gbox-h">{t(label)}</div>
            <div className="gbox-b">
              {a && a.decision ? <Seal kind={a.decision} style={style} name={lastName(a.approver)} date={stampDate(a.decided_at)} fresh={isFresh(a.decided_at)} />
                : a ? <span className="gbox-wait">{t("waiting")}<br />{ago(a.created_at)}</span> : <span className="gbox-empty">—</span>}
            </div>
            <div className="gbox-f" title={a && a.behalf_name ? t("for {name} (대결, §3.3)", { name: a.behalf_name }) : a && a.escalated_from_name ? t("escalated from {name} (§3.1)", { name: a.escalated_from_name }) : ""}>
              {a ? a.approver : t("not yet")}{a && a.behalf_name ? <small className="gbox-by">{t("for {name}", { name: a.behalf_name })}</small> : null}
              {a && a.escalated_from_name ? <small className="gbox-by">{t("escalated")}</small> : null}</div>
          </div>
        ))}
      </div>
      {(r.approvals || []).filter((a) => a.comment).map((a) => <p key={a.id} className="gyeol-note"><b>{a.approver}{Math.abs(a.step) === 99 ? ` · ${t("Finance check")}` : ""}:</b> {t(a.comment)}</p>)}
      <p className="gyeol-pay">{r.payment_date
        ? <>{t(r.paid ? "Paid with payroll on {date} (§12.1)" : "Finance checks it and pays it with payroll on {date} (§3.5, §12.1)", { date: fdate(r.payment_date, true) })}</>
        : <>{t("Route by total claim (§3). Approved reports are paid with payroll on the 25th (§12.1).")}</>}</p>
    </section>
  );
}
