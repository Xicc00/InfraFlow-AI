import { useState } from "react";
import { LuCreditCard, LuFileUp, LuBookOpenCheck, LuPlus, LuDownload, LuTriangleAlert, LuCheck } from "react-icons/lu";
import { t } from "../../i18n.js";
import { api, downloadFile, fdate, go, krw, num, toast, useApi } from "../../lib.jsx";
import { Btn, Card, Empty, Field, Modal, Pill, Spinner } from "../../ui.jsx";

const toB64 = (buf) => { let s = ""; const b = new Uint8Array(buf); for (let i = 0; i < b.length; i += 0x8000) s += String.fromCharCode(...b.subarray(i, i + 0x8000)); return btoa(s); };

/* Payments → Card statement: the card company's record of what was really paid, matched to the expense lines (§13). */
export function CardStatement({ canPay }) {
  const st = useApi("/api/finance/statements");
  const [busy, setBusy] = useState(false);
  const [last, setLast] = useState(null);
  const run = async (fn) => {
    setBusy(true);
    try { const r = await fn(); setLast(r); st.reload(); toast(t("{a} card payments imported, {b} matched to receipts", { a: r.added, b: r.matched })); }
    catch (e) { toast(e.message, "bad"); }
    setBusy(false);
  };
  const upload = (file) => file && run(async () => api("/api/finance/statements", { method: "POST", body: { filename: file.name, data: toB64(await file.arrayBuffer()) } }));
  const sample = () => run(() => api("/api/finance/statements/sample", { method: "POST" }));
  const ignore = async (tx) => {
    const note = prompt(t("Why does this card payment need no receipt? (e.g. repaid by the employee, bank fee)"));
    if (note === null) return;
    try { await api(`/api/finance/card-transactions/${tx.id}`, { method: "PATCH", body: { status: "ignored", note } }); st.reload(); } catch (e) { toast(e.message, "bad"); }
  };
  if (!st.data) return <Spinner />;
  const d = st.data;
  return (
    <>
      <Card title={<><LuFileUp /> {t("Import a card statement")}</>}
        sub={t("The card company's statement (CSV or Excel, Korean or English columns: date, card number, merchant, amount, approval number). Each payment is matched to an expense line: amounts that differ and card payments claimed as personal are flagged before Finance pays.")}
        action={canPay && <span className="row gap">
          {d.sample && <Btn size="sm" kind="ghost" loading={busy} onClick={sample}>{t("Try a sample statement")}</Btn>}
          <label className={`btn sm ${busy ? "disabled" : ""}`}><LuFileUp /> {t("Choose a file")}<input type="file" hidden accept=".csv,.xlsx,text/csv" onChange={(e) => { upload(e.target.files[0]); e.target.value = ""; }} /></label></span>}>
        {!d.cards && <p className="warn-c small">{t("No corporate cards are registered yet: add them in Accounting setup → Corporate cards, with the last four digits.")}</p>}
        {last && <p className="small">{t("{rows} lines read ({period}): {a} new, {dup} already imported, {m} matched, {f} flagged, {o} without a receipt.", { rows: last.rows, period: last.period.join(" – "), a: last.added, dup: last.duplicates, m: last.matched, f: last.flagged, o: last.without_receipt })}
          {last.unknown_cards.length > 0 && <span className="warn-c"> {t("Cards not registered: {list}.", { list: last.unknown_cards.map((x) => "…" + x).join(", ") })}</span>}</p>}
        {d.imports.length > 0 && <p className="muted small">{t("Last import: {name}, {when}", { name: d.imports[0].filename, when: fdate(d.imports[0].created_at, true) })}</p>}
      </Card>
      <Card pad={false} title={<><LuTriangleAlert /> {t("Lines to check before paying")}</>} sub={t("The claim does not match the card statement, or a card payment is claimed as paid personally (it would be paid twice).")}>
        {!d.flagged.length ? <div className="card-b"><Empty icon={LuCheck} title={t("Nothing flagged")} /></div> : (
          <table className="tbl compact"><thead><tr><th>{t("Report")}</th><th>{t("Employee")}</th><th>{t("Line")}</th><th>{t("Problem")}</th></tr></thead>
            <tbody>{d.flagged.map((x) => (
              <tr key={x.id}><td>{x.report ? <a href={`#/reports/${x.report_id}`} onClick={(e) => { e.preventDefault(); go(`/reports/${x.report_id}`); }}><b>{x.report}</b></a> : t("inbox")}</td>
                <td>{x.employee}</td><td>{x.merchant}<div className="muted small">{fdate(x.date)} · {num(x.amount)} {x.currency} · {t(x.payment === "corporate" ? "corporate card" : "paid personally")}</div></td>
                <td className="bad-c small">{x.flags.map((f) => <div key={f.id}>{t(f.text)}</div>)}</td></tr>))}</tbody></table>)}
      </Card>
      <Card pad={false} title={<><LuCreditCard /> {t("Card payments without a receipt")}</>} sub={t("The card holder was told to add the receipts (§13). Mark a payment that needs none, with the reason.")}>
        {!d.open.length ? <div className="card-b"><Empty icon={LuCheck} title={t("Every card payment has its receipt")} /></div> : (
          <table className="tbl compact"><thead><tr><th>{t("Date")}</th><th>{t("Card")}</th><th>{t("Merchant")}</th><th className="r">{t("Amount")}</th><th /></tr></thead>
            <tbody>{d.open.map((x) => (
              <tr key={x.id}><td>{fdate(x.tx_date)}</td><td>…{x.last4}<div className="muted small">{x.holder || t(x.department || "")}</div></td>
                <td>{x.merchant}</td><td className="r">{num(x.amount)} {x.currency}{x.currency !== "KRW" && <div className="muted small">{krw(x.amount_krw)}</div>}</td>
                <td className="r">{canPay && <Btn size="sm" kind="ghost" onClick={() => ignore(x)}>{t("No receipt needed")}</Btn>}</td></tr>))}</tbody></table>)}
      </Card>
    </>
  );
}

/* The journal for the ERP: one balanced entry per report (Settings → Accounting holds the mapping). */
export function JournalExport({ status = "all" }) {
  const [fmt, setFmt] = useState("kr");
  const get = () => downloadFile(`/api/finance/journal?format=${fmt}&status=${status}`, `infraflow-journal-${fmt}.csv`).catch((e) => toast(e.message, "bad"));
  return (
    <span className="row gap">
      <select value={fmt} onChange={(e) => setFmt(e.target.value)} aria-label={t("Journal format")}>
        <option value="kr">{t("Journal — Korean columns (Douzone / WEHAGO)")}</option>
        <option value="sap_b1">{t("Journal — SAP Business One")}</option>
        <option value="generic">{t("Journal — generic")}</option>
      </select>
      <Btn size="sm" icon={LuDownload} onClick={get}>{t("Journal file")}</Btn>
    </span>);
}

/* Settings → Corporate cards: last four digits and holder (or department) — what the statement is matched against. */
export function CorporateCardsCard({ edit, people, depts }) {
  const c = useApi("/api/finance/cards");
  const [add, setAdd] = useState(null);
  const save = async () => {
    try { await api("/api/finance/cards", { method: "POST", body: add }); setAdd(null); c.reload(); toast(t("Card registered")); } catch (e) { toast(e.message, "bad"); }
  };
  const toggle = async (x) => { try { await api(`/api/finance/cards/${x.id}`, { method: "PATCH", body: { active: !x.active } }); c.reload(); } catch (e) { toast(e.message, "bad"); } };
  return (
    <Card title={<><LuCreditCard /> {t("Corporate cards")}</>} pad={false} sub={t("Registered with the last four digits: the card statement is matched to the holder's (or the department's) expense lines.")}
      action={edit && <Btn size="sm" icon={LuPlus} onClick={() => setAdd({ last4: "", holder_id: "", department_id: "", label: "" })}>{t("Register a card")}</Btn>}>
      {!c.data ? <div className="card-b"><Spinner /></div> : !c.data.length ? <p className="card-b muted small">{t("No cards registered.")}</p> : (
        <div className="tbl-scroll people-scroll"><table className="tbl compact"><thead><tr><th>{t("Card")}</th><th>{t("Holder")}</th><th /></tr></thead>
          <tbody>{c.data.map((x) => (
            <tr key={x.id} className={x.active ? "" : "inactive"}><td><b>…{x.last4}</b><div className="muted small">{x.label}</div></td>
              <td>{x.holder || <>{t(x.department || "")} <Pill>{t("department card")}</Pill></>}</td>
              <td className="r">{edit && <Btn size="sm" kind="ghost" onClick={() => toggle(x)}>{t(x.active ? "Close" : "Reopen")}</Btn>}</td></tr>))}</tbody></table></div>)}
      {add && (
        <Modal title={t("Register a card")} onClose={() => setAdd(null)} footer={<><Btn onClick={() => setAdd(null)}>{t("Cancel")}</Btn><Btn kind="primary" onClick={save}>{t("Add")}</Btn></>}>
          <div className="fields">
            <Field label={t("Last four digits")}><input inputMode="numeric" maxLength={4} value={add.last4} onChange={(e) => setAdd({ ...add, last4: e.target.value })} /></Field>
            <Field label={t("Name on the card")} hint={t("optional, e.g. Shinhan Corporate")}><input value={add.label} onChange={(e) => setAdd({ ...add, label: e.target.value })} /></Field>
            <Field label={t("Holder")}><select value={add.holder_id} onChange={(e) => setAdd({ ...add, holder_id: e.target.value, department_id: "" })}>
              <option value="">{t("— a department card —")}</option>{(people || []).filter((u) => u.active).map((u) => <option key={u.id} value={u.id}>{u.name} · {t(u.department)}</option>)}</select></Field>
            {!add.holder_id && <Field label={t("Department")}><select value={add.department_id} onChange={(e) => setAdd({ ...add, department_id: e.target.value })}>
              <option value="">—</option>{(depts || []).map((d) => <option key={d.id} value={d.id}>{t(d.name)}</option>)}</select></Field>}
          </div>
        </Modal>)}
    </Card>
  );
}

/* Settings → Accounting: category × department type → account; which VAT is deductible; the credit accounts. */
export function AccountingCard({ edit }) {
  const a = useApi("/api/finance/accounting");
  const [draft, setDraft] = useState(null);
  const [kind, setKind] = useState("sga");
  if (!a.data) return <Card title={<><LuBookOpenCheck /> {t("Accounting")}</>}><Spinner /></Card>;
  const d = draft || a.data;
  const row = (r, k, v) => setDraft({ ...d, rows: d.rows.map((x) => (x === r ? { ...x, [k]: v } : x)) });
  const save = async () => { try { const x = await api("/api/finance/accounting", { method: "PUT", body: { rows: d.rows, special: d.special, departments: d.departments } }); setDraft(null); a.reload(); toast(t("Accounting mapping saved")); return x; } catch (e) { toast(e.message, "bad"); } };
  return (
    <Card title={<><LuBookOpenCheck /> {t("Accounting")}</>} pad={false}
      sub={t("Which account each expense category is booked to, per department type, and which receipts' VAT is deductible. The defaults follow the common Korean chart of accounts (812 travel, 813 business promotion, 830 supplies; 5xx for manufacturing cost) — check them with your accountant before the first export.")}
      action={edit && draft && <Btn size="sm" kind="primary" onClick={save}>{t("Save")}</Btn>}>
      <div className="card-b row gap">{Object.entries(d.kinds).map(([k, l]) => <button key={k} className={`chip ${kind === k ? "on" : ""}`} onClick={() => setKind(k)}>{t(l)}</button>)}</div>
      <table className="tbl compact"><thead><tr><th>{t("Category")}</th><th>{t("Account code")}</th><th>{t("Account name")}</th><th>{t("VAT deductible")}</th></tr></thead>
        <tbody>{d.rows.filter((r) => r.kind === kind).map((r) => (
          <tr key={r.category}><td>{t(r.category)}</td>
            <td>{edit ? <input className="acct" value={r.code} onChange={(e) => row(r, "code", e.target.value)} /> : r.code}</td>
            <td>{edit ? <input value={r.name} onChange={(e) => row(r, "name", e.target.value)} /> : r.name}</td>
            <td><input type="checkbox" disabled={!edit} checked={!!r.vat} onChange={(e) => row(r, "vat", e.target.checked)} aria-label={t("VAT deductible")} /></td></tr>))}</tbody></table>
      <div className="card-b"><p className="small"><b>{t("Department types")}</b></p>
        <div className="row gap wrap">{d.departments.map((x) => (
          <label key={x.id} className="small">{t(x.name)}{" "}
            <select disabled={!edit} value={x.kind || "sga"} onChange={(e) => setDraft({ ...d, departments: d.departments.map((y) => (y === x ? { ...y, kind: e.target.value } : y)) })}>
              {Object.entries(d.kinds).map(([k, l]) => <option key={k} value={k}>{t(l)}</option>)}</select></label>))}</div>
        <p className="muted small">{t("Credit side: {list}.", { list: Object.values(d.special).map((s) => `${s.code} ${s.name}`).join(" · ") })}</p></div>
    </Card>
  );
}
