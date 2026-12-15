// Trip pre-approval (§2): request with an estimate the rules work out → the manager approves → PA-YYYY-NNN is issued.
import { t } from "../../i18n.js";
import { useEffect, useRef, useState } from "react";
import { LuPlaneTakeoff, LuPlus, LuFilePlus2, LuFileText, LuPencil, LuCheck, LuX } from "react-icons/lu";
import { api, fdate, go, krw, num, toast, useApi, useApp } from "../../lib.jsx";
import { Btn, Card, Empty, Field, Modal, Pill, Spinner } from "../../ui.jsx";
import { PersonalDays } from "./ReportForms.jsx";

const STATUS = { submitted: ["warn", "Waiting for approval"], approved: ["ok", "Approved"], rejected: ["bad", "Not approved"], cancelled: ["", "Cancelled"] };
const GROUPS = { transport: "Transport", hotel: "Hotel", per_diem: "Per diem", other: "Other costs" };

export function TripStatus({ s }) {
  const [kind, label] = STATUS[s] || ["", s];
  return <Pill kind={kind}>{t(label)}</Pill>;
}

function Estimate({ e }) {
  const { config } = useApp();
  if (!e) return null;
  return (
    <div className="trip-est">
      <ul>
        <li><span>{t("Hotel: cap {cap} × {n} night(s)", { cap: krw(e.hotel_cap), n: e.nights })}{e.travelers > 1 ? ` × ${e.travelers}` : ""} <small>(§5)</small></span><b>{krw(e.hotel)}</b></li>
        <li><span>{t("Per diem: {rate} × {n} day(s)", { rate: krw(e.per_diem_rate), n: e.days })}{e.travelers > 1 ? ` × ${e.travelers}` : ""} <small>(§6)</small></span><b>{krw(e.per_diem)}</b></li>
        <li><span>{t("Transport")}</span><b>{krw(e.transport)}</b></li>
        <li><span>{t("Other costs")}</span><b>{krw(e.other)}</b></li>
        <li className="tot"><span>{t("Estimated total")}</span><b>{krw(e.total)}</b></li>
      </ul>
      {e.late && <p className="small warn-c">{t("Overseas trips are requested at least 10 business days before departure (§2.1) — this one has {n}. Your manager will see that.", { n: e.lead_days })}</p>}
      {!e.needs_pa && <p className="small muted">{t("A domestic trip up to {pad} KRW needs no pre-approval (§2.2) — you may still ask for one.", { pad: num(config.limits.pa_domestic) })}</p>}
    </div>
  );
}

export function TripForm({ initial, onClose, onDone }) {
  const { me } = useApp();
  const [f, setF] = useState(initial ? { ...initial, overseas: !!initial.overseas } : { purpose: "", destination: "", overseas: true, start_date: "", end_date: "",
    travelers: 1, cost_center: me.user.cost_center || "", est_transport: 0, est_other: 0 });
  const [est, setEst] = useState(null);
  const [busy, setBusy] = useState(false);
  const timer = useRef(null);
  const set = (k, v) => setF((x) => ({ ...x, [k]: v }));
  useEffect(() => {
    clearTimeout(timer.current);
    if (!f.start_date || !f.end_date) { setEst(null); return undefined; }
    timer.current = setTimeout(() => api("/api/trips/estimate", { method: "POST", body: f }).then(setEst).catch(() => setEst(null)), 300);
    return () => clearTimeout(timer.current);
  }, [f.destination, f.overseas, f.start_date, f.end_date, f.travelers, f.est_transport, f.est_other]); // eslint-disable-line react-hooks/exhaustive-deps
  const save = async (e) => {
    e && e.preventDefault();
    setBusy(true);
    try {
      const r = initial ? await api(`/api/trips/${initial.id}`, { method: "PATCH", body: f }) : await api("/api/trips", { method: "POST", body: f });
      toast(t(initial ? (r.sent_again ? "Changed — sent to your manager again; the number stays the same (§2.5)" : "Pre-approval updated") : "Sent to {name} for approval", { name: r.approver }));
      onDone();
    } catch (x) { toast(x.message, "bad"); }
    setBusy(false);
  };
  return (
    <Modal wide title={t(initial ? "Change the pre-approval" : "Request trip pre-approval")} onClose={onClose}
      footer={<><Btn onClick={onClose}>{t("Cancel")}</Btn><Btn kind="primary" loading={busy} onClick={save}>{t(initial ? "Save" : "Send for approval")}</Btn></>}>
      <div className="trip-form">
        <form className="fields" onSubmit={save}>
          <Field label={t("Trip purpose")} className="span2"><input value={f.purpose} onChange={(e) => set("purpose", e.target.value)} placeholder={t("Supplier visit and factory audit")} required /></Field>
          <Field label={t("Destination")}><input value={f.destination} onChange={(e) => set("destination", e.target.value)} placeholder={t("Osaka")} required /></Field>
          <Field label={t("Trip type")}><select value={f.overseas ? "1" : "0"} onChange={(e) => set("overseas", e.target.value === "1")}><option value="0">{t("Domestic (Korea)")}</option><option value="1">{t("Overseas")}</option></select></Field>
          <Field label={t("Start date")}><input type="date" value={f.start_date} onChange={(e) => set("start_date", e.target.value)} /></Field>
          <Field label={t("End date")}><input type="date" value={f.end_date} onChange={(e) => set("end_date", e.target.value)} /></Field>
          <PersonalDays v={f} set={set} />
          <Field label={t("Travelers")}><input type="number" min="1" max="50" value={f.travelers} onChange={(e) => set("travelers", Number(e.target.value) || 1)} /></Field>
          <Field label={t("Cost Center Code")}><input value={f.cost_center} onChange={(e) => set("cost_center", e.target.value)} placeholder="CC-3107" /></Field>
          <Field label={t("Transport estimate (KRW)")} hint={t("Flights, trains, transfers")}><input type="number" min="0" step="10000" value={f.est_transport} onChange={(e) => set("est_transport", Number(e.target.value))} /></Field>
          <Field label={t("Other costs (KRW)")} hint={t("Registration fees, materials")}><input type="number" min="0" step="10000" value={f.est_other} onChange={(e) => set("est_other", Number(e.target.value))} /></Field>
        </form>
        <div>
          <h4>{t("Estimate (worked out by the policy rules)")}</h4>
          {est ? <Estimate e={est} /> : <p className="muted small">{t("Enter the dates to see the estimate.")}</p>}
        </div>
      </div>
    </Modal>
  );
}

/* Reports page: my trips — request, see the number when approved, start the report from it */
export function MyTrips() {
  const { config } = useApp();
  const { data, loading, reload } = useApi("/api/trips");
  const [form, setForm] = useState(null);
  const start = async (x) => {
    try { const r = await api(`/api/trips/${x.id}/report`, { method: "POST" }); go(`/reports/${r.report_id}`); } catch (e) { toast(e.message, "bad"); }
  };
  const cancel = async (x) => {
    if (!confirm(t("Cancel this pre-approval?"))) return;
    try { await api(`/api/trips/${x.id}`, { method: "PATCH", body: { cancel: true } }); reload(); } catch (e) { toast(e.message, "bad"); }
  };
  const mine = (data && data.mine) || [];
  return (
    <Card title={<><LuPlaneTakeoff /> {t("Trip pre-approval (§2)")}</>} pad={false}
      sub={t("Overseas trips, and domestic trips over {pad} KRW, are approved before you travel — the system then issues the PA number", { pad: num(config.limits.pa_domestic) })}
      action={<Btn size="sm" icon={LuPlus} onClick={() => setForm({})}>{t("Request pre-approval")}</Btn>}>
      {loading && !data ? <div className="card-b"><Spinner /></div> : !mine.length ? (
        <div className="card-b"><Empty icon={LuPlaneTakeoff} title={t("No trip requests yet")}>{t("Ask for approval before you book; your report then uses the number.")}</Empty></div>
      ) : (
        <table className="tbl">
          <thead><tr><th>{t("Trip")}</th><th>{t("Dates")}</th><th className="r">{t("Estimate")}</th><th>{t("Status")}</th><th /></tr></thead>
          <tbody>
            {mine.slice(0, 6).map((x) => (
              <tr key={x.id}>
                <td><b>{x.destination}</b> {x.overseas ? <Pill>{t("overseas")}</Pill> : null}<div className="muted small">{x.purpose}</div></td>
                <td className="small">{fdate(x.start_date)} – {fdate(x.end_date)}{(x.personal_days || []).length > 0 && <div className="muted">{t("+ {n} personal day(s)", { n: x.personal_days.length })}</div>}</td>
                <td className="r">{krw(x.est_total)}</td>
                <td><TripStatus s={x.status} />{x.code && <div className="small"><code>{x.code}</code></div>}
                  {x.status === "submitted" && x.approver && <div className="muted small">{t("with {name}", { name: x.approver })}</div>}
                  {x.comment && x.status !== "approved" && <div className="muted small">“{x.comment}”</div>}</td>
                <td className="r nowrap">
                  {x.status === "approved" && (x.report
                    ? <Btn size="sm" icon={LuFileText} onClick={() => go(`/reports/${x.report.id}`)}>{x.report.code}</Btn>
                    : <Btn size="sm" kind="primary" icon={LuFilePlus2} onClick={() => start(x)}>{t("Start report")}</Btn>)}
                  {x.can_edit && <button className="icon-btn" onClick={() => setForm(x)} title={t("Change")} aria-label={t("Change")}><LuPencil /></button>}
                  {x.can_edit && <button className="icon-btn" onClick={() => cancel(x)} title={t("Cancel")} aria-label={t("Cancel")}><LuX /></button>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {form && <TripForm initial={form.id ? form : null} onClose={() => setForm(null)} onDone={() => { setForm(null); reload(); }} />}
    </Card>
  );
}

/* Approvals page: trip requests waiting for me */
export function TripApprovals({ onChanged }) {
  const { data, loading, reload } = useApi("/api/trips");
  const [deciding, setDeciding] = useState(null);
  const list = (data && data.to_me) || [];
  if (loading && !data) return <Spinner />;
  if (!list.length) return <Card><Empty icon={LuPlaneTakeoff} title={t("No trip requests")}>{t("Trip pre-approval requests from your team appear here.")}</Empty></Card>;
  return (
    <div className="trip-cards">
      {list.map((x) => (
        <Card key={x.id} title={<>{x.employee} · {x.destination} {x.overseas ? <Pill>{t("overseas")}</Pill> : null}</>}
          action={x.code ? <code>{x.code}</code> : <TripStatus s={x.status} />}>
          <p className="small">{x.purpose} · {fdate(x.start_date)} – {fdate(x.end_date)}{x.travelers > 1 ? ` · ${t("{n} travelers", { n: x.travelers })}` : ""} · {x.cost_center}</p>
          <ul className="trip-est-mini small">
            <li>{t("Hotel")} <b>{krw(x.est_hotel)}</b></li><li>{t("Per diem")} <b>{krw(x.est_per_diem)}</b></li>
            <li>{t("Transport")} <b>{krw(x.est_transport)}</b></li><li>{t("Other costs")} <b>{krw(x.est_other)}</b></li>
            <li className="tot">{t("Estimated total")} <b>{krw(x.est_total)}</b></li>
          </ul>
          {x.behalf_name && <Pill kind="info">{t("for {name} (대결)", { name: x.behalf_name })}</Pill>}
          {(x.personal_days || []).length > 0 && <p className="small"><Pill kind="info">{t("personal days")}</Pill> {t("{days} added as personal days — approving the trip approves them too (§18.1).", { days: x.personal_days.map((d) => fdate(d)).join(", ") })}</p>}
          {x.late_request && <p className="small warn-c">{t("Requested {n} business days before departure — the policy asks for 10 (§2.1).", { n: x.lead_days })}</p>}
          {x.can_decide ? (
            <div className="row gap mt">
              <Btn kind="primary" icon={LuCheck} onClick={() => setDeciding({ x, decision: "approve" })}>{t("Approve and issue the number")}</Btn>
              <Btn kind="ghost-bad" icon={LuX} onClick={() => setDeciding({ x, decision: "reject" })}>{t("Reject")}</Btn>
            </div>
          ) : <p className="muted small">{x.status === "approved" ? t("Approved — the employee's report uses {code}.", { code: x.code }) : <TripStatus s={x.status} />}</p>}
        </Card>
      ))}
      {deciding && <TripDecision {...deciding} onClose={() => setDeciding(null)} onDone={() => { setDeciding(null); reload(); onChanged && onChanged(); }} />}
    </div>
  );
}

function TripDecision({ x, decision, onClose, onDone }) {
  const [comment, setComment] = useState("");
  const [busy, setBusy] = useState(false);
  const go_ = async () => {
    setBusy(true);
    try {
      const r = await api(`/api/trips/${x.id}/decide`, { method: "POST", body: { decision, comment } });
      toast(decision === "approve" ? t("Approved — {code} issued to {name}", { code: r.code, name: x.employee }) : t("Rejected — {name} was told why", { name: x.employee }));
      onDone();
    } catch (e) { toast(e.message, "bad"); }
    setBusy(false);
  };
  return (
    <Modal title={t(decision === "approve" ? "Approve the trip" : "Reject the trip")} onClose={onClose}
      footer={<><Btn onClick={onClose}>{t("Cancel")}</Btn><Btn kind={decision === "approve" ? "primary" : "ghost-bad"} loading={busy} onClick={go_}>{t(decision === "approve" ? "Approve" : "Reject")}</Btn></>}>
      <p className="small">{x.employee} · {x.destination} · {fdate(x.start_date)} – {fdate(x.end_date)} · <b>{krw(x.est_total)}</b></p>
      <Field label={t(decision === "approve" ? "Note for the employee (optional)" : "Why not? (the employee sees this)")}>
        <textarea rows="3" value={comment} onChange={(e) => setComment(e.target.value)} /></Field>
    </Modal>
  );
}

/* Report detail: what was pre-approved next to what is claimed (§2.5) */
export function BudgetCard({ b }) {
  if (!b) return null;
  return (
    <Card title={t("Budget vs actual ({code})", { code: b.code })}>
      <table className="tbl compact">
        <thead><tr><th /><th className="r">{t("Pre-approved")}</th><th className="r">{t("Claimed")}</th><th className="r">{t("Difference")}</th></tr></thead>
        <tbody>
          {b.rows.map((r) => (
            <tr key={r.group}><td>{t(GROUPS[r.group])}</td><td className="r">{krw(r.estimate)}</td><td className="r">{krw(r.actual)}</td>
              <td className={`r ${r.diff > 0 ? "warn-c" : "muted"}`}>{r.diff > 0 ? "+" : ""}{krw(r.diff)}</td></tr>
          ))}
          <tr className="tot"><td>{t("Total")}</td><td className="r">{krw(b.estimate)}</td><td className="r">{krw(b.actual)}</td>
            <td className={`r ${b.over ? "bad-c" : "muted"}`}>{b.pct !== null ? `${b.pct > 0 ? "+" : ""}${b.pct}%` : ""}</td></tr>
        </tbody>
      </table>
      {b.over && <p className="small bad-c">{t("More than 20% above the pre-approval — change the pre-approval under Reports before submitting (§2.5).")}</p>}
    </Card>
  );
}
