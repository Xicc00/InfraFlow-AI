"""Exchange rates (§9.2: Finance converts foreign-currency expenses at the rate on the transaction date).

- fx_rates holds KRW per 1 unit of a currency, valid from a date; the rate for an expense is the latest one on or before
  its date (the earliest one if the expense is older than every stored rate).
- On first start the table gets DEMO reference rates (USD 1,400 and JPY 9.5 as in the demo data; the others are
  derived from typical cross rates). They are placeholders, not market data: Finance replaces them in Settings →
  Exchange rates, or switches on the daily ECB reference rates (FX_AUTO=true, via the free Frankfurter API).
- A currency with no rate at all is an error on the expense line, never silently counted as 0 KRW.
"""
import json
import logging
import threading
import time
import urllib.request

from . import config, db

log = logging.getLogger("infraflow.fx")

DEMO_SOURCE = "Demo reference rate (not market data)"
DEMO = {  # KRW per 1 unit
    "USD": 1400, "JPY": 9.5, "EUR": 1610, "GBP": 1860, "CHF": 1750, "CNY": 197, "HKD": 180, "SGD": 1080, "TWD": 45, "AUD": 910,
    "CAD": 1010, "THB": 42, "VND": 0.055, "PHP": 24.5, "INR": 16.3, "MYR": 326, "IDR": 0.086,
}
NAMES = {"KRW": "Korean won", "USD": "US dollar", "JPY": "Japanese yen", "EUR": "Euro", "GBP": "British pound", "CHF": "Swiss franc",
         "CNY": "Chinese yuan", "HKD": "Hong Kong dollar", "SGD": "Singapore dollar", "TWD": "New Taiwan dollar", "AUD": "Australian dollar",
         "CAD": "Canadian dollar", "THB": "Thai baht", "VND": "Vietnamese dong", "PHP": "Philippine peso", "INR": "Indian rupee",
         "MYR": "Malaysian ringgit", "IDR": "Indonesian rupiah"}
_lock = threading.Lock()
_cache = {"rows": None, "at": 0.0}
CACHE_SECONDS = 30            # another process (or a scheduled job) may have stored a rate: re-read at most this late


def ensure_defaults():
    """A demo reference rate for every built-in currency that has no rate at all."""
    have = {r["currency"] for r in db.q("SELECT DISTINCT currency FROM fx_rates")}
    for cur, rate in DEMO.items():
        if cur not in have:
            db.ex("INSERT OR IGNORE INTO fx_rates(currency, valid_from, krw_per_unit, source, created_at) VALUES(?,?,?,?,?)",
                  cur, "2000-01-01", rate, DEMO_SOURCE, db.now_s())
    invalidate()


def _mine():
    from . import tenancy
    return _caches.setdefault(tenancy.key(), {"rows": None, "at": 0.0})       # one cache per company


_caches: dict = {}


def invalidate():
    _mine()["rows"] = None


def _rows():
    with _lock:
        c = _mine()
        if c["rows"] is None or time.monotonic() - c["at"] > CACHE_SECONDS:
            c["at"] = time.monotonic()
            rows = {}
            for r in db.q("SELECT currency, valid_from, krw_per_unit, source FROM fx_rates ORDER BY currency, valid_from"):
                rows.setdefault(r["currency"], []).append(r)
            c["rows"] = rows
        return c["rows"]


def rate_info(currency, on=None):
    """{'rate', 'valid_from', 'source'} for KRW per unit on the given date, or None if the currency has no rate."""
    cur = (currency or "KRW").upper()
    if cur == "KRW":
        return {"rate": 1, "valid_from": None, "source": ""}
    rows = _rows().get(cur)
    if not rows:
        return None
    day = str(on or db.today())[:10]
    best = None
    for r in rows:
        if r["valid_from"] <= day:
            best = r
    best = best or rows[0]
    return {"rate": best["krw_per_unit"], "valid_from": best["valid_from"], "source": best["source"]}


def rate(currency, on=None):
    i = rate_info(currency, on)
    return None if i is None else i["rate"]


def to_krw(amount, currency, on=None):
    r = rate(currency, on)
    return None if r is None else round((amount or 0) * r)


def currencies():
    """Currencies with a rate, for the expense form (KRW first)."""
    return ["KRW"] + sorted(_rows())


def table():
    out = []
    for cur, rows in sorted(_rows().items()):
        last = rows[-1]
        out.append({"currency": cur, "name": NAMES.get(cur, cur), "rate": last["krw_per_unit"], "valid_from": last["valid_from"],
                    "source": last["source"], "demo": last["source"] == DEMO_SOURCE, "history": len(rows)})
    return out


def set_rate(currency, valid_from, krw_per_unit, source, user_id=None):
    cur = (currency or "").upper()
    db.ex("""INSERT INTO fx_rates(currency, valid_from, krw_per_unit, source, created_by, created_at) VALUES(?,?,?,?,?,?)
             ON CONFLICT(currency, valid_from) DO UPDATE SET krw_per_unit=excluded.krw_per_unit, source=excluded.source,
             created_by=excluded.created_by, created_at=excluded.created_at""", cur, valid_from, krw_per_unit, source, user_id, db.now_s())
    invalidate()


def update_from_ecb(day=None):
    """Daily ECB reference rates via Frankfurter (base KRW → KRW per unit). Returns the number of currencies stored."""
    path = "latest" if not day else str(day)
    url = f"{config.FX_URL.rstrip('/')}/{path}?from=KRW"
    with urllib.request.urlopen(url, timeout=10) as r:
        data = json.loads(r.read())
    rates, when = {}, data.get("date") or str(db.today())
    if isinstance(data.get("rates"), dict):                      # v1: {"base":"KRW","date":"…","rates":{"USD":0.00068,…}}
        rates = data["rates"]
    elif isinstance(data, list):                                 # v2: [{"date","base","quote","rate"}, …]
        rates = {x["quote"]: x["rate"] for x in data if x.get("base", "").upper() == "KRW"}
        when = data[0].get("date", when) if data else when
    n = 0
    for cur, per_krw in rates.items():
        if per_krw and cur.upper() != "KRW":
            set_rate(cur.upper(), when, round(1 / float(per_krw), 6), "ECB reference rate (Frankfurter)")
            n += 1
    log.info("exchange rates updated from ECB for %s: %s currencies", when, n)
    return {"date": when, "currencies": n}


def reprice_open_expenses():
    """After a rate change: recompute KRW amounts of lines not yet submitted (inbox, draft, returned reports).
    Submitted reports keep the amounts the approvers saw; Finance can return a report if a rate was wrong."""
    rows = db.q("""SELECT e.id, e.amount, e.currency, e.date FROM expenses e LEFT JOIN reports r ON r.id=e.report_id
                   WHERE e.currency!='KRW' AND (e.report_id IS NULL OR r.status IN ('draft','returned'))""")
    n = 0
    for e in rows:
        k = to_krw(e["amount"], e["currency"], e["date"])
        if k is not None:
            db.ex("UPDATE expenses SET amount_krw=? WHERE id=?", k, e["id"])
            n += 1
    return n

