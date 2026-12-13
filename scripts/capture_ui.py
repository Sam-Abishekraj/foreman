"""Capture the four desk screens from a running Foreman UI.

Usage: python scripts/capture_ui.py http://localhost:8501
"""

from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image
from playwright.sync_api import sync_playwright

OUT = Path("docs/images")
PAGES = (
    ("inbox.png", "/", "Inbox", False),
    ("trace.png", "/ticket", "Similar incidents", True),
    ("approvals.png", "/approvals", "Approve", False),
    ("escalations.png", "/escalations", "sev1", False),
)


def main() -> None:
    base = sys.argv[1].rstrip("/") if len(sys.argv) > 1 else "http://localhost:8501"
    OUT.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 1280, "height": 860})
        for name, path, needle, full_page in PAGES:
            if name == "trace.png":
                page.set_viewport_size({"width": 1280, "height": 1680})
            else:
                page.set_viewport_size({"width": 1280, "height": 860})
            page.goto(f"{base}{path}", wait_until="networkidle")
            page.get_by_text(needle, exact=False).first.wait_for(timeout=20000)
            page.wait_for_timeout(400)
            target = OUT / name
            page.screenshot(path=str(target), full_page=full_page)
            _shrink(target)
            print(f"{target} {target.stat().st_size} bytes")
        browser.close()


def _shrink(path: Path) -> None:
    if path.stat().st_size <= 300_000:
        return
    image = Image.open(path).convert("RGB")
    image = image.resize((image.width * 9 // 10, image.height * 9 // 10), Image.Resampling.LANCZOS)
    image.save(path, "PNG", optimize=True)
    if path.stat().st_size > 300_000:
        image = image.convert("P", palette=Image.Palette.ADAPTIVE, colors=128)
        image.save(path, "PNG", optimize=True)


if __name__ == "__main__":
    main()
