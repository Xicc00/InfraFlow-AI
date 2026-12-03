"""HTTPS certificate status for Settings: who issued it, which names/IPs it covers, when it expires, whether browsers
trust it, and whether it renews by itself.

Sources, in order: the certificate file mounted at CERT_FILE (the ZeroSSL IP-certificate setup), then the HTTPS
endpoints next to this app (TLS_CHECK: Caddy, or the app-https container). Results are cached for an hour.
"""
import datetime as dt
import ipaddress
import os
import socket
import ssl
import tempfile
import time

from . import config

_cache = {"at": 0, "value": None}


def _decode(pem_path):
    d = ssl._ssl._test_decode_cert(str(pem_path))          # stdlib parser (no extra dependency)
    flat = lambda seq: {k: v for rdn in seq for (k, v) in rdn}
    return {"not_after": dt.datetime.strptime(d["notAfter"], "%b %d %H:%M:%S %Y %Z"),
            "not_before": dt.datetime.strptime(d["notBefore"], "%b %d %H:%M:%S %Y %Z"),
            "issuer": flat(d.get("issuer", ())).get("organizationName") or flat(d.get("issuer", ())).get("commonName", ""),
            "names": [v for _, v in d.get("subjectAltName", ())]}


def _is_ip(s):
    try:
        ipaddress.ip_address(s)
        return True
    except ValueError:
        return False


def _from_endpoint(host, port):
    sni = config.PUBLIC_HOST if config.PUBLIC_HOST and not _is_ip(config.PUBLIC_HOST) else None
    ctx = ssl.create_default_context()
    ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE
    with socket.create_connection((host, port), timeout=2) as s, ctx.wrap_socket(s, server_hostname=sni) as t:
        der = t.getpeercert(binary_form=True)
    trusted, why = True, ""
    try:                                                  # chain check against the system's trusted roots
        v = ssl.create_default_context()
        v.check_hostname = False
        with socket.create_connection((host, port), timeout=2) as s, v.wrap_socket(s, server_hostname=sni):
            pass
    except ssl.SSLCertVerificationError as e:
        trusted, why = False, e.verify_message or str(e)
    except OSError:
        pass
    fd, path = tempfile.mkstemp(suffix=".pem")
    try:
        with os.fdopen(fd, "w") as f:
            f.write(ssl.DER_cert_to_PEM_cert(der))
        info = _decode(path)
    finally:
        os.unlink(path)
    return {**info, "trusted": trusted, "trust_error": why}


def _summary(info, source, auto):
    left = (info["not_after"] - dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)).total_seconds() / 86400
    life = (info["not_after"] - info["not_before"]).total_seconds() / 86400
    level = "bad" if left < 3 else "warn" if left < 14 and not auto else "ok"
    if info.get("trusted") is False:
        level = "bad"
    host_ok = not config.PUBLIC_HOST or config.PUBLIC_HOST in info["names"]
    return {"found": True, "source": source, "issuer": info["issuer"], "names": info["names"], "valid_until": info["not_after"].isoformat() + "Z",
            "days_left": round(left, 1), "lifetime_days": round(life), "auto_renew": auto, "trusted": info.get("trusted"),
            "trust_error": info.get("trust_error", ""), "covers_public_host": host_ok, "public_host": config.PUBLIC_HOST, "level": level}


def status(force=False):
    if not force and _cache["value"] and time.time() - _cache["at"] < 3600:
        return _cache["value"]
    out = {"found": False, "level": "unknown", "public_host": config.PUBLIC_HOST, "checked": []}
    if config.CERT_FILE.is_file():
        try:
            out = _summary(_decode(config.CERT_FILE), f"file {config.CERT_FILE}", auto=False)
        except (ssl.SSLError, ValueError, KeyError, OSError) as e:
            out["checked"].append(f"{config.CERT_FILE}: {e}")
    if not out["found"]:
        for item in [x.strip() for x in config.TLS_CHECK.split(",") if x.strip()]:
            host, _, port = item.rpartition(":")
            try:
                out = _summary(_from_endpoint(host, int(port)), item, auto=host == "caddy")
                break
            except (OSError, ssl.SSLError, ValueError, KeyError) as e:
                out["checked"].append(f"{item}: {type(e).__name__}")
    _cache.update(at=time.time(), value=out)
    return out
