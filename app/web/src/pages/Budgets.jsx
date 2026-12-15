/* Annual budgets per cost center (a department's or a project's). Finance sets them; managers see their own cost
   centers; approvers see what a report does to its budget when they decide. */
import { t } from "../i18n.js";
import { useState } from "react";
import { LuPiggyBank, LuSave } from "react-icons/lu";
import { api, krw, toast, useApi } from "../lib.jsx";
import { Btn, Card, Empty, PageHead, Pill, Spinner } from "../ui.jsx";

const LEVEL = { over: ["bad", "over budget"], warn: ["warn", "80% or more used"], ok: ["ok", "within budget"], none: ["", "no budget set"] };

function BudgetInput({ row, year, onSaved }) {
  const [v, setV] = useState(row.budget ?? "");
  const [busy, setBusy] = useState(false);
  const changed = String(v).replace(/,/g, "") !== String(row.budget ?? "");
  const save = async () => {
    setBusy(true);
    try { await api("/api/budgets", { method: "PUT", body: { cost_center: row.code, year, amount_krw: String(v).replace(/,/g, "") || null } }); toast(t("Budget saved for {cc}", { cc: row.code })); onSaved(); }
    catch (e) { toast(e.message, "bad"); }
    setBusy(false);
  };
  return (
    <span className="row gap nowrap">
      <input className="bud-input" inputMode="numeric" value={v === "" ? "" : Number(String(v).replace(/,/g, "")).toLocaleString()} placeholder={t("not set")}
        aria-label={t("Budget for {cc} in KRW", { cc: row.code })} onChange={(e) => setV(e.target.value.replace(/[^\d]/g, ""))}
        onKeyDown={(e) => { if (e.key === "Enter" && changed) save(); }} />
      {changed && <Btn size="sm" kind="primary" icon={LuSave} loading={busy} onClick={save} aria-label={t("Save")} />}
    </span>);
}

export function Bar({ row }) {
  const base = Math.max(row.budget || 0, row.used + row.pending + row.committed) || 1;
  const w = (n) => `${Math.round((n * 100) / base)}%`;
  return (
    <div className={`bud-bar ${row.level}`} role="img" aria-label={row.pct === null ? t("no budget set") : t("{pct}% of the budget", { pct: row.pct })}>
      <span className="used" style={{ width: w(row.used) }} /><span className="pending" style={{ width: w(row.pending) }} /><span className="committed" style={{ width: w(row.committed) }} />
      {row.budget ? <i style={{ left: w(row.budget) }} /> : null}
    </div>);
}

export default function Budgets() {
  const [year, setYear] = useState(null);
  const { data, loading, reload } = useApi(`/api/budgets${year ? `?year=${year}` : ""}`);
  if (loading && !data) return <Spinner />;
  const rows = (data && data.rows) || [];
  const sum = (k) => rows.reduce((a, r) => a + (r[k] || 0), 0);
  return (
    <>
      <PageHead title={t("Budgets")} sub={t("Annual travel and expense budget per cost center: used, waiting for approval and pre-approved trips")}
        actions={data && <div className="tabs year-tabs">{data.years.map((y) => <button key={y} className={y === data.year ? "on" : ""} onClick={() => setYear(y)}>{y}</button>)}</div>} />
      <Card pad={false} title={<><LuPiggyBank /> {t("Cost centers in {year}", { year: data ? data.year : "" })}</>}
        sub={t(data && data.can_edit ? "Type a budget and press Enter. Approvers see a warning when a report takes a cost center to {pct}% or more." : "Approvers see a warning when a report takes a cost center to {pct}% or more.", { pct: data ? data.warn_pct : 80 })}>
        {!rows.length ? <div className="card-b"><Empty icon={LuPiggyBank} title={t("No cost centers to show")}>{t("Managers see the cost centers of their departments and projects.")}</Empty></div> : (
          <div className="tbl-scroll">
            <table className="tbl budgets-tbl">
              <thead><tr><th>{t("Cost center")}</th><th className="r">{t("Budget")}</th><th className="r">{t("Used")}</th><th className="r">{t("Waiting for approval")}</th>
                <th className="r">{t("Pre-approved trips")}</th><th className="r">{t("Remaining")}</th><th style={{ width: "22%" }}>{t("Share of the budget")}</th></tr></thead>
              <tbody>{rows.map((r) => {
                const [kind, label] = LEVEL[r.level] || LEVEL.none;
                return (
                  <tr key={r.code}>
                    <td><b>{r.code}</b> <span className="muted">{t(r.name)}</span>{r.kind === "project" && <Pill>{t("project")}</Pill>}</td>
                    <td className="r">{data.can_edit ? <BudgetInput key={`${r.code}-${data.year}-${r.budget}`} row={r} year={data.year} onSaved={reload} /> : (r.budget ? krw(r.budget) : <span className="muted">{t("not set")}</span>)}</td>
                    <td className="r">{krw(r.used)}</td><td className="r">{krw(r.pending)}</td><td className="r">{krw(r.committed)}</td>
                    <td className={`r ${r.remaining < 0 ? "bad-c" : ""}`}>{r.remaining === null || r.remaining === undefined ? "—" : krw(r.remaining)}</td>
                    <td><Bar row={r} /><span className="small">{r.pct === null ? <span className="muted">{t(label)}</span> : <Pill kind={kind}>{r.pct}% · {t(label)}</Pill>}</span></td>
                  </tr>);
              })}</tbody>
              <tfoot><tr><td><b>{t("Total")}</b></td><td className="r"><b>{krw(sum("budget"))}</b></td><td className="r">{krw(sum("used"))}</td><td className="r">{krw(sum("pending"))}</td>
                <td className="r">{krw(sum("committed"))}</td><td /><td /></tr></tfoot>
            </table>
          </div>)}
      </Card>
      <p className="muted small bud-legend"><span className="used" /> {t("approved or paid")} <span className="pending" /> {t("waiting for approval")} <span className="committed" /> {t("pre-approved trips without a report yet")}</p>
    </>
  );
}
