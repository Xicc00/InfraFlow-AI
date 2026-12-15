"""Follow-up questions in Ask AI: "And in Osaka?" after "What is the hotel limit in Tokyo?".

A conversation is a thread of questions (questions.thread_id = the first question's id). For a new question in a thread:
- what to search for: a follow-up ("and Osaka?", "그럼 부산은요?", "那大阪呢？", or a very short question) is searched
  together with the question it follows, so the hotel section is found again; a question that stands on its own is
  searched alone, so changing the subject does not drag the old topic along;
- what the AI sees: the last turns of the conversation, only to understand what the new question refers to. It still
  answers only from the document excerpts.
The search text is stored with the question (questions.query), so the next follow-up builds on it."""
import datetime as dt
import re

from . import ai, db

TURNS = 3                      # earlier questions and answers the AI sees
QUERY_MAX = 400                # the search text of a chain of follow-ups stays short
CHAT_WINDOW_MIN = 15           # chat apps: a question this soon after the last one continues the conversation

# strong signs: the question cannot be read alone ("And Osaka?", "그럼 부산은요?", "那大阪呢？", a bare place or word)
STRONG_EN = re.compile(r"^\s*(and|also|what about|how about|and if|what if|then|so|same|but|or|plus)\b|\b(the same|as well|instead|either)\b", re.I)
STRONG_KO = re.compile(r"^\s*(그럼|그러면|그리고|또|또는|근데|그런데|아니면|그건|그것|그거|거기|마찬가지)"
                       r"|(은요|는요|이요|도요|면요|라면요|이면요)\s*[?？]?\s*$|그것도|이것도|그 경우")
STRONG_ZH = re.compile(r"^\s*(那|那么|还有|另外|而且|那如果|同样|它)|呢\s*[?？]?\s*$|也是|也要|一样吗|这样的话")
# weak signs: a pronoun that may point back ("Do I need a receipt for it?") or may not ("Is it possible to…")
WEAK = re.compile(r"\b(it|its|that|this|these|those|them|they)\b|이건|이것|이거|这个|那个|这种|那种", re.I)


def kind(question: str):
    """'strong', 'weak' or None: how much the question looks like it continues the conversation."""
    q = question.strip()
    if STRONG_EN.search(q) or STRONG_KO.search(q) or STRONG_ZH.search(q):
        return "strong"
    cjk = len(re.findall(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7a3]", q))
    latin = len(re.findall(r"[A-Za-z]+", q))
    if (latin <= 3 and cjk == 0) or (0 < cjk <= 6 and latin <= 1):          # "Osaka?", "부산은?", "大阪？"
        return "strong"
    return "weak" if WEAK.search(q) else None


def looks_followup(question: str) -> bool:
    return kind(question) is not None


def thread_of(user_id, thread_id):
    """The root question id of the user's conversation, or None (someone else's or unknown: a new conversation)."""
    if not thread_id:
        return None
    try:
        q = db.q1("SELECT id, thread_id FROM questions WHERE id=? AND user_id=?", int(thread_id), user_id)
    except (TypeError, ValueError):
        return None
    return (q["thread_id"] or q["id"]) if q else None


def recent_root(user_id, minutes=CHAT_WINDOW_MIN):
    """Chat apps have no "new conversation" button: a question within a few minutes of the last one continues it."""
    last = db.q1("SELECT id, thread_id, created_at FROM questions WHERE user_id=? ORDER BY id DESC LIMIT 1", user_id)
    if not last:
        return None
    try:
        age = (db.now() - dt.datetime.fromisoformat(str(last["created_at"]))).total_seconds()
    except ValueError:
        return None
    return (last["thread_id"] or last["id"]) if 0 <= age <= minutes * 60 else None


def turns(user_id, root, n=TURNS):
    """The last n questions of the conversation, oldest first."""
    if not root:
        return []
    rows = db.q("""SELECT id, text, answer, query, found FROM questions WHERE user_id=? AND (id=? OR thread_id=?)
                   ORDER BY id DESC LIMIT ?""", user_id, root, root, n)
    return list(reversed(rows))


def combined(question: str, history: list) -> str:
    """The question searched together with the one it follows."""
    prev = history[-1]
    base = (prev.get("query") or prev.get("text") or "").strip()
    return (base + " " + question)[-QUERY_MAX:].strip()


def retrieve(question: str, history: list, search, weak_below: float):
    """(retrieval result, search text, follow-up?) — search(text) is kb.retrieve. A strong follow-up is searched with the
    question it follows; a weak one, or a question the documents do not answer alone, only when that finds more."""
    k = kind(question) if history else None
    if k == "strong":
        q = combined(question, history)
        return search(q), q, True
    alone = search(question)
    if not history or (not alone["fallback"] and alone.get("confidence", 1) >= weak_below):
        return alone, question, False
    q = combined(question, history)
    both = search(q)
    if not both["fallback"] and both.get("confidence", 1) > alone.get("confidence", 0):
        return both, q, True
    return alone, question, False


def prompt_part(history: list) -> str:
    """The conversation so far, for the answer prompt (masked like the question)."""
    if not history:
        return ""
    lines = []
    for h in history:
        lines.append(f"Employee: {ai.mask(h['text'])}")
        said = re.sub(r"\s+", " ", h["answer"] or "")[:600]
        lines.append(f"You: {said}")
    return ("Earlier in this conversation (use it only to understand what the new question refers to; the answer still comes "
            "only from the excerpts):\n" + "\n".join(lines) + "\n\n")
