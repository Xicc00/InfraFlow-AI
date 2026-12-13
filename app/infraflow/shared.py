"""State that every worker must see the same: request counters, AI usage counters, cooldowns, the scheduler's lease.

One process (WEB_CONCURRENCY=1, the default): kept in memory, exactly as before. Several workers or several servers:
in Redis when REDIS_URL is set (fast; redis:// or rediss://, with password), else in the database (table shared_state,
every change in a write transaction). The choice is made once at start: `backend()`.

| use                    | key                         | how                                                       |
| request limits         | rl:<who>:<minute>           | incr; a sliding window from this minute and the last one  |
| AI limits              | ai:<who>:<hour> / ai:day:<d> | incr                                                      |
| demo cooldowns         | cd:<name>                    | add (only if absent) with a time to live                 |
| scheduler              | lease:scheduler              | lease: one holder at a time, renewed every minute         |
"""
import os
import socket
import ssl
import threading
import time
import urllib.parse

from . import config, db

_mem: dict = {}
_lock = threading.Lock()
NODE = f"{socket.gethostname()}:{os.getpid()}"


def backend() -> str:
    if config.REDIS_URL:
        return "redis"
    if config.WORKERS > 1 or config.SHARED_STATE == "db":
        return "db"
    return "memory"


# ---------------------------------------------------------------- Redis (RESP2 over one socket per thread)
class Redis:
    def __init__(self, url):
        u = urllib.parse.urlsplit(url)
        self.host, self.port = u.hostname or "127.0.0.1", u.port or 6379
        self.tls, self.password, self.user = u.scheme == "rediss", urllib.parse.unquote(u.password or ""), urllib.parse.unquote(u.username or "")
        self.db = int((u.path or "/0").lstrip("/") or 0)
        self._local = threading.local()

    def _conn(self):
        s = getattr(self._local, "s", None)
        if s is None:
            raw = socket.create_connection((self.host, self.port), timeout=5)
            s = ssl.create_default_context().wrap_socket(raw, server_hostname=self.host) if self.tls else raw
            self._local.s, self._local.f = s, s.makefile("rb")
            if self.password:
                self._cmd(*(("AUTH", self.user, self.password) if self.user else ("AUTH", self.password)))
            if self.db:
                self._cmd("SELECT", str(self.db))
        return s

    def _read(self):
        f = self._local.f
        line = f.readline()
        if not line:
            raise ConnectionError("redis closed the connection")
        kind, rest = line[:1], line[1:-2]
        if kind == b"+":
            return rest.decode()
        if kind == b"-":
            raise RuntimeError(rest.decode())
        if kind == b":":
            return int(rest)
        if kind == b"$":
            n = int(rest)
            if n < 0:
                return None
            data = f.read(n + 2)[:-2]
            return data.decode()
        if kind == b"*":
            n = int(rest)
            return None if n < 0 else [self._read() for _ in range(n)]
        raise RuntimeError(f"unexpected redis reply {line[:20]!r}")

    def _cmd(self, *args):
        s = self._conn()
        out = b"*%d\r\n" % len(args) + b"".join(b"$%d\r\n%s\r\n" % (len(a.encode()), a.encode()) for a in map(str, args))
        s.sendall(out)
        return self._read()

    def cmd(self, *args):
        try:
            return self._cmd(*args)
        except (OSError, ConnectionError):
            self._local.s = None                    # one reconnect: the server restarted or the connection was idle-closed
            return self._cmd(*args)


_redis = None


def redis():
    global _redis
    if _redis is None:
        _redis = Redis(config.REDIS_URL)
    return _redis


# ---------------------------------------------------------------- the interface
def _k(key: str) -> str:
    """Several companies on one installation: every key carries the company (user 7 of one is not user 7 of another)."""
    from . import tenancy
    t = tenancy.key()
    return f"{t}|{key}" if t and not t.startswith("@") else key


@__import__("contextlib").contextmanager
def _home():
    """The database the shared state lives in: the company's own (one company) or the control database (several)."""
    from . import tenancy
    if tenancy.multi():
        with tenancy.control():
            yield
    else:
        yield
def _db_get(c, key, now):
    r = c.execute("SELECT value, expires FROM shared_state WHERE k=?", (key,)).fetchone()
    return (dict(r) if r else None) if not r or dict(r)["expires"] > now else None


def incr(key: str, ttl: int, by: int = 1) -> int:
    """Add `by` (one); the count starts again after ttl seconds. Returns the new count."""
    b, now, key = backend(), time.time(), _k(key)
    if b == "redis":
        r = redis()
        r.cmd("SET", key, "0", "EX", str(ttl), "NX")
        return int(r.cmd("INCRBY", key, str(by)))
    if b == "db":
        with _home(), db.tx() as c:
            row = _db_get(c, key, now)
            n = (int(row["value"]) if row else 0) + by
            c.execute('INSERT OR REPLACE INTO shared_state(k, value, expires) VALUES(?,?,?)', (key, str(n), row["expires"] if row else now + ttl))
        return n
    with _lock:
        v, exp = _mem.get(key, (0, 0))
        if exp <= now:
            v, exp = 0, now + ttl
        _mem[key] = (int(v) + by, exp)
        return int(v) + by


def get(key: str):
    b, now, key = backend(), time.time(), _k(key)
    if b == "redis":
        return redis().cmd("GET", key)
    if b == "db":
        with _home():
            r = db.q1("SELECT value, expires FROM shared_state WHERE k=?", key)
        return r["value"] if r and r["expires"] > now else None
    with _lock:
        v, exp = _mem.get(key, (None, 0))
        return v if exp > now else None


def add(key: str, ttl: int, value="1") -> bool:
    """Set only if absent (a cooldown, a lock): True when this caller set it."""
    b, now, key = backend(), time.time(), _k(key)
    if b == "redis":
        return redis().cmd("SET", key, value, "EX", str(ttl), "NX") == "OK"
    if b == "db":
        with _home(), db.tx() as c:
            if _db_get(c, key, now):
                return False
            c.execute('INSERT OR REPLACE INTO shared_state(k, value, expires) VALUES(?,?,?)', (key, value, now + ttl))
            return True
    with _lock:
        if _mem.get(key, (None, 0))[1] > now:
            return False
        _mem[key] = (value, now + ttl)
        return True


def delete(key: str):
    b, key = backend(), _k(key)
    if b == "redis":
        redis().cmd("DEL", key)
    elif b == "db":
        with _home():
            db.ex("DELETE FROM shared_state WHERE k=?", key)
    else:
        with _lock:
            _mem.pop(key, None)


def lease(name: str, ttl: int = 90) -> bool:
    """Hold (or renew) a named lease; only one process at a time holds it. Leases always use Redis or the database, because
    processes on other servers must see them too."""
    key, now = f"lease:{name}", time.time()
    if config.REDIS_URL:
        r = redis()
        if r.cmd("SET", key, NODE, "EX", str(ttl), "NX") == "OK":
            return True
        if r.cmd("GET", key) == NODE:
            r.cmd("EXPIRE", key, str(ttl))
            return True
        return False
    with _home(), db.tx() as c:
        row = _db_get(c, key, now)
        if row and row["value"] != NODE:
            return False
        c.execute('INSERT OR REPLACE INTO shared_state(k, value, expires) VALUES(?,?,?)', (key, NODE, now + ttl))
        return True


def sweep():
    """Forget expired database rows (a scheduled job calls this; Redis expires keys by itself)."""
    if not config.REDIS_URL:
        with _home():
            db.ex("DELETE FROM shared_state WHERE expires < ?", time.time())


def window(key: str, limit: int, per: int = 60) -> int:
    """Sliding-window limit across workers: this period's count plus the previous period's, weighted by how much of it
    still overlaps. Returns 0 when allowed, else seconds to wait."""
    now = time.time()
    bucket = int(now // per)
    cur = incr(f"{key}:{bucket}", per * 2)
    prev = int(get(f"{key}:{bucket - 1}") or 0)
    used = cur + prev * (1 - (now % per) / per)
    if used > limit:
        incr(f"{key}:{bucket}", per * 2, by=-1)              # a refused request does not count
        return max(1, int(per - now % per) + 1)
    return 0
