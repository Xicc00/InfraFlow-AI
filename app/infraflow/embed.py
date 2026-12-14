"""Optional semantic search: embedding vectors for knowledge-base sections.

Keyword search (BM25 + the Korean/Chinese term map) always runs and needs nothing. When an embedding model is
available, every section also gets a vector, the question gets one too, and the closest sections by meaning are
fused with the keyword results. Vectors are cached in SQLite by a hash of the section text, so a demo reset or a
restart does not embed the same text twice.

Providers: Gemini (gemini-embedding-001, multilingual — a Korean question finds an English section) or any
OpenAI-compatible /embeddings endpoint (Ollama with e.g. bge-m3). Failures never break an answer: the search falls
back to keywords and retries after a cooldown.
"""
import hashlib
import json
import logging
import math
import threading
import time
import urllib.error
import urllib.request
from array import array

from . import config, db, net, tenancy

log = logging.getLogger("infraflow.embed")
BATCH = 64
COOLDOWN_S = 120
_state = {"down_until": 0.0, "error": "", "style": "legacy"}
_jobs: dict = {}
_lock = threading.Lock()


class EmbedError(Exception):
    pass


def provider():
    """'gemini' | 'openai' | None — follows EMBED_PROVIDER and stays off while the admin runs the app offline."""
    p = config.EMBED_PROVIDER
    if p == "off":
        return None
    from . import ai
    if p == "auto" and ai.active() == "offline":
        return None
    if p in ("auto", "gemini") and config.GEMINI_API_KEY:
        return "gemini"
    if p in ("auto", "openai") and config.OPENAI_BASE_URL and config.OPENAI_EMBED_MODEL:
        return "openai"
    return None


def model_id(p=None):
    p = p or provider()
    if not p:
        return ""
    return f"gemini:{config.GEMINI_EMBED_MODEL}:{config.EMBED_DIM}" if p == "gemini" else f"openai:{config.OPENAI_EMBED_MODEL}"


def available() -> bool:
    return bool(provider()) and time.time() >= _state["down_until"]


def text_hash(title: str, text: str) -> str:
    return hashlib.sha1(f"{title or ''}\n{text or ''}".encode(), usedforsecurity=False).hexdigest()     # a cache key, not a signature


# ---------------------------------------------------------------- HTTP
def _post(url, body, headers, timeout):
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json", **headers})
    try:
        with net.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        raise EmbedError(f"http_{e.code}: {e.read().decode(errors='replace')[:300]}")
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise EmbedError(f"unreachable: {e}")


def _gemini(texts, task, titles, timeout):
    model = config.GEMINI_EMBED_MODEL
    url = f"{config.GEMINI_BASE_URL}/v1beta/models/{model}:batchEmbedContents"
    headers = {"x-goog-api-key": config.GEMINI_API_KEY}

    def req(style):
        out = []
        for i, t in enumerate(texts):
            r = {"model": f"models/{model}", "content": {"parts": [{"text": t}]}}
            cfg = {"taskType": task, "outputDimensionality": config.EMBED_DIM}
            if titles and titles[i] and task == "RETRIEVAL_DOCUMENT":
                cfg["title"] = titles[i]
            if style == "legacy":
                r.update(cfg)
            else:
                r["embedContentConfig"] = cfg
            out.append(r)
        return {"requests": out}

    try:
        d = _post(url, req(_state["style"]), headers, timeout)
    except EmbedError as e:
        if not str(e).startswith("http_400"):
            raise
        # The REST API moved taskType/title/outputDimensionality into embedContentConfig; try the other shape once.
        other = "config" if _state["style"] == "legacy" else "legacy"
        d = _post(url, req(other), headers, timeout)
        _state["style"] = other
    return [e.get("values") or [] for e in d.get("embeddings") or []]


def _openai(texts, task, titles, timeout):
    headers = {"Authorization": f"Bearer {config.OPENAI_API_KEY}"} if config.OPENAI_API_KEY else {}
    d = _post(f"{config.OPENAI_BASE_URL}/embeddings", {"model": config.OPENAI_EMBED_MODEL, "input": texts}, headers, timeout)
    return [e.get("embedding") or [] for e in sorted(d.get("data") or [], key=lambda x: x.get("index", 0))]


def _norm(v):
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / n for x in v]


def embed(texts, task="RETRIEVAL_DOCUMENT", titles=None, timeout=None):
    """→ list of unit vectors. Raises EmbedError (and starts the cooldown) on any failure."""
    p = provider()
    if not p:
        raise EmbedError("off")
    fn = _gemini if p == "gemini" else _openai
    out = []
    try:
        for i in range(0, len(texts), BATCH):
            part = fn(texts[i:i + BATCH], task, (titles or [None] * len(texts))[i:i + BATCH], timeout or config.EMBED_TIMEOUT * 4)
            if len(part) != len(texts[i:i + BATCH]) or any(not v for v in part):
                raise EmbedError("bad response")
            out += [_norm(v) for v in part]
    except EmbedError as e:
        _state["down_until"], _state["error"] = time.time() + COOLDOWN_S, str(e)[:300]
        log.warning("embedding failed (%s); keyword search only for %ss", str(e)[:200], COOLDOWN_S)
        raise
    _state["error"] = ""
    return out


# ---------------------------------------------------------------- cache
def _pack(v):
    return array("f", v).tobytes()


def _unpack(b):
    a = array("f")
    a.frombytes(b)
    return a


def cached(chunks):
    """{chunk id: vector} for the chunks that already have a vector for the current model."""
    mid = model_id()
    if not mid or not chunks:
        return {}
    hashes = {c["id"]: text_hash(c["title"], c["text"]) for c in chunks}
    rows = {}
    hs = list(set(hashes.values()))
    for i in range(0, len(hs), 400):
        part = hs[i:i + 400]
        for r in db.q(f"SELECT hash, vec FROM embeddings WHERE model=? AND hash IN ({','.join('?' * len(part))})", mid, *part):
            rows[r["hash"]] = _unpack(r["vec"])
    return {cid: rows[h] for cid, h in hashes.items() if h in rows}


def index(chunks) -> int:
    """Embed the chunks that have no cached vector yet. Returns how many were added."""
    mid = model_id()
    if not mid or not available():
        return 0
    have = cached(chunks)
    todo = [c for c in chunks if c["id"] not in have]
    if not todo:
        return 0
    texts = [f"{c['title'] or ''}\n{c['text']}"[:6000] for c in todo]
    vecs = embed(texts, "RETRIEVAL_DOCUMENT", [c["title"] for c in todo])
    with db.tx() as con:
        for c, v in zip(todo, vecs):
            con.execute("INSERT OR REPLACE INTO embeddings(hash, model, vec) VALUES(?,?,?)", (text_hash(c["title"], c["text"]), mid, _pack(v)))
    log.info("embedded %s knowledge-base sections with %s", len(todo), mid)
    return len(todo)


def index_async(chunks_fn):
    """Embed new sections in the background (after an upload, a new FAQ or a demo reset)."""
    if not available():
        return
    with _lock:
        job = _jobs.get(tenancy.key())
        if job and job.is_alive():                    # one embedding run at a time per company
            return
        def run():
            try:
                index(chunks_fn())
            except Exception as e:  # noqa: BLE001 — background job: log and keep the app running
                log.warning("background embedding stopped: %s", str(e)[:200])
        _jobs[tenancy.key()] = tenancy.spawn(run)


def query(question: str):
    """Unit vector for the question, or None (off, cooling down or failed)."""
    if not available():
        return None
    try:
        return embed([question[:2000]], "RETRIEVAL_QUERY", timeout=config.EMBED_TIMEOUT)[0]
    except EmbedError:
        return None


def similarities(qvec, vecs: dict) -> dict:
    return {cid: sum(a * b for a, b in zip(qvec, v)) for cid, v in vecs.items()}


def status(chunks):
    p = provider()
    return {"provider": p or "", "model": (config.GEMINI_EMBED_MODEL if p == "gemini" else config.OPENAI_EMBED_MODEL) if p else "",
            "indexed": len(cached(chunks)) if p else 0, "total": len(chunks),
            "cooling_down": bool(p) and time.time() < _state["down_until"], "error": _state["error"]}
