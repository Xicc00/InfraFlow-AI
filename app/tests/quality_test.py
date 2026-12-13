"""The answer-quality loop: review → reason → fix as FAQ → regression check, and regressions caught after a
knowledge-base change.     cd app && python tests/quality_test.py"""
import os
import subprocess
import sys
import tempfile
import time
import urllib.request

sys.path.insert(0, os.path.dirname(__file__))
import smoke_test as st  # noqa: E402


def wait_for_run(adm, trigger_part, before_id, timeout=20):
    end = time.time() + timeout
    while time.time() < end:
        last = st.call("GET", "/api/quality", adm)["regression"]["last"]
        if last and last["id"] > before_id and trigger_part in last["trigger"]:
            return last
        time.sleep(0.3)
    raise AssertionError(f"no regression run for '{trigger_part}'")


def flow():
    adm, exe, emp = st.login("soyeon"), st.login("hana"), st.login("minji")
    q = st.call("GET", "/api/quality", adm)
    assert q["accuracy"] == 92 and q["reviewed"] == 50 and len(q["wrong"]) == 4 and q["fixed"] == 0, q
    assert {r["key"] for r in q["reasons"]} == {"wrong_section", "incomplete", "misread"}, q["reasons"]
    assert [w["week"] for w in q["weeks"]][:3] == [1, 2, 3] and all(w["gap_rate"] is not None for w in q["weeks"]), q["weeks"]
    base = q["regression"]["last"]
    assert base["total"] >= 15 and base["passed"] == base["total"], base
    st.call("GET", "/api/quality", exe)                                    # executives can see it
    st.call("POST", "/api/quality/regression", exe, {}, expect=403)        # …but not change anything
    st.call("GET", "/api/quality", emp, expect=403)
    print(f"✓ overview: accuracy 92% of 50, 4 wrong with reasons, weekly gap rate, baseline regression {base['passed']}/{base['total']}")

    # a live answer reviewed wrong, with the correct answer → published as FAQ → becomes a regression case that passes
    a = st.call("POST", "/api/ask", emp, {"question": "Can I claim a gym membership as a business expense?"})
    st.call("POST", f"/api/questions/{a['id']}/review", adm, {"review": "wrong", "reason": "should_not_answer"}, expect=200)
    a2 = st.call("POST", "/api/ask", emp, {"question": "Can I expense a co-working day pass while travelling?"})
    st.call("POST", f"/api/questions/{a2['id']}/review", adm, {"review": "wrong", "reason": "bogus"}, expect=400)
    st.call("POST", f"/api/questions/{a2['id']}/review", adm,
            {"review": "wrong", "reason": "policy_gap", "answer": "Yes. A co-working day pass on a business trip is reimbursed up to 30,000 KRW per day as an Other expense with the receipt."})
    run = wait_for_run(adm, "fixed with an FAQ", base["id"])
    case = [c for c in st.call("GET", "/api/quality", adm)["wrong"] if c["id"] == a2["id"]][0]
    assert case["fix_ref"] and case["fix_ref"].startswith("FAQ-") and case["review_reason"] == "policy_gap", case
    assert run["passed"] == run["total"] == base["total"] + 1, run
    again = st.call("POST", "/api/ask", emp, {"question": "Can I expense a co-working day pass while travelling?"})
    assert again["found"] and any(s["ref"] == case["fix_ref"] for s in again["sources"]), again
    print(f"✓ wrong answer → reason + correct answer → {case['fix_ref']} → next employee gets it; regression {run['passed']}/{run['total']}")

    # fix one of the pilot's wrong answers afterwards
    w = next(x for x in st.call("GET", "/api/quality", adm)["wrong"] if not x["fix_ref"] and x["review_reason"] == "misread")
    st.call("POST", f"/api/questions/{w['id']}/fix", adm, {"answer": "short"}, expect=400)
    fx = st.call("POST", f"/api/questions/{w['id']}/fix", adm,
                 {"answer": "Tokyo is a Tier A city: the hotel cap is 250 USD per night, taxes included (§5). Above that you pay the difference unless your Department Head approved an exception before booking (§5.1)."})
    assert fx["regression"]["passed"] == fx["regression"]["total"], fx["regression"]
    st.call("POST", f"/api/questions/{a['id']}/fix", adm, {"answer": "x" * 20}, expect=200)       # a wrong one can be fixed later
    print("✓ fixing a pilot answer later re-runs the check right away")

    # a knowledge-base change that breaks answers is caught
    policy = next(d for d in st.call("GET", "/api/kb/docs", adm) if d["title"].startswith("Business Travel"))
    last = st.call("GET", "/api/quality", adm)["regression"]["last"]["id"]
    st.call("PATCH", f"/api/kb/docs/{policy['id']}", adm, {"status": "inactive"})
    broken = wait_for_run(adm, "switched off", last)
    assert broken["passed"] < broken["total"] and broken["failed"] and broken["failed"][0]["expected"].startswith("§"), broken
    st.call("PATCH", f"/api/kb/docs/{policy['id']}", adm, {"status": "active"})
    fixed = st.call("POST", "/api/quality/regression", adm, {})
    assert fixed["passed"] == fixed["total"], fixed
    hist = st.call("GET", "/api/quality", adm)["regression"]["history"]
    assert len(hist) >= 4 and any(h["passed"] < h["total"] for h in hist), hist
    print(f"✓ switching the policy off: regression {broken['passed']}/{broken['total']} (caught); back on: {fixed['passed']}/{fixed['total']}")


def main():
    env = {**os.environ, "DATA_DIR": tempfile.mkdtemp(), "AI_PROVIDER": "offline", "DEMO_MODE": "true", "DEMO_LOCKS": "false",   # switches the policy off
           "GEMINI_API_KEY": "", "ANTHROPIC_API_KEY": "",
           "OPENAI_BASE_URL": "", "EMBED_PROVIDER": "off"}
    srv = subprocess.Popen([sys.executable, "-m", "uvicorn", "infraflow.main:app", "--port", str(st.PORT), "--log-level", "warning"], cwd=st.APP, env=env)
    try:
        for _ in range(80):
            try:
                urllib.request.urlopen(st.BASE + "/api/health", timeout=1)
                break
            except OSError:
                time.sleep(0.25)
        flow()
        print("ALL QUALITY TESTS PASSED")
    finally:
        srv.terminate()
        srv.wait(5)


if __name__ == "__main__":
    main()
