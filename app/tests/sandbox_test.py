"""The public demo, one copy per visitor (sandbox.py): what one visitor does, no other visitor sees.

* Two browsers each get a copy of the demo company; a ticket, a trip request and a changed report in one are not in the
  other, nor in the shared demo the copies are made from. The receipts open in each copy.
* Inside one copy a visitor can be each demo person in turn: the employee asks for a trip, the manager sees it to decide.
* A forged or unknown cookie gets the shared demo. At most DEMO_SANDBOX_MAX copies (the oldest goes, and its sessions
  with it); one address starts at most DEMO_SANDBOX_PER_HOUR an hour and then uses the shared demo.
* The hourly job removes copies older than DEMO_SANDBOX_HOURS (and, on MySQL, their databases).

    cd app && python tests/sandbox_test.py
"""
import http.cookiejar
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

APP = pathlib.Path(__file__).resolve().parents[1]
PORT = 8874
BASE = f"http://127.0.0.1:{PORT}"
ENV = {**os.environ, "GEMINI_API_KEY": "", "ANTHROPIC_API_KEY": "", "OPENAI_BASE_URL": "", "EMBED_PROVIDER": "off", "AI_PROVIDER": "offline",
       "SECRET_KEY": "sandbox-test-secret-0123456789abcdef", "DEMO_MODE": "true", "SCHEDULER_DELAY": "3600",
       "DEMO_SANDBOX_MAX": "3", "DEMO_SANDBOX_PER_HOUR": "5"}


class Browser:
    def __init__(self):
        self.jar = http.cookiejar.CookieJar()
        self.op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))

    def call(self, method, path, data=None):
        req = urllib.request.Request(BASE + path, method=method, data=json.dumps(data or {}).encode() if method != "GET" else None,
                                     headers={"Content-Type": "application/json", "X-Requested-With": "InfraFlow"})
        try:
            with self.op.open(req, timeout=60) as r:
                body = r.read()
                return r.status, (json.loads(body) if body[:1] in (b"{", b"[") else body)
        except urllib.error.HTTPError as e:
            body = e.read()
            return e.code, (json.loads(body) if body[:1] in (b"{", b"[") else body)

    def start(self):
        code, r = self.call("POST", "/api/demo/start")
        assert code == 200, r
        return r

    def login(self, who):
        code, r = self.call("POST", "/api/auth/login", {"email": f"{who}@infraflow.demo", "password": "demo1234"})
        assert code == 200, (who, code, r)
        return r

    def cookie(self, name):
        return next((c.value for c in self.jar if c.name == name), None)


def subjects(b):
    return {t["subject"] for t in b.call("GET", "/api/tickets")[1]}


def py(data_dir, code, **env):
    out = subprocess.run([sys.executable, "-c", code], cwd=APP, env={**ENV, "DATA_DIR": data_dir, **env}, capture_output=True, text=True)
    assert out.returncode == 0, out.stderr[-2000:]
    return out.stdout.strip().splitlines()[-1] if out.stdout.strip() else ""


def main():
    tmp = tempfile.mkdtemp()
    srv = subprocess.Popen([sys.executable, "-m", "uvicorn", "infraflow.main:app", "--port", str(PORT), "--log-level", "warning"], cwd=APP,
                           env={**ENV, "DATA_DIR": tmp})
    for _ in range(240):
        try:
            urllib.request.urlopen(BASE + "/api/health", timeout=1)
            break
        except OSError:
            time.sleep(0.25)
    try:
        a, b, shared = Browser(), Browser(), Browser()
        assert shared.call("GET", "/api/config")[1]["demo_sandbox"] is True
        t0 = time.monotonic()
        assert a.start() == {"copy": True, "new": True}
        made = time.monotonic() - t0
        assert a.start() == {"copy": True, "new": False}, "the same browser keeps its copy"
        assert b.start()["new"] is True
        assert a.cookie("infraflow_demo") != b.cookie("infraflow_demo")
        print(f"✓ each browser gets a copy of the demo company of its own before signing in ({made * 1000:.0f} ms), and keeps it")

        a.login("minji")
        assert a.call("GET", "/api/config")[1]["demo_copy"] is True
        assert a.call("POST", "/api/tickets", {"subject": "Visitor A: parking at the client's office?"})[0] == 200
        code, trip = a.call("POST", "/api/trips", {"destination": "Daegu", "purpose": "Visitor A workshop", "start_date": "2027-03-03", "end_date": "2027-03-04"})
        assert code == 200, trip
        rep = a.call("GET", "/api/reports")[1][0]
        title = rep["title"]
        b.login("minji")
        shared.login("minji")
        assert "Visitor A: parking at the client's office?" in subjects(a)
        assert "Visitor A: parking at the client's office?" not in subjects(b) | subjects(shared)
        assert not any(t["purpose"] == "Visitor A workshop" for t in b.call("GET", "/api/trips")[1]["mine"] + shared.call("GET", "/api/trips")[1]["mine"])
        if rep["status"] == "draft":
            assert a.call("PATCH", f"/api/reports/{rep['id']}", {"title": "Changed by visitor A"})[0] == 200
            assert b.call("GET", f"/api/reports/{rep['id']}")[1]["title"] == title
        print("✓ a ticket, a trip request and a changed report in one copy are not in the other copy, nor in the shared demo")

        a.call("POST", "/api/auth/logout")
        a.login("jiwoo")                                  # the same copy, another demo person
        assert any(t["purpose"] == "Visitor A workshop" for t in a.call("GET", "/api/trips")[1]["to_me"]), "the manager sees the request"
        b.call("POST", "/api/auth/logout")
        b.login("jiwoo")
        assert not any(t["purpose"] == "Visitor A workshop" for t in b.call("GET", "/api/trips")[1]["to_me"])
        print("✓ inside one copy the visitor is each demo person in turn: the employee's trip request waits for the manager there")

        a.call("POST", "/api/auth/logout")
        a.login("minji")
        links = [e["receipt_url"] for r in a.call("GET", "/api/reports")[1] for e in a.call("GET", f"/api/reports/{r['id']}")[1].get("expenses", [])
                 if e.get("receipt_url")]
        assert links
        code, img = a.call("GET", links[0])
        assert code == 200 and len(img) > 1000, code
        print("✓ the receipts of the demo open in the copy (hard links to the demo's files, no extra space)")

        forged = Browser()
        sid = a.cookie("infraflow_demo").split(".")[0]
        forged.jar.set_cookie(http.cookiejar.Cookie(0, "infraflow_demo", f"{sid}.{'0' * 32}", None, False, "127.0.0.1", False, False, "/", True,
                                                    False, None, False, None, None, {}))
        forged.login("minji")
        assert forged.call("GET", "/api/config")[1]["demo_copy"] is False
        assert "Visitor A: parking at the client's office?" not in subjects(forged)
        print("✓ a forged cookie (someone else's copy, wrong signature) gets the shared demo, not that copy")

        # limits: at most 3 copies, the oldest goes (with its sessions); one address starts at most 5 an hour
        c = Browser()
        assert c.start()["new"] is True                   # 3 copies now: a, b, c
        c.login("minji")
        d = Browser()
        assert d.start()["new"] is True                   # a's copy (the oldest) made room
        code, r = a.call("GET", "/api/tickets")
        assert code == 401, (code, r)
        assert a.call("GET", "/api/config")[1]["demo_copy"] is False
        assert len(list((pathlib.Path(tmp) / "sandboxes").iterdir())) == 3
        e = Browser()
        assert e.start()["new"] is True                   # the 5th of this address this hour
        f = Browser()
        assert f.start() == {"copy": False, "reason": "busy"}
        f.login("minji")
        assert f.call("GET", "/api/config")[1]["demo_copy"] is False
        print("✓ at most DEMO_SANDBOX_MAX copies (the oldest goes, and its sessions with it); one address starts at most"
              " DEMO_SANDBOX_PER_HOUR an hour, then uses the shared demo")

        mysql = py(tmp, "from infraflow import db; print(db.MYSQL)") == "True"
        names = lambda: py(tmp, "from infraflow import sandbox, db, tenancy\nimport contextlib\n"
                                "with contextlib.closing(db.MyConn(database=False)) as c:\n"
                                "    print(len(c.execute('SELECT schema_name FROM information_schema.schemata WHERE schema_name LIKE ?',"
                                " (sandbox._mysql_name('').replace('_', chr(92) + '_') + '%',)).fetchall()))") if mysql else "0"
        if mysql:
            assert names() == "3", names()
        out = json.loads(py(tmp, "import json\nfrom infraflow import sandbox\nprint(json.dumps(sandbox.sweep()))", DEMO_SANDBOX_HOURS="0"))
        assert out == {"removed": 3, "kept": 0}, out
        assert not list((pathlib.Path(tmp) / "sandboxes").iterdir())
        assert names() == "0"
        assert b.call("GET", "/api/tickets")[0] == 401
        print("✓ the hourly job removes copies older than DEMO_SANDBOX_HOURS" + (" and their MySQL databases" if mysql else ""))
        print("ALL SANDBOX TESTS PASSED")
    finally:
        srv.terminate()


if __name__ == "__main__":
    main()
