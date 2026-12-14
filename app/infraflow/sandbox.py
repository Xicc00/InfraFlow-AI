"""The public demo, one copy per visitor (DEMO_SANDBOX, on in demo mode).

Without it every visitor of the public demo works in the same demo company and sees what the others typed during the
day. With it, a browser's first sign-in copies the demo company into a database of its own, and a signed cookie sends
that browser's requests there (main.py's SandboxMiddleware → tenancy.use). The visitor can sign in as each demo person
in turn — the employee submits, the manager approves, Finance pays — inside the same copy, and nobody else sees it.

* The template is the shared demo database. Nobody works in it any more (every browser gets a copy), and the nightly
  demo reset keeps it fresh; copying waits for a running reset (one named lock).
* SQLite: the copy is SQLite's online backup of the file (milliseconds). MySQL: a database `<name>_d_<id>` (covered by
  the `<name>_%` grant deploy/update.sh gives the app), its tables built from the schema and filled with INSERT … SELECT
  on the server. Receipt files are hard links to the template's (no extra space; local file storage only).
* Copies are removed DEMO_SANDBOX_HOURS after they were made (the scheduler's demo_sandboxes job); at most
  DEMO_SANDBOX_MAX exist (making one more removes the oldest); one address may start DEMO_SANDBOX_PER_HOUR an hour.
"""
import contextlib
import hashlib
import hmac
import logging
import os
import re
import secrets
import shutil
import sqlite3
import threading
import time

from . import config, db, shared, tenancy

log = logging.getLogger("infraflow.sandbox")
COOKIE = "infraflow_demo"
ID_RE = re.compile(r"^[a-f0-9]{12}$")
_ready: set = set()
_lock = threading.Lock()


def enabled() -> bool:
    return bool(config.DEMO_MODE and config.DEMO_SANDBOX and not tenancy.multi() and config.FILES_STORAGE == "local")


def home():
    return config.DATA_DIR / "sandboxes"


def _sig(sid: str) -> str:
    return hmac.new(config.SECRET_KEY.encode(), f"demo-sandbox:{sid}".encode(), hashlib.sha256).hexdigest()[:32]


def cookie_value(sid: str) -> str:
    return f"{sid}.{_sig(sid)}"


def _mysql_name(sid: str) -> str:
    return f"{tenancy._base_mysql_db()}_d_{sid}" if config.DATABASE_URL else ""


def tenant(sid: str) -> tenancy.Tenant:
    return tenancy.Tenant(f"demo-{sid}", home() / sid, _mysql_name(sid), config.COMPANY)


def from_cookie(value: str):
    """The visitor's copy named by a cookie: None if the cookie is missing, forged, or the copy was removed."""
    sid, _, sig = (value or "").partition(".")
    if not ID_RE.match(sid) or not hmac.compare_digest(sig, _sig(sid)) or not (home() / sid / "created").is_file():
        return None
    return sid


def open_copy(sid: str) -> tenancy.Tenant:
    """The copy's Tenant, its database checked once per process (schema, audit guard)."""
    t = tenant(sid)
    if sid not in _ready:
        with _lock:
            if sid not in _ready:
                with tenancy.use(t):
                    db.init()
                _ready.add(sid)
    return t


def made(sid: str) -> float:
    """When the copy was made; for a folder still being filled (or left by a crash), when the folder appeared."""
    try:
        return float((home() / sid / "created").read_text())
    except (OSError, ValueError):
        try:
            return (home() / sid).stat().st_mtime
        except OSError:
            return 0.0


def copies() -> list:
    """[(sid, made)] oldest first."""
    if not home().is_dir():
        return []
    return sorted(((p.name, made(p.name)) for p in home().iterdir() if ID_RE.match(p.name)), key=lambda x: x[1])


class Busy(Exception):
    def __init__(self, wait):
        super().__init__("busy")
        self.wait = wait


def create(ip: str) -> str:
    """A new copy of the demo company for one browser; returns its id."""
    wait = shared.window(f"demo-sandbox:{ip}", config.DEMO_SANDBOX_PER_HOUR, 3600)
    if wait:
        raise Busy(wait)
    for sid, _ in copies()[: max(0, len(copies()) - config.DEMO_SANDBOX_MAX + 1)]:
        remove(sid)                                       # the oldest make room
    sid = secrets.token_hex(6)
    t = tenant(sid)
    t.ensure_dirs()
    started = time.monotonic()
    try:
        with tenancy.use(tenancy.DEFAULT), db.named_lock("demo-template"):
            if db.MYSQL:
                _copy_mysql(t)
            else:
                _copy_sqlite(t)
            _link_files(tenancy.DEFAULT.upload_dir, t.upload_dir)
    except Exception:
        remove(sid)
        raise
    (t.root / "created").write_text(str(time.time()))
    open_copy(sid)
    log.info("demo copy %s made in %.0f ms (%s copies)", sid, (time.monotonic() - started) * 1000, len(copies()))
    return sid


def _copy_sqlite(t):
    with contextlib.closing(sqlite3.connect(tenancy.DEFAULT.db_path, timeout=30)) as src, contextlib.closing(sqlite3.connect(t.db_path)) as dst:
        src.backup(dst)
        dst.execute("PRAGMA journal_mode=WAL")


def _copy_mysql(t):
    """Tables from the schema, rows with INSERT … SELECT from the template database (same server), then the audit guard."""
    src = tenancy.DEFAULT.mysql_db.replace("`", "")
    with tenancy.use(t):
        db.mysql_wait()                                   # CREATE DATABASE <name>_d_<id>
        with contextlib.closing(db.MyConn()) as c:
            db.mysql_sync(c)
            c.execute("SET FOREIGN_KEY_CHECKS=0")
            for name, spec in db.model_schema().items():
                have = {r["c"] for r in c.execute("SELECT column_name AS c FROM information_schema.columns WHERE table_schema=? AND table_name=?",
                                                  (src, name)).fetchall()}
                cols = ", ".join(f"`{col['name']}`" for col in spec["cols"] if col["name"] in have)
                if cols:
                    c.execute(f"INSERT INTO `{name}` ({cols}) SELECT {cols} FROM `{src}`.`{name}`")  # nosec B608 # names from the schema
            c.execute("SET FOREIGN_KEY_CHECKS=1")


def _link_files(src, dst):
    if not src.is_dir():
        return
    for p in src.rglob("*"):
        if p.is_file():
            target = dst / p.relative_to(src)
            target.parent.mkdir(parents=True, exist_ok=True)
            try:
                os.link(p, target)
            except OSError:                               # another file system: a copy
                shutil.copy2(p, target)


def remove(sid: str):
    """Delete a copy: its database and folder, and what this process kept for it."""
    if not ID_RE.match(sid):
        return
    t = tenant(sid)
    if db.MYSQL:
        with contextlib.suppress(Exception), contextlib.closing(db.MyConn(database=False)) as c:
            c.execute(f"DROP DATABASE IF EXISTS `{t.mysql_db}`")  # nosec B608 # <name>_d_<12 hex digits>, checked by ID_RE
    db.forget(t.key)
    from . import fx, limits
    for cache in (fx._caches, limits._caches):
        cache.pop(t.key, None)
    _ready.discard(sid)
    shutil.rmtree(t.root, ignore_errors=True)


def sweep() -> dict:
    """The scheduler's demo_sandboxes job: remove copies older than DEMO_SANDBOX_HOURS, and MySQL databases whose folder
    is gone (a crash between the two)."""
    cutoff = time.time() - config.DEMO_SANDBOX_HOURS * 3600
    old = [sid for sid, at in copies() if at < cutoff]
    for sid in old:
        remove(sid)
    orphans = []
    if db.MYSQL:
        prefix = _mysql_name("")
        with contextlib.closing(db.MyConn(database=False)) as c:
            names = [r["n"] for r in c.execute("SELECT schema_name AS n FROM information_schema.schemata WHERE schema_name LIKE ?",
                                               (prefix.replace("_", r"\_") + "%",)).fetchall()]
        for n in names:
            sid = n[len(prefix):]
            if ID_RE.match(sid) and not (home() / sid).exists() and n == _mysql_name(sid):     # folder first, database second
                orphans.append(sid)
                remove(sid)
    return {"removed": len(old) + len(orphans), "kept": len(copies())}
