"""Annual budgets per cost center (a department's or a project's), set by Finance, and how much of each is used.

used = reports approved or paid in that year (by the trip's start date)
pending = reports waiting for approval
committed = approved pre-approvals (§2) without a submitted report yet, at their estimate
An approver opening a report sees what approving it does to the budget: from 80 % a warning, above 100 % an alert."""
from . import db

WARN_PCT = 80


def year_of(date) -> int:
    try:
        return int(str(date)[:4])
    except (TypeError, ValueError):
        return db.today().year


def cost_centers():
    """Every cost center the company uses: the departments' and the projects'."""
    out = {}
    for d in db.q("SELECT id, name, cost_center, manager_id, head_id FROM departments WHERE cost_center IS NOT NULL AND cost_center<>'' ORDER BY id"):
        out.setdefault(d["cost_center"].upper(), {"code": d["cost_center"].upper(), "name": d["name"], "kind": "department", "department_id": d["id"],
                                                  "owners": {d["manager_id"], d["head_id"]} - {None}})
    for c in db.q("SELECT code, name, owner_id, department_id, active FROM cost_centers ORDER BY code"):
        if c["active"] or c["code"] not in out:
            out.setdefault(c["code"].upper(), {"code": c["code"].upper(), "name": c["name"], "kind": "project", "department_id": c["department_id"],
                                               "owners": {c["owner_id"]} - {None}})
    return out


def usage(code, year, exclude_report=None):
    code, y = (code or "").upper(), str(int(year))
    rows = db.q("""SELECT status, COALESCE(SUM(total_krw),0) AS n FROM reports WHERE UPPER(cost_center)=? AND SUBSTR(start_date,1,4)=?
                   AND status IN ('submitted','approved','paid') AND id IS NOT ? GROUP BY status""", code, y, exclude_report)
    by = {r["status"]: int(r["n"] or 0) for r in rows}
    committed = db.val("""SELECT COALESCE(SUM(t.est_total),0) FROM trip_requests t WHERE UPPER(t.cost_center)=? AND SUBSTR(t.start_date,1,4)=?
                          AND t.status='approved' AND NOT EXISTS (SELECT 1 FROM reports r WHERE r.preapproval=t.code
                          AND r.status IN ('submitted','approved','paid'))""", code, y) or 0
    return {"used": by.get("approved", 0) + by.get("paid", 0), "pending": by.get("submitted", 0), "committed": int(committed)}


def amount(code, year):
    r = db.q1("SELECT amount_krw FROM budgets WHERE cost_center=? AND year=?", (code or "").upper(), int(year))
    return int(r["amount_krw"]) if r and r["amount_krw"] else None


def overview(year, only=None):
    """One row per cost center with a budget or spending this year. only: the codes a manager may see."""
    out = []
    for code, cc in cost_centers().items():
        if only is not None and code not in only:
            continue
        b, u = amount(code, year), usage(code, year)
        if b is None and not any(u.values()):
            out.append({**_row(cc), "budget": None, **u, "pct": None, "level": "none"})
            continue
        spent = u["used"] + u["pending"] + u["committed"]
        pct = round(spent * 100 / b) if b else None
        out.append({**_row(cc), "budget": b, **u, "remaining": (b - spent) if b else None, "pct": pct, "level": level(pct)})
    return out


def _row(cc):
    return {k: cc[k] for k in ("code", "name", "kind", "department_id")}


def level(pct):
    if pct is None:
        return "none"
    return "over" if pct > 100 else "warn" if pct >= WARN_PCT else "ok"


def for_report(r):
    """What approving this report does to its cost center's budget, or None when no budget is set."""
    code, year = (r.get("cost_center") or "").upper(), year_of(r.get("start_date"))
    b = amount(code, year)
    if not b:
        return None
    u = usage(code, year, exclude_report=r["id"])
    before = u["used"] + u["pending"] + u["committed"]
    after = before + int(r.get("total_krw") or 0)
    pct_after = round(after * 100 / b)
    return {"code": code, "year": year, "budget": b, "before": before, "after": after, "pct_before": round(before * 100 / b),
            "pct_after": pct_after, "level": level(pct_after), "committed": u["committed"]}


def visible_codes(user):
    """None = all; otherwise the cost centers a manager answers for (their departments' and the projects they own)."""
    from . import auth
    if user["role"] in auth.READ_ALL + ("finance",):
        return None
    mine = set()
    for code, cc in cost_centers().items():
        if user["id"] in cc["owners"]:
            mine.add(code)
    return mine


def set_amount(code, year, krw, user_id):
    code = (code or "").upper()
    if krw is None:
        db.ex("DELETE FROM budgets WHERE cost_center=? AND year=?", code, int(year))
    elif db.q1("SELECT id FROM budgets WHERE cost_center=? AND year=?", code, int(year)):
        db.ex("UPDATE budgets SET amount_krw=?, updated_by=?, updated_at=? WHERE cost_center=? AND year=?", int(krw), user_id, db.now_s(), code, int(year))
    else:
        db.insert("budgets", cost_center=code, year=int(year), amount_krw=int(krw), updated_by=user_id, updated_at=db.now_s())
    db.audit(user_id, "budget", "cost_center", None, f"{code} {year}: {krw if krw is not None else 'removed'}")
