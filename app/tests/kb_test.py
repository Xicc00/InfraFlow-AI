"""Knowledge-base retrieval: keyword + Korean/Chinese term map quality, offline "not found", and the semantic path
against a fake embedding server (Gemini batchEmbedContents).

    cd app && python tests/kb_test.py
"""
import json
import os
import pathlib
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

APP = pathlib.Path(__file__).resolve().parent.parent
PORT = 8767
os.environ.update({"DATA_DIR": tempfile.mkdtemp(), "AI_PROVIDER": "gemini", "GEMINI_API_KEY": "test-key", "EMBED_PROVIDER": "gemini",
                   "GEMINI_BASE_URL": f"http://127.0.0.1:{PORT}", "EMBED_DIM": "16", "ANTHROPIC_API_KEY": ""})
sys.path.insert(0, str(APP))
from infraflow import db, embed, kb  # noqa: E402

# ---- a fake embedding model: one dimension per concept, so meaning can be checked without a real model ----
CONCEPTS = [["hotel", "accommodation", "ホテル", "宿泊"], ["taxi", "タクシー"], ["receipt", "領収書"], ["card", "カード"],
            ["advance", "前払い"], ["cancel", "キャンセル"], ["visa", "ビザ"], ["insurance", "保険"], ["wedding", "condolence", "結婚"],
            ["meeting room", "会議室"], ["cap", "上限", "limit"], ["per diem", "日当"], ["approval", "承認"], ["courier", "宅配"]]
STATE = {"modern_only": True, "fail": False, "calls": 0, "styles": set()}


def fake_vec(text):
    low = text.lower()
    v = [float(sum(low.count(w.lower()) for w in group)) for group in CONCEPTS]
    v += [0.05] * (16 - len(v))
    return v[:16]


class Fake(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["content-length"])))
        STATE["calls"] += 1
        reqs = body.get("requests") or []
        modern = all("embedContentConfig" in r for r in reqs)
        STATE["styles"].add("modern" if modern else "legacy")
        if STATE["fail"]:
            code, out = 503, {"error": {"message": "overloaded"}}
        elif ":batchEmbedContents" not in self.path or self.headers.get("x-goog-api-key") != "test-key":
            code, out = 404, {"error": {"message": "not found"}}
        elif STATE["modern_only"] and not modern:
            code, out = 400, {"error": {"message": "Invalid JSON payload received. Unknown name \"taskType\""}}
        else:
            code, out = 200, {"embeddings": [{"values": fake_vec(r["content"]["parts"][0]["text"])} for r in reqs]}
        data = json.dumps(out).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


CASES = [("What is the hotel limit in Seoul?", "§5"), ("Can I take KTX first class?", "§7"), ("Who pays the no-show fee if I miss my hotel?", "§15"),
         ("Can I get an advance for a 10-day trip to London?", "§14"), ("I lost my hotel receipt. What should I do?", "§9"),
         ("What is a cost center code? My team calls it a budget code.", "§22"), ("How much is reimbursed for using my own car?", "§7"),
         ("도쿄 출장 호텔 한도는 얼마인가요?", "§5"), ("법카로 결제했는데 영수증 따로 필요해요?", "§13"), ("去东京出差的酒店上限是多少？", "§5"),
         ("我们部门叫“预算代码”，表格上应该填什么？", "§22"), ("晚上11点从机场打车可以报销吗？", "§7"), ("会议室怎么预订？", "GA-4"),
         ("How do I order business cards?", "GA-3"), ("My father passed away, what support does the company give?", "GA-6"),
         ("Can I bring my wife on a business trip?", "§18"), ("Can I claim a team dinner with colleagues?", "§6"),
         ("When will I get my money back?", "§12"), ("간이영수증도 되나요?", "§9"), ("출장 중에 아프면 어떻게 하나요?", "§17"),
         ("Can alcohol be included at a client dinner?", "§8"), ("How many days do I have to submit my expense report?", "§10"),
         ("출장 가지급금 신청할 수 있나요?", "§14"), ("비행기 취소 수수료는 누가 내나요?", "§15"), ("学会注册费可以报销吗？", "§16"),
         ("Can I keep my airline miles?", "§4"), ("My manager is on vacation, who approves my report?", "§3"),
         ("Can I use the corporate card for a personal purchase?", "§13"), ("快递几点前要送到？", "GA-7"), ("Are visa fees reimbursable?", "FAQ"),
         ("Who approves a 3,000,000 KRW report?", "§3"), ("팀 회식비 청구할 수 있나요?", "§6"), ("출입증을 잃어버렸어요", "GA-5")]
GAPS = ["Can I expense mobile data roaming abroad?", "Is laundry covered on a 7-day trip?", "Can I bring my dog to the office party?",
        "Can I take my cat on a business trip?", "휴대폰 로밍 요금도 청구할 수 있나요?", "出差时洗衣服的费用能报销吗？"]


def main():
    srv = HTTPServer(("127.0.0.1", PORT), Fake)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    db.init()
    seed_dir = APP / "infraflow" / "seed"
    kb.add_document("Business Travel & Expense Policy v2.1", "policy.md", "policy", (seed_dir / "policy.md").read_text(encoding="utf-8"))
    kb.add_document("General Affairs Guide v1.1", "ga_guide.md", "policy", (seed_dir / "ga_guide.md").read_text(encoding="utf-8"))
    kb.add_faq("Are visa fees reimbursable?", "Yes. Visa fees for an approved overseas business trip are reimbursed as an Other expense with the receipt.")
    chunks = kb.active_chunks()
    refs = [c["ref"] for c in chunks]
    assert refs[:22] == [f"§{i}" for i in range(1, 23)] and "GA-1" in refs and "GA-8" in refs and refs[-1] == "FAQ-1", refs
    print(f"✓ chunking: {len(chunks)} sections, § and GA- tags kept")
    bmap = kb.basis()["map"]
    missing = [r for r in refs if not r.startswith("FAQ") and not bmap.get(r)]
    assert not missing, f"sections without a documented basis: {missing}"
    print(f"✓ traceability: all {len(refs) - 1} policy and GA sections have a basis entry in policy_basis.md")
    from infraflow import rules
    pd_a = rules.per_diem({"start_date": "2026-11-28", "end_date": "2026-11-30", "overseas": 1, "destination": "Tokyo"})
    pd_b = rules.per_diem({"start_date": "2026-11-28", "end_date": "2026-11-30", "overseas": 1, "destination": "Hanoi"})
    pd_k = rules.per_diem({"start_date": "2026-11-28", "end_date": "2026-11-28", "overseas": 0, "destination": "Busan"})
    assert pd_a["rate_krw"] == 100 * 1400 and pd_b["rate_krw"] == 70 * 1400 and pd_k["total_krw"] == 50000, (pd_a, pd_b, pd_k)
    print("✓ per diem follows §6.1: Tier A 100 USD, other overseas 70 USD, domestic 50,000 KRW (same-day = 1 day)")

    # 1) keyword + term map, no model
    ok = 0
    for q, want in CASES:
        r = kb.retrieve(q, semantic=False)
        got = [c["ref"] for c in r["chunks"] if c["via"] != ["fallback"]][:3]
        hit = any(g == want or (want == "FAQ" and g.startswith("FAQ")) for g in got)
        ok += hit
        if not hit:
            print("  ✗", q, "→", got)
    assert ok >= len(CASES) - 1, f"{ok}/{len(CASES)}"
    print(f"✓ keyword + KO/ZH term map: {ok}/{len(CASES)} questions find the right section in the top 3")
    for q in GAPS:
        r = kb.retrieve(q, semantic=False)
        assert kb.extractive_answer(q, r) is None, (q, r["confidence"], [c["ref"] for c in r["chunks"]][:3])
    assert kb.extractive_answer(CASES[0][0], kb.retrieve(CASES[0][0], semantic=False))
    print(f"✓ offline: {len(GAPS)} uncovered questions (roaming, laundry, pets) say 'not found' instead of quoting something unrelated")
    r = kb.retrieve("도쿄 출장 호텔 한도는 얼마인가요?", semantic=False)
    assert r["translated"] and r["translated"][0]["term"] in ("호텔", "도쿄", "한도"), r["translated"]
    r = kb.retrieve("我们部门叫“预算代码”，表格上应该填什么？", semantic=False)
    assert r["glossary_hits"] and r["glossary_hits"][0]["term"] == "Cost Center Code" and r["topic"] == "§22", r["glossary_hits"]
    print("✓ glossary: a Chinese department word (预算代码) is explained as the Finance term (§22)")

    # 2) semantic path: modern request shape required → the client switches from legacy after one 400
    assert embed.provider() == "gemini"
    job = embed._state.get("job")
    if job:
        job.join(10)                    # uploads start embedding in the background
    embed.index(chunks)
    n = len(embed.cached(chunks))
    assert n == len(chunks) and "modern" in STATE["styles"], (n, STATE)
    calls = STATE["calls"]
    assert embed.index(chunks) == 0 and STATE["calls"] == calls, "cached vectors must not be embedded again"
    print(f"✓ semantic index: {n} sections embedded once (request shape auto-detected), then served from the cache")
    q = "東京のホテルの上限は？"     # Japanese: not in the term map, only meaning can find it
    r = kb.retrieve(q)
    assert r["mode"] == "hybrid" and r["chunks"][0]["ref"] == "§5" and "meaning" in r["chunks"][0]["via"], [(c["ref"], c["via"]) for c in r["chunks"]]
    r2 = kb.retrieve("Can I take KTX first class?")
    assert r2["chunks"][0]["ref"] == "§7" and "keywords" in r2["chunks"][0]["via"], [(c["ref"], c["via"]) for c in r2["chunks"]]
    print("✓ hybrid: a Japanese question finds §5 by meaning; keyword hits still lead when they exist")

    # 3) failures never break retrieval
    STATE["fail"] = True
    embed._state["down_until"] = 0
    r = kb.retrieve("What is the hotel limit in Seoul?")
    assert r["chunks"][0]["ref"] == "§5" and r["mode"] == "keywords", r["mode"]
    st = embed.status(chunks)
    assert st["cooling_down"] and "503" in st["error"], st
    print("✓ embedding server down → keyword search answers, semantic search pauses for", embed.COOLDOWN_S, "s")
    srv.shutdown()
    print("ALL KNOWLEDGE-BASE TESTS PASSED")


if __name__ == "__main__":
    main()
