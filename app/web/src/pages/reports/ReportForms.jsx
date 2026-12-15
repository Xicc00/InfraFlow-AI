import { t, tj } from "../../i18n.js";
import { useEffect, useRef, useState } from "react";
import { LuSend, LuCamera, LuInbox, LuFileText } from "react-icons/lu";
import { api, fdate, go, isPdf, krw, num, toast, useApi, useApp } from "../../lib.jsx";
import { Btn, Checks, Empty, ErrorBox, Field, Modal, Pill, Spinner, Verdict } from "../../ui.jsx";
import { ExpenseFields, fixInput, useCarRate } from "../receipts/index.js";

export function ReportForm({ initial, onSave, onClose, title }) {
  const { me, config } = useApp();
  const [r, setR] = useState(initial || { title: "", purpose: "", destination: "", overseas: false, start_date: "", end_date: "", cost_center: me.user.cost_center || "", preapproval: "", meals_provided: 0 });
  const [busy, setBusy] = useState(false);
  const mineTrips = useApi("/api/trips");
  const approved = ((mineTrips.data && mineTrips.data.mine) || []).filter((x) => x.status === "approved" && x.code);
  const set = (k, v) => setR((x) => ({ ...x, [k]: v }));
  const save = async (e) => { e.preventDefault(); setBusy(true); try { await onSave(r); } catch (x) { toast(x.message, "bad"); } setBusy(false); };
  return (
    <Modal title={title} onClose={onClose} footer={<><Btn onClick={onClose}>{t("Cancel")}</Btn><Btn kind="primary" loading={busy} onClick={save}>{t("Save")}</Btn></>}>
      <form className="fields" onSubmit={save}>
        <Field label={t("Report title")} className="span2"><input value={r.title} onChange={(e) => set("title", e.target.value)} placeholder={t("Tokyo client campaign trip")} required /></Field>
        <Field label={t("Trip purpose")} className="span2"><input value={r.purpose} onChange={(e) => set("purpose", e.target.value)} placeholder={t("Campaign shoot with the Tokyo agency")} /></Field>
        <Field label={t("Destination")}><input value={r.destination} onChange={(e) => set("destination", e.target.value)} placeholder={t("Tokyo")} /></Field>
        <Field label={t("Trip type")}><select value={r.overseas ? "1" : "0"} onChange={(e) => set("overseas", e.target.value === "1")}><option value="0">{t("Domestic (Korea)")}</option><option value="1">{t("Overseas")}</option></select></Field>
        <Field label={t("Start date")}><input type="date" value={r.start_date} onChange={(e) => set("start_date", e.target.value)} /></Field>
        <Field label={t("End date")}><input type="date" value={r.end_date} onChange={(e) => set("end_date", e.target.value)} /></Field>
        <PersonalDays v={r} set={set} />
        <Field label={t("Cost Center Code")} hint={t("CC- + 4 digits · Marketing: budget code · IT: project code")}><input value={r.cost_center} onChange={(e) => set("cost_center", e.target.value)} placeholder={t("CC-3107")} /></Field>
        <Field label={t("Pre-Approval Number")} hint={`${t(r.overseas ? "Required for overseas trips (§2.1)" : "Only if over {pad} KRW (§2.2)", { pad: num(config.limits.pa_domestic) })} · ${t("issued when your trip pre-approval is approved")}`}>
          <input value={r.preapproval} onChange={(e) => set("preapproval", e.target.value.toUpperCase())} placeholder={t("PA-2026-118")} list="my-pa" />
          <datalist id="my-pa">{approved.map((x) => <option key={x.code} value={x.code}>{x.destination} · {fdate(x.start_date)}</option>)}</datalist></Field>
        <Field label={t("Days with meals provided")} hint={t("Per diem −{mred}% on those days (§6.3)", { mred: config.limits.meal_reduction })}><input type="number" min="0" value={r.meals_provided} onChange={(e) => set("meals_provided", Number(e.target.value))} /></Field>
      </form>
    </Modal>
  );
}

/* §18: personal days added before or after the business dates. The business dates above stay the trip; these only widen it. */
export function PersonalDays({ v, set }) {
  const [open, setOpen] = useState(!!(v.travel_start || v.travel_end));
  if (!open) return (
    <div className="span2"><button type="button" className="link small" onClick={() => setOpen(true)}>{t("+ Personal days before or after the trip (§18)")}</button></div>);
  return (
    <>
      <Field label={t("Leaving on")} hint={t("if earlier than the start date: personal days before")}><input type="date" value={v.travel_start || ""} max={v.start_date || undefined} onChange={(e) => set("travel_start", e.target.value)} /></Field>
      <Field label={t("Back on")} hint={t("if later than the end date: personal days after")}><input type="date" value={v.travel_end || ""} min={v.end_date || undefined} onChange={(e) => set("travel_end", e.target.value)} /></Field>
      <p className="span2 muted small">{t("On personal days hotel, per diem and local transport are yours; airfare is paid up to the fare for the business dates — keep a quote (§18.2–18.3).")}</p>
    </>);
}

export function EditExpense({ e, reportId, onClose, onSaved }) {
  const carRate = useCarRate();
  const [f, setF] = useState({ merchant: e.merchant, date: e.date, time: e.time, total: e.amount, currency: e.currency, category: e.category, city: e.city, nights: e.nights, persons: e.persons });
  const [extra, setExtra] = useState(e.extra || {});
  const [payment, setPayment] = useState(e.payment || "personal");
  const [checks, setChecks] = useState(e.checks);
  const [busy, setBusy] = useState(false);
  const timer = useRef(null);
  useEffect(() => {
    clearTimeout(timer.current);
    timer.current = setTimeout(() => api("/api/receipts/check", { method: "POST", body: { fields: f, extra, payment, receipt: e.receipt, receipt_hash: e.receipt_hash, report_id: reportId, expense_id: e.id } })
      .then((r) => setChecks(r.checks)).catch(() => {}), 300);
  }, [f, extra, payment]); // eslint-disable-line react-hooks/exhaustive-deps
  const setField = (k, v) => setF((x) => ({ ...x, [k]: typeof v === "function" ? v(x[k]) : v }));
  const save = async () => {
    setBusy(true);
    try { await api(`/api/expenses/${e.id}`, { method: "PATCH", body: { fields: f, extra, payment } }); onSaved(); onClose(); } catch (x) { toast(x.message, "bad"); }
    setBusy(false);
  };
  return (
    <Modal wide title={`${t("Edit")} · ${e.merchant || t(e.category)}`} onClose={onClose} footer={<><Btn onClick={onClose}>{t("Cancel")}</Btn><Btn kind="primary" loading={busy} onClick={save}>{t("Save line")}</Btn></>}>
      <div className="edit-grid">
        <div>{e.receipt_url ? (isPdf(e.receipt) ? <object className="pdf-view pdf-obj thumb-lg" data={e.receipt_url} type="application/pdf" aria-label={t("PDF receipt")}><a href={e.receipt_url} target="_blank" rel="noreferrer"><LuFileText />{t("Open the PDF")}</a></object> : <img className="thumb-lg" src={e.receipt_url} alt={t("Receipt")} />) : <Pill>{t("Paper receipt on file")}</Pill>}<ExpenseFields f={f} setField={setField} extra={extra} setExtra={setExtra} payment={payment} setPayment={setPayment} /></div>
        <div><Checks items={checks} renderInput={fixInput(extra, setExtra, setField, setPayment, carRate)} /></div>
      </div>
    </Modal>
  );
}

export function AddFromInbox({ reportId, onClose, onDone }) {
  const { data, loading } = useApi("/api/expenses");
  const [sel, setSel] = useState([]);
  const [busy, setBusy] = useState(false);
  const add = async () => {
    setBusy(true);
    for (const id of sel) { try { await api(`/api/expenses/${id}`, { method: "PATCH", body: { report_id: Number(reportId) } }); } catch (x) { toast(x.message, "bad"); } }
    setBusy(false); onDone(); onClose();
  };
  return (
    <Modal title={t("Add receipts from your inbox")} onClose={onClose} footer={<><Btn icon={LuCamera} onClick={() => go("/receipts")}>{t("Scan a new receipt")}</Btn><Btn kind="primary" loading={busy} disabled={!sel.length} onClick={add}>{sel.length ? t("Add {n}", { n: sel.length }) : t("Add")}</Btn></>}>
      {loading ? <Spinner /> : !data.length ? <Empty icon={LuInbox} title={t("Inbox is empty")}>{t("Scan receipts on the Receipts page first.")}</Empty> : (
        <ul className="pick">
          {data.map((e) => (
            <li key={e.id}><label><input type="checkbox" checked={sel.includes(e.id)} onChange={(x) => setSel(x.target.checked ? [...sel, e.id] : sel.filter((i) => i !== e.id))} />
              <span><b>{e.merchant || e.category}</b><small>{fdate(e.date)} · {t(e.category)}</small></span><span>{krw(e.amount_krw)}</span></label></li>
          ))}
        </ul>
      )}
    </Modal>
  );
}

export function SubmitModal({ r, onClose, onDone }) {
  const pre = r.precheck;
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState(null);
  const submit = async () => {
    setBusy(true); setErr(null);
    try { await api(`/api/reports/${r.id}/submit`, { method: "POST", body: { note } }); toast(t("Submitted — your approver has been notified")); onDone(); }
    catch (x) { setErr(x.message); }
    setBusy(false);
  };
  return (
    <Modal title={t("Submit for approval")} onClose={onClose} footer={<><Btn onClick={onClose}>{t("Cancel")}</Btn><Btn kind="primary" icon={LuSend} loading={busy} onClick={submit}>{t("Submit")}</Btn></>}>
      <p>{tj("Total {total} → approved by {chain}.", { total: <b>{krw(pre.total_krw)}</b>, chain: <b>{(pre.chain_labels || pre.chain || []).map((c) => t(c)).join(" → ")}</b> })}</p>
      <Verdict verdict={pre.verdict} errors={pre.errors} warnings={pre.warnings} />
      {(pre.errors > 0 || pre.warnings > 0) && (
        <Field label={t(pre.errors ? "Explain the errors to your approver (required)" : "Note to your approver (optional)")}>
          <textarea rows={3} value={note} onChange={(e) => setNote(e.target.value)} placeholder={t("e.g. The conference hotel was full; Department Head approved the exception.")} />
        </Field>
      )}
      <ErrorBox error={err} />
    </Modal>
  );
}
