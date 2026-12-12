"""Korean business registration numbers (사업자등록번호) on receipts, and the VAT split for accounting.

1. Check digit: the tenth digit of XXX-XX-XXXXX follows from the first nine (weights 1,3,7,1,3,7,1,3,5 plus ⌊5·d9/10⌋).
   A number that fails it was misread or made up — a forged receipt usually has one.
2. Status (optional, NTS_API_KEY): the National Tax Service's public status API (data.go.kr "국세청_사업자등록정보 진위확인 및
   상태조회") says whether the business is open, suspended or closed and whether it is a general taxpayer. A receipt from a
   business closed before the receipt date is suspicious. Answers are kept for 30 days (table biz_numbers).
3. VAT: a KRW receipt from a general taxpayer splits into supply value (공급가액) and VAT 10 % (부가세) — the VAT is
   deductible input tax when the category allows it (accounting mapping); the expense is booked at the supply value.
"""
import datetime as dt
import json
import logging
import re
import urllib.request

from . import config, db

log = logging.getLogger("infraflow.biz")
W = (1, 3, 7, 1, 3, 7, 1, 3, 5)
STATUS = {"01": "open", "02": "suspended", "03": "closed"}
# tax_type_cd: 01 일반과세자, 02 간이과세자, 03 과세특례자, 04 면세사업자, 05/06 비영리·고유번호 단체, 07 간이과세자(세금계산서 발급사업자)
TAX = {"01": "general", "02": "simplified", "03": "special", "04": "exempt", "05": "nonprofit", "06": "nonprofit", "07": "simplified_invoice"}
VAT_SPLIT_TAX = ("general", "simplified_invoice")       # input VAT on their receipts can be deducted


def digits(s) -> str:
    return re.sub(r"\D", "", str(s or ""))


def valid(bno) -> bool:
    d = digits(bno)
    if len(d) != 10 or d == "0" * 10:
        return False
    n = [int(x) for x in d]
    s = sum(a * b for a, b in zip(n[:9], W)) + (n[8] * 5) // 10
    return (10 - s % 10) % 10 == n[9]


def pretty(bno) -> str:
    d = digits(bno)
    return f"{d[:3]}-{d[3:5]}-{d[5:]}" if len(d) == 10 else str(bno or "")


def status(bno):
    """{"status": open|suspended|closed|unknown, "tax": general|simplified|exempt|…, "closed_on": date} — None without NTS_API_KEY."""
    d = digits(bno)
    if not config.NTS_API_KEY or not valid(d):
        return None
    row = db.q1("SELECT * FROM biz_numbers WHERE biz_no=?", d)
    if row and row["checked_at"] >= (db.now() - dt.timedelta(days=30)).isoformat():
        return db.jload(row["detail"], None)
    url = f"{config.NTS_API_URL}?serviceKey={urllib.request.quote(config.NTS_API_KEY, safe='%')}&returnType=JSON"
    req = urllib.request.Request(url, data=json.dumps({"b_no": [d]}).encode(), headers={"Content-Type": "application/json", "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            data = (json.loads(r.read()).get("data") or [{}])[0]
    except Exception as e:  # noqa: BLE001 — the tax office being slow never blocks a receipt
        log.warning("NTS status for %s failed: %s", d, e)
        return None
    end = data.get("end_dt") or ""
    unregistered = not data.get("b_stt_cd") and "등록되지 않은" in (data.get("tax_type") or "")
    out = {"status": "unregistered" if unregistered else STATUS.get(data.get("b_stt_cd") or "", "unknown"),
           "tax": TAX.get(data.get("tax_type_cd") or "", "unknown"),
           "closed_on": f"{end[:4]}-{end[4:6]}-{end[6:8]}" if len(end) == 8 else ""}
    db.ex("INSERT OR REPLACE INTO biz_numbers(biz_no, status, tax_type, checked_at, detail) VALUES(?,?,?,?,?)",
          d, out["status"], out["tax"], db.now_s(), json.dumps(out))
    return out


def vat_split(total_krw: int, vat_read=None):
    """(supply, vat) of a VAT-inclusive KRW amount: the VAT printed on the receipt when there is one, else 10/110."""
    total = int(round(total_krw or 0))
    try:
        v = int(round(float(vat_read))) if vat_read not in (None, "") else None
    except (TypeError, ValueError):
        v = None
    if v is None or not (0 < v < total):
        v = total - int(round(total * 10 / 11))
    return total - v, v
