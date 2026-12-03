import { t } from "../i18n.js";
import { useEffect, useRef, useState } from "react";
import { LuCamera, LuUpload, LuHotel, LuCar, LuTrainFront, LuPlane, LuUtensils, LuWine, LuReceipt, LuTrash2, LuSparkles, LuSave, LuX, LuInbox } from "react-icons/lu";
import { api, fdate, fileToDataURL, go, krw, num, toast, useApi } from "../lib.jsx";
import { Btn, Card, Checks, CsatButtons, Empty, Field, PageHead, Pill, Spinner, Typing, Verdict } from "../ui.jsx";

export const CAT_ICON = { Hotel: LuHotel, Taxi: LuCar, "Public Transport": LuTrainFront, Airfare: LuPlane, Meal: LuUtensils, "Client Entertainment": LuWine, Other: LuReceipt };
const CATS = Object.keys(CAT_ICON);
const RATES = { KRW: 1, USD: 1400, JPY: 9.5 };
const TAXI = ["Carrying equipment or samples", "No public transport available"];

/* shared fix-it controls under a rule check */
export function fixInput(extra, setExtra, setField) {
  return (c) => {
    if (c.input === "taxi") return (
      <select value={extra.taxiReason || ""} onChange={(e) => setExtra({ ...extra, taxiReason: e.target.value })}>
        <option value="">{t("Choose a reason (§7.2)…")}</option>{TAXI.map((r) => <option key={r} value={r}>{t(r)}</option>)}
      </select>);
    if (c.input === "ent") return (
      <div className="fix-grid">
        <input placeholder={t("Business purpose, e.g. 2027 campaign contract")} value={extra.purpose || ""} onChange={(e) => setExtra({ ...extra, purpose: e.target.value })} />
        <input placeholder={t("Attendees: Tanaka (ABC Corp), Sato (ABC Corp), Kim Minji")} value={extra.attendees || ""} onChange={(e) => setExtra({ ...extra, attendees: e.target.value })} />
      </div>);
    if (c.input === "cabin") return (
      <select value={extra.cabin || "Economy"} onChange={(e) => setExtra({ ...extra, cabin: e.target.value })}><option value="Economy">{t("Economy")}</option><option value="Business">{t("Business")}</option></select>);
    if (c.input === "missing") return (
      <label className="check-inline"><input type="checkbox" checked={!!extra.missingDeclaration} onChange={(e) => setExtra({ ...extra, missingDeclaration: e.target.checked })} /> {t("I attach a Missing Receipt Declaration signed by my manager (§9.3)")}</label>);
    if (c.input === "category" && setField) return <Btn size="sm" onClick={() => setField("category", "Client Entertainment")}>{t("Change to Client Entertainment")}</Btn>;
    return null;
  };
}

const USED = ["Taxi", "Public Transport", "Airfare", "Hotel"];
export function ExpenseFields({ f, setField, extra, setExtra }) {
  const inp = (k, l, type = "text", props = {}) => (
    <Field label={l}><input type={type} value={f[k] ?? ""} onChange={(e) => setField(k, type === "number" ? Number(e.target.value) : e.target.value)} {...props} /></Field>);
  return (
    <div className="fields">
      {inp("merchant", "Merchant")}{inp("city", "City")}
      {inp("date", "Receipt date", "date")}{inp("time", "Receipt time", "time")}
      {setExtra && USED.includes(f.category) && <>
        <Field label={f.category === "Hotel" ? "Check-out date" : "Used on (travel date)"} hint={t("for the policy checks")}><input type="date" value={extra.usedDate || ""} onChange={(e) => setExtra({ ...extra, usedDate: e.target.value })} /></Field>
        <Field label={f.category === "Taxi" ? "Boarding time" : "Departure time"} hint={t("blank = same as receipt")}><input type="time" value={extra.usedTime || ""} onChange={(e) => setExtra({ ...extra, usedTime: e.target.value })} /></Field>
      </>}
      {inp("total", "Total", "number", { min: 0, step: "any" })}
      <Field label={t("Currency")}><select value={f.currency} onChange={(e) => setField("currency", e.target.value)}>
        {[...new Set(["KRW", "USD", "JPY", f.currency])].map((c) => <option key={c} value={c}>{c}</option>)}</select></Field>
      <Field label={t("Category")}><select value={f.category} onChange={(e) => setField("category", e.target.value)}>{CATS.map((c) => <option key={c} value={c}>{t(c)}</option>)}</select></Field>
      {f.category === "Hotel" && inp("nights", "Nights", "number", { min: 1 })}
      {["Meal", "Client Entertainment"].includes(f.category) && inp("persons", "People", "number", { min: 1 })}
    </div>
  );
}

function ScanPanel({ scan, reports, onClose, onSaved }) {
  const [f, setF] = useState(scan.fields);
  const [extra, setExtra] = useState(scan.extra || {});
  const [checks, setChecks] = useState(scan.checks);
  const [dest, setDest] = useState(() => {
    const d = (scan.extra && scan.extra.usedDate) || scan.fields.date;
    const m = reports.find((r) => r.start_date && d >= r.start_date && d <= r.end_date);
    return m ? String(m.id) : "";
  });
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(null);
  const timer = useRef(null);
  useEffect(() => {
    clearTimeout(timer.current);
    timer.current = setTimeout(() => {
      api("/api/receipts/check", { method: "POST", body: { fields: f, extra, receipt: scan.receipt, receipt_hash: scan.receipt_hash, report_id: dest || null } })
        .then((r) => setChecks(r.checks)).catch(() => {});
    }, 350);
  }, [f, extra, dest]); // eslint-disable-line react-hooks/exhaustive-deps
  const setField = (k, v) => setF((x) => ({ ...x, [k]: v }));
  const errs = checks.filter((c) => c.sev === "error").length, warns = checks.filter((c) => c.sev === "warn").length;
  const v = errs ? "error" : warns ? "warn" : "ok";
  const krwv = RATES[f.currency] ? f.total * RATES[f.currency] : null;
  const save = async () => {
    setSaving(true);
    try {
      const e = await api("/api/expenses", { method: "POST", body: { fields: f, extra, receipt: scan.receipt, receipt_hash: scan.receipt_hash, source: scan.source, report_id: dest || null } });
      setSaved(e); onSaved();
      toast(t(dest ? "Added to the report" : "Saved to your receipt inbox"));
    } catch (e) { toast(e.message, "bad"); }
    setSaving(false);
  };
  return (
    <Card className="scan" title={<><LuSparkles /> {t("Receipt check")}</>} action={<button className="icon-btn" onClick={onClose} aria-label={t("Close")}><LuX /></button>}>
      <div className="steps"><span className="done">{t("1 Upload")}</span><span className="done">{t("2 AI reads it")}</span><span className={saved ? "done" : "on"}>{t("3 Rules check")}</span></div>
      <div className="scan-grid">
        <div className="scan-img"><img src={scan.receipt_url} alt="Receipt" /></div>
        <div>
          <p className="small muted">{t("Source:")} <Pill kind="ai">{t(scan.source)}</Pill> {t("— check and correct anything the AI misread.")}</p>
          {scan.warning && <p className="small warn-c">{scan.warning}</p>}
          <ExpenseFields f={f} setField={setField} extra={extra} setExtra={setExtra} />
        </div>
        <div>
          <Verdict verdict={v} errors={errs} warnings={warns} />
          <Checks items={checks} renderInput={fixInput(extra, setExtra, setField)} />
          <div className="save-row">
            <div className="small"><b>{krwv === null ? "—" : krw(krwv)}</b>{f.currency !== "KRW" && <span className="muted"> ({num(f.total, f.currency === "USD" ? 2 : 0)} {f.currency})</span>}</div>
            <Field label={t("Add to")}>
              <select value={dest} onChange={(e) => setDest(e.target.value)} disabled={!!saved}>
                <option value="">{t("Receipt inbox (decide later)")}</option>
                {reports.map((r) => <option key={r.id} value={r.id}>{r.code} · {r.title || r.destination}</option>)}
              </select>
            </Field>
            {saved ? (
              <div className="saved">
                <Pill kind="ok">{t("Saved")}</Pill>
                {dest && <Btn size="sm" onClick={() => go(`/reports/${dest}`)}>{t("Open report")}</Btn>}
                <CsatButtons label={t("Was this check helpful?")} onRate={(c) => api(`/api/expenses/${saved.id}/csat`, { method: "POST", body: { csat: c } }).then(() => toast(t("Thanks for the rating")))} />
              </div>
            ) : <Btn kind="primary" icon={LuSave} loading={saving} disabled={errs > 0 && !!dest} onClick={save}>{t(dest ? "Add to report" : "Save to inbox")}</Btn>}
            {errs > 0 && dest && !saved && <span className="hint">{t("Fix the errors first, or save to the inbox and finish later.")}</span>}
          </div>
        </div>
      </div>
    </Card>
  );
}

export default function Receipts() {
  const samples = useApi("/api/samples");
  const inbox = useApi("/api/expenses");
  const reps = useApi("/api/reports");
  const [scan, setScan] = useState(null);
  const [reading, setReading] = useState(null);
  const [over, setOver] = useState(false);
  const fileRef = useRef(null), camRef = useRef(null);
  const editable = (reps.data || []).filter((r) => ["draft", "returned"].includes(r.status));

  const start = async (body, preview) => {
    setScan(null); setReading(preview);
    try { setScan(await api("/api/receipts/scan", { method: "POST", body })); }
    catch (e) { toast(e.message, "bad"); }
    setReading(null);
  };
  const onFile = async (file) => {
    if (!file) return;
    try { const d = await fileToDataURL(file); start({ image: d }, d); } catch (e) { toast(e.message, "bad"); }
  };
  const move = async (e, rid) => {
    try { await api(`/api/expenses/${e.id}`, { method: "PATCH", body: { report_id: Number(rid) } }); toast(t("Moved to the report")); inbox.reload(); }
    catch (x) { toast(x.message, "bad"); }
  };
  const del = async (e) => { if (!confirm(t("Delete this receipt?"))) return; await api(`/api/expenses/${e.id}`, { method: "DELETE" }); inbox.reload(); };

  return (
    <>
      <PageHead title={t("Receipts")} sub={t("Snap or upload a receipt — the AI reads it, the policy rules check it before Finance sees it")} />
      {!scan && !reading && (
        <div className="grid2 upload-row">
          <div className={`drop ${over ? "over" : ""}`} onClick={() => fileRef.current.click()} role="button" tabIndex={0}
            onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && fileRef.current.click()}
            onDragOver={(e) => { e.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)}
            onDrop={(e) => { e.preventDefault(); setOver(false); onFile(e.dataTransfer.files[0]); }}>
            <LuUpload /><b>{t("Drop a receipt photo here")}</b><span className="muted small">{t("or click to choose · JPG / PNG · resized in your browser before upload")}</span>
            <div className="row gap center" onClick={(e) => e.stopPropagation()}>
              <Btn icon={LuCamera} onClick={() => camRef.current.click()}>{t("Take a photo")}</Btn>
            </div>
            <input ref={fileRef} type="file" accept="image/*" hidden onChange={(e) => { onFile(e.target.files[0]); e.target.value = ""; }} />
            <input ref={camRef} type="file" accept="image/*" capture="environment" hidden onChange={(e) => { onFile(e.target.files[0]); e.target.value = ""; }} />
          </div>
          <Card title={t("Try a sample receipt")} sub={t("Fictional receipts for the demo")}>
            <div className="samples">
              {(samples.data || []).map((s) => (
                <button key={s.key} onClick={() => start({ sample: s.key }, s.url)}><img src={s.url} alt="" />{t(s.label)}</button>
              ))}
            </div>
          </Card>
        </div>
      )}
      {reading && (
        <Card className="scan">
          <div className="steps"><span className="done">{t("1 Upload")}</span><span className="on">{t("2 AI reads it")}</span><span>{t("3 Rules check")}</span></div>
          <div className="scan-grid reading"><div className="scan-img"><img src={reading} alt={t("Receipt being read")} /><div className="scanline" /></div><div><Typing /> <span className="muted">{t("Reading merchant, date, total, currency…")}</span></div></div>
        </Card>
      )}
      {scan && <ScanPanel scan={scan} reports={editable} onClose={() => setScan(null)} onSaved={() => { inbox.reload(); reps.reload(); }} />}

      <Card title={<><LuInbox /> {t("Receipt inbox")}</>} sub={t("Checked receipts not yet in a report")} pad={false}>
        {inbox.loading ? <div className="card-b"><Spinner /></div> : (inbox.data || []).length === 0 ? (
          <div className="card-b"><Empty icon={LuReceipt} title={t("Inbox is empty")}>{t("Scanned receipts you don't add to a report wait here.")}</Empty></div>
        ) : (
          <table className="tbl">
            <thead><tr><th>{t("Receipt")}</th><th>{t("Date")}</th><th className="r">{t("Amount")}</th><th>{t("Check")}</th><th>{t("Move to report")}</th><th /></tr></thead>
            <tbody>
              {inbox.data.map((e) => {
                const I = CAT_ICON[e.category] || LuReceipt;
                const errs = e.checks.filter((c) => c.sev === "error").length, warns = e.checks.filter((c) => c.sev === "warn").length;
                return (
                  <tr key={e.id}>
                    <td><span className="cat"><I /></span> <b>{e.merchant || e.category}</b><div className="muted small">{t(e.category)} · {e.city}</div></td>
                    <td>{fdate(e.date)}</td>
                    <td className="r">{krw(e.amount_krw)}{e.currency !== "KRW" && <div className="muted small">{num(e.amount, 2)} {e.currency}</div>}</td>
                    <td><Verdict compact verdict={e.verdict} errors={errs} warnings={warns} /></td>
                    <td>{editable.length ? <select defaultValue="" onChange={(x) => x.target.value && move(e, x.target.value)}><option value="">{t("Choose…")}</option>{editable.map((r) => <option key={r.id} value={r.id}>{r.code} · {r.title}</option>)}</select> : <a href="#/reports" className="small">{t("Create a report")}</a>}</td>
                    <td><button className="icon-btn" onClick={() => del(e)} aria-label={t("Delete")}><LuTrash2 /></button></td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
      </Card>
    </>
  );
}
