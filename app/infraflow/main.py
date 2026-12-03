"""InfraFlow AI — HTTP API + static web app.  Run:  uvicorn infraflow.main:app --host 0.0.0.0 --port 8000"""
import asyncio
import base64
import binascii
import contextlib
import hashlib
import json
import re

from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.middleware import Middleware
from starlette.middleware.gzip import GZipMiddleware
from starlette.responses import FileResponse, JSONResponse, Response
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from . import ai, analytics, auth, config, db, embed, i18n, kb, lexicon, rules, seed, services
from .config import COMPANY, DEMO_MODE, STATIC_DIR, UPLOAD_DIR

MAX_BODY = 12 * 1024 * 1024


class HTTPError(Exception):
    def __init__(self, status, msg, **extra):
        super().__init__(msg)
        self.status, self.msg, self.extra = status, msg, extra


def ai_message(e: ai.AIError) -> str:
    return {"rate_limited": "The AI is busy or the usage limit was reached. Please try again in a moment.",
            "http_503": "The AI model is overloaded right now (Google side).",
            "offline": "No AI model is configured on the server.", "region": "The AI provider does not serve this server's region.",
            "unreachable": "The AI server could not be reached."}.get(e.code, "The AI is not available right now. Please try again.")


def api(*roles):
    """roles=() → public; ('any',) → any signed-in user; otherwise the allowed roles."""
    def deco(fn):
        async def handler(request):
            i18n.set_lang((request.headers.get("x-lang") or "en").lower()[:2])
            user = None
            h = request.headers.get("authorization", "")
            if h.startswith("Bearer "):
                user = auth.user_from_token(h[7:])
            if roles and not user:
                return JSONResponse({"error": "Please sign in again."}, 401)
            if roles and "any" not in roles and user["role"] not in roles:
                return JSONResponse({"error": "You don't have access to this."}, 403)
            if int(request.headers.get("content-length") or 0) > MAX_BODY:
                return JSONResponse({"error": "File too large (max 12 MB)."}, 413)
            try:
                out = await fn(request, user)
            except HTTPError as e:
                return JSONResponse({"error": e.msg, **e.extra}, e.status)
            except ai.AIError as e:
                return JSONResponse({"error": ai_message(e), "code": e.code}, 503)
            return out if isinstance(out, Response) else JSONResponse(out)
        return handler
    return deco


async def body(request) -> dict:
    try:
        b = await request.json()
        return b if isinstance(b, dict) else {}
    except (ValueError, UnicodeDecodeError):
        raise HTTPError(400, "Invalid request body.")


def pid(request, name="id") -> int:
    try:
        return int(request.path_params[name])
    except (KeyError, ValueError):
        raise HTTPError(404, "Not found.")


def must(row, msg="Not found."):
    if not row:
        raise HTTPError(404, msg)
    return row


# ======================= auth & config =======================
@api()
async def get_config(request, user):
    demo = []
    if DEMO_MODE:
        for key, label in seed.DEMO_LOGINS:
            u = db.q1("SELECT u.email,u.name,u.role,u.title,d.name AS department FROM users u LEFT JOIN departments d ON d.id=u.department_id WHERE email=?",
                      seed.EMAIL.format(key))
            if u:
                demo.append({**u, "label": label})
    st = ai.status()
    return {"company": COMPANY, "demo_mode": DEMO_MODE, "demo_password": config.DEMO_PASSWORD if DEMO_MODE else None,
            "demo_accounts": demo, "ai": {"active": st["active"], "label": st["label"]}, "version": config.VERSION}


@api()
async def login(request, user):
    b = await body(request)
    u = db.q1("SELECT id, pw_hash FROM users WHERE email=?", (b.get("email") or "").strip().lower())
    if not u or not auth.check_pw(b.get("password") or "", u["pw_hash"]):
        await asyncio.sleep(0.4)
        raise HTTPError(401, "Email or password is wrong.")
    db.audit(u["id"], "login", "user", u["id"])
    return {"token": auth.make_token(u["id"]), "user": auth.load_user(u["id"])}


@api("any")
async def me(request, user):
    b = {"approvals": db.val("SELECT COUNT(*) FROM approvals WHERE approver_id=? AND decision IS NULL", user["id"]) or 0,
         "answers": db.val("SELECT COUNT(*) FROM tickets WHERE user_id=? AND status='answered' AND seen=0", user["id"]) or 0,
         "decisions": db.val("SELECT COUNT(*) FROM reports WHERE user_id=? AND seen=0", user["id"]) or 0,
         "inbox": db.val("SELECT COUNT(*) FROM expenses WHERE user_id=? AND report_id IS NULL", user["id"]) or 0,
         "tickets": db.val("SELECT COUNT(*) FROM tickets WHERE status='open'") or 0 if user["role"] == "admin" else 0,
         "review": db.val("SELECT COUNT(*) FROM questions WHERE review IS NULL AND provider!='pilot'") or 0 if user["role"] == "admin" else 0}
    st = ai.status()
    return {"user": user, "badges": b, "ai": {"active": st["active"], "label": st["label"]}}


@api("any")
async def home(request, user):
    reports = [services.report_out(r, user) for r in db.q("SELECT * FROM reports WHERE user_id=? ORDER BY id DESC LIMIT 5", user["id"])]
    answers = db.q("SELECT id, subject, status, answered_at, seen FROM tickets WHERE user_id=? ORDER BY id DESC LIMIT 4", user["id"])
    recent = db.q("SELECT id, text, found, created_at FROM questions WHERE user_id=? ORDER BY id DESC LIMIT 4", user["id"])
    pay = next((r for r in reports if r.get("payment_date") and not r.get("paid")), None)
    return {"reports": reports, "tickets": answers, "questions": recent, "next_payment": pay,
            "inbox": db.val("SELECT COUNT(*) FROM expenses WHERE user_id=? AND report_id IS NULL", user["id"]) or 0}


# ======================= ① Ask the policy =======================
def ask_prompt(question, chunks):
    ex = "\n\n".join(f"[{c['ref']}] {c['title']}\n{c['text']}" for c in chunks)
    return f"""You are InfraFlow AI, the admin assistant for {COMPANY} employees.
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

Employee question:
{question}"""


def source_list(chunks, answer, r):
    # "(§9)" and clause citations such as "(§9.1)" both cite §9; "§1" never matches inside "§13"
    cited = [c for c in chunks if re.search(re.escape(c["ref"]) + r"(?:\.\d+)?(?!\d)", answer or "")]
    use = cited or [c for c in chunks if "glossary" not in (c["title"] or "").lower()][:3]
    if r["glossary_hits"] and not any("glossary" in (c["title"] or "").lower() for c in use):
        use += [c for c in chunks if "glossary" in (c["title"] or "").lower()][:1]
    return [{"ref": c["ref"], "title": c["title"], "doc": c["doc_title"], "kind": c["kind"], "text": re.sub(r"^#+ .*\n+", "", c["text"])[:1800],
             "score": c.get("score", 0), "cited": c in cited} for c in use]


@api("any")
async def ask(request, user):
    b = await body(request)
    question = (b.get("question") or "").strip()[:1000]
    if not question:
        raise HTTPError(400, "Type a question first.")
    r = await run_in_threadpool(kb.retrieve, question)
    mode, provider, model, ms, warn = "extractive", "rules", "", 0, None
    text = None
    if ai.active() != "offline":
        try:
            text, provider, ms, model = await run_in_threadpool(ai.complete, ask_prompt(question, r["chunks"]), (), False, 700, user["id"])
            mode = "ai"
        except ai.AIError as e:
            warn = i18n.w(ai_message(e)) + " " + i18n.w("Showing the matching policy text instead.")
    if text is None:
        text = kb.extractive_answer(question, r) or kb.not_found()
    found = not kb.NOT_FOUND_RE.search(text)
    sources = source_list(r["chunks"], text, r) if found else []
    topic = r["topic"] if found and r["topic"] else ("gap" if not found else "other")
    qid = db.insert("questions", user_id=user["id"], department_id=user["department_id"], text=question, answer=text,
                    sources=json.dumps([{k: s[k] for k in ("ref", "title", "doc", "kind")} for s in sources], ensure_ascii=False),
                    topic=topic, found=1 if found else 0, provider=model or provider, latency_ms=ms, created_at=db.now_s())
    return {"id": qid, "answer": text, "found": found, "sources": sources, "mode": mode, "provider": f"{ai.PROVIDERS[provider]['name']} · {model}" if mode == "ai" else "Offline · policy quotes",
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
    return db.q("SELECT id,text,answer,found,csat,escalated,created_at FROM questions WHERE user_id=? ORDER BY id DESC LIMIT 40", user["id"])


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


# ======================= ② Receipts =======================
def save_image(data_url: str):
    m = re.match(r"data:image/(jpeg|jpg|png|webp);base64,(.+)", data_url or "", re.S)
    if not m:
        raise HTTPError(400, "Please upload a JPG, PNG or WebP image.")
    try:
        raw = base64.b64decode(m.group(2), validate=False)
    except (binascii.Error, ValueError):
        raise HTTPError(400, "Image could not be read.")
    if len(raw) > 8 * 1024 * 1024:
        raise HTTPError(413, "Image too large (max 8 MB).")
    h = hashlib.sha256(raw).hexdigest()
    ext = {"jpeg": "jpg", "jpg": "jpg", "png": "png", "webp": "webp"}[m.group(1)]
    name = f"{h[:32]}.{ext}"
    path = UPLOAD_DIR / name
    if not path.exists():
        path.write_bytes(raw)
    return name, h


OCR_PROMPT = """Read this receipt image (OCR). Return JSON only, with these keys:
{"merchant": string, "date": "YYYY-MM-DD", "time": "HH:MM", "used_date": "YYYY-MM-DD", "used_time": "HH:MM", "total": number (the final total, digits only), "currency": "KRW" | "USD" | "JPY" | other ISO code, "category": one of "Hotel","Taxi","Public Transport","Airfare","Meal","Client Entertainment","Other", "city": city where the expense happened (in English), "nights": integer (hotels only, else 0), "persons": integer (number of people if shown, else 1)}
Rules:
- date / time = the transaction (issue / payment) date and time printed on the receipt — the accounting date that matches the card statement.
- used_date / used_time = when the service was used: train / bus / flight tickets → travel (boarding) date and departure time;
  taxi → boarding time; hotel → check-out date; restaurant → meal date and time. If it is the same as the issue date, repeat it.
- city: for train / bus / flight tickets use the DESTINATION city; otherwise the city where it happened.
- Korean receipts: 발행일시 / 발권일 / 거래일시 = issue (transaction) time; 승차일 / 탑승일 = travel date; 출발 = departure;
  도착 = arrival (destination); 운임 / 합계 / 결제금액 = total. Japanese receipts: 合計 = total, ご利用日 = date of use.
- Use "Meal" for restaurant receipts — the employee decides if it was client entertainment.
- 24-hour times. If a value is not on the receipt, use null. Do not guess."""


@api()
async def samples(request, user):
    return [{"key": k, "label": v["label"], "url": f"/api/samples/{k}.jpg"} for k, v in seed.SAMPLES.items()]


async def sample_image(request):
    key = request.path_params["key"]
    if key not in seed.SAMPLES:
        return JSONResponse({"error": "Not found."}, 404)
    return FileResponse(config.SEED_DIR / "receipts" / f"{key}.jpg", headers={"Cache-Control": "public, max-age=86400"})


async def well_known(request):
    """Certificate validation files (put them in WELL_KNOWN_DIR/<kind>/ on the server)."""
    kind, name = request.path_params["kind"], request.path_params["name"]
    p = config.WELL_KNOWN_DIR / kind / name
    if kind not in ("pki-validation", "acme-challenge") or not re.match(r"^[A-Za-z0-9_.-]{1,128}$", name) or not p.is_file():
        return Response("Not found", 404, media_type="text/plain")
    return FileResponse(p, media_type="text/plain")


async def receipt_file(request):
    name = request.path_params["name"]
    if not re.match(r"^[a-f0-9]{32}\.(jpg|png|webp)$", name) or request.query_params.get("s") != auth.sign(name):
        return JSONResponse({"error": "Not found."}, 404)
    p = UPLOAD_DIR / name
    return FileResponse(p, headers={"Cache-Control": "private, max-age=86400"}) if p.exists() else JSONResponse({"error": "Not found."}, 404)


@api("any")
async def scan(request, user):
    b = await body(request)
    sample = b.get("sample") if b.get("sample") in seed.SAMPLES else None
    image = b.get("image")
    if sample and not image:
        image = ai.b64_of_file(config.SEED_DIR / "receipts" / f"{sample}.jpg")
    name, h = save_image(image)
    fields, source, warn, extra = None, "", None, {}
    if ai.active() != "offline":
        try:
            text, prov, ms, model = await run_in_threadpool(ai.complete, OCR_PROMPT, [image], True, 500, user["id"])
            raw = ai.parse_json(text)
            fields = rules.normalize(raw, db.today())
            extra = rules.used_on(raw, fields)
            source = f"AI OCR · {model} ({ms / 1000:.1f}s)"
        except ai.AIError as e:
            warn = ai_message(e)
    if not fields and sample:
        fields, source = rules.normalize(seed.SAMPLES[sample]["fields"], db.today()), "Pre-read sample (AI offline)"
        extra = dict(seed.SAMPLES[sample].get("extra", {}))
    if not fields:
        fields, source = rules.normalize({}, db.today()), "Manual entry (AI offline)"
    report = None
    if b.get("report_id"):
        report = db.q1("SELECT * FROM reports WHERE id=? AND user_id=?", int(b["report_id"]), user["id"])
    checks = rules.localize(services.compute_checks(fields, extra, user["id"], name, h, report))
    return {"fields": fields, "extra": extra, "source": source, "warning": warn, "receipt": name, "receipt_hash": h,
            "receipt_url": services.receipt_url(name), "checks": checks}


@api("any")
async def recheck(request, user):
    b = await body(request)
    f = rules.normalize(b.get("fields") or {}, db.today())
    report = db.q1("SELECT * FROM reports WHERE id=? AND user_id=?", int(b["report_id"]), user["id"]) if b.get("report_id") else None
    return {"fields": f, "checks": rules.localize(services.compute_checks(f, b.get("extra") or {}, user["id"], b.get("receipt"), b.get("receipt_hash"),
                                                                       report, exclude_id=b.get("expense_id")))}


def editable_report(rid, user):
    r = must(db.q1("SELECT * FROM reports WHERE id=? AND user_id=?", rid, user["id"]), "Report not found.")
    if r["status"] not in ("draft", "returned"):
        raise HTTPError(409, "This report is already submitted.")
    return r


@api("any")
async def create_expense(request, user):
    b = await body(request)
    report = editable_report(int(b["report_id"]), user) if b.get("report_id") else None
    receipt = b.get("receipt") if re.match(r"^[a-f0-9]{32}\.(jpg|png|webp)$", b.get("receipt") or "") else None
    eid = services.save_expense(user, b.get("fields") or {}, b.get("extra") or {}, receipt=receipt, receipt_hash=b.get("receipt_hash"),
                                source=(b.get("source") or "Manual entry")[:80], report=report, csat=None)
    db.audit(user["id"], "create", "expense", eid)
    return services.expense_out(db.q1("SELECT * FROM expenses WHERE id=?", eid))


@api("any")
async def list_expenses(request, user):
    rows = db.q("SELECT * FROM expenses WHERE user_id=? AND report_id IS NULL ORDER BY id DESC", user["id"])
    return [services.expense_out(e) for e in rows]


def my_expense(eid, user):
    e = must(db.q1("SELECT * FROM expenses WHERE id=? AND user_id=?", eid, user["id"]))
    if e["report_id"]:
        editable_report(e["report_id"], user)
    return e


@api("any")
async def update_expense(request, user):
    e = my_expense(pid(request), user)
    b = await body(request)
    cols = {}
    if "fields" in b:
        f = rules.normalize(b["fields"], db.today())
        cols.update(merchant=f["merchant"], date=f["date"], time=f["time"], amount=f["total"], currency=f["currency"],
                    amount_krw=rules.to_krw(f["total"], f["currency"]) or 0, category=f["category"], city=f["city"], nights=f["nights"], persons=f["persons"])
    if "extra" in b:
        cols["extra"] = json.dumps(b["extra"] or {}, ensure_ascii=False)
    if "report_id" in b:
        cols["report_id"] = editable_report(int(b["report_id"]), user)["id"] if b["report_id"] else None
    db.update("expenses", e["id"], **cols)
    services.recheck_expense(e["id"])
    return services.expense_out(db.q1("SELECT * FROM expenses WHERE id=?", e["id"]))


@api("any")
async def delete_expense(request, user):
    e = my_expense(pid(request), user)
    db.ex("DELETE FROM expenses WHERE id=?", e["id"])
    return {"ok": True}


@api("any")
async def expense_csat(request, user):
    b = await body(request)
    if b.get("csat") not in ("sat", "neu", "unsat"):
        raise HTTPError(400, "Invalid rating.")
    db.ex("UPDATE checks_log SET csat=? WHERE expense_id=? AND user_id=?", b["csat"], pid(request), user["id"])
    return {"ok": True}


# ======================= ③ Reports & approvals =======================
REPORT_FIELDS = ("title", "purpose", "destination", "start_date", "end_date", "cost_center", "preapproval")


def clean_report_fields(b):
    out = {k: str(b[k]).strip()[:200] for k in REPORT_FIELDS if k in b and b[k] is not None}
    for k in ("start_date", "end_date"):
        if k in out and out[k] and not rules.parse_date(out[k]):
            raise HTTPError(400, f"Invalid {k.replace('_', ' ')}.")
    if "overseas" in b:
        out["overseas"] = 1 if b["overseas"] else 0
    if "meals_provided" in b:
        out["meals_provided"] = max(0, int(b["meals_provided"] or 0))
    if "cost_center" in out:
        out["cost_center"] = out["cost_center"].upper()
    if "preapproval" in out:
        out["preapproval"] = out["preapproval"].upper()
    return out


@api("any")
async def list_reports(request, user):
    return [services.report_out(r, user) for r in db.q("SELECT * FROM reports WHERE user_id=? ORDER BY id DESC", user["id"])]


@api("any")
async def create_report(request, user):
    b = clean_report_fields(await body(request))
    b.setdefault("cost_center", user["cost_center"] or "")
    rid = db.insert("reports", code=services.next_code(), user_id=user["id"], department_id=user["department_id"], status="draft",
                    created_at=db.now_s(), **b)
    db.audit(user["id"], "create", "report", rid)
    return services.report_out(db.q1("SELECT * FROM reports WHERE id=?", rid), user, full=True)


@api("any")
async def get_report(request, user):
    r = must(db.q1("SELECT * FROM reports WHERE id=?", pid(request)))
    if not services.can_view(r, user):
        raise HTTPError(403, "You don't have access to this report.")
    if r["user_id"] == user["id"] and not r["seen"]:
        db.update("reports", r["id"], seen=1)
    return services.report_out(r, user, full=True)


@api("any")
async def update_report(request, user):
    r = editable_report(pid(request), user)
    db.update("reports", r["id"], **clean_report_fields(await body(request)))
    for e in db.q("SELECT id FROM expenses WHERE report_id=?", r["id"]):
        services.recheck_expense(e["id"])
    return services.report_out(db.q1("SELECT * FROM reports WHERE id=?", r["id"]), user, full=True)


@api("any")
async def delete_report(request, user):
    r = must(db.q1("SELECT * FROM reports WHERE id=? AND user_id=?", pid(request), user["id"]))
    if r["status"] != "draft":
        raise HTTPError(409, "Only drafts can be deleted.")
    db.ex("UPDATE expenses SET report_id=NULL WHERE report_id=?", r["id"])
    db.ex("DELETE FROM reports WHERE id=?", r["id"])
    return {"ok": True}


@api("any")
async def submit_report(request, user):
    r = editable_report(pid(request), user)
    b = await body(request)
    note = (b.get("note") or "").strip()[:1000]
    for e in db.q("SELECT id FROM expenses WHERE report_id=?", r["id"]):
        services.recheck_expense(e["id"])
    pre = services.precheck(r)
    if pre["errors"] and len(note) < 5:
        raise HTTPError(422, f"{pre['errors']} error(s) found. Fix them, or explain in a note to your approver.", precheck=pre)
    await run_in_threadpool(services.submit, r, user, note)
    db.audit(user["id"], "submit", "report", r["id"])
    return services.report_out(db.q1("SELECT * FROM reports WHERE id=?", r["id"]), user, full=True)


@api("any")
async def list_approvals(request, user):
    status = request.query_params.get("status", "pending")
    cond = "a.decision IS NULL" if status == "pending" else "a.decision IS NOT NULL"
    rows = db.q(f"""SELECT a.id AS approval_id, a.step, a.label, a.decision, a.comment, a.created_at AS waiting_since, a.decided_at,
                           r.id, r.code, r.title, r.destination, r.start_date, r.end_date, r.overseas, r.total_krw, r.ai_rec, r.ai_summary,
                           r.ai_feedback, r.ai_checks, r.note, r.status, u.name AS employee, d.name AS department
                    FROM approvals a JOIN reports r ON r.id=a.report_id JOIN users u ON u.id=r.user_id
                    LEFT JOIN departments d ON d.id=r.department_id
                    WHERE a.approver_id=? AND {cond} ORDER BY a.id {'ASC' if status == 'pending' else 'DESC'} LIMIT 60""", user["id"])
    for x in rows:
        raw = db.jload(x.pop("ai_checks"), {})
        pre = rules.localize_pre(raw)
        x["errors"], x["warnings"], x["chain"] = pre.get("errors", 0), pre.get("warnings", 0), pre.get("chain", [])
        x["flags"] = [i for i in pre.get("items", []) if i["sev"] in ("error", "warn")][:4]
        if raw:
            x["ai_summary"] = services.summary_for(x, raw, x["employee"])
        x["waiting_days"] = services.overdue(x["waiting_since"]) if x["decision"] is None else None
        x["overdue"] = (x["waiting_days"] or 0) > 3
    return rows


@api("any")
async def decide(request, user):
    a = must(db.q1("SELECT * FROM approvals WHERE id=? AND approver_id=?", pid(request), user["id"]))
    if a["decision"]:
        raise HTTPError(409, "Already decided.")
    b = await body(request)
    d = b.get("decision")
    if d not in ("approve", "return", "reject"):
        raise HTTPError(400, "Invalid decision.")
    comment = (b.get("comment") or "").strip()[:1000]
    if d != "approve" and len(comment) < 3:
        raise HTTPError(400, "Please tell the employee why.")
    services.decide(a, user, d, comment)
    db.audit(user["id"], d, "report", a["report_id"], comment)
    return services.report_out(db.q1("SELECT * FROM reports WHERE id=?", a["report_id"]), user, full=True)


@api("any")
async def report_feedback(request, user):
    r = must(db.q1("SELECT * FROM reports WHERE id=?", pid(request)))
    if not db.q1("SELECT id FROM approvals WHERE report_id=? AND approver_id=?", r["id"], user["id"]):
        raise HTTPError(403, "Only approvers can rate the recommendation.")
    v = (await body(request)).get("value")
    db.update("reports", r["id"], ai_feedback=1 if v == 1 else -1 if v == -1 else None)
    return {"ok": True}


# ======================= ④ Admin desk: tickets, FAQ, knowledge base, quality =======================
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

Question: {t['subject']}
Employee note: {t['detail'] or '-'}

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
    return ticket_out(db.q1("SELECT * FROM tickets WHERE id=?", t["id"]))


@api("any")
async def close_ticket(request, user):
    t = visible_ticket(pid(request), user)
    db.update("tickets", t["id"], status="closed")
    return {"ok": True}


@api("admin", "executive")
async def kb_docs(request, user):
    return db.q("SELECT d.*, u.name AS uploaded_by_name FROM documents d LEFT JOIN users u ON u.id=d.uploaded_by ORDER BY d.kind!='policy', d.id")


@api("admin", "executive")
async def kb_doc(request, user):
    d = must(db.q1("SELECT * FROM documents WHERE id=?", pid(request)))
    d["chunks_list"] = db.q("SELECT id, ref, title, text FROM chunks WHERE doc_id=? ORDER BY ord", d["id"])
    if d["kind"] == "policy" and d["filename"] in kb.BASIS_FILES:     # the demo documents come with their sources
        bmap = kb.basis()["map"]
        for c in d["chunks_list"]:
            c["basis"] = bmap.get(c["ref"], "")
    return d


@api("admin", "executive")
async def kb_basis(request, user):
    b = kb.basis()
    return {"sections": [{"ref": k, "title": b["titles"].get(k, ""), "text": v} for k, v in b["map"].items()]}


@api("admin")
async def kb_upload(request, user):
    b = await body(request)
    filename = re.sub(r"[^\w.\- ]", "_", (b.get("filename") or "document.txt"))[:120]
    if not re.search(r"\.(md|txt|pdf|docx)$", filename, re.I):
        raise HTTPError(400, "Supported files: .md, .txt, .pdf, .docx")
    try:
        data = base64.b64decode(b.get("data") or "")
    except (binascii.Error, ValueError):
        raise HTTPError(400, "File could not be read.")
    if len(data) > 8 * 1024 * 1024:
        raise HTTPError(413, "File too large (max 8 MB).")
    try:
        text = await run_in_threadpool(kb.extract_text, filename, data)
        did = kb.add_document((b.get("title") or filename.rsplit(".", 1)[0]).strip()[:160], filename, "upload", text, user["id"])
    except Exception as e:  # noqa: BLE001 — any parser error becomes a readable message
        raise HTTPError(400, f"Could not read this file: {str(e)[:120]}")
    db.audit(user["id"], "upload", "document", did, filename)
    return db.q1("SELECT * FROM documents WHERE id=?", did)


@api("admin")
async def kb_update(request, user):
    d = must(db.q1("SELECT * FROM documents WHERE id=?", pid(request)))
    b = await body(request)
    cols = {}
    if b.get("status") in ("active", "inactive"):
        cols["status"] = b["status"]
    if b.get("title"):
        cols["title"] = str(b["title"]).strip()[:160]
    db.update("documents", d["id"], updated_at=db.now_s(), **cols)
    db.audit(user["id"], "update", "document", d["id"], cols)
    return db.q1("SELECT * FROM documents WHERE id=?", d["id"])


@api("admin")
async def kb_delete(request, user):
    d = must(db.q1("SELECT * FROM documents WHERE id=?", pid(request)))
    db.ex("DELETE FROM documents WHERE id=?", d["id"])
    db.audit(user["id"], "delete", "document", d["id"], d["title"])
    return {"ok": True}


@api("admin")
async def kb_delete_chunk(request, user):
    c = must(db.q1("SELECT c.*, d.kind FROM chunks c JOIN documents d ON d.id=c.doc_id WHERE c.id=?", pid(request)))
    db.ex("DELETE FROM chunks WHERE id=?", c["id"])
    db.ex("UPDATE tickets SET faq_chunk_id=NULL WHERE faq_chunk_id=?", c["id"])
    db.ex("UPDATE documents SET chunks=(SELECT COUNT(*) FROM chunks WHERE doc_id=?) WHERE id=?", c["doc_id"], c["doc_id"])
    return {"ok": True}


@api("admin", "executive")
async def kb_search(request, user):
    b = await body(request)
    r = await run_in_threadpool(kb.retrieve, (b.get("q") or "").strip())
    return {"tokens": r["tokens"], "fallback": r["fallback"], "topic": r["topic"], "mode": r["mode"],
            "translated": r["translated"],
            "glossary": [{"term": g["term"], "matched": g["matched"]} for g in r["glossary_hits"]],
            "chunks": [{"ref": c["ref"], "title": c["title"], "doc": c["doc_title"], "kind": c["kind"], "score": c.get("score", 0),
                        "similarity": c.get("similarity"), "via": c.get("via", []), "matched": c.get("matched", []), "text": c["text"][:1500]}
                       for c in r["chunks"]]}


@api("admin", "executive")
async def kb_status(request, user):
    chunks = kb.active_chunks()
    return {"sections": len(chunks), "documents": db.val("SELECT COUNT(*) FROM documents WHERE status='active'") or 0,
            "chars": sum(len(c["text"] or "") for c in chunks), "terms": len(lexicon.TERMS), "semantic": embed.status(chunks)}


@api("admin")
async def kb_reindex(request, user):
    chunks = kb.active_chunks()
    if not embed.provider():
        raise HTTPError(400, "No embedding model is configured on the server.")
    try:
        n = await run_in_threadpool(embed.index, chunks)
    except embed.EmbedError as e:
        raise HTTPError(502, f"The embedding model did not respond ({str(e)[:120]}).")
    db.audit(user["id"], "update", "settings", None, f"semantic index: {n} sections embedded")
    return embed.status(chunks)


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


# ======================= ⑤ Insights =======================
@api("admin", "executive", "manager")
async def insights(request, user):
    return analytics.compute()


LANG_NAME = {"en": "English", "ko": "Korean", "zh": "Simplified Chinese"}


@api("admin", "executive")
async def insights_ai(request, user):
    d = analytics.compute()
    data = {"departments": [{k: x[k] for k in ("name", "users", "questions", "resolved_pct", "gaps", "csat")} |
                            {"top_topics": sorted(((t, n) for t, n in x["topics"].items() if t != "gap"), key=lambda z: -z[1])[:3]} for x in d["departments"]],
            "unanswered": [{k: g[k] for k in ("question", "count", "departments", "status")} for g in d["gaps"]],
            "receipt_issues": {i["label"]: i["count"] for i in d["issues"]}, "kpis": d["kpis"], "approvals": d["approvals"]}
    if ai.active() == "offline":
        top = d["departments"][0] if d["departments"] else None
        gap = d["gaps"][0] if d["gaps"] else None
        iss = d["issues"][0] if d["issues"] else None
        L = {"gap": {"en": "1. Answer \"{q}\" in the FAQ ({n}× unanswered, {d}).", "ko": "1. FAQ에 \"{q}\" 답변을 추가하세요 ({n}회 미답변, {d}).",
                     "zh": "1. 在 FAQ 中回答“{q}”（{n} 次未能回答，{d}）。"},
             "iss": {"en": "2. Brief employees on \"{l}\" — the most common receipt issue ({n}× caught before Finance).",
                     "ko": "2. 가장 흔한 영수증 문제 \"{l}\"에 대해 직원들에게 안내하세요 (재무팀 전에 {n}회 발견).",
                     "zh": "2. 向员工说明“{l}”——这是最常见的收据问题（在财务审核前发现 {n} 次）。"},
             "top": {"en": "3. {name} asks the most questions ({n}); show them the glossary and top answers.",
                     "ko": "3. {name}에서 질문이 가장 많습니다 ({n}건). 용어집과 자주 묻는 답변을 공유하세요.",
                     "zh": "3. {name}提问最多（{n} 个），请向他们介绍术语表和常见回答。"},
             "next": {"en": "Next department to onboard: {d} — the heaviest question load.", "ko": "다음 도입 부서: {d} — 질문 부담이 가장 큽니다.",
                      "zh": "下一个上线的部门：{d}——提问负担最重。"},
             "exec": {"en": "For executives: CSAT {c}%, accuracy {a}%, repeat questions to Admin −{r}%.", "ko": "경영진 요약: 만족도 {c}%, 정확도 {a}%, 관리부서 반복 문의 −{r}%.",
                      "zh": "给管理层：满意度 {c}%，准确率 {a}%，行政部门重复提问 −{r}%。"}}
        lines = []
        if gap:
            lines.append(i18n.fmt(L["gap"], q=gap["question"], n=gap["count"], d=i18n.join([i18n.w(x) for x in gap["departments"]])))
        if iss:
            lines.append(i18n.fmt(L["iss"], l=i18n.w(iss["label"]), n=iss["count"]))
        if top:
            lines.append(i18n.fmt(L["top"], name=i18n.w(top["name"]), n=top["questions"]))
        lines.append(i18n.fmt(L["next"], d=i18n.dept(d["first_department"])))
        lines.append(i18n.fmt(L["exec"], c=d["kpis"]["csat"], a=d["kpis"]["accuracy"], r=d["kpis"]["tally_reduction"]))
        return {"text": "\n".join(lines), "mode": "rules"}
    prompt = f"""You are an analyst helping the Admin and Finance team of {COMPANY}, using data from InfraFlow AI.
Write exactly 3 numbered recommendations. Each is 2 short sentences: (1) the action — add a policy rule or FAQ, train a department, or change a process — naming the policy section and the department; (2) why, quoting numbers from the data.
Then one line starting with "Next department to onboard:" naming one department and why, in one sentence.
Then one line starting with "For executives:" summarizing the result in one sentence.
Use only the data below. No headings, under 170 words. Write in {LANG_NAME[i18n.lang()]} (keep the two line prefixes translated naturally).

Data (JSON):
{json.dumps(data, ensure_ascii=False, default=str)}"""
    text, prov, _, model = await run_in_threadpool(ai.complete, prompt, (), False, 600, user["id"])
    return {"text": text, "mode": model}


@api("admin")
async def set_tally(request, user):
    b = await body(request)
    t = {k: max(0, int(b.get(k) or 0)) for k in ("base", "w1", "w2", "w3")}
    db.set_setting("tally", t)
    return t


# ======================= ⑥ Settings =======================
@api("admin", "executive")
async def admin_ai(request, user):
    return {**ai.status(), "limits": {"user_hourly": config.AI_USER_HOURLY_LIMIT, "daily": config.AI_DAILY_LIMIT}, "demo_mode": DEMO_MODE}


@api("admin")
async def admin_ai_set(request, user):
    p = (await body(request)).get("provider")
    if p not in ("auto", "offline", *ai.PROVIDERS):
        raise HTTPError(400, "Unknown provider.")
    if p in ai.PROVIDERS and not ai.configured(p):
        raise HTTPError(400, "This provider is not configured in the server's .env file.")
    db.set_setting("ai_provider", None if p == "auto" else p)
    db.audit(user["id"], "ai_provider", "settings", None, p)
    return ai.status()


@api("admin")
async def admin_ai_test(request, user):
    p = (await body(request)).get("provider") or ai.active()
    return await run_in_threadpool(ai.test, p)


@api("admin", "executive")
async def admin_users(request, user):
    return db.q("""SELECT u.id,u.name,u.email,u.role,u.title,u.pilot,d.name AS department FROM users u
                   LEFT JOIN departments d ON d.id=u.department_id ORDER BY d.id, u.role, u.name""")


@api("admin")
async def admin_add_user(request, user):
    b = await body(request)
    email, name = (b.get("email") or "").strip().lower(), (b.get("name") or "").strip()
    if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email) or len(name) < 2:
        raise HTTPError(400, "Name and a valid email are required.")
    if b.get("role") not in auth.ROLES:
        raise HTTPError(400, "Unknown role.")
    if len(b.get("password") or "") < 8:
        raise HTTPError(400, "Password must be at least 8 characters.")
    if db.q1("SELECT id FROM users WHERE email=?", email):
        raise HTTPError(409, "A user with this email already exists.")
    d = must(db.q1("SELECT id FROM departments WHERE id=?", int(b.get("department_id") or 0)), "Choose a department.")
    uid = db.insert("users", email=email, name=name, role=b["role"], department_id=d["id"], title=(b.get("title") or "").strip()[:120],
                    pw_hash=auth.hash_pw(b["password"]), pilot=1 if b.get("pilot") else 0, created_at=db.now_s())
    db.audit(user["id"], "create", "user", uid, email)
    return auth.load_user(uid)


@api("admin", "executive")
async def admin_departments(request, user):
    return db.q("""SELECT d.*, m.name AS manager, h.name AS head FROM departments d
                   LEFT JOIN users m ON m.id=d.manager_id LEFT JOIN users h ON h.id=d.head_id ORDER BY d.id""")


@api("admin")
async def admin_add_department(request, user):
    b = await body(request)
    name, cc = (b.get("name") or "").strip()[:80], (b.get("cost_center") or "").strip().upper()
    if len(name) < 2 or not re.match(r"^CC-\d{4}$", cc):
        raise HTTPError(400, "Name and a Cost Center Code (CC-1234) are required.")
    if db.q1("SELECT id FROM departments WHERE name=?", name):
        raise HTTPError(409, "Department exists.")
    did = db.insert("departments", name=name, cost_center=cc, pilot=1)
    return db.q1("SELECT * FROM departments WHERE id=?", did)


@api("admin")
async def admin_update_department(request, user):
    d = must(db.q1("SELECT * FROM departments WHERE id=?", pid(request)))
    b = await body(request)
    cols = {}
    for k in ("manager_id", "head_id"):
        if k in b:
            cols[k] = int(b[k]) if b[k] else None
            if cols[k] and not db.q1("SELECT id FROM users WHERE id=?", cols[k]):
                raise HTTPError(400, "Unknown user.")
    if b.get("cost_center"):
        if not re.match(r"^CC-\d{4}$", b["cost_center"].strip().upper()):
            raise HTTPError(400, "Cost Center Code must look like CC-1234.")
        cols["cost_center"] = b["cost_center"].strip().upper()
    db.update("departments", d["id"], **cols)
    db.audit(user["id"], "update", "department", d["id"], cols)
    return {"ok": True}


@api("admin", "executive")
async def admin_audit(request, user):
    return db.q("""SELECT a.*, u.name AS user FROM audit a LEFT JOIN users u ON u.id=a.user_id ORDER BY a.id DESC LIMIT 80""")


@api("admin")
async def admin_reset(request, user):
    if not DEMO_MODE:
        raise HTTPError(403, "Reset is only available in demo mode.")
    await run_in_threadpool(seed.reset)
    return {"ok": True}


async def health(request):
    return JSONResponse({"ok": True, "version": config.VERSION, "ai": ai.active()})


# ======================= app =======================
R = lambda path, fn, methods=("GET",): Route(path, fn, methods=list(methods))
routes = [
    R("/api/health", health), R("/api/config", get_config), R("/api/auth/login", login, ["POST"]), R("/api/me", me), R("/api/home", home),
    R("/api/ask", ask, ["POST"]), R("/api/ask/suggestions", suggestions), R("/api/questions", my_questions),
    R("/api/questions/{id}/csat", question_csat, ["POST"]), R("/api/questions/{id}/escalate", question_escalate, ["POST"]),
    R("/api/questions/{id}/review", review_question, ["POST"]),
    R("/api/samples", samples), R("/api/samples/{key}.jpg", sample_image), R("/api/files/{name}", receipt_file),
    R("/api/receipts/scan", scan, ["POST"]), R("/api/receipts/check", recheck, ["POST"]),
    R("/api/expenses", list_expenses), R("/api/expenses", create_expense, ["POST"]),
    R("/api/expenses/{id}", update_expense, ["PATCH"]), R("/api/expenses/{id}", delete_expense, ["DELETE"]),
    R("/api/expenses/{id}/csat", expense_csat, ["POST"]),
    R("/api/reports", list_reports), R("/api/reports", create_report, ["POST"]), R("/api/reports/{id}", get_report),
    R("/api/reports/{id}", update_report, ["PATCH"]), R("/api/reports/{id}", delete_report, ["DELETE"]),
    R("/api/reports/{id}/submit", submit_report, ["POST"]), R("/api/reports/{id}/feedback", report_feedback, ["POST"]),
    R("/api/approvals", list_approvals), R("/api/approvals/{id}/decide", decide, ["POST"]),
    R("/api/tickets", list_tickets), R("/api/tickets", create_ticket, ["POST"]), R("/api/tickets/{id}", get_ticket),
    R("/api/tickets/{id}/draft", draft_ticket, ["POST"]), R("/api/tickets/{id}/answer", answer_ticket, ["POST"]),
    R("/api/tickets/{id}/close", close_ticket, ["POST"]),
    R("/api/kb/docs", kb_docs), R("/api/kb/docs", kb_upload, ["POST"]), R("/api/kb/docs/{id}", kb_doc),
    R("/api/kb/docs/{id}", kb_update, ["PATCH"]), R("/api/kb/docs/{id}", kb_delete, ["DELETE"]),
    R("/api/kb/chunks/{id}", kb_delete_chunk, ["DELETE"]), R("/api/kb/search", kb_search, ["POST"]),
    R("/api/kb/status", kb_status), R("/api/kb/reindex", kb_reindex, ["POST"]), R("/api/kb/basis", kb_basis),
    R("/api/review", review_queue), R("/api/insights", insights), R("/api/insights/ai", insights_ai, ["POST"]),
    R("/api/insights/tally", set_tally, ["PUT"]),
    R("/api/admin/ai", admin_ai), R("/api/admin/ai", admin_ai_set, ["PUT"]), R("/api/admin/ai/test", admin_ai_test, ["POST"]),
    R("/api/admin/users", admin_users), R("/api/admin/users", admin_add_user, ["POST"]),
    R("/api/admin/departments", admin_departments), R("/api/admin/departments", admin_add_department, ["POST"]),
    R("/api/admin/departments/{id}", admin_update_department, ["PATCH"]), R("/api/admin/audit", admin_audit), R("/api/admin/reset", admin_reset, ["POST"]),
]


async def not_found(request):
    return JSONResponse({"error": "Not found."}, 404)


routes.append(Route("/.well-known/{kind}/{name}", well_known, methods=["GET", "HEAD"]))
routes.append(Route("/api/{rest:path}", not_found, methods=["GET", "POST", "PUT", "PATCH", "DELETE"]))
if STATIC_DIR.exists():
    routes.append(Mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="web"))


class SecurityHeaders:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        path = scope.get("path", "")

        async def send_wrap(msg):
            if msg["type"] == "http.response.start":
                h = msg.setdefault("headers", [])
                h += [(b"x-content-type-options", b"nosniff"), (b"referrer-policy", b"same-origin"), (b"x-frame-options", b"SAMEORIGIN"),
                      (b"content-security-policy", b"default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; "
                                                   b"script-src 'self'; connect-src 'self'; frame-ancestors 'self'")]
                if path in ("/", "/index.html"):
                    h.append((b"cache-control", b"no-cache"))
            await send(msg)
        await self.app(scope, receive, send_wrap)


@contextlib.asynccontextmanager
async def lifespan(app):
    import logging
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    db.init()
    db.set_setting("company", COMPANY)
    if config.SEED_DEMO:
        seed.seed_if_empty()
    if config.ADMIN_EMAIL and config.ADMIN_PASSWORD and not db.q1("SELECT id FROM users WHERE email=?", config.ADMIN_EMAIL):
        d = db.q1("SELECT id FROM departments ORDER BY id LIMIT 1") or {"id": db.insert("departments", name="Administration", cost_center="CC-9001", pilot=0)}
        db.insert("users", email=config.ADMIN_EMAIL, name="Administrator", role="admin", department_id=d["id"], title="Administrator",
                  pw_hash=auth.hash_pw(config.ADMIN_PASSWORD), pilot=0, created_at=db.now_s())
    yield


app = Starlette(routes=routes, lifespan=lifespan, middleware=[Middleware(GZipMiddleware, minimum_size=800), Middleware(SecurityHeaders)])
