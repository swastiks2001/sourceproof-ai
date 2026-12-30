"""MJML compilation via official Node `npx mjml`, minification, and email-safety validators."""

from __future__ import annotations

import re
import shutil
import subprocess

FORBIDDEN_CSS_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("flexbox", re.compile(r"display\s*:\s*(?:inline-)?flex\b", re.IGNORECASE)),
    ("css_grid", re.compile(r"display\s*:\s*(?:inline-)?grid\b", re.IGNORECASE)),
    ("css_var", re.compile(r"var\s*\(", re.IGNORECASE)),
    ("css_import", re.compile(r"@import\b", re.IGNORECASE)),
    ("javascript", re.compile(r"<script\b", re.IGNORECASE)),
    ("base64_img", re.compile(r"data:image/", re.IGNORECASE)),
    ("webp_img", re.compile(r"\.webp(?:['\"?#]|$)", re.IGNORECASE)),
    ("form_tag", re.compile(r"<form\b", re.IGNORECASE)),
)


def find_mjml_command() -> list[str]:
    """Locate the official Node MJML compiler (`mjml` or `npx --yes mjml`)."""
    local_bin = shutil.which("mjml")
    if local_bin:
        return [local_bin]
    npx_bin = shutil.which("npx")
    if npx_bin:
        return [npx_bin, "--yes", "mjml"]
    raise RuntimeError(
        "Node `npx` / `mjml` compiler not found. Install Node.js (preinstalled on GitHub Actions runners)."
    )


def compile_mjml(
    mjml_source: str,
    *,
    minify: bool = True,
    max_bytes: int = 90000,
    timeout_seconds: int = 60,
) -> str:
    """Compile MJML source into email-safe HTML using official Node MJML and enforce size cap."""
    cmd = [*find_mjml_command(), "-i", "-s", "--config.validationLevel", "soft"]
    if minify:
        cmd.extend(["--config.minify", "true"])

    proc = subprocess.run(
        cmd,
        input=mjml_source,
        text=True,
        encoding="utf-8",
        capture_output=True,
        timeout=timeout_seconds,
        check=False,
    )
    if proc.returncode != 0 or not proc.stdout.strip():
        raise RuntimeError(f"MJML compilation failed (rc={proc.returncode}): {proc.stderr.strip()}")

    html_out = re.sub(r"^<!--\s*FILE:\s*undefined\s*-->\s*", "", proc.stdout.strip())
    # Remove unused default Ubuntu @import emitted by MJML when using system font stacks.
    html_out = re.sub(r"@import\s+url\([^)]*fonts\.googleapis\.com[^)]*\)\s*;?", "", html_out, flags=re.IGNORECASE)
    html_out = re.sub(r"<link[^>]*fonts\.googleapis\.com[^>]*>", "", html_out, flags=re.IGNORECASE)
    size = len(html_out.encode("utf-8"))
    if size > max_bytes:
        raise ValueError(
            f"Compiled email HTML is {size:,} bytes, exceeding the {max_bytes:,}-byte safety cap (Gmail clips at 102 KB)."
        )
    return html_out


def find_forbidden_email_patterns(html: str) -> list[str]:
    """Return names of any email-unsafe CSS/HTML patterns found in compiled output."""
    return [name for name, pat in FORBIDDEN_CSS_PATTERNS if pat.search(html)]
