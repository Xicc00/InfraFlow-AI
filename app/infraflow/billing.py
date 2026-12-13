"""Paying for the service (TENANCY=multi): Toss Payments card billing (자동결제) or Stripe subscriptions.

Toss — Korean cards, monthly charges made by this server:
  1. The admin opens /api/billing/toss/page; Toss's own window registers the card (TOSS_CLIENT_KEY, the Toss SDK).
  2. Toss sends the browser back to /api/billing/toss/success with an authKey; this server exchanges it for a billing key
     (POST /v1/billing/authorizations/issue, Basic auth with TOSS_SECRET_KEY) and charges the first month
     (POST /v1/billing/{billingKey}). The billing key is kept encrypted in the control database.
  3. The daily billing job charges the next month when the paid period ends. A failed charge → past_due (everything
     still works); still unpaid after BILLING_GRACE_DAYS → suspended (sign-in, data export and payment only).
  Amounts are the plan price plus VAT (BILLING_VAT_PERCENT); Toss issues the card receipt.

Stripe — cards worldwide, Stripe charges and retries:
  /api/billing/stripe/checkout opens a Stripe Checkout page for a subscription (STRIPE_PRICE_DEPARTMENT × departments,
  or STRIPE_PRICE_COMPANY); Stripe's webhook (/api/billing/stripe/webhook, signed with STRIPE_WEBHOOK_SECRET) tells this
  server when an invoice is paid or fails, and /api/billing/stripe/portal opens Stripe's page to change the card or cancel.

Invoices paid by bank transfer: the operator sets paid_until with the platform API (api/platform.py).
"""
import base64
import calendar
import datetime as dt
import hashlib
import hmac
import json
import logging
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request

from . import config, control, db, plan

log = logging.getLogger("infraflow.billing")


class BillingError(Exception):
    def __init__(self, code: str, msg: str = ""):
        super().__init__(msg or code)
        self.code, self.msg = code, msg


def providers() -> list:
    out = []
    if config.TOSS_CLIENT_KEY and config.TOSS_SECRET_KEY:
        out.append("toss")
    if config.STRIPE_SECRET_KEY and (config.STRIPE_PRICE_DEPARTMENT or config.STRIPE_PRICE_COMPANY):
        out.append("stripe")
    return out


def add_month(day: dt.date, months: int = 1) -> dt.date:
    m = day.month - 1 + months
    y, m = day.year + m // 12, m % 12 + 1
    return dt.date(y, m, min(day.day, calendar.monthrange(y, m)[1]))


def price(plan_key: str, departments: int) -> dict:
    """What one month costs on a plan, before and after VAT (the Company Package's yearly price spread over 12 months)."""
    p = plan.PLANS.get(plan_key) or {}
    if plan_key == "department":
        base = p["price_month_krw_per_department"] * max(1, departments)
    elif plan_key == "company":
        base = p["price_year_krw"] // 12
    else:
        raise BillingError("plan")
    vat = base * config.BILLING_VAT_PERCENT // 100
    return {"base": base, "vat": vat, "total": base + vat, "currency": "KRW"}


def choose(plan_key: str, departments) -> tuple:
    if plan_key not in ("department", "company"):
        raise BillingError("plan")
    try:
        n = 1 if departments in (None, "") else int(departments)
    except (TypeError, ValueError) as e:
        raise BillingError("departments") from e
    if plan_key == "department" and not 1 <= n <= 9:
        raise BillingError("departments")
    return plan_key, (n if plan_key == "department" else plan.PLANS["company"]["departments"])


def _http(method, url, headers, data=None, timeout=20):
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            body = json.loads(e.read() or b"{}")
        except ValueError:
            body = {}
        return e.code, body
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise BillingError("unreachable", str(e)[:200]) from e


# ================================================================== Toss Payments
def _toss_headers(idempotency=None):
    h = {"Authorization": "Basic " + base64.b64encode(f"{config.TOSS_SECRET_KEY}:".encode()).decode(),
         "Content-Type": "application/json"}
    if idempotency:
        h["Idempotency-Key"] = idempotency[:300]
    return h


def toss_issue(auth_key: str, customer_key: str) -> dict:
    """authKey from the card window → {billingKey, card…}."""
    code, body = _http("POST", f"{config.TOSS_API_URL.rstrip('/')}/v1/billing/authorizations/issue", _toss_headers(),
                       json.dumps({"authKey": auth_key, "customerKey": customer_key}).encode())
    if code != 200 or not body.get("billingKey"):
        raise BillingError("declined", body.get("message") or f"HTTP {code}")
    return body


def toss_charge(row: dict, billing_key: str, plan_key: str, departments: int, start: dt.date) -> dict:
    """Charge one month; returns the payment (status DONE) or raises BillingError with Toss's message."""
    p = price(plan_key, departments)
    order = f"if-{row['slug']}-{start:%Y%m%d}-{secrets.token_hex(4)}"[:64]
    name = (f"InfraFlow AI {plan.PLANS[plan_key]['name']}" + (f" × {departments}" if plan_key == "department" else "") +
            f" ({start:%Y-%m})")[:100]
    data = {"customerKey": row["billing_customer"], "amount": p["total"], "orderId": order, "orderName": name,
            "customerEmail": row["admin_email"] or None, "customerName": row["name"][:100], "taxFreeAmount": 0}
    code, body = _http("POST", f"{config.TOSS_API_URL.rstrip('/')}/v1/billing/{urllib.parse.quote(billing_key, safe='')}",
                       _toss_headers(idempotency=order), json.dumps(data).encode(), timeout=40)
    control.event(row["slug"], "toss", body.get("paymentKey") or order, "charge", p["total"], "KRW",
                  body.get("status") or f"HTTP {code}", {"orderId": order, "orderName": name, "message": body.get("message"),
                                                         "receipt": (body.get("receipt") or {}).get("url")})
    if code != 200 or body.get("status") != "DONE":
        raise BillingError("declined", body.get("message") or f"HTTP {code}")
    return body


def toss_start(row: dict, plan_key: str, departments) -> dict:
    """What the card window needs (the client key is public; the customer key is this company's, random)."""
    if "toss" not in providers():
        raise BillingError("not_configured")
    plan_key, n = choose(plan_key, departments)
    control.update(row["slug"], note=json.dumps({"want": {"plan": plan_key, "departments": n}}))
    return {"clientKey": config.TOSS_CLIENT_KEY, "customerKey": row["billing_customer"], "plan": plan_key, "departments": n,
            "price": price(plan_key, n), "sdk": config.TOSS_SDK_URL}


def _wanted(row):
    try:
        w = json.loads(row.get("note") or "{}").get("want") or {}
    except ValueError:
        w = {}
    return w.get("plan") or (row["plan"] if row["plan"] in ("department", "company") else "department"), int(w.get("departments") or row["departments"] or 1)


def toss_success(row: dict, auth_key: str, customer_key: str) -> dict:
    """The card is registered: keep the billing key and take the first month."""
    if not hmac.compare_digest(customer_key or "", row["billing_customer"] or ""):
        raise BillingError("customer")
    issued = toss_issue(auth_key, customer_key)
    plan_key, n = _wanted(row)
    today = control.today()
    start = today
    paid = row["paid_until"] and dt.date.fromisoformat(row["paid_until"])
    if row["status"] == "active" and paid and paid >= today:            # changing the card or plan: the next charge as planned
        control.update(row["slug"], billing_provider="toss", billing_key=issued["billingKey"], plan=plan_key, departments=n,
                       failed_charges=0, note="")
        return {"charged": False}
    toss_charge(row, issued["billingKey"], plan_key, n, start)
    control.update(row["slug"], billing_provider="toss", billing_key=issued["billingKey"], plan=plan_key, departments=n, status="active",
                   paid_until=(add_month(start) - dt.timedelta(days=1)).isoformat(), trial_ends=None, failed_charges=0,
                   last_charge_at=db.now_s(), note="")
    return {"charged": True}


# ================================================================== Stripe
def _stripe(method, path, fields=None):
    data = urllib.parse.urlencode(fields or {}).encode() if fields is not None else None
    code, body = _http(method, f"{config.STRIPE_API_URL.rstrip('/')}{path}",
                       {"Authorization": f"Bearer {config.STRIPE_SECRET_KEY}", "Content-Type": "application/x-www-form-urlencoded",
                        "Stripe-Version": "2024-06-20"}, data)
    if code >= 300:
        raise BillingError("stripe", (body.get("error") or {}).get("message") or f"HTTP {code}")
    return body


def stripe_checkout(row: dict, plan_key: str, departments, base_url: str) -> str:
    if "stripe" not in providers():
        raise BillingError("not_configured")
    plan_key, n = choose(plan_key, departments)
    price_id = config.STRIPE_PRICE_DEPARTMENT if plan_key == "department" else config.STRIPE_PRICE_COMPANY
    if not price_id:
        raise BillingError("not_configured")
    fields = {"mode": "subscription", "line_items[0][price]": price_id, "line_items[0][quantity]": n if plan_key == "department" else 1,
              "success_url": f"{base_url}/#/settings?billing=ok", "cancel_url": f"{base_url}/#/settings?billing=cancel",
              "client_reference_id": row["slug"], "metadata[slug]": row["slug"], "metadata[plan]": plan_key, "metadata[departments]": n,
              "subscription_data[metadata][slug]": row["slug"], "subscription_data[metadata][plan]": plan_key,
              "subscription_data[metadata][departments]": n}
    if row["billing_provider"] == "stripe" and (row["billing_customer"] or "").startswith("cus_"):
        fields["customer"] = row["billing_customer"]
    elif row["admin_email"]:
        fields["customer_email"] = row["admin_email"]
    return _stripe("POST", "/v1/checkout/sessions", fields)["url"]


def stripe_portal(row: dict, base_url: str) -> str:
    if row["billing_provider"] != "stripe" or not (row["billing_customer"] or "").startswith("cus_"):
        raise BillingError("no_customer")
    return _stripe("POST", "/v1/billing_portal/sessions", {"customer": row["billing_customer"], "return_url": f"{base_url}/#/settings"})["url"]


def stripe_verify(payload: bytes, header: str, secret: str = None, tolerance: int = 300, now=None) -> dict:
    """Check Stripe-Signature (t=…,v1=… — HMAC-SHA256 of "t.payload" with the endpoint secret) and return the event."""
    secret = secret or config.STRIPE_WEBHOOK_SECRET
    if not secret:
        raise BillingError("not_configured")
    parts = {}
    for item in (header or "").split(","):
        k, _, v = item.strip().partition("=")
        parts.setdefault(k, []).append(v)
    try:
        ts = int((parts.get("t") or ["0"])[0])
    except ValueError:
        ts = 0
    if not ts or abs((now or time.time()) - ts) > tolerance:
        raise BillingError("signature")
    want = hmac.new(secret.encode(), f"{ts}.".encode() + payload, hashlib.sha256).hexdigest()
    if not any(hmac.compare_digest(want, v) for v in parts.get("v1", [])):
        raise BillingError("signature")
    try:
        return json.loads(payload)
    except ValueError as e:
        raise BillingError("payload") from e


def _meta_slug(obj) -> str:
    for m in (obj.get("metadata"), (obj.get("subscription_details") or {}).get("metadata"),
              ((obj.get("parent") or {}).get("subscription_details") or {}).get("metadata")):
        if m and m.get("slug"):
            return m["slug"]
    for line in ((obj.get("lines") or {}).get("data") or []):
        if (line.get("metadata") or {}).get("slug"):
            return line["metadata"]["slug"]
    return obj.get("client_reference_id") or ""


def _row_for(obj):
    slug = _meta_slug(obj)
    row = control.record(slug, fresh=True) if slug else None
    if not row and obj.get("customer"):
        row = control.by_customer("stripe", obj["customer"])
    return row


def stripe_event(ev: dict) -> str:
    """Apply one webhook event; returns what was done (for the log). Each event id is applied once."""
    obj = (ev.get("data") or {}).get("object") or {}
    kind = ev.get("type", "")
    row = _row_for(obj)
    if not row:
        return "ignored: no company"
    if not control.event(row["slug"], "stripe", ev.get("id") or secrets.token_hex(8), kind, obj.get("amount_paid") or obj.get("amount_total"),
                         (obj.get("currency") or "").upper() or None, obj.get("status") or "", {"object": obj.get("id")}):
        return "duplicate"
    meta = obj.get("metadata") or {}
    if kind == "checkout.session.completed":
        p = meta.get("plan") if meta.get("plan") in ("department", "company") else row["plan"]
        control.update(row["slug"], billing_provider="stripe", billing_customer=obj.get("customer") or row["billing_customer"],
                       billing_subscription=obj.get("subscription") or row["billing_subscription"], plan=p,
                       departments=int(meta.get("departments") or row["departments"] or 1), status="active", trial_ends=None,
                       paid_until=row["paid_until"] or add_month(control.today()).isoformat(), failed_charges=0)
        return "subscribed"
    if kind in ("invoice.paid", "invoice.payment_succeeded"):
        ends = [ln.get("period", {}).get("end") for ln in ((obj.get("lines") or {}).get("data") or []) if ln.get("period")]
        end = max([e for e in ends if e] or [obj.get("period_end") or 0])
        until = dt.datetime.fromtimestamp(end, dt.timezone.utc).date().isoformat() if end else add_month(control.today()).isoformat()
        control.update(row["slug"], status="active", paid_until=max(until, row["paid_until"] or ""), trial_ends=None, failed_charges=0,
                       last_charge_at=db.now_s(), billing_provider="stripe",
                       billing_customer=obj.get("customer") or row["billing_customer"])
        return "paid"
    if kind == "invoice.payment_failed":
        control.update(row["slug"], status="past_due", failed_charges=(row["failed_charges"] or 0) + 1)
        return "failed"
    if kind == "customer.subscription.deleted":
        control.update(row["slug"], billing_subscription=None)           # the paid period runs out; then the grace days, then suspended
        return "subscription ended"
    return "recorded"


# ================================================================== the daily job
def daily() -> dict:
    """Once a day, for every company: take the next Toss charge when the paid period ended, mark past_due, suspend after
    the grace days. Stripe charges by itself (its webhook moves paid_until); invoiced companies only get the dates checked."""
    today = control.today()
    done = {"charged": 0, "failed": 0, "past_due": 0, "suspended": 0}
    for row in control.tenants(("trial", "active", "past_due")):
        try:
            end = control.ends(row)
            end_d = dt.date.fromisoformat(end) if end else None
            if row["billing_provider"] == "toss" and row["status"] != "trial" and end_d and end_d < today and (row["failed_charges"] or 0) < 4:
                key = control.billing_key(row["slug"])
                if key:
                    try:
                        toss_charge(row, key, row["plan"], int(row["departments"] or 1), end_d + dt.timedelta(days=1))
                        new_end = add_month(end_d + dt.timedelta(days=1)) - dt.timedelta(days=1)
                        control.update(row["slug"], status="active", paid_until=new_end.isoformat(), failed_charges=0,
                                       last_charge_at=db.now_s())
                        done["charged"] += 1
                        continue
                    except BillingError as e:
                        log.warning("charge for %s failed: %s", row["slug"], e)
                        row = control.update(row["slug"], failed_charges=(row["failed_charges"] or 0) + 1)
                        done["failed"] += 1
            eff = control.effective(row, today)
            if eff != row["status"] and eff in ("past_due", "suspended"):
                control.update(row["slug"], status=eff)
                done[eff] += 1
        except Exception:  # noqa: BLE001 — one company's problem must not stop the others
            log.exception("billing job: %s", row.get("slug"))
    return done
