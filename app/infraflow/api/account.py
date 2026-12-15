"""Sign-in and sign-out, the signed-in user's own data and password, and the public config/health endpoints."""
import base64
import json
import os
import urllib.parse

from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse, RedirectResponse, Response

from .. import ai, auth, config, db, fx, i18n, limits, mfa, notify, privacy, saml, sandbox, seed, services, sso, tenancy
from ..config import DEMO_MODE
from .common import HTTPError, api, bearer, body, clear_session, client_ip, set_session, R

TOO_MANY = {"en": "Too many sign-in attempts. Try again in {n} min.", "ko": "로그인 시도가 너무 많습니다. {n}분 후에 다시 시도하세요.",
            "zh": "登录尝试次数过多，请 {n} 分钟后再试。"}


@api()
async def get_config(request, user):
    if tenancy.multi() and tenancy.current() is tenancy.CONTROL:      # the main domain: the sign-up site
        from .platform import signup_config
        return signup_config()
    demo = []
    if DEMO_MODE:
        for key, label in seed.DEMO_LOGINS:
            u = db.q1("SELECT u.email,u.name,u.role,u.title,d.name AS department FROM users u LEFT JOIN departments d ON d.id=u.department_id WHERE email=?",
                      seed.EMAIL.format(key))
            if u:
                demo.append({**u, "label": label})
    st = ai.status()
    today = db.today().isoformat()
    return {"company": tenancy.company(), "demo_mode": DEMO_MODE, "demo_locks": config.DEMO_LOCKS, "demo_password": config.DEMO_PASSWORD if DEMO_MODE else None,
            "demo_accounts": demo, "ai": {"active": st["active"], "label": st["label"]}, "version": config.VERSION,
            "currencies": fx.currencies(), "rates": {c: fx.rate(c, today) for c in fx.currencies()},
            "limits": {p[0]: limits.get(p[0]) for p in limits.PARAMS}, "assistant": config.ASSISTANT_CHARACTER,
            "duties": {"separate": config.SEPARATE_DUTIES, "pay": list(auth.PAY), "finance_view": list(auth.FINANCE_VIEW), "read_all": list(auth.READ_ALL),
                       "it": list(auth.it_roles()), "billing": list(auth.BILLING), "settings": list(auth.SETTINGS)},
            "seal_style": config.SEAL_STYLE, "ai_stream": config.AI_STREAM, "sso": sso.public(), "tenant": _tenant(),
            "demo_sandbox": sandbox.enabled(), "demo_copy": tenancy.key().startswith("demo-"),
            "mail_receipts": config.MAIL_RECEIPTS_ADDRESS if config.MAIL_IMAP_HOST else ""}


def _tenant():
    """Several companies: this company's address and subscription state (the app shows a banner when payment is due)."""
    t = tenancy.current()
    if not tenancy.multi() or not t.slug or t.slug.startswith("@"):
        return None
    from .. import control
    r = t.record or control.record(t.slug) or {}
    state = control.effective(r) if r else "cancelled"
    return {"slug": t.slug, "status": r.get("status"), "state": state, "blocked": state in control.BLOCKED, "plan": r.get("plan"),
            "ends": control.ends(r), "base_domain": config.BASE_DOMAIN}


@api()
async def login(request, user):
    b = await body(request)
    email, pw, ip = (b.get("email") or "").strip().lower()[:200], b.get("password") or "", client_ip(request)
    wait = auth.throttled(email, ip)
    if wait:
        raise HTTPError(429, i18n.fmt(TOO_MANY, n=auth.minutes(wait)), retry_after=wait)
    u = db.q1("SELECT id, pw_hash, active, tv, totp_enabled, role FROM users WHERE email=?", email)
    if "@" in email and not sso.password_allowed(email, (u or {}).get("role", "")):
        raise HTTPError(403, "Your company signs in with single sign-on. Use the button above.", sso_only=True)
    ok = await run_in_threadpool(auth.check_pw, pw, u["pw_hash"]) if u else await run_in_threadpool(auth.burn_time, pw)
    if not u or not ok:
        auth.record_failure(email, ip)
        if u and auth.throttled(email, ip):       # this failure reached the limit: record the lockout once
            db.audit(u["id"], "lockout", "user", u["id"], auth.mask_ips(f"too many failed sign-ins (last from {ip})"))
        raise HTTPError(401, "Email or password is wrong.")
    if not u["active"]:
        raise HTTPError(403, "This account is deactivated. Ask the Admin desk.")
    auth.clear_failures(email, ip)
    if auth.needs_rehash(u["pw_hash"]):           # upgrade older, faster hashes while we know the password
        db.update("users", u["id"], pw_hash=await run_in_threadpool(auth.hash_pw, pw))
    if u["totp_enabled"]:                          # password right → now the code from the authenticator app
        return {"mfa_required": True, "mfa_ticket": auth.mfa_ticket(u["id"], u["tv"] or 0), "minutes": auth.MFA_MINUTES}
    return _session(request, u["id"], ip)


def _session(request, uid, ip, how=""):
    """Sign the person in: audit line, a session token, and the same token as an HttpOnly cookie for the browser."""
    db.audit(uid, "login", "user", uid, auth.mask_ips(ip) + how)       # shortened in the public demo
    u = auth.load_user(uid)
    token = auth.make_token(u["id"], u["tv"] or 0)
    return set_session(JSONResponse({"token": token, "user": auth.public_user(u)}), request, token)


SSO_COOKIE = "infraflow_sso"


def _base(request) -> str:
    return tenancy.app_url() or f"{request.url.scheme}://{request.headers.get('host')}"


def _redirect_uri(request) -> str:
    return _base(request) + "/api/auth/sso/callback"


SAML_COOKIE = "infraflow_saml"


async def saml_acs(request):
    """POST from the identity provider (SAML HTTP-POST binding): the signed Response."""
    raw = await request.body()                     # an urlencoded form; parsed here (no multipart library needed)
    form = urllib.parse.parse_qs(raw[:2 * saml.MAX_RESPONSE].decode("latin-1")) if len(raw) <= 2 * saml.MAX_RESPONSE else {}
    try:
        u = await run_in_threadpool(saml.finish, (form.get("SAMLResponse") or [""])[0], request.cookies.get(SAML_COOKIE) or "", _base(request),
                                    request.url.scheme == "https")
    except sso.SSOError as e:
        db.audit(None, "sso_failed", "user", None, f"SAML {e.code}: {str(e)[:150]}")
        r = RedirectResponse(f"/?sso_error={e.code}", 303)
        r.delete_cookie(SAML_COOKIE, path="/api/auth/saml")
        return r
    db.audit(u["id"], "login", "user", u["id"], auth.mask_ips(client_ip(request)) + " · single sign-on (SAML)")
    token = auth.make_token(u["id"], u["tv"] or 0, amr="sso")
    r = set_session(RedirectResponse("/#/", 303), request, token)
    r.delete_cookie(SAML_COOKIE, path="/api/auth/saml")
    return r


async def saml_metadata(request):
    """The service provider's metadata, to upload to the identity provider (no secrets in it)."""
    return Response(saml.metadata(_base(request)), media_type="application/samlmetadata+xml")


async def sso_start(request):
    """GET: off to the company's identity provider (a full-page navigation, not an API call)."""
    if not sso.enabled():
        return RedirectResponse("/?sso_error=off", 302)
    if sso.settings()["protocol"] == "saml":
        url, cookie = await run_in_threadpool(saml.start, _base(request))
        r = RedirectResponse(url, 302)
        # The provider posts the answer back from its own site: only a SameSite=None cookie (https only) comes along with it
        r.set_cookie(SAML_COOKIE, cookie, max_age=600, path="/api/auth/saml", httponly=True, secure=request.url.scheme == "https",
                     samesite="none" if request.url.scheme == "https" else "lax")
        return r
    try:
        url, cookie = await run_in_threadpool(sso.start, _redirect_uri(request))
    except Exception:  # noqa: BLE001 — the provider's discovery document could not be read
        return RedirectResponse("/?sso_error=provider", 302)
    r = RedirectResponse(url, 302)
    # SameSite=Lax: the provider sends the browser back with a top-level GET, which Lax cookies come along with
    r.set_cookie(SSO_COOKIE, cookie, max_age=600, path="/api/auth/sso", httponly=True, secure=request.url.scheme == "https", samesite="lax")
    return r


async def sso_callback(request):
    q = request.query_params
    if q.get("error"):
        return RedirectResponse("/?sso_error=denied", 302)
    try:
        u = await run_in_threadpool(sso.finish, q.get("code") or "", q.get("state") or "", request.cookies.get(SSO_COOKIE) or "")
    except sso.SSOError as e:
        db.audit(None, "sso_failed", "user", None, f"{e.code}: {str(e)[:150]}")
        r = RedirectResponse(f"/?sso_error={e.code}", 302)
        r.delete_cookie(SSO_COOKIE, path="/api/auth/sso")
        return r
    db.audit(u["id"], "login", "user", u["id"], auth.mask_ips(client_ip(request)) + " · single sign-on")
    token = auth.make_token(u["id"], u["tv"] or 0, amr="sso")
    r = set_session(RedirectResponse("/#/", 302), request, token)
    r.delete_cookie(SSO_COOKIE, path="/api/auth/sso")
    return r


WRONG_CODE = "That code is not right. Use the newest code from your authenticator app, or a recovery code."


@api()
async def login_mfa(request, user):
    """Second step of signing in: the 6-digit code from the authenticator app, or one of the recovery codes."""
    b = await body(request)
    ip = client_ip(request)
    u = auth.user_from_mfa_ticket(b.get("ticket"))
    if not u:
        raise HTTPError(401, "The sign-in took too long. Enter your password again.")
    key = f"mfa:{u['id']}"
    wait = auth.throttled(key, ip)
    if wait:
        raise HTTPError(429, i18n.fmt(TOO_MANY, n=auth.minutes(wait)), retry_after=wait)
    code = str(b.get("code") or "").strip()
    step = mfa.verify(u["totp_secret"], code, u.get("totp_last") or 0)
    how = " · two-step"
    if step is not None:
        db.update("users", u["id"], totp_last=step)
    else:
        left = mfa.use_recovery_code(code, json.loads(u.get("totp_recovery") or "[]"))
        if left is None:
            auth.record_failure(key, ip)
            raise HTTPError(401, WRONG_CODE)
        db.update("users", u["id"], totp_recovery=json.dumps(left))
        db.audit(u["id"], "mfa_recovery_used", "user", u["id"], f"{len(left)} left")
        how = " · recovery code"
    auth.clear_failures(key, ip)
    return _session(request, u["id"], ip, how)


@api("any")
async def logout(request, user):
    """End this session on the server (the token stops working now, not in TOKEN_HOURS)."""
    if (await body(request)).get("everywhere"):
        if is_demo_account(user):
            raise HTTPError(403, "Demo accounts are shared by every visitor — signing out ends only your own session.")
        auth.end_all_sessions(user["id"])
        db.audit(user["id"], "logout_all", "user", user["id"])
    else:
        auth.revoke(bearer(request))
    return clear_session(JSONResponse({"ok": True}))


is_demo_account = auth.is_demo_account


@api("any")
async def change_password(request, user):
    b = await body(request)
    if is_demo_account(user):
        raise HTTPError(403, "Demo accounts keep the shared demo password.")
    row = db.q1("SELECT pw_hash FROM users WHERE id=?", user["id"])
    if not await run_in_threadpool(auth.check_pw, b.get("current") or "", row["pw_hash"]):
        raise HTTPError(400, "Your current password is wrong.")
    problem = auth.password_problem(b.get("new") or "")
    if problem:
        raise HTTPError(400, problem)
    if b.get("new") == b.get("current"):
        raise HTTPError(400, "Choose a password you have not used here before.")
    db.update("users", user["id"], pw_hash=await run_in_threadpool(auth.hash_pw, b["new"]), pw_changed_at=db.now_s())
    auth.end_all_sessions(user["id"])             # other devices are signed out; this one gets a fresh token
    db.audit(user["id"], "password", "user", user["id"])
    u = auth.load_user(user["id"])
    token = auth.make_token(u["id"], u["tv"])
    return set_session(JSONResponse({"token": token, "user": auth.public_user(u)}), request, token)


# ---------------- two-step sign-in: set up, recovery codes, switch off ----------------
def _no_demo_2fa(user):
    if is_demo_account(user):
        raise HTTPError(403, "Demo accounts are shared by every visitor — two-step sign-in is for your own account.")


@api("any")
async def mfa_status(request, user):
    row = db.q1("SELECT totp_enabled, totp_recovery FROM users WHERE id=?", user["id"])
    return {"enabled": bool(row["totp_enabled"]), "recovery_left": len(json.loads(row["totp_recovery"] or "[]")),
            "required": user["role"] in config.REQUIRE_2FA, "demo_account": is_demo_account(user)}


@api("any")
async def mfa_setup(request, user):
    """A new secret, kept as pending until the first code proves the app has it."""
    _no_demo_2fa(user)
    secret = mfa.new_secret()
    db.update("users", user["id"], totp_pending=secret)
    uri = mfa.otpauth_uri(secret, user["email"], config.MFA_ISSUER)
    svg = mfa.qr_svg(uri)
    return {"secret": " ".join(secret[i:i + 4] for i in range(0, len(secret), 4)), "uri": uri,
            "qr": "data:image/svg+xml;base64," + base64.b64encode(svg.encode()).decode()}


@api("any")
async def mfa_enable(request, user):
    _no_demo_2fa(user)
    b = await body(request)
    row = db.q1("SELECT totp_pending FROM users WHERE id=?", user["id"])
    if not row["totp_pending"]:
        raise HTTPError(400, "Start the set-up again.")
    step = mfa.verify(row["totp_pending"], b.get("code"))
    if step is None:
        raise HTTPError(400, "That code is not right. Check that the phone's time is set automatically and try the newest code.")
    shown, stored = mfa.new_recovery_codes()
    db.update("users", user["id"], totp_secret=row["totp_pending"], totp_pending=None, totp_enabled=1, totp_last=step,
              totp_recovery=json.dumps(stored))
    db.audit(user["id"], "mfa_on", "user", user["id"])
    return {"recovery_codes": shown}


async def _confirm_password(request, user):
    b = await body(request)
    row = db.q1("SELECT pw_hash FROM users WHERE id=?", user["id"])
    if not await run_in_threadpool(auth.check_pw, b.get("password") or "", row["pw_hash"]):
        raise HTTPError(400, "Your current password is wrong.")
    return b


@api("any")
async def mfa_recovery(request, user):
    """Ten new recovery codes (the old ones stop working)."""
    _no_demo_2fa(user)
    await _confirm_password(request, user)
    if not db.val("SELECT totp_enabled FROM users WHERE id=?", user["id"]):
        raise HTTPError(400, "Two-step sign-in is not on.")
    shown, stored = mfa.new_recovery_codes()
    db.update("users", user["id"], totp_recovery=json.dumps(stored))
    db.audit(user["id"], "mfa_recovery_new", "user", user["id"])
    return {"recovery_codes": shown}


@api("any")
async def mfa_disable(request, user):
    _no_demo_2fa(user)
    if user["role"] in config.REQUIRE_2FA:
        raise HTTPError(400, "Your role must use two-step sign-in. Ask an Admin to reset it if you lost your phone.")
    await _confirm_password(request, user)
    db.update("users", user["id"], totp_secret=None, totp_pending=None, totp_enabled=0, totp_recovery=None, totp_last=0)
    db.audit(user["id"], "mfa_off", "user", user["id"])
    return {"ok": True}


@api("any")
async def me(request, user):
    b = {"approvals": (db.val("SELECT COUNT(*) FROM approvals WHERE approver_id=? AND decision IS NULL", user["id"]) or 0)
                      + (db.val("SELECT COUNT(*) FROM trip_requests WHERE approver_id=? AND status='submitted'", user["id"]) or 0),
         "answers": db.val("SELECT COUNT(*) FROM tickets WHERE user_id=? AND status='answered' AND seen=0", user["id"]) or 0,
         "decisions": db.val("SELECT COUNT(*) FROM reports WHERE user_id=? AND seen=0", user["id"]) or 0,
         "inbox": db.val("SELECT COUNT(*) FROM expenses WHERE user_id=? AND report_id IS NULL", user["id"]) or 0,
         "tickets": db.val("SELECT COUNT(*) FROM tickets WHERE status='open'") or 0 if user["role"] == "admin" else 0,
         "review": db.val("SELECT COUNT(*) FROM questions WHERE review IS NULL AND provider!='pilot'") or 0 if user["role"] == "admin" else 0}
    if user.get("lang") != i18n.lang():                       # e-mails go out in the language the person uses
        db.update("users", user["id"], lang=i18n.lang())
    from . import servicedesk                                 # general-affairs requests: approvals, the Admin desk, answers
    sr = servicedesk.badges(user)
    b["approvals"] += sr["request_approvals"]
    b["answers"] += sr["request_updates"]
    b["tickets"] += sr.get("desk_requests", 0)
    b["desk_requests"] = sr.get("desk_requests", 0)
    b["notifications"] = notify.unread(user["id"])
    if user["role"] in auth.PAY:
        b["payments"] = (db.val("SELECT COUNT(*) FROM reports WHERE status='approved'") or 0) + (db.val("SELECT COUNT(*) FROM reports WHERE advance_status='requested'") or 0)
    st = ai.status()
    delegate = db.q1("SELECT id, name FROM users WHERE id=?", user["delegate_id"]) if user.get("delegate_id") else None
    return {"user": {**auth.public_user(user), "demo_account": is_demo_account(user), "privacy_required": privacy.needs_ack(user),
                     "mfa_setup_required": auth.must_set_up_2fa(user),
                     "delegate": delegate}, "badges": b, "ai": {"active": st["active"], "label": st["label"]}}


@api("any")
async def set_away(request, user):
    """§3.3: register a delegate while away (same job level or higher), or end the absence."""
    b = await body(request)
    try:
        n = services.set_away(user, b.get("delegate_id"), b.get("until")) if b.get("delegate_id") else services.clear_away(user)
    except ValueError as e:
        raise HTTPError(400, str(e))
    return {"moved": n}


@api("any")
async def delegates(request, user):
    rank = services.RANK.get(user["role"], 0)
    return [u for u in db.q("""SELECT u.id, u.name, u.role, u.title, d.name AS department FROM users u LEFT JOIN departments d ON d.id=u.department_id
                               WHERE u.active=1 AND u.id!=? ORDER BY u.name""", user["id"]) if services.RANK.get(u["role"], 0) >= rank]


@api("any")
async def my_data(request, user):
    db.audit(user["id"], "export_my_data", "user", user["id"])
    data = json.dumps(privacy.my_data(user["id"]), ensure_ascii=False, indent=1, default=str)
    return Response(data.encode("utf-8"), media_type="application/json",
                    headers={"Content-Disposition": f'attachment; filename="infraflow-my-data-{db.today().isoformat()}.json"', "Cache-Control": "no-store"})


@api()
async def privacy_notice(request, user):
    return privacy.notice(i18n.lang())


@api("any")
async def privacy_ack(request, user):
    db.update("users", user["id"], privacy_ack=config.PRIVACY_VERSION)
    db.audit(user["id"], "privacy_ack", "user", user["id"], config.PRIVACY_VERSION)
    return {"ok": True}


@api("any")
async def notifications(request, user):
    return {"items": notify.mine(user["id"]), "unread": notify.unread(user["id"])}


@api("any")
async def notifications_read(request, user):
    notify.mark_read(user["id"])
    return {"ok": True}


@api("any")
async def home(request, user):
    reports = [services.report_out(r, user) for r in db.q("SELECT * FROM reports WHERE user_id=? ORDER BY id DESC LIMIT 5", user["id"])]
    answers = db.q("SELECT id, subject, status, answered_at, seen FROM tickets WHERE user_id=? ORDER BY id DESC LIMIT 4", user["id"])
    recent = db.q("SELECT id, text, found, created_at FROM questions WHERE user_id=? ORDER BY id DESC LIMIT 4", user["id"])
    pay = next((r for r in reports if r.get("payment_date") and not r.get("paid")), None)
    return {"reports": reports, "tickets": answers, "questions": recent, "next_payment": pay,
            "inbox": db.val("SELECT COUNT(*) FROM expenses WHERE user_id=? AND report_id IS NULL", user["id"]) or 0}


async def health(request):
    """Liveness for load balancers; with ?detail=1 and X-Health-Token: HEALTH_TOKEN, every health check (uptime monitors)."""
    import hmac
    from starlette.concurrency import run_in_threadpool
    from .. import health as hc
    if tenancy.multi() and tenancy.current() is tenancy.CONTROL:     # the main domain or a bare address: the installation itself
        from .. import control
        n = await run_in_threadpool(lambda: len(control.tenants()))
        return JSONResponse({"ok": True, "version": config.VERSION, "tenancy": "multi", "companies": n})
    out = {"ok": True, "version": config.VERSION, "schema": db.version(), "ai": ai.active()}
    if request.query_params.get("detail") and config.HEALTH_TOKEN and \
            hmac.compare_digest(request.headers.get("x-health-token", ""), config.HEALTH_TOKEN):
        items = await run_in_threadpool(hc.checks)
        out.update(ok=all(i["ok"] for i in items), checks=[{"check": i["key"], "ok": i["ok"], "text": i["text"].format(**i["vars"])} for i in items])
        from .. import shared, watchdog
        out["worker"] = {"pid": os.getpid(), "workers": config.WORKERS, "shared_state": shared.backend(), **watchdog.status()}
        return JSONResponse(out, status_code=200 if out["ok"] else 503)
    return JSONResponse(out)


routes = [
    R("/api/health", health),
    R("/api/config", get_config),
    R("/api/auth/login", login, ["POST"]),
    R("/api/auth/sso/start", sso_start),
    R("/api/auth/sso/callback", sso_callback),
    R("/api/auth/saml/acs", saml_acs, ["POST"]),
    R("/api/auth/saml/metadata", saml_metadata),
    R("/api/auth/mfa", login_mfa, ["POST"]),
    R("/api/auth/2fa", mfa_status),
    R("/api/auth/2fa/setup", mfa_setup, ["POST"]),
    R("/api/auth/2fa/enable", mfa_enable, ["POST"]),
    R("/api/auth/2fa/recovery", mfa_recovery, ["POST"]),
    R("/api/auth/2fa/disable", mfa_disable, ["POST"]),
    R("/api/auth/logout", logout, ["POST"]),
    R("/api/auth/password", change_password, ["POST"]),
    R("/api/me", me),
    R("/api/me/away", set_away, ["POST"]),
    R("/api/me/delegates", delegates),
    R("/api/me/data", my_data),
    R("/api/me/privacy", privacy_ack, ["POST"]),
    R("/api/privacy", privacy_notice),
    R("/api/notifications", notifications),
    R("/api/notifications/read", notifications_read, ["POST"]),
    R("/api/home", home),
]
