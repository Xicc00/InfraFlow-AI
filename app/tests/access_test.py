"""Who may call what — checked for every route, not only the ones someone remembered to test.

1. Every route is listed: a route is either behind @api(...) with its roles, or one of the reviewed public routes, or one
   of the reviewed routes that check their caller themselves (signatures, signed links, tokens). A new route that is
   none of these fails this test until someone has looked at it.
2. Every role-limited route refuses every other role (403) and every caller without a session (401) — 7 roles × every
   route and method, on a real installation (separated duties, an IT administrator).
3. One person's records stay theirs: another employee — in the same department and in another one — and a manager of
   another department can neither read nor change Kim Minji's reports, expenses, questions, tickets and trips, cannot
   decide approvals that are not theirs, and do not see them in their lists; signed receipt links do not open with a
   changed signature.

    cd app && python tests/access_test.py
"""
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

APP = pathlib.Path(__file__).resolve().parents[1]
PORT = 8873
BASE = f"http://127.0.0.1:{PORT}"
ENV = {**os.environ, "GEMINI_API_KEY": "", "ANTHROPIC_API_KEY": "", "OPENAI_BASE_URL": "", "EMBED_PROVIDER": "off", "AI_PROVIDER": "offline",
       "SECRET_KEY": "access-test-secret-0123456789abcdef", "DEMO_MODE": "false", "SEED_DEMO": "true", "REQUIRE_2FA": "",
       "SCHEDULER_DELAY": "3600", "API_RATE_PER_MIN": "100000", "API_RATE_ANON_PER_MIN": "100000"}
ROLES = ("employee", "manager", "admin", "executive", "finance", "auditor", "it")

# Routes without @api: each checks its caller itself. Reviewed; a new one fails the test until it is added here.
RAW = {
    "/api/health": "public status; the details need HEALTH_TOKEN",
    "/api/auth/sso/start": "starts the single sign-on redirect (state, PKCE, nonce)",
    "/api/auth/sso/callback": "single sign-on: state, PKCE, nonce and the provider's signed ID token",
    "/api/auth/saml/start": "starts the SAML redirect (a stored request ID)",
    "/api/auth/saml/acs": "SAML: the provider's signature, audience, recipient, times and the stored request ID",
    "/api/auth/saml/metadata": "public SAML service-provider metadata (no secrets)",
    "/api/samples/{key}.jpg": "the public demo's sample receipts (fictional pictures)",
    "/api/samples/{key}.pdf": "the public demo's sample receipts (fictional documents)",
    "/api/files/{name}": "receipt files: HMAC-signed link that expires",
    "/scim/v2/{rest:path}": "SCIM: the directory's bearer token",
    "/api/bots/naverworks/callback": "NAVER WORKS request signature",
    "/api/bots/slack/commands": "Slack request signature (HMAC v0)",
    "/api/bots/slack/events": "Slack request signature (HMAC v0)",
    "/api/bots/slack/interactive": "Slack request signature (HMAC v0)",
    "/api/bots/teams/messages": "Bot Framework JWT",
    "/api/bots/kakaowork/request": "secret callback URL",
    "/api/bots/kakaowork/callback": "secret callback URL",
    "/api/tls/allowed": "Caddy asks whether a host may get a certificate",
    "/api/billing/toss/page": "the session's role is checked inside",
    "/api/billing/toss/success": "the company's own random customer key",
    "/api/billing/toss/fail": "only redirects",
    "/api/billing/stripe/webhook": "Stripe signature",
    "/.well-known/{kind}/{name}": "certificate validation files",
    "/api/{rest:path}": "unknown API paths answer 404",
    "/api/demo/start": "starts the visitor's own copy of the public demo (demo mode only)",
}
# Public routes behind @api() — no session needed. Reviewed.
PUBLIC = {
    ("GET", "/api/config"): "what the sign-in page needs",
    ("POST", "/api/auth/login"): "sign-in (throttled)",
    ("POST", "/api/auth/mfa"): "second step of sign-in (a short-lived ticket)",
    ("GET", "/api/privacy"): "the privacy notice",
    ("GET", "/api/samples"): "the list of demo sample receipts",
    ("POST", "/api/signup"): "company sign-up (several companies only)",
    ("GET", "/api/signup/check"): "is this address free (several companies only)",
    ("GET", "/api/platform/tenants"): "operator API: PLATFORM_TOKEN checked inside",
    ("POST", "/api/platform/tenants"): "operator API: PLATFORM_TOKEN checked inside",
    ("GET", "/api/platform/tenants/{slug}"): "operator API: PLATFORM_TOKEN checked inside",
    ("PATCH", "/api/platform/tenants/{slug}"): "operator API: PLATFORM_TOKEN checked inside",
}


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


def login(email, pw="demo1234"):
    code, r = call("POST", "/api/auth/login", data={"email": email, "password": pw})
    assert code == 200, (email, code, r)
    return r["token"]


def routes(env):
    """Every route of the app with its methods and roles (None: no @api), read from the app itself."""
    script = ("import json\nfrom starlette.routing import Route\nfrom infraflow import main\n"
              "print(json.dumps([[sorted(r.methods - {'HEAD'}), r.path, getattr(r.endpoint, 'roles', None)]"
              " for r in main.app.routes if isinstance(r, Route)]))")
    out = subprocess.run([sys.executable, "-c", script], cwd=APP, env=env, capture_output=True, text=True, check=True).stdout
    return json.loads(out.strip().splitlines()[-1])


def fill(path):
    return re.sub(r"\{(\w+)(:\w+)?\}", lambda m: {"id": "1", "name": "health", "slug": "acme", "key": "x"}.get(m.group(1), "x"), path)


def expand(roles):
    if "any" in roles:
        return set(ROLES)
    return {r for x in roles for r in (("it",) if x == "@it" else (x,))}    # separated duties and an active IT administrator


def inventory(table):
    n_raw = n_public = n_roles = 0
    for methods, path, roles in table:
        if roles is None:
            assert path in RAW, f"{path}: a route without @api(...) must be reviewed and listed in RAW with how it checks its caller"
            n_raw += 1
        elif not roles:
            for m in methods:
                assert (m, path) in PUBLIC, f"{m} {path}: a public route must be reviewed and listed in PUBLIC"
                n_public += 1
        else:
            unknown = [r for r in roles if r not in ROLES + ("any", "@it")]
            assert not unknown, (path, unknown)
            n_roles += len(methods)
    stale = set(RAW) - {p for _, p, r in table if r is None}
    assert not stale - {"/api/auth/saml/start", "/api/auth/saml/acs", "/api/auth/saml/metadata", "/api/demo/start"}, stale
    print(f"✓ inventory: {n_roles} role-limited route methods, {n_public} reviewed public ones, {n_raw} reviewed routes that check"
          " their caller themselves — no unreviewed route")


def matrix(table, tokens):
    checks = 0
    for methods, path, roles in table:
        if not roles:
            continue
        ok = expand(roles)
        for m in methods:
            url = fill(path)
            code, r = call(m, url)
            assert code == 401, f"{m} {url} without a session → {code} {r}"
            checks += 1
            for role in ROLES:
                if role in ok:
                    continue
                code, r = call(m, url, tokens[role])
                assert code == 403, f"{m} {url} as {role} → {code} {r} (allowed: {sorted(ok)})"
                checks += 1
    print(f"✓ permission matrix: {checks} calls — every role-limited route refuses the other roles (403) and callers without a session (401)")


def own_records(tokens, extra):
    minji = tokens["employee"]
    me = call("GET", "/api/me", minji)[1]["user"]
    reports = [r for r in call("GET", "/api/reports", minji)[1]]
    expenses = call("GET", "/api/expenses", minji)[1]
    questions = call("GET", "/api/questions", minji)[1]
    code, t = call("POST", "/api/tickets", minji, {"subject": "Can I expense a parking ticket from a client visit?"})
    assert code == 200, t
    tickets = call("GET", "/api/tickets", minji)[1]
    code, trip = call("POST", "/api/trips", minji, {"destination": "Busan", "purpose": "Client workshop", "start_date": "2027-02-02",
                                                    "end_date": "2027-02-03"})
    assert code == 200, trip
    trips = call("GET", "/api/trips", minji)[1]
    def lst(x):           # a list, or the lists inside an answer such as {"mine": [...], "to_me": [...]}
        if isinstance(x, list):
            return x
        return [r for v in x.values() if isinstance(v, list) for r in v if isinstance(r, dict) and "id" in r]
    before = {r["id"]: call("GET", f"/api/reports/{r['id']}", minji)[1] for r in lst(reports)}
    expenses = lst(expenses) + [e for r in before.values() for e in r.get("expenses", [])]     # loose ones and those in reports
    for name, rows in (("reports", reports), ("expenses", expenses), ("questions", questions), ("tickets", tickets), ("trips", trips)):
        assert lst(rows), f"the test needs some of Minji's {name}: {rows}"
    ids = {"reports": [r["id"] for r in lst(reports)], "expenses": [e["id"] for e in expenses], "questions": [q["id"] for q in lst(questions)],
           "tickets": [t["id"] for t in lst(tickets)], "trips": [t["id"] for t in lst(trips)]}

    others = {"yuna (same department)": extra["yuna"], "sora (Sales)": extra["sora"], "hyunwoo (manager, IT)": extra["hyunwoo"]}
    attempts = 0
    for who, tok in others.items():
        for i in ids["reports"]:
            for m, p, d in (("GET", f"/api/reports/{i}", None), ("PATCH", f"/api/reports/{i}", {"title": "changed"}),
                            ("DELETE", f"/api/reports/{i}", None), ("POST", f"/api/reports/{i}/submit", {}),
                            ("POST", f"/api/reports/{i}/feedback", {"value": -1}), ("POST", f"/api/reports/{i}/advance", {"amount": 100000})):
                code, r = call(m, p, tok, d)
                assert code in (403, 404), f"{who}: {m} {p} → {code} {r}"
                attempts += 1
        for i in ids["expenses"]:
            for m, p, d in (("PATCH", f"/api/expenses/{i}", {"amount": 1}), ("DELETE", f"/api/expenses/{i}", None),
                            ("POST", f"/api/expenses/{i}/csat", {"csat": "unsat"})):
                code, r = call(m, p, tok, d)
                assert code in (403, 404), f"{who}: {m} {p} → {code} {r}"
                attempts += 1
        for i in ids["questions"]:
            for m, p, d in (("POST", f"/api/questions/{i}/csat", {"csat": "unsat"}), ("POST", f"/api/questions/{i}/escalate", {})):
                code, r = call(m, p, tok, d)
                assert code in (403, 404), f"{who}: {m} {p} → {code} {r}"
                attempts += 1
        for i in ids["tickets"]:
            for m, p in (("GET", f"/api/tickets/{i}"), ("POST", f"/api/tickets/{i}/close")):
                code, r = call(m, p, tok, {})
                assert code in (403, 404), f"{who}: {m} {p} → {code} {r}"
                attempts += 1
        for i in ids["trips"]:
            for m, p, d in (("PATCH", f"/api/trips/{i}", {"purpose": "changed"}), ("POST", f"/api/trips/{i}/report", {}),
                            ("POST", f"/api/trips/{i}/decide", {"decision": "approve"})):
                code, r = call(m, p, tok, d)
                assert code in (403, 404), f"{who}: {m} {p} → {code} {r}"
                attempts += 1
        # lists show only their own (or, for a manager, their own team's)
        for p, key in (("/api/reports", "reports"), ("/api/expenses", "expenses"), ("/api/questions", "questions"), ("/api/tickets", "tickets"),
                       ("/api/trips", "trips")):
            got = {x["id"] for x in lst(call("GET", p, tok)[1])}
            assert not got & set(ids[key]), f"{who} sees Minji's {key} in {p}: {sorted(got & set(ids[key]))}"
            attempts += 1
    # approvals: only the approver decides
    pending = [a for a in lst(call("GET", "/api/approvals", tokens["manager"])[1]) if a.get("id")]
    assert pending, "the test needs a pending approval of Choi Jiwoo's team"
    for who, tok in (("sora", extra["sora"]), ("hyunwoo", extra["hyunwoo"]), ("minji", minji)):
        for a in pending[:3]:
            code, r = call("POST", f"/api/approvals/{a['id']}/decide", tok, {"decision": "approve"})
            assert code in (403, 404), f"{who} decided approval {a['id']}: {code} {r}"
            attempts += 1
    # nothing changed, and the test is not vacuous: Minji's manager does see her reports
    for i, r in before.items():
        assert call("GET", f"/api/reports/{i}", minji)[1] == r, f"report {i} changed"
    assert any(call("GET", f"/api/reports/{i}", tokens["manager"])[0] == 200 for i in ids["reports"]), "Minji's manager should see her reports"
    print(f"✓ one person's records stay theirs: {attempts} attempts by a colleague of the same department, one of another department"
          " and a manager of another department to read, change, delete, submit, escalate or decide them — all refused, nothing changed,"
          " and none of them appears in their lists")

    # signed receipt links
    links = [e.get("receipt_url") for e in expenses if e.get("receipt_url")]
    assert links, "the test needs one of Minji's receipts"
    url = links[0]
    assert urllib.request.urlopen(BASE + url, timeout=20).status == 200
    bad = re.sub(r"([?&]s=)([0-9a-f]{4})", lambda m: m.group(1) + ("0000" if m.group(2) != "0000" else "1111"), url)
    assert bad != url, url
    try:
        urllib.request.urlopen(BASE + bad, timeout=20)
        raise AssertionError("a receipt link with a changed signature opened")
    except urllib.error.HTTPError as e:
        assert e.code in (403, 404), e.code
    print("✓ receipt links: a changed signature does not open the file")


def main():
    tmp = tempfile.mkdtemp()
    env = {**ENV, "DATA_DIR": tmp}
    table = routes({**env, "DATA_DIR": tempfile.mkdtemp()})
    inventory(table)
    srv = subprocess.Popen([sys.executable, "-m", "uvicorn", "infraflow.main:app", "--port", str(PORT), "--log-level", "warning"], cwd=APP, env=env)
    for _ in range(240):
        try:
            urllib.request.urlopen(BASE + "/api/health", timeout=1)
            break
        except OSError:
            time.sleep(0.25)
    try:
        tokens = {"employee": login("minji@infraflow.demo"), "manager": login("jiwoo@infraflow.demo"), "admin": login("soyeon@infraflow.demo"),
                  "executive": login("hana@infraflow.demo"), "it": login("jaewon@infraflow.demo")}
        dept = call("GET", "/api/admin/departments", tokens["admin"])[1]
        dept_id = (dept if isinstance(dept, list) else dept["items"])[0]["id"]
        for role, email in (("finance", "eunbi@infraflow.demo"), ("auditor", "taeho@infraflow.demo")):
            code, r = call("POST", "/api/admin/users", tokens["admin"], {"name": role.title() + " Person", "email": email, "role": role,
                                                                         "department_id": dept_id, "title": role.title(), "password": "Access-pass-2026"})
            assert code == 200, r
            tokens[role] = login(email, "Access-pass-2026")
        for role, tok in tokens.items():
            assert call("GET", "/api/me", tok)[1]["user"]["role"] == role, role
        matrix(table, tokens)
        extra = {k: login(f"{k}@infraflow.demo") for k in ("yuna", "sora", "hyunwoo")}
        own_records(tokens, extra)
        print("ALL ACCESS TESTS PASSED")
    finally:
        srv.terminate()


if __name__ == "__main__":
    main()
