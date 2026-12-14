"""End-to-end smoke test: starts the real server on a temporary database and walks through every role.

    cd app && python tests/smoke_test.py          (uses the offline AI mode, no API key needed)
"""
import hashlib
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
PORT = int(os.environ.get("SMOKE_PORT", "8765"))
BASE = f"http://127.0.0.1:{PORT}"


def call(method, path, token=None, data=None, expect=200, lang=None):
    req = urllib.request.Request(BASE + path, method=method, data=json.dumps(data).encode() if data is not None else None,
                                 headers={"Content-Type": "application/json", **({"Authorization": f"Bearer {token}"} if token else {}),
                                          **({"X-Lang": lang} if lang else {})})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            code, body = r.status, r.read()
    except urllib.error.HTTPError as e:
        code, body = e.code, e.read()
    out = json.loads(body) if body[:1] in (b"{", b"[") else body
    assert code == expect, f"{method} {path} → {code} (expected {expect}): {out}"
    return out


def login(who):
    return call("POST", "/api/auth/login", data={"email": f"{who}@infraflow.demo", "password": "demo1234"})["token"]


def main():
    tmp = tempfile.mkdtemp()
    env = {**os.environ, "DATA_DIR": tmp, "AI_PROVIDER": "offline", "DEMO_MODE": "true", "GEMINI_API_KEY": "", "ANTHROPIC_API_KEY": "", "OPENAI_BASE_URL": ""}
    srv = subprocess.Popen([sys.executable, "-m", "uvicorn", "infraflow.main:app", "--port", str(PORT), "--log-level", "warning"], cwd=APP, env=env)
    try:
        for _ in range(60):
            try:
                urllib.request.urlopen(BASE + "/api/health", timeout=1)
                break
            except OSError:
                time.sleep(0.25)
        cfg = call("GET", "/api/config")
        assert cfg["demo_mode"] and len(cfg["demo_accounts"]) == 6, cfg
        call("POST", "/api/auth/login", data={"email": "minji@infraflow.demo", "password": "wrong"}, expect=401)

        # --- employee ---
        emp = login("minji")
        assert call("GET", "/api/me", emp)["user"]["department"] == "Marketing"
        call("GET", "/api/reports", None, expect=401)
        a = call("POST", "/api/ask", emp, {"question": "What is the hotel limit for a business trip to Tokyo?"})
        assert a["found"] and "250 USD" in a["answer"] and a["sources"][0]["ref"] == "§5", a
        g = call("POST", "/api/ask", emp, {"question": "My team calls it a budget code — what do I put on the form?"})
        assert g["found"] and g["glossary"] and g["glossary"][0]["term"] == "Cost Center Code", g
        faq = call("POST", "/api/ask", emp, {"question": "Are visa fees reimbursable?"})
        assert faq["found"] and any(s["ref"].startswith("FAQ") for s in faq["sources"]), faq
        nf = call("POST", "/api/ask", emp, {"question": "Can I bring my dog to the office party?"})
        assert not nf["found"], nf
        call("POST", f"/api/questions/{a['id']}/csat", emp, {"csat": "sat"})
        t = call("POST", f"/api/questions/{nf['id']}/escalate", emp, {"note": "Asking for the year-end party."})
        print("✓ ask, glossary, FAQ, not-found, escalate")

        s = call("POST", "/api/receipts/scan", emp, {"sample": "hotel_tokyo"})
        assert s["fields"]["currency"] == "JPY" and s["fields"]["nights"] == 2, s
        reps = call("GET", "/api/reports", emp)
        draft = next(r for r in reps if r["status"] == "draft")
        e = call("POST", "/api/expenses", emp, {"fields": s["fields"], "extra": {}, "receipt": s["receipt"], "receipt_hash": s["receipt_hash"],
                                                "source": s["source"], "report_id": draft["id"]})
        assert any(c["id"] == "HOTEL_CAP" for c in e["checks"]), e["checks"]
        dup = call("POST", "/api/receipts/check", emp, {"fields": s["fields"], "receipt": s["receipt"], "receipt_hash": s["receipt_hash"]})
        assert any(c["id"] == "DUPLICATE" for c in dup["checks"]), dup
        d = call("POST", "/api/receipts/scan", emp, {"sample": "dinner_seoul"})
        d["fields"]["category"] = "Client Entertainment"
        e2 = call("POST", "/api/expenses", emp, {"fields": d["fields"], "extra": {}, "receipt": d["receipt"], "receipt_hash": d["receipt_hash"]})
        assert any(c["id"] == "ENT_ATTENDEES" and c["sev"] == "error" for c in e2["checks"])
        assert any(c["id"] == "ENT_CARD" and c["sev"] == "error" for c in e2["checks"]), "§8.8: client dinner on a personal card"
        e2 = call("PATCH", f"/api/expenses/{e2['id']}", emp, {"extra": {"purpose": "Contract talk", "attendees": "Tanaka (ABC), Sato (ABC), Kim Minji"},
                                                             "report_id": draft["id"], "payment": "corporate"})
        assert not any(c["sev"] == "error" for c in e2["checks"]) and any(c["id"] == "OUTSIDE_TRIP" for c in e2["checks"]), e2["checks"]
        rep = call("GET", f"/api/reports/{draft['id']}", emp)
        assert rep["precheck"]["per_diem"]["days"] == 4 and rep["precheck"]["chain"] == ["Direct Manager", "Department Head"], rep["precheck"]
        sub = call("POST", f"/api/reports/{draft['id']}/submit", emp, {})
        assert sub["status"] == "submitted" and sub["ai"]["rec"] == "review", sub["ai"]
        print("✓ receipts (OCR sample, hotel cap, duplicate, attendees), per diem, approval chain, submit")

        # --- manager ---
        mgr = login("jiwoo")
        inbox = call("GET", "/api/approvals", mgr)
        assert len(inbox) == 4 and {x["ai_rec"] for x in inbox} == {"approve", "review", "return"}, [(x["code"], x["ai_rec"]) for x in inbox]
        mine = next(x for x in inbox if x["id"] == draft["id"])
        call("POST", f"/api/approvals/{mine['approval_id']}/decide", mgr, {"decision": "return"}, expect=400)
        r2 = call("POST", f"/api/approvals/{mine['approval_id']}/decide", mgr, {"decision": "approve"})
        assert "Department Head" in r2["stage"], r2["stage"]
        call("POST", f"/api/reports/{draft['id']}/feedback", mgr, {"value": 1})
        call("GET", "/api/kb/docs", mgr, expect=403)
        print("✓ manager inbox with 3 recommendation types, approve → routed to Department Head")

        # --- admin ---
        adm = login("soyeon")
        tickets = call("GET", "/api/tickets?all=1", adm)
        assert any(x["id"] == t["ticket_id"] for x in tickets)
        call("POST", f"/api/tickets/{t['ticket_id']}/draft", adm)
        call("POST", f"/api/tickets/{t['ticket_id']}/answer", adm, {"answer": "Pets are not allowed at company events.", "publish": True,
                                                                   "faq_question": "Can I bring my dog to a company event?"})
        again = call("POST", "/api/ask", emp, {"question": "Can I bring my dog to the company event?"})
        assert again["found"] and any(x["ref"].startswith("FAQ") for x in again["sources"]), again
        up = call("POST", "/api/kb/docs", adm, {"filename": "it_policy.md", "data": __import__("base64").b64encode(
            b"# IT Policy\n\n## Laptop replacement\nLaptops are replaced every 4 years. Request through the IT portal.\n").decode()})
        assert up["chunks"] == 1
        lap = call("POST", "/api/ask", emp, {"question": "When is my laptop replaced?"})
        assert lap["found"] and "4 years" in lap["answer"], lap
        q = call("GET", "/api/review", adm)
        call("POST", f"/api/questions/{q['queue'][0]['id']}/review", adm, {"review": "correct"})
        deps = call("GET", "/api/admin/departments", adm)
        call("POST", "/api/admin/users", adm, {"name": "New Person", "email": "new@infraflow.demo", "role": "employee", "department_id": deps[0]["id"], "password": "short"}, expect=400)
        call("POST", "/api/admin/users", adm, {"name": "New Person", "email": "new@infraflow.demo", "role": "employee", "department_id": deps[0]["id"], "password": "longenough1"})
        assert call("POST", "/api/auth/login", data={"email": "new@infraflow.demo", "password": "longenough1"})["user"]["name"] == "New Person"
        call("PATCH", f"/api/admin/departments/{deps[0]['id']}", adm, {"cost_center": "bad"}, expect=400)
        print("✓ admin: ticket → answer → FAQ learned, document upload → answerable, quality review")

        # --- executive ---
        exe = login("hana")
        ins = call("GET", "/api/insights", exe)
        k = ins["kpis"]
        assert (k["tally_reduction"], k["accuracy"], k["w3_hours"], k["wau_w3"]) == (55, 92, 3.1, 7), k
        assert [w["csat"] for w in ins["weekly"][:3]] == [71, 83, 93], ins["weekly"]
        assert {d["name"] for d in ins["departments"]} >= {"Sales", "Marketing", "IT", "Operations"} and ins["go"], ins["criteria"]
        assert call("POST", "/api/insights/ai", exe)["text"]
        fin = call("GET", "/api/approvals", exe)
        assert len(fin) == 1 and fin[0]["label"] == "Finance Director"
        call("POST", "/api/admin/reset", exe, expect=403)
        print(f"✓ executive insights: −{k['tally_reduction']}% repeat questions, CSAT {k['csat']}%, accuracy {k['accuracy']}%, "
              f"weekly CSAT {[w['csat'] for w in ins['weekly'][:3]]}")
        call("POST", "/api/admin/reset", adm, lang="zh")              # clicked in the Chinese interface
        assert len(call("GET", "/api/approvals", login("jiwoo"))) == 3
        answers = " ".join(x["answer"] or "" for x in call("GET", "/api/review", login("soyeon"), lang="zh")["queue"])
        assert "Here is what the policy says" in answers and "政策原文如下" not in answers, answers[:300]
        print("✓ demo reset (from the Chinese interface: the demo data is still written in English)")
        # --- the assistant in the corner (Flower), without a model ---
        emp = login("minji")
        ps = call("GET", "/api/pet/status", emp)
        assert ps["tasks"]["todo"] == 1 and ps["tasks"]["waiting"] == 1, ps["tasks"]
        assert [j["key"] for j in ps["journeys"]] == ["draft", "payday", "approval", "trip_waiting"], ps["journeys"]
        assert ps["journeys"][2]["vals"]["name"] == "Choi Jiwoo" and ps["suggestions"][0]["key"] == "s_draft", ps
        mgr = call("GET", "/api/pet/status", login("jiwoo"))
        assert mgr["tasks"]["approvals"] == 3 and mgr["tasks"]["trips"] == 1 and mgr["suggestions"][0]["key"] == "s_approvals", mgr
        hi = call("POST", "/api/pet/chat", emp, {"message": "你好"}, lang="zh")
        assert hi["engine"] == "offline" and hi["reply"].startswith("Kim Minji，你好"), hi
        assert call("POST", "/api/pet/chat", emp, {"message": "What's left on my list?"})["show"] == "tasks"
        pol = call("POST", "/api/pet/chat", emp, {"message": "What is the hotel limit in Tokyo?"})
        assert "250 USD" in pol["reply"] and pol["sources"][0]["ref"] == "§5", pol
        call("POST", "/api/pet/chat", emp, {"message": "  "}, expect=400)
        manifest = json.loads((APP / "web" / "src" / "pet" / "manifest.json").read_text())
        for name, a in manifest["anims"].items():                     # every animation the app asks for, under its fingerprint
            assert (APP / "infraflow" / "pet" / f"{name}.mp4").is_file(), name
            assert hashlib.sha1((APP / "infraflow" / "pet" / f"{name}.mp4").read_bytes()).hexdigest()[:10] == a["v"], f"{name}: manifest is stale"
        with urllib.request.urlopen(BASE + f"/pet/idle.mp4?v={manifest['anims']['idle']['v']}") as r:
            assert r.headers["content-type"] == "video/mp4" and "immutable" in r.headers["cache-control"] and len(r.read()) > 10000
            assert "media-src 'self' blob:" in r.headers["content-security-policy"]
        with urllib.request.urlopen(BASE + "/pet/idle.mp4") as r:       # an old address: the browser checks back every time
            assert r.headers["cache-control"] == "no-cache", r.headers["cache-control"]
        print("✓ assistant: tasks, trips on a four-step line and suggestions per role; offline chat (Chinese greeting, tasks, policy quote);"
              " animations served under their fingerprints, so no browser keeps an older picture\nALL SMOKE TESTS PASSED")
    finally:
        srv.terminate()
        srv.wait(5)


if __name__ == "__main__":
    main()
