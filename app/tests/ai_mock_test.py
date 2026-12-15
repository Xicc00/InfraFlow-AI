"""Exercises every AI code path against a fake OpenAI-compatible server (stands in for Ollama / LM Studio).

    cd app && python tests/ai_mock_test.py
"""
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import smoke_test as st  # noqa: E402

MOCK_PORT = 8766
SEEN = []
LAST = {}
STRICT = {"on": False}       # behave like a local vision server that refuses response_format (HTTP 400)


class Mock(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["content-length"])))
        msg = body["messages"][0]["content"]
        text = msg if isinstance(msg, str) else next(p["text"] for p in msg if p["type"] == "text")
        has_image = not isinstance(msg, str) and any(p["type"] == "image_url" for p in msg)
        SEEN.append({"json": "response_format" in body, "image": has_image, "head": text[:60]})
        if STRICT["on"] and "response_format" in body:
            data = b'{"error": {"message": "response_format is not supported for this model"}}'
            self.send_response(400)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        if has_image:
            out = json.dumps({"merchant": "Hotel Sakura Shinjuku", "date": "2026-11-28", "time": "10:12", "total": "¥79,400", "currency": "jpy",
                              "category": "Hotel", "city": "Tokyo", "nights": 2, "persons": 1})
            if STRICT["on"]:                 # without JSON mode the model chats around the JSON
                out = "Here is the receipt:\n```json\n" + out + "\n```\nNote: the {total} includes tax."
        elif "--- PDF text ---" in text:     # an e-receipt: the model gets the PDF's text, not an image
            out = json.dumps({"merchant": "Hotel Sakura Shinjuku", "date": "2026-11-28", "time": "10:41", "used_date": "2026-11-28", "total": 51400,
                              "currency": "JPY", "category": "Hotel", "city": "Tokyo", "nights": 2, "persons": 1,
                              "excluded": [{"item": "Minibar", "amount": 1800}, {"item": "In-room movie", "amount": "¥1,200"}]})
        elif "THEIR TASKS RIGHT NOW" in text:  # the assistant in the corner
            LAST["pet"] = text
            out = "Flower: You have **one draft report** left — finish it under \"Reports\". The Tokyo hotel cap is 250 USD per night (§5)."
        elif "Pick the one" in text and "form below" in text:   # which request form fits, filled where the text says it
            import re as _re
            fid = int(_re.search(r"- id (\d+): Purchase request", text).group(1))
            out = json.dumps({"type_id": fid, "values": {"item": "27-inch monitor", "quantity": 2, "needed_by": "2027-01-10", "bogus": "x"}})
        elif "Employee question" in text:
            LAST["ask"] = text
            out = "<think>checking §5</think>The cap in Tokyo is **250 USD per night** (§5).\n- Above the cap you pay the difference unless the Department Head approved it (§5.1)."
        elif "approver" in text.lower():
            out = json.dumps({"en": "Seo Yuna's Tokyo trip totals 2.2M KRW. All checks pass (§5, §8). Approve.",
                              "ko": "서윤아의 도쿄 출장 합계는 220만 원입니다. 모든 점검을 통과했습니다 (§5, §8). 승인하세요.",
                              "zh": "徐允雅的东京出差合计 220 万韩元。所有检查均通过（§5、§8）。建议批准。"}, ensure_ascii=False)
        else:
            out = "1. Add an FAQ on roaming (§9).\nNext department to onboard: Sales.\nFor executives: CSAT 84%."
        data = json.dumps({"choices": [{"message": {"content": out}}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def main():
    mock = HTTPServer(("127.0.0.1", MOCK_PORT), Mock)
    threading.Thread(target=mock.serve_forever, daemon=True).start()
    env = {**os.environ, "DATA_DIR": tempfile.mkdtemp(), "AI_PROVIDER": "openai", "DEMO_LOCKS": "false", "OPENAI_BASE_URL": f"http://127.0.0.1:{MOCK_PORT}/v1",
           "OPENAI_MODEL": "mock-vl", "GEMINI_API_KEY": "", "ANTHROPIC_API_KEY": ""}
    srv = subprocess.Popen([sys.executable, "-m", "uvicorn", "infraflow.main:app", "--port", str(st.PORT), "--log-level", "warning"], cwd=st.APP, env=env)
    try:
        for _ in range(60):
            try:
                urllib.request.urlopen(st.BASE + "/api/health", timeout=1)
                break
            except OSError:
                time.sleep(0.25)
        emp = st.login("minji")
        a = st.call("POST", "/api/ask", emp, {"question": "What is the hotel limit in Tokyo?"})
        assert a["mode"] == "ai" and "<think>" not in a["answer"] and a["sources"][0]["ref"] == "§5" and a["sources"][0]["cited"], a
        assert "Earlier in this conversation" not in LAST["ask"], LAST["ask"][-300:]
        f = st.call("POST", "/api/ask", emp, {"question": "And in Osaka?", "thread_id": a["thread_id"]})
        assert f["followup"] and f["thread_id"] == a["thread_id"] and "[§5]" in LAST["ask"], (f, LAST["ask"][:200])
        assert "Employee: What is the hotel limit in Tokyo?\nYou: <think>" not in LAST["ask"] and "Employee: What is the hotel limit in Tokyo?" in LAST["ask"], LAST["ask"][-600:]
        assert LAST["ask"].rstrip().endswith("Employee question:\nAnd in Osaka?"), LAST["ask"][-200:]
        print("✓ follow-up question: the earlier turn reaches the model and the hotel section (§5) is found again for \"And in Osaka?\"")
        sug = st.call("POST", "/api/requests/suggest", emp, {"text": "Two 27-inch monitors for the design team by 10 January please"})["suggestion"]
        assert sug["by"] == "ai" and sug["values"] == {"item": "27-inch monitor", "quantity": 2, "needed_by": "2027-01-10"}, sug
        print("✓ request forms: the model picks the purchase form and fills in what the text says (unknown fields dropped)")
        s = st.call("POST", "/api/receipts/scan", emp, {"sample": "hotel_tokyo"})
        assert s["source"].startswith("AI OCR") and s["fields"]["total"] == 79400 and s["fields"]["currency"] == "JPY", s
        assert SEEN[-1]["json"] and SEEN[-1]["image"]
        STRICT["on"] = True
        s3 = st.call("POST", "/api/receipts/scan", emp, {"sample": "hotel_tokyo"})
        STRICT["on"] = False
        assert s3["fields"]["total"] == 79400 and SEEN[-2]["json"] and not SEEN[-1]["json"], (s3["fields"], SEEN[-2:])
        print("✓ a local server that refuses JSON mode (HTTP 400) is asked again without it; JSON inside ``` and chat is read out")
        pdf = st.call("POST", "/api/receipts/scan", emp, {"sample": "folio_tokyo"})
        assert pdf["source"].startswith("AI · PDF text") and pdf["fields"]["total"] == 51400 and not SEEN[-1]["image"], (pdf["source"], SEEN[-1])
        assert [x["amount"] for x in pdf["extra"]["excluded"]] == [1800, 1200] and any(c["id"] == "NON_REIMB" for c in pdf["checks"]), pdf["extra"]
        print("✓ PDF e-receipt: the model reads the PDF's text layer (no image needed) and lists the minibar and movie charges")
        pet = st.call("POST", "/api/pet/chat", emp, {"message": "我还有哪些待办？东京酒店上限多少？", "page": "home",
                                                     "history": [{"role": "user", "text": "hi"}, {"role": "pet", "text": "Hello!"}, {"role": "system", "text": "x"}]})
        assert pet["engine"] == "openai" and pet["reply"].startswith("You have one draft report") and "**" not in pet["reply"], pet
        assert pet["show"] == "tasks" and [x["ref"] for x in pet["sources"]] == ["§5"], pet
        prompt = LAST["pet"]
        assert "PROJECT BRIEF" in prompt and "Department Plan" in prompt and "report is a draft" in prompt and "§5" in prompt, prompt[-1500:]
        assert "User: hi\nFlower: Hello!\nUser: 我还有哪些待办" in prompt and "x" not in prompt.split("Conversation so far:")[1].split("User: 我")[0].replace("hi", ""), prompt[-400:]
        print("✓ assistant chat: project brief, the person's tasks, policy sections and the history reach the model; name prefix and ** removed; §5 cited")
        rep = next(r for r in st.call("GET", "/api/reports", emp) if r["status"] == "draft")
        st.call("POST", "/api/expenses", emp, {"fields": s["fields"], "receipt": s["receipt"], "receipt_hash": s["receipt_hash"], "report_id": rep["id"]})
        sub = st.call("POST", f"/api/reports/{rep['id']}/submit", emp, {"note": "Conference hotel was full."})
        assert sub["ai"]["summary"].startswith("Seo Yuna") or "Approve" in sub["ai"]["summary"], sub["ai"]
        sub_ko = st.call("GET", f"/api/reports/{rep['id']}", emp, lang="ko")
        assert sub_ko["ai"]["summary"].startswith("서윤아"), sub_ko["ai"]
        assert any("호텔" in c["text"] or "한도" in c["text"] for c in sub_ko["precheck"]["items"]), sub_ko["precheck"]["items"]
        assert sub["ai"]["rec"] == "review", "the rules decide, not the model"
        adm = st.login("soyeon")
        t = st.call("GET", "/api/tickets?all=1&status=open", adm)[0]
        assert st.call("POST", f"/api/tickets/{t['id']}/draft", adm)["draft"]
        assert "Next department" in st.call("POST", "/api/insights/ai", adm)["text"]
        assert st.call("POST", "/api/admin/ai/test", adm, {"provider": "openai"})["ok"]
        # OCR quality: the employee corrects a misread receipt → the live correction rate counts it; benchmark on the samples
        s2 = st.call("POST", "/api/receipts/scan", emp, {"sample": "taxi_seoul"})           # the mock always reads the Tokyo hotel
        fixed = {**s2["fields"], "merchant": "Seoul private taxi", "total": 38500, "currency": "KRW", "category": "Taxi", "city": "Seoul",
                 "nights": 0, "time": "23:12"}
        st.call("POST", "/api/expenses", emp, {"fields": fixed, "receipt": s2["receipt"], "receipt_hash": s2["receipt_hash"], "source": s2["source"]})
        live = st.call("GET", "/api/quality", adm)["ocr"]["live"]
        assert live["receipts"] == 2 and live["receipts_unchanged"] == 1 and live["corrected"]["merchant"] == {"changed": 1, "of": 2}, live
        bench = st.call("POST", "/api/quality/ocr-benchmark", adm, {})
        hotel = next(r for r in bench["receipts"] if r["key"] == "hotel_tokyo")
        assert all(hotel["fields"].values()) and bench["provider"] == "mock-vl", hotel
        assert 28 <= bench["total"] <= 40 and bench["passed"] < bench["total"] and bench["fields"]["currency"]["of"] == 4, bench
        print(f"✓ OCR quality: live corrections {live['field_accuracy']}% fields unchanged, benchmark {bench['passed']}/{bench['total']} fields")
        st.call("PUT", "/api/admin/ai", adm, {"provider": "offline"})
        off = st.call("POST", "/api/ask", emp, {"question": "What is the hotel limit in Tokyo?"})
        assert off["mode"] == "extractive", off
        st.call("POST", "/api/quality/ocr-benchmark", adm, {}, expect=400)
        print(f"✓ AI paths OK ({len(SEEN)} model calls): answer with citations, vision OCR → JSON, approver summary, ticket draft, insights, test, offline switch")
    finally:
        srv.terminate()
        srv.wait(5)
        mock.shutdown()


def gemini_request_check():
    """The Gemini request uses the configured model, a low thinking level and a generous output budget."""
    os.environ.update(DATA_DIR=tempfile.mkdtemp(), GEMINI_API_KEY="test-key", GEMINI_MODEL="gemini-4-hydrogen", GEMINI_THINKING="low")
    sys.path.insert(0, str(st.APP))
    from infraflow import ai
    sent = {}

    def fake_post(url, body, headers):
        sent.update(url=url, body=body)
        return {"candidates": [{"content": {"parts": [{"text": "…", "thought": True}, {"text": "pong"}]}, "finishReason": "STOP"}]}
    ai._post = fake_post
    text, _, _, model = ai.complete("ping", max_tokens=20, provider="gemini", user_id="t")
    gen = sent["body"]["generationConfig"]
    assert text == "pong" and "gemini-4-hydrogen:generateContent" in sent["url"], sent["url"]
    assert gen["thinkingConfig"] == {"thinkingLevel": "low"} and gen["maxOutputTokens"] >= 8192, gen
    ai._post = lambda *a: {"candidates": [{"content": {"parts": []}, "finishReason": "MAX_TOKENS"}]}
    try:
        ai.complete("ping", provider="gemini", user_id="t")
        raise AssertionError("empty answer must raise")
    except ai.AIError as e:
        assert e.code == "empty"
    ai._busy.clear()
    calls = []

    def busy(url, body, headers):
        calls.append(url.split("/models/")[1].split(":")[0])
        if "hydrogen" in url:
            raise ai.AIError("http_503", "This model is currently experiencing high demand.")
        return {"candidates": [{"content": {"parts": [{"text": "pong"}]}}]}
    ai._post = busy
    ai.time.sleep = lambda s: None
    text, _, _, model = ai.complete("ping", provider="gemini", user_id="t")
    assert (text, model) == ("pong", "gemini-3.8-flash") and calls == ["gemini-4-hydrogen", "gemini-3.8-flash"], calls
    calls.clear()
    ai.complete("ping", provider="gemini", user_id="t")          # within a minute: the busy model is skipped
    assert calls == ["gemini-3.8-flash"], calls
    ai._busy["gemini-4-hydrogen"] -= 61                           # a minute later: the newest model is tried again
    calls.clear()
    ai.complete("ping", provider="gemini", user_id="t")
    assert calls[0] == "gemini-4-hydrogen", calls
    print("✓ Gemini request: gemini-4-hydrogen, thinkingLevel low, output budget ≥ 8192, thought parts skipped, empty answer → fallback; 503 → gemini-3.8-flash, busy model skipped for 60 s")


if __name__ == "__main__":
    main()
    gemini_request_check()
