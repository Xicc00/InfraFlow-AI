"""Several companies on one installation (v1.7, TENANCY=multi): sign-up, a database per company, sessions that only work
for their own company, plan limits from the subscription, Toss card billing and Stripe webhooks against fake payment
servers, the daily billing job, suspension, the operator API, and licence keys for private installations.

    cd app && python tests/tenancy_test.py
"""
import base64
import datetime as dt
import hashlib
import hmac
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

APP = pathlib.Path(__file__).resolve().parents[1]
PORT, FAKE = 8841, 8842
BASE = f"http://127.0.0.1:{PORT}"
DOMAIN = "example.test"
PLATFORM = "platform-token-0123456789abcdef"
WHSEC = "whsec_test_0123456789"
ENV = {**os.environ, "GEMINI_API_KEY": "", "ANTHROPIC_API_KEY": "", "OPENAI_BASE_URL": "", "EMBED_PROVIDER": "off", "AI_PROVIDER": "offline",
       "SECRET_KEY": "tenancy-test-secret-0123456789abcdef", "DEMO_MODE": "false", "SEED_DEMO": "false", "REQUIRE_2FA": "",
       "TENANCY": "multi", "BASE_DOMAIN": DOMAIN, "PUBLIC_PORT": str(PORT), "PLATFORM_TOKEN": PLATFORM, "TRIAL_DAYS": "21",
       "BILLING_GRACE_DAYS": "14", "TOSS_CLIENT_KEY": "test_ck_abc", "TOSS_SECRET_KEY": "test_sk_xyz",
       "TOSS_API_URL": f"http://127.0.0.1:{FAKE}", "STRIPE_SECRET_KEY": "sk_test_123", "STRIPE_WEBHOOK_SECRET": WHSEC,
       "STRIPE_PRICE_DEPARTMENT": "price_dept", "STRIPE_PRICE_COMPANY": "price_co", "STRIPE_API_URL": f"http://127.0.0.1:{FAKE}",
       "OIDC_ISSUER": "https://login.example.com", "OIDC_CLIENT_ID": "server-wide", "OIDC_CLIENT_SECRET": "x",
       "SLACK_BOT_TOKEN": "xoxb-1", "SLACK_SIGNING_SECRET": "s", "SLACK_API_URL": f"http://127.0.0.1:{FAKE}/slack-api", "SCHEDULER_DELAY": "2", "ALERT_DISK_FREE_PCT": "0",
       "BILLING_HOUR": "24",   # the test runs the billing job itself
       "BACKUPS": "false"}     # each company's first nightly backup would only slow the scheduler down here
PASSWORD = "Tenant-pass-2026!"
TODAY = dt.date.today()


# ---------------------------------------------------------------- fake Toss + Stripe
class Fake(BaseHTTPRequestHandler):
    calls, decline = [], {"on": False}

    def log_message(self, *a):
        pass

    def _send(self, code, data):
        raw = json.dumps(data).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):                                     # Slack's users.info for the per-company Slack check: nobody known
        self._send(200, {"ok": False, "error": "user_not_found"})

    def do_POST(self):
        raw = self.rfile.read(int(self.headers.get("content-length") or 0))
        auth = self.headers.get("authorization", "")
        if self.path.startswith("/v1/checkout/sessions") or self.path.startswith("/v1/billing_portal"):
            form = dict(urllib.parse.parse_qsl(raw.decode()))
            Fake.calls.append(("stripe", self.path, form, auth))
            if auth != "Bearer sk_test_123":
                return self._send(401, {"error": {"message": "bad key"}})
            return self._send(200, {"id": "cs_1", "url": "https://checkout.stripe.test/cs_1" if "checkout" in self.path else "https://billing.stripe.test/p"})
        body = json.loads(raw or b"{}")
        Fake.calls.append(("toss", self.path, body, auth, self.headers.get("idempotency-key")))
        if auth != "Basic " + base64.b64encode(b"test_sk_xyz:").decode():
            return self._send(401, {"code": "UNAUTHORIZED_KEY", "message": "bad secret"})
        if self.path == "/v1/billing/authorizations/issue":
            if body.get("authKey") != "auth_ok":
                return self._send(400, {"code": "INVALID_AUTH", "message": "bad authKey"})
            return self._send(200, {"billingKey": "bk_" + body["customerKey"], "customerKey": body["customerKey"], "card": {"number": "4330****"}})
        if self.path.startswith("/v1/billing/"):
            if Fake.decline["on"]:
                return self._send(400, {"code": "REJECT_CARD_COMPANY", "message": "카드사에서 거절했습니다"})
            return self._send(200, {"status": "DONE", "paymentKey": f"pk_{len(Fake.calls)}_{body['orderId']}", "orderId": body["orderId"],
                                    "totalAmount": body["amount"], "receipt": {"url": "https://receipt.toss.test/1"}})
        self._send(404, {})


def call(method, path, host=None, token=None, data=None, raw=None, headers=None):
    h = {"Content-Type": "application/json", "Host": host or "127.0.0.1", **(headers or {})}
    if token:
        h["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(BASE + path, method=method, headers=h,
                                 data=raw if raw is not None else json.dumps(data).encode() if data is not None else None)

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **k):
            return None
    try:
        with urllib.request.build_opener(NoRedirect).open(req, timeout=60) as r:
            body = r.read()
            return r.status, (json.loads(body) if r.headers.get("content-type", "").startswith("application/json") else body.decode())
    except urllib.error.HTTPError as e:
        body = e.read()
        if e.code in (301, 302, 303):
            return e.code, e.headers.get("location")
        try:
            return e.code, json.loads(body or b"{}")
        except ValueError:
            return e.code, body.decode(errors="replace")


def host(slug=""):
    return f"{slug}.{DOMAIN}" if slug else DOMAIN


def start(data_dir, **env):
    srv = subprocess.Popen([sys.executable, "-m", "uvicorn", "infraflow.main:app", "--port", str(PORT), "--log-level", "warning"],
                           cwd=APP, env={**ENV, "DATA_DIR": str(data_dir), **env})
    for _ in range(240):
        try:
            if call("GET", "/api/health")[0] == 200:
                return srv
        except OSError:
            pass
        time.sleep(0.25)
    srv.kill()
    raise SystemExit("server did not start")


def py(data_dir, code, **env):
    out = subprocess.run([sys.executable, "-c", code], cwd=APP, capture_output=True, text=True,
                         env={**ENV, "DATA_DIR": str(data_dir), **env})
    assert out.returncode == 0, out.stdout + out.stderr[-3000:]
    if os.environ.get("TENANCY_DEBUG"):
        print(out.stderr[-4000:])
    return out.stdout


def stripe_sig(payload: bytes, secret=WHSEC, ts=None):
    ts = ts or int(time.time())
    return f"t={ts},v1=" + hmac.new(secret.encode(), f"{ts}.".encode() + payload, hashlib.sha256).hexdigest()


def login(slug, email):
    code, r = call("POST", "/api/auth/login", host(slug), data={"email": email, "password": PASSWORD})
    assert code == 200, (slug, code, r)
    return r["token"]


# ================================================================== unit parts
UNIT = r"""
import datetime as dt, json, os, tempfile
from infraflow import billing, control, license, config

# licence keys
d = tempfile.mkdtemp()
pub = license.keygen(d + "/vendor.key")
priv = open(d + "/vendor.key", "rb").read()
key = license.issue(priv, customer="ACME", plan="department", departments=3, expires="2099-12-31")
got = license.verify(key, pub, domain="")
assert got["plan"] == "department" and got["departments"] == 3 and got["customer"] == "ACME", got
body = key.split(".")[1]
forged = key.replace(body, license._b64e(json.dumps({**got, "departments": 30}).encode()))
for bad, why in ((forged, "signature"), (key, "expired"), (license.issue(priv, customer="X", plan="company", expires="2099-01-01", domain="acme.co.kr"), "issued for"),
                 ("hello", "not a licence")):
    try:
        license.verify(bad, pub, today=dt.date(2100, 1, 1) if why == "expired" else None, domain="other.example" if why == "issued for" else "")
        raise SystemExit(f"accepted: {why}")
    except license.LicenseError as e:
        assert why in str(e), (why, str(e))
other = license.keygen(d + "/other.key")
try:
    license.verify(key, other, domain="")
    raise SystemExit("another vendor key accepted")
except license.LicenseError:
    pass

# money and dates
assert billing.add_month(dt.date(2027, 1, 31)) == dt.date(2027, 2, 28) and billing.add_month(dt.date(2028, 1, 31)) == dt.date(2028, 2, 29)
assert billing.add_month(dt.date(2026, 12, 15)) == dt.date(2027, 1, 15)
assert billing.price("department", 2) == {"base": 600000, "vat": 60000, "total": 660000, "currency": "KRW"}
assert billing.price("company", 10)["base"] == 2500000
for bad in (("pilot", 1), ("department", 0), ("department", 12)):
    try:
        billing.choose(*bad); raise SystemExit(f"accepted {bad}")
    except billing.BillingError:
        pass

# Stripe signatures
import hmac, hashlib, time
p = b'{"id":"evt_1"}'
ts = int(time.time())
sig = f"t={ts},v1=" + hmac.new(b"whsec_x", f"{ts}.".encode() + p, hashlib.sha256).hexdigest()
assert billing.stripe_verify(p, sig, "whsec_x")["id"] == "evt_1"
for h, sec in ((sig, "whsec_other"), (sig.replace(str(ts), str(ts - 1000)), "whsec_x"), ("", "whsec_x")):
    try:
        billing.stripe_verify(p, h, sec); raise SystemExit("bad signature accepted")
    except billing.BillingError:
        pass

# status by date
today = dt.date(2027, 3, 10)
row = {"status": "active", "trial_ends": None, "paid_until": "2027-03-10"}
assert control.effective(row, today) == "active"
assert control.effective({**row, "paid_until": "2027-03-01"}, today) == "past_due"
assert control.effective({**row, "paid_until": "2027-02-20"}, today) == "suspended"
assert control.effective({**row, "paid_until": None}, today) == "active", "invoiced by hand: no end"
assert control.effective({"status": "trial", "trial_ends": "2027-03-09", "paid_until": None}, today) == "past_due"
assert control.effective({"status": "cancelled", "trial_ends": None, "paid_until": "2099-01-01"}, today) == "cancelled"
print("PUB", pub)
print("KEY", key)
print("EXPIRED", license.issue(priv, customer="OLD", plan="company", expires="2020-01-01"))
print("unit ok")
"""

LICENSED = r"""
import os
from infraflow import config, db, plan
db.init()
lim = plan.limits()
want = os.environ["WANT"]
if want == "ok":
    assert lim["source"] == "license" and lim["plan"] == "department" and lim["departments"] == 3 and lim["seats"] == 180, lim
    assert not plan.ended(lim) and lim.get("customer") == "ACME", lim
else:
    assert lim["source"] == "license" and plan.ended(lim) and "expired" in lim["error"], lim
    try:
        plan.check("seats"); raise SystemExit("an expired licence still adds people")
    except plan.PlanLimit:
        pass
print("licence", want)
"""


def unit():
    out = py(tempfile.mkdtemp(), UNIT, TENANCY="single")
    assert "unit ok" in out, out
    vals = dict(line.split(" ", 1) for line in out.splitlines() if line.startswith(("PUB", "KEY", "EXPIRED")))
    py(tempfile.mkdtemp(), LICENSED, TENANCY="single", LICENSE_KEY=vals["KEY"], LICENSE_PUBLIC_KEY=vals["PUB"], WANT="ok")
    py(tempfile.mkdtemp(), LICENSED, TENANCY="single", LICENSE_KEY=vals["EXPIRED"], LICENSE_PUBLIC_KEY=vals["PUB"], WANT="expired")
    print("✓ licence keys: signed plan limits, forged/expired/foreign-domain/other-vendor keys refused, an expired key stops additions only")
    print("✓ billing maths: months (31 Jan → 28/29 Feb), prices with VAT, plan choice, Stripe signatures, status by date")


# ================================================================== the server
def main():
    unit()
    fake = ThreadingHTTPServer(("127.0.0.1", FAKE), Fake)
    threading.Thread(target=fake.serve_forever, daemon=True).start()
    tmp = pathlib.Path(tempfile.mkdtemp())
    srv = start(tmp)
    try:
        # ---- hosts
        code, r = call("GET", "/api/config")
        assert code == 404, (code, r)
        assert call("GET", "/api/health")[0] == 200
        code, cfg = call("GET", "/api/config", host())
        assert code == 200 and cfg["site"] == "signup" and cfg["signup"]["open"] and cfg["base_domain"] == DOMAIN, cfg
        assert call("GET", "/api/me", host())[0] == 404, "the main domain serves sign-up only"
        assert call("GET", "/api/config", host("nobody"))[0] == 404
        assert call("POST", "/api/signup", host("acme"), data={})[0] == 404, "no sign-up on a company's address"
        print("✓ hosts: the main domain is the sign-up site, unknown subdomains and bare addresses get 404")
        assert call("GET", f"/api/tls/allowed?domain={DOMAIN}")[0] == 200
        assert call("GET", f"/api/tls/allowed?domain=nobody.{DOMAIN}")[0] == 404
        assert call("GET", "/api/tls/allowed?domain=evil.example.com")[0] == 404

        # ---- sign-up
        good = {"company": "Acme Corp", "slug": "acme", "name": "Ada Admin", "email": "ada@acme.test", "password": PASSWORD, "lang": "ko"}
        for bad, want in (({"slug": "admin"}, 400), ({"slug": "A!"}, 400), ({"slug": "ab"}, 400), ({"password": "short"}, 400),
                          ({"email": "nope"}, 400), ({"company": ""}, 400)):
            code, r = call("POST", "/api/signup", host(), data={**good, **bad})
            assert code == want, (bad, code, r)
        code, r = call("POST", "/api/signup", host(), data=good)
        assert code == 200 and r["url"] == f"http://acme.{DOMAIN}:{PORT}/" and r["trial_ends"] == (TODAY + dt.timedelta(days=21)).isoformat(), r
        assert call("POST", "/api/signup", host(), data=good)[0] == 409
        assert call("GET", "/api/signup/check?slug=acme", host())[1]["reason"] == "taken"
        assert call("GET", f"/api/tls/allowed?domain=acme.{DOMAIN}")[0] == 200, "Caddy may get a certificate for a registered company"
        assert call("GET", "/api/signup/check?slug=globex", host())[1]["ok"] is True
        code, r = call("POST", "/api/signup", host(), data={**good, "company": "Globex", "slug": "globex", "email": "gina@globex.test", "name": "Gina"})
        assert code == 200, r
        code, r = call("POST", "/api/signup", host(), data={**good, "company": "Initech", "slug": "initech", "email": "ian@initech.test", "name": "Ian"})
        assert code == 200, r
        print("✓ sign-up: invalid, reserved and taken addresses refused, weak passwords refused, a 21-day pilot each")

        # ---- isolation
        acme, globex = login("acme", "ada@acme.test"), login("globex", "gina@globex.test")
        assert call("GET", "/api/me", host("globex"), acme)[0] == 401, "an Acme session does not open Globex (same user id 1)"
        assert call("GET", "/api/me", host("acme"), globex)[0] == 401
        code, r = call("POST", "/api/auth/login", host("globex"), data={"email": "ada@acme.test", "password": PASSWORD})
        assert code == 401, "Acme's admin is not a Globex account"
        assert call("GET", "/api/config", host("acme"))[1]["company"] == "Acme Corp"
        assert call("GET", "/api/config", host("globex"))[1]["company"] == "Globex"
        code, r = call("POST", "/api/admin/departments", host("acme"), acme, {"name": "Acme Sales", "cost_center": "CC-1001"})
        assert code == 200, r
        names = lambda slug, tok: [d["name"] for d in call("GET", "/api/admin/departments", host(slug), tok)[1]]  # noqa: E731
        assert "Acme Sales" in names("acme", acme) and "Acme Sales" not in names("globex", globex)
        code, r = call("POST", "/api/tickets", host("acme"), acme, {"subject": "Acme only question", "body": "Where is the Acme policy?"})
        assert code == 200, r
        assert "Acme only" in json.dumps(call("GET", "/api/tickets?all=1", host("acme"), acme)[1])
        assert "Acme only" not in json.dumps(call("GET", "/api/tickets?all=1", host("globex"), globex)[1]), "Globex sees none of Acme's tickets"
        if not os.environ.get("DATABASE_URL", "").startswith("mysql"):
            for slug in ("acme", "globex", "initech"):
                assert (tmp / "tenants" / slug / "infraflow.db").is_file(), slug
            assert (tmp / "control.db").is_file() and not (tmp / "infraflow.db").exists(), "no single-company database in this mode"
        cfg = call("GET", "/api/config", host("acme"))[1]
        assert cfg["sso"]["enabled"] is False, "the server's OIDC_* settings are not every company's identity provider"
        assert cfg["tenant"]["state"] == "trial" and cfg["tenant"]["slug"] == "acme", cfg["tenant"]
        code, chat = call("GET", "/api/admin/chat", host("acme"), acme)
        assert code == 200 and not any(p["on"] for p in chat["platforms"]), chat
        print("✓ isolation: a database and folder per company, sessions bound to their company, departments and tickets not shared,"
              " server-wide SSO and chat apps off")
        # each company connects its own chat app (Settings → Chat apps)
        code, r = call("PUT", "/api/admin/chat", host("acme"), acme, {"platform": "slack", "values": {"bot_token": "xoxb-acme", "signing_secret": "acme-slack"}})
        assert code == 200 and next(p for p in r["platforms"] if p["id"] == "slack")["on"], r
        form = urllib.parse.urlencode({"command": "/infraflow", "text": "hotel?", "user_id": "U1", "response_url": f"http://127.0.0.1:{FAKE}/slack"}).encode()
        def slack(slug, secret):
            ts = str(int(time.time()))
            sig = "v0=" + hmac.new(secret.encode(), f"v0:{ts}:".encode() + form, hashlib.sha256).hexdigest()
            return call("POST", "/api/bots/slack/commands", host(slug), raw=form,
                        headers={"Content-Type": "application/x-www-form-urlencoded", "X-Slack-Request-Timestamp": ts, "X-Slack-Signature": sig})[0]
        assert slack("acme", "acme-slack") == 200 and slack("acme", "xoxb-1") == 401
        assert slack("globex", "acme-slack") == 401, "Acme's Slack app does not reach Globex"
        print("✓ chat apps per company: Acme's Slack app answers on Acme's address only")

        # ---- plan limits from the subscription (pilot: 4 departments)
        for i in range(2, 5):
            code, r = call("POST", "/api/admin/departments", host("acme"), acme, {"name": f"Acme D{i}", "cost_center": f"CC-200{i}"})
            assert code == (200 if i < 4 else 403) or code in (400, 402), (i, code, r)
        assert len(names("acme", acme)) == 4, names("acme", acme)
        print("✓ plan limits come from the company's subscription (the pilot's 4 departments)")

        # ---- Toss: register a card, first month charged
        code, r = call("POST", "/api/billing/toss/start", host("acme"), acme, {"plan": "department", "departments": 12})
        assert code == 400, r
        code, r = call("POST", "/api/billing/toss/start", host("acme"), acme, {"plan": "department", "departments": 2})
        assert code == 200 and r["price"]["total"] == 660000, r
        code, page = call("GET", "/api/billing/toss/page", host("acme"), acme)
        assert code == 200 and "requestBillingAuth" in page and "test_ck_abc" in page, page[:300]
        ck = re.search(r'"customerKey": "([^"]+)"', page).group(1)
        dep = call("GET", "/api/admin/departments", host("acme"), acme)[1][0]["id"]
        for email, role in (("fin@acme.test", "finance"), ("emp@acme.test", "employee")):
            code, r = call("POST", "/api/admin/users", host("acme"), acme, {"name": role.title(), "email": email, "role": role, "department_id": dep,
                                                                            "title": role.title(), "password": PASSWORD})
            assert code == 200, r
        code, page = call("GET", "/api/billing/toss/page", host("acme"), login("acme", "fin@acme.test"))
        assert code == 200 and "requestBillingAuth" in page, "Finance pays the subscription, so it opens the card window too"
        code, loc = call("GET", "/api/billing/toss/page", host("acme"), login("acme", "emp@acme.test"))
        assert code == 302, (code, loc)
        assert ck.startswith("cust_") and len(ck) > 20
        code, loc = call("GET", f"/api/billing/toss/success?customerKey=cust_wrong&authKey=auth_ok", host("acme"))
        assert code == 302 and loc.endswith("billing=fail"), loc
        code, loc = call("GET", f"/api/billing/toss/success?customerKey={ck}&authKey=auth_ok", host("acme"))
        assert code == 302 and loc.endswith("billing=ok"), loc
        charge = [c for c in Fake.calls if c[0] == "toss" and c[1].startswith("/v1/billing/bk_")][-1]
        assert charge[2]["amount"] == 660000 and charge[2]["customerKey"] == ck and charge[4] == charge[2]["orderId"], charge
        b = call("GET", "/api/billing", host("acme"), acme)[1]
        until = (dt.date(TODAY.year + (TODAY.month == 12), TODAY.month % 12 + 1, 1) if TODAY.day > 28 else None)
        assert b["status"] == "active" and b["plan"] == "department" and b["departments"] == 2 and b["card_on_file"], b
        assert b["paid_until"] > TODAY.isoformat() and (until is None or b["paid_until"] <= until.isoformat()), b
        assert b["events"][0]["amount"] == 660000 and b["events"][0]["status"] == "DONE", b["events"]
        code, r = call("POST", "/api/admin/departments", host("acme"), acme, {"name": "Acme D9", "cost_center": "CC-2009"})
        assert code != 200, "the paid plan covers 2 departments"
        assert call("GET", "/api/billing", host("acme"), login("acme", "ada@acme.test"))[0] == 200
        code, r = call("POST", "/api/admin/users", host("acme"), acme, {"name": "Fran Finance", "email": "fran@acme.test", "role": "finance",
                                                                        "department_id": 1, "title": "Accountant", "password": PASSWORD})
        assert code == 200, r
        assert call("GET", "/api/billing", host("acme"), login("acme", "fran@acme.test"))[0] == 200, "Finance pays the subscription too"
        print("✓ Toss: card window page (own CSP), wrong customer key refused, billing key issued, ₩660,000 (2 departments + VAT) charged,"
              " plan and limits follow")

        # ---- Stripe: checkout, webhook, duplicates, bad signatures
        code, r = call("POST", "/api/billing/stripe/checkout", host("globex"), globex, {"plan": "company"})
        assert code == 200 and r["url"].startswith("https://checkout.stripe.test/"), r
        form = [c for c in Fake.calls if c[0] == "stripe"][-1][2]
        assert form["line_items[0][price]"] == "price_co" and form["client_reference_id"] == "globex" and form["mode"] == "subscription", form
        assert call("POST", "/api/billing/stripe/portal", host("globex"), globex)[0] == 400, "no Stripe customer yet"
        end = int(time.time()) + 365 * 86400
        events = [{"id": "evt_1", "type": "checkout.session.completed",
                   "data": {"object": {"id": "cs_1", "customer": "cus_G1", "subscription": "sub_1", "client_reference_id": "globex",
                                       "metadata": {"slug": "globex", "plan": "company", "departments": "10"}, "amount_total": 33000000, "currency": "krw"}}},
                  {"id": "evt_2", "type": "invoice.paid",
                   "data": {"object": {"id": "in_1", "customer": "cus_G1", "subscription": "sub_1", "amount_paid": 33000000, "currency": "krw",
                                       "lines": {"data": [{"period": {"start": int(time.time()), "end": end}}]}}}}]
        for ev in events:
            raw = json.dumps(ev).encode()
            code, r = call("POST", "/api/billing/stripe/webhook", host(), raw=raw, headers={"Stripe-Signature": stripe_sig(raw)})
            assert code == 200 and r["result"] in ("subscribed", "paid"), (ev["type"], r)
        raw = json.dumps(events[1]).encode()
        assert call("POST", "/api/billing/stripe/webhook", host(), raw=raw, headers={"Stripe-Signature": stripe_sig(raw)})[1]["result"] == "duplicate"
        assert call("POST", "/api/billing/stripe/webhook", host(), raw=raw, headers={"Stripe-Signature": stripe_sig(raw, "whsec_wrong")})[0] == 400
        assert call("POST", "/api/billing/stripe/webhook", host("globex"), raw=raw, headers={"Stripe-Signature": stripe_sig(raw)})[0] == 404
        b = call("GET", "/api/billing", host("globex"), globex)[1]
        assert b["status"] == "active" and b["plan"] == "company" and b["paid_until"] == dt.datetime.fromtimestamp(end, dt.timezone.utc).date().isoformat(), b
        assert b["portal"] is True and call("POST", "/api/billing/stripe/portal", host("globex"), globex)[1]["url"].startswith("https://billing.stripe.test")
        print("✓ Stripe: checkout session, signed webhook (wrong secret refused, only on the main domain), each event once, paid period applied")

        # ---- the operator API
        assert call("GET", "/api/platform/tenants", host())[0] == 401
        assert call("GET", "/api/platform/tenants", host(), "wrong-token-0123456789abcdef")[0] == 401
        assert call("GET", "/api/platform/tenants", host("acme"), PLATFORM)[0] == 404, "not on a company's address"
        code, r = call("GET", "/api/platform/tenants?usage=1", host(), PLATFORM)
        assert code == 200 and [t["slug"] for t in r["tenants"]] == ["acme", "globex", "initech"], r
        acme_row = r["tenants"][0]
        assert acme_row["usage"]["departments"] == 4 and "billing_key" not in acme_row, acme_row
        code, r = call("PATCH", "/api/platform/tenants/acme", host(), PLATFORM, {"status": "suspended"})
        assert code == 200 and r["state"] == "suspended", r
        time.sleep(0.2)
        code, r = call("GET", "/api/tickets", host("acme"), acme)
        assert code == 402 and r.get("billing_blocked"), (code, r)
        for path in ("/api/me", "/api/billing", "/api/admin/plan", "/api/config"):
            assert call("GET", path, host("acme"), acme)[0] == 200, path
        assert call("GET", "/api/config", host("acme"))[1]["tenant"]["blocked"] is True
        assert call("GET", "/api/tickets", host("globex"), globex)[0] == 200, "only that company is suspended"
        assert call("PATCH", "/api/platform/tenants/acme", host(), PLATFORM, {"status": "nonsense"})[0] == 400
        assert call("PATCH", "/api/platform/tenants/acme", host(), PLATFORM, {"status": "active"})[1]["state"] == "active"
        print("✓ operator API: token required (main domain only), usage per company, suspend → 402 except sign-in, plan, billing; reactivate")

        # ---- dates: an unpaid period past the grace days suspends by itself; the daily job charges Toss renewals
        old = (TODAY - dt.timedelta(days=20)).isoformat()
        call("PATCH", "/api/platform/tenants/globex", host(), PLATFORM, {"paid_until": old})
        time.sleep(0.2)
        assert call("GET", "/api/tickets", host("globex"), globex)[0] == 402, "20 days unpaid (> 14 grace days): suspended"
        yesterday = (TODAY - dt.timedelta(days=1)).isoformat()
        call("PATCH", "/api/platform/tenants/acme", host(), PLATFORM, {"paid_until": yesterday})
        code, r = call("POST", "/api/signup", host(), data={**good, "company": "Hooli", "slug": "hooli", "email": "h@hooli.test", "name": "H"})
        assert code == 200, r
        hooli_ck = py(tmp, "from infraflow import control\nprint(control.record('hooli')['billing_customer'])").strip()
        py(tmp, f"""
from infraflow import control
control.update('hooli', billing_provider='toss', billing_key='bk_{hooli_ck}', status='active', plan='department', departments=1,
               paid_until='{yesterday}', trial_ends=None)
""")
        before = len([c for c in Fake.calls if c[0] == "toss"])
        if os.environ.get("TENANCY_DEBUG"):
            print(py(tmp, "from infraflow import control\nfor r in control.tenants(): print(r['slug'], r['status'], r['trial_ends'], r['paid_until'], r['billing_provider'], r['failed_charges'])"))
        out = py(tmp, "from infraflow import billing\nprint(billing.daily())")
        assert "'charged': 2" in out and "'suspended': 1" in out, out          # Acme and Hooli renewed; Globex (20 days unpaid) marked
        after = [c for c in Fake.calls if c[0] == "toss"][before:]
        assert sorted(c[2]["amount"] for c in after) == [330000, 660000], after
        b = call("GET", "/api/billing", host("acme"), acme)[1]
        assert b["paid_until"] > TODAY.isoformat() and b["status"] == "active", b
        call("PATCH", "/api/platform/tenants/hooli", host(), PLATFORM, {"paid_until": yesterday})
        Fake.decline["on"] = True
        out = py(tmp, "from infraflow import billing\nprint(billing.daily())")
        Fake.decline["on"] = False
        assert "'failed': 1" in out and "'past_due': 1" in out, out
        r = call("GET", "/api/platform/tenants/hooli", host(), PLATFORM)[1]
        assert r["status"] == "past_due" and r["failed_charges"] == 1 and r["events"][0]["status"].startswith("HTTP 400"), r
        assert call("GET", "/api/config", host("hooli"))[1]["tenant"]["state"] == "past_due"
        out = py(tmp, "from infraflow import billing\nprint(billing.daily())")
        assert "'charged': 1" in out, out                                       # the next day's retry goes through
        assert call("GET", "/api/platform/tenants/hooli", host(), PLATFORM)[1]["status"] == "active"
        assert call("GET", "/api/platform/tenants/globex", host(), PLATFORM)[1]["status"] == "suspended"
        print("✓ daily billing: Toss renewals charged (₩660,000 + ₩330,000), a declined card → past_due (works on) and retried next day,"
              " past grace → suspended")

        # ---- each company's own scheduled jobs
        deadline = time.time() + 120                     # the scheduler goes through the companies one after another
        while time.time() < deadline:
            js = {j["name"]: j for j in call("GET", "/api/admin/jobs", host("initech"), login("initech", "ian@initech.test"))[1]}
            if js["health"].get("last_run"):
                break
            time.sleep(1)
        assert js["health"].get("last_run"), js["health"]
        assert {j["name"]: j for j in call("GET", "/api/admin/jobs", host("acme"), acme)[1]}["health"].get("last_run")
        print("✓ the scheduler runs each company's jobs in that company's database")
    finally:
        srv.terminate()
        srv.wait(10)
        fake.shutdown()
    print("ALL TENANCY TESTS PASSED")


if __name__ == "__main__":
    main()
