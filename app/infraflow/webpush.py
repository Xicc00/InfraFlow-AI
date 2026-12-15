"""Web Push: notifications on the phone or computer, also when the app is closed (RFC 8030 delivery, RFC 8291 message
encryption, RFC 8292 VAPID). No extra library: the cryptography package does the P-256 and AES-GCM work.

- the server's key pair (VAPID) is derived from SECRET_KEY, so every worker and every restart signs with the same key;
  VAPID_PRIVATE_KEY sets one explicitly;
- the browser's subscription (endpoint + its own public key + auth secret) is stored per person and device;
- each message is encrypted for that browser only — the push service (Google, Mozilla, Apple, Microsoft) cannot read it;
- endpoints must be on a known push service (no requests to arbitrary addresses); a subscription the service reports as
  gone (404 / 410) is deleted."""
import base64
import hashlib
import json
import logging
import os
import struct
import time
import urllib.error
import urllib.parse
import urllib.request

import jwt
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from . import config, db, net

log = logging.getLogger("infraflow.webpush")
PUSH_HOSTS = ("fcm.googleapis.com", "android.googleapis.com", "updates.push.services.mozilla.com", "push.services.mozilla.com",
              "web.push.apple.com", "notify.windows.com", "wns2-par02p.notify.windows.com")
PUSH_SUFFIXES = (".push.services.mozilla.com", ".notify.windows.com", ".push.apple.com", ".googleapis.com")
TTL = 24 * 3600
_key = None


def b64u(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def unb64u(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def private_key():
    """The server's VAPID key: VAPID_PRIVATE_KEY, or one derived from SECRET_KEY (stable across workers)."""
    global _key
    if _key is None:
        raw = config.VAPID_PRIVATE_KEY.strip()
        if raw.startswith("-----BEGIN"):
            _key = serialization.load_pem_private_key(raw.encode(), password=None)
        elif raw:
            _key = ec.derive_private_key(int.from_bytes(unb64u(raw), "big"), ec.SECP256R1())
        else:
            n = 0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551
            seed = hashlib.sha256(b"infraflow web push vapid\0" + config.SECRET_KEY.encode()).digest()
            _key = ec.derive_private_key(int.from_bytes(seed, "big") % (n - 1) + 1, ec.SECP256R1())
    return _key


def public_key() -> str:
    """applicationServerKey for pushManager.subscribe (uncompressed point, base64url)."""
    return b64u(private_key().public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint))


def endpoint_ok(url: str) -> bool:
    try:
        u = urllib.parse.urlsplit(url)
    except ValueError:
        return False
    host = (u.hostname or "").lower()
    if host in config.PUSH_EXTRA_HOSTS or f"{host}:{u.port}" in config.PUSH_EXTRA_HOSTS:
        return u.scheme in ("https", "http")
    return u.scheme == "https" and (host in PUSH_HOSTS or host.endswith(PUSH_SUFFIXES)) and len(url) < 1000


def _hkdf(salt, ikm, info, length):
    return HKDF(algorithm=hashes.SHA256(), length=length, salt=salt, info=info).derive(ikm)


def encrypt(payload: bytes, p256dh: str, auth: str, salt=None, server=None) -> bytes:
    """RFC 8291 (aes128gcm): the body of the push message, readable only by the browser that subscribed."""
    ua_pub = unb64u(p256dh)
    auth_secret = unb64u(auth)
    server = server or ec.generate_private_key(ec.SECP256R1())
    as_pub = server.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    shared = server.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), ua_pub))
    ikm = _hkdf(auth_secret, shared, b"WebPush: info\x00" + ua_pub + as_pub, 32)
    salt = salt or os.urandom(16)
    cek = _hkdf(salt, ikm, b"Content-Encoding: aes128gcm\x00", 16)
    nonce = _hkdf(salt, ikm, b"Content-Encoding: nonce\x00", 12)
    body = AESGCM(cek).encrypt(nonce, payload + b"\x02", None)          # one record: the padding delimiter 0x02
    return salt + struct.pack("!IB", 4096, len(as_pub)) + as_pub + body


def vapid_header(endpoint: str) -> str:
    u = urllib.parse.urlsplit(endpoint)
    claims = {"aud": f"{u.scheme}://{u.netloc}", "exp": int(time.time()) + 12 * 3600,
              "sub": config.PUSH_CONTACT or (f"mailto:{config.SMTP_FROM}" if config.SMTP_FROM else (config.APP_URL or "mailto:admin@localhost"))}
    pem = private_key().private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    token = jwt.encode(claims, pem, algorithm="ES256", headers={"typ": "JWT"})
    return f"vapid t={token}, k={public_key()}"


def deliver(sub: dict, message: dict) -> int:
    """Send one message to one subscription; returns the push service's HTTP status (0: not reached)."""
    body = encrypt(json.dumps(message, ensure_ascii=False).encode()[:3000], sub["p256dh"], sub["auth"])
    req = urllib.request.Request(sub["endpoint"], data=body, method="POST", headers={
        "TTL": str(TTL), "Content-Encoding": "aes128gcm", "Content-Type": "application/octet-stream", "Urgency": "normal",
        "Authorization": vapid_header(sub["endpoint"])})
    try:
        with net.urlopen(req, timeout=10) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code
    except (OSError, ValueError) as e:
        log.warning("push to %s failed: %s", urllib.parse.urlsplit(sub["endpoint"]).hostname, e)
        return 0


def send_to_user(user_id, title, body, url="/", tag=None):
    """Push to every device the person subscribed (in the background; never raises)."""
    if not config.WEB_PUSH:
        return
    try:
        subs = db.q("SELECT id, endpoint, p256dh, auth FROM push_subscriptions WHERE user_id=?", user_id)
    except Exception:  # noqa: BLE001 — a database without the table yet (during a migration)
        return
    if not subs:
        return
    from . import tenancy
    message = {"title": title[:120], "body": body[:400], "url": "/#" + url if url.startswith("/") and not url.startswith("/#") else url, "tag": tag}
    tenancy.spawn(_send_all, subs, message)


def _send_all(subs, message):
    for s in subs:
        status = deliver(s, message)
        if status in (404, 410):                     # the browser unsubscribed or the subscription expired
            db.ex("DELETE FROM push_subscriptions WHERE id=?", s["id"])
        elif 200 <= status < 300:
            db.ex("UPDATE push_subscriptions SET last_ok=?, failures=0 WHERE id=?", db.now_s(), s["id"])
        else:
            db.ex("UPDATE push_subscriptions SET failures=COALESCE(failures,0)+1 WHERE id=?", s["id"])
            db.ex("DELETE FROM push_subscriptions WHERE id=? AND failures>=20", s["id"])


def forget_user(user_id):
    """Someone who leaves gets no more notifications on their devices."""
    db.ex("DELETE FROM push_subscriptions WHERE user_id=?", user_id)
