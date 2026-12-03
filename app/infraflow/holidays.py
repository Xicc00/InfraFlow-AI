"""Korean public holidays (공휴일) — the "business day" of policy §1.3 is Monday to Friday except these days.

Used for: the 3-business-day approval limit and its reminder (§3.1), corporate-card use on holidays (§13.7) and the
payroll date (§12.1: when the 25th is a weekend or holiday, Finance pays on the business day before).

Dates: Korea AeroSpace Administration almanac (월력요항) for 2026 and 2027, with substitute holidays (대체공휴일);
Labor Day (May 1) and Constitution Day (July 17) are public holidays from 2026. The government can add one-off days
(an election, a temporary holiday): put them in HOLIDAYS_EXTRA, e.g. HOLIDAYS_EXTRA=2027-06-03,2027-10-01.
Years after 2027 need their dates added here (or in HOLIDAYS_EXTRA) once the almanac is published.
"""
import datetime as dt

from . import config

KR = {
    # 2026
    "2026-01-01": "New Year's Day",
    "2026-02-16": "Seollal", "2026-02-17": "Seollal", "2026-02-18": "Seollal",
    "2026-03-01": "Independence Movement Day", "2026-03-02": "Substitute holiday",
    "2026-05-01": "Labor Day", "2026-05-05": "Children's Day",
    "2026-05-24": "Buddha's Birthday", "2026-05-25": "Substitute holiday",
    "2026-06-03": "Local election day", "2026-06-06": "Memorial Day",
    "2026-07-17": "Constitution Day",
    "2026-08-15": "Liberation Day", "2026-08-17": "Substitute holiday",
    "2026-09-24": "Chuseok", "2026-09-25": "Chuseok", "2026-09-26": "Chuseok",
    "2026-10-03": "National Foundation Day", "2026-10-05": "Substitute holiday",
    "2026-10-09": "Hangeul Day", "2026-12-25": "Christmas Day",
    # 2027
    "2027-01-01": "New Year's Day",
    "2027-02-06": "Seollal", "2027-02-07": "Seollal", "2027-02-08": "Seollal", "2027-02-09": "Substitute holiday",
    "2027-03-01": "Independence Movement Day",
    "2027-05-01": "Labor Day", "2027-05-03": "Substitute holiday", "2027-05-05": "Children's Day",
    "2027-05-13": "Buddha's Birthday", "2027-06-06": "Memorial Day",
    "2027-07-17": "Constitution Day", "2027-07-19": "Substitute holiday",
    "2027-08-15": "Liberation Day", "2027-08-16": "Substitute holiday",
    "2027-09-14": "Chuseok", "2027-09-15": "Chuseok", "2027-09-16": "Chuseok",
    "2027-10-03": "National Foundation Day", "2027-10-04": "Substitute holiday",
    "2027-10-09": "Hangeul Day", "2027-10-11": "Substitute holiday",
    "2027-12-25": "Christmas Day", "2027-12-27": "Substitute holiday",
}
COVERED_YEARS = (2026, 2027)


def _extra():
    out = set()
    for part in (config.HOLIDAYS_EXTRA or "").replace(";", ",").split(","):
        try:
            out.add(dt.date.fromisoformat(part.strip()).isoformat())
        except ValueError:
            continue
    return out


def name(d: dt.date):
    """The holiday's name, or None on an ordinary day."""
    key = d.isoformat()
    if key in KR:
        return KR[key]
    return "Company holiday" if key in _extra() else None


def is_holiday(d: dt.date) -> bool:
    return name(d) is not None


def is_business_day(d: dt.date) -> bool:
    return d.weekday() < 5 and not is_holiday(d)


def previous_business_day(d: dt.date) -> dt.date:
    """d itself when it is a business day, else the closest business day before it."""
    while not is_business_day(d):
        d -= dt.timedelta(days=1)
    return d


def business_days_between(a: dt.date, b: dt.date) -> int:
    """Business days after a, up to and including b (0 when b is not after a)."""
    d, n = a, 0
    while d < b:
        d += dt.timedelta(days=1)
        if is_business_day(d):
            n += 1
    return n


def upcoming(start: dt.date, days=120):
    """Holidays in the next `days` days, for the Settings page."""
    out = []
    for i in range(days):
        d = start + dt.timedelta(days=i)
        n = name(d)
        if n:
            out.append({"date": d.isoformat(), "name": n, "weekday": d.weekday()})
    return out
