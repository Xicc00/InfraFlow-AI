"""Workers that get stuck, grow or wear out are replaced while the site keeps answering (infraflow/serve.py,
infraflow/watchdog.py).

1. The watchdog's checks on their own: a stuck event loop, a full thread pool, memory over the limit.
2. Two workers started the way the Docker image starts them (python -m infraflow.serve), around a small test app:
   * a blocking call stops one worker's event loop → the watchdog writes the stacks to the log and ends it → uvicorn
     starts a fresh one; every thread of the pool stuck → the same;
   * workers renewed after WORKER_MAX_REQUESTS, one at a time: 300 requests, several worker generations, none failed;
   * memory above WORKER_MAX_MEMORY_MB → the worker finishes its request and leaves, a fresh one takes over.
3. The real app under the launcher: two workers, the counters shared through the database, the watchdog on.

    cd app && python tests/stability_test.py
"""
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request

APP = pathlib.Path(__file__).resolve().parents[1]
PORT = 8876
BASE = f"http://127.0.0.1:{PORT}"


def get(path, timeout=8):
    with urllib.request.urlopen(BASE + path, timeout=timeout) as r:
        return json.loads(r.read())


def alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def wait_until(cond, seconds, what):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if cond():
            return
        time.sleep(0.3)
    raise AssertionError(f"timed out: {what}")


def launch(marks, log, **env):
    e = {**os.environ, "PYTHONPATH": str(APP / "tests") + os.pathsep + str(APP), "INFRAFLOW_APP": "stability_app:app", "APP_PORT": str(PORT),
         "HOST": "127.0.0.1", "WEB_CONCURRENCY": "2", "STABILITY_MARKS": str(marks), "WATCHDOG_LOOP_SEC": "5", "WATCHDOG_POOL_SEC": "10",
         "WATCHDOG_CHECK_SEC": "0.3", "WORKER_RENEW_GAP_SEC": "2", "WORKER_MAX_MEMORY_MB": "0", "WORKER_MAX_REQUESTS": "0",
         "DATA_DIR": tempfile.mkdtemp(), **env}
    srv = subprocess.Popen([sys.executable, "-m", "infraflow.serve"], cwd=APP, env=e, stdout=log, stderr=subprocess.STDOUT)
    wait_until(lambda: _ok("/pid"), 60, "server start")
    return srv


def _ok(path):
    try:
        get(path, timeout=2)
        return True
    except (OSError, ValueError):
        return False


def stop(srv):
    srv.terminate()
    try:
        srv.wait(30)
    except subprocess.TimeoutExpired:
        srv.kill()


def unit():
    sys.path.insert(0, str(APP))
    os.environ.setdefault("DATA_DIR", tempfile.mkdtemp())
    from infraflow import watchdog
    d = watchdog.Watchdog(loop_sec=30, pool_sec=120, memory_mb=0)
    now = time.monotonic()
    assert d.problem(now) is None
    d.beat["loop"] = now - 31
    assert d.problem(now)[0] == "stuck" and "event loop" in d.problem(now)[1]
    d.beat["loop"], d.beat["pool"] = now, now - 121
    assert d.problem(now)[0] == "stuck" and "thread" in d.problem(now)[1]
    d.beat["pool"] = now
    d.memory_mb = 1
    assert d.problem(now)[0] == "memory" and d.problem(now)[2] and watchdog.rss_mb() > 1
    d.memory_mb = 0
    r = watchdog.Watchdog(memory_mb=0, max_requests=100)
    assert 100 <= r.max_requests <= 110 and r.problem() is None
    r.requests = 111
    assert r.problem()[0] == "requests"
    assert watchdog.Watchdog(memory_mb=0).max_requests == 0, "one worker alone is not renewed for its request count"
    print("✓ watchdog checks: a stuck event loop (30 s), a full thread pool (120 s), memory over the limit, the request count")


def stuck_and_renewed():
    marks, logf = pathlib.Path(tempfile.mkdtemp()), tempfile.NamedTemporaryFile("w+", delete=False, suffix=".log")
    srv = launch(marks, logf, WORKER_MAX_REQUESTS="40")
    try:
        # ---- a worker renewed after WORKER_MAX_REQUESTS (±10 %): 300 requests, no failure
        pids, failed = [], []
        for _ in range(300):
            try:
                pids.append(get("/pid")["pid"])
            except (OSError, ValueError) as e:
                failed.append(repr(e)[:80])
            time.sleep(0.03)
        assert not failed, f"{len(failed)} requests failed while workers were renewed: {failed}"
        assert len(set(pids)) >= 4, f"expected several worker generations, saw {len(set(pids))}"
        logf.flush()
        renewed = pathlib.Path(logf.name).read_text().count("is renewed: it leaves")
        print(f"✓ renewal: 300 requests, {len(set(pids))} worker generations ({renewed} renewals, one at a time), none failed")

        # ---- a blocking call stops one worker's event loop
        for kind, path in (("loop", "/block"), ("pool", "/pool")):
            threading.Thread(target=lambda p=path: _ok(p), daemon=True).start()
            wait_until(lambda: list(marks.glob(f"{kind}.*")), 20, f"{kind} worker marked")
            pid = int(next(marks.glob(f"{kind}.*")).name.split(".")[1])
            t0 = time.monotonic()
            wait_until(lambda: not alive(pid), 40, f"stuck worker {pid} ended")
            took = time.monotonic() - t0
            wait_until(lambda: _ok("/pid"), 20, "served again")
            ok = sum(1 for _ in range(20) if _ok("/pid"))
            assert ok == 20, f"only {ok}/20 answered after the {kind} worker was replaced"
            assert pid not in {get("/pid")["pid"] for _ in range(10)}
            print(f"✓ {'event loop blocked' if kind == 'loop' else 'every thread of the pool stuck'}: worker {pid} ended after"
                  f" {took:.0f} s by the watchdog, a fresh worker took over, 20 of 20 requests answered")
        logf.flush()
        text = pathlib.Path(logf.name).read_text()
        assert "is stuck — the event loop has not run" in text and "is stuck — no thread of the pool" in text, text[-3000:]
        assert "Thread 0x" in text or "Current thread" in text, "the stacks of all threads are in the log"
        print("✓ the log names the reason and holds the stacks of every thread (to find the blocking call)")
    finally:
        stop(srv)


def memory():
    marks, logf = pathlib.Path(tempfile.mkdtemp()), tempfile.NamedTemporaryFile("w+", delete=False, suffix=".log")
    srv = launch(marks, logf, WORKER_MAX_MEMORY_MB="160")
    try:
        r = get("/grow?mb=220", timeout=20)                 # the request itself is answered
        assert r["rss"] > 160, r
        wait_until(lambda: not alive(r["pid"]), 30, "big worker left")
        wait_until(lambda: _ok("/pid"), 20, "served again")
        assert all(_ok("/pid") for _ in range(10))
        logf.flush()
        assert "is renewed: it leaves after its current requests" in pathlib.Path(logf.name).read_text()
        print(f"✓ memory: a worker at {r['rss']:.0f} MB (limit 160) answered its request, then left; a fresh one took over")
    finally:
        stop(srv)


def real_app():
    tmp = tempfile.mkdtemp()
    env = {**os.environ, "APP_PORT": str(PORT), "HOST": "127.0.0.1", "WEB_CONCURRENCY": "2", "DATA_DIR": tmp, "AI_PROVIDER": "offline",
           "GEMINI_API_KEY": "", "ANTHROPIC_API_KEY": "", "EMBED_PROVIDER": "off", "SECRET_KEY": "stability-test-secret-0123456789abcdef",
           "HEALTH_TOKEN": "health-token-0123456789", "SCHEDULER_DELAY": "3600", "DEMO_MODE": "true"}
    env.pop("INFRAFLOW_APP", None)
    logf = tempfile.NamedTemporaryFile("w+", delete=False, suffix=".log")
    srv = subprocess.Popen([sys.executable, "-m", "infraflow.serve"], cwd=APP, env=env, stdout=logf, stderr=subprocess.STDOUT)
    try:
        wait_until(lambda: _ok("/api/health"), 120, "app start")
        seen = {}
        for _ in range(40):
            req = urllib.request.Request(BASE + "/api/health?detail=1", headers={"X-Health-Token": "health-token-0123456789"})
            with urllib.request.urlopen(req, timeout=10) as r:
                w = json.loads(r.read())["worker"]
            seen[w["pid"]] = w
        w = next(iter(seen.values()))
        assert w["workers"] == 2 and w["shared_state"] == "db" and w["on"] and w["memory_limit_mb"] == 768, w
        assert w["loop_lag_s"] < 3 and w["memory_mb"] > 0, w
        print(f"✓ the real app under the launcher: 2 workers (answered by {len(seen)}), counters shared through the database,"
              f" watchdog on (event loop lag {w['loop_lag_s']} s, {w['memory_mb']} MB of 768)")
    finally:
        stop(srv)


def main():
    unit()
    stuck_and_renewed()
    memory()
    real_app()
    print("ALL STABILITY TESTS PASSED")


if __name__ == "__main__":
    main()
