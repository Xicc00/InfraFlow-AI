"""Finance links (v1.7): corporate-card statements matched to expense lines, business registration numbers checked
(check digit, tax office status) with the VAT split, and balanced journal entries for the ERP.

    cd app && python tests/finance_links_test.py
"""
import base64
import csv
import datetime as dt
import io
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer

APP = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APP / "tests"))
from dbtool import sql  # noqa: E402

PORT, NTS = 8801, 8802
BASE = f"http://127.0.0.1:{PORT}"
ENV = {**os.environ, "GEMINI_API_KEY": "", "ANTHROPIC_API_KEY": "", "OPENAI_BASE_URL": "", "EMBED_PROVIDER": "off", "AI_PROVIDER": "offline",
       "SECRET_KEY": "finance-links-test-secret-0123456789", "NTS_API_KEY": "test%2Bkey", "NTS_API_URL": f"http://127.0.0.1:{NTS}/status"}
OPEN, CLOSED = "2208162517", "1234567891"           # both pass the check digit; the fake tax office says one is closed
NTS_CALLS = []


class Nts(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        b = json.loads(self.rfile.read(int(self.headers["content-length"])))
        NTS_CALLS.append((self.path, b))
        no = b["b_no"][0]
        row = {"b_no": no, "b_stt": "계속사업자", "b_stt_cd": "01", "tax_type": "부가가치세 일반과세자", "tax_type_cd": "01", "end_dt": ""}
        if no == CLOSED:
            row.update(b_stt="폐업자", b_stt_cd="03", tax_type="", tax_type_cd="", end_dt="20250630")
        data = json.dumps({"request_cnt": 1, "status_code": "OK", "data": [row]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def start(data_dir, **env):
    srv = subprocess.Popen([sys.executable, "-m", "uvicorn", "infraflow.main:app", "--port", str(PORT), "--log-level", "warning"],
                           cwd=APP, env={**ENV, "DATA_DIR": str(data_dir), **env})
    for _ in range(120):
        try:
            urllib.request.urlopen(BASE + "/api/health", timeout=1)
            return srv
        except OSError:
            time.sleep(0.25)
    srv.kill()
    raise SystemExit("server did not start")


def call(method, path, token=None, data=None, expect=200, raw=False):
    h = {"Content-Type": "application/json", **({"Authorization": f"Bearer {token}"} if token else {})}
    req = urllib.request.Request(BASE + path, method=method, data=json.dumps(data).encode() if data is not None else None, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            code, body = r.status, r.read()
    except urllib.error.HTTPError as e:
        code, body = e.code, e.read()
    assert code == expect, f"{method} {path} → {code} (expected {expect}): {body[:400]}"
    if raw:
        return body.decode("utf-8-sig")
    return json.loads(body) if body[:1] in (b"{", b"[") else body


def login(email, pw="demo1234"):
    return call("POST", "/api/auth/login", data={"email": email, "password": pw})["token"]


def line(token, merchant, day, total, payment, category="Meal", extra=None):
    e = call("POST", "/api/expenses", token, {"fields": {"merchant": merchant, "date": day, "time": "12:10", "total": total, "currency": "KRW",
                                                         "category": category, "city": "Seoul", "persons": 1},
                                              "extra": {"receiptOnFile": True, **(extra or {})}, "payment": payment})
    return e


def ids(e):
    return {c["id"]: c for c in e["checks"]}


def journal_entries(text, fmt):
    rows = list(csv.reader(io.StringIO(text)))
    head, body = rows[0], rows[2:] if fmt == "sap_b1" else rows[1:]
    key = {"kr": (1, 6, 7), "generic": (1, 5, 6), "sap_b1": (0, 3, 4)}[fmt]
    sums = {}
    for r in body:
        d, c = float(r[key[1]] or 0), float(r[key[2]] or 0)
        s = sums.setdefault(r[key[0]], [0, 0])
        s[0] += d
        s[1] += c
    return head, body, sums


# ---------------------------------------------------------------------------------------------------- demo company
def demo_checks(tmp):
    soyeon, jiwoo, minji = login("soyeon@infraflow.demo"), login("jiwoo@infraflow.demo"), login("minji@infraflow.demo")
    cards = call("GET", "/api/finance/cards", soyeon)
    mine = next(c for c in cards if c["holder"] == "Choi Jiwoo")
    call("POST", "/api/finance/cards", soyeon, {"last4": mine["last4"], "holder_id": 1}, expect=409)
    call("POST", "/api/finance/cards", minji, {"last4": "1234", "holder_id": 1}, expect=403)

    # ---- the sample statement of the demo: every corporate-card line of the pilot matches ----
    s = call("POST", "/api/finance/statements/sample", soyeon)
    assert s["matched"] == 5 and s["without_receipt"] == 1 and s["flagged"] == 0 and not s["unknown_cards"], s

    # ---- Jiwoo's own card: four lines, one statement (Excel, Korean columns) ----
    day = str(dt.date.today() - dt.timedelta(days=6))
    ok = line(jiwoo, "Hanil Kitchen", day, 38500, "corporate")
    raised = line(jiwoo, "Gangnam Sushi", day, 138500, "corporate")              # the card says 38,500
    twice = line(jiwoo, "Starbucks Yeoksam", day, 12000, "personal")             # paid with the corporate card
    lost = line(jiwoo, "Kyobo Books", day, 27000, "corporate")                   # nothing on the card
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["신한카드 법인카드 이용내역", "", "", "", "", ""])
    ws.append(["이용일자", "카드번호", "가맹점명", "이용금액", "승인번호", "가맹점사업자번호"])
    for m, amt, appr in (("Hanil Kitchen", 38500, "71000001"), ("GANGNAM SUSHI", 38500, "71000002"), ("Starbucks Yeoksam", 12000, "71000003"),
                         ("GS25 Yeoksam", 6400, "71000004"), ("Coupang", 99000, "71000005")):
        ws.append([day.replace("-", "."), f"9410-12**-****-{mine['last4']}", m, amt, appr, "220-81-62517"])
    ws.append([day.replace("-", "."), f"9410-12**-****-{mine['last4']}", "Coupang", -99000, "71000005", ""])   # cancelled
    buf = io.BytesIO()
    wb.save(buf)
    r = call("POST", "/api/finance/statements", soyeon, {"filename": "shinhan-2026-12.xlsx", "data": base64.b64encode(buf.getvalue()).decode()})
    assert r["added"] == 5 and r["matched"] >= 1, r
    get = lambda e: next(x for x in call("GET", "/api/expenses", jiwoo) if x["id"] == e["id"])     # the receipt inbox
    c_ok, c_raised, c_twice, c_lost = (ids(get(e)) for e in (ok, raised, twice, lost))
    assert c_ok["CARD_OK"]["sev"] == "ok" and "71000001" in c_ok["CARD_OK"]["text"], c_ok
    assert c_raised["CARD_AMOUNT"]["sev"] == "error" and "38,500" in c_raised["CARD_AMOUNT"]["text"], c_raised
    assert c_twice["CARD_PERSONAL"]["sev"] == "error" and "paid twice" in c_twice["CARD_PERSONAL"]["text"], c_twice
    assert c_lost["CARD_MISSING"]["sev"] == "warn", c_lost
    st = call("GET", "/api/finance/statements", soyeon)
    flagged = {x["merchant"] for x in st["flagged"]}
    assert {"Gangnam Sushi", "Starbucks Yeoksam"} <= flagged, flagged
    open_m = {x["merchant"] for x in st["open"]}
    assert "GS25 Yeoksam" in open_m and "Coupang" not in open_m, open_m          # a cancelled payment needs no receipt
    bell = call("GET", "/api/notifications", jiwoo)
    assert any("without a receipt" in (n.get("subject") or "") for n in bell.get("items", bell)), bell
    again = call("POST", "/api/finance/statements", soyeon, {"filename": "shinhan-2026-12.xlsx", "data": base64.b64encode(buf.getvalue()).decode()})
    assert again["added"] == 0 and again["duplicates"] == 5, again
    gs = next(x for x in st["open"] if x["merchant"] == "GS25 Yeoksam" and x["last4"] == mine["last4"])
    call("PATCH", f"/api/finance/card-transactions/{gs['id']}", soyeon, {"status": "ignored", "note": "repaid by Jiwoo"})
    assert gs["id"] not in {x["id"] for x in call("GET", "/api/finance/statements", soyeon)["open"]}
    # a CP949 CSV (what Korean card portals export) with English-and-Korean mixed headers reads too
    csv_text = "Date,카드번호,Merchant,Amount,승인번호\n" + f"{day},****-{mine['last4']},Hanil Kitchen,38500,71000001\n"
    r2 = call("POST", "/api/finance/statements", soyeon, {"filename": "card.csv", "data": base64.b64encode(csv_text.encode("cp949")).decode()})
    assert r2["duplicates"] == 1 and r2["added"] == 0, r2
    print("✓ card statement (Excel, Korean columns; CP949 CSV): matched line ok, raised amount and card-paid-but-claimed-personal flagged as errors, "
          "a line missing from the statement warned, the cancelled payment ignored, re-import counted as duplicates, the holder told")

    # ---- business registration numbers and VAT ----
    bad = line(jiwoo, "Copy Center", day, 22000, "personal", "Other", {"bizNo": "220-81-62518"})
    assert ids(bad)["BIZNO_INVALID"]["sev"] == "warn", bad["checks"]
    closed = line(jiwoo, "Old Diner", day, 33000, "personal", "Meal", {"bizNo": CLOSED})
    cl = ids(closed)["BIZNO_CLOSED"]
    assert cl["sev"] == "warn" and "closed" in cl["text"] and "2025-06-30" in cl["text"], cl
    good = line(jiwoo, "Office Depot", day, 110000, "personal", "Other", {"bizNo": OPEN})
    v = ids(good)["VAT_SPLIT"]
    assert v["sev"] == "info" and "10,000" in v["text"] and "100,000" in v["text"], v
    ent = line(jiwoo, "Hanok Table", day, 220000, "personal", "Client Entertainment", {"bizNo": OPEN, "attendees": "a, b", "purpose": "x"})
    assert "VAT_SPLIT" not in ids(ent), "input VAT on client entertainment is not deductible"
    calls = len(NTS_CALLS)
    line(jiwoo, "Office Depot", day, 5500, "personal", "Other", {"bizNo": OPEN})
    assert len(NTS_CALLS) == calls and NTS_CALLS[0][0].startswith("/status?serviceKey=test%2Bkey"), NTS_CALLS[:1]
    print("✓ business numbers: a wrong check digit warns, a business the tax office lists as closed warns (since 2025-06-30), "
          "a general taxpayer's receipt splits 110,000 into 100,000 + VAT 10,000; entertainment VAT not split; answers cached")

    # ---- the journal: balanced entries in three formats, VAT on input-tax account ----
    rep = sql(tmp, "SELECT id FROM reports WHERE status='approved' ORDER BY id LIMIT 1")[0]["id"]
    line_id = sql(tmp, "SELECT id FROM expenses WHERE report_id=? AND currency='KRW' ORDER BY id LIMIT 1", rep)[0]["id"]
    sql(tmp, "UPDATE expenses SET extra=?, category='Hotel' WHERE id=?", json.dumps({"receiptOnFile": True, "bizNo": OPEN}), line_id)
    for fmt in ("kr", "sap_b1", "generic"):
        text = call("GET", f"/api/finance/journal?format={fmt}&status=all", soyeon, raw=True)
        head, body, sums = journal_entries(text, fmt)
        assert body and all(abs(d - c) < 0.5 for d, c in sums.values()), (fmt, [k for k, (d, c) in sums.items() if abs(d - c) >= 0.5])
        if fmt == "kr":
            assert head[:4] == ["전표일자", "전표번호", "라인", "차대구분"] and any(r[4] == "135" and r[5] == "부가세대급금" for r in body)
            assert any(r[4] == "812" for r in body) and any(r[4] == "253" for r in body)
        if fmt == "sap_b1":
            assert head[:5] == ["ParentKey", "LineNum", "AccountCode", "Debit", "Credit"]
    call("PUT", "/api/finance/accounting", soyeon, {"rows": []}, expect=403)          # public demo: the mapping stays
    print(f"✓ journal: {len(sums)} reports as balanced entries in the Korean (Douzone/WEHAGO), SAP Business One and generic layouts; VAT on 135")


# ---------------------------------------------------------------------------------------------------- real installation
def real_checks(tmp):
    adm = login("it@acme.example", "Acme-Admin-Start-2026")
    dept = call("POST", "/api/admin/departments", adm, {"name": "Plant", "cost_center": "CC-5100"})
    call("POST", "/api/admin/users", adm, {"email": "fin@acme.example", "name": "Finance", "role": "finance", "department_id": dept["id"],
                                           "password": "Role-Start-2026", "pilot": False})
    fin = login("fin@acme.example", "Role-Start-2026")
    call("POST", "/api/finance/cards", adm, {"last4": "5555", "department_id": dept["id"]}, expect=403)     # separation of duties
    call("POST", "/api/finance/cards", fin, {"last4": "5555", "department_id": dept["id"]})
    acc = call("GET", "/api/finance/accounting", fin)
    hotel = next(r for r in acc["rows"] if r["category"] == "Hotel" and r["kind"] == "cogs")
    assert hotel["code"] == "512" and hotel["vat"], hotel
    out = call("PUT", "/api/finance/accounting", fin, {"rows": [{**hotel, "code": "51210", "name": "여비교통비(제조)"}],
                                                       "departments": [{"id": dept["id"], "kind": "cogs"}]})
    assert next(r for r in out["rows"] if r["category"] == "Hotel" and r["kind"] == "cogs")["code"] == "51210"
    assert next(d for d in out["departments"] if d["id"] == dept["id"])["kind"] == "cogs"
    call("PUT", "/api/finance/accounting", adm, {"rows": []}, expect=403)
    print("✓ real installation: only Finance registers cards and edits the mapping; a plant is a manufacturing-cost department (5xx accounts)")


def main():
    nts = HTTPServer(("127.0.0.1", NTS), Nts)
    threading.Thread(target=nts.serve_forever, daemon=True).start()
    tmp = tempfile.mkdtemp()
    srv = start(tmp, DEMO_MODE="true")
    try:
        demo_checks(tmp)
    finally:
        srv.terminate()
        srv.wait()
    tmp = tempfile.mkdtemp()
    srv = start(tmp, DEMO_MODE="false", SEED_DEMO="false", REQUIRE_2FA="", ADMIN_EMAIL="it@acme.example", ADMIN_PASSWORD="Acme-Admin-Start-2026")
    try:
        real_checks(tmp)
    finally:
        srv.terminate()
        srv.wait()
    nts.shutdown()
    print("ALL FINANCE-LINK TESTS PASSED")


if __name__ == "__main__":
    main()
