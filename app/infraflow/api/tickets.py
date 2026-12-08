"""④ Admin desk: questions the AI could not answer, drafted replies, publishing answers as FAQ."""
from starlette.concurrency import run_in_threadpool

from .. import ai, db, kb, notify, quality
from ..config import COMPANY
from .common import HTTPError, api, body, pid, must, R


def ticket_out(t):
    u = db.q1("SELECT u.name, d.name AS department FROM users u LEFT JOIN departments d ON d.id=u.department_id WHERE u.id=?", t["user_id"]) or {}
    a = db.q1("SELECT name FROM users WHERE id=?", t["answered_by"]) if t.get("answered_by") else None
    return {**t, "employee": u.get("name"), "department": u.get("department"), "answered_by_name": a["name"] if a else None,
            "faq_ref": db.val("SELECT ref FROM chunks WHERE id=?", t["faq_chunk_id"]) if t.get("faq_chunk_id") else None}


@api("any")
async def list_tickets(request, user):
    if request.query_params.get("all") and user["role"] == "admin":
        st = request.query_params.get("status")
        rows = db.q("SELECT * FROM tickets" + (" WHERE status=?" if st else "") + " ORDER BY status='open' DESC, id DESC LIMIT 100", *([st] if st else []))
    else:
        rows = db.q("SELECT * FROM tickets WHERE user_id=? ORDER BY id DESC", user["id"])
    return [ticket_out(t) for t in rows]


@api("any")
async def create_ticket(request, user):
    b = await body(request)
    subject = (b.get("subject") or "").strip()[:300]
    if len(subject) < 5:
        raise HTTPError(400, "Please describe your question.")
    tid = db.insert("tickets", user_id=user["id"], department_id=user["department_id"], subject=subject,
                    detail=(b.get("detail") or "").strip()[:2000], status="open", created_at=db.now_s())
    return {"ticket_id": tid}


def visible_ticket(tid, user):
    t = must(db.q1("SELECT * FROM tickets WHERE id=?", tid))
    if user["role"] != "admin" and t["user_id"] != user["id"]:
        raise HTTPError(403, "You don't have access to this request.")
    return t


@api("any")
async def get_ticket(request, user):
    t = visible_ticket(pid(request), user)
    if t["user_id"] == user["id"] and t["status"] == "answered" and not t["seen"]:
        db.update("tickets", t["id"], seen=1)
    out = ticket_out(t)
    if t["question_id"]:
        q = db.q1("SELECT text, answer, sources, created_at FROM questions WHERE id=?", t["question_id"])
        out["question"] = {**q, "sources": db.jload(q["sources"], [])} if q else None
    return out


@api("admin")
async def draft_ticket(request, user):
    t = visible_ticket(pid(request), user)
    r = await run_in_threadpool(kb.retrieve, t["subject"] + " " + (t["detail"] or ""))
    if ai.active() == "offline":
        ex = kb.extractive_answer(t["subject"], r)
        return {"draft": ex or "Hi! Thanks for your question. ", "mode": "offline"}
    prompt = f"""You are drafting a reply for the Admin help desk of {COMPANY}. An employee asked a question the AI assistant could not fully answer.
Write a short, friendly reply (max 90 words) the admin can edit and send. Use the policy excerpts if they help and cite sections like (§5).
If the policy does not cover it, write a sensible draft that clearly says "[Admin: confirm this]" where a decision is needed.
{ai.UNTRUSTED_RULE}

The employee's question and note:
{ai.untrusted("ticket_text", f"Question: {t['subject']}" + chr(10) + f"Note: {t['detail'] or '-'}", 3000)}

Policy excerpts:
{chr(10).join(f"[{c['ref']}] {c['title']}: {c['text'][:900]}" for c in r['chunks'][:4])}"""
    text, prov, _, model = await run_in_threadpool(ai.complete, prompt, (), False, 400, user["id"])
    return {"draft": text, "mode": model}


@api("admin")
async def answer_ticket(request, user):
    t = visible_ticket(pid(request), user)
    b = await body(request)
    answer = (b.get("answer") or "").strip()[:4000]
    if len(answer) < 5:
        raise HTTPError(400, "Write an answer first.")
    cid = t["faq_chunk_id"]
    if b.get("publish") and not cid:
        cid = kb.add_faq((b.get("faq_question") or t["subject"]).strip(), answer, user["id"], t["id"])
    db.update("tickets", t["id"], status="answered", answer=answer, answered_by=user["id"], answered_at=db.now_s(), seen=0, faq_chunk_id=cid)
    db.audit(user["id"], "answer", "ticket", t["id"], "published to FAQ" if cid else "")
    notify.send(t["user_id"], "ticket_answered", link="/requests", subject=t["subject"][:120])
    if cid and cid != t["faq_chunk_id"]:
        quality.run_regression_async("FAQ published from a ticket", user["id"])
    return ticket_out(db.q1("SELECT * FROM tickets WHERE id=?", t["id"]))


@api("any")
async def close_ticket(request, user):
    t = visible_ticket(pid(request), user)
    db.update("tickets", t["id"], status="closed")
    return {"ok": True}


routes = [
    R("/api/tickets", list_tickets),
    R("/api/tickets", create_ticket, ["POST"]),
    R("/api/tickets/{id}", get_ticket),
    R("/api/tickets/{id}/draft", draft_ticket, ["POST"]),
    R("/api/tickets/{id}/answer", answer_ticket, ["POST"]),
    R("/api/tickets/{id}/close", close_ticket, ["POST"]),
]
