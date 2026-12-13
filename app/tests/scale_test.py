"""Several workers (v1.7): the shared state (memory / database / Redis), three real uvicorn workers seeding once, one
request limit for all of them, demo cooldowns across workers and the scheduled jobs in exactly one process.

    cd app && python tests/scale_test.py            (Redis part: needs redis-server on this machine, or REDIS_TEST_URL)
"""
import json
import os
import pathlib
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

APP = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APP / "tests"))
from dbtool import sql  # noqa: E402

PORT, RPORT = 8831, 8833
BASE = f"http://127.0.0.1:{PORT}"
ENV = {**os.environ, "GEMINI_API_KEY": "", "ANTHROPIC_API_KEY": "", "OPENAI_BASE_URL": "", "EMBED_PROVIDER": "off", "AI_PROVIDER": "offline",
       "SECRET_KEY": "scale-test-secret-0123456789abcdef"}

UNIT = """
import os, time
from infraflow import config, db, shared
db.init()
b = shared.backend()
assert b == os.environ["WANT"], b
assert [shared.incr("t:k", 5) for _ in range(3)] == [1, 2, 3]
assert shared.add("cd:x", 5) is True and shared.add("cd:x", 5) is False
shared.delete("cd:x")
assert shared.add("cd:x", 1) is True
time.sleep(1.2)
assert shared.add("cd:x", 5) is True, "a cooldown ends after its time to live"
shared.NODE = "server-a:1"
assert shared.lease("scheduler", 2) is True and shared.lease("scheduler", 2) is True
shared.NODE = "server-b:7"
assert shared.lease("scheduler", 2) is False, "another server waits while the lease is held"
time.sleep(2.2)
assert shared.lease("scheduler", 2) is True, "and takes over when it lapses"
allowed = sum(1 for _ in range(15) if shared.window("rl:u:1", 10) == 0)
assert allowed == 10, allowed
print("unit ok", b)
"""


def unit(want, **env):
    out = subprocess.run([sys.executable, "-c", UNIT], cwd=APP, capture_output=True, text=True,
                         env={**ENV, "DATA_DIR": tempfile.mkdtemp(), "WANT": want, **env})
    assert out.returncode == 0 and "unit ok" in out.stdout, out.stdout + out.stderr[-2500:]


def start(data_dir, workers, **env):
    srv = subprocess.Popen([sys.executable, "-m", "uvicorn", "infraflow.main:app", "--port", str(PORT), "--workers", str(workers),
                            "--log-level", "warning"], cwd=APP, env={**ENV, "DATA_DIR": str(data_dir), "WEB_CONCURRENCY": str(workers), **env})
    for _ in range(240):
        try:
            urllib.request.urlopen(BASE + "/api/health", timeout=1)
            return srv
        except OSError:
            time.sleep(0.25)
    srv.kill()
    raise SystemExit("server did not start")


def call(method, path, token=None, data=None):
    req = urllib.request.Request(BASE + path, method=method, data=json.dumps(data).encode() if data is not None else None,
                                 headers={"Content-Type": "application/json", **({"Authorization": f"Bearer {token}"} if token else {})})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def cluster(label, **env):
    tmp = tempfile.mkdtemp()
    srv = start(tmp, 3, DEMO_MODE="true", API_RATE_PER_MIN="30", RATE_LIMIT_LOCAL="true", SCHEDULER_DELAY="1",
                ALERT_DISK_FREE_PCT="101", **env)
    try:
        pids = set()
        for _ in range(12):
            pids.add(subprocess.run(["sh", "-c", f"pgrep -f 'uvicorn infraflow.main:app --port {PORT}'"], capture_output=True, text=True).stdout)
        users = sql(tmp, "SELECT COUNT(*) AS n FROM users")[0]["n"]
        dup = sql(tmp, "SELECT email, COUNT(*) AS n FROM users GROUP BY email HAVING COUNT(*) > 1")
        assert users >= 10 and not dup, (users, dup)
        reports = sql(tmp, "SELECT COUNT(*) AS n FROM reports")[0]["n"]
        tok = call("POST", "/api/auth/login", data={"email": "soyeon@infraflow.demo", "password": "demo1234"})[1]["token"]
        minji = call("POST", "/api/auth/login", data={"email": "minji@infraflow.demo", "password": "demo1234"})[1]["token"]
        codes = [call("GET", "/api/me", minji)[0] for _ in range(60)]
        ok = codes.count(200)
        assert 28 <= ok <= 31 and codes.count(429) >= 28, (ok, codes.count(429))
        backups = [call("POST", "/api/admin/backups", tok)[0] for _ in range(6)]
        assert backups.count(200) == 1 and backups.count(429) == 5, backups
        for _ in range(40):                                # the scheduler (1 s after start) runs the health job once
            n = sql(tmp, "SELECT COUNT(*) AS n FROM notifications WHERE kind='system_alert'")[0]["n"]
            if n:
                break
            time.sleep(0.5)
        time.sleep(3)
        admins = sql(tmp, "SELECT COUNT(*) AS n FROM users WHERE role IN ('admin','it') AND active=1")[0]["n"]   # whoever runs the technical side
        alerts = sql(tmp, "SELECT COUNT(*) AS n FROM notifications WHERE kind='system_alert' AND subject LIKE '%Disk space%'")[0]["n"]
        assert alerts == admins, (alerts, admins)
        sec = {c["key"]: c for c in call("GET", "/api/admin/security", tok)[1]["checks"]}
        assert sec["workers"]["status"] == "ok" and sec["workers"]["vars"]["n"] == 3, sec["workers"]
        print(f"✓ {label}: 3 workers seed the demo once ({users} people, {reports} reports, no duplicates); 60 requests → {ok} allowed "
              f"for all workers together (limit 30/min); a demo backup cooldown holds across workers; the health job ran in one process "
              f"(one alert per Admin); check-up: {sec['workers']['vars']['backend']}")
    finally:
        srv.terminate()
        srv.wait()


def main():
    unit("memory")
    unit("db", SHARED_STATE="db")
    print("✓ shared state: counters, cooldowns with a time to live, a lease only one server holds (and takes over when it lapses), "
          "a sliding-window limit — in memory and in the database")
    redis_url, proc = os.environ.get("REDIS_TEST_URL", ""), None
    if not redis_url and shutil.which("redis-server"):
        proc = subprocess.Popen(["redis-server", "--port", str(RPORT), "--requirepass", "scale-test-pw", "--save", "", "--appendonly", "no"],
                                stdout=subprocess.DEVNULL)
        for _ in range(40):
            try:
                socket.create_connection(("127.0.0.1", RPORT), timeout=0.5).close()
                break
            except OSError:
                time.sleep(0.1)
        redis_url = f"redis://:scale-test-pw@127.0.0.1:{RPORT}/0"
    try:
        if redis_url:
            unit("redis", REDIS_URL=redis_url)
            print("✓ the same with Redis (built-in RESP client, password, SET NX EX, INCR)")
        cluster("database-backed")
        if redis_url:
            cluster("Redis-backed", REDIS_URL=redis_url)
        else:
            print("· Redis: skipped (no redis-server here and no REDIS_TEST_URL)")
    finally:
        if proc:
            proc.terminate()
    print("ALL SCALE TESTS PASSED")


if __name__ == "__main__":
    main()
