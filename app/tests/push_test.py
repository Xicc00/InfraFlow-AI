"""The installable app and push notifications.

- the message encryption gives exactly RFC 8291's published example (Appendix A);
- the manifest, the service worker and the icons are served (the worker and the manifest never cached for long);
- a browser subscribes (a fake push service plays Google / Mozilla / Apple); addresses that are not a push service and
  broken keys are refused;
- a notification reaches the push service signed with VAPID (RFC 8292, checked with the server's public key) and
  encrypted so that only the subscribing browser can read it (the test decrypts it with the browser's private key);
- a subscription the push service reports as gone is deleted; signing a device out and deactivating a person stop them.

    cd app && python tests/push_test.py
"""
import base64
import json
import os
import pathlib
import struct
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import jwt
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

APP = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APP))
PORT, PUSH_PORT = 8889, 8890
BASE, PUSH = f"http://127.0.0.1:{PORT}", f"http://127.0.0.1:{PUSH_PORT}"
DATA = tempfile.mkdtemp()
ENV = {**os.environ, "GEMINI_API_KEY": "", "ANTHROPIC_API_KEY": "", "OPENAI_BASE_URL": "", "EMBED_PROVIDER": "off", "AI_PROVIDER": "offline",
       "SECRET_KEY": "push-secret-0123456789abcdef-0123456", "DEMO_MODE": "false", "SEED_DEMO": "true", "REQUIRE_2FA": "", "DATA_DIR": DATA,
       "SCHEDULER_DELAY": "3600", "API_RATE_PER_MIN": "100000", "API_RATE_ANON_PER_MIN": "100000", "PUSH_EXTRA_HOSTS": "127.0.0.1",
       "PUSH_CONTACT": "mailto:it@infraflow.demo"}
os.environ.update({k: ENV[k] for k in ("DATA_DIR", "SECRET_KEY", "AI_PROVIDER", "EMBED_PROVIDER", "GEMINI_API_KEY", "ANTHROPIC_API_KEY", "OPENAI_BASE_URL",
                                       "PUSH_EXTRA_HOSTS")})
GOT = []            # [(path, headers, body)]
failures = []


def check(ok, what):
    print(("  ok  " if ok else "  FAIL ") + what)
    if not ok:
        failures.append(what)


def b64u(b):
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def unb64u(s):
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


class PushService(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        body = self.rfile.read(int(self.headers["content-length"]))
        GOT.append((self.path, {k.lower(): v for k, v in self.headers.items()}, body))
        self.send_response(410 if self.path.endswith("/gone") else 201)
        self.send_header("Content-Length", "0")
        self.end_headers()


class Browser:
    """What a browser keeps for one subscription: its key pair and auth secret."""
    def __init__(self, path):
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.auth = os.urandom(16)
        self.endpoint = PUSH + path

    def sub(self):
        pub = self.key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
        return {"endpoint": self.endpoint, "keys": {"p256dh": b64u(pub), "auth": b64u(self.auth)}}

    def decrypt(self, body):
        """RFC 8291, the receiving side (written here independently of the server's code)."""
        salt, rs, idlen = body[:16], struct.unpack("!I", body[16:20])[0], body[20]
        as_pub, ct = body[21:21 + idlen], body[21 + idlen:]
        ua_pub = self.key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
        shared = self.key.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), as_pub))
        hk = lambda salt_, ikm, info, n: HKDF(hashes.SHA256(), n, salt_, info).derive(ikm)   # noqa: E731
        ikm = hk(self.auth, shared, b"WebPush: info\x00" + ua_pub + as_pub, 32)
        plain = AESGCM(hk(salt, ikm, b"Content-Encoding: aes128gcm\x00", 16)).decrypt(hk(salt, ikm, b"Content-Encoding: nonce\x00", 12), ct, None)
        assert rs == 4096 and plain.endswith(b"\x02")
        return json.loads(plain[:-1])


def call(method, path, token=None, data=None):
    req = urllib.request.Request(BASE + path, method=method, data=json.dumps(data if data is not None else {}).encode() if method != "GET" else None,
                                 headers={"Content-Type": "application/json", **({"Authorization": f"Bearer {token}"} if token else {})})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            raw = r.read()
            return r.status, (json.loads(raw) if raw[:1] in (b"{", b"[") else raw), dict(r.headers)
    except urllib.error.HTTPError as e:
        raw = e.read()
        return e.code, (json.loads(raw) if raw[:1] in (b"{", b"[") else raw), dict(e.headers)


def login(email):
    code, r, _ = call("POST", "/api/auth/login", data={"email": email, "password": "demo1234"})
    assert code == 200, (email, code, r)
    return r["token"]


def wait_for(n, timeout=10):
    end = time.time() + timeout
    while len(GOT) < n and time.time() < end:
        time.sleep(0.05)
    return len(GOT) >= n


def main():
    from infraflow import webpush
    print("RFC 8291 example")
    as_priv = ec.derive_private_key(int.from_bytes(unb64u("yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw"), "big"), ec.SECP256R1())
    body = webpush.encrypt(b"When I grow up, I want to be a watermelon", "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4",
                           "BTBZMqHH6r4Tts7J_aSIgg", salt=unb64u("DGv6ra1nlYgDCS1FRnbzlw"), server=as_priv)
    check(b64u(body) == "DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl7A_yl95bQpu6cVPTpK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSxsj_Qulcy4a-fN",
          "the encrypted body is byte for byte the RFC's")
    for ok, url in ((True, "https://fcm.googleapis.com/fcm/send/abc"), (True, "https://updates.push.services.mozilla.com/wpush/v2/x"),
                    (True, "https://web.push.apple.com/QF1"), (True, "https://db5p.notify.windows.com/w/?token=x"),
                    (False, "https://evil.example.com/push"), (False, "http://fcm.googleapis.com/x"), (False, "http://169.254.169.254/latest"),
                    (False, "file:///etc/passwd")):
        check(webpush.endpoint_ok(url) == ok, f"{url[:45]}: {'a push service' if ok else 'refused'}")

    svc = ThreadingHTTPServer(("127.0.0.1", PUSH_PORT), PushService)
    threading.Thread(target=svc.serve_forever, daemon=True).start()
    srv = subprocess.Popen([sys.executable, "-m", "uvicorn", "infraflow.main:app", "--port", str(PORT), "--log-level", "warning"], cwd=APP, env=ENV)
    for _ in range(240):
        try:
            urllib.request.urlopen(BASE + "/api/health", timeout=1)
            break
        except OSError:
            time.sleep(0.25)
    try:
        from infraflow import db
        print("the installable app")
        code, page, _ = call("GET", "/")
        check(b'rel="manifest" href="/manifest.webmanifest"' in page and b"apple-touch-icon" in page, "the page links the manifest and the home-screen icon")
        code, man, h = call("GET", "/manifest.webmanifest")
        man = json.loads(man) if isinstance(man, bytes) else man
        check(code == 200 and h.get("content-type", "").startswith("application/manifest+json") and man["display"] == "standalone"
              and any(i.get("purpose") == "maskable" for i in man["icons"]), "manifest: standalone, with a maskable icon")
        code, sw, h = call("GET", "/sw.js")
        check(code == 200 and h.get("cache-control") == "no-cache" and b"/api/" in sw and b"showNotification" in sw, "the service worker: always checked, no API caching")
        code, png, h = call("GET", "/icons/icon-192.png")
        check(code == 200 and png[:8] == b"\x89PNG\r\n\x1a\n", "the icons are served")

        print("subscribing")
        emp, admin = login("minji@infraflow.demo"), login("soyeon@infraflow.demo")
        code, k, _ = call("GET", "/api/push/key", emp)
        check(code == 200 and k["enabled"] and k["key"] == webpush.public_key() and len(unb64u(k["key"])) == 65,
              "the server's key: the same in every process (from SECRET_KEY)")
        phone, laptop = Browser("/push/minji-phone"), Browser("/push/minji-laptop")
        check(call("POST", "/api/push/subscribe", emp, {**phone.sub(), "endpoint": "https://evil.example.com/x"})[0] == 400, "not a push service: refused")
        bad = phone.sub()
        bad["keys"]["auth"] = "AAAA"
        check(call("POST", "/api/push/subscribe", emp, bad)[0] == 400, "a broken key: refused")
        check(call("POST", "/api/push/subscribe", emp, phone.sub())[0] == 200 and call("POST", "/api/push/subscribe", emp, laptop.sub())[0] == 200,
              "phone and laptop subscribed")
        check(call("POST", "/api/push/subscribe", emp, phone.sub())[0] == 200 and db.val("SELECT COUNT(*) FROM push_subscriptions") == 2,
              "subscribing again keeps one row per browser")
        check(call("GET", "/api/push/key", emp)[1]["devices"] == 2, "two devices")

        print("a notification")
        code, _, _ = call("POST", "/api/push/test", emp)
        check(code == 200 and wait_for(2), "the test reaches both devices")
        for path, hdr, body in GOT[:2]:
            dev = phone if path.endswith("phone") else laptop
            msg = dev.decrypt(body)
            check(msg["title"] == "InfraFlow AI" and msg["tag"] == "test" and msg["url"] == "/#/home", f"{path}: decrypted with the browser's key")
            t, kk = hdr["authorization"].removeprefix("vapid t=").split(", k=")
            pub = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), unb64u(kk))
            claims = jwt.decode(t, pub, algorithms=["ES256"], audience=PUSH)
            check(kk == k["key"] and claims["sub"] == "mailto:it@infraflow.demo" and claims["exp"] - time.time() < 24 * 3600,
                  "VAPID: signed by the server's key, for this push service, short-lived")
            check(hdr["content-encoding"] == "aes128gcm" and int(hdr["ttl"]) > 0 and b"InfraFlow" not in body, "encrypted (aes128gcm): the service cannot read it")
        GOT.clear()
        code, r, _ = call("POST", "/api/tickets", emp, {"subject": "Can I bring my own monitor arm?"})
        call("POST", f"/api/tickets/{r['ticket_id']}/answer", admin, {"answer": "Yes — the Admin desk mounts it for you.", "publish": False})
        check(wait_for(2), "an answer from the Admin desk is pushed")
        msg = phone.decrypt(next(b for p, _, b in GOT if p.endswith("phone")))
        check("monitor arm" in msg["body"] or "monitor arm" in msg["title"], f"it says what happened: {msg['title']}")
        check(msg["url"] == "/#/requests", "and opens My requests")

        print("ending")
        gone = Browser("/push/gone")
        call("POST", "/api/push/subscribe", emp, gone.sub())
        GOT.clear()
        call("POST", "/api/push/test", emp)
        wait_for(3)
        time.sleep(0.5)
        check(db.val("SELECT COUNT(*) FROM push_subscriptions WHERE endpoint_hash IS NOT NULL AND endpoint LIKE '%/gone'") == 0,
              "a subscription the service reports gone (410) is deleted")
        check(call("POST", "/api/push/unsubscribe", emp, {"endpoint": laptop.endpoint})[0] == 200
              and db.val("SELECT COUNT(*) FROM push_subscriptions") == 1, "signing the laptop out stops it")
        yuna = login("yuna@infraflow.demo")
        call("POST", "/api/push/subscribe", yuna, Browser("/push/yuna").sub())
        uid = db.q1("SELECT id FROM users WHERE email='yuna@infraflow.demo'")["id"]
        code, r, _ = call("PATCH", f"/api/admin/users/{uid}", admin, {"active": False})
        check(code == 200 and not db.val("SELECT COUNT(*) FROM push_subscriptions WHERE user_id=?", uid), "a person who leaves gets no more")
        check(call("POST", "/api/push/test", login("jiwoo@infraflow.demo"))[0] == 400, "a test without a device asks to turn it on first")
    finally:
        srv.terminate()
        srv.wait(10)
        svc.shutdown()


if __name__ == "__main__":
    main()
    if failures:
        print(f"✗ {len(failures)} failed")
        sys.exit(1)
    print("✓ installable app and push: RFC 8291 example, manifest and worker served, VAPID-signed encrypted pushes, gone and signed-out devices removed")
