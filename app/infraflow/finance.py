"""Finance: check and pay approved reports (§3.5, §12), travel advances (§14), and the files Finance takes to payroll
and accounting. Nothing is marked paid by the calendar — Finance confirms each payment."""
import csv
import datetime as dt
import io

from . import db, holidays, limits, notify, rules, services

ADVANCE_MIN_DAYS = 5          # §14.1: overseas trips of 5 days or more …
# §14.1 share (70 %) and minimum estimate (2,000,000 KRW) come from limits.py
ADVANCE_LEAD_DAYS = 5         # §14.2: requested at least 5 business days before departure


def pay_date(r):
    return rules.expected_payment(rules.parse_date(r["decided_at"])).isoformat() if r.get("decided_at") else None


def _row(r):
    emp = db.q1("""SELECT u.name, u.email, d.name AS department FROM users u LEFT JOIN departments d ON d.id=u.department_id
                   WHERE u.id=?""", r["user_id"]) or {}
    corporate = db.val("SELECT COALESCE(SUM(amount_krw),0) FROM expenses WHERE report_id=? AND payment='corporate'", r["id"]) or 0
    advance = int(r["advance_krw"] or 0) if r["advance_status"] in ("paid", "settled") else 0
    payout = r["payout_krw"] if r["status"] == "paid" and r["payout_krw"] is not None else services.payout_of(r)
    return {"id": r["id"], "code": r["code"], "title": r["title"], "employee": emp.get("name"), "email": emp.get("email"),
            "department": emp.get("department"), "cost_center": r["cost_center"], "total_krw": r["total_krw"] or 0, "corporate_krw": corporate,
            "advance_krw": advance, "payout_krw": payout, "pay_date": pay_date(r), "decided_at": r["decided_at"], "paid_at": r["paid_at"],
            "status": r["status"], "start_date": r["start_date"], "end_date": r["end_date"]}


def queue():
    """Approved reports waiting for Finance, grouped by payroll date, plus recent payments and advances."""
    ready = [_row(r) for r in db.q("SELECT * FROM reports WHERE status='approved' ORDER BY decided_at")]
    groups = {}
    for x in ready:
        g = groups.setdefault(x["pay_date"], {"pay_date": x["pay_date"], "items": [], "payout_krw": 0})
        g["items"].append(x)
        g["payout_krw"] += x["payout_krw"]
    paid = [_row(r) for r in db.q("SELECT * FROM reports WHERE status='paid' ORDER BY paid_at DESC, id DESC LIMIT 40")]
    return {"groups": sorted(groups.values(), key=lambda g: g["pay_date"] or ""), "paid": paid, "advances": advances()}


def mark_paid(ids, user, paid_on=None):
    paid_on = paid_on or db.today().isoformat()
    done = []
    for rid in ids:
        r = db.q1("SELECT * FROM reports WHERE id=? AND status='approved'", int(rid))
        if not r:
            continue
        payout = services.payout_of(r)
        with db.tx() as c:          # only if still approved: two Finance clicks at once pay (and notify) once
            n = c.execute("UPDATE reports SET status='paid', paid_at=?, paid_by=?, payout_krw=?, seen=0, advance_status=? "
                          "WHERE id=? AND status='approved'",
                          (f"{paid_on}T10:00:00", user["id"], payout, "settled" if r["advance_status"] == "paid" else r["advance_status"],
                           r["id"])).rowcount
        if not n:
            continue
        db.audit(user["id"], "paid", "report", r["id"], f"{rules.fmt(payout)} KRW on {paid_on}")
        vals = services.report_vals(r)
        if payout >= 0:
            notify.send(r["user_id"], "paid", link=f"/reports/{r['id']}", payout=rules.fmt(payout), date=paid_on, **vals)
        else:
            notify.send(r["user_id"], "repay", link=f"/reports/{r['id']}", owed=rules.fmt(-payout), **vals)
        done.append(r["id"])
    return done


def finance_return(r, user, comment):
    """§3.5: Finance checks receipts and amounts before payment and can return the report with a comment."""
    with db.tx() as c:              # a report paid a moment ago by a colleague is not returned afterwards
        n = c.execute("UPDATE reports SET status='returned', finance_comment=?, decided_at=?, seen=0 WHERE id=? AND status='approved'",
                      (comment, db.now_s(), r["id"])).rowcount
    if not n:
        raise ValueError("Only approved, unpaid reports can be returned.")
    db.insert("approvals", report_id=r["id"], step=99, label="Finance check", approver_id=user["id"], decision="return", comment=comment,
              created_at=db.now_s(), decided_at=db.now_s())
    db.audit(user["id"], "finance_return", "report", r["id"], comment)
    notify.send(r["user_id"], "finance_returned", link=f"/reports/{r['id']}", comment=comment, **services.report_vals(r))


# ---------------- §14 travel advance ----------------
def advance_rule(r, user, estimate):
    """None if the employee may request an advance for this trip, else the reason (§14.1)."""
    if user.get("corporate_card"):
        return "Employees with their own corporate card pay with the card instead of an advance (§14.1)."
    s, e = rules.parse_date(r.get("start_date")), rules.parse_date(r.get("end_date"))
    if too_late(r):
        return "An advance must be requested at least 5 business days before departure (§14.2)."
    days = (e - s).days + 1 if s and e and e >= s else 0
    if not ((r.get("overseas") and days >= ADVANCE_MIN_DAYS) or estimate > limits.get("advance_min_estimate")):
        return "An advance is for overseas trips of 5 days or more, or trips with an estimated total above the §14.1 amount."
    return None


def too_late(r):
    """§14.2: fewer than 5 business days left before the trip starts (or it has started)."""
    s = rules.parse_date(r.get("start_date"))
    return bool(s) and holidays.business_days_between(db.today(), s) < ADVANCE_LEAD_DAYS


def request_advance(r, user, estimate, amount):
    if r["status"] not in ("draft",) or r["advance_status"] in ("requested", "paid", "settled"):
        raise ValueError("An advance can be requested once, on a draft report.")
    why = advance_rule(r, user, estimate)
    if why:
        raise ValueError(why)
    cap = int(estimate * limits.get("advance_pct") / 100)
    if amount <= 0 or amount > cap:
        raise ValueError("The advance is above the share of the estimated cost that §14.1 allows.")
    db.update("reports", r["id"], advance_estimate_krw=int(estimate), advance_krw=int(amount), advance_status="requested",
              advance_requested_at=db.now_s())
    db.audit(user["id"], "advance_request", "report", r["id"], f"{rules.fmt(amount)} KRW")
    for fid in notify.finance_team():
        notify.send(fid, "advance_requested", link="/payments", **{**services.report_vals(r), "amount": rules.fmt(amount), "estimate": rules.fmt(estimate)})


def pay_advance(r, user):
    if r["advance_status"] != "requested":
        raise ValueError("No advance request is waiting on this report.")
    with db.tx() as c:              # the same advance is never marked paid (and transferred) twice
        n = c.execute("UPDATE reports SET advance_status='paid', advance_paid_at=? WHERE id=? AND advance_status='requested'",
                      (db.now_s(), r["id"])).rowcount
    if not n:
        raise ValueError("No advance request is waiting on this report.")
    db.audit(user["id"], "advance_paid", "report", r["id"], f"{rules.fmt(r['advance_krw'])} KRW")
    notify.send(r["user_id"], "advance_paid", link=f"/reports/{r['id']}", **{**services.report_vals(r), "amount": rules.fmt(r["advance_krw"])})


def advances():
    today = db.today()
    out = []
    for r in db.q("SELECT * FROM reports WHERE advance_status IN ('requested','paid') ORDER BY advance_requested_at"):
        end = rules.parse_date(r["end_date"])
        overdue = r["advance_status"] == "paid" and r["status"] in ("draft", "returned") and end and today > end + dt.timedelta(days=30)
        out.append({**_row(r), "advance_status": r["advance_status"], "advance_requested": int(r["advance_krw"] or 0),
                    "estimate_krw": r["advance_estimate_krw"], "requested_at": r["advance_requested_at"], "advance_paid_at": r["advance_paid_at"],
                    "overdue": bool(overdue)})
    return out


def flag_overdue_advances():
    """Daily: §14.4 — an advance not settled 30 days after the trip is deducted from the next payroll; tell both sides once."""
    n = 0
    for a in advances():
        if a["overdue"] and not db.q1("SELECT id FROM notifications WHERE kind='advance_overdue' AND link=?", f"/reports/{a['id']}"):
            r = db.q1("SELECT * FROM reports WHERE id=?", a["id"])
            vals = {**services.report_vals(r), "amount": rules.fmt(a["advance_requested"])}
            notify.send(r["user_id"], "advance_overdue", link=f"/reports/{a['id']}", **vals)
            for fid in notify.finance_team():
                notify.send(fid, "advance_overdue", link=f"/reports/{a['id']}", **vals)
            n += 1
    return n


# ---------------- files for payroll and accounting ----------------
_FORMULA = ("=", "+", "-", "@", "\t", "\r", "\n", "\uff1d", "\uff0b", "\uff0d", "\uff20")   # incl. full-width ＝＋－＠


def safe_cell(v):
    """OWASP CSV injection: text that Excel would run as a formula (=HYPERLINK(...), +cmd, @SUM ...) gets a leading
    apostrophe, so it is shown as text. Numbers — negative amounts too — stay numbers."""
    if isinstance(v, str) and v and v.startswith(_FORMULA):
        try:
            float(v.replace(",", ""))
            return v
        except ValueError:
            return "'" + v
    return v


def _csv(header, rows):
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(header)
    w.writerows([safe_cell(v) for v in row] for row in rows)
    return "\ufeff" + buf.getvalue()          # BOM: Excel opens Korean text correctly


def select(ids=None, pay_date_=None, status=("approved",)):
    rows = db.q(f"SELECT * FROM reports WHERE status IN ({','.join('?' * len(status))}) ORDER BY id", *status)
    if ids:
        want = {int(i) for i in ids}
        rows = [r for r in rows if r["id"] in want]
    if pay_date_:
        rows = [r for r in rows if (pay_date(r) == pay_date_ or (r["paid_at"] or "")[:10] == pay_date_)]
    return rows


def payroll_csv(reports):
    """One line per report for the payroll run: positive = pay the employee, negative = deduct / repay (§14.3)."""
    out = []
    for r in reports:
        x = _row(r)
        out.append([x["pay_date"] or "", x["employee"], x["email"], x["department"], x["cost_center"], x["code"], x["title"],
                    x["total_krw"], x["corporate_krw"], x["advance_krw"], x["payout_krw"]])
    return _csv(["Payment date", "Employee", "E-mail", "Department", "Cost center", "Report", "Trip", "Total claim (KRW)",
                 "Paid by corporate card (KRW)", "Travel advance (KRW)", "To pay employee (KRW, negative = repay)"], out)


def lines_csv(reports):
    """Accounting lines: every expense with original currency, rate used, KRW, payment method and open policy flags."""
    out = []
    for r in reports:
        emp = db.q1("SELECT name FROM users WHERE id=?", r["user_id"])
        for e in db.q("SELECT * FROM expenses WHERE report_id=? ORDER BY date, id", r["id"]):
            rate = round(e["amount_krw"] / e["amount"], 4) if e["amount"] else ""
            flags = "; ".join(f"{c['id']} ({c['ref']})" for c in db.jload(e["checks"], []) if c["sev"] in ("error", "warn"))
            out.append([r["code"], emp["name"] if emp else "", r["cost_center"], e["date"], e["merchant"], e["category"], e["currency"],
                        e["amount"], rate, e["amount_krw"], e["payment"] or "personal", "yes" if e["receipt"] or "receiptOnFile" in (e["extra"] or "") else "no", flags])
        pd = db.jload(r["ai_checks"], {}).get("per_diem") or {}
        if pd.get("total_krw"):
            out.append([r["code"], emp["name"] if emp else "", r["cost_center"], r["start_date"], "Per diem (§6)", "Per diem", "KRW",
                        pd["total_krw"], 1, pd["total_krw"], "personal", "not needed", ""])
    return _csv(["Report", "Employee", "Cost center", "Date", "Merchant", "Category", "Currency", "Amount", "Rate (KRW)", "KRW",
                 "Paid with", "Receipt", "Policy flags"], out)
