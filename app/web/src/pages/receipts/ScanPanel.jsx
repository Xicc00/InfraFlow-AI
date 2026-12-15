import { getLang, t } from "../../i18n.js";
import { useEffect, useRef, useState } from "react";
import { LuSparkles, LuSave, LuX, LuFileText, LuPaperclip, LuMap } from "react-icons/lu";
import { api, fileToDataURL, go, isPdf, krw, num, pdfToDataURL, toast } from "../../lib.jsx";
import { Btn, Card, Checks, CsatButtons, Field, Pill, Verdict } from "../../ui.jsx";
import { ExpenseFields, fixInput, useCarRate } from "./ExpenseFields.jsx";

/* A line typed by hand has no receipt to show: the proof can be attached here (a map screenshot for a car trip, §7.7). */
function AttachProof({ category, onAttached }) {
  const ref = useRef(null);
  const [busy, setBusy] = useState(false);
  const pick = async (file) => {
    if (!file) return;
    setBusy(true);
    try {
      const body = file.type === "application/pdf" || /\.pdf$/i.test(file.name) ? { pdf: await pdfToDataURL(file) } : { image: await fileToDataURL(file) };
      onAttached(await api("/api/receipts/attach", { method: "POST", body }));
    } catch (e) { toast(e.message, "bad"); }
    setBusy(false);
  };
  return (
    <div className="attach-proof">
      <LuMap />
      <b>{t(category === "Personal Car" ? "No receipt for a car trip" : "No receipt attached")}</b>
      <span className="muted small">{t(category === "Personal Car" ? "A map screenshot of the route is enough as proof (§7.7)." : "Attach the receipt or proof as a photo or PDF.")}</span>
      <Btn size="sm" icon={LuPaperclip} loading={busy} onClick={() => ref.current.click()}>{t(category === "Personal Car" ? "Attach a map screenshot" : "Attach a file")}</Btn>
      <input ref={ref} type="file" accept="image/*,application/pdf,.pdf" hidden onChange={(e) => { pick(e.target.files[0]); e.target.value = ""; }} />
    </div>);
}

export function ScanPanel({ scan, reports, onClose, onSaved, onNext }) {
  const [f, setF] = useState(scan.fields);
  const [extra, setExtra] = useState(scan.extra || {});
  const [checks, setChecks] = useState(scan.checks);
  const [amountKrw, setAmountKrw] = useState(scan.amount_krw ?? null);   // §9.2: the server converts at the rate of the receipt date
  const [payment, setPayment] = useState("personal");
  const [file, setFile] = useState({ receipt: scan.receipt, receipt_hash: scan.receipt_hash, receipt_url: scan.receipt_url });
  const carRate = useCarRate();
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
      api("/api/receipts/check", { method: "POST", body: { fields: f, extra, payment, receipt: file.receipt, receipt_hash: file.receipt_hash, report_id: dest || null } })
        .then((r) => { setChecks(r.checks); setAmountKrw(r.amount_krw ?? null); }).catch(() => {});
    }, 350);
  }, [f, extra, dest, payment, file.receipt, getLang()]); // eslint-disable-line react-hooks/exhaustive-deps
  const setField = (k, v) => setF((x) => ({ ...x, [k]: typeof v === "function" ? v(x[k]) : v }));
  const errs = checks.filter((c) => c.sev === "error").length, warns = checks.filter((c) => c.sev === "warn").length;
  const v = errs ? "error" : warns ? "warn" : "ok";
  const krwv = amountKrw;
  const save = async () => {
    setSaving(true);
    try {
      const e = await api("/api/expenses", { method: "POST", body: { fields: f, extra, payment, receipt: file.receipt, receipt_hash: file.receipt_hash, source: scan.source, report_id: dest || null } });
      setSaved(e); onSaved();
      toast(t(dest ? "Added to the report" : "Saved to your receipt inbox"));
    } catch (e) { toast(e.message, "bad"); }
    setSaving(false);
  };
  return (
    <Card className="scan" title={<><LuSparkles /> {t("Receipt check")}</>} action={<button className="icon-btn" onClick={onClose} aria-label={t("Close")}><LuX /></button>}>
      {scan.manual ? null : <div className="steps"><span className="done">{t("1 Upload")}</span><span className="done">{t("2 AI reads it")}</span><span className={saved ? "done" : "on"}>{t("3 Rules check")}</span></div>}
      <div className="scan-grid">
        <div className="scan-img">{!file.receipt ? <AttachProof category={f.category} onAttached={setFile} />
          : isPdf(file.receipt) ? <object className="pdf-view pdf-obj" data={file.receipt_url} type="application/pdf" aria-label={t("PDF receipt")}><a href={file.receipt_url} target="_blank" rel="noreferrer"><LuFileText />{t("Open the PDF")}</a></object>
          : <img src={file.receipt_url} alt={t("Receipt")} />}</div>
        <div>
          {scan.manual ? <p className="small muted">{t("Typed by hand — the rules check it as you type.")}</p>
            : <p className="small muted">{t("Source:")} <Pill kind="ai">{t(scan.source)}</Pill> {t("— check and correct anything the AI misread.")}</p>}
          {scan.warning && <p className="small warn-c">{t(scan.warning)}</p>}
          <ExpenseFields f={f} setField={setField} extra={extra} setExtra={setExtra} payment={payment} setPayment={setPayment} />
        </div>
        <div>
          <Verdict verdict={v} errors={errs} warnings={warns} />
          <Checks items={checks} renderInput={fixInput(extra, setExtra, setField, setPayment, carRate)} />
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
                {onNext && <Btn size="sm" kind="primary" onClick={onNext}>{t("Next receipt")}</Btn>}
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
