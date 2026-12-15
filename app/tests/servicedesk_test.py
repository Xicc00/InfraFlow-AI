"""General-affairs requests on forms (purchase, supplies, certificates, facilities, business cards).

- every company starts with five forms; the Admin desk adds, changes and switches off forms (fields, choices, route);
- "I need a new monitor" finds the purchase form (keywords without a model);
- a request is checked against its form, goes through its approval route (Direct Manager, then Department Head), then
  to the Admin desk, who starts it and finishes it with a note and a file, or turns it down with the reason;
- the employee follows it, can cancel it until it is finished, and is notified; approvers see a badge;
- only the people involved see a request.

    cd app && python tests/servicedesk_test.py
"""
import base64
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
PORT = 8885
BASE = f"http://127.0.0.1:{PORT}"
DATA = tempfile.mkdtemp()
ENV = {**os.environ, "GEMINI_API_KEY": "", "ANTHROPIC_API_KEY": "", "OPENAI_BASE_URL": "", "EMBED_PROVIDER": "off", "AI_PROVIDER": "offline",
       "SECRET_KEY": "servicedesk-secret-0123456789abcdef", "DEMO_MODE": "false", "SEED_DEMO": "true", "REQUIRE_2FA": "", "DATA_DIR": DATA,
       "SCHEDULER_DELAY": "3600", "API_RATE_PER_MIN": "100000", "API_RATE_ANON_PER_MIN": "100000"}
os.environ.update({k: ENV[k] for k in ("DATA_DIR", "SECRET_KEY", "AI_PROVIDER", "EMBED_PROVIDER", "GEMINI_API_KEY", "ANTHROPIC_API_KEY", "OPENAI_BASE_URL")})
PDF = "data:application/pdf;base64," + base64.b64encode(b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF").decode()
failures = []


def check(ok, what):
    print(("  ok  " if ok else "  FAIL ") + what)
    if not ok:
        failures.append(what)


def call(method, path, token=None, data=None):
    req = urllib.request.Request(BASE + path, method=method, data=json.dumps(data if data is not None else {}).encode() if method != "GET" else None,
                                 headers={"Content-Type": "application/json", **({"Authorization": f"Bearer {token}"} if token else {})})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def login(email):
    code, r = call("POST", "/api/auth/login", data={"email": email, "password": "demo1234"})
    assert code == 200, (email, code, r)
    return r["token"]


def main():
    srv = subprocess.Popen([sys.executable, "-m", "uvicorn", "infraflow.main:app", "--port", str(PORT), "--log-level", "warning"], cwd=APP, env=ENV)
    for _ in range(240):
        try:
            urllib.request.urlopen(BASE + "/api/health", timeout=1)
            break
        except OSError:
            time.sleep(0.25)
    try:
        from infraflow import db
        emp, peer, mgr, admin = (login(f"{k}@infraflow.demo") for k in ("minji", "yuna", "jiwoo", "soyeon"))
        print("forms")
        code, types = call("GET", "/api/request-types", emp)
        by = {t["key"]: t for t in types}
        check(code == 200 and set(by) == {"purchase", "supplies", "certificate", "facility", "business_cards"}, "five starting forms")
        check(by["purchase"]["route"] == ["Direct Manager", "Department Head"] and by["supplies"]["route"] == [], "each with its approval route")
        code, s = call("POST", "/api/requests/suggest", emp, {"text": "I need a new monitor, mine flickers"})
        check(code == 200 and s["suggestion"]["type_id"] == by["purchase"]["id"], "“a new monitor” → the purchase form")
        code, s = call("POST", "/api/requests/suggest", emp, {"text": "회의실 에어컨이 고장났어요"})
        check(s["suggestion"] and s["suggestion"]["type_id"] == by["facility"]["id"], "“회의실 에어컨 고장” → the facility form")
        check(call("POST", "/api/requests/suggest", emp, {"text": "hello"})[1]["suggestion"] is None, "nothing fits → no form")
        check(db.val("SELECT COUNT(*) FROM service_requests") == 4, "the demo starts with four requests")

        print("a purchase through its route")
        pid_ = by["purchase"]["id"]
        code, r = call("POST", "/api/requests", emp, {"type_id": pid_, "values": {"item": "Monitor", "quantity": 1}})
        check(code == 400 and "required" in r["error"], "a missing required field is refused")
        code, r = call("POST", "/api/requests", emp, {"type_id": pid_, "values": {"item": "Monitor", "quantity": "two", "cost": 1, "reason": "x"}})
        check(code == 400 and "number" in r["error"], "text in a number field is refused")
        vals = {"item": "27-inch monitor", "quantity": 1, "cost": "320,000", "reason": "Second screen for design reviews", "extra": "ignored"}
        code, r = call("POST", "/api/requests", emp, {"type_id": pid_, "values": vals})
        check(code == 200 and r["status"] == "approval" and r["step_label"] == "Direct Manager" and r["approver"] == "Choi Jiwoo", "sent: with the Direct Manager")
        check(r["answers"]["cost"] == 320000 and "extra" not in r["answers"] and r["code"].startswith("SR-"), "answers cleaned against the form")
        rid = r["id"]
        check(call("GET", f"/api/requests/{rid}", peer)[0] == 404, "a colleague does not see it")
        check(any(x["id"] == rid for x in call("GET", "/api/requests", emp)[1]), "it is in the employee's list")
        before = call("GET", "/api/me", mgr)[1]["badges"]["approvals"]
        waiting = call("GET", "/api/requests?approvals=1", mgr)[1]
        check(any(x["id"] == rid for x in waiting) and before >= 1, "the manager has it waiting (and a badge)")
        check(call("POST", f"/api/requests/{rid}/decide", emp, {"decision": "approve"})[0] == 403, "the employee cannot approve it")
        check(call("POST", f"/api/requests/{rid}/decide", mgr, {"decision": "reject", "comment": ""})[0] == 400, "rejecting needs a reason")
        code, r = call("POST", f"/api/requests/{rid}/decide", mgr, {"decision": "approve", "comment": "OK"})
        check(code == 200 and r["status"] == "approval" and r["step_label"] == "Department Head", "approved → the Department Head is next")
        head = db.q1("SELECT u.email FROM service_requests s JOIN users u ON u.id=s.approver_id WHERE s.id=?", rid)["email"]
        code, r = call("POST", f"/api/requests/{rid}/decide", login(head), {"decision": "approve"})
        check(code == 200 and r["status"] == "open" and len(r["history"]) == 2, "approved twice → with the Admin desk")
        check(db.val("SELECT COUNT(*) FROM notifications WHERE kind='request_new'") >= 1, "the Admin desk is notified")

        print("the Admin desk")
        desk = call("GET", "/api/requests?desk=1", admin)[1]
        check(any(x["id"] == rid for x in desk), "it is on the desk")
        check(call("GET", "/api/requests?desk=1", emp)[0] == 403, "an employee cannot list the desk")
        check(call("POST", f"/api/requests/{rid}/work", emp, {"action": "start"})[0] == 403, "an employee cannot work on it")
        code, r = call("POST", f"/api/requests/{rid}/work", admin, {"action": "start"})
        check(code == 200 and r["status"] == "in_progress" and r["assignee"] == "Lim Soyeon", "started")
        code, r = call("POST", f"/api/requests/{rid}/work", admin, {"action": "done", "note": "Ordered; delivery on Thursday.", "pdf": PDF})
        check(code == 200 and r["status"] == "done" and r["result_url"] and r["result_file"].endswith(".pdf"), "done, with the order as a PDF")
        mine = call("GET", f"/api/requests/{rid}", emp)[1]
        check(mine["result_note"].startswith("Ordered") and not mine["can_cancel"], "the employee sees the note and the file")
        check(db.val("SELECT COUNT(*) FROM notifications WHERE kind='request_done'") >= 1, "and is notified")
        check(call("POST", f"/api/requests/{rid}/cancel", emp)[0] == 409, "a finished request cannot be cancelled")

        print("other ways it ends")
        code, r = call("POST", "/api/requests", emp, {"type_id": by["supplies"]["id"], "values": {"items": "Sticky notes ×3"}})
        check(code == 200 and r["status"] == "open", "supplies need no approval: straight to the desk")
        check(call("POST", f"/api/requests/{r['id']}/work", admin, {"action": "reject", "note": ""})[0] == 400, "turning down needs a reason")
        code, r = call("POST", f"/api/requests/{r['id']}/work", admin, {"action": "reject", "note": "Take them from the 4F supply cabinet."})
        check(code == 200 and r["status"] == "rejected", "turned down with the reason")
        code, r = call("POST", "/api/requests", emp, {"type_id": by["business_cards"]["id"], "values": {"name_ko": "김민지", "name_en": "Kim Minji",
                                                                                                         "title": "Marketing Specialist", "boxes": 1}})
        code, r = call("POST", f"/api/requests/{r['id']}/decide", mgr, {"decision": "reject", "comment": "Cards were printed in October."})
        check(code == 200 and r["status"] == "rejected", "the manager rejects business cards with a reason")
        code, r = call("POST", "/api/requests", emp, {"type_id": by["certificate"]["id"], "values": {"kind": "Career certificate (경력증명서)", "purpose": "Bank loan",
                                                                                                   "language": "Klingon", "delivery": "PDF"}})
        check(code == 400 and "options" in r["error"], "an option that is not on the form is refused")
        code, r = call("POST", "/api/requests", emp, {"type_id": by["certificate"]["id"], "values": {"kind": "Career certificate (경력증명서)", "purpose": "Bank loan",
                                                                                                   "language": "Korean", "delivery": "PDF"}})
        check(code == 200 and call("POST", f"/api/requests/{r['id']}/cancel", emp)[0] == 200, "the employee cancels a request still open")
        check(call("GET", f"/api/requests/{r['id']}", emp)[1]["status"] == "cancelled", "it shows as cancelled")

        print("editing forms")
        check(call("POST", "/api/request-types", emp, {"name": "Parking", "fields": [{"label": "Car", "type": "text"}]})[0] == 403, "employees cannot add forms")
        check(call("POST", "/api/request-types", admin, {"name": "Parking permit", "fields": []})[0] == 400, "a form needs a field")
        check(call("POST", "/api/request-types", admin, {"name": "Parking permit", "fields": [{"label": "Size", "type": "select", "options": ["one"]}]})[0] == 400,
              "a choice needs two options")
        code, t = call("POST", "/api/request-types", admin, {"name": "Parking permit", "approval": "manager", "keywords": "parking car 주차 停车",
                                                             "fields": [{"label": "Car number", "type": "text", "required": True},
                                                                        {"label": "Car number", "type": "text"},
                                                                        {"label": "Electric car", "type": "checkbox"}]})
        check(code == 200 and len({f["key"] for f in t["fields"]}) == 3 and t["route"] == ["Direct Manager"], "a new form; field keys kept apart")
        check(call("POST", "/api/requests/suggest", emp, {"text": "주차 등록하고 싶어요"})[1]["suggestion"]["type_id"] == t["id"], "its words find it")
        code, t2 = call("PATCH", f"/api/request-types/{t['id']}", admin, {"active": False})
        check(code == 200 and not t2["active"] and t2["name"] == "Parking permit", "switched off (the rest kept)")
        check(all(x["id"] != t["id"] for x in call("GET", "/api/request-types", emp)[1]), "employees no longer see it")
        check(any(x["id"] == t["id"] for x in call("GET", "/api/request-types?all=1", admin)[1]), "the Admin desk still does")
        check(call("POST", "/api/requests", emp, {"type_id": t["id"], "values": {"f1": "12가3456"}})[0] == 400, "and it cannot be used")
    finally:
        srv.terminate()
        srv.wait(10)


if __name__ == "__main__":
    main()
    if failures:
        print(f"✗ {len(failures)} failed")
        sys.exit(1)
    print("✓ requests on forms: five starting forms, the right form found, route of approvals, Admin desk fulfils with a file, forms edited")
