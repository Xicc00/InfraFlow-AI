import { t } from "../../i18n.js";
import { useEffect, useRef, useState } from "react";
import { LuSparkles, LuSave, LuX } from "react-icons/lu";
import { api, go, krw, num, toast } from "../../lib.jsx";
import { Btn, Card, Checks, CsatButtons, Field, Pill, Verdict } from "../../ui.jsx";
import { ExpenseFields, fixInput, useRates } from "./ExpenseFields.jsx";

export function ScanPanel({ scan, reports, onClose, onSaved }) {
  const [f, setF] = useState(scan.fields);
  const [extra, setExtra] = useState(scan.extra || {});
  const [checks, setChecks] = useState(scan.checks);
  const [payment, setPayment] = useState("personal");
  const { rates } = useRates();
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
      api("/api/receipts/check", { method: "POST", body: { fields: f, extra, payment, receipt: scan.receipt, receipt_hash: scan.receipt_hash, report_id: dest || null } })
        .then((r) => setChecks(r.checks)).catch(() => {});
    }, 350);
  }, [f, extra, dest, payment]); // eslint-disable-line react-hooks/exhaustive-deps
  const setField = (k, v) => setF((x) => ({ ...x, [k]: v }));
  const errs = checks.filter((c) => c.sev === "error").length, warns = checks.filter((c) => c.sev === "warn").length;
  const v = errs ? "error" : warns ? "warn" : "ok";
  const krwv = rates[f.currency] ? f.total * rates[f.currency] : null;
  const save = async () => {
    setSaving(true);
    try {
      const e = await api("/api/expenses", { method: "POST", body: { fields: f, extra, payment, receipt: scan.receipt, receipt_hash: scan.receipt_hash, source: scan.source, report_id: dest || null } });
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
          <ExpenseFields f={f} setField={setField} extra={extra} setExtra={setExtra} payment={payment} setPayment={setPayment} />
        </div>
        <div>
          <Verdict verdict={v} errors={errs} warnings={warns} />
          <Checks items={checks} renderInput={fixInput(extra, setExtra, setField, setPayment)} />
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
