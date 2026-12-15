"""Receipts forwarded by e-mail. Employees forward an e-receipt (or send a photo) to the receipts mailbox; every few
minutes the app reads the unread messages over IMAP and puts each receipt in the sender's receipt inbox, checked.

- the sender must be an active employee (From address = their sign-in e-mail);
- the receiving mail server's verdict must pass (MAIL_REQUIRE_AUTH): DMARC pass, or DKIM pass for the From domain, in
  the top Authentication-Results header (only MAIL_AUTHSERV_ID's, when set) — a forged From address is refused;
- photos and PDFs attached are read like uploads; a message with no attachment is read from its text (an e-receipt in
  the body), kept as a PDF so it opens like every other receipt;
- each message is handled once (its Message-ID is kept) and marked read; the result is listed for the IT administrator
  and the employee gets a notification."""
import base64
import email
import email.policy
import html.parser
import imaplib
import logging
import re
import socket
import ssl
from email.utils import getaddresses, parseaddr

from . import ai, config, db, notify, textpdf

log = logging.getLogger("infraflow.mailin")
MAX_MESSAGE = 25 * 1024 * 1024
MAX_PER_POLL = 50
IMAGE_TYPES = ("image/jpeg", "image/png", "image/webp")
LOOPBACK = ("127.0.0.1", "localhost", "::1")


def configured() -> bool:
    return bool(config.MAIL_IMAP_HOST and config.MAIL_IMAP_USER and config.MAIL_IMAP_PASSWORD)


def connect():
    host, port, sec = config.MAIL_IMAP_HOST, config.MAIL_IMAP_PORT, config.MAIL_IMAP_SECURITY
    if sec == "ssl":
        return imaplib.IMAP4_SSL(host, port, ssl_context=ssl.create_default_context(), timeout=30)
    m = imaplib.IMAP4(host, port, timeout=30)
    if sec == "starttls":
        m.starttls(ssl_context=ssl.create_default_context())
    elif host not in LOOPBACK:
        m.logout()
        raise RuntimeError("MAIL_IMAP_SECURITY=none is allowed only for a mailbox on this machine")
    return m


def poll(limit=MAX_PER_POLL) -> str:
    """Read the unread messages once. Returns a one-line result for Settings → Scheduled jobs."""
    if not configured():
        return "not configured"
    m = connect()
    counts = {"saved": 0, "messages": 0, "refused": 0}
    try:
        m.login(config.MAIL_IMAP_USER, config.MAIL_IMAP_PASSWORD)
        typ, _ = m.select(config.MAIL_IMAP_FOLDER)
        if typ != "OK":
            raise RuntimeError(f"folder {config.MAIL_IMAP_FOLDER} not found")
        typ, data = m.uid("search", None, "UNSEEN")
        uids = (data[0] or b"").split()[:limit] if typ == "OK" else []
        for uid in uids:
            typ, parts = m.uid("fetch", uid, "(RFC822)")
            raw = next((p[1] for p in parts or [] if isinstance(p, tuple) and len(p) > 1), None)
            if raw:
                r = handle(raw)
                counts["messages"] += 1
                counts["saved"] += r["saved"]
                counts["refused"] += 0 if r["ok"] else 1
            m.uid("store", uid, "+FLAGS", "(\\Seen)")
    finally:
        try:
            m.logout()
        except (imaplib.IMAP4.error, OSError, socket.timeout):
            pass
    return f"{counts['messages']} message(s), {counts['saved']} receipt(s) saved, {counts['refused']} refused"


# ---------------------------------------------------------------- one message
def authenticated(msg, from_domain) -> bool:
    """The receiving server's verdict: DMARC pass, or a DKIM signature that passed for the From domain."""
    results = msg.get_all("Authentication-Results") or []
    if config.MAIL_AUTHSERV_ID:
        results = [r for r in results if str(r).split(";", 1)[0].strip().lower() == config.MAIL_AUTHSERV_ID.lower()]
    if not results:
        return False
    top = str(results[0]).lower()                      # the receiving server adds its header on top; lower ones may be the sender's
    if re.search(r"\bdmarc=pass\b", top):
        return True
    for d in re.findall(r"\bdkim=pass\b[^;]*?header\.[di]=@?([a-z0-9.-]+)", top):
        if from_domain == d or from_domain.endswith("." + d):
            return True
    return False


class _Text(html.parser.HTMLParser):
    """The visible text of an HTML e-mail (scripts and styles left out, blocks on their own lines)."""
    BLOCK = {"p", "div", "br", "tr", "li", "h1", "h2", "h3", "h4", "table", "section"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out, self.skip = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "head"):
            self.skip += 1
        elif tag in self.BLOCK:
            self.out.append("\n")
        elif tag == "td":
            self.out.append("  ")

    def handle_endtag(self, tag):
        if tag in ("script", "style", "head") and self.skip:
            self.skip -= 1
        elif tag in self.BLOCK:
            self.out.append("\n")

    def handle_data(self, data):
        if not self.skip:
            self.out.append(data)


def body_text(msg) -> str:
    """The plain-text part, or the HTML part's text when the plain one is empty or too short to be a receipt."""
    plain = _part_text(msg.get_body(preferencelist=("plain",)))
    return plain if len(plain) >= 40 else (_part_text(msg.get_body(preferencelist=("html",))) or plain)


def _part_text(part) -> str:
    if part is None:
        return ""
    try:
        content = part.get_content()
    except (LookupError, ValueError):
        content = (part.get_payload(decode=True) or b"").decode("utf-8", "replace")
    if part.get_content_type() == "text/html":
        p = _Text()
        p.feed(content)
        content = "".join(p.out)
    lines = [re.sub(r"[ \t ]+", " ", ln).strip() for ln in content.splitlines()]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()[:20000]


def attachments(msg):
    for part in msg.iter_attachments():
        ctype = part.get_content_type()
        name = (part.get_filename() or "").lower()
        if ctype in IMAGE_TYPES or ctype == "application/pdf" or name.endswith(".pdf"):
            data = part.get_payload(decode=True) or b""
            if data:
                kind = "application/pdf" if ctype == "application/pdf" or name.endswith(".pdf") else ctype
                yield part.get_filename() or kind, f"data:{kind};base64," + base64.b64encode(data).decode()


def handle(raw: bytes) -> dict:
    """One message: {ok, saved, detail}. Recorded in mail_receipts either way."""
    msg = email.message_from_bytes(raw, policy=email.policy.default)
    mid = str(msg.get("Message-ID") or "").strip()[:250] or None
    sender = parseaddr(str(msg.get("From") or ""))[1].strip().lower()
    subject = str(msg.get("Subject") or "")[:200]
    if mid and db.q1("SELECT id FROM mail_receipts WHERE message_id=?", mid):
        return {"ok": True, "saved": 0, "detail": "already handled"}

    def done(ok, detail, user=None, saved=0, ids=()):
        db.insert("mail_receipts", message_id=mid, sender=sender[:200], subject=subject, user_id=user["id"] if user else None,
                  status="saved" if ok else "refused", detail=detail[:300], expense_ids=",".join(str(i) for i in ids), created_at=db.now_s())
        return {"ok": ok, "saved": saved, "detail": detail}

    if len(raw) > MAX_MESSAGE:
        return done(False, "message too large")
    if (msg.get("Auto-Submitted") or "no").lower() != "no":
        return done(False, "automatic message (auto-reply or bounce)")
    if len(getaddresses([str(msg.get("From") or "")])) != 1 or "@" not in sender:
        return done(False, "no single sender address")
    u = db.q1("SELECT * FROM users WHERE LOWER(email)=? AND active=1", sender)
    if not u:
        return done(False, "the sender is not an employee")
    if config.MAIL_REQUIRE_AUTH and not authenticated(msg, sender.rsplit("@", 1)[1]):
        return done(False, "the sender's address was not verified (SPF/DKIM/DMARC)", u)
    from . import auth
    user = auth.load_user(u["id"])
    ids, problems, errors = [], 0, []
    for name, data_url in list(attachments(msg))[:10]:
        try:
            eid, n = _save(user, data_url, f"{name}"[:60])
            ids.append(eid)
            problems += n
        except Exception as e:  # noqa: BLE001 — one bad file does not stop the others; the reason is listed
            errors.append(f"{name}: {getattr(e, 'msg', None) or e}")
    if not ids and not errors:
        text = body_text(msg)
        if len(text) < 40:
            return done(False, "no receipt found (no photo, PDF or receipt text)", user)
        eid, problems = _save_text(user, text, subject, sender, str(msg.get("Date") or ""))
        ids.append(eid)
    if not ids:
        return done(False, "; ".join(errors)[:300], user)
    notify.send(user["id"], "mail_receipt", link="/receipts", n=len(ids), subject=subject or "-", problems=problems)
    return done(True, f"{len(ids)} receipt(s)" + (f"; {'; '.join(errors)}" if errors else ""), user, len(ids), ids)


def _save(user, data_url, name):
    from . import services
    from .api.receipts import read_file
    fields, extra, source, rname, h = read_file(data_url, user)
    eid = services.save_expense(user, fields, extra, receipt=rname, receipt_hash=h, source=f"{source} · e-mail"[:80])
    return eid, _problems(eid)


def _save_text(user, text, subject, sender, date):
    """An e-receipt in the body of the message: read from the text, kept as a PDF of the text."""
    from . import pdfreceipt, services
    from .api.receipts import _read, ai_read_text, save_pdf
    head = f"{subject}\nFrom: {sender}\nDate: {date}"
    pdf = textpdf.make(text, head)
    rname, h, _ = save_pdf("data:application/pdf;base64," + base64.b64encode(pdf).decode())
    fields = None
    if ai.active() != "offline":
        try:
            fields, extra, source, _ = ai_read_text(text, user["id"])
            source = source.replace("PDF text", "e-mail text")
        except ai.AIError:
            fields = None
    if not fields:
        fields, extra = _read(pdfreceipt.parse(text))
        source = "E-mail text read by the rules"
    eid = services.save_expense(user, fields, extra, receipt=rname, receipt_hash=h, source=f"{source} · e-mail"[:80])
    return eid, _problems(eid)


def _problems(eid):
    e = db.q1("SELECT checks FROM expenses WHERE id=?", eid)
    return sum(1 for c in db.jload(e["checks"] if e else None, []) if c.get("sev") in ("error", "warn"))


def recent(n=20):
    return db.q("""SELECT m.created_at, m.sender, m.subject, m.status, m.detail, u.name FROM mail_receipts m LEFT JOIN users u ON u.id=m.user_id
                   ORDER BY m.id DESC LIMIT ?""", n)
