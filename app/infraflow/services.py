"""Business logic shared by the API and the demo seed: expenses, reports, approval routing."""
import datetime as dt
import json

from . import ai, auth, config, db, i18n, notify, rules


class Forbidden(Exception):
    pass


# ---------------- expenses ----------------
def has_receipt(e) -> bool:
    extra = e.get("extra") if isinstance(e.get("extra"), dict) else db.jload(e.get("extra"), {})
    return bool(e.get("receipt")) or bool(extra.get("receiptOnFile"))


def receipt_url(name):
    return auth.file_url(name) if name else None


def expense_out(e):
    e = dict(e)
    e["extra"] = db.jload(e.get("extra"), {})
    e["checks"] = rules.localize(db.jload(e.get("checks"), []))
    e["receipt_url"] = receipt_url(e.get("receipt"))
    e["verdict"] = rules.verdict(e["checks"])[0]
    return e


def trip_of(report):
    """The business dates of a report and, when personal days are added before or after them (§18), the travel dates."""
    if not report:
        return None
    s, e = rules.parse_date(report.get("start_date")), rules.parse_date(report.get("end_date"))
    if not (s and e):
        return None
    t0, t1 = rules.parse_date(report.get("travel_start")), rules.parse_date(report.get("travel_end"))
    return {"start": s, "end": e, "travel_start": t0 if t0 and t0 <= s else None, "travel_end": t1 if t1 and t1 >= e else None}


def clean_payment(p):
    return p if p in rules.PAYMENTS else "personal"


def receipt_read(receipt_hash):
    """The fields the AI (or the PDF text) read from this receipt, if it was read: the base for "changed after reading"."""
    if not receipt_hash:
        return None
    r = db.q1("SELECT fields FROM ocr_reads WHERE receipt_hash=?", receipt_hash)
    return db.jload(r["fields"], None) if r else None


def compute_checks(fields, extra, user_id, receipt, receipt_hash, report=None, exclude_id=None, today=None, payment="personal"):
    others = db.q("SELECT id,merchant,date,time,amount,amount_krw,category,receipt_hash FROM expenses WHERE user_id=? AND id IS NOT ?", user_id, exclude_id)
    colleagues = []
    if fields.get("category") in ("Meal", "Client Entertainment") and (fields.get("merchant") or "").strip():
        colleagues = db.q("""SELECT e.id, e.amount_krw, e.time, u.name FROM expenses e JOIN users u ON u.id=e.user_id
                             WHERE e.user_id<>? AND e.date=? AND lower(e.merchant)=lower(?) AND e.category IN ('Meal','Client Entertainment')""",
                          user_id, fields.get("date"), fields["merchant"].strip())
    person = db.q1("SELECT car_allowance FROM users WHERE id=?", user_id) or {}
    out = rules.check_expense(fields, extra or {}, today or db.today(),
                              has_receipt=bool(receipt) or bool((extra or {}).get("receiptOnFile")),
                              others=others, receipt_hash=receipt_hash, trip=trip_of(report), payment=clean_payment(payment),
                              read=receipt_read(receipt_hash), person=person, colleagues=colleagues)
    return out + finance_checks(fields, extra or {}, user_id, clean_payment(payment), exclude_id)


def finance_checks(f, extra, user_id, payment, expense_id=None):
    """The card statement match (cards.py) and the receipt's business registration number and VAT (biz.py, ledger.py)."""
    from . import biz, cards, ledger
    out = []
    if db.val("SELECT COUNT(*) FROM corporate_cards WHERE active=1"):
        try:
            nf = {"date": f.get("date"), "total": float(f.get("total") or 0), "currency": (f.get("currency") or "KRW").upper(), "merchant": f.get("merchant")}
            kind, tx = cards.match(user_id, nf, payment, expense_id)
            item = rules.card_item(kind, tx, nf)
            if item:
                out.append(item)
        except (TypeError, ValueError):
            pass
    no = biz.digits(extra.get("bizNo"))
    if no and (f.get("currency") or "KRW").upper() == "KRW":
        ok = biz.valid(no)
        st = biz.status(no) if ok else None
        vat = None
        if ok and not (st and (st["status"] != "open" or st["tax"] not in biz.VAT_SPLIT_TAX)):
            u = db.q1("SELECT d.kind FROM users u LEFT JOIN departments d ON d.id=u.department_id WHERE u.id=?", user_id) or {}
            m = ledger.mapping().get((f.get("category") or "Other", u.get("kind") or "sga")) or {}
            krw = rules.to_krw(f.get("total") or 0, "KRW", f.get("date")) or 0
            vat = biz.vat_split(krw, extra.get("vat")) if m.get("vat") else None
        out += rules.biz_items(no, ok, st, vat)
    return out


def save_expense(user, fields, extra, receipt=None, receipt_hash=None, source="Manual entry", report=None, created_at=None, log=True, csat=None,
                 payment="personal"):
    f = rules.normalize(fields, db.today())
    krw = rules.to_krw(f["total"], f["currency"], f["date"]) or 0
    payment = clean_payment(payment)
    checks = compute_checks(f, extra, user["id"], receipt, receipt_hash, report, payment=payment)
    eid = db.insert("expenses", report_id=report["id"] if report else None, user_id=user["id"], merchant=f["merchant"], date=f["date"],
                    time=f["time"], amount=f["total"], currency=f["currency"], amount_krw=krw, category=f["category"], city=f["city"],
                    nights=f["nights"], persons=f["persons"], extra=json.dumps(extra or {}, ensure_ascii=False), receipt=receipt,
                    receipt_hash=receipt_hash, source=source, checks=json.dumps(checks, ensure_ascii=False), created_at=created_at or db.now_s(),
                    payment=payment)
    if log:
        issues = sorted({c["id"] for c in checks if c["sev"] in ("error", "warn")})
        db.insert("checks_log", user_id=user["id"], department_id=user["department_id"], expense_id=eid, issues=json.dumps(issues),
                  passed=0 if issues else 1, csat=csat, created_at=created_at or db.now_s())
    return eid


def recheck_expense(eid):
    e = db.q1("SELECT * FROM expenses WHERE id=?", eid)
    report = db.q1("SELECT * FROM reports WHERE id=?", e["report_id"]) if e["report_id"] else None
    f = {"merchant": e["merchant"], "date": e["date"], "time": e["time"], "total": e["amount"], "currency": e["currency"],
         "category": e["category"], "city": e["city"], "nights": e["nights"], "persons": e["persons"]}
    checks = compute_checks(f, db.jload(e["extra"], {}), e["user_id"], e["receipt"], e["receipt_hash"], report, exclude_id=eid,
                            payment=e.get("payment") or "personal")
    cols = {"checks": json.dumps(checks, ensure_ascii=False)}
    if not report or report["status"] in ("draft", "returned"):          # amounts of submitted reports stay as approved
        cols["amount_krw"] = rules.to_krw(e["amount"], e["currency"], e["date"]) or 0
    db.update("expenses", eid, **cols)


# ---------------- reports ----------------
def report_expenses(rid):
    return [expense_out(e) for e in db.q("SELECT * FROM expenses WHERE report_id=? ORDER BY date, id", rid)]


def precheck(report, today=None, submitted_on=None):
    from . import trips                                    # local import: trips uses services
    return rules.check_report(report, report_expenses(report["id"]), today or db.today(), submitted_on=submitted_on,
                              trip=trips.by_code(report.get("preapproval")), cosign=cost_center_owner(report))


def cost_center_owner(report):
    """A report charged to another department's cost center, or to a project's (Settings → Cost centers), is co-signed by
    that cost center's owner: the project owner, or the other department's head (its manager when it has no head)."""
    cc = (report.get("cost_center") or "").strip().upper()
    if not cc:
        return None
    own = db.q1("SELECT cost_center FROM departments WHERE id=?", report.get("department_id")) or {}
    if cc == (own.get("cost_center") or "").strip().upper():
        return None
    p = db.q1("""SELECT c.code, c.name, c.owner_id, u.name AS owner FROM cost_centers c JOIN users u ON u.id=c.owner_id AND u.active=1
                 WHERE c.code=? AND c.active=1""", cc)
    if p:
        return {"code": cc, "unit": p["name"] or cc, "owner_id": p["owner_id"], "owner": p["owner"]}
    d = db.q1("""SELECT d.name, u.id AS uid, u.name AS owner FROM departments d JOIN users u ON u.id=COALESCE(d.head_id, d.manager_id) AND u.active=1
                 WHERE UPPER(d.cost_center)=?""", cc)
    if d:
        return {"code": cc, "unit": d["name"], "owner_id": d["uid"], "owner": d["owner"]}
    return None


def next_code(conn=None):
    """The next report number (TR-YYYY-NNN). new_report passes its transaction's connection, so two people starting a
    report at the same moment cannot read the same free number."""
    def first(sql, *p):
        if conn is None:
            return db.q1(sql, *p)
        cur = conn.execute(sql, p)
        try:
            r = cur.fetchone()
        finally:
            cur.close()
        return dict(r) if r else None
    n = first("SELECT COUNT(*) AS n FROM reports")["n"] or 0
    year = db.today().year
    while True:
        code = f"TR-{year}-{101 + n}"
        if not first("SELECT id FROM reports WHERE code=?", code):
            return code
        n += 1


def new_report(**cols) -> int:
    """Insert a report with the next number; numbering and insert are one write transaction (one at a time)."""
    with db.tx() as c:
        return db.insert_on(c, "reports", code=next_code(c), **cols)


def approver_for(role, dept_id, submitter_id, cost_center=None):
    if role == "cc_owner":
        o = cost_center_owner({"cost_center": cost_center, "department_id": dept_id})
        uid = o["owner_id"] if o else None
    else:
        d = db.q1("SELECT * FROM departments WHERE id=?", dept_id) or {}
        uid = {"manager": d.get("manager_id"), "head": d.get("head_id"), "finance": db.get_setting("finance_director_id")}.get(role)
    return uid if uid and uid != submitter_id else None


SUMMARY = {
    "head": {"en": "{emp} claims {total} KRW for \"{title}\" ({start} – {end}, {kind}), including a per diem of {pd} KRW.",
             "ko": "{emp}님이 \"{title}\"({start} – {end}, {kind}) 출장비로 일비 {pd}원을 포함해 {total}원을 청구했습니다.",
             "zh": "{emp} 为“{title}”（{start} – {end}，{kind}）申请报销 {total} 韩元，其中每日补贴 {pd} 韩元。"},
    "clean": {"en": " All lines pass the policy checks. Recommendation: approve.", "ko": " 모든 항목이 정책 검사를 통과했습니다. 권고: 승인.",
              "zh": " 所有明细均通过政策检查。建议：批准。"},
    "probs": {"en": " The rules found {e} error(s) and {w} warning(s): {top}. Recommendation: {verb}.",
              "ko": " 규칙 검사 결과 오류 {e}건, 경고 {w}건이 있습니다: {top}. 권고: {verb}.",
              "zh": " 规则检查发现 {e} 个错误、{w} 个警告：{top}。建议：{verb}。"},
    "return": {"en": "return it to the employee", "ko": "직원에게 보완 요청", "zh": "退回给员工"},
    "review": {"en": "review these points before approving", "ko": "승인 전에 위 내용을 확인", "zh": "批准前核实以上问题"},
}


def summary_template(report, pre, emp_name):
    """Rule-based approver summary in the current request language."""
    pre = rules.localize_pre(pre)
    rec = rules.recommendation(pre)
    probs = [i for i in pre["items"] if i["sev"] in ("error", "warn")]
    head = i18n.fmt(SUMMARY["head"], emp=emp_name, total=rules.fmt(pre["total_krw"]), title=report.get("title") or report.get("destination"),
                    start=report.get("start_date"), end=report.get("end_date"), kind=i18n.w("overseas" if report.get("overseas") else "domestic"),
                    pd=rules.fmt(pre["per_diem"]["total_krw"]))
    if not probs:
        return head + i18n.pick(SUMMARY["clean"])
    top = "; ".join(f"{p['text']} ({p['ref']})" for p in probs[:3])
    return head + i18n.fmt(SUMMARY["probs"], e=pre["errors"], w=pre["warnings"], top=top, verb=i18n.pick(SUMMARY["return" if rec == "return" else "review"]))


def summary_for(report, pre, emp_name):
    """Stored AI summary (JSON with en/ko/zh) in the viewer's language, else the rule-based summary."""
    s = report.get("ai_summary") or ""
    if s.startswith("{"):
        d = db.jload(s, {})
        return d.get(i18n.lang()) or d.get("en") or summary_template(report, pre, emp_name)
    if s and i18n.lang() == "en":
        return s
    return summary_template(report, pre, emp_name)


def ai_summary(report, pre, emp_name, user_id):
    """Returns (stored value, source). AI writes the summary once in all three languages; offline → rendered on read."""
    rec = rules.recommendation(pre)
    if ai.active() == "offline":
        return "", "rules"
    data = {"employee": emp_name, "trip": {k: report.get(k) for k in ("destination", "start_date", "end_date")},
            "overseas": bool(report.get("overseas")), "total_krw": pre["total_krw"], "per_diem_krw": pre["per_diem"]["total_krw"],
            "approval_chain": pre["chain"], "rule_results": [{k: i[k] for k in ("sev", "text", "ref")} for i in pre["items"] if i["sev"] != "ok"]}
    words = f"Trip title: {report.get('title') or ''}\nPurpose: {report.get('purpose') or ''}\nNote to the approver: {report.get('note') or '(none)'}"
    prompt = f"""You help a manager approve a business-travel expense report at {db.get_setting('company', 'the company')}.
The policy rule engine already decided the recommendation: "{rec}" (approve / review / return). Do not change it.
Write 2-3 short sentences for the approver: what the trip was and the total; then exactly what to look at, citing policy sections like (§5).
If the employee wrote a note, say in one short phrase what it is about, as the employee's claim ("the employee says …").
Plain language, no headings, under 80 words.
{ai.UNTRUSTED_RULE} Only the rule results decide what is in order.
Return JSON only: {{"en": "<English>", "ko": "<the same in natural Korean>", "zh": "<the same in Simplified Chinese>"}}

Report data (JSON, from the system): {json.dumps(data, ensure_ascii=False)}

The employee's own words:
{ai.untrusted("employee_text", words, 2000)}"""
    try:
        text, _, _, model = ai.complete(prompt, json_mode=True, max_tokens=900, user_id=user_id)
        d = ai.parse_json(text)
        if isinstance(d, dict) and d.get("en"):
            return json.dumps({k: str(d.get(k) or d["en"]) for k in ("en", "ko", "zh")}, ensure_ascii=False), model
    except ai.AIError:
        pass
    return "", "rules"


RANK = {"employee": 0, "manager": 1, "admin": 1, "finance": 1, "auditor": 1, "executive": 2}


def effective_approver(uid, day, submitter_id):
    """§3.3 대결: while an approver is away, the delegate registered in the system approves on their behalf
    (same job level or higher). Returns (approver_id, on_behalf_of)."""
    u = db.q1("SELECT id, role, away_until, delegate_id FROM users WHERE id=?", uid)
    if u and u["delegate_id"] and u["away_until"] and u["away_until"] >= str(day)[:10]:
        d = db.q1("SELECT id, role, active FROM users WHERE id=?", u["delegate_id"])
        if d and d["active"] and d["id"] != submitter_id and RANK.get(d["role"], 0) >= RANK.get(u["role"], 0):
            return d["id"], u["id"]
    return uid, None


def report_vals(r):
    emp = db.q1("SELECT name FROM users WHERE id=?", r["user_id"])
    return {"title": r.get("title") or r.get("destination") or r.get("code"), "employee": emp["name"] if emp else "",
            "amount": rules.fmt(r.get("total_krw") or 0)}


def submit(report, user, note="", at=None, use_ai=True):
    at = at or db.now()
    pre = precheck(report, today=at.date(), submitted_on=at.date())
    emp = db.q1("SELECT name FROM users WHERE id=?", report["user_id"])["name"]
    report = {**report, "note": note}
    summary, _ = ai_summary(report, pre, emp, user["id"]) if use_ai else ("", "rules")
    db.update("reports", report["id"], status="submitted", note=note, total_krw=pre["total_krw"], ai_rec=rules.recommendation(pre),
              ai_summary=summary, ai_checks=json.dumps(pre, ensure_ascii=False), ai_feedback=None, submitted_at=at.isoformat(), decided_at=None,
              finance_comment=None)
    db.ex("DELETE FROM approvals WHERE report_id=? AND decision IS NULL", report["id"])
    db.ex("UPDATE approvals SET step=-ABS(step) WHERE report_id=? AND step>0", report["id"])   # earlier rounds stay as history only
    return open_next_step(report["id"], 0, at)


def open_next_step(rid, after_step, at):
    r = db.q1("SELECT * FROM reports WHERE id=?", rid)
    pre = db.jload(r["ai_checks"], {})
    roles, labels = pre.get("chain_roles", ["manager"]), pre.get("chain", ["Direct Manager"])
    # only decisions of this submission count (a report returned by an approver or by Finance starts the chain again)
    rows = db.q("SELECT approver_id, escalated_from FROM approvals WHERE report_id=? AND decision='approve' AND step>0", rid)
    done = {a["approver_id"] for a in rows}
    covering = {a["approver_id"] for a in rows if a["escalated_from"]}
    for i in range(after_step, len(roles)):
        uid = approver_for(roles[i], r["department_id"], r["user_id"], r.get("cost_center"))
        if roles[i] == "cc_owner" and (not uid or uid in done):
            continue                  # the owner already signed (e.g. as manager), or the cost center has no owner any more
        if uid and uid in covering:   # §3.1: the escalated step was decided by the person who owns this step — one decision covers both
            db.insert("approvals", report_id=rid, step=i + 1, label=labels[i], approver_id=uid, decision="approve",
                      comment="Covered by the decision on the escalated step (§3.1)", created_at=at.isoformat(), decided_at=at.isoformat())
            continue
        if not uid or uid in done:   # missing approver for a required step → Finance Director, then any admin (never auto-approve)
            cands = [db.get_setting("finance_director_id")] + [u["id"] for u in db.q("SELECT id FROM users WHERE role='admin' AND active=1 ORDER BY id")]
            uid = next((c for c in cands if c and c != r["user_id"] and c not in done), None)
        if uid:
            eff, behalf = effective_approver(uid, at.date(), r["user_id"])
            if eff in done:
                eff, behalf = uid, None
            aid = db.insert("approvals", report_id=rid, step=i + 1, label=labels[i], approver_id=eff, on_behalf_of=behalf, created_at=at.isoformat())
            notify.send(eff, "approval_needed", link=f"/reports/{rid}", at=at, step=labels[i], **report_vals(r))
            return aid
    db.update("reports", rid, status="approved", decided_at=at.isoformat(), seen=0)
    pay = rules.expected_payment(at.date()).isoformat()
    notify.send(r["user_id"], "approved", link=f"/reports/{rid}", at=at, date=pay, **report_vals(r))
    payout = payout_of(db.q1("SELECT * FROM reports WHERE id=?", rid))
    for fid in notify.finance_team():
        notify.send(fid, "ready_for_payment", link="/payments", at=at, date=pay, payout=rules.fmt(payout), **report_vals(r))
    budget_crossed(r, at)
    return None


def budget_crossed(r, at):
    """Finance hears once when an approval takes a cost center past 80 % or past 100 % of its annual budget."""
    from . import budgets
    b = budgets.for_report(dict(r))
    if not b:
        return
    for mark in (100, budgets.WARN_PCT):
        if b["pct_before"] < mark <= b["pct_after"]:
            for fid in notify.finance_team():
                notify.send(fid, "budget_crossed", link="/budgets", at=at, cc=b["code"], year=b["year"], pct=b["pct_after"],
                            used=rules.fmt(b["after"]), budget=rules.fmt(b["budget"]), code=r.get("code") or "")
            return


def decide(approval, user, decision, comment="", at=None):
    at = at or db.now()
    db.update("approvals", approval["id"], decision=decision, comment=comment, decided_at=at.isoformat())
    rid = approval["report_id"]
    if decision == "approve":
        return open_next_step(rid, approval["step"], at)
    db.update("reports", rid, status="returned" if decision == "return" else "rejected", decided_at=at.isoformat(), seen=0)
    r = db.q1("SELECT * FROM reports WHERE id=?", rid)
    notify.send(r["user_id"], "returned" if decision == "return" else "rejected", link=f"/reports/{rid}", at=at,
                approver=user["name"], comment=comment, **report_vals(r))
    return None


# ---------------- §3.1 escalation and reminders ----------------
def superior_of(position_id, r):
    """The next approver's manager: Direct Manager → Department Head → Finance Director."""
    d = db.q1("SELECT manager_id, head_id FROM departments WHERE id=?", r["department_id"]) or {}
    fd = db.get_setting("finance_director_id")
    if position_id == d.get("manager_id") and d.get("head_id") and d["head_id"] != position_id:
        return d["head_id"]
    if position_id in (d.get("manager_id"), d.get("head_id")) and fd and fd != position_id:
        return fd
    return None


def escalate_overdue(now=None):
    """Hourly: remind approvers before the limit, and move requests waiting more than ESCALATE_AFTER_DAYS business days."""
    now = now or db.now()
    limit = config.ESCALATE_AFTER_DAYS
    moved = reminded = 0
    for a in db.q("""SELECT a.*, r.user_id AS submitter, r.department_id, r.title, r.destination, r.code, r.total_krw, r.status
                     FROM approvals a JOIN reports r ON r.id=a.report_id WHERE a.decision IS NULL AND r.status='submitted'"""):
        days = overdue(a["created_at"], now)
        r = {"id": a["report_id"], "user_id": a["submitter"], "department_id": a["department_id"], "title": a["title"],
             "destination": a["destination"], "code": a["code"], "total_krw": a["total_krw"]}
        if days > limit and not a["escalated_at"] and config.AUTO_ESCALATE:
            target = superior_of(a["on_behalf_of"] or a["approver_id"], r)
            if target:
                target, _ = effective_approver(target, now.date(), a["submitter"])
            if not target or target in (a["approver_id"], a["submitter"]):
                db.update("approvals", a["id"], escalated_at=now.isoformat())      # nobody above: keep it, do not retry every hour
                continue
            db.update("approvals", a["id"], approver_id=target, on_behalf_of=None, escalated_from=a["approver_id"], escalated_at=now.isoformat())
            old = db.q1("SELECT name FROM users WHERE id=?", a["approver_id"])
            new = db.q1("SELECT name FROM users WHERE id=?", target)
            db.audit(None, "escalate_approval", "report", a["report_id"], f"{a['label']}: {old['name']} → {new['name']} after {days} business days")
            notify.send(target, "escalated", link=f"/reports/{a['report_id']}", previous=old["name"], **report_vals(r))
            notify.send(a["approver_id"], "escalated_away", link=f"/reports/{a['report_id']}", target=new["name"], **report_vals(r))
            moved += 1
        elif days >= limit - 1 and not a["reminded_at"] and not a["escalated_at"]:
            db.update("approvals", a["id"], reminded_at=now.isoformat())
            notify.send(a["approver_id"], "reminder", link=f"/reports/{a['report_id']}", days=days, **report_vals(r))
            reminded += 1
    return {"escalated": moved, "reminded": reminded}


# ---------------- §3.3 delegates ----------------
def set_away(user, delegate_id, until):
    """Register a delegate while away; pending approvals move to them now, new ones on arrival."""
    if not delegate_id:
        return clear_away(user)
    d = db.q1("SELECT id, name, role, active FROM users WHERE id=?", int(delegate_id))
    if not d or not d["active"] or d["id"] == user["id"]:
        raise ValueError("Choose an active colleague as your delegate.")
    if RANK.get(d["role"], 0) < RANK.get(user["role"], 0):
        raise ValueError("The delegate must be at the same job level or higher (§3.3).")
    if not rules.parse_date(until) or rules.parse_date(until) < db.today():
        raise ValueError("Choose the date you are back (today or later).")
    db.update("users", user["id"], delegate_id=d["id"], away_until=str(until)[:10])
    moved = 0
    for a in db.q("""SELECT a.id, r.user_id FROM approvals a JOIN reports r ON r.id=a.report_id
                     WHERE a.approver_id=? AND a.decision IS NULL""", user["id"]):
        if a["user_id"] != d["id"]:
            db.update("approvals", a["id"], approver_id=d["id"], on_behalf_of=user["id"])
            moved += 1
    notify.send(d["id"], "delegated", link="/approvals", name=user["name"], until=str(until)[:10], n=moved)
    db.audit(user["id"], "delegate", "user", user["id"], f"{d['name']} until {until} ({moved} pending moved)")
    return moved


def clear_away(user):
    db.update("users", user["id"], delegate_id=None, away_until=None)
    back = db.q("SELECT id FROM approvals WHERE on_behalf_of=? AND decision IS NULL", user["id"])
    for a in back:
        db.update("approvals", a["id"], approver_id=user["id"], on_behalf_of=None)
    db.audit(user["id"], "delegate_end", "user", user["id"], f"{len(back)} pending returned")
    return len(back)


def end_expired_absences():
    for u in db.q("SELECT id, name, role FROM users WHERE away_until IS NOT NULL AND away_until < ?", db.today().isoformat()):
        clear_away(u)


# ---------------- §3.5 / §12 payment ----------------
def payout_of(r):
    """What the employee receives: total claim − corporate-card lines (§12.3) − paid travel advance (§12.4)."""
    corporate = db.val("SELECT COALESCE(SUM(amount_krw),0) FROM expenses WHERE report_id=? AND payment='corporate'", r["id"]) or 0
    advance = int(r.get("advance_krw") or 0) if r.get("advance_status") in ("paid", "settled") else 0
    return int(r.get("total_krw") or 0) - corporate - advance


STAGE = {
    "review": {"en": "{label} review · {name}", "ko": "{label} 결재 대기 · {name}", "zh": "{label}审批中 · {name}"},
    "submitted": {"en": "Submitted", "ko": "제출됨", "zh": "已提交"},
    "paid": {"en": "Paid on {date}", "ko": "{date} 지급 완료", "zh": "已于 {date} 支付"},
    "approved": {"en": "Approved · Finance pays on {date}", "ko": "승인 · 재무팀 {date} 지급 예정", "zh": "已批准 · 财务将于 {date} 支付"},
    "draft": {"en": "Draft", "ko": "임시 저장", "zh": "草稿"},
    "returned": {"en": "Returned for correction", "ko": "보완 요청", "zh": "已退回修改"},
    "rejected": {"en": "Rejected", "ko": "거절됨", "zh": "已拒绝"},
}


def stage_of(r):
    if r["status"] == "submitted":
        p = db.q1("""SELECT a.label, u.name FROM approvals a JOIN users u ON u.id=a.approver_id
                     WHERE a.report_id=? AND a.decision IS NULL ORDER BY a.step DESC LIMIT 1""", r["id"])
        return i18n.fmt(STAGE["review"], label=i18n.w(p["label"]), name=p["name"]) if p else i18n.pick(STAGE["submitted"])
    if r["status"] == "approved":
        pay = rules.expected_payment(rules.parse_date(r["decided_at"]))
        return i18n.fmt(STAGE["approved"], date=pay.isoformat())
    if r["status"] == "paid":
        return i18n.fmt(STAGE["paid"], date=(r.get("paid_at") or "")[:10])
    return i18n.pick(STAGE[r["status"]]) if r["status"] in STAGE else r["status"]


def can_view(r, user):
    if user["role"] in ("admin", "executive", "finance", "auditor") or r["user_id"] == user["id"]:
        return True
    return bool(db.q1("SELECT id FROM approvals WHERE report_id=? AND (approver_id=? OR on_behalf_of=? OR escalated_from=?)",
                      r["id"], user["id"], user["id"], user["id"]))


def report_out(r, viewer, full=False):
    """A report for the viewer; the employee reads the checks in their own voice, approvers and Finance read about them."""
    with rules.voice("approver" if viewer and viewer.get("id") != r["user_id"] else "employee"):
        return _report_out(r, viewer, full)


def _report_out(r, viewer, full=False):
    r = dict(r)
    owner = db.q1("SELECT u.name, d.name AS department FROM users u LEFT JOIN departments d ON d.id=u.department_id WHERE u.id=?", r["user_id"])
    r["employee"], r["department"] = owner["name"], owner["department"]
    r["stage"] = stage_of(r)
    editable = r["status"] in ("draft", "returned")
    if editable:
        pre = precheck(r)
        r["total_krw"] = pre["total_krw"]
    else:
        pre = db.jload(r["ai_checks"], {})
    raw_pre = pre
    pre = rules.localize_pre(pre)
    r["ai_checks"] = None
    r["precheck"] = pre if full else {k: pre.get(k) for k in ("verdict", "errors", "warnings", "total_krw")}
    if r["status"] in ("approved", "paid") and r["decided_at"]:
        pay = rules.expected_payment(rules.parse_date(r["decided_at"]))
        r["payment_date"], r["paid"] = (r["paid_at"] or pay.isoformat())[:10], r["status"] == "paid"
    r["payout_krw"] = r["payout_krw"] if r["status"] == "paid" and r.get("payout_krw") is not None else payout_of({**r, "total_krw": pre.get("total_krw") or r.get("total_krw")})
    r["corporate_krw"] = pre.get("corporate_krw") if editable else db.val(
        "SELECT COALESCE(SUM(amount_krw),0) FROM expenses WHERE report_id=? AND payment='corporate'", r["id"]) or 0
    if full:
        r["expenses"] = report_expenses(r["id"])
        r["approvals"] = db.q("""SELECT a.*, u.name AS approver, u.title AS approver_title, b.name AS behalf_name, x.name AS escalated_from_name
                                 FROM approvals a LEFT JOIN users u ON u.id=a.approver_id LEFT JOIN users b ON b.id=a.on_behalf_of
                                 LEFT JOIN users x ON x.id=a.escalated_from WHERE a.report_id=? ORDER BY a.id""", r["id"])
        mine = next((a for a in r["approvals"] if a["approver_id"] == viewer["id"] and a["decision"] is None), None)
        r["my_approval_id"] = mine["id"] if mine else None
        r["can_edit"] = editable and r["user_id"] == viewer["id"]
        if r["status"] == "draft" and not r.get("advance_status"):
            from . import finance                      # local import: finance imports services
            r["advance_too_late"] = finance.too_late(r)
        from . import trips
        t = trips.by_code(r.get("preapproval"))
        if t and t["status"] == "approved" and t["user_id"] == r["user_id"] and t["est_total"]:
            pd = rules.per_diem(r)["total_krw"]
            r["budget"] = trips.budget_vs_actual(t, r, r["expenses"], pd)
        if viewer["id"] != r["user_id"] and r["status"] in ("submitted", "approved", "paid", "returned"):
            from . import budgets                    # what approving it does to the cost center's annual budget
            r["budget_impact"] = budgets.for_report({**r, "total_krw": r.get("total_krw")})
        if r["status"] != "draft":
            r["ai"] = {"rec": r["ai_rec"], "summary": summary_for(r, raw_pre, owner["name"]) if raw_pre else r["ai_summary"], "feedback": r["ai_feedback"]}
    for k in ("ai_rec", "ai_summary"):
        if not full:
            r.pop(k, None)
    return r


def overdue(created_at: str, now=None) -> int:
    """Business days waiting (§3.1: 3 business days per approver)."""
    try:
        start = dt.datetime.fromisoformat(created_at)
    except (TypeError, ValueError):
        return 0
    return rules.business_days_between(start, now or db.now())
