"""KPIs for executives and the Admin desk, computed from the live database (pilot weeks 1–3 + live use)."""
import collections
import datetime as dt

from . import db, rules, services
from .config import MIN_PER_QUESTION


def pct(a, b):
    return round(100 * a / b) if b else 0


def week_of(ts: str, start: dt.date):
    try:
        d = dt.date.fromisoformat(ts[:10])
    except (TypeError, ValueError):
        return "live"
    w = (d - start).days // 7 + 1
    return w if 1 <= w <= 3 else "live"


def compute():
    start = dt.date.fromisoformat(db.get_setting("pilot_start", db.today().isoformat()))
    Q = db.q("SELECT q.*, d.name AS dept FROM questions q LEFT JOIN departments d ON d.id=q.department_id")
    R = db.q("SELECT c.*, d.name AS dept FROM checks_log c LEFT JOIN departments d ON d.id=c.department_id")
    for x in Q + R:
        x["week"] = week_of(x["created_at"], start)
    for r in R:
        r["issues"] = db.jload(r["issues"], [])

    rated = [x for x in Q + R if x["csat"]]
    sat = sum(1 for x in rated if x["csat"] == "sat")
    resolved = [q for q in Q if q["found"] and q["csat"] != "unsat"]
    reviewed = [q for q in Q if q["review"]]
    correct = sum(1 for q in reviewed if q["review"] == "correct")
    tally = db.get_setting("tally", {"base": 0, "w1": 0, "w2": 0, "w3": 0})
    red = pct(tally["base"] - tally["w3"], tally["base"]) if tally.get("base") else 0

    labels = [1, 2, 3] + (["live"] if any(x["week"] == "live" for x in Q + R) else [])
    weekly = []
    for w in labels:
        qs, rs = [q for q in Q if q["week"] == w], [r for r in R if r["week"] == w]
        rt = [x for x in qs + rs if x["csat"]]
        c = collections.Counter(x["csat"] for x in rt)
        res = [q for q in qs if q["found"] and q["csat"] != "unsat"]
        weekly.append({"week": w, "label": f"Week {w}" if w != "live" else "Since pilot", "questions": len(qs),
                       "resolved": len(res), "escalated": sum(1 for q in qs if q["escalated"]), "receipts": len(rs),
                       "sat": c["sat"], "neu": c["neu"], "unsat": c["unsat"], "rated": len(rt), "csat": pct(c["sat"], len(rt)),
                       "wau": len({x["user_id"] for x in qs + rs}), "hours": round(len(res) * MIN_PER_QUESTION / 60, 1)})
    w3 = next(w for w in weekly if w["week"] == 3)
    pilot_users = db.val("SELECT COUNT(*) FROM users WHERE pilot=1") or 0

    # ---- departments × topics (where do questions concentrate?) ----
    titles = {c["ref"]: c["title"] for c in db.q("SELECT c.ref, c.title FROM chunks c JOIN documents d ON d.id=c.doc_id WHERE d.kind='policy'")}
    depts = []
    for d in db.q("SELECT d.id, d.name, (SELECT COUNT(*) FROM users u WHERE u.department_id=d.id AND u.pilot=1) AS users FROM departments d"):
        qs = [q for q in Q if q["department_id"] == d["id"]]
        if not qs:
            continue
        rt = [q for q in qs if q["csat"]]
        res = sum(1 for q in qs if q["found"] and q["csat"] != "unsat")
        topics = collections.Counter("gap" if not q["found"] else (q["topic"] or "other") for q in qs)
        depts.append({"name": d["name"], "users": d["users"], "questions": len(qs), "per_user": round(len(qs) / d["users"], 1) if d["users"] else None,
                      "resolved_pct": pct(res, len(qs)), "gaps": topics.get("gap", 0),
                      "csat": pct(sum(1 for q in rt if q["csat"] == "sat"), len(rt)) if rt else None,
                      "hours": round(res * MIN_PER_QUESTION / 60, 1), "topics": dict(topics)})
    depts.sort(key=lambda x: -x["questions"])
    cols = sorted({t for d in depts for t in d["topics"] if t != "gap"},
                  key=lambda t: (not t.startswith("§"), int(t[1:]) if t[1:].isdigit() else 999, t)) + ["gap"]
    topic_cols = [{"key": c, "label": c if c != "gap" else "Gap", "title": titles.get(c, "Not covered by any document" if c == "gap" else c)} for c in cols]

    # ---- knowledge gaps (unanswered) + what the Admin desk did about them ----
    gmap = {}
    for q in Q:
        if q["found"]:
            continue
        g = gmap.setdefault(q["text"], {"question": q["text"], "count": 0, "departments": set(), "last": q["created_at"], "question_id": q["id"]})
        g["count"] += 1
        g["departments"].add(q["dept"] or "—")
        g["last"] = max(g["last"], q["created_at"])
    tickets = db.q("SELECT subject, status, faq_chunk_id FROM tickets")
    gaps = []
    for g in sorted(gmap.values(), key=lambda x: -x["count"]):
        t = next((t for t in tickets if t["subject"].strip().lower() == g["question"].strip().lower()), None)
        g["departments"] = sorted(g["departments"])
        g["status"] = ("FAQ published" if t and t["faq_chunk_id"] else (t["status"].capitalize() + " ticket")) if t else "No ticket"
        gaps.append(g)

    issue_counts = collections.Counter(i for r in R for i in r["issues"])
    issues = [{"id": k, "label": rules.ISSUE_LABEL.get(k, k), "count": v} for k, v in issue_counts.most_common()]

    # ---- approvals ----
    ap = db.q("""SELECT a.*, r.ai_rec, r.ai_feedback FROM approvals a JOIN reports r ON r.id=a.report_id""")
    decided = [a for a in ap if a["decided_at"]]
    hours = [(dt.datetime.fromisoformat(a["decided_at"]) - dt.datetime.fromisoformat(a["created_at"])).total_seconds() / 3600 for a in decided]
    pending = [a for a in ap if not a["decision"]]
    agree_base = [a for a in decided if abs(a["step"]) == 1 and a["ai_rec"] in ("approve", "return")]
    agree = sum(1 for a in agree_base if (a["ai_rec"] == "approve") == (a["decision"] == "approve"))
    fb = db.q("SELECT ai_feedback FROM reports WHERE ai_feedback IS NOT NULL")
    approvals = {"decided": len(decided), "avg_hours": round(sum(hours) / len(hours), 1) if hours else None,
                 "pending": len(pending), "overdue": sum(1 for a in pending if services.overdue(a["created_at"]) > 3),
                 "agreement_pct": pct(agree, len(agree_base)) if agree_base else None, "agreement_n": len(agree_base),
                 "helpful_pct": pct(sum(1 for f in fb if f["ai_feedback"] > 0), len(fb)) if fb else None, "feedback_n": len(fb)}

    desk = {"open": db.val("SELECT COUNT(*) FROM tickets WHERE status='open'") or 0,
            "answered": db.val("SELECT COUNT(*) FROM tickets WHERE status IN ('answered','closed')") or 0,
            "faq": db.val("SELECT COUNT(*) FROM chunks c JOIN documents d ON d.id=c.doc_id WHERE d.kind='faq'") or 0,
            "docs": db.val("SELECT COUNT(*) FROM documents WHERE status='active'") or 0}

    csat = pct(sat, len(rated))
    acc = pct(correct, len(reviewed))
    crit = [
        {"label": "Repeat questions to Admin −40% or better", "ok": red >= 40, "value": f"−{red}%"},
        {"label": "Satisfaction (CSAT) ≥ 80%", "ok": bool(rated) and csat >= 80, "value": f"{csat}%" if rated else "—"},
        {"label": "Answer accuracy ≥ 90% (Admin spot-check)", "ok": bool(reviewed) and acc >= 90, "value": f"{acc}%" if reviewed else "—"},
        {"label": "At least 6 of {n} pilot users active each week", "vars": {"n": pilot_users}, "ok": all(w["wau"] >= 6 for w in weekly if w["week"] != "live"),
         "value": f"{w3['wau']} of {pilot_users}"},
    ]
    top = depts[0]["name"] if depts else None
    if len(depts) > 1 and depts[1]["questions"] >= 0.85 * depts[0]["questions"]:
        top = f"{depts[0]['name']} and {depts[1]['name']}"
    return {
        "pilot_start": start.isoformat(), "pilot_users": pilot_users, "min_per_question": MIN_PER_QUESTION,
        "kpis": {"tally_reduction": red, "tally": tally, "csat": csat, "csat_n": len(rated), "csat_sat": sat,
                 "accuracy": acc, "accuracy_n": len(reviewed), "accuracy_correct": correct,
                 "w3_resolved": w3["resolved"], "w3_hours": round(w3["resolved"] * MIN_PER_QUESTION / 60, 1),
                 "wau_w3": w3["wau"], "questions": len(Q), "resolved_pct": pct(len(resolved), len(Q)),
                 "receipts": len(R), "receipts_pass": pct(sum(1 for r in R if r["passed"]), len(R)),
                 "issues_caught": sum(len(r["issues"]) for r in R), "gaps": sum(g["count"] for g in gaps)},
        "weekly": weekly, "departments": depts, "topic_cols": topic_cols, "gaps": gaps[:12], "issues": issues,
        "approvals": approvals, "desk": desk, "criteria": crit, "go": all(c["ok"] for c in crit),
        "first_department": top,
    }
