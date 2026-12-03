"""Shared request plumbing: the @api decorator (sign-in, roles, language, errors), body parsing and small helpers."""
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from .. import ai, auth, i18n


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


def api(*roles):
    """roles=() → public; ('any',) → any signed-in user; otherwise the allowed roles."""
    def deco(fn):
        async def handler(request):
            i18n.set_lang((request.headers.get("x-lang") or "en").lower()[:2])
            user = None
            h = request.headers.get("authorization", "")
            if h.startswith("Bearer "):
                user = auth.user_from_token(h[7:])
            if roles and not user:
                return JSONResponse({"error": "Please sign in again."}, 401)
            if roles and "any" not in roles and user["role"] not in roles:
                return JSONResponse({"error": "You don't have access to this."}, 403)
            if int(request.headers.get("content-length") or 0) > MAX_BODY:
                return JSONResponse({"error": "File too large (max 12 MB)."}, 413)
            try:
                out = await fn(request, user)
            except HTTPError as e:
                return JSONResponse({"error": e.msg, **e.extra}, e.status)
            except ai.AIError as e:
                return JSONResponse({"error": ai_message(e), "code": e.code}, 503)
            return out if isinstance(out, Response) else JSONResponse(out)
        return handler
    return deco


async def body(request) -> dict:
    try:
        b = await request.json()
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
