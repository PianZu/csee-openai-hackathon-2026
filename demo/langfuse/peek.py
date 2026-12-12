"""Log in to the local Langfuse once (seed login from observability/langfuse.env) and screenshot pages.

    python demo/langfuse/peek.py /project/agnes/traces [more paths ...]

Saves the session to demo/build/langfuse/state.json, screenshots to demo/build/langfuse/shots/.
"""
import asyncio
import re
import sys
from pathlib import Path

from playwright.async_api import async_playwright

ROOT = Path(__file__).resolve().parents[2]
BUILD = ROOT / "demo" / "build" / "langfuse"
STATE = BUILD / "state.json"
BASE = "http://localhost:3000"


def seed_login() -> tuple[str, str]:
    env = dict(line.split("=", 1) for line in (ROOT / "observability" / "langfuse.env").read_text().splitlines()
               if "=" in line and not line.startswith("#"))
    return env["LANGFUSE_INIT_USER_EMAIL"], env["LANGFUSE_INIT_USER_PASSWORD"]


async def login(context, page):
    email, password = seed_login()
    await page.fill('input[name="email"]', email)
    await page.fill('input[type="password"]', password)
    await page.get_by_role("button", name=re.compile("sign in", re.I)).click()
    await page.wait_for_url(lambda url: "sign-in" not in url, timeout=30000)
    await context.storage_state(path=str(STATE))


async def main(paths):
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(channel="chrome", headless=True)
        context = await browser.new_context(viewport={"width": 1280, "height": 720}, device_scale_factor=1.5,
                                            storage_state=str(STATE) if STATE.exists() else None)
        page = await context.new_page()
        await page.goto(BASE + "/project/agnes/traces")
        await page.wait_for_load_state("networkidle")
        if "sign-in" in page.url:
            await login(context, page)
        for k, path in enumerate(paths):
            await page.goto(BASE + path)
            await page.wait_for_load_state("networkidle")
            await asyncio.sleep(2)
            name = re.sub(r"[^a-z0-9]+", "-", path.lower()).strip("-")[:60] or "root"
            await page.screenshot(path=str(BUILD / "shots" / f"{k:02d}-{name}.png"))
            print(page.url)
        await browser.close()


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1:] or ["/"]))
