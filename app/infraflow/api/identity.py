"""Identity: the single sign-on settings (Settings → Single sign-on) and SCIM 2.0 user provisioning (RFC 7643 / 7644).

SCIM lets the company's directory (Microsoft Entra ID, Okta, Google via a connector) create, update and deactivate people
here by itself: someone who joins gets an account, someone who leaves is deactivated and signed out at once. The directory
calls /scim/v2/Users with the bearer token the Admin creates in Settings (shown once, stored as a hash). Departments follow
the enterprise extension's "department" attribute, matched by name.
"""
import hashlib
import hmac
import json
import re
import secrets

from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse, Response

from .. import auth, config, db, plan, saml, sso, tenancy
from .common import HTTPError, R, api, body, no_demo

SCIM_USER = "urn:ietf:params:scim:schemas:core:2.0:User"
SCIM_ENT = "urn:ietf:params:scim:schemas:extension:enterprise:2.0:User"
SCIM_LIST = "urn:ietf:params:scim:api:messages:2.0:ListResponse"
SCIM_ERR = "urn:ietf:params:scim:api:messages:2.0:Error"
SCIM_PATCH = "urn:ietf:params:scim:api:messages:2.0:PatchOp"
CT = "application/scim+json"


# ---------------------------------------------------------------- single sign-on settings
@api(auth.IT)
async def sso_get(request, user):
    s = sso.settings()
    host = tenancy.app_url() or f"{request.url.scheme}://{request.headers.get('host')}"
    return {**{k: v for k, v in s.items() if k != "client_secret"}, "client_secret_set": bool(s["client_secret"]), "enabled": sso.enabled(),
            "redirect_uri": host + "/api/auth/sso/callback", "scim_url": host + "/scim/v2", "scim_token_set": bool(db.get_setting("scim_token_hash")),
            "saml_sp": saml.urls(host), "departments": db.q("SELECT id, name FROM departments ORDER BY id")}


@api(auth.IT)
async def sso_put(request, user):
    no_demo()                                  # one visitor must not point everybody's sign-in somewhere else
    b = await body(request)
    if b.get("issuer") and not re.match(r"^https://[^\s/]+", str(b["issuer"])) and not config.env("OIDC_ALLOW_HTTP"):
        raise HTTPError(400, "The issuer must be an https:// address.")
    if b.get("saml_sso_url") and not re.match(r"^https://[^\s/]+", str(b["saml_sso_url"])) and not config.env("OIDC_ALLOW_HTTP"):
        raise HTTPError(400, "The provider's sign-in address must be an https:// address.")
    if b.get("saml_cert"):
        try:
            saml.certificate(str(b["saml_cert"]))
        except Exception:  # noqa: BLE001
            raise HTTPError(400, "The signing certificate could not be read. Paste the PEM text (-----BEGIN CERTIFICATE-----) or its base64.")
    await run_in_threadpool(sso.save, b, user["id"])
    return {"ok": True, "enabled": sso.enabled()}


@api(auth.IT)
async def sso_test(request, user):
    """Read the provider's discovery document: the issuer is right and reachable. SAML: the certificate can be read."""
    s = sso.settings()
    if s["protocol"] == "saml":
        try:
            cert = saml.certificate(s["saml_cert"])
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "message": f"{type(e).__name__}: {str(e)[:160]}"}
        return {"ok": True, "message": f"{cert.subject.rfc4514_string()} · valid until {cert.not_valid_after_utc:%Y-%m-%d}"}
    try:
        d = await run_in_threadpool(sso.discovery, sso.settings()["issuer"])
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "message": f"{type(e).__name__}: {str(e)[:160]}"}
    return {"ok": True, "message": f"{d.get('issuer')} · {d.get('authorization_endpoint')}"}


@api(auth.IT)
async def scim_token(request, user):
    no_demo()
    token = "scim_" + secrets.token_urlsafe(32)
    db.set_setting("scim_token_hash", hashlib.sha256(token.encode()).hexdigest())
    db.audit(user["id"], "scim_token", "settings", None, "new SCIM token")
    return {"token": token}


# ---------------------------------------------------------------- SCIM 2.0
def _err(status, detail, scim_type=None):
    return JSONResponse({"schemas": [SCIM_ERR], "status": str(status), "detail": detail, **({"scimType": scim_type} if scim_type else {})},
                        status_code=status, media_type=CT)


def _authorized(request) -> bool:
    want = db.get_setting("scim_token_hash")
    got = request.headers.get("authorization", "")
    return bool(want) and got.startswith("Bearer ") and hmac.compare_digest(hashlib.sha256(got[7:].encode()).hexdigest(), want)


def _base(request):
    return (tenancy.app_url() or f"{request.url.scheme}://{request.headers.get('host')}") + "/scim/v2"


def _user_out(u, request):
    first, _, last = (u["name"] or "").partition(" ")
    return {"schemas": [SCIM_USER, SCIM_ENT], "id": str(u["id"]), "externalId": u.get("external_id"), "userName": u["email"],
            "name": {"formatted": u["name"], "givenName": last or first, "familyName": first if last else ""}, "displayName": u["name"],
            "title": u.get("title") or "", "active": bool(u["active"]), "emails": [{"value": u["email"], "primary": True, "type": "work"}],
            SCIM_ENT: {"department": u.get("department") or ""},
            "meta": {"resourceType": "User", "created": u.get("created_at"), "location": f"{_base(request)}/Users/{u['id']}"}}


def _load(uid):
    return db.q1("SELECT u.*, d.name AS department FROM users u LEFT JOIN departments d ON d.id=u.department_id WHERE u.id=?", uid)


def _fields(b):
    """What a SCIM user body says, in this app's terms."""
    out = {}
    if "userName" in b:
        out["email"] = str(b["userName"]).strip().lower()
    elif b.get("emails"):
        out["email"] = str((next((e for e in b["emails"] if e.get("primary")), b["emails"][0]) or {}).get("value", "")).strip().lower()
    n = b.get("name") or {}
    name = b.get("displayName") or n.get("formatted") or " ".join(x for x in (n.get("familyName"), n.get("givenName")) if x)
    if name:
        out["name"] = str(name).strip()[:80]
    if "title" in b:
        out["title"] = str(b["title"] or "")[:120]
    if "active" in b:
        out["active"] = 1 if str(b["active"]).lower() in ("true", "1") else 0
    if "externalId" in b:
        out["external_id"] = str(b["externalId"] or "")[:200]
    dept = (b.get(SCIM_ENT) or {}).get("department")
    if dept:
        d = db.q1("SELECT id FROM departments WHERE LOWER(name)=?", str(dept).strip().lower())
        if d:
            out["department_id"] = d["id"]
    return out


def _apply(uid, f, request):
    old = db.q1("SELECT * FROM users WHERE id=?", uid)
    if "email" in f and f["email"] != old["email"] and db.q1("SELECT id FROM users WHERE email=?", f["email"]):
        return _err(409, "userName already in use", "uniqueness")
    if f.get("active") == 1 and not old["active"]:
        try:
            plan.check("seats")
        except plan.PlanLimit as e:
            return _err(403, str(e))
    db.update("users", uid, **f)
    if f.get("active") == 0 and old["active"]:
        auth.end_all_sessions(uid)                      # leaves the company: signed out everywhere, at once
        from .. import webpush
        webpush.forget_user(uid)                        # and no more notifications on their phone
    db.audit(None, "scim", "user", uid, {k: v for k, v in f.items()})
    return JSONResponse(_user_out(_load(uid), request), media_type=CT)


async def scim(request):
    if not _authorized(request):
        return _err(401, "Invalid or missing bearer token")
    path, method = request.path_params.get("rest", ""), request.method
    parts = [p for p in path.split("/") if p]
    if parts == ["ServiceProviderConfig"]:
        return JSONResponse({"schemas": ["urn:ietf:params:scim:schemas:core:2.0:ServiceProviderConfig"], "patch": {"supported": True},
                             "bulk": {"supported": False, "maxOperations": 0, "maxPayloadSize": 0}, "filter": {"supported": True, "maxResults": 200},
                             "changePassword": {"supported": False}, "sort": {"supported": False}, "etag": {"supported": False},
                             "authenticationSchemes": [{"type": "oauthbearertoken", "name": "Bearer token", "description": "Sign-in & chat apps → Single sign-on → SCIM token"}]},
                            media_type=CT)
    if parts == ["ResourceTypes"]:
        return JSONResponse({"schemas": [SCIM_LIST], "totalResults": 1, "Resources": [{"id": "User", "name": "User", "endpoint": "/Users",
                             "schema": SCIM_USER, "schemaExtensions": [{"schema": SCIM_ENT, "required": False}]}]}, media_type=CT)
    if not parts or parts[0] != "Users":
        return _err(404, "Not found")
    try:
        b = json.loads(await request.body() or b"{}") if method in ("POST", "PUT", "PATCH") else {}
    except ValueError:
        return _err(400, "Invalid JSON", "invalidSyntax")
    if len(parts) == 1 and method == "GET":
        flt = request.query_params.get("filter", "")
        rows = db.q("SELECT u.*, d.name AS department FROM users u LEFT JOIN departments d ON d.id=u.department_id ORDER BY u.id")
        m = re.match(r'^\s*(userName|externalId|emails\.value)\s+eq\s+"([^"]*)"\s*$', flt, re.I)
        if flt and not m:
            return _err(400, "Only 'userName eq', 'externalId eq' and 'emails.value eq' filters are supported", "invalidFilter")
        if m:
            attr, v = m.group(1).lower(), m.group(2)
            rows = [r for r in rows if (r["external_id"] == v if attr == "externalid" else r["email"] == v.lower())]
        start = max(1, int(request.query_params.get("startIndex") or 1))
        count = min(200, max(0, int(request.query_params.get("count") or 100)))
        page = rows[start - 1:start - 1 + count]
        return JSONResponse({"schemas": [SCIM_LIST], "totalResults": len(rows), "startIndex": start, "itemsPerPage": len(page),
                             "Resources": [_user_out(r, request) for r in page]}, media_type=CT)
    if len(parts) == 1 and method == "POST":
        f = _fields(b)
        if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", f.get("email", "")):
            return _err(400, "userName must be an e-mail address", "invalidValue")
        if db.q1("SELECT id FROM users WHERE email=?", f["email"]):
            return _err(409, "userName already exists", "uniqueness")
        try:
            plan.check("seats")
        except plan.PlanLimit as e:
            return _err(403, str(e))
        dept = f.get("department_id") or (sso.settings().get("default_department_id")) or (db.q1("SELECT id FROM departments ORDER BY id LIMIT 1") or {}).get("id")
        uid = db.insert("users", email=f["email"], name=f.get("name") or f["email"].split("@")[0], role="employee", department_id=dept,
                        title=f.get("title", ""), pw_hash="!sso", pilot=0, created_at=db.now_s(), active=f.get("active", 1), tv=0,
                        external_id=f.get("external_id"))
        db.audit(None, "scim", "user", uid, f"created {f['email']}")
        return JSONResponse(_user_out(_load(uid), request), status_code=201, media_type=CT)
    try:
        uid = int(parts[1])
    except (IndexError, ValueError):
        return _err(404, "User not found")
    u = _load(uid)
    if not u:
        return _err(404, "User not found")
    if method == "GET":
        return JSONResponse(_user_out(u, request), media_type=CT)
    if method == "PUT":
        return _apply(uid, _fields(b), request)
    if method == "DELETE":                               # deactivated, not erased: approvals and the audit trail stay intact
        _apply(uid, {"active": 0}, request)
        return Response(status_code=204)
    if method == "PATCH":
        f = {}
        for op in b.get("Operations") or []:
            kind, pth, val = str(op.get("op", "")).lower(), op.get("path"), op.get("value")
            if kind not in ("replace", "add"):
                continue
            if pth:                                      # {"op":"Replace","path":"active","value":"False"} (Entra) or name.givenName …
                key = pth.split("[")[0]
                if key.startswith(SCIM_ENT + ":"):
                    f.update(_fields({SCIM_ENT: {key.split(":")[-1]: val}}))
                elif key in ("name.givenName", "name.familyName", "name.formatted"):
                    f.update(_fields({"displayName": val}))
                else:
                    f.update(_fields({key: val}))
            elif isinstance(val, dict):                  # {"op":"replace","value":{"active":false}} (Okta)
                f.update(_fields(val))
        return _apply(uid, f, request)
    return _err(405, "Method not allowed")


routes = [
    R("/api/admin/sso", sso_get),
    R("/api/admin/sso", sso_put, ["PUT"]),
    R("/api/admin/sso/test", sso_test, ["POST"]),
    R("/api/admin/scim-token", scim_token, ["POST"]),
    R("/scim/v2/{rest:path}", scim, ["GET", "POST", "PUT", "PATCH", "DELETE"]),
]
