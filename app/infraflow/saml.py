"""Single sign-on with SAML 2.0 (service provider): for companies whose identity provider speaks SAML only — older AD FS
set-ups, Korean groupware and HR suites, or a policy that requires it. OpenID Connect (sso.py) stays the first choice.

Flow: /api/auth/sso/start (protocol "saml") sends the browser to the provider with an AuthnRequest (HTTP-Redirect
binding); the provider posts the signed Response back to /api/auth/saml/acs (HTTP-POST binding).

What is checked, and why it is safe without a general-purpose XML-signature library — the profile accepted is narrow:
* The XML is parsed without a DTD, entities or network access; a document with a DOCTYPE is refused (XXE, entity bombs).
* Exactly one Assertion and no EncryptedAssertion; the Response or the Assertion (or both) must carry an enveloped
  XML signature: one Reference to that element's own ID, the enveloped-signature and (exclusive) canonicalisation
  transforms only, SHA-256/512 digests, RSA-SHA256/512 or ECDSA-SHA256 signatures — SHA-1 and anything else refused.
* The signature is checked with the provider's certificate from the settings; a key or certificate inside the message
  is never used.
* Everything is then read from the bytes that were signed (the canonical form of the signed element, parsed again), not
  from the document that arrived — so a second, unsigned assertion moved somewhere else (signature wrapping) or a comment
  inside the NameID (comment truncation) cannot change who signs in.
* Issuer, Audience (this site), Recipient (this ACS address), NotBefore / NotOnOrAfter (2 minutes leeway), bearer
  confirmation, InResponseTo = an AuthnRequest this server sent in the last 10 minutes (used once), and the Assertion ID
  is remembered until it expires, so a response cannot be replayed. Unsolicited (IdP-initiated) responses are refused.
"""
import base64
import datetime as dt
import hashlib
import hmac
import secrets
import urllib.parse
import zlib

from lxml import etree

from . import config, db, shared, sso, tenancy

NS = {"samlp": "urn:oasis:names:tc:SAML:2.0:protocol", "saml": "urn:oasis:names:tc:SAML:2.0:assertion", "ds": "http://www.w3.org/2000/09/xmldsig#"}
EXC_C14N = "http://www.w3.org/2001/10/xml-exc-c14n#"
C14N = "http://www.w3.org/TR/2001/REC-xml-c14n-20010315"
ENVELOPED = "http://www.w3.org/2000/09/xmldsig#enveloped-signature"
DIGESTS = {"http://www.w3.org/2001/04/xmlenc#sha256": hashlib.sha256, "http://www.w3.org/2001/04/xmlenc#sha512": hashlib.sha512}
SIGNATURES = {"http://www.w3.org/2001/04/xmldsig-more#rsa-sha256": ("rsa", "sha256"), "http://www.w3.org/2001/04/xmldsig-more#rsa-sha512": ("rsa", "sha512"),
              "http://www.w3.org/2001/04/xmldsig-more#ecdsa-sha256": ("ec", "sha256")}
SUCCESS = "urn:oasis:names:tc:SAML:2.0:status:Success"
BEARER = "urn:oasis:names:tc:SAML:2.0:cm:bearer"
EMAIL_ATTRS = ("email", "mail", "emailaddress", "http://schemas.xmlsoap.org/ws/2005/05/identity/claims/emailaddress", "urn:oid:0.9.2342.19200300.100.1.3")
NAME_ATTRS = ("displayname", "name", "http://schemas.microsoft.com/identity/claims/displayname", "http://schemas.xmlsoap.org/ws/2005/05/identity/claims/name",
              "urn:oid:2.16.840.1.113730.3.1.241")
LEEWAY = dt.timedelta(minutes=2)
MAX_RESPONSE = 256 * 1024


class SAMLError(sso.SSOError):
    pass


def _parser():
    return etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False, dtd_validation=False, huge_tree=False, remove_pis=True)


def parse(raw: bytes):
    if len(raw) > MAX_RESPONSE:
        raise SAMLError("saml", "response too large")
    if b"<!DOCTYPE" in raw.upper() or b"<!ENTITY" in raw.upper():
        raise SAMLError("saml", "a DOCTYPE or entity is not allowed")
    try:
        root = etree.fromstring(raw, _parser())  # nosec B320 # no DTD, no entities, no network; a DOCTYPE was refused above
    except etree.XMLSyntaxError as e:
        raise SAMLError("saml", f"not XML: {str(e)[:80]}")
    if root.getroottree().docinfo.doctype:
        raise SAMLError("saml", "a DOCTYPE is not allowed")
    return root


# ---------------------------------------------------------------- settings (kept with the OIDC ones in sso.settings)
def urls(base: str) -> dict:
    base = base.rstrip("/")
    return {"entity_id": base + "/api/auth/saml/metadata", "acs": base + "/api/auth/saml/acs", "metadata": base + "/api/auth/saml/metadata"}


def certificate(pem: str):
    from cryptography import x509
    pem = (pem or "").strip()
    if pem and "BEGIN CERTIFICATE" not in pem:                 # pasted as bare base64 (as in the provider's metadata)
        body = "".join(pem.split())
        pem = "-----BEGIN CERTIFICATE-----\n" + "\n".join(body[i:i + 64] for i in range(0, len(body), 64)) + "\n-----END CERTIFICATE-----\n"
    return x509.load_pem_x509_certificate(pem.encode())


def metadata(base: str) -> str:
    u = urls(base)
    return (f'<?xml version="1.0" encoding="UTF-8"?>\n<md:EntityDescriptor xmlns:md="urn:oasis:names:tc:SAML:2.0:metadata" entityID="{u["entity_id"]}">'
            f'<md:SPSSODescriptor AuthnRequestsSigned="false" WantAssertionsSigned="true" protocolSupportEnumeration="urn:oasis:names:tc:SAML:2.0:protocol">'
            f'<md:NameIDFormat>urn:oasis:names:tc:SAML:1.1:nameid-format:emailAddress</md:NameIDFormat>'
            f'<md:AssertionConsumerService Binding="urn:oasis:names:tc:SAML:2.0:bindings:HTTP-POST" Location="{u["acs"]}" index="0" isDefault="true"/>'
            f'</md:SPSSODescriptor></md:EntityDescriptor>\n')


# ---------------------------------------------------------------- the request
def _now():
    return dt.datetime.now(dt.timezone.utc)


def _iso(t):
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def _binding(rid: str) -> str:
    return hmac.new(config.SECRET_KEY.encode(), f"saml:{tenancy.key()}:{rid}".encode(), hashlib.sha256).hexdigest()


def start(base: str):
    """(the provider's URL with the AuthnRequest, the request ID's cookie value)."""
    s = sso.settings()
    u = urls(base)
    rid = "_" + secrets.token_hex(20)
    xml = (f'<samlp:AuthnRequest xmlns:samlp="{NS["samlp"]}" xmlns:saml="{NS["saml"]}" ID="{rid}" Version="2.0" IssueInstant="{_iso(_now())}" '
           f'Destination="{_esc(s["saml_sso_url"])}" AssertionConsumerServiceURL="{_esc(u["acs"])}" '
           f'ProtocolBinding="urn:oasis:names:tc:SAML:2.0:bindings:HTTP-POST"><saml:Issuer>{_esc(u["entity_id"])}</saml:Issuer>'
           f'<samlp:NameIDPolicy Format="urn:oasis:names:tc:SAML:1.1:nameid-format:emailAddress" AllowCreate="true"/></samlp:AuthnRequest>')
    shared.add(f"saml-req:{rid}", 600)                       # used once, within 10 minutes
    deflated = zlib.compress(xml.encode())[2:-4]              # raw DEFLATE (the HTTP-Redirect binding)
    q = urllib.parse.urlencode({"SAMLRequest": base64.b64encode(deflated).decode()})
    sep = "&" if "?" in s["saml_sso_url"] else "?"
    return f'{s["saml_sso_url"]}{sep}{q}', f"{rid}.{_binding(rid)}"


def _esc(v: str) -> str:
    return (v or "").replace("&", "&amp;").replace("<", "&lt;").replace('"', "&quot;")


# ---------------------------------------------------------------- the signature
def _c14n(el, method: str, prefixes=None) -> bytes:
    return etree.tostring(el, method="c14n", exclusive=method == EXC_C14N, with_comments=False, inclusive_ns_prefixes=prefixes or None)


def _only(parent, path):
    found = parent.findall(path, NS)
    if len(found) != 1:
        raise SAMLError("signature", f"expected one {path}, found {len(found)}")
    return found[0]


def _prefixes(el):
    inc = el.find("{http://www.w3.org/2001/10/xml-exc-c14n#}InclusiveNamespaces")
    return (inc.get("PrefixList") or "").split() if inc is not None else None


def verify(el, cert):
    """Check the enveloped signature of el (a Response or an Assertion) with the provider's certificate. Returns the signed
    element as it was signed — parsed again from the canonical bytes the digest covers — which is all the caller reads."""
    sigs = el.findall("ds:Signature", NS)
    if len(sigs) != 1:
        raise SAMLError("signature", "the element is not signed" if not sigs else "more than one signature")
    sig = sigs[0]
    si = _only(sig, "ds:SignedInfo")
    c14n_alg = _only(si, "ds:CanonicalizationMethod").get("Algorithm")
    if c14n_alg not in (EXC_C14N, C14N):
        raise SAMLError("signature", f"canonicalisation {c14n_alg} is not accepted")
    sig_alg = SIGNATURES.get(_only(si, "ds:SignatureMethod").get("Algorithm"))
    if not sig_alg:
        raise SAMLError("signature", "signature algorithm not accepted (SHA-256 or better)")
    ref = _only(si, "ds:Reference")
    el_id = el.get("ID") or ""
    if not el_id or ref.get("URI") != "#" + el_id:
        raise SAMLError("signature", "the signature does not cover this element")
    ref_c14n, prefixes = C14N, None
    for tr in ref.findall("ds:Transforms/ds:Transform", NS):
        alg = tr.get("Algorithm")
        if alg == ENVELOPED:
            continue
        if alg in (EXC_C14N, C14N):
            ref_c14n, prefixes = alg, _prefixes(tr)
            continue
        raise SAMLError("signature", f"transform {alg} is not accepted")
    if ref.find("ds:Transforms/ds:Transform[@Algorithm='%s']" % ENVELOPED, NS) is None:
        raise SAMLError("signature", "only enveloped signatures are accepted")
    digest = DIGESTS.get(_only(ref, "ds:DigestMethod").get("Algorithm"))
    if not digest:
        raise SAMLError("signature", "digest algorithm not accepted (SHA-256 or better)")

    # the digest: el without its signature (the enveloped-signature transform), canonicalised where it stands — inclusive
    # canonicalisation brings the namespaces in scope from the ancestors. The signature is taken out for this and put back;
    # the text after it stays in place, as the transform removes the element only.
    idx, prev, tail = el.index(sig), sig.getprevious(), sig.tail
    keep = (prev.tail if prev is not None else el.text)
    if tail:
        if prev is not None:
            prev.tail = (prev.tail or "") + tail
        else:
            el.text = (el.text or "") + tail
    el.remove(sig)
    try:
        signed = _c14n(el, ref_c14n, prefixes)
    finally:
        if prev is not None:
            prev.tail = keep
        else:
            el.text = keep
        el.insert(idx, sig)
        sig.tail = tail
    want = base64.b64decode("".join((_only(ref, "ds:DigestValue").text or "").split()))
    if not hmac.compare_digest(digest(signed).digest(), want):
        raise SAMLError("signature", "the digest does not match: the element was changed")

    # the signature over SignedInfo, with the configured certificate only
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa
    value = base64.b64decode("".join((_only(sig, "ds:SignatureValue").text or "").split()))
    data = _c14n(si, c14n_alg, _prefixes(_only(si, "ds:CanonicalizationMethod")))
    key, h = cert.public_key(), (hashes.SHA256() if sig_alg[1] == "sha256" else hashes.SHA512())
    try:
        if sig_alg[0] == "rsa" and isinstance(key, rsa.RSAPublicKey):
            key.verify(value, data, padding.PKCS1v15(), h)
        elif sig_alg[0] == "ec" and isinstance(key, ec.EllipticCurvePublicKey):
            from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
            n = len(value) // 2
            key.verify(encode_dss_signature(int.from_bytes(value[:n], "big"), int.from_bytes(value[n:], "big")), data, ec.ECDSA(h))
        else:
            raise SAMLError("signature", "the certificate's key does not fit the signature algorithm")
    except InvalidSignature:
        raise SAMLError("signature", "the signature is not the provider's")
    return parse(signed)


# ---------------------------------------------------------------- the response
def _time(v):
    try:
        t = dt.datetime.fromisoformat((v or "").replace("Z", "+00:00"))
    except ValueError:
        raise SAMLError("saml", f"bad time {v!r}")
    return t if t.tzinfo else t.replace(tzinfo=dt.timezone.utc)          # SAML times are UTC


def _text(el) -> str:
    return "".join(el.itertext()).strip() if el is not None else ""


def finish(saml_response: str, cookie: str, base: str, https: bool):
    """Check the provider's Response; returns the user row (sso.link: the e-mail's account, created when auto-create is on)."""
    s = sso.settings()
    if s.get("protocol") != "saml" or not sso.enabled():
        raise SAMLError("off")
    try:
        raw = base64.b64decode(saml_response or "", validate=False)
    except ValueError:
        raise SAMLError("saml", "not base64")
    root = parse(raw)
    if root.tag != f"{{{NS['samlp']}}}Response":
        raise SAMLError("saml", "not a SAML Response")
    if root.findall(".//saml:EncryptedAssertion", NS):
        raise SAMLError("saml", "encrypted assertions are not supported: switch off assertion encryption for this application")
    if len(root.findall(".//saml:Assertion", NS)) != 1:
        raise SAMLError("saml", "expected exactly one assertion")
    cert = certificate(s["saml_cert"])

    top = _only(root, "saml:Assertion")                         # the one assertion, directly in the Response
    response = verify(root, cert) if root.find("ds:Signature", NS) is not None else None
    if top.find("ds:Signature", NS) is not None:
        assertion = verify(top, cert)
    elif response is not None:
        assertion = _only(response, "saml:Assertion")           # covered by the response's signature
    else:
        raise SAMLError("signature", "neither the response nor the assertion is signed")
    status_from = response if response is not None else root   # the status of an unsigned envelope is only a hint
    code = status_from.find("samlp:Status/samlp:StatusCode", NS)
    if code is None or code.get("Value") != SUCCESS:
        raise SAMLError("denied", code.get("Value") if code is not None else "no status")

    u, now = urls(base), _now()
    if _text(assertion.find("saml:Issuer", NS)) != s["saml_entity_id"]:
        raise SAMLError("saml", "issued by another provider")
    cond = assertion.find("saml:Conditions", NS)
    if cond is None:
        raise SAMLError("saml", "no conditions")
    if cond.get("NotBefore") and now + LEEWAY < _time(cond.get("NotBefore")):
        raise SAMLError("expired", "not valid yet")
    if not cond.get("NotOnOrAfter") or now - LEEWAY >= _time(cond.get("NotOnOrAfter")):
        raise SAMLError("expired", "expired")
    audiences = [_text(a) for a in cond.findall("saml:AudienceRestriction/saml:Audience", NS)]
    if u["entity_id"] not in audiences:
        raise SAMLError("saml", "meant for another application")
    rid = None
    for sc in assertion.findall("saml:Subject/saml:SubjectConfirmation", NS):
        d = sc.find("saml:SubjectConfirmationData", NS)
        if sc.get("Method") != BEARER or d is None:
            continue
        if d.get("Recipient") != u["acs"] or not d.get("NotOnOrAfter") or now - LEEWAY >= _time(d.get("NotOnOrAfter")):
            continue
        rid = d.get("InResponseTo")
        break
    else:
        raise SAMLError("saml", "no valid bearer confirmation for this address")
    if not rid:
        raise SAMLError("saml", "unsolicited responses are not accepted: start the sign-in from InfraFlow")
    c_rid, _, c_sig = (cookie or "").partition(".")
    if https and not (c_rid == rid and hmac.compare_digest(c_sig, _binding(rid))):
        raise SAMLError("state", "this browser did not start this sign-in")
    if not shared.get(f"saml-req:{rid}"):
        raise SAMLError("expired", "the sign-in request is unknown, expired or already used")
    shared.delete(f"saml-req:{rid}")
    aid = assertion.get("ID") or ""
    ttl = max(60, int((_time(cond.get("NotOnOrAfter")) - now + LEEWAY).total_seconds()))
    if not aid or not shared.add(f"saml-assertion:{aid}", ttl):
        raise SAMLError("saml", "this assertion was used already")

    nameid = _text(assertion.find("saml:Subject/saml:NameID", NS))
    attrs = {}
    for a in assertion.findall("saml:AttributeStatement/saml:Attribute", NS):
        vals = [_text(v) for v in a.findall("saml:AttributeValue", NS)]
        if vals:
            attrs[(a.get("Name") or "").lower()] = vals[0]
            if a.get("FriendlyName"):
                attrs[a.get("FriendlyName").lower()] = vals[0]
    email = next((attrs[k.lower()] for k in EMAIL_ATTRS if attrs.get(k.lower())), "") or (nameid if "@" in nameid else "")
    email = email.strip().lower()
    if "@" not in email:
        raise SAMLError("email")
    if s["domains"] and email.split("@", 1)[1] not in s["domains"]:
        raise SAMLError("domain")
    name = next((attrs[k.lower()] for k in NAME_ATTRS if attrs.get(k.lower())), "")
    return sso.link(email, {"sub": f"saml:{nameid or email}", "name": name}, s)
