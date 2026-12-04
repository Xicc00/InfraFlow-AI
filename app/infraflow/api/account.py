"""Sign-in and sign-out, the signed-in user's own data and password, and the public config/health endpoints."""
import json

from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse, Response

from .. import ai, auth, config, db, fx, i18n, limits, notify, privacy, seed, services
from ..config import COMPANY, DEMO_MODE
from .common import HTTPError, api, bearer, body, client_ip, R

TOO_MANY = {"en": "Too many sign-in attempts. Try again in {n} min.", "ko": "로그인 시도가 너무 많습니다. {n}분 후에 다시 시도하세요.",
            "zh": "登录尝试次数过多，请 {n} 分钟后再试。"}


@api()
async def get_config(request, user):
    demo = []
    if DEMO_MODE:
        for key, label in seed.DEMO_LOGINS:
            u = db.q1("SELECT u.email,u.name,u.role,u.title,d.name AS department FROM users u LEFT JOIN departments d ON d.id=u.department_id WHERE email=?",
                      seed.EMAIL.format(key))
            if u:
                demo.append({**u, "label": label})
    st = ai.status()
    today = db.today().isoformat()
    return {"company": COMPANY, "demo_mode": DEMO_MODE, "demo_locks": config.DEMO_LOCKS, "demo_password": config.DEMO_PASSWORD if DEMO_MODE else None,
            "demo_accounts": demo, "ai": {"active": st["active"], "label": st["label"]}, "version": config.VERSION,
            "currencies": fx.currencies(), "rates": {c: fx.rate(c, today) for c in fx.currencies()},
            "limits": {p[0]: limits.get(p[0]) for p in limits.PARAMS}}


@api()
async def login(request, user):
    b = await body(request)
    email, pw, ip = (b.get("email") or "").strip().lower()[:200], b.get("password") or "", client_ip(request)
    wait = auth.throttled(email, ip)
    if wait:
        raise HTTPError(429, i18n.fmt(TOO_MANY, n=auth.minutes(wait)), retry_after=wait)
    u = db.q1("SELECT id, pw_hash, active, tv FROM users WHERE email=?", email)
    ok = await run_in_threadpool(auth.check_pw, pw, u["pw_hash"]) if u else await run_in_threadpool(auth.burn_time, pw)
    if not u or not ok:
        auth.record_failure(email, ip)
        if u and auth.throttled(email, ip):       # this failure reached the limit: record the lockout once
            db.audit(u["id"], "lockout", "user", u["id"], auth.mask_ips(f"too many failed sign-ins (last from {ip})"))
        raise HTTPError(401, "Email or password is wrong.")
    if not u["active"]:
        raise HTTPError(403, "This account is deactivated. Ask the Admin desk.")
    auth.clear_failures(email, ip)
    if auth.needs_rehash(u["pw_hash"]):           # upgrade older, faster hashes while we know the password
        db.update("users", u["id"], pw_hash=await run_in_threadpool(auth.hash_pw, pw))
    db.audit(u["id"], "login", "user", u["id"], auth.mask_ips(ip))       # shortened in the public demo
    return {"token": auth.make_token(u["id"], u["tv"] or 0), "user": auth.public_user(auth.load_user(u["id"]))}


@api("any")
async def logout(request, user):
    """End this session on the server (the token stops working now, not in TOKEN_HOURS)."""
    if (await body(request)).get("everywhere"):
        if is_demo_account(user):
            raise HTTPError(403, "Demo accounts are shared by every visitor — signing out ends only your own session.")
        auth.end_all_sessions(user["id"])
        db.audit(user["id"], "logout_all", "user", user["id"])
    else:
        auth.revoke(bearer(request))
    return {"ok": True}


def is_demo_account(u):
    return DEMO_MODE and (u.get("email") or "").endswith("@infraflow.demo")


@api("any")
async def change_password(request, user):
    b = await body(request)
    if is_demo_account(user):
        raise HTTPError(403, "Demo accounts keep the shared demo password.")
    row = db.q1("SELECT pw_hash FROM users WHERE id=?", user["id"])
    if not await run_in_threadpool(auth.check_pw, b.get("current") or "", row["pw_hash"]):
        raise HTTPError(400, "Your current password is wrong.")
    problem = auth.password_problem(b.get("new") or "")
    if problem:
        raise HTTPError(400, problem)
    if b.get("new") == b.get("current"):
        raise HTTPError(400, "Choose a password you have not used here before.")
    db.update("users", user["id"], pw_hash=await run_in_threadpool(auth.hash_pw, b["new"]), pw_changed_at=db.now_s())
    auth.end_all_sessions(user["id"])             # other devices are signed out; this one gets a fresh token
    db.audit(user["id"], "password", "user", user["id"])
    u = auth.load_user(user["id"])
    return {"token": auth.make_token(u["id"], u["tv"]), "user": auth.public_user(u)}


@api("any")
async def me(request, user):
    b = {"approvals": (db.val("SELECT COUNT(*) FROM approvals WHERE approver_id=? AND decision IS NULL", user["id"]) or 0)
                      + (db.val("SELECT COUNT(*) FROM trip_requests WHERE approver_id=? AND status='submitted'", user["id"]) or 0),
         "answers": db.val("SELECT COUNT(*) FROM tickets WHERE user_id=? AND status='answered' AND seen=0", user["id"]) or 0,
         "decisions": db.val("SELECT COUNT(*) FROM reports WHERE user_id=? AND seen=0", user["id"]) or 0,
         "inbox": db.val("SELECT COUNT(*) FROM expenses WHERE user_id=? AND report_id IS NULL", user["id"]) or 0,
         "tickets": db.val("SELECT COUNT(*) FROM tickets WHERE status='open'") or 0 if user["role"] == "admin" else 0,
         "review": db.val("SELECT COUNT(*) FROM questions WHERE review IS NULL AND provider!='pilot'") or 0 if user["role"] == "admin" else 0}
    if user.get("lang") != i18n.lang():                       # e-mails go out in the language the person uses
        db.update("users", user["id"], lang=i18n.lang())
    b["notifications"] = notify.unread(user["id"])
    if user["role"] in ("admin", "executive"):
        b["payments"] = (db.val("SELECT COUNT(*) FROM reports WHERE status='approved'") or 0) + (db.val("SELECT COUNT(*) FROM reports WHERE advance_status='requested'") or 0)
    st = ai.status()
    delegate = db.q1("SELECT id, name FROM users WHERE id=?", user["delegate_id"]) if user.get("delegate_id") else None
    return {"user": {**auth.public_user(user), "demo_account": is_demo_account(user), "privacy_required": privacy.needs_ack(user),
                     "delegate": delegate}, "badges": b, "ai": {"active": st["active"], "label": st["label"]}}


@api("any")
async def set_away(request, user):
    """§3.3: register a delegate while away (same job level or higher), or end the absence."""
    b = await body(request)
    try:
        n = services.set_away(user, b.get("delegate_id"), b.get("until")) if b.get("delegate_id") else services.clear_away(user)
    except ValueError as e:
        raise HTTPError(400, str(e))
    return {"moved": n}


@api("any")
async def delegates(request, user):
    rank = services.RANK.get(user["role"], 0)
    return [u for u in db.q("""SELECT u.id, u.name, u.role, u.title, d.name AS department FROM users u LEFT JOIN departments d ON d.id=u.department_id
                               WHERE u.active=1 AND u.id!=? ORDER BY u.name""", user["id"]) if services.RANK.get(u["role"], 0) >= rank]


@api("any")
async def my_data(request, user):
    db.audit(user["id"], "export_my_data", "user", user["id"])
    data = json.dumps(privacy.my_data(user["id"]), ensure_ascii=False, indent=1, default=str)
    return Response(data.encode("utf-8"), media_type="application/json",
                    headers={"Content-Disposition": f'attachment; filename="infraflow-my-data-{db.today().isoformat()}.json"', "Cache-Control": "no-store"})


@api()
async def privacy_notice(request, user):
    return privacy.notice(i18n.lang())


@api("any")
async def privacy_ack(request, user):
    db.update("users", user["id"], privacy_ack=config.PRIVACY_VERSION)
    db.audit(user["id"], "privacy_ack", "user", user["id"], config.PRIVACY_VERSION)
    return {"ok": True}


@api("any")
async def notifications(request, user):
    return {"items": notify.mine(user["id"]), "unread": notify.unread(user["id"])}


@api("any")
async def notifications_read(request, user):
    notify.mark_read(user["id"])
    return {"ok": True}


@api("any")
async def home(request, user):
    reports = [services.report_out(r, user) for r in db.q("SELECT * FROM reports WHERE user_id=? ORDER BY id DESC LIMIT 5", user["id"])]
    answers = db.q("SELECT id, subject, status, answered_at, seen FROM tickets WHERE user_id=? ORDER BY id DESC LIMIT 4", user["id"])
    recent = db.q("SELECT id, text, found, created_at FROM questions WHERE user_id=? ORDER BY id DESC LIMIT 4", user["id"])
    pay = next((r for r in reports if r.get("payment_date") and not r.get("paid")), None)
    return {"reports": reports, "tickets": answers, "questions": recent, "next_payment": pay,
            "inbox": db.val("SELECT COUNT(*) FROM expenses WHERE user_id=? AND report_id IS NULL", user["id"]) or 0}


async def health(request):
    return JSONResponse({"ok": True, "version": config.VERSION, "schema": db.version(), "ai": ai.active()})


routes = [
    R("/api/health", health),
    R("/api/config", get_config),
    R("/api/auth/login", login, ["POST"]),
    R("/api/auth/logout", logout, ["POST"]),
    R("/api/auth/password", change_password, ["POST"]),
    R("/api/me", me),
    R("/api/me/away", set_away, ["POST"]),
    R("/api/me/delegates", delegates),
    R("/api/me/data", my_data),
    R("/api/me/privacy", privacy_ack, ["POST"]),
    R("/api/privacy", privacy_notice),
    R("/api/notifications", notifications),
    R("/api/notifications/read", notifications_read, ["POST"]),
    R("/api/home", home),
]
