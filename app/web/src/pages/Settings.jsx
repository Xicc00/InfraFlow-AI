import { t } from "../i18n.js";
import { useState } from "react";
import { LuBot, LuCloud, LuServer, LuLock, LuRotateCcw, LuUsers, LuPlugZap, LuUserPlus, LuBuilding2, LuUserX, LuUserCheck, LuKeyRound, LuCreditCard, LuSmartphone, LuFileUp, LuCarFront } from "react-icons/lu";
import { api, ago, duty, ROLE_LABEL, toast, useApi, useApp } from "../lib.jsx";
import { Btn, Card, ErrorBox, Field, Modal, PageHead, Pill, Spinner } from "../ui.jsx";
import { BackupsCard, HttpsCard, JobsCard, LimitsCard, NotificationsCard, PlanCard, RatesCard, SecurityCard } from "./settings/SystemCards.jsx";
import { AuditIntegrity, ChatCard, CostCentersCard, ImportPeople, MailReceiptsCard, SsoCard } from "./settings/OrgCards.jsx";
import { AccountingCard, CorporateCardsCard } from "./settings/FinanceCards.jsx";
import BillingCard from "./settings/BillingCard.jsx";

/* Schema updates are logged as "database schema v4: <what changed>"; both parts are translated. */
const auditDetail = (d) => {
  const m = /^database schema v(\d+): (.*)$/.exec(d);
  return m ? t("database schema v{n}: {desc}", { n: m[1], desc: t(m[2]) }) : t(d);
};

const MASK_LABEL = { rrn: "resident registration numbers", card: "card numbers", phone: "phone numbers", passport: "passport numbers",
  account: "bank account numbers", email: "e-mail addresses" };

/* What used to be one Settings page is now separate pages in the sidebar, each holding one kind of work:
   Organisation (people, policy limits), Finance (accounting setup), Management (audit trail, plan & billing) and
   System (AI engine, sign-in & chat apps, security & operations). Each page loads only its own data. */

export function PeoplePage() {
  return (<><PageHead title={t("People & organisation")} sub={t("Who works here, their roles, and who approves for each department")} /><PeopleTab /></>);
}

export function PolicyPage() {
  const { me } = useApp();
  return (<><PageHead title={t("Policy limits")} sub={t("Every amount the rules check, next to the number the active policy states")} /><LimitsCard admin={me.user.role === "admin"} /></>);
}

export function AccountingPage() {
  return (<><PageHead title={t("Accounting setup")} sub={t("Exchange rates, cost centers, corporate cards and the account mapping for the ERP")} /><FinanceTab /></>);
}

export function AuditPage() {
  const audit = useApi("/api/admin/audit");
  return (
    <>
      <PageHead title={t("Audit trail")} sub={t("Who did what — approvals, answers, uploads, settings")} />
      <Card pad={false}>
        <AuditIntegrity />
        {audit.loading || !audit.data ? <div className="card-b"><Spinner /></div> : (
          <ul className="audit">{audit.data.map((a) => <li key={a.id}><b>{a.user || t("system")}</b> {t(a.action)} {t(a.entity)}{a.entity_id ? ` #${a.entity_id}` : ""}{a.detail ? <span className="muted"> — {auditDetail(String(a.detail)).slice(0, 80)}</span> : null}<small>{ago(a.created_at)}</small></li>)}</ul>
        )}
      </Card>
    </>
  );
}

export function PlanPage() {
  const { me, config } = useApp();
  return (
    <>
      <PageHead title={t("Plan & billing")} sub={t("What the company bought, what it uses, and paying for it")} />
      {duty("billing", me.user.role, config.duties) && config.tenant && <BillingCard />}
      <PlanCard />
    </>
  );
}

export function AiPage() {
  return (<><PageHead title={t("AI engine")} sub={t("Which model answers and reads receipts, and what is masked before text leaves the server")} /><AiTab /></>);
}

export function IntegrationsPage() {
  return (
    <>
      <PageHead title={t("Sign-in & chat apps")} sub={t("Single sign-on with the company directory, and the chat apps people use")} />
      <div className="grid2"><SsoCard edit /><ChatCard /></div>
      <MailReceiptsCard />
    </>
  );
}

export function SystemPage() {
  return (<><PageHead title={t("Security & operations")} sub={t("The security check-up, backups, HTTPS, scheduled jobs and e-mail")} /><SystemTab /></>);
}

function AiTab() {
  const { me, refresh, config } = useApp();
  const admin = duty("it", me.user.role, config.duties);              // the IT administrator (or the Admin desk until there is one)
  const ai = useApi("/api/admin/ai");
  const [testing, setTesting] = useState(null);
  const [result, setResult] = useState({});
  const choose = async (p) => { try { await api("/api/admin/ai", { method: "PUT", body: { provider: p } }); ai.reload(); refresh(); toast(t("AI engine updated")); } catch (e) { toast(e.message, "bad"); } };
  const test = async (p) => { setTesting(p); try { const r = await api("/api/admin/ai/test", { method: "POST", body: { provider: p } }); setResult((x) => ({ ...x, [p]: r })); } catch (e) { setResult((x) => ({ ...x, [p]: { ok: false, message: e.message } })); } setTesting(null); };
  return (
    <Card title={<><LuBot /> {t("AI engine")}</>} sub={t("Keys live in the server's .env file only — never in the browser. Switch engines without changing anything else.")}>
      {ai.loading || !ai.data ? <Spinner /> : (
        <>
          <p>{t("Active:")} <b>{t(ai.data.label)}</b></p>
          <div className="engines">
            {ai.data.providers.map((p) => (
              <div key={p.id} className={`engine ${ai.data.active === p.id ? "on" : ""}`}>
                <div className="row between"><b>{p.kind === "on-premise" ? <LuServer /> : <LuCloud />} {t(p.name)}</b><Pill kind={p.configured ? "ok" : ""}>{t(p.configured ? "configured" : "not configured")}</Pill></div>
                <div className="muted small">{p.model ? `${p.model} · ` : ""}{p.region ? t("your contract, region {r}", { r: p.region }) : t(p.kind === "on-premise" ? "runs inside the company network — data never leaves" : "cloud API")}</div>
                {result[p.id] && <p className={`small ${result[p.id].ok ? "ok-c" : "bad-c"}`}>{result[p.id].message}</p>}
                {admin && p.configured && (
                  <div className="row gap mt">
                    <Btn size="sm" icon={LuPlugZap} loading={testing === p.id} onClick={() => test(p.id)}>{t("Test")}</Btn>
                    {ai.data.active !== p.id && !ai.data.demo_locks && <Btn size="sm" kind="primary" onClick={() => choose(p.id)}>{t("Use this")}</Btn>}
                  </div>
                )}
              </div>
            ))}
            <div className={`engine ${ai.data.active === "offline" ? "on" : ""}`}>
              <div className="row between"><b><LuLock /> {t("Offline")}</b><Pill>{t("always available")}</Pill></div>
              <div className="muted small">{t("No model: answers quote the policy text, receipts are typed in, all rule checks and approvals still work.")}</div>
              {admin && ai.data.active !== "offline" && !ai.data.demo_locks && <div className="row gap mt"><Btn size="sm" onClick={() => choose("offline")}>{t("Use offline")}</Btn><Btn size="sm" onClick={() => choose("auto")}>{t("Auto")}</Btn></div>}
            </div>
          </div>
          {ai.data.demo_locks && <p className="small"><Pill>{t("Public demo")}</Pill> {t("The engine stays as set on the server for every visitor; testing it is allowed.")}</p>}
          <p className="small">{ai.data.redact?.length ? t("Masked before text goes to a cloud model: {list}.", { list: ai.data.redact.map((k) => t(MASK_LABEL[k] || k)).join(", ") }) : t("Personal numbers are not masked (AI_REDACT=off).")}
            {ai.data.vision && ai.data.vision !== ai.data.active ? " " + t("Receipt images are read by {name}.", { name: t(ai.data.providers.find((p) => p.id === ai.data.vision)?.name || ai.data.vision) }) : ""}</p>
          <p className="muted small">{t("Limits per server: {a} AI calls per user per hour, {b} per day. Set ANTHROPIC_API_KEY, GEMINI_API_KEY, Azure OpenAI, Vertex AI, AWS Bedrock or OPENAI_BASE_URL (Ollama / LM Studio) in .env — see docs/DEPLOY.md.", { a: ai.data.limits.user_hourly, b: ai.data.limits.daily })}</p>
        </>
      )}
    </Card>
  );
}

function PeopleTab() {
  const { me } = useApp();
  const admin = me.user.role === "admin";
  const users = useApi("/api/admin/users");
  const depts = useApi("/api/admin/departments");
  const [adding, setAdding] = useState(false);
  const [importing, setImporting] = useState(false);
  const [temp, setTemp] = useState(null);
  const setDept = async (d, k, v) => { try { await api(`/api/admin/departments/${d.id}`, { method: "PATCH", body: { [k]: v ? Number(v) : null } }); depts.reload(); toast(t("Approval route updated")); } catch (e) { toast(e.message, "bad"); } };
  const setActive = async (u, active) => {
    try { await api(`/api/admin/users/${u.id}`, { method: "PATCH", body: { active } }); users.reload();
      toast(t(active ? "{name} can sign in again" : "{name} is deactivated and signed out everywhere", { name: u.name })); }
    catch (e) { toast(e.message, "bad"); }
  };
  const setCard = async (u, on) => {
    try { await api(`/api/admin/users/${u.id}`, { method: "PATCH", body: { corporate_card: on } }); users.reload(); toast(t(on ? "Corporate card registered for {name}" : "Corporate card removed for {name}", { name: u.name })); }
    catch (e) { toast(e.message, "bad"); }
  };
  const setCar = async (u, on) => {
    try { await api(`/api/admin/users/${u.id}`, { method: "PATCH", body: { car_allowance: on } }); users.reload(); toast(t(on ? "Car allowance noted for {name}" : "Car allowance removed for {name}", { name: u.name })); }
    catch (e) { toast(e.message, "bad"); }
  };
  const setRole = async (u, role) => {
    try { await api(`/api/admin/users/${u.id}`, { method: "PATCH", body: { role } }); users.reload(); toast(t("Role updated")); }
    catch (e) { toast(e.message, "bad"); }
  };
  const reset2fa = async (u) => {
    try { await api(`/api/admin/users/${u.id}`, { method: "PATCH", body: { reset_2fa: true } }); users.reload();
      toast(t("Two-step sign-in reset for {name} — they set it up again at the next sign-in", { name: u.name })); }
    catch (e) { toast(e.message, "bad"); }
  };
  const resetPw = async (u) => {
    try { const r = await api(`/api/admin/users/${u.id}/password`, { method: "POST" }); setTemp({ name: u.name, pw: r.temporary_password }); }
    catch (e) { toast(e.message, "bad"); }
  };
  return (
    <>
      <Card title={<><LuUsers /> {t("People & roles")}</>} pad={false} action={admin && <span className="row gap">
        <Btn size="sm" kind="ghost" icon={LuFileUp} onClick={() => setImporting(true)}>{t("Import CSV")}</Btn>
        <Btn size="sm" icon={LuUserPlus} onClick={() => setAdding(true)}>{t("Add person")}</Btn></span>}
        sub={t("Deactivate people who leave: they are signed out at once. Permissions are checked on every click, so a role change applies immediately.")}>
        {users.loading || !users.data ? <div className="card-b"><Spinner /></div> : (
          <div className="tbl-scroll people-scroll">
          <table className="tbl compact people-tbl">
            <thead><tr><th>{t("Name")}</th><th>{t("Role")}</th><th>{t("Last sign-in")}</th>{admin && <th />}</tr></thead>
            <tbody>{users.data.map((u) => (
              <tr key={u.id} className={u.active ? "" : "inactive"}>
                <td><b>{u.name}</b> {!u.active && <Pill kind="bad">{t("deactivated")}</Pill>} {u.corporate_card ? <Pill><LuCreditCard /> {t("card")}</Pill> : null}
                  {u.car_allowance ? <Pill title={t("Receives the monthly car allowance (자가운전보조금) — no fuel claims in the own city (§7.3)")}><LuCarFront /> {t("car allowance")}</Pill> : null}
                  {u.totp_enabled ? <Pill kind="ok" title={t("Two-step sign-in")}><LuSmartphone /> {t("2-step")}</Pill> : null}
                  {u.delegate && <Pill kind="info">{t("away · {name} approves", { name: u.delegate })}</Pill>}
                  <div className="muted small">{u.email}{u.pilot ? " · " + t("pilot user") : ""}</div></td>
                <td>{admin && u.id !== me.user.id ? (
                  <select value={u.role} onChange={(e) => setRole(u, e.target.value)} aria-label={t("Role")}>
                    {Object.entries(ROLE_LABEL).map(([k, l]) => <option key={k} value={k}>{t(l)}</option>)}
                  </select>) : t(ROLE_LABEL[u.role])}<div className="muted small">{t(u.department)}</div></td>
                <td className="muted small">{u.last_login ? ago(u.last_login) : t("never")}</td>
                {admin && <td className="r nowrap">{u.id !== me.user.id && (
                  <span className="row gap">
                    <button className={`icon-btn ${u.corporate_card ? "on" : ""}`} title={t(u.corporate_card ? "Remove corporate card" : "Register corporate card (§13.1)")} aria-label={t("Corporate card")} onClick={() => setCard(u, !u.corporate_card)}><LuCreditCard /></button>
                    <button className={`icon-btn ${u.car_allowance ? "on" : ""}`} title={t(u.car_allowance ? "Remove car allowance" : "Receives the monthly car allowance (§7.3)")} aria-label={t("Car allowance")} onClick={() => setCar(u, !u.car_allowance)}><LuCarFront /></button>
                    <button className="icon-btn" title={t("Reset password")} aria-label={t("Reset password")} onClick={() => resetPw(u)}><LuKeyRound /></button>
                    {u.totp_enabled ? <button className="icon-btn" title={t("Reset two-step sign-in (lost phone)")} aria-label={t("Reset two-step sign-in (lost phone)")} onClick={() => reset2fa(u)}><LuSmartphone /></button> : null}
                    {u.active
                      ? <button className="icon-btn" title={t("Deactivate")} aria-label={t("Deactivate")} onClick={() => setActive(u, false)}><LuUserX /></button>
                      : <button className="icon-btn" title={t("Reactivate")} aria-label={t("Reactivate")} onClick={() => setActive(u, true)}><LuUserCheck /></button>}
                  </span>)}</td>}
              </tr>))}</tbody>
          </table>
          </div>
        )}
      </Card>
      <Card title={<><LuBuilding2 /> {t("Departments & approval route")}</>} sub={t("§3: Direct Manager → Department Head → Finance Director. Missing approvers fall back to the Finance Director.")} pad={false}>
        {depts.loading || users.loading || !depts.data || !users.data ? <div className="card-b"><Spinner /></div> : (
          <div className="tbl-scroll">
          <table className="tbl compact">
            <thead><tr><th>{t("Department")}</th><th>{t("Cost Center")}</th><th>{t("Direct Manager")}</th><th>{t("Department Head")}</th></tr></thead>
            <tbody>{depts.data.map((d) => (
              <tr key={d.id}><td><b>{t(d.name)}</b></td><td>{d.cost_center}</td>
                {["manager_id", "head_id"].map((k) => (
                  <td key={k}>{admin ? (
                    <select value={d[k] || ""} onChange={(e) => setDept(d, k, e.target.value)}>
                      <option value="">{t("— not set —")}</option>
                      {users.data.filter((u) => u.role !== "employee").map((u) => <option key={u.id} value={u.id}>{u.name} · {t(u.department)}</option>)}
                    </select>) : (k === "manager_id" ? d.manager : d.head) || "—"}</td>
                ))}
              </tr>))}</tbody>
          </table>
          </div>
        )}
      </Card>
      {temp && (
        <Modal title={t("Temporary password for {name}", { name: temp.name })} onClose={() => setTemp(null)} footer={<Btn kind="primary" onClick={() => setTemp(null)}>{t("Done")}</Btn>}>
          <p>{t("Shown only once. Give it to the person privately; they should change it under My account after signing in. Their other sessions were signed out.")}</p>
          <p className="temp-pw">{temp.pw}</p>
        </Modal>)}
      {importing && <ImportPeople onClose={() => setImporting(false)} onDone={() => { users.reload(); depts.reload(); }} />}
      {adding && depts.data && <AddPerson depts={depts.data} onClose={() => setAdding(false)} onDone={() => { setAdding(false); users.reload(); }} />}
    </>
  );
}

function FinanceTab() {
  const { me, config } = useApp();
  const admin = me.user.role === "admin";
  const canRates = (config.duties?.pay || ["admin", "executive", "finance"]).includes(me.user.role);   // with separated duties: Finance only
  const users = useApi("/api/admin/users");
  const depts = useApi("/api/admin/departments");
  return (
    <>
      <RatesCard admin={canRates} />
      <CostCentersCard edit={admin || me.user.role === "finance"} people={users.data} />
      <div className="grid2">
        <CorporateCardsCard edit={canRates} people={users.data} depts={depts.data} />
        <AccountingCard edit={canRates} />
      </div>
    </>
  );
}

function SystemTab() {
  const { me, config } = useApp();
  const admin = me.user.role === "admin";
  const it = duty("it", me.user.role, config.duties);                 // backups, jobs and the e-mail test: the IT administrator
  const [reset, setReset] = useState(false);
  return (
    <>
      <SecurityCard />
      <div className="grid2">
        <div className="stack"><BackupsCard admin={it} /><HttpsCard /></div>
        <div className="stack"><JobsCard admin={it} /><NotificationsCard admin={it} /></div>
      </div>
      {admin && config.demo_mode && (
        <Card title={t("Demo data")} sub={t("Restore the simulated 3-week pilot (deletes everything created since)")}>
          <Btn kind="ghost-bad" icon={LuRotateCcw} onClick={() => setReset(true)}>{t("Reset demo data")}</Btn>
        </Card>
      )}
      {reset && <ResetModal onClose={() => setReset(false)} />}
    </>
  );
}

function ResetModal({ onClose }) {
  const [busy, setBusy] = useState(false);
  const go = async () => { setBusy(true); try { await api("/api/admin/reset", { method: "POST" }); toast(t("Demo data restored")); setTimeout(() => window.location.reload(), 600); } catch (e) { toast(e.message, "bad"); setBusy(false); } };
  return (
    <Modal title={t("Reset demo data?")} onClose={onClose} footer={<><Btn onClick={onClose}>{t("Cancel")}</Btn><Btn kind="ghost-bad" loading={busy} onClick={go}>{t("Reset")}</Btn></>}>
      <p>{t("All questions, receipts, reports and tickets created since the seed will be deleted and the simulated pilot restored. Uploaded documents are removed too.")}</p>
    </Modal>
  );
}

function AddPerson({ depts, onClose, onDone }) {
  const [p, setP] = useState({ name: "", email: "", role: "employee", department_id: depts[0]?.id || "", title: "", password: "", pilot: true });
  const [err, setErr] = useState(null);
  const [busy, setBusy] = useState(false);
  const set = (k) => (e) => setP({ ...p, [k]: e.target.type === "checkbox" ? e.target.checked : e.target.value });
  const save = async () => { setBusy(true); setErr(null); try { await api("/api/admin/users", { method: "POST", body: p }); toast(t("{name} added", { name: p.name })); onDone(); } catch (e) { setErr(e.message); } setBusy(false); };
  return (
    <Modal title={t("Add person")} onClose={onClose} footer={<><Btn onClick={onClose}>{t("Cancel")}</Btn><Btn kind="primary" loading={busy} onClick={save}>{t("Add")}</Btn></>}>
      <div className="fields">
        <Field label={t("Name")}><input value={p.name} onChange={set("name")} /></Field>
        <Field label={t("Work email")}><input type="email" value={p.email} onChange={set("email")} /></Field>
        <Field label={t("Role")}><select value={p.role} onChange={set("role")}>{Object.entries(ROLE_LABEL).map(([k, l]) => <option key={k} value={k}>{t(l)}</option>)}</select></Field>
        <Field label={t("Department")}><select value={p.department_id} onChange={set("department_id")}>{depts.map((d) => <option key={d.id} value={d.id}>{t(d.name)}</option>)}</select></Field>
        <Field label={t("Job title")}><input value={p.title} onChange={set("title")} /></Field>
        <Field label={t("First password")} hint={t("at least 10 characters — share it privately")}><input type="password" value={p.password} onChange={set("password")} autoComplete="new-password" /></Field>
      </div>
      <label className="check-inline"><input type="checkbox" checked={p.pilot} onChange={set("pilot")} /> {t("Pilot user (counts in the weekly-active KPI)")}</label>
      <ErrorBox error={err} />
    </Modal>
  );
}
