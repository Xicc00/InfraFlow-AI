"""Demo data: a fictional company, 4 pilot departments and the simulated 3-week pilot used in the deck
(61 questions, CSAT 71% → 83% → 93%, accuracy 46/50, Admin tally 22 → 10). Everything is fictional."""
import datetime as dt
import json

from . import auth, config, db, finance, fx, holidays, i18n, kb, limits, notify, quality, rules, services, trips
from .config import DEMO_PASSWORD, SEED_DIR

SAMPLES = {
    "hotel_tokyo": {"label": "Tokyo hotel", "fields": {"merchant": "Hotel Sakura Shinjuku", "date": "2026-11-28", "time": "10:12", "total": 79400,
                    "currency": "JPY", "category": "Hotel", "city": "Tokyo", "nights": 2, "persons": 1}},
    "taxi_seoul": {"label": "Late taxi", "fields": {"merchant": "Seoul private taxi", "date": "2026-11-28", "time": "23:12", "total": 38500,
                   "currency": "KRW", "category": "Taxi", "city": "Seoul", "nights": 0, "persons": 1}},
    "ktx_ticket": {"label": "KTX ticket", "fields": {"merchant": "KORAIL KTX 103", "date": "2026-11-29", "time": "21:05", "total": 23700,
                   "currency": "KRW", "category": "Public Transport", "city": "Daejeon", "nights": 0, "persons": 1},
                   "extra": {"usedDate": "2026-11-30", "usedTime": "07:30"}},
    "dinner_seoul": {"label": "Client dinner", "fields": {"merchant": "Hanok Table", "date": "2026-11-24", "time": "19:48", "total": 236000,
                     "currency": "KRW", "category": "Meal", "city": "Seoul", "nights": 0, "persons": 4}},
}

DEPTS = [("Sales", "CC-1102", 1), ("Marketing", "CC-3107", 1), ("IT", "CC-2041", 1), ("Operations", "CC-4420", 1), ("Finance & General Affairs", "CC-9001", 0)]
# A cross-department project with its own budget: a report charged to it is co-signed by the project owner (§11)
DEMO_COST_CENTERS = {"CC-7310": ("Smart Factory project", "dohyun", "IT")}
DEMO_BUDGETS = {"CC-1102": 8_000_000, "CC-3107": 6_000_000, "CC-2041": 12_000_000, "CC-4420": 5_000_000, "CC-9001": 3_000_000, "CC-7310": 20_000_000}
USERS = [  # email, name, role, department, title, pilot
    ("minji", "Kim Minji", "employee", "Marketing", "Marketing Specialist", 1),
    ("yuna", "Seo Yuna", "employee", "Marketing", "Brand Manager", 1),
    ("sora", "Park Sora", "employee", "Sales", "Account Executive", 1),
    ("jihun", "Oh Jihun", "employee", "Sales", "Key Account Manager", 1),
    ("daeho", "Lee Daeho", "employee", "IT", "Systems Engineer", 1),
    ("minseok", "Kang Minseok", "employee", "IT", "Software Developer", 1),
    ("taemin", "Jung Taemin", "employee", "Operations", "Logistics Coordinator", 1),
    ("hyejin", "Moon Hyejin", "employee", "Operations", "Operations Analyst", 1),
    ("jiwoo", "Choi Jiwoo", "manager", "Marketing", "Marketing Team Lead", 0),
    ("jisoo", "Baek Jisoo", "manager", "Sales", "Sales Team Lead", 0),
    ("hyunwoo", "Ryu Hyunwoo", "manager", "IT", "IT Team Lead", 0),
    ("eunji", "Shin Eunji", "manager", "Operations", "Operations Team Lead", 0),
    ("seojun", "Han Seojun", "manager", "Sales", "Head of Sales & Marketing (Department Head)", 0),
    ("dohyun", "Kwon Dohyun", "manager", "IT", "Head of IT & Operations (Department Head)", 0),
    ("soyeon", "Lim Soyeon", "admin", "Finance & General Affairs", "Finance & GA Help Desk (Admin)", 0),
    ("hana", "Yoon Hana", "executive", "Finance & General Affairs", "CFO · Finance Director", 0),
    ("jaewon", "Bae Jaewon", "it", "IT", "IT Administrator (systems & integrations)", 0),
]
DEMO_LOGINS = [("minji", "Employee"), ("jiwoo", "Manager · approver"), ("soyeon", "Admin desk"), ("hana", "Executive"), ("seojun", "Department Head"),
               ("jaewon", "IT admin")]
EMAIL = "{}@infraflow.demo"

# ---- the simulated pilot (identical generator to the static demo, so the numbers match the deck) ----
SIM_Q_T = [
    ("What is the hotel limit in Seoul?", "Sales", "5", 4), ("Can I book a more expensive hotel if the conference hotel is full?", "Sales", "5", 3),
    ("Can I take a taxi to the airport early in the morning?", "Sales", "7", 4), ("Do I need pre-approval for a trip to Busan?", "Sales", "2", 3),
    ("How much is the per diem overseas?", "Sales", "6", 2), ("What is the limit per person for a client dinner?", "Sales", "8", 2),
    ("Can I fly business class to New York?", "Sales", "4", 1), ("Is travel insurance covered by the company?", "Sales", "", 1),
    ("What is the hotel cap for Tokyo?", "Marketing", "5", 4), ("What is a cost center code? My team calls it a budget code.", "Marketing", "22", 6),
    ("How many days do I have to submit my expense report?", "Marketing", "10", 4), ("How early must I request approval for an overseas trip?", "Marketing", "2", 2),
    ("Can alcohol be included at a client dinner?", "Marketing", "8", 1), ("Are visa fees reimbursable?", "Marketing", "", 2),
    ("Do I need a receipt for a 25,000 won taxi?", "IT", "9", 4), ("Where do I find my project code for the expense report?", "IT", "22", 3),
    ("When will I get my money back?", "IT", "12", 3), ("Can I expense mobile data roaming abroad?", "IT", "", 2),
    ("I lost my hotel receipt. What should I do?", "Operations", "9", 4), ("Is the KTX fare reimbursed?", "Operations", "7", 3),
    ("How much is reimbursed for using my own car?", "Operations", "7", 2), ("Is laundry covered on a 7-day trip?", "Operations", "", 1),
]
SIM_R_T = {1: [["TAXI_REASON"], ["ENT_ATTENDEES"], ["HOTEL_CAP"], ["ENT_ATTENDEES", "ENT_PER_PERSON"], ["MEAL_PER_DIEM"], []],
           2: [["TAXI_REASON"], ["ENT_ATTENDEES"], ["HOTEL_CAP"], ["TAXI_REASON"], ["ENT_ATTENDEES", "ENT_PER_PERSON"], ["LATE"], [], [], []],
           3: [["TAXI_REASON"], ["HOTEL_CAP"], ["MEAL_PER_DIEM"], ["PREAPPROVAL"], ["ENT_ATTENDEES"], [], [], [], [], [], []]}
SIM_R_NEU, SIM_R_UNRATED = {1: [1], 2: [3], 3: []}, {1: [5], 2: [7, 8], 3: [9, 10]}
INACTIVE = {1: {"yuna", "hyejin"}, 2: {"hyejin"}, 3: {"minseok"}}   # → weekly active users 6 / 7 / 7 of 8
FAQ_SEED = {
    "Are visa fees reimbursable?": (2, "Yes. Visa fees for an approved overseas business trip are reimbursed. Claim them as an \"Other\" expense with the receipt, and make sure the report has your Pre-Approval Number (PA-YYYY-NNN, §2.1)."),
    "Is travel insurance covered by the company?": (3, "You don't need to buy travel insurance. Every employee on an approved business trip is covered by the company group travel insurance — download the certificate from the HR portal before you leave. Private travel insurance is not reimbursed."),
}


def mulberry32(a):
    st = [a & 0xFFFFFFFF]
    imul = lambda x, y: ((x & 0xFFFFFFFF) * (y & 0xFFFFFFFF)) & 0xFFFFFFFF
    def rnd():
        st[0] = (st[0] + 0x6D2B79F5) & 0xFFFFFFFF
        x = st[0]
        t = imul(x ^ (x >> 15), 1 | x)
        t = ((t + imul(t ^ (t >> 7), 61 | t)) & 0xFFFFFFFF) ^ t
        return ((t ^ (t >> 14)) & 0xFFFFFFFF) / 4294967296
    return rnd


def sim_questions():
    rnd, arr = mulberry32(20261201), []
    for q, dept, topic, n in SIM_Q_T:
        arr += [{"q": q, "dept": dept, "topic": topic, "found": bool(topic)} for _ in range(n)]
    for i in range(len(arr) - 1, 0, -1):
        j = int(rnd() * (i + 1))
        arr[i], arr[j] = arr[j], arr[i]
    U, N, cnt, fi, gi = {1: 0, 2: 1, 3: 0}, {1: 2, 2: 1, 3: 2}, {1: 0, 2: 0, 3: 0}, 0, 0
    for i, e in enumerate(arr):
        e["week"] = 1 if i < 16 else 2 if i < 37 else 3
        if not e["found"]:
            e["csat"] = ["unsat", None][gi % 2]
            gi += 1
            continue
        fi += 1
        if (fi - 1) % 4 == 3:
            e["csat"] = None
            continue
        k = cnt[e["week"]]
        cnt[e["week"]] += 1
        e["csat"] = "unsat" if k < U[e["week"]] else "neu" if k < U[e["week"]] + N[e["week"]] else "sat"
    return arr


def sim_receipts():
    out = []
    for w, lst in SIM_R_T.items():
        for i, issues in enumerate(lst):
            out.append({"week": w, "issues": issues, "csat": "neu" if i in SIM_R_NEU[w] else None if i in SIM_R_UNRATED[w] else "sat"})
    return out


def reset():
    """Back to the demo data. Server settings (AI engine, company, scheduled-job history) are kept; exchange rates that
    visitors typed in are removed (ECB rates stay); the administrator from .env is created again."""
    with db.audit_unguarded(), db.tx() as c:
        c.execute('DELETE FROM settings WHERE "key"=\'audit_anchor\'')         # the demo's audit log starts afresh
        for t in ("service_requests", "budgets", "card_transactions", "card_imports", "corporate_cards", "cost_centers", "audit", "checks_log", "approvals", "expenses", "reports", "tickets", "questions", "chunks", "documents", "users", "departments",
                  "revoked_tokens", "login_failures", "quality_runs", "ocr_reads", "notifications", "trip_requests"):
            c.execute(f"DELETE FROM {t}")
        c.execute("DELETE FROM fx_rates WHERE source NOT LIKE 'ECB%'")
        c.execute('DELETE FROM settings WHERE "key"=\'policy_limits\'')         # limits visitors changed go back to the policy's
    fx.invalidate()
    limits.invalidate()
    seed()
    ensure_admin()


def ensure_admin():
    """The first administrator from .env (ADMIN_EMAIL / ADMIN_PASSWORD) — a real installation, or an IT account on a demo server."""
    if not (config.ADMIN_EMAIL and config.ADMIN_PASSWORD) or db.q1("SELECT id FROM users WHERE email=?", config.ADMIN_EMAIL):
        return
    d = db.q1("SELECT id FROM departments ORDER BY id LIMIT 1") or {"id": db.insert("departments", name="Administration", cost_center="CC-9001", pilot=0)}
    db.insert("users", email=config.ADMIN_EMAIL, name="Administrator", role="admin", department_id=d["id"], title="Administrator",
              pw_hash=auth.hash_pw(config.ADMIN_PASSWORD), pilot=0, created_at=db.now_s())


def seed_if_empty():
    if not db.val("SELECT COUNT(*) FROM users"):
        seed()


def seed():
    """The simulated pilot is stored in English whatever language the person who clicked "Reset demo data" uses
    (answers, check messages); each screen translates what it shows."""
    before = i18n.lang()
    i18n.set_lang("en")
    fx.ensure_defaults()
    notify.SILENT["on"] = True          # history is written without notifications; current to-dos get theirs at the end
    try:
        _seed()
    finally:
        notify.SILENT["on"] = False
        i18n.set_lang(before)
    _current_notifications()


def _current_notifications():
    """What people would find in their notifications right after the pilot: approvals waiting, payments to make."""
    for a in db.q("""SELECT a.approver_id, a.label, a.created_at, r.* FROM approvals a JOIN reports r ON r.id=a.report_id
                     WHERE a.decision IS NULL AND r.status='submitted'"""):
        notify.send(a["approver_id"], "approval_needed", link=f"/reports/{a['id']}", at=dt.datetime.fromisoformat(a["created_at"]),
                    step=a["label"], **services.report_vals(a))
    for t in db.q("SELECT t.*, u.name FROM trip_requests t JOIN users u ON u.id=t.user_id WHERE t.status='submitted'"):
        notify.send(t["approver_id"], "trip_request", "/approvals?tab=trips", at=dt.datetime.fromisoformat(t["created_at"]), name=t["name"],
                    destination=t["destination"], start=t["start_date"], end=t["end_date"], total=rules.fmt(t["est_total"]))
    for r in db.q("SELECT * FROM reports WHERE status='approved'"):
        pay = rules.expected_payment(rules.parse_date(r["decided_at"])).isoformat()
        for fid in notify.finance_team():
            notify.send(fid, "ready_for_payment", link="/payments", at=dt.datetime.fromisoformat(r["decided_at"]), date=pay,
                        payout=rules.fmt(services.payout_of(r)), **services.report_vals(r))


def _seed():
    T = db.today()
    start = T - dt.timedelta(days=T.weekday() + 21)        # Monday three weeks ago → pilot weeks 1–3
    db.set_setting("pilot_start", start.isoformat())
    db.set_setting("tally", {"base": 22, "w1": 15, "w2": 12, "w3": 10})

    def at(week, idx, hour_shift=0):
        d = start + dt.timedelta(days=(week - 1) * 7 + idx % 5)
        return dt.datetime(d.year, d.month, d.day, 9 + (idx * 7 + hour_shift) % 9, (idx * 13) % 60)

    # departments & users
    dept = {name: db.insert("departments", name=name, cost_center=cc, pilot=p) for name, cc, p in DEPTS}
    pw = auth.hash_pw(DEMO_PASSWORD)
    uid = {}
    for key, name, role, d, title, pilot in USERS:     # §13.1: corporate cards for Manager level and above
        uid[key] = db.insert("users", email=EMAIL.format(key), name=name, role=role, department_id=dept[d], title=title,
                             pw_hash=pw, pilot=pilot, created_at=at(1, 0).isoformat(), corporate_card=1 if role in ("manager", "executive") else 0)
    for d, m, h in (("Sales", "jisoo", "seojun"), ("Marketing", "jiwoo", "seojun"), ("IT", "hyunwoo", "dohyun"), ("Operations", "eunji", "dohyun"),
                    ("Finance & General Affairs", "hana", "hana")):
        db.update("departments", dept[d], manager_id=uid[m], head_id=uid[h])
    db.set_setting("finance_director_id", uid["hana"])
    for key, name, role, d, *_ in USERS:              # the managers' corporate cards, registered with their last digits (§13.1)
        if role in ("manager", "executive"):
            db.insert("corporate_cards", last4=f"{4100 + uid[key]}"[-4:], holder_id=uid[key], label="Shinhan Corporate", active=1,
                      created_at=at(1, 0).isoformat())
    for i, (name, *_rest) in enumerate(DEPTS[:4]):    # and one department card each (§13.1), used by its employees
        db.insert("corporate_cards", last4=f"{7700 + i * 11}", department_id=dept[name], label=f"{name} team card", active=1,
                  created_at=at(1, 0).isoformat())
    for code, (name, owner, d) in DEMO_COST_CENTERS.items():
        db.insert("cost_centers", code=code, name=name, owner_id=uid[owner], department_id=dept[d], active=1, created_at=at(1, 0).isoformat())
    for code, krw in DEMO_BUDGETS.items():           # this year's travel budgets, set by Finance (the pilot's few weeks use part of them)
        db.insert("budgets", cost_center=code, year=db.today().year, amount_krw=krw, updated_by=uid.get("eunbi"), updated_at=at(1, 0).isoformat())
    users = {k: auth.load_user(v) for k, v in uid.items()}

    # knowledge base
    kb.add_document("Business Travel & Expense Policy v2.1", "policy.md", "policy", (SEED_DIR / "policy.md").read_text(encoding="utf-8"), uid["soyeon"])
    kb.add_document("General Affairs Guide v1.1", "ga_guide.md", "policy", (SEED_DIR / "ga_guide.md").read_text(encoding="utf-8"), uid["soyeon"])

    # questions (pilot)
    by_dept = {}
    for key, _, role, d, _, pilot in USERS:
        if pilot:
            by_dept.setdefault(d, []).append(key)
    turn = {}
    qrows = []
    sim = sim_questions()
    # one late rating in week 2 (collected after the static demo snapshot) → weekly CSAT 71 / 83 / 93 %, overall 84 % as in the deck
    next(e for e in sim if e["week"] == 2 and e["found"] and e["csat"] is None)["csat"] = "sat"
    for i, e in enumerate(sim):
        active = [k for k in by_dept[e["dept"]] if k not in INACTIVE[e["week"]]]
        n = turn.get((e["week"], e["dept"]), 0)
        turn[(e["week"], e["dept"])] = n + 1
        u = users[active[n % len(active)]]
        r = kb.retrieve(e["q"], semantic=False)
        if e["found"]:
            ans = kb.extractive_answer(e["q"], r) or f"See §{e['topic']} of the policy."
            srcs = [{"ref": c["ref"], "title": c["title"], "doc": c["doc_title"], "kind": c["kind"]} for c in r["chunks"][:3]]
        else:
            ans, srcs = kb.NOT_FOUND, []
        qrows.append(db.insert("questions", user_id=u["id"], department_id=u["department_id"], text=e["q"], answer=ans,
                               sources=json.dumps(srcs, ensure_ascii=False), topic=f"§{e['topic']}" if e["found"] else "gap",
                               found=1 if e["found"] else 0, csat=e["csat"], provider="pilot", latency_ms=1800 + (i * 137) % 2400,
                               created_at=at(e["week"], i).isoformat()))
    # Admin spot-check: 50 answers reviewed, 46 correct; the 4 wrong ones were classified but not fixed yet (the live demo fixes one)
    found_ids = [r["id"] for r in db.q("SELECT id FROM questions WHERE found=1 ORDER BY id")][:50]
    wrong = {7: "wrong_section", 19: "incomplete", 33: "misread", 44: "wrong_section"}
    for j, qid in enumerate(found_ids):
        asked = dt.datetime.fromisoformat(db.val("SELECT created_at FROM questions WHERE id=?", qid))
        db.update("questions", qid, review="wrong" if j in wrong else "correct", review_reason=wrong.get(j), reviewed_by=uid["soyeon"],
                  reviewed_at=(asked + dt.timedelta(hours=20)).isoformat())

    # receipt pre-checks (pilot)
    for w in (1, 2, 3):
        ring = [k for k, *_ in USERS if dict((u[0], u[5]) for u in USERS)[k] and k not in INACTIVE[w]]
        for i, r in enumerate([x for x in sim_receipts() if x["week"] == w]):
            u = users[ring[i % len(ring)]]
            db.insert("checks_log", user_id=u["id"], department_id=u["department_id"], issues=json.dumps(r["issues"]),
                      passed=0 if r["issues"] else 1, csat=r["csat"], created_at=at(w, i, 3).isoformat())

    # escalated knowledge gaps → Admin desk tickets (two published as FAQ during the pilot)
    for text in ("Are visa fees reimbursable?", "Is travel insurance covered by the company?", "Can I expense mobile data roaming abroad?", "Is laundry covered on a 7-day trip?"):
        q = db.q1("SELECT * FROM questions WHERE text=? ORDER BY id LIMIT 1", text)
        db.update("questions", q["id"], escalated=1)
        tid = db.insert("tickets", question_id=q["id"], user_id=q["user_id"], department_id=q["department_id"], subject=text,
                        detail="", ai_answer=q["answer"], status="open", created_at=q["created_at"])
        if text in FAQ_SEED:
            week, answer = FAQ_SEED[text]
            ans_at = dt.datetime.fromisoformat(q["created_at"]) + dt.timedelta(hours=5)
            cid = kb.add_faq(text, answer, uid["soyeon"], tid)
            db.update("tickets", tid, status="answered", answer=answer, answered_by=uid["soyeon"], faq_chunk_id=cid, answered_at=ans_at.isoformat())

    seed_reports(users, T)
    from . import servicedesk                           # general-affairs requests on forms
    servicedesk.seed_demo(uid)
    quality.run_regression("Baseline: every reviewed answer of the pilot")
    db.audit(None, "seed", "system", None, "Demo data created")


def _report(u, title, purpose, dest, overseas, s, e, pa="", lines=(), meals=0, created=None, plan=None):
    rid = db.insert("reports", code=services.next_code(), user_id=u["id"], department_id=u["department_id"], title=title, purpose=purpose,
                    destination=dest, overseas=1 if overseas else 0, start_date=s.isoformat(), end_date=e.isoformat(),
                    cost_center=u["cost_center"], preapproval=pa, meals_provided=meals, status="draft",
                    created_at=(created or dt.datetime.combine(e, dt.time(18))).isoformat())
    rep = db.q1("SELECT * FROM reports WHERE id=?", rid)
    for ln in lines:
        f, extra = dict(ln[0]), dict(ln[1] if len(ln) > 1 else {})
        payment = f.pop("payment", "personal")
        receipt = ln[2] if len(ln) > 2 else None
        if not receipt:
            extra.setdefault("receiptOnFile", True)
        services.save_expense(u, f, extra, receipt=receipt, receipt_hash=None, source="Receipt (pilot)", report=rep,
                              created_at=dt.datetime.combine(rules.parse_date(f["date"]), dt.time(20)).isoformat(), log=False, payment=payment)
    if pa:      # §2: the trip was pre-approved by the manager about two weeks before departure; the system issued the number
        asked = dt.datetime.combine(s - dt.timedelta(days=16), dt.time(10, 20))
        appr, _ = trips.approver(u, s - dt.timedelta(days=16))
        planned = [{"category": "Airfare", "amount_krw": plan[0]}, {"category": "Other", "amount_krw": plan[1]}] if plan else services.report_expenses(rid)
        trips.seed_for_report(rep, u, appr, asked.isoformat(), (asked + dt.timedelta(hours=5)).isoformat(), planned)
    return db.q1("SELECT * FROM reports WHERE id=?", rid)


def _flow(rep, steps, sub_at, note="", feedback=None):
    """steps: list of (decision, hours_after_previous, comment); stops at the first None (left pending)."""
    u = auth.load_user(rep["user_id"])
    services.submit(rep, u, note=note, at=sub_at, use_ai=False)
    t = sub_at
    for decision, hrs, comment in steps:
        a = db.q1("SELECT * FROM approvals WHERE report_id=? AND decision IS NULL", rep["id"])
        if not a or decision is None:
            if a and hrs:
                db.update("approvals", a["id"], created_at=(t).isoformat())
            break
        t = t + dt.timedelta(hours=hrs)
        services.decide(a, auth.load_user(a["approver_id"]), decision, comment, at=t)
    if feedback is not None:
        db.update("reports", rep["id"], ai_feedback=feedback)
    db.update("reports", rep["id"], seen=1)


def _copy_sample(key):
    import hashlib
    from . import storage
    from .tenancy import current
    current().ensure_dirs()
    raw = (SEED_DIR / "receipts" / f"{key}.jpg").read_bytes()
    name = hashlib.sha256(raw).hexdigest()[:32] + ".jpg"
    storage.put(name, raw)
    return name


def seed_reports(U, T):
    start = dt.date.fromisoformat(db.get_setting("pilot_start"))
    D = lambda week, wd: start + dt.timedelta(days=(week - 1) * 7 + wd)
    W = lambda d, h=10: dt.datetime.combine(d, dt.time(h))
    ok = {"receiptOnFile": True}
    # --- decided during the pilot (history for approval KPIs) ---
    hist = [
        ("taemin", "Gwangju warehouse audit", "Quarterly stock audit", "Gwangju", 0, D(1, 0), D(1, 1), [
            ({"merchant": "KORAIL KTX", "date": D(1, 0).isoformat(), "time": "07:10", "total": 46800, "currency": "KRW", "category": "Public Transport", "city": "Gwangju"}, ok),
            ({"merchant": "Gwangju Business Hotel", "date": D(1, 0).isoformat(), "time": "21:00", "total": 98000, "currency": "KRW", "category": "Hotel", "city": "Gwangju", "nights": 1}, ok)],
         [("approve", 20, "")], 1),
        ("sora", "Busan customer visits", "Two customer meetings", "Busan", 0, D(1, 1), D(1, 2), [
            ({"merchant": "KORAIL KTX", "date": D(1, 1).isoformat(), "time": "08:00", "total": 59800, "currency": "KRW", "category": "Public Transport", "city": "Busan"}, ok),
            ({"merchant": "Haeundae Stay", "date": D(1, 1).isoformat(), "time": "22:10", "total": 135000, "currency": "KRW", "category": "Hotel", "city": "Busan", "nights": 1}, ok)],
         [("approve", 30, "Hotel over cap — OK this time, the event hotel was full.")], 1),
        ("daeho", "Daejeon data-center visit", "Server migration", "Daejeon", 0, D(1, 3), D(1, 3), [
            ({"merchant": "KORAIL KTX", "date": D(1, 3).isoformat(), "time": "07:30", "total": 23700, "currency": "KRW", "category": "Public Transport", "city": "Daejeon"}, ok),
            ({"merchant": "Daejeon Taxi", "date": D(1, 3).isoformat(), "time": "15:20", "total": 21000, "currency": "KRW", "category": "Taxi", "city": "Daejeon"},
             {**ok, "taxiReason": "Carrying equipment or samples"})],
         [("approve", 6, "")], 1),
        ("minji", "Gwangju store launch", "Launch event support", "Gwangju", 0, D(2, 0), D(2, 1), [
            ({"merchant": "KORAIL KTX", "date": D(2, 0).isoformat(), "time": "07:40", "total": 46800, "currency": "KRW", "category": "Public Transport", "city": "Gwangju"}, ok),
            ({"merchant": "Gwangju Business Hotel", "date": D(2, 0).isoformat(), "time": "21:30", "total": 110000, "currency": "KRW", "category": "Hotel", "city": "Gwangju", "nights": 1}, ok)],
         [("approve", 9, "")], 1),
        ("jihun", "Ulsan plant meeting", "Contract renewal", "Ulsan", 0, D(2, 1), D(2, 1), [
            ({"merchant": "Ulsan Taxi", "date": D(2, 1).isoformat(), "time": "14:00", "total": 32000, "currency": "KRW", "category": "Taxi", "city": "Ulsan"}, ok)],
         [("return", 18, "Please add the taxi reason (§7.2).")], 1),
        ("hyejin", "Incheon port inspection", "Customs check", "Incheon", 0, D(2, 2), D(2, 2), [
            ({"merchant": "AREX", "date": D(2, 2).isoformat(), "time": "08:15", "total": 9500, "currency": "KRW", "category": "Public Transport", "city": "Incheon"}, ok)],
         [("approve", 4, "")], 1),
        ("minseok", "Pangyo vendor workshop", "Cloud cost review", "Seongnam", 0, D(2, 3), D(2, 3), [
            ({"merchant": "Pangyo Bistro", "date": D(2, 3).isoformat(), "time": "12:30", "total": 168000, "currency": "KRW", "category": "Client Entertainment", "payment": "corporate",
              "city": "Seongnam", "persons": 4}, {**ok, "purpose": "Cloud contract review", "attendees": "Lee (CloudCo), Park (CloudCo), Kang Minseok, Ryu Hyunwoo"})],
         [("approve", 12, "")], 1),
        ("yuna", "Daegu retail partner", "Campaign planning", "Daegu", 0, D(3, 0), D(3, 1), [
            ({"merchant": "KORAIL KTX", "date": D(3, 0).isoformat(), "time": "08:30", "total": 43500, "currency": "KRW", "category": "Public Transport", "city": "Daegu"}, ok),
            ({"merchant": "Daegu Central Hotel", "date": D(3, 0).isoformat(), "time": "22:00", "total": 115000, "currency": "KRW", "category": "Hotel", "city": "Daegu", "nights": 1}, ok)],
         [("approve", 5, "")], 1),
        ("taemin", "Pyeongtaek logistics hub", "Carrier negotiation", "Pyeongtaek", 0, D(3, 1), D(3, 1), [
            ({"merchant": "Pyeongtaek Taxi", "date": D(3, 1).isoformat(), "time": "16:40", "total": 27000, "currency": "KRW", "category": "Taxi", "city": "Pyeongtaek"},
             {**ok, "taxiReason": "No public transport available"})],
         [("approve", 3, "")], 1),
    ]
    for key, title, purpose, dest, ov, s, e, lines, steps, fb in hist:
        rep = _report(U[key], title, purpose, dest, ov, s, e, lines=lines, created=W(e, 18))
        _flow(rep, steps, W(e + dt.timedelta(days=1), 9), feedback=fb)
    # The last payroll before today paid a few small claims approved by its cutoff (§12.1: the 15th), so Payments always
    # shows a paid history — whatever day of the month the demo is seeded (the pilot weeks alone may all fall after it).
    pay_day = rules.expected_payment(T.replace(day=1))
    if pay_day > T:
        pay_day = rules.expected_payment((T.replace(day=1) - dt.timedelta(days=1)).replace(day=1))
    cutoff = min(dt.date(pay_day.year, pay_day.month, 15), start - dt.timedelta(days=1))
    earlier_days = [d for d in (cutoff - dt.timedelta(days=i) for i in range(12)) if holidays.is_business_day(d)][:3]
    earlier = [
        ("hyejin", "Cheonan plant check", "Monthly line inspection", "Cheonan", "KORAIL KTX", 15300),
        ("yuna", "Suwon store visit", "Display and stock check", "Suwon", "Suin-Bundang Line", 4300),
        ("daeho", "Cheongju vendor audit", "Hardware vendor audit", "Cheongju", "KORAIL KTX", 18600),
    ]
    for (key, title, purpose, dest, merchant, amount), day in zip(earlier, earlier_days):
        line = {"merchant": merchant, "date": day.isoformat(), "time": "08:10", "total": amount, "currency": "KRW",
                "category": "Public Transport", "city": dest}
        rep = _report(U[key], title, purpose, dest, 0, day, day, lines=[(line, ok)], created=W(day, 16))
        _flow(rep, [("approve", 2, "")], W(day, 17))
    # §12.1: Finance paid what was approved before the last payroll (the 25th); the rest waits in Payments
    for r in db.q("SELECT * FROM reports WHERE status='approved'"):
        pay = rules.expected_payment(rules.parse_date(r["decided_at"]))
        if pay <= T:
            finance.mark_paid([r["id"]], U["soyeon"], pay.isoformat())

    # Singapore summit (> 5M KRW): Manager → Department Head → waiting for the Finance Director
    rep = _report(U["sora"], "Singapore distributor summit", "Annual APAC distributor summit", "Singapore", 1, D(3, 0), D(3, 4), pa="PA-2026-097", lines=[
        ({"merchant": "Korean Air", "date": D(3, 0).isoformat(), "time": "09:00", "total": 1480000, "currency": "KRW", "category": "Airfare", "city": "Singapore", "payment": "corporate"}, {**ok, "cabin": "Economy"}),
        ({"merchant": "Marina Bay Business Hotel", "date": D(3, 4).isoformat(), "time": "11:00", "total": 1240, "currency": "USD", "category": "Hotel", "city": "Singapore", "nights": 4}, ok),
        ({"merchant": "Summit dinner — Lau Pa Sat", "date": D(3, 2).isoformat(), "time": "19:30", "total": 1100, "currency": "USD", "category": "Client Entertainment", "payment": "corporate",
          "city": "Singapore", "persons": 32}, {**ok, "purpose": "Distributor appreciation dinner", "attendees": "30 distributor guests (list attached), Park Sora, Han Seojun"}),
        ({"merchant": "Summit booth & materials", "date": D(3, 1).isoformat(), "time": "10:00", "total": 1350000, "currency": "KRW", "category": "Other", "city": "Singapore", "payment": "corporate"}, ok)])
    # §14: Park Sora has no card of her own (the airfare, booth and dinner went on the Sales department's shared card, §13.1)
    # and the trip is 5 days overseas → she asked for an advance with the pre-approval, 5 business days before departure (§14.2)
    db.update("reports", rep["id"], advance_estimate_krw=3_000_000, advance_krw=2_000_000, advance_status="paid",
              advance_requested_at=W(D(1, 4), 11).isoformat(), advance_paid_at=W(D(2, 1), 15).isoformat())
    rep = db.q1("SELECT * FROM reports WHERE id=?", rep["id"])
    _flow(rep, [("approve", 6, ""), ("approve", 20, "Budgeted in Q4 plan."), (None, 0, "")], W(T - dt.timedelta(days=2), 9), feedback=None)

    # Jeju conference (1–5M): waiting for the Department Head
    rep = _report(U["jihun"], "Jeju customer conference", "Speaker at customer conference", "Jeju", 0, D(3, 2), D(3, 4), pa="PA-2026-104", lines=[
        ({"merchant": "Jeju Air", "date": D(3, 2).isoformat(), "time": "08:00", "total": 218000, "currency": "KRW", "category": "Airfare", "city": "Jeju"}, {**ok, "cabin": "Economy"}),
        ({"merchant": "Jeju Ocean Hotel", "date": D(3, 4).isoformat(), "time": "11:00", "total": 340000, "currency": "KRW", "category": "Hotel", "city": "Jeju", "nights": 2}, ok),
        ({"merchant": "Conference fee", "date": D(3, 2).isoformat(), "time": "09:00", "total": 650000, "currency": "KRW", "category": "Other", "city": "Jeju"}, ok)])
    _flow(rep, [("approve", 5, ""), (None, 0, "")], W(T - dt.timedelta(days=1), 9))

    # Choi Jiwoo's inbox (Direct Manager, Marketing): three reports with three different AI recommendations
    rep = _report(U["yuna"], "Tokyo campaign launch", "Launch of the 2027 campaign with the Tokyo agency", "Tokyo", 1, D(2, 0), D(2, 3), pa="PA-2026-109", lines=[
        ({"merchant": "Asiana Airlines", "date": D(2, 0).isoformat(), "time": "08:30", "total": 680000, "currency": "KRW", "category": "Airfare", "city": "Tokyo"}, {**ok, "cabin": "Economy"}),
        ({"merchant": "Shibuya Business Hotel", "date": D(2, 3).isoformat(), "time": "10:00", "total": 101000, "currency": "JPY", "category": "Hotel", "city": "Tokyo", "nights": 3}, ok),
        ({"merchant": "Izakaya Hanabi", "date": D(2, 1).isoformat(), "time": "19:30", "total": 18900, "currency": "JPY", "category": "Client Entertainment", "city": "Tokyo", "persons": 4, "payment": "corporate"},
         {**ok, "purpose": "Kick-off with the Tokyo agency", "attendees": "Tanaka (Dentsu Demo), Sato (Dentsu Demo), Seo Yuna, Kim Minji"})])
    _flow(rep, [(None, 0, "")], W(T - dt.timedelta(days=3), 10), feedback=None)
    rep = _report(U["yuna"], "Seoul client dinner — ABC Corp", "Contract negotiation dinner", "Seoul", 0, dt.date(2026, 11, 24), dt.date(2026, 11, 24), lines=[
        (SAMPLES["dinner_seoul"]["fields"] | {"category": "Client Entertainment"}, {}, _copy_sample("dinner_seoul"))])
    _flow(rep, [(None, 0, "")], W(T - dt.timedelta(days=1), 15), note="Attendee list will follow — the client sent it by email.")
    rep = _report(U["minji"], "Daejeon partner workshop", "Workshop with the Daejeon R&D partner", "Daejeon", 0, dt.date(2026, 11, 30), dt.date(2026, 11, 30), lines=[
        (SAMPLES["ktx_ticket"]["fields"], dict(SAMPLES["ktx_ticket"]["extra"]), _copy_sample("ktx_ticket")),
        ({"merchant": "Daejeon Taxi", "date": "2026-11-30", "time": "14:20", "total": 18000, "currency": "KRW", "category": "Taxi", "city": "Daejeon"}, {})])
    _flow(rep, [(None, 0, "")], W(T, 9))

    # Kim Minji's draft for the live demo: scan the Tokyo receipts into this report
    _report(U["minji"], "Tokyo client campaign trip", "Campaign shoot with the Tokyo agency", "Tokyo", 1, dt.date(2026, 11, 26), dt.date(2026, 11, 29),
            pa="PA-2026-118", created=W(T, 8), plan=(620_000, 150_000))
    # §2: a trip request waiting for Choi Jiwoo — approving it issues the next PA number
    trips.create(U["minji"], {"purpose": "Supplier visit and factory audit", "destination": "Osaka", "overseas": True,
                              "start_date": str(T + dt.timedelta(days=22)), "end_date": str(T + dt.timedelta(days=25)),
                              "cost_center": U["minji"]["cost_center"], "est_transport": 540_000, "est_other": 80_000}, at=W(T, 9))
