"""Follow-up questions in Ask AI and in the chat apps, without a model (the offline answer quotes the policy).

- "And in Osaka?" after "What is the hotel limit in Tokyo?" is read with the earlier question: the hotel section (§5) is
  found and quoted, the answer says it is a follow-up and stays in the same conversation;
- a question that stands on its own in the same conversation is searched alone ("How do I book a meeting room?");
- the same words outside a conversation are not mixed with anything;
- someone else's conversation cannot be continued (it starts a new one);
- the chat apps continue a conversation for a few minutes after the last question;
- the list of earlier questions says which conversation each belongs to.
(The model's side — the earlier turns in the prompt — is in ai_mock_test.py.)

    cd app && python tests/followup_test.py
"""
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

APP = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APP))
PORT = 8881
BASE = f"http://127.0.0.1:{PORT}"
ENV = {**os.environ, "GEMINI_API_KEY": "", "ANTHROPIC_API_KEY": "", "OPENAI_BASE_URL": "", "EMBED_PROVIDER": "off", "AI_PROVIDER": "offline",
       "SECRET_KEY": "followup-secret-0123456789abcdef", "DEMO_MODE": "false", "SEED_DEMO": "true", "REQUIRE_2FA": "",
       "SCHEDULER_DELAY": "3600", "API_RATE_PER_MIN": "100000", "API_RATE_ANON_PER_MIN": "100000"}
DATA = tempfile.mkdtemp()
os.environ.update({k: v for k, v in ENV.items() if k in ("SECRET_KEY", "AI_PROVIDER", "EMBED_PROVIDER", "GEMINI_API_KEY", "ANTHROPIC_API_KEY",
                                                       "OPENAI_BASE_URL")}, DATA_DIR=DATA)
failures = []


def check(ok, what):
    print(("  ok  " if ok else "  FAIL ") + what)
    if not ok:
        failures.append(what)


def call(method, path, token=None, data=None):
    req = urllib.request.Request(BASE + path, method=method, data=json.dumps(data if data is not None else {}).encode() if method != "GET" else None,
                                 headers={"Content-Type": "application/json", **({"Authorization": f"Bearer {token}"} if token else {})})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def login(email):
    code, r = call("POST", "/api/auth/login", data={"email": email, "password": "demo1234"})
    assert code == 200, (email, code, r)
    return r["token"]


def words():
    from infraflow import followup as f
    print("which questions continue the conversation")
    for q in ("And in Osaka?", "What about Busan?", "Osaka?", "그럼 부산은요?", "오사카는?", "那大阪呢？", "大阪呢", "Is the same true for taxis?"):
        check(f.kind(q) == "strong", f"{q!r} continues it")
    for q in ("Do I need a receipt for it?", "이건 영수증이 필요한가요?"):
        check(f.kind(q) == "weak", f"{q!r} may continue it")
    for q in ("Is there a limit for hotels in Busan?", "How do I book a meeting room?", "택시는 언제 탈 수 있나요?", "出租车什么时候可以报销？"):
        check(f.kind(q) is None, f"{q!r} stands alone")
    hist = [{"text": "What is the hotel limit in Tokyo?", "query": None, "answer": "250 USD (§5)"}]
    check(f.combined("And in Osaka?", hist) == "What is the hotel limit in Tokyo? And in Osaka?", "searched together with the question before")
    hist2 = hist + [{"text": "And in Osaka?", "query": "What is the hotel limit in Tokyo? And in Osaka?", "answer": "…"}]
    check(f.combined("And Busan?", hist2).endswith("And in Osaka? And Busan?"), "a chain of follow-ups builds on the search text")
    check(len(f.combined("x" * 900, hist)) <= f.QUERY_MAX, "the search text stays short")
    p = f.prompt_part(hist)
    check(p.startswith("Earlier in this conversation") and "Employee: What is the hotel limit in Tokyo?" in p and "You: 250 USD (§5)" in p,
          "the prompt part shows the earlier turn")
    check(f.prompt_part([]) == "", "nothing before the first question")


def app():
    env = {**ENV, "DATA_DIR": DATA}
    srv = subprocess.Popen([sys.executable, "-m", "uvicorn", "infraflow.main:app", "--port", str(PORT), "--log-level", "warning"], cwd=APP, env=env)
    for _ in range(240):
        try:
            urllib.request.urlopen(BASE + "/api/health", timeout=1)
            break
        except OSError:
            time.sleep(0.25)
    try:
        emp, other = login("minji@infraflow.demo"), login("jiwoo@infraflow.demo")
        print("Ask AI")
        code, a = call("POST", "/api/ask", emp, {"question": "What is the hotel limit in Tokyo?"})
        check(code == 200 and a["found"] and a["thread_id"] == a["id"] and not a["followup"], "the first question starts a conversation")
        code, b = call("POST", "/api/ask", emp, {"question": "And in Osaka?", "thread_id": a["thread_id"]})
        check(code == 200 and b["followup"] and b["thread_id"] == a["thread_id"], "“And in Osaka?” continues it")
        check(b["found"] and any(s["ref"] == "§5" for s in b["sources"]) and "(§5)" in b["answer"], "and is answered from the hotel section (§5)")
        code, alone = call("POST", "/api/ask", emp, {"question": "And in Osaka?"})
        check(code == 200 and not alone["followup"] and alone["thread_id"] == alone["id"], "the same words without a conversation start a new one")
        code, c = call("POST", "/api/ask", emp, {"question": "How do I book a meeting room?", "thread_id": a["thread_id"]})
        check(code == 200 and not c["followup"] and c["thread_id"] == a["thread_id"], "a question that stands alone is searched alone")
        check(c["found"] and not any(s["ref"] == "§5" for s in c["sources"]), "and does not drag the hotel section along")
        code, d = call("POST", "/api/ask", emp, {"question": "그럼 부산은요?", "thread_id": a["thread_id"]})
        check(code == 200 and d["followup"], "a Korean follow-up is recognised too")
        code, x = call("POST", "/api/ask", other, {"question": "And in Osaka?", "thread_id": a["thread_id"]})
        check(code == 200 and x["thread_id"] == x["id"] and not x["followup"], "someone else's conversation cannot be continued")
        code, hist = call("GET", "/api/questions", emp)
        mine = {q["id"]: q for q in hist}
        check(mine[b["id"]]["thread_id"] == a["id"] and mine[a["id"]]["thread_id"] == a["id"] and mine[alone["id"]]["thread_id"] == alone["id"],
              "earlier questions say which conversation they belong to")
        check(all(q["id"] not in mine for q in (x,)), "and only the person's own")

        print("chat apps")
        from infraflow import chat, db
        db.init()
        u = db.q1("SELECT * FROM users WHERE email='minji@infraflow.demo'")
        first = chat.answer("What is the hotel limit in Tokyo?", u)
        q1 = db.q1("SELECT id, thread_id FROM questions WHERE user_id=? ORDER BY id DESC LIMIT 1", u["id"])
        second = chat.answer("And in Osaka?", u)
        q2 = db.q1("SELECT id, thread_id, query FROM questions WHERE user_id=? ORDER BY id DESC LIMIT 1", u["id"])
        check(first["found"] and second["found"] and "§5" in second["refs"], "the chat bot answers the follow-up from §5")
        check(q2["thread_id"] == (q1["thread_id"] or q1["id"]) and "Tokyo" in (q2["query"] or ""), "within a few minutes it is the same conversation")
        db.ex("UPDATE questions SET created_at='2020-01-01T09:00:00' WHERE id=?", q2["id"])
        chat.answer("And in Osaka?", u)
        q3 = db.q1("SELECT id, thread_id FROM questions WHERE user_id=? ORDER BY id DESC LIMIT 1", u["id"])
        check(q3["thread_id"] is None, "after a pause a new conversation starts")
    finally:
        srv.terminate()
        srv.wait(10)


if __name__ == "__main__":
    words()
    app()
    if failures:
        print(f"✗ {len(failures)} failed")
        sys.exit(1)
    print("✓ follow-up questions: read with the earlier question, a new subject searched alone, own conversations only, chat apps too")
