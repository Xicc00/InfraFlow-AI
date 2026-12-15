/* A receipt being read keeps going when the person opens another page: the request and its result live here, not in
   the Receipts page. Coming back shows the result; if they are elsewhere when it finishes, a toast says so.
   Several receipts at once (a batch) are read one after the other; each waits in the list until the person checks it,
   and the ones without problems can go to the inbox in one click. */
import { useEffect, useState } from "react";
import { t } from "../../i18n.js";
import { api, fileToDataURL, pdfToDataURL, toast } from "../../lib.jsx";

export const BATCH_MAX = 20;
let state = { reading: null, scan: null, batch: [] };
let running = false;
const subs = new Set();
const set = (patch) => { state = { ...state, ...patch }; subs.forEach((f) => f(state)); };
const patchItem = (key, patch) => set({ batch: state.batch.map((x) => (x.key === key ? { ...x, ...patch } : x)) });
const isPdfFile = (f) => f.type === "application/pdf" || /\.pdf$/i.test(f.name);

export async function startScan(body, preview) {
  set({ scan: null, reading: preview });
  try {
    const scan = await api("/api/receipts/scan", { method: "POST", body });
    set({ scan, reading: null });
    if (!subs.size) toast(t("Receipt read — open Receipts to check and save it"));
  } catch (e) {
    set({ reading: null });
    toast(e.message, "bad");
  }
}

/* a line without a receipt to read (personal car mileage, §7.7): the same panel, typed by hand */
export async function startManual(category) {
  try { set({ scan: await api("/api/receipts/manual", { method: "POST", body: { category } }), reading: null }); }
  catch (e) { toast(e.message, "bad"); }
}

export function startBatch(files) {
  const list = [...files];
  if (list.length > BATCH_MAX) toast(t("Up to {n} receipts at a time — the first {n} are read", { n: BATCH_MAX }), "warn");
  const stamp = Date.now();
  const items = list.slice(0, BATCH_MAX).map((file, i) => ({ key: `${stamp}-${i}`, name: file.name, file, status: "waiting" }));
  set({ batch: [...state.batch.filter((x) => x.status !== "saved"), ...items], scan: null });
  if (!running) runBatch();
}

async function runBatch() {
  running = true;
  let read = 0;
  for (;;) {
    const next = state.batch.find((x) => x.status === "waiting");
    if (!next) break;
    patchItem(next.key, { status: "reading" });
    try {
      const body = isPdfFile(next.file) ? { pdf: await pdfToDataURL(next.file) } : { image: await fileToDataURL(next.file) };
      const scan = await api("/api/receipts/scan", { method: "POST", body });
      patchItem(next.key, { status: "ready", scan, file: null });
      read += 1;
    } catch (e) {
      patchItem(next.key, { status: "failed", error: e.message, file: null });
    }
  }
  running = false;
  if (read && !subs.size) toast(t("{n} receipts read — open Receipts to check and save them", { n: read }));
}

/* unread: nothing could be read (an image while the AI is off, a scanned PDF) — it needs the fields typed in */
export const problems = (scan) => ({ errors: scan.checks.filter((c) => c.sev === "error").length, warnings: scan.checks.filter((c) => c.sev === "warn").length,
  unread: !(scan.fields && Number(scan.fields.total) > 0) });

/* open one receipt of the batch in the check panel */
export const openItem = (key) => { const it = state.batch.find((x) => x.key === key); if (it && it.scan) set({ scan: { ...it.scan, batchKey: key } }); };

/* the ones without errors or warnings go straight to the inbox, as read */
export async function saveClean() {
  const clean = state.batch.filter((x) => { if (x.status !== "ready") return false; const p = problems(x.scan); return !p.errors && !p.warnings && !p.unread; });
  let n = 0;
  for (const it of clean) {
    try {
      const s = it.scan;
      await api("/api/expenses", { method: "POST", body: { fields: s.fields, extra: s.extra, receipt: s.receipt, receipt_hash: s.receipt_hash, source: s.source } });
      patchItem(it.key, { status: "saved" }); n += 1;
    } catch (e) { patchItem(it.key, { status: "failed", error: e.message }); }
  }
  return n;
}

export const removeItem = (key) => set({ batch: state.batch.filter((x) => x.key !== key || x.status === "reading") });
export const clearDone = () => set({ batch: state.batch.filter((x) => !["saved", "failed"].includes(x.status)) });
export const clearScan = () => set({ scan: null });
/* saved: the result is no longer shown when the person comes back to Receipts; a batch receipt is marked done */
export const markSaved = () => {
  if (!state.scan) return;
  const key = state.scan.batchKey;
  state = { ...state, scan: { ...state.scan, saved: true } };
  if (key) patchItem(key, { status: "saved" }); else subs.forEach((f) => f(state));
};

export function useScan() {
  const [s, setS] = useState(state);
  useEffect(() => { subs.add(setS); setS(state); return () => { subs.delete(setS); }; }, []);
  return s;
}
