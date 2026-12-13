import { t } from "../../i18n.js";
import { LuHotel, LuCar, LuTrainFront, LuPlane, LuUtensils, LuWine, LuReceipt, LuCreditCard } from "react-icons/lu";
import { useApp } from "../../lib.jsx";
import { Btn, Field } from "../../ui.jsx";

export const CAT_ICON = { Hotel: LuHotel, Taxi: LuCar, "Public Transport": LuTrainFront, Airfare: LuPlane, Meal: LuUtensils, "Client Entertainment": LuWine, Other: LuReceipt };

const CATS = Object.keys(CAT_ICON);

/* KRW per unit today (from the server's rate table, §9.2); the exact rate is taken on the receipt date when saved. */
export function useRates() {
  const { config } = useApp();
  return { currencies: (config && config.currencies) || ["KRW"], rates: (config && config.rates) || { KRW: 1 } };
}

const TAXI = ["Carrying equipment or samples", "No public transport available"];

/* shared fix-it controls under a rule check */

export function fixInput(extra, setExtra, setField, setPayment) {
  return (c) => {
    if (c.input === "payment" && setPayment) return <Btn size="sm" icon={LuCreditCard} onClick={() => setPayment("corporate")}>{t("It was paid with the corporate card")}</Btn>;
    if (c.input === "cardReason") return (
      <input placeholder={t("Business reason, e.g. client dinner ran late after the contract signing")} value={extra.cardReason || ""} onChange={(e) => setExtra({ ...extra, cardReason: e.target.value })} />);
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
    if (c.input === "excluded" && setField && (extra.excluded || []).length) {
      const amt = extra.excluded.reduce((a, x) => a + Number(x.amount || 0), 0);
      return <Btn size="sm" onClick={() => { setField("total", (cur) => Math.max(0, Math.round((cur - amt) * 100) / 100)); setExtra({ ...extra, excludedApplied: true }); }}>
        {t("Take them out of the claim (−{amt})", { amt: amt.toLocaleString() })}</Btn>;
    }
    return null;
  };
}

const USED = ["Taxi", "Public Transport", "Airfare", "Hotel"];

export function ExpenseFields({ f, setField, extra, setExtra, payment, setPayment }) {
  const { currencies } = useRates();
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
        {[...new Set([...currencies, f.currency])].map((c) => <option key={c} value={c}>{c}</option>)}</select></Field>
      <Field label={t("Category")}><select value={f.category} onChange={(e) => setField("category", e.target.value)}>{CATS.map((c) => <option key={c} value={c}>{t(c)}</option>)}</select></Field>
      {setExtra && f.currency === "KRW" && (
        <Field label={t("Business number")} hint={t("사업자등록번호 on the receipt, for the VAT")}>
          <input inputMode="numeric" placeholder="123-45-67890" value={extra.bizNo || ""} onChange={(e) => setExtra({ ...extra, bizNo: e.target.value.replace(/[^\d-]/g, "").slice(0, 12) })} /></Field>)}
      {f.category === "Hotel" && inp("nights", "Nights", "number", { min: 1 })}
      {["Meal", "Client Entertainment"].includes(f.category) && inp("persons", "People", "number", { min: 1 })}
      {setPayment && (
        <Field label={t("Paid with")} hint={t("corporate card lines are not reimbursed to you (§12.3)")}>
          <select value={payment || "personal"} onChange={(e) => setPayment(e.target.value)}>
            <option value="personal">{t("My own card or cash")}</option><option value="corporate">{t("Corporate card (mine or the department's)")}</option>
          </select>
        </Field>)}
    </div>
  );
}
