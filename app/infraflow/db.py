"""SQLite storage. One small file database in DATA_DIR — easy to back up, no extra server."""
import contextlib
import datetime as dt
import json
import sqlite3

from .config import DB_PATH, TZ_OFFSET_HOURS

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
    c = sqlite3.connect(DB_PATH, timeout=15, isolation_level=None)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON")
    return c


def init():
    with contextlib.closing(connect()) as c:
        c.execute("PRAGMA journal_mode=WAL")
        c.executescript(SCHEMA)


def q(sql: str, *p) -> list:
    with contextlib.closing(connect()) as c:
        return [dict(r) for r in c.execute(sql, p).fetchall()]


def q1(sql: str, *p):
    with contextlib.closing(connect()) as c:
        r = c.execute(sql, p).fetchone()
        return dict(r) if r else None


def val(sql: str, *p):
    r = q1(sql, *p)
    return next(iter(r.values())) if r else None


def ex(sql: str, *p) -> int:
    """Execute a write; returns lastrowid."""
    with contextlib.closing(connect()) as c:
        cur = c.execute(sql, p)
        return cur.lastrowid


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
