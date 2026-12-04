"""SQLite storage. One small file database in DATA_DIR — easy to back up, no extra server.

Schema changes: SCHEMA below is the original (version 0) layout and never changes. Every later change is a numbered
step in MIGRATIONS; the database remembers how far it is (PRAGMA user_version) and init() applies the missing steps
in order, each in its own transaction, after taking a backup (see backup.py). Steps must be safe to re-run.
"""
import contextlib
import datetime as dt
import json
import logging
import sqlite3
import threading

from .config import DB_PATH, TZ_OFFSET_HOURS

log = logging.getLogger("infraflow.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS departments(
  id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL, cost_center TEXT, pilot INTEGER DEFAULT 1,
  manager_id INTEGER, head_id INTEGER);
CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY, email TEXT UNIQUE NOT NULL, name TEXT NOT NULL, role TEXT NOT NULL,
  department_id INTEGER, title TEXT, pw_hash TEXT NOT NULL, pilot INTEGER DEFAULT 0, created_at TEXT);
CREATE TABLE IF NOT EXISTS documents(
  id INTEGER PRIMARY KEY, title TEXT NOT NULL, filename TEXT, kind TEXT NOT NULL, status TEXT DEFAULT 'active',
  chunks INTEGER DEFAULT 0, chars INTEGER DEFAULT 0, uploaded_by INTEGER, created_at TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS chunks(
  id INTEGER PRIMARY KEY, doc_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  ref TEXT, title TEXT, text TEXT, ord INTEGER);
CREATE TABLE IF NOT EXISTS questions(
  id INTEGER PRIMARY KEY, user_id INTEGER, department_id INTEGER, text TEXT, answer TEXT, sources TEXT,
  topic TEXT, found INTEGER, csat TEXT, review TEXT, reviewed_by INTEGER, escalated INTEGER DEFAULT 0,
  provider TEXT, latency_ms INTEGER, created_at TEXT);
CREATE TABLE IF NOT EXISTS tickets(
  id INTEGER PRIMARY KEY, question_id INTEGER, user_id INTEGER, department_id INTEGER, subject TEXT, detail TEXT,
  ai_answer TEXT, status TEXT DEFAULT 'open', answer TEXT, answered_by INTEGER, faq_chunk_id INTEGER,
  seen INTEGER DEFAULT 1, created_at TEXT, answered_at TEXT);
CREATE TABLE IF NOT EXISTS reports(
  id INTEGER PRIMARY KEY, code TEXT UNIQUE, user_id INTEGER, department_id INTEGER, title TEXT, purpose TEXT,
  destination TEXT, overseas INTEGER DEFAULT 0, start_date TEXT, end_date TEXT, cost_center TEXT, preapproval TEXT,
  meals_provided INTEGER DEFAULT 0, note TEXT, status TEXT DEFAULT 'draft', total_krw INTEGER DEFAULT 0,
  ai_rec TEXT, ai_summary TEXT, ai_checks TEXT, ai_feedback INTEGER, seen INTEGER DEFAULT 1,
  submitted_at TEXT, decided_at TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS approvals(
  id INTEGER PRIMARY KEY, report_id INTEGER NOT NULL REFERENCES reports(id) ON DELETE CASCADE, step INTEGER,
  label TEXT, approver_id INTEGER, decision TEXT, comment TEXT, created_at TEXT, decided_at TEXT);
CREATE TABLE IF NOT EXISTS expenses(
  id INTEGER PRIMARY KEY, report_id INTEGER REFERENCES reports(id) ON DELETE SET NULL, user_id INTEGER,
  merchant TEXT, date TEXT, time TEXT, amount REAL, currency TEXT, amount_krw INTEGER, category TEXT, city TEXT,
  nights INTEGER DEFAULT 0, persons INTEGER DEFAULT 1, extra TEXT, receipt TEXT, receipt_hash TEXT, source TEXT,
  checks TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS checks_log(
  id INTEGER PRIMARY KEY, user_id INTEGER, department_id INTEGER, expense_id INTEGER, issues TEXT, passed INTEGER,
  csat TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS embeddings(hash TEXT NOT NULL, model TEXT NOT NULL, vec BLOB NOT NULL, PRIMARY KEY(hash, model));
CREATE TABLE IF NOT EXISTS audit(
  id INTEGER PRIMARY KEY, user_id INTEGER, action TEXT, entity TEXT, entity_id INTEGER, detail TEXT, created_at TEXT);
CREATE INDEX IF NOT EXISTS ix_q_user ON questions(user_id);
CREATE INDEX IF NOT EXISTS ix_e_user ON expenses(user_id);
CREATE INDEX IF NOT EXISTS ix_a_approver ON approvals(approver_id, decision);
"""


def now() -> dt.datetime:
    """Local business time (KST by default), naive."""
    utc = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
    return (utc + dt.timedelta(hours=TZ_OFFSET_HOURS)).replace(microsecond=0)


def now_s() -> str:
    return now().isoformat()


def today() -> dt.date:
    return now().date()


def connect() -> sqlite3.Connection:
    c = sqlite3.connect(DB_PATH, timeout=15, isolation_level=None)       # timeout = busy wait while another write finishes
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON")
    c.execute("PRAGMA synchronous=NORMAL")      # with WAL: safe against crashes, no disk flush on every single write
    c.execute("PRAGMA temp_store=MEMORY")
    return c


_local = threading.local()


def _conn() -> sqlite3.Connection:
    """One connection per thread for single statements (q, q1, ex), opened once instead of on every query.
    Transactions (tx) still get their own connection."""
    c = getattr(_local, "c", None)
    if c is None:
        c = _local.c = connect()
    return c


def columns(c, table) -> set:
    return {r[1] for r in c.execute(f"PRAGMA table_info({table})")}


def add_column(c, table, col, decl):
    if col not in columns(c, table):
        c.execute(f"ALTER TABLE {table} ADD COLUMN {col} {decl}")


def _m1_accounts(c):
    """Accounts: deactivate people who leave, revoke sessions, throttle password guessing."""
    add_column(c, "users", "active", "INTEGER DEFAULT 1")
    add_column(c, "users", "tv", "INTEGER DEFAULT 0")              # token version: +1 signs the user out everywhere
    add_column(c, "users", "pw_changed_at", "TEXT")
    c.execute("CREATE TABLE IF NOT EXISTS revoked_tokens(jti TEXT PRIMARY KEY, exp INTEGER NOT NULL)")
    c.execute("CREATE TABLE IF NOT EXISTS login_failures(key TEXT NOT NULL, at INTEGER NOT NULL)")
    c.execute("CREATE INDEX IF NOT EXISTS ix_login_failures ON login_failures(key, at)")


def _m2_quality(c):
    """Answer quality loop: why an answer was wrong, how it was fixed, regression runs, OCR reads."""
    add_column(c, "questions", "review_reason", "TEXT")
    add_column(c, "questions", "review_note", "TEXT")
    add_column(c, "questions", "reviewed_at", "TEXT")
    add_column(c, "questions", "fix_chunk_id", "INTEGER")
    c.execute("""CREATE TABLE IF NOT EXISTS quality_runs(id INTEGER PRIMARY KEY, kind TEXT NOT NULL, trigger TEXT, total INTEGER,
                 passed INTEGER, detail TEXT, provider TEXT, created_by INTEGER, created_at TEXT)""")
    c.execute("CREATE TABLE IF NOT EXISTS ocr_reads(receipt_hash TEXT PRIMARY KEY, fields TEXT, extra TEXT, model TEXT, created_at TEXT)")
    c.execute("CREATE INDEX IF NOT EXISTS ix_q_review ON questions(review)")


def _m3_finance(c):
    """Finance and policy: exchange rates by date, payment step, travel advance, corporate card, delegates,
    escalation, notifications, privacy acknowledgement."""
    c.execute("""CREATE TABLE IF NOT EXISTS fx_rates(id INTEGER PRIMARY KEY, currency TEXT NOT NULL, valid_from TEXT NOT NULL,
                 krw_per_unit REAL NOT NULL, source TEXT, created_by INTEGER, created_at TEXT, UNIQUE(currency, valid_from))""")
    for col, decl in (("corporate_card", "INTEGER DEFAULT 0"), ("delegate_id", "INTEGER"), ("away_until", "TEXT"), ("lang", "TEXT"),
                      ("privacy_ack", "TEXT")):
        add_column(c, "users", col, decl)
    for col, decl in (("on_behalf_of", "INTEGER"), ("escalated_from", "INTEGER"), ("escalated_at", "TEXT"), ("reminded_at", "TEXT")):
        add_column(c, "approvals", col, decl)
    for col, decl in (("paid_at", "TEXT"), ("paid_by", "INTEGER"), ("payout_krw", "INTEGER"), ("finance_comment", "TEXT"),
                      ("advance_krw", "INTEGER DEFAULT 0"), ("advance_estimate_krw", "INTEGER"), ("advance_status", "TEXT"),
                      ("advance_requested_at", "TEXT"), ("advance_paid_at", "TEXT")):
        add_column(c, "reports", col, decl)
    add_column(c, "expenses", "payment", "TEXT DEFAULT 'personal'")
    c.execute("""CREATE TABLE IF NOT EXISTS notifications(id INTEGER PRIMARY KEY, user_id INTEGER, kind TEXT, subject TEXT, body TEXT,
                 link TEXT, email TEXT, status TEXT, error TEXT, created_at TEXT, sent_at TEXT, read_at TEXT)""")
    c.execute("CREATE INDEX IF NOT EXISTS ix_notifications_user ON notifications(user_id, read_at)")
    c.execute("CREATE INDEX IF NOT EXISTS ix_approvals_open ON approvals(decision, created_at)")


def _m4_notification_values(c):
    """Notifications keep their values, so the bell shows each message in the language the reader uses now."""
    add_column(c, "notifications", "vals", "TEXT")


def _m5_trips(c):
    """Trip pre-approval (§2): the request, its estimate and the Pre-Approval Number the system issues."""
    c.execute("""CREATE TABLE IF NOT EXISTS trip_requests(id INTEGER PRIMARY KEY, code TEXT UNIQUE, user_id INTEGER NOT NULL, department_id INTEGER,
                 purpose TEXT, destination TEXT, overseas INTEGER DEFAULT 0, start_date TEXT, end_date TEXT, travelers INTEGER DEFAULT 1,
                 cost_center TEXT, est_transport INTEGER DEFAULT 0, est_hotel INTEGER DEFAULT 0, est_per_diem INTEGER DEFAULT 0,
                 est_other INTEGER DEFAULT 0, est_total INTEGER DEFAULT 0, status TEXT DEFAULT 'submitted', approver_id INTEGER,
                 on_behalf_of INTEGER, decided_at TEXT, comment TEXT, created_at TEXT, updated_at TEXT)""")
    c.execute("CREATE INDEX IF NOT EXISTS ix_trips_user ON trip_requests(user_id)")
    c.execute("CREATE INDEX IF NOT EXISTS ix_trips_approver ON trip_requests(approver_id, status)")
    # pre-approval numbers typed before v1.3 are kept as approved requests, so existing reports stay valid
    for r in c.execute("""SELECT r.preapproval, r.user_id, r.department_id, r.purpose, r.destination, r.overseas, r.start_date, r.end_date,
                                 r.cost_center, r.created_at FROM reports r WHERE r.preapproval LIKE 'PA-____-___' GROUP BY r.preapproval""").fetchall():
        c.execute("""INSERT OR IGNORE INTO trip_requests(code, user_id, department_id, purpose, destination, overseas, start_date, end_date, cost_center,
                     status, comment, created_at, decided_at, updated_at) VALUES(?,?,?,?,?,?,?,?,?,'approved','Entered before pre-approval was in the system',?,?,?)""",
                  (r[0], r[1], r[2], r[3], r[4], r[5], r[6], r[7], r[8], r[9], r[9], r[9]))


MIGRATIONS = [
    (1, "accounts: deactivation, sign-out everywhere, server-side logout, login throttling", _m1_accounts),
    (2, "answer quality: review reasons and fixes, regression runs, OCR reads", _m2_quality),
    (3, "finance: exchange rates by date, payment step, travel advance, corporate card, delegates, escalation, notifications, privacy", _m3_finance),
    (4, "notifications: shown in the reader's language", _m4_notification_values),
    (5, "trip pre-approval: requests, estimates and system-issued PA numbers", _m5_trips),
]
SCHEMA_VERSION = MIGRATIONS[-1][0]


def version(c=None) -> int:
    if c is None:
        with contextlib.closing(connect()) as c2:
            return c2.execute("PRAGMA user_version").fetchone()[0]
    return c.execute("PRAGMA user_version").fetchone()[0]


def migrate() -> list:
    """Apply the missing schema steps. Two processes may start at once (the HTTP and HTTPS containers share the
    database): each step re-reads the version inside its write transaction, so it runs exactly once."""
    done = []
    with contextlib.closing(connect()) as c:
        v = version(c)
        if v >= SCHEMA_VERSION:
            return done
        if v > 0 or c.execute("SELECT COUNT(*) FROM users").fetchone()[0]:
            from . import backup
            try:
                backup.create(f"before-v{SCHEMA_VERSION}")
            except Exception as e:     # a full disk must not keep the app down; the steps only add columns and tables
                log.warning("pre-migration backup failed: %s", e)
        for n, desc, step in MIGRATIONS:
            c.execute("BEGIN IMMEDIATE")
            try:
                if version(c) >= n:
                    c.execute("COMMIT")
                    continue
                step(c)
                c.execute(f"PRAGMA user_version={n}")
                c.execute("INSERT INTO audit(user_id,action,entity,detail,created_at) VALUES(NULL,'migrate','system',?,?)",
                          (f"database schema v{n}: {desc}", now_s()))
                c.execute("COMMIT")
            except Exception:
                c.execute("ROLLBACK")
                raise
            log.info("database schema v%s: %s", n, desc)
            done.append(n)
    return done


def init():
    with contextlib.closing(connect()) as c:
        c.execute("PRAGMA journal_mode=WAL")
        c.executescript(SCHEMA)
    migrate()


def q(sql: str, *p) -> list:
    return [dict(r) for r in _conn().execute(sql, p).fetchall()]


def q1(sql: str, *p):
    cur = _conn().execute(sql, p)
    r = cur.fetchone()
    cur.close()
    return dict(r) if r else None


def val(sql: str, *p):
    r = q1(sql, *p)
    return next(iter(r.values())) if r else None


def ex(sql: str, *p) -> int:
    """Execute a write; returns lastrowid."""
    return _conn().execute(sql, p).lastrowid


def insert(table: str, **cols) -> int:
    keys = list(cols)
    return ex(f"INSERT INTO {table}({','.join(keys)}) VALUES({','.join('?' * len(keys))})", *[cols[k] for k in keys])


def update(table: str, row_id: int, **cols):
    if not cols:
        return
    sets = ",".join(f"{k}=?" for k in cols)
    ex(f"UPDATE {table} SET {sets} WHERE id=?", *cols.values(), row_id)


@contextlib.contextmanager
def tx():
    c = connect()
    try:
        c.execute("BEGIN IMMEDIATE")
        yield c
        c.execute("COMMIT")
    except Exception:
        c.execute("ROLLBACK")
        raise
    finally:
        c.close()


def get_setting(key: str, default=None):
    r = q1("SELECT value FROM settings WHERE key=?", key)
    if not r:
        return default
    try:
        return json.loads(r["value"])
    except ValueError:
        return r["value"]


def set_setting(key: str, value):
    ex("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
       key, json.dumps(value))


def audit(user_id, action, entity="", entity_id=None, detail=""):
    insert("audit", user_id=user_id, action=action, entity=entity, entity_id=entity_id,
           detail=detail if isinstance(detail, str) else json.dumps(detail, ensure_ascii=False), created_at=now_s())


def jload(s, default=None):
    if s in (None, ""):
        return default
    try:
        return json.loads(s)
    except ValueError:
        return default
