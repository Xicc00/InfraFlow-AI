"""Business logic shared by the API and the demo seed: expenses, reports, approval routing."""
import datetime as dt
import json

from . import ai, auth, db, rules


class Forbidden(Exception):
    pass


# ---------------- expenses ----------------
def has_receipt(e) -> bool:
    extra = e.get("extra") if isinstance(e.get("extra"), dict) else db.jload(e.get("extra"), {})
    return bool(e.get("receipt")) or bool(extra.get("receiptOnFile"))


def receipt_url(name):
    return f"/api/files/{name}?s={auth.sign(name)}" if name else None


def expense_out(e):
    e = dict(e)
    e["extra"] = db.jload(e.get("extra"), {})
    e["checks"] = db.jload(e.get("checks"), [])
    e["receipt_url"] = receipt_url(e.get("receipt"))
    e["verdict"] = rules.verdict(e["checks"])[0]
    return e


def trip_of(report):
    if not report:
        return None
    s, e = rules.parse_date(report.get("start_date")), rules.parse_date(report.get("end_date"))
    return {"start": s, "end": e} if s and e else None


def compute_checks(fields, extra, user_id, receipt, receipt_hash, report=None, exclude_id=None, today=None):
    others = db.q("SELECT id,merchant,date,amount,receipt_hash FROM expenses WHERE user_id=? AND id IS NOT ?", user_id, exclude_id)
    return rules.check_expense(fields, extra or {}, today or db.today(),
                               has_receipt=bool(receipt) or bool((extra or {}).get("receiptOnFile")),
                               others=others, receipt_hash=receipt_hash, trip=trip_of(report))


def save_expense(user, fields, extra, receipt=None, receipt_hash=None, source="Manual entry", report=None, created_at=None, log=True, csat=None):
    f = rules.normalize(fields, db.today())
    krw = rules.to_krw(f["total"], f["currency"]) or 0
    checks = compute_checks(f, extra, user["id"], receipt, receipt_hash, report)
    eid = db.insert("expenses", report_id=report["id"] if report else None, user_id=user["id"], merchant=f["merchant"], date=f["date"],
                    time=f["time"], amount=f["total"], currency=f["currency"], amount_krw=krw, category=f["category"], city=f["city"],
                    nights=f["nights"], persons=f["persons"], extra=json.dumps(extra or {}, ensure_ascii=False), receipt=receipt,
                    receipt_hash=receipt_hash, source=source, checks=json.dumps(checks, ensure_ascii=False), created_at=created_at or db.now_s())
    if log:
        issues = sorted({c["id"] for c in checks if c["sev"] in ("error", "warn")})
        db.insert("checks_log", user_id=user["id"], department_id=user["department_id"], expense_id=eid, issues=json.dumps(issues),
                  passed=0 if issues else 1, csat=csat, created_at=created_at or db.now_s())
    return eid


def recheck_expense(eid):
    e = db.q1("SELECT * FROM expenses WHERE id=?", eid)
    report = db.q1("SELECT * FROM reports WHERE id=?", e["report_id"]) if e["report_id"] else None
    f = {"merchant": e["merchant"], "date": e["date"], "time": e["time"], "total": e["amount"], "currency": e["currency"],
         "category": e["category"], "city": e["city"], "nights": e["nights"], "persons": e["persons"]}
    checks = compute_checks(f, db.jload(e["extra"], {}), e["user_id"], e["receipt"], e["receipt_hash"], report, exclude_id=eid)
    db.update("expenses", eid, checks=json.dumps(checks, ensure_ascii=False))


# ---------------- reports ----------------
def report_expenses(rid):
    return [expense_out(e) for e in db.q("SELECT * FROM expenses WHERE report_id=? ORDER BY date, id", rid)]


def precheck(report, today=None, submitted_on=None):
    return rules.check_report(report, report_expenses(report["id"]), today or db.today(), submitted_on=submitted_on)


def next_code():
    n = db.val("SELECT COUNT(*) FROM reports") or 0
    year = db.today().year
    while True:
        code = f"TR-{year}-{101 + n}"
        if not db.q1("SELECT id FROM reports WHERE code=?", code):
            return code
        n += 1


def approver_for(role, dept_id, submitter_id):
    d = db.q1("SELECT * FROM departments WHERE id=?", dept_id) or {}
    uid = {"manager": d.get("manager_id"), "head": d.get("head_id"), "finance": db.get_setting("finance_director_id")}.get(role)
    return uid if uid and uid != submitter_id else None


def summary_template(report, pre, emp_name):
    rec = rules.recommendation(pre)
    probs = [i for i in pre["items"] if i["sev"] in ("error", "warn")]
    head = (f"{emp_name} claims {rules.fmt(pre['total_krw'])} KRW for \"{report.get('title') or report.get('destination')}\" "
            f"({report.get('start_date')} – {report.get('end_date')}, {'overseas' if report.get('overseas') else 'domestic'}), "
            f"including a per diem of {rules.fmt(pre['per_diem']['total_krw'])} KRW.")
    if not probs:
        return head + " All lines pass the policy checks. Recommendation: approve."
    top = "; ".join(f"{p['text']} ({p['ref']})" for p in probs[:3])
    verb = "return it to the employee" if rec == "return" else "review these points before approving"
    return f"{head} The rules found {pre['errors']} error(s) and {pre['warnings']} warning(s): {top}. Recommendation: {verb}."


def ai_summary(report, pre, emp_name, user_id):
    rec = rules.recommendation(pre)
    base = summary_template(report, pre, emp_name)
    if ai.active() == "offline":
        return base, "rules"
    data = {"employee": emp_name, "trip": {k: report.get(k) for k in ("title", "purpose", "destination", "start_date", "end_date")},
            "overseas": bool(report.get("overseas")), "total_krw": pre["total_krw"], "per_diem_krw": pre["per_diem"]["total_krw"],
            "approval_chain": pre["chain"], "rule_results": [{k: i[k] for k in ("sev", "text", "ref")} for i in pre["items"] if i["sev"] != "ok"],
            "employee_note": report.get("note") or ""}
    prompt = f"""You help a manager approve a business-travel expense report at {db.get_setting('company', 'the company')}.
The policy rule engine already decided the recommendation: "{rec}" (approve / review / return). Do not change it.
Write 2-3 short sentences for the approver: what the trip was and the total; then exactly what to look at, citing policy sections like (§5).
If the employee wrote a note, mention it. Plain English, no headings, under 80 words.

Report data (JSON): {json.dumps(data, ensure_ascii=False)}"""
    try:
        text, pid, _, model = ai.complete(prompt, max_tokens=300, user_id=user_id)
        return text or base, model
    except ai.AIError:
        return base, "rules"


def submit(report, user, note="", at=None, use_ai=True):
    at = at or db.now()
    pre = precheck(report, today=at.date(), submitted_on=at.date())
    emp = db.q1("SELECT name FROM users WHERE id=?", report["user_id"])["name"]
    report = {**report, "note": note}
    summary, _ = ai_summary(report, pre, emp, user["id"]) if use_ai else (summary_template(report, pre, emp), "rules")
    db.update("reports", report["id"], status="submitted", note=note, total_krw=pre["total_krw"], ai_rec=rules.recommendation(pre),
              ai_summary=summary, ai_checks=json.dumps(pre, ensure_ascii=False), ai_feedback=None, submitted_at=at.isoformat(), decided_at=None)
    db.ex("DELETE FROM approvals WHERE report_id=? AND decision IS NULL", report["id"])
    return open_next_step(report["id"], 0, at)


def open_next_step(rid, after_step, at):
    r = db.q1("SELECT * FROM reports WHERE id=?", rid)
    pre = db.jload(r["ai_checks"], {})
    roles, labels = pre.get("chain_roles", ["manager"]), pre.get("chain", ["Direct Manager"])
    done = {a["approver_id"] for a in db.q("SELECT approver_id FROM approvals WHERE report_id=? AND decision='approve'", rid)}
    for i in range(after_step, len(roles)):
        uid = approver_for(roles[i], r["department_id"], r["user_id"])
        if not uid or uid in done:   # missing approver for a required step → Finance Director, then any admin (never auto-approve)
            cands = [db.get_setting("finance_director_id")] + [u["id"] for u in db.q("SELECT id FROM users WHERE role='admin' ORDER BY id")]
            uid = next((c for c in cands if c and c != r["user_id"] and c not in done), None)
        if uid:
            return db.insert("approvals", report_id=rid, step=i + 1, label=labels[i], approver_id=uid, created_at=at.isoformat())
    db.update("reports", rid, status="approved", decided_at=at.isoformat(), seen=0)
    return None


def decide(approval, user, decision, comment="", at=None):
    at = at or db.now()
    db.update("approvals", approval["id"], decision=decision, comment=comment, decided_at=at.isoformat())
    rid = approval["report_id"]
    if decision == "approve":
        return open_next_step(rid, approval["step"], at)
    db.update("reports", rid, status="returned" if decision == "return" else "rejected", decided_at=at.isoformat(), seen=0)
    return None


def stage_of(r):
    if r["status"] in ("submitted",):
        p = db.q1("""SELECT a.label, u.name FROM approvals a JOIN users u ON u.id=a.approver_id
                     WHERE a.report_id=? AND a.decision IS NULL ORDER BY a.step DESC LIMIT 1""", r["id"])
        return f"{p['label']} review · {p['name']}" if p else "Submitted"
    if r["status"] == "approved":
        pay = rules.expected_payment(rules.parse_date(r["decided_at"]))
        return "Paid" if db.today() >= pay else f"Approved · paid on {pay.isoformat()}"
    return {"draft": "Draft", "returned": "Returned for correction", "rejected": "Rejected"}.get(r["status"], r["status"])


def can_view(r, user):
    if user["role"] in ("admin", "executive") or r["user_id"] == user["id"]:
        return True
    return bool(db.q1("SELECT id FROM approvals WHERE report_id=? AND approver_id=?", r["id"], user["id"]))


def report_out(r, viewer, full=False):
    r = dict(r)
    owner = db.q1("SELECT u.name, d.name AS department FROM users u LEFT JOIN departments d ON d.id=u.department_id WHERE u.id=?", r["user_id"])
    r["employee"], r["department"] = owner["name"], owner["department"]
    r["stage"] = stage_of(r)
    editable = r["status"] in ("draft", "returned")
    if editable:
        pre = precheck(r)
        r["total_krw"] = pre["total_krw"]
    else:
        pre = db.jload(r["ai_checks"], {})
    r["ai_checks"] = None
    r["precheck"] = pre if full else {k: pre.get(k) for k in ("verdict", "errors", "warnings", "total_krw")}
    if r["status"] == "approved" and r["decided_at"]:
        r["payment_date"] = rules.expected_payment(rules.parse_date(r["decided_at"])).isoformat()
    if full:
        r["expenses"] = report_expenses(r["id"])
        r["approvals"] = db.q("""SELECT a.*, u.name AS approver, u.title AS approver_title FROM approvals a
                                 LEFT JOIN users u ON u.id=a.approver_id WHERE a.report_id=? ORDER BY a.id""", r["id"])
        mine = next((a for a in r["approvals"] if a["approver_id"] == viewer["id"] and a["decision"] is None), None)
        r["my_approval_id"] = mine["id"] if mine else None
        r["can_edit"] = editable and r["user_id"] == viewer["id"]
        if r["status"] != "draft":
            r["ai"] = {"rec": r["ai_rec"], "summary": r["ai_summary"], "feedback": r["ai_feedback"]}
    for k in ("ai_rec", "ai_summary"):
        if not full:
            r.pop(k, None)
    return r


def overdue(created_at: str, now=None) -> int:
    """Business days waiting (§3.1: 3 business days per approver)."""
    try:
        start = dt.datetime.fromisoformat(created_at)
    except (TypeError, ValueError):
        return 0
    return rules.business_days_between(start, now or db.now())
