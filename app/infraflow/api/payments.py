"""Finance: check and pay approved reports (§3.5, §12), travel advances (§14), payroll and accounting files."""
from starlette.responses import Response

from .. import auth, db, finance, rules
from .common import HTTPError, api, body, pid, must, R


@api(*auth.FINANCE_VIEW)
async def payments(request, user):
    return finance.queue()


@api(*auth.PAY)
async def pay(request, user):
    b = await body(request)
    ids = [int(x) for x in (b.get("ids") or []) if str(x).isdigit()]
    if not ids:
        raise HTTPError(400, "Choose the reports to mark as paid.")
    day = b.get("paid_on") or db.today().isoformat()
    if not rules.parse_date(day):
        raise HTTPError(400, "Invalid payment date.")
    done = finance.mark_paid(ids, user, day)
    return {**finance.queue(), "paid_ids": done}


@api(*auth.PAY)
async def finance_return(request, user):
    r = must(db.q1("SELECT * FROM reports WHERE id=? AND status='approved'", pid(request)), "Only approved, unpaid reports can be returned.")
    comment = ((await body(request)).get("comment") or "").strip()[:1000]
    if len(comment) < 3:
        raise HTTPError(400, "Please tell the employee why.")
    try:
        finance.finance_return(r, user, comment)
    except ValueError as e:
        raise HTTPError(400, str(e))
    return finance.queue()


@api("any")
async def request_advance(request, user):
    r = must(db.q1("SELECT * FROM reports WHERE id=? AND user_id=?", pid(request), user["id"]), "Report not found.")
    b = await body(request)
    try:
        estimate, amount = int(float(b.get("estimate") or 0)), int(float(b.get("amount") or 0))
        finance.request_advance(r, user, estimate, amount)
    except ValueError as e:
        raise HTTPError(400, str(e) if str(e)[:1].isupper() else "Enter the estimate and the amount in KRW.")
    return {"ok": True}


@api(*auth.PAY)
async def pay_advance(request, user):
    r = must(db.q1("SELECT * FROM reports WHERE id=?", pid(request)))
    try:
        finance.pay_advance(r, user)
    except ValueError as e:
        raise HTTPError(400, str(e))
    return finance.queue()


@api(*auth.FINANCE_VIEW)
async def export(request, user):
    """CSV for payroll (one line per report) or accounting (one line per expense). ?kind=payroll|lines&date=YYYY-MM-DD&ids=1,2&status=approved|paid"""
    q = request.query_params
    kind = q.get("kind", "payroll")
    status = ("paid",) if q.get("status") == "paid" else ("approved",) if q.get("status") != "all" else ("approved", "paid")
    ids = [int(x) for x in (q.get("ids") or "").split(",") if x.strip().isdigit()]
    rows = finance.select(ids or None, q.get("date") or None, status)
    text = finance.payroll_csv(rows) if kind == "payroll" else finance.lines_csv(rows)
    name = f"infraflow-{kind}-{q.get('date') or db.today().isoformat()}.csv"
    db.audit(user["id"], "export", "payments", None, f"{kind}: {len(rows)} report(s)")
    return Response(text.encode("utf-8"), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store"})


routes = [
    R("/api/payments", payments),
    R("/api/payments/pay", pay, ["POST"]),
    R("/api/payments/export", export),
    R("/api/reports/{id}/finance-return", finance_return, ["POST"]),
    R("/api/reports/{id}/advance", request_advance, ["POST"]),
    R("/api/reports/{id}/advance/pay", pay_advance, ["POST"]),
]
