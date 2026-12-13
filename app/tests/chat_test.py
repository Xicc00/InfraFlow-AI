"""Chat apps (v1.7): Slack, Microsoft Teams and KakaoWork against fake platform servers — signed requests only, answers
with policy sections, a forwarded receipt saved to the inbox, approval cards pushed to the approver and approved with one
click, and nobody approving for someone else.

    cd app && python tests/chat_test.py
"""
import base64
import datetime as dt
import hashlib
import hmac
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa

APP = pathlib.Path(__file__).resolve().parents[1]
PORT, FAKE = 8821, 8822
BASE, F = f"http://127.0.0.1:{PORT}", f"http://127.0.0.1:{FAKE}"
SECRET, BOT, TEAMS_ID, KW_TOKEN = "slack-signing-secret", "xoxb-test", "11111111-2222-3333-4444-555555555555", "kw-cb-token-xyz"
ENV = {**os.environ, "GEMINI_API_KEY": "", "ANTHROPIC_API_KEY": "", "OPENAI_BASE_URL": "", "EMBED_PROVIDER": "off", "AI_PROVIDER": "offline",
       "SECRET_KEY": "chat-test-secret-0123456789abcdef", "DEMO_MODE": "true", "APP_URL": "https://infraflow.example",
       "SLACK_BOT_TOKEN": BOT, "SLACK_SIGNING_SECRET": SECRET, "SLACK_API_URL": f"{F}/api",
       "TEAMS_APP_ID": TEAMS_ID, "TEAMS_APP_PASSWORD": "teams-secret", "TEAMS_OPENID_URL": f"{F}/bf/openid", "TEAMS_TOKEN_URL": f"{F}/bf/token",
       "KAKAOWORK_APP_KEY": "kw-app-key", "KAKAOWORK_CALLBACK_TOKEN": KW_TOKEN, "KAKAOWORK_API_URL": F}
SLACK_USERS = {"U-MINJI": "minji@infraflow.demo", "U-JIWOO": "jiwoo@infraflow.demo", "U-STRANGER": "nobody@elsewhere.example"}
KW_USERS = {"9001": "jiwoo@infraflow.demo", "9002": "minji@infraflow.demo"}
BF_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
NW_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
NW = {"client_id": "nw-client", "client_secret": "nw-client-secret", "service_account": "abcd.serviceaccount@infraflow.example",
      "bot_id": "2000001", "bot_secret": "nw-bot-secret"}
NW_USERS = {"nw-minji": "minji@infraflow.demo", "nw-jiwoo": "jiwoo@infraflow.demo"}
GRAPH = {"installed": set(), "catalog": "cat-app-77"}
SEEN = []
RECEIPT = (APP / "infraflow" / "seed" / "receipts" / "taxi_seoul.jpg").read_bytes()


def jwk(kid, key):
    n = key.public_key().public_numbers()
    b = lambda i: base64.urlsafe_b64encode(i.to_bytes((i.bit_length() + 7) // 8, "big")).rstrip(b"=").decode()
    return {"kty": "RSA", "kid": kid, "use": "sig", "n": b(n.n), "e": b(n.e)}


class Fake(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _json(self, d, code=200):
        b = json.dumps(d).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        q = dict(urllib.parse.parse_qsl(u.query))
        auth = self.headers.get("authorization", "")
        if u.path == "/api/users.info":
            assert auth == f"Bearer {BOT}"
            e = SLACK_USERS.get(q["user"])
            return self._json({"ok": bool(e), "user": {"id": q["user"], "profile": {"email": e}}})
        if u.path == "/api/users.lookupByEmail":
            sid = next((k for k, v in SLACK_USERS.items() if v == q["email"]), None)
            return self._json({"ok": bool(sid), "user": {"id": sid}} if sid else {"ok": False, "error": "users_not_found"})
        if u.path == "/files/taxi.jpg":
            if auth != f"Bearer {BOT}":
                return self._json({"error": "auth"}, 403)
            self.send_response(200)
            self.send_header("Content-Type", "image/jpeg")
            self.send_header("Content-Length", str(len(RECEIPT)))
            self.end_headers()
            return self.wfile.write(RECEIPT)
        if u.path == "/bf/openid":
            return self._json({"issuer": "https://api.botframework.com", "jwks_uri": f"{F}/bf/keys"})
        if u.path == "/bf/keys":
            return self._json({"keys": [jwk("bf1", BF_KEY)]})
        if u.path.startswith("/v3/conversations/") and "/members/" in u.path:
            assert auth == "Bearer bf-access-token"
            who = urllib.parse.unquote(u.path.rsplit("/", 1)[1])
            return self._json({"id": who, "email": {"29:jiwoo": "jiwoo@infraflow.demo", "29:minji": "minji@infraflow.demo"}.get(who, ""), "name": who})
        if u.path.startswith("/nw/api/users/"):
            assert auth == "Bearer nw-token", auth
            who = urllib.parse.unquote(u.path.rsplit("/", 1)[1])
            uid = who if who in NW_USERS else next((k for k, v in NW_USERS.items() if v == who), None)
            return self._json({"userId": uid, "email": NW_USERS[uid]} if uid else {"code": "NOT_FOUND"}, 200 if uid else 404)
        if u.path.startswith("/nw/api/bots/") and "/attachments/" in u.path:       # answered with a redirect to the file
            assert auth == "Bearer nw-token"
            self.send_response(302)
            self.send_header("Location", f"{F}/nw/files/{u.path.rsplit('/', 1)[1]}")
            self.send_header("Content-Length", "0")
            return self.end_headers()
        if u.path.startswith("/nw/files/"):
            if auth != "Bearer nw-token":
                return self._json({"error": "auth"}, 401)
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(len(RECEIPT)))
            self.end_headers()
            return self.wfile.write(RECEIPT)
        if u.path == "/v1/users.info":
            assert auth == "Bearer kw-app-key"
            e = KW_USERS.get(q["user_id"])
            return self._json({"success": bool(e), "user": {"id": q["user_id"], "emails": [e] if e else []}})
        self._json({"error": "not found " + u.path}, 404)

    def do_POST(self):
        raw = self.rfile.read(int(self.headers.get("content-length") or 0))
        u = urllib.parse.urlparse(self.path)
        if u.path == "/bf/token":
            form = dict(urllib.parse.parse_qsl(raw.decode()))
            assert form["client_id"] == TEAMS_ID and form["client_secret"] == "teams-secret"
            assert form["scope"] in ("https://api.botframework.com/.default", "https://graph.microsoft.com/.default"), form
            return self._json({"access_token": "graph-token" if "graph" in form["scope"] else "bf-access-token", "expires_in": 3600})
        if u.path == "/nw/token":
            form = dict(urllib.parse.parse_qsl(raw.decode()))
            claims = jwt.decode(form["assertion"], NW_KEY.public_key(), algorithms=["RS256"], options={"verify_aud": False})
            ok = (claims["iss"] == NW["client_id"] and claims["sub"] == NW["service_account"] and claims["exp"] - claims["iat"] <= 3600
                  and form["grant_type"] == "urn:ietf:params:oauth:grant-type:jwt-bearer" and form["client_secret"] == NW["client_secret"]
                  and "bot" in form["scope"].split())
            return self._json({"access_token": "nw-token", "expires_in": 86400} if ok else {"error": "invalid_grant"}, 200 if ok else 400)
        if u.path.startswith("/graph/users/") and u.path.endswith("/teamwork/installedApps"):
            body = json.loads(raw or b"{}")
            assert self.headers.get("authorization") == "Bearer graph-token"
            assert body["teamsApp@odata.bind"].endswith(f"/appCatalogs/teamsApps/{GRAPH['catalog']}"), body
            who = urllib.parse.unquote(u.path.split("/")[3])
            if not who.endswith("@infraflow.demo"):
                return self._json({"error": {"code": "Request_ResourceNotFound"}}, 404)
            if who in GRAPH["installed"]:
                return self._json({"error": {"code": "Conflict"}}, 409)
            GRAPH["installed"].add(who)
            return self._json({"id": "inst-" + who}, 201)
        body = json.loads(raw or b"{}")
        SEEN.append((u.path, body, self.headers.get("authorization", "")))
        if u.path == "/api/chat.postMessage":
            return self._json({"ok": True, "ts": "1.2"})
        if u.path == "/v1/messages.send_by_email":
            return self._json({"success": True})
        if u.path.startswith("/nw/api/bots/"):
            assert self.headers.get("authorization") == "Bearer nw-token"
            return self._json({}, 201)
        self._json({"ok": True, "id": "x"})


def slack_post(path, body: bytes, ctype, secret=SECRET, ts=None, extra=None):
    ts = str(int(ts or time.time()))
    sig = "v0=" + hmac.new(secret.encode(), f"v0:{ts}:".encode() + body, hashlib.sha256).hexdigest()
    req = urllib.request.Request(BASE + path, data=body, method="POST", headers={"Content-Type": ctype, "X-Slack-Request-Timestamp": ts,
                                                                                 "X-Slack-Signature": sig, **(extra or {})})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def bf_token(aud=TEAMS_ID, service=F, key=BF_KEY):
    now = int(time.time())
    return jwt.encode({"iss": "https://api.botframework.com", "aud": aud, "serviceurl": service, "nbf": now - 10, "exp": now + 600},
                      key, algorithm="RS256", headers={"kid": "bf1"})


def teams_post(activity, token=None):
    req = urllib.request.Request(BASE + "/api/bots/teams/messages", method="POST", data=json.dumps(activity).encode(),
                                 headers={"Content-Type": "application/json", **({"Authorization": f"Bearer {token}"} if token else {})})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code


def kw_post(path, body, token=KW_TOKEN):
    req = urllib.request.Request(f"{BASE}/api/bots/kakaowork/{path}?token={token}", method="POST", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, {}


def wait(pred, what, t=20):
    end = time.time() + t
    while time.time() < end:
        hit = [s for s in SEEN if pred(s)]
        if hit:
            return hit[-1]
        time.sleep(0.2)
    raise AssertionError(f"timed out waiting for {what}; seen: {[s[0] for s in SEEN][-8:]}")


def call(method, path, token=None, data=None, expect=200):
    req = urllib.request.Request(BASE + path, method=method, data=json.dumps(data).encode() if data is not None else None,
                                 headers={"Content-Type": "application/json", **({"Authorization": f"Bearer {token}"} if token else {})})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            code, body = r.status, r.read()
    except urllib.error.HTTPError as e:
        code, body = e.code, e.read()
    assert code == expect, f"{method} {path} → {code}: {body[:300]}"
    return json.loads(body) if body[:1] in (b"{", b"[") else body


def login(email):
    return call("POST", "/api/auth/login", data={"email": email, "password": "demo1234"})["token"]


def submit_report(minji, title):
    day = str(dt.date.today() - dt.timedelta(days=3))
    r = call("POST", "/api/reports", minji, {"title": title, "purpose": "Client visit", "destination": "Suwon", "overseas": False,
                                             "start_date": day, "end_date": day, "cost_center": "CC-3107"})
    call("POST", "/api/expenses", minji, {"fields": {"merchant": "KORAIL", "date": day, "time": "08:10", "total": 8400, "currency": "KRW",
                                                     "category": "Public Transport", "city": "Suwon"}, "extra": {"receiptOnFile": True}, "report_id": r["id"]})
    call("POST", f"/api/reports/{r['id']}/submit", minji, {"note": ""})
    return r


def main():
    fake = ThreadingHTTPServer(("127.0.0.1", FAKE), Fake)
    threading.Thread(target=fake.serve_forever, daemon=True).start()
    tmp = tempfile.mkdtemp()
    srv = subprocess.Popen([sys.executable, "-m", "uvicorn", "infraflow.main:app", "--port", str(PORT), "--log-level", "warning"], cwd=APP,
                           env={**ENV, "DATA_DIR": tmp})
    for _ in range(120):
        try:
            urllib.request.urlopen(BASE + "/api/health", timeout=1)
            break
        except OSError:
            time.sleep(0.25)
    try:
        minji, soyeon = login("minji@infraflow.demo"), login("soyeon@infraflow.demo")
        st = call("GET", "/api/admin/chat", soyeon)
        assert [p["id"] for p in st["platforms"] if p["on"]] == ["slack", "teams", "kakaowork"] and st["platforms"][0]["urls"]["Interactivity"] == "https://infraflow.example/api/bots/slack/interactive"

        # ---- Slack: only signed, fresh requests ----
        body = urllib.parse.urlencode({"command": "/infraflow", "text": "What is the hotel limit for a business trip to Tokyo?", "user_id": "U-MINJI",
                                       "response_url": f"{F}/slack/resp/1"}).encode()
        form = "application/x-www-form-urlencoded"
        assert slack_post("/api/bots/slack/commands", body, form, secret="wrong")[0] == 401
        assert slack_post("/api/bots/slack/commands", body, form, ts=time.time() - 600)[0] == 401
        code, out = slack_post("/api/bots/slack/commands", body, form)
        assert code == 200 and json.loads(out)["response_type"] == "ephemeral"
        _, ans, _ = wait(lambda s: s[0] == "/slack/resp/1", "the slash-command answer")
        assert "§5" in json.dumps(ans, ensure_ascii=False) and ans["response_type"] == "ephemeral", ans
        code, out = slack_post("/api/bots/slack/events", json.dumps({"type": "url_verification", "challenge": "c-123"}).encode(), "application/json")
        assert code == 200 and json.loads(out)["challenge"] == "c-123"
        ev = {"type": "event_callback", "event": {"type": "message", "channel_type": "im", "channel": "D-MINJI", "user": "U-MINJI", "ts": "100.1",
                                                  "text": "택시 영수증은 언제 필요해요?"}}
        assert slack_post("/api/bots/slack/events", json.dumps(ev).encode(), "application/json")[0] == 200
        _, msg, auth = wait(lambda s: s[0] == "/api/chat.postMessage" and s[1].get("channel") == "D-MINJI", "the DM answer")
        assert msg["thread_ts"] == "100.1" and auth == f"Bearer {BOT}" and "§" in msg["text"], msg
        n = len(SEEN)
        slack_post("/api/bots/slack/events", json.dumps(ev).encode(), "application/json", extra={"X-Slack-Retry-Num": "1"})
        time.sleep(1)
        assert not [s for s in SEEN[n:] if s[0] == "/api/chat.postMessage" and s[1].get("thread_ts") == "100.1"], "a retry is not answered twice"
        # a receipt forwarded in a DM lands in the inbox, checked
        before = len(call("GET", "/api/expenses", minji))
        ev2 = {"type": "event_callback", "event": {"type": "message", "channel_type": "im", "channel": "D-MINJI", "user": "U-MINJI", "ts": "101.1", "text": "",
                                                   "files": [{"mimetype": "image/jpeg", "url_private_download": f"{F}/files/taxi.jpg"}]}}
        slack_post("/api/bots/slack/events", json.dumps(ev2).encode(), "application/json")
        _, saved, _ = wait(lambda s: s[0] == "/api/chat.postMessage" and s[1].get("thread_ts") == "101.1", "the receipt reply")
        assert "receipt inbox" in saved["text"] and len(call("GET", "/api/expenses", minji)) == before + 1, saved
        # a stranger (e-mail not in InfraFlow) gets told, not answered
        ev3 = {"type": "event_callback", "event": {"type": "app_mention", "channel": "C-GEN", "user": "U-STRANGER", "ts": "102.1", "text": "<@BOT> hotel?"}}
        slack_post("/api/bots/slack/events", json.dumps(ev3).encode(), "application/json")
        _, told, _ = wait(lambda s: s[0] == "/api/chat.postMessage" and s[1].get("thread_ts") == "102.1", "the stranger reply")
        assert "not linked" in told["text"], told
        print("✓ Slack: HMAC v0 signature and 5-minute window enforced; /infraflow answered privately with §5; a DM answered in its thread "
              "(retries not answered twice); a forwarded receipt photo saved to the inbox; an unknown account is told, not answered")

        # ---- an approval card goes to the approver on every platform; one click approves ----
        r1 = submit_report(minji, "Suwon client visit (Slack)")
        _, card, _ = wait(lambda s: s[0] == "/api/chat.postMessage" and s[1].get("channel") == "U-JIWOO" and r1["code"] in json.dumps(s[1], ensure_ascii=False)
                          or (s[0] == "/api/chat.postMessage" and s[1].get("channel") == "U-JIWOO" and "Suwon client visit (Slack)" in json.dumps(s[1], ensure_ascii=False)),
                          "the approval card in Slack")
        btn = next(e for b in card["blocks"] if b["type"] == "actions" for e in b["elements"] if e.get("action_id") == "infraflow_approve")
        opn = next(e for b in card["blocks"] if b["type"] == "actions" for e in b["elements"] if e.get("action_id") == "infraflow_open")
        assert opn["url"].startswith("https://infraflow.example/#/reports/"), opn
        _, kw, _ = wait(lambda s: s[0] == "/v1/messages.send_by_email" and s[1]["email"] == "jiwoo@infraflow.demo"
                        and any(b.get("action_name") == "approve" for b in s[1]["blocks"]), "the approval card in KakaoWork")
        payload = lambda who, rid: urllib.parse.urlencode({"payload": json.dumps({"type": "block_actions", "user": {"id": who},
                                                                                  "actions": [{"action_id": "infraflow_approve", "value": btn["value"]}],
                                                                                  "response_url": f"{F}/slack/resp/{rid}", "message": {"blocks": card["blocks"]}})}).encode()
        slack_post("/api/bots/slack/interactive", payload("U-MINJI", "m"), form)          # the employee cannot approve her own report
        _, no, _ = wait(lambda s: s[0] == "/slack/resp/m", "the refusal")
        assert "not waiting for you" in no["text"], no
        slack_post("/api/bots/slack/interactive", payload("U-JIWOO", "j"), form)
        _, yes, _ = wait(lambda s: s[0] == "/slack/resp/j", "the approval")
        assert "Approved ✓ by Choi Jiwoo" in yes["text"] and yes["replace_original"], yes
        rep = call("GET", f"/api/reports/{r1['id']}", minji)
        assert any(a["step"] == 1 and a["decision"] == "approve" for a in rep["approvals"]), rep["approvals"]
        slack_post("/api/bots/slack/interactive", payload("U-JIWOO", "j2"), form)
        assert "already decided" in wait(lambda s: s[0] == "/slack/resp/j2", "the second click")[1]["text"]
        audit = call("GET", "/api/admin/audit", soyeon)
        assert any("via Slack" in (a["detail"] or "") for a in audit)
        print("✓ approval card to Choi Jiwoo in Slack and KakaoWork (with the AI recommendation and a link); the employee's click refused, "
              "the approver's click approves step 1 (audited 'via Slack'), a second click finds it decided")

        # ---- Microsoft Teams (Bot Framework) ----
        act = {"type": "message", "id": "act-1", "text": "<at>InfraFlow</at> What is the per diem in Tokyo?", "serviceUrl": F,
               "from": {"id": "29:jiwoo", "aadObjectId": "aad-jiwoo"}, "conversation": {"id": "conv-jiwoo", "conversationType": "personal"}}
        assert teams_post(act) == 401
        assert teams_post(act, bf_token(aud="someone-else")) == 401
        assert teams_post(act, bf_token(service="https://evil.example")) == 401
        other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        assert teams_post(act, bf_token(key=other)) == 401
        assert teams_post(act, bf_token()) == 200
        path, reply, auth = wait(lambda s: urllib.parse.unquote(s[0]) == "/v3/conversations/conv-jiwoo/activities/act-1", "the Teams answer")
        assert auth == "Bearer bf-access-token" and "§6" in reply["text"], reply
        r2 = submit_report(minji, "Suwon client visit (Teams)")
        _, tcard, _ = wait(lambda s: urllib.parse.unquote(s[0]) == "/v3/conversations/conv-jiwoo/activities" and "Suwon client visit (Teams)" in json.dumps(s[1], ensure_ascii=False),
                           "the Teams approval card")
        sub = next(a for a in tcard["attachments"][0]["content"]["actions"] if a["type"] == "Action.Submit")
        clicked = {**act, "id": "act-2", "text": "", "value": sub["data"]}
        assert teams_post(clicked, bf_token()) == 200
        _, done, _ = wait(lambda s: urllib.parse.unquote(s[0]) == "/v3/conversations/conv-jiwoo/activities/act-2", "the Teams approval reply")
        assert "Approved ✓" in done["text"], done
        assert any(a["step"] == 1 and a["decision"] == "approve" for a in call("GET", f"/api/reports/{r2['id']}", minji)["approvals"])
        print("✓ Teams: Bot Framework JWT checked (signature from its keys, audience = app ID, serviceUrl claim) — unsigned, other audience, "
              "other service and foreign keys refused; answered with §6; the Adaptive Card's Approve button approves")

        # ---- KakaoWork ----
        assert kw_post("callback", {"type": "submit_action"}, token="wrong")[0] == 403
        code, modal = kw_post("request", {"type": "request_modal", "value": "ask", "react_user_id": 9002})
        assert code == 200 and modal["view"]["blocks"][1]["name"] == "question"
        kw_post("callback", {"type": "submission", "react_user_id": 9002, "value": "ask", "actions": {"question": "도쿄 출장 호텔 한도는?"}})
        _, kwa, _ = wait(lambda s: s[0] == "/v1/messages.send_by_email" and s[1]["email"] == "minji@infraflow.demo" and "§5" in json.dumps(s[1], ensure_ascii=False),
                         "the KakaoWork answer")
        r3 = submit_report(minji, "Suwon client visit (KakaoWork)")
        _, kcard, _ = wait(lambda s: s[0] == "/v1/messages.send_by_email" and s[1]["email"] == "jiwoo@infraflow.demo"
                           and "Suwon client visit (KakaoWork)" in json.dumps(s[1], ensure_ascii=False), "the KakaoWork approval card")
        val = next(b["value"] for b in kcard["blocks"] if b.get("action_name") == "approve")
        kw_post("callback", {"type": "submit_action", "react_user_id": 9001, "action_name": "approve", "value": val})
        wait(lambda s: s[0] == "/v1/messages.send_by_email" and s[1]["email"] == "jiwoo@infraflow.demo" and "승인 완료" in json.dumps(s[1], ensure_ascii=False)
             or (s[1].get("email") == "jiwoo@infraflow.demo" and "Approved ✓" in json.dumps(s[1], ensure_ascii=False)), "the KakaoWork confirmation")
        assert any(a["step"] == 1 and a["decision"] == "approve" for a in call("GET", f"/api/reports/{r3['id']}", minji)["approvals"])
        print("✓ KakaoWork: callback needs the secret token; the 질문하기 modal answers with §5; the approval card's 승인 button approves")
    finally:
        srv.terminate()
        srv.wait()
    try:
        settings_phase()
    finally:
        fake.shutdown()
    print("ALL CHAT TESTS PASSED")


def nw_post(ev, secret=NW["bot_secret"], bot=NW["bot_id"]):
    raw = json.dumps(ev, ensure_ascii=False).encode()
    sig = base64.b64encode(hmac.new(secret.encode(), raw, hashlib.sha256).digest()).decode()
    req = urllib.request.Request(BASE + "/api/bots/naverworks/callback", method="POST", data=raw,
                                 headers={"Content-Type": "application/json", "X-WORKS-Signature": sig, "X-WORKS-BotId": bot})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code


def settings_phase():
    """A real installation: the Admin connects chat apps in Settings (secrets encrypted in the database), not in .env."""
    from cryptography.hazmat.primitives import serialization
    pem = NW_KEY.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()
    tmp = tempfile.mkdtemp()
    env = {**ENV, "DATA_DIR": tmp, "DEMO_MODE": "false", "SEED_DEMO": "true", "REQUIRE_2FA": "", "TEAMS_GRAPH_URL": f"{F}/graph",
           "NAVERWORKS_API_URL": f"{F}/nw/api", "NAVERWORKS_AUTH_URL": f"{F}/nw/token", "KAKAOWORK_APP_KEY": "", "KAKAOWORK_CALLBACK_TOKEN": ""}
    srv = subprocess.Popen([sys.executable, "-m", "uvicorn", "infraflow.main:app", "--port", str(PORT), "--log-level", "warning"], cwd=APP, env=env)
    for _ in range(120):
        try:
            urllib.request.urlopen(BASE + "/api/health", timeout=1)
            break
        except OSError:
            time.sleep(0.25)
    try:
        soyeon, minji = login("jaewon@infraflow.demo"), login("minji@infraflow.demo")    # the IT administrator connects chat apps
        call("GET", "/api/admin/chat", login("soyeon@infraflow.demo"), expect=403)          # not the Admin desk once there is one
        st = call("GET", "/api/admin/chat", soyeon)
        assert st["editable"] and [p["id"] for p in st["platforms"]] == ["slack", "teams", "kakaowork", "naverworks"]
        nwp = next(p for p in st["platforms"] if p["id"] == "naverworks")
        assert not nwp["on"] and nwp["urls"]["Callback URL"].endswith("/api/bots/naverworks/callback")
        call("PUT", "/api/admin/chat", minji, {"platform": "naverworks", "values": NW}, expect=403)
        st = call("PUT", "/api/admin/chat", soyeon, {"platform": "naverworks", "values": {**NW, "private_key": pem}})
        nwp = next(p for p in st["platforms"] if p["id"] == "naverworks")
        assert nwp["on"] and nwp["fields"]["bot_secret"] == {"set": True, "from": "settings", "value": ""}, nwp["fields"]
        assert nwp["fields"]["bot_id"]["value"] == NW["bot_id"] and "nw-bot-secret" not in json.dumps(st) and "PRIVATE KEY" not in json.dumps(st)
        stored = subprocess.run([sys.executable, "-c", "from infraflow import db; print(db.get_setting('chat_apps'))"], cwd=APP, env=env,
                                capture_output=True, text=True).stdout
        assert "naverworks" in stored and "nw-bot-secret" not in stored and "PRIVATE KEY" not in stored, "secrets are encrypted in the database"
        print("✓ Settings → Chat apps: only the IT administrator saves; secrets never come back to the browser and are stored encrypted")

        # ---- NAVER WORKS: signed callbacks only; answers, receipts, approvals
        ev = {"type": "message", "source": {"userId": "nw-minji", "channelId": "c1", "domainId": 1}, "issuedTime": "2026-12-13T05:00:00Z",
              "content": {"type": "text", "text": "도쿄 출장 호텔 한도는?"}}
        assert nw_post(ev, secret="wrong") == 401 and nw_post(ev, bot="999") == 401
        assert nw_post(ev) == 200
        _, msg, _ = wait(lambda s: s[0] == "/nw/api/bots/2000001/users/nw-minji/messages", "the NAVER WORKS answer")
        assert "§5" in msg["content"]["text"], msg
        before = len(call("GET", "/api/expenses", minji))
        nw_post({**ev, "content": {"type": "image", "fileId": "file-123"}})
        _, saved, _ = wait(lambda s: s[0] == "/nw/api/bots/2000001/users/nw-minji/messages" and "보관함" in json.dumps(s[1], ensure_ascii=False)
                           or (s[0].endswith("/nw-minji/messages") and "receipt inbox" in json.dumps(s[1], ensure_ascii=False)), "the receipt reply")
        assert len(call("GET", "/api/expenses", minji)) == before + 1
        r = submit_report(minji, "Suwon client visit (NAVER WORKS)")
        _, card, _ = wait(lambda s: s[0] == "/nw/api/bots/2000001/users/nw-jiwoo/messages" and "NAVER WORKS)" in json.dumps(s[1], ensure_ascii=False),
                          "the NAVER WORKS approval card")
        assert card["content"]["type"] == "button_template", card
        act = next(a for a in card["content"]["actions"] if a["type"] == "message")
        nw_post({"type": "message", "source": {"userId": "nw-minji"}, "content": {"type": "text", "text": act["text"], "postback": act["postback"]}})
        wait(lambda s: s[0].endswith("/nw-minji/messages") and ("not waiting for you" in json.dumps(s[1]) or "결재 차례" in json.dumps(s[1], ensure_ascii=False)),
             "the refusal")
        nw_post({"type": "postback", "source": {"userId": "nw-jiwoo"}, "data": act["postback"]})
        wait(lambda s: s[0].endswith("/nw-jiwoo/messages") and ("Approved ✓" in json.dumps(s[1], ensure_ascii=False) or "승인 완료" in json.dumps(s[1], ensure_ascii=False)),
             "the approval reply")
        assert any(a["step"] == 1 and a["decision"] == "approve" for a in call("GET", f"/api/reports/{r['id']}", minji)["approvals"])
        print("✓ NAVER WORKS: X-WORKS-Signature (bot secret) and bot ID checked; service-account JWT token; answered with §5; an image "
              "(downloaded through the redirect) saved as a receipt; the approval card's button: refused for the employee, approves for the approver")

        # ---- Settings win over .env: a new Slack signing secret replaces the one in .env at once
        body = urllib.parse.urlencode({"command": "/infraflow", "text": "hotel?", "user_id": "U-MINJI", "response_url": f"{F}/slack/resp/s"}).encode()
        form = "application/x-www-form-urlencoded"
        assert slack_post("/api/bots/slack/commands", body, form)[0] == 200
        call("PUT", "/api/admin/chat", soyeon, {"platform": "slack", "values": {"signing_secret": "rotated-secret"}})
        assert slack_post("/api/bots/slack/commands", body, form)[0] == 401
        assert slack_post("/api/bots/slack/commands", body, form, secret="rotated-secret")[0] == 200
        print("✓ settings saved in the app win over .env (a rotated Slack signing secret applies at once)")

        # ---- Teams: installed for everyone through Microsoft Graph
        call("POST", "/api/admin/chat/teams/install", soyeon, {}, expect=400)          # no catalog ID yet
        call("PUT", "/api/admin/chat", soyeon, {"platform": "teams", "values": {"catalog_app_id": GRAPH["catalog"], "tenant_id": "contoso-tenant"}})
        GRAPH["installed"].add("hana@infraflow.demo")
        out = call("POST", "/api/admin/chat/teams/install", soyeon, {})
        n = int(subprocess.run([sys.executable, "-c", "from infraflow import db; print(db.val('SELECT COUNT(*) FROM users WHERE active=1'))"],
                               cwd=APP, env=env, capture_output=True, text=True).stdout)
        assert out["already"] >= 1 and out["installed"] + out["already"] + out["not_found"] == n and out["error"] == 0, out
        assert "jiwoo@infraflow.demo" in GRAPH["installed"]
        upd = {"type": "installationUpdate", "action": "add", "serviceUrl": F, "id": "inst-1",
               "from": {"id": "29:jiwoo", "aadObjectId": "aad-jiwoo-2"}, "conversation": {"id": "conv-jiwoo-2", "conversationType": "personal"}}
        assert teams_post(upd, bf_token()) == 200
        r2 = submit_report(minji, "Suwon client visit (Teams, installed)")
        wait(lambda s: urllib.parse.unquote(s[0]) == "/v3/conversations/conv-jiwoo-2/activities" and "installed)" in json.dumps(s[1], ensure_ascii=False),
             "the approval card in the installed app")
        print(f"✓ Teams: the app installed for everyone through Microsoft Graph ({out['installed']} installed, {out['already']} already had it);"
              " the installation event links the person, and the approval card reaches them without them ever opening the bot")
        call("PUT", "/api/admin/chat", soyeon, {"platform": "naverworks", "clear": True})
        assert not next(p for p in call("GET", "/api/admin/chat", soyeon)["platforms"] if p["id"] == "naverworks")["on"]
        assert nw_post(ev) == 404, "removed: the callback is closed"
        del r2
    finally:
        srv.terminate()
        srv.wait()


if __name__ == "__main__":
    main()
