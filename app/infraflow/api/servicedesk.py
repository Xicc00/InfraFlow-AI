"""General-affairs requests on forms: employees ask, approvers decide, the Admin desk fulfils (servicedesk.py)."""
from starlette.concurrency import run_in_threadpool

from .. import auth, db, servicedesk as sd
from .common import HTTPError, R, api, body, must, pid
from .receipts import save_image, save_pdf


def _request(rid, user):
    r = must(db.q1("SELECT * FROM service_requests WHERE id=?", rid), "Request not found.")
    if not sd.visible(r, user):
        raise HTTPError(404, "Request not found.")
    return r


@api("any")
async def list_types(request, user):
    every = request.query_params.get("all") and user["role"] == "admin"
    return sd.types(active_only=not every)


@api("admin")
async def create_type(request, user):
    b = await body(request)
    try:
        cols = sd.clean_type(b)
    except ValueError as e:
        raise HTTPError(400, str(e))
    sort = (db.val("SELECT MAX(sort) FROM request_types") or 0) + 1
    tid = db.insert("request_types", **cols, sort=sort, created_by=user["id"], created_at=db.now_s(), updated_at=db.now_s())
    db.audit(user["id"], "create", "request_type", tid, cols["name"])
    return sd.type_out(db.q1("SELECT * FROM request_types WHERE id=?", tid))


@api("admin")
async def update_type(request, user):
    t = must(db.q1("SELECT * FROM request_types WHERE id=?", pid(request)), "Form not found.")
    b = await body(request)
    try:
        cols = sd.clean_type(b, t)
    except ValueError as e:
        raise HTTPError(400, str(e))
    db.update("request_types", t["id"], **cols, updated_at=db.now_s())
    db.audit(user["id"], "update", "request_type", t["id"], cols["name"])
    return sd.type_out(db.q1("SELECT * FROM request_types WHERE id=?", t["id"]))


@api("any")
async def suggest(request, user):
    b = await body(request)
    return {"suggestion": await run_in_threadpool(sd.suggest, str(b.get("text") or "")[:1500], user["id"])}


@api("any")
async def list_requests(request, user):
    qp = request.query_params
    if qp.get("desk"):
        if user["role"] != "admin":
            raise HTTPError(403, "Only the Admin desk sees every request.")
        st = qp.get("status") or "active"
        where = {"active": "status IN ('open','in_progress')", "approval": "status='approval'", "done": "status IN ('done','rejected','cancelled')"}.get(st, "1=1")
        rows = db.q(f"SELECT * FROM service_requests WHERE {where} ORDER BY status='open' DESC, id DESC LIMIT 200")  # nosec B608 # where from a fixed map
    elif qp.get("approvals"):
        rows = db.q("SELECT * FROM service_requests WHERE approver_id=? AND status='approval' ORDER BY id", user["id"])
    else:
        rows = db.q("SELECT * FROM service_requests WHERE user_id=? ORDER BY id DESC LIMIT 200", user["id"])
    return [sd.request_out(r, user) for r in rows]


@api("any")
async def create_request(request, user):
    b = await body(request)
    t = db.q1("SELECT * FROM request_types WHERE id=? AND active=1", int(b.get("type_id") or 0))
    if not t:
        raise HTTPError(400, "Choose a form.")
    try:
        rid = sd.create(user, t, b.get("values") or {})
    except ValueError as e:
        raise HTTPError(400, str(e))
    return sd.request_out(db.q1("SELECT * FROM service_requests WHERE id=?", rid), user, full=True)


@api("any")
async def get_request(request, user):
    r = _request(pid(request), user)
    if r["user_id"] == user["id"] and not r["seen"]:
        db.update("service_requests", r["id"], seen=1)
    return sd.request_out(r, user, full=True)


@api("any")
async def decide_request(request, user):
    r = _request(pid(request), user)
    b = await body(request)
    try:
        sd.decide(r, user, b.get("decision"), str(b.get("comment") or ""))
    except PermissionError as e:
        raise HTTPError(403, str(e))
    except ValueError as e:
        raise HTTPError(400, str(e))
    return sd.request_out(db.q1("SELECT * FROM service_requests WHERE id=?", r["id"]), user, full=True)


@api("admin")
async def work_request(request, user):
    r = _request(pid(request), user)
    b = await body(request)
    name = None
    if b.get("pdf"):
        name, _, _ = save_pdf(b["pdf"])
    elif b.get("image"):
        name, _ = save_image(b["image"])
    try:
        sd.progress(r, user, b.get("action"), str(b.get("note") or ""), name)
    except ValueError as e:
        raise HTTPError(400, str(e))
    return sd.request_out(db.q1("SELECT * FROM service_requests WHERE id=?", r["id"]), user, full=True)


@api("any")
async def cancel_request(request, user):
    r = _request(pid(request), user)
    if r["user_id"] != user["id"] or r["status"] not in sd.OPEN:
        raise HTTPError(409, "This request can no longer be cancelled.")
    db.update("service_requests", r["id"], status="cancelled", approver_id=None, updated_at=db.now_s(), done_at=db.now_s())
    db.audit(user["id"], "cancel", "service_request", r["id"])
    return {"ok": True}


def badges(user):
    """Waiting for me as approver; open on the Admin desk; finished and not yet seen by the employee."""
    out = {"request_approvals": db.val("SELECT COUNT(*) FROM service_requests WHERE approver_id=? AND status='approval'", user["id"]) or 0,
           "request_updates": db.val("SELECT COUNT(*) FROM service_requests WHERE user_id=? AND seen=0", user["id"]) or 0}
    if user["role"] == "admin":
        out["desk_requests"] = db.val("SELECT COUNT(*) FROM service_requests WHERE status='open'") or 0
    return out


routes = [
    R("/api/request-types", list_types),
    R("/api/request-types", create_type, ["POST"]),
    R("/api/request-types/{id}", update_type, ["PATCH"]),
    R("/api/requests", list_requests),
    R("/api/requests", create_request, ["POST"]),
    R("/api/requests/suggest", suggest, ["POST"]),
    R("/api/requests/{id}", get_request),
    R("/api/requests/{id}/decide", decide_request, ["POST"]),
    R("/api/requests/{id}/work", work_request, ["POST"]),
    R("/api/requests/{id}/cancel", cancel_request, ["POST"]),
]
del auth
