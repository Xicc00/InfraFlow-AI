"""Policy limits as data: the amounts the rule engine checks, kept next to the policy text that states them.

The knowledge base is what the AI reads; these numbers are what the rules enforce. When a new policy version is uploaded
and §5 now says 200,000 KRW for Seoul while the rules still check 180,000, the AI's answer and the receipt check would
disagree. consistency() reads each number from the active policy section and shows every difference in Settings →
Policy limits, where the Admin applies the policy's value with one click (or keeps the rule on purpose).

Values live in settings["policy_limits"] (only the ones changed from the defaults); a demo reset restores the defaults.
"""
import re
import threading
import time

from . import db

# key, default, unit, policy section, label, pattern that finds the number in that section's text (one capture group)
PARAMS = [
    ("hotel_seoul", 180000, "KRW", "§5", "Hotel cap per night — Seoul", r"\|\s*Seoul\s*\|\s*([\d,]+)\s*KRW"),
    ("hotel_korea", 120000, "KRW", "§5", "Hotel cap per night — other cities in Korea", r"Other cities in Korea\s*\|\s*([\d,]+)\s*KRW"),
    ("hotel_tier_a", 250, "USD", "§5", "Hotel cap per night — overseas Tier A cities", r"Tier A cities[^|\n]*\|\s*([\d,]+)\s*USD"),
    ("hotel_overseas", 180, "USD", "§5", "Hotel cap per night — other overseas cities", r"other cities\s*\|\s*([\d,]+)\s*USD"),
    ("per_diem_domestic", 50000, "KRW", "§6", "Per diem — domestic, per day", r"Domestic:\s*\**\s*([\d,]+)\s*KRW per day"),
    ("per_diem_tier_a", 100, "USD", "§6", "Per diem — overseas Tier A cities, per day", r"([\d,]+)\s*USD per day in Tier A"),
    ("per_diem_overseas", 70, "USD", "§6", "Per diem — other overseas cities, per day", r"([\d,]+)\s*USD per day elsewhere"),
    ("meal_reduction", 30, "%", "§6", "Per diem cut on a day with a provided meal", r"reduced by\s*([\d]+)\s*%"),
    ("ent_per_person", 50000, "KRW", "§8", "Client entertainment — maximum per person", r"8\.2 Maximum\s*\**\s*([\d,]+)\s*KRW per person"),
    ("ent_card_min", 30000, "KRW", "§8", "Client entertainment on the corporate card — above", r"Client entertainment over\s*([\d,]+)\s*KRW must be paid with the corporate card"),
    ("receipt_min", 30000, "KRW", "§9", "Itemized receipt required — from", r"every expense line of\s*([\d,]+)\s*KRW or more"),
    ("simple_receipt_max", 30000, "KRW", "§9", "Simple receipt (간이영수증) accepted — up to", r"accepted only for amounts of\s*([\d,]+)\s*KRW or less"),
    ("car_km_rate", 185, "KRW", "§7", "Personal car — fuel per km (Finance updates it monthly)", r"about\s*([\d,]+)\s*KRW per km"),
    ("pa_domestic", 1000000, "KRW", "§2", "Domestic trip needs pre-approval — above", r"estimated total exceeds\s*\**\s*([\d,]+)\s*KRW"),
    ("chain_head", 1000000, "KRW", "§3", "Department Head approves claims — above", r"Up to\s*([\d,]+)\s*\|\s*Direct Manager"),
    ("chain_fd", 5000000, "KRW", "§3", "Finance Director approves claims — above", r"Over\s*([\d,]+)\s*\|\s*Direct Manager → Department Head → Finance Director"),
    ("advance_pct", 70, "%", "§14", "Travel advance — share of the estimated cost", r"advance of up to\s*([\d]+)\s*%"),
    ("advance_min_estimate", 2000000, "KRW", "§14", "Travel advance — estimated total above", r"estimated total over\s*([\d,]+)\s*KRW"),
]
DEFAULTS = {p[0]: p[1] for p in PARAMS}
BY_KEY = {p[0]: p for p in PARAMS}
_cache = {"v": None, "at": 0.0}
_lock = threading.Lock()
CACHE_SECONDS = 30


_caches: dict = {}


def _mine():
    from . import tenancy
    return _caches.setdefault(tenancy.key(), {"v": None, "at": 0.0})           # one cache per company


def _values():
    with _lock:
        c = _mine()
        if c["v"] is None or time.monotonic() - c["at"] > CACHE_SECONDS:
            try:
                stored = db.get_setting("policy_limits", {}) or {}
            except Exception:          # no database yet (unit tests of the pure rules)
                stored = {}
            c["v"] = {**DEFAULTS, **{k: v for k, v in stored.items() if k in DEFAULTS}}
            c["at"] = time.monotonic()
        return c["v"]


def get(key):
    return _values()[key]


def invalidate():
    _mine()["v"] = None


def set_values(changes, user_id=None):
    stored = db.get_setting("policy_limits", {}) or {}
    for k, v in changes.items():
        if k not in DEFAULTS:
            raise ValueError(f"Unknown limit: {k}")
        v = float(v)
        if v <= 0 or (BY_KEY[k][2] == "%" and v > 100):
            raise ValueError("Enter a positive amount (a share between 1 and 100 %).")
        v = int(v) if v == int(v) else v
        if v == DEFAULTS[k]:
            stored.pop(k, None)
        else:
            stored[k] = v
    db.set_setting("policy_limits", stored)
    invalidate()
    if user_id:
        db.audit(user_id, "policy_limits", "settings", None, ", ".join(f"{k}={v}" for k, v in changes.items()))


def _section_text(ref):
    """The text of a section in the newest active policy document that has it (an uploaded new version wins)."""
    r = db.q1("""SELECT c.text, d.title FROM chunks c JOIN documents d ON d.id=c.doc_id
                 WHERE c.ref=? AND d.status='active' AND d.kind IN ('policy','upload') ORDER BY d.updated_at DESC, d.id DESC LIMIT 1""", ref)
    return (r["text"], r["title"]) if r else (None, None)


def consistency():
    """Each limit next to the number the policy text states for it."""
    vals, out, texts = _values(), [], {}
    for key, default, unit, ref, label, pat in PARAMS:
        if ref not in texts:
            texts[ref] = _section_text(ref)
        text, doc = texts[ref]
        found = None
        if text:
            m = re.search(pat, re.sub(r"\*\*", "", text))
            if m:
                n = float(m.group(1).replace(",", ""))
                found = int(n) if n == int(n) else n
        status = "not_found" if found is None else ("ok" if found == vals[key] else "mismatch")
        out.append({"key": key, "label": label, "unit": unit, "ref": ref, "value": vals[key], "default": default,
                    "policy_value": found, "document": doc, "status": status, "changed": vals[key] != default})
    return out


def sync_from_policy(keys, user_id=None):
    """Use the policy text's number for the given limits."""
    rows = {r["key"]: r for r in consistency()}
    changes = {k: rows[k]["policy_value"] for k in keys if k in rows and rows[k]["policy_value"] is not None}
    if changes:
        set_values(changes, user_id)
    return changes


def reset():
    db.ex('DELETE FROM settings WHERE "key"=\'policy_limits\'')
    invalidate()
