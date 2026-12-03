"""② Receipts: image upload, AI OCR, the rules check, and the employee's expense lines."""
import base64
import binascii
import hashlib
import json
import re
import time

from starlette.concurrency import run_in_threadpool
from starlette.responses import FileResponse, JSONResponse

from .. import ai, auth, config, db, quality, rules, seed, services
from ..config import UPLOAD_DIR
from .common import HTTPError, ai_message, api, body, pid, must, R
from .reports import editable_report


def save_image(data_url: str):
    m = re.match(r"data:image/(jpeg|jpg|png|webp);base64,(.+)", data_url or "", re.S)
    if not m:
        raise HTTPError(400, "Please upload a JPG, PNG or WebP image.")
    try:
        raw = base64.b64decode(m.group(2), validate=False)
    except (binascii.Error, ValueError):
        raise HTTPError(400, "Image could not be read.")
    if len(raw) > 8 * 1024 * 1024:
        raise HTTPError(413, "Image too large (max 8 MB).")
    h = hashlib.sha256(raw).hexdigest()
    ext = {"jpeg": "jpg", "jpg": "jpg", "png": "png", "webp": "webp"}[m.group(1)]
    name = f"{h[:32]}.{ext}"
    path = UPLOAD_DIR / name
    if not path.exists():
        path.write_bytes(raw)
    return name, h


OCR_PROMPT = """Read this receipt image (OCR). Return JSON only, with these keys:
{"merchant": string, "date": "YYYY-MM-DD", "time": "HH:MM", "used_date": "YYYY-MM-DD", "used_time": "HH:MM", "total": number (the final total, digits only), "currency": "KRW" | "USD" | "JPY" | other ISO code, "category": one of "Hotel","Taxi","Public Transport","Airfare","Meal","Client Entertainment","Other", "city": city where the expense happened (in English), "nights": integer (hotels only, else 0), "persons": integer (number of people if shown, else 1)}
Rules:
- date / time = the transaction (issue / payment) date and time printed on the receipt — the accounting date that matches the card statement.
- used_date / used_time = when the service was used: train / bus / flight tickets → travel (boarding) date and departure time;
  taxi → boarding time; hotel → check-out date; restaurant → meal date and time. If it is the same as the issue date, repeat it.
- city: for train / bus / flight tickets use the DESTINATION city; otherwise the city where it happened.
- Korean receipts: 발행일시 / 발권일 / 거래일시 = issue (transaction) time; 승차일 / 탑승일 = travel date; 출발 = departure;
  도착 = arrival (destination); 운임 / 합계 / 결제금액 = total. Japanese receipts: 合計 = total, ご利用日 = date of use.
- Use "Meal" for restaurant receipts — the employee decides if it was client entertainment.
- 24-hour times. If a value is not on the receipt, use null. Do not guess."""


def ai_read(image, user_id=None):
    """AI OCR of one receipt image → (fields, extra, source label, model). Raises ai.AIError."""
    text, prov, ms, model = ai.complete(OCR_PROMPT, [image], True, 500, user_id)
    raw = ai.parse_json(text)
    fields = rules.normalize(raw, db.today())
    return fields, rules.used_on(raw, fields), f"AI OCR · {model} ({ms / 1000:.1f}s)", model


@api()
async def samples(request, user):
    return [{"key": k, "label": v["label"], "url": f"/api/samples/{k}.jpg"} for k, v in seed.SAMPLES.items()]


async def sample_image(request):
    key = request.path_params["key"]
    if key not in seed.SAMPLES:
        return JSONResponse({"error": "Not found."}, 404)
    return FileResponse(config.SEED_DIR / "receipts" / f"{key}.jpg", headers={"Cache-Control": "public, max-age=86400"})


async def receipt_file(request):
    name = request.path_params["name"]
    qp = request.query_params
    if not re.match(r"^[a-f0-9]{32}\.(jpg|png|webp)$", name) or not auth.file_link_ok(name, qp.get("e"), qp.get("s")):
        return JSONResponse({"error": "This link has expired. Reopen the page to get a fresh one."}, 404)
    p = UPLOAD_DIR / name
    left = max(0, int(qp["e"]) - int(time.time()))
    return (FileResponse(p, headers={"Cache-Control": f"private, max-age={min(left, 86400)}"}) if p.exists()
            else JSONResponse({"error": "Not found."}, 404))


@api("any")
async def scan(request, user):
    b = await body(request)
    sample = b.get("sample") if b.get("sample") in seed.SAMPLES else None
    image = b.get("image")
    if sample and not image:
        image = ai.b64_of_file(config.SEED_DIR / "receipts" / f"{sample}.jpg")
    name, h = save_image(image)
    fields, source, warn, extra = None, "", None, {}
    if ai.active() != "offline":
        try:
            fields, extra, source, model = await run_in_threadpool(ai_read, image, user["id"])
            quality.save_read(h, fields, extra, model)          # to measure how often people must correct the AI
        except ai.AIError as e:
            warn = ai_message(e)
    if not fields and sample:
        fields, source = rules.normalize(seed.SAMPLES[sample]["fields"], db.today()), "Pre-read sample (AI offline)"
        extra = dict(seed.SAMPLES[sample].get("extra", {}))
    if not fields:
        fields, source = rules.normalize({}, db.today()), "Manual entry (AI offline)"
    report = None
    if b.get("report_id"):
        report = db.q1("SELECT * FROM reports WHERE id=? AND user_id=?", int(b["report_id"]), user["id"])
    checks = rules.localize(services.compute_checks(fields, extra, user["id"], name, h, report))
    return {"fields": fields, "extra": extra, "source": source, "warning": warn, "receipt": name, "receipt_hash": h,
            "receipt_url": services.receipt_url(name), "checks": checks, "amount_krw": rules.to_krw(fields["total"], fields["currency"], fields["date"])}


@api("any")
async def recheck(request, user):
    b = await body(request)
    f = rules.normalize(b.get("fields") or {}, db.today())
    report = db.q1("SELECT * FROM reports WHERE id=? AND user_id=?", int(b["report_id"]), user["id"]) if b.get("report_id") else None
    return {"fields": f, "amount_krw": rules.to_krw(f["total"], f["currency"], f["date"]),
            "checks": rules.localize(services.compute_checks(f, b.get("extra") or {}, user["id"], b.get("receipt"), b.get("receipt_hash"),
                                                             report, exclude_id=b.get("expense_id"), payment=b.get("payment")))}


@api("any")
async def create_expense(request, user):
    b = await body(request)
    report = editable_report(int(b["report_id"]), user) if b.get("report_id") else None
    receipt = b.get("receipt") if re.match(r"^[a-f0-9]{32}\.(jpg|png|webp)$", b.get("receipt") or "") else None
    eid = services.save_expense(user, b.get("fields") or {}, b.get("extra") or {}, receipt=receipt, receipt_hash=b.get("receipt_hash"),
                                source=(b.get("source") or "Manual entry")[:80], report=report, csat=None, payment=b.get("payment"))
    db.audit(user["id"], "create", "expense", eid)
    return services.expense_out(db.q1("SELECT * FROM expenses WHERE id=?", eid))


@api("any")
async def list_expenses(request, user):
    rows = db.q("SELECT * FROM expenses WHERE user_id=? AND report_id IS NULL ORDER BY id DESC", user["id"])
    return [services.expense_out(e) for e in rows]


def my_expense(eid, user):
    e = must(db.q1("SELECT * FROM expenses WHERE id=? AND user_id=?", eid, user["id"]))
    if e["report_id"]:
        editable_report(e["report_id"], user)
    return e


@api("any")
async def update_expense(request, user):
    e = my_expense(pid(request), user)
    b = await body(request)
    cols = {}
    if "fields" in b:
        f = rules.normalize(b["fields"], db.today())
        cols.update(merchant=f["merchant"], date=f["date"], time=f["time"], amount=f["total"], currency=f["currency"],
                    amount_krw=rules.to_krw(f["total"], f["currency"], f["date"]) or 0, category=f["category"], city=f["city"], nights=f["nights"], persons=f["persons"])
    if "extra" in b:
        cols["extra"] = json.dumps(b["extra"] or {}, ensure_ascii=False)
    if "payment" in b:
        cols["payment"] = services.clean_payment(b["payment"])
    if "report_id" in b:
        cols["report_id"] = editable_report(int(b["report_id"]), user)["id"] if b["report_id"] else None
    db.update("expenses", e["id"], **cols)
    services.recheck_expense(e["id"])
    return services.expense_out(db.q1("SELECT * FROM expenses WHERE id=?", e["id"]))


@api("any")
async def delete_expense(request, user):
    e = my_expense(pid(request), user)
    db.ex("DELETE FROM expenses WHERE id=?", e["id"])
    return {"ok": True}


@api("any")
async def expense_csat(request, user):
    b = await body(request)
    if b.get("csat") not in ("sat", "neu", "unsat"):
        raise HTTPError(400, "Invalid rating.")
    db.ex("UPDATE checks_log SET csat=? WHERE expense_id=? AND user_id=?", b["csat"], pid(request), user["id"])
    return {"ok": True}


routes = [
    R("/api/samples", samples),
    R("/api/samples/{key}.jpg", sample_image),
    R("/api/files/{name}", receipt_file),
    R("/api/receipts/scan", scan, ["POST"]),
    R("/api/receipts/check", recheck, ["POST"]),
    R("/api/expenses", list_expenses),
    R("/api/expenses", create_expense, ["POST"]),
    R("/api/expenses/{id}", update_expense, ["PATCH"]),
    R("/api/expenses/{id}", delete_expense, ["DELETE"]),
    R("/api/expenses/{id}/csat", expense_csat, ["POST"]),
]
