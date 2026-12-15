"""The control database (TENANCY=multi): the list of companies on this installation, their plans and billing.

Each company's own data lives in its own database (tenancy.py); this one holds only who they are, which plan they are
on, until when it is paid and how they pay. It also keeps the shared state of every company (shared.py) so one place
can expire it.

Status of a company:
  trial      — the free pilot, until trial_ends
  active     — paid until paid_until (empty: invoiced by hand, no end)
  past_due   — the last payment failed or the paid period ended; everything still works for BILLING_GRACE_DAYS
  suspended  — not paid after the grace days: people can sign in, export their data and pay, nothing else
  cancelled  — the company stopped; the data stays (exportable) until the vendor deletes it
"""
import contextlib
import datetime as dt
import logging
import secrets
import threading
import time

from . import config, db, tenancy

log = logging.getLogger("infraflow.control")

SCHEMA = """
CREATE TABLE IF NOT EXISTS tenants(
  id INTEGER PRIMARY KEY, slug TEXT UNIQUE NOT NULL, name TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'trial',
  plan TEXT NOT NULL DEFAULT 'pilot', departments INTEGER, seats INTEGER, documents INTEGER,
  trial_ends TEXT, paid_until TEXT, admin_email TEXT, lang TEXT DEFAULT 'en',
  billing_provider TEXT, billing_customer TEXT, billing_key TEXT, billing_subscription TEXT,
  failed_charges INTEGER DEFAULT 0, last_charge_at TEXT, note TEXT, created_at TEXT, updated_at TEXT);
CREATE INDEX IF NOT EXISTS ix_tenants_customer ON tenants(billing_customer);
CREATE TABLE IF NOT EXISTS billing_events(
  id INTEGER PRIMARY KEY, tenant_id INTEGER, provider TEXT NOT NULL, event_id TEXT UNIQUE NOT NULL, kind TEXT,
  amount INTEGER, currency TEXT, status TEXT, detail TEXT, created_at TEXT);
CREATE INDEX IF NOT EXISTS ix_billing_events_tenant ON billing_events(tenant_id);
CREATE TABLE IF NOT EXISTS shared_state(k TEXT PRIMARY KEY, value TEXT, expires REAL);
"""
STATUSES = ("trial", "active", "past_due", "suspended", "cancelled")
BLOCKED = ("suspended", "cancelled")
CACHE_SECONDS = 30                     # other workers see a status change within this time

_lock = threading.Lock()
_records: dict = {}                    # slug → (row, fetched at)
_ready: set = set()                    # companies whose database this process has opened (migrated)
_inited = {"done": False}


class TenantError(Exception):
    def __init__(self, code: str, msg: str = ""):
        super().__init__(msg or code)
        self.code = code


# ---------------------------------------------------------------- the control database
def init():
    """Create (or complete) the control database; called once at start-up when several companies run here."""
    with tenancy.control():
        if db.MYSQL:
            db.mysql_wait()
            with contextlib.closing(db.MyConn()) as c:
                changed = db.mysql_sync(c, db.model_of(SCHEMA))
                if changed:
                    log.info("control database: %s", ", ".join(changed))
        else:
            with contextlib.closing(db.sqlite_connect()) as c:
                c.execute("PRAGMA journal_mode=WAL")
                c.executescript(SCHEMA)
    _inited["done"] = True


def _ensure():
    if not _inited["done"]:
        with db.named_lock("control-init"):
            init()


def today() -> dt.date:
    return db.today()


def _clean(row):
    if not row:
        return None
    r = dict(row)
    r.pop("billing_key", None)             # the sealed card token never leaves this module
    return r


# ---------------------------------------------------------------- reading
def record(slug: str, fresh: bool = False):
    """The company's row (without the card token), cached for a few seconds; None when there is no such company."""
    now = time.monotonic()
    hit = _records.get(slug)
    if hit and not fresh and now - hit[1] < CACHE_SECONDS:
        return hit[0]
    _ensure()
    with tenancy.control():
        row = _clean(db.q1("SELECT * FROM tenants WHERE slug=?", slug))
    _records[slug] = (row, now)
    return row


def forget(slug: str):
    _records.pop(slug, None)


def tenants(status=None) -> list:
    _ensure()
    with tenancy.control():
        if status:
            rows = db.q("SELECT * FROM tenants WHERE status IN (%s) ORDER BY id" % ",".join("?" * len(status)), *status)
        else:
            rows = db.q("SELECT * FROM tenants ORDER BY id")
    return [_clean(r) for r in rows]


def by_customer(provider: str, customer: str):
    with tenancy.control():
        return _clean(db.q1("SELECT * FROM tenants WHERE billing_provider=? AND billing_customer=?", provider, customer))


def billing_key(slug: str) -> str:
    """The stored card token (Toss billing key), unsealed; '' when there is none."""
    from . import sso
    with tenancy.control():
        blob = db.val("SELECT billing_key FROM tenants WHERE slug=?", slug)
    return sso.unseal(blob) if blob else ""


def update(slug: str, **cols):
    if "billing_key" in cols and cols["billing_key"]:
        from . import sso
        cols["billing_key"] = sso.seal(cols["billing_key"])
    cols["updated_at"] = db.now_s()
    with tenancy.control():
        sets = ",".join(f'"{k}"=?' for k in cols)
        db.ex(f"UPDATE tenants SET {sets} WHERE slug=?", *cols.values(), slug)
    forget(slug)
    return record(slug, fresh=True)


def event(slug_or_id, provider: str, event_id: str, kind: str, amount=None, currency="KRW", status="", detail="") -> bool:
    """Record a billing event once; False when this event was already recorded (a webhook sent twice)."""
    import json
    with tenancy.control(), db.tx() as c:
        tid = slug_or_id
        if isinstance(slug_or_id, str):
            r = c.execute("SELECT id FROM tenants WHERE slug=?", (slug_or_id,)).fetchone()
            tid = r["id"] if r else None
        if c.execute("SELECT 1 FROM billing_events WHERE event_id=?", (event_id,)).fetchone():
            return False
        db.insert_on(c, "billing_events", tenant_id=tid, provider=provider, event_id=event_id[:250], kind=kind, amount=amount,
                     currency=currency, status=status, detail=detail if isinstance(detail, str) else json.dumps(detail, ensure_ascii=False)[:4000],
                     created_at=db.now_s())
    return True


def events(slug: str, limit: int = 20, payments_only: bool = False) -> list:
    """Billing events of a company, newest first; payments_only leaves out the operator's own changes."""
    with tenancy.control():
        return db.q(f"""SELECT e.provider, e.kind, e.amount, e.currency, e.status, e.created_at FROM billing_events e
                        JOIN tenants t ON t.id=e.tenant_id WHERE t.slug=? {"AND e.provider<>'platform'" if payments_only else ""}
                        ORDER BY e.id DESC LIMIT ?""", slug, limit)


# ---------------------------------------------------------------- status
def _date(s):
    try:
        return dt.date.fromisoformat(s) if s else None
    except ValueError:
        return None


def effective(row, day=None) -> str:
    """The status as of today, even before the daily billing job has run: a trial or a paid period that ended moves to
    past_due, and to suspended once the grace days are over."""
    if not row:
        return "cancelled"
    s, day = row["status"], day or today()
    if s in BLOCKED:
        return s
    grace = dt.timedelta(days=config.BILLING_GRACE_DAYS)
    end = _date(row["trial_ends"]) if s == "trial" else _date(row["paid_until"])
    if end is None or end >= day:
        return s
    return "past_due" if end + grace >= day else "suspended"


def blocked(row, day=None) -> bool:
    return effective(row, day) in BLOCKED


def ends(row):
    """The last day the company has (trial or paid period); None: no end (invoiced by hand)."""
    if not row:
        return None
    if row["status"] == "trial":
        return row["trial_ends"]
    if row["status"] in BLOCKED:                  # the last day they had, paid or pilot
        return row["paid_until"] or row["trial_ends"]
    return row["paid_until"]


# ---------------------------------------------------------------- opening a company's database
def open_tenant(slug: str, row=None):
    """The company's Tenant, its database created and brought up to date once per process (several workers: one at a time)."""
    row = row or record(slug)
    t = tenancy.get(slug, (row or {}).get("name", ""))
    t.record = row or {}
    if slug in _ready:
        return t
    with _lock, db.named_lock(f"tenant-{slug}"):
        if slug not in _ready:
            with tenancy.use(t):
                t.ensure_dirs()
                db.init()
                from . import fx, servicedesk
                fx.ensure_defaults()
                servicedesk.seed_types()
                if row:
                    db.set_setting("company", row["name"])
            _ready.add(slug)
    return t


def check_slug(slug: str) -> str:
    """'' when the address can be taken, else why not (invalid, reserved, taken)."""
    slug = (slug or "").strip().lower()
    if not tenancy.SLUG_RE.match(slug) or "--" in slug:
        return "invalid"
    if slug in tenancy.RESERVED:
        return "reserved"
    if record(slug, fresh=True):
        return "taken"
    return ""


def create(slug: str, name: str, admin_email: str, admin_name: str, password: str, lang: str = "en", plan: str = "pilot",
           status: str = "trial", trial_days=None, departments=None, seats=None, documents=None, paid_until=None, note="") -> dict:
    """A new company: its row here, then its own database with a first department and the administrator.
    If anything fails after the row is written, the row is removed again (the address stays free)."""
    from . import auth, plan as plan_mod
    slug, name, admin_email = (slug or "").strip().lower(), (name or "").strip()[:120], (admin_email or "").strip().lower()[:200]
    why = check_slug(slug)
    if why:
        raise TenantError(why)
    if not name:
        raise TenantError("name")
    if "@" not in admin_email or "." not in admin_email.split("@")[-1]:
        raise TenantError("email")
    problem = auth.password_problem(password)
    if problem:
        raise TenantError("password", problem)
    if plan not in plan_mod.PLANS or status not in STATUSES:
        raise TenantError("plan")
    days = config.TRIAL_DAYS if trial_days is None else int(trial_days)
    trial_ends = (today() + dt.timedelta(days=days)).isoformat() if status == "trial" else None
    _ensure()
    try:
        with tenancy.control():
            db.insert("tenants", slug=slug, name=name, status=status, plan=plan, departments=departments, seats=seats, documents=documents,
                      trial_ends=trial_ends, paid_until=paid_until, admin_email=admin_email, lang=lang if lang in ("en", "ko", "zh") else "en",
                      billing_customer="cust_" + secrets.token_hex(12), note=note[:500], created_at=db.now_s(), updated_at=db.now_s())
    except Exception as e:                 # two sign-ups for the same address at the same moment
        if record(slug, fresh=True):
            raise TenantError("taken") from e
        raise
    try:
        row = record(slug, fresh=True)
        t = open_tenant(slug, row)
        with tenancy.use(t):
            if not db.val("SELECT COUNT(*) FROM users"):
                dept = db.insert("departments", name="Administration", cost_center="CC-9001", pilot=0)
                db.insert("users", email=admin_email, name=(admin_name or "Administrator").strip()[:120], role="admin", department_id=dept,
                          title="Administrator", pw_hash=auth.hash_pw(password), pilot=0, lang=row["lang"], created_at=db.now_s())
                db.set_setting("pilot_start", today().isoformat())
                db.audit(None, "tenant_created", "system", None, f"company {name} ({slug}) created, plan {plan}, status {status}")
    except Exception:
        log.exception("creating company %s failed; removing it again", slug)
        with tenancy.control():
            db.ex("DELETE FROM tenants WHERE slug=?", slug)
        forget(slug)
        _ready.discard(slug)
        raise
    return record(slug, fresh=True)


def usage(slug: str) -> dict:
    """People, departments and documents of one company (the platform overview)."""
    from . import plan as plan_mod
    row = record(slug)
    t = open_tenant(slug, row)
    with tenancy.use(t):
        return plan_mod.counts()
