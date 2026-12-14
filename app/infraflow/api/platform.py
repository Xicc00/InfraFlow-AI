"""Several companies on one installation (TENANCY=multi): sign-up on the main domain, paying from Plan & billing,
the payment providers' callbacks, and the operator's API.

On the main domain (BASE_DOMAIN): /api/signup, /api/signup/check, /api/billing/stripe/webhook, /api/platform/*.
On a company's subdomain (admins): /api/billing, /api/billing/toss/*, /api/billing/stripe/checkout|portal.
"""
import hmac
import html
import secrets

from starlette.concurrency import run_in_threadpool
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse

from .. import auth, billing, config, control, db, shared, tenancy
from .common import HTTPError, api, bearer, body, client_ip, R

SIGNUP_ERRORS = {
    "invalid": "Use 3 to 30 lowercase letters, digits or hyphens, starting with a letter.",
    "reserved": "This address is reserved. Choose another one.",
    "taken": "This address is already taken.",
    "name": "Enter the company name.",
    "email": "Enter a valid email address.",
    "plan": "Unknown plan or status.",
}
BILLING_ERRORS = {
    "not_configured": "This payment method is not set up on the server.",
    "plan": "Choose the Department Plan or the Company Package.",
    "departments": "The Department Plan covers 1 to 9 departments; from 10, choose the Company Package.",
    "declined": "The card payment was declined.",
    "unreachable": "The payment service could not be reached. Try again in a moment.",
    "stripe": "Stripe refused the request.",
    "no_customer": "There is no Stripe subscription to manage yet.",
    "customer": "This card registration belongs to another company.",
}


def _multi_only():
    if not tenancy.multi():
        raise HTTPError(404, "Not found.")


def _root_only():
    _multi_only()
    if tenancy.current() is not tenancy.CONTROL:
        raise HTTPError(404, "Not found.")


def _in_tenant() -> bool:
    t = tenancy.current()
    return tenancy.multi() and bool(t.slug) and not t.slug.startswith("@")


def _tenant_only():
    if not _in_tenant():
        raise HTTPError(404, "Not found.")
    return tenancy.current()


NOT_FOUND = lambda: JSONResponse({"error": "Not found."}, 404)   # noqa: E731


def _billing_error(e: billing.BillingError):
    msg = BILLING_ERRORS.get(e.code, "The payment could not be completed.")
    return HTTPError(402 if e.code == "declined" else 400 if e.code in ("plan", "departments", "customer", "no_customer") else 503,
                     msg, detail=e.msg if e.msg != e.code else "", code=e.code)


# ================================================================== sign-up (the main domain)
def signup_config() -> dict:
    """What the web app shows on the main domain instead of a sign-in form."""
    return {"site": "signup", "company": "InfraFlow AI", "version": config.VERSION, "base_domain": config.BASE_DOMAIN,
            "signup": {"open": bool(config.SIGNUP_OPEN or config.SIGNUP_CODE), "code": bool(config.SIGNUP_CODE), "trial_days": config.TRIAL_DAYS},
            "assistant": "simple", "demo_mode": False, "demo_accounts": [], "sso": {"enabled": False}}


@api()
async def signup_check(request, user):
    _root_only()
    why = await run_in_threadpool(control.check_slug, request.query_params.get("slug", ""))
    return {"ok": not why, "reason": why, "message": SIGNUP_ERRORS.get(why, "") if why else ""}


@api()
async def signup(request, user):
    _root_only()
    b = await body(request)
    if not (config.SIGNUP_OPEN or config.SIGNUP_CODE):
        raise HTTPError(403, "Sign-up is closed. Contact us for an account.")
    if config.SIGNUP_CODE and not hmac.compare_digest((b.get("code") or "").strip(), config.SIGNUP_CODE):
        raise HTTPError(403, "The invitation code is not right.")
    wait = shared.window(f"signup:{client_ip(request)}", 20, 3600)         # attempts per address and hour
    if wait:
        raise HTTPError(429, "Too many sign-ups from this address. Try again later.", retry_after=wait)
    try:
        row = await run_in_threadpool(control.create, b.get("slug"), b.get("company"), b.get("email"), b.get("name"),
                                      b.get("password") or "", (b.get("lang") or "en")[:2])
    except control.TenantError as e:
        if e.code == "password":
            raise HTTPError(400, str(e)) from e
        raise HTTPError(409 if e.code == "taken" else 400, SIGNUP_ERRORS.get(e.code, "The company could not be created."), field=e.code) from e
    return {"slug": row["slug"], "url": tenancy.url_for(row["slug"]), "trial_ends": row["trial_ends"]}


# ================================================================== paying (a company's subdomain, admins)
def _row(t):
    row = control.record(t.slug, fresh=True)
    if not row:
        raise HTTPError(404, "Not found.")
    return row


@api(*auth.BILLING)
async def billing_status(request, user):
    t = _tenant_only()
    row = await run_in_threadpool(_row, t)
    provs = billing.providers()
    prices = {"department": billing.price("department", 1), "company": billing.price("company", 10)}
    return {"status": row["status"], "state": control.effective(row), "plan": row["plan"], "departments": row["departments"],
            "trial_ends": row["trial_ends"], "paid_until": row["paid_until"], "provider": row["billing_provider"],
            "providers": provs, "prices": prices, "vat_percent": config.BILLING_VAT_PERCENT, "grace_days": config.BILLING_GRACE_DAYS,
            "portal": row["billing_provider"] == "stripe" and (row["billing_customer"] or "").startswith("cus_"),
            "card_on_file": row["billing_provider"] == "toss" and bool(await run_in_threadpool(control.billing_key, t.slug)),
            "ends": control.ends(row), "events": await run_in_threadpool(control.events, t.slug, 12, True)}


@api(*auth.BILLING)
async def toss_start(request, user):
    t = _tenant_only()
    b = await body(request)
    try:
        out = await run_in_threadpool(billing.toss_start, _row(t), b.get("plan"), b.get("departments"))
    except billing.BillingError as e:
        raise _billing_error(e) from e
    db.audit(user["id"], "billing_start", "plan", None, f"Toss card registration for {out['plan']} × {out['departments']}")
    return {"page": "/api/billing/toss/page", "price": out["price"], "plan": out["plan"], "departments": out["departments"]}


TOSS_PAGE = """<!doctype html><html lang="{lang}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>InfraFlow AI · {title}</title><style>body{{font:15px/1.5 system-ui,sans-serif;margin:0;display:grid;place-items:center;min-height:100vh;background:#f6f7f9;color:#1d2433}}
main{{max-width:420px;padding:28px;background:#fff;border-radius:14px;box-shadow:0 2px 12px #0001}}a{{color:#2557d6}}</style></head>
<body><main><h1 style="font-size:18px;margin:0 0 8px">{title}</h1><p>{text}</p><p><b>{amount}</b></p><p><a href="/#/plan">{back}</a></p></main>
<script nonce="{nonce}" src="{sdk}"></script>
<script nonce="{nonce}">
(function () {{
  var d = {data};
  try {{
    TossPayments(d.clientKey).payment({{ customerKey: d.customerKey }}).requestBillingAuth({{
      method: "CARD", successUrl: d.base + "/api/billing/toss/success", failUrl: d.base + "/api/billing/toss/fail",
      customerEmail: d.email || undefined, customerName: d.company }});
  }} catch (e) {{ location.href = "/#/plan?billing=fail"; }}
}})();
</script></body></html>"""
PAGE_TEXT = {
    "en": ("Register a card", "The card window of Toss Payments opens. After the card is registered, the first month is charged:",
           "Back to Plan & billing"),
    "ko": ("카드 등록", "토스페이먼츠 카드 등록 창이 열립니다. 카드를 등록하면 첫 달 요금이 결제됩니다:", "요금제 및 결제로 돌아가기"),
    "zh": ("登记银行卡", "将打开 Toss Payments 的银行卡登记窗口。登记完成后扣取首月费用：", "返回方案与付款"),
}


async def toss_page(request):
    """A small page of its own that loads the Toss SDK (the app's pages never load outside scripts)."""
    import json
    if not _in_tenant():
        return NOT_FOUND()
    data = auth.user_from_token(bearer(request)) if bearer(request) else None
    if not data or data["role"] not in auth.BILLING or "toss" not in billing.providers():     # the same people as /toss/start
        return RedirectResponse("/#/plan", 302)
    row = control.record(tenancy.current().slug, fresh=True)
    plan_key, n = billing._wanted(row)
    p = billing.price(plan_key, n)
    lang = (data.get("lang") or row["lang"] or "en")[:2]
    title, text, back = PAGE_TEXT.get(lang, PAGE_TEXT["en"])
    nonce = secrets.token_urlsafe(16)
    payload = {"clientKey": config.TOSS_CLIENT_KEY, "customerKey": row["billing_customer"], "base": tenancy.app_url(),
               "email": row["admin_email"], "company": row["name"]}
    page = TOSS_PAGE.format(lang=lang, title=html.escape(title), text=html.escape(text), back=html.escape(back), nonce=nonce,
                            sdk=html.escape(config.TOSS_SDK_URL), amount=f"₩{p['total']:,} (VAT {config.BILLING_VAT_PERCENT}% incl.)",
                            data=json.dumps(payload).replace("<", "\\u003c"))
    csp = (f"default-src 'self'; script-src 'nonce-{nonce}' https://js.tosspayments.com https://*.tosspayments.com; "
           "connect-src 'self' https://*.tosspayments.com https://*.toss.im; frame-src https://*.tosspayments.com https://*.toss.im; "
           "img-src 'self' data: https:; style-src 'self' 'unsafe-inline'; base-uri 'none'; form-action 'self' https://*.tosspayments.com; "
           "object-src 'none'; frame-ancestors 'none'")
    return HTMLResponse(page, headers={"content-security-policy": csp, "cache-control": "no-store"})


async def toss_success(request):
    """Toss sends the browser back here (a cross-site navigation: no session cookie arrives). The customer key is this
    company's own random key, so the card is registered only for the company that opened the card window."""
    _tenant_only()
    t = tenancy.current()
    q = request.query_params
    row = control.record(t.slug, fresh=True)
    if not row:
        return NOT_FOUND()
    try:
        res = await run_in_threadpool(billing.toss_success, row, q.get("authKey", ""), q.get("customerKey", ""))
    except billing.BillingError as e:
        return RedirectResponse(f"/#/plan?billing={'declined' if e.code == 'declined' else 'fail'}", 302)
    db.audit(None, "billing_paid", "plan", None, "Toss card registered" + (", first month charged" if res["charged"] else ""))
    return RedirectResponse("/#/plan?billing=ok", 302)


async def toss_fail(request):
    if not _in_tenant():
        return NOT_FOUND()
    return RedirectResponse("/#/plan?billing=fail", 302)


@api(*auth.BILLING)
async def stripe_checkout(request, user):
    t = _tenant_only()
    b = await body(request)
    try:
        url = await run_in_threadpool(billing.stripe_checkout, _row(t), b.get("plan"), b.get("departments"), tenancy.app_url())
    except billing.BillingError as e:
        raise _billing_error(e) from e
    db.audit(user["id"], "billing_start", "plan", None, f"Stripe checkout for {b.get('plan')} × {b.get('departments') or ''}".strip())
    return {"url": url}


@api(*auth.BILLING)
async def stripe_portal(request, user):
    t = _tenant_only()
    try:
        return {"url": await run_in_threadpool(billing.stripe_portal, _row(t), tenancy.app_url())}
    except billing.BillingError as e:
        raise _billing_error(e) from e


async def stripe_webhook(request):
    """Stripe → this server (the main domain). Signed with STRIPE_WEBHOOK_SECRET; each event applied once."""
    if not tenancy.multi() or tenancy.current() is not tenancy.CONTROL:
        return JSONResponse({"error": "Not found."}, 404)
    raw = await request.body()
    try:
        ev = billing.stripe_verify(raw, request.headers.get("stripe-signature", ""))
    except billing.BillingError as e:
        return JSONResponse({"error": e.code}, 400)
    done = await run_in_threadpool(billing.stripe_event, ev)
    return JSONResponse({"ok": True, "result": done})


# ================================================================== the operator's API (the main domain)
def _operator(request):
    _root_only()
    token = request.headers.get("authorization", "")[7:] if request.headers.get("authorization", "").startswith("Bearer ") else ""
    if not config.PLATFORM_TOKEN or len(config.PLATFORM_TOKEN) < 24 or not hmac.compare_digest(token, config.PLATFORM_TOKEN):
        raise HTTPError(401 if config.PLATFORM_TOKEN else 404, "Not found." if not config.PLATFORM_TOKEN else "Wrong platform token.")
    if shared.window(f"platform:{client_ip(request)}", 120):
        raise HTTPError(429, "Too many requests. Please slow down and try again in a minute.")


def _view(row, usage=False):
    out = {**row, "state": control.effective(row), "url": tenancy.url_for(row["slug"])}
    if usage:
        try:
            out["usage"] = control.usage(row["slug"])
        except Exception as e:  # noqa: BLE001 — one broken database must not hide the others
            out["usage"] = {"error": str(e)[:200]}
    return out


@api()
async def platform_tenants(request, user):
    _operator(request)
    if request.method == "POST":
        b = await body(request)
        try:
            row = await run_in_threadpool(lambda: control.create(
                b.get("slug"), b.get("name"), b.get("admin_email"), b.get("admin_name") or "", b.get("password") or "", b.get("lang") or "en",
                plan=b.get("plan") or "pilot", status=b.get("status") or "trial", trial_days=b.get("trial_days"),
                departments=b.get("departments"), seats=b.get("seats"), documents=b.get("documents"), paid_until=b.get("paid_until"),
                note=b.get("note") or ""))
        except control.TenantError as e:
            raise HTTPError(409 if e.code == "taken" else 400, str(e) if e.code == "password" else SIGNUP_ERRORS.get(e.code, e.code), field=e.code) from e
        return _view(row)
    usage = request.query_params.get("usage") == "1"
    rows = await run_in_threadpool(control.tenants)
    return {"tenants": [await run_in_threadpool(_view, r, usage) for r in rows]}


EDITABLE = {"name", "status", "plan", "departments", "seats", "documents", "trial_ends", "paid_until", "note", "admin_email"}


@api()
async def platform_tenant(request, user):
    _operator(request)
    slug = request.path_params["slug"]
    row = await run_in_threadpool(control.record, slug, True)
    if not row:
        raise HTTPError(404, "Not found.")
    if request.method == "PATCH":
        b = await body(request)
        cols = {k: v for k, v in b.items() if k in EDITABLE}
        from .. import plan
        if "status" in cols and cols["status"] not in control.STATUSES or "plan" in cols and cols["plan"] not in plan.PLANS:
            raise HTTPError(400, SIGNUP_ERRORS["plan"])
        for k in ("trial_ends", "paid_until"):
            if cols.get(k):
                try:
                    __import__("datetime").date.fromisoformat(cols[k])
                except ValueError as e:
                    raise HTTPError(400, "Use dates as YYYY-MM-DD.") from e
        if cols:
            row = await run_in_threadpool(lambda: control.update(slug, **cols))
            control.event(slug, "platform", f"platform-{secrets.token_hex(8)}", "change", status=",".join(sorted(cols)), detail=cols)
    out = await run_in_threadpool(_view, row, True)
    out["events"] = await run_in_threadpool(control.events, slug, 30)
    return out


async def tls_allowed(request):
    """Caddy asks before it gets a certificate for a new subdomain (on-demand TLS, deploy/Caddyfile.multi): only the main
    domain and the addresses of registered companies get one, so nobody can make the server request certificates at will."""
    if not tenancy.multi():
        return NOT_FOUND()
    name = (request.query_params.get("domain") or "").strip().lower().rstrip(".")
    slug = tenancy.slug_from_host(name)
    ok = slug == "" or (bool(slug) and await run_in_threadpool(control.record, slug) is not None)
    return JSONResponse({"ok": ok}, 200 if ok else 404)


routes = [
    R("/api/tls/allowed", tls_allowed),
    R("/api/signup", signup, ["POST"]),
    R("/api/signup/check", signup_check),
    R("/api/billing", billing_status),
    R("/api/billing/toss/start", toss_start, ["POST"]),
    R("/api/billing/toss/page", toss_page),
    R("/api/billing/toss/success", toss_success),
    R("/api/billing/toss/fail", toss_fail),
    R("/api/billing/stripe/checkout", stripe_checkout, ["POST"]),
    R("/api/billing/stripe/portal", stripe_portal, ["POST"]),
    R("/api/billing/stripe/webhook", stripe_webhook, ["POST"]),
    R("/api/platform/tenants", platform_tenants, ["GET", "POST"]),
    R("/api/platform/tenants/{slug}", platform_tenant, ["GET", "PATCH"]),
]
