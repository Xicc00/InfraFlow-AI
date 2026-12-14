"""Shared request plumbing: the @api decorator (sign-in, roles, language, errors), body parsing and small helpers."""
import json
import urllib.parse

from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from .. import ai, auth, config, i18n, ratelimit


MAX_BODY = 12 * 1024 * 1024


class HTTPError(Exception):
    def __init__(self, status, msg, **extra):
        super().__init__(msg)
        self.status, self.msg, self.extra = status, msg, extra


def ai_message(e: ai.AIError) -> str:
    return {"rate_limited": "The AI is busy or the usage limit was reached. Please try again in a moment.",
            "http_503": "The AI model is overloaded right now (Google side).",
            "offline": "No AI model is configured on the server.", "region": "The AI provider does not serve this server's region.",
            "unreachable": "The AI server could not be reached."}.get(e.code, "The AI is not available right now. Please try again.")


DEMO_LOCKED = "Not available in the public demo: it would change things for every visitor. It works in a real installation."


def no_demo():
    """Refuse an action that would affect all visitors of the public demo (backups, AI engine, the core policy)."""
    if config.DEMO_LOCKS:
        raise HTTPError(403, DEMO_LOCKED, demo_locked=True)


def bearer(request) -> str:
    """The session token: an Authorization header (API clients, scripts) or the HttpOnly session cookie (the web app)."""
    h = request.headers.get("authorization", "")
    return h[7:] if h.startswith("Bearer ") else request.cookies.get(config.SESSION_COOKIE, "")


UNSAFE = ("POST", "PUT", "PATCH", "DELETE")
# Paths a user who must set up two-step sign-in can still use (to set it up, read the notice, or sign out)
SETUP_PATHS = ("/api/me", "/api/auth/", "/api/privacy", "/api/me/privacy", "/api/config")


def csrf_ok(request) -> bool:
    """A cookie-authenticated change must come from this site: the browser sends the cookie with SameSite=Strict, and
    the web app adds X-Requested-With (a custom header another site cannot add without a CORS permission, which this
    server never grants) — and, when the browser sends one, an Origin naming this host."""
    if request.method not in UNSAFE or request.headers.get("authorization", "").startswith("Bearer "):
        return True
    if not request.cookies.get(config.SESSION_COOKIE):
        return True
    if request.headers.get("x-requested-with", "").lower() != "infraflow":
        return False
    origin = request.headers.get("origin")
    return not origin or urllib.parse.urlsplit(origin).netloc.lower() == (request.headers.get("host") or "").lower()


def set_session(response, request, token: str):
    """Hand the browser its session as an HttpOnly cookie (scripts cannot read it, so an injected script cannot steal it)."""
    response.set_cookie(config.SESSION_COOKIE, token, max_age=config.TOKEN_HOURS * 3600, path="/", httponly=True,
                        secure=request.url.scheme == "https", samesite="strict")
    return response


def clear_session(response):
    response.delete_cookie(config.SESSION_COOKIE, path="/", httponly=True, samesite="strict")
    return response


def client_ip(request) -> str:
    """The caller's address. Behind Caddy, uvicorn takes it from X-Forwarded-For — but only when the request comes
    from a trusted proxy address (FORWARDED_ALLOW_IPS), so a client cannot fake it."""
    return request.client.host if request.client else "?"


def api(*roles):
    """roles=() → public; ('any',) → any signed-in user; otherwise the allowed roles.
    The user (role, department, active flag) is loaded from the database on every request."""
    def deco(fn):
        async def handler(request):
            i18n.set_lang((request.headers.get("x-lang") or "en").lower()[:2])
            if not csrf_ok(request):
                return JSONResponse({"error": "This request was blocked as a possible cross-site request. Reload the page and try again."}, 403)
            token = bearer(request)
            user = auth.user_from_token(token) if token else None
            ip = client_ip(request)
            # the shared one-click demo accounts are counted per visitor (account + address), not as one person
            who = (f"{user['id']}@{ip}" if auth.is_demo_account(user) else user["id"]) if user else None
            wait = ratelimit.hit(who, ip)
            if wait:
                return JSONResponse({"error": "Too many requests. Please slow down and try again in a minute.", "retry_after": wait}, 429,
                                    headers={"Retry-After": str(wait)})
            if roles and not user:
                return clear_session(JSONResponse({"error": "Please sign in again."}, 401)) if token else JSONResponse({"error": "Please sign in again."}, 401)
            if roles and "any" not in roles and user["role"] not in auth.allowed(roles):
                return JSONResponse({"error": "You don't have access to this."}, 403)
            if user and auth.must_set_up_2fa(user) and not request.url.path.startswith(SETUP_PATHS):
                return JSONResponse({"error": "Set up two-step sign-in to continue.", "mfa_setup_required": True}, 403)
            if int(request.headers.get("content-length") or 0) > MAX_BODY:
                return JSONResponse({"error": "File too large (max 12 MB)."}, 413)
            try:
                out = await fn(request, user)
            except HTTPError as e:
                return JSONResponse({"error": e.msg, **e.extra}, e.status)
            except ai.AIError as e:
                return JSONResponse({"error": ai_message(e), "code": e.code}, 503)
            return out if isinstance(out, Response) else JSONResponse(out)
        handler.roles = roles                # read by tests/access_test.py: every route and who may call it
        handler.__qualname__ = handler.__name__ = fn.__name__
        return handler
    return deco


async def body(request) -> dict:
    raw = await request.body()               # also catches chunked uploads that send no Content-Length
    if len(raw) > MAX_BODY:
        raise HTTPError(413, "File too large (max 12 MB).")
    try:
        b = json.loads(raw or b"{}")
        return b if isinstance(b, dict) else {}
    except (ValueError, UnicodeDecodeError):
        raise HTTPError(400, "Invalid request body.")


def pid(request, name="id") -> int:
    try:
        return int(request.path_params[name])
    except (KeyError, ValueError):
        raise HTTPError(404, "Not found.")


def must(row, msg="Not found."):
    if not row:
        raise HTTPError(404, msg)
    return row


def R(path, fn, methods=("GET",)):
    """One route: R("/api/x", handler, ["POST"])."""
    return Route(path, fn, methods=list(methods))
