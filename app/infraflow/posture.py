"""Security check-up (Settings → Security): what this installation still has to fix before real data goes in.

Each check is ok / warn / bad / info with one sentence and, where it applies, the setting that fixes it. The sentences
are fixed texts with {placeholders}, so the web app shows them in English, Korean and Chinese (tests/i18n_test.py).
"""
import datetime as dt

from . import backup, config, db, plan

TEXTS = {
    "https": ("HTTPS", "Sign-ins and receipts travel encrypted.", "This server is reached over plain HTTP: passwords and receipts can be read on the way. Set HTTPS_MODE in .env (docs/DEPLOY.md §6)."),
    "demo": ("Demo mode", "Demo mode is off: only real accounts can sign in.", "Demo mode is on: one-click demo accounts with a published password can sign in. For real data set DEMO_MODE=false and SEED_DEMO=false."),
    "secret": ("Signing key", "SECRET_KEY is set in .env.", "SECRET_KEY is not in .env; a random key in the data folder is used. Keep that folder in the backups, or sessions end when it is lost."),
    "mfa": ("Two-step sign-in", "{on} of {total} Admins, IT administrators and executives use two-step sign-in.",
            "{on} of {total} Admins, IT administrators and executives use two-step sign-in. Ask the others to turn it on under My account (REQUIRE_2FA=admin,it,executive makes it compulsory)."),
    "admin_password": ("First admin password", "No admin password is kept in .env.", "ADMIN_PASSWORD is still in .env. Sign in, change the password under My account, then remove it from .env."),
    "backups": ("Backups", "The last backup is {hours} h old.", "No backup in the last 30 hours. Check BACKUPS=true and Security & operations → Backups, and copy backups off the server regularly."),
    "offsite": ("Off-site backups", "An encrypted copy went to {target} {hours} h ago.", "Backups stay on this server only: a lost disk or server takes them along. Set BACKUP_REMOTE_* and BACKUP_ENCRYPTION_KEY (docs/DEPLOY.md, Backups)."),
    "smtp": ("E-mail", "Notification e-mails are sent encrypted ({mode}).", "Notification e-mails are sent without encryption (SMTP_SECURITY=none). Use starttls or ssl."),
    "assistant": ("Assistant artwork", "The assistant uses the plain button (no third-party artwork).", "The assistant's animations are licensed for non-commercial use only (CC BY-NC-SA 4.0). Set ASSISTANT_CHARACTER=simple for a paying customer."),
    "plan": ("Plan", "{name}: within its limits.", "{name}: a limit is reached or the plan has ended — see Plan & usage."),
    "audit": ("Audit log", "{rows} entries, hash chain intact; changes and deletions are refused by the database.",
              "The audit log's hash chain is broken at entry #{id}, or the database refuses the append-only guard ({error}). Compare with an off-site backup."),
    "cohost": ("Server shared", "This server runs InfraFlow only.",
               "This server also serves {sites}. A customer's data should be on a server of its own (or move the other websites elsewhere)."),
    "workers": ("Workers", "{n} worker process(es); limits, cooldowns and the scheduler are shared through {backend}.",
                "{n} worker processes but the shared state is {backend}: set REDIS_URL or SHARED_STATE=db."),
    "files": ("Receipt files", "Receipt files are kept on this server's data volume.",
              "Several app servers keep receipt files on their own disks: set FILES_STORAGE=s3 so every server sees the same files."),
    "files_s3": ("Receipt files", "Receipt files are kept in the bucket {target}.",
                 "FILES_STORAGE=s3 is set but the bucket settings are incomplete (URL, bucket, key ID, secret)."),
    "files_s3e": ("Receipt files", "Receipt files are kept in the bucket {target}, encrypted (AES-256-GCM) before they leave the server.",
                  "FILES_STORAGE=s3 is set but the bucket settings are incomplete (URL, bucket, key ID, secret)."),
    "license": ("Licence", "Licensed to {customer} until {date}.",
                "The licence key is not valid ({error}). Daily work continues; adding people, departments or documents waits for a new LICENSE_KEY."),
    "tenant": ("Your company's data", "Your company's data is kept in a database and folder of its own on this service.",
               "Several companies run on this server but BASE_DOMAIN is not set."),
    "requests": ("Request limits", "{user} requests per minute per person, {addr} per public address; sign-ins and AI calls have their own limits.", "Request limits are switched off (API_RATE_PER_MIN=0)."),
}
LABELS = {"ok": "ok", "warn": "to check", "bad": "fix before real data", "info": "note"}


def _item(key, status, **vars):
    title, good, other = TEXTS[key]
    return {"key": key, "status": status, "title": title, "text": good if status == "ok" else other, "vars": vars}


def checklist(request=None):
    out = []
    https = (request is not None and request.url.scheme == "https") or config.HTTPS_MODE in ("domain", "auto-ip", "ip-cert") \
        or config.APP_URL.startswith("https://")
    out.append(_item("https", "ok" if https else "bad"))
    out.append(_item("demo", "warn" if config.DEMO_MODE else "ok"))
    out.append(_item("secret", "ok" if config.env("SECRET_KEY") not in ("", *config.PLACEHOLDER_SECRETS) and len(config.env("SECRET_KEY")) >= 24 else "info"))
    leaders = db.q("SELECT totp_enabled, email FROM users WHERE active=1 AND role IN ('admin','it','executive')")
    real = [u for u in leaders if not (config.DEMO_MODE and u["email"].endswith("@infraflow.demo"))]
    on = sum(1 for u in real if u["totp_enabled"])
    out.append(_item("mfa", "ok" if real and on == len(real) else ("info" if config.DEMO_MODE else "warn"), on=on, total=len(real)))
    if config.ADMIN_PASSWORD:
        out.append(_item("admin_password", "warn"))
    st = backup.status()
    last = st["last"]["created_at"] if st["last"] else None
    age = (db.now() - dt.datetime.fromisoformat(last.replace("Z", ""))).total_seconds() / 3600 if last else None
    out.append(_item("backups", "ok" if st["enabled"] and age is not None and age <= 30 else "warn", hours=round(age) if age is not None else "—"))
    from . import offsite
    off = offsite.status()
    last_off = off["last"] or {}
    off_age = ((db.now() - dt.datetime.fromisoformat(last_off["at"])).total_seconds() / 3600) if last_off.get("ok") and last_off.get("at") else None
    out.append(_item("offsite", "ok" if off["configured"] and off_age is not None and off_age <= 30 else ("info" if config.DEMO_MODE else "warn"),
                     target=off["target"] or "—", hours=round(off_age) if off_age is not None else "—"))
    if config.SMTP_HOST:
        out.append(_item("smtp", "bad" if config.SMTP_SECURITY == "none" else "ok", mode=config.SMTP_SECURITY))
    out.append(_item("assistant", "ok" if config.ASSISTANT_CHARACTER != "flower" else ("info" if config.DEMO_MODE else "bad")))
    from . import license, tenancy
    lic = license.current()
    if lic["key"]:
        out.append(_item("license", "ok" if lic["ok"] else "bad", customer=lic["payload"].get("customer") or "—",
                         date=lic["payload"].get("expires") or "—", error=lic["error"] or "—"))
    if tenancy.multi():
        out.append(_item("tenant", "info" if config.BASE_DOMAIN else "bad"))
    ps = plan.status()
    out.append(_item("plan", "warn" if ps["ended"] or any(v["state"] == "over" for v in ps["items"].values()) else "ok", name=ps["name"]))
    out.append(_item("requests", "ok" if config.API_RATE_PER_MIN > 0 else "warn", user=config.API_RATE_PER_MIN, addr=config.API_RATE_ANON_PER_MIN))
    v, guard = db.verify_audit(), db.audit_guard_state()
    out.append(_item("audit", "ok" if v["ok"] and guard["on"] else ("bad" if not v["ok"] else "warn"),
                     rows=v["rows"], id=v.get("broken_at") or "—", error=guard["error"] or "—"))
    from . import shared
    b = shared.backend()
    out.append(_item("workers", "ok" if config.WORKERS == 1 or b != "memory" else "bad", n=config.WORKERS,
                     backend={"memory": "memory (one process)", "db": "the database", "redis": "Redis"}[b]))
    from . import storage
    st = storage.status()
    if st["backend"] == "s3":
        out.append(_item("files_s3e" if st["encrypted"] else "files_s3", "ok" if st["ready"] else "bad", target=st["target"]))
    else:   # the shared state set up without several workers here: several app servers
        several = config.SHARED_STATE == "db" or bool(config.REDIS_URL and config.WORKERS == 1)
        out.append(_item("files", "warn" if several else "ok"))
    sites = other_sites()
    out.append(_item("cohost", "ok" if not sites else ("info" if config.DEMO_MODE else "warn"), sites=", ".join(sites)))
    return out


def other_sites() -> list:
    """Domains in deploy/sites/*.caddy (deploy/add-site.sh), mounted read-only at SITES_DIR."""
    import pathlib
    import re
    d = pathlib.Path(config.SITES_DIR)
    out = []
    try:
        for f in sorted(d.glob("*.caddy")):
            m = re.search(r"^\s*([a-z0-9.-]+\.[a-z]{2,})(?:[\s,{])", f.read_text(errors="replace"), re.M)
            out.append(m.group(1) if m else f.stem)
    except OSError:
        pass
    return out
