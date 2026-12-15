"""Receipts forwarded by e-mail, read from a fake IMAP mailbox (the real imaplib client talks to it).

- a forwarded PDF e-receipt, a photo and an e-receipt in the body of an HTML e-mail become receipts in the sender's inbox
  (the body kept as a PDF of its text), with a notification;
- refused: a sender who is not an employee, a forged sender (the receiving server's DMARC verdict failed, or only a
  verdict the sender wrote himself), an auto-reply; the same message twice is handled once;
- messages are marked read; the IT administrator sees what came of each one and can check the mailbox now.

    cd app && python tests/mailin_test.py
"""
import base64
import io
import json
import os
import pathlib
import socketserver
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from email.message import EmailMessage

APP = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APP))
PORT, IMAP_PORT = 8887, 8143
BASE = f"http://127.0.0.1:{PORT}"
DATA = tempfile.mkdtemp()
SAMPLES = APP / "infraflow" / "seed" / "receipts"
ENV = {**os.environ, "GEMINI_API_KEY": "", "ANTHROPIC_API_KEY": "", "OPENAI_BASE_URL": "", "EMBED_PROVIDER": "off", "AI_PROVIDER": "offline",
       "SECRET_KEY": "mailin-secret-0123456789abcdef-0123", "DEMO_MODE": "false", "SEED_DEMO": "true", "REQUIRE_2FA": "", "DATA_DIR": DATA,
       "SCHEDULER_DELAY": "3600", "API_RATE_PER_MIN": "100000", "API_RATE_ANON_PER_MIN": "100000",
       "MAIL_IMAP_HOST": "127.0.0.1", "MAIL_IMAP_PORT": str(IMAP_PORT), "MAIL_IMAP_SECURITY": "none", "MAIL_IMAP_USER": "receipts@infraflow.demo",
       "MAIL_IMAP_PASSWORD": "mail-pass (x)", "MAIL_AUTHSERV_ID": "mx.infraflow.demo"}
os.environ.update({k: ENV[k] for k in ("DATA_DIR", "SECRET_KEY", "AI_PROVIDER", "EMBED_PROVIDER", "GEMINI_API_KEY", "ANTHROPIC_API_KEY", "OPENAI_BASE_URL")})
failures = []
BOX = []            # [{"uid", "raw", "seen"}]
SEEN_CMDS = []


def check(ok, what):
    print(("  ok  " if ok else "  FAIL ") + what)
    if not ok:
        failures.append(what)


class Imap(socketserver.StreamRequestHandler):
    """Just enough IMAP4rev1 for imaplib: LOGIN, SELECT, UID SEARCH UNSEEN, UID FETCH (RFC822), UID STORE, LOGOUT."""
    def reply(self, line):
        self.wfile.write(line.encode() + b"\r\n")

    def handle(self):
        self.reply("* OK fake IMAP ready")
        while True:
            line = self.rfile.readline()
            if not line:
                return
            parts = line.decode().strip().split(" ")
            tag, cmd = parts[0], " ".join(parts[1:3]).upper()
            SEEN_CMDS.append(" ".join(parts[1:2]).upper())
            if parts[1].upper() == "CAPABILITY":
                self.reply("* CAPABILITY IMAP4rev1 AUTH=PLAIN")
                self.reply(f"{tag} OK done")
            elif parts[1].upper() == "LOGIN":
                ok = parts[2] == ENV["MAIL_IMAP_USER"] and " ".join(parts[3:]).strip('"') == ENV["MAIL_IMAP_PASSWORD"]
                self.reply(f"{tag} OK logged in" if ok else f"{tag} NO wrong password")
            elif parts[1].upper() == "SELECT":
                self.reply(f"* {len(BOX)} EXISTS")
                self.reply("* FLAGS (\\Seen)")
                self.reply(f"{tag} OK [READ-WRITE] selected")
            elif cmd == "UID SEARCH":
                self.reply("* SEARCH " + " ".join(str(m["uid"]) for m in BOX if not m["seen"]))
                self.reply(f"{tag} OK search done")
            elif cmd == "UID FETCH":
                m = next(x for x in BOX if x["uid"] == int(parts[3]))
                self.wfile.write(f"* {m['uid']} FETCH (UID {m['uid']} RFC822 {{{len(m['raw'])}}}\r\n".encode() + m["raw"] + b")\r\n")
                self.reply(f"{tag} OK fetch done")
            elif cmd == "UID STORE":
                m = next(x for x in BOX if x["uid"] == int(parts[3]))
                m["seen"] = True
                self.reply(f"* {m['uid']} FETCH (UID {m['uid']} FLAGS (\\Seen))")
                self.reply(f"{tag} OK store done")
            elif parts[1].upper() == "LOGOUT":
                self.reply("* BYE")
                self.reply(f"{tag} OK bye")
                return
            else:
                self.reply(f"{tag} BAD unknown")


def mail(sender, subject, auth="mx.infraflow.demo; dkim=pass header.d=infraflow.demo; spf=pass; dmarc=pass header.from=infraflow.demo",
         body="Please see attached.", html=None, attach=(), extra=(), mid=None):
    m = EmailMessage()
    m["From"], m["To"], m["Subject"] = sender, ENV["MAIL_IMAP_USER"], subject
    m["Message-ID"] = mid or f"<{time.time_ns()}@test>"
    m["Date"] = "Tue, 15 Dec 2026 09:00:00 +0900"
    for a in ([auth] if isinstance(auth, str) else auth):
        m["Authentication-Results"] = a
    for k, v in extra:
        m[k] = v
    m.set_content(body)
    if html:
        m.add_alternative(html, subtype="html")
    for name, data, maintype, subtype in attach:
        m.add_attachment(data, maintype=maintype, subtype=subtype, filename=name)
    BOX.append({"uid": len(BOX) + 1, "raw": bytes(m), "seen": False})
    return m["Message-ID"]


def call(method, path, token=None, data=None):
    req = urllib.request.Request(BASE + path, method=method, data=json.dumps(data if data is not None else {}).encode() if method != "GET" else None,
                                 headers={"Content-Type": "application/json", **({"Authorization": f"Bearer {token}"} if token else {})})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def login(email):
    code, r = call("POST", "/api/auth/login", data={"email": email, "password": "demo1234"})
    assert code == 200, (email, code, r)
    return r["token"]


def main():
    srv_imap = socketserver.ThreadingTCPServer(("127.0.0.1", IMAP_PORT), Imap)
    srv_imap.daemon_threads = True
    threading.Thread(target=srv_imap.serve_forever, daemon=True).start()
    srv = subprocess.Popen([sys.executable, "-m", "uvicorn", "infraflow.main:app", "--port", str(PORT), "--log-level", "warning"], cwd=APP, env=ENV)
    for _ in range(240):
        try:
            urllib.request.urlopen(BASE + "/api/health", timeout=1)
            break
        except OSError:
            time.sleep(0.25)
    try:
        from infraflow import db, textpdf
        from pypdf import PdfReader
        emp, it, admin = login("minji@infraflow.demo"), login("jaewon@infraflow.demo"), login("soyeon@infraflow.demo")
        before = db.val("SELECT COUNT(*) FROM expenses WHERE user_id=(SELECT id FROM users WHERE email='minji@infraflow.demo') AND report_id IS NULL")
        pdf_mid = mail("Kim Minji <Minji@infraflow.demo>", "Fwd: Hotel folio", attach=[("folio.pdf", (SAMPLES / "folio_tokyo.pdf").read_bytes(), "application", "pdf")])
        mail("minji@infraflow.demo", "taxi photo", attach=[("taxi.jpg", (SAMPLES / "taxi_seoul.jpg").read_bytes(), "image", "jpeg")])
        mail("minji@infraflow.demo", "[카카오 T] 택시 이용 영수증", body="", html="""<html><head><style>p{color:red}</style><script>alert(1)</script></head><body>
             <h1>카카오 T 택시 영수증</h1><table><tr><td>이용일시</td><td>2026-12-10 23:40</td></tr><tr><td>출발</td><td>서울 강남구</td></tr>
             <tr><td>결제금액</td><td>18,500원</td></tr><tr><td>결제수단</td><td>개인카드</td></tr></table><p>카카오모빌리티 · 서울</p></body></html>""")
        mail("stranger@example.com", "receipt", attach=[("a.pdf", (SAMPLES / "folio_tokyo.pdf").read_bytes(), "application", "pdf")],
             auth="mx.infraflow.demo; dmarc=pass header.from=example.com")
        mail("minji@infraflow.demo", "forged 1", auth="mx.infraflow.demo; dkim=fail; spf=fail; dmarc=fail header.from=infraflow.demo",
             attach=[("a.pdf", (SAMPLES / "eticket_icn_nrt.pdf").read_bytes(), "application", "pdf")])
        mail("minji@infraflow.demo", "forged 2", auth=["attacker.example; dmarc=pass header.from=infraflow.demo", "mx.infraflow.demo; dmarc=fail"],
             attach=[("a.pdf", (SAMPLES / "eticket_icn_nrt.pdf").read_bytes(), "application", "pdf")])
        mail("minji@infraflow.demo", "Out of office", extra=[("Auto-Submitted", "auto-replied")])
        mail("minji@infraflow.demo", "Fwd: Hotel folio", mid=pdf_mid, attach=[("folio.pdf", (SAMPLES / "folio_tokyo.pdf").read_bytes(), "application", "pdf")])

        print("the mailbox")
        check(call("GET", "/api/admin/mail-receipts", emp)[0] == 403, "employees do not see the mailbox")
        check(call("POST", "/api/admin/mail-receipts/poll", admin)[0] == 403, "only the IT administrator checks it")
        code, cfg = call("GET", "/api/config")
        check(cfg.get("mail_receipts") == "receipts@infraflow.demo", "employees are shown the address")
        code, r = call("POST", "/api/admin/mail-receipts/poll", it)
        check(code == 200 and r["ok"] and r["result"] == "8 message(s), 3 receipt(s) saved, 4 refused", f"one check: {r.get('result')}")
        check(all(m["seen"] for m in BOX), "every message is marked read")
        check("LOGIN" in SEEN_CMDS and "LOGOUT" in SEEN_CMDS, "signed in and out")

        print("what came of each")
        rows = {r["subject"]: r for r in db.q("SELECT * FROM mail_receipts")}
        check(rows["Fwd: Hotel folio"]["status"] == "saved", "the forwarded PDF folio: saved (sender address in any case)")
        check(rows["taxi photo"]["status"] == "saved", "the photo: saved (to type in, the AI is off)")
        check(rows["[카카오 T] 택시 이용 영수증"]["status"] == "saved", "the e-receipt in the body: saved")
        check(rows["receipt"]["status"] == "refused" and "not an employee" in rows["receipt"]["detail"], "a stranger: refused")
        check(rows["forged 1"]["status"] == "refused" and "verified" in rows["forged 1"]["detail"], "DMARC failed: refused")
        check(rows["forged 2"]["status"] == "refused", "a verdict the sender wrote himself does not count")
        check(rows["Out of office"]["status"] == "refused" and "automatic" in rows["Out of office"]["detail"], "an auto-reply: refused")
        check(db.val("SELECT COUNT(*) FROM mail_receipts WHERE subject='Fwd: Hotel folio'") == 1, "the same message twice: handled once")
        inbox = db.q("""SELECT * FROM expenses WHERE user_id=(SELECT id FROM users WHERE email='minji@infraflow.demo') AND report_id IS NULL
                        ORDER BY id DESC LIMIT 3""")
        check(len(inbox) == 3 and all(e["source"].endswith("· e-mail") for e in inbox), "three receipts in her inbox, marked as from e-mail")
        hotel = next(e for e in inbox if e["category"] == "Hotel")
        check(hotel["currency"] == "JPY" and hotel["amount"] == 51400, "the folio was read (51,400 JPY)")
        taxi = next(e for e in inbox if e["category"] == "Taxi")
        check(taxi["amount"] == 18500 and taxi["currency"] == "KRW" and taxi["receipt"].endswith(".pdf"), "the body e-receipt: 18,500 KRW taxi, kept as a PDF")
        from infraflow import storage, tenancy
        raw = storage.get(taxi["receipt"]) if storage.backend() != "local" else (tenancy.current().upload_dir / taxi["receipt"]).read_bytes()
        txt = PdfReader(io.BytesIO(raw)).pages[0].extract_text()
        check("18,500원" in txt and "카카오" in txt and "alert" not in txt and "color:red" not in txt, "the PDF holds the text, without scripts or styles")
        n = db.val("SELECT COUNT(*) FROM notifications WHERE kind='mail_receipt' AND user_id=(SELECT id FROM users WHERE email='minji@infraflow.demo')")
        check(n == 3, f"she was told each time ({n})")
        code, d = call("GET", "/api/admin/mail-receipts", it)
        check(code == 200 and d["configured"] and len(d["recent"]) == 7 and "password" not in json.dumps(d).lower().replace("mail_imap_password", ""),
              "the IT page lists the messages, never the password")
        code, r = call("POST", "/api/admin/mail-receipts/poll", it)
        check(r["result"] == "0 message(s), 0 receipt(s) saved, 0 refused", "nothing new next time")
        check(len(db.q("SELECT id FROM expenses WHERE user_id=(SELECT id FROM users WHERE email='minji@infraflow.demo') AND report_id IS NULL")) == before + 3,
              "no receipt twice")

        print("plain-text PDF")
        for text in ("Total 12,000 KRW\n" + "word " * 400, "결제 금액 12,000원\n" * 120, "金额 58.00 元\n" * 80, "€ 12,50 — café"):
            b = textpdf.make(text, "E-mail")
            r = PdfReader(io.BytesIO(b))
            first = text.split("\n")[0].strip()
            check(first[:6] in r.pages[0].extract_text(), f"{first[:12]!r}… readable on {len(r.pages)} page(s)")
    finally:
        srv.terminate()
        srv.wait(10)
        srv_imap.shutdown()


if __name__ == "__main__":
    main()
    if failures:
        print(f"✗ {len(failures)} failed")
        sys.exit(1)
    print("✓ receipts by e-mail: PDF, photo and body e-receipts saved; strangers, forged senders and auto-replies refused; each message once")
