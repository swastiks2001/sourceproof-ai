"""Tests for Phase 1 wiring: robots.txt, running-mean centroid, EditorOutput schema, and workflow."""

from pathlib import Path

from newsletter.ingest.robots import RobotsChecker
from newsletter.llm.schemas import EditorOutput, GlanceItem, StatTile
from newsletter.rag.embeddings import running_mean_vector


def test_running_mean_vector_exact() -> None:
    c0 = [1.0, 3.0]
    c1 = running_mean_vector(c0, 1, [3.0, 1.0])
    assert c1 == [2.0, 2.0]
    c2 = running_mean_vector(c1, 2, [5.0, 5.0])
    assert c2 == [3.0, 3.0]


def test_robots_checker_blocks_disallowed_path() -> None:
    checker = RobotsChecker("SourceProofAIBot/1.0")
    from urllib.robotparser import RobotFileParser

    parser = RobotFileParser()
    parser.parse(["User-agent: *", "Disallow: /private/"])
    checker._cache["https://example.com"] = parser
    assert checker.is_allowed("https://example.com/blog/post") is True
    assert checker.is_allowed("https://example.com/private/secret") is False


def test_editor_output_supports_glance_and_by_the_numbers() -> None:
    out = EditorOutput(
        subject="Verified open weights release",
        intro="Two verified stories today.",
        tldr=["One release", "One paper", "One pricing update"],
        read_one_article_id="a1",
        read_one_reason="Ships verified weights today.",
        glance_items=[
            GlanceItem(article_id="a1", headline="Open weights shipped"),
            GlanceItem(article_id="a2", headline="Sparse attention paper"),
            GlanceItem(article_id="a3", headline="API pricing update"),
        ],
        by_the_numbers=[
            StatTile(value="28%", label="VRAM drop"),
            StatTile(value="4,200", label="GitHub stars"),
            StatTile(value="3", label="Claims dropped"),
        ],
    )
    assert len(out.glance_items) == 3
    assert len(out.by_the_numbers) == 3


def test_newsletter_workflow_deploys_site_without_or_true() -> None:
    yml = Path(".github/workflows/newsletter.yml").read_text(encoding="utf-8")
    assert "newsletter run-daily" in yml
    assert "actions/deploy-pages@v4" in yml
    assert "git push || true" not in yml
