"""How many people one server carries: the app started as the Docker image starts it (python -m infraflow.serve, two
workers) on the seeded demo company, and growing numbers of simultaneous users doing what people do all day —
open Home, their reports and a report, ask a policy question, check a receipt, look at notifications and the
assistant's tasks, managers their approvals, now and then a new question to the Admin desk.

Every user sends one request after the other without pausing — far busier than a person, who waits seconds between
clicks — so N users here stand for several times N people at work. The AI runs offline (policy quotes): a cloud model
adds waiting time per answer, not work for this server. The load generator runs on the same machine and takes part
of its CPU, so the numbers are a floor.

Pass: no failed request at any level and, at 25 simultaneous users, 95 % of requests answered within 3 s.

    cd app && python tests/load_test.py                 # LOAD_LEVELS=10,25,50,100 LOAD_SECONDS=15 WEB_CONCURRENCY=2
"""
import json
import os
import pathlib
import random
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request

APP = pathlib.Path(__file__).resolve().parents[1]
PORT = 8877
BASE = f"http://127.0.0.1:{PORT}"
LEVELS = [int(x) for x in os.environ.get("LOAD_LEVELS", "10,25,50,100").split(",")]
SECONDS = float(os.environ.get("LOAD_SECONDS", "15"))
WORKERS = os.environ.get("WEB_CONCURRENCY", "2")
EMPLOYEES = ["minji", "yuna", "sora", "jihun", "daeho", "minseok", "taemin", "hyejin"]
MANAGERS = ["jiwoo", "jisoo", "hyunwoo", "eunji", "seojun", "dohyun"]
QUESTIONS = ["What is the hotel limit in Tokyo?", "How many days do I have to submit my expense report?", "Can I take a taxi at night?",
             "도쿄 호텔 한도는 얼마인가요?", "出差的每日补贴是多少？", "Is a client dinner with alcohol allowed?", "When is the payment date?",
             "What is a cost center code?", "Do I need a receipt for a 20,000 won taxi?", "Can I fly business class to Singapore?"]
RECEIPT = {"fields": {"merchant": "Hotel Sakura Shinjuku", "city": "Tokyo", "date": "2026-12-01", "time": "10:12", "total": 79400, "currency": "JPY",
                      "category": "Hotel", "nights": 2, "persons": 1}, "extra": {}, "payment": "personal"}


def call(method, path, token=None, data=None, timeout=30):
    req = urllib.request.Request(BASE + path, method=method, data=json.dumps(data).encode() if data is not None else None,
                                 headers={"Content-Type": "application/json", **({"Authorization": f"Bearer {token}"} if token else {})})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.status, json.loads(r.read() or b"null")


def login(who):
    return call("POST", "/api/auth/login", data={"email": f"{who}@infraflow.demo", "password": "demo1234"})[1]["token"]


class User(threading.Thread):
    def __init__(self, token, manager, report_ids, until, out):
        super().__init__(daemon=True)
        self.token, self.manager, self.reports, self.until, self.out = token, manager, report_ids, until, out
        self.rng = random.Random()

    def step(self):
        r = self.rng.random()
        if r < 0.22:
            return "home", ("GET", "/api/home", None)
        if r < 0.34:
            return "reports", ("GET", "/api/reports", None)
        if r < 0.44 and self.reports:
            return "report", ("GET", f"/api/reports/{self.rng.choice(self.reports)}", None)
        if r < 0.58:
            return "ask", ("POST", "/api/ask", {"question": self.rng.choice(QUESTIONS)})
        if r < 0.68:
            return "receipt check", ("POST", "/api/receipts/check", RECEIPT)
        if r < 0.78:
            return "notifications", ("GET", "/api/notifications", None)
        if r < 0.88:
            return "assistant", ("GET", "/api/pet/status", None)
        if r < 0.98 and self.manager:
            return "approvals", ("GET", "/api/approvals", None)
        if r < 0.99:
            return "new ticket", ("POST", "/api/tickets", {"subject": f"Load test question {self.rng.randint(1, 10**9)}"})
        return "config", ("GET", "/api/config", None)

    def run(self):
        while time.monotonic() < self.until:
            name, (m, p, d) = self.step()
            t0 = time.monotonic()
            try:
                call(m, p, self.token, d)
                ok = True
            except (urllib.error.URLError, OSError, ValueError) as e:
                ok = False
                self.out.setdefault("errors", []).append(f"{name}: {str(e)[:80]}")
            self.out.setdefault(name, []).append((time.monotonic() - t0, ok))


def pct(xs, q):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(q * len(xs)))] if xs else 0.0


def level(n, tokens, reports):
    out = {}
    until = time.monotonic() + SECONDS
    users = []
    for i in range(n):
        who, tok = tokens[i % len(tokens)]
        users.append(User(tok, who in MANAGERS, reports.get(who, []), until, out))
    t0 = time.monotonic()
    for u in users:
        u.start()
    for u in users:
        u.join()
    took = time.monotonic() - t0
    lat = [t for k, v in out.items() if k != "errors" for t, _ in v]
    errors = len(out.get("errors", []))
    per = {k: round(statistics.median([t for t, _ in v]) * 1000) for k, v in out.items() if k != "errors"}
    return {"users": n, "requests": len(lat), "rps": round(len(lat) / took, 1), "p50_ms": round(pct(lat, 0.5) * 1000),
            "p95_ms": round(pct(lat, 0.95) * 1000), "p99_ms": round(pct(lat, 0.99) * 1000), "errors": errors,
            "error_samples": out.get("errors", [])[:3], "median_ms_by_action": per}


def main():
    tmp = tempfile.mkdtemp()
    env = {**os.environ, "APP_PORT": str(PORT), "HOST": "127.0.0.1", "WEB_CONCURRENCY": WORKERS, "DATA_DIR": tmp, "AI_PROVIDER": "offline",
           "GEMINI_API_KEY": "", "ANTHROPIC_API_KEY": "", "OPENAI_BASE_URL": "", "EMBED_PROVIDER": "off",
           "SECRET_KEY": "load-test-secret-0123456789abcdef", "DEMO_MODE": "false", "SEED_DEMO": "true", "REQUIRE_2FA": "",
           "SCHEDULER_DELAY": "3600", "API_RATE_PER_MIN": "1000000", "API_RATE_ANON_PER_MIN": "1000000", "AI_DAILY_LIMIT": "0"}
    env.pop("INFRAFLOW_APP", None)
    logf = tempfile.NamedTemporaryFile("w+", delete=False, suffix=".log")
    srv = subprocess.Popen([sys.executable, "-m", "infraflow.serve"], cwd=APP, env=env, stdout=logf, stderr=subprocess.STDOUT)
    try:
        for _ in range(480):
            try:
                urllib.request.urlopen(BASE + "/api/health", timeout=1)
                break
            except OSError:
                time.sleep(0.25)
        # 16 people sign in at the same moment (passwords are hashed with 600,000 PBKDF2 rounds on purpose: costly)
        people = EMPLOYEES + MANAGERS + ["soyeon", "hana"]
        tokens, times = [], []
        lock = threading.Lock()

        def sign_in(who):
            t0 = time.monotonic()
            tok = login(who)
            with lock:
                tokens.append((who, tok))
                times.append(time.monotonic() - t0)
        ts = [threading.Thread(target=sign_in, args=(w,)) for w in people]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        assert len(tokens) == len(people)
        print(f"✓ {len(people)} people sign in at the same moment: all in, the slowest after {max(times):.1f} s (median {statistics.median(times):.1f} s)")
        reports = {who: [r["id"] for r in call("GET", "/api/reports", tok)[1]] for who, tok in tokens}

        engine = "MySQL" if os.environ.get("DATABASE_URL") else "SQLite"
        cpus = os.cpu_count()
        print(f"  server: {WORKERS} workers, {engine}, {cpus} CPU cores shared with the load generator; {SECONDS:.0f} s per level")
        print(f"  {'users':>5} {'req/s':>7} {'p50 ms':>7} {'p95 ms':>7} {'p99 ms':>7} {'errors':>6}")
        results = []
        for n in LEVELS:
            r = level(n, tokens, reports)
            results.append(r)
            print(f"  {r['users']:>5} {r['rps']:>7} {r['p50_ms']:>7} {r['p95_ms']:>7} {r['p99_ms']:>7} {r['errors']:>6}"
                  + (f"  e.g. {r['error_samples'][0]}" if r["errors"] else ""))
        busiest = results[-1]["median_ms_by_action"]
        print("  median per action at the busiest level (ms): " + ", ".join(f"{k} {v}" for k, v in sorted(busiest.items(), key=lambda x: -x[1])))
        (pathlib.Path(tempfile.gettempdir()) / "infraflow_load.json").write_text(json.dumps({"engine": engine, "workers": WORKERS, "cpus": cpus,
                                                                                         "levels": results}, indent=1))
        assert all(r["errors"] == 0 for r in results), [r["error_samples"] for r in results if r["errors"]]
        at25 = next((r for r in results if r["users"] == 25), None)
        assert at25 is None or at25["p95_ms"] < 3000, at25
        print("ALL LOAD TESTS PASSED")
    finally:
        srv.terminate()
        try:
            srv.wait(30)
        except subprocess.TimeoutExpired:
            srv.kill()


if __name__ == "__main__":
    main()
