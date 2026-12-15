"""Annual budgets per cost center.

- Finance or the Admin desk sets a budget per cost center and year; the demo starts with this year's budgets;
- used / waiting for approval / pre-approved trips and the share of the budget are worked out per cost center;
- a manager sees only the cost centers of the departments and projects they answer for; an employee none;
- the approver of a report sees what approving it does to the budget (from 80 % a warning, above 100 % an alert);
- when an approval takes a cost center past 80 % or 100 %, Finance gets a notification;
- wrong input is refused (unknown cost center, a far-away year, not a number).

    cd app && python tests/budgets_test.py
"""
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
PORT = 8883
BASE = f"http://127.0.0.1:{PORT}"
DATA = tempfile.mkdtemp()
ENV = {**os.environ, "GEMINI_API_KEY": "", "ANTHROPIC_API_KEY": "", "OPENAI_BASE_URL": "", "EMBED_PROVIDER": "off", "AI_PROVIDER": "offline",
       "SECRET_KEY": "budgets-secret-0123456789abcdef-01", "DEMO_MODE": "false", "SEED_DEMO": "true", "REQUIRE_2FA": "", "DATA_DIR": DATA,
       "SCHEDULER_DELAY": "3600", "API_RATE_PER_MIN": "100000", "API_RATE_ANON_PER_MIN": "100000"}
os.environ.update({k: ENV[k] for k in ("DATA_DIR", "SECRET_KEY", "AI_PROVIDER", "EMBED_PROVIDER", "GEMINI_API_KEY", "ANTHROPIC_API_KEY", "OPENAI_BASE_URL")})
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


def login(email, pw="demo1234"):
    code, r = call("POST", "/api/auth/login", data={"email": email, "password": pw})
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
        admin, mgr, emp = login("soyeon@infraflow.demo"), login("jiwoo@infraflow.demo"), login("minji@infraflow.demo")
        dept = call("GET", "/api/admin/departments", admin)[1]
        code, r = call("POST", "/api/admin/users", admin, {"name": "Kang Eunbi", "email": "eunbi@infraflow.demo", "role": "finance",
                                                           "department_id": dept[0]["id"], "title": "Accountant", "password": "Budget-pass-2026"})
        assert code == 200, r
        fin = login("eunbi@infraflow.demo", "Budget-pass-2026")
        year = db.today().year

        print("the list")
        code, b = call("GET", "/api/budgets", fin)
        rows = {r["code"]: r for r in b["rows"]}
        check(code == 200 and b["year"] == year and b["can_edit"] and len(rows) == 6, "Finance sees six cost centers and may edit")
        mk = rows["CC-3107"]
        check(mk["budget"] == 6_000_000 and mk["used"] > 0 and mk["pending"] > 0 and mk["committed"] > 0, "Marketing: budget, used, waiting, pre-approved")
        check(mk["pct"] == round((mk["used"] + mk["pending"] + mk["committed"]) * 100 / mk["budget"]) and mk["remaining"] == mk["budget"] - mk["used"] - mk["pending"] - mk["committed"],
              "share and remaining add up")
        check(rows["CC-7310"]["kind"] == "project" and rows["CC-1102"]["kind"] == "department", "departments and projects")
        code, m = call("GET", "/api/budgets", mgr)
        check(code == 200 and [r["code"] for r in m["rows"]] == ["CC-3107"] and not m["can_edit"], "the Marketing manager sees Marketing only, read-only")
        check(call("GET", "/api/budgets", emp)[0] == 403, "an employee does not see budgets")
        check(call("PUT", "/api/budgets", mgr, {"cost_center": "CC-3107", "year": year, "amount_krw": 1})[0] == 403, "a manager cannot set one")

        print("setting budgets")
        check(call("PUT", "/api/budgets", fin, {"cost_center": "CC-0000", "year": year, "amount_krw": 1000})[0] == 400, "unknown cost center refused")
        check(call("PUT", "/api/budgets", fin, {"cost_center": "CC-3107", "year": year + 9, "amount_krw": 1000})[0] == 400, "a far-away year refused")
        check(call("PUT", "/api/budgets", fin, {"cost_center": "CC-3107", "year": year, "amount_krw": "lots"})[0] == 400, "not a number refused")
        code, r = call("PUT", "/api/budgets", fin, {"cost_center": "CC-9001", "year": year + 1, "amount_krw": "4,000,000"})
        check(code == 200 and r["row"]["budget"] == 4_000_000, "next year's budget, typed with commas")
        nxt = {r["code"]: r for r in call("GET", f"/api/budgets?year={year + 1}", fin)[1]["rows"]}
        check(nxt["CC-9001"]["budget"] == 4_000_000 and nxt["CC-3107"]["budget"] is None, "next year has only that one")
        code, r = call("PUT", "/api/budgets", fin, {"cost_center": "CC-9001", "year": year + 1, "amount_krw": ""})
        check(code == 200 and r["row"]["budget"] is None, "a budget can be removed")
        check(db.val("SELECT COUNT(*) FROM audit WHERE action='budget'") >= 2, "changes are in the audit log")

        print("the approver's view")
        rep = db.q1("""SELECT r.id, r.total_krw FROM reports r JOIN approvals a ON a.report_id=r.id AND a.decision IS NULL
                       JOIN users u ON u.id=a.approver_id WHERE r.status='submitted' AND r.cost_center='CC-3107' AND u.email='jiwoo@infraflow.demo'
                       ORDER BY r.total_krw DESC LIMIT 1""")
        code, full = call("GET", f"/api/reports/{rep['id']}", mgr)
        bi = full.get("budget_impact")
        check(code == 200 and bi and bi["code"] == "CC-3107" and bi["after"] - bi["before"] == rep["total_krw"], "the approver sees the report's effect on Marketing's budget")
        check(bi["level"] == ("over" if bi["pct_after"] > 100 else "warn" if bi["pct_after"] >= 80 else "ok"), f"level {bi['level']} at {bi['pct_after']}%")
        owner = db.q1("SELECT email FROM users WHERE id=(SELECT user_id FROM reports WHERE id=?)", rep["id"])["email"]
        mine = call("GET", f"/api/reports/{rep['id']}", login(owner))[1]
        check("budget_impact" not in mine, "the employee does not see the budget")
        tight = bi["before"] + rep["total_krw"] // 2                       # approving it now crosses 100 %
        call("PUT", "/api/budgets", fin, {"cost_center": "CC-3107", "year": year, "amount_krw": tight})
        bi = call("GET", f"/api/reports/{rep['id']}", mgr)[1]["budget_impact"]
        check(bi["level"] == "over" and bi["pct_before"] < 100 < bi["pct_after"], "with a tight budget: over")

        print("notifications")
        before = db.val("SELECT COUNT(*) FROM notifications WHERE kind='budget_crossed'") or 0
        aid = db.q1("SELECT a.id FROM approvals a JOIN users u ON u.id=a.approver_id WHERE a.report_id=? AND a.decision IS NULL", rep["id"])["id"]
        steps = 0
        while aid and steps < 5:
            appr = db.q1("SELECT u.email FROM approvals a JOIN users u ON u.id=a.approver_id WHERE a.id=?", aid)["email"]
            tok = mgr if appr == "jiwoo@infraflow.demo" else login(appr) if appr.endswith("@infraflow.demo") and appr != "eunbi@infraflow.demo" else fin
            code, r = call("POST", f"/api/approvals/{aid}/decide", tok, {"decision": "approve", "comment": ""})
            assert code == 200, (code, r)
            nxt_a = db.q1("SELECT id FROM approvals WHERE report_id=? AND decision IS NULL", rep["id"])
            aid, steps = nxt_a["id"] if nxt_a else None, steps + 1
        st = db.q1("SELECT status FROM reports WHERE id=?", rep["id"])["status"]
        n = (db.val("SELECT COUNT(*) FROM notifications WHERE kind='budget_crossed'") or 0) - before
        check(st == "approved" and n >= 1, f"approved after {steps} step(s); Finance was told the budget is crossed ({n})")
        fin_id = db.q1("SELECT id FROM users WHERE email='eunbi@infraflow.demo'")["id"]
        note = db.q1("SELECT * FROM notifications WHERE kind='budget_crossed' AND user_id=? ORDER BY id DESC LIMIT 1", fin_id)
        check(note is not None and note["link"] == "/budgets", "the notification opens the Budgets page")
        mk2 = {r["code"]: r for r in call("GET", "/api/budgets", fin)[1]["rows"]}["CC-3107"]
        check(mk2["level"] == "over" and mk2["remaining"] < 0, "the list shows Marketing over budget")
    finally:
        srv.terminate()
        srv.wait(10)


if __name__ == "__main__":
    main()
    if failures:
        print(f"✗ {len(failures)} failed")
        sys.exit(1)
    print("✓ budgets: set by Finance, used / waiting / pre-approved per cost center, managers see their own, approvers warned, Finance notified")
