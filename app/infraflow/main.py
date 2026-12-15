"""InfraFlow AI — the web app: API routes from infraflow/api/*, the built React app, security headers, start-up.
Run:  uvicorn infraflow.main:app --host 0.0.0.0 --port 8000"""
import asyncio
import contextlib
import logging
import mimetypes
import pathlib
import re

from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.middleware.gzip import GZipMiddleware
from starlette.responses import FileResponse, JSONResponse, Response
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from . import config, control, db, fx, jobs, sandbox, seed, serve, tenancy, watchdog

mimetypes.add_type("application/manifest+json", ".webmanifest")       # the installable app's manifest
from .api import (account, accounting, admin, ask, bots, budgets, identity, insights, knowledge, org, payments, pet, platform, push, quality, receipts,
                  reports, servicedesk, tickets, trips)
from .config import COMPANY, STATIC_DIR  # noqa: F401

log = logging.getLogger("infraflow")
serve.drain_first()                                   # a stopping worker answers the requests already on their way


async def well_known(request):
    """Certificate validation files (put them in WELL_KNOWN_DIR/<kind>/ on the server)."""
    kind, name = request.path_params["kind"], request.path_params["name"]
    p = config.WELL_KNOWN_DIR / kind / name
    if kind not in ("pki-validation", "acme-challenge") or not re.match(r"^[A-Za-z0-9_.-]{1,128}$", name) or not p.is_file():
        return Response("Not found", 404, media_type="text/plain")
    return FileResponse(p, media_type="text/plain")


async def not_found(request):
    return JSONResponse({"error": "Not found."}, 404)


async def demo_start(request):
    """The public demo: before signing in, the browser gets a copy of the demo company of its own (sandbox.py) — unless it
    has one already. When copies cannot be made (one address started too many, or the database refuses), the visitor
    simply uses the shared demo."""
    from .api.common import client_ip
    if request.headers.get("x-requested-with", "").lower() != "infraflow":
        return JSONResponse({"error": "This request was blocked as a possible cross-site request. Reload the page and try again."}, 403)
    if not sandbox.enabled():
        return JSONResponse({"copy": False})
    if sandbox.from_cookie(request.cookies.get(sandbox.COOKIE, "")):
        return JSONResponse({"copy": True, "new": False})
    try:
        sid = await asyncio.to_thread(sandbox.create, client_ip(request))
    except sandbox.Busy:
        return JSONResponse({"copy": False, "reason": "busy"})
    except Exception:  # noqa: BLE001 — the shared demo still works
        log.exception("demo copy")
        return JSONResponse({"copy": False, "reason": "error"})
    out = JSONResponse({"copy": True, "new": True})
    out.set_cookie(sandbox.COOKIE, sandbox.cookie_value(sid), max_age=config.DEMO_SANDBOX_HOURS * 3600, path="/", httponly=True,
                   secure=request.url.scheme == "https", samesite="strict")
    return out


routes = [r for m in (account, ask, receipts, reports, trips, payments, accounting, identity, bots, tickets, knowledge, quality, insights, admin, org, pet,
                       platform, budgets, servicedesk, push) for r in m.routes]
routes.append(Route("/.well-known/{kind}/{name}", well_known, methods=["GET", "HEAD"]))
routes.append(Route("/api/demo/start", demo_start, methods=["POST"]))
routes.append(Route("/api/{rest:path}", not_found, methods=["GET", "POST", "PUT", "PATCH", "DELETE"]))
PET_DIR = pathlib.Path(__file__).resolve().parent / "pet"          # the assistant's animations (one copy, not in the web build)
if PET_DIR.exists() and config.ASSISTANT_CHARACTER == "flower":     # non-commercial artwork: served only when it is used
    routes.append(Mount("/pet", StaticFiles(directory=PET_DIR), name="pet"))
if STATIC_DIR.exists():
    routes.append(Mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="web"))


HASHED = re.compile(r"^/(app|style|chunk)-[A-Z0-9]{8}\.(js|css)$")


# The main domain (several companies): the sign-up site, the payment webhook and the operator's API — nothing else.
ROOT_API = ("/api/config", "/api/health", "/api/signup", "/api/billing/stripe/webhook", "/api/platform/")
# A company whose subscription ended (suspended, cancelled): sign in, see the plan and pay, take the data out.
OPEN_WHEN_BLOCKED = ("/api/config", "/api/health", "/api/me", "/api/auth/", "/api/billing", "/api/admin/plan", "/api/privacy",
                     "/api/admin/backups")
BLOCKED_MSG = "This company's subscription has ended. An administrator can renew it under Plan & billing; the data is kept."


async def _json(send, status, data):
    import json
    raw = json.dumps(data).encode()
    await send({"type": "http.response.start", "status": status,
                "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(raw)).encode()), (b"cache-control", b"no-store")]})
    await send({"type": "http.response.body", "body": raw})


class TenantMiddleware:
    """TENANCY=multi: the Host header picks the company (acme.BASE_DOMAIN → tenant "acme"); every query, file and counter of
    the request then uses that company's own database and folders (tenancy.py). Unknown subdomains get 404."""
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not tenancy.multi():
            return await self.app(scope, receive, send)
        host = next((v.decode("latin-1") for k, v in scope.get("headers", []) if k == b"host"), "")
        slug, path = tenancy.slug_from_host(host), scope.get("path", "")
        if not slug:
            if slug is None and not (path in ("/api/health", "/api/tls/allowed") or path.startswith("/.well-known/")):
                return await _json(send, 404, {"error": "Unknown site."})
            if path.startswith("/api/") and not path.startswith(ROOT_API) and path != "/api/tls/allowed":
                return await _json(send, 404, {"error": "Not found."})
            with tenancy.control():
                return await self.app(scope, receive, send)
        row = await asyncio.to_thread(control.record, slug)
        if not row:
            return await _json(send, 404, {"error": "Unknown site."})
        t = await asyncio.to_thread(control.open_tenant, slug, row)
        if control.blocked(row) and path.startswith("/api/") and not path.startswith(OPEN_WHEN_BLOCKED):
            return await _json(send, 402, {"error": BLOCKED_MSG, "billing_blocked": True})
        with tenancy.use(t):
            await self.app(scope, receive, send)


class SandboxMiddleware:
    """The public demo: a browser with a valid demo-copy cookie works in its own copy of the demo company (sandbox.py) —
    every query, file and counter of the request uses it, like a company of its own."""
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not sandbox.enabled():
            return await self.app(scope, receive, send)
        from starlette.requests import HTTPConnection
        sid = sandbox.from_cookie(HTTPConnection(scope).cookies.get(sandbox.COOKIE, ""))
        if not sid:
            return await self.app(scope, receive, send)
        t = await asyncio.to_thread(sandbox.open_copy, sid)
        with tenancy.use(t):
            await self.app(scope, receive, send)


class SecurityHeaders:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        path = scope.get("path", "")

        async def send_wrap(msg):
            if msg["type"] == "http.response.start":
                h = msg.setdefault("headers", [])
                have = {k.lower() for k, _ in h}
                if b"content-security-policy" in have:    # a page that sets its own (the card window of api/platform.py)
                    csp = None
                elif path.startswith("/api/files/") and not path.endswith(".pdf"):   # an uploaded image never runs as a page
                    csp = b"default-src 'none'; img-src 'self'; style-src 'unsafe-inline'; sandbox"     # (PDFs keep the browser's viewer)
                else:
                    csp = (b"default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; script-src 'self'; "
                           b"connect-src 'self'; media-src 'self' blob:; frame-ancestors 'self'; base-uri 'self'; form-action 'self'; object-src 'none'")
                h += [(b"x-content-type-options", b"nosniff"), (b"referrer-policy", b"same-origin"), (b"x-frame-options", b"SAMEORIGIN"),
                      *([(b"content-security-policy", csp)] if csp else []), (b"cross-origin-opener-policy", b"same-origin"),
                      (b"cross-origin-resource-policy", b"same-origin"),
                      (b"permissions-policy", b"camera=(self), microphone=(), geolocation=(), payment=(), usb=(), interest-cohort=()")]
                if path.startswith("/api/") and not path.startswith("/api/files/") and not path.startswith("/api/samples/") \
                        and b"cache-control" not in have:
                    h.append((b"cache-control", b"no-store"))      # answers, reports and amounts stay out of shared caches
                if scope.get("scheme") == "https":     # direct TLS, or Caddy in front (X-Forwarded-Proto from a trusted proxy)
                    h.append((b"strict-transport-security", b"max-age=31536000"))
                if path in ("/", "/index.html", "/sw.js", "/manifest.webmanifest"):   # the app shell and its service worker: always checked
                    h.append((b"cache-control", b"no-cache"))
                elif HASHED.match(path):                # app-<hash>.js / style-<hash>.css never change under the same name
                    h.append((b"cache-control", b"public, max-age=31536000, immutable"))
                elif path.startswith("/pet/") and b"v=" in scope.get("query_string", b""):
                    h.append((b"cache-control", b"public, max-age=31536000, immutable"))   # the address names the file's version
                elif path.startswith("/pet/"):                  # an address without the version: check with the server each time
                    h.append((b"cache-control", b"no-cache"))
                elif path.startswith(("/fonts/", "/icons/")):
                    h.append((b"cache-control", b"public, max-age=604800"))
            await send(msg)
        await self.app(scope, receive, send_wrap)


@contextlib.asynccontextmanager
async def lifespan(app):
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    if tenancy.multi():                               # several companies: the control database now, each company's on first use
        with db.named_lock("startup"):
            control.init()
        log.info("InfraFlow AI %s · several companies on *.%s · %s registered · database schema v%s", config.VERSION, config.BASE_DOMAIN,
                 len(control.tenants()), db.SCHEMA_VERSION)
        task = asyncio.create_task(jobs.scheduler())
        watchdog.start()
        yield
        task.cancel()
        return
    with db.named_lock("startup"):                    # several workers start together: one migrates and seeds, the others wait
        db.init()
        fx.ensure_defaults()
        from . import servicedesk as forms
        forms.seed_types()                            # the starting request forms (purchase, supplies, certificates…)
        db.set_setting("company", COMPANY)
        if config.SEED_DEMO:
            seed.seed_if_empty()
        seed.ensure_admin()
    from . import shared
    log.info("InfraFlow AI %s · database schema v%s · demo mode %s · %s worker(s), shared state: %s", config.VERSION, db.version(),
             config.DEMO_MODE, config.WORKERS, shared.backend())
    task = asyncio.create_task(jobs.scheduler())
    watchdog.start()
    yield
    task.cancel()


app = Starlette(routes=routes, lifespan=lifespan, middleware=[Middleware(GZipMiddleware, minimum_size=800), Middleware(SecurityHeaders),
                                                               Middleware(TenantMiddleware), Middleware(SandboxMiddleware),
                                                               Middleware(watchdog.CountRequests)])
