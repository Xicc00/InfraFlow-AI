"""Finance links: corporate cards and their statements, open card payments, the accounting mapping, journal exports."""
import base64
import csv
import io

from starlette.concurrency import run_in_threadpool
from starlette.responses import Response

from .. import auth, cards, config, db, finance, ledger
from .common import HTTPError, R, api, body, must, no_demo, pid

CARD_VIEW = auth.FINANCE_VIEW


# ---------------------------------------------------------------- corporate cards
@api(*CARD_VIEW)
async def list_cards(request, user):
    return db.q("""SELECT c.*, u.name AS holder, d.name AS department FROM corporate_cards c LEFT JOIN users u ON u.id=c.holder_id
                   LEFT JOIN departments d ON d.id=c.department_id ORDER BY c.active DESC, c.id""")


@api(*auth.PAY)
async def add_card(request, user):
    b = await body(request)
    last4 = "".join(ch for ch in str(b.get("last4") or "") if ch.isdigit())
    holder, dept = int(b.get("holder_id") or 0) or None, int(b.get("department_id") or 0) or None
    if len(last4) != 4 or not (holder or dept):
        raise HTTPError(400, "Give the card's last four digits and its holder or department.")
    if holder and not db.q1("SELECT id FROM users WHERE id=? AND active=1", holder):
        raise HTTPError(400, "Unknown user.")
    if db.q1("SELECT id FROM corporate_cards WHERE last4=? AND active=1", last4):
        raise HTTPError(409, "A card ending in these digits is already registered.")
    cid = db.insert("corporate_cards", last4=last4, holder_id=holder, department_id=None if holder else dept,
                    label=(b.get("label") or "").strip()[:60], active=1, created_at=db.now_s())
    if holder:
        db.update("users", holder, corporate_card=1)
    db.audit(user["id"], "create", "corporate_card", cid, f"…{last4}")
    return db.q1("SELECT * FROM corporate_cards WHERE id=?", cid)


@api(*auth.PAY)
async def update_card(request, user):
    c = must(db.q1("SELECT * FROM corporate_cards WHERE id=?", pid(request)))
    b = await body(request)
    cols = {}
    if "active" in b:
        cols["active"] = 1 if b["active"] else 0
    if "label" in b:
        cols["label"] = (b.get("label") or "").strip()[:60]
    db.update("corporate_cards", c["id"], **cols)
    db.audit(user["id"], "update", "corporate_card", c["id"], cols)
    return {"ok": True}


# ---------------------------------------------------------------- statements
@api(*CARD_VIEW)
async def statements(request, user):
    return {"imports": db.q("SELECT i.*, u.name AS by_name FROM card_imports i LEFT JOIN users u ON u.id=i.created_by ORDER BY i.id DESC LIMIT 12"),
            "open": cards.open_transactions(), "flagged": cards.flagged_lines(),
            "cards": db.val("SELECT COUNT(*) FROM corporate_cards WHERE active=1") or 0, "sample": config.DEMO_MODE}


@api(*auth.PAY)
async def import_statement(request, user):
    b = await body(request)
    name = (b.get("filename") or "statement.csv").strip()[:200]
    try:
        data = base64.b64decode(b.get("data") or "", validate=True)
    except ValueError:
        raise HTTPError(400, "The file could not be read.")
    if not data:
        raise HTTPError(400, "The file is empty.")
    try:
        return await run_in_threadpool(cards.import_statement, data, name, user)
    except ValueError as e:
        raise HTTPError(400, str(e))


@api(*auth.PAY)
async def sample_statement(request, user):
    """Public demo: a statement built from the demo's corporate-card lines, plus one card payment without a receipt."""
    if not config.DEMO_MODE:
        raise HTTPError(404, "Not found.")
    rows = db.q("""SELECT e.date, e.time, e.merchant, e.amount, e.currency, e.amount_krw, c.last4 FROM expenses e JOIN users u ON u.id=e.user_id
                   JOIN corporate_cards c ON c.active=1 AND (c.holder_id=e.user_id OR (c.holder_id IS NULL AND c.department_id=u.department_id))
                   WHERE e.payment='corporate' ORDER BY e.date""")
    if not rows:
        raise HTTPError(400, "No corporate cards are registered yet.")
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["이용일자", "이용시간", "카드번호", "가맹점명", "이용금액", "통화", "원화금액", "승인번호"])
    for i, r in enumerate(rows):
        w.writerow([r["date"], r["time"] or "12:00", f"9410-****-****-{r['last4']}", r["merchant"], r["amount"], r["currency"],
                    r["amount_krw"], f"{30000000 + i * 7919}"])
    last = rows[-1]
    w.writerow([last["date"], "21:47", f"9410-****-****-{last['last4']}", "GS25 Yeoksam", 12400, "KRW", 12400, "39999001"])
    data = buf.getvalue().encode("utf-8")
    return await run_in_threadpool(cards.import_statement, data, "sample-card-statement.csv", user)


@api(*auth.PAY)
async def set_transaction(request, user):
    t = must(db.q1("SELECT * FROM card_transactions WHERE id=?", pid(request)))
    b = await body(request)
    status = b.get("status")
    if status not in ("open", "ignored"):
        raise HTTPError(400, "Invalid request body.")
    note = (b.get("note") or "").strip()[:200]
    db.update("card_transactions", t["id"], status=status, note=note or None)
    db.audit(user["id"], "card_tx", "card_transaction", t["id"], f"{status}: {note}")
    return {"ok": True}


# ---------------------------------------------------------------- accounting mapping
def _accounting():
    m = ledger.mapping()
    return {"kinds": ledger.KINDS, "categories": list(ledger.CATEGORY),
            "rows": [{"category": c, "kind": k, **m[(c, k)]} for k in ledger.KINDS for c in ledger.CATEGORY],
            "special": ledger.special(), "departments": db.q("SELECT id, name, cost_center, kind FROM departments ORDER BY id"),
            "formats": ["kr", "sap_b1", "generic"]}


@api(*CARD_VIEW, "admin")
async def accounting(request, user):
    return _accounting()


@api(*auth.PAY)
async def set_accounting(request, user):
    no_demo()                                           # every visitor's exports use this mapping
    b = await body(request)
    for r in b.get("rows") or []:
        if r.get("category") not in ledger.CATEGORY or r.get("kind") not in ledger.KINDS:
            raise HTTPError(400, "Invalid request body.")
        code = str(r.get("code") or "").strip()[:20]
        if not code:
            raise HTTPError(400, "Every category needs an account code.")
        db.ex("""INSERT INTO gl_accounts(category, dept_kind, account_code, account_name, vat_deductible) VALUES(?,?,?,?,?)
                 ON CONFLICT(category, dept_kind) DO UPDATE SET account_code=excluded.account_code, account_name=excluded.account_name,
                 vat_deductible=excluded.vat_deductible""",
              r["category"], r["kind"], code, str(r.get("name") or "").strip()[:60], 1 if r.get("vat") else 0)
    if isinstance(b.get("special"), dict):
        db.set_setting("gl_special", {k: {"code": str(v.get("code") or "")[:20], "name": str(v.get("name") or "")[:60]}
                                      for k, v in b["special"].items() if k in ledger.SPECIAL and isinstance(v, dict)})
    for d in b.get("departments") or []:
        if d.get("kind") in ledger.KINDS:
            db.ex("UPDATE departments SET kind=? WHERE id=?", d["kind"], int(d.get("id") or 0))
    db.audit(user["id"], "update", "accounting", None, f"{len(b.get('rows') or [])} mapping rows")
    return _accounting()


@api(*auth.FINANCE_VIEW)
async def journal(request, user):
    """GET /api/finance/journal?format=kr|sap_b1|generic&status=approved|paid|all&date=YYYY-MM-DD"""
    q = request.query_params
    fmt = q.get("format", "kr") if q.get("format") in ("kr", "sap_b1", "generic") else "kr"
    status = ("paid",) if q.get("status") == "paid" else ("approved",) if q.get("status") == "approved" else ("approved", "paid")
    rows = finance.select(None, q.get("date") or None, status)
    text = await run_in_threadpool(ledger.journal_csv, rows, fmt)
    db.audit(user["id"], "export", "journal", None, f"{fmt}: {len(rows)} report(s)")
    name = f"infraflow-journal-{fmt}-{q.get('date') or db.today().isoformat()}.csv"
    return Response(text.encode("utf-8"), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store"})


routes = [
    R("/api/finance/cards", list_cards),
    R("/api/finance/cards", add_card, ["POST"]),
    R("/api/finance/cards/{id}", update_card, ["PATCH"]),
    R("/api/finance/statements", statements),
    R("/api/finance/statements", import_statement, ["POST"]),
    R("/api/finance/statements/sample", sample_statement, ["POST"]),
    R("/api/finance/card-transactions/{id}", set_transaction, ["PATCH"]),
    R("/api/finance/accounting", accounting),
    R("/api/finance/accounting", set_accounting, ["PUT"]),
    R("/api/finance/journal", journal),
]
