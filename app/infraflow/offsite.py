"""Encrypted copies of the backups off the server: a disk failure or a lost server no longer takes the backups with it.

- Encryption: AES-256-GCM with a key derived from BACKUP_ENCRYPTION_KEY (scrypt, a new salt for every file). The file is
  "IFB1" + salt (16 bytes) + nonce (12 bytes) + ciphertext and tag; without the passphrase it is unreadable, and a
  changed byte makes decryption fail instead of restoring damaged data.
      python -m infraflow.backup decrypt infraflow-20261208-030000-daily.db.enc restored.db
- Storage: any S3-compatible bucket — AWS S3, Alibaba Cloud OSS, Naver Cloud, MinIO — with an AWS Signature V4 PUT
  (standard library only). Set BACKUP_REMOTE_URL (e.g. https://s3.ap-northeast-2.amazonaws.com or
  https://oss-ap-northeast-2.aliyuncs.com), BACKUP_REMOTE_BUCKET, BACKUP_REMOTE_REGION, BACKUP_REMOTE_KEY_ID,
  BACKUP_REMOTE_SECRET and BACKUP_ENCRYPTION_KEY. Nothing is ever uploaded unencrypted.
- Use a bucket with versioning or a lifecycle rule (e.g. keep 90 days) and a key that may only put objects.
"""
import datetime as dt
import hashlib
import hmac
import logging
import os
import urllib.error
import urllib.parse
import urllib.request

from . import config, db

log = logging.getLogger("infraflow.offsite")
MAGIC = b"IFB1"


# ------------------------------------------------------------------------------------------------------------ encryption
def _key(passphrase: str, salt: bytes) -> bytes:
    return hashlib.scrypt(passphrase.encode(), salt=salt, n=2 ** 15, r=8, p=1, maxmem=64 * 1024 * 1024, dklen=32)


def encrypt(data: bytes, passphrase: str) -> bytes:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    salt, nonce = os.urandom(16), os.urandom(12)
    return MAGIC + salt + nonce + AESGCM(_key(passphrase, salt)).encrypt(nonce, data, MAGIC)


def decrypt(blob: bytes, passphrase: str) -> bytes:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    if blob[:4] != MAGIC:
        raise ValueError("not an InfraFlow encrypted backup")
    salt, nonce = blob[4:20], blob[20:32]
    return AESGCM(_key(passphrase, salt)).decrypt(nonce, blob[32:], MAGIC)     # InvalidTag on a wrong key or a changed byte


# -------------------------------------------------------------------------------------------------- AWS Signature V4
def _hmac(key: bytes, msg: str) -> bytes:
    return hmac.new(key, msg.encode(), hashlib.sha256).digest()


def sign(method: str, url: str, region: str, key_id: str, secret: str, body: bytes = b"", headers=None, now=None, service="s3"):
    """Headers (lower-case names) for an S3 request signed with AWS Signature Version 4."""
    now = now or dt.datetime.now(dt.timezone.utc)
    u = urllib.parse.urlsplit(url)
    amz_date, day = now.strftime("%Y%m%dT%H%M%SZ"), now.strftime("%Y%m%d")
    payload = hashlib.sha256(body).hexdigest()
    h = {"host": u.netloc, "x-amz-content-sha256": payload, "x-amz-date": amz_date, **{k.lower(): str(v) for k, v in (headers or {}).items()}}
    query = "&".join(sorted(f"{urllib.parse.quote(k, safe='-_.~')}={urllib.parse.quote(v, safe='-_.~')}"
                            for k, v in urllib.parse.parse_qsl(u.query, keep_blank_values=True)))
    names = sorted(h)
    canonical = "\n".join([method, urllib.parse.quote(u.path or "/", safe="/-_.~"), query,
                           "".join(f"{k}:{' '.join(h[k].split())}\n" for k in names), ";".join(names), payload])
    scope = f"{day}/{region}/{service}/aws4_request"
    to_sign = "\n".join(["AWS4-HMAC-SHA256", amz_date, scope, hashlib.sha256(canonical.encode()).hexdigest()])
    k = _hmac(_hmac(_hmac(_hmac(("AWS4" + secret).encode(), day), region), service), "aws4_request")
    h["authorization"] = (f"AWS4-HMAC-SHA256 Credential={key_id}/{scope}, SignedHeaders={';'.join(names)}, "
                          f"Signature={hmac.new(k, to_sign.encode(), hashlib.sha256).hexdigest()}")
    return h


# ------------------------------------------------------------------------------------------------------------- upload
def configured() -> bool:
    return bool(config.BACKUP_REMOTE_URL and config.BACKUP_REMOTE_BUCKET and config.BACKUP_REMOTE_KEY_ID
                and config.BACKUP_REMOTE_SECRET and config.BACKUP_ENCRYPTION_KEY)


def object_url(name: str) -> str:
    base = urllib.parse.urlsplit(config.BACKUP_REMOTE_URL.rstrip("/"))
    from . import tenancy
    slug = tenancy.key()                                  # several companies on one installation: a folder each
    key = urllib.parse.quote(f"{config.BACKUP_REMOTE_PREFIX}{slug + '/' if slug else ''}{name}", safe="/-_.~")
    if config.BACKUP_REMOTE_PATH_STYLE:                   # MinIO and other self-hosted stores
        return f"{base.scheme}://{base.netloc}/{config.BACKUP_REMOTE_BUCKET}/{key}"
    return f"{base.scheme}://{config.BACKUP_REMOTE_BUCKET}.{base.netloc}/{key}"


def upload(path) -> dict:
    """Encrypt one backup file and PUT it to the bucket. Records the outcome for Settings → Backups."""
    name = path.name + ".enc"
    try:
        blob = encrypt(path.read_bytes(), config.BACKUP_ENCRYPTION_KEY)
        url = object_url(name)
        headers = sign("PUT", url, config.BACKUP_REMOTE_REGION, config.BACKUP_REMOTE_KEY_ID, config.BACKUP_REMOTE_SECRET, blob,
                       {"content-type": "application/octet-stream"})
        req = urllib.request.Request(url, data=blob, method="PUT", headers=headers)
        with urllib.request.urlopen(req, timeout=120) as r:
            if r.status >= 300:
                raise OSError(f"HTTP {r.status}")
        out = {"ok": True, "name": name, "size": len(blob), "at": db.now_s()}
        log.info("off-site copy uploaded: %s (%.1f kB, encrypted)", name, len(blob) / 1024)
    except urllib.error.HTTPError as e:
        out = {"ok": False, "name": name, "error": f"HTTP {e.code}: {e.read().decode(errors='replace')[:200]}", "at": db.now_s()}
    except Exception as e:  # noqa: BLE001 — a failed upload is reported in Settings, the local backup stays
        out = {"ok": False, "name": name, "error": str(e)[:240], "at": db.now_s()}
    if not out["ok"]:
        log.warning("off-site copy failed: %s", out["error"])
    db.set_setting("backup_offsite", out)
    return out


def status() -> dict:
    return {"configured": configured(), "partly": bool(config.BACKUP_REMOTE_URL or config.BACKUP_REMOTE_BUCKET) and not configured(),
            "target": f"{config.BACKUP_REMOTE_BUCKET}/{config.BACKUP_REMOTE_PREFIX}" if config.BACKUP_REMOTE_BUCKET else None,
            "last": db.get_setting("backup_offsite")}
