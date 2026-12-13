"""Licence keys for private installations (one company on its own server): which plan it bought and until when.

A key is  IFL1.<payload>.<signature>  — the payload is JSON (customer, plan, departments, seats, documents, expires,
optionally domain), base64url; the signature is Ed25519 by the vendor's private key, checked with the vendor's public
key (LICENSE_PUBLIC_KEY, or the file infraflow/license_public.key shipped with the build). With a valid key the plan
limits come from it (plan.py); an expired, invalid or foreign key counts as an ended plan: daily work continues,
adding people, departments or documents waits for a new key. Without LICENSE_KEY, PLAN from .env applies as before.

This is a contract check, not copy protection: whoever runs the source code can remove it.

The vendor (never on a customer's server):
  python -m infraflow.license keygen vendor.key            → the private key file and the public key to ship
  python -m infraflow.license issue vendor.key --customer "ACME Corp" --plan company --expires 2027-12-31
  python -m infraflow.license show IFL1....
"""
import base64
import datetime as dt
import json
import pathlib
import sys

from . import config

PREFIX = "IFL1"
PUBLIC_FILE = pathlib.Path(__file__).resolve().parent / "license_public.key"
_cache: dict = {}


class LicenseError(Exception):
    pass


def _b64e(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def _b64d(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def public_key_text() -> str:
    if config.LICENSE_PUBLIC_KEY:
        return config.LICENSE_PUBLIC_KEY.strip()
    return PUBLIC_FILE.read_text().strip() if PUBLIC_FILE.is_file() else ""


def _public(text: str):
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    if "BEGIN" in text:
        return serialization.load_pem_public_key(text.encode())
    return Ed25519PublicKey.from_public_bytes(base64.b64decode(text))


def verify(key: str, public: str = None, today: dt.date = None, domain: str = None) -> dict:
    """The licence's payload, or LicenseError saying why not (format, signature, expired, domain)."""
    from cryptography.exceptions import InvalidSignature
    public = public if public is not None else public_key_text()
    if not public:
        raise LicenseError("no vendor public key on this server (LICENSE_PUBLIC_KEY)")
    try:
        prefix, body, sig = (key or "").strip().split(".")
        if prefix != PREFIX:
            raise ValueError
        payload = _b64d(body)
        signature = _b64d(sig)
    except ValueError as e:
        raise LicenseError("not a licence key") from e
    try:
        _public(public).verify(signature, f"{PREFIX}.{body}".encode())
    except (InvalidSignature, ValueError) as e:
        raise LicenseError("the signature does not match (wrong vendor key or a changed licence)") from e
    data = json.loads(payload)
    exp = dt.date.fromisoformat(data["expires"]) if data.get("expires") else None
    if exp and exp < (today or dt.date.today()):
        raise LicenseError(f"expired on {exp.isoformat()}")
    want = (data.get("domain") or "").lower()
    here = (domain if domain is not None else (config.DOMAIN or "")).lower()
    if want and here and here != want and not here.endswith("." + want):
        raise LicenseError(f"issued for {want}, this server is {here}")
    return data


def current() -> dict:
    """{'key': bool, 'ok': bool, 'payload': {...}, 'error': str} for LICENSE_KEY, checked once a day."""
    if not config.LICENSE_KEY:
        return {"key": False, "ok": False, "payload": {}, "error": ""}
    day = dt.date.today().isoformat()
    if _cache.get("day") != day:
        try:
            _cache.update(day=day, value={"key": True, "ok": True, "payload": verify(config.LICENSE_KEY), "error": ""})
        except LicenseError as e:
            payload = {}
            try:                                         # still show who it was for and when it ended
                payload = json.loads(_b64d(config.LICENSE_KEY.split(".")[1]))
            except Exception:  # noqa: BLE001
                pass
            _cache.update(day=day, value={"key": True, "ok": False, "payload": payload, "error": str(e)})
    return _cache["value"]


# ---------------------------------------------------------------- the vendor's tools
def keygen(path: str) -> str:
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    k = Ed25519PrivateKey.generate()
    p = pathlib.Path(path)
    p.write_bytes(k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    p.chmod(0o600)
    return base64.b64encode(k.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)).decode()


def issue(private_pem: bytes, **payload) -> str:
    from cryptography.hazmat.primitives import serialization
    k = serialization.load_pem_private_key(private_pem, password=None)
    payload = {k2: v for k2, v in payload.items() if v not in (None, "")}
    payload.setdefault("issued", dt.date.today().isoformat())
    body = _b64e(json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode())
    return f"{PREFIX}.{body}.{_b64e(k.sign(f'{PREFIX}.{body}'.encode()))}"


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(prog="python -m infraflow.license")
    sub = ap.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("keygen", help="make the vendor's key pair")
    g.add_argument("private_key_file")
    i = sub.add_parser("issue", help="sign a licence")
    i.add_argument("private_key_file")
    i.add_argument("--customer", required=True)
    i.add_argument("--plan", required=True, choices=["pilot", "department", "company", "enterprise"])
    i.add_argument("--departments", type=int)
    i.add_argument("--seats", type=int)
    i.add_argument("--documents", type=int)
    i.add_argument("--expires", required=True, help="YYYY-MM-DD")
    i.add_argument("--domain")
    s = sub.add_parser("show", help="read a licence (and check it when a public key is given)")
    s.add_argument("key")
    s.add_argument("--public")
    a = ap.parse_args(argv)
    if a.cmd == "keygen":
        pub = keygen(a.private_key_file)
        print(f"private key: {a.private_key_file} (keep it offline; never on a customer's server)")
        print(f"public key (LICENSE_PUBLIC_KEY, or put it in infraflow/license_public.key):\n{pub}")
    elif a.cmd == "issue":
        dt.date.fromisoformat(a.expires)
        print(issue(pathlib.Path(a.private_key_file).read_bytes(), customer=a.customer, plan=a.plan, departments=a.departments,
                    seats=a.seats, documents=a.documents, expires=a.expires, domain=a.domain))
    else:
        print(json.dumps(json.loads(_b64d(a.key.split(".")[1])), indent=2, ensure_ascii=False))
        if a.public:
            try:
                verify(a.key, a.public, domain="")
                print("signature: ok")
            except LicenseError as e:
                print(f"not valid: {e}")
                return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
