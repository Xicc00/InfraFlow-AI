"""Receipt files in an S3-compatible bucket (v1.7, FILES_STORAGE=s3) against a fake S3 that recomputes every AWS
Signature V4: upload, encrypted at rest, signed links served from the bucket, files still on the volume read and moved,
the retention clean-up listing the bucket page by page, a folder per company, the push command, and a bucket that
refuses the key.

    cd app && python tests/storage_test.py
"""
import base64
import datetime as dt
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from xml.sax.saxutils import escape

APP = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APP))
PORT, FAKE = 8851, 8852
BASE = f"http://127.0.0.1:{PORT}"
BUCKET, KEY_ID, SECRET = "receipts-bucket", "AKIDFILES", "files-secret"
ENV = {**os.environ, "GEMINI_API_KEY": "", "ANTHROPIC_API_KEY": "", "OPENAI_BASE_URL": "", "EMBED_PROVIDER": "off", "AI_PROVIDER": "offline",
       "SECRET_KEY": "storage-test-secret-0123456789abcdef", "DEMO_MODE": "true", "SEED_DEMO": "true", "REQUIRE_2FA": "",
       "FILES_STORAGE": "s3", "FILES_S3_URL": f"http://127.0.0.1:{FAKE}", "FILES_S3_BUCKET": BUCKET, "FILES_S3_REGION": "ap-northeast-2",
       "FILES_S3_KEY_ID": KEY_ID, "FILES_S3_SECRET": SECRET, "FILES_S3_PATH_STYLE": "true", "FILES_ENCRYPTION_KEY": "files-passphrase-0123456789",
       "HEALTH_TOKEN": "health-token-0123456789", "SCHEDULER_DELAY": "3600"}
OBJECTS: dict = {}           # key → [bytes, modified epoch]
LOG: list = []


class FakeS3(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _reply(self, code, body=b"", ctype="application/xml"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if body:
            self.wfile.write(body)

    def _check(self, method, body=b""):
        from infraflow import offsite
        auth = self.headers.get("authorization", "")
        signed = auth.split("SignedHeaders=")[1].split(",")[0].split(";") if "SignedHeaders=" in auth else []
        now = dt.datetime.strptime(self.headers["x-amz-date"], "%Y%m%dT%H%M%SZ").replace(tzinfo=dt.timezone.utc)
        extra = {k: self.headers[k] for k in signed if k not in ("host", "x-amz-date", "x-amz-content-sha256")}
        want = offsite.sign(method, f"http://{self.headers['host']}{self.path}", "ap-northeast-2", KEY_ID, SECRET, body, extra, now=now)["authorization"]
        LOG.append((method, self.path))
        return auth == want and "/ap-northeast-2/s3/aws4_request" in auth

    def _key(self):
        u = urllib.parse.urlsplit(self.path)
        parts = urllib.parse.unquote(u.path).lstrip("/").split("/", 1)
        assert parts[0] == BUCKET, parts                       # path style: /bucket/key
        return (parts[1] if len(parts) > 1 else ""), dict(urllib.parse.parse_qsl(u.query))

    def do_PUT(self):
        body = self.rfile.read(int(self.headers.get("content-length") or 0))
        if not self._check("PUT", body):
            return self._reply(403, b"<Error><Code>SignatureDoesNotMatch</Code></Error>")
        key, _ = self._key()
        OBJECTS[key] = [body, time.time()]
        self._reply(200)

    def do_GET(self):
        if not self._check("GET"):
            return self._reply(403, b"<Error><Code>SignatureDoesNotMatch</Code></Error>")
        key, q = self._key()
        if q.get("list-type") == "2":                         # ListObjectsV2, two keys per page to exercise the continuation token
            keys = sorted(k for k in OBJECTS if k.startswith(q.get("prefix", "")))
            start = int(q.get("continuation-token") or 0)
            page = keys[start:start + 2]
            more = start + 2 < len(keys)
            items = "".join(f"<Contents><Key>{escape(k)}</Key><LastModified>"
                            f"{dt.datetime.fromtimestamp(OBJECTS[k][1], dt.timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.000Z')}</LastModified>"
                            f"<Size>{len(OBJECTS[k][0])}</Size></Contents>" for k in page)
            xml = (f'<?xml version="1.0" encoding="UTF-8"?><ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">'
                   f"<Name>{BUCKET}</Name><IsTruncated>{'true' if more else 'false'}</IsTruncated>{items}"
                   + (f"<NextContinuationToken>{start + 2}</NextContinuationToken>" if more else "") + "</ListBucketResult>")
            return self._reply(200, xml.encode())
        if key not in OBJECTS:
            return self._reply(404, b"<Error><Code>NoSuchKey</Code></Error>")
        self._reply(200, OBJECTS[key][0], "application/octet-stream")

    def do_DELETE(self):
        if not self._check("DELETE"):
            return self._reply(403)
        key, _ = self._key()
        OBJECTS.pop(key, None)
        self._reply(204)


def start(data_dir, **env):
    srv = subprocess.Popen([sys.executable, "-m", "uvicorn", "infraflow.main:app", "--port", str(PORT), "--log-level", "warning"],
                           cwd=APP, env={**ENV, "DATA_DIR": str(data_dir), **env})
    for _ in range(240):
        try:
            urllib.request.urlopen(BASE + "/api/health", timeout=1)
            return srv
        except OSError:
            time.sleep(0.25)
    srv.kill()
    raise SystemExit("server did not start")


def call(method, path, token=None, data=None, raw=False, headers=None):
    h = {"Content-Type": "application/json", **({"Authorization": f"Bearer {token}"} if token else {}), **(headers or {})}
    req = urllib.request.Request(BASE + path, method=method, data=json.dumps(data).encode() if data is not None else None, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            body = r.read()
            return r.status, (body, r.headers.get("content-type")) if raw else json.loads(body)
    except urllib.error.HTTPError as e:
        body = e.read()
        return e.code, (body, e.headers.get("content-type")) if raw else json.loads(body or b"{}")


def login(email):
    code, r = call("POST", "/api/auth/login", data={"email": email, "password": "demo1234"})
    assert code == 200, r
    return r["token"]


def py(data_dir, code, **env):
    out = subprocess.run([sys.executable, "-c", code], cwd=APP, capture_output=True, text=True, env={**ENV, "DATA_DIR": str(data_dir), **env})
    assert out.returncode == 0, out.stdout + out.stderr[-3000:]
    return out.stdout.strip()


SEED_JPEG = (APP / "infraflow" / "seed" / "receipts" / "taxi_seoul.jpg").read_bytes()


def jpeg(color):
    """A JPEG with its own bytes (and so its own content-addressed name): the seed photo plus a few bytes after its end."""
    return SEED_JPEG + bytes(color) + b"storage-test"


def main():
    fake = ThreadingHTTPServer(("127.0.0.1", FAKE), FakeS3)
    threading.Thread(target=fake.serve_forever, daemon=True).start()

    # ---- a folder per company, encryption round trip
    out = py(tempfile.mkdtemp(), """
from infraflow import storage, tenancy
print(storage._object_key("a.jpg"))
with tenancy.use(tenancy.get("acme")):
    print(storage._object_key("a.jpg"))
blob = storage._seal(b"receipt")
assert blob.startswith(storage.MAGIC) and b"receipt" not in blob and storage._open(blob) == b"receipt"
assert storage._open(b"plain") == b"plain"
""")
    assert out.splitlines() == ["infraflow-files/a.jpg", "infraflow-files/acme/a.jpg"], out
    print("✓ object names: one folder per company (infraflow-files/acme/…); AES-256-GCM round trip, older plain files still read")

    tmp = pathlib.Path(tempfile.mkdtemp())
    srv = start(tmp)
    try:
        assert any(k.startswith("infraflow-files/") and k.endswith(".jpg") for k in OBJECTS), "the demo's receipt images went to the bucket"
        assert not list((tmp / "uploads").glob("*")), "nothing is written to the data volume"
        minji, soyeon = login("minji@infraflow.demo"), login("soyeon@infraflow.demo")

        # ---- upload → bucket, encrypted
        raw = jpeg((200, 30, 30))
        code, r = call("POST", "/api/receipts/scan", minji, {"image": "data:image/jpeg;base64," + base64.b64encode(raw).decode()})
        assert code == 200 and r["receipt"].endswith(".jpg"), r
        key = f"infraflow-files/{r['receipt']}"
        assert key in OBJECTS and OBJECTS[key][0].startswith(b"IFF1") and raw not in OBJECTS[key][0], "stored encrypted"
        path = urllib.parse.urlsplit(r["receipt_url"])
        code, (body, ctype) = call("GET", f"{path.path}?{path.query}", raw=True)
        assert code == 200 and body == raw and ctype == "image/jpeg", (code, ctype)
        code, _ = call("GET", f"{path.path}?{path.query.replace('s=', 's=0')}", raw=True)
        assert code == 404, "a changed signature is still refused"
        print("✓ upload: the receipt goes to the bucket encrypted (nothing readable there), the signed link serves the original bytes")

        # ---- a file still on the volume (before the switch) is read and moved
        old = jpeg((30, 200, 30))
        import hashlib
        name = hashlib.sha256(old).hexdigest()[:32] + ".jpg"
        (tmp / "uploads").mkdir(exist_ok=True)
        (tmp / "uploads" / name).write_bytes(old)
        link = py(tmp, f"from infraflow import services\nprint(services.receipt_url('{name}'))")
        u = urllib.parse.urlsplit(link)
        code, (body, _) = call("GET", f"{u.path}?{u.query}", raw=True)
        assert code == 200 and body == old and f"infraflow-files/{name}" in OBJECTS, "read from the volume, copied to the bucket"
        print("✓ switching from the volume: a file not yet in the bucket is served from the volume and copied up")

        # ---- retention lists the bucket page by page and removes orphans only
        orphan = jpeg((30, 30, 200))
        oname = hashlib.sha256(orphan).hexdigest()[:32] + ".jpg"
        OBJECTS[f"infraflow-files/{oname}"] = [orphan, time.time() - 30 * 86400]
        listed_before = len([1 for m, p in LOG if "list-type=2" in p])
        code, job = call("POST", "/api/admin/jobs/retention", soyeon)
        assert code == 200 and job["ok"], job
        assert f"infraflow-files/{oname}" not in OBJECTS, "an old receipt no expense uses is removed"
        pages = len([1 for m, p in LOG if "list-type=2" in p]) - listed_before
        assert pages >= 3, f"the listing followed the continuation token ({pages} pages)"
        assert job["result"]["receipt_images"] >= 1, job
        in_use = py(tmp, "from infraflow import db\nprint(db.val(\"SELECT COUNT(*) FROM expenses WHERE receipt IS NOT NULL\"))")
        assert int(in_use) > 0 and all(f"infraflow-files/{e}" in OBJECTS for e in
               py(tmp, "from infraflow import db\nprint('\\n'.join(r['receipt'] for r in db.q('SELECT DISTINCT receipt FROM expenses WHERE receipt IS NOT NULL')))").split()), \
            "every receipt that is part of an expense stays"
        print(f"✓ retention: the bucket listed in {pages} pages (continuation token), orphans removed, receipts of expenses kept")

        # ---- health and the security check-up
        code, h = call("GET", "/api/health?detail=1", headers={"X-Health-Token": "health-token-0123456789"})
        assert {c["check"]: c["ok"] for c in h["checks"]}.get("files") is True, h
        code, sec = call("GET", "/api/admin/security", soyeon)
        item = [c for c in sec["checks"] if c["key"].startswith("files")][0]
        assert item["key"] == "files_s3e" and item["status"] == "ok" and item["vars"]["target"] == f"{BUCKET}/infraflow-files/", item
        print("✓ health check lists the bucket; Settings → Security: receipt files in the bucket, encrypted")
    finally:
        srv.terminate()
        srv.wait(10)

    # ---- push: the volume's files copied up; a bucket that refuses the key
    tmp2 = pathlib.Path(tempfile.mkdtemp())
    (tmp2 / "uploads").mkdir()
    files = {}
    for c in ((1, 2, 3), (4, 5, 6), (7, 8, 9)):
        b = jpeg(c)
        n = __import__("hashlib").sha256(b).hexdigest()[:32] + ".jpg"
        (tmp2 / "uploads" / n).write_bytes(b)
        files[n] = b
    out = py(tmp2, "from infraflow import storage\nprint(storage.main(['push']))", DEMO_MODE="false", SEED_DEMO="false")
    assert "'copied': 3" in out, out
    assert all(OBJECTS[f"infraflow-files/{n}"][0].startswith(b"IFF1") for n in files)
    out = py(tmp2, """
from infraflow import storage
try:
    storage.put("x.jpg", b"x"); print("stored")
except storage.StorageError as e:
    print("refused", str(e)[:40])
""", FILES_S3_SECRET="wrong-secret")
    assert out.startswith("refused") and "403" in out, out
    print("✓ python -m infraflow.storage push copies the volume's files (encrypted); a wrong key is refused by the bucket, not ignored")
    fake.shutdown()
    print("ALL STORAGE TESTS PASSED")


if __name__ == "__main__":
    main()
