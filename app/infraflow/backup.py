"""Database backups: a consistent copy of the live SQLite file (online backup API, safe while people use the app).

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

from . import config, db

log = logging.getLogger("infraflow.backup")
NAME_RE = re.compile(r"^infraflow-(\d{8}-\d{6})-([a-z0-9-]{1,40})\.db$")
KEEP = {"daily": config.BACKUP_KEEP, "manual": 10}      # every other label (before-vN …) keeps 5


def _dir():
    config.BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    return config.BACKUP_DIR


def create(label="manual"):
    """Write DATA_DIR/backups/infraflow-<time>-<label>.db and prune old copies of the same kind. Returns its info."""
    label = re.sub(r"[^a-z0-9-]", "-", label.lower())[:40] or "manual"
    name = f"infraflow-{db.now():%Y%m%d-%H%M%S}-{label}.db"
    path = _dir() / name
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")       # two containers may back up at the same second
    with contextlib.closing(sqlite3.connect(config.DB_PATH, timeout=30)) as src, contextlib.closing(sqlite3.connect(tmp)) as dst:
        src.backup(dst)
    os.replace(tmp, path)
    prune()
    log.info("backup written: %s (%.1f kB)", name, path.stat().st_size / 1024)
    return info(path)


def info(path):
    m = NAME_RE.match(path.name)
    at = dt.datetime.strptime(m.group(1), "%Y%m%d-%H%M%S") if m else None
    return {"name": path.name, "kind": m.group(2) if m else "", "size": path.stat().st_size, "created_at": at.isoformat() if at else None}


def listing():
    if not config.BACKUP_DIR.exists():
        return []
    files = [p for p in config.BACKUP_DIR.iterdir() if NAME_RE.match(p.name)]
    return [info(p) for p in sorted(files, key=lambda p: p.name, reverse=True)]


def prune():
    groups = {}
    for b in listing():
        k = b["kind"] if b["kind"] in KEEP else "other"
        groups.setdefault(k, []).append(b)
    for k, items in groups.items():
        for b in items[KEEP.get(k, 5):]:
            with contextlib.suppress(OSError):
                (config.BACKUP_DIR / b["name"]).unlink()


def path_of(name):
    """The file for a listed backup name, or None (no path tricks: the name must match the pattern exactly)."""
    if not NAME_RE.match(name or ""):
        return None
    p = config.BACKUP_DIR / name
    return p if p.is_file() else None


def status():
    items = listing()
    last = items[0] if items else None
    return {"enabled": config.BACKUPS, "hour": config.BACKUP_HOUR, "keep": config.BACKUP_KEEP, "last": last, "items": items[:20],
            "count": len(items), "total_size": sum(b["size"] for b in items), "schema_version": db.version(),
            "download": not config.DEMO_LOCKS}


_lock_file = None


def take_lock():
    """Only one process runs the scheduled jobs (e.g. two uvicorn workers, or an old and a new container during an update).
    Linux/macOS: flock; Windows (running on a laptop): msvcrt.locking on the same file."""
    global _lock_file
    try:
        f = open(_dir() / ".scheduler.lock", "a+")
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
