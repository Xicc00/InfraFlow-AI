"""Knowledge base: document ingestion (md / txt / pdf / docx), chunking and retrieval (RAG step 1).

Retrieval is hybrid and fully explainable ("why did the AI read this section?"):
1. BM25 keyword ranking over the sections (titles weigh more), with light English stemming and synonyms;
2. the company glossary (department words → Finance terms) and a Korean/Chinese term map (lexicon.py), so a Korean or
   Chinese question finds the English sections without any model;
3. optional semantic search with embedding vectors (embed.py), fused with the keyword ranking.
Only the best sections go to the model, so the knowledge base can grow without slowing answers down.
"""
import io
import math
import re

from . import config, db, embed, i18n, lexicon

STOP = set("""a an the is are am be been to of in on for at by and or i my me we our you your it its this that what when
where which who whom how can could do does did need needs should would will with from as if than then about any much many
there have has had get got may might must shall so not no yes also only just into out up down over under after before
please tell know want like use used using one two back bring take give put go come make let allow allowed ok okay possible way there""".split())
SYN = {"hotel": "accommodation", "stay": "accommodation", "room": "accommodation", "lodging": "accommodation",
       "flight": "air airline", "fly": "air flight", "plane": "air flight", "airfare": "air fare", "deadline": "submission",
       "submit": "submission", "late": "submission days", "approve": "approval approver", "approver": "approval chain",
       "meal": "per diem", "lunch": "per diem", "dinner": "entertainment", "breakfast": "per diem",
       "food": "per diem meal", "client": "entertainment", "customer": "client entertainment", "cab": "taxi", "uber": "taxi",
       "paid": "payroll reimbursement", "pay": "payroll reimbursement", "money": "reimbursement payroll",
       "refund": "reimbursement", "lost": "missing", "car": "personal rental", "drive": "personal car km",
       "train": "rail", "railway": "rail", "ktx": "rail", "srt": "rail", "card": "corporate", "visa": "visa",
       "cancel": "cancellation change fee", "cancelled": "cancellation", "noshow": "no-show", "reschedule": "change",
       "conference": "registration seminar", "seminar": "conference", "expo": "trade show", "fair": "trade show",
       "sick": "illness medical", "ill": "illness medical", "hospital": "medical illness", "doctor": "medical",
       "injured": "medical emergency", "passed": "death condolence", "died": "death condolence", "die": "death condolence", "father": "parent", "morning": "06 early", "dawn": "06", "midnight": "night 22", "evening": "night 22", "pm": "night", "mother": "parent", "dad": "parent", "mom": "parent", "son": "child", "daughter": "child", "accident": "emergency", "family": "companion", "wife": "companion",
       "husband": "companion", "partner": "companion", "vacation": "personal days leave", "holiday": "personal days leave",
       "weekend": "personal days", "present": "gift", "pub": "bars", "tip": "tips", "gratuity": "tips",
       "stationery": "office supplies", "pen": "office supplies", "printer": "office supplies", "badge": "access card",
       "guest": "visitors", "wedding": "congratulatory", "funeral": "condolence", "death": "condolence", "baby": "birth",
       "parcel": "courier", "package": "courier", "delivery": "courier", "repair": "broken", "fix": "broken",
       "laptop": "it help desk", "booze": "alcohol", "wine": "alcohol", "beer": "alcohol", "exchange": "currency rate",
       "dollar": "currency usd", "yen": "currency jpy", "advance": "travel", "prepayment": "advance"}
HEAD_RE = re.compile(r"(?m)^(#{2,3})\s+(.+?)\s*$")
SEC_RE = re.compile(r"^(?:§\s?(\d+)|([A-Z]{1,4}-\d+))\b\.?\s*")   # "§5 Accommodation" → §5 · "GA-3 Business Cards" → GA-3
WORD_RE = re.compile(r"[a-z0-9]+(?:-[a-z]+)?")
# Korean and Chinese have no spaces between words that a keyword index could use: overlapping two-character pieces
# ("숙박비" → 숙박, 박비; "住宿费" → 住宿, 宿费) let a document written in Korean or Chinese be found by keywords alone.
CJK_RE = re.compile(r"[\uac00-\ud7a3]+|[\u3400-\u4dbf\u4e00-\u9fff]+")
CJK_STOP = {"얼마", "마인", "인가", "가요", "나요", "어떻", "떻게", "무엇", "엇인", "있나", "있어", "어요", "습니", "니다", "니까", "해야",
            "하나", "되나", "는지", "은지", "할까", "까요", "주세", "세요", "알려", "려주", "什么", "怎么", "多少", "可以", "是否", "请问",
            "一下", "需要", "我们", "我的", "如果", "的话"}


def cjk_grams(text: str):
    out = []
    for run in CJK_RE.findall(text or ""):
        grams = [run] if len(run) == 1 else [run[i:i + 2] for i in range(len(run) - 1)]
        out += [g for g in grams if g not in CJK_STOP]
    return out


def stem(w: str) -> str:
    """Tiny suffix stripper so 'hotels', 'approved' and 'booking' meet 'hotel', 'approve' and 'book'."""
    if len(w) <= 3 or not w.isalpha():
        return w
    for suf, rep, n in (("ies", "y", 5), ("ied", "y", 5), ("ing", "", 6), ("ed", "", 5), ("es", "", 5), ("s", "", 4)):
        if w.endswith(suf) and len(w) >= n and not (suf == "s" and w[-2] in "su") and not (suf == "es" and w[-3] not in "sxzh"):
            w = w[: len(w) - len(suf)] + rep
            break
    if len(w) > 4 and w[-1] == w[-2] and w[-1] in "lptnmgdrb":
        w = w[:-1]
    if len(w) > 4 and w.endswith("e"):
        w = w[:-1]
    return w


def words(text: str):
    return [stem(t) for t in WORD_RE.findall(text.lower()) if t not in STOP and (len(t) > 1 or t.isdigit())] + cjk_grams(text)


INTRO_TITLE = "About this document"
INTRO_WEIGHT = 0.6      # the text before the first section (owner, effective date, help desk) only wins when nothing else matches


def chunk_markdown(text: str):
    """Split on ## / ### headings. '## §5 Accommodation' gets the citation tag §5. Text before the first heading
    (owner, effective date, contact) is kept too, as an "About this document" section at the end."""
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
        ref = (f"§{sm.group(1)}" if sm.group(1) else sm.group(2)) if sm else None
        out.append({"title": SEC_RE.sub("", title).strip() if sm else title, "ref": ref, "text": body})
    first = HEAD_RE.search(text)
    intro = text[:first.start()] if first else ""
    intro = re.sub(r"(?m)^#\s.*$|^>\s?|^-{3,}\s*$", "", intro).strip()
    if len(intro) >= 40:
        out.append({"title": INTRO_TITLE, "ref": None, "intro": True, "text": "## " + INTRO_TITLE + "\n\n" + intro})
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


MAX_PAGES = 400                 # a policy manual, not a book scan
MAX_UNPACKED = 60 * 1024 * 1024
MAX_TEXT = 2_000_000            # characters kept from one document


def _cap(text: str) -> str:
    if len(text) > MAX_TEXT:
        raise ValueError("more than 2 million characters of text — split the document")
    return text


def extract_text(filename: str, data: bytes) -> str:
    name = filename.lower()
    if name.endswith(".pdf"):
        from pypdf import PdfReader
        if not data.startswith(b"%PDF"):
            raise ValueError("not a PDF file")
        r = PdfReader(io.BytesIO(data))
        if len(r.pages) > MAX_PAGES:
            raise ValueError(f"more than {MAX_PAGES} pages — split the document")
        return _cap("\n\n".join((p.extract_text() or "") for p in r.pages))
    if name.endswith(".docx"):
        import docx
        import zipfile
        if not data.startswith(b"PK"):
            raise ValueError("not a Word (.docx) file")
        with zipfile.ZipFile(io.BytesIO(data)) as z:       # a small file that unpacks to gigabytes (zip bomb) is refused
            if sum(i.file_size for i in z.infolist()) > MAX_UNPACKED:
                raise ValueError("the file unpacks to more than 60 MB")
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
        return _cap("\n\n".join(lines))
    return _cap(data.decode("utf-8", errors="replace"))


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
            ref = ch["ref"] or (f"D{doc_id}.0" if ch.get("intro") else f"D{doc_id}.{i + 1}")
            c.execute("INSERT INTO chunks(doc_id,ref,title,text,ord) VALUES(?,?,?,?,?)", (doc_id, ref, ch["title"], ch["text"], i))
    embed.index_async(active_chunks)
    return doc_id


_BASIS = {"mtime": None, "map": {}, "titles": {}, "intro": ""}
BASIS_FILES = ("policy.md", "ga_guide.md")


def basis():
    """Section-by-section sources for the demo documents (seed/policy_basis.md). Shown to reviewers, never to the model."""
    path = config.SEED_DIR / "policy_basis.md"
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return _BASIS
    if _BASIS["mtime"] != mtime:
        text = path.read_text(encoding="utf-8")
        parts = re.split(r"(?m)^## ", text)
        out, titles = {}, {}
        for part in parts[1:]:
            title, _, body = part.partition("\n")
            m = SEC_RE.match(title.strip())
            key = (f"§{m.group(1)}" if m.group(1) else m.group(2)) if m else title.strip()
            out[key], titles[key] = body.strip(), SEC_RE.sub("", title.strip()).strip() if m else title.strip()
        _BASIS.update(mtime=mtime, map=out, titles=titles, intro=parts[0].strip())
    return _BASIS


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
    embed.index_async(active_chunks)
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
            home = re.search(r"§\s?(\d+)", cells[-1]) if len(cells) > 2 else None
            out.append({"term": cells[0], "alts": [a.strip().lower() for a in alts if a.strip()], "home": f"§{home.group(1)}" if home else "",
                        "chunk_id": ch["id"], "aka": " · ".join(cells[1:-1]) if len(cells) > 2 else ""})
    return out


def tokens(question: str, gloss):
    """English words of the question (stemmed) + glossary terms + synonyms + the English words for Korean/Chinese terms."""
    low = question.lower()
    raw = [t for t in WORD_RE.findall(low) if t not in STOP and (len(t) > 1 or t.isdigit())]
    tr_words, translated = lexicon.translate(question)
    both = low + " | " + " ".join(tr_words).lower()
    hits = []
    for g in gloss:
        # department words first: "cost center code … my team calls it a budget code" is a glossary question
        m = next((a for a in g["alts"][1:] + g["alts"][:1] if len(a) > 2 and re.search(r"(?<![a-z])" + re.escape(a) + r"(?:s|es)?(?![a-z])", both)), None)
        if m:
            raw += g["term"].lower().split()
            shown = m if m in low else next((h["term"] for h in translated if m in h["to"].lower()), m)
            # a department word ("budget code", "예산 코드") rather than the Finance term itself → the glossary is the answer
            dept_word = (m != g["term"].lower() and (" " in m or len(m) >= 8)) or bool(DEFINE_RE.search(question))
            hits.append({**g, "matched": shown, "dept_word": dept_word})
    # concepts: one per English word of the question (with its synonyms) and one per Korean/Chinese term.
    # Place names ("London", "Busan") are details of the question, not its subject: they are marked with a "@" member.
    proper = {w.lower() for w in re.findall(r"(?<=[a-z,;:] )([A-Z][a-z]+)", question)}
    groups = [{stem(t)} | {stem(x) for x in SYN.get(t, "").split()} | ({"@"} if t in proper else set()) for t in raw]
    # a Korean/Chinese term is one concept, met by its English words (English documents) or its own characters
    groups += [({stem(x) for x in h["to"].lower().split()} - STOP) | set(cjk_grams(h["term"])) for h in translated]
    rest = question
    for h in translated:
        rest = rest.replace(h["term"], " ")
    # other Korean/Chinese words: a concept only where some document is written in that language ("?" = drop if unknown)
    groups += [set(g) | {"?"} for run in CJK_RE.findall(rest) if (g := cjk_grams(run))]
    raw += cjk_grams(question)
    raw += [w.lower() for w in tr_words]
    for t in list(raw):
        raw += SYN.get(t, "").split()
    seen, uniq = set(), []
    for t in raw:
        st = stem(t)
        if st and st not in seen and st not in STOP:
            seen.add(st)
            uniq.append(st)
    return uniq, hits, translated, [g for g in groups if g]


_INDEX = {"sig": None}


def _bm25_index(chunks):
    """Term frequencies per section (title words count twice) and document frequencies; cached."""
    sig = tuple((c["id"], hash(c["text"] or ""), c["title"]) for c in chunks)     # an edit of the same length counts too
    if _INDEX["sig"] == sig:
        return _INDEX
    docs, df = {}, {}
    for c in chunks:
        toks = words(c["text"] or "") + words(c["title"] or "") * 2
        tf = {}
        for t in toks:
            tf[t] = tf.get(t, 0) + 1
        docs[c["id"]] = (tf, len(toks))
        for t in tf:
            df[t] = df.get(t, 0) + 1
    avg = (sum(n for _, n in docs.values()) / len(docs)) if docs else 1
    _INDEX.update(sig=sig, docs=docs, df=df, avg=avg, n=len(docs))
    return _INDEX


def coverage(chunks, groups) -> dict:
    """Share of the question's concepts (weighted by rarity) that a section contains: 'bring my dog to the office party'
    shares 'bring' and 'office' with the mail guide, but not 'dog' or 'party' — that is not an answer."""
    ix = _bm25_index(chunks)
    n = ix["n"]
    groups = [g - {"?"} for g in groups if "?" not in g or any(ix["df"].get(t) for t in g if t != "?")]
    idf = lambda t: math.log(1 + (n - ix["df"].get(t, 0) + 0.5) / (ix["df"].get(t, 0) + 0.5))
    cap = math.log(1 + (n - 1 + 0.5) / 1.5)            # unknown words weigh like the rarest known word
    # numbers and dates ("10-day", "25,000") are details, not what the question is about
    # a concept's weight comes from its English words when it has any (Korean/Chinese pieces only add ways to match it)
    latin = lambda g: [t for t in g if not CJK_RE.match(t)] or list(g)
    weights = [min(1.0 if ("@" in g or any(ch.isdigit() for t in g for ch in t)) else cap, max(idf(t) for t in latin(g))) for g in groups]
    total = sum(weights) or 1
    out = {}
    for c in chunks:
        tf = ix["docs"][c["id"]][0]
        out[c["id"]] = sum(w for g, w in zip(groups, weights) if any(t in tf for t in g)) / total
    out["_weights"] = list(zip(groups, weights, [total] * len(groups)))
    return out


def union_coverage(cov, chunk_ids, docs):
    """Coverage of the question by several sections together (the extractive answer quotes from more than one)."""
    found = 0
    for g, w, total in cov.get("_weights", []):
        if any(any(t in docs[cid][0] for t in g) for cid in chunk_ids):
            found += w / total
    return found


def bm25(chunks, toks, k1=1.4, b=0.72):
    ix = _bm25_index(chunks)
    out = {}
    for c in chunks:
        tf, dl = ix["docs"][c["id"]]
        sc, matched = 0.0, []
        for t in toks:
            f = tf.get(t)
            if not f:
                continue
            idf = math.log(1 + (ix["n"] - ix["df"][t] + 0.5) / (ix["df"][t] + 0.5))
            sc += idf * f * (k1 + 1) / (f + k1 * (1 - b + b * dl / ix["avg"]))
            matched.append(t)
        if sc:
            w = 1.15 if c["kind"] == "faq" else INTRO_WEIGHT if (c["ref"] or "").endswith(".0") else 1.0   # admin-approved answers win ties
            out[c["id"]] = (sc * w, matched)
    return out


FALLBACK_BUDGET = 40000   # characters sent to the model when nothing matches at all
MIN_SCORE = 2.0           # BM25 score a section needs to count as a keyword match
OFFLINE_CONFIDENCE = 0.55  # without a model, quote the documents only when they cover more than half of the question
DEFINE_RE = re.compile(r"\bwhat(?: is|'s| are| does)\b.*\b(?:mean|code|number|term)\b|\bwhat (?:is|'s) (?:a|an|the) \w+(?: \w+)? ?\??$|"
                       r"\bmeaning of\b|\bdefin|뭐예요|뭔가요|무엇인가요|뜻|의미|是什么|什么意思|指什么", re.I)


def retrieve(question: str, k: int = 5, semantic: bool = True):
    chunks = active_chunks()
    gloss = glossary(chunks)
    gloss_ids = {g["chunk_id"] for g in gloss}
    body = [c for c in chunks if c["id"] not in gloss_ids]
    toks, hits, translated, groups = tokens(question, gloss)
    kw = bm25(body, toks) if toks else {}
    cov = coverage(body, groups) if groups and body else {}
    top_kw = max((v[0] for v in kw.values()), default=0)
    # weak matches (only generic words such as "expense" or "trip") are not evidence: below MIN_SCORE nothing counts
    kw_rank = [cid for cid, _ in sorted(kw.items(), key=lambda x: -x[1][0]) if kw[cid][0] >= max(MIN_SCORE, 0.3 * top_kw)]
    # a department word from the glossary: the section that defines the Finance term comes first
    homes = {g["home"] for g in hits if g.get("dept_word") and g.get("home")}
    home_ids = [c["id"] for c in body if c["ref"] in homes]
    kw_rank = home_ids + [cid for cid in kw_rank if cid not in home_ids]

    sims, sem_rank = {}, []
    if semantic and body and embed.provider():
        vecs = embed.cached(body)
        if len(vecs) < len(body):
            embed.index_async(active_chunks)        # new sections are embedded in the background
        qv = embed.query(question) if vecs else None
        if qv is not None:
            sims = embed.similarities(qv, vecs)
            best = max(sims.values(), default=0)
            sem_rank = [cid for cid, v in sorted(sims.items(), key=lambda x: -x[1]) if v >= best - 0.08][:k + 1]

    # reciprocal-rank fusion of the two lists (a section found by both comes first)
    fused = {}
    for rank_list in (kw_rank, sem_rank):
        for r, cid in enumerate(rank_list):
            fused[cid] = fused.get(cid, 0) + 1 / (8 + r)
    by_id = {c["id"]: c for c in body}
    order = sorted(fused, key=lambda cid: -fused[cid])[:k]
    top = []
    for cid in order:
        c = dict(by_id[cid])
        via = []
        if cid in home_ids:
            via.append("glossary")
        if cid in kw and kw[cid][0] >= MIN_SCORE:
            via.append("keywords")
        if cid in sem_rank:
            via.append("meaning")
        c.update(score=round(kw.get(cid, (0, []))[0], 2), matched=kw.get(cid, (0, []))[1],
                 similarity=round(sims[cid], 3) if cid in sims else None, via=via)
        top.append(c)
    fallback = not top
    if fallback:   # nothing matched at all: give the model everything (within a budget) and let it decide
        budget = FALLBACK_BUDGET
        for c in body:
            if budget - len(c["text"]) < 0:
                break
            budget -= len(c["text"])
            top.append(dict(c, score=0, matched=[], similarity=None, via=["fallback"]))
    glos = [dict(c, score=0, matched=[], similarity=None, via=["glossary"]) for c in chunks if c["id"] in gloss_ids]
    lead = top[0] if top and not fallback else None
    # how much of the question the best sections cover together (used by the offline answer to decide "not found")
    confidence = round(union_coverage(cov, [c["id"] for c in top[:3]], _INDEX["docs"]), 2) if lead and cov else (1.0 if lead else 0.0)
    if any(g.get("dept_word") for g in hits) and glos:
        lead = glos[0]
        return {"chunks": glos + top, "fallback": fallback, "tokens": toks, "glossary_hits": hits, "translated": translated,
                "mode": "hybrid" if sims else "keywords", "topic": lead["ref"], "confidence": 1.0}
    return {"chunks": top + glos, "fallback": fallback, "tokens": toks, "glossary_hits": hits, "translated": translated,
            "mode": "hybrid" if sims else "keywords", "confidence": confidence,
            "topic": "" if not lead else (lead["ref"] if lead["kind"] == "policy" else ("FAQ" if lead["kind"] == "faq" else lead["doc_title"]))}


def sentences(text: str):
    out = []
    for line in text.split("\n"):
        line = line.strip()
        if not line or line.startswith("#") or set(line) <= set("|-: "):
            continue
        if line.startswith("|"):
            line = " — ".join(c.strip() for c in line.strip("|").split("|") if c.strip())
        out += [s.strip() for s in re.split(r"(?<=[.!?])\s+(?=[A-Z0-9\uac00-\ud7a3\u4e00-\u9fff])|(?<=[。！？])", line) if s.strip()]
    return out


def extractive_answer(question: str, r):
    """Offline mode: quote the best-matching policy lines instead of generating text."""
    if r["fallback"] or r.get("confidence", 1) < OFFLINE_CONFIDENCE:
        return None
    toks = set(r["tokens"])
    best = []
    for ch in r["chunks"][:2]:
        if "glossary" in (ch["title"] or "").lower():
            continue
        for s in sentences(ch["text"]):
            sc = len(set(words(s)) & toks)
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
        clean = re.sub(r"^\d+\.\s(?=[A-Z])", "", re.sub(r"\*\*|`", "", s))
        lines.append(f"- {clean} ({ref})")
    gl = r["glossary_hits"]
    note = ""
    if gl:
        g = gl[0]
        if g["matched"] != g["term"].lower():
            note = "\n\n" + i18n.fmt(EXTRACT["note"], m=g["matched"], t=g["term"])
    return i18n.pick(EXTRACT["head"]) + "\n" + "\n".join(lines) + note


EXTRACT = {"head": {"en": "Here is what the policy says:", "ko": "규정 원문은 다음과 같습니다:", "zh": "政策原文如下："},
           "note": {"en": "Note: \"{m}\" is called the **{t}** in Finance terms (§22).",
                    "ko": "참고: \"{m}\"은(는) 재무 용어로 **{t}**라고 합니다 (§22).",
                    "zh": "注：“{m}”在财务术语中叫作 **{t}**（§22）。"}}


NOT_FOUND = "I couldn't find this in the company policies. Send it to the Admin desk with the button below — they will answer you and can add it to the FAQ."
NOT_FOUND_T = {"ko": "회사 규정에서 이 내용을 찾을 수 없습니다. 아래 버튼으로 관리팀 데스크에 보내 주세요 — 관리팀이 답하고 FAQ에 추가할 수 있습니다.",
               "zh": "在公司政策中找不到这个问题的答案。请用下面的按钮发给行政服务台——他们会回复你，并可以加入 FAQ。"}


def not_found() -> str:
    return NOT_FOUND_T.get(i18n.lang(), NOT_FOUND)
NOT_FOUND_RE = re.compile(r"couldn.t find this|찾을 수 없|找不到|未找到|没有找到", re.I)
