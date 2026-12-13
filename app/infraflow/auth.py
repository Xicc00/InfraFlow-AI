"""Accounts and sessions.

- Passwords: PBKDF2-HMAC-SHA256, 600,000 iterations (OWASP Password Storage Cheat Sheet); older hashes are upgraded
  the next time the person signs in.
- Sessions: signed tokens (JWT, HS256) that expire after TOKEN_HOURS. Each token carries an id (jti) and the user's
  token version (tv). Signing out revokes the jti on the server; "sign out everywhere", a password change, a password
  reset or deactivating the account bumps tv, which ends every older token at once.
- Permissions are read from the database on every request (role, department, active), never trusted from the token,
  so a role change or a deactivation takes effect immediately.
- Sign-in throttling: failed attempts are counted per account and per client address in a sliding window.
- Receipt images: links carry an expiry time and an HMAC signature (like a pre-signed S3 URL).
"""
import re
import datetime as dt
import hashlib
import hmac
import ipaddress
import math
import secrets
import time

import jwt

from . import config, db
from .config import SECRET_KEY, TOKEN_HOURS

ROLES = ("employee", "manager", "admin", "executive", "finance", "auditor", "it")
# Who may do what with money (config.SEPARATE_DUTIES): pay = mark paid, return to the employee, pay advances, enter
# exchange rates; finance_view = see the payment queue and export payroll/accounting files; read_all = look at settings,
# the audit trail and every report without changing anything.
PAY = ("finance",) if config.SEPARATE_DUTIES else ("admin", "executive", "finance")
FINANCE_VIEW = ("finance", "executive", "auditor") + (() if config.SEPARATE_DUTIES else ("admin",))
READ_ALL = ("admin", "executive", "auditor", "it")
SETTINGS = READ_ALL + ("finance",)          # who opens Settings (each sees the tabs of their own work)
BILLING = ("admin", "finance", "executive")  # who pays the subscription (several companies on one server)
IT = "@it"                                   # in @api(...): the IT administrator — see it_roles()


def it_roles() -> tuple:
    """Who runs the technical settings (AI engine, single sign-on, chat apps, backups, scheduled jobs, e-mail test):
    the IT administrator. Until one is appointed — and in a small company without separated duties — the Admin desk
    keeps them as well, so nobody is locked out when the role first appears."""
    if not config.SEPARATE_DUTIES:
        return ("it", "admin")
    try:
        has_it = db.val("SELECT COUNT(*) FROM users WHERE role='it' AND active=1")
    except Exception:  # noqa: BLE001
        has_it = 0
    return ("it",) if has_it else ("it", "admin")


def allowed(roles) -> tuple:
    return tuple(r for x in roles for r in (it_roles() if x == IT else (x,)))
ITER = 600_000
_DUMMY = None


# ---------------- passwords ----------------
def hash_pw(pw: str, iterations: int = ITER) -> str:
    salt = secrets.token_hex(16)
    h = hashlib.pbkdf2_hmac("sha256", pw.encode(), bytes.fromhex(salt), iterations).hex()
    return f"pbkdf2${iterations}${salt}${h}"


def check_pw(pw: str, stored: str) -> bool:
    try:
        _, it, salt, h = stored.split("$")
        got = hashlib.pbkdf2_hmac("sha256", pw.encode(), bytes.fromhex(salt), int(it)).hex()
        return hmac.compare_digest(got, h)
    except (ValueError, TypeError, AttributeError):
        return False


def needs_rehash(stored: str) -> bool:
    try:
        return int(stored.split("$")[1]) < ITER
    except (IndexError, ValueError, AttributeError):
        return True


def burn_time(pw: str):
    """Spend the same time as a real check when the email is unknown (no account enumeration by timing)."""
    global _DUMMY
    _DUMMY = _DUMMY or hash_pw("x")
    check_pw(pw, _DUMMY)


def password_problem(pw: str):
    """None if acceptable, else a short reason (shown to the user)."""
    if len(pw or "") < 10:
        return "Use at least 10 characters."
    if (pw or "").lower() in {"password123", "1234567890", "qwerty1234", "infraflow1", "demo123456"} or len(set(pw)) < 4:
        return "This password is too easy to guess."
    return None


# ---------------- sessions ----------------
def make_token(user_id: int, tv: int = 0, amr: str = "") -> str:
    """amr: how the person proved who they are — "sso" for a sign-in through the company's identity provider."""
    from . import tenancy
    exp = dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=TOKEN_HOURS)
    t = tenancy.key()                                  # several companies: a token works only for the company that issued it
    return jwt.encode({"sub": str(user_id), "exp": exp, "jti": secrets.token_hex(12), "tv": tv, **({"amr": amr} if amr else {}),
                       **({"tid": t} if t else {})}, SECRET_KEY, algorithm="HS256")


def decode(token: str):
    try:
        return jwt.decode(token, SECRET_KEY, algorithms=["HS256"], options={"require": ["exp", "sub"]})
    except jwt.PyJWTError:
        return None


def same_tenant(data) -> bool:
    from . import tenancy
    return (data or {}).get("tid", "") == tenancy.key()


def user_from_token(token: str):
    data = decode(token)
    if not data or data.get("purpose") or not same_tenant(data):   # an unfinished two-step sign-in is not a session
        return None
    if data.get("jti") and db.q1("SELECT 1 AS x FROM revoked_tokens WHERE jti=?", data["jti"]):
        return None
    u = load_user(int(data["sub"]))
    if not u or not u.get("active", 1) or int(data.get("tv", 0)) != int(u.get("tv") or 0):
        return None
    u["amr"] = data.get("amr") or ""
    return u


def revoke(token: str):
    """Server-side sign-out: this token stops working now, not when it expires."""
    data = decode(token)
    if data and data.get("jti"):
        db.ex("INSERT OR IGNORE INTO revoked_tokens(jti, exp) VALUES(?,?)", data["jti"], int(data["exp"]))
    db.ex("DELETE FROM revoked_tokens WHERE exp < ?", int(time.time()))


def end_all_sessions(user_id: int):
    db.ex("UPDATE users SET tv=COALESCE(tv,0)+1 WHERE id=?", user_id)


def load_user(user_id: int):
    return db.q1("""SELECT u.id,u.email,u.name,u.role,u.title,u.department_id,u.pilot,u.active,u.tv,u.pw_changed_at,
                           u.corporate_card,u.delegate_id,u.away_until,u.lang,u.privacy_ack,u.totp_enabled,
                           d.name AS department, d.cost_center
                    FROM users u LEFT JOIN departments d ON d.id=u.department_id WHERE u.id=?""", user_id)


def public_user(u):
    return {k: v for k, v in (u or {}).items() if k not in ("tv", "amr")}


def is_demo_account(u) -> bool:
    return config.DEMO_MODE and (u.get("email") or "").endswith("@infraflow.demo")


def must_set_up_2fa(u) -> bool:
    """This role must use two-step sign-in (REQUIRE_2FA) and the person has not set it up yet."""
    return bool(u) and u.get("role") in config.REQUIRE_2FA and not u.get("totp_enabled") and not is_demo_account(u) \
        and not (u.get("amr") == "sso" and config.SSO_SATISFIES_2FA)


# ---------------- two-step sign-in ----------------
MFA_MINUTES = 5


def mfa_ticket(user_id: int, tv: int = 0) -> str:
    """Proof that the password was right, valid for a few minutes, exchanged for a session with the authenticator code."""
    from . import tenancy
    exp = dt.datetime.now(dt.timezone.utc) + dt.timedelta(minutes=MFA_MINUTES)
    t = tenancy.key()
    return jwt.encode({"sub": str(user_id), "exp": exp, "tv": tv, "purpose": "mfa", **({"tid": t} if t else {})}, SECRET_KEY, algorithm="HS256")


def user_from_mfa_ticket(ticket: str):
    try:
        data = jwt.decode(ticket or "", SECRET_KEY, algorithms=["HS256"], options={"require": ["exp", "sub"]})
    except jwt.PyJWTError:
        return None
    if data.get("purpose") != "mfa" or not same_tenant(data):
        return None
    u = db.q1("SELECT * FROM users WHERE id=?", int(data["sub"]))
    if not u or not u["active"] or int(data.get("tv", 0)) != int(u.get("tv") or 0) or not u.get("totp_enabled"):
        return None
    return u


# ---------------- sign-in throttling ----------------
def _keys(email: str, ip: str):
    """(key, limit) pairs. One guesser from one address is stopped quickly (account + address); the account as a whole
    only locks after many failures from many places, so nobody can lock a colleague out from a single machine.
    The per-address key is used for public addresses only: inside a company network many people may share one."""
    e = (email or "").strip().lower()[:200]
    keys = [(f"pair:{e}|{ip}", config.LOGIN_MAX_FAILS_ACCOUNT), (f"acct:{e}", config.LOGIN_MAX_FAILS_ACCOUNT_TOTAL)]
    try:
        if ipaddress.ip_address(ip).is_global:
            keys.append((f"ip:{ip}", config.LOGIN_MAX_FAILS_IP))
    except ValueError:
        pass
    return keys


def throttled(email: str, ip: str):
    """Seconds to wait before another attempt is allowed (0 = go ahead)."""
    now = int(time.time())
    window = config.LOGIN_WINDOW_MIN * 60
    wait = 0
    for key, limit in _keys(email, ip):
        rows = db.q('SELECT at FROM login_failures WHERE "key"=? AND at>? ORDER BY at', key, now - window)
        if len(rows) >= limit:
            wait = max(wait, rows[len(rows) - limit]["at"] + window - now)
    return max(wait, 0)


def record_failure(email: str, ip: str):
    now = int(time.time())
    for key, _ in _keys(email, ip):
        db.ex('INSERT INTO login_failures("key", at) VALUES(?,?)', key, now)
    db.ex("DELETE FROM login_failures WHERE at < ?", now - 24 * 3600)


def clear_failures(email: str, ip: str = ""):
    """After a successful sign-in (or a password reset by the Admin desk)."""
    e = (email or "").strip().lower()[:200]
    db.ex('DELETE FROM login_failures WHERE "key"=? OR "key" LIKE ?', f"acct:{e}", f"pair:{e}|%")


def minutes(seconds: int) -> int:
    return max(1, math.ceil(seconds / 60))


# ---------------- signed file links ----------------
def sign(name: str, exp: int) -> str:
    return hmac.new(SECRET_KEY.encode(), f"{name}:{exp}".encode(), hashlib.sha256).hexdigest()[:32]


def file_url(name: str) -> str:
    """Receipt image link valid for FILE_URL_HOURS (rounded to the hour, so the browser can cache it meanwhile)."""
    exp = (int(time.time()) // 3600 + 1) * 3600 + config.FILE_URL_HOURS * 3600
    return f"/api/files/{name}?e={exp}&s={sign(name, exp)}"


def file_link_ok(name: str, e: str, s: str) -> bool:
    try:
        exp = int(e)
    except (TypeError, ValueError):
        return False
    return exp > time.time() and hmac.compare_digest(sign(name, exp), s or "")


# ---- addresses in the public demo -------------------------------------------------------------------------------------
_IPV4 = re.compile(r"\b(\d{1,3})\.(\d{1,3})\.\d{1,3}\.\d{1,3}\b")
_IPV6 = re.compile(r"\b([0-9a-f]{1,4}):([0-9a-f]{1,4}):[0-9a-f:]*[0-9a-f]{1,4}\b", re.I)


def mask_ips(text):
    """In the public demo every visitor shares the same accounts, so addresses are shown as 180.71.*.* — enough to
    recognise a pattern, not enough to identify a person (PIPA data minimisation). A real installation keeps them whole."""
    if not config.DEMO_MODE or not isinstance(text, str):
        return text
    return _IPV6.sub(lambda m: f"{m.group(1)}:{m.group(2)}:*", _IPV4.sub(lambda m: f"{m.group(1)}.{m.group(2)}.*.*", text))
