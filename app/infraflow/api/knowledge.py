"""Knowledge base: documents, sections, retrieval test, semantic index, and the basis/sources of every rule."""
import base64
import binascii
import re

from starlette.concurrency import run_in_threadpool

from .. import db, embed, golden, kb, lexicon, plan, quality
from .common import HTTPError, api, body, pid, must, no_demo, R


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
        plan.check("documents")
    except plan.PlanLimit as e:
        raise HTTPError(402, str(e), plan_limit="documents")
    try:
        text = await run_in_threadpool(kb.extract_text, filename, data)
        did = kb.add_document((b.get("title") or filename.rsplit(".", 1)[0]).strip()[:160], filename, "upload", text, user["id"])
    except Exception as e:  # noqa: BLE001 — any parser error becomes a readable message
        raise HTTPError(400, f"Could not read this file: {str(e)[:120]}")
    db.audit(user["id"], "upload", "document", did, filename)
    quality.run_regression_async(f"Document uploaded: {filename}", user["id"])
    golden.run_async(f"Document uploaded: {filename}", user["id"])
    return db.q1("SELECT * FROM documents WHERE id=?", did)


@api("admin")
async def kb_update(request, user):
    d = must(db.q1("SELECT * FROM documents WHERE id=?", pid(request)))
    b = await body(request)
    cols = {}
    if b.get("status") in ("active", "inactive"):
        if b["status"] == "inactive" and d["kind"] == "policy":
            no_demo()                           # switching the core policy off would blind the AI for every visitor
        cols["status"] = b["status"]
        if b["status"] == "active" and d["status"] != "active" and d["kind"] in ("policy", "upload"):
            try:
                plan.check("documents")
            except plan.PlanLimit as e:
                raise HTTPError(402, str(e), plan_limit="documents")
    if b.get("title"):
        cols["title"] = str(b["title"]).strip()[:160]
    db.update("documents", d["id"], updated_at=db.now_s(), **cols)
    db.audit(user["id"], "update", "document", d["id"], cols)
    if "status" in cols:
        quality.run_regression_async(f"Document {'switched on' if cols['status'] == 'active' else 'switched off'}: {d['title']}", user["id"])
        golden.run_async(f"Document {'switched on' if cols['status'] == 'active' else 'switched off'}: {d['title']}", user["id"])
    return db.q1("SELECT * FROM documents WHERE id=?", d["id"])


@api("admin")
async def kb_delete(request, user):
    d = must(db.q1("SELECT * FROM documents WHERE id=?", pid(request)))
    if d["kind"] != "upload":
        no_demo()                               # the demo keeps its policy; visitors' own uploads can be removed
    db.ex("DELETE FROM documents WHERE id=?", d["id"])
    db.audit(user["id"], "delete", "document", d["id"], d["title"])
    quality.run_regression_async(f"Document deleted: {d['title']}", user["id"])
    return {"ok": True}


@api("admin")
async def kb_delete_chunk(request, user):
    c = must(db.q1("SELECT c.*, d.kind FROM chunks c JOIN documents d ON d.id=c.doc_id WHERE c.id=?", pid(request)))
    if c["kind"] == "policy":
        no_demo()
    db.ex("DELETE FROM chunks WHERE id=?", c["id"])
    db.ex("UPDATE tickets SET faq_chunk_id=NULL WHERE faq_chunk_id=?", c["id"])
    db.ex("UPDATE documents SET chunks=(SELECT COUNT(*) FROM chunks WHERE doc_id=?) WHERE id=?", c["doc_id"], c["doc_id"])
    db.ex("UPDATE questions SET fix_chunk_id=NULL WHERE fix_chunk_id=?", c["id"])
    db.audit(user["id"], "delete", "section", c["id"], f"{c['ref']} {c['title']}")
    quality.run_regression_async(f"Section deleted: {c['ref']}", user["id"])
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


routes = [
    R("/api/kb/docs", kb_docs),
    R("/api/kb/docs", kb_upload, ["POST"]),
    R("/api/kb/docs/{id}", kb_doc),
    R("/api/kb/docs/{id}", kb_update, ["PATCH"]),
    R("/api/kb/docs/{id}", kb_delete, ["DELETE"]),
    R("/api/kb/chunks/{id}", kb_delete_chunk, ["DELETE"]),
    R("/api/kb/search", kb_search, ["POST"]),
    R("/api/kb/status", kb_status),
    R("/api/kb/reindex", kb_reindex, ["POST"]),
    R("/api/kb/basis", kb_basis),
]
