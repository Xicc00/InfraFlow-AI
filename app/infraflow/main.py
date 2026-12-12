"""InfraFlow AI — the web app: API routes from infraflow/api/*, the built React app, security headers, start-up.
Run:  uvicorn infraflow.main:app --host 0.0.0.0 --port 8000"""
import asyncio
import contextlib
import logging
import pathlib
import re

from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.middleware.gzip import GZipMiddleware
from starlette.responses import FileResponse, JSONResponse, Response
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from . import config, db, fx, jobs, seed
from .api import account, accounting, admin, ask, bots, identity, insights, knowledge, org, payments, pet, quality, receipts, reports, tickets, trips
from .config import COMPANY, STATIC_DIR

log = logging.getLogger("infraflow")


async def well_known(request):
    """Certificate validation files (put them in WELL_KNOWN_DIR/<kind>/ on the server)."""
    kind, name = request.path_params["kind"], request.path_params["name"]
    p = config.WELL_KNOWN_DIR / kind / name
    if kind not in ("pki-validation", "acme-challenge") or not re.match(r"^[A-Za-z0-9_.-]{1,128}$", name) or not p.is_file():
        return Response("Not found", 404, media_type="text/plain")
    return FileResponse(p, media_type="text/plain")


async def not_found(request):
    return JSONResponse({"error": "Not found."}, 404)


routes = [r for m in (account, ask, receipts, reports, trips, payments, accounting, identity, bots, tickets, knowledge, quality, insights, admin, org, pet) for r in m.routes]
routes.append(Route("/.well-known/{kind}/{name}", well_known, methods=["GET", "HEAD"]))
routes.append(Route("/api/{rest:path}", not_found, methods=["GET", "POST", "PUT", "PATCH", "DELETE"]))
PET_DIR = pathlib.Path(__file__).resolve().parent / "pet"          # the assistant's animations (one copy, not in the web build)
if PET_DIR.exists() and config.ASSISTANT_CHARACTER == "flower":     # non-commercial artwork: served only when it is used
    routes.append(Mount("/pet", StaticFiles(directory=PET_DIR), name="pet"))
if STATIC_DIR.exists():
    routes.append(Mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="web"))


HASHED = re.compile(r"^/(app|style|chunk)-[A-Z0-9]{8}\.(js|css)$")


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
                if path.startswith("/api/files/") and not path.endswith(".pdf"):   # an uploaded image never runs as a page
                    csp = b"default-src 'none'; img-src 'self'; style-src 'unsafe-inline'; sandbox"     # (PDFs keep the browser's viewer)
                else:
                    csp = (b"default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; script-src 'self'; "
                           b"connect-src 'self'; media-src 'self' blob:; frame-ancestors 'self'; base-uri 'self'; form-action 'self'; object-src 'none'")
                h += [(b"x-content-type-options", b"nosniff"), (b"referrer-policy", b"same-origin"), (b"x-frame-options", b"SAMEORIGIN"),
                      (b"content-security-policy", csp), (b"cross-origin-opener-policy", b"same-origin"),
                      (b"cross-origin-resource-policy", b"same-origin"),
                      (b"permissions-policy", b"camera=(self), microphone=(), geolocation=(), payment=(), usb=(), interest-cohort=()")]
                if path.startswith("/api/") and not path.startswith("/api/files/") and not path.startswith("/api/samples/") \
                        and b"cache-control" not in have:
                    h.append((b"cache-control", b"no-store"))      # answers, reports and amounts stay out of shared caches
                if scope.get("scheme") == "https":     # direct TLS, or Caddy in front (X-Forwarded-Proto from a trusted proxy)
                    h.append((b"strict-transport-security", b"max-age=31536000"))
                if path in ("/", "/index.html"):
                    h.append((b"cache-control", b"no-cache"))
                elif HASHED.match(path):                # app-<hash>.js / style-<hash>.css never change under the same name
                    h.append((b"cache-control", b"public, max-age=31536000, immutable"))
                elif path.startswith(("/fonts/", "/pet/")):     # fonts and the assistant's animations
                    h.append((b"cache-control", b"public, max-age=604800"))
            await send(msg)
        await self.app(scope, receive, send_wrap)


@contextlib.asynccontextmanager
async def lifespan(app):
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    with db.named_lock("startup"):                    # several workers start together: one migrates and seeds, the others wait
        db.init()
        fx.ensure_defaults()
        db.set_setting("company", COMPANY)
        if config.SEED_DEMO:
            seed.seed_if_empty()
        seed.ensure_admin()
    from . import shared
    log.info("InfraFlow AI %s · database schema v%s · demo mode %s · %s worker(s), shared state: %s", config.VERSION, db.version(),
             config.DEMO_MODE, config.WORKERS, shared.backend())
    task = asyncio.create_task(jobs.scheduler())
    yield
    task.cancel()


app = Starlette(routes=routes, lifespan=lifespan, middleware=[Middleware(GZipMiddleware, minimum_size=800), Middleware(SecurityHeaders)])
