import { t } from "../../i18n.js";
import { useState } from "react";
import { LuShield, LuDatabaseBackup, LuDownload, LuGlobeLock, LuRefreshCw } from "react-icons/lu";
import { ago, api, fdate, getToken, toast, useApi } from "../../lib.jsx";
import { Btn, Card, Pill, Spinner } from "../../ui.jsx";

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
        </dl>
      )}
    </Card>
  );
}

export function BackupsCard({ admin }) {
  const { data: b, loading, reload } = useApi("/api/admin/backups");
  const [busy, setBusy] = useState(false);
  const now = async () => { setBusy(true); try { await api("/api/admin/backups", { method: "POST" }); reload(); toast(t("Backup written")); } catch (e) { toast(e.message, "bad"); } setBusy(false); };
  const download = async (name) => {
    try {
      const r = await fetch(`/api/admin/backups/${encodeURIComponent(name)}`, { headers: { Authorization: `Bearer ${getToken()}` } });
      if (!r.ok) throw new Error(t("Download failed ({code})", { code: r.status }));
      const url = URL.createObjectURL(await r.blob());
      const a = Object.assign(document.createElement("a"), { href: url, download: name });
      document.body.appendChild(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(url), 2000);
    } catch (e) { toast(e.message, "bad"); }
  };
  return (
    <Card title={<><LuDatabaseBackup /> {t("Backups")}</>} action={admin && <Btn size="sm" loading={busy} onClick={now}>{t("Back up now")}</Btn>}
      sub={b ? t("Daily at {h}:00, newest {k} kept · database schema v{v}", { h: String(b.hour).padStart(2, "0"), k: b.keep, v: b.schema_version }) : ""}>
      {loading || !b ? <Spinner /> : !b.items.length ? <p className="muted small">{t("No backup yet — the first one is written a minute after start-up.")}</p> : (
        <>
          <p className="small">{t("Last backup")} <b>{ago(b.last.created_at)}</b> · {t("{n} copies, {s} in total", { n: b.count, s: size(b.total_size) })}</p>
          <ul className="backups">
            {b.items.slice(0, 4).map((x) => (
              <li key={x.name}><span>{fdate(x.created_at)} {x.created_at.slice(11, 16)} <Pill>{t(x.kind.startsWith("before-v") ? "before update" : x.kind)}</Pill></span>
                <span className="muted small">{size(x.size)}</span>
                {admin && <button className="icon-btn" onClick={() => download(x.name)} title={t("Download")} aria-label={t("Download")}><LuDownload /></button>}</li>))}
          </ul>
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
