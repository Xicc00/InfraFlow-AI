"""Plan & usage: what the customer bought, what it uses, and the limits the app keeps (Settings → Plan & usage).

The plans are the ones in the business model (README, Lean Canvas): a free 3-week pilot, the Department Plan
(₩300,000 per department per month, up to 60 people and 5 documents each) and the Company Package (₩30 million a year,
up to 10 departments). The server's .env says which plan this installation runs (PLAN, PLAN_DEPARTMENTS, …).

Limits are checked where something is added — a person, a department, a policy document — never on daily work:
employees keep asking, scanning and submitting even when a limit is reached or the plan has ended.
Usage counts AI calls per month and department (the ai_usage log), plus questions, receipt checks and reports,
with the estimated model cost, so the vendor can bill and the customer can see the value.
"""
import datetime as dt

from . import config, db, i18n

PLANS = {
    "pilot": {"name": "Pilot", "departments": 4, "seats": 10, "documents": 2, "days": 21, "price_month_krw": 0},
    "department": {"name": "Department Plan", "departments": 1, "seats_per_department": 60, "documents_per_department": 5,
                   "price_month_krw_per_department": 300_000},
    "company": {"name": "Company Package", "departments": 10, "seats": 600, "documents": 50, "price_year_krw": 30_000_000},
    "enterprise": {"name": "Enterprise", "departments": None, "seats": None, "documents": None},
}

MSG = {
    "seats": {"en": "Your plan allows {n} active people. Deactivate someone or upgrade the plan.",
              "ko": "현재 요금제는 활성 사용자 {n}명까지입니다. 다른 사용자를 비활성화하거나 요금제를 올리세요.",
              "zh": "当前套餐最多 {n} 名在用人员。请先停用其他人员或升级套餐。"},
    "departments": {"en": "Your plan allows {n} departments. Upgrade the plan to add another.",
                    "ko": "현재 요금제는 부서 {n}개까지입니다. 부서를 더 추가하려면 요금제를 올리세요.",
                    "zh": "当前套餐最多 {n} 个部门。如需添加，请升级套餐。"},
    "documents": {"en": "Your plan allows {n} active policy documents. Archive one or upgrade the plan.",
                  "ko": "현재 요금제는 활성 규정 문서 {n}개까지입니다. 문서를 보관 처리하거나 요금제를 올리세요.",
                  "zh": "当前套餐最多 {n} 份在用制度文档。请先归档一份或升级套餐。"},
    "ended": {"en": "The plan ended on {date}. Daily work continues; adding people, departments or documents needs a renewal.",
              "ko": "요금제가 {date}에 종료되었습니다. 일상 업무는 계속되지만 사용자·부서·문서를 추가하려면 갱신이 필요합니다.",
              "zh": "套餐已于 {date} 到期。日常工作不受影响；添加人员、部门或文档需要续费。"},
}


class PlanLimit(Exception):
    pass


def _plan_key():
    return config.PLAN if config.PLAN in PLANS else "company"


def source() -> dict:
    """Where the plan comes from: the company's subscription (several companies on this server), a licence key
    (a private installation), or .env (PLAN, PLAN_DEPARTMENTS, …)."""
    from . import license, tenancy
    t = tenancy.current()
    if tenancy.multi() and t.slug and not t.slug.startswith("@"):
        from . import control
        r = t.record or control.record(t.slug) or {}
        state, ends = (control.effective(r) if r else "cancelled"), control.ends(r)
        if state in control.BLOCKED and (not ends or ends >= db.today().isoformat()):     # paused by the operator before its date
            ends = (db.today() - dt.timedelta(days=1)).isoformat()
        return {"from": "subscription", "plan": r.get("plan") or "pilot", "departments": r.get("departments"), "seats": r.get("seats"),
                "documents": r.get("documents"), "ends": ends, "status": state}
    lic = license.current()
    if lic["key"]:
        d = lic["payload"]
        return {"from": "license", "plan": d.get("plan") or "company", "departments": d.get("departments"), "seats": d.get("seats"),
                "documents": d.get("documents"), "customer": d.get("customer"),
                "ends": d.get("expires") if lic["ok"] else (db.today() - dt.timedelta(days=1)).isoformat(), "error": lic["error"]}
    return {"from": "env", "plan": _plan_key(), "departments": config.PLAN_DEPARTMENTS or None, "seats": config.PLAN_SEATS or None,
            "documents": config.PLAN_DOCUMENTS or None, "ends": config.PLAN_ENDS or None}


def limits() -> dict:
    src = source()
    key = src["plan"] if src["plan"] in PLANS else "company"
    p = PLANS[key]
    depts = src["departments"] or p.get("departments")
    if key == "department":
        seats = depts * p["seats_per_department"]
        docs = depts * p["documents_per_department"]
        price_month = depts * p["price_month_krw_per_department"]
    else:
        seats, docs = p.get("seats"), p.get("documents")
        price_month = p.get("price_month_krw", (p["price_year_krw"] // 12) if p.get("price_year_krw") else None)
    ends = None
    if src["ends"]:
        try:
            ends = dt.date.fromisoformat(src["ends"])
        except ValueError:
            ends = None
    elif key == "pilot" and src["from"] == "env":
        start = db.get_setting("pilot_start") or db.today().isoformat()
        ends = dt.date.fromisoformat(start) + dt.timedelta(days=p["days"])
    extra = {k: src[k] for k in ("status", "customer", "error") if src.get(k) is not None}
    return {"plan": key, "name": p["name"], "departments": depts, "seats": src["seats"] or seats,
            "documents": src["documents"] or docs, "ends": ends.isoformat() if ends else None, "price_month_krw": price_month,
            "source": src["from"], **extra}


def counts() -> dict:
    return {"seats": db.val("SELECT COUNT(*) FROM users WHERE active=1") or 0,
            "departments": db.val("SELECT COUNT(*) FROM departments") or 0,
            "documents": db.val("SELECT COUNT(*) FROM documents WHERE status='active' AND kind IN ('policy','upload')") or 0}


def ended(lim=None):
    lim = lim or limits()
    return bool(lim["ends"]) and dt.date.fromisoformat(lim["ends"]) < db.today()


def check(kind: str, adding: int = 1):
    """Raise PlanLimit (a message in the request's language) when adding one more `kind` would pass the plan."""
    lim = limits()
    if ended(lim):
        raise PlanLimit(i18n.fmt(MSG["ended"], date=lim["ends"]))
    cap = lim.get(kind)
    if cap is not None and counts()[kind] + adding > cap:
        raise PlanLimit(i18n.fmt(MSG[kind], n=cap))


def month_start(day: dt.date | None = None) -> dt.date:
    return (day or db.today()).replace(day=1)


def usage(months: int = 3) -> dict:
    """This month's usage per department and the last few months' AI calls (estimated model cost included)."""
    today = db.today()
    start = month_start(today)
    since = start.isoformat()
    blank = {"people": 0, "ai_text": 0, "ai_vision": 0, "tokens": 0, "questions": 0, "receipts": 0, "reports": 0}
    depts = {d["id"]: {"department": d["name"], **blank} for d in db.q("SELECT id, name FROM departments ORDER BY id")}
    other = {"department": "No department", **blank}

    def row(did):
        return depts.get(did, other)
    for r in db.q("SELECT department_id AS d, COUNT(*) AS n FROM users WHERE active=1 GROUP BY department_id"):
        row(r["d"])["people"] = r["n"]
    for r in db.q("""SELECT department_id AS d, kind, COUNT(*) AS n, COALESCE(SUM(tokens_in),0) + COALESCE(SUM(tokens_out),0) AS t
                     FROM ai_usage WHERE created_at>=? GROUP BY department_id, kind""", since):
        row(r["d"])["ai_vision" if r["kind"] == "vision" else "ai_text"] += r["n"]
        row(r["d"])["tokens"] += int(r["t"] or 0)
    for r in db.q("SELECT department_id AS d, COUNT(*) AS n FROM questions WHERE created_at>=? AND provider!='pilot' GROUP BY department_id", since):
        row(r["d"])["questions"] = r["n"]
    for r in db.q("SELECT department_id AS d, COUNT(*) AS n FROM checks_log WHERE created_at>=? GROUP BY department_id", since):
        row(r["d"])["receipts"] = r["n"]
    for r in db.q("SELECT department_id AS d, COUNT(*) AS n FROM reports WHERE submitted_at>=? GROUP BY department_id", since):
        row(r["d"])["reports"] = r["n"]
    rows = list(depts.values()) + ([other] if any(other[k] for k in blank) else [])
    for r in rows:
        r["ai_cost_krw"] = r["ai_text"] * config.AI_COST_TEXT_KRW + r["ai_vision"] * config.AI_COST_VISION_KRW
    history = []
    m = start
    for _ in range(months):
        nxt = (m + dt.timedelta(days=32)).replace(day=1)
        rows_m = db.q("""SELECT kind, COUNT(*) AS n, COALESCE(SUM(tokens_in),0) AS ti, COALESCE(SUM(tokens_out),0) AS tout
                         FROM ai_usage WHERE created_at>=? AND created_at<? GROUP BY kind""", m.isoformat(), nxt.isoformat())
        n = {r["kind"]: r["n"] for r in rows_m}
        history.append({"month": m.strftime("%Y-%m"), "ai_text": n.get("text", 0), "ai_vision": n.get("vision", 0),
                        "tokens_in": sum(int(r["ti"] or 0) for r in rows_m), "tokens_out": sum(int(r["tout"] or 0) for r in rows_m),
                        "ai_cost_krw": n.get("text", 0) * config.AI_COST_TEXT_KRW + n.get("vision", 0) * config.AI_COST_VISION_KRW})
        m = (m - dt.timedelta(days=1)).replace(day=1)
    total = {k: sum(r[k] for r in rows) for k in ("ai_text", "ai_vision", "tokens", "questions", "receipts", "reports", "ai_cost_krw")}
    active_month = db.val("SELECT COUNT(DISTINCT user_id) FROM audit WHERE action='login' AND created_at>=?", since) or 0
    return {"month": start.strftime("%Y-%m"), "departments": rows, "total": total, "history": history, "active_people": active_month}


def status() -> dict:
    lim, now = limits(), counts()
    items = {}
    for k in ("seats", "departments", "documents"):
        cap = lim[k]
        share = (now[k] / cap) if cap else None
        items[k] = {"used": now[k], "limit": cap, "state": "over" if cap is not None and now[k] > cap else
                    "near" if share is not None and share >= 0.85 else "ok"}
    days_left = (dt.date.fromisoformat(lim["ends"]) - db.today()).days if lim["ends"] else None
    return {**lim, "items": items, "ended": ended(lim), "days_left": days_left,
            "cost": {"text_krw": config.AI_COST_TEXT_KRW, "vision_krw": config.AI_COST_VISION_KRW}}
