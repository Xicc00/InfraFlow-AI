"""Screenshots of the v1.6 screens (temporary branch only). Prints them base64-encoded into the log."""
import asyncio
import base64
import pathlib
import sys

sys.path.insert(0, "app")
from playwright.async_api import async_playwright  # noqa: E402
from infraflow import mfa  # noqa: E402

OUT = pathlib.Path("shots")
OUT.mkdir(exist_ok=True)


async def shot(pg, name, full=False):
    await pg.wait_for_timeout(900)
    await pg.screenshot(path=str(OUT / f"{name}.jpg"), type="jpeg", quality=82, full_page=full)
    print("shot", name, flush=True)


async def real(p):
    b = await p.chromium.launch()
    pg = await (await b.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=1)).new_page()
    errs = []
    pg.on("pageerror", lambda e: errs.append(str(e)))
    await pg.goto("http://127.0.0.1:8801/")
    await pg.wait_for_selector("text=Sign in")
    await shot(pg, "r01-login")
    await pg.fill("input[type=email]", "admin@acme.example")
    await pg.fill("input[type=password]", "Acme-Admin-Start-2026")
    await pg.click("form button[type=submit]")
    await pg.wait_for_selector(".modal footer button")
    await shot(pg, "r02a-privacy")
    await pg.click(".modal footer button")                     # a real installation: the privacy notice comes first
    await pg.wait_for_selector("text=Show the QR code")
    await shot(pg, "r02-mfa-required")
    await pg.click("text=Show the QR code")
    await pg.wait_for_selector(".mfa-qr")
    await shot(pg, "r03-mfa-qr")
    secret = (await pg.inner_text(".mfa-key code")).replace(" ", "")
    await pg.fill(".mfa-setup input", mfa.code_at(secret, mfa.counter_now()))
    await pg.click(".mfa-setup button[type=submit]")
    await pg.wait_for_selector(".recovery-codes")
    await shot(pg, "r04-recovery-codes")
    await pg.click("text=I saved them — continue")
    await pg.wait_for_timeout(1500)
    await pg.goto("http://127.0.0.1:8801/#/settings")
    await pg.wait_for_selector("text=Plan & usage")
    await pg.locator("text=Plan & usage").first.scroll_into_view_if_needed()
    await pg.evaluate("window.scrollBy(0, -80)")
    await shot(pg, "r05-plan")
    await pg.locator("text=Check-up before real data").first.scroll_into_view_if_needed()
    await pg.evaluate("window.scrollBy(0, -260)")
    await shot(pg, "r06-checkup")
    await pg.click(".assistant-btn")
    await pg.wait_for_selector(".pet-panel")
    await shot(pg, "r07-assistant")
    await pg.keyboard.press("Escape")
    await pg.click("button[aria-label='Sign out']")
    await pg.fill("input[type=email]", "admin@acme.example")
    await pg.fill("input[type=password]", "Acme-Admin-Start-2026")
    await pg.click("form button[type=submit]")
    await pg.wait_for_selector("text=Two-step sign-in")
    await shot(pg, "r08-login-code")
    await pg.fill("input[autocomplete=one-time-code]", mfa.code_at(secret, mfa.counter_now() + 1))
    await pg.click("form button[type=submit]")
    await pg.wait_for_selector(".side")
    await shot(pg, "r09-signed-in")
    cookies = await pg.context.cookies()
    print("cookies", [(c["name"], c["httpOnly"], c["sameSite"]) for c in cookies], flush=True)
    print("localStorage token:", await pg.evaluate("localStorage.getItem('infraflow-token')"), flush=True)
    print("page errors:", errs, flush=True)
    await b.close()


async def demo(p):
    b = await p.chromium.launch()
    pg = await (await b.new_context(viewport={"width": 1440, "height": 900})).new_page()
    errs = []
    pg.on("pageerror", lambda e: errs.append(str(e)))
    await pg.goto("http://127.0.0.1:8802/")
    await pg.click("text=Admin desk")
    await pg.wait_for_selector(".side")
    await pg.click("button[aria-label='My account']") if await pg.locator("button[aria-label='My account']").count() else None
    await pg.wait_for_timeout(800)
    if await pg.locator(".twostep").count():
        await shot(pg, "d01-account")
        await pg.keyboard.press("Escape")
    await pg.goto("http://127.0.0.1:8802/#/settings")
    await pg.wait_for_selector("text=Plan & usage")
    await pg.locator("text=Plan & usage").first.scroll_into_view_if_needed()
    await pg.evaluate("window.scrollBy(0, -80)")
    await shot(pg, "d02-plan")
    await pg.locator("text=Check-up before real data").first.scroll_into_view_if_needed()
    await pg.evaluate("window.scrollBy(0, -260)")
    await shot(pg, "d03-checkup")
    await pg.evaluate("localStorage.setItem('infraflow-lang','zh')")
    await pg.reload()
    await pg.wait_for_selector("text=套餐与用量")
    await pg.locator("text=套餐与用量").first.scroll_into_view_if_needed()
    await pg.evaluate("window.scrollBy(0, -80)")
    await shot(pg, "d04-plan-zh")
    print("demo page errors:", errs, flush=True)
    await b.close()


async def main():
    async with async_playwright() as p:
        await real(p)
        await demo(p)


asyncio.run(main())
for f in sorted(OUT.glob("*.jpg")):
    print(f"@@FILE {f.name}")
    data = base64.b64encode(f.read_bytes()).decode()
    for i in range(0, len(data), 2000):
        print(data[i:i + 2000])
    print("@@END")
