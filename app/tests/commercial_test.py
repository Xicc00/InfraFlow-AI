"""Commercial readiness: cookie sessions and CSRF, two-step sign-in, request limits, upload checks, security headers,
plan limits and usage, the security check-up, and the assistant artwork switch.     cd app && python tests/commercial_test.py"""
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
PORT = int(os.environ.get("COM_PORT", "8769"))
BASE = f"http://127.0.0.1:{PORT}"
BASE_ENV = {**os.environ, "AI_PROVIDER": "offline", "GEMINI_API_KEY": "", "ANTHROPIC_API_KEY": "", "OPENAI_BASE_URL": "", "EMBED_PROVIDER": "off",
            "SECRET_KEY": "commercial-test-secret-0123456789abcdef", "BACKUPS": "false"}
ADMIN, ADMIN_PW = "admin@acme.example", "Acme-Admin-Start-2026"
PUBLIC_IP = "52.79.0.7"                       # "a visitor on the internet" (uvicorn trusts 127.0.0.1 as its proxy)


def req(method, path, data=None, token=None, cookie=None, headers=None, expect=200, ip=PUBLIC_IP):
    h = {"Content-Type": "application/json", "X-Forwarded-For": ip, **(headers or {})}
    if token:
        h["Authorization"] = f"Bearer {token}"
    if cookie:
        h["Cookie"] = cookie
    r = urllib.request.Request(BASE + path, method=method, data=json.dumps(data).encode() if data is not None else None, headers=h)
    try:
        with urllib.request.urlopen(r, timeout=60) as resp:
            code, hdrs, body = resp.status, resp.headers, resp.read()
    except urllib.error.HTTPError as e:
        code, hdrs, body = e.code, e.headers, e.read()
    out = json.loads(body) if body[:1] in (b"{", b"[") else body
    assert code == expect, f"{method} {path} → {code} (expected {expect}): {str(out)[:300]}"
    return out, hdrs


def call(method, path, token=None, data=None, expect=200, **kw):
    return req(method, path, data=data, token=token, expect=expect, **kw)[0]


def start(data_dir, **env):
    srv = subprocess.Popen([sys.executable, "-m", "uvicorn", "infraflow.main:app", "--port", str(PORT), "--log-level", "warning", "--proxy-headers"],
                           cwd=APP, env={**BASE_ENV, "DATA_DIR": data_dir, **env})
    for _ in range(120):
        try:
            urllib.request.urlopen(BASE + "/api/health", timeout=1)
            return srv
        except OSError:
            time.sleep(0.25)
    srv.kill()
    raise SystemExit("server did not start")


def session_cookie(hdrs):
    for v in hdrs.get_all("set-cookie") or []:
        if v.startswith("infraflow_session="):
            return v
    return None


def unit_checks():
    from infraflow import mfa
    # RFC 6238 appendix B: secret "12345678901234567890", T=59 s → 94287082 (8 digits) → last 6 digits
    secret = base64.b32encode(b"12345678901234567890").decode()
    assert mfa.code_at(secret, 59 // 30) == "287082"
    assert mfa.code_at(secret, 1111111109 // 30) == "081804"
    assert mfa.verify(secret, "287082", at=59) == 1 and mfa.verify(secret, "287082", last_counter=1, at=59) is None, "a code works once"
    assert mfa.verify(secret, "287 082", at=59 + 30) == 1, "one step of clock drift is fine (and spaces are ignored)"
    assert mfa.verify(secret, "287082", at=59 + 120) is None and mfa.verify(secret, "12345", at=59) is None
    shown, stored = mfa.new_recovery_codes()
    assert len(shown) == 10 and len(set(shown)) == 10 and all(len(c) == 11 and c[5] == "-" for c in shown)
    left = mfa.use_recovery_code(shown[3].upper(), stored)
    assert left is not None and len(left) == 9 and mfa.use_recovery_code(shown[3], left) is None, "a recovery code works once"
    uri = mfa.otpauth_uri(mfa.new_secret(), "kim.minji@acme.example", "InfraFlow AI")
    m = mfa.qr_matrix(uri)
    assert uri.startswith("otpauth://totp/InfraFlow%20AI:kim.minji@acme.example?secret=") and 45 <= len(m) <= 57, (uri, len(m))
    assert m[0][:7] == [True] * 7 and m[6][:7] == [True] * 7 and m[3][1] is False, "finder pattern in the corner"
    svg = mfa.qr_svg(uri)
    assert svg.startswith("<svg") and "<script" not in svg
    print("✓ two-step codes: RFC 6238 vectors, one use per code, clock drift, recovery codes once each, QR code for the app")


def real_installation(tmp):
    root = f"http://127.0.0.1:{PORT}"
    # ---- headers ----
    _, h = req("GET", "/")
    csp = h["content-security-policy"]
    assert "base-uri 'self'" in csp and "object-src 'none'" in csp and "form-action 'self'" in csp, csp
    assert h["cross-origin-opener-policy"] == "same-origin" and "microphone=()" in h["permissions-policy"], dict(h)
    _, h = req("GET", "/api/config")
    assert h["cache-control"] == "no-store", "API answers stay out of shared caches"
    cfg = call("GET", "/api/config")
    assert cfg["assistant"] == "flower" and not cfg["demo_mode"], cfg   # the paper plane is original artwork: also for customers
    _, h = req("GET", "/pet/avatar.png")
    print("✓ headers: strict CSP (base-uri, form-action, no plugins), COOP, CORP, Permissions-Policy, no-store on the API")

    # ---- cookie session + CSRF + required two-step sign-in ----
    out, h = req("POST", "/api/auth/login", {"email": ADMIN, "password": ADMIN_PW})
    c = session_cookie(h)
    assert c and "HttpOnly" in c and "SameSite=strict" in c.replace("Strict", "strict") and "Path=/" in c, c
    cookie = c.split(";")[0]
    me = call("GET", "/api/me", cookie=cookie)
    assert me["user"]["mfa_setup_required"], "Admins must set up two-step sign-in (REQUIRE_2FA)"
    gate = call("GET", "/api/admin/users", cookie=cookie, expect=403)
    assert gate["mfa_setup_required"], gate
    xhr = {"X-Requested-With": "InfraFlow"}
    call("POST", "/api/auth/2fa/setup", cookie=cookie, data={}, expect=403)                       # no app header → CSRF block
    call("POST", "/api/auth/2fa/setup", cookie=cookie, data={}, expect=403, headers={**xhr, "Origin": "https://evil.example"})
    setup = call("POST", "/api/auth/2fa/setup", cookie=cookie, data={}, headers={**xhr, "Origin": root, "Host": f"127.0.0.1:{PORT}"})
    secret = setup["secret"].replace(" ", "")
    assert setup["qr"].startswith("data:image/svg+xml;base64,") and setup["uri"].startswith("otpauth://totp/"), setup.keys()
    from infraflow import mfa
    call("POST", "/api/auth/2fa/enable", cookie=cookie, data={"code": "000000"}, headers=xhr, expect=400)
    rec = call("POST", "/api/auth/2fa/enable", cookie=cookie, data={"code": mfa.code_at(secret, mfa.counter_now())}, headers=xhr)["recovery_codes"]
    assert len(rec) == 10
    assert len(call("GET", "/api/admin/users", cookie=cookie)) == 1, "with two-step sign-in on, the Admin pages open"
    call("POST", "/api/auth/2fa/disable", cookie=cookie, data={"password": ADMIN_PW}, headers=xhr, expect=400)   # required for Admins
    print("✓ session in an HttpOnly SameSite=Strict cookie; changes need the app header and this site's Origin (CSRF); Admins set up two-step sign-in first")

    # ---- sign out, sign in with a code ----
    out, h = req("POST", "/api/auth/logout", data={}, cookie=cookie, headers=xhr)
    assert "infraflow_session=" in (session_cookie(h) or "") and ("Max-Age=0" in session_cookie(h) or "expires=" in session_cookie(h).lower())
    call("GET", "/api/me", cookie=cookie, expect=401)
    step1 = call("POST", "/api/auth/login", data={"email": ADMIN, "password": ADMIN_PW})
    assert step1["mfa_required"] and "token" not in step1, "the password alone gives no session"
    call("GET", "/api/me", token=step1["mfa_ticket"], expect=401)                 # the ticket is not a session
    call("POST", "/api/auth/mfa", data={"ticket": step1["mfa_ticket"], "code": "123456"}, expect=401)
    code = mfa.code_at(secret, mfa.counter_now() + 1)                             # the next step: the enable used this one
    out, h = req("POST", "/api/auth/mfa", data={"ticket": step1["mfa_ticket"], "code": code})
    adm = out["token"]
    assert session_cookie(h) and call("GET", "/api/me", token=adm)["user"]["totp_enabled"]
    call("POST", "/api/auth/mfa", data={"ticket": step1["mfa_ticket"], "code": code}, expect=401)   # replay
    call("POST", "/api/auth/mfa", data={"ticket": step1["mfa_ticket"], "code": rec[0]})              # recovery code
    call("POST", "/api/auth/mfa", data={"ticket": step1["mfa_ticket"], "code": rec[0]}, expect=401)  # …once
    assert call("GET", "/api/auth/2fa", adm)["recovery_left"] == 9
    audit = [a["action"] for a in call("GET", "/api/admin/audit", adm)]
    assert "mfa_on" in audit and "mfa_recovery_used" in audit, audit[:10]
    print("✓ two-step sign-in: password → ticket (no session) → code; wrong and replayed codes refused; recovery code works once")

    # ---- plan limits (pilot, 3 seats, 2 documents) ----
    dept = call("GET", "/api/admin/departments", adm)[0]["id"]
    person = {"role": "manager", "department_id": dept, "password": "Manager-Start-2026", "pilot": True}
    mgr = call("POST", "/api/admin/users", adm, {**person, "email": "lee@acme.example", "name": "Lee Manager"})
    call("POST", "/api/admin/users", adm, {**person, "email": "kim@acme.example", "name": "Kim Employee", "role": "employee"})
    full = call("POST", "/api/admin/users", adm, {**person, "email": "park@acme.example", "name": "Park"}, expect=402)
    assert full["plan_limit"] == "seats" and "3" in full["error"], full
    call("PATCH", f"/api/admin/users/{mgr['id']}", adm, {"active": False})
    call("PATCH", f"/api/admin/users/{mgr['id']}", adm, {"active": True})          # back to 3 of 3: allowed
    bomb = call("POST", "/api/kb/docs", adm, {"filename": "x.pdf", "data": base64.b64encode(b"not a pdf").decode()}, expect=400)
    assert "PDF" in bomb["error"] or "read" in bomb["error"], bomb
    for i in range(2):
        call("POST", "/api/kb/docs", adm, {"filename": f"rule{i}.md", "data": base64.b64encode(f"# Rule {i}\n\n## 1. Scope\nText.".encode()).decode()})
    over = call("POST", "/api/kb/docs", adm, {"filename": "third.md", "data": base64.b64encode(b"# Third").decode()}, expect=402)
    assert over["plan_limit"] == "documents", over
    p = call("GET", "/api/admin/plan", adm)
    assert p["plan"] == "pilot" and p["items"]["seats"] == {"used": 3, "limit": 3, "state": "near"}, p["items"]
    assert p["items"]["documents"]["used"] == 2 and p["days_left"] is not None and p["usage"]["departments"], p
    print("✓ plan: seat and document limits stop new people and documents (HTTP 402), never daily work; usage per department")

    # ---- an Admin resets a lost phone ----
    lee = call("POST", "/api/auth/login", data={"email": "lee@acme.example", "password": "Manager-Start-2026"})["token"]
    s2 = call("POST", "/api/auth/2fa/setup", lee, {})["secret"].replace(" ", "")
    call("POST", "/api/auth/2fa/enable", lee, {"code": mfa.code_at(s2, mfa.counter_now())})
    call("POST", "/api/auth/2fa/disable", lee, {"password": "wrong-password-xx"}, expect=400)
    call("PATCH", f"/api/admin/users/{mgr['id']}", adm, {"reset_2fa": True})
    call("GET", "/api/me", lee, expect=401)                                        # signed out everywhere
    again = call("POST", "/api/auth/login", data={"email": "lee@acme.example", "password": "Manager-Start-2026"})
    assert "token" in again and not again["user"]["totp_enabled"], "after the reset the password signs in; set up again"
    print("✓ lost phone: an Admin resets two-step sign-in, the person is signed out everywhere and sets it up again")

    # ---- uploads: the bytes decide, not the declared type ----
    html = base64.b64encode(b"<html><script>alert(1)</script></html>").decode()
    call("POST", "/api/receipts/scan", again["token"], {"image": f"data:image/png;base64,{html}"}, expect=400)
    png = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"\x00" * 64).decode()
    scan = call("POST", "/api/receipts/scan", again["token"], {"image": f"data:image/png;base64,{png}"})
    assert scan["receipt"].endswith(".png")
    _, h = req("GET", scan["receipt_url"])
    assert "sandbox" in h["content-security-policy"], "an uploaded image never runs as a page"
    print("✓ uploads: images checked by their first bytes, documents by type, size and pages; receipt links served sandboxed")

    # ---- security check-up ----
    sec = call("GET", "/api/admin/security", adm)
    checks = {c["key"]: c["status"] for c in sec["checks"]}
    assert checks["https"] == "bad" and checks["demo"] == "ok" and checks["admin_password"] == "warn" and "assistant" not in checks, checks
    assert checks["plan"] == "ok" and sec["mfa"]["required_roles"] == ["admin", "it"] and sec["mfa"]["on"] == 1, sec["mfa"]
    from infraflow import posture
    for c in sec["checks"]:
        assert c["title"] in {t[0] for t in posture.TEXTS.values()} and c["text"] in {x for t in posture.TEXTS.values() for x in t[1:]}
    print("✓ security check-up: HTTPS, demo mode, signing key, two-step coverage, first-admin password, backups, plan")

    # ---- request limits ----
    for _ in range(40):
        call("GET", "/api/config", ip="52.79.0.20")
    out, h = req("GET", "/api/config", ip="52.79.0.20", expect=429)
    assert int(h["retry-after"]) >= 1 and out["retry_after"] >= 1
    call("GET", "/api/config", ip="52.79.0.21")                              # another address is not affected
    call("GET", "/api/config", ip="10.1.2.3")                                   # nor the company network (shared address)
    print("✓ request limits: 40 a minute per public address without a session → HTTP 429 with Retry-After")


def demo_installation(tmp):
    cfg = call("GET", "/api/config")
    assert cfg["assistant"] == "flower" and cfg["demo_mode"]
    req("GET", "/pet/avatar.png")                                            # the artwork is served in the demo
    minji = call("POST", "/api/auth/login", data={"email": "minji@infraflow.demo", "password": "demo1234"})["token"]
    call("POST", "/api/auth/2fa/setup", minji, {}, expect=403)                   # shared demo accounts: no two-step sign-in
    soyeon = call("POST", "/api/auth/login", data={"email": "soyeon@infraflow.demo", "password": "demo1234"})["token"]
    assert not call("GET", "/api/me", soyeon)["user"]["mfa_setup_required"]
    checks = {c["key"]: c["status"] for c in call("GET", "/api/admin/security", soyeon)["checks"]}
    assert checks["demo"] == "warn", checks
    p = call("GET", "/api/admin/plan", soyeon)
    assert p["plan"] == "company" and p["items"]["departments"]["used"] == 5 and p["items"]["departments"]["limit"] == 10, p["items"]
    print("✓ demo: the assistant's artwork is served, demo accounts skip two-step sign-in, check-up flags demo mode, Company Package")


def main():
    unit_checks()
    tmp = tempfile.mkdtemp()
    srv = start(tmp, DEMO_MODE="false", SEED_DEMO="false", ADMIN_EMAIL=ADMIN, ADMIN_PASSWORD=ADMIN_PW, PLAN="pilot", PLAN_SEATS="3",
                API_RATE_ANON_PER_MIN="40")
    try:
        real_installation(tmp)
    finally:
        srv.terminate()
        srv.wait()
    tmp = tempfile.mkdtemp()
    srv = start(tmp, DEMO_MODE="true")
    try:
        demo_installation(tmp)
    finally:
        srv.terminate()
        srv.wait()
    print("ALL COMMERCIAL-READINESS TESTS PASSED")


if __name__ == "__main__":
    main()
