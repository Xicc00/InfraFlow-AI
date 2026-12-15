import { t, tj } from "../../i18n.js";
import { useEffect, useRef, useState } from "react";
import { LuCamera, LuUpload, LuReceipt, LuTrash2, LuInbox, LuFileText, LuCarFront, LuPencilLine, LuFiles, LuCheck, LuX } from "react-icons/lu";
import { api, fdate, fileToDataURL, krw, num, pdfToDataURL, toast, useApi, useApp } from "../../lib.jsx";
import { Btn, Card, Empty, PageHead, Pill, Spinner, Typing, Verdict } from "../../ui.jsx";
import { CAT_ICON } from "./ExpenseFields.jsx";
import { ScanPanel } from "./ScanPanel.jsx";
import { clearDone, clearScan, markSaved, openItem, problems, removeItem, saveClean, startBatch, startManual, startScan, useScan } from "./scanStore.js";

/* several receipts at once: read one after the other, each checked by the rules; open one to correct it, or send the
   ones without problems to the inbox together */
function BatchCard({ batch, open, onSaved }) {
  const [saving, setSaving] = useState(false);
  const ready = batch.filter((x) => x.status === "ready");
  const clean = ready.filter((x) => { const p = problems(x.scan); return !p.errors && !p.warnings && !p.unread; });
  const busy = batch.some((x) => ["waiting", "reading"].includes(x.status));
  const done = batch.filter((x) => ["saved", "failed"].includes(x.status)).length;
  const save = async () => { setSaving(true); const n = await saveClean(); setSaving(false); if (n) { toast(t("{n} receipts saved to your inbox", { n })); onSaved(); } };
  return (
    <Card className="batch" pad={false} title={<><LuFiles /> {t("Several receipts")} <span className="muted small">{t("{done} of {n} done", { done: batch.filter((x) => x.status === "saved").length, n: batch.length })}</span></>}
      sub={t(busy ? "Read one after the other — you can check the first ones while the rest are read." : "Open a receipt to check and correct it, or save the ones without problems together.")}
      action={<span className="row gap">
        {clean.length > 0 && <Btn size="sm" kind="primary" icon={LuCheck} loading={saving} onClick={save}>{t("Save {n} without problems to the inbox", { n: clean.length })}</Btn>}
        {done > 0 && <Btn size="sm" kind="ghost" onClick={clearDone}>{t("Clear finished")}</Btn>}</span>}>
      <table className="tbl compact">
        <tbody>{batch.map((x) => {
          const p = x.scan ? problems(x.scan) : null;
          const f = x.scan && x.scan.fields;
          return (
            <tr key={x.key} className={open === x.key ? "sel" : ""}>
              <td className="batch-name"><b>{f && f.merchant ? f.merchant : x.name}</b>{f && f.merchant && <div className="muted small">{x.name}</div>}</td>
              <td className="small">{f ? fdate(f.date) : ""}</td>
              <td className="r small">{f && Number(f.total) > 0 ? `${num(f.total, f.currency === "KRW" ? 0 : 2)} ${f.currency}` : ""}</td>
              <td>{x.status === "waiting" ? <span className="muted small">{t("waiting")}</span>
                : x.status === "reading" ? <span className="row gap"><Typing /> <span className="muted small">{t("reading…")}</span></span>
                : x.status === "failed" ? <span className="bad-c small">{x.error}</span>
                : x.status === "saved" ? <Pill kind="ok">{t("Saved")}</Pill>
                : p.unread ? <Pill kind="warn" title={t(x.scan.warning || x.scan.source)}>{t("Not read — type it in")}</Pill>
                : <Verdict compact verdict={p.errors ? "error" : p.warnings ? "warn" : "ok"} errors={p.errors} warnings={p.warnings} />}</td>
              <td className="r nowrap">
                {x.status === "ready" && <Btn size="sm" kind={open === x.key ? "primary" : "ghost"} onClick={() => openItem(x.key)}>{t("Check")}</Btn>}
                {["ready", "failed", "waiting"].includes(x.status) && <button className="icon-btn" onClick={() => removeItem(x.key)} aria-label={t("Remove from the list")} title={t("Remove from the list")}><LuX /></button>}
              </td>
            </tr>);
        })}</tbody>
      </table>
    </Card>
  );
}

export default function Receipts() {
  const samples = useApi("/api/samples");
  const inbox = useApi("/api/expenses");
  const reps = useApi("/api/reports");
  const { scan, reading, batch } = useScan();
  const { config } = useApp();
  useEffect(() => { if (scan && scan.saved) clearScan(); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const [over, setOver] = useState(false);
  const fileRef = useRef(null), camRef = useRef(null);
  const editable = (reps.data || []).filter((r) => ["draft", "returned"].includes(r.status));

  const start = (body, preview) => startScan(body, preview);
  const onFiles = (files) => {
    const list = [...(files || [])];
    if (list.length > 1) startBatch(list); else onFile(list[0]);
  };
  const onFile = async (file) => {
    if (!file) return;
    try {
      if (file.type === "application/pdf" || /\.pdf$/i.test(file.name)) { const d = await pdfToDataURL(file); start({ pdf: d }, "pdf"); }
      else { const d = await fileToDataURL(file); start({ image: d }, d); }
    } catch (e) { toast(e.message, "bad"); }
  };
  const move = async (e, rid) => {
    try { await api(`/api/expenses/${e.id}`, { method: "PATCH", body: { report_id: Number(rid) } }); toast(t("Moved to the report")); inbox.reload(); }
    catch (x) { toast(x.message, "bad"); }
  };
  const del = async (e) => { if (!confirm(t("Delete this receipt?"))) return; try { await api(`/api/expenses/${e.id}`, { method: "DELETE" }); inbox.reload(); } catch (x) { toast(x.message, "bad"); } };

  return (
    <>
      <PageHead title={t("Receipts")} sub={t("Snap or upload a receipt — the AI reads it, the policy rules check it before Finance sees it")} />
      {!scan && !reading && (
        <div className="grid2 upload-row">
          {/* the drop area is a plain region (click anywhere also opens the picker); keyboard and screen-reader users get two
              real buttons — no button inside a button */}
          <div className={`drop ${over ? "over" : ""}`} onClick={() => fileRef.current.click()}
            onDragOver={(e) => { e.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)}
            onDrop={(e) => { e.preventDefault(); setOver(false); onFiles(e.dataTransfer.files); }}>
            <LuUpload /><b>{t("Drop receipt photos or PDFs here")}</b><span className="muted small">{t("one or several at once · JPG / PNG (resized in your browser) · PDF e-receipts: hotel folios, e-tickets, invoices")}</span>
            <div className="row gap center" onClick={(e) => e.stopPropagation()}>
              <Btn icon={LuUpload} onClick={() => fileRef.current.click()}>{t("Choose files")}</Btn>
              <Btn icon={LuCamera} onClick={() => camRef.current.click()}>{t("Take a photo")}</Btn>
            </div>
            {config.mail_receipts && <span className="muted small mail-hint" onClick={(e) => e.stopPropagation()}>{tj("Or forward e-receipts and photos from your work e-mail to {addr}", { addr: <b>{config.mail_receipts}</b> })}</span>}
            <div className="row gap center no-receipt" onClick={(e) => e.stopPropagation()}>
              <span className="muted small">{t("No receipt?")}</span>
              <Btn size="sm" kind="ghost" icon={LuCarFront} onClick={() => startManual("Personal Car")}>{t("Personal car (mileage)")}</Btn>
              <Btn size="sm" kind="ghost" icon={LuPencilLine} onClick={() => startManual("Other")}>{t("Type it in")}</Btn>
            </div>
            <input ref={fileRef} type="file" multiple accept="image/*,application/pdf,.pdf" hidden onChange={(e) => { onFiles(e.target.files); e.target.value = ""; }} />
            <input ref={camRef} type="file" accept="image/*" capture="environment" hidden onChange={(e) => { onFile(e.target.files[0]); e.target.value = ""; }} />
          </div>
          <Card title={t("Try a sample receipt")} sub={t("Fictional receipts for the demo")}>
            <div className="samples">
              {(samples.data || []).map((s) => (
                <button key={s.key} onClick={() => start({ sample: s.key }, s.kind === "pdf" ? "pdf" : s.url)}>
                  {s.kind === "pdf" ? <span className="pdf-tile"><LuFileText /><b>PDF</b></span> : <img src={s.url} alt="" />}{t(s.label)}</button>
              ))}
            </div>
          </Card>
        </div>
      )}
      {reading && (
        <Card className="scan">
          <div className="steps"><span className="done">{t("1 Upload")}</span><span className="on">{t("2 AI reads it")}</span><span>{t("3 Rules check")}</span></div>
          <div className="scan-grid reading"><div className="scan-img">{reading === "pdf" ? <span className="pdf-tile big"><LuFileText /><b>PDF</b></span> : <img src={reading} alt={t("Receipt being read")} />}<div className="scanline" /></div><div><Typing /> <span className="muted">{t("Reading merchant, date, total, currency…")}</span></div></div>
        </Card>
      )}
      {scan && <ScanPanel key={scan.batchKey || scan.receipt || scan.receipt_hash || "manual"} scan={scan} reports={editable} onClose={clearScan} onSaved={() => { markSaved(); inbox.reload(); reps.reload(); }}
        onNext={scan.batchKey && batch.some((x) => x.status === "ready" && x.key !== scan.batchKey) ? () => openItem(batch.find((x) => x.status === "ready" && x.key !== scan.batchKey).key) : null} />}
      {batch.length > 0 && <BatchCard batch={batch} open={scan && scan.batchKey} onSaved={() => inbox.reload()} />}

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
