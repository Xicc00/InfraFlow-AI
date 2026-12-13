"""Enterprise AI (v1.7): Azure OpenAI, Vertex AI and AWS Bedrock against fake servers that check how each is called
(api-key, a service-account JWT signed RS256, AWS Signature V4), streamed answers from every engine, personal numbers
masked before they reach a cloud model, receipt images kept on the on-premise model, and the golden answers graded.

    cd app && python tests/enterprise_ai_test.py
"""
import base64
import datetime as dt
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

APP = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APP))
PORT, FAKE = 8791, 8792
BASE = f"http://127.0.0.1:{PORT}"
FAKE_URL = f"http://127.0.0.1:{FAKE}"
ENV = {**os.environ, "GEMINI_API_KEY": "", "ANTHROPIC_API_KEY": "", "OPENAI_BASE_URL": "", "EMBED_PROVIDER": "off",
       "SECRET_KEY": "enterprise-ai-test-secret-0123456789", "GOLDEN_AUTO": "false"}
SEEN = []          # (engine, prompt text, headers, path)
TOKENS = {"issued": 0}

from cryptography.hazmat.primitives import hashes, serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import padding, rsa  # noqa: E402

KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
SA = {"type": "service_account", "project_id": "acme-ai", "private_key_id": "k1", "client_email": "infraflow@acme-ai.iam.gserviceaccount.com",
      "private_key": KEY.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode(),
      "token_uri": f"{FAKE_URL}/token"}

GOLDEN = [   # question keyword → the fake model's answer (per diem is wrong on purpose: 40,000 instead of 50,000)
    ("Seoul", "The hotel cap in Seoul is 180,000 KRW per night (§5)."),
    ("Busan", "Other cities in Korea such as Busan: 120,000 KRW per night (§5)."),
    ("per day in Tokyo", "In Tier A cities the per diem is 100 USD per day (§6)."),
    ("Tokyo?", "Tokyo is a Tier A city: up to 250 USD per night (§5)."),
    ("domestic business trip?", "The domestic per diem is 40,000 KRW per day (§6)."),
    ("meal is provided", "Yes, it is reduced by 30% on a day with a provided meal (§6)."),
    ("client dinner", "At most 50,000 KRW per person (§8.2)."),
    ("itemized receipt", "Every expense line of 30,000 KRW or more needs an itemized receipt (§9)."),
    ("pre-approval", "When the estimated total exceeds 1,000,000 KRW (§2.2)."),
    ("Department Head", "Claims over 1,000,000 KRW go to the Department Head (§3)."),
    ("travel advance", "Up to 70% of the estimated cost (§14.1)."),
]


def answer_for(prompt):
    if "You grade an answer" in prompt:
        wrong = "40,000" in prompt.split("<answer_text>")[-1]
        return json.dumps({"correct": not wrong, "supported": not wrong, "reason": "per diem is 50,000 KRW, not 40,000" if wrong else "matches §"})
    q = prompt.split("Employee question:")[-1]
    for k, a in GOLDEN:
        if k in q:
            return a
    return "The hotel cap in Tokyo is 250 USD per night (§5)."


RECEIPT = json.dumps({"merchant": "Hotel Sakura Shinjuku", "date": "2026-11-28", "time": "10:12", "total": "79400", "currency": "JPY",
                      "category": "Hotel", "city": "Tokyo", "nights": 2, "persons": 1})


class Fake(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def _json(self, d, code=200):
        b = json.dumps(d).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def _sse(self, events):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()
        for e in events:
            data = (e if isinstance(e, str) else f"data: {json.dumps(e)}\n\n").encode()
            self.wfile.write(f"{len(data):x}\r\n".encode() + data + b"\r\n")
            self.wfile.flush()
            time.sleep(0.02)
        self.wfile.write(b"0\r\n\r\n")

    def do_POST(self):
        raw = self.rfile.read(int(self.headers.get("content-length") or 0))
        path = self.path
        if path == "/token":                                            # Google OAuth: a JWT signed by the service account
            form = dict(urllib.parse.parse_qsl(raw.decode()))
            head, claims, sig = form["assertion"].split(".")
            pad = lambda s: base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))
            KEY.public_key().verify(pad(sig), f"{head}.{claims}".encode(), padding.PKCS1v15(), hashes.SHA256())
            c = json.loads(pad(claims))
            assert form["grant_type"] == "urn:ietf:params:oauth:grant-type:jwt-bearer" and c["iss"] == SA["client_email"] and c["aud"] == SA["token_uri"]
            TOKENS["issued"] += 1
            return self._json({"access_token": "ya29.fake-token", "expires_in": 3600, "token_type": "Bearer"})
        body = json.loads(raw)
        if "/publishers/google/models/" in path or path.startswith("/v1beta/models/"):          # Vertex AI / Gemini
            engine = "vertex" if "/publishers/" in path else "gemini"
            if engine == "vertex":
                assert self.headers["authorization"] == "Bearer ya29.fake-token", self.headers["authorization"]
                assert "/v1/projects/acme-ai/locations/asia-northeast3/" in path, path
            parts = body["contents"][0]["parts"]
            prompt = "".join(p.get("text", "") for p in parts)
            SEEN.append((engine, prompt, dict(self.headers), path))
            text = RECEIPT if any("inline_data" in p for p in parts) else answer_for(prompt)
            usage = {"promptTokenCount": 400, "candidatesTokenCount": 30}
            if "streamGenerateContent" in path:
                chunks = [text[i:i + 12] for i in range(0, len(text), 12)]
                return self._sse([{"candidates": [{"content": {"parts": [{"text": c}]}}]} for c in chunks] + [{"usageMetadata": usage}])
            return self._json({"candidates": [{"content": {"parts": [{"text": text}]}}], "usageMetadata": usage})
        if "/openai/deployments/" in path or path == "/v1/chat/completions":                     # Azure OpenAI / local
            engine = "azure" if "/openai/deployments/" in path else "local"
            if engine == "azure":
                assert self.headers.get("api-key") == "azure-key-123" and "api-version=2024-10-21" in path and "/deployments/gpt-4o-mini/" in path, path
            content = body["messages"][0]["content"]
            prompt = content if isinstance(content, str) else "".join(p.get("text", "") for p in content if p["type"] == "text")
            image = not isinstance(content, str) and any(p["type"] == "image_url" for p in content)
            SEEN.append((engine, prompt, dict(self.headers), path))
            text = RECEIPT if image else answer_for(prompt)
            if body.get("stream"):
                text = ("<think>The employee asks about hotels; check §5 first.</think>\n" if engine == "local" else "") + text
                chunks = [text[i:i + 7] for i in range(0, len(text), 7)]
                ev = [{"choices": [{"delta": {"content": c}}]} for c in chunks]
                return self._sse(ev + [{"choices": [], "usage": {"prompt_tokens": 300, "completion_tokens": 20}}, "data: [DONE]\n\n"])
            return self._json({"choices": [{"message": {"content": text}}], "usage": {"prompt_tokens": 300, "completion_tokens": 20}})
        if path.startswith("/model/"):                                                         # AWS Bedrock (Converse)
            from infraflow import offsite
            auth = self.headers["authorization"]
            amz = self.headers["x-amz-date"]
            now = dt.datetime.strptime(amz, "%Y%m%dT%H%M%SZ").replace(tzinfo=dt.timezone.utc)
            url = f"http://{self.headers['host']}{path}"
            want = offsite.sign("POST", url, "ap-northeast-2", "AKIDBEDROCK", "bedrock-secret", raw, {"content-type": "application/json"},
                                now=now, service="bedrock")["authorization"]
            assert auth == want, (auth, want)
            assert "/ap-northeast-2/bedrock/aws4_request" in auth and path.endswith(("/converse", "/converse-stream"))
            content = body["messages"][0]["content"]
            prompt = "".join(c.get("text", "") for c in content)
            SEEN.append(("bedrock", prompt, dict(self.headers), path))
            text = RECEIPT if any("image" in c for c in content) else answer_for(prompt)
            if path.endswith("/converse-stream"):                       # AWS's binary event stream
                from infraflow.ai_cloud import event_message
                ev = lambda kind, d: event_message({":event-type": kind, ":content-type": "application/json", ":message-type": "event"},  # noqa: E731
                                                   json.dumps(d).encode())
                out = ev("messageStart", {"role": "assistant"})
                out += b"".join(ev("contentBlockDelta", {"contentBlockIndex": 0, "delta": {"text": text[i:i + 8]}}) for i in range(0, len(text), 8))
                out += ev("contentBlockStop", {"contentBlockIndex": 0}) + ev("messageStop", {"stopReason": "end_turn"})
                out += ev("metadata", {"usage": {"inputTokens": 500, "outputTokens": 40, "totalTokens": 540}, "metrics": {"latencyMs": 300}})
                self.send_response(200)
                self.send_header("Content-Type", "application/vnd.amazon.eventstream")
                self.send_header("Content-Length", str(len(out)))
                self.end_headers()
                for i in range(0, len(out), 37):                                 # in odd-sized pieces, as a network delivers it
                    self.wfile.write(out[i:i + 37])
                    self.wfile.flush()
                return None
            return self._json({"output": {"message": {"role": "assistant", "content": [{"text": text}]}}, "usage": {"inputTokens": 500, "outputTokens": 40}})
        if path == "/v1/messages":                                                             # Anthropic (streaming)
            prompt = "".join(c.get("text", "") for c in body["messages"][0]["content"])
            SEEN.append(("claude", prompt, dict(self.headers), path))
            text = answer_for(prompt)
            if body.get("stream"):
                ev = [{"type": "message_start", "message": {"usage": {"input_tokens": 410}}}]
                ev += [{"type": "content_block_delta", "delta": {"type": "text_delta", "text": text[i:i + 9]}} for i in range(0, len(text), 9)]
                ev += [{"type": "message_delta", "usage": {"output_tokens": 33}}, {"type": "message_stop"}]
                return self._sse(ev)
            return self._json({"content": [{"type": "text", "text": text}], "usage": {"input_tokens": 410, "output_tokens": 33}})
        self._json({"error": "unknown path " + path}, 404)


def start(data_dir, **env):
    srv = subprocess.Popen([sys.executable, "-m", "uvicorn", "infraflow.main:app", "--port", str(PORT), "--log-level", "warning"],
                           cwd=APP, env={**ENV, "DATA_DIR": str(data_dir), **env})
    for _ in range(120):
        try:
            urllib.request.urlopen(BASE + "/api/health", timeout=1)
            return srv
        except OSError:
            time.sleep(0.25)
    srv.kill()
    raise SystemExit("server did not start")


def call(method, path, token=None, data=None, expect=200, raw=False):
    h = {"Content-Type": "application/json", **({"Authorization": f"Bearer {token}"} if token else {})}
    req = urllib.request.Request(BASE + path, method=method, data=json.dumps(data).encode() if data is not None else None, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=90) as r:
            code, body, ctype = r.status, r.read(), r.headers.get("content-type", "")
    except urllib.error.HTTPError as e:
        code, body, ctype = e.code, e.read(), ""
    assert code == expect, f"{method} {path} → {code}: {body[:300]}"
    if raw:
        return body.decode(), ctype
    return json.loads(body) if body[:1] in (b"{", b"[") else body


def stream(token, question):
    """The SSE events of /api/ask/stream, with the time the first text arrived."""
    req = urllib.request.Request(BASE + "/api/ask/stream", method="POST", data=json.dumps({"question": question}).encode(),
                                 headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}"})
    t0, first, events = time.time(), None, []
    with urllib.request.urlopen(req, timeout=90) as r:
        assert r.headers["content-type"].startswith("text/event-stream")
        kind = None
        for line in r:
            line = line.decode().rstrip("\n")
            if line.startswith("event: "):
                kind = line[7:]
            elif line.startswith("data: "):
                events.append((kind, json.loads(line[6:])))
                if kind == "delta" and first is None:
                    first = time.time() - t0
    return events, first


def login(email, pw="demo1234"):
    return call("POST", "/api/auth/login", data={"email": email, "password": pw})["token"]


QUESTION = "My resident number is 900101-1234567 and my phone is 010-9876-5432. What is the hotel limit for a business trip to Tokyo?"


def check_engine(name, env, engine, stream_ok=True, masked=True):
    tmp = tempfile.mkdtemp()
    srv = start(tmp, DEMO_MODE="true", **env)
    try:
        minji = login("minji@infraflow.demo")
        SEEN.clear()
        a = call("POST", "/api/ask", minji, {"question": QUESTION})
        assert a["mode"] == "ai" and "250 USD" in a["answer"] and a["sources"][0]["ref"] == "§5", a
        sent = [p for e, p, h, _ in SEEN if e == engine][-1]
        if masked:
            assert "900101-1234567" not in sent and "90****-*******" in sent and "010-****-5432" in sent, sent[-300:]
        else:
            assert "900101-1234567" in sent, "an on-premise model gets the text as typed (AI_REDACT_LOCAL=false)"
        events, first = stream(minji, QUESTION)
        kinds = [k for k, _ in events]
        done = events[-1][1]
        deltas = "".join(d for k, d in events if k == "delta")
        assert kinds[0] == "meta" and kinds[-1] == "done" and done["mode"] == "ai" and "250 USD" in done["answer"], events[-1]
        if stream_ok:
            assert kinds.count("delta") > 3, kinds
        assert "<think>" not in deltas and "check §5 first" not in deltas and "250 USD" in deltas, deltas
        usage = call("GET", "/api/admin/plan", login("soyeon@infraflow.demo"))["usage"]["total"]
        assert usage["tokens"] > 0, usage
        notice = call("GET", "/api/privacy", minji)
        text = json.dumps(notice, ensure_ascii=False)
        return text, first, kinds.count("delta")
    finally:
        srv.terminate()
        srv.wait()


def main():
    from infraflow import redact
    s = redact.text("RRN 900101-1234567 card 4111-1111-1111-1111 phone +82 10 1234 5678 passport M12345678 acct 110-234-567890 "
                    "but not 2026-11-28, PA-2026-1000, CC-1234 or 1,000,000 KRW")
    assert "1234567" not in s and "****-****-****-1111" in s and "+82 10 **** 5678" in s and "M********" in s and "***-***-**7890" in s
    assert all(x in s for x in ("2026-11-28", "PA-2026-1000", "CC-1234", "1,000,000 KRW")), s
    print("✓ masking: resident, card (Luhn), phone, passport and account numbers; dates, report numbers, cost centers and amounts untouched")
    import io
    from infraflow import ai_cloud
    empty = bytes.fromhex("000000100000000005c248eb7d98c8ff")             # the AWS event-stream test vector "empty message"
    assert list(ai_cloud.event_stream(io.BytesIO(empty).read)) == [({}, b"")] and ai_cloud.event_message({}, b"") == empty
    msg = ai_cloud.event_message({":event-type": "contentBlockDelta"}, b'{"delta":{"text":"hi"}}')
    for broken in (msg[:-1], msg[:5] + bytes([msg[5] ^ 1]) + msg[6:], msg[:20] + bytes([msg[20] ^ 1]) + msg[21:]):
        try:
            list(ai_cloud.event_stream(io.BytesIO(broken).read))
            raise SystemExit("a damaged event stream was accepted")
        except ai_cloud.EventStreamError:
            pass
    print("✓ AWS event stream: the AWS test vector, both checksums, cut and damaged messages refused")

    fake = ThreadingHTTPServer(("127.0.0.1", FAKE), Fake)
    threading.Thread(target=fake.serve_forever, daemon=True).start()

    azure = {"AI_PROVIDER": "azure", "AZURE_OPENAI_ENDPOINT": FAKE_URL, "AZURE_OPENAI_API_KEY": "azure-key-123",
             "AZURE_OPENAI_DEPLOYMENT": "gpt-4o-mini", "AZURE_OPENAI_REGION": "koreacentral"}
    text, first, n = check_engine("azure", azure, "azure")
    assert "Microsoft (Azure OpenAI Service)" in text and "koreacentral" in text and "outside Korea" not in text and "masked" in text, text[:600]
    print(f"✓ Azure OpenAI: deployment URL + api-key, answer streamed in {n} pieces (first after {first:.2f} s); privacy notice: Microsoft, "
          "koreacentral, no overseas transfer, numbers masked")

    vertex = {"AI_PROVIDER": "vertex", "VERTEX_PROJECT": "acme-ai", "VERTEX_CREDENTIALS": json.dumps(SA), "VERTEX_BASE_URL": FAKE_URL,
              "VERTEX_MODEL": "gemini-2.5-flash"}
    text, first, n = check_engine("vertex", vertex, "vertex")
    assert TOKENS["issued"] == 1, TOKENS          # one sign-in, the token is reused
    assert "Google Cloud (Vertex AI)" in text and "asia-northeast3" in text
    print(f"✓ Vertex AI: service-account JWT (RS256) → access token once, reused; generateContent and streamGenerateContent ({n} pieces)")

    bedrock = {"AI_PROVIDER": "bedrock", "BEDROCK_MODEL": "apac.anthropic.claude-haiku", "BEDROCK_BASE_URL": FAKE_URL,
               "AWS_ACCESS_KEY_ID": "AKIDBEDROCK", "AWS_SECRET_ACCESS_KEY": "bedrock-secret"}
    text, first, n = check_engine("bedrock", bedrock, "bedrock")
    assert "Amazon Web Services (Bedrock)" in text and "ap-northeast-2" in text
    assert any(p.endswith("/converse-stream") for e, _, _, p in SEEN if e == "bedrock"), "the streamed answer used ConverseStream"
    print(f"✓ AWS Bedrock: Converse and ConverseStream ({n} pieces from the binary event stream) signed with AWS Signature V4"
          " (signature recomputed by the fake server), tokens counted")

    local = {"AI_PROVIDER": "openai", "OPENAI_BASE_URL": f"{FAKE_URL}/v1", "OPENAI_MODEL": "qwen3:8b"}
    text, first, n = check_engine("openai", local, "local", masked=False)
    print(f"✓ on-premise model: stream with a <think> block — never shown ({n} pieces); masking off on-premise unless AI_REDACT_LOCAL")

    gem = {"AI_PROVIDER": "gemini", "GEMINI_API_KEY": "g-key", "GEMINI_BASE_URL": FAKE_URL, "GEMINI_FALLBACK_MODELS": ""}
    _, first, n = check_engine("gemini", gem, "gemini")
    cl = {"AI_PROVIDER": "claude", "ANTHROPIC_API_KEY": "c-key", "CLAUDE_BASE_URL": FAKE_URL}
    _, first2, n2 = check_engine("claude", cl, "claude")
    print(f"✓ streaming from Gemini ({n} pieces) and Claude ({n2} pieces, token counts from message_start / message_delta)")

    # ---- receipt images on the on-premise model, questions on Azure ----
    tmp = tempfile.mkdtemp()
    srv = start(tmp, DEMO_MODE="true", **azure, OPENAI_BASE_URL=f"{FAKE_URL}/v1", OPENAI_MODEL="qwen3-vl:8b", AI_VISION_PROVIDER="openai")
    try:
        minji = login("minji@infraflow.demo")
        SEEN.clear()
        scan = call("POST", "/api/receipts/scan", minji, {"sample": "hotel_tokyo"})
        assert scan["fields"]["total"] == 79400, scan["fields"]
        assert [e for e, *_ in SEEN] == ["local"], [e for e, *_ in SEEN]
        call("POST", "/api/ask", minji, {"question": "What is the hotel limit for a business trip to Tokyo?"})
        assert SEEN[-1][0] == "azure"
        st = call("GET", "/api/admin/ai", login("soyeon@infraflow.demo"))
        assert st["vision"] == "openai" and st["active"] == "azure" and "rrn" in st["redact"], st
        print("✓ AI_VISION_PROVIDER=openai: receipt images go to the on-premise model only, questions to Azure")

        # ---- golden answers ----
        soyeon = login("soyeon@infraflow.demo")
        g = call("POST", "/api/quality/golden", soyeon)
        bad = [r for r in g["results"] if not r["passed"]]
        assert g["total"] == 11 and g["passed"] == 10 and len(bad) == 1, (g["passed"], [(r["id"], r["facts"], r["refs"], r["judge"]) for r in bad])
        assert bad[0]["id"] == "limit:per_diem_domestic" and not bad[0]["facts"] and bad[0]["judge"]["correct"] is False, bad[0]
        call("POST", "/api/quality/golden", soyeon, expect=429)                                   # public demo: once per 10 minutes
        call("POST", "/api/quality/golden/cases", soyeon, {"question": "x", "expect": []}, expect=400)
        c = call("POST", "/api/quality/golden/cases", soyeon, {"question": "When must I submit the expense report?", "expect": ["30"], "refs": ["§10"]})
        ov = call("GET", "/api/quality/golden", soyeon)
        assert any(x["id"] == f"custom:{c['id']}" for x in ov["cases"]) and ov["last"]["passed"] == 10
        call("PATCH", f"/api/quality/golden/cases/{c['id']}", soyeon, {"active": False})
        assert len(call("GET", "/api/quality/golden", soyeon)["cases"]) == 11
        print("✓ golden answers: 11 questions from the policy limits; a wrong per diem (40,000 instead of 50,000) fails on the value and the AI judge; "
              "the Admin adds questions; a public demo runs it once per 10 minutes")
    finally:
        srv.terminate()
        srv.wait()

    # ---- an AI engine change starts the golden answers by itself (real installation) ----
    tmp = tempfile.mkdtemp()
    srv = start(tmp, DEMO_MODE="false", SEED_DEMO="false", REQUIRE_2FA="", ADMIN_EMAIL="it@acme.example", ADMIN_PASSWORD="Acme-Admin-Start-2026",
                GOLDEN_AUTO="true", **azure, OPENAI_BASE_URL=f"{FAKE_URL}/v1", OPENAI_MODEL="qwen3:8b")
    try:
        adm = login("it@acme.example", "Acme-Admin-Start-2026")
        call("PUT", "/api/admin/ai", adm, {"provider": "openai"})
        for _ in range(60):
            last = call("GET", "/api/quality/golden", adm)["last"]
            if last:
                break
            time.sleep(0.5)
        assert last and last["trigger"] == "AI engine changed: openai" and last["total"] == 11, last
        print(f"✓ switching the AI engine re-runs the golden answers by itself ({last['passed']}/{last['total']} with the new engine)")
    finally:
        srv.terminate()
        srv.wait()
    fake.shutdown()
    print("ALL ENTERPRISE-AI TESTS PASSED")


if __name__ == "__main__":
    main()
