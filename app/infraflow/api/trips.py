"""Trip pre-approval (§2): request with an estimate → the manager approves → the system issues PA-YYYY-NNN."""
from .. import db, trips
from .common import HTTPError, api, body, pid, must, R


def _get(request):
    return must(db.q1("SELECT * FROM trip_requests WHERE id=?", pid(request)))


@api("any")
async def trip_list(request, user):
    """Mine, and — for approvers — the requests waiting for me and the ones I decided."""
    mine = db.q("SELECT * FROM trip_requests WHERE user_id=? ORDER BY id DESC LIMIT 40", user["id"])
    to_me = db.q("""SELECT * FROM trip_requests WHERE approver_id=? AND user_id!=? ORDER BY (status='submitted') DESC, id DESC LIMIT 40""",
                 user["id"], user["id"])
    return {"mine": [trips.out(t, user) for t in mine], "to_me": [trips.out(t, user) for t in to_me],
            "lead_days_overseas": trips.LEAD_DAYS_OVERSEAS}


@api("any")
async def trip_estimate(request, user):
    b = await body(request)
    try:
        est = trips.estimate(b.get("destination"), b.get("overseas"), b.get("start_date"), b.get("end_date"), b.get("travelers"),
                             b.get("est_transport"), b.get("est_other"))
    except (ValueError, TypeError) as e:
        raise HTTPError(400, str(e) if isinstance(e, ValueError) else "Enter the trip dates.")
    est["lead_days"] = trips.lead_days(b.get("start_date"))
    est["needs_pa"] = trips.needs_pa(b.get("overseas"), est["total"])
    est["late"] = bool(b.get("overseas")) and (est["lead_days"] or 0) < trips.LEAD_DAYS_OVERSEAS
    return est


@api("any")
async def trip_create(request, user):
    try:
        tid = trips.create(user, await body(request))
    except ValueError as e:
        raise HTTPError(400, str(e))
    return trips.out(db.q1("SELECT * FROM trip_requests WHERE id=?", tid), user)


@api("any")
async def trip_update(request, user):
    t = _get(request)
    b = await body(request)
    try:
        if b.get("cancel"):
            trips.cancel(t, user)
            again = False
        else:
            again = trips.update(t, user, b)
    except PermissionError as e:
        raise HTTPError(403, str(e))
    except ValueError as e:
        raise HTTPError(400, str(e))
    return {**trips.out(db.q1("SELECT * FROM trip_requests WHERE id=?", t["id"]), user), "sent_again": again}


@api("any")
async def trip_decide(request, user):
    t = _get(request)
    b = await body(request)
    try:
        t = trips.decide(t, user, b.get("decision"), b.get("comment"))
    except PermissionError as e:
        raise HTTPError(403, str(e))
    except ValueError as e:
        raise HTTPError(400, str(e))
    return trips.out(t, user)


@api("any")
async def trip_report(request, user):
    t = _get(request)
    if t["user_id"] != user["id"]:
        raise HTTPError(403, "You don't have access to this request.")
    try:
        rid = trips.start_report(t, user)
    except ValueError as e:
        raise HTTPError(400, str(e))
    db.audit(user["id"], "create", "report", rid, f"from {t['code']}")
    return {"report_id": rid}


routes = [
    R("/api/trips", trip_list),
    R("/api/trips", trip_create, ["POST"]),
    R("/api/trips/estimate", trip_estimate, ["POST"]),
    R("/api/trips/{id}", trip_update, ["PATCH"]),
    R("/api/trips/{id}/decide", trip_decide, ["POST"]),
    R("/api/trips/{id}/report", trip_report, ["POST"]),
]
