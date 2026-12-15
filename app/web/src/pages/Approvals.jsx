import { t } from "../i18n.js";
import { useEffect, useState } from "react";
import { LuCheckCheck, LuClock, LuInbox } from "react-icons/lu";
import { api, ago, fdate, krw, num, toast, useApi, useApp, useNarrow } from "../lib.jsx";
import { Btn, Card, Empty, Modal, PageHead, Pill, RecBadge, Spinner, Tabs } from "../ui.jsx";
import { ReportBody, TripApprovals } from "./reports/index.js";
import { RequestApprovals } from "./requests/ServiceRequests.jsx";

function Detail({ id, onChanged }) {
  const { data: r, loading, reload } = useApi(`/api/reports/${id}`);
  if (loading && !r) return <Spinner />;
  if (!r) return null;
  return (
    <div className="appr-detail">
      <div className="appr-head"><h2>{r.title}</h2><span className="muted">{r.code} · {r.employee} · {t(r.department)}</span></div>
      <ReportBody r={r} embedded reload={() => { reload(); onChanged(); }} />
    </div>
  );
}

export default function Approvals() {
  const { refresh } = useApp();
  const [tab, setTab] = useState(() => new URLSearchParams(window.location.hash.split("?")[1] || "").get("tab") || "pending");
  const { data, loading, reload } = useApi(tab === "trips" || tab === "requests" ? null : `/api/approvals?status=${tab}`);
  const trips = useApi("/api/trips");
  const reqs = useApi("/api/requests?approvals=1");
  const tripsWaiting = ((trips.data && trips.data.to_me) || []).filter((x) => x.can_decide).length;
  useEffect(() => {          // a notification link (#/approvals?tab=trips) while this page is already open
    const f = () => { const q = new URLSearchParams(window.location.hash.split("?")[1] || "").get("tab"); if (q) { setTab(q); setSel(null); } };
    window.addEventListener("hashchange", f);
    return () => window.removeEventListener("hashchange", f);
  }, []);
  const [sel, setSel] = useState(null);
  const [bulk, setBulk] = useState(false);
  const list = data || [];
  // keep the report you just decided on screen, so you see your seal land; pick the next one yourself
  useEffect(() => { if (list.length && sel === null) setSel(list[0].id); }, [data]); // eslint-disable-line react-hooks/exhaustive-deps
  const clean = list.filter((x) => tab === "pending" && x.ai_rec === "approve" && !x.warnings && !x.errors);
  const changed = () => { reload(); refresh(); };
  const narrow = useNarrow();

  return (
    <>
      <PageHead title={t("Approvals")} sub={t("Every report arrives pre-checked against the policy, with an AI recommendation and the reasons")}
        actions={clean.length > 0 && <Btn kind="primary" icon={LuCheckCheck} onClick={() => setBulk(true)}>{t(clean.length > 1 ? "Approve {n} clean reports" : "Approve {n} clean report", { n: clean.length })}</Btn>} />
      <Tabs tabs={[["pending", "Waiting for me", tab === "pending" ? list.length : 0], ["trips", "Trip requests", tripsWaiting], ["requests", "Other requests", (reqs.data || []).length],
        ["done", "Decided"]]} value={tab} onChange={(x) => { setTab(x); setSel(null); }} />
      {tab === "trips" ? <TripApprovals onChanged={() => { trips.reload(); refresh(); }} /> : tab === "requests" ? <RequestApprovals onChanged={() => { reqs.reload(); refresh(); }} /> : loading && !data ? <Spinner /> : !list.length && !sel ? (
        <Card><Empty icon={LuInbox} title={t(tab === "pending" ? "Nothing waiting — inbox zero" : "No decisions yet")}>{tab === "pending" ? t("New reports appear here with an AI pre-check.") : ""}</Empty></Card>
      ) : (
        <div className="appr">
          <div className="appr-list">
            {list.map((x) => (
              <button key={x.approval_id} className={`appr-card ${sel === x.id ? "on" : ""}`} onClick={() => (narrow ? (window.location.hash = `/reports/${x.id}`) : setSel(x.id))}>
                <div className="row between"><b>{x.employee}</b><span className="amt">{krw(x.total_krw)}</span></div>
                <div className="muted small">{t(x.department)} · {x.title} · {fdate(x.start_date)}–{fdate(x.end_date)}</div>
                <div className="row gap wrap mt">
                  <RecBadge rec={x.ai_rec} />
                  <Pill>{t(x.label)}</Pill>
                  {x.behalf_name && <Pill kind="info">{t("for {name} (대결)", { name: x.behalf_name })}</Pill>}
                  {x.escalated_from_name && <Pill kind="warn">{t("escalated from {name}", { name: x.escalated_from_name })}</Pill>}
                  {x.decision ? <Pill kind={x.decision === "approve" ? "ok" : "warn"}>{t(x.decision === "approve" ? "Approved" : x.decision === "return" ? "Returned" : "Rejected")} {ago(x.decided_at)}</Pill>
                    : <Pill kind={x.overdue ? "bad" : ""}><LuClock /> {x.waiting_days ? t(x.waiting_days > 1 ? "{n} business days" : "{n} business day", { n: x.waiting_days }) : t("today")}{x.overdue ? ` · ${t("overdue (§3.1)")}` : ""}</Pill>}
                </div>
                {x.flags.length > 0 && <ul className="flags">{x.flags.slice(0, 2).map((f, i) => <li key={i} className={f.sev}>{f.text}</li>)}</ul>}
              </button>
            ))}
          </div>
          {!narrow && <div className="appr-main">{sel ? <Detail key={sel + tab} id={sel} onChanged={changed} /> : <Card><Empty title={t("Select a report")} /></Card>}</div>}
        </div>
      )}
      {bulk && <BulkModal items={clean} onClose={() => setBulk(false)} onDone={() => { setBulk(false); changed(); }} />}
    </>
  );
}

function BulkModal({ items, onClose, onDone }) {
  const { config } = useApp();
  const [busy, setBusy] = useState(false);
  const go = async () => {
    setBusy(true);
    for (const x of items) { try { await api(`/api/approvals/${x.approval_id}/decide`, { method: "POST", body: { decision: "approve", comment: "" } }); } catch (e) { toast(e.message, "bad"); } }
    toast(t("{n} report(s) approved", { n: items.length })); setBusy(false); onDone();
  };
  return (
    <Modal title={t("Approve clean reports")} onClose={onClose} footer={<><Btn onClick={onClose}>{t("Cancel")}</Btn><Btn kind="primary" loading={busy} onClick={go}>{t("Approve {n}", { n: items.length })}</Btn></>}>
      <p>{t("These reports passed every policy check (no errors, no warnings) and the AI recommends approving them:")}</p>
      <ul className="list">{items.map((x) => <li key={x.id}><span><b>{x.employee}</b> · {x.title}</span><span>{krw(x.total_krw)}</span></li>)}</ul>
      <p className="muted small">{t("Reports above {head} KRW still go to the next approver in the chain (§3).", { head: num(config.limits.chain_head) })}</p>
    </Modal>
  );
}
