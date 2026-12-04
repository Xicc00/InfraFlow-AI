"""HTTPS certificate status for Settings: who issued it, which names/IPs it covers, when it expires, whether browsers
trust it, and whether it renews by itself.

Sources, in order: the certificate file mounted at CERT_FILE (the ZeroSSL IP-certificate setup; skipped when HTTPS_MODE is
domain or auto-ip), then the HTTPS endpoints next to this app (TLS_CHECK: Caddy, asked for PUBLIC_HOST by SNI). Results are cached for an hour.
"""
import datetime as dt
import ipaddress
import os
import pathlib
import socket
import ssl
import tempfile
import time

from . import config

_cache = {"at": 0, "value": None}


# ---- a minimal DER reader for the first certificate in a PEM file (public APIs only, no extra package) ----------------
_OID_O, _OID_CN, _OID_SAN = "2.5.4.10", "2.5.4.3", "2.5.29.17"


def _tlv(b, i):
    """(tag, value start, value end) of the DER element at i."""
    tag, n = b[i], b[i + 1]
    i += 2
    if n & 0x80:
        k = n & 0x7F
        n = int.from_bytes(b[i:i + k], "big")
        i += k
    return tag, i, i + n


def _children(b, start, end):
    out, i = [], start
    while i < end:
        tag, s, e = _tlv(b, i)
        out.append((tag, s, e))
        i = e
    return out


def _oid(v):
    first, rest, n, parts = v[0], [], 0, []
    for byte in v[1:]:
        n = (n << 7) | (byte & 0x7F)
        if not byte & 0x80:
            rest.append(n)
            n = 0
    return ".".join(map(str, [first // 40, first % 40, *rest]))


def _name(b, s, e):
    """{oid: text} of an X.501 Name."""
    out = {}
    for _, s1, e1 in _children(b, s, e):                     # SET
        for _, s2, e2 in _children(b, s1, e1):               # SEQUENCE {oid, value}
            (_, os_, oe), (_, vs, ve) = _children(b, s2, e2)[:2]
            out[_oid(b[os_:oe])] = b[vs:ve].decode("utf-8", "replace")
    return out


def _time(tag, v):
    t = v.decode()
    return dt.datetime.strptime(t, "%y%m%d%H%M%SZ" if tag == 0x17 else "%Y%m%d%H%M%SZ")


def _decode(pem_path):
    pem = pathlib.Path(pem_path).read_text()
    der = ssl.PEM_cert_to_DER_cert(pem[:pem.index("-----END CERTIFICATE-----") + 25])
    _, s, e = _tlv(der, 0)                                    # Certificate
    _, ts, te = _children(der, s, e)[0]                       # TBSCertificate
    f = _children(der, ts, te)
    if f[0][0] == 0xA0:                                       # [0] version
        f = f[1:]
    issuer = _name(der, f[2][1], f[2][2])
    (t1, a1, b1), (t2, a2, b2) = _children(der, f[3][1], f[3][2])
    names = []
    for tag, xs, xe in f[6:]:
        if tag != 0xA3:                                       # [3] extensions
            continue
        for _, es, ee in _children(der, *_children(der, xs, xe)[0][1:]):
            parts = _children(der, es, ee)
            if _oid(der[parts[0][1]:parts[0][2]]) != _OID_SAN:
                continue
            _, vs, ve = parts[-1]                             # OCTET STRING holding GeneralNames
            _, gs, ge = _tlv(der, vs)
            for gtag, ns, ne in _children(der, gs, ge):
                if gtag == 0x82:
                    names.append(der[ns:ne].decode())
                elif gtag == 0x87:
                    names.append(str(ipaddress.ip_address(der[ns:ne])))
    return {"not_after": _time(t2, der[a2:b2]), "not_before": _time(t1, der[a1:b1]),
            "issuer": issuer.get(_OID_O) or issuer.get(_OID_CN, ""), "names": names}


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
    # With an automatic certificate (domain / auto-ip) Caddy serves its own; a ZeroSSL file left in ./certs is no longer in use
    if config.HTTPS_MODE not in ("domain", "auto-ip") and config.CERT_FILE.is_file():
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
