import { t } from "../i18n.js";
import { useState } from "react";
import { LuBanknote, LuDownload, LuUndo2, LuHandCoins, LuCheck } from "react-icons/lu";
import { api, downloadFile, fdate, go, krw, num, toast, useApi, useApp } from "../lib.jsx";
import { Btn, Card, Empty, ErrorBox, Field, Modal, PageHead, Pill, Spinner, Stat, Tabs } from "../ui.jsx";
import { RatesCard } from "./settings/SystemCards.jsx";
import { CardStatement, JournalExport } from "./settings/FinanceCards.jsx";

/* Finance: after the last approval, Finance checks receipts and amounts and pays with payroll on the 25th (§3.5, §12).
   Nothing is "paid" until Finance confirms it here. */
export default function Payments() {
  const { refresh, config, me } = useApp();
  const canPay = (config.duties?.pay || ["admin", "executive", "finance"]).includes(me.user.role);   // Auditors and, with separated duties, the Admin desk only look
  const { data, error, setData, reload } = useApi("/api/payments");
  const [tab, setTab] = useState("pay");
  const [sel, setSel] = useState([]);
  const [busy, setBusy] = useState(false);
  const [ret, setRet] = useState(null);
  if (error) return <><PageHead title={t("Payments")} /><ErrorBox error={error} retry={reload} /></>;
  if (!data) return <><PageHead title={t("Payments")} /><Spinner /></>;
  const all = data.groups.flatMap((g) => g.items);
  const toggle = (id) => setSel((x) => (x.includes(id) ? x.filter((y) => y !== id) : [...x, id]));
  const pay = async (ids, day) => {
    setBusy(true);
    try { const r = await api("/api/payments/pay", { method: "POST", body: { ids, paid_on: day } }); setData(r); setSel([]); refresh(); toast(t("{n} report(s) marked as paid — employees were notified", { n: r.paid_ids.length })); }
    catch (e) { toast(e.message, "bad"); }
    setBusy(false);
  };
  const csv = (kind, params) => downloadFile(`/api/payments/export?kind=${kind}&${params}`, `infraflow-${kind}.csv`).catch((e) => toast(e.message, "bad"));
  const payAdvance = async (a) => {
    try { setData(await api(`/api/reports/${a.id}/advance/pay`, { method: "POST" })); refresh(); toast(t("Advance marked as paid — the employee was notified")); }
    catch (e) { toast(e.message, "bad"); }
  };
  const open = data.advances.filter((a) => a.advance_status === "requested").length;
  const due = data.groups.reduce((s, g) => s + g.payout_krw, 0);
  return (
    <>
      <PageHead title={t("Payments")} sub={t("Approved reports are checked by Finance and paid with payroll on the 25th; corporate-card lines and travel advances are deducted (§3.5, §12, §14).")} />
      {!canPay && <p className="readonly-note"><Pill kind="info">{t("read-only")}</Pill> {t("Only Finance marks reports paid, returns them or pays advances (separation of duties). You can look and export.")}</p>}
      <div className="stats3">
        <Stat icon={LuBanknote} label={t("Ready to pay")} value={all.length} sub={t("{amt} in total", { amt: krw(due) })} />
        <Stat icon={LuHandCoins} label={t("Advance requests")} value={open} sub={t("paid, not settled yet: {n}", { n: data.advances.filter((a) => a.advance_status === "paid").length })} />
        <Stat icon={LuCheck} label={t("Paid recently")} value={data.paid.length} sub={data.paid[0] ? t("last on {date}", { date: fdate(data.paid[0].paid_at, true) }) : "—"} />
      </div>
      <Tabs value={tab} onChange={setTab} tabs={[["pay", "To check & pay", all.length], ["advances", "Travel advances", open], ["paid", "Paid"], ["cards", "Card statement"]]} />
      {tab === "pay" && (!data.groups.length ? <Card><Empty icon={LuCheck} title={t("Nothing waiting for payment")} /></Card> : data.groups.map((g) => {
        const ids = g.items.map((x) => x.id);
        const chosen = sel.filter((x) => ids.includes(x));
        return (
          <Card key={g.pay_date} pad={false} title={t("Payroll on {date}", { date: fdate(g.pay_date, true) })} sub={t("{n} report(s) · {amt} to employees", { n: g.items.length, amt: krw(g.payout_krw) })}
            action={<div className="row gap wrap">
              <Btn size="sm" icon={LuDownload} onClick={() => csv("payroll", `date=${g.pay_date}`)}>{t("Payroll file")}</Btn>
              <Btn size="sm" icon={LuDownload} onClick={() => csv("lines", `date=${g.pay_date}`)}>{t("Accounting lines")}</Btn>
              <JournalExport status="approved" />
              {canPay && <Btn size="sm" kind="primary" loading={busy} disabled={!chosen.length} onClick={() => pay(chosen, g.pay_date)}>{chosen.length ? t("Mark {n} as paid", { n: chosen.length }) : t("Select reports to pay")}</Btn>}
            </div>}>
            <div className="tbl-scroll">
              <table className="tbl compact">
                <thead><tr><th>{canPay && <input type="checkbox" aria-label={t("Select all")} checked={chosen.length === ids.length} onChange={(e) => setSel((x) => (e.target.checked ? [...new Set([...x, ...ids])] : x.filter((y) => !ids.includes(y))))} />}</th>
                  <th>{t("Report")}</th><th>{t("Employee")}</th><th className="r">{t("Total claim")}</th><th className="r">{t("Corporate card")}</th><th className="r">{t("Advance")}</th><th className="r">{t("To pay")}</th><th /></tr></thead>
                <tbody>{g.items.map((x) => (
                  <tr key={x.id}>
                    <td>{canPay && <input type="checkbox" checked={sel.includes(x.id)} onChange={() => toggle(x.id)} aria-label={x.code} />}</td>
                    <td><a href={`#/reports/${x.id}`} onClick={(e) => { e.preventDefault(); go(`/reports/${x.id}`); }}><b>{x.code}</b></a><div className="muted small">{x.title}</div></td>
                    <td>{x.employee}<div className="muted small">{t(x.department)} · {x.cost_center}</div></td>
                    <td className="r">{krw(x.total_krw)}</td><td className="r muted">{x.corporate_krw ? `−${krw(x.corporate_krw)}` : "—"}</td>
                    <td className="r muted">{x.advance_krw ? `−${krw(x.advance_krw)}` : "—"}</td>
                    <td className="r"><b className={x.payout_krw < 0 ? "bad-c" : ""}>{krw(x.payout_krw)}</b>{x.payout_krw < 0 && <div className="small bad-c">{t("employee repays")}</div>}</td>
                    <td className="r">{canPay && <button className="icon-btn" title={t("Return to the employee")} aria-label={t("Return to the employee")} onClick={() => setRet(x)}><LuUndo2 /></button>}</td>
                  </tr>))}</tbody>
              </table>
            </div>
          </Card>);
      }))}
      {me.user.role === "finance" && tab === "pay" && <RatesCard admin />}
      {tab === "cards" && <CardStatement canPay={canPay} />}
      {tab === "advances" && (!data.advances.length ? <Card><Empty icon={LuHandCoins} title={t("No open travel advances")} /></Card> : (
        <Card pad={false} sub={t("§14: up to {apct}% of the estimated cost for overseas trips of 5+ days or estimates over {amin} KRW; settled in the trip's report, deducted from payroll if not settled 30 days after the trip.", { apct: config.limits.advance_pct, amin: num(config.limits.advance_min_estimate) })}>
          <table className="tbl compact">
            <thead><tr><th>{t("Report")}</th><th>{t("Employee")}</th><th className="r">{t("Estimate")}</th><th className="r">{t("Advance")}</th><th>{t("Status")}</th><th /></tr></thead>
            <tbody>{data.advances.map((a) => (
              <tr key={a.id}>
                <td><b>{a.code}</b><div className="muted small">{a.title} · {fdate(a.start_date)}–{fdate(a.end_date)}</div></td>
                <td>{a.employee}</td><td className="r">{krw(a.estimate_krw)}</td><td className="r"><b>{krw(a.advance_requested)}</b></td>
                <td>{a.advance_status === "requested" ? <Pill kind="warn">{t("requested")}</Pill> : <Pill kind={a.overdue ? "bad" : "ok"}>{t(a.overdue ? "not settled after 30 days — deduct (§14.4)" : "paid · settle in report")}</Pill>}</td>
                <td className="r">{canPay && a.advance_status === "requested" && <Btn size="sm" kind="primary" onClick={() => payAdvance(a)}>{t("Mark advance paid")}</Btn>}</td>
              </tr>))}</tbody>
          </table>
        </Card>))}
      {tab === "paid" && (!data.paid.length ? <Card><Empty title={t("No payments yet")} /></Card> : (
        <Card pad={false} action={<span className="row gap"><Btn size="sm" icon={LuDownload} onClick={() => csv("lines", "status=paid")}>{t("Accounting lines")}</Btn><JournalExport status="paid" /></span>}>
          <table className="tbl compact">
            <thead><tr><th>{t("Paid on")}</th><th>{t("Report")}</th><th>{t("Employee")}</th><th className="r">{t("Paid")}</th></tr></thead>
            <tbody>{data.paid.map((x) => <tr key={x.id}><td>{fdate(x.paid_at, true)}</td><td><b>{x.code}</b> <span className="muted small">{x.title}</span></td><td>{x.employee}</td><td className="r">{krw(x.payout_krw)}</td></tr>)}</tbody>
          </table>
        </Card>))}
      {ret && <ReturnModal r={ret} onClose={() => setRet(null)} onDone={(d) => { setData(d); setRet(null); refresh(); }} />}
    </>
  );
}

function ReturnModal({ r, onClose, onDone }) {
  const [c, setC] = useState("");
  const [busy, setBusy] = useState(false);
  const go_ = async () => {
    setBusy(true);
    try { onDone(await api(`/api/reports/${r.id}/finance-return`, { method: "POST", body: { comment: c } })); toast(t("Returned to the employee")); }
    catch (e) { toast(e.message, "bad"); }
    setBusy(false);
  };
  return (
    <Modal title={t("Return {code} to the employee?", { code: r.code })} onClose={onClose}
      footer={<><Btn onClick={onClose}>{t("Cancel")}</Btn><Btn kind="ghost-bad" loading={busy} disabled={c.trim().length < 3} onClick={go_}>{t("Return")}</Btn></>}>
      <p className="small">{t("The employee corrects it and submits again; the approval line starts again (§3.5).")}</p>
      <Field label={t("What needs to be fixed")}><textarea rows={3} value={c} onChange={(e) => setC(e.target.value)} placeholder={t("e.g. the hotel folio is missing for the second night")} /></Field>
    </Modal>
  );
}
