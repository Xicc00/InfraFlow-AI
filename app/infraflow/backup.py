"""Database backups: a consistent copy of the database as one SQLite file — the live SQLite file through the online backup
API, or (MySQL) every table exported from one consistent snapshot. Same format either way: a backup can be downloaded,
opened with any SQLite tool, and restored into either engine:

    docker compose exec app python -m infraflow.backup list
    docker compose exec app python -m infraflow.backup restore infraflow-20261205-030000-daily.db

- daily at BACKUP_HOUR (business time, see jobs.py), keeping the newest BACKUP_KEEP daily copies;
- before every schema migration (kept: the newest 5);
- on demand from Settings → Backups (admins can also download a copy to keep off the server).
Receipt images are content-addressed files in DATA_DIR/uploads; copy the whole volume for a full off-site backup (DEPLOY.md).
"""
import contextlib
import datetime as dt
import logging
import os
import re
import sqlite3

from . import config, db, offsite, tenancy

log = logging.getLogger("infraflow.backup")
NAME_RE = re.compile(r"^infraflow-(\d{8}-\d{6})-([a-z0-9-]{1,40})\.db$")
KEEP = {"daily": config.BACKUP_KEEP, "manual": 10}      # every other label (before-vN …) keeps 5


def _dir():
    d = tenancy.current().backup_dir
    d.mkdir(parents=True, exist_ok=True)
    return d


def create(label="manual"):
    """Write DATA_DIR/backups/infraflow-<time>-<label>.db and prune old copies of the same kind. Returns its info."""
    label = re.sub(r"[^a-z0-9-]", "-", label.lower())[:40] or "manual"
    name = f"infraflow-{db.now():%Y%m%d-%H%M%S}-{label}.db"
    path = _dir() / name
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")       # two containers may back up at the same second
    if db.MYSQL:
        _export_mysql(tmp)
    else:
        with contextlib.closing(sqlite3.connect(tenancy.current().db_path, timeout=30)) as src, contextlib.closing(sqlite3.connect(tmp)) as dst:
            src.backup(dst)
    os.replace(tmp, path)
    prune()
    log.info("backup written: %s (%.1f kB)", name, path.stat().st_size / 1024)
    if label in ("daily", "manual") and offsite.configured():
        offsite.upload(path)                  # encrypted copy off the server; a failure is shown in Settings, the local copy stays
    return info(path)


def _export_mysql(target):
    """Every model table from one consistent MySQL snapshot into a fresh SQLite file with the current schema."""
    with contextlib.closing(sqlite3.connect(target, isolation_level=None)) as dst, contextlib.closing(db.MyConn()) as src:
        dst.row_factory = sqlite3.Row
        db.sqlite_prepare(dst, quiet=True)
        for (t,) in dst.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchall():
            dst.execute(f'DELETE FROM "{t}"')          # nosec B608 # table names from the app's own schema, never from a request; rows the schema steps wrote (audit entries) — the export brings its own
        src.execute("SET SESSION TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        src.execute("START TRANSACTION WITH CONSISTENT SNAPSHOT, READ ONLY")
        dst.execute("BEGIN")
        db.copy_tables(src, dst)
        dst.execute("COMMIT")
        src.execute("COMMIT")


def info(path):
    m = NAME_RE.match(path.name)
    at = dt.datetime.strptime(m.group(1), "%Y%m%d-%H%M%S") if m else None
    return {"name": path.name, "kind": m.group(2) if m else "", "size": path.stat().st_size, "created_at": at.isoformat() if at else None}


def listing():
    if not _dir().exists():
        return []
    files = [p for p in _dir().iterdir() if NAME_RE.match(p.name)]
    return [info(p) for p in sorted(files, key=lambda p: p.name, reverse=True)]


def prune():
    groups = {}
    for b in listing():
        k = b["kind"] if b["kind"] in KEEP else "other"
        groups.setdefault(k, []).append(b)
    for k, items in groups.items():
        for b in items[KEEP.get(k, 5):]:
            with contextlib.suppress(OSError):
                (_dir() / b["name"]).unlink()


def path_of(name):
    """The file for a listed backup name, or None (no path tricks: the name must match the pattern exactly)."""
    if not NAME_RE.match(name or ""):
        return None
    p = _dir() / name
    return p if p.is_file() else None


def _db_info():
    try:
        d = db.info()
        return {k: d[k] for k in ("engine", "server", "size", "tls")}   # not the host/port: nothing a visitor needs
    except Exception as e:
        return {"engine": db.engine(), "error": str(e)[:120]}


def status():
    items = listing()
    last = items[0] if items else None
    return {"enabled": config.BACKUPS, "hour": config.BACKUP_HOUR, "keep": config.BACKUP_KEEP, "last": last, "items": items[:20],
            "count": len(items), "total_size": sum(b["size"] for b in items), "schema_version": db.version(), "database": _db_info(),
            "download": not config.DEMO_LOCKS, "offsite": offsite.status()}


def restore(name_or_path):
    """Replace the live data with a backup (a name from listing() or a path to a SQLite file). A copy of the current data
    is written first (label before-restore). Returns {table: rows}."""
    import pathlib
    src = path_of(name_or_path) or pathlib.Path(name_or_path)
    if not src.is_file():
        raise FileNotFoundError(name_or_path)
    with contextlib.closing(sqlite3.connect(f"file:{src}?mode=ro", uri=True)) as c:
        if c.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError(f"{src.name} is damaged (integrity check failed)")
    safety = create("before-restore")
    if db.MYSQL:
        counts = db.import_sqlite(src, replace=True)
    else:
        with contextlib.closing(sqlite3.connect(src)) as s, contextlib.closing(sqlite3.connect(tenancy.current().db_path, timeout=30)) as live:
            s.backup(live)                     # online: page by page into the live file, under its write lock
        db.migrate()
        db.audit_guard(True)                   # a backup from before v1.7 has no append-only triggers yet
        counts = {t: db.val(f'SELECT COUNT(*) FROM "{t}"') for t in db.model_schema()}
    db.audit(None, "restore", "system", detail=f"restored {src.name} ({sum(counts.values())} rows); previous data kept as {safety['name']}")
    log.info("restored %s; the data before it is in %s", src.name, safety["name"])
    return counts


def main(argv=None):
    import sys
    args = list(sys.argv[1:] if argv is None else argv)
    if args[:1] == ["list"] or not args:
        print(f"Database: {db.engine()}    Backups in {_dir()}")
        for b in listing():
            print(f"  {b['name']}  {b['size'] / 1048576:7.2f} MB")
    elif args[:1] == ["create"]:
        print(create(args[1] if len(args) > 1 else "manual")["name"])
    elif args[:1] == ["restore"] and len(args) == 2:
        counts = restore(args[1])
        print(f"Restored {sum(counts.values())} rows in {len(counts)} tables. Restart the app: docker compose restart app")
    elif args[:1] == ["decrypt"] and len(args) == 3:          # an off-site copy back into a SQLite file you can restore
        import pathlib
        if not config.BACKUP_ENCRYPTION_KEY:
            print("Set BACKUP_ENCRYPTION_KEY (the passphrase the copy was made with).")
            return 2
        pathlib.Path(args[2]).write_bytes(offsite.decrypt(pathlib.Path(args[1]).read_bytes(), config.BACKUP_ENCRYPTION_KEY))
        print(f"Decrypted to {args[2]} — restore it with: python -m infraflow.backup restore {args[2]}")
    elif args[:1] == ["upload"]:                              # send the newest backup off-site now
        items = listing()
        if not items or not offsite.configured():
            print("No backup yet, or the off-site settings (BACKUP_REMOTE_*, BACKUP_ENCRYPTION_KEY) are incomplete.")
            return 2
        print(offsite.upload(_dir() / items[0]["name"]))
    else:
        print("usage: python -m infraflow.backup [list | create [label] | restore <backup name or file> | upload | decrypt <file.enc> <out.db>]")
        return 2
    return 0


_lock_file = None


def take_lock():
    """Only one process runs the scheduled jobs (e.g. two uvicorn workers, or an old and a new container during an update).
    Linux/macOS: flock; Windows (running on a laptop): msvcrt.locking on the same file."""
    global _lock_file
    try:
        f = open(config.DATA_DIR / ".scheduler.lock", "a+")
    except OSError:
        return False
    try:
        try:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except ImportError:                     # Windows
            import msvcrt
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        _lock_file = f
        return True
    except OSError:
        f.close()
        return False


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    db.init()
    raise SystemExit(main())
