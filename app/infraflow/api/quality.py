"""Answer quality: the Admin spot-check queue."""
from .. import db
from .common import HTTPError, api, body, pid, must, R


@api("admin")
async def review_queue(request, user):
    rows = db.q("""SELECT q.id, q.text, q.answer, q.found, q.csat, q.sources, q.provider, q.created_at, u.name AS employee, d.name AS department
                   FROM questions q JOIN users u ON u.id=q.user_id LEFT JOIN departments d ON d.id=q.department_id
                   WHERE q.review IS NULL ORDER BY (q.provider='pilot'), q.id DESC LIMIT 15""")
    for r in rows:
        r["sources"] = db.jload(r["sources"], [])
    st = db.q1("SELECT COUNT(*) AS checked, SUM(review='correct') AS correct FROM questions WHERE review IS NOT NULL")
    return {"queue": rows, "checked": st["checked"] or 0, "correct": st["correct"] or 0}


@api("admin")
async def review_question(request, user):
    v = (await body(request)).get("review")
    if v not in ("correct", "wrong"):
        raise HTTPError(400, "Invalid review.")
    q = must(db.q1("SELECT id FROM questions WHERE id=?", pid(request)))
    db.update("questions", q["id"], review=v, reviewed_by=user["id"])
    return {"ok": True}


routes = [
    R("/api/questions/{id}/review", review_question, ["POST"]),
    R("/api/review", review_queue),
]
