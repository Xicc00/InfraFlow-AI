"""① Ask the policy: retrieval → AI answer with clause citations (or policy quotes offline), ratings, escalation.
POST /api/ask answers in one piece; POST /api/ask/stream sends the answer as it is written (server-sent events: meta, delta…,
done), so the first words show within a second instead of after the whole answer."""
import asyncio
import contextvars
import json
import re

from starlette.concurrency import run_in_threadpool
from starlette.responses import StreamingResponse

from .. import ai, db, followup, i18n, kb, rules, tenancy
from .common import HTTPError, ai_message, api, body, pid, must, R
from .reports import decide


def ask_prompt(question, chunks, history=()):
    ex = "\n\n".join(f"[{c['ref']}] {c['title']}\n{c['text']}" for c in chunks)
    return f"""You are InfraFlow AI, the admin assistant for {tenancy.company()} employees.
Answer ONLY from the company document excerpts provided below (Travel & Expense Policy, General Affairs Guide, Admin FAQ). Do not use outside knowledge.

Rules:
1. Start with a direct answer in 1–2 sentences. Then add up to 3 short bullet points with the key conditions (amounts, deadlines, who approves).
2. Cite the source for every rule you use, in parentheses: the tag in square brackets or one of its numbered clauses, for example (§5), (§9.1), (GA-3) or (FAQ-1).
3. Use plain language. If the employee uses a department word (for example "budget code", "ticket number", "meal allowance"), explain the matching Finance term from the glossary in one short line.
4. If the excerpts do not contain the answer, reply exactly: "{kb.NOT_FOUND}" Do not guess.
5. Reply in the same language the employee used (English, Korean or Chinese). If you reply in Korean or Chinese and cannot find the answer, translate the sentence in rule 4.
6. Never approve or reject a request yourself. You explain the rules; the approvers decide.
Do not use headings or tables. Keep it under 120 words.

Excerpts:
{ex}

{followup.prompt_part(list(history))}Employee question:
{ai.mask(question)}"""


def source_list(chunks, answer, r):
    # "(§9)" and clause citations such as "(§9.1)" both cite §9; "§1" never matches inside "§13"
    cited = [c for c in chunks if re.search(re.escape(c["ref"]) + r"(?:\.\d+)?(?!\d)", answer or "")]
    use = cited or [c for c in chunks if "glossary" not in (c["title"] or "").lower()][:3]
    if r["glossary_hits"] and not any("glossary" in (c["title"] or "").lower() for c in use):
        use += [c for c in chunks if "glossary" in (c["title"] or "").lower()][:1]
    return [{"ref": c["ref"], "title": c["title"], "doc": c["doc_title"], "kind": c["kind"], "text": re.sub(r"^#+ .*\n+", "", c["text"])[:1800],
             "score": c.get("score", 0), "cited": c in cited} for c in use]


async def _question(request, user):
    """The question, and where it stands: (question, conversation root or None, earlier turns, retrieval, search text, follow-up?)."""
    b = await body(request)
    question = (b.get("question") or "").strip()[:1000]
    if not question:
        raise HTTPError(400, "Type a question first.")
    root = followup.thread_of(user["id"], b.get("thread_id"))
    history = followup.turns(user["id"], root)

    def find():
        return followup.retrieve(question, history, kb.retrieve, kb.OFFLINE_CONFIDENCE)
    r, query, follow = await run_in_threadpool(find)
    return {"question": question, "root": root, "history": history, "r": r, "query": query, "follow": follow}


@api("any")
async def ask(request, user):
    x = await _question(request, user)
    question, r = x["question"], x["r"]
    mode, provider, model, ms, warn = "extractive", "rules", "", 0, None
    text = None
    if ai.active() != "offline":
        try:
            text, provider, ms, model = await run_in_threadpool(lambda: ai.complete(ask_prompt(question, r["chunks"], x["history"]), (), False, 700, user["id"], interactive=True))
            mode = "ai"
        except ai.AIError as e:
            warn = i18n.w(ai_message(e)) + " " + i18n.w("Showing the matching policy text instead.")
            provider = "fallback"          # AI was on but did not answer: the review queue labels these separately
    return _finish(user, x, text, mode, provider, model, ms, warn)


def _sse(kind, data) -> str:
    return f"event: {kind}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


@api("any")
async def ask_stream(request, user):
    x = await _question(request, user)
    question, r = x["question"], x["r"]
    loop = asyncio.get_running_loop()
    queue: asyncio.Queue = asyncio.Queue()
    put = lambda kind, data: loop.call_soon_threadsafe(queue.put_nowait, (kind, data))

    def work():                                           # one thread: the AI stream, the fallback and the stored question
        mode, provider, model, ms, warn, text = "extractive", "rules", "", 0, None, None
        try:
            if ai.active() != "offline":
                try:
                    text, provider, ms, model = ai.stream(ask_prompt(question, r["chunks"], x["history"]), lambda piece: put("delta", piece), 700, user["id"])
                    mode = "ai"
                except ai.AIError as e:
                    warn = i18n.w(ai_message(e)) + " " + i18n.w("Showing the matching policy text instead.")
                    provider = "fallback"
            put("done", _finish(user, x, text, mode, provider, model, ms, warn))
        except Exception as e:  # noqa: BLE001 — the browser falls back to POST /api/ask
            put("error", {"error": str(e)[:200]})

    async def events():
        job = loop.run_in_executor(None, contextvars.copy_context().run, work)
        yield _sse("meta", {"mode": "ai" if ai.active() != "offline" else "extractive"})
        while True:
            kind, data = await queue.get()
            yield _sse(kind, data)
            if kind in ("done", "error"):
                break
        await job
    return StreamingResponse(events(), media_type="text/event-stream", headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


def _finish(user, x, text, mode, provider, model, ms, warn):
    question, r = x["question"], x["r"]
    if text is None:
        text = kb.extractive_answer(x["query"], r) or kb.not_found()
    found = not kb.NOT_FOUND_RE.search(text)
    sources = source_list(r["chunks"], text, r) if found else []
    topic = r["topic"] if found and r["topic"] else ("gap" if not found else "other")
    qid = db.insert("questions", user_id=user["id"], department_id=user["department_id"], text=question, answer=text,
                    sources=json.dumps([{k: s[k] for k in ("ref", "title", "doc", "kind")} for s in sources], ensure_ascii=False),
                    topic=topic, found=1 if found else 0, provider=model or provider, latency_ms=ms, created_at=db.now_s(),
                    thread_id=x["root"], query=x["query"] if x["query"] != question else None)
    return {"id": qid, "thread_id": x["root"] or qid, "followup": x["follow"], "answer": text, "found": found, "sources": sources, "mode": mode, "provider": f"{ai.PROVIDERS[provider]['name']} · {model}" if mode == "ai" else "Offline · policy quotes",
            "latency_ms": ms, "warning": warn, "tokens": r["tokens"][:12],
            "glossary": [{"term": g["term"], "matched": g["matched"]} for g in r["glossary_hits"]]}


@api("any")
async def question_csat(request, user):
    b = await body(request)
    if b.get("csat") not in ("sat", "neu", "unsat"):
        raise HTTPError(400, "Invalid rating.")
    q = must(db.q1("SELECT * FROM questions WHERE id=? AND user_id=?", pid(request), user["id"]))
    db.update("questions", q["id"], csat=b["csat"])
    return {"ok": True}


@api("any")
async def question_escalate(request, user):
    b = await body(request)
    q = must(db.q1("SELECT * FROM questions WHERE id=? AND user_id=?", pid(request), user["id"]))
    t = db.q1("SELECT id FROM tickets WHERE question_id=?", q["id"])
    if t:
        return {"ticket_id": t["id"]}
    tid = db.insert("tickets", question_id=q["id"], user_id=user["id"], department_id=user["department_id"], subject=q["text"][:300],
                    detail=(b.get("note") or "").strip()[:2000], ai_answer=q["answer"], status="open", created_at=db.now_s())
    db.update("questions", q["id"], escalated=1)
    db.audit(user["id"], "escalate", "ticket", tid)
    return {"ticket_id": tid}


@api("any")
async def my_questions(request, user):
    """Earlier questions with their sources, so a citation in an old answer opens the section like a new one does."""
    rows = db.q("SELECT id,text,answer,found,csat,escalated,created_at,sources,thread_id FROM questions WHERE user_id=? ORDER BY id DESC LIMIT 40", user["id"])
    chunks = db.q("""SELECT c.ref, c.title, c.text, d.title AS doc, d.kind FROM chunks c JOIN documents d ON d.id=c.doc_id
                     WHERE d.status='active' ORDER BY d.id, c.id""")
    by_key = {(c["ref"], c["doc"]): c for c in chunks}
    by_ref = {}
    for c in chunks:
        by_ref.setdefault(c["ref"], c)
    cites = lambda ref, text: bool(ref) and bool(re.search(re.escape(ref) + r"(?:\.\d+)?(?!\d)", text or ""))
    for r in rows:
        stored = db.jload(r.pop("sources"), []) or []
        found = [by_key.get((x.get("ref"), x.get("doc"))) or by_ref.get(x.get("ref")) for x in stored]
        if not stored and r["found"]:                                   # older rows: rebuild from the citations in the answer
            found = [c for ref, c in by_ref.items() if cites(ref, r["answer"])][:4]
        r["sources"] = [{"ref": c["ref"], "title": c["title"], "doc": c["doc"], "kind": c["kind"], "cited": cites(c["ref"], r["answer"]),
                         "text": re.sub(r"^#+ .*\n+", "", c["text"] or "")[:1800]} for c in found if c]
        r["thread_id"] = r["thread_id"] or r["id"]
    return rows


@api("any")
async def suggestions(request, user):
    pop = db.q("""SELECT text, COUNT(*) n FROM questions WHERE found=1 AND department_id=? GROUP BY text ORDER BY n DESC LIMIT 3""", user["department_id"])
    base = {"en": ["What is the hotel limit for a business trip to Tokyo?", "My team calls it a budget code — what do I put on the form?",
                   "Can I take a taxi from the airport at 11 pm?", "Can I take KTX first class?", "Who pays if the client cancels and my flight has a change fee?",
                   "Can I get a travel advance for a 10-day trip to London?", "How do I order business cards?", "출장비 정산은 언제까지 제출해야 하나요?", "出差的每日补贴是多少？"],
            "ko": ["도쿄 출장 호텔 한도는 얼마인가요?", "우리 팀은 '예산 코드'라고 부르는데, 양식에 뭘 적어야 하나요?", "밤 11시에 공항에서 택시를 타도 되나요?",
                   "KTX 특실을 타도 되나요?", "법인카드로 결제하면 영수증을 따로 올려야 하나요?", "출장 가지급금을 신청할 수 있나요?", "명함은 어떻게 주문하나요?",
                   "출장비 정산은 언제까지 제출해야 하나요?", "What is the per diem overseas?"],
            "zh": ["去东京出差的酒店上限是多少？", "我们部门叫“预算代码”，表格上应该填什么？", "晚上11点从机场打车可以报销吗？",
                   "高铁可以坐一等座吗？", "客户改期产生的机票改签费谁出？", "出差可以申请预支吗？", "会议室怎么预订？",
                   "出差的每日补贴是多少？", "출장비 정산은 언제까지 제출해야 하나요?"]}[i18n.lang()]
    if i18n.lang() != "en":
        pop = []
    seen, out = set(), []
    for t in [p["text"] for p in pop] + base:
        if t.lower() not in seen:
            seen.add(t.lower())
            out.append(t)
    return {"popular": [p["text"] for p in pop], "chips": out[:9]}


routes = [
    R("/api/ask", ask, ["POST"]),
    R("/api/ask/stream", ask_stream, ["POST"]),
    R("/api/ask/suggestions", suggestions),
    R("/api/questions", my_questions),
    R("/api/questions/{id}/csat", question_csat, ["POST"]),
    R("/api/questions/{id}/escalate", question_escalate, ["POST"]),
]
