"""Sign-in, the signed-in user's own data, and the public config/health endpoints."""
import asyncio

from starlette.responses import JSONResponse

from .. import ai, auth, config, db, seed, services
from ..config import COMPANY, DEMO_MODE
from .common import HTTPError, api, body, R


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
    u = db.q1("SELECT id, pw_hash FROM users WHERE email=?", (b.get("email") or "").strip().lower())
    if not u or not auth.check_pw(b.get("password") or "", u["pw_hash"]):
        await asyncio.sleep(0.4)
        raise HTTPError(401, "Email or password is wrong.")
    db.audit(u["id"], "login", "user", u["id"])
    return {"token": auth.make_token(u["id"]), "user": auth.load_user(u["id"])}


@api("any")
async def me(request, user):
    b = {"approvals": db.val("SELECT COUNT(*) FROM approvals WHERE approver_id=? AND decision IS NULL", user["id"]) or 0,
         "answers": db.val("SELECT COUNT(*) FROM tickets WHERE user_id=? AND status='answered' AND seen=0", user["id"]) or 0,
         "decisions": db.val("SELECT COUNT(*) FROM reports WHERE user_id=? AND seen=0", user["id"]) or 0,
         "inbox": db.val("SELECT COUNT(*) FROM expenses WHERE user_id=? AND report_id IS NULL", user["id"]) or 0,
         "tickets": db.val("SELECT COUNT(*) FROM tickets WHERE status='open'") or 0 if user["role"] == "admin" else 0,
         "review": db.val("SELECT COUNT(*) FROM questions WHERE review IS NULL AND provider!='pilot'") or 0 if user["role"] == "admin" else 0}
    st = ai.status()
    return {"user": user, "badges": b, "ai": {"active": st["active"], "label": st["label"]}}


@api("any")
async def home(request, user):
    reports = [services.report_out(r, user) for r in db.q("SELECT * FROM reports WHERE user_id=? ORDER BY id DESC LIMIT 5", user["id"])]
    answers = db.q("SELECT id, subject, status, answered_at, seen FROM tickets WHERE user_id=? ORDER BY id DESC LIMIT 4", user["id"])
    recent = db.q("SELECT id, text, found, created_at FROM questions WHERE user_id=? ORDER BY id DESC LIMIT 4", user["id"])
    pay = next((r for r in reports if r.get("payment_date") and not r.get("paid")), None)
    return {"reports": reports, "tickets": answers, "questions": recent, "next_payment": pay,
            "inbox": db.val("SELECT COUNT(*) FROM expenses WHERE user_id=? AND report_id IS NULL", user["id"]) or 0}


async def health(request):
    return JSONResponse({"ok": True, "version": config.VERSION, "ai": ai.active()})


routes = [
    R("/api/health", health),
    R("/api/config", get_config),
    R("/api/auth/login", login, ["POST"]),
    R("/api/me", me),
    R("/api/home", home),
]
