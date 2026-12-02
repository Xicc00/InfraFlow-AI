"""Password hashing (PBKDF2) and signed session tokens (JWT, HS256)."""
import datetime as dt
import hashlib
import hmac
import secrets

import jwt

from . import db
from .config import SECRET_KEY, TOKEN_HOURS

ROLES = ("employee", "manager", "admin", "executive")
ITER = 120_000


def hash_pw(pw: str) -> str:
    salt = secrets.token_hex(16)
    h = hashlib.pbkdf2_hmac("sha256", pw.encode(), bytes.fromhex(salt), ITER).hex()
    return f"pbkdf2${ITER}${salt}${h}"


def check_pw(pw: str, stored: str) -> bool:
    try:
        _, it, salt, h = stored.split("$")
        got = hashlib.pbkdf2_hmac("sha256", pw.encode(), bytes.fromhex(salt), int(it)).hex()
        return hmac.compare_digest(got, h)
    except (ValueError, TypeError):
        return False


def make_token(user_id: int) -> str:
    exp = dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=TOKEN_HOURS)
    return jwt.encode({"sub": str(user_id), "exp": exp}, SECRET_KEY, algorithm="HS256")


def user_from_token(token: str):
    try:
        data = jwt.decode(token, SECRET_KEY, algorithms=["HS256"])
    except jwt.PyJWTError:
        return None
    return load_user(int(data["sub"]))


def load_user(user_id: int):
    return db.q1("""SELECT u.id,u.email,u.name,u.role,u.title,u.department_id,u.pilot,
                           d.name AS department, d.cost_center
                    FROM users u LEFT JOIN departments d ON d.id=u.department_id WHERE u.id=?""", user_id)


def sign(name: str) -> str:
    """Signature for receipt image URLs (so <img src> works without an auth header)."""
    return hmac.new(SECRET_KEY.encode(), name.encode(), hashlib.sha256).hexdigest()[:20]
