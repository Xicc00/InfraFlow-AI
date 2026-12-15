"""Browser test of the core demo flow (dev only: needs `pip install playwright && playwright install chromium`).
Employee scans a receipt into a report and submits it; the manager approves it.   python tests/ui_flow_test.py"""
import asyncio
import datetime as dt
import os
import subprocess
import sys
import tempfile
import time
import urllib.request

from playwright.async_api import async_playwright

sys.path.insert(0, os.path.dirname(__file__))
import smoke_test as st  # noqa: E402

SAMPLES = st.APP / "infraflow" / "seed" / "receipts"


async def flow():
    async with async_playwright() as p:
        b = await p.chromium.launch()
        pg = await (await b.new_context(viewport={"width": 1366, "height": 900})).new_page()
        errors = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        await pg.goto(st.BASE)
        await pg.click("text=Employee")                                   # one-click demo login
        await pg.wait_for_selector("text=Good")
        await pg.goto(st.BASE + "/#/receipts")
        await pg.click(".samples button >> nth=0")                          # Tokyo hotel sample
        await pg.wait_for_selector("text=Rules check")
        await pg.wait_for_selector("text=above the 250 USD cap")
        await pg.click("button:has-text('Add to report')")
        await pg.wait_for_selector("text=Open report")
        await pg.click("text=Open report")
        await pg.wait_for_selector("text=Pre-check before you submit")
        await pg.click("button:has-text('Submit for approval')")
        await pg.fill(".modal textarea", "The conference hotel was full.")
        await pg.click(".modal button:has-text('Submit')")
        await pg.wait_for_selector("text=Direct Manager review")
        await pg.click("button[aria-label='Sign out']")
        await pg.click("text=Manager · approver")
        await pg.wait_for_selector("text=Waiting for me")
        await pg.click(".appr-card:has-text('Kim Minji'):has-text('Tokyo client')")
        await pg.wait_for_selector(".decide")
        await pg.click(".decide button:has-text('Approve')")
        await pg.wait_for_selector("text=Approved")
        # Admin desk: fix a wrong answer with an FAQ → the regression check re-runs and passes
        await pg.click("button[aria-label='Sign out']")
        await pg.click("text=Admin desk")
        await pg.wait_for_selector(".side a[href='#/quality']")
        await pg.click(".side a[href='#/quality']")
        await pg.wait_for_selector(".tabs")
        await pg.click(".tabs button:has-text('Wrong answers')")
        await pg.click(".wrong-list button:has-text('Fix with an FAQ') >> nth=0")
        await pg.fill(".modal textarea", "Reimbursements are paid with the next payroll on the 25th of the month after approval (§12.1).")
        await pg.click(".modal button:has-text('Publish FAQ')")
        await pg.wait_for_selector(".reg-result.ok")
        await pg.click(".tabs button:has-text('Wrong answers')")
        await pg.wait_for_selector("text=Fixed by FAQ-")
        # Finance: pay an approved report with the payroll run (§12)
        await pg.click(".side a[href='#/payments']")
        await pg.wait_for_selector("text=Payroll on")
        await pg.click("table tbody tr:first-child input[type=checkbox]")
        await pg.click("button:has-text('Mark 1 as paid')")
        await pg.wait_for_selector("text=marked as paid")
        # Trip pre-approval (§2): the employee asks with the rules' estimate, the manager approves, the number is issued
        await pg.click("button[aria-label='Sign out']")
        await pg.click("text=Employee")
        await pg.wait_for_selector("text=Good")
        await pg.goto(st.BASE + "/#/reports")
        await pg.click("button:has-text('Request pre-approval')")
        await pg.fill(".trip-form input >> nth=0", "Partner workshop")
        await pg.fill(".trip-form input >> nth=1", "Singapore")
        await pg.fill(".trip-form input[type=date] >> nth=0", (dt.date.today() + dt.timedelta(days=30)).isoformat())
        await pg.fill(".trip-form input[type=date] >> nth=1", (dt.date.today() + dt.timedelta(days=33)).isoformat())
        await pg.wait_for_selector(".trip-est li.tot")
        await pg.click(".modal button:has-text('Send for approval')")
        await pg.wait_for_selector("tr:has-text('Singapore') >> text=Waiting for approval")
        await pg.click("button[aria-label='Sign out']")
        await pg.click("text=Manager · approver")
        await pg.wait_for_selector("text=Waiting for me")
        await pg.click(".tabs button:has-text('Trip requests')")
        await pg.click(".card:has-text('Singapore') button:has-text('Approve and issue the number')")
        await pg.click(".modal button:has-text('Approve')")
        await pg.wait_for_selector("text=issued to Kim Minji")
        await pg.click("button[aria-label='Sign out']")
        await pg.click("text=Employee")
        await pg.wait_for_selector("text=Good")
        await pg.goto(st.BASE + "/#/reports")
        await pg.click("tr:has-text('Singapore') button:has-text('Start report')")
        await pg.wait_for_selector("text=Budget vs actual")
        # several receipts at once: read one after the other, each with its own check; open one, save it, go to the next
        await pg.goto(st.BASE + "/#/receipts")
        await pg.set_input_files(".drop input[type=file][multiple]", [str(SAMPLES / "folio_tokyo.pdf"), str(SAMPLES / "eticket_icn_nrt.pdf"),
                                                                      str(SAMPLES / "taxi_seoul.jpg")])
        await pg.wait_for_function("""() => { const b = document.querySelector('.batch'); return b && b.querySelectorAll('tbody tr').length === 3
                                      && !/reading|waiting/.test(b.innerText); }""", timeout=60000)
        assert "Hotel" in await pg.inner_text(".batch tbody tr >> nth=0") or "folio" in await pg.inner_text(".batch tbody tr >> nth=0")
        await pg.click(".batch tbody tr >> nth=0 >> button:has-text('Check')")
        await pg.wait_for_selector(".scan >> text=Rules check")
        await pg.select_option(".scan .save-row select", "")
        await pg.click(".scan button:has-text('Save to inbox')")
        await pg.click(".scan button:has-text('Next receipt')")
        await pg.wait_for_selector(".batch tbody tr.sel")
        assert "Saved" in await pg.inner_text(".batch tbody tr >> nth=0")
        assert await pg.locator(".batch tbody tr.sel").count() == 1
        # a request on a form: "a second monitor" finds the purchase form; the manager approves it under Approvals → Other requests
        await pg.goto(st.BASE + "/#/requests")
        await pg.click("button:has-text('New request')")
        await pg.fill(".modal input >> nth=0", "I need a second monitor")
        await pg.click(".modal button:has-text('Find the form')")
        await pg.wait_for_selector(".modal >> text=Form picked from your words")
        for i, v in enumerate(("27-inch monitor", "1", "320000")):
            await pg.fill(f".modal .fields input >> nth={i}", v)
        await pg.fill(".modal .fields textarea", "Second screen for design reviews")
        await pg.click(".modal button:has-text('Send request')")
        await pg.wait_for_selector(".tickets >> text=27-inch monitor")
        await pg.wait_for_selector(".tickets >> text=Direct Manager")
        await pg.click("button[aria-label='Sign out']")
        await pg.click("text=Manager · approver")
        await pg.wait_for_selector("text=Waiting for me")
        await pg.click(".tabs button:has-text('Other requests')")
        await pg.click(".card:has-text('27-inch monitor') button:has-text('Approve')")
        await pg.click(".modal button:has-text('Approve')")
        await pg.wait_for_selector("text=No requests waiting")
        await pg.click("button[aria-label='Sign out']")
        await pg.click("text=Employee")
        await pg.wait_for_selector("text=Good")
        # the archive sheet of the report approved above
        await pg.goto(st.BASE + "/#/reports")
        await pg.click("tr:has-text('Tokyo client campaign trip')")
        await pg.click("button:has-text('Archive sheet (PDF)')")
        await pg.wait_for_selector(".print-sheet .gyeol")
        await pg.wait_for_selector("text=Approval history")
        await b.close()
        assert not errors, errors
        print("✓ UI flow: demo login → scan receipt → add to report → submit with note → manager approves → admin fixes a wrong answer (regression passes) → Finance pays")
        print("✓ UI flow: three receipts chosen at once are read one after the other; one is checked and saved, Next receipt opens the following one")
        print("✓ UI flow: a request on a form — the purchase form found from “a second monitor”, filled in and sent; the manager approves it")
        print("✓ UI flow: trip pre-approval requested with the rules' estimate → manager approves in Trip requests → report started from the PA → archive sheet with seals")


def main():
    env = {**os.environ, "DATA_DIR": tempfile.mkdtemp(), "AI_PROVIDER": "offline", "GEMINI_API_KEY": "", "ANTHROPIC_API_KEY": "", "OPENAI_BASE_URL": ""}
    srv = subprocess.Popen([sys.executable, "-m", "uvicorn", "infraflow.main:app", "--port", str(st.PORT), "--log-level", "warning"], cwd=st.APP, env=env)
    try:
        for _ in range(60):
            try:
                urllib.request.urlopen(st.BASE + "/api/health", timeout=1)
                break
            except OSError:
                time.sleep(0.25)
        asyncio.run(flow())
    finally:
        srv.terminate()
        srv.wait(5)


if __name__ == "__main__":
    main()
