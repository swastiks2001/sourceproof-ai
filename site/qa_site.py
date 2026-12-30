"""Playwright Visual QA + E2E flow assertions for the Astro static site."""

from __future__ import annotations

import functools
import http.server
import shutil
import socketserver
import threading
from pathlib import Path

from playwright.sync_api import sync_playwright


def main() -> None:
    dist = Path("site/dist").resolve()
    root = Path("out/_tmp_serve").resolve()
    if root.exists():
        shutil.rmtree(root)
    mount = root / "sourceproof-ai"
    shutil.copytree(dist, mount)

    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(root))
    httpd = socketserver.TCPServer(("127.0.0.1", 0), handler)
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()

    out = Path("out/site-screenshots")
    out.mkdir(parents=True, exist_ok=True)
    base = f"http://127.0.0.1:{port}/sourceproof-ai"

    pages = [
        ("home", f"{base}/"),
        ("subscribe", f"{base}/subscribe/"),
        ("preferences", f"{base}/preferences/?t=valid-demo-token-123456"),
        ("preferences-invalid", f"{base}/preferences/"),
        ("unsubscribe", f"{base}/unsubscribe/?t=valid-demo-token-123456"),
        ("unsubscribe-invalid", f"{base}/unsubscribe/"),
        ("scorecard", f"{base}/scorecard/"),
        ("archive", f"{base}/archive/"),
    ]

    with sync_playwright() as p:
        browser = p.chromium.launch()
        for name, url in pages:
            targets = [(1280, "light"), (1280, "dark"), (768, "light"), (375, "light")]
            if name in ("preferences-invalid", "unsubscribe-invalid"):
                targets = [(1280, "light")]
            for width, scheme in targets:
                ctx = browser.new_context(viewport={"width": width, "height": 850}, color_scheme=scheme)
                pg = ctx.new_page()
                pg.goto(url, wait_until="load")
                pg.wait_for_timeout(150)
                pg.screenshot(
                    path=str(out / f"after-{name}-{width}-{scheme}.png"),
                    full_page=(name in ("home", "scorecard", "archive")),
                )
                ctx.close()

        # E2E flows
        ctx = browser.new_context(viewport={"width": 1280, "height": 850})
        pg = ctx.new_page()
        pg.goto(f"{base}/", wait_until="load")

        # 1. Public footer must NOT contain preferences or unsubscribe links
        footer_text = pg.locator("footer").inner_text().lower()
        assert "unsubscribe" not in footer_text, "Public footer leaked unsubscribe link"
        assert "preferences" not in footer_text, "Public footer leaked preferences link"

        # 2. Inline subscribe -> /check-inbox/
        pg.fill("#hero-sub-email", "reader@example.com")
        pg.click("#hero-sub button[type='submit']")
        pg.wait_for_url("**/check-inbox/**")
        assert "reader@example.com" in pg.inner_text("body")

        # 3. Preferences: valid token vs missing/invalid token
        pg.goto(f"{base}/preferences/?t=valid-demo-token-123456", wait_until="load")
        assert pg.locator("#prefs-panel").is_visible()
        pg.goto(f"{base}/preferences/", wait_until="load")
        assert pg.locator("#prefs-magic").is_visible()

        # 4. Unsubscribe: valid token vs missing/invalid token
        pg.goto(f"{base}/unsubscribe/?t=valid-demo-token-123456", wait_until="load")
        assert pg.locator("#unsub-done").is_visible()
        pg.goto(f"{base}/unsubscribe/", wait_until="load")
        assert pg.locator("#unsub-magic").is_visible()

        browser.close()

    httpd.shutdown()
    shutil.rmtree(root, ignore_errors=True)

    # Check total JS bundle size < 50 KB
    js_bytes = sum(f.stat().st_size for f in dist.rglob("*.js"))
    assert js_bytes < 50_000, f"JS bundle too large: {js_bytes}"
    print(f"E2E_AND_SCREENSHOTS_OK | external_js_bytes={js_bytes}")


if __name__ == "__main__":
    main()
