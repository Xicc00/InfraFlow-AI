/* A receipt being read keeps going when the person opens another page: the request and its result live here, not in
   the Receipts page. Coming back shows the result; if they are elsewhere when it finishes, a toast says so. */
import { useEffect, useState } from "react";
import { t } from "../../i18n.js";
import { api, toast } from "../../lib.jsx";

let state = { reading: null, scan: null };
const subs = new Set();
const set = (patch) => { state = { ...state, ...patch }; subs.forEach((f) => f(state)); };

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

export const clearScan = () => set({ scan: null });
/* saved: the result is no longer shown when the person comes back to Receipts */
export const markSaved = () => { if (state.scan) state = { ...state, scan: { ...state.scan, saved: true } }; };

export function useScan() {
  const [s, setS] = useState(state);
  useEffect(() => { subs.add(setS); setS(state); return () => { subs.delete(setS); }; }, []);
  return s;
}
