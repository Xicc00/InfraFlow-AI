"""⑥ Settings: AI engine, people, departments, audit log, demo reset."""
import re

from starlette.concurrency import run_in_threadpool

from .. import ai, auth, config, db, seed
from ..config import DEMO_MODE
from .common import HTTPError, api, body, pid, must, R


@api("admin", "executive")
async def admin_ai(request, user):
    return {**ai.status(), "limits": {"user_hourly": config.AI_USER_HOURLY_LIMIT, "daily": config.AI_DAILY_LIMIT}, "demo_mode": DEMO_MODE}


@api("admin")
async def admin_ai_set(request, user):
    p = (await body(request)).get("provider")
    if p not in ("auto", "offline", *ai.PROVIDERS):
        raise HTTPError(400, "Unknown provider.")
    if p in ai.PROVIDERS and not ai.configured(p):
        raise HTTPError(400, "This provider is not configured in the server's .env file.")
    db.set_setting("ai_provider", None if p == "auto" else p)
    db.audit(user["id"], "ai_provider", "settings", None, p)
    return ai.status()


@api("admin")
async def admin_ai_test(request, user):
    p = (await body(request)).get("provider") or ai.active()
    return await run_in_threadpool(ai.test, p)


@api("admin", "executive")
async def admin_users(request, user):
    return db.q("""SELECT u.id,u.name,u.email,u.role,u.title,u.pilot,d.name AS department FROM users u
                   LEFT JOIN departments d ON d.id=u.department_id ORDER BY d.id, u.role, u.name""")


@api("admin")
async def admin_add_user(request, user):
    b = await body(request)
    email, name = (b.get("email") or "").strip().lower(), (b.get("name") or "").strip()
    if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email) or len(name) < 2:
        raise HTTPError(400, "Name and a valid email are required.")
    if b.get("role") not in auth.ROLES:
        raise HTTPError(400, "Unknown role.")
    if len(b.get("password") or "") < 8:
        raise HTTPError(400, "Password must be at least 8 characters.")
    if db.q1("SELECT id FROM users WHERE email=?", email):
        raise HTTPError(409, "A user with this email already exists.")
    d = must(db.q1("SELECT id FROM departments WHERE id=?", int(b.get("department_id") or 0)), "Choose a department.")
    uid = db.insert("users", email=email, name=name, role=b["role"], department_id=d["id"], title=(b.get("title") or "").strip()[:120],
                    pw_hash=auth.hash_pw(b["password"]), pilot=1 if b.get("pilot") else 0, created_at=db.now_s())
    db.audit(user["id"], "create", "user", uid, email)
    return auth.load_user(uid)


@api("admin", "executive")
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
    did = db.insert("departments", name=name, cost_center=cc, pilot=1)
    return db.q1("SELECT * FROM departments WHERE id=?", did)


@api("admin")
async def admin_update_department(request, user):
    d = must(db.q1("SELECT * FROM departments WHERE id=?", pid(request)))
    b = await body(request)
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


@api("admin", "executive")
async def admin_audit(request, user):
    return db.q("""SELECT a.*, u.name AS user FROM audit a LEFT JOIN users u ON u.id=a.user_id ORDER BY a.id DESC LIMIT 80""")


@api("admin")
async def admin_reset(request, user):
    if not DEMO_MODE:
        raise HTTPError(403, "Reset is only available in demo mode.")
    await run_in_threadpool(seed.reset)
    return {"ok": True}


routes = [
    R("/api/admin/ai", admin_ai),
    R("/api/admin/ai", admin_ai_set, ["PUT"]),
    R("/api/admin/ai/test", admin_ai_test, ["POST"]),
    R("/api/admin/users", admin_users),
    R("/api/admin/users", admin_add_user, ["POST"]),
    R("/api/admin/departments", admin_departments),
    R("/api/admin/departments", admin_add_department, ["POST"]),
    R("/api/admin/departments/{id}", admin_update_department, ["PATCH"]),
    R("/api/admin/audit", admin_audit),
    R("/api/admin/reset", admin_reset, ["POST"]),
]
