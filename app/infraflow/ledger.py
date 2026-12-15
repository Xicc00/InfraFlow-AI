"""Accounting entries for the ERP: every approved or paid report as a balanced journal entry (전표).

Each expense line is debited to the account its category maps to for the report's department type, at the supply value
when the receipt's VAT is deductible (then the VAT goes to input VAT, 부가세대급금); the credit side is what the company
owes: the employee (personal payments and the per diem, less a travel advance already paid) and the card company
(corporate-card lines).

The default mapping follows the account numbers most Korean small and mid-sized companies use (the standard chart in
Douzone / WEHAGO and the K-GAAP layout): 812 travel (여비교통비), 813 business promotion (기업업무추진비, formerly 접대비), 811
welfare (복리후생비), 830 supplies (소모품비) — 8xx for selling & administrative departments, 5xx for manufacturing cost.
Finance changes any of it in Settings → Accounting; check the mapping with the company's accountant before the first export.

VAT: input VAT on client entertainment is not deductible, and card receipts from passenger transport (taxi, air, KTX,
express bus) do not entitle a deduction — those lines are booked VAT-inclusive. Hotels, meals and other purchases from a
general taxpayer (business number on the receipt) are split.

Formats: kr (Korean column names, one row per debit or credit — maps onto the Douzone / WEHAGO voucher upload),
sap_b1 (SAP Business One Data Transfer Workbench: journal entry lines), generic (English columns).
"""
import csv
import io

from . import biz, db, rules

KINDS = {"sga": "Selling & administrative", "cogs": "Manufacturing cost", "rnd": "Research & development"}
PREFIX = {"sga": "8", "cogs": "5", "rnd": "8"}
CATEGORY = {   # category → (account number without prefix, Korean name, English name, VAT deductible by default)
    "Hotel": ("12", "여비교통비", "Travel", True),
    "Taxi": ("12", "여비교통비", "Travel", False),
    "Public Transport": ("12", "여비교통비", "Travel", False),
    "Airfare": ("12", "여비교통비", "Travel", False),
    "Meal": ("12", "여비교통비", "Travel", True),
    "Per diem": ("12", "여비교통비", "Travel", False),
    "Client Entertainment": ("13", "기업업무추진비", "Business promotion (entertainment)", False),
    "Personal Car": ("12", "여비교통비", "Travel", False),
    "Conference Fee": ("25", "교육훈련비", "Training and seminars", True),
    "Change or Cancellation": ("12", "여비교통비", "Travel", False),
    "Other": ("30", "소모품비", "Supplies", True),
}
SPECIAL = {   # key → (account, Korean name, English name)
    "vat": ("135", "부가세대급금", "Input VAT"),
    "payable_employee": ("253", "미지급금", "Accounts payable — employees"),
    "payable_card": ("253", "미지급금", "Accounts payable — corporate card"),
    "advance": ("134", "가지급금", "Travel advance"),
    "receivable_employee": ("120", "미수금", "Receivable from employee"),
}


def mapping() -> dict:
    """{(category, kind): {code, name, name_en, vat}} — defaults overridden by Settings → Accounting."""
    out = {}
    for kind, pre in PREFIX.items():
        for cat, (num, ko, en, vat) in CATEGORY.items():
            out[(cat, kind)] = {"code": pre + num, "name": ko, "name_en": en, "vat": vat}
    for r in db.q("SELECT * FROM gl_accounts"):
        out[(r["category"], r["dept_kind"])] = {"code": r["account_code"], "name": r["account_name"], "name_en": r["account_name"], "vat": bool(r["vat_deductible"])}
    return out


def special() -> dict:
    stored = db.get_setting("gl_special", {}) or {}
    return {k: {"code": stored.get(k, {}).get("code") or v[0], "name": stored.get(k, {}).get("name") or v[1], "name_en": v[2]} for k, v in SPECIAL.items()}


def vat_of(e, m):
    """(supply, vat) when the line's VAT is deductible: KRW, a valid business number on the receipt, a category that
    allows it, and — when the tax office was asked — a general taxpayer that was open. Else (amount, 0)."""
    krw = int(e["amount_krw"] or 0)
    extra = db.jload(e.get("extra"), {}) or {}
    bno = extra.get("bizNo")
    if e["currency"] != "KRW" or not m["vat"] or not biz.valid(bno):
        return krw, 0
    st = biz.status(bno)
    if st and (st["status"] != "open" or st["tax"] not in biz.VAT_SPLIT_TAX):
        return krw, 0
    return biz.vat_split(krw, extra.get("vat"))


def entry(r):
    """The journal lines of one report: [{side, code, name, amount, counterparty, biz_no, memo}] — debits equal credits."""
    dept = db.q1("SELECT name, cost_center, kind FROM departments WHERE id=?", r["department_id"]) or {}
    kind = dept.get("kind") or "sga"
    emp = db.q1("SELECT name FROM users WHERE id=?", r["user_id"]) or {"name": ""}
    m_all, sp = mapping(), special()
    lines, corporate, personal = [], 0, 0
    for e in db.q("SELECT * FROM expenses WHERE report_id=? ORDER BY date, id", r["id"]):
        m = m_all.get((e["category"], kind)) or m_all[("Other", kind)]
        supply, vat = vat_of(e, m)
        extra = db.jload(e.get("extra"), {}) or {}
        memo = f"{r['code']} {e['date']} {e['merchant']}"[:120]
        lines.append({"side": "D", "code": m["code"], "name": m["name"], "amount": supply, "counterparty": e["merchant"],
                      "biz_no": biz.pretty(extra.get("bizNo")) if extra.get("bizNo") else "", "memo": memo})
        if vat:
            lines.append({"side": "D", "code": sp["vat"]["code"], "name": sp["vat"]["name"], "amount": vat, "counterparty": e["merchant"],
                          "biz_no": biz.pretty(extra.get("bizNo")), "memo": memo})
        if (e["payment"] or "personal") == "corporate":
            corporate += int(e["amount_krw"] or 0)
        else:
            personal += int(e["amount_krw"] or 0)
    pd = (db.jload(r["ai_checks"], {}).get("per_diem") or {}).get("total_krw") or 0
    if pd:
        m = m_all[("Per diem", kind)]
        lines.append({"side": "D", "code": m["code"], "name": m["name"], "amount": int(pd), "counterparty": emp["name"], "biz_no": "",
                      "memo": f"{r['code']} per diem (§6)"})
        personal += int(pd)
    advance = int(r.get("advance_krw") or 0) if r.get("advance_status") in ("paid", "settled") else 0
    if corporate:
        lines.append({"side": "C", "code": sp["payable_card"]["code"], "name": sp["payable_card"]["name"], "amount": corporate,
                      "counterparty": "Corporate card", "biz_no": "", "memo": f"{r['code']} corporate card (§12.3)"})
    if advance:
        lines.append({"side": "C", "code": sp["advance"]["code"], "name": sp["advance"]["name"], "amount": advance, "counterparty": emp["name"],
                      "biz_no": "", "memo": f"{r['code']} travel advance settled (§14.3)"})
    owed = personal - advance
    if owed > 0:
        lines.append({"side": "C", "code": sp["payable_employee"]["code"], "name": sp["payable_employee"]["name"], "amount": owed,
                      "counterparty": emp["name"], "biz_no": "", "memo": f"{r['code']} to pay {emp['name']}"})
    elif owed < 0:
        lines.append({"side": "D", "code": sp["receivable_employee"]["code"], "name": sp["receivable_employee"]["name"], "amount": -owed,
                      "counterparty": emp["name"], "biz_no": "", "memo": f"{r['code']} {emp['name']} repays (§14.3)"})
    for x in lines:
        x["cost_center"] = r["cost_center"] or dept.get("cost_center") or ""
    return lines


def balanced(lines) -> bool:
    return sum(x["amount"] for x in lines if x["side"] == "D") == sum(x["amount"] for x in lines if x["side"] == "C")


def journal_csv(reports, fmt="kr"):
    from .finance import safe_cell, pay_date
    buf = io.StringIO()
    w = csv.writer(buf)
    if fmt == "sap_b1":
        w.writerow(["ParentKey", "LineNum", "AccountCode", "Debit", "Credit", "CostingCode", "LineMemo", "ReferenceDate1", "Reference1"])
        w.writerow(["JdtNum", "LineNum", "Account", "Debit", "Credit", "ProfitCode", "LineMemo", "RefDate", "Ref1"])
    elif fmt == "generic":
        w.writerow(["Date", "Entry", "Line", "Account", "Account name", "Debit", "Credit", "Counterparty", "Business no", "Cost center", "Memo"])
    else:
        w.writerow(["전표일자", "전표번호", "라인", "차대구분", "계정코드", "계정과목", "차변금액", "대변금액", "거래처", "사업자번호", "부서(코스트센터)", "적요"])
    for n, r in enumerate(reports, start=1):
        day = ((r.get("paid_at") or "")[:10] or pay_date(r) or (r.get("decided_at") or "")[:10] or db.today().isoformat()).replace("-", "" if fmt == "sap_b1" else "-")
        for i, x in enumerate(entry(r)):
            d, c = (x["amount"], 0) if x["side"] == "D" else (0, x["amount"])
            if fmt == "sap_b1":
                row = [n, i, x["code"], d, c, x["cost_center"], x["memo"][:50], day, r["code"]]
            elif fmt == "generic":
                row = [day, r["code"], i + 1, x["code"], x["name"], d, c, x["counterparty"], x["biz_no"], x["cost_center"], x["memo"]]
            else:
                row = [day, r["code"], i + 1, "차변" if x["side"] == "D" else "대변", x["code"], x["name"], d, c, x["counterparty"], x["biz_no"],
                       x["cost_center"], x["memo"]]
            w.writerow([safe_cell(v) for v in row])
    return "﻿" + buf.getvalue()
