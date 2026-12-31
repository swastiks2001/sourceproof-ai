"""Phase 5 tests: Message-ID/Date, suppression list, full fixture pipeline run, and repo hygiene."""

from pathlib import Path
from typing import Any

from pydantic import BaseModel

from newsletter.config import Settings
from newsletter.deliver.base import EmailPayload
from newsletter.deliver.smtp_sender import build_mime_message, send_to_subscribers
from newsletter.llm.client import LLMClient
from newsletter.llm.router import ModelRouter
from newsletter.llm.schemas import (
    EditorOutput,
    JudgeBatchOutput,
    JudgeItemScore,
    LensBatchOutput,
    RoleLensSet,
    WrittenBatchEntry,
    WrittenBatchOutput,
    WrittenItem,
)
from newsletter.pipeline import run_daily_pipeline


def test_mime_includes_message_id_and_date() -> None:
    msg = build_mime_message(
        EmailPayload(
            to_email="reader@example.com",
            subject="Daily Brief",
            html_body="<p>Hi</p>",
            text_body="Hi",
            from_email="SourceProof AI <news@example.com>",
        )
    )
    assert msg["Message-ID"] and "@" in msg["Message-ID"]
    assert msg["Date"]


def test_send_skips_suppressed_emails() -> None:
    sent: list[EmailPayload] = []

    class _Fake:
        def send(self, p: EmailPayload) -> None:
            sent.append(p)

    records = send_to_subscribers(
        sender=_Fake(),
        subscribers=[
            {"id": "1", "email": "bounced@example.com", "persona": "default", "token": "t1"},
            {"id": "2", "email": "ok@example.com", "persona": "default", "token": "t2"},
        ],
        render_for_persona={"default": ("Subj", "<p>Hi</p>", "Hi")},
        from_email="news@example.com",
        suppressed_emails={"BOUNCED@example.com"},
        send_enabled=True,
    )
    by_id = {r["subscriber_id"]: (r["status"], r["error"]) for r in records}
    assert by_id["1"] == ("skipped", "suppressed")
    assert by_id["2"] == ("sent", "")
    assert len(sent) == 1


def test_repo_hygiene_files_exist() -> None:
    for p in ("LICENSE", ".pre-commit-config.yaml", ".github/dependabot.yml", ".github/workflows/codeql.yml"):
        assert Path(p).exists(), f"Missing {p}"
    assert Path("src/newsletter/store/migrations/006_suppressions.sql").exists()


def test_full_pipeline_runs_end_to_end_on_fixtures(tmp_path: Path) -> None:
    blurb = (
        "The team shipped open weights and evaluation scripts under Apache-2.0 with public documentation. "
        "Independent checks confirmed consistent results across standard benchmark suites and reproducible "
        "deployment instructions ready for immediate engineering evaluation."
    )

    class _FakeStructured:
        def __init__(self, schema: type[BaseModel]) -> None:
            self.schema = schema

        def invoke(self, _messages: Any) -> BaseModel:
            if self.schema is WrittenBatchOutput:
                return WrittenBatchOutput(
                    items=[
                        WrittenBatchEntry(
                            article_id="a1",
                            title="Open Weights Release",
                            blurb=blurb,
                            try_it="Try it: clone repo.",
                            receipt_urls=["https://github.com/org/repo"],
                        )
                    ]
                )
            if self.schema is WrittenItem:
                return WrittenItem(
                    title="Open Weights Release",
                    blurb=blurb,
                    try_it="Try it: clone repo.",
                    receipt_urls=["https://github.com/org/repo"],
                )
            if self.schema is LensBatchOutput:
                return LensBatchOutput(
                    items=[RoleLensSet(article_id="a1", lenses={"engineer": "Easy local serving."})]
                )
            if self.schema is EditorOutput:
                return EditorOutput(
                    subject="Verified open weights release",
                    intro="One verified release today.",
                    tldr=["Open weights shipped"],
                    read_one_article_id="a1",
                    read_one_reason="Ships verified weights today.",
                )
            if self.schema is JudgeBatchOutput:
                return JudgeBatchOutput(
                    items=[
                        JudgeItemScore(
                            article_id="a1",
                            faithfulness_reasoning="Grounded.",
                            faithfulness=5,
                            signal_honesty_reasoning="Verified repo.",
                            signal_honesty=5,
                            relevance=4,
                            clarity=4,
                            insight=4,
                            context_use=4,
                            lens_quality=4,
                            failure_tags=[],
                        )
                    ]
                )
            raise AssertionError(f"Unexpected schema {self.schema}")

    class _FakeModel:
        def with_structured_output(self, schema: type[BaseModel]) -> _FakeStructured:
            return _FakeStructured(schema)

    settings = Settings(site_dir=tmp_path / "site", out_dir=tmp_path / "out", min_items=1, max_items=1)
    router = ModelRouter.from_yaml(settings.config_dir)
    llm = LLMClient(router=router, settings=settings, model_factory=lambda _c, _s: _FakeModel())

    result = run_daily_pipeline(
        items=[
            {
                "article_id": "a1",
                "title": "Open Weights Release",
                "url": "https://github.com/org/repo",
                "category": "Open Source",
                "signal_score": 88,
                "signal_label": "Shipped & verifiable",
                "content": "Open weights and evaluation scripts shipped under Apache-2.0.",
                "receipt_urls": ["https://github.com/org/repo"],
                "artifacts": [{"kind": "repo", "verified": True, "url": "https://github.com/org/repo"}],
            }
        ],
        dry_run=True,
        issue_date="2026-12-31",
        client=llm,
        persist=False,
    )
    assert result["status"] in ("ready", "held")
    assert result["llm_calls"] >= 4
