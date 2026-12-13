"""
Run locally on Windows to sign in to the IITM GA6 page once.
Browser storage remains in memory and is transferred only to your HTTPS
Railway worker. No cookies are written to a local file.
"""
import asyncio
import os
import requests
from playwright.async_api import async_playwright

GA6_URL = "https://exam.sanand.workers.dev/tds-2026-09-ga6"


async def main() -> int:
    worker_url = os.environ.get("WORKER_URL", "").rstrip("/")
    bootstrap_token = os.environ.get("BOOTSTRAP_TOKEN", "")

    if not worker_url.startswith("https://"):
        print("Set WORKER_URL to your HTTPS Railway service URL.")
        return 2
    if len(bootstrap_token) < 32:
        print("Set BOOTSTRAP_TOKEN to the matching secret configured in Railway.")
        return 2

    async with async_playwright() as p:
        browser = None
        try:
            browser = await p.chromium.launch(headless=False, channel="chrome")
        except Exception:
            print("Chrome channel was unavailable; using Playwright Chromium.")
            try:
                browser = await p.chromium.launch(headless=False)
            except Exception as exc:
                print(f"Browser launch failed: {type(exc).__name__}: {exc}")
                print("Install Playwright Chromium with: py -m playwright install chromium")
                return 2

        context = await browser.new_context()
        page = await context.new_page()
        await page.goto(GA6_URL, wait_until="domcontentloaded")

        print("\\nA browser window has opened.")
        print("Sign in with your IITM Google account.")
        print("Wait until the GA6 page says you are logged in.")
        print("The session will be sent to your Railway worker over HTTPS.")
        authenticated = False
        for _ in range(240):
            try:
                body = await page.locator("body").inner_text(timeout=5000)
                if "You are logged in as" in body and "@ds.study.iitm.ac.in" in body:
                    authenticated = True
                    break
            except Exception:
                pass
            await page.wait_for_timeout(3000)

        if not authenticated:
            print("Login was not detected within 12 minutes. Nothing was uploaded.")
            await browser.close()
            return 3

        storage_state = await context.storage_state()
        await browser.close()

    try:
        response = requests.post(
            worker_url + "/bootstrap",
            json={"storage_state": storage_state},
            headers={"X-Bootstrap-Token": bootstrap_token},
            timeout=30,
        )
        response.raise_for_status()
    except Exception as exc:
        print(f"Secure upload failed: {type(exc).__name__}: {exc}")
        return 4

    print("Authenticated browser session uploaded securely.")
    print("No cookie or storage-state file was written to this PC.")
    print(f"Worker status: {worker_url}/status")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
