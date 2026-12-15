"""⑥ Settings: AI engine, people (add, deactivate, reset password), departments, security, backups, HTTPS, audit log."""
import datetime as dt
import re
import secrets
import time

from starlette.concurrency import run_in_threadpool
from starlette.responses import FileResponse

from .. import ai, auth, backup, config, db, fx, holidays, jobs, limits, notify, plan, posture, rules, seed, shared, tenancy, tlsinfo
from ..config import DEMO_MODE
from .common import HTTPError, api, body, pid, must, no_demo, R

PROTECTED_DEMO = {seed.EMAIL.format(k) for k, _ in seed.DEMO_LOGINS}    # the one-click demo accounts stay usable


def seeded_demo_user(u) -> bool:
    """Every person of the demo company (not only the one-click accounts): in the public demo nobody may deactivate them
    or change their role — the approval routes and the story of the pilot depend on them."""
    return config.DEMO_LOCKS and (u.get("email") or "").endswith("@infraflow.demo")


@api(*auth.READ_ALL)
async def admin_ai(request, user):
    return {**ai.status(), "limits": {"user_hourly": config.AI_USER_HOURLY_LIMIT, "daily": config.AI_DAILY_LIMIT}, "demo_mode": DEMO_MODE,
            "demo_locks": config.DEMO_LOCKS}


@api(auth.IT)
async def admin_ai_set(request, user):
    no_demo()                                   # one visitor must not switch the AI off for everyone
    p = (await body(request)).get("provider")
    if p not in ("auto", "offline", *ai.PROVIDERS):
        raise HTTPError(400, "Unknown provider.")
    if p in ai.PROVIDERS and not ai.configured(p):
        raise HTTPError(400, "This provider is not configured in the server's .env file.")
    db.set_setting("ai_provider", None if p == "auto" else p)
    db.audit(user["id"], "ai_provider", "settings", None, p)
    from .. import golden
    golden.run_async(f"AI engine changed: {p}", user["id"])       # does the new engine still give the right numbers?
    return ai.status()


@api(auth.IT)
async def admin_ai_test(request, user):
    p = (await body(request)).get("provider") or ai.active()
    return await run_in_threadpool(ai.test, p)


@api(*auth.SETTINGS)
async def admin_users(request, user):
    return db.q("""SELECT u.id,u.name,u.email,u.role,u.title,u.pilot,u.active,u.department_id,d.name AS department,u.corporate_card,u.car_allowance,
                          u.away_until,u.totp_enabled,(SELECT name FROM users x WHERE x.id=u.delegate_id) AS delegate,
                          (SELECT MAX(created_at) FROM audit a WHERE a.user_id=u.id AND a.action='login') AS last_login
                   FROM users u LEFT JOIN departments d ON d.id=u.department_id ORDER BY u.active DESC, d.id, u.role, u.name""")


def _other_active_admins(uid):
    return db.val("SELECT COUNT(*) FROM users WHERE role='admin' AND active=1 AND id!=?", uid) or 0


@api("admin")
async def admin_update_user(request, user):
    """Deactivate / reactivate an account or change its role. Takes effect on the person's next click."""
    target = must(db.q1("SELECT * FROM users WHERE id=?", pid(request)))
    b = await body(request)
    cols = {}
    if "active" in b:
        active = 1 if b["active"] else 0
        if not active:
            if target["id"] == user["id"]:
                raise HTTPError(400, "You cannot deactivate your own account.")
            if DEMO_MODE and target["email"] in PROTECTED_DEMO:
                raise HTTPError(403, "The one-click demo accounts cannot be deactivated.")
            if seeded_demo_user(target):
                raise HTTPError(403, "People of the demo company cannot be deactivated in the public demo. Add a person of your own to try it.")
            if target["role"] == "admin" and not _other_active_admins(target["id"]):
                raise HTTPError(400, "Keep at least one active Admin.")
        elif not target["active"]:
            _plan_check("seats")
        cols["active"] = active
    if "role" in b and b["role"] != target["role"]:
        if b["role"] not in auth.ROLES:
            raise HTTPError(400, "Unknown role.")
        if target["id"] == user["id"]:
            raise HTTPError(400, "You cannot change your own role. Ask another Admin.")
        if DEMO_MODE and target["email"] in PROTECTED_DEMO:
            raise HTTPError(403, "The one-click demo accounts keep their roles.")
        if seeded_demo_user(target):
            raise HTTPError(403, "People of the demo company keep their roles in the public demo. Add a person of your own to try it.")
        if target["role"] == "admin" and not _other_active_admins(target["id"]):
            raise HTTPError(400, "Keep at least one active Admin.")
        cols["role"] = b["role"]
    if "corporate_card" in b:                                       # §13.1: issued at the Department Head's request
        cols["corporate_card"] = 1 if b["corporate_card"] else 0
    if "car_allowance" in b:                                        # §7.3: the monthly car allowance (자가운전보조금) from payroll
        cols["car_allowance"] = 1 if b["car_allowance"] else 0
    if b.get("reset_2fa"):                       # lost phone: the person sets two-step sign-in up again at the next sign-in
        if not target["totp_enabled"]:
            raise HTTPError(400, "Two-step sign-in is not on for this person.")
        db.update("users", target["id"], totp_secret=None, totp_pending=None, totp_enabled=0, totp_recovery=None, totp_last=0)
        auth.end_all_sessions(target["id"])
        db.audit(user["id"], "mfa_reset", "user", target["id"], target["email"])
        if not cols:
            return {"ok": True}
    if not cols:
        return {"ok": True}
    db.update("users", target["id"], **cols)
    if cols.get("active") == 0:
        auth.end_all_sessions(target["id"])
        from .. import webpush
        webpush.forget_user(target["id"])
    db.audit(user["id"], "deactivate" if cols.get("active") == 0 else "reactivate" if cols.get("active") == 1 else
             "corporate_card" if "corporate_card" in cols and len(cols) == 1 else
             "car_allowance" if "car_allowance" in cols and len(cols) == 1 else "role",
             "user", target["id"], {**cols, "email": target["email"]})
    return {"ok": True}


def _plan_check(kind):
    try:
        plan.check(kind)
    except plan.PlanLimit as e:
        raise HTTPError(402, str(e), plan_limit=kind)


@api(*auth.SETTINGS)
async def admin_plan(request, user):
    """Settings → Plan & usage: the plan, its limits, this month's use per department and the AI cost estimate."""
    return {**plan.status(), "usage": plan.usage()}


def temp_password():
    alphabet = "abcdefghjkmnpqrstuvwxyzABCDEFGHJKMNPQRSTUVWXYZ23456789"
    return "-".join("".join(secrets.choice(alphabet) for _ in range(4)) for _ in range(3))


@api("admin")
async def admin_reset_password(request, user):
    """Set a one-time temporary password (shown once to the Admin) and sign the person out everywhere."""
    target = must(db.q1("SELECT * FROM users WHERE id=?", pid(request)))
    if DEMO_MODE and target["email"].endswith("@infraflow.demo"):
        raise HTTPError(403, "Demo accounts keep the shared demo password.")
    pw = temp_password()
    db.update("users", target["id"], pw_hash=await run_in_threadpool(auth.hash_pw, pw), pw_changed_at=None)
    auth.end_all_sessions(target["id"])
    auth.clear_failures(target["email"])
    db.audit(user["id"], "reset_password", "user", target["id"], target["email"])
    return {"temporary_password": pw}


@api("admin")
async def admin_add_user(request, user):
    b = await body(request)
    email, name = (b.get("email") or "").strip().lower(), (b.get("name") or "").strip()
    if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email) or len(name) < 2:
        raise HTTPError(400, "Name and a valid email are required.")
    if b.get("role") not in auth.ROLES:
        raise HTTPError(400, "Unknown role.")
    problem = auth.password_problem(b.get("password") or "")
    if problem:
        raise HTTPError(400, problem)
    if db.q1("SELECT id FROM users WHERE email=?", email):
        raise HTTPError(409, "A user with this email already exists.")
    d = must(db.q1("SELECT id FROM departments WHERE id=?", int(b.get("department_id") or 0)), "Choose a department.")
    _plan_check("seats")
    uid = db.insert("users", email=email, name=name, role=b["role"], department_id=d["id"], title=(b.get("title") or "").strip()[:120],
                    pw_hash=await run_in_threadpool(auth.hash_pw, b["password"]), pilot=1 if b.get("pilot") else 0,
                    created_at=db.now_s(), active=1, tv=0)
    db.audit(user["id"], "create", "user", uid, email)
    return auth.public_user(auth.load_user(uid))


@api(*auth.SETTINGS)
async def admin_departments(request, user):
    return db.q("""SELECT d.*, m.name AS manager, h.name AS head FROM departments d
                   LEFT JOIN users m ON m.id=d.manager_id LEFT JOIN users h ON h.id=d.head_id ORDER BY d.id""")


@api("admin")
async def admin_add_department(request, user):
    b = await body(request)
    name, cc = (b.get("name") or "").strip()[:80], (b.get("cost_center") or "").strip().upper()
    if len(name) < 2 or not re.match(r"^CC-\d{4}$", cc):
        raise HTTPError(400, "Name and a Cost Center Code (CC-1234) are required.")
    if db.q1("SELECT id FROM departments WHERE name=?", name):
        raise HTTPError(409, "Department exists.")
    _plan_check("departments")
    did = db.insert("departments", name=name, cost_center=cc, pilot=1)
    return db.q1("SELECT * FROM departments WHERE id=?", did)


@api("admin")
async def admin_update_department(request, user):
    d = must(db.q1("SELECT * FROM departments WHERE id=?", pid(request)))
    b = await body(request)
    if "manager_id" in b or "head_id" in b:
        no_demo()                               # the approval route of every visitor's reports
    cols = {}
    for k in ("manager_id", "head_id"):
        if k in b:
            cols[k] = int(b[k]) if b[k] else None
            if cols[k] and not db.q1("SELECT id FROM users WHERE id=?", cols[k]):
                raise HTTPError(400, "Unknown user.")
    if b.get("cost_center"):
        if not re.match(r"^CC-\d{4}$", b["cost_center"].strip().upper()):
            raise HTTPError(400, "Cost Center Code must look like CC-1234.")
        cols["cost_center"] = b["cost_center"].strip().upper()
    db.update("departments", d["id"], **cols)
    db.audit(user["id"], "update", "department", d["id"], cols)
    return {"ok": True}


@api(*auth.READ_ALL)
async def admin_audit(request, user):
    rows = db.q("""SELECT a.*, u.name AS user FROM audit a LEFT JOIN users u ON u.id=a.user_id ORDER BY a.id DESC LIMIT 80""")
    return [{**r, "detail": auth.mask_ips(r["detail"])} for r in rows]


@api(*auth.READ_ALL)
async def admin_security(request, user):
    """What protects the accounts, with live numbers (Settings → Security)."""
    now = time.time()
    week_ago = (db.now() - dt.timedelta(days=7)).isoformat()
    return {
        "hash": {"algorithm": "PBKDF2-HMAC-SHA256", "iterations": auth.ITER,
                 "older_hashes": sum(1 for r in db.q("SELECT pw_hash FROM users WHERE active=1") if auth.needs_rehash(r["pw_hash"]))},
        "sessions": {"token_hours": config.TOKEN_HOURS, "revoked_now": db.val("SELECT COUNT(*) FROM revoked_tokens WHERE exp>?", int(now)) or 0},
        "throttle": {"window_min": config.LOGIN_WINDOW_MIN, "per_account_ip": config.LOGIN_MAX_FAILS_ACCOUNT,
                     "per_account": config.LOGIN_MAX_FAILS_ACCOUNT_TOTAL, "per_ip": config.LOGIN_MAX_FAILS_IP,
                     "failed_24h": db.val('SELECT COUNT(*) FROM login_failures WHERE "key" LIKE \'acct:%\' AND at>?', int(now - 86400)) or 0,
                     "lockouts_7d": db.val("SELECT COUNT(*) FROM audit WHERE action='lockout' AND created_at>?", week_ago) or 0},
        "files": {"link_hours": config.FILE_URL_HOURS},
        "accounts": {"active": db.val("SELECT COUNT(*) FROM users WHERE active=1") or 0,
                     "deactivated": db.val("SELECT COUNT(*) FROM users WHERE active=0") or 0},
        "ai_limits": {"user_hourly": config.AI_USER_HOURLY_LIMIT, "daily": config.AI_DAILY_LIMIT},
        "mfa": {"required_roles": sorted(config.REQUIRE_2FA),
                "on": db.val("SELECT COUNT(*) FROM users WHERE active=1 AND totp_enabled=1") or 0},
        "requests": {"per_user_min": config.API_RATE_PER_MIN, "per_address_min": config.API_RATE_ANON_PER_MIN},
        "checks": posture.checklist(request),
    }


@api(*auth.READ_ALL)
async def admin_backups(request, user):
    return backup.status()




@api(auth.IT)
async def admin_backup_now(request, user):
    if config.DEMO_LOCKS and not shared.add("cd:backup", 600):          # each copy is the whole database: not on repeat (all workers)
        raise HTTPError(429, "A backup was just written. In the public demo the next one can start 10 minutes later.")
    b = await run_in_threadpool(backup.create, "manual")
    db.audit(user["id"], "backup", "system", None, b["name"])
    return backup.status()


@api(auth.IT)
async def admin_backup_download(request, user):
    no_demo()                                   # a backup is the whole database: every visitor's questions and sign-ins
    p = backup.path_of(request.path_params["name"])
    if not p:
        raise HTTPError(404, "Not found.")
    db.audit(user["id"], "download_backup", "system", None, p.name)
    return FileResponse(p, media_type="application/vnd.sqlite3", filename=p.name, headers={"Cache-Control": "no-store"})


@api(*auth.READ_ALL)
async def admin_https(request, user):
    force = request.query_params.get("refresh") == "1"
    return {**await run_in_threadpool(tlsinfo.status, force), "scheme": request.url.scheme}


@api(*auth.READ_ALL, "finance")
async def admin_fx(request, user):
    return {"rates": fx.table(), "auto": config.FX_AUTO, "source_url": config.FX_URL, "demo_source": fx.DEMO_SOURCE}


@api(*auth.PAY)
async def admin_fx_set(request, user):
    """Finance enters a rate (§9.2): KRW per 1 unit, valid from a date. Lines not yet submitted are repriced."""
    no_demo()                                   # one visitor's rate would reprice every visitor's reports
    b = await body(request)
    cur = str(b.get("currency") or "").strip().upper()
    if not re.match(r"^[A-Z]{3}$", cur) or cur == "KRW":
        raise HTTPError(400, "Use a 3-letter currency code such as EUR.")
    if not rules.parse_date(b.get("valid_from")):
        raise HTTPError(400, "Choose the date the rate is valid from.")
    try:
        rate = float(b.get("rate"))
    except (TypeError, ValueError):
        rate = 0
    if not 0 < rate < 100000:
        raise HTTPError(400, "Enter KRW per 1 unit of the currency, e.g. 1,610 for EUR.")
    fx.set_rate(cur, b["valid_from"][:10], rate, f"Entered by {user['name']}", user["id"])
    n = fx.reprice_open_expenses()
    db.audit(user["id"], "fx_rate", "settings", None, f"{cur} {rate} from {b['valid_from'][:10]} ({n} open lines repriced)")
    return {"rates": fx.table(), "repriced": n}


@api(*auth.PAY)
async def admin_fx_update(request, user):
    try:
        out = await run_in_threadpool(jobs.run, "exchange_rates") if config.FX_AUTO else await run_in_threadpool(_ecb_once)
    except (OSError, ValueError) as e:
        raise HTTPError(502, f"The exchange-rate service could not be reached ({str(e)[:80]}).")
    if not out.get("ok", True):
        raise HTTPError(502, "The exchange-rate service could not be reached.")
    db.audit(user["id"], "fx_update", "settings", None, str(out)[:200])
    return {"rates": fx.table(), "result": out}


def _ecb_once():
    r = fx.update_from_ecb()
    r["repriced_lines"] = fx.reprice_open_expenses()
    return r


@api(*auth.READ_ALL)
async def admin_notifications(request, user):
    return notify.status()


@api(auth.IT)
async def admin_notifications_test(request, user):
    nid = notify.send(user["id"], "test", link="/system")
    return {"ok": bool(nid), "status": db.val("SELECT status FROM notifications WHERE id=?", nid) if nid else None}


@api(*auth.READ_ALL)
async def admin_mail_receipts(request, user):
    """Receipts forwarded by e-mail: the mailbox (no password) and what came of the last messages."""
    from .. import mailin
    return {"configured": mailin.configured(), "address": config.MAIL_RECEIPTS_ADDRESS, "host": config.MAIL_IMAP_HOST, "port": config.MAIL_IMAP_PORT,
            "security": config.MAIL_IMAP_SECURITY, "folder": config.MAIL_IMAP_FOLDER, "user": config.MAIL_IMAP_USER, "every_minutes": config.MAIL_POLL_MINUTES,
            "require_auth": config.MAIL_REQUIRE_AUTH, "authserv_id": config.MAIL_AUTHSERV_ID, "last": jobs.state().get("mail_receipts"),
            "recent": mailin.recent()}


@api(auth.IT)
async def admin_mail_receipts_poll(request, user):
    from .. import mailin
    if not mailin.configured():
        raise HTTPError(400, "Set MAIL_IMAP_HOST, MAIL_IMAP_USER and MAIL_IMAP_PASSWORD first.")
    return await run_in_threadpool(jobs.run, "mail_receipts")


@api(*auth.READ_ALL)
async def admin_jobs(request, user):
    return jobs.status()


@api(*auth.SETTINGS)
async def admin_holidays(request, user):
    """The business calendar (§1.3): public holidays the approval clock, card checks and payday skip."""
    today = db.today()
    last = max(holidays.COVERED_YEARS)
    return {"covered": list(holidays.COVERED_YEARS), "extra": sorted(holidays._extra()), "upcoming": holidays.upcoming(today, 120),
            "ends_soon": today >= dt.date(last, 10, 1), "last_year": last}


@api(auth.IT)
async def admin_job_run(request, user):
    name = request.path_params["name"]
    if name not in jobs.JOBS:
        raise HTTPError(404, "Not found.")
    out = await run_in_threadpool(jobs.run, name)
    db.audit(user["id"], "job_run", "system", None, name)
    return {**out, "jobs": jobs.status()}


@api(*auth.SETTINGS)
async def admin_limits(request, user):
    """Settings → Policy limits: every amount the rules check, next to the number the active policy text states."""
    return {"items": limits.consistency()}


@api("admin")
async def admin_limits_set(request, user):
    no_demo()                                   # a hotel cap of 1 KRW would fail every visitor's receipts until the night reset
    b = await body(request)
    try:
        if b.get("from_policy"):
            changed = limits.sync_from_policy(b["from_policy"], user["id"])
        else:
            limits.set_values(b.get("values") or {}, user["id"])
            changed = b.get("values") or {}
    except (ValueError, TypeError) as e:
        raise HTTPError(400, str(e) if isinstance(e, ValueError) else "Enter a number.")
    return {"items": limits.consistency(), "changed": changed}




@api("admin")
async def admin_reset(request, user):
    if not DEMO_MODE:
        raise HTTPError(403, "Reset is only available in demo mode.")
    if config.DEMO_LOCKS and not shared.add("cd:reset", 300):         # one visitor cannot keep resetting the demo under everyone else
        raise HTTPError(429, "The demo was reset a moment ago. Please wait a few minutes.")
    await run_in_threadpool(_reset)
    return {"ok": True}


def _reset():
    if tenancy.key():                       # a visitor's own copy of the demo: nothing is copied from it
        return seed.reset()
    with db.named_lock("demo-template"):    # the shared demo database: visitors' copies are made from it
        seed.reset()


routes = [
    R("/api/admin/ai", admin_ai),
    R("/api/admin/ai", admin_ai_set, ["PUT"]),
    R("/api/admin/ai/test", admin_ai_test, ["POST"]),
    R("/api/admin/users", admin_users),
    R("/api/admin/users", admin_add_user, ["POST"]),
    R("/api/admin/users/{id}", admin_update_user, ["PATCH"]),
    R("/api/admin/users/{id}/password", admin_reset_password, ["POST"]),
    R("/api/admin/security", admin_security),
    R("/api/admin/plan", admin_plan),
    R("/api/admin/backups", admin_backups),
    R("/api/admin/backups", admin_backup_now, ["POST"]),
    R("/api/admin/backups/{name}", admin_backup_download),
    R("/api/admin/https", admin_https),
    R("/api/admin/fx", admin_fx),
    R("/api/admin/fx", admin_fx_set, ["POST"]),
    R("/api/admin/fx/update", admin_fx_update, ["POST"]),
    R("/api/admin/notifications", admin_notifications),
    R("/api/admin/notifications/test", admin_notifications_test, ["POST"]),
    R("/api/admin/jobs", admin_jobs),
    R("/api/admin/mail-receipts", admin_mail_receipts),
    R("/api/admin/mail-receipts/poll", admin_mail_receipts_poll, ["POST"]),
    R("/api/admin/holidays", admin_holidays),
    R("/api/admin/limits", admin_limits),
    R("/api/admin/limits", admin_limits_set, ["PUT"]),
    R("/api/admin/jobs/{name}", admin_job_run, ["POST"]),
    R("/api/admin/departments", admin_departments),
    R("/api/admin/departments", admin_add_department, ["POST"]),
    R("/api/admin/departments/{id}", admin_update_department, ["PATCH"]),
    R("/api/admin/audit", admin_audit),
    R("/api/admin/reset", admin_reset, ["POST"]),
]
