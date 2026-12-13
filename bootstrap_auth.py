"""
Run this locally on your Windows PC to sign in to the IITM GA6 page once.
The script keeps the browser storage state in memory and posts it directly
to your Railway worker over HTTPS. It does not write cookies to disk.

Requirements:
    py -m pip install playwright requests
    py -m playwright install chromium

Set these environment variables before running:
    WORKER_URL=https://YOUR-RAILWAY-DOMAIN
    BOOTSTRAP_TOKEN=the same secret configured on Railway

Then run:
    py bootstrap_auth.py
"""
import asyncio
import os
import sys

import requests
from playwright.async_api import async_playwright

GA6_URL = "https://exam.sanand.workers.dev/tds-2026-09-ga6"


async def main() -> int:
    worker_url = os.environ.get("WORKER_URL", "").rstrip("/")
    bootstrap_token = os.environ.get("BOOTSTRAP_TOKEN", "")

    if not worker_url.startswith("https://"):
        print("Set WORKER_URL to your HTTPS Railway service URL.")
        return 2
    if len(bootstrap_token) < 24:
        print("Set BOOTSTRAP_TOKEN to the matching secret from Railway.")
        return 2

    async with async_playwright() as p:
        try:
            browser = await p.chromium.launch(headless=False, channel="chrome")
        except Exception:
            print("Could not launch installed Chrome. Installing Playwright Chromium may help:")
            print("  py -m playwright install chromium")
            return 2

        context = await browser.new_context()
        page = await context.new_page()
        await page.goto(GA6_URL, wait_until="domcontentloaded")

        print("\nA Chrome window has opened.")
        print("Sign in with your IITM Google account in that window.")
        print("Wait until the GA6 page visibly says you are logged in.")
        print("Do not share the browser window or its cookies with anyone else.")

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
            print("Login was not detected within 12 minutes. No session was uploaded.")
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
        print(f"Upload failed: {type(exc).__name__}: {exc}")
        return 4

    print("Authenticated browser state uploaded securely to your Railway worker.")
    print("The local browser has been closed; no cookie file was written to disk.")
    print("Check the worker's /status endpoint to confirm it is monitoring.")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
