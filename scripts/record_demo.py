"""Record a captioned walkthrough of the Sales Assistant and Creative Studio.

    pip install playwright && playwright install ffmpeg
    DB_PATH=demo.db GRADIO_SERVER_PORT=7861 python app.py      # in one terminal
    python scripts/record_demo.py http://127.0.0.1:7861 out/   # in another

Drives the running app in Microsoft Edge. Each step waits for the real result and the script
stops if one doesn't appear. Prints the seconds of loading time to trim from the start.
"""

from __future__ import annotations

import re
import sys
import time
import zipfile
from pathlib import Path

from playwright.sync_api import Page, sync_playwright

SIZE = {"width": 1280, "height": 800}
CAPTION = """text => {
  let bar = document.getElementById('demo-caption');
  if (!bar) {
    bar = document.createElement('div'); bar.id = 'demo-caption';
    bar.style.cssText = 'position:fixed;left:0;right:0;bottom:0;z-index:99999;padding:14px 24px;' +
      'background:#1F1646;color:#fff;font:600 21px/1.35 "Segoe UI",sans-serif;text-align:center';
    document.body.appendChild(bar); document.body.style.paddingBottom = '70px';
  }
  bar.textContent = text;
}"""


def caption(page: Page, text: str, seconds: float = 2.5) -> None:
    page.evaluate(CAPTION, text)
    page.wait_for_timeout(seconds * 1000)


def show(page: Page, locator, seconds: float = 3) -> None:
    locator.evaluate("e => e.scrollIntoView({behavior: 'smooth', block: 'start'})")
    page.wait_for_timeout(seconds * 1000)


def say(page: Page, message: str, expected: str, note: str, seconds: float = 4) -> None:
    caption(page, note, 0.8)
    box = page.get_by_role("textbox", name="Your message")
    box.press_sequentially(message, delay=28)
    page.get_by_role("button", name="Send", exact=True).click()
    page.get_by_text(re.compile(re.escape(expected))).last.wait_for()
    page.wait_for_timeout(seconds * 1000)


def sales_demo(page: Page) -> None:
    caption(page, "1. HealthSpring customer service sales agent", 2.5)
    say(
        page,
        "Something for a stuffy nose under $15",
        "Nasal Spray, Saline",
        "Search in plain words",
    )
    say(page, "My allowance is $75", "$75.00", "It tracks the allowance the member gives")
    say(page, "add 2 of the first one", "Added 2", "Add to the cart")
    say(page, "add 1970", "Part B or Part D", "It warns about Medicare Part B/D items", 5)
    say(
        page, "Do unused dollars roll over?", "will not roll over", "Answers quote the booklet page"
    )
    say(page, "Is it safe with my blood thinner?", "pharmacist", "It never gives medical advice")
    say(page, "my card is 4111 1111 1111 1111", "removed the personal", "Card numbers are masked")
    say(page, "check out", "By completing", "The order rules come before completing", 5)
    say(
        page,
        "COMPLETE TRANSACTION",
        "not been sent",
        "An order list, ready for the member to place",
        5,
    )
    page.get_by_text("healthspring_order_list").first.wait_for()


def studio_demo(page: Page, out: Path) -> None:
    page.evaluate("scrollTo(0, 0)")
    page.get_by_role("tab", name="Creative Studio").click()
    caption(page, "2. Creative Studio: the brief", 3)
    page.get_by_role("button", name="Create campaign").click()
    page.get_by_text("Waiting for a person to review").wait_for()
    caption(
        page, "Strategist, copywriter, visual director, auditor and project manager have run", 1
    )
    show(page, page.get_by_text("2. Result"), 6)
    show(page, page.get_by_text("Suggested timeline"), 4)
    caption(page, "Preview of the full catalog: 628 items", 0.5)
    show(page, page.get_by_text("3. Preview"), 3)
    frame = page.frame_locator("iframe[title=Preview]")
    frame.get_by_label("Search by name").press_sequentially("vitamin d", delay=60)
    page.wait_for_timeout(2500)
    page.get_by_role("radio", name="Email").check()
    page.frame_locator("iframe[title=Preview]").get_by_text("Cepacol").first.wait_for()
    caption(page, "The email version", 3)
    show(page, page.get_by_text("4. Review and publish"), 1)
    page.get_by_role("button", name="Publish bundle").click()
    page.get_by_text("must approve").first.wait_for()
    caption(page, "Publishing is blocked until a person approves", 3.5)
    page.get_by_label("Reviewer name").press_sequentially("Demo Reviewer", delay=40)
    page.get_by_role("button", name="Approve", exact=True).click()
    page.get_by_text("Approved. Ready to publish").wait_for()
    show(page, page.get_by_text("4. Review and publish"), 0.5)
    page.get_by_role("button", name="Publish bundle").click()
    link = page.locator("a[download*=healthspring_catalog]").first
    link.wait_for()
    caption(page, "Approved and published as a ZIP", 2.5)
    with page.expect_download() as download:
        link.click()
    bundle = out / "published_bundle.zip"
    download.value.save_as(bundle)
    with zipfile.ZipFile(bundle) as z:
        z.extractall(out / "published")


def published_demo(page: Page, out: Path) -> None:
    page.goto((out / "published" / "catalog.html").resolve().as_uri())
    caption(page, "3. The published catalog, opened from the ZIP", 3)
    page.get_by_label("Section").select_option("Pain Relievers & Fever Reducers")
    page.wait_for_timeout(2500)
    page.mouse.wheel(0, 500)
    page.wait_for_timeout(2500)
    page.goto((out / "published" / "landing_page.html").resolve().as_uri())
    caption(page, "The landing page", 3)
    caption(page, "Marked 'Not for distribution' until it has a CMS material ID", 0.5)
    show(page, page.get_by_text("Material ID: pending"), 3.5)


def main() -> None:
    url, out = sys.argv[1], Path(sys.argv[2])
    out.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")
        context = browser.new_context(viewport=SIZE, record_video_dir=out, record_video_size=SIZE)
        started = time.monotonic()
        page = context.new_page()
        page.set_default_timeout(15000)
        page.goto(url)
        page.get_by_role("tab", name="Sales Assistant").click(timeout=45000)
        page.get_by_text("automated assistant").wait_for()
        print(f"trim {time.monotonic() - started:.1f}")
        try:
            sales_demo(page)
            studio_demo(page, out)
            published_demo(page, out)
            print("all steps shown")
        finally:
            video = page.video
            context.close()
            if video:
                print(video.path())
            browser.close()


if __name__ == "__main__":
    main()
