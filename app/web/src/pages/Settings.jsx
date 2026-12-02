import { useState } from "react";
import { LuBot, LuCloud, LuServer, LuLock, LuRotateCcw, LuUsers, LuHistory, LuPlugZap, LuUserPlus, LuBuilding2 } from "react-icons/lu";
import { api, ago, ROLE_LABEL, toast, useApi, useApp } from "../lib.jsx";
import { Btn, Card, ErrorBox, Field, Modal, PageHead, Pill, Spinner } from "../ui.jsx";

export default function Settings() {
  const { me, refresh } = useApp();
  const admin = me.user.role === "admin";
  const ai = useApi("/api/admin/ai");
  const users = useApi("/api/admin/users");
  const audit = useApi("/api/admin/audit");
  const depts = useApi("/api/admin/departments");
  const [adding, setAdding] = useState(false);
  const setDept = async (d, k, v) => { try { await api(`/api/admin/departments/${d.id}`, { method: "PATCH", body: { [k]: v ? Number(v) : null } }); depts.reload(); toast("Approval route updated"); } catch (e) { toast(e.message, "bad"); } };
  const [testing, setTesting] = useState(null);
  const [result, setResult] = useState({});
  const [reset, setReset] = useState(false);

  const choose = async (p) => { try { await api("/api/admin/ai", { method: "PUT", body: { provider: p } }); ai.reload(); refresh(); toast("AI engine updated"); } catch (e) { toast(e.message, "bad"); } };
  const test = async (p) => { setTesting(p); try { const r = await api("/api/admin/ai/test", { method: "POST", body: { provider: p } }); setResult((x) => ({ ...x, [p]: r })); } catch (e) { setResult((x) => ({ ...x, [p]: { ok: false, message: e.message } })); } setTesting(null); };

  return (
    <>
      <PageHead title="Settings" sub="AI engine, people and the audit trail" />
      <Card title={<><LuBot /> AI engine</>} sub="Keys live in the server's .env file only — never in the browser. Switch engines without changing anything else.">
        {ai.loading ? <Spinner /> : (
          <>
            <p>Active: <b>{ai.data.label}</b></p>
            <div className="engines">
              {ai.data.providers.map((p) => (
                <div key={p.id} className={`engine ${ai.data.active === p.id ? "on" : ""}`}>
                  <div className="row between"><b>{p.kind === "on-premise" ? <LuServer /> : <LuCloud />} {p.name}</b><Pill kind={p.configured ? "ok" : ""}>{p.configured ? "configured" : "not configured"}</Pill></div>
                  <div className="muted small">{p.model} · {p.kind === "on-premise" ? "runs inside the company network — data never leaves" : "cloud API"}</div>
                  {result[p.id] && <p className={`small ${result[p.id].ok ? "ok-c" : "bad-c"}`}>{result[p.id].message}</p>}
                  {admin && p.configured && (
                    <div className="row gap mt">
                      <Btn size="sm" icon={LuPlugZap} loading={testing === p.id} onClick={() => test(p.id)}>Test</Btn>
                      {ai.data.active !== p.id && <Btn size="sm" kind="primary" onClick={() => choose(p.id)}>Use this</Btn>}
                    </div>
                  )}
                </div>
              ))}
              <div className={`engine ${ai.data.active === "offline" ? "on" : ""}`}>
                <div className="row between"><b><LuLock /> Offline</b><Pill>always available</Pill></div>
                <div className="muted small">No model: answers quote the policy text, receipts are typed in, all rule checks and approvals still work.</div>
                {admin && ai.data.active !== "offline" && <div className="row gap mt"><Btn size="sm" onClick={() => choose("offline")}>Use offline</Btn><Btn size="sm" onClick={() => choose("auto")}>Auto</Btn></div>}
              </div>
            </div>
            <p className="muted small">Limits per server: {ai.data.limits.user_hourly} AI calls per user per hour, {ai.data.limits.daily} per day. Set ANTHROPIC_API_KEY, GEMINI_API_KEY or OPENAI_BASE_URL (Ollama / LM Studio) in .env — see docs/DEPLOY.md.</p>
          </>
        )}
      </Card>
      <div className="grid2">
        <Card title={<><LuUsers /> People & roles</>} pad={false} action={admin && <Btn size="sm" icon={LuUserPlus} onClick={() => setAdding(true)}>Add person</Btn>}>
          {users.loading ? <div className="card-b"><Spinner /></div> : (
            <table className="tbl compact">
              <thead><tr><th>Name</th><th>Role</th><th>Department</th></tr></thead>
              <tbody>{users.data.map((u) => <tr key={u.id}><td><b>{u.name}</b><div className="muted small">{u.email}{u.pilot ? " · pilot user" : ""}</div></td><td>{ROLE_LABEL[u.role]}<div className="muted small">{u.title}</div></td><td>{u.department}</td></tr>)}</tbody>
            </table>
          )}
        </Card>
        <Card title={<><LuHistory /> Audit trail</>} sub="Who did what — approvals, answers, uploads, settings" pad={false}>
          {audit.loading ? <div className="card-b"><Spinner /></div> : (
            <ul className="audit">{audit.data.map((a) => <li key={a.id}><b>{a.user || "system"}</b> {a.action} {a.entity}{a.entity_id ? ` #${a.entity_id}` : ""}{a.detail ? <span className="muted"> — {String(a.detail).slice(0, 80)}</span> : null}<small>{ago(a.created_at)}</small></li>)}</ul>
          )}
        </Card>
      </div>
      <Card title={<><LuBuilding2 /> Departments & approval route</>} sub="§3: Direct Manager → Department Head → Finance Director. Missing approvers fall back to the Finance Director." pad={false}>
        {depts.loading || users.loading ? <div className="card-b"><Spinner /></div> : (
          <table className="tbl compact">
            <thead><tr><th>Department</th><th>Cost Center</th><th>Direct Manager</th><th>Department Head</th></tr></thead>
            <tbody>{depts.data.map((d) => (
              <tr key={d.id}><td><b>{d.name}</b></td><td>{d.cost_center}</td>
                {["manager_id", "head_id"].map((k) => (
                  <td key={k}>{admin ? (
                    <select value={d[k] || ""} onChange={(e) => setDept(d, k, e.target.value)}>
                      <option value="">— not set —</option>
                      {users.data.filter((u) => u.role !== "employee").map((u) => <option key={u.id} value={u.id}>{u.name} · {u.department}</option>)}
                    </select>) : (k === "manager_id" ? d.manager : d.head) || "—"}</td>
                ))}
              </tr>))}</tbody>
          </table>
        )}
      </Card>
      {admin && ai.data && ai.data.demo_mode && (
        <Card title="Demo data" sub="Restore the simulated 3-week pilot (deletes everything created since)">
          <Btn kind="ghost-bad" icon={LuRotateCcw} onClick={() => setReset(true)}>Reset demo data</Btn>
        </Card>
      )}
      {reset && <ResetModal onClose={() => setReset(false)} />}
      {adding && depts.data && <AddPerson depts={depts.data} onClose={() => setAdding(false)} onDone={() => { setAdding(false); users.reload(); }} />}
    </>
  );
}

function ResetModal({ onClose }) {
  const [busy, setBusy] = useState(false);
  const go = async () => { setBusy(true); try { await api("/api/admin/reset", { method: "POST" }); toast("Demo data restored"); setTimeout(() => window.location.reload(), 600); } catch (e) { toast(e.message, "bad"); setBusy(false); } };
  return (
    <Modal title="Reset demo data?" onClose={onClose} footer={<><Btn onClick={onClose}>Cancel</Btn><Btn kind="ghost-bad" loading={busy} onClick={go}>Reset</Btn></>}>
      <p>All questions, receipts, reports and tickets created since the seed will be deleted and the simulated pilot restored. Uploaded documents are removed too.</p>
    </Modal>
  );
}

function AddPerson({ depts, onClose, onDone }) {
  const [p, setP] = useState({ name: "", email: "", role: "employee", department_id: depts[0]?.id || "", title: "", password: "", pilot: true });
  const [err, setErr] = useState(null);
  const [busy, setBusy] = useState(false);
  const set = (k) => (e) => setP({ ...p, [k]: e.target.type === "checkbox" ? e.target.checked : e.target.value });
  const save = async () => { setBusy(true); setErr(null); try { await api("/api/admin/users", { method: "POST", body: p }); toast(`${p.name} added`); onDone(); } catch (e) { setErr(e.message); } setBusy(false); };
  return (
    <Modal title="Add person" onClose={onClose} footer={<><Btn onClick={onClose}>Cancel</Btn><Btn kind="primary" loading={busy} onClick={save}>Add</Btn></>}>
      <div className="fields">
        <Field label="Name"><input value={p.name} onChange={set("name")} /></Field>
        <Field label="Work email"><input type="email" value={p.email} onChange={set("email")} /></Field>
        <Field label="Role"><select value={p.role} onChange={set("role")}>{Object.entries(ROLE_LABEL).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></Field>
        <Field label="Department"><select value={p.department_id} onChange={set("department_id")}>{depts.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}</select></Field>
        <Field label="Job title"><input value={p.title} onChange={set("title")} /></Field>
        <Field label="First password" hint="at least 8 characters — share it privately"><input type="password" value={p.password} onChange={set("password")} autoComplete="new-password" /></Field>
      </div>
      <label className="check-inline"><input type="checkbox" checked={p.pilot} onChange={set("pilot")} /> Pilot user (counts in the weekly-active KPI)</label>
      <ErrorBox error={err} />
    </Modal>
  );
}
