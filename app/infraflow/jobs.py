"""Scheduled jobs — run inside the app (no cron needed), by one process only (file lock on the data volume).

| job            | when                         | what                                                                 |
| backup         | daily at BACKUP_HOUR         | consistent copy of the database (backup.py)                          |
| approvals      | hourly                       | §3.1 reminders and escalation after 3 business days, end of absences |
| exchange_rates | daily at 01:00 (FX_AUTO)     | ECB reference rates of the previous working day (fx.py)              |
| advances       | daily at 09:00               | §14.4 advances not settled 30 days after the trip                    |
| retention      | daily at 04:00               | delete data past its retention period (privacy.py)                   |
| email_retry    | hourly                       | send failed e-mails again                                            |
| demo_reset     | daily at DEMO_RESET_HOUR     | public demo only: back to the demo data every night                  |
| demo_uploads   | hourly                       | public demo only: documents visitors uploaded are removed after 2 h  |
| demo_sandboxes | hourly                       | public demo only: visitors' own copies removed after DEMO_SANDBOX_HOURS |
| health         | every 10 minutes             | health checks; alerts the Admins and ALERT_WEBHOOK_URL on a change   |
"""
import asyncio
import datetime as dt
import logging
import threading

from . import backup, config, db, finance, fx, health, mailin, notify, privacy, sandbox, seed, services, tenancy

log = logging.getLogger("infraflow.jobs")
_run_lock = threading.Lock()


def _approvals():
    services.end_expired_absences()
    return services.escalate_overdue()


def _rates():
    out = fx.update_from_ecb()
    out["repriced_lines"] = fx.reprice_open_expenses()
    return out


def _demo_uploads():
    """Public demo: a visitor's uploaded document answers questions for everyone, so it is removed after two hours."""
    cutoff = (db.now() - dt.timedelta(hours=2)).isoformat(timespec="seconds")
    old = db.q("SELECT id, title FROM documents WHERE kind='upload' AND created_at<?", cutoff)
    for d in old:
        db.ex("DELETE FROM chunks WHERE doc_id=?", d["id"])
        db.ex("DELETE FROM documents WHERE id=?", d["id"])
    return {"removed": [d["title"] for d in old]}


def _demo_reset():
    with db.named_lock("demo-template"):             # visitors' copies are made from this database: not half-way through
        seed.reset()
    return {"reset": True}


JOBS = {
    "backup": {"every": "daily", "hour": config.BACKUP_HOUR, "fn": lambda: backup.create("daily")["name"], "on": lambda: config.BACKUPS},
    "approvals": {"every": "hourly", "fn": _approvals, "on": lambda: True},
    "exchange_rates": {"every": "daily", "hour": 1, "fn": _rates, "on": lambda: config.FX_AUTO},
    "advances": {"every": "daily", "hour": 9, "fn": finance.flag_overdue_advances, "on": lambda: True},
    "retention": {"every": "daily", "hour": 4, "fn": privacy.retention, "on": lambda: True},
    "email_retry": {"every": "hourly", "fn": notify.retry_failed, "on": notify.smtp_ready},
    "demo_reset": {"every": "daily", "hour": max(config.DEMO_RESET_HOUR, 0), "fn": _demo_reset, "first": "skip",
                   "on": lambda: config.DEMO_MODE and config.DEMO_RESET_HOUR >= 0},
    "demo_uploads": {"every": "hourly", "fn": _demo_uploads, "on": lambda: config.DEMO_MODE},
    "demo_sandboxes": {"every": "hourly", "fn": sandbox.sweep, "on": sandbox.enabled},
    "health": {"every": "minutes", "minutes": 10, "fn": health.run, "on": lambda: True},
    "mail_receipts": {"every": "minutes", "minutes": config.MAIL_POLL_MINUTES, "fn": lambda: mailin.poll(), "on": mailin.configured},
}


def state():
    return db.get_setting("jobs", {}) or {}


def due(name, now):
    j, last = JOBS[name], state().get(name, {}).get("last_run")
    if not j["on"]():
        return False
    if not last:
        if j.get("first") == "skip":           # e.g. the nightly demo reset: not straight after the very first start
            st = state()
            st[name] = {"last_run": db.now_s(), "ok": True, "result": "scheduled"}
            db.set_setting("jobs", st)
            return False
        return j["every"] in ("hourly", "minutes") or now.hour >= j["hour"]
    last = dt.datetime.fromisoformat(last)
    if j["every"] == "minutes":
        return (now - last).total_seconds() >= j["minutes"] * 60
    if j["every"] == "hourly":
        return (now - last).total_seconds() >= 3600
    return last.date() < now.date() and now.hour >= j["hour"]


def run(name):
    """Run one job now and record the result (also used by Settings → Scheduled jobs → Run now)."""
    with _run_lock:
        st = state()
        try:
            result = JOBS[name]["fn"]()
            st[name] = {"last_run": db.now_s(), "ok": True, "result": result}
        except Exception as e:  # keep the app running; Settings shows the error
            log.exception("job %s failed", name)
            st[name] = {"last_run": db.now_s(), "ok": False, "error": str(e)[:300]}
        db.set_setting("jobs", st)
        return st[name]


def status():
    st = state()
    return [{"name": n, "every": j["every"], "hour": j.get("hour"), "minutes": j.get("minutes"), "enabled": bool(j["on"]()), **st.get(n, {})}
            for n, j in JOBS.items()]


async def scheduler(first_delay=None):
    """One process per server takes the file lock; across servers (one MySQL or Redis) the lease decides which one runs
    the jobs, renewed every minute — if that process stops, another takes over within 3 minutes."""
    if not backup.take_lock():
        return
    await asyncio.sleep(config.SCHEDULER_DELAY if first_delay is None else first_delay)
    from . import shared
    while True:
        try:
            leader = await asyncio.to_thread(shared.lease, "scheduler", 180)
        except Exception:  # noqa: BLE001
            log.exception("scheduler lease")
            leader = False
        if not leader:
            await asyncio.sleep(60)
            continue
        now = db.now()
        if tenancy.multi():
            await _each_company(now)
        else:
            await _due_jobs(now)
        await asyncio.sleep(60)


async def _due_jobs(now):
    for name in JOBS:
        try:
            if due(name, now):
                await asyncio.to_thread(run, name)
        except Exception:
            log.exception("scheduler: %s", name)


async def _each_company(now):
    """Several companies: the billing job once a day (the control database), then each company's own jobs in its own database."""
    from . import billing, control, shared
    try:
        if now.hour >= config.BILLING_HOUR and await asyncio.to_thread(shared.add, f"job:billing:{now.date().isoformat()}", 2 * 86400):
            log.info("billing: %s", await asyncio.to_thread(billing.daily))
    except Exception:
        log.exception("scheduler: billing")
    for row in await asyncio.to_thread(control.tenants, ("trial", "active", "past_due", "suspended")):
        try:
            t = await asyncio.to_thread(control.open_tenant, row["slug"], row)
            with tenancy.use(t):
                await _due_jobs(now)
        except Exception:
            log.exception("scheduler: company %s", row["slug"])
