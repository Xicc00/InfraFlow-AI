"""Single sign-on with OpenID Connect: Google Workspace, Microsoft Entra ID, Okta, Keycloak, or any OIDC provider —
or, for providers that speak only SAML 2.0, saml.py (the "protocol" setting chooses).

The flow is the authorization-code flow with PKCE (RFC 7636): /api/auth/sso/start sends the browser to the provider with
a random state, nonce and code challenge (kept in a short-lived signed HttpOnly cookie); the provider sends it back to
/api/auth/sso/callback with a code, which the server exchanges for an ID token. The ID token's signature is checked
against the provider's published keys (JWKS), and its issuer, audience, expiry and nonce. The person is found by e-mail
(the address must be in an allowed domain); with auto-create, a new colleague gets an employee account on first sign-in.

Settings → Single sign-on keeps the configuration (the client secret encrypted with the server's key); OIDC_* in .env
gives the defaults. With "SSO only", people in the company's domains cannot sign in with a password any more — except
Admins, so a broken identity provider never locks the company out.
"""
import base64
import hashlib
import json
import os
import secrets
import time
import urllib.parse
import urllib.request

import jwt

from . import config, db, net

_disco: dict = {}
_jwks: dict = {}


# ---------------------------------------------------------------- settings
def _key() -> bytes:
    return hashlib.sha256(("infraflow-sso:" + config.SECRET_KEY).encode()).digest()


def seal(text: str) -> str:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    nonce = os.urandom(12)
    return base64.b64encode(nonce + AESGCM(_key()).encrypt(nonce, text.encode(), b"sso")).decode()


def unseal(blob: str) -> str:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    raw = base64.b64decode(blob)
    return AESGCM(_key()).decrypt(raw[:12], raw[12:], b"sso").decode()


def settings() -> dict:
    s = db.get_setting("sso", {}) or {}
    from . import tenancy
    env = (lambda v: "" if tenancy.multi() else v)                # several companies: each one's own settings, never the server's
    secret = env(config.OIDC_CLIENT_SECRET)
    if s.get("client_secret"):
        try:
            secret = unseal(s["client_secret"])
        except Exception:  # noqa: BLE001 — SECRET_KEY changed: the stored secret has to be entered again
            secret = ""
    domains = s.get("domains") if "domains" in s else [d.strip().lower() for d in env(config.OIDC_DOMAINS).split(",") if d.strip()]
    return {"issuer": (s.get("issuer") or env(config.OIDC_ISSUER)).rstrip("/"), "client_id": s.get("client_id") or env(config.OIDC_CLIENT_ID),
            "client_secret": secret, "domains": domains, "label": s.get("label") or env(config.OIDC_LABEL) or "your company account",
            "auto_create": s.get("auto_create", config.OIDC_AUTO_CREATE and not tenancy.multi()),
            "sso_only": s.get("sso_only", config.OIDC_SSO_ONLY and not tenancy.multi()),
            "default_department_id": s.get("default_department_id"),
            # SAML 2.0 (saml.py): the provider's entity ID, sign-in address and signing certificate (public)
            "protocol": s.get("protocol") or "oidc", "saml_entity_id": s.get("saml_entity_id") or "", "saml_sso_url": s.get("saml_sso_url") or "",
            "saml_cert": s.get("saml_cert") or ""}


def enabled() -> bool:
    s = settings()
    if s["protocol"] == "saml":
        return bool(s["saml_entity_id"] and s["saml_sso_url"] and s["saml_cert"])
    return bool(s["issuer"] and s["client_id"] and s["client_secret"])


def public() -> dict:
    s = settings()
    return {"enabled": enabled(), "label": s["label"], "sso_only": bool(s["sso_only"]) and enabled()}


def save(b: dict, user_id):
    cur = db.get_setting("sso", {}) or {}
    out = {**cur}
    for k in ("issuer", "client_id", "label"):
        if k in b:
            out[k] = str(b[k] or "").strip()[:300]
    if b.get("client_secret"):
        out["client_secret"] = seal(str(b["client_secret"]).strip())
    if "domains" in b:
        out["domains"] = [d.strip().lower().lstrip("@") for d in (b["domains"] if isinstance(b["domains"], list) else str(b["domains"]).split(","))
                          if d.strip()][:20]
    for k in ("auto_create", "sso_only"):
        if k in b:
            out[k] = bool(b[k])
    if "default_department_id" in b:
        out["default_department_id"] = int(b["default_department_id"] or 0) or None
    if b.get("protocol") in ("oidc", "saml"):
        out["protocol"] = b["protocol"]
    for k in ("saml_entity_id", "saml_sso_url"):
        if k in b:
            out[k] = str(b[k] or "").strip()[:500]
    if "saml_cert" in b:
        out["saml_cert"] = str(b["saml_cert"] or "").strip()[:20000]
    db.set_setting("sso", out)
    _disco.clear()
    _jwks.clear()
    db.audit(user_id, "update", "sso", None, {k: v for k, v in out.items() if k != "client_secret"})


# ---------------------------------------------------------------- provider
def _get_json(url, data=None, headers=None):
    req = urllib.request.Request(url, data=data, headers={"Accept": "application/json", **(headers or {})})
    with net.urlopen(req, timeout=10) as r:
        return json.loads(r.read())


def discovery(issuer=None) -> dict:
    issuer = (issuer or settings()["issuer"]).rstrip("/")
    d = _disco.get(issuer)
    if not d or time.time() - d["_at"] > 3600:
        d = _get_json(issuer + "/.well-known/openid-configuration")
        d["_at"] = time.time()
        _disco[issuer] = d
    return d


def _signing_key(token, jwks_uri):
    kid = jwt.get_unverified_header(token).get("kid")
    for attempt in (0, 1):                                  # an unknown kid: the provider rotated its keys, fetch again
        keys = _jwks.get(jwks_uri)
        if not keys or attempt:
            keys = _get_json(jwks_uri).get("keys", [])
            _jwks[jwks_uri] = keys
        for k in keys:
            if kid is None or k.get("kid") == kid:
                return jwt.PyJWK(k).key
    raise jwt.InvalidTokenError("no published key matches the token")


# ---------------------------------------------------------------- the flow
def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def start(redirect_uri: str):
    """(authorization URL, state cookie value)."""
    s = settings()
    d = discovery()
    state, nonce, verifier = secrets.token_urlsafe(24), secrets.token_urlsafe(24), secrets.token_urlsafe(48)
    challenge = _b64(hashlib.sha256(verifier.encode()).digest())
    q = {"response_type": "code", "client_id": s["client_id"], "redirect_uri": redirect_uri, "scope": "openid email profile",
         "state": state, "nonce": nonce, "code_challenge": challenge, "code_challenge_method": "S256", "prompt": "select_account"}
    if s["domains"] and "accounts.google.com" in s["issuer"]:
        q["hd"] = s["domains"][0]                          # Google: show only the company's accounts
    cookie = jwt.encode({"st": state, "n": nonce, "v": verifier, "r": redirect_uri, "exp": int(time.time()) + 600}, config.SECRET_KEY, algorithm="HS256")
    return f"{d['authorization_endpoint']}?{urllib.parse.urlencode(q)}", cookie


class SSOError(Exception):
    def __init__(self, code, detail=""):
        super().__init__(detail or code)
        self.code = code


def finish(code: str, state: str, cookie: str):
    """Exchange the code, verify the ID token. Returns the user row (created when auto-create is on)."""
    try:
        c = jwt.decode(cookie or "", config.SECRET_KEY, algorithms=["HS256"])
    except jwt.PyJWTError:
        raise SSOError("expired")
    if not state or not secrets.compare_digest(state, c.get("st", "")):
        raise SSOError("state")
    s = settings()
    d = discovery()
    form = urllib.parse.urlencode({"grant_type": "authorization_code", "code": code, "redirect_uri": c["r"], "code_verifier": c["v"],
                                   "client_id": s["client_id"], "client_secret": s["client_secret"]}).encode()
    try:
        tok = _get_json(d["token_endpoint"], form, {"Content-Type": "application/x-www-form-urlencoded"})
    except Exception as e:  # noqa: BLE001
        raise SSOError("token", str(e)[:200])
    idt = tok.get("id_token")
    if not idt:
        raise SSOError("token", "no id_token")
    try:
        key = _signing_key(idt, d["jwks_uri"])
        claims = jwt.decode(idt, key, algorithms=["RS256", "RS384", "RS512", "ES256", "PS256"], audience=s["client_id"],
                            issuer=d.get("issuer") or s["issuer"], options={"require": ["exp", "iat", "sub"]}, leeway=60)
    except jwt.PyJWTError as e:
        raise SSOError("id_token", str(e)[:200])
    if claims.get("nonce") != c.get("n"):
        raise SSOError("id_token", "nonce mismatch")
    email = (claims.get("email") or claims.get("preferred_username") or claims.get("upn") or "").strip().lower()
    if "@" not in email or claims.get("email_verified") is False:
        raise SSOError("email")
    if s["domains"] and email.split("@", 1)[1] not in s["domains"]:
        raise SSOError("domain")
    return link(email, claims, s)


def link(email, claims, s):
    u = db.q1("SELECT * FROM users WHERE email=?", email)
    if u and u.get("sso_sub") and u["sso_sub"] != claims["sub"]:
        raise SSOError("subject")                          # another account of the provider claims this address
    if not u:
        if not s["auto_create"]:
            raise SSOError("no_account")
        from . import plan
        try:
            plan.check("seats")
        except plan.PlanLimit:
            raise SSOError("plan")
        dept = s["default_department_id"] or (db.q1("SELECT id FROM departments ORDER BY id LIMIT 1") or {}).get("id")
        uid = db.insert("users", email=email, name=(claims.get("name") or email.split("@")[0])[:80], role="employee", department_id=dept,
                        title="", pw_hash="!sso", pilot=0, created_at=db.now_s(), active=1, tv=0, sso_sub=claims["sub"])
        db.audit(None, "create", "user", uid, f"{email} (single sign-on, first sign-in)")
        u = db.q1("SELECT * FROM users WHERE id=?", uid)
    if not u["active"]:
        raise SSOError("inactive")
    if not u.get("sso_sub"):
        db.update("users", u["id"], sso_sub=claims["sub"])
    return u


def password_allowed(email: str, role: str) -> bool:
    """With "SSO only", people in the company's domains sign in through the provider — Admins keep the password as a way in."""
    s = settings()
    if not (s["sso_only"] and enabled()) or role in ("admin", "it"):
        return True
    return not (s["domains"] and email.split("@", 1)[-1] in s["domains"])
