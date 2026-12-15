"""Trip pre-approval (§2): the employee requests the trip with an estimate, the Direct Manager approves, the system
issues the Pre-Approval Number PA-YYYY-NNN. The expense report must use an approved number of the same employee, and
shows the estimate next to what was actually spent (§2.5: more than 20 % above the estimate → update the request).

The estimate is worked out by the rules, not by the AI: hotel cap of the destination × nights (§5), per diem × days
(§6), plus the transport and other costs (registration fees …) the employee enters.
"""
import datetime as dt
import re

from . import db, holidays, limits, notify, rules, services

LEAD_DAYS_OVERSEAS = 10            # §2.1: requested at least 10 business days before departure
CHANGE_TOLERANCE = 0.20            # §2.5: an estimate more than 20 % higher needs an updated request
STATUSES = ("submitted", "approved", "rejected", "cancelled")


def estimate(destination, overseas, start, end, travelers=1, transport=0, other=0):
    """Deterministic budget for a trip. Amounts in KRW."""
    s, e = rules.parse_date(start), rules.parse_date(end)
    if not s or not e or e < s:
        raise ValueError("Enter the start and end date of the trip.")
    travelers = max(1, min(50, int(travelers or 1)))
    days = (e - s).days + 1
    nights = days - 1
    korea, loc = rules.loc_info({"city": destination or "", "currency": "KRW" if not overseas else "USD"})
    if overseas and korea:
        loc = "Overseas Other"
    cap = round(rules.cap_krw(loc, s))
    pd = rules.per_diem({"start_date": str(s), "end_date": str(e), "overseas": overseas, "destination": destination})
    hotel = cap * nights * travelers
    per_diem = round(pd["total_krw"]) * travelers
    transport, other = max(0, int(transport or 0)), max(0, int(other or 0))
    return {"days": days, "nights": nights, "travelers": travelers, "location": loc, "hotel_cap": cap, "per_diem_rate": round(pd["rate_krw"]),
            "hotel": hotel, "per_diem": per_diem, "transport": transport, "other": other,
            "total": hotel + per_diem + transport + other}


def lead_days(start, today=None):
    s = rules.parse_date(start)
    return holidays.business_days_between(today or db.today(), s) if s else None


def needs_pa(overseas, total):
    return bool(overseas) or total > limits.get("pa_domestic")      # §2.1 / §2.2


def approver(user, day=None):
    """The Direct Manager of the employee's department (a manager asks the Department Head), with the delegate rule."""
    d = db.q1("SELECT * FROM departments WHERE id=?", user["department_id"]) or {}
    uid = d.get("manager_id") if d.get("manager_id") not in (None, user["id"]) else d.get("head_id")
    if uid in (None, user["id"]):
        uid = db.get_setting("finance_director_id")
    if not uid or uid == user["id"]:
        return None, None
    return services.effective_approver(uid, day or db.today(), user["id"])


PA_RE = re.compile(r"^PA-(\d{4})-(\d{3,6})$")        # PA-2026-101 … PA-2026-999, then PA-2026-1000 and on


def next_code(year, conn=None):
    """The next Pre-Approval Number of the year. Pass the transaction's connection so reading the highest number and
    writing the next one cannot interleave with another approval."""
    run = (lambda sql, *p: [dict(r) for r in conn.execute(sql, p).fetchall()]) if conn is not None else db.q
    rows = run("SELECT code FROM trip_requests WHERE code LIKE ?", f"PA-{year}-%")
    used = [int(m.group(2)) for r in rows if (m := PA_RE.match(r["code"] or ""))]
    return f"PA-{year}-{max(used, default=100) + 1:03d}"


def by_code(code):
    code = (code or "").strip().upper()
    return db.q1("SELECT * FROM trip_requests WHERE code=?", code) if code else None


def out(t, viewer=None):
    t = dict(t)
    names = {u["id"]: u["name"] for u in db.q("SELECT id, name FROM users WHERE id IN (?,?,?)", t["user_id"], t.get("approver_id"), t.get("on_behalf_of"))}
    t["employee"] = names.get(t["user_id"])
    t["approver"] = names.get(t.get("approver_id"))
    t["behalf_name"] = names.get(t.get("on_behalf_of"))
    t["report"] = db.q1("SELECT id, code, status, title FROM reports WHERE preapproval=? AND user_id=? ORDER BY id DESC LIMIT 1", t["code"], t["user_id"]) if t.get("code") else None
    t["lead_days"] = lead_days(t["start_date"])
    t["personal_days"] = [d.isoformat() for d in rules.personal_days({"start": rules.parse_date(t["start_date"]), "end": rules.parse_date(t["end_date"]),
                                                                      "travel_start": rules.parse_date(t.get("travel_start")),
                                                                      "travel_end": rules.parse_date(t.get("travel_end"))})]
    t["late_request"] = bool(t["overseas"]) and t["status"] == "submitted" and (t["lead_days"] or 0) < LEAD_DAYS_OVERSEAS
    if viewer:
        t["can_decide"] = t["status"] == "submitted" and t.get("approver_id") == viewer["id"]
        t["can_edit"] = t["user_id"] == viewer["id"] and t["status"] in ("submitted", "approved") and not (t["report"] and t["report"]["status"] != "draft")
    return t


def _clean(b, user):
    vals = {"purpose": (b.get("purpose") or "").strip()[:300], "destination": (b.get("destination") or "").strip()[:120],
            "overseas": 1 if b.get("overseas") else 0, "start_date": str(b.get("start_date") or "")[:10], "end_date": str(b.get("end_date") or "")[:10],
            "travelers": max(1, min(50, int(b.get("travelers") or 1))), "cost_center": (b.get("cost_center") or user.get("cost_center") or "").strip()[:20]}
    for k in ("travel_start", "travel_end"):
        v = str(b.get(k) or "")[:10]
        vals[k] = v if rules.parse_date(v) else None
    s, e = rules.parse_date(vals["start_date"]), rules.parse_date(vals["end_date"])
    if vals["travel_start"] and s and rules.parse_date(vals["travel_start"]) > s:
        raise ValueError("The travel start cannot be after the first business day — personal days come before or after the business dates (§18.1).")
    if vals["travel_end"] and e and rules.parse_date(vals["travel_end"]) < e:
        raise ValueError("The travel end cannot be before the last business day — personal days come before or after the business dates (§18.1).")
    if vals["travel_start"] == vals["start_date"]:
        vals["travel_start"] = None
    if vals["travel_end"] == vals["end_date"]:
        vals["travel_end"] = None
    if not vals["purpose"] or not vals["destination"]:
        raise ValueError("Enter the business purpose and the destination (§2.4).")
    if not re.match(r"^CC-\d{4}$", vals["cost_center"]):
        raise ValueError("Enter the Cost Center Code as CC- and 4 digits (§11).")
    est = estimate(vals["destination"], vals["overseas"], vals["start_date"], vals["end_date"], vals["travelers"], b.get("est_transport"), b.get("est_other"))
    if rules.parse_date(vals["start_date"]) < db.today():
        raise ValueError("Pre-approval is requested before the trip (§2.1). For a trip already made, ask your Department Head (§2.3).")
    vals.update(est_transport=est["transport"], est_hotel=est["hotel"], est_per_diem=est["per_diem"], est_other=est["other"], est_total=est["total"])
    return vals


def create(user, b, at=None):
    vals = _clean(b, user)
    appr, behalf = approver(user)
    if not appr:
        raise ValueError("No approver is set up for your department — ask the Admin desk.")
    ts = (at or db.now()).isoformat(timespec="seconds")
    tid = db.insert("trip_requests", user_id=user["id"], department_id=user["department_id"], status="submitted", approver_id=appr,
                    on_behalf_of=behalf, created_at=ts, updated_at=ts, **vals)
    db.audit(user["id"], "request", "trip", tid, f"{vals['destination']} {vals['start_date']}")
    notify.send(appr, "trip_request", f"/approvals?tab=trips", at=at, name=user["name"], destination=vals["destination"],
                start=vals["start_date"], end=vals["end_date"], total=rules.fmt(vals["est_total"]))
    return tid


def update(t, user, b):
    """§2.5: a change of dates or destination, or an estimate more than 20 % higher, goes back to the approver; the
    Pre-Approval Number stays the same."""
    if t["user_id"] != user["id"] or t["status"] not in ("submitted", "approved"):
        raise PermissionError("This request cannot be changed.")
    vals = _clean({**t, **b}, user)
    changed = (vals["start_date"], vals["end_date"], vals["destination"].lower(), vals["travel_start"], vals["travel_end"]) != \
        (t["start_date"], t["end_date"], (t["destination"] or "").lower(), t.get("travel_start"), t.get("travel_end"))
    higher = vals["est_total"] > t["est_total"] * (1 + CHANGE_TOLERANCE)
    again = t["status"] == "approved" and (changed or higher)
    cols = dict(vals, updated_at=db.now_s())
    if again:
        appr, behalf = approver(user)
        cols.update(status="submitted", approver_id=appr, on_behalf_of=behalf, decided_at=None, comment=None)
        notify.send(appr, "trip_changed", "/approvals?tab=trips", name=user["name"], destination=vals["destination"], code=t["code"],
                    total=rules.fmt(vals["est_total"]))
    db.update("trip_requests", t["id"], **cols)
    db.audit(user["id"], "update", "trip", t["id"], "sent for approval again" if again else "updated")
    return again


def decide(t, user, decision, comment="", at=None):
    if t["status"] != "submitted" or t["approver_id"] != user["id"]:
        raise PermissionError("This request is not waiting for you.")
    if decision not in ("approve", "reject"):
        raise ValueError("Choose approve or reject.")
    comment = (comment or "").strip()[:500]
    if decision == "reject" and len(comment) < 3:
        raise ValueError("Say why, so the employee can plan again.")
    ts = (at or db.now()).isoformat(timespec="seconds")
    if decision == "approve":
        with db.tx() as c:                     # number and approval together: two managers approving at once get two numbers
            code = t["code"] or next_code((at or db.now()).year, c)
            done = c.execute("UPDATE trip_requests SET status='approved', code=?, decided_at=?, comment=?, updated_at=? WHERE id=? AND status='submitted'",
                             (code, ts, comment or None, ts, t["id"])).rowcount
        if not done:
            raise PermissionError("This request is not waiting for you.")
        notify.send(t["user_id"], "trip_approved", "/reports", at=at, code=code, destination=t["destination"], start=t["start_date"])
    else:
        db.update("trip_requests", t["id"], status="rejected", decided_at=ts, comment=comment, updated_at=ts)
        notify.send(t["user_id"], "trip_rejected", "/reports", at=at, destination=t["destination"], comment=comment)
    db.audit(user["id"], decision, "trip", t["id"], comment)
    return db.q1("SELECT * FROM trip_requests WHERE id=?", t["id"])


def cancel(t, user):
    if t["user_id"] != user["id"] or t["status"] not in ("submitted", "approved"):
        raise PermissionError("This request cannot be cancelled.")
    if db.q1("SELECT id FROM reports WHERE preapproval=? AND user_id=? AND status!='draft'", t["code"] or "-", user["id"]):
        raise ValueError("A submitted report uses this pre-approval.")
    db.update("trip_requests", t["id"], status="cancelled", updated_at=db.now_s())
    db.audit(user["id"], "cancel", "trip", t["id"])


def start_report(t, user):
    """A draft report filled in from the approved pre-approval."""
    if t["user_id"] != user["id"] or t["status"] != "approved":
        raise ValueError("Only an approved pre-approval of your own can start a report.")
    have = db.q1("SELECT id FROM reports WHERE preapproval=? AND user_id=?", t["code"], user["id"])
    if have:
        return have["id"]
    title = f"{t['destination']} — {t['purpose']}"[:120]
    return services.new_report(user_id=user["id"], department_id=user["department_id"], title=title,
                     purpose=t["purpose"], destination=t["destination"], overseas=t["overseas"], start_date=t["start_date"],
                     end_date=t["end_date"], travel_start=t.get("travel_start"), travel_end=t.get("travel_end"),
                     cost_center=t["cost_center"], preapproval=t["code"], meals_provided=0, status="draft", created_at=db.now_s(), seen=1)


def budget_vs_actual(t, report, expenses, per_diem_total):
    """Estimate per group next to what the report claims (§2.5)."""
    groups = {"transport": ("Airfare", "Taxi", "Public Transport"), "hotel": ("Hotel",), "other": ("Meal", "Client Entertainment", "Other")}
    actual = {g: sum(e.get("amount_krw") or 0 for e in expenses if e.get("category") in cats) for g, cats in groups.items()}
    actual["per_diem"] = per_diem_total
    est = {"transport": t["est_transport"], "hotel": t["est_hotel"], "per_diem": t["est_per_diem"], "other": t["est_other"]}
    rows = [{"group": g, "estimate": est[g], "actual": actual[g], "diff": actual[g] - est[g]} for g in ("transport", "hotel", "per_diem", "other")]
    total_a = sum(r["actual"] for r in rows)
    return {"code": t["code"], "rows": rows, "estimate": t["est_total"], "actual": total_a,
            "pct": round((total_a - t["est_total"]) * 100 / t["est_total"]) if t["est_total"] else None,
            "over": bool(t["est_total"]) and total_a > t["est_total"] * (1 + CHANGE_TOLERANCE)}


def pending_for(uid):
    return db.val("SELECT COUNT(*) FROM trip_requests WHERE approver_id=? AND status='submitted'", uid) or 0


def seed_for_report(rep, user, approver_id, requested_at, decided_at, expenses=None):
    """Demo history: the approved pre-approval behind a seeded report, with an estimate the report stays within."""
    est = estimate(rep["destination"], rep["overseas"], rep["start_date"], rep["end_date"])
    exp = expenses or []
    transport = sum(e.get("amount_krw") or 0 for e in exp if e.get("category") in ("Airfare", "Taxi", "Public Transport"))
    hotel = max(est["hotel"], sum(e.get("amount_krw") or 0 for e in exp if e.get("category") == "Hotel"))
    other = sum(e.get("amount_krw") or 0 for e in exp if e.get("category") in ("Meal", "Client Entertainment", "Other"))
    transport, other = round(transport * 1.05 / 1000) * 1000, round(other * 1.05 / 1000) * 1000
    total = hotel + est["per_diem"] + transport + other
    return db.insert("trip_requests", code=rep["preapproval"], user_id=user["id"], department_id=user["department_id"],
                     purpose=rep["purpose"], destination=rep["destination"], overseas=rep["overseas"], start_date=rep["start_date"],
                     end_date=rep["end_date"], travelers=1, cost_center=rep["cost_center"], est_transport=transport, est_hotel=hotel,
                     est_per_diem=est["per_diem"], est_other=other, est_total=total, status="approved", approver_id=approver_id,
                     created_at=requested_at, decided_at=decided_at, updated_at=decided_at)
