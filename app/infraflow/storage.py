"""Where receipt files (images, PDF e-receipts) are kept.

  FILES_STORAGE=local (default)  the data volume: DATA_DIR/uploads (one folder per company with TENANCY=multi)
  FILES_STORAGE=s3               an S3-compatible bucket — AWS S3, Alibaba Cloud OSS, NCP Object Storage, Cloudflare R2,
                                 MinIO — so several app servers see the same files. Requests are signed with AWS
                                 Signature V4 (offsite.sign); no extra library.

The bucket settings default to the off-site backup's (BACKUP_REMOTE_URL, _BUCKET, _REGION, _KEY_ID, _SECRET,
_PATH_STYLE) with their own prefix (FILES_S3_PREFIX), so one bucket can hold both. Keep the bucket private.
FILES_ENCRYPTION_KEY (optional) encrypts every file with AES-256-GCM before it leaves the server: someone who gets
the bucket gets nothing readable. Files are named by their content's hash, so writing the same receipt twice is harmless.

Switching an installation from local to s3: files still on the volume are read from there (and copied to the bucket
when read); `python -m infraflow.storage push` copies them all at once.
"""
import datetime as dt
import hashlib
import logging
import os
import urllib.error
import urllib.parse
import urllib.request
import defusedxml.ElementTree as ET                # the bucket's XML answers: no entities, no external references

from . import config, net, tenancy

log = logging.getLogger("infraflow.storage")
MAGIC = b"IFF1"                       # an encrypted file: MAGIC + 12-byte nonce + AES-GCM ciphertext
TYPES = {"jpg": "image/jpeg", "png": "image/png", "webp": "image/webp", "pdf": "application/pdf"}


class StorageError(Exception):
    pass


def backend() -> str:
    return "s3" if config.FILES_STORAGE == "s3" else "local"


def s3_settings() -> dict:
    return {"url": config.FILES_S3_URL or config.BACKUP_REMOTE_URL, "bucket": config.FILES_S3_BUCKET or config.BACKUP_REMOTE_BUCKET,
            "region": config.FILES_S3_REGION or config.BACKUP_REMOTE_REGION, "key_id": config.FILES_S3_KEY_ID or config.BACKUP_REMOTE_KEY_ID,
            "secret": config.FILES_S3_SECRET or config.BACKUP_REMOTE_SECRET, "prefix": config.FILES_S3_PREFIX,
            "path_style": config.FILES_S3_PATH_STYLE if config.FILES_S3_URL else config.BACKUP_REMOTE_PATH_STYLE}


def ready() -> bool:
    s = s3_settings()
    return backend() == "local" or all(s[k] for k in ("url", "bucket", "key_id", "secret"))


# ---------------------------------------------------------------- encryption at rest in the bucket
def _key() -> bytes:
    return hashlib.sha256(("infraflow-files|" + config.FILES_ENCRYPTION_KEY).encode()).digest()


def _seal(raw: bytes) -> bytes:
    if not config.FILES_ENCRYPTION_KEY:
        return raw
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    nonce = os.urandom(12)
    return MAGIC + nonce + AESGCM(_key()).encrypt(nonce, raw, MAGIC)


def _open(blob: bytes) -> bytes:
    if not blob.startswith(MAGIC):
        return blob                    # written before encryption was turned on
    if not config.FILES_ENCRYPTION_KEY:
        raise StorageError("this file is encrypted and FILES_ENCRYPTION_KEY is not set")
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    return AESGCM(_key()).decrypt(blob[4:16], blob[16:], MAGIC)


# ---------------------------------------------------------------- S3
def _object_key(name: str) -> str:
    slug = tenancy.key()
    return f"{s3_settings()['prefix']}{slug + '/' if slug and not slug.startswith('@') else ''}{name}"


def _url(key: str = "", query: str = "") -> str:
    s = s3_settings()
    base = urllib.parse.urlsplit(s["url"].rstrip("/"))
    path = urllib.parse.quote(key, safe="/-_.~")
    root = f"{base.scheme}://{base.netloc}/{s['bucket']}" if s["path_style"] else f"{base.scheme}://{s['bucket']}.{base.netloc}"
    return f"{root}/{path}" + (f"?{query}" if query else "")


def _s3(method: str, url: str, body: bytes = b"", headers=None):
    from .offsite import sign
    s = s3_settings()
    h = sign(method, url, s["region"], s["key_id"], s["secret"], body, headers or {})
    h.pop("host", None)
    req = urllib.request.Request(url, data=body if method in ("PUT", "POST") else None, method=method, headers=h)
    try:
        with net.urlopen(req, timeout=60) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return 404, b""
        raise StorageError(f"{method} {e.code}: {e.read().decode(errors='replace')[:200]}") from e
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise StorageError(f"{method}: {e}") from e


# ---------------------------------------------------------------- the interface
def _local(name: str):
    return tenancy.current().upload_dir / name


def put(name: str, raw: bytes):
    """Keep a file (content-addressed names: an existing one is left as it is)."""
    if backend() == "local":
        p = _local(name)
        if not p.exists():
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(raw)
        return
    _s3("PUT", _url(_object_key(name)), _seal(raw), {"content-type": "application/octet-stream"})


def get(name: str):
    """The file's bytes, or None when there is no such file."""
    if backend() == "local":
        p = _local(name)
        return p.read_bytes() if p.is_file() else None
    code, blob = _s3("GET", _url(_object_key(name)))
    if code == 200:
        return _open(blob)
    p = _local(name)                                   # not moved to the bucket yet: read it here, copy it there
    if p.is_file():
        raw = p.read_bytes()
        try:
            put(name, raw)
        except StorageError as e:
            log.warning("copying %s to the bucket failed: %s", name, e)
        return raw
    return None


def delete(name: str):
    if backend() == "local":
        _local(name).unlink(missing_ok=True)
        return
    _s3("DELETE", _url(_object_key(name)))
    _local(name).unlink(missing_ok=True)


def listing():
    """(name, modified as epoch seconds) of every file of the current company."""
    if backend() == "local":
        d = tenancy.current().upload_dir
        for p in (d.glob("*") if d.is_dir() else []):
            if p.is_file():
                yield p.name, p.stat().st_mtime
        return
    prefix = _object_key("")
    token = None
    while True:
        q = {"list-type": "2", "prefix": prefix, **({"continuation-token": token} if token else {})}
        code, raw = _s3("GET", _url("", urllib.parse.urlencode(q, quote_via=urllib.parse.quote)))
        if code != 200:
            return
        root = ET.fromstring(raw)
        ns = root.tag.split("}")[0] + "}" if root.tag.startswith("{") else ""
        for c in root.findall(f"{ns}Contents"):
            key = c.findtext(f"{ns}Key") or ""
            name = key[len(prefix):]
            if not name or "/" in name:
                continue
            when = c.findtext(f"{ns}LastModified") or ""
            try:
                ts = dt.datetime.fromisoformat(when.replace("Z", "+00:00")).timestamp()
            except ValueError:
                ts = 0
            yield name, ts
        if (root.findtext(f"{ns}IsTruncated") or "").lower() != "true":
            return
        token = root.findtext(f"{ns}NextContinuationToken")
        if not token:
            return


def content_type(name: str) -> str:
    return TYPES.get(name.rsplit(".", 1)[-1].lower(), "application/octet-stream")


def push() -> dict:
    """Copy every file still on the volume to the bucket (after switching to FILES_STORAGE=s3)."""
    if backend() != "s3" or not ready():
        raise StorageError("set FILES_STORAGE=s3 and the bucket settings first")
    done = 0
    d = tenancy.current().upload_dir
    for p in (d.glob("*") if d.is_dir() else []):
        if p.is_file():
            put(p.name, p.read_bytes())
            done += 1
    return {"copied": done}


def status() -> dict:
    s = s3_settings()
    return {"backend": backend(), "ready": ready(), "encrypted": backend() == "s3" and bool(config.FILES_ENCRYPTION_KEY),
            "target": f"{s['bucket']}/{s['prefix']}" if backend() == "s3" else None}


def main(argv=None):
    import sys
    args = sys.argv[1:] if argv is None else argv
    if args[:1] != ["push"]:
        print("usage: python -m infraflow.storage push    copy the files on the data volume to the bucket (FILES_STORAGE=s3)")
        return 1
    logging.basicConfig(level=logging.INFO)
    if tenancy.multi():
        from . import control
        for row in control.tenants():
            with tenancy.use(control.open_tenant(row["slug"], row)):
                print(row["slug"], push())
    else:
        print(push())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
