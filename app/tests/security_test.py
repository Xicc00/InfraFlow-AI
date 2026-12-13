"""Accounts, sessions, throttling, file links, backups and schema migrations.     cd app && python tests/security_test.py"""
import json
import os
import pathlib
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

from dbtool import MYSQL, sql

APP = pathlib.Path(__file__).resolve().parents[1]
PORT = int(os.environ.get("SEC_PORT", "8767"))
BASE = f"http://127.0.0.1:{PORT}"
BASE_ENV = {**os.environ, "AI_PROVIDER": "offline", "GEMINI_API_KEY": "", "ANTHROPIC_API_KEY": "", "OPENAI_BASE_URL": "", "EMBED_PROVIDER": "off",
            "SECRET_KEY": "security-test-secret-0123456789abcdef", "BACKUPS": "false"}


def call(method, path, token=None, data=None, expect=200, ip=None, raw=False):
    h = {"Content-Type": "application/json"}
    if token:
        h["Authorization"] = f"Bearer {token}"
    if ip:
        h["X-Forwarded-For"] = ip          # the test client is 127.0.0.1, which uvicorn trusts as a proxy
    req = urllib.request.Request(BASE + path, method=method, data=json.dumps(data).encode() if data is not None else None, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            code, body = r.status, r.read()
    except urllib.error.HTTPError as e:
        code, body = e.code, e.read()
    assert code == expect, f"{method} {path} → {code} (expected {expect}): {body[:300]}"
    if raw:
        return body
    return json.loads(body) if body[:1] in (b"{", b"[") else body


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


def login(email, pw="demo1234", expect=200, ip=None):
    return call("POST", "/api/auth/login", data={"email": email, "password": pw}, expect=expect, ip=ip)


def demo_server_checks(tmp):
    soyeon = login("soyeon@infraflow.demo")["token"]
    minji = login("minji@infraflow.demo")
    assert "tv" not in minji["user"], "token version must not leak to the browser"
    tok = minji["token"]

    # server-side sign-out: the same token stops working immediately
    call("GET", "/api/me", tok)
    call("POST", "/api/auth/logout", tok, {})
    call("GET", "/api/me", tok, expect=401)
    print("✓ sign-out revokes the token on the server")

    # shared demo accounts: "sign out everywhere" would sign out every visitor, so it is refused
    a, b = login("minji@infraflow.demo")["token"], login("minji@infraflow.demo")["token"]
    call("POST", "/api/auth/logout", a, {"everywhere": True}, expect=403)
    call("GET", "/api/me", b)

    # throttling: one guesser from one address is stopped; the same account still works from elsewhere
    for _ in range(8):
        login("jiwoo@infraflow.demo", "wrong-guess", expect=401, ip="1.2.3.4")
    r = login("jiwoo@infraflow.demo", expect=429, ip="1.2.3.4")          # even the right password waits
    assert r["retry_after"] > 0 and "min" in r["error"], r
    login("jiwoo@infraflow.demo", ip="5.6.7.8")                       # a colleague elsewhere is not locked out
    login("hana@infraflow.demo", ip="1.2.3.4")                         # other accounts from that address still work
    # an address guessing many accounts is stopped too (30 failures)
    for i in range(22):
        login(f"nobody{i}@infraflow.demo", "x", expect=401, ip="1.2.3.4")
    login("hana@infraflow.demo", expect=429, ip="1.2.3.4")
    audit = call("GET", "/api/admin/audit", soyeon)
    assert any(a["action"] == "lockout" for a in audit), "lockout is audited"
    print("✓ sign-in throttling: per account+address (8), per public address (30), colleague not locked out")

    # deactivation: active sessions end, sign-in refused; protected demo accounts and the last admin stay
    users = {u["email"]: u for u in call("GET", "/api/admin/users", soyeon)}
    seeded = users["taemin@infraflow.demo"]
    call("PATCH", f"/api/admin/users/{seeded['id']}", soyeon, {"active": False}, expect=403)    # people of the demo company stay
    call("PATCH", f"/api/admin/users/{seeded['id']}", soyeon, {"role": "admin"}, expect=403)
    dept = call("GET", "/api/admin/departments", soyeon)[0]["id"]
    call("POST", "/api/admin/users", soyeon, {"email": "visitor@example.com", "name": "Visitor Test", "role": "employee", "department_id": dept,
                                             "password": "Visitor-Pass-2026", "pilot": False})
    taemin = next(u for u in call("GET", "/api/admin/users", soyeon) if u["email"] == "visitor@example.com")
    ttok = login("visitor@example.com", "Visitor-Pass-2026")["token"]
    call("PATCH", f"/api/admin/users/{taemin['id']}", soyeon, {"active": False})
    call("GET", "/api/me", ttok, expect=401)
    assert "deactivated" in login("visitor@example.com", "Visitor-Pass-2026", expect=403)["error"]
    call("PATCH", f"/api/admin/users/{taemin['id']}", soyeon, {"active": True})
    login("visitor@example.com", "Visitor-Pass-2026")                  # signs in again; the old session stays ended
    call("PATCH", f"/api/admin/users/{users['minji@infraflow.demo']['id']}", soyeon, {"active": False}, expect=403)
    call("PATCH", f"/api/admin/users/{users['soyeon@infraflow.demo']['id']}", soyeon, {"active": False}, expect=400)
    call("PATCH", f"/api/admin/users/{taemin['id']}", ttok, {"active": False}, expect=401)
    emp = login("minji@infraflow.demo")["token"]
    call("PATCH", f"/api/admin/users/{taemin['id']}", emp, {"active": False}, expect=403)
    print("✓ deactivate / reactivate (a visitor's own person); own account, last admin and the demo company's people protected; employees cannot")

    # demo accounts keep the shared password
    call("POST", "/api/auth/password", emp, {"current": "demo1234", "new": "Another-Strong-Pass-9"}, expect=403)
    call("POST", f"/api/admin/users/{seeded['id']}/password", soyeon, {}, expect=403)

    # receipt links expire and cannot be forged
    scan = call("POST", "/api/receipts/scan", emp, {"sample": "taxi_seoul"})
    url = scan["receipt_url"]
    assert "e=" in url and "s=" in url, url
    assert len(call("GET", url, raw=True)) > 1000
    name = url.split("/api/files/")[1].split("?")[0]
    e = int(url.split("e=")[1].split("&")[0])
    s = url.split("s=")[1]
    call("GET", f"/api/files/{name}?e={e + 3600}&s={s}", expect=404)        # later expiry with the old signature
    call("GET", f"/api/files/{name}?s={s}", expect=404)                     # old-style link without expiry
    print("✓ receipt image links: signed, expiring, tamper-proof")

    # body size limit holds without Content-Length too (chunked)
    big = b'{"question":"' + b"x" * (13 * 1024 * 1024) + b'"}'
    req = urllib.request.Request(BASE + "/api/ask", method="POST", data=iter([big]),
                                 headers={"Content-Type": "application/json", "Authorization": f"Bearer {emp}", "Transfer-Encoding": "chunked"})
    try:
        urllib.request.urlopen(req, timeout=60)
        raise AssertionError("oversized body accepted")
    except urllib.error.HTTPError as err:
        assert err.code == 413, err.code
    print("✓ 12 MB request limit (also for chunked uploads)")

    # public demo: nothing a visitor does as "Admin" can take data away or change things for every other visitor
    st = call("POST", "/api/admin/backups", soyeon, {})
    assert st["count"] >= 1 and st["last"]["kind"] == "manual" and st["schema_version"] >= 2, st
    assert call("GET", f"/api/admin/backups/{st['last']['name']}", soyeon, expect=403)["demo_locked"] is True
    assert call("PUT", "/api/admin/ai", soyeon, {"provider": "offline"}, expect=403)["demo_locked"] is True
    policy = next(d for d in call("GET", "/api/kb/docs", soyeon) if d["kind"] == "policy")
    call("DELETE", f"/api/kb/docs/{policy['id']}", soyeon, expect=403)
    assert call("PATCH", f"/api/kb/docs/{policy['id']}", soyeon, {"status": "inactive"}, expect=403)["demo_locked"] is True
    assert call("PUT", "/api/admin/limits", soyeon, {"values": {"hotel_seoul": 1}}, expect=403)["demo_locked"] is True
    assert call("POST", "/api/admin/fx", soyeon, {"currency": "USD", "rate": 1, "valid_from": "2026-01-01"}, expect=403)["demo_locked"] is True
    dep = call("GET", "/api/admin/departments", soyeon)[0]
    assert call("PATCH", f"/api/admin/departments/{dep['id']}", soyeon, {"manager_id": None}, expect=403)["demo_locked"] is True
    call("POST", "/api/admin/backups", soyeon, {}, expect=429)                       # the next manual copy waits 10 minutes
    audit = call("GET", "/api/admin/audit", soyeon)
    logins = [a["detail"] for a in audit if a["action"] == "login"]
    assert logins and all(d.endswith(".*.*") or d.endswith(":*") for d in logins), logins
    mine = call("GET", "/api/me/data", soyeon, raw=True).decode()
    assert "127.0.0.1" not in mine and "127.0.*.*" in mine

    sec = call("GET", "/api/admin/security", soyeon)
    assert sec["hash"]["iterations"] == 600_000 and sec["throttle"]["failed_24h"] >= 8, sec
    https = call("GET", "/api/admin/https", soyeon)
    assert https["level"] == "unknown" and https["found"] is False, https
    print("✓ security overview and HTTPS status endpoints")

    call("POST", "/api/admin/reset", soyeon, {})
    call("POST", "/api/admin/reset", login("soyeon@infraflow.demo", "demo1234")["token"], {}, expect=429)
    print("✓ public demo: backup download, AI switch, core policy off/delete, limits, rates and approval routes refused; one backup per 10 min; "
          "addresses shortened in the log and my-data; reset at most every 5 min")


def pilot_server_checks(tmp):
    """A real (non-demo) installation: first admin from .env, people with their own passwords."""
    adm = login("admin@example.com", "First-Admin-Pass-2026")["token"]
    depts = call("GET", "/api/admin/departments", adm)
    new = {"email": "lee@example.com", "name": "Lee Ara", "role": "employee", "department_id": depts[0]["id"]}
    call("POST", "/api/admin/users", adm, {**new, "password": "short"}, expect=400)
    call("POST", "/api/admin/users", adm, {**new, "password": "aaaaaaaaaaaa"}, expect=400)
    u = call("POST", "/api/admin/users", adm, {**new, "password": "Ara-Welcome-2026"})
    t1 = login("lee@example.com", "Ara-Welcome-2026")["token"]
    t2 = login("lee@example.com", "Ara-Welcome-2026")["token"]
    call("POST", "/api/auth/password", t1, {"current": "wrong", "new": "Ara-Better-Pass-77"}, expect=400)
    r = call("POST", "/api/auth/password", t1, {"current": "Ara-Welcome-2026", "new": "Ara-Better-Pass-77"})
    call("GET", "/api/me", r["token"])
    call("GET", "/api/me", t2, expect=401)                      # other devices are signed out
    login("lee@example.com", "Ara-Welcome-2026", expect=401)
    login("lee@example.com", "Ara-Better-Pass-77")
    print("✓ password policy, change password (other sessions end)")
    x, y = login("lee@example.com", "Ara-Better-Pass-77")["token"], login("lee@example.com", "Ara-Better-Pass-77")["token"]
    call("POST", "/api/auth/logout", x, {"everywhere": True})
    call("GET", "/api/me", y, expect=401)
    call("GET", "/api/me", x, expect=401)
    print("✓ sign out everywhere")

    st = call("POST", "/api/admin/backups", adm, {})
    data = call("GET", f"/api/admin/backups/{st['last']['name']}", adm, raw=True)
    assert data[:16] == b"SQLite format 3\x00"
    call("GET", "/api/admin/backups/..%2Finfraflow.db", adm, expect=404)
    call("GET", f"/api/admin/backups/{st['last']['name']}", login("lee@example.com", "Ara-Better-Pass-77")["token"], expect=403)
    (pathlib.Path(tmp) / "bk.db").write_bytes(data)
    with sqlite3.connect(pathlib.Path(tmp) / "bk.db") as c:
        assert c.execute("SELECT COUNT(*) FROM users").fetchone()[0] >= 2
        assert c.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert any(a["detail"] == "127.0.0.1" for a in call("GET", "/api/admin/audit", adm) if a["action"] == "login")
    print("✓ real installation: Admin downloads a backup (path traversal refused, employees refused); full addresses in the log")

    n_users = len(call("GET", "/api/admin/users", adm))
    call("POST", "/api/admin/users", adm, {**new, "email": "temp@example.com", "name": "Temp", "password": "Temp-Account-2026"})
    assert len(call("GET", "/api/admin/users", adm)) == n_users + 1
    out = subprocess.run([sys.executable, "-m", "infraflow.backup", "restore", st["last"]["name"]], cwd=APP, capture_output=True, text=True,
                         env={**BASE_ENV, "DATA_DIR": tmp, "ADMIN_EMAIL": "admin@example.com", "ADMIN_PASSWORD": "First-Admin-Pass-2026",
                              "DEMO_MODE": "false", "SEED_DEMO": "false"})
    assert out.returncode == 0 and "Restored" in out.stdout, out.stdout + out.stderr[-2000:]
    assert len(call("GET", "/api/admin/users", adm)) == n_users, "the account added after the backup is gone"
    kinds = [b["kind"] for b in call("GET", "/api/admin/backups", adm)["items"]]
    assert "before-restore" in kinds and any(a["action"] == "restore" for a in call("GET", "/api/admin/audit", adm)), kinds
    print("✓ restore a backup from the command line (the data before it is kept as a backup), the running app sees it")

    tmp_pw = call("POST", f"/api/admin/users/{u['id']}/password", adm, {})["temporary_password"]
    call("GET", "/api/me", r["token"], expect=401)
    login("lee@example.com", tmp_pw)
    call("PATCH", f"/api/admin/users/{u['id']}", adm, {"role": "manager"})
    assert call("GET", "/api/me", login("lee@example.com", tmp_pw)["token"])["user"]["role"] == "manager"
    print("✓ admin password reset (shown once, sessions end), role change applies immediately")

    # older, faster password hashes are upgraded at the next sign-in
    sys.path.insert(0, str(APP))
    from infraflow import auth
    sql(tmp, "UPDATE users SET pw_hash=? WHERE email='lee@example.com'", auth.hash_pw(tmp_pw, 120_000), env=BASE_ENV)
    login("lee@example.com", tmp_pw)
    assert sql(tmp, "SELECT pw_hash FROM users WHERE email='lee@example.com'", env=BASE_ENV)[0]["pw_hash"].startswith("pbkdf2$600000$")
    print("✓ 120k-iteration hash upgraded to 600k at sign-in")


def migration_checks():
    """A database created by v1.0 (schema version 0, no new columns) is upgraded in place, after a backup — or, with MySQL,
    upgraded on a copy and moved into MySQL, the file kept unchanged."""
    tmp = tempfile.mkdtemp()
    code = f"""
import pathlib, sqlite3, sys
sys.path.insert(0, {str(APP)!r})
from infraflow import db, backup
with sqlite3.connect(db.DB_PATH) as c:
    c.executescript(db.SCHEMA)
    c.execute("INSERT INTO users(email,name,role,pw_hash) VALUES('old@example.com','Old','admin','pbkdf2$120000$00$00')")
before = pathlib.Path(db.DB_PATH).read_bytes()
with sqlite3.connect(db.DB_PATH) as c:
    assert c.execute("PRAGMA user_version").fetchone()[0] == 0
db.init(); db.init()        # twice: the second run must do nothing
assert db.version() == db.SCHEMA_VERSION, db.version()
assert {{"active", "tv", "pw_changed_at"}} <= db.table_columns("users")
assert db.q1("SELECT active, tv FROM users")["active"] == 1
assert db.val("SELECT COUNT(*) FROM users") == 1
if db.MYSQL:
    kept = list(pathlib.Path(db.DB_PATH).parent.glob("infraflow.db.moved-to-mysql-*"))
    assert not pathlib.Path(db.DB_PATH).exists() and len([k for k in kept if k.name.endswith(tuple("0123456789"))]) == 1, kept
    assert [k for k in kept if k.name[-1].isdigit()][0].read_bytes() == before, "the moved file must stay unchanged"
    assert backup.listing() == []
    assert db.val("SELECT COUNT(*) FROM audit WHERE action='migrate'") == db.SCHEMA_VERSION + 1
    assert db.val("SELECT detail FROM audit WHERE detail LIKE 'moved to MySQL%'")
else:
    assert [b["kind"] for b in backup.listing()] == ["before-v{{}}".format(db.SCHEMA_VERSION)]
    assert db.val("SELECT COUNT(*) FROM audit WHERE action='migrate'") == db.SCHEMA_VERSION
print("ok")
"""
    out = subprocess.run([sys.executable, "-c", code], env={**BASE_ENV, "DATA_DIR": tmp}, capture_output=True, text=True, cwd=APP)
    assert out.returncode == 0 and "ok" in out.stdout, out.stderr[-2000:]
    print("✓ schema migration: v0 SQLite database " + ("upgraded on a copy and moved into MySQL (file kept unchanged), idempotent, audited"
          if MYSQL else "upgraded in place, backed up first, idempotent, audited"))


def tls_checks():
    """Certificate status: read from a mounted file and from a live HTTPS endpoint (here a self-signed test certificate)."""
    tmp = pathlib.Path(tempfile.mkdtemp())
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "30", "-subj", "/CN=test",
                    "-addext", "subjectAltName=IP:127.0.0.1", "-keyout", str(tmp / "k.pem"), "-out", str(tmp / "c.pem")],
                   check=True, capture_output=True)
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "90", "-subj", "/CN=infraflow-ai.top",
                    "-addext", "subjectAltName=DNS:infraflow-ai.top,DNS:www.infraflow-ai.top", "-keyout", str(tmp / "dk.pem"), "-out", str(tmp / "dc.pem")],
                   check=True, capture_output=True)
    code = f"""
import socket, ssl, sys, threading
sys.path.insert(0, {str(APP)!r})
from infraflow import config, tlsinfo
config.CERT_FILE = __import__("pathlib").Path({str(tmp / "c.pem")!r}); config.PUBLIC_HOST = "127.0.0.1"
f = tlsinfo.status(force=True)
assert f["found"] and f["source"].startswith("file") and 29 <= f["days_left"] <= 30 and "127.0.0.1" in f["names"], f
assert f["covers_public_host"] and f["auto_renew"] is False and f["level"] == "ok", f
ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); ctx.load_cert_chain({str(tmp / "c.pem")!r}, {str(tmp / "k.pem")!r})
srv = socket.socket(); srv.bind(("127.0.0.1", 0)); srv.listen(); port = srv.getsockname()[1]
def serve():
    for _ in range(2):
        c, _ = srv.accept()
        try:
            ctx.wrap_socket(c, server_side=True).close()
        except OSError:
            pass
threading.Thread(target=serve, daemon=True).start()
config.CERT_FILE = __import__("pathlib").Path("/nonexistent"); config.TLS_CHECK = "127.0.0.1:" + str(port)
e = tlsinfo.status(force=True)
assert e["found"] and e["trusted"] is False and e["level"] == "bad" and "self" in e["trust_error"].lower(), e
# domain mode: the old IP certificate file is ignored and Caddy is asked for the domain's certificate by SNI
dctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); dctx.load_cert_chain({str(tmp / "dc.pem")!r}, {str(tmp / "dk.pem")!r})
seen = []
dctx.sni_callback = lambda sock, name, c: seen.append(name)
dsrv = socket.socket(); dsrv.bind(("127.0.0.1", 0)); dsrv.listen(); dport = dsrv.getsockname()[1]
def dserve():
    for _ in range(2):
        c, _ = dsrv.accept()
        try:
            dctx.wrap_socket(c, server_side=True).close()
        except OSError:
            pass
threading.Thread(target=dserve, daemon=True).start()
config.CERT_FILE = __import__("pathlib").Path({str(tmp / "c.pem")!r}); config.TLS_CHECK = "127.0.0.1:" + str(dport)
config.HTTPS_MODE, config.PUBLIC_HOST = "domain", "infraflow-ai.top"
d = tlsinfo.status(force=True)
assert d["found"] and d["source"].startswith("127.0.0.1") and "infraflow-ai.top" in d["names"] and d["covers_public_host"], d
assert seen and seen[0] == "infraflow-ai.top", seen
print("ok")
"""
    out = subprocess.run([sys.executable, "-c", code], env={**BASE_ENV, "DATA_DIR": str(tmp)}, capture_output=True, text=True, cwd=APP)
    assert out.returncode == 0 and "ok" in out.stdout, out.stderr[-2000:]
    code = f"""
import sys
sys.path.insert(0, {str(APP)!r})
from infraflow import config
assert config.DOMAIN == "infraflow-ai.top" and config.PUBLIC_HOST == "infraflow-ai.top", (config.DOMAIN, config.PUBLIC_HOST)
assert config.APP_URL == "https://infraflow-ai.top", config.APP_URL
print("ok")
"""
    env = {**BASE_ENV, "DATA_DIR": str(tmp), "HTTPS_MODE": "domain", "DOMAIN": "https://InfraFlow-AI.top/", "PUBLIC_IP": "43.108.56.203", "APP_URL": ""}
    out = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, cwd=APP)
    assert out.returncode == 0 and "ok" in out.stdout, out.stderr[-2000:]
    out = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, '.'); from infraflow import config; print(config.APP_URL, config.PUBLIC_HOST)"],
                         env={**env, "HTTPS_MODE": "ip-cert", "APP_URL": "https://mail-links.example"}, capture_output=True, text=True, cwd=APP)
    assert out.stdout.split() == ["https://mail-links.example", "43.108.56.203"], out.stdout + out.stderr[-500:]
    print("✓ HTTPS certificate status: expiry, covered IP, browser trust (self-signed is flagged), domain mode by SNI")


def main():
    migration_checks()
    tls_checks()
    tmp = tempfile.mkdtemp()
    srv = start(tmp, DEMO_MODE="true")
    try:
        demo_server_checks(tmp)
    finally:
        srv.terminate()
        srv.wait()
    tmp = tempfile.mkdtemp()
    srv = start(tmp, DEMO_MODE="false", SEED_DEMO="false", ADMIN_EMAIL="admin@example.com", ADMIN_PASSWORD="First-Admin-Pass-2026",
                REQUIRE_2FA="")                 # two-step sign-in is tested in commercial_test.py
    try:
        pilot_server_checks(tmp)
    finally:
        srv.terminate()
        srv.wait()
    print("ALL SECURITY TESTS PASSED")


if __name__ == "__main__":
    main()
