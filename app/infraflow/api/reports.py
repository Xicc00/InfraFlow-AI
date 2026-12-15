"""③ Expense reports and the approval line (Manager → Department Head → Finance Director)."""
from starlette.concurrency import run_in_threadpool

from .. import config, db, rules, services
from .common import HTTPError, api, body, pid, must, R


def editable_report(rid, user):
    r = must(db.q1("SELECT * FROM reports WHERE id=? AND user_id=?", rid, user["id"]), "Report not found.")
    if r["status"] not in ("draft", "returned"):
        raise HTTPError(409, "This report is already submitted.")
    return r


REPORT_FIELDS = ("title", "purpose", "destination", "start_date", "end_date", "travel_start", "travel_end", "cost_center", "preapproval")


def clean_report_fields(b, current=None):
    out = {k: str(b[k]).strip()[:200] for k in REPORT_FIELDS if k in b and b[k] is not None}
    for k in ("start_date", "end_date", "travel_start", "travel_end"):
        if k in out and out[k] and not rules.parse_date(out[k]):
            raise HTTPError(400, f"Invalid {k.replace('_', ' ')}.")
    for k in ("travel_start", "travel_end"):
        if k in out and not out[k]:
            out[k] = None
    check_travel_dates({**(current or {}), **out})
    if "overseas" in b:
        out["overseas"] = 1 if b["overseas"] else 0
    if "meals_provided" in b:
        out["meals_provided"] = max(0, int(b["meals_provided"] or 0))
    if "cost_center" in out:
        out["cost_center"] = out["cost_center"].upper()
    if "preapproval" in out:
        out["preapproval"] = out["preapproval"].upper()
    return out


def check_travel_dates(v):
    """§18.1: personal days come before or after the business dates, never inside them."""
    s, e = rules.parse_date(v.get("start_date")), rules.parse_date(v.get("end_date"))
    t0, t1 = rules.parse_date(v.get("travel_start")), rules.parse_date(v.get("travel_end"))
    if s and t0 and t0 > s:
        raise HTTPError(400, "The travel start cannot be after the first business day — personal days come before or after the business dates (§18.1).")
    if e and t1 and t1 < e:
        raise HTTPError(400, "The travel end cannot be before the last business day — personal days come before or after the business dates (§18.1).")


@api("any")
async def list_reports(request, user):
    return [services.report_out(r, user) for r in db.q("SELECT * FROM reports WHERE user_id=? ORDER BY id DESC", user["id"])]


@api("any")
async def create_report(request, user):
    b = clean_report_fields(await body(request))
    b.setdefault("cost_center", user["cost_center"] or "")
    rid = services.new_report(user_id=user["id"], department_id=user["department_id"], status="draft", created_at=db.now_s(), **b)
    db.audit(user["id"], "create", "report", rid)
    return services.report_out(db.q1("SELECT * FROM reports WHERE id=?", rid), user, full=True)


@api("any")
async def get_report(request, user):
    r = must(db.q1("SELECT * FROM reports WHERE id=?", pid(request)))
    if not services.can_view(r, user):
        raise HTTPError(403, "You don't have access to this report.")
    if r["user_id"] == user["id"] and not r["seen"]:
        db.update("reports", r["id"], seen=1)
    return services.report_out(r, user, full=True)


@api("any")
async def update_report(request, user):
    r = editable_report(pid(request), user)
    db.update("reports", r["id"], **clean_report_fields(await body(request), r))
    for e in db.q("SELECT id FROM expenses WHERE report_id=?", r["id"]):
        services.recheck_expense(e["id"])
    return services.report_out(db.q1("SELECT * FROM reports WHERE id=?", r["id"]), user, full=True)


@api("any")
async def delete_report(request, user):
    r = must(db.q1("SELECT * FROM reports WHERE id=? AND user_id=?", pid(request), user["id"]))
    if r["status"] != "draft":
        raise HTTPError(409, "Only drafts can be deleted.")
    db.ex("UPDATE expenses SET report_id=NULL WHERE report_id=?", r["id"])
    db.ex("DELETE FROM reports WHERE id=?", r["id"])
    return {"ok": True}


@api("any")
async def submit_report(request, user):
    r = editable_report(pid(request), user)
    b = await body(request)
    note = (b.get("note") or "").strip()[:1000]
    for e in db.q("SELECT id FROM expenses WHERE report_id=?", r["id"]):
        services.recheck_expense(e["id"])
    pre = services.precheck(r)
    if any(i["id"] == "CURRENCY" for i in pre["items"]):          # a line without an exchange rate would count as 0 KRW
        raise HTTPError(422, "A line has a currency without an exchange rate. Correct the currency, or ask Finance to add the rate (Accounting setup → Exchange rates).", precheck=pre)
    if pre["errors"] and len(note) < 5:
        raise HTTPError(422, f"{pre['errors']} error(s) found. Fix them, or explain in a note to your approver.", precheck=pre)
    await run_in_threadpool(services.submit, r, user, note)
    db.audit(user["id"], "submit", "report", r["id"])
    return services.report_out(db.q1("SELECT * FROM reports WHERE id=?", r["id"]), user, full=True)


@api("any")
async def list_approvals(request, user):
    status = request.query_params.get("status", "pending")
    cond = "a.decision IS NULL" if status == "pending" else "a.decision IS NOT NULL"
    rows = db.q(f"""SELECT a.id AS approval_id, a.step, a.label, a.decision, a.comment, a.created_at AS waiting_since, a.decided_at,
                           (SELECT name FROM users WHERE id=a.on_behalf_of) AS behalf_name, (SELECT name FROM users WHERE id=a.escalated_from) AS escalated_from_name,
                           r.id, r.code, r.title, r.destination, r.start_date, r.end_date, r.overseas, r.total_krw, r.ai_rec, r.ai_summary,
                           r.ai_feedback, r.ai_checks, r.note, r.status, u.name AS employee, d.name AS department
                    FROM approvals a JOIN reports r ON r.id=a.report_id JOIN users u ON u.id=r.user_id
                    LEFT JOIN departments d ON d.id=r.department_id
                    WHERE a.approver_id=? AND {cond} ORDER BY a.id {'ASC' if status == 'pending' else 'DESC'} LIMIT 60""", user["id"])
    for x in rows:
        raw = db.jload(x.pop("ai_checks"), {})
        with rules.voice("approver"):
            pre = rules.localize_pre(raw)
        x["errors"], x["warnings"], x["chain"] = pre.get("errors", 0), pre.get("warnings", 0), pre.get("chain", [])
        x["flags"] = [i for i in pre.get("items", []) if i["sev"] in ("error", "warn")][:4]
        if raw:
            x["ai_summary"] = services.summary_for(x, raw, x["employee"])
        x["waiting_days"] = services.overdue(x["waiting_since"]) if x["decision"] is None else None
        x["overdue"] = (x["waiting_days"] or 0) > config.ESCALATE_AFTER_DAYS
    return rows


@api("any")
async def decide(request, user):
    a = must(db.q1("SELECT * FROM approvals WHERE id=? AND approver_id=?", pid(request), user["id"]))
    if a["decision"]:
        raise HTTPError(409, "Already decided.")
    b = await body(request)
    d = b.get("decision")
    if d not in ("approve", "return", "reject"):
        raise HTTPError(400, "Invalid decision.")
    comment = (b.get("comment") or "").strip()[:1000]
    if d != "approve" and len(comment) < 3:
        raise HTTPError(400, "Please tell the employee why.")
    services.decide(a, user, d, comment)
    db.audit(user["id"], d, "report", a["report_id"], comment)
    return services.report_out(db.q1("SELECT * FROM reports WHERE id=?", a["report_id"]), user, full=True)


@api("any")
async def report_feedback(request, user):
    r = must(db.q1("SELECT * FROM reports WHERE id=?", pid(request)))
    if not db.q1("SELECT id FROM approvals WHERE report_id=? AND approver_id=?", r["id"], user["id"]):
        raise HTTPError(403, "Only approvers can rate the recommendation.")
    v = (await body(request)).get("value")
    db.update("reports", r["id"], ai_feedback=1 if v == 1 else -1 if v == -1 else None)
    return {"ok": True}


routes = [
    R("/api/reports", list_reports),
    R("/api/reports", create_report, ["POST"]),
    R("/api/reports/{id}", get_report),
    R("/api/reports/{id}", update_report, ["PATCH"]),
    R("/api/reports/{id}", delete_report, ["DELETE"]),
    R("/api/reports/{id}/submit", submit_report, ["POST"]),
    R("/api/reports/{id}/feedback", report_feedback, ["POST"]),
    R("/api/approvals", list_approvals),
    R("/api/approvals/{id}/decide", decide, ["POST"]),
]
