"""Answer quality: spot-check queue, why answers were wrong and how they were fixed, regression check, OCR accuracy."""
import json
import time
from concurrent.futures import ThreadPoolExecutor

from starlette.concurrency import run_in_threadpool

from .. import ai, config, db, golden, kb, quality, rules, seed
from .common import HTTPError, ai_message, api, body, pid, must, R
from .receipts import ai_read


@api("admin")
async def review_queue(request, user):
    rows = db.q("""SELECT q.id, q.text, q.answer, q.found, q.csat, q.sources, q.provider, q.created_at, u.name AS employee, d.name AS department
                   FROM questions q JOIN users u ON u.id=q.user_id LEFT JOIN departments d ON d.id=q.department_id
                   WHERE q.review IS NULL ORDER BY (q.provider='pilot'), q.id DESC LIMIT 15""")
    for r in rows:
        r["sources"] = db.jload(r["sources"], [])
    st = db.q1("SELECT COUNT(*) AS checked, SUM(review='correct') AS correct FROM questions WHERE review IS NOT NULL")
    return {"queue": rows, "checked": st["checked"] or 0, "correct": st["correct"] or 0, "reason_options": list(quality.REASONS)}


def _fix_with_faq(q, b, user):
    """Publish the Admin's correct answer as an FAQ; the next employee who asks gets it, with the FAQ cited."""
    answer = (b.get("answer") or "").strip()
    if len(answer) < 10:
        raise HTTPError(400, "Write the correct answer (at least a sentence).")
    question = (b.get("faq_question") or q["text"]).strip()[:300]
    cid = kb.add_faq(question, answer[:3000], user["id"])
    db.update("questions", q["id"], fix_chunk_id=cid)
    db.audit(user["id"], "fix", "question", q["id"], f"published as FAQ ({db.q1('SELECT ref FROM chunks WHERE id=?', cid)['ref']})")
    return cid


@api("admin")
async def review_question(request, user):
    b = await body(request)
    v = b.get("review")
    if v not in ("correct", "wrong"):
        raise HTTPError(400, "Invalid review.")
    reason = b.get("reason") if v == "wrong" else None
    if reason and reason not in quality.REASONS:
        raise HTTPError(400, "Unknown reason.")
    q = must(db.q1("SELECT * FROM questions WHERE id=?", pid(request)))
    db.update("questions", q["id"], review=v, reviewed_by=user["id"], reviewed_at=db.now_s(), review_reason=reason,
              review_note=(b.get("note") or "").strip()[:1000] or None)
    if v == "wrong" and b.get("answer"):
        _fix_with_faq(q, b, user)
        quality.run_regression_async("Wrong answer fixed with an FAQ", user["id"])
    elif v == "correct":
        quality.run_regression_async("Answer reviewed correct (new test case)", user["id"])
    return {"ok": True}


@api("admin")
async def fix_question(request, user):
    q = must(db.q1("SELECT * FROM questions WHERE id=? AND review='wrong'", pid(request)), "Only answers marked wrong can be fixed.")
    b = await body(request)
    if b.get("reason") in quality.REASONS:
        db.update("questions", q["id"], review_reason=b["reason"])
    _fix_with_faq(q, b, user)
    run = await run_in_threadpool(quality.run_regression, "Wrong answer fixed with an FAQ", user["id"])
    return {"ok": True, "regression": run}


@api("admin", "executive")
async def overview(request, user):
    return await run_in_threadpool(quality.overview)


@api("admin", "executive")
async def last_regression(request, user):
    return {"last": quality.last_run("regression"), "cases": len(quality.regression_cases())}


@api("admin")
async def run_regression(request, user):
    return await run_in_threadpool(quality.run_regression, "Manual run", user["id"])


_bench = {"at": 0.0}


@api("admin")
async def ocr_benchmark(request, user):
    """Read every sample receipt with the current AI model and compare each field with the known values."""
    if ai.active() == "offline":
        raise HTTPError(400, "The OCR benchmark needs an AI model (Settings → AI engine).")
    if config.DEMO_LOCKS and time.time() - _bench["at"] < 600:     # 4 vision calls each: not on repeat in the public demo
        raise HTTPError(429, "The benchmark ran a few minutes ago. In the public demo it runs at most every 10 minutes.")
    _bench["at"] = time.time()

    def one(key):
        s = seed.SAMPLES[key]
        truth = rules.normalize(s["fields"], db.today())
        try:
            fields, extra, source, model = ai_read(ai.b64_of_file(config.SEED_DIR / "receipts" / f"{key}.jpg"), user["id"])
        except ai.AIError as e:
            return {"key": key, "label": s["label"], "error": ai_message(e), "fields": {}}, None
        res = quality.compare(fields, truth, extra, s.get("extra"))
        read = {**{f: fields.get(f) for f in quality.OCR_FIELDS}, **{k: extra.get(k) for k in ("usedDate", "usedTime") if k in (s.get("extra") or {})}}
        want = {**{f: truth.get(f) for f in quality.OCR_FIELDS}, **(s.get("extra") or {})}
        return {"key": key, "label": s["label"], "fields": res, "read": read, "expected": want}, model

    def run_all():
        with ThreadPoolExecutor(max_workers=4) as ex:
            out = list(ex.map(one, list(seed.SAMPLES)))
        results = [r for r, _ in out]
        if all(r.get("error") for r in results):
            raise HTTPError(503, results[0]["error"])
        model = next((m for _, m in out if m), ai.active())
        return quality.save_benchmark(results, model, user["id"])
    run = await run_in_threadpool(run_all)
    db.audit(user["id"], "ocr_benchmark", "quality", run["id"], f"{run['passed']}/{run['total']} fields")
    return run


# ---------------- golden answers: the AI's written answer, graded ----------------
_golden_at = {"t": 0.0}


@api("admin", "executive", "auditor")
async def golden_overview(request, user):
    return {"last": golden.last(), "cases": golden.cases(), "custom": db.q("SELECT * FROM golden_qa ORDER BY id"),
            "auto": config.GOLDEN_AUTO, "ai": ai.active()}


@api("admin")
async def golden_run(request, user):
    if config.DEMO_LOCKS and time.time() - _golden_at["t"] < 600:
        raise HTTPError(429, "The golden answers ran a few minutes ago. Try again later.")
    _golden_at["t"] = time.time()
    out = await run_in_threadpool(golden.run, "Manual run", user["id"])
    db.audit(user["id"], "golden_run", "quality", out["id"], f"{out['passed']}/{out['total']}")
    return out


@api("admin")
async def golden_add(request, user):
    b = await body(request)
    q = (b.get("question") or "").strip()[:300]
    expect = [str(x).strip()[:60] for x in (b.get("expect") or []) if str(x).strip()][:6]
    refs = [str(x).strip()[:20] for x in (b.get("refs") or []) if str(x).strip()][:4]
    if len(q) < 8 or not (expect or refs):
        raise HTTPError(400, "Write the question and at least one value or section the answer must contain.")
    gid = db.insert("golden_qa", question=q, expect=json.dumps(expect, ensure_ascii=False), refs=json.dumps(refs), active=1,
                    created_by=user["id"], created_at=db.now_s())
    db.audit(user["id"], "create", "golden_qa", gid, q)
    return db.q1("SELECT * FROM golden_qa WHERE id=?", gid)


@api("admin")
async def golden_toggle(request, user):
    g = must(db.q1("SELECT * FROM golden_qa WHERE id=?", pid(request)))
    b = await body(request)
    db.update("golden_qa", g["id"], active=1 if b.get("active") else 0)
    return {"ok": True}


routes = [
    R("/api/questions/{id}/review", review_question, ["POST"]),
    R("/api/questions/{id}/fix", fix_question, ["POST"]),
    R("/api/review", review_queue),
    R("/api/quality", overview),
    R("/api/quality/regression", last_regression),
    R("/api/quality/regression", run_regression, ["POST"]),
    R("/api/quality/ocr-benchmark", ocr_benchmark, ["POST"]),
    R("/api/quality/golden", golden_overview),
    R("/api/quality/golden", golden_run, ["POST"]),
    R("/api/quality/golden/cases", golden_add, ["POST"]),
    R("/api/quality/golden/cases/{id}", golden_toggle, ["PATCH"]),
]
