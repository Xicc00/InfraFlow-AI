import { useEffect, useState } from "react";
import { LuCreditCard, LuExternalLink, LuReceipt } from "react-icons/lu";
import { t, tm } from "../../i18n.js";
import { api, fdate, krw, toast, useApi } from "../../lib.jsx";
import { Btn, Card, Pill, Spinner } from "../../ui.jsx";

const STATE = {
  trial: ["info", tm("pilot")], active: ["ok", tm("paid")], past_due: ["warn", tm("payment due")],
  suspended: ["bad", tm("suspended")], cancelled: ["bad", tm("cancelled")],
};
const BACK = { ok: [tm("Payment set up. Thank you!"), "ok"], fail: [tm("The card registration was not completed."), "bad"],
  declined: [tm("The card payment was declined."), "bad"], cancel: [tm("Checkout cancelled — nothing was charged."), "bad"] };

/* Several companies on one server: what this company pays, until when, and the buttons that open the payment
   provider's own page (Toss Payments for Korean cards, Stripe for cards worldwide). */
export default function BillingCard() {
  const { data: b, loading, reload } = useApi("/api/billing");
  const [plan, setPlan] = useState("department");
  const [n, setN] = useState(1);
  const [busy, setBusy] = useState("");
  useEffect(() => {
    const m = window.location.hash.match(/[?&]billing=(\w+)/);
    if (m && BACK[m[1]]) { toast(t(BACK[m[1]][0]), BACK[m[1]][1]); window.history.replaceState(null, "", "#/settings"); }
  }, []);
  useEffect(() => { if (b && (b.plan === "department" || b.plan === "company")) { setPlan(b.plan); if (b.plan === "department") setN(b.departments || 1); } }, [b]);
  if (loading || !b) return <Card title={<><LuCreditCard /> {t("Subscription & payment")}</>}><Spinner /></Card>;
  const [kind, label] = STATE[b.state] || ["", b.state];
  const deps = plan === "department" ? Math.max(1, Math.min(9, Number(n) || 1)) : 10;
  const price = plan === "department" ? b.prices.department.total * deps : b.prices.company.total;
  const go = async (which) => {
    setBusy(which);
    try {
      if (which === "toss") {
        await api("/api/billing/toss/start", { method: "POST", body: { plan, departments: deps } });
        window.location.href = "/api/billing/toss/page";
        return;
      }
      const r = await api(which === "portal" ? "/api/billing/stripe/portal" : "/api/billing/stripe/checkout", { method: "POST", body: { plan, departments: deps } });
      window.location.href = r.url;
      return;
    } catch (e) { toast(e.data?.detail ? `${e.message} ${e.data.detail}` : e.message, "bad"); }
    setBusy("");
    reload();
  };
  const until = b.ends;
  return (
    <Card title={<><LuCreditCard /> {t("Subscription & payment")}</>}
      sub={t("Prices are per month and include {vat}% VAT. Card details are entered on the payment provider's own page; this server keeps only its token.", { vat: b.vat_percent })}>
      <div className="row between bill-head">
        <span><Pill kind={kind}>{t(label)}</Pill>{" "}
          {b.state === "trial" ? t("The pilot runs until {date}.", { date: fdate(until, true) })
            : b.state === "suspended" || b.state === "cancelled" ? (until && until < new Date().toISOString().slice(0, 10) ? t("Ended on {date}.", { date: fdate(until, true) }) : "")
              : until ? t("Paid until {date}.", { date: fdate(until, true) }) : t("Invoiced — no end date.")}</span>
        {b.provider && <span className="muted small">{b.provider === "toss" ? "Toss Payments" : b.provider === "stripe" ? "Stripe" : b.provider}{b.card_on_file ? ` · ${t("card on file")}` : ""}</span>}
      </div>
      {(b.state === "past_due" || b.state === "suspended") && <p className={`small ${b.state === "suspended" ? "bad-c" : "warn-c"}`}>
        {b.state === "suspended" ? t("Payment is overdue: only sign-in, this page and data export work until a payment goes through. Nothing has been deleted.")
          : t("The last payment did not go through. Everything keeps working for {n} days; then the service pauses until it is paid.", { n: b.grace_days })}</p>}
      {b.providers.length ? (
        <>
          <div className="bill-plans" role="radiogroup" aria-label={t("Plan")}>
            <label className={`bill-plan ${plan === "department" ? "on" : ""}`}>
              <input type="radio" name="plan" checked={plan === "department"} onChange={() => setPlan("department")} />
              <b>{t("Department Plan")}</b><span className="muted small">{t("{price} per department and month · up to 60 people and 5 documents each", { price: krw(b.prices.department.total) })}</span>
              {plan === "department" && <span className="row gap small">{t("Departments")}
                <input type="number" min={1} max={9} value={n} onChange={(e) => setN(e.target.value)} className="bill-n" aria-label={t("Departments")} /></span>}
            </label>
            <label className={`bill-plan ${plan === "company" ? "on" : ""}`}>
              <input type="radio" name="plan" checked={plan === "company"} onChange={() => setPlan("company")} />
              <b>{t("Company Package")}</b><span className="muted small">{t("{price} per month · up to 10 departments and 600 people", { price: krw(b.prices.company.total) })}</span>
            </label>
          </div>
          <div className="row gap wrap">
            <b className="bill-total">{t("{price} per month", { price: krw(price) })}</b>
            {b.providers.includes("toss") && <Btn kind="primary" icon={LuCreditCard} loading={busy === "toss"} onClick={() => go("toss")}>
              {b.card_on_file ? t("Change card or plan (Toss Payments)") : t("Pay by card (Toss Payments)")}</Btn>}
            {b.providers.includes("stripe") && <Btn icon={LuCreditCard} loading={busy === "stripe"} onClick={() => go("stripe")}>{t("Subscribe with Stripe")}</Btn>}
            {b.portal && <Btn kind="ghost" icon={LuExternalLink} loading={busy === "portal"} onClick={() => go("portal")}>{t("Manage card and invoices (Stripe)")}</Btn>}
          </div>
        </>
      ) : <p className="muted small">{t("Card payment is not set up on this server. The operator invoices this company; ask them to extend the plan.")}</p>}
      {b.events.length > 0 && (
        <div className="tbl-scroll mt">
          <table className="tbl compact">
            <thead><tr><th><LuReceipt /> {t("Payments")}</th><th>{t("Provider")}</th><th className="r">{t("Amount")}</th><th>{t("Status")}</th></tr></thead>
            <tbody>{b.events.map((e, i) => (
              <tr key={i}><td>{fdate(e.created_at, true)}</td><td>{e.provider}</td><td className="r">{e.amount != null ? (e.currency === "KRW" || !e.currency ? krw(e.amount) : `${e.amount} ${e.currency}`) : "—"}</td>
                <td><Pill kind={/DONE|paid|succeeded/i.test(e.status) ? "ok" : /HTTP|fail/i.test(e.status) ? "bad" : ""}>{e.status || e.kind}</Pill></td></tr>))}</tbody>
          </table>
        </div>)}
    </Card>
  );
}
