"""Who does what (v1.7): the IT administrator runs the technical settings, the Admin desk people and policy, Finance its
own rules and the plan — and nobody is locked out when the IT role first appears or its holder leaves.

    cd app && python tests/roles_test.py
"""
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
PORT = 8871
BASE = f"http://127.0.0.1:{PORT}"
ENV = {**os.environ, "GEMINI_API_KEY": "", "ANTHROPIC_API_KEY": "", "OPENAI_BASE_URL": "", "EMBED_PROVIDER": "off", "AI_PROVIDER": "offline",
       "SECRET_KEY": "roles-test-secret-0123456789abcdef", "DEMO_MODE": "false", "SEED_DEMO": "true", "REQUIRE_2FA": "", "SCHEDULER_DELAY": "3600"}


def call(method, path, token=None, data=None):
    req = urllib.request.Request(BASE + path, method=method, data=json.dumps(data).encode() if data is not None else None,
                                 headers={"Content-Type": "application/json", **({"Authorization": f"Bearer {token}"} if token else {})})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            body = r.read()
            return r.status, (json.loads(body) if body[:1] in (b"{", b"[") else body)
    except urllib.error.HTTPError as e:
        body = e.read()
        return e.code, (json.loads(body) if body[:1] in (b"{", b"[") else body)


def login(email, pw="demo1234"):
    code, r = call("POST", "/api/auth/login", data={"email": email, "password": pw})
    assert code == 200, (email, code, r)
    return r["token"]


def main():
    env2 = {k: v for k, v in ENV.items() if k != "REQUIRE_2FA"}
    out = subprocess.run([sys.executable, "-c", "from infraflow import config; print(sorted(config.REQUIRE_2FA))"], cwd=APP, capture_output=True,
                         text=True, env={**env2, "DATA_DIR": tempfile.mkdtemp()}).stdout.strip()
    assert out == "['admin', 'it']", out
    print("✓ two-step sign-in is compulsory for the Admin desk and the IT administrator in a real installation")

    tmp = tempfile.mkdtemp()
    srv = subprocess.Popen([sys.executable, "-m", "uvicorn", "infraflow.main:app", "--port", str(PORT), "--log-level", "warning"], cwd=APP,
                           env={**ENV, "DATA_DIR": tmp})
    for _ in range(240):
        try:
            urllib.request.urlopen(BASE + "/api/health", timeout=1)
            break
        except OSError:
            time.sleep(0.25)
    try:
        soyeon, jaewon = login("soyeon@infraflow.demo"), login("jaewon@infraflow.demo")
        assert call("GET", "/api/config", jaewon)[1]["duties"]["it"] == ["it"]

        # ---- the IT administrator: technical settings yes, people no
        for method, path, data in (("PUT", "/api/admin/ai", {"provider": "offline"}), ("GET", "/api/admin/sso", None), ("GET", "/api/admin/chat", None),
                                   ("POST", "/api/admin/jobs/health", {}), ("POST", "/api/admin/backups", {})):
            assert call(method, path, jaewon, data)[0] == 200, (path, call(method, path, jaewon, data))
            assert call(method, path, soyeon, data)[0] == 403, f"the Admin desk no longer changes {path} once there is an IT administrator"
        minji = next(u for u in call("GET", "/api/admin/users", jaewon)[1] if u["email"] == "minji@infraflow.demo")
        assert call("PATCH", f"/api/admin/users/{minji['id']}", jaewon, {"role": "manager"})[0] == 403, "people stay with the Admin desk"
        assert call("PATCH", f"/api/admin/users/{minji['id']}", soyeon, {"title": "Marketing Specialist"})[0] == 200
        assert call("GET", "/api/admin/audit", jaewon)[0] == 200 and call("GET", "/api/admin/security", jaewon)[0] == 200
        print("✓ IT administrator: AI engine, single sign-on, chat apps, scheduled jobs and backups — and the Admin desk not any more;"
              " people, roles and policy stay with the Admin desk; the audit trail and the check-up readable by both")

        # ---- Finance opens Settings for its own work
        code, r = call("POST", "/api/admin/users", soyeon, {"name": "Go Eunbi", "email": "eunbi@infraflow.demo", "role": "finance",
                                                            "department_id": minji["department_id"] if "department_id" in minji else 5,
                                                            "title": "Accountant", "password": "Finance-pass-2026"})
        assert code == 200, r
        eunbi = login("eunbi@infraflow.demo", "Finance-pass-2026")
        assert call("GET", "/api/config", eunbi)[1]["duties"]["settings"].count("finance") == 1
        for path in ("/api/admin/users", "/api/admin/departments", "/api/admin/limits", "/api/admin/plan", "/api/admin/fx", "/api/admin/cost-centers",
                     "/api/finance/cards", "/api/finance/accounting"):
            assert call("GET", path, eunbi)[0] == 200, path
        cc = call("GET", "/api/admin/cost-centers", eunbi)[1]
        cc0 = (cc["items"] if isinstance(cc, dict) else cc)[0]
        assert call("PATCH", f"/api/admin/cost-centers/{cc0['id']}", eunbi, {"name": cc0["name"] + " (budget 2027)"})[0] == 200
        for path in ("/api/admin/ai", "/api/admin/audit", "/api/admin/sso", "/api/admin/chat"):
            assert call("GET", path, eunbi)[0] == 403, path
        assert call("PATCH", f"/api/admin/users/{minji['id']}", eunbi, {"title": "x"})[0] == 403
        print("✓ Finance: opens Settings for limits, exchange rates, cost centers, corporate cards and the account mapping, and the plan;"
              " not the AI engine, the audit trail, sign-in or chat apps, and not people")

        # ---- the IT administrator leaves: the Admin desk takes the technical settings back at once
        jw = next(u for u in call("GET", "/api/admin/users", soyeon)[1] if u["email"] == "jaewon@infraflow.demo")
        assert call("PATCH", f"/api/admin/users/{jw['id']}", soyeon, {"active": False})[0] == 200
        assert call("PUT", "/api/admin/ai", soyeon, {"provider": "offline"})[0] == 200
        assert call("GET", "/api/config", soyeon)[1]["duties"]["it"] == ["it", "admin"]
        print("✓ no lock-out: without an active IT administrator the Admin desk runs the technical settings again")
    finally:
        srv.terminate()
        srv.wait(10)
    print("ALL ROLE TESTS PASSED")


if __name__ == "__main__":
    main()
