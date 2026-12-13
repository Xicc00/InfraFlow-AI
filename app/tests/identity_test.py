"""Identity (v1.7): single sign-on with OpenID Connect against a fake identity provider (discovery, PKCE, state, nonce,
signed ID tokens, key rotation) and SCIM 2.0 provisioning as Microsoft Entra ID and Okta send it.

    cd app && python tests/identity_test.py
"""
import base64
import hashlib
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa

APP = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APP / "tests"))
from dbtool import sql  # noqa: E402

PORT, IDP = 8811, 8812
BASE, ISS = f"http://127.0.0.1:{PORT}", f"http://127.0.0.1:{IDP}"
ENV = {**os.environ, "GEMINI_API_KEY": "", "ANTHROPIC_API_KEY": "", "OPENAI_BASE_URL": "", "EMBED_PROVIDER": "off", "AI_PROVIDER": "offline",
       "SECRET_KEY": "identity-test-secret-0123456789abcdef", "OIDC_ALLOW_HTTP": "1"}
KEYS = {"k1": rsa.generate_private_key(public_exponent=65537, key_size=2048)}
OTHER = rsa.generate_private_key(public_exponent=65537, key_size=2048)
IDP_STATE = {"codes": {}, "kid": "k1", "sign_with": None, "email": "", "aud": "infraflow-client", "exp": 600, "verified": True}


def jwk(kid, key):
    n = key.public_key().public_numbers()
    b = lambda i: base64.urlsafe_b64encode(i.to_bytes((i.bit_length() + 7) // 8, "big")).rstrip(b"=").decode()
    return {"kty": "RSA", "kid": kid, "use": "sig", "alg": "RS256", "n": b(n.n), "e": b(n.e)}


class Idp(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _json(self, d, code=200):
        b = json.dumps(d).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        if self.path == "/.well-known/openid-configuration":
            return self._json({"issuer": ISS, "authorization_endpoint": f"{ISS}/authorize", "token_endpoint": f"{ISS}/token", "jwks_uri": f"{ISS}/jwks"})
        if self.path == "/jwks":
            return self._json({"keys": [jwk(k, v) for k, v in KEYS.items()]})
        self._json({"error": "not found"}, 404)

    def do_POST(self):
        form = dict(urllib.parse.parse_qsl(self.rfile.read(int(self.headers["content-length"])).decode()))
        c = IDP_STATE["codes"].pop(form.get("code"), None)
        if not c or form.get("client_secret") != "idp-secret-xyz" or form.get("redirect_uri") != c["redirect_uri"]:
            return self._json({"error": "invalid_grant"}, 400)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(form["code_verifier"].encode()).digest()).rstrip(b"=").decode()
        if challenge != c["challenge"]:
            return self._json({"error": "invalid_grant", "error_description": "PKCE"}, 400)
        now = int(time.time())
        claims = {"iss": ISS, "aud": IDP_STATE["aud"], "sub": "idp-" + c["email"], "email": c["email"], "email_verified": IDP_STATE["verified"],
                  "name": "Lee Jun", "nonce": c["nonce"], "iat": now, "exp": now + IDP_STATE["exp"]}
        key = IDP_STATE["sign_with"] or KEYS[IDP_STATE["kid"]]
        self._json({"access_token": "at", "token_type": "Bearer", "id_token": jwt.encode(claims, key, algorithm="RS256", headers={"kid": IDP_STATE["kid"]})})


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


OPENER = urllib.request.build_opener(NoRedirect)


def raw(method, path, headers=None, data=None):
    req = urllib.request.Request(BASE + path, method=method, data=data, headers=headers or {})
    try:
        r = OPENER.open(req, timeout=30)
        return r.status, dict(r.headers), r.read(), r.headers.get_all("Set-Cookie") or []
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read(), e.headers.get_all("Set-Cookie") or []


def call(method, path, token=None, data=None, expect=200, headers=None):
    h = {"Content-Type": "application/json", **({"Authorization": f"Bearer {token}"} if token else {}), **(headers or {})}
    code, hd, body, _ = raw(method, path, h, json.dumps(data).encode() if data is not None else None)
    assert code == expect, f"{method} {path} → {code} (expected {expect}): {body[:300]}"
    return json.loads(body) if body[:1] in (b"{", b"[") else body


def sso_login(email, tamper=None):
    """The browser's round trip: start → (the provider) → callback. Returns (status, location, session cookie)."""
    code, h, _, cookies = raw("GET", "/api/auth/sso/start")
    assert code == 302, (code, h)
    loc = urllib.parse.urlparse(h["location"])
    q = dict(urllib.parse.parse_qsl(loc.query))
    assert loc.path == "/authorize" and q["code_challenge_method"] == "S256" and q["response_type"] == "code" and "openid" in q["scope"], q
    sso_cookie = next(c.split(";")[0] for c in cookies if c.startswith("infraflow_sso="))
    assert "SameSite=lax" in next(c for c in cookies if c.startswith("infraflow_sso=")) or "samesite=lax" in str(cookies).lower()
    the_code = "code-" + str(time.time())
    IDP_STATE["codes"][the_code] = {"email": email, "nonce": q["nonce"], "challenge": q["code_challenge"], "redirect_uri": q["redirect_uri"]}
    state = q["state"] if tamper != "state" else q["state"] + "x"
    code, h, _, cookies = raw("GET", f"/api/auth/sso/callback?code={the_code}&state={urllib.parse.quote(state)}", {"Cookie": sso_cookie})
    sess = next((c.split(";")[0] for c in cookies if c.startswith("infraflow_session=") and "infraflow_session=;" not in c and '=""' not in c), None)
    return code, h.get("location", ""), sess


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


def login(email, pw):
    return call("POST", "/api/auth/login", data={"email": email, "password": pw})["token"]


def main():
    idp = HTTPServer(("127.0.0.1", IDP), Idp)
    threading.Thread(target=idp.serve_forever, daemon=True).start()
    tmp = tempfile.mkdtemp()
    real = dict(DEMO_MODE="false", SEED_DEMO="false", ADMIN_EMAIL="it@acme.example", ADMIN_PASSWORD="Acme-Admin-Start-2026")
    srv = start(tmp, REQUIRE_2FA="", **real)
    try:
        assert call("GET", "/api/config")["sso"]["enabled"] is False
        adm = login("it@acme.example", "Acme-Admin-Start-2026")
        sales = call("POST", "/api/admin/departments", adm, {"name": "Sales", "cost_center": "CC-1100"})
        call("POST", "/api/admin/users", adm, {"email": "lee@acme.example", "name": "Lee Jun", "role": "employee", "department_id": sales["id"],
                                               "password": "Lee-Start-2026-xyz", "pilot": False})
        call("PUT", "/api/admin/sso", adm, {"issuer": ISS, "client_id": "infraflow-client", "client_secret": "idp-secret-xyz",
                                            "domains": "acme.example", "label": "Acme SSO", "auto_create": False, "default_department_id": sales["id"]})
        stored = sql(tmp, "SELECT value FROM settings WHERE \"key\"='sso'")[0]["value"]
        assert "idp-secret-xyz" not in stored and "client_secret" in stored, "the client secret is stored encrypted"
        assert call("POST", "/api/admin/sso/test", adm)["ok"]
        cfg = call("GET", "/api/config")["sso"]
        assert cfg == {"enabled": True, "label": "Acme SSO", "sso_only": False}, cfg

        # ---- an employee signs in through the provider ----
        code, loc, sess = sso_login("lee@acme.example")
        assert code == 302 and loc == "/#/" and sess, (code, loc, sess)
        me = call("GET", "/api/me", headers={"Cookie": sess})["user"]
        assert me["email"] == "lee@acme.example", me
        assert sql(tmp, "SELECT sso_sub FROM users WHERE email='lee@acme.example'")[0]["sso_sub"] == "idp-lee@acme.example"
        # ---- what must fail ----
        bad = {}
        bad["no_account"] = sso_login("new.hire@acme.example")[1]                    # auto-create is off
        bad["domain"] = sso_login("lee@gmail.example")[1]
        bad["state"] = sso_login("lee@acme.example", tamper="state")[1]
        IDP_STATE["sign_with"] = OTHER
        bad["signature"] = sso_login("lee@acme.example")[1]
        IDP_STATE["sign_with"], IDP_STATE["aud"] = None, "another-app"
        bad["audience"] = sso_login("lee@acme.example")[1]
        IDP_STATE["aud"], IDP_STATE["exp"] = "infraflow-client", -120
        bad["expired"] = sso_login("lee@acme.example")[1]
        IDP_STATE["exp"], IDP_STATE["verified"] = 600, False
        bad["unverified"] = sso_login("lee@acme.example")[1]
        IDP_STATE["verified"] = True
        assert bad == {"no_account": "/?sso_error=no_account", "domain": "/?sso_error=domain", "state": "/?sso_error=state",
                       "signature": "/?sso_error=id_token", "audience": "/?sso_error=id_token", "expired": "/?sso_error=id_token",
                       "unverified": "/?sso_error=email"}, bad
        # ---- the provider rotates its signing key: the new key is fetched once ----
        KEYS["k2"] = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        IDP_STATE["kid"] = "k2"
        assert sso_login("lee@acme.example")[1] == "/#/"
        # ---- auto-create and "SSO only" ----
        call("PUT", "/api/admin/sso", adm, {"auto_create": True, "sso_only": True})
        code, loc, sess2 = sso_login("new.hire@acme.example")
        nh = call("GET", "/api/me", headers={"Cookie": sess2})["user"]
        assert nh["role"] == "employee" and nh["department"] == "Sales", nh
        call("POST", "/api/auth/login", data={"email": "lee@acme.example", "password": "Lee-Start-2026-xyz"}, expect=403)
        login("it@acme.example", "Acme-Admin-Start-2026")                           # Admins keep their password as a way in
        print("✓ single sign-on (OIDC): discovery, PKCE S256, state and nonce, RS256 ID token checked against the provider's keys; "
              "wrong state, foreign signature, other audience, expired or unverified e-mail and other domains refused; key rotation; "
              "auto-create into the default department; SSO only (Admins keep a password); client secret stored encrypted")

        # ---- SCIM 2.0 ----
        tok = call("POST", "/api/admin/scim-token", adm)["token"]
        H = {"Authorization": f"Bearer {tok}", "Content-Type": "application/scim+json"}
        assert raw("GET", "/scim/v2/Users", {"Authorization": "Bearer wrong"})[0] == 401
        spc = json.loads(raw("GET", "/scim/v2/ServiceProviderConfig", H)[2])
        assert spc["patch"]["supported"] is True
        entra = {"schemas": ["urn:ietf:params:scim:schemas:core:2.0:User", "urn:ietf:params:scim:schemas:extension:enterprise:2.0:User"],
                 "externalId": "aad-0001", "userName": "park.min@acme.example", "active": True, "displayName": "Park Min", "title": "Buyer",
                 "emails": [{"primary": True, "type": "work", "value": "park.min@acme.example"}],
                 "urn:ietf:params:scim:schemas:extension:enterprise:2.0:User": {"department": "Sales"}}
        code, _, body, _ = raw("POST", "/scim/v2/Users", H, json.dumps(entra).encode())
        assert code == 201, body
        u = json.loads(body)
        assert u["userName"] == "park.min@acme.example" and u["active"] and u["urn:ietf:params:scim:schemas:extension:enterprise:2.0:User"]["department"] == "Sales"
        assert raw("POST", "/scim/v2/Users", H, json.dumps(entra).encode())[0] == 409
        found = json.loads(raw("GET", '/scim/v2/Users?filter=userName%20eq%20%22park.min%40acme.example%22', H)[2])
        assert found["totalResults"] == 1 and found["Resources"][0]["id"] == u["id"]
        by_ext = json.loads(raw("GET", '/scim/v2/Users?filter=externalId%20eq%20%22aad-0001%22', H)[2])
        assert by_ext["totalResults"] == 1
        # Lee leaves the company: Entra sends PATCH active "False" → deactivated, his session ends at once
        lee = json.loads(raw("GET", '/scim/v2/Users?filter=userName%20eq%20%22lee%40acme.example%22', H)[2])["Resources"][0]
        patch = {"schemas": ["urn:ietf:params:scim:api:messages:2.0:PatchOp"], "Operations": [{"op": "Replace", "path": "active", "value": "False"}]}
        code, _, body, _ = raw("PATCH", f"/scim/v2/Users/{lee['id']}", H, json.dumps(patch).encode())
        assert code == 200 and json.loads(body)["active"] is False, body
        call("GET", "/api/me", headers={"Cookie": sess}, expect=401)
        assert sso_login("lee@acme.example")[1] == "/?sso_error=inactive"
        okta = {"schemas": ["urn:ietf:params:scim:api:messages:2.0:PatchOp"], "Operations": [{"op": "replace", "value": {"active": True, "displayName": "Lee Jun (Seoul)"}}]}
        back = json.loads(raw("PATCH", f"/scim/v2/Users/{lee['id']}", H, json.dumps(okta).encode())[2])
        assert back["active"] is True and back["displayName"] == "Lee Jun (Seoul)", back
        assert raw("DELETE", f"/scim/v2/Users/{u['id']}", H)[0] == 204
        assert json.loads(raw("GET", f"/scim/v2/Users/{u['id']}", H)[2])["active"] is False
        assert any(a["action"] == "scim" for a in call("GET", "/api/admin/audit", adm))
        print("✓ SCIM 2.0: Entra-style create with department, uniqueness, filters by userName and externalId, PATCH active=False "
              "deactivates and ends the session at once, Okta-style PATCH, DELETE deactivates (records kept); bearer token required")
    finally:
        srv.terminate()
        srv.wait()

    # ---- with REQUIRE_2FA=admin: a sign-in through the provider counts as two-step, a password session does not ----
    srv = start(tmp, REQUIRE_2FA="admin", **real)
    try:
        sql(tmp, "UPDATE users SET role='admin' WHERE email='lee@acme.example'")
        code, loc, s3 = sso_login("lee@acme.example")
        assert loc == "/#/", loc
        call("GET", "/api/admin/users", headers={"Cookie": s3, "X-Requested-With": "InfraFlow"})
        pw_token = login("it@acme.example", "Acme-Admin-Start-2026")
        r = call("GET", "/api/admin/users", pw_token, expect=403)
        assert r.get("mfa_setup_required"), r
        print("✓ REQUIRE_2FA=admin: an Admin signed in through the identity provider (its own multi-factor sign-in) is not asked again; "
              "a password session still has to set up the authenticator app")
    finally:
        srv.terminate()
        srv.wait()
    idp.shutdown()
    print("ALL IDENTITY TESTS PASSED")


if __name__ == "__main__":
    main()
