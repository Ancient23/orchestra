"""Throwaway screenshotter for the studio-console design mockup."""

from pathlib import Path
from playwright.sync_api import sync_playwright

HTML = "file:///Users/filip/Projects/orchestra/scripts/ui_smoke/designs/console.html"
OUT = Path("/Users/filip/Projects/orchestra/scripts/ui_smoke/artifacts/designs")
OUT.mkdir(parents=True, exist_ok=True)


def main() -> None:
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(
            viewport={"width": 1440, "height": 900}, device_scale_factor=2
        )
        page.goto(HTML, wait_until="networkidle")

        page.evaluate("window.__setState('calm')")
        page.wait_for_timeout(700)
        page.screenshot(path=str(OUT / "console_calm.png"))

        page.evaluate("window.__setState('drop')")
        page.wait_for_timeout(700)
        page.screenshot(path=str(OUT / "console_drop.png"))

        browser.close()
    for f in ("console_calm.png", "console_drop.png"):
        size = (OUT / f).stat().st_size
        print(f"{f}: {size} bytes")


if __name__ == "__main__":
    main()
