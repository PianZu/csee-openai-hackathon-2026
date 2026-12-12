"""Open a visible Chrome with the recording profile, so the planner can sign in to Langfuse once.

    python demo/langfuse/login.py [url]

The profile lives in demo/build/langfuse/profile; record.py reuses it headless. Close the window when done.
"""
import asyncio
import sys
from pathlib import Path

from playwright.async_api import async_playwright

PROFILE = Path(__file__).resolve().parents[1] / "build" / "langfuse" / "profile"


async def main(url: str):
    async with async_playwright() as pw:
        ctx = await pw.chromium.launch_persistent_context(str(PROFILE), channel="chrome", headless=False,
                                                          viewport={"width": 1440, "height": 900})
        page = ctx.pages[0] if ctx.pages else await ctx.new_page()
        await page.goto(url)
        closed = asyncio.Event()
        ctx.on("close", lambda *_: closed.set())
        await closed.wait()


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else "https://cloud.langfuse.com"))
