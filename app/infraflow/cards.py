"""Corporate-card statements (법인카드 이용내역): the card company's record of what was really paid, matched to expense lines.

Finance imports the statement the card company provides (CSV or Excel, Korean or English column names; the card
company's web banking exports it, or a scraping service such as Codef / Popbill delivers the same rows). Every card
payment is then matched to an expense line of the card holder (or of the card's department), and the receipt checks use
the match:

| check            | when                                                                                   | severity |
| CARD_OK          | a corporate-card line matches a card payment                                            | ok       |
| CARD_AMOUNT      | a corporate-card line has a card payment that day at that merchant, but another amount  | error    |
| CARD_PERSONAL    | a line claimed as paid personally matches a corporate-card payment → paid twice         | error    |
| CARD_MISSING     | the statement for that day is in, and no card payment fits this corporate-card line     | warn     |

Card payments with no expense line are listed for Finance, and the card holder is told to add the receipts (§13).
"""
import csv
import datetime as dt
import io
import re

from . import db, fx, notify

COLS = {
    "date": ("date", "transaction date", "posted", "이용일자", "이용일", "승인일자", "승인일", "거래일자", "거래일", "사용일자", "사용일", "交易日期", "日期"),
    "time": ("time", "transaction time", "이용시간", "승인시간", "거래시간", "사용시간", "时间"),
    "merchant": ("merchant", "description", "가맹점명", "가맹점", "이용가맹점", "이용하신곳", "상호", "商户", "商户名称"),
    "amount": ("amount", "이용금액", "승인금액", "거래금액", "결제금액", "금액", "이용금액(원)", "金额"),
    "currency": ("currency", "통화", "통화코드", "현지통화", "币种"),
    "krw": ("amount krw", "krw", "원화금액", "원화환산금액", "청구금액", "원화"),
    "card": ("card", "card number", "카드번호", "이용카드", "카드", "卡号"),
    "approval": ("approval", "approval no", "approval number", "승인번호", "授权号"),
    "biz": ("business no", "business number", "가맹점사업자번호", "사업자번호", "가맹점 사업자번호", "사업자등록번호"),
    "state": ("status", "type", "승인구분", "구분", "취소여부", "상태"),
}
ALIASES = {a.lower(): k for k, names in COLS.items() for a in names}
DAYS = 3                      # receipt date and card posting date may differ by a few days (foreign cards, hotels)


def _date(v):
    if isinstance(v, (dt.date, dt.datetime)):
        return (v.date() if isinstance(v, dt.datetime) else v).isoformat()
    s = re.sub(r"[./년월]", "-", str(v or "").strip()).replace("일", "").replace(" ", "")
    m = re.match(r"^(\d{4})-?(\d{1,2})-?(\d{1,2})", s)
    return f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}" if m else None


def _num(v):
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v or "").replace(",", "").replace("₩", "").replace("원", "").strip()
    neg = s.startswith("(") or s.startswith("-")
    s = re.sub(r"[^\d.]", "", s)
    return (-1 if neg else 1) * float(s) if s else None


def _rows_from(data: bytes, filename: str):
    if filename.lower().endswith((".xlsx", ".xlsm")):
        import openpyxl
        wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        return [[c if c is not None else "" for c in row] for row in wb.worksheets[0].iter_rows(values_only=True)]
    for enc in ("utf-8-sig", "cp949", "euc-kr"):           # Korean card companies often export CP949
        try:
            text = data.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise ValueError("The file is not readable text (save it as CSV or XLSX).")
    try:
        dialect = csv.Sniffer().sniff(text[:3000], delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    return list(csv.reader(io.StringIO(text), dialect))


def parse(data: bytes, filename: str):
    """[{date, time, merchant, amount, currency, krw, last4, approval, biz, cancelled}] from a statement file."""
    rows = _rows_from(data, filename)
    head_i = next((i for i, r in enumerate(rows[:30]) if sum(1 for c in r if str(c).strip().lower() in ALIASES) >= 3), None)
    if head_i is None:
        raise ValueError("No header row found: the statement needs columns for date, merchant and amount (Korean or English names).")
    head = [ALIASES.get(str(c).strip().lower()) for c in rows[head_i]]
    if not {"date", "merchant", "amount"} <= set(head):
        raise ValueError("No header row found: the statement needs columns for date, merchant and amount (Korean or English names).")
    out = []
    for r in rows[head_i + 1:]:
        f = {k: r[i] for i, k in enumerate(head) if k and i < len(r)}
        d, amt = _date(f.get("date")), _num(f.get("amount"))
        if not d or amt is None:
            continue
        cur = (str(f.get("currency") or "KRW").strip().upper() or "KRW")[:3]
        cur = "KRW" if cur in ("원", "WON", "") else cur
        state = str(f.get("state") or "")
        last4 = (re.findall(r"\d{4}", str(f.get("card") or "")) or [""])[-1]
        out.append({"date": d, "time": (re.findall(r"\d{1,2}:\d{2}", str(f.get("time") or "")) or [""])[0].zfill(5) if f.get("time") else "",
                    "merchant": str(f.get("merchant") or "").strip()[:120], "amount": abs(amt), "currency": cur,
                    "krw": _num(f.get("krw")), "last4": last4, "approval": re.sub(r"\D", "", str(f.get("approval") or ""))[:20],
                    "biz": re.sub(r"\D", "", str(f.get("biz") or ""))[:10],
                    "cancelled": amt < 0 or any(w in state for w in ("취소", "cancel", "Cancel", "CANCEL", "撤销"))})
    return out


def card_of(last4):
    return db.q1("SELECT * FROM corporate_cards WHERE last4=? AND active=1", last4) if last4 else None


def import_statement(data: bytes, filename: str, user):
    rows = parse(data, filename)
    if not rows:
        raise ValueError("The statement has no card payments.")
    cancelled = {(r["last4"], r["approval"]) for r in rows if r["cancelled"] and r["approval"]}
    unknown = sorted({r["last4"] or "—" for r in rows if not card_of(r["last4"])})
    period = (min(r["date"] for r in rows), max(r["date"] for r in rows))
    iid = db.insert("card_imports", filename=filename[:200], period_from=period[0], period_to=period[1], rows=len(rows),
                    created_by=user["id"], created_at=db.now_s())
    added = dup = 0
    for r in rows:
        card = card_of(r["last4"])
        if not card or r["cancelled"]:
            continue
        status = "ignored" if (r["last4"], r["approval"]) in cancelled else "open"
        krw = int(round(r["krw"])) if r["krw"] else (int(round(r["amount"])) if r["currency"] == "KRW" else int(fx.to_krw(r["amount"], r["currency"], r["date"]) or 0))
        if db.q1("SELECT id FROM card_transactions WHERE card_id=? AND tx_date=? AND amount=? AND currency=? AND COALESCE(approval_no,'')=?",
                 card["id"], r["date"], r["amount"], r["currency"], r["approval"]):
            dup += 1
            continue
        db.insert("card_transactions", import_id=iid, card_id=card["id"], last4=r["last4"], tx_date=r["date"], tx_time=r["time"],
                  merchant=r["merchant"], amount=r["amount"], currency=r["currency"], amount_krw=krw, approval_no=r["approval"],
                  biz_no=r["biz"], status=status, note="cancelled in the statement" if status == "ignored" else None, created_at=db.now_s())
        added += 1
    res = reconcile(period[0], period[1])
    db.update("card_imports", iid, matched=res["matched"])
    db.audit(user["id"], "import", "card_statement", iid, f"{filename}: {added} payments ({dup} already imported), {res['matched']} matched")
    tell_holders(period)
    return {"import_id": iid, "rows": len(rows), "added": added, "duplicates": dup, "unknown_cards": unknown, "period": period, **res}


# ---------------------------------------------------------------- matching
def _owners(card):
    """The people whose expense lines may be paid with this card: the holder, or everyone in the card's department."""
    if card["holder_id"]:
        return [card["holder_id"]]
    return [u["id"] for u in db.q("SELECT id FROM users WHERE department_id=?", card["department_id"])]


def _close(a, b, cur):
    return abs(float(a) - float(b)) <= (1 if cur == "KRW" else 0.01)


def _near(d1, d2):
    try:
        return abs((dt.date.fromisoformat(d1) - dt.date.fromisoformat(d2)).days) <= DAYS
    except (TypeError, ValueError):
        return False


def _norm(s):
    return re.sub(r"[\W_]+", "", (s or "").lower())


def _same_merchant(a, b):
    a, b = _norm(a), _norm(b)
    return bool(a and b) and (a[:5] in b or b[:5] in a)


def candidates(user_id, f):
    """Card payments of this person's cards around the receipt date, in the receipt's currency."""
    cards = [c for c in db.q("SELECT * FROM corporate_cards WHERE active=1") if user_id in _owners(c)]
    if not cards:
        return []
    ids = ",".join(str(c["id"]) for c in cards)
    lo = (dt.date.fromisoformat(f["date"]) - dt.timedelta(days=DAYS)).isoformat()
    hi = (dt.date.fromisoformat(f["date"]) + dt.timedelta(days=DAYS)).isoformat()
    return db.q(f"SELECT * FROM card_transactions WHERE card_id IN ({ids}) AND tx_date BETWEEN ? AND ? AND currency=? AND status != 'ignored'",
                lo, hi, f["currency"])


def covered(user_id, day):
    """Has a statement covering this day been imported for one of this person's cards?"""
    cards = [c["id"] for c in db.q("SELECT * FROM corporate_cards WHERE active=1") if user_id in _owners(c)]
    if not cards:
        return False
    return bool(db.q1(f"""SELECT 1 AS x FROM card_imports i WHERE i.period_from <= ? AND i.period_to >= ?
                         AND EXISTS (SELECT 1 FROM card_transactions t WHERE t.import_id=i.id AND t.card_id IN ({','.join(map(str, cards))}))""",
                      day, day))


def match(user_id, f, payment, expense_id=None):
    """(kind, transaction) for one expense line: ok | amount | personal | missing | None (no card data)."""
    try:
        txs = candidates(user_id, f)
    except (TypeError, ValueError):
        return None, None
    free = [t for t in txs if not t["expense_id"] or t["expense_id"] == expense_id]
    exact = sorted([t for t in free if _close(t["amount"], f["total"], f["currency"])],
                   key=lambda t: (not _same_merchant(t["merchant"], f["merchant"]), abs((dt.date.fromisoformat(t["tx_date"]) - dt.date.fromisoformat(f["date"])).days)))
    if payment == "corporate":
        if exact:
            return "ok", exact[0]
        near = [t for t in free if t["tx_date"] == f["date"] and _same_merchant(t["merchant"], f["merchant"])]
        if near:
            return "amount", near[0]
        return ("missing", None) if covered(user_id, f["date"]) else (None, None)
    if exact and _same_merchant(exact[0]["merchant"], f["merchant"]):
        return "personal", exact[0]
    return None, None


def reconcile(lo, hi):
    """Link every expense line in the period to its card payment, recompute the receipt checks, mark the payments."""
    from . import services
    matched = flagged = 0
    lines = db.q("SELECT * FROM expenses WHERE date BETWEEN ? AND ?",
                 (dt.date.fromisoformat(lo) - dt.timedelta(days=DAYS)).isoformat(), (dt.date.fromisoformat(hi) + dt.timedelta(days=DAYS)).isoformat())
    for e in sorted(lines, key=lambda e: (e["payment"] != "corporate", e["id"])):
        f = {"date": e["date"], "total": e["amount"], "currency": e["currency"], "merchant": e["merchant"]}
        kind, tx = match(e["user_id"], f, e["payment"] or "personal", e["id"])
        if kind == "ok":
            db.ex("UPDATE card_transactions SET expense_id=?, status='matched' WHERE id=?", e["id"], tx["id"])
            db.update("expenses", e["id"], card_tx_id=tx["id"])
            matched += 1
        elif kind in ("amount", "personal"):
            flagged += 1
        services.recheck_expense(e["id"])
    open_n = db.val("SELECT COUNT(*) FROM card_transactions WHERE status='open' AND tx_date BETWEEN ? AND ?", lo, hi) or 0
    return {"matched": matched, "flagged": flagged, "without_receipt": open_n}


def tell_holders(period):
    """Each card holder hears once per statement how many of their card payments still have no receipt (§13)."""
    rows = db.q("""SELECT c.holder_id, COUNT(*) AS n FROM card_transactions t JOIN corporate_cards c ON c.id=t.card_id
                   WHERE t.status='open' AND t.tx_date BETWEEN ? AND ? AND c.holder_id IS NOT NULL GROUP BY c.holder_id""", *period)
    for r in rows:
        notify.send(r["holder_id"], "card_missing", link="/receipts", n=r["n"], period=f"{period[0]} – {period[1]}")


def open_transactions(limit=200):
    return db.q("""SELECT t.*, c.label, u.name AS holder, d.name AS department FROM card_transactions t JOIN corporate_cards c ON c.id=t.card_id
                   LEFT JOIN users u ON u.id=c.holder_id LEFT JOIN departments d ON d.id=c.department_id
                   WHERE t.status='open' ORDER BY t.tx_date DESC LIMIT ?""", limit)


def flagged_lines():
    """Expense lines whose checks found a card problem (paid twice, amount changed) — for Finance before paying."""
    rows = db.q("""SELECT e.id, e.report_id, e.merchant, e.date, e.amount, e.currency, e.amount_krw, e.payment, e.checks, u.name AS employee,
                          r.code AS report FROM expenses e JOIN users u ON u.id=e.user_id LEFT JOIN reports r ON r.id=e.report_id
                   WHERE e.checks LIKE '%CARD_PERSONAL%' OR e.checks LIKE '%CARD_AMOUNT%' ORDER BY e.date DESC LIMIT 100""")
    for r in rows:
        r["flags"] = [c for c in db.jload(r.pop("checks"), []) if c["id"] in ("CARD_PERSONAL", "CARD_AMOUNT")]
    return rows
