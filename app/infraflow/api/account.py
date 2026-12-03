"""Sign-in and sign-out, the signed-in user's own data and password, and the public config/health endpoints."""
from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse

from .. import ai, auth, config, db, i18n, seed, services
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
    return {"company": COMPANY, "demo_mode": DEMO_MODE, "demo_password": config.DEMO_PASSWORD if DEMO_MODE else None,
            "demo_accounts": demo, "ai": {"active": st["active"], "label": st["label"]}, "version": config.VERSION}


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
            db.audit(u["id"], "lockout", "user", u["id"], f"too many failed sign-ins (last from {ip})")
        raise HTTPError(401, "Email or password is wrong.")
    if not u["active"]:
        raise HTTPError(403, "This account is deactivated. Ask the Admin desk.")
    auth.clear_failures(email, ip)
    if auth.needs_rehash(u["pw_hash"]):           # upgrade older, faster hashes while we know the password
        db.update("users", u["id"], pw_hash=await run_in_threadpool(auth.hash_pw, pw))
    db.audit(u["id"], "login", "user", u["id"], ip)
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
    b = {"approvals": db.val("SELECT COUNT(*) FROM approvals WHERE approver_id=? AND decision IS NULL", user["id"]) or 0,
         "answers": db.val("SELECT COUNT(*) FROM tickets WHERE user_id=? AND status='answered' AND seen=0", user["id"]) or 0,
         "decisions": db.val("SELECT COUNT(*) FROM reports WHERE user_id=? AND seen=0", user["id"]) or 0,
         "inbox": db.val("SELECT COUNT(*) FROM expenses WHERE user_id=? AND report_id IS NULL", user["id"]) or 0,
         "tickets": db.val("SELECT COUNT(*) FROM tickets WHERE status='open'") or 0 if user["role"] == "admin" else 0,
         "review": db.val("SELECT COUNT(*) FROM questions WHERE review IS NULL AND provider!='pilot'") or 0 if user["role"] == "admin" else 0}
    st = ai.status()
    return {"user": {**auth.public_user(user), "demo_account": is_demo_account(user)}, "badges": b,
            "ai": {"active": st["active"], "label": st["label"]}}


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
    R("/api/home", home),
]
