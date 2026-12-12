"""Internal controls (v1.7): cost-center co-sign, the append-only hash-chained audit log, people imported from CSV,
health alerts, the shared-server warning, seals in the reader's language and text with backslashes stored as written.

    cd app && python tests/controls_test.py
"""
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

PORT, HOOK_PORT = 8781, 8782
BASE = f"http://127.0.0.1:{PORT}"
ENV = {**os.environ, "GEMINI_API_KEY": "", "ANTHROPIC_API_KEY": "", "EMBED_PROVIDER": "off", "AI_PROVIDER": "offline",
       "SECRET_KEY": "controls-test-secret-0123456789abcdef"}
HOOK = []


class Hook(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        HOOK.append(json.loads(self.rfile.read(int(self.headers["content-length"]))))
        self.send_response(200)
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"ok")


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


def call(method, path, token=None, data=None, expect=200, headers=None):
    h = {"Content-Type": "application/json", **({"Authorization": f"Bearer {token}"} if token else {}), **(headers or {})}
    req = urllib.request.Request(BASE + path, method=method, data=json.dumps(data).encode() if data is not None else None, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            code, body = r.status, r.read()
    except urllib.error.HTTPError as e:
        code, body = e.code, e.read()
    out = json.loads(body) if body[:1] in (b"{", b"[") else body
    assert code == expect, f"{method} {path} → {code} (expected {expect}): {str(out)[:400]}"
    return out


def login(email, pw="demo1234"):
    return call("POST", "/api/auth/login", data={"email": email, "password": pw})["token"]


def report_with_line(token, cc, title="Factory line visit", amount=86000):
    import datetime as dt
    day = str(dt.date.today() - dt.timedelta(days=4))
    r = call("POST", "/api/reports", token, {"title": title, "purpose": "Line acceptance test", "destination": "Pyeongtaek", "overseas": False,
                                             "start_date": day, "end_date": day, "cost_center": cc})
    call("POST", "/api/expenses", token, {"fields": {"merchant": "KORAIL", "date": day, "time": "08:10", "total": amount, "currency": "KRW",
                                                     "category": "Public Transport", "city": "Pyeongtaek"},
                                          "extra": {"receiptOnFile": True}, "report_id": r["id"]})
    return r


# ---------------------------------------------------------------------------------------------------- demo company
def demo_checks(tmp):
    minji, jiwoo, soyeon = login("minji@infraflow.demo"), login("jiwoo@infraflow.demo"), login("soyeon@infraflow.demo")
    dohyun = login("dohyun@infraflow.demo")

    # ---- a report charged to a project's cost center: the project owner co-signs ----
    r = report_with_line(minji, "CC-7310")
    pre = call("GET", f"/api/reports/{r['id']}", minji)["precheck"]
    assert pre["chain"][:2] == ["Direct Manager", "Cost Center Owner"], pre["chain"]
    note = next(i for i in pre["items"] if i["id"] == "CC_COSIGN")
    assert "Smart Factory project" in note["text"] and "Kwon Dohyun" in note["text"], note
    call("POST", f"/api/reports/{r['id']}/submit", minji, {"note": ""})
    rep = call("GET", f"/api/reports/{r['id']}", jiwoo)
    aid = next(a["id"] for a in rep["approvals"] if a["step"] == 1 and not a["decision"])
    call("POST", f"/api/approvals/{aid}/decide", jiwoo, {"decision": "approve"})
    rep = call("GET", f"/api/reports/{r['id']}", minji)
    step2 = next(a for a in rep["approvals"] if a["step"] == 2)
    assert step2["label"] == "Cost Center Owner" and step2["approver"] == "Kwon Dohyun" and not step2["decision"], step2
    assert any(r["code"] in json.dumps(x) for x in call("GET", "/api/approvals?status=pending", dohyun))
    call("POST", f"/api/approvals/{step2['id']}/decide", dohyun, {"decision": "approve"})
    assert call("GET", f"/api/reports/{r['id']}", minji)["status"] == "approved"
    # the employee's own department code: no extra step
    own = report_with_line(minji, "CC-3107", "Own budget")
    assert call("GET", f"/api/reports/{own['id']}", minji)["precheck"]["chain"] == ["Direct Manager"]
    # cost centers: anyone on the Admin desk adds a project; the demo's own project keeps its owner
    cc = call("GET", "/api/admin/cost-centers", soyeon)
    seeded = next(c for c in cc if c["code"] == "CC-7310")
    call("PATCH", f"/api/admin/cost-centers/{seeded['id']}", soyeon, {"owner_id": seeded["owner_id"]}, expect=403)
    call("POST", "/api/admin/cost-centers", soyeon, {"code": "CC-1102", "name": "Sales again", "owner_id": seeded["owner_id"]}, expect=409)
    added = call("POST", "/api/admin/cost-centers", soyeon, {"code": "CC-8800", "name": "Booth at KOEX", "owner_id": seeded["owner_id"]})
    call("PATCH", f"/api/admin/cost-centers/{added['id']}", soyeon, {"active": False})
    call("POST", "/api/admin/cost-centers", minji, {"code": "CC-8801", "name": "Mine", "owner_id": 1}, expect=403)
    print("✓ cost-center co-sign: a report on the Smart Factory budget goes Manager → project owner (Kwon Dohyun); own budget: no extra step")

    # ---- text with backslashes, quotes and percent signs is stored exactly as written ----
    tricky = 'C:\\Users\\kim\\new folder\\t \\n 50% "quoted" \'single\' \\\\server\\share ₩ 한글 中文'
    t = report_with_line(minji, "CC-3107", tricky)
    assert call("GET", f"/api/reports/{t['id']}", minji)["title"] == tricky[:120]
    assert sql(tmp, "SELECT title FROM reports WHERE id=?", t["id"])[0]["title"] == tricky[:120]
    print("✓ backslashes, quotes and % are stored and read back exactly as written (the same on SQLite and MySQL)")

    # ---- the audit log: hash chain, append-only ----
    v = call("GET", "/api/admin/audit/verify", soyeon)
    assert v["ok"] and v["rows"] > 10 and v["guard"]["on"], v
    for bad in ("UPDATE audit SET detail='forged' WHERE id=1", "DELETE FROM audit WHERE id=2"):
        try:
            sql(tmp, bad)
            raise SystemExit(f"the database must refuse: {bad}")
        except AssertionError as e:
            assert "append-only" in str(e), str(e)[-300:]
    sec = {c["key"]: c for c in call("GET", "/api/admin/security", soyeon)["checks"]}
    assert sec["audit"]["status"] == "ok" and sec["cohost"]["status"] == "ok", (sec["audit"], sec["cohost"])
    # someone with database access lifts the guard and edits an entry: the chain shows where
    victim = sql(tmp, "SELECT id FROM audit WHERE action='approve' ORDER BY id LIMIT 1")[0]["id"]
    sql(tmp, "DROP TRIGGER IF EXISTS audit_append_only_u")
    sql(tmp, "UPDATE audit SET detail=? WHERE id=?", "nothing to see", victim)
    v = call("GET", "/api/admin/audit/verify", soyeon)
    assert not v["ok"] and v["broken_at"] == victim and v["reason"] == "changed", v
    assert {c["key"]: c for c in call("GET", "/api/admin/security", soyeon)["checks"]}["audit"]["status"] == "bad"
    print(f"✓ audit log: hash chain over {v['rows']}+ entries; UPDATE and DELETE refused by the database; an edit made around the guard shows at #{victim}")


# ---------------------------------------------------------------------------------------------------- units
def prune_check():
    """Retention removes the oldest rows; the chain still verifies from the anchor."""
    code = """
import time, datetime as dt
from infraflow import db
db.init()
for i in range(5):
    db.audit(None, "old", "x", i, "before")
time.sleep(1.2)
cut = db.now_s()
for i in range(3):
    db.audit(None, "new", "x", i, "after")
n = db.audit_prune(cut)
v = db.verify_audit()
assert n >= 5 and v["ok"] and v["anchor"] and db.val("SELECT COUNT(*) FROM audit WHERE action='old'") == 0, (n, v)
db.audit(None, "next", "x", 1, "after prune")
assert db.verify_audit()["ok"]
print("pruned", n)
"""
    out = subprocess.run([sys.executable, "-c", code], cwd=APP, capture_output=True, text=True, env={**ENV, "DATA_DIR": tempfile.mkdtemp()})
    assert out.returncode == 0 and "pruned" in out.stdout, out.stdout + out.stderr[-2500:]
    print("✓ retention: the oldest audit rows go, the last removed hash is the anchor, the remaining chain still verifies")


# ---------------------------------------------------------------------------------------------------- a real installation
CSV_BAD = """email,name,department,role,position,cost_center
lee@acme.example,Lee Jun,Sales,employee,member,
not-an-email,Nobody,Sales,employee,member,
kang@acme.example,Kang Mira,Logistics,manager,manager,
yoo@acme.example,Yoo Bin,Sales,wizard,member,
"""
CSV_GOOD = """이메일,이름,부서,역할,직책,직위,코스트 센터,언어
lee@acme.example,Lee Jun,Sales,employee,member,Account Manager,,ko
kang@acme.example,Kang Mira,Logistics,manager,manager,Logistics Lead,CC-5120,en
cho@acme.example,Cho Ara,Logistics,employee,,Driver,,zh
"""


def real_checks(tmp):
    adm = login("it@acme.example", "Acme-Admin-Start-2026")
    dept = call("POST", "/api/admin/departments", adm, {"name": "Sales", "cost_center": "CC-1100"})
    # ---- people from a CSV file ----
    p = call("POST", "/api/admin/users/import", adm, {"csv": CSV_BAD})
    probs = {r["email"]: r["problem"] for r in p["rows"]}
    assert p["summary"] == {"create": 1, "update": 0, "skip": 0, "error": 3}, p["summary"]
    assert probs["not-an-email"] == "Not a valid e-mail address" and probs["yoo@acme.example"] == "Unknown role"
    assert "cost center" in probs["kang@acme.example"]
    call("POST", "/api/admin/users/import", adm, {"csv": CSV_BAD, "apply": True}, expect=400)
    p = call("POST", "/api/admin/users/import", adm, {"csv": CSV_GOOD})
    assert p["summary"]["create"] == 3 and not p["summary"]["error"] and p["new_departments"] == [{"name": "Logistics", "cost_center": "CC-5120", "new": True}], p
    done = call("POST", "/api/admin/users/import", adm, {"csv": CSV_GOOD, "apply": True})
    assert done["summary"]["create"] == 3 and len(done["passwords"]) == 3 and done["new_departments"] == 1
    pw = {x["email"]: x["temporary_password"] for x in done["passwords"]}
    kang = login("kang@acme.example", pw["kang@acme.example"])
    me = call("GET", "/api/me", kang)["user"]
    assert me["role"] == "manager" and me["department"] == "Logistics", me
    logi = next(d for d in call("GET", "/api/admin/departments", adm) if d["name"] == "Logistics")
    assert logi["manager"] == "Kang Mira" and logi["cost_center"] == "CC-5120"
    again = call("POST", "/api/admin/users/import", adm, {"csv": CSV_GOOD.replace("Driver", "Senior Driver")})
    assert again["summary"] == {"create": 0, "update": 1, "skip": 2, "error": 0}, again["summary"]
    call("POST", "/api/admin/users/import", kang, {"csv": CSV_GOOD}, expect=403)
    big = "email,name,department\n" + "".join(f"p{i}@acme.example,Person {i},Sales\n" for i in range(12))
    call("POST", "/api/admin/users/import", adm, {"csv": big, "apply": True}, expect=402)     # PLAN_SEATS=12 in this run
    assert dept["name"] == "Sales"
    print("✓ CSV import: preview with line-by-line problems, nothing imported while errors remain; Korean headers; new department "
          "with its manager; one-time passwords sign in; a second run updates only what changed; plan seats enforced")

    # ---- health checks and alerts ----
    st = call("POST", "/api/admin/jobs/health", adm)
    assert st["ok"] and "disk" in st["result"]["alerted"], st                    # ALERT_DISK_FREE_PCT=101: the disk check fails
    msg = HOOK[-1]["text"]
    assert "Disk space" in msg and "InfraFlow AI" in msg, HOOK[-1]
    n = len(HOOK)
    call("POST", "/api/admin/jobs/health", adm)
    assert len(HOOK) == n, "no second alert while nothing changes"
    bell = call("GET", "/api/notifications", adm)
    assert any("Disk space" in (x.get("subject") or "") for x in bell.get("items", bell)), bell
    call("GET", "/api/health?detail=1")                                                   # no token: just alive
    d = call("GET", "/api/health?detail=1", headers={"X-Health-Token": "monitor-token-123"}, expect=503)
    assert not d["ok"] and any(c["check"] == "disk" and not c["ok"] for c in d["checks"]), d
    call("GET", "/api/health?detail=1", headers={"X-Health-Token": "wrong"})
    sec = {c["key"]: c for c in call("GET", "/api/admin/security", adm)["checks"]}
    assert sec["cohost"]["status"] == "warn" and sec["cohost"]["vars"]["sites"] == "flight-ai.top", sec["cohost"]
    assert call("GET", "/api/config")["seal_style"] == "local"
    print("✓ health: a failing check alerts once (Slack webhook + the Admins' bell), /api/health?detail=1 needs the monitor token; "
          "the check-up names the other website on this server (flight-ai.top); seals can speak the reader's language")


def main():
    prune_check()
    hook = HTTPServer(("127.0.0.1", HOOK_PORT), Hook)
    threading.Thread(target=hook.serve_forever, daemon=True).start()
    tmp = tempfile.mkdtemp()
    srv = start(tmp, DEMO_MODE="true")
    try:
        demo_checks(tmp)
    finally:
        srv.terminate()
        srv.wait()
    tmp = tempfile.mkdtemp()
    sites = pathlib.Path(tempfile.mkdtemp())
    (sites / "flight-ai.top.caddy").write_text("flight-ai.top {\n  reverse_proxy flightpulse-ai:8000\n}\n")
    srv = start(tmp, DEMO_MODE="false", SEED_DEMO="false", REQUIRE_2FA="", ADMIN_EMAIL="it@acme.example", ADMIN_PASSWORD="Acme-Admin-Start-2026",
                PLAN_SEATS="12", ALERT_WEBHOOK_URL=f"http://127.0.0.1:{HOOK_PORT}/hook", ALERT_WEBHOOK_KIND="slack", ALERT_DISK_FREE_PCT="101",
                HEALTH_TOKEN="monitor-token-123", SITES_DIR=str(sites), SEAL_STYLE="local")
    try:
        real_checks(tmp)
    finally:
        srv.terminate()
        srv.wait()
    hook.shutdown()
    print("ALL CONTROLS TESTS PASSED")


if __name__ == "__main__":
    main()
