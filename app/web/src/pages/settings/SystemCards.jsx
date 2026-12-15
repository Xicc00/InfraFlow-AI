import { getLang, t, tm } from "../../i18n.js";
import { useState } from "react";
import { LuShield, LuDatabaseBackup, LuDownload, LuGlobeLock, LuRefreshCw, LuCoins, LuMail, LuTimer, LuPlay, LuCalendarDays, LuScale,
  LuCircleCheck, LuTriangleAlert, LuCircleX, LuInfo, LuGauge } from "react-icons/lu";
import { ago, api, downloadFile, fdate, krw, num, toast, useApi, useApp } from "../../lib.jsx";
import { Btn, Card, Field, Pill, Spinner } from "../../ui.jsx";

const size = (b) => (b > 1048576 ? `${(b / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round(b / 1024))} kB`);

/* What protects the accounts — the settings in force and live numbers, so nobody has to take it on trust. */
export function SecurityCard() {
  const { data: s, loading } = useApi("/api/admin/security");
  return (
    <Card title={<><LuShield /> {t("Security")}</>} sub={t("Settings in force on this server")}>
      {loading || !s ? <Spinner /> : (
        <dl className="kv">
          <dt>{t("Passwords")}</dt><dd>{s.hash.algorithm}, {s.hash.iterations.toLocaleString("en-US")} {t("iterations")}
            {s.hash.older_hashes > 0 && <div className="muted small">{t("{n} older hashes are upgraded at the next sign-in", { n: s.hash.older_hashes })}</div>}</dd>
          <dt>{t("Sessions")}</dt><dd>{t("end after {h} h; sign-out ends them on the server", { h: s.sessions.token_hours })}</dd>
          <dt>{t("Sign-in limits")}</dt><dd>{t("{a} failures per account and address, {b} per account, {c} per address in {m} min", { a: s.throttle.per_account_ip, b: s.throttle.per_account, c: s.throttle.per_ip, m: s.throttle.window_min })}</dd>
          <dt>{t("Last 24 h")}</dt><dd>{t("{f} failed sign-ins · {l} lockouts in 7 days", { f: s.throttle.failed_24h, l: s.throttle.lockouts_7d })}</dd>
          <dt>{t("Receipt images")}</dt><dd>{t("signed links that expire after {h} h", { h: s.files.link_hours })}</dd>
          <dt>{t("Accounts")}</dt><dd>{t("{a} active · {d} deactivated", { a: s.accounts.active, d: s.accounts.deactivated })}</dd>
          <dt>{t("Two-step sign-in")}</dt><dd>{t("on for {n} of {total} active accounts", { n: s.mfa.on, total: s.accounts.active })}{s.mfa.required_roles.length > 0
            && <div className="muted small">{t("required for: {roles}", { roles: s.mfa.required_roles.map((r) => t(ROLE_NAMES[r] || r)).join(", ") })}</div>}</dd>
          <dt>{t("Requests")}</dt><dd>{t("{u} per person and {a} per public address per minute", { u: s.requests.per_user_min, a: s.requests.per_address_min })}</dd>
        </dl>
      )}
      {s && s.checks && (
        <>
          <h4 className="checkup-h">{t("Check-up before real data")}</h4>
          <ul className="checkup">{s.checks.map((c) => {
            const [I, cls] = CHECK_ICON[c.status] || CHECK_ICON.info;
            return <li key={c.key} className={cls}><I aria-hidden="true" /><span><b>{t(c.title)}</b> <Pill kind={cls === "c-ok" ? "ok" : cls === "c-bad" ? "bad" : cls === "c-warn" ? "warn" : ""}>{t(CHECK_LABEL[c.status])}</Pill>
              <span className="small">{t(c.text, c.vars)}</span></span></li>;
          })}</ul>
        </>
      )}
    </Card>
  );
}

const ROLE_NAMES = { employee: "Employee", manager: "Manager", admin: "Admin desk", executive: "Executive", finance: "Finance", auditor: "Auditor", it: "IT admin" };
const CHECK_ICON = { ok: [LuCircleCheck, "c-ok"], warn: [LuTriangleAlert, "c-warn"], bad: [LuCircleX, "c-bad"], info: [LuInfo, "c-info"] };
const CHECK_LABEL = { ok: tm("ok"), warn: tm("to check"), bad: tm("fix before real data"), info: tm("note") };

/* Plan & usage: what this installation bought, how much of it is used, and this month's use per department. */
export function PlanCard() {
  const { data: p, loading } = useApi("/api/admin/plan");
  const meter = (label, it) => {
    const share = it.limit ? Math.min(1, it.used / it.limit) : 0;
    return (
      <div className={`meter ${it.state}`} key={label}>
        <div className="row between small"><span>{t(label)}</span><b>{it.limit ? t("{used} of {limit}", { used: num(it.used), limit: num(it.limit) }) : t("{used} · no limit", { used: num(it.used) })}</b></div>
        <div className="meter-bar" role="progressbar" aria-valuemin={0} aria-valuemax={it.limit || 0} aria-valuenow={it.used} aria-label={t(label)}><i style={{ width: `${Math.round(share * 100)}%` }} /></div>
      </div>);
  };
  return (
    <Card title={<><LuGauge /> {t("Plan & usage")}</>} sub={t("The plan this installation runs, its limits, and this month's use per department. Limits apply when people, departments or documents are added — daily work is never blocked.")}>
      {loading || !p ? <Spinner /> : (
        <>
          <div className="plan-head">
            <div><span className="muted small">{t("Plan")}</span><b className="plan-name">{t(p.name)}</b>
              {p.price_month_krw != null && <span className="muted small">{p.price_month_krw ? t("≈ {price} per month", { price: krw(p.price_month_krw) }) : t("free")}</span>}</div>
            <div>{p.ended ? <Pill kind="bad">{t("ended {date}", { date: fdate(p.ends, true) })}</Pill>
              : p.ends ? <Pill kind={p.days_left <= 7 ? "warn" : "info"}>{t("{n} days left", { n: p.days_left })}</Pill> : <Pill kind="ok">{t("no end date")}</Pill>}</div>
          </div>
          <div className="meters">{meter(tm("People"), p.items.seats)}{meter(tm("Departments"), p.items.departments)}{meter(tm("Policy documents"), p.items.documents)}</div>
          <div className="tbl-scroll">
            <table className="tbl compact usage-tbl">
              <thead><tr><th>{t("Department")}</th><th className="r">{t("People")}</th><th className="r">{t("Questions")}</th><th className="r">{t("Receipt checks")}</th>
                <th className="r">{t("Reports")}</th><th className="r">{t("AI calls")}</th><th className="r">{t("Tokens")}</th><th className="r">{t("AI cost (est.)")}</th></tr></thead>
              <tbody>{p.usage.departments.map((d) => (
                <tr key={d.department}><td>{t(d.department)}</td><td className="r">{num(d.people)}</td><td className="r">{num(d.questions)}</td><td className="r">{num(d.receipts)}</td>
                  <td className="r">{num(d.reports)}</td><td className="r">{num(d.ai_text + d.ai_vision)}</td><td className="r">{num(d.tokens)}</td><td className="r">{krw(d.ai_cost_krw)}</td></tr>))}</tbody>
              <tfoot><tr><td><b>{t("This month")}</b> <span className="muted small">{p.usage.month}</span></td><td className="r">{num(p.items.seats.used)}</td>
                <td className="r">{num(p.usage.total.questions)}</td><td className="r">{num(p.usage.total.receipts)}</td><td className="r">{num(p.usage.total.reports)}</td>
                <td className="r">{num(p.usage.total.ai_text + p.usage.total.ai_vision)}</td><td className="r">{num(p.usage.total.tokens)}</td><td className="r"><b>{krw(p.usage.total.ai_cost_krw)}</b></td></tr></tfoot>
            </table>
          </div>
          <p className="muted small">{t("AI calls in the last months: {list}. Tokens are counted by the AI provider; the cost is estimated at {a} per answer and {b} per receipt read (AI_COST_TEXT_KRW, AI_COST_VISION_KRW).", {
            list: p.usage.history.map((h) => `${h.month} ${num(h.ai_text + h.ai_vision)} (${num(h.tokens_in + h.tokens_out)} ${t("tokens")})`).join(" · "), a: krw(p.cost.text_krw), b: krw(p.cost.vision_krw) })}
            {" "}{t("Signed in this month: {n}.", { n: p.usage.active_people })}</p>
        </>
      )}
    </Card>
  );
}

/* Encrypted copies off the server (offsite.py): where they go and whether the last one arrived. */
function OffsiteLine({ o }) {
  if (!o) return null;
  const last = o.last;
  if (!o.configured) return <p className="small warn-c offsite">{o.partly ? t("Off-site copies: the settings are incomplete — BACKUP_REMOTE_URL, _BUCKET, _KEY_ID, _SECRET and BACKUP_ENCRYPTION_KEY are all needed.")
    : t("Off-site copies: not set up — backups stay on this server (BACKUP_REMOTE_*, BACKUP_ENCRYPTION_KEY).")}</p>;
  return (
    <p className="small offsite">{t("Off-site, encrypted (AES-256):")} <b>{o.target}</b>{" · "}
      {!last ? t("no copy yet") : last.ok ? <>{t("last copy")} {ago(last.at)} <Pill kind="ok">{t("uploaded")}</Pill></>
        : <><Pill kind="bad">{t("failed")}</Pill> <span className="bad-c">{last.error}</span></>}</p>);
}

export function BackupsCard({ admin }) {
  const { data: b, loading, reload } = useApi("/api/admin/backups");
  const [busy, setBusy] = useState(false);
  const now = async () => { setBusy(true); try { await api("/api/admin/backups", { method: "POST" }); reload(); toast(t("Backup written")); } catch (e) { toast(e.message, "bad"); } setBusy(false); };
  const download = (name) => downloadFile(`/api/admin/backups/${encodeURIComponent(name)}`, name).catch((e) => toast(e.message, "bad"));
  return (
    <Card title={<><LuDatabaseBackup /> {t("Backups")}</>} action={admin && <Btn size="sm" loading={busy} onClick={now}>{t("Back up now")}</Btn>}
      sub={b ? t("Daily at {h}:00, newest {k} kept · database schema v{v}", { h: String(b.hour).padStart(2, "0"), k: b.keep, v: b.schema_version }) : ""}>
      {b?.database && <p className="small db-line">{t("Database")} <b>{b.database.engine} {b.database.server}</b>{b.database.size != null && <> · {size(b.database.size)}</>}
        {b.database.tls && <> · <Pill kind="ok">{t("encrypted connection")}</Pill></>}</p>}
      {loading || !b ? <Spinner /> : !b.items.length ? <p className="muted small">{t("No backup yet — the first one is written a minute after start-up.")}</p> : (
        <>
          <p className="small">{t("Last backup")} <b>{ago(b.last.created_at)}</b> · {t("{n} copies, {s} in total", { n: b.count, s: size(b.total_size) })}</p>
          <ul className="backups">
            {b.items.slice(0, 4).map((x) => (
              <li key={x.name}><span>{fdate(x.created_at)} {x.created_at.slice(11, 16)} <Pill>{t(x.kind.startsWith("before-v") ? "before update" : x.kind)}</Pill></span>
                <span className="muted small">{size(x.size)}</span>
                {admin && b.download && <button className="icon-btn" onClick={() => download(x.name)} title={t("Download")} aria-label={t("Download")}><LuDownload /></button>}</li>))}
          </ul>
          {admin && !b.download && <p className="muted small">{t("Downloading a backup is switched off in the public demo: it would contain every visitor's data.")}</p>}
          <OffsiteLine o={b.offsite} />
          {!b.enabled && <p className="warn-c small">{t("Daily backups are switched off (BACKUPS=false).")}</p>}
        </>)}
    </Card>
  );
}

export function HttpsCard() {
  const [refresh, setRefresh] = useState(0);
  const { data: h, loading } = useApi(`/api/admin/https${refresh ? "?refresh=1&n=" + refresh : ""}`);
  const kind = h ? { ok: "ok", warn: "warn", bad: "bad", unknown: "" }[h.level] : "";
  return (
    <Card title={<><LuGlobeLock /> {t("HTTPS certificate")}</>}
      action={<button className="icon-btn" onClick={() => setRefresh((x) => x + 1)} title={t("Check again")} aria-label={t("Check again")}><LuRefreshCw /></button>}>
      {loading || !h ? <Spinner /> : !h.found ? (
        <p className="small">{t("No HTTPS certificate found next to this app — it is served over plain HTTP. See docs/DEPLOY.md §6 for the two ways to add one without a domain.")}</p>
      ) : (
        <dl className="kv">
          <dt>{t("Status")}</dt><dd><Pill kind={kind}>{t(h.level === "ok" ? "valid" : h.level === "warn" ? "renew soon" : "act now")}</Pill></dd>
          <dt>{t("Issued by")}</dt><dd>{h.issuer} {h.trusted === false && <span className="bad-c small">· {t("not trusted by browsers")}</span>}</dd>
          <dt>{t("Covers")}</dt><dd>{h.names.join(", ")} {!h.covers_public_host && <span className="bad-c small">· {t("not {host}", { host: h.public_host })}</span>}</dd>
          <dt>{t("Valid until")}</dt><dd>{fdate(h.valid_until.slice(0, 10), true)} · {t("{n} days left", { n: Math.floor(h.days_left) })}</dd>
          <dt>{t("Renewal")}</dt><dd>{h.auto_renew ? t("automatic (Caddy renews the {d}-day certificate)", { d: h.lifetime_days }) : t("by hand — set a reminder before it expires")}</dd>
        </dl>
      )}
    </Card>
  );
}

/* §9.2 exchange rates: Finance enters rates (valid from a date) or switches on the daily ECB reference rates. */
export function RatesCard({ admin }) {
  const { data, setData } = useApi("/api/admin/fx");
  const [f, setF] = useState({ currency: "EUR", valid_from: new Date().toISOString().slice(0, 10), rate: "" });
  const [busy, setBusy] = useState(false);
  const add = async () => {
    setBusy(true);
    try { const r = await api("/api/admin/fx", { method: "POST", body: f }); setData((x) => ({ ...x, rates: r.rates })); toast(t("Rate saved · {n} open line(s) repriced", { n: r.repriced })); setF({ ...f, rate: "" }); }
    catch (e) { toast(e.message, "bad"); }
    setBusy(false);
  };
  const ecb = async () => {
    setBusy(true);
    try { const r = await api("/api/admin/fx/update", { method: "POST" }); setData((x) => ({ ...x, rates: r.rates })); toast(t("ECB rates stored")); }
    catch (e) { toast(e.message, "bad"); }
    setBusy(false);
  };
  const demo = data && data.rates.some((r) => r.demo);
  return (
    <Card title={<><LuCoins /> {t("Exchange rates")}</>} pad={false}
      sub={t("KRW per 1 unit. Each expense uses the rate valid on its date (§9.2); lines not yet submitted are repriced when a rate changes.")}
      action={admin && <Btn size="sm" icon={LuRefreshCw} loading={busy} onClick={ecb}>{t("Get ECB rates")}</Btn>}>
      {!data ? <div className="card-b"><Spinner /></div> : (
        <>
          {demo && <p className="card-b warn-c small">{t("Some rates are demo reference rates, not market data. Enter Finance's rates below, or set FX_AUTO=true for the daily ECB reference rates.")}</p>}
          <div className="tbl-scroll rates-scroll">
            <table className="tbl compact">
              <thead><tr><th>{t("Currency")}</th><th className="r">{t("KRW per unit")}</th><th>{t("Valid from")}</th><th>{t("Source")}</th></tr></thead>
              <tbody>{data.rates.map((r) => (
                <tr key={r.currency}><td><b>{r.currency}</b> <span className="muted small">{t(r.name)}</span></td><td className="r">{Number(r.rate).toLocaleString("en-US", { maximumFractionDigits: 4 })}</td>
                  <td className="muted small">{r.valid_from === "2000-01-01" ? "—" : fdate(r.valid_from, true)}</td><td className="small muted">{r.demo ? <Pill kind="warn">{t("demo rate")}</Pill> : t(r.source)}</td></tr>))}</tbody>
            </table>
          </div>
          {admin && (
            <div className="card-b row gap wrap rate-form">
              <Field label={t("Currency")}><input value={f.currency} maxLength={3} onChange={(e) => setF({ ...f, currency: e.target.value.toUpperCase() })} /></Field>
              <Field label={t("Valid from")}><input type="date" value={f.valid_from} onChange={(e) => setF({ ...f, valid_from: e.target.value })} /></Field>
              <Field label={t("KRW per unit")}><input type="number" step="any" min="0" value={f.rate} onChange={(e) => setF({ ...f, rate: e.target.value })} /></Field>
              <Btn size="sm" kind="primary" loading={busy} disabled={!f.rate} onClick={add}>{t("Save rate")}</Btn>
            </div>)}
        </>)}
    </Card>
  );
}

export function NotificationsCard({ admin }) {
  const { data, reload } = useApi("/api/admin/notifications");
  const test = async () => { try { const r = await api("/api/admin/notifications/test", { method: "POST" }); toast(t("Test notification: {s}", { s: t(r.status || "—") })); reload(); } catch (e) { toast(e.message, "bad"); } };
  const kind = { sent: "ok", failed: "bad", queued: "info" };
  return (
    <Card title={<><LuMail /> {t("Notifications")}</>} action={admin && <Btn size="sm" onClick={test}>{t("Send a test")}</Btn>}
      sub={data ? (data.smtp ? t("E-mail through {host} from {from}", { host: data.host, from: data.from }) : t("In the app only — set SMTP_HOST and SMTP_FROM in .env to e-mail them too.")) : ""}>
      {!data ? <Spinner /> : !data.recent.length ? <p className="muted small">{t("No notifications yet.")}</p> : (
        <ul className="backups">{data.recent.map((n) => (
          <li key={n.id}><span><b>{n.user}</b> · {n.subject}</span><Pill kind={kind[n.status] || ""}>{t(n.status)}</Pill></li>))}</ul>
      )}
    </Card>
  );
}

const JOB = { backup: "Database backup", approvals: "Approval reminders & escalation (§3.1)", exchange_rates: "ECB exchange rates (§9.2)",
  advances: "Unsettled travel advances (§14.4)", retention: "Delete data past its retention period", email_retry: "Retry failed e-mails",
  demo_reset: "Restore the demo data (public demo)", demo_uploads: "Remove visitors' uploads after 2 h (public demo)",
  demo_sandboxes: "Remove visitors' own demo copies after 12 h (public demo)",
  health: "Health checks and alerts", mail_receipts: "Read receipts forwarded by e-mail" };

/* §1.3: business days skip Korean public holidays — the approval clock, card checks and payday use this calendar. */
function HolidayLine() {
  const { data: h } = useApi("/api/admin/holidays");
  if (!h) return null;
  const next = h.upcoming.slice(0, 3);
  return (
    <div className="card-b small hol-line">
      <LuCalendarDays /> <span>{t("Business days skip Korean public holidays ({a}–{b})", { a: h.covered[0], b: h.last_year })}
        {next.length ? <> · {t("Next: {list}", { list: next.map((x) => `${fdate(x.date)} ${t(x.name)}`).join(getLang() === "zh" ? "、" : ", ") })}</> : null}
        {h.extra.length ? <> · {t("{n} extra days from HOLIDAYS_EXTRA", { n: h.extra.length })}</> : null}</span>
      {h.ends_soon && <Pill kind="warn">{t("Add next year's holidays (HOLIDAYS_EXTRA)")}</Pill>}
    </div>
  );
}

export function JobsCard({ admin }) {
  const { data, setData } = useApi("/api/admin/jobs");
  const [busy, setBusy] = useState(null);
  const run = async (n) => { setBusy(n); try { const r = await api(`/api/admin/jobs/${n}`, { method: "POST" }); setData(r.jobs); toast(r.ok ? t("Done") : r.error, r.ok ? "ok" : "bad"); } catch (e) { toast(e.message, "bad"); } setBusy(null); };
  return (
    <Card title={<><LuTimer /> {t("Scheduled jobs")}</>} sub={t("Run inside the app — no cron needed")} pad={false}>
      {!data ? <div className="card-b"><Spinner /></div> : (
        <table className="tbl compact">
          <tbody>{data.map((j) => (
            <tr key={j.name} className={j.enabled ? "" : "dim"}>
              <td><b>{t(JOB[j.name] || j.name)}</b><div className="muted small">{j.every === "minutes" ? t("every {n} minutes", { n: j.minutes || 10 }) : j.every === "hourly" ? t("every hour") : t("daily at {h}:00", { h: String(j.hour).padStart(2, "0") })}{j.enabled ? "" : ` · ${t("off")}`}</div></td>
              <td className="small">{j.last_run ? <>{ago(j.last_run)} {j.ok === false ? <Pill kind="bad">{t("failed")}</Pill> : null}</> : <span className="muted">{t("not run yet")}</span>}</td>
              <td className="r">{admin && j.enabled && <button className="icon-btn" title={t("Run now")} aria-label={t("Run now")} disabled={busy === j.name} onClick={() => run(j.name)}><LuPlay /></button>}</td>
            </tr>))}</tbody>
        </table>
      )}
      <HolidayLine />
    </Card>
  );
}

/* Policy limits as data: what the rules check, next to the number in the active policy text. A new policy version that
   changes an amount shows up here as "differs" until the Admin applies it (or keeps the rule on purpose). */
const LIMIT_STATUS = { ok: ["ok", "matches the policy"], mismatch: ["warn", "differs from the policy"], not_found: ["", "not found in the policy text"] };
export function LimitsCard({ admin }) {
  const { refresh } = useApp();
  const { data, setData, loading } = useApi("/api/admin/limits");
  const [edit, setEdit] = useState({});
  const [busy, setBusy] = useState(false);
  const items = (data && data.items) || [];
  const off = items.filter((x) => x.status === "mismatch");
  const send = async (body, msg) => {
    setBusy(true);
    try { const r = await api("/api/admin/limits", { method: "PUT", body }); setData(r); setEdit({}); refresh(); toast(msg); } catch (e) { toast(e.message, "bad"); }
    setBusy(false);
  };
  const shown = (x, v) => (x.unit === "%" ? `${v}%` : `${num(v)} ${x.unit}`);
  return (
    <Card title={<><LuScale /> {t("Policy limits")}</>} pad={false}
      sub={t("The amounts the rules check, read against the policy text the AI answers from — so the two never disagree")}
      action={admin && off.length > 0 && <Btn size="sm" kind="primary" loading={busy} onClick={() => send({ from_policy: off.map((x) => x.key) }, t("Rules now use the policy's amounts"))}>{t("Use the policy's amounts ({n})", { n: off.length })}</Btn>}>
      {loading && !data ? <div className="card-b"><Spinner /></div> : (
        <table className="tbl compact limits">
          <thead><tr><th>{t("Limit")}</th><th className="r">{t("Rules check")}</th><th className="r">{t("Policy text says")}</th><th>{t("Status")}</th></tr></thead>
          <tbody>
            {items.map((x) => {
              const [kind, label] = LIMIT_STATUS[x.status];
              return (
                <tr key={x.key} className={x.status === "mismatch" ? "warn-row" : ""}>
                  <td>{t(x.label)} <span className="muted small">{x.ref}</span></td>
                  <td className="r">{admin ? (
                    <input className="lim-in" type="number" min="0" value={edit[x.key] ?? x.value} aria-label={t(x.label)}
                      onChange={(e) => setEdit((m) => ({ ...m, [x.key]: e.target.value }))} />) : shown(x, x.value)}
                    {admin && <span className="muted small"> {x.unit}</span>}</td>
                  <td className="r">{x.policy_value === null ? "—" : shown(x, x.policy_value)}</td>
                  <td><Pill kind={kind}>{t(label)}</Pill>
                    {admin && x.status === "mismatch" && <button className="link small" onClick={() => send({ from_policy: [x.key] }, t("Rules now use the policy's amounts"))}>{t("use policy")}</button>}</td>
                </tr>
              );
            })}
          </tbody>
        </table>)}
      {admin && Object.keys(edit).length > 0 && (
        <div className="card-b row gap"><Btn kind="primary" size="sm" loading={busy} onClick={() => send({ values: edit }, t("Policy limits saved"))}>{t("Save limits")}</Btn>
          <Btn size="sm" onClick={() => setEdit({})}>{t("Cancel")}</Btn>
          <span className="muted small">{t("Change the policy text too, or the check will show the difference.")}</span></div>)}
    </Card>
  );
}
