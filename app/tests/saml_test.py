"""SAML 2.0 single sign-on (saml.py) against an identity provider played by this test.

The provider's signatures are made with the JDK's XML-signature implementation (tests/saml_signer/SamlSign.java) when
Java is installed — a second, independent implementation, so the server is not just agreeing with itself — and
otherwise with a small signer in this file.

* Sign-in works with a signed Assertion, a signed Response, both, and pretty-printed XML (whitespace around the signature).
* Refused: a changed NameID after signing, signature wrapping (a second, unsigned assertion; the signed one moved into
  Extensions), a comment inside the NameID used to cut it short, the wrong audience, recipient or issuer, an expired or
  not-yet-valid assertion, an unsolicited response, a replayed response, another key, SHA-1, a DOCTYPE/entity, an
  encrypted assertion, nothing signed, an address outside the company's domains.
* Metadata for the provider; the IT administrator sets it up (the certificate is checked when saved).

    cd app && python tests/saml_test.py
"""
import base64
import datetime as dt
import http.cookiejar
import json
import os
import pathlib
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.x509.oid import NameOID
from lxml import etree

APP = pathlib.Path(__file__).resolve().parents[1]
PORT = 8875
BASE = f"http://127.0.0.1:{PORT}"
IDP = "https://idp.acme.test/saml"
ENV = {**os.environ, "GEMINI_API_KEY": "", "ANTHROPIC_API_KEY": "", "OPENAI_BASE_URL": "", "EMBED_PROVIDER": "off", "AI_PROVIDER": "offline",
       "SECRET_KEY": "saml-test-secret-0123456789abcdef", "DEMO_MODE": "false", "SEED_DEMO": "true", "REQUIRE_2FA": "", "SCHEDULER_DELAY": "3600",
       "OIDC_ALLOW_HTTP": "1", "API_RATE_ANON_PER_MIN": "10000"}
NS_P, NS_A, NS_DS = "urn:oasis:names:tc:SAML:2.0:protocol", "urn:oasis:names:tc:SAML:2.0:assertion", "http://www.w3.org/2000/09/xmldsig#"
RSA_SHA256, RSA_SHA1 = "http://www.w3.org/2001/04/xmldsig-more#rsa-sha256", "http://www.w3.org/2000/09/xmldsig#rsa-sha1"
SHA256, SHA1 = "http://www.w3.org/2001/04/xmlenc#sha256", "http://www.w3.org/2000/09/xmldsig#sha1"
WORK = pathlib.Path(tempfile.mkdtemp())


# ---------------------------------------------------------------- the identity provider's key
def keypair(cn):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])
    now = dt.datetime.now(dt.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - dt.timedelta(days=1)).not_valid_after(now + dt.timedelta(days=365)).sign(key, hashes.SHA256()))
    return key, cert


KEY, CERT = keypair("idp.acme.test")
OTHER_KEY, OTHER_CERT = keypair("attacker.test")


class Signer:
    """Java (independent) when installed, else the fallback below."""
    def __init__(self):
        self.java = shutil.which("java") and shutil.which("javac")
        if self.java:
            subprocess.run(["javac", "-d", str(WORK), str(APP / "tests" / "saml_signer" / "SamlSign.java")], check=True, capture_output=True)

    def sign(self, xml: bytes, what: str, key=KEY, cert=CERT, alg=RSA_SHA256, digest=SHA256) -> bytes:
        if self.java:
            n = secrets.token_hex(4)
            (WORK / f"in{n}.xml").write_bytes(xml)
            (WORK / f"k{n}.der").write_bytes(key.private_bytes(serialization.Encoding.DER, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
            (WORK / f"c{n}.pem").write_bytes(cert.public_bytes(serialization.Encoding.PEM))
            out = subprocess.run(["java", "-cp", str(WORK), "SamlSign", str(WORK / f"in{n}.xml"), str(WORK / f"out{n}.xml"), str(WORK / f"k{n}.der"),
                                  str(WORK / f"c{n}.pem"), what, alg, digest], capture_output=True, text=True)
            assert out.returncode == 0, out.stderr[-1500:]
            return (WORK / f"out{n}.xml").read_bytes()
        return fallback_sign(xml, what, key, cert, alg, digest)


def fallback_sign(xml, what, key, cert, alg, digest):
    root = etree.fromstring(xml)
    el = root if what == "Response" else root.find(f"{{{NS_A}}}Assertion")
    ds = lambda tag, parent=None, **at: etree.SubElement(parent, f"{{{NS_DS}}}{tag}", **at) if parent is not None else etree.Element(f"{{{NS_DS}}}{tag}", nsmap={"ds": NS_DS}, **at)  # noqa: E731
    sig = ds("Signature")
    si = ds("SignedInfo", sig)
    ds("CanonicalizationMethod", si, Algorithm="http://www.w3.org/2001/10/xml-exc-c14n#")
    ds("SignatureMethod", si, Algorithm=alg)
    ref = ds("Reference", si, URI="#" + el.get("ID"))
    trs = ds("Transforms", ref)
    ds("Transform", trs, Algorithm="http://www.w3.org/2000/09/xmldsig#enveloped-signature")
    ds("Transform", trs, Algorithm="http://www.w3.org/2001/10/xml-exc-c14n#")
    ds("DigestMethod", ref, Algorithm=digest)
    dv = ds("DigestValue", ref)
    sv = ds("SignatureValue", sig)
    h = __import__("hashlib").sha256 if digest == SHA256 else __import__("hashlib").sha1
    dv.text = base64.b64encode(h(etree.tostring(el, method="c14n", exclusive=True, with_comments=False)).digest()).decode()
    issuer = el.find(f"{{{NS_A}}}Issuer")
    el.insert(el.index(issuer) + 1 if issuer is not None else 0, sig)
    data = etree.tostring(si, method="c14n", exclusive=True, with_comments=False)
    sv.text = base64.b64encode(key.sign(data, padding.PKCS1v15(), hashes.SHA256() if alg == RSA_SHA256 else hashes.SHA1())).decode()
    return etree.tostring(root)


# ---------------------------------------------------------------- the browser
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def browser():
    jar = http.cookiejar.CookieJar()
    return jar, urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar), NoRedirect)


def call(method, path, token=None, data=None):
    req = urllib.request.Request(BASE + path, method=method, data=json.dumps(data).encode() if data is not None else None,
                                 headers={"Content-Type": "application/json", **({"Authorization": f"Bearer {token}"} if token else {})})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            body = r.read()
            return r.status, (json.loads(body) if body[:1] in (b"{", b"[") else body)
    except urllib.error.HTTPError as e:
        body = e.read()
        return e.code, (json.loads(body) if body[:1] in (b"{", b"[") else body)


def begin():
    jar, op = browser()
    try:
        op.open(BASE + "/api/auth/sso/start", timeout=20)
        raise AssertionError("expected a redirect to the provider")
    except urllib.error.HTTPError as e:
        assert e.code == 302, e.code
        loc = e.headers["Location"]
    assert loc.startswith(IDP + "/sso?"), loc
    req = zlib.decompress(base64.b64decode(urllib.parse.parse_qs(urllib.parse.urlsplit(loc).query)["SAMLRequest"][0]), -15)
    r = etree.fromstring(req)
    assert r.tag == f"{{{NS_P}}}AuthnRequest" and r.get("Destination") == IDP + "/sso"
    return {"jar": jar, "op": op, "id": r.get("ID"), "acs": r.get("AssertionConsumerServiceURL"), "sp": r.find(f"{{{NS_A}}}Issuer").text}


def finish(b, xml: bytes):
    """POST the Response like the provider's auto-submitting form; returns (error code or None, session token or None)."""
    form = urllib.parse.urlencode({"SAMLResponse": base64.b64encode(xml).decode()}).encode()
    try:
        b["op"].open(urllib.request.Request(b["acs"], data=form, method="POST"), timeout=30)
        raise AssertionError("expected a redirect")
    except urllib.error.HTTPError as e:
        assert e.code == 303, e.code
        loc = e.headers["Location"]
    if "sso_error=" in loc:
        return urllib.parse.parse_qs(urllib.parse.urlsplit(loc).query)["sso_error"][0], None
    token = next((c.value for c in b["jar"] if c.name == "infraflow_session"), None)
    return None, token


def response(b, email="minji@infraflow.demo", *, audience=None, recipient=None, issuer=IDP, minutes=5, before=-1, in_response=True,
             pretty=False, nameid=None, status="urn:oasis:names:tc:SAML:2.0:status:Success"):
    now = dt.datetime.now(dt.timezone.utc)
    iso = lambda t: t.strftime("%Y-%m-%dT%H:%M:%SZ")      # noqa: E731
    irt = f' InResponseTo="{b["id"]}"' if in_response else ""
    nid = nameid if nameid is not None else email
    x = (f'<samlp:Response xmlns:samlp="{NS_P}" xmlns:saml="{NS_A}" ID="_r{secrets.token_hex(8)}" Version="2.0" IssueInstant="{iso(now)}"'
         f' Destination="{b["acs"]}"{irt}><saml:Issuer>{issuer}</saml:Issuer>'
         f'<samlp:Status><samlp:StatusCode Value="{status}"/></samlp:Status>'
         f'<saml:Assertion ID="_a{secrets.token_hex(8)}" Version="2.0" IssueInstant="{iso(now)}"><saml:Issuer>{issuer}</saml:Issuer>'
         f'<saml:Subject><saml:NameID Format="urn:oasis:names:tc:SAML:1.1:nameid-format:emailAddress">{nid}</saml:NameID>'
         f'<saml:SubjectConfirmation Method="urn:oasis:names:tc:SAML:2.0:cm:bearer"><saml:SubjectConfirmationData{irt}'
         f' NotOnOrAfter="{iso(now + dt.timedelta(minutes=minutes))}" Recipient="{recipient or b["acs"]}"/></saml:SubjectConfirmation></saml:Subject>'
         f'<saml:Conditions NotBefore="{iso(now + dt.timedelta(minutes=before))}" NotOnOrAfter="{iso(now + dt.timedelta(minutes=minutes))}">'
         f'<saml:AudienceRestriction><saml:Audience>{audience or b["sp"]}</saml:Audience></saml:AudienceRestriction></saml:Conditions>'
         f'<saml:AuthnStatement AuthnInstant="{iso(now)}"><saml:AuthnContext><saml:AuthnContextClassRef>'
         f'urn:oasis:names:tc:SAML:2.0:ac:classes:PasswordProtectedTransport</saml:AuthnContextClassRef></saml:AuthnContext></saml:AuthnStatement>'
         f'<saml:AttributeStatement><saml:Attribute Name="http://schemas.microsoft.com/identity/claims/displayname">'
         f'<saml:AttributeValue>Kim Minji</saml:AttributeValue></saml:Attribute></saml:AttributeStatement></saml:Assertion></samlp:Response>')
    if pretty:
        x = etree.tostring(etree.fromstring(x.encode()), pretty_print=True).decode()
    return x.encode()


def who(token):
    return call("GET", "/api/me", token)[1]["user"]["email"]


def main():
    signer = Signer()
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
        it = call("POST", "/api/auth/login", data={"email": "jaewon@infraflow.demo", "password": "demo1234"})[1]["token"]
        code, r = call("PUT", "/api/admin/sso", it, {"protocol": "saml", "saml_entity_id": IDP, "saml_sso_url": IDP + "/sso", "saml_cert": "not a certificate"})
        assert code == 400, r
        pem = CERT.public_bytes(serialization.Encoding.PEM).decode()
        bare = "".join(pem.splitlines()[1:-1])                   # as the provider's metadata shows it
        code, r = call("PUT", "/api/admin/sso", it, {"protocol": "saml", "saml_entity_id": IDP, "saml_sso_url": IDP + "/sso", "saml_cert": bare,
                                                     "domains": "infraflow.demo", "auto_create": False})
        assert code == 200 and r["enabled"], r
        code, r = call("POST", "/api/admin/sso/test", it, {})
        assert r["ok"] and "idp.acme.test" in r["message"], r
        s = call("GET", "/api/admin/sso", it)[1]
        assert s["saml_sp"]["acs"] == BASE + "/api/auth/saml/acs", s["saml_sp"]
        md = urllib.request.urlopen(BASE + "/api/auth/saml/metadata", timeout=10).read()
        assert b"AssertionConsumerService" in md and BASE.encode() + b"/api/auth/saml/acs" in md
        assert call("GET", "/api/config")[1]["sso"]["enabled"] is True
        print(f"✓ the IT administrator sets up SAML (certificate checked when saved); metadata for the provider · signer: "
              f"{'JDK javax.xml.crypto (independent)' if signer.java else 'fallback in this test'}")

        # ---- sign-in works
        for label, make in (("signed assertion", lambda b: signer.sign(response(b), "Assertion")),
                            ("signed response", lambda b: signer.sign(response(b), "Response")),
                            ("both signed", lambda b: signer.sign(signer.sign(response(b), "Assertion"), "Response")),
                            ("pretty-printed, whitespace around the signature", lambda b: signer.sign(response(b, pretty=True), "Assertion"))):
            b = begin()
            err, token = finish(b, make(b))
            assert err is None and token, (label, err)
            assert who(token) == "minji@infraflow.demo", label
        print("✓ sign-in with a signed assertion, a signed response, both, and pretty-printed XML")

        # ---- refused
        def refused(label, xml_for, want=None):
            b = begin()
            err, token = finish(b, xml_for(b))
            assert err and not token, f"{label}: accepted"
            assert want is None or err == want, f"{label}: {err} (expected {want})"
            return err

        def tamper(b):
            x = signer.sign(response(b), "Assertion")
            return x.replace(b"minji@infraflow.demo", b"soyeon@infraflow.demo")
        refused("NameID changed after signing", tamper, "signature")

        def wrap(b):              # XSW: the signed assertion moved into Extensions, a forged one in its place
            good = etree.fromstring(signer.sign(response(b), "Assertion"))
            signed = good.find(f"{{{NS_A}}}Assertion")
            forged = etree.fromstring(etree.tostring(signed))
            for s_ in forged.findall(f"{{{NS_DS}}}Signature"):
                forged.remove(s_)
            forged.find(f".//{{{NS_A}}}NameID").text = "soyeon@infraflow.demo"
            ext = etree.Element(f"{{{NS_P}}}Extensions")
            good.remove(signed)
            ext.append(signed)
            good.insert(1, ext)
            good.append(forged)
            return etree.tostring(good)
        refused("signature wrapping (signed assertion moved, forged one added)", wrap, "saml")

        def wrap_response(b):     # the whole signed response is genuine, but a second assertion is added after signing
            good = etree.fromstring(signer.sign(response(b), "Response"))
            extra = etree.fromstring(etree.tostring(good.find(f"{{{NS_A}}}Assertion")))
            extra.find(f".//{{{NS_A}}}NameID").text = "soyeon@infraflow.demo"
            good.append(extra)
            return etree.tostring(good)
        refused("a second assertion after the signed response", wrap_response, "saml")

        err = refused("a comment inside the NameID", lambda b: signer.sign(response(b, nameid="minji@infraflow.demo<!--x-->.attacker.test"), "Assertion"))
        assert err in ("domain", "no_account"), err
        refused("another application's audience", lambda b: signer.sign(response(b, audience="https://other.app/metadata"), "Assertion"), "saml")
        refused("another recipient", lambda b: signer.sign(response(b, recipient="https://other.app/acs"), "Assertion"), "saml")
        refused("another issuer", lambda b: signer.sign(response(b, issuer="https://evil.test/saml"), "Assertion"), "saml")
        refused("expired", lambda b: signer.sign(response(b, minutes=-5, before=-10), "Assertion"), "expired")
        refused("not valid yet", lambda b: signer.sign(response(b, before=10, minutes=20), "Assertion"), "expired")
        refused("unsolicited (no InResponseTo)", lambda b: signer.sign(response(b, in_response=False), "Assertion"), "saml")
        refused("signed with another key", lambda b: signer.sign(response(b), "Assertion", OTHER_KEY, OTHER_CERT), "signature")
        refused("SHA-1", lambda b: fallback_sign(response(b), "Assertion", KEY, CERT, RSA_SHA1, SHA1), "signature")
        refused("nothing signed", lambda b: response(b), "signature")
        refused("an address outside the company's domains", lambda b: signer.sign(response(b, email="minji@gmail.test"), "Assertion"), "domain")
        refused("the provider said no", lambda b: signer.sign(response(b, status="urn:oasis:names:tc:SAML:2.0:status:Responder"), "Response"), "denied")

        def doctype(b):
            x = signer.sign(response(b), "Assertion")
            return b'<?xml version="1.0"?><!DOCTYPE r [<!ENTITY e "minji@infraflow.demo">]>' + x
        refused("a DOCTYPE with an entity", doctype, "saml")

        def encrypted(b):
            x = etree.fromstring(response(b))
            a = x.find(f"{{{NS_A}}}Assertion")
            enc = etree.Element(f"{{{NS_A}}}EncryptedAssertion")
            x.replace(a, enc)
            return etree.tostring(x)
        refused("an encrypted assertion", encrypted, "saml")

        b = begin()
        x = signer.sign(response(b), "Assertion")
        assert finish(b, x)[0] is None
        assert finish(b, x)[0] is not None, "the same response twice"
        print("✓ refused: a changed NameID, signature wrapping (moved or added assertions), a comment cutting the NameID short,"
              " another audience, recipient or issuer, expired or not yet valid, unsolicited, another key, SHA-1, nothing signed,"
              " another domain, a DOCTYPE/entity, an encrypted assertion, a replayed response")

        # ---- no account, no auto-create; then auto-create
        refused("no account for the address", lambda b: signer.sign(response(b, email="newbie@infraflow.demo"), "Assertion"), "no_account")
        call("PUT", "/api/admin/sso", it, {"auto_create": True})
        b = begin()
        err, token = finish(b, signer.sign(response(b, email="newbie@infraflow.demo"), "Assertion"))
        assert err is None and who(token) == "newbie@infraflow.demo"
        print("✓ a new colleague gets an employee account at the first sign-in only when auto-create is on")
        print("ALL SAML TESTS PASSED")
    finally:
        srv.terminate()


if __name__ == "__main__":
    main()
