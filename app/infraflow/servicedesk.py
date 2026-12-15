"""General-affairs requests (purchase, office supplies, certificates, facilities…) on forms the Admin desk defines.

A request type has fields (text, long text, number, date, choice, yes/no) and an approval route: none, the Direct
Manager, or the Direct Manager then the Department Head. A request goes through the route, then to the Admin desk, who
starts it and closes it with a note and, if needed, a file (the certificate, a quote, a photo of the repair).

    approval → (approved) → open → in_progress → done
             ↘ rejected            ↘ rejected (by the Admin desk, with the reason)
    the employee can cancel until the Admin desk has finished it"""
import json
import re

from . import ai, db, i18n, notify, services

ROUTES = {"none": [], "manager": ["manager"], "manager_head": ["manager", "head"]}
ROUTE_LABEL = {"manager": "Direct Manager", "head": "Department Head"}
FIELD_TYPES = ("text", "textarea", "number", "date", "select", "checkbox")
OPEN = ("approval", "open", "in_progress")
MAX_FIELDS = 15

# the forms a new company starts with (the Admin desk can change them, switch them off or add its own)
TEMPLATES = [
    {"key": "purchase", "name": "Purchase request", "icon": "cart", "approval": "manager_head", "sla_days": 5,
     "description": "Equipment, software or services the team needs to buy. The Admin desk orders it after the approvals.",
     "keywords": "buy purchase order equipment monitor laptop software license 구매 구입 장비 모니터 노트북 소프트웨어 购买 采购 设备 显示器 笔记本 软件",
     "fields": [{"key": "item", "label": "What to buy", "type": "text", "required": True},
                {"key": "quantity", "label": "Quantity", "type": "number", "required": True},
                {"key": "cost", "label": "Estimated cost (KRW)", "type": "number", "required": True},
                {"key": "reason", "label": "Why it is needed", "type": "textarea", "required": True},
                {"key": "needed_by", "label": "Needed by", "type": "date", "required": False},
                {"key": "link", "label": "Link or vendor quote", "type": "text", "required": False}]},
    {"key": "supplies", "name": "Office supplies", "icon": "pencil", "approval": "none", "sla_days": 2,
     "description": "Stationery, printer paper, toner and other everyday supplies from the supply room.",
     "keywords": "supplies stationery pen paper toner notebook 사무용품 문구 볼펜 용지 토너 办公用品 文具 笔 纸 硒鼓",
     "fields": [{"key": "items", "label": "Items and quantities", "type": "textarea", "required": True},
                {"key": "location", "label": "Deliver to (desk or room)", "type": "text", "required": False}]},
    {"key": "certificate", "name": "Certificate of employment (재직증명서)", "icon": "file", "approval": "none", "sla_days": 1,
     "description": "A certificate of employment or career certificate, as a PDF or on paper.",
     "keywords": "certificate employment career proof visa bank 재직증명서 경력증명서 증명서 在职证明 工作证明 证明",
     "fields": [{"key": "kind", "label": "Certificate", "type": "select", "required": True,
                 "options": ["Certificate of employment (재직증명서)", "Career certificate (경력증명서)"]},
                {"key": "purpose", "label": "Purpose (e.g. visa, bank loan)", "type": "text", "required": True},
                {"key": "language", "label": "Language", "type": "select", "required": True, "options": ["Korean", "English"]},
                {"key": "copies", "label": "Copies", "type": "number", "required": False},
                {"key": "delivery", "label": "Delivery", "type": "select", "required": True, "options": ["PDF", "Paper"]}]},
    {"key": "facility", "name": "Facility repair or booking", "icon": "wrench", "approval": "none", "sla_days": 3,
     "description": "Something broken in the office (light, air conditioning, door, desk) or a room to book for an event.",
     "keywords": "repair broken fix light air conditioning heating door leak room facility 수리 고장 시설 에어컨 난방 조명 문 누수 维修 坏了 设施 空调 灯 门 漏水",
     "fields": [{"key": "location", "label": "Where (floor, room)", "type": "text", "required": True},
                {"key": "problem", "label": "What is the problem or the booking", "type": "textarea", "required": True},
                {"key": "urgency", "label": "Urgency", "type": "select", "required": True, "options": ["Normal", "Urgent (safety or work stopped)"]}]},
    {"key": "business_cards", "name": "Business cards", "icon": "card", "approval": "manager", "sla_days": 7,
     "description": "New or reprinted business cards (명함).",
     "keywords": "business card name card 명함 名片",
     "fields": [{"key": "name_ko", "label": "Name in Korean", "type": "text", "required": True},
                {"key": "name_en", "label": "Name in English", "type": "text", "required": True},
                {"key": "title", "label": "Title on the card", "type": "text", "required": True},
                {"key": "boxes", "label": "Boxes (100 cards each)", "type": "number", "required": True}]},
]


# ---------------------------------------------------------------- request types
def clean_type(b, old=None):
    """Validated columns of a request type from the Admin desk's form."""
    old = old or {}
    name = str(b.get("name", old.get("name")) or "").strip()[:80]
    if len(name) < 3:
        raise ValueError("Give the form a name.")
    approval = b.get("approval", old.get("approval") or "none")
    if approval not in ROUTES:
        raise ValueError("Unknown approval route.")
    raw = b.get("fields", None)
    fields = clean_fields(raw) if raw is not None else json.loads(old.get("fields") or "[]")
    if not fields:
        raise ValueError("A form needs at least one field.")
    try:
        sla = max(0, min(60, int(b.get("sla_days", old.get("sla_days")) or 0)))
    except (TypeError, ValueError):
        sla = 0
    return {"name": name, "description": str(b.get("description", old.get("description")) or "").strip()[:400],
            "keywords": str(b.get("keywords", old.get("keywords")) or "").strip()[:400], "approval": approval,
            "fields": json.dumps(fields, ensure_ascii=False), "sla_days": sla, "icon": str(b.get("icon", old.get("icon")) or "form")[:20],
            "active": 1 if b.get("active", old.get("active", 1)) else 0}


def clean_fields(raw):
    if not isinstance(raw, list) or len(raw) > MAX_FIELDS:
        raise ValueError(f"A form has 1 to {MAX_FIELDS} fields.")
    out, keys = [], set()
    for i, f in enumerate(raw):
        label = str((f or {}).get("label") or "").strip()[:80]
        if not label:
            raise ValueError("Every field needs a label.")
        kind = f.get("type") if f.get("type") in FIELD_TYPES else "text"
        key = re.sub(r"[^a-z0-9_]", "", str(f.get("key") or "").lower())[:30] or f"f{i + 1}"
        while key in keys:
            key += "_"
        keys.add(key)
        field = {"key": key, "label": label, "type": kind, "required": bool(f.get("required"))}
        if kind == "select":
            opts = [str(o).strip()[:80] for o in (f.get("options") or []) if str(o).strip()][:20]
            if len(opts) < 2:
                raise ValueError("A choice field needs at least two options.")
            field["options"] = opts
        out.append(field)
    return out


def type_out(t):
    return {**t, "fields": json.loads(t["fields"] or "[]"), "route": [ROUTE_LABEL[r] for r in ROUTES.get(t["approval"], [])]}


def types(active_only=True):
    rows = db.q("SELECT * FROM request_types" + (" WHERE active=1" if active_only else "") + " ORDER BY sort, id")  # nosec B608 # fixed text only
    return [type_out(t) for t in rows]


def seed_types(user_id=None):
    """The starting forms, once per company (called at startup under the startup lock)."""
    if db.val("SELECT COUNT(*) FROM request_types"):
        return
    for i, t in enumerate(TEMPLATES):
        db.insert("request_types", key=t["key"], name=t["name"], description=t["description"], keywords=t["keywords"], icon=t["icon"],
                  fields=json.dumps(t["fields"], ensure_ascii=False), approval=t["approval"], sla_days=t["sla_days"], active=1, sort=i,
                  created_by=user_id, created_at=db.now_s(), updated_at=db.now_s())


def seed_demo(uid):
    """The demo company's requests: a certificate done, a purchase half-way through its approvals, a repair on the desk."""
    seed_types()
    tid = {t["key"]: t for t in db.q("SELECT * FROM request_types")}
    user = lambda k: db.q1("SELECT * FROM users WHERE id=?", uid[k])   # noqa: E731
    rid = create(user("minji"), tid["certificate"], {"kind": "Certificate of employment (재직증명서)", "purpose": "Japan visa application",
                                                      "language": "English", "copies": 1, "delivery": "PDF"})
    progress(db.q1("SELECT * FROM service_requests WHERE id=?", rid), user("soyeon"), "done",
             "Signed certificate sent to your e-mail as a PDF; the paper original is at the front desk if the embassy asks for it.")
    rid = create(user("minji"), tid["purchase"], {"item": "27-inch monitor for photo editing", "quantity": 1, "cost": 350000,
                                                   "reason": "Campaign visuals are checked on a laptop screen; colours are off."})
    r = db.q1("SELECT * FROM service_requests WHERE id=?", rid)
    if r["status"] == "approval" and r["approver_id"]:
        decide(r, db.q1("SELECT * FROM users WHERE id=?", r["approver_id"]), "approve", "Agreed, within the team budget.")
    create(user("daeho"), tid["facility"], {"location": "3F server room", "problem": "The air conditioning stops every afternoon; the room reaches 31 °C.",
                                             "urgency": "Urgent (safety or work stopped)"})
    create(user("hyejin"), tid["supplies"], {"items": "A4 paper ×5 reams, blue pens ×10", "location": "4F Operations"})


# ---------------------------------------------------------------- requests
ERR = {"number": {"en": "{label}: enter a number.", "ko": "{label}: 숫자를 입력하세요.", "zh": "{label}：请输入数字。"},
       "date": {"en": "{label}: enter a date.", "ko": "{label}: 날짜를 입력하세요.", "zh": "{label}：请输入日期。"},
       "option": {"en": "{label}: choose one of the options.", "ko": "{label}: 선택지 중 하나를 고르세요.", "zh": "{label}：请从选项中选择。"},
       "required": {"en": "{label}: this field is required.", "ko": "{label}: 필수 항목입니다.", "zh": "{label}：此项为必填。"}}


def _err(kind, f):
    return ValueError(i18n.fmt(ERR[kind], label=i18n.w(f["label"])))


def clean_values(t, raw):
    """The employee's answers, checked against the form."""
    raw = raw if isinstance(raw, dict) else {}
    out = {}
    for f in json.loads(t["fields"] or "[]"):
        v = raw.get(f["key"])
        if f["type"] == "checkbox":
            v = bool(v)
        elif f["type"] == "number":
            if v in (None, ""):
                v = None
            else:
                try:
                    v = float(str(v).replace(",", ""))
                    v = int(v) if v == int(v) else v
                except ValueError:
                    raise _err("number", f)
                if v < 0:
                    raise _err("number", f)
        elif f["type"] == "date":
            v = str(v or "").strip()[:10] or None
            if v and not re.match(r"^\d{4}-\d{2}-\d{2}$", v):
                raise _err("date", f)
        elif f["type"] == "select":
            v = str(v or "").strip() or None
            if v and v not in f.get("options", []):
                raise _err("option", f)
        else:
            v = str(v or "").strip()[:2000 if f["type"] == "textarea" else 300] or None
        if f["required"] and v in (None, "", False) and f["type"] != "checkbox":
            raise _err("required", f)
        out[f["key"]] = v
    return out


def next_code():
    year = db.today().year
    n = db.val("SELECT COUNT(*) FROM service_requests WHERE code LIKE ?", f"SR-{year}-%") or 0
    while True:
        n += 1
        code = f"SR-{year}-{n:03d}"
        if not db.q1("SELECT id FROM service_requests WHERE code=?", code):
            return code


def title_of(t, values):
    """The form's name and the first thing written in it (a typed field before a chosen option)."""
    fields = json.loads(t["fields"] or "[]")
    order = [f for f in fields if f["type"] == "text"] + [f for f in fields if f["type"] == "textarea"] + [f for f in fields if f["type"] == "select"]
    first = next((str(values.get(f["key"])) for f in order if values.get(f["key"])), "")
    return (f"{t['name']} — {first}" if first else t["name"])[:160]


def create(user, t, raw_values, at=None):
    values = clean_values(t, raw_values)
    ts = (at or db.now()).isoformat(timespec="seconds")
    rid = db.insert("service_requests", **{"code": next_code(), "type_id": t["id"], "user_id": user["id"], "department_id": user["department_id"],
                                           "title": title_of(t, values), "answers": json.dumps(values, ensure_ascii=False), "status": "approval",
                                           "step": 0, "created_at": ts, "updated_at": ts, "seen": 1})
    db.audit(user["id"], "request", "service_request", rid, t["name"])
    advance(rid, at)
    return rid


def advance(rid, at=None, after_step=None):
    """Open the next approval step, or hand the request to the Admin desk when the route is done."""
    r = db.q1("SELECT * FROM service_requests WHERE id=?", rid)
    t = db.q1("SELECT * FROM request_types WHERE id=?", r["type_id"])
    route = ROUTES.get(t["approval"], [])
    start = 0 if after_step is None else after_step + 1
    for i in range(start, len(route)):
        uid = services.approver_for(route[i], r["department_id"], r["user_id"])
        if not uid:
            continue                                     # nobody in that role (or it is the requester): the step is skipped
        eff, behalf = services.effective_approver(uid, (at or db.now()).date(), r["user_id"])
        db.update("service_requests", rid, status="approval", step=i, approver_id=eff, on_behalf_of=behalf, updated_at=db.now_s())
        notify.send(eff, "request_approval", link="/approvals?tab=requests", at=at, code=r["code"], title=r["title"], employee=_name(r["user_id"]))
        return
    db.update("service_requests", rid, status="open", approver_id=None, on_behalf_of=None, updated_at=db.now_s())
    for a in db.q("SELECT id FROM users WHERE role='admin' AND active=1"):
        notify.send(a["id"], "request_new", link="/desk?tab=requests", at=at, code=r["code"], title=r["title"], employee=_name(r["user_id"]))


def _name(uid):
    u = db.q1("SELECT name FROM users WHERE id=?", uid)
    return u["name"] if u else ""


def decide(r, user, decision, comment=""):
    if r["status"] != "approval" or r["approver_id"] != user["id"]:
        raise PermissionError("This request is not waiting for you.")
    if decision not in ("approve", "reject"):
        raise ValueError("Unknown decision.")
    if decision == "reject" and len(comment.strip()) < 3:
        raise ValueError("Write the reason for the employee.")
    hist = json.loads(r["history"] or "[]") + [{"step": r["step"], "by": user["id"], "name": user["name"], "decision": decision,
                                                  "comment": comment.strip()[:500], "at": db.now_s()}]
    db.update("service_requests", r["id"], history=json.dumps(hist, ensure_ascii=False), updated_at=db.now_s())
    db.audit(user["id"], decision, "service_request", r["id"], comment[:200])
    if decision == "reject":
        db.update("service_requests", r["id"], status="rejected", approver_id=None, seen=0, done_at=db.now_s())
        notify.send(r["user_id"], "request_rejected", link="/requests?tab=forms", code=r["code"], title=r["title"], by=user["name"], comment=comment)
        return
    advance(r["id"], after_step=r["step"])


def progress(r, user, action, note="", file=None):
    """The Admin desk: start it, finish it (note and an optional file), or turn it down with the reason."""
    if action == "start":
        if r["status"] != "open":
            raise ValueError("Only an open request can be started.")
        db.update("service_requests", r["id"], status="in_progress", assignee_id=user["id"], updated_at=db.now_s())
    elif action in ("done", "reject"):
        if r["status"] not in ("open", "in_progress"):
            raise ValueError("This request is not with the Admin desk.")
        if action == "reject" and len(note.strip()) < 3:
            raise ValueError("Write the reason for the employee.")
        db.update("service_requests", r["id"], status="done" if action == "done" else "rejected", assignee_id=r["assignee_id"] or user["id"],
                  result_note=note.strip()[:2000] or None, result_file=file, done_at=db.now_s(), updated_at=db.now_s(), seen=0)
        notify.send(r["user_id"], "request_done" if action == "done" else "request_rejected", link="/requests?tab=forms", code=r["code"],
                    title=r["title"], by=user["name"], comment=note)
    else:
        raise ValueError("Unknown action.")
    db.audit(user["id"], action, "service_request", r["id"], note[:200])


def request_out(r, viewer=None, full=False):
    t = db.q1("SELECT * FROM request_types WHERE id=?", r["type_id"]) or {"name": "?", "fields": "[]", "approval": "none", "icon": "form"}
    out = {k: r[k] for k in ("id", "code", "title", "status", "created_at", "updated_at", "done_at", "seen", "user_id", "step")}
    out.update(type_name=t["name"], type_icon=t.get("icon"), employee=_name(r["user_id"]), approver=_name(r["approver_id"]) if r["approver_id"] else None,
               behalf=_name(r["on_behalf_of"]) if r.get("on_behalf_of") else None, assignee=_name(r["assignee_id"]) if r.get("assignee_id") else None,
               step_label=ROUTE_LABEL.get((ROUTES.get(t["approval"], []) + [None] * 3)[r["step"] or 0]) if r["status"] == "approval" else None)
    if full:
        d = db.q1("SELECT name FROM departments WHERE id=?", r["department_id"])
        out.update(fields=json.loads(t["fields"] or "[]"), answers=json.loads(r["answers"] or "{}"), history=json.loads(r["history"] or "[]"),
                   result_note=r["result_note"], department=d["name"] if d else None, route=[ROUTE_LABEL[x] for x in ROUTES.get(t["approval"], [])],
                   result_url=services.receipt_url(r["result_file"]) if r.get("result_file") else None, result_file=r.get("result_file"))
        if viewer:
            out["can_decide"] = r["status"] == "approval" and r["approver_id"] == viewer["id"]
            out["can_cancel"] = r["user_id"] == viewer["id"] and r["status"] in OPEN
            out["can_work"] = viewer["role"] == "admin" and r["status"] in ("open", "in_progress")
    return out


def visible(r, user):
    from . import auth
    if r["user_id"] == user["id"] or r["approver_id"] == user["id"] or user["role"] == "admin" or user["role"] in auth.READ_ALL:
        return True
    return any(h.get("by") == user["id"] for h in json.loads(r["history"] or "[]"))


# ---------------------------------------------------------------- which form fits ("I need a new monitor")
def words(text):
    return {w for w in re.findall(r"[a-z0-9]+|[가-힣]+|[一-鿿]", (text or "").lower()) if len(w) > 1 or re.match(r"[一-鿿]", w)}


def suggest(text, user_id=None):
    """The form that fits what the employee wrote, with what can be filled in already. The AI picks and fills when it is
    on; otherwise the form whose keywords match best is picked (nothing filled)."""
    ts = types()
    if not ts or len((text or "").strip()) < 3:
        return None
    if ai.active() != "offline":
        try:
            return _suggest_ai(text, ts, user_id)
        except (ai.AIError, ValueError, KeyError, TypeError):
            pass
    q = words(text)
    best, score = None, 0
    for t in ts:
        kw = words(" ".join([t["name"], t.get("description") or "", t.get("keywords") or ""]))
        s = len(q & kw) + sum(1 for w in q for k in kw if len(w) >= 2 and len(k) >= 2 and (w in k or k in w) and w != k) * 0.5
        if s > score:
            best, score = t, s
    return {"type_id": best["id"], "values": {}, "by": "keywords"} if best and score >= 1 else None


def _suggest_ai(text, ts, user_id):
    forms = "\n".join(f"- id {t['id']}: {t['name']} — {t.get('description') or ''} Fields: "
                      + ", ".join(f"{f['key']} ({f['type']}{': ' + '/'.join(f['options']) if f.get('options') else ''})" for f in t["fields"]) for t in ts)
    prompt = f"""An employee describes what they need from the Admin desk. Pick the one form below that fits, and fill in only the
fields the text clearly answers (use the exact option text for choice fields; numbers as digits). If no form fits, answer {{"type_id": null}}.
Return JSON only: {{"type_id": number|null, "values": {{field_key: value}}}}.
{ai.UNTRUSTED_RULE}

Forms:
{forms}

What the employee wrote:
{ai.untrusted("request_text", ai.mask(text), 1500)}"""
    raw, _, _, _ = ai.complete(prompt, (), True, 300, user_id, interactive=True)
    data = ai.parse_json(raw)
    tid = data.get("type_id")
    t = next((x for x in ts if x["id"] == tid), None)
    if not t:
        return None
    vals = {}
    for f in t["fields"]:
        v = (data.get("values") or {}).get(f["key"])
        if v in (None, ""):
            continue
        if f["type"] == "select" and v not in f.get("options", []):
            continue
        vals[f["key"]] = v
    return {"type_id": t["id"], "values": vals, "by": "ai"}
