"""Annual budgets per cost center: Finance sets them; managers see their own cost centers; approvers see what a
report does to its budget (services.report_out)."""
from .. import auth, budgets, db
from .common import HTTPError, R, api, body

YEAR_SPAN = 3          # last year, this year, next year


def _year(request):
    this = db.today().year
    try:
        y = int(request.query_params.get("year") or this)
    except ValueError:
        y = this
    if abs(y - this) > YEAR_SPAN:
        raise HTTPError(400, "Choose a year close to this one.")
    return y


@api(*auth.READ_ALL, "finance", "manager")
async def list_budgets(request, user):
    y = _year(request)
    only = budgets.visible_codes(user)
    return {"year": y, "years": [y - 1, y, y + 1], "rows": budgets.overview(y, only), "warn_pct": budgets.WARN_PCT,
            "can_edit": user["role"] in ("finance", "admin")}


@api("finance", "admin")
async def set_budget(request, user):
    b = await body(request)
    code = (b.get("cost_center") or "").strip().upper()
    if code not in budgets.cost_centers():
        raise HTTPError(400, "Unknown cost center.")
    y = int(b.get("year") or db.today().year)
    if abs(y - db.today().year) > YEAR_SPAN:
        raise HTTPError(400, "Choose a year close to this one.")
    raw = b.get("amount_krw")
    if raw in (None, ""):
        budgets.set_amount(code, y, None, user["id"])
    else:
        try:
            krw = int(float(str(raw).replace(",", "")))
        except ValueError:
            raise HTTPError(400, "Enter the budget in KRW.")
        if krw <= 0 or krw > 10 ** 13:
            raise HTTPError(400, "Enter the budget in KRW.")
        budgets.set_amount(code, y, krw, user["id"])
    return {"ok": True, "row": next((r for r in budgets.overview(y) if r["code"] == code), None)}


routes = [
    R("/api/budgets", list_budgets),
    R("/api/budgets", set_budget, ["PUT"]),
]
