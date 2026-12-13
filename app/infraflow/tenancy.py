"""Tenants: one installation serving many companies (TENANCY=multi), each in a database and folder of its own.

Single (the default): one company, the database and folders in DATA_DIR — exactly as before.
Multi: each company has a subdomain (acme.BASE_DOMAIN) and its own database (SQLite: DATA_DIR/tenants/<slug>/infraflow.db;
MySQL: database <name>_t_<slug>) with its own uploads and backups. A request's subdomain picks the tenant (main.py's
TenantMiddleware) and every query, file and counter of that request uses it — nothing in the code below has to name it.
A separate control database (DATA_DIR/control.db or <name>_control) holds the list of tenants, their plans and billing.

Separate databases rather than a tenant column on every table: a query that forgets a filter cannot leak another
company's data, a company's data can be exported, restored or deleted on its own, and a large customer can be moved to a
server of its own without changing anything.
"""
import contextlib
import contextvars
import pathlib
import re
import threading
import urllib.parse

from . import config

SLUG_RE = re.compile(r"^[a-z][a-z0-9-]{1,28}[a-z0-9]$")
RESERVED = {"www", "api", "app", "admin", "mail", "smtp", "static", "assets", "signup", "billing", "status", "docs", "help", "support",
            "control", "platform", "demo", "test", "infraflow", "root", "dev", "staging"}


def _base_mysql_db() -> str:
    if not config.DATABASE_URL:
        return ""
    return urllib.parse.unquote(urllib.parse.urlsplit(config.DATABASE_URL).path.lstrip("/")) or "infraflow"


class Tenant:
    def __init__(self, slug: str, root: pathlib.Path, mysql_db: str, name: str = ""):
        self.slug, self.root, self.mysql_db, self.name = slug, root, mysql_db, name
        self.record = {}                              # the control database's row (plan, status, billing) while serving a request
        self.db_path = root / "infraflow.db"
        self.upload_dir = root / "uploads"
        self.backup_dir = root / "backups"

    @property
    def key(self) -> str:
        return self.slug

    def ensure_dirs(self):
        for d in (self.root, self.upload_dir):
            d.mkdir(parents=True, exist_ok=True)
        return self

    def __repr__(self):
        return f"<tenant {self.slug or '(single)'}>"


DEFAULT = Tenant("", config.DATA_DIR, _base_mysql_db())
DEFAULT.db_path = config.DB_PATH
DEFAULT.upload_dir = config.UPLOAD_DIR
DEFAULT.backup_dir = config.BACKUP_DIR
CONTROL = Tenant("@control", config.DATA_DIR, (_base_mysql_db() + "_control") if config.DATABASE_URL else "")
CONTROL.db_path = config.DATA_DIR / "control.db"

_current: contextvars.ContextVar = contextvars.ContextVar("tenant", default=None)


def multi() -> bool:
    return config.TENANCY == "multi"


def current() -> Tenant:
    return _current.get() or DEFAULT


def key() -> str:
    return current().key


def get(slug: str, name: str = "") -> Tenant:
    db_name = re.sub(r"[^a-z0-9_]", "_", f"{_base_mysql_db()}_t_{slug}") if config.DATABASE_URL else ""
    return Tenant(slug, config.DATA_DIR / "tenants" / slug, db_name, name)


def company() -> str:
    """The company's name: the tenant's (several companies) or COMPANY from .env."""
    t = current()
    return (t.name or config.COMPANY) if t.slug and not t.slug.startswith("@") else config.COMPANY


def app_url() -> str:
    """The address people open (links in e-mails, sign-in redirects): the company's subdomain, or APP_URL."""
    t = current()
    if multi() and t.slug and not t.slug.startswith("@"):
        return url_for(t.slug).rstrip("/")
    return config.APP_URL.rstrip("/")


@contextlib.contextmanager
def use(t: Tenant):
    token = _current.set(t)
    try:
        yield t
    finally:
        _current.reset(token)


def control():
    """The control database's context (the tenant list, billing; shared state when several companies run here)."""
    return use(CONTROL)


def slug_from_host(host: str):
    """'acme.infraflow.cloud' → 'acme'; the bare domain (or www) → '' (the sign-up site); another host → None."""
    h = (host or "").split(":")[0].lower().rstrip(".")
    base = config.BASE_DOMAIN.lower()
    if not base:
        return None
    if h in (base, f"www.{base}"):
        return ""
    if h.endswith("." + base):
        sub = h[: -len(base) - 1]
        return sub if "." not in sub else None
    return None


def url_for(slug: str) -> str:
    scheme = "http" if config.BASE_DOMAIN.endswith(("localhost", ".test")) or config.BASE_DOMAIN.startswith("127.") else "https"
    port = f":{config.PUBLIC_PORT}" if config.PUBLIC_PORT else ""
    return f"{scheme}://{slug}.{config.BASE_DOMAIN}{port}/" if slug else f"{scheme}://{config.BASE_DOMAIN}{port}/"


def spawn(fn, *args):
    """A background thread that keeps the company of the request that started it (a plain Thread would not)."""
    ctx = contextvars.copy_context()
    t = threading.Thread(target=ctx.run, args=(fn, *args), daemon=True)
    t.start()
    return t


def bound(fn):
    """fn wrapped to run in the current company, for executors and pools."""
    ctx = contextvars.copy_context()
    return lambda *a, **kw: ctx.copy().run(fn, *a, **kw)
