"""Free visual QA runner using Playwright Chromium (light/dark, 375px/600px, images-blocked)."""

from __future__ import annotations

from pathlib import Path


def capture_email_screenshots(
    html_path: Path,
    out_dir: Path,
    *,
    prefix: str = "after",
    include_images_blocked: bool = True,
) -> list[Path]:
    """Capture desktop/mobile and light/dark full-page PNG screenshots of an email HTML file."""
    from playwright.sync_api import sync_playwright

    out_dir.mkdir(parents=True, exist_ok=True)
    file_url = html_path.resolve().as_uri()
    saved: list[Path] = []

    with sync_playwright() as p:
        browser = p.chromium.launch()
        for width in (600, 375):
            for scheme in ("light", "dark"):
                ctx = browser.new_context(
                    viewport={"width": width, "height": 900},
                    color_scheme=scheme,
                    device_scale_factor=2,
                )
                page = ctx.new_page()
                page.goto(file_url, wait_until="load")
                page.wait_for_timeout(300)
                dest = out_dir / f"{prefix}-{width}-{scheme}.png"
                page.screenshot(path=str(dest), full_page=True)
                saved.append(dest)
                ctx.close()

        if include_images_blocked:
            ctx = browser.new_context(
                viewport={"width": 600, "height": 900},
                color_scheme="light",
                device_scale_factor=2,
            )
            page = ctx.new_page()
            page.route("**/*.png", lambda route: route.abort())
            page.route("**/*.jpg", lambda route: route.abort())
            page.goto(file_url, wait_until="load")
            page.wait_for_timeout(200)
            dest = out_dir / f"{prefix}-600-images-blocked.png"
            page.screenshot(path=str(dest), full_page=True)
            saved.append(dest)
            ctx.close()

        browser.close()
    return saved
