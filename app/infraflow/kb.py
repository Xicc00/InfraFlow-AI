"""Knowledge base: document ingestion (md / txt / pdf / docx), chunking and retrieval (RAG step 1).

Retrieval is a transparent keyword ranker with a company glossary and synonyms — no vector database needed for
one-department pilots, and every match can be shown to the user ("why did the AI answer this?").
"""
import io
import re

from . import db, i18n

STOP = set("""a an the is are am be to of in on for at by and or i my me we our you your it its this that what when
where which who how can do does did need needs should would will with from as if than then about any much many there
have has get""".split())
SYN = {"hotel": ["accommodation"], "hotels": ["accommodation"], "stay": ["accommodation"], "flight": ["air", "flights", "airfare"],
       "fly": ["air"], "plane": ["air"], "deadline": ["submission", "submitted", "days"], "submit": ["submission", "submitted"],
       "approve": ["approval", "approver"], "approves": ["approval", "approver"], "approval": ["approvers"],
       "meal": ["per", "diem"], "meals": ["per", "diem"], "lunch": ["per", "diem"], "dinner": ["entertainment", "meal"],
       "client": ["entertainment"], "cab": ["taxi"], "paid": ["payroll", "reimbursement"], "pay": ["payroll", "reimbursement"],
       "money": ["reimbursement", "payroll"], "receipt": ["receipts"], "lost": ["missing"], "car": ["personal"]}
HEAD_RE = re.compile(r"(?m)^(#{2,3})\s+(.+?)\s*$")
SEC_RE = re.compile(r"^§\s?(\d+)")


def chunk_markdown(text: str):
    """Split on ## / ### headings. '## §5 Accommodation' gets the citation tag §5."""
    parts, last, last_title = [], None, None
    for m in HEAD_RE.finditer(text):
        if last is not None:
            parts.append((last_title, text[last:m.start()].strip()))
        last, last_title = m.start(), m.group(2).strip()
    if last is not None:
        parts.append((last_title, text[last:].strip()))
    out = []
    for i, (title, body) in enumerate(parts):
        sm = SEC_RE.match(title)
        ref = f"§{sm.group(1)}" if sm else None
        out.append({"title": SEC_RE.sub("", title).strip() if sm else title, "ref": ref, "text": body})
    return out


def chunk_plain(text: str, size: int = 900):
    paras = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    out, buf = [], ""
    for p in paras:
        if buf and len(buf) + len(p) > size:
            out.append(buf)
            buf = ""
        buf = (buf + "\n\n" + p).strip()
    if buf:
        out.append(buf)
    return [{"title": c.split("\n")[0][:80], "ref": None, "text": c} for c in out]


def extract_text(filename: str, data: bytes) -> str:
    name = filename.lower()
    if name.endswith(".pdf"):
        from pypdf import PdfReader
        r = PdfReader(io.BytesIO(data))
        return "\n\n".join((p.extract_text() or "") for p in r.pages)
    if name.endswith(".docx"):
        import docx
        d = docx.Document(io.BytesIO(data))
        lines = []
        for p in d.paragraphs:
            t = p.text.strip()
            if not t:
                continue
            style = (p.style.name or "").lower() if p.style is not None else ""
            lines.append(("## " + t) if style.startswith("heading") else t)
        for t in d.tables:
            for row in t.rows:
                lines.append("| " + " | ".join(c.text.strip() for c in row.cells) + " |")
        return "\n\n".join(lines)
    return data.decode("utf-8", errors="replace")


def add_document(title: str, filename: str, kind: str, text: str, user_id=None) -> int:
    chunks = chunk_markdown(text) if HEAD_RE.search(text) else chunk_plain(text)
    if not chunks:
        raise ValueError("No readable text found in this file.")
    ts = db.now_s()
    with db.tx() as c:
        cur = c.execute("INSERT INTO documents(title,filename,kind,chunks,chars,uploaded_by,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?)",
                        (title, filename, kind, len(chunks), len(text), user_id, ts, ts))
        doc_id = cur.lastrowid
        for i, ch in enumerate(chunks):
            ref = ch["ref"] or f"D{doc_id}.{i + 1}"
            c.execute("INSERT INTO chunks(doc_id,ref,title,text,ord) VALUES(?,?,?,?,?)", (doc_id, ref, ch["title"], ch["text"], i))
    return doc_id


def faq_doc_id(user_id=None) -> int:
    r = db.q1("SELECT id FROM documents WHERE kind='faq'")
    if r:
        return r["id"]
    ts = db.now_s()
    return db.insert("documents", title="Admin FAQ (published from answered tickets)", filename="", kind="faq",
                     chunks=0, chars=0, uploaded_by=user_id, created_at=ts, updated_at=ts)


def add_faq(question: str, answer: str, user_id=None, source_ticket=None) -> int:
    doc_id = faq_doc_id(user_id)
    n = (db.val("SELECT COUNT(*) FROM chunks WHERE doc_id=?", doc_id) or 0) + 1
    ref = f"FAQ-{n}"
    text = f"Q: {question.strip()}\nA: {answer.strip()}" + (f"\n(Answered by the Admin desk, ticket #{source_ticket})" if source_ticket else "")
    cid = db.insert("chunks", doc_id=doc_id, ref=ref, title=question.strip()[:160], text=text, ord=n)
    db.ex("UPDATE documents SET chunks=(SELECT COUNT(*) FROM chunks WHERE doc_id=?), chars=chars+?, updated_at=? WHERE id=?",
          doc_id, len(text), db.now_s(), doc_id)
    return cid


def active_chunks():
    return db.q("""SELECT c.id,c.ref,c.title,c.text,c.doc_id,d.title AS doc_title,d.kind FROM chunks c
                   JOIN documents d ON d.id=c.doc_id WHERE d.status='active' ORDER BY d.kind='faq', d.id, c.ord""")


def glossary(chunks):
    """Rows of any markdown table inside a chunk titled '...Glossary...': term | alt / alt | alt | meaning."""
    out = []
    for ch in chunks:
        if "glossary" not in (ch["title"] or "").lower():
            continue
        for line in ch["text"].split("\n"):
            if not line.startswith("|") or "---" in line:
                continue
            cells = [x.strip() for x in line.strip().strip("|").split("|")]
            if len(cells) < 2 or cells[0].lower().startswith("policy term"):
                continue
            alts = [cells[0]] + [a for c in cells[1:-1] if len(cells) > 2 for a in c.split("/")]
            out.append({"term": cells[0], "alts": [a.strip().lower() for a in alts if a.strip()],
                        "chunk_id": ch["id"], "aka": " · ".join(cells[1:-1]) if len(cells) > 2 else ""})
    return out


def tokens(question: str, gloss):
    low = question.lower()
    toks = [t for t in re.findall(r"[a-z0-9]+", low) if t not in STOP and len(t) > 1]
    hits = []
    for g in gloss:
        m = next((a for a in g["alts"] if len(a) > 2 and a in low), None)
        if m:
            toks += g["term"].lower().split()
            hits.append({**g, "matched": m})
    for t in list(toks):
        toks += SYN.get(t, [])
    seen, uniq = set(), []
    for t in toks:
        if t not in seen:
            seen.add(t)
            uniq.append(t)
    return uniq, hits


def retrieve(question: str, k: int = 4):
    chunks = active_chunks()
    gloss = glossary(chunks)
    gloss_ids = {g["chunk_id"] for g in gloss}
    toks, hits = tokens(question, gloss)
    scored = []
    for ch in chunks:
        if ch["id"] in gloss_ids:
            continue
        low, tl = ch["text"].lower(), (ch["title"] or "").lower()
        sc = sum((1 if t in low else 0) + (2 if t in tl else 0) for t in toks)
        if ch["kind"] == "faq" and sc:
            sc += 1   # admin-approved answers win ties
        scored.append((sc, ch))
    scored.sort(key=lambda x: -x[0])
    top = [dict(c, score=s) for s, c in scored if s > 0][:k]
    fallback = not top
    if fallback:   # e.g. a Korean or Chinese question: give the model everything (within a budget)
        budget, top = 16000, []
        for _, c in scored:
            if budget - len(c["text"]) < 0:
                break
            budget -= len(c["text"])
            top.append(dict(c, score=0))
    glos = [c for c in chunks if c["id"] in gloss_ids]
    return {"chunks": top + glos, "fallback": fallback, "tokens": toks, "glossary_hits": hits,
            "topic": "" if fallback else (top[0]["ref"] if top[0]["kind"] == "policy" else ("FAQ" if top[0]["kind"] == "faq" else top[0]["doc_title"]))}


def sentences(text: str):
    out = []
    for line in text.split("\n"):
        line = line.strip()
        if not line or line.startswith("#") or set(line) <= set("|-: "):
            continue
        if line.startswith("|"):
            line = " — ".join(c.strip() for c in line.strip("|").split("|") if c.strip())
        out += [s.strip() for s in re.split(r"(?<=[.!?])\s+(?=[A-Z0-9])", line) if s.strip()]
    return out


def extractive_answer(question: str, r):
    """Offline mode: quote the best-matching policy lines instead of generating text."""
    if r["fallback"]:
        return None
    toks = set(r["tokens"])
    best = []
    for ch in r["chunks"][:2]:
        if "glossary" in (ch["title"] or "").lower():
            continue
        for s in sentences(ch["text"]):
            words = set(re.findall(r"[a-z0-9]+", s.lower()))
            sc = len(words & toks)
            if sc:
                best.append((sc, s, ch["ref"]))
    if not best:
        return None
    best.sort(key=lambda x: -x[0])
    lines, used = [], set()
    for sc, s, ref in best[:3]:
        if s in used:
            continue
        used.add(s)
        clean = re.sub(r"\*\*|`", "", s)
        lines.append(f"- {clean} ({ref})")
    gl = r["glossary_hits"]
    note = ""
    if gl:
        g = gl[0]
        if g["matched"] != g["term"].lower():
            note = "\n\n" + i18n.fmt(EXTRACT["note"], m=g["matched"], t=g["term"])
    return i18n.pick(EXTRACT["head"]) + "\n" + "\n".join(lines) + note


EXTRACT = {"head": {"en": "Here is what the policy says:", "ko": "규정 원문은 다음과 같습니다:", "zh": "政策原文如下："},
           "note": {"en": "Note: \"{m}\" is called the **{t}** in Finance terms (§13).",
                    "ko": "참고: \"{m}\"은(는) 재무 용어로 **{t}**라고 합니다 (§13).",
                    "zh": "注：“{m}”在财务术语中叫作 **{t}**（§13）。"}}


NOT_FOUND = "I couldn't find this in the company policies. Send it to the Admin desk with the button below — they will answer you and can add it to the FAQ."
NOT_FOUND_T = {"ko": "회사 규정에서 이 내용을 찾을 수 없습니다. 아래 버튼으로 관리팀 데스크에 보내 주세요 — 관리팀이 답하고 FAQ에 추가할 수 있습니다.",
               "zh": "在公司政策中找不到这个问题的答案。请用下面的按钮发给行政服务台——他们会回复你，并可以加入 FAQ。"}


def not_found() -> str:
    return NOT_FOUND_T.get(i18n.lang(), NOT_FOUND)
NOT_FOUND_RE = re.compile(r"couldn.t find this|찾을 수 없|找不到|未找到|没有找到", re.I)
