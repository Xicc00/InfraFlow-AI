"""Storage. Two engines, one SQL dialect in the code:

* MySQL 8.4 — production (DATABASE_URL=mysql://…; the Docker setup runs it next to the app).
* SQLite — one file in DATA_DIR when DATABASE_URL is empty (a laptop, the tests).

The app writes SQLite-style SQL through q / q1 / val / ex / insert / update / tx. On MySQL each statement is translated
once and cached: ? → %s, INSERT OR IGNORE → INSERT IGNORE, INSERT OR REPLACE → REPLACE, ON CONFLICT(…) DO UPDATE →
ON DUPLICATE KEY UPDATE; the session runs with ANSI_QUOTES and PIPES_AS_CONCAT, so "quoted" names and || mean the
same as in SQLite; x IS [NOT] ? becomes the null-safe x <=> ?. Column names MySQL reserves ("key", "trigger") are written in double quotes.

Schema: SCHEMA below is the original (version 0) SQLite layout and never changes; every later change is a numbered step
in MIGRATIONS, applied in order inside a transaction after a backup (PRAGMA user_version remembers the step). The MySQL
tables are not written by hand: they are derived from that same SQLite schema (built in memory, then each table, index,
unique constraint and foreign key is translated), and mysql_sync() adds whatever MySQL is missing — one source of truth.
The MySQL version lives in the schema_info table.

Moving to MySQL: on the first start with an empty MySQL database, an existing DATA_DIR/infraflow.db (or a backup file put
there) is brought up to date and copied in table by table, checked row by row count, then renamed *.moved-to-mysql.
"""
import contextlib
import datetime as dt
import decimal
import functools
import hashlib
import json
import logging
import re
import sqlite3
import ssl as ssl_mod
import threading
import time
import urllib.parse

from . import tenancy
from .config import DATABASE_URL, DB_PATH, TZ_OFFSET_HOURS  # noqa: F401 — DB_PATH: the single-company file (scripts); code uses _db_path()


def _db_path():
    """The SQLite file of the current tenant (DATA_DIR/infraflow.db for a single-company installation)."""
    return tenancy.current().db_path

log = logging.getLogger("infraflow.db")
MYSQL = DATABASE_URL.startswith(("mysql://", "mysql+pymysql://"))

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


def _m6_commercial(c):
    """Two-step sign-in (authenticator codes, recovery codes) and a log of AI calls for the plan & usage report."""
    for col, decl in (("totp_secret", "TEXT"), ("totp_pending", "TEXT"), ("totp_enabled", "INTEGER DEFAULT 0"),
                      ("totp_recovery", "TEXT"), ("totp_last", "INTEGER DEFAULT 0")):
        add_column(c, "users", col, decl)
    c.execute("""CREATE TABLE IF NOT EXISTS ai_usage(id INTEGER PRIMARY KEY, user_id INTEGER, department_id INTEGER, provider TEXT,
                 kind TEXT, model TEXT, tokens_in INTEGER DEFAULT 0, tokens_out INTEGER DEFAULT 0, created_at TEXT)""")
    c.execute("CREATE INDEX IF NOT EXISTS ix_ai_usage_at ON ai_usage(created_at)")


def _m7_controls(c):
    """Internal controls: a tamper-evident audit log (hash chain) and project cost centers with an owner who co-signs."""
    add_column(c, "audit", "prev_hash", "TEXT")
    add_column(c, "audit", "hash", "TEXT")
    c.execute("""CREATE TABLE IF NOT EXISTS cost_centers(id INTEGER PRIMARY KEY, code TEXT UNIQUE NOT NULL, name TEXT, owner_id INTEGER,
                 department_id INTEGER, active INTEGER DEFAULT 1, created_at TEXT)""")


def _m8_golden(c):
    """Golden answers the Admin adds: a question and the values a correct answer must contain."""
    c.execute("""CREATE TABLE IF NOT EXISTS golden_qa(id INTEGER PRIMARY KEY, question TEXT NOT NULL, expect TEXT, refs TEXT,
                 active INTEGER DEFAULT 1, created_by INTEGER, created_at TEXT)""")


def _m9_finance_links(c):
    """Corporate cards and their statements, business numbers checked with the tax office, the accounting mapping."""
    c.execute("""CREATE TABLE IF NOT EXISTS corporate_cards(id INTEGER PRIMARY KEY, last4 TEXT NOT NULL, holder_id INTEGER, department_id INTEGER,
                 label TEXT, active INTEGER DEFAULT 1, created_at TEXT)""")
    c.execute("""CREATE TABLE IF NOT EXISTS card_imports(id INTEGER PRIMARY KEY, filename TEXT, period_from TEXT, period_to TEXT, rows INTEGER,
                 matched INTEGER DEFAULT 0, created_by INTEGER, created_at TEXT)""")
    c.execute("""CREATE TABLE IF NOT EXISTS card_transactions(id INTEGER PRIMARY KEY, import_id INTEGER, card_id INTEGER, last4 TEXT, tx_date TEXT,
                 tx_time TEXT, merchant TEXT, amount REAL, currency TEXT, amount_krw INTEGER, approval_no TEXT, biz_no TEXT,
                 status TEXT DEFAULT 'open', expense_id INTEGER, note TEXT, created_at TEXT)""")
    c.execute("CREATE INDEX IF NOT EXISTS ix_card_tx ON card_transactions(card_id, tx_date)")
    c.execute("CREATE TABLE IF NOT EXISTS biz_numbers(biz_no TEXT PRIMARY KEY, status TEXT, tax_type TEXT, checked_at TEXT, detail TEXT)")
    c.execute("""CREATE TABLE IF NOT EXISTS gl_accounts(id INTEGER PRIMARY KEY, category TEXT NOT NULL, dept_kind TEXT NOT NULL, account_code TEXT,
                 account_name TEXT, vat_deductible INTEGER DEFAULT 0, UNIQUE(category, dept_kind))""")
    add_column(c, "departments", "kind", "TEXT DEFAULT 'sga'")
    add_column(c, "expenses", "card_tx_id", "INTEGER")


def _m10_identity(c):
    """Single sign-on (the provider's subject id) and organisation sync (SCIM externalId)."""
    add_column(c, "users", "sso_sub", "TEXT")
    add_column(c, "users", "external_id", "TEXT")


def _m11_chat(c):
    """Chat apps (Slack, Teams, KakaoWork): which chat account is which person, and where to reach them."""
    c.execute("""CREATE TABLE IF NOT EXISTS chat_links(platform TEXT NOT NULL, external_id TEXT NOT NULL, user_id INTEGER NOT NULL, ref TEXT,
                 created_at TEXT, PRIMARY KEY(platform, external_id))""")
    c.execute("CREATE INDEX IF NOT EXISTS ix_chat_links_user ON chat_links(user_id, platform)")


def _m12_shared(c):
    """State every worker sees the same when the app runs as several processes without Redis (shared.py)."""
    c.execute("CREATE TABLE IF NOT EXISTS shared_state(k TEXT PRIMARY KEY, value TEXT, expires REAL)")


def _m13_policy(c):
    """Policy gaps: the car allowance (§7.3) and the travel dates around the business dates when personal days are added (§18)."""
    add_column(c, "users", "car_allowance", "INTEGER DEFAULT 0")
    for table in ("reports", "trip_requests"):
        add_column(c, table, "travel_start", "TEXT")
        add_column(c, table, "travel_end", "TEXT")


def _m14_threads(c):
    """Ask AI conversations: a follow-up question belongs to the thread of the first one and keeps the text it searched for."""
    add_column(c, "questions", "thread_id", "INTEGER")
    add_column(c, "questions", "query", "TEXT")
    c.execute("CREATE INDEX IF NOT EXISTS ix_questions_thread ON questions(user_id, thread_id)")


def _m15_budgets(c):
    """Annual budgets per cost center (a department's or a project's), set by Finance."""
    c.execute("""CREATE TABLE IF NOT EXISTS budgets(id INTEGER PRIMARY KEY, cost_center TEXT NOT NULL, year INTEGER NOT NULL,
                 amount_krw INTEGER NOT NULL, updated_by INTEGER, updated_at TEXT)""")
    c.execute("CREATE UNIQUE INDEX IF NOT EXISTS ux_budgets_cc_year ON budgets(cost_center, year)")


def _m16_service_requests(c):
    """General-affairs requests on forms the Admin desk defines (purchase, supplies, certificates, facilities)."""
    c.execute("""CREATE TABLE IF NOT EXISTS request_types(id INTEGER PRIMARY KEY, "key" TEXT, name TEXT NOT NULL, description TEXT, keywords TEXT,
                 icon TEXT, fields TEXT, approval TEXT DEFAULT 'none', sla_days INTEGER DEFAULT 0, active INTEGER DEFAULT 1, sort INTEGER DEFAULT 0,
                 created_by INTEGER, created_at TEXT, updated_at TEXT)""")
    c.execute("""CREATE TABLE IF NOT EXISTS service_requests(id INTEGER PRIMARY KEY, code TEXT UNIQUE, type_id INTEGER NOT NULL, user_id INTEGER NOT NULL,
                 department_id INTEGER, title TEXT, answers TEXT, status TEXT DEFAULT 'approval', step INTEGER DEFAULT 0, approver_id INTEGER,
                 on_behalf_of INTEGER, history TEXT, assignee_id INTEGER, result_note TEXT, result_file TEXT, seen INTEGER DEFAULT 1,
                 created_at TEXT, updated_at TEXT, done_at TEXT)""")
    c.execute('CREATE UNIQUE INDEX IF NOT EXISTS ux_request_types_key ON request_types("key")')
    c.execute("CREATE INDEX IF NOT EXISTS ix_service_requests_user ON service_requests(user_id, status)")
    c.execute("CREATE INDEX IF NOT EXISTS ix_service_requests_approver ON service_requests(approver_id, status)")


def _m17_mail_receipts(c):
    """Receipts forwarded by e-mail: each message handled once, with what came of it."""
    c.execute("""CREATE TABLE IF NOT EXISTS mail_receipts(id INTEGER PRIMARY KEY, message_id TEXT, sender TEXT, subject TEXT, user_id INTEGER,
                 status TEXT, detail TEXT, expense_ids TEXT, created_at TEXT)""")
    c.execute("CREATE UNIQUE INDEX IF NOT EXISTS ux_mail_receipts_message ON mail_receipts(message_id)")


def _m18_push(c):
    """Push notifications: one subscription per person and browser (endpoint + the browser's key and auth secret)."""
    c.execute("""CREATE TABLE IF NOT EXISTS push_subscriptions(id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, endpoint TEXT NOT NULL,
                 endpoint_hash TEXT NOT NULL, p256dh TEXT NOT NULL, auth TEXT NOT NULL, agent TEXT, created_at TEXT, last_ok TEXT,
                 failures INTEGER DEFAULT 0)""")
    c.execute("CREATE UNIQUE INDEX IF NOT EXISTS ux_push_endpoint ON push_subscriptions(endpoint_hash)")   # endpoints are long: keyed by hash
    c.execute("CREATE INDEX IF NOT EXISTS ix_push_user ON push_subscriptions(user_id)")


MIGRATIONS = [
    (1, "accounts: deactivation, sign-out everywhere, server-side logout, login throttling", _m1_accounts),
    (2, "answer quality: review reasons and fixes, regression runs, OCR reads", _m2_quality),
    (3, "finance: exchange rates by date, payment step, travel advance, corporate card, delegates, escalation, notifications, privacy", _m3_finance),
    (4, "notifications: shown in the reader's language", _m4_notification_values),
    (5, "trip pre-approval: requests, estimates and system-issued PA numbers", _m5_trips),
    (6, "two-step sign-in and an AI usage log for plan reports", _m6_commercial),
    (7, "internal controls: tamper-evident audit log, project cost centers", _m7_controls),
    (8, "golden answers: questions with the values a correct answer must contain", _m8_golden),
    (9, "finance links: corporate cards and statements, business numbers, accounting mapping", _m9_finance_links),
    (10, "identity: single sign-on subject and SCIM external id", _m10_identity),
    (11, "chat apps: linked Slack, Teams and KakaoWork accounts", _m11_chat),
    (12, "several workers: shared counters, cooldowns and the scheduler lease", _m12_shared),
    (13, "policy: car allowance, personal days around a business trip", _m13_policy),
    (14, "Ask AI: follow-up questions in one conversation", _m14_threads),
    (15, "annual budgets per cost center", _m15_budgets),
    (16, "general-affairs requests on forms", _m16_service_requests),
    (17, "receipts forwarded by e-mail", _m17_mail_receipts),
    (18, "push notifications to phones and computers", _m18_push),
]
SCHEMA_VERSION = MIGRATIONS[-1][0]


# ================================================================== SQLite
def sqlite_connect(path=None) -> sqlite3.Connection:
    target = path or _db_path()
    if path is None:
        __import__("pathlib").Path(target).parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(target, timeout=15, isolation_level=None)   # timeout = busy wait while another write finishes
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON")
    c.execute("PRAGMA synchronous=NORMAL")      # with WAL: safe against crashes, no disk flush on every single write
    c.execute("PRAGMA temp_store=MEMORY")
    return c


def sqlite_version(c) -> int:
    return c.execute("PRAGMA user_version").fetchone()[0]


def sqlite_migrate(c, backup_first=True, quiet=False) -> list:
    """Apply the missing schema steps to a SQLite database. Each step re-reads the version inside its write transaction,
    so two processes starting at once run it exactly once."""
    done = []
    v = sqlite_version(c)
    if v >= SCHEMA_VERSION:
        return done
    if backup_first and (v > 0 or c.execute("SELECT COUNT(*) FROM users").fetchone()[0]):
        from . import backup
        try:
            backup.create(f"before-v{SCHEMA_VERSION}")
        except Exception as e:     # a full disk must not keep the app down; the steps only add columns and tables
            log.warning("pre-migration backup failed: %s", e)
    for n, desc, step in MIGRATIONS:
        c.execute("BEGIN IMMEDIATE")
        try:
            if sqlite_version(c) >= n:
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
        if not quiet:
            log.info("database schema v%s: %s", n, desc)
        done.append(n)
    return done


def sqlite_prepare(c, quiet=False):
    """Create the SQLite tables and bring them to SCHEMA_VERSION (used for imports, backups and the model schema)."""
    c.executescript(SCHEMA)
    return sqlite_migrate(c, backup_first=False, quiet=quiet)


# ================================================================== MySQL
SQL_MODE = "STRICT_TRANS_TABLES,NO_ZERO_IN_DATE,NO_ZERO_DATE,NO_ENGINE_SUBSTITUTION,ANSI_QUOTES,PIPES_AS_CONCAT"
COLLATION = "utf8mb4_0900_as_ci"        # case-insensitive like SQLite's LIKE, accent-sensitive, all of Korean/Chinese
WRITE_LOCK = "infraflow_write"          # transactions take it, so they run one at a time (as SQLite's BEGIN IMMEDIATE)


def write_lock() -> str:
    """The write lock of the current company's database (MySQL lock names are server-wide; at most 64 characters)."""
    k = tenancy.key()
    return WRITE_LOCK if not k else f"{WRITE_LOCK}_{re.sub(r'[^A-Za-z0-9_]', '_', k)}"[:64]


def mysql_params(url=None, database=True) -> dict:
    u = urllib.parse.urlsplit(url or DATABASE_URL)
    qs = dict(urllib.parse.parse_qsl(u.query))
    p = {"host": u.hostname or "127.0.0.1", "port": u.port or 3306, "user": urllib.parse.unquote(u.username or "root"),
         "password": urllib.parse.unquote(u.password or ""), "charset": "utf8mb4", "collation": COLLATION, "autocommit": True,
         "connect_timeout": 10, "read_timeout": 120, "write_timeout": 120, "init_command": f"SET SESSION sql_mode='{SQL_MODE}'"}
    if database:
        p["database"] = (tenancy.current().mysql_db if url is None else "") or urllib.parse.unquote(u.path.lstrip("/")) or "infraflow"
    mode = qs.get("ssl", "on").lower()
    if mode in ("verify", "verify_identity", "required"):        # managed databases (e.g. Alibaba Cloud RDS) with a real certificate
        ctx = ssl_mod.create_default_context(cafile=qs.get("ssl_ca"))
        p["ssl"] = ctx
    elif mode not in ("off", "0", "false", "disabled"):           # default: encrypted, certificate not checked (the Docker network)
        ctx = ssl_mod.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl_mod.CERT_NONE
        p["ssl"] = ctx
    return p


def mysql_database_name() -> str:
    return mysql_params()["database"]


def _num(v):
    d = decimal.Decimal(v if isinstance(v, str) else v.decode())
    return int(d) if d == d.to_integral_value() else float(d)


@functools.lru_cache(maxsize=1)
def _conversions():
    from pymysql.constants import FIELD_TYPE
    from pymysql.converters import conversions
    return {**conversions, FIELD_TYPE.DECIMAL: _num, FIELD_TYPE.NEWDECIMAL: _num}   # SUM()/AVG() come back as DECIMAL


_STR = re.compile(r"'(?:[^']|'')*'")


@functools.lru_cache(maxsize=4096)
def to_mysql(sql: str, has_params: bool) -> str:
    """SQLite-style statement → MySQL (see the module docstring)."""
    s = re.sub(r"\bINSERT\s+OR\s+IGNORE\b", "INSERT IGNORE", sql, flags=re.I)
    s = re.sub(r"\bINSERT\s+OR\s+REPLACE\b", "REPLACE", s, flags=re.I)
    if re.search(r"\bON\s+CONFLICT\b[^;]*?\bDO\s+NOTHING\b", s, re.I):
        s = re.sub(r"\s*\bON\s+CONFLICT\b[^;]*?\bDO\s+NOTHING\b", "", s, flags=re.I)
        s = re.sub(r"^\s*INSERT\b(?!\s+IGNORE)", "INSERT IGNORE", s, flags=re.I)
    s = re.sub(r"\s*\bON\s+CONFLICT\s*\([^)]*\)\s*DO\s+UPDATE\s+SET\b", " AS excluded ON DUPLICATE KEY UPDATE", s, flags=re.I)
    s = re.sub(r"([\w.\"]+)\s+IS\s+NOT\s+\?", r"NOT (\1 <=> ?)", s, flags=re.I)     # SQLite's null-safe comparisons
    s = re.sub(r"([\w.\"]+)\s+IS\s+\?", r"\1 <=> ?", s, flags=re.I)
    if not has_params:
        return s
    out, pos = [], 0
    for m in _STR.finditer(s):                     # ? → %s outside string literals; % → %% everywhere (PyMySQL formats with %)
        out.append(s[pos:m.start()].replace("%", "%%").replace("?", "%s"))
        out.append(m.group(0).replace("%", "%%"))
        pos = m.end()
    out.append(s[pos:].replace("%", "%%").replace("?", "%s"))
    return "".join(out)


class Row(dict):
    """A result row: row["name"] like a dict, row[0] by position like sqlite3.Row."""
    __slots__ = ()

    def __getitem__(self, k):
        if isinstance(k, int):
            return list(self.values())[k]
        return dict.__getitem__(self, k)


class MyCursor:
    def __init__(self, cur):
        self.cur = cur
        self.cols = [d[0] for d in cur.description] if cur.description else []

    lastrowid = property(lambda self: self.cur.lastrowid)
    rowcount = property(lambda self: self.cur.rowcount)

    def fetchone(self):
        r = self.cur.fetchone()
        return Row(zip(self.cols, r)) if r is not None else None

    def fetchall(self):
        return [Row(zip(self.cols, r)) for r in self.cur.fetchall()]

    def __iter__(self):
        return iter(self.fetchall())

    def close(self):
        self.cur.close()


class MyConn:
    """A MySQL connection with the sqlite3.Connection methods the app uses (execute, executemany, close)."""

    def __init__(self, database=True):
        import pymysql
        self.database = database
        self.params = mysql_params(database=database)          # this tenant's database, also after a reconnect
        self.raw = pymysql.connect(**self.params, conv=_conversions())
        self.used = time.monotonic()
        self.in_tx = False

    def execute(self, sql, params=()):
        """Run one statement. If the server dropped the connection (MySQL restart, RDS fail-over, idle timeout), reconnect
        at once instead of failing every request until the idle check runs, and run the statement again when that is
        safe: always if it never reached the server (gone away / closed), only for reads if it was lost on the way.
        Inside a transaction nothing is retried: the transaction is gone with the connection."""
        import pymysql
        params = tuple(params) if params else None
        q = to_mysql(sql, params is not None)
        word = q.lstrip()[:16].upper()
        for attempt in (1, 2):
            cur = self.raw.cursor()
            try:
                cur.execute(q, params)
            except (pymysql.err.OperationalError, pymysql.err.InterfaceError) as e:
                code = e.args[0] if e.args and isinstance(e.args[0], int) else 0
                never_sent = isinstance(e, pymysql.err.InterfaceError) or code in (2006, 2003)
                if not (never_sent or code in (2013, 2055)):
                    raise                                   # a real SQL error, not a lost connection
                was_tx = self.in_tx
                self.reconnect()
                if attempt == 2 or was_tx or not (never_sent or word.startswith(("SELECT", "SHOW", "WITH"))):
                    raise
                log.warning("MySQL connection lost (%s); reconnected and running the statement again", code or type(e).__name__)
                continue
            self.used = time.monotonic()
            if word.startswith("START TRANSACTION"):
                self.in_tx = True
            elif word.startswith(("COMMIT", "ROLLBACK")):
                self.in_tx = False
            return MyCursor(cur)

    def reconnect(self):
        import pymysql
        with contextlib.suppress(Exception):
            self.raw.close()
        self.raw = pymysql.connect(**self.params, conv=_conversions())
        self.used = time.monotonic()
        self.in_tx = False

    def executemany(self, sql, seq):
        cur = self.raw.cursor()
        cur.executemany(to_mysql(sql, True), [tuple(r) for r in seq])
        return MyCursor(cur)

    def fresh(self):
        """Idle connections are dropped by the server after a while: check before reuse."""
        if time.monotonic() - self.used > 60:
            self.raw.ping(reconnect=True)
            self.raw.query(f"SET SESSION sql_mode='{SQL_MODE}'")
        return self

    def close(self):
        with contextlib.suppress(Exception):
            self.raw.close()


def mysql_wait(seconds=180, create=True):
    """At start-up the database container may still be starting. Creates the current company's database unless create=False."""
    import pymysql
    deadline = time.monotonic() + seconds
    while True:
        try:
            c = MyConn(database=False)
            if not create:
                c.close()
                return
            try:
                name = mysql_database_name().replace("`", "")
                c.execute(f"CREATE DATABASE IF NOT EXISTS `{name}` CHARACTER SET utf8mb4 COLLATE {COLLATION}")
            except pymysql.err.OperationalError as e:    # no CREATE right: the database must exist already (Docker creates it)
                log.debug("create database: %s", e)
            c.close()
            return
        except pymysql.err.OperationalError as e:
            if time.monotonic() > deadline:
                raise
            log.info("waiting for MySQL (%s)", e.args[-1] if e.args else e)
            time.sleep(2)


@functools.lru_cache(maxsize=1)
def model_schema() -> dict:
    """The current schema as SQLite builds it (SCHEMA + MIGRATIONS, in memory): {table: {cols, pk, uniques, indexes, fks}}."""
    return model_of(None)


def model_of(sql=None) -> dict:
    """The tables a schema script builds (None: the app's own SCHEMA + MIGRATIONS), read back from SQLite."""
    with contextlib.closing(sqlite3.connect(":memory:", isolation_level=None)) as c:
        c.row_factory = sqlite3.Row
        if sql is None:
            sqlite_prepare(c, quiet=True)
        else:
            c.executescript(sql)
        out = {}
        for (t,) in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY rowid").fetchall():
            cols = [dict(r) for r in c.execute(f'PRAGMA table_info("{t}")')]
            uniques, indexes = [], []
            for ix in c.execute(f'PRAGMA index_list("{t}")').fetchall():
                names = [r["name"] for r in c.execute(f'PRAGMA index_info("{ix["name"]}")')]
                if ix["origin"] == "u":
                    uniques.append(names)
                elif ix["origin"] == "c":
                    indexes.append((ix["name"], names, bool(ix["unique"])))
            fks = [dict(r) for r in c.execute(f'PRAGMA foreign_key_list("{t}")')]
            pk = [r["name"] for r in sorted((x for x in cols if x["pk"]), key=lambda x: x["pk"])]
            out[t] = {"cols": cols, "pk": pk, "uniques": uniques, "indexes": indexes, "fks": fks}
        return out


def _mysql_type(t, col, keyed):
    decl = (col["type"] or "").upper()
    if t["pk"] == [col["name"]] and decl == "INTEGER":
        return "BIGINT NOT NULL AUTO_INCREMENT"
    base = {"INTEGER": "BIGINT", "REAL": "DOUBLE", "BLOB": "LONGBLOB"}.get(decl)
    if base is None:            # TEXT: short and indexable where it is a key or has a default, otherwise up to 16 MB
        base = "VARCHAR(255)" if (col["name"] in keyed or col["dflt_value"] is not None) else "MEDIUMTEXT"
    if col["notnull"] or col["name"] in t["pk"]:
        base += " NOT NULL"
    if col["dflt_value"] is not None:
        base += f" DEFAULT {col['dflt_value']}"
    return base


def _keyed(t):
    k = set(t["pk"])
    for u in t["uniques"]:
        k.update(u)
    for _, names, _ in t["indexes"]:
        k.update(names)
    return k


def mysql_create_table(name, t) -> str:
    keyed = _keyed(t)
    parts = [f"`{c['name']}` {_mysql_type(t, c, keyed)}" for c in t["cols"]]
    if t["pk"]:
        parts.append("PRIMARY KEY (" + ", ".join(f"`{x}`" for x in t["pk"]) + ")")
    for u in t["uniques"]:
        parts.append(f"UNIQUE KEY `ux_{name}_{'_'.join(u)}` (" + ", ".join(f"`{x}`" for x in u) + ")")
    return (f"CREATE TABLE IF NOT EXISTS `{name}` (\n  " + ",\n  ".join(parts) +
            f"\n) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE={COLLATION} ROW_FORMAT=DYNAMIC")


def mysql_sync(c, model=None) -> list:
    """Make the MySQL tables match the model schema: create missing tables, columns, indexes and foreign keys.
    Never drops or changes anything that is there."""
    db_name = mysql_database_name()
    have = lambda sql, *a: c.execute(sql, (db_name, *a)).fetchone() is not None   # noqa: E731
    model, done = model or model_schema(), []
    for name, t in model.items():
        if not have("SELECT 1 FROM information_schema.tables WHERE table_schema=? AND table_name=?", name):
            c.execute(mysql_create_table(name, t))
            done.append(f"table {name}")
            continue
        keyed = _keyed(t)
        for col in t["cols"]:
            if not have("SELECT 1 FROM information_schema.columns WHERE table_schema=? AND table_name=? AND column_name=?", name, col["name"]):
                c.execute(f"ALTER TABLE `{name}` ADD COLUMN `{col['name']}` {_mysql_type(t, col, keyed)}")
                done.append(f"column {name}.{col['name']}")
    for name, t in model.items():
        for ix, names, unique in t["indexes"]:
            if not have("SELECT 1 FROM information_schema.statistics WHERE table_schema=? AND table_name=? AND index_name=?", name, ix):
                c.execute(f"CREATE {'UNIQUE ' if unique else ''}INDEX `{ix}` ON `{name}` (" + ", ".join(f"`{x}`" for x in names) + ")")
                done.append(f"index {ix}")
        for fk in t["fks"]:
            fk_name = f"fk_{name}_{fk['from']}"
            if not have("SELECT 1 FROM information_schema.table_constraints WHERE table_schema=? AND table_name=? AND constraint_name=?", name, fk_name):
                on_delete = f" ON DELETE {fk['on_delete']}" if fk["on_delete"] and fk["on_delete"] != "NO ACTION" else ""
                c.execute(f"ALTER TABLE `{name}` ADD CONSTRAINT `{fk_name}` FOREIGN KEY (`{fk['from']}`) "
                          f"REFERENCES `{fk['table']}` (`{fk['to'] or 'id'}`){on_delete}")
                done.append(f"foreign key {fk_name}")
    c.execute("CREATE TABLE IF NOT EXISTS schema_info(version INT NOT NULL) ENGINE=InnoDB")
    if c.execute("SELECT COUNT(*) AS n FROM schema_info").fetchone()["n"] == 0:
        c.execute("INSERT INTO schema_info(version) VALUES(0)")
    return done


def mysql_version(c) -> int:
    try:
        r = c.execute("SELECT version FROM schema_info").fetchone()
        return int(r["version"]) if r else 0
    except Exception:
        return 0


def copy_tables(src, dst, tables=None) -> dict:
    """Copy every row of the model tables from src to dst (dst empty; on MySQL with FOREIGN_KEY_CHECKS=0). Returns {table: rows}."""
    counts = {}
    model = model_schema()
    if True:
        for name, t in model.items():
            if tables and name not in tables:
                continue
            cols = [c["name"] for c in t["cols"]]
            src_cols = {r[1] for r in src.execute(f'PRAGMA table_info("{name}")')} if isinstance(src, sqlite3.Connection) else None
            if src_cols is not None:
                if not src_cols:
                    continue
                cols = [c for c in cols if c in src_cols]
            sel = ", ".join(f'"{c}"' for c in cols)
            rows = src.execute(f'SELECT {sel} FROM "{name}"').fetchall()  # nosec B608 # table names from the app's own schema, never from a request
            if rows:
                sql = f'INSERT INTO "{name}" ({sel}) VALUES ({",".join("?" * len(cols))})'
                for i in range(0, len(rows), 500):
                    dst.executemany(sql, [tuple(r[c] for c in cols) for r in rows[i:i + 500]])
            counts[name] = len(rows)
    return counts


def import_sqlite(path, conn=None, replace=False):
    """Copy a SQLite database (the old live file or a backup) into MySQL, whose tables must all be empty — or, with
    replace=True (restoring a backup), are emptied first. Works on a copy brought to the current schema, so the file itself
    stays exactly as it was. All or nothing; afterwards the row counts are compared table by table.
    Returns {table: rows}, or None when MySQL already holds data and replace is False (nothing is changed)."""
    import pathlib
    import tempfile
    with tempfile.TemporaryDirectory(dir=pathlib.Path(_db_path()).parent) as tmpd:
        copy = pathlib.Path(tmpd) / "import.db"
        with contextlib.closing(sqlite3.connect(path)) as orig, contextlib.closing(sqlite3.connect(copy)) as dst:
            orig.backup(dst)                              # consistent, including anything still in the -wal file
        with contextlib.closing(sqlite_connect(copy)) as src:
            sqlite_prepare(src)
            c = conn or MyConn()
            try:
                c.execute(f"SELECT GET_LOCK('{write_lock()}', 60)")
                busy = [t for t in model_schema() if c.execute(f'SELECT 1 FROM "{t}" LIMIT 1').fetchone()]  # nosec B608 # table names from the app's own schema, never from a request
                if busy and not replace:
                    log.warning("not importing %s: MySQL already has data in %s", path, ", ".join(busy))
                    return None
                c.execute("SET FOREIGN_KEY_CHECKS=0")          # this session only: tables are filled in any order
                if "audit" in busy:
                    audit_guard(False, c)                      # a restore replaces the audit log too (DROP TRIGGER commits: before the transaction)
                c.execute("START TRANSACTION")
                try:
                    for t in busy:
                        c.execute(f'DELETE FROM "{t}"')       # nosec B608 # table names from the app's own schema, never from a request; not TRUNCATE: that would end the transaction
                    counts = copy_tables(src, c)
                    for name, n in counts.items():
                        got = c.execute(f'SELECT COUNT(*) AS n FROM "{name}"').fetchone()["n"]  # nosec B608 # table names from the app's own schema, never from a request
                        if got != n:
                            raise RuntimeError(f"import check failed for {name}: {got} rows in MySQL, {n} in the file")
                    c.execute("COMMIT")
                except Exception:
                    c.execute("ROLLBACK")
                    raise
                finally:
                    if "audit" in busy:
                        audit_guard(True, c)
            finally:
                with contextlib.suppress(Exception):
                    c.execute("SET FOREIGN_KEY_CHECKS=1")
                    c.execute(f"SELECT RELEASE_LOCK('{write_lock()}')")
                if conn is None:
                    c.close()
    return counts


def _mysql_init():
    import pathlib
    mysql_wait()
    with contextlib.closing(MyConn()) as c:
        c.execute(f"SELECT GET_LOCK('{write_lock()}', 60)")       # two app processes may start together
        try:
            changed = mysql_sync(c)
            if changed:
                log.info("MySQL schema: %s", ", ".join(changed))
            if mysql_version(c) < SCHEMA_VERSION:
                c.execute("UPDATE schema_info SET version=?", (SCHEMA_VERSION,))
            empty = c.execute("SELECT COUNT(*) AS n FROM users").fetchone()["n"] == 0
        finally:
            c.execute(f"SELECT RELEASE_LOCK('{write_lock()}')")
        src = pathlib.Path(_db_path())
        if not (empty and src.is_file() and src.stat().st_size > 0):
            return
        try:
            counts = import_sqlite(src, c)
        except Exception as e:
            raise RuntimeError(f"could not move {src} into MySQL ({e}). MySQL is unchanged; fix the file or move it away, "
                               "then start again.") from e
        if counts is None:
            return
        moved = src.with_name(f"{src.name}.moved-to-mysql-{now():%Y%m%d-%H%M%S}")
        src.rename(moved)                       # kept, unchanged: the way back, and proof of what was moved
        for extra in ("-wal", "-shm"):
            with contextlib.suppress(OSError):
                pathlib.Path(f"{src}{extra}").rename(f"{moved}{extra}")
        total = sum(counts.values())
        c.execute("INSERT INTO audit(user_id,action,entity,detail,created_at) VALUES(NULL,'migrate','system',?,?)",
                  (f"moved to MySQL: {total} rows in {len(counts)} tables from {src.name} (kept as {moved.name})", now_s()))
        log.info("moved %s rows from %s into MySQL; the file is kept as %s", total, src.name, moved.name)


def table_columns(table) -> set:
    """Column names of a table, on either engine."""
    if MYSQL:
        return {r["c"] for r in q("SELECT column_name AS c FROM information_schema.columns WHERE table_schema=? AND table_name=?",
                                  mysql_database_name(), table)}
    with contextlib.closing(sqlite_connect()) as c:
        return columns(c, table)


# ================================================================== the API the app uses
def connect():
    return MyConn() if MYSQL else sqlite_connect()


_local = threading.local()


def _conns() -> dict:
    d = getattr(_local, "conns", None)
    if d is None:
        d = _local.conns = {}
    return d


CONN_KEEP = 4      # connections a thread keeps open: for the companies (or demo copies) it served last, not for every one


def _keep(d: dict, k, c):
    """Put c last in the thread's cache and close the least recently used beyond CONN_KEEP (many companies or demo copies
    on one server would otherwise keep a connection each in every thread)."""
    d[k] = c
    while len(d) > CONN_KEEP:
        with contextlib.suppress(Exception):
            d.pop(next(iter(d))).close()


def _conn():
    """One connection per thread and tenant for single statements (q, q1, ex), opened once instead of on every query.
    Transactions (tx) get their own connection."""
    d, k = _conns(), tenancy.key()
    c = d.pop(k, None)
    if c is None:
        c = connect()
    elif MYSQL:
        c.fresh()
    _keep(d, k, c)
    return c


def forget(key: str):
    """A company or demo copy that was removed: drop what this process keeps for it (its connections in this thread,
    the audit-guard state). Other threads close theirs as they serve other companies (CONN_KEEP)."""
    for d in (_conns(), _local.__dict__.get("spares", {})):
        c = d.pop(key, None)
        if c is not None:
            with contextlib.suppress(Exception):
                c.close()
    _guard_state.pop(key, None)


def engine() -> str:
    return "mysql" if MYSQL else "sqlite"


def info() -> dict:
    """What Settings shows about the database."""
    if MYSQL:
        p = mysql_params()
        server = val("SELECT VERSION() AS v")
        size = val("""SELECT COALESCE(SUM(data_length + index_length), 0) AS n FROM information_schema.tables
                      WHERE table_schema=?""", p["database"])
        sock = getattr(_conn().raw, "_sock", None)
        return {"engine": "MySQL", "server": server, "where": f"{p['host']}:{p['port']}/{p['database']}", "size": size,
                "tls": isinstance(sock, ssl_mod.SSLSocket), "schema_version": version()}
    import pathlib
    p = pathlib.Path(_db_path())
    return {"engine": "SQLite", "server": sqlite3.sqlite_version, "where": p.name, "size": p.stat().st_size if p.exists() else 0,
            "tls": None, "schema_version": version()}


def version(c=None) -> int:
    if MYSQL:
        if c is not None:
            return mysql_version(c)
        with contextlib.closing(MyConn()) as c2:
            return mysql_version(c2)
    if c is None:
        with contextlib.closing(sqlite_connect()) as c2:
            return sqlite_version(c2)
    return sqlite_version(c)


def migrate() -> list:
    if MYSQL:
        _mysql_init()
        return []
    with contextlib.closing(sqlite_connect()) as c:
        return sqlite_migrate(c)


@contextlib.contextmanager
def named_lock(name: str, timeout: int = 180):
    """One process at a time, across workers (a lock file in the data folder) and, on MySQL, across servers (GET_LOCK)."""
    import pathlib
    from .config import DATA_DIR
    f = open(pathlib.Path(DATA_DIR) / f".{re.sub(r'[^A-Za-z0-9_-]', '_', name)}.lock", "a+")
    lock = ("infraflow_" + re.sub(r"[^A-Za-z0-9_]", "_", name))[:64]          # MySQL lock names: at most 64 characters
    try:
        try:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX)
        except ImportError:                                   # Windows laptop: one process anyway
            pass
        c = None
        if MYSQL:
            mysql_wait(create=False)
            c = MyConn(database=False)                         # a server-wide lock: no database needed
            c.execute(f"SELECT GET_LOCK('{lock}', {int(timeout)}) AS got")
        try:
            yield
        finally:
            if c is not None:
                with contextlib.suppress(Exception):
                    c.execute(f"SELECT RELEASE_LOCK('{lock}')")
                c.close()
    finally:
        f.close()                                             # closing the file releases the flock


def init():
    if MYSQL:
        _mysql_init()
    else:
        with contextlib.closing(sqlite_connect()) as c:
            c.execute("PRAGMA journal_mode=WAL")
            c.executescript(SCHEMA)
        migrate()
    with tx() as c:
        seal_audit(c)
    audit_guard(True)


def q(sql: str, *p) -> list:
    cur = _conn().execute(sql, p)
    try:
        return [dict(r) for r in cur.fetchall()]
    finally:
        cur.close()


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
    cur = _conn().execute(sql, p)
    try:
        return cur.lastrowid
    finally:
        cur.close()


def _insert_sql(table: str, keys) -> str:
    return f'INSERT INTO {table}({",".join(f"{chr(34)}{k}{chr(34)}" for k in keys)}) VALUES({",".join("?" * len(keys))})'


def insert(table: str, **cols) -> int:
    keys = list(cols)
    return ex(_insert_sql(table, keys), *[cols[k] for k in keys])


def insert_on(c, table: str, **cols) -> int:
    """insert() on a transaction's own connection (inside `with tx() as c`); returns the new id."""
    keys = list(cols)
    cur = c.execute(_insert_sql(table, keys), tuple(cols[k] for k in keys))
    try:
        return cur.lastrowid
    finally:
        cur.close()


def update(table: str, row_id: int, **cols):
    if not cols:
        return
    sets = ",".join(f'"{k}"=?' for k in cols)
    ex(f"UPDATE {table} SET {sets} WHERE id=?", *cols.values(), row_id)


@contextlib.contextmanager
def tx():
    """A write transaction on its own connection; one at a time (SQLite: BEGIN IMMEDIATE; MySQL: a named lock, so a
    read-then-write inside it cannot interleave with another one, as on SQLite). On MySQL each thread keeps its transaction
    connection for the next transaction instead of logging in again."""
    spares = _local.__dict__.setdefault("spares", {})
    spare = spares.pop(tenancy.key(), None) if MYSQL else None
    c = spare.fresh() if spare else connect()
    clean = False
    try:
        if MYSQL:
            if not c.execute(f"SELECT GET_LOCK('{write_lock()}', 30) AS got").fetchone()["got"]:
                # Never go ahead unprotected: a number read here could be issued twice. Transactions take milliseconds, and
                # MySQL frees the lock when a connection dies, so 30 s busy means something is wrong — fail this one request.
                log.error("write lock busy for 30 s; this change was not saved")
                raise RuntimeError("database write lock busy for 30 s")
            c.execute("START TRANSACTION")
        else:
            c.execute("BEGIN IMMEDIATE")
        yield c
        c.execute("COMMIT")
        clean = True
    except Exception:
        with contextlib.suppress(Exception):
            c.execute("ROLLBACK")
            clean = True
        raise
    finally:
        if MYSQL:
            try:
                c.execute(f"SELECT RELEASE_LOCK('{write_lock()}')")
            except Exception:
                clean = False
        if MYSQL and clean and tenancy.key() not in spares:
            _keep(spares, tenancy.key(), c)
        else:
            c.close()


def get_setting(key: str, default=None):
    r = q1('SELECT value FROM settings WHERE "key"=?', key)
    if not r:
        return default
    try:
        return json.loads(r["value"])
    except ValueError:
        return r["value"]


def set_setting(key: str, value):
    ex('INSERT INTO settings("key",value) VALUES(?,?) ON CONFLICT("key") DO UPDATE SET value=excluded.value',
       key, json.dumps(value))


# ================================================================== the audit log: append-only, hash-chained
# Every row carries prev_hash (the hash of the row before it) and hash = SHA-256 over prev_hash and the row's own fields.
# Changing, deleting or inserting a row in the middle breaks the chain from that row on (verify_audit, Settings → Security).
# Triggers refuse UPDATE and DELETE on the table, so neither the app nor a stray SQL statement can rewrite history; the only
# deletions are retention (oldest rows first, the last deleted hash kept as the anchor), a demo reset and a restore.
AUDIT_FIELDS = ("id", "user_id", "action", "entity", "entity_id", "detail", "created_at")
_SQLITE_GUARD = [
    """CREATE TRIGGER IF NOT EXISTS audit_append_only_u BEFORE UPDATE ON audit
       WHEN OLD.hash IS NOT NULL OR NEW.id IS NOT OLD.id OR NEW.user_id IS NOT OLD.user_id OR NEW.action IS NOT OLD.action
         OR NEW.entity IS NOT OLD.entity OR NEW.entity_id IS NOT OLD.entity_id OR NEW.detail IS NOT OLD.detail OR NEW.created_at IS NOT OLD.created_at
       BEGIN SELECT RAISE(ABORT, 'the audit log is append-only'); END""",
    """CREATE TRIGGER IF NOT EXISTS audit_append_only_d BEFORE DELETE ON audit
       BEGIN SELECT RAISE(ABORT, 'the audit log is append-only'); END""",
]
_MYSQL_GUARD = [
    ("audit_append_only_u", """CREATE TRIGGER audit_append_only_u BEFORE UPDATE ON audit FOR EACH ROW BEGIN
       IF OLD.hash IS NOT NULL OR NOT (NEW.id <=> OLD.id AND NEW.user_id <=> OLD.user_id AND NEW.action <=> OLD.action AND NEW.entity <=> OLD.entity
         AND NEW.entity_id <=> OLD.entity_id AND NEW.detail <=> OLD.detail AND NEW.created_at <=> OLD.created_at) THEN
         SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'the audit log is append-only'; END IF; END"""),
    ("audit_append_only_d", """CREATE TRIGGER audit_append_only_d BEFORE DELETE ON audit FOR EACH ROW BEGIN
       SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'the audit log is append-only'; END"""),
]


def audit_hash(prev, row) -> str:
    body = json.dumps([prev or ""] + [row.get(k) for k in AUDIT_FIELDS], ensure_ascii=False, separators=(",", ":"), default=str)
    return hashlib.sha256(body.encode()).hexdigest()


def _rows(c, sql, p=()):
    cur = c.execute(sql, p)
    try:
        return [dict(r) for r in cur.fetchall()]
    finally:
        cur.close()


def _head(c):
    r = _rows(c, "SELECT hash FROM audit WHERE hash IS NOT NULL ORDER BY id DESC LIMIT 1")
    if r:
        return r[0]["hash"]
    anchor = _rows(c, 'SELECT value FROM settings WHERE "key"=\'audit_anchor\'')
    return (jload(anchor[0]["value"], {}) or {}).get("hash", "") if anchor else ""


def seal_audit(c) -> int:
    """Chain the rows written without a hash (migrations, a database move) — inside a write transaction."""
    rows = _rows(c, "SELECT * FROM audit WHERE hash IS NULL ORDER BY id")
    if not rows:
        return 0
    prev = _head(c)
    for r in rows:
        h = audit_hash(prev, r)
        c.execute("UPDATE audit SET prev_hash=?, hash=? WHERE id=?", (prev, h, r["id"]))
        prev = h
    return len(rows)


def audit(user_id, action, entity="", entity_id=None, detail=""):
    detail = detail if isinstance(detail, str) else json.dumps(detail, ensure_ascii=False)
    with tx() as c:                                     # one writer at a time: the chain never forks
        seal_audit(c)
        prev = _head(c)
        top = _rows(c, "SELECT MAX(id) AS m FROM audit")[0]["m"] or 0
        anchor_id = (get_setting("audit_anchor", {}) or {}).get("id") or 0
        row = {"id": max(top, anchor_id) + 1, "user_id": user_id, "action": action, "entity": entity, "entity_id": entity_id,
               "detail": detail, "created_at": now_s()}
        insert_on(c, "audit", **row, prev_hash=prev, hash=audit_hash(prev, row))


def verify_audit(batch=5000) -> dict:
    """Walk the whole chain. {ok, rows, head, broken_at, reason}."""
    anchor = get_setting("audit_anchor", {}) or {}
    prev, n, last_id = anchor.get("hash", ""), 0, 0
    while True:
        rows = q("SELECT * FROM audit WHERE id > ? ORDER BY id LIMIT ?", last_id, batch)
        for r in rows:
            if r["hash"] is None:
                return {"ok": False, "rows": n, "head": prev, "broken_at": r["id"], "reason": "unsealed"}
            if (r["prev_hash"] or "") != (prev or ""):
                return {"ok": False, "rows": n, "head": prev, "broken_at": r["id"], "reason": "missing_or_reordered"}
            if audit_hash(r["prev_hash"], r) != r["hash"]:
                return {"ok": False, "rows": n, "head": prev, "broken_at": r["id"], "reason": "changed"}
            prev, n, last_id = r["hash"], n + 1, r["id"]
        if len(rows) < batch:
            return {"ok": True, "rows": n, "head": prev, "broken_at": None, "reason": "", "anchor": anchor or None}


def audit_guard(on=True, c=None) -> bool:
    """Switch the append-only triggers on (normal) or off (retention, demo reset, restore). False when the database
    user may not create triggers (recorded for Settings → Security)."""
    own = c is None
    c = c or connect()
    try:
        if MYSQL:
            have = {r["n"] for r in _rows(c, "SELECT trigger_name AS n FROM information_schema.triggers WHERE trigger_schema=DATABASE() "
                                             "AND event_object_table='audit'")}
            for name, sql in _MYSQL_GUARD:
                if on and name not in have:
                    c.execute(sql)
                elif not on and name in have:
                    c.execute(f"DROP TRIGGER {name}")
        else:
            for sql in _SQLITE_GUARD:
                if on:
                    c.execute(sql)
            if not on:
                c.execute("DROP TRIGGER IF EXISTS audit_append_only_u")
                c.execute("DROP TRIGGER IF EXISTS audit_append_only_d")
        _guard_state.setdefault(tenancy.key(), {}).update(on=on, error="")
        return True
    except Exception as e:  # noqa: BLE001 — e.g. MySQL without the TRIGGER privilege: the hash chain still shows any change
        log.warning("audit log guard not %s: %s", "set" if on else "lifted", e)
        _guard_state.setdefault(tenancy.key(), {}).update(on=False, error=str(e)[:200])
        return False
    finally:
        if own:
            c.close()


_guard_state: dict = {}         # company → {"on", "error"}


def audit_guard_state() -> dict:
    return dict(_guard_state.get(tenancy.key()) or {"on": False, "error": ""})


@contextlib.contextmanager
def audit_unguarded():
    """Retention, a demo reset or a restore may delete audit rows; the triggers come back afterwards, whatever happens."""
    audit_guard(False)
    try:
        yield
    finally:
        audit_guard(True)


def audit_prune(before: str) -> int:
    """Retention: delete audit rows older than `before`, oldest first, and keep the last deleted row's hash as the anchor
    the remaining chain starts from."""
    last = q1("SELECT id, hash FROM audit WHERE created_at < ? ORDER BY id DESC LIMIT 1", before)
    if not last:
        return 0
    with audit_unguarded(), tx() as c:
        n = c.execute("DELETE FROM audit WHERE id <= ?", (last["id"],)).rowcount
        c.execute('INSERT OR REPLACE INTO settings("key", value) VALUES(\'audit_anchor\', ?)',
                  (json.dumps({"id": last["id"], "hash": last["hash"], "at": now_s()}),))
    return n


def jload(s, default=None):
    if s in (None, ""):
        return default
    try:
        return json.loads(s)
    except ValueError:
        return default
