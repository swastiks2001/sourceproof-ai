"""Phase 3 tests: no hard-coded fake issues and no legacy root site/*.html files."""

from pathlib import Path


def test_site_data_has_no_hardcoded_issues() -> None:
    src = Path("site/src/data/site-data.ts").read_text(encoding="utf-8")
    assert "loadRealIssues()" in src
    assert "Open-Weights Release v2" not in src
    assert "receiptsChecked: 82" not in src


def test_legacy_root_site_html_removed() -> None:
    for name in ("index.html", "subscribe.html", "confirm.html", "unsubscribe.html", "preferences.html", "feedback.html"):
        assert not (Path("site") / name).exists(), f"Legacy file still exists: site/{name}"
