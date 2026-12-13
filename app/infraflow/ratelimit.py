"""Request limits for the API: a sliding one-minute window per signed-in user and per public address.

Stops scripted scraping and runaway clients before they slow the server down for everybody (OWASP API4:2023,
unrestricted resource consumption). With one process the counters live in memory; with several workers or servers they
live in Redis or the database (shared.py), so a client cannot spread its requests over workers to get more;
sign-in guessing has its own, stricter, database-backed limits (auth.py) and AI calls their own (ai.py).
"""
import collections
import ipaddress
import threading
import time

from . import config

WINDOW = 60.0
_hits: dict = collections.defaultdict(collections.deque)
_lock = threading.Lock()
_last_sweep = [0.0]


def _addr(ip: str):
    try:
        return ipaddress.ip_address(ip)
    except ValueError:
        return None


def hit(user_id, ip: str) -> int:
    """Count one request; return 0 if allowed, else the seconds to wait. Requests without a session are counted per
    public address only (a company network may share one address); this machine itself is never limited."""
    a = _addr(ip)
    if not config.RATE_LIMIT_LOCAL and (a is None or a.is_loopback or (user_id is None and not a.is_global)):
        return 0
    from . import tenancy
    key, limit = (f"ip:{ip}", config.API_RATE_ANON_PER_MIN) if user_id is None else (f"u:{tenancy.key()}:{user_id}", config.API_RATE_PER_MIN)
    if limit <= 0:
        return 0
    from . import shared
    if shared.backend() != "memory":                  # several workers: one count for all of them
        return shared.window(f"rl:{key}", limit, int(WINDOW))
    now = time.monotonic()
    with _lock:
        q = _hits[key]
        while q and now - q[0] > WINDOW:
            q.popleft()
        if len(q) >= limit:
            return max(1, int(WINDOW - (now - q[0])) + 1)
        q.append(now)
        if now - _last_sweep[0] > 300:                 # forget idle keys now and then
            for k in [k for k, v in _hits.items() if not v or now - v[-1] > WINDOW]:
                del _hits[k]
            _last_sweep[0] = now
    return 0


def reset():
    with _lock:
        _hits.clear()
