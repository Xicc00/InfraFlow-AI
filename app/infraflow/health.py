"""Health checks and alerts: what would make the service fail soon, checked every 10 minutes by the scheduler.

When a check changes state (ok → problem, or back), the Admins get a notification (bell + e-mail) and, with ALERT_WEBHOOK_URL,
a message goes to Slack, Microsoft Teams or any JSON endpoint (PagerDuty / Opsgenie relays, a Discord-compatible hook).
External uptime monitors read GET /api/health?detail=1 with the header X-Health-Token: HEALTH_TOKEN.

| check   | problem when                                                                   |
| db      | the database does not answer, or takes more than 2 s                          |
| disk    | less than ALERT_DISK_FREE_PCT (10 %) free in the data folder                  |
| backup  | backups are on and the last one is older than 30 h                            |
| offsite | off-site copies are set up and the last upload failed or is older than 30 h   |
| cert    | the HTTPS certificate expires in under 14 days (and does not renew itself)    |
| jobs    | a scheduled job failed on its last run                                        |
| ai      | in the last hour at least half of 5 or more questions fell back to quotes     |
| audit   | the audit log's hash chain is broken                                          |
| files   | receipt files are kept in a bucket (FILES_STORAGE=s3) and it cannot be listed  |
"""
import datetime as dt
import json
import logging
import shutil
import time
import urllib.request

from . import backup, config, db

log = logging.getLogger("infraflow.health")

TEXTS = {   # key: (title, problem text) — fixed texts with {placeholders}, translated like every other message
    "db": ("Database", "The database answers slowly or not at all ({detail})."),
    "disk": ("Disk space", "Only {pct}% of the disk is free in the data folder ({free} GB)."),
    "backup": ("Backups", "The last backup is {hours} h old."),
    "offsite": ("Off-site backups", "The last off-site copy failed or is older than 30 h ({detail})."),
    "cert": ("HTTPS certificate", "The HTTPS certificate expires in {days} days."),
    "jobs": ("Scheduled jobs", "Failed on the last run: {detail}."),
    "ai": ("AI answers", "{n} of {total} questions in the last hour fell back to policy quotes: check the AI provider."),
    "audit": ("Audit log", "The audit log's hash chain is broken at entry #{id}."),
    "redis": ("Redis", "Redis (shared counters, cooldowns, scheduler lease) does not answer ({detail})."),
    "files": ("Receipt files", "The bucket for receipt files does not answer ({detail})."),
}


def _item(key, ok, **vals):
    return {"key": key, "ok": ok, "title": TEXTS[key][0], "text": "" if ok else TEXTS[key][1], "vars": vals}


def checks(with_audit=False):
    out = []
    t0 = time.monotonic()
    try:
        db.val("SELECT 1 AS x")
        ms = round((time.monotonic() - t0) * 1000)
        out.append(_item("db", ms < 2000, detail=f"{ms} ms"))
    except Exception as e:  # noqa: BLE001
        out.append(_item("db", False, detail=type(e).__name__))
        return out
    if config.REDIS_URL:
        from . import shared
        try:
            ok = shared.redis().cmd("PING") == "PONG"
            out.append(_item("redis", ok, detail="PONG" if ok else "no answer"))
        except Exception as e:  # noqa: BLE001
            out.append(_item("redis", False, detail=type(e).__name__))
    from . import storage
    if storage.backend() == "s3":
        try:
            next(iter(storage.listing()), None)
            out.append(_item("files", True, detail="ok"))
        except storage.StorageError as e:
            out.append(_item("files", False, detail=str(e)[:120]))
    du = shutil.disk_usage(config.DATA_DIR)
    pct = round(du.free * 100 / du.total, 1)
    out.append(_item("disk", pct >= config.ALERT_DISK_FREE_PCT, pct=pct, free=round(du.free / 1e9, 1)))
    from . import jobs
    if config.BACKUPS:
        last = (backup.status().get("last") or {}).get("created_at")
        age = (db.now() - dt.datetime.fromisoformat(last.replace("Z", ""))).total_seconds() / 3600 if last else None
        first = last is None and not jobs.state().get("backup")          # a new install: the first nightly backup is still to come
        out.append(_item("backup", first or (age is not None and age <= 30), hours=round(age) if age is not None else "—"))
    from . import offsite
    off = offsite.status()
    if off["configured"]:
        last = off["last"] or {}
        age = (db.now() - dt.datetime.fromisoformat(last["at"])).total_seconds() / 3600 if last.get("at") else None
        out.append(_item("offsite", bool(last.get("ok")) and age is not None and age <= 30,
                         detail=last.get("error") or (f"{round(age)} h" if age is not None else "none yet")))
    if config.HTTPS_MODE in ("ip-cert", "domain", "auto-ip"):
        from . import tlsinfo
        c = tlsinfo.status()
        if c.get("found"):
            out.append(_item("cert", c["days_left"] >= 14 or c.get("auto_renew"), days=round(c["days_left"])))
    failed = [j["name"] for j in jobs.status() if j.get("enabled") and j.get("ok") is False]
    out.append(_item("jobs", not failed, detail=", ".join(failed)))
    since = (db.now() - dt.timedelta(hours=1)).isoformat(timespec="seconds")
    q = db.q1("SELECT COUNT(*) AS total, SUM(CASE WHEN provider='fallback' THEN 1 ELSE 0 END) AS n FROM questions WHERE created_at >= ?", since)
    total, n = int(q["total"] or 0), int(q["n"] or 0)
    out.append(_item("ai", not (total >= 5 and n * 2 >= total), n=n, total=total))
    if with_audit:
        v = db.verify_audit()
        out.append(_item("audit", v["ok"], id=v.get("broken_at") or "—"))
    return out


def _webhook_payload(url, problems, recovered):
    lines = [f"⚠️ {p['title']}: {p['text'].format(**p['vars'])}" for p in problems] + [f"✅ {p['title']}: back to normal" for p in recovered]
    head = f"InfraFlow AI · {config.APP_URL or config.PUBLIC_HOST or 'server'}"
    text = head + "\n" + "\n".join(lines)
    kind = config.ALERT_WEBHOOK_KIND or ("slack" if "hooks.slack.com" in url else "teams" if ("webhook.office.com" in url or "logic.azure.com" in url)
                                         else "discord" if "discord.com/api/webhooks" in url else "json")
    if kind == "slack":
        return {"text": text}
    if kind == "discord":
        return {"content": text[:1900]}
    if kind == "teams":         # Teams workflow (Power Automate) webhooks take an Adaptive Card message
        return {"type": "message", "attachments": [{"contentType": "application/vnd.microsoft.card.adaptive", "content": {
            "type": "AdaptiveCard", "version": "1.4", "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
            "body": [{"type": "TextBlock", "weight": "Bolder", "text": head}] + [{"type": "TextBlock", "wrap": True, "text": x} for x in lines]}}]}
    return {"service": "infraflow-ai", "host": config.APP_URL or config.PUBLIC_HOST, "at": db.now_s(),
            "problems": [{"check": p["key"], "title": p["title"], "text": p["text"].format(**p["vars"])} for p in problems],
            "recovered": [p["key"] for p in recovered], "text": text}


def post_webhook(url, payload):
    req = urllib.request.Request(url, data=json.dumps(payload, ensure_ascii=False).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "User-Agent": f"InfraFlow-AI/{config.VERSION}"})
    with urllib.request.urlopen(req, timeout=10) as r:
        return r.status


def run(now=None):
    """The scheduled job: check, compare with the last state, alert on every change. Returns a short summary."""
    items = checks(with_audit=True)
    from . import shared
    shared.sweep()                                         # expired counters and cooldowns of the database-backed shared state
    prev = db.get_setting("health_state", {}) or {}
    state = {i["key"]: i["ok"] for i in items}
    problems = [i for i in items if not i["ok"] and prev.get(i["key"], True)]
    recovered = [i for i in items if i["ok"] and prev.get(i["key"]) is False]
    db.set_setting("health_state", state)
    sent = {"webhook": None, "admins": 0}
    if problems or recovered:
        if config.ALERT_WEBHOOK_URL:
            try:
                sent["webhook"] = post_webhook(config.ALERT_WEBHOOK_URL, _webhook_payload(config.ALERT_WEBHOOK_URL, problems, recovered))
            except Exception as e:  # noqa: BLE001
                log.warning("alert webhook failed: %s", e)
                sent["webhook"] = f"failed: {type(e).__name__}"
        from . import notify
        from . import auth
        roles = auth.it_roles()
        for a in db.q(f"SELECT id FROM users WHERE role IN ({','.join('?' * len(roles))}) AND active=1", *roles):
            for p in problems:
                notify.send(a["id"], "system_alert", link="/settings", check=p["title"], detail=p["text"].format(**p["vars"]))
            sent["admins"] += 1
        db.audit(None, "health_alert", "system", detail={"problems": [p["key"] for p in problems], "recovered": [p["key"] for p in recovered]})
    return {"problems": [i["key"] for i in items if not i["ok"]], "alerted": [p["key"] for p in problems],
            "recovered": [p["key"] for p in recovered], "sent": sent}
