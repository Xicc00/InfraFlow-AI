"""The organisation: project cost centers (with an owner who co-signs), bulk import of people from a CSV file, and the
audit log's integrity check."""
import csv
import io
import re

from starlette.concurrency import run_in_threadpool

from .. import auth, db, plan, seed
from .common import HTTPError, R, api, body, must, no_demo, pid
from .admin import seeded_demo_user, temp_password

CC_RE = re.compile(r"^CC-\d{4}$")


# ---------------------------------------------------------------- project cost centers
@api(*auth.READ_ALL, "finance")
async def cost_centers(request, user):
    return db.q("""SELECT c.*, u.name AS owner, d.name AS department FROM cost_centers c LEFT JOIN users u ON u.id=c.owner_id
                   LEFT JOIN departments d ON d.id=c.department_id ORDER BY c.active DESC, c.code""")


def _owner(b):
    oid = int(b.get("owner_id") or 0)
    u = db.q1("SELECT id, role, active FROM users WHERE id=?", oid)
    if not u or not u["active"]:
        raise HTTPError(400, "Choose an active person as the owner.")
    return oid


@api("admin", "finance")
async def add_cost_center(request, user):
    b = await body(request)
    code, name = (b.get("code") or "").strip().upper(), (b.get("name") or "").strip()[:80]
    if not CC_RE.match(code) or len(name) < 2:
        raise HTTPError(400, "A Cost Center Code (CC-1234) and a name are required.")
    if db.q1("SELECT id FROM cost_centers WHERE code=?", code) or db.q1("SELECT id FROM departments WHERE UPPER(cost_center)=?", code):
        raise HTTPError(409, "This cost center already exists.")
    oid = _owner(b)
    dept = int(b.get("department_id") or 0) or None
    cid = db.insert("cost_centers", code=code, name=name, owner_id=oid, department_id=dept, active=1, created_at=db.now_s())
    db.audit(user["id"], "create", "cost_center", cid, f"{code} {name}")
    return db.q1("SELECT * FROM cost_centers WHERE id=?", cid)


@api("admin", "finance")
async def update_cost_center(request, user):
    c = must(db.q1("SELECT * FROM cost_centers WHERE id=?", pid(request)))
    if c["code"] in seed.DEMO_COST_CENTERS:
        no_demo()                                   # the demo's own project keeps its owner
    b = await body(request)
    cols = {}
    if "owner_id" in b:
        cols["owner_id"] = _owner(b)
    if "name" in b and len((b.get("name") or "").strip()) >= 2:
        cols["name"] = b["name"].strip()[:80]
    if "active" in b:
        cols["active"] = 1 if b["active"] else 0
    db.update("cost_centers", c["id"], **cols)
    db.audit(user["id"], "update", "cost_center", c["id"], cols)
    return db.q1("SELECT * FROM cost_centers WHERE id=?", c["id"])


# ---------------------------------------------------------------- people from a CSV file
COLUMNS = {   # header (any case, English or Korean) → field
    "email": "email", "e-mail": "email", "이메일": "email", "邮箱": "email",
    "name": "name", "이름": "name", "姓名": "name",
    "role": "role", "역할": "role", "角色": "role",
    "department": "department", "부서": "department", "部门": "department",
    "cost_center": "cost_center", "cost center": "cost_center", "코스트 센터": "cost_center", "成本中心": "cost_center",
    "position": "position", "직책": "position", "职位": "position",
    "title": "title", "직위": "title", "职称": "title",
    "language": "lang", "lang": "lang", "언어": "lang", "语言": "lang",
}
POSITIONS = {"": "member", "member": "member", "manager": "manager", "head": "head", "팀원": "member", "팀장": "manager",
             "부서장": "head", "成员": "member", "经理": "manager", "部门负责人": "head"}
MAX_ROWS = 2000


def parse_people(text: str):
    """Rows of the CSV with what would happen to each: create / update / skip / error."""
    text = text.lstrip("﻿")
    try:
        dialect = csv.Sniffer().sniff(text[:2000], delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    reader = csv.reader(io.StringIO(text), dialect)
    rows = list(reader)
    if not rows:
        raise HTTPError(400, "The file is empty.")
    head = [COLUMNS.get(h.strip().lower()) for h in rows[0]]
    if "email" not in head or "name" not in head or "department" not in head:
        raise HTTPError(400, "The first line must name the columns: email, name, department (and optionally role, position, title, cost_center, language).")
    if len(rows) - 1 > MAX_ROWS:
        raise HTTPError(400, "At most 2000 people per file.")
    depts = {d["name"].strip().lower(): d for d in db.q("SELECT * FROM departments")}
    users = {u["email"]: u for u in db.q("SELECT id, email, name, role, department_id, title, active FROM users")}
    seen, out, new_depts = set(), [], {}
    for n, raw in enumerate(rows[1:], start=2):
        if not any(x.strip() for x in raw):
            continue
        f = {k: (raw[i].strip() if i < len(raw) else "") for i, k in enumerate(head) if k}
        f["email"] = f.get("email", "").lower()
        f["role"] = (f.get("role") or "employee").lower()
        f["position"] = POSITIONS.get((f.get("position") or "").strip().lower(), None)
        f["lang"] = (f.get("lang") or "").lower()[:2]
        problem = ""
        if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", f["email"]):
            problem = "Not a valid e-mail address"
        elif len(f.get("name", "")) < 2:
            problem = "Name missing"
        elif f["role"] not in auth.ROLES:
            problem = "Unknown role"
        elif f["position"] is None:
            problem = "Position must be member, manager or head"
        elif f["email"] in seen:
            problem = "This e-mail appears twice in the file"
        elif f["lang"] and f["lang"] not in ("en", "ko", "zh"):
            problem = "Language must be en, ko or zh"
        dname = (f.get("department") or "").strip()
        d = depts.get(dname.lower()) or new_depts.get(dname.lower())
        if not problem and not dname:
            problem = "Department missing"
        elif not problem and not d:
            cc = (f.get("cost_center") or "").upper()
            if not CC_RE.match(cc):
                problem = "New department: give its cost center (CC-1234)"
            else:
                new_depts[dname.lower()] = {"name": dname[:80], "cost_center": cc, "new": True}
        seen.add(f["email"])
        old = users.get(f["email"])
        action = "error" if problem else "create"
        if not problem and old:
            pos_same = f["position"] == "member" or (d and d.get(f"{f['position']}_id") == old["id"])
            same = old["name"] == f["name"] and old["role"] == f["role"] and (f.get("title") or "") in ("", old["title"] or "") \
                and d and not d.get("new") and d["id"] == old["department_id"] and pos_same
            action = "skip" if same else "update"
            if action == "update" and seeded_demo_user(old):
                action, problem = "skip", "Demo person, kept as it is"
        out.append({"line": n, "action": action, "problem": problem, "email": f["email"], "name": f.get("name", ""), "role": f["role"],
                    "department": dname, "new_department": bool(d and d.get("new")), "position": f["position"] or "member",
                    "title": f.get("title", "")[:120], "lang": f["lang"]})
    return out, list(new_depts.values())


@api("admin")
async def import_people(request, user):
    """POST {csv, apply}: without apply, a preview; with apply, people and departments are created or updated and each new
    person gets a one-time password (returned once, for the Admin to hand over — or they sign in with single sign-on)."""
    b = await body(request)
    text = b.get("csv") or ""
    if len(text) > 2_000_000:
        raise HTTPError(400, "The file is too large (2 MB at most).")
    rows, new_depts = parse_people(text)
    summary = {k: sum(1 for r in rows if r["action"] == k) for k in ("create", "update", "skip", "error")}
    if not b.get("apply"):
        return {"rows": rows, "new_departments": new_depts, "summary": summary}
    if summary["error"]:
        raise HTTPError(400, "Fix the lines marked as errors first (or remove them from the file).")
    for kind, n in (("seats", summary["create"]), ("departments", len(new_depts))):
        try:
            if n:
                plan.check(kind, n)
        except plan.PlanLimit as e:
            raise HTTPError(402, str(e), plan_limit=kind)
    me = user["email"]
    for d in new_depts:
        d["id"] = db.insert("departments", name=d["name"], cost_center=d["cost_center"], pilot=0)
        db.audit(user["id"], "create", "department", d["id"], f"{d['name']} (import)")
    depts = {d["name"].strip().lower(): d for d in db.q("SELECT * FROM departments")}
    passwords = []
    for r in rows:
        if r["action"] not in ("create", "update"):
            continue
        d = depts[r["department"].strip().lower()]
        if r["action"] == "create":
            pw = temp_password()
            uid = db.insert("users", email=r["email"], name=r["name"], role=r["role"], department_id=d["id"], title=r["title"],
                            pw_hash=await run_in_threadpool(auth.hash_pw, pw), pilot=0, created_at=db.now_s(), active=1, tv=0,
                            lang=r["lang"] or None)
            passwords.append({"email": r["email"], "name": r["name"], "temporary_password": pw})
            db.audit(user["id"], "create", "user", uid, f"{r['email']} (import)")
        else:
            old = db.q1("SELECT * FROM users WHERE email=?", r["email"])
            if old["email"] == me and old["role"] != r["role"]:
                r["role"] = old["role"]                  # nobody changes their own role, not even by import
            cols = {"name": r["name"], "role": r["role"], "department_id": d["id"]}
            if r["title"]:
                cols["title"] = r["title"]
            if r["lang"]:
                cols["lang"] = r["lang"]
            db.update("users", old["id"], **cols)
            uid = old["id"]
            db.audit(user["id"], "update", "user", uid, {**cols, "via": "import"})
        if r["position"] in ("manager", "head"):
            db.update("departments", d["id"], **{f"{r['position']}_id": uid})
    return {"summary": summary, "passwords": passwords, "new_departments": len(new_depts)}


# ---------------------------------------------------------------- audit log integrity
@api(*auth.READ_ALL)
async def audit_verify(request, user):
    out = await run_in_threadpool(db.verify_audit)
    return {**out, "guard": db.audit_guard_state()}


routes = [
    R("/api/admin/cost-centers", cost_centers),
    R("/api/admin/cost-centers", add_cost_center, ["POST"]),
    R("/api/admin/cost-centers/{id}", update_cost_center, ["PATCH"]),
    R("/api/admin/users/import", import_people, ["POST"]),
    R("/api/admin/audit/verify", audit_verify),
]
