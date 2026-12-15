"""Policy sections that the checks did not cover before: personal car (§7.3, §7.7), proof of payment in Korea (§9.4),
changes and cancellations (§15), conference fees (§16), personal days on a business trip (§18) and split or shared
bills (§19.1, §19.3).

Part 1 calls the rules directly with hand-made lines; part 2 runs the app and goes through the screens' API calls: a car
trip typed by hand with a map screenshot attached, the car allowance an Admin sets, a report and a trip request with
personal days, and the limits page reading the two new numbers from the policy text.

    cd app && python tests/policy_gaps_test.py
"""
import base64
import datetime as dt
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

APP = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APP))
PORT = 8879
BASE = f"http://127.0.0.1:{PORT}"
ENV = {**os.environ, "GEMINI_API_KEY": "", "ANTHROPIC_API_KEY": "", "OPENAI_BASE_URL": "", "EMBED_PROVIDER": "off", "AI_PROVIDER": "offline",
       "SECRET_KEY": "policy-gaps-secret-0123456789abcdef", "DEMO_MODE": "false", "SEED_DEMO": "true", "REQUIRE_2FA": "",
       "SCHEDULER_DELAY": "3600", "API_RATE_PER_MIN": "100000", "API_RATE_ANON_PER_MIN": "100000"}
TODAY = dt.date(2026, 12, 15)
PNG = ("data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")
failures = []


def check(ok, what):
    print(("  ok  " if ok else "  FAIL ") + what)
    if not ok:
        failures.append(what)


def ids(items, sev=None):
    return {i["id"] for i in items if sev is None or i["sev"] == sev}


def rules_part():
    os.environ.update({"DATA_DIR": tempfile.mkdtemp(), "AI_PROVIDER": "offline"})
    from infraflow import db, ledger, pdfreceipt, rules
    db.init()

    def line(**v):
        return rules.normalize({"currency": "KRW", "date": "2026-12-10", "city": "Seoul", **v}, TODAY)

    def run(f, extra=None, **kw):
        kw.setdefault("has_receipt", True)
        return rules.check_expense(f, extra or {}, TODAY, **kw)

    print("§7 personal car")
    car = line(category="Personal Car", merchant="Personal car", total=18500)
    r = run(car, {"km": 100, "route": "Seoul HQ → Suwon plant"}, has_receipt=False)
    check("CAR_OK" in ids(r, "ok") and "CAR_MAP" in ids(r, "info"), "100 km × 185 = 18,500 KRW is right; no map → a note, not an error")
    check(not ids(r) & {"RECEIPT_MISSING", "RECEIPT_OK"}, "a car trip is not asked for a receipt")
    r = run(line(category="Personal Car", total=25000), {"km": 100, "route": "Seoul HQ → Suwon plant"}, has_receipt=False)
    amt = [i for i in r if i["id"] == "CAR_AMOUNT"]
    check(amt and amt[0]["sev"] == "error" and "18,500" in amt[0]["text"], "25,000 KRW for 100 km is an error that names 18,500")
    check("CAR_ROUTE" in ids(run(car, {"km": 100}, has_receipt=False), "error"), "no route → error (§7.7)")
    check("CAR_ROUTE" in ids(run(car, {"route": "Seoul → Suwon"}, has_receipt=False), "error"), "no distance → error (§7.7)")
    extra = {"km": 100, "route": "Gangnam → Jamsil", "ownCity": True}
    check("CAR_ALLOWANCE" in ids(run(car, extra, has_receipt=False, person={"car_allowance": 1}), "error"), "own city with a car allowance → error")
    check("CAR_ALLOWANCE" not in ids(run(car, extra, has_receipt=False, person={"car_allowance": 0})), "own city without the allowance → fine")
    check(ledger.CATEGORY["Personal Car"][1] == "여비교통비" and ledger.CATEGORY["Conference Fee"][1] == "교육훈련비",
          "the new categories have their accounts")

    print("§9.4 proof of payment")
    meal = line(category="Meal", merchant="Kimbap House", total=45000, time="12:30")
    check("PROOF_SIMPLE" in ids(run(meal, {"proof": "simple"}), "error"), "simple receipt for 45,000 KRW → error")
    check("PROOF_OK" in ids(run(line(category="Meal", merchant="Kimbap House", total=25000), {"proof": "simple"}), "ok"), "simple receipt for 25,000 KRW → fine")
    check("PROOF_CASH" in ids(run(meal, {"proof": "cash_personal"}), "warn"), "cash receipt for income deduction → warning")
    check("PROOF_OK" in ids(run(meal, {"proof": "tax_invoice"}), "ok"), "tax invoice → fine")
    check(not {"PROOF_OK", "PROOF_SIMPLE"} & ids(run(meal, {"proof": "simple"}, payment="corporate")), "corporate card lines are not asked")
    check(not {"PROOF_OK", "PROOF_SIMPLE"} & ids(run(line(category="Meal", total=100, currency="USD", city="New York"), {"proof": "simple"})),
          "foreign receipts are not asked")
    check(pdfreceipt.proof("현금영수증 (지출증빙)\n합계 12,000") == "cash_business" and pdfreceipt.proof("현금영수증 소득공제") == "cash_personal"
          and pdfreceipt.proof("간이영수증") == "simple" and pdfreceipt.proof("전자세금계산서") == "tax_invoice"
          and pdfreceipt.proof("카드매출전표 승인번호 1234") == "card" and pdfreceipt.proof("Hotel folio") is None, "PDF text: the kind of proof is read")

    print("§19.3 one bill split, §19.1 one bill claimed twice")
    a = line(category="Meal", merchant="Hanok Grill", total=18000, time="19:10")
    others = [{"id": 7, "merchant": "Hanok Grill", "date": "2026-12-10", "time": "19:12", "amount": 17000, "amount_krw": 17000, "category": "Meal"}]
    sp = [i for i in run(a, others=others) if i["id"] == "SPLIT"]
    check(sp and sp[0]["sev"] == "warn" and "#7" in sp[0]["text"] and "35,000" in sp[0]["text"], "18,000 + 17,000 at one place and time → split warning")
    far = [{**others[0], "time": "12:00"}]
    check("SPLIT" not in ids(run(a, others=far)), "lunch and dinner at the same place are two bills")
    taxi = line(category="Taxi", merchant="Kakao T", total=18000, time="23:10")
    check("SPLIT" not in ids(run(taxi, others=[{**others[0], "merchant": "Kakao T", "category": "Taxi", "time": "23:40"}])), "two taxi rides are not a split bill")
    same = [{**others[0], "amount": 18000, "amount_krw": 18000, "time": "19:10"}]
    r = run(a, others=same)
    check("DUPLICATE" in ids(r) and "SPLIT" not in ids(r), "the same amount is a duplicate, not a split")
    big = line(category="Client Entertainment", merchant="Hanok Grill", total=150000, time="19:00", persons=2)
    sh = [i for i in run(big, colleagues=[{"id": 9, "amount_krw": 140000, "time": "19:05", "name": "Park Jiwoo"}]) if i["id"] == "SPLIT_SHARED"]
    check(sh and "Park Jiwoo" in sh[0]["text"] and "290,000" in sh[0]["text"], "a colleague claimed the same dinner → warning with the name")
    check("SPLIT_SHARED" not in ids(run(big, colleagues=[{"id": 9, "amount_krw": 9000, "time": "08:00", "name": "Park Jiwoo"}])),
          "breakfast there the same day is someone else's bill")

    print("§18 personal days")
    trip = {"start": dt.date(2026, 12, 7), "end": dt.date(2026, 12, 9), "travel_start": dt.date(2026, 12, 5), "travel_end": dt.date(2026, 12, 13)}
    check([d.day for d in rules.personal_days(trip)] == [5, 6, 10, 11, 12, 13], "personal days: 5–6 and 10–13 December")
    hotel = line(category="Hotel", merchant="Haeundae Hotel", city="Busan", total=600000, nights=8, date="2026-12-13")
    pn = [i for i in run(hotel, trip=trip) if i["id"] == "PERSONAL_NIGHTS"]
    check(pn and pn[0]["sev"] == "error" and "5 of 8" in pn[0]["text"], "8 nights from 5 Dec: 5 are personal (6–8 Dec are paid)")
    biz = line(category="Hotel", merchant="Haeundae Hotel", city="Busan", total=200000, nights=2, date="2026-12-09")
    check("PERSONAL_NIGHTS" not in ids(run(biz, trip=trip)), "the nights of 7 and 8 December are business nights")
    biz3 = line(category="Hotel", merchant="Haeundae Hotel", city="Busan", total=300000, nights=3, date="2026-12-09")
    check("PERSONAL_NIGHTS" not in ids(run(biz3, trip=trip)), "the evening before the first business day is paid too")
    ride = line(category="Taxi", merchant="Busan taxi", city="Busan", total=15000, date="2026-12-11", time="23:00")
    check("PERSONAL_DAY" in ids(run(ride, trip=trip), "error"), "a taxi on a personal day → error")
    ride2 = line(category="Taxi", merchant="Busan taxi", city="Busan", total=15000, date="2026-12-13", time="23:00")
    check("PERSONAL_DAY" not in ids(run(ride2, trip=trip)), "the ride to the airport on the day of the flight home is paid")
    dinner = line(category="Meal", merchant="Jagalchi", city="Busan", total=20000, date="2026-12-06")
    check("PERSONAL_DAY" in ids(run(dinner, trip=trip), "error"), "a meal on a personal day → error")
    check("OUTSIDE_TRIP" not in ids(run(dinner, trip=trip)), "inside the travel dates is not outside the trip")
    fly = line(category="Airfare", merchant="Korean Air", total=420000, date="2026-11-20", city="Busan")
    fx = {"usedDate": "2026-12-05", "cabin": "Economy"}
    check("AIR_PERSONAL" in ids(run(fly, fx, trip=trip), "error"), "airfare with personal days needs the business-dates quote")
    over = [i for i in run(fly, {**fx, "businessFare": 380000}, trip=trip) if i["id"] == "AIR_PERSONAL"]
    check(over and "380,000" in over[0]["text"], "above the business-dates fare → error naming the fare")
    check("AIR_PERSONAL_OK" in ids(run(fly, {**fx, "businessFare": 450000}, trip=trip), "ok"), "within the business-dates fare → fine")
    plain = {"start": trip["start"], "end": trip["end"]}
    check(not ids(run(fly, {"usedDate": "2026-12-07"}, trip=plain)) & {"AIR_PERSONAL", "AIR_PERSONAL_OK"}, "no personal days → no quote asked")
    rep = {"purpose": "Busan client", "destination": "Busan", "start_date": "2026-12-07", "end_date": "2026-12-09", "travel_start": "2026-12-05",
           "travel_end": "2026-12-13", "cost_center": "CC-3107", "overseas": 0, "meals_provided": 0}
    pre = rules.check_report(rep, [], TODAY)
    check("PERSONAL_DAYS" in ids(pre["items"], "info"), "the report pre-check lists the personal days for the approver")
    check(rules.per_diem(rep)["days"] == 3, "per diem counts the business days only")

    print("§15 changes and cancellations, §16 conference fees")
    fee = line(category="Change or Cancellation", merchant="Korean Air", total=60000)
    check("CHANGE_REASON" in ids(run(fee), "error"), "no reason → error")
    check("CHANGE_REASON" in ids(run(fee, {"changeReason": "business"}), "error"), "a reason without what happened → error")
    check("CHANGE_OK" in ids(run(fee, {"changeReason": "business", "changeNote": "ABC Corp moved the meeting"}), "ok"), "business reason written → fine")
    check("CHANGE_OK" in ids(run(fee, {"changeReason": "disruption", "changeNote": "Typhoon, flights cancelled"}), "ok"), "a disruption → fine (§17.4)")
    check("CHANGE_REASON" in ids(run(fee, {"changeReason": "personal", "changeNote": "family event"}), "error"), "personal reason → the employee pays")
    check("CHANGE_REASON" in ids(run(fee, {"changeReason": "no_show", "changeNote": "forgot to cancel"}), "error"), "no-show → the employee pays")
    conf = line(category="Conference Fee", merchant="AI Summit Seoul", total=350000)
    r = run(conf)
    check("CONF_APPROVAL" in ids(r, "error") and "CONF_MEALS" in ids(r, "info"), "registration without approval → error, plus the meals note")
    check("CONF_OK" in ids(run(conf, {"registrationApproved": True}), "ok"), "approved registration → fine")
    check(pdfreceipt.parse("AI Summit Seoul 2026\nRegistration fee\n2026-12-01\nTotal 350,000 KRW")["category"] == "Conference Fee",
          "a registration receipt is read as a conference fee")
    check(pdfreceipt.parse("Korean Air\nE-ticket change fee\n2026-12-01\nTotal 60,000 KRW")["category"] == "Airfare",
          "an airline document stays airfare unless it says cancellation or change fee first")
    with rules.voice("employee"):
        for i in run(fee, {"changeReason": "personal", "changeNote": "family event"}) + run(car, {"km": 100, "route": "A → B"}, has_receipt=False):
            check("{" not in i["text"], f"{i['id']}: no placeholder left in the text")
    from infraflow import i18n
    sample = run(meal, {"proof": "simple"}) + run(fee, {"changeReason": "no_show", "changeNote": "forgot"}) + run(hotel, trip=trip) \
        + run(big, colleagues=[{"id": 9, "amount_krw": 140000, "time": "19:05", "name": "Park Jiwoo"}]) + pre["items"]
    for lang in ("ko", "zh"):
        i18n.set_lang(lang)
        loc = rules.localize(sample)
        check(all("{" not in i["text"] for i in loc) and any(ord(c) > 0x3000 for c in loc[0]["text"]), f"{lang}: the new texts are complete")
    i18n.set_lang("en")


def call(method, path, token=None, data=None):
    req = urllib.request.Request(BASE + path, method=method, data=json.dumps(data if data is not None else {}).encode()
                                 if method in ("POST", "PUT", "PATCH", "DELETE") else None,
                                 headers={"Content-Type": "application/json", **({"Authorization": f"Bearer {token}"} if token else {})})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            body = r.read()
            return r.status, (json.loads(body) if body[:1] in (b"{", b"[") else body)
    except urllib.error.HTTPError as e:
        body = e.read()
        return e.code, (json.loads(body) if body[:1] in (b"{", b"[") else body)


def login(email):
    code, r = call("POST", "/api/auth/login", data={"email": email, "password": "demo1234"})
    assert code == 200, (email, code, r)
    return r["token"]


def app_part():
    env = {**ENV, "DATA_DIR": tempfile.mkdtemp()}
    srv = subprocess.Popen([sys.executable, "-m", "uvicorn", "infraflow.main:app", "--port", str(PORT), "--log-level", "warning"], cwd=APP, env=env)
    for _ in range(240):
        try:
            urllib.request.urlopen(BASE + "/api/health", timeout=1)
            break
        except OSError:
            time.sleep(0.25)
    try:
        emp, admin = login("minji@infraflow.demo"), login("soyeon@infraflow.demo")
        print("personal car typed by hand")
        code, scan = call("POST", "/api/receipts/manual", emp, {"category": "Personal Car"})
        check(code == 200 and scan["fields"]["category"] == "Personal Car" and scan["receipt"] is None and scan["manual"], "a car line starts without a receipt")
        check("CAR_ROUTE" in ids(scan["checks"], "error"), "it asks for the route and distance at once")
        f = {**scan["fields"], "total": 37000, "date": "2026-12-10"}
        extra = {"km": 200, "route": "Seoul HQ → Suwon plant → Seoul HQ"}
        code, r = call("POST", "/api/receipts/check", emp, {"fields": f, "extra": extra})
        check(code == 200 and "CAR_OK" in ids(r["checks"], "ok") and "CAR_MAP" in ids(r["checks"], "info"), "200 km at 185 = 37,000 KRW; a map would help")
        code, att = call("POST", "/api/receipts/attach", emp, {"image": PNG})
        check(code == 200 and att["receipt"].endswith(".png") and "/api/files/" in att["receipt_url"], "a map screenshot is stored without reading it")
        code, r = call("POST", "/api/receipts/check", emp, {"fields": f, "extra": extra, "receipt": att["receipt"], "receipt_hash": att["receipt_hash"]})
        check("CAR_MAP" not in ids(r["checks"]), "with the map attached the note goes away")
        code, e = call("POST", "/api/expenses", emp, {"fields": f, "extra": extra, "receipt": att["receipt"], "receipt_hash": att["receipt_hash"],
                                                       "source": "Manual entry"})
        check(code == 200 and e["category"] == "Personal Car" and e["amount_krw"] == 37000, "the car line is saved in the inbox")
        code, _ = call("POST", "/api/receipts/attach", emp, {"image": "data:image/png;base64,bm90IGFuIGltYWdl"})
        check(code == 400, "something that is not a picture is refused")

        print("car allowance (Admin)")
        people = call("GET", "/api/admin/users", admin)[1]
        minji = next(u for u in people if u["email"] == "minji@infraflow.demo")
        check(call("PATCH", f"/api/admin/users/{minji['id']}", emp, {"car_allowance": True})[0] == 403, "an employee cannot set it")
        check(call("PATCH", f"/api/admin/users/{minji['id']}", admin, {"car_allowance": True})[0] == 200, "the Admin sets it")
        check(next(u for u in call("GET", "/api/admin/users", admin)[1] if u["id"] == minji["id"])["car_allowance"] == 1, "the list shows it")
        code, r = call("POST", "/api/receipts/check", emp, {"fields": f, "extra": {**extra, "ownCity": True}})
        check("CAR_ALLOWANCE" in ids(r["checks"], "error"), "fuel in the own city is refused for her now")

        print("personal days on a report and a trip request")
        base = {"title": "Busan client visit", "purpose": "Client workshop", "destination": "Busan", "start_date": "2026-12-07",
                "end_date": "2026-12-09", "cost_center": "CC-3107"}
        code, r = call("POST", "/api/reports", emp, {**base, "travel_start": "2026-12-08"})
        check(code == 400 and "§18.1" in r.get("error", ""), "a travel start inside the business dates is refused")
        code, rep = call("POST", "/api/reports", emp, {**base, "travel_start": "2026-12-05", "travel_end": "2026-12-13"})
        check(code == 200 and rep["travel_start"] == "2026-12-05", "the report keeps the travel dates")
        check("PERSONAL_DAYS" in ids(rep["precheck"]["items"]), "its pre-check names the personal days")
        code, r = call("PATCH", f"/api/reports/{rep['id']}", emp, {"travel_end": "2026-12-08"})
        check(code == 400, "a travel end before the last business day is refused")
        meal = {"merchant": "Jagalchi", "total": 20000, "currency": "KRW", "date": "2026-12-11", "category": "Meal", "city": "Busan"}
        code, r = call("POST", "/api/receipts/check", emp, {"fields": meal, "report_id": rep["id"]})
        check("PERSONAL_DAY" in ids(r["checks"], "error"), "a meal on 11 December, a personal day, is refused on this report")
        code, r = call("PATCH", f"/api/reports/{rep['id']}", emp, {"travel_start": "", "travel_end": ""})
        check(code == 200 and not r.get("travel_start") and "PERSONAL_DAYS" not in ids(r["precheck"]["items"]), "the personal days can be taken out again")
        start = (dt.date.today() + dt.timedelta(days=30))
        trip = {"purpose": "Tokyo agency workshop", "destination": "Tokyo", "overseas": True, "start_date": start.isoformat(),
                "end_date": (start + dt.timedelta(days=2)).isoformat(), "travel_end": (start + dt.timedelta(days=4)).isoformat(),
                "cost_center": "CC-3107", "travelers": 1}
        code, t = call("POST", "/api/trips", emp, trip)
        check(code == 200, f"a trip request with two personal days after it ({code})")
        mine = call("GET", "/api/trips", emp)[1]["mine"]
        tr = next(x for x in mine if x["destination"] == "Tokyo" and x["start_date"] == trip["start_date"])
        check(len(tr["personal_days"]) == 2 and tr["travel_end"] == trip["travel_end"], "the request shows its personal days to the approver")
        code, r = call("POST", "/api/trips", emp, {**trip, "travel_start": (start + dt.timedelta(days=1)).isoformat()})
        check(code == 400, "a trip request with the travel start inside the trip is refused")

        print("the limits page")
        rows = call("GET", "/api/admin/limits", admin)[1]
        rows = rows if isinstance(rows, list) else rows.get("items") or rows.get("limits") or []
        got = {r["key"]: r for r in rows}
        check(got.get("car_km_rate", {}).get("policy_value") == 185 and got["car_km_rate"]["status"] == "ok", "the per-km rate is read from §7.3")
        check(got.get("simple_receipt_max", {}).get("policy_value") == 30000 and got["simple_receipt_max"]["status"] == "ok",
              "the simple-receipt limit is read from §9.4")
    finally:
        srv.terminate()
        srv.wait(10)


if __name__ == "__main__":
    rules_part()
    app_part()
    if failures:
        print(f"✗ {len(failures)} failed")
        sys.exit(1)
    print("✓ policy gaps: personal car, proof of payment, split and shared bills, personal days, changes and conference fees")
