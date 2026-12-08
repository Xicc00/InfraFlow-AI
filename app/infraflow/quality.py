"""Answer and OCR quality — the closed loop behind the accuracy KPI.

1. Spot-check: the Admin marks AI answers correct or wrong and, for wrong ones, says why (REASONS).
2. Fix: a wrong answer is fixed by publishing the correct answer as an FAQ (or by correcting the document).
3. Regression check: every reviewed question with a known right section becomes a test case. After each knowledge-base
   change the cases are re-run through retrieval (keyword + KO/ZH term layer: deterministic, free, no AI call); a case
   passes when its section is still among the top 3 the AI would be given. A failing case means a change broke an
   answer that used to be right.
4. OCR: a benchmark on the sample receipts with known values (field-by-field accuracy of the current AI model), plus
   the live correction rate — how often employees had to change a field the AI read.
"""
import collections
import datetime as dt
import json
import re
import threading

from . import analytics, db, kb

REASONS = {
    "wrong_section": "Found the wrong section",
    "misread": "Misread the policy",
    "incomplete": "Missed a condition or amount",
    "policy_gap": "The policy itself is unclear or missing",
    "should_not_answer": "Should have said it is not in the documents",
}
TOP_K = 3
_lock = threading.Lock()


# ---------------- regression ----------------
def _norm_q(text):
    return re.sub(r"\W+", " ", (text or "").lower()).strip()


def regression_cases():
    """One case per distinct reviewed question that has a known right section."""
    rows = db.q("""SELECT q.id, q.text, q.topic, q.found, q.sources, q.review, q.provider, c.ref AS fix_ref
                   FROM questions q LEFT JOIN chunks c ON c.id=q.fix_chunk_id
                   WHERE q.review IS NOT NULL ORDER BY q.id""")
    cases = {}
    for r in rows:
        expected, why = None, ""
        if r["review"] == "wrong" and r["fix_ref"]:
            expected, why = r["fix_ref"], "fixed with an FAQ"
        elif r["review"] == "correct" and r["found"]:
            srcs = db.jload(r["sources"], [])
            if r["provider"] == "pilot" and (r["topic"] or "").startswith("§"):
                expected = r["topic"]
            elif srcs:
                expected = srcs[0]["ref"]
            why = "reviewed correct"
        if not expected:
            continue
        key = _norm_q(r["text"])
        if key not in cases or why == "fixed with an FAQ":      # a fix overrides an older expectation
            cases[key] = {"question": r["text"], "expected": expected, "why": why, "question_id": r["id"]}
    return list(cases.values())


def run_regression(trigger="Manual run", user_id=None):
    with _lock:
        cases = regression_cases()
        results = []
        for c in cases:
            r = kb.retrieve(c["question"], semantic=False)
            got = [x["ref"] for x in r["chunks"][:TOP_K]]
            results.append({**c, "got": got, "passed": c["expected"] in got})
        failed = [x for x in results if not x["passed"]]
        rid = db.insert("quality_runs", kind="regression", trigger=trigger[:160], total=len(results), passed=len(results) - len(failed),
                        detail=json.dumps({"failed": failed, "top_k": TOP_K}, ensure_ascii=False), provider="keyword+terms",
                        created_by=user_id, created_at=db.now_s())
        return run_out(db.q1("SELECT * FROM quality_runs WHERE id=?", rid))


def run_regression_async(trigger, user_id=None):
    threading.Thread(target=_safe_run, args=(trigger, user_id), daemon=True).start()


def _safe_run(trigger, user_id):
    try:
        run_regression(trigger, user_id)
    except Exception:  # never break the request that changed the knowledge base
        import logging
        logging.getLogger("infraflow.quality").exception("regression run failed")


def run_out(r):
    if not r:
        return None
    d = db.jload(r["detail"], {})
    return {"id": r["id"], "kind": r["kind"], "trigger": r["trigger"], "total": r["total"], "passed": r["passed"],
            "rate": round(100 * r["passed"] / r["total"]) if r["total"] else None, "created_at": r["created_at"], "provider": r["provider"],
            **({"failed": d.get("failed", [])} if r["kind"] == "regression" else {"receipts": d.get("receipts", []), "fields": d.get("fields", {})})}


def last_run(kind):
    return run_out(db.q1("SELECT * FROM quality_runs WHERE kind=? ORDER BY id DESC LIMIT 1", kind))


def history(kind, n=10):
    return [{k: v for k, v in run_out(r).items() if k not in ("failed", "receipts")}
            for r in db.q("SELECT * FROM quality_runs WHERE kind=? ORDER BY id DESC LIMIT ?", kind, n)][::-1]


# ---------------- OCR ----------------
OCR_FIELDS = ("merchant", "date", "time", "total", "currency", "category", "city", "nights")
SAME_CATEGORY = {"Meal": "Meal", "Client Entertainment": "Meal"}     # the employee decides meal vs. client entertainment


def _merchant_key(s):
    return re.sub(r"[^0-9a-z가-힣一-龥ぁ-んァ-ン]", "", (s or "").lower())


def field_equal(field, a, b):
    if field == "merchant":
        x, y = _merchant_key(a), _merchant_key(b)
        return bool(x) and bool(y) and (x in y or y in x)
    if field == "total":
        try:
            return abs(float(a) - float(b)) < 0.01
        except (TypeError, ValueError):
            return False
    if field == "category":
        return SAME_CATEGORY.get(a, a) == SAME_CATEGORY.get(b, b)
    if field in ("nights",):
        return int(a or 0) == int(b or 0)
    if field == "city":
        return (a or "").strip().lower() == (b or "").strip().lower()
    return (a or "") == (b or "")


def compare(read, truth, extra_read=None, extra_truth=None):
    out = {}
    for f in OCR_FIELDS:
        if f == "nights" and truth.get("category") != "Hotel":
            continue
        out[f] = field_equal(f, read.get(f), truth.get(f))
    for k in ("usedDate", "usedTime"):
        if extra_truth and extra_truth.get(k):
            out[k] = (extra_read or {}).get(k) == extra_truth[k]
    return out


def save_read(receipt_hash, fields, extra, model):
    if receipt_hash:
        db.ex("INSERT OR REPLACE INTO ocr_reads(receipt_hash, fields, extra, model, created_at) VALUES(?,?,?,?,?)",
              receipt_hash, json.dumps(fields, ensure_ascii=False), json.dumps(extra or {}, ensure_ascii=False), model, db.now_s())


def live_corrections():
    """Receipts the AI read and an employee saved: which fields did people have to correct?"""
    rows = db.q("""SELECT e.merchant, e.date, e.time, e.amount AS total, e.currency, e.category, e.city, e.nights, o.fields, o.model, e.created_at
                   FROM expenses e JOIN ocr_reads o ON o.receipt_hash=e.receipt_hash WHERE o.model != 'pdf-rules'""")   # the AI's reads only
    per = collections.Counter()
    n_fields = collections.Counter()
    receipts_clean = 0
    for r in rows:
        read = db.jload(r["fields"], {})
        res = compare(read, r)
        for f, ok in res.items():
            n_fields[f] += 1
            per[f] += 0 if ok else 1
        receipts_clean += all(res.values())
    total_fields = sum(n_fields.values())
    return {"receipts": len(rows), "receipts_unchanged": receipts_clean,
            "field_accuracy": round(100 * (total_fields - sum(per.values())) / total_fields) if total_fields else None,
            "corrected": {f: {"changed": per[f], "of": n_fields[f]} for f in n_fields}}


def save_benchmark(results, model, user_id):
    """results: [{key, label, fields: {field: bool}, read: {...}, error?}] → stored run with per-field accuracy."""
    fields = collections.defaultdict(lambda: [0, 0])
    for r in results:
        for f, ok in (r.get("fields") or {}).items():
            fields[f][0] += 1 if ok else 0
            fields[f][1] += 1
    total = sum(v[1] for v in fields.values())
    passed = sum(v[0] for v in fields.values())
    rid = db.insert("quality_runs", kind="ocr", trigger="Sample receipts with known values", total=total, passed=passed,
                    detail=json.dumps({"receipts": results, "fields": {f: {"ok": v[0], "of": v[1]} for f, v in fields.items()}}, ensure_ascii=False),
                    provider=model, created_by=user_id, created_at=db.now_s())
    return run_out(db.q1("SELECT * FROM quality_runs WHERE id=?", rid))


# ---------------- overview ----------------
def overview():
    start = dt.date.fromisoformat(db.get_setting("pilot_start", db.today().isoformat()))
    Q = db.q("""SELECT q.id, q.text, q.answer, q.topic, q.found, q.review, q.review_reason, q.review_note, q.reviewed_at, q.created_at,
                       q.provider, q.escalated, c.ref AS fix_ref
                FROM questions q LEFT JOIN chunks c ON c.id=q.fix_chunk_id""")
    titles = {c["ref"]: c["title"] for c in kb.active_chunks()}
    weeks = collections.OrderedDict((w, {"week": w, "asked": 0, "not_found": 0, "reviewed": 0, "correct": 0}) for w in (1, 2, 3, "live"))
    topics = {}
    reasons = collections.Counter()
    wrong = []
    for q in Q:
        w = weeks[analytics.week_of(q["created_at"], start)]
        w["asked"] += 1
        w["not_found"] += 0 if q["found"] else 1
        if not q["review"]:
            continue
        w["reviewed"] += 1
        ok = q["review"] == "correct"
        w["correct"] += 1 if ok else 0
        t = q["topic"] or "other"
        tp = topics.setdefault(t, {"topic": t, "title": titles.get(t, ""), "reviewed": 0, "correct": 0})
        tp["reviewed"] += 1
        tp["correct"] += 1 if ok else 0
        if not ok:
            reasons[q["review_reason"] or "unclassified"] += 1
            wrong.append({k: q[k] for k in ("id", "text", "answer", "topic", "review_reason", "review_note", "reviewed_at", "created_at", "fix_ref")})
    for w in weeks.values():
        w["accuracy"] = analytics.pct(w["correct"], w["reviewed"]) if w["reviewed"] else None
        w["gap_rate"] = analytics.pct(w["not_found"], w["asked"]) if w["asked"] else None
    reviewed = sum(w["reviewed"] for w in weeks.values())
    correct = sum(w["correct"] for w in weeks.values())
    fixed = sum(1 for x in wrong if x["fix_ref"])
    return {
        "accuracy": analytics.pct(correct, reviewed) if reviewed else None, "reviewed": reviewed, "correct": correct, "target": 90,
        "waiting": db.val("SELECT COUNT(*) FROM questions WHERE review IS NULL") or 0,
        "weeks": [w for w in weeks.values() if w["asked"]],
        "topics": sorted(topics.values(), key=lambda x: (x["correct"] / x["reviewed"], -x["reviewed"]))[:12],
        "reasons": [{"key": k, "label": REASONS.get(k, "Not classified yet"), "n": n} for k, n in reasons.most_common()],
        "wrong": sorted(wrong, key=lambda x: (bool(x["fix_ref"]), -x["id"])), "fixed": fixed,
        "regression": {"last": last_run("regression"), "history": history("regression"), "cases": len(regression_cases())},
        "ocr": {"benchmark": last_run("ocr"), "live": live_corrections()},
        "reason_options": [{"key": k, "label": v} for k, v in REASONS.items()],
    }
