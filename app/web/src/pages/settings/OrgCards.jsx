import { useState } from "react";
import { LuFileUp, LuFolderKanban, LuPlus, LuShieldCheck, LuShieldAlert, LuDownload, LuKeyRound, LuMessagesSquare, LuMail, LuRefreshCw } from "react-icons/lu";
import { t } from "../../i18n.js";
import { ago, api, duty, ROLE_LABEL, toast, useApi, useApp } from "../../lib.jsx";
import { Btn, Card, ErrorBox, Field, Modal, Pill, Spinner, Tabs } from "../../ui.jsx";

/* Project cost centers: a report charged to another department's or a project's budget is co-signed by its owner (§11). */
export function CostCentersCard({ edit, people }) {
  const cc = useApi("/api/admin/cost-centers");
  const [add, setAdd] = useState(null);
  const [busy, setBusy] = useState(false);
  const owners = (people || []).filter((u) => u.active && u.role !== "employee");
  const save = async () => {
    setBusy(true);
    try { await api("/api/admin/cost-centers", { method: "POST", body: add }); setAdd(null); cc.reload(); toast(t("Cost center added")); }
    catch (e) { toast(e.message, "bad"); }
    setBusy(false);
  };
  const patch = async (c, body) => { try { await api(`/api/admin/cost-centers/${c.id}`, { method: "PATCH", body }); cc.reload(); } catch (e) { toast(e.message, "bad"); } };
  return (
    <Card title={<><LuFolderKanban /> {t("Project cost centers")}</>} pad={false}
      sub={t("A report charged to another department's cost center or to a project gets one more approval step: the cost center owner co-signs (§11).")}
      action={edit && <Btn size="sm" icon={LuPlus} onClick={() => setAdd({ code: "CC-", name: "", owner_id: owners[0]?.id || "" })}>{t("Add cost center")}</Btn>}>
      {cc.loading ? <div className="card-b"><Spinner /></div> : !cc.data?.length ? <p className="card-b muted small">{t("No project cost centers yet.")}</p> : (
        <table className="tbl compact">
          <thead><tr><th>{t("Cost Center")}</th><th>{t("Name")}</th><th>{t("Owner (co-signs)")}</th><th /></tr></thead>
          <tbody>{cc.data.map((c) => (
            <tr key={c.id} className={c.active ? "" : "inactive"}>
              <td><b>{c.code}</b></td><td>{t(c.name)}<div className="muted small">{c.department ? t(c.department) : ""}</div></td>
              <td>{edit ? (
                <select value={c.owner_id || ""} onChange={(e) => patch(c, { owner_id: Number(e.target.value) })} aria-label={t("Owner (co-signs)")}>
                  {owners.map((u) => <option key={u.id} value={u.id}>{u.name} · {t(u.department)}</option>)}
                </select>) : c.owner || "—"}</td>
              <td className="r">{edit && <Btn size="sm" kind="ghost" onClick={() => patch(c, { active: !c.active })}>{t(c.active ? "Close" : "Reopen")}</Btn>}
                {!c.active && <Pill kind="bad">{t("closed")}</Pill>}</td>
            </tr>))}</tbody>
        </table>)}
      {add && (
        <Modal title={t("Add cost center")} onClose={() => setAdd(null)} footer={<><Btn onClick={() => setAdd(null)}>{t("Cancel")}</Btn><Btn kind="primary" loading={busy} onClick={save}>{t("Add")}</Btn></>}>
          <div className="fields">
            <Field label={t("Cost Center Code")} hint="CC-1234"><input value={add.code} onChange={(e) => setAdd({ ...add, code: e.target.value.toUpperCase() })} /></Field>
            <Field label={t("Name")}><input value={add.name} onChange={(e) => setAdd({ ...add, name: e.target.value })} placeholder={t("e.g. Smart Factory project")} /></Field>
            <Field label={t("Owner (co-signs)")}><select value={add.owner_id} onChange={(e) => setAdd({ ...add, owner_id: Number(e.target.value) })}>
              {owners.map((u) => <option key={u.id} value={u.id}>{u.name} · {t(u.department)}</option>)}</select></Field>
          </div>
        </Modal>)}
    </Card>
  );
}

const EXAMPLE = "email,name,department,role,position,title,cost_center,language\nkim.sora@acme.example,Kim Sora,Sales,employee,member,Account Manager,,ko\npark.minho@acme.example,Park Minho,Logistics,manager,manager,Logistics Lead,CC-5120,en";

function saveCsv(rows, name) {
  const esc = (v) => /[",\n]/.test(String(v)) ? `"${String(v).replace(/"/g, '""')}"` : String(v);
  const text = "﻿" + [Object.keys(rows[0]).join(","), ...rows.map((r) => Object.values(r).map(esc).join(","))].join("\n");
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([text], { type: "text/csv;charset=utf-8" }));
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 2000);
}

/* People from a CSV file (HR export): preview first, then create / update; new people get a one-time password each. */
export function ImportPeople({ onClose, onDone }) {
  const [text, setText] = useState("");
  const [preview, setPreview] = useState(null);
  const [result, setResult] = useState(null);
  const [err, setErr] = useState(null);
  const [busy, setBusy] = useState(false);
  const run = async (apply) => {
    setBusy(true); setErr(null);
    try {
      const r = await api("/api/admin/users/import", { method: "POST", body: { csv: text, apply } });
      if (apply) { setResult(r); onDone(); } else setPreview(r);
    } catch (e) { setErr(e.message); }
    setBusy(false);
  };
  const file = async (f) => { if (f) { setText(await f.text()); setPreview(null); } };
  const s = preview?.summary;
  return (
    <Modal wide title={t("Import people from a CSV file")} onClose={onClose} footer={result ? <Btn kind="primary" onClick={onClose}>{t("Done")}</Btn> : <>
      <Btn onClick={onClose}>{t("Cancel")}</Btn>
      {!preview ? <Btn kind="primary" loading={busy} disabled={!text.trim()} onClick={() => run(false)}>{t("Check the file")}</Btn>
        : <Btn kind="primary" loading={busy} disabled={!!s.error || !(s.create + s.update)} onClick={() => run(true)}>{t("Import {n} people", { n: s.create + s.update })}</Btn>}</>}>
      {result ? (<>
        <p>{t("{a} added, {b} updated, {c} new departments.", { a: result.summary.create, b: result.summary.update, c: result.new_departments })}</p>
        {result.passwords.length > 0 && <>
          <p className="warn-c small">{t("Each new person has a one-time password, shown only now. Download the list and hand each password over privately (or let them sign in with single sign-on).")}</p>
          <Btn icon={LuDownload} onClick={() => saveCsv(result.passwords, "infraflow-new-people.csv")}>{t("Download the passwords (CSV)")}</Btn>
        </>}
      </>) : (<>
        <p className="muted small">{t("Columns: email, name, department (required); role, position (member / manager / head), title, cost_center (for a new department), language (en / ko / zh). The first line names the columns; Korean and Chinese column names work too.")}</p>
        <div className="row gap">
          <label className="btn sm"><LuFileUp /> {t("Choose a CSV file")}<input type="file" accept=".csv,text/csv,text/plain" hidden onChange={(e) => file(e.target.files[0])} /></label>
          <Btn size="sm" kind="ghost" onClick={() => { setText(EXAMPLE); setPreview(null); }}>{t("Show an example")}</Btn>
        </div>
        <Field label={t("CSV")}><textarea rows={6} className="mono" value={text} onChange={(e) => { setText(e.target.value); setPreview(null); }} /></Field>
        {preview && (<>
          <p className="small">{t("{a} to add, {b} to update, {c} unchanged, {d} with errors.", { a: s.create, b: s.update, c: s.skip, d: s.error })}
            {preview.new_departments.length > 0 && " " + t("New departments: {list}.", { list: preview.new_departments.map((d) => `${d.name} (${d.cost_center})`).join(", ") })}</p>
          <div className="tbl-scroll import-scroll"><table className="tbl compact">
            <thead><tr><th>#</th><th>{t("Action")}</th><th>{t("Name")}</th><th>{t("Department")}</th><th>{t("Role")}</th></tr></thead>
            <tbody>{preview.rows.map((r) => (
              <tr key={r.line}><td className="muted">{r.line}</td>
                <td><Pill kind={{ create: "ok", update: "info", skip: "", error: "bad" }[r.action]}>{t({ create: "add", update: "update", skip: "unchanged", error: "error" }[r.action])}</Pill>
                  {r.problem && <div className="small bad-c">{t(r.problem)}</div>}</td>
                <td><b>{r.name}</b><div className="muted small">{r.email}</div></td>
                <td>{t(r.department)}{r.new_department && <Pill kind="info">{t("new")}</Pill>}{r.position !== "member" && <div className="muted small">{t(r.position === "head" ? "Department Head" : "Direct Manager")}</div>}</td>
                <td>{t(ROLE_LABEL[r.role] || r.role)}</td></tr>))}</tbody>
          </table></div>
        </>)}
      </>)}
      <ErrorBox error={err} />
    </Modal>
  );
}

/* The audit log's hash chain: intact, or where it breaks (Settings → Audit trail). */
export function AuditIntegrity() {
  const v = useApi("/api/admin/audit/verify");
  if (!v.data) return null;
  const d = v.data;
  return (
    <p className={`audit-chain small ${d.ok ? "" : "bad-c"}`}>
      {d.ok ? <LuShieldCheck /> : <LuShieldAlert />}{" "}
      {d.ok ? t("Hash chain intact: {n} entries; the database refuses changes and deletions.", { n: d.rows })
        : t("The hash chain breaks at entry #{id}: an entry was changed, removed or inserted.", { id: d.broken_at })}
      {d.ok && !d.guard?.on && <> {t("The append-only guard is not active ({error}).", { error: d.guard?.error || "—" })}</>}
    </p>);
}

/* Settings → Single sign-on (OpenID Connect) and SCIM provisioning from the company directory. */
export function SsoCard({ edit }) {
  const s = useApi("/api/admin/sso");
  const [d, setD] = useState(null);
  const [msg, setMsg] = useState(null);
  const [token, setToken] = useState(null);
  if (!s.data) return <Card title={<><LuKeyRound /> {t("Single sign-on")}</>}><Spinner /></Card>;
  const v = d || { ...s.data, client_secret: "", domains: (s.data.domains || []).join(", ") };
  const set = (k) => (e) => setD({ ...v, [k]: e.target.type === "checkbox" ? e.target.checked : e.target.value });
  const saml = (v.protocol || "oidc") === "saml";
  const save = async () => { try { const r = await api("/api/admin/sso", { method: "PUT", body: v }); setD(null); s.reload();
    toast(t(r.enabled ? "Single sign-on is on" : saml ? "Saved — SAML needs the provider's entity ID, sign-in address and certificate" : "Saved — single sign-on needs the issuer, client ID and secret")); } catch (e) { toast(e.message, "bad"); } };
  const test = async () => { try { setMsg(await api("/api/admin/sso/test", { method: "POST" })); } catch (e) { setMsg({ ok: false, message: e.message }); } };
  const newToken = async () => { try { setToken((await api("/api/admin/scim-token", { method: "POST" })).token); s.reload(); } catch (e) { toast(e.message, "bad"); } };
  return (
    <Card title={<><LuKeyRound /> {t("Single sign-on")}</>} action={s.data.enabled ? <Pill kind="ok">{t("on")}</Pill> : <Pill>{t("off")}</Pill>}
      sub={t("People sign in with their company account (Google Workspace, Microsoft Entra ID, Okta … — any OpenID Connect provider, or SAML 2.0). Register this app there with the addresses below.")}>
      <Tabs tabs={[["oidc", "OpenID Connect"], ["saml", "SAML 2.0"]]} value={v.protocol || "oidc"} onChange={(k) => setD({ ...v, protocol: k })} />
      {saml ? <>
        <p className="small"><b>{t("Entity ID")}</b> <code>{s.data.saml_sp?.entity_id}</code><br /><b>{t("Reply URL (ACS)")}</b> <code>{s.data.saml_sp?.acs}</code><br />
          <b>{t("Metadata")}</b> <a href={s.data.saml_sp?.metadata} target="_blank" rel="noreferrer"><code>{s.data.saml_sp?.metadata}</code></a></p>
        <div className="fields">
          <Field label={t("Provider's entity ID (Issuer)")} hint="https://sts.windows.net/<tenant>/"><input value={v.saml_entity_id || ""} disabled={!edit} onChange={set("saml_entity_id")} /></Field>
          <Field label={t("Provider's sign-in address")} hint="https://login.microsoftonline.com/<tenant>/saml2"><input value={v.saml_sso_url || ""} disabled={!edit} onChange={set("saml_sso_url")} /></Field>
        </div>
        <Field label={t("Provider's signing certificate")} hint={t("PEM text, or the base64 from the provider's metadata. Assertions must be signed with SHA-256; switch off assertion encryption.")}>
          <textarea rows={4} value={v.saml_cert || ""} disabled={!edit} onChange={set("saml_cert")} placeholder="-----BEGIN CERTIFICATE-----" spellCheck={false} /></Field>
      </> : <>
      <p className="small"><b>{t("Redirect URI")}</b> <code>{s.data.redirect_uri}</code></p>
      <div className="fields">
        <Field label={t("Issuer")} hint="https://login.microsoftonline.com/<tenant>/v2.0"><input value={v.issuer || ""} disabled={!edit} onChange={set("issuer")} /></Field>
        <Field label={t("Client ID")}><input value={v.client_id || ""} disabled={!edit} onChange={set("client_id")} /></Field>
        <Field label={t("Client secret")} hint={s.data.client_secret_set ? t("set — type to replace") : ""}><input type="password" autoComplete="new-password" value={v.client_secret || ""} disabled={!edit} onChange={set("client_secret")} /></Field>
      </div></>}
      <div className="fields">
        <Field label={t("Company e-mail domains")} hint="acme.co.kr, acme.com"><input value={v.domains || ""} disabled={!edit} onChange={set("domains")} /></Field>
        <Field label={t("Button text")} hint={t("e.g. Microsoft")}><input value={v.label || ""} disabled={!edit} onChange={set("label")} /></Field>
        <Field label={t("New colleagues join")}><select value={v.default_department_id || ""} disabled={!edit} onChange={set("default_department_id")}>
          {(s.data.departments || []).map((x) => <option key={x.id} value={x.id}>{t(x.name)}</option>)}</select></Field>
      </div>
      <label className="check-inline"><input type="checkbox" checked={!!v.auto_create} disabled={!edit} onChange={set("auto_create")} /> {t("Create an employee account at the first sign-in")}</label>
      <label className="check-inline"><input type="checkbox" checked={!!v.sso_only} disabled={!edit} onChange={set("sso_only")} /> {t("Single sign-on only (passwords keep working for Admins, as a way in if the provider is down)")}</label>
      {edit && <div className="row gap mt"><Btn kind="primary" onClick={save} disabled={!d}>{t("Save")}</Btn><Btn onClick={test}>{t(saml ? "Check the certificate" : "Test the issuer")}</Btn></div>}
      {msg && <p className={`small ${msg.ok ? "ok-c" : "bad-c"}`}>{msg.message}</p>}
      <hr />
      <p className="small"><b>{t("Directory sync (SCIM 2.0)")}</b> — {t("Entra ID or Okta create, update and deactivate people here by themselves.")} {t("URL:")} <code>{s.data.scim_url}</code></p>
      {edit && <Btn size="sm" onClick={newToken}>{t(s.data.scim_token_set ? "Replace the SCIM token" : "Create a SCIM token")}</Btn>}
      {token && <p className="small warn-c">{t("Shown only once — paste it into the directory's provisioning settings:")} <code className="temp-pw">{token}</code></p>}
    </Card>
  );
}

/* Settings → Chat apps: Slack, Microsoft Teams, KakaoWork, NAVER WORKS — ask, forward receipts, approve with one click.
   The Admin pastes the app's keys here (kept encrypted on the server; secrets are never shown again). */
const FIELD_LABEL = {
  bot_token: "Bot token (xoxb-…)", signing_secret: "Signing secret", app_id: "Microsoft App ID", app_password: "Client secret",
  tenant_id: "Microsoft 365 tenant ID", catalog_app_id: "App ID in the Teams app catalog (to install for everyone)",
  app_key: "App key", callback_token: "Callback token (random, at least 24 characters)", client_id: "Client ID",
  client_secret: "Client secret", service_account: "Service account", private_key: "Private key (PEM)", bot_id: "Bot ID", bot_secret: "Bot secret",
};

function ChatSetup({ p, onClose, onSaved }) {
  const [v, setV] = useState(() => Object.fromEntries(Object.entries(p.fields).map(([k, f]) => [k, f.value || ""])));
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState(null);
  const send = async (body) => {
    setBusy(true); setErr(null);
    try { onSaved(await api("/api/admin/chat", { method: "PUT", body })); onClose(); toast(t("Saved")); }
    catch (e) { setErr(e.message); }
    setBusy(false);
  };
  const fromSettings = Object.values(p.fields).some((f) => f.from === "settings");
  return (
    <Modal wide title={t("Connect {name}", { name: p.name })} onClose={onClose}
      footer={<>{fromSettings && <Btn kind="ghost" onClick={() => send({ platform: p.id, clear: true })} disabled={busy}>{t("Remove")}</Btn>}
        <Btn onClick={onClose}>{t("Cancel")}</Btn><Btn kind="primary" loading={busy} onClick={() => send({ platform: p.id, values: v })}>{t("Save")}</Btn></>}>
      <p className="muted small">{t("Secrets are stored encrypted and never shown again; leave a secret empty to keep the one already saved.")}</p>
      {Object.entries(p.fields).map(([k, f]) => {
        const secret = p.secrets.includes(k);
        return (
          <Field key={k} label={t(FIELD_LABEL[k] || k)} hint={f.set ? (f.from === "env" ? t("set in the server's .env") : secret ? t("saved — type to replace") : "") : ""}>
            {k === "private_key"
              ? <textarea rows={4} value={v[k]} onChange={(e) => setV({ ...v, [k]: e.target.value })} placeholder={f.set ? "••••••••" : "-----BEGIN PRIVATE KEY-----"} spellCheck={false} />
              : <input type={secret ? "password" : "text"} autoComplete="off" value={v[k]} placeholder={secret && f.set ? "••••••••" : ""}
                  onChange={(e) => setV({ ...v, [k]: e.target.value })} spellCheck={false} />}
          </Field>);
      })}
      <ErrorBox error={err} />
    </Modal>);
}

export function ChatCard() {
  const c = useApi("/api/admin/chat");
  const [open, setOpen] = useState(null);
  const [busy, setBusy] = useState(false);
  if (!c.data) return null;
  const install = async () => {
    setBusy(true);
    try {
      const r = await api("/api/admin/chat/teams/install", { method: "POST", body: {} });
      toast(t("Teams app: {a} installed, {b} already had it, {c} not found, {d} failed.", { a: r.installed, b: r.already, c: r.not_found, d: r.error }),
        r.error ? "bad" : "ok");
    } catch (e) { toast(e.message, "bad"); }
    setBusy(false);
  };
  return (
    <Card title={<><LuMessagesSquare /> {t("Chat apps")}</>} sub={t("Employees ask the policy and forward receipts in their chat app; approvers approve with one click (returning needs a comment, so it opens the app). People are matched by the e-mail address the chat app knows for them.")}>
      {c.data.platforms.map((p) => (
        <div key={p.id} className="chat-platform">
          <div className="row between wrap gap">
            <p><b>{p.name}</b> {p.on ? <Pill kind="ok">{t("connected")}</Pill> : <Pill>{t("not set up")}</Pill>} {p.on && <span className="muted small">{t("{n} people linked", { n: p.linked })}</span>}</p>
            <span className="row gap">
              {p.install && <Btn size="sm" loading={busy} onClick={install}>{t("Install for everyone")}</Btn>}
              {c.data.editable && <Btn size="sm" kind="ghost" icon={LuKeyRound} onClick={() => setOpen(p)}>{p.on ? t("Change") : t("Connect")}</Btn>}
            </span>
          </div>
          {Object.entries(p.urls).map(([k, v]) => <p key={k} className="small">{t(k)}: <code>{v}</code></p>)}
        </div>))}
      <p className="muted small">{t("Register these addresses in each app's admin console, then paste its keys here (see docs/DEPLOY.md, Chat apps).")}</p>
      {open && <ChatSetup p={open} onClose={() => setOpen(null)} onSaved={(d) => c.setData(d)} />}
    </Card>);
}

/* Receipts forwarded by e-mail: the mailbox the app reads (set in .env; the password is never shown) and the last messages */
export function MailReceiptsCard() {
  const { me, config } = useApp();
  const m = useApi("/api/admin/mail-receipts");
  const [busy, setBusy] = useState(false);
  const it = duty("it", me.user.role, config.duties);
  if (!m.data) return null;
  const d = m.data;
  const poll = async () => {
    setBusy(true);
    try { const r = await api("/api/admin/mail-receipts/poll", { method: "POST" }); toast(r.ok ? t(r.result) : r.error, r.ok ? "ok" : "bad"); m.reload(); }
    catch (e) { toast(e.message, "bad"); }
    setBusy(false);
  };
  return (
    <Card title={<><LuMail /> {t("Receipts by e-mail")}</>} action={it && d.configured && <Btn size="sm" icon={LuRefreshCw} loading={busy} onClick={poll}>{t("Check now")}</Btn>}
      sub={t("Employees forward e-receipts or send photos to this address; each becomes a checked receipt in the sender's inbox. Only employees' own addresses are accepted, and only when the mail server verified the sender (SPF/DKIM/DMARC).")}>
      {!d.configured ? <p className="small">{t("Not set up — set MAIL_IMAP_HOST, MAIL_IMAP_USER and MAIL_IMAP_PASSWORD in .env (docs/DEPLOY.md, Receipts by e-mail).")}</p> : <>
        <p className="small"><b>{d.address || d.user}</b> · {d.host}:{d.port} ({d.security}) · {t("every {n} min", { n: d.every_minutes })}
          {" · "}{d.require_auth ? <Pill kind="ok">{t("sender verified")}{d.authserv_id ? ` · ${d.authserv_id}` : ""}</Pill> : <Pill kind="warn">{t("sender not verified")}</Pill>}</p>
        {d.last && <p className="muted small">{t("Last check {when}:", { when: ago(d.last.last_run) })} {d.last.ok ? t(d.last.result) : <span className="bad-c">{d.last.error}</span>}</p>}
        {!d.recent.length ? <p className="muted small">{t("No e-mails yet.")}</p> : (
          <ul className="backups">{d.recent.map((r, i) => (
            <li key={i}><span><b>{r.name || r.sender}</b> · {r.subject || "—"} <span className="muted small">· {ago(r.created_at)} · {t(r.detail)}</span></span>
              <Pill kind={r.status === "saved" ? "ok" : "bad"}>{t(r.status === "saved" ? "saved" : "refused")}</Pill></li>))}</ul>)}
      </>}
    </Card>);
}
