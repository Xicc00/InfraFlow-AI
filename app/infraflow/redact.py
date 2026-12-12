"""Mask personal numbers in what people type or upload before it goes to a cloud AI model (PIPA: send no more than the
answer needs). The company's own records keep the original; only the copy sent to the model is masked.

AI_REDACT lists what is masked (default rrn,card,phone,passport,account; add email; "off" turns it off). It applies to
cloud models; AI_REDACT_LOCAL=true masks for an on-premise model too.

| kind     | example                          | sent as                 |
| rrn      | 900101-1234567 (주민등록번호)     | 90****-*******          |
| card     | 4111 1111 1111 1111 (Luhn-valid) | ****-****-****-1111     |
| phone    | 010-1234-5678, +82 10 1234 5678  | 010-****-5678           |
| passport | M12345678                        | M********               |
| account  | 110-234-567890 (bank account)    | ***-***-**7890          |
| email    | kim@acme.example                 | k***@acme.example       |
"""
import re

from . import config

RRN = re.compile(r"(?<![\d-])(\d{2})(\d{4})[- ]?[1-8]\d{6}(?![\d-])")
CARD = re.compile(r"(?<![\d-])(?:\d[ -]?){12,18}\d(?![\d-])")
PHONE = re.compile(r"(?<![\d-])(?:\+82[ -]?|0)(1[016789]|2|[3-6][1-5])[ -.]?(\d{3,4})[ -.]?(\d{4})(?![\d-])")
PASSPORT = re.compile(r"(?<![A-Za-z0-9])([MSRODG])\d{8}(?![A-Za-z0-9])")
ACCOUNT = re.compile(r"(?<![\d-])\d{3,6}-\d{2,6}-\d{2,8}(?:-\d{1,3})?(?![\d-])")
EMAIL = re.compile(r"\b([A-Za-z0-9._%+-])[A-Za-z0-9._%+-]*@([A-Za-z0-9.-]+\.[A-Za-z]{2,})\b")
DATE_LIKE = re.compile(r"^(19|20)\d{2}-\d{1,2}-\d{1,2}$")


def _luhn(digits: str) -> bool:
    total, alt = 0, False
    for ch in reversed(digits):
        n = int(ch)
        if alt:
            n = n * 2 - 9 if n > 4 else n * 2
        total += n
        alt = not alt
    return total % 10 == 0


def _card(m):
    d = re.sub(r"\D", "", m.group(0))
    if not (13 <= len(d) <= 19 and _luhn(d)):
        return m.group(0)
    return "****-****-****-" + d[-4:]


def _phone(m):
    """Keep the area code and the last four digits: 010-1234-5678 → 010-****-5678."""
    s, a, b = m.group(0), m.start(2) - m.start(0), m.end(2) - m.start(0)
    return s[:a] + "*" * (b - a) + s[b:]


def _account(m):
    s = m.group(0)
    if DATE_LIKE.match(s):
        return s
    d = re.sub(r"\D", "", s)
    return re.sub(r"\d", "*", s[:-4]) + s[-4:] if len(d) >= 10 else s


def kinds() -> list:
    v = (config.AI_REDACT or "").lower().replace(" ", "")
    return [] if v in ("off", "none", "false", "0") else [k for k in v.split(",") if k]


def text(s, provider_kind="cloud") -> str:
    """The text with the configured kinds masked (nothing changes for an on-premise model unless AI_REDACT_LOCAL)."""
    if not s or (provider_kind != "cloud" and not config.AI_REDACT_LOCAL):
        return s
    k = kinds()
    s = str(s)
    if "rrn" in k:
        s = RRN.sub(lambda m: m.group(1) + "****-*******", s)
    if "phone" in k:
        s = PHONE.sub(_phone, s)
    if "card" in k:
        s = CARD.sub(_card, s)
    if "account" in k:
        s = ACCOUNT.sub(_account, s)
    if "passport" in k:
        s = PASSPORT.sub(lambda m: m.group(1) + "********", s)
    if "email" in k:
        s = EMAIL.sub(lambda m: f"{m.group(1)}***@{m.group(2)}", s)
    return s
