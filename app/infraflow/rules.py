"""Deterministic policy engine. Money rules are code, not AI: every flag cites a policy section.

The AI reads receipts and explains; these rules decide what is within policy.
"""
import datetime as dt
import re

from .config import RATES

CATS = ["Hotel", "Taxi", "Public Transport", "Airfare", "Meal", "Client Entertainment", "Other"]
TIER_A = ["new york", "london", "tokyo", "singapore", "hong kong", "paris"]
KOREA = ["seoul", "busan", "incheon", "daejeon", "daegu", "gwangju", "ulsan", "suwon", "sejong", "jeju", "seongnam",
         "goyang", "changwon", "pohang", "jeonju", "cheongju", "gangneung", "yeosu", "gyeongju", "korea", "서울", "부산", "대전"]
CAPS = {"Seoul": (180000, "180,000 KRW"), "Other Korea": (120000, "120,000 KRW"),
        "Overseas Tier A": (250 * RATES["USD"], "250 USD"), "Overseas Other": (180 * RATES["USD"], "180 USD")}
TAXI_REASONS = ["Carrying equipment or samples", "No public transport available"]
ISSUE_LABEL = {
    "COST_CENTER": "Cost Center Code missing or wrong format (§11)", "LATE": "Submitted more than 30 days after the trip (§10)",
    "PREAPPROVAL": "Pre-Approval Number missing (§2)", "HOTEL_CAP": "Hotel above the nightly cap (§5)",
    "TAXI_REASON": "Taxi without a valid reason (§7.2)", "ENT_ATTENDEES": "Client entertainment without attendees / purpose (§8.1)",
    "ENT_PER_PERSON": "Client entertainment above 50,000 KRW per person (§8.2)",
    "MEAL_PER_DIEM": "Personal meal claimed separately (per diem, §6.2)", "CURRENCY": "Unsupported currency (§9.2)",
    "RECEIPT_MISSING": "Receipt missing for 30,000 KRW or more (§9.1)", "DUPLICATE": "Possible duplicate receipt",
    "AIR_CLASS": "Business class without approval (§4.2)", "OUTSIDE_TRIP": "Expense date outside the trip dates (§1.2)",
    "FIELDS": "Required report fields missing (§11)",
}


def fmt(n) -> str:
    return f"{round(n or 0):,}"


def parse_date(s):
    try:
        return dt.date.fromisoformat(str(s)[:10])
    except (ValueError, TypeError):
        return None


def to_krw(amount, currency):
    rate = RATES.get((currency or "KRW").upper())
    return None if rate is None else round((amount or 0) * rate)


def normalize(v: dict, today: dt.date) -> dict:
    cur = str(v.get("currency") or "KRW").upper()[:3]
    date = v.get("date") if re.match(r"^\d{4}-\d{2}-\d{2}$", str(v.get("date") or "")) else today.isoformat()
    tm = str(v.get("time") or "")
    tm = tm[:5].zfill(5) if re.match(r"^\d{1,2}:\d{2}", tm) else ""
    try:
        total = float(re.sub(r"[^\d.]", "", str(v.get("total", v.get("amount", 0)) or 0)) or 0)
    except ValueError:
        total = 0.0
    def to_int(x, lo):
        try:
            return max(lo, int(float(x)))
        except (TypeError, ValueError):
            return lo
    return {"merchant": str(v.get("merchant") or "")[:120], "date": date, "time": tm, "total": total, "currency": cur,
            "category": v.get("category") if v.get("category") in CATS else "Other", "city": str(v.get("city") or "")[:60],
            "nights": to_int(v.get("nights"), 0), "persons": to_int(v.get("persons"), 1)}


def used_on(raw: dict, f: dict) -> dict:
    """When the service was used (travel date, boarding time) — kept apart from the receipt's transaction date."""
    out = {}
    ud, ut = str(raw.get("used_date") or ""), str(raw.get("used_time") or "")
    if re.match(r"^\d{4}-\d{2}-\d{2}$", ud) and ud != f["date"]:
        out["usedDate"] = ud
    if re.match(r"^\d{1,2}:\d{2}", ut) and ut[:5].zfill(5) != f["time"]:
        out["usedTime"] = ut[:5].zfill(5)
    return out


def loc_info(f):
    city = (f.get("city") or "").lower().strip()
    korea = any(k in city for k in KOREA) or (not city and f.get("currency") == "KRW")
    tier_a = any(k in city for k in TIER_A)
    loc = ("Seoul" if ("seoul" in city or "서울" in city) else "Other Korea") if korea else ("Overseas Tier A" if tier_a else "Overseas Other")
    return korea, loc


def check_expense(f: dict, extra: dict, today: dt.date, has_receipt=True, others=(), receipt_hash=None, trip=None):
    """Checks for one expense line. Returns a list of {id, sev: error|warn|ok|info, text, ref, input?}."""
    out = []
    def add(i, sev, text, ref, inp=None):
        out.append({"id": i, "sev": sev, "text": text, "ref": ref, **({"input": inp} if inp else {})})
    krw = to_krw(f["total"], f["currency"])
    if krw is None:
        add("CURRENCY", "warn", f"Currency {f['currency']} is not in the rate table — Finance converts it on the transaction date.", "§9.2")
        krw = 0
    korea, loc = loc_info(f)
    if has_receipt:
        add("RECEIPT_OK", "ok", "Itemized receipt attached" + (" (required at 30,000 KRW or more)." if krw >= 30000 else "."), "§9.1")
    elif krw >= 30000:
        if extra.get("missingDeclaration"):
            add("RECEIPT_MISSING", "warn", "No receipt — a Missing Receipt Declaration signed by your Direct Manager is attached (max. 2 per year).", "§9.3")
        else:
            add("RECEIPT_MISSING", "error", f"A receipt is required for {fmt(krw)} KRW (30,000 KRW or more). Attach it, or use a Missing Receipt Declaration.", "§9.1, §9.3", "missing")
    d = parse_date(extra.get("usedDate") or f["date"])
    if trip and d and trip.get("start") and trip.get("end"):
        if d < trip["start"] - dt.timedelta(days=1) or d > trip["end"] + dt.timedelta(days=1):
            add("OUTSIDE_TRIP", "warn", f"Used on {d.isoformat()}, outside the trip ({trip['start']} – {trip['end']}). Only the business portion is paid.", "§1.2")
    if not korea:
        add("OVERSEAS", "info", "Overseas expense — the report needs a Pre-Approval Number (PA-YYYY-NNN).", "§2.1")
    cat = f["category"]
    if cat == "Hotel":
        n = max(1, f.get("nights") or 1)
        per = krw / n
        cap = CAPS[loc]
        if per <= cap[0]:
            add("HOTEL_OK", "ok", f"{fmt(per)} KRW per night — within the {cap[1]} cap for {loc}.", "§5")
        else:
            add("HOTEL_CAP", "warn", f"{fmt(per)} KRW per night is {fmt(per - cap[0])} KRW above the {cap[1]} cap for {loc} ({n} night{'s' if n > 1 else ''}). "
                "You pay the difference unless your Department Head approved an exception before booking.", "§5, §5.1")
    elif cat == "Taxi":
        tm = extra.get("usedTime") or f.get("time") or ""
        try:
            h = int(tm.split(":")[0])
        except ValueError:
            h = None
        if h is not None and (h >= 22 or h < 6):
            add("TAXI_OK", "ok", f"Taxi at {tm} — late-night taxis (22:00–06:00) are allowed.", "§7.2")
        elif extra.get("taxiReason") in TAXI_REASONS:
            add("TAXI_OK", "ok", f"Taxi reason: {extra['taxiReason']}.", "§7.2")
        else:
            add("TAXI_REASON", "warn", f"Taxi{(' at ' + tm) if tm else ''} is outside 22:00–06:00. Choose a valid reason, or use public transport.", "§7.2", "taxi")
    elif cat == "Meal":
        if f.get("persons", 1) > 1:
            add("MEAL_PER_DIEM", "warn", f"A meal for {f['persons']} people — if it was a client meal, change the category to Client Entertainment. Your own meals are covered by the per diem.", "§6.2, §8", "category")
        else:
            add("MEAL_PER_DIEM", "warn", "Your own meals are covered by the per diem — don't claim them separately.", "§6.2")
    elif cat == "Client Entertainment":
        n = max(1, f.get("persons") or 1)
        per = krw / n
        if per <= 50000:
            add("ENT_PP_OK", "ok", f"{fmt(per)} KRW per person — within 50,000 KRW.", "§8.2")
        else:
            add("ENT_PER_PERSON", "warn", f"{fmt(per)} KRW per person for {n} people is above the 50,000 KRW limit ({fmt(krw - 50000 * n)} KRW over).", "§8.2")
        names = [x for x in (extra.get("attendees") or "").split(",") if x.strip()]
        if len(names) >= 2 and len((extra.get("purpose") or "").strip()) >= 5:
            add("ENT_OK", "ok", f"Business purpose and {len(names)} attendees listed.", "§8.1")
        else:
            add("ENT_ATTENDEES", "error", "Add the business purpose and the attendees (name and company).", "§8.1", "ent")
    elif cat == "Airfare":
        if extra.get("cabin") == "Business":
            add("AIR_CLASS", "warn", "Business class needs a flight over 8 hours and Director level, or written Department Head approval.", "§4.2", "cabin")
        else:
            add("AIR_OK", "ok", "Economy class (default).", "§4.1", "cabin")
    # duplicates: same image, or same merchant + date + amount
    for o in others:
        if receipt_hash and o.get("receipt_hash") == receipt_hash:
            add("DUPLICATE", "error", f"This receipt image was already submitted (expense #{o['id']}).", "§9.1")
            break
        if (o.get("merchant") or "").strip().lower() == f["merchant"].strip().lower() and f["merchant"] and o.get("date") == f["date"] \
                and abs((o.get("amount") or 0) - f["total"]) < 0.01:
            add("DUPLICATE", "warn", f"Same merchant, date and amount as expense #{o['id']} — possible duplicate.", "§9.1")
            break
    return out


def verdict(items):
    errs = sum(1 for i in items if i["sev"] == "error")
    warns = sum(1 for i in items if i["sev"] == "warn")
    return "error" if errs else ("warn" if warns else "ok"), errs, warns


def per_diem(report) -> dict:
    s, e = parse_date(report.get("start_date")), parse_date(report.get("end_date"))
    if not s or not e or e < s:
        return {"days": 0, "rate_krw": 0, "total_krw": 0, "label": ""}
    days = (e - s).days + 1
    rate = 70 * RATES["USD"] if report.get("overseas") else 50000
    meals = min(days, max(0, int(report.get("meals_provided") or 0)))
    total = round(rate * days - rate * 0.3 * meals)
    label = (f"{days} day{'s' if days > 1 else ''} × " + ("70 USD" if report.get("overseas") else "50,000 KRW")
             + (f" − 30% on {meals} day{'s' if meals > 1 else ''} with meals provided" if meals else ""))
    return {"days": days, "rate_krw": rate, "total_krw": total, "label": label}


def chain_for(total_krw: int, late=False):
    steps = [("Direct Manager", "manager")]
    if total_krw > 1_000_000 or late:
        steps.append(("Department Head", "head"))
    if total_krw > 5_000_000:
        steps.append(("Finance Director", "finance"))
    return steps


def check_report(report: dict, expenses: list, today: dt.date, submitted_on=None):
    """Report-level pre-check (what the approver will see). Returns items, totals and the approval chain."""
    items = []
    def add(i, sev, text, ref, line=None):
        items.append({"id": i, "sev": sev, "text": text, "ref": ref, **({"expense_id": line} if line else {})})
    missing = [k for k, lbl in (("purpose", "trip purpose"), ("destination", "destination"), ("start_date", "start date"), ("end_date", "end date"))
               if not (report.get(k) or "").strip()]
    if missing:
        add("FIELDS", "error", "Fill in: " + ", ".join(lbl for k, lbl in (("purpose", "trip purpose"), ("destination", "destination"),
                                                                     ("start_date", "start date"), ("end_date", "end date")) if k in missing) + ".", "§11")
    if re.match(r"^CC-\d{4}$", (report.get("cost_center") or "").strip()):
        add("CC_OK", "ok", f"Cost Center Code {report['cost_center']}.", "§11")
    else:
        add("COST_CENTER", "error", "Cost Center Code must be CC- plus 4 digits (Marketing may call it a budget code, IT a project code).", "§11, §13")
    pdiem = per_diem(report)
    exp_total = sum(e.get("amount_krw") or 0 for e in expenses)
    total = exp_total + pdiem["total_krw"]
    pa_ok = bool(re.match(r"^PA-\d{4}-\d{3}$", (report.get("preapproval") or "").strip()))
    if report.get("overseas"):
        add("PA_OK" if pa_ok else "PREAPPROVAL", "ok" if pa_ok else "error",
            f"Pre-Approval {report['preapproval']}." if pa_ok else "Overseas trips need a Pre-Approval Number (PA-YYYY-NNN), requested 10 business days before departure.", "§2.1")
    elif total > 1_000_000:
        add("PA_OK" if pa_ok else "PREAPPROVAL", "ok" if pa_ok else "error",
            f"Pre-Approval {report['preapproval']}." if pa_ok else f"Domestic trip over 1,000,000 KRW ({fmt(total)} KRW) needs a Pre-Approval Number.", "§2.2")
    end = parse_date(report.get("end_date"))
    late = False
    ref_day = submitted_on or today
    if end:
        age = (ref_day - end).days
        if age > 90:
            add("LATE", "error", f"{age} days after the trip — reports after 90 days are not reimbursed.", "§10.2")
        elif age > 30:
            late = True
            add("LATE", "warn", f"{age} days after the trip — needs Department Head approval (added to the approval chain).", "§10.2")
        else:
            add("DEADLINE_OK", "ok", f"Within the 30-day deadline ({max(0, 30 - age)} days left)." if not submitted_on else "Submitted within 30 days.", "§10.1")
    if not expenses:
        add("NO_LINES", "warn", "No expense lines yet — add receipts from your inbox (the per diem is added automatically).", "§11")
    for e in expenses:
        for c in (e.get("checks") or []):
            if c["sev"] in ("error", "warn") and c["id"] not in ("OVERSEAS",):
                items.append({**c, "expense_id": e["id"], "text": f"{e.get('merchant') or e.get('category')}: {c['text']}"})
    chain = chain_for(total, late)
    v, errs, warns = verdict(items)
    return {"items": items, "verdict": v, "errors": errs, "warnings": warns, "per_diem": pdiem, "expenses_krw": exp_total,
            "total_krw": total, "chain": [s[0] for s in chain], "chain_roles": [s[1] for s in chain]}


def recommendation(pre: dict) -> str:
    """Approver recommendation: errors → return, warnings → review, clean → approve."""
    return {"error": "return", "warn": "review", "ok": "approve"}[pre["verdict"]]


def expected_payment(approved: dt.date) -> dt.date:
    """§12.1: paid on the 25th; fully approved after the 15th → next month."""
    y, m = approved.year, approved.month
    if approved.day > 15:
        m += 1
        if m > 12:
            y, m = y + 1, 1
    return dt.date(y, m, 25)


def business_days_between(a: dt.datetime, b: dt.datetime) -> int:
    d, n = a.date(), 0
    while d < b.date():
        d += dt.timedelta(days=1)
        if d.weekday() < 5:
            n += 1
    return n
